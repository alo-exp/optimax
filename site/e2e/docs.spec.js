// Docs and Help in a browser. The behaviour tests run on the fixture content
// (FIXTURE_TARGETS); the last test walks every real page of the built site.
import { expect, test } from '@playwright/test';

const targets = JSON.parse(process.env.SITE_TARGETS ?? '[]');
const fixtures = JSON.parse(process.env.FIXTURE_TARGETS ?? '[]');
if (targets.length === 0 || fixtures.length === 0) throw new Error('Run the browser tests with `npm run test:browser`.');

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
// Elements that stick out of the viewport, apart from what scrolls inside its own box.
const pastEdge = (page) => page.evaluate(() => [...document.querySelectorAll('body *')]
  .filter((el) => el.getBoundingClientRect().right > innerWidth + 1 && !el.closest('pre, .table-scroll, [hidden]') && getComputedStyle(el).position !== 'fixed' && el.getClientRects().length > 0)
  .map((el) => `${el.tagName.toLowerCase()}.${el.className}`));
const narrow = (page) => page.viewportSize().width < 900;

for (const target of fixtures) {
  test.describe(target.name, () => {
    const input = (page) => page.locator('#doc-search-input');
    const options = (page) => page.locator('#doc-search-list [role="option"]');

    test('the Docs and Help landings load cleanly, without overflow', async ({ page }) => {
      const problems = watch(page);
      for (const [section, title] of [['docs', 'Fixture documentation'], ['help', 'Help']]) {
        await page.goto(`${target.url}${section}/`, { waitUntil: 'networkidle' });
        await expect(page.locator('h1')).toHaveText(title);
        await expect(page.locator('body')).toHaveCSS('background-color', LIGHT_BG);
        await expect(input(page)).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        expect(await page.evaluate(() => document.fonts.check('16px "Hanken Grotesk"'))).toBe(true);
        expect(await overflow(page), `${section} overflow`).toBe(0);
        expect(await pastEdge(page)).toEqual([]);
      }
      await expect(page.locator('.doc-index a').first()).toHaveText('Install Optimax');
      expect(problems).toEqual([]);
    });

    test('an article keeps a readable measure, and wide tables and code scroll inside their own box', async ({ page }) => {
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await page.goto(`${target.url}docs/controller/`, { waitUntil: 'networkidle' });
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        for (const width of [360, 375, 520, 768, 900, 1024, 1180, 1280, 1440]) {
          await page.setViewportSize({ width, height: 900 });
          expect(await overflow(page), `${theme} at ${width}px`).toBe(0);
          expect(await pastEdge(page), `${theme} at ${width}px`).toEqual([]);
        }
      }
      await page.setViewportSize({ width: 1440, height: 900 });
      const paragraph = await page.locator('.prose > p').first().boundingBox();
      expect(paragraph.width, 'line length').toBeLessThanOrEqual(720);
      await expect(page.locator('.doc-toc')).toBeVisible();
      await expect(page.locator('.doc-toc a')).toHaveText(['How the ladder works', 'Scores & averages']);
      // The header does not cover a heading reached by its anchor.
      await page.locator('.doc-toc a').nth(1).click();
      await expect(page).toHaveURL(/#scores--averages$/);
      const header = await page.locator('.site-header').boundingBox();
      await expect.poll(async () => (await page.locator('#scores--averages').boundingBox()).y).toBeGreaterThanOrEqual(header.y + header.height - 1);
      await page.setViewportSize({ width: 1100, height: 900 });
      await expect(page.locator('.doc-toc')).toBeHidden();
      // Raw markup from the Markdown is text on the page, not an element.
      await expect(page.locator('.prose')).toContainText('<script>alert(1)</script>');
      expect(await page.locator('.prose script, .prose b').count()).toBe(0);
    });

    test('"/" focuses search; a misspelled query reaches the page with the keyboard alone', async ({ page }) => {
      const problems = watch(page);
      await page.goto(`${target.url}docs/`, { waitUntil: 'networkidle' });
      await expect(input(page)).toHaveAttribute('role', 'combobox');
      await expect(input(page)).toHaveAttribute('aria-expanded', 'false');
      await page.keyboard.press('/');
      await expect(input(page)).toBeFocused();
      await expect(input(page)).toHaveValue('');
      await page.keyboard.type('contoller');
      await expect(input(page)).toHaveAttribute('aria-expanded', 'true');
      await expect(options(page).first()).toContainText('The controller');
      await expect(options(page).first()).toContainText('Docs · Architecture');
      await expect(page.locator('#doc-search-status')).toHaveText(/^\d+ results?$/);
      expect(await overflow(page)).toBe(0);
      expect(await pastEdge(page)).toEqual([]);
      await page.keyboard.press('ArrowDown');
      await expect(input(page)).toHaveAttribute('aria-activedescendant', 'doc-search-option-0');
      await expect(options(page).first()).toHaveAttribute('aria-selected', 'true');
      await page.keyboard.press('ArrowDown');
      await expect(input(page)).toHaveAttribute('aria-activedescendant', 'doc-search-option-1');
      await page.keyboard.press('ArrowUp');
      await expect(input(page)).toHaveAttribute('aria-activedescendant', 'doc-search-option-0');
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(`${target.url}docs/controller/`);
      await expect(page.locator('h1')).toHaveText('The controller');
      expect(problems).toEqual([]);
    });

    test('a heading match opens the page at that heading, with the matched words marked', async ({ page }) => {
      await page.goto(`${target.url}help/`);
      await input(page).fill('coddex');
      await expect(options(page).first()).toContainText('Install Optimax');
      await expect(options(page).first().locator('.doc-hit-heading')).toHaveText('Codex');
      await expect(options(page).first().locator('mark').first()).toHaveText(/codex/i);
      await page.keyboard.press('Enter'); // no option chosen: Enter opens the first
      await expect(page).toHaveURL(`${target.url}help/install/#codex`);
      await expect(page.locator('#codex')).toBeInViewport();
    });

    test('a typo in a word that is still being typed finds the page', async ({ page }) => {
      await page.goto(`${target.url}help/`);
      for (const query of ['troublsh', 'troublshoot']) {
        await input(page).fill(query);
        await expect(options(page).first().locator('.doc-hit-title')).toHaveText('Troubleshooting');
        await expect(options(page).first().locator('.doc-hit-title mark')).toHaveText('Troubleshooting');
        await expect(page.locator('#doc-search-status')).toHaveText(/^\d+ results?$/);
      }
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(`${target.url}help/troubleshooting/`);
    });

    test('Escape closes the results, and they never run page text as markup', async ({ page }) => {
      await page.goto(`${target.url}docs/`);
      await input(page).fill('ladder');
      await expect(page.locator('#doc-search-panel')).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.locator('#doc-search-panel')).toBeHidden();
      await expect(input(page)).toHaveAttribute('aria-expanded', 'false');
      await expect(input(page)).toBeFocused();
      await input(page).fill('<img src=x onerror=alert(1)> script');
      await expect(page.locator('#doc-search-panel')).toBeVisible();
      expect(await page.locator('#doc-search-panel img, #doc-search-panel script').count()).toBe(0);
    });

    test('when nothing matches, search offers the other section and carries the query over', async ({ page }) => {
      const problems = watch(page);
      await page.goto(`${target.url}docs/`);
      await input(page).fill('marketplace');
      await expect(page.locator('#doc-search-status')).toContainText('No results in Docs');
      await expect(options(page)).toHaveCount(1);
      await expect(options(page).first()).toContainText('Search Help for “marketplace”');
      await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(`${target.url}help/?q=marketplace`);
      await expect(input(page)).toHaveValue('marketplace');
      await expect(options(page).first()).toContainText('Install Optimax');
      expect(problems).toEqual([]);
    });

    test('the sidebar navigates the section and marks the current page', async ({ page }) => {
      await page.goto(`${target.url}help/`);
      const nav = page.locator('#doc-nav');
      const toggle = page.locator('#doc-menu-toggle');
      const link = nav.getByRole('link', { name: 'Troubleshooting' });
      if (narrow(page)) {
        await expect(toggle).toBeVisible();
        await expect(toggle).toHaveAttribute('aria-expanded', 'false');
        await expect(link).toBeHidden();
        await toggle.click();
        await expect(toggle).toHaveAttribute('aria-expanded', 'true');
      } else {
        await expect(toggle).toBeHidden();
      }
      await expect(nav.locator('.doc-group')).toHaveText(['Getting started', 'Fixing problems']);
      await link.click();
      await expect(page).toHaveURL(`${target.url}help/troubleshooting/`);
      await expect(page.locator('h1')).toHaveText('Troubleshooting');
      await expect(page.locator('#doc-nav [aria-current="page"]')).toHaveText('Troubleshooting');
      // Previous and next follow the sidebar order.
      await page.locator('.doc-pager a.prev').click();
      await expect(page).toHaveURL(`${target.url}help/turn-on/`);
      await page.locator('.doc-pager a.next').click();
      await expect(page).toHaveURL(`${target.url}help/troubleshooting/`);
      // A link inside the article that crosses to the other section.
      await page.locator('.prose a', { hasText: 'controller' }).click();
      await expect(page).toHaveURL(`${target.url}docs/controller/#how-the-ladder-works`);
    });

    test('the header reaches the homepage sections, Docs and Help from a nested page', async ({ page }) => {
      await page.goto(`${target.url}docs/research/routing-study/`);
      const menu = page.locator('#menu-toggle');
      const open = async () => { if (await menu.isVisible()) await menu.click(); };
      await open();
      await expect(page.locator('#site-nav a[aria-current]')).toHaveText('Docs');
      await page.locator('#site-nav a', { hasText: 'Help' }).click();
      await expect(page).toHaveURL(`${target.url}help/`);
      await open();
      await page.locator('#site-nav a', { hasText: 'Routing' }).click();
      await expect(page).toHaveURL(`${target.url}#routing`);
      await expect(page.locator('#routing')).toBeInViewport();
      await open();
      await page.locator('#site-nav a', { hasText: 'Docs' }).click();
      await expect(page).toHaveURL(`${target.url}docs/`);
      await page.locator('.site-header .brand').click();
      await expect(page).toHaveURL(target.url);
    });

    test('the theme toggle works on a docs page and the choice follows to the homepage', async ({ page }) => {
      await page.emulateMedia({ colorScheme: 'dark' });
      await page.goto(`${target.url}docs/controller/`);
      const html = page.locator('html');
      const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
      await expect(html).toHaveAttribute('data-theme', 'light');
      expect(await background()).toBe(LIGHT_BG);
      await page.locator('#theme-toggle').click();
      await expect(html).toHaveAttribute('data-theme', 'dark');
      await expect.poll(background).toBe(DARK_BG);
      expect(await page.evaluate(() => localStorage.getItem('optimax-theme'))).toBe('dark');
      await page.reload();
      await expect(html).toHaveAttribute('data-theme', 'dark');
      expect(await background()).toBe(DARK_BG);
      await page.goto(target.url);
      await expect(html).toHaveAttribute('data-theme', 'dark');
      await page.locator('#theme-toggle').click();
      await page.goto(`${target.url}help/install/`);
      await expect(html).toHaveAttribute('data-theme', 'light');
    });

    test('a code block copies to the clipboard', async ({ page, context }) => {
      await context.grantPermissions(['clipboard-read', 'clipboard-write']);
      await page.goto(`${target.url}docs/controller/`);
      const button = page.locator('.codeblock .copy');
      await button.click();
      await expect(button).toContainText('Copied');
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('<div class="x">SECRETCODETOKEN</div>');
    });

    test('without JavaScript the sidebar still navigates and the page is light', async ({ browser }) => {
      const context = await browser.newContext({ javaScriptEnabled: false, colorScheme: 'dark' });
      const page = await context.newPage();
      try {
        await page.goto(`${target.url}docs/`);
        await expect(page.locator('body')).toHaveCSS('background-color', LIGHT_BG);
        await expect(page.locator('#doc-search')).toBeHidden(); // search needs the script, so it is not offered
        await expect(page.locator('#doc-menu-toggle')).toBeHidden();
        await page.locator('#doc-nav').getByRole('link', { name: 'The controller' }).click();
        await expect(page).toHaveURL(`${target.url}docs/controller/`);
        await expect(page.locator('h1')).toHaveText('The controller');
      } finally {
        await context.close();
      }
    });

    test('a missing page below Docs returns the styled 404 page, which leads back', async ({ page }) => {
      const problems = watch(page, { allow404: true });
      const response = await page.goto(`${target.url}docs/no/such/page/`, { waitUntil: 'networkidle' });
      expect(response.status()).toBe(404);
      const styled = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
      expect(styled, 'stylesheet did not load').not.toBe('');
      expect(await overflow(page)).toBe(0);
      await page.getByRole('link', { name: 'Read the Docs' }).click();
      await expect(page).toHaveURL(`${target.url}docs/`);
      await expect(page.locator('h1')).toHaveText('Fixture documentation');
      expect(problems).toEqual([]);
    });
  });
}

