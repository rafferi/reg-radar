"""Boundary controls not used to write the first stress set."""

import pytest

from radar.analysis.workflow_v20 import extra_evidence_conflict

INT = "сотрудник регистрирует жалобу на спорное списание и направляет ее в отдел претензионной работы."
CARD = "до выпуска карты сотрудник проверяет анкету клиента и наличие подписанного заявления."

@pytest.mark.parametrize("quote,clause",[
    ("банк передает скан ответа в адрес банка россии. " + INT,CARD),
    ("банк передает скан ответа в адрес банка россии. " + INT,INT),
    ("банк регистрирует запрос о возврате входящего перевода. " + INT,INT),
    ("банк направляет копию ответа клиенту.",INT),
    ("банк направляет копию ответа в свой архив.",INT),
    ("банк отправляет в банк россии копию ответа.", "банк отправляет в банк россии копию ответа."),
    ("по словам злоумышленников, карту выпускали автоматически. банк при оформлении карты проверяет анкету клиента.",CARD),
    ("банк проверяет анкету перед выпуском карты. брокер должен запросить согласие на открытие брокерского счета.",CARD),
])
def test_does_not_conflate_unrelated_or_independently_supported_steps(quote,clause):
    assert extra_evidence_conflict(quote,clause) is None

@pytest.mark.parametrize("quote,clause",[
    ("банк обязан предоставить банку россии скан подписанного ответа по жалобе.",INT),
    ("банк рассматривает обращение клиента об отмене предполагаемого зачисления.",INT),
    ("согласно заявлению афериста, банк проверяет анкету при оформлении карты.",CARD),
])
def test_variants_remain_unconfirmed(quote,clause):
    assert extra_evidence_conflict(quote,clause)
