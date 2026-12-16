---
title: Glossary
summary: Plain definitions of the terms used in Optimax, from roles, ladders, scoring, sessions, data, sync and the context stack.
order: 42
group: Troubleshooting
keywords: [glossary, terms, definitions, orchestrator, executor, advisor, rung, tier, floor, epoch, ledger, exokernel]
---

## The idea

| Term | Meaning |
| --- | --- |
| Exokernel | An operating system design that stays thin and exposes the machine's resources to the program above it, instead of hiding them. For Optimax it means a thin layer that manages an agent session's three resources (process, context, memory) while the application, your Orchestrator, stays in charge |
| Process manager | The part of Optimax that decides which model and effort does each delegated task |
| Context manager | LeanCTX: what enters the context window |
| Memory manager | Graphify and agentmemory: what persists between sessions |

## Roles

| Term | Meaning |
| --- | --- |
| Orchestrator | The model you selected for the session. It plans, delegates, reviews, communicates and decides |
| Executor | A helper that performs a bounded assignment |
| Advisor | A helper consulted for planning, design and difficult decisions. It is read-only and does not implement its own advice |
| Helper | Any Executor, Advisor or reviewer the Orchestrator calls |
| Bounded assignment | A task with a defined outcome, acceptance criteria, owned files and a limit. Tiers apply to assignments, not whole projects |
| Native mode | A host's own orchestration feature (Codex Ultra, Claude Ultracode). Optimax cooperates with it but cannot see or score hidden workers inside it |

## Ladders and scoring

| Term | Meaning |
| --- | --- |
| Ladder | An ordered list of model and effort pairs for a host, lowest to highest. There is an Executor ladder, an Advisor ladder and, for visual design work, a Design Ladder |
| Rung | One position on a ladder, such as Haiku High or Sol Max |
| Effort | The reasoning effort setting of a helper call: Low, Medium, High, XHigh or Max, subject to what the model supports |
| Tier | The complexity class of an Executor assignment: `low`, `medium` or `high`, or `design` for visual design work and final business files. It sets the starting rung |
| Floor | The lowest rung a task may be moved to. For an Executor it equals its tier's starting rung. For the Advisor it comes from the consultation level |
| Advice level | How hard a consultation is: Medium, High or Super High. It sets the Advisor's minimum rung |
| Track | One combination of host, role, tier (Executors only), exact model, effort and epoch whose scores are counted together |
| Epoch | One visit to a rung with one exact model version. A rung change, a model version change or a capability fallback starts a new one |
| Score | A 0 to 5 rating of a delegated result, given by the Orchestrator after independent review |
| Eligible run | A scored run that counts toward learning: independently reviewed, attributed to the exact model and effort that ran, with a distinct execution ID, in the current epoch |
| Window | The five newest eligible runs of a track |
| Five-run rule | Once there are five eligible runs: an average of 4.5 or less moves up one rung, five 5s move down one rung (not below the floor), anything else stays |
| Promotion, demotion | Moving up or down a rung |
| Capability fallback | Skipping upward to the next supported rung because a rung is unavailable. It is not a performance promotion |
| Requested and effective settings | What was asked for versus what a receipt shows actually ran. Only effective, verified settings can be learned from |
| Receipt | Evidence from the host of the model and effort a helper actually used |
| Reservation | A ledger entry made before dispatch that holds a selection. It is not proof that a helper ran |

## Sessions and settings

| Term | Meaning |
| --- | --- |
| Policy | The Optimax rules while it is on: ladders, consultation, delegation and scoring |
| Session state | `unset`, `on` or `off` for the current session |
| Standing default | Your own saved choice, set with `on --scope project` or `--scope user`, that starts sessions on or off |
| Scope | `project` (this checkout) or `user` (all your projects) |
| Kill switch | `OPTIMAX_AUTOACTIVATE=0`: no default applies and sync stops |
| Source | How a session was turned on: `explicit`, or `auto:project`, `auto:env` or `auto:user` |
| Instruction audit | A bounded read of conventional instruction files at activation, reporting possible conflicts for review |
| Recommendation | The model Optimax suggests for the Orchestrator at activation. Advice only |
| SessionStart hook | A read-only startup hook that gives the model context about a default. It cannot enable anything |
| Dispatch guard | A read-only hook, added in 0.7.5, that denies a helper dispatch in a session that is on, unless the helper has a run marker from `prepare` (a line that reads exactly `optimax-run: <run_id>` in a Claude Code brief, a task name on Codex) or an explicit unscored escape. Since 0.7.6 it also denies a follow-up to an assessed helper. It cannot enable anything |
| Stop hook | A read-only hook, added in 0.7.6, that blocks a stop once while prepared runs are neither assessed nor abandoned |
| Abandon | Closes a prepared run that will never be assessed. It scores 0 and never enters a window |
| Guard self-test | A Codex helper named `ox_guard_selftest`. In a guarded on session, the expected denial confirms only that `PreToolUse` call. Admission alone does not diagnose trust |
| Checkpoint | A visible statement before each substantive phase naming who owns the work, or the blocker |

