"""Запуск автономного планировщика сбора публикаций (APScheduler).

Примеры запуска:
    python -m radar.scheduler --once --limit 5
    python -m radar.scheduler --run-immediately
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path

from radar.ingest.cbr import DEFAULT_CBR_SECTION_URL, CbrAdapter
from radar.ingest.pravo import DEFAULT_PRAVO_LIST_URL, PravoAdapter
from radar.ingest.storage import FileArtifactStore, PublicationRepository
from radar.monitoring.scheduler import RadarScheduler
from radar.monitoring.storage import MonitoringRepository


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m radar.scheduler",
        description="Фоновый планировщик сбора публикаций ЦБ РФ и pravo.gov.ru (APScheduler).",
    )
    parser.add_argument(
        "--db-url",
        default=os.getenv("DATABASE_URL", "sqlite:///data/local/reg_radar.db"),
        help="SQLAlchemy URL базы данных (PostgreSQL или SQLite).",
    )
    parser.add_argument(
        "--raw-dir",
        default=os.getenv("RADAR_RAW_DIR", "data/local/raw"),
        help="Папка для сохранения оригиналов (HTML/PDF).",
    )
    parser.add_argument(
        "--lock-dir",
        default=os.getenv("RADAR_LOCK_DIR", "data/local/locks"),
        help="Папка для межпроцессных блокировок планировщика.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Ограниченный диагностический обход; без параметра собирается полное окно.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Выполнить один цикл обхода активных источников и завершиться.",
    )
    parser.add_argument(
        "--run-immediately",
        action="store_true",
        help="Выполнить первый обход сразу при старте планировщика, не дожидаясь первого интервала.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    args = _build_parser().parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        raise SystemExit("--limit must be positive")
    timeout = float(os.getenv("PARSER_TIMEOUT", "30"))
    ca_bundle_raw = os.getenv("CBR_CA_BUNDLE", "").strip()
    ca_bundle: str | bool = ca_bundle_raw if ca_bundle_raw else True

    pub_repo = PublicationRepository(args.db_url)
    pub_repo.init_db()
    mon_repo = MonitoringRepository(engine=pub_repo.engine)
    mon_repo.init_db()
    artifact_store = FileArtifactStore(args.raw_dir)

    scheduler = RadarScheduler(
        publication_repository=pub_repo,
        monitoring_repository=mon_repo,
        adapter_factories={
            "cbr": lambda: CbrAdapter(
                section_url=os.getenv("CBR_SECTION_URL", DEFAULT_CBR_SECTION_URL),
                timeout_seconds=timeout,
                ca_bundle=ca_bundle,
            ),
            "pravo": lambda: PravoAdapter(
                section_url=os.getenv("PRAVO_LIST_URL", DEFAULT_PRAVO_LIST_URL),
                timeout_seconds=timeout,
                ca_bundle=ca_bundle,
            ),
        },
        artifact_store=artifact_store,
        lock_dir=Path(args.lock_dir),
        limit_per_source=args.limit,
    )

    if args.once:
        try:
            results = scheduler.run_active_sources_once(limit=args.limit)
            return 0 if results and all(not r.error and not r.skipped_due_to_lock for r in results) else 1
        finally:
            pub_repo.close()

    stop_requested = False

    def _handle_stop(_signum: int, _frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    scheduler.start(run_immediately=args.run_immediately)
    try:
        while not stop_requested:
            time.sleep(1.0)
            # Периодически подхватываем изменения интервала/часового пояса из БД (PATCH /settings)
            scheduler.sync_schedule()
    finally:
        scheduler.stop(wait=True)
        pub_repo.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
