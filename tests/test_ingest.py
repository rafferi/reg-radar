"""Тесты модуля сбора публикаций, парсинга и истории редакций (Issue #3)."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from radar.ingest import (
    CbrAdapter,
    FileArtifactStore,
    IngestService,
    PdfExtractionError,
    PublicationRepository,
    SourceFetchError,
    build_cbr_external_id,
    canonicalize_url,
    compute_content_hash,
    extract_official_publication_date,
    extract_text_from_html,
    extract_text_from_pdf,
    extract_title_from_html,
    parse_cbr_listing_html,
    parse_cbr_rss,
    parse_publication_date,
)


def _make_pdf_with_text(text: str) -> bytes:
    """Сгенерировать минимальный валидный PDF с текстовым слоем (ASCII/латиница для стандартного шрифта Helvetica)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]

    buf = BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)

    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for offset in offsets:
        buf.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return buf.getvalue()


def _make_blank_pdf() -> bytes:
    """Сгенерировать валидный PDF без текстового слоя (имитация скана)."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Тесты парсера, нормализации и дат
# ---------------------------------------------------------------------------


def test_canonicalize_url_normalizes_noise() -> None:
    url1 = "HTTPS://WWW.CBR.RU:443/na/12345/?b=2&utm_source=tg&a=1#section"
    url2 = "https://www.cbr.ru/na/12345?a=1&b=2"
    assert canonicalize_url(url1) == url2


def test_parse_publication_date_formats() -> None:
    assert parse_publication_date("Опубликовано 02.12.2026") == date(2026, 12, 2)
    assert parse_publication_date("2026-12-01") == date(2026, 12, 1)
    assert parse_publication_date("Дата: 1 декабря 2026 года") == date(2026, 12, 1)
    assert parse_publication_date("Tue, 01 Dec 2026 10:00:00 +0300") == date(2026, 12, 1)
    assert parse_publication_date("нет даты") is None


def test_extract_text_and_title_from_html() -> None:
    html = """
    <html>
      <head>
        <title>Заголовок вкладки</title>
        <style>.hidden { display: none; }</style>
      </head>
      <body>
        <nav>Меню сайта</nav>
        <main>
          <h1>Указание Банка России № 6900-У</h1>
          <p>В форму ежемесячного отчёта добавляется поле «Вид операции».</p>
          <script>console.log("ignore me");</script>
        </main>
        <footer>Подвал</footer>
      </body>
    </html>
    """
    assert extract_title_from_html(html) == "Указание Банка России № 6900-У"
    text = extract_text_from_html(html)
    assert "Указание Банка России № 6900-У" in text
    assert "поле «Вид операции»" in text
    assert "Меню сайта" not in text
    assert "ignore me" not in text
    assert "Подвал" not in text


def test_compute_content_hash_is_stable_across_line_endings() -> None:
    assert compute_content_hash("Строка 1\r\n  Строка 2  ") == compute_content_hash("Строка 1\nСтрока 2")


def test_extract_text_from_pdf_valid_and_unreadable() -> None:
    pdf_bytes = _make_pdf_with_text("Bank of Russia Regulation 6900-U")
    assert "Regulation 6900-U" in extract_text_from_pdf(pdf_bytes)

    with pytest.raises(PdfExtractionError, match="текстового слоя"):
        extract_text_from_pdf(_make_blank_pdf())

    with pytest.raises(PdfExtractionError):
        extract_text_from_pdf(b"not a valid pdf")


# ---------------------------------------------------------------------------
# Тесты разбора раздела ЦБ (HTML и RSS)
# ---------------------------------------------------------------------------


def test_parse_cbr_listing_html_and_rss() -> None:
    listing_html = """
    <html><body>
      <table>
        <tr>
          <td>02.12.2026</td>
          <td><a href="/na/6900/">Указание № 6900-У об отчётности</a></td>
        </tr>
        <tr>
          <td>01.12.2026</td>
          <td><a href="/Crosscut/LawActs/File/90538">Положение № 845-П (PDF)</a></td>
        </tr>
        <tr>
          <td>01.12.2026</td>
          <td><a href="/about/">О Банке России</a></td>
        </tr>
      </table>
    </body></html>
    """
    links = parse_cbr_listing_html(listing_html, base_url="https://www.cbr.ru/analytics/na_vr/")
    assert len(links) == 2
    assert links[0].url == "https://www.cbr.ru/na/6900"
    assert links[0].external_id == "cbr-na-6900"
    assert links[0].published_on == date(2026, 12, 2)
    assert links[1].url == "https://www.cbr.ru/Crosscut/LawActs/File/90538"
    assert links[1].external_id == "cbr-lawact-90538"

    rss_xml = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Информационное письмо ЦБ РФ</title>
        <link>https://www.cbr.ru/na/7001/</link>
        <pubDate>Tue, 01 Dec 2026 12:00:00 +0300</pubDate>
      </item>
    </channel></rss>
    """
    rss_links = parse_cbr_rss(rss_xml, base_url="https://www.cbr.ru/rss/RssNews")
    assert len(rss_links) == 1
    assert rss_links[0].external_id == "cbr-na-7001"
    assert rss_links[0].published_on == date(2026, 12, 1)


