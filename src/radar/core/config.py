"""Читаем настройки при создании сервиса. Аргументы конструктора имеют приоритет."""
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8-sig", extra="ignore",
        env_ignore_empty=True, hide_input_in_errors=True, frozen=True,
    )
    database_url: SecretStr = SecretStr("sqlite:///data/local/reg_radar.db")
    radar_data_dir: Path = Path("data/local")
    radar_company_profile: Path = Path("examples/company-profile.json")
    radar_raw_dir: Path | None = None
    radar_models_dir: Path | None = None
    radar_onnx_model: str = "Xenova/multilingual-e5-small"
    radar_onnx_revision: str | None = None
    cbr_ca_bundle: str | None = None
    parser_timeout: float = Field(default=30, gt=0, le=600)
    parser_interval: int = Field(default=3600, ge=60)
    cors_origins: str = "http://localhost:5173"
    gigachat_credentials: SecretStr | None = None
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-3-Ultra"
    radar_analysis_prompt: Literal["analysis-v1", "analysis-v22"] = "analysis-v22"
    gigachat_embedding_model: str = "Embeddings"
    gigachat_ca_bundle_file: str | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    radar_log_file: bool = False

    @property
    def credentials(self) -> str | None:
        if self.gigachat_credentials is None:
            return None
        value = self.gigachat_credentials.get_secret_value().strip()
        return None if value == "your_base64_credentials_here" else value or None
