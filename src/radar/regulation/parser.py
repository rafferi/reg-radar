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

# Открывающие границы fenced-блоков кода по CommonMark:
# - для обратных кавычек info-string не может содержать обратную кавычку (`);
# - для тильд допустима любая info-string.
_OPEN_BACKTICK_FENCE_RE = re.compile(r"^(`{3,})([^`]*)$")
_OPEN_TILDE_FENCE_RE = re.compile(r"^(~{3,})(.*)$")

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

# Пронумерованный пункт прямо в тексте раздела с составным номером ("4.2.", "4.2.1.", "п. 4.2."):
# - "4.2. Бухгалтер готовит выгрузку..."
# - "**4.2.** Бухгалтер готовит выгрузку..."
# - "п. 4.2.1. Срок проверки — 1 рабочий день."
# - "4.3." (отдельная строка без текста — начнёт пункт и упадёт с ошибкой, если текста не будет)
_INLINE_CLAUSE_RE = re.compile(
    r"^(?P<bold>\*\*)?"
    r"(?:(?:п\.?|пункт)\s*)?"
    r"(?P<clause_id>[1-9]\d{0,2}(?:\.\d{1,3})+)"
    r"\.?"
    r"(?P<bold_end>\*\*)?"
    r"(?:(?:[\s:\-–—]+)(?P<body_start>.*))?$",
    re.IGNORECASE,
)

