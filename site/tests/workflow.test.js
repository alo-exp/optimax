import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { test } from 'node:test';
import { repoDir } from './helpers.js';

const workflow = await readFile(path.join(repoDir, '.github/workflows/pages.yml'), 'utf8');
const [, triggers] = workflow.match(/^on:\n([\s\S]*?)^\S/m);
const pathsOf = (block) => [...block.matchAll(/^\s+- '([^']+)'$/gm)].map((m) => m[1]);

test('pull requests build the site with the same path filter as main', () => {
  const push = triggers.match(/^ {2}push:\n([\s\S]*?)(?=^ {2}\S|$(?![\s\S]))/m)[1];
  const pr = triggers.match(/^ {2}pull_request:\n([\s\S]*?)(?=^ {2}\S|$(?![\s\S]))/m)?.[1];
  assert.ok(pr, 'no pull_request trigger');
  assert.deepEqual(pathsOf(pr), pathsOf(push));
  assert.deepEqual(pathsOf(pr), ['site/**', 'docs/next/**', '.github/workflows/pages.yml', '.claude-plugin/plugin.json', 'README.md', 'INSTALL.md']);
});

test('deployment stays gated to main and the build tolerates a pull request', () => {
  assert.match(workflow, /^ {2}deploy:\n {4}if: github\.ref == 'refs\/heads\/main'$/m);
  const configure = workflow.match(/- name: Read Pages configuration\n([\s\S]*?)(?=\n {6}- name:)/)[1];
  assert.match(configure, /continue-on-error: \$\{\{ github\.event_name == 'pull_request' \}\}/);
  assert.match(workflow, /SITE_URL: \$\{\{ steps\.pages\.outputs\.base_url \}\}/);
});

test('the workflow keeps the npm script contract and uploads only site/dist', () => {
  const order = ['npm ci', 'npm test', 'npm run build', 'npx playwright install --with-deps chromium', 'npm run test:browser'];
  const positions = order.map((command) => workflow.indexOf(`run: ${command}\n`));
  assert.ok(positions.every((p) => p > -1), `missing step: ${positions}`);
  assert.deepEqual([...positions].sort((a, b) => a - b), positions);
  assert.match(workflow, /upload-pages-artifact@[0-9a-f]{40}[^\n]*\n\s+with:\n\s+path: site\/dist\n/);
});
