import { useState } from 'react';
import { Download, Calendar, CheckCircle2 } from 'lucide-react';
import type { Publication } from '../types/api';
import { buildReportMarkdown } from '../utils/report';

interface ReportButtonProps {
  publications: Publication[];
  savedScenario: boolean;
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

export default function ReportButton({ publications, savedScenario }: ReportButtonProps) {
  const todayDate = new Date();
  const firstDay = new Date(todayDate.getFullYear(), todayDate.getMonth(), 1);

  const allDates = publications.map((publication) => publication.published_on).sort();
  const todayISO = toISODate(todayDate);
  const earliest = allDates[0] ?? todayISO;
  const latest = allDates.at(-1) ?? todayISO;
  const [fromDate, setFromDate] = useState(savedScenario ? earliest : toISODate(firstDay));
  const [toDate, setToDate] = useState(savedScenario ? latest : todayISO);
  const [downloaded, setDownloaded] = useState<boolean>(false);

  const validRange = Boolean(fromDate && toDate && fromDate <= toDate);

  const presets = [
    { label: 'Последняя неделя', from: daysAgo(6), to: todayISO },
    { label: 'Этот месяц', from: firstDayOfMonth(), to: todayISO },
    { label: 'Квартал', from: daysAgo(90), to: todayISO },
    { label: 'Всё время', from: earliest, to: latest },
  ];

  const activePreset = presets.find(
    (p) => p.from === fromDate && p.to === toDate,
  );

  const handleDownload = () => {
    if (!validRange) return;
    const markdown = buildReportMarkdown(publications, fromDate, toDate, savedScenario);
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

  return (
    <div className="glass-card" style={{ padding: '20px' }}>
      {/* Заголовок */}
      <div className="flex items-center gap-2">
        <Calendar size={16} className="text-primary" />
        <h3 className="text-main font-semibold" style={{ fontSize: '14px' }}>
          Сводка за период
        </h3>
      </div>

      {/* Ряд пресетов */}
      <div className="flex flex-wrap gap-2" style={{ marginTop: '12px' }}>
        {presets.map((preset) => {
          const isActive = activePreset?.label === preset.label;
          return (
            <button
              key={preset.label}
              onClick={() => {
                setFromDate(preset.from);
                setToDate(preset.to);
              }}
              className={`rounded-full cursor-pointer transition-all duration-150 ${
                isActive
                  ? 'bg-primary text-white'
                  : 'bg-white/40 text-main border border-white/50 hover:bg-white/70'
              }`}
              style={{
                padding: '6px 14px',
                fontSize: '12px',
                fontWeight: 500,
                boxShadow: isActive
                  ? '0 4px 12px rgba(124, 92, 252, 0.35)'
                  : 'none',
              }}
            >
              {preset.label}
            </button>
          );
        })}
      </div>

      {/* Ряд с input-ами */}
      <div
        className="flex flex-col gap-2 sm:flex-row"
        style={{ marginTop: '12px', alignItems: 'flex-end' }}
      >
        <label className="flex flex-col flex-1">
          <span
            className="text-secondary"
            style={{ fontSize: '11px', display: 'block', marginBottom: '4px' }}
          >
            С
          </span>
          <input
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
            className="glass-input"
          />
        </label>
        <label className="flex flex-col flex-1">
          <span
            className="text-secondary"
            style={{ fontSize: '11px', display: 'block', marginBottom: '4px' }}
          >
            По
          </span>
          <input
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
            className="glass-input"
          />
        </label>
      </div>
      {!validRange && (
        <p role="alert" className="text-error mt-2 text-sm">
          Укажите обе даты. Дата начала должна быть не позже даты окончания.
        </p>
      )}

      {/* Кнопка скачивания */}
      <button
        onClick={handleDownload}
        disabled={!validRange}
        className="glass-button-primary inline-flex items-center justify-center gap-2"
        style={{ marginTop: '12px', width: '100%' }}
      >
        <Download size={16} />
        Скачать сводку (Markdown)
      </button>

      {/* Сообщение об успехе */}
      {downloaded && (
        <div role="status" className="flex items-center gap-2" style={{ marginTop: '12px' }}>
          <CheckCircle2 size={16} className="text-success" />
          <span
            className="text-success"
            style={{ fontSize: '13px', fontWeight: 500 }}
          >
            Сводка готова
          </span>
        </div>
      )}
    </div>
  );
}
