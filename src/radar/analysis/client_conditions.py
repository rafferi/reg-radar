"""Strict independent evidence eligibility. An eligible alternative is review-only."""

import re

from radar.analysis.roles import (
    explicit_actors,
    explicit_card_issuance,
    has_v10_dispute_notice_condition,
)

CLIENT_CONDITION_PROMPT_VERSION = "analysis-v11"

_MINOR = re.compile(
    r"\b(?:подрост\w+|несовершеннолетн\w+|ребен\w+)\b|"
    r"\b(?:с|от)\s+(?:[6-9]|1[0-7]|шести|четырнадцати)\s+лет\b|\bдо 18 лет\b"
)
_YOUTH_ANTECEDENT = re.compile(r"\b(?:подростк\w*|несовершеннолетн\w*|детей)\.$")
_AGE_AND_PRONOUN = re.compile(r"^(?:с|от) (?:[6-9]|1[0-7]|шести|четырнадцати) лет они\b")
_POSITIVE_CARD_PERMISSION = re.compile(
    r"\b(?:может|могут|можно|вправе|разрешено|допускается)\s+"
    r"(?:самостоятельно\s+)?(?:оформить|получить)\s+"
    r"(?:(?:банковск\w+|платежн\w+|дебетов\w+|дополнительн\w+)\s+){0,2}карт(?:у|ы)\b"
)
_PARENT_PERMISSION = re.compile(
    r"\b(?:с|при наличии)\s+(?:(?:письменн\w+|предварительн\w+)\s+){0,2}"
    r"(?:согласи(?:ем|я)|разрешени(?:ем|я))\s+(?:одного из )?"
    r"(?:родител\w+|законн\w+ представител\w+)\b"
)
_PREISSUANCE_SCOPE = re.compile(
    r"\b(?:до|перед|при)\s+(?:выпуск\w*|оформлени\w*|выдач\w*)\s+"
    r"(?:(?:банковск\w+|платежн\w+|дебетов\w+|нов\w+)\s+){0,2}карт(?:ы|у|е|ой|ам)?\b"
)
_PREISSUANCE_CHECK = re.compile(
    r"\b(?:провер\w*|свер\w*|подтвержда\w*)\b[^.!?;]{0,80}"
    r"\b(?:анкет\w*|заявлени\w*|документ\w*|согласи\w*|полномочи\w*)\b"
)
_PARENT_AS_ACTOR = re.compile(
    r"\b(?:родитель|родители|законный представитель|законные представители)\s+"
    r"(?:(?:может|могут|вправе|должен|должны)\s+)?(?:оформ\w*|получ\w*|пода\w*)\b"
)
_UNSAFE_SOURCE_CONTEXT = re.compile(
    r"\b(?:злоумышлен\w*|мошеннич\w*|мошенник\w*|обман\w*|поддел\w*|"
    r"не (?:может|могут|можно|вправе|разрешено|допускается)|нельзя)\b"
)
_FRAUD_ATTRIBUTION = re.compile(
    r"\b(?:мошенник\w*|аферист\w*|злоумышленник\w*)[^.!?;:]{0,45}"
    r"\b(?:утвержда\w*|обеща\w*|убежда\w*|уверя\w*|предлага\w*|сказа\w*|сообща\w*)"
    r"[^.!?;:]{0,30}(?::|\bчто)\s*[«\"„]*\s*$"
)
_EXTERNAL_ACTOR = re.compile(r"\b(?:банк россии|регулятор|цб рф|суд|страховщик)\b")
_NOTICE_TO_BANK = re.compile(
    r"\b(?:направлени\w+ клиентом (?:соответствующ\w+ )?уведомлени\w+ "
    r"(?:в банк(?! россии)|банку(?! россии)|кредитной организации|оператору по переводу денежных средств)|"
    r"клиент\s+(?:(?:обязан|должен)\s+)?уведом(?:ляет|ить)\s+"
    r"(?:банк(?! россии)|кредитную организацию|оператора по переводу денежных средств)|"
    r"клиент\s+(?:обязан|должен)\s+направить\s+"
    r"(?:в банк(?! россии)|кредитной организации|оператору по переводу денежных средств)"
    r"\s+уведомлени\w+)\b"
)
_REIMBURSEMENT_PURPOSE = re.compile(
    r"^для возмещени[яе]\s+[^.!?;]{0,95}\bопераци\w*\b[^.!?;]{0,35}\bбез согласия клиента\b"
)
_DISPUTED_OPERATION = re.compile(r"\b(?:спорн\w+|несанкционированн\w+)\s+(?:списани\w+|операци\w+|платеж\w+)\b")
_DISPUTE_HANDLING = re.compile(r"\b(?:регистр\w*|рассмотр\w*|рассматр\w*|обрабатыва\w*|принима\w*)\b")

