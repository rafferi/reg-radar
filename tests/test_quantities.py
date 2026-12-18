"""Синтетические примеры. Значения относятся лишь к указанной паре выдержек."""

from types import SimpleNamespace

import pytest

from radar.analysis import ClauseMatch, MappingDraft, PublicationInput
from radar.analysis.processes import recommendation_issue
from radar.analysis.quantities import unsupported_quantity
from radar.analysis.validator import validate_mapping
from radar.regulation.schemas import Clause

SOURCE = "Банк обязан отвечать на письменные жалобы в течение 15 рабочих дней."
RULE = "Сотрудник регистрирует жалобу на спорное списание и направляет её в отдел претензионной работы."


@pytest.mark.parametrize(("quote", "bad"), [
    (SOURCE, "в течение 99 рабочих дней"),
    (SOURCE, "в течение 15 календарных дней"),
    (SOURCE, "в течение 15 дней"),
    (SOURCE, "в течение девяноста девяти рабочих дней"),
    (SOURCE, "в течение 15/25 рабочих дней"),
    (SOURCE, "в течение 15 рабочих дней, дополнительно 2 дня"),
    ("Срок пересмотра 115 дней.", "15 дней"),
    ("Сумма не более 50 000 рублей.", "более 50 000 рублей"),
    ("Сумма не более 50 000 рублей.", "не более 50 000 долларов"),
    ("Сумма 15 рублей.", "15 тысяч рублей"),
    ("Сумма 1,25 млн рублей.", "25 млн рублей"),
    ("Сумма 1,25 млн рублей.", "1,25 млрд рублей"),
    ("Сумма 1 250 рублей.", "250 рублей"),
    ("Комиссия 2,5%.", "5%"),
    ("Комиссия 2,5%.", "2,5 рубля"),
    ("Срок до 15 марта 2027 года.", "до 15 мая 2027 года"),
    ("Переход с 01.04.2027.", "с 01.05.2027"),
    ("Ставка -2%.", "2%"),
    ("Плата не превышает 500 ₽.", "превышает 500 ₽"),
    ("Заявление с 14 лет.", "до 14 лет"),
    ("В приказе № 15 указаны правила.", "15 рабочих дней"),
    ("Сумма от 15 до 20 рублей.", "15 рублей"),
    ("Платёж в рублях.", "пятьсот рублей"),
    ("Сумма 15 рублей.", "15 рабочих дней"),
])
def test_reject_unsupported_number_unit_or_bound(quote, bad):
    assert unsupported_quantity("Проверить " + bad, quote, RULE)


@pytest.mark.parametrize("amount", [
    "в течение 15 рабочих дней", "не более 1 200 000 рублей", "до 1 января 2027 года",
    "с 01.04.2027", "до 2,5%", "свыше 100 тыс. рублей", "с 14 лет", "до 25 карт",
    "комиссию и порядок уведомления", "срок рассмотрения заявления",
])
def test_accept_backed_terms_or_unquantified_action(amount):
    original = "Условие договора " + amount.replace(" ", "\u00a0") + "."
    assert not unsupported_quantity("Сверить " + amount + ".", original, RULE)
    assert not unsupported_quantity("Сверить " + amount + ".", SOURCE, original)


@pytest.mark.parametrize("version", ["analysis-v7", "analysis-v9", "analysis-v11", "analysis-v12"])
def test_application_excludes_unverified_action_even_if_number_appears_elsewhere(version):
    clause = Clause(clause_id="4.3", process="Обработка жалоб", text=RULE)
    pub = PublicationInput(publication_id="1", title="Новый порядок", source="demo",
                           source_url="https://example.org/test", text=SOURCE + " Архив хранится 99 рабочих дней.")
    draft = MappingDraft(decision="relevant", summary="Вымышленный срок", matches=(ClauseMatch(
        clause_id="4.3", process=clause.process, publication_quote=SOURCE, clause_quote=RULE,
        action="Сверить срок ответа в течение 99 рабочих дней.",
    ),))
    result = validate_mapping(
        draft, publication=pub, regulation_version=SimpleNamespace(version="test", get_clause=lambda _: clause),
        candidate_clause_ids={"4.3"}, allowed_publication_quotes=(SOURCE,),
        allowed_clause_quotes={"4.3": (RULE,)}, prompt_version=version,
    )
    assert result.decision == "needs_review" and result.matches == ()
    assert "число" in result.reason and "99" not in result.reason


def test_regulator_destination_is_insufficient_for_copy_requirement():
    action = "Проверить направление копии ответа в Банк России."
    quote = "Банк отвечает на жалобу, которая поступила в Банк России."
    assert recommendation_issue(quote, RULE, action)
    assert not recommendation_issue(quote + " Банк направит копию ответа в Банк России.", RULE, action)
