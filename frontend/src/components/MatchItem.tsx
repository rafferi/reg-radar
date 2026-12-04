import { FileText, BookOpen, Lightbulb, ArrowRight } from 'lucide-react';
import type { Match } from '../types/api';

interface MatchItemProps {
  match: Match;
}

export default function MatchItem({ match }: MatchItemProps) {
  const innerGlassStyle: React.CSSProperties = {
    backgroundColor: 'rgba(255, 255, 255, 0.25)',
    backdropFilter: 'blur(16px)',
    WebkitBackdropFilter: 'blur(16px)',
    borderTop: '1px solid rgba(255, 255, 255, 0.5)',
    borderRadius: '12px',
  };

  return (
    <div className="glass-card animate-card-in">
      {/* Верхняя строка: чип с номером пункта + процесс */}
      <div className="flex items-center justify-between gap-3">
        <span
          className="text-white rounded-xl font-bold"
          style={{
            background: 'linear-gradient(135deg, #7C5CFC, #1E1B4B)',
            padding: '6px 14px',
            fontSize: '16px',
          }}
        >
          {match.clause_id}
        </span>
        <span className="text-secondary" style={{ fontSize: '14px' }}>
          {match.process}
        </span>
      </div>

      {/* Цитаты рядом */}
      <div
        className="flex flex-col md:flex-row items-stretch gap-4"
        style={{ marginTop: '16px' }}
      >
        {/* Левая колонка: из публикации */}
        <div className="flex-1">
          <div className="flex items-center gap-1.5" style={{ marginBottom: '8px' }}>
            <FileText size={14} className="text-primary" />
            <span
              className="text-secondary uppercase tracking-wide"
              style={{ fontSize: '11px' }}
            >
              Из публикации
            </span>
          </div>
          <div
            className="relative text-main"
            style={{
              ...innerGlassStyle,
              borderLeft: '3px solid #7C5CFC',
              padding: '14px 18px 14px 24px',
              fontSize: '14px',
              fontStyle: 'italic',
            }}
          >
            <span
              style={{
                position: 'absolute',
                top: '4px',
                left: '8px',
                fontSize: '36px',
                color: 'rgba(124, 92, 252, 0.25)',
                lineHeight: 1,
              }}
            >
              «
            </span>
            {match.publication_quote}
          </div>
        </div>

        {/* Стрелка по центру — только на десктопе */}
        <div
          className="hidden md:flex items-center justify-center"
          style={{ flexShrink: 0 }}
        >
          <div
            style={{
              background: 'rgba(124, 92, 252, 0.15)',
              borderRadius: '50%',
              padding: '10px',
            }}
          >
            <ArrowRight size={18} className="text-primary" />
          </div>
        </div>

        {/* Правая колонка: из регламента */}
        <div className="flex-1">
          <div className="flex items-center gap-1.5" style={{ marginBottom: '8px' }}>
            <BookOpen size={14} className="text-success" />
            <span
              className="text-secondary uppercase tracking-wide"
              style={{ fontSize: '11px' }}
            >
              Из регламента
            </span>
          </div>
          <div
            className="relative text-main"
            style={{
              ...innerGlassStyle,
              borderLeft: '3px solid #10B981',
              padding: '14px 18px 14px 24px',
              fontSize: '14px',
              fontStyle: 'italic',
            }}
          >
            <span
              style={{
                position: 'absolute',
                top: '4px',
                left: '8px',
                fontSize: '36px',
                color: 'rgba(16, 185, 129, 0.25)',
                lineHeight: 1,
              }}
            >
              «
            </span>
            {match.clause_quote}
          </div>
        </div>
      </div>

      {/* Блок рекомендуемого действия */}
      <div
        className="flex items-center gap-3"
        style={{
          ...innerGlassStyle,
          padding: '14px 18px',
          marginTop: '16px',
        }}
      >
        <Lightbulb size={18} className="text-primary" style={{ flexShrink: 0 }} />
        <p style={{ fontSize: '14px' }}>
          <span className="text-main font-semibold">Действие: </span>
          <span className="text-main">{match.action}</span>
        </p>
      </div>
    </div>
  );
}