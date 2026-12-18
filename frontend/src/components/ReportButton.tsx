import { useState } from 'react';
import { Download, Printer, CheckCircle2 } from 'lucide-react';
import type { Publication } from '../types/api';
import { api, errorText, isDemo } from '../utils/apiClient';
import { buildReportMarkdown } from '../utils/report';
import { downloadDocx, printReport } from '../utils/reportExport';

interface ReportButtonProps {
  publications: Publication[];
}

const toISODate = (d: Date): string => {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

const daysAgo = (n: number): string => {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return toISODate(d);
};

const firstDayOfMonth = (): string => {
  const now = new Date();
  const first = new Date(now.getFullYear(), now.getMonth(), 1);
  return toISODate(first);
};

export default function ReportButton({ publications }: ReportButtonProps) {
  const todayDate = new Date();
  const firstDay = new Date(todayDate.getFullYear(), todayDate.getMonth(), 1);

  const [fromDate, setFromDate] = useState<string>(toISODate(firstDay));
  const [toDate, setToDate] = useState<string>(toISODate(todayDate));
  const [downloaded, setDownloaded] = useState<boolean>(false);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const todayISO = toISODate(todayDate);
  const allDates = publications.map((publication) => publication.published_on).filter(Boolean).sort();
  const validRange = Boolean(fromDate && toDate && fromDate <= toDate);

  const presets = [
    { label: 'Последняя неделя', from: daysAgo(6), to: todayISO },
    { label: 'Этот месяц', from: firstDayOfMonth(), to: todayISO },
    { label: 'Квартал', from: daysAgo(90), to: todayISO },
    { label: 'Всё время', from: allDates[0] ?? todayISO, to: allDates.at(-1) ?? todayISO },
  ];

  const activePreset = presets.find(
    (p) => p.from === fromDate && p.to === toDate,
  );

  const handleDownload = async (format: 'docx' | 'pdf') => {
    if (!validRange) return;
    setBusy(true); setError(''); setDownloaded(false);
    try {
      const markdown = isDemo() ? buildReportMarkdown(publications, fromDate, toDate) : await (await api.report(fromDate, toDate)).text();
      if (format === 'pdf') {
        printReport(markdown);
      } else {
        downloadDocx(markdown, `reg-radar-${fromDate}-${toDate}`);
      }

    setDownloaded(true);
    setTimeout(() => setDownloaded(false), 3000);
    } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };

  return <section className="panel report-panel">
    <div className="panel-heading"><h2>Сводка за период</h2></div>
    <div className="filter-buttons report-presets" role="group" aria-label="Период отчёта">
      {presets.map(p=><button key={p.label} aria-pressed={activePreset?.label===p.label} onClick={()=>{setFromDate(p.from);setToDate(p.to);}}>{p.label}</button>)}
    </div>
    <div className="report-dates">
      <label>С<input type="date" value={fromDate} onChange={e=>setFromDate(e.target.value)}/></label>
      <label>По<input type="date" value={toDate} onChange={e=>setToDate(e.target.value)}/></label>
    </div>
    {!validRange && <p role="alert" className="report-status text-error">Укажите обе даты. Дата начала должна быть не позже даты окончания.</p>}
    <div className="report-actions">
      <button onClick={()=>handleDownload('docx')} disabled={!validRange||busy} className="glass-button-primary"><Download size={16}/>{busy?'Подготовка…':'Скачать сводку (Word)'}</button>
      <button onClick={()=>handleDownload('pdf')} disabled={!validRange||busy} className="glass-button-secondary"><Printer size={16}/>Печать / сохранить PDF</button>
    </div>
    {error && <p role="alert" className="report-status text-error">{error}</p>}
    {downloaded && <p role="status" className="report-status text-success flex items-center gap-2"><CheckCircle2 size={16}/>Сводка готова</p>}
  </section>;
}