## Data and sync

| Term | Meaning |
| --- | --- |
| Ledger | The append-only CSV of events and scores at `model-perf/<user>-model-perf.csv` |
| Controller | The script (`performance.py`) that reads, validates and updates the ledger one writer at a time |
| User ID | The identity your ledger is named for, found from your GitHub or GitLab login unless you set one |
| Project root | The canonical primary checkout of your project |
| `team.json` | A committed `.optimax/team.json`. It can suggest a default and enable ledger sync. It never turns Optimax on |
| Ledger git sync | Committing and pushing the ledger to a thread branch so learning survives across containers and teammates |
| Reconcile | Aligning your ledger with the default branch: the default branch wins and your rows are replayed on top |
| Publication notice | A fixed warning shown on first sync that your ledger contents become part of git history |
| Relocation | An explicit operation that rebinds a ledger to a project you deliberately moved |

## Context and memory

| Term | Meaning |
| --- | --- |
| Context stack | Graphify, agentmemory and LeanCTX, installed and wired by the bundled skill |
| Graphify | Builds a graph of your code for orientation and structure queries |
| agentmemory | Keeps durable memory across sessions |
| LeanCTX | Handles reads, outlines, search, sandboxed execution, web fetch and path and injection guards |
| `stack.py` | The command line tool of the context stack skill: `status`, `plan`, `install`, `update`, `wire`, `verify`, `doctor`, `repair`, `retire` |
| Consent | Your recorded yes for a tool or opt-in, stored per user and never read from a repository |
| Opt-in | A separate yes for extra work, such as `repair_tool_config` or `telemetry_off` |
| Manifest | Optimax's record of the stack's tools and their versions: `optimax-context-stack/v1` at `~/.optimax/stack/manifest.json` since 0.7.3 |
| `migrate` | The context-stack command that writes the context-stack manifest from a legacy manifest, from Optimax 0.5 to 0.7.2. `migrate --dry-run` previews the result, and the legacy file is never changed |
| Migration (manifest) | The one-time, read-only carry-over of an older `five-tool-stack/v1` manifest into the Optimax manifest. The old file is never changed |
| Retire | Unwire a tool without uninstalling it. RTK and Context Mode are retired in 0.7.0 |

## Review Ladder

| Term | Meaning |
| --- | --- |
| Candidate | The exact code or artifact revision under review: a commit plus working-tree changes |
| Round | One trip up the ladder in round mode, the default: every rung from lowest to highest, with triage after each rung and no fixes between rungs. One fix round follows the top rung, and the review stops when a full round leaves no accepted S1, S2 or S3 |
| Unproven | A finding rated S3 Medium or higher that has no repro, failing test or exact code path. It is carried to the next rung to prove or reject, and it is unresolved if it is still unproven at the top rung |
| Per-rung mode | The opt-in older flow, used only when you name it: two clean passes at each rung before moving to the next |
| Pass | One full fresh review of the whole scope at one rung |
| Clean pass | A per-rung mode term: a complete pass with no unresolved finding, no check gap and no accepted fix for a blocking finding. A pass whose only confirmed findings are S4 is clean |
| Clean streak | A per-rung mode term: consecutive clean passes at a rung. A blocking finding resets it to 0/2; only S4 does not. Two advance the review to the next rung |
| Blocking finding | A confirmed S1, S2 or S3 finding. In per-rung mode it stops a pass from being clean until it is repaired. In round mode, an accepted S1, S2 or S3 plays that role |
| Severity (S1 to S4) | S1 Critical, S2 High, S3 Medium or S4 Low. A finding with no severity is S3 until triage says otherwise |
| Finding | A reported issue, tracked with a stable ID and marked accepted, rejected, deferred, unproven or fixed (confirmed, dismissed or unresolved in per-rung mode) |
| Report-only review | A fixed review with no matching adaptive reservation. It is documented in its review report and adds nothing to learned scores |
