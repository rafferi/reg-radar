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

from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from radar.core.logging import operation
from radar.analysis.llm import AnalysisLLM, LLMError
from radar.analysis.prompts import (
    DEFAULT_MAX_PUBLICATION_CHARS,
    DEFAULT_PROMPT_VERSION,
    PromptBundle,
    build_classify_user_message,
    build_mapping_user_message,
    load_prompt_bundle,
)
from radar.analysis.schemas import (
    AnalysisDecision,
    AnalysisResult,
    ClassificationDraft,
    ClauseMatch,
    CompanyProfile,
    MappingDraft,
    ProcessingStatus,
    PublicationInput,
    RejectedMatch,
)
from radar.analysis.validator import validate_mapping
from radar.regulation.schemas import ClauseSearchHit, RegulationVersion
from radar.regulation.store import RegulationStore, RegulationStoreError

DEFAULT_TOP_K = 5
DEFAULT_IRRELEVANT_CONFIDENCE_THRESHOLD = 0.80


class AnalysisGraphState(TypedDict, total=False):
    """Состояние, передаваемое между узлами LangGraph при анализе одной публикации."""

    # Входные параметры
    publication: PublicationInput
    profile: CompanyProfile
    requested_regulation_version: str | None

    # Промежуточные данные пайплайна
    classification: ClassificationDraft | None
    preliminary_decision: AnalysisDecision | None
    preliminary_reason: str | None
    regulation_snapshot: RegulationVersion | None
    candidates: tuple[ClauseSearchHit, ...]
    mapping_draft: MappingDraft | None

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
        self._graph = self._build_graph()

    @property
    def graph(self) -> Any:
        """Скомпилированный граф LangGraph (удобно для визуализации и отладки)."""
        return self._graph

    @property
    def prompt_version(self) -> str:
        return self._prompts.prompt_version

    def analyze(
        self,
        publication: PublicationInput,
        *,
        profile: CompanyProfile,
        regulation_version: str | None = None,
    ) -> AnalysisResult:
        """Выполнить полный пайплайн классификации, RAG-поиска и валидации для одной публикации."""
        initial_state: AnalysisGraphState = {
            "publication": publication,
            "profile": profile,
            "requested_regulation_version": regulation_version,
            "classification": None,
            "preliminary_decision": None,
            "preliminary_reason": None,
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
        with operation("analysis", publication.publication_id) as log:
            result = self._graph.invoke(initial_state)["result"]
            log.info("publication_id=%s revision=%s status=%s decision=%s matches=%d",
                     publication.publication_id, publication.revision,
                     result.processing_status, result.decision, len(result.matches))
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
        publication = state["publication"]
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
                "error_message": str(exc),
            }

        if draft.decision == "irrelevant" and len(publication.text) > self._max_publication_chars:
            return {
                "processing_status": "completed",
                "decision": "needs_review",
                "topic": draft.topic,
                "summary": "Требуется ручная проверка полного текста публикации.",
                "reason": "Классификатор получил только начало публикации из-за лимита длины.",
                "model_used": self._llm.model_name,
            }

        # High-recall правило: если модель сказала irrelevant с низкой уверенностью,
        # не отбрасываем публикацию молча — прогоняем через RAG и помечаем как needs_review.
        if draft.decision == "irrelevant" and draft.confidence < self._irrelevant_threshold:
            escalated_reason = (
                f"{draft.reason} (низкая уверенность классификатора "
                f"{draft.confidence:.2f} < {self._irrelevant_threshold:.2f} — "
                "выполнена дополнительная проверка по регламенту)."
            )
            escalated_draft = draft.model_copy(
                update={"decision": "needs_review", "reason": escalated_reason}
            )
            return {
                "classification": escalated_draft,
                "preliminary_decision": "needs_review",
                "preliminary_reason": escalated_reason,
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
                    raise RegulationStoreError(
                        f"Версия регламента '{requested_version}' не найдена."
                    )
                if snapshot.status not in ("active", "inactive"):
                    raise RegulationStoreError(
                        f"Версия регламента '{requested_version}' недоступна для поиска "
                        f"(статус: {snapshot.status})."
                    )
            else:
                snapshot = self._store.get_active_version()
                if snapshot is None:
                    raise RegulationStoreError(
                        "Нет активной версии регламента для RAG-поиска. "
                        "Сначала загрузите регламент через RegulationStore.upload_markdown()."
                    )

            queries = _build_search_queries(publication, classification)
            best_hits_by_clause: dict[str, ClauseSearchHit] = {}
            for query in queries:
                hits = self._store.search(
                    query,
                    top_k=self._top_k,
                    version=snapshot.version,
                )
                for hit in hits:
                    prev = best_hits_by_clause.get(hit.clause_id)
                    if prev is None or hit.score > prev.score:
                        best_hits_by_clause[hit.clause_id] = hit

            merged = sorted(
                best_hits_by_clause.values(),
                key=lambda item: item.score,
                reverse=True,
            )[: self._top_k]
            if not merged:
                raise RegulationStoreError(
                    f"Индекс Chroma для версии '{snapshot.version}' не вернул ни одного пункта."
                )
            return {
                "regulation_snapshot": snapshot,
                "candidates": tuple(merged),
            }
        except Exception as exc:  # noqa: BLE001 — ошибка поиска/версии фиксируется как failed
            return {
                "regulation_snapshot": snapshot,
                "processing_status": "failed",
                "decision": None,
                "error_message": f"Ошибка поиска по регламенту: {exc}",
            }

    def _node_map_and_summarize(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 4: GigaChat сопоставляет публикацию с кандидатами и формирует сводку + цитаты."""
        publication = state["publication"]
        profile = state["profile"]
        classification = state["classification"]
        candidates = state.get("candidates", ())
        assert classification is not None

        user_prompt = build_mapping_user_message(
            publication,
            profile,
            candidates,
            classification,
            max_publication_chars=self._max_publication_chars,
        )

        try:
            mapping_draft = self._llm.map_clauses(
                system_prompt=self._prompts.map_system,
                user_prompt=user_prompt,
            )
        except LLMError as exc:
            return {
                "processing_status": "failed",
                "decision": None,
                "model_used": self._llm.model_name,
                "error_message": str(exc),
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "processing_status": "failed",
                "decision": None,
                "model_used": self._llm.model_name,
                "error_message": f"Ошибка этапа сопоставления с регламентом: {exc}",
            }

        return {
            "mapping_draft": mapping_draft,
            "summary": mapping_draft.summary,
            "model_used": self._llm.model_name,
        }

    def _node_validate_matches(self, state: AnalysisGraphState) -> dict[str, Any]:
        """Узел 5: детерминированная проверка всех `clause_id` и обеих дословных цитат."""
        publication = state["publication"]
        mapping_draft = state["mapping_draft"]
        snapshot = state["regulation_snapshot"]
        preliminary_decision = state.get("preliminary_decision") or "relevant"
        assert mapping_draft is not None
        assert snapshot is not None

        outcome = validate_mapping(
            mapping_draft,
            publication=publication,
            regulation_version=snapshot,
            preliminary_decision=preliminary_decision,
            candidate_clause_ids={hit.clause_id for hit in state.get("candidates", ())},
        )

        reason = outcome.reason
        if outcome.decision == "needs_review" and not reason:
            reason = state.get("preliminary_reason") or "Требуется ручная проверка специалистом."

        return {
            "processing_status": "completed",
            "decision": outcome.decision,
            "matches": outcome.matches,
            "rejected_matches": outcome.rejected_matches,
            "reason": reason,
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
        return {"result": result}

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
