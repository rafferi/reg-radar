"""Conservative v9 attribution for operative actors in already verified quotations."""

import re

ACTOR_VALIDATION_PROMPT_VERSION = "analysis-v9"

_REGULATOR = (
    r"(?:банк россии|центральный банк(?: российской федерации)?|цб(?: рф)?|регулятор|"
    r"сотрудник(?:и)? (?:банка россии|центрального банка|регулятора)|мвк|межведомственная комиссия)"
)
_COMPANY = (
    r"(?:банк(?!\s+россии)|банки|(?:финансовая|кредитная) организация|"
    r"(?:финансовые|кредитные) организации|сотрудник(?:и)?(?: (?:банка(?!\s+россии)|организации))?)"
)
_CUSTOMER = r"(?:клиент(?:ы)?|заявител[ьи]|держател[ьи] карт(?:ы)?|потребител[ьи]|подрост(?:ок|ки))"
_ACTION = (
    r"(?:зарегистрир\w*|регистрир\w*|рассмотр\w*|рассматр\w*|ответи\w*|отвеч\w*|"
    r"принима\w*|приня\w*|получ\w*|направ\w*|отправ\w*|переда\w*|размещ\w*|"
    r"провер\w*|оцен\w*|пода\w*|оформ\w*|выда\w*|свер\w*|обрабатыва\w*|сообщ\w*|стрем\w*)"
)
_MODE = r"(?:не |как правило,? |сам(?:остоятельно)? |вправе |обяза\w* |долж\w* |мож\w* )"
_ACTOR_WITH_ACTION = re.compile(
    rf"\b(?:(?P<regulator>{_REGULATOR})|(?P<company>{_COMPANY})|(?P<customer>{_CUSTOMER}))"
    rf"\b[ \t]+(?:{_MODE}){{0,4}}{_ACTION}\b"
)
_PASSIVE_ACTOR = re.compile(
    r"\b(?:рассматрива|рассмотр|регистриру|зарегистрир|оценива|принима)\w*\b"
    r"(?: [а-я-]+){0,2} (?:(?P<regulator>банком россии|центральным банком|регулятором)|"
    r"(?P<company>банком(?! россии)|(?:финансовой|кредитной) организацией))\b"
)
_CLAIM = r"\b(?:жалоб|обращени|претензи)\w*"
_HANDLING = re.compile(r"\b(?:зарегистрир|регистрир|регистрац|рассмотр|рассматр|ответ|отвеч|прием)\w*")
_CLAIM_NOUN = re.compile(_CLAIM)
_CLAIM_PASSIVE = re.compile(rf"{_CLAIM}\b[^.!?;]{{0,120}}\b(?:рассматрива|регистриру|принима)\w*")
_CLAIM_DEADLINE = re.compile(r"\b(?:срок\w*|в течени\w+|не позднее|рабочи\w+ дн\w*|календарн\w+ дн\w*)\b")
_OPERATIVE_DEADLINE = re.compile(
    r"\b(?:обяза\w*|долж\w*|подлеж\w*|рассматриваются|регистрируются|принимаются|"
    r"осуществляется|составляет)\b"
)
_UI_TEXT = re.compile(r"\b(?:страниц\w*|сайт\w*|раздел\w*)\b[^.!?;]{0,100}\b(?:срок\w*|ссылк\w*|порядок)\b")
_OPERATIVE_DIRECT = re.compile(
    r"\b(?:не позднее|в течение|обяза\w*|долж\w*|рассматриваются|регистрируются|принимаются)\b"
)
_CLAIM_SEGMENT = re.compile(r"(?<=[.!?;])\s+")
_ISSUANCE_WITH_MODIFIERS = re.compile(
    r"\b(?:выда(?:ть|ет|ют|ч\w*)|выпус[кт]\w*|оформ\w*) "
    r"(?:(?:клиент(?:у|ам)|нов\w+|очередн\w+|дополнительн\w+|банковск\w+|"
    r"платежн\w+|дебетов\w+|кредитн\w+) ){0,4}карт(?:у|ы|е|ой|ам|ами|ах)?\b"
)
_COMPANY_REFERENCE = re.compile(r"\b(?:финансов\w+|кредитн\w+) организаци\w*\b|\b(?:банк(?! россии)|банки)\b")
_COMPANY_FIRST = re.compile(
    r"\b(?:обратитесь|обратиться|подайте|направьте)\s+(?:жалоб\w+\s+|обращени\w+\s+)?"
    r"в (?:нее|(?:финансов\w+|кредитн\w+) организаци\w+|банк(?! россии))\b"
)
_GRIEVANCE_SIGNAL = re.compile(
    r"\b(?:жалоб\w*|претензи\w*|наруш\w+ (?:ваши |его |ее )?права|оспарив\w*|"
    r"не соглас\w+ (?:с |на ))\b"
)
_ADJACENT_ANSWER = re.compile(r"\b(?:долж\w* ответить|обяза\w* ответить|ответить\b[^.!?;]{0,35}\bдолж\w*)\b")
_PARENT_OR_AGE = re.compile(
    r"\b(?:соглас\w+|разрешени\w+) (?:одного из )?(?:родител\w+|законн\w+ представител\w+)\b|"
    r"\b(?:с|до) (?:\d{1,2}|шести|четырнадцати|восемнадцати) лет\b"
)
_DISPUTE_CONDITION = re.compile(
    r"\bуслови\w+\b[^.!?;]{0,80}\bвозмещен\w+\b[^.!?;]{0,120}\b"
    r"(?:направлени\w+|уведомлени\w+)\b"
)
_UNAUTHORIZED = re.compile(r"\b(?:без\b[^.!?;]{0,65}\bсогласи\w+|несанкционированн\w+|спорн\w+ списани\w+)\b")
_NOTICE_BY_CLIENT = re.compile(
    r"\b(?:уведомлени\w+\b[^.!?;]{0,35}\bклиентом|направлени\w+ клиентом уведомлени\w+|"
    r"клиент\b[^.!?;]{0,40}\bнаправля\w+ уведомлени\w+)\b"
)
_GUIDANCE = re.compile(r"\b(?:стрем\w*|рекоменду\w*|целесообразно)\b")
_CLAIM_PROBLEM = re.compile(r"\b(?:реши\w*|решени\w*) проблем\w+\b[^.!?;]{0,90}\bобращени\w+\b")
_CLAUSE_DISPUTE = re.compile(
    r"\b(?:спорн\w+ (?:операци\w+|списани\w+)|несанкционированн\w+ (?:операци\w+|списани\w+))\b"
)

