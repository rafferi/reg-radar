"""Conservative full-text check for trimmed, clearly off-scope CBR documents."""

import re
import unicodedata
from urllib.parse import urlsplit

from radar.analysis.schemas import CompanyProfile, PublicationInput

_CARD_PROFILE = re.compile(r"\b(?:эмисси\w*|выпуск\w*|выдач\w*)\s+(?:платежн\w*\s+|банковск\w*\s+)?карт\w*\b")
_TRANSFER_PROFILE = re.compile(r"\bперевод\w*\s+денежн\w*\s+средств\b")
_KEEP_PROFILE = re.compile(
    r"\b(?:денежно[ -]кредитн\w*|макроэконом\w*|инфляц\w*| "
    r"инвестиц\w*|ценн\w+\s+бумаг\w*|репо|депозитар\w*|казначейств\w*|"
    r"собственн\w*\s+средств\w*|отраслев\w*\s+финансов\w*\s+поток\w*)\b".replace("| ", "|")
)
# Positive clues veto a no-alert result anywhere, including in an appendix or
# an omitted fragment. Do not collapse unknown genres into irrelevant.
_KEEP_DOC = re.compile(
    r"\b(?:платежн\w*|банковск\w*|дебетов\w*|кредитн\w*|расчетн\w*)\s+карт\w*\b"
    r"|\b(?:держател\w*|эмисси\w*|выдач\w*|выпуск\w*|реквизит\w*)\s+карт\w*\b"
    r"|\b(?:есупк|сбп|эквайринг\w*|чарджбэк\w*)\b"
    r"|\bэлектронн\w+\s+средств\w+\s+платеж\w*\b"
    r"|\b(?:перевод\w*|перечислени\w*)\b[^.!?;]{0,85}\bфизическ\w*\s+лиц\w*\b"
    r"|\b(?:спорн\w*|несанкционированн\w*|неправомерн\w*)\s+списани\w*\b"
    r"|\b(?:заявлени\w*|жалоб\w*|претензи\w*)\b[^.!?;]{0,100}\b(?:списани\w*|мошенничеств\w*|операци\w*\s+без\s+согласи\w*)\b"
    r"|\b(?:оплат\w*|сняти\w*\s+наличн\w*)\s+(?:банковск\w*\s+)?карт\w*\b"
    r"|\b(?:номер\w*|реквизит\w*)\s+(?:платежн\w*\s+)?карт\w*\b"
)
_KINDS = (
    (
        "macro_statistics",
        re.compile(
            r"\b(?:индикатор\w* денежно[ -]кредитн\w+ услови\w*|мониторинг\w* отраслев\w+ финансов\w+ поток\w*|"
            r"(?:динамик\w*|индекс\w*|уровн\w*) потребительск\w+ цен\b|сезонно сглаженн\w+ динамик\w*)"
        ),
        re.compile(
            r"\b(?:ставк\w+ денежн\w+ рынк\w*|индекс\w* потребительск\w+ цен\b|"
            r"отраслев\w+\s+финансов\w+\s+поток\w*|сезонн\w+ корректировк\w*)\b"
        ),
    ),
    (
        "securities_collateral",
        re.compile(r"\b(?:обеспечени\w* по операци\w+ репо|ценн\w+\s+бумаг\w*\b[^.!?]{0,95}\bобеспечени\w*)\b"),
        re.compile(r"\b(?:isin|регистрационн\w+\s+номер\s+выпуск\w*|поправочн\w+\s+коэффициент\w*)\b"),
    ),
    (
        "depository_capital",
        re.compile(r"\bкапитал\w*\s+цифров\w+\s+депозитари\w*\b"),
        re.compile(r"\b(?:собственн\w+\s+средств\w*|капитал\w*)\s+цифров\w+\s+депозитари\w*\b"),
    ),
)


def _plain(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(normalized.split())


def confirmed_truncated_offtopic(publication: PublicationInput, profile: CompanyProfile) -> str | None:
    """Do not infer relevance from a truncated prompt alone.

    This optional exception requires positive genre evidence in both title and
    lead, confirmed extraction, a narrowly scoped bank, and no operational
    card/customer-transfer/dispute signals in the *entire* extracted material.
    """
    url = urlsplit(publication.source_url)
    if (
        publication.extraction_status != "ok"
        or url.scheme != "https"
        or url.hostname not in {"www.cbr.ru", "cbr.ru"}
        or publication.source.casefold() not in {"cbr", "банк россии"}
        or len(publication.text) > 250_000
        or "\ufffd" in publication.text
    ):
        return None
    watch = _plain(" ".join((profile.description, *profile.work_areas, *profile.focus_areas)))
    if not (_CARD_PROFILE.search(watch) and _TRANSFER_PROFILE.search(watch)) or _KEEP_PROFILE.search(watch):
        return None
    title = _plain(publication.title)
    full = _plain(publication.text)
    for kind, head, lead in _KINDS:
        if head.search(title) and lead.search(full[:2000]) and not _KEEP_DOC.search(title + " " + full):
            return kind
    return None
