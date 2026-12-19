"""Адаптер для сбора нормативных публикаций Банка России (cbr.ru, Issue #3)."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from pathlib import PurePosixPath
from typing import Self
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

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

DEFAULT_CBR_SECTION_URL = "https://www.cbr.ru/analytics/na_vr/"
DEFAULT_CBR_USER_AGENT = "RegRadar/0.1 (+https://github.com/rafferi/reg-radar)"

# Типовые ссылки на документы и вложения Банка России
_CBR_DOC_LINK_PATTERNS = (
    re.compile(r"/Queries/UniDbQuery/File/\d+(?:/\d+)*", re.IGNORECASE),
    re.compile(r"/Crosscut/LawActs/File/\d+", re.IGNORECASE),
    re.compile(r"/na/\d+", re.IGNORECASE),
    re.compile(r"/press/event/?\?.*?\bid=\d+", re.IGNORECASE),
    re.compile(r"/queries/rsddoc/", re.IGNORECASE),
)

_CBR_TYPED_ID_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("unidb", re.compile(r"/Queries/UniDbQuery/File/(\d+(?:/\d+)*)", re.IGNORECASE)),
    ("lawact", re.compile(r"/Crosscut/LawActs/File/(\d+)", re.IGNORECASE)),
    ("na", re.compile(r"/na/(\d+)", re.IGNORECASE)),
    ("event", re.compile(r"/press/event/?\?.*?\bid=(\d+)", re.IGNORECASE)),
)


def build_cbr_external_id(canonical_url: str) -> str:
    """Сформировать устойчивый внешний ID публикации Банка России с учётом типа ссылки."""
    norm_url = canonicalize_url(canonical_url)
    for link_kind, pattern in _CBR_TYPED_ID_PATTERNS:
        match = pattern.search(norm_url)
        if match:
            raw_id = match.group(1).replace("/", "-")
            return f"cbr-{link_kind}-{raw_id}"

    digest = hashlib.sha256(norm_url.encode("utf-8")).hexdigest()[:16]
    return f"cbr-url-{digest}"


def _is_pdf_response(url: str, content_type: str, content: bytes) -> bool:
    lowered_ct = content_type.lower()
    if "application/pdf" in lowered_ct:
        return True
    if urlsplit(url).path.lower().endswith(".pdf"):
        return True
    return content.startswith(b"%PDF-")


def _official_url(url: str) -> bool:
    """Check the destination as understood by the HTTP client, including redirects."""
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL:
        return False
    return (
        target.scheme == "https" and not target.userinfo and target.port in (None, 443)
        and (target.host == "cbr.ru" or target.host.endswith(".cbr.ru"))
    )


def _looks_like_cbr_document_link(href: str) -> bool:
    if not href or href.startswith(("#", "javascript:", "mailto:")):
        return False
    if urlsplit(href).path.lower().endswith(".pdf"):
        return True
    return any(pattern.search(href) for pattern in _CBR_DOC_LINK_PATTERNS)


def _listing_document(href: str, base_url: str) -> str | None:
    """Одинаково фильтровать как основные, так и соседние ссылки при поиске даты."""
    try:
        if not _looks_like_cbr_document_link(href):
            return None
        url = canonicalize_url(href, base_url=base_url)
    except ValueError:
        return None
    return url if _official_url(url) else None


def _extract_pdf_attachment_urls(html: str, page_url: str) -> list[str]:
    """Найти на HTML-странице публикации ссылки на PDF-вложения."""
    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    urls: list[str] = []
    canonical_page_url = canonicalize_url(page_url)
    # Ссылки меню и подвала могут вести на общий PDF со всех страниц.
    for node in soup.select("nav, footer, [role=navigation], [role=contentinfo]"):
        node.decompose()
    container = soup.find("main") or soup
    for anchor in container.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href:
            continue
        try:
            full_url = canonicalize_url(href, base_url=page_url)
        except ValueError:
            continue
        if not _official_url(full_url):
            continue
        path_lower = urlsplit(full_url).path.lower()
        is_attachment = (
            path_lower.endswith(".pdf")
            or "/crosscut/lawacts/file/" in path_lower
            or "/queries/unidbquery/file/" in path_lower
        )
        if is_attachment and full_url not in seen and full_url != canonical_page_url:
            seen.add(full_url)
            urls.append(full_url)
    return urls


def _guess_filename(url: str, *, default_ext: str = ".pdf") -> str:
    path = urlsplit(url).path
    name = PurePosixPath(path).name
    if not name or "." not in name:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
        return f"document_{digest}{default_ext}"
    return sanitize_filename(name, default=f"document{default_ext}")


_PUB_DATE_HEADER_RE = re.compile(
    r"(официальн(?:о|ое)\s+опубликован(?:о|ие)|дата\s+(?:официального\s+)?опубликовани[яе]|дата\s+публикации|опубликовано)",
    re.IGNORECASE,
)


def _find_item_container(anchor: object, *, base_url: str, anchor_url: str) -> object | None:
    """Найти ближайший контейнер карточки публикации, не захватывающий соседние документы."""
    best: object | None = None
    current = getattr(anchor, "parent", None)
    depth = 0
    while current is not None and depth < 5:
        tag_name = getattr(current, "name", None)
        if tag_name in {"tr", "li", "article", "div"}:
            doc_urls = {
                url for link in current.find_all("a", href=True)
                if (url := _listing_document(str(link["href"]).strip(), base_url)) is not None
            }
            if doc_urls <= {anchor_url}:
                best = current
                if tag_name in {"tr", "li", "article"}:
                    break
            else:
                break
        current = getattr(current, "parent", None)
        depth += 1
    return best


def _extract_table_publication_date(row: object) -> date | None:
    """Если ссылка находится в таблице с заголовками <th>, извлечь дату из столбца «Официально опубликовано»."""
    if getattr(row, "name", None) != "tr":
        return None
    table = row.find_parent("table")
    if table is None:
        return None

    header_row = None
    thead = table.find("thead")
    if thead is not None:
        header_row = thead.find("tr")
    if header_row is None:
        first_row = table.find("tr")
        if first_row is not None and first_row.find("th") is not None:
            header_row = first_row
    if header_row is None:
        return None

    headers = [normalize_text(cell.get_text(" ", strip=True)) for cell in header_row.find_all(["th", "td"])]
    pub_col_idx: int | None = None
    for idx, header_text in enumerate(headers):
        if _PUB_DATE_HEADER_RE.search(header_text):
            pub_col_idx = idx
            break
    if pub_col_idx is None:
        return None

    cells = row.find_all(["td", "th"])
    if pub_col_idx < len(cells):
        return parse_publication_date(cells[pub_col_idx].get_text(" ", strip=True))
    return None


# Date displayed in the publication header, not a date of effectiveness in its prose.
_PUBLICATION_DATE_SELECTORS = (
    ".news-info-line > .news-info-line_date",
    "time[itemprop=datePublished]",
    "[itemprop=datePublished]",
    "meta[property='article:published_time']",
    "meta[name='datePublished']",
)
_LITERAL_DATE_LINE = re.compile(
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4}|"
    r"\d{1,2}\s+[а-яё]+\s+\d{4}(?:\s+г(?:ода)?\.?)?)",
    re.IGNORECASE,
)


def _date_from_header(container: Tag) -> date | None:
    for selector in _PUBLICATION_DATE_SELECTORS:
        for field in container.select(selector):
            raw = field.get("datetime") or field.get("content") or field.get_text(" ", strip=True)
            timestamp = str(raw).strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", timestamp):
                try:
                    return datetime.fromisoformat(timestamp).date()
                except ValueError:
                    pass
            if value := parse_publication_date(timestamp):
                return value
    return None


def _date_on_publication_page(html: str) -> date | None:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup
    if value := _date_from_header(main):
        return value
    if main is not soup and soup.head is not None:
        if value := _date_from_header(soup.head):
            return value

    # Regulatory detail pages can use a short explicit field instead of a news header.
    # Do not search the body for the first date: it may name an effective date or the
    # date of another document.
    for field in main.find_all(["p", "span", "dd", "td", "div"]):
        if field.find(["p", "div", "li", "table", "blockquote"]) is not None:
            continue
        text = normalize_text(field.get_text(" ", strip=True))
        if len(text) > 165 or _PUB_DATE_HEADER_RE.match(text) is None:
            continue
        if value := extract_official_publication_date(text):
            return value
    return None


def _extract_listing_publication_date(anchor: object, *, base_url: str, anchor_url: str) -> date | None:
    """Извлечь дату официального опубликования для элемента списка ЦБ."""
    container = _find_item_container(anchor, base_url=base_url, anchor_url=anchor_url)
    if container is None:
        return None

    if value := _date_from_header(container):
        return value

    container_text = container.get_text(" ", strip=True)
    # 1. Явная метка «Официально опубликовано» / «Дата опубликования» / «Дата публикации»
    official_date = extract_official_publication_date(container_text)
    if official_date is not None:
        return official_date

    # 2. Таблица с отдельным столбцом «Официально опубликовано» в <thead>/<th>
    table_date = _extract_table_publication_date(container)
    if table_date is not None:
        return table_date

    # 3. Запасной вариант, если явной метки нет (например, простая строка с одной датой)
    # Accept a standalone date cell/text node in simple lists. Dates embedded
    # in a linked headline or descriptive paragraph are not publication dates.
    if container.name == "tr":
        table = container.find_parent("table")
        first = table.find("tr") if table is not None else None
        if first is not None and first.find("th") is not None:
            # A labelled table with an empty publication-date cell must not
            # silently substitute its act or registration date.
            return None
    values = set()
    for node in container.find_all(string=True):
        if node.find_parent("a") is not None:
            continue
        visible = normalize_text(str(node)).strip()
        if _LITERAL_DATE_LINE.fullmatch(visible) and (value := parse_publication_date(visible)):
            values.add(value)
    return next(iter(values)) if len(values) == 1 else None


def parse_cbr_listing_html(html: str, *, base_url: str) -> list[PublicationLink]:
    """Извлечь список ссылок на публикации из HTML-страницы раздела Банка России."""
    soup = BeautifulSoup(html, "html.parser")
    links: list[PublicationLink] = []
    seen_urls: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        full_url = _listing_document(href, base_url)
        if not full_url or full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        title = normalize_text(anchor.get_text(" ", strip=True)) or None
        published_on = _extract_listing_publication_date(anchor, base_url=base_url, anchor_url=full_url)

        links.append(
            PublicationLink(
                url=full_url,
                title=title,
                published_on=published_on,
                external_id=build_cbr_external_id(full_url),
            )
        )

    return links


def parse_cbr_rss(xml_text: str, *, base_url: str) -> list[PublicationLink]:
    """Извлечь список ссылок на публикации из RSS-ленты Банка России."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SourceFetchError(f"Не удалось разобрать RSS-ленту ЦБ РФ: {exc}") from exc

    links: list[PublicationLink] = []
    seen_urls: set[str] = set()

    for item in root.findall(".//item"):
        raw_link = item.findtext("link")
        if not raw_link:
            continue
        try:
            full_url = canonicalize_url(raw_link, base_url=base_url)
        except ValueError:
            continue
        if not _official_url(full_url) or full_url in seen_urls:
            continue
        seen_urls.add(full_url)

        raw_title = item.findtext("title")
        title = normalize_text(raw_title) if raw_title else None
        published_on = parse_publication_date(item.findtext("pubDate"))

        links.append(
            PublicationLink(
                url=full_url,
                title=title,
                published_on=published_on,
                external_id=build_cbr_external_id(full_url),
            )
        )

    return links


