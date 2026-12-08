# Ālo Labs design system ("Quiet dark")

The Optimax site is the first use of the Ālo Labs open source design system. `src/styles.css` is the whole system in one file: a **house** section and an accent block, both shared by every Ālo Labs project site. The accent is the Ālo Labs house accent, the same in every project. This page documents both.

## What a new project changes

1. **The product name**, which lives in the markup: the `<span>` of `.brand` before `.badge-alpha`, the page title and the copy.
2. **The diagram** inside `.hero-visual`, and its rules in section 6 of the stylesheet, marked "Project diagram ... to here".

Nothing else changes. The accent is not one of these: the accent tokens and the accent in `src/favicon.svg` are the Ālo Labs house accent, the same in every project. The `theme-color` meta uses the house light `--bg` value and stays as it is.

Everything else is the house. Do not add a second accent, and do not hard-code an accent colour outside the accent block; `tests/build.test.js` fails if you do.

A reuse copy changes only the project diagram rules, not colours.

## Accent tokens (the Ālo Labs house accent)

| Token | Use | Light | Dark |
| --- | --- | --- | --- |
| `--accent-fill` | Solid accent surfaces: the headline highlight, the current rung, dots, hover rules | `#B5179E` | `#B5179E` |
| `--on-accent` | Text and icons on `--accent-fill` | `#FFFFFF` | `#FFFFFF` |
| `--on-accent-large` | Text on `--accent-fill` at large sizes only (24px+ or 18.66px+ bold), used by the headline highlight alone. Black in light, white in dark (light uses the 3:1 large-text rule) | `#000000` | `#FFFFFF` |
| `--accent` | Accent as text, or as a hairline on a neutral | `#A01289` | `#E86BD3` |
| `--accent-soft` | Tinted panel behind accented content | `rgba(181,23,158,.11)` | `rgba(181,23,158,.13)` |

The rules the house accent keeps: `--on-accent` on `--accent-fill` must reach 4.5:1, and `--accent` must reach 4.5:1 on `--bg`, `--bg-2` and `--surface`. That is why the fill and the text accent are two colours: a darker shade of the fill in light, a lighter tint in dark. `--on-accent-large` is for large text only, so the small text on the fill (the current rung, the selection, the lost-code block) keeps `--on-accent`. On `--accent-fill` it must reach 3:1 in both themes, the WCAG large-text rule: black reaches 3.58:1 in light and white 5.86:1 in dark. The unit tests compute these ratios.

## House tokens

### Neutrals

| Token | Use | Light (warm paper) | Dark (near-black) |
| --- | --- | --- | --- |
| `--bg` | Page | `#f6f5f1` | `#0b0c0e` |
| `--bg-2` | Alternate sections, footer, wells | `#efeee9` | `#101114` |
| `--surface` | Cards, frames, cells | `#ffffff` | `#15171b` |
| `--surface-2` | Inline code | `#f2f1ec` | `#1c1f24` |
| `--ink` | Text | `#16171a` | `#f1f1ee` |
| `--muted` | Secondary text, labels | `#585c64` | `#a2a6ad` |
| `--line` | Borders | `rgba(22,23,26,.15)` | `rgba(241,241,238,.15)` |
| `--line-2` | Faint dividers | `rgba(22,23,26,.08)` | `rgba(241,241,238,.08)` |
| `--btn-bg` / `--btn-ink` | Primary button | `#16171a` / `#f6f5f1` | `#f1f1ee` / `#0b0c0e` |
| `--shadow` | Frames only | soft drop | inset highlight and deep drop |

Text is never dimmed with `opacity`; use `--muted`, which keeps 4.5:1 on every surface.

### Theme

Light is the default for every visitor, whatever their system prefers, and it is what the page shows without JavaScript. Dark applies only when `<html data-theme="dark">` is set, which happens when the visitor picks it with `#theme-toggle`. `src/theme-init.js` sets the attribute before first paint from the stored choice (`localStorage` key `optimax-theme`; a new project renames the key) and falls back to `light`; the toggle switches and stores it. Nothing in the stylesheet reads `prefers-color-scheme`, and `color-scheme` is set per theme so scrollbars and form controls match the page. The favicon is the one exception: it follows the system, because it sits on the browser's own tab strip.

### Type

- Text: **Hanken Grotesk** (`--sans`), weights 400, 500 and 600. Headings are 500, never bold.
- Code, versions, counters: **Geist Mono** (`--mono`), weight 400.
- Both are variable fonts, self-hosted from `@fontsource-variable` packages (SIL Open Font License, the licence texts ship beside the files). The page makes no request to another host. Hanken Grotesk ships a `latin` and a `latin-ext` file; the second carries the Ā of Ālo Labs.

