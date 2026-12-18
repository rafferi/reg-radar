// Статусы обработки публикации
export type ProcessingStatus = 'pending' | 'completed' | 'failed';

// Решение о релевантности (null пока не обработано)
export type Decision = 'relevant' | 'irrelevant' | 'needs_review' | null;

// Один затронутый пункт внутреннего регламента
export interface Match {
  clause_id: string;              // номер пункта, например "4.2"
  process: string;                // название процесса
  publication_quote: string;      // цитата из нормативной публикации
  clause_quote: string;           // цитата из регламента
  action: string;                 // рекомендуемое действие
}

// Публикация (ответ GET /publications/{id})
export interface Publication {
  id: string;
  revision: number;
  title: string;
  source: string;                 // код источника: "cbr" или "pravo"
  source_name: string;            // человекочитаемое имя: "Банк России"
  source_url: string;
  published_on: string;           // ISO дата "2026-12-01"
  processing_status: ProcessingStatus;
  decision: Decision;
  summary: string;
  reason?: string | null;
  topic?: string | null;
  regulation_version: string;
  matches: Match[];
}

// Статус источника (ответ GET /sources/status)
export interface SourceStatus {
  source: string;
  source_name: string;
  last_success: string | null;    // ISO datetime или null
  last_attempt: string | null;           // ISO datetime
  error: string | null;           // текст ошибки или null
}

// Статус версии регламента
export type RegulationStatus = 'indexing' | 'active' | 'inactive' | 'failed';

// Один пункт регламента
export interface RegulationClause {
  clause_id: string;
  process: string;
  text: string;
}

// Версия регламента
export interface RegulationVersion {
  name: string;
  version: string;
  status: RegulationStatus;
  is_active: boolean;
  clause_count: number;
  created_at: string;
  error_message: string | null;
  clauses?: RegulationClause[];
}