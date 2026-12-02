# Optimax product vision

*Draft for the version after v0.7.0, 2026-12-02. Decisions marked Pending await the owner's confirmation. Optimax is made by [Ālo Labs](https://alolabs.dev).*

## Summary

Optimax helps people spend less to get the same accepted work from AI agents, and it proves the saving with their own numbers. It runs on Claude Code and Codex, and it is meant for any work these agents do, not only code.

The next version changes what Optimax leads with. Until now the pitch was routing that learns. The new front door is a meter: one read-only command that shows what an agent session cost in API dollars and in subscription quota, and what Optimax itself added. Routing, safe parallelism, memory hygiene and team sharing are the upgrades that follow, each held to the same test: did billed cost per accepted result go down, with no loss in quality?

The stance is the exokernel idea Optimax already uses. The hosts (Claude Code and Codex) execute. Optimax measures, and compiles what it learns into files the host already reads. Where a host ships its own version of something Optimax does, Optimax steps aside and measures the native one.

By 1.0 we commit to a public bar. If Optimax does not deliver at least 15% lower quota-weighted cost per accepted task with no drop in acceptance, it ships as a meter and an auditor and nothing more.

## 1. The problem

### Agent work is expensive, and the bill is hard to read

Anthropic reports that its customers average about $13 per developer per active day, or $150 to $250 per developer per month [2] (vendor, API-style figures). Many people instead pay a flat subscription with a rolling five-hour window and a weekly cap, and neither Anthropic nor OpenAI publishes those limits in tokens [2][9]. OpenAI's own estimates for a Plus plan run from 6 to 50 messages per five hours on its top model and 17 to 180 on its everyday model [9]. A range that wide is not something a person can plan around.

The result is that people feel the cost without seeing its cause. Reported allowance shocks in January 2026 [26] show how opaque limits look, and a tool that shows where the spend went has a clear job.

### Naive parallelism multiplies the bill

More agents do not reliably mean faster or better work. Anthropic's own figures for its research system are that agents use about 4 times the tokens of a chat and multi-agent systems about 15 times [1]. Its Claude Code documentation says agent teams use about 7 times the tokens of a standard session when teammates run in plan mode [3]. Sixteen parallel agents building a C compiler cost just under $20,000 [10] (vendor figures).

Independent work agrees. A study of parallel same-model subagents measured 2.6 to 3.8 times the cost for a gain of 1 to 5 points, and at equal cost a single agent matched or beat the multi-agent setup [20]. Google Research found centralized coordination improved a parallelizable task by 80.9% but made a sequential one 39% to 70% worse [13]. In CooperBench, two cooperating agents succeeded about 30% less often than one agent doing both tasks [14].

So the question is not how wide to go. It is whether to go parallel at all, for this task, and nobody is answering that with evidence.

### Stacking plugins adds friction and cost

Every installed skill adds a description to every request, and users now see this in the host's own usage view [2]. Plugins that add tool definitions can break the prompt cache, and one miss on a long prefix costs about 20 to 25 times a hit on current Opus and Sonnet pricing (derived from vendor price tables) [4][23]. Competing workflow plugins also fight over triggers. An add-on that ignores its own footprint becomes part of the problem it claims to solve.

### Most agent use is not coding

In about 1.2 million sampled Cowork sessions in May 2026, software development was 8.7% of use. Business process and operations was 33.4%, content creation 16.4%, research 6.4%, data and business intelligence 5.8%, and document processing 4.1% (Anthropic, first-party, classifier-labelled) [24]. Knowledge workers have different cost shapes: long documents re-read on every turn, long chat sessions (a median of 13 rounds for a blog post versus one human prompt in a typical Claude Code session [25]), and one seat allowance shared across chat, Code and Cowork [2].

A cost tool that only understands code leaves most of the use unserved.

## 2. Vision and stance

### What Optimax is for

Optimax exists so that anyone using an AI agent can see what each step cost, spend less per accepted result, and trust that the tool is not adding hidden cost of its own.

