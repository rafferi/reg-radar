"""Conservative binding of relative deadlines to the same supported operation."""

import re
import unicodedata

_D = r"(?:день|дня|дню|днем|дне|дни|дней|суток|сутки)"
_KIND = r"(?:(?:рабоч|календарн|операционн|банковск)\w* )?"
_FOLLOW = rf"следующ\w* {_KIND}{_D}"
_ANCHOR = (
    r"(?:\s*,?\s*(?:следующ\w+ за|после|со дня|с момента|с даты|за)\s+"
    r"(?:дн\w*\s+)?(?:поступлени\w*|получени\w*|регистраци\w*|подач\w*|направлени\w*|выдач\w*)"
    r"(?:\s+(?:заявлени\w*|обращени\w*|документ\w*|жалоб\w*|уведомлени\w*))?)"
)
_RELATIVE = re.compile(
    rf"\b(?:(?:не позднее|не позже|до конца|до окончания|до) (?:{_FOLLOW}|{_KIND}{_D})"
    rf"|(?:на|в течение|в) {_FOLLOW}|(?:в|на) перв\w* {_KIND}{_D}|в тот же {_KIND}{_D}|сразу после (?:поступлени\w*|регистраци\w*|получени\w*|подач\w*|выдач\w*)(?: (?:заявлени\w*|обращени\w*|жалоб\w*|документ\w*))?"
    r"|в день (?:поступлени\w*|получени\w*|регистраци\w*|подач\w*)"
    r"(?:\s+(?:заявлени\w*|обращени\w*|документ\w*|жалоб\w*|уведомлени\w*))?"
    rf"|{_KIND}{_D},?\s+следующ\w+ за|незамедлительно|немедленно|без промедления)\b{_ANCHOR}?"
)
_OPS = {
    "register": re.compile(r"\b(?:регистрац\w*|регистрир\w*|зарегистрир\w*)\b"),
    "review": re.compile(r"\b(?:рассмотр\w*|рассматр\w*)\b"),
    "receive": re.compile(r"\b(?:принима\w*|прием\w*|приня\w*|получа\w*)\b"),
    "forward": re.compile(r"\b(?:переда\w*|направ\w*|отправ\w*)\b"),
    "reply": re.compile(r"\b(?:ответ\w*|отвеча\w*)\b"),
    "notify": re.compile(r"\b(?:уведом\w*|информир\w*|сообщ\w*)\b"),
    "issue": re.compile(r"\b(?:выдач\w*|выда(?:ет|ть|ют)|выпуск\w*)\b"),
    "refund": re.compile(r"\b(?:возврат\w*|возвра\w*|возмещ\w*)\b"),
    "check": re.compile(r"\b(?:сверя\w*|проверя\w*|проверку|проверки)\b"),
}
_CLAIM_BREAK = re.compile(r"(?<=[.!?;])\s+|,?\s+(?:и|а также|или)\s+что\s+")
_CONDITIONS = re.compile(r"\b(?:если|кроме|за исключением|при условии|в случае)\b.*$")
_NEGATE = re.compile(
    r"\b(?:не обяза\w*|не нуж\w*|не следует|не\s+(?:регистрир|рассматри|переда|направ|отвеч|выда)\w*|нельзя)\b"
)


def _plain(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("ё", "е").split())


def _claims(text: str):
    for section in _CLAIM_BREAK.split(_plain(text)):
        for term in _RELATIVE.finditer(section):
            # Remove temporal anchors before classifying the act. "Since registration"
            # is a clock trigger, not an instruction to register.
            remainder = _RELATIVE.sub(" ", section)
            ops = {name for name, rx in _OPS.items() if rx.search(remainder)}
            # A reply or notification sent to a recipient is not a workflow transfer.
            if "reply" in ops and re.search(r"\b(?:направ\w*|отправ\w*)\s+(?:\w+\s+){0,2}ответ\w*", remainder):
                ops.discard("forward")
            if "notify" in ops and re.search(
                r"\b(?:направ\w*|отправ\w*)\s+(?:\w+\s+){0,2}уведомлени\w*", remainder
            ):
                ops.discard("forward")
            condition = _CONDITIONS.search(section)
            yield (
                term.group().strip(),
                ops,
                condition.group().strip().rstrip(".;") if condition else "",
                section,
            )


def unsupported_relative_deadline(action: str, publication_quote: str, clause_quote: str) -> bool:
    """Use an exact same-clause temporal phrase and exactly one matching operation.

    Conservative: ambiguity, paraphrased bounds, coordinated operations with one
    shared deadline, and missing exceptions all require neutral wording for review.
    """
    proposed = list(_claims(action))
    if not proposed:
        return False
    supported = [item for quote in (publication_quote, clause_quote) for item in _claims(quote)]
    for term, ops, _, section in proposed:
        if len(ops) != 1 or _NEGATE.search(section):
            return True
        if not any(
            term == original
            and ops == source_ops
            and not _NEGATE.search(src)
            and (not condition or condition in section)
            for original, source_ops, condition, src in supported
        ):
            return True
    return False
