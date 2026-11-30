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
      expect(await page.evaluate(() => document.fonts.check('16px "IBM Plex Sans"'))).toBe(true);
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      expect(await overflow(page)).toBe(0);
      await page.setViewportSize({ width: 360, height: 740 });
      expect(await overflow(page), 'overflow at 360px').toBe(0);
      expect(problems).toEqual([]);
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
      const styled = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--paper').trim());
      expect(styled, 'stylesheet did not load').not.toBe('');
      expect(await overflow(page)).toBe(0);
      await page.locator('a[data-home]').click();
      await expect(page).toHaveURL(target.url);
      await expect(page.locator('#install')).toBeAttached();
      expect(problems).toEqual([]);
    });
  });
}