_NAMES = {"company": "организация или её сотрудник", "regulator": "регулятор", "customer": "клиент"}


def _normalize(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def explicit_actors(text: str) -> frozenset[str]:
    """Only count a recognizable subject next to an operative verb, not an addressee."""
    normalized = _normalize(text)
    return frozenset(
        match.lastgroup
        for pattern in (_ACTOR_WITH_ACTION, _PASSIVE_ACTOR)
        for match in pattern.finditer(normalized)
        if match.lastgroup
    )


def actor_alignment_issue(publication_quote: str, clause_quote: str) -> str | None:
    official = explicit_actors(publication_quote)
    internal = explicit_actors(clause_quote)
    if len(official) != 1 or len(internal) != 1 or official == internal:
        # Sparse or genuinely mixed attribution is not resolved by a guess.
        return None
    actor = _NAMES[next(iter(official))]
    clause_actor = _NAMES[next(iter(internal))]
    return f"Разные исполнители в цитатах: в публикации — {actor}; в регламенте — {clause_actor}."


def explicit_card_issuance(text: str) -> bool:
    return _ISSUANCE_WITH_MODIFIERS.search(_normalize(text)) is not None


def has_claim_processing_evidence(text: str) -> bool:
    """Allow an explicit answer/receipt/review deadline or a passive operative clause.

    Both the workflow term and its operative wording must come from the same
    statement. A regulatory website description or client action isn't enough.
    """
    sentences = _CLAIM_SEGMENT.split(_normalize(text))
    for index, sentence in enumerate(sentences):
        if "?" in sentence:
            continue
        actors = explicit_actors(sentence)
        if actors in ({"regulator"}, {"customer"}):
            continue
        if index and not actors and _ADJACENT_ANSWER.search(sentence) and _CLAIM_DEADLINE.search(sentence):
            previous = sentences[index - 1]
            if (
                "?" not in previous
                and _COMPANY_REFERENCE.search(previous)
                and _COMPANY_FIRST.search(previous)
                and _GRIEVANCE_SIGNAL.search(previous)
            ):
                return True
        if not _CLAIM_NOUN.search(sentence):
            continue
        if actors == {"company"} and _GUIDANCE.search(sentence) and _CLAIM_PROBLEM.search(sentence):
            return True
        if not _HANDLING.search(sentence):
            continue
        if _UI_TEXT.search(sentence) and not _OPERATIVE_DIRECT.search(sentence):
            continue
        if (actors == {"company"} or _COMPANY_REFERENCE.search(sentence)) and (
            _CLAIM_PASSIVE.search(sentence)
            or (_CLAIM_DEADLINE.search(sentence) and _OPERATIVE_DEADLINE.search(sentence))
        ):
            return True
    return False


def conditional_applicability(
    publication_quote: str,
    *,
    issuance: bool,
    disputes: bool,
    claims: bool,
) -> str | None:
    """A client's qualifying action or nonbinding guidance is review evidence only."""
    quote = _normalize(publication_quote)
    actors = explicit_actors(quote)
    if "regulator" in actors:
        if "company" in actors:
            return "В выдержке описаны действия регулятора и организации; их применимость нужно разделить."
        return None
    if (
        issuance
        and "company" not in actors
        and _ISSUANCE_WITH_MODIFIERS.search(quote)
        and _PARENT_OR_AGE.search(quote)
    ):
        return "Условие для клиента при оформлении карты, а не подтверждённая обязанность банка."
    if disputes and all(
        check.search(quote) for check in (_DISPUTE_CONDITION, _NOTICE_BY_CLIENT, _UNAUTHORIZED)
    ):
        return "Уведомление клиента приведено как условие возмещения, а не как действие сотрудника."
    if claims and any(
        _GUIDANCE.search(sentence)
        and _CLAIM_PROBLEM.search(sentence)
        and explicit_actors(sentence) == {"company"}
        for sentence in _CLAIM_SEGMENT.split(quote)
    ):
        return "Публикация описывает подход финансовой организации, а не прямое требование."
    return None


def has_dispute_notification_condition(publication_quote: str, clause_quote: str) -> bool:
    return bool(
        _CLAUSE_DISPUTE.search(_normalize(clause_quote))
        and explicit_actors(publication_quote).isdisjoint({"regulator"})
        and conditional_applicability(publication_quote, issuance=False, disputes=True, claims=False)
    )


# v10 guards: an exact quotation can still be a heading or a generic observation.
OPERATIVE_COMPLAINT_PROMPT_VERSION = "analysis-v10"

_CLAIM_FINITE_ACTION = re.compile(
    r"\b(?:регистриру(?:ет|ют|ется|ются)|зарегистриру(?:ет|ют)|"
    r"рассматрива(?:ет|ют|ется|ются)|рассмотр(?:ит|ят)|"
    r"отвеча(?:ет|ют)|ответ(?:ит|ят)|принима(?:ет|ют|ется|ются)|"
    r"принимается к рассмотрению|(?:зарегистрирован|рассмотрен|принят)(?:а|о|ы)?)\b"
)
_CLAIM_NORMATIVE_ACTION = re.compile(
    r"\b(?:обяза\w*|долж\w*|необходимо|подлеж\w*)\s+"
    r"(?:незамедлительно |своевременно |письменно |самостоятельно ){0,2}"
    r"(?:ответить|отвечать|рассмотреть|рассматривать|рассмотрению|"
    r"(?:за)?регистрировать|регистрации|принять|принимать|предоставить ответ|направить ответ)\b"
)
_CLAIM_INVERTED_MANDATE = re.compile(
    r"\b(?:отвечать|ответить|рассматривать|рассмотреть|регистрировать|зарегистрировать)\b"
    r"[^.!?;]{0,100}\b(?:обяза\w*|долж\w*)\b"
)
_CLAIM_IMPLEMENTATION = re.compile(
    r"\b(?:рассмотрени\w*|регистраци\w*|при[её]м\w*|ответ\w*)"
    r"[^.!?;]{0,95}\b(?:осуществля(?:ется|ются)|производ(?:ится|ятся)|"
    r"предоставля(?:ется|ются)|направля(?:ется|ются))\b"
)
_CLAIM_SPECIFIC_GUIDANCE = re.compile(
    r"\b(?:сообщайте\s+заявителю|регистрируйте|рассматривайте|отвечайте|"
    r"(?:рекомендуется|целесообразно|следует)\s+(?:регистрировать|рассматривать|"
    r"отвечать|сообщать заявителю|направлять ответ))\b"
)
_QUALITY_OBSERVATION = re.compile(
    r"\b(?:формально|удовлетворенност\w*|неинформативн\w*|некоторые|"
    r"(?:низк\w+|повышени\w+|улучшени\w+) качеств\w+)\b"
)
_EXPLICIT_NEGATION = re.compile(
    r"\bне\s+(?:обяза\w*|долж\w*|подлеж\w*|рассматрива\w*|регистрир\w*|отвеча\w*)\b"
)
_V10_REIMBURSEMENT = re.compile(
    r"\bуслови\w+\s+(?:(?:полного|частичного)\s+)?возмещени\w+\s+"
    r"(?:кредитной организацией|финансовой организацией|банком(?! россии)|"
    r"оператором по переводу денежных средств)\b"
)
_V10_PAYMENT = re.compile(r"\b(?:операци|списани)\w*\b")
_V10_EXTERNAL_NOTICE = re.compile(r"\b(?:в банк россии|регулятору|страховщику|в полици\w+|в суд)\b")


def has_v10_dispute_notice_condition(publication_quote: str, clause_quote: str) -> bool:
    """Keep P7-style longer conditions within one sentence and one known workflow."""
    if not _CLAUSE_DISPUTE.search(_normalize(clause_quote)):
        return False
    for sentence in _CLAIM_SEGMENT.split(_normalize(publication_quote)):
        if "?" in sentence or len(sentence) > 600 or _V10_EXTERNAL_NOTICE.search(sentence):
            continue
        if "regulator" in explicit_actors(sentence):
            continue
        premise = _V10_REIMBURSEMENT.search(sentence)
        notice = _NOTICE_BY_CLIENT.search(sentence)
        if (
            premise
            and notice
            and premise.end() < notice.start()
            and _V10_PAYMENT.search(sentence)
            and _UNAUTHORIZED.search(sentence)
        ):
            return True
    return False


def complaint_evidence_kind(text: str) -> str:
    """Distinguish a specific case-handling step, actionable guidance, and a theme."""
    normalized = _normalize(text)
    sentences = _CLAIM_SEGMENT.split(normalized)
    guidance = False
    for index, sentence in enumerate(sentences):
        if "?" in sentence:
            continue
        actors = explicit_actors(sentence)
        if actors in ({"regulator"}, {"customer"}):
            continue
        # The reference is to the organization expressly mentioned in the
        # previous sentence of this same exact quotation, not the document title.
        if index and not actors and _ADJACENT_ANSWER.search(sentence) and _CLAIM_DEADLINE.search(sentence):
            previous = sentences[index - 1]
            if (
                "?" not in previous
                and _COMPANY_REFERENCE.search(previous)
                and _COMPANY_FIRST.search(previous)
                and _GRIEVANCE_SIGNAL.search(previous)
            ):
                return "operative"
        if not _CLAIM_NOUN.search(sentence):
            continue
        if _EXPLICIT_NEGATION.search(sentence):
            continue
        if _CLAIM_NORMATIVE_ACTION.search(sentence) or _CLAIM_INVERTED_MANDATE.search(sentence):
            return "operative"
        if _QUALITY_OBSERVATION.search(sentence):
            continue
        if _CLAIM_SPECIFIC_GUIDANCE.search(sentence):
            guidance = True
            continue
        if _CLAIM_FINITE_ACTION.search(sentence) or _CLAIM_IMPLEMENTATION.search(sentence):
            return "operative"
    return "guidance" if guidance else "missing"
