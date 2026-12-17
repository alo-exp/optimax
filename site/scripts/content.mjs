// Docs and Help content: reads the Markdown under a content folder, checks it against
// site/content/CONTRACT.md and renders each page's article, headings and search record.
// build.js wraps the result in the page layout. Build time only; nothing here ships.
import { existsSync, readFileSync } from 'node:fs';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { Marked } from 'marked';
import { parse as parseYaml } from 'yaml';

export const SECTIONS = [
  { id: 'docs', label: 'Docs', summary: 'How Optimax is built and why: architecture, research and reference for contributors and technical readers.' },
  { id: 'help', label: 'Help', summary: 'How to install Optimax, use it day to day and fix what goes wrong.' },
];
const REPO_BLOB = 'https://github.com/alo-exp/optimax/blob/main/';
const EDIT_ROOT = `${REPO_BLOB}site/content/`;
// External doc sources: Markdown that lives elsewhere in the repository and is read where it is
// at build time, so a revision is published by the next deployment. Nothing is copied into
// site/content. These files carry no frontmatter and are not written to the content contract, so
// everything the page needs is set here. `file` is relative to the repository root; `slug` is the
// page's place in its section, and the name other pages link to it by (`<slug>.md`).
const PLAN_NOTICE = 'Plan for the next version (0.8 to 1.0). Not yet shipped; details may change.';
export const EXTERNAL_DOCS = [
  {
    file: 'docs/next/product-vision.md', section: 'docs', slug: 'vision', title: 'Product vision', group: 'Plans', order: 50,
    summary: 'The product vision for the next version (0.8 to 1.0): a plan for a minimal kernel for process, context and memory, with learned routing that cannot be skipped quietly, not a description of shipped behaviour.',
    keywords: ['vision', 'roadmap', 'plan', 'next version', 'enforcement', 'routing', 'plan card', 'kernel', 'principles', 'decisions'],
    notice: PLAN_NOTICE,
  },
  {
    file: 'docs/next/architecture-and-design.md', section: 'docs', slug: 'architecture-and-design', title: 'Architecture and design (next version)', group: 'Plans', order: 51,
    summary: 'The architecture and design for the next version (0.8 to 1.0): a plan for the components, data model, host integration and decisions behind it, not a description of shipped behaviour.',
    keywords: ['architecture', 'design', 'decisions', 'plan', 'next version', 'enforcement', 'routing', 'plan card', 'kernel', 'ledger', 'hooks', 'data model'],
    notice: PLAN_NOTICE,
  },
];
const BODY_LIMIT = 1500;
// Ids the page layout already uses. A heading that would repeat one gets a numbered id instead.
const LAYOUT_IDS = ['content', 'site-nav', 'theme-toggle', 'menu-toggle', 'doc-side', 'doc-nav', 'doc-menu-toggle', 'doc-toc-title',
  'doc-search', 'doc-search-input', 'doc-search-panel', 'doc-search-list', 'doc-search-status'];

export const escapeHtml = (text) => String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const escapeAttr = (text) => escapeHtml(text).replace(/\n/g, '&#10;');

// Lowercase, drop punctuation, replace each space with a hyphen, and suffix
// collisions with the first available number. Site layout ids are reserved;
// the empty reserved list is used separately for GitHub repository links.
function slugger(reserved = LAYOUT_IDS) {
  const seen = new Map(reserved.map((id) => [id, 0]));
  return (text) => {
    const slug = text.trim().toLowerCase().replace(/[^\p{L}\p{N}\p{M}\s_-]/gu, '').replace(/\s/g, '-') || 'section';
    let id = slug;
    while (seen.has(id) || (reserved === LAYOUT_IDS && /^doc-group-\d+$/.test(id))) {
      seen.set(slug, (seen.get(slug) ?? 0) + 1);
      id = `${slug}-${seen.get(slug)}`;
    }
    seen.set(id, 0);
    return id;
  };
}

// Visible text of inline tokens, with nothing escaped.
function plain(tokens = []) {
  return tokens.map((token) => {
    if (token.type === 'br') return ' ';
    if (token.tokens) return plain(token.tokens);
    return token.text ?? '';
  }).join('');
}

