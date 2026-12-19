import { formatRelativeTime } from '../utils/format';
import type { SourceStatus } from '../types/api';
export default function SourceIndicator({sourceName,status}:{sourceName:string;status:SourceStatus}) {
  const hasError = status.error !== null;
  return <div className="source-row">
    <div className="source-title"><span className={'source-dot ' + (hasError ? 'bad' : status.last_success ? 'good' : 'idle')}/><strong>{sourceName}</strong><span className={'source-state ' + (hasError ? 'text-error' : status.last_success ? 'text-success' : 'muted')}>{hasError ? 'Ошибка' : status.last_success ? 'Доступен' : 'Нет данных'}</span></div>
    <p>Последняя попытка <span>{formatRelativeTime(status.last_attempt)}</span></p>
    <p>Успешный обход <span>{status.last_success ? formatRelativeTime(status.last_success) : 'нет данных'}</span></p>
    {hasError && <p className="source-error">{status.error}</p>}
  </div>;
}
