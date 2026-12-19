"""Соединение с GigaChat на время работы API или одного запуска сбора."""

import math
from contextlib import ExitStack
from email.utils import parsedate_to_datetime
from time import monotonic, time

from gigachat import GigaChat
from gigachat.exceptions import ResponseError
from gigachat.models import Chat, ChatCompletion

from radar.analysis.llm import GigaChatLLM, LLMError, LLMRateLimitError
from radar.core.config import Settings


def _retry_delay(error: ResponseError) -> float:
    """Учитывать обе формы Retry-After. Без указания сервера выдержать минуту."""
    headers = error.headers or {}
    value = headers.get("retry-after") or headers.get("Retry-After") or ""
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        try:
            seconds = parsedate_to_datetime(value).timestamp() - time()
        except (ValueError, TypeError, OverflowError, OSError):
            return 60.0
    return seconds if math.isfinite(seconds) and seconds > 0 else 60.0


class _ChatSession:
    """GigaChatLLM уже сериализует chat() для классификации и сопоставления."""

    def __init__(self, sdk: GigaChat) -> None:
        self._sdk = sdk
        self._resume_at = 0.0

    @property
    def retry_after(self) -> int:
        return max(0, math.ceil(self._resume_at - monotonic()))

    def chat(self, payload: Chat) -> ChatCompletion:
        if self.retry_after:
            raise LLMRateLimitError("GigaChat HTTP 429")
        try:
            return self._sdk.chat(payload)
        except ResponseError as exc:
            if exc.status_code == 429:
                self._resume_at = monotonic() + _retry_delay(exc)
            raise


def create_llm(resources: ExitStack, settings: Settings) -> GigaChatLLM:
    credentials = settings.credentials
    if not credentials:
        raise LLMError("Не задан ключ GIGACHAT_CREDENTIALS.")
    # Один экземпляр SDK повторно использует токен и сам обновляет его по сроку.
    sdk = resources.enter_context(
        GigaChat(
            credentials=credentials,
            scope=settings.gigachat_scope,
            ca_bundle_file=settings.gigachat_ca_bundle_file or None,
            verify_ssl_certs=True,
            max_connections=1,
            max_retries=0,
            timeout=60,
        )
    )
    return GigaChatLLM(client=_ChatSession(sdk), model=settings.gigachat_model)
