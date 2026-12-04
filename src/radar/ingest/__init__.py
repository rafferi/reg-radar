"""Модуль сбора публикаций, извлечения текста и хранения истории редакций (Issue #3)."""

from radar.ingest.base import PublicationLink, SourceAdapter, SourceFetchError
from radar.ingest.cbr import (
    DEFAULT_CBR_SECTION_URL,
    CbrAdapter,
    build_cbr_external_id,
    parse_cbr_listing_html,
    parse_cbr_rss,
)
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
)
from radar.ingest.schemas import (
    ExtractionStatus,
    FetchedPublication,
    IngestAttemptRecord,
    IngestItemResult,
    IngestOutcome,
    IngestRunReport,
    PublicationRecord,
    RawAttachment,
    RevisionRecord,
)
from radar.ingest.service import IngestService
from radar.ingest.storage import FileArtifactStore, PublicationRepository

__all__ = [
    "DEFAULT_CBR_SECTION_URL",
    "CbrAdapter",
    "ExtractionStatus",
    "FetchedPublication",
    "FileArtifactStore",
    "IngestAttemptRecord",
    "IngestItemResult",
    "IngestOutcome",
    "IngestRunReport",
    "IngestService",
    "PdfExtractionError",
    "PublicationLink",
    "PublicationRecord",
    "PublicationRepository",
    "RawAttachment",
    "RevisionRecord",
    "SourceAdapter",
    "SourceFetchError",
    "build_cbr_external_id",
    "canonicalize_url",
    "compute_content_hash",
    "extract_official_publication_date",
    "extract_text_from_html",
    "extract_text_from_pdf",
    "extract_title_from_html",
    "normalize_text",
    "parse_cbr_listing_html",
    "parse_cbr_rss",
    "parse_publication_date",
]
