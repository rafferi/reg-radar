"""Synthetic quality regressions; no network, production database or holdout."""

from types import SimpleNamespace

import pytest

from radar.analysis import AnalysisService, ClassificationDraft, ClauseMatch, MappingDraft, PublicationInput
from radar.analysis.prompts import DEFAULT_PROMPT_VERSION
from radar.analysis.schemas import CompanyProfile
from radar.analysis.scope_v14 import education_only_announcement
from radar.analysis.validator import NEUTRAL_REVIEW_ACTION, validate_mapping
from radar.regulation.schemas import Clause
from test_analysis import StubAnalysisLLM, _make_store_with_v1
from test_quantities import RULE, SOURCE

TITLE = "Вебинар по финансовой грамотности начнётся в сентябре"
ANNOUNCEMENT = (
    "Бесплатные занятия пройдут в сентябре. Организаторы приглашают студентов. "
    "На вебинаре участники разберут лимиты денежных переводов."
)
PROFILE = CompanyProfile(name="Учебный банк", description="Банк", work_areas=("Денежные переводы",), focus_areas=("Переводы",))
BAD = "Сверить срок ответа в течение 99 рабочих дней."


@pytest.mark.parametrize(("body", "expected"), [
    (ANNOUNCEMENT, True),
    (ANNOUNCEMENT + " Банки обязаны по новому порядку приостанавливать переводы.", False),
    (ANNOUNCEMENT + " Установлен новый лимит на переводы.", False),
    (ANNOUNCEMENT + " Переводы между счетами приостанавливаются.", False),
    (ANNOUNCEMENT + " Вступили в силу правила. Банки теперь отвечают быстрее.", False),
    ("В сентябре состоится конкурс. Сведения о регистрации появятся позже.", False),
])
def test_only_clearly_educational_full_publications(body, expected):
    assert education_only_announcement(TITLE, body) is expected


@pytest.mark.parametrize(("version", "confidence", "body", "clip", "decision", "map_calls"), [
    ("analysis-v13", 1.0, ANNOUNCEMENT, None, "needs_review", 1),
    ("analysis-v14", 1.0, ANNOUNCEMENT, None, "irrelevant", 0),
    ("analysis-v14", 0.89, ANNOUNCEMENT, None, "needs_review", 1),
    ("analysis-v14", 1.0, ANNOUNCEMENT, 50, "needs_review", 0),
    ("analysis-v14", 1.0, ANNOUNCEMENT + " Банки обязаны проверять перевод.", None, "needs_review", 1),
])
def test_announcement_route_checks_model_confidence_and_full_text(version, confidence, body, clip, decision, map_calls):
    model = StubAnalysisLLM(classify_result=ClassificationDraft(
        decision="irrelevant", confidence=confidence, reason="Анонс", topic="Обучение",
    ), map_result=MappingDraft(decision="irrelevant", summary="Нет соответствия."))
    settings = {} if clip is None else {"max_publication_chars": clip}
    result = AnalysisService(regulation_store=_make_store_with_v1(), llm=model,
        prompt_version=version, **settings).analyze(PublicationInput(
            publication_id="v14-edu", source="cbr", title=TITLE, text=body,
            source_url="https://example.org/education",
        ), profile=PROFILE)
    assert result.decision == decision
    assert model.classify_calls == 1 and model.map_calls == map_calls


def check_pair(version, *, quotation=SOURCE, body=SOURCE, action=BAD, decision="relevant"):
    pub = PublicationInput(publication_id="v14-number", title="Обращения",
                           source="cbr", source_url="https://example.org/complaints", text=body)
    rule = Clause(clause_id="7.1", process="Претензии", text=RULE)
    match = ClauseMatch(clause_id="7.1", process="Претензии", action=action,
                        publication_quote=quotation, clause_quote=RULE)
    return validate_mapping(MappingDraft(decision=decision, summary="Ошибочный срок 99 дней.",
                        reason="Срок якобы 99 дней.", matches=(match,)),
        publication=pub, regulation_version=SimpleNamespace(version="training", get_clause=lambda _: rule),
        candidate_clause_ids={"7.1"}, prompt_version=version,
        allowed_publication_quotes=(quotation,), allowed_clause_quotes={"7.1": (RULE,)})


def test_valid_pair_with_unsupported_action_can_only_retain_evidence_for_review():
    assert not check_pair("analysis-v13").matches
    result = check_pair("analysis-v14", body=SOURCE + " Архив хранят 99 рабочих дней.")
    assert result.decision == "needs_review" and result.action_replaced
    match, = result.matches
    assert match.publication_quote == SOURCE and match.clause_quote == RULE
    assert match.action == NEUTRAL_REVIEW_ACTION
    assert "99" not in result.reason
    assert "99" not in result.checked_summary("Ошибочный срок 99 дней.")


@pytest.mark.parametrize("change", [
    {"body": SOURCE.replace("15", "14")},
    {"quotation": "Банк России рассматривает жалобы.", "body": "Банк России рассматривает жалобы."},
    {"action": "Установить срок ответа 99 рабочих дней."},
    {"action": "Проверить и внедрить срок 99 рабочих дней."},
    {"decision": "irrelevant"},
])
def test_v14_does_not_keep_illegitimate_pairs(change):
    outcome = check_pair("analysis-v14", **change)
    assert not outcome.matches and not outcome.action_replaced


def test_supported_recommendation_is_unchanged_and_default_not_promoted():
    action = "Сверить срок ответа в течение 15 рабочих дней."
    old = check_pair("analysis-v13", action=action)
    new = check_pair("analysis-v14", action=action)
    assert new == old and new.matches[0].action == action
    assert DEFAULT_PROMPT_VERSION == "analysis-v1"
