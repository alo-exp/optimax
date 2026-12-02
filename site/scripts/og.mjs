// Renders src/og.png, the 1200x630 social preview, from the site's own
// stylesheet, fonts, headline and hero diagram (dark theme), so it cannot drift from the page. Run
// `npm run og` after changing the headline, palette or diagram; the PNG is
// committed so builds stay offline.
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = await readFile(path.join(siteDir, 'src/styles.css'), 'utf8');
const index = await readFile(path.join(siteDir, 'src/index.html'), 'utf8');
const scene = index.match(/<!-- scene -->([\s\S]*?)<!-- \/scene -->/)?.[1];
const header = await readFile(path.join(siteDir, 'src/partials/header.html'), 'utf8');
const brand = (index.match(/<a class="brand"[\s\S]*?<\/a>/) ?? header.match(/<a class="brand"[\s\S]*?<\/a>/))?.[0]?.replace(/href="[^"]*"/, 'href="#"');
const headline = index.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/)?.[1];
if (!scene || !brand || !headline) throw new Error('src/index.html no longer has the hero diagram, brand or headline that the preview is drawn from');

const html = `<!doctype html><html lang="en" data-theme="dark"><meta charset="utf-8"><style>${css}
html, body { width: 1200px; height: 630px; overflow: hidden; }
.og { position: relative; display: grid; grid-template-columns: 500px 1fr; gap: 48px; align-items: center; height: 630px; padding: 0 64px; }
.og::before { content: ""; position: absolute; inset: 0; background-image: radial-gradient(var(--line) 1px, transparent 1px); background-size: 24px 24px;
  -webkit-mask-image: radial-gradient(60% 70% at 78% 45%, #000 0%, transparent 75%); mask-image: radial-gradient(60% 70% at 78% 45%, #000 0%, transparent 75%); opacity: .7; }
.og > * { position: relative; }
.og .brand { font-size: 24px; gap: 12px; margin-bottom: 40px; }
.og .brand .mark { width: 30px; height: 30px; }
.og h1 { font-size: 60px; max-width: none; }
.og h1 .nw { white-space: nowrap; }
.og h1 .hl { display: inline-block; line-height: 1; background: var(--accent-fill); color: var(--on-accent); padding: .02em .12em .08em; margin: 0 -.04em; border-radius: .08em; }
.og p { margin-top: 30px; font-size: 25px; line-height: 1.4; color: var(--muted); max-width: 19em; }
.og .hero-visual { grid-column: auto; }
.og .stack { --tagw: 0px; }
.og .layer, .og .conn { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.og .layer-tag { grid-column: 1 / -1; font-size: 15px; }
.og .cell--app, .og .kernel, .og .cell--host { grid-column: 1 / -1; }
.og .conn i:first-child { display: none; }
.og .conn { height: 18px; }
.og .cell span { font-size: 14px; }
</style>
<div class="og"><div>${brand}<h1>${headline}</h1><p>Process, context and memory management for Claude Code and Codex sessions.</p></div>${scene}</div></html>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, colorScheme: 'dark', reducedMotion: 'reduce' });
// Served from a made-up origin so the stylesheet's relative font URLs resolve to the installed packages.
await page.route('http://og.invalid/**', async (route) => {
  const font = new URL(route.request().url()).pathname.match(/^\/fonts\/((hanken-grotesk|geist-mono)-[\w-]+\.woff2)$/);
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
