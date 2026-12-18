/** Keep upstream/model content readable, but separate it from report markup. */
function normalize(value: string): string {
  let output = '';
  for (const character of value.replace(/\r\n?/g, '\n')) {
    const code = character.charCodeAt(0);
    if (code >= 32 || character === '\n' || character === '\t') output += character;
  }
  return output;
}

function escapeMarkdown(value: string): string {
  return value.replace(/[&<>]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[ch] ?? ch)
    .replace(/[\\`*_{}[\]()#+!|~-]/g, (ch) => '\\' + ch);
}

/** Metadata must never open a new line, heading, list, or link. */
export function reportInline(value: string): string {
  return escapeMarkdown(normalize(value).replace(/\s+/g, ' ').trim());
}

/** Preserve quoted content and line boundaries while preventing structural injection. */
export function reportQuote(value: string): string[] {
  return normalize(value).split('\n').map((line) => line ? '> ' + escapeMarkdown(line) : '>');
}

/** Only a printable HTTP(S) source URL is safe to turn into a Markdown link. */
export function reportSource(value: string): string | null {
  if (normalize(value) !== value || value !== value.trim() || /[\n\r<>]/.test(value)) return null;
  try {
    const url = new URL(value);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || !url.hostname) return null;
    return '<' + url.href + '>';
  } catch {
    return null;
  }
}
