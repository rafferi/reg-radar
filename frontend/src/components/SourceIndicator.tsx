import { AlertTriangle } from 'lucide-react';
import { formatRelativeTime } from '../utils/format';
import type { SourceStatus } from '../types/api';

interface SourceIndicatorProps {
  sourceName: string;
  status: SourceStatus;
}

export default function SourceIndicator({ sourceName, status }: SourceIndicatorProps) {
  const hasError = status.error !== null;

  return (
    <div
      className="glass-card rounded-2xl flex items-center gap-3"
      style={{ padding: '10px 16px' }}
    >
      {/* Статус-пилюля */}
      <span
        className={`rounded-full px-2 py-1 flex items-center gap-1.5 ${
          hasError ? 'bg-error/10' : 'bg-success/10'
        }`}
      >
        <span
          className={`inline-block rounded-full ${hasError ? 'bg-error' : 'bg-success pulse-dot'}`}
          style={{ width: '8px', height: '8px', flexShrink: 0 }}
        />
        <span
          className={`font-semibold ${hasError ? 'text-error' : 'text-success'}`}
          style={{ fontSize: '11px', lineHeight: 1 }}
        >
          {hasError ? 'ошибка' : 'онлайн'}
        </span>
      </span>

      {/* Колонка: название источника + детали */}
      <div className="flex flex-col">
        <span className="text-main font-semibold" style={{ fontSize: '14px' }}>
          {sourceName}
        </span>
        {hasError ? (
          <span className="text-secondary flex items-center gap-1" style={{ fontSize: '12px' }}>
            <AlertTriangle size={14} className="text-warning" style={{ flexShrink: 0 }} />
            {status.error}
          </span>
        ) : (
          <span className="text-secondary" style={{ fontSize: '12px' }}>
            Обход: {formatRelativeTime(status.last_attempt)}
          </span>
        )}
      </div>
    </div>
  );
}