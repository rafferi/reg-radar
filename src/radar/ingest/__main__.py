"""CLI для ручного запуска сбора публикаций Банка России и проверки приёмки (Issue #3).

Примеры запуска:
    python -m radar.ingest --url https://www.cbr.ru/Crosscut/LawActs/File/12345
    python -m radar.ingest --limit 5 --db-url sqlite:///data/local/reg_radar.db
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from radar.core.config import Settings
from radar.core.logging import configure_logging, operation
from radar.ingest.cbr import DEFAULT_CBR_SECTION_URL, CbrAdapter
from radar.ingest.service import IngestService
from radar.ingest.storage import FileArtifactStore, PublicationRepository


def _build_parser(settings: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m radar.ingest",
        description="Сбор публикаций Банка России (cbr.ru) и сохранение редакций в БД.",
    )
    parser.add_argument(
        "--url",
        help="Загрузить одну конкретную ссылку на публикацию вместо обхода всего раздела.",
    )
    parser.add_argument(
        "--section-url",
        default=DEFAULT_CBR_SECTION_URL,
        help=f"URL раздела Банка России (по умолчанию: {DEFAULT_CBR_SECTION_URL}).",
    )
    parser.add_argument(
        "--since",
        type=date.fromisoformat,
        default=None,
        help="Фильтр: минимальная дата публикации (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--until",
        type=date.fromisoformat,
        default=None,
        help="Фильтр: максимальная дата публикации (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Максимальное число публикаций за один обход раздела (по умолчанию: 5).",
    )
    parser.add_argument(
        "--db-url",
        default=settings.database_url.get_secret_value(),
        help="SQLAlchemy URL базы данных (PostgreSQL или SQLite).",
    )
    parser.add_argument(
        "--raw-dir",
        default=str(settings.radar_raw_dir or settings.radar_data_dir / "raw"),
        help="Папка для сохранения оригиналов (HTML/PDF).",
    )
    parser.add_argument(
        "--ca-bundle",
        default=settings.cbr_ca_bundle or None,
        help="Путь к сертификату CA (например, корневому сертификату Минцифры РФ).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    settings = Settings()
    args = _build_parser(settings).parse_args(argv)
    configure_logging(settings)
    with operation("ingest"):
        return _run(args, settings)


def _run(args: argparse.Namespace, settings: Settings) -> int:
    ca_bundle: str | bool = args.ca_bundle if args.ca_bundle else True

    repository = PublicationRepository(args.db_url)
    repository.init_db()
    artifact_store = FileArtifactStore(args.raw_dir)

    try:
        with CbrAdapter(section_url=args.section_url, ca_bundle=ca_bundle, timeout_seconds=settings.parser_timeout) as adapter:
            service = IngestService(
                adapter=adapter,
                repository=repository,
                artifact_store=artifact_store,
            )
            if args.url:
                item_result, record = service.ingest_url(args.url)
                payload = {
                    "result": item_result.model_dump(mode="json"),
                    "publications_total": repository.count_publications(),
                    "revisions_for_publication": len(record.revisions),
                    "publication": record.model_dump(mode="json"),
                }
            else:
                report = service.run_section(
                    since=args.since,
                    until=args.until,
                    limit=args.limit,
                )
                payload = {
                    "report": report.model_dump(mode="json"),
                    "publications_total": repository.count_publications(),
                    "revisions_total": repository.count_revisions(),
                }
    finally:
        repository.close()

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
