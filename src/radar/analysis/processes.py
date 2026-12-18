"""Признаки для ранжирования пунктов и проверки предмета операции в analysis-v6."""

import re
from collections.abc import Iterable, Mapping

from radar.analysis.roles import (
    complaint_evidence_kind,
    conditional_applicability,
    explicit_card_issuance,
    has_claim_processing_evidence,
    has_dispute_notification_condition,
    has_v10_dispute_notice_condition,
)
from radar.analysis.schemas import CompanyProfile
from radar.regulation.schemas import ClauseSearchHit

_ISSUE = "выпуск карт"
_CLAIM = "работа с обращениями"
_CARD_REPORT = "передача сведений о картах"
_CARD = r"(?:(?:банковск|платежн|дебетов|кредитн)\w+ )?карт(?:у|а|ы|е|ой|ам|ами|ах)?\b"
_ISSUANCE = re.compile(rf"\b(?:выпус[кт]\w*|оформ\w*|выдач\w*|выда(?:ть|ет|ют)) {_CARD}")
_ACCOUNTING = re.compile(rf"\b(?:учет\w*|реестр\w*) (?:выпущенных )?{_CARD}")
_CARD_DATA = re.compile(rf"\b(?:сведени\w+|информаци\w+|данны\w+) о (?:выпущенных )?{_CARD}")
_TRANSFER_DATA = re.compile(r"\b(?:переда|направ|предостав|отправ|представ|выгру)\w*")
_CLAIMS = re.compile(
    r"\b(?:регистр\w*|зарегистр\w*|рассмотр\w*|рассматр\w*|прием\w*|приня\w*|ответ\w*|отвеч\w*|"
    r"урегулир\w*|подач\w*)\b(?:[ /-]+\w+){0,4}[ /-]+(?:жалоб|обращени|претензи|заявлени)\w*"
    r"|\b(?:урегулир\w* спорн\w+ (?:операци|платеж|списан)\w*|диспут сбп|"
    r"заяв\w* о (?:мошенническ|несанкционированн|спорн)\w+ (?:перевод|операци|списан)\w*)"
)
# Передача заявления во внешнее ведомство и рассмотрение претензии внутри банка различаются.
_EXTERNAL = re.compile(r"\b(?:пере)?направ\w* (?:заявлени|жалоб|обращени)\w* .{0,55}в банк россии\b")
_REGULATOR = re.compile(r"^(?:сам )?банк россии [^.!?]{0,65}?(?:регистри|рассмотр)\w*")
_SITE = re.compile(r"\b(?:страниц\w+|сайт\w*|раздел\w*)\b.{0,120}(?:срок\w* рассмотрени|ссылк\w*)")


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def processes(text: str) -> set[str]:
    """Распознаём сочетания действия и объекта, без номеров пунктов и заголовков."""
    text = _plain(text)
    result = set()
    if _ISSUANCE.search(text):
        result.add(_ISSUE)
    if _CLAIMS.search(text) and not (_EXTERNAL.search(text) or _REGULATOR.search(text) or _SITE.search(text)):
        result.add(_CLAIM)
    if (_ACCOUNTING.search(text) or _CARD_DATA.search(text)) and _TRANSFER_DATA.search(text):
        result.add(_CARD_REPORT)
    return result


def evidence_by_process(excerpts: Mapping[str, str]) -> dict[str, list[str]]:
    evidence: dict[str, list[str]] = {}
    for ref, text in excerpts.items():
        if "?" in text:
            continue
        for process in processes(text):
            evidence.setdefault(process, []).append(ref)
    for refs in evidence.values():
        refs.sort(
            key=lambda ref: not re.search(r"\b(?:обязан\w*|долж\w*|вправе)\b", excerpts[ref], re.IGNORECASE)
        )
    return evidence


def rank_hits(hits: Iterable[ClauseSearchHit], evidence: Mapping[str, list[str]]) -> list[ClauseSearchHit]:
    """Предпочесть кандидата с подтверждением в тексте при близких оценках Chroma."""

    def score(hit: ClauseSearchHit) -> float:
        aligned = not processes(hit.text).isdisjoint(evidence)
        return hit.score + (0.10 if aligned else 0.0)

    return sorted(hits, key=score, reverse=True)


def _expected_processes(clause_quote: str, clause_text: str) -> set[str]:
    expected = processes(clause_quote)
    if not expected:
        # Цитата может опустить объект, например ссылаться только на сроки передачи.
        full = processes(clause_text)
        if len(full) == 1:
            expected = full
    return expected


