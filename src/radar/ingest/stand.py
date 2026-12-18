"""Isolated daily collection of both public sources; no LLM or service credentials."""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from radar.ingest.base import SourceFetchError
from radar.ingest.cbr import CbrAdapter
from radar.ingest.service import IngestService
from radar.ingest.stand_pravo import PravoAdapter
from radar.ingest.storage import FileArtifactStore, PublicationRepository

_MOSCOW = timezone(timedelta(hours=3))


def _release() -> str:
    digest = hashlib.sha256()
    root = Path(__file__).resolve().parent
    for path in sorted(root.glob("*.py")):
        digest.update(path.name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class CbrStandAdapter(CbrAdapter):
    def discover_links(self, *, since=None, until=None, limit=None):
        pages = super().discover_links()
        if not pages:
            raise SourceFetchError("CBR section yielded no recognizable publication links")
        result = [item for item in pages if item.published_on is None or (
            (since is None or item.published_on >= since)
            and (until is None or item.published_on <= until))]
        return result[:limit]


def collect_day(day: date, out: Path, factories=(CbrStandAdapter, PravoAdapter)) -> dict:
    started = datetime.now(UTC)
    release = _release()
    out.mkdir(exist_ok=True)
    journal = out / "journal"
    journal.mkdir(exist_ok=True)
    repo = PublicationRepository("sqlite:///" + (out / "collection.sqlite3").as_posix())
    summaries = []
    try:
        repo.init_db()
        for factory in factories:
            with ExitStack() as stack:
                adapter = stack.enter_context(factory())
                service = IngestService(adapter=adapter, repository=repo,
                                        artifact_store=FileArtifactStore(out / "originals"))
                try:
                    report = service.run_section(since=day, until=day)
                except SourceFetchError as exc:
                    summaries.append({"source": adapter.source_code, "status": "unavailable",
                                      "error": str(exc)})
                    continue
                summaries.append({"source": adapter.source_code,
                                  "status": "partial" if report.error_count else "collected",
                                  "report": report.model_dump(mode="json")})
    finally:
        repo.close()
    record = {"version": 1, "collection_code_sha256": release, "day_moscow": day.isoformat(),
              "started_at": started.isoformat(), "finished_at": datetime.now(UTC).isoformat(),
              "coverage_verified": False, "sources": summaries}
    # Atomic publication of each run; retry creates a new record and retains failures.
    dest = journal / f"{day.isoformat()}-{started:%Y%m%dT%H%M%S}-{uuid4().hex}.json"
    temporary = dest.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.rename(dest)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--day", type=date.fromisoformat)
    args = parser.parse_args()
    data = Path("data/local").resolve()
    out = Path(args.out).resolve()
    if out.parent != data or not out.name.startswith("collection-stand-"):
        parser.error("--out must be a direct data/local/collection-stand-* directory")
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in
           (out, out / "journal", out / "originals", out / "collection.sqlite3")):
        parser.error("stand directories and database must not use links")
    today = datetime.now(_MOSCOW).date()
    day = args.day or today - timedelta(days=1)
    if day >= today:
        parser.error("only completed Moscow calendar days may be observed")
    result = collect_day(day, out)
    print(json.dumps(result, ensure_ascii=True))
    return 0 if all(x["status"] == "collected" for x in result["sources"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