Two plain-language taglines are under consideration:

- "The right model for every step, and proof it paid."
- "Measure first. Route second."

The first is the pending favorite for non-developers. "An exokernel for AI agents" remains the description for engineers.

### The exokernel stance

An operating system kernel manages scarce resources. An agent session has three: process (which model, at what effort, does each delegated task), context (what enters the window) and memory (what persists). An exokernel keeps its own policy minimal and lets the application decide. Optimax follows that shape on top of existing hosts.

> Optimax measures and compiles policy; the host decides and executes.

In practice Optimax does not run agents. It reads the host's logs and telemetry, works out which choices paid off, and writes the result into files the host already loads: agent definitions, Codex agent configuration, settings recommendations, a delegation brief and rules files. The user's chosen session model stays the Orchestrator.

### Why this stance fits the market

The hosts are absorbing orchestration. Claude Code has per-subagent model and effort, a native advisor, dynamic workflows, agent teams, worktrees, memory and cost attribution. Codex has default-on subagents, custom agent files with per-agent model and reasoning effort, and memories [6][7][8]. Standalone orchestrator UIs are crowded and fragile businesses: one category leader lost its company in April 2026 (self-reported repository pages). A thin layer under the hosts avoids that trap, and when a vendor ships learned routing, Optimax becomes the neutral auditor that asks whether the feature saved money on your tasks.

The research found several projects using operating-system language (AIOS, aaOS and others) and none that call themselves an exokernel. That is a claim about what the search found, not proof that none exist.

## 3. Principles

1. **Evidence before claims.** The unit is billed cost per accepted result, measured on the user's own work. Vendor and self-reported savings headlines are hypotheses.
2. **Yield to native.** When a host ships an equivalent, Optimax removes its own version and measures the native one. Any default-stack tool that fails the billed-cost bar leaves the stack.
3. **Never break the prompt cache.** Ship skills, agents and hooks (cache-safe) instead of tool definitions, keep tool sets static in a session, avoid volatile prompt text, and route through subagents so the main conversation's cache stays intact [4].
4. **Local-first, no telemetry, OSI-licensed curated tools.** Transcripts are read locally and only derived numbers are written. Several popular alternatives carry licences that restrict embedding or commercial use, so Optimax recommends only OSI-approved ones.
5. **Consent before change.** Installing enables nothing. Config changes start as a dry-run diff, live in plugin-owned directories where possible, and revert cleanly on uninstall.
6. **Quiet by default, with a tested overhead budget.** Description tokens, loaded skill size and hook latency are checked in CI and published, and the meter's net-savings line includes Optimax's own overhead.
7. **Solo first, then teams through git.** A team adopts Optimax by committing a file, with no admin ticket and no server.
8. **First-party transports only.** Work moves between providers only through each vendor's own CLI or plugin. Optimax never proxies subscription credentials.

## 4. Who it is for

| Persona | Situation | Jobs to be done |
|---|---|---|
| Solo developer on a Claude Max plan | Subscription window is the binding limit, parallel sessions burn it quickly | See where the window went. Stop paying for a strong model on easy subtasks. Know when parallel work is worth it. |
| Codex Pro user | Plan allowance and credits, subagents on by default | Same visibility as on Claude. Pick the right model and reasoning effort per agent role. Compare headroom across both plans. |
| Team lead | Several people on the same repository, host admin consoles show cost by person | Learn which model and effort works for the team's task types. Share that learning without a server. Put team decisions in files the agents already read. |
| Knowledge worker using Claude Code or Codex for research and documents | Long documents, multi-round chats, a seat allowance shared with chat and Cowork | A plain-language view of cost. A "cheap draft, strong review" choice they can follow. Document handling that does not re-read the same PDF on every turn. |

The meter and the advice serve all four. Control features such as routing and width limits are built for coding first, where tests can check outcomes. Cowork and ChatGPT follow through the same plugin format once per-subagent model control there is verified (it was not confirmed in the research).

## 5. What Optimax does

