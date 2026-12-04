import type { Publication, SourceStatus } from '../types/api';

// Динамические даты для статуса источников
const now = new Date();
const oneHourAgo = new Date(now.getTime() - 60 * 60 * 1000).toISOString();
const fiveMinutesAgo = new Date(now.getTime() - 5 * 60 * 1000).toISOString();

// ============================================================
// MOCK PUBLICATIONS — 5 учебных публикаций
// ============================================================
export const mockPublications: Publication[] = [
  {
    id: 'demo-01',
    revision: 1,
    title: 'Указание Банка России о внесении изменений в форму 0420808',
    source: 'cbr',
    source_name: 'Банк России',
    source_url: 'https://cbr.ru/Queries/UniSSL/GetPublication/123456/789',
    published_on: '2026-12-01',
    processing_status: 'completed',
    decision: 'relevant',
    summary: 'В форме появилось поле «Вид операции».',
    regulation_version: 'training-v1',
    matches: [
      {
        clause_id: '4.2',
        process: 'Подготовка ежемесячного отчёта',
        publication_quote: 'В форму добавляется поле «Вид операции».',
        clause_quote: 'Бухгалтер готовит выгрузку по утверждённому перечню полей.',
        action: 'Сверить перечень полей выгрузки с новой формой.',
      },
    ],
  },
  {
    id: 'demo-02',
    revision: 1,
    title: 'Информационное письмо о ставках рефинансирования на IV квартал 2026 года',
    source: 'cbr',
    source_name: 'Банк России',
    source_url: 'https://cbr.ru/Queries/UniSSL/GetPublication/987654/321',
    published_on: '2026-12-02',
    processing_status: 'completed',
    decision: 'irrelevant',
    summary: 'Документ касается ставок рефинансирования и не относится к отчётности.',
    regulation_version: 'training-v1',
    matches: [],
  },
  {
    id: 'demo-03',
    revision: 1,
    title: 'Постановление Правительства РФ №2341 об актуализации требований к отчётности',
    source: 'pravo',
    source_name: 'Официальное опубликование',
    source_url: 'http://publication.pravo.gov.ru/Document/View/0001202612030045',
    published_on: '2026-12-03',
    processing_status: 'completed',
    decision: 'needs_review',
    summary: 'Не удалось извлечь текст из PDF. Документ требует ручной проверки.',
    regulation_version: 'training-v1',
    matches: [],
  },
  {
    id: 'demo-04',
    revision: 1,
    title: 'Указание Банка России о порядке заполнения отчётных форм кредитных организаций',
    source: 'cbr',
    source_name: 'Банк России',
    source_url: 'https://cbr.ru/Queries/UniSSL/GetPublication/555123/999',
    published_on: '2026-12-04',
    processing_status: 'pending',
    decision: null,
    summary: '',
    regulation_version: 'training-v1',
    matches: [],
  },
  {
    id: 'demo-05',
    revision: 1,
    title: 'Приказ ФНС и ЦБ РФ об обновлении формата выгрузки отчётности',
    source: 'pravo',
    source_name: 'Официальное опубликование',
    source_url: 'http://publication.pravo.gov.ru/Document/View/0001202612030078',
    published_on: '2026-12-03',
    processing_status: 'completed',
    decision: 'relevant',
    summary: 'Обновлён перечень полей выгрузки, добавлен контроль отправки отчёта.',
    regulation_version: 'training-v1',
    matches: [
      {
        clause_id: '4.2',
        process: 'Подготовка ежемесячного отчёта',
        publication_quote: 'В форму добавляется поле «Вид операции».',
        clause_quote: 'Бухгалтер готовит выгрузку по утверждённому перечню полей.',
        action: 'Сверить перечень полей выгрузки с новой формой.',
      },
      {
        clause_id: '4.3',
        process: 'Контроль отправки отчёта в Банк России',
        publication_quote: 'Срок направления отчётности сокращён до трёх рабочих дней после отчётной даты.',
        clause_quote: 'Главный бухгалтер проверяет контрольные суммы и подтверждает отправку отчёта в Банк России.',
        action: 'Обновить календарь отправки отчётности и проверить контрольные суммы.',
      },
    ],
  },
];

// ============================================================
// MOCK SOURCES — статусы 2 источников мониторинга
// ============================================================
export const mockSources: SourceStatus[] = [
  {
    source: 'cbr',
    source_name: 'Банк России',
    last_success: oneHourAgo,
    last_attempt: oneHourAgo,
    error: null,
  },
  {
    source: 'pravo',
    source_name: 'Официальное опубликование',
    last_success: null,
    last_attempt: fiveMinutesAgo,
    error: 'Источник недоступен: таймаут соединения',
  },
];