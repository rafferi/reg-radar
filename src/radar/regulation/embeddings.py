"""Адаптеры генерации векторных представлений (эмбеддингов) для RAG (Issue #2).

В проекте есть три взаимозаменяемые реализации общего контракта `TextEmbedder`:
1. `LocalOnnxEmbedder` — бесплатная локальная нейросеть для русского языка
   (`Xenova/multilingual-e5-small`, квантованный ONNX ~113 МБ, без PyTorch).
   Работает прямо поверх `onnxruntime` и `tokenizers`, кэшируется в `data/local/models`.
2. `GigaChatEmbedder` — облачный адаптер через официальный GigaChat API Сбера
   (готов к работе, если на аккаунте активирован пакет токенов `Embeddings`).
3. `LocalHashEmbedder` — мгновенный детерминированный эмбеддер на символьных n-граммах
   для быстрых юнит-тестов (`pytest`) без загрузки весов и без сети.
"""

from __future__ import annotations

from radar.core.config import Settings

from collections.abc import Sequence
import hashlib
import math
import os
from pathlib import Path
import re
from typing import Any, Protocol

from gigachat import GigaChat
import numpy as np

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)
_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE)

DEFAULT_ONNX_REPO_ID = "Xenova/multilingual-e5-small"
DEFAULT_ONNX_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
DEFAULT_ONNX_MODEL_FILE = "onnx/model_quantized.onnx"
DEFAULT_ONNX_TOKENIZER_FILE = "tokenizer.json"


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


