"""Offline v11 alternate eligibility, quote boundaries and original v9 behavior."""

import pytest

from radar.analysis.client_conditions import client_condition_recovery_reason
from radar.analysis.schemas import ClauseMatch, MappingDraft, PublicationInput
from radar.analysis.validator import validate_mapping
from test_v9_validator import CARD, CLAIM, CLIENT_AGE
from test_v10_validator import NOTICE

V11 = "analysis-v11"
EXPLICIT_NOTICE = NOTICE.replace("клиентом уведомления", "клиентом уведомления кредитной организации")
HEADING = "Обзоры практик рассмотрения обращений."
ARCHIVED_PAIR = "К сожалению, в последнее время в дропперство активно стали втягивать подростков. " + CLIENT_AGE
NAMED_RECEIVER = (
    "Для возмещения суммы операции без согласия клиента клиент обязан направить в банк "
    "уведомление об использовании платежной карты без его согласия."
)


def recovered(
    quote, rule, *, source=None, pub_whitelist=None, clause_whitelist=None,
    candidates=frozenset({"7.2"}), version=V11, recover=True,
):
    from types import SimpleNamespace

    publication = PublicationInput(
        publication_id="trace-test", title="Содержание публикации", source="test",
        source_url="https://example.org/publication", text=source if source is not None else quote,
    )
    stored_rule = SimpleNamespace(clause_id="7.2", process="Внутренний процесс", text=rule)
    return validate_mapping(
        MappingDraft(decision="relevant", summary="Статус модели сам по себе не решает.", matches=(
            ClauseMatch(
                clause_id=stored_rule.clause_id, process=stored_rule.process,
                publication_quote=quote, clause_quote=rule, action="Сверить применимость.",
            ),
        )),
        publication=publication, regulation_version=SimpleNamespace(version="r1", get_clause=lambda _: stored_rule),
        candidate_clause_ids=candidates, prompt_version=version, client_condition_recovery=recover,
        allowed_publication_quotes=(quote,) if pub_whitelist is None else pub_whitelist,
        allowed_clause_quotes={"7.2": (rule,)} if clause_whitelist is None else clause_whitelist,
    )


def test_exact_archived_minor_card_sentence_is_only_manual_independent_evidence():
    reason = client_condition_recovery_reason(CLIENT_AGE, CARD, CARD)
    assert reason is not None and "не подтверждённая обязанность банка" in reason
    outcome = recovered(CLIENT_AGE, CARD)
    assert outcome.decision == "needs_review" and not outcome.rejected_matches
    assert outcome.matches[0].publication_quote == CLIENT_AGE
    assert outcome.matches[0].clause_quote == CARD
    assert outcome.matches[0].action.startswith("Проверить применимость")


@pytest.mark.parametrize("source", [
    CLIENT_AGE.rstrip(".") + "?",
    CLIENT_AGE.replace("могут", "не могут"),
    CLIENT_AGE.replace(" с разрешения родителей", ""),
    CLIENT_AGE.replace("С 14 лет они", "Взрослые граждане"),
    "Мошенники обещают, что " + CLIENT_AGE[0].lower() + CLIENT_AGE[1:],
    "С 14 лет они могут пользоваться счётом. Оформить карту можно с разрешения родителей.",
    "Родители могут оформить банковскую карту подростку с разрешения законного представителя.",
    "Банк России может оформить карту подростку с разрешения родителей.",
])
def test_mentions_without_exact_positive_minor_permission_are_not_alternate_evidence(source):
    assert client_condition_recovery_reason(source, CARD, CARD) is None
    assert not recovered(source, CARD).matches


def test_exact_archived_two_sentence_packet_can_resolve_minor_pronoun_without_fabricating_a_quote():
    assert client_condition_recovery_reason(ARCHIVED_PAIR, CARD, CARD)
    original = "Общие сведения. " + ARCHIVED_PAIR + " А мошенники распространяют рекламу."
    outcome = recovered(ARCHIVED_PAIR, CARD, source=original)
    assert outcome.decision == "needs_review"
    assert outcome.matches[0].publication_quote == ARCHIVED_PAIR
    assert not recovered("Речь шла о взрослых клиентах. " + CLIENT_AGE, CARD).matches
    assert not recovered("Мошенники обещали помощь подросткам. " + CLIENT_AGE, CARD).matches
    assert not recovered(ARCHIVED_PAIR + " А мошенники распространяют рекламу.", CARD).matches


