# Optimax product vision

*Plan for 0.8 and later releases, written against the v0.7.5 baseline; first written 2026-12-02; revised 2026-12-04 (kernel re-scope, then the value proposition). Optimax is the minimal kernel for general AI work: process, context and memory, with per-run usage attribution. Work patterns moved to a workflow layer ([workflow-layer-backlog.md](workflow-layer-backlog.md)), and solutions are built on top of that layer. Decisions D1 to D31 are recorded: D1 to D15 and D17 to D20 on 2026-12-02 (D16 was made by the Orchestrator), with amendments on 2026-12-03 and 2026-12-04, and D21 to D31 from the owner's cards of 2026-12-03 and 2026-12-04. D32 to D36 (policy v7) are in the architecture document, and D37 records the owner's value proposition of 2026-12-04; its tagline, internal release gates, A/B protocol and the plan card's move to 0.8 were settled the same day. The research is the deep research report (project files, 2026-12-03). Optimax is made by [Ālo Labs](https://alolabs.dev).*

## Value proposition

Stated by the owner on 2026-12-04 (D37): Optimax is the cost-effective equivalent of the hosts' Ultra modes. It lifts the host's own planning and parallelization to Ultra level without the Ultra cost.

**The problem.** The hosts' Ultra modes (Claude Code's ultracode and workflow orchestration, and Codex's comparable Ultra modes) plan the work and run it in parallel well. They pay for it with many agents on strong models, and multi-agent work uses many times the tokens of a single agent [1][3]. The hosts' normal modes cost less, but plan less and parallelize little or badly. Today a user chooses between Ultra quality and speed on one side and normal cost on the other.

**The promise.** Optimax plans the work before it starts, splits it into independent parts with clear ownership, runs those parts in parallel on the host's own runners, and puts on each part the cheapest model that has earned it. The aim is plan quality and parallel speedup at or near Ultra level, at a materially lower cost or quota use than Ultra mode. Doing better than Ultra mode is the further aim.

**Who it is for.** People who want Ultra-level results but cannot pay the Ultra price on every task: subscription users whose window is the binding limit, API users who pay per token, and teams that want the same planning and width discipline on every task. Section 4 lists the personas.

**Honest status.** This is a goal to be proven, not a current claim. Optimax does not yet show Ultra-level results, and "better than Ultra" is a target, not a finding. Neither goes into public copy until the A/B below shows it (D12). The public tagline below is the target wording, and copy that states it as achieved waits for the same A/B.

**Measurable goals.** Each goal is measured on the same tasks in three arms: the host's normal mode, the host's Ultra mode, and the host's normal mode with Optimax on.

1. **Plan quality.** The accepted-result rate with Optimax is at or near Ultra mode. The internal gate is non-inferiority: the one-sided 95% lower confidence bound of the accepted-result rate (Optimax arm minus Ultra arm), paired by task, is above -5 percentage points.
2. **Parallel speedup.** Wall time with Optimax is at or near Ultra mode on decomposable tasks, and clearly below the normal mode there. Sequential tasks are not made slower.
3. **Cost.** Materially lower than in Ultra mode. The internal gate is that the one-sided 95% upper confidence bound of the Optimax/Ultra token ratio is below 0.90, so Optimax is at least 10% cheaper. Tokens count input, output and cache writes. Cache reads are excluded, as in the routing tie-break, and the figure that includes them is reported too. On subscriptions the share of the host's window or credits used is reported beside it.
4. **Better than Ultra.** Claimed only if the lower bound of the accepted-result rate difference (same interval, paired by task) is above 0.

**Evidence the release must produce.** A paired A/B against the host's normal mode and its Ultra mode on the same tasks, on each host that has an Ultra mode. It reports wall time, accepted-result rate, and tokens and quota use read from the host's own numbers, per arm, with confidence intervals. The task set is frozen and pre-registered, with each acceptance check written before any run, and the protocol is in architecture section 9.3. The own-workload harness runs it in 0.8, because the Advisor and the plan card both ship in 0.8. The public benchmark adds the Ultra arm in 0.9 (section 9).

**How it is delivered.** Planning before work and parallelization are core Optimax value and count in comparisons (D37). The kernel supplies the mechanisms: the scheduler and learner choose the cheapest rung that has earned each step, admission and the run table let parallel work run within a width cap and write leases, context budgeting keeps parallel workers from paying for the same context twice, and memory carries what earlier runs learned. The planning and parallel-decomposition packs (the Advisor and the plan card) decide the plan and the width. They sit in the workflow layer and are the first-priority packs. The host's own runners execute; Optimax runs no agents.

**Internal release gates (owner, 2026-12-04).** Goals 1, 3 and 4 above carry the numbers: a margin of -5 percentage points, a token ratio bound of 0.90, and a difference bound of 0. These gates are internal only and never public; D12 stands. The protocol and the sample size are in architecture section 9.3.

## Summary

Optimax is the minimal kernel for general AI work on Claude Code and Codex. It schedules which model does each task and learns from the results, isolates and limits delegated work, assembles context and memory, and attributes per-run usage from the hosts' own numbers. Patterns such as advisor consultation and review ladders are workflow packs on top of the kernel, and dashboards and team views are solutions built on the workflow layer.

The value proposition is Ultra-level planning and parallelization without the Ultra cost (above, D37). Learned routing is the cost half of that promise. The planning and parallel-decomposition packs are the quality and speed half.