def test_build_cbr_external_id_is_deterministic_and_typed() -> None:
    assert build_cbr_external_id("https://www.cbr.ru/Crosscut/LawActs/File/12345") == "cbr-lawact-12345"
    assert build_cbr_external_id("https://www.cbr.ru/na/12345") == "cbr-na-12345"
    assert build_cbr_external_id("https://www.cbr.ru/Queries/UniDbQuery/File/90134/8644") == "cbr-unidb-90134-8644"
    id_a = build_cbr_external_id("https://www.cbr.ru/custom/doc")
    id_b = build_cbr_external_id("https://www.cbr.ru/custom/doc")
    assert id_a == id_b
    assert id_a.startswith("cbr-url-")


# ---------------------------------------------------------------------------
# Главный сценарий приёмки из specs/03-ingest.md и YouGile REG-148
# ---------------------------------------------------------------------------


def test_acceptance_load_twice_then_update_text_produces_one_pub_two_revisions(tmp_path: Path) -> None:
    """Приёмка Issue #3:
    1) Загрузить ссылку впервые -> 1 публикация, 1 редакция.
    2) Загрузить ту же ссылку повторно без изменений -> 1 публикация, 1 редакция (без дубля).
    3) Изменить текст по той же ссылке и загрузить снова -> 1 публикация, 2 редакции.
    """
    doc_url = "https://www.cbr.ru/na/6900"
    pdf_url = "https://www.cbr.ru/Crosscut/LawActs/File/69001"

    state = {
        "html": """
        <html><body><main>
          <h1>Указание Банка России № 6900-У</h1>
          <p>Дата опубликования: 02.12.2026</p>
          <p>Первая редакция: добавляется поле «Вид операции».</p>
          <a href="/Crosscut/LawActs/File/69001">Скачать PDF</a>
        </main></body></html>
        """,
        "pdf": _make_pdf_with_text("Attachment text version 1"),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == doc_url:
            return httpx.Response(200, text=state["html"], headers={"content-type": "text/html; charset=utf-8"})
        if url == pdf_url:
            return httpx.Response(200, content=state["pdf"], headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    db_path = tmp_path / "radar.db"
    raw_dir = tmp_path / "raw"

    repo = PublicationRepository(f"sqlite:///{db_path.as_posix()}")
    repo.init_db()
    artifacts = FileArtifactStore(raw_dir)

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            # Шаг 1: Первая загрузка
            res1, pub1 = service.ingest_url(doc_url)
            assert res1.outcome == "created"
            assert res1.revision == 1
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            assert pub1.external_id == "cbr-na-6900"
            assert pub1.latest_revision is not None
            assert pub1.latest_revision.published_on == date(2026, 12, 2)
            assert "Первая редакция" in pub1.latest_revision.extracted_text
            assert "Attachment text version 1" in pub1.latest_revision.extracted_text
            assert pub1.latest_revision.original_path is not None
            assert (raw_dir / pub1.latest_revision.original_path).exists()
            assert len(pub1.latest_revision.attachment_paths) == 1
            assert (raw_dir / pub1.latest_revision.attachment_paths[0]).exists()

            # Шаг 2: Повторная загрузка той же ссылки (даже с шумом в URL)
            res2, pub2 = service.ingest_url(doc_url + "/?utm_source=test#top")
            assert res2.outcome == "unchanged"
            assert res2.revision == 1
            assert res2.publication_id == res1.publication_id
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            assert len(pub2.revisions) == 1

            # Шаг 3: Текст по той же ссылке изменился -> создаётся 2-я редакция
            state["html"] = """
            <html><body><main>
              <h1>Указание Банка России № 6900-У (обновлённое)</h1>
              <p>Дата опубликования: 02.12.2026</p>
              <p>Вторая редакция: добавляются поля «Вид операции» и «Код валюты».</p>
              <a href="/Crosscut/LawActs/File/69001">Скачать PDF</a>
            </main></body></html>
            """
            res3, _pub3 = service.ingest_url(doc_url)
            assert res3.outcome == "new_revision"
            assert res3.revision == 2
            assert res3.publication_id == res1.publication_id

            # Итоговая сверка: ровно 1 публикация и 2 редакции с разными хешами и оригиналами
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 2
            stored = repo.get_by_external_id("cbr", "cbr-na-6900")
            assert stored is not None
            assert len(stored.revisions) == 2
            assert stored.revisions[0].revision == 1
            assert stored.revisions[1].revision == 2
            assert stored.revisions[0].content_hash != stored.revisions[1].content_hash
            assert "Первая редакция" in stored.revisions[0].extracted_text
            assert "Вторая редакция" in stored.revisions[1].extracted_text
            assert stored.revisions[0].original_path != stored.revisions[1].original_path
            assert stored.revisions[1].original_path is not None
            assert (raw_dir / stored.revisions[1].original_path).exists()
    finally:
        repo.close()


def test_section_crawl_handles_partial_failure_and_unreadable_pdf(tmp_path: Path) -> None:
    """Обход раздела:
    - валидная HTML-публикация сохраняется со статусом 'ok';
    - нечитаемый PDF без текстового слоя сохраняется с оригиналом и статусом 'needs_review';
    - сбойная ссылка (HTTP 500) фиксируется в отчёте и не роняет весь обход;
    - повторный обход не создаёт дубликатов.
    """
    section_url = "https://www.cbr.ru/queries/rsddoc/lka"
    listing_html = """
    <html><body>
      <ul>
        <li>02.12.2026 <a href="/na/101">Акт 101</a></li>
        <li>02.12.2026 <a href="/Crosscut/LawActs/File/202">Скан PDF 202</a></li>
        <li>02.12.2026 <a href="/na/303">Сбойный акт 303</a></li>
      </ul>
    </body></html>
    """
    blank_pdf = _make_blank_pdf()

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == section_url:
            return httpx.Response(200, text=listing_html, headers={"content-type": "text/html"})
        if url == "https://www.cbr.ru/na/101":
            return httpx.Response(
                200,
                text="<html><body><main><h1>Акт 101</h1><p>Текст акта 101.</p></main></body></html>",
                headers={"content-type": "text/html"},
            )
        if url == "https://www.cbr.ru/Crosscut/LawActs/File/202":
            return httpx.Response(200, content=blank_pdf, headers={"content-type": "application/pdf"})
        if url == "https://www.cbr.ru/na/303":
            return httpx.Response(500, text="Internal Server Error")
        return httpx.Response(404)

    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(tmp_path / "raw")

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(section_url=section_url, http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            report1 = service.run_section()
            assert report1.total_seen == 3
            assert report1.created_count == 2
            assert report1.error_count == 1
            assert repo.count_publications() == 2
            assert repo.count_revisions() == 2

            scan_pub = repo.get_by_external_id("cbr", "cbr-lawact-202")
            assert scan_pub is not None
            assert scan_pub.latest_revision is not None
            assert scan_pub.latest_revision.extraction_status == "needs_review"
            assert scan_pub.latest_revision.extraction_error is not None
            assert scan_pub.latest_revision.original_path is not None
            assert (tmp_path / "raw" / scan_pub.latest_revision.original_path).exists()

            # Повторный обход раздела: валидные документы не дублируются
            report2 = service.run_section()
            assert report2.created_count == 0
            assert report2.unchanged_count == 2
            assert report2.error_count == 1
            assert repo.count_publications() == 2
            assert repo.count_revisions() == 2
    finally:
        repo.close()


# ---------------------------------------------------------------------------
# Регрессионные тесты по замечаниям ревью PR #21
# ---------------------------------------------------------------------------


def test_official_na_vr_unidb_query_links_are_discovered_and_ingested(tmp_path: Path) -> None:
    """Ссылки вида /Queries/UniDbQuery/File/... из раздела cbr.ru/analytics/na_vr/ распознаются и сохраняются."""
    section_url = "https://www.cbr.ru/analytics/na_vr/"
    doc_url = "https://www.cbr.ru/Queries/UniDbQuery/File/90134/8644"
    listing_html = """
    <html><body>
      <div class="table-wrapper">
        <table>
          <tr>
            <td>03.12.2026</td>
            <td><a href="/Queries/UniDbQuery/File/90134/8644">Указание Банка России № 6950-У</a></td>
          </tr>
        </table>
      </div>
    </body></html>
    """
    pdf_bytes = _make_pdf_with_text("Official CBR UniDbQuery Act 6950-U")

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == canonicalize_url(section_url):
            return httpx.Response(200, text=listing_html, headers={"content-type": "text/html; charset=utf-8"})
        if url == doc_url:
            return httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(tmp_path / "raw")

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(section_url=section_url, http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            report = service.run_section()
            assert report.total_seen == 1
            assert report.created_count == 1
            assert report.error_count == 0
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1

            stored = repo.get_by_external_id("cbr", "cbr-unidb-90134-8644")
            assert stored is not None
            assert stored.canonical_url == doc_url
            assert stored.latest_revision is not None
            assert stored.latest_revision.published_on == date(2026, 12, 3)
            assert "Official CBR UniDbQuery Act 6950-U" in stored.latest_revision.extracted_text
            assert stored.latest_revision.original_path is not None
            assert (tmp_path / "raw" / stored.latest_revision.original_path).exists()
    finally:
        repo.close()


def test_different_link_types_with_same_numeric_id_do_not_collide(tmp_path: Path) -> None:
    """/na/12345 и /Crosscut/LawActs/File/12345 сохраняются как две разные публикации, а повтор не создаёт дубль."""
    na_url = "https://www.cbr.ru/na/12345"
    lawact_url = "https://www.cbr.ru/Crosscut/LawActs/File/12345"
    lawact_pdf = _make_pdf_with_text("LawAct PDF document 12345")

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == na_url:
            return httpx.Response(
                200,
                text="<html><body><main><h1>Документ NA 12345</h1><p>Текст страницы NA.</p></main></body></html>",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if url == lawact_url:
            return httpx.Response(200, content=lawact_pdf, headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(tmp_path / "raw")

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            res_na, pub_na = service.ingest_url(na_url)
            res_law, pub_law = service.ingest_url(lawact_url)

            assert res_na.outcome == "created"
            assert res_law.outcome == "created"
            assert pub_na.id != pub_law.id
            assert pub_na.external_id == "cbr-na-12345"
            assert pub_law.external_id == "cbr-lawact-12345"
            assert repo.count_publications() == 2
            assert repo.count_revisions() == 2

            # Повторная загрузка того же документа по-прежнему идемпотентна
            res_na_repeat, _ = service.ingest_url(na_url + "/?utm_source=repeat#section")
            assert res_na_repeat.outcome == "unchanged"
            assert res_na_repeat.publication_id == pub_na.id
            assert repo.count_publications() == 2
            assert repo.count_revisions() == 2
    finally:
        repo.close()


def test_pdf_attachment_with_query_params_is_downloaded_and_saved(tmp_path: Path) -> None:
    """PDF-вложение со ссылкой вида notice.pdf?download=1 скачивается, индексируется и сохраняется на диск."""
    doc_url = "https://www.cbr.ru/na/7777"
    pdf_url = "https://www.cbr.ru/files/notice.pdf?download=1"
    pdf_bytes = _make_pdf_with_text("Notice attachment with query parameters")

    html = """
    <html><body><main>
      <h1>Информационное сообщение ЦБ РФ</h1>
      <p>Смотрите приложенный файл.</p>
      <a href="/files/notice.pdf?download=1">Скачать уведомление (PDF)</a>
    </main></body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == doc_url:
            return httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})
        if url == pdf_url:
            return httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    raw_dir = tmp_path / "raw"
    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(raw_dir)

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            result, pub = service.ingest_url(doc_url)
            assert result.outcome == "created"
            assert pub.latest_revision is not None
            assert pub.latest_revision.extraction_status == "ok"
            assert "Notice attachment with query parameters" in pub.latest_revision.extracted_text
            assert len(pub.latest_revision.attachment_paths) == 1
            saved_attachment = raw_dir / pub.latest_revision.attachment_paths[0]
            assert saved_attachment.name == "notice.pdf"
            assert saved_attachment.exists()
            assert saved_attachment.read_bytes() == pdf_bytes
    finally:
        repo.close()


# ---------------------------------------------------------------------------
# Регрессионные тесты по второму раунду ревью PR #21
# ---------------------------------------------------------------------------


def test_official_publication_date_and_date_filter_with_three_dates() -> None:
    """Парсер берёт дату из поля «Официально опубликовано», а не дату акта или регистрации."""
    assert (
        extract_official_publication_date(
            "Указание № 7396-У от 29.06.2026. Зарегистрировано 15.07.2026. Официально опубликовано: 03.12.2026"
        )
        == date(2026, 12, 3)
    )

    section_url = "https://www.cbr.ru/analytics/na_vr/"
    # Вариант 1: карточки (div с вложенными блоками) — все три даты присутствуют
    cards_html = """
    <html><body>
      <div class="list">
        <div class="item">
          <div class="title">
            <a href="/Queries/UniDbQuery/File/90134/7396">Указание Банка России от 29.06.2026 № 7396-У</a>
          </div>
          <div class="meta">
            <span>Дата акта: 29.06.2026</span>
            <span>Зарегистрировано в Минюсте: 15.07.2026</span>
            <span>Официально опубликовано: 03.12.2026</span>
          </div>
        </div>
        <div class="item">
          <div class="title">
            <a href="/Queries/UniDbQuery/File/90134/7300">Указание Банка России от 10.05.2026 № 7300-У</a>
          </div>
          <div class="meta">
            <span>Официально опубликовано: 01.12.2026</span>
          </div>
        </div>
      </div>
    </body></html>
    """

    def cards_handler(request: httpx.Request) -> httpx.Response:
        if canonicalize_url(str(request.url)) == canonicalize_url(section_url):
            return httpx.Response(200, text=cards_html, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(cards_handler)) as client:
        adapter = CbrAdapter(section_url=section_url, http_client=client)
        links = adapter.discover_links(since=date(2026, 12, 3), until=date(2026, 12, 3))
        assert len(links) == 1
        assert links[0].external_id == "cbr-unidb-90134-7396"
        assert links[0].published_on == date(2026, 12, 3)

    # Вариант 2: таблица с колонками «Дата акта», «Дата регистрации», «Официально опубликовано»
    table_html = """
    <html><body>
      <table>
        <thead>
          <tr>
            <th>Дата акта</th>
            <th>Дата регистрации</th>
            <th>Официально опубликовано</th>
            <th>Документ</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>29.06.2026</td>
            <td>15.07.2026</td>
            <td>03.12.2026</td>
            <td><a href="/Queries/UniDbQuery/File/90134/7396">Указание № 7396-У</a></td>
          </tr>
        </tbody>
      </table>
    </body></html>
    """
    table_links = parse_cbr_listing_html(table_html, base_url=section_url)
    assert len(table_links) == 1
    assert table_links[0].published_on == date(2026, 12, 3)


def test_attachment_503_records_failed_attempt_without_creating_false_revisions(tmp_path: Path) -> None:
    """Последовательность «PDF 200 -> PDF 503 -> тот же PDF 200» оставляет ровно 1 редакцию.

    Ошибка загрузки вложения фиксируется отдельно в `ingest_attempts` и не засоряет историю редакций.
    """
    section_url = "https://www.cbr.ru/analytics/na_vr/"
    doc_url = "https://www.cbr.ru/na/7396"
    pdf_url = "https://www.cbr.ru/Queries/UniDbQuery/File/90134/7396"
    listing_html = """
    <html><body>
      <div class="item">
        <a href="/na/7396">Указание № 7396-У</a>
        <span>Официально опубликовано: 03.12.2026</span>
      </div>
    </body></html>
    """
    doc_html = """
    <html><body><main>
      <h1>Указание № 7396-У</h1>
      <p>Официально опубликовано: 03.12.2026</p>
      <a href="/Queries/UniDbQuery/File/90134/7396">Скачать PDF</a>
    </main></body></html>
    """
    pdf_bytes = _make_pdf_with_text("Stable PDF content 7396-U")
    pdf_status = {"code": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        url = canonicalize_url(str(request.url))
        if url == canonicalize_url(section_url):
            return httpx.Response(200, text=listing_html, headers={"content-type": "text/html; charset=utf-8"})
        if url == doc_url:
            return httpx.Response(200, text=doc_html, headers={"content-type": "text/html; charset=utf-8"})
        if url == pdf_url:
            if pdf_status["code"] == 200:
                return httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(404)

    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(tmp_path / "raw")

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = CbrAdapter(section_url=section_url, http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            # 1. PDF успешно скачался -> 1 публикация, 1 редакция, 0 ошибок
            report1 = service.run_section()
            assert report1.created_count == 1
            assert report1.error_count == 0
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            assert repo.count_failed_attempts() == 0

            # 2. Сервер вернул 503 на PDF -> ошибка пишется в ingest_attempts, новая редакция НЕ создаётся
            pdf_status["code"] = 503
            report2 = service.run_section()
            assert report2.created_count == 0
            assert report2.new_revision_count == 0
            assert report2.error_count == 1
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            attempts = repo.list_failed_attempts(source="cbr", canonical_url=doc_url)
            assert len(attempts) == 1
            assert "503" in attempts[0].error_message

            # Прямой вызов ingest_url при 503 также не создаёт ложную редакцию и фиксирует попытку
            with pytest.raises(SourceFetchError, match="503"):
                service.ingest_url(doc_url)
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            assert repo.count_failed_attempts(canonical_url=doc_url) == 2

            # 3. Сервер восстановился, тот же PDF снова скачался -> по-прежнему 1 публикация и 1 редакция
            pdf_status["code"] = 200
            report3 = service.run_section()
            assert report3.unchanged_count == 1
            assert report3.new_revision_count == 0
            assert report3.error_count == 0
            assert repo.count_publications() == 1
            assert repo.count_revisions() == 1
            stored = repo.get_by_external_id("cbr", "cbr-na-7396")
            assert stored is not None
            assert len(stored.revisions) == 1
            assert stored.revisions[0].revision == 1
            assert "Stable PDF content 7396-U" in stored.revisions[0].extracted_text
    finally:
        repo.close()
