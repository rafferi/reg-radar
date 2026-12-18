"""Suppress positively identified out-of-scope genres only without a match."""

import re
from urllib.parse import urlsplit

from radar.analysis.schemas import CompanyProfile, PublicationInput
from radar.analysis.truncated_scope import (
    _CARD_PROFILE,
    _KEEP_DOC,
    _KEEP_PROFILE,
    _TRANSFER_PROFILE,
    _plain,
)

_WATCH = re.compile(
    r"\b(?:финансов\w+ платформ\w*|маркетплейс\w*|инсайдер\w*|финансов\w+ грамотност\w*|мошенническ\w+ схем\w*)\b"
)
_BANK_DUTY = re.compile(
    r"\b(?:банк(?:и|ам|у)?(?! россии)|кредитн\w+ организаци\w+)\b[^.!?;]{0,70}"
    r"\b(?:обязан\w*|долж\w*|рекомендовано|запрещено|не вправе|следует)\b"
)
_DUTY = re.compile(
    _BANK_DUTY.pattern
    + r"|\b(?:вступ\w*\s+в\s+силу|нов\w+\s+требовани\w*|обязыва\w*|проект\s+указани\w*|должен|должна|должны)\b"
)
_PAST_PAYMENT_TITLE = re.compile(
    r"\b(?:пришелся|пришлась|пришлось|пришлись|составил\w*)\b[^.!?;]{0,85}\b(?:оплат\w*|перевод\w*|платеж\w*)\b"
)
_NEW_PAYMENT_RULE = re.compile(
    r"\b(?:установ\w*|введ\w*|ввод\w*|измен\w*)\s+(?:нов\w+\s+)?(?:порядок|правил\w*|требовани\w*)\b"
)
_PAST = re.compile(
    r"\b(?:совершено|составил\w*|отразил\w*|предотвратил\w*|компенсировал\w*|вырос\w*|снизил\w*)\b"
)
_NUMBER = re.compile(r"\b\d+(?:[,.]\d+)?\s*(?:млн|млрд|тыс|%)")


def confirmed_offtopic_without_match(publication: PublicationInput, profile: CompanyProfile) -> str | None:
    u = urlsplit(publication.source_url)
    if (
        publication.extraction_status != "ok"
        or u.scheme != "https"
        or u.hostname not in {"www.cbr.ru", "cbr.ru"}
        or publication.source.casefold() not in {"cbr", "банк россии"}
        or len(publication.text) > 250_000
        or "\ufffd" in publication.text
    ):
        return None
    watch = _plain(" ".join((profile.description, *profile.work_areas, *profile.focus_areas)))
    if not (_CARD_PROFILE.search(watch) and _TRANSFER_PROFILE.search(watch)):
        return None
    if _KEEP_PROFILE.search(watch) or _WATCH.search(watch):
        return None
    title, body = map(_plain, (publication.title, publication.text))
    lead = body[:2100]
    path = u.path.casefold()
    if not _KEEP_DOC.search(title + " " + body):
        if path.startswith("/hd_base/") and (
            ("валютного свопа" in title and "ставк" in title and "дата ставка" in lead)
            or ("ruonia" in title and ("индекс" in title or "индикатор" in title) and "ставк" in lead)
        ):
            return "wholesale_interest_rate"
        if "инсайдерск" in title and "информация" in title and "перечень инсайдерской информации" in lead:
            return "insider_disclosure"
        if (
            "оператор" in title
            and "финансовых платформ" in title
            and "финансовые маркетплейсы" in lead
            and "рекомендации операторам финансовых платформ" in lead
            and not _BANK_DUTY.search(body)
        ):
            return "different_regulated_actor"
    if not _DUTY.search(body):
        if (
            _PAST_PAYMENT_TITLE.search(title)
            and "безналичн" in title
            and "приходилось" in lead
            and "было оплачено" in lead
            and len(_NUMBER.findall(lead)) >= 3
            and not _NEW_PAYMENT_RULE.search(body)
        ):
            return "past_payment_statistics"
        if (
            path.startswith("/information_security/pmp/typical_fraudulent_schemes/")
            and "мошеннические схемы" in lead
            and "признаки мошенничества" in lead
        ):
            return "consumer_advice"
        if (
            len(body) < 6000
            and "итоги" in title
            and "мошенничеств" in title
            and len(_NUMBER.findall(body)) >= 3
            and len(_PAST.findall(body)) >= 3
        ):
            return "past_fraud_statistics"
    return None
