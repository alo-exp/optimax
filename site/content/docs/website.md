---
title: The website
summary: How this site is built from Markdown, the content contract every page follows, how search and link checking work, how it is deployed to GitHub Pages, and the Ālo Labs design system.
order: 43
group: Contributing
keywords: [website, site build, content contract, markdown, search, github pages, deployment, design system, optimax.alolabs.dev, frontmatter]
---

The website at `https://optimax.alolabs.dev/` is plain HTML, CSS and JavaScript produced by a small Node build script, with no framework and no requests to other hosts. Its source is in [`site/`](https://github.com/alo-exp/optimax/tree/main/site). The landing page is a single hand-written page. The Docs section you are reading and the Help section for end users are built from Markdown files under `site/content/`. The deployment note is [`docs/GITHUB-PAGES.md`](https://github.com/alo-exp/optimax/blob/main/docs/GITHUB-PAGES.md).

## Layout of the source

| Path | Purpose |
| --- | --- |
| `site/src/` | Page templates, one stylesheet, plain JavaScript (theme toggle, section menu, copy buttons, the routing simulator, and the docs page script with search), icon and social preview |
| `site/content/docs/`, `site/content/help/` | The Markdown pages. `CONTRACT.md` beside them states the rules and is not published. |
| `site/build.js`, `site/scripts/` | The build script, the content renderer and the social preview generator |
| `site/tests/`, `site/e2e/` | `node --test` checks of the built output and workflow, and Playwright checks against a static server that imitates Pages |
| `site/DESIGN-SYSTEM.md` | The design system the stylesheet implements |

## Build and test

From `site/`:

```sh
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:browser
```

`npm run build` writes `site/dist/`. The output file names for the stylesheet and scripts contain a content hash, so a new deployment is never served from a stale cache. `SITE_URL` selects the HTTPS deployment root. Unset, it defaults to the GitHub project URL, and the Pages workflow passes the configured base URL. A URL that is not HTTPS, or that has a query or fragment, fails the build. `npm run preview` serves `site/dist` locally.

`npm test` builds for both deployment shapes (the project path and the custom-domain root) and checks the file set, every link and asset staying under the base path, the displayed version, that the install commands match `README.md` and `INSTALL.md`, anchors and landmarks, and that nothing loads from another host. `npm run test:browser` runs Chromium at desktop and 375px widths and checks console errors, failed or external requests, horizontal overflow (also at 360px), navigation, the theme toggle, copying an install command, the routing simulator, and that a missing deep path returns a real 404 with its stylesheet. The displayed version is read from `.claude-plugin/plugin.json`.

## The content contract

Every page in `site/content/docs/` and `site/content/help/` follows [`site/content/CONTRACT.md`](https://github.com/alo-exp/optimax/blob/main/site/content/CONTRACT.md). A page that breaks it fails the build and names the file and the problem.

**Placement.** `site/content/docs/**/*.md` becomes `/docs/<path>/`, and `index.md` in a folder is that section's landing page. File and folder names are lowercase kebab-case, and the path without `.md` is the URL.

**Frontmatter.** YAML at the top of every page:

```yaml
---
title: Install Optimax
summary: One sentence that says what the page answers.
order: 20
keywords: [install, marketplace, plugin, codex, claude code]
group: Getting started
---
```

| Field | Rule |
| --- | --- |
| `title` | Required plain text. It becomes the page's `h1`. |
| `summary` | Required, one sentence. |
| `order` | Required integer that sorts the sidebar within the section. Docs: index 0, research 10 to 19, everything else 20 to 99. Help: index 0, everything else 10 to 99. |
| `keywords` | Required list of 3 to 12 search terms, including synonyms. |
| `group` | Optional sidebar group heading. |

**Markdown.** GitHub-flavoured Markdown: headings, lists, tables, fenced code blocks with a language, blockquotes, emphasis and inline code. Do not write an `h1`, because the title is the `h1`. Start at `##`, and keep heading text unique within a page. Raw HTML is escaped, and there are no images yet.

**Links.** To another content page, use a relative path to its `.md` file with an optional anchor, such as `[routing](routing-policy.md#the-ladders)`. The build rewrites it to a URL and fails on a missing page or a missing heading. Heading slugs lowercase text, drop punctuation, replace each space with a hyphen, and use `section` if empty. The layout reserves `content`, `site-nav`, `theme-toggle`, `menu-toggle`, `doc-side`, `doc-nav`, `doc-menu-toggle`, `doc-toc-title`, `doc-search`, `doc-search-input`, `doc-search-panel`, `doc-search-list`, `doc-search-status` and `doc-group-N` (N is a nonnegative integer). Collisions use the first available suffix `-1`, `-2`, and so on; for example, `Content` becomes `content-1`. These site anchors can differ from GitHub's. To a repository file, use the full GitHub URL, for example `https://github.com/alo-exp/optimax/blob/main/skills/optimax/SKILL.md`. External links must be full `https://` URLs in text links, and are never embedded as resources.

**House style.** Spell it "exokernel", credit only Ālo Labs, and state the current version as 0.7.6. Write for the reader, label planned work as planned, and state limits plainly.

## Search and navigation

Each section gets its own search index, built at build time from page titles, keywords, headings, summaries and the first part of the body prose, with code blocks left out. The page script scores matches in the browser, with no network access, and ranks title matches first, then keywords, then headings and summary, then body text. It matches prefixes, tolerates a single typo or a swap of neighbouring letters in words of four or more letters, allows two typos in a search term of eight or more letters, and ignores diacritics, so "alo" finds Ālo. The sidebar lists the section by group and order, and each page has previous and next links, an on-this-page list and an edit link to the page's source on GitHub. A generated sitemap lists every page. Because `keywords` feed the index, list the words a reader would actually type, including synonyms.

## Deployment

The repository's Pages source is GitHub Actions. [`.github/workflows/pages.yml`](https://github.com/alo-exp/optimax/blob/main/.github/workflows/pages.yml) runs on changes to `site/`, `docs/next/` (the plan documents published under Docs), `.github/workflows/pages.yml`, `.claude-plugin/plugin.json` (the displayed version), `README.md` or `INSTALL.md` on pushes to `main` and on pull requests. You can also dispatch it manually. The build job installs locked dependencies, runs the tests, builds with the actual Pages base URL, runs the browser checks against that build and uploads only `site/dist` with one-day retention. On a pull request only the build job runs, and reading the Pages configuration may fail there and is tolerated. Deployment is restricted to `main` and the `github-pages` environment, is serialized without cancelling an active run, and only the deploy job has Pages write and OIDC permissions. Actions are pinned by commit hash.

A successful upload is not acceptance. After a deployment, check the live responses and content. The site has been served at `optimax.alolabs.dev` since 3 December 2026. The DNS record is a Cloudflare CNAME to `alo-exp.github.io`, not proxied, GitHub Pages issues the certificate and enforces HTTPS, and the `github.io` project address and plain HTTP both redirect to the custom domain. Private credentials, project learning and source or configuration directories must never go in the published artifact.

## The Ālo Labs design system

The Optimax site is the first use of the open source Ālo Labs design system, called "Quiet dark" in its document. One stylesheet holds a house section and an accent block, both shared by every Ālo Labs project site. [`site/DESIGN-SYSTEM.md`](https://github.com/alo-exp/optimax/blob/main/site/DESIGN-SYSTEM.md) documents it. In short:

- **Accent tokens.** The Ālo Labs house accent: five tokens (`--accent-fill`, `--on-accent`, `--on-accent-large`, `--accent`, `--accent-soft`), each set for light and dark, shared by every project, so they are the same in each. They carry contrast rules that the unit tests compute: 4.5:1 for each pair, except `--on-accent-large` on the fill, which uses the 3:1 large-text rule. `--on-accent-large` is the text of the headline highlight alone, black in light and white in dark. The accent is magenta, `#B5179E`. A new project changes the product name and the hero diagram, and nothing else. Do not add a second accent or hard-code an accent colour outside the block; a test fails if you do.
- **House tokens.** Neutrals for page, surfaces, ink, muted text and lines, a type scale, spacing, radii and motion. Text is never dimmed with `opacity`.
- **Theme.** Light is the default for every visitor and is what shows without JavaScript. Dark applies only when the visitor picks it, and the choice is stored in `localStorage`. Nothing in the stylesheet follows `prefers-color-scheme`.
- **Type.** Hanken Grotesk for text and Geist Mono for code, self-hosted from pinned `@fontsource-variable` packages under the SIL Open Font License, so the page makes no request to another host.
- **Motion.** Short and one-time, and off under `prefers-reduced-motion: reduce`.

Browser checks cover both themes, widths from 360px to 1440px without horizontal overflow, reduced motion and that the fonts on screen are the two shipped families.

## Adding or changing a page

1. Add or edit a file under `site/content/docs/` or `site/content/help/` and follow the contract above.
2. Run `npm test` and `npm run build` in `site/`, and read any contract error. It names the file.
3. Run `npm run preview` and check the page, its sidebar entry and a search for its keywords.
4. Open a pull request. The workflow builds it, and the page goes live when it merges to `main`.
