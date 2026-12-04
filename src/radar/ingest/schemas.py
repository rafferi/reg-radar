"""Pydantic-схемы данных для сбора публикаций и истории редакций (Issue #3)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ExtractionStatus = Literal["ok", "needs_review"]
IngestOutcome = Literal["created", "new_revision", "unchanged", "error"]


class RawAttachment(BaseModel):
    """Исходное вложение публикации (например, PDF или дополнительный HTML)."""

    model_config = ConfigDict(frozen=True)

    url: str = Field(..., min_length=1, description="Прямая ссылка на вложение")
    filename: str = Field(..., min_length=1, description="Имя файла вложения")
    content_type: str = Field(default="application/octet-stream", description="MIME-тип вложения")
    content: bytes = Field(..., description="Исходные байты вложения")

    @field_validator("url", "filename")
    @classmethod
    def _require_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Поле не должно быть пустым")
        return cleaned


class FetchedPublication(BaseModel):
    """Результат работы адаптера источника по одной публикации.

    Этот объект передаётся из адаптера (`CbrAdapter` и др.) в сервис сохранения (`IngestService`),
    а также служит контрактом обмена между сбором (Валерий), БД/API (Артём) и анализом (Константин).
    """

    model_config = ConfigDict(frozen=True)

    source: str = Field(..., min_length=1, description="Код источника, например 'cbr'")
    source_name: str = Field(..., min_length=1, description="Человекочитаемое название источника, например 'Банк России'")
    external_id: str = Field(..., min_length=1, description="Устойчивый идентификатор документа в источнике")
    canonical_url: str = Field(..., min_length=1, description="Каноническая ссылка на официальную публикацию")
    title: str = Field(..., min_length=1, description="Заголовок публикации")
    published_on: date | None = Field(default=None, description="Дата публикации на сайте источника")
    fetched_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="Время получения документа в UTC",
    )
    raw_html: str | None = Field(default=None, description="Исходный HTML страницы публикации")
    attachments: tuple[RawAttachment, ...] = Field(
        default=(),
        description="Исходные вложения публикации (PDF и др.)",
    )
    extracted_text: str = Field(default="", description="Полный извлечённый текст публикации и вложений")
    content_hash: str = Field(..., min_length=1, description="SHA-256 хеш нормализованного текста")
    extraction_status: ExtractionStatus = Field(
        default="ok",
        description="Результат извлечения текста: 'ok' или 'needs_review' для нечитаемых материалов",
    )
    extraction_error: str | None = Field(
        default=None,
        description="Причина отправки на ручную проверку (например, PDF без текстового слоя)",
    )

    @field_validator("source", "source_name", "external_id", "canonical_url", "title", "content_hash")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Поле не должно быть пустым")
        return cleaned


class RevisionRecord(BaseModel):
    """Сохранённая редакция (версия) публикации в базе данных."""

    model_config = ConfigDict(frozen=True)

    id: int = Field(..., description="Внутренний ID редакции в БД")
    publication_id: int = Field(..., description="ID родительской публикации в БД")
    revision: int = Field(..., ge=1, description="Порядковый номер редакции (1, 2, ...)")
    title: str = Field(..., min_length=1, description="Заголовок на момент данной редакции")
    published_on: date | None = Field(default=None, description="Дата публикации")
    fetched_at: datetime = Field(..., description="Время получения редакции в UTC")
    content_hash: str = Field(..., min_length=1, description="SHA-256 хеш текста редакции")
    extracted_text: str = Field(..., description="Полный извлечённый текст редакции")
    original_path: str | None = Field(
        default=None,
        description="Относительный или абсолютный путь к сохранённому оригиналу (HTML/PDF)",
    )
    attachment_paths: tuple[str, ...] = Field(
        default=(),
        description="Пути к сохранённым файлам вложений этой редакции",
    )
    extraction_status: ExtractionStatus = Field(default="ok")
    extraction_error: str | None = Field(default=None)


class PublicationRecord(BaseModel):
    """Сохранённая публикация с историей редакций (объект `Publication / Revision` из architecture.md)."""

    model_config = ConfigDict(frozen=True)

    id: int = Field(..., description="Внутренний ID публикации в БД")
    source: str = Field(..., min_length=1)
    source_name: str = Field(..., min_length=1)
    external_id: str = Field(..., min_length=1)
    canonical_url: str = Field(..., min_length=1)
    created_at: datetime
    updated_at: datetime
    revisions: tuple[RevisionRecord, ...] = Field(default=())

    @property
    def latest_revision(self) -> RevisionRecord | None:
        """Вернуть последнюю редакцию публикации."""
        return self.revisions[-1] if self.revisions else None


class IngestAttemptRecord(BaseModel):
    """Запись о неудачной попытке загрузки публикации или вложения (хранится отдельно от редакций)."""

    model_config = ConfigDict(frozen=True)

    id: int = Field(..., description="Внутренний ID записи об ошибке в БД")
    source: str = Field(..., min_length=1)
    external_id: str | None = Field(default=None)
    canonical_url: str = Field(..., min_length=1)
    error_message: str = Field(..., min_length=1)
    attempted_at: datetime


class IngestItemResult(BaseModel):
    """Результат обработки одной публикации при сохранении."""

    model_config = ConfigDict(frozen=True)

    source: str
    external_id: str | None = None
    canonical_url: str
    outcome: IngestOutcome
    publication_id: int | None = None
    revision: int | None = None
    error: str | None = None


class IngestRunReport(BaseModel):
    """Итоговый отчёт обхода источника (для логов, API и проверки приёмки)."""

    model_config = ConfigDict(frozen=True)

    source: str
    started_at: datetime
    finished_at: datetime
    total_seen: int = 0
    created_count: int = 0
    new_revision_count: int = 0
    unchanged_count: int = 0
    error_count: int = 0
    items: tuple[IngestItemResult, ...] = Field(default=())
