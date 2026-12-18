"""Relative deadlines are scoped to a quoted operation, not just a topic."""

from types import SimpleNamespace

import pytest

from radar.analysis.prompts import DEFAULT_PROMPT_VERSION
from radar.analysis.relative_deadline import unsupported_relative_deadline
from radar.analysis.schemas import ClauseMatch, MappingDraft, PublicationInput
from radar.analysis.validator import NEUTRAL_REVIEW_ACTION, validate_mapping
from radar.regulation.schemas import Clause

TERM = "не позднее рабочего дня, следующего за днём поступления"
REGISTER = "Банк регистрирует жалобу " + TERM + "."
RULE = "Сотрудник регистрирует жалобу на спорное списание и направляет её в отдел претензионной работы."
REPLY = "Банк предоставляет ответ на обращения в течение 15 рабочих дней со дня регистрации."
BAD = "Проверить, что регистрация жалобы и её передача в отдел претензионной работы выполняются " + TERM + "."


@pytest.mark.parametrize(("claim","quote","unsupported"), [
    ("Проверить, что банк регистрирует жалобу " + TERM + ".", REGISTER,False),
    ("Проверить, что банк регистрирует жалобу " + TERM + ".", REPLY,True),
    (BAD,REGISTER,True),
    ("Проверить, что банк направляет жалобу в отдел " + TERM + ".",REGISTER,True),
    ("Проверить, что банк регистрирует жалобу на следующий календарный день.",REGISTER,True),
    ("Проверить, что банк регистрирует жалобу " + TERM.replace("поступления","регистрации") + ".",REGISTER,True),
    ("Проверить, что банк отвечает сразу после получения жалобы.",
     "Банк отвечает сразу после регистрации жалобы.",True),
    ("Проверить, что банк отвечает сразу после получения жалобы.",
     "Банк отвечает сразу после получения жалобы.",False),
    ("Проверить порядок обработки жалоб.",REGISTER,False),
    ("Проверить, что банк регистрирует жалобу в день поступления.",REGISTER,True),
    ("Проверить, что банк регистрирует жалобу немедленно.",REGISTER,True),
    ("Проверить, что банк регистрирует жалобу в день поступления.", "Банк регистрирует жалобу в день поступления.",False),
    ("Проверить, что банк регистрирует жалобу " + TERM + ".", REGISTER.rstrip(".") + ", если заявление подписано.",True),
    ("Проверить, что банк регистрирует жалобу " + TERM + ", если заявление подписано.",
                    REGISTER.rstrip(".") + ", если заявление подписано.",False),
    ("Проверить, что банк регистрирует жалобу " + TERM + ".", "Банк не обязан регистрировать жалобу " + TERM + ".",True),
])
def test_relative_deadline_reuses_the_same_operation_clock_and_condition(claim,quote,unsupported):
    assert unsupported_relative_deadline(claim,quote,RULE) is unsupported


def emit(version, *, quoted=REPLY, body=None):
    doc=PublicationInput(publication_id="v18-test",title="Жалобы",source="cbr",
        source_url="https://example.org/complaints",text=body if body is not None else quoted)
    rule=Clause(clause_id="4.3",process="Претензии",text=RULE)
    draft=MappingDraft(decision="needs_review",summary="Передать " + TERM + ".",reason="Срок подтверждён.",
               matches=(ClauseMatch(clause_id=rule.clause_id,process=rule.process,publication_quote=quoted,
                                    clause_quote=RULE,action=BAD),))
    return validate_mapping(draft,publication=doc,
        regulation_version=SimpleNamespace(version="training",get_clause=lambda _:rule),
        candidate_clause_ids={"4.3"},prompt_version=version,allowed_publication_quotes=(quoted,),
        allowed_clause_quotes={"4.3":(RULE,)})


def test_v18_replaces_unproven_deadline_not_the_evidence():
    old=emit("analysis-v17")
    new=emit("analysis-v18")
    assert old.matches[0].action==BAD and not old.action_replaced
    assert new.decision=="needs_review" and new.action_replaced and new.relative_deadline_replaced
    assert new.matches[0].action==NEUTRAL_REVIEW_ACTION
    assert new.matches[0].publication_quote==old.matches[0].publication_quote
    assert new.matches[0].clause_quote==old.matches[0].clause_quote
    assert "Срок из черновика не подтверждён для указанного действия" in new.reason
    assert TERM not in new.checked_summary("Передать " + TERM)
    assert DEFAULT_PROMPT_VERSION=="analysis-v1"


def test_fabricated_quote_is_still_dropped_not_patched():
    result=emit("analysis-v18",body="Встреча прошла без обсуждения обращений.")
    assert result.decision=="needs_review" and not result.matches and not result.relative_deadline_replaced