// Prose for the search index: paragraphs, lists, quotes and table cells. Code blocks and headings are left out.
function prose(tokens = []) {
  const out = [];
  for (const token of tokens) {
    if (token.type === 'code' || token.type === 'heading' || token.type === 'space' || token.type === 'hr') continue;
    if (token.type === 'table') {
      for (const row of [token.header, ...token.rows]) out.push(row.map((cell) => plain(cell.tokens)).join(' '));
    } else if (token.type === 'list') {
      for (const item of token.items) out.push(prose(item.tokens));
    } else if (token.type === 'blockquote') {
      out.push(prose(token.tokens));
    } else if (token.type === 'paragraph' || token.type === 'text') {
      out.push(plain(token.tokens ?? [token]));
    } else {
      out.push(token.text ?? '');
    }
  }
  return out.join(' ').replace(/\s+/g, ' ').trim();
}
function clip(text, limit) {
  if (text.length <= limit) return text;
  const cut = text.slice(0, limit + 1);
  return cut.slice(0, Math.max(cut.lastIndexOf(' '), limit - 40)).trim();
}

function frontmatter(source, file, errors) {
  source = source.replace(/^\uFEFF/, '');
  const match = source.match(/^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/);
  if (!match) { errors.push(`${file}: no frontmatter. The page must start with a "---" block (see site/content/CONTRACT.md)`); return null; }
  let data;
  try { data = parseYaml(match[1]); } catch (error) { errors.push(`${file}: frontmatter is not valid YAML: ${error.message.split('\n')[0]}`); return null; }
  if (data === null || typeof data !== 'object' || Array.isArray(data)) { errors.push(`${file}: frontmatter must be a list of "key: value" lines`); return null; }
  const before = errors.length;
  const show = (value) => JSON.stringify(value);
  for (const key of ['title', 'summary']) {
    if (!(key in data)) errors.push(`${file}: frontmatter is missing "${key}"`);
    else if (typeof data[key] !== 'string' || !data[key].trim()) errors.push(`${file}: frontmatter "${key}" must be text, got ${show(data[key])}`);
  }
  if (!('order' in data)) errors.push(`${file}: frontmatter is missing "order"`);
  else if (!Number.isInteger(data.order)) errors.push(`${file}: frontmatter "order" must be an integer, got ${show(data.order)}`);
  if (!('keywords' in data)) errors.push(`${file}: frontmatter is missing "keywords"`);
  else if (!Array.isArray(data.keywords) || data.keywords.some((k) => (typeof k !== 'string' && typeof k !== 'number') || !String(k).trim())) {
    errors.push(`${file}: frontmatter "keywords" must be a list of search terms, got ${show(data.keywords)}`);
  } else if (data.keywords.length < 3 || data.keywords.length > 12) {
    errors.push(`${file}: frontmatter "keywords" must list 3 to 12 search terms, got ${data.keywords.length}`);
  }
  if ('group' in data && (typeof data.group !== 'string' || !data.group.trim())) errors.push(`${file}: frontmatter "group" must be text, got ${show(data.group)}`);
  if (errors.length > before) return null;
  return {
    meta: { title: data.title.trim(), summary: data.summary.trim(), order: data.order, keywords: data.keywords.map((k) => String(k).trim()), group: (data.group ?? '').trim() },
    body: source.slice(match[0].length),
  };
}

async function markdownFiles(dir, prefix = '') {
  const out = [];
  const entries = await readdir(path.join(dir, prefix), { withFileTypes: true }).catch(() => []);
  for (const entry of entries.sort((a, b) => (a.name < b.name ? -1 : 1))) {
    const rel = path.posix.join(prefix, entry.name);
    if (entry.isDirectory()) out.push(...(await markdownFiles(dir, rel)));
    else if (entry.name.endsWith('.md')) out.push(rel);
  }
  return out;
}

// Sidebar order: the landing page, then pages without a group, then each group by its first page.
function arrange(pages) {
  const byOrder = (a, b) => (a.order - b.order) || (a.title < b.title ? -1 : 1);
  const landing = pages.filter((page) => page.landing);
  const rest = pages.filter((page) => !page.landing).sort(byOrder);
  const groups = [{ name: '', pages: [...landing, ...rest.filter((page) => !page.group)] }];
  for (const page of rest.filter((p) => p.group)) {
    let group = groups.find((g) => g.name === page.group);
    if (!group) groups.push(group = { name: page.group, pages: [] });
    group.pages.push(page);
  }
  return groups.filter((group) => group.pages.length > 0);
}

