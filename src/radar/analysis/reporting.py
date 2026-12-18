"""Distinguish descriptive issuance statistics from eligibility conditions."""

import re

_AGE = re.compile(r"\b(?:до|с|от) (?:[0-9]{1,3}|шести|четырнадцати|восемнадцати) лет\b")
_CARD = re.compile(r"\bкарт(?:а|у|ы|е|ой|ам|ами|ах)?\b")
_TREND = re.compile(
    r"\b(?:увеличил\w*|уменьшил\w*|сократил\w*|вырос\w*|снизил\w*|"
    r"рост|снижение|стали чаще|стали реже)\b"
)
_NORMATIVE = re.compile(
    r"\b(?:обяза\w*|долж\w*|вправе|нельзя|необходимо|требу\w*|"
    r"допуска\w*|разреш\w*|запрещ\w*|может|могут|можно|"
    r"услови\w*|ограничени\w*|регламент\w*|правил\w*|согласи\w*)\b"
)


def reports_age_cohort_without_rule(quote: str) -> bool:
    """Reject only an evident past trend without normative text in the exact quote."""
    text = " ".join(quote.casefold().replace("ё", "е").split())
    if _NORMATIVE.search(text):
        return False
    return any(
        _AGE.search(sentence) and _CARD.search(sentence) and _TREND.search(sentence)
        for sentence in re.split(r"(?<=[.!?;])\s+", text)
    )
