"""Детерминированный Python-валидатор номеров пунктов и дословных цитат (Issue #5).

Защита от галлюцинаций LLM (правило №3 `AGENTS.md`, `architecture.md`, `specs/05-analysis.md`):
1. Проверяет, что каждый указанный `clause_id` реально существует в использованной `regulation_version`.
2. Проверяет, что `publication_quote` дословно присутствует в сохранённом тексте/заголовке публикации.
3. Проверяет, что `clause_quote` дословно присутствует в сохранённом тексте этого пункта регламента.
4. Отбрасывает тривиальные псевдоцитаты (короче минимального порога, например «.» или «и»).
5. Исключает любые неподтверждённые пункты и при любом расхождении переводит `decision`
   в `"needs_review"` с понятной причиной для специалиста.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
import re

from radar.analysis.schemas import (
    AnalysisDecision,
    ClauseMatch,
    MappingDraft,
    PublicationInput,
    RejectedMatch,
)
from radar.regulation.schemas import RegulationVersion

MIN_QUOTE_ALNUM_CHARS = 8

_WHITESPACE_RE = re.compile(r"\s+")
_ALNUM_RE = re.compile(r"[а-яa-z0-9]", re.IGNORECASE)
_OUTER_QUOTES = "\"'«»„“”"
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


def normalize_for_quote_match(text: str) -> str:
    """Нормализовать пробелы, переносы строк, типографские кавычки, тире и `ё`/`е`.

    Не выполняет нечёткий поиск — все слова и их порядок должны совпадать дословно.
    """
    translated = text.translate(_QUOTE_TRANSLATION)
    collapsed = _WHITESPACE_RE.sub(" ", translated).strip()
    return collapsed.casefold()


def quote_exists_in_source(quote: str, source_text: str) -> bool:
    """Проверить, что цитата не тривиальна и дословно содержится в исходном тексте."""
    norm_source = normalize_for_quote_match(source_text)
    if not norm_source:
        return False

    norm_quote = normalize_for_quote_match(quote)
    while len(norm_quote) >= 2 and norm_quote[0] == norm_quote[-1] and norm_quote[0] in ('"', "'"):
        norm_quote = norm_quote[1:-1].strip()
    if not norm_quote:
        return False

    # Защита от вырожденных цитат вида "." или "в", которые найдутся в любом тексте:
    # требуем минимум MIN_QUOTE_ALNUM_CHARS букв/цифр, если сам источник не короче.
    alnum_count = len(_ALNUM_RE.findall(norm_quote))
    source_alnum_count = len(_ALNUM_RE.findall(norm_source))
    required_alnum = min(MIN_QUOTE_ALNUM_CHARS, source_alnum_count)
    if alnum_count == 0 or alnum_count < required_alnum:
        return False

    return norm_quote in norm_source


def validate_mapping(
    draft: MappingDraft,
    *,
    publication: PublicationInput,
    regulation_version: RegulationVersion,
    preliminary_decision: AnalysisDecision = "relevant",
    candidate_clause_ids: Collection[str] | None = None,
) -> ValidationOutcome:
    """Сверить черновик с публикацией, версией регламента и переданными кандидатами поиска."""
    verified: list[ClauseMatch] = []
    rejected: list[RejectedMatch] = []
    seen_verified_keys: set[tuple[str, str, str]] = set()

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

        pub_ok = quote_exists_in_source(
            candidate.publication_quote, publication.text
        ) or quote_exists_in_source(candidate.publication_quote, publication.title)
        if not pub_ok:
            rejected.append(
                RejectedMatch(
                    clause_id=candidate.clause_id,
                    reason=(
                        f"Цитата из публикации для пункта '{candidate.clause_id}' "
                        "не подтверждается по сохранённому тексту публикации."
                    ),
                )
            )
            continue

        clause_ok = quote_exists_in_source(candidate.clause_quote, clause.text)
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

        dedup_key = (
            clause.clause_id,
            normalize_for_quote_match(candidate.publication_quote),
            normalize_for_quote_match(candidate.clause_quote),
        )
        if dedup_key in seen_verified_keys:
            continue
        seen_verified_keys.add(dedup_key)

        # Подставляем авторитетное название процесса из сохранённого пункта регламента.
        verified.append(
            ClauseMatch(
                clause_id=clause.clause_id,
                process=clause.process,
                publication_quote=candidate.publication_quote,
                clause_quote=candidate.clause_quote,
                action=candidate.action,
            )
        )

    reasons: list[str] = []
    if draft.reason:
        reasons.append(draft.reason)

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
            "Первичная классификация указала на возможную связь с профилем компании. "
            "Требуется ручная проверка."
        )

    # Любой отклонённый пункт/цитата переводит результат в needs_review.
    if rejected:
        decision = "needs_review"
        rejected_summary = "; ".join(item.reason for item in rejected)
        reasons.append(f"Исключены неподтверждённые ссылки: {rejected_summary}")

    # По критерию кейса значимая рекомендация обязана иметь хотя бы один подтверждённый пункт.
    if decision == "relevant" and not verified:
        decision = "needs_review"
        reasons.append(
            "Не удалось подтвердить ни один пункт регламента с обеими цитатами — "
            "требуется ручная проверка."
        )

    # Для irrelevant список matches обязан оставаться пустым.
    final_matches = () if decision == "irrelevant" else tuple(verified)
    final_reason = " ".join(reasons).strip() or None

    return ValidationOutcome(
        decision=decision,
        matches=final_matches,
        rejected_matches=tuple(rejected),
        reason=final_reason,
    )
