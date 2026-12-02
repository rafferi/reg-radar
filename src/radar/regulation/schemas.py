"""Pydantic-схемы данных для регламента и его пунктов (Issue #2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RegulationStatus = Literal["indexing", "active", "inactive", "failed"]


class Clause(BaseModel):
    """Один пронумерованный пункт внутреннего регламента.

    Поля соответствуют объекту `Regulation / Clause` в `architecture.md`:
    - `clause_id`: устойчивый номер пункта (например, "4.2" или "4.2.1")
    - `process`: название процесса / раздела
    - `text`: точный текст пункта для RAG и последующей проверки цитат в Issue #5
    """

    model_config = ConfigDict(frozen=True)

    clause_id: str = Field(..., min_length=1, description="Устойчивый номер пункта, например '4.2'")
    process: str = Field(..., min_length=1, description="Название процесса или заголовка пункта")
    text: str = Field(..., min_length=1, description="Точный текст пункта регламента")

    @field_validator("clause_id", "process", "text")
    @classmethod
    def _strip_and_require_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Поле не должно быть пустым")
        return cleaned


class RegulationVersion(BaseModel):
    """Неизменяемый снимок загруженной версии регламента и её пунктов."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., min_length=1, description="Название регламента")
    version: str = Field(..., min_length=1, description="Уникальный идентификатор версии, например 'training-v1'")
    source_filename: str | None = Field(default=None, description="Исходное имя Markdown-файла")
    content_hash: str = Field(..., min_length=1, description="SHA-256 хеш исходного Markdown")
    embedding_model: str = Field(..., min_length=1, description="Название модели эмбеддингов, которой построен индекс")
    collection_name: str = Field(..., min_length=1, description="Имя коллекции в Chroma для этой версии")
    status: RegulationStatus = Field(default="indexing", description="Состояние сборки и активности версии")
    is_active: bool = Field(default=False, description="Является ли эта версия текущей активной для поиска")
    clauses: tuple[Clause, ...] = Field(..., min_length=1, description="Неизменяемый кортеж пунктов этой версии")
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    error_message: str | None = Field(default=None, description="Причина сбоя, если status == 'failed'")

    def get_clause(self, clause_id: str) -> Clause | None:
        """Вернуть точный пункт по его ID или None, если такого пункта нет в этой версии."""
        for clause in self.clauses:
            if clause.clause_id == clause_id:
                return clause
        return None


class ClauseSearchHit(BaseModel):
    """Результат семантического поиска одного пункта регламента в Chroma."""

    model_config = ConfigDict(frozen=True)

    clause_id: str
    process: str
    text: str
    regulation_name: str
    regulation_version: str
    distance: float = Field(..., description="Косинусное расстояние Chroma (меньше = ближе по смыслу)")
    score: float = Field(..., description="Условная близость (1 - distance)")
