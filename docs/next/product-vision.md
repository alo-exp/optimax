# Optimax product vision

*Plan for the version after v0.7.0, 2026-12-02; revised 2026-12-03 (deep research folded in; D20 host-first audit). Decisions D1 to D20 are recorded: D1 to D15 and D17 confirmed 2026-12-02 (D17 on a decision card, implemented in 0.7.1 as policy v5), D18 typed by the owner with its Codex start chosen on a decision card (implemented in 0.7.1), D16 made by the Orchestrator. D13 is refined with the research findings. The design classification (D18) and the `business_doc` merge (D19) were decided by decision card on 2026-12-02; D19 is implemented and released in v0.7.4 (PR 39) as policy v6. D20 (host-first charter) was typed by the owner on 2026-12-02. D14 was decided on a decision card (alongside). The research is the deep research report (project files, 2026-12-03). Optimax is made by [Ālo Labs](https://alolabs.dev).*

## Summary

Optimax helps people spend less to get the same accepted work from AI agents, and it proves the saving with their own numbers. It runs on Claude Code and Codex, and it is meant for any work these agents do, not only code.

The headline of the next version is learned routing plus parallel planning: the right model for every step, and the right width for every task. Its internal theme is "routing you can't skip". Public copy says "routing that is never skipped silently" (an Orchestrator choice), because the research shows a true can't-skip tier exists only under managed policy, and D12 rules out public pledges. Optimax's hooks apply the compiled decision at the spawn call, check it at stop, record what ran and block the few steps that cannot be automated, so an agent cannot silently skip Optimax's instructions (D13). Optimax still runs no agents. Optimax compiles what it learns on the user's own work into per-role agents, tells the orchestrating model when to delegate and when not to, reads back which model actually ran, steps aside for native features such as Claude's advisor, and audits settings that defeat routing. Optimax also produces a task graph (a plan card) that says which parts of a task are independent, who owns which files, how wide to go and which rung each node needs.

Enforcement is stated honestly. Compliance is free, because hooks do the bookkeeping, and skipping is never silent, because the remaining choke points block and anything that gets past them is recorded and shown. The compliance rate that `/optimax:audit` reports is the product claim. Only a managed or organisation setup is a true can't-skip tier.

The meter supports and proves this. It is a read-only skill command that shows what an agent session cost in API dollars and in subscription quota, and what Optimax itself added, so every routing and width choice can be checked against billed cost per accepted result. Memory hygiene, team sharing and cross-host handoff follow.

The stance is the exokernel idea Optimax already uses. The hosts (Claude Code and Codex) execute. Optimax measures, plans, and compiles what it learns into files the host already reads. Optimax is a plugin only: skills, hooks and generated native agent configuration, with standard-library Python scripts behind the skill commands. There is no separate command-line program, daemon, proxy or interface. On the manifest, the recommendation (decided on a decision card, D14) is that the host manifests stay authoritative, because the research found that Claude Code ignores the Agent Plugins 1.0 manifest (https://agent-plugins.org) and Codex 0.172.0 loads its skills but drops hooks. The standard's manifest ships only in a separate skills-only artifact from 0.9. The skills are portable across hosts, and enforcement hooks stay per host because the standard does not make hooks portable.

Success is tracked, not promised. Cost per accepted task, acceptance, cache-hit ratio, width outcomes and adoption are reported from benchmarks and A/B tests, without a fixed numeric target. Under D20, Optimax never does what the host already does: it guides and enforces the host's work through the host's own features, announces anything it takes over, and enforces only what is critical, with blocks that are short and bounded.

## 1. The problem

### Agent work is expensive, and the bill is hard to read

Anthropic reports that its customers average about $13 per developer per active day, or $150 to $250 per developer per month [2] (vendor, API-style figures). Many people instead pay a flat subscription with a rolling five-hour window and a weekly cap, and neither Anthropic nor OpenAI publishes those limits in tokens [2][9]. OpenAI's own estimates for a Plus plan run from 6 to 50 messages per five hours on its top model and 17 to 180 on its everyday model [9]. A range that wide is not something a person can plan around.

The result is that people feel the cost without seeing its cause. Reported allowance shocks in January 2026 [26] show how opaque limits look, and a tool that shows where the spend went has a clear job.

### Naive parallelism multiplies the bill

More agents do not reliably mean faster or better work. Anthropic's own figures for its research system are that agents use about 4 times the tokens of a chat and multi-agent systems about 15 times [1]. Its Claude Code documentation says agent teams use about 7 times the tokens of a standard session when teammates run in plan mode [3]. Sixteen parallel agents building a C compiler cost just under $20,000 [10] (vendor figures).

Independent work agrees. A study of parallel same-model subagents measured 2.6 to 3.8 times the cost for a gain of 1 to 5 points, and at equal cost a single agent matched or beat the multi-agent setup [20]. Google Research found centralized coordination improved a parallelizable task by 80.9% but made a sequential one 39% to 70% worse [13]. In CooperBench, two cooperating agents succeeded about 30% less often than one agent doing both tasks [14].

So the question is whether to go parallel at all for this task, which parts are truly independent, and only then how wide to go. Nobody is answering that with evidence.

### Stacking plugins adds friction and cost

Every installed skill adds a description to every request, and users now see this in the host's own usage view [2]. Plugins that add tool definitions can break the prompt cache, and one miss on a long prefix costs about 20 to 25 times a hit on current Opus and Sonnet pricing (derived from vendor price tables) [4][23]. Competing workflow plugins also fight over triggers. An add-on that ignores its own footprint becomes part of the problem it claims to solve.

### Instructions in a skill file are easy to skip

A skill is advice that the model reads. A model can skip a step, forget it after compaction or never load the file. The controller work Optimax asks the model to do (activation, run reservation, receipts, assessment bookkeeping) lives in a skill file of about 3,700 words, which costs tokens on every load and still depends on the model following it. Dogfooding on Optimax's own work showed the same pattern: long skill instructions are both costly and skippable, and cloud or ephemeral sessions need extra steps just to turn Optimax on. A routing tool that agents can skip does not give users the routing they asked for.

### Most agent use is not coding

In about 1.2 million sampled Cowork sessions in May 2026, software development was 8.7% of use. Business process and operations was 33.4%, content creation 16.4%, research 6.4%, data and business intelligence 5.8%, and document processing 4.1% (Anthropic, first-party, classifier-labelled) [24]. Knowledge workers have different cost shapes: long documents re-read on every turn, long chat sessions (a median of 13 rounds for a blog post versus one human prompt in a typical Claude Code session [25]), and one seat allowance shared across chat, Code and Cowork [2].

A cost tool that only understands code leaves most of the use unserved.

## 2. Vision and stance

### What Optimax is for

Optimax exists so that anyone using an AI agent can see what each step cost, spend less per accepted result, and trust that the tool is not adding hidden cost of its own. Its promise on routing is that an agent cannot skip it quietly: compliance is automatic, and any skipped step is recorded and shown.

Two plain-language taglines are under consideration:

- "The right model for every step, and the right width for every task."
- "Route by evidence, and show what it cost."

The first is the favorite for non-developers. "An exokernel for AI agents" remains the description for engineers.

### The exokernel stance

An operating system kernel manages scarce resources. An agent session has three: process (which model, at what effort, does each delegated task), context (what enters the window) and memory (what persists). An exokernel keeps its own policy minimal and lets the application decide. Optimax follows that shape on top of existing hosts.

> Optimax measures and compiles policy; the host decides and executes.

In practice Optimax does not run agents. Its hooks act as the controller for bookkeeping and gate a few choke points, and they can apply a compiled decision to the spawn call and check it again at stop, but the host still spawns and executes. It reads the host's logs and telemetry, works out which choices paid off, and writes the result into files the host already loads: agent definitions, Codex agent configuration, settings recommendations, a delegation brief and rules files. The user's chosen session model stays the Orchestrator.

### Why this stance fits the market

The hosts are absorbing orchestration. Claude Code has per-subagent model and effort, a native advisor, dynamic workflows, agent teams, worktrees, memory and cost attribution. Codex has default-on subagents, custom agent files with per-agent model and reasoning effort, and memories [6][7][8]. Standalone orchestrator UIs are crowded and fragile businesses: one category leader lost its company in April 2026 (self-reported repository pages). A thin layer under the hosts avoids that trap, and when a vendor ships learned routing, Optimax becomes the neutral auditor that asks whether the feature saved money on your tasks.

The research found several projects using operating-system language (AIOS, aaOS and others) and none that call themselves an exokernel. That is a claim about what the search found, not proof that none exist.

## 3. Principles

1. **Evidence before claims.** The unit is billed cost per accepted result, measured on the user's own work. Vendor and self-reported savings headlines are hypotheses.
2. **Host first (D20).** Optimax does not do what Claude or Codex already does. It guides through host-native features, enforces critical outcomes with hooks, and announces every responsibility it takes over. Coding-agent techniques are used only where hosts commonly miss them. This is a binding design rule, not a public pledge.
3. **Never break the prompt cache.** Ship skills, agents and hooks (cache-safe) instead of tool definitions, keep tool sets static in a session, avoid volatile prompt text, and route through subagents so the main conversation's cache stays intact [4].
4. **Local-first, no telemetry, OSI-licensed curated tools.** Transcripts are read locally and only derived numbers are written. Several popular alternatives carry licences that restrict embedding or commercial use, so Optimax recommends only OSI-approved ones.
5. **Consent before change.** Installing enables nothing. Config changes start as a dry-run diff, live in plugin-owned directories where possible, and revert cleanly on uninstall. Hooks write only Optimax's own state.
6. **Quiet by default, with a tested overhead budget.** Description tokens, loaded skill size and hook latency are checked in CI and published, and the meter's net-savings line includes Optimax's own overhead.
7. **Solo first, then teams through git.** A team adopts Optimax by committing a file, with no admin ticket and no server.
8. **First-party transports only.** Work moves between providers only through each vendor's own CLI or plugin. Optimax never proxies subscription credentials.
9. **Compliance is free; skipping is never silent.** Whatever can be automated is done by a hook, so the model has nothing to skip. Whatever cannot is blocked at a few choke points or recorded and shown. Enforcement never blocks the user's own choices, and it never blocks small work where delegating would cost more than doing.
10. **Portable core, per-host enforcement.** Skills are portable and work the same on every host, and a skills-only artifact in the Agent Plugins 1.0 format follows in 0.9 (D14, decided 2026-12-02). Hooks are not portable in the standard, so enforcement is written per host, and Optimax never claims enforcement a host cannot provide.

## 4. Who it is for

| Persona | Situation | Jobs to be done |
|---|---|---|
| Solo developer on a Claude Max plan | Subscription window is the binding limit, parallel sessions burn it quickly | See where the window went. Stop paying for a strong model on easy subtasks. Know when parallel work is worth it. |
| Codex Pro user | Plan allowance and credits, subagents on by default | Same visibility as on Claude. Pick the right model and reasoning effort per agent role. Compare headroom across both plans. |
| Team lead | Several people on the same repository, host admin consoles show cost by person | Learn which model and effort works for the team's task types. Share that learning without a server. Put team decisions in files the agents already read. |
| Knowledge worker using Claude Code or Codex for research and documents | Long documents, multi-round chats, a seat allowance shared with chat and Cowork | A plain-language view of cost. A "cheap draft, strong review" choice they can follow. Document context through Graphify's document mapping. |

The meter and the advice serve all four. A team or organisation that wants enforcement nobody can switch off uses managed settings, which is the only tier where skipping is truly blocked. Optimax ships managed-policy templates in 0.9. A solo developer has no administrator, so this tier does not reach them. Control features such as routing and the task graph are built for coding first, where tests can check outcomes. Cowork and ChatGPT follow through the same plugin format once per-subagent model control there is verified (it was not confirmed in the research).

## 5. What Optimax does

Optimax's name reflects two jobs: **Opti** for cost and **Max** for parallel width. A third pillar handles memory and context, a fourth handles teams, and a cross-host feature covers using two providers together.

### Opti: spend less per accepted result

**Learned routing.** Optimax generates per-role agent definitions (explorer, implementer, reviewer, verifier, researcher, writer) for Claude Code and custom agent files plus `[agents]` defaults for Codex. It chooses the model and effort per invocation on the subagent call, which keeps the main conversation's cache intact. A spawn hook applies the learned rung through the host's per-invocation parameters, so the orchestrating model names only the role and tier and cannot skip or override the routing without it being recorded. Before any result is credited to a model, Optimax reads back which model actually ran, since a forced environment variable, an allowlist substitution or a fallback chain can silently change it [6]. The hook reads back the model and effort that ran from the host's own post-call event. Optimax shows a dry-run diff first and reverts cleanly on uninstall. The host's built-in agents (such as Explore) are routed too; Optimax generates agent files only where a role needs something the built-ins lack.

**The learner.** The learner keeps the existing five-run rule. For each cell (task class, role, host), every independently assessed run is scored 0 to 5. With five eligible runs on the current rung, an average of 4.5 or lower moves the cell up one rung, and five straight 5s move it down one rung, never below the tier floor. Otherwise the cell stays. Cost does not move rungs. The ledger records list-price cost, QWC, cache-miss cost, assessment and rework cost, the model read back, role, task class, width and wall-clock, and these feed the meter, reports and explain views. Pooled priors from teammates or, later, community aggregates may seed visibility and reporting, but they never move a rung. Sending exploration to Haiku is opt-in only, because Haiku's price rises about five times above a 100,000-token prompt [23]. The `low` and `medium` tiers floor on Haiku rungs, so the same price applies to large-prompt cells there. Whether those cells should start one rung higher or accept the price is an open question for the learner, and no decision is made here.

**Delegation brief.** A short template for the Orchestrator: owned files, an acceptance check and a report format. It also says when not to delegate (small tasks, late in a session, large shared context), where subagent overhead runs 2.6 to 6 times [20][21]. This is the cheapest high-value lever in the research: an independent paper attributes roughly three-fifths of its saving to a short instruction telling the main model to delegate tool-heavy legwork, and its small-model subagents collapsed without it [19]. Optimax adds only what the host's own delegation guidance lacks: the role and tier header, owned paths, an acceptance check and, for implementers, "no new tests unless asked".

**Advisor yield.** When Claude Code's native advisor is configured (`advisorModel`), Optimax yields and does not run a second consultation. Otherwise, and on Codex, the Optimax Advisor is used.

**Cache guard.** A read-only audit at session start that flags settings known to cost money or defeat routing: a forced subagent model, model allowlists, fallback chains, the agent-teams flag, skills that set their own model, non-deferred MCP servers, a native advisor already present, auto memory already on, and hooks that have been switched off or pinned by managed policy. A model switch on Claude Code triggers a one-time warning with a cost estimate and never a block by default. The audit output stays under Codex's roughly 2,500-token hook cap and is re-injected after compaction [36]. Optimax also recommends a one-hour cache lifetime for long subagent fan-outs [4].

**The meter (shows the results).** A read-only, zero-config skill command for Claude and Codex (proposed names: `/optimax:meter` in Claude Code and `$meter` in Codex). It reads Claude's OpenTelemetry events where enabled and its local transcripts otherwise, and Codex's session files and telemetry where available. Adapters are pinned to specific host versions and refuse to guess when a log format changes, because both vendors describe their log formats as internal and subject to change [29]. It reports:

- list-price dollars and the cost of cache misses,
- quota-weighted cost (QWC), described below,
- attribution by subagent, skill and plugin,
- Optimax's own overhead, and a net-savings line.

It adds a status-line segment without taking over the user's status line, and it reads transcripts locally and writes only derived numbers.

**Quota-weighted cost.** One number that works for both kinds of payer. For API users it equals list-price cost and matches the bill. For subscription users it is expressed as a share of the window allowance, calibrated per user by recording accumulated list-price cost at the moment the host shows 100% of a window. Until that calibration has been observed, the percentage is labeled an estimate. Codex gives a firm anchor: one credit equals $0.04 at API list price, so list cost times 25 equals credits (a derived consistency, not a vendor statement) [9]. Whether Claude discounts cache reads in quota is unverified.

**Accepted outcome.** A result counts as accepted when an executable gate passes (tests, type checks or an oracle where one exists), the independent score is at least 4, it is not reverted within a set number of commits, and the user did not ask for it again.

**Budget advice.** Optimax picks cheaper rungs and stops dispatching new delegated work as a budget runs down. Once the user has set a budget, the spawn hook enforces the stop in strict mode, with reviewers and advisors always exempt. It cannot downshift the user's main session.

### Enforcement: routing you can't skip

The owner's requirement (D13) is that agents cannot skip Optimax instructions. Optimax meets it with hooks, which are the one place a host runs code regardless of what the model decides. "Routing you can't skip" is the internal theme. The public wording is "routing that is never skipped silently", because a true can't-skip tier exists only under managed policy. The research behind this section is the deep research report (project files, 2026-12-03).

**What hooks do automatically.** Turning Optimax on when the user has set a default, reserving each run and its ledger row, setting the model and effort of each delegated call, recording a receipt with the model that actually ran, injecting the shared contract, recording declared test results, and showing a status line and short messages on state changes. The model does none of this, so there is nothing for it to skip.

**What stays with the model.** Naming the role and tier in one header line, writing the brief, and accepting or rejecting work on the evidence of a reviewer run or a gate.

**What is blocked, and only here:**

1. a delegation with no identifiable role or tier,
2. a large edit by the orchestrating model itself,
3. a high-tier plan or executor spawn with no Advisor consultation recorded (a native advisor counts),
4. ending a session with finished runs nobody assessed, or with ledger rows not yet pushed when sync is on (bounded by a loop guard of two blocks per turn, after which the failure is ledgered and shown, never passed silently),
5. writes to Optimax's or the host's control files,
6. the model turning Optimax off. Off is the user's switch, typed by the user.

Every block gives one line with the exact next step and the user's escape, and is not repeated for the same item in a phase.

**Defaults in 0.8.** On Claude Code the spawn router, receipts, the Stop gate, user-only off and self-protection are on by default. The root-write gate is strict from 0.8: large root edits are blocked, edits of at most one file and ten lines per phase are allowed and logged, and a user-typed `/optimax:direct` lets root edits through for one phase. These limits are proposals. 0.8 does not release until a corpus of real sessions replayed through the gates shows near-zero false blocks. Small edits stay allowed because the delegation overhead on small tasks runs 2.6 to 6 times the work, so blocking them would raise cost, which is the opposite of the product's job. The stop gates block by default. The existing `audit` mode, where gates record instead of blocking, is the documented opt-out; it is ledgered, and managed policy can pin the mode. Each blocked stop is an extra turn, which is ledgered as enforcement overhead and counted against savings.

**Codex.** Codex ships as partial/audit with an explicit parity table, because Codex hooks need user trust, do not run in cloud orchestration, and several hook behaviors are unverified. Optimax records what it could not enforce and reports it. Codex enforcement is gated in 0.9 on a live test with a trusted hook.

**Managed policy.** Managed-policy templates (Claude managed settings with `allowManagedHooksOnly` and a force-enabled plugin; Codex `requirements.toml` managed hooks) and a git and CI backstop land in 0.9 and reach general availability in 1.0. They are documented by the vendors and could not be tested in the research lab. The git hook can be skipped with `--no-verify`, so the required CI check is the backstop.

**What the user sees.** A status line such as `OPTIMAX on·strict · 3 runs · 1 awaiting review · 0 bypass`, and `/optimax:audit`, which joins transcripts and the ledger and prints a compliance rate. Each session records an enforcement level (`full`, `partial` or `audit`), so reports never overclaim. The compliance rate, reported as measured, is the honest product claim.

**Fewer steps, from dogfooding.**

- Turning on is one step. A hook infers the user and the ledger path, so cloud and ephemeral sessions need no extra steps.
- Ledger sync turns on automatically when `.optimax/team.json` is committed, in sessions that are on. A personal opt-out stays.
- The main skill file shrinks from about 3,700 words to about 1,000, because controller work moved into hooks. That cuts load cost and leaves less to skip.

#### What enforcement can and cannot guarantee

Enforcement can make compliance automatic and make skipping visible. It cannot make skipping impossible. A model can still change files through Bash scripts and codegen, through MCP write tools, or through host paths that never use the spawn tool (workflows, `/batch`, teams). Users can disable hooks or the plugin, and on Codex hooks run only after the user trusts them and not in cloud orchestration. Optimax detects these paths where it can: a fingerprint of the working tree at Stop, orphan-run capture when a subagent starts without a reservation, a missing heartbeat while the skill is loaded, and transcript counts in the audit. Where it cannot enforce, the ledger says so.

The only true can't-skip tier is the managed or organisation tier: an admin force-enables the plugin and its hooks through the host's managed settings. That is admin consent, not a repository file, and a committed file never turns Optimax or its enforcement on. The managed paths depend on host behavior that is still to be verified.

### Max: parallelism only when the evidence supports it

Max plans the work as a task graph and decides what can safely run in parallel and how wide. It does not run the parallel work.

- **Plan card.** The host plans the task in its own plan or task list. Optimax adds a plan card on top of it: verdict, width, file ownership and a rung per node, enforced at the spawn call.
- **Width.** Optimax parallelizes only independent parts with clear file ownership, usually 3 to 5 workers, which matches vendor guidance of three to five workers [3]. Sequential and dependent work stays sequential. Width is learned per task type from the meter's wall-clock and cost data.
- **Ownership check.** Before parallel writes, Optimax checks that workers own disjoint files and requires worktrees. Parallel writes without ownership proof are not recommended.
- **Contract file.** A per-run, append-only file holds interface changes, decisions, the ownership map and bugs already fixed, and is injected into each worker's brief. The evidence is early: in a preprint, one message describing a concurrent change resolved 82% of interference, though the same study found interference in only 1 of 834 real pull-request pairs, so we will not over-engineer it [16].
- **Research discipline.** Starting widths use the vendor's measured token multiples as priors, research workers own non-overlapping questions, and parallel writes start from shared interfaces.

The hosts keep doing the executing: Claude subagents, `/batch` or workflows on Claude Code, and subagents on Codex. Optimax does not run or schedule the agents itself.

### Memory and context: three tools, curated on evidence

The v0.7.0 stack is three tools, each with a single owner: Graphify for code structure, LeanCTX for reads, syntax-tree reads, sandboxed output, search and fetch, and agentmemory for memory. All are OSI-licensed. They are reviewed on Optimax's own A/B harness and stay in the default stack only while the measurements support them.

agentmemory is scoped to what the hosts' native memory cannot do: cross-host, cross-machine and team recall. Claude's auto memory is on by default and machine-local, and Codex's memories are off by default and skip chats that used MCP tools by default [35]. Where Claude's native auto memory is on, agentmemory is off by default. Rules and conventions go into AGENTS.md and CLAUDE.md, not into a third store.

There is no separate document tool. Document context relies on Graphify's document mapping. A note on cost and privacy: Graphify calls an LLM to index documents, so indexing uses tokens and sends document content to the model provider.

### Teams: share what was learned, through git

- **Git ledger.** Each person's scores live in append-only ledger files, one per session. Syncing through git is per project, enabled by a committed `.optimax/team.json`, never per person, and it now turns on automatically in sessions that are on, with no extra step. Today's versions already do this for one ledger per user. Concurrent sessions and machines never overwrite each other's scores: each session writes its own append-only shard, git merges the shards as a union of files, and the learner reads them all in one deterministic order, so two people, two machines or two parallel subagents cannot lose a score. This ships in 0.8, because hooks that write rows make concurrent writers the normal case.
- **Ledger v2.** Adds task class (six to eight classes, borrowing the Cowork taxonomy for non-code work), role, host, the exact model observed, effort, QWC including assessment and rework, cache-miss cost, wall-clock time, width and the accept or reject result. These feed the meter, reports and explain views, not rung moves. It stores derived facts only, never transcripts.
- **Pooled priors.** When a cell is sparse, reports can show teammates' results, results from other task classes and, later, opt-in community aggregates (off by default). Pooled priors seed visibility and reporting only and never move a rung.
- **Decision rules in native files.** Team decisions are written into files agents already load (`.claude/rules/optimax-*.md` and a section of AGENTS.md), with provenance and expiry. This avoids a new store, and addresses the staleness problem that the shared-memory research flags [30].
- **No admin report yet.** Host admins already have consoles for spend. We will add a report if admins ask.

A self-hosted sync server is deferred and out of scope for this plan.

### Cross-host: use two plans well

A headroom view shows both plans' windows side by side. When one plan's limits run low, Optimax suggests handing bounded tasks to the other host's own first-party CLI or plugin, for example "Claude window 85%, Codex 20%: consider handing this bounded task to Codex." On the user's yes, Optimax dispatches it. Dispatch is automatic only if a project opts in. Transport is first-party only: `codex exec`, OpenAI's `codex-plugin-cc` [28], and `claude -p` only once Anthropic's terms are verified. Anthropic's terms, as reported in February 2026, bar using Free, Pro or Max OAuth tokens in other products [27], and whether a third-party tool driving `claude -p` is acceptable was not settled. Optimax never proxies subscription credentials.

## 6. What Optimax will not do

- **No runtime, scheduler, UI, daemon or proxy.** Optimax is a plugin only: skills, hooks and generated host configuration, with standard-library Python scripts behind its skill commands. There is no separate `optimax` command-line program. Optimax does not run or schedule agents itself. A proxy risks stripping cache markers, which the vendor warns bills the whole history as uncached on every turn [4].
- **No rebuilding of what hosts already provide:** subagents, worktrees, parallel runners and workflows, agent teams, native memory stores, or the Claude advisor.
- **No second copy of host work.** No second plan, exploration pass, test run, review, delegation template or transport where the host or a first-party plugin already provides one (D20).
- **No shell-output compression.** See the next section.
- **No history rewriting.** Optimax does not edit the conversation to make it smaller.
- **No telemetry.** Not by default, and not as a hidden option.
- **No cross-provider dispatch without the user's yes.** Dispatch is opt-in with confirmation, uses first-party tools only, and is automatic only where a project opts in.
- **No blocking of model switches by default.** Warn once, with a cost estimate.
- **No blocking of the user's own choices, and no blanket block on root edits.** The off switch, `/optimax:direct` and small edits stay available. Enforcement targets the orchestrating model skipping Optimax, not the user.
- **No enforcement claims a host cannot support.** On a host without hooks, or where hooks do not run, Optimax says it is advisory and unverified.
- **No claim that agents cannot skip Optimax unless managed policy is in place.** Anyone who controls their own settings can turn hooks off.
- **No silent pass.** A gate that cannot be met within the loop guard records an enforcement failure and shows it.

### Considered and rejected

The research rejected 47 items, grouped here by the reason that decided them.

- 17 are proxies, gateways, daemons, runtimes and separate programs, which D4 rules out. Claude Code Router also has a silent fallback that defeats read-back, and cache keepalive pings fall here too. Observation masking is among the 17: an independent, verified study found it saves cost with no cache discount but raised cost 38 to 116% when cache reads cost a tenth of base input.
- 2 pool or switch subscription credentials (D6).
- 1 is a document conversion tool (D8).
- 4 are inactive, archived, unlicensed or retired.
- 11 need model internals, serving infrastructure or training.
- 12 duplicate a native feature or leave nothing to build, including skill-only policy delivery, OpenTelemetry exporters and unbounded fan-out.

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
| Parallel execution | Native on both: Claude subagents, workflows, agent teams, worktrees; Codex subagents and cloud tasks. | **Defer** execution and decomposition. **Own** the verdict, width and write ownership, announced as a takeover. |
| Metering | Partial. Per-host, per-machine and list-price estimates. | **Complement.** Prefer telemetry, pin log adapters, own the cross-host roll-up and the cost-per-accepted-result metric. |
| Memory | Native on both, host-local. None crosses hosts or machines. | **Complement.** Own only cross-host, cross-machine and team scope. Put rules in AGENTS.md and CLAUDE.md. |
| Code graph, reads, sandbox, search and fetch | Partial or native. Language-server plugins, native read and search tools and sandboxes exist; no repository-wide graph or syntax-aware reads. | **Complement** where measured savings exist, otherwise **defer**. Do not deny native tools, since denying one can invalidate the cache. |
| Team ledger sharing | None. Claude Projects belong to one user. Admin reports show cost per person, not quality. | **Own**, git-backed and host-neutral. |
| Session-start context | Native hooks, with different caps (10,000 characters on Claude, about 2,500 tokens on Codex). | **Own**, kept small and re-injected after compaction. |
| Skill packaging | Shared SKILL.md standard on both hosts. Agent Plugins 1.0 (https://agent-plugins.org) adds a portable root `plugin.json`; Codex 0.172.0 loads its skills but returns no hooks, and Claude Code ignores it. | **Complement (D14, decided 2026-12-02).** Host manifests stay authoritative. A separate skills-only artifact in the 1.0 format ships in 0.9. No root file ships in any Codex-facing package until a CI probe shows hooks load. |
| Exploration before delegation | CC built-in `Explore` and plan mode | **Defer** (route it only). |
| Running tests and gates | Host agents run tests by default | **Defer**; record the results. |
| Code review | CC `/review` and `/security-review`, Codex `/review` | **Defer** when independent; otherwise Optimax reviewer. |
| Subagent prompt guidance | The host Agent tool's own guidance | **Defer**; add only the header, owned paths and acceptance check. |
| Turn and budget caps | `maxTurns`, `--max-budget-usd` | **Defer**; compile per role. |
| Enforcing delegation policy | Hosts provide hooks, managed settings and agent tool allowlists. No native feature makes a model follow a third-party delegation policy. | **Own, per host**, built on host hooks. Managed settings are the only can't-skip tier. |

Rows marked Own that change host behaviour are takeovers, listed in the architecture's takeover registry and announced to the host agent.

Two caveats apply. The research's "not found" results come from summarized fetches of vendor pages, so they mean "not in the pages read", not proof of absence. And both vendors move quickly, so the map is reviewed regularly.

## 8. How we will know it worked

### Success measures

Success is tracked from the public benchmark and from own-workload A/B tests (same tasks with routing on and off), and reported as measured, without a fixed numeric target. The tracked measures are:

- cost per accepted task, in API dollars and in QWC,
- acceptance,
- the cache-hit ratio with and without the plugin,
- width outcomes (sequential against planned width, by task type),
- adoption,
- the compliance rate from `/optimax:audit`: the share of delegation and edit activity that went through the hooks, with unattributed changes, orphan runs and overrides counted against it. Like the others, it is reported without a numeric target.

The honest context: no source measures the share of total agent spend saved by routing at equal quality on real traffic. The best published figures are a vendor's 11.9% lower cost per task from its advisor pairing [22] and an independent paper's frontier cost falling to 33% to 44% on samples of 50 to 75 benchmark tasks, with 50% more wall-clock time [19]. The research's 10% to 40% planning range is unverified.

The deep research is explicit about how little is verified. Of its 934 claims, 155 claim a saving and 31 of those are verified. Only 2 are independent, and both come from one masking study, which found that masking raised cost when cache reads are cheap. No verified, independent measurement of billed cost per accepted task exists, so every saving figure in this plan is a hypothesis for the 0.8 own-workload A/B. The enforcement evidence is single runs on Claude Code, plus documentation and one run on Codex, and plugin delivery of the routing rewrite and the stop gate is untested.

The benchmark has two stages. Version 0.8 runs paired own-workload A/Bs through the meter. Version 0.9 publishes a public benchmark of about 30 tasks, split between decomposable and sequential work, at width 1 and at the planned width, with routing on and off. It reports billed cost per accepted task and the cache-hit ratio with and without the plugin.

### Adoption

We will measure and report the following. No numeric targets are set, because the research has no baseline for a plugin like this one.

- Installs from both official marketplaces (Claude and Codex). Placement there is where the largest plugins gained reach [33].
- The share of users who turn routing on and keep it on, and the share who also use the meter.
- The share of delegated runs that fall in cells with at least five runs of history. If this falls below 50%, the learner is not converging and Optimax alerts on it.

### Trust

- **Overhead budget in CI:** Optimax's own description tokens, loaded skill size (the main skill file is about 3,700 words today and falls to about 1,000 in 0.8) and hook latency, each with a limit. Policy documents (about 4,800 and 6,500 words today) get a word budget and conformance tests.
- **Net savings** shown with Optimax's own overhead included. A feature with zero or negative net saving is dropped.
- **Attribution quality:** rows whose observed model did not match the request are counted and excluded. Grader agreement with executable gates is measured, and the grader is distrusted below about 85%.
- **Enforcement stated honestly:** each session carries an enforcement level, reports show the compliance rate and the unenforced share, Codex and cloud gaps are published in a parity table, and the cost of enforcement continuations is counted against savings.
- **Zero telemetry**, backed by a published privacy statement and readable source.

## 9. Roadmap

| Version | Theme | Headline outcomes |
|---|---|---|
| **0.8, "Routing you can't skip"** (internal theme) | Route by evidence, show the result, and make skipping routing never silent | Per-role compiled routing (dry-run diff, apply, revert). Delegation brief. Model read-back. Advisor yield and the read-only audit. Model-switch warn-once on Claude Code. The meter alongside, for Claude and Codex, with QWC (estimate until calibrated). Ledger v2 fields and the accepted-outcome definition, with per-session ledger shards so concurrent sessions never overwrite each other. **Enforcement:** spawn router, receipts, Stop and SubagentStop gates (blocking by default, with a loop guard of two blocks per turn), user-only off, self-protection and a strict root-write gate on Claude Code, a status line, and `/optimax:audit` with the compliance rate; Codex partial/audit with a parity table. The release waits for a near-zero false-block result on a corpus of real sessions, and for an entry gate: the routing rewrite and the stop block must work when shipped from the plugin, not only from project settings. **Manifest (D14, decided 2026-12-02):** a CI probe and a build guard against a root `plugin.json`, and the Codex manifest fields. **Dogfooding fixes:** one-step on in cloud sessions, automatic sync, and a main skill file of about 1,000 words. Overhead CI budget. Own-workload A/B with a cache-hit arm. Submission to both official marketplaces. If scope must give, the A/B and the submission move, not enforcement. Policy v5 (Fable ladders and the Design Ladder) already shipped in 0.7.1. |
| **0.9, "Learn and plan"** | Routing that pays, parallelism with limits | Five-run learner running on the richer ledger. Test results wired to the ledger. Plan card with verdict, width, ownership check and contract file, read-heavy work first. Advisory budget guard. Public benchmark v1. Opt-in CI backstop (a required CI check), an optional strict main-thread profile and team task gates (proposed placement). Managed-policy templates, Codex enforcement after a live-test entry gate, and the skills-only Agent Plugins artifact. Width and ownership enforced at spawn. |
| **0.10, "Team and cross-host"** | Share learning, use both plans | Git ledger aggregation and pooled priors (reporting only). Team decision rules in native files. Cross-host headroom view and opt-in dispatch with confirmation. Learned width per task type. Community-priors export schema (opt-in, off by default). The plan-approval gate (once the host hook is verified), and a Codex manifest re-probe. |
| **1.0** | Prove it | Published benchmark and A/B results, reported as measured. Ledger schema v2 frozen. Supported host-version matrix pinned. Managed-policy templates generally available, with a red-team bypass suite. A single root manifest only if Claude Code reads one. |

**Deferred or cut:** automatic cross-provider dispatch as a default, a local-model rung, an admin report, a self-hosted sync server, the Explore-to-Haiku override as a default, blocking model-switch hooks, plugin mods as a default, the Agent Plugins 1.1.0 portable hooks (watch only), any single-manifest promise before 1.0, and Cowork control features until per-subagent model control there is verified.

## 10. Decision log

D1 to D12 were confirmed by the owner on 2026-12-02. D13 and D14 were typed by the owner the same day. D13 was refined on 2026-12-03 with the research findings, which changes no part of the owner's intent. D14 was typed by the owner on 2026-12-02 and revised to 'alongside' on a decision card after the T10 lab tests. D15 was decided by the owner on a decision card the same day. D16 was made by the Orchestrator on Advisor advice and has not been put to the owner. D17 was decided by the owner on a decision card the same day and implemented in 0.7.1. D18 was typed by the owner the same day, with its Codex start chosen on a decision card, and implemented in 0.7.1; its classification was decided on a decision card, and D19 merged `business_doc` into `design` on a decision card, both on 2026-12-02. D19 is implemented in v0.7.4 (PR 39). D20, the host-first charter, was typed by the owner on 2026-12-02.

| ID | Decision | Chosen option | Status | Why |
|---|---|---|---|---|
| D1 | Who it serves | Claude Code and Codex (CLI, desktop, cloud) for any work. Cowork and ChatGPT later via the same plugin format. Control features coding-first. | Decided 2026-12-02 | Most agent use is not coding [24], but outcomes are only checkable where tests exist. |
| D2 | Cost unit | One meter showing API dollars and subscription quota (QWC). | Decided 2026-12-02 | Subscription users cannot act on dollars. Neither vendor publishes quota in tokens. |
| D3 | Teams | Git-native first. Self-hosted sync server designed, built later. | Decided 2026-12-02 | Fits the append-only ledger, keeps data in the team's own git host, no new infrastructure. |
| D4 | Form | Plugin only: skills, hooks and generated native agent config. No separate `optimax` CLI. The meter, reports, compile and explain run as skill commands (proposed `/optimax:meter` in Claude Code, `$meter` in Codex) backed by stdlib Python scripts. No daemon, proxy or UI. | Decided 2026-12-02 | One packaging path for both hosts, cache-safe, and no separate program to install. |
| D5 | Advisor | Yield to Claude Code's native advisor when `advisorModel` is set. Optimax's advisor otherwise and on Codex. | Decided 2026-12-02 | Two consult paths would double-bill. Codex has no equivalent [5]. |
| D6 | Cross-provider dispatch | Opt-in with confirmation. When one plan's limits run low, suggest handing bounded tasks to the other host's first-party CLI or plugin and dispatch on the user's yes. Automatic only if a project opts in. Roadmap 0.10 with the headroom view. | Decided 2026-12-02 | Moves work to the plan with headroom while subscription credentials stay with each vendor's own tools. |
| D7 | Parallelism | Evidence-gated width: a plan card (task graph) with ownership, verdict, width and rung per node. Parallelize only independent parts with clear file ownership, usually 3 to 5 workers, width learned per task type. The host executes. | Decided 2026-12-02 | The sign of the parallel effect flips by task type [13], and parallel writers are the failure frontier [14]. |
| D8 | Documents | No document tool. The stack stays at three tools and document context relies on Graphify's document mapping, which calls an LLM to index documents. | Decided 2026-12-02 | Keeps the stack small and avoids a second document pipeline. |
| D9 | Learner | Keep the five-run rule. Cost, read-back, role, task class, width and wall-clock are recorded for the meter and reports, not for rung moves. | Decided 2026-12-02 | The existing rule is simple, tested and already in use. |
| D10 | Lead | Lead with routing. The headline is learned routing plus parallel planning. The meter supports and proves it. | Decided 2026-12-02 | Routing is the core job. The meter shows that it paid. |
| D11 | Community priors | Opt-in export of anonymized aggregate ledger cells. Schema reserved now, built later, off by default. | Decided 2026-12-02 | Helps sparse cells show context without compromising the no-telemetry principle. |
| D12 | Public commitments | Neither a public success bar nor a public yield pledge. Avoiding redundancy and friction with the hosts, regular review of the redundancy map and evidence-based tool curation stay as internal design principles. Success is tracked and reported without a numeric target. | Decided 2026-12-02 | Keeps the measures and the principles without a public pledge. |
| D13 | Enforcement | Agents cannot skip Optimax instructions. Hooks automate bookkeeping and block only at a few choke points. Spawn router, receipts, Stop gate, user-only off and self-protection are on by default; the root-write gate is strict from 0.8 (at most 1 file and 10 lines per phase allowed and logged, user `/optimax:direct` gets through), and 0.8 waits for a near-zero false-block result. Codex ships partial/audit with a parity table. The managed tier is the only true can't-skip tier. **Refined 2026-12-03:** the stop gates block by default, bounded by two blocks per turn and then a ledgered failure, with `audit` mode as the opt-out; 0.8 has a plugin-delivery entry gate; managed templates in 0.9. "Routing you can't skip" is the internal theme, and public copy is "routing that is never skipped silently" (Orchestrator choice). | Decided 2026-12-02 (typed by the owner); refined 2026-12-03, with no change to the owner's intent | Compliance is free and skipping is never silent. It stays consistent with D10, because the spawn hook is the router. |
| D14 | Manifest | **"Alongside" (decided):** host manifests stay authoritative and no root `plugin.json` ships in the main package. The Agent Plugins 1.0 manifest ships only in a separate skills-only artifact, `optimax-agent-plugins`, in 0.9. 0.8 adds a CI probe and a build guard against a root file, and `homepage`, `repository` and `license` in the Codex manifest. 0.10 re-probes Codex, and 1.0 collapses only if Claude Code reads a root manifest. No single-manifest promise before 1.0. The `alo-labs/agent-plugins` marketplace is unchanged. History: originally a root `plugin.json` as canonical, with a generated Claude Code shim and `.codex-plugin` only for older Codex, shipping in 0.8. | Decided 2026-12-02 (typed by the owner; revised to 'alongside' on a decision card after the T10 lab tests). | Use the cross-agent standard [40], shipped where hosts read it. The research found that Claude Code ignores a root manifest and Codex 0.172.0 returns no hooks from one, so a canonical root file would hide the hooks on Codex. Hooks are not portable in 1.0 [41], so enforcement is per host. The build guard stays until a probe shows hooks load. |
| D15 | Root-write gate default | Strict from 0.8. Large edits by the main agent are blocked; edits of at most 1 file and 10 lines per phase are allowed and logged, and a user-typed `/optimax:direct` gets through. 0.8 is not released until the false-block corpus of real sessions shows near-zero false blocks. | Decided 2026-12-02 (owner, on a decision card) | The owner asked for every enforcement mechanism; testing against the false-block corpus before release limits user friction. |
| D17 | Fable ladder | Above Opus 5.5 Medium, both Claude ladders continue: Fable 5.2 Medium, Opus 5.5 XHigh, Fable 5.2 High. Executor: Haiku High > Haiku XHigh > Haiku Max > Sonnet High > Opus Medium > Fable Medium > Opus XHigh > Fable High (Opus High removed). Advisor: Opus Medium > Fable Medium > Opus XHigh > Fable High (Opus High and Opus Max removed). Policy v5 keeps lower step indices and Codex lineage; each retired Claude track starts a fresh epoch at the mapped rung (Opus High to Opus XHigh; Advisor Opus Max to Fable High). The pinned track is superseded. | Decided 2026-12-02 (typed by the owner; scope chosen on a decision card). Implemented in 0.7.1 (policy v5) | Fable 5.2 costs about 2x Opus 5.5 per token. The five-run rule (D9) is unchanged, so a struggling cell can climb to Fable automatically. |
| D18 | Design Ladder | New Executor tier `design` for visual design work (classification decided 2026-12-02 by decision card), alongside `low`, `medium` and `high`, with its own score tracks under the five-run rule. Claude starts and floors at Opus 5.5 Medium: Opus Medium > Fable 5.2 Medium > Opus 5.5 XHigh > Fable 5.2 High. Codex starts and floors at Sol High: Sol High > Sol XHigh > Sol Max. Implemented in 0.7.1 in policy v5 with D17. Classification (UI, web pages, slides and deck visuals, images and illustrations, design systems; not prose or code) was decided 2026-12-02 by decision card. `business_doc` was merged into `design` by D19. | Decided 2026-12-02 (typed by the owner; Codex start chosen on a decision card). Implemented in 0.7.1. Classification decided by decision card; `business_doc` merged by D19 | Keeps visual design scores apart from prose and code tracks. |
| D19 | business_doc merged into the Design Ladder | The `business_doc` Executor tier is retired. Final business-document generation (PDF, Word, decks) uses `design`: Claude starts and floors at Opus 5.5 Medium (4), as before; Codex starts at Sol High (4), down from Sol XHigh (5). Policy v6 migrates existing `business_doc` tracks to `design` with a fresh epoch, reason `policy_migrated`: a track at its old floor drops to the design floor (Codex Sol XHigh to Sol High), a higher-earned rung is kept, and an existing `design` track wins over a migrated one; v1 to v5 rows stay readable. | Decided 2026-12-02 (decision card). Implemented and released in v0.7.4 (PR 39) as policy v6 | One track for visual final deliverables, instead of a separate tier. |
| D20 | Host-first charter | Optimax does not do what Claude Code or Codex already does. It instructs, guides and enforces outcomes in the host agent's work through the host's own documented features, and never does the host's work itself. Every mechanism is one of three kinds: enforce (a hook sets, blocks or records an outcome), guide (text or configuration through a host-native channel) or takeover (Optimax owns a responsibility the host would otherwise hold). Every takeover is registered and announced to the host agent. An instruction critical to an outcome is enforced by a hook, and anything not enforced is advisory and never claimed as enforced. Enforcement must be pleasant: a silent rewrite or default is preferred to a block, a block gives one short reason with the exact next step, and repeated blocks are bounded. | Decided by the owner (typed on 2026-12-02 as a charter) | Avoids duplicated effort, contradiction and friction with the host; makes takeovers explicit; keeps enforcement for critical outcomes. It turns D12's internal principle into a binding design rule, still not a public pledge. |

## 11. Risks

1. **Optimax costs more than it saves.** Skills, hooks and extra assessments all use tokens. The net-savings line includes Optimax's own overhead, A/B tests check it, and any feature with zero or negative net saving is dropped.
2. **Savings credited to the wrong model.** A forced model variable, an allowlist or a fallback chain can change what ran. A ledger row counts only after the model that actually ran is read back, and unmatched rows are reported. A lenient AI grader is checked the same way: executable gates (tests, type checks, reverts) come first and grader agreement with them is measured.
3. **Log formats change under us.** Both vendors call their log formats internal. Adapters are pinned per version, refuse unknown formats loudly, and a nightly check runs against the newest host versions.
4. **Optimax itself causes cache misses.** Skills that set a model, mid-session tool changes and prompt text that varies per turn can all do it. Optimax lints for these and the benchmark includes a cache-hit comparison with and without the plugin.
5. **The learner never converges.** Cells may be too sparse, and models change often. Optimax reports the share of runs that fall in cells with enough history and alerts below 50%. Pooled priors help reporting but never move a rung.
6. **Width makes things more expensive.** Parallel work can raise cost without raising quality. Optimax parallelizes only independent parts with clear ownership, keeps dependent work sequential, and the benchmark compares sequential against planned width.
7. **Vendors ship the same thing.** Learned routing or a better native advisor could erase part of the value. The redundancy map is reviewed regularly, and as a design principle Optimax steps aside and audits instead. D20 makes this a release check: each release reviews the redundancy map, and the takeover registry lists every place Optimax owns host behaviour.
8. **Terms and supply chain.** Subscription terms are changing, and marketplace skills are a documented supply-chain route [31]. Dispatch uses only first-party tools, Optimax collects no telemetry and it ships signed, pinned releases.
9. **Enforcement causes false blocks or friction.** A strict gate that blocks legitimate work would hurt trust and cost. Small edits are allowed by deterministic rules, the user can type `/optimax:direct` or `/optimax:off`, a loop guard limits repeated blocks, and 0.8 does not ship until a corpus of real sessions shows near-zero false blocks.
10. **Hooks add latency or drift.** Gates use only the standard library on hot paths, with CI limits, and hook input fields are pinned per host version because hosts change them.
11. **Enforcement gaps on Codex and cloud are hidden.** Codex hooks need trust and do not run in cloud orchestration, and some hook behaviors are unverified. Codex ships as partial/audit with a parity table, each session records its enforcement level, and the audit reports the compliance rate.
12. **A manifest change hides hooks.** A root `plugin.json` made Codex 0.172.0 ignore Optimax's hooks in live testing, which is why 0.3.1 removed it, and the research's loader probe reproduced the loss. Under D14 ('alongside') no root file ships in the main package, and a CI probe and a build guard enforce that. No Codex-facing package carries a root file until the probe shows hooks load, and Codex stays audit-only until then.
13. **Enforcement raises cost.** Each Stop or SubagentStop continuation is an extra model turn, and no research run measured its cost. The loop guard of two blocks per turn, the ledgered enforcement overhead, counted against savings, and the documented `audit` opt-out limit it.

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
20. "When are parallel subagents effective for coding?" (independent preprint; the cost multiple is partial after verification in the deep research): https://arxiv.org/pdf/2611.33893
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
32. Anthropic knowledge-work plugins (self-reported): https://github.com/anthropics/knowledge-work-plugins
33. Superpowers (self-reported): https://github.com/obra/superpowers
34. ccusage and tokscale, local meters (self-reported): https://github.com/ryoppippi/ccusage , https://github.com/junhoyeo/tokscale
35. Claude Code, memory (vendor): https://code.claude.com/docs/en/memory
36. Codex, hooks (vendor): https://learn.chatgpt.com/docs/hooks
37. Codex, enterprise admin setup (vendor): https://learn.chatgpt.com/docs/enterprise/admin-setup
38. Claude Code, plugin security (vendor): https://code.claude.com/docs/en/plugins/security
39. Optimax source and releases: https://github.com/alo-exp/optimax
40. Agent Plugins 1.0 specification (independent technical steering committee, not an AAIF project): https://agent-plugins.org
41. AAIF, from skills and tools to portable agent plugins (says hooks do not yet have consistent semantics or security models across clients): https://aaif.io/blog/from-skills-and-tools-to-portable-agent-plugins
42. Vercel, Agent Plugins guide (lists compatible clients): https://vercel.com/kb/guide/agent-plugins.md . The deep research dates Codex support to 0.146.0 by commit ancestry (skills only); a third-party blog says 0.147.0 (verify): https://codex.danielvaughan.com/2026/08/28/agent-plugins-1-0-open-standard-codex-cli-v0147-multi-vendor-portable-skills-mcp/

**Deep research, 2026-12-03 (enforcement and manifest bundles)**

43. Deep research report (project files, 2026-12-03): seven research lanes plus the T9 enforcement study with local experiments and the T10 manifest study. Verification is partial: 514 of 934 claims have no verifier verdict, and scores are model judgements.
44. B1 router enforcement (vendor documentation, verified quotes; local experiments E1, E1b and E9 on Claude Code 2.1.326 and 2.1.334, one run per condition, run from project-settings hooks): hooks, sub-agents, permissions and prompt-caching pages at https://code.claude.com/docs/en/ , and Codex hooks at https://learn.chatgpt.com/docs/hooks . The experiment logs have no public URL.
45. B2 gates (vendor documentation, verified quotes; local experiments E2 and E5): https://code.claude.com/docs/en/hooks.md , https://code.claude.com/docs/en/env-vars.md and https://code.claude.com/docs/en/sub-agents.md . Plugin delivery of the stop block is untested.
46. B3 managed policy (vendor documentation only; not testable in the lab): https://code.claude.com/docs/en/managed-settings.md , https://code.claude.com/docs/en/settings-reference.md , https://learn.chatgpt.com/docs/enterprise/managed-configuration and GitHub protected branches, https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches .
47. T10 plugin standard (local load tests on Claude Code 2.1.326 and Codex 0.172.0; of 23 claims, 2 verified, 1 partial, 20 without a verifier verdict): https://github.com/agentplugins/agent-plugins-spec , https://agent-plugins.org/plugin-builders/specification , https://developers.openai.com/codex/plugins/build.md and https://code.claude.com/docs/en/plugins/manifest-reference.md .

The shell-compression evidence report is an internal pooled analysis that applied a pre-registered rule, and it has no public URL.
