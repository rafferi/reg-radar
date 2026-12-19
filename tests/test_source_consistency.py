"""Проверка публичного источника без сетевого доступа и без изменения рабочей БД."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from threading import Barrier

import httpx
import pytest

from radar.ingest.base import SourceFetchError
from radar.ingest.cbr import CbrAdapter, parse_cbr_listing_html, parse_cbr_rss
from radar.ingest.parser import compute_content_hash
from radar.ingest.schemas import FetchedPublication, RawAttachment
from radar.ingest.storage import FileArtifactStore, PublicationRepository

QUOTE = "Сведения о выпуске карт."
BASE = "https://www.cbr.ru"
DATE = date(2026, 12, 2)


def test_bad_neighbour_href_does_not_hide_valid_publication_or_its_date():
    links = parse_cbr_listing_html(
        '<li>02.12.2026 <a href="/na/111">Публикация</a><a href="https://[bad/file.pdf">Файл</a></li>',
        base_url=BASE,
    )
    assert [(link.url, link.published_on) for link in links] == [(BASE + "/na/111", DATE)]


def test_separate_sqlite_writers_share_one_revision_and_keep_every_attachment(tmp_path):
    url = "sqlite:///" + (tmp_path / "shared.db").as_posix()
    store = FileArtifactStore(tmp_path / "raw")
    doc = FetchedPublication(
        source="cbr",
        source_name="Банк России",
        title="Заголовок",
        external_id="parallel",
        canonical_url=BASE + "/na/111",
        extracted_text=QUOTE,
        content_hash=compute_content_hash(QUOTE),
        attachments=tuple(
            RawAttachment(url=f"{BASE}/{i}.pdf", filename=name, content=bytes([i]))
            for i, name in enumerate(("Doc.pdf", "Doc_3.pdf", "doc.pdf", "Doc.PDF"))
        ),
    )
    barrier = Barrier(2)

    def save(repo):
        barrier.wait(timeout=10)
        return repo.save_fetched_publication(doc, artifact_store=store)

    with closing(PublicationRepository(url)) as first, closing(PublicationRepository(url)) as second:
        first.init_db()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, (first, second)))
        assert {result.outcome for result, _ in results} == {"created", "unchanged"}
        assert first.count_revisions() == 1
        paths = results[0][1].latest_revision.attachment_paths
        assert len(set(map(str.casefold, paths))) == 4
        assert [(store.root_dir / path).read_bytes() for path in paths] == [
            a.content for a in doc.attachments
        ]


def test_redirect_must_be_checked_before_request():
    calls = []

    def get(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://outside.example/file.pdf"})

    with httpx.Client(transport=httpx.MockTransport(get), follow_redirects=True) as http:
        with pytest.raises(SourceFetchError):
            CbrAdapter(http_client=http).fetch_publication(BASE + "/na/10")
    assert calls == ["www.cbr.ru"]


@pytest.mark.parametrize(
    "other",
    [
        "https://cbr.ru.example/na/100",
        "https://outside.example/na/100",
        "https://user@www.cbr.ru/na/100",
        "https://cbr.ru:8443/na/100",
    ],
)
def test_listing_and_rss_ignore_external_links(other):
    links = parse_cbr_listing_html(f'<li><a href="{other}">Файл</a></li>', base_url=BASE)
    rss = parse_cbr_rss(f"<rss><item><link>{other}</link></item></rss>", base_url=BASE)
    assert links == rss == []


def test_corrected_date_keeps_one_revision(tmp_path):
    doc = FetchedPublication(
        source="cbr",
        source_name="Банк России",
        title="Акт",
        external_id="a",
        canonical_url=BASE + "/na/145",
        extracted_text=QUOTE,
        content_hash=compute_content_hash(QUOTE),
    )
    with closing(PublicationRepository()) as repo:
        repo.init_db()
        repo.save_fetched_publication(doc)
        result, saved = repo.save_fetched_publication(doc.model_copy(update={"published_on": DATE}))
        assert result.outcome == "unchanged" and repo.count_revisions() == 1
        assert saved.latest_revision.published_on == DATE


def test_page_header_wins_over_date_in_law():
    html = '<main><h1>Акт от 01.01.2020</h1><time itemprop="datePublished" datetime="2026-12-02">02.12.2026</time></main>'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, html=html))) as http:
        doc = CbrAdapter(http_client=http).fetch_publication(BASE + "/na/111")
    assert doc.published_on == DATE
