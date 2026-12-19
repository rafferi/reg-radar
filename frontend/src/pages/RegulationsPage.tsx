import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { FormEvent } from 'react';
import { ArrowLeft, Upload } from 'lucide-react';
import type { useRegulations } from '../hooks/useRegulations';
import { api, errorText, isDemo } from '../utils/apiClient';
import Badge from '../components/Badge';
import { formatDate } from '../utils/format';
import type { RegulationVersion } from '../types/api';

type BadgeVariant = 'success' | 'warning' | 'error' | 'neutral' | 'info';

function getStatusBadge(
  status: RegulationVersion['status'],
): { variant: BadgeVariant; label: string } {
  switch (status) {
    case 'active':
      return { variant: 'success', label: 'Активна' };
    case 'inactive':
      return { variant: 'neutral', label: 'Архив' };
    case 'indexing':
      return { variant: 'info', label: 'Индексируется' };
    case 'failed':
      return { variant: 'error', label: 'Ошибка' };
    default:
      return { variant: 'neutral', label: '—' };
  }
}

export default function RegulationsPage({
  regulations,
}: {
  regulations: ReturnType<typeof useRegulations>;
}) {
  const { versions, activeVersion, uploadMarkdown, activateVersion, loading, error: listError } = regulations;
  const demo = isDemo();
  const [params, setParams] = useSearchParams();
  const requestedVersion = params.get('version');
  const requestedClause = params.get('clause');
  const listedVersion = requestedVersion === null
    ? activeVersion
    : versions.find((entry) => entry.version === requestedVersion);
  const versionId = requestedVersion ?? activeVersion?.version;
  const versionStatus = listedVersion?.status;
  const [detail, setDetail] = useState<RegulationVersion>();
  const [detailError, setDetailError] = useState('');
  const [detailLoading, setDetailLoading] = useState(false);
  useEffect(() => {
    if (demo || !versionId) return;
    let alive = true;
    setDetail(undefined); setDetailError(''); setDetailLoading(true);
    api.regulation(versionId).then(v => { if (alive) setDetail(v); })
      .catch(e => { if (alive) setDetailError(errorText(e)); })
      .finally(() => { if (alive) setDetailLoading(false); });
    return () => { alive = false; };
  }, [demo, versionId, versionStatus]);
  const viewedVersion = demo ? listedVersion : detail?.version === versionId ? detail : undefined;
  const viewedClauses = viewedVersion?.clauses ?? [];
  const targetClause = viewedClauses.find((clause) => clause.clause_id === requestedClause);

  const [name, setName] = useState(demo ? 'Учебный регламент финансовой отчётности' : '');
  const [version, setVersion] = useState(demo ? 'training-v3' : '');
  const [markdown, setMarkdown] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [readingFile, setReadingFile] = useState(false);

  useEffect(() => {
    if (requestedVersion === null) return;
    const target = targetClause ? 'regulation-clause-' + targetClause.clause_id : 'regulation-clauses';
    document.getElementById(target)?.scrollIntoView();
  }, [requestedVersion, requestedClause, targetClause]);

  const handleUpload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setNotice(null);
    setError(null);
    const cleanName = name.trim();
    const cleanVersion = version.trim();
    if (!cleanName || !cleanVersion) {
      setError('Укажите название и номер версии.');
      return;
    }
    try {
      setUploading(true);
      const uploaded = await uploadMarkdown(cleanName, markdown, cleanVersion);
      setParams({});
      setNotice(uploaded.is_active ? 'Активная версия: ' + cleanVersion : 'Версия ' + cleanVersion + ' принята. Статус: ' + uploaded.status);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Не удалось загрузить регламент.');
    } finally { setUploading(false); }
  };

  return <main className="page management-page">
    <header className="page-heading"><div><h1>{demo?'Учебный регламент':'Регламенты'}</h1><p>{demo?'Учебные версии доступны до перезагрузки':'Управление внутренними документами и историей версий'}</p></div><Link to="/" className="back-link"><ArrowLeft size={16}/>К публикациям</Link></header>
    <div className="management-grid">
      <form onSubmit={handleUpload} className="panel management-form">
        <h2>Загрузить регламент</h2>
        <label>Название регламента<input type="text" aria-label="Название регламента" value={name} onChange={e=>setName(e.target.value)} placeholder="Название регламента"/></label>
        <label>Версия<input type="text" aria-label="Версия" value={version} onChange={e=>setVersion(e.target.value)} placeholder="Например, v2"/></label>
        <label>Markdown-файл<input type="file" accept=".md,.markdown,text/markdown" disabled={readingFile} onChange={async event=>{
          const file=event.currentTarget.files?.[0];if(!file)return;setReadingFile(true);setError(null);
          try{setMarkdown(await file.text());}catch{setError('Не удалось прочитать Markdown-файл.');}finally{setReadingFile(false);}
        }}/></label>
        <label>Текст регламента<textarea rows={7} aria-label="Текст Markdown с пронумерованными заголовками" placeholder={'## 4.1 Сбор данных\nТекст пункта...\n\n## 4.2 Подготовка отчёта\nТекст пункта...'} value={markdown} onChange={e=>setMarkdown(e.target.value)}/></label>
        <button type="submit" disabled={readingFile||uploading} className="glass-button-primary"><Upload size={16}/>{uploading?'Загрузка…':'Загрузить регламент'}</button>
        {notice && <p role="status" className="text-success">{notice}</p>}
        {error && <p role="alert" className="text-error">{error}</p>}
      </form>
      <section className="panel management-versions">
        <div className="panel-heading"><h2>Версии регламента</h2><span className="count">{versions.length}</span></div>
        {loading && <p role="status" className="muted">Загрузка версий…</p>}
        {listError && <p role="alert" className="text-error">{listError}</p>}
        {!loading&&!listError&&!versions.length&&<p className="muted">Регламентов пока нет.</p>}
        {versions.map(v=>{
          const badge=getStatusBadge(v.status);
          return <article key={v.version} className="version-row">
            <div className="flex items-start justify-between gap-2"><h3>{v.name}</h3><Badge variant={badge.variant} label={badge.label}/></div>
            <p className="muted text-sm">{v.version} · {v.clause_count} пунктов · {formatDate(v.created_at.split('T')[0])}</p>
            {v.is_active&&<p className="text-success text-sm">Текущая версия</p>}
            {demo&&!v.is_active&&v.status==='inactive'&&<button className="glass-button-secondary" onClick={()=>{activateVersion(v.version);setParams({});setNotice(null);}}>Сделать активной</button>}
            {v.error_message&&<p role="alert" className="text-error">{v.error_message}</p>}
            <Link className="clause-link" to={'/regulations?'+new URLSearchParams({version:v.version})}>Посмотреть пункты<span className="sr-only"> версии {v.version}</span></Link>
          </article>;
        })}
      </section>
    </div>
    <section className="detail-section" id="regulation-clauses">
      {detailLoading?<p role="status">Загрузка пунктов…</p>:detailError?<p role="alert" className="text-error">{detailError}</p>:viewedVersion?<>
        <h2>Пункты регламента <span className="text-secondary text-sm">· {viewedVersion.name} ({viewedVersion.version})</span></h2>
        {requestedClause&&!targetClause&&<p role="alert">Пункт {requestedClause} не найден.</p>}
        <div className="panel clause-list">{viewedClauses.length?viewedClauses.map(clause=><article key={clause.clause_id} id={'regulation-clause-'+clause.clause_id} className={'clause-row'+(targetClause===clause?' clause-selected':'')}><span className="clause-link">{clause.clause_id}</span><div><h3>{clause.process}</h3><p className="whitespace-pre-wrap">{clause.text}</p></div></article>):<p className="empty-state">В этой версии нет пунктов.</p>}</div>
      </>:<p className="panel muted">{requestedVersion?'Версия регламента не найдена.':'Нет активной версии регламента. Загрузите первую версию выше.'}</p>}
    </section>
  </main>;
}
