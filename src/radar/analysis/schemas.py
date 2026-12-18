"""Pydantic-схемы входа и результата классификации и RAG-анализа (Issue #5).

Контракт полностью соответствует объекту `Analysis / Match`, примеру карточки
`GET /publications/demo-01` и таблице состояний из `architecture.md`, а входная
модель `PublicationInput` совместима с объектами сбора из Issue #3.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal, NamedTuple

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

ProcessingStatus = Literal["pending", "completed", "failed"]
AnalysisDecision = Literal["relevant", "irrelevant", "needs_review"]
ExtractionStatus = Literal["ok", "needs_review"]


def _require_non_empty(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Поле не должно быть пустым")
    return cleaned


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class CompanyProfile(BaseModel):
    """Профиль финансовой организации, для которой оценивается релевантность публикаций."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., min_length=1, description="Название компании")
    description: str = Field(..., min_length=1, description="Краткое описание деятельности и продуктов")
    work_areas: tuple[str, ...] = Field(default=(), description="Направления работы компании")
    focus_areas: tuple[str, ...] = Field(
        ...,
        min_length=1,
        description="Темы публикаций, интересующие компанию",
    )
    excluded_areas: tuple[str, ...] = Field(
        default=(),
        description="Явно не относящиеся к компании отрасли/лицензии",
    )

    @field_validator("name", "description")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)

    @field_validator("work_areas", "focus_areas", "excluded_areas")
    @classmethod
    def _clean_area_items(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.strip() for item in values if item.strip()))

    @model_validator(mode="after")
    def _validate_focus_not_empty(self) -> CompanyProfile:
        if not self.focus_areas:
            raise ValueError("Список focus_areas должен содержать хотя бы одну непустую зону.")
        return self

    def to_prompt_text(self) -> str:
        """Сформировать компактное текстовое описание профиля для промпта LLM."""
        lines = [
            f"Организация: {self.name}",
            f"Профиль: {self.description}",
        ]
        if self.work_areas:
            lines.append("Направления работы:")
            lines.extend(f"- {area}" for area in self.work_areas)
        lines.append("Ключевые зоны контроля:")
        lines.extend(f"- {area}" for area in self.focus_areas)
        if self.excluded_areas:
            lines.append("Не относится к организации:")
            lines.extend(f"- {area}" for area in self.excluded_areas)
        return "\n".join(lines)


