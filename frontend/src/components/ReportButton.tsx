import { useState } from 'react';
import { Download, Calendar, CheckCircle2 } from 'lucide-react';
import type { Publication } from '../types/api';
import { buildReportMarkdown } from '../utils/report';

interface ReportButtonProps {
  publications: Publication[];
}

const toISODate = (d: Date): string => {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

export default function ReportButton({ publications }: ReportButtonProps) {
  const today = new Date();
  const firstDay = new Date(today.getFullYear(), today.getMonth(), 1);

  const [fromDate, setFromDate] = useState<string>(toISODate(firstDay));
  const [toDate, setToDate] = useState<string>(toISODate(today));
  const [downloaded, setDownloaded] = useState<boolean>(false);

  const handleDownload = () => {
    const markdown = buildReportMarkdown(publications, fromDate, toDate);
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `reg-radar-сводка-${fromDate}-${toDate}.md`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);

    setDownloaded(true);
    setTimeout(() => setDownloaded(false), 3000);
  };

  const inputStyle: React.CSSProperties = {
    border: '1px solid rgba(255, 255, 255, 0.5)',
    background: 'rgba(255, 255, 255, 0.3)',
    borderRadius: '8px',
    padding: '8px 12px',
    fontSize: '14px',
    color: '#1E293B',
  };

  return (
    <div className="glass-card" style={{ padding: '20px' }}>
      <div className="flex items-center gap-2">
        <Calendar size={16} className="text-primary" />
        <h3 className="text-main font-semibold" style={{ fontSize: '14px' }}>
          Сводка за период
        </h3>
      </div>

      <div className="flex gap-2" style={{ marginTop: '8px' }}>
        <label className="flex flex-col gap-1 flex-1" style={{ fontSize: '12px' }}>
          <span className="text-secondary">С</span>
          <input
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
            style={inputStyle}
          />
        </label>
        <label className="flex flex-col gap-1 flex-1" style={{ fontSize: '12px' }}>
          <span className="text-secondary">По</span>
          <input
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
            style={inputStyle}
          />
        </label>
      </div>

      <button
        onClick={handleDownload}
        className="glass-button-primary inline-flex items-center justify-center gap-2"
        style={{ marginTop: '12px', width: '100%' }}
      >
        <Download size={16} />
        Скачать сводку (Markdown)
      </button>

      {downloaded && (
        <div className="flex items-center gap-2" style={{ marginTop: '12px' }}>
          <CheckCircle2 size={16} className="text-success" />
          <span className="text-success" style={{ fontSize: '13px', fontWeight: 500 }}>
            Сводка готова
          </span>
        </div>
      )}
    </div>
  );
}