// Reads and renders every page. `base` is the deployment path ("/" or "/optimax/"): links between
// pages are written from it, so they work at any depth. Throws one error that lists every problem.
// `externalRoot` is the repository root the external doc sources are read from; without it none are published.
export async function loadContent({ contentDir, base, externalRoot = null, external = EXTERNAL_DOCS }) {
  const errors = [];
  const pages = [];
  const rejected = new Set(); // files that exist but failed their own checks: links to them are not reported again
  for (const section of SECTIONS) {
    for (const rel of await markdownFiles(path.join(contentDir, section.id))) {
      const source = `${section.id}/${rel}`;
      rejected.add(source);
      const slug = rel.replace(/\.md$/, '');
      if (!slug.split('/').every((part) => /^[a-z0-9]+(-[a-z0-9]+)*$/.test(part))) {
        errors.push(`${source}: file and folder names must be lowercase kebab-case`);
        continue;
      }
      const parsed = frontmatter(await readFile(path.join(contentDir, section.id, rel), 'utf8'), source, errors);
      if (!parsed) continue;
      rejected.delete(source);
      const dir = slug === 'index' ? '' : slug.replace(/(^|\/)index$/, '');
      pages.push({ section, source, url: `${section.id}/${dir ? `${dir}/` : ''}`, landing: dir === '', edit: EDIT_ROOT + source, ...parsed.meta, markdown: parsed.body });
    }
  }
  for (const doc of externalRoot ? external : []) {
    const section = SECTIONS.find((s) => s.id === doc.section);
    let text;
    try { text = await readFile(path.join(externalRoot, doc.file), 'utf8'); } catch {
      errors.push(`${doc.file}: external doc source is missing (it is listed in EXTERNAL_DOCS in site/scripts/content.mjs)`);
      continue;
    }
    // A frontmatter block, should one be added later, is not part of the page.
    const markdown = text.replace(/^\uFEFF/, '').replace(/^---\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, '');
    pages.push({ section, source: doc.file, alias: `${doc.section}/${doc.slug}.md`, external: true, url: `${doc.section}/${doc.slug}/`, landing: false, edit: REPO_BLOB + doc.file,
      title: doc.title, summary: doc.summary, order: doc.order, keywords: doc.keywords, group: doc.group ?? '', notice: doc.notice ?? '', markdown });
  }
  for (const page of pages) {
    const twin = pages.find((other) => other !== page && other.url === page.url);
    if (twin && twin.source > page.source) errors.push(`${page.source} and ${twin.source} would both be published at /${page.url}`);
  }

  // First pass: tokens, heading ids and the search text, so links can be checked against every page.
  const marked = new Marked({ gfm: true });
  let current = null;
  for (const page of pages) {
    page.tokens = marked.lexer(page.markdown);
    if (page.external) {
      // The mapping's title is the page's h1, so the document's own first h1 is dropped. A later h1 becomes a section.
      const first = page.tokens.find((token) => token.type !== 'space');
      if (first?.type === 'heading' && first.depth === 1) page.tokens.splice(page.tokens.indexOf(first), 1);
      marked.walkTokens(page.tokens, (token) => { if (token.type === 'heading' && token.depth === 1) token.depth = 2; });
    }
    page.headings = [];
    const slug = slugger();
    marked.walkTokens(page.tokens, (token) => {
      if (token.type === 'heading') {
        const text = plain(token.tokens).trim();
        if (token.depth === 1) errors.push(`${page.source}: "# ${text}" is an h1. The title is the page's h1; start sections at "##"`);
        token.id = slug(text);
        page.headings.push({ depth: token.depth, text, id: token.id });
      } else if (token.type === 'image' && !page.external) {
        errors.push(`${page.source}: image "${token.href}" is not allowed; no images are published yet`);
      }
    });
    page.body = clip(prose(page.tokens), BODY_LIMIT);
  }
  // Content pages by their path under the content folder. An external page is found there by its alias
  // (docs/<slug>.md), so a content page links to it as to any other page; a real file of that name wins
  // the lookup and the clash is reported above, because both would be published at one URL.
  const bySource = new Map(pages.filter((page) => page.external).map((page) => [page.alias, page]));
  for (const page of pages.filter((p) => !p.external)) bySource.set(page.source, page);
  const byRepoFile = new Map(pages.filter((page) => page.external).map((page) => [page.source, page]));
  const onSite = (page, found, href, anchor) => {
    if (anchor !== undefined && !found.headings.some((h) => h.id === decodeURIComponent(anchor))) {
      errors.push(`${page.source}: link "${href}": ${found.source} has no heading with the id "${decodeURIComponent(anchor)}"`);
    }
    return { href: `${base}${found.url}${anchor ? `#${anchor}` : ''}` };
  };
  // A relative link in an external page is relative to its place in the repository: to another
  // external page it becomes that page's URL, to any other file the file's address on GitHub.
  function resolveInRepo(page, href) {
    const [file, anchor] = href.split('#');
    const target = decodeURI(file);
    const wanted = path.posix.normalize(target.startsWith('/') ? target.slice(1) : path.posix.join(path.posix.dirname(page.source), target));
    if (wanted === '..' || wanted.startsWith('../')) {
      errors.push(`${page.source}: link "${href}" points outside the repository`);
      return { href: '#' };
    }
    const found = byRepoFile.get(wanted);
    if (found) return onSite(page, found, href, anchor);
    const filename = path.join(externalRoot, wanted);
    if (!existsSync(filename)) {
      errors.push(`${page.source}: link "${href}" points at no such file (${wanted} does not exist in the repository)`);
      return { href: '#' };
    }
    if (anchor && /\.md$/i.test(wanted)) {
      const id = decodeURIComponent(anchor);
      const slug = slugger([]); // GitHub does not reserve the site's layout ids.
      const headings = new Set();
      marked.walkTokens(marked.lexer(readFileSync(filename, 'utf8')), (token) => {
        if (token.type === 'heading') headings.add(slug(plain(token.tokens)));
      });
      if (!headings.has(id)) errors.push(`${page.source}: link "${href}": ${wanted} has no heading with the id "${id}"`);
    }
    return { href: `${REPO_BLOB}${encodeURI(wanted)}${anchor ? `#${anchor}` : ''}`, external: true };
  }

  function resolve(href) {
    const page = current;
    if (href.startsWith('#')) {
      const id = decodeURIComponent(href.slice(1));
      if (!page.headings.some((h) => h.id === id)) errors.push(`${page.source}: link "${href}": this page has no heading with the id "${id}"`);
      return { href };
    }
    if (/^https:\/\//i.test(href)) return { href, external: true };
    if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith('//')) {
      errors.push(`${page.source}: link "${href}" must be an https:// URL or a relative path to ${page.external ? 'a file in the repository' : 'a .md page'}`);
      return { href: '#' };
    }
    if (page.external) return resolveInRepo(page, href);
    const [file, anchor] = href.split('#');
    const wanted = path.posix.normalize(path.posix.join(path.posix.dirname(page.source), decodeURI(file)));
    const found = file.endsWith('.md') ? bySource.get(wanted) : null;
    if (!found) {
      if (!rejected.has(wanted)) errors.push(file.endsWith('.md')
        ? `${page.source}: link "${href}" points at no such page (${wanted} does not exist under the content folder)`
        : `${page.source}: link "${href}" must be an https:// URL or a relative path to a .md page`);
      return { href: '#' };
    }
    return onSite(page, found, href, anchor);
  }

  marked.use({
    renderer: {
      // Raw HTML is shown as text, never passed through.
      html({ text, block }) { return block ? `<p>${escapeHtml(text.trim())}</p>\n` : escapeHtml(text); },
      heading({ tokens, depth, id }) {
        const inner = this.parser.parseInline(tokens);
        const anchor = depth === 2 || depth === 3 ? `<a class="anchor" href="#${escapeHtml(id)}" aria-label="Link to this section">#</a>` : '';
        return `<h${depth} id="${escapeHtml(id)}">${inner}${anchor}</h${depth}>\n`;
      },
      link({ href, title, tokens }) {
        const target = resolve(href);
        const attrs = `href="${escapeHtml(target.href)}"${title ? ` title="${escapeHtml(title)}"` : ''}${target.external ? ' rel="noopener"' : ''}`;
        return `<a ${attrs}>${this.parser.parseInline(tokens)}</a>`;
      },
      // No image is published. In an external page the alternative text links to the file on GitHub.
      image({ href, text }) {
        if (!current.external) return escapeHtml(text);
        const target = resolve(href);
        return `<a href="${escapeHtml(target.href)}"${target.external ? ' rel="noopener"' : ''}>${escapeHtml(text || href)}</a>`;
      },
      // Text between raw tags (for example inside a quoted <script>) reaches the renderer marked as
      // already escaped. It is not: escape it here, keeping any character reference the author wrote.
      text(token) {
        if (!token.escaped || token.tokens) return false;
        return token.text.replace(/&(?!(#\d{1,7}|#[Xx][a-fA-F0-9]{1,6}|\w+);)/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      },
      code({ text, lang }) {
        const name = (lang ?? '').trim().split(/\s+/)[0].replace(/[^\w+#.-]/g, '');
        // The house file bar: the language on the left, the copy button on the right.
        return `<div class="codeblock"><div class="file"><span>${name || 'text'}</span><button class="copy" type="button" data-copy="${escapeAttr(text)}">Copy</button></div>`
          + `<pre tabindex="0"><code${name ? ` class="language-${name}"` : ''}>${escapeHtml(text)}\n</code></pre></div>\n`;
      },
      table({ header, rows }) {
        const cell = (tag, item) => `<${tag}${item.align ? ` class="a-${item.align}"` : ''}>${this.parser.parseInline(item.tokens)}</${tag}>`;
        const label = `Table: ${header.map((item) => plain(item.tokens).trim()).filter(Boolean).join(', ')}`;
        return `<div class="table-scroll" tabindex="0" role="region" aria-label="${escapeHtml(label)}"><table><thead><tr>${header.map((item) => cell('th', item)).join('')}</tr></thead>`
          + `<tbody>${rows.map((row) => `<tr>${row.map((item) => cell('td', item)).join('')}</tr>`).join('')}</tbody></table></div>\n`;
      },
    },
  });
  for (const page of pages) {
    current = page;
    page.html = marked.parser(page.tokens);
    // The house status note: what kind of page this is, and where its source lives.
    if (page.notice) {
      page.html = `<div class="doc-status" role="note"><span class="tag">Plan</span><p>${escapeHtml(page.notice)} <a href="${escapeHtml(page.edit)}" rel="noopener">View the source on GitHub</a></p></div>\n${page.html}`;
    }
  }
  if (errors.length > 0) {
    throw new Error(`${errors.length} content ${errors.length === 1 ? 'problem' : 'problems'}:\n${errors.map((line) => `  - ${line}`).join('\n')}`);
  }

  return SECTIONS.map((section) => {
    const own = pages.filter((page) => page.section === section);
    // A section without index.md still gets a landing page: a generated list of its pages.
    if (!own.some((page) => page.landing)) {
      own.push({ section, source: null, url: `${section.id}/`, landing: true, generated: true, edit: null, title: section.label, summary: section.summary,
        order: 0, keywords: [section.label.toLowerCase(), 'contents', 'overview'], group: '', headings: [], body: '', html: '' });
    }
    const groups = arrange(own);
    return { ...section, groups, pages: groups.flatMap((group) => group.pages) };
  });
}

// The search index of one section, as a script that sets a global. Parentheses and "://" are
// written as escapes: the text is unchanged once parsed, and the file holds nothing that reads as a call or a URL.
export function searchIndexScript(section) {
  const index = {
    section: section.id,
    pages: section.pages.map((page) => ({
      url: page.url.slice(section.id.length + 1),
      title: page.title,
      summary: page.summary,
      group: page.group,
      keywords: page.keywords,
      headings: page.headings.filter((h) => h.depth === 2 || h.depth === 3).map((h) => [h.text, h.id]),
      body: page.body,
    })),
  };
  const json = JSON.stringify(index)
    .replace(/</g, '\\u003c').replace(/\(/g, '\\u0028').replace(/:\/\//g, ':\\u002f\\u002f')
    .replace(/XMLHttpRequest/g, 'XMLHttp\\u0052equest').replace(/sendBeacon/g, 'send\\u0042eacon')
    .replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029');
  return `window.OPTIMAX_SEARCH_INDEX=${json};\n`;
}
