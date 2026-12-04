# Content contract for site/content (Docs and Help)

This file is for contributors writing pages. It is not published.

## Layout
- `site/content/docs/**/*.md` becomes `/docs/<path>/` (Docs: contributors and technical readers).
- `site/content/help/**/*.md` becomes `/help/<path>/` (Help: end users).
- `index.md` in a section folder is that section's landing page (`/docs/`, `/help/`).
- File and folder names are lowercase kebab-case; the path (without `.md`) is the URL slug.

## Frontmatter (YAML, required at the top of every page)
```yaml
---
title: Install Optimax          # required, plain text, becomes the page h1
summary: One sentence that says what the page answers.   # required
order: 20                       # required integer; sidebar sort within the section
keywords: [install, marketplace, plugin, codex, claude code]   # required list, 3-12 search terms incl. synonyms
group: Getting started          # optional sidebar group heading
---
```
Order ranges. Docs: index 0; research 10-19; everything else 20-99. Help: index 0; everything else 10-99.

## Markdown
- GitHub-flavoured Markdown: headings, lists, tables, fenced code blocks with a language, blockquotes, emphasis, inline code.
- Do not write an h1 (`# ...`); the title is the h1. Start sections at `##`, then `###`. Heading text must be unique within a page.
- No raw HTML. No images (none are published yet).
- Links to another content page: relative path to its `.md` file, optional anchor: `[install](../help/install.md#claude-code)` or `[controller](controller.md)`. The build rewrites them and fails on broken ones.
- Links to an external doc source (below): the same form, using its slug as the file name, from `docs/`: `[vision](vision.md)`, `[design](architecture-and-design.md#4-components)`.
- Links to files in the repository: full GitHub URL, e.g. `https://github.com/alo-exp/optimax/blob/main/skills/optimax/SKILL.md`.
- External links: full `https://` URLs are allowed in text links (citations). Never embed external resources.
- Spelling: "exokernel" (one word). Credit only "Ālo Labs". Current version is 0.7.7.

## External doc sources
Two Docs pages are not files in this folder. The build reads them from the repository at build time, so a revision there is published by the next deployment; do not copy them here. The list is `EXTERNAL_DOCS` in `site/scripts/content.mjs`:

| Source | Page | Link to it as |
| --- | --- | --- |
| `docs/next/product-vision.md` | `/docs/vision/` | `vision.md` |
| `docs/next/architecture-and-design.md` | `/docs/architecture-and-design/` | `architecture-and-design.md` |

These files have no frontmatter and are not held to the rules above. The title, summary, order, group, keywords and the "plan, not shipped" note come from the list. The file's first h1 is dropped (a later h1 becomes an h2), an image becomes a link to the file on GitHub, and a relative link is read from the file's place in the repository: to the other source it becomes the site page, to any other file its `https://github.com/alo-exp/optimax/blob/main/...` address. The build still fails on a link to a missing file or heading, or a link that is not `https://`. Do not add a content file at `docs/vision.md` or `docs/architecture-and-design.md`.
