"""Проверки извлечения PDF без сети и зависимости от языка ОС."""

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from pypdf.errors import PdfReadError

from radar.ingest import parser, pdf_ocr
from radar.ingest.cbr import CbrAdapter
from radar.ingest.parser import PdfExtractionError, extract_text_from_pdf

BROKEN = "БAIIк Poссии нaПpaBЛеHия cтaтьи"
CLEAN = "Указание Банка России об учёте платёжных карт"


class Page(dict):
    def __init__(self, text, **attributes):
        super().__init__({"/Contents": 1, **attributes})
        self.extract_text = Mock(return_value=text)


def set_pages(monkeypatch, *pages):
    monkeypatch.setattr(parser, "PdfReader", Mock(return_value=SimpleNamespace(pages=pages)))


def test_only_damaged_pages_are_replaced_in_order(monkeypatch):
    first = "Банк использует SWIFT и API. Код N2 123-ФЗ."
    scan = Page("3", **{"/Resources": {"/XObject": {"/Im1": 1}}})
    error = Page("")
    error.extract_text.side_effect = PdfReadError("font")
    set_pages(monkeypatch, Page(first), Page(BROKEN), scan, Page(""), error, Page("Заключение"))
    ocr = Mock(return_value=[CLEAN, "В силу статьи 9² закона N2 161 -ФЗ", CLEAN, CLEAN])
    monkeypatch.setattr(parser, "recognize_pages", ocr)
    text = extract_text_from_pdf(b"pdf")
    ocr.assert_called_once_with(b"pdf", [1, 2, 3, 4])
    assert text.split("\n\n") == [first, CLEAN, "В силу статьи 9² закона № 161-ФЗ", CLEAN, CLEAN, "Заключение"]


def test_readable_document_skips_ocr(monkeypatch):
    text = "Банк России, Visa, SWIFT, XML, https://www.cbr.ru, онлайн-банк и eСommerce"
    set_pages(monkeypatch, Page(text))
    monkeypatch.setattr(parser, "recognize_pages", Mock(side_effect=AssertionError))
    assert extract_text_from_pdf(b"pdf") == text


@pytest.mark.parametrize("result", ["", "Печать", BROKEN, CLEAN, "Текст \ufffd\ufffd\ufffd документа"])
def test_unreliable_or_truncated_page_rejects_entire_document(monkeypatch, result):
    set_pages(monkeypatch, Page(CLEAN), Page(BROKEN * 10))
    monkeypatch.setattr(parser, "recognize_pages", Mock(return_value=[result]))
    with pytest.raises(PdfExtractionError, match="страницу 2"):
        extract_text_from_pdf(b"pdf")


def test_number_sign_only_for_recognized_act_references():
    assert pdf_ocr.normalize_act_numbers("N9 161 -ФЗ, .N2 3471-У") == "№ 161-ФЗ, № 3471-У"
    assert pdf_ocr.normalize_act_numbers("Код N2 123, AN2 222-П") == "Код N2 123, AN2 222-П"


def test_disabled_ocr_preserves_original_for_manual_review(monkeypatch):
    set_pages(monkeypatch, Page("Текст \ufffd\ufffd\ufffd документа"))
    monkeypatch.setenv("RADAR_PDF_OCR", "off")
    data = b"%PDF-scan"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=data, headers={"Content-Type": "application/pdf"})
    )
    with httpx.Client(transport=transport) as client:
        doc = CbrAdapter(http_client=client).fetch_publication("https://www.cbr.ru/na/123.pdf")
    assert doc.extraction_status == "needs_review"
    assert doc.extraction_error and not doc.extracted_text
    assert doc.attachments[0].content == data


@pytest.fixture
def windows_ocr(monkeypatch):
    monkeypatch.setattr(pdf_ocr, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("RADAR_PDF_OCR", "auto")
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    return run


def test_pdf_bytes_are_only_sent_on_stdin(windows_ocr, monkeypatch):
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "test-only")
    data = b"%PDF-$(Write-Output untrusted)"
    windows_ocr.return_value.stdout = json.dumps(CLEAN, ensure_ascii=False).encode("utf-8")
    assert pdf_ocr.recognize_pages(data, [2]) == [CLEAN]
    args, kwargs = windows_ocr.call_args
    assert data.decode() not in " ".join(args[0])
    assert kwargs["input"] == data
    assert kwargs["env"]["RADAR_OCR_PAGES"] == "2"
    assert "GIGACHAT_CREDENTIALS" not in kwargs["env"]


@pytest.mark.parametrize("output", [b"", b"not-json", b"null", b'"one"\n"two"'])
def test_invalid_ocr_response(windows_ocr, output):
    windows_ocr.return_value.stdout = output
    with pytest.raises(PdfExtractionError):
        pdf_ocr.recognize_pages(b"pdf", [0])


def test_ocr_limits_and_timeout(windows_ocr):
    with pytest.raises(PdfExtractionError, match="лимит"):
        pdf_ocr.recognize_pages(b"pdf", list(range(101)))
    windows_ocr.assert_not_called()
    windows_ocr.side_effect = subprocess.TimeoutExpired("ocr", 60)
    with pytest.raises(PdfExtractionError, match="распознавание"):
        pdf_ocr.recognize_pages(b"pdf", [0])
