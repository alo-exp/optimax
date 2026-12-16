---
title: What is Optimax
summary: A plain-language overview of what Optimax does, what it leaves alone, and what has been tested.
order: 10
group: Getting started
keywords: [overview, what is optimax, exokernel, orchestrator, executor, advisor, routing, context, memory, limits, verification]
---

Optimax brings Ultra-level planning and parallelization to Claude Code and Codex, without the Ultra cost, with the right model for every step. Ultracode in Claude Code and Ultra in Codex are the hosts' own multi-agent orchestration modes. Optimax is built to match them, or do better, in an ordinary session: it plans the work with an Advisor's check, has your host run every ready task in parallel, and sends each delegated task to the lightest model and effort that scores well on your own work. This is the design goal; no benchmark yet compares Optimax with those modes.

The way it does this is an exokernel: Optimax is a cost-optimizing exokernel for Claude and Codex. An operating system kernel manages scarce resources for the programs above it. An agent session has three of them, and Optimax gives each a single owner while staying thin.

| Resource | Question | Who handles it |
| --- | --- | --- |
| Process | Which model, at which effort, does this delegated task? | Optimax's controller and a score ledger |
| Context | What enters the context window, and how compressed? | LeanCTX |
| Memory | What persists after the session ends? | Graphify and agentmemory |

The model you start your session with stays the **Orchestrator**. It plans, delegates, checks results and decides. Optimax does not change it.

## What it does for you

- **Routes delegated work.** Optimax sends bounded tasks to an **Executor** and asks an **Advisor** for planning and design advice. Each has a ladder of model and effort pairs, from lowest rung to highest. See [how routing works](how-routing-works.md).
- **Learns from scored results.** The Orchestrator checks each delegated result independently and gives it a score from 0 to 5. After five eligible scores for a kind of task, the ladder can move up or down one rung. The scores are kept in a plain CSV file on your machine. See [your data](your-data.md).
- **Offers a Review Ladder.** A separate, explicitly invoked skill runs staged review, repair and verification of a scope you define. See [Review Ladder](review-ladder.md).
- **Installs and checks a three-tool stack.** Graphify (structure), agentmemory (memory across sessions) and LeanCTX (reads, search, sandboxed execution, web fetch) are installed, wired and verified only with your explicit consent. See [context stack](context-stack.md).
- **Can share learning across a team.** A repository can opt in to syncing the score ledger through git so cloud threads and teammates keep learning. See [team sync](team-sync.md).

## What it does not do

- It does not enable itself. Installation, loading the skill, a committed team setting or a teammate's choice never turn it on for you. Only an explicit `on`, a standing default you set yourself, or an environment default `OPTIMAX_DEFAULT=on` you set yourself, does. The hook does not itself record an `on` event: it only tells the model to run the explicit `on` flow.
- It does not change your Orchestrator model, effort or native host settings. When you turn it on it can recommend a model, and you decide.
- Most instructions rely on the host to follow them. Trusted hooks check dispatches and follow-ups, block a stop while prepared runs are open, and enforce review rules on supported prompts and tool calls. It cannot guarantee that a model or effort is available to your account, or verify what hidden native workers did. [What Optimax cannot do](limits.md) explains each of these limits and what to do about it.
- It does not install software, change your global instructions or publish anything without your authorization.

Turning it off does not uninstall the plugin or change native mode settings.

## Where it runs

Optimax works with Claude Code and Codex. The ladders use each host's own model families: Haiku, Sonnet, Opus and Fable on Claude; Terra, Sol and Astra on Codex. A Claude Orchestrator uses the Claude ladders and a Codex Orchestrator uses the Codex ladders. Optimax never mixes providers or calls an outside paid API because a rung is missing.

Windows controllers need a Python 3 interpreter. Native Windows installation and execution are untested; portable tests cover the locking paths on POSIX only.

## What has been tested

