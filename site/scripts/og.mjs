// Renders src/og.png, the 1200x630 social preview, from the site's own
// stylesheet, fonts and hero stack, so it cannot drift from the page. Run
// `npm run og` after changing the headline, palette or stack; the PNG is
// committed so builds stay offline.
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = await readFile(path.join(siteDir, 'src/styles.css'), 'utf8');
const index = await readFile(path.join(siteDir, 'src/index.html'), 'utf8');
const scene = index.match(/<!-- scene -->([\s\S]*?)<!-- \/scene -->/)?.[1];
const brand = index.match(/<a class="brand"[\s\S]*?<\/a>/)?.[0];
if (!scene || !brand) throw new Error('src/index.html no longer has the hero stack or brand that the preview is drawn from');

const html = `<!doctype html><html lang="en" data-theme="light"><meta charset="utf-8"><style>${css}
html, body { width: 1200px; height: 630px; overflow: hidden; }
.og { display: grid; grid-template-columns: 560px 1fr; align-items: center; height: 630px; padding-left: 72px; }
.og .brand { font-size: 2rem; gap: 14px; margin-bottom: 44px; }
.og .brand svg { width: 38px; height: 38px; }
.og h1 { font-family: var(--serif); font-weight: 380; font-size: 5.1rem; line-height: 1.04; letter-spacing: -.03em; }
.og h1 em { display: block; font-style: italic; font-weight: 360; color: var(--accent); }
.og p { margin-top: 30px; font-size: 1.62rem; line-height: 1.42; color: var(--ink-2); max-width: 18em; }
.og .scene { font-size: 11.6px; height: 50em; margin: 0 0 0 -8px; }
</style><div class="ambient"><i class="amb-app"></i></div>
<div class="og"><div>${brand}<h1>An exo-kernel <em>for AI&nbsp;agents.</em></h1><p>Process, context and memory management for Claude Code and Codex sessions.</p></div>${scene}</div></html>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, colorScheme: 'light', reducedMotion: 'reduce' });
// Served from a made-up origin so the stylesheet's relative font URLs resolve to the installed packages.
await page.route('http://og.invalid/**', async (route) => {
  const font = new URL(route.request().url()).pathname.match(/^\/fonts\/((literata|recursive)-[\w-]+\.woff2)$/);
  if (!font) return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html });
  return route.fulfill({ contentType: 'font/woff2', body: await readFile(path.join(siteDir, 'node_modules/@fontsource-variable', font[2], 'files', font[1])) });
});
await page.goto('http://og.invalid/');
await page.evaluate(() => document.fonts.ready);
const loaded = await page.evaluate(() => [...document.fonts].filter((face) => face.status === 'loaded').length);
if (loaded < 3) throw new Error(`only ${loaded} font files loaded; run npm ci first`);
await page.screenshot({ path: path.join(siteDir, 'src/og.png') });
await browser.close();
console.log('Wrote src/og.png');
