"""Модуль загрузки, версионирования и индексации внутреннего регламента (Issue #2)."""

from radar.regulation.embeddings import (
    EmbeddingError,
    GigaChatEmbedder,
    LocalHashEmbedder,
    LocalOnnxEmbedder,
    TextEmbedder,
)
from radar.regulation.parser import (
    RegulationParseError,
    compute_content_hash,
    extract_regulation_title,
    parse_regulation_markdown,
)
from radar.regulation.schemas import (
    Clause,
    ClauseSearchHit,
    RegulationStatus,
    RegulationVersion,
)
from radar.regulation.store import (
    RegulationIndexingError,
    RegulationStore,
    RegulationStoreError,
)

__all__ = [
    "Clause",
    "ClauseSearchHit",
    "EmbeddingError",
    "GigaChatEmbedder",
    "LocalHashEmbedder",
    "LocalOnnxEmbedder",
    "RegulationIndexingError",
    "RegulationParseError",
    "RegulationStatus",
    "RegulationStore",
    "RegulationStoreError",
    "RegulationVersion",
    "TextEmbedder",
    "compute_content_hash",
    "extract_regulation_title",
    "parse_regulation_markdown",
]
