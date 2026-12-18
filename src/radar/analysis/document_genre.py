"""Recognize narrow informational genres without suppressing documents with rules."""

import re

from radar.analysis.schemas import CompanyProfile

_EVENT = re.compile(r"\b(?:заняти\w*|вебинар\w*|семинар\w*|урок\w*|курс\w*|марафон\w*|лекци\w*)\b")
_EDUCATION = re.compile(r"\b(?:финансов\w+ грамотност\w*|учебн\w+ модул\w*|образовательн\w+ програм\w*)\b")
_CLASS = re.compile(r"\b(?:начн\w*|приглаша\w*|для записи|пройдет|пройдут|расписани\w* занятий)\b")
_EDU_FRAME = re.compile(
    r"\b(?:на занятиях|на вебинар\w*|на урок\w*|в (?:базов\w*|продвинут\w*) модул\w*|"
    r"слушател\w* (?:науч\w*|узна\w*)|участник\w* (?:науч\w*|изуч\w*|разбер\w*)|"
    r"модул\w* предназначен\w* для|преподавател\w* расскаж\w*)\b"
)
_PROCESS = re.compile(
    r"\b(?:выпус[тк]\w*|выдач\w*|платеж\w*|перевод\w*|карт(?:а|у|ы|ой|ам|ами)|"
    r"жалоб\w*|претензи\w*|обращени\w*)\b"
)
_STATS_HEAD = re.compile(
    r"\b(?:объем\w*|количеств\w*|числ\w*|дол[яиюе]|динамик\w*)\b"
    r"[^.!?]{0,90}\b(?:сократ\w*|снизил\w*|уменьш\w*|вырос\w*|увелич\w*|состави\w*|итог\w*)\b"
)
_STATS_AMOUNT = re.compile(r"\b\d+(?:[,.]\d+)?\s*(?:%|млн\b|млрд\b|тыс\b)")
_STATS_TREND = re.compile(r"\b(?:сократ\w*|снизил\w*|уменьш\w*|вырос\w*|увелич\w*|состави\w*|упал\w*)\b")
_ROLLOUT_HEAD = re.compile(r"\b(?:начал\w* эмисси\w*|запуск\w* платежн\w+ систем\w*)\b")
_ROLLOUT_BODY = re.compile(r"\b(?:объявил\w* о начале эмиссии|сообщил\w* о запуске платежн\w+ систем\w*)\b")
_ROLLOUT_CONTEXT = re.compile(r"\b(?:памятн\w+ монет\w*|протестировал\w* в своей инфраструктуре)\b")
_RULE = re.compile(
    r"\b(?:обяза\w*|обязы\w*|долж\w*|подлежи\w*|вступ\w+ в силу|нормативн\w*|"
    r"требовани\w*|запрещ\w*|указани\w+ банка россии|информационн\w+ письм\w*|"
    r"рекоменд\w+ (?:банк\w*|кредитн\w+ организаци\w*)|"
    r"установ\w* (?:нов\w+ )?(?:порядок|срок|лимит|услови|минимальн)\w*|"
    r"с \d+(?: [а-я]+){1,2} (?:банк\w*|оператор\w*) (?:буд\w+ )?"
    r"(?:блокир\w*|возмеща\w*|выпуска\w*|регистриру\w*|проверя\w*))\b"
)
_MATERIAL_CHANGE = re.compile(
    r"\b(?:теперь|с сегодняшнего дня|со следующего (?:месяца|года))\b[^.!?;]{0,85}"
    r"\b(?:банки|банк|оператор\w*|кредитн\w+ организаци\w*)\b[^.!?;]{0,60}"
    r"\b(?:приостанавлива\w*|блокир\w*|ограничива\w*|провер\w*|выпуска\w*|"
    r"возмеща\w*|отказыва\w*|направля\w*|удержива\w*|взима\w*)\b"
    r"|\b(?:ввод\w*|меня\w*) (?:нов\w+ )?(?:правил\w*|порядок|порог\w*|лимит\w*)\b"
)
_WATCH_CONTEXT = re.compile(r"\b(?:статистик\w*|мониторинг\w* рынка|финансов\w+ грамотност\w*|обучени\w*)\b")


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def confirmed_context_only(title: str, body: str, profile: CompanyProfile) -> str | None:
    """Works only as a final-stage guard with no validated recommendation."""
    h, b = _plain(title), _plain(body)
    watch = _plain(" ".join((profile.description, *profile.work_areas, *profile.focus_areas)))
    if (
        not h
        or not b
        or _RULE.search(h)
        or _RULE.search(b)
        or _MATERIAL_CHANGE.search(b)
        or _WATCH_CONTEXT.search(watch)
    ):
        return None
    if _EVENT.search(h) and _EDUCATION.search(h + " " + b) and _CLASS.search(h + " " + b):
        statements = re.split(r"(?<=[.!?;])\s+", b)
        if all(not _PROCESS.search(s.replace(h, " ", 1)) or _EDU_FRAME.search(s) for s in statements):
            return "education"
    if _STATS_HEAD.search(h) and len(_STATS_AMOUNT.findall(b)) >= 2 and len(_STATS_TREND.findall(b)) >= 2:
        return "retrospective_metrics"
    if _ROLLOUT_HEAD.search(h) and _ROLLOUT_BODY.search(b) and _ROLLOUT_CONTEXT.search(h + " " + b):
        return "launch_announcement"
    return None