def review_only_reason(publication_quote: str, clause_quote: str, clause_text: str) -> str | None:
    expected = _expected_processes(clause_quote, clause_text)
    if not expected:
        return None
    return conditional_applicability(
        publication_quote,
        issuance=_ISSUE in expected,
        disputes=_CLAIM in expected and has_dispute_notification_condition(publication_quote, clause_quote),
        claims=_CLAIM in expected,
    )


def v10_claim_basis(publication_quote: str, clause_quote: str, clause_text: str) -> str | None:
    if _CLAIM not in _expected_processes(clause_quote, clause_text):
        return None
    if has_dispute_notification_condition(publication_quote, clause_quote) or has_v10_dispute_notice_condition(
        publication_quote, clause_quote
    ):
        return "notice_condition"
    return complaint_evidence_kind(publication_quote)


def process_issue(
    publication_quote: str,
    clause_quote: str,
    clause_text: str,
    *,
    contextual_evidence: bool = False,
    verified_claim_basis: bool = False,
    verified_issuance_basis: bool = False,
) -> str | None:
    """Узкоспециализированный пункт не должен проходить по общей фразе о банке."""
    expected = _expected_processes(clause_quote, clause_text)
    supported = processes(publication_quote)
    if contextual_evidence:
        if explicit_card_issuance(publication_quote):
            supported.add(_ISSUE)
        if has_claim_processing_evidence(publication_quote) or has_dispute_notification_condition(
            publication_quote, clause_quote
        ):
            supported.add(_CLAIM)
    if verified_claim_basis:
        supported.add(_CLAIM)
    if verified_issuance_basis:
        supported.add(_ISSUE)
    if expected and expected.isdisjoint(supported):
        return f"В выдержке из публикации не подтверждён процесс «{', '.join(sorted(expected))}»."
    if (
        _CARD_REPORT in expected
        and _ACCOUNTING.search(_plain(clause_text))
        and not _ACCOUNTING.search(_plain(publication_quote))
    ):
        return "В публикации не указана передача данных в систему учёта карт."
    return None


_AUTHORITY = re.compile(
    r"\b(?:в (?:полици\w+|правоохранительн\w+ орган\w*|прокуратур\w*)|орган\w* внутренних дел)\b"
)
_REGULATOR_DESTINATION = re.compile(r"\b(?:в банк россии|регулятору|в цб(?: рф)?)\b")
_COPY_OF_REPLY = re.compile(r"\bкопи[яиюей]\s+(?:\w+\s+){0,2}ответ\w*\b")
_SITE_LINK = re.compile(r"\b(?:размещ\w*|опубликов\w*) (?:\w+ ){0,3}ссыл\w*")


def recommendation_issue(publication_quote: str, clause_quote: str, action: str) -> str | None:
    """Нельзя заменять внутреннего получателя заявления ведомством или придумывать адресата."""
    action = _plain(action)
    publication_quote = _plain(publication_quote)
    clause_quote = _plain(clause_quote)
    if (
        _CLAIM in processes(clause_quote)
        and _AUTHORITY.search(publication_quote)
        and not _AUTHORITY.search(clause_quote)
    ):
        return "Заявление в государственный орган не подтверждает порядок работы с жалобой внутри организации."
    for pattern, subject in (
        (_COPY_OF_REPLY, "направление копии ответа"),
        (_REGULATOR_DESTINATION, "направление в Банк России"),
        (_AUTHORITY, "обращение в правоохранительные органы"),
        (_SITE_LINK, "размещение ссылки"),
    ):
        if pattern.search(action) and not (pattern.search(publication_quote) or pattern.search(clause_quote)):
            return f"В рекомендации указано {subject}. Подтверждения в цитатах нет."
    return None


def profile_review(profile: CompanyProfile, text: str) -> bool:
    """Тарифы и условия операций в ответах клиентам могут требовать проверки без нового требования."""
    areas = _plain(" ".join((profile.description, *profile.work_areas)))
    body = _plain(text)
    if (
        "перевод" in areas
        and re.search(r"\b(?:сбп|систем\w+ быстрых платежей)\b", body)
        and re.search(r"\b(?:лимит\w*|сумм\w*|млн|тыс\.?|рублей)\b", body)
        and re.search(r"\b(?:перевод|перевест|переводит)\w*", body)
    ):
        return True
    return bool(
        re.search(rf"\b{_CARD}", areas)
        and re.search(rf"\b{_CARD}", body)
        and re.search(r"\b(?:комисси\w*|тариф\w*)\b", body)
        and re.search(r"\b(?:сняти\w+|выдач\w+ наличн\w+|банкомат\w*)\b", body)
    )
