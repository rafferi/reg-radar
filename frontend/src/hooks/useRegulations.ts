import { useState } from 'react';
import type { RegulationVersion, RegulationClause } from '../types/api';
import { mockRegulationVersions, mockClauses } from '../data/mockRegulation';

function parseDemoClauses(markdown: string): RegulationClause[] {
  const clauses: RegulationClause[] = [];
  const seen = new Set<string>();
  let current: RegulationClause | undefined;
  let fence: string | undefined;

  for (const line of markdown.replace(/^\uFEFF/, '').split(/\r?\n/)) {
    const marker = line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/);
    if (marker && (!fence || (marker[1].startsWith(fence) && !marker[2].trim()))) {
      fence = fence ? undefined : marker[1];
    } else if (!fence) {
      const heading = line.match(/^ {0,3}#{1,6}[ \t]+(\d+(?:\.\d+)*)\.?[ \t]+(\S.*)$/);
      if (heading) {
        const [, clauseId, process] = heading;
        if (seen.has(clauseId)) throw new Error('Пункт ' + clauseId + ' встречается дважды.');
        seen.add(clauseId);
        current = { clause_id: clauseId, process: process.replace(/[ \t]+#+[ \t]*$/, '').trim(), text: '' };
        clauses.push(current);
        continue;
      }
    }
    if (current) current.text += line + '\n';
  }

  if (!clauses.length) throw new Error('Добавьте хотя бы один пронумерованный заголовок, например «## 4.2 Подготовка отчёта».');
  return clauses.map((clause) => {
    const text = clause.text.trim();
    if (!text) throw new Error('Добавьте текст пункта ' + clause.clause_id + '.');
    return { ...clause, text };
  });
}

export function useRegulations(initialVersions?: RegulationVersion[]) {
  const [versions, setVersions] = useState<RegulationVersion[]>(() =>
    initialVersions ?? mockRegulationVersions.map((version) => ({
      ...version,
      clauses: mockClauses[version.version],
    })),
  );
  const activeVersion = versions.find((version) => version.is_active);

  const uploadMarkdown = (name: string, markdown: string, version: string): void => {
    if (versions.some((existing) => existing.version === version)) {
      throw new Error('Такая версия уже существует. Укажите другой номер версии.');
    }

    const clauses = parseDemoClauses(markdown);
    const newVersion: RegulationVersion = {
      name,
      version,
      status: 'active',
      is_active: true,
      clause_count: clauses.length,
      created_at: new Date().toISOString(),
      error_message: null,
      clauses,
    };
    setVersions((previous) => [
      newVersion,
      ...previous.map((entry) =>
        entry.is_active ? { ...entry, is_active: false, status: 'inactive' as const } : entry,
      ),
    ]);
  };

  const activateVersion = (version: string): void => {
    setVersions((previous) => {
      if (!previous.some((entry) => entry.version === version && entry.status === 'inactive')) {
        return previous;
      }
      return previous.map((entry) => {
        if (entry.version === version) return { ...entry, is_active: true, status: 'active' };
        if (entry.is_active) return { ...entry, is_active: false, status: 'inactive' };
        return entry;
      });
    });
  };

  return { versions, activeVersion, uploadMarkdown, activateVersion };
}
