import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Radar, AlertTriangle, CheckCircle2, Loader2, FileText, BookOpen } from 'lucide-react';
import { usePublications } from '../hooks/usePublications';
import PublicationCard from '../components/PublicationCard';
import SourceIndicator from '../components/SourceIndicator';
import BackgroundBlobs from '../components/BackgroundBlobs';
import ReportButton from '../components/ReportButton';
import { api, errorText, isDemo } from '../utils/apiClient';
import type { Publication } from '../types/api';

type SourceFilter = 'all' | 'cbr' | 'pravo';
type StatusFilter = 'all' | 'attention' | 'checked';

export default function FeedPage() {
  const { publications, sources, loading, error, sourceError, refresh } = usePublications();
  const [collecting, setCollecting] = useState(false);
  const [collectMessage, setCollectMessage] = useState('');
  const collect = async () => {
    setCollecting(true); setCollectMessage('');
    try {
      let job = await api.collect();
      for (let i = 0; i < 40 && ['pending', 'running'].includes(job.status); i++) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        job = await api.job(job.job_id);
      }
      setCollectMessage(job.status === 'completed' ? 'Сбор завершён' : job.status === 'failed' ? (job.error || 'Ошибка сбора') : 'Сбор продолжается на сервере');
      refresh();
    } catch (e) { setCollectMessage(errorText(e)); }
    finally { setCollecting(false); }
  };
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const filtered = publications.filter((p: Publication) => {
    const sourceMatch = sourceFilter === 'all' || p.source === sourceFilter;
    let statusMatch = true;
    if (statusFilter === 'attention') {
      statusMatch = p.decision === 'relevant' || p.decision === 'needs_review';
    } else if (statusFilter === 'checked') {
      statusMatch = p.decision === 'irrelevant';
    }
    const dateMatch = (!dateFrom || p.published_on >= dateFrom) && (!dateTo || p.published_on <= dateTo);
    return sourceMatch && statusMatch && dateMatch;
  }).sort((a, b) => b.published_on.localeCompare(a.published_on));

  const sourceButtons: { value: SourceFilter; label: string }[] = [
    { value: 'all', label: 'Все' },
    { value: 'cbr', label: 'Банк России' },
    { value: 'pravo', label: 'Официальное опубликование' },
  ];

  const statusButtons: { value: StatusFilter; label: string }[] = [
    { value: 'all', label: 'Все' },
    { value: 'attention', label: 'Требуют внимания' },
    { value: 'checked', label: 'Не относятся' },
  ];

  const kpiCards = [
    {
      label: 'Требуют внимания',
      value: publications.filter(
        (p) => p.decision === 'relevant' || p.decision === 'needs_review',
      ).length,
      icon: AlertTriangle,
      color: '#F59E0B',
      bg: 'rgba(245, 158, 11, 0.1)',
    },
    {
      label: 'Релевантных',
      value: publications.filter((p) => p.decision === 'relevant').length,
      icon: CheckCircle2,
      color: '#10B981',
      bg: 'rgba(16, 185, 129, 0.1)',
    },
    {
      label: 'Обработка',
      value: publications.filter((p) => p.processing_status === 'pending').length,
      icon: Loader2,
      color: '#7C5CFC',
      bg: 'rgba(124, 92, 252, 0.1)',
    },
    {
      label: 'Всего',
      value: publications.length,
      icon: FileText,
      color: '#1E1B4B',
      bg: 'rgba(30, 27, 75, 0.1)',
    },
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

  const kpiGlassStyle: React.CSSProperties = {
    padding: '18px 20px',
    backgroundColor: 'rgba(255, 255, 255, 0.3)',
    borderTop: '1px solid rgba(255, 255, 255, 0.7)',
    backdropFilter: 'blur(24px) saturate(1.3)',
    WebkitBackdropFilter: 'blur(24px) saturate(1.3)',
  };

  return (
    <>
      <BackgroundBlobs />

      <div className="max-w-5xl mx-auto px-6 py-8">
        {/* Шапка — одна строка, две колонки */}
        <header className="pb-4 mb-5 border-b border-white/30">
          <div className="flex flex-col sm:flex-row justify-between items-start gap-4">
            {/* Левая колонка: логотип + заголовок */}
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
                <h1
                  className="text-dark font-bold"
                  style={{ fontSize: '26px', lineHeight: 1.2 }}
                >
                  Регуляторный радар
                </h1>
                <p className="text-secondary" style={{ fontSize: '12px' }}>
                  {isDemo() ? 'Учебные публикации и статусы источников' : 'Мониторинг нормативных публикаций'}
                </p>
              </div>
            </div>

            {/* Правая колонка: кнопка «Регламент» + индикаторы источников */}
            <div className="flex flex-col items-start sm:items-end gap-2">
              <Link
                to="/regulations"
                className="glass-button-secondary inline-flex items-center gap-2"
                style={{ fontSize: '13px', flexShrink: 0 }}
              >
                <BookOpen size={14} />
                Регламент
              </Link>

              <Link to="/monitoring" className="glass-button-secondary text-sm">Настройки и уведомления</Link>
              {sourceError && <p role="alert" className="text-error text-sm">Источники: {sourceError}</p>}
              {sources.length > 0 && (
                <div
                  className="flex gap-2 flex-wrap sm:justify-end"
                  style={{ maxWidth: '100%' }}
                >
                  {sources.map((src) => (
                    <SourceIndicator
                      key={src.source}
                      sourceName={src.source_name}
                      status={src}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>
        </header>

        {!isDemo() && <div className="mb-4 flex flex-wrap gap-2 items-center">
          <button className="glass-button-secondary" onClick={refresh}>Обновить</button>
          <button className="glass-button-primary" disabled={collecting} onClick={collect}>{collecting ? 'Сбор…' : 'Запустить сбор'}</button>
          {collectMessage && <span role="status" className="text-sm">{collectMessage}</span>}
        </div>}
        {error && <p role="alert" className="glass-card text-error mb-4">Лента недоступна: {error}. {publications.length ? 'Показаны последние полученные данные.' : ''}</p>}
        {/* KPI-панель */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          {kpiCards.map((kpi, i) => (
            <div
              key={kpi.label}
              className="glass-card animate-card-in flex items-center gap-3"
              style={{ ...kpiGlassStyle, animationDelay: `${i * 0.06}s` }}
            >
              <div
                className="flex items-center justify-center rounded-full"
                style={{ width: '40px', height: '40px', background: kpi.bg, flexShrink: 0 }}
              >
                <kpi.icon
                  size={20}
                  style={{ color: kpi.color }}
                  className={kpi.label === 'Обработка' ? 'animate-spin' : ''}
                />
              </div>
              <div className="flex flex-col">
                <span className="text-dark font-bold" style={{ fontSize: '26px', lineHeight: 1.1 }}>
                  {kpi.value}
                </span>
                <span className="text-secondary" style={{ fontSize: '12px' }}>
                  {kpi.label}
                </span>
              </div>
            </div>
          ))}
        </div>

        {/* Кнопка скачивания сводки за период */}
        <div className="mb-6">
          <ReportButton publications={publications} />
        </div>

        {/* Фильтры по периоду */}
        <div className="mb-4">
          <p className="text-secondary uppercase tracking-wide" style={{ fontSize: '11px', marginBottom: '8px' }}>Период</p>
          <div className="flex flex-wrap gap-2">
            <input type="date" aria-label="С даты" value={dateFrom} onChange={e => setDateFrom(e.target.value)} className="glass-input" style={{ padding: '8px 12px', fontSize: '14px' }} />
            <input type="date" aria-label="По дату" value={dateTo} onChange={e => setDateTo(e.target.value)} className="glass-input" style={{ padding: '8px 12px', fontSize: '14px' }} />
            {(dateFrom || dateTo) && <button className="glass-button-secondary" onClick={() => { setDateFrom(''); setDateTo(''); }}>Сбросить</button>}
          </div>
        </div>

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
                aria-pressed={sourceFilter === btn.value}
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
                aria-pressed={statusFilter === btn.value}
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
          {loading ? <p role="status" className="glass-card">Загрузка публикаций…</p> : error && !publications.length ? null : filtered.length === 0 ? (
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
