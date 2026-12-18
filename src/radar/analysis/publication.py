"""Публичный ответ для ленты и карточки. Метаданные источника берём из БД."""
from radar.analysis.schemas import AnalysisResult


def publication_response(result: AnalysisResult, *, source: str, source_name: str) -> dict:
    if not source.strip() or not source_name.strip():
        raise ValueError("Нужны код и название источника")
    card = result.to_card_dict()
    # Внутренний текст исключения может содержать URL, ключи или пути.
    return {
        "id": card["id"],
        "revision": card["revision"],
        "title": card["title"],
        "source": source.strip(),
        "source_name": source_name.strip(),
        "source_url": card["source_url"],
        "published_on": card["published_on"],
        "processing_status": result.processing_status,
        "decision": result.decision,
        "summary": result.summary if result.processing_status == "completed" else None,
        "topic": result.topic if result.processing_status == "completed" else None,
        "reason": ("Не удалось завершить анализ. Повторите попытку."
                   if result.processing_status == "failed" else result.reason),
        "regulation_version": result.regulation_version,
        "matches": card["matches"],
    }
