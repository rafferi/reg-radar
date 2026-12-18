"""Резюме из проверенных выдержек без повторной генерации текста моделью."""

import re

from radar.analysis.prompts import GROUNDED_PROMPT_VERSIONS
from radar.analysis.schemas import AnalysisResult, ClauseMatch

# Сокращаем только оформление ссылок. Условия, сроки и отрицания остаются на месте.
_SUMMARY_LIMIT = 420
_POINT = re.compile(r"(?:^|(?<=\. ))\d+(?:\.\d+)*[.)]\s+(?=[А-ЯЁ])")
_LAW = re.compile(
    r"\b(Федерального закона) от \d{1,2} [а-яё]+ \d{4} года (№ \d+-ФЗ)"
    r"(?: «[^«»]+»| [а-яё-]+ой [а-яё-]+»(?=\.))?"
)
_ALIAS = re.compile(r" \(далее [—–-] (?:Федеральный закон № \d+-ФЗ|[а-яё-]+(?: [а-яё-]+){0,3})\)")
_LEGAL_NOTE = re.compile(r" \( *ч\. [\d.]+ ст\. [\d.]+ Федерального закона № \d+-ФЗ *\)")


def _compact(quote: str) -> str:
    text = _POINT.sub("", " ".join(quote.split()))
    text = _LAW.sub(r"\1 \2", text)
    text = _ALIAS.sub("", text)
    return _LEGAL_NOTE.sub("", text)


def _review_focus(match: ClauseMatch) -> str:
    """Длинную норму нельзя обрывать до оговорки. Назвать предмет сверки без пересказа."""
    evidence = match.publication_quote.casefold()
    focus = []
    if re.search(r"\b(?:срок(?:а|и|ов|ом)?|в течение|в день)\b", evidence):
        focus.append("сроки")
    if re.search(r"\b(?:если|при условии|в случае)\b", evidence):
        focus.append("условия применения")
    if re.search(r"\b(?:кроме|за исключением)\b", evidence):
        focus.append("исключения")
    label = f"пункт {match.clause_id}"
    if len(match.process) <= 160:
        label += f" «{match.process}»"
    summary = f"Сверьте {label} с публикацией."
    if focus:
        items = ", ".join(focus[:-1]) + " и " + focus[-1] if len(focus) > 1 else focus[0]
        summary += f" В полной цитате проверьте {items}."
    return summary


def ground_summary(result: AnalysisResult) -> AnalysisResult:
    """Вызывать после проверки совпадений в графе и перед записью в БД."""
    if result.prompt_version not in GROUNDED_PROMPT_VERSIONS or result.processing_status != "completed":
        return result

    if result.decision == "irrelevant":
        summary = "Классификатор не нашёл прямой связи публикации с профилем компании."
        return result.model_copy(update={"summary": summary, "reason": summary})

    if result.decision == "needs_review":
        # Конкретная причина проверки (включая ошибки извлечения) остаётся в reason.
        return result.model_copy(update={"summary": "Публикация требует ручной проверки."})

    # Для relevant схема требует хотя бы одно проверенное совпадение.
    primary = result.matches[0]
    summary = _compact(primary.publication_quote)
    if not summary or len(summary) > _SUMMARY_LIMIT:
        summary = _review_focus(primary)
    return result.model_copy(update={"summary": summary, "reason": None})
