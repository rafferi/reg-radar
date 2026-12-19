"""SQLAlchemy-хранилище запусков сбора, настроек сервиса и уведомлений."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import (
    Boolean,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    desc,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from radar.ingest.storage import Base
from radar.monitoring.schemas import (
    KNOWN_SOURCES,
    IngestRunRecord,
    NotificationDecision,
    NotificationResponse,
    RunStatus,
    ServiceSettingsPatch,
    ServiceSettingsSchema,
    SourceStatusResponse,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _sanitize_error_message(message: str | None) -> str | None:
    """Очистить текст ошибки перед отдачей наружу в API (без длинных трассировок)."""
    if not message:
        return None
    first_line = message.strip().splitlines()[0].strip()
    if len(first_line) > 300:
        return first_line[:297] + "..."
    return first_line or None


class IngestRunORM(Base):
    """Журнал запусков сбора по каждому источнику."""

    __tablename__ = "ingest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running", index=True)
    documents_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_revision_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unchanged_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class SourceWindowORM(Base):
    """Persist the start of the next full source scan, including failed first runs."""
    __tablename__ = "source_collection_windows"
    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    next_since: Mapped[str] = mapped_column(String(10), nullable=False)


class ServiceSettingsORM(Base):
    """Персистентные настройки мониторинга (singleton id=1)."""

    __tablename__ = "service_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Europe/Moscow")
    sources_json: Mapped[str] = mapped_column(Text, nullable=False, default='["cbr", "pravo"]')
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NotificationORM(Base):
    """Уведомления пользователя о значимых и спорных публикациях."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "publication_id",
            "revision",
            "decision",
            name="uq_notifications_pub_rev_decision",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    publication_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str] = mapped_column(String(1024), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def _to_run_record(orm: IngestRunORM) -> IngestRunRecord:
    status: RunStatus = (
        "completed"
        if orm.status == "completed"
        else "failed"
        if orm.status == "failed"
        else "running"
    )
    return IngestRunRecord(
        id=orm.id,
        source=orm.source,
        source_name=orm.source_name,
        started_at=_ensure_utc(orm.started_at),
        finished_at=_ensure_utc(orm.finished_at) if orm.finished_at else None,
        status=status,
        documents_found=orm.documents_found,
        created_count=orm.created_count,
        new_revision_count=orm.new_revision_count,
        unchanged_count=orm.unchanged_count,
        error_count=orm.error_count,
        error_message=orm.error_message,
    )


def _to_settings_schema(orm: ServiceSettingsORM) -> ServiceSettingsSchema:
    raw_sources = json.loads(orm.sources_json) if orm.sources_json else []
    return ServiceSettingsSchema(
        interval_seconds=orm.interval_seconds,
        timezone=orm.timezone,
        sources=[str(s) for s in raw_sources],
        notifications_enabled=bool(orm.notifications_enabled),
    )


def _to_notification_response(orm: NotificationORM) -> NotificationResponse:
    decision: NotificationDecision = "relevant" if orm.decision == "relevant" else "needs_review"
    return NotificationResponse(
        id=str(orm.id),
        publication_id=orm.publication_id,
        revision=orm.revision,
        title=orm.title,
        created_at=_ensure_utc(orm.created_at),
        read=bool(orm.read),
        decision=decision,
        reason=orm.reason,
    )


def _default_interval_from_env() -> int:
    raw = os.getenv("PARSER_INTERVAL", "3600").strip()
    try:
        value = int(raw)
        return value if value >= 60 else 3600
    except ValueError:
        return 3600


class MonitoringRepository:
    """Репозиторий для работы с запусками источников, настройками и уведомлениями."""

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
        """Создать все таблицы БД, если они ещё не существуют."""
        Base.metadata.create_all(self._engine)

    def close(self) -> None:
        """Освободить соединения пула, если engine создан репозиторием."""
        if self._owns_engine:
            self._engine.dispose()

    # ------------------------------------------------------------------
    # Журнал запусков и статус источников (GET /sources/status)
    # ------------------------------------------------------------------

    def start_run(
        self,
        *,
        source: str,
        source_name: str | None = None,
        started_at: datetime | None = None,
    ) -> IngestRunRecord:
        """Зафиксировать начало запуска сбора для источника."""
        resolved_name = source_name or KNOWN_SOURCES.get(source, source)
        ts = _ensure_utc(started_at or datetime.now(UTC))
        with self._session_factory() as session:
            orm = IngestRunORM(
                source=source,
                source_name=resolved_name,
                started_at=ts,
                status="running",
            )
            session.add(orm)
            session.commit()
            session.refresh(orm)
            return _to_run_record(orm)

    def finish_run(
        self,
        run_id: int,
        *,
        status: Literal["completed", "failed"],
        documents_found: int = 0,
        created_count: int = 0,
        new_revision_count: int = 0,
        unchanged_count: int = 0,
        error_count: int = 0,
        error_message: str | None = None,
        finished_at: datetime | None = None,
    ) -> IngestRunRecord:
        """Завершить запись запуска сбора с итоговыми счётчиками и ошибкой (если была)."""
        ts = _ensure_utc(finished_at or datetime.now(UTC))
        with self._session_factory() as session:
            orm = session.get(IngestRunORM, run_id)
            if orm is None:
                raise KeyError(f"Запуск с id={run_id} не найден")
            orm.status = status
            orm.finished_at = ts
            orm.documents_found = max(0, documents_found)
            orm.created_count = max(0, created_count)
            orm.new_revision_count = max(0, new_revision_count)
            orm.unchanged_count = max(0, unchanged_count)
            orm.error_count = max(0, error_count)
            orm.error_message = _sanitize_error_message(error_message)
            session.commit()
            session.refresh(orm)
            return _to_run_record(orm)

    def collection_window_start(self, source: str, initial: date) -> date:
        with self._session_factory() as session:
            row = session.get(SourceWindowORM, source)
            if row is None:
                row = SourceWindowORM(source=source, next_since=initial.isoformat())
                session.add(row)
                session.commit()
            return date.fromisoformat(row.next_since)

    def advance_collection_window(self, source: str, next_since: date) -> None:
        with self._session_factory() as session:
            row = session.get(SourceWindowORM, source)
            if row is None:
                raise KeyError(source)
            row.next_since = max(row.next_since, next_since.isoformat())
            session.commit()

    def list_runs(self, *, source: str | None = None, limit: int = 50) -> list[IngestRunRecord]:
        """Вернуть последние записи журнала запусков (от новых к старым)."""
        with self._session_factory() as session:
            stmt = select(IngestRunORM).order_by(desc(IngestRunORM.started_at), desc(IngestRunORM.id)).limit(limit)
            if source is not None:
                stmt = stmt.where(IngestRunORM.source == source)
            return [_to_run_record(item) for item in session.scalars(stmt).all()]

    def get_sources_status(
        self,
        *,
        known_sources: Mapping[str, str] | None = None,
    ) -> list[SourceStatusResponse]:
        """Собрать агрегированный статус всех источников для `GET /sources/status`.

        Важный инвариант из `docs/api/README.md`:
        - Если попыток ещё не было: `last_attempt = None`, `last_success = None`.
        - Ошибка последней попытки НЕ обнуляет прежний `last_success`.
        """
        registry: dict[str, str] = dict(known_sources if known_sources is not None else KNOWN_SOURCES)

        with self._session_factory() as session:
            all_runs = session.scalars(
                select(IngestRunORM).order_by(desc(IngestRunORM.started_at), desc(IngestRunORM.id))
            ).all()

            by_source: dict[str, list[IngestRunORM]] = {}
            for run in all_runs:
                by_source.setdefault(run.source, []).append(run)
                if run.source not in registry:
                    registry[run.source] = run.source_name

            statuses: list[SourceStatusResponse] = []
            for source_code, default_name in registry.items():
                runs = by_source.get(source_code, [])
                if not runs:
                    statuses.append(
                        SourceStatusResponse(
                            source=source_code,
                            source_name=default_name,
                            last_attempt=None,
                            last_success=None,
                            documents_found=0,
                            error=None,
                        )
                    )
                    continue

                latest = runs[0]
                last_attempt = _ensure_utc(latest.finished_at or latest.started_at)
                last_success_run = next((r for r in runs if r.status == "completed"), None)
                last_success = (
                    _ensure_utc(last_success_run.finished_at or last_success_run.started_at)
                    if last_success_run is not None
                    else None
                )
                error_text = _sanitize_error_message(latest.error_message) if latest.status == "failed" else None
                if error_text is None and latest.error_count > 0:
                    error_text = _sanitize_error_message(latest.error_message) or (
                        f"Частичный сбой: ошибок обработки документов — {latest.error_count}"
                    )

                statuses.append(
                    SourceStatusResponse(
                        source=source_code,
                        source_name=latest.source_name or default_name,
                        last_attempt=last_attempt,
                        last_success=last_success,
                        documents_found=latest.documents_found,
                        error=error_text,
                    )
                )
            return statuses

    # ------------------------------------------------------------------
    # Настройки сервиса (GET /settings, PATCH /settings)
    # ------------------------------------------------------------------

    def get_settings(self) -> ServiceSettingsSchema:
        """Прочитать актуальные настройки из БД (при первом запуске создаёт запись по умолчанию)."""
        with self._session_factory() as session:
            orm = session.get(ServiceSettingsORM, 1)
            if orm is None:
                defaults = ServiceSettingsSchema(
                    interval_seconds=_default_interval_from_env(),
                    timezone=os.getenv("RADAR_TIMEZONE", "Europe/Moscow"),
                    sources=list(KNOWN_SOURCES.keys()),
                    notifications_enabled=True,
                )
                orm = ServiceSettingsORM(
                    id=1,
                    interval_seconds=defaults.interval_seconds,
                    timezone=defaults.timezone,
                    sources_json=json.dumps(defaults.sources, ensure_ascii=False),
                    notifications_enabled=defaults.notifications_enabled,
                    updated_at=datetime.now(UTC),
                )
                session.add(orm)
                try:
                    session.commit()
                except IntegrityError:
                    session.rollback()
                    orm = session.get(ServiceSettingsORM, 1)
                    if orm is None:
                        return defaults
                session.refresh(orm)
            return _to_settings_schema(orm)

    def update_settings(self, patch: ServiceSettingsPatch) -> ServiceSettingsSchema:
        """Применить частичное обновление настроек и сохранить в БД."""
        current = self.get_settings()
        updated = ServiceSettingsSchema(
            interval_seconds=(
                patch.interval_seconds if patch.interval_seconds is not None else current.interval_seconds
            ),
            timezone=patch.timezone if patch.timezone is not None else current.timezone,
            sources=patch.sources if patch.sources is not None else current.sources,
            notifications_enabled=(
                patch.notifications_enabled
                if patch.notifications_enabled is not None
                else current.notifications_enabled
            ),
        )
        with self._session_factory() as session:
            orm = session.get(ServiceSettingsORM, 1)
            now = datetime.now(UTC)
            if orm is None:
                orm = ServiceSettingsORM(
                    id=1,
                    interval_seconds=updated.interval_seconds,
                    timezone=updated.timezone,
                    sources_json=json.dumps(updated.sources, ensure_ascii=False),
                    notifications_enabled=updated.notifications_enabled,
                    updated_at=now,
                )
                session.add(orm)
            else:
                orm.interval_seconds = updated.interval_seconds
                orm.timezone = updated.timezone
                orm.sources_json = json.dumps(updated.sources, ensure_ascii=False)
                orm.notifications_enabled = updated.notifications_enabled
                orm.updated_at = now
            session.commit()
            session.refresh(orm)
            return _to_settings_schema(orm)

    # ------------------------------------------------------------------
    # Уведомления (GET /notifications, PATCH /notifications/{id}/read)
    # ------------------------------------------------------------------

    def create_notification(
        self,
        *,
        publication_id: str,
        revision: int = 1,
        title: str,
        decision: NotificationDecision,
        reason: str,
        created_at: datetime | None = None,
        respect_settings: bool = True,
    ) -> NotificationResponse | None:
        """Создать уведомление для значимой или спорной публикации (идемпотентно, без дублей)."""
        if respect_settings and not self.get_settings().notifications_enabled:
            return None

        clean_pub_id = publication_id.strip()
        clean_title = title.strip()
        clean_reason = reason.strip()
        if not clean_pub_id or not clean_title or not clean_reason:
            raise ValueError("publication_id, title и reason не должны быть пустыми")

        ts = _ensure_utc(created_at or datetime.now(UTC))
        with self._session_factory() as session:
            existing = session.scalars(
                select(NotificationORM).where(
                    NotificationORM.publication_id == clean_pub_id,
                    NotificationORM.revision == revision,
                    NotificationORM.decision == decision,
                )
            ).first()
            if existing is not None:
                return _to_notification_response(existing)

            orm = NotificationORM(
                publication_id=clean_pub_id,
                revision=revision,
                title=clean_title,
                decision=decision,
                reason=clean_reason,
                created_at=ts,
                read=False,
                read_at=None,
            )
            session.add(orm)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = session.scalars(
                    select(NotificationORM).where(
                        NotificationORM.publication_id == clean_pub_id,
                        NotificationORM.revision == revision,
                        NotificationORM.decision == decision,
                    )
                ).first()
                return _to_notification_response(existing) if existing is not None else None
            session.refresh(orm)
            return _to_notification_response(orm)

    def create_notification_for_analysis(
        self,
        analysis_result: Any,
        *,
        respect_settings: bool = True,
    ) -> NotificationResponse | None:
        """Создать уведомление на основе `AnalysisResult`, если решение `relevant` или `needs_review`."""
        status = getattr(analysis_result, "processing_status", None)
        decision = getattr(analysis_result, "decision", None)
        if status != "completed" or decision not in ("relevant", "needs_review"):
            return None

        reason = (
            getattr(analysis_result, "reason", None)
            or getattr(analysis_result, "summary", None)
            or (
                "Обнаружены затронутые пункты внутреннего регламента"
                if decision == "relevant"
                else "Документ требует ручной проверки комплаенс-специалистом"
            )
        )
        return self.create_notification(
            publication_id=str(analysis_result.publication_id),
            revision=int(getattr(analysis_result, "revision", 1)),
            title=str(analysis_result.title),
            decision=decision,
            reason=str(reason),
            respect_settings=respect_settings,
        )

    def list_notifications(
        self,
        *,
        unread_only: bool = False,
        limit: int = 100,
    ) -> list[NotificationResponse]:
        """Вернуть список уведомлений (сначала самые новые)."""
        with self._session_factory() as session:
            stmt = select(NotificationORM).order_by(desc(NotificationORM.created_at), desc(NotificationORM.id)).limit(limit)
            if unread_only:
                stmt = stmt.where(NotificationORM.read.is_(False))
            return [_to_notification_response(item) for item in session.scalars(stmt).all()]

    def mark_notification_read(self, notification_id: str) -> NotificationResponse | None:
        """Отметить уведомление прочитанным (идемпотентно; возвращает None, если ID не найден)."""
        try:
            numeric_id = int(notification_id.strip())
        except (ValueError, AttributeError):
            return None

        with self._session_factory() as session:
            orm = session.get(NotificationORM, numeric_id)
            if orm is None:
                return None
            if not orm.read:
                orm.read = True
                orm.read_at = datetime.now(UTC)
                session.commit()
                session.refresh(orm)
            return _to_notification_response(orm)
