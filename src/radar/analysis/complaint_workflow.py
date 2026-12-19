"""Conservative separation of complaint operations with different recipients or objects."""

import re

_COPY_TO_SUPERVISOR = re.compile(
    r"\b(?:отправ\w*|направ\w*|переда\w*)\b[^.!?;]{0,110}\b(?:в (?:банк россии|центральный банк(?: российской федерации)?|цб рф)|регулятору|надзорному органу)"
    r"\s+копи[июй]\b"
    r"|\bкопи[июй]\s+(?:ответ\w*|уведомлени\w*|документ\w*)\b[^.!?;]{0,95}"
    r"\b(?:в (?:банк россии|центральный банк|цб рф)|регулятору|надзорному органу)\b"
)
_INBOUND_REFUSAL = re.compile(r"\bотказ\w*\s+от\s+зачислени\w*(?:\s+(?:денежн\w*\s+)?средств\w*)?\b")
_DISPUTED_DEBIT = re.compile(r"\b(?:спорн\w*|несанкционированн\w*|неправомерн\w*)\s+списани\w*\b")
_INTERNAL = re.compile(
    r"\b(?:переда\w*|направ\w*|маршрутизир\w*|перенаправ\w*)\s+"
    r"(?:(?:сам\w*|зарегистрированн\w*|входящ\w*|полученн\w*)\s+)?"
    r"(?:жалоб\w*|обращени\w*|претензи\w*|ее|его)\b[^.!?;]{0,95}"
    r"\b(?:в|во)\s+(?:внутренн\w*\s+)?(?:отдел\w*|служб\w*|подразделени\w*)\b"
)
_REGISTER_DISPUTE = re.compile(r"\b(?:регистрир\w*|зарегистрир\w*)\s+(?:жалоб\w*|обращени\w*|претензи\w*)\b")
_NEGATED = re.compile(r"\b(?:не|нельзя|запрещено|необходимо исключить)\b")
_SECTIONS = re.compile(r"[.!?;]+|\s+(?:затем|после чего|при этом)\s+")


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def complaint_workflow_conflict(publication_quote: str, clause_quote: str) -> str | None:
    """Only flag explicit conflicts; keep evidence that separately states the same operation."""
    source, clause = map(_plain, (publication_quote, clause_quote))
    local_route = bool(_INTERNAL.search(clause))
    disputed_debit = bool(_DISPUTED_DEBIT.search(clause))
    if not (local_route or disputed_debit):
        return None

    if local_route and _COPY_TO_SUPERVISOR.search(source):
        separate_routing = any(
            _INTERNAL.search(section) and not _NEGATED.search(section) for section in _SECTIONS.split(source)
        )
        if not separate_routing:
            return (
                "Отправка копии регулятору не подтверждает передачу самой жалобы во внутреннее подразделение."
            )
    if disputed_debit and _INBOUND_REFUSAL.search(source):
        separate_dispute = any(
            _DISPUTED_DEBIT.search(section)
            and (_REGISTER_DISPUTE.search(section) or _INTERNAL.search(section))
            and not _INBOUND_REFUSAL.search(section)
            and not _NEGATED.search(section)
            for section in _SECTIONS.split(source)
        )
        if not separate_dispute:
            return (
                "Заявление об отказе от зачисления не подтверждает порядок работы "
                "с жалобой на спорное списание."
            )
    return None
