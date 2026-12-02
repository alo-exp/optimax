# Optimax architecture and design

**Status:** Design for the version after v0.7.0, 2026-12-02. Decisions confirmed 2026-12-02.

**Audience:** contributors implementing releases 0.8, 0.9, 0.10 and 1.0. **Maintainer:** [Ālo Labs](https://alolabs.dev). **Licence:** MIT.

## 1. Summary

Optimax is an exokernel for AI agents. The agent host (Claude Code or Codex) is the mechanism: it spawns subagents, picks models, compacts context, stores memory and writes logs. Optimax is the resource policy on top. It measures what the host did, learns what works on the user's own tasks, and compiles that knowledge into static artifacts the host already reads: agent definitions, a delegation brief, rules files and recommended settings. The host decides and executes. Optimax is never a runtime, proxy, daemon or user interface.

This is an evolution of the current code. The event-sourced CSV ledger, activation and consent machinery, instruction audit, work-breakdown helper, context-stack installer and deterministic release build all stay. Optimax ships as a plugin only: skills, hooks and generated native agent configuration, with standard-library Python scripts behind its skill commands. There is no separate `optimax` command-line program (D4). The design adds:

1. A **compiler** that generates per-role agents for both hosts, with dry-run diff, revert and model read-back. This is the headline of the next release.
2. A **delegation brief** and an **accepted-outcome** definition: executable gates first, independent review second.
3. **Advisor yield** and **guards**: a read-only audit of settings that defeat routing, plus advisory budgets.
4. A **meter** that turns host logs into list-price dollars and quota-weighted cost (QWC) on both hosts, with no configuration and no writes. It runs alongside routing and shows what it saved.
5. A **ledger v2** (CSV schema 3) recording what actually ran, what it cost and whether the result was accepted, without reinterpreting history.
6. The existing five-run **learner**, kept (D9), with tier floors and per-role agents. Cost data feeds the meter and reports, not rung moves.
7. A **plan card** (task graph) and a shared **contract file** for parallel work: only independent parts with clear file ownership run in parallel, dependent work stays sequential (D7).
8. **Team sync** through git, with pooled priors for reporting and rules written into native files.
9. A **headroom view** with opt-in cross-host dispatch (D6) and an **overhead budget** enforced in CI.

Success is tracked, not promised (D12). Section 9.4 lists the measures reported from benchmarks and A/B tests, with no fixed numeric target and no public pledge. Avoiding redundancy and friction with the hosts is an internal design principle (section 2.1).

## 2. Design principles and constraints

### 2.1 Principles

1. **Measure and compile, do not execute.** Optimax reads logs and writes small static files. It does not spawn agents, switch the session model or intercept traffic.
2. **Yield to the host.** Optimax avoids redundancy and friction with Claude and Codex. When a host ships an equivalent feature, Optimax steps aside in design and measures the native one, and the redundancy map is reviewed regularly. It stays a neutral auditor: did `opusplan`, the native advisor or workflows save money on this user's tasks? Tools in the default stack are curated on evidence. This is an internal design principle, not a public commitment (D12).
3. **Evidence over folklore.** A routing decision needs an observed model, an observed cost and an accepted outcome.
4. **Consent before any write.** Reading is free. Writes outside Optimax's ledger and derived caches need a recorded yes, shown first as a diff. Consent is per user and never read from a repository file.
5. **Stay thin.** Optimax's own footprint has a CI budget. A feature with zero or negative net savings is dropped.

### 2.2 Exokernel mapping

| Resource | Mechanism (host) | Policy (Optimax) |
|---|---|---|
| Process | Subagents with `model` and `effort`, per-invocation overrides, Codex custom agents and `[agents]`, worktrees, concurrency caps, workflows, agent teams | Which role gets which rung, when not to delegate, the task graph and how wide, when to stop dispatching |
| Context | Compaction, deferred MCP tools, output limits, hook caps | Which context tools earn their cost, an audit of config that inflates context, a short brief |
| Memory | Claude auto memory, `CLAUDE.md`, `AGENTS.md`, `.claude/rules/`, Codex Memories | Scope for the cross-host memory tool, team rules written into files the host loads |
| Accounting | `/usage`, `/status`, OpenTelemetry, session logs | One normalized meter, cost per accepted task, Optimax's own overhead |

The plain-language tagline is: the right model for every step, and the right width for every task.

### 2.3 Constraints

| Constraint | Rule |
|---|---|
| Language | Pure Python standard library, 3.9 or later. `tomllib` exists from 3.11, so every TOML read or edit is guarded (as `stack_toml.py` already does) and degrades to printing a snippet. |
| Footprint | No daemon, proxy, gateway or UI. No network in the meter, compiler, learner or guards. Network is used only by the existing context-stack installer and git sync, both consented. |
| Hooks | Command hooks only; Codex runs only `command` and `mcp_tool` handlers. Output stays under the stricter host cap (section 4.9). |
| Licence | MIT core. Only OSI-approved licences in the default stack and required dependencies. Avoid AGPL, PolyForm Non-Commercial, Elastic and Commons Clause. |
| Telemetry | None (section 8.3). |
| Packaging | One plugin for both hosts using `SKILL.md`, plugin manifests and hook files. Everything ships as skills, hooks and generated native agent config; there is no separate CLI. Cowork and ChatGPT follow later through the same format; control features stay coding-first until per-subagent model control is verified there (D1). |

### 2.4 Cache safety rules

At Opus 5.5 and Sonnet 5.5 prices a cache read costs 0.05 times base input and a 5-minute write 1.25 times, so one miss on a long prefix costs about 25 times a hit (derived from the vendor table). Optimax must never cause one:

1. Ship skills, agents and hooks, not tool definitions. Plugin skills, agents and hooks are appended after the conversation and are cache-safe. MCP servers are safe only when tool search defers them.
2. Keep the MCP tool set static for a session; declare context-stack servers at session start.
3. Never set `model:` in an Optimax skill or command. A different model for a skill is a model switch. A lint test enforces this.
4. Route through subagent definitions and per-invocation parameters, never `/model` or `/effort` in the main thread. A subagent has its own cache, so the main cache stays intact.
5. No timestamps or per-turn varying text in system prompts or tool descriptions. Dynamic state (contract, budget) arrives as messages.
6. Recommend `subagentPromptCacheTtl=1h` (or per-subagent `cacheTtl`) for long fan-outs, because subagent caches default to 5 minutes. A 1-hour write costs 2 times base input and pays back after two reads, so the advice is conditional.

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

### 2.6 Overhead budget

Optimax must pay for itself visibly. Today `SKILL.md` is about 3,700 words, `policy.md` about 4,800 and `calculator.md` about 6,500. Slimming them under a word budget with conformance tests is a 0.8 deliverable. The CI budget table is in section 9.6.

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
|  Guards (SessionStart audit, PreModelSwitch warn, budget)           |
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

### 3.2 Data flow

```
host logs / OTel --> Meter --> Ledger v2 --> Learner --> compiled config + brief --> host
       ^                          ^   ^                                                  |
       |                          |   +-- gate results, review scores, reverts           |
       +----------------- observed-model read-back <----------------------------------+
```

- **Closed loop with read-back.** The learner counts only runs whose observed model and cost the meter confirmed. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution and fallback chains cannot corrupt the ledger; they show up as mismatches the guards report.
- **Static output.** What returns to the host is files and text: inspectable, diffable, revertible.
- **Narrow trust.** The host runs Optimax code only through the plugin's command hooks, which the user has reviewed (Codex requires explicit trust per content hash).

### 3.3 Starting point and deltas

The baseline is v0.7.0, assumed to reduce the context stack to Graphify, LeanCTX and agentmemory. The repository snapshot used for this design is 0.6.1 and still ships five tools, including RTK and Context Mode (Elastic-2.0). The reduction is a prerequisite, not part of this design.

| Area | Today (0.6.1) | Next version |
|---|---|---|
| Ledger | Event-sourced CSV, schema 2, eleven columns, JSON `data`, `model-perf/<user>-model-perf.csv` | Same file and layout; schema 3 adds projection columns and event types; schema 2 upgrades losslessly on the next mutation |
| Learning rule | Five-run average of 0 to 5 scores: up at 4.5 or less, down after five 5s | Same rule, kept (section 4.3). Ledger v2 adds cost and read-back fields that feed the meter and reports, not rung moves |
| Tracks | Per host, tier, exact model, effort, epoch; one Advisor track per host | Cells per host, role, task class and tier floor |
| Routing | The Orchestrator reads the skill and picks a rung each time | Generated per-role agents plus a brief; rung via per-invocation model and effort |
| Hooks | One read-only `SessionStart` hook, never writes, never runs git | Same, plus a few command hooks; the contract hook is the first that writes, only inside a run directory |
| Parallelism | `parallel-execution.md` asks for a maximal ready set and continuous dispatch | A plan card with ownership and verdict; independent parts only, usually 3 to 5 workers; dependent work sequential (section 4.7) |
| Delegation | Every substantive phase needs a bounded Executor owner | Delegate when substantive, verifiable and context-light; brief says when not to |
| Release | Deterministic allowlisted zip | Same; allowlist extended; checksums and signature added |

## 4. Components

Every name below is proposed unless it already exists in the repository. Optimax is a plugin only (D4). Its commands are skill commands: `/optimax:<name>` in Claude Code and `$<name>` in Codex, for example `/optimax:meter` and `$meter`. Each is backed by standard-library Python scripts inside the plugin (proposed under `skills/optimax/scripts/`), which the skill runs as `python3 -I <path>`. The skill commands are: `meter`, `audit`, `compile`, `brief`, `plan`, `contract`, `gate`, `ledger`, `explain`, `team`, `headroom`, `dispatch` and `bench`. They leave `performance.py` and `activation.py` in place. Whether a plugin can put a wrapper on `PATH` is unverified and not needed. There is no separate CLI and no standalone distribution; the meter ships inside the plugin and runs alongside routing.

### 4.1 Meter

**Responsibility.** Turn host logs into normalized, priced, attributed per-request records, and report cost with and without Optimax's own overhead. Read-only and zero-config.

**Inputs.**

- Claude Code OpenTelemetry where enabled (console and Prometheus exporters need no collector): `claude_code.cost.usage`, `claude_code.token.usage`, and `api_request` events with model, `cost_usd`, token splits including 5-minute and 1-hour cache creation, and attributes `query_source`, `agent.name`, `agent_id`, `parent_agent_id`, `skill.name`, `plugin.name`, `mcp_server.name`. Repository settings cannot set exporter variables, so OTel is a user-level choice.
- Claude Code transcripts at `~/.claude/projects/*/*.jsonl`, documented as internal and version specific. `cleanupPeriodDays` defaults to 30.
- Codex rollouts at `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` and `archived_sessions/`, with `token_count` and newer `token_usage_record` events. Forked rollouts replay parent history. Codex OTel keys exist but metric names are unverified.

**Outputs.** A terminal report (table and JSON), a status-line segment, and `observation` events for the ledger when routing is on. The default call writes nothing.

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

**Status line.** A status-line mode of the meter skill command (`/optimax:meter statusline`, proposed) prints one short string (session cost, cache-hit ratio, net-savings sign) for the user's own status-line command. Optimax does not take over `statusLine`. Claude Code passes `prompt_cache` and `current_usage` to status-line commands. Codex status-line integration is unverified.

**Failure behaviour.** Unknown schema: refuse and explain. Missing logs: list paths checked. Unknown model price: report tokens, mark cost unknown, name the model.

**Tests.** Fixtures per host version, golden totals, a forked-rollout double-count test, a mutated-schema refusal test, an attribution coverage bound, and a no-write test for the default call.

### 4.2 Ledger v2

**Responsibility.** Remain the single durable store, with the cost, read-back and width fields that the meter, reports and explain views need added.

**What stays.** The path `PROJECTROOT/model-perf/<user>-model-perf.csv`, flock serialization, atomic publication, git binding, `sync` and `reconcile` ("main wins, replay ours"), the ban on hand edits and on a second score store. Git sync is unchanged: per project, enabled by a committed `.optimax/team.json`, acting only in sessions that are on.

**What changes.** `schema_version` moves from 2 to 3. Projection columns sit before `data` so the most inspected fields need no JSON parsing, as `tier` did in schema 2. New event types (added to `EVENT_TYPES`):

| Event | Written when | Key fields |
|---|---|---|
| `observation` | The meter has read back a delegated run | `run_id`, observed model and effort, tokens, list cost, QWC, cache-miss QWC, wall-clock, read-back status |
| `gate` | An executable gate ran | `run_id`, kind, result, duration, command digest |
| `outcome` | A run is finalized, and again if later reversed | `run_id`, accepted or rejected, signal sources |
| `width` | The plan card was issued and the run finished | Verdict, width, ownership result, actual width |

Learner state is not stored; it is derived by replay, as transitions and epochs are today.

**Migration.** The controller already reads schema 1 in memory and upgrades to schema 2 on the next real mutation, never on status. Schema 3 follows suit: a schema 2 file is read as is, and the next mutation rewrites it atomically with the new header and blank new cells. No row is edited, no attribution guessed, no historical assessment reinterpreted. The five-run rule and its history are unchanged, so earlier assessments keep counting as they do today; the new cells stay blank for them and feed only reports. `subagent-model-scores.csv` stays untouched.

**Mixed-version teams.** An older controller fails closed on a schema 3 header. For synced repositories, `.optimax/team.json` gains an optional minimum-version field, and sync refuses to write the upgrade until readers meet it. The exact semantics need a decision before 0.9 (section 11).

**Community priors.** Export is built later (D11), but cell key, exact model, run counts, acceptance counts and QWC are already columns or fixed `data` fields, and `data` carries no free text (section 8.4).

**Failure behaviour.** A malformed row or column mismatch fails closed with the blocker, as today. `observation` events are idempotent per `run_id` and source; replaying a log adds nothing.

**Tests.** Extend `test_performance.py` (schema 2 to 3 upgrade, replay determinism, lossless round trip, hand-edit rejection) and `test_ledger_sync.py` (mixed-schema reconcile).

### 4.3 Learner

**Responsibility.** Keep the existing five-run rule (D9) and choose each cell's next rung from independently assessed scores. Cost does not move rungs.

**Cell.** Host, role, task class and tier floor, plus the epoch lineage (section 6.2). Roles are the six generated agents: explorer, implementer, reviewer, verifier, researcher, writer. Task classes are a closed set of at most six to eight, with the Cowork taxonomy as the starting point for non-code work. The tier remains the floor: a cell starts on its floor rung and is never moved below it. Sparse cells are a known risk, so the default taxonomy derives tier from task class to keep the count in the tens per host.

**Window.** The last five eligible runs of the cell on its current rung and epoch. Eligibility follows today's policy, which requires a verified model. Each independently assessed run is scored 0 to 5.

**Rule.** Floors are never crossed. Every move starts a fresh window.

1. **Move up.** With five eligible runs, an average score of 4.5 or lower moves the cell up one rung.
2. **Move down.** Five straight 5s move the cell down one rung, never below the floor.
3. **Otherwise stay.**

Rungs come from the existing ladders in `ladder.py`. An unavailable target selects the nearest supported higher rung and records a capability fallback, as today. A changed exact model version, policy lineage or unrecoverable attribution starts a fresh epoch; old results are kept but excluded.

**What the ledger adds.** Ledger v2 records list-price cost, QWC, cache-miss cost, assessment and rework cost, the observed model read back, role, task class, width and wall-clock. These feed the meter, reports and explain views. They do not feed rule 1 or 2.

**Pooled priors** (section 4.12) may seed visibility and reporting: teammates' ledgers for the same cell, the same host and role across task classes, and later community priors. `/optimax:explain` labels their source. Pooled priors never move a rung, never choose a starting rung and never lower a floor.

**Late signals.** A revert within N commits, or a user re-request, appends an `outcome` that reverses acceptance for reports. It does not change a recorded score or a rung move. A default of N equal to 10 is proposed and should be tuned on A/B data.

**Diagnostics.** `/optimax:explain [cell]` prints the window, the scores and average, the rule that last fired, per-run cost and read-back from the ledger, the pooled-prior source for reporting, and the share of runs in cells with at least five runs, with an alert below 50%.

**Advisor track.** The Advisor track keeps its current behavior.

**Failure behaviour.** The learner is a pure function of the replayed ledger, writing only through the controller. A ledger that fails validation produces the blocker and no recommendation.

**Conformance tests.** Golden sequences for each rule, floors, window resets, determinism (incremental equals full replay), and property tests that no sequence crosses a floor or moves two rungs at once. Two further tests: changing any cost, width or wall-clock field never changes a rung move, and pooled priors never change one.

### 4.4 Compiler and router

**Responsibility.** Turn cells and ladders into static host configuration. It writes generated files, never runtime state.

**Per-role agents, rung per invocation.** One agent per role, not per rung. A definition holds the role's instructions, tool allowlist and a default model and effort at the role floor. The learned rung travels with each delegation as per-invocation `model` and `effort`. Definitions change rarely, so diffs are small and caches stable. A per-invocation `model` beats frontmatter, which beats `CLAUDE_CODE_SUBAGENT_MODEL`, which beats the parent model, and the subagent's own cache absorbs the change.

**Claude Code output.** Agent files with `name`, `description`, `tools`, `model`, `effort` and optionally `experimental.cacheTtl`. Plugin-shipped agents ignore `hooks`, `mcpServers` and `permissionMode`, so guard rails never rely on agent frontmatter. Whether generated files can live in the plugin directory (replaced on update) or must go to a user-level agents directory, and how scopes resolve name collisions, is unverified and is the first 0.8 task. The working assumption is a manifest-owned set of files with an `optimax-` prefix and an ownership marker in the user's agents directory. Settings such as `subagentPromptCacheTtl` are printed as recommendations, not written.

**Codex output.** One custom agent TOML per role in `~/.codex/agents/` or `.codex/agents/` with `name`, `description`, `developer_instructions` and optional `model` and `model_reasoning_effort`; the file wins over `[agents]` defaults. Custom agents cannot override sandbox, approvals, provider or MCP servers. An optional `[agents]` block sets `default_subagent_model`, `default_subagent_reasoning_effort` and `max_concurrent_threads_per_session` (the width cap), edited with the existing round-trip-checked TOML editor; on Python below 3.11 the compiler prints the snippet. Codex skills have no per-skill model or effort, so all Codex routing runs through agents and per-request parameters.

**Cautions built in.** The explore-to-Haiku override is opt-in only: Haiku 5.5 prices about five times higher above a 100,000-token prompt, so the brief marks Haiku rungs unsuitable for large expected prompts. When agent teams are on, named subagents launch as teammates, so the compiler warns first.

**Dry run, apply, revert.**

| Command | Behavior |
|---|---|
| `/optimax:compile` | Dry run by default. Prints a unified diff of every file it would create or change and lists recommended-only settings. |
| `/optimax:compile --apply` | Needs a recorded consent for the listed files. Writes with backup, re-parses the result, restores on failure, records the manifest (section 6.5). |
| `/optimax:compile --revert` | Removes files whose hash still matches the manifest, restores backups, leaves user-edited files alone and reports them. Step one of uninstall. |

This reuses the context-stack installer's pattern: plan, consent, backed-up structural edits, verify.

**Model read-back (mandatory).** After each delegated run the meter finds the model that actually served it (OTel `model` and `agent_id`, or the transcript equivalent) and writes it to the `observation`. A row counts toward learning only when read-back is confirmed. Causes of mismatch include `CLAUDE_CODE_SUBAGENT_MODEL_FORCE`, `availableModels` substitution, fallback chains and safety fallback. Where logs do not record the effective effort, the observation carries `effort_source: requested`; whether those rows are eligible is open, because today's policy excludes unverifiable effort.

**Failure behaviour.** Unsupported host version: refuse and name the missing capability. Name collision with a user's agent: do not overwrite, print the conflict. Partial failure: restore backups, leave the manifest unchanged.

**Tests.** Golden files per host, diff output, revert idempotence, edited-file protection, TOML round trip with unknown keys, the no-`model:` lint, and a mismatch test.

### 4.5 Delegation brief

**Responsibility.** The cheapest high-value lever: one independent study attributes about 60% of its saving to the delegation instruction. A short, bounded, checkable brief, plus rules for when not to delegate.

**Template** (proposed `skills/optimax/references/brief.md`, rendered by the brief skill command):

| Field | Content |
|---|---|
| `run_id` | Ties the run to a cell |
| Role and rung | Agent, per-invocation model and effort |
| Goal | One sentence |
| Owned paths | What the worker may write; everything else is read-only |
| Context pointers | Where to look (graph query, paths), not pasted content |
| Acceptance check | A command or observable condition, executable where possible |
| Report format | Fixed short sections: result, evidence, changed files, open risks, contract delta when width is above 1 |
| Stop conditions | When to stop and report |
| Contract and budget | Contract path if any; remaining advisory budget |

**When not to delegate.** Small tasks where the brief costs about as much as the work; late delegation when the Orchestrator already holds the context; fan-out over a large shared context. Independent measurements put that tax at roughly 2.6 to 6 times. Numeric thresholds are policy parameters set from meter data, not constants here.

**Tests.** Rendering per role, a word-budget test, and a check that every field the learner needs is present.

### 4.6 Accepted outcome and gates

**Accepted outcome.** A run is accepted when the executable gate passed where one exists, the assessment score is 4 or higher, there is no revert within N commits, and the user has not re-requested it. The first condition is primary; the last two arrive late and can reverse acceptance.

- **Executable first.** `/optimax:gate record` stores the result of a test, type check or oracle the Orchestrator or worker ran through host tools. A project may declare commands in `.optimax/gates.json`. Optimax does not run them on its own initiative; an optional `/optimax:gate run` needs recorded consent because it executes project code.
- **Review Ladder second.** Where no executable gate exists, or as a second opinion, the existing Review Ladder reviews independently. Its report-only reviews stay excluded from adaptive learning unless matched to a reservation, as today.
- **Assessment cost is priced.** The meter attributes assessor runs and reports include their QWC.
- **Sampling.** Once a cell is stable, LLM assessments are sampled (for example one run in three). Executable gates never are. An unsampled run is accepted on gate and signals alone.
- **Grader and gate agreement.** For runs with both, record whether they agree. Below about 85% the grader is distrusted: its score can no longer overturn a gate result, and the cell assesses every run. Cells without a gate cannot measure agreement and are labelled lower confidence.

**Failure behaviour.** A missing gate record on a gated class is an incomplete run, not an accepted one.

**Tests.** The acceptance matrix, agreement computation, sampling determinism, and late reversal changing replay.

### 4.7 Plan card and contract file

**Responsibility.** Plan a task as a graph, decide which parts can safely run in parallel and how wide, and hand the host the result. The plan card is a planning artifact. The host still executes, through Claude subagents, `/batch` or workflows on Claude Code and subagents on Codex. Optimax does not run or schedule the agents itself.

**Evidence.** Anthropic reports about 4 times chat tokens for agents, 15 times for multi-agent research and about 7 times for agent teams in plan mode. A 180-configuration study found coordinated gains near 81% on a parallelizable task and losses of 39% to 70% on sequential ones. CooperBench found two cooperating agents succeeded about 30% less often than one doing both tasks. Read-heavy fan-out and strictly partitioned writes are the practical wins.

**Plan card.** Nodes, dependencies, file ownership, verdict, width and a rung per node.

| Output | Rule |
|---|---|
| Verdict | `parallel`, `partial` or `sequential`, from the work breakdown |
| Width | Parallelize only independent parts with clear file ownership, usually 3 to 5 workers, never above the host cap. Sequential and dependent work stays sequential. Learned per task type |
| Ownership check | Write sets disjoint by path (the existing `work_breakdown.py` already checks paths and shared resources) and, where Graphify's graph is available, by symbol and import. Without a graph, nodes whose paths overlap or are unproven run sequentially |
| Isolation | Parallel writes use worktrees (`isolation: worktree` on Claude Code; worktree flows on Codex) |
| Rung per node | The role's current rung from the learner |

The plan card is rendered as compact text in the brief and saved in the run directory (proposed `plan.json`). The width reaches the host as constraints: a brief line, `max_concurrent_threads_per_session` on Codex, a note in the agent instructions. Host limits (at least 20 concurrent subagents on Claude Code by default) are not the binding constraint; the plan's five-hour and weekly allowance is.

**Learning width.** Each run group records actual width, wall-clock and QWC. Optimax learns the best width per task type from these records. 0.9 ships the plan card with starting widths from the evidence and recording; 0.10 specifies the learned per-type rule after the public benchmark supplies thresholds.

**Contract file.** Per run, append-only, injected into each worker's brief and refreshed as workers finish. One experiment found a single "what changed" message resolved 82% of interference (independent preprint).

| Property | Design |
|---|---|
| Location | `PROJECTROOT/.git/optimax/runs/<run_id>/contract.jsonl` in a git checkout (git never transmits it), else `.optimax/runs/<run_id>/` (gitignored) |
| Format | JSON Lines (section 6.3); first entry is the ownership map |
| Rendering | Newest entries as compact text under a size bound (proposed 1,500 tokens, below Codex's hook cap); overflow reduced to pointers |
| Injection | Claude Code: a `SubagentStart` hook adds the view as `additionalContext`. Codex: the Orchestrator embeds `/optimax:contract show` (`$contract show`) in the brief, because `additionalContext` on Codex `SubagentStart` is unverified |
| Refresh | A `SubagentStop` or `TaskCompleted` hook appends the worker's contract delta. Whether hook input carries the worker's final message is unverified, so the fallback is `/optimax:contract add` run by the Orchestrator when it accepts a result. Codex has `SubagentStop` with the same caveat |
| Lifecycle | `/optimax:plan start` creates the run directory, `plan end` closes it; kept until the user deletes it; read by nothing outside the run |

This is the first Optimax hook that writes. It writes only inside an existing run directory, only in an on session, and never runs git. Tests assert that the SessionStart hook still writes nothing.

**Failure behaviour.** A hook that cannot write exits 0 and reports via `systemMessage`; failing a worker over bookkeeping is worse. If the ownership check cannot run, the affected nodes run sequentially.

**Tests.** Plan card fixtures (dependency chains, independent parts, overlapping ownership), ownership overlap fixtures, verdict tables, contract append and render (ordering, size bound), hook tests with synthetic inputs.

### 4.8 Advisor yield

Claude Code's native `advisor` tool (experimental: `/advisor`, `advisorModel`, `--advisor`) lets the main model consult a stronger one. It is Anthropic-API-only, rank-checked, and toggling it keeps the cache. A second Optimax consultation would bill advisor tokens twice (D5).

- **Detect** `advisorModel` in user, project and managed settings during the audit. A mid-session `/advisor` toggle or `--advisor` flag is invisible to settings, so detection is best effort and says so.
- **Yield.** If set, the Optimax skill omits its mandatory consultation, records that it yielded, and the meter reports advisor cost where attribution allows (unverified).
- **Recommend** setting it if absent. No settings write without consent.
- **Codex.** No native advisor was found (unverified negative). Optimax keeps its Advisor pattern: a custom agent TOML on a stronger model, following the existing Advisor ladder.

### 4.9 Guards

**SessionStart audit (read-only).** The existing hook keeps its privilege (no subprocess, no git, no writes); only its content grows. It reports a short fixed list:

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

The location of every managed setting, and whether the hook process sees the host environment (assumed), must be verified.

**Output budget.** Claude Code caps hook `additionalContext`, `systemMessage` and stdout at 10,000 characters. Codex saves hook output above about 2,500 tokens to disk with a preview. Optimax targets the Codex cap on both hosts: a handful of short lines. The existing `compact` matcher re-runs the hook after compaction, so findings and the execution contract return.

**PreModelSwitch warn once.** On Claude Code, a command hook emits one `systemMessage` per session and direction with the estimated cache cost, and exits 0. It never blocks by default. Its inputs are unverified, so the estimate uses the meter's last observed prefix size. Codex `PreModelRequest` is diagnostic only, so Codex has no equivalent.

**Advisory budget.** Users may set a QWC budget (session and daily, proposed in `~/.optimax/config.json`). The brief skill command shows what remains, suggests a lower rung when little is left and tells the Orchestrator to stop dispatching when it is spent. A hard stop is opt-in: a `PreToolUse` command hook on the subagent-spawn tool that blocks with exit 2 (the matcher name is unverified). No guard can downshift the main session.

**Failure behaviour.** A guard that cannot read a source says so in one line and continues.

**Tests.** A fixture per finding, an output-size test against the Codex cap, a purity test (no subprocess import on the SessionStart path), and hook latency inside the budget.

### 4.10 Context stack manager

The existing `context-stack` skill and `stack.py` stay. v0.7.0 narrows the stack to three OSI tools: Graphify (graph and structure), LeanCTX (reads, AST, sandbox, search, fetch) and agentmemory (memory).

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

- **Aggregation.** Each person's ledger is one append-only file under `model-perf/`, so git merges cleanly. `/optimax:team aggregate` reads every committed ledger and computes per-cell statistics on demand. Nothing new is stored, so there is no second store and no merge conflict.
- **Decision rules.** `/optimax:team publish --dry-run` renders short rules into `.claude/rules/optimax-*.md` and a marked `AGENTS.md` section. Each carries provenance (generating version, run count, period, contributor count) and an expiry date, because stale shared notes can do more harm than none. Rules change only through pull requests. Content is aggregate with no user identifiers.
- **Privacy.** Only derived facts are shared: task class, model, effort, outcome, cost bucket; never transcripts. The existing publication notice stays, since a synced ledger already publishes user IDs, session IDs, model IDs and scores in git history.
- **No admin report** until requested; hosts already provide spend consoles. A host-neutral JSON summary can come later. A self-hosted sync server is designed later, outside this build scope (D3).

**Failure behaviour.** Unsupported-schema ledgers are skipped with a count. A cell below the minimum run count contributes no prior.

**Tests.** Aggregation determinism, rule rendering with provenance and expiry, no re-emission of expired rules, and no user identifier in published files.

## 5. Key flows

### 5.1 First run

1. The user installs the plugin (one command per host); nothing is enabled.
2. They run `/optimax:meter` in Claude Code or `$meter` in Codex (proposed names).
3. The meter finds Claude Code logs, Codex logs or both, checks each against its pinned schema, parses without writing, and prints list-price dollars, cache-miss dollars, attribution by subagent, skill, plugin and MCP server, and its own cost.
4. Estimates are labelled and calibration is offered. No settings change. An unknown schema is reported while the other host's numbers still print.

### 5.2 Turning routing on

1. `/optimax:optimax on` runs the existing activation flow and instruction audit.
2. The SessionStart audit lists settings that defeat routing.
3. `/optimax:compile` shows the diff of generated agents (and Codex TOML) and recommended settings.
4. After consent, `/optimax:compile --apply` writes with backup and verifies.
5. Every cell starts at its floor; nothing moves until observed, accepted runs exist.
6. `/optimax:compile --revert` undoes it all.

### 5.3 A delegated task end to end

1. The Orchestrator classifies role, task class and tier, then calls the brief skill command.
2. The brief returns rung, `run_id`, owned paths, acceptance check, report format and budget.
3. The Orchestrator spawns the role agent with per-invocation `model` and `effort`; the host executes and logs.
4. The worker reports in the fixed format; the gate runs and `/optimax:gate record` stores it.
5. The meter locates the run by `run_id` and agent identity and writes an `observation` with the observed model. A mismatch is recorded and reported.
6. Assessment runs if sampling says so.
7. The ledger gets an `outcome`; the learner replays and applies the five-run rule. Any move appears in the next brief.
8. A later revert or re-request appends an `outcome` that reverses acceptance.

### 5.4 Parallel read-heavy fan-out

1. For a multi-module review, `/optimax:plan` returns a plan card: three independent review nodes, no dependencies, ownership trivially satisfied (read-only), verdict `parallel`, width 3.
2. `/optimax:plan start` creates the run directory and first contract entry.
3. The Orchestrator hands the plan card to the host and spawns three reviewers at the learned rung. On Claude Code a `SubagentStart` hook injects the contract view; on Codex the brief embeds it.
4. Each reviewer reports with a contract delta; a stop hook or the Orchestrator appends it.
5. Later workers receive the updated contract and skip duplicate findings.
6. The meter records per-worker QWC and wall-clock; `plan end` writes the `width` event.

Parallel writes follow the same flow only after the ownership proof, in worktrees. A node that depends on another waits for it.

### 5.5 Team sync

1. A repository commits `.optimax/team.json` with `{"schema":1,"sync":"on"}`, plus the minimum-version field once schema 3 lands.
2. Sessions commit their ledger on the thread branch and push, with the existing reconcile.
3. `/optimax:team aggregate` computes pooled statistics, which feed reports and the explain view but never move a rung.
4. A maintainer reviews `/optimax:team publish --dry-run` output and merges it by pull request. Rules expire unless regenerated.

## 6. Data model

### 6.1 Ledger v2 columns (CSV schema 3)

| Column | New | Applies to | Notes |
|---|---|---|---|
| `schema_version`, `sequence`, `timestamp`, `event_type`, `user_id` | no | all | Unchanged; version is 3 |
| `platform` | no | all | The host: `claude` or `codex` |
| `role` | no | track events | Now the generated role, plus the existing Advisor role |
| `tier`, `run_id`, `epoch` | no | run events | Unchanged |
| `task_class` | yes | run events | Closed set of at most six to eight |
| `model_observed` | yes | `observation` | Exact model from logs |
| `effort_observed` | yes | `observation` | From logs, else requested value with a flag in `data` |
| `width` | yes | run events | Concurrent workers in the group |
| `qwc` | yes | `observation` | Run QWC, with assessment and rework once attached |
| `outcome` | yes | `outcome` | `accepted`, `rejected` or `reversed` |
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

`data` holds no prompt text, paths, branch names or free text. The 0 to 5 `score` stays in assessment events.

### 6.2 Cell key

| Part | Source | Notes |
|---|---|---|
| Host | `platform` | `claude` or `codex` |
| Role | `role` | One of six |
| Task class | `task_class` | Closed set |
| Tier | `tier` | The floor |
| Rung | Learner position on the host's Executor ladder | Exact model and effort recorded per run |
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

## 7. Host integration matrix

"Unverified" marks items the research did not confirm.

| Mechanism | Claude Code | Codex |
|---|---|---|
| Subagent model and effort | Frontmatter `model`, `effort`; per-invocation `model` beats frontmatter beats `CLAUDE_CODE_SUBAGENT_MODEL` beats parent; a subagent on another model does not inherit session effort | Inherits parent unless set per request, in `[agents]` defaults or in custom agent TOML; the file wins |
| Silent override paths | `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, `availableModels`, fallback chains, `CLAUDE_CODE_EFFORT_LEVEL` | Not documented in pages read (unverified) |
| Concurrency | At least 20 subagents by default; `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` | `agents.max_concurrent_threads_per_session`; `max_depth` and cloud concurrency unverified |
| Agent definition limits | Plugin agents ignore `hooks`, `mcpServers`, `permissionMode` | Custom agents cannot override sandbox, approvals, provider, MCP servers |
| Hooks | 34 events (SessionStart, SubagentStart and Stop, TaskCreated and Completed, PreModelSwitch, PreCompact and more); handlers command, http, mcp_tool, prompt, agent (experimental) | About 14 events (SessionStart, SessionEnd, UserPromptSubmit, PreToolUse, PostToolUse, PermissionRequest, PreCompact, PostCompact, SubagentStart and Stop, Stop, Interrupt, PreModelRequest, PostModelRequest); only command and mcp_tool run |
| Hook output cap | 10,000 characters; overflow saved with a 2,000-character preview | About 2,500 tokens; overflow saved to disk with a preview |
| Hook trust | Plugin hooks load from the plugin | Non-managed hooks need user review, trusted per content hash; untrusted skipped silently; cloud orchestration supports only global MCP hooks; a PreToolUse error can let the tool run |
| Model choice from a hook | None; `PreModelSwitch` can only block or confirm. A plugin mod `agent.spawn` hook can set a teammate model (not studied) | None; `PreModelRequest` is diagnostic |
| Logs | `~/.claude/projects/*/*.jsonl`, internal; 30-day default cleanup | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`, `archived_sessions/`; forks replay history |
| OpenTelemetry | Metrics and events in section 4.1; exporter variables not settable from repository settings | Config keys exist; names unverified |
| Advisor | Native, experimental, API-only, rank-checked, cache-safe toggle | None found (unverified) |
| Memory | Auto memory on by default (index: first 200 lines or 25 KB); off in background-spawned sessions; `AGENTS.md` read only without `CLAUDE.md` unless configured | Memories off by default, machine-local; MCP chats excluded by default |
| Cache controls | Model switch, non-deferred MCP changes, compaction, upgrade and TTL expiry invalidate; skills, agents, hooks, advisor toggle, subagent spawn do not; `subagentPromptCacheTtl`, `promptCacheTtl`, `cacheTtl` | Cached input at 0.1 times (0.05 on 6.2 Astra); write and TTL behavior unverified |
| Skills | Frontmatter `model`, `effort`, `context: fork` (Optimax must not use `model`) | No per-skill model or effort; skills budget about 2% of context |
| Plugins | `.claude-plugin/plugin.json`, marketplaces, managed force-install | `.codex-plugin/plugin.json`; reading `.claude-plugin` unverified; a root `plugin.json` hides hooks (`build_release.py`) |
| Cowork, ChatGPT | Cowork per-subagent control unverified | ChatGPT agent quotas unverified; no hooks in cloud-orchestrated ChatGPT Work |

Packaging consequence: Codex trusts hooks per content hash and supports a different event set. Keep `hooks/hooks.json` for Claude Code and give Codex its own file (proposed `hooks/hooks.codex.json`, referenced from `.codex-plugin/plugin.json`), so a Claude-only hook change never forces Codex users to re-trust.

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

Consent records live per user, as the stack consent does, and are never read from a repository. A committed `team.json` may suggest but never enable activation.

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
| `test_ledger_v2.py` | Schema upgrade, new events, idempotence, mixed-schema sync |
| `test_learner.py` | Golden sequences and properties for the five-run rule and floors; cost fields and pooled priors never move a rung |
| `test_compile.py` | Golden files, dry run, apply, revert, edited-file protection, TOML round trip |
| `test_brief.py`, `test_gates.py` | Brief rendering, acceptance matrix, sampling, agreement |
| `test_plan.py`, `test_contract.py` | Plan card, verdicts, ownership, contract, hooks |
| `test_guards.py`, `test_team.py`, `test_dispatch.py` | Audit findings, output size, purity; aggregation, rules, expiry; dispatch only on a recorded yes |
| `test_overhead_budget.py` | Section 9.6 |

The learner's golden sequences are its specification; changing the rule must change a fixture on purpose.

### 9.2 Nightly canary

Two tiers. Tier one needs no credentials: install the latest host CLIs where possible, run adapter conformance against stored fixtures, and diff published changelogs for log-format or hook changes. Tier two is maintainer-run with credentials: record a short scripted session on the latest versions and assert the meter parses it. Failure opens an issue and flags the support matrix. Credential handling for tier two is open.

### 9.3 Own-workload A/B harness

`/optimax:bench ab` runs a paired comparison on the user's tasks, routing off against on, measured by the meter. Tasks come from a user list with an acceptance check each. Each arm runs in a fresh worktree (the cache is effectively per machine and directory). Arm order is counterbalanced and tasks repeat to estimate variance. For Codex, and Claude Code on an API key, the harness can run the first-party headless command. Whether driving `claude -p` on a subscription from Optimax is permitted is unverified, so there it prints the commands for the user to run and ingests the logs. Output is QWC per accepted task, acceptance, wall-clock and net savings including Optimax's overhead, with a confidence interval. This is the only source of a measured net-savings number.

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

### 9.6 Overhead budget in CI

`test_overhead_budget.py` fails the build on any breach. Targets are proposals to be fixed from a measured baseline in 0.8.

| Item | Measure | Today | Proposed 0.8 target |
|---|---|---|---|
| `SKILL.md` | Words | about 3,700 | at most 1,800 |
| `policy.md` | Words | about 4,800 | at most 2,500 |
| `calculator.md` | Words | about 6,500 | at most 3,000 |
| Skill descriptions | Estimated tokens, all three skills | to be measured | ceiling from baseline |
| SessionStart output | Characters and tokens | to be measured | under the Codex cap |
| Hook latency | Wall-clock, all hooks | to be measured | ceiling from baseline |
| Brief template | Words | none | fixed ceiling |
| Uninstall | `compile --revert` restores everything | not applicable | test passes |

## 10. Release plan

| Release | Theme | Components | Exit criteria |
|---|---|---|---|
| Prerequisite | v0.7.0 baseline | Stack reduced to Graphify, LeanCTX, agentmemory; RTK and Context Mode removed | Three OSI tools; stack tests green |
| 0.8 "Routing you can see" | Learned routing, with the meter alongside | Per-role compiled routing (`compile` dry run, apply, revert), delegation brief, model read-back, advisor yield and read-only audit, meter (both hosts) with QWC estimate and status-line segment, ledger v2 fields and accepted-outcome definition, slimmer docs with word budget, overhead CI, own-workload A/B, submission to both official marketplaces | Routing compiles and reverts on both hosts; read-back confirmed in fixtures; meter shows numbers on both hosts; overhead tests green |
| 0.9 "Learn and plan" | Routing that proves itself, parallelism with limits | Learner conformance suite on ledger v2 data, test gate wired to the ledger, plan card (verdict, width, ownership check) and contract file (read-heavy first), advisory budget guard, public benchmark v1 | Conformance green; mismatches counted; plan card tests green; first benchmark run done |
| 0.10 "Team and cross-host" | Shared learning, two plans | Git aggregation and pooled priors (reporting only), team rules in native files, headroom view with opt-in dispatch, community-priors export schema (opt-in, off), learned width per task type | Deterministic aggregation; rules carry provenance and expiry; no dispatch without a recorded yes |
| 1.0 | Evidence | Benchmark and A/B results reported as measured, schema 3 frozen, support matrix pinned | Results published; tests green on the pinned matrix |

**Deferred or cut:** automatic cross-provider dispatch as a default (it needs a per-project opt-in), a local-model rung, an admin report, a self-hosted sync server, the explore-to-Haiku override as default, a blocking PreModelSwitch, Cowork control features until per-subagent model control is verified.

**Never rebuilt:** subagents, worktrees, parallel runners and workflows, agent teams, host memory stores, the Claude advisor, running or scheduling the agents themselves, a UI, a proxy or gateway, a separate CLI.

## 11. Open questions and verification list

Design questions:

1. **Mixed-version teams.** How the minimum-version field interacts with `sync` and `reconcile`, and what an older controller does with a schema 3 file.
2. **Effort read-back.** Are `effort_source: requested` rows eligible, given today's stricter rule?
3. **Cell sparsity.** The task-class taxonomy and its mapping to tiers.
4. **Advisor learning.** Attributing an accepted outcome to the preceding advice.
5. **Late-signal horizon.** The value of N, and how long acceptance stays provisional.
6. **Compiled-config location** on Claude Code, and collision rules.
7. **Release signing** mechanism.
8. **Canary credentials** for the second tier.
9. **Plan card handoff.** Whether each host takes the plan card as brief text only, or also through a workflow or `/batch` input.
10. **Skill command names.** Final names for the Claude Code and Codex forms.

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
| `PreModelSwitch` input fields | Warn-once estimate |
| Matcher name for the subagent-spawn tool | Hard budget stop |
| JSONL fields for subagent linkage and effort | Transcript attribution |
| Plugin agents directory behavior and precedence | Compiler location |
| `agent.spawn` plugin mod hook | A possible native routing point |
| Whether Codex reads `.claude-plugin` | One package for both hosts |
| Whether third-party orchestration of `claude -p` is allowed under Anthropic's terms | Dispatch transports and A/B harness |
| Time-of-day quota effects | Scheduling advice (not used) |

The research read vendor pages through a summarizing fetch and treats negative findings as "not present in the pages read", not as proof of absence. Re-check every numeric limit and version floor against the primary page before encoding it.

## 12. Decision references

All twelve decisions were confirmed by the owner on 2026-12-02.

| ID | Chosen option | Status | Rationale | Components affected |
|---|---|---|---|---|
| D1 | Users: Claude Code and Codex for any work; Cowork and ChatGPT later via the same plugin format; control coding-first, meter and advice for all work | Decided 2026-12-02 | Most agent use is not coding, but outcomes are only checkable where tests exist | Meter, Learner (task classes), Compiler, Host matrix |
| D2 | One cost unit showing API dollars and subscription quota (QWC) | Decided 2026-12-02 | Subscription users cannot act on dollars | Meter, Ledger v2, Headroom |
| D3 | Teams git-native first; self-hosted sync server designed, built later | Decided 2026-12-02 | Fits the append-only ledger with no new infrastructure | Team, Ledger v2 |
| D4 | Plugin only: skills, hooks and generated native agent config; no separate CLI; skill commands (proposed `/optimax:meter`, `$meter`) backed by stdlib scripts; no daemon, proxy or UI | Decided 2026-12-02 | One packaging path for both hosts, cache-safe | All components, Release plan |
| D5 | Yield to the native advisor when `advisorModel` is set; Optimax Advisor otherwise and on Codex | Decided 2026-12-02 | Two consult paths would double-bill | Advisor yield, Guards, Compiler |
| D6 | Cross-provider dispatch is opt-in with confirmation, first-party transports only, automatic only if a project opts in; in 0.10 with the headroom view | Decided 2026-12-02 | Moves bounded work to the plan with headroom without touching subscription credentials | Headroom and dispatch, Meter, Release plan |
| D7 | Evidence-gated width: a plan card (task graph) with ownership, verdict, width and rung per node; independent parts only, usually 3 to 5 workers; width learned per task type; the host executes | Decided 2026-12-02 | The parallel effect flips sign by task type, and parallel writers are the failure frontier | Plan card, Contract file, Brief, Compiler |
| D8 | No document tool; the stack stays at three; document context relies on Graphify's document mapping, which calls an LLM to index documents | Decided 2026-12-02 | Keeps the stack small | Context stack manager |
| D9 | Keep the five-run rule; cost and read-back data feed the meter and reports, not rung moves; tier floors and per-role agents kept | Decided 2026-12-02 | The existing rule is simple and tested | Learner, Ledger v2, Gates |
| D10 | Lead with routing; the meter supports and proves it | Decided 2026-12-02 | Routing is the core job and the meter shows it paid | Compiler, Brief, Meter, Release plan |
| D11 | Community priors: opt-in export of anonymized aggregate cells; schema reserved now, built later, off by default | Decided 2026-12-02 | Helps sparse cells show context without breaking the no-telemetry principle | Ledger v2, Security |
| D12 | Neither a public success bar nor a public yield pledge; avoiding redundancy with the hosts, regular redundancy-map review and evidence-based tool curation are internal design principles; success is tracked and reported without a numeric target | Decided 2026-12-02 | Keeps the measures and principles without a public pledge | Benchmark, Context stack manager, Release plan, Meter |
