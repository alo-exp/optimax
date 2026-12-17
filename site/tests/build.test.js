import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, statSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { before, describe, test } from 'node:test';
import { promisify } from 'node:util';
import { buildCli, canonical, elementsText, fontAxes, isContentPage, isSearchIndex, listFiles, meta, read, repoDir, servedAt, siteDir, tags, textOf } from './helpers.js';

const TARGETS = [
  { name: 'project path, no trailing slash', siteUrl: 'https://alo-exp.github.io/optimax', root: 'https://alo-exp.github.io/optimax/' },
  { name: 'custom domain root', siteUrl: 'https://optimax.alolabs.dev/', root: 'https://optimax.alolabs.dev/' },
];
const ALLOWED_EXTENSIONS = new Set(['.html', '.css', '.js', '.svg', '.png', '.woff2', '.txt', '.xml']);
const ALLOWED_EXTERNAL_HOSTS = new Set(['github.com', 'alolabs.dev']);
const INSTALL_COMMANDS = [
  '/plugin marketplace add alo-labs/agent-plugins',
  '/plugin install optimax@alo-labs',
  '/optimax:optimax on',
  'codex plugin marketplace add alo-labs/agent-plugins',
  'codex plugin add optimax@alo-labs-codex',
  '$optimax on',
];

test('cloud Help explains the source recorded for a Codex startup environment default', async () => {
  const cloud = await readFile(path.join(siteDir, 'content/help/cloud-and-projects.md'), 'utf8');
  assert.match(cloud, /On Codex[^\n]+hook identifies `OPTIMAX_DEFAULT`[^\n]+records `source: "explicit"`/);
  assert.match(cloud, /Run the printed `on` command without adding `--source`/);
});

test('LeanCTX shell troubleshooting names the tool and requires approval for wiring', async () => {
  const help = await readFile(path.join(siteDir, 'content/help/troubleshooting.md'), 'utf8');
  const row = help.split('\n').find((line) => line.startsWith('| `leanctx-no-shell`'));
  assert.match(row, /After reviewing the plan and approving the change, run `wire --tools leanctx --yes --opt-in repair_tool_config`/);
  assert.doesNotMatch(row, /`repair`/);
});

