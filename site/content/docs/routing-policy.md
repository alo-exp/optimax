---
title: Routing policy
summary: The Executor and Advisor ladders, tiers and floors, Advisor consultation, the 0 to 5 rubric, the five-run rule, epochs and capability gaps.
order: 21
group: Concepts
keywords: [routing, ladder, executor, advisor, tier, floor, rubric, five-run rule, epoch, promotion, demotion, capability fallback]
---

The routing policy decides which model and effort a delegated helper requests. It is a pair of ordered ladders plus a rule that moves selection along a ladder when independently assessed results justify it. The normative text is [`skills/optimax/SKILL.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/SKILL.md) and [`references/policy.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/policy.md). A ladder is an ordered policy, not a claim that every later rung is universally smarter or cheaper.

## Roles

- **Orchestrator**: your session model. It plans, delegates, reviews and decides. Optimax never changes it.
- **Executor**: does bounded, delegated work such as implementation, tests, research and documentation.
- **Advisor**: gives planning, design and difficult-problem advice. It does not implement its own recommendation, and the Orchestrator checks the advice and owns the decision.

Exact model versions are resolved at use time within the family (Haiku, Sonnet, Opus, Fable, Terra, Sol, Astra). The skill names the current targets as Claude 5.5, Claude Fable 5.2, GPT-6.1 Terra, GPT-6.2 Sol and GPT-6 Astra for the final Codex Design and Advisor rungs, and says to use the latest verified available version of each family. Newer unrelated families do not enter a ladder automatically.

## The ladders

Rungs run from lowest to highest, and arrows mean successive rungs upward. `xhigh` is Extra High.

| Host | Executor Ladder |
| --- | --- |
| Claude | Haiku High → Haiku XHigh → Haiku Max → Sonnet High → Opus Medium → Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Terra Low → Terra Medium → Terra High → Sol Medium → Sol High → Sol Max |

| Host | Advisor Ladder |
| --- | --- |
| Claude | Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Sol High → Sol Max → Astra XHigh |

| Host | Design Ladder, for visual design work and final business documents |
| --- | --- |
| Claude | Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Sol High → Sol Max → Astra Max |

## Executor tiers and floors

Each bounded Executor assignment is classified, not the whole project. The tier sets the starting rung and that rung is also the floor: performance can move a task up from it and back down to it, never below. Low, medium and high use suffixes of the host's Executor Ladder. Design has its own ladder, not a suffix of the Codex Executor Ladder. The number is the zero-based index on the applicable ladder.

| Tier | When it applies | Claude start and floor | Codex start and floor |
| --- | --- | --- | --- |
| `low` | Localized, explicit behavior, few dependencies | Haiku High (0) | Terra Low (0) |
| `medium` | Connected decisions or investigation | Haiku Max (2) | Terra Medium (1) |
| `high` | Substantial uncertainty, interacting invariants, consequential failure modes | Sonnet High (3) | Terra High (2) |
| `design` | Visual design work: UI and screens, web pages and landing pages, slides and decks as visuals, images, illustrations, design systems, and final PDF, Word, PowerPoint, Google Docs or Slides generation | Opus High (0) | Sol High (0) |

Policy v6 merged the former `business_doc` tier into `design`, so final PDF, Word, PowerPoint, Google Docs and Slides generation runs on the Design Ladder. Spreadsheets and research or content drafting that feed a business artifact use ordinary complexity tiers, and prose and code stay on the `low`, `medium` and `high` tiers. Do not relabel work to obtain a preferred model.

`design` is a separate tier for visual design work and for final business-document generation, not a complexity level. Its track is separate from every other tier, and its independent rungs are Claude Opus High, Fable Medium, Opus XHigh and Fable High, or Codex Sol High, Sol Max and Astra Max. Mixed tasks are split, so only the visual or final-document part is `design`. The routing helper `session_policy.executor_tier` takes a `work_kind` of `general`, `visual_design` or `business_doc`, and the last two both return `design`.

## Advisor track and consultation

The Advisor has one performance track per host and no complexity tier. In controller JSON its tier is `null`; a non-null Advisor tier is invalid.

