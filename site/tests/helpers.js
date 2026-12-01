import { execFile } from 'node:child_process';
import { mkdtemp, readdir, readFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const run = promisify(execFile);
export const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const repoDir = path.resolve(siteDir, '..');

// Runs the real CLI, exactly as the Pages workflow does, into a throwaway directory.
export async function buildCli(siteUrl) {
  const outDir = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-'));
  const env = { ...process.env };
  delete env.SITE_URL;
  if (siteUrl !== undefined) env.SITE_URL = siteUrl;
  await run(process.execPath, ['build.js', '--out', outDir], { cwd: siteDir, env });
  return outDir;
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
