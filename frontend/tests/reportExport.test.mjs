import test from 'node:test';
import assert from 'node:assert/strict';
import { reportDocx, reportHtml, DOCX_TYPE } from '../src/utils/reportExport.ts';

const markdown = '# Сводка\n\n## Период: 01.12 — 18.12\n- **Источник:** Банк России\n- Ссылка: https://example.org/?x=1&y=2\n### Пункт 4.2\nЦитата <текст>\nРекомендуемое действие: проверить форму.';

test('Word export is a ZIP with UTF-8 OOXML, citations and no Markdown markers', async () => {
  const blob = reportDocx(markdown);
  assert.equal(blob.type, DOCX_TYPE);
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const view = new DataView(bytes.buffer);
  const files = {};
  let pos = 0;
  while (view.getUint32(pos, true) === 0x04034b50) {
    const size = view.getUint32(pos + 18, true);
    const nameLength = view.getUint16(pos + 26, true);
    const extraLength = view.getUint16(pos + 28, true);
    const start = pos + 30 + nameLength + extraLength;
    const decoder = new TextDecoder();
    files[decoder.decode(bytes.slice(pos + 30, pos + 30 + nameLength))] = decoder.decode(bytes.slice(start, start + size));
    pos = start + size;
  }
  assert.equal(view.getUint32(pos, true), 0x02014b50);
  assert.ok(files['[Content_Types].xml']);
  assert.ok(files['_rels/.rels']);
  assert.match(files['word/document.xml'], /Банк России/);
  assert.match(files['word/document.xml'], /Пункт 4.2/);
  assert.match(files['word/document.xml'], /Цитата &lt;текст&gt;/);
  assert.match(files['word/document.xml'], /https:\/\/example.org\/\?x=1&amp;y=2/);
  assert.doesNotMatch(files['word/document.xml'], /\*\*Источник/);
});

test('printable PDF preview escapes untrusted HTML and retains empty report message', () => {
  const html = reportHtml('# Учебные данные\n<script>alert(1)</script>\nНет публикаций');
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /Нет публикаций/);
  assert.match(html, /size:A4/);
});

test('escaped report values stay readable without becoming HTML or headings', () => {
  const html = reportHtml('# Report\n- **Source:** <https://example.org/?x=1&y=2>\n- **Quote:** literal \\*\\*bold\\*\\* \\# &lt;script&gt; &amp; data\n> first \\| second');
  assert.match(html, /https:\/\/example.org\/\?x=1&amp;y=2/);
  assert.match(html, /literal \*\*bold\*\* # &lt;script&gt; &amp; data/);
  assert.match(html, /first \| second/);
  assert.doesNotMatch(html, /<script>|&amp;lt;script|\\\*/);
});
