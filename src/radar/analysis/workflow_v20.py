"""Compare workflow evidence despite changes in document name or recipient wording."""

import re

from radar.analysis.complaint_workflow import (
    _DISPUTED_DEBIT,
    _INTERNAL,
    _NEGATED,
    _REGISTER_DISPUTE,
    _SECTIONS,
)

_EXTERNAL = re.compile(
    r"\b(?:в банк россии|в адрес банка россии|банку россии|регулятору|надзорному органу"
    r"|в центральный банк(?: российской федерации)?|центральному банку|в цб(?: рф)?)\b"
)
_COPY = re.compile(
    r"\b(?:(?:копи[яиюей]|скан\w*)\s+(?:[а-я-]+\s+){0,2}"
    r"(?:ответ\w*|уведомлени\w*|документ\w*)|уведомлени\w*)\b"
)
_SEND = re.compile(r"\b(?:направ\w*|отправ\w*|переда\w*|предостав\w*|получи\w*)\b")
_INCOMING = re.compile(
    r"\b(?:(?:не соглас\w*|нежелани\w*|отмен\w*)[^.!?;]{0,40}зачисл\w*"
    r"|возврат\w*[^.!?;]{0,70}входящ\w*\s+перевод\w*)\b"
)
_REQUEST = re.compile(r"\b(?:заявлени\w*|обращени\w*|запрос\w*)\b")
_CARD = re.compile(r"\b(?:выпуск\w*|выдач\w*|оформ\w*)\b[^.!?;]{0,45}\bкарт\w*\b")
_INTAKE = re.compile(r"\b(?:анкет\w*|подписан\w+\s+заявлени\w*)\b")
_CHECK = re.compile(r"\b(?:провер\w*|свер\w*)\b")
_BROKER = re.compile(r"\bброкер\w*\b[^.!?;]{0,120}\b(?:согласи\w*|брокерск\w+\s+счет\w*)\b")
_FRAUD_ATTRIBUTION = re.compile(
    r"\b(?:по словам|согласно заявлени\w*|как утвержда\w*)\s+(?:мошенник\w*|злоумышленник\w*|аферист\w*)\b"
)


def extra_evidence_conflict(source: str, clause: str) -> str | None:
    """Assess only the exact offered excerpts after ordinary quotation checks."""
    sections = _SECTIONS.split(source)
    direct_claim = any(
        _DISPUTED_DEBIT.search(s)
        and (_REGISTER_DISPUTE.search(s) or _INTERNAL.search(s))
        and not _NEGATED.search(s)
        for s in sections
    )
    if (
        _INTERNAL.search(clause)
        and not direct_claim
        and any(_EXTERNAL.search(s) and _COPY.search(s) and _SEND.search(s) for s in sections)
    ):
        return "Отправка копии или уведомления регулятору не доказывает передачу самой жалобы внутри банка."
    if (
        _DISPUTED_DEBIT.search(clause)
        and not direct_claim
        and any(_INCOMING.search(s) and _REQUEST.search(s) for s in sections)
    ):
        return "Обращение о входящем переводе не подтверждает работу с жалобой на спорное списание."
    if _CARD.search(clause) and _INTAKE.search(clause):
        direct_card = any(
            _CARD.search(s)
            and _INTAKE.search(s)
            and _CHECK.search(s)
            and not _FRAUD_ATTRIBUTION.search(s)
            and not _NEGATED.search(s)
            for s in sections
        )
        if not direct_card and _FRAUD_ATTRIBUTION.search(source):
            return "Слова мошенников не подтверждают требования к оформлению карты."
        if not direct_card and _CARD.search(source) and _BROKER.search(source):
            return "Согласие на брокерские услуги не подтверждает проверку документов при выпуске карты."
    return None
