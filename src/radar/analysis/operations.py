"""Консервативная проверка явных расхождений в двух подтверждённых цитатах."""

import re

from radar.analysis.roles import explicit_card_issuance

# Вход уже нормализован для сверки цитат. Ищем действие рядом с объектом,
# чтобы «оператор по переводу средств» не означал совершение перевода.
_PAYMENT = r"(?:денежн\w+ |банковск\w+ )?(?:перевод|платеж)(?:а|у|ом|е|ы|и|ей|ов|ами|ах)?"
_CARD = r"(?:(?:банковск|платежн|кредитн|дебетов)\w+ )?карт(?:а|ы|е|у|ой|ам|ами|ах)?"
_OPERATIONS = {
    "приостановка перевода": re.compile(
        rf"\b(?:приостан(?:ов|авл)\w*|блокир\w*|заблокир\w*) (?:исполнени\w+ )?{_PAYMENT}\b"
    ),
    "блокировка карты": re.compile(
        rf"\b(?:блокир\w*|заблокир\w*|приостан(?:ов|авл)\w* использовани\w+) {_CARD}\b"
    ),
    "выпуск карты": re.compile(rf"\b(?:выдач\w+|выда(?:ет|ть|ют)|выпуск\w*|выпуст\w+) {_CARD}\b"),
    "передача сведений": re.compile(
        r"\b(?:направ(?:ля|ит|лени)\w*|переда(?:ет|ют|ст|ть|ва\w+|ч\w+)|отправ(?:ля|ит|к)\w*) "
        r"(?:(?:необходим|запрашиваем|полученн)\w+ )?(?:сведени\w+|информаци\w+|данны[ех])\b"
        r"(?! (?:клиент|заявител|потребител)\w*\b)"
    ),
    "уведомление клиента": re.compile(
        r"\b(?:уведом\w+|сообщ\w+|информир\w+) (?:об этом )?(?:клиент|плательщик|потребител)\w*\b"
    ),
}


def operation_conflict(
    publication_quote: str,
    clause_quote: str,
    *,
    contextual_issuance: bool = False,
) -> str | None:
    """Неизвестная операция и пересечение процессов не доказывают расхождение."""
    source = {name for name, pattern in _OPERATIONS.items() if pattern.search(publication_quote)}
    if contextual_issuance and explicit_card_issuance(publication_quote):
        source.add("выпуск карты")
    if not source:
        return None
    target = {name for name, pattern in _OPERATIONS.items() if pattern.search(clause_quote)}
    if contextual_issuance and explicit_card_issuance(clause_quote):
        target.add("выпуск карты")
    if not target or not source.isdisjoint(target):
        return None
    return (
        f"В публикации — {', '.join(sorted(source))}. В цитате пункта — {', '.join(sorted(target))}. "
        "Проверьте, относятся ли эти действия к одному процессу."
    )
