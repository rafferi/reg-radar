"""Проверка уверенных отрицательных решений по условиям банковских услуг."""

import re
from collections.abc import Iterable

from radar.analysis.schemas import CompanyProfile

# Сопоставляем предмет и условие в одном фрагменте. Термин из профиля
# или тема из ответа модели сами по себе не являются основанием для поиска.
_TRANSFER = re.compile(r"\b(?:перевод(?:а|ы|у|ом|е|ов|ам|ами|ах)?|перевести|перечислени\w+)\b")
_TRANSFER_TERMS = re.compile(
    r"\b(?:лимит\w*|комисси\w*|тариф\w*|безотзывн\w*|отозва\w*|отзыв распоряжения|"
    r"подтверждени\w*|приостанов\w*|не (?:более|менее)|распространяется (?:только )?на)\b"
)
_NONPAYMENT = re.compile(
    r"\b(?:перевод (?:текста|документ\w*|на (?:другой язык|новую должность))|"
    r"перевод\w* пенсионн\w+ накоплени\w*|перевод\w* в (?:нпф|пенсионн\w+ фонд))\b"
)
_SECURITY_ADVICE = re.compile(
    r"\b(?:пин-код|cvv|cvc|код из (?:смс|sms)|не сообщайте|не передавайте|не называйте)\b"
)
_CARD = re.compile(r"\bкарт(?:а|ы|е|у|ой|ам|ами|ах)?\b")
_NONPAYMENT_CARD = re.compile(
    r"\b(?:дисконтн\w+|бонусн\w+|диагностическ\w+|подарочн\w+|топливн\w+) карт\w*"
    r"|\bкарт\w* (?:лояльности|местности|сайта)\b"
)
_CONTACTS = re.compile(r"\b(?:позвонит\w*|телефон\w*|список банков|информаци\w+ о банках)\b")
# «Банк, выпустивший карту» может быть только адресатом вопроса клиента.
_CARD_TERMS = re.compile(
    r"\b(?:выпуск\w*|выпуст(?:ить|ит|ят|ил[аи]?)|выдач\w*|выда(?:ть|ют|ет)|оформл\w*|оформить|"
    r"зачисл\w*|сняти\w* наличн\w*|платежн\w+ функционал\w*|блокиров\w*|"
    r"закры(?:ти\w*|ть|ва\w*) (?:\w+ ){0,2}счет\w*)\b"
)
_PAYMENT = re.compile(r"\b(?:оплат(?:а|ы|е|у|ой)|платеж(?:и|а|ей|ах|ам)?)\b")
_FEE = re.compile(r"\b(?:комисси\w*|тариф\w*)\b")
_OTHER_SERVICE = re.compile(r"\b(?:кредит(?:а|у|ом|е|ов)?|займ\w*|заем|страхов\w*|ипотек\w*)\b")
_PROVIDER = re.compile(
    r"\b(?:финансов\w+ организаци\w+|кредитн\w+ организаци\w+|банк(?:и|ам|ов)?(?! россии))\b"
)
_ANSWER = re.compile(r"\b(?:ответ(?:ить|ят|а)?|отвеча\w*|рассмотр\w*|рассматр\w*)\b")
_COMPLAINT = re.compile(r"\b(?:жалоб\w*|обращени\w*|претензи\w*|обратитесь|обратиться)\b")
_DUTY = re.compile(r"\b(?:обязан\w*|долж\w*|в течение|не позднее|срок\w*)\b")
_OTHER_RESPONDER = re.compile(
    r"\b(?:банк россии|регулятор|страховщик|мфо|нпф) (?:сам |обязан |должен )?"
    r"(?:ответ|рассмотр|рассматр|отвеч)\w*"
)


def _normal(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def bank_review_topic(profile: CompanyProfile, excerpts: Iterable[str]) -> str | None:
    """Вернуть тему для проверки и поиска, без вывода о применимости регламента."""
    areas = _normal(" ".join((profile.description, *profile.work_areas)))
    transfers = bool(_TRANSFER.search(areas))
    cards = bool(_CARD.search(areas))
    payments = transfers or cards or bool(_PAYMENT.search(areas))
    previous = ""
    for excerpt in excerpts:
        if "?" in excerpt:
            previous = ""
            continue
        text = _normal(excerpt)
        if (
            payments
            and _PROVIDER.search(text)
            and _PAYMENT.search(text)
            and _FEE.search(text)
            and not _OTHER_SERVICE.search(text)
        ):
            return "комиссии при проведении платежей"
        if (
            transfers
            and _TRANSFER.search(text)
            and _TRANSFER_TERMS.search(text)
            and not _NONPAYMENT.search(text)
            and not _SECURITY_ADVICE.search(text)
        ):
            return "условия проведения денежных переводов"
        if (
            cards
            and _CARD.search(text)
            and _CARD_TERMS.search(text)
            and not _NONPAYMENT_CARD.search(text)
            and not _CONTACTS.search(text)
        ):
            return "выпуск и обслуживание платёжных карт"

        # В первом предложении может быть указан адресат жалобы, во втором — срок ответа.
        if _ANSWER.search(text) and _DUTY.search(text) and not _OTHER_RESPONDER.search(text):
            context = f"{previous} {text}"
            if _PROVIDER.search(context) and _COMPLAINT.search(context):
                return "сроки и порядок ответа финансовой организации на обращения"
        previous = text
    return None
