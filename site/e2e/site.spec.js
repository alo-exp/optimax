import { expect, test } from '@playwright/test';

const targets = JSON.parse(process.env.SITE_TARGETS ?? '[]');
if (targets.length === 0) throw new Error('Run the browser tests with `npm run test:browser`.');

// Collects everything that should never happen while a page is in use.
function watch(page, { allow404 = false } = {}) {
  const problems = [];
  page.on('console', (message) => {
    if (message.type() !== 'error') return;
    if (allow404 && /status of 404/.test(message.text())) return;
    problems.push(`console: ${message.text()}`);
  });
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('requestfailed', (request) => problems.push(`failed: ${request.url()}`));
  page.on('response', (response) => {
    const isDocument = response.request().resourceType() === 'document';
    if (response.status() >= 400 && !(allow404 && isDocument)) problems.push(`${response.status()}: ${response.url()}`);
  });
  page.on('request', (request) => {
    if (!request.url().startsWith('http://127.0.0.1')) problems.push(`external: ${request.url()}`);
  });
  return problems;
}

const LIGHT_BG = 'rgb(246, 245, 241)';
const DARK_BG = 'rgb(11, 12, 14)';
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const target of targets) {
  test.describe(target.name, () => {
    test('loads cleanly without horizontal overflow', async ({ page }) => {
      const problems = watch(page);
      await page.goto(target.url, { waitUntil: 'networkidle' });
      await expect(page.locator('h1')).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      expect(await page.evaluate(() => document.fonts.check('16px "Hanken Grotesk"') && document.fonts.check('500 40px "Hanken Grotesk"'))).toBe(true);
      expect(await page.evaluate(() => document.fonts.check('14px "Geist Mono"'))).toBe(true);
      // Every face that loaded came from this site.
      const faces = await page.evaluate(() => [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family.replace(/"/g, '')));
      expect(new Set(faces)).toEqual(new Set(['Hanken Grotesk', 'Geist Mono']));
      // The Ā in Ālo Labs is drawn by Hanken Grotesk itself: its width does not depend on the fallback.
      const macron = await page.evaluate(() => {
        const width = (family) => {
          const probe = Object.assign(document.createElement('span'), { textContent: 'ĀĀĀĀĀĀĀĀ' });
          probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font-size:80px;letter-spacing:0;font-family:${family}`;
          document.body.append(probe);
          const value = probe.getBoundingClientRect().width;
          probe.remove();
          return value;
        };
        return { overMono: width('"Hanken Grotesk", monospace'), overSerif: width('"Hanken Grotesk", serif'), mono: width('monospace'), serif: width('serif') };
      });
      expect(Math.abs(macron.mono - macron.serif), 'the two fallbacks must differ for this check to mean anything').toBeGreaterThan(4);
      expect(Math.abs(macron.overMono - macron.overSerif), 'Ā falls back to a system font').toBeLessThan(0.5);
      // Code is set in the fixed-pitch face, prose is not.
      const widths = await page.evaluate(() => {
        const measure = (parent, text) => {
          const probe = Object.assign(document.createElement('span'), { textContent: text });
          probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;font-size:40px;letter-spacing:0';
          parent.append(probe);
          const width = probe.getBoundingClientRect().width;
          probe.remove();
          return width;
        };
        const code = document.querySelector('#install .cmd-list code');
        const prose = document.querySelector('.lead');
        return { codeI: measure(code, 'iiiiiiii'), codeM: measure(code, 'mmmmmmmm'), proseI: measure(prose, 'iiiiiiii'), proseM: measure(prose, 'mmmmmmmm') };
      });
      expect(Math.abs(widths.codeI - widths.codeM)).toBeLessThan(1);
      expect(widths.proseM - widths.proseI).toBeGreaterThan(40);
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      expect(await overflow(page)).toBe(0);
      await page.setViewportSize({ width: 360, height: 740 });
      expect(await overflow(page), 'overflow at 360px').toBe(0);
      expect(problems).toEqual([]);
    });

    test('the hero diagram shows four layers, agent host at the base, without clipping', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      const layers = ['orchestrator', 'kernel', 'resources', 'agent-host'];
      for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 1024, height: 768 }, { width: 768, height: 1024 }, { width: 375, height: 812 }, { width: 360, height: 740 }]) {
        await page.setViewportSize(size);
        await page.goto(target.url, { waitUntil: 'networkidle' });
        await page.evaluate(() => document.fonts.ready);
        const host = page.locator('#scene [data-layer="agent-host"]');
        await expect(host).toContainText('Agent host');
        await expect(host).toContainText('Claude Code');
        await expect(host).toContainText('Codex');
        const frame = await page.locator('.hero').boundingBox();
        const boxes = [];
        for (const layer of layers) {
          const box = await page.locator(`#scene [data-layer="${layer}"]`).boundingBox();
          const where = `${layer} at ${size.width}px`;
          expect(box, where).not.toBeNull();
          expect(box.x, `${where}: left edge`).toBeGreaterThanOrEqual(0);
          expect(box.x + box.width, `${where}: right edge`).toBeLessThanOrEqual(size.width);
          expect(box.y, `${where}: top edge`).toBeGreaterThanOrEqual(frame.y);
          expect(box.y + box.height, `${where}: bottom edge`).toBeLessThanOrEqual(frame.y + frame.height);
          boxes.push(box);
        }
        // No label spills out of its cell.
        const spilled = await page.evaluate(() => [...document.querySelectorAll('#scene .cell, #scene .kernel-head, #scene .layer-tag')]
          .filter((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1).map((el) => el.textContent.trim()));
        expect(spilled, `clipped labels at ${size.width}px`).toEqual([]);
        // Stacked top to bottom on screen in layer order, without overlap.
        for (let i = 1; i < boxes.length; i += 1) {
          expect(boxes[i].y, `${layers[i]} overlaps ${layers[i - 1]} at ${size.width}px`).toBeGreaterThanOrEqual(boxes[i - 1].y + boxes[i - 1].height);
        }
        // The agent host is the base: one plate as wide as the three resources that stand on it.
        const base = await page.locator('#scene [data-layer="agent-host"] .cell').boundingBox();
        const resources = await page.locator('#scene [data-layer="resources"] .cell').evaluateAll((cells) => cells.map((cell) => { const r = cell.getBoundingClientRect(); return { left: r.left, right: r.right }; }));
        expect(resources.length).toBe(3);
        expect(Math.abs(base.x - Math.min(...resources.map((r) => r.left))), `agent host left edge at ${size.width}px`).toBeLessThan(1);
        expect(Math.abs(base.x + base.width - Math.max(...resources.map((r) => r.right))), `agent host right edge at ${size.width}px`).toBeLessThan(1);
        expect(await overflow(page), `overflow at ${size.width}px`).toBe(0);
      }
    });

    test('no horizontal overflow from 360 to 1440, in both themes', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto(target.url, { waitUntil: 'networkidle' });
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        for (const width of [360, 414, 520, 640, 768, 900, 1024, 1100, 1180, 1240, 1440]) {
          await page.setViewportSize({ width, height: 900 });
          expect(await overflow(page), `${theme} at ${width}px`).toBe(0);
          const wide = await page.evaluate(() => [...document.querySelectorAll('main *, footer *')].filter((el) => el.getBoundingClientRect().right > innerWidth + 1 && !el.closest('pre')).length);
          expect(wide, `elements past the right edge, ${theme} at ${width}px`).toBe(0);
        }
      }
    });

    test('the alpha badge sits beside the wordmark at 360 and 1440, in both themes', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      for (const path of ['', 'docs/', 'no/such/page']) {
        await page.goto(target.url + path, { waitUntil: 'networkidle' });
        const brand = page.locator('a.brand');
        const badge = brand.locator('.badge-alpha');
        await expect(page.getByRole('link', { name: /Optimax alpha, home/ }), path).toHaveCount(1);
        for (const theme of ['light', 'dark']) {
          await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
          for (const width of [360, 1440]) {
            await page.setViewportSize({ width, height: 900 });
            const where = `${path || 'home'}, ${theme} at ${width}px`;
            await expect(badge, where).toBeVisible();
            await expect(badge, where).toHaveText('Alpha');
            await expect(badge, where).toHaveCSS('text-transform', 'uppercase');
            const box = await page.evaluate(() => {
              const rect = (el) => { const r = el.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, height: r.height }; };
              const link = document.querySelector('a.brand');
              const name = [...link.querySelectorAll('span')].find((el) => el.textContent === 'Optimax');
              const next = document.querySelector('.site-header .ver');
              return { brand: rect(link), badge: rect(link.querySelector('.badge-alpha')), name: rect(name), ver: next && next.offsetParent ? rect(next) : null };
            });
            // On one line with the wordmark: inside the brand box, to the right of "Optimax", centred on it.
            expect(box.badge.top, where).toBeGreaterThanOrEqual(box.brand.top);
            expect(box.badge.bottom, where).toBeLessThanOrEqual(box.brand.bottom);
            expect(box.badge.right, where).toBeLessThanOrEqual(box.brand.right + 0.5);
            expect(box.badge.left, where).toBeGreaterThanOrEqual(box.name.right);
            expect(box.badge.left - box.name.right, where).toBeLessThanOrEqual(10);
            expect(box.badge.height, where).toBeLessThan(box.name.height);
            expect(Math.abs((box.badge.top + box.badge.bottom) / 2 - (box.name.top + box.name.bottom) / 2), where).toBeLessThanOrEqual(2);
            if (box.ver) expect(box.ver.left, `version pill overlaps the badge, ${where}`).toBeGreaterThanOrEqual(box.badge.right + 8);
            expect(await overflow(page), where).toBe(0);
          }
        }
      }
    });

    test('reduced motion stops the entrance and the diagram pulses', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto(target.url);
      const running = await page.evaluate(() => document.getAnimations().filter((a) => a.playState === 'running').length);
      expect(running).toBe(0);
      expect(await page.evaluate(() => getComputedStyle(document.querySelector('h1')).opacity)).toBe('1');
    });

    test('install tabs switch between the two hosts', async ({ page }) => {
      await page.goto(target.url);
      const claude = page.locator('#tab-claude');
      const codex = page.locator('#tab-codex');
      await expect(page.locator('#panel-claude')).toBeVisible();
      await expect(page.locator('#panel-codex')).toBeHidden();
      await codex.click();
      await expect(codex).toHaveAttribute('aria-selected', 'true');
      await expect(claude).toHaveAttribute('aria-selected', 'false');
      await expect(page.locator('#panel-codex')).toContainText('codex plugin add optimax@alo-labs-codex');
      await expect(page.locator('#panel-claude')).toBeHidden();
      await page.keyboard.press('ArrowLeft');
      await expect(claude).toBeFocused();
      await expect(page.locator('#panel-claude')).toBeVisible();
    });

    test('the section menu button opens and closes the navigation on narrow screens', async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(target.url);
      const menu = page.locator('#menu-toggle');
      const link = page.locator('#site-nav a[href="#routing"]');
      await expect(menu).toBeHidden();
      await expect(link).toBeVisible();
      await page.setViewportSize({ width: 375, height: 812 });
      await expect(menu).toBeVisible();
      await expect(menu).toHaveAttribute('aria-expanded', 'false');
      await expect(menu).toHaveAttribute('aria-controls', 'site-nav');
      await expect(link).toBeHidden();
      await menu.click();
      await expect(menu).toHaveAttribute('aria-expanded', 'true');
      await expect(link).toBeVisible();
      expect(await overflow(page)).toBe(0);
      await page.keyboard.press('Escape');
      await expect(menu).toHaveAttribute('aria-expanded', 'false');
      await expect(link).toBeHidden();
      await expect(menu).toBeFocused();
      await menu.click();
      await link.click();
      await expect(menu).toHaveAttribute('aria-expanded', 'false');
      await expect(link).toBeHidden();
      await expect(page).toHaveURL(/#routing$/);
    });

    test('section navigation reaches every target', async ({ page }) => {
      const problems = watch(page);
      await page.goto(target.url);
      const menu = page.locator('#menu-toggle');
      const links = page.locator('#site-nav a[href^="#"]');
      const count = await links.count();
      expect(count).toBeGreaterThanOrEqual(5);
      let visited = 0;
      for (let i = 0; i < count; i += 1) {
        if (await menu.isVisible()) {
          await menu.click();
          await expect(menu).toHaveAttribute('aria-expanded', 'true');
        }
        if (!(await links.nth(i).isVisible())) continue; // the Install button only joins the list in the narrow menu
        visited += 1;
        const href = await links.nth(i).getAttribute('href');
        await links.nth(i).click();
        await expect(page).toHaveURL(new RegExp(`${href}$`));
        await expect(page.locator(href)).toBeInViewport();
        // The sticky header must not cover the heading it navigated to.
        const header = await page.locator('.site-header').boundingBox();
        // Polled, because the page scrolls smoothly and the Install button scrolls back up the page.
        await expect.poll(async () => (await page.locator(`${href} h2`).first().boundingBox()).y, `${href} heading under the header`).toBeGreaterThanOrEqual(header.y + header.height - 1);
      }
      expect(visited).toBeGreaterThanOrEqual(5);
      expect(problems).toEqual([]);
    });

    test('light is the default under a dark system; the toggle switches to dark and persists', async ({ page }) => {
      await page.emulateMedia({ colorScheme: 'dark' });
      await page.goto(target.url);
      const html = page.locator('html');
      const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
      expect(await page.evaluate(() => localStorage.getItem('optimax-theme'))).toBeNull();
      await expect(html).toHaveAttribute('data-theme', 'light');
      expect(await background()).toBe(LIGHT_BG);
      // Browser-drawn parts (scrollbars, form controls) follow the page theme, not the system.
      const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
      expect(await scheme()).toBe('light');
      await expect(page.locator('#theme-toggle .i-moon')).toBeVisible();
      await expect(page.locator('#theme-toggle .i-sun')).toBeHidden();
      await page.locator('#theme-toggle').click();
      await expect(html).toHaveAttribute('data-theme', 'dark');
      await expect.poll(background).toBe(DARK_BG);
      expect(await scheme()).toBe('dark');
      await expect(page.locator('#theme-toggle .i-sun')).toBeVisible();
      await page.reload();
      await expect(html).toHaveAttribute('data-theme', 'dark');
      expect(await background()).toBe(DARK_BG);
      await page.locator('#theme-toggle').click();
      await expect(html).toHaveAttribute('data-theme', 'light');
      await expect.poll(background).toBe(LIGHT_BG);
      await page.reload();
      await expect(html).toHaveAttribute('data-theme', 'light');
    });

    test('without JavaScript the page is light under a dark system', async ({ browser }) => {
      const context = await browser.newContext({ javaScriptEnabled: false, colorScheme: 'dark' });
      const page = await context.newPage();
      try {
        for (const url of [target.url, new URL('no/such/page', target.url).href]) {
          await page.goto(url);
          await expect(page.locator('body')).toHaveCSS('background-color', LIGHT_BG);
          await expect(page.locator('body')).toHaveCSS('color', 'rgb(22, 23, 26)');
          await expect(page.locator('html')).toHaveCSS('color-scheme', 'light');
        }
      } finally {
        await context.close();
      }
    });

    test('install commands copy to the clipboard', async ({ page, context }) => {
      await context.grantPermissions(['clipboard-read', 'clipboard-write']);
      await page.goto(target.url);
      const button = page.locator('#install button[data-copy]').first();
      const command = await button.getAttribute('data-copy');
      await button.click();
      await expect(button).toContainText('Copied');
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(command);
    });

    test('the routing simulator follows the five-run rule', async ({ page }) => {
      await page.goto(target.url);
      const rung = page.locator('#sim-rung');
      const verdict = page.locator('#sim-verdict');
      const score = async (value, times = 5) => {
        for (let i = 0; i < times; i += 1) await page.locator(`#sim [data-score="${value}"]`).click();
      };
      await page.locator('#sim label', { hasText: 'Medium' }).click();
      await expect(rung).toHaveText('Haiku Max');
      await score(5, 4);
      await expect(rung).toHaveText('Haiku Max'); // no change before five eligible runs
      await score(5, 1);
      await expect(rung).toHaveText('Haiku Max'); // five 5s, but already on the floor
      await expect(verdict).toContainText('floor');
      await score(4, 1);
      await expect(rung).toHaveText('Haiku Max'); // the newest five are 5, 5, 5, 5, 4: average 4.8, stay
      await score(4, 2);
      await expect(rung).toHaveText('Sonnet High'); // the newest five are 5, 5, 4, 4, 4: average 4.4, up one rung
      await score(5, 4);
      await expect(rung).toHaveText('Sonnet High'); // a move starts a new window: four runs, no change yet
      await score(4, 1);
      await expect(rung).toHaveText('Sonnet High'); // the newest five are 5, 5, 5, 5, 4: average 4.8, stay
      await score(5, 5);
      await expect(rung).toHaveText('Haiku Max'); // the newest five are 5s: down one rung
      await page.locator('[data-host="codex"]').first().click();
      await expect(rung).toHaveText('Terra Medium');
    });

    test('a deep missing path returns the styled 404 page', async ({ page }) => {
      const problems = watch(page, { allow404: true });
      const response = await page.goto(`${target.url}no/such/deep/page`, { waitUntil: 'networkidle' });
      expect(response.status()).toBe(404);
      await expect(page.locator('h1')).toBeVisible();
      const styled = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
      expect(styled, 'stylesheet did not load').not.toBe('');
      expect(await overflow(page)).toBe(0);
      await page.locator('a[data-home]').click();
      await expect(page).toHaveURL(target.url);
      await expect(page.locator('#install')).toBeAttached();
      expect(problems).toEqual([]);
    });
  });
}
