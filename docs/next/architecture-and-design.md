# Optimax architecture and design

**Status:** Design for the version after v0.7.0, 2026-12-02; revised 2026-12-03 (deep research folded in; D20 host-first audit). Decisions D1 to D20 are recorded: D1 to D15 and D17 confirmed 2026-12-02 (D17 on a decision card, implemented in 0.7.1 as policy v5), D18 typed by the owner with its Codex start chosen on a decision card (implemented in 0.7.1), D16 made by the Orchestrator. D13 is refined with the T9 findings of 2026-12-03. D14 was revised to 'alongside' on a decision card on 2026-12-02. D19 was decided by the owner on a decision card on 2026-12-02 and is implemented and released in v0.7.4 (PR 39) as policy v6. D20 (host-first charter) was typed by the owner on 2026-12-02. The design classification (D18) and the `business_doc` merge (D19) are both decided. The research is the deep research report (project files, 2026-12-03).

**Audience:** contributors implementing releases 0.8, 0.9, 0.10 and 1.0. **Maintainer:** [Ālo Labs](https://alolabs.dev). **Licence:** MIT.

## 1. Summary

Optimax is an exokernel for AI agents. The agent host (Claude Code or Codex) is the mechanism: it spawns subagents, picks models, compacts context, stores memory and writes logs. Optimax is the resource policy on top. It measures what the host did, learns what works on the user's own tasks, and compiles that knowledge into static artifacts the host already reads: agent definitions, a delegation brief, rules files and recommended settings. The host decides and executes. Optimax is never a runtime, proxy, daemon or user interface. It still never launches agents, but its hooks now act as the controller: they do the bookkeeping and gate the few steps that cannot be automated, so that an agent cannot skip Optimax instructions silently (D13, section 4.13). A hook may apply a compiled decision to one call and block a stop until a gate is met; it never starts agents, changes the session model or edits the conversation. Under D20, Optimax never does work the host already does; it steers the host through the host's own features, announces every responsibility it takes over (section 4.13, Takeovers), and enforces with hooks only outcomes that are critical.

This is an evolution of the current code. The event-sourced CSV ledger, activation and consent machinery, instruction audit, work-breakdown helper, context-stack installer and deterministic release build all stay. Optimax ships as a plugin only: skills, hooks and generated native agent configuration, with standard-library Python scripts behind its skill commands. There is no separate `optimax` command-line program (D4). Host manifests stay authoritative, the Agent Plugins 1.0 manifest ships only in a separate skills-only artifact, and enforcement hooks are written per host (D14, decided alongside on a decision card, section 4.14). The design adds:

1. A **compiler** that generates per-role agents for both hosts, with dry-run diff, revert and model read-back, and an **enforcement layer** (item 10) that applies the learned rung through the spawn hook, so that skipping routing is never silent. Together they are the headline of the next release (D10, D13). The internal theme is "routing you can't skip"; public copy says "routing that is never skipped silently" (an Orchestrator choice), because only managed policy is a true can't-skip tier and D12 rules out public pledges.
2. A **delegation brief** and an **accepted-outcome** definition: executable gates first, independent review second.
3. **Advisor yield** and **guards**: a read-only audit of settings that defeat routing, plus advisory budgets.
4. A **meter** that turns host logs into list-price dollars and quota-weighted cost (QWC) on both hosts, with no configuration and no writes. It runs alongside routing and shows what it saved.
5. A **ledger v2** (CSV schema 3) recording what actually ran, what it cost and whether the result was accepted, without reinterpreting history.
6. The existing five-run **learner**, kept (D9), with tier floors and per-role agents. Cost data feeds the meter and reports, not rung moves.
7. A **plan card** (task graph) and a shared **contract file** for parallel work: only independent parts with clear file ownership run in parallel, dependent work stays sequential (D7).
8. **Team sync** through git, with pooled priors for reporting and rules written into native files.
9. A **headroom view** with opt-in cross-host dispatch (D6) and an **overhead budget** enforced in CI.
10. An **enforcement layer** (D13): hooks that reserve runs, set the rung, record receipts and gate the choke points, with `strict | audit | off` modes, user-only off and an audit that reports a compliance rate and which enforcement layers are off (section 4.13). Managed-policy templates and a git and CI backstop follow in 0.9.
11. A **manifest policy** (D14, decided 2026-12-02): host manifests stay authoritative, a skills-only Agent Plugins 1.0 artifact ships in 0.9, and 0.8 adds a CI probe and a build guard (section 4.14).

Enforcement is stated honestly. Compliance is free, because hooks do the bookkeeping, and skipping is never silent, because anything that gets past the choke points is recorded and shown. The compliance rate that `/optimax:audit` reports is the product claim; only the managed tier is can't-skip.

Success is tracked, not promised (D12). Section 9.4 lists the measures reported from benchmarks and A/B tests, with no fixed numeric target and no public pledge. The host-first rule (D20, section 2.1) is an internal design rule, not a public pledge.

## 2. Design principles and constraints

### 2.1 Principles

1. **Measure, compile and gate; never run agents.** Optimax reads logs, writes small static files and Optimax state, and uses hooks as the controller: they reserve runs, set the rung per invocation, record receipts and block the few steps that cannot be automated. It never launches agents, switches the session model or intercepts traffic. A hook may apply a compiled decision to one call and may block a stop until a gate is met; it never starts agents, never changes the session model and never edits the conversation. Hooks write only Optimax state (section 4.13).
2. **Host first (D20).** Optimax never does what the host does. Each mechanism enforces (hook), guides (host-native channel) or takes over (registered and announced). It audits native features (`opusplan`, the native advisor, workflows) and yields when a native equivalent exists. Coding-agent techniques are adopted only where hosts commonly miss them, as guidance. This is an internal design rule, not a public commitment (D12).
3. **Evidence over folklore.** A routing decision needs an observed model, an observed cost and an accepted outcome.
4. **Consent before any write.** Reading is free. Writes outside Optimax's ledger and derived caches need a recorded yes, shown first as a diff. Consent is per user and never read from a repository file. Hooks write only Optimax state (ledger, run files, session state, heartbeat); this principle is unchanged.
5. **Stay thin.** Optimax's own footprint has a CI budget. A feature with zero or negative net savings is dropped.
6. **Compliance is free; skipping is never silent.** Anything that can be automated is done by a hook, so the model has nothing to skip. Anything that cannot be automated either blocks at a few choke points or is recorded and shown. Enforcement never blocks the user's own choices (model switches, the off switch) and never blocks small, cheap work that the brief tax makes delegation unprofitable for (D13). A block gives one line with the exact next step, and repeated blocks are bounded.

### 2.2 Exokernel mapping

| Resource | Mechanism (host) | Policy (Optimax) |
|---|---|---|
| Process | Subagents with `model` and `effort`, per-invocation overrides, Codex custom agents and `[agents]`, worktrees, concurrency caps, workflows, agent teams | Which role gets which rung (applied per invocation by the spawn hook and checked at stop), when not to delegate, the task graph and how wide, when to stop dispatching |
| Context | Compaction, deferred MCP tools, output limits, hook caps | Which context tools earn their cost, an audit of config that inflates context, a short brief |
| Memory | Claude auto memory, `CLAUDE.md`, `AGENTS.md`, `.claude/rules/`, Codex Memories | Scope for the cross-host memory tool, team rules written into files the host loads |
| Accounting | `/usage`, `/status`, OpenTelemetry, session logs | One normalized meter, cost per accepted task, Optimax's own overhead |

The plain-language tagline is: the right model for every step, and the right width for every task.

### 2.3 Constraints

| Constraint | Rule |
|---|---|
| Language | Pure Python standard library, 3.9 or later. `tomllib` exists from 3.11, so every TOML read or edit is guarded (as `stack_toml.py` already does) and degrades to printing a snippet. |
| Footprint | No daemon, proxy, gateway or UI. No network in the meter, compiler, learner or guards. Network is used only by the existing context-stack installer and git sync, both consented. |
| Hooks | Command hooks only; Codex runs only `command` and `mcp_tool` handlers. Hooks may write Optimax state (ledger events, run files, session state, heartbeat) and may run one read-only `git status --porcelain` in the Stop hook; nothing else spawns a subprocess or runs git. Hot-path gates use the standard library only and never replay the ledger. Output stays under the stricter host cap (sections 4.9 and 4.13). |
| Licence | MIT core. Only OSI-approved licences in the default stack and required dependencies. Avoid AGPL, PolyForm Non-Commercial, Elastic and Commons Clause. |
| Telemetry | None (section 8.3). |
| Packaging | One plugin for both hosts. **Decided (D14, 2026-12-02).** Host manifests stay authoritative (`.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`), and no root `plugin.json` ships in the main package. The Agent Plugins 1.0 manifest (https://agent-plugins.org) ships only in a separate skills-only artifact, `optimax-agent-plugins`, from 0.9. Portable skills are the core; host enforcement (hooks, agents) is written per host, because hooks are not portable in 1.0. The history of the canonical root plan is in section 4.14. Everything ships as skills, hooks and generated native agent config; there is no separate CLI. Cowork and ChatGPT follow later through the same format; control features stay coding-first until per-subagent model control is verified there (D1). |

### 2.4 Cache safety rules

At Opus 5.5 and Sonnet 5.5 prices a cache read costs 0.05 times base input and a 5-minute write 1.25 times, so one miss on a long prefix costs about 25 times a hit (derived from the vendor table). Optimax must never cause one:

1. Ship skills, agents and hooks, not tool definitions. Plugin skills, agents and hooks are appended after the conversation and are cache-safe. MCP servers are safe only when tool search defers them.
2. Keep the MCP tool set static for a session; declare context-stack servers at session start.
3. Never set `model:` in an Optimax skill or command. A different model for a skill is a model switch. A lint test enforces this.
4. Route through subagent definitions and per-invocation parameters, never `/model` or `/effort` in the main thread. A subagent has its own cache, so the main cache stays intact.
5. No timestamps or per-turn varying text in system prompts or tool descriptions. Dynamic state (contract, budget) arrives as messages.
6. Recommend `subagentPromptCacheTtl=1h` (or per-subagent `cacheTtl`) for long fan-outs, because subagent caches default to 5 minutes. A 1-hour write costs 2 times base input and pays back after two reads, so the advice is conditional.
7. Enforce with hooks, not permission deny rules. A deny rule removes a tool definition (a bare tool deny does; a path-scoped rule such as `Edit(model-perf/**)` is believed not to; verify), which breaks the cache when tool search is off and would also bind subagents. Plugins cannot ship permission rules (verify), so the hook stays the default and path-scoped rules go into the managed template. Hook text (deny reasons, `additionalContext`, `systemMessage`) arrives as appended messages, never as system-prompt edits, and `updatedInput` changes only the subagent's own prompt and cache. PreToolUse and PostToolUse `additionalContext` forced a measured 22k-token cache rewrite (claude-code #83913), so notices ride on SessionStart and on deny reasons only. No injection happens on every turn (section 4.13).
8. **What is cache-safe and what is not (deep research, 2026-12-03).** A per-call rewrite picks the subagent's model before its first request, so the main cache is untouched (reasoned from vendor documentation, not measured). Plugin hooks do not invalidate the cache (vendor documentation, verified). SessionStart and UserPromptSubmit context lands in the message layer: experiment E3 on Claude Code 2.1.326 read the same 27,010 cached tokens with and without the hook (local, partial, because the two runs shared a cache). Stop continuations append messages, and guards deny calls, never whole tools. What breaks the cache: `/model` or `/effort` in the main thread, tool-set changes, and plugin mods that set `breakPromptCache` or reroute with `turn.step`. A cache-stable layout lint and a cache-hit arm in the A/B harness check Optimax's own footprint (0.8; sections 4.9 and 9.3). That this layout saves money is a vendor statement only.

### 2.5 Support matrix

A data file (proposed: `skills/optimax/data/support-matrix.json`) lists tested host versions, per-capability floors and the latest version the canary checked. A version outside the window gives a warning, except in log adapters, which refuse unknown schemas (section 4.1). Known floors:

| Capability | Floor | Source |
|---|---|---|
| Per-invocation subagent effort | Claude Code 2.1.292 | `platforms.md` |
| Haiku 5.5 helper | Claude Code 2.1.293 | `platforms.md` |
| `agent_id`, `parent_agent_id` in OTel | Claude Code 2.1.310 | Claude Code docs |
| `Prompt cache (main)` in `/usage`; `prompt_cache` in status-line input | Claude Code 2.1.251 | Claude Code docs |
| Per-subagent `cacheTtl` | Claude Code 2.1.248 | Claude Code docs |
| `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` | Claude Code 2.1.257 | Claude Code docs |
| Codex subagents, hooks, plugins | Live-tested on CLI 0.172.0 | `INSTALL.md`, Codex docs |
| Agent Plugins 1.0 root `plugin.json` on Codex | Support added in 0.146.0 by commit ancestry, skills only. Tested on 0.172.0 with the loader probe (`plugin/read`; the live install was refused): skills load, hooks and MCP servers come back empty. Claude Code 2.1.326 ignores a root manifest (section 4.14) | Deep research report, T10; `docs/CODEX-ACCEPTANCE.md` |
| `Agent` PreToolUse rewrite of `model` and `effort`; matcher name `Agent` | Tested on Claude Code 2.1.326 and 2.1.334, from project-settings hooks, one run per condition. Auto mode needs `permissionDecision: "allow"`. Plugin delivery untested (0.8 entry gate) | Deep research report, T9 (E1, E1b, E9) |
| Stop and SubagentStop block continues the work | Tested on Claude Code 2.1.326, from project-settings hooks. Documented host cap: default 8 | Deep research report, T9 (E2) |
| Plugin-shipped deny and SessionStart hooks | Tested on Claude Code 2.1.326 with a plugin loaded from a directory | Deep research report, T9 (E5) |
| Hook input fields used by the gates (`agent_id`, `agent_type`, subagent transcript path, `stop_hook_active`) | Unverified on both hosts; pinned per host version once confirmed (section 11.1) | Claude Code and Codex hook docs |

### 2.6 Overhead budget

Optimax must pay for itself visibly. Today `SKILL.md` is about 3,700 words, `policy.md` about 4,800 and `calculator.md` about 6,500. Slimming them under a word budget with conformance tests is a 0.8 deliverable. With controller work moved into hooks, `SKILL.md` drops to roughly 1,000 words: reservation, `prepare`, receipts and checkpoint rules leave the model's instructions, and `calculator.md` becomes developer documentation that is never loaded. This is a compliance win as well as an overhead win, since fewer instructions means fewer to skip. The CI budget table is in section 9.6.

## 3. System overview

### 3.1 Layers

```
+---------------------------------------------------------------------+
| ORCHESTRATOR SESSION (the user's chosen model; never changed)       |
| reads: brief, rules, SessionStart context   does: plan, delegate,   |
|                                                   decide, accept    |
+------------------------------^--------------------------------------+
                               | brief, rung, width, guard findings,
                               | contract view, team rules
+------------------------------+--------------------------------------+
| OPTIMAX (skills + hooks + stdlib scripts behind skill commands)     |
|                                                                     |
|  Meter ---> Ledger v2 ---> Learner ---> Compiler / Router           |
|    ^          ^    ^                           |  (agents, TOML,    |
|    |          |    |                           |   brief, diff)     |
|    |     Gates + outcomes                      v                    |
|    |     (Review Ladder second)       Plan card + Contract file     |
|    |                                                                |
|  Guards (SessionStart audit, budget)                                |
|  ENFORCEMENT HOOKS: spawn router, root-write gate, receipts,        |
|    Stop gate, self-protection, user-only off (section 4.13)         |
|  Context stack manager      Team sync      Headroom + dispatch      |
+------------------------------^--------------------------------------+
                               | reads logs and OTel (read-only)
                               | writes compiled config (consented)
+------------------------------+--------------------------------------+
| AGENT HOST (mechanism)                                              |
| Claude Code: subagents, 34 hook events, OTel, JSONL, auto memory    |
| Codex:       subagents, ~14 hook events, rollout JSONL, [agents]    |
+---------------------------------------------------------------------+
```

**Enforcement hooks layer.** Command hooks between the Orchestrator and the host act as the controller (section 4.13). The Orchestrator keeps three jobs: naming the role and tier in one header line, writing the brief, and accepting or rejecting work on a reviewer run or a gate. Managed policy and a git and CI backstop sit outside Optimax (0.9).

### 3.2 Data flow

```
host logs / OTel --> Meter --> Ledger v2 --> Learner --> compiled config + brief --> host
       ^                          ^   ^                                                  |
       |                          |   +-- gate results, review scores, reverts           |
       +----------------- observed-model read-back <----------------------------------+
```

- **Closed loop with read-back.** The learner counts only runs whose observed model and cost the meter confirmed. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution and fallback chains cannot corrupt the ledger; they show up as mismatches the guards report.
- **Hooks as controller.** The data flow above is driven by hooks rather than by model-run steps: reservation, receipt and read-back happen as host events fire, so the ledger does not depend on the model remembering to write it. Where a host path never fires the hooks, the gap is detected and counted (section 4.13).

### 3.3 Starting point and deltas

The baseline is v0.7.0, assumed to reduce the context stack to Graphify, LeanCTX and agentmemory. The repository snapshot used for this design is 0.6.1 and still ships five tools, including RTK and Context Mode (Elastic-2.0). The reduction is a prerequisite, not part of this design.

| Area | Today (0.6.1) | Next version |
|---|---|---|
| Ledger | Event-sourced CSV, schema 2, eleven columns, JSON `data`, `model-perf/<user>-model-perf.csv` | Same file and layout; schema 3 adds projection columns and event types; schema 2 upgrades losslessly on the next mutation |
| Learning rule | Five-run average of 0 to 5 scores: up at 4.5 or less, down after five 5s | Same rule, kept (section 4.3). Ledger v2 adds cost and read-back fields that feed the meter and reports, not rung moves |
| Tracks | Per host, tier, exact model, effort, epoch; one Advisor track per host | Cells per host, role, task class and tier floor |
| Routing | The Orchestrator reads the skill and picks a rung each time | Generated per-role agents; the spawn hook sets the rung per invocation through `updatedInput`, so the model only names role and tier; built-in `Explore`, `Plan` and `general-purpose` are routed the same way, and a missing header gets a default tier, not a deny |
| Hooks | One read-only `SessionStart` hook, never writes, never runs git | An enforcement hook set (section 4.13) that writes only Optimax state; `Stop` may run one read-only `git status --porcelain` |
| Activation | `on` is a model-run step with recorded source; cloud and ephemeral sessions need extra steps | One step: the hook turns `on` itself when a standing default exists, and in cloud or ephemeral sessions infers the user and ledger path (section 5.2) |
| Enforcement | Instructions in `SKILL.md`; nothing stops a skipped step | Compliance is automated by hooks; blocking at a few choke points; audit of everything else (section 4.13) |
| Skill size | `SKILL.md` about 3,700 words with controller work in the model's instructions | About 1,000 words; controller work lives in hooks |
| Manifest | `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`, no root file | Host manifests stay authoritative (D14). A skills-only Agent Plugins 1.0 artifact in 0.9; in 0.8 a CI probe, the root-file build guard kept, and extra Codex manifest fields (section 4.14) |
| Parallelism | `parallel-execution.md` asks for a maximal ready set and continuous dispatch | A plan card with ownership and verdict; independent parts only, usually 3 to 5 workers; dependent work sequential (section 4.7) |
| Delegation | Every substantive phase needs a bounded Executor owner | Delegate when substantive, verifiable and context-light; brief says when not to |
| Team sync | Enabled only by a `.optimax/team.json` committed unchanged in `HEAD`; the model runs the sync steps | Turns on automatically for on sessions when `.optimax/team.json` is committed; `OPTIMAX_SYNC=0` opts out; the Stop gate checks the push (sections 4.2, 4.13) |
| Release | Deterministic allowlisted zip | Same; allowlist extended for the new hook, probe and skills-only artifact files; checksums and signature added |

## 4. Components

Every name below is proposed unless it already exists in the repository. Optimax is a plugin only (D4). Its commands are skill commands: `/optimax:<name>` in Claude Code and `$<name>` in Codex, for example `/optimax:meter` and `$meter`. Each is backed by standard-library Python scripts inside the plugin (proposed under `skills/optimax/scripts/`), which the skill runs as `python3 -I <path>`. The skill commands are: `meter`, `audit`, `compile`, `brief`, `plan`, `contract`, `gate`, `ledger`, `explain`, `team`, `headroom`, `dispatch`, `bench`, `direct` and `ci`. `off` and `direct` are user-only commands (section 4.13). They leave `performance.py` and `activation.py` in place. Whether a plugin can put a wrapper on `PATH` is unverified and not needed. There is no separate CLI and no standalone distribution; the meter ships inside the plugin and runs alongside routing.

### 4.1 Meter

**Responsibility.** Turn host logs into normalized, priced, attributed per-request records, and report cost with and without Optimax's own overhead. Read-only and zero-config.

**Inputs.**

- Claude Code OpenTelemetry where enabled (console and Prometheus exporters need no collector): `claude_code.cost.usage`, `claude_code.token.usage`, and `api_request` events with model, `cost_usd`, token splits including 5-minute and 1-hour cache creation, and attributes `query_source`, `agent.name`, `agent_id`, `parent_agent_id`, `skill.name`, `plugin.name`, `mcp_server.name`. Repository settings cannot set exporter variables, so OTel is a user-level choice.
- Claude Code transcripts at `~/.claude/projects/*/*.jsonl`, documented as internal and version specific. `cleanupPeriodDays` defaults to 30.
- Codex rollouts at `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` and `archived_sessions/`, with `token_count` and newer `token_usage_record` events. Forked rollouts replay parent history. Codex OTel keys exist but metric names are unverified.

**Outputs.** A terminal report (table and JSON), a status-line segment, and `observation` events for the ledger when routing is on. The default call writes nothing. `/optimax:audit` is the meter's compliance view: it joins transcripts and the ledger and prints the compliance rate (section 4.13).

**Modules** under `skills/optimax/scripts/meter/`:

| Module | Job |
|---|---|
| `record.py` | Normalized record: host, session, agent ids, role if known, model, speed tier, token splits, timestamps, source |
| `claude_otel.py`, `claude_jsonl.py`, `codex_rollout.py` | Adapters, version pinned; Codex adapter de-duplicates forks |
| `schemas/` | One signature file per supported host version |
| `pricing.py`, `data/pricing.json` | Dated price table, speed-tier and long-context rules |
| `qwc.py` | List cost, QWC, calibration |
| `attribute.py` | Attribution to subagent, skill, plugin, MCP server; counts unmatched rows |
| `report.py`, `statusline.py` | Output |

**Schema pinning, loud failure.** Each adapter declares the versions and record shapes it understands. An unknown shape is refused: the meter names the file, the first offending record, the detected host version and the nearest known signature, exits nonzero and reports no partial totals for that source. Extra optional fields are tolerated. Quiet partial parsing understates cost, so an error is the right failure. If a version is not in the log, the adapter uses `claude --version` or `codex --version` and says so.

**Codex fork de-duplication.** The marker a fork writes is not documented in the sources read (unverified). Before 0.8 ships, capture fork fixtures per Codex version, choose the key (a record identity if one exists, else a hash over the replayed prefix) and test it. Until then Codex totals carry a best-effort banner.

**Attribution.** OTel attributes directly. The transcript adapter uses whatever linkage its pinned schema exposes. Unattributable rows appear as `unattributed` with a count and cost share, never folded into the main thread. Attribution to a ledger cell goes through the `run_id` in the brief plus read-back (section 4.4).

**QWC.** Defined in section 6.4. The meter always reports list-price dollars. On subscriptions it shows a window percentage only after the user records a calibration point; before that the figure is a labelled estimate in dollars. Optimax never scrapes window percentages from the host, because reading `/usage` from a hook is unverified.

**Net savings.** Observed cost and Optimax overhead are metered (tokens attributed to `plugin.name = optimax`, its skills, hook output, briefs and assessment runs). The counterfactual is harder. The everyday meter shows an upper-bound estimate that re-prices delegated tokens at the Orchestrator's model and labels it as such, since cheaper models take more turns and fail more. Only the paired A/B (section 9.3) yields a measured saving.

**Local executor accounting (1.0, learn-from).** If a local rung is ever added, price it by total cost of ownership and rework, not by electricity per token. This is an accounting rule only; the local rung itself stays deferred. Measurer: independent, one developer, non-randomised, so a prior and not a result.

**Status line.** A status-line mode of the meter skill command (`/optimax:meter statusline`, proposed) prints one short string (session cost, cache-hit ratio, net-savings sign) for the user's own status-line command. Optimax does not take over `statusLine`. Claude Code passes `prompt_cache` and `current_usage` to status-line commands. Codex status-line integration is unverified.

**Failure behaviour.** Unknown schema: refuse and explain. Missing logs: list paths checked. Unknown model price: report tokens, mark cost unknown, name the model.

**Tests.** Fixtures per host version, golden totals, a forked-rollout double-count test, a mutated-schema refusal test, an attribution coverage bound, and a no-write test for the default call.

### 4.2 Ledger v2

**Responsibility.** Remain the single durable store, with the cost, read-back and width fields that the meter, reports and explain views need added.

**What stays.** Git binding, the ban on hand edits and on a second score store, and the 0.7 per-user file `PROJECTROOT/model-perf/<user>-model-perf.csv`, which is frozen as the genesis segment. Everything that concerned concurrent writers changes: new rows go to per-session shards instead of that file, the project-wide flock and atomic rewrite are replaced by a per-shard append lock, and `reconcile` ("main wins, replay ours") survives only to import the legacy tail. Section 4.15 is the design and the reasons. Git sync keeps its scope: per project, enabled by a committed `.optimax/team.json`, acting only in sessions that are on. It now needs no model-run step. When `team.json` is committed with sync on, the hooks turn sync on automatically for each on session (the personal opt-out `OPTIMAX_SYNC=0` still wins), and the publication notice is shown once at session start (a dogfooding lesson). A committed `team.json` still never turns activation on. When sync is on, the Stop gate blocks while any of the session's shards is ahead of its pushed-offset marker (sections 4.13 and 4.15), so a cloud session cannot end with unpushed rows.

**What changes.** `schema_version` moves from 2 to 3. Projection columns sit before `data` so the most inspected fields need no JSON parsing, as `tier` did in schema 2. New event types (added to `EVENT_TYPES`):

| Event | Written when | Key fields |
|---|---|---|
| `observation` | The meter has read back a delegated run | `run_id`, observed model and effort, tokens, list cost, QWC, cache-miss QWC, wall-clock, read-back status |
| `gate` | An executable gate ran | `run_id`, kind, result, duration, command digest |
| `outcome` | A run is finalized, and again if later reversed | `run_id`, accepted or rejected, signal sources |
| `width` | The plan card was issued and the run finished | Verdict, width, ownership result, actual width |
| `reservation` | The spawn hook reserved a run (`auto`), or SubagentStart found a spawn that bypassed it (`orphan`) | `run_id`, source, role, tier, rung, session enforcement level |
| `receipt` | SubagentStop read the finished run | `run_id`, observed model, report completeness |
| `direct`, `override`, `bypass` | A user-typed `/optimax:direct`, an explicit model from the orchestrator, a detected bypass | Reason class, counts; no command text |
| `hook_error`, `unassessed` | A hook failed open, or a finished run left Stop without an assessment. `unassessed` is also the ledgered enforcement failure when the Stop loop guard releases (no separate event type) | Hook, event, error class; `run_id` |

Section 6.1 lists the fields. Every row also carries the session enforcement level.

Learner state is not stored; it is derived by replay, as transitions and epochs are today.

**Migration.** The controller already reads schema 1 in memory and upgrades to schema 2 on the next real mutation, never on status. Schema 3 follows suit: a schema 2 file is read as is, and the next mutation rewrites it atomically with the new header and blank new cells. No row is edited, no attribution guessed, no historical assessment reinterpreted. The five-run rule and its history are unchanged, so earlier assessments keep counting as they do today; the new cells stay blank for them and feed only reports. `subagent-model-scores.csv` stays untouched.

**Mixed-version teams.** An older controller fails closed on a schema 3 header. Section 4.15 makes the `min_version` gate mandatory for the shard layout, so a 0.7 controller refuses to write once a repository has migrated. For synced repositories, `.optimax/team.json` gains an optional minimum-version field, and sync refuses to write the upgrade until readers meet it. The exact semantics need a decision before 0.9 (section 11).

**Community priors.** Export is built later (D11), but cell key, exact model, run counts, acceptance counts and QWC are already columns or fixed `data` fields, and `data` carries no free text (section 8.4).

**Failure behaviour.** A malformed row or column mismatch fails closed with the blocker, as today. `observation` events are idempotent per `run_id` and source; replaying a log adds nothing.

**Tests.** Extend `test_performance.py` (schema 2 to 3 upgrade, replay determinism, lossless round trip, hand-edit rejection) and `test_ledger_sync.py` (mixed-schema reconcile). The concurrency tests are listed in section 4.15.

### 4.3 Learner

**Responsibility.** Keep the existing five-run rule (D9) and choose each cell's next rung from independently assessed scores. Cost does not move rungs.

**Cell.** Host, role, task class and tier floor, plus the epoch lineage (section 6.2). Roles are six learner labels: explorer, implementer, reviewer, verifier, researcher, writer. Agent files are generated only for implementer, reviewer, verifier and advisor (section 4.4); the others map to the host's built-in agents. Task classes are a closed set of at most six to eight, with the Cowork taxonomy as the starting point for non-code work. The tier remains the floor: a cell starts on its floor rung and is never moved below it. Sparse cells are a known risk, so the default taxonomy derives tier from task class to keep the count in the tens per host.

**Window.** The last five eligible runs of the cell on its current rung and epoch. Eligibility follows today's policy, which requires a verified model. Each independently assessed run is scored 0 to 5.

**Rule.** Floors are never crossed. Every move starts a fresh window.

1. **Move up.** With five eligible runs, an average score of 4.5 or lower moves the cell up one rung.
2. **Move down.** Five straight 5s move the cell down one rung, never below the floor.
3. **Otherwise stay.**

Window order is the fold order of section 4.15: (`hlc`, `event_id`), not wall-clock timestamp and not a global sequence. Rung moves are derived at fold time, and an assessment whose run used a rung other than the derived current rung is excluded as `off_rung`, not dropped. The thresholds are exactly as above.

Rungs come from the existing ladders in `ladder.py`. An unavailable target selects the nearest supported higher rung and records a capability fallback, as today. A changed exact model version, policy lineage or unrecoverable attribution starts a fresh epoch; old results are kept but excluded.

**What the ledger adds.** Ledger v2 records list-price cost, QWC, cache-miss cost, assessment and rework cost, the observed model read back, role, task class, width and wall-clock. These feed the meter, reports and explain views. They do not feed rule 1 or 2.

**Pooled priors** (section 4.12) may seed visibility and reporting: teammates' ledgers for the same cell, the same host and role across task classes, and later community priors. `/optimax:explain` labels their source. Pooled priors never move a rung, never choose a starting rung and never lower a floor.

**Late signals.** A revert within N commits, or a user re-request, appends an `outcome` that reverses acceptance for reports. It does not change a recorded score or a rung move. A default of N equal to 10 is proposed and should be tuned on A/B data.

**Diagnostics.** `/optimax:explain [cell]` prints the window, the scores and average, the rule that last fired, per-run cost and read-back from the ledger, the pooled-prior source for reporting, and the share of runs in cells with at least five runs, with an alert below 50%.

**Advisor track.** The Advisor track keeps its current behavior.

**Failure behaviour.** The learner is a pure function of the replayed ledger, writing only through the controller. A ledger that fails validation produces the blocker and no recommendation.

**Conformance tests.** Golden sequences for each rule, floors, window resets, determinism (incremental equals full replay), and property tests that no sequence crosses a floor or moves two rungs at once. Two further tests: changing any cost, width or wall-clock field never changes a rung move, and pooled priors never change one.

#### Fable rungs (D17)

**Decided 2026-12-02 by the owner on a decision card. Implemented in 0.7.1 as policy `optimal-ultra-ladder-v5` (`POLICY_VERSION` in `skills/optimax/scripts/ladder.py` on this branch).** This supersedes the pinned-track recommendation that stood here before: no pinned track, cell or `pinned` value is built. v5 is no longer part of the 0.8 scope; the 0.8 work is to keep these documents in line with it.

**Ladders.** Above Opus 5.5 Medium, both Claude ladders now continue: Opus 5.5 Medium > Fable 5.2 Medium > Opus 5.5 XHigh > Fable 5.2 High.

- **Claude Executor:** Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High. Opus High is removed.
- **Claude Advisor:** Opus Medium > Fable Medium > Opus XHigh > Fable High. Opus High and Opus Max are removed.

**Floors.** Advisor context floors: Medium = 0 (Opus Medium), High = 1 (Fable Medium), Super High = 2 (Opus XHigh). Executor tier floors are unchanged by index: low 0, medium 2, high 3 (Sonnet High), business_doc 4 (Opus Medium).

**Policy v5, lineage and the removed-rung mapping.** Checked in `ladder.py` and `performance.py`. v5 keeps the Codex ladders as the frozen v4 objects, so Codex lineage stays `executor-v2` and `advisor-v3` with its epochs and windows intact. v5 replaces only the two Claude ladders, and their lineage becomes `executor-v5` and `advisor-v5`. Each retired Claude track starts a fresh epoch on the next prepare, with reason `policy_migrated`, at the mapped rung (`V4_TO_V5_STEPS`), raised to the tier or consultation floor and moved up if the rung is unavailable, never down. The migration is not a performance promotion and its window starts empty. A v4 Claude run assessed after adoption is excluded as `policy_changed`; a v4 Codex run stays eligible. A tier with no retired track, such as `design`, starts as `initial` at its floor. Versions before 0.7.1 cannot read a ledger that holds the v5 adoption row, so synced teams update together (`CHANGELOG.md`). This replaces the earlier statement here that lower step indices keep their lineage: the indices survive, the lineage does not.

| Track | v4 rung | v5 rung |
|---|---|---|
| Claude Executor | 0 to 4 (Haiku High to Opus Medium) | Same index |
| Claude Executor | 5 Opus High | 6 Opus XHigh |
| Claude Advisor | 0 Opus Medium | 0 Opus Medium |
| Claude Advisor | 1 Opus High | 2 Opus XHigh |
| Claude Advisor | 2 Opus XHigh | 2 Opus XHigh |
| Claude Advisor | 3 Opus Max | 3 Fable High |

The mapping moves up, to the rung nearest at or above the retired rung's quality. It settles the question that D17 left open.

**Cost.** Fable 5.2 lists at $8 input and $40 output per million tokens, against $4 and $20 for Opus 5.5: about twice the cost per token. Cache reads are $0.20 on both (section 6.4). These prices were read from the claude-api skill cache dated 2026-11-03 and must be re-checked before release (section 11). The five-run rule (D9) is unchanged, so a struggling cell can now climb to Fable automatically, without a person deciding each step. Cost still never moves a rung (D9). The 0.9 budget guard (section 4.9) is the planned cap on that spend.

**Verify item.** With the API advisor tool, a Fable executor accepts only Fable or Mythos advisors. Check how this applies to Claude Code's native advisor (D5), including whether the Opus rungs of the Advisor ladder can pair with a Fable executor. The rungs have shipped, and this check is still open.

**Open question for the learner: Haiku-floored tiers on large prompts.** The `low` and `medium` tiers floor on Haiku rungs (index 0 and 2 of the Claude Executor ladder), and Haiku 5.5 prices about five times higher above a 100,000-token prompt (section 6.4). Whether a large-prompt cell on those tiers should start one rung higher or accept the price is not decided here. The brief already marks Haiku rungs unsuitable for large expected prompts (section 4.4). See section 11.

#### Design Ladder (D18)

**Decided 2026-12-02 by the owner: he typed the requirement, and chose the Codex start on a decision card. Implemented in 0.7.1 in policy v5, together with D17 (the Fable rungs above).** Checked in `ladder.py`: `design` is accepted only from v5 (v1 to v4 reject it), its floor is index 4 on both platforms, its ladder is the suffix of the Executor ladder from that floor, and its performance track is separate from every other tier.

**Tier.** A separate Executor tier, `design`, for visual design work. It sits alongside `low`, `medium`, `high` and `business_doc`, and has its own score tracks under the same five-run rule (D9).

**Start and floor.** Claude starts and floors at Opus 5.5 Medium (index 4): Opus Medium > Fable 5.2 Medium > Opus 5.5 XHigh > Fable 5.2 High. Codex starts and floors at Sol High (index 4): Sol High > Sol XHigh > Sol Max. The start is also the floor, so the tier never moves below it.

| Tier | Claude start and floor | Claude progression from start | Codex start and floor | Codex progression from start |
|---|---|---|---|---|
| low | Haiku High (0) | Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High | Terra Low (0) | Terra Low > Terra Medium > Terra High > Sol Medium > Sol High > Sol XHigh > Sol Max |
| medium | Haiku Max (2) | Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High | Terra Medium (1) | Terra Medium > Terra High > Sol Medium > Sol High > Sol XHigh > Sol Max |
| high | Sonnet High (3) | Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High | Terra High (2) | Terra High > Sol Medium > Sol High > Sol XHigh > Sol Max |
| business_doc (retired by D19, policy v6, released in 0.7.4; see design) | Opus Medium (4) | Opus Medium > Fable Medium > Opus XHigh > Fable High | Sol XHigh (5) | Sol XHigh > Sol Max |
| design | Opus Medium (4) | Opus Medium > Fable Medium > Opus XHigh > Fable High | Sol High (4) | Sol High > Sol XHigh > Sol Max |

The index in brackets is the step index in the full ladder for that host. The full Claude Executor ladder is Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High. The full Codex ladder is Terra Low > Terra Medium > Terra High > Sol Medium > Sol High > Sol XHigh > Sol Max.

**Classification (decided 2026-12-02 by decision card).** Visual design work is UI, web pages, slides and deck visuals, images and illustrations, and design systems. It is not prose or code. Final business-document generation (PDF, Word, decks) is in the tier too (D19). The rule against relabelling work to get a preferred model applies, so a task is not moved into `design` to reach a higher rung. A new task class or a plan-card tag may be needed, and the task-class cap of six to eight needs a count check. Open item 21 (section 11).

**business_doc merged (D19, decided 2026-12-02 by decision card).** The `business_doc` Executor tier is retired. Final business-document generation (PDF, Word, decks) uses the `design` tier. Claude starts and floors at Opus Medium (index 4), as before. Codex starts at Sol High (index 4), down from Sol XHigh (index 5). Implemented and released in v0.7.4 (PR 39) as policy v6. Existing `business_doc` tracks migrate to `design` with a fresh epoch, reason `policy_migrated`. A track at its old floor drops to the design floor (Codex Sol XHigh to Sol High). A higher-earned rung is kept. An existing `design` track wins over a migrated one. v1 to v5 rows stay readable. Open item 22 (section 11).

### 4.4 Compiler and router

**Responsibility.** Turn cells and ladders into static host configuration. It writes generated files, never runtime state.

**Per-role agents, rung per invocation.** One agent per role, not per rung. A definition holds the role's instructions, tool allowlist and a default model and effort at the role floor. The learned rung travels with each delegation as per-invocation `model` and `effort`. Definitions change rarely, so diffs are small and caches stable. No agent is generated where a host built-in covers the role: explorer maps to `Explore`, planning to `Plan`, and researcher and writer to `general-purpose` with the role named in the header. Generated agents carry the report format, a `tools` allowlist, `maxTurns` per role (verify), and for the parallel implementer variant, `isolation: worktree`. A per-invocation `model` beats frontmatter, which beats `CLAUDE_CODE_SUBAGENT_MODEL`, which beats the parent model, and the subagent's own cache absorbs the change.

**The router is the spawn hook.** In the earlier design the router lived in the brief and the Orchestrator applied it. Now a `PreToolUse` hook on the subagent-spawn tool (matcher `Agent`, tested on Claude Code 2.1.326 and 2.1.334; `spawn_agent` on Codex, documentation only) reads the role from `subagent_type` (built-ins mapped) and the tier from a one-line header, defaulting to the role floor when the header is absent, runs `prepare` against a cached projection, sets only the per-invocation `model` and `effort` through `updatedInput`, never `prompt`. The model only names role and tier. This is D10 routing applied at the spawn call (section 4.13). On a rewritten call the hook returns `permissionDecision: "allow"` together with `updatedInput`, because a bare `updatedInput` is refused in auto mode (tested on 2.1.334). It adds no per-call context line (cache cost, section 4.13): the SessionStart block names the routing and PostToolUse read-back checks the result. It stays inert until routing consent is recorded.

**Claude Code output.** Agent files with `name`, `description`, `tools`, `model`, `effort` and optionally `experimental.cacheTtl`. Plugin-shipped agents ignore `hooks`, `mcpServers` and `permissionMode`, so guard rails never rely on agent frontmatter. They do honour `tools`, so the reviewer and advisor agents get read-only allowlists and their independence is structural. Generated agents are written for Claude Code and referenced from its own manifest (section 4.14). Whether generated files can live in the plugin directory (replaced on update) or must go to a user-level agents directory, and how scopes resolve name collisions, is unverified and is the first 0.8 task. The working assumption is a manifest-owned set of files with an `optimax-` prefix and an ownership marker in the user's agents directory. Settings such as `subagentPromptCacheTtl` are printed as recommendations, not written.

**Codex output.** One custom agent TOML per role in `~/.codex/agents/` or `.codex/agents/` with `name`, `description`, `developer_instructions` and optional `model` and `model_reasoning_effort`; the file wins over `[agents]` defaults. Custom agents cannot override sandbox, approvals, provider or MCP servers. An optional `[agents]` block sets `default_subagent_model`, `default_subagent_reasoning_effort` and `max_concurrent_threads_per_session` (the width cap), edited with the existing round-trip-checked TOML editor; on Python below 3.11 the compiler prints the snippet. Codex skills have no per-skill model or effort, so all Codex routing runs through agents and per-request parameters.

**Cautions built in.** The built-in `Explore` agent already runs on Haiku (verify per version): Haiku 5.5 prices about five times higher above a 100,000-token prompt, so the router raises it above Haiku when the expected prompt exceeds 100,000 tokens. When agent teams are on, named subagents launch as teammates, so the compiler warns first. The spawn hook does not cover forks, teammates and resumes, and `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` and `CLAUDE_CODE_EFFORT_LEVEL` outrank it (section 4.13).

**Dry run, apply, revert.**

| Command | Behavior |
|---|---|
| `/optimax:compile` | Dry run by default. Prints a unified diff of every file it would create or change and lists recommended-only settings. |
| `/optimax:compile --apply` | Needs a recorded consent for the listed files. Writes with backup, re-parses the result, restores on failure, records the manifest (section 6.5). |
| `/optimax:compile --revert` | Removes files whose hash still matches the manifest, restores backups, leaves user-edited files alone and reports them. Step one of uninstall. |

This reuses the context-stack installer's pattern: plan, consent, backed-up structural edits, verify.

**Model read-back (mandatory).** After each delegated run the model that actually served it is read back, first from the `PostToolUse` hook on `Agent` (`resolvedModel` and the rewritten `tool_input`), with the meter's OTel (`model` and `agent_id`) or transcript read as the fallback, and written to the `observation`. The SubagentStop hook records the observed model as the run's `receipt`, and the meter cross-checks it. A row counts toward learning only when read-back is confirmed. Causes of mismatch include `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution, fallback chains and safety fallback. Where logs do not record the effective effort, the observation carries `effort_source: requested`; whether those rows are eligible is open, because today's policy excludes unverifiable effort. The subagent's own hook events carry `effort.level`, a second effort signal that bears on this question; it is the harness's report, not the API request.

**Failure behaviour.** Unsupported host version: refuse and name the missing capability. Name collision with a user's agent: do not overwrite, print the conflict. Partial failure: restore backups, leave the manifest unchanged.

**Tests.** Golden files per host, diff output, revert idempotence, edited-file protection, TOML round trip with unknown keys, the no-`model:` lint, and a mismatch test.

### 4.5 Delegation brief

**Responsibility.** The cheapest high-value lever: one independent study attributes about 60% of its saving to the delegation instruction. A short, bounded, checkable brief, plus rules for when not to delegate.

**Template** (proposed `skills/optimax/references/brief.md`, rendered by the brief skill command). The model writes the brief body and a one-line header, `optimax: tier=<tier> class=<class>`. The spawn hook fills the `run_id` and the rung, so those two rows are not model work. The host's own Agent tool guidance already covers goal, context and stopping; this template adds only what Optimax needs:

| Field | Content |
|---|---|
| `run_id` | Ties the run to a cell; added by the spawn hook |
| Role and rung | Agent from `subagent_type`; per-invocation model and effort set by the spawn hook |
| Owned paths | What the worker may write; everything else is read-only |
| `owns=` | Paths the worker may write; parsed by the spawn hook |
| `assesses=` | Reviewers only: the `run_id` being assessed; defaults to the latest awaiting run |
| Acceptance check | A command or observable condition, executable where possible |
| Contract and budget | Contract path if any; remaining advisory budget |

**When not to delegate.** These thresholds are policy parameters learned from meter data and applied by the small-edit allowance (section 4.13); the host's Agent tool already carries its own when-not-to-use guidance, so Optimax adds no prose. Independent measurements put the brief tax at roughly 2.6 to 6 times on small tasks.

**Additions from the deep research.** The generated implementer carries one line from the research: do not write new tests unless the brief or the project's instructions ask (independent study arXiv 2602.07900: raw tokens, one scaffold; no billed-cost result). The scout handoff and the self-check line were dropped under D20, because the host's `Explore` agent and default test runs already do them.

**Tests.** Rendering per role, a word-budget test, and a check that every field the learner needs is present.

### 4.6 Accepted outcome and gates

**Accepted outcome.** A run is accepted when the executable gate passed where one exists, the assessment score is 4 or higher, there is no revert within N commits, and the user has not re-requested it. The first condition is primary; the last two arrive late and can reverse acceptance.

- **Executable first.** A PostToolUse hook on Bash records the result of any command declared in `.optimax/gates.json` (verify the exit-status field); `/optimax:gate record` remains a fallback. Optimax never runs project commands itself.
- **Review Ladder second.** Where no executable gate exists, or as a second opinion, the existing Review Ladder reviews independently. Its report-only reviews stay excluded from adaptive learning unless matched to a reservation, as today. A host-native review (`/review`, `/security-review`, Codex `/review`) that ran in a separate context counts as the independent assessment; Optimax does not add a second review (verify how it is visible to hooks).
- **Assessment cost is priced.** The meter attributes assessor runs and reports include their QWC.
- **Hook-recorded assessment.** A reviewer's structured score line is parsed by the SubagentStop hook and recorded automatically. The Stop gate (section 4.13) accepts an assessment only if it cites a reviewer `run_id` or a gate record. A score the root model gives itself is stored as `self` and is ineligible for learning.
- **Sampling.** Once a cell is stable, LLM assessments are sampled (for example one run in three). Executable gates never are. An unsampled run is accepted on gate and signals alone, and the Stop gate does not wait on it.
- **Grader and gate agreement.** For runs with both, record whether they agree. Below about 85% the grader is distrusted: its score can no longer overturn a gate result, and the cell assesses every run. Cells without a gate cannot measure agreement and are labelled lower confidence.

**Failure behaviour.** A missing gate record on a gated class is an incomplete run, not an accepted one.

**Tests.** The acceptance matrix, agreement computation, sampling determinism, and late reversal changing replay.

### 4.7 Plan card and contract file

**Responsibility.** Take the host's own plan (plan mode, the task list, `/batch`, workflows; Codex `update_plan`) and decide which parts can safely run in parallel, how wide, with what write ownership and at what rung. The host decomposes; Optimax does not write a second plan (takeover T2, section 4.13). The plan card is a planning artifact. The host still executes, through Claude subagents, `/batch` or workflows on Claude Code and subagents on Codex. Optimax does not run or schedule the agents itself.

**Evidence.** Anthropic reports about 4 times chat tokens for agents, 15 times for multi-agent research and about 7 times for agent teams in plan mode. A 180-configuration study found coordinated gains near 81% on a parallelizable task and losses of 39% to 70% on sequential ones. CooperBench found two cooperating agents succeeded about 30% less often than one doing both tasks. Read-heavy fan-out and strictly partitioned writes are the practical wins.

**Deep research additions.** Starting widths use the vendor multiples (about 4 times chat for an agent, 15 times for multi-agent research) as priors; read-only research nodes own non-overlapping questions as write nodes own paths; a `parallel` verdict with write nodes requires the shared interfaces as the contract's first entries. None is a proven saving.

**Plan card.** Nodes, dependencies, file ownership, verdict, width and a rung per node.

| Output | Rule |
|---|---|
| Verdict | `parallel`, `partial` or `sequential`, from the work breakdown |
| Width | Parallelize only independent parts with clear file ownership, usually 3 to 5 workers, never above the host cap. Sequential and dependent work stays sequential. Learned per task type. Enforced by the spawn hook (live writers ≤ width) |
| Ownership check | Write sets disjoint by path (the existing `work_breakdown.py` already checks paths and shared resources) and, where Graphify's graph is available, by symbol and import. Without a graph, nodes whose paths overlap or are unproven run sequentially |
| Isolation | Parallel writes use worktrees (`isolation: worktree` on Claude Code; worktree flows on Codex). The spawn hook selects the worktree variant for the second concurrent writer |
| Rung per node | The role's current rung from the learner |

The plan card is rendered as compact text in the brief and saved in the run directory (proposed `plan.json`). The width reaches the host as constraints: a brief line, `max_concurrent_threads_per_session` on Codex, a note in the agent instructions. Host limits (at least 20 concurrent subagents on Claude Code by default) are not the binding constraint; the plan's five-hour and weekly allowance is.

**Learning width.** Each run group records actual width, wall-clock and QWC. Optimax learns the best width per task type from these records. 0.9 ships the plan card with starting widths from the evidence and recording; 0.10 specifies the learned per-type rule after the public benchmark supplies thresholds.

**Contract file.** Per run, append-only, injected into each worker's brief and refreshed as workers finish. One experiment found a single "what changed" message resolved 82% of interference (independent preprint).

| Property | Design |
|---|---|
| Location | `PROJECTROOT/.git/optimax/runs/<run_id>/contract.jsonl` in a git checkout (git never transmits it), else `.optimax/runs/<run_id>/` (gitignored) |
| Format | JSON Lines (section 6.3); first entry is the ownership map, followed by the shared interfaces written before the fan-out (0.8) |
| Rendering | Newest entries as compact text under a size bound (proposed 1,500 tokens, below Codex's hook cap); overflow reduced to pointers |
| Injection | Claude Code: a `SubagentStart` hook adds the view as `additionalContext`. Codex: the Orchestrator embeds `/optimax:contract show` (`$contract show`) in the brief, because `additionalContext` on Codex `SubagentStart` is unverified. When agent teams are on, the contract yields to the team mailbox and task list |
| Refresh | A `SubagentStop` or `TaskCompleted` hook appends the worker's contract delta. Whether hook input carries the worker's final message is unverified, so the fallback is `/optimax:contract add` run by the Orchestrator when it accepts a result. Codex has `SubagentStop` with the same caveat |
| Lifecycle | The first spawn carrying a plan id opens the run directory; Stop closes open plans and writes `width`. `/optimax:plan start` and `end` stay as manual forms. Kept until the user deletes it; read by nothing outside the run |

The contract hooks write only inside an existing run directory, only in an on session, and never run git. They are kept as designed. They are no longer the only hooks that write: the enforcement hooks also write Optimax state (section 4.13). Tests assert that the SessionStart hook writes only session state and a heartbeat, and still runs no git and no subprocess.

**Failure behaviour.** A hook that cannot write exits 0 and reports via `systemMessage`; failing a worker over bookkeeping is worse. If the ownership check cannot run, the affected nodes run sequentially.

**Tests.** Plan card fixtures (dependency chains, independent parts, overlapping ownership), ownership overlap fixtures, verdict tables, contract append and render (ordering, size bound), hook tests with synthetic inputs.

### 4.8 Advisor yield

Claude Code's native `advisor` tool (experimental: `/advisor`, `advisorModel`, `--advisor`) lets the main model consult a stronger one. It is Anthropic-API-only, rank-checked, and toggling it keeps the cache. A second Optimax consultation would bill advisor tokens twice (D5).

- **Detect** `advisorModel` in user, project and managed settings during the audit. A mid-session `/advisor` toggle or `--advisor` flag is invisible to settings, so detection is best effort and says so.
- **Yield.** If set, the Optimax skill omits its mandatory consultation, records that it yielded, and the meter reports advisor cost where attribution allows (unverified).
- **Recommend** setting it if absent. No settings write without consent.
- **Gate.** The advisor gate (section 4.13) counts native advisor yield as a consultation. Whether a native `advisor` call is visible to any hook or to the transcript is unverified (section 11.1), so until it is, yield is detected from the setting and the gate records that it relied on the setting.
- **Codex.** No native advisor was found (unverified negative). Optimax keeps its Advisor pattern: a custom agent TOML on a stronger model, following the existing Advisor ladder.

### 4.9 Guards

**SessionStart audit (read-only).** The existing hook keeps its narrow privilege (no subprocess, no git); its content grows, and it may now write session state and a heartbeat (section 4.13). It reports a short fixed list:

| Finding | Why |
|---|---|
| `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` | Overrides every subagent `model` |
| `CLAUDE_CODE_SUBAGENT_MODEL` | Changes the default for subagents |
| `availableModels` allowlist | Substitutes a permitted model |
| Fallback model chains | A model changes silently |
| Agent teams flag | Named subagents become teammates |
| Skills or commands that set `model:` | Model switch and cache miss (lint) |
| MCP servers with tool search off | Tool definitions in the cached layer |
| `opusplan` | Each plan toggle is a model switch |
| `advisorModel` present | Triggers advisor yield |
| Auto memory on with agentmemory enabled | Duplicate recall and injection |
| `CLAUDE_CODE_EFFORT_LEVEL` | Can override a helper's effort |
| `disableAllHooks`, `--bare`, `--safe-mode` | Remove every non-managed hook; routing and gates are off |
| `allowManagedHooksOnly` state | Shows whether a managed policy pins the hook set |
| Codex hook trust state | Untrusted hooks are skipped silently, and a changed hook needs a new review |

The location of every managed setting, and whether the hook process sees the host environment (assumed), must be verified.

**Output budget.** Claude Code caps hook `additionalContext`, `systemMessage` and stdout at 10,000 characters. Codex saves hook output above about 2,500 tokens to disk with a preview. Optimax targets the Codex cap on both hosts: a handful of short lines. The SessionStart state block stays under about 1,500 characters, deny reasons under 300 characters and `systemMessage` to one line. The existing `compact` matcher re-runs the hook after compaction, so the state and takeover block return; findings are shown once per session or when they change.

**PreModelSwitch warn once (dropped).** The host's own `/model` already confirms a switch while the cache is warm (2.1.238 and later; vendor documentation), so a plugin warning would duplicate it (D20, control-plugin study).

**Advisory budget.** Users may set a QWC budget (session and daily, proposed in `~/.optimax/config.json`). The brief skill command shows what remains, suggests a lower rung when little is left and tells the Orchestrator to stop dispatching when it is spent. The hard stop is on by default in strict mode: the same `PreToolUse` spawn hook that routes blocks new spawns with exit 2 once the budget is spent, and reviewers and advisors are always exempt so a run can still be assessed (section 4.13; matcher `Agent` on Claude Code, tested, and `spawn_agent` on Codex, documentation only). It applies only when the user has set a budget. No guard can downshift the main session. Per-role `maxTurns` in the generated agents is the native turn cap; Optimax adds no early-stop predictor.

**Failure behaviour.** A guard that cannot read a source says so in one line and continues.

**Tests.** A fixture per finding, an output-size test against the Codex cap, a purity test (no subprocess import on the SessionStart path), and hook latency inside the budget.

### 4.10 Context stack manager

The existing `context-stack` skill and `stack.py` stay. v0.7.0 narrows the stack to three OSI tools: Graphify (graph and structure), LeanCTX (reads, AST, sandbox, search, fetch) and agentmemory (memory). Under D20, LeanCTX functions that duplicate host built-ins (Read, Grep, Glob, WebFetch) are off by default until they clear the same pre-registered evidence bar that removed shell compression.

- **Evidence review (D12).** Tools are curated on evidence. Each is reviewed in the A/B harness, including the cache-hit arm, and stays in the default stack while billed cost per accepted task supports it. Self-reported savings from tool authors are not evidence.
- **Memory scope.** agentmemory covers cross-host, cross-machine and team memory. The audit flags overlap where Claude auto memory is on, and the tool is off by default there. On Codex, tool-assisted chats are excluded from Memories by default, which is the gap agentmemory fills. Rules belong in `AGENTS.md` or `CLAUDE.md`.
- **Static tool set** (section 2.4).
- **Documents (D8).** There is no document tool, and the stack stays at three. Document context relies on Graphify's document mapping. Graphify calls an LLM to index documents, so indexing costs tokens and sends document content to the model provider. The existing disclosure stays.
- **Reporting.** The meter attributes cost to `mcp_server.name`, so each tool's billed-cost view comes from the same data.

**Tests.** Existing `test_stack_*` suites, plus the three-tool manifest and a lint against mid-session tool-set changes.

### 4.11 Cross-host headroom and dispatch

Neither vendor publishes subscription limits in tokens, so headroom is measured locally. `/optimax:headroom` (`$headroom`) divides metered QWC over the trailing five hours and week by each host's calibration denominator, labelled an estimate until calibrated. It cannot see other devices or other surfaces that share the allowance (chat, Cowork, cloud tasks).

**Opt-in dispatch (D6).** When one plan's limits run low, Optimax suggests handing bounded tasks to the other host's own first-party CLI or plugin, for example "Claude window about 85%, Codex about 20%: consider handing this bounded task to Codex". `/optimax:dispatch` (`$dispatch`) sends the task on the user's yes, with the task written as a brief (goal, owned paths, acceptance check, report format). Dispatch is automatic only if a project opts in. That setting is per user and per project, recorded like other consent, and never read from a repository file. The result returns as a report, passes through the usual gate and is recorded in the ledger under the host that ran it.

Transports are first-party only: `codex exec`, OpenAI's `codex-plugin-cc` (`/codex:rescue` from Claude Code), and `claude -p` only after Anthropic's terms are verified. Until then Codex to Claude dispatch stays off. Anthropic's terms bar using Free, Pro or Max OAuth tokens in other products, so Optimax never proxies subscription credentials. Dispatch arrives in 0.10 together with the headroom view.

**Failure behaviour.** If the other host's tool is missing or its terms are unverified, Optimax says so and does not dispatch.

**Tests.** Advice thresholds from fixtures, no dispatch without a recorded yes, project opt-in read only from per-user consent, and a check that no credential file is read or forwarded.

### 4.12 Team

**Responsibility.** Let a team learn together without a server, and put results where the host already looks.

- **Aggregation.** Each session writes its own append-only shard under `model-perf/<user>/<yyyy-mm>/`, so two sessions or machines never touch the same file and git merges the union of shards without conflict (section 4.15). The 0.7 layout does not have this property: it keeps one file per user, and two appended tails of that file conflict (`calculator.md:88` says so). `/optimax:team aggregate` folds every committed shard and segment in (`hlc`, `event_id`) order and computes per-cell statistics on demand. Nothing new is stored, so there is no second store.
- **Decision rules.** `/optimax:team publish --dry-run` renders short rules into `.claude/rules/optimax-*.md` and a marked `AGENTS.md` section. Each carries provenance (generating version, run count, period, contributor count) and an expiry date, because stale shared notes can do more harm than none. Rules change only through pull requests. Content is aggregate with no user identifiers.
- **Sync.** Ledger sync turns on automatically in on sessions when `.optimax/team.json` is committed, with no model-run step, and the Stop gate holds the session open until the ledger is pushed (sections 4.2 and 4.13).
- **Privacy.** Only derived facts are shared: task class, model, effort, outcome, cost bucket; never transcripts. The existing publication notice stays, since a synced ledger already publishes user IDs, session IDs, model IDs and scores in git history.
- **No admin report** until requested; hosts already provide spend consoles. A host-neutral JSON summary can come later. A self-hosted sync server is designed later, outside this build scope (D3).

**Failure behaviour.** Unsupported-schema ledgers are skipped with a count. A cell below the minimum run count contributes no prior.

**Tests.** Aggregation determinism, rule rendering with provenance and expiry, no re-emission of expired rules, and no user identifier in published files.

### 4.13 Enforcement

**Responsibility.** Make skipping Optimax instructions neither necessary nor silent (D13). The owner's brief was "design the next version so that agents can't skip Optimax instructions, using every mechanism there is." The design meets it in two parts:

- **Compliance is free.** Hooks do the bookkeeping, so there is nothing for the model to skip.
- **Skipping is never silent.** The few remaining choke points block, and anything that still gets past them is recorded and shown.

The compliance rate reported by `/optimax:audit` is the honest product claim. The design is not a guarantee that nothing can bypass Optimax.

**What enforcement cannot guarantee.** A model can still change files through Bash (`python -c`, codegen, `make`), through MCP write tools (including LeanCTX) or through native paths that never pass the spawn tool (workflows, `/batch`, teams). Users can disable hooks or plugins. Codex hooks need trust and do not run in cloud orchestration. The only true can't-skip tier is managed or organisation settings, which is admin consent and not a repository file (below). The deep research confirms it: anyone who controls their own settings can switch hooks off, so plugin-shipped hooks make skipping hard and visible, not impossible.

**Two things enforcement must not do.**

1. **Block every root edit.** The product's job is to spend less per accepted result. The brief tax runs about 2.6 to 6 times on small tasks, and section 4.5 already says when not to delegate. Those exceptions are encoded as deterministic rules inside the hooks, not removed.
2. **Block the user's own choices.** Model switches and the off switch stay unblocked, and a committed file never turns activation or enforcement on. Consent rules are unchanged.

#### Division of labour

**Done by hooks automatically. The model does none of this:**

- turning activation on (when a standing default exists),
- ledger reservation: `prepare`, the rung and the `run_id`,
- setting the per-invocation model and effort,
- receipts: the observed model, read from the subagent transcript,
- contract injection and refresh,
- recording gate results from declared gate commands (PostToolUse Bash),
- opening and closing plan runs,
- user-visible messages on state changes only,
- the status line,
- heartbeat and audit events.

**Left to the model:**

- choosing the role and tier, as one header line in the spawn prompt,
- writing the brief,
- accepting or rejecting work, with the score coming from a reviewer run or a gate.

**Blocked, and only at these points:**

1. a parallel spawn over the plan width, or with write paths overlapping a live writer. A missing role or tier header does not block: it defaults to the role floor,
2. a root mutation above the small-edit allowance (Edit, Write, MultiEdit and NotebookEdit; Bash is audited through the Stop working-tree fingerprint, see the bypass table),
3. a high-tier plan or executor spawn with no Advisor consultation recorded in the current phase (native advisor yield counts as consulted, D5),
4. Stop while there are unassessed finished runs, or ledger rows not yet pushed when sync is on,
5. writes to Optimax or host control files,
6. a model-invoked `off`.

#### Takeovers (D20)

One registry (`skills/optimax/data/takeovers.json`) lists every responsibility Optimax takes over, with what the host must not do, a one-line notice (100 characters or fewer), the conflict rule and the enforcing hook. It is the only source for the SessionStart "Optimax owns:" block (600 characters at most, static for the session, re-emitted only on `compact` and when the state changes), the notice carried on a deny reason (never on per-call `additionalContext`, section 2.4), and this table. A CI test fails if a hook denies or rewrites for a reason id that is not in the registry.

| id | Optimax owns | Host must not | Enforced by |
|---|---|---|---|
| T1 rung | Model and effort of every subagent spawn | Set `model` or `effort` on Agent calls unless the user asked | PreToolUse `Agent` |
| T2 width | Verdict, width, write ownership and worktrees for parallel writers | Spawn writers beyond the width, with overlapping paths, or outside a worktree; the host still decomposes | PreToolUse `Agent` and subagent writes |
| T3 root writes | Edits by the main thread above the allowance | Make large root edits; delegate, or the user types `/optimax:direct` | PreToolUse write gate |
| T4 advisor | The consultation before a high-tier spawn | Skip it, or run a second one when the native advisor is set | PreToolUse `Agent` |
| T5 assessment | Scores, receipts and ledger rows | Self-score, edit the ledger, or add a second review on top of a qualifying host review | SubagentStop, Stop, self-protection |
| T6 contract | The shared-state file for parallel workers (non-team runs) | Keep a parallel ad hoc notes file | SubagentStart |

Conflict order, highest first: the user; managed policy; the host's permission system; the project's instructions (CLAUDE.md, AGENTS.md, rules); Optimax; the host's defaults. Optimax never answers a permission prompt. When the project's instructions contradict a takeover, the project wins and the hook records `override: project`.

Optimax yields when the native advisor is set (T4), when agent teams are on (T6 yields to the mailbox), during a host `/batch` or workflow run (T2 checks only width and isolation) and when an override environment variable is present (T1 is declared not enforceable). It also yields when another plugin rewrites the same call: read-back records `rewrite_conflict` and the run is excluded from learning. T1 is partial for teammates (they ignore `effort`), and workflow `agent()` calls and Codex v2 spawns (namespaced, so the matcher misses them) are declared audited, not enforced.

#### Hook set per host

"Verify" marks items that need a check against primary documents before building; section 11.1 lists them.

| Mechanism | Claude Code | Codex |
|---|---|---|
| **SessionStart** | Writes session state `on` itself when a standing default exists, so the model takes no step. It may write session state and a heartbeat but still runs no git and no subprocess. Injects one short state block (about 1,500 characters at most). Matcher `startup\|resume\|clear\|compact` re-injects after compaction, only when the state changed, and skips `SessionStart(compact)` firings caused by a subagent's compaction (claude-code #91910). This block is the one carrier of the takeover notices, including the T1 line that Optimax sets the subagent model from proven rungs. | Same command hook. Works only after the user trusts it, and an update, or a change to any bundled script, changes the content hash and re-prompts. A thin launcher does not preserve trust, and reordering hooks or symlinking plugin files also breaks it, so hook order is frozen and new hooks go last (codex #58011, #61741). Org path: managed or `requirements.toml` hooks, which skip trust review (verify). |
| **UserPromptSubmit** | The only authentic user channel. Records typed `/optimax:off`, `/optimax:on`, `/optimax:direct` and explicit user model instructions as one-turn tokens. Adds context only when state changes, never every turn. | Same. |
| **PreToolUse on spawn** (`Agent`, tested) | The router. Reads the role from `subagent_type` (generated `optimax-<role>` agents) and the tier from the header line `optimax: tier=... class=...`. If either is missing it applies the role floor and records `tier_source: default`. It checks width, ownership (`owns=`) and worktree selection for parallel writers, and requires or defaults `assesses=` for reviewers. It then runs `prepare` (cached projection, no full replay), sets per-invocation `model` and `effort` through `updatedInput` and rewrites nothing else (never `prompt`). It returns `permissionDecision: "allow"` with the rewrite (a bare `updatedInput` is refused in auto mode) and logs `PermissionDenied` events. It adds no per-call context: the routed model is announced once in the SessionStart block. It stays inert until routing consent exists. An explicit `model` from the model is allowed only with a user token; otherwise it is recorded as `orchestrator_override` and excluded from learning. The budget hard stop exempts reviewers. | `spawn_agent` is documented to fire PreToolUse and accept `updatedInput`, but this was not tested, and the only Codex run showed untrusted hooks being skipped (0.9 entry gate below). If the live test fails, use the static role agent TOML plus SubagentStart capture: audited, not enforced. Codex stays audit-only for spawn routing while `spawn_agent` hooks are unreliable and the v2 schema may lack `model`. |
| **PostToolUse on `Agent`** | Reads back `resolvedModel` and the rewritten `tool_input` into the run's row, with the subagent's `effort.level` as a second effort signal. It is the first read-back source and the transcript is the fallback (section 4.4). It joins spawn and subagent by `agentId`, which replaces any `run_id` prompt prefix, and compares `resolvedModel` with the rung set: a mismatch means another plugin's rewrite won, and is recorded as `rewrite_conflict`, excluded from learning and shown as one status-line flag. Foreground spawns only; background ones return `async_launched`. | Not studied; verify. |
| **SubagentStart** | Creates a late or orphan reservation for spawns that bypassed the tool (workflows, `/batch`, forks, failed-open hooks). Injects the contract view. Keeps a live `agent_id` set. Ignores resume events and subagent-compaction firings. | Same. Whether `additionalContext` works here is unverified. |
| **SubagentStop** | Receipt: the observed model from the agent transcript and the final report. Marks the run `awaiting_assessment`. Records `report_ok`; never blocks over format. Blocks once only when a reviewer's report has no score line, then ledgers an enforcement failure. In auto mode it reads the helper's report from `SubagentHandback`, not `last_assistant_message`. Never blocks over Optimax's own bookkeeping. Parses a reviewer's structured score line and records the assessment. | Same, with the same caveats on input fields. |
| **PreToolUse root-write gate** (`Edit\|Write\|MultiEdit\|NotebookEdit\|Bash\|mcp__.*(write\|edit\|create\|delete\|move\|patch).*`) | Root versus subagent: the hook input's `agent_id` and `agent_type` (verify), cross-checked against the live set. **Allowed:** subagent writes; root writes to Optimax run and plan files; a deterministic small-edit allowance (proposed at most 1 file and 10 changed lines per phase, measured from the Edit input), logged as a `direct` event; root integration commands `git commit`, `merge` and `push`, (no commit trailer, see the Git and CI row). **Denied:** larger Edit, Write, MultiEdit and NotebookEdit calls. Bash mutations are audited by the Stop fingerprint, not denied. Subagent writes outside the agent's `owns=` paths are denied while a parallel plan is open. Uses hooks, not permission rules (section 2.4, rule 7). **Strict from 0.8.** | Edits go through `apply_patch` and the shell. Whether PreToolUse fires for `apply_patch` is a key verify item; if not, Codex is audit-only for root writes. |
| **Self-protection** | Denies root writes, including through Bash, to `model-perf/*.csv`, `~/.optimax/`, `.git/optimax/`, `.claude/settings*.json`, `~/.claude/`, plugin directories, `~/.codex/config.toml` and hook files. The ledger is mutated only through `performance.py`, which validates. A model-run `performance.py off` is refused without a user token. | Same, as shell patterns. |
| **Stop** | Blocks (`decision:block`) while runs are `awaiting_assessment`, subject to sampling (D9, section 4.6). The assessment must cite a reviewer `run_id` or a gate record; a root-only score is stored as `self` and is ineligible. Also blocks when sync is on and a shard's byte size is ahead of its pushed-offset marker in `.git/optimax/` (a stat, no git call; section 4.15). Loop guard: at most one block per pending run (and never more than 2 in a turn), then Stop proceeds and the failure is ledgered as an `unassessed` event and surfaced, with the status red. The host cap (documented default 8) is a hard ceiling: in one run it overrode a block-always hook with the cap set to 3 (partial), so the bound of 2 sits below every value observed and is retested each release. Whether the hook input carries `stop_hook_active` is a verify item. Each continuation is an extra turn, ledgered as enforcement overhead (section 6.1). The counter is Optimax's own on both hosts, because the host cap resets on every tool call and Codex has none. Invariant, tested in CI: never deny the action a Stop block demands (that pairing looped for six days and cost about 9,364 dollars, claude-code #107256). Second-tier reminders use Stop `additionalContext` instead of `block`, and a Codex `/goal` continuation is not treated as a stop. Blocking is the default; the `audit` mode is the documented opt-out. | Stop exists; blocking semantics are documented but untested, and the 0.9 entry gate covers them. |
| **Plan and advisor gate** | The advisor gate at spawn rides the tested `Agent` hook: the first high-tier executor spawn of a phase is denied until an Advisor run or native-advisor yield is recorded (0.8). The `ExitPlanMode` half waits on verify item 7 in section 11.1, with 0.10 as the target. | Spawn gate only, if spawn is hookable. |
| **PreCompact and PostCompact** | No blocking. State lives in files, and the SessionStart `compact` matcher re-injects pending runs. | `continue:false` is not used. |
| **PreModelSwitch** | Not used: the host's `/model` already confirms a switch while the cache is warm. The Orchestrator is the user's choice. | Not applicable. |
| **TaskCreated, TaskCompleted, TeammateIdle** | When teams are on, TaskCompleted exits 2 until the teammate's run has a receipt. The `agent.spawn` mod hook sets the teammate model (verify). | Not applicable. |
| **Plugin agents** | Role agents with `tools` allowlists: reviewer and advisor read-only, so their independence is structural. Never relies on agent `hooks` or `permissionMode`, which plugin agents ignore. Optional **strict profile** for teams: run the main thread as `optimax-orchestrator` (`--agent` or the settings `agent` key, `model: inherit`, `disallowedTools: Edit, Write, MultiEdit, NotebookEdit`). It is set at session start, so it is cache-safe. It is offered, not the default, because it applies even when Optimax is off. | Custom agent TOML only; it cannot restrict sandbox or approvals. |
| **Managed or org** | Managed settings: force-enable the plugin, `allowManagedHooksOnly`, env `OPTIMAX_DEFAULT=on`, and whether users can be prevented from setting `disableAllHooks` (verify). This is the only real can't-skip tier. Templates in 0.9, GA in 1.0. | `requirements.toml` or managed hooks (`allow_managed_hooks_only`, `prefix_rules`), documentation only and not testable in the lab. Templates in 0.9, GA in 1.0. |
| **Status line** | `OPTIMAX on·strict · 3 runs · 1 awaiting review · 0 bypass`. Its visibility is part of the enforcement. Plugins may not be able to set `statusLine`; then the compiler prints a recommendation (verify). | No equivalent; use `systemMessage`. |
| **Git and CI** | No commit trailer (dropped under D20: it needed `allow`, which skips the user's permission prompt). Teams that want one use the host's attribution setting. An opt-in, consented `/optimax:ci` (0.9) installs a pre-push hook and a CI script: every commit in the checked range must map to ledger runs with outcomes, otherwise warn or fail. Optimax never installs git hooks unasked. `--no-verify` skips a local pre-push hook, so a required CI check is the backstop. | Same CI check. |

#### Tested facts (deep research, 2026-12-03)

Local experiments on Claude Code 2.1.326 and 2.1.334, run from project-settings hooks, one run per condition. They show that a behaviour exists, not how often a model complies. Measurer: local experiment, mostly re-checked against the raw logs by a second model family.

- The `Agent` PreToolUse rewrite of model and effort worked in default and manual mode, and in auto mode only with `permissionDecision: "allow"`. A requested sonnet at xhigh effort ran as haiku at low effort, confirmed by `resolvedModel`, the subagent's own message model and its `effort.level`.
- A deny and an exit 2 both refused the spawn, and Claude did not route around it.
- A Stop block and a SubagentStop block each kept the work going until the required token appeared.
- Frontmatter is a default, not enforcement: a pinned definition still ran at the model and effort the call asked for.
- A plugin loaded from a directory ran its PreToolUse deny hook and its SessionStart hook.
- **Untested: plugin delivery of the rewrite and of the Stop block.** This is the **0.8 entry gate**: before 0.8 ships, a conformance test must show both working when shipped from the plugin. The conformance tests E1 to E3, E5 and E7 also run on every release to catch host drift (section 9.1).
- Codex: documentation plus one run (E4), in which untrusted hooks were skipped. Managed `requirements.toml`, trusted hooks and `spawn_agent` rewrites are untested.

#### Control-plugin techniques (study, 2026-12-03)

A study of how plugins steer host agents (project files: `optimax-next/d20/control-plugin-study.md`, about 80 sources, no local experiments) graded 30 techniques against D20. The adopt and adapt verdicts:

| Technique | Control point | Optimax hook or registry entry | Release |
|---|---|---|---|
| Spawn rewrite of `model` and `effort` only, silent default | PreToolUse `Agent` | Router, T1; per-spawn context line removed, notice moved to SessionStart | 0.8 |
| Read-back and rewrite-conflict detection | PostToolUse `Agent`: `resolvedModel`, `agentId` | New PostToolUse hook; `rewrite_conflict`; replaces the `run_id` prefix | 0.8 |
| Orphan capture | SubagentStart | Existing; ignores resumes and compaction firings | 0.8 |
| One-line JSON deny naming the next step | PreToolUse deny | Shared `deny()` helper under 300 characters; CI rejects exit 2 | 0.8 |
| Bounded Stop gate; `additionalContext` for nudges | Stop, SubagentStop | Per-run counter in the shard; never deny the demanded action | 0.8 |
| Static takeover block, re-emitted on `compact` when changed | SessionStart | `takeovers.json`; skips subagent compactions | 0.8 |
| Self-protection `onFailure: "block"`; `if` filter on recorders | `hooks.json` | Self-protection hook only | 0.8 |
| Root-write gate scoped to the Edit and Write path, plus Stop fingerprint | PreToolUse; Stop | T3 `coverage: edit_write_path`; `unattributed_change` | 0.8 |
| Codex trust hygiene | Release process | Frozen hook order, new hooks last, re-trust in release notes | 0.8 |
| Tokens only on UserPromptSubmit, never a block | UserPromptSubmit | User tokens | 0.8 |
| Native floors as the fail-open fallback | `CLAUDE_CODE_SUBAGENT_EFFORT`; Codex `[agents]` defaults | `compile`, with consent | 0.9 |
| `asyncRewake` background audit | Claude Code command hooks | Gate-record and fingerprint findings | 0.9 |
| Managed tier templates | Managed hooks and force-enabled plugin; `requirements.toml` | `templates/managed/` | 0.9 |

No technique reached grade A compliance evidence (measured by several parties on several models, n of at least 30 per condition). The best are grade B: host mechanisms that are deterministic by construction, such as a deny, a rewrite and a Stop re-entry. Whether the model then complies, and what a deny should say, is mostly unmeasured, so the claims here are about outcomes the hook secures, not about model behaviour. Experiments CP-E1 to CP-E10 (section 11) close the gaps. Watched, not adopted: the `agent.spawn` mod (0.9, opt-in, only if CP-E4 passes), and Cursor, Gemini and OpenCode routing points (1.0). Rejected: per-call notices, prose-only critical rules, path-scoped rules as a carrier, LLM-validated gates, Stop-loop work continuation, the PreModelSwitch warning and the commit trailer.

#### Hook write path and the ledger

Every hook event that writes a row (`reservation`, `receipt`, `gate`, `direct`, `hook_error`, `unassessed`) appends to the session's own shard under a lock on that shard file alone: read the tail, make one `O_APPEND` write, fsync. It never takes a project-wide lock, never replays the ledger and never rewrites a file, so it is O(1) and fits the 150 ms gate budget. The `event_id` is derived from the hook's stable input, so a double-fired hook writes the same ID and the reader dedupes it. The Stop gate checks the pushed-offset marker described above; the full design is section 4.15.

#### Modes, session level and run state

**Modes.** `strict`, `audit` and `off`.

| Mode | Behavior | Default |
|---|---|---|
| `strict` | Gates deny at the choke points above. Bookkeeping hooks run. | **Default from 0.8 on Claude Code**: spawn router, receipts, Stop gate, user-only off, self-protection and the root-write gate |
| `audit` | Gates do not deny. Each would-be denial is recorded as a `bypass` event and shown in the status line. This is also the documented user opt-out from blocking on Claude Code; it is ledgered, and managed policy can pin the mode. | Codex in 0.8, where hooks cannot yet block (see the parity table) |
| `off` | Every gate checks `off` first, reads one small JSON file and exits. Set only by the user. | Never the default |

The mode is chosen with the standing default (consented like other defaults, never read from a repository file).

**Root-write gate default: strict from 0.8.** Large root edits are blocked. Edits of at most 1 file and 10 lines per phase are allowed and logged as `direct` events. A user-typed `/optimax:direct [reason]` gets through for one phase. The 0.8 release does not ship until the false-block corpus (section 9.7) shows near-zero false blocks. If the corpus is not clean, 0.8 waits while the allowance and the mutation list are tuned until it is. The small-edit numbers are proposals to be tuned on that corpus. What counts as a "phase" is not yet fixed (section 11).

**Session enforcement level.** Each session records `enforcement: full | partial | audit`, and every ledger row is tagged with it. `full` means every gate that the host supports is active and verified at session start; `partial` means some events are unavailable or failed; `audit` means the session only records. Learning can weight or exclude unenforced rows, and reports never overclaim. The level is a fact about what ran, while the mode is the policy the user chose.

**Run state machine.**

```
reserved -> running -> reported -> awaiting_assessment -> assessed
                                                      \-> unassessed
```

| Transition | Written by |
|---|---|
| `reserved` | The spawn hook (`reservation: auto`), or SubagentStart for a spawn that bypassed it (`reservation: orphan`) |
| `running` | SubagentStart |
| `reported`, `awaiting_assessment` | SubagentStop, with the receipt |
| `assessed` | A reviewer score line or a gate record |
| `unassessed` | The Stop loop guard releasing, or the session ending |

**User tokens.** UserPromptSubmit is the only authentic user channel. It turns typed `/optimax:off`, `/optimax:on`, `/optimax:direct` and explicit user model instructions into one-turn tokens that the gates check. The model cannot mint one.

**Small-edit allowance.** A deterministic rule in the hook, not model judgment. It protects the cases where delegating costs more than doing (section 4.5).

#### Escape hatches and safety

- **Off is user-only.** `/optimax:off` is a skill with `disable-model-invocation: true` on Claude Code, or `allow_implicit_invocation: false` on Codex. It takes effect through the UserPromptSubmit token. Every gate checks `off` first, so it works even if other state is corrupt.
- **Per-phase override.** `/optimax:direct [reason]`, typed by the user, allows root writes for one phase. It is logged and counted.
- **Kill switch.** `OPTIMAX_ENFORCE=0` in the user's shell. The model cannot change the hook process environment.
- **Fail-open versus fail-closed.**
  - Crashes and timeouts fail open (host semantics already do this) but write `hook_error`.
  - A hook that ran and found a violation fails closed.
  - Spawn-hook failure is covered by SubagentStart orphan capture.
  - Only the self-protection hook sets `onFailure: "block"`; every other hook fails open. The `if` filter trims latency on Bash recorders but never enforces.
  - Stop fails closed only up to the loop guard.
  - A SessionStart failure shows a one-line `systemMessage` and marks the session `degraded`, never "on but unguarded" silently.
- **Deadlock rules.**
  - Reviewers and advisors are always spawnable, whatever the budget.
  - Stop's requirement can always be met by one reviewer spawn or `/optimax:direct`.
  - Every deny reason contains the literal corrected call and the user's escape (`/optimax:direct`). A deny is a one-line JSON `permissionDecision: "deny"` naming the next legal step, never exit 2, which the host shows as a hook error and which invites reworded retries (claude-code #85490); a CI test rejects exit 2 for policy.
- **Latency.**
  - Narrow matchers: never Read, Grep or Glob.
  - The off path exits after reading one small JSON file.
  - Hot-path gates stay under 150 ms at p95: standard library only, no ledger replay.
  - Spawn, Stop and SubagentStop stay under 1 s, using a cached projection file.
  - Enforced in CI (section 9.6).
- **Output caps.** Deny reasons under 300 characters, `additionalContext` under 1,500 characters (below Codex's cap of about 2,500 tokens), `systemMessage` one line.
- **Cache safety.** No tool-definition changes (hooks, not deny rules); injected text arrives as appended messages; `updatedInput` changes only the subagent's own prompt and cache; no per-turn injection; no `model:` in skills (section 2.4, rules 7 and 8).

#### What can still be bypassed, and how it is detected

| Bypass | Detection |
|---|---|
| Bash mutations (audited, not denied) (scripts, `make`, codegen) | The Stop hook takes a `git status --porcelain` fingerprint, its one allowed read-only subprocess. Changes with no active run and no allowed edit are recorded as `unattributed_change`. |
| MCP write tools not matched | A matcher list maintained per stack tool; the audit counts MCP write calls from transcripts. |
| Host spawn paths that skip the tool | SubagentStart and TaskCreated capture; orphan rows are counted. |
| Hooks disabled, plugin off, Codex untrusted | No heartbeat while the transcript shows the skill loaded, so `/optimax:audit` reports enforcement `none`. |
| Model and effort override env (`CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `CLAUDE_CODE_EFFORT_LEVEL`), `availableModels` and fallback chains | These outrank a hook's choice. The SessionStart audit declares routing not enforceable while one is present, and read-back records a mismatch (section 4.4). |
| Rubber-stamp reviewer | Reviewers are read-only and see the diff plus the acceptance check, not the executor's narrative. Grader and gate agreement below 85% flags the cell (section 4.6). |
| Cloud ledger lost | The Stop block on unpushed shard bytes, push rebase-retry (section 4.15), plus the CI check. |
| `disableAllHooks`, `--bare`, `--safe-mode` | These remove every hook for anyone who controls their own settings. The audit reports them, and only managed `allowManagedHooksOnly` prevents them. |
| Forks, teammates and resumes | Forks ignore `model` and offer no effort field, and the spawn hook does not cover teammates or resumes. SubagentStart orphan capture counts them. An optional `agent.spawn` mod is not a default. Teammates ignore the call's `effort`, and workflow `agent()` calls fire no spawn PreToolUse. |
| Codex v2 spawns; Monitor commands | v2 spawn tools are namespaced and miss the `spawn_agent` matcher, and in some builds PreToolUse never fires for them; orphan capture counts them. PostToolUse with a Bash matcher does not run for Monitor commands, so gate recording has a stated gap. |
| Host cap on consecutive Stop blocks, interrupts and API errors | These end the turn whatever a gate says. The loop guard stays below the cap, the gate is idempotent, and the failure is ledgered. |
| Codex fail-open on hook error | A PreToolUse error, timeout or malformed output lets the tool run, and hosted tools such as web search have no hook path. Recorded as `hook_error` where visible; the audit reports it. |
| `@` file mentions on Claude Code | Not hooked. No mitigation; the audit does not claim coverage. |
| Several `Agent` calls in one auto-mode response | The docs say a denial can appear when an earlier call in the same response was changed by a hook. Untested; the hook always sends `allow` and logs denials. |
| `acceptEdits` mode | Reported itself as default in the hook input, so it counts as a second default sample. Retest. |
| Interactive trust dialogs | `-p` mode treats the folder as trusted, so interactive trust prompts were not tested. Interactive test before 0.9. |

**Audit and the compliance rate.** `/optimax:audit` joins transcripts and the ledger. It counts subagents without rows, root edit calls by class, overrides, `hook_error`, `unassessed` and `unattributed_change`, and prints a compliance rate. That rate is the product's claim and is reported as measured, with no numeric target (D12). It also reports which enforcement layers are off (the research's "doctor"): `disableAllHooks`, the `allowManagedHooksOnly` state, Codex hook trust, the mode in force and any opt-out.

#### Codex parity

Codex ships in 0.8 as partial/audit. This table is the explicit parity statement, and marketing must not hide the gap.

| Capability | Claude Code in 0.8 | Codex in 0.8 | Needed for parity |
|---|---|---|---|
| Spawn router (role required, tier defaults to the role floor, rung set per invocation) | Enforced | Audited: static role agent TOML plus SubagentStart capture | PreToolUse fires for the spawn tool; `updatedInput` can set model and reasoning effort |
| Root-write gate | Enforced (strict) | Audited | PreToolUse covers `apply_patch` and the shell, and a root versus subagent field exists |
| Receipts and read-back | Enforced | Audited; input fields unverified | SubagentStop carries the transcript path and final message |
| Stop gate | Enforced | Partial; blocking semantics unverified | Stop blocks and exposes a loop-guard field |
| Advisor gate | Enforced | Spawn gate only if hookable | As for the spawn router |
| User-only off | Enforced | Enforced where UserPromptSubmit shows typed commands (verify) | Same verification |
| Self-protection | Enforced | Audited unless the shell hook fires | Shell coverage |
| Cloud tasks | Not yet verified | Hooks do not run in cloud orchestration: audit only | Host support |

On a host with no hook support Optimax runs in "advisory, unverified" mode, and its ledger says so. It never claims enforcement it cannot do.

**0.9 entry gate for Codex enforcement.** Before Codex routing enforcement ships, run a four-step test on the newest Codex in an isolated `CODEX_HOME`, with the hook trusted the normal way or delivered as a managed hook: (1) a PreToolUse hook on `spawn_agent` rewrites a requested model and effort; (2) the rollout log confirms the spawned agent ran the rewritten model and effort; (3) a deny stops the spawn, and an erroring hook is recorded as fail-open; (4) a changed hook script needs re-trust. If the test fails, 0.9 ships Codex without routing enforcement: compiled agent TOML, the meter, the audit and the Stop gate if its own test passes.

#### Managed or organisation tier

Managed settings are the only true can't-skip tier, because they are admin consent that users cannot edit away. On Claude Code the tier uses force-enabled plugins, `allowManagedHooksOnly`, `OPTIMAX_DEFAULT=on` in the environment and, if the host allows, a block on `disableAllHooks` (verify). On Codex it uses `requirements.toml` or managed hooks, which may skip trust review (verify). Outside this tier, users and projects can disable Optimax, and the design treats that as the user's right and records it rather than fighting it. Managed-policy templates (Claude managed settings with `allowManagedHooksOnly` and a force-enabled plugin; Codex `requirements.toml` managed hooks) land in 0.9 and reach GA in 1.0. The force-enabled-plugin setting has no verified claim of its own and stays verify. The git and CI backstop is `/optimax:ci` in 0.9, and `--no-verify` is a known bypass of the local hook. Managed policy needs an administrator, so it does not help a solo developer. Cowork VM and remote sessions have no managed policy.

**Failure behaviour.** A hook error never fails a worker over bookkeeping. Every failure is recorded as `hook_error`, and the session level drops accordingly.

**Tests.** Section 9.1 and 9.7: the per-release conformance tests E1 to E3, E5 and E7, the plugin-delivery test, synthetic hook-input fixtures per event and host, the false-block corpus, loop-guard tests, latency in CI and a test that no gate can be satisfied by model-minted tokens.

### 4.14 Manifest and packaging (Agent Plugins 1.0)

**Status: decided 2026-12-02 ("alongside", on a decision card).** The owner first typed D14 as a root `plugin.json` canonical. The deep research (T10) tested that plan and found it does not work on today's hosts, so the owner chose "alongside". One sentence holds: **no root `plugin.json` ships in any package that Codex installs until the CI probe shows hooks load.**

**Responsibility.** Use the cross-agent standard where hosts read it, and keep enforcement per host because the standard does not make hooks portable.

**The standard.** Agent Plugins 1.0.0 was released on 6 August 2026 (https://agent-plugins.org; repository `agentplugins/agent-plugins-spec`, tag v1.0.0). It is governed by an independent charter with a five-person steering committee (Amazon, Cursor, Microsoft, OpenAI, Vercel). Anthropic is not on it, and it is not an AAIF project. The standard requires only a root `plugin.json` with a closed set of ten top-level fields (`$schema`, `name`, `version`, `description`, `author`, `homepage`, `repository`, `license`, `keywords`, `extensions`). Only skills (`skills/<name>/SKILL.md`) and a root `mcp.json` are portable. Hooks, commands, agents, rules and UI are not portable in 1.0. AAIF's stated reason is that hooks "do not yet have consistent semantics or security models across clients". The spec defines no marketplace or registry, and no install, permission, signing or provenance model. A 1.1.0 draft adds portable hooks with five events and no matcher language, which cannot express the `startup|resume|clear|compact` matcher; it stays on the watch list and is not adopted.

**What the T10 tests found.** Measurer: local load tests, one run per case. Codex runtime in a live session was not tested: the install command was refused by the host's classifier, so the Codex result is the loader projection (`plugin/read`). Of 23 T10 claims, 2 are verified, 1 is partial and 20 have no verifier verdict.

| Host | Result |
|---|---|
| Claude Code 2.1.326 | Loads from `.claude-plugin/plugin.json`. A root manifest is ignored, and hooks and MCP servers declared in it did not run. An open request (anthropics/claude-code#88906) was closed by a stale bot on 2026-11-28. |
| Codex 0.172.0 (support added in 0.146.0, by commit ancestry) | Loads a root 1.0.0 manifest and its skills. Hooks and MCP servers came back empty in every root-manifest case, while a legacy `.codex-plugin` control returned 1 hook and 1 MCP server. The 1.1.0-draft schema was rejected. |
| Cowork | None found; documentation only, no manifest test. |
| Cursor, VS Code, Copilot CLI, Kiro | Partial or full for 1.0 by documentation (skills and MCP only; hooks only through host-specific keys). Not tested. |
| Gemini CLI, OpenCode | None found. |

**Design ("alongside").**

| Part | Decision |
|---|---|
| Host manifests | `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json` stay authoritative. One version, with a CI single-source check |
| Main package | No root `plugin.json`. The existing guard in `build_release.py` and `tests/test_optimax_packaging.py` stays and is not inverted |
| Portable core | `skills/` (the Optimax skill, `context-stack`, `review-ladder` and the meter and plan commands), identical on every host. Skills are validated against Agent Skills in CI |
| Host enforcement | Hooks, agents and output style are written per host and referenced from that host's own manifest. A Claude-only hook change never forces Codex users to re-trust |
| Skills-only artifact (0.9) | A separate `optimax-agent-plugins` artifact: a root `plugin.json` with `$schema` 1.0.0 plus `skills/`, no hooks, for Cursor, VS Code, Copilot CLI and Kiro. The main package is unchanged |
| Marketplace | `alo-labs/agent-plugins` is unchanged, because the spec defines no registry |

**Changes by release.**

| Release | Change |
|---|---|
| 0.8 | CI probe: build a temporary package with a root `plugin.json` and assert the Codex `plugin/read` hook count. The same guard in `build_release.py`. Add `homepage`, `repository` and `license` to the Codex manifest. Validate `skills/*/SKILL.md` against Agent Skills. Record the decision. |
| 0.9 | Publish the skills-only `optimax-agent-plugins` artifact. |
| 0.10 | Re-run the probe. If Codex loads hooks and MCP servers from `extensions.com.openai`, move Codex to a root manifest with an overlay and drop `.codex-plugin` after one release. Evaluate the 1.1.0 portable hooks for new-session activation only. |
| 1.0 | Collapse to one root manifest plus overlays only if Claude Code reads a root `plugin.json`. Otherwise keep `.claude-plugin/plugin.json` and say so in the README. **No single-manifest promise before 1.0.** |

**Hooks are not portable, so enforcement is per host.** The skills are portable and identical on every host. Enforcement (hooks that block, rewrite and record) is written once per host. A host with no hook support gets the portable skills and runs in "advisory, unverified" mode.

**Known risk, now measured.** Optimax 0.3.1 removed an earlier root `plugin.json` because Codex CLI 0.172.0 preferred it and then ignored both `hooks/hooks.json` and the `.codex-plugin` hooks field (`CHANGELOG.md`, `docs/CODEX-ACCEPTANCE.md`). The T10 probe reproduced it, so the guard and the packaging test stay.

**Failure behaviour.** A manifest drift, a missing version in any file, or a root `plugin.json` in the main package fails the build.

**Tests.** Version single-source, the root-file guard, the T10 probe, Agent Skills validation, schema validation of the skills-only artifact against `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`, and a hook-load test per host version.

### 4.15 Ledger concurrency

**Question answered.** Multiple sessions can write the scoring ledger at once without overwriting each other because each session appends only to its own shard file, `model-perf/<user>/<yyyy-mm>/<session>.csv`, so no two writers ever share a file. Every row carries a hybrid-logical-clock `event_id`, readers merge all shards by that ID, deduplicate repeats and send true conflicts to quarantine, and git merges the shards as a union of files. This replaces the 0.7 design, where every session on a machine contends for one directory lock and every session on different machines contends for one CSV in git.

**Status.** Recommended by the Advisor and adopted by the Orchestrator as D16. It is a design decision made on Advisor advice, not an owner decision (section 12).

#### How v0.7.0 behaves today

- **One CSV per user** at `model-perf/<user>-model-perf.csv` (`performance.py:454-455`).
- **POSIX lock:** `flock(LOCK_EX)` on the project root directory (`performance.py:458-475`). **Windows lock:** `msvcrt.locking` on `~/.optimax/locks/<sha256(lower(root))[:32]>.lock` (`:478-504`), chosen by the `fcntl` import fallback (`:33-35`). WSL and Windows on one checkout use disjoint lock namespaces and nothing bridges them (inferred from the code).
- **Global sequence:** `sequence` must equal the row index (`:650`); `_append` sets length plus one (`:745`); reconcile re-sequences (`:1432-1434`). It is a position, not an identity.
- **Sync** is enabled by a committed `team.json` (`:225-232`, `:375-420`; `calculator.md:46`). In 0.7 hooks never sync (`:21-23`, `calculator.md:48`); the Orchestrator runs `sync` after each assessment and `sync --push` before its final reply.
- **"Main wins, replay ours"** (`:1490-1600`): take the longest common prefix, replay our suffix through validation, and drop rows that do not replay, counting them in `dropped_rows` (`:1501-1507`; `calculator.md:77-86`).
- **Sync sequence:** fetch runs outside the lock (`:1834-1842`); reconcile, add and commit run under it (`:1843-1896`); push runs after the lock is released (`:1897-1912`). A rejected push matches `_NO_RETRY` (`:255`, `:360-366`) and returns `push_rejected` with no fetch and retry (`calculator.md:71`).
- **Git bypasses the lock.** `git pull` and `checkout` never take the flock, and `calculator.md:5` concedes that non-cooperating writers can overwrite. Pull-request conflicts on the file are expected (`calculator.md:88`).
- **Five-run window** sorts by (timestamp, seq) and keeps the last 5 (`:1060-1064`). Transitions are stored rows, and replay rejects one that "does not follow from the merged window" (`:1595`).
- **Worktrees:** `calculator.md:46` says a linked worktree follows its own branch, while `:63` says work in one "is not synced to that worktree's branch". The two statements contradict each other.

#### Failure modes, ranked

1. **Same user on two machines or cloud sessions, both pushing.** Every pull request conflicts on the ledger, and the losing session has its non-replayable rows (transitions, mismatched launches) silently reduced to a count. Hooks make this happen in most sessions.
2. **Stop gate plus `push_rejected` with no retry.** A cloud session loops on the Stop gate until the loop guard releases it, then ends with rows that were never pushed. This is data loss, and enforcement makes it routine under contention.
3. **Parallel sessions or worktrees on one machine.** They serialize on one directory lock, and each hook write is a full load, replay and atomic rewrite. That is O(N) per hook and breaks the 1 s budget as the ledger grows.
4. **Double-fired hooks.** With no event identity, a duplicate either fails replay (`duplicate stored run`, `:894`) or is appended twice.
5. **WSL plus Windows on one checkout.** Lost updates through rename-over.
6. **`git pull` or `checkout` during a write.** The atomic rename is overwritten, or the checkout clobbers a fresh write.
7. **Clock skew.** Window order uses wall-clock timestamps from different machines.

#### Why enforcement hooks make this urgent

In 0.7 the ledger is written a few times per task, by the Orchestrator, one session at a time in practice. Section 4.13 changes that: hooks write `reservation`, `receipt`, `gate`, `direct`, `hook_error` and `unassessed` rows on every spawn, every subagent stop and every Stop, from several parallel subagents, and the Stop gate holds a cloud session open until its rows are pushed. That makes concurrent writers the normal case, makes failure modes 1 to 4 frequent, and puts the write on the hot path, where the budgets are 150 ms for gates and 1 s for spawn, Stop and SubagentStop. A design that rewrites the whole file under a project lock cannot meet them. The core of this section is therefore a precondition for hooks writing rows, not an extra.

#### Recommended design: per-session append-only shards

**Layout.** `model-perf/<user>/<yyyy-mm>/<session>.csv`. Each file has exactly one writer session. Shards turn the merge into a union of files, and the HLC gives that union one deterministic order.

**Row identity.** Schema 3 gains these columns before it is frozen in 1.0 (section 6.1):

- `event_id`: a 48-bit HLC in milliseconds, a 16-bit logical counter and an 80-bit hash of (session, natural key).
- `hlc`: the clock value alone, for sorting.
- `shard_seq`: contiguous within the shard, to detect truncation and hand edits.
- `natural_key`: the event type and `run_id` for run events.

The global `sequence` is retired. The last row of a shard is a `seal`, written at Stop after the push. A shard without a seal is live.

**Duplicates and conflicts.** The reader dedupes by `event_id`. Two rows with the same natural key and different content (for example two different scores for one `run_id`) are quarantined: excluded from windows and listed by `/optimax:audit`. They are never silently picked, which matches `calculator.md:268`.

**Write path (hooks).**

1. Take a flock (POSIX) or `msvcrt` lock on the shard file itself, with no project-wide lock, so double-fires and parallel SubagentStops in one session serialize.
2. Read the shard tail for `shard_seq` and the last HLC.
3. Make one `O_APPEND` write, then fsync.

This is O(1) and takes a few milliseconds. The `event_id` hashes the hook's stable input (`tool_use_id` or `agent_id` plus event type), so a double fire yields the same ID. Sessions are different files, so WSL and Windows no longer share a lock.

**HLC.** Each writer takes max(wall clock, last HLC + 1) and folds in the largest HLC it has seen in shards it has read. Order inside a session, and causal order across machines through committed shards, is preserved. Skew reorders only genuinely concurrent events, and the order stays deterministic, so every clone converges.

**Sync path.**

1. Stage only this session's own shard paths.
2. Commit and push to the thread branch.
3. On a non-fast-forward rejection: fetch, rebase onto `origin/<branch>` (it cannot conflict, because the files are new or append-only with a single writer) and push again, up to 3 times with jitter.
4. Never retry a hook-declined push or a 4xx response.
5. Never hold a lock across the network.

The Stop gate compares each shard's byte size with a pushed-offset marker in `.git/optimax/`, which is a stat with no git call. Reconcile is deleted for shards and kept only for the legacy file during migration.

**Read path.**

- Fold the union of segments and shards in (`hlc`, `event_id`) order, deduping by `event_id`.
- **Rung moves are derived at fold time**, not read from stored transitions. A reservation stores the rung actually used, which is a fact. An assessment whose run's rung differs from the derived current rung at that point in the order becomes `off_rung`: excluded from the window, kept in history and counted in `excluded_count`. This replaces today's `mismatched_launch` drop with an exclusion.
- **The five-run rule is unchanged (D9):** up at average 4.5 or lower, down after five 5s, floors never crossed, cost never moves a rung.
- A late shard can shift a derived move. That is the price of convergence, and `/optimax:explain` shows the shift.
- **Projection cache:** `~/.optimax/cache/<root-digest>/<host>/projection.json`, keyed by a manifest of (path, size, inode, mtime). Spawn, Stop and SubagentStop fold only the new tail bytes, and gates read the JSON alone. A full rebuild happens only when the cache is missing.

**Compaction.** `/optimax:compact` runs from a maintainer pull request or on the default branch, never from a hook.

- It takes sealed shards older than 30 days and writes `model-perf/<user>/segments/<yyyy-mm>-<hash-of-input-set>.csv`, sorted and deduped, and deletes those shards in the same commit.
- It is deterministic, so two concurrent compactions of the same set produce byte-identical files, and git sees "deleted on main, unchanged on branch" as a clean delete.
- A late shard for an already compacted month stays loose, and dedupe covers any overlap.
- Unsealed shards are never compacted.
- Read-cost target: about 12 segments per user per year plus live shards.

**Migration.**

- On the first 0.8 mutation, the legacy CSV is frozen in place as `genesis`. Its rows get `event_id = hash(user, legacy sequence)` and HLCs from their timestamps. Its stored transitions stay authoritative up to the genesis tip, and derived rungs start from there.
- `team.json` `min_version` (section 4.2) makes 0.7 controllers refuse to write.
- Legacy-tail rows that arrive from unmigrated branches are imported once, by the existing reconcile, into a `legacy-tail` shard.
- No historical row is edited.

**Server path (D3, built later).** The server is an append-only event store keyed by `event_id`. Clients `PUT` the unsent tail of each shard (idempotent) and pull the others. Ordering stays HLC, so git clones and server clients compute identical windows. The server adds instant cross-device visibility, server-side compaction and signed projection snapshots. It changes neither the data model nor the shard format, which is why the format must be fixed now.

#### Options considered and rejected

- **Hold the lock across push:** puts network latency inside every hook's critical section and does nothing across machines.
- **Custom git merge driver:** needs `.git/config` on every clone and is not honoured by server-side pull request merges.
- **`merge=union`:** interleaves lines and duplicates sequence numbers, so the strict validator fails closed.
- **Push retry with rebase-replay alone:** keeps the O(N) rewrite and the row dropping.

#### Tests and latency budgets

Tests, in `test_ledger_v2.py`, `test_ledger_sync.py` and `test_learner.py`:

- Fold determinism under any permutation of shards (property test).
- Double-fire dedupe, and quarantine of conflicting natural keys.
- HLC under plus or minus 10 minutes of injected clock skew.
- Off-rung exclusion goldens.
- Incremental fold equals full fold.
- Deterministic compaction, with concurrent compaction merging clean.
- Push rejection, then rebase and retry, against a local bare remote with two clones.
- WSL and Windows dual writer, run as two sessions.
- Migration round trip and legacy-tail import.
- Hand-edit and truncation detection through `shard_seq`.

Latency CI budgets: append at most 20 ms; gate at most 150 ms; cold rebuild of 100k rows in 2 s or less; fold of 100k rows at most 1 s; warm incremental fold at most 50 ms. They join section 9.6.

#### Releases

- **0.8:** shard writer, HLC IDs, idempotency, fold and projection cache, push rebase-retry, Stop marker, and migration with `min_version`. Reconcile stays for the legacy file only. The core is in 0.8 because it is a precondition for hooks writing rows.
- **0.9:** off-rung derivation in learner conformance, `/optimax:compact`, quarantine in `/optimax:audit`, and `/optimax:team aggregate` over shards.
- **0.10 and 1.0:** schema frozen including `event_id` and `hlc`; a server protocol spec published but not built; a fixture conformance suite shared by git and server clients.

#### Open verify items

- Whether GitHub's server-side merge honours `merge=union` (relevant only if someone proposes it as a stopgap).
- Whether hook inputs carry a stable `tool_use_id` or `agent_id` on both hosts, so idempotency keys can be built (section 11.1).
- Whether flock and `O_APPEND` behave correctly on WSL drvfs (`/mnt/c`) and on network filesystems.
- Real rows per session under the section 4.13 hooks, to size compaction.
- Whether the cloud host lets a thread branch be fetched and rebased (credentials and the proxy).
- Whether session IDs are unique across resume and fork, since shards are keyed on session.
- Fable 5.2 pricing against the live page, and the `advisorModel` pairing rules for a Fable Orchestrator (D5); see the Fable rungs subsection (D17) in section 4.3.

## 5. Key flows

### 5.1 First run

1. The user installs the plugin (one command per host); nothing is enabled.
2. They run `/optimax:meter` in Claude Code or `$meter` in Codex (proposed names).
3. The meter finds Claude Code logs, Codex logs or both, checks each against its pinned schema, parses without writing, and prints list-price dollars, cache-miss dollars, attribution by subagent, skill, plugin and MCP server, and its own cost.
4. Estimates are labelled and calibration is offered. No settings change. An unknown schema is reported while the other host's numbers still print.

### 5.2 Turning routing on

1. Activation is one step. With a standing default, the SessionStart hook writes session state `on` itself and the model takes no step. Otherwise `/optimax:optimax on` runs the existing activation flow and instruction audit. In cloud or ephemeral sessions, where there is no stable user identity or home directory, `on` infers the user and the ledger path and the hook does this automatically (a dogfooding lesson). The inference sources are not yet fixed (section 11), and the session discloses what it inferred.
2. The SessionStart audit lists settings that defeat routing.
3. `/optimax:compile` shows the diff of generated agents (and Codex TOML) and recommended settings.
4. After consent, `/optimax:compile --apply` writes with backup and verifies. From here the spawn hook applies the rung on every delegation, and the status line shows the session mode and enforcement level.
5. Every cell starts at its floor; nothing moves until observed, accepted runs exist.
6. `/optimax:compile --revert` undoes it all.

### 5.3 A delegated task end to end

The model's part is four actions: name role and tier, write the brief, run a gate or spawn a reviewer, and accept or reject. Hooks do the rest.

1. **Model:** classifies role and tier and puts them in the one-line header of the spawn prompt (`optimax: tier=... class=...`), then writes the brief body.
2. **Hook (spawn):** reads role and tier, reserves the run, sets the rung as per-invocation `model` and `effort`, and records the `run_id`, joined to the subagent later by `agentId`. A missing tier takes the role floor. The host executes and logs.
3. **Hook (SubagentStart and SubagentStop):** injects the contract view, then records the receipt with the observed model and checks the fixed report sections. A mismatch between requested and observed model is recorded and reported.
4. **Model:** reads the report, runs the gate or spawns a reviewer, and accepts or rejects. `/optimax:gate record` stores a gate result; a reviewer's structured score line is recorded by the SubagentStop hook.
5. **Hook (Stop):** blocks while a finished run has no assessment (subject to sampling) or unpushed ledger rows exist when sync is on, with the loop guard.
6. **Replay:** the ledger gets an `outcome`; the learner replays and applies the five-run rule. Any move appears in the next spawn.
7. A later revert or re-request appends an `outcome` that reverses acceptance.

### 5.3a A step skipped, and caught

The Orchestrator starts editing five files itself. The root-write gate denies the edit above the allowance, with a reason under 300 characters. The first denial names `optimax-implementer`, the corrected call, and `/optimax:direct`, which allows root work for one phase; the choice is logged. A Bash `sed -i` is not denied; the Stop hook sees a changed file with no run and no allowed edit, records `unattributed_change`, and `/optimax:audit` counts it against the compliance rate.

### 5.4 Parallel read-heavy fan-out

1. For a multi-module review, the host plans the review in its own task list, and `/optimax:plan` returns the verdict and width for it: three independent review nodes, no dependencies, ownership trivially satisfied (read-only), verdict `parallel`, width 3.
2. The first spawn carrying a plan id opens the run directory and the first contract entry.
3. The Orchestrator hands the plan card to the host and spawns three reviewers at the learned rung. On Claude Code a `SubagentStart` hook injects the contract view; on Codex the brief embeds it.
4. Each reviewer reports with a contract delta; a stop hook or the Orchestrator appends it.
5. Later workers receive the updated contract and skip duplicate findings.
6. The meter records per-worker QWC and wall-clock; `plan end` writes the `width` event.

Parallel writes follow the same flow only after the ownership proof, in worktrees. A node that depends on another waits for it.

### 5.5 Team sync

1. A repository commits `.optimax/team.json` with `{"schema":1,"sync":"on"}`, plus the minimum-version field once schema 3 lands. Sync then turns on automatically for every on session, with no extra step.
2. Each session commits only its own shards on the thread branch and pushes. A rejected push is fetched, rebased and retried up to 3 times with jitter, and never while holding a lock. The Stop gate holds the session open until every shard's pushed-offset marker has caught up (section 4.15).
3. `/optimax:team aggregate` folds all shards and segments and computes pooled statistics, which feed reports and the explain view but never move a rung.
4. A maintainer reviews `/optimax:team publish --dry-run` output and merges it by pull request. Rules expire unless regenerated.

## 6. Data model

### 6.1 Ledger v2 columns (CSV schema 3)

| Column | New | Applies to | Notes |
|---|---|---|---|
| `schema_version`, `timestamp`, `event_type`, `user_id` | no | all | Unchanged; version is 3 |
| `sequence` | retired | all | The global row index is replaced by `event_id` and `shard_seq`; legacy rows keep theirs in the genesis segment |
| `event_id` | yes | all | HLC (48-bit milliseconds, 16-bit counter) plus an 80-bit hash of (session, natural key); the dedupe key (section 4.15) |
| `hlc` | yes | all | The clock value alone; fold order is (`hlc`, `event_id`) |
| `shard_seq` | yes | all | Contiguous within a shard; detects truncation and hand edits |
| `natural_key` | yes | run events | Event type plus `run_id`; two rows with one key and different content are quarantined |
| `pinned` | yes | run events | Superseded by D17 (section 4.3): no pinned track is built, so this value is not written |
| `platform` | no | all | The host: `claude` or `codex` |
| `role` | no | track events | Now the generated role, plus the existing Advisor role |
| `tier`, `run_id`, `epoch` | no | run events | Unchanged |
| `task_class` | yes | run events | Closed set of at most six to eight |
| `model_observed` | yes | `observation` | Exact model from logs |
| `effort_observed` | yes | `observation` | From logs, else requested value with a flag in `data` |
| `width` | yes | run events | Concurrent workers in the group |
| `qwc` | yes | `observation` | Run QWC, with assessment and rework once attached |
| `outcome` | yes | `outcome` | `accepted`, `rejected` or `reversed` |
| `enforcement` | yes | all | Session enforcement level when the row was written: `full`, `partial` or `audit` (section 4.13). Learning can weight or exclude unenforced rows |
| `data` | no | all | Compact JSON |

Fields in `data` for the new events:

| Field | Event | Meaning |
|---|---|---|
| `readback` | `observation` | `confirmed`, `mismatch` or `unavailable`, with source |
| `list_cost_usd`, `tokens`, `speed_tier` | `observation` | List dollars; input, output, cache read, cache write 5m and 1h; standard, fast or ultrafast |
| `cache_miss_qwc`, `assessment_qwc`, `rework_qwc` | `observation` | Cost from creation tokens beyond first turn and compaction; cost of assessment; cost of retries |
| `wall_clock_s` | `observation` | Elapsed time |
| `gate` | `gate` | Kind, result, duration, command digest (no command text) |
| `signals` | `outcome` | Which of gate, score, revert, re-request contributed |
| `verdict`, `width_planned`, `ownership_ok` | `width` | Plan card result |
| `source` | `reservation` | `auto` (spawn hook) or `orphan` (SubagentStart for a spawn that bypassed the tool) |
| `report_ok`, `observed_model` | `receipt` | Whether the fixed report sections were present; model read from the subagent transcript |
| `reason_class`, `count` | `direct`, `override`, `bypass` | Class only (small edit, user `/optimax:direct`, orchestrator model override, unlisted Bash mutation, unmatched MCP write); never command text |
| `hook`, `event`, `error_class` | `hook_error` | A hook that failed open |
| `run_id`, `reason` | `unassessed` | A finished run that left Stop without an assessment (loop guard, session end). The loop-guard release is the ledgered enforcement failure |
| `continuations`, `enforcement_qwc` | `receipt`, `unassessed` | Stop or SubagentStop blocks for the run, and the QWC of those extra turns, counted as enforcement overhead against savings (proposed fields) |
| `assessor` | assessment events | `reviewer`, `gate` or `self`; `self` is ineligible for learning |

The new event types are `reservation` (`auto` or `orphan`), `receipt`, `direct`, `override`, `bypass`, `hook_error`, `unassessed` and `seal` (the last row of a finished shard). `off_rung` is not stored: it is the state the fold gives an assessment whose run used a rung other than the derived one. `data` holds no prompt text, paths, branch names, command text or free text. The 0 to 5 `score` stays in assessment events.

### 6.2 Cell key

| Part | Source | Notes |
|---|---|---|
| Host | `platform` | `claude` or `codex` |
| Role | `role` | One of six |
| Task class | `task_class` | Closed set |
| Tier | `tier` | The floor |
| Rung | Learner position on the host's Executor ladder | Exact model and effort recorded per run |
| Pinned | `pinned` | Superseded by D17 (section 4.3): there is no pinned cell; Fable runs are ladder rungs |
| Epoch | `epoch` | Fresh on rung change, exact-model change, capability fallback, policy lineage change or unrecoverable attribution |

### 6.3 Contract file format

One JSON object per line: `seq` (integer, increasing), `ts` (UTC), `author` (agent name or id, or `orchestrator`), `kind` (`ownership`, `interface`, `decision`, `fixed`, `note`), `text` (short, length bounded) and optional `paths` (array).

### 6.4 QWC and calibration

For each request, using the list price of the model and speed tier that ran:

```
list_cost = in_uncached * P_in
          + cache_write_5m * 1.25 * P_in
          + cache_write_1h * 2    * P_in
          + cache_read * r * P_in
          + output * P_out
```

`r` is 0.05 for Opus 5.5 and Sonnet 5.5, 0.1 for other models, 0.025 for Fable 5.2. Speed multipliers apply on top: Claude fast mode 2 times; Codex quota Fast 2 to 2.5 times, Ultrafast 6 to 8 times. Thinking is billed as output.

- API users: QWC equals `list_cost` in dollars. Admin `modelPricing` is honored through a user-supplied price override file.
- Subscription users: QWC is `list_cost` as a fraction of a window allowance, with a per-user, per-window denominator.
- Codex check (derived, not a vendor statement): one credit is 0.04 dollars at list price, so `list_cost` times 25 gives credits.
- Whether Claude discounts cache reads in quota is unverified, so calibration fits one denominator and the report states the assumption.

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

Calibration record (proposed `~/.optimax/meter/calibration.json`, written only on user confirmation): `host`, `plan`, `window` (`five_hour` or `weekly`), `list_cost_at_100` (list cost accumulated when the host showed 100%), `observed_at`, `source` (`user_entered` or `confirmed_from_meter`).

### 6.5 Compiled-config manifest

Proposed `~/.optimax/compile/manifest.json`: `generator_version`; `host` and `host_version`; `files` (each with `path`, `sha256`, `created_or_modified`, `backup_path`); `roles` with the floor rung embedded; `recommended_only` settings; `consent` reference and timestamp; `ownership_marker`.

### 6.6 Session state and user tokens

Proposed, outside the ledger because it is per session and disposable: a small JSON file per session, in the same per-checkout location as the contract file (`.git/optimax/` in a git checkout, else `.optimax/`, gitignored). It holds `state` (`on`, `off`, `degraded`), `mode` (`strict`, `audit`, `off`), `enforcement` (`full`, `partial`, `audit`), the one-turn user tokens (`off`, `on`, `direct`, `model`) with their expiry, the live `agent_id` set, the current phase counters for the small-edit allowance, the last-sync marker and the heartbeat time. Hooks read it for the off path in one small file read. It contains no prompt text. The model cannot write it, since writes to `.git/optimax/` are denied by self-protection.

## 7. Host integration matrix

"Unverified" marks items the research did not confirm. The last column says who enforces Optimax's use of the mechanism: **enforced** (a hook blocks or sets it), **audited** (recorded and reported, not blocked) or **none**, for Claude Code and Codex respectively.

| Mechanism | Claude Code | Codex | Who enforces (Claude Code / Codex) |
|---|---|---|---|
| Subagent model and effort | Frontmatter `model`, `effort`; per-invocation `model` beats frontmatter beats `CLAUDE_CODE_SUBAGENT_MODEL` beats parent; a subagent on another model does not inherit session effort | Inherits parent unless set per request, in `[agents]` defaults or in custom agent TOML; the file wins | Enforced (spawn hook) / audited, until hookable spawn is verified |
| Silent override paths | `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, `availableModels`, fallback chains, `CLAUDE_CODE_EFFORT_LEVEL` | Not documented in pages read (unverified) | Audited (read-back, session audit) / audited |
| Concurrency | At least 20 subagents by default; `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` | `agents.max_concurrent_threads_per_session`; `max_depth` and cloud concurrency unverified | None (width is advisory; host caps apply) / none |
| Agent definition limits | Plugin agents ignore `hooks`, `mcpServers`, `permissionMode` | Custom agents cannot override sandbox, approvals, provider, MCP servers | Enforced for read-only reviewer and advisor through `tools` / audited |
| Hooks | 34 events (SessionStart, SubagentStart and Stop, TaskCreated and Completed, PreModelSwitch, PreCompact and more); handlers command, http, mcp_tool, prompt, agent (experimental) | About 14 events (SessionStart, SessionEnd, UserPromptSubmit, PreToolUse, PostToolUse, PermissionRequest, PreCompact, PostCompact, SubagentStart and Stop, Stop, Interrupt, PreModelRequest, PostModelRequest); only command and mcp_tool run | Enforced / audited (needs trust) |
| Hook output cap | 10,000 characters; overflow saved with a 2,000-character preview | About 2,500 tokens; overflow saved to disk with a preview | Enforced by output caps and CI tests / same |
| Hook trust | Plugin hooks load from the plugin | Non-managed hooks need user review, trusted per content hash; untrusted skipped silently; cloud orchestration supports only global MCP hooks; a PreToolUse error can let the tool run | Not applicable / none for user hooks; managed path unverified |
| Spawn and tool hooks | `PreToolUse` on the spawn tool (matcher `Agent`, tested) with `updatedInput` for `model` and `effort` (`prompt` untested); `agent_id` and `agent_type` on tool events fired in subagents (verify); `SubagentStart` and `SubagentStop`; `TaskCreated`, `TaskCompleted`, `TeammateIdle`; `ExitPlanMode` hookable (verify) | `PreToolUse`, `SubagentStart` and `SubagentStop` exist; whether PreToolUse covers `apply_patch` and the spawn tool, and whether `updatedInput` sets model and effort, is unverified | Enforced / audited |
| Managed tier | Managed settings: force-enabled plugins, `allowManagedHooksOnly`, `disableAllHooks` control (verify) | `requirements.toml` and managed hooks, trust bypass (verify) | Enforced (the only can't-skip tier) / enforced if verified |
| Logs | `~/.claude/projects/*/*.jsonl`, internal; 30-day default cleanup | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`, `archived_sessions/`; forks replay history | Audited / audited |
| OpenTelemetry | Metrics and events in section 4.1; exporter variables not settable from repository settings | Config keys exist; names unverified | Audited / audited |
| Advisor | Native, experimental, API-only, rank-checked, cache-safe toggle | None found (unverified) | Enforced through the advisor gate / spawn gate only if hookable |
| Memory | Auto memory on by default (index: first 200 lines or 25 KB); off in background-spawned sessions; `AGENTS.md` read only without `CLAUDE.md` unless configured | Memories off by default, machine-local; MCP chats excluded by default | None / none |
| Cache controls | Model switch, non-deferred MCP changes, compaction, upgrade and TTL expiry invalidate; skills, agents, hooks, advisor toggle, subagent spawn do not; `subagentPromptCacheTtl`, `promptCacheTtl`, `cacheTtl` | Cached input at 0.1 times (0.05 on 6.2 Astra); write and TTL behavior unverified | Audited (lint and tests) / audited |
| Skills | Frontmatter `model`, `effort`, `context: fork` (Optimax must not use `model`) | No per-skill model or effort; skills budget about 2% of context | Audited (no-`model:` lint) / audited |
| Plugins | `.claude-plugin/plugin.json`, marketplaces, managed force-install. The Agent Plugins 1.0 root manifest is ignored (tested on 2.1.326; hooks and MCP servers in it did not run) | `.codex-plugin/plugin.json`. A root 1.0.0 manifest loads skills but returns no hooks and no MCP servers (T10 loader probe on 0.172.0; support from 0.146.0 by commit ancestry); reading `.claude-plugin` unverified | Enforced by the build guard and the CI probe / enforced by the packaging tests |
| Cowork, ChatGPT | Cowork per-subagent control unverified | ChatGPT agent quotas unverified; no hooks in cloud-orchestrated ChatGPT Work | None / none |

Packaging consequence: Codex trusts hooks per content hash and supports a different event set, and hooks are not portable in Agent Plugins 1.0 (https://agent-plugins.org). Each host therefore gets its own hook file, referenced from its own host manifest (`.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`). A Claude-only hook change then never forces Codex users to re-trust. Every Codex update that changes hook content re-prompts for trust, which is a known enforcement cost (section 11, risks). The manifest policy is in section 4.14 (D14, decided alongside on a decision card).

## 8. Security, privacy and consent

### 8.1 What is read

Local host logs, which can contain prompts, code and pasted secrets. The meter streams them, keeps only usage, model, timing and identifiers, and does not retain or print content. The guards read settings and environment; the existing audit reads instruction files. Nothing is sent anywhere.

### 8.2 What is written

| Item | Where | Consent |
|---|---|---|
| Ledger events | `model-perf/<user>-model-perf.csv` | Existing activation consent; derived numbers only |
| Contract file | `.git/optimax/runs/<run_id>/` | Created by an explicit plan start in an on session |
| Meter cursor cache | `~/.optimax/meter/` | Off by default; first run is stateless |
| Calibration record | `~/.optimax/meter/calibration.json` | Only on user confirmation |
| Compiled config, manifest | Host agent directories, `~/.optimax/compile/` | Diff shown, recorded consent, backups |
| Team rules | `.claude/rules/`, `AGENTS.md` section | Dry run, then pull request |
| Context-stack changes | Host config files | Existing plan, consent, verify |
| Session state, heartbeat, run files | `.git/optimax/` or `.optimax/` (section 6.6) | Optimax's own state, covered by activation consent; never prompt text |
| Hook-written ledger events | `model-perf/<user>-model-perf.csv` | Existing activation consent; derived facts only |
| Git pre-push hook and CI script | `.git/hooks/`, CI config | Opt-in `/optimax:ci` with a recorded yes; never installed unasked |

Consent records live per user, as the stack consent does, and are never read from a repository. A committed `team.json` may suggest but never enable activation.

### 8.2a Enforcement and consent

Hooks write only Optimax state, and writes to host control files are denied to the model, not performed by Optimax. Enforcement never blocks the user's own actions: typed `/optimax:off` and `/optimax:direct` always work, and `OPTIMAX_ENFORCE=0` is a user-level kill switch. A repository file never turns on activation or enforcement. The heartbeat and audit events stay local, so enforcement adds no telemetry. The managed tier is admin consent applied through the host's own managed settings, not through Optimax.

### 8.3 No telemetry

Optimax sends nothing: no analytics ping, update check or crash report. Memory and routing plugins touch sensitive material, and default telemetry has drawn scrutiny elsewhere in this ecosystem. The README privacy statement says what is read, what is written and that the meter, compiler, learner and guards make no network call.

### 8.4 Community priors export (D11)

Off by default and built after the 1.0 plan; the schema is reserved now. `/optimax:ledger export-priors --out FILE` writes a local file the user can read first; there is no automatic upload, and how contributions are submitted is a later design. The file holds per-cell aggregates: host, role, task class, tier, exact model and effort, run count, acceptance count and QWC relative to list price. It holds no user id, repository or branch name, path, free text or timestamp finer than a month. A cell is exported only above a minimum run count (proposed 20) and cost values are bucketed, so small cells cannot identify a person or project. The file carries a schema version and the generating Optimax version.

### 8.5 Supply chain

Releases come from the deterministic, allowlisted `build_release.py`, checked by `release_validation.py`; new files must be added to the allowlist. Next: SHA-256 checksums for every archive, signed releases (tool undecided), pinned versions in both marketplaces, and zero third-party Python packages. The stack installer keeps its pinned versions and licence disclosures. Optimax skills never fetch or execute remote content.

### 8.6 Shared-memory risks

Staleness, concurrent overwrites, noise, permission gaps, restricted-content copying and secrets are real. The team design avoids a shared store: it shares aggregates of derived numbers, writes rules through pull requests, adds expiry and provenance, and never copies transcript content.

## 9. Testing and verification

### 9.1 Fixtures and conformance tests

Every supported Claude Code and Codex version has a fixture directory (proposed `tests/fixtures/<host>/<version>/`) with a small synthetic session: main thread, a subagent run, a forked Codex rollout, a compaction and a cache miss. Adding a host version to the support matrix requires its fixture and a green adapter test. Existing suites continue. Proposed additions:

| Test module | Covers |
|---|---|
| `test_meter_claude.py`, `test_meter_codex.py` | Adapters, pinning, refusal, fork de-duplication |
| `test_qwc.py` | Prices, cache rates, long-context rule, speed multipliers, calibration |
| `test_ledger_v2.py` | Schema upgrade, new events, idempotence, mixed-schema sync; shard layout, HLC and skew, dedupe and quarantine, fold determinism under shard permutation, incremental equals full fold, deterministic compaction, migration and legacy-tail import (section 4.15) |
| `test_learner.py` | Golden sequences and properties for the five-run rule and floors; cost fields and pooled priors never move a rung |
| `test_compile.py` | Golden files, dry run, apply, revert, edited-file protection, TOML round trip |
| `test_brief.py`, `test_gates.py` | Brief rendering, acceptance matrix, sampling, agreement |
| `test_plan.py`, `test_contract.py` | Plan card, verdicts, ownership, contract, hooks |
| `test_guards.py`, `test_team.py`, `test_dispatch.py` | Audit findings, output size, purity (SessionStart writes only session state and a heartbeat, runs no git or subprocess); aggregation, rules, expiry; dispatch only on a recorded yes |
| `test_hooks_claude.py`, `test_hooks_codex.py` | Synthetic hook-input fixtures per event and host: router, root-write gate, receipts, Stop gate, self-protection, SessionStart state write |
| `test_loop_guard.py`, `test_user_tokens.py` | At most 2 blocks per turn, then the ledgered `unassessed` failure; every deny text contains the corrected call and the escape, off-first checks, no model-minted tokens |
| `test_false_blocks.py` | The false-block corpus (section 9.7) |
| `test_manifest.py` | Host manifests, version single-source, the root-file guard (kept, not inverted), the T10 probe (a temporary package with a root `plugin.json`; assert the Codex `plugin/read` hook count), Agent Skills validation of `skills/*/SKILL.md`, and the schema check of the skills-only artifact |
| `test_conformance_hooks.py` | Per-release host-drift tests E1 to E3, E5 and E7 (the rewrite, the blocks, hook context, plugin-shipped hooks and the deny rule), and the plugin-delivery test that the router rewrite and the Stop block work when shipped from the plugin (the 0.8 entry gate) |
| `test_overhead_budget.py` | Section 9.6 |

The learner's golden sequences are its specification; changing the rule must change a fixture on purpose.

### 9.2 Nightly canary

Two tiers. Tier one needs no credentials: install the latest host CLIs where possible, run adapter conformance against stored fixtures, and diff published changelogs for log-format or hook changes. Tier two is maintainer-run with credentials: record a short scripted session on the latest versions and assert the meter parses it. Failure opens an issue and flags the support matrix. Credential handling for tier two is open.

### 9.3 Own-workload A/B harness

`/optimax:bench ab` runs a paired comparison on the user's tasks, routing off against on, measured by the meter. Tasks come from a user list with an acceptance check each. Each arm runs in a fresh worktree (the cache is effectively per machine and directory). Arm order is counterbalanced and tasks repeat to estimate variance. For Codex, and Claude Code on an API key, the harness can run the first-party headless command. Whether driving `claude -p` on a subscription from Optimax is permitted is unverified, so there it prints the commands for the user to run and ingests the logs. It includes a cache-hit arm: the same tasks with and without the plugin installed, comparing the cache-hit ratio, which checks Optimax's own footprint (0.8). Output is QWC per accepted task, acceptance, wall-clock, cache-hit ratio and net savings including Optimax's overhead and its enforcement continuations, with a confidence interval. This is the only source of a measured net-savings number.

### 9.4 Public benchmark

| Element | Design |
|---|---|
| Tasks | About 30, stratified between decomposable (review, research, test triage, partitionable writes) and sequential (dependency chain); fixed repositories; hidden executable tests |
| Arms | Sequential (width 1) and the planned width, each with routing off and on: four arms |
| Cache arm | Same tasks with and without the plugin installed, comparing cache-hit ratio |
| Metrics | Billed cost per accepted task (API list price; QWC secondary), acceptance, wall-clock, cache-hit ratio, width outcomes by task type, Optimax overhead |
| Controls | Pinned models and host versions, repeats per arm, pre-registered analysis, published cost summaries |
| Reporting (D12) | Results are reported as measured, with confidence intervals. No numeric success target is set. For acceptance comparisons, the non-inferiority margin is fixed before the first run |

The two strata exist because parallel gains and losses depend on decomposability; a blended number would hide the result that matters. v1 lands in 0.9.

### 9.5 Honest limits

Hosts and tool authors summarize their own savings. Optimax's claim is only what its harness measures, and where host behavior is unverified, the documentation and skill output say so.

**Evidence honesty (deep research, 2026-12-03).** The research produced 934 claims. Of these, 155 claim a saving and 31 of those are verified. Only 2 are independent, and both come from one study of observation masking (arXiv 2611.22238), which found that masking raised cost when cache reads are cheap (independent, verified). No verified, independent measurement of billed cost per accepted task exists, and 514 of the 934 claims never received a verifier verdict. Every saving figure in this design is therefore a hypothesis for the 0.8 own-workload A/B, and none is a promise. The enforcement evidence has its own limits: single runs, one model pair, lab evidence on Claude Code only, Codex evidence from documentation plus one run, plugin delivery of the rewrite and the Stop block untested, and managed policy untested. The research's scores are model judgements; no human reviewed individual verdicts.

**Methodology pointer.** Seven research lanes ran on one brief without seeing each other, plus two dedicated studies: T9 (enforcement, with local experiments) and T10 (plugin manifest). Findings were deduplicated, verified across model families (each worklist item was checked by the other family), adjudicated, scored on a six-criterion rubric and demoted by code gates when they lacked verified evidence. The method, counts and limitations are in section 9 of the deep research report (project files, 2026-12-03). The control-plugin study is in project files: `optimax-next/d20/control-plugin-study.md`, with the audit it answers in `optimax-next/d20/advisor-d20-audit.md`.

### 9.6 Overhead budget in CI

`test_overhead_budget.py` fails the build on any breach. Targets are proposals to be fixed from a measured baseline in 0.8.

| Item | Measure | Today | Proposed 0.8 target |
|---|---|---|---|
| `SKILL.md` | Words | about 3,700 | about 1,000; the ceiling is fixed from the measured result |
| `policy.md` | Words | about 4,800 | at most 2,500 |
| `calculator.md` | Words | about 6,500 | at most 3,000 |
| Skill descriptions | Estimated tokens, all three skills | to be measured | ceiling from baseline |
| SessionStart output | Characters and tokens | to be measured | under the Codex cap |
| Hot-path hook latency (root-write gate, `PreToolUse`) | p95 wall-clock | to be measured | under 150 ms |
| Spawn, Stop and SubagentStop latency | p95 wall-clock | to be measured | under 1 s |
| Ledger append (shard lock, tail read, `O_APPEND`, fsync) | p95 wall-clock | not applicable | at most 20 ms |
| Ledger fold | Wall-clock at 100k rows | not applicable | cold rebuild at most 2 s; fold at most 1 s; warm incremental fold at most 50 ms |
| Hook latency, all other hooks | Wall-clock | to be measured | ceiling from baseline |
| Injected text | Characters | to be measured | SessionStart state block at most about 1,500; deny reason under 300; `systemMessage` one line |
| Brief template | Words | none | fixed ceiling |
| Uninstall | `compile --revert` restores everything | not applicable | test passes |

### 9.7 False-block corpus and the enforcement release gate

Strict gates are only acceptable if they almost never block legitimate work. The corpus is a set of real sessions (the maintainers' own, and consented others) replayed through the gates offline. Each session is reduced to hook-input fixtures with content removed, since real transcripts hold prompts, code and secrets, and only the content-free fixtures and labels are kept in the repository. Each blocked call is labelled legitimate or not by a person. Target: near-zero false blocks, with a fixed definition of "near-zero" and a pre-registered labelling rule decided before the first replay. 0.8 does not release until the corpus meets it. This is an internal release gate, not a public numeric commitment (D12). The corpus also tunes the small-edit allowance, the Bash audit list and the MCP write matcher, and it runs again whenever a host version or matcher changes. Loop-guard tests, latency tests and per-event fixtures per host sit beside it (section 9.1).

## 10. Release plan

| Release | Theme | Components | Exit criteria |
|---|---|---|---|
| Prerequisite | v0.7.0 baseline, then v0.7.1 | Stack reduced to Graphify, LeanCTX, agentmemory; RTK and Context Mode removed. v0.7.1 shipped policy v5: the Fable ladders (D17) and the `design` tier (D18) | Three OSI tools; stack tests green; v5 checked in `ladder.py` |
| 0.8 "Routing you can't skip" (internal theme; public copy "routing that is never skipped silently") | Learned routing that is never skipped silently, with the meter alongside | Per-role compiled routing (`compile` dry run, apply, revert), delegation brief, model read-back (first from PostToolUse on `Agent`), advisor yield and read-only audit, cache-stable layout lint, meter (both hosts) with QWC estimate and status-line segment, ledger v2 fields and accepted-outcome definition. **Enforcement (D13), Claude Code:** spawn router (matcher `Agent`; always `allow` with `updatedInput`), the advisor gate at spawn, SubagentStart and SubagentStop receipts, Stop and SubagentStop gates blocking by default with a loop guard of 2 blocks per turn, user-only off, self-protection, root-write gate strict by default (allowance of at most 1 file and 10 lines per phase, logged; `/optimax:direct`), status line, the takeover registry and SessionStart takeover block, `/optimax:audit` with the compliance rate and the enforcement-layer report. **Codex:** partial/audit with the parity table. **Packaging (D14, decided alongside):** CI probe and a `build_release.py` guard against a root `plugin.json` (the existing guard stays), `homepage`, `repository` and `license` in the Codex manifest, Agent Skills validation. **Ledger concurrency (section 4.15):** per-session shards, HLC `event_id`, idempotent hook writes, fold with projection cache, push rebase-retry, Stop pushed-offset marker, and migration gated by `min_version`; it is a precondition for hooks writing rows. **Dogfooding lessons:** one-step `on` with user and ledger inference in cloud sessions, automatic sync, `SKILL.md` cut to about 1,000 words. Slimmer policy docs with word budget, overhead CI, own-workload A/B with a cache-hit arm, submission to both official marketplaces | Routing compiles and reverts on both hosts; read-back confirmed in fixtures; meter shows numbers on both hosts; overhead tests green; the false-block corpus shows near-zero false blocks (section 9.7); hook latency under budget; **the plugin-delivery entry gate passes: the router rewrite and the Stop block work when shipped from the plugin, not only from project settings (section 4.13)**; the hook-input verification items that the gates depend on are confirmed (section 11.1); the ledger concurrency tests and latency budgets pass (section 4.15); CI probe and build guard green |
| 0.9 "Learn and plan" | Routing that proves itself, parallelism with limits | Learner conformance suite on ledger v2 data, test gate wired to the ledger, plan card (verdict, width, ownership check) and contract file (read-heavy first), advisory budget guard (hard stop in the spawn hook), public benchmark v1, off-rung derivation in learner conformance, `/optimax:compact`, quarantine in `/optimax:audit` and `/optimax:team aggregate` over shards (section 4.15), and the enforcement extras: opt-in `/optimax:ci` backstop (a required CI check), the optional strict `optimax-orchestrator` profile and the team `TaskCompleted` gate (proposed placement), managed-policy templates (GA in 1.0), Codex enforcement after its entry gate (section 4.13), and the skills-only `optimax-agent-plugins` artifact (D14, decided alongside). Width and ownership enforcement at spawn | Conformance green; mismatches counted; plan card tests green; first benchmark run done; the Codex four-step entry gate passed, or Codex ships without routing enforcement |
| 0.10 "Team and cross-host" | Shared learning, two plans | Git aggregation and pooled priors (reporting only), team rules in native files, headroom view with opt-in dispatch, community-priors export schema (opt-in, off), learned width per task type, the `ExitPlanMode` plan gate (after verify item 7), and a Codex manifest re-probe (section 4.14) | Deterministic aggregation over shards; rules carry provenance and expiry; no dispatch without a recorded yes |
| 1.0 | Evidence | Benchmark and A/B results reported as measured, schema 3 frozen including `event_id` and `hlc`, shard server protocol spec published (not built) with a shared fixture conformance suite, support matrix pinned, managed-policy templates GA with tamper checks, enterprise and Cowork tier docs, a red-team bypass suite, and a single root manifest only if Claude Code reads one | Results published; tests green on the pinned matrix |

**Placement of enforcement.** Enforcement is part of the 0.8 headline and fits D10, because the spawn hook is the router. If 0.8 scope has to give, move the own-workload A/B and the marketplace submission, not enforcement. The Codex gap is stated in the release notes and the parity table (section 4.13).

**Deep research learn-from items by release.** Each item's measurer is in the section named. None is a proven saving, and none carries a headline number.

| # | Item | Section | Release |
|---|---|---|---|
| 1 | Cache-stable layout lint, plus a cache-hit arm in the A/B harness | 2.4, 4.9, 9.3 | 0.8 |
| 8 | Ownership map and shared interfaces first in the contract | 4.7 | 0.8 |
| 5 | No new tests unless asked (implementer agent line) | 4.5 | 0.8 |
| 6 | Dependency-aware width | 4.7 | 0.9 |

Rows 2, 3, 4, 7, 9, 10, 11 and 12 were dropped or folded in under D20 (host-agent techniques the hosts already cover).

**Deferred or cut:** the commit trailer, Optimax-run gates (`gate run`), a local-executor accounting rule, automatic cross-provider dispatch as a default (it needs a per-project opt-in), a local-model rung, an admin report, a self-hosted sync server, the explore-to-Haiku override as default, a blocking PreModelSwitch, Cowork control features until per-subagent model control is verified, plugin mods as a default, the Agent Plugins 1.1.0 portable hooks (watch only) and any single-manifest promise before 1.0.

**Never rebuilt:** subagents, worktrees, parallel runners and workflows, agent teams, host memory stores, the Claude advisor, running or scheduling the agents themselves, a UI, a proxy or gateway, a separate CLI.

## 11. Open questions and verification list

Design questions:

1. **Mixed-version teams.** How the minimum-version field interacts with `sync` and `reconcile`, and what an older controller does with a schema 3 file.
2. **Effort read-back.** Are `effort_source: requested` rows eligible, given today's stricter rule? The subagent's `effort.level` hook field is a second signal (section 4.4).
3. **Cell sparsity.** The task-class taxonomy and its mapping to tiers.
4. **Advisor learning.** Attributing an accepted outcome to the preceding advice.
5. **Late-signal horizon.** The value of N, and how long acceptance stays provisional.
6. **Compiled-config location** on Claude Code, and collision rules.
7. **Release signing** mechanism.
8. **Canary credentials** for the second tier.
9. **Answered by D20: the host's own plan is the input.** (Was: plan card handoff.)
10. **Skill command names.** Final names for the Claude Code and Codex forms.
11. **Phase boundary and allowance.** What counts as a "phase" for the small-edit allowance and for `/optimax:direct` (proposed: one user request, between two UserPromptSubmit events), and the final numbers, which the false-block corpus must set.
12. **One-step `on` in cloud and ephemeral sessions.** Which sources the hook uses to infer the user and the ledger path, how stable that identity is across sessions, and how the inference is disclosed.
13. **Closed by D20: no trailer.**
14. **Automatic sync consent.** Whether the once-per-session publication notice is enough when sync turns on without a model-run step, particularly in cloud sessions that push on the user's behalf.
15. **Learning from unenforced rows.** The enforcement level lets learning "weight or exclude" rows. D9 keeps the five-run rule as is, so only exclusion fits; weighting would need a decision.
16. **Orphan-run noise floor.** How many `orphan` reservations from workflows, `/batch` and forks are normal, and how the audit avoids alarming on them.
17. **Codex hooks under a root manifest.** Tested on 0.172.0: a root 1.0.0 manifest returned no hooks and no MCP servers in every case tried. Open: whether a newer Codex loads hooks declared under `extensions.com.openai`, which is the 0.10 re-probe (section 4.14).
18. **Release placement of extras.** `/optimax:ci`, the strict `optimax-orchestrator` profile and team gates are placed in 0.9 here; the source design did not fix their release.
19. **Fable 5.2 on the ladders.** Decided as D17 and implemented in 0.7.1 (section 4.3): Fable rungs sit on both Claude ladders, and the pinned track is superseded. The mapping of tracks on removed rungs is settled. Open: the API advisor pairing for a Fable executor, and a re-check of Fable 5.2 pricing.
20. **Ledger concurrency details.** The open verify items in section 4.15: GitHub's `merge=union` behaviour, stable hook IDs for idempotency, flock and `O_APPEND` on WSL drvfs and network filesystems, rows per session for compaction sizing, and session ID uniqueness across resume and fork.
21. **Design Ladder classification. Decided 2026-12-02 (decision card).** Visual design work is UI, web pages, slides and deck visuals, images and illustrations, and design systems; prose and code stay on the ordinary tiers (section 4.3, D18).
22. **business_doc tier. Decided 2026-12-02 (decision card); implemented in 0.7.4 (PR 39).** The tier is merged into `design` by D19 (policy v6, section 4.3). A track at its old floor drops to the design floor; a higher-earned rung is kept.
23. **Haiku-floored tiers on large prompts.** Whether `low` and `medium` cells with a large expected prompt start one rung higher or accept the price of Haiku above 100,000 tokens. Left open for the learner; no decision is made (section 4.3).

Verification items from the research (check against primary pages before building):

| Item | Why it matters |
|---|---|
| Codex cloud concurrency limits | Width caps on cloud tasks |
| Codex OTel metric and event names | Whether OTel can replace rollout parsing |
| Codex fork rollout marker | De-duplication key |
| Codex prompt-cache and cache-write behavior | Cache-miss accounting |
| Tool-result clearing settings, both hosts | Whether native clearing makes a stack tool redundant |
| MCP output caps; Read and Bash output limits | Context-stack claims |
| Cowork per-subagent model and effort control | Control features beyond coding |
| ChatGPT agent and Work quotas | Meter and headroom outside coding |
| Numeric Claude plan limits; cache-read discount in quota | QWC calibration assumptions |
| Hook-readable window percentages | Automatic calibration |
| `SubagentStop` and `TaskCompleted` input; `additionalContext` on Codex `SubagentStart` | Contract refresh and injection |
| JSONL fields for subagent linkage and effort | Transcript attribution |
| Plugin agents directory behavior and precedence | Compiler location |
| `agent.spawn` plugin mod hook | A possible native routing point |
| Plugin delivery of the router rewrite and the Stop block | The 0.8 entry gate (section 4.13) |
| Codex trusted-hook rewrite (four-step test) | The 0.9 entry gate for Codex enforcement |
| Several `Agent` calls in one auto-mode response | Whether a hook-changed call causes later denials |
| Auto-mode retry path, interactive denial text | What the model does after a refusal |
| `acceptEdits` mode; interactive trust dialogs | Whether they behave as default and `-p` mode |
| Stop cap behaviour on newer versions | The loop guard's ceiling |
| Teammate and resume coverage | Gaps in the spawn hook |
| Haiku large-prompt cells | Rung choice and cost for low and medium tiers |
| Whether Codex reads `.claude-plugin` | One package for both hosts |
| Whether third-party orchestration of `claude -p` is allowed under Anthropic's terms | Dispatch transports and A/B harness |
| Time-of-day quota effects | Scheduling advice (not used) |
| Built-in `Explore` default model | Router floor |
| An Agent `isolation` parameter | Worktree choice |
| PostToolUse Bash exit status | Gate recording |
| Codex built-in agent roles | Generated agents |
| Codex trust-hash scope | Documented as the hook plus bundled scripts, keyed by position; confirm on the pinned version |
| Path-scoped deny rules and tool definitions | Cache safety |
| Whether plugins can ship permission rules | Self-protection |
| `maxTurns` frontmatter | Turn caps |
| How a host `/review` run is visible to hooks | Independent assessment |

**Control-plugin study experiments** (project files: `optimax-next/d20/control-plugin-study.md`, section 6; each condition at least 3 runs on 2 models and the pinned host versions; written CP-E1 to CP-E10 here to avoid a clash with the earlier lab experiments).

- CP-E1: auto-mode regression, `allow` against a bare Agent rewrite, on each release; count refusals and dropped subagents.
- CP-E2: cache cost by channel (PreToolUse and PostToolUse `additionalContext`, deny reason, Stop `additionalContext`, SessionStart).
- CP-E3: duplication rate with and without the SessionStart T1 notice.
- CP-E4: `agent.spawn` mod: sets effort, fires for workflow agents, avoids the auto-mode refusal.
- CP-E5: deny-text A/B: JSON deny against exit 2, with and without the literal call and the "same call fails again" line.
- CP-E6: precision and recall of the Stop fingerprint on seeded Bash and subagent writes.
- CP-E7: false-block corpus of 50 or more real sessions through each gate.
- CP-E8: Codex `spawn_agent` hook coverage under multi-agent v1 and v2, and whether `model` and `reasoning_effort` exist in the schema.
- CP-E9: rewrite conflict with a second plugin that rewrites Agent `isolation`; confirm read-back flags it.
- CP-E10: overhead net of savings, Optimax inert against active.

The research read vendor pages through a summarizing fetch, so negative findings mean "not present in the pages read". Re-check every numeric limit and version floor against the primary page before encoding it.

### 11.1 Enforcement and manifest: verify against primary documents before building

1. Claude hook input `agent_id` and `agent_type` on tool events fired inside subagents, and absent at root. The research did not test this, and the root-write gate depends on it.
2. Resolved for Claude Code: the matcher is `Agent`, and `updatedInput` set `model` and `effort` in tests on 2.1.326 and 2.1.334. The `run_id` prompt prefix is dropped: the rewrite touches only `model` and `effort`, and read-back joins by `agentId`. Still open: the Codex `spawn_agent` equivalent.
3. Whether PreToolUse fires for workflow `agent()`, `/batch`, fork (`/subtask`) and teammate spawns, and whether SubagentStart fires for all of them.
4. SubagentStop and TaskCompleted input: final message, agent transcript path and `agent_id`.
5. Tested for Claude Code: a Stop and a SubagentStop block continue the work (from project-settings hooks). Still open: plugin delivery, `stop_hook_active`, and Codex block semantics. The Claude Code cap resets on each tool call and Codex has no cap, so Optimax's counter is the bound.
6. Whether UserPromptSubmit fires for typed slash or skill commands and shows the raw text, and `disable-model-invocation` for plugin skills.
7. Whether `ExitPlanMode` is hookable.
8. Whether a native `advisor` call is visible to any hook or to the transcript (for yield detection).
9. Whether plugins can set `statusLine` and the settings `agent` key, and how main-thread agent `disallowedTools` behave, including the system-prompt effect.
10. Managed settings: force-enabled plugins, `allowManagedHooksOnly`, and whether users can be stopped from setting `disableAllHooks`.
11. The `agent.spawn` mod hook: availability and fields.
12. Codex:
    - whether PreToolUse covers `apply_patch` and the spawn-agent tool,
    - `updatedInput` on spawn (model and reasoning effort),
    - the root versus subagent field,
    - Stop blocking,
    - managed hooks through `requirements.toml` and the trust bypass,
    - hook behavior in Codex cloud tasks,
    - the exact output cap.
13. Whether a hook timeout or a non-2 error is non-blocking on both hosts (the fail-open assumption).
14. Dropped under D20 (no commit trailer).
15. That deny reasons and `systemMessage` are message-layer and cache-safe.
16. Whether Codex, on the latest version, loads hooks declared under `extensions` or a vendor namespace when a root `plugin.json` exists (0.172.0 did not load `hooks/hooks.json` with a root file).
17. Whether Claude Code accepts `hooks` and `agents` paths in a manifest that point outside the default directories, without double-loading.
18. The Agent Plugins 1.0 schema's treatment of unknown top-level keys and of `extensions` keys, against the published schema.
19. Plugin delivery of the router rewrite and of the Stop block on Claude Code (the 0.8 entry gate).
20. The Codex four-step trusted-hook test (the 0.9 entry gate, section 4.13).

### 11.2 Enforcement risks

- **Hostility and false blocks.** Mitigated by the allowance, `/optimax:direct`, the loop guard and the false-block corpus.
- **Hook latency.** Mitigated by narrow matchers, stdlib-only hot paths and CI limits.
- **Host input-schema drift.** Hook fields change between versions; pin them in the support matrix and canary them.
- **An enforcement gap on Codex and cloud.** The parity table states it, and marketing must not hide it.
- **Orphan-run noise.** Workflows, `/batch` and forks create orphan reservations that can swamp the audit.
- **Trust re-prompts on every Codex update.** A changed hook hash needs re-trust; per-host hook files limit the blast radius, but a thin launcher does not preserve trust.
- **Root-manifest hook loss on Codex.** Section 4.14: a root manifest returned no hooks on 0.172.0, so none ships in a Codex-facing package until the probe passes.
- **Enforcement cost.** Each Stop or SubagentStop continuation is an extra model turn, and no run measured its cost. The loop guard of 2 blocks per turn, the ledgered enforcement overhead and the `audit` opt-out limit it. A deterministic check can still misfire: a turn that legitimately needs no row costs up to two extra turns, and a junk row could satisfy the check (untested).
- **Defeated enforcement.** Host caps, trust prompts and user settings can defeat enforcement outside managed policy (section 4.13).
- **Ledger concurrency.** A late shard can shift a derived rung move (shown by `/optimax:explain`); a migrated repository locks out 0.7 controllers by design; flock and `O_APPEND` are unverified on WSL drvfs and network filesystems; hook ID stability decides whether idempotency works (section 4.15).

## 12. Decision references

D1 to D12 were confirmed by the owner on 2026-12-02. D13 and D14 were typed by the owner the same day. D13 was refined on 2026-12-03 with the T9 findings, which changes no part of the owner's intent. D14 was typed by the owner on 2026-12-02 and revised to 'alongside' on a decision card after the T10 lab tests. D15 was decided by the owner on a decision card the same day. D16 was made by the Orchestrator on Advisor advice and has not been put to the owner. D17 was decided by the owner on a decision card the same day, supersedes the pinned-track recommendation in section 4.3, and was implemented in 0.7.1. D18 was typed by the owner the same day, with its Codex start chosen on a decision card, and was implemented in 0.7.1. Its classification was decided on a decision card on 2026-12-02. D19 merged `business_doc` into `design` on a decision card the same day; policy v6 is implemented and released in v0.7.4 (PR 39). D20, the host-first charter, was typed by the owner on 2026-12-02.

| ID | Chosen option | Status | Rationale | Components affected |
|---|---|---|---|---|
| D1 | Users: Claude Code and Codex for any work; Cowork and ChatGPT later via the same plugin format; control coding-first, meter and advice for all work | Decided 2026-12-02 | Most agent use is not coding, but outcomes are only checkable where tests exist | Meter, Learner (task classes), Compiler, Host matrix |
| D2 | One cost unit showing API dollars and subscription quota (QWC) | Decided 2026-12-02 | Subscription users cannot act on dollars | Meter, Ledger v2, Headroom |
| D3 | Teams git-native first; self-hosted sync server designed, built later | Decided 2026-12-02 | Fits the append-only ledger with no new infrastructure | Team, Ledger v2 |
| D4 | Plugin only: skills, hooks and generated native agent config; no separate CLI; skill commands (proposed `/optimax:meter`, `$meter`) backed by stdlib scripts; no daemon, proxy or UI | Decided 2026-12-02 | One packaging path for both hosts, cache-safe | All components, Release plan |
| D5 | Yield to the native advisor when `advisorModel` is set; Optimax Advisor otherwise and on Codex | Decided 2026-12-02 | Two consult paths would double-bill | Advisor yield, Guards, Compiler |
| D6 | Cross-provider dispatch is opt-in with confirmation, first-party transports only, automatic only if a project opts in; in 0.10 with the headroom view | Decided 2026-12-02. Reconfirmed under D20 on 2026-12-02 (decision card): Optimax keeps `/optimax:dispatch`. | Moves bounded work to the plan with headroom without touching subscription credentials | Headroom and dispatch, Meter, Release plan |
| D7 | Evidence-gated width: a plan card (task graph) with ownership, verdict, width and rung per node; independent parts only, usually 3 to 5 workers; width learned per task type; the host executes. The host decomposes; Optimax adds verdict, width and ownership (D20). | Decided 2026-12-02 | The parallel effect flips sign by task type, and parallel writers are the failure frontier | Plan card, Contract file, Brief, Compiler |
| D8 | No document tool; the stack stays at three; document context relies on Graphify's document mapping, which calls an LLM to index documents | Decided 2026-12-02 | Keeps the stack small | Context stack manager |
| D9 | Keep the five-run rule; cost and read-back data feed the meter and reports, not rung moves; tier floors and per-role agents kept | Decided 2026-12-02 | The existing rule is simple and tested | Learner, Ledger v2, Gates |
| D10 | Lead with routing; the meter supports and proves it | Decided 2026-12-02 | Routing is the core job and the meter shows it paid | Compiler, Brief, Meter, Release plan |
| D11 | Community priors: opt-in export of anonymized aggregate cells; schema reserved now, built later, off by default | Decided 2026-12-02 | Helps sparse cells show context without breaking the no-telemetry principle | Ledger v2, Security |
| D12 | Neither a public success bar nor a public yield pledge; avoiding redundancy with the hosts, regular redundancy-map review and evidence-based tool curation are internal design principles; success is tracked and reported without a numeric target | Decided 2026-12-02 | Keeps the measures and principles without a public pledge | Benchmark, Context stack manager, Release plan, Meter |
| D13 | Enforcement: agents cannot skip Optimax instructions, using every mechanism available. Hooks automate bookkeeping (activation, reservation, rung, receipts, checkpoints) and block only at a few choke points (a parallel spawn over the plan width or with write paths overlapping a live writer, large root edits, high-tier spawn without Advisor, Stop with unassessed runs or unpushed rows, writes to control files, model-run off). Root-write gate strict from 0.8 (at most 1 file and 10 lines allowed and logged; user `/optimax:direct`), gated on a near-zero false-block corpus. Codex ships partial/audit with a parity table. Only the managed tier is truly can't-skip. Internal headline theme of 0.8, "routing you can't skip"; public copy "routing that is never skipped silently" (Orchestrator choice). **Refined 2026-12-03 from T9:** Stop and SubagentStop block by default, bounded by at most 2 blocks per turn and then a ledgered enforcement failure, with `audit` mode as the documented opt-out; the spawn hook returns `allow` with `updatedInput`; 0.8 has an entry gate (the rewrite and the Stop block must work when shipped from the plugin); managed templates in 0.9, GA in 1.0 | Decided 2026-12-02 (typed by the owner); refined 2026-12-03 from T9, with no change to the owner's intent. Amended by D20 (decision card, 2026-12-02): a missing role/tier header defaults to the role floor instead of blocking; the commit trailer is dropped. | Compliance is free and skipping is never silent; the compliance rate is the honest claim. Only managed policy is can't-skip, and D12 rules out public pledges | Enforcement (new), Router, Learner eligibility, Ledger v2, Stop and guards, Release plan, Tests |
| D14 | Manifest. **"Alongside" (decided):** host manifests (`.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`) stay authoritative and no root `plugin.json` ships in the main package. The Agent Plugins 1.0 manifest ships only in a separate skills-only artifact, `optimax-agent-plugins`, in 0.9. 0.8 adds a CI probe and a `build_release.py` guard against a root file (the existing guard stays), `homepage`, `repository` and `license` in the Codex manifest, and Agent Skills validation. 0.10 re-probes Codex; 1.0 collapses only if Claude Code reads a root manifest; no single-manifest promise before 1.0. The `alo-labs/agent-plugins` marketplace is unchanged. History: originally (2026-12-02, typed by the owner) a root `plugin.json` as canonical, a generated Claude Code shim and `.codex-plugin` only for older Codex, shipping in 0.8 | Decided 2026-12-02 (typed by the owner; revised to 'alongside' on a decision card after the T10 lab tests). | Use the cross-agent standard (the owner's intent), shipped where hosts read it. The T10 loader probe found that Claude Code 2.1.326 ignores a root manifest and that Codex 0.172.0 loads its skills but returns no hooks and no MCP servers, so a canonical root file would hide Optimax's hooks on Codex. Hooks are not portable in 1.0, so enforcement stays per host. The build guard stays until the probe passes (section 4.14) | Manifest and packaging, Release plan, Host matrix, Tests |
| D15 | Root-write gate default: Strict from 0.8. Large edits by the main agent are blocked; edits of at most 1 file and 10 lines per phase are allowed and logged, and a user-typed `/optimax:direct` gets through. 0.8 is not released until the false-block corpus of real sessions shows near-zero false blocks. | Decided 2026-12-02 (owner, on a decision card). Amended by D20 (decision card, 2026-12-02): root shell writes are recorded through the Stop working-tree fingerprint, not blocked; file-edit tools stay strict. | The owner asked for every enforcement mechanism; testing against the false-block corpus before release limits user friction. | Enforcement, Release plan, Tests |
| D16 | Ledger concurrency: per-session shards. Append-only shards under `model-perf/<user>/<yyyy-mm>/<session>.csv`, HLC `event_id`, `shard_seq` and a seal row, dedupe by `event_id`, conflicting natural keys quarantined; per-shard lock with `O_APPEND` and fsync; sync stages only own shards and retries a rejected push up to 3 times after fetch and rebase; fold-time rung derivation with the five-run rule unchanged (D9); legacy CSV frozen as genesis, gated by `min_version`; core in 0.8 | **Made by the Orchestrator on Advisor advice, not decided by the owner.** The owner can overturn it | Concurrent writers are the normal case once hooks write rows (D13), and the 0.7 single-file design loses data under contention | Ledger v2, Learner, Team, Enforcement, Release plan, Tests |
| D17 | Fable ladder: above Opus 5.5 Medium both Claude ladders continue, Fable 5.2 Medium, Opus 5.5 XHigh, Fable 5.2 High. Executor: Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High, Opus High removed. Advisor: Opus Medium > Fable Medium > Opus XHigh > Fable High, Opus High and Opus Max removed. Advisor context floors Medium 0, High 1, Super High 2; executor tier floors unchanged by index. Policy v5 keeps lower step indices and Codex lineage; each retired Claude track starts a fresh epoch at the mapped rung (Opus High to Opus XHigh; Advisor Opus Max to Fable High). The pinned track is superseded. | Decided 2026-12-02 (typed by the owner; scope chosen on a decision card). Implemented in 0.7.1 (policy v5) | Fable 5.2 costs about 2x Opus 5.5 per token. The five-run rule (D9) is unchanged, so a struggling cell can climb to Fable automatically. The Fable executor and advisor pairing is a verify item (section 4.3). | Learner, Compiler and router, Ledger v2 (epoch), Advisor, Release plan, Tests |
| D18 | Design Ladder: a separate Executor tier `design` for visual design work (classification decided 2026-12-02 by decision card), alongside `low`, `medium` and `high`, with its own score tracks under the five-run rule. Claude starts and floors at Opus 5.5 Medium: Opus Medium > Fable 5.2 Medium > Opus 5.5 XHigh > Fable 5.2 High. Codex starts and floors at Sol High: Sol High > Sol XHigh > Sol Max. Implemented in 0.7.1 in policy v5 with D17. Classification (UI, web pages, slides and deck visuals, images and illustrations, design systems; not prose or code) was decided 2026-12-02 by decision card. `business_doc` was merged into `design` by D19. | Decided 2026-12-02 (typed by the owner; Codex start chosen on a decision card). Implemented in 0.7.1. Classification decided by decision card; `business_doc` merged by D19 (section 11) | Keeps visual design scores apart from prose and code tracks. The five-run rule (D9) is unchanged. | Learner, Compiler and router, Policy v5, Release plan, Tests |
| D19 | business_doc merged into the Design Ladder: the `business_doc` Executor tier is retired. Final business-document generation (PDF, Word, decks) uses `design`: Claude starts and floors at Opus 5.5 Medium (4), as before; Codex starts at Sol High (4), down from Sol XHigh (5). Policy v6 migrates existing `business_doc` tracks to `design` with a fresh epoch, reason `policy_migrated`: a track at its old floor drops to the design floor (Codex Sol XHigh to Sol High), a higher-earned rung is kept, and an existing `design` track wins over a migrated one; v1 to v5 rows stay readable. | Decided 2026-12-02 (decision card). Implemented and released in v0.7.4 (PR 39) as policy v6 | One track for visual final deliverables, instead of a separate tier. | Learner, Compiler and router, Policy, Release plan, Tests |
| D20 | **Host-first charter.** Optimax does not do what Claude Code or Codex already does. It instructs, guides and enforces outcomes in the host agent's work through the host's own documented features (agent definitions and their frontmatter, skills, hooks, settings, rules files, and the native plan, task and review tools), and it never does the host's work itself. Every Optimax mechanism is one of three kinds. **Enforce:** a hook sets, blocks or records an outcome. **Guide:** text or configuration delivered through a host-native channel. **Takeover:** Optimax owns a responsibility the host would otherwise hold. Every takeover is listed in one registry and announced to the host agent at session start and at the point of use, with what the host must not do in parallel and how conflicts resolve. The order is: the user, then managed policy, then the host's permission system, then the project's instructions, then Optimax, then host defaults. An instruction that is critical to an outcome is enforced by a hook; anything not enforced is advisory and is never claimed as enforced. Enforcement is not friction, but it must be pleasant: a silent rewrite or default is preferred to a block, a block gives one short reason with the exact next step, and repeated blocks are bounded. Techniques meant for the coding-agent layer are adopted only where evidence shows that host agents commonly miss them, and then only as guidance through a host channel. Redundancy with the hosts is reviewed every release against the redundancy map. | Decided by the owner (typed on 2026-12-02 as a charter). LeanCTX functions that duplicate host built-ins are off by default under this charter, decided on a decision card on 2026-12-02. | Avoids duplicated effort, contradiction and friction with the host; makes takeovers explicit; keeps enforcement for critical outcomes. D20 turns D12's internal "avoid redundancy" principle into a binding design rule; it is still not a public pledge. | Brief, Plan card, Compiler, Gates, Guards, Enforcement, Context stack, Dispatch, Release plan, Redundancy map |