Optimax's name reflects two jobs: **Opti** for cost and **Max** for parallel width. A third pillar handles memory and context, a fourth handles teams, and a small cross-host feature covers using two providers together.

### Opti: spend less per accepted result

**The meter (built first).** A one-command, read-only, zero-config view for Claude and Codex. It reads Claude's OpenTelemetry events where enabled and its local transcripts otherwise, and Codex's session files and telemetry where available. Adapters are pinned to specific host versions and refuse to guess when a log format changes, because both vendors describe their log formats as internal and subject to change [29]. It reports:

- list-price dollars and the cost of cache misses,
- quota-weighted cost (QWC), described below,
- attribution by subagent, skill and plugin,
- Optimax's own overhead, and a net-savings line.

It adds a status-line segment without taking over the user's status line, and it reads transcripts locally and writes only derived numbers.

**Quota-weighted cost.** One number that works for both kinds of payer. For API users it equals list-price cost and matches the bill. For subscription users it is expressed as a share of the window allowance, calibrated per user by recording accumulated list-price cost at the moment the host shows 100% of a window. Until that calibration has been observed, the percentage is labeled an estimate. Codex gives a firm anchor: one credit equals $0.04 at API list price, so list cost times 25 equals credits (a derived consistency, not a vendor statement) [9]. Whether Claude discounts cache reads in quota is unverified.

**Accepted outcome.** A result counts as accepted when an executable gate passes (tests, type checks or an oracle where one exists), the independent score is at least 4, it is not reverted within a set number of commits, and the user did not ask for it again.

**Learned routing.** Optimax generates per-role agent definitions (explorer, implementer, reviewer, verifier, researcher, writer) for Claude Code and custom agent files plus `[agents]` defaults for Codex. It chooses the model and effort per invocation on the subagent call, which keeps the main conversation's cache intact. Before any result is credited to a model, Optimax reads back which model actually ran, since a forced environment variable, an allowlist substitution or a fallback chain can silently change it [6]. Optimax shows a dry-run diff first and reverts cleanly on uninstall.

The learner replaces the older five-run average with a cost-aware rule. For each cell (task class, role, host) it tracks acceptance over the last five eligible runs and effective cost per accepted result (mean QWC including assessment and rework, divided by acceptance). Two rejects in the last three runs moves a cell up at once. Five runs below 0.8 acceptance also move it up. Five fully accepted runs trigger a probe of the rung below, adopted only if both probe runs are accepted and effective cost is under 85% of the current rung, with the gap before the next probe doubling on failure. A cheaper-looking rung above, with effective cost more than 20% lower, can also pull a cell up. Floors are never crossed and every move starts a fresh window. The 0 to 5 score stays for diagnosis. Sending exploration to Haiku is opt-in only, because Haiku's price rises about five times above a 100,000-token prompt [23].

**Delegation brief.** A short template for the Orchestrator: owned files, an acceptance check and a report format. It also says when not to delegate (small tasks, late in a session, large shared context), where subagent overhead runs 2.6 to 6 times [20][21]. This is the cheapest high-value lever in the research: an independent paper attributes roughly three-fifths of its saving to a short instruction telling the main model to delegate tool-heavy legwork, and its small-model subagents collapsed without it [19].

**Cache guard.** A read-only audit at session start that flags settings known to cost money or defeat routing: a forced subagent model, model allowlists, fallback chains, the agent-teams flag, skills that set their own model, non-deferred MCP servers, a native advisor already present, and auto memory already on. A model switch triggers a one-time warning with a cost estimate and never a block by default. The audit output stays under Codex's roughly 2,500-token hook cap and is re-injected after compaction [37]. Optimax also recommends a one-hour cache lifetime for long subagent fan-outs [4].

**Budget advice.** Advisory by default: Optimax picks cheaper rungs and stops dispatching new delegated work as a budget runs down. A hard stop is opt-in. It cannot downshift the user's main session.

### Max: parallelism only when the evidence supports it

Max decides whether to parallelize, how wide, and under what safeguards. It does not run the parallel work.

