"""An age cohort is not the policy for issuing cards."""

import pytest

from radar.analysis.prompts import DEFAULT_PROMPT_VERSION, load_prompt_bundle
from radar.analysis.reporting import reports_age_cohort_without_rule
from test_v11_client_conditions import CARD, CLIENT_AGE, recovered


STATISTIC = "За год увеличились выдачи карт молодым клиентам до 21 лет."


def test_v13_no_longer_turns_age_statistics_into_card_eligibility():
    old = recovered(STATISTIC, CARD, version="analysis-v12", recover=False)
    assert old.matches and old.decision == "needs_review"
    new = recovered(STATISTIC, CARD, version="analysis-v13", recover=False)
    assert not new.matches and new.decision == "needs_review"
    assert "Возрастная статистика" in new.reason


@pytest.mark.parametrize("source", [
    CLIENT_AGE,
    STATISTIC + " При оформлении карты гражданин должен подтвердить полномочия.",
    "Выросло число заявлений. С 14 лет гражданам доступны карты.",
    "За год увеличились выдачи карт. В классе учатся дети до 14 лет.",
])
def test_only_same_statement_trend_without_a_rule_is_treated_as_statistics(source):
    assert not reports_age_cohort_without_rule(source)


def test_valid_condition_preserved_and_default_is_not_promoted():
    old = recovered(CLIENT_AGE, CARD, version="analysis-v12", recover=False)
    new = recovered(CLIENT_AGE, CARD, version="analysis-v13", recover=False)
    assert new == old
    assert new.matches and new.decision == "needs_review"
    assert DEFAULT_PROMPT_VERSION == "analysis-v1"
    assert load_prompt_bundle("analysis-v13").map_system == load_prompt_bundle("analysis-v12").map_system
