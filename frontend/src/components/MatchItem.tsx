import { ArrowRight } from 'lucide-react';
import type { Match } from '../types/api';

interface MatchItemProps {
  match: Match;
}

export default function MatchItem({ match }: MatchItemProps) {
  return (
    <div className="glass-card">
      {/* Верхняя строка: номер пункта + процесс */}
      <div className="flex items-center justify-between gap-3">
        <span
          className="bg-primary text-white rounded-full font-bold"
          style={{ padding: '4px 12px', fontSize: '14px' }}
        >
          {match.clause_id}
        </span>
        <span className="text-secondary" style={{ fontSize: '14px' }}>
          {match.process}
        </span>
      </div>

      {/* Цитаты рядом */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4" style={{ marginTop: '16px' }}>
        <div>
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '12px', marginBottom: '8px' }}
          >
            Из публикации
          </p>
          <div
            className="text-main"
            style={{
              background: 'rgba(124, 92, 252, 0.08)',
              borderLeft: '3px solid #7C5CFC',
              padding: '12px 16px',
              borderRadius: '8px',
              fontSize: '14px',
              fontStyle: 'italic',
            }}
          >
            {match.publication_quote}
          </div>
        </div>

        <div>
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '12px', marginBottom: '8px' }}
          >
            Из регламента
          </p>
          <div
            className="text-main"
            style={{
              background: 'rgba(16, 185, 129, 0.08)',
              borderLeft: '3px solid #10B981',
              padding: '12px 16px',
              borderRadius: '8px',
              fontSize: '14px',
              fontStyle: 'italic',
            }}
          >
            {match.clause_quote}
          </div>
        </div>
      </div>

      {/* Рекомендуемое действие */}
      <div className="flex items-start gap-3" style={{ marginTop: '16px' }}>
        <ArrowRight size={18} className="text-primary" style={{ marginTop: '4px', flexShrink: 0 }} />
        <p style={{ fontSize: '14px' }}>
          <span className="text-main font-medium">Действие: </span>
          <span className="text-main">{match.action}</span>
        </p>
      </div>
    </div>
  );
}