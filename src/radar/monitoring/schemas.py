"""Pydantic-схемы мониторинга: статусы источников, настройки, уведомления и журнал запусков."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KNOWN_SOURCES: dict[str, str] = {
    "cbr": "Банк России",
    "pravo": "Официальное опубликование правовых актов",
}

RunStatus = Literal["running", "completed", "failed"]
NotificationDecision = Literal["relevant", "needs_review"]


def _validate_timezone(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Часовой пояс не должен быть пустым")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Неизвестный часовой пояс IANA: '{cleaned}'") from exc
    return cleaned


def _validate_sources(values: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        code = raw.strip().lower()
        if not code:
            continue
        if code not in KNOWN_SOURCES:
            allowed = ", ".join(sorted(KNOWN_SOURCES))
            raise ValueError(f"Неизвестный код источника '{code}'. Допустимые: {allowed}")
        if code not in seen:
            seen.add(code)
            normalized.append(code)
    return normalized


class SourceStatusResponse(BaseModel):
    """Статус одного источника публикаций (ответ `GET /sources/status`)."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(..., min_length=1, description="Код источника ('cbr', 'pravo')")
    source_name: str = Field(..., min_length=1, description="Человекочитаемое название источника")
    last_attempt: datetime | None = Field(default=None, description="Время последней проверки (ISO 8601)")
    last_success: datetime | None = Field(default=None, description="Время последней успешной проверки (ISO 8601)")
    documents_found: int = Field(default=0, ge=0, description="Количество найденных документов в последнем запуске")
    error: str | None = Field(default=None, description="Безопасный текст последней ошибки или None")


class IngestRunRecord(BaseModel):
    """Запись журнала одного запуска сбора по источнику."""

    model_config = ConfigDict(frozen=True)

    id: int
    source: str
    source_name: str
    started_at: datetime
    finished_at: datetime | None = None
    status: RunStatus
    documents_found: int = 0
    created_count: int = 0
    new_revision_count: int = 0
    unchanged_count: int = 0
    error_count: int = 0
    error_message: str | None = None


class ServiceSettingsSchema(BaseModel):
    """Сохраняемые настройки мониторинга (`GET /settings` и ответ `PATCH /settings`)."""

    model_config = ConfigDict(frozen=True)

    interval_seconds: int = Field(default=3600, ge=60, description="Интервал проверки источников в секундах (от 60)")
    timezone: str = Field(default="Europe/Moscow", description="Часовой пояс в формате IANA")
    sources: list[str] = Field(
        default_factory=lambda: ["cbr", "pravo"],
        description="Список активных источников мониторинга",
    )
    notifications_enabled: bool = Field(default=True, description="Включены ли уведомления внутри приложения")

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        return _validate_timezone(value)

    @field_validator("sources")
    @classmethod
    def _check_sources(cls, values: list[str]) -> list[str]:
        return _validate_sources(values)


class ServiceSettingsPatch(BaseModel):
    """Частичное обновление настроек мониторинга (`PATCH /settings`)."""

    model_config = ConfigDict(extra="forbid")

    interval_seconds: int | None = Field(default=None, ge=60)
    timezone: str | None = Field(default=None)
    sources: list[str] | None = Field(default=None)
    notifications_enabled: bool | None = Field(default=None)

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str | None) -> str | None:
        return _validate_timezone(value) if value is not None else None

    @field_validator("sources")
    @classmethod
    def _check_sources(cls, values: list[str] | None) -> list[str] | None:
        return _validate_sources(values) if values is not None else None

    @model_validator(mode="after")
    def _require_at_least_one_field(self) -> ServiceSettingsPatch:
        if not self.model_fields_set:
            raise ValueError("Необходимо передать хотя бы один параметр для обновления")
        return self


class NotificationResponse(BaseModel):
    """Уведомление внутри приложения (`GET /notifications`, `PATCH /notifications/{id}/read`)."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(..., min_length=1, description="Строковый ID уведомления")
    publication_id: str = Field(..., min_length=1, description="ID публикации для перехода в карточку")
    revision: int = Field(default=1, ge=1, description="Номер редакции публикации")
    title: str = Field(..., min_length=1, description="Заголовок публикации")
    created_at: datetime = Field(..., description="Время создания уведомления (ISO 8601)")
    read: bool = Field(default=False, description="Статус прочтения")
    decision: NotificationDecision = Field(..., description="Решение анализа: relevant или needs_review")
    reason: str = Field(..., min_length=1, description="Причина уведомления")


class ErrorProblem(BaseModel):
    """Описание ошибки в формате OpenAPI контракта."""

    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorEnvelope(BaseModel):
    """Единая обёртка ответа об ошибке `{"error": {...}}`."""

    error: ErrorProblem