class LocalOnnxEmbedder:
    """Локальный нейросетевой эмбеддер на ONNX Runtime (по умолчанию `multilingual-e5-small`).

    Почему именно этот вариант:
    - не требует установки тяжёлого PyTorch (использует `onnxruntime` + `tokenizers`,
      которые уже установлены вместе с `chromadb`);
    - отлично понимает смысл и синонимы русского текста;
    - для семейства моделей E5 автоматически добавляет асимметричные префиксы
      `passage: ` при индексации пунктов и `query: ` при поиске;
    - делает mean pooling с учётом `attention_mask` и L2-нормализацию под косинусную метрику;
    - после первого скачивания в `data/local/models` работает полностью офлайн.
    """

    def __init__(
        self,
        *,
        repo_id: str | None = None,
        revision: str | None = None,
        model_filename: str = DEFAULT_ONNX_MODEL_FILE,
        tokenizer_filename: str = DEFAULT_ONNX_TOKENIZER_FILE,
        cache_dir: str | Path | None = None,
        max_length: int = 512,
        batch_size: int = 16,
        use_e5_prefixes: bool | None = None,
        local_files_only: bool = False,
        model_name: str | None = None,
        session: Any | None = None,
        tokenizer: Any | None = None,
    ) -> None:
        if max_length <= 0:
            raise ValueError("max_length должен быть положительным целым числом.")
        if batch_size <= 0:
            raise ValueError("batch_size должен быть положительным целым числом.")

        settings = Settings()
        self._repo_id = (repo_id or settings.radar_onnx_model or DEFAULT_ONNX_REPO_ID).strip()
        env_revision = (settings.radar_onnx_revision or "").strip() or None
        if revision is not None:
            raw_revision = revision.strip()
        elif env_revision is not None:
            raw_revision = env_revision
        elif self._repo_id == DEFAULT_ONNX_REPO_ID:
            raw_revision = DEFAULT_ONNX_REVISION
        else:
            raise ValueError(
                f"Для альтернативной ONNX-модели '{self._repo_id}' обязательно укажите "
                "фиксированный 40-символьный commit SHA в параметре revision (или RADAR_ONNX_REVISION)."
            )

        if not _COMMIT_SHA_RE.match(raw_revision):
            raise ValueError(
                f"Ревизия '{raw_revision}' для модели '{self._repo_id}' должна быть фиксированным "
                "40-символьным commit SHA (а не изменяемой веткой вроде 'main')."
            )
        self._revision = raw_revision.lower()

        self._model_filename = model_filename
        self._tokenizer_filename = tokenizer_filename
        self._max_length = max_length
        self._batch_size = batch_size
        self._local_files_only = local_files_only

        if use_e5_prefixes is None:
            self._use_e5_prefixes = "e5" in self._repo_id.lower()
        else:
            self._use_e5_prefixes = use_e5_prefixes

        # Всегда включаем в ключ совместимости точную ревизию (SHA) и все параметры векторизации,
        # даже если задано пользовательское model_name — иначе разные веса под одним именем
        # прошли бы проверку совместимости со старым индексом.
        base_name = (model_name or self._repo_id).strip()
        if not base_name:
            raise ValueError("model_name не должен быть пустым.")
        self._model_name = (
            f"{base_name}@{self._revision}"
            f"|file={self._model_filename}"
            f"|tok={self._tokenizer_filename}"
            f"|max_len={self._max_length}"
            f"|e5={int(self._use_e5_prefixes)}"
            f"|pool=mean|norm=l2"
        )

        if cache_dir is not None:
            self._cache_dir = Path(cache_dir)
        else:
            env_models_dir = settings.radar_models_dir
            if env_models_dir:
                self._cache_dir = Path(env_models_dir)
            else:
                data_dir = settings.radar_data_dir
                self._cache_dir = data_dir / "models"

        # Ленивая загрузка: модель и токенизатор загружаются при первом реальном вызове,
        # либо подставляются готовыми объектами в юнит-тестах.
        self._session = session
        self._tokenizer = tokenizer
        self._input_names: set[str] | None = None

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def revision(self) -> str:
        return self._revision

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Закодировать пункты регламента (с префиксом `passage: ` для E5)."""
        prepared = [self._apply_prefix(str(text), prefix="passage: ") for text in texts]
        return self._encode_prepared(prepared)

    def embed_query(self, query: str) -> list[float]:
        """Закодировать поисковый запрос публикации (с префиксом `query: ` для E5)."""
        prepared = self._apply_prefix(str(query), prefix="query: ")
        return self._encode_prepared([prepared])[0]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Универсальный метод контракта `TextEmbedder` (по умолчанию как документы)."""
        return self.embed_documents(texts)

    def _apply_prefix(self, text: str, *, prefix: str) -> str:
        if not self._use_e5_prefixes:
            return text
        lowered = text.lstrip().lower()
        if lowered.startswith(("passage:", "query:")):
            return text
        return f"{prefix}{text}"

    def _ensure_loaded(self) -> None:
        if self._session is not None and self._tokenizer is not None:
            if self._input_names is None:
                self._input_names = {inp.name for inp in self._session.get_inputs()}
            return

        try:
            # Отключаем шумное предупреждение о симлинках в Windows при кэшировании HF Hub.
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            import onnxruntime as ort
            from huggingface_hub import hf_hub_download
            from tokenizers import Tokenizer

            self._cache_dir.mkdir(parents=True, exist_ok=True)
            model_path = hf_hub_download(
                repo_id=self._repo_id,
                revision=self._revision,
                filename=self._model_filename,
                cache_dir=str(self._cache_dir),
                local_files_only=self._local_files_only,
            )
            tokenizer_path = hf_hub_download(
                repo_id=self._repo_id,
                revision=self._revision,
                filename=self._tokenizer_filename,
                cache_dir=str(self._cache_dir),
                local_files_only=self._local_files_only,
            )

            tokenizer = Tokenizer.from_file(tokenizer_path)
            tokenizer.enable_truncation(max_length=self._max_length)
            pad_token, pad_id = _resolve_pad_token(tokenizer)
            tokenizer.enable_padding(pad_id=pad_id, pad_token=pad_token)

            session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
            self._tokenizer = tokenizer
            self._session = session
            self._input_names = {inp.name for inp in session.get_inputs()}
        except Exception as exc:  # noqa: BLE001 — оборачиваем сбои загрузки весов/ONNX
            raise EmbeddingError(
                f"Не удалось загрузить локальную ONNX-модель '{self._repo_id}': {exc}"
            ) from exc

    def _encode_prepared(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        self._ensure_loaded()
        assert self._session is not None
        assert self._tokenizer is not None
        assert self._input_names is not None

        all_vectors: list[list[float]] = []
        try:
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                encodings = self._tokenizer.encode_batch(batch)

                input_ids = np.asarray([enc.ids for enc in encodings], dtype=np.int64)
                attention_mask = np.asarray(
                    [enc.attention_mask for enc in encodings], dtype=np.int64
                )

                feed: dict[str, np.ndarray] = {
                    "input_ids": input_ids,
                    "attention_mask": attention_mask,
                }
                if "token_type_ids" in self._input_names:
                    feed["token_type_ids"] = np.asarray(
                        [enc.type_ids for enc in encodings], dtype=np.int64
                    )

                outputs = self._session.run(None, feed)
                token_embeddings = np.asarray(outputs[0], dtype=np.float32)

                # Mean pooling по реальным токенам (игнорируем padding через attention_mask).
                mask_expanded = attention_mask[:, :, np.newaxis].astype(np.float32)
                summed = np.sum(token_embeddings * mask_expanded, axis=1)
                counts = np.clip(np.sum(mask_expanded, axis=1), a_min=1e-9, a_max=None)
                pooled = summed / counts

                # L2-нормализация, чтобы косинусное расстояние в Chroma работало точно.
                norms = np.linalg.norm(pooled, axis=1, keepdims=True)
                normalized = pooled / np.clip(norms, a_min=1e-12, a_max=None)
                all_vectors.extend(normalized.tolist())
        except EmbeddingError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingError(
                f"Ошибка вычисления эмбеддингов локальной ONNX-моделью '{self._model_name}': {exc}"
            ) from exc

        return all_vectors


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
        verify_ssl_certs: bool = False,
        timeout: float = 30.0,
        batch_size: int = 32,
        client: Any | None = None,
    ) -> None:
        settings = Settings()
        self._credentials = credentials if credentials is not None else settings.credentials
        self._scope = scope or settings.gigachat_scope
        self._model = model or settings.gigachat_embedding_model
        env_ca = settings.gigachat_ca_bundle_file or None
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

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self.embed_texts(texts)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]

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

    Нужен для мгновенных автотестов (`pytest`) без загрузки нейросети и без сети:
    - работает за миллисекунды;
    - благодаря 4-граммам и замене `ё` -> `е` хорошо ловит похожие русские слова
      в разных падежах (например, «отчёт» / «отчёта» / «отчётности»);
    - возвращает L2-нормированные векторы для косинусного расстояния в Chroma.
    """

    def __init__(self, *, dimensions: int = 256, model_name: str | None = None) -> None:
        if dimensions <= 0:
            raise ValueError("dimensions должен быть положительным целым числом.")
        self._dimensions = dimensions
        base_name = (model_name or "local-hash-v1").strip()
        if not base_name:
            raise ValueError("model_name не должен быть пустым.")
        self._model_name = f"{base_name}|dim={dimensions}"

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self.embed_texts(texts)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]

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


def _resolve_pad_token(tokenizer: Any) -> tuple[str, int]:
    """Определить токен выравнивания (padding) из словаря токенизатора."""
    for candidate in ("<pad>", "[PAD]", "<|pad|>"):
        token_id = tokenizer.token_to_id(candidate)
        if token_id is not None:
            return candidate, int(token_id)
    return "[PAD]", 0
