"""Версионированное хранилище регламентов и семантический поиск в Chroma (Issue #2).

Ключевые гарантии из `architecture.md` и `specs/02-regulation.md`:
1. Каждая загруженная редакция регламента индексируется в **свою отдельную коллекцию** Chroma.
2. Новая версия становится `active` только после полной и успешной постройки индекса.
   Если при индексации случился сбой, прежняя активная версия не ломается.
3. Поиск всегда использует ту же модель эмбеддингов, которой была проиндексирована версия.
4. Старые версии остаются доступными по `version`, чтобы прошлые карточки анализа
   продолжали ссылаться на точную редакцию и точный текст пункта.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

import chromadb

from radar.regulation.embeddings import TextEmbedder
from radar.regulation.parser import (
    compute_content_hash,
    extract_regulation_title,
    parse_regulation_markdown,
)
from radar.regulation.schemas import Clause, ClauseSearchHit, RegulationVersion


class RegulationStoreError(RuntimeError):
    """Базовая ошибка хранилища версий регламента."""


class RegulationIndexingError(RegulationStoreError):
    """Ошибка построения векторного индекса версии регламента в Chroma."""


class RegulationStore:
    """Сервис загрузки, версионирования и поиска по внутренним регламентам."""

    def __init__(
        self,
        *,
        embedder: TextEmbedder,
        persist_dir: str | Path | None = None,
        chroma_client: Any | None = None,
        collection_prefix: str = "reg",
    ) -> None:
        """Создать хранилище регламентов.

        Args:
            embedder: адаптер эмбеддингов (`GigaChatEmbedder` или `LocalHashEmbedder`).
            persist_dir: локальная папка для сохранения Chroma и реестра версий (`versions.json`).
                Если `None` (и не передан `chroma_client`), данные живут только в памяти.
            chroma_client: готовый клиент Chroma (можно передать вручную для тестов/HTTP-сервера).
            collection_prefix: префикс имён коллекций в Chroma (для изоляции тестовых экземпляров).
        """
        self._embedder = embedder
        self._persist_dir = Path(persist_dir) if persist_dir is not None else None
        self._collection_prefix = collection_prefix
        self._registry_path = (
            self._persist_dir / "versions.json" if self._persist_dir is not None else None
        )

        if chroma_client is not None:
            self._client = chroma_client
        elif self._persist_dir is not None:
            chroma_dir = self._persist_dir / "chroma"
            chroma_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(chroma_dir))
        else:
            self._client = chromadb.EphemeralClient()

        self._versions: dict[str, RegulationVersion] = {}
        self._load_registry()

    @classmethod
    def in_memory(cls, *, embedder: TextEmbedder) -> RegulationStore:
        """Удобный конструктор для тестов: изолированное хранилище в памяти без записи на диск."""
        return cls(
            embedder=embedder,
            persist_dir=None,
            chroma_client=chromadb.EphemeralClient(),
            collection_prefix=f"mem_{uuid4().hex[:8]}",
        )

    def upload_markdown(
        self,
        markdown_text: str,
        *,
        version: str,
        name: str | None = None,
        source_filename: str | None = None,
    ) -> RegulationVersion:
        """Распарсить Markdown, проиндексировать новую версию в Chroma и сделать её активной.

        При ошибке парсинга сразу бросает `RegulationParseError` (реестр не меняется).
        При ошибке эмбеддингов или Chroma:
        - удаляет недостроенную коллекцию;
        - сохраняет запись со статусом `failed` и текстом ошибки;
        - оставляет предыдущую активную версию без изменений;
        - бросает `RegulationIndexingError`.
        """
        clean_version = version.strip()
        if not clean_version:
            raise ValueError("Идентификатор версии регламента не должен быть пустым.")

        existing = self._versions.get(clean_version)
        if existing is not None and existing.status != "failed":
            raise RegulationStoreError(
                f"Версия регламента '{clean_version}' уже существует (статус: {existing.status}). "
                "Задайте новый идентификатор версии."
            )

        clauses = parse_regulation_markdown(markdown_text)
        regulation_name = (
            (name or "").strip()
            or extract_regulation_title(markdown_text)
            or "Внутренний регламент"
        )
        content_hash = compute_content_hash(markdown_text)
        collection_name = _make_collection_name(
            clean_version,
            content_hash,
            prefix=self._collection_prefix,
        )

        # Создаём запись в статусе "indexing" (неактивна), пока индекс в Chroma не готов.
        record = RegulationVersion(
            name=regulation_name,
            version=clean_version,
            source_filename=source_filename,
            content_hash=content_hash,
            embedding_model=self._embedder.model_name,
            collection_name=collection_name,
            status="indexing",
            is_active=False,
            clauses=clauses,
        )
        self._versions[clean_version] = record
        self._save_registry()

        try:
            # Если на диске осталась старая коллекция с таким же именем после прежнего сбоя — очищаем.
            self._delete_collection_if_exists(collection_name)

            # Для лучшего качества поиска кодируем номер + название процесса + текст пункта,
            # а в поле `documents` сохраняем строго исходный текст пункта для проверки цитат.
            texts_to_embed = [
                f"Пункт {clause.clause_id}. {clause.process}\n{clause.text}"
                for clause in clauses
            ]
            vectors = self._embed_documents(texts_to_embed)
            if len(vectors) != len(clauses):
                raise RegulationIndexingError(
                    f"Ожидалось {len(clauses)} векторов, получено {len(vectors)}."
                )

            collection = self._client.create_collection(
                name=collection_name,
                metadata={
                    "hnsw:space": "cosine",
                    "regulation_name": regulation_name,
                    "regulation_version": clean_version,
                    "embedding_model": self._embedder.model_name,
                },
            )
            collection.add(
                ids=[clause.clause_id for clause in clauses],
                embeddings=vectors,
                documents=[clause.text for clause in clauses],
                metadatas=[
                    {
                        "clause_id": clause.clause_id,
                        "process": clause.process,
                        "regulation_name": regulation_name,
                        "regulation_version": clean_version,
                    }
                    for clause in clauses
                ],
            )
        except Exception as exc:  # noqa: BLE001 — гарантируем откат при любом сбое индексации
            self._delete_collection_if_exists(collection_name)
            failed_record = record.model_copy(
                update={
                    "status": "failed",
                    "is_active": False,
                    "error_message": str(exc),
                }
            )
            self._versions[clean_version] = failed_record
            self._save_registry()
            raise RegulationIndexingError(
                f"Не удалось проиндексировать версию регламента '{clean_version}': {exc}"
            ) from exc

        # Индекс успешно построен: переводим прошлую активную версию в inactive, новую — в active.
        for ver_key, ver_obj in list(self._versions.items()):
            if ver_key != clean_version and ver_obj.is_active:
                self._versions[ver_key] = ver_obj.model_copy(
                    update={"status": "inactive", "is_active": False}
                )

        active_record = record.model_copy(
            update={"status": "active", "is_active": True, "error_message": None}
        )
        self._versions[clean_version] = active_record
        self._save_registry()
        return active_record

    def get_active_version(self) -> RegulationVersion | None:
        """Вернуть текущую активную версию регламента или `None`, если её ещё нет."""
        for record in self._versions.values():
            if record.is_active and record.status == "active":
                return record
        return None

    def get_version(self, version: str) -> RegulationVersion | None:
        """Вернуть конкретную версию регламента по её идентификатору (активную, старую или failed)."""
        return self._versions.get(version)

    def list_versions(self) -> list[RegulationVersion]:
        """Вернуть все зарегистрированные версии регламента в порядке добавления."""
        return list(self._versions.values())

    def get_clause(self, version: str, clause_id: str) -> Clause | None:
        """Получить точный пункт по номеру из указанной версии регламента.

        Используется для:
        - отображения старых карточек анализа по их исходной версии регламента;
        - детерминированной проверки `clause_id` и цитат в Issue #5.
        """
        record = self.get_version(version)
        if record is None:
            return None
        return record.get_clause(clause_id)

    def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        version: str | None = None,
    ) -> list[ClauseSearchHit]:
        """Семантический поиск пунктов регламента в Chroma.

        По умолчанию ищет в текущей активной версии; можно явно указать `version`,
        чтобы выполнить поиск по конкретной исторической редакции.
        """
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("Поисковый запрос не должен быть пустым.")
        if top_k <= 0:
            raise ValueError("top_k должен быть положительным целым числом.")

        if version is None:
            target = self.get_active_version()
            if target is None:
                raise RegulationStoreError(
                    "Нет активной версии регламента. Сначала загрузите регламент через upload_markdown()."
                )
        else:
            target = self.get_version(version)
            if target is None:
                raise RegulationStoreError(f"Версия регламента '{version}' не найдена.")
            if target.status not in ("active", "inactive"):
                raise RegulationStoreError(
                    f"Версия регламента '{version}' недоступна для поиска (статус: {target.status})."
                )

        if target.embedding_model != self._embedder.model_name:
            raise RegulationStoreError(
                f"Несовпадение модели эмбеддингов: версия '{target.version}' проиндексирована "
                f"моделью '{target.embedding_model}', а поиск запущен с '{self._embedder.model_name}'."
            )

        query_vector = self._embed_query(cleaned_query)
        collection = self._client.get_collection(name=target.collection_name)
        available = collection.count()
        if available == 0:
            return []

        raw = collection.query(
            query_embeddings=[query_vector],
            n_results=min(top_k, available),
            include=["documents", "metadatas", "distances"],
        )

        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]

        hits: list[ClauseSearchHit] = []
        for doc_text, meta, raw_distance in zip(documents, metadatas, distances, strict=True):
            distance = float(raw_distance)
            hits.append(
                ClauseSearchHit(
                    clause_id=str(meta["clause_id"]),
                    process=str(meta["process"]),
                    text=str(doc_text),
                    regulation_name=str(meta["regulation_name"]),
                    regulation_version=str(meta["regulation_version"]),
                    distance=distance,
                    score=1.0 - distance,
                )
            )
        return hits

    def _embed_documents(self, texts: list[str]) -> list[list[float]]:
        embed_docs = getattr(self._embedder, "embed_documents", None)
        if callable(embed_docs):
            return embed_docs(texts)
        return self._embedder.embed_texts(texts)

    def _embed_query(self, query: str) -> list[float]:
        embed_q = getattr(self._embedder, "embed_query", None)
        if callable(embed_q):
            return embed_q(query)
        return self._embedder.embed_texts([query])[0]

    def _delete_collection_if_exists(self, collection_name: str) -> None:
        try:
            self._client.delete_collection(name=collection_name)
        except Exception:  # noqa: BLE001 — коллекции могло ещё не существовать
            pass

    def _load_registry(self) -> None:
        if self._registry_path is None or not self._registry_path.exists():
            return
        raw_data = json.loads(self._registry_path.read_text(encoding="utf-8"))
        self._versions = {
            item["version"]: RegulationVersion.model_validate(item)
            for item in raw_data
        }

    def _save_registry(self) -> None:
        if self._registry_path is None:
            return
        self._registry_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [record.model_dump(mode="json") for record in self._versions.values()]
        tmp_path = self._registry_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(self._registry_path)


def _make_collection_name(version: str, content_hash: str, *, prefix: str = "reg") -> str:
    """Сформировать безопасное ASCII-имя коллекции для Chroma (3..63 символа)."""
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "", prefix).lower() or "reg"
    clean_prefix = clean_prefix[:14]
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", version).strip("-_").lower()
    if not slug:
        slug = "v"
    max_slug_len = max(1, 63 - len(clean_prefix) - 1 - 1 - 12)
    slug = slug[:max_slug_len].strip("-_") or "v"
    suffix = hashlib.sha256(f"{version}:{content_hash}".encode("utf-8")).hexdigest()[:12]
    return f"{clean_prefix}_{slug}_{suffix}"
