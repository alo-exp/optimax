import { execFile } from 'node:child_process';
import { mkdtemp, readdir, readFile } from 'node:fs/promises';
import { brotliDecompressSync } from 'node:zlib';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const run = promisify(execFile);
export const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const repoDir = path.resolve(siteDir, '..');

// Runs the real CLI, exactly as the Pages workflow does, into a throwaway directory.
// `content` swaps site/content for another folder of Markdown (the test fixtures). SITE_TEST_CONTENT
// does the same for every build that names none, to run the whole-site checks against the fixtures.
export async function buildCli(siteUrl, { content = process.env.SITE_TEST_CONTENT || undefined } = {}) {
  const outDir = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-'));
  const env = { ...process.env };
  delete env.SITE_URL;
  if (siteUrl !== undefined) env.SITE_URL = siteUrl;
  await run(process.execPath, ['build.js', '--out', outDir, ...(content ? ['--content', content] : [])], { cwd: siteDir, env });
  return outDir;
}

export const fixtureContent = (name) => path.join(siteDir, 'tests', 'fixtures', 'content', name);

// Docs and Help pages are generated from Markdown; everything else in dist is the hand-built site.
export const isContentPage = (file) => /^(docs|help)\/(.*\/)?index\.html$/.test(file);
export const isSearchIndex = (file) => /^assets\/search-(docs|help)\.[0-9a-f]{10}\.js$/.test(file);

// The address a built file is served at. 404.html is checked at a deep URL, where Pages may serve it.
export function servedAt(file, root) {
  if (file === '404.html') return `${root}no/such/deep/page`;
  if (file === 'index.html') return root;
  return root + file.replace(/index\.html$/, '');
}

export async function listFiles(dir, prefix = '') {
  const out = [];
  for (const entry of await readdir(path.join(dir, prefix), { withFileTypes: true })) {
    const rel = path.posix.join(prefix, entry.name);
    if (entry.isDirectory()) out.push(...(await listFiles(dir, rel)));
    else out.push(rel);
  }
  return out.sort();
}

export const read = (dir, file) => readFile(path.join(dir, file), 'utf8');

export function decodeEntities(text) {
  return text
    .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'").replace(/&amp;/g, '&');
}

// Visible text of an HTML document: tags dropped, entities decoded, whitespace collapsed.
export function textOf(html) {
  return decodeEntities(
    html.replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, ' ').replace(/<[^>]+>/g, ' '),
  ).replace(/\s+/g, ' ');
}

// Every tag with its attributes, e.g. { tag: 'a', attrs: { href: '#install' } }.
export function tags(html) {
  const out = [];
  for (const m of html.replace(/<!--[\s\S]*?-->/g, '').matchAll(/<([a-zA-Z][\w-]*)\b([^>]*)>/g)) {
    const attrs = {};
    for (const a of m[2].matchAll(/([:\w-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g)) {
      attrs[a[1].toLowerCase()] = decodeEntities(a[2] ?? a[3] ?? a[4] ?? '');
    }
    out.push({ tag: m[1].toLowerCase(), attrs });
  }
  return out;
}

export function meta(html, key) {
  const hit = tags(html).find((t) => t.tag === 'meta' && (t.attrs.property === key || t.attrs.name === key));
  return hit?.attrs.content;
}

export function canonical(html) {
  return tags(html).find((t) => t.tag === 'link' && t.attrs.rel === 'canonical')?.attrs.href;
}

// Visible text of every element carrying attr="value", e.g. elementsText(html, 'data-layer', 'agent-host').
export function elementsText(html, attr, value) {
  const out = [];
  const open = new RegExp(`<([a-zA-Z][\\w-]*)\\b[^>]*\\s${attr}="${value}"[^>]*>`, 'g');
  for (const m of html.matchAll(open)) {
    const walker = new RegExp(`<(/?)${m[1]}\\b[^>]*>`, 'g');
    walker.lastIndex = m.index + m[0].length;
    let depth = 1; let end = html.length;
    for (let t = walker.exec(html); t; t = walker.exec(html)) {
      depth += t[1] ? -1 : 1;
      if (depth === 0) { end = t.index; break; }
    }
    out.push(textOf(html.slice(m.index + m[0].length, end)).trim());
  }
  return out;
}

// Variation axes of a WOFF2 file, e.g. { MONO: [0, 1], wght: [300, 1000] }, read from its fvar table.
const WOFF2_TAGS = ['cmap', 'head', 'hhea', 'hmtx', 'maxp', 'name', 'OS/2', 'post', 'cvt ', 'fpgm', 'glyf', 'loca', 'prep', 'CFF ', 'VORG', 'EBDT', 'EBLC', 'gasp', 'hdmx', 'kern', 'LTSH', 'PCLT', 'VDMX', 'vhea', 'vmtx', 'BASE', 'GDEF', 'GPOS', 'GSUB', 'EBSC', 'JSTF', 'MATH', 'CBDT', 'CBLC', 'COLR', 'CPAL', 'SVG ', 'sbix', 'acnt', 'avar', 'bdat', 'bloc', 'bsln', 'cvar', 'fdsc', 'feat', 'fmtx', 'fvar', 'gvar', 'hsty', 'just', 'lcar', 'mort', 'morx', 'opbd', 'prop', 'trak', 'Zapf', 'Silf', 'Glat', 'Gloc', 'Feat', 'Sill'];
export async function fontAxes(file) {
  const bytes = await readFile(file);
  if (bytes.toString('latin1', 0, 4) !== 'wOF2') throw new Error(`${file} is not WOFF2`);
  const tableCount = bytes.readUInt16BE(12);
  const compressedLength = bytes.readUInt32BE(20);
  let at = 48;
  const base128 = () => {
    let value = 0;
    for (let i = 0; i < 5; i += 1) { const byte = bytes[at]; at += 1; value = (value * 128) + (byte & 127); if (!(byte & 128)) break; }
    return value;
  };
  const tables = [];
  for (let i = 0; i < tableCount; i += 1) {
    const flags = bytes[at]; at += 1;
    let tag = WOFF2_TAGS[flags & 63];
    if ((flags & 63) === 63) { tag = bytes.toString('latin1', at, at + 4); at += 4; }
    let length = base128();
    const version = flags >> 6;
    const transformed = tag === 'glyf' || tag === 'loca' ? version === 0 : version !== 0;
    if (transformed) length = base128();
    tables.push({ tag, length });
  }
  const data = brotliDecompressSync(bytes.subarray(at, at + compressedLength));
  let offset = 0;
  for (const table of tables) {
    if (table.tag === 'fvar') {
      const fvar = data.subarray(offset, offset + table.length);
      const first = fvar.readUInt16BE(4); const count = fvar.readUInt16BE(8); const size = fvar.readUInt16BE(10);
      const axes = {};
      for (let i = 0; i < count; i += 1) {
        const a = first + i * size;
        axes[fvar.toString('latin1', a, a + 4)] = [fvar.readInt32BE(a + 4) / 65536, fvar.readInt32BE(a + 12) / 65536];
      }
      return axes;
    }
    offset += table.length;
  }
  return {};
}