The public tagline is "Ultra-level planning and parallelization, without the Ultra cost" (2026-12-04, D37). "The right model for every step" is the subline: it says how, because learned routing is how the cost is kept down. Learned routing is still the headline mechanism of the next version. Its internal theme is "routing you can't skip"; public copy says "routing that is never skipped silently", because only managed policy is a true can't-skip tier and D12 rules out public pledges. Optimax compiles what it learns on the user's own work into per-role agents, applies the decision at the spawn call with a hook, checks it at stop, reads back which model actually ran, and records what it cost. It runs no agents. One hook dispatcher per host event is the single mechanism that kernel rules and pack rules register into, so an agent cannot skip Optimax's rules silently (D13).

Optimax shows no meter: the hosts already show usage, and the owner dropped a user-facing cost view on 2026-12-04 (D22). The kernel instead records per-run usage from the host's own data, to measure whether routing really saved money, catch savings that are not real, and later schedule with a budget in mind.

The stance is the exokernel idea: the hosts execute, and Optimax is the smallest layer of resource policy on top. It is a plugin only, with no separate program, daemon, proxy or interface. Success is tracked, not promised, with no fixed numeric target. Under D20, Optimax never does what the host already does and enforces only what is critical, with blocks that are short and bounded.

## 1. The problem

### Agent work is expensive, and the bill is hard to read

Anthropic reports that its customers average about $13 per developer per active day, or $150 to $250 per developer per month [2] (vendor, API-style figures). Many people instead pay a flat subscription with a rolling five-hour window and a weekly cap, and neither Anthropic nor OpenAI publishes those limits in tokens [2][8]. OpenAI's own estimates for a Plus plan run from 6 to 50 messages per five hours on its top model and 17 to 180 on its everyday model [8]. People feel the cost without seeing its cause, as the January 2026 allowance shocks showed [15]. The hosts now show usage themselves. What nobody does is check whether a routing choice paid off, which needs a per-run record joined to the result.

### Naive parallelism multiplies the bill

Anthropic's figures for its research system are about 4 times the tokens of a chat for an agent and about 15 times for multi-agent systems [1], and about 7 times for agent teams in plan mode [3]. Independent work agrees: parallel same-model subagents cost 2.6 to 3.8 times for a gain of 1 to 5 points [12], coordination helped a parallelizable task by 80.9% and made a sequential one 39% to 70% worse [9], and two cooperating agents succeeded about 30% less often than one [10]. So parallel work needs hard limits: a width cap and write ownership that the host does not provide. The kernel enforces them; deciding when to go wide is a workflow. The hosts' Ultra modes plan and go wide well, but at a multi-agent price. Optimax aims to match them at a lower one.

### Stacking plugins adds friction and cost

Every installed skill adds a description to every request [2]. Plugins that add tool definitions can break the prompt cache, and one miss on a long prefix costs about 20 to 25 times a hit on current pricing (derived from vendor tables) [4][14]. An add-on that ignores its own footprint becomes part of the problem it claims to solve.

## 2. Vision and stance

### What Optimax is for

Optimax exists so that anyone using an AI agent can spend less per accepted result and trust that the tool adds no hidden cost of its own. Its promise on routing is that an agent cannot skip it quietly: compliance is automatic, and any skipped step is recorded and shown. The public tagline is "Ultra-level planning and parallelization, without the Ultra cost". "The right model for every step" is the subline, the how: routing keeps the cost down. "An exokernel for AI agents" stays the description for engineers.

### The exokernel stance

An agent session has three scarce resources: process (which model, at what effort, does each delegated task), context (what enters the window) and memory (what persists). A fourth, accounting, says what each run used. An exokernel keeps its own policy minimal and lets the application decide. Optimax measures, schedules and compiles policy; the host decides and executes. Its hooks apply a compiled decision to the spawn call and check it again at stop, and its generated files are ones the host already loads. The user's chosen session model stays the Orchestrator.

### Three layers

The **kernel** is the smallest set of mechanisms that every pattern of AI work needs and the host does not provide: scheduling and learning, spawn admission (width cap, write leases, limits), the enforcement mechanism, context, memory and per-run attribution. The **workflow layer** is policy built on kernel mechanisms: "consult an advisor before planning", "review until two clean passes", "write the test first", plan cards and completion rules. First-party workflow packs ship in the same plugin, and the list is in the backlog. **Solutions** are views and products over kernel data: dashboards, usage views, single sign-on and gateways. A mechanism is kernel if every pattern needs it; a decision about whether or how work proceeds is workflow; anything that only presents data across hosts, users or organisations is a solution. Placement is not priority: the planning and parallel-decomposition packs sit in the workflow layer but are core value (D37).

### What Optimax is compared on

Optimax is compared with other tools on kernel capabilities (process, context, memory and accounting) and on planning and parallelization. The main reference point is the hosts' own Ultra modes. Planning and parallelization were added on 2026-12-04 (D37); this section said "kernel capabilities only" before, and D37 amends D31 on that point. The competitor study screens multi-job tools (about 108) and lists single-job tools in its Limits (D31).

The competitor study is re-screened with planning and parallelization columns (owner, 2026-12-04). It counts every tool with parallel-group features and every tool with planning-before-work features.

