# Optimax architecture and design

**Status:** Design for 0.8 and later releases, written against the v0.7.5 baseline; first written 2026-12-02; revised 2026-12-04 (kernel re-scope, then the policy v7 routing and learning rule, then the value proposition). Optimax is now the minimal kernel for general AI work: process, context and memory, with per-run usage attribution. Work patterns (advisor, plan card, review ladder, completion and delegation policy) moved to a workflow layer, described only by the kernel interface they use and tracked in [workflow-layer-backlog.md](workflow-layer-backlog.md). Decisions D1 to D37 are recorded in section 12. D1 to D15 and D17 were confirmed on 2026-12-02. D16 was made by the Orchestrator. D18 to D20 were decided by the owner on 2026-12-02. The Dec 3 and Dec 4 cards are D21 to D31, and amend D2, D5, D10, D13, D14, D15 and D20. The policy v7 decisions of 2026-12-04 are D32 to D36, and amend D9. D37 records the owner's value proposition of 2026-12-04 and amends D10 and D31. The research is the deep research report (project files, 2026-12-03). Every row marked [W] belongs to the workflow layer and [S] to the solution layer; unmarked rows are kernel.

**Audience:** contributors implementing releases 0.8, 0.9, 0.10 and 1.0. **Maintainer:** [Ālo Labs](https://alolabs.dev). **Licence:** MIT.

## 1. Summary

Optimax is the minimal kernel for general AI work on Claude Code and Codex. It keeps the exokernel stance: the host is the mechanism, because it spawns subagents, picks models, compacts context, stores memory and writes logs, and Optimax is the smallest resource policy and enforcement layer on top. The kernel manages four resources:

- **Process.** Which model and effort run each delegated task, learned from scored results, plus admission: concurrency limits, write ownership, isolation and a run table.
- **Context.** What enters each window, through which cache-safe channel and within what budget, plus one shared channel between workers.
- **Memory.** What persists, in which scope, with provenance and expiry.
- **Accounting.** Per-run usage attribution, read from the host's own numbers. There is no user-facing meter (D22).

The kernel gives workflow packs one enforcement mechanism: a single hook dispatcher per host event, into which kernel and pack rules are registered (D13). It has no opinion about how work should be done: "consult an advisor before planning", "review until two clean passes" and "go three wide" are workflow. Optimax is a plugin only (D4) and never launches agents, proxies traffic or runs a daemon. Under D20 it never does what the host already does and announces every responsibility it takes over.

```
+--------------------------------------------------------------------+
| SOLUTIONS [S]: dashboards, usage views, SSO, gateways              |
+--------------------------------------------------------------------+
| WORKFLOW LAYER [W]: packs (advisor, plan card, review ladder,      |
|   completion, delegation discipline, ...)  see the backlog         |
+---------------------------^----------------------------------------+
                            | pack manifest, rules, syscalls (4.8)
+---------------------------+----------------------------------------+
| OPTIMAX KERNEL: process | context | memory | accounting            |
|   + dispatcher per hook event, ledger, session model (section 4)   |
+---------------------------^----------------------------------------+
                            | reads logs, writes consented config
+---------------------------+----------------------------------------+
| AGENT HOST (mechanism): Claude Code, Codex                         |
+--------------------------------------------------------------------+
```

**Value proposition (D37).** Optimax lifts the host's own planning and parallelization to the level of the hosts' Ultra modes without the Ultra cost. Planning before work and parallelization are core value and count in comparisons. The kernel boundary does not move: the kernel supplies the mechanisms (scheduling and learning, admission and the run table, context budgeting, memory), and the planning and parallel-decomposition packs supply the policy. Section 2.2 maps the parts. Doing as well as or better than Ultra mode is a goal to be proven by the Ultra A/B (section 9.3), not a current claim.

The boundary was confirmed by the owner on 2026-12-04 (D21). Enforcement is stated honestly: compliance is free because hooks do the bookkeeping, and skipping is never silent because what gets past the choke points is recorded and shown. The compliance rate in `/optimax:audit` is the product claim, and only the managed tier is can't-skip. Success is tracked, not promised (D12).

## 2. Design principles and constraints

### 2.1 Principles

1. **Measure, schedule and gate; never run agents.** Optimax reads logs, writes small static files and Optimax state, and uses hooks as the controller: they reserve runs, set the rung per invocation, record receipts and enforce registered limits. A hook may apply a compiled decision to one call or hold a stop until a registered gate is met; it never starts agents, changes the session model or edits the conversation. Hooks write only Optimax state (section 4.7).
2. **Host first (D20).** Optimax never does what the host does. Each mechanism enforces (hook), guides (host-native channel) or takes over (registered and announced), and Optimax yields when a native equivalent exists. This is an internal design rule, not a public commitment (D12).
3. **Evidence over folklore.** A routing decision needs an observed model, an observed cost and an accepted outcome.
4. **Consent before any write.** Writes outside Optimax's ledger and derived caches need a recorded yes, shown first as a diff. Consent is per user and never read from a repository file.
5. **Stay thin.** Optimax's own footprint has a CI budget, and that budget applies to every pack. A feature with zero or negative net savings is dropped.
6. **Compliance is free; skipping is never silent.** Anything automatable is done by a hook, so the model has nothing to skip. The rest is held at a registered choke point or recorded and shown. Enforcement never blocks the user's own choices, a block gives one line with the exact next step, and repeated blocks are bounded.
7. **Mechanism in the kernel, policy in packs.** The kernel provides the means to record, rewrite, deny or hold a stop. Whether a workflow should is the pack's decision, declared in a manifest and subject to the same latency, output and consent rules.

### 2.2 The kernel boundary and its resources

A mechanism belongs to the kernel when it passes these four tests, applied in order. This was proposed by the Advisor and confirmed by the owner (D21).

1. **Mechanism or policy.** If an item decides whether or how work proceeds, it is policy and belongs to the workflow layer. If it is the means by which any such decision is carried out, measured or enforced, it is kernel. A deny hook is kernel; "deny large root edits" is workflow. A score record is kernel; "a review must pass twice" is workflow.
2. **Every pattern or one pattern.** If two or more unrelated patterns need it, it is kernel. If only one pattern needs it, it is workflow, even if it is first-party and on by default.
3. **Kernel integrity.** Anything that protects the kernel's own data or guarantees is kernel even when it looks like policy: ledger durability, the hold on unpushed shard bytes, self-protection, user-only off and read-back eligibility.
4. **Views are solutions.** Anything that only presents kernel data across hosts, users or organisations is solution layer. The kernel keeps its own introspection (`status`, `audit`, `explain`, `runs`), as an operating system keeps `ps`.

Scheduler tables are kernel because the scheduler cannot run without them. The Executor ladders and tier floors (D17, D18, D19) ship with the kernel. Role-specific tables are registered by the pack that owns the role: the Advisor ladder and its context floors ship as the advisor pack's data.

| Resource | Mechanism (host) | Kernel primitive |
|---|---|---|
| Process | Subagents with `model` and `effort`, per-invocation overrides, Codex custom agents and `[agents]`, worktrees, concurrency caps, workflows, agent teams | Scheduler (ladders, learner, router), role registry, compiler, admission (width cap, write leases, limits), run table, `spawn_remote` |
| Context | Compaction, deferred MCP tools, output limits, hook caps | Cache-safe channels with one shared budget, the SessionStart state block, the contract channel for workers, context drivers (Graphify, LeanCTX) |
| Memory | Claude auto memory, `CLAUDE.md`, `AGENTS.md`, `.claude/rules/`, Codex Memories | Memory driver (agentmemory) on everywhere, scopes and recall, `memory.publish` with provenance and expiry |
| Accounting | `/usage`, `/status`, OpenTelemetry, session logs | Per-run usage attribution joined to `run_id`, read-back of what actually ran, the unattributed count |

The public tagline is "Ultra-level planning and parallelization, without the Ultra cost". Its subline, which says how, is: the right model for every step, and the right width for every task. Routing keeps the cost down, and the width half belongs to the workflow layer, which sets a width and leases that the kernel enforces. Updated 2026-12-04: since D37 the value proposition leads, and the width half is core value and first priority, not an optional extra, though its placement in the workflow layer is unchanged. The tagline is the target wording; copy that states it as achieved waits for the Ultra A/B (D12).

**Delivering the value proposition (D37).** The promise is Ultra-level planning and parallelization at materially lower cost. Each part maps to a kernel mechanism and a workflow policy. The kernel never decides a plan or a width; packs decide, and the kernel enforces and measures. This keeps D21's boundary while making planning and parallelization core value.

| Part of the promise | Kernel primitive (mechanism) | Workflow pack (policy) [W] |
|---|---|---|
| Lower cost than Ultra mode | Scheduler and learner: each cell runs on the cheapest rung it has earned, within floors, with the token tie-break on down moves (section 4.2). Per-run usage attribution is the evidence (section 4.4) | Routing packs (D36) |
| Planning before work | Phase boundary and `phase.current`, `plan.open` and `plan.close`, the role registry for the Advisor role, `ladder.get` | Advisor (consultation before plan exit, D23), plan card (verdict, ownership and rung per node, D24) |
| Parallel speedup | Admission: width cap, write leases, the worktree variant for the second writer, and the run table (section 4.2) | Plan card width and the parallel-decomposition policy: independent parts only, learned width per task type (D7) |
| No duplicated context across workers | Context budgeting, the contract channel and cache-safe channels (section 4.5) | Contract-first rule for a `parallel` verdict |
| Learning across runs | Memory scopes and recall (section 4.6), the ledger (section 4.3) | Team pack |
| Proof | The A/B harness with the Ultra arm (section 9.3) and the public benchmark (section 9.4) | Workflow benchmark (width arms) |

Review ladders, test-first policies and best-of-N stay ordinary workflow packs. They are not part of the value proposition's first priority.

### 2.3 Constraints

| Constraint | Rule |
|---|---|
| Language | Pure Python standard library, 3.9 or later. Every TOML read or edit is guarded (`tomllib` exists from 3.11) and degrades to printing a snippet. |
| Footprint | No daemon, proxy, gateway or UI. No network in the compiler, learner, router or attribution; only the context-stack installer and git sync use it, both consented. |
| Hooks | Command hooks only. Hooks may write Optimax state. The 0.7.6 stop hook runs no subprocess; the SessionStart hook may run a bounded, read-only git config identity lookup. Hot-path gates use the standard library only and never replay the ledger. Output stays under the stricter host cap. |
| Licence | MIT core. Only OSI-approved licences in the default stack and required dependencies. Avoid AGPL, PolyForm Non-Commercial, Elastic and Commons Clause. |
| Telemetry | None (section 8.3). |
| Packaging | One plugin for both hosts (D14, revised 2026-12-03): host manifests only, a build guard against a root `plugin.json`, and an Agent Skills format check on every `SKILL.md`. Skills are portable; hooks and agents are written per host. No separate CLI (D4). Cowork and ChatGPT follow later; control features stay coding-first (D1). |
| Extension | The only extension point is a pack manifest compiled into the per-event dispatcher (section 4.8). First-party packs ship inside the same plugin. A repository file never enables a pack. |

### 2.4 Cache safety rules

At Opus 5.5 and Sonnet 5.5 prices a cache read costs 0.05 times base input and a 5-minute write 1.25 times, so one miss on a long prefix costs about 25 times a hit (derived from the vendor table). Optimax must never cause one, and packs inherit these rules:

1. Ship skills, agents and hooks, not tool definitions. Plugin skills, agents and hooks are appended after the conversation and are cache-safe. MCP servers are safe only when tool search defers them.
2. Keep the MCP tool set static for a session; declare context-stack servers at session start.
3. Never set `model:` in an Optimax skill or command. A different model for a skill is a model switch. A lint test enforces this, for every pack.
4. Route through subagent definitions and per-invocation parameters, never `/model` or `/effort` in the main thread. A subagent has its own cache, so the main cache stays intact.
5. No timestamps or per-turn varying text in system prompts or tool descriptions. Dynamic state (contract, run state) arrives as messages.
6. Recommend `subagentPromptCacheTtl=1h` (or per-subagent `cacheTtl`) for long fan-outs, because subagent caches default to 5 minutes. A 1-hour write costs 2 times base input and pays back after two reads, so the advice is conditional.
7. Enforce with hooks, not permission deny rules. A bare tool deny removes a tool definition (a path-scoped rule is believed not to; verify), which breaks the cache when tool search is off and would also bind subagents. Plugins cannot ship permission rules (verify). Hook text (deny reasons, `additionalContext`, `systemMessage`) arrives as appended messages, and `updatedInput` changes only the subagent's own prompt and cache. PreToolUse and PostToolUse `additionalContext` forced a measured 22k-token cache rewrite (claude-code #83913), so notices ride on SessionStart and on deny reasons only, never on every turn.
8. **What is cache-safe (deep research, 2026-12-03).** A per-call rewrite picks the subagent's model before its first request, so the main cache is untouched (reasoned from vendor documentation, not measured). Plugin hooks do not invalidate the cache (vendor documentation). SessionStart and UserPromptSubmit context lands in the message layer (experiment E3 on Claude Code 2.1.326 read the same 27,010 cached tokens with and without the hook; local and partial). What breaks the cache: `/model` or `/effort` in the main thread, tool-set changes, and plugin mods that set `breakPromptCache` or reroute with `turn.step`. A cache-stable layout lint and a cache-hit arm in the A/B harness check Optimax's own footprint (0.8).

The context allocator (section 4.5) enforces rules 5 and 7 for every pack: a channel that is not cache-safe is refused at manifest compile time.

### 2.5 Support matrix

A data file (proposed: `skills/optimax/data/support-matrix.json`) lists tested host versions, per-capability floors and the latest version the canary checked. A version outside the window gives a warning, except in log adapters, which refuse unknown schemas (section 4.4). Known floors:

| Capability | Floor | Source |
|---|---|---|
| Per-invocation subagent effort | Claude Code 2.1.292 | `platforms.md` |
| `agent_id`, `parent_agent_id` in OTel | Claude Code 2.1.310 | Claude Code docs |
| `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` | Claude Code 2.1.257 | Claude Code docs |
| Codex subagents, hooks, plugins | Live-tested on CLI 0.172.0 | `INSTALL.md`, Codex docs |
| `Agent` PreToolUse rewrite of `model` and `effort`; matcher name `Agent` | Tested on Claude Code 2.1.326 and 2.1.334, from project-settings hooks, one run per condition. Auto mode needs `permissionDecision: "allow"`. Plugin delivery untested (0.8 entry gate) | Deep research report, T9 (E1, E1b, E9) |
| Stop and SubagentStop block continues the work | Tested on Claude Code 2.1.326, from project-settings hooks. Documented host cap: default 8 | Deep research report, T9 (E2) |
| `agent.spawn` mod hook (teammates, resumes) | Availability and fields unverified; a 0.8 entry test (CP-E4) | Claude Code mod documentation |
| `ExitPlanMode` hookable | Unverified; needed in 0.8 by the advisor pack (section 11.1, item 7) | Claude Code hook docs |
| Hook input fields used by the gates (`agent_id`, `agent_type`, subagent transcript path, `stop_hook_active`) | Unverified on both hosts; pinned per host version once confirmed (section 11.1) | Claude Code and Codex hook docs |
| Status-line rate-limit fields | Claude Code documents them in status-line input (verify the version floor); Codex unverified | Claude Code docs |

### 2.6 Word caps and overhead

Optimax must pay for itself visibly, and the rule is the same for every pack (D25). Each `SKILL.md` has at most 1,500 words and each reference file at most 2,000 words, a cap proposed for 0.8 (section 9.6). In 0.7.5 `SKILL.md` is about 4,560 words, `calculator.md` about 7,580, `policy.md` about 6,060, `platforms.md` about 2,660, `parallel-execution.md` about 2,210 and the review ladder skill about 2,260, so all of them are over. Controller work moves into hooks, and pattern text (advisor, delegation, test-first) leaves the kernel skill for the packs that own it, which is how the caps are met. `calculator.md` becomes unloaded developer documentation. Fewer instructions also means fewer to skip. The overhead table is proposed in section 9.6.

## 3. Kernel overview

### 3.1 Layers

```
+---------------------------------------------------------------------+
| ORCHESTRATOR SESSION (the user's chosen model; never changed)       |
| reads: brief, rules, SessionStart context   does: plan, delegate,   |
|                                                   decide, accept    |
+------------------------------^--------------------------------------+
                               | brief, rung, width, findings,
                               | contract view, team rules
+------------------------------+--------------------------------------+
| WORKFLOW PACKS (manifest: roles, rules, takeovers, tokens, ladders) |
+------------------------------^--------------------------------------+
                               | kernel interface (section 4.8)
+------------------------------+--------------------------------------+
| OPTIMAX KERNEL (skills + hooks + stdlib scripts behind commands)    |
|                                                                     |
|  Usage attribution -> Ledger v2 -> Learner -> Compiler / Router     |
|        ^                ^   ^                      |  (agents, TOML,  |
|        |                |   |                      |   brief, diff)   |
|        |           Gates + scores           Admission (width, leases)|
|                                                                     |
|  DISPATCHER per hook event: kernel rules, then pack rules           |
|  (spawn router, receipts, Stop hold, self-protection, user-only off)|
|  Context (channels, contract, drivers)   Memory   Session model     |
+------------------------------^--------------------------------------+
                               | reads logs and OTel (read-only)
                               | writes compiled config (consented)
+------------------------------+--------------------------------------+
| AGENT HOST (mechanism)                                              |
| Claude Code: subagents, 34 hook events, OTel, JSONL, auto memory    |
| Codex:       subagents, ~14 hook events, rollout JSONL, [agents]    |
+---------------------------------------------------------------------+
```

**Dispatcher layer.** Command hooks between the Orchestrator and the host act as the controller (section 4.7). The Orchestrator keeps three jobs: naming the role and tier in one header line, writing the brief, and accepting or rejecting work on a reviewer run or a gate. Managed policy and a git and CI backstop sit outside the kernel.

### 3.2 Data flow

```
host logs / OTel --> attribution --> Ledger v2 --> Learner --> compiled config + brief --> host
       ^                                 ^   ^                                                |
       |                                 |   +-- gate results, scores, reverts                |
       +------------------- observed-model read-back <--------------------------------------+
```

The loop is closed by read-back: the learner counts only runs whose observed model and usage were confirmed, so `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution and fallback chains show up as mismatches and cannot corrupt the ledger. It is driven by hooks, not model-run steps, so the ledger does not depend on the model remembering to write it. Where a host path never fires the hooks, the gap is detected and counted (section 4.7).

### 3.3 Starting point and deltas

The baseline is v0.7.5: the stack is Graphify, LeanCTX and agentmemory, the ladders are policy v6, and the Optimax skill still carries controller work in the model's instructions.

| Area | Today (0.7.5) | Next version |
|---|---|---|
| Ledger | Event-sourced CSV, schema 2, one file per user | Schema 3 with per-session shards, HLC event identity and new event types; schema 2 frozen as genesis (section 4.3) |
| Routing | The Orchestrator picks a rung each time; `dispatch_guard.py` denies a spawn without a reservation marker | Generated per-role agents; the spawn hook sets the rung through `updatedInput`; built-in `Explore` and `Plan` left alone (D27); a missing header takes the role floor |
| Hooks | `SessionStart` and a dispatch guard | One dispatcher per event; hooks write only Optimax state; `Stop` may run one read-only `git status --porcelain` |
| Activation | `on` is a model-run step | One step; the hook turns `on` itself when a standing default exists (section 5.2) |
| Learning rule | Policy v6: five-run window up, five straight 5s down | Policy v7 (D32): floors from a recorded rubric and risk flags, an immediate up move on a capability failure, risk-dependent and verified down moves, and a token tie-break on down moves only (section 4.2). Built first on the 0.7 line (section 10.1) |
| Usage | Not recorded per run | Per-run attribution from the host's own numbers (section 4.4) |
| Extension | Patterns hard-coded in the skills | Pack manifest and syscall surface (section 4.8) |
| Skill size | `SKILL.md` about 4,560 words | At most 1,500 words per skill (D25) |
| Team sync | Enabled by a committed `.optimax/team.json`; the model runs the sync steps | Automatic for on sessions; `OPTIMAX_SYNC=0` opts out; the Stop hold checks the push |

## 4. Kernel subsystems

Every name below is proposed unless it already exists in the repository. Optimax is a plugin only (D4). Its commands are skill commands: `/optimax:<name>` in Claude Code and `$<name>` in Codex, each backed by standard-library Python scripts inside the plugin (proposed under `skills/optimax/scripts/`), which the skill runs as `python3 -I <path>`. The kernel commands are: `compile`, `brief`, `gate`, `ledger`, `explain`, `audit`, `runs`, `ladder`, `contract`, `memory`, `team`, `dispatch`, `bench` and `status`, plus the user-only tokens `on`, `off` and any token a pack registers. They leave `performance.py` and `activation.py` in place. There is no separate CLI and no standalone distribution. Workflow patterns appear in this document only as the kernel interface they call (section 4.8); see [workflow-layer-backlog.md](workflow-layer-backlog.md) for the patterns.

### 4.1 Session model

**Responsibility.** Decide whether Optimax is active in a session, in which mode, and who may change that.

**Activation.** One step. With a standing default (consented, never read from a repository file), the SessionStart hook writes session state `on` itself. Otherwise `/optimax:optimax on` runs the activation flow and instruction audit. In cloud or ephemeral sessions, with no stable user identity or home directory, `on` infers the user and the ledger path and discloses what it inferred (open question 9). A committed `team.json` may suggest but never enable activation, and enabling or disabling a pack uses the same consented standing defaults.

**Modes.** `strict`, `audit` and `off`, chosen with the standing default; managed policy can pin the mode.

| Mode | Behavior | Default |
|---|---|---|
| `strict` | Registered gates deny or hold at their choke points. Bookkeeping hooks run. | Kernel rules on Claude Code from 0.8. Each pack rule declares its own default mode (section 4.8) |
| `audit` | Gates do not deny. Each would-be denial is recorded as a `bypass` event. This is the documented user opt-out and is ledgered. | Codex in 0.8, where hooks cannot yet block |
| `off` | Every gate checks `off` first, reads one small JSON file and exits. Set only by the user. | Never the default |

**Enforcement level.** Each session records `enforcement: full | partial | audit`, and every ledger row carries it. `full` means every gate the host supports is active and verified at session start, `partial` that some events are unavailable or failed, and `audit` that the session only records. Learning can exclude unenforced rows (open question 8), and reports never overclaim. The level is a fact about what ran; the mode is the policy the user chose.

**User tokens.** UserPromptSubmit is the only authentic user channel. It turns typed `/optimax:off`, `/optimax:on` and explicit user model instructions into one-turn tokens that gates check. A pack registers its own token names in its manifest, and the kernel mints them only from typed user text. The model cannot mint one.

**Phase.** A kernel concept that packs depend on (open question 7): the span between two UserPromptSubmit events, plus a boundary at plan exit. `phase.current` is read-only. The kernel keeps no per-phase counters; packs keep theirs in pack state.

**Escape hatches.** `/optimax:off` is a skill with `disable-model-invocation: true` on Claude Code, or `allow_implicit_invocation: false` on Codex, and works through the token even if other state is corrupt. `OPTIMAX_ENFORCE=0` in the user's shell is a kill switch the model cannot change. Stop's requirement can always be met by one reviewer spawn or a user token, and reviewers and `budget_exempt` roles stay spawnable.

### 4.2 Process

**Responsibility.** Decide which model and effort run each delegated task, learn from scored results, and admit or refuse spawns within registered limits. This is the headline of the kernel (D10).

#### Scheduler tables

The Executor ladders and tier floors are kernel data, implemented in `ladder.py` (policy v5 in 0.7.1, v6 in 0.7.4). The Advisor ladder and its context floors (D17) are registered by the advisor pack.

| Step | Claude Executor | Codex Executor |
|---|---|---|
| 0 | Haiku High | Terra Low |
| 1 | Haiku XHigh | Terra Medium |
| 2 | Haiku Max | Terra High |
| 3 | Sonnet High | Sol Medium |
| 4 | Opus Medium | Sol High |
| 5 | Fable Medium | Sol XHigh |
| 6 | Opus XHigh | Sol Max |
| 7 | Fable High | none |

| Tier | Claude floor | Codex floor | Work |
|---|---|---|---|
| low | Haiku High (0) | Terra Low (0) | Cheap, mechanical |
| medium | Haiku Max (2) | Terra Medium (1) | Routine |
| high | Sonnet High (3) | Terra High (2) | Hard or risky |
| design | Opus Medium (4) | Sol High (4) | Visual design and final business documents (D18, D19) |

A cell starts at its floor and is never moved below it, and a task is never relabelled to reach a higher rung. Policy v5 replaced only the two Claude ladders (lineage `executor-v5`, `advisor-v5`); the Codex lineages stay `executor-v2` and `advisor-v3`. A retired Claude track starts a fresh epoch at the mapped rung with reason `policy_migrated`, never lower, and a v4 Claude run assessed after adoption is excluded as `policy_changed`. Policy v6 migrated `business_doc` tracks to `design` the same way, keeping a higher-earned rung. Fable 5.2 costs about twice Opus 5.5 per token, so a struggling cell can climb to Fable without a person deciding; cost never moves a rung up or blocks an up move (D9 as amended), and the planned control is budget-aware scheduling (section 4.4). Open: the API advisor pairing for a Fable executor, and Haiku-floored cells with prompts above 100,000 tokens (section 11).

**Policy v7 (`optimal-ultra-ladder-v7`, D32).** The ladders and tier floors above are unchanged. All four lineages (Claude and Codex, Executor and Advisor) get a new v7 lineage id. At adoption every track keeps its current rung and starts a fresh epoch with reason `policy_migrated`, as at v4 to v5 (D34). v6 rows are never rewritten and replay under v6; a v6 run assessed after adoption is excluded as `policy_changed`, and no v6 row feeds a v7 window. An older controller refuses the adoption row, as it did for the 0.7.1 and 0.7.4 adoptions. The rule is selected by each row's policy version, so v1 to v6 keep today's rule unchanged.

**Floor table (v7, kernel-enforced).** Prepare stores a four-axis rubric with every Executor spawn: ambiguity, reasoning, blast radius and risk, each 0 to 3. It also stores `risk_flags`, a subset of `security`, `migration`, `money`, `public_interface` and `deploy`, and an `unsure` flag. The kernel derives two floors from them and prepare rejects a tier below the rubric floor. The tables are policy data, and a static test checks they are monotone (a higher rubric never gives a lower floor).

| Rubric | Minimum tier |
|---|---|
| Any axis is 3, or the sum is 8 or more | high |
| Any axis is 2, or the sum is 4 or more | medium |
| Otherwise | low |
| `unsure` set | one tier above the row that applies (capped at high) |
| Tier `design` | Exempt: `design` is chosen by work type (D18, D19) |

| Risk input | Run floor (`run_floor`) |
|---|---|
| Rubric risk 3, or any risk flag | One step up: `low` runs at least at the `medium` floor, `medium` at the `high` floor, and `high` and `design` each at their own floor plus one rung |
| Otherwise | None |

Any risk flag forces rubric risk to 3. The rubric `risk` axis is the single risk input to both the run floor and the down-move need (section 4.2, Learner). `run_floor` raises one run; it never moves the cell. Above `high` the run floor is the `high` floor plus one rung, never the `design` floor: `design` is a work type, not a risk level (owner, 2026-12-04). A spawn with no rubric is prepared as today (D13: a missing header takes the role floor), sets no rubric floor and has unknown risk, and `status` counts it.

#### Learner

Keep the five-run window (D9) and choose each cell's next rung from independently assessed scores, under the policy v7 rule (D32). The **cell** is host, role and tier floor, plus the epoch lineage (section 6.2). Roles come from the role registry.

**Task class (D33).** Every run records a `task_class` from a closed set of at most eight, which includes `review` and `security`; the Cowork taxonomy is the starting point for non-code work. In this release a class is recorded, not keyed: each tier has one position per host and role. The class marks never-down runs, feeds the `not_tier_problem` flag and splits reports. Per-class positions (one window per tier and class, with a pooled fallback for thin cells) come in a later release. A class may suggest a default tier, but the rubric floor still applies.

**Window and order.** The window is the last five eligible runs of the cell on its current rung and epoch, each scored 0 to 5 by an independent assessor. Window order is the fold order of section 4.3, not wall-clock. Every rule is evaluated at the timestamp of the row that triggers it, never at the reader's clock, so a replay on any day gives the same moves. Rung moves are derived at fold time, and an assessment whose run used another rung than the derived one is excluded as `off_rung`. Floors are never crossed and no event moves a cell more than one rung. Every move starts a fresh epoch and window. An unavailable target selects the nearest supported higher rung and records a capability fallback. A changed exact model version (`model_version_changed`), policy lineage or unrecoverable attribution starts a fresh epoch. Runs started with `rung=fixed:<n>` are excluded from learning unless they match a reservation.

**The v7 rule**, in order:

1. **Rung for a run.** `step` is the highest of the cell's step, the tier floor, the context floor (Advisor), `run_floor` and a pack's `step_request` (clamped to every floor), then the nearest available rung upward. The run records `cell_step` and `run_floor` beside `step`.
2. **Eligibility.** The existing exclusions (`receipt_mismatch`, `off_rung`, `policy_changed`, fixed rung, override and the rest) plus five new ones: `unscored` (no score; a missing score is never a pass), `self_assessed` (assessor kind `self`), `receipt_unknown` (the host reported effort or model as unknown; never a silent pass and never a dispatch block), `non_capability_cause` (cause `spec`, `environment`, `cancelled` or `tooling`), and `off_cell_rung` (the run's step differs from `cell_step`, so floors and step requests never distort a cell). Only eligible runs count anywhere below.
3. **Up at once on a hard failure.** One eligible run with cause `capability` moves the cell up one rung, reason `hard_failure`, whatever the window size, when its score is 2 or lower or its check failed. A failed check counts at any score, so a run with `check=failed` and cause `capability` steps up at once even with a score of 4 or 5. A low score with no cause counts in the window but does not fire this rule.
4. **Up on the window.** Unchanged: five eligible runs averaging 4.5 or lower move the cell up one rung (reason `low_performance`, as today).
5. **Down on a risk-dependent streak.** Count the trailing streak of eligible 5s in the epoch. Runs older than 30 days, measured from the triggering row, are ignored for down moves only. A protected run (rubric risk 3, any flag, class `review` or `security`) neither extends nor breaks the normal streak. Any other score below 5 breaks it. `need` is 3 when the last three runs all have risk 0, else 4 when the last four have risk 1 or lower, else 5; unknown risk never meets the 3 or 4 test. `need` doubles for each earlier `down_reverted` from this rung in the lineage, capped at 10. The cell moves down one rung when the streak reaches `need` and the target respects every floor (reason `perfect_performance`, as today).
6. **Slow path for never-down cells (D35).** The Advisor role, and the protected runs' own streak inside an Executor cell, never move down on the normal streak. They move down only after 10 consecutive eligible 5s, still bounded by every floor and the 30-day cut-off. In an Executor cell, normal runs neither extend nor break the protected streak.
7. **Cost tie-break on down moves only (D9 as amended).** Quality decides whether a cell may move; tokens can only hold a permitted down move. A run's tokens are its input, output and cache-write tokens; cache reads are left out. The comparison uses only eligible runs in this lineage inside the same 30-day age cut-off as down evidence, measured from the triggering row's timestamp, never the wall clock. When the current and the target rung each have at least 5 eligible runs with known token usage inside that window, the move goes ahead only if the target's tokens per accepted run (accepted means an eligible score of 4 or more) are at least 10% lower. Otherwise the cell holds with reason `no_cost_saving`, which `status` reports. With fewer than 5 such runs on either rung the move goes ahead without the cost check. Unknown usage stays unknown: it is never treated as zero and the run does not count toward the 5. Tokens never move a rung up and never block an up move.
8. **Down-move probation.** The first `need` eligible runs on the lower rung are probation. A hard failure, or a full window averaging 4.5 or lower, during probation returns the cell to the previous rung with reason `down_reverted`. The doubled `need` in step 5 is the cooldown, so it is counted in runs, not days.
9. **Up moves are never reverted automatically.**
10. **Not a tier problem.** Two consecutive up moves with no window above 4.5 between them, or a failure at the ladder ceiling, set `not_tier_problem` on the cell. The cell then holds and reports, and climbs no further, until one window averages above 4.5. The likely cause is the brief or the spec, which is for the orchestrator to fix.

Per-run usage (section 4.4) is recorded beside the score. It feeds only step 7 and reports.

**Sources.** The rule comes from a survey of open routing tools (project files, routing-techniques summary, 2026-12-04). The risk-dependent `need` and the never-down set follow [tierdecay](https://github.com/alebgl77/tierdecay), where 3, 4 or 5 passes in a row are the confidence bounds and five passes give a lower bound of about 0.72 at 80% confidence. Verify-or-revert and the not-a-tier-problem flag follow [claude-code-autoroute](https://github.com/Bijaykars/claude-code-autoroute). The 10% cost margin on down moves follows [model-escalator](https://github.com/atozzi-dev/model-escalator).

**Status counters (v7).** `status` reports scored coverage (eligible scored runs over launches, with an alert below 60%), enforcement failures (`receipt_mismatch` and `receipt_unknown`), the share of runs with a non-capability cause, risk-flag usage by flag, the `unsure` rate, ratcheted cells, the share of down moves later reverted, the inversion report, tokens per accepted run per rung, `no_cost_saving` holds and `not_tier_problem` cells. The **inversion report** flags any rung pair where the lower rung scores higher than the next one up; it is report-only and never reorders a ladder. A static test checks that effort is monotone within each model family on every ladder.

**Policy text to change at build time.** In `skills/optimax/references/policy.md` three passages contradict v7 and change when it is built: the line "There is no automatic permission to skip five-run evidence because one result failed" (replaced by step 3); the Advisor demotion paragraph under "Advisor context and consultation" (replaced by steps 5 and 6: the Advisor moves down only on the slow path); and the preserved-rules summary at the top, which says demotion follows five perfect results. The "current policy" line moves from v6 to v7.

Pooled priors from teammates may seed reporting only; they never move a rung, choose a starting rung or lower a floor. A revert within N commits (proposed N of 10) or a user re-request appends an `outcome` that reverses acceptance for reports; it does not change a score or a move. `/optimax:explain [cell]` prints the window, scores, the rule that last fired, per-run usage and read-back, the prior source, and the share of runs in cells with at least five runs, with an alert below 50%. The learner is a pure function of the replayed ledger; a ledger that fails validation produces the blocker and no recommendation. **Tests.** Golden sequences per rule and per policy version, floors, window resets, determinism (incremental equals full replay), a shifted-clock property test (no rule reads the wall clock), and property tests that no sequence crosses a floor or moves two rungs in one event, that tokens never move a rung up or block an up move, that a null score or a `self` assessor never changes a window, that a non-capability cause never moves a rung, and that priors never change a move.

#### Role registry

A role is declared in a kernel table or in a pack manifest: `{name, tools: read_only | default, ladder: executor | <pack table>, floors, learnable, budget_exempt, builtin_map}`. The compiler emits the agent file and Codex TOML from it, and the scheduler keys cells by role. The kernel ships `implementer`, `reviewer` (read-only `tools`, so independence is structural) and `verifier`; `researcher` and `writer` map to the host's `general-purpose` agent with the role named in the header. A pack registers any further role, such as an advisor, without a kernel edit.

#### Compiler

The compiler turns cells and ladders into static host configuration. It writes generated files, never runtime state. There is one agent per role, not per rung: a definition holds the instructions, a `tools` allowlist, `maxTurns` (verify) and a default model and effort at the role floor, and the learned rung travels with each delegation as per-invocation `model` and `effort`. A per-invocation `model` beats frontmatter, which beats `CLAUDE_CODE_SUBAGENT_MODEL`, which beats the parent, and the subagent's own cache absorbs the change.

- **Claude Code.** Agent files with `name`, `description`, `tools`, `model`, `effort` and optionally `experimental.cacheTtl`. Plugin agents ignore `hooks`, `mcpServers` and `permissionMode`, so guard rails never rely on frontmatter. Where generated files live (plugin directory or a user-level agents directory) and how collisions resolve is unverified and is the first 0.8 task; the working assumption is a manifest-owned set of `optimax-` files with an ownership marker. Settings such as `subagentPromptCacheTtl` are printed as recommendations.
- **Codex.** One custom agent TOML per role in `~/.codex/agents/` or `.codex/agents/` (the file wins over `[agents]` defaults), plus an optional `[agents]` block with `default_subagent_model`, `default_subagent_reasoning_effort` and `max_concurrent_threads_per_session`, edited with the round-trip-checked TOML editor. The first role-file write needs one consent, shown as a diff with a backup; later recompiles are silent and still back up (D26).
- **Commands.** `/optimax:compile` is a dry run that prints a unified diff. `--apply` needs recorded consent, writes with backup, re-parses, restores on failure and records the manifest (section 6.5). `--revert` removes files whose hash matches, restores backups and leaves user-edited files alone.

With agent teams on, named subagents launch as teammates, so the compiler warns first. **Tests.** Golden files per host, revert idempotence, edited-file protection, TOML round trip, the no-`model:` lint and a mismatch test.

#### Spawn router

The router is a `PreToolUse` hook on the spawn tool (matcher `Agent`, tested on Claude Code 2.1.326 and 2.1.334; `spawn_agent` on Codex, documentation only). It reads the role from `subagent_type` and the tier from a one-line header (the role floor when absent, D13), runs `prepare` on a cached projection and sets only `model` and `effort` through `updatedInput`, never `prompt`. On a rewritten call it returns `permissionDecision: "allow"`, because a bare `updatedInput` is refused in auto mode. It adds no per-call context, which would cost cache; the SessionStart block names the routing, and read-back checks the result. It stays inert until routing consent is recorded. From 0.8 the router is also registered at the **`agent.spawn` mod hook** (D28), which covers teammates and resumes; where the mod hook is absent (CP-E4 decides), PreToolUse alone runs and teammates stay audited.

**Spawn ABI.** The brief carries one header line, `optimax: tier=<t> class=<c>`, with `role=<r>` when the agent is `general-purpose`, and optional fields: `owns=<globs>` (paths the worker may write, used for leases), `assesses=<run_id>` (reviewers; defaults to the latest awaiting run), `plan=<id>` (ties the spawn to a plan's cap and leases) and `rung=fixed:<n>`. Policy v7 adds the rubric and risk fields (proposed form `rubric=<a><r><b><k>`, four digits 0 to 3, `flags=<list>` and `unsure`) and the pack-only `step_request` (below). The hook fills the `run_id` and rung.

**`step_request` hook (v7).** A pack may ask for one run on another step: `{step, source: probe | escalation | similar_task, parent_run_id?}`. The kernel clamps it to every floor. `probe` may go below the cell's step; `escalation` and `similar_task` may only go above it. The run is reserved, recorded and assessed normally, but it is always `off_cell_rung`, so it never feeds the cell's windows. The kernel never decides when to probe or escalate and never acts on the results; packs read them from `status` and `run.get`. An escalated parent is scored as an ordinary run on its starting rung. The behaviour of the three sources is in the backlog (rung probes, mid-run escalation, similar-task step-up). An explicit `model` from the model is allowed only with a user token; otherwise it is recorded as `orchestrator_override` and excluded from learning. A `SendMessage` continuation is not a scored run, because a resumed transcript cannot be read back.

**Built-ins are left alone (D27).** `Explore` and `Plan` are never routed, rewritten or learned; the router passes them through and SubagentStart records them as observed-only. The old Haiku-above-100k caution for routing `Explore` is withdrawn.

#### Model read-back

After each delegated run the model that served it is read back, first from `PostToolUse` on `Agent` (`resolvedModel` and the rewritten `tool_input`), with OTel or the transcript as fallback. SubagentStop records it as the `receipt`, and a row counts toward learning only when read-back is confirmed. PostToolUse joins spawn and subagent by `agentId`, which replaces the old `optimax-run:` prefix and Codex `ox_` task names, and a `resolvedModel` that differs from the rung set means another plugin's rewrite won: recorded as `rewrite_conflict` and excluded. Other causes of mismatch are `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution and fallback chains. Where logs do not record effort, the observation carries `effort_source: requested`; whether those rows are eligible is open (question 2), and the subagent's `effort.level` is a second signal. Read-back covers foreground spawns; background ones return `async_launched`.

#### Run table and admission

Every spawn is a run. The state machine is:

```
reserved -> running -> reported -> awaiting_assessment -> assessed
                                                      \-> unassessed
(no stop event at session end or interrupt) -> abandoned (proposed, record only)
```

The spawn hook writes `reserved` (`auto`), or SubagentStart does for a spawn that bypassed it (`orphan`); SubagentStart writes `running`; SubagentStop writes `reported` and `awaiting_assessment` with the receipt; a score line or gate record writes `assessed`; `unassessed` comes from session end or a pack's Stop predicate releasing at its loop bound; `abandoned` is a record for runs that never stopped, since the kernel cannot kill a run. The table is queryable by packs and users through `run.list` and `run.get` (`/optimax:runs [--state] [--role] [--phase]`), a JSON file in the kernel state directory that is read-only to the model.

**Admission.** The spawn hook admits or denies a spawn against registered limits. The kernel decides none of the numbers; a pack or the user sets them through `plan.open` (section 4.8). **Width cap:** live writers at most the plan's width (hosts allow at least 20, so the plan's cap is the binding one). **Write leases:** `owns=` paths must be disjoint from every live writer's; with Graphify's graph the check also covers symbols and imports, and without one, overlapping or unproven paths are denied (`work_breakdown.py` implements the path check). The second concurrent writer gets the worktree variant. **Per-role limits:** `maxTurns` is the native cap. **Spend limits:** a hard stop on spend needs a quota signal and is deferred to budget-aware scheduling (section 4.4), with reviewers and `budget_exempt` roles exempt. A deny is one-line JSON naming the next legal step, never exit 2.

