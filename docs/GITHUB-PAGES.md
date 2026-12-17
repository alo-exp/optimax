# Website deployment

The Optimax website is deployed through GitHub Pages at **https://optimax.alolabs.dev/**; the project address `https://alo-exp.github.io/optimax/` redirects there. It is a homepage, a Docs section (`/docs/`, for contributors and technical readers), a Help section (`/help/`, for people using Optimax) and a styled 404 page. Docs and Help each have keyword search. The site was rebuilt from scratch on 1 December 2026; the earlier multi-page site and its design documents remain only in git history.

## Source

Everything is in `site/`:

| Path | Purpose |
| --- | --- |
| `src/index.html`, `src/404.html`, `src/doc.html`, `src/partials/` | Page templates: the homepage, the 404 page, the Docs and Help page layout, and the header and footer line they share. `{{...}}` placeholders are filled by the build. |
| `src/styles.css`, `src/app.js`, `src/theme-init.js` | One stylesheet and plain JavaScript: theme toggle, section menu, copy buttons and the routing simulator. No framework. |
| `src/docs.js` | Script for Docs and Help pages: the fuzzy search scorer and its results list, the folding page list and the on-this-page marker. |
| `content/docs/`, `content/help/` | The pages, as Markdown with YAML frontmatter. `content/CONTRACT.md` is the rulebook for writers and is not published. |
| `scripts/content.mjs` | Reads, checks and renders the content: frontmatter, heading ids, links between pages, and each section's search index. |
| `src/favicon.svg`, `src/og.png` | Icon and social preview. Regenerate the preview with `npm run og`. |
| `DESIGN-SYSTEM.md` | The Ālo Labs house design system that `src/styles.css` implements: tokens, type, components, and what another project changes. |
| `build.js` | Node build script (ES modules, Node 22 or later). |
| `tests/` | `node --test` checks of the built output, of the search scorer and of the Pages workflow. `tests/fixtures/content/` is a small content set the tests build instead of the real pages. |
| `e2e/` | Playwright checks, a small static server that imitates Pages, and the runner. |

Fonts (Hanken Grotesk for all text, Geist Mono for code) come from pinned `@fontsource-variable` packages and are copied into the output at build time, with their SIL Open Font License texts. Markdown is rendered at build time with pinned `marked` and `yaml` (development dependencies; neither ships). The published site makes no requests to other hosts.

## Build and test

From `site/`, run:

```sh
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:browser
```

`npm run build` writes `site/dist/`: `index.html`, `404.html`, one `index.html` per Docs and Help page (`docs/<path>/`, `help/<path>/`), `favicon.svg`, `og.png`, `robots.txt`, `sitemap.xml` (every page), and `assets/` with the fonts, the stylesheet, the two scripts and one search index per section. Their file names contain a hash of their content, so a new deployment is never served from a stale cache. The version shown on the page is read from `.claude-plugin/plugin.json`.

`SITE_URL` selects the HTTPS deployment root, with or without a trailing slash. Unset or empty, it defaults to `https://alo-exp.github.io/optimax/`. The Pages workflow passes the configured base URL, which is now `https://optimax.alolabs.dev/`. It sets the canonical, Open Graph, sitemap and robots URLs and the base path used by `404.html`, which Pages serves at any depth and which therefore uses base-prefixed absolute paths. `index.html` uses relative asset URLs. Docs and Help pages sit at different depths, so they use base-prefixed absolute paths as `404.html` does. The output always goes to `site/dist/`; the URL prefix does not create a subdirectory. A URL that is not HTTPS, or that has a query or fragment, fails the build.

### Docs and Help content