for (const target of TARGETS) {
  describe(`build for ${target.name}`, () => {
    let dist; let files; let index; let notFound; let pages;
    before(async () => {
      dist = await buildCli(target.siteUrl);
      files = await listFiles(dist);
      index = await read(dist, 'index.html');
      notFound = files.includes('404.html') ? await read(dist, '404.html') : '';
      // Every HTML page in the build: the homepage, the 404 page and each Docs and Help page.
      pages = await Promise.all(files.filter((f) => f.endsWith('.html')).map(async (file) => ({ file, html: await read(dist, file), at: servedAt(file, target.root) })));
    });

    test('emits the deployable file set', () => {
      for (const file of ['index.html', '404.html', 'favicon.svg', 'robots.txt', 'sitemap.xml']) {
        assert.ok(files.includes(file), `missing ${file}`);
      }
    });

    test('contains only allowlisted public file types', () => {
      for (const file of files) {
        assert.ok(ALLOWED_EXTENSIONS.has(path.extname(file)), `unexpected file in dist: ${file}`);
        assert.doesNotMatch(file, /node_modules|package(-lock)?\.json|\.map$|\.md$/);
      }
    });

    test('stylesheet and script names carry their content hash', async () => {
      for (const ext of ['css', 'js']) {
        const hashed = files.filter((f) => new RegExp(`^assets/site\\.[0-9a-f]{10}\\.${ext}$`).test(f));
        assert.equal(hashed.length, 1, `expected one hashed .${ext}, got ${hashed}`);
        const digest = createHash('sha256').update(await readFile(path.join(dist, hashed[0]))).digest('hex');
        assert.ok(hashed[0].includes(digest.slice(0, 10)), `${hashed[0]} does not match its content`);
        assert.ok(index.includes(hashed[0]), `index.html does not load ${hashed[0]}`);
      }
    });

    test('every reference resolves to a file under the base path, or is an allowed external link', async () => {
      // Pages serves 404.html at any depth, so servedAt() checks its references from a deep URL.
      assert.ok(pages.length >= 4, 'expected the homepage, the 404 page and the Docs and Help landings');
      const refs = [];
      for (const page of pages) {
        for (const { tag, attrs } of tags(page.html)) {
          for (const key of ['href', 'src']) {
            if (attrs[key] === undefined) continue;
            const identity = tag === 'link' && attrs.rel === 'canonical';
            refs.push({ from: page.file, at: page.at, tag, value: attrs[key], rel: attrs.rel ?? '', link: tag === 'a' || identity });
          }
        }
      }
      for (const css of files.filter((f) => f.endsWith('.css'))) {
        const source = await read(dist, css);
        assert.doesNotMatch(source, /@import/);
        for (const m of source.matchAll(/url\(\s*['"]?([^'")]+)['"]?\s*\)/g)) {
          if (m[1].startsWith('data:')) continue;
          refs.push({ from: css, at: target.root + css, tag: 'css', value: m[1], link: false });
        }
      }
      assert.ok(refs.length > 10, 'expected the site to reference its assets and links');
      for (const ref of refs) {
        if (ref.value.startsWith('#')) continue;
        const url = new URL(ref.value, ref.at);
        const where = `${ref.from}: <${ref.tag}> ${ref.value}`;
        if (!url.href.startsWith(target.root)) {
          assert.ok(ref.link, `${where} loads a resource from outside the site`);
          assert.equal(url.protocol, 'https:', where);
          // Docs and Help pages may cite any https source in a text link, opened without an opener.
          if (isContentPage(ref.from) && !ALLOWED_EXTERNAL_HOSTS.has(url.hostname)) assert.match(ref.rel, /\bnoopener\b/, `${where} lacks rel="noopener"`);
          else assert.ok(ALLOWED_EXTERNAL_HOSTS.has(url.hostname), `${where} is not an allowed external link`);
          continue;
        }
        let local = decodeURIComponent(url.pathname.slice(new URL(target.root).pathname.length)) || 'index.html';
        if (local.endsWith('/')) local += 'index.html';
        assert.ok(existsSync(path.join(dist, local)), `${where} points at missing ${local}`);
        if (url.hash && local.endsWith('.html')) {
          const ids = tags(await read(dist, local)).map((t) => t.attrs.id);
          assert.ok(ids.includes(decodeURIComponent(url.hash.slice(1))), `${where} points at a missing anchor in ${local}`);
        }
      }
    });

    test('every link to a file or folder of this repository on GitHub names one that exists', async () => {
      // Pages link repository sources by their GitHub blob or tree URL. Each must name a path in this checkout, in the
      // right form, and a Markdown anchor must name a heading in that file (GitHub's slug rules, simplified).
      const base = 'https://github.com/alo-exp/optimax/';
      const slug = (heading) => heading.trim().toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s/g, '-');
      const linked = [];
      for (const page of pages) {
        for (const { tag, attrs } of tags(page.html)) {
          if (tag !== 'a' || !attrs.href?.startsWith(base)) continue;
          const match = attrs.href.slice(base.length).match(/^(blob|tree)\/main\/([^#]*)(?:#(.*))?$/);
          if (!match) continue; // issues, releases and the Actions page are not checked against the tree
          linked.push({ from: page.file, href: attrs.href, form: match[1], rel: decodeURIComponent(match[2]),
            anchor: match[3] === undefined ? '' : decodeURIComponent(match[3]) });
        }
      }
      assert.ok(linked.length > 10, 'expected the pages to link repository sources');
      const broken = [];
      for (const link of linked) {
        const where = `${link.from}: ${link.href}`;
        const target = path.join(repoDir, link.rel);
        if (link.rel === '' || !existsSync(target)) {
          broken.push(`${where} names a path that is not in the repository`);
          continue;
        }
        if (statSync(target).isDirectory() !== (link.form === 'tree')) broken.push(`${where} uses the wrong blob or tree form`);
        if (link.anchor && link.rel.endsWith('.md')) {
          const headings = (await readFile(target, 'utf8')).split('\n').filter((l) => /^#{1,6}\s/.test(l))
            .map((l) => slug(l.replace(/^#+\s+/, '')));
          if (!headings.includes(link.anchor)) broken.push(`${where} names an anchor that is not a heading in ${link.rel}`);
        }
      }
      assert.deepEqual(broken, [], 'repository links that do not resolve');
    });

    test('makes no external runtime requests', async () => {
      for (const { html } of pages) {
        for (const { tag, attrs } of tags(html)) {
          const loads = (tag === 'link' && attrs.rel !== 'canonical') || ['script', 'img', 'source', 'iframe', 'use'].includes(tag);
          const value = attrs.src ?? attrs.href ?? '';
          if (loads) assert.doesNotMatch(value, /^(https?:)?\/\//, `<${tag}> loads ${value}`);
        }
      }
      for (const file of files.filter((f) => /\.(css|js)$/.test(f))) {
        const source = await read(dist, file);
        assert.doesNotMatch(source, /https?:\/\/|fetch\(|XMLHttpRequest|sendBeacon|import\(/, `${file} can reach the network`);
      }
      for (const { html } of pages) {
        for (const inline of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)) {
          assert.doesNotMatch(inline[1], /https?:\/\/|fetch\(|import\(/);
        }
      }
    });

    test('canonical, Open Graph, sitemap and robots are absolute for this base', async () => {
      assert.equal(canonical(index), target.root);
      assert.equal(meta(index, 'og:url'), target.root);
      const image = meta(index, 'og:image');
      assert.ok(image?.startsWith(target.root), `og:image ${image}`);
      assert.ok(files.includes(image.slice(target.root.length)), 'og:image file is missing');
      const sitemap = await read(dist, 'sitemap.xml');
      assert.match(sitemap, new RegExp(`<loc>${target.root.replaceAll('.', '\\.')}</loc>`));
      for (const page of pages.filter((p) => isContentPage(p.file))) {
        assert.ok(sitemap.includes(`<loc>${page.at}</loc>`), `sitemap.xml does not list ${page.at}`);
        assert.equal(canonical(page.html), page.at, `${page.file} canonical`);
        assert.equal(meta(page.html, 'og:url'), page.at, `${page.file} og:url`);
      }
      assert.match(await read(dist, 'robots.txt'), new RegExp(`^Sitemap: ${target.root.replaceAll('.', '\\.')}sitemap\\.xml$`, 'm'));
      assert.match(notFound, /<meta name="robots" content="noindex">/);
    });

    test('shows the version from the plugin manifest', async () => {
      const { version } = JSON.parse(await readFile(path.join(repoDir, '.claude-plugin/plugin.json'), 'utf8'));
      const shown = [...index.matchAll(/data-version="([^"]*)">([^<]*)</g)];
      assert.ok(shown.length >= 1, 'no element displays the version');
      for (const [, attr, text] of shown) {
        assert.equal(attr, version);
        assert.ok(text.includes(version), `displayed "${text}" lacks ${version}`);
      }
      assert.doesNotMatch(index, /\{\{|\}\}/, 'unfilled template placeholder');
      assert.doesNotMatch(notFound, /\{\{\w+\}\}/, 'unfilled template placeholder in 404.html');
      for (const page of pages.filter((p) => isContentPage(p.file))) {
        // Page text may quote braces, so only the layout's own {{name}} placeholders are checked.
        assert.doesNotMatch(page.html.replace(/<main\b[\s\S]*?<\/main>/, ''), /\{\{\w+\}\}/, `unfilled template placeholder in ${page.file}`);
        assert.match(page.html, new RegExp(`data-version="${version.replaceAll('.', '\\.')}">v`), `${page.file} does not show the version`);
      }
    });

    test('install commands are present and match the repository documentation', async () => {
      const docs = (await readFile(path.join(repoDir, 'README.md'), 'utf8')) + (await readFile(path.join(repoDir, 'INSTALL.md'), 'utf8'));
      const page = textOf(index);
      const copyable = tags(index).filter((t) => t.attrs['data-copy'] !== undefined).map((t) => t.attrs['data-copy']);
      for (const command of INSTALL_COMMANDS) {
        assert.ok(docs.includes(command), `documentation no longer contains: ${command}`);
        assert.ok(page.includes(command), `page is missing: ${command}`);
        assert.ok(copyable.includes(command), `no copy button for: ${command}`);
      }
    });

    test('credits Ālo Labs only, never a personal name', async () => {
      for (const { file, html } of pages) {
        assert.doesNotMatch(html, /shafqat/i, `${file} names an individual`);
      }
      for (const file of files.filter(isSearchIndex)) assert.doesNotMatch(await read(dist, file), /shafqat/i, `${file} names an individual`);
      const page = textOf(index);
      assert.match(page, /By\s+Ālo Labs(?!\w)/, 'index.html no longer credits Ālo Labs');
      assert.match(page, /MIT licensed/, 'index.html no longer states the licence');
      const credit = tags(index).filter((t) => t.tag === 'a' && t.attrs.href === 'https://alolabs.dev');
      assert.ok(credit.length >= 1, 'Ālo Labs credit does not link to https://alolabs.dev');
    });

    test('every internal anchor resolves to a unique id', () => {
      for (const { file, html } of pages) {
        const ids = tags(html).map((t) => t.attrs.id).filter(Boolean);
        assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), [], `duplicate id in ${file}`);
        const anchors = tags(html).map((t) => t.attrs.href).filter((h) => h?.startsWith('#'));
        for (const href of anchors) assert.ok(ids.includes(decodeURIComponent(href.slice(1))), `${file}: ${href} has no target`);
        for (const { attrs } of tags(html)) {
          for (const key of ['aria-controls', 'aria-labelledby', 'aria-describedby']) {
            for (const id of (attrs[key] ?? '').split(/\s+/).filter(Boolean)) assert.ok(ids.includes(id), `${file}: ${key}="${id}" has no target`);
          }
        }
      }
      assert.ok(tags(index).filter((t) => t.attrs.href?.startsWith('#')).length >= 5, 'expected in-page navigation');
    });

    test('the layer diagrams show the agent host as the base layer', () => {
      const hosts = elementsText(index, 'data-layer', 'agent-host');
      assert.ok(hosts.length >= 2, 'expected the agent host in the hero stack and in the side view');
      for (const text of hosts) {
        assert.match(text, /Claude Code/, `agent host layer does not name Claude Code: "${text}"`);
        assert.match(text, /Codex/, `agent host layer does not name Codex: "${text}"`);
      }
      for (const layer of ['orchestrator', 'kernel', 'resources']) {
        assert.ok(elementsText(index, 'data-layer', layer).length >= 1, `no element marked data-layer="${layer}"`);
      }
      // Top to bottom, wherever the page lists all four layers: the agent host is the last one.
      const layers = ['orchestrator', 'kernel', 'resources', 'agent-host'];
      const side = index.slice(index.indexOf('id="side"'));
      const order = layers.map((layer) => side.lastIndexOf(`data-layer="${layer}"`));
      assert.ok(order.every((at) => at > -1), `side view is missing a layer: ${order}`);
      assert.deepEqual([...order].sort((a, b) => a - b), order, 'side view layers are out of order: the agent host belongs at the bottom');

      // The diagram's description names the layers in the same order, the agent host at the base.
      const label = tags(index).find((t) => t.attrs.id === 'scene')?.attrs['aria-label'] ?? '';
      const named = [/Orchestrator/, /Optimax, the exokernel/, /Resources/, /agent host/i].map((re) => label.search(re));
      assert.ok(named.every((at) => at > -1), `scene description is missing a layer: ${named}`);
      assert.deepEqual([...named].sort((a, b) => a - b), named, 'scene description lists the layers out of order');
      assert.match(label, /At the base, the agent host/, 'scene description does not put the agent host at the base');
      assert.doesNotMatch(index, /On top, the agent host|agent host above|bottom layer: what the kernel manages/i, 'copy still describes the old layer order');
      // In the hero diagram itself the four layers come in the same order.
      const scene = index.slice(index.indexOf('id="scene"'), index.indexOf('id="side"'));
      const drawn = layers.map((layer) => scene.indexOf(`data-layer="${layer}"`));
      assert.ok(drawn.every((at) => at > -1), `hero diagram is missing a layer: ${drawn}`);
      assert.deepEqual([...drawn].sort((a, b) => a - b), drawn, 'hero diagram layers are out of order');
    });

    test('the headline highlights "exokernel", the lead keeps your model in charge, and the hyphenated spelling appears nowhere', async () => {
      const h1 = index.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/)?.[1] ?? '';
      assert.match(h1, /<span class="hl">exokernel<\/span>/, `h1 does not highlight exokernel: ${h1}`);
      assert.equal(textOf(h1).trim(), 'A cost-optimizing exokernel for Claude and Codex');
      assert.match(await read(dist, 'index.html'), /<title>Optimax: a cost-optimizing exokernel for Claude and Codex<\/title>/);
      assert.equal(meta(index, 'og:title'), 'Optimax: a cost-optimizing exokernel for Claude and Codex');
      assert.match(meta(index, 'og:image:alt') ?? '', /^Optimax, a cost-optimizing exokernel for Claude and Codex\./);
      // The subline says what that means for the reader: their model stays in charge, routing does the rest.
      const lead = textOf(index.match(/<section class="hero"[\s\S]*?<p class="lead[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? '');
      assert.match(lead, /^\s*Keep the model you chose in charge\./, `hero lead does not open with the model in charge: ${lead}`);
      assert.match(lead, /lightest model and effort that scores well on your own/, `hero lead does not name the routing: ${lead}`);
      const hyphenated = new RegExp(['exo', '-kernel'].join(''), 'i');
      for (const file of files.filter((f) => /\.(html|css|js|txt|xml|svg)$/.test(f))) {
        assert.doesNotMatch(await read(dist, file), hyphenated, `${file} spells it with a hyphen`);
      }
    });

    test('fonts are self-hosted Hanken Grotesk and Geist Mono, with their licences', async () => {
      for (const file of files.filter((f) => /\.(html|css|js|txt|xml|svg)$/.test(f))) {
        const source = await read(dist, file);
        assert.doesNotMatch(source, /fonts\.googleapis\.com|fonts\.gstatic\.com/, `${file} refers to Google Fonts`);
        // Docs and Help prose may use the word "recursive"; the hand-built site may not name a retired font.
        if (!file.startsWith('assets/fonts/') && !isContentPage(file) && !isSearchIndex(file)) assert.doesNotMatch(source, /Plex|Literata|Recursive/i, `${file} still names a retired font`);
      }
      assert.deepEqual(files.filter((f) => /plex|literata|recursive/i.test(f)), [], 'retired font files are still shipped');
      const css = await read(dist, files.find((f) => /^assets\/site\.[0-9a-f]{10}\.css$/.test(f)));
      const faces = [...css.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((m) => ({
        family: m[1].match(/font-family:\s*"([^"]+)"/)?.[1],
        file: m[1].match(/url\(\s*['"]?fonts\/([^'")]+\.woff2)/)?.[1],
        display: m[1].match(/font-display:\s*(\w+)/)?.[1],
      }));
      const shipped = files.filter((f) => f.endsWith('.woff2')).map((f) => f.slice('assets/fonts/'.length)).sort();
      assert.deepEqual(faces.map((f) => f.file).sort(), shipped, 'every shipped font is declared, and every declared font is shipped');
      assert.deepEqual([...new Set(faces.map((f) => f.family))].sort(), ['Geist Mono', 'Hanken Grotesk']);
      // The page sets weights 400 to 600; both families ship as one variable file per subset.
      for (const face of faces) {
        const axes = await fontAxes(path.join(dist, 'assets/fonts', face.file));
        assert.ok(axes.wght && axes.wght[0] <= 400 && axes.wght[1] >= 600, `${face.file} lacks wght 400..600: ${JSON.stringify(axes)}`);
        assert.equal(face.display, 'swap', `${face.file} blocks text while loading`);
        assert.match(face.file, /-latin(-ext)?-/, `${face.file} is not a latin subset`);
      }
      // The Ā in Ālo Labs is outside basic latin, so the text face needs its latin-ext file.
      assert.ok(faces.some((f) => f.family === 'Hanken Grotesk' && /-latin-ext-/.test(f.file)), 'no latin-ext Hanken Grotesk for the Ā in Ālo Labs');
      for (const family of ['hanken-grotesk', 'geist-mono']) {
        const licence = await read(dist, `assets/fonts/LICENSE-${family}.txt`).catch(() => '');
        assert.match(licence, /SIL Open Font License/i, `no OFL text for ${family}`);
      }
      const preloads = tags(index).filter((t) => t.tag === 'link' && t.attrs.rel === 'preload').map((t) => t.attrs.href);
      assert.ok(preloads.length >= 1 && preloads.every((href) => shipped.includes(href.replace('assets/fonts/', ''))), `preloads ${preloads}`);
    });

    test('the header keeps a section menu button wired to the navigation', () => {
      for (const { file, html } of pages.filter((p) => p.file !== '404.html')) {
        const all = tags(html);
        const toggle = all.find((t) => t.attrs.id === 'menu-toggle');
        assert.equal(toggle?.tag, 'button', file);
        assert.equal(toggle.attrs['aria-expanded'], 'false');
        assert.equal(toggle.attrs['aria-controls'], 'site-nav');
        assert.equal(all.find((t) => t.attrs.id === 'site-nav')?.tag, 'nav');
      }
    });

    test('the brand carries the alpha badge on every page, and its link name says so', () => {
      assert.ok(pages.some((p) => p.file === '404.html'), 'no 404 page in the build');
      for (const { file, html } of pages) {
        const brands = html.match(/<a class="brand"[\s\S]*?<\/a>/g) ?? [];
        assert.equal(brands.length, 1, `${file}: expected one brand link`);
        assert.deepEqual(elementsText(brands[0], 'class', 'badge-alpha'), ['Alpha'], `${file}: the brand has no alpha badge`);
        assert.match(brands[0], /<span>Optimax<\/span>\s*<span class="badge-alpha">/, `${file}: the badge does not follow the wordmark`);
        assert.match(tags(brands[0])[0].attrs['aria-label'], /Optimax alpha, home/i, `${file}: the brand link name does not say alpha`);
      }
    });

    test('the header links Docs and Help from every page, and the homepage sections from the other pages', () => {
      const base = new URL(target.root).pathname;
      const navLinks = (html) => {
        const nav = html.match(/<nav id="site-nav"[\s\S]*?<\/nav>/)?.[0] ?? '';
        return tags(nav).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
      };
      const home = navLinks(index);
      for (const href of ['#how', '#managers', '#routing', '#stack', '#sync', 'docs/', 'help/']) assert.ok(home.includes(href), `homepage nav lacks ${href}`);
      for (const page of pages.filter((p) => isContentPage(p.file))) {
        const links = navLinks(page.html);
        for (const href of ['#how', '#managers', '#routing', '#stack', '#sync', 'docs/', 'help/', '#install']) {
          assert.ok(links.includes(base + href), `${page.file} nav lacks ${base + href}`);
        }
        const section = page.file.split('/')[0];
        const current = tags(page.html.match(/<nav id="site-nav"[\s\S]*?<\/nav>/)[0]).filter((t) => t.attrs['aria-current']);
        assert.deepEqual(current.map((t) => t.attrs.href), [`${base}${section}/`], `${page.file} does not mark its section in the header`);
      }
      const lost = tags(notFound).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
      for (const href of [base, `${base}docs/`, `${base}help/`]) assert.ok(lost.includes(href), `404.html lacks a link to ${href}`);
    });

    test('the limits live in Help, not on the homepage or in the header', async () => {
      const base = new URL(target.root).pathname;
      // No limits section on the homepage, and nothing anywhere still points at one.
      assert.equal(tags(index).filter((t) => t.attrs.id === 'limits' || t.attrs.id === 'h-limits').length, 0, 'the homepage still has a limits section');
      assert.doesNotMatch(textOf(index), /Four limits Optimax cannot get past/);
      for (const { file, html } of pages) {
        const hrefs = tags(html).filter((t) => t.tag === 'a').map((t) => t.attrs.href ?? '');
        // A Docs or Help page may still link to its own "Limits" heading; only the homepage anchor is gone.
        const gone = file === 'index.html' ? ['#limits', `${base}#limits`] : [`${base}#limits`];
        assert.deepEqual(hrefs.filter((href) => gone.includes(href)), [], `${file} links to the removed homepage #limits section`);
      }
      // The Help page that replaces it: published, canonical, and reachable from the Help index.
      assert.ok(files.includes('help/limits/index.html'), 'missing help/limits/index.html');
      const limits = await read(dist, 'help/limits/index.html');
      assert.equal(canonical(limits), `${target.root}help/limits/`);
      const body = textOf(limits.match(/<main\b[\s\S]*?<\/main>/)?.[0] ?? '');
      for (const phrase of [/cannot force a host to follow instructions/i, /cannot guarantee model availability/i, /cannot verify hidden native workers/i, /early release/i, /not covered by live testing/i]) {
        assert.match(body, phrase, `help/limits/ lacks ${phrase}`);
      }
      const helpIndex = await read(dist, 'help/index.html');
      const helpMain = helpIndex.match(/<main\b[\s\S]*?<\/main>/)?.[0] ?? '';
      const helpLinks = tags(helpMain).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
      assert.ok(helpLinks.includes(`${base}help/limits/`), 'the Help index text does not link to the limits page');
    });

    test('describes the three-tool context stack and nothing of the retired five-tool one', async () => {
      // The stack table: exactly Graphify, agentmemory and LeanCTX, each tagged with its manager.
      const section = index.match(/<section id="stack"[\s\S]*?<\/section>/)?.[0] ?? '';
      const rows = [...(section.match(/<tbody>([\s\S]*?)<\/tbody>/)?.[1] ?? '').matchAll(/<tr>([\s\S]*?)<\/tr>/g)]
        .map((r) => [...r[1].matchAll(/<td>([\s\S]*?)<\/td>/g)].map((c) => textOf(c[1]).trim()));
      assert.deepEqual(rows.map((r) => [r[0], r[2]]), [['Graphify', 'Memory'], ['agentmemory', 'Memory'], ['LeanCTX', 'Context']]);
      assert.match(rows[2][1], /read/i);
      assert.match(rows[2][1], /sandbox/i);
      assert.match(rows[2][1], /search/i);
      assert.match(rows[2][1], /web fetch/i);
      assert.match(textOf(section), /Three tools, one owner per job/);
      assert.match(textOf(section), /three-tool context stack/);
      assert.match(textOf(section), /plain host shell with no compressor/);

      // The retired tools are named only in the two marked notes: why they went, and how to migrate.
      const retired = elementsText(index, 'data-stack-note', 'retired');
      assert.equal(retired.length, 1, 'expected one retirement note');
      assert.match(retired[0], /RTK and Context Mode/);
      assert.match(retired[0], /\+2\.7% cost across eight studies with usable intervals/);
      assert.match(retired[0], /source-available \(ELv2\), not OSI/);
      const migrate = elementsText(index, 'data-stack-note', 'migrate');
      assert.equal(migrate.length, 1, 'expected one migration note');
      assert.match(migrate[0], /0\.6\.x/);
      assert.match(migrate[0], /stack\.py retire --tools rtk,context_mode --yes/);
      assert.match(migrate[0], /wire --tools all --yes/);
      assert.match(migrate[0], /wire/);
      assert.match(migrate[0], /verify/);

      const withoutNotes = (html) => html.replace(/<(p|div)\b[^>]*\sdata-stack-note="[^"]*"[^>]*>[\s\S]*?<\/\1>/g, ' ');
      const stale = /\bRTK\b|context[\s_-]?mode|five[\s-]tools?\b|five_tool/i;
      // The homepage rule. Docs and Help pages and their search indexes carry the history and the
      // migration steps, so the retired tools may be named there.
      for (const file of files.filter((f) => /\.(html|css|js|xml|txt|svg)$/.test(f) && !f.startsWith('assets/fonts/') && !isContentPage(f) && !isSearchIndex(f))) {
        const body = withoutNotes(await read(dist, file));
        assert.doesNotMatch(body, stale, `${file} still mentions a retired tool or the five-tool stack`);
      }

      // INSTALL.md renamed its stack heading, so the old anchor is dead.
      const anchors = tags(index).concat(tags(notFound)).map((t) => t.attrs.href ?? '')
        .filter((href) => /INSTALL\.md#context-and-memory/.test(href));
      assert.ok(anchors.length >= 1, 'no link to the stack section of INSTALL.md');
      for (const href of anchors) {
        assert.equal(href, 'https://github.com/alo-exp/optimax/blob/main/INSTALL.md#context-and-memory-the-three-tool-stack');
      }
      const install = await readFile(path.join(repoDir, 'INSTALL.md'), 'utf8');
      assert.match(install, /^## Context and memory: the three-tool stack$/m, 'INSTALL.md no longer has the heading the site links to');
    });

    test('the site describes the 0.7.3 Optimax-owned manifest, its migration and the ctx_execute opt-in', async () => {
      const page = async (file) => textOf(await read(dist, file));
      const schema = 'optimax-context-stack/v1';
      const where = '~/.optimax/stack/manifest.json';
      for (const file of ['index.html', 'docs/context-stack/index.html', 'help/context-stack/index.html',
        'help/your-data/index.html', 'help/upgrading-from-0-6/index.html', 'help/glossary/index.html']) {
        const text = await page(file);
        assert.ok(text.includes(schema), `${file} does not name the ${schema} manifest`);
      }
      for (const file of ['docs/context-stack/index.html', 'help/your-data/index.html', 'help/upgrading-from-0-6/index.html']) {
        const text = await page(file);
        assert.ok(text.includes(where), `${file} does not give the manifest's default path`);
        assert.match(text, /never changed or deleted/, `${file} does not say the old manifest is left alone`);
      }
      const docs = await page('docs/context-stack/index.html');
      assert.ok(!docs.includes('--force'), 'docs/context-stack still documents the inert --force option');
      assert.match(docs, /\bmigrate\b[\s\S]*--dry-run/, 'docs/context-stack does not document stack.py migrate');
      // The old wording said the manifest kept all five tools; 0.7.3 keeps only the three active ones.
      for (const file of files.filter((f) => f.endsWith('.html'))) {
        assert.doesNotMatch(await page(file), /manifest (still lists|keeps) all five|record still lists the two retired/i,
          `${file} still says the manifest keeps the retired tools`);
      }
      // Help explains the ctx_execute opt-in on its own, not only in a table row.
      const help = await read(dist, 'help/context-stack/index.html');
      assert.match(help, /<h[23][^>]*id="let-ctx_execute-run-python-and-javascript"/, 'Help has no section on the ctx_execute opt-in');
      assert.match(textOf(help), /leanctx_execute_languages/);
      // The current version is the plugin manifest's, so this check survives later releases.
      const current = JSON.parse(await readFile(path.join(repoDir, '.claude-plugin', 'plugin.json'), 'utf8')).version;
      for (const file of ['docs/index.html', 'help/install/index.html']) {
        assert.ok((await page(file)).includes(current), `${file} does not state the current version ${current}`);
      }
    });

    test('the site names no other product, in any page, search index or file name', async () => {
      // Optimax stands alone: no page, search index or sitemap may name another product it neither
      // depends on nor coordinates with, and the page that once described coexistence is not built.
      // The patterns are assembled from fragments so that this file does not spell them out.
      const otherProduct = new RegExp(['sil', 'ver[\\s_-]?bul', 'let'].join(''), 'i');
      const acronym = /\bSB\b/i;
      assert.deepEqual(files.filter((f) => otherProduct.test(f)), [], 'a page for another product is still built');
      for (const file of files.filter((f) => /\.(html|js|xml|txt|svg)$/.test(f))) {
        const text = await read(dist, file);
        assert.doesNotMatch(text, otherProduct, `${file} names another product`);
        assert.doesNotMatch(text, acronym, `${file} uses the acronym of another product`);
      }
    });

    test('the homepage copy links to Docs, Help and the limits page', () => {
      // Beyond the header and footer navigation: the page's own copy sends readers on.
      const main = index.match(/<main\b[\s\S]*?<\/main>/)?.[0] ?? '';
      const links = tags(main).filter((t) => t.tag === 'a').map((t) => t.attrs.href);
      for (const href of ['docs/', 'help/', 'help/limits/']) assert.ok(links.includes(href), `the homepage copy has no link to ${href}`);
      // The honest line sits where a reader decides to install, and says where it leads.
      const install = index.match(/<section id="install"[\s\S]*?<\/section>/)?.[0] ?? '';
      const limits = [...install.matchAll(/<a\b[^>]*\shref="help\/limits\/"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => textOf(m[1]).trim());
      assert.deepEqual(limits, ['what Optimax cannot do'], 'the install section does not link to the limits page by name');
      // The stack section cites the research behind the choice of tools.
      const stack = index.match(/<section id="stack"[\s\S]*?<\/section>/)?.[0] ?? '';
      assert.ok(tags(stack).some((t) => t.tag === 'a' && t.attrs.href === 'docs/research/three-tool-stack/'), 'the stack section does not link to the research report');
    });

    test('the Ultra section states the comparison as a design goal, with no benchmark claim, and links to the limits', () => {
      const section = index.match(/<section id="ultra"[\s\S]*?<\/section>/)?.[0] ?? '';
      assert.ok(section, 'the homepage has no #ultra section');
      const text = textOf(section).replace(/\s+/g, ' ');
      assert.match(text, /Ultracode/);
      assert.match(text, /design goal, not a measured result/);
      assert.match(text, /No benchmark yet compares Optimax with Ultracode or Ultra/);
      assert.doesNotMatch(text, /\d\s?(%|x|×|times)\b/i, 'the Ultra section makes a numeric claim');
      assert.ok(tags(section).some((t) => t.tag === 'a' && t.attrs.href === 'help/limits/'), 'the Ultra section does not link to the limits page');
      // The benefit statement that used to be the headline is this section's heading.
      const h2 = section.match(/<h2\b[^>]*>([\s\S]*?)<\/h2>/)?.[1] ?? '';
      assert.equal(h2.replace(/<[^>]+>/g, '').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim(), 'Ultra-level planning and parallelization, without the Ultra cost');
      assert.match(text, /The right model for every step\./, 'the Ultra section does not carry the how-line');
      // The section is the first one after the hero.
      const afterHero = index.slice(index.indexOf('<section class="hero"') + 1);
      assert.match(afterHero.match(/<section\b[^>]*>/)?.[0] ?? '', /id="ultra"/, 'the Ultra section should be the first section after the hero');
    });

    test('the homepage description fits a search result and is the same on its social cards', () => {
      const description = meta(index, 'description') ?? '';
      assert.ok(description.length >= 70 && description.length <= 160, `description is ${description.length} characters`);
      assert.match(description, /Claude Code and Codex/);
      assert.match(description, /^Optimax is a cost-optimizing exokernel for Claude Code and Codex\./, 'description does not lead with the exokernel');
      assert.match(description, /Ultra-level planning and parallelization/, 'description does not carry the Ultra benefit');
      assert.equal(meta(index, 'og:description'), description);
      assert.equal(meta(index, 'twitter:description'), description);
      // No savings or popularity claim: the sources say Optimax does not promise to save money.
      assert.doesNotMatch(textOf(index), /\d\s?% (cheaper|faster|less|fewer|saving)|guarantee|cheapest|saves you|trusted by|\bstars\b/i);
    });

    test('has one main landmark, one h1 and a skip link', () => {
      for (const { file, html } of pages.filter((p) => p.file !== '404.html')) {
        const all = tags(html);
        assert.equal(all.filter((t) => t.tag === 'main').length, 1, file);
        assert.equal(all.filter((t) => t.tag === 'h1').length, 1, `${file} h1 count`);
        for (const landmark of ['header', 'nav', 'footer']) assert.ok(all.some((t) => t.tag === landmark), `${file}: no <${landmark}>`);
        assert.equal(all.find((t) => t.tag === 'html').attrs.lang, 'en');
        const mainId = all.find((t) => t.tag === 'main').attrs.id;
        assert.equal(all.find((t) => t.tag === 'a').attrs.href, `#${mainId}`, `${file}: first link should skip to main content`);
      }
    });
  });
}

describe('SITE_URL handling', () => {
  test('a trailing slash does not change the output', async () => {
    const a = await buildCli('https://optimax.alolabs.dev');
    const b = await buildCli('https://optimax.alolabs.dev/');
    assert.deepEqual(await listFiles(a), await listFiles(b));
    assert.equal(await read(a, 'index.html'), await read(b, 'index.html'));
    assert.equal(await read(a, '404.html'), await read(b, '404.html'));
  });

  test('defaults to the GitHub project URL when unset or empty', async () => {
    for (const value of [undefined, '']) {
      const dist = await buildCli(value);
      assert.equal(canonical(await read(dist, 'index.html')), 'https://alo-exp.github.io/optimax/');
      assert.match(await read(dist, '404.html'), /href="\/optimax\/assets\/site\.[0-9a-f]{10}\.css"/);
    }
  });

  test('rejects a URL that is not an https origin and path', async () => {
    const run = promisify(execFile);
    for (const bad of ['http://optimax.alolabs.dev/', 'not a url', 'https://optimax.alolabs.dev/?x=1']) {
      await assert.rejects(
        run(process.execPath, ['build.js', '--out', path.join(siteDir, 'test-results', 'rejected')], { cwd: siteDir, env: { ...process.env, SITE_URL: bad } }),
        (error) => error.code === 1 && /SITE_URL/.test(error.stderr),
        `accepted ${bad}`,
      );
    }
    assert.ok(!existsSync(path.join(siteDir, 'test-results', 'rejected', 'index.html')), 'wrote output for a rejected URL');
  });
});

describe('routing simulator copy', () => {
  test('the prompt in the page is the one the script shows after a reset', async () => {
    const html = await readFile(path.join(siteDir, 'src/index.html'), 'utf8');
    const script = await readFile(path.join(siteDir, 'src/app.js'), 'utf8');
    const shown = textOf(html.match(/<p id="sim-verdict"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? '').trim();
    const start = script.match(/const START = '([^']+)';/)?.[1];
    assert.ok(start, 'app.js no longer defines the START prompt');
    assert.equal(shown, start, 'the simulator prompt differs with and without JavaScript');
  });

  test('the window rolls: a sixth score drops the oldest run, and a move starts a new window', async () => {
    // 0.7.6 MAC-C1 CL-019: the site says the newest five decide the next rung, so a full window must roll.
    const script = await readFile(path.join(siteDir, 'src/app.js'), 'utf8');
    const handler = script.slice(script.indexOf("getElementById('sim-scores')"), script.indexOf('sim.addEventListener'));
    assert.match(handler, /state\.runs\.shift\(\)/, 'a full window should drop its oldest run');
    assert.doesNotMatch(handler, /state\.runs\.length >= 5\) state\.runs = \[\]/, 'a full window must not be cleared');
    assert.equal((handler.match(/state\.runs = \[\];/g) ?? []).length, 2, 'each move (up and down) must start a new window');
  });

  test('every verdict names the next task and avoids a cost claim', async () => {
    const script = await readFile(path.join(siteDir, 'src/app.js'), 'utf8');
    const rule = script.slice(script.indexOf("getElementById('sim-scores')"), script.indexOf('sim.addEventListener'));
    const verdicts = [...rule.matchAll(/say\(([^\n]*)\);/g)].map((m) => m[1]).filter((call) => !call.startsWith("''"));
    assert.equal(verdicts.length, 5, 'expected one verdict for each outcome of the five-run rule');
    for (const call of verdicts) assert.match(call, /next task/, `verdict does not say what happens to the next task: ${call}`);
    assert.doesNotMatch(rule, /cheap|cost|sav(e|ing)/i);
  });
});

describe('design system tokens', () => {
  const THEMES = {
    light: { '--accent-fill': '#B5179E', '--accent': '#A01289', '--accent-soft': 'rgba(181,23,158,.11)', '--on-accent': '#FFFFFF', '--on-accent-large': '#000000' },
    dark: { '--accent-fill': '#B5179E', '--accent': '#E86BD3', '--accent-soft': 'rgba(181,23,158,.13)', '--on-accent': '#FFFFFF', '--on-accent-large': '#FFFFFF' },
  };
  let css; let accentBlock; let tokens;
  before(async () => {
    css = await readFile(path.join(siteDir, 'src/styles.css'), 'utf8');
    accentBlock = css.match(/\/\* =+ ACCENT TOKENS[\s\S]*?\/\* =+ END ACCENT TOKENS =+ \*\//)?.[0] ?? '';
    // The tokens as the stylesheet declares them, per theme: the contrast checks read these, not THEMES.
    const declared = (re) => Object.fromEntries([...(accentBlock.match(re)?.[1] ?? '').matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
    tokens = { light: declared(/:root\s*\{([^}]*)\}/), dark: declared(/:root\[data-theme="dark"\]\s*\{([^}]*)\}/) };
  });
  // WCAG relative luminance of a #rrggbb colour, and the contrast ratio of two colours.
  const luminance = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a, b) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

  test('the accent tokens sit in one delimited block, declared for light and for the chosen dark theme', () => {
    assert.ok(accentBlock, 'styles.css has no ACCENT TOKENS block');
    const blocks = [...accentBlock.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ selector: m[1].replace(/\/\*[\s\S]*?\*\//g, '').replace(/@media[^{]*\{?/, '').trim(), body: m[2] }));
    const expected = [[':root', 'light'], [':root[data-theme="dark"]', 'dark']];
    assert.deepEqual(blocks.map((b) => b.selector), expected.map(([selector]) => selector));
    for (const [i, [selector, theme]] of expected.entries()) {
      const declared = Object.fromEntries([...blocks[i].body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
      assert.deepEqual(Object.keys(declared).sort(), ['--accent', '--accent-fill', '--accent-soft', '--on-accent', '--on-accent-large'], `${selector} tokens`);
      for (const [name, value] of Object.entries(THEMES[theme])) assert.equal(declared[name].toUpperCase(), value.toUpperCase(), `${selector} ${name}`);
    }
  });

  test('light is the default: nothing follows the system colour scheme', async () => {
    assert.doesNotMatch(css, /prefers-color-scheme/, 'styles.css still switches on the system colour scheme');
    assert.doesNotMatch(css, /:not\(\[data-theme="light"\]\)/, 'styles.css still has a dark rule that applies without a stored choice');
    const init = await readFile(path.join(siteDir, 'src/theme-init.js'), 'utf8');
    assert.doesNotMatch(init, /matchMedia|prefers-color-scheme/, 'theme-init.js still falls back to the system colour scheme');
    assert.match(init, /optimax-theme/, 'theme-init.js no longer reads the stored choice');
    for (const file of ['index.html', '404.html', 'doc.html']) {
      const html = await readFile(path.join(siteDir, 'src', file), 'utf8');
      const metas = html.match(/<meta name="theme-color"[^>]*>/g) ?? [];
      assert.deepEqual(metas, ['<meta name="theme-color" content="#f6f5f1">'], `${file} theme-color`);
    }
  });

  test('the accent is set nowhere else, and no accent colour is hard-coded outside the accent block', () => {
    const house = css.replace(accentBlock, '');
    assert.doesNotMatch(house, /--(accent|accent-fill|accent-soft|on-accent|on-accent-large)\s*:/, 'an accent token is declared outside the accent block');
    assert.doesNotMatch(house, /#(B5179E|A01289|E86BD3|F72585|BC0261|FF689E)|181,\s*23,\s*158|247,\s*37,\s*133/i, 'an accent colour is hard-coded in the house styles');
    assert.match(css, /\/\* =+ HOUSE[\s\S]*\/\* =+ ACCENT TOKENS/, 'the house section should come first, then the accent tokens');
  });

  test('accent pairs keep 4.5:1 contrast in both themes', () => {
    const token = (block, name) => block.match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1];
    const light = css.match(/:root\s*\{[^}]*--bg:[^}]*\}/)[0];
    const dark = css.match(/:root\[data-theme="dark"\]\s*\{[^}]*--bg:[^}]*\}/)[0];
    for (const [name, house, theme] of [['light', light, tokens.light], ['dark', dark, tokens.dark]]) {
      assert.ok(contrast(theme['--accent-fill'], theme['--on-accent']) >= 4.5, `${name}: text on the accent fill`);
      for (const surface of ['--bg', '--bg-2', '--surface']) {
        assert.ok(contrast(theme['--accent'], token(house, surface)) >= 4.5, `${name}: accent text on ${surface}`);
        assert.ok(contrast(token(house, '--muted'), token(house, surface)) >= 4.5, `${name}: muted text on ${surface}`);
        assert.ok(contrast(token(house, '--ink'), token(house, surface)) >= 4.5, `${name}: ink on ${surface}`);
      }
    }
  });

  test('the alpha badge keeps 4.5:1: accent text on the soft accent over the page and the alternate background', () => {
    const lum = ([r, g, b]) => {
      const [x, y, z] = [r, g, b].map((c) => c / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
      return 0.2126 * x + 0.7152 * y + 0.0722 * z;
    };
    const ratio = (a, b) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
    const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    const rule = css.match(/\.badge-alpha\s*\{([^}]*)\}/)?.[1];
    assert.ok(rule, 'styles.css has no .badge-alpha rule');
    assert.match(rule, /(^|[;\s])color:\s*var\(--accent\)/, 'the badge text is not --accent');
    assert.match(rule, /background:\s*var\(--accent-soft\)/, 'the badge background is not --accent-soft');
    assert.doesNotMatch(rule, /#[0-9a-fA-F]{3,8}\b|rgba?\(/, 'the badge hard-codes a colour');
    const themes = [
      ['light', css.match(/:root\s*\{[^}]*--bg:[^}]*\}/)[0], accentBlock.match(/:root\s*\{([^}]*)\}/)[1]],
      ['dark', css.match(/:root\[data-theme="dark"\]\s*\{[^}]*--bg:[^}]*\}/)[0], accentBlock.match(/:root\[data-theme="dark"\]\s*\{([^}]*)\}/)[1]],
    ];
    for (const [name, house, tokens] of themes) {
      const accent = rgb(tokens.match(/--accent:\s*(#[0-9a-fA-F]{6})/)[1]);
      const soft = tokens.match(/--accent-soft:\s*rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)/).slice(1).map(Number);
      for (const surface of ['--bg', '--bg-2']) {
        const under = rgb(house.match(new RegExp(`${surface}:\\s*(#[0-9a-fA-F]{6})`))[1]);
        const panel = under.map((c, i) => soft[i] * soft[3] + c * (1 - soft[3]));
        const got = ratio(accent, panel);
        assert.ok(got >= 4.5, `${name}: badge text on --accent-soft over ${surface} is ${got.toFixed(2)}:1`);
      }
    }
  });

  test('--on-accent-large keeps the 3:1 large-text contrast on the fill: black in light, white in dark', () => {
    assert.equal(tokens.light['--on-accent-large'], '#000000', 'the light headline highlight text is not black');
    assert.equal(tokens.dark['--on-accent-large'].toUpperCase(), '#FFFFFF', 'the dark headline highlight text is not white');
    for (const [name, minimum] of [['light', 3], ['dark', 3]]) {
      const large = tokens[name]['--on-accent-large'];
      assert.ok(large, `${name} declares no --on-accent-large`);
      const got = contrast(tokens[name]['--accent-fill'], large);
      assert.ok(got >= minimum, `${name}: --on-accent-large on --accent-fill is ${got.toFixed(2)}:1, needs ${minimum}:1`);
    }
  });

  test('--on-accent-large is used by the headline highlight alone; small text on the fill keeps --on-accent', () => {
    const body = (selector) => {
      const found = css.match(new RegExp(`(?:^|\\n)${selector.replace(/\./g, '\\.')}\\s*\\{([^}]*)\\}`))?.[1];
      assert.ok(found, `styles.css has no ${selector} rule`);
      return found;
    };
    assert.equal([...css.matchAll(/var\(--on-accent-large\)/g)].length, 1, 'var(--on-accent-large) is used outside the headline highlight');
    assert.match(body('.hero h1 .hl'), /(^|[;\s])color:\s*var\(--on-accent-large\)/, 'the headline highlight is not --on-accent-large');
    for (const selector of ['::selection', '.ladder li.current', '.lost-code']) {
      assert.match(body(selector), /(^|[;\s])color:\s*var\(--on-accent\)/, `${selector} is not --on-accent`);
    }
  });

  test('the favicon fills its mark with the accent fill, in light and in dark', async () => {
    const svg = await readFile(path.join(siteDir, 'src/favicon.svg'), 'utf8');
    const fills = [...svg.matchAll(/path\{fill:(#[0-9a-fA-F]{6})\}/g)].map((m) => m[1].toUpperCase());
    assert.deepEqual(fills, [THEMES.light['--accent-fill'], THEMES.dark['--accent-fill']]);
  });

  test('the og preview draws the headline highlight with --on-accent-large, as the page does', async () => {
    const og = await readFile(path.join(siteDir, 'scripts/og.mjs'), 'utf8');
    assert.match(og, /\.og h1 \.hl \{[^}]*color: var\(--on-accent-large\)/, 'the og preview highlight is not --on-accent-large');
  });
});

// The accent is one fixed house accent, shared by every Ālo Labs project site, like the neutrals. These checks reject the
// per-project wording the docs used to carry, and require the wording that replaces it. The phrases are written out here.
describe('the accent is the Ālo Labs house accent, shared by every project', () => {
  const PER_PROJECT = [
    /project[- ]tokens?/i,
    /\b(a|each|any) project('s)? (changes?|overrides?|edits?|restyles?|chooses?|picks?)\b/i,
    /\b(one|only|single) (colou?rs?|values?|blocks?|parts?|things?) a project\b/i,
    /\bchanges? (only )?the (four|five|one) (project |accent )?tokens\b/i,
    /accent per project|per[- ]project accent/i,
    /project'?s (own |five |light |dark |)?accent/i,
    /\bown accent\b/i,
    /reference accent/i,
  ];
  const SHARED = /shared by every (Ālo Labs )?project/i;
  const HOUSE_WORD = /house|shared|the same|unchanged/i;
  const DOCS = ['src/styles.css', 'DESIGN-SYSTEM.md', 'content/docs/website.md'];

  for (const file of DOCS) {
    test(`${file} names no per-project accent`, async () => {
      const text = await readFile(path.join(siteDir, file), 'utf8');
      const hits = PER_PROJECT.flatMap((re) => (text.match(re) ? [text.match(re)[0]] : []));
      text.split('\n').forEach((line, i) => {
        if (/accent/i.test(line) && /\bprojects?\b/i.test(line) && !HOUSE_WORD.test(line)) hits.push(`line ${i + 1}: ${line.trim().slice(0, 120)}`);
      });
      assert.deepEqual(hits, []);
    });

    test(`${file} says the accent is the Ālo Labs house accent, shared by every project`, async () => {
      const text = await readFile(path.join(siteDir, file), 'utf8');
      assert.match(text, /house accent/i);
      assert.match(text, SHARED);
    });
  }

  test('the stylesheet header says a reuse copy changes only the project diagram, never the colours', async () => {
    const css = await readFile(path.join(siteDir, 'src/styles.css'), 'utf8');
    assert.match(css.split('*/')[0], /reuse copy changes only the project diagram/i);
  });
});

describe('release stage', () => {
  test('the README says Optimax is in alpha', async () => {
    const readme = await readFile(path.join(repoDir, 'README.md'), 'utf8');
    assert.match(readme, /Optimax is in alpha\. The current version is \d+\.\d+\.\d+, and things may change between versions\./);
  });
});
