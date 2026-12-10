---
title: How routing works
summary: How Optimax picks the model and effort for delegated work, how results are scored, and when a ladder moves up or down.
order: 21
group: Using Optimax
keywords: [routing, ladder, executor, advisor, orchestrator, tier, rung, floor, score, five-run rule, epoch, model selection]
---

When Optimax is on, your session model (the Orchestrator) does not do everything itself. It hands bounded pieces of work to helpers and picks which helper model and effort to use from a ladder. This page explains the ladders, how a task gets its starting rung, how scores move it, and where the limits are.

## The roles

- **Orchestrator.** The model you selected for the session. It plans, delegates, checks results, talks to you and owns the decisions. Optimax never changes it.
- **Executor.** A helper that does a bounded assignment: implementation, writing tests, research, documentation, release preparation.
- **Advisor.** A helper that gives planning, design and difficult-problem advice. It is read-only for that consultation and does not implement its own recommendation. The Orchestrator checks the advice and makes the decision.

## The ladders

A ladder is an ordered list of model and effort pairs, from the lowest rung to the highest. Optimax uses the latest available version within each named family. A ladder is a policy order, not a claim that every later rung is smarter or cheaper in every case.

**Executor ladder**

| Host | Rungs, lowest to highest |
| --- | --- |
| Claude | Haiku High, Haiku XHigh, Haiku Max, Sonnet High, Opus Medium, Opus High, Fable Medium, Opus XHigh, Fable High |
| Codex | Terra Low, Terra Medium, Terra High, Sol Medium, Sol High, Sol Max |

**Advisor ladder**

| Host | Rungs, lowest to highest |
| --- | --- |
| Claude | Opus High, Fable Medium, Opus XHigh, Fable High |
| Codex | Sol High, Sol Max, Astra XHigh |

**Design Ladder**, for visual design work and final business documents

| Host | Rungs, lowest to highest |
| --- | --- |
| Claude | Opus High, Fable Medium, Opus XHigh, Fable High |
| Codex | Sol High, Sol Max, Astra Max |

## Task tiers and starting rungs

The Orchestrator classifies each bounded Executor assignment, not the whole project. The tier sets the rung it starts on, and that rung is also its floor: results can move a task up from it, never below it.

| Tier | When it applies | Claude start and floor | Codex start and floor |
| --- | --- | --- | --- |
| `low` | Localized, explicit behavior, few dependencies | Haiku High | Terra Low |
| `medium` | Connected decisions or investigation | Haiku Max | Terra Medium |
| `high` | Substantial uncertainty, interacting invariants, consequential failure modes | Sonnet High | Terra High |
| `design` | Visual design work: UI and screens, web pages and landing pages, slides and decks as visuals, images, illustrations, design systems. Also the final generation of PDF, Word, PowerPoint, Google Docs or Slides files | Opus High | Sol High |

Spreadsheets and research that feed a business file use the ordinary tiers, and prose and code stay on the `low`, `medium` and `high` tiers. Optimax does not allow relabeling work to get a preferred model. Visual design work, and the final generation of a business file, uses the `design` tier, with its own track, and the Design Ladder. Mixed tasks are split, so only the visual or final-document part is `design`. Policy v6 merged the old `business_doc` tier into `design`. Its current ladder uses its own rung indices, not a slice of the ordinary Codex Executor ladder.

## How the Advisor is chosen

The Advisor has one track per host and no tier. Its starting rung depends on how hard the consultation is:

| Consultation level | Claude minimum | Codex minimum |
| --- | --- | --- |
| Medium | Opus High | Sol High |
| High | Fable Medium | Sol Max |
| Super High | Opus XHigh | Astra XHigh |

Claude Fable High is the fourth rung, reached through ordinary performance or capability rules, not by a consultation level. Fable 5.2 costs about twice Opus 5.5 per token. High-context Claude consultations now start at Fable Medium. A harder question raises a too-low selection. An easier question alone never lowers an Advisor that has already earned a higher rung.

The Orchestrator must consult the Advisor, in a separate invocation, before it finalizes any plan or design, including planning for a low task. It also consults when it hits unresolved uncertainty, conflicting evidence, repeated failed repairs or a consequential decision it cannot assess. Routine low-complexity execution needs no consultation. If no eligible Advisor can be called, Optimax reports the exact blocker and leaves the dependent plan unfinalized rather than substituting the Orchestrator's own thinking.

## How results are scored

