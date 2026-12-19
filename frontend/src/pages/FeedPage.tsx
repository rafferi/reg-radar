import { useState } from 'react';
import { RefreshCw, Play, Search } from 'lucide-react';
import { usePublications } from '../hooks/usePublications';
import PublicationCard from '../components/PublicationCard';
import SourceIndicator from '../components/SourceIndicator';
import ReportButton from '../components/ReportButton';
import { api, errorText, isDemo } from '../utils/apiClient';
import type { Publication } from '../types/api';

type SourceFilter = 'all' | 'cbr' | 'pravo';
type StatusFilter = 'all' | 'attention' | 'checked';

export default function FeedPage() {
  const { publications, sources, loading, error, sourceError, refresh } = usePublications();
  const [collecting, setCollecting] = useState(false);
  const [collectMessage, setCollectMessage] = useState('');
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [search, setSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const validDates = !dateFrom || !dateTo || dateFrom <= dateTo;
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
  const query = search.trim().toLocaleLowerCase('ru');
  const filtered = publications.filter((p: Publication) => {
    const sourceMatch = sourceFilter === 'all' || p.source === sourceFilter;
    const statusMatch = statusFilter === 'all' || (statusFilter === 'attention' && (p.decision === 'relevant' || p.decision === 'needs_review')) || (statusFilter === 'checked' && p.decision === 'irrelevant');
    const dateMatch = validDates && (!dateFrom || p.published_on >= dateFrom) && (!dateTo || p.published_on <= dateTo);
    return dateMatch && sourceMatch && statusMatch && (!query || [p.title, p.summary, p.source_name, p.topic].some(value => value?.toLocaleLowerCase('ru').includes(query)));
  }).sort((a, b) => b.published_on.localeCompare(a.published_on));
  const attention = publications.filter(p => p.decision === 'relevant' || p.decision === 'needs_review').length;
  const kpis = [
    {label:'Всего публикаций', value:publications.length},
    {label:'Требуют внимания', value:attention, emphasis:true},
    {label:'Релевантных', value:publications.filter(p => p.decision === 'relevant').length},
    {label:'В обработке', value:publications.filter(p => p.processing_status === 'pending').length},
  ];
  const sourceButtons: { value: SourceFilter; label: string }[] = [{value:'all',label:'Все'}, {value:'cbr',label:'Банк России'}, {value:'pravo',label:'Официальное опубликование'}];
  const statusButtons: { value: StatusFilter; label: string }[] = [{value:'all',label:'Все'}, {value:'attention',label:'Требуют внимания'}, {value:'checked',label:'Не относятся'}];
  return <main className="page feed">
    <header className="page-heading">
      <div><h1>Лента публикаций</h1><p>Изменения законодательства и их связь с внутренними регламентами</p></div>
      {!isDemo() && <div className="actions">
        <button className="glass-button-secondary" onClick={refresh}><RefreshCw size={16}/>Обновить</button>
        <button className="glass-button-primary" disabled={collecting} onClick={collect}><Play size={16}/>{collecting ? 'Сбор…' : 'Запустить сбор'}</button>
      </div>}
    </header>
    {collectMessage && <p role="status" className="notice">{collectMessage}</p>}
    {error && <p role="alert" className="notice text-error">Лента недоступна: {error}. {publications.length ? 'Показаны последние полученные данные.' : ''}</p>}
    <section className="kpi-strip" aria-label="Сводка по публикациям">
      {kpis.map(k => <div className={'kpi' + (k.emphasis ? ' kpi-emphasis' : '')} key={k.label}><span>{k.label}</span><strong>{loading ? '—' : k.value}</strong>{k.emphasis && <span className="kpi-caption">Релевантные и ожидающие проверки</span>}</div>)}
    </section>
    <div className="feed-grid">
      <section className="document-list panel" aria-label="Публикации">
        <div className="list-heading"><h2>Документы</h2><span className="count">{filtered.length} из {publications.length}</span></div>
        <div className="list-tools">
          <label className="search-field"><Search size={16}/><input value={search} onChange={e=>setSearch(e.target.value)} type="search" placeholder="Поиск по публикациям" aria-label="Поиск по публикациям"/></label>
          <div className="filters">
            <div className="filter-group"><span>Источник</span><div role="group" aria-label="Источник" className="filter-buttons">{sourceButtons.map(b=><button key={b.value} aria-pressed={sourceFilter===b.value} onClick={()=>setSourceFilter(b.value)}>{b.label}</button>)}</div></div>
            <div className="filter-group"><span>Статус</span><div role="group" aria-label="Статус" className="filter-buttons">{statusButtons.map(b=><button key={b.value} aria-pressed={statusFilter===b.value} onClick={()=>setStatusFilter(b.value)}>{b.label}</button>)}</div></div>
            <div className="filter-group feed-date-filter"><span>Дата публикации</span><div className="feed-date-controls">
              <label>С<input aria-label="Дата публикации с" type="date" value={dateFrom} onChange={e=>setDateFrom(e.target.value)}/></label>
              <label>По<input aria-label="Дата публикации по" type="date" value={dateTo} onChange={e=>setDateTo(e.target.value)}/></label>
              {(dateFrom || dateTo) && <button className="glass-button-secondary" onClick={()=>{setDateFrom('');setDateTo('');}}>Сбросить даты</button>}
            </div></div>
            {!validDates && <p role="alert" className="text-error text-sm">Дата начала не может быть позже даты окончания.</p>}
          </div>
        </div>
        <div className="document-table-head"><span>Публикация</span><span>Статус</span></div>
        {loading ? <p className="empty-state" role="status">Загрузка публикаций…</p> : error && !publications.length ? <p className="empty-state">Не удалось загрузить документы</p> : filtered.length === 0 ? <p className="empty-state">Нет публикаций по выбранным фильтрам</p> : filtered.map(pub=><PublicationCard key={pub.id} publication={pub}/>)}
      </section>
      <aside className="feed-rail">
        <section className="panel source-panel"><div className="panel-heading"><h2>Источники</h2><span className="count">{sources.length}</span></div>
          {sourceError && <p role="alert" className="notice text-error">{sourceError}</p>}
          {!sources.length && !sourceError && <p className="muted">Нет данных о состоянии источников</p>}
          {sources.map(src=><SourceIndicator key={src.source} sourceName={src.source_name} status={src}/>)}
        </section>
        <ReportButton publications={publications}/>
      </aside>
    </div>
  </main>;
}
