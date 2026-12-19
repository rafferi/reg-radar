import type { Publication, RegulationVersion, SourceStatus } from '../types/api';
import type { PublicationResponse } from '../types/publicationResponse';

export const API_BASE = (import.meta.env?.VITE_API_BASE_URL || '/api').replace(/\/$/, '');
export const isDemo = () => sessionStorage.getItem('radar-mode') === 'demo';
export const errorText = (error: unknown) => error instanceof Error ? error.message : 'Не удалось выполнить запрос';

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}
async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const upload = path === '/regulations' && init.method === 'POST';
  const timeout = AbortSignal.timeout(upload ? 300000 : 20000);
  const signal = init.signal ? AbortSignal.any([init.signal, timeout]) : timeout;
  let response: Response;
  try {
    response = await fetch(API_BASE + path, {
      ...init, signal,
      headers: { Accept: 'application/json, text/markdown', ...init.headers },
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    if (timeout.aborted) throw new ApiError(upload ? 'Истекло время индексации. Проверьте список версий и журнал API: при первой загрузке скачивается модель ONNX.' : 'API не ответил вовремя. Проверьте состояние сервера.', 504);
    throw new ApiError('Нет соединения с API. Проверьте запуск бэкенда (docker compose ps) и доступность /api/health.', 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const message = typeof body?.error?.message === 'string' ? body.error.message :
      [502, 503, 504].includes(response.status) ? 'API недоступен (' + response.status + '). Проверьте запуск бэкенда и /api/health.' :
      response.status === 404 ? 'Маршрут или запись недоступны (404)' :
      'Сервер вернул ошибку ' + response.status;
    throw new ApiError(message, response.status);
  }
  return response;
}
export async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init);
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('API вернул неожиданный формат ответа. Проверьте адрес сервера.');
  }
  return response.json() as Promise<T>;
}
function array<T>(value: T[]): T[] {
  if (!Array.isArray(value)) throw new Error('API вернул некорректный список');
  return value;
}
export function toPublication(p: PublicationResponse): Publication {
  if (!p || typeof p.id !== 'string' || typeof p.title !== 'string' || !Array.isArray(p.matches))
    throw new Error('Некорректная карточка публикации');
  return { ...p, published_on: p.published_on ?? '', summary: p.summary ?? '',
    regulation_version: p.regulation_version ?? '' };
}
export interface Settings {
  interval_seconds: number;
  timezone: string;
  sources: string[];
  notifications_enabled: boolean;
}
export interface Notification {
  id: string; publication_id: string; title: string; created_at: string;
  read: boolean; revision?: number; decision?: string; reason?: string;
}
export interface Job { job_id: string; status: 'pending' | 'running' | 'completed' | 'failed'; error: string | null }
const patch = (body: unknown): RequestInit => ({
  method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});
export const api = {
  publications: async (signal?: AbortSignal) => array(await json<PublicationResponse[]>('/publications', { signal })).map(toPublication),
  publication: async (id: string, revision?: string, version?: string) => {
    const query = new URLSearchParams();
    if (revision) query.set('revision', revision);
    if (version) query.set('regulation_version', version);
    return toPublication(await json<PublicationResponse>('/publications/' + encodeURIComponent(id) + (query.size ? '?' + query : '')));
  },
  sources: async (signal?: AbortSignal) => array(await json<SourceStatus[]>('/sources/status', { signal })),
  regulations: async (signal?: AbortSignal) => array(await json<RegulationVersion[]>('/regulations', { signal })),
  regulation: (version: string, signal?: AbortSignal) => json<RegulationVersion>('/regulations/' + encodeURIComponent(version), { signal }),
  upload: (name: string, version: string, markdown: string) => {
    const form = new FormData();
    form.append('name', name); form.append('version', version);
    form.append('file', new Blob([markdown], { type: 'text/markdown;charset=utf-8' }), 'regulation.md');
    return json<RegulationVersion>('/regulations', { method: 'POST', body: form });
  },
  settings: () => json<Settings>('/settings'),
  saveSettings: (settings: Settings) => json<Settings>('/settings', patch(settings)),
  notifications: async () => array(await json<Notification[]>('/notifications')),
  readNotification: (id: string) => json<Notification>('/notifications/' + encodeURIComponent(id) + '/read', { method: 'PATCH' }),
  collect: () => json<Job>('/publications/collect', { method: 'POST' }),
  job: (id: string) => json<Job>('/jobs/' + encodeURIComponent(id)),
  report: async (from: string, to: string) => {
    const response = await request('/reports?' + new URLSearchParams({ from, to }));
    if (!response.headers.get('content-type')?.includes('text/markdown')) throw new Error('API не вернул Markdown');
    return response.blob();
  },
};