**Consultation is mandatory for every plan or design**, including planning for a low task, architecture, implementation plans, material replanning and substantive design changes. Outside planning and design, consult when a Medium-or-higher issue arises, such as unresolved uncertainty, conflicting evidence, repeated failed repairs or a consequential decision the Orchestrator cannot assess. Routine low execution needs no consultation. The Orchestrator thinking alone is not consultation, even on the same model: use a separate invocation of the selected Advisor, with a bounded read-only brief. Executor output cannot satisfy the requirement.

The consultation context (`advice_level`) sets a minimum starting rung:

| Advice level | Floor rung | Claude Advisor | Codex Advisor |
| --- | --- | --- | --- |
| `medium` | 0 | Opus High | Sol High |
| `high` | 1 | Fable Medium | Sol Max |
| `super_high` | 2 | Opus XHigh | Astra XHigh |

Claude Fable High is the fourth escalation rung. It is reached through normal performance or capability rules and is not a fourth context level. Fable 5.2 costs about twice Opus 5.5 per token, and high-context Claude consultations now start at Fable Medium. The advice level is provenance recorded on each prepared run. It is not a separate score track and not an Executor tier. Raising the level enforces its floor; lowering it alone never demotes an already selected Advisor. Low-task planning uses the Medium baseline.

If no eligible Advisor can be invoked, the skill requires reporting the exact blocker, continuing independent authorized work and leaving the dependent plan or design unfinalized unless the user grants an exception.

## The 0 to 5 rubric

The Orchestrator owns every score and assesses the assignment's acceptance criteria against actual evidence: correctness, completeness, verification, maintainability and presentation where relevant.

| Score | Meaning |
| --- | --- |
| 0 | Unusable result |
| 1 | Major failure |
| 2 | Substantial deficiencies requiring rework |
| 3 | Useful result with material gaps or incomplete verification |
| 4 | Strong result with minor deficits |
| 5 | Fully verified and complete within the assigned scope |

Score the delivered assignment, not how much the Orchestrator later repaired it. Cost, latency and self-confidence are never a quality score. For Advisor runs, assess the advice: factual grounding, constraint compliance, completeness of the decision analysis, failure-mode handling and the usefulness of its validation plan. A criterion that depends on a later experiment keeps its assessment provisional.

## The five-run rule

Executor tracks are keyed by `(host, executor, tier, exact model ID, effort, step-entry epoch)`. Advisor tracks use `(host, advisor, exact model ID, effort, step-entry epoch)`.

1. Only independently assessed, attributed results are eligible.
2. Take the five newest eligible assessments on the track's current epoch, ordered by UTC assessment timestamp with CSV append order breaking ties.
3. With fewer than five, keep the current rung.
4. Average of 4.5 or less: move up one available rung.
5. Five scores of 5: move down one available rung, never below the tier floor or the current Advisor consultation's floor.
6. Anything else: stay. If a full window keeps the rung, the next eligible assessment rolls the window forward.

With five whole-number scores, the highest average that triggers a move up is 4.4, so 4.6 and 4.8 stay and 5.0 triggers a move down where permitted. A 4.5 average is not attainable, and the policy keeps the source threshold exactly.

Individual defects need bounded rework whatever the average, and rework is a separately identified and assessed run. After two unsuccessful repair cycles on one issue, diagnose inputs, decomposition, assumptions or verification before another attempt. At the top of a ladder the rung is kept, and the fix is to change decomposition, inputs or verification, never to lower the quality bar.

## Epochs

An epoch identifies one visit to a rung with one exact model version. A fresh epoch begins on:

- a rung change,
- an exact model version change,
- a capability-driven fallback,
- a changed role-policy lineage, or
- explicitly unrecoverable attribution.

A return to a previously used rung also starts fresh. A changed advice level that keeps the rung preserves the epoch and window. Late results from an old epoch are kept as history but excluded from the new window, and unrelated runs never reset or advance a track.

On the move to policy v5, each retired Claude track starts a fresh epoch with reason `policy_migrated`. That is a migration, not a performance promotion, and its window starts empty. On the move to policy v6, each `business_doc` track moves to the `design` tier with reason `policy_migrated`. A track at its old floor starts at the design floor, so Codex Sol XHigh becomes Sol High, and a track above its floor keeps its rung. If a `design` track already exists for that platform, it wins and nothing moves. This is also a migration, not a performance promotion, and its window starts empty.

## Capability gaps

Discover supported model and effort pairs before launch.