class PublicationInput(BaseModel):
    """Входной объект публикации для анализа (совместим с Issue #3 и API)."""

    model_config = ConfigDict(frozen=True)

    publication_id: str = Field(..., min_length=1, description="Устойчивый ID публикации")
    revision: int = Field(default=1, ge=1, description="Номер редакции публикации")
    title: str = Field(..., min_length=1, description="Заголовок официальной публикации")
    source: str = Field(..., min_length=1, description="Источник, например 'Банк России'")
    source_url: str = Field(..., min_length=1, description="Каноническая ссылка на оригинал")
    published_on: date | None = Field(default=None, description="Дата публикации")
    text: str = Field(default="", description="Сохранённый извлечённый текст публикации")
    extraction_status: ExtractionStatus = Field(
        default="ok",
        description="Статус извлечения текста ('ok' или 'needs_review' для нечитаемых PDF)",
    )
    extraction_error: str | None = Field(
        default=None,
        description="Причина проблемы извлечения, если extraction_status == 'needs_review'",
    )
    content_hash: str | None = Field(default=None, description="SHA-256 хеш текста редакции")

    @field_validator("publication_id", "title", "source", "source_url")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)

    @field_validator("extraction_error", "content_hash")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class AnalysisPolicy(BaseModel):
    """Effective local pipeline settings covered by a stored analysis fingerprint."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    revision: str = Field(min_length=1)
    top_k: int = Field(gt=0)
    irrelevant_confidence_threshold: float = Field(ge=0, le=1)
    max_publication_chars: int = Field(gt=0)
    classify_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    map_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ClassificationDraft(BaseModel):
    """Структурированный ответ модели на этапе первичной классификации."""

    model_config = ConfigDict(frozen=True)

    decision: AnalysisDecision = Field(..., description="Предварительное решение классификатора")
    topic: str = Field(..., min_length=1, description="Определённая тема публикации")
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Уверенность классификатора от 0.0 до 1.0",
    )
    reason: str = Field(..., min_length=1, description="Краткое обоснование решения")
    search_queries: tuple[str, ...] = Field(
        default=(),
        description="1-3 коротких поисковых запроса для поиска пунктов в Chroma",
    )

    @field_validator("topic", "reason")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)

    @field_validator("search_queries")
    @classmethod
    def _clean_queries(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(item.strip() for item in values if item and item.strip())


class ClauseMatch(BaseModel):
    """Сопоставление публикации с конкретным пунктом внутреннего регламента.

    Поля соответствуют элементам `matches[]` в `architecture.md`.
    """

    model_config = ConfigDict(frozen=True)

    clause_id: str = Field(..., min_length=1, description="Номер пункта регламента, например '4.2'")
    process: str = Field(..., min_length=1, description="Название процесса из пункта регламента")
    publication_quote: str = Field(
        ...,
        min_length=1,
        description="Дословная выдержка из сохранённого текста публикации",
    )
    clause_quote: str = Field(
        ...,
        min_length=1,
        description="Дословная выдержка из сохранённого текста пункта регламента",
    )
    action: str = Field(
        ...,
        min_length=1,
        description="Короткая проверяемая рекомендация для специалиста",
    )

    @field_validator("clause_id", "process", "publication_quote", "clause_quote", "action")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)


class MappingDraft(BaseModel):
    """Сырой структурированный ответ модели на этапе RAG-сопоставления (до валидации)."""

    model_config = ConfigDict(frozen=True)

    decision: AnalysisDecision = Field(..., description="Решение после сравнения с пунктами")
    summary: str = Field(
        ...,
        min_length=1,
        description="Короткая сводка 'что изменилось' (1-2 предложения под Mini App и ТГ)",
    )
    reason: str | None = Field(
        default=None,
        description="Пояснение решения или причина ручной проверки",
    )
    matches: tuple[ClauseMatch, ...] = Field(
        default=(),
        description="Предложенные моделью совпадения с пунктами (подлежат строгой проверке)",
    )

    @field_validator("summary")
    @classmethod
    def _clean_summary(cls, value: str) -> str:
        return _require_non_empty(value)

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class RejectedMatch(BaseModel):
    """Запись об отклонённом детерминированным валидатором совпадении модели."""

    model_config = ConfigDict(frozen=True)

    clause_id: str = Field(..., min_length=1, description="Указанный моделью номер пункта")
    reason: str = Field(..., min_length=1, description="Точная причина отклонения валидатором")

    @field_validator("clause_id", "reason")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)


class IndependentEvidence(NamedTuple):
    """Provenance for one accepted, deterministic fallback pair; never a model proposal."""

    clause_id: str
    publication_ref: str
    clause_ref: str
    method: Literal["client_condition", "alternate_process"] = "client_condition"
    rejected_refs: tuple[tuple[str, str], ...] = ()


class AnalysisResult(BaseModel):
    """Финальный неизменяемый результат анализа одной редакции публикации."""

    model_config = ConfigDict(frozen=True)
    # Internal only: enough to independently rebuild the exact evidence packet before saving.
    _mapping_scope: tuple[tuple[str, ...], int] | None = PrivateAttr(default=None)
    _independent_evidence: tuple[IndependentEvidence, ...] = PrivateAttr(default=())

    @property
    def independent_evidence(self) -> tuple[IndependentEvidence, ...]:
        """Accepted fallback provenance, separate from the public card and raw model draft."""
        return self._independent_evidence

    publication_id: str = Field(..., min_length=1)
    revision: int = Field(default=1, ge=1)
    title: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    source_url: str = Field(..., min_length=1)
    published_on: date | None = Field(default=None)

    processing_status: ProcessingStatus = Field(
        ..., description="Статус обработки: completed / pending / failed"
    )
    decision: AnalysisDecision | None = Field(
        default=None,
        description="Решение по релевантности (строго None при pending/failed)",
    )
    topic: str | None = Field(default=None, description="Определённая тема документа")
    summary: str | None = Field(default=None, description="Короткое объяснение изменений")
    reason: str | None = Field(
        default=None,
        description="Обоснование решения или причина отправки на ручную проверку",
    )

    regulation_version: str | None = Field(
        default=None,
        description="Точная версия регламента, по которой выполнялся поиск и проверка",
    )
    model: str | None = Field(default=None, description="Использованная модель LLM (например, GigaChat-2)")
    prompt_version: str = Field(..., min_length=1, description="Версия системных промптов")

    matches: tuple[ClauseMatch, ...] = Field(
        default=(),
        description="Только детерминированно подтверждённые совпадения с пунктами",
    )
    rejected_matches: tuple[RejectedMatch, ...] = Field(
        default=(),
        description="Неподтверждённые предложения модели, исключённые валидатором",
    )
    error_message: str | None = Field(
        default=None,
        description="Причина сбоя, если processing_status == 'failed'",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("publication_id", "title", "source", "source_url", "prompt_version")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        return _require_non_empty(value)

    @field_validator("topic", "summary", "reason", "regulation_version", "model", "error_message")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @model_validator(mode="after")
    def _enforce_state_invariants(self) -> AnalysisResult:
        """Гарантировать инварианты таблицы состояний из `architecture.md`."""
        if self.processing_status in ("pending", "failed"):
            if self.decision is not None:
                raise ValueError(
                    f"При processing_status='{self.processing_status}' поле decision должно быть None."
                )
            if self.matches:
                raise ValueError(
                    f"При processing_status='{self.processing_status}' список matches должен быть пустым."
                )
            if self.processing_status == "failed" and not self.error_message:
                raise ValueError("При processing_status='failed' необходимо указать error_message.")
            return self

        # processing_status == "completed"
        if self.decision is None:
            raise ValueError("При processing_status='completed' поле decision обязательно.")
        if self.decision == "irrelevant" and self.matches:
            raise ValueError("При decision='irrelevant' список matches должен быть пустым.")
        if self.decision == "relevant":
            if not self.matches:
                raise ValueError(
                    "При decision='relevant' должен быть хотя бы один подтверждённый пункт в matches."
                )
            if not self.regulation_version:
                raise ValueError("При decision='relevant' необходимо указать regulation_version.")
        return self

    def to_card_dict(self) -> dict[str, Any]:
        """Сформировать словарь в формате карточки API (`GET /publications/{id}`)."""
        return {
            "id": self.publication_id,
            "revision": self.revision,
            "title": self.title,
            "source": self.source,
            "source_url": self.source_url,
            "published_on": self.published_on.isoformat() if self.published_on else None,
            "processing_status": self.processing_status,
            "decision": self.decision,
            "topic": self.topic,
            "summary": self.summary,
            "reason": self.reason,
            "regulation_version": self.regulation_version,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "error_message": self.error_message,
            "matches": [match.model_dump(mode="json") for match in self.matches],
        }
