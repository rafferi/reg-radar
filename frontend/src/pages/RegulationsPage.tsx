import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { FormEvent } from 'react';
import { BookOpen, Upload, CheckCircle2 } from 'lucide-react';
import type { useRegulations } from '../hooks/useRegulations';
import { api, errorText, isDemo } from '../utils/apiClient';
import Badge from '../components/Badge';
import BackgroundBlobs from '../components/BackgroundBlobs';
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

  const inputStyle: React.CSSProperties = {
    border: '1px solid rgba(255, 255, 255, 0.5)',
    background: 'rgba(255, 255, 255, 0.3)',
    borderRadius: '8px',
    padding: '10px 14px',
    fontSize: '14px',
    color: '#1E293B',
    width: '100%',
  };

  return (
    <>
      <BackgroundBlobs />

      <div className="max-w-4xl mx-auto px-6 py-8 relative" style={{ zIndex: 10 }}>
        {/* Хлебные крошки */}
        <Link
          to="/"
          className="glass-button-secondary inline-flex items-center gap-2"
          style={{ marginBottom: '24px', fontSize: '14px' }}
        >
          ← Назад к ленте
        </Link>

        {/* Заголовок */}
        <div className="flex items-center gap-3" style={{ marginBottom: '8px' }}>
          <BookOpen size={24} className="text-primary" />
          <h1 className="text-dark font-bold" style={{ fontSize: '26px' }}>
            {demo ? 'Учебный регламент' : 'Регламенты'}
          </h1>
        </div>
        <p className="text-secondary" style={{ fontSize: '14px', marginBottom: '24px' }}>
          {demo ? 'Учебный режим. Версии доступны до перезагрузки.' : 'Загрузка Markdown на сервер и история версий.'}
        </p>

        {/* Блок загрузки */}
        <form onSubmit={handleUpload} className="glass-card" style={{ marginBottom: '24px' }}>
          <div className="flex items-center gap-2" style={{ marginBottom: '16px' }}>
            <Upload size={16} className="text-primary" />
            <h2 className="text-dark font-semibold" style={{ fontSize: '16px' }}>
              Загрузить новый регламент
            </h2>
          </div>

          <div className="flex flex-col gap-3" style={{ marginBottom: '12px' }}>
            <input
              type="text"
              aria-label="Название регламента"
              placeholder="Название регламента"
              value={name}
              onChange={(e) => setName(e.target.value)}
              style={inputStyle}
            />
            <input
              type="text"
              aria-label="Версия"
              placeholder="Версия"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              style={inputStyle}
            />
            <label className="flex flex-col gap-1">
              Markdown-файл
              <input
                type="file"
                accept=".md,.markdown,text/markdown"
                disabled={readingFile}
                onChange={async (event) => {
                  const file = event.currentTarget.files?.[0];
                  if (!file) return;
                  setReadingFile(true);
                  setError(null);
                  try {
                    setMarkdown(await file.text());
                  } catch {
                    setError('Не удалось прочитать Markdown-файл.');
                  } finally {
                    setReadingFile(false);
                  }
                }}
              />
            </label>
            <textarea
              rows={8}
              aria-label="Текст Markdown с пронумерованными заголовками"
              placeholder="## 4.1 Сбор данных&#10;Текст пункта...&#10;&#10;## 4.2 Подготовка отчёта&#10;Текст пункта..."
              value={markdown}
              onChange={(e) => setMarkdown(e.target.value)}
              style={{ ...inputStyle, resize: 'vertical', fontFamily: 'monospace' }}
            />
          </div>

          <button
            type="submit"
            disabled={readingFile || uploading}
            className="glass-button-primary inline-flex items-center justify-center gap-2"
            style={{ width: '100%' }}
          >
            <Upload size={16} />
            {uploading ? 'Загрузка…' : 'Загрузить регламент'}
          </button>

          {notice && (
            <div role="status" className="flex items-center gap-2" style={{ marginTop: '12px' }}>
              <CheckCircle2 size={16} className="text-success" />
              <span className="text-success" style={{ fontSize: '13px', fontWeight: 500 }}>
                {notice}
              </span>
            </div>
          )}
          {error && <p role="alert" className="text-error mt-3">{error}</p>}
        </form>

        {/* Список версий */}
        <div style={{ marginBottom: '24px' }}>
          <h2 className="text-dark font-semibold" style={{ fontSize: '18px', marginBottom: '12px' }}>
            Версии регламента
          </h2>
          {loading && <p role="status">Загрузка версий…</p>}
          {listError && <p role="alert" className="text-error">{listError}</p>}
          {!loading && !listError && !versions.length && <p>Регламентов пока нет.</p>}
          <div className="space-y-3">
            {versions.map((v) => {
              const badge = getStatusBadge(v.status);
              const dateOnly = v.created_at.split('T')[0];
              return (
                <div key={v.version} className="glass-card">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex flex-col">
                      <span className="text-dark font-semibold" style={{ fontSize: '16px' }}>
                        {v.name}
                      </span>
                      <span className="text-secondary" style={{ fontSize: '12px' }}>
                        {v.version}
                      </span>
                      <span className="text-secondary" style={{ fontSize: '13px', marginTop: '4px' }}>
                        {v.clause_count} пунктов · {formatDate(dateOnly)}
                      </span>
                    </div>
                    <Badge variant={badge.variant} label={badge.label} />
                  </div>
                  {v.is_active ? (
                    <div className="flex items-center gap-2" style={{ marginTop: '12px' }}>
                      <CheckCircle2 size={14} className="text-success" />
                      <span className="text-success" style={{ fontSize: '13px', fontWeight: 500 }}>
                        Текущая версия
                      </span>
                    </div>
                  ) : demo && v.status === 'inactive' ? (
                    <button
                      onClick={() => {
                        activateVersion(v.version);
                        setParams({});
                        setNotice(null);
                      }}
                      style={{
                        marginTop: '12px',
                        fontSize: '13px',
                        padding: '8px 16px',
                        border: '1px solid rgba(255, 255, 255, 0.5)',
                        background: 'rgba(255, 255, 255, 0.3)',
                        backdropFilter: 'blur(16px)',
                        WebkitBackdropFilter: 'blur(16px)',
                        borderRadius: '12px',
                        color: '#1E1B4B',
                        cursor: 'pointer',
                        transition: 'all 0.2s ease',
                      }}
                      onMouseEnter={(e) => {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.5)';
                        e.currentTarget.style.transform = 'translateY(-1px)';
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.background = 'rgba(255, 255, 255, 0.3)';
                        e.currentTarget.style.transform = 'translateY(0)';
                      }}
                    >
                      Сделать активной
                    </button>
                  ) : null}
                  {v.error_message && <p role="alert" className="text-error">{v.error_message}</p>}
                  <Link
                    to={'/regulations?' + new URLSearchParams({ version: v.version })}
                    className="block text-main underline mt-3"
                  >
                    Посмотреть пункты <span className="sr-only">версии {v.version}</span>
                  </Link>
                </div>
              );
            })}
          </div>
        </div>

        {/* Пункты выбранной версии или активной версии по умолчанию */}
        {detailLoading ? <p role="status">Загрузка пунктов…</p> : detailError ? <p role="alert" className="text-error">{detailError}</p> : viewedVersion ? (
          <div id="regulation-clauses">
            <h2
              className="text-dark font-semibold"
              style={{ fontSize: '18px', marginBottom: '12px' }}
            >
              Пункты регламента: {viewedVersion.name} ({viewedVersion.version})
            </h2>

            {requestedClause && !targetClause && <p role="alert">Пункт {requestedClause} не найден.</p>}
            {viewedClauses.length > 0 ? (
              <div className="space-y-3">
                {viewedClauses.map((clause) => (
                  <div
                    key={clause.clause_id}
                    id={'regulation-clause-' + clause.clause_id}
                    className={'glass-card' + (targetClause === clause ? ' ring-2 ring-primary' : '')}
                  >
                    <div className="flex items-start gap-3">
                      <span
                        className="text-white font-bold"
                        style={{
                          background: '#7C5CFC',
                          borderRadius: '8px',
                          padding: '4px 10px',
                          fontSize: '14px',
                          flexShrink: 0,
                        }}
                      >
                        {clause.clause_id}
                      </span>
                      <div className="flex flex-col">
                        <span className="text-main font-medium" style={{ fontSize: '14px' }}>
                          {clause.process}
                        </span>
                        <span
                          className="text-secondary whitespace-pre-wrap"
                          style={{ fontSize: '14px', marginTop: '4px' }}
                        >
                          {clause.text}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="glass-card">
                <p className="text-secondary" style={{ fontSize: '14px', fontStyle: 'italic' }}>
                  В этой версии нет пунктов.
                </p>
              </div>
            )}
          </div>
        ) : (
          <div id="regulation-clauses" className="glass-card text-center">
            <p className="text-secondary" style={{ fontSize: '14px' }}>
              {requestedVersion
                ? 'Версия регламента не найдена.'
                : 'Нет активной версии регламента. Загрузите первую версию выше.'}
            </p>
          </div>
        )}
      </div>
    </>
  );
}
