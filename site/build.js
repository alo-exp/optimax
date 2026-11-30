// Builds the Optimax site into a static folder for GitHub Pages.
//   node build.js [--out <dir>]      SITE_URL selects the deployment root.
import { createHash } from 'node:crypto';
import { cp, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = path.join(here, 'src');
const DEFAULT_SITE_URL = 'https://alo-exp.github.io/optimax/';
const DESCRIPTION = 'Optimax is a thin exo-kernel for AI agent sessions on Claude Code and Codex. It manages process (model and effort routing), context and memory, and leaves your Orchestrator model in charge.';
const FONTS = [
  ['ibm-plex-sans-condensed', 'ibm-plex-sans-condensed-latin-600-normal.woff2'],
  ['ibm-plex-sans', 'ibm-plex-sans-latin-400-normal.woff2'],
  ['ibm-plex-sans', 'ibm-plex-sans-latin-ext-400-normal.woff2'],
  ['ibm-plex-sans', 'ibm-plex-sans-latin-600-normal.woff2'],
  ['ibm-plex-mono', 'ibm-plex-mono-latin-400-normal.woff2'],
  ['ibm-plex-mono', 'ibm-plex-mono-latin-500-normal.woff2'],
];

// Accepts the root with or without a trailing slash; returns it with one.
export function normaliseSiteUrl(value) {
  const input = (value ?? '').trim() || DEFAULT_SITE_URL;
  let url;
  try { url = new URL(input); } catch { throw new Error(`SITE_URL is not a URL: ${input}`); }
  if (url.protocol !== 'https:' || url.search || url.hash || url.username || url.password) {
    throw new Error(`SITE_URL must be an https origin and path with no query or fragment: ${input}`);
  }
  const base = url.pathname.endsWith('/') ? url.pathname : `${url.pathname}/`;
  return { root: url.origin + base, base };
}

const escapeHtml = (text) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const hashed = (name, ext, content) => `assets/${name}.${createHash('sha256').update(content).digest('hex').slice(0, 10)}.${ext}`;
const command = (text) => `<div class="cmd"><code>${escapeHtml(text)}</code><button type="button" data-copy="${escapeHtml(text)}">Copy</button></div>`;

function render(template, values) {
  return template
    .replace(/\{\{cmd:([^}]+)\}\}/g, (_, text) => command(text))
    .replace(/\{\{(\w+)\}\}/g, (match, key) => {
      if (!(key in values)) throw new Error(`Unknown template value ${match}`);
      return values[key];
    });
}

export async function build({ siteUrl = process.env.SITE_URL, outDir = path.join(here, 'dist') } = {}) {
  const { root, base } = normaliseSiteUrl(siteUrl);
  const { version } = JSON.parse(await readFile(path.join(here, '..', '.claude-plugin', 'plugin.json'), 'utf8'));
  if (!/^\d+\.\d+\.\d+/.test(version ?? '')) throw new Error('plugin.json has no usable version');

  const read = (file) => readFile(path.join(src, file), 'utf8');
  const [css, js, themeScript, indexTemplate, notFoundTemplate] = await Promise.all(
    ['styles.css', 'app.js', 'theme-init.js', 'index.html', '404.html'].map(read),
  );
  const cssPath = hashed('site', 'css', css);
  const jsPath = hashed('site', 'js', js);
  const shared = { root, version, description: escapeHtml(DESCRIPTION), css: cssPath, js: jsPath, themeScript: themeScript.trim() };

  await rm(outDir, { recursive: true, force: true });
  await mkdir(path.join(outDir, 'assets', 'fonts'), { recursive: true });
  await Promise.all([
    writeFile(path.join(outDir, cssPath), css),
    writeFile(path.join(outDir, jsPath), js),
    // index.html is only ever served at the root, so relative URLs work on any base.
    writeFile(path.join(outDir, 'index.html'), render(indexTemplate, { ...shared, asset: '' })),
    // 404.html is served at any depth, so it needs the base path spelled out.
    writeFile(path.join(outDir, '404.html'), render(notFoundTemplate, { ...shared, asset: base })),
    writeFile(path.join(outDir, 'robots.txt'), `User-agent: *\nAllow: /\n\nSitemap: ${root}sitemap.xml\n`),
    writeFile(path.join(outDir, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  <url><loc>${root}</loc></url>\n</urlset>\n`),
    cp(path.join(src, 'favicon.svg'), path.join(outDir, 'favicon.svg')),
    cp(path.join(src, 'og.png'), path.join(outDir, 'og.png')),
    cp(path.join(here, 'node_modules', '@fontsource', 'ibm-plex-sans', 'LICENSE'), path.join(outDir, 'assets', 'fonts', 'LICENSE.txt')),
    ...FONTS.map(([pkg, file]) => cp(path.join(here, 'node_modules', '@fontsource', pkg, 'files', file), path.join(outDir, 'assets', 'fonts', file))),
  ]);
  return { outDir, root, base, version };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const flag = process.argv.indexOf('--out');
  try {
    const result = await build({ outDir: flag > -1 ? path.resolve(process.argv[flag + 1]) : undefined });
    console.log(`Built Optimax ${result.version} site for ${result.root} in ${path.relative(process.cwd(), result.outDir) || '.'}`);
  } catch (error) {
    console.error(`Build failed: ${error.message}`);
    process.exit(1);
  }
}
