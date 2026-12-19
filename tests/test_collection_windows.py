"""Regression tests for complete source windows (no live network)."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from radar.ingest import CbrAdapter, PravoAdapter, PublicationRepository, SourceFetchError
from radar.ingest.base import PublicationLink
from radar.ingest.schemas import FetchedPublication
from radar.monitoring import MonitoringRepository, RadarScheduler


DAY = date(2026, 12, 17)


@pytest.mark.parametrize("mode", ["ok", "count_mismatch", "duplicate", "missing_meta"])
def test_pravo_page_traversal(mode):
    requests = []

    def handler(request):
        ix = int(request.url.params["Index"])
        requests.append(ix)
        assert request.url.params["PeriodType"] == "day"
        assert request.url.params["Date"] == DAY.strftime("%d.%m.%Y")
        row = {"eoNumber": f"000120261217000{1 if mode == 'duplicate' else ix}",
               "publishDateShort": DAY.isoformat(), "complexName": "Training document"}
        payload = {"items": [row], "itemsTotalCount": 3 if mode == "count_mismatch" else 2,
                   "pagesTotalCount": 2, "currentPage": ix}
        if mode == "missing_meta":
            payload = {"items": [row]}
        return httpx.Response(200, json=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = PravoAdapter(http_client=client)
        if mode == "ok":
            assert len(adapter.discover_links(since=DAY, until=DAY)) == 2
            assert requests == [1, 2]
        else:
            with pytest.raises(SourceFetchError):
                adapter.discover_links(since=DAY, until=DAY)


def test_cbr_next_page_and_cycle():
    def handler(request):
        ix = request.url.params.get("page")
        next_link = '<a rel="next" href="?page=2">Next</a>' if ix is None or cycle[0] else ""
        return httpx.Response(200, text=f'<main><div><a href="/na/{2 if ix else 1}">Document</a></div>{next_link}</main>')

    cycle = [False]
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = CbrAdapter(http_client=client)
        assert len(adapter.discover_links()) == 2
        cycle[0] = True
        with pytest.raises(SourceFetchError, match="loop"):
            adapter.discover_links()


def test_durable_window_and_partial_failure(tmp_path):
    db = "sqlite:///" + (tmp_path / "windows.db").as_posix()
    pubs = PublicationRepository(db)
    pubs.init_db()
    mon = MonitoringRepository(engine=pubs.engine)
    mon.init_db()
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    old = today - timedelta(days=5)
    assert mon.collection_window_start("cbr", old) == old
    calls = []
    fail = [True]

    class Adapter:
        source_code = "cbr"
        source_name = "Training source"

        def discover_links(self, *, since, until, limit):
            calls.append((since, until, limit))
            return [PublicationLink(url=f"https://example.org/{i}", external_id=str(i))
                    for i in range(12)]

        def fetch_publication(self, url, *, external_id, **kwargs):
            if external_id == "11" and fail[0]:
                raise SourceFetchError("temporary error")
            return FetchedPublication(source="cbr", source_name="Training source", external_id=external_id,
                                      canonical_url=url, title="Training document", published_on=today,
                                      content_hash=external_id, extracted_text="Training text")

    def create():
        return RadarScheduler(publication_repository=pubs, monitoring_repository=mon,
                              adapter_factories={"cbr": Adapter})

    try:
        result = create().run_source_once("cbr")
        assert result.run.status == "failed" and result.report.created_count == 11
        assert calls[-1] == (old, today, None)
        assert mon.collection_window_start("cbr", today) == old
        assert mon.get_sources_status()[0].last_success is None
        fail[0] = False
        result = create().run_source_once("cbr")
        assert result.run.status == "completed"
        assert result.report.unchanged_count == 11 and result.report.created_count == 1
        assert calls[-1] == (old, today, None)
        assert mon.collection_window_start("cbr", today) == today - timedelta(days=1)
        assert pubs.count_publications() == 12
    finally:
        pubs.close()



def test_pravo_multi_day_window_uses_individual_days():
    calls = []
    yesterday = DAY - timedelta(days=1)

    def handler(request):
        day = datetime.strptime(request.url.params["Date"], "%d.%m.%Y").date().isoformat()
        assert request.url.params["PeriodType"] == "day"
        assert "PublishDateFrom" not in request.url.params
        assert "PublishDateTo" not in request.url.params
        calls.append(day)
        if day == str(yesterday):
            return httpx.Response(200, json={"items": [], "itemsTotalCount": 0,
                                             "pagesTotalCount": 0, "currentPage": 0})
        return httpx.Response(200, json={
            "items": [{"eoNumber": "0001202612170001", "publishDateShort": day,
                       "complexName": "Training document"}],
            "itemsTotalCount": 1, "pagesTotalCount": 1, "currentPage": 1,
        })

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        links = PravoAdapter(http_client=client).discover_links(since=yesterday, until=DAY)
    assert calls == [str(DAY), str(yesterday)]
    assert len(links) == 1
    assert links[0].published_on == DAY


@pytest.mark.parametrize("unordered", [False, True])
def test_pravo_ignored_date_filter_uses_ordered_boundary(unordered):
    calls = []
    newer = DAY + timedelta(days=1)
    older = DAY - timedelta(days=1)

    def handler(request):
        ix = int(request.url.params["Index"])
        calls.append(ix)
        dates = {1: [newer, DAY], 2: [DAY, older]}[ix]
        if unordered and ix == 2:
            dates = [newer, older]
        items = [{"eoNumber": f"000120261217{ix:02d}{i:02d}", "publishDateShort": d.isoformat(),
                  "complexName": "Training document"} for i, d in enumerate(dates)]
        return httpx.Response(200, json={"items": items, "itemsTotalCount": 1751111,
                                         "pagesTotalCount": 17512, "currentPage": ix})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        adapter = PravoAdapter(http_client=client)
        if unordered:
            with pytest.raises(SourceFetchError, match="not sorted"):
                adapter.discover_links(since=DAY, until=DAY)
        else:
            links = adapter.discover_links(since=DAY, until=DAY)
            assert calls == [1, 2]
            assert len(links) == 2 and all(link.published_on == DAY for link in links)
