import assert from 'node:assert/strict';
import { cp, mkdir, mkdtemp, readFile, rm, appendFile } from 'node:fs/promises';
import path from 'node:path';
import { test } from 'node:test';
import { buildCli, fixtureContent, read, siteDir, tags } from './helpers.js';

test('sidebar group ids cannot collide with heading ids', async () => {
  await mkdir(path.join(siteDir, 'test-results'), { recursive: true });
  const root = await mkdtemp(path.join(siteDir, 'test-results', 'anchors-'));
  try {
    await cp(fixtureContent('valid'), root, { recursive: true });
    await appendFile(path.join(root, 'docs/controller.md'), '\n## Doc group 1\n');
    const dist = await buildCli(undefined, { content: root });
    const ids = tags(await read(dist, 'docs/controller/index.html')).map((t) => t.attrs.id).filter(Boolean);
    assert.equal(new Set(ids).size, ids.length, 'all page ids must be unique');
  } finally { await rm(root, { recursive: true, force: true }); }
});

test('reserved heading suffixes follow the documented anchor contract', async () => {
  await mkdir(path.join(siteDir, 'test-results'), { recursive: true });
  const root = await mkdtemp(path.join(siteDir, 'test-results', 'contract-'));
  try {
    await cp(fixtureContent('valid'), root, { recursive: true });
    await appendFile(path.join(root, 'docs/controller.md'), '\n## Content\n\n## Content 1\n');
    const dist = await buildCli(undefined, { content: root });
    const html = await read(dist, 'docs/controller/index.html');
    assert.match(html, /<h2 id="content-1"/);
    assert.match(html, /<h2 id="content-1-1"/);
    for (const file of ['content/docs/website.md', '../docs/GITHUB-PAGES.md']) {
      const doc = await readFile(path.join(siteDir, file), 'utf8');
      assert.ok(doc.includes('The layout reserves `content`, `site-nav`, `theme-toggle`, `menu-toggle`, `doc-side`, `doc-nav`, `doc-menu-toggle`, `doc-toc-title`, `doc-search`, `doc-search-input`, `doc-search-panel`, `doc-search-list`, `doc-search-status` and `doc-group-N` (N is a nonnegative integer).'));
      assert.ok(doc.includes('Collisions use the first available suffix `-1`, `-2`, and so on; for example, `Content` becomes `content-1`.'));
    }
  } finally { await rm(root, { recursive: true, force: true }); }
});
