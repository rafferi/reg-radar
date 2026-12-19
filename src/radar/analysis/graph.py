"""Граф LangGraph и сервис классификации + RAG-сопоставления публикаций (Issue #5).

Архитектура графа (5 узлов + финализация):
    START
      └─► check_input ──(нечитаемый PDF / пустой текст)──► finalize (completed / needs_review)
            │ ok
            ▼
          classify (GigaChat)
            ├──(сбой/тайм-аут/битый JSON)──► finalize (failed / None)
            ├──(irrelevant по обрезанному тексту)──► finalize (completed / needs_review)
            ├──(irrelevant по полному тексту + высокая уверенность)──► finalize (completed / irrelevant)
            └──(relevant / needs_review / низкая уверенность)──►
                  ▼
                retrieve_clauses (Chroma из Issue #2, фиксация точной версии регламента)
                  ├──(ошибка/нет регламента)──► finalize (failed / None)
                  ▼
                map_and_summarize (GigaChat)
                  ├──(сбой/тайм-аут/битый JSON)──► finalize (failed / None)
                  ▼
                validate_matches (детерминированная проверка clause_id и обеих цитат)
                  ▼
                finalize ──► END
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from hashlib import sha256
from typing import Any, Literal, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph

from radar.analysis.alternate_pair import recover_alternate_pair
from radar.analysis.document_genre import confirmed_context_only
from radar.analysis.evidence import EvidencePacket
from radar.analysis.genre_scope import confirmed_offtopic_without_match
from radar.analysis.llm import (
    AnalysisLLM,
    LLMFilteredError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTruncatedError,
)
from radar.analysis.processes import evidence_by_process, profile_review, rank_hits
from radar.analysis.prompts import (
    ALTERNATE_PAIR_PROMPT_VERSIONS,
    CARD_STAGE_PROMPT_VERSIONS,
    DEFAULT_MAX_PUBLICATION_CHARS,
    DEFAULT_PROMPT_VERSION,
    EVIDENCE_PROMPT_VERSIONS,
    GENRE_SCOPE_PROMPT_VERSION,
    GROUNDED_PROMPT_VERSIONS,
    OBLIGATION_PROMPT_VERSIONS,
    PROCESS_PROMPT_VERSIONS,
    RECALL_PROMPT_VERSIONS,
    RECOVERY_PROMPT_VERSIONS,
    RESCUE_PROMPT_VERSION,
    SCOPE_DISCLOSURE_PROMPT_VERSIONS,
    SCREENING_PROMPT_VERSIONS,
    SEPARATE_ACTION_PROMPT_VERSIONS,
    TRUNCATED_SCOPE_PROMPT_VERSIONS,
    PromptBundle,
    build_classify_user_message,
    build_mapping_user_message,
    describes_bank_action,
    load_prompt_bundle,
    mapping_evidence,
    publication_excerpts,
    resolve_excerpt,
)
from radar.analysis.recovery import recover_one_condition
from radar.analysis.schemas import (
    AnalysisDecision,
    AnalysisPolicy,
    AnalysisResult,
    ClassificationDraft,
    ClauseMatch,
    CompanyProfile,
    IndependentEvidence,
    MappingDraft,
    ProcessingStatus,
    PublicationInput,
    RejectedMatch,
)
from radar.analysis.scope_v14 import education_only_announcement
from radar.analysis.screening import bank_review_topic
from radar.analysis.summary import ground_summary
from radar.analysis.truncated_scope import confirmed_truncated_offtopic
from radar.analysis.validator import validate_mapping
from radar.regulation.schemas import ClauseSearchHit, RegulationVersion
from radar.regulation.store import RegulationStore, RegulationStoreError

DEFAULT_TOP_K = 5
DEFAULT_IRRELEVANT_CONFIDENCE_THRESHOLD = 0.80
# Advance when semantics change without a corresponding change to the settings below.
ANALYSIS_POLICY_REVISION = "2"
NO_REGULATION = "Нет активной версии регламента. Загрузите регламент для поиска пунктов."

_BANK_PROFILE = re.compile(r"\b(?:банк(?!\s+России)|кредитная организация)\b", re.IGNORECASE)


def _analysis_policy(
    prompts: PromptBundle, *, top_k: int, irrelevant_confidence_threshold: float, max_publication_chars: int
) -> AnalysisPolicy:
    return AnalysisPolicy(
        revision=ANALYSIS_POLICY_REVISION,
        top_k=top_k,
        irrelevant_confidence_threshold=irrelevant_confidence_threshold or 0.0,
        max_publication_chars=max_publication_chars,
        classify_prompt_sha256=sha256(prompts.classify_system.encode("utf-8")).hexdigest(),
        map_prompt_sha256=sha256(prompts.map_system.encode("utf-8")).hexdigest(),
    )


def default_analysis_policy(prompt_version: str = DEFAULT_PROMPT_VERSION) -> AnalysisPolicy:
    """Pin the standard settings even if initial provider setup has failed."""
    return _analysis_policy(
        load_prompt_bundle(prompt_version),
        top_k=DEFAULT_TOP_K,
        irrelevant_confidence_threshold=DEFAULT_IRRELEVANT_CONFIDENCE_THRESHOLD,
        max_publication_chars=DEFAULT_MAX_PUBLICATION_CHARS,
    )


def _bank_profile(profile: CompanyProfile) -> bool:
    return bool(_BANK_PROFILE.search(profile.name) or _BANK_PROFILE.match(profile.description))


MODEL_ERRORS = {
    "FILTERED": "GigaChat не выдал ответ из-за фильтра содержимого. Проверьте оригинал вручную.",
    "TRUNCATED": "GigaChat прервал ответ по лимиту длины. Проверьте оригинал или повторите анализ.",
    "INVALID": "GigaChat вернул некорректный ответ. Не удалось проверить формат JSON.",
    "RATE_LIMIT": "GigaChat ограничил запросы (HTTP 429). Проверьте доступную квоту и повторите анализ позже.",
    "TIMEOUT": "Истекло время ожидания ответа GigaChat (timeout).",
    "UNAVAILABLE": "Не удалось получить ответ GigaChat. Проверьте доступ к сервису и повторите анализ.",
}


def _model_error(exc: Exception) -> str:
    """Текст исключений SDK и валидатора может содержать документ, ключи и пути."""
    if isinstance(exc, LLMFilteredError):
        return MODEL_ERRORS["FILTERED"]
    if isinstance(exc, LLMTruncatedError):
        return MODEL_ERRORS["TRUNCATED"]
    if isinstance(exc, LLMResponseFormatError):
        return MODEL_ERRORS["INVALID"]
    if isinstance(exc, LLMRateLimitError):
        return MODEL_ERRORS["RATE_LIMIT"]
    timeout_types = (TimeoutError, httpx.TimeoutException)
    if (
        isinstance(exc, timeout_types)
        or isinstance(exc.__cause__, timeout_types)
        or any(word in str(exc).casefold() for word in ("timeout", "timed out", "тайм-аут"))
    ):
        return MODEL_ERRORS["TIMEOUT"]
    return MODEL_ERRORS["UNAVAILABLE"]


class AnalysisGraphState(TypedDict, total=False):
    """Состояние, передаваемое между узлами LangGraph при анализе одной публикации."""

    # Входные параметры
    publication: PublicationInput
    profile: CompanyProfile
    requested_regulation_version: str | None
    use_active_regulation: bool

    # Промежуточные данные пайплайна
    classification: ClassificationDraft | None
    preliminary_decision: AnalysisDecision | None
    preliminary_reason: str | None
    review_trigger: str | None
    regulation_snapshot: RegulationVersion | None
    candidates: tuple[ClauseSearchHit, ...]
    mapping_draft: MappingDraft | None
    mapping_evidence: EvidencePacket
    independent_evidence: tuple[IndependentEvidence, ...]

    # Итоговые поля для сборки AnalysisResult
    processing_status: ProcessingStatus
    decision: AnalysisDecision | None
    topic: str | None
    summary: str | None
    reason: str | None
    model_used: str | None
    matches: tuple[ClauseMatch, ...]
    rejected_matches: tuple[RejectedMatch, ...]
    error_message: str | None
    result: AnalysisResult


class AnalysisService:
    """Сервис классификации и RAG-сопоставления публикаций на базе LangGraph + GigaChat."""

    def __init__(
        self,
        *,
        regulation_store: RegulationStore,
        llm: AnalysisLLM,
        prompt_bundle: PromptBundle | None = None,
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        top_k: int = DEFAULT_TOP_K,
        irrelevant_confidence_threshold: float = DEFAULT_IRRELEVANT_CONFIDENCE_THRESHOLD,
        max_publication_chars: int = DEFAULT_MAX_PUBLICATION_CHARS,
    ) -> None:
        if top_k <= 0:
            raise ValueError("top_k должен быть положительным целым числом.")
        if not (0.0 <= irrelevant_confidence_threshold <= 1.0):
            raise ValueError("irrelevant_confidence_threshold должен быть в диапазоне [0.0, 1.0].")
        if max_publication_chars <= 0:
            raise ValueError("max_publication_chars должен быть положительным целым числом.")

        self._store = regulation_store
        self._llm = llm
        self._prompts = prompt_bundle or load_prompt_bundle(prompt_version)
        self._top_k = top_k
        self._irrelevant_threshold = irrelevant_confidence_threshold
        self._max_publication_chars = max_publication_chars
        self._policy = _analysis_policy(
            self._prompts,
            top_k=top_k,
            irrelevant_confidence_threshold=irrelevant_confidence_threshold,
            max_publication_chars=max_publication_chars,
        )
        self._graph = self._build_graph()

    @property
    def policy(self) -> AnalysisPolicy:
        return self._policy

    @property
    def retry_after(self) -> int:
        value = getattr(self._llm, "retry_after", 0)
        return value if isinstance(value, int) and value > 0 else 0

    @property
    def graph(self) -> Any:
        """Скомпилированный граф LangGraph (удобно для визуализации и отладки)."""
        return self._graph

    @property
    def prompt_version(self) -> str:
        return self._prompts.prompt_version

    @property
    def model_name(self) -> str:
        return self._llm.model_name

    def analyze(
        self,
        publication: PublicationInput,
        *,
        profile: CompanyProfile,
        regulation_version: str | None = None,
        use_active_regulation: bool = True,
    ) -> AnalysisResult:
        """Выполнить полный пайплайн классификации, RAG-поиска и валидации для одной публикации."""
        initial_state: AnalysisGraphState = {
            "publication": publication,
            "profile": profile,
            "requested_regulation_version": regulation_version,
            "use_active_regulation": use_active_regulation,
            "classification": None,
            "preliminary_decision": None,
            "preliminary_reason": None,
            "review_trigger": None,
            "regulation_snapshot": None,
            "candidates": (),
            "mapping_draft": None,
            "processing_status": "pending",
            "decision": None,
            "topic": None,
            "summary": None,
            "reason": None,
            "model_used": None,
            "matches": (),
            "rejected_matches": (),
            "error_message": None,
        }
        final_state = self._graph.invoke(initial_state)
        result = final_state["result"]
        if self.prompt_version in EVIDENCE_PROMPT_VERSIONS and final_state.get("mapping_evidence") is not None:
            result._mapping_scope = (
                tuple(hit.clause_id for hit in final_state.get("candidates", ())),
                self._max_publication_chars,
            )
        result._independent_evidence = final_state.get("independent_evidence", ())
        return result

    def _build_graph(self) -> Any:
        builder: StateGraph[AnalysisGraphState] = StateGraph(AnalysisGraphState)

        builder.add_node("check_input", self._node_check_input)
        builder.add_node("classify", self._node_classify)
        builder.add_node("retrieve_clauses", self._node_retrieve_clauses)
        builder.add_node("map_and_summarize", self._node_map_and_summarize)
        builder.add_node("validate_matches", self._node_validate_matches)
        builder.add_node("finalize", self._node_finalize)

        builder.add_edge(START, "check_input")
        builder.add_conditional_edges(
            "check_input",
            self._route_after_check_input,
            {
                "finalize": "finalize",
                "classify": "classify",
            },
        )
        builder.add_conditional_edges(
            "classify",
            self._route_after_classify,
            {
                "finalize": "finalize",
                "retrieve_clauses": "retrieve_clauses",
            },
        )
        builder.add_conditional_edges(
            "retrieve_clauses",
            self._route_after_retrieve,
            {
                "finalize": "finalize",
                "map_and_summarize": "map_and_summarize",
            },
        )
        builder.add_conditional_edges(
            "map_and_summarize",
            self._route_after_mapping,
            {
                "finalize": "finalize",
                "validate_matches": "validate_matches",
            },
        )
        builder.add_edge("validate_matches", "finalize")
        builder.add_edge("finalize", END)

        return builder.compile()

    # ------------------------------------------------------------------
    # Узлы графа
    # ------------------------------------------------------------------

    def _node_check_input(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 1: проверяем, что текст публикации пригоден для автоматического анализа."""
        return self.check_input(state["publication"])

    @staticmethod
    def check_input(publication: PublicationInput) -> dict[str, Any]:
        """Эту же проверку можно выполнить до создания клиента модели."""
        if publication.extraction_status == "needs_review":
            reason = (
                publication.extraction_error
                or "Материал не удалось полностью извлечь (например, PDF-скан без текстового слоя) — "
                "требуется ручная проверка оригинала."
            )
            return {
                "processing_status": "completed",
                "decision": "needs_review",
                "summary": "Требуется ручная проверка: исходный текст публикации не читается.",
                "reason": reason,
            }

        if not publication.text or not publication.text.strip():
            return {
                "processing_status": "completed",
                "decision": "needs_review",
                "summary": "Требуется ручная проверка: текст публикации пуст.",
                "reason": (
                    publication.extraction_error
                    or "Извлечённый текст публикации пуст — проверьте оригинал по ссылке."
                ),
            }

        return {}

    def _node_classify(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 2: классификация темы и релевантности с high-recall перестраховкой."""
        publication = state["publication"]
        profile = state["profile"]
        user_prompt = build_classify_user_message(
            publication,
            profile,
            max_publication_chars=self._max_publication_chars,
        )

        try:
            draft = self._llm.classify(
                system_prompt=self._prompts.classify_system,
                user_prompt=user_prompt,
            )
        except Exception as exc:  # noqa: BLE001 — сбой LLM никогда не превращается в irrelevant
            return {
                "processing_status": "failed",
                "decision": None,
                "model_used": self._llm.model_name,
                "error_message": _model_error(exc),
            }

        if draft.decision == "irrelevant" and len(publication.text) > self._max_publication_chars:
            if (
                self.prompt_version in TRUNCATED_SCOPE_PROMPT_VERSIONS
                and draft.confidence >= 0.95
                and draft.confidence > self._irrelevant_threshold
                and confirmed_truncated_offtopic(publication, profile)
            ):
                reason = "Проверен весь извлечённый текст: профильных карточных операций не найдено."
                return {
                    "classification": draft,
                    "preliminary_decision": "irrelevant",
                    "preliminary_reason": reason,
                    "processing_status": "completed",
                    "decision": "irrelevant",
                    "topic": draft.topic,
                    "summary": reason,
                    "reason": reason,
                    "model_used": self._llm.model_name,
                }
            return {
                "processing_status": "completed",
                "decision": "needs_review",
                "topic": draft.topic,
                "summary": "Требуется ручная проверка полного текста публикации.",
                "reason": "Классификатор получил только начало публикации из-за лимита длины.",
                "model_used": self._llm.model_name,
            }

        review_reason = None
        review_topic = None
        if draft.decision == "irrelevant":
            recall = self.prompt_version in RECALL_PROMPT_VERSIONS
            confirmed_announcement = (
                self.prompt_version in SEPARATE_ACTION_PROMPT_VERSIONS
                and draft.confidence >= 0.95
                and draft.confidence > self._irrelevant_threshold
                and publication.extraction_status == "ok"
                and education_only_announcement(publication.title, publication.text)
            )
            if recall and _bank_profile(profile) and not confirmed_announcement:
                parts = publication_excerpts(
                    publication, self._max_publication_chars, prompt_version=self.prompt_version
                ).values()
                if self.prompt_version in SCREENING_PROMPT_VERSIONS:
                    review_topic = bank_review_topic(profile, parts)
                if review_topic:
                    review_reason = f"Сверьте с профилем банка {review_topic}."
                elif any(map(describes_bank_action, parts)):
                    review_reason = "В публикации описано действие банка. Сверьте его с регламентом."
                elif self.prompt_version in PROCESS_PROMPT_VERSIONS and profile_review(
                    profile, publication.text
                ):
                    review_reason = "Проверьте условия операции по одному из направлений работы банка."
            if not review_reason and (
                draft.confidence < self._irrelevant_threshold
                or (recall and draft.confidence == self._irrelevant_threshold)
            ):
                review_reason = (
                    f"Уверенность в отсутствии связи с профилем ({draft.confidence:g}) "
                    f"не превышает порог {self._irrelevant_threshold:g}. Проверьте публикацию по регламенту."
                )

        if review_reason:
            escalated_draft = draft.model_copy(
                update={
                    "decision": "needs_review",
                    "reason": review_reason,
                    "search_queries": (review_topic,) if review_topic else draft.search_queries,
                }
            )
            return {
                "classification": escalated_draft,
                "preliminary_decision": "needs_review",
                "preliminary_reason": review_reason,
                "review_trigger": review_reason,
                "topic": draft.topic,
                "model_used": self._llm.model_name,
            }

        if draft.decision == "irrelevant":
            return {
                "classification": draft,
                "preliminary_decision": "irrelevant",
                "preliminary_reason": draft.reason,
                "processing_status": "completed",
                "decision": "irrelevant",
                "topic": draft.topic,
                "summary": draft.reason,
                "reason": draft.reason,
                "model_used": self._llm.model_name,
            }

        return {
            "classification": draft,
            "preliminary_decision": draft.decision,
            "preliminary_reason": draft.reason,
            "topic": draft.topic,
            "model_used": self._llm.model_name,
        }

    def _node_retrieve_clauses(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 3: фиксируем точную версию регламента и ищем Топ-K кандидатов в Chroma."""
        publication = state["publication"]
        classification = state["classification"]
        requested_version = state.get("requested_regulation_version")

        snapshot: RegulationVersion | None = None
        try:
            if requested_version is not None:
                snapshot = self._store.get_version(requested_version)
                if snapshot is None:
                    raise RegulationStoreError(f"Версия регламента '{requested_version}' не найдена.")
                if snapshot.status not in ("active", "inactive"):
                    raise RegulationStoreError(
                        f"Версия регламента '{requested_version}' недоступна для поиска "
                        f"(статус: {snapshot.status})."
                    )
            else:
                # При сборе фиксируется даже отсутствие версии до начала классификации.
                if state.get("use_active_regulation", True):
                    snapshot = self._store.get_active_version()
                if snapshot is None:
                    return {"processing_status": "failed", "decision": None, "error_message": NO_REGULATION}

            queries = _build_search_queries(publication, classification)
            align = self.prompt_version in PROCESS_PROMPT_VERSIONS
            best_hits_by_clause: dict[str, ClauseSearchHit] = {}
            for query in queries:
                hits = self._store.search(
                    query,
                    top_k=self._top_k * 2 if align else self._top_k,
                    version=snapshot.version,
                )
                for hit in hits:
                    prev = best_hits_by_clause.get(hit.clause_id)
                    if prev is None or hit.score > prev.score:
                        best_hits_by_clause[hit.clause_id] = hit

            pool = best_hits_by_clause.values()
            if align:
                parts = publication_excerpts(
                    publication, self._max_publication_chars, prompt_version=self.prompt_version
                )
                merged = rank_hits(pool, evidence_by_process(parts))[: self._top_k]
            else:
                merged = sorted(pool, key=lambda item: item.score, reverse=True)[: self._top_k]
            if not merged:
                raise RegulationStoreError(
                    f"Индекс Chroma для версии '{snapshot.version}' не вернул ни одного пункта."
                )
            return {
                "regulation_snapshot": snapshot,
                "candidates": tuple(merged),
            }
        except Exception:  # noqa: BLE001 — ошибка поиска/версии фиксируется как failed
            return {
                "regulation_snapshot": snapshot,
                "processing_status": "failed",
                "decision": None,
                "error_message": "Не удалось выполнить поиск по сохранённой версии регламента.",
            }

    def _node_map_and_summarize(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 4: GigaChat сопоставляет публикацию с кандидатами и формирует сводку + цитаты."""
        publication = state["publication"]
        profile = state["profile"]
        classification = state["classification"]
        candidates = state.get("candidates", ())
        assert classification is not None

        excerpts = None
        grounded = self.prompt_version in GROUNDED_PROMPT_VERSIONS
        evidence = None
        if self.prompt_version in EVIDENCE_PROMPT_VERSIONS:
            evidence = mapping_evidence(
                publication,
                candidates,
                self._max_publication_chars,
                prompt_version=self.prompt_version,
            )
            if not evidence.publication or not any(evidence.clause.values()):
                return {
                    "mapping_evidence": evidence,
                    "mapping_draft": MappingDraft(
                        decision="needs_review",
                        summary="Требуется ручная проверка исходных текстов.",
                        reason="Не удалось выделить целые выдержки из публикации и пунктов регламента.",
                    ),
                }
        elif grounded or self._prompts.prompt_version == "analysis-v2":
            excerpts = publication_excerpts(
                publication, self._max_publication_chars, prompt_version=self.prompt_version
            )
        user_prompt = build_mapping_user_message(
            publication,
            profile,
            candidates,
            classification,
            excerpts=excerpts,
            allow_pair=grounded and self.prompt_version not in RECALL_PROMPT_VERSIONS,
            highlight_bank_actions=self.prompt_version in RECALL_PROMPT_VERSIONS and _bank_profile(profile),
            align_processes=self.prompt_version in PROCESS_PROMPT_VERSIONS,
            max_publication_chars=self._max_publication_chars,
            evidence=evidence,
            obligation_check=self.prompt_version in OBLIGATION_PROMPT_VERSIONS,
            clause_first=self.prompt_version in CARD_STAGE_PROMPT_VERSIONS
            or self.prompt_version == RESCUE_PROMPT_VERSION,
        )

        try:
            mapping_draft = self._llm.map_clauses(
                system_prompt=self._prompts.map_system,
                user_prompt=user_prompt,
            )
        except Exception as exc:  # noqa: BLE001
            return {
                "processing_status": "failed",
                "decision": None,
                "model_used": self._llm.model_name,
                "error_message": _model_error(exc),
            }

        if evidence is not None:
            # A strict reference must resolve to exactly one displayed fragment. Unknown,
            # cross-clause or composite IDs are sent to the normal rejection path.
            strict = self.prompt_version in OBLIGATION_PROMPT_VERSIONS

            def resolve(code: str, fragments: Mapping[str, str]) -> str:
                if strict:
                    code = code.strip()
                    if re.fullmatch(r"\[[PR][1-9]\d*\]", code):
                        code = code[1:-1]
                    return fragments.get(code, "?")
                return fragments.get(code, code)

            matches = tuple(
                match.model_copy(
                    update={
                        "publication_quote": resolve(match.publication_quote, evidence.publication),
                        "clause_quote": resolve(match.clause_quote, evidence.clause.get(match.clause_id, {})),
                    }
                )
                for match in mapping_draft.matches
            )
            return {
                "mapping_draft": mapping_draft.model_copy(update={"matches": matches}),
                "mapping_evidence": evidence,
                "model_used": self._llm.model_name,
            }

        if excerpts is not None:
            matches = tuple(
                match.model_copy(
                    update={
                        "publication_quote": resolve_excerpt(
                            match.publication_quote, excerpts, allow_pair=grounded
                        )
                    }
                )
                for match in mapping_draft.matches
            )
            mapping_draft = mapping_draft.model_copy(update={"matches": matches})
        return {"mapping_draft": mapping_draft, "model_used": self._llm.model_name}

    def _node_validate_matches(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 5: детерминированная проверка всех `clause_id` и обеих дословных цитат."""
        publication = state["publication"]
        mapping_draft = state["mapping_draft"]
        snapshot = state["regulation_snapshot"]
        preliminary_decision = state.get("preliminary_decision") or "relevant"
        assert mapping_draft is not None
        assert snapshot is not None

        evidence = state.get("mapping_evidence")
        outcome = validate_mapping(
            mapping_draft,
            publication=publication,
            regulation_version=snapshot,
            preliminary_decision=preliminary_decision,
            candidate_clause_ids={hit.clause_id for hit in state.get("candidates", ())},
            prompt_version=self.prompt_version,
            max_publication_chars=self._max_publication_chars,
            allowed_publication_quotes=None if evidence is None else evidence.publication.values(),
            allowed_clause_quotes=None
            if evidence is None
            else {clause_id: excerpts.values() for clause_id, excerpts in evidence.clause.items()},
        )

        reason = outcome.reason
        classification = state["classification"]
        if (
            state.get("review_trigger")
            and classification is not None
            and classification.confidence > self._irrelevant_threshold
            and outcome.decision == "relevant"
        ):
            # Признак действия банка запускает поиск, но при уверенном отказе
            # классификатора даже дословные цитаты не разрешают конфликт.
            return {
                "processing_status": "completed",
                "decision": "needs_review",
                "summary": "Публикация требует ручной проверки.",
                "matches": (),
                "rejected_matches": outcome.rejected_matches,
                "reason": (
                    "Классификатор уверенно исключил публикацию, но при поиске найдено возможное совпадение. "
                    "Вручную проверьте, что в публикации и регламенте описано одно и то же действие."
                ),
            }
        if evidence is not None and (not evidence.publication or not any(evidence.clause.values())):
            reason = mapping_draft.reason
        elif (
            state.get("review_trigger")
            and outcome.decision == "needs_review"
            and not outcome.rejected_matches
            and not outcome.action_replaced
        ):
            reason = f"{state['review_trigger']} Нужна ручная проверка."
        elif (
            self.prompt_version in GROUNDED_PROMPT_VERSIONS
            and mapping_draft.decision == "needs_review"
            and not outcome.rejected_matches
            and not outcome.action_replaced
        ):
            reason = "Нужна ручная проверка адресата требования и его связи с пунктами регламента."
        elif outcome.decision == "needs_review" and not reason:
            reason = state.get("preliminary_reason") or "Требуется ручная проверка специалистом."

        summary = outcome.checked_summary(mapping_draft.summary)
        if mapping_draft.decision == "irrelevant" and outcome.decision == "needs_review":
            # Отсутствие прямого совпадения с пунктами не отменяет связь с профилем.
            summary = "Связь публикации с процессами компании требует ручной проверки."

        matches = outcome.matches
        independent_evidence = ()
        if (
            self.prompt_version in RECOVERY_PROMPT_VERSIONS
            and outcome.decision == "needs_review"
            and not matches
            and evidence is not None
            and not (
                state.get("review_trigger")
                and classification is not None
                and classification.confidence > self._irrelevant_threshold
            )
        ):
            if self.prompt_version in ALTERNATE_PAIR_PROMPT_VERSIONS and mapping_draft.decision != "irrelevant":
                recovery = recover_alternate_pair(
                    publication=publication,
                    regulation_version=snapshot,
                    packet=evidence,
                    primary_matches=mapping_draft.matches,
                    rejected=outcome.rejected_matches,
                    version=self.prompt_version,
                )
            else:
                recovery = None
            if recovery is None:
                recovery = recover_one_condition(
                    publication=publication,
                    regulation_version=snapshot,
                    packet=evidence,
                    primary_matches=mapping_draft.matches,
                )
            if recovery is not None:
                matches = (recovery.match,)
                independent_evidence = (recovery.evidence,)
                label = (
                    "Найдена другая дословная пара для ручной проверки."
                    if recovery.evidence.method == "alternate_process"
                    else "Отдельная проверка условия."
                )
                reason = " ".join(filter(None, (reason, f"{label} {recovery.reason}")))

        profile = state["profile"]
        if (
            self.prompt_version in SCOPE_DISCLOSURE_PROMPT_VERSIONS
            and outcome.decision == "needs_review"
            and not matches
            and not independent_evidence
            and not outcome.rejected_matches
            and publication.extraction_status == "ok"
            and _bank_profile(profile)
            and (
                (
                    len(publication.text) <= self._max_publication_chars
                    and confirmed_context_only(publication.title, publication.text, profile)
                )
                or (
                    self.prompt_version == GENRE_SCOPE_PROMPT_VERSION
                    and confirmed_offtopic_without_match(publication, profile)
                )
            )
        ):
            return {
                "processing_status": "completed",
                "decision": "irrelevant",
                "summary": "Публикация не содержит подтверждённого изменения процессов профиля.",
                "matches": (),
                "rejected_matches": outcome.rejected_matches,
                "reason": "Информационный материал, без подтверждённого изменения процессов профиля.",
            }

        return {
            "processing_status": "completed",
            "decision": outcome.decision,
            "summary": summary,
            "matches": matches,
            "rejected_matches": outcome.rejected_matches,
            "reason": reason,
            "independent_evidence": independent_evidence,
        }

    def _node_finalize(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Сборка финального неизменяемого `AnalysisResult` с проверкой всех инвариантов."""
        publication = state["publication"]
        snapshot = state.get("regulation_snapshot")
        processing_status = state.get("processing_status", "failed")

        if processing_status == "failed":
            result = AnalysisResult(
                publication_id=publication.publication_id,
                revision=publication.revision,
                title=publication.title,
                source=publication.source,
                source_url=publication.source_url,
                published_on=publication.published_on,
                processing_status="failed",
                decision=None,
                topic=state.get("topic"),
                summary=None,
                reason=None,
                regulation_version=snapshot.version if snapshot is not None else None,
                model=state.get("model_used"),
                prompt_version=self._prompts.prompt_version,
                matches=(),
                rejected_matches=(),
                error_message=state.get("error_message") or "Неизвестная ошибка анализа.",
            )
            return {"result": result}

        result = AnalysisResult(
            publication_id=publication.publication_id,
            revision=publication.revision,
            title=publication.title,
            source=publication.source,
            source_url=publication.source_url,
            published_on=publication.published_on,
            processing_status="completed",
            decision=state.get("decision"),
            topic=state.get("topic"),
            summary=state.get("summary"),
            reason=state.get("reason"),
            regulation_version=snapshot.version if snapshot is not None else None,
            model=state.get("model_used"),
            prompt_version=self._prompts.prompt_version,
            matches=state.get("matches", ()),
            rejected_matches=state.get("rejected_matches", ()),
            error_message=None,
        )
        return {"result": ground_summary(result)}

    # ------------------------------------------------------------------
    # Маршрутизаторы условных рёбер графа
    # ------------------------------------------------------------------

    @staticmethod
    def _route_after_check_input(
        state: AnalysisGraphState,
    ) -> Literal["finalize", "classify"]:
        if state.get("processing_status") == "completed":
            return "finalize"
        return "classify"

    @staticmethod
    def _route_after_classify(
        state: AnalysisGraphState,
    ) -> Literal["finalize", "retrieve_clauses"]:
        if state.get("processing_status") in ("failed", "completed"):
            return "finalize"
        return "retrieve_clauses"

    @staticmethod
    def _route_after_retrieve(
        state: AnalysisGraphState,
    ) -> Literal["finalize", "map_and_summarize"]:
        if state.get("processing_status") == "failed":
            return "finalize"
        return "map_and_summarize"

    @staticmethod
    def _route_after_mapping(
        state: AnalysisGraphState,
    ) -> Literal["finalize", "validate_matches"]:
        if state.get("processing_status") == "failed":
            return "finalize"
        return "validate_matches"


def _build_search_queries(
    publication: PublicationInput,
    classification: ClassificationDraft | None,
) -> list[str]:
    """Сформировать дедуплицированный список поисковых запросов для RAG в Chroma."""
    raw_queries: list[str] = []
    if classification is not None:
        raw_queries.extend(classification.search_queries)
        raw_queries.append(f"{classification.topic}. {publication.title}")
    else:
        raw_queries.append(publication.title)

    # Добавляем короткий фрагмент текста как запасной запрос, если LLM не выдала search_queries.
    if classification is None or not classification.search_queries:
        snippet = publication.text.strip()[:400]
        if snippet:
            raw_queries.append(f"{publication.title}\n{snippet}")

    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw_queries:
        cleaned = item.strip()
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            deduped.append(cleaned)
    return deduped
