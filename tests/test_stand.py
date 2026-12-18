from datetime import date
import json

import httpx
import pytest

from radar.ingest import stand, stand_pravo as pravo
from radar.ingest.base import SourceFetchError
from radar.ingest.cbr import CbrAdapter

DAY = date(2026, 12, 16)
IDS = ("0001202612160001", "0001202612160002")


def row(n):
    return {"eoNumber": n, "publishDateShort": f"{DAY}T00:00:00",
            "title": "Приказ<br/>О тестировании", "documentDate": "2026-12-01T00:00:00"}


def handler(req):
    if req.url.host == "www.cbr.ru":
        return httpx.Response(503)
    if req.url.path == "/api/Documents":
        page = int(req.url.params["Index"])
        assert req.url.params["Date"] == str(DAY)
        return httpx.Response(200, json={"items": [row(IDS[page - 1])],
                              "itemsTotalCount": 2, "pagesTotalCount": 2, "currentPage": page})
    if req.url.path == "/api/Document":
        return httpx.Response(200, json=row(req.url.params["eoNumber"]))
    if req.url.path == "/file/pdf":
        return httpx.Response(200, content=b"%PDF-1.7 test " + req.url.params["eoNumber"].encode())
    raise AssertionError(str(req.url))


def test_two_source_retry_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(pravo, "extract_text_from_pdf", lambda b: b.decode())
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        factories = (lambda: CbrAdapter(http_client=client),
                     lambda: pravo.PravoAdapter(http_client=client))
        first = stand.collect_day(DAY, tmp_path, factories)
        retry = stand.collect_day(DAY, tmp_path, factories)
    cbr, legal = first["sources"]
    assert cbr["status"] == "unavailable"
    assert legal["report"]["created_count"] == 2
    assert retry["sources"][1]["report"]["unchanged_count"] == 2
    notices = list((tmp_path / "journal").glob("*.json"))
    assert len(notices) == 2
    assert not any(json.loads(x.read_text("utf-8"))["coverage_verified"] for x in notices)
    assert len(list((tmp_path / "originals").rglob("*.pdf"))) == 2


@pytest.mark.parametrize("defect", ["missing", "duplicate", "wrong_date", "bad_json", "redirect"])
def test_refuses_to_report_incomplete_listing_as_empty(defect):
    def corrupt(req):
        if defect == "bad_json":
            return httpx.Response(200, content=b"<html>Unavailable</html>")
        if defect == "redirect":
            return httpx.Response(302, headers={"location": "https://example.com/"})
        page = int(req.url.params["Index"])
        item = row(IDS[0 if defect == "duplicate" else page-1])
        if defect == "wrong_date":
            item["publishDateShort"] = "2026-12-01T00:00:00"
        return httpx.Response(200, json={"items": [item],
                              "itemsTotalCount": 3 if defect == "missing" else 2,
                              "pagesTotalCount": 2, "currentPage": page})
    with httpx.Client(transport=httpx.MockTransport(corrupt)) as client:
        with pytest.raises(SourceFetchError):
            pravo.PravoAdapter(http_client=client).discover_links(since=DAY, until=DAY)


def test_only_explicit_empty_is_collected():
    def empty(_req):
        return httpx.Response(200, json={"items": [], "itemsTotalCount": 0,
                                          "pagesTotalCount": 0, "currentPage": 1})
    with httpx.Client(transport=httpx.MockTransport(empty)) as client:
        assert pravo.PravoAdapter(http_client=client).discover_links(since=DAY, until=DAY) == []


def test_source_url_is_checked_before_network():
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = pravo.PravoAdapter(http_client=client)
        for url in (f"https://example.org/document/{IDS[0]}",
                    f"https://u@publication.pravo.gov.ru/document/{IDS[0]}",
                    "https://publication.pravo.gov.ru/file/pdf"):
            with pytest.raises(SourceFetchError, match="Expected"):
                adapter.fetch_publication(url)


def test_missing_text_or_extra_archive_is_review(monkeypatch):
    def extra(req):
        if req.url.path == "/api/Document":
            return httpx.Response(200, json={**row(IDS[0]), "zipFileLength": 10})
        return handler(req)
    monkeypatch.setattr(pravo, "extract_text_from_pdf", lambda _b: "valid text")
    with httpx.Client(transport=httpx.MockTransport(extra)) as client:
        result = pravo.PravoAdapter(http_client=client).fetch_publication(
            f"https://publication.pravo.gov.ru/Document/View/{IDS[0]}")
        assert result.extraction_status == "needs_review"
        assert result.published_on == DAY
        assert "ZIP" in result.extraction_error

def test_seven_day_inventory_passes_only_with_on_time_both_sources():
    from datetime import UTC, datetime, timedelta
    from radar.ingest.stand_audit import reconcile
    start = DAY
    release = "a" * 64
    days = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    inv = {"first_day_moscow": days[0], "collection_code_sha256": release,
           "days": {day: {"cbr": ["cbr-1"], "pravo": []} for day in days}}
    runs = []
    for i, day in enumerate(days):
        stamp = datetime(2026, 12, 16, 23, tzinfo=UTC) + timedelta(days=i)
        cbr_items = [{"external_id": "cbr-1", "outcome": "created"}]
        runs.append({"day_moscow": day, "collection_code_sha256": release,
                     "started_at": stamp.isoformat(), "finished_at": stamp.isoformat(),
                     "sources": [{"source": "cbr", "status": "collected", "report": {"items": cbr_items}},
                                 {"source": "pravo", "status": "collected", "report": {"items": []}}]})
    assert reconcile(inv, runs)["collection_gate_passed"]
    assert not reconcile(inv, runs[:-1])["collection_gate_passed"]
    runs[-1]["started_at"] = "2026-12-24T03:00:00+00:00"
    runs[-1]["finished_at"] = runs[-1]["started_at"]
    assert not reconcile(inv, runs)["collection_gate_passed"]
    runs[0]["sources"][0]["report"]["items"] *= 2
    assert reconcile(inv, runs)["checks"][0]["attempts"][0]["duplicates"] == ["cbr-1"]