#### Cross-host transport

`/optimax:dispatch <host>` (`$dispatch`, 0.10, opt-in; D6) is a process primitive: it spawns a bounded task on the other host's first-party CLI and returns the result as a run in the same table (`spawn_remote`). The task is a brief (goal, owned paths, acceptance check, report format) sent only on the user's yes; automatic dispatch needs a per-project opt-in recorded like other consent. Transports are first-party only: `codex exec`, OpenAI's `codex-plugin-cc` and `claude -p` only after Anthropic's terms are verified. Optimax never proxies subscription credentials, which Anthropic's terms bar in other products. When to suggest dispatch is policy [W] and the headroom view is a solution [S]. If the other host's tool is missing or its terms are unverified, Optimax says so and does not dispatch.

### 4.3 Scoring ABI and ledger

**Responsibility.** Remain the single durable store, and give every review-type pattern one way to write scores.

**Score ABI.** A reviewer's structured line, `optimax-score: run=<id> score=<0-5> assessor=<reviewer|gate|host_review>`, is parsed at SubagentStop. A score is eligible only with an independent assessor and a confirmed read-back; one the root model gives itself is stored as `self` and is ineligible. A host-native review (`/review`, `/security-review`, Codex `/review`) that ran in a separate context is recorded as `host_review` and counts as independent (how it is visible to hooks is verify items 8 and 18). The native advisor's output is recorded as `host_advisor`, a consultation record for packs and not a score. The 0 to 5 scale and eligibility are kernel; judging guidance belongs to the pack that supplies the reviewer. Report-only reviews stay excluded from learning unless matched to a reservation.

