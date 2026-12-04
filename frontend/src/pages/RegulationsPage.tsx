import { useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, Upload, CheckCircle2 } from 'lucide-react';
import { useRegulations } from '../hooks/useRegulations';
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

export default function RegulationsPage() {
  const { versions, clauses, activeVersion, uploadMarkdown, activateVersion } = useRegulations();

  const [name, setName] = useState('Учебный регламент финансовой отчётности');
  const [version, setVersion] = useState('training-v3');
  const [markdown, setMarkdown] = useState('');
  const [notice, setNotice] = useState<string | null>(null);

  const handleUpload = () => {
    if (!name.trim() || !version.trim()) return;
    uploadMarkdown(name.trim(), markdown, version.trim());
    setNotice(`Регламент загружен. Активная версия: ${version}`);
    setTimeout(() => setNotice(null), 3000);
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

  const activeClauses = activeVersion ? clauses[activeVersion.version] : undefined;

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
            Учебный регламент
          </h1>
        </div>
        <p className="text-secondary" style={{ fontSize: '14px', marginBottom: '24px' }}>
          Загрузите Markdown-файл с пронумерованными пунктами внутреннего регламента
        </p>

        {/* Блок загрузки */}
        <div className="glass-card" style={{ marginBottom: '24px' }}>
          <div className="flex items-center gap-2" style={{ marginBottom: '16px' }}>
            <Upload size={16} className="text-primary" />
            <h2 className="text-dark font-semibold" style={{ fontSize: '16px' }}>
              Загрузить новый регламент
            </h2>
          </div>

          <div className="flex flex-col gap-3" style={{ marginBottom: '12px' }}>
            <input
              type="text"
              placeholder="Название регламента"
              value={name}
              onChange={(e) => setName(e.target.value)}
              style={inputStyle}
            />
            <input
              type="text"
              placeholder="Версия"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              style={inputStyle}
            />
            <textarea
              rows={8}
              placeholder="## 4.1 Сбор данных&#10;Текст пункта...&#10;&#10;## 4.2 Подготовка отчёта&#10;Текст пункта..."
              value={markdown}
              onChange={(e) => setMarkdown(e.target.value)}
              style={{ ...inputStyle, resize: 'vertical', fontFamily: 'monospace' }}
            />
          </div>

          <button
            onClick={handleUpload}
            className="glass-button-primary inline-flex items-center justify-center gap-2"
            style={{ width: '100%' }}
          >
            <Upload size={16} />
            Загрузить и проиндексировать
          </button>

          {notice && (
            <div className="flex items-center gap-2" style={{ marginTop: '12px' }}>
              <CheckCircle2 size={16} className="text-success" />
              <span className="text-success" style={{ fontSize: '13px', fontWeight: 500 }}>
                {notice}
              </span>
            </div>
          )}
        </div>

        {/* Список версий */}
        <div style={{ marginBottom: '24px' }}>
          <h2 className="text-dark font-semibold" style={{ fontSize: '18px', marginBottom: '12px' }}>
            Версии регламента
          </h2>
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
                  ) : (
                    <button
                      onClick={() => activateVersion(v.version)}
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
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Блок пунктов активной версии */}
        {activeVersion ? (
          <div>
            <h2
              className="text-dark font-semibold"
              style={{ fontSize: '18px', marginBottom: '12px' }}
            >
              Пункты регламента: {activeVersion.name}
            </h2>

            {activeClauses && activeClauses.length > 0 ? (
              <div className="space-y-3">
                {activeClauses.map((clause) => (
                  <div key={clause.clause_id} className="glass-card">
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
                          className="text-secondary"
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
                  Пункты будут доступны после подключения API анализа
                </p>
              </div>
            )}
          </div>
        ) : (
          <div className="glass-card text-center">
            <p className="text-secondary" style={{ fontSize: '14px' }}>
              Нет активной версии регламента. Загрузите первую версию выше.
            </p>
          </div>
        )}
      </div>
    </>
  );
}