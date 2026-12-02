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

const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const target of targets) {
  test.describe(target.name, () => {
    test('loads cleanly without horizontal overflow', async ({ page }) => {
      const problems = watch(page);
      await page.goto(target.url, { waitUntil: 'networkidle' });
      await expect(page.locator('h1')).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      expect(await page.evaluate(() => document.fonts.check('16px "Recursive"'))).toBe(true);
      expect(await page.evaluate(() => document.fonts.check('40px "Literata"') && document.fonts.check('italic 40px "Literata"'))).toBe(true);
      // Every face that loaded came from this site, and the name that needs latin-ext is not in a fallback.
      const faces = await page.evaluate(() => [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family.replace(/"/g, '')));
      expect(new Set(faces)).toEqual(new Set(['Literata', 'Recursive']));
      expect(await page.evaluate(() => document.fonts.check('16px "Recursive"', 'Ālo Labs'))).toBe(true);
      // Recursive's MONO axis is live: code is fixed-pitch, prose is not.
      const widths = await page.evaluate(() => {
        const measure = (parent, text) => {
          const probe = Object.assign(document.createElement('span'), { textContent: text });
          probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;font-size:40px;letter-spacing:0';
          parent.append(probe);
          const width = probe.getBoundingClientRect().width;
          probe.remove();
          return width;
        };
        const code = document.querySelector('#install .cmd code');
        const prose = document.querySelector('.lede');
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

    test('the hero stack shows four layers, agent host at the base, without clipping', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      const layers = ['orchestrator', 'kernel', 'resources', 'agent-host'];
      for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 1024, height: 768 }, { width: 375, height: 812 }, { width: 360, height: 740 }]) {
        await page.setViewportSize(size);
        await page.goto(target.url, { waitUntil: 'networkidle' });
        await page.evaluate(() => document.fonts.ready);
        const host = page.locator('#scene [data-layer="agent-host"]');
        await expect(host).toContainText('Claude Code');
        await expect(host).toContainText('Codex');
        const frame = await page.locator('.hero-band').boundingBox();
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
        // The agent host plate's text: each line has its own row on the plate, and after the
        // stack's foreshortening the rows are still a clear line apart on screen.
        const lines = await page.evaluate(() => [...document.querySelectorAll('#scene [data-layer="agent-host"] .label > *')].map((line) => {
          const rect = line.getBoundingClientRect();
          // Which way the text runs on screen, from the first character to the last.
          const text = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
          const nodes = []; while (text.nextNode()) nodes.push(text.currentNode);
          const charAt = (node, offset) => { const range = document.createRange(); range.setStart(node, offset); range.setEnd(node, offset + 1); const box = range.getBoundingClientRect(); return [box.x + box.width / 2, box.y + box.height / 2]; };
          const first = charAt(nodes[0], 0); const last = charAt(nodes.at(-1), nodes.at(-1).length - 1);
          const run = Math.hypot(last[0] - first[0], last[1] - first[1]);
          return {
            along: [(last[0] - first[0]) / run, (last[1] - first[1]) / run],
            text: line.textContent.trim(), top: line.offsetTop, bottom: line.offsetTop + line.offsetHeight,
            x: rect.x + rect.width / 2, y: rect.y + rect.height / 2, size: parseFloat(getComputedStyle(line).fontSize),
            clipped: line.scrollWidth > line.clientWidth || line.offsetLeft + line.offsetWidth > line.offsetParent.clientWidth,
          };
        }));
        expect(lines.length, `agent host plate lines at ${size.width}px`).toBeGreaterThanOrEqual(2);
        expect(lines.map((line) => line.text).join(' '), `agent host plate at ${size.width}px`).toContain('Agent host');
        for (const [i, line] of lines.entries()) {
          expect(line.clipped, `"${line.text}" is clipped at ${size.width}px`).toBe(false);
          if (i === 0) continue;
          const above = lines[i - 1];
          expect(line.top, `"${line.text}" overlaps "${above.text}" on the plate at ${size.width}px`).toBeGreaterThanOrEqual(above.bottom - 1); // whole-pixel rounding
          // Distance between the two rows measured square to the text, as the eye reads it.
          const pitch = Math.abs(line.along[0] * (line.y - above.y) - line.along[1] * (line.x - above.x));
          expect(pitch / line.size, `"${line.text}" crowds "${above.text}" on screen at ${size.width}px (pitch ${pitch.toFixed(1)}px, type ${line.size.toFixed(1)}px)`).toBeGreaterThanOrEqual(0.9);
        }
        // Stacked top to bottom on screen in layer order.
        const centres = boxes.map((box) => box.y + box.height / 2);
        expect([...centres].sort((a, b) => a - b), `layer order at ${size.width}px`).toEqual(centres);
        // The agent host is the base: it reaches lower than the resource plates that sit on it,
        // and it is the wider plate.
        const [resources, base] = boxes.slice(-2);
        expect(base.y + base.height, `agent host is not the lowest layer at ${size.width}px`).toBeGreaterThan(resources.y + resources.height);
        expect(base.width, `agent host is not a wider base plate at ${size.width}px`).toBeGreaterThan(resources.width);
        // Nothing still hangs the agent host above the Orchestrator.
        await expect(page.locator('#scene .tether')).toHaveCount(0);
        expect(await overflow(page), `overflow at ${size.width}px`).toBe(0);
      }
    });

    test('the depth gauge runs Application, Kernel, Resources, Agent host and tracks the page', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(target.url, { waitUntil: 'networkidle' });
      const links = page.locator('.gauge a');
      await expect(links).toHaveText(['Application', 'Kernel', 'Resources', 'Agent host']);
      const current = page.locator('.gauge a[aria-current="true"]');
      await expect(current).toHaveText('Application');
      // Top to bottom on screen in the same order.
      const tops = await links.evaluateAll((all) => all.map((link) => link.getBoundingClientRect().top));
      expect([...tops].sort((a, b) => a - b)).toEqual(tops);
      for (const name of ['Kernel', 'Resources', 'Agent host']) {
        const id = (await links.filter({ hasText: name }).getAttribute('href')).slice(1);
        await page.evaluate((target) => { const el = document.getElementById(target); window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - window.innerHeight / 2 + 40); }, id);
        await expect(current, `gauge after scrolling to #${id}`).toHaveText(name);
      }
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await expect(current).toHaveText('Agent host');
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
      for (let i = 0; i < count; i += 1) {
        if (await menu.isVisible()) {
          await menu.click();
          await expect(menu).toHaveAttribute('aria-expanded', 'true');
        }
        const href = await links.nth(i).getAttribute('href');
        await links.nth(i).click();
        await expect(page).toHaveURL(new RegExp(`${href}$`));
        await expect(page.locator(href)).toBeInViewport();
        // The sticky header must not cover the heading it navigated to.
        const header = await page.locator('.site-header').boundingBox();
        const heading = await page.locator(`${href} h2`).first().boundingBox();
        expect(heading.y).toBeGreaterThanOrEqual(header.y + header.height - 1);
      }
      expect(problems).toEqual([]);
    });

    test('theme toggle switches, persists and follows the system by default', async ({ page }) => {
      await page.emulateMedia({ colorScheme: 'dark' });
      await page.goto(target.url);
      const html = page.locator('html');
      const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
      await expect(html).toHaveAttribute('data-theme', 'dark');
      const dark = await background();
      await page.locator('#theme-toggle').click();
      await expect(html).toHaveAttribute('data-theme', 'light');
      await expect.poll(background).not.toBe(dark);
      await page.reload();
      await expect(html).toHaveAttribute('data-theme', 'light');
      await page.locator('#theme-toggle').click();
      await expect(html).toHaveAttribute('data-theme', 'dark');
      await expect.poll(background).toBe(dark);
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
      await score(4);
      await expect(rung).toHaveText('Sonnet High'); // average 4.0 is at most 4.5: up one rung
      await score(5, 4);
      await score(4, 1);
      await expect(rung).toHaveText('Sonnet High'); // average 4.8, not five 5s: stay
      await score(5);
      await expect(rung).toHaveText('Haiku Max'); // five straight 5s: down one rung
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
