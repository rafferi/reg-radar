"""Recognize concrete pre-issuance stages, not a topic or proposed legal duty."""

import re

_CARD = r"(?:банковск\w+ |платежн\w+ |дебетов\w+ |нов\w+ ){0,3}карт(?:у|ы|а|е|ам)?\b"
_RULE_STAGE = re.compile(rf"\b(?:до|перед|при) (?:выпуск\w*|оформлени\w*|выдач\w*) {_CARD}")
_RULE_CHECK = re.compile(
    r"\b(?:провер\w*|свер\w*)\b[^.!?;]{0,90}\b(?:анкет\w*|заявлени\w*|документ\w*|согласи\w*)\b"
)
_BANK = re.compile(r"\b(?:банк(?:и|у|ам)?(?! росси[ия])|(?:кредитн\w+|финансов\w+) организаци\w*)\b")
_OPEN = re.compile(
    rf"\b(?:открыва(?:ет|ют)|открыть|оформля(?:ет|ют)|оформить|выпуска(?:ет|ют)) (?:им |клиентам? )?{_CARD}"
)
_DOC = re.compile(
    r"\b(?:убедиться|провер\w*|свер\w*)\b[^.!?;]{0,95}\b(?:документ\w*|анкет\w*|подписан\w+ заявлени\w*)\b"
)
_NEED = re.compile(r"\b(?:долж\w*|следует|надо|необходим\w*|обяза\w*|рекоменд\w*)\b")
_REFUSAL = re.compile(rf"\bбанки (?:отказывают|откажут) \w+[^.!?;]{{0,160}}\bв выдаче {_CARD}")
_CONDITION = re.compile(r"\b(?:если|при наличии|при отсутствии|информаци\w* о котор\w*|включенн\w*)\b")
_REMOTE = re.compile(r"\bдистанционн\w*\s+(?:взаимодейств\w*|оформ\w*|прием\w*)")
_INSTRUMENT = re.compile(r"\bдля выпуска (?:им )?национальн\w+ платежн\w+ инструмент\w*")
_GUIDE = re.compile(r"\b(?:банкам\s+(?:также )?рекомендовано|рекомендуем организовать)\b")
_NEGATES = re.compile(
    r"\b(?:не (?:надо|нужно|следует|требуется|провер\w*|рекоменду\w*|отказывают)|"
    r"отмен\w+ (?:требовани|обязанност)\w*)\b"
)
_ATTRIBUTED = re.compile(
    r"\b(?:мошенник\w*|аферист\w*|злоумышленник\w*)[^.!?;:]{0,55}"
    r"\b(?:утвержда\w*|обеща\w*|убежда\w*|предлага\w*|вел\w*|сказа\w*)\b"
)
_TABLE = re.compile(r"^(?:таблица \d|№ п/п|наименование услуги тарификация)\b")
_FRAUD_STORY = re.compile(r"\bна них оформля\w* карты\b[^.!?;]{0,95}\b(?:мошенник\w*|украденн\w*)\b")


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def _card_stage(quote: str) -> str | None:
    text = _plain(quote)
    if "?" in text or _TABLE.search(text) or _ATTRIBUTED.search(text) or _NEGATES.search(text):
        return None
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        if all(pattern.search(sentence) for pattern in (_BANK, _OPEN, _DOC, _NEED)):
            return (
                "В публикации описана проверка документов при оформлении карт. Сверьте условия с регламентом."
            )
        if _REFUSAL.search(sentence) and _CONDITION.search(sentence):
            return "Публикация указывает условие отказа в выдаче карты. Проверьте, затрагивает ли оно этап до выпуска."
        if all(pattern.search(sentence) for pattern in (_REMOTE, _INSTRUMENT, _GUIDE)) and re.search(
            r"\bплатежн\w+ карт\w*\b", sentence
        ):
            return "Описан рекомендованный дистанционный порядок выпуска карт, а не подтверждённая обязанность банка."
    return None


_CARD_DISCLOSURE = re.compile(
    r"\b(?:раскрыва\w*|доводить до сведения|предоставля\w*)\b[^.!?;]{0,115}"
    r"\bинформаци\w*\b[^.!?;]{0,115}\bуслови\w*\b[^.!?;]{0,115}"
    r"\b(?:банковск\w*|платежн\w*|расчетн\w*|дебетов\w*)\b[^.!?;]{0,35}\bкарт\w*\b"
)
_BEFORE_CONTRACT = re.compile(
    r"\b(?:до заключения|перед заключением|при заключении)\b[^.!?;]{0,42}\bдоговор\w*\b"
)
_FOLLOW_DISCLOSURE = re.compile(
    r"^(?:это позволит|это дает|такая информация позволяет|эти сведения позволяют)\b"
)


def _precontract(quote: str) -> str | None:
    p = _plain(quote)
    if "?" in p or _TABLE.search(p) or _ATTRIBUTED.search(p) or _NEGATES.search(p):
        return None
    lines = re.split(r"(?<=[.!?;])\s+", p)
    for i, sentence in enumerate(lines):
        if not (_BANK.search(sentence) and _NEED.search(sentence) and _CARD_DISCLOSURE.search(sentence)):
            continue
        following = lines[i + 1] if i + 1 < len(lines) else ""
        if _BEFORE_CONTRACT.search(sentence) or (
            _FOLLOW_DISCLOSURE.search(following) and _BEFORE_CONTRACT.search(following)
        ):
            return "Публикация описывает раскрытие условий карты при оформлении договора. Проверьте связь с этапом до выдачи."
    return None


def confirmed_card_stage(
    publication_quote: str,
    clause_quote: str,
    *,
    precontract_disclosure: bool = False,
) -> str | None:
    """A specifically supported issuance stage may warrant review, never promotion."""
    rule = _plain(clause_quote)
    if not (_RULE_STAGE.search(rule) and _RULE_CHECK.search(rule)):
        return None
    return _card_stage(publication_quote) or (
        _precontract(publication_quote) if precontract_disclosure else None
    )


def disclosure_without_stage(publication_quote: str, clause_quote: str) -> bool:
    """Do not equate generic product disclosures with a before-issuance step."""
    p, r = _plain(publication_quote), _plain(clause_quote)
    return bool(
        _RULE_STAGE.search(r) and _RULE_CHECK.search(r) and _CARD_DISCLOSURE.search(p) and not _precontract(p)
    )


def nonoperative_card_example(publication_quote: str, clause_quote: str) -> bool:
    p, r = _plain(publication_quote), _plain(clause_quote)
    return bool(
        _RULE_STAGE.search(r)
        and _RULE_CHECK.search(r)
        and (_TABLE.search(p) or (_FRAUD_STORY.search(p) and not _card_stage(p)))
    )


def card_stage_weight(text: str, *, precontract_disclosure: bool = False) -> float:
    plain = _plain(text)
    if _card_stage(plain) or (precontract_disclosure and _precontract(plain)):
        return 34.0
    if _TABLE.search(plain) or _FRAUD_STORY.search(plain):
        return -18.0
    return 0.0
