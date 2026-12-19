"""Адаптер для сбора публикаций с портала официального опубликования правовых актов (pravo.gov.ru).

Реализует единый протокол `SourceAdapter` (как `CbrAdapter`), поддерживает:
- обход официального JSON API (`http://publication.pravo.gov.ru/api/Documents?PageSize=30&Index=1`)
  и HTML-страниц разделов (`http://publication.pravo.gov.ru/documents/daily`);
- извлечение заголовка, даты официального опубликования (`publishDateShort` / `viewDate`),
  канонической ссылки, устойчивого `external_id` (`pravo-<eoNumber>`) и текста из PDF / HTML;
- безопасную обработку сканов PDF без текстового слоя и слишком больших PDF (`needs_review`);
- проброс `SourceFetchError` при временных HTTP-сбоях (5xx/сеть), чтобы не создавать ложные редакции.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Self
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from radar.ingest.base import PublicationLink, SourceFetchError
from radar.ingest.parser import (
    PdfExtractionError,
    canonicalize_url,
    compute_content_hash,
    extract_official_publication_date,
    extract_text_from_html,
    extract_text_from_pdf,
    extract_title_from_html,
    normalize_text,
    parse_publication_date,
    sanitize_filename,
)
from radar.ingest.schemas import FetchedPublication, RawAttachment

DEFAULT_PRAVO_BASE_URL = "http://publication.pravo.gov.ru"
DEFAULT_PRAVO_LIST_URL = "http://publication.pravo.gov.ru/api/Documents?PageSize=30&Index=1"
DEFAULT_PRAVO_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Допустимые значения PageSize в API publication.pravo.gov.ru
_VALID_PRAVO_PAGE_SIZES = (10, 30, 50, 100, 200)
_DEFAULT_MAX_PDF_BYTES = 15 * 1024 * 1024  # 15 МБ

_EO_NUMBER_PATH_PATTERNS = (
    re.compile(r"/document/(\d{10,20})", re.IGNORECASE),
    re.compile(r"/Document/View/(\d{10,20})", re.IGNORECASE),
)


def extract_eo_number(url: str) -> str | None:
    """Извлечь официальный номер опубликования (`eoNumber`) из URL pravo.gov.ru."""
    parts = urlsplit(url.strip())
    for pattern in _EO_NUMBER_PATH_PATTERNS:
        match = pattern.search(parts.path)
        if match:
            return match.group(1)

    query = parse_qs(parts.query)
    for key in ("eoNumber", "eonumber", "EoNumber"):
        values = query.get(key)
        if values and values[0].strip().isdigit():
            return values[0].strip()
    return None


def build_pravo_external_id(url: str, *, eo_number: str | None = None) -> str:
    """Сформировать устойчивый внешний ID публикации pravo.gov.ru."""
    resolved_eo = eo_number or extract_eo_number(url)
    if resolved_eo:
        return f"pravo-{resolved_eo}"
    norm_url = canonicalize_url(url)
    digest = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:16]
    return f"pravo-url-{digest}"


def build_pravo_document_url(eo_number: str, *, base_url: str = DEFAULT_PRAVO_BASE_URL) -> str:
    """Сформировать каноническую веб-ссылку на карточку документа на pravo.gov.ru."""
    return canonicalize_url(f"/document/{eo_number}", base_url=base_url)


def _clean_html_fragment(raw: str | None) -> str | None:
    if not raw:
        return None
    soup = BeautifulSoup(raw, "html.parser")
    cleaned = normalize_text(soup.get_text(" ", strip=True))
    return cleaned or None


def _is_pdf_response(url: str, content_type: str, content: bytes) -> bool:
    if "application/pdf" in content_type.lower():
        return True
    if urlsplit(url).path.lower().endswith(".pdf"):
        return True
    return content.startswith(b"%PDF-")


def parse_pravo_api_list(payload: dict[str, Any], *, base_url: str = DEFAULT_PRAVO_BASE_URL) -> list[PublicationLink]:
    """Разобрать JSON-ответ `/api/Documents` в список ссылок `PublicationLink`."""
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        return []

    links: list[PublicationLink] = []
    seen_ids: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        eo_number = str(item.get("eoNumber") or "").strip()
        if not eo_number or eo_number in seen_ids:
            continue
        seen_ids.add(eo_number)

        doc_url = build_pravo_document_url(eo_number, base_url=base_url)
        title = (
            _clean_html_fragment(item.get("complexName"))
            or _clean_html_fragment(item.get("title"))
            or _clean_html_fragment(item.get("name"))
            or f"Правовой акт № {eo_number}"
        )
        # Приоритет — дата официального опубликования (`publishDateShort` / `viewDate`),
        # а не дата принятия (`documentDate`) или регистрации в Минюсте (`jdRegDate`).
        published_on = (
            parse_publication_date(str(item.get("publishDateShort") or ""))
            or parse_publication_date(str(item.get("viewDate") or ""))
        )
        links.append(
            PublicationLink(
                url=doc_url,
                title=title,
                published_on=published_on,
                external_id=build_pravo_external_id(doc_url, eo_number=eo_number),
            )
        )
    return links


def parse_pravo_listing_html(html: str, *, base_url: str = DEFAULT_PRAVO_BASE_URL) -> list[PublicationLink]:
    """Извлечь список ссылок на документы из HTML-страницы раздела `publication.pravo.gov.ru`."""
    soup = BeautifulSoup(html, "html.parser")
    links: list[PublicationLink] = []
    seen_urls: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        eo_number = extract_eo_number(href)
        if not eo_number:
            continue

        doc_url = build_pravo_document_url(eo_number, base_url=base_url)
        if doc_url in seen_urls:
            continue
        seen_urls.add(doc_url)

        title = normalize_text(anchor.get_text(" ", strip=True)) or f"Правовой акт № {eo_number}"
        parent = anchor.find_parent(["tr", "li", "article", "div"])
        published_on: date | None = None
        if parent is not None:
            parent_text = parent.get_text(" ", strip=True)
            published_on = extract_official_publication_date(parent_text) or parse_publication_date(parent_text)

        links.append(
            PublicationLink(
                url=doc_url,
                title=title,
                published_on=published_on,
                external_id=build_pravo_external_id(doc_url, eo_number=eo_number),
            )
        )
    return links


def _format_metadata_header(meta: dict[str, Any], *, eo_number: str) -> str:
    """Собрать текстовую карточку метаданных акта из JSON `/api/Document`."""
    lines: list[str] = []
    title = (
        _clean_html_fragment(meta.get("complexName"))
        or _clean_html_fragment(meta.get("title"))
        or _clean_html_fragment(meta.get("name"))
    )
    if title:
        lines.append(title)
    lines.append(f"Номер опубликования: {eo_number}")

    doc_type = meta.get("documentType")
    if isinstance(doc_type, dict) and doc_type.get("name"):
        lines.append(f"Вид документа: {doc_type['name']}")

    authorities = meta.get("signatoryAuthorities")
    if isinstance(authorities, list):
        names = [str(a.get("name")).strip() for a in authorities if isinstance(a, dict) and a.get("name")]
        if names:
            lines.append(f"Орган: {', '.join(names)}")

    pub_date = parse_publication_date(str(meta.get("publishDateShort") or meta.get("viewDate") or ""))
    if pub_date is not None:
        lines.append(f"Дата официального опубликования: {pub_date.isoformat()}")

    if meta.get("number"):
        lines.append(f"Номер документа: {meta['number']}")

    return normalize_text("\n".join(lines))


class PravoAdapter:
    """Адаптер портала официального опубликования правовых актов (`publication.pravo.gov.ru`)."""

    source_code = "pravo"
    source_name = "Официальное опубликование правовых актов"

    def __init__(
        self,
        *,
        section_url: str = DEFAULT_PRAVO_LIST_URL,
        base_url: str = DEFAULT_PRAVO_BASE_URL,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
        ca_bundle: str | bool = True,
        max_pdf_bytes: int = _DEFAULT_MAX_PDF_BYTES,
    ) -> None:
        self._section_url = section_url
        self._base_url = base_url.rstrip("/")
        self._max_pdf_bytes = max_pdf_bytes
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            verify=ca_bundle,
            headers={"User-Agent": DEFAULT_PRAVO_USER_AGENT},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _get(self, url: str) -> httpx.Response:
        try:
            response = self._client.get(url)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            raise SourceFetchError(f"Ошибка HTTP при обращении к {url}: {exc}") from exc

    def discover_links(
        self,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> list[PublicationLink]:
        """Walk the official JSON pagination, not merely the first page."""
        if since and until and since > until:
            raise ValueError("since must not be later than until")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        parts = urlsplit(self._section_url)
        params = dict((k, v[-1]) for k, v in parse_qs(parts.query).items())
        paged_api = parts.path.lower().rstrip("/") == "/api/documents"
        # The public listing's range parameters are not consistently applied.
        # Request each Moscow calendar day via PeriodType=day and Date instead.
        # Keep all completeness checks within each day and across the window.
        if paged_api and since is not None and until is not None and since < until:
            seen_days: dict[str, PublicationLink] = {}
            current_day = until
            while True:
                remaining = None if limit is None else limit - len(seen_days)
                for link in self.discover_links(since=current_day, until=current_day, limit=remaining):
                    if link.external_id in seen_days:
                        raise SourceFetchError("Duplicate Pravo publication across requested days")
                    seen_days[link.external_id] = link
                if limit is not None and len(seen_days) >= limit:
                    return list(seen_days.values())[:limit]
                if current_day == since:
                    return list(seen_days.values())
                current_day -= timedelta(days=1)

        if paged_api and (since or until):
            if since and since == until:
                params.pop("PublishDateFrom", None)
                params.pop("PublishDateTo", None)
                params.update(PeriodType="day", Date=since.strftime("%d.%m.%Y"))
            else:
                params.pop("PeriodType", None)
                params.pop("Date", None)
                if since:
                    params["PublishDateFrom"] = since.isoformat()
                if until:
                    params["PublishDateTo"] = until.isoformat()
            params.update(Index="1", PageSize="100")

        seen: dict[str, PublicationLink] = {}
        expected: tuple[int, int] | None = None
        selected: dict[str, PublicationLink] = {}
        ordered_fallback = False
        previous_date: date | None = None
        index = int(params.get("Index", "1")) if paged_api else 1
        first_index = index
        for _ in range(100):
            url = urlunsplit(parts._replace(query=urlencode(params))) if paged_api else self._section_url
            response = self._get(url)
            content_type = response.headers.get("content-type", "").lower()
            body = response.text
            if "json" not in content_type and not body.lstrip().startswith("{"):
                if paged_api:
                    raise SourceFetchError("Pravo API returned no JSON")
                links = parse_pravo_listing_html(body, base_url=str(response.url))
                if not links:
                    raise SourceFetchError("Pravo HTML listing contained no recognizable documents")
                return [link for link in links if not (
                    since and link.published_on and link.published_on < since
                    or until and link.published_on and link.published_on > until
                )][:limit]
            try:
                payload = response.json()
            except ValueError as exc:
                raise SourceFetchError("Invalid Pravo JSON") from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
                raise SourceFetchError("Malformed Pravo listing")
            rows = payload["items"]
            links = parse_pravo_api_list(payload, base_url=self._base_url)
            if len(links) != len(rows):
                raise SourceFetchError("Malformed or duplicate Pravo listing entries")
            keys = ("itemsTotalCount", "pagesTotalCount", "currentPage")
            counts = tuple(payload.get(k) for k in keys)
            if all(value is None for value in counts):
                # Backward-compatible single-page responses, but never assume a
                # bounded monitoring window is complete without page metadata.
                if since or until or expected is not None:
                    raise SourceFetchError("Missing Pravo pagination metadata")
                if len(rows) >= int(params.get("PageSize", "30")) and (limit is None or limit > len(rows)):
                    raise SourceFetchError("Pravo listing may have additional pages")
                return links[:limit]
            if not all(type(value) is int and value >= 0 for value in counts):
                raise SourceFetchError("Malformed Pravo pagination metadata")
            total, pages, current = counts
            if not rows and total == 0 and index == first_index == 1 and pages <= 1 and current <= 1:
                return []
            # Some portal responses ignore date filters and return the entire
            # archive. For a bounded day, inspect the newest-first listing up to
            # the older boundary, rejecting any unordered or invalid pages.
            if paged_api and since and until and index == first_index == 1 and pages > 100:
                ordered_fallback = True
            if current != index or not (index <= pages) or (pages > 100 and not ordered_fallback) or not rows:
                raise SourceFetchError(
                    f"Incomplete Pravo page traversal: requested={index}, "
                    f"returned={current}, pages={pages}, total={total}, rows={len(rows)}, "
                    f"date={params.get('Date', 'range')}"
                )
            if expected is not None and expected != (total, pages):
                raise SourceFetchError("Pravo listing changed during traversal")
            expected = (total, pages)
            older_boundary = False
            for link in links:
                if link.external_id in seen:
                    raise SourceFetchError("Duplicate publication across Pravo pages")
                seen[link.external_id] = link
                if ordered_fallback:
                    if link.published_on is None or (previous_date is not None and link.published_on > previous_date):
                        raise SourceFetchError("Unfiltered Pravo listing is not sorted by publication date descending")
                    previous_date = link.published_on
                    if link.published_on < since:
                        older_boundary = True
                        continue
                    if link.published_on > until:
                        continue
                elif (since or until) and (link.published_on is None
                        or since and link.published_on < since or until and link.published_on > until):
                    raise SourceFetchError("Pravo publication outside the requested window")
                selected[link.external_id] = link
            if limit is not None and len(selected) >= limit:
                return list(selected.values())[:limit]
            if index == pages:
                if first_index == 1 and len(seen) != total:
                    raise SourceFetchError("Pravo total count does not match the collected pages")
                return list(selected.values())
            if ordered_fallback and older_boundary:
                return list(selected.values())
            if not paged_api:
                raise SourceFetchError("Cannot navigate Pravo pagination from this URL")
            index += 1
            params["Index"] = str(index)
        raise SourceFetchError("Pravo listing exceeded safe page limit")

    def fetch_publication(
        self,
        url: str,
        *,
        external_id: str | None = None,
        title: str | None = None,
        published_on: date | None = None,
    ) -> FetchedPublication:
        """Загрузить публикацию pravo.gov.ru (метаданные + PDF-текст или HTML) и вернуть `FetchedPublication`."""
        fetched_at = datetime.now(UTC)
        eo_number = extract_eo_number(url)

        if eo_number is not None:
            return self._fetch_by_eo_number(
                eo_number=eo_number,
                external_id=external_id,
                title=title,
                published_on=published_on,
                fetched_at=fetched_at,
            )

        # Запасной путь: прямая ссылка на PDF или HTML без eoNumber
        requested_url = canonicalize_url(url, base_url=self._base_url)
        response = self._get(requested_url)
        final_url = canonicalize_url(str(response.url))
        resolved_id = external_id or build_pravo_external_id(final_url)
        content_type = response.headers.get("content-type", "")

        if _is_pdf_response(final_url, content_type, response.content):
            filename = sanitize_filename(f"{resolved_id}.pdf", default="pravo.pdf")
            attachment = RawAttachment(
                url=final_url,
                filename=filename,
                content_type="application/pdf",
                content=response.content,
            )
            extraction_status = "ok"
            extraction_error: str | None = None
            try:
                extracted_text = extract_text_from_pdf(response.content)
            except PdfExtractionError as exc:
                extracted_text = ""
                extraction_status = "needs_review"
                extraction_error = str(exc)

            content_hash = (
                compute_content_hash(extracted_text)
                if extracted_text
                else hashlib.sha256(response.content).hexdigest()
            )
            return FetchedPublication(
                source=self.source_code,
                source_name=self.source_name,
                external_id=resolved_id,
                canonical_url=final_url,
                title=title or filename,
                published_on=published_on,
                fetched_at=fetched_at,
                raw_html=None,
                attachments=(attachment,),
                extracted_text=extracted_text,
                content_hash=content_hash,
                extraction_status=extraction_status,
                extraction_error=extraction_error,
            )

        raw_html = response.text
        html_text = extract_text_from_html(raw_html)
        resolved_title = title or extract_title_from_html(raw_html) or f"Правовой акт ({resolved_id})"
        resolved_date = (
            published_on
            or extract_official_publication_date(html_text)
            or parse_publication_date(html_text)
        )
        extraction_status = "ok" if html_text else "needs_review"
        extraction_error = None if html_text else "Не удалось извлечь текст со страницы правового акта"
        content_hash = (
            compute_content_hash(html_text)
            if html_text
            else hashlib.sha256(raw_html.encode("utf-8")).hexdigest()
        )
        return FetchedPublication(
            source=self.source_code,
            source_name=self.source_name,
            external_id=resolved_id,
            canonical_url=final_url,
            title=resolved_title,
            published_on=resolved_date,
            fetched_at=fetched_at,
            raw_html=raw_html,
            attachments=(),
            extracted_text=html_text,
            content_hash=content_hash,
            extraction_status=extraction_status,
            extraction_error=extraction_error,
        )

    def _fetch_by_eo_number(
        self,
        *,
        eo_number: str,
        external_id: str | None,
        title: str | None,
        published_on: date | None,
        fetched_at: datetime,
    ) -> FetchedPublication:
        canonical_url = build_pravo_document_url(eo_number, base_url=self._base_url)
        resolved_id = external_id or build_pravo_external_id(canonical_url, eo_number=eo_number)

        # 1. Загружаем карточку метаданных через официальный JSON API
        meta_url = f"{self._base_url}/api/Document?eoNumber={eo_number}"
        meta_resp = self._get(meta_url)
        try:
            meta: dict[str, Any] = meta_resp.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise SourceFetchError(f"Некорректный JSON метаданных для {eo_number}: {exc}") from exc

        resolved_title = (
            title
            or _clean_html_fragment(meta.get("complexName"))
            or _clean_html_fragment(meta.get("title"))
            or _clean_html_fragment(meta.get("name"))
            or f"Правовой акт № {eo_number}"
        )
        resolved_date = (
            published_on
            or parse_publication_date(str(meta.get("publishDateShort") or ""))
            or parse_publication_date(str(meta.get("viewDate") or ""))
        )
        metadata_text = _format_metadata_header(meta, eo_number=eo_number)

        # 2. Проверяем размер PDF до скачивания (на pravo.gov.ru встречаются приложения по 500+ МБ)
        pdf_length_raw = meta.get("pdfFileLength")
        pdf_length = int(pdf_length_raw) if isinstance(pdf_length_raw, (int, float)) else None
        if pdf_length is not None and pdf_length > self._max_pdf_bytes:
            size_mb = round(pdf_length / (1024 * 1024), 1)
            limit_mb = round(self._max_pdf_bytes / (1024 * 1024), 1)
            return FetchedPublication(
                source=self.source_code,
                source_name=self.source_name,
                external_id=resolved_id,
                canonical_url=canonical_url,
                title=resolved_title,
                published_on=resolved_date,
                fetched_at=fetched_at,
                raw_html=None,
                attachments=(),
                extracted_text=metadata_text,
                content_hash=compute_content_hash(metadata_text),
                extraction_status="needs_review",
                extraction_error=(
                    f"Размер PDF ({size_mb} МБ) превышает лимит ({limit_mb} МБ) — требуется ручная проверка"
                ),
            )

        # 3. Скачиваем официальный PDF-файл
        pdf_url = f"{self._base_url}/File/Pdf?eoNumber={eo_number}"
        pdf_resp = self._get(pdf_url)
        filename = sanitize_filename(f"{eo_number}.pdf", default="pravo.pdf")
        attachment = RawAttachment(
            url=pdf_url,
            filename=filename,
            content_type="application/pdf",
            content=pdf_resp.content,
        )

        extraction_status = "ok"
        extraction_error: str | None = None
        text_parts = [metadata_text] if metadata_text else []

        try:
            pdf_text = extract_text_from_pdf(pdf_resp.content)
            text_parts.append(pdf_text)
        except PdfExtractionError as exc:
            extraction_status = "needs_review"
            extraction_error = str(exc)

        combined_text = normalize_text("\n\n".join(text_parts))
        # Если текст PDF не извлёкся (скан), учитываем хеш сырых байтов PDF, чтобы изменение файла
        # фиксировалось как новая редакция, а повторная загрузка того же скана не создавала дубль.
        if extraction_status == "ok" and combined_text:
            content_hash = compute_content_hash(combined_text)
        else:
            digest = hashlib.sha256()
            digest.update(combined_text.encode("utf-8"))
            digest.update(b"\x00")
            digest.update(pdf_resp.content)
            content_hash = digest.hexdigest()

        return FetchedPublication(
            source=self.source_code,
            source_name=self.source_name,
            external_id=resolved_id,
            canonical_url=canonical_url,
            title=resolved_title,
            published_on=resolved_date,
            fetched_at=fetched_at,
            raw_html=None,
            attachments=(attachment,),
            extracted_text=combined_text,
            content_hash=content_hash,
            extraction_status=extraction_status,
            extraction_error=extraction_error,
        )

