"""Единый адаптер LLM для классификации и RAG-сопоставления на GigaChat (Issue #5).

Зачем держать GigaChat за одним классом `GigaChatLLM` и интерфейсом `AnalysisLLM`:
1. В юнит-тестах (`pytest`) подставляется лёгкий мок — тесты быстрые и не тратят квоту API.
2. Все технические детали (сериализация в 1 поток для Freemium, SSL-сертификат Минцифры,
   низкая температура, парсинг JSON и перевод сбоев в `LLMError`) сосредоточены в одном месте.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Protocol, TypeVar

from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole
from pydantic import BaseModel, ValidationError

from radar.analysis.schemas import ClassificationDraft, MappingDraft

DEFAULT_GIGACHAT_MODEL = "GigaChat-2"

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_TModel = TypeVar("_TModel", bound=BaseModel)


class LLMError(RuntimeError):
    """Ошибка вызова внешней языковой модели (сеть, тайм-аут, авторизация, сбой SDK)."""


class LLMResponseFormatError(LLMError):
    """Модель вернула невалидный JSON или структуру, не соответствующую Pydantic-схеме."""


class AnalysisLLM(Protocol):
    """Контракт LLM-адаптера для графа анализа (Issue #5)."""

    @property
    def model_name(self) -> str:
        """Имя модели (фиксируется в `AnalysisResult.model`)."""
        ...

    def classify(self, *, system_prompt: str, user_prompt: str) -> ClassificationDraft:
        """Выполнить шаг классификации публикации и вернуть валидный `ClassificationDraft`."""
        ...

    def map_clauses(self, *, system_prompt: str, user_prompt: str) -> MappingDraft:
        """Выполнить шаг RAG-сопоставления и вернуть валидный `MappingDraft`."""
        ...


class GigaChatLLM:
    """Адаптер генерации GigaChat API с защитой 1-поточного лимита и строгим JSON-разбором."""

    def __init__(
        self,
        *,
        credentials: str | None = None,
        scope: str | None = None,
        model: str | None = None,
        ca_bundle_file: str | None = None,
        verify_ssl_certs: bool = True,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        timeout: float = 60.0,
        client: Any | None = None,
    ) -> None:
        self._credentials = credentials if credentials is not None else os.getenv("GIGACHAT_CREDENTIALS")
        self._scope = scope or os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
        self._model = (model or os.getenv("GIGACHAT_MODEL") or DEFAULT_GIGACHAT_MODEL).strip()
        if not self._model:
            raise ValueError("Название модели GigaChat не должно быть пустым.")
        env_ca = os.getenv("GIGACHAT_CA_BUNDLE_FILE") or None
        self._ca_bundle_file = ca_bundle_file if ca_bundle_file is not None else env_ca
        self._verify_ssl_certs = verify_ssl_certs
        if not (0.0 <= temperature <= 2.0):
            raise ValueError("temperature должен быть в диапазоне [0.0, 2.0].")
        if max_tokens <= 0:
            raise ValueError("max_tokens должен быть положительным целым числом.")
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._injected_client = client
        # Блокировка соблюдает лимит «1 поток одновременных запросов» на тарифе GigaChat Freemium.
        self._call_lock = threading.Lock()

        if self._injected_client is None and not (self._credentials and self._credentials.strip()):
            raise LLMError(
                "Не задан ключ GIGACHAT_CREDENTIALS. Передайте его в конструктор "
                "или добавьте в файл .env (см. .env.example)."
            )

    @property
    def model_name(self) -> str:
        return self._model

    def classify(self, *, system_prompt: str, user_prompt: str) -> ClassificationDraft:
        return self._complete_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=ClassificationDraft,
        )

    def map_clauses(self, *, system_prompt: str, user_prompt: str) -> MappingDraft:
        return self._complete_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=MappingDraft,
        )

    def _complete_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[_TModel],
    ) -> _TModel:
        raw_content = self._call_chat(system_prompt=system_prompt, user_prompt=user_prompt)
        data = extract_json_object(raw_content)
        try:
            return schema.model_validate(data)
        except ValidationError as exc:
            raise LLMResponseFormatError(
                f"Ответ модели '{self._model}' не соответствует схеме {schema.__name__}: {exc}"
            ) from exc

    def _call_chat(self, *, system_prompt: str, user_prompt: str) -> str:
        payload = Chat(
            model=self._model,
            temperature=self._temperature,
            max_tokens=self._max_tokens,
            messages=[
                Messages(role=MessagesRole.SYSTEM, content=system_prompt),
                Messages(role=MessagesRole.USER, content=user_prompt),
            ],
        )

        with self._call_lock:
            try:
                if self._injected_client is not None:
                    response = self._injected_client.chat(payload)
                else:
                    with GigaChat(
                        credentials=self._credentials,
                        scope=self._scope,
                        model=self._model,
                        ca_bundle_file=self._ca_bundle_file,
                        verify_ssl_certs=self._verify_ssl_certs,
                        timeout=self._timeout,
                    ) as client:
                        response = client.chat(payload)
            except LLMError:
                raise
            except Exception as exc:  # noqa: BLE001 — оборачиваем сбои сети/тайм-ауты/SDK
                raise LLMError(f"Ошибка вызова GigaChat ({self._model}): {exc}") from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMResponseFormatError(f"Модель '{self._model}' вернула пустой список choices.")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise LLMResponseFormatError(f"Модель '{self._model}' вернула пустой текст ответа.")
        return content


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Безопасно извлечь один JSON-объект (`dict`) из сырого текстового ответа LLM.

    Поддерживает чистый JSON, блок ```json ... ``` и JSON с кратким текстовым обрамлением.
    Если валидного JSON-объекта нет или найдено несколько конфликтующих объектов —
    выбрасывает `LLMResponseFormatError`.
    """
    cleaned = raw_text.strip()
    if not cleaned:
        raise LLMResponseFormatError("Ответ модели пуст — ожидался JSON-объект.")

    # 1. Прямая попытка разобрать весь ответ целиком.
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        parsed = None

    if parsed is not None:
        if isinstance(parsed, dict):
            return parsed
        raise LLMResponseFormatError(
            f"Ожидался JSON-объект (dict), получен тип {type(parsed).__name__}."
        )

    # 2. Пробуем вытащить JSON из Markdown-блока ```json ... ```.
    fenced_matches = _FENCED_JSON_RE.findall(cleaned)
    if len(fenced_matches) > 1:
        raise LLMResponseFormatError("В ответе модели найдено несколько JSON-блоков.")
    if len(fenced_matches) == 1:
        try:
            fenced_parsed = json.loads(fenced_matches[0])
        except json.JSONDecodeError:
            fenced_parsed = None
        if fenced_parsed is not None:
            if isinstance(fenced_parsed, dict):
                return fenced_parsed
            raise LLMResponseFormatError("Внутри блока ```json ожидался JSON-объект (dict).")

    # 3. Резервный разбор первого сбалансированного `{...}` через JSONDecoder.raw_decode.
    decoder = json.JSONDecoder()
    first_brace = cleaned.find("{")
    if first_brace == -1:
        raise LLMResponseFormatError("В ответе модели не найден JSON-объект.")

    try:
        decoded, end_pos = decoder.raw_decode(cleaned, first_brace)
    except json.JSONDecodeError as exc:
        raise LLMResponseFormatError(f"Не удалось разобрать JSON из ответа модели: {exc}") from exc

    if not isinstance(decoded, dict):
        raise LLMResponseFormatError("Ожидался JSON-объект (dict).")

    # Проверяем, что после объекта нет второго JSON-объекта (признак неоднозначного ответа).
    trailing = cleaned[end_pos:].strip()
    if "{" in trailing:
        raise LLMResponseFormatError("В ответе модели найдено несколько JSON-объектов.")

    return decoded
