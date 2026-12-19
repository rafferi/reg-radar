import test from 'node:test';
import assert from 'node:assert/strict';
import { api, toPublication, ApiError } from '../src/utils/apiClient.ts';

const pending = { id: 'id/1', revision: 2, title: 'Test', source: 'cbr', source_name: 'CBR', source_url: 'https://example.org', published_on: null, summary: null, reason: 'Pending', topic: null, regulation_version: null, matches: [], processing_status: 'pending', decision: null };
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
test('nullable publication fields and reason', () => {
  const card = toPublication(pending);
  assert.equal(card.published_on, '');
  assert.equal(card.regulation_version, '');
  assert.equal(card.reason, 'Pending');
  assert.throws(() => toPublication({ ...pending, matches: null }));
});
test('feed and historical detail', async t => {
  t.mock.method(globalThis, 'fetch', async url => {
    if (url === '/api/publications') return json([pending]);
    assert.equal(url, '/api/publications/id%2F1?revision=2&regulation_version=v+1');
    return json(pending);
  });
  assert.equal((await api.publications()).length, 1);
  assert.equal((await api.publication('id/1', '2', 'v 1')).revision, 2);
});
test('multipart upload preserves UTF-8 and boundary', async t => {
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/regulations');
    assert.equal(init.method, 'POST');
    assert.equal(init.headers['Content-Type'], undefined);
    assert.equal(init.body.get('name'), 'Регламент');
    assert.equal(init.body.get('version'), 'v2');
    assert.equal(await init.body.get('file').text(), '## 1 Тест');
    return json({ version: 'v2', status: 'indexing' }, 201);
  });
  assert.equal((await api.upload('Регламент', 'v2', '## 1 Тест')).status, 'indexing');
});
test('settings, mark read and null source status', async t => {
  const settings = { interval_seconds: 60, timezone: 'Europe/Moscow', sources: ['cbr'], notifications_enabled: true };
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    if (url.endsWith('/sources/status')) return json([{ source: 'cbr', last_attempt: null, last_success: null, error: null }]);
    if (url.endsWith('/settings')) { assert.equal(init.method, 'PATCH'); assert.deepEqual(JSON.parse(init.body), settings); return json(settings); }
    assert.equal(url, '/api/notifications/a%2Fb/read'); assert.equal(init.method, 'PATCH'); return json({ id: 'a/b', read: true });
  });
  assert.equal((await api.sources())[0].last_attempt, null);
  assert.deepEqual(await api.saveSettings(settings), settings);
  assert.equal((await api.readNotification('a/b')).read, true);
});
test('server error does not return demo content', async t => {
  t.mock.method(globalThis, 'fetch', async () => json({ error: { message: 'Недоступно' } }, 503));
  await assert.rejects(api.publications(), e => e instanceof ApiError && e.status === 503 && e.message === 'Недоступно');
});
test('reject HTML fallback and download Markdown', async t => {
  t.mock.method(globalThis, 'fetch', async url => url.startsWith('/api/reports?') ? new Response('# Отчёт', { headers: { 'content-type': 'text/markdown' } }) : new Response('<html>', { headers: { 'content-type': 'text/html' } }));
  await assert.rejects(api.publications(), /формат/);
  assert.equal(await (await api.report('2026-12-01','2026-12-18')).text(), '# Отчёт');
});

test('network errors explain backend connectivity without demo fallback', async t => {
  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('Failed to fetch'); });
  await assert.rejects(api.publications(), e => e instanceof ApiError && e.status === 0 && e.message.includes('/api/health'));
});
test('proxy failures explain backend connectivity', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('<html>Bad Gateway</html>', {status:502}));
  await assert.rejects(api.regulations(), e => e.status === 502 && e.message.includes('/api/health'));
});
