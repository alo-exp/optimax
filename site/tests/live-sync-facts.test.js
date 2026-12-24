import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import path from 'node:path';
import { siteDir } from './helpers.js';

test('Help explains where linked worktree session learning is synced', async () => {
  const help = await readFile(path.join(siteDir, 'content/help/team-sync.md'), 'utf8');
  assert.match(help, /session in a linked worktree records learning in the primary checkout's ledger/i);
  assert.match(help, /publish (?:the|that|its) learning, rerun sync with the primary checkout/i);
});

test('Help distinguishes the Codex sync smoke test from untested coverage', async () => {
  const docs = await readFile(path.join(siteDir, 'content/docs/team-sync.md'), 'utf8');
  assert.match(docs, /Codex smoke test of the released 0\.4\.0 package.*prepare, assess and `sync --push`/);
  assert.match(docs, /No Codex run of the 0\.6\.0 team gate is recorded, and Windows was not exercised for sync/);
  for (const page of ['team-sync.md', 'what-is-optimax.md', 'limits.md']) {
    const help = await readFile(path.join(siteDir, 'content/help', page), 'utf8');
    assert.match(help, /Codex smoke test of the released 0\.4\.0 package.*`prepare`, `assess` and `sync --push`/, page);
    assert.match(help, /No Codex run of the 0\.6\.0 team gate is recorded/, page);
    assert.match(help, /Windows was not exercised for sync/, page);
    assert.doesNotMatch(help, /(?:sync was|it was) not exercised on Codex|Ledger sync on Codex or Windows/i, page);
  }
});
