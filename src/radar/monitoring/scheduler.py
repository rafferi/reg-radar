"""Фоновый планировщик сбора публикаций на базе APScheduler (Задача 3 / Issue #9).

Ключевые гарантии:
- Работает отдельным фоновым процессом (независимо от браузера пользователя).
- Читает интервал, часовой пояс и список активных источников из `MonitoringRepository` (`service_settings`).
- Защищён от одновременных повторных запусков (`max_instances=1`, `coalesce=True`, локальный `Lock` и файловая блокировка).
- Изолирует ошибки: сбой одного источника фиксируется в журнале `ingest_runs`, а второй источник и следующие запуски продолжают работу.
- Предоставляет колбэк `on_revision_saved`, чтобы после сбора автоматически запускать AI-анализ и уведомления.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from radar.ingest.base import SourceAdapter, SourceFetchError
from radar.ingest.schemas import IngestRunReport, PublicationRecord, RevisionRecord
from radar.ingest.service import IngestService
from radar.ingest.storage import FileArtifactStore, PublicationRepository
from radar.monitoring.schemas import (
    KNOWN_SOURCES,
    IngestRunRecord,
    ServiceSettingsSchema,
)
from radar.monitoring.storage import MonitoringRepository

if os.name == "nt":
    import msvcrt
else:
    import fcntl

logger = logging.getLogger("radar.scheduler")

AdapterFactory = Callable[[], SourceAdapter]
RevisionCallback = Callable[[PublicationRecord, RevisionRecord], None]


@dataclass(frozen=True)
class SourceExecutionResult:
    """Результат одного запуска сбора по конкретному источнику."""

    source: str
    run: IngestRunRecord | None
    report: IngestRunReport | None = None
    skipped_due_to_lock: bool = False
    error: str | None = None


@contextmanager
def _try_file_lock(lock_path: Path | None) -> Iterator[bool]:
    """Неблокирующая межпроцессная файловая блокировка (возвращает False, если уже занято)."""
    if lock_path is None:
        yield True
        return

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    acquired = False
    try:
        if os.name == "nt":
            handle.seek(0)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError:
                acquired = False
        else:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError:
                acquired = False

        yield acquired
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


class RadarScheduler:
    """Планировщик регулярного обхода активных источников на базе APScheduler."""

    JOB_ID = "radar_collect_active_sources"

    def __init__(
        self,
        *,
        publication_repository: PublicationRepository,
        monitoring_repository: MonitoringRepository,
        adapter_factories: Mapping[str, AdapterFactory],
        artifact_store: FileArtifactStore | None = None,
        lock_dir: str | Path | None = None,
        limit_per_source: int | None = None,
        on_revision_saved: RevisionCallback | None = None,
    ) -> None:
        self._pub_repo = publication_repository
        self._mon_repo = monitoring_repository
        self._adapter_factories = dict(adapter_factories)
        self._artifact_store = artifact_store
        self._lock_dir = Path(lock_dir).resolve() if lock_dir is not None else None
        self._limit_per_source = limit_per_source
        self._on_revision_saved = on_revision_saved

        self._locks_guard = threading.Lock()
        self._source_locks: dict[str, threading.Lock] = {}
        self._scheduler: BackgroundScheduler | None = None
        self._current_interval: int | None = None
        self._current_timezone: str | None = None

    def _get_source_lock(self, source_code: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._source_locks.get(source_code)
            if lock is None:
                lock = threading.Lock()
                self._source_locks[source_code] = lock
            return lock

    def run_source_once(
        self,
        source_code: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> SourceExecutionResult:
        """Выполнить один защищённый от гонок прогон для конкретного источника."""
        factory = self._adapter_factories.get(source_code)
        if factory is None:
            msg = f"Адаптер для источника '{source_code}' не зарегистрирован"
            logger.warning(msg)
            run = self._mon_repo.start_run(source=source_code, source_name=KNOWN_SOURCES.get(source_code, source_code))
            finished = self._mon_repo.finish_run(run.id, status="failed", error_message=msg)
            return SourceExecutionResult(source=source_code, run=finished, error=msg)

        thread_lock = self._get_source_lock(source_code)
        if not thread_lock.acquire(blocking=False):
            logger.info("Пропуск запуска источника '%s': предыдущий обход ещё выполняется.", source_code)
            return SourceExecutionResult(source=source_code, run=None, skipped_due_to_lock=True)

        lock_path = self._lock_dir / f"source_{source_code}.lock" if self._lock_dir is not None else None
        try:
            with _try_file_lock(lock_path) as file_acquired:
                if not file_acquired:
                    logger.info("Пропуск запуска источника '%s': активна межпроцессная блокировка.", source_code)
                    return SourceExecutionResult(source=source_code, run=None, skipped_due_to_lock=True)

                run = self._mon_repo.start_run(source=source_code, source_name=KNOWN_SOURCES.get(source_code, source_code))
                resolved_limit = limit if limit is not None else self._limit_per_source
                automatic_window = since is None and until is None and resolved_limit is None
                adapter = None
                try:
                    if automatic_window:
                        # Official source dates are Moscow calendar dates, not browser dates.
                        until = datetime.now(ZoneInfo("Europe/Moscow")).date()
                        since = self._mon_repo.collection_window_start(source_code, until - timedelta(days=1))
                        logger.info("Source %s collection window: %s .. %s", source_code, since, until)
                    adapter = factory()
                    service = IngestService(
                        adapter=adapter,
                        repository=self._pub_repo,
                        artifact_store=self._artifact_store,
                    )
                    report = service.run_section(since=since, until=until, limit=resolved_limit)
                except (SourceFetchError, Exception) as exc:  # noqa: BLE001 — сбой одного источника не должен ронять планировщик
                    error_text = f"Ошибка обхода источника '{source_code}': {exc}"
                    logger.error(error_text)
                    finished = self._mon_repo.finish_run(
                        run.id,
                        status="failed",
                        error_message=error_text,
                    )
                    return SourceExecutionResult(source=source_code, run=finished, error=error_text)
                finally:
                    close_fn = getattr(adapter, "close", None)
                    if callable(close_fn):
                        try:
                            close_fn()
                        except Exception:
                            logger.warning("Source client close failed: %s", source_code)

                # Передаём новые и обновлённые редакции в хук анализа/уведомлений (если подключён)
                if self._on_revision_saved is not None:
                    for item in report.items:
                        if item.outcome in ("created", "new_revision") and item.publication_id is not None:
                            pub = self._pub_repo.get_publication(item.publication_id)
                            if pub is not None and pub.latest_revision is not None:
                                try:
                                    self._on_revision_saved(pub, pub.latest_revision)
                                except Exception as cb_exc:  # noqa: BLE001
                                    logger.error(
                                        "Ошибка постобработки публикации %s: %s",
                                        pub.external_id,
                                        cb_exc,
                                    )

                first_error = next((item.error for item in report.items if item.outcome == "error" and item.error), None)
                incomplete = report.error_count > 0
                if automatic_window and not incomplete:
                    # Keep a one-day overlap for revisions and late publications.
                    self._mon_repo.advance_collection_window(source_code, until - timedelta(days=1))
                finished = self._mon_repo.finish_run(
                    run.id,
                    status="failed" if incomplete else "completed",
                    documents_found=report.total_seen,
                    created_count=report.created_count,
                    new_revision_count=report.new_revision_count,
                    unchanged_count=report.unchanged_count,
                    error_count=report.error_count,
                    error_message=first_error,
                )
                logger.info(
                    "Обход источника '%s' завершён: найдено=%d, новых=%d, редакций=%d, ошибок=%d",
                    source_code,
                    report.total_seen,
                    report.created_count,
                    report.new_revision_count,
                    report.error_count,
                )
                return SourceExecutionResult(
                    source=source_code,
                    run=finished,
                    report=report,
                    error=first_error if incomplete else None,
                )
        finally:
            thread_lock.release()

    def run_active_sources_once(
        self,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> list[SourceExecutionResult]:
        """Обойти по очереди все активные источники из текущих настроек БД."""
        settings = self._mon_repo.get_settings()
        self.sync_schedule(settings)
        results: list[SourceExecutionResult] = []
        for source_code in settings.sources:
            results.append(self.run_source_once(source_code, since=since, until=until, limit=limit))
        return results

    def sync_schedule(self, settings: ServiceSettingsSchema | None = None) -> None:
        """Синхронизировать интервал и часовой пояс задачи APScheduler с настройками в БД."""
        if self._scheduler is None or not self._scheduler.running:
            return
        resolved = settings or self._mon_repo.get_settings()
        if resolved.interval_seconds == self._current_interval and resolved.timezone == self._current_timezone:
            return

        tz = ZoneInfo(resolved.timezone)
        trigger = IntervalTrigger(seconds=resolved.interval_seconds, timezone=tz)
        self._scheduler.reschedule_job(self.JOB_ID, trigger=trigger)
        self._current_interval = resolved.interval_seconds
        self._current_timezone = resolved.timezone
        logger.info(
            "Расписание обновлено: интервал=%d сек, часовой пояс=%s",
            resolved.interval_seconds,
            resolved.timezone,
        )

    def start(self, *, run_immediately: bool = False) -> None:
        """Запустить фоновый APScheduler с параметрами из БД."""
        if self._scheduler is not None and self._scheduler.running:
            return

        settings = self._mon_repo.get_settings()
        tz = ZoneInfo(settings.timezone)
        scheduler = BackgroundScheduler(timezone=tz)
        scheduler.add_job(
            self.run_active_sources_once,
            trigger=IntervalTrigger(seconds=settings.interval_seconds, timezone=tz),
            id=self.JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
        scheduler.start()
        self._scheduler = scheduler
        self._current_interval = settings.interval_seconds
        self._current_timezone = settings.timezone
        logger.info(
            "Планировщик APScheduler запущен: интервал=%d сек, часовой пояс=%s, источники=%s",
            settings.interval_seconds,
            settings.timezone,
            settings.sources,
        )
        if run_immediately:
            self.run_active_sources_once()

    def stop(self, *, wait: bool = True) -> None:
        """Корректно остановить фоновый APScheduler."""
        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.shutdown(wait=wait)
        self._scheduler = None

    @property
    def is_running(self) -> bool:
        return self._scheduler is not None and self._scheduler.running
