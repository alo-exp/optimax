// External doc sources: the two plan documents under docs/next/ are read at build time and
// published under Docs. The rendering checks run on tests/fixtures/external, so they do not
// depend on the wording of the real documents; a last group checks the real build.
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import { cp, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { before, describe, test } from 'node:test';
import { promisify } from 'node:util';
import { elementsText, fixtureContent, listFiles, read, repoDir, siteDir, tags, textOf } from './helpers.js';

const run = promisify(execFile);
const fixture = (name) => path.join(siteDir, 'tests', 'fixtures', 'external', name);
const BLOB = 'https://github.com/alo-exp/optimax/blob/main/';
const NOTICE = 'Plan for the next version (0.8 to 1.0). Not yet shipped; details may change.';
const PAGES = [
  { url: 'docs/vision/', title: 'Product vision', source: 'docs/next/product-vision.md' },
  { url: 'docs/architecture-and-design/', title: 'Architecture and design (next version)', source: 'docs/next/architecture-and-design.md' },
];

async function buildWith(siteUrl, args = []) {
  const outDir = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-ext-'));
  const env = { ...process.env, SITE_URL: siteUrl };
  await run(process.execPath, ['build.js', '--out', outDir, ...args], { cwd: siteDir, env });
  return outDir;
}
const hrefs = (html) => tags(html).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
const headings = (html, depth) => [...html.matchAll(new RegExp(`<h${depth}\\b([^>]*)>([\\s\\S]*?)</h${depth}>`, 'g'))]
  .map((m) => ({ id: m[1].match(/id="([^"]*)"/)?.[1], text: textOf(m[2].replace(/<a class="anchor"[\s\S]*?<\/a>/, '')).trim() }));
async function searchIndex(dist, section) {
  const file = (await listFiles(dist)).find((f) => new RegExp(`^assets/search-${section}\\.[0-9a-f]{10}\\.js$`).test(f));
  const script = await read(dist, file);
  return JSON.parse(script.slice(script.indexOf('=') + 1).trim().replace(/;$/, ''));
}

for (const target of [
  { name: 'custom domain root', siteUrl: 'https://optimax.alolabs.dev/', base: '/' },
  { name: 'project path', siteUrl: 'https://alo-exp.github.io/optimax', base: '/optimax/' },
]) {
  describe(`external doc sources, fixture build for ${target.name}`, () => {
    let dist; let vision; let design; let roadmap;
    before(async () => {
      dist = await buildWith(target.siteUrl, ['--content', fixture('content'), '--external-root', fixture('repo')]);
      vision = await read(dist, 'docs/vision/index.html');
      design = await read(dist, 'docs/architecture-and-design/index.html');
      roadmap = await read(dist, 'docs/roadmap/index.html');
    });

    test('each source becomes a Docs page titled from the mapping, with the source h1 dropped', () => {
      for (const [html, page] of [[vision, PAGES[0]], [design, PAGES[1]]]) {
        assert.deepEqual(headings(html, 1).map((h) => h.text), [page.title]);
        assert.match(html, new RegExp(`<title>${page.title.replace(/[()]/g, '\\$&')}: Optimax Docs</title>`));
        assert.doesNotMatch(textOf(html), /Optimax product vision|Optimax architecture and design/);
        const lead = elementsText(html, 'class', 'lead')[0];
        assert.match(lead, /next version \(0\.8 to 1\.0\)/);
        assert.match(lead, /not .*shipped/i);
      }
    });

    test('both pages carry the plan banner with a link to the source on GitHub', () => {
      for (const [html, page] of [[vision, PAGES[0]], [design, PAGES[1]]]) {
        const [banner] = elementsText(html, 'class', 'doc-status');
        assert.ok(banner, `${page.url} has no .doc-status banner`);
        assert.ok(banner.includes(NOTICE), banner);
        assert.match(banner, /View the source on GitHub/);
        const at = html.indexOf('class="doc-status"');
        assert.ok(at > html.indexOf('<h1>') && at < html.indexOf('<h2'), 'the banner sits between the title and the first section');
        assert.ok(hrefs(html.slice(at, html.indexOf('<h2'))).includes(BLOB + page.source), 'banner links to the source file');
        const edit = html.match(/<p class="doc-edit"><a href="([^"]+)"/)?.[1];
        assert.equal(edit, BLOB + page.source);
      }
    });

    test('headings keep stable GitHub ids, later h1s are demoted and "on this page" lists the h2s', () => {
      assert.deepEqual(headings(vision, 2), [
        { id: 'summary', text: 'Summary' },
        { id: '1-the-problem', text: '1. The problem' },
        { id: '3-principles', text: '3. Principles' },
        { id: 'a-second-top-level-heading', text: 'A second top-level heading' },
      ]);
      assert.deepEqual(headings(vision, 4), [{ id: 'a-deep-note', text: 'A deep note' }]);
      assert.deepEqual(headings(design, 3), [{ id: '41-ledger', text: '4.1 Ledger' }]);
      const toc = vision.slice(vision.indexOf('class="doc-toc"'));
      assert.deepEqual(hrefs(toc.slice(0, toc.indexOf('</nav>'))), ['#summary', '#1-the-problem', '#3-principles', '#a-second-top-level-heading']);
    });

    test('runs through the house Markdown pipeline: raw HTML as text, tables and code blocks', () => {
      assert.doesNotMatch(vision, /<script>alert/);
      assert.ok(textOf(vision).includes('<script>alert("x")</script> stays text.'));
      assert.match(vision, /<div class="table-scroll"[^>]*aria-label="Table: Principle, Meaning"/);
      assert.match(vision, /<div class="codeblock"><div class="file"><span>bash<\/span>/);
    });

    test('relative links to repository files go to GitHub; links between the two documents stay on the site', () => {
      const links = hrefs(vision.slice(vision.indexOf('class="doc-status"'), vision.indexOf('class="doc-pager"')));
      for (const expected of [
        `${BLOB}skills/optimax/SKILL.md#routing`,
        `${BLOB}docs/GITHUB-PAGES.md`,
        `${BLOB}LICENSE`,
        `${target.base}docs/architecture-and-design/#4-components`,
        `${target.base}docs/architecture-and-design/`,
        '#3-principles',
        'https://alolabs.dev',
      ]) assert.ok(links.includes(expected), `missing link ${expected} in ${JSON.stringify(links)}`);
      assert.ok(hrefs(design).includes(`${target.base}docs/vision/#1-the-problem`));
      for (const { tag, attrs } of tags(vision.slice(vision.indexOf('class="doc-status"'), vision.indexOf('class="doc-pager"')))) {
        if (tag === 'a' && attrs.href.startsWith(BLOB)) assert.match(attrs.rel ?? '', /\bnoopener\b/, attrs.href);
        if (tag === 'a' && /\.md($|#)/.test(attrs.href)) assert.ok(attrs.href.startsWith(BLOB), `unrewritten link ${attrs.href}`);
      }
    });

    test('content pages link to them with a relative .md path, as to any other page', () => {
      const links = hrefs(roadmap);
      assert.ok(links.includes(`${target.base}docs/vision/#1-the-problem`), JSON.stringify(links));
      assert.ok(links.includes(`${target.base}docs/architecture-and-design/`));
    });

    test('both are in the sidebar under Plans, in order, and in previous and next', () => {
      const nav = roadmap.slice(roadmap.indexOf('<nav id="doc-nav"'), roadmap.indexOf('</nav>', roadmap.indexOf('<nav id="doc-nav"')));
      assert.match(textOf(nav), /Roadmap\s+Plans\s+Product vision\s+Architecture and design \(next version\)/);
      const navLinks = hrefs(nav);
      assert.ok(navLinks.indexOf(`${target.base}docs/vision/`) > -1);
      assert.equal(navLinks.indexOf(`${target.base}docs/architecture-and-design/`), navLinks.indexOf(`${target.base}docs/vision/`) + 1);
      assert.match(vision, new RegExp(`<a href="${target.base}docs/vision/" aria-current="page">`));
      assert.match(vision, new RegExp(`<a class="next" href="${target.base}docs/architecture-and-design/" rel="next">`));
      assert.match(design, new RegExp(`<a class="prev" href="${target.base}docs/vision/" rel="prev">`));
      assert.match(vision, /<p class="doc-crumb">.*<span>Plans<\/span><\/p>/);
    });

    test('both are in the Docs search index with headings, summary, keywords and a capped body', async () => {
      const index = await searchIndex(dist, 'docs');
      const entry = index.pages.find((page) => page.url === 'vision/');
      assert.ok(entry, 'vision/ is not in the search index');
      assert.equal(entry.title, 'Product vision');
      assert.equal(entry.group, 'Plans');
      assert.match(entry.summary, /next version \(0\.8 to 1\.0\)/);
      for (const keyword of ['vision', 'roadmap', 'plan', 'next version']) assert.ok(entry.keywords.includes(keyword), keyword);
      assert.ok(entry.headings.some(([text, id]) => text === '1. The problem' && id === '1-the-problem'));
      assert.ok(!entry.headings.some(([, id]) => id === 'a-deep-note'), 'h4 headings stay out of the index');
      assert.ok(entry.body.includes('Optimax spends less'));
      assert.ok(entry.body.length <= 1500);
      const other = index.pages.find((page) => page.url === 'architecture-and-design/');
      assert.ok(other.headings.some(([, id]) => id === '41-ledger'));
      for (const keyword of ['architecture', 'design', 'decisions']) assert.ok(other.keywords.includes(keyword), keyword);
    });

    test('both are in the sitemap with matching canonical URLs', async () => {
      const sitemap = await read(dist, 'sitemap.xml');
      const root = target.siteUrl.endsWith('/') ? target.siteUrl : `${target.siteUrl}/`;
      for (const [html, page] of [[vision, PAGES[0]], [design, PAGES[1]]]) {
        assert.ok(sitemap.includes(`<loc>${root}${page.url}</loc>`), page.url);
        assert.ok(html.includes(`<link rel="canonical" href="${root}${page.url}">`));
      }
    });
  });
}

describe('external doc sources, failure and isolation', () => {
  test('the build fails, naming the file, when a source is missing', async () => {
    await assert.rejects(
      buildWith('https://optimax.alolabs.dev/', ['--content', fixture('content'), '--external-root', fixture('missing')]),
      (error) => { assert.match(error.stderr, /docs\/next\/architecture-and-design\.md/); assert.match(error.stderr, /external doc source/); return true; },
    );
  });

  test('the build rejects a missing heading in a repository Markdown link', async (t) => {
    const repo = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-repo-'));
    t.after(() => rm(repo, { recursive: true, force: true }));
    await cp(fixture('repo'), repo, { recursive: true });
    const skill = path.join(repo, 'skills/optimax/SKILL.md');
    // A lookalike inside a code block is not a usable heading.
    await writeFile(skill, '# Skill\n\n```md\n## Routing\n```\n');
    await assert.rejects(
      buildWith('https://optimax.alolabs.dev/', ['--content', fixture('content'), '--external-root', repo]),
      (error) => {
        assert.match(error.stderr, /docs\/next\/product-vision\.md: link "[^\n]+SKILL\.md#routing"/);
        assert.match(error.stderr, /skills\/optimax\/SKILL\.md has no heading with the id "routing"/);
        return true;
      },
    );
  });

  test('a build of another content folder alone publishes no external pages', async () => {
    const dist = await buildWith('https://optimax.alolabs.dev/', ['--content', fixtureContent('valid')]);
    const files = await listFiles(dist);
    assert.ok(files.includes('docs/index.html'));
    for (const page of PAGES) assert.ok(!files.includes(`${page.url}index.html`), page.url);
  });
});

describe('external doc sources, real build', () => {
  let dist;
  before(async () => { dist = await buildWith('https://optimax.alolabs.dev/'); });

  test('the real plan documents are published from docs/next, not copied into site/content', async () => {
    const sitemap = await read(dist, 'sitemap.xml');
    for (const page of PAGES) {
      assert.ok(existsSync(path.join(repoDir, page.source)), `${page.source} is missing`);
      assert.ok(!existsSync(path.join(siteDir, 'content', `${page.url.slice(0, -1)}.md`)), 'no copy under site/content');
      const html = await read(dist, `${page.url}index.html`);
      assert.deepEqual(headings(html, 1).map((h) => h.text), [page.title]);
      assert.ok(elementsText(html, 'class', 'doc-status')[0]?.includes(NOTICE));
      const h2 = headings(html, 2);
      assert.ok(h2.length >= 5, `${page.url} has ${h2.length} h2 headings`);
      assert.ok(h2.every((h) => h.id), 'every h2 has an id');
      assert.equal(new Set(h2.map((h) => h.id)).size, h2.length, 'h2 ids are unique');
      const source = await readFile(path.join(repoDir, page.source), 'utf8');
      const firstSection = source.match(/^## (.+)$/m)[1].trim();
      assert.ok(h2.some((h) => h.text === firstSection), `"${firstSection}" is rendered from the current source`);
      assert.ok(sitemap.includes(`<loc>https://optimax.alolabs.dev/${page.url}</loc>`));
    }
  });

  test('the Docs sidebar and the roadmap page link to both documents', async () => {
    const landing = await read(dist, 'docs/index.html');
    const roadmap = await read(dist, 'docs/roadmap/index.html');
    const article = roadmap.slice(roadmap.indexOf('<div class="prose">'), roadmap.indexOf('class="doc-pager"'));
    for (const page of PAGES) {
      assert.ok(hrefs(landing.slice(landing.indexOf('<nav id="doc-nav"'))).includes(`/${page.url}`), `sidebar lacks ${page.url}`);
      assert.ok(hrefs(article).includes(`/${page.url}`), `roadmap does not link to ${page.url}`);
    }
  });
});

test('the Pages workflow redeploys when a plan document changes', async () => {
  const workflow = await readFile(path.join(repoDir, '.github/workflows/pages.yml'), 'utf8');
  for (const trigger of ['push', 'pull_request']) {
    const block = workflow.match(new RegExp(`^ {2}${trigger}:\\n([\\s\\S]*?)(?=^ {2}\\S)`, 'm'))[1];
    const paths = [...block.matchAll(/^\s+- '([^']+)'$/gm)].map((m) => m[1]);
    assert.deepEqual(paths, ['site/**', 'docs/next/**', '.github/workflows/pages.yml', '.claude-plugin/plugin.json', 'README.md', 'INSTALL.md'], trigger);
  }
});
