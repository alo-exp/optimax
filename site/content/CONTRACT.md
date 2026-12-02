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
- Links to files in the repository: full GitHub URL, e.g. `https://github.com/alo-exp/optimax/blob/main/skills/optimax/SKILL.md`.
- External links: full `https://` URLs are allowed in text links (citations). Never embed external resources.
- Spelling: "exokernel" (one word). Credit only "Ālo Labs". Current version is 0.7.0.
