import type { RegulationVersion, RegulationClause } from '../types/api';

const now = new Date();
const oneDayAgo = new Date(now.getTime() - 24 * 60 * 60 * 1000).toISOString();
const twoDaysAgo = new Date(now.getTime() - 2 * 24 * 60 * 60 * 1000).toISOString();

// ============================================================
// MOCK REGULATION VERSIONS — 2 учебные версии регламента
// ============================================================
export const mockRegulationVersions: RegulationVersion[] = [
  {
    name: 'Учебный регламент финансовой отчётности',
    version: 'training-v1',
    status: 'active',
    is_active: true,
    clause_count: 2,
    created_at: twoDaysAgo,
    error_message: null,
  },
  {
    name: 'Учебный регламент финансовой отчётности (ред. 2)',
    version: 'training-v2',
    status: 'inactive',
    is_active: false,
    clause_count: 3,
    created_at: oneDayAgo,
    error_message: null,
  },
];

// ============================================================
// MOCK CLAUSES — словарь пунктов по версии
// ============================================================
export const mockClauses: Record<string, RegulationClause[]> = {
  'training-v1': [
    {
      clause_id: '4.1',
      process: 'Сбор первичных данных',
      text: 'Бухгалтер сверяет реестр кассовых операций до 10:00 рабочего дня.',
    },
    {
      clause_id: '4.2',
      process: 'Подготовка ежемесячного отчёта',
      text: 'Бухгалтер готовит выгрузку по утверждённому перечню полей.',
    },
  ],
  'training-v2': [
    {
      clause_id: '4.1',
      process: 'Сбор первичных данных',
      text: 'Бухгалтер сверяет реестр кассовых операций до 10:00 рабочего дня.',
    },
    {
      clause_id: '4.2',
      process: 'Подготовка ежемесячного отчёта',
      text: 'Бухгалтер готовит выгрузку по обновлённому перечню полей с учётом поля «Вид операции».',
    },
    {
      clause_id: '4.3',
      process: 'Контроль отправки отчёта в Банк России',
      text: 'Главный бухгалтер проверяет контрольные суммы и подтверждает отправку отчёта в Банк России.',
    },
  ],
};