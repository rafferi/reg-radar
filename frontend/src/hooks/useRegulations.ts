import { useState } from 'react';
import type { RegulationVersion, RegulationClause } from '../types/api';
import { mockRegulationVersions, mockClauses } from '../data/mockRegulation';

export function useRegulations() {
  const [versions, setVersions] = useState<RegulationVersion[]>(mockRegulationVersions);
  const [clauses, setClauses] = useState<Record<string, RegulationClause[]>>(mockClauses);
  const [loading] = useState(false);

  const activeVersion = versions.find((v) => v.is_active);

  const uploadMarkdown = (name: string, markdown: string, version: string): void => {
    // TODO: заменить мок на fetch('/regulations', {method:'POST', body: ...}) когда Артём сделает API

    // Грубый парсинг: считаем количество строк, начинающихся с "## " или "### "
    const lines = markdown.split('\n');
    const clauseCount = lines.filter(
      (line) => line.trim().startsWith('## ') || line.trim().startsWith('### '),
    ).length;

    const nowISO = new Date().toISOString();

    const newVersion: RegulationVersion = {
      name,
      version,
      status: 'active',
      is_active: true,
      clause_count: clauseCount,
      created_at: nowISO,
      error_message: null,
      clauses: [],
    };

    // Помечаем прежнюю активную версию как неактивную
    setVersions((prev) =>
      [newVersion, ...prev].map((v) =>
        v.version !== version
          ? { ...v, is_active: false, status: v.is_active ? 'inactive' : v.status }
          : v,
      ),
    );

    // Добавляем пустой массив пунктов для новой версии (MVP не парсит реальные пункты)
    setClauses((prev) => ({
      ...prev,
      [version]: [],
    }));
  };

  const activateVersion = (version: string): void => {
    // TODO: заменить мок на fetch(`/regulations/${version}/activate`)

    setVersions((prev) =>
      prev.map((v) => ({
        ...v,
        is_active: v.version === version,
        status: v.version === version ? 'active' : 'inactive',
      })),
    );
  };

  return { versions, clauses, activeVersion, loading, uploadMarkdown, activateVersion };
}