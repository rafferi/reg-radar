"""Тесты адаптера второго источника — портала pravo.gov.ru (Задача 4 / Issue #9)."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from radar.ingest import (
    FileArtifactStore,
    IngestService,
    PravoAdapter,
    PublicationRepository,
    SourceFetchError,
    build_pravo_external_id,
    canonicalize_url,
    extract_eo_number,
    parse_pravo_api_list,
    parse_pravo_listing_html,
)


def _make_pdf_with_text(text: str) -> bytes:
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
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_extract_eo_number_and_external_id() -> None:
    assert extract_eo_number("http://publication.pravo.gov.ru/document/0001202612170001") == "0001202612170001"
    assert extract_eo_number("https://publication.pravo.gov.ru/Document/View/0400202612170002") == "0400202612170002"
    assert extract_eo_number("http://publication.pravo.gov.ru/File/Pdf?eoNumber=0001202612170009") == "0001202612170009"
    assert build_pravo_external_id("http://publication.pravo.gov.ru/document/0001202612170001") == "pravo-0001202612170001"


def test_parse_pravo_api_list_uses_official_publish_date() -> None:
    payload = {
        "items": [
            {
                "eoNumber": "0001202612170001",
                "publishDateShort": "2026-12-17T00:00:00",
                "documentDate": "2026-10-13T00:00:00",
                "jdRegDate": "2026-12-15T00:00:00",
                "complexName": "Приказ Минфина от 13.10.2026 № 5348<br />Об отчётности",
                "viewDate": "17.12.2026",
            }
        ]
    }
    links = parse_pravo_api_list(payload)
    assert len(links) == 1
    assert links[0].external_id == "pravo-0001202612170001"
    assert links[0].url == "http://publication.pravo.gov.ru/document/0001202612170001"
    assert links[0].published_on == date(2026, 12, 17)
    assert "<br" not in (links[0].title or "")


def test_parse_pravo_listing_html() -> None:
    html = """
    <html><body>
      <div class="doc-item">
        <a href="/document/0001202612170042">Федеральный закон № 42-ФЗ</a>
        <span>Официально опубликовано: 17.12.2026</span>
      </div>
    </body></html>
    """
    links = parse_pravo_listing_html(html)
    assert len(links) == 1
    assert links[0].external_id == "pravo-0001202612170042"
    assert links[0].published_on == date(2026, 12, 17)


def test_pravo_adapter_ingest_dedup_scan_oversize_and_503(tmp_path: Path) -> None:
    list_url = "http://publication.pravo.gov.ru/api/Documents?PageSize=30&Index=1"
    pdf_ok = _make_pdf_with_text("Federal Law text layer content")
    pdf_scan = _make_blank_pdf()

    list_payload = {
        "items": [
            {
                "eoNumber": "0001202612170010",
                "publishDateShort": "2026-12-17T00:00:00",
                "complexName": "Федеральный закон о банках",
            },
            {
                "eoNumber": "0001202612170011",
                "publishDateShort": "2026-12-17T00:00:00",
                "complexName": "Скан-копия постановления",
            },
            {
                "eoNumber": "0001202612170012",
                "publishDateShort": "2026-12-17T00:00:00",
                "complexName": "Очень большой справочник (500 МБ)",
            },
        ]
    }
    docs_meta = {
        "0001202612170010": {
            "eoNumber": "0001202612170010",
            "publishDateShort": "2026-12-17T00:00:00",
            "complexName": "Федеральный закон о банках",
            "pdfFileLength": len(pdf_ok),
            "documentType": {"name": "Федеральный закон"},
            "signatoryAuthorities": [{"name": "Президент Российской Федерации"}],
        },
        "0001202612170011": {
            "eoNumber": "0001202612170011",
            "publishDateShort": "2026-12-17T00:00:00",
            "complexName": "Скан-копия постановления",
            "pdfFileLength": len(pdf_scan),
        },
        "0001202612170012": {
            "eoNumber": "0001202612170012",
            "publishDateShort": "2026-12-17T00:00:00",
            "complexName": "Очень большой справочник (500 МБ)",
            "pdfFileLength": 545_575_074,
        },
    }
    pdf_503 = {"fail": False}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if canonicalize_url(url) == canonicalize_url(list_url):
            return httpx.Response(200, json=list_payload)
        if "/api/Document?" in url:
            eo = extract_eo_number(url) or ""
            if eo in docs_meta:
                return httpx.Response(200, json=docs_meta[eo])
            return httpx.Response(404)
        if "/File/Pdf?" in url:
            eo = extract_eo_number(url) or ""
            if eo == "0001202612170010":
                if pdf_503["fail"]:
                    return httpx.Response(503, text="Service Unavailable")
                return httpx.Response(200, content=pdf_ok, headers={"content-type": "application/octet-stream"})
            if eo == "0001202612170011":
                return httpx.Response(200, content=pdf_scan, headers={"content-type": "application/pdf"})
            return httpx.Response(404)
        return httpx.Response(404)

    raw_dir = tmp_path / "raw"
    repo = PublicationRepository("sqlite:///:memory:")
    repo.init_db()
    artifacts = FileArtifactStore(raw_dir)

    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            adapter = PravoAdapter(section_url=list_url, http_client=client)
            service = IngestService(adapter=adapter, repository=repo, artifact_store=artifacts)

            report1 = service.run_section()
            assert report1.total_seen == 3
            assert report1.created_count == 3
            assert report1.error_count == 0
            assert repo.count_publications(source="pravo") == 3
            assert repo.count_revisions() == 3

            ok_pub = repo.get_by_external_id("pravo", "pravo-0001202612170010")
            assert ok_pub is not None and ok_pub.latest_revision is not None
            assert ok_pub.latest_revision.extraction_status == "ok"
            assert "Federal Law text layer content" in ok_pub.latest_revision.extracted_text
            assert ok_pub.latest_revision.original_path is not None
            assert (raw_dir / ok_pub.latest_revision.original_path).exists()

            scan_pub = repo.get_by_external_id("pravo", "pravo-0001202612170011")
            assert scan_pub is not None and scan_pub.latest_revision is not None
            assert scan_pub.latest_revision.extraction_status == "needs_review"
            assert scan_pub.latest_revision.original_path is not None
            assert (raw_dir / scan_pub.latest_revision.original_path).exists()

            huge_pub = repo.get_by_external_id("pravo", "pravo-0001202612170012")
            assert huge_pub is not None and huge_pub.latest_revision is not None
            assert huge_pub.latest_revision.extraction_status == "needs_review"
            assert "превышает лимит" in (huge_pub.latest_revision.extraction_error or "")

            # Повторный обход без изменений не создаёт дубликатов
            report2 = service.run_section()
            assert report2.created_count == 0
            assert report2.unchanged_count == 3
            assert repo.count_revisions() == 3

            # Сбой 503 на PDF не создаёт ложную редакцию и фиксируется в ingest_attempts
            pdf_503["fail"] = True
            with pytest.raises(SourceFetchError, match="503"):
                service.ingest_url("http://publication.pravo.gov.ru/document/0001202612170010")
            assert repo.count_revisions(publication_id=ok_pub.id) == 1
            assert repo.count_failed_attempts(source="pravo") == 1
    finally:
        repo.close()