_MINOR_REASON = (
    "Возраст и согласие родителей относятся к разрешению для клиента. "
    "Это повод проверить порядок оформления карты, а не подтверждённая обязанность банка."
)
_NOTICE_REASON = (
    "Уведомление клиента в банк или кредитную организацию связано с условием возмещения "
    "несанкционированной операции, а не с действием сотрудника."
)


def _normalize(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def _one_statement(text: str) -> bool:
    # A nearby question, a quoted fraud story, or a sentence fragment must not
    # be joined to make the age/role/condition appear explicit.
    return bool(
        0 < len(text) <= 600
        and text.endswith((".", '."', ".”", ".»"))
        and "?" not in text
        and ";" not in text
        and "!" not in text
        and not re.search(r"[.!?]\s+", text)
    )


def _allowed_source(text: str) -> bool:
    return (
        _one_statement(text)
        and not _UNSAFE_SOURCE_CONTEXT.search(text)
        and not _EXTERNAL_ACTOR.search(text)
        and "regulator" not in explicit_actors(text)
    )


def _minor_permission_statement(text: str) -> str | None:
    if _allowed_source(text):
        return text
    parts = re.split(r"(?<=\.)\s+", text)
    if len(parts) != 2:
        return None
    antecedent, permission = parts
    if (
        len(text) <= 600
        and len(antecedent) <= 170
        and not any(ch in antecedent for ch in ':«»"“”')
        and _allowed_source(antecedent)
        and _allowed_source(permission)
        and _YOUTH_ANTECEDENT.search(antecedent)
        and _AGE_AND_PRONOUN.search(permission)
    ):
        return permission
    return None


def _role_forbids_card_recovery(text: str) -> bool:
    return "company" in explicit_actors(text) or _PARENT_AS_ACTOR.search(text) is not None


def is_only_fraud_attributed(publication_text: str, excerpt: str) -> bool:
    """Don't promote a criminal's adjacent assertion to a regulator's statement."""
    source, needle = _normalize(publication_text), _normalize(excerpt)
    if not needle:
        return False
    occurrences = list(
        re.finditer(
            r"(?<!\w)" + re.escape(needle) + (r"(?!\w)" if needle[-1].isalnum() else ""),
            source,
        )
    )
    return bool(occurrences) and all(
        _FRAUD_ATTRIBUTION.search(source[max(0, found.start() - 150) : found.start()]) for found in occurrences
    )


def independent_dispute_notice(publication_excerpt: str, clause_excerpt: str) -> bool:
    source = _normalize(publication_excerpt)
    rule = _normalize(clause_excerpt)
    return bool(
        _allowed_source(source)
        and _NOTICE_TO_BANK.search(source)
        and _DISPUTE_HANDLING.search(rule)
        and (
            has_v10_dispute_notice_condition(source, rule)
            or (_REIMBURSEMENT_PURPOSE.search(source) and _DISPUTED_OPERATION.search(rule))
        )
    )


def client_condition_recovery_reason(
    publication_excerpt: str,
    clause_excerpt: str,
    clause_text: str,
) -> str | None:
    """Check semantics only: callers must still prove both exact P/R references."""
    source = _normalize(publication_excerpt)
    rule = _normalize(clause_excerpt)
    if not rule or rule not in _normalize(clause_text):
        return None
    permission = _minor_permission_statement(source)
    if (
        permission
        and not _role_forbids_card_recovery(permission)
        and _MINOR.search(permission)
        and _POSITIVE_CARD_PERMISSION.search(permission)
        and _PARENT_PERMISSION.search(permission)
        and explicit_card_issuance(rule)
        and _PREISSUANCE_SCOPE.search(rule)
        and _PREISSUANCE_CHECK.search(rule)
    ):
        return _MINOR_REASON
    if independent_dispute_notice(source, rule):
        return _NOTICE_REASON
    return None
