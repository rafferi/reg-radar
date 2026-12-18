"""Offline v9 checks: evidence remains verbatim, actor and workflow must agree."""

from types import SimpleNamespace

import pytest

from radar.analysis.schemas import ClauseMatch, MappingDraft, PublicationInput
from radar.analysis.validator import validate_mapping
from radar.regulation.schemas import Clause

CARD = "До выпуска карты сотрудник проверяет анкету клиента и наличие подписанного заявления."
CLAIM = "Сотрудник регистрирует жалобу на спорное списание и направляет её в отдел претензионной работы."
REGISTRY = (
    "Начиная с этой даты, прежде чем выдать клиенту очередную карту, "
    "банки будут уточнять, сколькими он уже владеет."
)
ORGANIZATION = "Если финансовая организация нарушила ваши права, первым делом обратитесь в неё."
DEADLINE = "Вам должны ответить в течение 15 рабочих дней."
ESCALATION = "Если сроки прошли, обратитесь в интернет-приёмную регулятора."
GUIDANCE = (
    "Клиентоориентированность – это подход, при котором финансовая организация стремится "
    "решить проблему человека, изложенную в обращении, с максимальной пользой для него."
)
CLIENT_AGE = "С 14 лет они могут оформить банковскую карту с разрешения родителей."
CLIENT_NOTICE = (
    "В качестве условия возмещения кредитной организацией суммы операции, совершённой "
    "без согласия клиента, предусматривается направление клиентом уведомления."
)


def validate(source, rule, *, version="analysis-v9", quote=None, allowed=True, selected=None):
    quote = source if quote is None else quote
    clause = Clause(clause_id="7.2", process="Проверяемый процесс", text=rule)
    publication = PublicationInput(
        publication_id="test", title="Материал", source="test",
        source_url="https://example.org/source", text=source,
    )
    draft = MappingDraft(
        decision="relevant",
        summary="Тест",
        matches=(ClauseMatch(
            clause_id=clause.clause_id, process=clause.process, publication_quote=quote,
            clause_quote=rule, action="Сверить порядок.",
        ),),
    )
    rules = SimpleNamespace(version="stable", get_clause=lambda _: clause)
    return validate_mapping(
        draft, publication=publication, regulation_version=rules, prompt_version=version,
        candidate_clause_ids={clause.clause_id},
        allowed_publication_quotes=(quote if selected is None else selected,) if allowed else None,
        allowed_clause_quotes={clause.clause_id: (rule,)} if allowed else None,
    )


@pytest.mark.parametrize("version", ["analysis-v7", "analysis-v8"])
def test_old_workflow_policy_is_unchanged(version):
    assert validate(REGISTRY, CARD, version=version).decision == "needs_review"
    assert validate(f"{ORGANIZATION} {DEADLINE}", CLAIM, version=version).decision == "needs_review"


def test_registry_issuance_picks_specific_recipient_and_ordinal_without_accepting_data_transfer():
    assert validate(REGISTRY, CARD).decision == "relevant"
    # Even in a linked paragraph the other operative process remains distinct.
    transfer = "Банк направляет сведения о картах в систему учета платежных карт."
    combined = validate(transfer + " " + REGISTRY, CARD)
    assert combined.decision == "relevant" and combined.matches[0].publication_quote.endswith(REGISTRY)
    wrong = validate("Банк направляет сведения о картах в систему учета платежных карт.", CARD)
    assert wrong.decision == "needs_review" and not wrong.matches


def test_deadline_keeps_identity_across_adjacent_sentences_and_later_escalation():
    combined = f"{ORGANIZATION} {DEADLINE} {ESCALATION}"
    valid = validate(combined, CLAIM)
    assert valid.decision == "relevant" and valid.matches[0].publication_quote == combined

    detached = validate(combined, CLAIM, quote=DEADLINE)
    assert detached.decision == "needs_review" and not detached.matches
    other_actor = validate(f"Регулятор принимает жалобы. {DEADLINE}", CLAIM)
    assert other_actor.decision == "needs_review" and not other_actor.matches
    onboarding = validate(f"Для открытия счёта обратитесь в банк. {DEADLINE}", CLAIM)
    assert onboarding.decision == "needs_review" and not onboarding.matches


@pytest.mark.parametrize("source", [
    "При этом Банк России оценивает ответы на жалобы.",
    "Письменные жалобы рассматриваются Банком России.",
    "Клиент подаёт жалобу в банк.",
])
def test_different_operative_actors_are_not_inferred_to_be_bank_employees(source):
    result = validate(source, CLAIM)
    assert result.decision == "needs_review" and not result.matches
    assert "Разные исполнители" in result.rejected_matches[0].reason


def test_authority_as_speaker_or_sender_is_not_treated_as_responder():
    source = "Регулятор напоминает: финансовые организации обязаны отвечать на жалобы в течение 15 дней."
    assert validate(source, CLAIM).decision == "relevant"
    source = "Финансовая организация обязана рассматривать жалобы, направленные Банком России."
    assert validate(source, CLAIM).decision == "relevant"


@pytest.mark.parametrize(("source", "clause", "reason"), [
    (CLIENT_AGE, CARD, "Условие для клиента"),
    (CLIENT_NOTICE, CLAIM, "Уведомление клиента"),
    (GUIDANCE, CLAIM, "а не прямое требование"),
])
def test_client_conditions_and_optional_guidance_allow_only_manual_applicability(source, clause, reason):
    result = validate(source, clause)
    assert result.decision == "needs_review" and not result.rejected_matches
    assert reason in result.reason
    assert result.matches[0].publication_quote == source
    assert result.matches[0].clause_quote == clause
    assert result.matches[0].action.startswith("Проверить применимость")


def test_v9_never_loosens_the_exact_rendered_quote_contract_for_valid_looking_language():
    assert not validate(REGISTRY, CARD, allowed=False).matches
    assert not validate(REGISTRY, CARD, selected="Другой фрагмент.").matches
    fake = REGISTRY.replace("владеет", "оплатил")
    assert not validate(REGISTRY, CARD, quote=fake).matches
    assert not validate(REGISTRY.rstrip(".") + "?", CARD, quote=REGISTRY.rstrip(".")).matches
