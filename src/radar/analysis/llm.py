"""Единый адаптер LLM для классификации и RAG-сопоставления на GigaChat (Issue #5).

Зачем держать GigaChat за одним классом `GigaChatLLM` и интерфейсом `AnalysisLLM`:
1. В юнит-тестах (`pytest`) подставляется лёгкий мок — тесты быстрые и не тратят квоту API.
2. Все технические детали (сериализация в 1 поток для Freemium, SSL-сертификат Минцифры,
   низкая температура, парсинг JSON и перевод сбоев в `LLMError`) сосредоточены в одном месте.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Protocol, TypeVar

from gigachat import GigaChat
from gigachat.exceptions import ResponseError
from gigachat.models import Chat, Messages, MessagesRole
from pydantic import BaseModel, ValidationError

from radar.analysis.schemas import ClassificationDraft, MappingDraft
from radar.core.config import Settings

DEFAULT_GIGACHAT_MODEL = "GigaChat-3-Ultra"

_TModel = TypeVar("_TModel", bound=BaseModel)


class LLMError(RuntimeError):
    """Ошибка вызова внешней языковой модели (сеть, тайм-аут, авторизация, сбой SDK)."""


class LLMRateLimitError(LLMError):
    """Сервис ограничил запросы (HTTP 429)."""


class LLMFilteredError(LLMError):
    """Провайдер не выдал ответ из-за фильтра содержимого."""


class LLMTruncatedError(LLMError):
    """Провайдер остановился на лимите длины ответа."""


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
        settings = Settings()
        self._credentials = credentials if credentials is not None else settings.credentials
        self._scope = scope or settings.gigachat_scope
        self._model = (model or settings.gigachat_model or DEFAULT_GIGACHAT_MODEL).strip()
        if not self._model:
            raise ValueError("Название модели GigaChat не должно быть пустым.")
        env_ca = settings.gigachat_ca_bundle_file or None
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

    @property
    def retry_after(self) -> int:
        remaining = getattr(self._injected_client, "retry_after", 0)
        return remaining if isinstance(remaining, int) and remaining > 0 else 0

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
                f"Ответ модели '{self._model}' не соответствует схеме {schema.__name__}."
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
            except ResponseError as exc:
                # В строковое представление SDK входят тело ответа и заголовки,
                # в том числе keep-alive с параметром timeout.
                if exc.status_code == 429:
                    raise LLMRateLimitError("GigaChat HTTP 429") from exc
                raise LLMError(f"GigaChat HTTP {exc.status_code}") from exc
            except Exception as exc:
                raise LLMError(f"Ошибка вызова GigaChat ({self._model}): {exc}") from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMResponseFormatError(f"Модель '{self._model}' вернула пустой список choices.")
        finish = getattr(choices[0], "finish_reason", None)
        finish = getattr(finish, "value", finish)
        if finish in ("blacklist", "content_filter"):
            raise LLMFilteredError("Сработал фильтр содержимого GigaChat.")
        if finish == "length":
            raise LLMTruncatedError("GigaChat остановил генерацию на лимите длины.")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise LLMResponseFormatError(f"Модель '{self._model}' вернула пустой текст ответа.")
        return content


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise LLMResponseFormatError("В ответе модели повторяются ключи JSON.")
    return result


def _invalid_constant(value: str) -> None:
    raise LLMResponseFormatError("В ответе модели недопустимое числовое значение.")


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Безопасно извлечь один JSON-объект (`dict`) из сырого текстового ответа LLM.

    Поддерживает чистый JSON, блок ```json ... ``` и JSON с кратким текстовым обрамлением.
    Если валидного JSON-объекта нет или найдено несколько конфликтующих объектов —
    выбрасывает `LLMResponseFormatError`.
    """
    cleaned = raw_text.strip()
    if not cleaned:
        raise LLMResponseFormatError("Ответ модели пуст — ожидался JSON-объект.")

    # Допускаем текстовое обрамление, но не извлекаем элемент из массива.
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    first_brace = cleaned.find("{")
    if first_brace == -1 or "[" in cleaned[:first_brace]:
        raise LLMResponseFormatError("В ответе модели не найден JSON-объект.")

    try:
        decoded, end_pos = decoder.raw_decode(cleaned, first_brace)
    except (ValueError, RecursionError) as exc:
        raise LLMResponseFormatError("Не удалось разобрать JSON из ответа модели.") from exc

    if not isinstance(decoded, dict):
        raise LLMResponseFormatError("Ожидался JSON-объект (dict).")

    # Проверяем, что после объекта нет второго JSON-объекта (признак неоднозначного ответа).
    trailing = cleaned[end_pos:].strip()
    if any(char in trailing for char in "{}[]"):
        raise LLMResponseFormatError("В ответе модели найдено несколько JSON-объектов.")

    return decoded