| Token | Value | Use |
| --- | --- | --- |
| `--t-h1` | `clamp(42px, 5.1vw, 76px)` | Page headline; line-height 1.02, tracking -.04em |
| `--t-h2` | `clamp(30px, 3.3vw, 46px)` | Section headings; line-height 1.08, tracking -.032em |
| `--t-h3` | `20px` | Sub-headings |
| `--t-lead` | `19px` (17px to 640px) | Lead paragraphs |
| `--t-body` | `16px` | Body; line-height 1.6 |
| `--t-small` | `14px` | Notes, footer |
| `--t-label` | `13px` | Labels, weight 500, `--muted` |

### Spacing, radii, motion

| Token | Value | Narrow screens |
| --- | --- | --- |
| `--nav` | `72px` header height | `56px` to 640px |
| `--gut` | `80px` page gutter | `40px` to 1100px, `20px` to 640px |
| `--padt` / `--padb` | `120px` section padding | `72px` / `64px` to 640px |
| `--gap` | `24px` grid gap; layouts are a 12-column grid inside `.wrap` (max 1280px) | |
| `--r-1` / `--r-2` | `6px` controls and cells / `10px` cards and frames | |
| `--ease` | `cubic-bezier(.2,.7,.2,1)` for every transition | |

Motion is short and happens once: the hero enters on load, and the diagram pulses twice. Under `prefers-reduced-motion: reduce` all animation and transition is off.

## Components

| Class | What it is |
| --- | --- |
| `.wrap` | Centred page column with the gutter |
| `.btn`, `.btn--ghost`, `.btn--sm` | The one button pair: solid ink, and outlined |
| `.icon-btn`, `.text-btn`, `.copy` | 44px icon button, underlined text button, copy button (`data-copy` holds the text) |
| `.link` | Inline link with an animated underline |
| `.site-header`, `.brand`, `.ver`, `.site-nav`, `.nav-tools` | Fixed header. `.site-nav` is the inline links above 1280px and the full-screen menu below it, opened by `#menu-toggle`; from 1281px to 1340px the links sit closer and the GitHub icon is hidden. The markup is `src/partials/header.html`, shared by every page: links to the homepage sections, then, after a hairline (`.nav-sep`), the other pages (Docs, Help). `aria-current` marks the section the visitor is in |
| `.badge-alpha` | The release stage, inside `.brand` right after the wordmark: 11px/600 capitals, `--accent` on `--accent-soft`, 4px corners. Not a link and no hover of its own; the brand link's `aria-label` names the stage. Remove the span when the stage ends |
| `.pill`, `.tag`, `.label` | Rounded status link, rounded category tag, small muted label |
| `.hero`, `.hero-copy`, `.hero-visual`, `.hl` | Hero grid; `.hl` is the highlighter block on one word of the headline |
| `.sec-head` | Section heading on 8 columns with a lead on 4 |
| `main > section`, `.alt` | Section rhythm; `.alt` uses `--bg-2` |
| `.rows` / `.row` | Numbered, ruled rows |
| `.cards` / `.card`, `.viz` | Three cards with a small illustration well |
| `.frame`, `.frame-bar`, `.file` | App-window surface with a title or file bar |
| `.seg` | Segmented control: buttons (`aria-pressed` or `aria-selected`) or radio inputs in labels |
| `.split` (`.a`, `.b`), `.sub` | 7 + 4 and 8 + 4 column splits |
| `.tbl`, `.facts`, `.rules`, `.checks`, `.steps`, `.controls`, `.chain`, `.cmd-list` | Table and list patterns, all ruled with `--line` |
| `.code` | Code block; `.s` strings in the accent, `.c` comments muted |
| `.site-footer`, `.close`, `.foot` | Closing statement, then the credit line and links (`src/partials/foot.html`). `.site-footer--slim` is the credit line alone, used under docs pages |
| `.lost` | The 404 page |

Project diagram, not house: `.stack`, `.layer`, `.cell`, `.kernel`, `.conn`, and the routing simulator's `.sim`, `.ladder`, `.slots`, `.scores`, `.verdict`.

## Docs layout

The house layout for documentation, used by the Optimax Docs and Help sections. The template is `src/doc.html`; pages are Markdown under `content/` (rules in `content/CONTRACT.md`), rendered at build time by `scripts/content.mjs`. A new project keeps the layout and changes the section list (`SECTIONS` in `scripts/content.mjs`) and the content.

