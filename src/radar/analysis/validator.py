"""Детерминированный Python-валидатор номеров пунктов и дословных цитат (Issue #5).

Защита от галлюцинаций LLM (правило №3 `AGENTS.md`, `architecture.md`, `specs/05-analysis.md`):
1. Проверяет, что каждый указанный `clause_id` реально существует в использованной `regulation_version`.
2. Проверяет цитату по основному тексту и исключает заголовки и вопросы.
3. Проверяет, что `clause_quote` дословно присутствует в сохранённом тексте этого пункта регламента.
4. Отбрасывает тривиальные псевдоцитаты (короче минимального порога, например «.» или «и»).
5. Исключает любые неподтверждённые пункты и при любом расхождении переводит `decision`
   в `"needs_review"` с понятной причиной для специалиста.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from itertools import pairwise

from radar.analysis.card_stage import (
    confirmed_card_stage,
    disclosure_without_stage,
    nonoperative_card_example,
)
from radar.analysis.client_conditions import (
    CLIENT_CONDITION_PROMPT_VERSION,
    client_condition_recovery_reason,
    independent_dispute_notice,
    is_only_fraud_attributed,
)
from radar.analysis.complaint_workflow import complaint_workflow_conflict
from radar.analysis.operations import operation_conflict
from radar.analysis.processes import (
    process_issue,
    recommendation_issue,
    review_only_reason,
    v10_claim_basis,
)
from radar.analysis.prompts import (
    CARD_STAGE_PROMPT_VERSIONS,
    CHECKED_PROMPT_VERSIONS,
    COMPLAINT_WORKFLOW_PROMPT_VERSIONS,
    GROUNDED_PROMPT_VERSIONS,
    OPERATION_PROMPT_VERSIONS,
    PARAPHRASE_GUARD_PROMPT_VERSIONS,
    PROCESS_PROMPT_VERSIONS,
    RECALL_PROMPT_VERSIONS,
    RELATIVE_DEADLINE_PROMPT_VERSIONS,
    SCOPE_DISCLOSURE_PROMPT_VERSIONS,
    SEPARATE_ACTION_PROMPT_VERSIONS,
    STATISTIC_GUARD_PROMPT_VERSION,
    describes_bank_action,
    is_customer_advice,
    publication_excerpts,
)
from radar.analysis.quantities import unsupported_quantity
from radar.analysis.relative_deadline import unsupported_relative_deadline
from radar.analysis.reporting import reports_age_cohort_without_rule
from radar.analysis.roles import (
    ACTOR_VALIDATION_PROMPT_VERSION,
    OPERATIVE_COMPLAINT_PROMPT_VERSION,
    actor_alignment_issue,
    explicit_actors,
)
from radar.analysis.schemas import (
    AnalysisDecision,
    ClauseMatch,
    MappingDraft,
    PublicationInput,
    RejectedMatch,
)
from radar.analysis.workflow_v20 import extra_evidence_conflict
from radar.regulation.schemas import RegulationVersion

MIN_QUOTE_ALNUM_CHARS = 8
NEUTRAL_REVIEW_ACTION = "Проверить применимость выдержки из публикации к указанному пункту регламента."

_WHITESPACE_RE = re.compile(r"\s+")
_ALNUM_RE = re.compile(r"[а-яa-z0-9]", re.IGNORECASE)
_INTRODUCE_ACTION = re.compile(
    r"(?:^|[.;:]\s+|,\s+|\bи\s+)(?:добавить|добавив|внедрить|внедрив|ввести|введя|включить|включив)\b",
    re.IGNORECASE,
)
# Только явно названная роль в начале предложения или в обороте «как оператор».
# Не принимаем упоминания получателя в косвенном падеже за исполнителя.
_OPERATOR = re.compile(
    r"(?:^|[.!?]\s+|\bкак\s+)(?:[\dз]+[.)]\s+)?оператор "
    r"(по [а-я-]+|[а-я-]+(?:ой|ей|ого|ых|их) [а-я-]+)\b"
)
_QUOTE_TRANSLATION = str.maketrans(
    {
        "«": '"',
        "»": '"',
        "„": '"',
        "“": '"',
        "”": '"',
        "’": "'",
        "‘": "'",
        "–": "-",
        "—": "-",
        "−": "-",
        "ё": "е",
        "Ё": "Е",
        "\u00a0": " ",
    }
)


@dataclass(frozen=True)
class ValidationOutcome:
    """Результат детерминированной проверки сырого ответа LLM."""

    decision: AnalysisDecision
    matches: tuple[ClauseMatch, ...]
    rejected_matches: tuple[RejectedMatch, ...]
    reason: str | None
    action_replaced: bool = False
    relative_deadline_replaced: bool = False

    def checked_summary(self, summary: str | None) -> str | None:
        """Не показывать как факт вывод, основание которого отклонила проверка."""
        if self.relative_deadline_replaced:
            return "Сверьте цитаты: заявленный срок не подтверждён для указанного действия."
        if self.action_replaced:
            return "Сверьте приведённые цитаты. Неподтверждённое числовое условие не включено в рекомендацию."
        if self.rejected_matches:
            return "Не все рекомендации удалось подтвердить. Сверьте основания с оригиналом публикации."
        return summary


def normalize_for_quote_match(text: str) -> str:
    """Нормализовать пробелы, переносы строк, типографские кавычки, тире и `ё`/`е`.

    Не выполняет нечёткий поиск — все слова и их порядок должны совпадать дословно.
    """
    translated = text.translate(_QUOTE_TRANSLATION)
    collapsed = _WHITESPACE_RE.sub(" ", translated).strip()
    return collapsed.casefold()


def _quote_pattern(quote: str, norm_source: str) -> re.Pattern[str] | None:
    norm_quote = normalize_for_quote_match(quote)
    while len(norm_quote) >= 2 and norm_quote[0] == norm_quote[-1] and norm_quote[0] in ('"', "'"):
        norm_quote = norm_quote[1:-1].strip()
    if not norm_quote or not norm_source:
        return None

    # Защита от вырожденных цитат вида "." или "в", которые найдутся в любом тексте:
    # требуем минимум MIN_QUOTE_ALNUM_CHARS букв/цифр, если сам источник не короче.
    alnum_count = len(_ALNUM_RE.findall(norm_quote))
    if not alnum_count or (
        alnum_count < MIN_QUOTE_ALNUM_CHARS and alnum_count < len(_ALNUM_RE.findall(norm_source))
    ):
        return None

    # «10 дней» внутри «110 дней» и части слов не являются точными совпадениями.
    left = r"(?<!\w)" if norm_quote[0].isalnum() else ""
    right = r"(?!\w)" if norm_quote[-1].isalnum() else ""
    return re.compile(left + re.escape(norm_quote) + right)


def quote_exists_in_source(quote: str, source_text: str) -> bool:
    """Проверить, что цитата не тривиальна и дословно содержится в исходном тексте."""
    source = normalize_for_quote_match(source_text)
    pattern = _quote_pattern(quote, source)
    return pattern is not None and pattern.search(source) is not None


def _publication_issue(quote: str, publication: PublicationInput) -> str | None:
    """Учитывать контекст каждого совпадения, даже если модель обрезала знак вопроса."""
    body = normalize_for_quote_match(publication.text)
    title = normalize_for_quote_match(publication.title)
    pattern = _quote_pattern(quote, body)
    issue = "не подтверждается по сохранённому тексту публикации."
    if pattern is None:
        return issue
    for match in pattern.finditer(body):
        fragment = match.group()
        if "?" in fragment or (
            not fragment.endswith((".", "!")) and re.match(r"[^.!?]*\?", body[match.end() :])
        ):
            issue = "взята из вопроса. Требуется цитата из ответа регулятора."
            continue
        if fragment.rstrip(".") == title.rstrip(".") or (
            fragment in title and body.startswith(title) and match.end() <= len(title)
        ):
            issue = "повторяет заголовок. Требуется основание из основного текста."
            continue
        return None
    return issue


def _operator_conflict(quote: str, clause_text: str) -> bool:
    """Разные явные названия операторов требуют проверки, даже при совпадении темы."""
    source_roles = set(_OPERATOR.findall(normalize_for_quote_match(quote)))
    clause_roles = set(_OPERATOR.findall(normalize_for_quote_match(clause_text)))
    return bool(source_roles and clause_roles and source_roles.isdisjoint(clause_roles))


def validate_mapping(
    draft: MappingDraft,
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    preliminary_decision: AnalysisDecision = "relevant",
    candidate_clause_ids: Collection[str] | None = None,
    prompt_version: str | None = None,
    max_publication_chars: int = 0,
    allowed_publication_quotes: Collection[str] | None = None,
    allowed_clause_quotes: Mapping[str, Collection[str]] | None = None,
    client_condition_recovery: bool = False,
) -> ValidationOutcome:
    """Сверить черновик с публикацией, версией регламента и переданными кандидатами поиска."""
    if client_condition_recovery and (
        prompt_version != CLIENT_CONDITION_PROMPT_VERSION or len(draft.matches) != 1
    ):
        raise ValueError("Independent client evidence requires one v11 candidate.")
    check_complaint_workflow = prompt_version in COMPLAINT_WORKFLOW_PROMPT_VERSIONS
    check_paraphrases = prompt_version in PARAPHRASE_GUARD_PROMPT_VERSIONS
    check_relative_deadline = prompt_version in RELATIVE_DEADLINE_PROMPT_VERSIONS
    precontract_disclosure = prompt_version in SCOPE_DISCLOSURE_PROMPT_VERSIONS
    card_stage_enabled = prompt_version in CARD_STAGE_PROMPT_VERSIONS
    separate_action = prompt_version in SEPARATE_ACTION_PROMPT_VERSIONS
    statistic_guard = separate_action or prompt_version == STATISTIC_GUARD_PROMPT_VERSION
    checked = prompt_version in CHECKED_PROMPT_VERSIONS
    if checked or prompt_version == CLIENT_CONDITION_PROMPT_VERSION:
        # Primary and preexisting matches must retain the exact v9 validation policy.
        prompt_version = ACTOR_VALIDATION_PROMPT_VERSION
    if client_condition_recovery and candidate_clause_ids is None:
        candidate_clause_ids = ()
    operative_claims = prompt_version == OPERATIVE_COMPLAINT_PROMPT_VERSION
    contextual = operative_claims or prompt_version == ACTOR_VALIDATION_PROMPT_VERSION
    if contextual:
        # A genuine v9 mapping supplies the exact rendered evidence on both sides.
        allowed_publication_quotes = () if allowed_publication_quotes is None else allowed_publication_quotes
        allowed_clause_quotes = {} if allowed_clause_quotes is None else allowed_clause_quotes
    review_notes: list[str] = []
    action_replaced = False
    relative_deadline_replaced = False
    verified: list[ClauseMatch] = []
    rejected: list[RejectedMatch] = []
    seen_verified_keys: set[tuple[str, str, str]] = set()
    allowed: set[str] | None = None
    has_bank_action = False
    if allowed_publication_quotes is not None:
        allowed = set(allowed_publication_quotes)
        has_bank_action = prompt_version in RECALL_PROMPT_VERSIONS and any(map(describes_bank_action, allowed))
    elif prompt_version in GROUNDED_PROMPT_VERSIONS:
        # В резюме допускаем только целые фрагменты. Подстрока может потерять
        # отрицание перед ней или исключение в конце предложения.
        parts = publication_excerpts(publication, max_publication_chars, prompt_version=prompt_version).values()
        has_bank_action = prompt_version in RECALL_PROMPT_VERSIONS and any(map(describes_bank_action, parts))
        allowed = set(parts)
        allowed.update(f"{first} {second}" for first, second in pairwise(parts))

    for candidate in draft.matches:
        clause = regulation_version.get_clause(candidate.clause_id)
        if clause is None:
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"Пункт '{candidate.clause_id}' отсутствует в версии регламента "
                        f"'{regulation_version.version}'."
                    ),
                )
            )
            continue

        if candidate_clause_ids is not None and clause.clause_id not in candidate_clause_ids:
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=f"Пункт '{candidate.clause_id}' не был передан модели среди кандидатов поиска.",
                )
            )
            continue

        issue = _publication_issue(candidate.publication_quote, publication)
        if not issue and allowed is not None and candidate.publication_quote not in allowed:
            issue = "не совпадает с полным фрагментом. Проверьте условия и исключения в оригинале."
        if not issue and has_bank_action and is_customer_advice(candidate.publication_quote):
            issue = "содержит совет клиенту. Требуется подтверждение действия банка."
        if issue:
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=f"Цитата из публикации для пункта '{candidate.clause_id}' {issue}",
                )
            )
            continue

        clause_ok = quote_exists_in_source(candidate.clause_quote, clause.text)
        if allowed_clause_quotes is not None and candidate.clause_quote not in allowed_clause_quotes.get(
            clause.clause_id, ()
        ):
            clause_ok = False
        if not clause_ok:
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"Цитата из регламента для пункта '{candidate.clause_id}' "
                        f"не подтверждается по тексту версии '{regulation_version.version}'."
                    ),
                )
            )
            continue

        operator_text = clause.text
        if contextual and _OPERATOR.search(normalize_for_quote_match(candidate.clause_quote)):
            # A different operator mentioned in another sentence of the clause
            # is not necessarily the one performing the action in this quote.
            operator_text = candidate.clause_quote
        if _operator_conflict(candidate.publication_quote, operator_text):
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"В публикации и пункте '{candidate.clause_id}' указаны разные роли оператора. "
                        "Проверьте, кто выполняет требование и как оно влияет на компанию."
                    ),
                )
            )
            continue

        publication_quote = normalize_for_quote_match(candidate.publication_quote)
        clause_quote = normalize_for_quote_match(candidate.clause_quote)
        context_note = review_only_reason(publication_quote, clause_quote, clause.text) if contextual else None
        verified_card_stage = False
        if card_stage_enabled:
            card_stage_note = confirmed_card_stage(
                publication_quote,
                clause_quote,
                precontract_disclosure=precontract_disclosure,
            )
            if card_stage_note and not is_only_fraud_attributed(publication.text, candidate.publication_quote):
                context_note = card_stage_note
                verified_card_stage = True
            elif precontract_disclosure and disclosure_without_stage(publication_quote, clause_quote):
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=f"Пункт '{candidate.clause_id}'. В выдержке из публикации не подтверждён процесс «преддоговорное оформление карты».",
                    )
                )
                continue
            elif nonoperative_card_example(publication_quote, clause_quote):
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=f"Пункт '{candidate.clause_id}'. Описание тарифа или мошеннического эпизода не подтверждает порядок оформления.",
                    )
                )
                continue
        if statistic_guard and context_note and reports_age_cohort_without_rule(publication_quote):
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=f"Пункт '{candidate.clause_id}'. Возрастная статистика не подтверждает условие оформления карты.",
                )
            )
            continue
        claim_basis = (
            v10_claim_basis(publication_quote, clause_quote, clause.text) if operative_claims else None
        )
        independent_notice = False
        if client_condition_recovery:
            context_note = client_condition_recovery_reason(
                candidate.publication_quote,
                candidate.clause_quote,
                clause.text,
            )
            if not context_note or is_only_fraud_attributed(publication.text, candidate.publication_quote):
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=(
                            f"Пункт '{candidate.clause_id}'. Самостоятельная выдержка не подтверждает "
                            "условие для клиента по тому же процессу."
                        ),
                    )
                )
                continue
            independent_notice = independent_dispute_notice(candidate.publication_quote, candidate.clause_quote)
        if claim_basis == "notice_condition":
            context_note = "Уведомление клиента приведено как условие возмещения, а не как действие сотрудника."
        elif claim_basis == "guidance":
            context_note = (
                context_note or "Приведена рекомендация по рассмотрению обращения, а не прямое требование."
            )
        if contextual:
            actor_issue = actor_alignment_issue(publication_quote, clause_quote)
            client_is_condition = bool(
                context_note
                and explicit_actors(publication_quote) == {"customer"}
                and explicit_actors(clause_quote) == {"company"}
            )
            if actor_issue and not client_is_condition:
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=f"Пункт '{candidate.clause_id}'. {actor_issue}",
                    )
                )
                continue
        if claim_basis == "missing":
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"Пункт '{candidate.clause_id}'. В выдержке нет подтверждённого действия "
                        "по приёму, регистрации, рассмотрению или ответу на обращение."
                    ),
                )
            )
            continue
        if contextual or prompt_version in OPERATION_PROMPT_VERSIONS:
            conflict = operation_conflict(publication_quote, clause_quote, contextual_issuance=contextual)
            if not conflict and (contextual or prompt_version in PROCESS_PROMPT_VERSIONS):
                conflict = process_issue(
                    publication_quote,
                    clause_quote,
                    clause.text,
                    contextual_evidence=contextual,
                    verified_issuance_basis=verified_card_stage,
                    verified_claim_basis=independent_notice
                    or claim_basis in {"operative", "guidance", "notice_condition"},
                ) or recommendation_issue(publication_quote, clause_quote, candidate.action)
            if conflict:
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=f"Пункт '{candidate.clause_id}'. {conflict}",
                    )
                )
                continue

        if check_complaint_workflow:
            workflow_issue = complaint_workflow_conflict(publication_quote, clause_quote)
            if not workflow_issue and check_paraphrases:
                workflow_issue = extra_evidence_conflict(publication_quote, clause_quote)
            if workflow_issue:
                rejected.append(
                    RejectedMatch(
                        clause_id=candidate.clause_id,
                        reason=f"Пункт '{candidate.clause_id}'. {workflow_issue}",
                    )
                )
                continue

        relative_problem = check_relative_deadline and unsupported_relative_deadline(
            candidate.action,
            publication_quote,
            clause_quote,
        )
        unsupported = relative_problem or unsupported_quantity(
            candidate.action, publication_quote, clause_quote
        )
        neutralize = (
            separate_action
            and unsupported
            and draft.decision != "irrelevant"
            and bool(re.match(r"^(?:проверить|сверить)\b", candidate.action, re.IGNORECASE))
            and not _INTRODUCE_ACTION.search(candidate.action)
        )
        if unsupported and not neutralize:
            rejected.append(
                RejectedMatch(
                    clause_id=clause.clause_id,
                    reason=(
                        f"Пункт '{clause.clause_id}'. По двум цитатам нельзя подтвердить "
                        "число, единицу измерения или условие в рекомендации. Сверьте оригинал."
                    ),
                )
            )
            continue
        if checked and not re.match(r"^(?:проверить|сверить)\b", candidate.action, re.IGNORECASE):
            rejected.append(
                RejectedMatch(
                    clause_id=clause.clause_id,
                    reason=f"Пункт '{clause.clause_id}'. Действие требует проверки специалистом.",
                )
            )
            continue
        if _INTRODUCE_ACTION.search(candidate.action):
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"По пункту '{candidate.clause_id}' предложено ввести изменение. "
                        "Сначала нужно сверить требование с действующим порядком."
                    ),
                )
            )
            continue

        dedup_key = (clause.clause_id, publication_quote, clause_quote)
        if dedup_key in seen_verified_keys:
            continue
        seen_verified_keys.add(dedup_key)

        if context_note:
            review_notes.append(f"Пункт '{candidate.clause_id}'. {context_note}")
        if neutralize:
            action_replaced = True
            relative_deadline_replaced = relative_deadline_replaced or relative_problem
            issue_note = (
                "Срок из черновика не подтверждён для указанного действия;"
                if relative_problem
                else "Числовое условие из черновика не подтверждено;"
            )
            review_notes.append(
                f"Пункт '{candidate.clause_id}'. {issue_note} "
                "сохранены только две проверенные цитаты для ручной сверки."
            )
        # Подставляем авторитетное название процесса из сохранённого пункта регламента.
        verified.append(
            ClauseMatch(
                clause_id=clause.clause_id,
                process=clause.process,
                publication_quote=candidate.publication_quote,
                clause_quote=candidate.clause_quote,
                action=(NEUTRAL_REVIEW_ACTION if context_note or neutralize else candidate.action),
            )
        )

    reasons: list[str] = []
    decision: AnalysisDecision = draft.decision

    # Противоречивый ответ: модель назвала документ irrelevant, но всё же предложила пункты.
    if decision == "irrelevant" and draft.matches:
        decision = "needs_review"
        reasons.append(
            "Противоречивый ответ модели: указано 'irrelevant' при непустом списке пунктов — "
            "отправлено на ручную проверку."
        )

    # Ограниченный набор кандидатов не отменяет первичную оценку релевантности.
    if decision == "irrelevant" and preliminary_decision != "irrelevant":
        decision = "needs_review"
        reasons.append(
            "Первичная классификация указала на возможную связь с профилем компании. Требуется ручная проверка."
        )

    # Не повторяем обоснование отклонённой рекомендации или противоречивого решения.
    if draft.reason and not rejected and not action_replaced and decision == draft.decision:
        reasons.append(draft.reason)

    # Любой отклонённый пункт/цитата переводит результат в needs_review.
    if rejected:
        decision = "needs_review"
        rejected_summary = "; ".join(item.reason for item in rejected)
        reasons.append(f"Исключены неподтверждённые рекомендации. {rejected_summary}")

    if review_notes and draft.decision != "irrelevant":
        decision = "needs_review"
        for note in dict.fromkeys(review_notes):
            if not any(note in reason for reason in reasons):
                reasons.append(note)

    # По критерию кейса значимая рекомендация обязана иметь хотя бы один подтверждённый пункт.
    if decision == "relevant" and not verified:
        decision = "needs_review"
        reasons.append(
            "Не удалось подтвердить ни один пункт регламента с обеими цитатами — требуется ручная проверка."
        )

    # Для irrelevant список matches обязан оставаться пустым.
    final_matches = () if draft.decision == "irrelevant" else tuple(verified)
    final_reason = " ".join(reasons).strip() or None

    return ValidationOutcome(
        decision=decision,
        matches=final_matches,
        rejected_matches=tuple(rejected),
        reason=final_reason,
        action_replaced=action_replaced,
        relative_deadline_replaced=relative_deadline_replaced,
    )
