import { useParams, useNavigate } from 'react-router-dom';
import { ExternalLink, AlertTriangle, AlertCircle } from 'lucide-react';
import { usePublications } from '../hooks/usePublications';
import MatchItem from '../components/MatchItem';
import { formatDate, getDecisionBadge } from '../utils/format';

export default function DetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { getPublication } = usePublications();

  const publication = id ? getPublication(id) : undefined;

  if (!publication) {
    return (
      <div className="max-w-4xl mx-auto px-6 py-8">
        <div className="glass-card text-center" style={{ padding: '48px 24px' }}>
          <p className="text-main font-medium" style={{ fontSize: '18px', marginBottom: '16px' }}>
            Публикация не найдена
          </p>
          <button onClick={() => navigate('/')} className="glass-button-secondary">
            ← Назад к ленте
          </button>
        </div>
      </div>
    );
  }

  const badge = getDecisionBadge(publication.decision, publication.processing_status);

  return (
    <div className="max-w-4xl mx-auto px-6 py-8">
      {/* Кнопка назад */}
      <button onClick={() => navigate('/')} className="glass-button-secondary" style={{ marginBottom: '24px' }}>
        ← Назад к ленте
      </button>

      {/* Заголовок */}
      <h1 className="text-dark font-bold" style={{ fontSize: '28px', marginBottom: '12px' }}>
        {publication.title}
      </h1>

      {/* Мета-строка */}
      <div className="flex flex-wrap items-center gap-3" style={{ marginBottom: '24px' }}>
        <span className="text-secondary" style={{ fontSize: '14px' }}>
          {publication.source_name}
        </span>
        <span className="text-secondary">·</span>
        <span className="text-secondary" style={{ fontSize: '14px' }}>
          {formatDate(publication.published_on)}
        </span>
        <span className="text-secondary">·</span>
        <span className="text-secondary" style={{ fontSize: '14px' }}>
          Регламент: {publication.regulation_version}
        </span>
        <span className="text-secondary">·</span>
        <span className={badge.className}>{badge.label}</span>
        {publication.revision > 1 && (
          <span className="text-secondary" style={{ fontSize: '12px' }}>
            ред. {publication.revision}
          </span>
        )}
      </div>

      {/* Кнопка открыть источник */}
      <button
        onClick={() => window.open(publication.source_url, '_blank')}
        className="glass-button-primary inline-flex items-center gap-2"
        style={{ marginBottom: '24px' }}
      >
        <ExternalLink size={16} />
        Открыть источник
      </button>

      {/* Резюме */}
      {publication.summary && (
        <div style={{ marginTop: '24px' }}>
          <p
            className="text-secondary uppercase tracking-wide"
            style={{ fontSize: '12px', marginBottom: '8px' }}
          >
            Резюме
          </p>
          <div className="glass-card">
            <p className="text-main" style={{ fontSize: '14px' }}>
              {publication.summary}
            </p>
          </div>
        </div>
      )}

      {/* Спец-блок: нужна проверка */}
      {publication.decision === 'needs_review' && (
        <div className="glass-card flex items-start gap-3" style={{ marginTop: '24px', borderLeft: '4px solid #F59E0B' }}>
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
        <div className="glass-card flex items-center gap-3" style={{ marginTop: '24px' }}>
          <div
            className="animate-spin rounded-full border-2 border-primary border-t-transparent"
            style={{ width: '24px', height: '24px', flexShrink: 0 }}
          />
          <p className="text-secondary" style={{ fontSize: '14px' }}>
            Документ обрабатывается. Результаты появятся автоматически.
          </p>
        </div>
      )}

      {/* Спец-блок: ошибка обработки */}
      {publication.processing_status === 'failed' && (
        <div className="glass-card flex items-start gap-3" style={{ marginTop: '24px', borderLeft: '4px solid #EF4444' }}>
          <AlertCircle size={20} className="text-error" style={{ flexShrink: 0, marginTop: '2px' }} />
          <div>
            <p className="text-main font-semibold" style={{ fontSize: '16px', marginBottom: '4px' }}>
              Ошибка обработки
            </p>
            <p className="text-secondary" style={{ fontSize: '14px' }}>
              {publication.summary || 'Модель недоступна. Попробуйте позже.'}
            </p>
          </div>
        </div>
      )}

      {/* Затронутые пункты регламента */}
      {publication.matches.length > 0 && (
        <div style={{ marginTop: '32px' }}>
          <h2 className="text-dark font-semibold" style={{ fontSize: '20px', marginBottom: '16px' }}>
            Затронутые пункты регламента
          </h2>
          <p className="text-secondary" style={{ fontSize: '12px', marginBottom: '16px' }}>
            Регламент: {publication.regulation_version}
          </p>
          <div className="space-y-4">
            {publication.matches.map((match, index) => (
              <MatchItem key={`${match.clause_id}-${index}`} match={match} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}