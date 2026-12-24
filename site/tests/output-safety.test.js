import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { cp, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { test } from 'node:test';
import { promisify } from 'node:util';
import { siteDir } from './helpers.js';

const run = promisify(execFile);

test('output ownership and source aliases are checked before deletion', async () => {
  await mkdir(path.join(siteDir, 'test-results'), { recursive: true });
  const root = await mkdtemp(path.join(siteDir, 'test-results', 'safety-'));
  try {
    const copy = path.join(root, 'repo', 'site');
    await mkdir(path.dirname(copy), { recursive: true });
    for (const name of ['build.js', 'package.json', 'scripts', 'src', 'content', 'node_modules']) {
      await cp(path.join(siteDir, name), path.join(copy, name), { recursive: true });
    }
    await mkdir(path.join(root, 'repo', '.claude-plugin'));
    await cp(path.join(siteDir, '../.claude-plugin/plugin.json'), path.join(root, 'repo/.claude-plugin/plugin.json'));
    const invoke = (out) => run(process.execPath, ['build.js', '--out', out, '--content', path.join(siteDir, 'tests/fixtures/content/valid')], { cwd: copy });
    const unowned = path.join(root, 'unowned');
    await mkdir(unowned);
    await writeFile(path.join(unowned, 'keep.txt'), 'keep');
    await assert.rejects(invoke(unowned), /output/i);
    assert.equal(await readFile(path.join(unowned, 'keep.txt'), 'utf8'), 'keep');
    const alias = path.join(root, 'alias');
    await symlink(copy, alias, 'dir');
    await assert.rejects(invoke(alias), /output/i);
    assert.ok(await readFile(path.join(copy, 'build.js'), 'utf8'));
    const empty = path.join(root, 'empty');
    await mkdir(empty);
    await invoke(empty);
    await invoke(empty);
    assert.ok(await readFile(path.join(empty, 'index.html'), 'utf8'));
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
