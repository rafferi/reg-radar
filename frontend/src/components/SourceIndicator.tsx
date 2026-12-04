import { formatRelativeTime } from '../utils/format';
import type { SourceStatus } from '../types/api';

interface SourceIndicatorProps {
  sourceName: string;
  status: SourceStatus;
}

export default function SourceIndicator({ sourceName, status }: SourceIndicatorProps) {
  const hasError = status.error !== null;

  return (
    <div className="glass-card flex flex-row items-center gap-2" style={{ padding: '12px 16px' }}>
      <span
        className={`inline-block rounded-full ${hasError ? 'bg-error' : 'bg-success'}`}
        style={{ width: '12px', height: '12px', flexShrink: 0 }}
      />
      <div className="flex flex-col">
        <span className="text-main font-medium" style={{ fontSize: '14px' }}>
          {sourceName}
        </span>
        {hasError ? (
          <span className="text-secondary" style={{ fontSize: '12px' }}>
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