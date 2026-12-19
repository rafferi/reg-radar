"""Test guarded filtering and genuine pre-contract scope, without network."""

import pytest

from radar.analysis import AnalysisService, ClassificationDraft, MappingDraft
from radar.analysis.document_genre import confirmed_context_only
from radar.analysis.prompts import DEFAULT_PROMPT_VERSION
from radar.analysis.schemas import CompanyProfile, PublicationInput
from test_analysis import StubAnalysisLLM, _make_store_with_v1
from test_v11_client_conditions import CARD, CLAIM, recovered

PROFILE=CompanyProfile(name="Учебный банк",description="Банк",work_areas=("Выпуск карт",),
                       focus_areas=("Платежи",))
STATS_TITLE="Объёмы операций сократились"
STATS_BODY="Объём снизился на 20%. Число операций сократилось до 2 млн. Комментарии опубликовали утром."
COURSE_TITLE="Занятия по финансовой грамотности начнутся весной"
COURSE_BODY="На занятиях слушатели разберут платежи и переводы. Для записи на курс нужна регистрация."
LAUNCH_TITLE="Начало эмиссии платёжной системы"
LAUNCH_BODY="Участники объявили о начале эмиссии. Банки протестировали в своей инфраструктуре новые карты."
DISCLOSE=("Банкам рекомендовано раскрывать для клиентов информацию об условиях выпуска дебетовых карт. "
          "Это позволит гражданам сравнить условия до заключения договора с кредитной организацией.")


@pytest.mark.parametrize(("title","body","genre"), [
    (STATS_TITLE,STATS_BODY,"retrospective_metrics"),
    (COURSE_TITLE,COURSE_BODY,"education"),
    (LAUNCH_TITLE,LAUNCH_BODY,"launch_announcement"),
])
def test_three_narrow_genres_do_not_create_alerts_by_themselves(title,body,genre):
    assert confirmed_context_only(title,body,PROFILE)==genre


@pytest.mark.parametrize(("title","body"), [
    (STATS_TITLE,STATS_BODY+" Теперь банки удерживают комиссию за перевод."),
    (STATS_TITLE,STATS_BODY+" Банк России обязал банки приостанавливать подозрительные операции."),
    (STATS_TITLE,"Мы ожидаем изменение показателей. Результаты установят после проверки."),
    (COURSE_TITLE,COURSE_BODY+" Вступили в силу правила регистрации претензий."),
    (COURSE_TITLE,COURSE_BODY+" Приостановка перевода выполняется до выяснения обстоятельств."),
    (LAUNCH_TITLE,LAUNCH_BODY+" Установлен новый обязательный порядок выдачи карт."),
])
def test_mixed_reports_and_actual_rules_are_never_filtered_by_genre(title,body):
    assert confirmed_context_only(title,body,PROFILE) is None


def test_profile_can_explicitly_include_monitoring_statistics():
    p=PROFILE.model_copy(update={"focus_areas":("Статистика платежей",)})
    assert confirmed_context_only(STATS_TITLE,STATS_BODY,p) is None


@pytest.mark.parametrize(("version","limit","body","expected"), [
    ("analysis-v16",24000,STATS_BODY,"needs_review"),
    ("analysis-v17",24000,STATS_BODY,"irrelevant"),
    ("analysis-v17",80,STATS_BODY,"needs_review"),
    ("analysis-v17",24000,STATS_BODY+" Банки обязаны блокировать переводы.","needs_review"),
])
def test_end_to_end_final_filter_keeps_mixed_and_truncated_publications(version,limit,body,expected):
    llm=StubAnalysisLLM(classify_result=ClassificationDraft(decision="relevant",confidence=1,
        topic="Операции",reason="Упомянуты операции."),
        map_result=MappingDraft(decision="needs_review",summary="Проверить.",matches=()))
    pub=PublicationInput(publication_id="genre-17",title=STATS_TITLE,source="cbr",
        text=body+" Дополнительные сведения о динамике.",source_url="https://example.org/report")
    result=AnalysisService(regulation_store=_make_store_with_v1(),llm=llm,prompt_version=version,
                           max_publication_chars=limit).analyze(pub,profile=PROFILE)
    assert result.decision == expected
    assert DEFAULT_PROMPT_VERSION == "analysis-v1"


def test_explicit_disclosure_at_contract_is_review_only_and_versioned():
    assert recovered(DISCLOSE,CARD,version="analysis-v16",recover=False).decision=="relevant"
    result=recovered(DISCLOSE,CARD,version="analysis-v17",recover=False)
    assert result.matches[0].publication_quote==DISCLOSE
    assert result.decision=="needs_review" and "при оформлении договора" in result.reason


@pytest.mark.parametrize(("quote","rule"), [
    (DISCLOSE.split(". ")[0]+".",CARD),
    (DISCLOSE.replace("до заключения","после заключения"),CARD),
    (DISCLOSE.replace("дебетовых карт","вкладов"),CARD),
    (DISCLOSE,CLAIM),
    ("Таблица 2: тариф на выпуск основной карты и снятие наличных.",CARD),
])
def test_missing_stage_product_or_rule_does_not_become_evidence(quote,rule):
    result=recovered(quote,rule,version="analysis-v17",recover=False)
    assert "при оформлении договора" not in (result.reason or "")