class CbrAdapter:
    """Адаптер раздела официального опубликования нормативных актов Банка России."""

    source_code = "cbr"
    source_name = "Банк России"

    def __init__(
        self,
        *,
        section_url: str = DEFAULT_CBR_SECTION_URL,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
        ca_bundle: str | bool = True,
        max_attachments_per_doc: int = 5,
    ) -> None:
        self._section_url = section_url
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            verify=ca_bundle,
            headers={"User-Agent": DEFAULT_CBR_USER_AGENT},
        )
        self._max_attachments_per_doc = max_attachments_per_doc

    def close(self) -> None:
        """Закрыть внутренний HTTP-клиент, если он был создан адаптером."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _get(self, url: str) -> httpx.Response:
        try:
            for _ in range(6):
                if not _official_url(url):
                    raise SourceFetchError("Ожидается HTTPS-ссылка на сайт Банка России.")
                response = self._client.get(url, follow_redirects=False)
                if response.next_request is None:
                    response.raise_for_status()
                    return response
                url = str(response.next_request.url)
            raise SourceFetchError("Слишком много перенаправлений на сайте Банка России.")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise SourceFetchError(f"Ошибка HTTP при обращении к {url}: {exc}") from exc

    def discover_links(
        self,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int | None = None,
    ) -> list[PublicationLink]:
        """Follow explicit same-origin next-page links and deduplicate documents."""
        if since and until and since > until:
            raise ValueError("since must not be later than until")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        next_url = self._section_url
        visited: set[str] = set()
        seen: dict[str, PublicationLink] = {}
        for _ in range(100):
            key = canonicalize_url(next_url)
            if key in visited:
                raise SourceFetchError("CBR pagination loop")
            visited.add(key)
            response = self._get(next_url)
            content_type = response.headers.get("content-type", "").lower()
            body = response.text
            page_url = str(response.url)
            rss = "xml" in content_type or body.lstrip().startswith("<?xml") or "<rss" in body[:200].lower()
            links = parse_cbr_rss(body, base_url=page_url) if rss else parse_cbr_listing_html(body, base_url=page_url)
            if not links and not rss:
                raise SourceFetchError("CBR listing contained no recognizable documents")
            for link in links:
                if since and link.published_on and link.published_on < since:
                    continue
                if until and link.published_on and link.published_on > until:
                    continue
                seen.setdefault(link.external_id or link.url, link)
            if limit is not None and len(seen) >= limit:
                return list(seen.values())[:limit]
            if rss:
                return list(seen.values())
            soup = BeautifulSoup(body, "html.parser")
            next_link = soup.select_one('a[rel~="next"][href], link[rel~="next"][href]')
            if next_link is None:
                return list(seen.values())
            next_url = canonicalize_url(str(next_link["href"]), base_url=page_url)
            current, target = urlsplit(page_url), urlsplit(next_url)
            if target.scheme != current.scheme or target.netloc != current.netloc:
                raise SourceFetchError("CBR pagination points outside the source")
        raise SourceFetchError("CBR listing exceeded safe page limit")

    def fetch_publication(
        self,
        url: str,
        *,
        external_id: str | None = None,
        title: str | None = None,
        published_on: date | None = None,
    ) -> FetchedPublication:
        """Загрузить публикацию по URL (HTML-страницу с PDF-вложениями или прямой PDF) и извлечь текст."""
        requested_url = canonicalize_url(url)
        response = self._get(requested_url)
        final_url = canonicalize_url(str(response.url))
        resolved_external_id = external_id or build_cbr_external_id(final_url)
        fetched_at = datetime.now(UTC)
        content_type = response.headers.get("content-type", "")

        # Вариант 1: ссылка сразу ведёт на PDF-документ (например, /Crosscut/LawActs/File/...)
        if _is_pdf_response(final_url, content_type, response.content):
            filename = _guess_filename(final_url, default_ext=".pdf")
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

            resolved_title = title or filename
            # Если текст извлечь не удалось, хешируем сырые байты PDF, чтобы не плодить дубли при повторе
            content_hash = (
                compute_content_hash(extracted_text)
                if extracted_text
                else hashlib.sha256(response.content).hexdigest()
            )
            return FetchedPublication(
                source=self.source_code,
                source_name=self.source_name,
                external_id=resolved_external_id,
                canonical_url=final_url,
                title=resolved_title,
                published_on=published_on,
                fetched_at=fetched_at,
                raw_html=None,
                attachments=(attachment,),
                extracted_text=extracted_text,
                content_hash=content_hash,
                extraction_status=extraction_status,
                extraction_error=extraction_error,
            )

        # Вариант 2: HTML-страница публикации (может содержать ссылки на PDF-вложения)
        raw_html = response.text
        html_text = extract_text_from_html(raw_html)
        resolved_title = title or extract_title_from_html(raw_html) or f"Публикация Банка России ({resolved_external_id})"
        resolved_date = _date_on_publication_page(raw_html) or published_on

        attachments: list[RawAttachment] = []
        text_parts: list[str] = [html_text] if html_text else []
        extraction_errors: list[str] = []

        attachment_urls = _extract_pdf_attachment_urls(raw_html, final_url)
        if len(attachment_urls) > self._max_attachments_per_doc:
            extraction_errors.append("Часть вложений превышает лимит загрузки. Проверьте оригинал.")
        for attachment_url in attachment_urls[: self._max_attachments_per_doc]:
            try:
                att_resp = self._get(attachment_url)
            except SourceFetchError as exc:
                # Временный сбой загрузки вложения (например, HTTP 503) — это ошибка попытки,
                # а не новая редакция документа: пробрасываем выше, чтобы не портить историю редакций.
                raise SourceFetchError(
                    f"Не удалось скачать вложение {attachment_url} для {final_url}: {exc}"
                ) from exc

            att_ct = att_resp.headers.get("content-type", "application/pdf")
            if not _is_pdf_response(attachment_url, att_ct, att_resp.content):
                raise SourceFetchError("Банк России вернул страницу вместо ожидаемого вложения PDF.")

            filename = _guess_filename(attachment_url, default_ext=".pdf")
            attachments.append(
                RawAttachment(
                    url=attachment_url,
                    filename=filename,
                    content_type="application/pdf",
                    content=att_resp.content,
                )
            )
            try:
                pdf_text = extract_text_from_pdf(att_resp.content)
                text_parts.append(f"[Вложение: {filename}]\n{pdf_text}")
            except PdfExtractionError as exc:
                extraction_errors.append(f"Вложение {filename}: {exc}")

        combined_text = normalize_text("\n\n".join(text_parts))
        extraction_status = "ok"
        extraction_error: str | None = None

        if extraction_errors:
            extraction_status = "needs_review"
            extraction_error = "; ".join(extraction_errors)
        elif not combined_text:
            extraction_status = "needs_review"
            extraction_error = "Не удалось извлечь текст со страницы публикации"

        content_hash = (
            compute_content_hash(combined_text)
            if combined_text
            else hashlib.sha256(raw_html.encode("utf-8")).hexdigest()
        )

        return FetchedPublication(
            source=self.source_code,
            source_name=self.source_name,
            external_id=resolved_external_id,
            canonical_url=final_url,
            title=resolved_title,
            published_on=resolved_date,
            fetched_at=fetched_at,
            raw_html=raw_html,
            attachments=tuple(attachments),
            extracted_text=combined_text,
            content_hash=content_hash,
            extraction_status=extraction_status,
            extraction_error=extraction_error,
        )
