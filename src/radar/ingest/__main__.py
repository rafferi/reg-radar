"""CLI для ручного запуска сбора публикаций (ЦБ РФ и pravo.gov.ru) и экспорта для AI-анализа.

Примеры запуска:
    python -m radar.ingest --source cbr --limit 5
    python -m radar.ingest --source pravo --limit 5
    python -m radar.ingest --source cbr --url https://www.cbr.ru/press/event/?id=33021
    python -m radar.ingest --source cbr --limit 5 --export-analysis-json data/local/cbr_samples.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from radar.core.config import Settings
from radar.core.logging import configure_logging, operation
from radar.ingest.base import SourceAdapter
from radar.ingest.cbr import DEFAULT_CBR_SECTION_URL, CbrAdapter
from radar.ingest.pravo import DEFAULT_PRAVO_LIST_URL, PravoAdapter
from radar.ingest.schemas import PublicationRecord
from radar.ingest.service import IngestService
from radar.ingest.storage import FileArtifactStore, PublicationRepository


def publication_to_analysis_input_dict(record: PublicationRecord) -> dict[str, Any]:
    """Преобразовать сохранённую публикацию в словарь, совместимый с `radar.analysis.PublicationInput`."""
    rev = record.latest_revision
    if rev is None:
        raise ValueError(f"У публикации {record.external_id} нет ни одной редакции")
    return {
        "publication_id": record.external_id,
        "revision": rev.revision,
        "title": rev.title,
        "source": record.source_name,
        "source_url": record.canonical_url,
        "published_on": rev.published_on.isoformat() if rev.published_on else None,
        "text": rev.extracted_text,
        "extraction_status": rev.extraction_status,
        "extraction_error": rev.extraction_error,
        "content_hash": rev.content_hash,
    }


def _build_parser(settings: Settings) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m radar.ingest",
        description="Сбор публикаций Банка России (cbr.ru) и pravo.gov.ru с сохранением редакций в БД.",
    )
    parser.add_argument(
        "--source",
        choices=("cbr", "pravo"),
        default="cbr",
        help="Источник для сбора: 'cbr' (Банк России) или 'pravo' (pravo.gov.ru). По умолчанию: cbr.",
    )
    parser.add_argument(
        "--url",
        help="Загрузить одну конкретную ссылку на публикацию вместо обхода всего раздела.",
    )
    parser.add_argument(
        "--section-url",
        default=None,
        help="URL раздела источника (если не задан, используется стандартный для выбранного --source).",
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
    parser.add_argument(
        "--export-analysis-json",
        type=Path,
        default=None,
        help="Сохранить собранные публикации в JSON-файл формата `PublicationInput` для модуля анализа.",
    )
    return parser


def _create_adapter(
    *,
    source: str,
    section_url: str | None,
    ca_bundle: str | bool,
    timeout_seconds: float,
) -> SourceAdapter:
    if source == "pravo":
        return PravoAdapter(
            section_url=section_url or os.getenv("PRAVO_LIST_URL", DEFAULT_PRAVO_LIST_URL),
            ca_bundle=ca_bundle,
            timeout_seconds=timeout_seconds,
        )
    return CbrAdapter(
        section_url=section_url or os.getenv("CBR_SECTION_URL", DEFAULT_CBR_SECTION_URL),
        ca_bundle=ca_bundle,
        timeout_seconds=timeout_seconds,
    )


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
    adapter = _create_adapter(
        source=args.source,
        section_url=args.section_url,
        ca_bundle=ca_bundle,
        timeout_seconds=settings.parser_timeout,
    )

    try:
        service = IngestService(
            adapter=adapter,
            repository=repository,
            artifact_store=artifact_store,
        )
        if args.url:
            item_result, record = service.ingest_url(args.url)
            payload: dict[str, Any] = {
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

        if args.export_analysis_json is not None:
            records = repository.list_publications(source=args.source)
            exported = [publication_to_analysis_input_dict(rec) for rec in records if rec.latest_revision is not None]
            args.export_analysis_json.parent.mkdir(parents=True, exist_ok=True)
            args.export_analysis_json.write_text(
                json.dumps(exported, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            payload["exported_analysis_samples"] = len(exported)
            payload["export_path"] = str(args.export_analysis_json)
    finally:
        close_fn = getattr(adapter, "close", None)
        if callable(close_fn):
            close_fn()
        repository.close()

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