- **Verdict and width.** For a task, Optimax says parallel, partly parallel or sequential, and sets a width cap. The default is 1. Two or three is allowed for read-heavy fan-out such as review, research and test triage, with a ceiling around five, which matches vendor guidance of three to five workers [3].
- **Ownership check.** Before parallel writes, Optimax checks that workers own disjoint files and requires worktrees. Parallel writes without ownership proof are not recommended.
- **Contract file.** A per-run, append-only file holds interface changes, decisions, the ownership map and bugs already fixed, and is injected into each worker's brief. The evidence is early: in a preprint, one message describing a concurrent change resolved 82% of interference, though the same study found interference in only 1 of 834 real pull-request pairs, so we will not over-engineer it [16].
- **Learned width.** Width is learned per task class from the meter's wall-clock and cost data.

The hosts keep doing the executing. Optimax emits no workflow scripts and builds no task-graph engine.

### Memory and context: three tools, held to the cost bar

The v0.7.0 stack is three tools, each with a single owner: Graphify for code structure, LeanCTX for reads, syntax-tree reads, sandboxed output, search and fetch, and agentmemory for memory. All are OSI-licensed. They stay only while they pass the billed-cost test on Optimax's own A/B harness.

agentmemory is scoped to what the hosts' native memory cannot do: cross-host, cross-machine and team recall. Claude's auto memory is on by default and machine-local, and Codex's memories are off by default and skip chats that used MCP tools by default [36]. Where Claude's native auto memory is on, agentmemory is off by default. Rules and conventions go into AGENTS.md and CLAUDE.md, not into a third store.

For documents, an optional **document pack** recommends markitdown for most conversions and Docling for heavy PDFs, both MIT-licensed [32]: convert once, cache by content hash, retrieve sections rather than whole files. The default stack stays at three tools.

### Teams: share what was learned, through git

- **Git ledger.** Each person has an append-only ledger file. Syncing through git is per project, enabled by a committed `.optimax/team.json`, never per person. Today's versions already do this for one ledger per user.
- **Ledger v2.** Adds task class (six to eight classes, borrowing the Cowork taxonomy for non-code work), role, host, the exact model observed, effort, QWC including assessment and rework, cache-miss cost, wall-clock time, width and the accept or reject result. It stores derived facts only, never transcripts.
- **Pooled priors.** When a cell is sparse, the learner can borrow from teammates' results, from other task classes and, later, from opt-in community aggregates (off by default).
- **Decision rules in native files.** Team decisions are written into files agents already load (`.claude/rules/optimax-*.md` and a section of AGENTS.md), with provenance and expiry. This avoids a new store, and addresses the staleness problem that the shared-memory research flags [30].
- **No admin report yet.** Host admins already have consoles for spend. We will add a report if admins ask.

A self-hosted sync server is deferred and out of scope for this plan.

### Cross-host: use two plans well

A headroom view shows both plans' windows side by side, with advice such as "Claude window 85%, Codex 20%: consider handing this bounded task to Codex." Transport is first-party only: the official Codex plugin for Claude Code, `codex exec`, and `claude -p` only once its terms are verified. Anthropic's terms, as reported in February 2026, bar using Free, Pro or Max OAuth tokens in other products [27], and whether a third-party tool driving `claude -p` is acceptable was not settled. Optimax never proxies subscription credentials.

## 6. What Optimax will not do

- **No runtime, scheduler, UI, daemon or proxy.** Optimax is a plugin (skills, hooks and generated host configuration) plus a small `optimax` command. A proxy risks stripping cache markers, which the vendor warns bills the whole history as uncached on every turn [4].
- **No rebuilding of what hosts already provide:** subagents, worktrees, parallel runners and workflows, agent teams, native memory stores, or the Claude advisor.
- **No shell-output compression.** See the next section.
- **No history rewriting.** Optimax does not edit the conversation to make it smaller.
- **No telemetry.** Not by default, and not as a hidden option.
- **No automatic cross-provider dispatch by default.** The first release provides a headroom view and advice. Dispatch remains an opt-in with confirmation, and any automatic form is a later per-project opt-in.
- **No blocking of model switches by default.** Warn once, with a cost estimate.

