import { Link } from 'react-router-dom';
import { formatDate, getDecisionBadge } from '../utils/format';
import type { Publication } from '../types/api';
import Badge from './Badge';

interface PublicationCardProps {
  publication: Publication;
}

type BadgeVariant = 'success' | 'warning' | 'error' | 'neutral' | 'info';

export default function PublicationCard({ publication }: PublicationCardProps) {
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

  const getBorderLeft = (): string => {
    if (publication.processing_status === 'pending') return '4px solid #60A5FA';
    if (publication.processing_status === 'failed') return '4px solid #EF4444';
    if (publication.decision === 'relevant') return '4px solid #7C5CFC';
    if (publication.decision === 'needs_review') return '4px solid #F59E0B';
    if (publication.decision === 'irrelevant') return '4px solid #94A3B8';
    return '4px solid rgba(255, 255, 255, 0.5)';
  };

  return (
    <Link
      to={'/publication/' + encodeURIComponent(publication.id) + '?' + new URLSearchParams({
        revision: String(publication.revision),
        ...(publication.regulation_version ? { regulation_version: publication.regulation_version } : {}),
      })}
      className="glass-card glass-card-hover block"
      style={{
        borderLeft: getBorderLeft(),
        backgroundColor: 'rgba(255, 255, 255, 0.35)',
        backdropFilter: 'blur(28px) saturate(1.4)',
        WebkitBackdropFilter: 'blur(28px) saturate(1.4)',
        borderTop: '1px solid rgba(255, 255, 255, 0.7)',
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-main font-bold break-words min-w-0" style={{ fontSize: '19px' }}>
          {publication.title}
        </h3>
        <Badge variant={variant} label={badge.label} />
      </div>

      <p className="text-secondary" style={{ fontSize: '12px', marginTop: '4px' }}>
        {publication.source_name} · {formatDate(publication.published_on)}
      </p>

      {publication.summary && (
        <p className="text-secondary" style={{ fontSize: '14px', marginTop: '8px' }}>
          {publication.summary}
        </p>
      )}

      {publication.matches.length > 0 && (
        <p className="text-primary font-medium" style={{ fontSize: '12px', marginTop: '8px' }}>
          Затронуто пунктов: {publication.matches.length}
        </p>
      )}
    </Link>
  );
}
