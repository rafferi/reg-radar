import type { Match, Publication, SourceStatus } from './api';

// Формат HTTP до преобразования в представление интерфейса.
type Common = Pick<Publication, 'id' | 'revision' | 'title' | 'source' | 'source_name' | 'source_url'> & {
  published_on: string | null;
  summary: string | null;
  topic: string | null;
  reason: string | null;
  regulation_version: string | null;
};

export type PublicationResponse = Common & (
  | { processing_status: 'pending' | 'failed'; decision: null; matches: [] }
  | { processing_status: 'completed'; decision: 'irrelevant'; matches: [] }
  | { processing_status: 'completed'; decision: 'needs_review'; matches: Match[] }
  | { processing_status: 'completed'; decision: 'relevant'; regulation_version: string; matches: [Match, ...Match[]] }
);

export type SourceResponse = Omit<SourceStatus, 'last_attempt'> & { last_attempt: string | null };
