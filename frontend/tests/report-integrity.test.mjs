import test from 'node:test';
import assert from 'node:assert/strict';
import { reportInline, reportSource } from '../src/utils/reportIntegrity.ts';

test('report isolates untrusted headings, markup and links', () => {
  assert.equal(reportInline('abc\n# <img>'), 'abc \\# &lt;img&gt;');
  assert.equal(reportSource('javascript:alert(1)'), null);
  assert.equal(reportSource('https://example.org/'), '<https://example.org/>');
});