Each `content/docs/**/*.md` and `content/help/**/*.md` file becomes a page; `index.md` is the section's landing page, and a section without one gets a generated list of its pages. The build stops, naming the file and the problem, when a page has missing or mistyped frontmatter, an h1, an image, a link to a page or heading that does not exist, or a link that is neither `https://` nor a relative `.md` path. All problems are listed in one run. Raw HTML in Markdown is shown as text. Heading slugs lowercase text, drop punctuation, replace each space with a hyphen, and use `section` if empty. The layout reserves `content`, `site-nav`, `theme-toggle`, `menu-toggle`, `doc-side`, `doc-nav`, `doc-menu-toggle`, `doc-toc-title`, `doc-search`, `doc-search-input`, `doc-search-panel`, `doc-search-list`, `doc-search-status` and `doc-group-N` (N is a nonnegative integer). Collisions use the first available suffix `-1`, `-2`, and so on; for example, `Content` becomes `content-1`. These site anchors can differ from GitHub's. Links to `.md` files become page URLs; `https://` links get `rel="noopener"`. `--content <dir>` builds another content folder (the tests use it).

Two Docs pages are external doc sources: `/docs/vision/` and `/docs/architecture-and-design/` are rendered at build time from `docs/next/product-vision.md` and `docs/next/architecture-and-design.md`, through the same Markdown pipeline, and are never copied into `site/content`. The list (`EXTERNAL_DOCS` in `scripts/content.mjs`) sets each page's title, summary, group, keywords and its "plan, not shipped" note; relative links in those files become GitHub links, or site links between the two. The workflow's path filter includes `docs/next/**`, so a revision merged to `main` redeploys the site. A `--content` build leaves these pages out unless `--external-root <dir>` names a stand-in repository root.

Search is built in: each section's index (titles, summaries, keywords, h2 and h3 headings, and up to 1,500 characters of body text without code) is a hashed script loaded with the page, and `src/docs.js` scores it in the browser. Matching is by exact word or prefix first; fuzzy matching starts at four query characters, and two edits are allowed at eight query characters. Results are weighted title 5, keywords 4, headings 2, summary 2, body 1. Nothing is requested at run time.

`npm test` builds for both the project path and the custom-domain root and checks the file set and allowed file types, that every link and asset stays under the base path or is an allowed external link, the absolute URLs, the displayed version, that the install commands match `README.md` and `INSTALL.md`, anchors and landmarks, and that nothing loads from another host; these checks cover every Docs and Help page. It also builds the fixture content to check rendering, link rewriting, the failure cases, the sidebar and the search indexes, and unit-tests the search scorer.

`npm run test:browser` serves `site/dist` as built (it builds it only if missing) under its own base path, serves the other deployment shape from a temporary build, and runs Chromium at desktop and 375px widths. It checks for console errors, failed or external requests and horizontal overflow (also at 360px), the section navigation, the theme toggle, copying an install command, the routing simulator, and that a deep missing path returns status 404 with its stylesheet loaded. For Docs and Help it serves two more builds, of the fixture content, and checks search by keyboard (including a misspelled query), the sidebar, the theme toggle and the no-JavaScript fallback there; it then opens every real Docs and Help page and checks for errors, external requests and overflow. Failure screenshots go to `site/test-results/`. `npm run preview` serves `site/dist` locally.

## Publish

The repository's Pages source is GitHub Actions. `.github/workflows/pages.yml` runs on changes to `site/`, `docs/next/`, `.github/workflows/pages.yml`, `.claude-plugin/plugin.json`, `README.md` or `INSTALL.md` on pushes to `main` and on pull requests. You can also dispatch it manually. The build job installs locked dependencies, runs the tests, builds with the actual Pages base URL, runs the browser checks against that build, and uploads only `site/dist` with one-day retention.

On a pull request only the build job runs. Reading the Pages configuration may fail there, which is tolerated; the build then uses the default project URL. Each pull request has its own concurrency group. Deployment is restricted to `main` and the `github-pages` environment, is serialized without cancelling an active run, and only the deploy job receives Pages write and OIDC permissions.

A successful upload is not acceptance. After a deployment, check the live GitHub Pages responses and content.

## Custom domain

The site is served at `optimax.alolabs.dev` since 3 December 2026. DNS is a Cloudflare CNAME to `alo-exp.github.io`, not proxied; GitHub Pages issued the Let's Encrypt certificate and enforces HTTPS. The `github.io` project address and plain HTTP both redirect to `https://optimax.alolabs.dev/`, and the workflow builds for the root path. Private credentials, project learning and source or configuration directories must never be included in the published artifact.
