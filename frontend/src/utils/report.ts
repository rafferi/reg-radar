import { reportInline, reportSource } from './reportIntegrity';
import type { Publication } from '../types/api';
import { formatDate } from './format';

function getStatusLabel(publication: Publication): string {
  if (publication.processing_status === 'pending') return 'Обработка';
  if (publication.processing_status === 'failed') return 'Ошибка';
  switch (publication.decision) {
    case 'relevant':
      return 'Релевантно';
    case 'irrelevant':
      return 'Не относится';
    case 'needs_review':
      return 'Требует проверки';
    default:
      return 'Не определено';
  }
}

export function buildReportMarkdown(
  publications: Publication[],
  fromDate: string,
  toDate: string,
  demo = true,
): string {
  const filtered = publications.filter(
    (p) => p.published_on >= fromDate && p.published_on <= toDate,
  );

  if (filtered.length === 0) {
    return `# Сводка регуляторного радара

${demo ? 'Учебные данные.' : 'Данные приложения.'}

Нет публикаций за выбранный период (${formatDate(fromDate)} — ${formatDate(toDate)}).`;
  }

  const attentionCount = filtered.filter(
    (p) => p.decision === 'relevant' || p.decision === 'needs_review',
  ).length;

  const lines: string[] = [];
  lines.push('# Сводка регуляторного радара');
  lines.push('');
  lines.push(demo ? 'Учебные данные.' : 'Данные приложения.');
  lines.push('');
  lines.push(`## Период: ${formatDate(fromDate)} — ${formatDate(toDate)}`);
  lines.push('');
  lines.push(
    `Всего публикаций: ${filtered.length}. Из них требуют внимания: ${attentionCount}.`,
  );
  lines.push('');
  lines.push('---');
  lines.push('');

  filtered.forEach((p) => {
    lines.push(`### ${reportInline(p.title)}`);
    lines.push('');
    lines.push(`- **Источник:** ${reportInline(p.source_name)}`);
    lines.push(`- **Дата публикации:** ${formatDate(p.published_on)}`);
    lines.push(`- **Редакция:** ${p.revision}`);
    lines.push(`- **Статус:** ${getStatusLabel(p)}`);
    lines.push(`- **Версия регламента:** ${reportInline(p.regulation_version || "—")}`);
    if (p.topic) lines.push(`- **Тема:** ${reportInline(p.topic)}`);
    lines.push(`- **Ссылка:** ${reportSource(p.source_url) ?? 'Недоступна'}`);
    lines.push('');

    if (p.reason) lines.push('**Причина:** ' + reportInline(p.reason), '');
    if (p.summary) {
      lines.push(`**Резюме:** ${reportInline(p.summary)}`);
      lines.push('');
    }

    if (p.matches.length > 0) {
      lines.push(`**Затронутые пункты регламента** (версия ${reportInline(p.regulation_version)}):`);
      lines.push('');
      p.matches.forEach((m) => {
        lines.push(`- **Пункт ${reportInline(m.clause_id)}** — ${reportInline(m.process)}`);
        lines.push(`  - Из публикации: "${reportInline(m.publication_quote)}"`);
        lines.push(`  - Из регламента: "${reportInline(m.clause_quote)}"`);
        lines.push(`  - Действие: ${reportInline(m.action)}`);
        lines.push('');
      });
    }

    lines.push('---');
    lines.push('');
  });

  return lines.join('\n');
}
