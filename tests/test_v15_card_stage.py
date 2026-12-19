"""Strict, versioned issuance-stage selection. All examples are offline."""

import pytest

from radar.analysis.card_stage import confirmed_card_stage
from radar.analysis.prompts import DEFAULT_PROMPT_VERSION, mapping_evidence
from radar.analysis.schemas import PublicationInput
from radar.analysis.validator import NEUTRAL_REVIEW_ACTION
from radar.regulation.schemas import ClauseSearchHit
from test_v11_client_conditions import CARD, CLAIM, recovered

DOCUMENTS = ("Кредитной организации, которая открывает им карты с помощью посредника, "
             "надо убедиться, что для каждого клиента оформлены все необходимые документы.")
REMOTE = ("Рекомендуем организовать дистанционное взаимодействие с клиентами, "
          "получающими выплаты на платежные карты, для выпуска им национальных платежных инструментов.")
REFUSAL = ("Банки отказывают людям, информация о которых находится в базе, в выдаче новых карт.")
TARIFF = ("Таблица 2 Стоимость услуги. Выпуск (эмиссия) основной карты и выдача наличных.")
FRAUD = ("На них оформляют карты, через которые мошенники переводят украденные деньги.")


@pytest.mark.parametrize("quote", [DOCUMENTS, REMOTE, REFUSAL])
def test_concrete_stages_get_only_exact_evidence_for_manual_review(quote):
    assert confirmed_card_stage(quote, CARD)
    result = recovered(quote, CARD, version="analysis-v15", recover=False)
    assert result.decision == "needs_review"
    match, = result.matches
    assert match.publication_quote == quote and match.clause_quote == CARD
    assert match.action == NEUTRAL_REVIEW_ACTION


@pytest.mark.parametrize("quote", [
    TARIFF, FRAUD,
    "Банк России открывает им карты. Надо убедиться, что оформлены документы.",
    DOCUMENTS.replace("надо", "не надо"),
    DOCUMENTS.replace("открывает им карты", "выдаёт кредиты"),
    DOCUMENTS.replace("Кредитной организации", "Страховой организации"),
    DOCUMENTS.replace("документы", "регалии"),
    DOCUMENTS.rstrip(".") + "?",
    "Банк публикует тарифы за обслуживание карты. Банк проверяет документы о выдаче кредита.",
    "Мошенники утверждают: " + DOCUMENTS[0].lower() + DOCUMENTS[1:],
    REMOTE.replace("платежные карты", "лицевые счета"),
])
def test_context_does_not_turn_unrelated_material_into_verified_issuance(quote):
    assert not confirmed_card_stage(quote, CARD)


def test_new_match_cannot_override_wrong_rule_or_edited_quote():
    assert not recovered(DOCUMENTS, CARD, source=DOCUMENTS.replace("каждого", "любого"),
                         version="analysis-v15", recover=False).matches
    assert not recovered(DOCUMENTS, CARD, pub_whitelist=("Посторонний текст.",),
                         version="analysis-v15", recover=False).matches
    assert not recovered(DOCUMENTS, CLAIM, version="analysis-v15", recover=False).matches
    assert not recovered(FRAUD, CARD, version="analysis-v15", recover=False).matches


def test_explicit_condition_is_ranked_over_statistical_or_fraud_context():
    pub = PublicationInput(publication_id="v15-rank", source="cbr", title="Памятка",
            source_url="https://example.org/publication", text=f"{FRAUD}\n\n{DOCUMENTS}\n\n{REFUSAL}")
    hit = ClauseSearchHit(clause_id="7.2",process="Выпуск карт",text=CARD,
                          regulation_version="training",regulation_name="Учебный",score=1,distance=0)
    new = mapping_evidence(pub, (hit,), 250, prompt_version="analysis-v15")
    notes=[new.publication[k] for k in new.hints["7.2"]]
    assert notes and notes[0] in {DOCUMENTS, REFUSAL} and FRAUD not in notes
    assert DEFAULT_PROMPT_VERSION == "analysis-v1"
