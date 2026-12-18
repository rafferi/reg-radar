import type { PublicationResponse } from './publicationResponse';

export const cards = [
  {
    "id": "contract-1",
    "revision": 1,
    "title": "Учебный пример 1",
    "source": "training",
    "source_name": "Учебный источник",
    "source_url": "https://example.org/1",
    "published_on": null,
    "processing_status": "pending",
    "decision": null,
    "summary": null,
    "topic": null,
    "reason": null,
    "regulation_version": null,
    "matches": []
  },
  {
    "id": "contract-2",
    "revision": 1,
    "title": "Учебный пример 2",
    "source": "training",
    "source_name": "Учебный источник",
    "source_url": "https://example.org/2",
    "published_on": null,
    "processing_status": "failed",
    "decision": null,
    "summary": null,
    "topic": null,
    "reason": "Не удалось завершить анализ. Повторите попытку.",
    "regulation_version": null,
    "matches": []
  },
  {
    "id": "contract-3",
    "revision": 1,
    "title": "Учебный пример 3",
    "source": "training",
    "source_name": "Учебный источник",
    "source_url": "https://example.org/3",
    "published_on": null,
    "processing_status": "completed",
    "decision": "needs_review",
    "summary": null,
    "topic": null,
    "reason": "У PDF отсутствует текстовый слой",
    "regulation_version": null,
    "matches": []
  },
  {
    "id": "contract-4",
    "revision": 1,
    "title": "Учебный пример 4",
    "source": "training",
    "source_name": "Учебный источник",
    "source_url": "https://example.org/4",
    "published_on": null,
    "processing_status": "completed",
    "decision": "irrelevant",
    "summary": null,
    "topic": null,
    "reason": "Документ касается пенсионных фондов.",
    "regulation_version": null,
    "matches": []
  },
  {
    "id": "contract-5",
    "revision": 1,
    "title": "Учебный пример 5",
    "source": "training",
    "source_name": "Учебный источник",
    "source_url": "https://example.org/5",
    "published_on": "2026-12-01",
    "processing_status": "completed",
    "decision": "relevant",
    "summary": "Меняется периодичность выгрузки.",
    "topic": "Отчётность",
    "reason": null,
    "regulation_version": "training-credit-v1",
    "matches": [
      {
        "clause_id": "4.2",
        "process": "Выгрузка данных по корпоративным кредитам",
        "publication_quote": "после каждого изменения сведений в договоре",
        "clause_quote": "Команда отчётности формирует выгрузку данных по корпоративным кредитам в последний рабочий день месяца.",
        "action": "Уточнить участие в пилоте и проверить частоту выгрузки."
      }
    ]
  }
] satisfies PublicationResponse[];
