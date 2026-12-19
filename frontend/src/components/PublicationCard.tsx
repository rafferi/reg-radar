import { Link } from 'react-router-dom';
import { ChevronRight, FileText } from 'lucide-react';
import { formatDate, getDecisionBadge } from '../utils/format';
import type { Publication } from '../types/api';
import Badge from './Badge';

type BadgeVariant = 'success' | 'warning' | 'error' | 'neutral' | 'info';
export default function PublicationCard({ publication }: { publication: Publication }) {
  const badge = getDecisionBadge(publication.decision, publication.processing_status);
  const variant: BadgeVariant = badge.className.includes('success') ? 'success' : badge.className.includes('warning') ? 'warning' : badge.className.includes('error') ? 'error' : badge.className.includes('info') ? 'info' : 'neutral';
  const path = '/publication/' + encodeURIComponent(publication.id) + '?' + new URLSearchParams({
    revision: String(publication.revision),
    ...(publication.regulation_version ? { regulation_version: publication.regulation_version } : {}),
  });
  return <Link to={path} className="publication-row">
    <div className="document-main">
      <div className="document-icon"><FileText size={18} strokeWidth={1.5}/></div>
      <div className="document-copy">
        <div className="document-meta"><span>{publication.source_name}</span><span>·</span><time dateTime={publication.published_on}>{formatDate(publication.published_on)}</time></div>
        <h3>{publication.title}</h3>
        {publication.summary && <p className="document-summary">{publication.summary}</p>}
        {publication.matches.length > 0 && <span className="match-count">Затронуто пунктов: {publication.matches.length}</span>}
      </div>
    </div>
    <div className="document-status"><Badge variant={variant} label={badge.label}/><ChevronRight className="row-arrow" size={16}/></div>
  </Link>;
}
