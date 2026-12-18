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
      className="inline-flex items-center"
      style={{
        gap: '10px',
        padding: '8px 14px',
        borderRadius: '14px',
        background: 'rgba(255, 255, 255, 0.35)',
        backdropFilter: 'blur(16px)',
        WebkitBackdropFilter: 'blur(16px)',
        border: '1px solid rgba(255, 255, 255, 0.5)',
        boxShadow: '0 4px 16px rgba(31, 38, 135, 0.08)',
        width: 'fit-content',
        maxWidth: '280px',
      }}
    >
      {/* Кружок-индикатор */}
      <span
        className={`inline-block rounded-full ${hasError ? 'bg-error' : status.last_success ? 'bg-success pulse-dot' : 'bg-gray-400'}`}
        style={{ width: '8px', height: '8px', flexShrink: 0 }}
      />

      {/* Колонка с названием и деталями */}
      <div className="flex flex-col" style={{ minWidth: 0 }}>
        <span
          className="text-main font-semibold"
          style={{
            fontSize: '13px',
            lineHeight: 1.3,
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {sourceName}
        </span>

        {hasError && (
          <span
            className="text-secondary flex items-center"
            style={{
              fontSize: '11px',
              lineHeight: 1.3,
              gap: '4px',
              maxWidth: '200px',
            }}
            title={status.error ?? ''}
          >
            <AlertTriangle size={12} className="text-warning" style={{ flexShrink: 0 }} />
            {status.error}
          </span>
        )}
        <span className="text-secondary" style={{ fontSize: '11px', lineHeight: 1.3 }}>
          Последняя попытка: {formatRelativeTime(status.last_attempt)}
        </span>
        <span className="text-secondary" style={{ fontSize: '11px', lineHeight: 1.3 }}>
          Успешный обход: {status.last_success ? formatRelativeTime(status.last_success) : 'нет данных'}
        </span>
      </div>
    </div>
  );
}
