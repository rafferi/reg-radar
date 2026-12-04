import { useState } from 'react';
import { Radar } from 'lucide-react';
import { usePublications } from '../hooks/usePublications';
import PublicationCard from '../components/PublicationCard';
import SourceIndicator from '../components/SourceIndicator';
import BackgroundBlobs from '../components/BackgroundBlobs';
import type { Publication } from '../types/api';

type SourceFilter = 'all' | 'cbr' | 'pravo';
type StatusFilter = 'all' | 'attention' | 'checked';

export default function FeedPage() {
  const { publications, sources } = usePublications();
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');

  const filtered = publications.filter((p: Publication) => {
    const sourceMatch = sourceFilter === 'all' || p.source === sourceFilter;
    let statusMatch = true;
    if (statusFilter === 'attention') {
      statusMatch = p.decision === 'relevant' || p.decision === 'needs_review';
    } else if (statusFilter === 'checked') {
      statusMatch = p.decision === 'irrelevant';
    }
    return sourceMatch && statusMatch;
  });

  const sourceButtons: { value: SourceFilter; label: string }[] = [
    { value: 'all', label: 'Все' },
    { value: 'cbr', label: 'Банк России' },
    { value: 'pravo', label: 'Официальное опубликование' },
  ];

  const statusButtons: { value: StatusFilter; label: string }[] = [
    { value: 'all', label: 'Все' },
    { value: 'attention', label: 'Требуют внимания' },
    { value: 'checked', label: 'Проверенные' },
  ];

  const pillClass = (active: boolean) =>
    active
      ? 'bg-primary text-white rounded-full cursor-pointer transition-colors duration-150'
      : 'bg-white/40 text-main rounded-full cursor-pointer transition-colors duration-150 hover:bg-white/60';

  const pillStyle = (active: boolean): React.CSSProperties => ({
    padding: '8px 16px',
    fontSize: '14px',
    fontWeight: 500,
    boxShadow: active ? '0 4px 12px rgba(124, 92, 252, 0.35)' : 'none',
  });

  return (
    <>
      <BackgroundBlobs />

      <div className="max-w-5xl mx-auto px-6 py-8">
        {/* Шапка */}
        <header className="flex flex-col gap-4 sm:flex-row sm:justify-between sm:items-center pb-6 mb-6 border-b border-white/30">
          {/* Логотип + заголовок */}
          <div className="flex items-center gap-3">
            <div
              className="flex items-center justify-center rounded-2xl"
              style={{
                width: '44px',
                height: '44px',
                background: 'linear-gradient(135deg, #7C5CFC, #1E1B4B)',
                flexShrink: 0,
              }}
            >
              <Radar size={24} color="white" />
            </div>
            <div className="flex flex-col">
              <h1 className="text-dark font-bold" style={{ fontSize: '26px', lineHeight: 1.2 }}>
                Регуляторный радар
              </h1>
              <p className="text-secondary" style={{ fontSize: '12px' }}>
                мониторинг нормативных публикаций
              </p>
            </div>
          </div>

          {/* Индикаторы источников */}
          <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
            {sources.map((src) => (
              <SourceIndicator key={src.source} sourceName={src.source_name} status={src} />
            ))}
          </div>
        </header>

        {/* Фильтры по источнику */}
        <div className="mb-4">
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '11px', marginBottom: '8px' }}
          >
            Источник
          </p>
          <div className="flex flex-wrap gap-2">
            {sourceButtons.map((btn) => (
              <button
                key={btn.value}
                onClick={() => setSourceFilter(btn.value)}
                className={pillClass(sourceFilter === btn.value)}
                style={pillStyle(sourceFilter === btn.value)}
              >
                {btn.label}
              </button>
            ))}
          </div>
        </div>

        {/* Фильтры по статусу */}
        <div>
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '11px', marginBottom: '8px' }}
          >
            Статус
          </p>
          <div className="flex flex-wrap gap-2">
            {statusButtons.map((btn) => (
              <button
                key={btn.value}
                onClick={() => setStatusFilter(btn.value)}
                className={pillClass(statusFilter === btn.value)}
                style={pillStyle(statusFilter === btn.value)}
              >
                {btn.label}
              </button>
            ))}
          </div>
        </div>

        {/* Список публикаций */}
        <div className="mt-6 space-y-4">
          {filtered.length === 0 ? (
            <p className="text-secondary text-center" style={{ padding: '48px 0' }}>
              Нет публикаций по выбранным фильтрам
            </p>
          ) : (
            filtered.map((pub, i) => (
              <div
                key={pub.id}
                className="animate-card-in"
                style={{ animationDelay: `${i * 0.08}s` }}
              >
                <PublicationCard publication={pub} />
              </div>
            ))
          )}
        </div>
      </div>
    </>
  );
}