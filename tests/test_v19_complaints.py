"""Regression checks for explicit complaint-workflow conflicts."""

import pytest

from radar.analysis.complaint_workflow import complaint_workflow_conflict
from radar.analysis.prompts import DEFAULT_PROMPT_VERSION, load_prompt_bundle

RULE = "Сотрудник регистрирует жалобу на спорное списание и направляет её в отдел претензионной работы."
EXTERNAL = "Для отправки в Банк России копии ответа на обращение необходимо открыть сообщение."
INCOMING = "Банкам рекомендовано обеспечить приём заявлений клиентов об отказе от зачисления средств."
INTERNAL = "Сотрудник принимает жалобу на спорное списание и передаёт жалобу в отдел претензионной работы."


@pytest.mark.parametrize("quote", [
    EXTERNAL,
    "Направить копию уведомления о регистрации обращения в Банк России.",
    "Направить регулятору копию ответа на обращение.",
    EXTERNAL + " Сотрудник не направляет жалобу в отдел претензионной работы.",
    INCOMING,
    "Заявление об отказе от зачисления регистрируют отдельно от жалоб на спорное списание.",
])
def test_conflicts(quote):
    assert complaint_workflow_conflict(quote, RULE)


@pytest.mark.parametrize("quote, rule", [
    (INTERNAL, RULE),
    (EXTERNAL + " " + INTERNAL, RULE),
    (INCOMING + " " + INTERNAL, RULE),
    ("Организация направляет копию ответа заявителю.", RULE),
    ("Организация направляет в архив копию ответа на обращение.", RULE),
    ("Ответ на обращение отправляют не позднее следующего рабочего дня.", RULE),
    (EXTERNAL, "Сотрудник направляет в Банк России копию ответа на обращение."),
    (INCOMING, "Банк принимает заявления клиентов об отказе от зачисления средств."),
])
def test_does_not_block_distinct_supported_operations(quote, rule):
    assert complaint_workflow_conflict(quote, rule) is None


def test_prompt_text_and_default_unchanged():
    older = load_prompt_bundle("analysis-v18")
    newer = load_prompt_bundle("analysis-v19")
    assert (older.classify_system, older.map_system) == (newer.classify_system, newer.map_system)
    assert DEFAULT_PROMPT_VERSION == "analysis-v1"
