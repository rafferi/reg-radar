import { useNavigate } from 'react-router-dom';
import { formatDate, getDecisionBadge } from '../utils/format';
import type { Publication } from '../types/api';

interface PublicationCardProps {
  publication: Publication;
}

export default function PublicationCard({ publication }: PublicationCardProps) {
  const navigate = useNavigate();
  const badge = getDecisionBadge(publication.decision, publication.processing_status);

  return (
    <div
      onClick={() => navigate(`/publication/${publication.id}`)}
      className="glass-card cursor-pointer transition-all duration-200 hover:-translate-y-0.5 hover:shadow-lg"
    >
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-main font-semibold truncate" style={{ fontSize: '18px' }}>
          {publication.title}
        </h3>
        <span className={`${badge.className} whitespace-nowrap`}>{badge.label}</span>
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
    </div>
  );
}