Testing is dated and narrow. The [verification report](https://github.com/alo-exp/optimax/blob/main/docs/VERIFICATION.md) has the exact evidence. In summary:

- **Codex.** Version 0.2.0 passed discovery, session controls and one bounded native Advisor/Executor test-driven fixture on Codex CLI 0.167.0-alpha.4.1 (15 November 2026). Hook loading was investigated on Codex CLI 0.172.0 (29 November 2026), which led to the 0.3.1 fix. The released 0.4.0 package passed live Codex acceptance on 30 November 2026.
- **Claude Code.** Version 0.2.0 passed isolated discovery, controls and resume, and a direct helper test-driven fixture on Claude Code 2.1.283. Later runs on Claude Code 2.1.332 (Linux, print mode, Haiku) exercised the startup hook, standing defaults and ledger sync. These runs loaded the plugin for one session only, which does not qualify a persistent marketplace installation.
- **Not covered by live testing:** full Ultra or Ultracode modes, parallel Executor scheduling, authenticated helper effort, adaptive learning, native Windows, and complete ladder execution. A Codex smoke test of the released 0.4.0 package ran `prepare`, `assess` and `sync --push` on a branch using the old `OPTIMAX_SYNC=1` enabler. No Codex run of the 0.6.0 team gate is recorded, and Windows was not exercised for sync.
- **0.7.0 stack changes.** The move from five tools to three is covered by automated tests described in the project's development log. The verification report does not record a live-host run of those changes.

## Version history that you may notice

| Version | What changed for users |
| --- | --- |
| 0.3.0 | Standing defaults (`on --scope` with `project` or `user`), a read-only startup hook, and team-file suggestions |
| 0.3.1 | Fixed Codex ignoring the startup hook; you must trust the hook once with `/hooks` |
| 0.4.0 | A git-tracked ledger is bound to its repository, not its path; first opt-in ledger sync |
| 0.5.0 | The context stack skill and `stack.py` (five tools at the time) |
| 0.6.0 | Ledger sync is per project through a committed `.optimax/team.json`, never per person |
| 0.7.0 | The stack is three tools (Graphify, agentmemory, LeanCTX); RTK and Context Mode are retired |
| 0.7.1 | Policy v5: Fable rungs on the Claude ladders, Opus High and Opus Max removed, and a Design Ladder for visual design work. Claude tracks start a fresh epoch with reason `policy_migrated` |
| 0.7.2 | A read-only receipt finder (`receipt.py`) and trusted-ID guidance, a documented Codex re-trust after every upgrade, and an opt-in that lets LeanCTX's `ctx_execute` run Python and JavaScript |
| 0.7.3 | Optimax owns its context-stack manifest (`optimax-context-stack/v1` at `~/.optimax/stack/manifest.json`), migrated automatically from the older one, which is never changed |
| 0.7.4 | Policy v6: the `business_doc` tier merges into `design`, so final PDF, Word, PowerPoint, Google Docs and Slides generation runs on the Design Ladder. Codex business-document work starts at Sol High. Business-document tracks move with reason `policy_migrated` |
| 0.7.5 | A read-only dispatch guard denies helper dispatches that have no prepared run marker, in a session that is on. Codex users trust it under `/hooks`. `prepare` returns the marker and refuses a model revert unless the request allows it. Codex model guidance uses the dated IDs `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6-astra`. The startup hook no longer writes `__pycache__`. The ledger binding error names the bound root and the `relocate` command |
| 0.7.6 | The guard reads an exact marker line, guards helpers that start helpers and denies follow-ups to an assessed helper. Codex has no model and effort fallback, neither host has a `controller_error` escape (Claude Code dropped the `controller-error` escape), and the `ox_guard_selftest` denial confirms only the tested `PreToolUse` call. The new `Stop` hook blocks a stop while prepared runs are open, and `UserPromptSubmit` checks review prompts. Codex users must trust both new hooks. The controller takes requests on stdin, adds `abandon`, `doctor` and `doctor --repair`, reports the primary checkout, tolerates a damaged ledger, and needs only Python 3.9. Policy v7 updates the helper ladders and starts fresh scoring windows. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. A ledger created by 0.7.6 starts on v7 even before any adoption row, so versions before 0.7.6 cannot read it either. Update every machine and thread that shares a synced ledger before any of them adopts v7. |

Expect changes between versions. The current version is 0.7.6.

## Next steps

[Install Optimax](install.md), then follow the [quick start](quick-start.md). Terms such as rung, tier and epoch are explained in the [glossary](glossary.md).