**Gates and outcomes.** A project declares executable gates in `.optimax/gates.json` (`gate.declare`). A PostToolUse hook on Bash records the result (verify the exit-status field), with `/optimax:gate record` as fallback, and Optimax never runs project commands itself. A run is accepted when the gate passed where one exists, the score is at least 4, there is no revert within N commits and no user re-request; the first is primary and the last two can reverse acceptance (`outcome.record`). A missing gate record on a gated class is an incomplete run. Sampling of LLM assessments and the grader-gate agreement check (distrust below about 85%) are assessment policy [W]; the kernel records the inputs.

**Assessment fields (v7).** An assessment records `score` (0 to 5, or null, which makes the run `unscored`); `assessor {kind: reviewer | gate | host_review | self, id}`; `check` (`passed`, `failed` or `none`, whether a deterministic check ran); `cause` (`capability`, `spec`, `environment`, `cancelled`, `tooling` or null); `tool_errors`, `retries` and `cancel_reason`; `usage` (the token splits, or null when unknown); and `effective_effort` and `effective_model_id`, which may be `"unknown"` and then give `receipt_unknown`. The score line gains the optional fields `check=` and `assessor=<kind>:<id>`. The cause is a closed enum supplied by the orchestrator through the assess command, never parsed from free text, and it is accepted when the score is 3 or lower or the check failed (at any score). A retried assessment is idempotent: stored and new requests are compared with null new fields left out, so a retried v6-era assessment does not fail as "already assessed with a different outcome".

