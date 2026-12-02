"""Общий контракт адаптера источника публикаций (Issue #3, задел под Issue #9)."""

from __future__ import annotations

from datetime import date
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from radar.ingest.schemas import FetchedPublication


class PublicationLink(BaseModel):
    """Ссылка на публикацию, найденная при обходе раздела источника."""

    model_config = ConfigDict(frozen=True)

    url: str = Field(..., min_length=1)
    title: str | None = Field(default=None)
    published_on: date | None = Field(default=None)
    external_id: str | None = Field(default=None)


class SourceFetchError(RuntimeError):
    """Ошибка загрузки данных от внешнего источника (сеть, HTTP-статус, таймаут)."""


class SourceAdapter(Protocol):
    """Протокол адаптера официального источника публикаций (Банк России, pravo.gov.ru и др.)."""

    source_code: str
    source_name: str

    def discover_links(
        self,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> list[PublicationLink]:
        """Обойти настроенный раздел источника и вернуть список ссылок на публикации."""
        ...

    def fetch_publication(
        self,
        url: str,
        *,
        external_id: str | None = None,
        title: str | None = None,
        published_on: date | None = None,
    ) -> FetchedPublication:
        """Загрузить конкретную публикацию (HTML и/или PDF-вложения) и извлечь текст."""
        ...