- **Adaptive selection**: an unsupported or inaccessible rung is skipped upward to the nearest supported one, with a fresh epoch and a reported capability fallback. This is not a performance promotion. If nothing higher exists, report the blocker. A transient network failure is not evidence that a rung is unsupported, and availability changes apply prospectively.
- **User-directed fixed rung**: an unsupported rung blocks. There is no upward substitution and no silent skip. See [Review Ladder](review-ladder.md).
- **Effort mismatch**: a requested Max that actually ran at High is recorded as High and does not count as a Max result.
- **Missing receipts**: the absence of an effective-settings receipt alone does not block permitted dispatch. The run is reported with requested-only attribution and excluded from learning.

## Execution boundary

While Optimax is on, substantive execution (implementation, regression-test authoring, research deliverables, documentation, release preparation and semantic fixes) goes to a bounded Executor, including low-complexity work, rework and work after compaction. An Advisor consultation is not an Executor assignment. The root keeps user communication, coordination, planning with Advisor consultation, source inspection, independent review, running existing tests for acceptance and authorized publication.

Before each substantive phase the Orchestrator publishes a checkpoint naming the actual assignment ID and owner, or a concrete blocker or user-granted exception. Capacity, quota, missing tools and missing receipts never automatically authorize root implementation. For new or changed executable behavior the skill also requires test-driven development and reports of the observed red and green runs. Dependencies are satisfied only when the Orchestrator accepts a result, never on a helper's self-report.

These are instructions to the model. The checkpoint validator checks a snapshot the host supplies. Trusted hooks enforce specific rules: the dispatch guard checks prepared markers or allowed unscored escapes, blocks follow-ups it can match to assessed or abandoned runs, and checks review briefs and tool calls where supported. `UserPromptSubmit` checks review prompts, and `Stop` blocks once per Stop chain while prepared runs are open. `OPTIMAX_AUTOACTIVATE=0` disables scored dispatch, follow-up and Stop checks, but review checks stay on unless `OPTIMAX_GUARD=0` is set. See [ledger and controller](ledger-and-controller.md) for the commands and [architecture](architecture.md) for what is code versus instruction.

## Policy versions

The current policy is `optimal-ultra-ladder-v7`. Frozen v1 through v6 registries validate historical events against the policy that produced them. Version 2 adopted the Executor ladders, version 3 the expanded Advisor ladders and consultation floors, and version 4 added Claude Opus Max as the fourth Advisor rung. Version 5 adds the Fable rungs, removes Opus High from the Claude Executor ladder, removes Opus High and Opus Max from the Claude Advisor ladder, and adds the `design` tier. Version 6 merges the `business_doc` tier into `design` and rejects `business_doc`. Version 7 revises all three routing ladders on both hosts and gives Design its own rung indices. The `design` tier exists from v5 onward: earlier registries reject it.

On v4 to v5 adoption, compatible Codex Executor and Advisor lineage and windows are preserved. The Claude Executor tiers and the Claude Advisor track retire their v4 lineage and start a fresh epoch at the nearest v5 rung at or above their old rung, with reason `policy_migrated`. Executor v4 Opus High maps to Opus XHigh. Advisor v4 Opus High maps to Opus XHigh, and Advisor v4 Opus Max maps to Fable High. A v4 Claude run assessed after adoption is excluded. Optimax versions before 0.7.1 cannot read a v5 ledger, so upgrade every machine and thread that shares a synced ledger together before any of them adopts v5. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption, so do the same before any of them adopts v6. The historical `optimal-ultra-ladder-v1` through `v6` identifiers remain intact.

On adoption of policy v6, every track except the `business_doc` tracks is kept with its epochs and windows. Each `business_doc` track moves to `design` on the next prepare for its platform unless a live `design` track already exists there. `status` reports the pending moves as `pending_migrations`. A `business_doc` run assessed after adoption is excluded with `policy_changed`, and `prepare` rejects `business_doc`.

On v6 to v7 adoption, all Executor, Design and Advisor tracks retire on both hosts. Their next preparation uses the mapped pair and starts a fresh epoch with `previous_epoch`, an empty window and reason `policy_migrated`, not a performance move. Late receipts from a retired lineage are excluded with `policy_changed`. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. A ledger created by 0.7.6 starts on v7 even before any adoption row, so versions before 0.7.6 cannot read it either. Update every machine and thread that shares a synced ledger before any of them adopts v7.