for (const target of targets) {
  test.describe(`${target.name}: published content`, () => {
    test('the homepage header and footer link to Docs and Help', async ({ page }) => {
      await page.goto(target.url);
      if (await page.locator('#menu-toggle').isVisible()) await page.locator('#menu-toggle').click();
      await page.locator('#site-nav a', { hasText: 'Docs' }).click();
      await expect(page).toHaveURL(`${target.url}docs/`);
      await page.goto(target.url);
      await page.locator('.foot a', { hasText: 'Help' }).click();
      await expect(page).toHaveURL(`${target.url}help/`);
    });

    test('every Docs and Help page loads cleanly, without overflow, and is in the search index', async ({ page }) => {
      test.setTimeout(240_000);
      const problems = watch(page);
      for (const section of ['docs', 'help']) {
        await page.goto(`${target.url}${section}/`, { waitUntil: 'networkidle' });
        const links = await page.locator('#doc-nav a').evaluateAll((all) => all.map((a) => a.href));
        expect(links.length).toBeGreaterThanOrEqual(1);
        const indexed = await page.evaluate(() => window.OPTIMAX_SEARCH_INDEX.pages.map((p) => new URL(p.url, document.querySelector('#doc-search').dataset.root.replace(/^/, location.origin)).href));
        expect(indexed.sort()).toEqual([...links].sort());
        for (const link of links) {
          await page.goto(link, { waitUntil: 'load' });
          await expect(page.locator('h1')).toHaveCount(1);
          expect(await overflow(page), `${link} overflow`).toBe(0);
          expect(await pastEdge(page), `${link} past the edge`).toEqual([]);
        }
      }
      expect(problems).toEqual([]);
    });
  });
}
