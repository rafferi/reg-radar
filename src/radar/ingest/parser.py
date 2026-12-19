"""Утилиты извлечения текста (HTML, PDF), нормализации URL, дат и хеширования (Issue #3)."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from radar.ingest.pdf_ocr import (
    PdfExtractionError,
    damaged_text,
    normalize_act_numbers,
    recognize_pages,
    usable_recognition,
)

_RUSSIAN_MONTHS: dict[str, int] = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}

_DATE_DMY_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_DATE_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_RU_TEXT_RE = re.compile(
    r"\b(\d{1,2})\s+(" + "|".join(_RUSSIAN_MONTHS.keys()) + r")\s+(\d{4})\b",
    re.IGNORECASE,
)

# Метки даты официального опубликования (имеют приоритет над датой акта и датой регистрации)
_OFFICIAL_PUB_DATE_LABEL_RE = re.compile(
    r"(?:"
    r"официальн(?:о|ое)\s+опубликован(?:о|ие)"
    r"|дата\s+(?:официального\s+)?опубликовани[яе]"
    r"|дата\s+публикации"
    r"|опубликовано"
    r")\s*[:—–-]?\s*([^\n;]{1,40})",
    re.IGNORECASE,
)

# Параметры отслеживания, не влияющие на идентичность документа
_TRACKING_QUERY_PARAMS = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
})

# Теги, которые удаляем при извлечении основного текста из HTML
_NOISE_TAGS = ("script", "style", "noscript", "svg", "iframe", "nav", "footer", "header")


def normalize_text(text: str) -> str:
    """Нормализовать переводы строк и лишние пробелы, сохранив структуру абзацев."""
    unified = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in unified.split("\n")]
    non_empty_blocks: list[str] = []
    previous_blank = False
    for line in lines:
        if not line:
            if not previous_blank and non_empty_blocks:
                non_empty_blocks.append("")
            previous_blank = True
        else:
            non_empty_blocks.append(line)
            previous_blank = False
    return "\n".join(non_empty_blocks).strip()


def compute_content_hash(text: str) -> str:
    """Вычислить SHA-256 хеш нормализованного текста редакции."""
    normalized = normalize_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def canonicalize_url(url: str, *, base_url: str | None = None) -> str:
    """Привести URL публикации к каноническому виду для устойчивой дедупликации."""
    resolved = urljoin(base_url, url.strip()) if base_url else url.strip()
    parts = urlsplit(resolved)
    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    if scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    elif scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]

    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if key.lower() not in _TRACKING_QUERY_PARAMS
    ]
    filtered_query.sort()
    query = urlencode(filtered_query)

    return urlunsplit((scheme, netloc, path, query, ""))


def parse_publication_date(raw: str | None) -> date | None:
    """Извлечь дату публикации из строк формата DD.MM.YYYY, YYYY-MM-DD, '1 декабря 2026' или RFC 2822."""
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    iso_match = _DATE_ISO_RE.search(cleaned)
    if iso_match:
        year, month, day = map(int, iso_match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass

    dmy_match = _DATE_DMY_RE.search(cleaned)
    if dmy_match:
        day, month, year = map(int, dmy_match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass

    ru_match = _DATE_RU_TEXT_RE.search(cleaned)
    if ru_match:
        day = int(ru_match.group(1))
        month = _RUSSIAN_MONTHS[ru_match.group(2).lower()]
        year = int(ru_match.group(3))
        try:
            return date(year, month, day)
        except ValueError:
            pass

    try:
        parsed_dt: datetime = parsedate_to_datetime(cleaned)
        return parsed_dt.date()
    except (TypeError, ValueError):
        return None


def extract_official_publication_date(raw: str | None) -> date | None:
    """Извлечь дату именно из поля «Официально опубликовано» / «Дата опубликования» / «Дата публикации».

    Игнорирует более ранние даты в тексте (дату принятия акта, дату регистрации в Минюсте и т.п.).
    """
    if not raw:
        return None
    normalized = normalize_text(raw)
    if not normalized:
        return None

    for match in _OFFICIAL_PUB_DATE_LABEL_RE.finditer(normalized):
        parsed = parse_publication_date(match.group(1))
        if parsed is not None:
            return parsed
    return None


def extract_title_from_html(html: str) -> str | None:
    """Извлечь заголовок публикации из HTML (с приоритетом h1 -> og:title -> title)."""
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    if h1:
        text = normalize_text(h1.get_text(" ", strip=True))
        if text:
            return text

    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        text = normalize_text(str(og_title["content"]))
        if text:
            return text

    if soup.title:
        text = normalize_text(soup.title.get_text(" ", strip=True))
        if text:
            return text

    return None


def extract_text_from_html(html: str) -> str:
    """Извлечь очищенный текст публикации из HTML-страницы."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(_NOISE_TAGS):
        tag.decompose()

    # Предпочитаем основной контейнер контента, если он есть на странице ЦБ
    container = (
        soup.find("main")
        or soup.find("article")
        or soup.find(attrs={"class": re.compile(r"(landing-text|content|document|news-content)", re.IGNORECASE)})
        or soup.body
        or soup
    )
    raw_text = container.get_text("\n", strip=True)
    return normalize_text(raw_text)


def extract_text_from_pdf(data: bytes) -> str:
    """Сохранить текст читаемых страниц и распознать только проблемные страницы."""
    if not data:
        raise PdfExtractionError("Пустой PDF-файл")

    page_texts: list[str] = []
    damaged: list[int] = []
    try:
        reader = PdfReader(BytesIO(data))
        for index, page in enumerate(reader.pages):
            try:
                cleaned = normalize_text(page.extract_text() or "")
            except (PdfReadError, ValueError, TypeError, LookupError):
                # Повреждённый шрифт может мешать чтению видимой страницы.
                cleaned = ""
            # У скана иногда есть текстовый слой только с номером страницы.
            number_only = (
                cleaned.isdecimal() and "/Resources" in page and "/XObject" in page["/Resources"]
            )
            if damaged_text(cleaned) or number_only or (not cleaned and "/Contents" in page):
                damaged.append(index)
            page_texts.append(cleaned)
    except Exception as exc:
        raise PdfExtractionError("Не удалось прочитать структуру PDF.") from exc

    if damaged:
        recognized = recognize_pages(data, damaged)
        for index, text in zip(damaged, recognized, strict=True):
            text = normalize_text(text)
            if not usable_recognition(page_texts[index], text):
                raise PdfExtractionError(f"Не удалось достоверно прочитать страницу {index + 1} PDF.")
            page_texts[index] = normalize_act_numbers(text)

    full_text = "\n\n".join(text for text in page_texts if text)
    if not full_text:
        raise PdfExtractionError("PDF не содержит текстового слоя (вероятно, скан — требуется ручная проверка)")
    return full_text


def sanitize_filename(name: str, *, default: str = "attachment.bin") -> str:
    """Очистить имя файла для безопасного сохранения на диск (в том числе на Windows)."""
    basename = PurePosixPath(name.replace("\\", "/")).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", basename).strip("._")
    return cleaned or default