### Why shell compression was dropped

Earlier versions bundled RTK, a hook that shortens shell command output. A cross-lane evidence review under a pre-registered rule found no saving beyond noise. The pooled effect for hook filters was +2.7% on cost (95% interval -0.9% to +6.3%, 8 studies), and for proxies +10.9% (-10.1% to +31.9%, 4 studies). One real-agent measurement found +7.6% more cost at low reasoning effort (p=0.004) and no difference at high effort. The report concluded that the hosts' own output limits should be relied on instead, to be reopened only on a top-grade study showing at least a 3% saving or a paired A/B on the user's own workload (internal evidence report, described at the end of the sources).

That is the standard Optimax now applies to itself.

## 7. Redundancy map

This summarizes research on what each host already does. "Defer" means use the native feature and remove ours. "Complement" means keep it thin and add only what the host lacks. "Own" means there is no native equivalent.

| Optimax capability | Native status (as of 2026-12-02) | Optimax's role |
|---|---|---|
| Model and effort routing | Mechanism exists on both hosts (Claude subagent `model` and `effort`, Codex agent files and `[agents]` defaults). No cost-aware router found. | **Complement.** Generate native config from learned results. Read back the model that ran. |
| Advisor consultation | Claude has an experimental native `advisor`. Codex has none found. | **Defer on Claude** when `advisorModel` is set. **Own on Codex** as a custom agent pattern. |
| Outcome scoring ledger | No native equivalent. Native tools report usage and cost, not task quality. | **Own.** This is the core differentiator. |
| Parallel execution | Native on both: Claude subagents, workflows, agent teams, worktrees; Codex subagents and cloud tasks. | **Defer** execution. **Own** the decision to parallelize and the width. |
| Metering | Partial. Per-host, per-machine and list-price estimates. | **Complement.** Prefer telemetry, pin log adapters, own the cross-host roll-up and the cost-per-accepted-result metric. |
| Memory | Native on both, host-local. None crosses hosts or machines. | **Complement.** Own only cross-host, cross-machine and team scope. Put rules in AGENTS.md and CLAUDE.md. |
| Code graph, reads, sandbox, search and fetch | Partial or native. Language-server plugins, native read and search tools and sandboxes exist; no repository-wide graph or syntax-aware reads. | **Complement** where measured savings exist, otherwise **defer**. Do not deny native tools, since denying one can invalidate the cache. |
| Team ledger sharing | None. Claude Projects belong to one user. Admin reports show cost per person, not quality. | **Own**, git-backed and host-neutral. |
| Session-start context | Native hooks, with different caps (10,000 characters on Claude, about 2,500 tokens on Codex). | **Own**, kept small and re-injected after compaction. |
| Skill packaging | Shared SKILL.md standard on both hosts. | **Defer** to native packaging. One source for both hosts. |

Two caveats apply. The research's "not found" results come from summarized fetches of vendor pages, so they mean "not in the pages read", not proof of absence. And both vendors move quickly, so the map is reviewed every quarter.

## 8. How we will know it worked

### The pre-registered bar

By 1.0, Optimax delivers **at least 15% lower quota-weighted cost per accepted task, with no drop in acceptance**, measured on the public benchmark and on own-workload A/B tests (same tasks with routing on and off). If the bar is missed, Optimax ships as a meter and auditor only, and says so.

The honest context: no source measures the share of total agent spend saved by routing at equal quality on real traffic. The best published figures are a vendor's 11.9% lower cost per task from its advisor pairing [22] and an independent paper's frontier cost falling to 33% to 44% on samples of 50 to 75 benchmark tasks, with 50% more wall-clock time [19]. The research's 10% to 40% planning range is unverified. The 15% bar sits inside it and will be judged on measured results.

