// Browser acceptance runner. Serves the built site the way Pages would, both
// under the /optimax/ project path and at a domain root, then runs Playwright.
// `site/dist` is tested as built (never rebuilt), so the artifact that the
// workflow uploads is the one that was checked. `--serve` only previews dist.
// The Docs and Help behaviour is checked on a build of tests/fixtures/content/valid
// (FIXTURE_TARGETS), so those checks do not depend on what the real pages say.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from '../build.js';
import { serve } from './server.mjs';

const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dist = path.join(siteDir, 'dist');
const PROJECT_URL = 'https://alo-exp.github.io/optimax/';
const ROOT_URL = 'https://optimax.alolabs.dev/';

if (!existsSync(path.join(dist, 'index.html'))) await build({ siteUrl: process.env.SITE_URL, outDir: dist });
const canonical = (await readFile(path.join(dist, 'index.html'), 'utf8')).match(/<link rel="canonical" href="([^"]+)"/)?.[1];
if (!canonical) throw new Error('dist/index.html has no canonical URL; run `npm run build` first');
const distBase = new URL(canonical).pathname;

if (process.argv.includes('--serve')) {
  const preview = await serve(dist, distBase, Number(process.env.PORT ?? 4173));
  console.log(`Serving site/dist at ${preview.url} (Ctrl+C to stop)`);
} else {
  // Build whichever deployment shape dist is not, so both are always covered.
  const otherDir = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-e2e-'));
  const otherUrl = distBase === '/' ? PROJECT_URL : ROOT_URL;
  await build({ siteUrl: otherUrl, outDir: otherDir });
  const servers = [await serve(dist, distBase), await serve(otherDir, new URL(otherUrl).pathname)];
  const name = (server) => (new URL(server.url).pathname === '/' ? 'root' : 'project-path');
  const targets = servers.map((server) => ({ name: name(server), url: server.url }));
  const fixtureDirs = [];
  const fixtureServers = [];
  for (const siteUrl of [ROOT_URL, PROJECT_URL]) {
    const dir = await mkdtemp(path.join(os.tmpdir(), 'optimax-site-e2e-fixture-'));
    await build({ siteUrl, outDir: dir, contentDir: path.join(siteDir, 'tests', 'fixtures', 'content', 'valid') });
    fixtureDirs.push(dir);
    fixtureServers.push(await serve(dir, new URL(siteUrl).pathname));
  }
  const fixtures = fixtureServers.map((server) => ({ name: `fixture ${name(server)}`, url: server.url }));
  const child = spawn(process.execPath, [path.join(siteDir, 'node_modules/@playwright/test/cli.js'), 'test', ...process.argv.slice(2)], {
    cwd: siteDir, stdio: 'inherit', env: { ...process.env, SITE_TARGETS: JSON.stringify(targets), FIXTURE_TARGETS: JSON.stringify(fixtures) },
  });
  const code = await new Promise((resolve) => child.on('exit', (status) => resolve(status ?? 1)));
  await Promise.all([...servers, ...fixtureServers].map((server) => server.close()));
  await Promise.all([otherDir, ...fixtureDirs].map((dir) => rm(dir, { recursive: true, force: true })));
  process.exit(code);
}
