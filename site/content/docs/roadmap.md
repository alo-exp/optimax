---
title: Roadmap
summary: The planned work after 0.7.0, taken from the product vision and architecture documents, clearly marked as plans and not shipped features.
order: 44
group: Contributing
keywords: [roadmap, planned, future, 0.8, enforcement, meter, plan card, agent plugins, team sync, cross-host, benchmark]
---

**Everything on this page is planned. None of it is in Optimax 0.7.0.** It summarizes two design documents written on 2 December 2026, the [product vision](vision.md) and the [architecture and design](architecture-and-design.md), both published here in full. They describe the version after 0.7.0, record decisions D1 to D14 as confirmed by the owner on that date, and are written for contributors implementing releases 0.8, 0.9, 0.10 and 1.0. Plans change as they meet evidence, and the documents themselves list open questions and items to verify against primary sources before building. Where this page and the shipped behaviour on the other pages differ, the other pages describe what exists.

The Fable rungs and the Design Ladder (decision D17) shipped early, in 0.7.1; see [routing policy](routing-policy.md).

## Direction

The headline of the next version is learned routing plus parallel planning: the right model for every step, and the right width for every task, with a promise that routing cannot be skipped quietly. The plans keep the stance of the current design: the host executes, and Optimax measures, plans and compiles what it learns into files the host already reads. Optimax stays a plugin made of skills, hooks and generated host configuration with standard-library Python scripts behind its skill commands. The plans rule out a separate command-line program, daemon, proxy or user interface.

## Planned releases

| Release | Theme | Planned content |
| --- | --- | --- |
| 0.8, "Routing you can't skip" | Learned routing that cannot be skipped, with a meter alongside | Per-role compiled routing with a dry-run diff, apply and revert; a delegation brief; reading back which model actually ran; yielding to Claude Code's native advisor when configured; a read-only settings audit; a meter for both hosts reporting list-price cost and quota-weighted cost; ledger v2 fields and an accepted-outcome definition; enforcement hooks; an Agent Plugins 1.0 manifest; one-step activation in cloud sessions; a much shorter main skill file |
| 0.9, "Learn and plan" | Routing that proves itself, parallelism with limits | The five-run learner running on the richer ledger; test results wired to the ledger; a plan card (task graph with verdict, width, ownership check and rung per node) with a contract file; an advisory budget guard; a public benchmark; optional extras for CI and team gates, whose placement is proposed |
| 0.10, "Team and cross-host" | Shared learning, use of two plans | Git aggregation and pooled priors for reporting only; team decision rules written into native files; a cross-host headroom view with opt-in dispatch; learned width per task type; an opt-in, off-by-default export schema for community priors |
| 1.0 | Prove it | Published benchmark and A/B results reported as measured, ledger schema frozen, supported host-version matrix pinned |

If 0.8 has to give scope, the plans move the own-workload A/B and the marketplace submission, not enforcement.

## Enforcement (planned for 0.8)

Today the package ships a read-only `SessionStart` hook. Version 0.7.5 added a read-only `PreToolUse` dispatch guard, which denies a helper dispatch in an enabled session unless the helper carries a run marker from `prepare` (a brief line on Claude Code, a task name on Codex) or an unscored escape. Version 0.7.6 extends it to follow-ups and nested helpers and adds a read-only `Stop` hook that blocks a stop once while prepared runs are open. Those are the only enforcement hooks shipped so far. The plan adds hooks as the one place a host runs code regardless of what the model decides. They would apply the learned rung on every delegation, record a receipt of which model actually ran, inject the shared contract, and block only a few choke points: a delegation with no identifiable role or tier, a large edit by the orchestrating model itself, a high-tier spawn with no Advisor consultation recorded, ending a session with unassessed runs or unpushed ledger rows when sync is on, writes to Optimax or host control files, and the model turning Optimax off. Turning off stays the user's switch.

The plan states its limits. Enforcement can make compliance automatic and skipping visible, and it cannot make skipping impossible: a model can still change files through scripts, MCP write tools or host paths that never use the spawn tool, and users can disable hooks. The compliance rate that a planned audit command would report is meant to be the honest product claim. On Codex the plan ships a partial, audit-level version with a parity table, because Codex hooks need user trust and do not run in cloud orchestration. Only a managed or organisation setup, where an admin force-enables the plugin, is a true cannot-skip tier. The release is gated on a corpus of real sessions replayed through the gates showing near-zero false blocks, and the numbers for the small-edit allowance are proposals that corpus must set.

## Meter and ledger v2 (planned)

A read-only meter would read host telemetry and transcripts and report list-price dollars, cache-miss cost, quota-weighted cost (an estimate until calibrated per user), attribution by subagent, skill and plugin, and Optimax's own overhead, with a net-savings line. Ledger v2 would be CSV schema 3 with task class, role, host, the exact model observed, effort, cost fields, wall-clock time, width and the accept or reject result. These feed reports and not rung moves: the plans keep the five-run rule unchanged, and pooled priors from teammates seed visibility only.

## Parallel planning (planned)

Optimax would produce a plan card and a per-run contract file, and recommend parallel width only for independent parts with clear file ownership, usually three to five workers, with worktrees required for parallel writes. The host still does the executing. The current [parallel-execution reference](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/parallel-execution.md) and readiness helper, which validate a supplied snapshot, are what ships today.

## Manifest and packaging (planned)

The plan adopts Agent Plugins 1.0, with a root `plugin.json` as the canonical manifest, portable skills, per-host hooks in vendor namespaces, a generated Claude Code manifest checked for drift in CI, and `.codex-plugin/plugin.json` kept only for older Codex. This reverses a current rule. Today a root `plugin.json` is refused by `build_release.py` because Codex CLI 0.172.0 preferred it and ignored the hook. The design's first packaging task is to test on the latest Codex whether hooks declared in vendor namespaces load, and its checks must be inverted deliberately. The same document also lists SHA-256 checksums for every archive, signed releases (tool undecided) and pinned versions as next steps for releases. See [releasing](releasing.md) for what exists now.

## Explicitly not planned

The vision lists what Optimax will not do: no runtime, scheduler, user interface, daemon or proxy; no rebuilding of what hosts provide (subagents, worktrees, workflows, native memory, the Claude advisor); no shell-output compression; no history rewriting; no telemetry by default or as a hidden option; no cross-provider dispatch without the user's yes; and no enforcement claim that a host cannot support. Deferred or cut items include automatic cross-provider dispatch as a default, a local-model rung, an admin report, a self-hosted sync server and blocking model-switch hooks.

## Open questions

The architecture document lists eighteen design questions and a verification list. Examples are how mixed-version teams interact with sync and a schema 3 ledger, whether requested-effort rows should be eligible for learning, how to attribute an accepted outcome to earlier advice, what counts as a phase for the small-edit allowance, whether the once-per-session publication notice is enough when sync turns on automatically, and whether Codex loads hooks declared under a root manifest. The verification list covers vendor limits and behaviours that must be checked on primary pages before encoding them. If you want to work on a planned item, start by reading the matching section of the architecture document and raise the open question it carries before building. See [contributing](contributing.md) for how to propose and test a change.
