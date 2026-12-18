// DOCX is an Open Packaging Conventions ZIP. Stored entries avoid extra dependencies.
const encoder = new TextEncoder();
const ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';
export const DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const escape = (s: string) => s.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]!));
function crc32(data: Uint8Array) {
  let crc = 0xffffffff;
  for (const byte of data) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}
function header(length: number, fields: [number, number, number][]) {
  const bytes = new Uint8Array(length);
  const view = new DataView(bytes.buffer);
  for (const [offset, width, value] of fields) {
    if (width === 2) view.setUint16(offset, value, true);
    else view.setUint32(offset, value, true);
  }
  return bytes;
}
function zip(files: Record<string, string>): Blob {
  const local: BlobPart[] = [], central: BlobPart[] = [];
  let offset = 0, directorySize = 0;
  for (const [path, content] of Object.entries(files)) {
    const name = encoder.encode(path), data = encoder.encode(content), crc = crc32(data);
    const l = header(30, [[0,4,0x04034b50],[4,2,20],[12,2,33],[14,4,crc],[18,4,data.length],[22,4,data.length],[26,2,name.length]]);
    const c = header(46, [[0,4,0x02014b50],[4,2,20],[6,2,20],[14,2,33],[16,4,crc],[20,4,data.length],[24,4,data.length],[28,2,name.length],[42,4,offset]]);
    local.push(l, name, data);
    central.push(c, name);
    offset += l.length + name.length + data.length;
    directorySize += c.length + name.length;
  }
  const count = Object.keys(files).length;
  const end = header(22, [[0,4,0x06054b50],[8,2,count],[10,2,count],[12,4,directorySize],[16,4,offset]]);
  return new Blob([...local, ...central, end], {type: DOCX_TYPE});
}
type Row = { kind: 'title'|'heading'|'subheading'|'bullet'|'text'; text: string };
// Decode only the markup used by our report writers, after classifying lines.
// Output is escaped again for HTML/XML, so decoded text cannot become markup.
function plainReportText(value: string): string {
  return value.replace(/(?<!\\)\*\*([^*]+)\*\*/g, '$1')
    .replace(/<(https?:\/\/[^<>\s]+)>/g, '$1')
    .replace(/\\([\\`*_{}\[\]()#+!|~-])|&(?:amp|lt|gt);/g, (match, escaped: string | undefined) =>
      escaped ?? ({'&amp;':'&','&lt;':'<','&gt;':'>'}[match] ?? match));
}
function rows(markdown: string): Row[] {
  return markdown.split(/\r?\n/).flatMap(line => {
    if (!line.trim() || line.trim() === '---') return [];
    const match = /^(#{1,3})\s+/.exec(line);
    const bullet = /^\s*-\s+/.exec(line);
    const kind: Row['kind'] = match ? (match[1].length === 1 ? 'title' : match[1].length === 2 ? 'heading' : 'subheading') : bullet ? 'bullet' : 'text';
    return [{kind, text: plainReportText(line.slice(match?.[0].length ?? bullet?.[0].length ?? 0).replace(/^>\s?/, ''))}];
  });
}
export function reportDocx(markdown: string): Blob {
  const paragraphs = rows(markdown).map(({kind,text}) => {
    const heading = kind === 'title' || kind === 'heading' || kind === 'subheading';
    const size = kind === 'title' ? 36 : kind === 'heading' ? 28 : kind === 'subheading' ? 24 : 22;
    return '<w:p><w:pPr>' + (heading ? '<w:keepNext/>' : '') + '<w:spacing w:before="'+(heading?240:0)+'" w:after="100" w:line="276" w:lineRule="auto"/>' +
      (kind === 'bullet' ? '<w:ind w:left="240"/>' : '') +
      '</w:pPr><w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>' +
      (heading ? '<w:b/><w:color w:val="332A64"/>' : '') + '<w:sz w:val="'+size+'"/><w:szCs w:val="'+size+'"/></w:rPr>' +
      '<w:t xml:space="preserve">'+escape((kind === 'bullet' ? '• ' : '')+text)+'</w:t></w:r></w:p>';
  }).join('');
  return zip({
    '[Content_Types].xml': '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    '_rels/.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
    'word/document.xml': '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="'+ns+'"><w:body>'+paragraphs+'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>',
  });
}
export function reportHtml(markdown: string): string {
  const tags = {title:'h1',heading:'h2',subheading:'h3',bullet:'p',text:'p'};
  const body = rows(markdown).map(({kind,text}) => {
    const tag = tags[kind];
    return '<'+tag+' class="'+kind+'">'+escape((kind==='bullet'?'• ':'')+text)+'</'+tag+'>';
  }).join('');
  return '<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Reg-Radar — сводка</title><style>@page{size:A4;margin:20mm}body{font:11pt Arial,sans-serif;color:#172033;line-height:1.45;overflow-wrap:anywhere}h1,h2,h3{color:#332a64;break-after:avoid}h1{font-size:20pt;border-bottom:2px solid #6554a6;padding-bottom:12px}h2{font-size:15pt}h3{font-size:12pt}p{margin:5px 0;orphans:3;widows:3}.bullet{padding-left:12px}</style></head><body>'+body+'</body></html>';
}
export function downloadDocx(markdown: string, filename: string) {
  const url = URL.createObjectURL(reportDocx(markdown));
  const a = document.createElement('a');
  a.href = url; a.download = filename + '.docx';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function printReport(markdown: string) {
  const frame = document.createElement('iframe');
  frame.style.cssText = 'position:fixed;width:1px;height:1px;opacity:0;pointer-events:none;border:0';
  frame.title = 'Сводка для печати';
  frame.onload = () => {
    const win = frame.contentWindow;
    if (!win) {frame.remove(); return;}
    win.addEventListener('afterprint', () => frame.remove(), {once:true});
    win.focus(); win.print();
  };
  frame.srcdoc = reportHtml(markdown);
  document.body.appendChild(frame);
}
