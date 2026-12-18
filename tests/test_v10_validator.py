"""Offline v10 tests for operative complaint evidence and exact client preconditions."""

import pytest

from test_v9_validator import CARD, CLAIM, CLIENT_AGE, DEADLINE, GUIDANCE, ORGANIZATION, validate

V10 = "analysis-v10"
NOTICE = (
    "В качестве условия возмещения кредитной организацией совершенной без согласия клиента суммы "
    "операции с использованием электронного средства платежа предусматривается направление клиентом "
    "уведомления об утрате электронного средства платежа и (или) о его использовании без согласия клиента."
)


@pytest.mark.parametrize("fragment", [
    "Обзоры практик рассмотрения обращений.",
    "Некоторые финансовые организации достаточно формально относятся к рассмотрению обращений граждан.",
    "Подготовка ответа на обращение в течение 15 рабочих дней.",
    GUIDANCE,
])
def test_topic_or_generic_quality_does_not_confirm_a_complaint_procedure(fragment):
    outcome = validate(fragment, CLAIM, version=V10)
    assert outcome.decision == "needs_review" and not outcome.matches
    assert "нет подтверждённого действия" in outcome.rejected_matches[0].reason


def test_analysis_v9_legacy_heading_decisions_are_not_reinterpreted():
    legacy = validate("Обзоры практик рассмотрения обращений.", CLAIM, version="analysis-v9")
    assert legacy.decision == "relevant" and len(legacy.matches) == 1
    assert validate(GUIDANCE, CLAIM, version="analysis-v9").matches


@pytest.mark.parametrize("fragment", [
    "Финансовая организация обязана ответить на любую письменную жалобу в течение 15 дней.",
    "Отвечать на обращения граждан они должны в течение 15 рабочих дней.",
    "Рассмотрение обращений осуществляется в течение 15 рабочих дней.",
    f"{ORGANIZATION} {DEADLINE}",
])
def test_operative_handling_and_genuinely_linked_deadline_stay_usable(fragment):
    outcome = validate(fragment, CLAIM, version=V10)
    assert outcome.decision == "relevant" and len(outcome.matches) == 1
    assert outcome.matches[0].publication_quote == fragment


def test_specific_response_guidance_is_only_manual_and_preserves_both_verbatim_quotes():
    guidance = "Сообщайте заявителю о ходе и результатах рассмотрения его обращения."
    outcome = validate(guidance, CLAIM, version=V10)
    assert outcome.decision == "needs_review" and not outcome.rejected_matches
    assert outcome.matches[0].publication_quote == guidance
    assert outcome.matches[0].clause_quote == CLAIM
    assert "не прямое требование" in outcome.reason


def test_actual_long_customer_dispute_notice_can_only_be_a_review_lead():
    outcome = validate(NOTICE, CLAIM, version=V10)
    assert outcome.decision == "needs_review" and not outcome.rejected_matches
    match = outcome.matches[0]
    assert match.publication_quote == NOTICE and match.clause_quote == CLAIM
    assert match.action.startswith("Проверить применимость")
    assert "а не как действие сотрудника" in outcome.reason
    assert not validate(NOTICE, CLAIM, version="analysis-v9").matches


@pytest.mark.parametrize("notice", [
    "Банк уведомляет клиента о каждой операции по указанным контактным данным.",
    NOTICE.replace("предусматривается", ". Предусматривается"),
    NOTICE.replace("направление клиентом уведомления", "направление уведомления клиенту"),
    NOTICE.replace("совершенной без согласия клиента суммы", "суммы").replace("без согласия клиента", "с согласия клиента"),
    NOTICE.replace("направление клиентом уведомления", "направление клиентом уведомления в суд"),
])
def test_routine_role_reversed_or_scattered_notice_does_not_establish_dispute_workflow(notice):
    assert not validate(notice, CLAIM, version=V10).matches


def test_dispute_condition_does_not_ground_a_generic_clause_or_relax_packet_validation():
    generic = "Сотрудник регистрирует все поступившие письма и обращения."
    assert not validate(NOTICE, generic, version=V10).matches
    assert not validate(NOTICE, CLAIM, version=V10, selected="Иная выдержка.").matches
    assert not validate(NOTICE, CLAIM, version=V10, allowed=False).matches


def test_minor_card_permission_stays_review_only_and_not_a_bank_obligation():
    outcome = validate(CLIENT_AGE, CARD, version=V10)
    assert outcome.decision == "needs_review" and not outcome.rejected_matches
    assert outcome.matches[0].action.startswith("Проверить применимость")
    assert "а не подтверждённая обязанность банка" in outcome.reason
    express_bank_duty = "При оформлении карты несовершеннолетнему банк обязан проверять согласие родителей."
    bank = validate(express_bank_duty, CARD, version=V10)
    assert bank.decision == "relevant" and len(bank.matches) == 1
