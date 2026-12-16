// Builds the Optimax site into a static folder for GitHub Pages.
//   node build.js [--out <dir>] [--content <dir>] [--external-root <dir>]      SITE_URL selects the deployment root.
// The homepage and 404 page come from src/; the Docs and Help pages come from the
// Markdown under content/ (see content/CONTRACT.md), rendered by scripts/content.mjs.
// A few Docs pages are external doc sources, read from elsewhere in the repository
// (EXTERNAL_DOCS in scripts/content.mjs). A build of another content folder leaves them
// out unless --external-root names the folder that stands in for the repository root.
import { createHash } from 'node:crypto';
import { cp, lstat, mkdir, readdir, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { escapeHtml, loadContent, searchIndexScript } from './scripts/content.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = path.join(here, 'src');
const repoRoot = path.join(here, '..');
const defaultContent = path.join(here, 'content');
const DEFAULT_SITE_URL = 'https://alo-exp.github.io/optimax/';
const DESCRIPTION = 'Optimax is a cost-optimizing exokernel for Claude and Codex. It manages process, context and memory, brings Ultra-level planning and parallelization to Claude Code and Codex sessions without the Ultra cost, and leaves your Orchestrator model in charge.';
// Variable fonts (wght axis), latin subsets only. Hanken Grotesk sets all text and
// also ships its latin-ext file, for the Ā in Ālo Labs; Geist Mono sets code.
const FONTS = [
  ['hanken-grotesk', 'hanken-grotesk-latin-wght-normal.woff2'],
  ['hanken-grotesk', 'hanken-grotesk-latin-ext-wght-normal.woff2'],
  ['geist-mono', 'geist-mono-latin-wght-normal.woff2'],
];
const fontPackage = (name) => path.join(here, 'node_modules', '@fontsource-variable', name);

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

const hashed = (name, ext, content) => `assets/${name}.${createHash('sha256').update(content).digest('hex').slice(0, 10)}.${ext}`;

function render(template, values) {
  return template.replace(/\{\{(\w+)\}\}/g, (match, key) => {
    if (!(key in values)) throw new Error(`Unknown template value ${match}`);
    return values[key];
  });
}

// The section's page list for the sidebar: the landing page, then each group under its name.
function sidebar(section, page, base) {
  const item = (other) => `          <li><a href="${base}${other.url}"${other === page ? ' aria-current="page"' : ''}>${escapeHtml(other.landing ? `${section.label} home` : other.title)}</a></li>`;
  return section.groups.map((group, i) => {
    const id = `doc-group-${i}`;
    const heading = group.name ? `        <p class="doc-group" id="${id}">${escapeHtml(group.name)}</p>\n` : '';
    return `      <div class="doc-nav-group">\n${heading}        <ul${group.name ? ` aria-labelledby="${id}"` : ''}>\n${group.pages.map(item).join('\n')}\n        </ul>\n      </div>`;
  }).join('\n');
}

// The article of a landing page that has no index.md: every page of the section, by group.
function generatedLanding(section, base) {
  const others = section.groups.map((group) => ({ ...group, pages: group.pages.filter((page) => !page.landing) })).filter((group) => group.pages.length > 0);
  if (others.length === 0) return '<p>No pages have been published in this section yet.</p>';
  const card = (page) => `<li><a href="${base}${page.url}">${escapeHtml(page.title)}</a><p>${escapeHtml(page.summary)}</p></li>`;
  return `<div class="doc-index">${others.map((group) => `${group.name ? `<h2>${escapeHtml(group.name)}</h2>` : ''}<ul class="doc-cards">${group.pages.map(card).join('')}</ul>`).join('')}</div>`;
}

function docPage(template, section, page, { shared, base, root, sections, searchIndex }) {
  const other = sections.find((s) => s !== section);
  const at = section.pages.indexOf(page);
  const step = (target, rel, label) => (target ? `<a class="${rel}" href="${base}${target.url}" rel="${rel}"><span class="label">${label}</span><span class="t">${escapeHtml(target.landing ? `${section.label} home` : target.title)}</span></a>` : '');
  const steps = step(section.pages[at - 1], 'prev', 'Previous') + step(section.pages[at + 1], 'next', 'Next');
  const h2s = page.headings.filter((h) => h.depth === 2);
  const toc = h2s.length >= 2
    ? `  <nav class="doc-toc" aria-labelledby="doc-toc-title">\n    <p class="doc-toc-title" id="doc-toc-title">On this page</p>\n    <ul>\n${h2s.map((h) => `      <li><a href="#${escapeHtml(h.id)}">${escapeHtml(h.text)}</a></li>`).join('\n')}\n    </ul>\n  </nav>`
    : '';
  const crumb = page.landing
    ? `<span>${section.label}</span>`
    : `<a href="${base}${section.id}/">${section.label}</a>${page.group ? `<span aria-hidden="true">/</span><span>${escapeHtml(page.group)}</span>` : ''}`;
  return render(template, {
    ...shared,
    header: header(shared, { asset: base, home: base, brand: base, skip: '#content', current: section.id, landing: page.landing }),
    pageTitle: escapeHtml(page.title === section.label ? `Optimax ${section.label}` : `${page.title}: Optimax ${section.label}`),
    title: escapeHtml(page.title),
    summary: escapeHtml(page.summary),
    canonical: root + page.url,
    asset: base,
    searchIndex,
    sectionLabel: section.label,
    sectionHref: `${base}${section.id}/`,
    otherLabel: other.label,
    otherHref: `${base}${other.id}/`,
    sidebar: sidebar(section, page, base),
    crumb,
    article: page.generated ? generatedLanding(section, base) : page.html,
    pager: steps ? `    <nav class="doc-pager" aria-label="Previous and next pages">${steps}</nav>` : '',
    edit: page.edit ? `    <p class="doc-edit"><a href="${page.edit}" rel="noopener">Edit this page on GitHub</a></p>` : '',
    toc,
  });
}

let headerTemplate = '';
// The site header. On the homepage its links are in-page anchors; elsewhere they point back at the homepage.
function header(shared, { asset, home, brand, skip, current = '', landing = false }) {
  const mark = (id) => (current === id ? ` aria-current="${landing ? 'page' : 'true'}"` : '');
  return render(headerTemplate, { version: shared.version, asset, home, brand, skip, docsCurrent: mark('docs'), helpCurrent: mark('help') }).trimEnd();
}

const OWNER_FILE = '.optimax-site-output.txt';
const OWNER_TEXT = 'Optimax generated site output v1\n';

async function resolvedPath(target) {
  try { return await realpath(target); } catch (error) {
    if (error.code !== 'ENOENT') throw error;
    const parent = path.dirname(target);
    if (parent === target) throw error;
    return path.join(await resolvedPath(parent), path.basename(target));
  }
}

const contains = (parent, child) => {
  const rel = path.relative(parent, child);
  return rel === '' || (!rel.startsWith(`..${path.sep}`) && rel !== '..' && !path.isAbsolute(rel));
};

async function checkOutput(outDir, contentDir) {
  const target = await resolvedPath(path.resolve(outDir));
  const site = await realpath(here);
  const protectedDirs = await Promise.all([src, defaultContent, contentDir].map((dir) => resolvedPath(path.resolve(dir))));
  if (contains(target, site) || protectedDirs.some((dir) => contains(target, dir) || contains(dir, target))) {
    throw new Error('Unsafe output directory overlaps site sources or content');
  }
  let stat;
  try { stat = await lstat(outDir); } catch (error) { if (error.code !== 'ENOENT') throw error; return; }
  if (!stat.isDirectory()) throw new Error('Unsafe output directory is not a directory');
  const entries = await readdir(outDir);
  if (entries.length) {
    let owned = false;
    try {
      const marker = path.join(outDir, OWNER_FILE);
      owned = (await lstat(marker)).isFile() && await readFile(marker, 'utf8') === OWNER_TEXT;
    } catch (error) { if (error.code !== 'ENOENT') throw error; }
    if (!owned) throw new Error('Unsafe output directory is nonempty and not builder-owned');
  }
}

export async function build({ siteUrl = process.env.SITE_URL, outDir = path.join(here, 'dist'), contentDir = defaultContent,
  externalRoot = path.resolve(contentDir) === defaultContent ? repoRoot : null } = {}) {
  const { root, base } = normaliseSiteUrl(siteUrl);
  const { version } = JSON.parse(await readFile(path.join(repoRoot, '.claude-plugin', 'plugin.json'), 'utf8'));
  if (!/^\d+\.\d+\.\d+/.test(version ?? '')) throw new Error('plugin.json has no usable version');

  const read = (file) => readFile(path.join(src, file), 'utf8');
  const [css, js, docsJs, themeScript, indexTemplate, notFoundTemplate, docTemplate, headerPartial, footPartial] = await Promise.all(
    ['styles.css', 'app.js', 'docs.js', 'theme-init.js', 'index.html', '404.html', 'doc.html', 'partials/header.html', 'partials/foot.html'].map(read),
  );
  headerTemplate = headerPartial;
  // Content is read and checked before anything is written, so a broken page leaves no half-built site.
  const sections = await loadContent({ contentDir, base, externalRoot });
  const cssPath = hashed('site', 'css', css);
  const jsPath = hashed('site', 'js', js);
  const docsJsPath = hashed('docs', 'js', docsJs);
  const shared = { root, version, description: escapeHtml(DESCRIPTION), css: cssPath, js: jsPath, docsJs: docsJsPath, themeScript: themeScript.trim() };
  const foot = (asset) => render(footPartial, { version, asset }).trimEnd();

  const pages = [];
  const indexes = [];
  for (const section of sections) {
    const script = searchIndexScript(section);
    const searchIndex = hashed(`search-${section.id}`, 'js', script);
    indexes.push([searchIndex, script]);
    for (const page of section.pages) {
      pages.push([`${page.url}index.html`, docPage(docTemplate, section, page, { shared: { ...shared, foot: foot(base) }, base, root, sections, searchIndex })]);
    }
  }
  const urls = [root, ...pages.map(([file]) => root + file.replace(/index\.html$/, ''))];

  await checkOutput(outDir, contentDir);
  await rm(outDir, { recursive: true, force: true });
  await mkdir(path.join(outDir, 'assets', 'fonts'), { recursive: true });
  await Promise.all(pages.map(([file]) => mkdir(path.join(outDir, path.dirname(file)), { recursive: true })));
  await Promise.all([
    writeFile(path.join(outDir, OWNER_FILE), OWNER_TEXT),
    writeFile(path.join(outDir, cssPath), css),
    writeFile(path.join(outDir, jsPath), js),
    writeFile(path.join(outDir, docsJsPath), docsJs),
    ...indexes.map(([file, script]) => writeFile(path.join(outDir, file), script)),
    // index.html is only ever served at the root, so relative URLs work on any base.
    writeFile(path.join(outDir, 'index.html'), render(indexTemplate, { ...shared, asset: '', header: header(shared, { asset: '', home: '', brand: '#top', skip: '#top' }), foot: foot('') })),
    // 404.html is served at any depth, so it needs the base path spelled out. So do the Docs and Help pages.
    writeFile(path.join(outDir, '404.html'), render(notFoundTemplate, { ...shared, asset: base })),
    ...pages.map(([file, html]) => writeFile(path.join(outDir, file), html)),
    writeFile(path.join(outDir, 'robots.txt'), `User-agent: *\nAllow: /\n\nSitemap: ${root}sitemap.xml\n`),
    writeFile(path.join(outDir, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls.map((url) => `  <url><loc>${url}</loc></url>`).join('\n')}\n</urlset>\n`),
    cp(path.join(src, 'favicon.svg'), path.join(outDir, 'favicon.svg')),
    cp(path.join(src, 'og.png'), path.join(outDir, 'og.png')),
    // Both families are under the SIL Open Font License, which travels with the files.
    ...[...new Set(FONTS.map(([pkg]) => pkg))].map((pkg) => cp(path.join(fontPackage(pkg), 'LICENSE'), path.join(outDir, 'assets', 'fonts', `LICENSE-${pkg}.txt`))),
    ...FONTS.map(([pkg, file]) => cp(path.join(fontPackage(pkg), 'files', file), path.join(outDir, 'assets', 'fonts', file))),
  ]);
  return { outDir, root, base, version, pages: pages.length };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const option = (name) => { const at = process.argv.indexOf(name); return at > -1 && process.argv[at + 1] ? path.resolve(process.argv[at + 1]) : undefined; };
  try {
    const result = await build({ outDir: option('--out'), contentDir: option('--content'), externalRoot: option('--external-root') });
    console.log(`Built Optimax ${result.version} site for ${result.root} in ${path.relative(process.cwd(), result.outDir) || '.'} (${result.pages} Docs and Help pages)`);
  } catch (error) {
    console.error(`Build failed: ${error.message}`);
    process.exit(1);
  }
}
