# Website deployment

The Optimax website is deployed through GitHub Pages at **https://optimax.alolabs.dev/**; the project address `https://alo-exp.github.io/optimax/` redirects there. It is a single page plus a styled 404 page. The site was rebuilt from scratch on 1 December 2026; the earlier multi-page site and its design documents remain only in git history.

## Source

Everything is in `site/`:

| Path | Purpose |
| --- | --- |
| `src/index.html`, `src/404.html` | Page templates. `{{...}}` placeholders are filled by the build. |
| `src/styles.css`, `src/app.js`, `src/theme-init.js` | One stylesheet and plain JavaScript: theme toggle, section menu, copy buttons and the routing simulator. No framework. |
| `src/favicon.svg`, `src/og.png` | Icon and social preview. Regenerate the preview with `npm run og`. |
| `DESIGN-SYSTEM.md` | The Ālo Labs house design system that `src/styles.css` implements: tokens, type, components, and what another project changes. |
| `build.js` | Node build script (ES modules, Node 22 or later). |
| `tests/` | `node --test` checks of the built output and of the Pages workflow. |
| `e2e/` | Playwright checks, a small static server that imitates Pages, and the runner. |

Fonts (Hanken Grotesk for all text, Geist Mono for code) come from pinned `@fontsource-variable` packages and are copied into the output at build time, with their SIL Open Font License texts. The published site makes no requests to other hosts.

## Build and test

From `site/`, run:

```sh
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:browser
```

`npm run build` writes `site/dist/`: `index.html`, `404.html`, `favicon.svg`, `og.png`, `robots.txt`, `sitemap.xml`, and `assets/` with the fonts and one stylesheet and one script whose file names contain a hash of their content, so a new deployment is never served from a stale cache. The version shown on the page is read from `.claude-plugin/plugin.json`.

`SITE_URL` selects the HTTPS deployment root, with or without a trailing slash. Unset or empty, it defaults to `https://alo-exp.github.io/optimax/`. The Pages workflow passes the configured base URL, which is now `https://optimax.alolabs.dev/`. It sets the canonical, Open Graph, sitemap and robots URLs and the base path used by `404.html`, which Pages serves at any depth and which therefore uses base-prefixed absolute paths. `index.html` uses relative asset URLs. The output always goes to `site/dist/`; the URL prefix does not create a subdirectory. A URL that is not HTTPS, or that has a query or fragment, fails the build.

`npm test` builds for both the project path and the custom-domain root and checks the file set and allowed file types, that every link and asset stays under the base path or is an allowed external link, the absolute URLs, the displayed version, that the install commands match `README.md` and `INSTALL.md`, anchors and landmarks, and that nothing loads from another host.

`npm run test:browser` serves `site/dist` as built (it builds it only if missing) under its own base path, serves the other deployment shape from a temporary build, and runs Chromium at desktop and 375px widths. It checks for console errors, failed or external requests and horizontal overflow (also at 360px), the section navigation, the theme toggle, copying an install command, the routing simulator, and that a deep missing path returns status 404 with its stylesheet loaded. Failure screenshots go to `site/test-results/`. `npm run preview` serves `site/dist` locally.

## Publish

The repository's Pages source is GitHub Actions. `.github/workflows/pages.yml` runs on changes to `site/` or the workflow: on pushes to `main`, on pull requests, and on manual dispatch. The build job installs locked dependencies, runs the tests, builds with the actual Pages base URL, runs the browser checks against that build, and uploads only `site/dist` with one-day retention.

On a pull request only the build job runs. Reading the Pages configuration may fail there, which is tolerated; the build then uses the default project URL. Each pull request has its own concurrency group. Deployment is restricted to `main` and the `github-pages` environment, is serialized without cancelling an active run, and only the deploy job receives Pages write and OIDC permissions.

A successful upload is not acceptance. After a deployment, check the live GitHub Pages responses and content.

## Custom domain

The site is served at `optimax.alolabs.dev` since 3 December 2026. DNS is a Cloudflare CNAME to `alo-exp.github.io`, not proxied; GitHub Pages issued the Let's Encrypt certificate and enforces HTTPS. The `github.io` project address and plain HTTP both redirect to `https://optimax.alolabs.dev/`, and the workflow builds for the root path. Private credentials, project learning and source or configuration directories must never be included in the published artifact.
