import { useEffect } from 'react';
import { useParams, useSearchParams, Link } from 'react-router-dom';
import { ExternalLink, AlertTriangle, AlertCircle, Sparkles, BookOpen, Download } from 'lucide-react';
import AnalysisAttempts from '../components/AnalysisAttempts';
import { usePublication } from '../hooks/usePublications';
import MatchItem from '../components/MatchItem';
import Badge from '../components/Badge';
import { formatDate, getDecisionBadge } from '../utils/format';
import { isDemo } from '../utils/apiClient';
import { buildReportMarkdown } from '../utils/report';

type BadgeVariant = 'success' | 'warning' | 'error' | 'neutral' | 'info';

export default function DetailPage() {
  const { id } = useParams<{ id: string }>();
  const [params] = useSearchParams();
  const { publication, loading, error, refresh } = usePublication(id, params.get('revision') ?? undefined, params.get('regulation_version') ?? undefined);

  // Автоскролл вверх при открытии/смене публикации
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [id]);


  if (!publication) {
    return (
      <div className="max-w-4xl mx-auto px-6 py-8">
        <div className="glass-card text-center" style={{ padding: '48px 24px' }}>
          <p className="text-main font-medium" style={{ fontSize: '18px', marginBottom: '16px' }}>
{loading ? 'Загрузка публикации…' : error || 'Публикация не найдена'}
          </p>
          <Link to="/" className="glass-button-secondary">
            ← Назад к ленте
          </Link>
        </div>
      </div>
    );
  }

  const badge = getDecisionBadge(publication.decision, publication.processing_status);
  const variant: BadgeVariant = badge.className.includes('success')
    ? 'success'
    : badge.className.includes('warning')
    ? 'warning'
    : badge.className.includes('error')
    ? 'error'
    : badge.className.includes('info')
    ? 'info'
    : 'neutral';

  const handleDownloadSingle = () => {
    const markdown = buildReportMarkdown(
      [publication],
      publication.published_on,
      publication.published_on,
      isDemo(),
    );
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `reg-radar-${publication.id}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="max-w-4xl mx-auto px-6 py-8">
      {/* Хлебные крошки — кнопка назад */}
      <Link
        to="/"
        className="glass-button-secondary inline-flex items-center gap-2"
        style={{ marginBottom: '24px', fontSize: '14px' }}
      >
        <span>←</span>
        <span>Назад к ленте</span>
      </Link>

      {/* Hero-блок: заголовок + мета + кнопка источника */}
      <div
        className="animate-card-in"
        style={{
          background:
            'linear-gradient(135deg, rgba(124, 92, 252, 0.35), rgba(96, 165, 250, 0.25) 50%, rgba(30, 27, 75, 0.2))',
          backdropFilter: 'blur(24px) saturate(1.3)',
          WebkitBackdropFilter: 'blur(24px) saturate(1.3)',
          border: '1px solid rgba(255, 255, 255, 0.4)',
          borderTop: '1px solid rgba(255, 255, 255, 0.6)',
          borderRadius: '24px',
          padding: '28px',
          marginBottom: '24px',
          boxShadow:
            '0 8px 32px rgba(31, 38, 135, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.5)',
        }}
      >
        <h1 className="text-dark font-bold" style={{ fontSize: '26px', marginBottom: '12px' }}>
          {publication.title}
        </h1>
        {isDemo() && <p className="text-main mb-3">Учебный пример</p>}
        {error && <p role="alert" className="text-error">{error}</p>}

        <div className="flex flex-wrap items-center gap-3" style={{ marginBottom: '16px' }}>
          <span className="text-secondary" style={{ fontSize: '14px' }}>
            {publication.source_name}
          </span>
          <span className="text-secondary">·</span>
          <span className="text-secondary" style={{ fontSize: '14px' }}>
            {formatDate(publication.published_on)}
          </span>
          <span className="text-secondary">·</span>
          <span className="text-secondary" style={{ fontSize: '14px' }}>
            Регламент: {publication.regulation_version || 'нет данных'}
          </span>
          <span className="text-secondary">·</span>
          <Badge variant={variant} label={badge.label} />
          {publication.revision > 1 && (
            <span className="text-secondary" style={{ fontSize: '12px' }}>
              ред. {publication.revision}
            </span>
          )}
        </div>

        <a
          href={publication.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="glass-button-primary inline-flex items-center gap-2"
        >
          <ExternalLink size={16} />
          {isDemo() ? 'Открыть учебную ссылку' : 'Открыть оригинал'}
        </a>
      </div>

      {!isDemo() && publication.regulation_version && (
        <AnalysisAttempts publication={publication} refresh={refresh} />
      )}
      {publication.topic && <p className="glass-card mb-3">Тема: {publication.topic}</p>}
      {publication.reason && <p className="glass-card mb-3">Причина решения: {publication.reason}</p>}
      {/* Резюме */}
      {publication.summary && (
        <div style={{ marginTop: '24px' }}>
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '12px', marginBottom: '8px' }}
          >
            Резюме
          </p>
          <div className="glass-card animate-card-in" style={{ animationDelay: '0.1s' }}>
            <div className="flex items-start gap-3">
              <Sparkles
                size={16}
                className="text-primary"
                style={{ marginTop: '2px', flexShrink: 0 }}
              />
              <p className="text-main" style={{ fontSize: '14px' }}>
                {publication.summary}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Кнопка скачивания сводки по одному документу */}
      <button
        onClick={handleDownloadSingle}
        style={{
          marginTop: '16px',
          display: 'inline-flex',
          alignItems: 'center',
          gap: '8px',
          border: '1px solid rgba(255, 255, 255, 0.5)',
          background: 'rgba(255, 255, 255, 0.3)',
          backdropFilter: 'blur(16px)',
          WebkitBackdropFilter: 'blur(16px)',
          borderRadius: '12px',
          padding: '10px 18px',
          fontSize: '14px',
          fontWeight: 500,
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
        <Download size={16} />
        Скачать сводку по этому документу
      </button>

      {/* Спец-блок: нужна проверка */}
      {publication.decision === 'needs_review' && (
        <div
          className="glass-card animate-card-in flex items-start gap-3"
          style={{ marginTop: '24px', borderLeft: '4px solid #F59E0B', animationDelay: '0.15s' }}
        >
          <AlertTriangle size={20} className="text-warning" style={{ flexShrink: 0, marginTop: '2px' }} />
          <div>
            <p className="text-main font-semibold" style={{ fontSize: '16px', marginBottom: '4px' }}>
              Требуется ручная проверка
            </p>
            <p className="text-secondary" style={{ fontSize: '14px' }}>
              Связь с регламентом не подтверждена автоматически. Проверьте документ вручную.
            </p>
          </div>
        </div>
      )}

      {/* Спец-блок: обработка идёт */}
      {publication.processing_status === 'pending' && (
        <div
          className="glass-card animate-card-in flex items-center gap-3"
          style={{ marginTop: '24px', animationDelay: '0.15s' }}
        >
          <div
            className="animate-spin rounded-full border-2 border-primary border-t-transparent"
            style={{ width: '24px', height: '24px', flexShrink: 0 }}
          />
          <p className="text-secondary" style={{ fontSize: '14px' }}>
            Обработка ещё не завершена.
          </p>
        </div>
      )}

      {/* Спец-блок: ошибка обработки */}
      {publication.processing_status === 'failed' && (
        <div
          className="glass-card animate-card-in flex items-start gap-3"
          style={{ marginTop: '24px', borderLeft: '4px solid #EF4444', animationDelay: '0.15s' }}
        >
          <AlertCircle size={20} className="text-error" style={{ flexShrink: 0, marginTop: '2px' }} />
          <div>
            <p className="text-main font-semibold" style={{ fontSize: '16px', marginBottom: '4px' }}>
              Ошибка обработки
            </p>
            <p className="text-secondary" style={{ fontSize: '14px' }}>
              {publication.reason || publication.summary || 'Модель недоступна. Попробуйте позже.'}
            </p>
          </div>
        </div>
      )}

      {/* Затронутые пункты регламента */}
      {publication.matches.length > 0 && (
        <div style={{ marginTop: '32px' }}>
          <div className="animate-card-in" style={{ animationDelay: '0.2s', marginBottom: '16px' }}>
            <div className="flex items-center gap-2" style={{ marginBottom: '8px' }}>
              <BookOpen size={20} className="text-primary" />
              <h2 className="text-dark font-semibold" style={{ fontSize: '20px' }}>
                Затронутые пункты регламента
              </h2>
            </div>
            <p className="text-secondary" style={{ fontSize: '12px' }}>
              Регламент: {publication.regulation_version || 'нет данных'}
            </p>
          </div>

          <div className="space-y-4">
            {publication.matches.map((match, index) => (
              <MatchItem
                key={`${match.clause_id}-${index}`}
                match={match}
                regulationVersion={publication.regulation_version || 'нет данных'}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
