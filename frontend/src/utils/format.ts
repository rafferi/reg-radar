import type { Decision, ProcessingStatus } from '../types/api';

/**
 * Преобразует ISO дату "2026-12-01" в формат "01.12.2026"
 */
export function formatDate(isoDate: string | null): string {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return "нет даты";
  const [year, month, day] = isoDate.split('-');
  return `${day}.${month}.${year}`;
}

/**
 * Преобразует ISO datetime "2026-12-03T14:29:00Z" в "03.12.2026, 14:29" (локальное время)
 */
export function formatDateTime(isoDateTime: string): string {
  const d = new Date(isoDateTime);
  const day = String(d.getDate()).padStart(2, '0');
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const year = d.getFullYear();
  const hours = String(d.getHours()).padStart(2, '0');
  const minutes = String(d.getMinutes()).padStart(2, '0');
  return `${day}.${month}.${year}, ${hours}:${minutes}`;
}

/**
 * Преобразует ISO datetime в относительное время на русском:
 * "1 час назад", "5 минут назад", "2 дня назад"
 */
export function formatRelativeTime(isoDateTime: string | null): string {
  if (!isoDateTime || !Number.isFinite(Date.parse(isoDateTime))) return "нет данных";
  const now = Date.now();
  const then = new Date(isoDateTime).getTime();
  const diffMs = then - now;

  const diffSec = Math.round(diffMs / 1000);
  const diffMin = Math.round(diffMs / (1000 * 60));
  const diffHour = Math.round(diffMs / (1000 * 60 * 60));
  const diffDay = Math.round(diffMs / (1000 * 60 * 60 * 24));

  const rtf = new Intl.RelativeTimeFormat('ru', { style: 'long' });

  if (Math.abs(diffSec) < 60) return rtf.format(diffSec, 'second');
  if (Math.abs(diffMin) < 60) return rtf.format(diffMin, 'minute');
  if (Math.abs(diffHour) < 24) return rtf.format(diffHour, 'hour');
  return rtf.format(diffDay, 'day');
}

/**
 * Возвращает Tailwind-класс и текст подписи для бейджа решения.
 * Приоритет: pending/failed статусы → решение по relevance.
 */
export function getDecisionBadge(
  decision: Decision,
  processingStatus: ProcessingStatus,
): { className: string; label: string } {
  if (processingStatus === 'pending') {
    return { className: 'badge badge-info', label: 'Обработка…' };
  }
  if (processingStatus === 'failed') {
    return { className: 'badge badge-error', label: 'Ошибка обработки' };
  }
  if (decision === 'relevant') {
    return { className: 'badge badge-success', label: 'Релевантно' };
  }
  if (decision === 'irrelevant') {
    return { className: 'badge badge-neutral', label: 'Не относится' };
  }
  if (decision === 'needs_review') {
    return { className: 'badge badge-warning', label: 'Нужна проверка' };
  }
  return { className: 'badge badge-neutral', label: '—' };
}