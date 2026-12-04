"""Загрузка версионированных промптов и безопасное оборачивание недоверенных текстов (Issue #5).

Зачем выносить промпты в папку `prompts/<prompt_version>/`:
1. Каждая карточка анализа и таблица метрик фиксируют точный `prompt_version` (например, `analysis-v1`).
2. Аналитик, техлид и ментор могут читать и ревьюить тексты промптов отдельно от Python-кода.
3. Все внешние тексты публикаций оборачиваются в явные XML-теги с экранированием закрывающих
   тегов для защиты от prompt injection (правило №3 `AGENTS.md`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re

from radar.analysis.schemas import ClassificationDraft, CompanyProfile, PublicationInput
from radar.regulation.schemas import ClauseSearchHit

DEFAULT_PROMPT_VERSION = "analysis-v1"
DEFAULT_MAX_PUBLICATION_CHARS = 24_000

_SAFE_VERSION_RE = re.compile(r"^[a-zA-Z0-9._-]+$")


@dataclass(frozen=True)
class PromptBundle:
    """Набор системных промптов конкретной версии."""

    prompt_version: str
    classify_system: str
    map_system: str


def default_prompts_dir() -> Path:
    """Найти корневую директорию `prompts/` рядом с репозиторием."""
    # src/radar/analysis/prompts.py -> корень репозитория на 3 уровня выше `src/`.
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "prompts"


def load_prompt_bundle(
    prompt_version: str = DEFAULT_PROMPT_VERSION,
    *,
    prompts_dir: str | Path | None = None,
) -> PromptBundle:
    """Загрузить версионированные системные промпты из `prompts/<prompt_version>/`."""
    clean_version = prompt_version.strip()
    if (
        not clean_version
        or clean_version in (".", "..")
        or ".." in clean_version
        or not _SAFE_VERSION_RE.match(clean_version)
    ):
        raise ValueError(
            f"Некорректный идентификатор prompt_version: '{prompt_version}'. "
            "Допустимы только латинские буквы, цифры, '.', '_' и '-'."
        )

    base_dir = Path(prompts_dir) if prompts_dir is not None else default_prompts_dir()
    version_dir = base_dir / clean_version
    classify_path = version_dir / "classify_system.txt"
    map_path = version_dir / "map_system.txt"

    if not classify_path.is_file() or not map_path.is_file():
        raise FileNotFoundError(
            f"Не найдены файлы промптов версии '{clean_version}' в каталоге '{version_dir}'."
        )

    classify_system = classify_path.read_text(encoding="utf-8").strip()
    map_system = map_path.read_text(encoding="utf-8").strip()
    if not classify_system or not map_system:
        raise ValueError(f"Файлы промптов версии '{clean_version}' не должны быть пустыми.")

    return PromptBundle(
        prompt_version=clean_version,
        classify_system=classify_system,
        map_system=map_system,
    )


def escape_xml_delimiters(text: str, *, tags: Sequence[str]) -> str:
    """Экранировать попытки закрыть или подделать служебные XML-теги внутри недоверенных данных."""
    escaped = text
    for tag in tags:
        pattern = re.compile(rf"<\s*(/?)\s*{re.escape(tag)}\b[^>]*>", re.IGNORECASE)
        escaped = pattern.sub(lambda m: f"&lt;{m.group(1)}{tag}&gt;", escaped)
    return escaped


def build_classify_user_message(
    publication: PublicationInput,
    profile: CompanyProfile,
    *,
    max_publication_chars: int = DEFAULT_MAX_PUBLICATION_CHARS,
) -> str:
    """Собрать пользовательское сообщение для шага 2 (Классификация)."""
    safe_profile = escape_xml_delimiters(
        profile.to_prompt_text(),
        tags=("company_profile", "publication"),
    )
    pub_text, truncated = _truncate_text(publication.text, max_chars=max_publication_chars)
    safe_source = escape_xml_delimiters(publication.source, tags=("publication", "company_profile"))
    safe_title = escape_xml_delimiters(publication.title, tags=("publication", "company_profile"))
    safe_text = escape_xml_delimiters(pub_text, tags=("publication", "company_profile"))

    published_str = publication.published_on.isoformat() if publication.published_on else "не указана"
    truncation_note = (
        "\n[ПРИМЕЧАНИЕ: текст публикации сокращён по лимиту длины; при сомнении выбери needs_review]"
        if truncated
        else ""
    )

    return (
        "<company_profile>\n"
        f"{safe_profile}\n"
        "</company_profile>\n\n"
        "<publication>\n"
        f"Источник: {safe_source}\n"
        f"Дата публикации: {published_str}\n"
        f"Заголовок: {safe_title}\n"
        f"Текст:\n{safe_text}{truncation_note}\n"
        "</publication>\n\n"
        "Определи тему и релевантность публикации профилю компании. Верни строго JSON."
    )


def build_mapping_user_message(
    publication: PublicationInput,
    profile: CompanyProfile,
    candidates: Sequence[ClauseSearchHit],
    classification: ClassificationDraft,
    *,
    max_publication_chars: int = DEFAULT_MAX_PUBLICATION_CHARS,
) -> str:
    """Собрать пользовательское сообщение для шага 4 (RAG-сопоставление с пунктами)."""
    safe_profile = escape_xml_delimiters(
        profile.to_prompt_text(),
        tags=("company_profile", "publication", "regulation_clauses"),
    )
    pub_text, truncated = _truncate_text(publication.text, max_chars=max_publication_chars)
    safe_source = escape_xml_delimiters(
        publication.source,
        tags=("publication", "regulation_clauses", "company_profile"),
    )
    safe_title = escape_xml_delimiters(
        publication.title,
        tags=("publication", "regulation_clauses", "company_profile"),
    )
    safe_text = escape_xml_delimiters(
        pub_text,
        tags=("publication", "regulation_clauses", "company_profile"),
    )

    clause_blocks: list[str] = []
    for hit in candidates:
        safe_process = escape_xml_delimiters(hit.process, tags=("clause", "regulation_clauses"))
        safe_clause_text = escape_xml_delimiters(hit.text, tags=("clause", "regulation_clauses"))
        clause_blocks.append(
            f'<clause clause_id="{hit.clause_id}" process="{safe_process}" '
            f'regulation_version="{hit.regulation_version}" score="{hit.score:.4f}">\n'
            f"{safe_clause_text}\n"
            "</clause>"
        )

    clauses_xml = "\n\n".join(clause_blocks) if clause_blocks else "(кандидаты не найдены)"
    published_str = publication.published_on.isoformat() if publication.published_on else "не указана"
    truncation_note = (
        "\n[ПРИМЕЧАНИЕ: текст публикации сокращён по лимиту длины]"
        if truncated
        else ""
    )

    return (
        "<company_profile>\n"
        f"{safe_profile}\n"
        "</company_profile>\n\n"
        "<preliminary_classification>\n"
        f"Тема: {classification.topic}\n"
        f"Предварительное решение: {classification.decision} (confidence={classification.confidence:.2f})\n"
        f"Причина: {classification.reason}\n"
        "</preliminary_classification>\n\n"
        "<publication>\n"
        f"Источник: {safe_source}\n"
        f"Дата публикации: {published_str}\n"
        f"Заголовок: {safe_title}\n"
        f"Текст:\n{safe_text}{truncation_note}\n"
        "</publication>\n\n"
        "<regulation_clauses>\n"
        f"{clauses_xml}\n"
        "</regulation_clauses>\n\n"
        "Сопоставь публикацию с пунктами из <regulation_clauses>, выпиши короткую сводку "
        "и только дословные цитаты из обоих текстов. Верни строго JSON."
    )


def _truncate_text(text: str, *, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    return text[:max_chars], True
