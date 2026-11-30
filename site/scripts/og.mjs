// Renders src/og.png, the 1200x630 social preview. Run `npm run og` after
// changing the headline or palette; the PNG is committed so builds stay offline.
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

const siteDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const font = (pkg, file) => pathToFileURL(path.join(siteDir, 'node_modules/@fontsource', pkg, 'files', file)).href;
const html = `<!doctype html><meta charset="utf-8"><style>
@font-face { font-family: Cond; font-weight: 600; src: url(${font('ibm-plex-sans-condensed', 'ibm-plex-sans-condensed-latin-600-normal.woff2')}); }
@font-face { font-family: Sans; font-weight: 400; src: url(${font('ibm-plex-sans', 'ibm-plex-sans-latin-400-normal.woff2')}); }
@font-face { font-family: Mono; font-weight: 400; src: url(${font('ibm-plex-mono', 'ibm-plex-mono-latin-400-normal.woff2')}); }
* { box-sizing: border-box; margin: 0; }
body { width: 1200px; height: 630px; background: #f1f3f8; color: #171d33; font-family: Sans; display: grid; grid-template-columns: 1fr 440px; gap: 56px; padding: 64px 72px; align-items: center; }
h1 { font: 600 104px/0.94 Cond; letter-spacing: -2px; }
p { font-size: 27px; line-height: 1.4; margin-top: 28px; color: #4a5269; }
.name { font: 600 34px/1 Cond; margin-bottom: 40px; display: flex; gap: 14px; align-items: center; }
.name i { width: 14px; height: 14px; border-radius: 2px; display: block; }
.d { display: grid; }
.app { border: 2px solid #171d33; background: #fff; border-radius: 5px; padding: 24px; font: 600 32px/1.1 Cond; }
.app small { display: block; font: 400 15px/1.6 Mono; color: #4a5269; }
.pipes, .band, .res { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.pipes { height: 34px; } .pipes i { width: 3px; justify-self: center; }
.band { background: #171d33; color: #f1f3f8; border-radius: 4px; height: 58px; align-items: center; text-align: center; font: 600 22px/1 Cond; }
.res div { border: 2px solid; border-radius: 5px; height: 96px; padding: 14px; font: 600 21px/1.1 Cond; color: #171d33; }
.p { background: #2a48d6; border-color: #2a48d6; } .c { background: #007a74; border-color: #007a74; } .m { background: #ad2d79; border-color: #ad2d79; }
.res .p { background: #e6eaf9; } .res .c { background: #e0efee; } .res .m { background: #f5e4ec; }
</style>
<div><div class="name"><span>Optimax</span><i class="p"></i><i class="c"></i><i class="m"></i></div>
<h1>An exo-kernel for AI agents.</h1><p>Process, context and memory management for Claude Code and Codex sessions.</p></div>
<div class="d"><div class="app"><small>Application</small>Your Orchestrator</div>
<div class="pipes"><i class="p"></i><i class="c"></i><i class="m"></i></div>
<div class="band"><span>Process</span><span>Context</span><span>Memory</span></div>
<div class="pipes"><i class="p"></i><i class="c"></i><i class="m"></i></div>
<div class="res"><div class="p">Models and effort</div><div class="c">Context window</div><div class="m">Across sessions</div></div></div>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
await page.setContent(html);
await page.evaluate(() => document.fonts.ready);
await page.screenshot({ path: path.join(siteDir, 'src/og.png') });
await browser.close();
console.log('Wrote src/og.png');
