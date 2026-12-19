"""Public Read-only Official Internet Portal of Legal Information source."""
from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import PurePosixPath
from typing import Any, Self

import httpx
from bs4 import BeautifulSoup

from radar.ingest.base import PublicationLink, SourceFetchError
from radar.ingest.parser import PdfExtractionError, compute_content_hash, extract_text_from_pdf
from radar.ingest.schemas import FetchedPublication, RawAttachment

_ORIGIN = "https://publication.pravo.gov.ru"
_NUMBER = re.compile(r"[0-9]{16}")
_DOCUMENT_PATH = re.compile(r"/document/(?:view/)?([0-9]{16})/?", re.I)
_PDF_LIMIT = 50 * 1024 * 1024
_JSON_LIMIT = 4 * 1024 * 1024


def _number_from_url(url: str) -> str:
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL:
        raise SourceFetchError("Invalid official publication URL") from None
    match = _DOCUMENT_PATH.fullmatch(target.path)
    if not (target.scheme == "https" and target.host == "publication.pravo.gov.ru"
            and not target.userinfo and target.port in (None, 443) and match):
        raise SourceFetchError("Expected an official HTTPS document URL")
    return match[1]


def _item(row: Any) -> PublicationLink:
    if not isinstance(row, dict):
        raise SourceFetchError("Malformed Pravo listing row")
    number = row.get("eoNumber")
    stamp = row.get("publishDateShort")
    heading = row.get("complexName") or row.get("title")
    if not (isinstance(number, str) and _NUMBER.fullmatch(number)
            and isinstance(heading, str) and heading.strip() and isinstance(stamp, str)):
        raise SourceFetchError("Incomplete Pravo publication metadata")
    try:
        day = date.fromisoformat(stamp.partition("T")[0])
    except ValueError:
        raise SourceFetchError("Invalid official Pravo publication date") from None
    title = " ".join(BeautifulSoup(heading, "html.parser").get_text(" ", strip=True).split())
    if not title:
        raise SourceFetchError("Empty Pravo publication title")
    return PublicationLink(url=f"{_ORIGIN}/document/{number}", external_id=f"pravo-{number}",
                           title=title, published_on=day)


class PravoAdapter:
    source_code = "pravo"
    source_name = "Официальный интернет-портал правовой информации"

    def __init__(self, *, http_client: httpx.Client | None = None, timeout_seconds: float = 25):
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=timeout_seconds, trust_env=False)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        if self._owns_client:
            self._client.close()

    def _get(self, path: str, params: dict[str, str | int], limit: int) -> bytes:
        try:
            with self._client.stream("GET", _ORIGIN + path, params=params, follow_redirects=False) as r:
                r.raise_for_status()
                result = bytearray()
                for part in r.iter_bytes():
                    if len(result) + len(part) > limit:
                        raise SourceFetchError(f"Pravo response exceeds size limit for {path}")
                    result.extend(part)
                return bytes(result)
        except httpx.HTTPError as exc:
            raise SourceFetchError(f"Pravo {path}: {type(exc).__name__}") from exc

    def _json(self, path: str, params: dict[str, str | int]) -> dict:
        import json

        try:
            payload = json.loads(self._get(path, params, _JSON_LIMIT))
        except (ValueError, UnicodeError) as exc:
            raise SourceFetchError("Pravo did not return valid JSON") from exc
        if not isinstance(payload, dict):
            raise SourceFetchError("Unexpected Pravo JSON shape")
        return payload

    def discover_links(self, *, since: date | None = None, until: date | None = None,
                       limit: int | None = None) -> list[PublicationLink]:
        if since and until and since > until:
            raise ValueError("since must not be later than until")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        params: dict[str, str | int] = {"PageSize": 100}
        if since is None and until is None:
            params["PeriodType"] = "daily"
        elif since is not None and since == until:
            params.update(PeriodType="day", Date=since.isoformat())
        else:
            if since:
                params["PublishDateFrom"] = since.isoformat()
            if until:
                params["PublishDateTo"] = until.isoformat()
        seen: dict[str, PublicationLink] = {}
        expected: tuple[int, int] | None = None
        for index in range(1, 101):
            page = self._json("/api/Documents", {**params, "Index": index})
            count, pages, current = (page.get(k) for k in ("itemsTotalCount", "pagesTotalCount", "currentPage"))
            rows = page.get("items")
            if not all(type(n) is int and n >= 0 for n in (count, pages, current)) or not isinstance(rows, list):
                raise SourceFetchError("Malformed Pravo pagination metadata")
            if count == 0 and index == 1 and not rows and pages <= 1 and current <= 1:
                return []
            if current != index or not (index <= pages <= 100) or not (0 < len(rows) <= 100):
                raise SourceFetchError("Incomplete Pravo page traversal")
            if expected is not None and expected != (count, pages):
                raise SourceFetchError("Pravo listing changed while traversing pages; retry")
            expected = (count, pages)
            for row in rows:
                link = _item(row)
                if ((since and link.published_on < since) or (until and link.published_on > until)):
                    raise SourceFetchError("Pravo returned a date outside the requested range")
                if link.url in seen:
                    raise SourceFetchError("Duplicate publication in Pravo listing; retry")
                seen[link.url] = link
            if index == pages:
                if len(seen) != count:
                    raise SourceFetchError("Pravo listing count does not match traversal")
                return list(seen.values())[:limit]
        raise SourceFetchError("Pravo listing exceeded maximum pages")

    def fetch_publication(self, url: str, *, external_id: str | None = None,
                          title: str | None = None, published_on: date | None = None) -> FetchedPublication:
        number = _number_from_url(url)
        payload = self._json("/api/Document", {"eoNumber": number})
        link = _item(payload)
        if link.external_id != f"pravo-{number}" or (external_id and external_id != link.external_id):
            raise SourceFetchError("Pravo returned another publication")
        if published_on is not None and published_on != link.published_on:
            raise SourceFetchError("Pravo listing and document dates disagree")
        # A separate archive body is not yet supported; never silently mark it complete.
        pdf_path = "/file/pdf"
        pdf = self._get(pdf_path, {"eoNumber": number}, _PDF_LIMIT)
        if not pdf.startswith(b"%PDF-"):
            raise SourceFetchError("Pravo returned no PDF body")
        filename = PurePosixPath(f"{number}.pdf").name
        error = None
        try:
            extracted = extract_text_from_pdf(pdf)
            if not extracted.strip():
                error = "Empty Pravo PDF text"
        except PdfExtractionError as exc:
            extracted, error = "", str(exc)
        if payload.get("zipFileLength"):
            error = (error + "; " if error else "") + "Separate official ZIP is not supported"
        return FetchedPublication(
            source=self.source_code, source_name=self.source_name, external_id=link.external_id,
            canonical_url=link.url, title=link.title, published_on=link.published_on,
            attachments=(RawAttachment(url=f"{_ORIGIN}{pdf_path}?eoNumber={number}", filename=filename,
                                       content_type="application/pdf", content=pdf),),
            extracted_text=extracted,
            content_hash=compute_content_hash(extracted) if extracted.strip() and not error
            else hashlib.sha256(pdf).hexdigest(),
            extraction_status="needs_review" if error else "ok", extraction_error=error,
        )