The benchmark has two stages. Version 0.8 runs paired own-workload A/Bs through the meter. Version 0.9 publishes a public benchmark of about 30 tasks, split between decomposable and sequential work, at width 1 and 3, with routing on and off. It reports billed cost per accepted task and the cache-hit ratio with and without the plugin.

### Adoption

We will measure and publish the following, and set numeric targets after the 0.8 baseline exists. No targets are set now because the research has no baseline for a plugin like this one.

- Installs from both official marketplaces (Claude and Codex). Placement there is where the largest plugins gained reach [34].
- The share of meter users who turn routing on afterward. This tests the "meter first, routing as the upgrade" bet.
- The share of delegated runs that fall in cells with at least five runs of history. If this falls below 50%, the learner is not converging and Optimax alerts on it.

### Trust

- **Overhead budget in CI:** Optimax's own description tokens, loaded skill size (the main skill file is about 3,700 words today) and hook latency, each with a limit. Policy documents (about 4,800 and 6,500 words today) get a word budget and conformance tests.
- **Net savings** shown with Optimax's own overhead included. A feature with zero or negative net saving is dropped.
- **Attribution quality:** rows whose observed model did not match the request are counted and excluded. Grader agreement with executable gates is measured, and the grader is distrusted below about 85%.
- **Zero telemetry**, backed by a published privacy statement and readable source.

## 9. Roadmap

| Version | Theme | Headline outcomes |
|---|---|---|
| **0.8, "Meter and hygiene"** | See the cost and stop the obvious leaks | Standalone meter for Claude and Codex. QWC (estimate until calibrated). Read-only audit and advisor yield. Ledger v2 fields and the accepted-outcome definition. Delegation brief. Per-role generated config with dry-run. Overhead CI budget and a slimmer main skill file. Own-workload A/B. Submission to both official marketplaces. |
| **0.9, "Learn and width"** | Routing that pays, parallelism with limits | Cost-aware learner. Test results wired to the ledger. Width verdict, cap, ownership check and contract file, read-heavy work first. Advisory budget guard. Public benchmark v1. |
| **0.10, "Team and cross-host"** | Share learning, use both plans | Git ledger aggregation and pooled priors. Team decision rules in native files. Cross-host headroom view and advice. Document pack recommendation. Community-priors export schema (opt-in, off by default). |
| **1.0** | Prove it | Published benchmark results against the success bar. Ledger schema v2 frozen. Yield policy honored. Supported host-version matrix pinned. |

**Deferred or cut:** automatic cross-provider dispatch, a local-model rung, an admin report, a self-hosted sync server, the Explore-to-Haiku override as a default, blocking model-switch hooks, task-graph or workflow-script emission, and Cowork control features until per-subagent model control there is verified.

## 10. Decision log

The recommended option is shown. All are **Pending** until the owner confirms.