### Why this stance fits the market

The hosts are absorbing orchestration: per-subagent model and effort, a native advisor, workflows, agent teams, worktrees and memory on Claude Code, and default-on subagents, custom agent files and memories on Codex [5][6][7]. Standalone orchestrator UIs are crowded and fragile businesses. A thin layer under the hosts avoids that trap, and when a vendor ships learned routing, Optimax becomes the neutral auditor that asks whether it saved money on your tasks.

## 3. Principles

1. **Evidence before claims.** The unit is cost per accepted result, measured on the user's own work. Vendor and self-reported savings headlines are hypotheses.
2. **Host first (D20).** Optimax does not do what Claude or Codex already does. It guides through host-native features, enforces critical outcomes with hooks and announces every responsibility it takes over. This is a binding design rule, not a public pledge.
3. **Never break the prompt cache.** Ship skills, agents and hooks instead of tool definitions, keep tool sets static, avoid volatile prompt text, and route through subagents so the main cache stays intact [4].
4. **Local-first, no telemetry, OSI-licensed curated tools.** Transcripts are read locally and only derived numbers are written.
5. **Consent before change.** Installing enables nothing. Config changes start as a dry-run diff, live in plugin-owned directories where possible and revert cleanly on uninstall. Hooks write only Optimax's own state.
6. **Quiet by default, with a tested overhead budget.** Description tokens, loaded skill size (at most 1,500 words per skill, 2,000 per reference) and hook latency are checked in CI and apply to every pack.
7. **Solo first, then teams through git.** A team adopts Optimax by committing a file, with no admin ticket and no server.
8. **First-party transports only.** Work moves between providers only through each vendor's own CLI or plugin. Optimax never proxies subscription credentials.
9. **Compliance is free; skipping is never silent.** Whatever can be automated is done by a hook, so the model has nothing to skip. Whatever cannot is held at a registered choke point or recorded and shown. Enforcement never blocks the user's own choices.
10. **Portable skills, per-host hooks.** Skills are portable. Hooks are written per host. Host manifests are the only manifests. Optimax never claims enforcement a host cannot provide.
11. **Mechanism in the kernel, policy in packs.** The kernel provides the means; whether a workflow should use them is the pack's decision.

## 4. Who it is for

| Persona | Situation | Jobs to be done |
|---|---|---|
| Solo developer on a Claude Max plan | The subscription window is the binding limit, and parallel sessions burn it quickly | Stop paying for a strong model on easy subtasks. Know that parallel work is limited and owned. |
| Codex Pro user | Plan allowance and credits, subagents on by default | Pick the right model and reasoning effort per agent role. |
| Team lead | Several people on the same repository | Learn which model and effort works for the team's task types, share that learning without a server, and put team decisions in files the agents already read. |
| Knowledge worker using Claude Code or Codex for research and documents | Long documents, multi-round chats, a seat allowance shared with chat and Cowork | A "cheap draft, strong review" choice they can follow. Document context through Graphify's document mapping. |
| Pack author (first-party now, third-party later) | Wants to add a work pattern | A stable manifest and syscall surface, and conformance tests that give the pack the kernel's guarantees. |

A team or organisation that wants enforcement nobody can switch off uses managed settings, the only tier where skipping is truly blocked; a solo developer has no administrator, so it does not reach them. Control features are built for coding first, where tests can check outcomes. Cowork and ChatGPT follow through the same plugin format once per-subagent model control there is verified.

## 5. Kernel capabilities

### Process: routing, learning, admission