**Ledger v2 (schema 3).** `schema_version` moves from 2 to 3, with projection columns before `data`. New events: `observation` (read-back and usage for a run: observed model and effort, tokens, cost, cache fields, wall-clock), `gate`, `outcome`, `width` (cap and actual width; a plan's verdict is pack data), `reservation` (`auto` or `orphan`), `receipt`, `direct`, `override` and `bypass` (class and counts only), `hook_error`, `unassessed`, `abandoned` and `seal`. Section 6.1 lists the fields. Learner state is derived by replay, not stored.

**Migration.** Schema 1 is read in memory and upgraded on the next real mutation, never on status; schema 3 follows. A schema 2 file is read as is and frozen as the genesis segment on the next mutation. No row is edited, no attribution guessed and no historical assessment reinterpreted. `subagent-model-scores.csv` and `model-perf/` legacy data stay untouched. An older controller fails closed on a schema 3 header, and `team.json` gains an optional minimum-version field (open question 1). The community-priors export is a solution [S] (D11); the cell key and counts are already fields and `data` carries no free text (section 8.4). A malformed row fails closed with the blocker, and `observation` events are idempotent per `run_id` and source. Policy v7 needs no schema change: it is built first on CSV schema 2, with its new fields in `data`, and schema 3 later projects `task_class` into its column and keeps the rest in `data` (section 6.1). The genesis freeze carries v7 rows and their stored transitions like any other schema 2 row. Sync re-anchoring and replay onto a fetched ledger carry the v7 fields and re-derive eligibility, so two clones that adopt v7 independently converge.

#### Ledger concurrency (D16)

**Status.** Recommended by the Advisor and adopted by the Orchestrator as D16; not an owner decision. It is a precondition for hooks writing rows: hooks write `reservation`, `receipt` and `gate` rows on every spawn and stop from parallel subagents, and the 0.7 design (one CSV per user, project-wide lock, whole-file rewrite) cannot meet the 150 ms and 1 s budgets, loses rows when two machines push, and lets a cloud session end with unpushed rows.

**Layout and identity.** Each session appends only to its own shard, `model-perf/<user>/<yyyy-mm>/<session>.csv`, so no two writers share a file, git merges shards as a union of files and a hybrid logical clock orders them. Schema 3 adds `event_id` (48-bit HLC milliseconds, 16-bit counter, 80-bit hash of session and natural key), `hlc`, `shard_seq` (contiguous within a shard, to detect truncation and hand edits) and `natural_key`; the global `sequence` is retired. A shard's last row is a `seal`, written at Stop after the push. Readers dedupe by `event_id`; two rows with one natural key and different content are quarantined (excluded from windows, listed by `/optimax:audit`), never silently picked.

**Write path.** Hooks lock the shard file alone, read the tail, make one `O_APPEND` write and fsync: O(1), a few milliseconds. The `event_id` hashes the hook's stable input (`tool_use_id` or `agent_id` plus event type), so a double fire writes the same ID. Each writer takes max(wall clock, last HLC + 1) and folds in the largest HLC it has read, so skew reorders only genuinely concurrent events and every clone converges.

**Sync path.** Stage only this session's shard paths, commit and push to the thread branch. On a non-fast-forward rejection, fetch, rebase onto `origin/<branch>` (it cannot conflict, since each file has one writer) and push again, up to 3 times with jitter. Never retry a hook-declined push or a 4xx, and never hold a lock across the network. The Stop hold compares each shard's byte size with a pushed-offset marker in `.git/optimax/`, a stat with no git call. Reconcile survives only to import the legacy tail.

**Read path.** Fold the union of shards and segments in (`hlc`, `event_id`) order. A reservation stores the rung actually used, a fact; rung moves are derived at fold time, and an assessment whose run used another rung is `off_rung`. A late shard can shift a derived move, the price of convergence, and `/optimax:explain` shows it. A projection cache at `~/.optimax/cache/<root-digest>/<host>/projection.json`, keyed by (path, size, inode, mtime), lets spawn, Stop and SubagentStop fold only new tail bytes.

**Compaction and migration.** `/optimax:compact` runs from a maintainer pull request or the default branch, never a hook: sealed shards older than 30 days become deterministic `model-perf/<user>/segments/<yyyy-mm>-<hash>.csv` files, and unsealed shards are never compacted. On the first 0.8 mutation the legacy CSV is frozen as `genesis` with `event_id = hash(user, legacy sequence)`; its stored transitions stay authoritative to the genesis tip, `min_version` makes 0.7 controllers refuse to write, and legacy-tail rows from unmigrated branches are imported once into a `legacy-tail` shard. The self-hosted server (D3) is a solution [S] over the same event IDs and the frozen shard format.

**Rejected:** holding the lock across push, a custom merge driver, `merge=union` and push retry with replay alone. **Tests.** Fold determinism under shard permutation, double-fire dedupe, quarantine, HLC under 10 minutes of skew, off-rung goldens, incremental equal to full fold, deterministic compaction, push rejection against a local bare remote with two clones, WSL and Windows dual writers, migration round trip and truncation detection. **Open verify items:** stable `tool_use_id` or `agent_id` on both hosts, flock and `O_APPEND` on WSL drvfs and network filesystems, rows per session for compaction sizing, thread-branch fetch and rebase in cloud hosts, and session ID uniqueness across resume and fork. Core ships in 0.8; off-rung conformance, compaction and quarantine in 0.9; schema freeze in 1.0.

### 4.4 Per-run usage attribution

**Responsibility.** For every delegated run, record which tokens and which cost it used, read from the host's own numbers and joined to the run's `run_id`. This is attribution, not a meter. The owner dropped the user-facing meter on 2026-12-04 and withdrew D2's unified cost unit (D22): the hosts already show usage, and Optimax adds no report command, no dollar view, no quota-weighted cost, no subscription calibration and no cost segment in the status line. Per-run usage is recorded from 0.8 for three purposes only:

1. **Learning evidence.** The ledger holds cost beside the score, so `/optimax:explain` and the A/B harness can show cost per accepted result. Under policy v7 the learner uses one figure from it: tokens per accepted run, as the tie-break that may hold a down move (section 4.2, step 7). Tokens, not dollars, are the unit, because on subscriptions a dollar figure is not what the user pays. The sum is input, output and cache-write tokens, without cache reads, and unknown usage stays unknown. Cost never moves a rung up and never blocks an up move (D9 as amended).
2. **Measured savings and false savings.** The A/B harness (section 9.3) compares routing off and on from the recorded per-run numbers, and it catches a saving that is not real, such as a cheaper rung that needs rework and ends up costing more. The net-savings figure is internal evidence, not a user feature. Optimax's own overhead (hook output, briefs, extra assessment runs, enforcement continuations) is attributed the same way and checked against the CI budget (section 9.6).
3. **Later input to budget-aware scheduling.** A scheduler that respects a window needs `usage.run` and the host's own rate-limit fields. The kernel defines the read now (section 4.8) so that no meter is rebuilt by accident. The spend hard stop that the old design placed in the spawn hook returns only with that scheduler.

**Inputs.** Claude Code OpenTelemetry where enabled (`claude_code.cost.usage`, `claude_code.token.usage`, and `api_request` events with model, `cost_usd`, token splits including 5-minute and 1-hour cache creation, and `agent_id` and `parent_agent_id`; repository settings cannot set exporter variables, so OTel is a user-level choice). Claude Code transcripts at `~/.claude/projects/*/*.jsonl`, documented as internal and version specific (`cleanupPeriodDays` defaults to 30). Codex rollouts at `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` and `archived_sessions/`, with `token_count` and newer `token_usage_record` events; forked rollouts replay parent history.

**Modules** under `skills/optimax/scripts/attribution/`: `record.py` (normalized record), `claude_otel.py`, `claude_jsonl.py` and `codex_rollout.py` (version-pinned adapters), `schemas/` (one signature file per supported host version), `attribute.py` (the join and the unattributed count) and `pricing.py` with `data/pricing.json` (a fallback only, section 6.4).

**Schema pinning, loud failure.** Each adapter declares the versions and record shapes it understands. An unknown shape is refused: the adapter names the file, the first offending record, the detected host version and the nearest known signature, exits nonzero and records no partial totals for that source. Quiet partial parsing understates cost, so an error is the right failure. **Codex fork de-duplication.** The fork marker is not documented in the sources read (unverified). Before 0.8 ships, capture fork fixtures per Codex version, choose the key (a record identity, else a hash over the replayed prefix) and test it; until then Codex per-run totals carry a best-effort flag.

**The join.** Attribution goes through the `agentId` that PostToolUse read-back captured (section 4.2), written as an `observation` event with host-reported cost and tokens. Runs that cannot be matched are counted as `unattributed` and never folded into the main thread; the count is part of the audit. The price table is used only when the host gives tokens but no cost (Claude transcripts, Codex rollouts): the adapter then prices the run at list price and marks the field as derived. Cache-miss fields are kept where the host reports them.

**Opt-in status-line snippet (D30).** A snippet the user installs by consent reads the documented rate-limit fields from the status-line input that Claude Code passes to the status-line command and prints them beside Optimax's own state, for example `OPTIMAX on·strict · 3 runs · 0 bypass · 5h 42%`. It shows the host's numbers and never recomputes cost. Optimax does not take over `statusLine`; where a plugin cannot set it, the compiler prints a recommendation. This replaces the old rule that Optimax never reads window percentages: it now reads only the documented status-line fields, and only where the user installed the snippet. Codex status-line integration is unverified.

**Failure behaviour.** Unknown schema: refuse and explain. Missing logs: list paths checked. Unknown model price in the fallback: record tokens, mark cost unknown, name the model. **Tests.** Fixtures per host version, golden totals, a forked-rollout double-count test, a mutated-schema refusal test, an attribution coverage bound and a no-write test for read-only calls.

### 4.5 Context

**Responsibility.** Control what enters each window, through which channel and within what budget, and give parallel workers one shared channel. Only cache-safe channels are allowed (section 2.4).

**Channels and the shared budget.** One allocator covers every rule and pack. A pack declares its context templates in the manifest (`context.inject`), and the build refuses a channel that is not cache-safe and a template that would exceed the budget. The caps are proposals, fixed from a measured baseline in 0.8.

| Channel | Cap | Use |
|---|---|---|
| SessionStart (also after `compact`) | About 1,500 characters in total, shared by kernel and packs | State block, takeover notices, findings |
| SubagentStart | The contract view, about 1,500 tokens | Shared worker state |
| Deny reason | Under 300 characters | One line naming the next step |
| Stop `additionalContext`, `systemMessage` | One line | Reminders and state changes only |

Claude Code caps hook output at 10,000 characters and Codex saves output above about 2,500 tokens to disk, so Optimax targets the Codex cap on both hosts. PreToolUse and PostToolUse `additionalContext` are never used. Injected characters per pack are counted in the audit.

**SessionStart settings audit (read-only).** The settings audit uses bounded file reads; the SessionStart hook may also run a bounded, read-only git config identity lookup. It reports a short fixed list of settings that defeat routing: `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` and `CLAUDE_CODE_SUBAGENT_MODEL`; `availableModels` and fallback chains; the agent teams flag; skills that set `model:` (lint); MCP servers with tool search off; `opusplan` (each plan toggle is a model switch); `CLAUDE_CODE_EFFORT_LEVEL`; `disableAllHooks`, `--bare` and `--safe-mode`; the `allowManagedHooksOnly` state; Codex hook trust state; and, informational only, auto memory on with agentmemory enabled (both stay on, D29). Packs read other keys through `host.settings(keys)`; the advisor pack reads `advisorModel`. The instruction audit (`instruction_audit.py`) runs on activation and finds the project instructions that outrank the kernel in the conflict order. A guard that cannot read a source says so in one line and continues. **Tests.** A fixture per finding, an output-size test against the Codex cap, and a purity test for the settings audit.

**Contract channel.** Per run group, an append-only file injected into each worker at spawn and refreshed as workers finish (`ipc.append`, `ipc.view`). What goes in it, such as an ownership map and shared interfaces first, is pack semantics. One experiment found a single "what changed" message resolved 82% of interference (independent preprint).

| Property | Design |
|---|---|
| Location | `PROJECTROOT/.git/optimax/runs/<run_id>/contract.jsonl` in a git checkout (git never transmits it), else `.optimax/runs/<run_id>/` (gitignored) |
| Format and bound | JSON Lines (section 6.3); newest entries as compact text under the SubagentStart bound, overflow reduced to pointers |
| Injection | Claude Code: a `SubagentStart` hook adds the view. Codex: the Orchestrator embeds `/optimax:contract show` in the brief, because `additionalContext` on Codex `SubagentStart` is unverified. With agent teams on, the contract yields to the team mailbox (T6) |
| Refresh | A `SubagentStop` or `TaskCompleted` hook appends the worker's delta; the fallback is `/optimax:contract add` when the Orchestrator accepts a result |
| Lifecycle | The first spawn carrying a plan id opens the run directory; Stop closes open plans and writes `width`. Kept until the user deletes it |

The contract hooks write only inside an existing run directory, only in an on session, and never run git. A hook that cannot write exits 0 and reports via `systemMessage`.

**Context drivers.** The `context-stack` skill and `stack.py` stay and manage the kernel's context and memory providers (the installer stays in the kernel for 0.8 and is revisited when third-party packs exist). Since 0.7.0 the stack is three OSI tools: Graphify (graph and structure), LeanCTX (reads, AST, sandbox, search, fetch) and agentmemory (section 4.6). LeanCTX functions that duplicate host built-ins (Read, Grep, Glob, WebFetch) are off by default until they clear the pre-registered evidence bar that removed shell compression (A12, D20). Tools are curated on evidence (D12): each is reviewed in the A/B harness, including the cache-hit arm, and stays in the default stack while measured cost per accepted task supports it; self-reported savings are not evidence. The MCP tool set is static in a session (section 2.4). There is no document tool (D8): document context relies on Graphify's document mapping, which calls an LLM to index documents, so indexing costs tokens and sends document content to the model provider. **Tests.** The existing `test_stack_*` suites, the three-tool manifest, and a lint against mid-session tool-set changes.

### 4.6 Memory

**Responsibility.** Decide what persists, in which scope, with provenance and expiry, without a second store that competes with the host's.

**agentmemory stays on everywhere (D29)**, alongside the host's own memory. Claude's auto memory is on by default and machine-local, and Codex Memories are off by default and skip chats that used MCP tools; agentmemory fills the cross-host, cross-machine and team gap. The earlier rule that turned it off where auto memory is on is withdrawn, and the SessionStart finding is informational. Because both are on, the kernel must stop double recall (open question 17): a memory interface (`memory.recall`, `memory.scope`) with four scopes (session, project, user, team) and a rule that a fact recalled from one store is not injected again from the other. Rules belong in `AGENTS.md` or `CLAUDE.md`, not a third store.

**Publishing (`memory.publish`).** `/optimax:memory publish --scope project-rules|agents-md|user --expiry <date>` does a dry run, then a consented write with provenance (generating version, run count, period, contributor count) and an expiry, because stale shared notes can do more harm than none. Targets are `.claude/rules/optimax-*.md` and a marked `AGENTS.md` section. Rules change only through pull requests, carry no user identifiers, and expired rules are not re-emitted. Which rules to publish is policy [W].

**Team sync.** Each session writes its own shard (section 4.3). Ledger sync turns on automatically in on sessions when `.optimax/team.json` is committed, with no model-run step, and the publication notice is shown once at session start, since a synced ledger publishes user IDs, session IDs, model IDs and scores in git history. Only derived facts are shared, never transcripts. The kernel provides the fold over all shards; a cross-user report (`/optimax:team aggregate`, pooled priors) is a solution view [S] that never moves a rung. No admin report is built, since hosts already provide spend consoles. **Tests.** Aggregation determinism, rule rendering with provenance and expiry, no re-emission of expired rules and no user identifier in published files.

### 4.7 Enforcement mechanism

**Responsibility.** Provide the means to record, rewrite, deny or hold a stop at host events, with one set of guarantees for kernel and pack rules, so that skipping is neither necessary nor silent (D13). The kernel has few choke points of its own; which workflow rules exist is a pack matter.

**What enforcement cannot guarantee.** A model can still change files through Bash (`python -c`, codegen, `make`), MCP write tools or native paths that never pass the spawn tool (workflows, `/batch`, teams). Users can disable hooks or plugins, and Codex hooks need trust and do not run in cloud orchestration. The only can't-skip tier is managed or organisation settings, which is admin consent and not a repository file. Plugin-shipped hooks make skipping hard and visible, not impossible, and the compliance rate in `/optimax:audit` is the honest claim.

#### The dispatcher

There is one hook dispatcher per host event (D13, 2026-12-04). It runs kernel rules first, then pack rules in manifest order, and applies the same guarantees to all of them.

- **Off first and tokens.** Every gate reads one small JSON file and exits when `off`; user tokens are checked after.
- **Deny format.** One-line JSON `permissionDecision: "deny"`, under 300 characters, with the literal corrected call and the user's escape. Never exit 2, which the host shows as a hook error and which invites reworded retries (claude-code #85490); a CI test rejects it.
- **One shared loop guard.** Pack Stop predicates share a single counter: at most one block per pending item and never more than 2 in a turn, then Stop proceeds and the failure is ledgered (`unassessed` for runs) and surfaced. The host cap (documented default 8) is a hard ceiling; it overrode a block-always hook set to 3 in one run, so the bound of 2 sits below every value observed and is retested each release. The counter is Optimax's own, because the host cap resets on every tool call and Codex has none. Invariant, tested in CI: never deny the action a Stop block demands (that pairing looped for six days and cost about 9,364 dollars, claude-code #107256).
- **Fail modes.** Crashes and timeouts fail open but write `hook_error`; a hook that ran and found a violation fails closed; only self-protection sets `onFailure: "block"`. A SessionStart failure shows a one-line `systemMessage` and marks the session `degraded`.
- **Latency and caches.** Narrow matchers (never Read, Grep or Glob), hot-path gates under 150 ms at p95 with the standard library only, spawn, Stop and SubagentStop under 1 s on the cached projection, and a `latency_ms` budget per rule enforced in CI. No tool-definition changes and no per-turn injection (section 2.4).
- **Write path.** Every row-writing hook appends to the session's shard under a lock on that shard alone (section 4.3).

**Kernel choke points.** (1) A spawn over the plan's width cap or with write paths overlapping a live writer (a missing header does not block: it defaults to the role floor). (2) Writes to Optimax or host control files. (3) A model-invoked `off`. (4) Stop while sync is on and a shard is ahead of its pushed-offset marker. Rules that deny a root edit, require an advisor consultation at plan exit or spawn, or hold Stop while finished runs await assessment are pack rules (D13 amendments, D15, D23): declared in manifests with their own default mode, non-critical unless a pack says otherwise, and for the Stop rule limited to while an Optimax run is open and accepting host review and advisor output as evidence. See the backlog. **Hooks do automatically:** activation, run reservation (`prepare`, rung, `run_id`), per-invocation model and effort, receipts, contract injection and refresh, gate recording, opening and closing plans, state-change messages, heartbeat. **The model does:** name role and tier in one header line, write the brief, and accept or reject work on a reviewer score, a gate or host review evidence.

#### Takeovers (D20)

One registry (`skills/optimax/data/takeovers.json`) lists every responsibility Optimax takes over, with what the host must not do, a notice of 100 characters or fewer, the conflict rule and the enforcing hook. Packs register theirs in their manifests. It is the only source for the SessionStart "Optimax owns:" block (600 characters at most, static for the session, re-emitted on `compact` and when the state changes) and for the notice on a deny reason, and a CI test fails if a hook denies or rewrites for an id that is not in it.

| id | Optimax owns | Host must not | Enforced by |
|---|---|---|---|
| T1 rung | Model and effort of every subagent spawn | Set `model` or `effort` on Agent calls unless the user asked | PreToolUse `Agent`, `agent.spawn` |
| T2 admission | Width cap and write leases for parallel writers; the width comes from the plan | Spawn writers beyond the cap, with overlapping paths or outside a worktree | PreToolUse `Agent`, subagent writes |
| T5 scoring | Scores, receipts and ledger rows | Self-score or edit the ledger | SubagentStop, Stop, self-protection |
| T6 contract | The shared-state file for parallel workers (non-team runs) | Keep a parallel ad hoc notes file | SubagentStart |

T3 (root writes) and T4 (advisor) are registered by their packs and appear in the same block when those packs are on. Conflict order, highest first: the user; managed policy; the host's permission system; project instructions (CLAUDE.md, AGENTS.md, rules); Optimax; host defaults. Optimax never answers a permission prompt. When project instructions contradict a takeover, the project wins and the hook records `override: project`. Optimax yields when agent teams are on (T6 yields to the mailbox), during a host `/batch` or workflow run (T2 checks only width and isolation), when an override environment variable is present (T1 is declared not enforceable) and when another plugin rewrites the same call (`rewrite_conflict`, excluded from learning). T1 is partial for teammates, and workflow `agent()` calls and Codex v2 spawns are declared audited, not enforced.

#### Hook set per host

"Verify" marks items listed in section 11.1. This table lists kernel rows; pack rules add to the same events.

| Event | Claude Code | Codex |
|---|---|---|
| **SessionStart** | Writes session state `on` when a standing default exists; may write session state and a heartbeat and may run a bounded, read-only git config identity lookup; it performs no sync git operations. Injects one short state block carrying the takeover notices. Matcher `startup\|resume\|clear\|compact` re-injects after compaction only when the state changed, and skips firings caused by a subagent's compaction (claude-code #91910). | Same command hook, but only after the user trusts it. An update, or a change to any bundled script, changes the content hash and re-prompts, and reordering hooks or symlinking plugin files also breaks trust, so hook order is frozen and new hooks go last (codex #58011, #61741). Managed hooks skip trust review (verify). |
| **UserPromptSubmit** | The only authentic user channel. Records typed `/optimax:off`, `/optimax:on`, pack-registered tokens and explicit user model instructions as one-turn tokens. Adds context only when state changes. | Same. |
| **PreToolUse on spawn** (`Agent`, tested) and the **`agent.spawn` mod hook** | The router (section 4.2): role and header, role floor by default, width cap, `owns=` leases, worktree choice, `assesses=` for reviewers, `model` and `effort` through `updatedInput` with `allow`, no per-call context, inert until routing consent exists. An explicit `model` needs a user token. The mod hook covers teammates and resumes. | `spawn_agent` is documented to fire PreToolUse and accept `updatedInput`, but this was not tested, and the only Codex run showed untrusted hooks skipped (0.9 entry gate). If the live test fails: static role agent TOML plus SubagentStart capture, audited not enforced. |
| **PostToolUse** on `Agent` and on Bash | `Agent`: read-back, `rewrite_conflict` and the `agentId` join (section 4.2). Bash: records declared gate results. | Not studied; verify. |
| **SubagentStart** | Late or orphan reservation for spawns that bypassed the tool; injects the contract view; keeps the live `agent_id` set; records `Explore` and `Plan` as observed-only; ignores resumes and subagent-compaction firings. | Same; whether `additionalContext` works is unverified. |
| **SubagentStop** | Receipt (observed model, final report), state `awaiting_assessment`, `report_ok`, score line parsing. Never blocks over format or bookkeeping. In auto mode it reads the helper's report from `SubagentHandback`. | Same, with the same caveats on input fields. |
| **Write-tool and Bash rules** | The kernel supplies root versus subagent identity (`agent_id`, `agent_type`; verify) and rule registration. Kernel use: subagent writes outside `owns=` are denied while a lease is open. Root-write policy is a pack. | Edits go through `apply_patch` and the shell; whether PreToolUse fires for `apply_patch` is a key verify item, else audit only. |
| **Self-protection** | Denies root writes, including through Bash, to `model-perf/*.csv`, `~/.optimax/`, `.git/optimax/`, `.claude/settings*.json`, `~/.claude/`, plugin directories, `~/.codex/config.toml` and hook files. The ledger changes only through `performance.py`. A model-run `performance.py off` is refused without a user token. | Same, as shell patterns. |
| **Stop** | Kernel: `decision:block` while sync is on and a shard is ahead of its pushed-offset marker (a stat, no git call). Takes the working-tree fingerprint (`git status --porcelain`, its one allowed subprocess). Pack Stop predicates run under the shared loop guard. Each continuation is ledgered as enforcement overhead. | Stop exists; blocking semantics are documented but untested (0.9 entry gate). |
| **ExitPlanMode, TaskCompleted, TaskCreated, TeammateIdle** | Exposed as dispatcher events for packs. `ExitPlanMode` hookability is verify item 7, an entry check for the advisor pack in 0.8. | Not applicable. |
| **PreCompact and PostCompact** | No blocking; state lives in files, and the `compact` matcher re-injects it. | `continue:false` is not used. |
| **Plugin agents** | Role agents with `tools` allowlists; the reviewer is read-only, so independence is structural. Never relies on agent `hooks` or `permissionMode`. | Custom agent TOML only; it cannot restrict sandbox or approvals. |
| **Managed tier** | Force-enable the plugin, `allowManagedHooksOnly`, `OPTIMAX_DEFAULT=on`; the kernel honours a mode pin. Templates are a solution [S]. | `requirements.toml` or managed hooks, documentation only. |
| **Status line** | Optional snippet (section 4.4). | No equivalent; use `systemMessage`. |

#### Tested facts and adopted techniques (deep research and control-plugin study, 2026-12-03)

Local experiments on Claude Code 2.1.326 and 2.1.334, run from project-settings hooks, one run per condition, show that a behaviour exists, not how often a model complies. The `Agent` PreToolUse rewrite of model and effort worked in default and manual mode, and in auto mode only with `permissionDecision: "allow"` (a requested sonnet at xhigh ran as haiku at low effort, confirmed by `resolvedModel`). A deny and an exit 2 both refused the spawn, and Claude did not route around it. A Stop block and a SubagentStop block each kept the work going until the required token appeared. Frontmatter is a default, not enforcement. A plugin loaded from a directory ran its deny and SessionStart hooks. **Untested: plugin delivery of the rewrite and of the Stop block**, which is the **0.8 entry gate** (conformance tests E1 to E3, E5 and E7 also run on every release to catch host drift). On Codex there is documentation plus one run (E4), in which untrusted hooks were skipped.

The control-plugin study (project files, about 80 sources, no local experiments) graded 30 techniques against D20. The kernel adopts: the silent spawn rewrite with the notice moved to SessionStart; read-back and rewrite-conflict detection and orphan capture; the one-line JSON deny and the bounded Stop gate with `additionalContext` for nudges; the static takeover block re-emitted on `compact`; self-protection with `onFailure: "block"`, the Stop fingerprint and user tokens only on UserPromptSubmit; Codex trust hygiene (frozen hook order); native floors as the fail-open fallback through `compile`. No technique reached grade A compliance evidence; the best are grade B, host mechanisms that are deterministic by construction. The claims here are about outcomes the hook secures, not about model behaviour. Rejected: per-call notices, prose-only critical rules, path-scoped rules as a carrier, LLM-validated gates, Stop-loop work continuation, the PreModelSwitch warning and the commit trailer.

#### What can still be bypassed, and how it is detected

| Bypass | Detection |
|---|---|
| Bash mutations (audited, not denied; D15) | The Stop hook takes a `git status --porcelain` fingerprint. Changes with no active run and no allowed edit are recorded as `unattributed_change`. |
| MCP write tools not matched | A matcher list per stack tool; the audit counts MCP write calls from transcripts. |
| Spawn paths that skip the tool (workflows, `/batch`, forks, teammates, resumes) | SubagentStart and TaskCreated capture, and the `agent.spawn` mod hook for teammates and resumes (D28). Orphan rows are counted. Forks ignore `model`, teammates ignore `effort`, and workflow `agent()` calls fire no spawn PreToolUse. |
| Hooks disabled, plugin off, Codex untrusted, `disableAllHooks`, `--bare`, `--safe-mode` | No heartbeat while the transcript shows the skill loaded, so the audit reports enforcement `none`. Only managed `allowManagedHooksOnly` prevents it. |
| Override env (`CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `CLAUDE_CODE_EFFORT_LEVEL`), `availableModels`, fallback chains | These outrank a hook's choice. The audit declares routing not enforceable while one is present, and read-back records a mismatch. |
| Cloud ledger lost | The Stop hold on unpushed shard bytes, push rebase-retry and the CI check. |
| Codex v2 spawns, Monitor commands, fail-open on hook error | v2 spawn tools are namespaced and miss the `spawn_agent` matcher; PostToolUse Bash does not run for Monitor commands; a Codex hook error lets the tool run. Orphan capture and `hook_error` record what is visible. |
| Host cap on consecutive Stop blocks, interrupts, API errors | These end the turn whatever a gate says. The loop guard stays below the cap, and the failure is ledgered. |
| `@` file mentions; several `Agent` calls in one auto-mode response; `acceptEdits`; interactive trust dialogs | Not hooked or untested. The audit does not claim coverage; the hook always sends `allow` and logs denials. |

**Audit and the compliance rate.** `/optimax:audit` joins transcripts and the ledger. It counts subagents without rows, overrides, `hook_error`, `unassessed`, `abandoned`, `unattributed_change` and unattributed usage rows, and prints a compliance rate that is reported as measured, with no numeric target (D12). It also reports which enforcement layers are off: `disableAllHooks`, the `allowManagedHooksOnly` state, Codex hook trust, the mode in force and any opt-out. Packs report their rule ids into the audit.

#### Codex parity

Codex ships in 0.8 as partial/audit. This table is the explicit parity statement, and marketing must not hide the gap. Pack rows are in the backlog.

| Capability | Claude Code in 0.8 | Codex in 0.8 | Needed for parity |
|---|---|---|---|
| Spawn router (tier defaults to the role floor, rung set per invocation) | Enforced | Audited: static role agent TOML plus SubagentStart capture | PreToolUse fires for the spawn tool; `updatedInput` can set model and reasoning effort |
| Admission (width cap, leases) | Enforced | Audited | Same as the router |
| Receipts and read-back | Enforced | Audited; input fields unverified | SubagentStop carries the transcript path and final message |
| Stop hold on unpushed bytes | Enforced | Partial; blocking semantics unverified | Stop blocks and exposes a loop-guard field |
| User-only off | Enforced | Enforced where UserPromptSubmit shows typed commands (verify) | Same verification |
| Self-protection | Enforced | Audited unless the shell hook fires | Shell coverage |
| Cloud tasks | Not yet verified | Hooks do not run in cloud orchestration: audit only | Host support |

On a host with no hook support Optimax runs in "advisory, unverified" mode, and its ledger says so. It never claims enforcement it cannot do.

**0.9 entry gate for Codex enforcement.** Before Codex routing enforcement ships, run a four-step test on the newest Codex in an isolated `CODEX_HOME`, with the hook trusted the normal way or delivered as a managed hook: (1) a PreToolUse hook on `spawn_agent` rewrites a requested model and effort; (2) the rollout log confirms the spawned agent ran the rewritten model and effort; (3) a deny stops the spawn, and an erroring hook is recorded as fail-open; (4) a changed hook script needs re-trust. If the test fails, 0.9 ships Codex without routing enforcement: compiled agent TOML, attribution, the audit and the Stop hold if its own test passes.

#### Managed or organisation tier

Managed settings are the only true can't-skip tier, because they are admin consent that users cannot edit away. On Claude Code the tier uses force-enabled plugins, `allowManagedHooksOnly`, `OPTIMAX_DEFAULT=on` in the environment and, if the host allows, a block on `disableAllHooks` (verify). On Codex it uses `requirements.toml` or managed hooks, which may skip trust review (verify). Outside this tier, users and projects can disable Optimax, and the design treats that as the user's right and records it rather than fighting it. The kernel honours a managed mode pin. Managed-policy templates are an administrator configuration product [S]. Managed policy needs an administrator, so it does not help a solo developer, and Cowork VM and remote sessions have no managed policy.

**Failure behaviour.** A hook error never fails a worker over bookkeeping. Every failure is recorded as `hook_error`, and the session level drops accordingly. **Tests.** Section 9.1: per-release conformance tests, the plugin-delivery test, synthetic hook-input fixtures per event and host, loop-guard tests, latency in CI, a test that no gate can be satisfied by model-minted tokens, and the pack conformance suite (section 4.8).

### 4.8 Workflow pack interface

**Responsibility.** Give workflow packs the only extension point the kernel offers, so that patterns such as advisor consultation, review ladders and plan cards are written against a stable contract and not hard-coded into kernel hooks (D21). The patterns themselves are in [workflow-layer-backlog.md](workflow-layer-backlog.md).

**Pack manifest.** Proposed file `packs/<name>/pack.json`, with the pack's skills, scripts and data. It declares roles, rules, takeovers, tokens, context templates, ladders and default modes. The build compiles every enabled pack into the per-event dispatcher configuration. First-party packs ship inside the same plugin; packs are not separate plugins in 0.8. Users enable or disable packs through the same consented standing defaults as activation, and a repository file never enables one. The manifest schema is versioned (ABI version in the file) and a pack that needs a newer ABI is refused with a message.

**Ordering and conflicts.** Kernel rules run first, then pack rules in manifest order. A deny from any rule wins over allows. In 0.8 only kernel rules may rewrite a call (the rewrite action is limited to `model` and `effort` under T1); pack rules may record, deny, hold a stop or add context through a declared channel. A pack's takeover must be registered, and two packs may not register the same takeover id. A pack rule cannot weaken a kernel rule. Each rule declares a default mode, which managed policy or the user may override.

**Syscall surface.** The kernel has no runtime, so a "syscall" is one of four forms: **A** a field in the spawn call that kernel hooks parse; **C** a skill command backed by a standard-library script; **M** a declaration in a pack manifest; **L** a structured line in an agent report, parsed by a kernel hook. The model can never write kernel state directly, because self-protection denies it.

| Group | Primitives (form) | Contract |
|---|---|---|
| Process | `spawn` (A), `step_request` (A, packs only; section 4.2), `spawn_remote` (C), `role.register` (M), `ladder.get` and `ladder.list` (C), `plan.open` and `plan.close` (C or M), `run.list`, `run.get` and `phase.current` (C and state) | The spawn ABI (section 4.2): reserves a run, sets model and effort, admits or denies by width and lease. `plan.open` takes `{plan_id, width, nodes:[{id, owns, role, tier}]}` and sets the cap and leases the hook enforces; the kernel never decides the width. `role.register` takes the fields in section 4.2. The run table and phase are read-only |
| Scoring | `score.record` (L), `gate.declare` (M), `outcome.record` and `learner.explain` (C) | The score ABI (section 4.3). Evidence kinds: `reviewer`, `gate`, `host_review`, `host_advisor` |
| Enforcement | `rule.register`, `takeover.register`, `token.register` (M); `token.check`, `mode.get`, `pack.state.get` and `put` (state) | `rule.register` takes `{id, event, predicate, action: record \| rewrite \| deny \| hold_stop, default_mode, takeover_id, exempt_roles, latency_ms}`. Events: SessionStart, UserPromptSubmit, PreToolUse:`<matcher>`, PostToolUse, SubagentStart, SubagentStop, Stop, ExitPlanMode, TaskCompleted, `agent.spawn`. CI fails if a rule denies or rewrites without a takeover id. Pack state sits in the kernel state directory, protected from the model |
| Context and memory | `context.inject` (M), `ipc.append` and `ipc.view` (C), `memory.publish`, `memory.recall`, `memory.scope` (C and driver) | Sections 4.5 and 4.6: a channel, template and `max_chars` within the shared budget; the contract channel; scoped memory |
| Accounting and host | `usage.run` (C), `host.capabilities`, `host.settings`, `host.rate_limits` (probe), `budget.set` (deferred) | `usage.run` (`/optimax:runs --usage`, JSON) returns per-run tokens and cost as the host reported them, with the attribution status and no aggregate views. `host.rate_limits` returns the host's own fields where the snippet is installed. `budget.set` waits for budget-aware scheduling |

**Conformance suite.** CI checks every pack against the kernel's guarantees: manifest schema, per-rule latency, output caps, no exit 2, a takeover id on every deny or rewrite, a `latency_ms` and a default mode on every rule, no channel that is not cache-safe, and the word caps for the pack's skills (D25).

### 4.9 Packaging

**Responsibility.** Ship one plugin for both hosts, keep enforcement per host, and make a manifest error fail the build (D14, revised 2026-12-03).

- **Host manifests only.** `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json` are the only manifests. One version, with a CI single-source check. `homepage`, `repository` and `license` are in the Codex manifest.
- **Build guard.** `build_release.py` and `tests/test_optimax_packaging.py` fail the build on a root `plugin.json` in the main package. This stays because Optimax 0.3.1 removed a root manifest when Codex CLI 0.172.0 preferred it and then ignored both `hooks/hooks.json` and the `.codex-plugin` hooks field (`CHANGELOG.md`, `docs/CODEX-ACCEPTANCE.md`).
- **Agent Skills check.** CI validates every `skills/*/SKILL.md` against the Agent Skills format, for every pack.
- **Per-host hooks.** Hooks, agents and output style are written per host and referenced from that host's own manifest, so a Claude-only hook change never forces Codex users to re-trust. A host with no hook support gets the portable skills and runs in "advisory, unverified" mode.
- **Marketplace.** `alo-labs/agent-plugins` is unchanged.

**Failure behaviour.** A manifest drift, a missing version in any file or a root `plugin.json` fails the build. **Tests.** Version single-source, the root-file guard, Agent Skills validation and a hook-load test per host version.

## 5. Key flows

### 5.1 Install and first session

1. The user installs the plugin (one command per host); nothing is enabled and nothing is written.
2. The SessionStart audit (read-only) lists settings that defeat routing; `/optimax:audit` joins transcripts and the ledger and prints the compliance rate and which enforcement layers are off.
3. No settings change. An unknown log schema is reported while the other host's data still parses.

### 5.2 Turning routing on

1. Activation is one step. With a standing default, the SessionStart hook writes session state `on` itself and the model takes no step. Otherwise `/optimax:optimax on` runs the existing activation flow and instruction audit. In cloud or ephemeral sessions the hook infers the user and the ledger path and discloses what it inferred (open question 9).
2. The SessionStart audit lists settings that defeat routing.
3. `/optimax:compile` shows the diff of generated agents (and Codex TOML) and recommended settings.
4. After consent, `/optimax:compile --apply` writes with backup and verifies. From here the spawn hook applies the rung on every delegation, and the SessionStart block names the mode and enforcement level.
5. Every cell starts at its floor; nothing moves until observed, accepted runs exist.
6. `/optimax:compile --revert` undoes it all.

### 5.3 A delegated task end to end

The model's part is four actions: name role and tier, write the brief, run a gate or spawn a reviewer, and accept or reject. Hooks do the rest. Where a pack rule hooks in, the step says so; the packs are in the backlog.

1. **Model:** classifies role, tier and class, scores the four-axis rubric with any risk flags, and puts them in the one-line header of the spawn prompt (`optimax: tier=... class=... rubric=...`, plus `owns=` for a writer), then writes the brief body. A pack may require more fields.
2. **Hook (spawn):** reads role and tier, checks the width cap and leases of any open plan, reserves the run, sets the rung as per-invocation `model` and `effort`, and records the `run_id`, joined to the subagent later by `agentId`. A missing tier takes the role floor, a tier below the rubric floor is rejected, and a risk input raises the run's floor (section 4.2). *Pack hook-in:* rules such as an advisor gate run here, before the call is admitted.
3. **Hook (SubagentStart and SubagentStop):** injects the contract view, then records the receipt with the observed model and checks the fixed report sections. A mismatch between requested and observed model is recorded and reported. Usage for the run is attributed (section 4.4).
4. **Model:** reads the report, runs the gate or spawns a reviewer, and accepts or rejects. `/optimax:gate record` stores a gate result; a reviewer's structured score line is recorded by the SubagentStop hook; a qualifying host review is recorded as evidence.
5. **Hook (Stop):** holds the stop if sync is on and shard bytes are unpushed. *Pack hook-in:* a completion rule may hold Stop while an Optimax run is open and unassessed. All stop rules share the loop guard.
6. **Replay:** the ledger gets an `outcome`; the learner replays and applies the policy v7 rule. Any move appears in the next spawn.
7. A later revert or re-request appends an `outcome` that reverses acceptance.

### 5.4 Team sync

1. A repository commits `.optimax/team.json` with `{"schema":1,"sync":"on"}`, plus the minimum-version field once schema 3 lands. Sync then turns on automatically for every on session, with no extra step.
2. Each session commits only its own shards on the thread branch and pushes. A rejected push is fetched, rebased and retried up to 3 times with jitter, and never while holding a lock. The Stop hold keeps the session open until every shard's pushed-offset marker has caught up (section 4.3).
3. The fold over all shards and segments feeds reports and the explain view but never moves a rung.
4. A maintainer reviews `/optimax:memory publish --dry-run` output and merges it by pull request. Rules expire unless regenerated.

## 6. Data model

### 6.1 Ledger v2 columns (CSV schema 3)

| Column | New | Applies to | Notes |
|---|---|---|---|
| `schema_version`, `timestamp`, `event_type`, `user_id` | no | all | Version is 3 |
| `sequence` | retired | all | Replaced by `event_id` and `shard_seq`; legacy rows keep theirs in the genesis segment |
| `event_id`, `hlc`, `shard_seq`, `natural_key` | yes | all, run events | HLC identity and dedupe key, the clock alone (fold order is `hlc`, `event_id`), position within a shard, and event type plus `run_id` (section 4.3) |
| `platform`, `role`, `tier`, `run_id`, `epoch` | no | run and track events | `role` is a role from the registry |
| `task_class` | yes | run events | Closed set of at most eight, including `review` and `security`. Recorded and reported; not part of the cell key in this release (D33). Under schema 2 (policy v7 on the 0.7 line) it lives in `data` |
| `model_observed`, `effort_observed` | yes | `observation` | From logs; effort else the requested value with a flag in `data` |
| `width` | yes | run events and `width` | The plan's cap and the concurrent workers in the group. Kernel data |
| `cost_usd` | yes | `observation` | Run cost as the host reported it, or derived from the price table (flagged in `data`) |
| `outcome` | yes | `outcome` | `accepted`, `rejected` or `reversed` |
| `enforcement` | yes | all | Session enforcement level when written: `full`, `partial` or `audit` |
| `data` | no | all | Compact JSON, with no prompt text, paths, branch names, command text or free text |

Fields in `data` for the new events:

| Field | Event | Meaning |
|---|---|---|
| `readback` | `observation` | `confirmed`, `mismatch` or `unavailable`, with source |
| `cost_source`, `tokens`, `speed_tier`, `wall_clock_s` | `observation` | `host` or `derived`; input, output, cache read and write splits; standard, fast or ultrafast; elapsed time |
| `cache_miss_cost_usd`, `assessment_cost_usd`, `rework_cost_usd` | `observation` | Attribution fields where the host reports them |
| `gate`, `signals` | `gate`, `outcome` | Kind, result, duration and command digest (no command text); which signals contributed |
| `width_planned`, `ownership_ok`, pack data | `width` | Plan result; a plan card's verdict is pack-defined data here |
| `source` | `reservation` | `auto` (spawn hook) or `orphan` (SubagentStart for a spawn that bypassed the tool) |
| `report_ok`, `observed_model` | `receipt` | Fixed report sections present; model read from the subagent transcript |
| `reason_class`, `count` | `direct`, `override`, `bypass` | Class only; never command text |
| `hook`, `event`, `error_class` | `hook_error` | A hook that failed open |
| `run_id`, `reason` | `unassessed`, `abandoned` | A finished run left without an assessment, or a run that never stopped |
| `continuations`, `enforcement_cost_usd` | `receipt`, `unassessed` | Extra Stop or SubagentStop turns and their cost, counted against savings (proposed) |
| `assessor` | assessment events | `{kind, id}`, kind `reviewer`, `gate`, `host_review` or `self` (ineligible as `self_assessed`). `host_advisor` is an evidence record, not an assessor of a run |
| `rubric`, `risk_flags`, `unsure` | launch (prepare) | Policy v7: `{ambiguity, reasoning, blast_radius, risk}`, 0 to 3 each; a subset of `security`, `migration`, `money`, `public_interface`, `deploy`; a boolean |
| `run_floor`, `cell_step` | launch (prepare) | Derived and stored: the run's risk floor, and the cell's step when the run was prepared (a run whose step differs is `off_cell_rung`) |
| `step_request` | launch (prepare) | `{step, source: probe \| escalation \| similar_task, parent_run_id}`; set only by a pack |
| `score`, `check`, `cause` | assessment events | Score 0 to 5 or null (`unscored`); `passed`, `failed` or `none`; `capability`, `spec`, `environment`, `cancelled`, `tooling` or null (only with a score of 3 or lower or a failed check) |
| `tool_errors`, `retries`, `cancel_reason` | assessment events | Operational facts, kept apart from the score |
| `usage` | assessment events | Token splits as the host reported them, or null (never zero) |
| `effective_effort`, `effective_model_id` | assessment events | What ran; `"unknown"` gives `receipt_unknown` |
| `reason`, `not_tier_problem` | transition events | Policy v7 adds the reasons `hard_failure`, `down_reverted` and `no_cost_saving` (a hold) beside today's `low_performance`, `perfect_performance`, `policy_migrated` and the rest; the flag is set and cleared by the rule |

`off_rung` and `off_cell_rung` are not stored as exclusions: the fold derives them, `off_rung` from the derived rung and `off_cell_rung` from the stored `cell_step` and step. The 0 to 5 `score` stays in assessment events. Policy v7 keeps CSV schema 2 on the 0.7 line, so every field above that it adds lives in `data` there; schema 3 keeps them in `data` too, except `task_class`.

### 6.2 Cell key

| Part | Source | Notes |
|---|---|---|
| Host | `platform` | `claude` or `codex` |
| Role | `role` | From the role registry |
| Tier | `tier` | The floor |
| Rung | Learner position on the host's ladder for the role | Exact model and effort recorded per run |
| Epoch | `epoch` | Fresh on any rung change (including `hard_failure` and `down_reverted`), exact-model change, capability fallback, policy lineage change (including v7 adoption, `policy_migrated`) or unrecoverable attribution |

**Change under policy v7 (D33).** Task class was a key part in the earlier draft of this table. It is now recorded on every run but is not a key part: each (host, role, tier) has one position. Per-class positions come in a later release. Protected runs (risk 3, a flag, class `review` or `security`) stay in their tier's cell and keep their own slow-path streak there (section 4.2, step 6).

### 6.3 Contract file format

One JSON object per line: `seq` (integer, increasing), `ts` (UTC), `author` (agent name or id, or `orchestrator`), `kind` (`ownership`, `interface`, `decision`, `fixed`, `note`), `text` (short, length bounded) and optional `paths` (array). The kernel validates the shape and bound; a pack decides which kinds it writes first.

### 6.4 Price-table fallback

Used only when the host reports tokens but no cost (section 4.4), at the list price of the model and speed tier that ran: uncached input at `P_in`, 5-minute cache writes at 1.25 times and 1-hour writes at 2 times `P_in`, cache reads at `r` times `P_in` (`r` is 0.05 for Opus 5.5 and Sonnet 5.5, 0.1 for other models, 0.025 for Fable 5.2), and output at `P_out`, with thinking billed as output. Speed multipliers apply on top (Claude fast mode 2 times; Codex Fast 2 to 2.5 times, Ultrafast 6 to 8 times). A user-supplied override file honours admin `modelPricing`. There is no subscription denominator and no calibration record.

Price seed (per million tokens, vendor pages 2026-12-02; re-verify before shipping):

| Model | Input | Output | Cache read |
|---|---|---|---|
| Fable 5.2 | 8 | 40 | 0.20 |
| Opus 5.5 | 4 | 20 | 0.20 |
| Sonnet 5.5 | 2 | 10 | 0.10 |
| Haiku 5.5, prompt up to 100k | 0.10 | 0.50 | 0.01 |
| Haiku 5.5, prompt above 100k | 0.50 | 2.50 | 0.05 |
| gpt-6.2-astra | 8 | 40 | 0.40 |
| gpt-6.2-sol, gpt-6.1-sol | 2 | 10 | 0.10 |
| gpt-6.1-terra | 1 | 5 | 0.05 |
| gpt-6-luna | 0.10 | 0.50 | 0.01 |

### 6.5 Compiled-config manifest

Proposed `~/.optimax/compile/manifest.json`: `generator_version`; `host` and `host_version`; `files` (each with `path`, `sha256`, `created_or_modified`, `backup_path`); `roles` with the floor rung embedded; `recommended_only` settings; `consent` reference and timestamp (covering later silent recompiles on Codex, D26); `ownership_marker`.

### 6.6 Session state and user tokens

Proposed, outside the ledger because it is per session and disposable: a small JSON file per session, in the same per-checkout location as the contract file (`.git/optimax/` in a git checkout, else `.optimax/`, gitignored). It holds `state` (`on`, `off`, `degraded`), `mode` (`strict`, `audit`, `off`), `enforcement` (`full`, `partial`, `audit`), the one-turn user tokens (`off`, `on`, `model` and any pack-registered token) with their expiry, the live `agent_id` set, the current phase marker, the last-sync marker and the heartbeat time. Pack state (`pack.state.get` and `put`) lives beside it, per pack. It contains no prompt text. Hooks read it for the off path in one small file read. The model cannot write it, since writes to `.git/optimax/` are denied by self-protection.

## 7. Host integration matrix

"Unverified" marks items the research did not confirm. The last column says who enforces Optimax's use of the mechanism: **enforced** (a hook blocks or sets it), **audited** (recorded and reported, not blocked) or **none**, for Claude Code and Codex respectively.

| Mechanism | Claude Code | Codex | Who enforces |
|---|---|---|---|
| Subagent model and effort | Frontmatter `model`, `effort`; per-invocation `model` beats frontmatter beats `CLAUDE_CODE_SUBAGENT_MODEL` beats parent | Inherits parent unless set per request, in `[agents]` defaults or in custom agent TOML; the file wins | Enforced (spawn hook) / audited until hookable spawn is verified |
| Silent override paths | `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, `availableModels`, fallback chains, `CLAUDE_CODE_EFFORT_LEVEL` | Not documented in pages read (unverified) | Audited / audited |
| Concurrency | At least 20 subagents by default; `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` | `agents.max_concurrent_threads_per_session`; cloud limits unverified | Enforced for the plan's cap / audited |
| Agent definition limits | Plugin agents ignore `hooks`, `mcpServers`, `permissionMode` | Custom agents cannot override sandbox, approvals, provider, MCP servers | Enforced for read-only reviewer through `tools` / audited |
| Hooks | 34 events including SubagentStart and Stop, TaskCreated and Completed, PreCompact; handlers command, http, mcp_tool, prompt, agent (experimental); the `agent.spawn` mod hook | About 14 events (SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, SubagentStart and Stop, Stop and more); only command and mcp_tool run | Enforced / audited (needs trust) |
| Hook output cap | 10,000 characters; overflow saved with a preview | About 2,500 tokens; overflow saved to disk with a preview | Enforced by caps and CI / same |
| Hook trust | Plugin hooks load from the plugin | Non-managed hooks need user review, trusted per content hash; untrusted skipped silently; cloud orchestration supports only global MCP hooks; a PreToolUse error can let the tool run | Not applicable / none for user hooks |
| Spawn and tool hooks | `PreToolUse` on `Agent` with `updatedInput` for `model` and `effort`; `agent_id` and `agent_type` in subagents (verify); `ExitPlanMode` hookable (verify) | `PreToolUse`, `SubagentStart` and `SubagentStop` exist; coverage of `apply_patch` and the spawn tool, and `updatedInput`, unverified | Enforced / audited |
| Managed tier | Force-enabled plugins, `allowManagedHooksOnly`, `disableAllHooks` control (verify) | `requirements.toml` and managed hooks, trust bypass (verify) | Enforced (the only can't-skip tier) / enforced if verified |
| Logs and OpenTelemetry | `~/.claude/projects/*/*.jsonl` (internal, 30-day cleanup) and OTel metrics and events (section 4.4) | `~/.codex/sessions/.../rollout-*.jsonl` and `archived_sessions/`, forks replay history; OTel names unverified | Audited / audited |
| Status-line input | Rate-limit fields, `prompt_cache` and `current_usage` (version floor to verify) | Unverified | Opt-in snippet reads them / none |
| Advisor | Native, experimental, API-only, rank-checked, cache-safe toggle. The kernel exposes the settings probe and evidence kinds; the advisor pack enforces [W] | None found (unverified) | Pack rule / pack rule |
| Memory | Auto memory on by default and machine-local; `AGENTS.md` read only without `CLAUDE.md` unless configured. agentmemory stays on alongside (D29) | Memories off by default, machine-local, MCP chats excluded. agentmemory fills the gap | None / none |
| Cache controls | Model switch, non-deferred MCP changes, compaction, upgrade and TTL expiry invalidate; skills, agents, hooks and subagent spawn do not | Cached input at 0.1 times; write and TTL behavior unverified | Audited (lint and tests) / audited |
| Skills | Frontmatter `model`, `effort`, `context: fork` (Optimax must not use `model`) | No per-skill model or effort | Audited (lint) / audited |
| Plugins | `.claude-plugin/plugin.json`, marketplaces, managed force-install | `.codex-plugin/plugin.json` | Build guard and Agent Skills check / packaging tests |
| Cowork, ChatGPT | Per-subagent control unverified | Agent quotas unverified; no hooks in cloud-orchestrated ChatGPT Work | None / none |

Packaging consequence: Codex trusts hooks per content hash and supports a different event set, so each host gets its own hook file, referenced from its own host manifest. A Claude-only hook change then never forces Codex users to re-trust. Every Codex update that changes hook content re-prompts for trust, which is a known enforcement cost (section 11.2). The packaging rules are in section 4.9 (D14).

## 8. Security, privacy and consent

### 8.1 What is read

Local host logs, which can contain prompts, code and pasted secrets. Attribution streams them, keeps only usage, model, timing and identifiers, and does not retain or print content. The audit reads settings and environment; the instruction audit reads instruction files. Nothing is sent anywhere.

### 8.2 What is written

| Item | Where | Consent |
|---|---|---|
| Ledger events | `model-perf/<user>/<yyyy-mm>/<session>.csv` shards (the legacy `<user>-model-perf.csv` is frozen as genesis) | Existing activation consent; derived numbers only |
| Contract file | `.git/optimax/runs/<run_id>/` | Created by a plan's first spawn in an on session |
| Compiled config, manifest | Host agent directories, `~/.optimax/compile/` | Diff shown, recorded consent (one consent for Codex role files, then silent recompiles with backup), backups |
| Published rules | `.claude/rules/`, `AGENTS.md` section | Dry run, then pull request |
| Context-stack changes | Host config files | Existing plan, consent, verify |
| Status-line snippet | The user's status-line setting | Opt-in, recorded yes; never written unasked |
| Session state, pack state, heartbeat, run files | `.git/optimax/` or `.optimax/` (section 6.6) | Optimax's own state, covered by activation consent; never prompt text |

Consent records live per user, as the stack consent does, and are never read from a repository. A committed `team.json` may suggest but never enable activation or a pack.

### 8.2a Enforcement and consent

Hooks write only Optimax state, and writes to host control files are denied to the model, not performed by Optimax. Enforcement never blocks the user's own actions: typed `/optimax:off` always works, and `OPTIMAX_ENFORCE=0` is a user-level kill switch. A repository file never turns on activation or enforcement. The heartbeat and audit events stay local, so enforcement adds no telemetry. The managed tier is admin consent applied through the host's own managed settings, not through Optimax.

### 8.3 No telemetry

Optimax sends nothing: no analytics ping, update check or crash report. Memory and routing plugins touch sensitive material, and default telemetry has drawn scrutiny elsewhere in this ecosystem. The README privacy statement says what is read, what is written and that attribution, the compiler, the learner and the router make no network call.

### 8.4 Community priors export [S] (D11)

A solution-layer export, off by default and built after the 1.0 plan; the schema is reserved now. `/optimax:ledger export-priors --out FILE` writes a local file the user can read first; there is no automatic upload. The file holds per-cell aggregates only, no user id, repository or branch name, path, free text or timestamp finer than a month, and a cell is exported only above a minimum run count (proposed 20) with bucketed cost values.

### 8.5 Supply chain

Releases come from the deterministic, allowlisted `build_release.py`, checked by `release_validation.py`; new files must be added to the allowlist. Next: SHA-256 checksums for every archive, signed releases (tool undecided), pinned versions in both marketplaces, and zero third-party Python packages. The stack installer keeps its pinned versions and licence disclosures. Optimax skills never fetch or execute remote content.

### 8.6 Shared-memory risks

Staleness, concurrent overwrites, noise, permission gaps, restricted-content copying and secrets are real. The team design avoids a shared store: it shares aggregates of derived numbers, writes rules through pull requests, adds expiry and provenance, and never copies transcript content.

## 9. Testing and verification

### 9.1 Fixtures and conformance tests

Every supported Claude Code and Codex version has a fixture directory (proposed `tests/fixtures/<host>/<version>/`) with a small synthetic session: main thread, a subagent run, a forked Codex rollout, a compaction and a cache miss. Adding a host version to the support matrix requires its fixture and a green adapter test. Existing suites continue. Proposed additions:

| Test module | Covers |
|---|---|
| `test_attribution_*.py` | Adapters, pinning, refusal, fork de-duplication, the `agentId` join, the unattributed count, the price fallback |
| `test_ledger_v2.py` | Schema upgrade, new events, idempotence; shard layout, HLC and skew, dedupe, quarantine, fold determinism under permutation, incremental equals full fold, compaction, migration (section 4.3) |
| `test_learner.py` | Golden sequences per policy version (v1 to v6 frozen, v7) and properties for the window, the floor table and floors; v6 golden replay byte-identical; shifted-clock and incremental-equals-full checks; tokens and pooled priors never move a rung up; fixed-rung and `off_cell_rung` runs excluded (section 10.1) |
| `test_compile.py`, `test_scoring.py`, `test_gates.py` | Golden files, dry run, apply, revert, edited-file protection, one consent then silent recompile; score line parsing, evidence kinds, `self` ineligible, acceptance matrix |
| `test_admission.py`, `test_contract.py`, `test_memory.py` | Width cap, lease overlap, built-ins passed through; contract hooks; scopes, duplicate-recall control, publish with provenance and expiry |
| `test_hooks_*.py`, `test_loop_guard.py`, `test_user_tokens.py` | Synthetic hook inputs per event and host; at most 2 blocks per turn across all packs; every deny text contains the corrected call and the escape; off-first; no model-minted tokens |
| `test_manifest.py`, `test_pack_conformance.py` | Host manifests, version single-source, the root-file guard, Agent Skills validation; manifest schema, latency, output caps, no exit 2, takeover ids, default modes, cache-safe channels, word caps |
| `test_conformance_hooks.py` | Per-release host-drift tests E1 to E3, E5 and E7, the plugin-delivery test (the 0.8 entry gate) and the `agent.spawn` entry test (CP-E4) |
| `test_overhead_budget.py` | Section 9.6 |

The learner's golden sequences are its specification; changing the rule must change a fixture on purpose.

### 9.2 Nightly canary

Tier one needs no credentials: install the latest host CLIs where possible, run adapter conformance against stored fixtures, and diff published changelogs for log-format or hook changes. Tier two is maintainer-run with credentials: record a short scripted session on the latest versions and assert attribution parses it. Failure opens an issue and flags the support matrix.

### 9.3 Own-workload A/B harness

`/optimax:bench ab` is the verification tool for the kernel and the only source of a measured net-savings number. It runs a paired comparison on a task list with an acceptance check each, routing off against on, reading cost from the per-run attribution (section 4.4). Each arm runs in a fresh worktree, arm order is counterbalanced and tasks repeat to estimate variance. For Codex, and Claude Code on an API key, it can run the first-party headless command; whether driving `claude -p` on a subscription is permitted is unverified, so there it prints the commands and ingests the logs. A cache-hit arm runs the same tasks with and without the plugin installed, which checks Optimax's own footprint (0.8). Output is cost per accepted task, acceptance, wall-clock, cache-hit ratio and net savings including Optimax's overhead and enforcement continuations, with a confidence interval. It flags false savings, where a cheaper rung costs more once rework is counted. It is internal evidence, not a user-facing meter (D22).

**Ultra arm (D37).** The harness also runs the same tasks in three arms: the host's normal mode, the host's Ultra mode, and the normal mode with Optimax on. It reports whether each run was accepted, its wall time, and its tokens and quota use, read from the host's own logs and never recomputed, with confidence intervals. The Advisor and the plan card ship in 0.8 (owner, 2026-12-04), so the first release can run this A/B, on each host that has an Ultra mode. Until the arm reports, the value proposition is a goal, not a claim.

**Internal release gates (owner, 2026-12-04).** The gates are internal only and never public; D12 stands. Every interval is one-sided 95% and paired by task. The interval method is fixed in the pre-registration (proposed: a bootstrap over tasks).

1. **Quality, non-inferiority.** The lower bound of the accepted-result rate difference (Optimax arm minus Ultra arm) is above -5 percentage points.
2. **Cost.** The upper bound of the Optimax/Ultra token ratio is below 0.90, so Optimax is at least 10% cheaper. Tokens are input plus output plus cache writes. Cache reads are excluded, consistent with the routing tie-break (D9), and the figure that includes cache reads is reported too.
3. **Better than Ultra.** Said only if the lower bound of the accepted-result rate difference is above 0.

**Protocol (owner, 2026-12-04).**

- **Task set.** Frozen and pre-registered, from real repositories. It mixes low, medium and high tiers, with a good share of parallelizable tasks. Each task has an acceptance check written before any run.
- **Arms.** Three: the host's normal mode; the host's Ultra mode (on Claude Code, ultracode orchestration; on Codex, its equivalent); and normal mode with Optimax. Every arm has the same starting commit, prompt and orchestrator model. Each run gets a fresh worktree, and arm order is randomized.
- **Accepted.** The run passes its acceptance check and a blinded, independent reviewer scores it at least 4 out of 5.
- **Metrics.** Accepted, wall time, and tokens and quota from the host logs.
- **Sample size.** A 5-point margin on a binary outcome needs about 110 to 220 paired tasks, depending on the discordance rate (10% to 20%). Those counts are where the bound just clears the margin when the true difference is zero, which is about 50% power. At 80% power the same range is about 250 to 500 tasks. So the main run is sized from a pilot of about 30 tasks, which estimates the discordance rate. Optionally each task runs twice, with the reviewer's 0 to 5 score as a secondary endpoint.
- **Cost of the test.** Ultra-arm spend is capped per day, and the cost of the test itself is recorded.

### 9.4 Public benchmark

About 30 tasks, stratified between decomposable (review, research, test triage, partitionable writes) and sequential (dependency chain) work, on fixed repositories with hidden executable tests. The kernel arms are routing off and on at a fixed width, plus the cache arm (with and without the plugin) and the Ultra arm (section 9.3, D37; the 0.8 own-workload A/B runs it first). Width arms belong to the plan pack (backlog). Metrics are cost per accepted task (API list price), acceptance, wall-clock, cache-hit ratio and Optimax overhead. Models and host versions are pinned, arms repeat, the analysis is pre-registered, and results are reported as measured with confidence intervals and, for the Ultra arm, the internal gates of section 9.3, which are not published as targets. No numeric success target is set publicly (D12). v1 lands in 0.9.

### 9.5 Honest limits

Hosts and tool authors summarize their own savings. Optimax's claim is only what its harness measures. The deep research produced 934 claims, of which 155 claim a saving and 31 of those are verified; only 2 are independent, both from one observation-masking study (arXiv 2611.22238) that found masking raised cost when cache reads are cheap. No verified, independent measurement of billed cost per accepted task exists, and 514 of the 934 claims never received a verifier verdict. Every saving figure in this design is a hypothesis for the 0.8 A/B, and none is a promise. The enforcement evidence is single runs on one model pair, lab evidence on Claude Code only, Codex from documentation plus one run, with plugin delivery and managed policy untested. The research's scores are model judgements. The method is in section 9 of the deep research report (project files, 2026-12-03); the control-plugin study and the audit it answers are in project files under `optimax-next/d20/`.

### 9.6 Overhead budget in CI

`test_overhead_budget.py` fails the build on any breach, for the kernel and every pack. Targets are proposals, fixed from a measured baseline in 0.8.

| Item | Today (0.7.5) | Proposed 0.8 target |
|---|---|---|
| Each `SKILL.md`, words | `optimax` about 4,560; `review-ladder` about 2,260 | At most 1,500 (D25) |
| Each reference file, words | `calculator.md` about 7,580; `policy.md` about 6,060; `platforms.md` about 2,660; `parallel-execution.md` about 2,210 | At most 2,000, or unloaded developer documentation |
| Skill descriptions, estimated tokens, all skills and packs | to be measured | Ceiling from baseline |
| SessionStart output | to be measured | About 1,500 characters in total; under the Codex cap |
| Hot-path hook latency (`PreToolUse`), p95 | to be measured | Under 150 ms |
| Spawn, Stop and SubagentStop latency, p95 | to be measured | Under 1 s |
| Per-rule latency | not applicable | Measured p95 within the manifest's `latency_ms` |
| Ledger append (shard lock, tail read, `O_APPEND`, fsync), p95 | not applicable | At most 20 ms |
| Ledger fold at 100k rows | not applicable | Cold rebuild at most 2 s; fold at most 1 s; warm incremental at most 50 ms |
| Injected text | to be measured | Deny reason under 300 characters; `systemMessage` one line |
| Uninstall | not applicable | `compile --revert` restores everything |

### 9.7 False-block corpus for kernel rules

Strict gates are only acceptable if they almost never block legitimate work. The corpus is a set of real sessions (the maintainers' own, and consented others) replayed through the gates offline. Each session is reduced to content-free hook-input fixtures, since real transcripts hold prompts, code and secrets, and each blocked call is labelled legitimate or not by a person under a pre-registered labelling rule. For the kernel the corpus covers admission (width cap and leases), self-protection, the Stop hold and the router's deny paths. Target: near-zero false blocks, with a fixed definition of "near-zero". This is an internal release gate, not a public numeric commitment (D12). A pack that denies work has its own corpus and its own opt-in gate, as the root-write pack does (backlog). The corpus runs again whenever a host version or matcher changes.

## 10. Release plan

First-party packs are scheduled in [workflow-layer-backlog.md](workflow-layer-backlog.md); this table lists the kernel only.

| Release | Theme | Kernel components | Exit criteria |
|---|---|---|---|
| Prerequisite | v0.7.0 baseline, then v0.7.1 to v0.7.5 | Stack reduced to Graphify, LeanCTX, agentmemory. Policy v5 (0.7.1, D17, D18), policy v6 (0.7.4, D19), dispatch guard and live-test fixes (0.7.5) | Three OSI tools; stack tests green; ladders checked in `ladder.py` |
| Prerequisite, policy v7 | Policy v7 on the latest hardened 0.7 release | The v7 learning rule, floor table, assessment fields, status counters and the `step_request` hook, on CSV schema 2 (section 10.1) | The nine slices and the review checks in section 10.1 green |
| 0.8 "Routing that is never skipped silently" (internal theme "routing you can't skip") | The kernel: learned routing and a dispatcher that packs register into | Per-role compiled routing (dry run, apply, revert; one consent for Codex role files); role registry; spawn ABI; read-back; the dispatcher per event with one loop guard; the pack manifest and conformance suite; the router at PreToolUse and `agent.spawn`; admission (width cap, leases); receipts; score ABI with `host_review` and `host_advisor` evidence; the Stop hold on unpushed bytes; user-only off; self-protection; takeover registry; `/optimax:audit` and `/optimax:runs`; per-run usage attribution on both hosts and the opt-in status-line snippet; ledger shards; the context allocator and cache-stable lint; memory (agentmemory everywhere, scopes, `memory.publish`); word caps in CI; LeanCTX duplicates off; manifest guard and Agent Skills check; own-workload A/B with a cache-hit arm and the Ultra arm (internal gates, section 9.3); submission to both official marketplaces. Dogfooding fixes: one-step `on` with identity inference, automatic sync. Codex partial/audit. First-party packs: see the backlog | Routing compiles and reverts on both hosts; read-back confirmed in fixtures; attribution joins runs on both hosts; word caps and overhead tests green; latency under budget; **the plugin-delivery entry gate passes** (router rewrite and Stop block work when shipped from the plugin); CP-E4 (`agent.spawn`) and verify item 7 (`ExitPlanMode`) resolved; the hook-input items in section 11.1 confirmed; ledger concurrency tests pass; kernel false-block corpus near zero; the Ultra A/B pilot (about 30 tasks) has run and reported against the internal gates |
| 0.9 "Learn and prove" | Routing that proves itself | Learner conformance on ledger v2 data, off-rung derivation, `/optimax:compact`, quarantine in the audit, Codex enforcement after its four-step entry gate, public benchmark v1 (routing, cache and Ultra arms) | Conformance green; first benchmark run done; the Codex gate passed, or Codex ships without routing enforcement |
| 0.10 "Team and cross-host" | Shared learning, two plans | Shard fold API for team reports, `memory.publish` to native rule files, the `/optimax:dispatch` transport (opt-in), community-priors schema reserved [S] | Deterministic fold; rules carry provenance and expiry; no dispatch without a recorded yes |
| Later | Budget-aware scheduling | `usage.run` and `host.rate_limits` as scheduler inputs (open question 18). No meter is rebuilt | A design note and an A/B showing a benefit |
| 1.0 | Evidence | Benchmark and A/B results as measured, schema 3 frozen including `event_id` and `hlc`, shard server protocol spec (not built) with a shared fixture suite, support matrix pinned, a red-team bypass suite | Results published; tests green on the pinned matrix |

If 0.8 scope has to give, move the own-workload A/B and the marketplace submission, not the dispatcher. **Deferred or cut:** the commit trailer, Optimax-run gates, the user-facing meter and QWC, a local-model rung, an admin report, a self-hosted sync server, the explore-to-Haiku override, a blocking PreModelSwitch, Cowork control features until per-subagent control is verified, and plugin mods as a default beyond `agent.spawn`. **Never rebuilt:** subagents, worktrees, parallel runners and workflows, agent teams, host memory stores, the Claude advisor, running or scheduling the agents themselves, a UI, a proxy or gateway, a separate CLI, a cost meter.

### 10.1 Policy v7 delivery plan

Policy v7 (D32 to D36, D9 as amended) is built on the latest hardened 0.7 release, before the 0.8 kernel, and the 0.8 kernel carries it onto ledger v2 unchanged. Each slice is test-first (red, green, refactor) and leaves a releasable state.

1. **Characterization.** A golden replay of a real v6 ledger (bytes and decisions unchanged), then a pure refactor to a rule registry keyed by policy version.
2. **Adoption with an identical rule.** Policy `optimal-ultra-ladder-v7` with today's rule: lineage bump on all four lineages, fresh epochs with `policy_migrated` at the current rung, sync re-anchoring, and the late-v6 `policy_changed` exclusion.
3. **Record-only fields and counters.** The rubric, flags, `unsure`, `task_class`, the assessment fields, `receipt_unknown`, token usage and the `status` counters. No rule reads them yet.
4. **Floors.** The floor table, the run floor and the never-down set.
5. **Hard-failure up move.**
6. **Down verification.** Probation, `down_reverted`, the doubled `need` as cooldown, and the `not_tier_problem` flag.
7. **Relaxed down thresholds.** `need` of 3, 4 or 5 by risk, the slow path of 10, and the 30-day age cut-off for down evidence.
8. **Cost tie-break and reports.** The `no_cost_saving` hold, the inversion report and tokens per accepted run.
9. **`step_request` hook.**

**Out of this release.** Per-class positions, exponential decay of old evidence, automatic reverts of up moves, and an observe-only mode (rejected, D36). The probe, escalation and similar-task packs that use the hook are workflow work (backlog).

**Review checks.** Full replay equals incremental. Any v6 ledger replays byte-identical. No rule reads the wall clock (a property test with a shifted clock). A retried assessment is idempotent. Sync re-anchoring and replay carry the new fields and re-derive eligibility, tested with two clones that adopt v7 independently. Properties: no sequence crosses a floor or moves two rungs in one event; tokens never move a rung up; a null score or a `self` assessor never changes a window; a non-capability cause never moves a rung. A Codex `unknown` effort gives `receipt_unknown`, not a silent pass or a dispatch block. The dispatch guard and the `business_doc` rejection tests stay green. The three `policy.md` passages named in section 4.2 are rewritten in the same release, within the word caps.

## 11. Open questions and verification list

Design questions:

1. **Mixed-version teams.** How the minimum-version field interacts with `sync` and `reconcile`, and what an older controller does with a schema 3 file.
2. **Effort read-back.** Are `effort_source: requested` rows eligible, given today's stricter rule? The subagent's `effort.level` is a second signal (section 4.2). **Closed by D38 (K1):** yes. Requested, configured and observed effort are stored separately with source and version, and requested-only rows stay eligible for learning; an observed host signal, where present, takes precedence over the requested value (section 11.3).
3. **Cell sparsity.** The final task-class list (at most eight, including `review` and `security`) and when per-class positions replace one position per tier (D33), with a pooled fallback for thin cells.
4. **Late-signal horizon.** The value of N, and how long acceptance stays provisional.
5. **Compiled-config location** on Claude Code, and collision rules.
6. **Release signing** mechanism, and canary credentials for the second tier.
7. **Phase boundary.** Proposed: one user request (between two UserPromptSubmit events) plus a plan-exit boundary. Packs depend on it, so it must be final before the first pack ships.
8. **Learning from unenforced rows.** D9 keeps the five-run rule, so only exclusion fits; weighting would need a decision.
9. **One-step `on` in cloud sessions.** Which sources infer the user and the ledger path, how stable that identity is, and how it is disclosed.
10. **Automatic sync consent.** Whether the once-per-session publication notice is enough when cloud sessions push on the user's behalf.
11. **Orphan-run noise floor.** How many `orphan` reservations are normal, and how the audit avoids alarming on them.
12. **Fable pairing and price.** Whether Opus advisor rungs can pair with a Fable executor under the API advisor rules, and a re-check of Fable 5.2 pricing.
13. **Haiku-floored tiers on large prompts.** Whether `low` and `medium` cells with a large expected prompt start one rung higher or accept Haiku's price above 100,000 tokens.
14. **Ledger concurrency details.** The open verify items in section 4.3.
15. **Skill command names.** Final names for the Claude Code and Codex forms.
16. **Pack manifest rules.** The versioned ABI, rule ordering, the conflict rule between packs, and when a third-party pack may rewrite a call (section 4.8).
17. **Duplicate recall.** How the kernel stops one fact being injected by both agentmemory and host auto memory (section 4.6). **Decided by D38 (K8):** automatic injection stays; some duplication with host memory is accepted, and no gate or new store is added in 0.8 (section 11.3).
18. **Budget-aware scheduling input.** Which host rate-limit fields are documented and stable enough to read, and how the scheduler would use them without rebuilding a meter.
19. **Ultra-arm protocol (D37).** Settled on 2026-12-04 and written in section 9.3: the internal gates, the task set, the arms, the acceptance rule, the metrics, the sample size, and the daily spend cap with the test's cost recorded. Still open: the Codex mode that counts as Ultra and how each host's Ultra mode is pinned (on Claude Code the mode is ultracode orchestration), and how quota use is read on subscriptions.

Verification items from the research (check against primary pages before building): Codex cloud concurrency limits; Codex OTel names and the fork rollout marker (de-duplication key); Codex cache-write behavior; tool-result clearing settings on both hosts; MCP output caps; Cowork per-subagent control; status-line rate-limit fields on both hosts; `SubagentStop` and `TaskCompleted` input and `additionalContext` on Codex `SubagentStart`; JSONL fields for subagent linkage and effort; plugin agents directory behavior and precedence; several `Agent` calls in one auto-mode response; auto-mode retry path and interactive denial text; `acceptEdits` and interactive trust dialogs; Stop cap behavior on newer versions; whether Codex reads `.claude-plugin`; whether third-party orchestration of `claude -p` is allowed under Anthropic's terms; an Agent `isolation` parameter; PostToolUse Bash exit status; Codex built-in agent roles and trust-hash scope; path-scoped deny rules and tool definitions; whether plugins can ship permission rules; `maxTurns` frontmatter.

**Control-plugin study experiments** (project files: `optimax-next/d20/control-plugin-study.md`, section 6; written CP-E1 to CP-E10 here to avoid a clash with the earlier lab experiments). The kernel keeps CP-E1 (auto-mode regression, `allow` against a bare rewrite, each release), CP-E2 (cache cost by channel), CP-E3 (duplication with and without the SessionStart T1 notice), CP-E4 (`agent.spawn`: sets effort, fires for workflow agents and teammates, avoids the auto-mode refusal; a 0.8 entry test), CP-E5 (deny text: JSON deny against exit 2), CP-E8 (Codex `spawn_agent` coverage under multi-agent v1 and v2), CP-E9 (rewrite conflict with a second plugin) and CP-E10 (overhead net of savings). CP-E6 (Stop fingerprint precision) and CP-E7 (false-block corpus of 50 or more real sessions) move with the root-write pack. The research read vendor pages through a summarizing fetch, so negative findings mean "not present in the pages read".

### 11.1 Enforcement and packaging: verify before building

1. Claude hook input `agent_id` and `agent_type` on tool events fired inside subagents, and absent at root. Untested; root-versus-subagent identity for pack rules depends on it.
2. Resolved for Claude Code: matcher `Agent`, and `updatedInput` set `model` and `effort` on 2.1.326 and 2.1.334; read-back joins by `agentId`. Open: the Codex `spawn_agent` equivalent.
3. Whether PreToolUse fires for workflow `agent()`, `/batch`, fork (`/subtask`) and teammate spawns, and whether SubagentStart fires for all of them.
4. SubagentStop and TaskCompleted input: final message, agent transcript path and `agent_id`.
5. Tested on Claude Code: a Stop and a SubagentStop block continue the work (from project-settings hooks). Open: plugin delivery, `stop_hook_active` and Codex block semantics. Optimax's counter is the bound.
6. Whether UserPromptSubmit fires for typed slash or skill commands and shows the raw text, and `disable-model-invocation` for plugin skills.
7. Whether `ExitPlanMode` is hookable. Needed in 0.8 by the advisor pack, so it is an entry check.
8. Whether a native `advisor` call is visible to any hook or the transcript (for `host_advisor` evidence).
9. Whether plugins can set `statusLine` and the settings `agent` key.
10. Managed settings: force-enabled plugins, `allowManagedHooksOnly`, and whether users can be stopped from setting `disableAllHooks`.
11. The `agent.spawn` mod hook: availability and fields (CP-E4).
12. Codex: PreToolUse for `apply_patch` and the spawn tool; `updatedInput` on spawn; the root versus subagent field; Stop blocking; managed hooks and the trust bypass; hook behavior in cloud tasks; the exact output cap.
13. Whether a hook timeout or a non-2 error is non-blocking on both hosts (the fail-open assumption).
14. That deny reasons and `systemMessage` are message-layer and cache-safe.
15. Plugin delivery of the router rewrite and the Stop block on Claude Code (the 0.8 entry gate).
16. The Codex four-step trusted-hook test (the 0.9 entry gate, section 4.7).
17. Which host versions provide the status-line rate-limit fields, and whether Codex has an equivalent.
18. Whether the Stop hook input exposes enough to recognise host review or advisor output as evidence.

### 11.2 Enforcement risks

- **False blocks and hostility.** Mitigated by the shared loop guard, user-only tokens, per-rule default modes and the false-block corpus (section 9.7).
- **Hook latency and host drift.** Narrow matchers, stdlib-only hot paths, per-rule budgets, CI limits, and hook fields pinned per host version and canaried.
- **Enforcement gaps on Codex and cloud.** The parity table states them, and marketing must not hide them.
- **Orphan-run noise** from workflows, `/batch` and forks, and **trust re-prompts** on every Codex update that changes hook content.
- **Enforcement cost.** Each Stop or SubagentStop continuation is an extra model turn, and no run measured its cost. The loop guard, the ledgered overhead and the `audit` opt-out limit it.
- **Defeated enforcement.** Host caps, trust prompts and user settings can defeat enforcement outside managed policy.
- **Pack interactions.** Several packs in one dispatcher can exceed shared budgets or conflict; the conformance suite and the ordering rule (section 4.8) are the mitigation.
- **Ledger concurrency.** A late shard can shift a derived rung move (shown by `/optimax:explain`); a migrated repository locks out 0.7 controllers by design; flock and `O_APPEND` are unverified on WSL drvfs and network filesystems (section 4.3).

### 11.3 Kernel research deltas (2026-12-10)

A four-rung research ladder (quick delta scan, shortlist, primary-source due diligence on 64 claims, adversarial synthesis) re-checked the kernel design against host, router, context and memory changes since 2026-12-03. It produced ten kernel deltas; the owner decided nine of them on 2026-12-10 as D38 and dropped the tenth (an external memory benchmark, not needed). The sources are documented behaviour and author-reported results, not runtime conformance: every Optimax benefit and every host-conformance outcome below is unverified until its test passes, and the thresholds are proposed decision rules, not measurements.

| # | Type | Change | Sections |
|---|---|---|---|
| K1 | Adopt | Store requested, configured and observed effort separately, with source and version. Requested-only runs stay eligible for learning, so every host cell can learn in 0.8; where an observed host signal exists it takes precedence over the requested value. A model mismatch alone never implies `rewrite_conflict`; an override cause is recorded only when observed | 2.1, 3.2, 4.2, 4.3, 9.1 |
| K2 | Test first | Replace the unconditional `allow` in the rewrite recipe with a permission-preserving capability gate keyed by tested host version, surface, provider path, actual permission mode and managed state. Where a rewrite cannot keep the native approval decision, use native role defaults and report routing as audit-only, without downgrading unrelated verified gates. On Codex, probe the current bundle shape before relying on newer plugin declarations | 2.5, 4.1, 4.2, 4.7, 4.9, 9.1, 11.1 |
| K3 | Test first | An attempt-level reconciliation fixture: billed failed attempts, a different serving deployment on fallback, duplicate or replayed records, and separate cache read and write counters. Host-reported, list-price and provider-billed amounts stay distinct, an aggregate bill is never split into per-run charges, and provider-scoped quota is read-only with no new adapter or scheduler dependency in 0.8. Cost evidence is gated on observable completeness | 3.2, 4.3, 4.4, 9.1, 9.3 |
| K4 | Test first | One capped experiment after K1 to K3 pass on the target path: a cache tie-break at a new worker spawn, choosing among options already qualified at or above the v7 decision and floors, only where prefix reuse on that worker path is demonstrated. No mid-run change, router model call, new phase boundary or second router | 2.4, 4.1, 4.2, 9.3 |
| K5 | Adopt | Quarantine calibration from evaluation in development trials (user installs are unchanged): hold out whole repository families and later tasks, keep acceptance checks and blinded scores out of reach of any tuning, snapshot and isolate v7 state per experimental arm, and subtract tuning cost from any claimed saving. Required for any routing or memory benefit claim | 4.2, 4.3, 9.3 to 9.5 |
| K6 | Test first | Enforced parallel-writer admission needs verified isolation and termination on that host path. Reserve at spawn; confirm native worktree identity and base before a second writer's first write; release a lease only on confirmed termination or explicit reconciliation; indeterminate workers stay outstanding with a user reconciliation path. The kernel cleans up nothing and ships no lifecycle wrapper | 2.2, 4.2, 4.7, 9.1 |
| K7 | Test first | Two capped 0.8 trials: deterministic clipping of new kernel-owned payloads, with intact schema and diagnostic references and a compaction regression test with an already-retained kernel notice; and a trial of a code index or compaction proxy against native-only and the current setup, counting build, refresh and cache-rebuild cost. Either is dropped if native-only matches or wins | 2.4, 4.5, 9.1, 9.3 |
| K8 | Decided | Question 17: agentmemory keeps injecting facts automatically alongside host memory, accepting some duplication. No injection gate or new store in 0.8 | 4.5, 4.6 |
| K10 | Reject | Hosted memory scores are not evidence for the local memory implementation, and there is no external-memory integration track in 0.8 | 2.3, 4.6, 9.3 |

**Order.** K2 and K3 are pre-build capability probes. K1 and K5 are specification edits. K6 runs before any claim of enforced parallel writers. K4 and K7 are capped experiments, not entry gates for the rest of 0.8; a pilot can veto or fund a powered trial but cannot clear a quality non-inferiority claim. Pass criteria, controls and arms for each test are in the research file (project files, `kernel-research-freehand/`).

**Considered and rejected.** Direct adoption of per-step, verifier or hosted routers; an offline prompt optimizer loop; gateway or local usage reporters as billing or quota authority; a worktree lifecycle wrapper; an extra command-filter runtime; a mandatory inter-plugin dispatcher justified by shared stdin; a temporal memory store, automatic struggle trigger or evict-after-use; hosted-to-local score transfer. Task decomposition, width choice and merge or review sequencing are parked for the workflow-engine survey.

## 12. Decision references

Decisions D1 to D37 are recorded in this section. D1 to D12 were confirmed by the owner on 2026-12-02. D9 was amended by the owner on 2026-12-04, and D32 to D36 record the owner's policy v7 decisions of the same day. D13 and D14 were typed by the owner the same day and refined or revised on 2026-12-03 and 2026-12-04. D15 was decided on a decision card on 2026-12-02 and amended twice. D16 was made by the Orchestrator on Advisor advice and has not been put to the owner. D17 to D19 were decided by the owner on 2026-12-02 and are implemented in 0.7.1 and 0.7.4. D20, the host-first charter, was typed by the owner on 2026-12-02. D21 to D31 record the owner's cards of 2026-12-03 and 2026-12-04. D37 records the owner's value proposition of 2026-12-04. Tags: none means kernel, [W] workflow layer, [S] solution layer. A moved row is one line here and in full in [workflow-layer-backlog.md](workflow-layer-backlog.md).

| ID | Chosen option | Status |
|---|---|---|
| D1 | Claude Code and Codex for any work; Cowork and ChatGPT later via the same plugin format; control coding-first. The meter-for-all-work clause is withdrawn (D22) | Decided 2026-12-02; amended 2026-12-04 |
| D2 | **Withdrawn.** The one cost unit (QWC) is dropped; per-run attribution replaces it (D22) | Decided 2026-12-02; withdrawn 2026-12-04 |
| D3 | Teams git-native first (kernel: the shard ledger). The self-hosted sync server is designed, built later [S] | Decided 2026-12-02 |
| D4 | Plugin only: skills, hooks and generated native agent config; no separate CLI; skill commands backed by stdlib scripts; no daemon, proxy or UI | Decided 2026-12-02 |
| D5 [W] | Relocated: the Advisor pattern and its yield rule, amended by D23 | Relocated 2026-12-04 |
| D6 (K, W, S) | Kernel: the cross-provider dispatch transport is opt-in with confirmation, first-party only, automatic only if a project opts in, in 0.10. Suggesting it [W]; the headroom view [S] | Decided 2026-12-02. Reconfirmed under D20 on 2026-12-02 (decision card): Optimax keeps `/optimax:dispatch`. Split 2026-12-04 |
| D7 (K, W) | Kernel: a width cap and write leases enforced at spawn, set by a plan. The plan card with verdict, ownership and learned width is [W] (D24) | Decided 2026-12-02; split 2026-12-04 |
| D8 | No document tool; the stack stays at three; document context relies on Graphify's document mapping | Decided 2026-12-02 |
| D9 | Keep the five-run rule; cost and read-back data feed attribution and reports, not rung moves; tier floors and per-role agents kept. **Amended 2026-12-04 (owner decision):** cost may gate a down move as a tie-break (tokens per accepted run at least 10% lower on the target, counting input, output and cache-write tokens but not cache reads; only eligible runs inside the 30-day age cut-off of the triggering row count, and each rung needs at least 5 token-known eligible runs there, otherwise the down move proceeds without the cost check; a failed comparison holds as `no_cost_saving`). Cost never moves a rung up and never blocks an up move. The five-run window for up moves is kept; v7 adds the hard-failure and risk-dependent rules of D32 | Decided 2026-12-02; amended 2026-12-04 |
| D10 | Lead with routing in the kernel; the public tagline leads with the value proposition. The clause "the meter supports and proves it" is withdrawn; the A/B harness is the proof. The parallel-planning half of the headline moved to the plan pack [W]. Amended by D37: routing is the cost half of the value proposition, and the parallel-planning half is core value again, still placed in the plan pack. Tagline (2026-12-04): the public tagline is "Ultra-level planning and parallelization, without the Ultra cost", and "The right model for every step" is the subline, the how, because routing is how the cost is kept down | Decided 2026-12-02; amended 2026-12-04 |
| D11 [S] | Relocated: community priors export (opt-in, off by default, schema reserved; section 8.4) | Relocated 2026-12-04 |
| D12 | No public success bar and no public yield pledge; redundancy review and evidence-based tool curation are internal principles; success is reported without a numeric target | Decided 2026-12-02 |
| D13 (K, W) | Enforcement: agents cannot skip Optimax instructions. Hooks automate bookkeeping and hold only at a few choke points (spawn over the plan cap or with overlapping write paths, writes to control files, model-run off, Stop with unpushed shard bytes). Codex ships partial/audit. Only the managed tier is can't-skip. Refined 2026-12-03 (T9): Stop and SubagentStop block by default with at most 2 blocks per turn and then a ledgered failure, `audit` as the opt-out, the spawn hook returns `allow` with `updatedInput`, and a 0.8 plugin-delivery entry gate. Amended 2026-12-02 (decision card): a missing role or tier header defaults to the role floor; the commit trailer is dropped. Confirmed 2026-12-04 with additions: one hook dispatcher per event; the root-edit block is non-critical and opt-in [W]; the Stop gate for unassessed runs applies only while an Optimax run is open and accepts host review and advisor output [W] | Decided 2026-12-02 (typed); refined 2026-12-03; confirmed 2026-12-04 |
| D14 | Manifest, revised 2026-12-03 (typed by the owner): host manifests only (`.claude-plugin` and `.codex-plugin`); a build guard rejects a root `plugin.json`; CI checks every `SKILL.md` against the Agent Skills format. History: first a root `plugin.json` as canonical, then "alongside" with a skills-only artifact, then on 2026-12-03 Agent Plugins 1.0 was dropped entirely (no manifest, no CI probe, no skills-only artifact) | Decided 2026-12-02; revised 2026-12-03 |
| D15 [W] | Relocated: the root-write gate, now opt-in after a probe (amended 2026-12-03). Shell writes are recorded by the Stop fingerprint, which stays in the kernel | Relocated 2026-12-04 |
| D16 | Ledger concurrency: per-session shards with HLC `event_id`, `shard_seq` and a seal row; dedupe by `event_id`; conflicting natural keys quarantined; per-shard lock; sync stages only own shards and retries a rejected push 3 times; fold-time rung derivation with the five-run rule unchanged; legacy CSV frozen as genesis behind `min_version`; core in 0.8 | **Made by the Orchestrator on Advisor advice, not decided by the owner.** The owner can overturn it |
| D17 (K, W) | Fable ladder. Executor (kernel): Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High. The Advisor ladder and its context floors (Opus Medium > Fable Medium > Opus XHigh > Fable High; floors 0, 1, 2) are [W] data of the advisor pack. Each retired Claude track starts a fresh epoch at the mapped rung. The pinned track is superseded | Decided 2026-12-02. Implemented in 0.7.1 (policy v5) |
| D18 | Design Ladder: a separate Executor tier `design` for visual design work. Claude starts and floors at Opus 5.5 Medium, Codex at Sol High. Classification decided by decision card | Decided 2026-12-02. Implemented in 0.7.1 |
| D19 | `business_doc` merged into `design`. Codex floor drops from Sol XHigh to Sol High; policy v6 migrates tracks with reason `policy_migrated` and keeps a higher-earned rung | Decided 2026-12-02. Implemented in 0.7.4 (PR 39) |
| D20 | **Host-first charter.** Optimax does not do what the host already does. Every mechanism is enforce, guide or takeover; every takeover is registered and announced. Order: the user, managed policy, the host's permission system, project instructions, Optimax, host defaults. A silent default is preferred to a block, and a block gives one short reason and is bounded. Redundancy is reviewed every release. Amended 2026-12-02 (decision card, A12): LeanCTX functions that duplicate host built-ins (Read, Grep, Glob, WebFetch) are off by default until they clear the evidence bar that removed RTK | Decided 2026-12-02 (typed) |
| D21 | **Kernel scope.** Optimax is the minimal kernel for general AI work: process, context and memory, with per-run usage attribution. Work patterns go to a workflow layer of packs, and solutions are built on top of the workflow layer. Boundary confirmed as proposed. Kernel: model and effort scheduling, learning, spawn, isolation and limits, usage attribution, the enforcement mechanism, host fit and local-first, context and memory. Workflow: advisor and review ladder, test-first and completion policies, team and swarm modes, best-of-N. Solution: dashboards, usage views, SSO, gateways | Decided 2026-12-04 (owner card) |
| D22 | **No user-facing meter; per-run attribution from 0.8.** The unified meter (D2) is dropped: no report command, no dollar or quota view, no QWC, no calibration, no cost status-line segment. The kernel records per-run usage from 0.8, read from the host's own data, for measured savings, for catching false savings and as a possible later input to budget-aware scheduling | Decided 2026-12-04 (owner cards) |
| D23 [W] | **Optimax Advisor kept:** mandatory on Claude Code, own ladder, enforced at plan exit. Native advisor output satisfies the gate (`host_advisor`), so there is no second consultation. Amends D5 | Decided 2026-12-03 and 2026-12-04 |
| D24 [W] | **Plan card kept** alongside plan mode, adding verdict, width, ownership and rung per node without contradicting plan mode | Decided 2026-12-03 |
| D25 | **Word caps:** `SKILL.md` at most 1,500 words and each reference at most 2,000, checked in CI for the kernel and every pack | Decided 2026-12-03 |
| D26 | **Codex role files:** one consent with a backup, then silent recompiles | Decided 2026-12-03 |
| D27 | **Built-in `Explore` and `Plan` agents are left alone:** observed, never routed or learned | Decided 2026-12-04 |
| D28 | **`agent.spawn` mod hook in 0.8** in addition to PreToolUse, covering teammates and resumes | Decided 2026-12-04 |
| D29 | **agentmemory stays on everywhere,** alongside the host's auto memory | Decided 2026-12-04 |
| D30 | **Opt-in status-line snippet** showing Optimax state and the host's own rate-limit fields | Decided 2026-12-04 |
| D31 | **Competitor study scope:** screen only multi-job tools (about 108), list single-job tools in the Limits, compare on kernel capabilities only. Amended by D37: planning and parallelization are compared too, and the study counts all parallel-group and planning-before-work features | Decided 2026-12-03; amended 2026-12-04 |
| D32 | **Policy v7 learning rule** (section 4.2): rung selection with floors; the four-axis rubric and risk flags with a kernel-enforced floor table, any flag forcing risk 3; new exclusions (`unscored`, `self_assessed`, `receipt_unknown`, `non_capability_cause`, `off_cell_rung`); an immediate up move on a capability hard failure; the window up move unchanged; a down move needing 3, 4 or 5 straight 5s by risk, doubled per earlier revert and capped at 10; a 30-day age cut-off for down evidence; down-move probation with `down_reverted`; no automatic revert of up moves; the `not_tier_problem` flag; the token tie-break of D9 as amended; a report-only inversion check. Adopts survey items 1 to 10, 12, 13, 15 and 16 (item 1 as recording only, D33; 12, 13 and 15 as workflow, D36) | Decided 2026-12-04 (owner) |
| D33 | **Task class recorded now, one position per tier.** `task_class` is a closed set of at most eight, including `review` and `security`, used for never-down runs, the `not_tier_problem` flag and reports. Per-class positions come in a later release | Decided 2026-12-04 (owner) |
| D34 | **v7 adoption keeps rungs.** Every track keeps its rung and starts a fresh epoch (`policy_migrated`), as at v4 to v5; v6 rows replay under v6 and never feed a v7 window | Decided 2026-12-04 (owner) |
| D35 | **Slow path for never-down cells.** The Advisor role and protected runs (risk 3, a flag, class `review` or `security`) move down only after 10 consecutive eligible 5s, within every floor and the age cut-off | Decided 2026-12-04 (owner) |
| D36 [W] | **Routing packs.** Rung probes (survey item 12), mid-run escalation (13) and similar-task step-up (15) are workflow packs on the kernel's `step_request` hook. Observe-only mode (11) and assessor calibration (14) were considered and rejected | Decided 2026-12-04 (owner) |
| D37 (K, W) | **Value proposition: Ultra-level planning and parallelization without the Ultra cost.** Optimax lifts the host's normal mode to the planning and parallelization of the hosts' Ultra modes at materially lower cost or quota use; doing better than Ultra mode is a goal to be proven, not a claim. Scope call: planning before work and parallelization are core Optimax value and count in comparisons (amends D31). Their policy stays in first-party packs [W], the Advisor and the plan card, which become the first-priority packs. The kernel supplies the mechanisms: scheduler and learner, admission and the run table, context budgeting and memory (section 2.2). Review ladders, test-first policies and best-of-N stay ordinary workflow packs. The release evidence is an A/B against the host's normal and Ultra modes on the same tasks (section 9.3). Settled the same day: the public tagline, the internal release gates (quality bound -5 points, token ratio bound 0.90, better than Ultra only above 0), the A/B protocol, and the plan card in 0.8 so the first release can run the A/B. Amends D10 | Decided 2026-12-04 (owner) |
| D38 | **Kernel research deltas** (section 11.3): adopt K1 (requested effort stays learnable) and K5; test K2, K3, K4 (after K1 to K3), K6 and K7 (payload clipping plus an index or proxy trial) first; K8 keeps automatic memory injection; reject K10. The external memory benchmark is dropped. Closes questions 2 and 17 | Decided 2026-12-10 (owner, decision cards) |

**Placement summary.** Kernel: D1, D3 (ledger), D4, D6 (transport), D7 (cap and leases), D8, D9, D10, D12, D13 (mechanism), D14, D16, D17 (Executor ladder), D18 to D22, D25 to D35, D37 (mechanisms), D38. Workflow layer [W]: D5, D6 (suggestion), D7 (plan card), D13 (policy rules), D15, D17 (Advisor ladder), D23, D24, D36, D37 (planning and parallel-decomposition packs). Solution layer [S]: D3 (server), D6 (headroom view), D11. Withdrawn: D2.