| ID | Decision | Recommended choice | Status | Why |
|---|---|---|---|---|
| D1 | Who it serves | Claude Code and Codex (CLI, desktop, cloud) for any work. Cowork and ChatGPT later via the same plugin format. Control features coding-first. | Pending | Most agent use is not coding [24], but outcomes are only checkable where tests exist. |
| D2 | Cost unit | One meter showing API dollars and subscription quota (QWC). | Pending | Subscription users cannot act on dollars. Neither vendor publishes quota in tokens. |
| D3 | Teams | Git-native first. Self-hosted sync server only designed later. | Pending | Fits the append-only ledger, keeps data in the team's own git host, no new infrastructure. |
| D4 | Form | Plugin (skills, hooks, generated native config) plus a small `optimax` command. No daemon, proxy or UI. | Pending | Stays cache-safe and avoids the fragile standalone-orchestrator business. |
| D5 | Advisor | Yield to Claude Code's native advisor when `advisorModel` is set. Optimax's advisor otherwise and on Codex. | Pending | Two consult paths would double-bill. Codex has no equivalent [5]. |
| D6 | Cross-provider dispatch | Opt-in with confirmation, first-party transport only. Headroom view and advice first. | Pending | Subscription terms are volatile and limits are opaque. Advice carries little risk. |
| D7 | Parallelism | Evidence-gated width: verdict, cap (default 1), ownership check and contract file, learned per task class. | Pending | The sign of the parallel effect flips by task type [13], and parallel writers are the failure frontier [14]. |
| D8 | Documents | Optional document pack (markitdown, Docling for heavy PDFs). Default stack stays at three tools. | Pending | Mature OSS exists, and the code-centric tools do not cover documents. |
| D9 | Learner | Cost-aware rule replaces the five-run score rule. The 0 to 5 score is kept for diagnosis. | Pending | The goal is lower cost per accepted result, not a higher average score. |
| D10 | Lead with the meter | Next release's front door is a one-command, read-only meter. Routing is the upgrade. | Pending | Value shows in one session with no consent step. Evidence comes before claims. |
| D11 | Community priors | Opt-in export of anonymized aggregate ledger cells. Schema reserved now, built later, off by default. | Pending | Helps sparse cells converge without compromising the no-telemetry principle. |
| D12a | Success bar | By 1.0, at least 15% lower QWC per accepted task with no drop in acceptance. If missed, ship as meter and auditor only. | Pending | A public commitment that can fail is the differentiator against self-reported savings claims. |
| D12b | Yield policy | When a host ships an equivalent, remove ours and measure the native one. Any stack tool failing the billed-cost bar leaves the default stack. | Pending | Applies the shell-compression lesson to everything, including Optimax itself. |

## 11. Risks

1. **Optimax costs more than it saves.** Skills, hooks and extra assessments all use tokens. The net-savings line includes Optimax's own overhead, A/B tests check it, and any feature with zero or negative net saving is dropped.
2. **Savings credited to the wrong model.** A forced model variable, an allowlist or a fallback chain can change what ran. A ledger row counts only after the model that actually ran is read back, and unmatched rows are reported. A lenient AI grader is checked the same way: executable gates (tests, type checks, reverts) come first and grader agreement with them is measured.
3. **Log formats change under us.** Both vendors call their log formats internal. Adapters are pinned per version, refuse unknown formats loudly, and a nightly check runs against the newest host versions.
4. **Optimax itself causes cache misses.** Skills that set a model, mid-session tool changes and prompt text that varies per turn can all do it. Optimax lints for these and the benchmark includes a cache-hit comparison with and without the plugin.
5. **The learner never converges.** Cells may be too sparse, and models change often. Optimax reports the share of runs that fall in cells with enough history, alerts below 50%, and borrows from pooled priors.
6. **Width makes things more expensive.** Parallel work can raise cost without raising quality. The default is width 1, and the benchmark compares width 1 against 3.
7. **Vendors ship the same thing.** Learned routing or a better native advisor could erase part of the value. The redundancy map is reviewed quarterly, and the yield policy means Optimax steps aside and audits instead.
8. **Terms and supply chain.** Subscription terms are changing, and marketplace skills are a documented supply-chain route [31]. Optimax uses only first-party binaries, collects no telemetry and ships signed, pinned releases.

## 12. Sources

Labels follow the research notes. **Vendor** means the vendor describing its own system: reliable on mechanics and prices, self-interested on results. **Independent** means a third party measured it, and preprints are marked as such. **Self-reported** means a project's own README or site. Several vendor pages were read through a summarizing fetch and some were truncated, so exact numbers should be re-verified before they go into code.

**Vendor documentation and posts**

