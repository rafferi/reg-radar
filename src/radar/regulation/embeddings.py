"""Адаптер генерации векторных представлений (эмбеддингов) для RAG (Issue #2).

Зачем выносить эмбеддинги в отдельный файл:
1. В бою используется `GigaChatEmbedder` (через официальный SDK Сбера).
2. В локальных тестах (`pytest`) и при разработке без ключа используется
   `LocalHashEmbedder` — быстрый, детерминированный и без запросов в сеть.
3. Оба класса подчиняются общему интерфейсу `TextEmbedder`, поэтому хранилище
   `RegulationStore` не зависит от конкретной реализации.
"""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import math
import os
import re
from typing import Any, Protocol

from gigachat import GigaChat

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


class EmbeddingError(RuntimeError):
    """Ошибка получения эмбеддингов от модели или внешнего API."""


class TextEmbedder(Protocol):
    """Общий контракт любого генератора эмбеддингов в проекте."""

    @property
    def model_name(self) -> str:
        """Уникальное имя модели эмбеддингов (сохраняется в `RegulationVersion`)."""
        ...

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Преобразовать список строк в список числовых векторов одинаковой размерности."""
        ...


class GigaChatEmbedder:
    """Адаптер эмбеддингов через официальный GigaChat API.

    Держит всю работу с `GigaChat` в одном месте: батчинг, сортировка по `index`,
    проверка длины ответа и перевод сетевых сбоев в понятный `EmbeddingError`.
    """

    def __init__(
        self,
        *,
        credentials: str | None = None,
        scope: str | None = None,
        model: str | None = None,
        ca_bundle_file: str | None = None,
        verify_ssl_certs: bool = True,
        timeout: float = 30.0,
        batch_size: int = 32,
        client: Any | None = None,
    ) -> None:
        self._credentials = credentials if credentials is not None else os.getenv("GIGACHAT_CREDENTIALS")
        self._scope = scope or os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
        self._model = model or os.getenv("GIGACHAT_EMBEDDING_MODEL", "Embeddings")
        env_ca = os.getenv("GIGACHAT_CA_BUNDLE_FILE") or None
        self._ca_bundle_file = ca_bundle_file if ca_bundle_file is not None else env_ca
        self._verify_ssl_certs = verify_ssl_certs
        self._timeout = timeout
        if batch_size <= 0:
            raise ValueError("batch_size должен быть положительным целым числом.")
        self._batch_size = batch_size
        self._injected_client = client

        if self._injected_client is None and not (self._credentials and self._credentials.strip()):
            raise EmbeddingError(
                "Не задан ключ GIGACHAT_CREDENTIALS. Передайте его в конструктор "
                "или добавьте в файл .env (см. .env.example)."
            )

    @property
    def model_name(self) -> str:
        return self._model

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []

        text_list = [str(item) for item in texts]
        vectors: list[list[float]] = []

        try:
            if self._injected_client is not None:
                for start in range(0, len(text_list), self._batch_size):
                    batch = text_list[start : start + self._batch_size]
                    vectors.extend(self._embed_batch(self._injected_client, batch))
            else:
                with GigaChat(
                    credentials=self._credentials,
                    scope=self._scope,
                    ca_bundle_file=self._ca_bundle_file,
                    verify_ssl_certs=self._verify_ssl_certs,
                    timeout=self._timeout,
                ) as client:
                    for start in range(0, len(text_list), self._batch_size):
                        batch = text_list[start : start + self._batch_size]
                        vectors.extend(self._embed_batch(client, batch))
        except EmbeddingError:
            raise
        except Exception as exc:  # noqa: BLE001 — оборачиваем любые сбои сети/SDK
            raise EmbeddingError(f"Ошибка получения эмбеддингов GigaChat: {exc}") from exc

        return vectors

    def _embed_batch(self, client: Any, batch: list[str]) -> list[list[float]]:
        response = client.embeddings(texts=batch, model=self._model)
        items = sorted(response.data, key=lambda item: item.index)
        if len(items) != len(batch):
            raise EmbeddingError(
                f"GigaChat вернул {len(items)} векторов вместо ожидаемых {len(batch)}."
            )
        return [[float(value) for value in item.embedding] for item in items]


class LocalHashEmbedder:
    """Локальный детерминированный эмбеддер на символьных n-граммах и словах.

    Нужен для автотестов (`pytest`) и офлайн-разработки без траты квоты GigaChat:
    - не скачивает веса из интернета и работает за миллисекунды;
    - благодаря 4-граммам и замене `ё` -> `е` хорошо ловит похожие русские слова
      в разных падежах (например, «отчёт» / «отчёта» / «отчётности»);
    - возвращает L2-нормированные векторы для косинусного расстояния в Chroma.
    """

    def __init__(self, *, dimensions: int = 256, model_name: str = "local-hash-v1") -> None:
        if dimensions <= 0:
            raise ValueError("dimensions должен быть положительным целым числом.")
        self._dimensions = dimensions
        self._model_name = model_name

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        features = self._extract_features(text)

        for feature, weight in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            raw = int.from_bytes(digest, "little")
            bucket = raw % self._dimensions
            sign = 1.0 if ((raw >> 63) & 1) == 0 else -1.0
            vector[bucket] += sign * weight

        norm = math.sqrt(sum(val * val for val in vector))
        if norm == 0.0:
            # Резервный единичный вектор на случай текста без букв и цифр,
            # чтобы косинусное расстояние в Chroma не делило на ноль.
            vector[0] = 1.0
            return vector

        return [val / norm for val in vector]

    @staticmethod
    def _extract_features(text: str) -> list[tuple[str, float]]:
        normalized = text.lower().replace("ё", "е")
        words = _TOKEN_RE.findall(normalized)
        features: list[tuple[str, float]] = []

        for word in words:
            features.append((f"w:{word}", 2.0))
            if len(word) >= 4:
                for idx in range(len(word) - 3):
                    features.append((f"g4:{word[idx : idx + 4]}", 1.0))
            elif len(word) == 3:
                features.append((f"g3:{word}", 1.0))

        return features
