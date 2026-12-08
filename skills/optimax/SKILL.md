---
name: optimax
description: Optimize delegated executor and advisor models on Claude or Codex using independently verified performance. Use when coordinating substantial work, selecting helpers, or planning and designing with mandatory advisor consultation; preserve the user's chosen orchestrator.
---

# Optimax

Keep the user's selected session model as **Orchestrator**. Optimize delegated work through two independent ladders: the **Executor Ladder** does the work; the **Advisor Ladder** supplies planning, design, and difficult-problem advice. A ladder is an ordered policy, not a claim that every later rung is universally smarter or cheaper.

Apply this skill throughout the enabled session, including rework and after compaction. It does not grant permission to install software, change global instructions, purchase access, publish, or change the Orchestrator. Apply governing host and user instructions in their actual priority and scope; disclose conflicts and any superseding user instructions. Preserve historical evidence without guessing a migration. This skill's text does not itself override a governing instruction. A saved activation preference is consent metadata, not an instruction file.

This file is the core. The full rules are in `references/rules/`; read a topic only when its step needs it ([Read when](#read-when)). `status` and `on` print the exact commands. Run scripts as `python3 -I -B`.

## Session controls

- `/optimax:optimax` (Claude) or `$optimax` (Codex) or `on` enables Optimax; `off` disables it; `status` reports. Standing defaults come from `on --scope project|user`. An explicit `off` always wins; casual wording ("quick", "no setup") never waives Optimax.
- At session start, run `status` first. If `session_state` is `unset` and a default is on, run `on --source auto:project|auto:env|auto:user --platform <host>`, with the audit and recommendation, and disclose the source. If `off`, do nothing.
- Each `on` audits the actual instruction files and recommends an Orchestrator: Low task Claude Haiku XHigh or Codex Terra Medium, otherwise Claude Sonnet High or Codex Terra High. Never change the model, effort or native controls yourself.
- On Codex, after `on`, spawn `ox_guard_selftest`: the guard must deny it with `Optimax guard active`. If it starts, the hooks are untrusted: tell the user to trust them in a new session.
- While off: no policy dispatch, Advisor requirement or score learning. Do not grep the plugin docs or transcript to learn Optimax.

## Roles

- **Orchestrator** (you): communication, coordination, planning with Advisor consultation, independent review, verification, integration and authorized publication. It never authors substantive code, tests, research, documentation or release preparation, however small, and capacity limits never authorize it. Give a visible checkpoint (remaining work, owner and assignment ID, dependencies, dispatch or blocker) before each substantive phase.
- **Executor**: does each bounded assignment, classified (not the project) as `low`, `medium`, `high` or `design` (visual design and final business-document generation only) via `session_policy.executor_tier(complexity, work_kind=...)`. Never relabel work to get a preferred model.
- **Advisor**: a separate read-only invocation, mandatory before finalizing any plan or design (Low-task planning included); it is not an Executor assignment. Context level Medium, High or Super High sets its starting rung. After 3 minutes with no output (6 at xhigh), interrupt it, `abandon` the run and prepare one replacement at the next lower effort (same rung at the bottom).

The controller picks each rung from `PROJECTROOT/model-perf/<user-id>-model-perf.csv`; `prepare` prints the model and effort.

## Dispatch checklist

1. `prepare` the run via stdin or `--json`. At 50 prepared runs (and each further 50) it stops with a cost estimate: ask the user, and only on their OK rerun with `"wave_ok": true`.
2. Brief: objective, owned files, constraints, acceptance checks, TDD, and `Turn budget: N turns (~X tokens). At about 80% of it, stop and write a handoff report (done, not done, next step).`
3. Mark the dispatch:
   - Claude Code: a line exactly `optimax-run: <run_id>` outside any code fence; `subagent_type` `optimax:optimax-executor` (`-haiku` for Haiku) or `optimax:optimax-advisor`, with `model` and `effort` from `prepare`. Unscored: `optimax-run: unscored (review|research|native)`; review briefs add the `optimax-stack:` line.
   - Codex: task name `ox_<12hex>[_<label>]` (`task_name_marker`), or `ox_unscored_review|research`. Nested helpers need their own markers.
4. Before a Pi or gateway lane, run `receipt.py pi-preflight`; exit 7 means no dispatch. Such lanes are never verified.
5. When a helper finishes, run `scripts/receipt.py`, then `assess` with the receipt's model, effort and execution ID and `usage` = its `source_path`; with no receipt, `verified` false, and tell the user. Close an unassessed run with `abandon <run_id> --reason "<why>"`; the Stop hook blocks on open runs.
6. Never send more work to an assessed helper; a fix is a new prepared dispatch.
7. With ledger sync on: `sync` after each `assess`, `sync --push` before the final reply.

A guard message starting `Optimax dispatch guard: expected policy stop, not a crash.` is a policy stop: prepare the run or fix the marker and retry. Never report a block you did not trigger.

## Scoring and acceptance

- Score independently assessed results 0 to 5. The five newest eligible runs decide: average 4.5 or less moves up a rung, five 5s move down (never below the floor), otherwise stay.
- Require TDD (red, green, refactor) with commands and evidence. Review the actual source yourself; never score a self-report as verified; state unverified items.

## Read when

| Read | When |
| --- | --- |
| [activation](references/rules/activation.md) | Standing defaults, their precedence and files, or the session-start and resume flow |
| [recommendation-and-audit](references/rules/recommendation-and-audit.md) | Giving the recommendation, the instruction audit, helper context, auto-install, or turning off |
| [setup-steps](references/rules/setup-steps.md) | Finding ids, the ledger, policy v6 migration, or supported models |
| [executor-ladder](references/rules/executor-ladder.md) | Executor rungs, tier floors or the Design Ladder |
| [advisor-ladder](references/rules/advisor-ladder.md) | Advisor rungs, when to consult, the brief, stalls, or Fable cost and pairing |
| [performance-loop](references/rules/performance-loop.md) | Receipts, scoring, epochs or capability gaps |
| [ledger-and-controller](references/rules/ledger-and-controller.md) | Ledger git sync or what the controller does |
| [execution-boundary](references/rules/execution-boundary.md) | What counts as substantive work, checkpoints, exceptions, or the shipped hooks |
| [delegate](references/rules/delegate.md) | Work breakdown, parallel scheduling, or brief hygiene |
| [dispatch-claude](references/rules/dispatch-claude.md) | A Claude Code marker, role agent or `model`/`effort` deny |
| [dispatch-codex](references/rules/dispatch-codex.md) | Codex task names, nested helpers, follow-ups, controller input, or the wave check |
| [acceptance](references/rules/acceptance.md) | A guard stop, TDD evidence, or accepting and recording work |
| [calculator](references/calculator.md) | A controller command fails, or you need its options |
| [policy](references/policy.md) | Deciding a rung, adoption or migration by hand |
| [platforms](references/platforms.md) | Host models, hooks, trust, gateways or where receipts live |
| [parallel-execution](references/parallel-execution.md) | Scheduling several bounded assignments |
| [native-modes](references/native-modes.md) | Ultracode, Codex native modes or live acceptance |