def test_fraud_attribution_immediately_outside_selected_span_is_not_ignored():
    source = "Мошенники уверяют: " + CLIENT_AGE
    assert not recovered(CLIENT_AGE, CARD, source=source).matches
    source = "Мошенники используют разные схемы. " + CLIENT_AGE
    assert recovered(CLIENT_AGE, CARD, source=source).decision == "needs_review"
    assert recovered(CLIENT_AGE, CARD, source=source).matches


@pytest.mark.parametrize("rule", [
    "Сотрудник хранит документы после выпуска карты.",
    "После выпуска карты сотрудник проверяет анкету клиента.",
    "Банк передаёт сведения о выпущенных картах в реестр.",
    CLAIM,
])
def test_wrong_r_scope_is_rejected_even_with_a_good_publication_reference(rule):
    assert client_condition_recovery_reason(CLIENT_AGE, rule, rule) is None
    assert client_condition_recovery_reason(CLIENT_AGE, CARD, rule) is None
    assert not recovered(CLIENT_AGE, rule).matches


def test_candidate_and_both_quote_allowlists_are_required_for_the_alternate():
    assert not recovered(CLIENT_AGE, CARD, candidates=None).matches
    assert not recovered(CLIENT_AGE, CARD, candidates={"7.3"}).matches
    assert not recovered(CLIENT_AGE, CARD, pub_whitelist=("Посторонняя выдержка.",)).matches
    assert not recovered(CLIENT_AGE, CARD, clause_whitelist={"7.3": (CARD,)}).matches
    assert not recovered(CLIENT_AGE, CARD, source="В оригинале таких слов нет.").matches
    assert not recovered(CLIENT_AGE, CARD, source=CLIENT_AGE.replace(".", "?")).matches


def test_pr9_is_not_recovered_when_credit_organization_is_only_named_as_reimburser():
    assert client_condition_recovery_reason(NOTICE, CLAIM, CLAIM) is None
    assert not recovered(NOTICE, CLAIM).matches
    assert not recovered("Банк уведомляет клиента о каждой операции.", CLAIM).matches
    assert not recovered(EXPLICIT_NOTICE.replace("кредитной организации", "в Банк России", 1), CLAIM).matches


def test_single_condition_with_actual_client_notice_to_the_bank_is_review_only():
    outcome = recovered(EXPLICIT_NOTICE, CLAIM)
    assert outcome.decision == "needs_review" and not outcome.rejected_matches
    assert outcome.matches[0].publication_quote == EXPLICIT_NOTICE
    assert "не с действием сотрудника" in outcome.reason
    generic = "Сотрудник регистрирует обращения клиентов."
    assert not recovered(EXPLICIT_NOTICE, generic).matches
    named = recovered(NAMED_RECEIVER, CLAIM)
    assert named.decision == "needs_review" and named.matches[0].publication_quote == NAMED_RECEIVER
    assert not recovered(NAMED_RECEIVER.replace("в банк", "страховщику"), CLAIM).matches
    assert not recovered(NAMED_RECEIVER.replace("без согласия клиента", "с согласия клиента"), CLAIM).matches


@pytest.mark.parametrize(("source", "rule"), [(HEADING, CLAIM), (CLIENT_AGE, CARD), (NOTICE, CLAIM)])
def test_v11_primary_defaults_still_run_exact_v9_validation(source, rule):
    result = recovered(source, rule, recover=False)
    expected = recovered(source, rule, version="analysis-v9", recover=False)
    assert result == expected


def test_alternate_flag_cannot_change_prior_prompt_behavior():
    with pytest.raises(ValueError, match="one v11 candidate"):
        recovered(CLIENT_AGE, CARD, version="analysis-v9")
