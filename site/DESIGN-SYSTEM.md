# Ālo Labs design system ("Quiet dark")

The Optimax site is the first use of the Ālo Labs open source design system. `src/styles.css` is the whole system in one file: a **house** section that every Ālo Labs project site shares, and one small **project tokens** block that a project edits. This page documents both.

## What a new project changes

1. **The four project tokens**, in the block between `/* ===== PROJECT TOKENS` and `/* ===== END PROJECT TOKENS ===== */`. Set each for light on `:root`, and the dark values once on `:root[data-theme="dark"]`.
2. **The product name**, which lives in the markup: the last `<span>` of `.brand`, the page title and the copy.
3. **The diagram** inside `.hero-visual`, and its rules in section 6 of the stylesheet, marked "Project diagram ... to here".
4. **The hex values that live outside the stylesheet**: the accent in `src/favicon.svg`, and nothing else. The `theme-color` meta uses the house light `--bg` value and stays as it is.

Everything else is the house. Do not add a second accent, and do not hard-code an accent colour outside the block; `tests/build.test.js` fails if you do.

## Project tokens (Optimax: vermilion)

| Token | Use | Light | Dark |
| --- | --- | --- | --- |
| `--accent-fill` | Solid accent surfaces: the headline highlight, the current rung, dots, hover rules | `#D2400C` | `#FF6B35` |
| `--on-accent` | Text and icons on `--accent-fill` | `#FFFFFF` | `#160703` |
| `--accent` | Accent as text, or as a hairline on a neutral | `#AE3306` | `#FF8A5C` |
| `--accent-soft` | Tinted panel behind accented content | `rgba(210,64,12,.11)` | `rgba(255,107,53,.13)` |

Rules for choosing them: `--on-accent` on `--accent-fill` must reach 4.5:1, and `--accent` must reach 4.5:1 on `--bg`, `--bg-2` and `--surface`. That is why the fill and the text accent are two colours. The unit tests compute these ratios.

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
| `.site-header`, `.brand`, `.ver`, `.site-nav`, `.nav-tools` | Fixed header. `.site-nav` is the inline links above 1180px and the full-screen menu below it, opened by `#menu-toggle` |
| `.pill`, `.tag`, `.label` | Rounded status link, rounded category tag, small muted label |
| `.hero`, `.hero-copy`, `.hero-visual`, `.hl` | Hero grid; `.hl` is the highlighter block on one word of the headline |
| `.sec-head` | Section heading on 8 columns with a lead on 4 |
| `main > section`, `.alt` | Section rhythm; `.alt` uses `--bg-2` |
| `.rows` / `.row` | Numbered, ruled rows |
| `.cards` / `.card`, `.viz` | Three cards with a small illustration well |
| `.frame`, `.frame-bar`, `.file` | App-window surface with a title or file bar |
| `.seg` | Segmented control: buttons (`aria-pressed` or `aria-selected`) or radio inputs in labels |
| `.split` (`.a`, `.b`), `.sub` | 7 + 4 and 8 + 4 column splits |
| `.tbl`, `.facts`, `.rules`, `.checks`, `.steps`, `.controls`, `.chain`, `.cmd-list`, `.limits` | Table and list patterns, all ruled with `--line` |
| `.code` | Code block; `.s` strings in the accent, `.c` comments muted |
| `.site-footer`, `.close`, `.foot` | Closing statement, then the credit line and links |
| `.lost` | The 404 page |

Project diagram, not house: `.stack`, `.layer`, `.cell`, `.kernel`, `.conn`, and the routing simulator's `.sim`, `.ladder`, `.slots`, `.scores`, `.verdict`.

## Checks

`npm test` checks the token block, the contrast of the accent and neutral pairs, the fonts and the build. `npm run test:browser` checks both themes, 360px to 1440px without horizontal overflow, reduced motion, and that the fonts on screen are the two shipped families.
