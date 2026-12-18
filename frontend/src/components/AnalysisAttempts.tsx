import { useEffect, useState } from 'react';
import type { Publication } from '../types/api';
import { ApiError, errorText, json } from '../utils/apiClient';

type Attempt = { finished_at: string; status: string; error?: string };

export default function AnalysisAttempts({ publication, refresh }: {
  publication: Publication; refresh: () => void;
}) {
  const { id, revision, regulation_version, processing_status } = publication;
  const path = '/publications/' + encodeURIComponent(id);
  const query = '?' + new URLSearchParams({ revision: String(revision), regulation_version });
  const [history, setHistory] = useState<Attempt[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    setError('');

    json<Attempt[]>(path + '/attempts' + query).then(data => {
      if (alive) setHistory(data);
    }).catch(e => {
      if (alive && !(e instanceof ApiError && e.status === 409)) setError(errorText(e));
    });
    return () => { alive = false; };
  }, [path, query, processing_status]);

  async function retry() {
    setBusy(true);
    try {
      await json(path + '/retry' + query, { method: 'POST' });
      refresh();
    } catch (e) { setError(errorText(e)); }
    finally { setBusy(false); }
  }

  if (!history.length && !error) return null;
  return <section className="glass-card analysis-attempts detail-section">
    {processing_status === 'failed' && history.at(-1)?.status === 'failed' &&
      <button type="button" disabled={busy} className="glass-button-secondary" onClick={retry}>
        {busy ? 'Отправляем…' : 'Повторить анализ'}
      </button>}
    {error && <p role="alert" className="text-error">{error}</p>}
    {!!history.length && <details>
      <summary className="cursor-pointer">Попытки анализа ({history.length})</summary>
      <ol>{history.map((item, i) => <li key={i}>
        {new Date(item.finished_at).toLocaleString('ru-RU')} · {item.status === 'completed' ? 'Готово' : 'Ошибка'} {item.error}
      </li>)}</ol>
    </details>}
  </section>;
}
