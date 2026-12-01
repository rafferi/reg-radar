"""Парсер Markdown-регламента на пронумерованные пункты (Issue #2).

Задача парсера — аккуратно разрезать исходный Markdown-файл на список объектов
`Clause` (номер пункта, название процесса, точный текст), не теряя формулировки
для последующей проверки цитат в Issue #5 и отлавливая ошибки разметки
(пустые пункты, дубликаты номеров, отсутствие нумерации).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re

from radar.regulation.schemas import Clause

# Заголовок Markdown: от 1 до 6 решёток, пробел и текст заголовка.
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")

# Номер пункта в заголовке, например:
# - "4.2 Подготовка ежемесячного отчёта"
# - "4.2.1 — Проверка полей"
# - "п. 4.2. Подготовка отчёта"
# - "4. Общие положения" (одиночное число с точкой)
# - "**4.2.** Подготовка отчёта"
_HEADING_CLAUSE_RE = re.compile(
    r"^(?:\*\*)?"
    r"(?:(?P<prefix>п\.?|пункт)\s*)?"
    r"(?P<clause_id>[1-9]\d{0,2}(?:\.\d{1,3})+|[1-9]\d{0,2}(?=\.(?:\s|$)))"
    r"\.?"
    r"(?:\*\*)?"
    r"(?:[\s:\-–—]+(?P<title>.*))?$",
    re.IGNORECASE,
)

# Одиночный номер пункта после слова "п." / "Пункт" без точки: "Пункт 4 Подготовка".
_HEADING_EXPLICIT_SINGLE_RE = re.compile(
    r"^(?:\*\*)?"
    r"(?:п\.?|пункт)\s*"
    r"(?P<clause_id>[1-9]\d{0,2})"
    r"\.?"
    r"(?:\*\*)?"
    r"(?:[\s:\-–—]+(?P<title>.*))?$",
    re.IGNORECASE,
)

# Пронумерованный пункт прямо в тексте раздела (обязательно составной номер
# с точкой вроде "4.2." или "4.2.1.", чтобы не путать с обычным списком "1. ..."):
# - "4.2. Бухгалтер готовит выгрузку..."
# - "**4.2.** Бухгалтер готовит выгрузку..."
# - "п. 4.2.1. Срок проверки — 1 рабочий день."
_INLINE_CLAUSE_RE = re.compile(
    r"^(?P<bold>\*\*)?"
    r"(?:(?:п\.?|пункт)\s*)?"
    r"(?P<clause_id>[1-9]\d{0,2}(?:\.\d{1,3})+)"
    r"\.?"
    r"(?P<bold_end>\*\*)?"
    r"(?:\s+|[\-–—:]\s*)"
    r"(?P<body_start>.+)$",
    re.IGNORECASE,
)


class RegulationParseError(ValueError):
    """Ошибка разбора Markdown-регламента (некорректная структура, дубликат или пустой пункт)."""


@dataclass
class _DraftClause:
    """Промежуточный черновик пункта, пока мы собираем его строки из Markdown."""

    clause_id: str
    process: str
    heading_level: int | None  # 1..6, если пункт начался с заголовка; None, если в тексте
    lines: list[str] = field(default_factory=list)


def compute_content_hash(markdown_text: str) -> str:
    """Посчитать SHA-256 отпечаток регламента (с нормализацией переводов строк).

    Нормализация `\\r\\n` -> `\\n` гарантирует, что один и тот же файл даст
    одинаковый хеш и на Windows, и на Linux.
    """
    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def extract_regulation_title(markdown_text: str) -> str | None:
    """Извлечь название регламента из первого заголовка первого уровня (`# ...`)."""
    in_code_block = False
    for raw_line in markdown_text.splitlines():
        if raw_line.lstrip().startswith(("```", "~~~")):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        match = _HEADING_RE.match(raw_line.strip())
        if match and len(match.group(1)) == 1:
            title = _strip_outer_bold(match.group(2)).strip()
            if title:
                return title
    return None


def parse_regulation_markdown(markdown_text: str) -> list[Clause]:
    """Разобрать Markdown-текст регламента в список пронумерованных `Clause`.

    Поддерживает два популярных формата оформления регламентов:
    1. Заголовки с номерами пунктов (`## 4.2 Подготовка отчёта`, `### 4.2.1 ...`).
    2. Заголовки разделов (`## Подготовка отчёта`) с пунктами в тексте (`4.2. Текст...`).

    Raises:
        RegulationParseError: если текст пуст, нет ни одного пронумерованного пункта,
            найден пункт без текста или обнаружен дубликат номера пункта.
    """
    if not markdown_text or not markdown_text.strip():
        raise RegulationParseError("Текст регламента пуст.")

    normalized_text = markdown_text.replace("\r\n", "\n").replace("\r", "\n")

    clauses: list[Clause] = []
    seen_ids: set[str] = set()
    section_titles: dict[int, str] = {}
    document_title: str | None = None
    current_clause: _DraftClause | None = None
    in_code_block = False

    def finalize_clause(draft: _DraftClause, *, allow_empty_container: bool) -> None:
        body = "\n".join(draft.lines).strip()
        if not body:
            if allow_empty_container:
                # Например, "## 4. Отчётность" сразу перед "### 4.1 Сбор данных" —
                # это заголовок-контейнер раздела, а не забытый пустой пункт.
                return
            raise RegulationParseError(f"Пункт '{draft.clause_id}' не содержит текста.")

        if draft.clause_id in seen_ids:
            raise RegulationParseError(
                f"Обнаружен дубликат номера пункта '{draft.clause_id}'. "
                "Каждый пункт регламента должен иметь уникальный номер."
            )

        seen_ids.add(draft.clause_id)
        clauses.append(
            Clause(
                clause_id=draft.clause_id,
                process=draft.process,
                text=body,
            )
        )

    def nearest_section_title(max_level: int | None = None) -> str | None:
        candidates = [
            lvl
            for lvl in section_titles
            if max_level is None or lvl < max_level
        ]
        if not candidates:
            return document_title
        return section_titles[max(candidates)]

    for raw_line in normalized_text.splitlines():
        stripped_left = raw_line.lstrip()

        # Не путаем комментарии `# ...` внутри блоков кода ```...``` с заголовками Markdown.
        if stripped_left.startswith(("```", "~~~")):
            in_code_block = not in_code_block
            if current_clause is not None:
                current_clause.lines.append(raw_line.rstrip())
            continue

        if in_code_block:
            if current_clause is not None:
                current_clause.lines.append(raw_line.rstrip())
            continue

        # 1. Проверяем, является ли строка заголовком Markdown (# .. ######).
        heading_match = _HEADING_RE.match(stripped_left)
        if heading_match:
            level = len(heading_match.group(1))
            raw_title = _strip_outer_bold(heading_match.group(2)).strip()

            if level == 1 and document_title is None and raw_title:
                document_title = raw_title

            if current_clause is not None:
                is_parent_container = (
                    current_clause.heading_level is not None
                    and level > current_clause.heading_level
                )
                finalize_clause(current_clause, allow_empty_container=is_parent_container)
                current_clause = None

            # Сбрасываем заголовки текущего и более глубоких уровней.
            for lvl in list(section_titles):
                if lvl >= level:
                    del section_titles[lvl]

            clause_match = _match_heading_clause(raw_title, level=level)
            if clause_match is not None:
                clause_id, heading_title = clause_match
                if heading_title:
                    process = heading_title
                    section_titles[level] = heading_title
                else:
                    process = nearest_section_title(max_level=level) or f"Пункт {clause_id}"

                current_clause = _DraftClause(
                    clause_id=clause_id,
                    process=process,
                    heading_level=level,
                )
            elif raw_title:
                # Обычный заголовок раздела без номера пункта (например, "## Раздел 4. Отчётность").
                section_titles[level] = raw_title
            continue

        # 2. Проверяем, не начинается ли пронумерованный пункт прямо в тексте ("4.2. Текст...").
        indent = len(raw_line) - len(stripped_left)
        inline_match = _INLINE_CLAUSE_RE.match(stripped_left) if indent < 4 else None
        if inline_match is not None:
            inline_id = inline_match.group("clause_id")
            can_start_inline = (
                current_clause is None
                or current_clause.heading_level is None
                or inline_id.startswith(f"{current_clause.clause_id}.")
            )
            if can_start_inline:
                if current_clause is not None:
                    is_parent_heading = (
                        current_clause.heading_level is not None
                        and inline_id.startswith(f"{current_clause.clause_id}.")
                    )
                    finalize_clause(current_clause, allow_empty_container=is_parent_heading)

                body_start = inline_match.group("body_start").strip()
                # Если жирный шрифт открылся перед номером ("**4.2. Заголовок.** Текст"),
                # но не закрылся сразу после номера, возвращаем открывающие "**" к тексту.
                if inline_match.group("bold") and not inline_match.group("bold_end"):
                    body_start = f"**{body_start}"

                process = nearest_section_title() or f"Пункт {inline_id}"
                current_clause = _DraftClause(
                    clause_id=inline_id,
                    process=process,
                    heading_level=None,
                    lines=[body_start],
                )
                continue

        # 3. Обычная строка текста — дописываем её в текущий открытый пункт.
        if current_clause is not None:
            current_clause.lines.append(raw_line.rstrip())

    if current_clause is not None:
        finalize_clause(current_clause, allow_empty_container=False)

    if not clauses:
        raise RegulationParseError(
            "В регламенте не найдено ни одного пронумерованного пункта. "
            "Используйте заголовки вида '## 4.2 Название процесса' или пункты вида '4.2. Текст пункта'."
        )

    return clauses


def _strip_outer_bold(text: str) -> str:
    """Убрать внешнюю обёртку `**...**` вокруг всего заголовка, если она есть."""
    cleaned = text.strip()
    if cleaned.startswith("**") and cleaned.endswith("**") and cleaned.count("**") == 2:
        return cleaned[2:-2].strip()
    return cleaned


def _match_heading_clause(raw_title: str, *, level: int) -> tuple[str, str] | None:
    """Проверить, является ли заголовок пронумерованным пунктом регламента.

    Заголовок H1 (`# ...`) считаем общим названием документа, если только он не
    начинается явно с составного номера вроде `# 1.1 ...`.
    """
    match = _HEADING_CLAUSE_RE.match(raw_title)
    if match is None and level >= 2:
        match = _HEADING_EXPLICIT_SINGLE_RE.match(raw_title)

    if match is None:
        return None

    clause_id = match.group("clause_id")
    if level == 1 and "." not in clause_id:
        return None

    title = (match.group("title") or "").strip()
    return clause_id, title
