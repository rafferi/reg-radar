"""Хранилище оригиналов на диске и реляционная БД публикаций/редакций (Issue #3).

Поддерживает PostgreSQL (основная БД из `architecture.md`) и SQLite (для локального запуска и тестов)
через SQLAlchemy 2.0.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import (
    text,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    or_,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    selectinload,
    sessionmaker,
)
from sqlalchemy.pool import StaticPool

from radar.ingest.parser import canonicalize_url, extract_official_publication_date, parse_publication_date, sanitize_filename
from radar.ingest.schemas import (
    FetchedPublication,
    IngestAttemptRecord,
    IngestItemResult,
    IngestOutcome,
    PublicationRecord,
    RevisionRecord,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _safe_path_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._")
    return cleaned or "item"


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей SQLAlchemy."""


class PublicationORM(Base):
    """Таблица публикаций (уникальна по источнику + external_id либо каноническому URL)."""

    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_publications_source_external_id"),
        UniqueConstraint("source", "canonical_url", name="uq_publications_source_canonical_url"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    revisions: Mapped[list[RevisionORM]] = relationship(
        back_populates="publication",
        order_by="RevisionORM.revision",
        cascade="all, delete-orphan",
    )


class RevisionORM(Base):
    """Таблица редакций (версий) публикации; новая запись создаётся только при смене content_hash."""

    __tablename__ = "publication_revisions"
    __table_args__ = (
        UniqueConstraint("publication_id", "revision", name="uq_revisions_publication_revision"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    publication_id: Mapped[int] = mapped_column(
        ForeignKey("publications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    published_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False)
    original_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    attachment_paths_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    extraction_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    publication: Mapped[PublicationORM] = relationship(back_populates="revisions")


class IngestAttemptORM(Base):
    """Таблица неудачных попыток загрузки (сетевые ошибки, HTTP 5xx на документе или вложении).

    Хранится отдельно от `publication_revisions`, чтобы временные сбои источника не создавали
    ложных редакций документа.
    """

    __tablename__ = "ingest_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False, index=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FileArtifactStore:
    """Локальное файловое хранилище оригиналов публикаций (HTML и PDF-вложений)."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root_dir = Path(root_dir).resolve()

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    def _atomic_write_bytes(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    def save_revision_artifacts(
        self,
        fetched: FetchedPublication,
        *,
        revision: int,
    ) -> tuple[str | None, tuple[str, ...]]:
        """Сохранить исходный HTML и вложения для конкретной редакции публикации.

        Returns:
            Кортеж `(original_path, attachment_paths)` с относительными путями от `root_dir`.
        """
        rev_dir = (
            self._root_dir
            / _safe_path_segment(fetched.source)
            / _safe_path_segment(fetched.external_id)
            / f"rev_{revision}"
        )

        original_rel: str | None = None
        if fetched.raw_html is not None:
            html_path = rev_dir / "original.html"
            self._atomic_write_bytes(html_path, fetched.raw_html.encode("utf-8"))
            original_rel = html_path.relative_to(self._root_dir).as_posix()

        attachment_rels: list[str] = []
        used_names: set[str] = set()
        for idx, attachment in enumerate(fetched.attachments, start=1):
            base_name = sanitize_filename(attachment.filename, default=f"attachment_{idx}.bin")
            filename = base_name
            counter = idx
            while filename.casefold() in used_names:
                stem = Path(base_name).stem
                suffix = Path(base_name).suffix
                filename = f"{stem}_{counter}{suffix}"
                counter += 1
            used_names.add(filename.casefold())

            att_path = rev_dir / "attachments" / filename
            self._atomic_write_bytes(att_path, attachment.content)
            attachment_rels.append(att_path.relative_to(self._root_dir).as_posix())

        # Если исходная публикация — прямой PDF без HTML, оригиналом считаем первый файл вложения
        if original_rel is None and attachment_rels:
            original_rel = attachment_rels[0]

        return original_rel, tuple(attachment_rels)


def _to_revision_record(orm: RevisionORM) -> RevisionRecord:
    raw_paths = json.loads(orm.attachment_paths_json) if orm.attachment_paths_json else []
    status: Literal["ok", "needs_review"] = (
        "needs_review" if orm.extraction_status == "needs_review" else "ok"
    )
    return RevisionRecord(
        id=orm.id,
        publication_id=orm.publication_id,
        revision=orm.revision,
        title=orm.title,
        published_on=orm.published_on,
        fetched_at=_ensure_utc(orm.fetched_at),
        content_hash=orm.content_hash,
        extracted_text=orm.extracted_text,
        original_path=orm.original_path,
        attachment_paths=tuple(str(p) for p in raw_paths),
        extraction_status=status,
        extraction_error=orm.extraction_error,
    )


def _to_attempt_record(orm: IngestAttemptORM) -> IngestAttemptRecord:
    return IngestAttemptRecord(
        id=orm.id,
        source=orm.source,
        external_id=orm.external_id,
        canonical_url=orm.canonical_url,
        error_message=orm.error_message,
        attempted_at=_ensure_utc(orm.attempted_at),
    )


def _to_publication_record(orm: PublicationORM) -> PublicationRecord:
    revisions = tuple(_to_revision_record(rev) for rev in sorted(orm.revisions, key=lambda r: r.revision))
    return PublicationRecord(
        id=orm.id,
        source=orm.source,
        source_name=orm.source_name,
        external_id=orm.external_id,
        canonical_url=orm.canonical_url,
        created_at=_ensure_utc(orm.created_at),
        updated_at=_ensure_utc(orm.updated_at),
        revisions=revisions,
    )


class PublicationRepository:
    """Репозиторий для хранения публикаций и их редакций в PostgreSQL или SQLite."""

    def __init__(self, database_url: str = "sqlite:///:memory:", *, engine: Engine | None = None) -> None:
        self._database_url = database_url
        self._owns_engine = engine is None
        if engine is not None:
            self._engine = engine
        else:
            self._prepare_sqlite_parent_dir(database_url)
            engine_kwargs: dict[str, Any] = {"future": True}
            if database_url.startswith("sqlite"):
                engine_kwargs["connect_args"] = {"check_same_thread": False}
                if database_url in ("sqlite:///:memory:", "sqlite://"):
                    engine_kwargs["poolclass"] = StaticPool
            self._engine = create_engine(database_url, **engine_kwargs)
        self._session_factory = sessionmaker(bind=self._engine, expire_on_commit=False)

    @property
    def engine(self) -> Engine:
        """Вернуть SQLAlchemy Engine (для совместного использования с модулем мониторинга)."""
        return self._engine

    @staticmethod
    def _prepare_sqlite_parent_dir(database_url: str) -> None:
        if not database_url.startswith("sqlite:///"):
            return
        raw_path = database_url.removeprefix("sqlite:///")
        if raw_path in ("", ":memory:"):
            return
        Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

    def init_db(self) -> None:
        """Создать таблицы в базе данных, если они ещё не существуют."""
        Base.metadata.create_all(self._engine)

    def close(self) -> None:
        """Освободить пул соединений БД."""
        if self._owns_engine:
            self._engine.dispose()

    def _find_existing_publication(
        self,
        session: Session,
        *,
        source: str,
        external_id: str,
        canonical_url: str,
    ) -> PublicationORM | None:
        stmt = (
            select(PublicationORM)
            .options(selectinload(PublicationORM.revisions))
            .where(
                PublicationORM.source == source,
                or_(
                    PublicationORM.external_id == external_id,
                    PublicationORM.canonical_url == canonical_url,
                ),
            )
        )
        return session.scalars(stmt).first()

    def save_fetched_publication(
        self,
        fetched: FetchedPublication,
        *,
        artifact_store: FileArtifactStore | None = None,
    ) -> tuple[IngestItemResult, PublicationRecord]:
        """Сохранить публикацию и при необходимости создать новую редакцию.

        Правила из `architecture.md` и `specs/03-ingest.md`:
        - Новая публикация -> 1 публикация, редакция #1 (`outcome='created'`).
        - Повторная загрузка той же ссылки/ID с тем же `content_hash` -> без дублей (`outcome='unchanged'`).
        - Повторная загрузка той же ссылки/ID с новым `content_hash` -> новая редакция (`outcome='new_revision'`).
        """
        norm_url = canonicalize_url(fetched.canonical_url)
        fetched_at = _ensure_utc(fetched.fetched_at)

        with self._session_factory() as session:
            if self._engine.dialect.name == "sqlite":
                connection = session.connection()
                if not connection.connection.driver_connection.in_transaction:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
            elif self._engine.dialect.name == "postgresql":
                # Shared by the manual collector and the scheduler, only during persistence.
                session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:source))"),
                                {"source": "radar.ingest." + fetched.source})
            existing = self._find_existing_publication(
                session,
                source=fetched.source,
                external_id=fetched.external_id,
                canonical_url=norm_url,
            )

            if existing is None:
                revision_number = 1
                original_path: str | None = None
                attachment_paths: tuple[str, ...] = ()
                if artifact_store is not None:
                    original_path, attachment_paths = artifact_store.save_revision_artifacts(
                        fetched,
                        revision=revision_number,
                    )

                pub = PublicationORM(
                    source=fetched.source,
                    source_name=fetched.source_name,
                    external_id=fetched.external_id,
                    canonical_url=norm_url,
                    created_at=fetched_at,
                    updated_at=fetched_at,
                )
                rev = RevisionORM(
                    revision=revision_number,
                    title=fetched.title,
                    published_on=fetched.published_on,
                    fetched_at=fetched_at,
                    content_hash=fetched.content_hash,
                    extracted_text=fetched.extracted_text,
                    original_path=original_path,
                    attachment_paths_json=json.dumps(list(attachment_paths), ensure_ascii=False),
                    extraction_status=fetched.extraction_status,
                    extraction_error=fetched.extraction_error,
                )
                pub.revisions.append(rev)
                session.add(pub)
                session.commit()
                session.refresh(pub)

                record = _to_publication_record(pub)
                result = IngestItemResult(
                    source=pub.source,
                    external_id=pub.external_id,
                    canonical_url=pub.canonical_url,
                    outcome="created",
                    publication_id=pub.id,
                    revision=revision_number,
                )
                return result, record

            latest = max(existing.revisions, key=lambda r: r.revision) if existing.revisions else None
            if latest is not None and latest.content_hash == fetched.content_hash:
                # A corrected date is metadata, not a second document. Preserve a
                # reliable listing date when a later direct PDF has no date.
                if latest.published_on != fetched.published_on and fetched_at >= _ensure_utc(existing.updated_at):
                    legacy_guess = (
                        fetched.source == "cbr" and fetched.raw_html and fetched.published_on is None
                        and not extract_official_publication_date(fetched.extracted_text)
                        and latest.published_on == parse_publication_date(fetched.extracted_text)
                    )
                    if fetched.published_on is not None or legacy_guess:
                        latest.published_on = fetched.published_on
                        existing.updated_at = fetched_at
                        session.commit()
                record = _to_publication_record(existing)
                result = IngestItemResult(
                    source=existing.source,
                    external_id=existing.external_id,
                    canonical_url=existing.canonical_url,
                    outcome="unchanged",
                    publication_id=existing.id,
                    revision=latest.revision,
                )
                return result, record

            next_revision = (latest.revision + 1) if latest is not None else 1
            original_path = None
            attachment_paths = ()
            if artifact_store is not None:
                original_path, attachment_paths = artifact_store.save_revision_artifacts(
                    fetched,
                    revision=next_revision,
                )

            new_rev = RevisionORM(
                publication_id=existing.id,
                revision=next_revision,
                title=fetched.title,
                published_on=fetched.published_on,
                fetched_at=fetched_at,
                content_hash=fetched.content_hash,
                extracted_text=fetched.extracted_text,
                original_path=original_path,
                attachment_paths_json=json.dumps(list(attachment_paths), ensure_ascii=False),
                extraction_status=fetched.extraction_status,
                extraction_error=fetched.extraction_error,
            )
            existing.revisions.append(new_rev)
            existing.updated_at = fetched_at
            session.commit()
            session.refresh(existing)

            outcome: IngestOutcome = "new_revision"
            record = _to_publication_record(existing)
            result = IngestItemResult(
                source=existing.source,
                external_id=existing.external_id,
                canonical_url=existing.canonical_url,
                outcome=outcome,
                publication_id=existing.id,
                revision=next_revision,
            )
            return result, record

    def get_publication(self, publication_id: int) -> PublicationRecord | None:
        """Получить публикацию со всеми редакциями по внутреннему ID."""
        with self._session_factory() as session:
            stmt = (
                select(PublicationORM)
                .options(selectinload(PublicationORM.revisions))
                .where(PublicationORM.id == publication_id)
            )
            orm = session.scalars(stmt).first()
            return _to_publication_record(orm) if orm is not None else None

    def get_by_external_id(self, source: str, external_id: str) -> PublicationRecord | None:
        """Получить публикацию со всеми редакциями по `(source, external_id)`."""
        with self._session_factory() as session:
            stmt = (
                select(PublicationORM)
                .options(selectinload(PublicationORM.revisions))
                .where(
                    PublicationORM.source == source,
                    PublicationORM.external_id == external_id,
                )
            )
            orm = session.scalars(stmt).first()
            return _to_publication_record(orm) if orm is not None else None

    def get_by_url(self, source: str, url: str) -> PublicationRecord | None:
        """Получить публикацию со всеми редакциями по каноническому URL."""
        norm_url = canonicalize_url(url)
        with self._session_factory() as session:
            stmt = (
                select(PublicationORM)
                .options(selectinload(PublicationORM.revisions))
                .where(
                    PublicationORM.source == source,
                    PublicationORM.canonical_url == norm_url,
                )
            )
            orm = session.scalars(stmt).first()
            return _to_publication_record(orm) if orm is not None else None

    def list_publications(self, *, source: str | None = None) -> list[PublicationRecord]:
        """Вернуть список всех сохранённых публикаций (при необходимости с фильтром по источнику)."""
        with self._session_factory() as session:
            stmt = (
                select(PublicationORM)
                .options(selectinload(PublicationORM.revisions))
                .order_by(PublicationORM.id.asc())
            )
            if source is not None:
                stmt = stmt.where(PublicationORM.source == source)
            return [_to_publication_record(pub) for pub in session.scalars(stmt).all()]

    def count_publications(self, *, source: str | None = None) -> int:
        """Вернуть количество публикаций в БД."""
        with self._session_factory() as session:
            stmt = select(func.count(PublicationORM.id))
            if source is not None:
                stmt = stmt.where(PublicationORM.source == source)
            return int(session.scalar(stmt) or 0)

    def count_revisions(self, *, publication_id: int | None = None) -> int:
        """Вернуть количество редакций в БД (всех или для конкретной публикации)."""
        with self._session_factory() as session:
            stmt = select(func.count(RevisionORM.id))
            if publication_id is not None:
                stmt = stmt.where(RevisionORM.publication_id == publication_id)
            return int(session.scalar(stmt) or 0)

    def record_failed_attempt(
        self,
        *,
        source: str,
        canonical_url: str,
        error_message: str,
        external_id: str | None = None,
        attempted_at: datetime | None = None,
    ) -> IngestAttemptRecord:
        """Сохранить ошибку попытки загрузки отдельно от истории редакций."""
        norm_url = canonicalize_url(canonical_url)
        ts = _ensure_utc(attempted_at or datetime.now(UTC))
        with self._session_factory() as session:
            orm = IngestAttemptORM(
                source=source,
                external_id=external_id,
                canonical_url=norm_url,
                error_message=error_message,
                attempted_at=ts,
            )
            session.add(orm)
            session.commit()
            session.refresh(orm)
            return _to_attempt_record(orm)

    def list_failed_attempts(
        self,
        *,
        source: str | None = None,
        external_id: str | None = None,
        canonical_url: str | None = None,
    ) -> list[IngestAttemptRecord]:
        """Вернуть список зафиксированных ошибок попыток загрузки."""
        with self._session_factory() as session:
            stmt = select(IngestAttemptORM).order_by(IngestAttemptORM.id.asc())
            if source is not None:
                stmt = stmt.where(IngestAttemptORM.source == source)
            if external_id is not None:
                stmt = stmt.where(IngestAttemptORM.external_id == external_id)
            if canonical_url is not None:
                stmt = stmt.where(IngestAttemptORM.canonical_url == canonicalize_url(canonical_url))
            return [_to_attempt_record(item) for item in session.scalars(stmt).all()]

    def count_failed_attempts(
        self,
        *,
        source: str | None = None,
        external_id: str | None = None,
        canonical_url: str | None = None,
    ) -> int:
        """Вернуть количество сохранённых ошибок попыток загрузки."""
        with self._session_factory() as session:
            stmt = select(func.count(IngestAttemptORM.id))
            if source is not None:
                stmt = stmt.where(IngestAttemptORM.source == source)
            if external_id is not None:
                stmt = stmt.where(IngestAttemptORM.external_id == external_id)
            if canonical_url is not None:
                stmt = stmt.where(IngestAttemptORM.canonical_url == canonicalize_url(canonical_url))
            return int(session.scalar(stmt) or 0)
