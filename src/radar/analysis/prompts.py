"""Загрузка версионированных промптов и безопасное оборачивание недоверенных текстов (Issue #5).

Зачем выносить промпты в папку `prompt_templates/<prompt_version>/`:
1. Каждая карточка анализа и таблица метрик фиксируют точный `prompt_version` (например, `analysis-v1`).
2. Аналитик, техлид и ментор могут читать и ревьюить тексты промптов отдельно от Python-кода.
3. Все внешние тексты публикаций оборачиваются в явные XML-теги с экранированием закрывающих
   тегов для защиты от prompt injection (правило №3 `AGENTS.md`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from importlib.resources import files
from pathlib import Path

from radar.analysis.evidence import EvidencePacket, build_evidence_packet
from radar.analysis.processes import evidence_by_process, processes
from radar.analysis.schemas import ClassificationDraft, CompanyProfile, PublicationInput
from radar.regulation.schemas import ClauseSearchHit

SCREENING_PROMPT_VERSION = "analysis-v7"
EVIDENCE_PROMPT_VERSION = "analysis-v8"
OBLIGATION_PROMPT_VERSION = "analysis-v9"
RESCUE_PROMPT_VERSION = "analysis-v10"
INDEPENDENT_EVIDENCE_PROMPT_VERSION = "analysis-v11"
CHECKED_PROMPT_VERSION = "analysis-v12"
STATISTIC_GUARD_PROMPT_VERSION = "analysis-v13"
SEPARATE_ACTION_PROMPT_VERSION = "analysis-v14"
CARD_STAGE_PROMPT_VERSION = "analysis-v15"
ALTERNATE_PAIR_PROMPT_VERSION = "analysis-v16"
SCOPE_DISCLOSURE_PROMPT_VERSION = "analysis-v17"
RELATIVE_DEADLINE_PROMPT_VERSION = "analysis-v18"
COMPLAINT_WORKFLOW_PROMPT_VERSION = "analysis-v19"
PARAPHRASE_GUARD_PROMPT_VERSION = "analysis-v20"
TRUNCATED_SCOPE_PROMPT_VERSION = "analysis-v21"
GENRE_SCOPE_PROMPT_VERSION = "analysis-v22"
TRUNCATED_SCOPE_PROMPT_VERSIONS = frozenset({TRUNCATED_SCOPE_PROMPT_VERSION, GENRE_SCOPE_PROMPT_VERSION})
PARAPHRASE_GUARD_PROMPT_VERSIONS = TRUNCATED_SCOPE_PROMPT_VERSIONS | {PARAPHRASE_GUARD_PROMPT_VERSION}
COMPLAINT_WORKFLOW_PROMPT_VERSIONS = PARAPHRASE_GUARD_PROMPT_VERSIONS | {COMPLAINT_WORKFLOW_PROMPT_VERSION}
RELATIVE_DEADLINE_PROMPT_VERSIONS = COMPLAINT_WORKFLOW_PROMPT_VERSIONS | {RELATIVE_DEADLINE_PROMPT_VERSION}
SCOPE_DISCLOSURE_PROMPT_VERSIONS = RELATIVE_DEADLINE_PROMPT_VERSIONS | {SCOPE_DISCLOSURE_PROMPT_VERSION}
ALTERNATE_PAIR_PROMPT_VERSIONS = SCOPE_DISCLOSURE_PROMPT_VERSIONS | {ALTERNATE_PAIR_PROMPT_VERSION}
CARD_STAGE_PROMPT_VERSIONS = ALTERNATE_PAIR_PROMPT_VERSIONS | {CARD_STAGE_PROMPT_VERSION}
SEPARATE_ACTION_PROMPT_VERSIONS = CARD_STAGE_PROMPT_VERSIONS | {SEPARATE_ACTION_PROMPT_VERSION}
CHECKED_PROMPT_VERSIONS = SEPARATE_ACTION_PROMPT_VERSIONS | {
    CHECKED_PROMPT_VERSION,
    STATISTIC_GUARD_PROMPT_VERSION,
}
RECOVERY_PROMPT_VERSIONS = CHECKED_PROMPT_VERSIONS | {INDEPENDENT_EVIDENCE_PROMPT_VERSION}
OBLIGATION_PROMPT_VERSIONS = frozenset(
    {
        OBLIGATION_PROMPT_VERSION,
        RESCUE_PROMPT_VERSION,
        *RECOVERY_PROMPT_VERSIONS,
    }
)
EVIDENCE_PROMPT_VERSIONS = OBLIGATION_PROMPT_VERSIONS | {EVIDENCE_PROMPT_VERSION}
SCREENING_PROMPT_VERSIONS = EVIDENCE_PROMPT_VERSIONS | {SCREENING_PROMPT_VERSION}
PROCESS_PROMPT_VERSIONS = SCREENING_PROMPT_VERSIONS | {"analysis-v6"}
OPERATION_PROMPT_VERSIONS = PROCESS_PROMPT_VERSIONS | {"analysis-v5"}
RECALL_PROMPT_VERSIONS = OPERATION_PROMPT_VERSIONS | {"analysis-v4"}
GROUNDED_PROMPT_VERSIONS = RECALL_PROMPT_VERSIONS | {"analysis-v3"}
DEFAULT_PROMPT_VERSION = "analysis-v1"
DEFAULT_MAX_PUBLICATION_CHARS = 24_000

_SAFE_VERSION_RE = re.compile(r"^[a-zA-Z0-9._-]+$")


@dataclass(frozen=True)
class PromptBundle:
    """Набор системных промптов конкретной версии."""

    prompt_version: str
    classify_system: str
    map_system: str


def load_prompt_bundle(
    prompt_version: str = DEFAULT_PROMPT_VERSION,
    *,
    prompts_dir: str | Path | None = None,
) -> PromptBundle:
    """Загрузить версионированные промпты из пакета или указанного каталога."""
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

    base_dir = Path(prompts_dir) if prompts_dir is not None else files("radar.analysis") / "prompt_templates"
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
        escaped = pattern.sub(lambda m, tag=tag: f"&lt;{m.group(1)}{tag}&gt;", escaped)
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


_SENTENCE_BREAK = re.compile(
    r"(?<=[?!])\s+|\n(?=Настоящ(?:ее|ий|ая) )|"
    r"(?<!\b[\dЗ]\.)(?<!\bст\.)(?<!\bч\.)(?<!\bп\.)(?<=\.)\s+(?=[А-ЯЁA-Z0-9])"
)
_CONTEXT_BREAK = re.compile(_SENTENCE_BREAK.pattern + r"|(?<=\.)\s+(?=\()|(?<=[.!?]\))\s+")
_SHARE_MENU = re.compile(
    r"(?im)^Поделиться\s*\n(?:(?:ВКонтакте|Telegram|Макс|MAX|Одноклассники)[ \t]*\r?\n){2,}"
)
_NEWS_INTRO = re.compile(
    r"Банк России (?:разъяснил|напомнил|рассказал) (?:участникам рынка )?"
    r"(?:особенности|об особенностях|о порядке|о правилах) [^,;:\d.!?]+\.",
    re.IGNORECASE,
)
_CUSTOMER_ADVICE = re.compile(
    r"^(?:напишите|позвоните|обратитесь|подайте|сохраните|сообщите|предъявите|заполните)\b", re.IGNORECASE
)
_BANK_ACTION = re.compile(
    r"\b(?:банк|кредитная организация)\s+"
    r"(?:(?:не\s+)?(?:обязана?|должен|должна|вправе)\b|"
    r"(?:рассмотрит|рассматривает|зарегистрирует|регистрирует|ответит на|отвечает на)\s+"
    r"(?:заявление|обращение|жалобу|претензию)\b)",
    re.IGNORECASE,
)


def describes_bank_action(text: str) -> bool:
    """Признак для дополнительной проверки, сам по себе не доказывает связь с пунктом."""
    return "?" not in text and _BANK_ACTION.search(text) is not None


def is_customer_advice(text: str) -> bool:
    return bool(_CUSTOMER_ADVICE.match(text)) and not describes_bank_action(text)


def _split_with_notes(text: str) -> list[str]:
    """Не отделять срок от оговорки в том же примечании в скобках."""
    parts = []
    start = cursor = depth = 0
    for boundary in _CONTEXT_BREAK.finditer(text):
        for char in text[cursor : boundary.start()]:
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
        cursor = boundary.end()
        if not depth:
            parts.append(text[start : boundary.start()])
            start = cursor
    parts.append(text[start:])
    return parts


def publication_excerpts(
    publication: PublicationInput, max_chars: int, *, prompt_version: str = DEFAULT_PROMPT_VERSION
) -> dict[str, str]:
    """Пронумеровать фрагменты видимой модели части текста, сохраняя слова и числа."""
    text, truncated = _truncate_text(publication.text, max_chars=max_chars)
    parts = _split_with_notes(text) if prompt_version in RECALL_PROMPT_VERSIONS else _SENTENCE_BREAK.split(text)
    if truncated:
        # Хвост может обрываться перед условием или исключением.
        parts.pop()
    excerpts = {}
    for i, part in enumerate(parts, 1):
        if prompt_version in OPERATION_PROMPT_VERSIONS and (menu := _SHARE_MENU.search(part)):
            # В HTML ЦБ заголовок, кнопки и первое предложение часто сливаются.
            # Оставляем правило после меню, но не общее объявление о разъяснении.
            part = part[menu.end() :]
            if _NEWS_INTRO.fullmatch(" ".join(part.split())):
                continue
        if part.strip():
            excerpts[f"P{i}"] = " ".join(part.split())
    return excerpts


def _obligation_sentences(text: str) -> list[str]:
    """A news quote following a full stop is distinct from the preceding statistics."""
    return [
        segment
        for sentence in _split_with_notes(text)
        for segment in re.split(r"(?<=\.)\s+(?=«[А-ЯЁ])", sentence)
    ]


def mapping_evidence(
    publication: PublicationInput,
    candidates: Sequence[ClauseSearchHit],
    max_chars: int,
    *,
    prompt_version: str = EVIDENCE_PROMPT_VERSION,
) -> EvidencePacket:
    return build_evidence_packet(
        _SHARE_MENU.sub("\n\n", publication.text),
        publication.title,
        candidates,
        max_chars=max_chars,
        split_sentences=_obligation_sentences
        if prompt_version in OBLIGATION_PROMPT_VERSIONS
        else _split_with_notes,
        prioritize_obligations=prompt_version in OBLIGATION_PROMPT_VERSIONS,
        preserve_exceptions=prompt_version in CHECKED_PROMPT_VERSIONS,
        prioritize_card_stage=prompt_version in CARD_STAGE_PROMPT_VERSIONS,
        precontract_disclosure=prompt_version in SCOPE_DISCLOSURE_PROMPT_VERSIONS,
    )


def resolve_excerpt(ref: str, excerpts: Mapping[str, str], *, allow_pair: bool) -> str:
    """Раскрыть код или пару соседних кодов. Не склеивать разрозненные цитаты."""
    if ref in excerpts:
        return excerpts[ref]
    if allow_pair:
        # GigaChat иногда копирует метки ровно в виде [P4][P5] из запроса.
        code = r"P[1-9]\d{0,5}"
        labeled = re.fullmatch(rf"\[({code})\]\s+(.+)", ref, re.DOTALL)
        if labeled and labeled[1] in excerpts:
            source = excerpts[labeled[1]]
            # Иногда после кода модель повторяет текст без номера пункта.
            # При несовпадении слов доверять одному лишь коду нельзя.
            if " ".join(labeled[2].split()) in (source, re.sub(r"^\d+(?:\.\d+)*[.)]\s+", "", source)):
                return source
        bracketed = rf"\[{code}\](?:\s*(?:[-–—]\s*)?\[{code}\])?"
        if not re.fullmatch(rf"{bracketed}|{code}\s*[-–—]\s*{code}", ref):
            return ref
        codes = re.findall(code, ref)
        if len(codes) == 2 and int(codes[1][1:]) != int(codes[0][1:]) + 1:
            return ref
        if all(key in excerpts for key in codes):
            return " ".join(excerpts[key] for key in codes)
    # Дословные выдержки и неизвестные коды проверяются валидатором по оригиналу.
    return ref


def build_mapping_user_message(
    publication: PublicationInput,
    profile: CompanyProfile,
    candidates: Sequence[ClauseSearchHit],
    classification: ClassificationDraft,
    *,
    max_publication_chars: int = DEFAULT_MAX_PUBLICATION_CHARS,
    excerpts: Mapping[str, str] | None = None,
    allow_pair: bool = False,
    highlight_bank_actions: bool = False,
    align_processes: bool = False,
    evidence: EvidencePacket | None = None,
    obligation_check: bool = False,
    clause_first: bool = False,
) -> str:
    """Собрать пользовательское сообщение для шага 4 (RAG-сопоставление с пунктами)."""
    safe_profile = escape_xml_delimiters(
        profile.to_prompt_text(),
        tags=("company_profile", "publication", "regulation_clauses"),
    )
    pub_text, truncated = _truncate_text(publication.text, max_chars=max_publication_chars)
    instruction = "только дословные цитаты из обоих текстов"
    if clause_first and evidence is None:
        raise ValueError("При проверке отдельных пунктов нужны дословные выдержки.")
    if evidence is not None:
        # v10 displays the ranked P snippets with their candidate R snippets.
        # Keep all remaining P snippets in the shared publication appendix,
        # so the validator and storage use exactly the same evidence packet.
        paired_refs = (
            {ref for hit in candidates for ref in evidence.hints.get(hit.clause_id, ())}
            if clause_first
            else set()
        )
        pub_text = "\n".join(
            f"[{ref}] {text}" for ref, text in evidence.publication.items() if ref not in paired_refs
        )
        if clause_first and not pub_text:
            pub_text = "Все отобранные фрагменты приведены в блоках пунктов."
        instruction = (
            "Проверь каждый пункт отдельно. Для publication_quote укажи один код P, "
            "для clause_quote — один код R из конкретного пункта. Изучены не все фрагменты: "
            "отсутствие совпадения не доказывает неприменимость"
        )
        links = [
            f"{hit.clause_id}: {', '.join(evidence.hints.get(hit.clause_id, ()))}"
            for hit in candidates
            if evidence.hints.get(hit.clause_id)
        ]
        if clause_first:
            instruction += (
                ". Проверь все блоки по очереди и собери все подтверждённые пары. "
                "Тема предварительного поиска не ограничивает список пар. "
                "Можно выбрать P из блока другого пункта или приложения, если он точнее. "
                "Код R выбирай только из проверяемого пункта"
            )
        elif links:
            instruction += ". Возможные фрагменты для проверки (не вывод): " + "; ".join(links)
        if obligation_check:
            instruction += (
                ". Подсказки — только маршрут поиска: сравни каждый пункт со всем текстом, "
                "а не только с основной темой. Отдельно проверь, кто исполняет действие и кто "
                "лишь инициирует его. Если подтверждён только этап или условие процесса, "
                "рассмотри его для ручной проверки, не объявляй обязанностью компании"
            )
        truncated = False
    elif excerpts is not None:
        actions = [
            key for key, text in excerpts.items() if highlight_bank_actions and describes_bank_action(text)
        ]
        pub_text = "\n".join(
            f"[контекст] {text}"
            if ((align_processes or actions) and "?" in text) or (actions and is_customer_advice(text))
            else f"[{key}] {text}"
            for key, text in excerpts.items()
        )
        instruction = (
            "укажи в publication_quote только код фрагмента без скобок, в clause_quote дословную цитату пункта"
        )
        if allow_pair:
            instruction = (
                "укажи в publication_quote код фрагмента или два соседних кода через дефис, "
                "в clause_quote дословную цитату пункта"
            )
        hints = []
        suggested: set[str] = set()
        if align_processes:
            process_evidence = evidence_by_process(
                {ref: text for ref, text in excerpts.items() if not actions or not is_customer_advice(text)}
            )
            for hit in candidates:
                for process in sorted(processes(hit.text)):
                    if refs := process_evidence.get(process):
                        hints.append(f"{hit.clause_id} ({process}) — {', '.join(refs[:5])}")
                        suggested.update(refs[:5])
            if hints:
                instruction += (
                    ". Сначала проверь возможные связи пунктов и фрагментов: "
                    + ". ".join(hints)
                    + ". Подсказки не доказывают связь. Проверь исполнителя и действие по обеим цитатам"
                )
        if actions and not hints:
            instruction += (
                ". Фрагменты с действием банка: "
                + ", ".join(actions)
                + ". Выбери один подходящий код. Фрагменты без кода служат только контекстом"
            )
            if len(actions) == 1:
                instruction += f'. Для этого действия укажи "publication_quote": "{actions[0]}"'
            instruction += ". Если прямого совпадения с пунктом нет, верни пустой matches"
        elif len(actions) == 1 and actions[0] in suggested:
            instruction += f'. Если подходит это действие банка, укажи "publication_quote": "{actions[0]}"'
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
    topic, reason = classification.topic, classification.reason
    if obligation_check:
        tags = ("publication", "clause", "company_profile", "regulation_clauses", "preliminary_classification")
        safe_profile, safe_source, safe_title, safe_text, topic, reason = (
            escape_xml_delimiters(value, tags=tags)
            for value in (safe_profile, safe_source, safe_title, safe_text, topic, reason)
        )

    clause_blocks: list[str] = []
    for hit in candidates:
        safe_process = escape_xml_delimiters(hit.process, tags=("clause", "regulation_clauses"))
        clause_text = (
            hit.text
            if evidence is None
            else "\n".join(
                f"[{ref}] {snippet}" for ref, snippet in evidence.clause.get(hit.clause_id, {}).items()
            )
        )
        safe_clause_text = escape_xml_delimiters(
            clause_text,
            tags=("clause", "regulation_clauses")
            if evidence is None
            else (
                "clause",
                "regulation_clauses",
                "publication",
                "company_profile",
                "preliminary_classification",
            ),
        )
        clause_id, regulation_version = hit.clause_id, hit.regulation_version
        if clause_first:
            assert evidence is not None
            refs = evidence.hints.get(hit.clause_id, ())
            suggestions = "\n".join(f"[{ref}] {evidence.publication[ref]}" for ref in refs)
            suggestions = escape_xml_delimiters(
                suggestions,
                tags=(
                    "clause",
                    "regulation_clauses",
                    "publication",
                    "company_profile",
                    "preliminary_classification",
                ),
            )
            safe_clause_text = (
                f"Выдержки из пункта регламента:\n{safe_clause_text}\n"
                "Возможные выдержки из публикации для сравнения (не подтверждение):\n"
                f"{suggestions or '(в приложении)'}"
            )
            clause_id, safe_process, regulation_version = (
                escape(value, quote=True) for value in (clause_id, hit.process, regulation_version)
            )
        clause_blocks.append(
            f'<clause clause_id="{clause_id}" process="{safe_process}" '
            f'regulation_version="{regulation_version}" score="{hit.score:.4f}">\n'
            f"{safe_clause_text}\n"
            "</clause>"
        )

    clauses_xml = "\n\n".join(clause_blocks) if clause_blocks else "(кандидаты не найдены)"
    published_str = publication.published_on.isoformat() if publication.published_on else "не указана"
    truncation_note = "\n[ПРИМЕЧАНИЕ: текст публикации сокращён по лимиту длины]" if truncated else ""

    company_block = f"<company_profile>\n{safe_profile}\n</company_profile>\n\n"
    preliminary_block = (
        "<preliminary_classification>\n"
        f"Тема: {topic}\n"
        f"Предварительное решение: {classification.decision} (confidence={classification.confidence:.2f})\n"
        f"Причина: {reason}\n"
        "</preliminary_classification>\n\n"
    )
    publication_block = (
        "<publication>\n"
        f"Источник: {safe_source}\n"
        f"Дата публикации: {published_str}\n"
        f"Заголовок: {safe_title}\n"
        f"Текст:\n{safe_text}{truncation_note}\n"
        "</publication>\n\n"
    )
    regulation_block = f"<regulation_clauses>\n{clauses_xml}\n</regulation_clauses>\n\n"
    ordered_blocks = (
        regulation_block + publication_block + preliminary_block
        if clause_first
        else preliminary_block + publication_block + regulation_block
    )
    return (
        company_block
        + ordered_blocks
        + (
            "Сопоставь публикацию с пунктами из <regulation_clauses>, выпиши короткую сводку "
            f"и {instruction}. Верни строго JSON."
        )
    )


def _truncate_text(text: str, *, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    return text[:max_chars], True
