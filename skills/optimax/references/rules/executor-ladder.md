# Executor Ladder and tiers

## Executor Ladder

The arrows mean successive rungs upward. `xhigh` means Extra High; `medium` means Med. Use the latest verified available version of each family; current targets are Claude 5.5, Claude Fable 5.2, GPT-6.1 Terra, GPT-6.2 Sol, and GPT-6 Astra for the Advisor's final Codex rung. Before `prepare`, reuse each track's recorded `model_id` from `status` rather than these names ([platform selection](../platforms.md)).

| Host | Executor Ladder, lowest to highest rung |
| --- | --- |
| Claude | Haiku High → Haiku XHigh → Haiku Max → Sonnet High → Opus Medium → Fable Medium → Opus XHigh → Fable High |
| Codex | Terra Low → Terra Medium → Terra High → Sol Medium → Sol High → Sol XHigh → Sol Max |

Classify each **Executor bounded assignment**, not the entire project. The user-directed low, medium, and high ladders use the following starting rungs and downward floors. Each is the corresponding suffix of the host's Executor Ladder; performance cannot lower it below that starting rung:

| Tier | When it applies | Claude start/floor | Codex start/floor |
| --- | --- | --- | --- |
| `low` | Localized, explicit behavior, few dependencies | Haiku High (0) | Terra Low (0) |
| `medium` | Connected decisions or investigation | Haiku Max (2) | Terra Medium (1) |
| `high` | Substantial uncertainty, interacting invariants, consequential failure modes | Sonnet High (3) | Terra High (2) |
| `design` | Visual design work: UI and screen design, web pages and landing pages, slides and decks as visual artifacts, images, illustrations, diagrams as visuals, design systems and visual styling. Also final business-document generation: PDF, Word, PowerPoint, Google Docs or Slides files. Not prose, copy, non-visual code, back-end work or architecture documents. Mixed tasks are split, and only the visual or final-document part is `design`. | Opus Medium (4) | Sol High (4) |

Spreadsheets and research or content drafting that feed a business artifact use ordinary complexity tiers, and only the final generation of the PDF, Word, PowerPoint, Google Docs or Slides file is `design`. Prose and code stay on the `low`, `medium` and `high` tiers. Do not relabel work to obtain a preferred model. The three ordinary ladders reflect the user's adopted policy; a tier can move down only to its floor. The `business_doc` tier no longer exists under policy v6, and `prepare` rejects it.

The three ordinary Executor ladders and the Design Ladder are explicit:

| Executor tier | Claude progression | Codex progression |
| --- | --- | --- |
| `low` | Haiku High → Haiku XHigh → Haiku Max → Sonnet High → Opus Medium → Fable Medium → Opus XHigh → Fable High | Terra Low → Terra Medium → Terra High → Sol Medium → Sol High → Sol XHigh → Sol Max |
| `medium` | Haiku Max → Sonnet High → Opus Medium → Fable Medium → Opus XHigh → Fable High | Terra Medium → Terra High → Sol Medium → Sol High → Sol XHigh → Sol Max |
| `high` | Sonnet High → Opus Medium → Fable Medium → Opus XHigh → Fable High | Terra High → Sol Medium → Sol High → Sol XHigh → Sol Max |
| `design` | Opus Medium → Fable Medium → Opus XHigh → Fable High | Sol High → Sol XHigh → Sol Max |

**Design Ladder.** The `design` tier has its own Executor track, separate from every other tier. Its rungs are the suffix of the host Executor ladder from its floor: Claude Opus Medium → Fable Medium → Opus XHigh → Fable High, and Codex Sol High → Sol XHigh → Sol Max. Route visual design work and final business-document generation through `session_policy.executor_tier(complexity, work_kind=...)`. The `visual_design` and `business_doc` values both return `design` regardless of complexity. The other `work_kind` value is `general`, the default, which uses the complexity tier (a missing complexity counts as medium). A `work_breakdown.readiness` item may carry the same optional `work_kind`. Do not relabel work to obtain a preferred model.