Each delegated result is reviewed independently by the Orchestrator and given a score from 0 to 5.

| Score | Meaning |
| --- | --- |
| 0 | Unusable |
| 1 | Major failure |
| 2 | Substantial deficiencies requiring rework |
| 3 | Useful, with material gaps or incomplete verification |
| 4 | Strong, with minor deficits |
| 5 | Fully verified and complete within the assigned scope |

Cost, speed and a helper's own confidence are never used as a score. Individual defects still require bounded rework whatever the average.

## The five-run rule

A track is one combination of host, role, tier (for Executors), exact model, effort and epoch. Once a track has five eligible runs, the five newest decide what happens next:

- Average of 4.5 or less: move up one rung.
- Five scores of 5: move down one rung, never below the floor.
- Anything else: stay.

With five whole-number scores, the highest average that triggers a move up is 4.4, so 4.6 or 4.8 stays put. Examples: scores 4, 5, 4, 5, 4 average 4.4 and move up. Scores 5, 5, 4, 5, 5 average 4.8 and stay. Scores 5, 5, 5, 5, 5 move down if the task is above its floor.

If a rung is unavailable on your account, the adaptive selection skips upward to the nearest supported rung and reports a capability fallback. Optimax does not skip downward, and at the top of a ladder it stays put and tells you to improve the task breakdown, inputs or verification.

### Epochs and eligibility

An **epoch** is one visit to a rung with one exact model version. A new epoch starts when the rung changes, the exact model version changes, a capability fallback happens, or the rule set changes. When Optimax 0.7.1 adopts policy v5, each Claude track that moves to its new rung starts a new epoch with reason `policy_migrated`. When Optimax 0.7.4 adopts policy v6, each `business_doc` track moves to the `design` tier with the same reason. A track at its old floor starts at the design floor, so Codex Sol XHigh becomes Sol High, and a track above its floor keeps its rung. In both cases that is a migration, not a performance promotion, and its window starts empty. Late results from an old epoch are kept but do not count in the new window. A run counts only if it was independently reviewed, was attributed to the exact model and effort that actually ran, has a distinct execution ID and was run while Optimax was on. Under policy v7, the next preparation of any retired track starts a fresh epoch and an empty window with reason `policy_migrated`. Old scores remain in the ledger.

`receipt.py` always refuses a Codex child rollout containing copied parent history (records flagged `inherited_user_message`); that run cannot be assessed. Launch the helper with fresh context instead, for example `fork_turns: "none"` where the host supports it.

After a helper finishes, Optimax looks for the host's own record of which model and effort actually ran. On Claude Code that is the helper's transcript in the session's `subagents/` folder, and on Codex it is the helper's session file under `~/.codex/sessions`. A bundled read-only script, `receipt.py`, finds it and exits nonzero when it cannot. If a host cannot confirm which model and effort actually ran, work can still be dispatched with the requested settings, but that result is reported as requested only and is left out of learning. A requested Max that actually ran at High is recorded as High.

## What you will see

- A visible checkpoint before each substantive phase, naming the owner of the work and the actual assignment, or a concrete blocker.
- For each run: the requested model and effort, the verified effective settings or an explicit "unknown", the independent assessment, and the ladder decision.
- Code briefs that require a failing test first, then the smallest fix, then a passing run.

Capacity limits, quota or missing tools do not move the work to the Orchestrator on their own. Optimax queues or replans and reports the blocker. If a rule needs the Orchestrator to do substantive work itself, it needs a new explicit exception from you.

## Limits

- Optimax cannot create a model selector that your host does not offer. If your surface cannot choose a helper's model and effort, it reports that.
- Native modes (Codex Ultra, Claude Ultracode) can hide helper models or effort. Opaque native workers are not scored, so optimization there is partial.
- Helper model and effort are set on each helper call, never by changing your session model or a global setting.
- The controller records what it is told. It does not launch helpers or authenticate providers, and a reservation in the ledger is not proof a helper ran.
- Live testing has not covered adaptive learning over many runs. See [what has been tested](what-is-optimax.md#what-has-been-tested).

The limits that apply to Optimax as a whole are on [what Optimax cannot do](limits.md).

## If something goes wrong

- The Advisor cannot be reached or a rung is blocked: [troubleshooting](troubleshooting.md#optimax-says-it-is-blocked).
- You want to see your scores: [your data](your-data.md).
- Unfamiliar word: [glossary](glossary.md).
