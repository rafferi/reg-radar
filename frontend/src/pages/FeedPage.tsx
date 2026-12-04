import { useState } from 'react';
import { Radar } from 'lucide-react';
import { usePublications } from '../hooks/usePublications';
import PublicationCard from '../components/PublicationCard';
import SourceIndicator from '../components/SourceIndicator';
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
      : 'bg-card-bg text-main rounded-full cursor-pointer transition-colors duration-150 hover:bg-white/70';

  return (
    <div className="max-w-5xl mx-auto px-6 py-8">
      {/* Шапка */}
      <header className="flex flex-col gap-4 sm:flex-row sm:justify-between sm:items-start mb-8">
        <div className="flex items-center gap-3">
          <Radar size={32} className="text-primary" />
          <h1 className="text-dark font-bold" style={{ fontSize: '28px' }}>
            Регуляторный радар
          </h1>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          {sources.map((src) => (
            <SourceIndicator key={src.source} sourceName={src.source_name} status={src} />
          ))}
        </div>
      </header>

      {/* Фильтры по источнику */}
      <div className="flex flex-wrap gap-2 mb-3">
        {sourceButtons.map((btn) => (
          <button
            key={btn.value}
            onClick={() => setSourceFilter(btn.value)}
            className={pillClass(sourceFilter === btn.value)}
            style={{ padding: '8px 16px', fontSize: '14px', fontWeight: 500 }}
          >
            {btn.label}
          </button>
        ))}
      </div>

      {/* Фильтры по статусу */}
      <div className="flex flex-wrap gap-2">
        {statusButtons.map((btn) => (
          <button
            key={btn.value}
            onClick={() => setStatusFilter(btn.value)}
            className={pillClass(statusFilter === btn.value)}
            style={{ padding: '8px 16px', fontSize: '14px', fontWeight: 500 }}
          >
            {btn.label}
          </button>
        ))}
      </div>

      {/* Список публикаций */}
      <div className="mt-6 space-y-4">
        {filtered.length === 0 ? (
          <p className="text-secondary text-center" style={{ padding: '48px 0' }}>
            Нет публикаций по выбранным фильтрам
          </p>
        ) : (
          filtered.map((pub) => <PublicationCard key={pub.id} publication={pub} />)
        )}
      </div>
    </div>
  );
}