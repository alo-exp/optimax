// Docs and Help: Markdown under a content folder becomes pages, a sidebar and a search index.
// These tests build the fixtures in tests/fixtures/content, not the real site/content.
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { before, describe, test } from 'node:test';
import { promisify } from 'node:util';
import vm from 'node:vm';
import { buildCli, canonical, fixtureContent, isContentPage, listFiles, meta, read, servedAt, siteDir, tags, textOf } from './helpers.js';
import { loadContent } from '../scripts/content.mjs';

const TARGETS = [
  { name: 'project path', siteUrl: 'https://alo-exp.github.io/optimax', root: 'https://alo-exp.github.io/optimax/', base: '/optimax/' },
  { name: 'custom domain root', siteUrl: 'https://optimax.alolabs.dev/', root: 'https://optimax.alolabs.dev/', base: '/' },
];
const PAGES = {
  'docs/index.html': 'Fixture documentation',
  'docs/controller/index.html': 'The controller',
  'docs/research/routing-study/index.html': 'Routing study',
  'help/index.html': 'Help',
  'help/install/index.html': 'Install Optimax',
  'help/turn-on/index.html': 'Turn Optimax on',
  'help/troubleshooting/index.html': 'Troubleshooting',
};
const NETWORK = /https?:\/\/|fetch\(|XMLHttpRequest|sendBeacon|import\(/;
const hrefs = (html) => tags(html).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
const part = (html, re) => html.match(re)?.[0] ?? '';

test('local page with UTF-8 BOM retains its frontmatter title', async () => {
  const root = path.join(siteDir, 'test-results');
  await mkdir(root, { recursive: true });
  const contentDir = await mkdtemp(path.join(root, 'bom-'));
  try {
    await mkdir(path.join(contentDir, 'docs'));
    await writeFile(path.join(contentDir, 'docs', 'index.md'), '\uFEFF---\ntitle: BOM title\nsummary: A page\norder: 1\nkeywords: [one, two, three]\n---\nBody\n');
    const sections = await loadContent({ contentDir, base: '/' });
    assert.equal(sections.find((section) => section.id === 'docs').pages[0].title, 'BOM title');
  } finally {
    await rm(contentDir, { recursive: true, force: true });
  }
});

for (const target of TARGETS) {
  describe(`content build for ${target.name}`, () => {
    let dist; let files; const html = {};
    before(async () => {
      dist = await buildCli(target.siteUrl, { content: fixtureContent('valid') });
      files = await listFiles(dist);
      for (const file of files.filter((f) => f.endsWith('.html'))) html[file] = await read(dist, file);
    });

    test('renders every Markdown page at its URL, with the title as the only h1', () => {
      assert.deepEqual(files.filter(isContentPage).sort(), Object.keys(PAGES).sort());
      for (const [file, title] of Object.entries(PAGES)) {
        const h1 = [...html[file].matchAll(/<h1\b[^>]*>([\s\S]*?)<\/h1>/g)];
        assert.equal(h1.length, 1, `${file} h1 count`);
        assert.equal(textOf(h1[0][1]).trim(), title);
        assert.equal(canonical(html[file]), servedAt(file, target.root));
        const label = file.startsWith('docs/') ? 'Docs' : 'Help';
        assert.ok(html[file].includes(`<title>${title === label ? `Optimax ${label}` : `${title}: Optimax ${label}`}</title>`), `${file} title`);
        assert.ok(!files.some((f) => f.endsWith('.md') || f.endsWith('.json')), 'Markdown or JSON leaked into dist');
      }
      assert.equal(meta(html['docs/controller/index.html'], 'description'), 'How the controller moves a task class up and down the ladder.');
    });

    test('nested pages load the stylesheet, scripts and fonts from the base path', () => {
      for (const file of Object.keys(PAGES)) {
        const all = tags(html[file]);
        const sheet = all.find((t) => t.tag === 'link' && t.attrs.rel === 'stylesheet').attrs.href;
        assert.match(sheet, new RegExp(`^${target.base}assets/site\\.[0-9a-f]{10}\\.css$`));
        const scripts = all.filter((t) => t.tag === 'script' && t.attrs.src).map((t) => t.attrs.src);
        assert.ok(scripts.length >= 3, `${file} scripts: ${scripts}`);
        for (const src of scripts) {
          assert.ok(src.startsWith(`${target.base}assets/`), `${file} loads ${src}`);
          assert.ok(existsSync(path.join(dist, src.slice(target.base.length))), `${src} is missing`);
        }
        for (const t of all.filter((x) => x.tag === 'script' && x.attrs.src)) assert.ok('defer' in t.attrs, `${t.attrs.src} is not deferred`);
        assert.ok(all.some((t) => t.tag === 'link' && t.attrs.rel === 'icon' && t.attrs.href === `${target.base}favicon.svg`));
      }
    });

    test('relative .md links become page URLs, with their anchors', () => {
      const start = part(html['docs/index.html'], /<main\b[\s\S]*<\/main>/);
      for (const href of [`${target.base}docs/controller/`, `${target.base}docs/research/routing-study/#method`, `${target.base}help/install/#claude-code`]) {
        assert.ok(hrefs(start).includes(href), `docs landing lacks ${href}: ${hrefs(start)}`);
      }
      assert.ok(hrefs(html['docs/research/routing-study/index.html']).includes(`${target.base}docs/`), 'link to index.md should reach the section landing');
      assert.ok(hrefs(html['help/troubleshooting/index.html']).includes(`${target.base}docs/controller/#how-the-ladder-works`), 'cross-section link');
      assert.ok(hrefs(html['docs/controller/index.html']).includes('#example'), 'same-page anchor link');
      for (const file of Object.keys(PAGES)) assert.doesNotMatch(html[file], /href="(?!https:)[^"]*\.md[#"]/, `${file} still links to a .md file`);
    });

    test('external links pass through with rel="noopener"', () => {
      const links = tags(part(html['docs/controller/index.html'], /<main\b[\s\S]*<\/main>/)).filter((t) => t.tag === 'a' && /^https:/.test(t.attrs.href));
      assert.deepEqual(links.map((t) => t.attrs.href).slice(0, 2), ['https://example.org/paper', 'https://github.com/alo-exp/optimax/blob/main/skills/optimax/SKILL.md']);
      for (const link of links) assert.match(link.attrs.rel ?? '', /\bnoopener\b/, link.attrs.href);
    });

    test('raw HTML in Markdown is escaped, and code blocks are escaped', () => {
      const page = html['docs/controller/index.html'];
      assert.doesNotMatch(page, /<script>alert\(1\)/);
      assert.doesNotMatch(page, /<b>bold<\/b>/);
      assert.ok(page.includes('&lt;script&gt;alert(1)&lt;/script&gt;'), 'the script tag should be shown as text');
      assert.ok(page.includes('&lt;b&gt;bold&lt;/b&gt;'));
      assert.match(page, /<pre\b[^>]*><code[^>]*>&lt;div class=&quot;x&quot;&gt;SECRETCODETOKEN&lt;\/div&gt;\n?<\/code><\/pre>/);
    });

    test('headings get deterministic, unique ids and h2/h3 anchor links', () => {
      const page = html['docs/controller/index.html'];
      const headings = [...page.matchAll(/<h([23]) id="([^"]+)"/g)].map((m) => [Number(m[1]), m[2]]);
      assert.deepEqual(headings, [[2, 'how-the-ladder-works'], [3, 'example'], [2, 'scores--averages'], [3, 'example-1']]);
      for (const [, id] of headings) assert.ok(page.includes(`<a class="anchor" href="#${id}"`), `no anchor link for #${id}`);
      for (const file of Object.keys(PAGES)) {
        const ids = tags(html[file]).map((t) => t.attrs.id).filter(Boolean);
        assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), [], `duplicate id in ${file}`);
      }
    });

    test('tables sit in a horizontally scrollable, focusable container', () => {
      assert.match(html['docs/controller/index.html'], /<div class="table-scroll" tabindex="0" role="region" aria-label="[^"]+"><table>/);
    });

    test('the sidebar lists the section by group and order, and marks the current page', () => {
      const side = part(html['docs/controller/index.html'], /<nav id="doc-nav"[\s\S]*?<\/nav>/);
      assert.deepEqual(hrefs(side), [`${target.base}docs/`, `${target.base}docs/research/routing-study/`, `${target.base}docs/controller/`]);
      assert.deepEqual([...side.matchAll(/class="doc-group"[^>]*>([^<]+)</g)].map((m) => m[1]), ['Research', 'Architecture']);
      assert.deepEqual(tags(side).filter((t) => t.attrs['aria-current'] === 'page').map((t) => t.attrs.href), [`${target.base}docs/controller/`]);
      const help = part(html['help/turn-on/index.html'], /<nav id="doc-nav"[\s\S]*?<\/nav>/);
      assert.deepEqual(hrefs(help), ['', 'install/', 'turn-on/', 'troubleshooting/'].map((p) => `${target.base}help/${p}`));
      assert.deepEqual([...help.matchAll(/class="doc-group"[^>]*>([^<]+)</g)].map((m) => m[1]), ['Getting started', 'Fixing problems']);
    });

    test('pages carry previous and next links, an on-this-page list and an edit link', () => {
      const page = html['docs/controller/index.html'];
      const pager = part(page, /<nav class="doc-pager"[\s\S]*?<\/nav>/);
      assert.deepEqual(hrefs(pager), [`${target.base}docs/research/routing-study/`]);
      assert.match(textOf(pager), /Previous\s+Routing study/);
      const middle = part(html['help/turn-on/index.html'], /<nav class="doc-pager"[\s\S]*?<\/nav>/);
      assert.deepEqual(hrefs(middle), [`${target.base}help/install/`, `${target.base}help/troubleshooting/`]);
      const toc = part(page, /<nav class="doc-toc"[\s\S]*?<\/nav>/);
      assert.deepEqual(hrefs(toc), ['#how-the-ladder-works', '#scores--averages']);
      assert.ok(hrefs(page).includes('https://github.com/alo-exp/optimax/blob/main/site/content/docs/controller.md'), 'no edit link');
      assert.ok(hrefs(html['docs/research/routing-study/index.html']).includes('https://github.com/alo-exp/optimax/blob/main/site/content/docs/research/routing-study.md'));
    });

    test('a section without index.md gets a generated landing page that lists its pages', () => {
      const landing = part(html['help/index.html'], /<main\b[\s\S]*<\/main>/);
      assert.deepEqual(hrefs(part(landing, /<div class="doc-index"[\s\S]*<\/div>/)), ['install/', 'turn-on/', 'troubleshooting/'].map((p) => `${target.base}help/${p}`));
      for (const text of ['Getting started', 'Fixing problems', 'Add the plugin from the marketplace and turn it on.']) assert.ok(textOf(landing).includes(text), `landing lacks "${text}"`);
      assert.doesNotMatch(html['help/index.html'], /blob\/main\/site\/content\/help\/index\.md/, 'a generated page has no source to edit');
    });

    test('the sitemap lists every page', async () => {
      const sitemap = await read(dist, 'sitemap.xml');
      const locs = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
      assert.deepEqual(locs.sort(), [target.root, ...Object.keys(PAGES).map((file) => servedAt(file, target.root))].sort());
    });

    test('each section has one hashed search index with the documented fields and no way to the network', async () => {
      for (const section of ['docs', 'help']) {
        const found = files.filter((f) => new RegExp(`^assets/search-${section}\\.[0-9a-f]{10}\\.js$`).test(f));
        assert.equal(found.length, 1, `search index for ${section}: ${found}`);
        const source = await readFile(path.join(dist, found[0]), 'utf8');
        assert.ok(found[0].includes(createHash('sha256').update(source).digest('hex').slice(0, 10)), 'name does not match content');
        assert.doesNotMatch(source, NETWORK, `${found[0]} can reach the network`);
        const sandbox = { window: {} };
        vm.runInNewContext(source, sandbox);
        const index = JSON.parse(JSON.stringify(sandbox.window.OPTIMAX_SEARCH_INDEX)); // out of the vm realm
        assert.equal(index.section, section);
        const expected = Object.keys(PAGES).filter((f) => f.startsWith(`${section}/`)).map((f) => f.slice(section.length + 1).replace(/index\.html$/, ''));
        assert.deepEqual(index.pages.map((p) => p.url).sort(), expected.sort());
        for (const page of index.pages) {
          for (const key of ['url', 'title', 'summary', 'group', 'body']) assert.equal(typeof page[key], 'string', `${page.url} ${key}`);
          assert.ok(Array.isArray(page.keywords) && Array.isArray(page.headings));
          assert.ok(page.body.length <= 1500, `${page.url} body is ${page.body.length} characters`);
        }
        // Every page of the section, and only those, loads this index.
        for (const file of Object.keys(PAGES)) {
          assert.equal(html[file].includes(`<script src="${target.base}${found[0]}" defer>`), file.startsWith(`${section}/`), `${file} and ${found[0]}`);
        }
      }
      const sandbox = { window: {} };
      vm.runInNewContext(await read(dist, files.find((f) => /search-docs/.test(f))), sandbox);
      const controller = JSON.parse(JSON.stringify(sandbox.window.OPTIMAX_SEARCH_INDEX.pages.find((p) => p.url === 'controller/')));
      assert.equal(controller.title, 'The controller');
      assert.equal(controller.group, 'Architecture');
      assert.deepEqual(controller.keywords, ['controller', 'ladder', 'escalation', 'rungs']);
      assert.deepEqual(controller.headings, [['How the ladder works', 'how-the-ladder-works'], ['Example', 'example'], ['Scores & averages', 'scores--averages'], ['Example', 'example-1']]);
      assert.match(controller.body, /The controller reads five scores/);
      assert.match(controller.body, /fetch\(url\) and https:\/\/example\.org\/plain/, 'prose survives the escaping unchanged');
      assert.doesNotMatch(controller.body, /SECRETCODETOKEN/, 'code blocks are left out of the index');
    });

    test('the page script is hashed, self-contained and cannot reach the network', async () => {
      const found = files.filter((f) => /^assets\/docs\.[0-9a-f]{10}\.js$/.test(f));
      assert.equal(found.length, 1);
      assert.doesNotMatch(await read(dist, found[0]), NETWORK);
      assert.doesNotMatch(await read(dist, found[0]), /innerHTML|insertAdjacentHTML|document\.write/, 'results must be built as DOM nodes');
    });
  });
}

describe('content that breaks the contract fails the build', () => {
  const run = promisify(execFile);
  const attempt = (name) => run(process.execPath, ['build.js', '--out', path.join(siteDir, 'test-results', `rejected-${name}`), '--content', fixtureContent(name)], { cwd: siteDir, env: { ...process.env, SITE_URL: 'https://optimax.alolabs.dev/' } });
  const fails = async (name, patterns) => {
    await rm(path.join(siteDir, 'test-results', `rejected-${name}`), { recursive: true, force: true });
    await assert.rejects(attempt(name), (error) => {
      assert.equal(error.code, 1);
      for (const pattern of patterns) assert.match(error.stderr, pattern);
      return true;
    });
    assert.ok(!existsSync(path.join(siteDir, 'test-results', `rejected-${name}`, 'index.html')), 'wrote output for rejected content');
  };

  test('a link to a page that does not exist', () => fails('broken-link', [/docs\/a\.md/, /missing\.md/, /no such page/i]));
  test('a link to a heading that does not exist', () => fails('broken-anchor', [/docs\/a\.md/, /b\.md#nope/, /no heading/i]));
  test('missing and mistyped frontmatter, all reported at once', () => fails('bad-frontmatter', [/help\/a\.md/, /summary/, /order.*integer/i, /keywords.*3/]));
});
