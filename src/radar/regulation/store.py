"""Версионированное хранилище регламентов и семантический поиск в Chroma (Issue #2).

Ключевые гарантии из `architecture.md` и `specs/02-regulation.md`:
1. Каждая загруженная редакция регламента индексируется в **свою отдельную коллекцию** Chroma.
2. Новая версия становится `active` только после полной постройки индекса и успешной
   атомарной записи реестра. При любом сбое прежняя активная версия остаётся рабочей.
3. Обновления реестра `versions.json` выполняются под межпоточной и межпроцессной
   блокировкой с перечитыванием актуального состояния диска, чтобы два экземпляра
   хранилища не могли затереть историю друг друга.
4. Старые версии остаются доступными по `version`, а возвращаемые снимки неизменяемы,
   чтобы прошлые карточки анализа всегда ссылались на исходный текст пункта.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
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

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.RLock] = {}


class RegulationStoreError(RuntimeError):
    """Базовая ошибка хранилища версий регламента."""


class RegulationIndexingError(RegulationStoreError):
    """Ошибка построения векторного индекса или фиксации версии регламента."""


class RegulationStore:
    """Сервис загрузки, версионирования и поиска по внутренним регламентам."""

    def __init__(
        self,
        *,
        embedder: TextEmbedder,
        persist_dir: str | Path | None = None,
        chroma_client: Any | None = None,
        collection_prefix: str = "reg",
        lock_timeout_seconds: float = 30.0,
    ) -> None:
        """Создать хранилище регламентов.

        Args:
            embedder: адаптер эмбеддингов (`LocalOnnxEmbedder`, `GigaChatEmbedder` или `LocalHashEmbedder`).
            persist_dir: локальная папка для сохранения Chroma и реестра версий (`versions.json`).
                Если `None` (и не передан `chroma_client`), данные живут только в памяти.
            chroma_client: готовый клиент Chroma (можно передать вручную для тестов/HTTP-сервера).
            collection_prefix: префикс имён коллекций в Chroma (для изоляции тестовых экземпляров).
            lock_timeout_seconds: максимальное время ожидания файловой блокировки реестра.
        """
        self._embedder = embedder
        self._persist_dir = Path(persist_dir).resolve() if persist_dir is not None else None
        self._collection_prefix = collection_prefix
        self._lock_timeout_seconds = lock_timeout_seconds
        self._registry_path = (
            self._persist_dir / "versions.json" if self._persist_dir is not None else None
        )
        self._lock_path = (
            self._persist_dir / "versions.lock" if self._persist_dir is not None else None
        )
        self._upload_lock_path = (
            self._persist_dir / "upload.lock" if self._persist_dir is not None else None
        )
        self._memory_lock = threading.RLock()
        self._memory_upload_lock = threading.RLock()

        if chroma_client is not None:
            self._client = chroma_client
        elif self._persist_dir is not None:
            chroma_dir = self._persist_dir / "chroma"
            chroma_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(chroma_dir))
        else:
            self._client = chromadb.EphemeralClient()

        self._versions: dict[str, RegulationVersion] = {}
        with self._registry_lock():
            self._versions = self._read_registry_unlocked()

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
        Если предыдущая попытка с тем же ID завершилась сбоем (`failed`) или была
        аварийно прервана на статусе `indexing`, загрузку можно повторить с тем же ID.
        При ошибке эмбеддингов, Chroma или финальной записи реестра:
        - удаляет недостроенную коллекцию;
        - оставляет прежнюю активную версию без изменений;
        - бросает `RegulationIndexingError`.
        """
        clean_version = version.strip()
        if not clean_version:
            raise ValueError("Идентификатор версии регламента не должен быть пустым.")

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

        # Сериализуем загрузки через upload.lock (чтение при этом не блокируется):
        # если процесс упал на статусе 'indexing', ОС автоматически снимет upload.lock,
        # и повторная загрузка с тем же ID безопасно восстановит версию.
        with self._upload_lock():
            return self._upload_markdown_locked(
                clean_version=clean_version,
                clauses=clauses,
                regulation_name=regulation_name,
                source_filename=source_filename,
                content_hash=content_hash,
                collection_name=collection_name,
            )

    def _upload_markdown_locked(
        self,
        *,
        clean_version: str,
        clauses: list[Clause],
        regulation_name: str,
        source_filename: str | None,
        content_hash: str,
        collection_name: str,
    ) -> RegulationVersion:
        # Создаём неизменяемую запись в статусе "indexing" (неактивна), пока индекс не готов.
        record = RegulationVersion(
            name=regulation_name,
            version=clean_version,
            source_filename=source_filename,
            content_hash=content_hash,
            embedding_model=self._embedder.model_name,
            collection_name=collection_name,
            status="indexing",
            is_active=False,
            clauses=tuple(clauses),
        )

        stale_collection_name: str | None = None
        # Транзакция 1: под блокировкой перечитываем актуальный реестр с диска и резервируем версию.
        with self._registry_lock():
            current = self._read_registry_unlocked()
            existing = current.get(clean_version)
            if existing is not None and existing.status not in ("failed", "indexing"):
                raise RegulationStoreError(
                    f"Версия регламента '{clean_version}' уже существует (статус: {existing.status}). "
                    "Задайте новый идентификатор версии."
                )
            if existing is not None and existing.collection_name != collection_name:
                stale_collection_name = existing.collection_name

            next_versions = dict(current)
            next_versions[clean_version] = record
            try:
                self._write_registry_unlocked(next_versions)
            except Exception as exc:  # noqa: BLE001 — контракт upload_markdown возвращает RegulationIndexingError
                raise RegulationIndexingError(
                    f"Не удалось зафиксировать начало индексации версии '{clean_version}': {exc}"
                ) from exc
            self._versions = next_versions

        try:
            # Очищаем недостроенную коллекцию от прежней прерванной попытки, если она осталась.
            if stale_collection_name is not None:
                self._delete_collection_if_exists(stale_collection_name)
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

            # Транзакция 2 (финальная активация):
            # перечитываем актуальный реестр с диска, формируем новый словарь,
            # СНАЧАЛА атомарно сохраняем на диск и только после успеха обновляем память.
            with self._registry_lock():
                current = self._read_registry_unlocked()
                next_versions = dict(current)
                for ver_key, ver_obj in list(next_versions.items()):
                    if ver_key != clean_version and ver_obj.is_active:
                        next_versions[ver_key] = ver_obj.model_copy(
                            update={"status": "inactive", "is_active": False}
                        )

                active_record = record.model_copy(
                    update={"status": "active", "is_active": True, "error_message": None}
                )
                next_versions[clean_version] = active_record
                self._write_registry_unlocked(next_versions)
                self._versions = next_versions
                return active_record.model_copy(deep=True)
        except Exception as exc:  # noqa: BLE001 — гарантируем откат при сбое индексации или записи
            self._delete_collection_if_exists(collection_name)
            failed_record = record.model_copy(
                update={
                    "status": "failed",
                    "is_active": False,
                    "error_message": str(exc),
                }
            )
            try:
                with self._registry_lock():
                    current = self._read_registry_unlocked()
                    next_versions = dict(current)
                    next_versions[clean_version] = failed_record
                    self._write_registry_unlocked(next_versions)
                    self._versions = next_versions
            except Exception:  # noqa: BLE001 — если диск недоступен, сохраняем прежнюю активную версию
                with self._registry_lock():
                    try:
                        current = self._read_registry_unlocked()
                    except Exception:  # noqa: BLE001
                        current = dict(self._versions)
                    next_versions = dict(current)
                    next_versions[clean_version] = failed_record
                    self._versions = next_versions
            raise RegulationIndexingError(
                f"Не удалось проиндексировать версию регламента '{clean_version}': {exc}"
            ) from exc

    def get_active_version(self) -> RegulationVersion | None:
        """Вернуть независимый снимок текущей активной версии или `None`, если её ещё нет."""
        versions = self._snapshot_versions()
        for record in versions.values():
            if record.is_active and record.status == "active":
                return record.model_copy(deep=True)
        return None

    def get_version(self, version: str) -> RegulationVersion | None:
        """Вернуть независимый снимок конкретной версии (активной, старой, indexing или failed)."""
        record = self._snapshot_versions().get(version)
        return record.model_copy(deep=True) if record is not None else None

    def list_versions(self) -> list[RegulationVersion]:
        """Вернуть независимые снимки всех зарегистрированных версий в порядке добавления."""
        return [record.model_copy(deep=True) for record in self._snapshot_versions().values()]

    def get_clause(self, version: str, clause_id: str) -> Clause | None:
        """Получить точный пункт по номеру из указанной версии регламента.

        Используется для:
        - отображения старых карточек анализа по их исходной версии регламента;
        - детерминированной проверки `clause_id` и цитат в Issue #5.
        """
        record = self._snapshot_versions().get(version)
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

        versions = self._snapshot_versions()
        if version is None:
            target = next(
                (rec for rec in versions.values() if rec.is_active and rec.status == "active"),
                None,
            )
            if target is None:
                raise RegulationStoreError(
                    "Нет активной версии регламента. Сначала загрузите регламент через upload_markdown()."
                )
        else:
            target = versions.get(version)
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

    def _snapshot_versions(self) -> dict[str, RegulationVersion]:
        with self._registry_lock():
            if self._registry_path is not None:
                self._versions = self._read_registry_unlocked()
            return dict(self._versions)

    @contextmanager
    def _upload_lock(self) -> Iterator[None]:
        """Сериализовать конкурирующие загрузки версий (отдельно от блокировки чтения реестра)."""
        if self._upload_lock_path is None:
            with self._memory_upload_lock:
                yield
            return

        thread_lock = _get_path_lock(self._upload_lock_path)
        with thread_lock:
            self._upload_lock_path.parent.mkdir(parents=True, exist_ok=True)
            with _os_file_lock(
                self._upload_lock_path, timeout_seconds=self._lock_timeout_seconds
            ):
                yield

    @contextmanager
    def _registry_lock(self) -> Iterator[None]:
        """Взять межпоточную и (для дискового режима) межпроцессную блокировку реестра."""
        if self._lock_path is None:
            with self._memory_lock:
                yield
            return

        thread_lock = _get_path_lock(self._lock_path)
        with thread_lock:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            with _os_file_lock(self._lock_path, timeout_seconds=self._lock_timeout_seconds):
                yield

    def _read_registry_unlocked(self) -> dict[str, RegulationVersion]:
        if self._registry_path is None:
            return dict(self._versions)
        if not self._registry_path.exists():
            return {}
        raw_data = json.loads(self._registry_path.read_text(encoding="utf-8"))
        return {
            item["version"]: RegulationVersion.model_validate(item)
            for item in raw_data
        }

    def _write_registry_unlocked(self, versions: dict[str, RegulationVersion]) -> None:
        if self._registry_path is None:
            return
        self._registry_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [record.model_dump(mode="json") for record in versions.values()]
        tmp_path = self._registry_path.parent / f".versions.{uuid4().hex}.tmp"
        try:
            with tmp_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            tmp_path.replace(self._registry_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise


def _get_path_lock(lock_path: Path) -> threading.RLock:
    resolved = lock_path.resolve()
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[resolved] = lock
        return lock


@contextmanager
def _os_file_lock(lock_path: Path, *, timeout_seconds: float) -> Iterator[None]:
    """Кроссплатформенная файловая блокировка (Windows `msvcrt` / POSIX `fcntl`)."""
    with lock_path.open("a+b") as lock_file:
        if os.name == "nt":
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()

            deadline = time.monotonic() + timeout_seconds
            while True:
                lock_file.seek(0)
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise RegulationStoreError(
                            f"Не удалось получить блокировку реестра '{lock_path}' за {timeout_seconds} с."
                        ) from exc
                    time.sleep(0.02)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            deadline = time.monotonic() + timeout_seconds
            while True:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise RegulationStoreError(
                            f"Не удалось получить блокировку реестра '{lock_path}' за {timeout_seconds} с."
                        ) from exc
                    time.sleep(0.02)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _make_collection_name(version: str, content_hash: str, *, prefix: str = "reg") -> str:
    """Сформировать безопасное ASCII-имя коллекции для Chroma (3..63 символа)."""
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "", prefix).strip("-_").lower() or "reg"
    clean_prefix = clean_prefix[:14]
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", version).strip("-_").lower()
    if not slug:
        slug = "v"
    max_slug_len = max(1, 63 - len(clean_prefix) - 1 - 1 - 12)
    slug = slug[:max_slug_len].strip("-_") or "v"
    suffix = hashlib.sha256(f"{version}:{content_hash}".encode("utf-8")).hexdigest()[:12]
    return f"{clean_prefix}_{slug}_{suffix}"
