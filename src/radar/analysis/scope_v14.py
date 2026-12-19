"""Narrow genre guard for high-confidence, fully read negative classifications."""

import re

_EVENT = re.compile(r"\b(?:заняти\w*|вебинар\w*|семинар\w*|урок\w*|курс\w*|марафон\w*|лекци\w*|лектори\w*)\b")
_EDUCATION = re.compile(
    r"\b(?:финансов\w+ грамотност\w*|образовательн\w+|учебн\w+|обучени\w*|"
    r"студент\w*|школьник\w*|слушател\w*|урок\w*|заняти\w*|вебинар\w*)\b"
)
_INVITATION = re.compile(
    r"\b(?:приглаша\w*|зарегистрироваться|регистраци\w+ на|"
    r"записаться|запись на|участие бесплатн\w*|старту\w*|пройдет|пройдут|начнутся|начнется)\b"
)
_REGULATORY = re.compile(
    r"\b(?:обяза\w*|долж\w*|подлеж\w*|вступ\w+ в силу|"
    r"требовани\w*|обязательн\w*|нормативн\w*|"
    r"запрещ\w*|ограничени\w* установ\w*|установ\w* (?:нов\w+ )?(?:лимит|порядок|срок)\w*|"
    r"(?:банки|банк (?!россии)|кредитн\w+ организаци\w+) ?(?:теперь |буд\w+ )?"
    r"(?:компенсиру\w*|блокиру\w*|приостанавлива\w*|возмеща\w*|отвеча\w*|обрабатыва\w*|проверя\w*))\b"
)
_SCOPE = re.compile(
    r"\b(?:перевод\w*|платеж\w*|карт(?:у|ы|ой|ам|е|ами)|"
    r"жалоб\w*|претензи\w*|обращени\w*)\b"
)
_TEACHING_FRAME = re.compile(
    r"\b(?:на (?:заняти\w*|урок\w*|вебинар\w*)|"
    r"(?:участник\w*|слушател\w*|студент\w*|школьник\w*)[^.!?;]{0,70}"
    r"(?:узна\w*|изуч\w*|разбер\w*|обсуд\w*|науч\w*)|"
    r"(?:организаторы|преподавател\w*|лектор\w*)[^.!?;]{0,70}"
    r"(?:расскаж\w*|объясн\w*)|тем[аы] (?:урока|занятия|вебинара))\b"
)


def education_only_announcement(title: str, body: str) -> bool:
    headline = " ".join(title.casefold().replace("ё", "е").split())
    text = " ".join(body.casefold().replace("ё", "е").split())
    if not (_EVENT.search(headline) and _EDUCATION.search(text) and _INVITATION.search(text)):
        return False
    if _REGULATORY.search(headline) or _REGULATORY.search(text):
        return False
    sentences = re.split(r"(?<=[.!?;])\s+", text)
    return all(not _SCOPE.search(s) or _TEACHING_FRAME.search(s) for s in sentences)
