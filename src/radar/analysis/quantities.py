"""Check quantities only against the two verified excerpts for this recommendation."""

import re
import unicodedata

# Do not join a value from one quote to the unit or comparison from another.
# '15 рабочих дней', '15 дней' and '15 календарных дней' are different claims.
_BOUND = re.compile(
    r"(?:(?<!\w)(?:(?:не )?(?:более|менее|больше|меньше|позже|позднее|ранее|превышает)|"
    r"свыше|максимум|минимум|до|от|с|в течение)|[<>≤≥]=?)\s*$"
)
_DATE = (
    r"\d{1,2}[./]\d{1,2}[./]\d{4}|\d{4}-\d\d-\d\d|"
    r"\d{1,2} (?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)"
    r"(?: \d{4})?"
)
_AMOUNT = r"(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?"
_CURRENCY = r"(?:рубл\w*|руб|доллар\w*|евро|копе\w*|[₽$€])"
_UNIT = (
    r"(?:(?:банковск|рабоч|календарн|операционн)\w* )?"
    r"(?:день|дня|дней|дню|дни|сутки|суток|час\w*|минут\w*|недел\w*|месяц\w*|квартал\w*|год\w*|лет)"
    rf"|(?:тысяч\w*|тыс|миллион\w*|млн|миллиард\w*|млрд)(?:\.? ?{_CURRENCY})?|{_CURRENCY}"
    r"|процентн\w* пункт\w*|процент\w*|%|карт(?:а|ы|у)?|операци\w*|раз(?:а)?"
)
_QUANTITY = re.compile(rf"(?<!\w)(?:(?P<date>{_DATE})|(?P<value>[+-]?{_AMOUNT})\s*(?P<unit>{_UNIT}))(?!\w)")
_NUMBER_WORD = re.compile(
    r"\b(?:нол[ья]|нул[ья]|один|одн[ауо]|одного|одной|дв[ае]|двух|три|трех|четыре|четырех|"
    r"(?:пят|шест|сем|восем|девят|десят|одиннадцат|двенадцат|тринадцат|четырнадцат|"
    r"пятнадцат|шестнадцат|семнадцат|восемнадцат|девятнадцат|двадцат|тридцат)[ьи]|"
    r"сорок\w*|(?:пять|шесть|семь|восемь)десят|девяност\w*|сто|ста|двести|триста|"
    r"четыреста|\w+сот|полтор\w*|тысяч\w*|миллион\w*|миллиард\w*)\b"
)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е").replace("−", "-")
    return " ".join(text.split())


def _key(text: str, match: re.Match) -> tuple[str, str, str]:
    bound = _BOUND.search(text[: match.start()])
    value = match["date"] or match["value"].replace(" ", "").replace(",", ".")
    return (bound[0].strip() if bound else "", value, match["unit"] or "")


def unsupported_quantity(action: str, publication_quote: str, clause_quote: str) -> bool:
    """Fail closed for ambiguous shorthand, ranges, bare numbers and verbal amounts.

    The preferred action simply names what to check. Values remain visible in
    the quotations. No conversion of currencies, durations or calendar dates.
    """
    text = _normalize(action)
    if not any(ch.isnumeric() for ch in text) and not _NUMBER_WORD.search(text):
        return False
    sources = (_normalize(publication_quote), _normalize(clause_quote))
    available = {_key(source, m) for source in sources for m in _QUANTITY.finditer(source)}
    for match in _QUANTITY.finditer(text):
        if _key(text, match) not in available:
            return True
    rest = _QUANTITY.sub(" ", text)
    return any(ch.isnumeric() for ch in rest) or bool(_NUMBER_WORD.search(rest))