| Width | Layout |
| --- | --- |
| above 1180px | Three columns in `.wrap.doc`: sidebar 240px, article (up to 760px), "on this page" 200px; 64px between them |
| 900px to 1180px | Sidebar 232px and the article; "on this page" is hidden |
| below 900px | One column: search, then the page list folded behind `.doc-menu-btn`, then the article |

| Class | What it is |
| --- | --- |
| `.doc` | The page grid, below the fixed header. The sidebar and "on this page" are sticky |
| `.doc-side` | Sidebar: search, then the page list. Only the list scrolls, so the search results are never clipped |
| `.doc-search`, `.doc-search-field`, `.doc-search-panel`, `.doc-hit` | Search: a 44px field (`role="combobox"`) and a results panel (`role="listbox"`) that opens below it, 480px wide at most. A result (`.doc-hit`) is a title with an optional `.doc-hit-heading`, a two-line snippet (`.doc-hit-text`) and the section and group (`.doc-hit-where`). Matched words are `<mark>` on `--accent-soft`. The chosen result has `--bg-2` and an accent rule on the left |
| `.doc-menu-btn` | Below 900px, the button that unfolds the page list (`aria-expanded`) |
| `.doc-nav`, `.doc-nav-group`, `.doc-group` | The section's pages on a hairline rail, grouped under 13px/600 labels. Links are `--muted`; the current page is `--ink`, weight 500, with the rail in `--accent-fill` |
| `.doc-toc`, `.doc-toc-title` | "On this page": the article's h2 headings on the same rail; `.here` marks the one being read. Left out when the page has fewer than two |
| `.doc-main`, `.doc-crumb` | Article column: section and group as a 13px crumb, the h1 at `clamp(34px, 3.6vw, 48px)`, the summary as a muted `.lead` |
| `.prose` | The rendered Markdown. Paragraphs and lists hold a 68ch measure at line-height 1.7; h2 is 28px (24px below 900px), h3 is `--t-h3`. Links are underlined and turn `--accent` on hover. `.anchor` is the `#` link that appears beside an h2 or h3 on hover or focus |
| `.codeblock` | Code block: the house `.file` bar (language, `.copy` button) over a scrolling `pre`. No syntax colours |
| `.table-scroll` | A table in a bordered box that scrolls sideways on its own (focusable, labelled) so the page never does |
| `.doc-index`, `.doc-cards` | A generated landing page: each group's pages as cards, two columns, one below 900px |
| `.doc-pager` | Previous and next page, in sidebar order |
| `.doc-status` | A status note at the top of an article: a `.tag` and one sentence in a bordered `--surface` box, with no accent. Used for the "plan, not shipped" note on pages built from external doc sources (`EXTERNAL_DOCS` in `scripts/content.mjs`: Markdown read from elsewhere in the repository at build time, such as `docs/next/`) |
| `.doc-edit` | "Edit this page on GitHub" |
| `.sr-only` | Text for screen readers only |

Rules:

- **One accent mark per list.** The accent appears as the rail of the current page, of the heading being read and of the chosen search result, and as the blockquote rule. Nothing else in the layout is accented.
- **Search needs the script, navigation does not.** `theme-init.js` adds `class="js"` to `<html>`. Without it the search field is not shown and, below 900px, the page list stays unfolded.
- **Keyboard.** `/` focuses search, the arrow keys move through the results, Enter opens the chosen one (or the first), Escape closes the list. A status line (`role="status"`) announces the number of results. When nothing matches, the only option is a link that runs the same search in the other section.
- **Headings.** The page title is the only h1. Heading ids follow GitHub's rules, so an anchor that works in the repository works on the site.
- **Nothing from another host.** The search index is a script built with the site (`assets/search-<section>.<hash>.js`); the page never requests data at run time.

## Checks

`npm test` checks the token block, the contrast of the accent and neutral pairs and of `--on-accent-large`, the fonts and the build. `npm run test:browser` checks both themes, 360px to 1440px without horizontal overflow, reduced motion, and that the fonts on screen are the two shipped families. For the docs layout, `npm test` builds the fixture content in `tests/fixtures/content` and checks the pages, links, heading ids, sidebar and search indexes, and unit-tests the search scorer; `npm run test:browser` checks search by keyboard, the sidebar, the theme and overflow on the fixtures, and walks every real Docs and Help page.
