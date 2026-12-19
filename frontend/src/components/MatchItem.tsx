import { FileText, BookOpen, ArrowUpRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { Match } from '../types/api';

export default function MatchItem({match,regulationVersion}:{match:Match;regulationVersion:string}) {
  const query=new URLSearchParams({version:regulationVersion,clause:match.clause_id});
  return <article className="glass-card match-card">
    <header className="match-header"><h3>{match.process}</h3><Link className="clause-link" to={`/regulations?${query}`}>Пункт {match.clause_id}<ArrowUpRight size={14}/></Link></header>
    <div className="quote-grid">
      <div className="quote-card"><div className="quote-label"><FileText size={16} strokeWidth={1.5}/>Из публикации</div><blockquote>{match.publication_quote}</blockquote></div>
      <div className="quote-card"><div className="quote-label"><BookOpen size={16} strokeWidth={1.5}/>Из регламента</div><blockquote>{match.clause_quote}</blockquote></div>
    </div>
    <div className="action-note"><strong>Рекомендуемое действие</strong>{match.action}</div>
  </article>;
}
