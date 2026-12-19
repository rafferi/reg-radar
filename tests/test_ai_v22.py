"""Проверка настроек рабочего сервиса и границ фильтра без вызовов провайдера."""
import pytest
from pydantic import ValidationError

from radar.analysis.genre_scope import confirmed_offtopic_without_match
from radar.analysis.llm import LLMResponseFormatError, extract_json_object
from radar.analysis.schemas import CompanyProfile, PublicationInput
from radar.core.config import Settings
from radar.product.service import build_service


def test_product_defaults_and_explicit_legacy_override(tmp_path, monkeypatch):
    monkeypatch.delenv("RADAR_ANALYSIS_PROMPT", raising=False)
    monkeypatch.delenv("GIGACHAT_MODEL", raising=False)
    defaults = Settings(_env_file=None)
    assert defaults.gigachat_model == "GigaChat-3-Ultra"
    assert defaults.radar_analysis_prompt == "analysis-v22"
    monkeypatch.setenv("RADAR_ANALYSIS_PROMPT", "analysis-v1")
    assert Settings(_env_file=None).radar_analysis_prompt == "analysis-v1"
    monkeypatch.setenv("RADAR_ANALYSIS_PROMPT", "analysis-v22")
    settings = Settings(
        _env_file=None, radar_data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'ai.db').as_posix()}",
        gigachat_credentials="test-only-no-network",
    )
    service = build_service(settings)
    try:
        assert service.analyzer.prompt_version == "analysis-v22"
        assert service.analyzer.model_name == settings.gigachat_model
    finally:
        service.stop_worker()
        service.publications.close()
    monkeypatch.setenv("RADAR_ANALYSIS_PROMPT", "missing")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_rate_table_is_not_silenced_for_other_profiles_or_mixed_text():
    profile = CompanyProfile(name="Банк", description="Выпуск карт и переводы денежных средств.",
                             focus_areas=("Операции по картам",))
    pub = PublicationInput(publication_id="example", source="cbr",
                           source_url="https://www.cbr.ru/hd_base/example/",
                           title="Ставки валютного свопа", text="Дата Ставка 01.01.2026 11%")
    check = confirmed_offtopic_without_match
    assert check(pub, profile) == "wholesale_interest_rate"
    assert not check(pub, profile.model_copy(update={"focus_areas": ("Казначейство",)}))
    assert not check(pub.model_copy(update={"source": "pravo"}), profile)
    assert not check(pub.model_copy(update={"extraction_status": "needs_review"}), profile)
    extra = " Банк обязан проверять выпуск карт."
    assert not check(pub.model_copy(update={"text": pub.text + " " * 25000 + extra}), profile)


@pytest.mark.parametrize("answer", ['{"x":1,"x":2}', '{"x":NaN}', '{} {}', '[{}]'])
def test_ambiguous_model_responses_are_rejected(answer):
    with pytest.raises(LLMResponseFormatError):
        extract_json_object(answer)