1. Anthropic, multi-agent research system (vendor): https://www.anthropic.com/engineering/multi-agent-research-system
2. Claude Code, manage costs (vendor): https://code.claude.com/docs/en/costs
3. Claude Code, agent teams (vendor): https://code.claude.com/docs/en/agent-teams
4. Claude Code, prompt caching (vendor): https://code.claude.com/docs/en/prompt-caching
5. Claude Code, advisor (vendor, experimental feature): https://code.claude.com/docs/en/advisor
6. Claude Code, subagents (vendor): https://code.claude.com/docs/en/sub-agents
7. Claude Code, dynamic workflows (vendor): https://code.claude.com/docs/en/workflows.md
8. Codex, subagents (vendor): https://learn.chatgpt.com/docs/agent-configuration/subagents
9. Codex, pricing and limits (vendor): https://learn.chatgpt.com/docs/pricing
10. Anthropic, building a C compiler with parallel Claudes (vendor, self-reported): https://www.anthropic.com/engineering/building-c-compiler
11. Cursor, scaling long-running agents (vendor): https://cursor.com/blog/scaling-agents
12. Cognition, multi-agents (vendor): https://cognition.com/blog/multi-agents-working
13. Google Research, scaling agent systems (vendor research lab; preprint https://arxiv.org/abs/2512.08296): https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/

**Independent research (preprints unless noted)**

14. CooperBench: https://arxiv.org/abs/2601.13295
15. CAID, asynchronous software engineering agents: https://arxiv.org/abs/2603.21489
16. "Passes alone, fails together": https://arxiv.org/abs/2609.25396
17. NP-Bench, verifying coordination in parallel coding agents: https://arxiv.org/abs/2610.07261
18. MAST, why multi-agent systems fail (NeurIPS 2025): https://arxiv.org/abs/2503.13657
19. Delegent: https://arxiv.org/pdf/2611.33098
20. "When are parallel subagents effective for coding?": https://arxiv.org/pdf/2611.33893
21. The subagent tax, 23,747 billed turns (one individual's data, secondary, directional only): https://daily.dev/posts/the-subagent-tax-measured-23-747-turns-of-real-billing-data-fbixu1ehv
22. Anthropic, the advisor strategy (vendor, self-reported): https://claude.com/blog/the-advisor-strategy
23. Claude API pricing (vendor): https://platform.claude.com/docs/en/about-claude/pricing

**Work, adoption and teams**

24. Anthropic, how people use Cowork (vendor, first-party, classifier-labelled sample): https://claude.com/blog/how-people-are-using-claude-cowork
25. Anthropic, Economic Index June 2026 (vendor, first-party): https://anthropic.com/research/economic-index-june-2026-report
26. The Register, usage limits, January 2026 (independent press): https://www.theregister.com/2026/01/05/claude_devs_usage_limits/
27. The Register, subscription OAuth terms, February 2026 (independent press reporting a vendor policy): https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access
28. openai/codex-plugin-cc README (vendor): https://raw.githubusercontent.com/openai/codex-plugin-cc/HEAD/README.md
29. Claude Code, monitoring usage (vendor): https://code.claude.com/docs/en/monitoring-usage.md
30. Unblocked, shared agent memory for teams (vendor-authored, with its own product to sell): https://getunblocked.com/blog/shared-agent-memory-for-teams/
31. SentinelOne, marketplace skills and dependency hijack (independent): https://www.sentinelone.com/de/blog/marketplace-skills-and-dependency-hijack-in-claude-code/
32. markitdown and Docling (self-reported repository pages): https://github.com/microsoft/markitdown , https://github.com/docling-project/docling
33. Anthropic knowledge-work plugins (self-reported): https://github.com/anthropics/knowledge-work-plugins
34. Superpowers (self-reported): https://github.com/obra/superpowers
35. ccusage and tokscale, local meters (self-reported): https://github.com/ryoppippi/ccusage , https://github.com/junhoyeo/tokscale
36. Claude Code, memory (vendor): https://code.claude.com/docs/en/memory
37. Codex, hooks (vendor): https://learn.chatgpt.com/docs/hooks
38. Codex, enterprise admin setup (vendor): https://learn.chatgpt.com/docs/enterprise/admin-setup
39. Claude Code, plugin security (vendor): https://code.claude.com/docs/en/plugins/security
40. Optimax source and releases: https://github.com/alo-exp/optimax

The shell-compression evidence report is an internal pooled analysis that applied a pre-registered rule, and it has no public URL.
