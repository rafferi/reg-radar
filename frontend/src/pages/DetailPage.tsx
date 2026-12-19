import { useEffect } from 'react';
import { useParams, useSearchParams, Link } from 'react-router-dom';
import { ExternalLink, ArrowLeft, Download, Printer } from 'lucide-react';
import { usePublication } from '../hooks/usePublications';
import MatchItem from '../components/MatchItem';
import AnalysisAttempts from '../components/AnalysisAttempts';
import Badge from '../components/Badge';
import { formatDate, getDecisionBadge } from '../utils/format';
import { isDemo } from '../utils/apiClient';
import { buildReportMarkdown } from '../utils/report';
import { downloadDocx, printReport } from '../utils/reportExport';

type BadgeVariant = 'success' | 'warning' | 'error' | 'neutral' | 'info';

export default function DetailPage() {
  const { id } = useParams<{ id: string }>();
  const [params] = useSearchParams();
  const { publication, loading, error, refresh } = usePublication(id, params.get('revision') ?? undefined, params.get('regulation_version') ?? undefined);
  useEffect(() => { window.scrollTo({top:0}); }, [id]);
  if (!publication) return <main className="page detail-page">
    <Link to="/" className="back-link"><ArrowLeft size={16}/>Назад к ленте</Link>
    <p role={error?'alert':'status'} className="panel">{loading ? 'Загрузка публикации…' : error || 'Публикация не найдена'}</p>
  </main>;
  const badge = getDecisionBadge(publication.decision, publication.processing_status);
  const variant: BadgeVariant = badge.className.includes('success')?'success':badge.className.includes('warning')?'warning':badge.className.includes('error')?'error':badge.className.includes('info')?'info':'neutral';
  const exportSingle = (format:'docx'|'pdf') => {
    const markdown = buildReportMarkdown([publication], publication.published_on, publication.published_on, isDemo());
    if(format==='pdf') printReport(markdown);
    else downloadDocx(markdown, `reg-radar-${publication.id}`);
  };
  return <main className="page detail-page">
    <Link to="/" className="back-link"><ArrowLeft size={16}/>Назад к ленте</Link>
    <header className="detail-header">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={variant} label={badge.label}/>
        {isDemo() && <span className="muted text-xs">Учебный пример</span>}
      </div>
      <h1>{publication.title}</h1>
      <div className="detail-meta">
        <span>{publication.source_name}</span><time dateTime={publication.published_on}>{formatDate(publication.published_on)}</time>
        <span>Редакция {publication.revision}</span><span>Регламент {publication.regulation_version||'нет данных'}</span>
      </div>
      {error && <p role="alert" className="text-error mb-3">{error}</p>}
      <div className="actions">
        {isDemo() ? <span className="muted text-xs">Учебная публикация — оригинала нет</span> : <a className="glass-button-primary" href={publication.source_url} target="_blank" rel="noopener noreferrer"><ExternalLink size={16}/>Открыть оригинал</a>}
        <button onClick={()=>exportSingle('docx')} className="glass-button-secondary"><Download size={16}/>Скачать сводку по документу (Word)</button>
        <button onClick={()=>exportSingle('pdf')} className="glass-button-secondary"><Printer size={16}/>Печать / сохранить PDF</button>
      </div>
    </header>
    {!isDemo() && publication.regulation_version && <AnalysisAttempts key={`${publication.id}-${publication.revision}-${publication.regulation_version}`} publication={publication} refresh={refresh}/>}
    {(publication.topic||publication.reason||publication.summary) && <section className="detail-section">
      <h2>Результат анализа</h2>
      <div className="glass-card">
        {publication.topic && <p><strong>Тема</strong> · {publication.topic}</p>}
        {publication.reason && <p><strong>Причина решения</strong> · {publication.reason}</p>}
        {publication.summary && <div className="mt-4"><h3 className="text-secondary text-sm mb-2">Резюме</h3><p className="detail-summary">{publication.summary}</p></div>}
      </div>
    </section>}
    {publication.decision==='needs_review' && <div className="glass-card alert-note"><strong>Требуется ручная проверка</strong><p className="text-secondary mt-1">Связь с регламентом не подтверждена автоматически. Проверьте документ вручную.</p></div>}
    {publication.processing_status==='pending' && <div className="glass-card" role="status">Обработка ещё не завершена.</div>}
    {publication.processing_status==='failed' && <div className="glass-card alert-note error"><strong>Ошибка обработки</strong><p className="text-secondary mt-1">{publication.reason||publication.summary||'Модель недоступна. Попробуйте позже.'}</p></div>}
    {publication.matches.length>0 && <section className="detail-section">
      <div className="flex flex-wrap justify-between items-center gap-2 mb-3"><h2 className="text-lg">Затронутые пункты регламента <span className="muted text-sm">({publication.matches.length})</span></h2><span className="muted text-sm">Версия {publication.regulation_version||'нет данных'}</span></div>
      <div className="space-y-3">{publication.matches.map((match,i)=><MatchItem key={match.clause_id+'-'+i} match={match} regulationVersion={publication.regulation_version||'нет данных'}/>)}</div>
    </section>}
  </main>;
}