**Learned routing.** Optimax generates per-role agent definitions (implementer, reviewer and verifier, with researcher and writer mapped to the host's general-purpose agent) for Claude Code, and custom agent files plus `[agents]` defaults for Codex. It chooses model and effort per invocation on the subagent call, which keeps the main conversation's cache intact. A spawn hook applies the learned rung, so the orchestrating model names only the role and tier and cannot skip or override the routing without it being recorded. The hook is registered at PreToolUse and at the `agent.spawn` mod hook, which covers teammates and resumes. Before any result is credited to a model, Optimax reads back which model actually ran, since a forced environment variable, an allowlist substitution or a fallback chain can silently change it [5]. The host's built-in `Explore` and `Plan` agents are left alone: observed, never routed or learned. A dry-run diff comes first, Codex role files need one consent with a backup and then recompile silently, and uninstall reverts cleanly.

**The learner.** The five-run window is kept (D9), under policy v7. For each cell (host, role, tier floor), every independently assessed run is scored 0 to 5, and its task class is recorded for reports; per-class positions come later. With five eligible runs on the current rung, an average of 4.5 or lower moves the cell up one rung, and one capability failure moves it up at once. A cell moves down after 3, 4 or 5 straight 5s depending on risk, never below a floor, and a down move that does not hold is reverted. Risky work, reviews, security work and the Advisor move down only after 10 straight 5s. Cost never moves a rung up; it can only hold a down move that saves less than 10% in tokens. Pooled priors from teammates never move a rung. The Executor ladders run from Haiku to Fable on Claude and Terra to Sol on Codex, with tier floors from `low` to `design`. A role added by a pack brings its own ladder.

**Admission.** The kernel enforces limits that a plan or the user sets. Live writers never exceed the width cap, and write ownership must be disjoint, with a worktree for the second concurrent writer. The kernel does not decide the width. A later release adds budget-aware scheduling, which would read per-run usage and the host's own rate-limit fields.

**Cross-host dispatch.** `/optimax:dispatch` (0.10, opt-in, D6) sends a bounded task to the other host's first-party CLI on the user's yes and returns it as a run in the same table. It uses `codex exec`, OpenAI's `codex-plugin-cc` [17] and `claude -p` only once Anthropic's terms are verified [16]. Optimax never proxies subscription credentials.

### Context

The kernel decides what enters each window, through which cache-safe channel and within one shared budget: a small SessionStart state block, deny reasons and a contract channel for parallel workers. It never uses per-call context, which was measured to break the prompt cache. The context stack is three OSI tools, each with a single owner: Graphify for code structure, LeanCTX for reads, syntax-tree reads, sandboxed output, search and fetch, and agentmemory for memory. Under D20, LeanCTX functions that duplicate host built-ins (Read, Grep, Glob, WebFetch) are off by default until they clear the same pre-registered evidence bar that removed shell compression. There is no document tool (D8): Graphify's document mapping calls an LLM to index documents, so indexing uses tokens and sends document content to the model provider.

### Memory

agentmemory stays on everywhere, alongside the host's auto memory (D29). Claude's auto memory is machine-local and Codex's memories are off by default and skip chats that used MCP tools [22], so agentmemory covers cross-host, cross-machine and team recall. The kernel controls duplicate recall between the two. Team decisions can be published as rules in files agents already load (`.claude/rules/optimax-*.md` and a section of `AGENTS.md`), with provenance and expiry, through pull requests. Concurrent sessions never overwrite each other's scores: each session writes its own append-only shard of the ledger, git merges the shards, and the learner reads them in one deterministic order. Sync turns on automatically in on sessions when `.optimax/team.json` is committed, and only derived facts are shared, never transcripts [19].

### Usage attribution, with no meter

For every delegated run the kernel records which tokens and which cost it used, read from the host's own numbers (OpenTelemetry where enabled, local transcripts and Codex rollouts otherwise) and joined to the run. The hosts already show usage, and Optimax adds no meter, no dollar or quota view, no quota-weighted cost and no calibration (D22). The records serve three purposes: learning evidence, measured savings and the detection of false savings (a cheaper rung that needs rework and costs more), and a possible later input to budget-aware scheduling. Net savings is produced only by the own-workload A/B harness, as internal evidence. Adapters are pinned to host versions and refuse to guess when a log format changes, because both vendors describe their log formats as internal [18]. An opt-in status-line snippet can show Optimax's state beside the host's own rate-limit fields, never a recomputed cost (D30).

### Enforcement: hooks you can't skip silently

The owner's requirement (D13) is that agents cannot skip Optimax's instructions. Hooks are the one place a host runs code regardless of what the model decides. The kernel supplies one dispatcher per event, run by the same rules for kernel and pack rules: an off switch checked first, user tokens, one-line deny messages that name the next step, a shared loop guard of at most two blocks per turn, fail-open behavior with a ledgered error, and latency and output caps checked in CI.

**What hooks do automatically.** Turning Optimax on when the user has set a default, reserving each run and its ledger row, setting the model and effort of each delegated call, recording a receipt with the model that ran, injecting the shared contract and recording declared test results. The model does none of this, so there is nothing for it to skip. The model names the role and tier in one header line, writes the brief and accepts or rejects work on a reviewer score, a gate or host review evidence. A missing header takes the role floor.

**What the kernel holds, and only here.** A spawn over the plan's width cap or with overlapping write paths; writes to Optimax's or the host's control files; the model turning Optimax off, which is the user's switch; and ending a session while ledger rows are unpushed when sync is on. Every block gives one line with the exact next step. Rules that deny a root edit, require an advisor consultation or hold a stop for unassessed runs are workflow packs, with their own default modes (see the backlog). Shell writes by the root model are recorded through a working-tree fingerprint at stop, not blocked (D15).

**Defaults in 0.8.** On Claude Code the spawn router, admission, receipts, the stop hold, user-only off and self-protection are on by default. The existing `audit` mode, where gates record instead of blocking, is the documented opt-out; it is ledgered, and managed policy can pin the mode. Each blocked stop is an extra turn, ledgered as enforcement overhead. Codex ships as partial/audit with an explicit parity table, because Codex hooks need user trust, do not run in cloud orchestration, and several behaviors are unverified. Codex enforcement is gated in 0.9 on a live test with a trusted hook. Managed policy is documented by the vendors but could not be tested in the lab.

**What the user sees.** `/optimax:audit` joins transcripts and the ledger and prints a compliance rate, which is the product claim. Each session records an enforcement level (`full`, `partial` or `audit`), so reports never overclaim. The 0.8 release is gated by an entry test: the routing rewrite and the stop hold must work when shipped from the plugin, not only from project settings.

**What enforcement can and cannot guarantee.** It can make compliance automatic and skipping visible. It cannot make skipping impossible. A model can still change files through Bash scripts and codegen, MCP write tools or host paths that never use the spawn tool (workflows, `/batch`, teams). Users can disable hooks, and on Codex hooks run only after the user trusts them. Optimax detects these paths where it can (the working-tree fingerprint, orphan-run capture, a missing heartbeat, transcript counts in the audit), and where it cannot enforce, the ledger says so. The only can't-skip tier is an admin force-enabling the plugin through managed settings, which is admin consent and not a repository file.

## 6. The workflow layer

The workflow layer holds Optimax's opinions about how work should be done, written as packs against the kernel interface: a manifest that declares roles, rules, takeovers, tokens, context templates, ladders and default modes, plus a small set of operations for spawning, scoring, plan admission, context and memory. The first-party packs are the Optimax Advisor (mandatory on Claude Code, with its own ladder, enforced at plan exit; native advisor output satisfies it, D23), the plan card kept alongside plan mode (D24), completion rules, delegation discipline (an opt-in root-write gate after a false-block probe, D15) and the review ladder. Team modes, best-of-N, test-first and compliance checks are later. The planning and parallel-decomposition packs, the Advisor and the plan card, deliver the value proposition and are the first-priority packs (D37). Packs are not separate plugins in 0.8, and a repository file never enables one. Every pack meets the same word caps, latency limits and consent rules as the kernel. The backlog lists each pack, what it needs from the kernel and its status; this document does not describe their behavior.

## 7. What Optimax will not do

- **No runtime, scheduler, UI, daemon or proxy.** Optimax does not run or schedule agents itself, and a proxy risks stripping cache markers, which the vendor warns bills the whole history as uncached on every turn [4].
- **No meter.** No report command, no dollar or quota view, no quota-weighted cost, no subscription calibration. The hosts show usage.
- **No rebuilding of what hosts already provide:** subagents, worktrees, parallel runners and workflows, agent teams, native memory stores, the Claude advisor, or the built-in `Explore` and `Plan` agents.
- **No second copy of host work.** No second plan, exploration pass, test run, review or transport where the host or a first-party plugin already provides one (D20).
- **No shell-output compression**, and no history rewriting.
- **No telemetry.** Not by default, and not as a hidden option.
- **No cross-provider dispatch without the user's yes.**
- **No blocking of model switches or of the user's own choices.** Root-edit gating is an opt-in pack, not a kernel behavior.
- **No enforcement claims a host cannot support**, and no claim that agents cannot skip Optimax unless managed policy is in place.
- **No silent pass.** A gate that cannot be met within the loop guard records an enforcement failure and shows it.

**Why shell compression was dropped.** Earlier versions bundled RTK, a hook that shortens shell output. A pre-registered cross-lane evidence review found no saving beyond noise: +2.7% on cost for hook filters (95% interval -0.9% to +6.3%, 8 studies) and +10.9% for proxies (-10.1% to +31.9%, 4 studies). The hosts' own output limits are relied on instead, to be reopened only by a top-grade study showing at least a 3% saving or a paired A/B on the user's own workload. That is the standard Optimax now applies to itself. The same review rejected 47 other items, most of them proxies, gateways and daemons (D4), credential pooling (D6), inactive or restrictively licensed tools, tools needing model internals, and features that duplicate a native one.

## 8. Redundancy map

"Defer" means use the native feature and remove ours. "Complement" means keep it thin and add only what the host lacks. "Own" means there is no native equivalent. This lists kernel rows; advisor, review and parallel-execution rows are in the backlog.

| Optimax capability | Native status (as of 2026-12-02) | Optimax's role |
|---|---|---|
| Model and effort routing | Mechanism exists on both hosts. No cost-aware router found. | **Complement.** Generate native config from learned results. Read back the model that ran. |
| Outcome scoring ledger | No native equivalent. Native tools report usage and cost, not task quality. | **Own.** This is the core differentiator. |
| Usage accounting | Hosts report usage per session, in their own views. None joins usage to a routing decision. | **Complement.** Attribute per run from the host's numbers, internally. No meter. |
| Memory | Native on both, host-local. None crosses hosts or machines. | **Complement.** Own only cross-host, cross-machine and team scope. Rules in AGENTS.md and CLAUDE.md. |
| Code graph, reads, sandbox, search and fetch | Partial or native. | **Complement** where measured savings exist, otherwise **defer.** Do not deny native tools, since denying one can invalidate the cache. |
| Team ledger sharing | None. Claude Projects belong to one user. Admin reports show cost per person, not quality. | **Own**, git-backed and host-neutral. Cross-user views are solutions. |
| Session-start context | Native hooks with different caps (10,000 characters on Claude, about 2,500 tokens on Codex). | **Own**, kept small and re-injected after compaction. |
| Skill packaging | Shared SKILL.md standard on both hosts. | **Complement.** Host manifests only, with an Agent Skills format check. |
| Built-in `Explore` and `Plan`, running tests, subagent prompt guidance, turn and budget caps | Native on both hosts | **Defer.** Observe, record results, add only the header, owned paths and acceptance check, and compile `maxTurns` per role. |
| Enforcing delegation policy | Hosts provide hooks, managed settings and agent tool allowlists. No native feature makes a model follow a third-party policy. | **Own, per host**, built on host hooks. Managed settings are the only can't-skip tier. |

Rows marked Own that change host behaviour are takeovers, listed in the architecture's takeover registry and announced to the host agent. The research's "not found" results come from summarized fetches of vendor pages, so they mean "not in the pages read". Both vendors move quickly, so the map is reviewed every release.

## 9. How we will know it worked

Success is tracked from the public benchmark, from own-workload A/B tests (same tasks with routing off and on) and from the Ultra A/B (same tasks in the host's normal mode, its Ultra mode and the normal mode with Optimax; see the value proposition). It is reported as measured, without a public numeric target:

- against Ultra mode: accepted-result rate, wall time, and tokens and quota use per accepted result (D37),
- cost per accepted task, in API dollars, from per-run attribution,
- acceptance,
- the cache-hit ratio with and without the plugin,
- adoption: installs from both official marketplaces [21], the share of users who turn routing on and keep it on, and the share of runs in cells with at least five runs (below 50% the learner is not converging, and Optimax alerts),
- the compliance rate from `/optimax:audit`: the share of delegation activity that went through the hooks, with unattributed changes, orphan runs and overrides counted against it.

The honest context: no source measures the share of total agent spend saved by routing at equal quality on real traffic. The best published figures are a vendor's 11.9% lower cost per task from its advisor pairing [13] and an independent paper's frontier cost falling to 33% to 44% on samples of 50 to 75 tasks, with 50% more wall-clock time [11]. Of the deep research's 934 claims, 155 claim a saving and only 31 of those are verified; no verified, independent measurement of billed cost per accepted task exists. Every saving figure in this plan is a hypothesis for the 0.8 own-workload A/B. The benchmark has two stages: 0.8 runs paired own-workload A/Bs from the per-run records, including the internal Ultra A/B (architecture section 9.3), and 0.9 publishes a public benchmark of about 30 tasks, split between decomposable and sequential work, with routing on and off and a cache arm. Width outcomes are tracked in the backlog.

**Trust.** Overhead budget in CI for description tokens, skill size and hook latency, for the kernel and every pack, with net savings (including Optimax's own overhead) from the A/B harness only. A feature with zero or negative net saving is dropped. Rows whose observed model did not match the request are counted and excluded, and grader agreement with executable gates is measured. Each session carries an enforcement level, Codex and cloud gaps are published in a parity table, and enforcement continuations are counted against savings. Zero telemetry, backed by a privacy statement and readable source.

## 10. Roadmap

| Version | Theme | Kernel outcomes | Packs |
|---|---|---|---|
| **0.8, "Routing that is never skipped silently"** | Route by evidence, and make skipping never silent | Per-role compiled routing (dry run, apply, revert), spawn router at PreToolUse and `agent.spawn`, read-back, one dispatcher per event with a shared loop guard, the pack manifest and conformance suite, admission, per-run usage attribution and the opt-in status snippet, ledger shards, `/optimax:audit` with the compliance rate, memory scopes, word caps in CI, own-workload A/B with a cache-hit arm and the Ultra arm (internal gates, architecture section 9.3), marketplace submission. Entry gate: plugin delivery of the rewrite and the stop hold. Codex partial/audit | Advisor and plan card (first priority, D37), completion, delegation discipline (opt-in) |
| **0.9, "Learn and prove"** | Routing that proves itself | Learner conformance on the richer ledger, compaction and quarantine, Codex enforcement after a live-test gate, public benchmark v1 with the Ultra arm | Width benchmark (first priority, D37) |
| **0.10, "Team and cross-host"** | Share learning, use both plans | Git fold for team reports, rules published to native files, opt-in dispatch with confirmation | Team rules, cross-host suggestion |
| **Later** | Budget-aware scheduling | Per-run usage and host rate-limit fields as scheduler inputs; no meter | Best-of-N, team modes |
| **1.0** | Prove it | Published benchmark and A/B results, schema 3 frozen, supported host-version matrix pinned, a red-team bypass suite | Per the backlog |

**Deferred or cut:** a user-facing meter, automatic cross-provider dispatch as a default, a local-model rung, an admin report, a self-hosted sync server, blocking model-switch hooks, plugin mods beyond `agent.spawn`, and Cowork control features until per-subagent model control there is verified.

## 11. Decision log

D1 to D12 were confirmed by the owner on 2026-12-02. D13 and D14 were typed by the owner the same day and later revised. D15 to D20 were decided or typed on 2026-12-02 (D16 by the Orchestrator on Advisor advice, not put to the owner). D21 to D31 record the owner's cards of 2026-12-03 and 2026-12-04. D32 to D36 (policy v7) are listed in the architecture document. D37 records the owner's value proposition of 2026-12-04. Tags: none is kernel, [W] workflow layer, [S] solution layer. The full text of every row, with its rationale and components, is in the architecture document; moved rows are in the backlog.

| ID | Decision | Status |
|---|---|---|
| D1 | Claude Code and Codex for any work; Cowork and ChatGPT later; control coding-first | Decided 2026-12-02 |
| D2 | **Withdrawn.** The unified cost meter (QWC) is dropped; per-run attribution replaces it (D22) | Withdrawn 2026-12-04 |
| D3 | Teams git-native first; the self-hosted sync server is later [S] | Decided 2026-12-02 |
| D4 | Plugin only: skills, hooks and generated native agent config; no CLI, daemon, proxy or UI | Decided 2026-12-02 |
| D5 [W] | The Advisor pattern and its yield rule, amended by D23 | Relocated to the backlog |
| D6 (K, W, S) | Cross-provider dispatch is opt-in with confirmation, first-party only, in 0.10; suggesting it [W]; the headroom view [S] | Decided 2026-12-02; reconfirmed under D20 on 2026-12-02 (decision card): Optimax keeps `/optimax:dispatch` |
| D7 (K, W) | Kernel: a width cap and write leases set by a plan. The plan card [W] (D24) | Decided 2026-12-02; split 2026-12-04 |
| D8 | No document tool; Graphify's document mapping | Decided 2026-12-02 |
| D9 | Keep the five-run rule; cost never moves a rung up. Amended: cost may hold a down move as a tie-break | Decided 2026-12-02; amended 2026-12-04 |
| D10 | Lead with routing in the kernel. The meter clause is withdrawn; the A/B harness is the proof. Routing is the cost half of the value proposition (D37). The public tagline leads with the value proposition, "Ultra-level planning and parallelization, without the Ultra cost", and "The right model for every step" is the subline | Decided 2026-12-02; amended 2026-12-04 |
| D11 [S] | Community priors export: opt-in, off by default, schema reserved | Relocated |
| D12 | No public success bar or yield pledge; internal principles only | Decided 2026-12-02 |
| D13 (K, W) | Enforcement via hooks that automate bookkeeping and hold at few choke points; one dispatcher per event; root-edit block opt-in and the unassessed-run stop gate (only while a run is open, accepting host review and advisor output) are packs [W]; a missing header defaults to the role floor | Decided 2026-12-02; refined 2026-12-03; confirmed with additions 2026-12-04 |
| D14 | Host manifests only; a build guard against a root `plugin.json`; an Agent Skills check. History: the Agent Plugins 1.0 manifest was dropped entirely on 2026-12-03 | Decided 2026-12-02; revised 2026-12-03 |
| D15 [W] | The root-write gate, opt-in after a probe; shell writes recorded by the stop fingerprint | Relocated; amended 2026-12-03 |
| D16 | Ledger concurrency: per-session shards with HLC identity | Made by the Orchestrator, not put to the owner |
| D17 (K, W) | Fable ladders: Executor in the kernel; the Advisor ladder is pack data [W] | Decided 2026-12-02; implemented in 0.7.1 |
| D18 | Design Ladder: a `design` Executor tier | Decided 2026-12-02; implemented in 0.7.1 |
| D19 | `business_doc` merged into `design` | Decided 2026-12-02; implemented in 0.7.4 |
| D20 | Host-first charter; LeanCTX duplicates off by default | Typed 2026-12-02 |
| D21 | Kernel scope: process, context and memory with per-run attribution; work patterns in the workflow layer; solutions on top | Decided 2026-12-04 |
| D22 | No user-facing meter; per-run usage recorded from 0.8 | Decided 2026-12-04 |
| D23 [W] | Optimax Advisor kept (mandatory, own ladder, enforced at plan exit); native advisor output satisfies the gate | Decided 2026-12-03 and 2026-12-04 |
| D24 [W] | Plan card kept alongside plan mode | Decided 2026-12-03 |
| D25 | Word caps: 1,500 per `SKILL.md`, 2,000 per reference, in CI | Decided 2026-12-03 |
| D26 | Codex role files: one consent with backup, then silent recompiles | Decided 2026-12-03 |
| D27 | Built-in `Explore` and `Plan` left alone | Decided 2026-12-04 |
| D28 | `agent.spawn` mod hook in 0.8 as well as PreToolUse | Decided 2026-12-04 |
| D29 | agentmemory on everywhere | Decided 2026-12-04 |
| D30 | Opt-in status-line snippet with host rate-limit fields | Decided 2026-12-04 |
| D31 | Competitor study: screen multi-job tools only; single-job tools in Limits. Amended by D37: planning and parallelization are compared too, and the study counts all parallel-group and planning-before-work features | Decided 2026-12-03; amended 2026-12-04 |
| D37 (K, W) | Value proposition: Ultra-level planning and parallelization without the Ultra cost, proven by an A/B against the host's normal and Ultra modes. Planning and parallelization are core value and count in comparisons; their packs [W] are first priority, and the kernel supplies the mechanisms. Settled the same day: the tagline, the internal release gates and the A/B protocol (architecture section 9.3), and the plan card ships in 0.8 | Decided 2026-12-04 (owner) |

## 12. Risks

1. **Optimax costs more than it saves.** Skills, hooks and extra assessments all use tokens. The A/B harness measures net savings including Optimax's own overhead, and any feature with zero or negative net saving is dropped.
2. **Savings credited to the wrong model.** A forced model variable, an allowlist or a fallback chain can change what ran. A ledger row counts only after read-back confirms the model, and a lenient grader is checked against executable gates.
3. **Log formats change under us.** Adapters are pinned per version, refuse unknown formats loudly, and a nightly check runs against the newest host versions.
4. **Optimax itself causes cache misses.** Skills that set a model, mid-session tool changes and per-turn prompt text can do it. Optimax lints for them and the benchmark includes a cache-hit comparison.
5. **The learner never converges.** Cells may be too sparse and models change often. Optimax alerts below 50% of runs in cells with enough history, and pooled priors never move a rung.
6. **Vendors ship the same thing.** The redundancy map is reviewed every release, and Optimax steps aside and audits instead. Each takeover is registered.
7. **Terms and supply chain.** Subscription terms are changing, and marketplace skills are a documented supply-chain route [20]. Dispatch uses only first-party tools, Optimax collects no telemetry and ships pinned releases.
8. **Hooks add latency or drift.** Gates use only the standard library on hot paths with CI limits, and hook input fields are pinned per host version.
9. **Enforcement gaps on Codex and cloud are hidden.** Codex ships as partial/audit with a parity table, each session records its enforcement level, and the audit reports the compliance rate.
10. **Enforcement raises cost.** Each Stop continuation is an extra model turn, and no run measured its cost. The shared loop guard, ledgered overhead counted against savings and the `audit` opt-out limit it.
11. **Pack interactions.** Several packs in one dispatcher could exceed shared budgets or conflict. The conformance suite and the ordering rule are the mitigation, and 0.8 allows first-party packs only.
12. **Ultra-level results are not reached.** Optimax may not match Ultra mode on acceptance or speed, or the saving may vanish once its own planning and review turns are counted. The Ultra A/B is the test. Until it shows the result, the claim stays out of public copy, and the planning packs are revised on what it shows.

Risks about width outcomes and false blocks from root-edit gating moved to the backlog with their packs.

## 13. Sources

Labels follow the research notes. **Vendor** means the vendor describing its own system: reliable on mechanics and prices, self-interested on results. **Independent** means a third party measured it, and preprints are marked as such. **Self-reported** means a project's own README or site. Several vendor pages were read through a summarizing fetch, so exact numbers should be re-verified before they go into code.

**Vendor documentation and posts**

1. Anthropic, multi-agent research system (vendor): https://www.anthropic.com/engineering/multi-agent-research-system
2. Claude Code, manage costs (vendor): https://code.claude.com/docs/en/costs
3. Claude Code, agent teams (vendor): https://code.claude.com/docs/en/agent-teams
4. Claude Code, prompt caching (vendor): https://code.claude.com/docs/en/prompt-caching
5. Claude Code, subagents (vendor): https://code.claude.com/docs/en/sub-agents
6. Claude Code, dynamic workflows (vendor): https://code.claude.com/docs/en/workflows.md
7. Codex, subagents (vendor): https://learn.chatgpt.com/docs/agent-configuration/subagents
8. Codex, pricing and limits (vendor): https://learn.chatgpt.com/docs/pricing
9. Google Research, scaling agent systems (vendor research lab; preprint https://arxiv.org/abs/2512.08296): https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/

**Independent research (preprints unless noted)**

10. CooperBench: https://arxiv.org/abs/2601.13295
11. Delegent: https://arxiv.org/pdf/2611.33098
12. "When are parallel subagents effective for coding?" (independent preprint; the cost multiple is partial after verification in the deep research): https://arxiv.org/pdf/2611.33893
13. Anthropic, the advisor strategy (vendor, self-reported): https://claude.com/blog/the-advisor-strategy
14. Claude API pricing (vendor): https://platform.claude.com/docs/en/about-claude/pricing

**Work, adoption and teams**

15. The Register, usage limits, January 2026 (independent press): https://www.theregister.com/2026/01/05/claude_devs_usage_limits/
16. The Register, subscription OAuth terms, February 2026 (independent press reporting a vendor policy): https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access
17. openai/codex-plugin-cc README (vendor): https://raw.githubusercontent.com/openai/codex-plugin-cc/HEAD/README.md
18. Claude Code, monitoring usage (vendor): https://code.claude.com/docs/en/monitoring-usage.md
19. Unblocked, shared agent memory for teams (vendor-authored, with its own product to sell): https://getunblocked.com/blog/shared-agent-memory-for-teams/
20. SentinelOne, marketplace skills and dependency hijack (independent): https://www.sentinelone.com/de/blog/marketplace-skills-and-dependency-hijack-in-claude-code/
21. Superpowers (self-reported): https://github.com/obra/superpowers
22. Claude Code, memory (vendor): https://code.claude.com/docs/en/memory
23. Optimax source and releases: https://github.com/alo-exp/optimax

**Deep research, 2026-12-03 (enforcement bundles)**

24. Deep research report (project files, 2026-12-03): seven research lanes plus the T9 enforcement study with local experiments. Verification is partial: 514 of 934 claims have no verifier verdict, and scores are model judgements.
25. B1 router enforcement (vendor documentation, verified quotes; local experiments E1, E1b and E9 on Claude Code 2.1.326 and 2.1.334, one run per condition, run from project-settings hooks): hooks, sub-agents, permissions and prompt-caching pages at https://code.claude.com/docs/en/ , and Codex hooks at https://learn.chatgpt.com/docs/hooks . The experiment logs have no public URL.
26. B2 gates (vendor documentation, verified quotes; local experiments E2 and E5): https://code.claude.com/docs/en/hooks.md , https://code.claude.com/docs/en/env-vars.md and https://code.claude.com/docs/en/sub-agents.md . Plugin delivery of the stop block is untested.
27. B3 managed policy (vendor documentation only; not testable in the lab): https://code.claude.com/docs/en/managed-settings.md , https://code.claude.com/docs/en/settings-reference.md and https://learn.chatgpt.com/docs/enterprise/managed-configuration .
28. Control-plugin study (project files: optimax-next/d20/control-plugin-study.md; about 80 sources, no local experiments, no technique at the top evidence grade) and the audit it answers (project files: optimax-next/d20/advisor-d20-audit.md).

The shell-compression evidence report is an internal pooled analysis that applied a pre-registered rule, and it has no public URL.