# Верхнеуровневый пункт вида "1. Текст..." / "**1.** Текст..." / "п. 1. Текст..." / "3."
# (распознаётся только без отступа на верхнем уровне раздела, чтобы не путать
# с вложенными нумерованными списками внутри пункта).
_TOP_LEVEL_INLINE_CLAUSE_RE = re.compile(
    r"^(?P<bold>\*\*)?"
    r"(?:(?:п\.?|пункт)\s*)?"
    r"(?P<clause_id>[1-9]\d{0,2})\."
    r"(?P<bold_end>\*\*)?"
    r"(?:(?:[\s:\-–—]+)(?P<body_start>.*))?$",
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
    owner_level: int  # Уровень заголовка пункта (или его родительского раздела для inline-пункта)
    lines: list[str] = field(default_factory=list)
    has_body_content: bool = False
    pending_subheadings: list[tuple[int, str]] = field(default_factory=list)
    in_nested_list: bool = False


def compute_content_hash(markdown_text: str) -> str:
    """Посчитать SHA-256 отпечаток регламента (с нормализацией переводов строк).

    Нормализация `\\r\\n` -> `\\n` гарантирует, что один и тот же файл даст
    одинаковый хеш и на Windows, и на Linux.
    """
    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def extract_regulation_title(markdown_text: str) -> str | None:
    """Извлечь название регламента из первого заголовка первого уровня (`# ...`)."""
    code_fence: tuple[str, int] | None = None
    for raw_line in markdown_text.splitlines():
        code_fence, is_code_line = _update_code_fence(raw_line, code_fence)
        if is_code_line or _leading_indent_columns(raw_line) >= 4:
            continue
        match = _HEADING_RE.match(raw_line.lstrip(" "))
        if match and len(match.group(1)) == 1:
            title = _strip_outer_bold(match.group(2)).strip()
            if title:
                return title
    return None


def parse_regulation_markdown(markdown_text: str) -> list[Clause]:
    """Разобрать Markdown-текст регламента в список пронумерованных `Clause`.

    Поддерживает заголовки с номерами пунктов (`## 4.2 Подготовка отчёта`),
    непронумерованные подзаголовки внутри пункта (`### Срок`), составные пункты
    в тексте (`4.2. Текст...`) и смешанную верхнеуровневую нумерацию (`1.` -> `1.1.` -> `2.`),
    отличая её от вложенных нумерованных списков.

    Raises:
        RegulationParseError: если текст пуст, нет ни одного пронумерованного пункта,
            найден пункт без текста или обнаружен дубликат номера пункта.
    """
    if not markdown_text or not markdown_text.strip():
        raise RegulationParseError("Текст регламента пуст.")

    normalized_text = markdown_text.replace("\r\n", "\n").replace("\r", "\n")

    clauses: list[Clause] = []
    seen_ids: set[str] = set()
    # Храним (название_раздела, префикс_ветки_нумерации_или_None),
    # чтобы пронумерованный заголовок (например, "4.1") наследовался только своей веткой ("4.1.*").
    section_titles: dict[int, tuple[str, str | None]] = {}
    document_title: str | None = None
    current_clause: _DraftClause | None = None
    code_fence: tuple[str, int] | None = None
    # Состояние верхнеуровневой строчной нумерации в текущем разделе ("1." -> "1.1." -> "2.").
    top_level_inline_active = False
    last_top_level_num = 0

    def finalize_clause(draft: _DraftClause, *, allow_empty_container: bool) -> None:
        if not draft.has_body_content:
            if allow_empty_container:
                # Например, "## 4. Отчётность" (возможно с промежуточным непронумерованным
                # подзаголовком без текста) сразу перед "### 4.1 Сбор данных".
                for sub_level, sub_title in draft.pending_subheadings:
                    section_titles[sub_level] = (sub_title, None)
                return
            raise RegulationParseError(f"Пункт '{draft.clause_id}' не содержит текста.")

        body = "\n".join(draft.lines).strip()
        if not body:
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

    def resolve_section_context(
        clause_id: str,
        *,
        max_level: int | None = None,
    ) -> tuple[str | None, int]:
        """Вернуть (подходящее название родительского раздела, его уровень)."""
        for lvl in sorted(section_titles, reverse=True):
            if max_level is not None and lvl >= max_level:
                continue
            title, branch_prefix = section_titles[lvl]
            if branch_prefix is None or clause_id.startswith(f"{branch_prefix}."):
                return title, lvl
        if document_title is not None:
            return document_title, 1
        return None, 0

    def append_body_line(line_text: str) -> None:
        if current_clause is None:
            return
        current_clause.lines.append(line_text)
        if line_text.strip():
            current_clause.has_body_content = True
            current_clause.pending_subheadings.clear()

    for raw_line in normalized_text.splitlines():
        # Учитываем символ и длину границы блока кода по правилам CommonMark:
        # строка "```" внутри блока из "````" не закрывает его.
        code_fence, is_code_line = _update_code_fence(raw_line, code_fence)
        if is_code_line:
            append_body_line(raw_line.rstrip())
            continue

        # По правилам CommonMark строка с отступом >= 4 пробелов (или табом) —
        # это indented code block, а НЕ заголовок и НЕ новый пункт регламента.
        indent_cols = _leading_indent_columns(raw_line)
        if indent_cols >= 4:
            append_body_line(raw_line.rstrip())
            continue

        stripped_left = raw_line.lstrip(" ")

        # 1. Проверяем, является ли строка заголовком Markdown (# .. ######).
        heading_match = _HEADING_RE.match(stripped_left)
        if heading_match:
            level = len(heading_match.group(1))
            raw_title = _strip_outer_bold(heading_match.group(2)).strip()

            if level == 1 and document_title is None and raw_title:
                document_title = raw_title

            clause_match = _match_heading_clause(raw_title, level=level)

            # Непронумерованный подзаголовок глубже уровня текущего пункта (как заголовочного
            # "## 4.1 Отчёт", так и строчного "4.2. Подготовить отчёт" под разделом уровня 2)
            # остаётся частью этого пункта, чтобы текст под ним ("До пятницы") не терялся.
            if (
                clause_match is None
                and current_clause is not None
                and level > current_clause.owner_level
            ):
                current_clause.lines.append(raw_line.rstrip())
                if not current_clause.has_body_content and raw_title:
                    current_clause.pending_subheadings.append((level, raw_title))
                continue

            if current_clause is not None:
                # Пустой заголовок считается родительским контейнером ТОЛЬКО если за ним
                # идёт более глубокий нумерованный заголовок из ЕГО ветки нумерации
                # (например, "## 4." -> "### 4.1", но НЕ "## 4.1" -> "### 9.2").
                is_parent_container = (
                    current_clause.heading_level is not None
                    and level > current_clause.heading_level
                    and clause_match is not None
                    and clause_match[0].startswith(f"{current_clause.clause_id}.")
                )
                finalize_clause(current_clause, allow_empty_container=is_parent_container)
                current_clause = None

            # Новый заголовок раздела/пункта сбрасывает строчный верхнеуровневый режим.
            top_level_inline_active = False
            last_top_level_num = 0

            # Сбрасываем заголовки текущего и более глубоких уровней.
            for lvl in list(section_titles):
                if lvl >= level:
                    del section_titles[lvl]

            if clause_match is not None:
                clause_id, heading_title = clause_match
                if heading_title:
                    process = heading_title
                    section_titles[level] = (heading_title, clause_id)
                else:
                    parent_title, _ = resolve_section_context(clause_id, max_level=level)
                    process = parent_title or f"Пункт {clause_id}"

                current_clause = _DraftClause(
                    clause_id=clause_id,
                    process=process,
                    heading_level=level,
                    owner_level=level,
                )
            elif raw_title:
                # Обычный заголовок раздела без номера пункта (например, "## Раздел 4. Отчётность").
                section_titles[level] = (raw_title, None)
            continue

        # 2. Проверяем, не начинается ли пронумерованный пункт прямо в тексте:
        # - составные номера ("4.2. ...", "4.2.1. ...", "4.3.", "п. 4.2. ...");
        # - верхнеуровневые номера ("1. ...", "2. ...") строго без отступа (indent == 0),
        #   включая возврат к верхнему уровню в смешанной нумерации ("1." -> "1.1." -> "2.").
        inline_match = _INLINE_CLAUSE_RE.match(stripped_left)
        matched_top_level_num: int | None = None
        if inline_match is None and indent_cols == 0:
            candidate_single = _TOP_LEVEL_INLINE_CLAUSE_RE.match(stripped_left)
            if candidate_single is not None:
                candidate_num = int(candidate_single.group("clause_id"))
                if current_clause is None or (
                    current_clause.heading_level is None
                    and "." not in current_clause.clause_id
                ):
                    inline_match = candidate_single
                    matched_top_level_num = candidate_num
                elif (
                    top_level_inline_active
                    and current_clause.heading_level is None
                    and not current_clause.in_nested_list
                    and candidate_num > last_top_level_num
                ):
                    inline_match = candidate_single
                    matched_top_level_num = candidate_num
                elif (
                    top_level_inline_active
                    and current_clause.heading_level is None
                    and "." in current_clause.clause_id
                    and candidate_num == 1
                ):
                    # Внутри составного подпункта (например, "1.1.") начался вложенный
                    # нумерованный список с "1." — оставляем его частью текста подпункта.
                    current_clause.in_nested_list = True

        if inline_match is not None:
            inline_id = inline_match.group("clause_id")
            if current_clause is not None:
                is_child_of_heading = (
                    current_clause.heading_level is not None
                    and inline_id.startswith(f"{current_clause.clause_id}.")
                )
                finalize_clause(current_clause, allow_empty_container=is_child_of_heading)

            if matched_top_level_num is not None:
                top_level_inline_active = True
                last_top_level_num = max(last_top_level_num, matched_top_level_num)

            body_start = (inline_match.group("body_start") or "").strip()
            # Если жирный шрифт открылся перед номером ("**4.2. Заголовок.** Текст"),
            # но не закрылся сразу после номера, возвращаем открывающие "**" к тексту.
            if body_start and inline_match.group("bold") and not inline_match.group("bold_end"):
                body_start = f"**{body_start}"

            parent_title, parent_level = resolve_section_context(inline_id)
            process = parent_title or f"Пункт {inline_id}"
            current_clause = _DraftClause(
                clause_id=inline_id,
                process=process,
                heading_level=None,
                owner_level=parent_level,
                lines=[body_start] if body_start else [],
                has_body_content=bool(body_start),
            )
            continue

        # 3. Обычная строка текста — дописываем её в текущий открытый пункт.
        append_body_line(raw_line.rstrip())

    if current_clause is not None:
        finalize_clause(current_clause, allow_empty_container=False)

    if not clauses:
        raise RegulationParseError(
            "В регламенте не найдено ни одного пронумерованного пункта. "
            "Используйте заголовки вида '## 4.2 Название процесса' или пункты вида '4.2. Текст пункта'."
        )

    return clauses


def _leading_indent_columns(raw_line: str) -> int:
    """Посчитать ширину начального отступа строки в колонках по правилам CommonMark."""
    cols = 0
    for ch in raw_line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _update_code_fence(
    raw_line: str,
    current_fence: tuple[str, int] | None,
) -> tuple[tuple[str, int] | None, bool]:
    """Отследить границы fenced-блоков кода по правилам CommonMark.

    Возвращает `(новое_состояние_границы, относится_ли_строка_к_блоку_кода)`.
    """
    indent_cols = _leading_indent_columns(raw_line)
    stripped_left = raw_line.lstrip(" ")

    if current_fence is None:
        if indent_cols < 4:
            backtick_match = _OPEN_BACKTICK_FENCE_RE.match(stripped_left)
            if backtick_match:
                return ("`", len(backtick_match.group(1))), True
            tilde_match = _OPEN_TILDE_FENCE_RE.match(stripped_left)
            if tilde_match:
                return ("~", len(tilde_match.group(1))), True
        return None, False

    fence_char, fence_len = current_fence
    if indent_cols < 4:
        closing_candidate = stripped_left.rstrip(" \t")
        if len(closing_candidate) >= fence_len and set(closing_candidate) == {fence_char}:
            return None, True

    return current_fence, True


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
