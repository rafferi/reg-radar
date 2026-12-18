"""Локальное распознавание повреждённых страниц русскоязычных PDF Банка России."""

import json
import os
import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

_WORDS = re.compile(r"[A-Za-zА-Яа-яЁё]+")
_RUSSIAN = re.compile(r"[А-Яа-яЁё]")
_LATIN = re.compile(r"[a-zA-Z]")
_BROKEN = re.compile(r"[\ufffd\x00-\x08\x0b\x0e-\x1f\ue000-\uf8ff]")
_ACT_NUMBER = re.compile(
    r"(?<!\S)(?:\.?[NМ][29]|№)[ \t\n]+(\d{1,6})[ \t]*-[ \t]*(ФЗ|ФКЗ|У|П|И)\b"
)


class PdfExtractionError(RuntimeError):
    """Полный и пригодный для анализа текст получить не удалось."""


def damaged_text(text: str) -> bool:
    """Ищем массовое смешение алфавитов внутри слов, а не соседство «Банк» и «SWIFT»."""
    if len(_BROKEN.findall(text)) >= max(3, len(text) // 100):
        return True
    words = _WORDS.findall(text)
    mixed = sum(1 for word in words if _RUSSIAN.search(word) and _LATIN.search(word))
    return mixed >= 3 and mixed * 5 >= len(words)


def usable_recognition(original: str, text: str) -> bool:
    """Не заменять страницу одиночной надписью с печати или ещё одним битым слоем."""
    if damaged_text(text) or len(re.findall(r"[А-Яа-яЁё]{3,}", text)) < 2:
        return False
    letters = sum(c.isalpha() for c in text)
    return letters >= 12 and letters * 2 >= sum(c.isalpha() for c in original)


def normalize_act_numbers(text: str) -> str:
    """Исправить чтение знака № только перед реквизитами акта, сохраняя его цифры."""
    return _ACT_NUMBER.sub(r"№ \1-\2", text)


def recognize_pages(data: bytes, indices: list[int]) -> list[str]:
    """Одна локальная операция Windows OCR на документ. Номера страниц отсчитываются от нуля."""
    if sys.platform != "win32" or os.getenv("RADAR_PDF_OCR", "auto").strip().lower() == "off":
        raise PdfExtractionError("Для чтения PDF нужно локальное распознавание на русском языке.")
    if len(data) > 32 * 1024 * 1024 or len(indices) > 100:
        raise PdfExtractionError("Превышен лимит локального распознавания PDF.")

    # Исключаем из окружения дочернего процесса ключи SDK и настройки БД.
    env = {
        key: os.environ[key]
        for key in ("SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
        if key in os.environ
    }
    env["RADAR_OCR_PAGES"] = ",".join(map(str, indices))
    shell = Path(env.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        # Команда фиксирована. Имена файлов и содержимое PDF в неё не подставляются.
        script = files("radar.ingest").joinpath("windows_ocr.ps1").read_text(encoding="utf-8")
        result = subprocess.run(
            [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=60,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        pages = [json.loads(line) for line in result.stdout.splitlines()]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise PdfExtractionError("Не удалось выполнить локальное распознавание PDF.") from exc
    if len(pages) != len(indices) or not all(isinstance(text, str) for text in pages):
        raise PdfExtractionError("Распознавание вернуло неполный результат.")
    return pages
