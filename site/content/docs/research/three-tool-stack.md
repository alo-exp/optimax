---
title: "Why three tools: the evidence behind the context stack"
summary: "The decision record for Optimax 0.7.0's context and memory stack of Graphify, agentmemory and LeanCTX: a 120-candidate comparison, a pre-registered review of shell-compression benchmarks, OSI licence checks, and where the evidence is weak."
order: 10
group: Research
keywords: [research, comparison, alternatives, benchmark, RTK, Context Mode, LeanCTX, Graphify, agentmemory, CodeGraph, Repowise, Caveman]
---

Note: since 0.7.7 Graphify is team knowledge, not an agent tool. The agent stack is agentmemory and LeanCTX. The findings below are as of 0.7.0.

Optimax 0.7.0 manages context and memory with three tools: Graphify for graph and repository structure, agentmemory for memory across sessions, and LeanCTX for reads, AST views, the path jail and injection guard, sandboxed execution where only stdout enters the context, search and web fetch. Shell commands run in the plain host shell with no compressor. RTK and Context Mode, which belonged to the earlier five-tool stack, are retired. This page is the decision record behind that choice: what was compared, what was measured, and where the evidence is thin. A second page, [methodology](methodology.md), gives the study design and error rates in full.

## Summary of findings

**Decision.** Keep Graphify, agentmemory and LeanCTX, one owner per job. Run shell commands without any compressor. Retire RTK and Context Mode. Add nothing.

**Inclusion criterion.** A tool earns a place in the stack, or displaces an incumbent, only when it has shown net value that was measured independently, with cost per solved task as the unit that counts; when it does not overlap another owner's job or Optimax's own logic; when its licence is OSI-approved; and when it works on the hosts Optimax supports. Rubric depth and star counts are not net value.

**Result.** Under that criterion no tool has demonstrated enough measured value to justify inclusion beyond the three already in the stack. Shell compression is the clearest case: the pre-registered evidence sweep found no net saving for any shell-compression mechanism, so RTK is removed rather than replaced. The comparison covered 120 candidates, scored 83 of them on a 60-feature rubric, and verified all 4,980 matrix cells against pinned commits.

Four statements keep that result honest:

1. **Challengers lead the baseline on the rubric in three slots.** Caveman scores 82 against RTK's 74 in shell compression; CodeGraph scores 83 against LeanCTX's 72 in file reads; Repowise scores 81 against agentmemory's 76 in memory. The leads come from documented feature depth and host coverage. CodeGraph's lead is read-side only, because it documents no edit features. Repowise is AGPL-3.0, only partly local-only, and its savings figures are self-reported. The shell slot where Caveman leads was removed entirely by the shell evidence.
2. **The baseline leads in two slots.** Graphify scores 82 against codebase-memory-mcp's 81 in the graph slot. In the sandbox slot the study's best single-slot challenger, Cloudflare Code Mode, scores 68 against 76 for Context Mode, which is a non-OSI reference row, and against 72 for LeanCTX, the tool Optimax uses for that role. The sandbox slot needs a caveat that is set out below: two OSI all-in-one tools, Caveman (79) and Repowise (75), score above LeanCTX (72) in the raw sandbox category.
3. **No tool in the study has strong measured evidence.** R1, the rubric's evidence criterion, runs from 0 to 5, and a 4 or 5 needs independent end-to-end evidence of a net saving that independent evidence of cost increases does not outweigh. Across all 83 scored tools the highest R1 is 3: 12 tools score 1, 52 score 2 and 19 score 3. A 3 covers self-reported savings, component savings measured in artifact or output tokens, and mixed independent results. So no challenger, and none of the kept tools, has an independent end-to-end saving that stands net of the contrary results.
4. **The kept tools are not shown to lower the bill either.** Graphify's independent evidence is a modelled artifact-token reduction plus a result within noise. LeanCTX's independent cost results are null or negative where measured. agentmemory has no token-outcome evidence, and neither does any memory tool in the study. These three stay because they cover jobs Optimax needs with one owner each, not because they were proven to save money. The comparison is relative: nothing measured better exists.

### Result per slot

| Slot | Kept in Optimax (rubric score) | Best challenger (rubric score) | Measured-saving evidence | Why the challenger is not included |
|---|---|---|---|---|
| Shell output | Nothing; the plain host shell (RTK scored 74) | Caveman, 82 | None. Hook filters pooled +2.7% cost [-0.9, +6.3] over 8 studies; terse output pooled +5.1% [-2.7, +13.0] | The pre-registered rule excluded every shell-compression mechanism, so the slot is empty, not reassigned |
| Reads and edits | LeanCTX, 72 | CodeGraph, 83 | None on billed cost. -54.1% input artifact tokens in an independent modelled benchmark with no billing | No documented edit features; no billed-cost study; it would sit beside LeanCTX, which Optimax still needs for edits, sandbox, search and fetch |
| Sandbox, search, fetch | LeanCTX, 72 (Context Mode, 76, is ELv2 and reference only) | Cloudflare Code Mode, 68 (Caveman 79 and Repowise 75 score higher in the category but are placed in other slots) | None. No sandbox study has an interval; point estimates for Context Mode's `ctx_execute` run from +2.2% to +121.7% cost | The sandbox is kept for analysis, not as a saving. Code Mode is a Workers library with every host cell partial; the all-in-ones overlap other owners |
| Graph | Graphify, 82 | codebase-memory-mcp, 81 | Graphify: -65.5% input artifact tokens in a modelled harness, -0.4% (noise) in TokenBench. Challenger: maintainers' preprint, 10 times fewer tokens at 83% against 92% answer quality | One point behind; evidence is self-reported and carries a measured fidelity cost |
| Memory | agentmemory, 76 | Repowise, 81 | None for any memory tool. Repowise: -31.6% output tokens in a competitor-run comparison, on the author's own tool | AGPL-3.0 with a hosted product, local-only operation partial, self-reported savings, overlaps every other owner |

Rubric scores are category scores out of 100 from the study's scoring script. They come from published evidence; no tool was run by the study. The rubric is described in [methodology](methodology.md).

## Question, criterion and decision

The study asked for the best open-source alternatives to a five-tool stack: RTK, LeanCTX, Context Mode, Graphify and agentmemory. It reports as of 2026-12-01. Combinations of best-of-breed tools qualified, so a challenger did not have to replace a baseline one for one. The market definition covered tools that cut the tokens a coding agent spends: shell compression, reads and edits, sandboxed execution, code intelligence, memory and cross-cutting layers.

Two pieces of work feed the decision.

- **The landscape study.** Seven independent research lanes, a central metadata pass, a 60-feature rubric and a full two-reviewer verification of every cell of the 83 scored tools. It answers which tools exist, what they document, and what evidence supports their savings claims.
- **The shell-compression evidence sweep.** A pre-registered, cross-lane review of one specific claim, that compressing shell output saves money. The baseline stack had a tool for that job, so the claim needed a harder test than a feature matrix gives.

The criterion above is applied to change. A challenger replaces or joins an incumbent only if it shows more measured value, at an acceptable licence and overlap cost. The incumbents are not claimed to have cleared a measured-savings bar. They remain because each covers a job Optimax needs, and because no candidate showed better evidence for that job.

Optimax's own logic stays above the three tools. Optimax routes models and efforts to delegated work and consults an Advisor; the context stack only decides what enters the context window and what persists between sessions. Nothing in the stack changes the user's chosen Orchestrator model.

## Method in brief

The landscape study ran seven research lanes (Claude and GPT families) against one brief and one 60-feature taxonomy. Of 120 candidates, 82 were in scope and scored, 16 were adjacent infrastructure and 22 were excluded; the baseline tools were scored on the same rubric, with Context Mode as a reference row because its licence is not OSI. Scope gates were an OSI-approved licence, not archived, a commit within 183 days of 2026-12-01, usable from Claude Code, Codex CLI, OpenCode or Pi, and a context or token tool for coding agents.

Scoring uses ten criteria, R1 to R10, each 0 to 5 and weighted to 100. R1 (token evidence) has the largest weight, 20, and is capped by who measured the saving: none 2, self-reported 3, independent 5. All 4,980 cells (83 tools by 60 features) were then checked by two blind reviewers, Claude Sonnet 5.5 and GPT-6.2 Sol, against each tool's repository at a pinned commit, with 650 disagreements and a hidden 5% audit sample adjudicated by Opus 5.5. The measured error is 0.5% [0.1, 2.6] on whether a feature is supported and 5.5% [3.2, 9.4] on the exact label. "Not documented" does not mean absent.

Scores come from published evidence. No tool was installed or run by either study, so a documented feature may not work as documented. The [methodology](methodology.md) page has the lanes, rubric, verification and pooling details.

## Shell-output compression: the evidence sweep

The baseline stack routed shell commands through RTK, which rewrites commands and filters their output before the agent sees it. Its advertised output cut is 60 to 90%. The sweep asked a narrower question than "does the output shrink": does the bill fall, per solved task, with cache effects counted?

### The pre-registered rule

The rule was fixed before pooling. A mechanism is kept only if all of the following hold: at least one grade-A study; a pooled saving of at least 3% across grade A and B studies, with an interval that excludes zero; at least two thirds of grade A and B items showing a net saving; a solve-rate drop of at most 2 points; and no unresolved failure class. The metric order is billed cost per solved task, then cache-weighted input tokens. Tool-reported tokens and tool estimates never count toward keeping a tool.

Evidence came from four lanes: 351 evidence rows merged to 271 items. 150 items were re-graded blind by an independent run of GPT-6.2 Sol, and 44 were adjudicated manually by opening the source. Agreement between the lanes and the blind re-grader was 56.0% exact (84 of 150), 86.7% within one grade and 73.3% on the A/B versus C/D line, with a Cohen kappa of 0.371. None of the grading choices changed a verdict.

### Verdicts

| Mechanism | Pooled effect on cost (95% interval) | Grade-A campaigns | A and B items with a net saving | Verdict |
|---|---|---|---|---|
| Hook filter (RTK, snip, tokf, sqz, squeez, tokenade shell, LeanCTX shell) | +2.7% [-0.9, +6.3], k=8 | 6 | 1 of 30 (3%) | Exclude |
| Proxy (Headroom, RTK proxy, Context Mode Gateway) | +10.9% [-10.1, +31.9], k=4 | 3 | 3 of 11 (27%) | Exclude |
| Sandbox as compression (Context Mode `ctx_execute`) | No study with an interval | 0 | 0 of 5 (0%) | Exclude as a cost lever |
| Terse output (Caveman) | +5.1% [-2.7, +13.0], k=2 | 2 | 1 of 11 (9%) | Exclude |

A positive effect is a cost increase. The hook-filter row fails four of the rule's tests: saving of at least 3%, an interval that excludes zero, two thirds of items with a net saving, and no unresolved failure class. The mean solve-rate change was -1.1 points, with a worst case of -6.5. The proxy pool is heterogeneous (I-squared 98%) because one grade-A study found a large increase and a later version measured nothing.

### What was pooled

The hook-filter pool holds eight studies that reported usable intervals: five graded A and three graded B. They are not all independent of every interested party. One is the RTK maintainers' own sweep, which is counted at half weight, and another, trust-me-bro, was written by the author of a compared tool. The table of the eight studies, with their effects and intervals, is on the [methodology](methodology.md) page.

### Four calibration anchors

Four independent studies of stock RTK anchor the grading. All four were graded A after blind re-grading and adjudication.

| Anchor | Result |
|---|---|
| [JetBrains](https://blog.jetbrains.com/ai/2026/07/rtk-claude-code-token-savings/) RTK study, 80 clean pairs, pre-registered endpoints | +7.6% median cost per task at low effort (p=0.004), +0.1% at high effort, quality tied; +13.8% more turns (p=0.03) and +14.3% more cache reads (p=0.008) |
| [Quesma](https://quesma.com/blog/does-rtk-make-ai-coding-cheaper/) Terminal-Bench 2.1, 1,740 attempts | Fable: -3% cost per pass, +1% equal-task-weighted (interval spans 0); DeepSeek: +7% per pass, +17% equal-task-weighted. Almost all of Fable's saving came from one task |
| TokenTrial, [rtk issue 5087](https://github.com/rtk-ai/rtk/issues/5087) | +36% cost per solved task, 95% CI [+17, +53], with 88 raw re-runs; the v0.3 replication measured +4 to 5% overall (not significant) and +36 to 38% on Bash-heavy tasks |
| [PointFive](https://arxiv.org/html/2607.12161v5) arXiv 2607.12161 | Stock RTK -2.7% [-5.6, -0.1] pooled, holdout -2.3% [-7.4, +2.1]; RTK-ML +6.8%; Headroom +48.4% |

PointFive is the only anchor with a negative point estimate for stock RTK. It stays in the pool at its cost-per-success estimate and in the steelman. It does not satisfy the rule: the pooled saving is under 3%, the holdout interval spans zero, delivered tool output fell only 1.3% so compression cannot explain the difference, and an Opus replication measured -0.1%. RTK-ML was PointFive's own experimental build, not unmodified RTK.

### Why the bill does not move

Shell output is a thin slice of what is billed, and a compressor removes only part of that slice.

| Measure | Value | Source |
|---|---|---|
| Terminal output as a share of Fable input tokens | About 7% | Quesma |
| All tool output as a share of input tokens without RTK | About 11% for Fable, 40% for DeepSeek | Quesma |
| Cap on RTK's share if its slice is cut by 70% | About 3% of input tokens | JetBrains |
| Registry-covered bash output as a share of billed input | About 2.5% | Conflict-disclosed Pi pilot, rtk issue 2292 |
| Modelled saving from a lossless 90% cut of every eligible return | 0.96% of total cost | Tura-AI analysis |

About half of Claude Code's Bash calls already limited their own output with head, tail or wc, according to Quesma. The tools' own counters overstate savings because they take the full raw output as the counterfactual. One reproduction on RTK's develop branch has `rtk gain` reporting 2.1 million tokens saved (100.0%) for a command whose real marginal saving was about 195 tokens ([issue 2805](https://github.com/rtk-ai/rtk/issues/2805)). A user's transcript replay found that with the host's own output cap taken as the counterfactual, RTK's saving was 28.7%, about 112 tokens a command.

Cache pricing decides the sign. Cache reads cost 0.1 times the base input price and 5-minute cache writes 1.25 times, so anything that rewrites earlier turns can lose more than it removes. One study found observation masking saves 19 to 36% with no cache discount and costs 38 to 116% more with a tenth-price cache ([arXiv 2611.22238](https://arxiv.org/html/2611.22238v1)).

### Failure classes still open on 2026-12-01

| Class | Status | Evidence |
|---|---|---|
| Hidden errors or exit codes | Open | Six RTK trackers open (#4421, #3432, #5000, #2974, #3117, #3492), including green summaries on a non-zero exit and a `kubectl get pods` filter that hides CrashLoopBackOff pods |
| Raw re-runs of the unfiltered command | Open | 88 bypasses across 80 runs in TokenTrial; two other users counted 732 and 840 bypasses. It is the agent's escape hatch, so no fix is expected |
| Extra turns and auto-mode re-checks | Open | On one account's working day, re-checks of hook-rewritten Bash calls came to 14.7% of the day's bill ([rtk issue 4627](https://github.com/rtk-ai/rtk/issues/4627)); a single-user report |
| Tool estimator inflation | Open | rtk issue 2805 |
| Proxy cache invalidation | Fixed upstream in Headroom | Closed issues; Headroom 0.42 measured -6% and -2%, not significant. A routing confound is still open |
| Sandbox tool-definition overhead and extra retrieval turns | Open | No study shows it gone; measured overhead about 2,000 to 6,300 tokens |
| Terse-output fixed context cost | Open | Inherent to the design |

A rewrite loop on unsupported flags was fixed in RTK 0.46.0.

### Sensitivity

The hook-filter verdict does not flip under six pooling scenarios or three alternative grade assignments; the scenario table is on the [methodology](methodology.md) page. Dropping any single study, one at a time, leaves the pooled effect between +1.7% and +4.3% and never produces a saving. A deliberately outcome-selected pool of the only two hook studies that favour a saving gives -3.3% [-6.5, -0.1]. The sweep shows this only to bound the bias: it is selection on the outcome, one of the two studies is the maintainers' own, and its own interval spans zero.

### What the sweep did not cover

The sweep covered shell-output mechanisms, sandbox-as-compression and terse output. It excluded read and search compression, MCP-result compression and history summarisation. It did not run any tool. It did not measure LeanCTX's read modes or its externalizing of oversized output, which Optimax relies on, so those are carried by capability and not by a measured saving.

## Slot-by-slot analysis

### Shell output

RTK scored 74 in the shell category, sixth among established OSI tools. Caveman scored 82, Repowise 81, sqz 78 and tokf 76. The ranking was irrelevant once the sweep ran, because the category itself failed the rule. Optimax's decision was to leave shell output with no compressor and to rely on each host's own limits. Claude Code reads back 30,000 characters by default, up to a hard ceiling of 150,000, through `BASH_MAX_OUTPUT_LENGTH` ([tools reference](https://code.claude.com/docs/en/tools-reference)). Codex applies three independent budgets of 10,000 tokens ([openai/codex issue 64408](https://github.com/openai/codex/issues/64408)). Pi cuts at 50 KB or 2,000 lines, per the sweep's recommendation text.

Caveman is a suite: a hook that rewrites shell commands, a five-tool MCP server, a terse-output skill and a memory add-on, so its rubric lead in shell is breadth. Its own benchmark is self-reported (42.9% cheaper whole Claude Code sessions on 32 tasks), JetBrains measured its skill at -8.5% output against -65% advertised, and the sweep's terse-output pool is +5.1% [-2.7, +13.0]. Adopting it for the shell slot would also bring its other output-rewriting parts. The sweep's recommendation was not to install the Caveman terse-output prompt for cost reasons.

The removal has a bounded cost. The sweep puts the ceiling on what removal forgoes at 3 to 4% of input, by the maintainers' and JetBrains' own estimates. The sweep's own suggestion for a cheaper experiment than any tool is lowering `BASH_MAX_OUTPUT_LENGTH` per host; it is untested.

### Reads and edits

LeanCTX scores 72 in the file-read category. It has the deepest feature set in the study: 57 of the 60 features resolve true or partial, including cached delta re-reads, hash-anchored edits, symbol reads and recoverable compressed views, and it supports all four hosts with hook auto-routing.

CodeGraph scores 83 here, a lead of 11, although its primary category is code intelligence, where it scores 77. It documents cached back-reference re-reads, signature-only views, line-range and symbol reads and budgeted read compression, which saturate the read-depth scale. It documents none of the edit features LeanCTX has, so the study calls it a read-layer alternative and not a LeanCTX replacement. Its independent evidence is a modelled benchmark of -54.1% input artifact tokens, which tested artifacts and not billing. Its own claims of 62% fewer tokens and 44% cheaper are self-reported, and a competitor's Codex loop measured -24.4% output tokens. Serena (80; GPL-3.0-or-later application) and Repowise (81) also score above LeanCTX here, on similar read-side evidence.

The largest measured lever in the study is code-read retrieval, but the measurements are on artifact or output tokens, not bills. A modelled benchmark measured Serena at -66.1%, Graphify at -65.5% and CodeGraph at -54.1% input artifact tokens against RTK at -4.9% ([token-consumption-benchmark](https://github.com/vagkaratzas/token-consumption-benchmark/blob/main/REPORT.md)). A competitor's Django comparison measured output tokens down 31.6% with Repowise (the author's own tool), 24.4% with CodeGraph, 14.8% with Serena, 8.9% with Graphify and 6.0% with code-review-graph ([comparison](https://repowise.dev/blog/comparisons/serena-vs-graphify-vs-codegraph-vs-repowise)). A single percentage is not reliable for procurement.

LeanCTX's own independent cost results are null or negative where measured: +10.3% in THOL (classified no measurable difference), 1.18 to 1.74 times in trust-me-bro (its author built a compared tool), and +145.57% weighted cost in a competitor-run strict comparison. The study does not say whether these isolate the read, sandbox, search and fetch tools Optimax uses; Optimax disables LeanCTX's shell tools. LeanCTX stays for capability, not for a measured saving. The study's own recommendation is to trial CodeGraph for reads behind a cost meter, because it leaves edits to the host and overlaps least. That trial is open.

### Sandbox, search and fetch

This slot needs the most careful reading.

Context Mode scored 76 in the sandbox category but its licence is Elastic License 2.0, which is source-available and not OSI-approved ([licence](https://github.com/mksglu/context-mode/blob/main/LICENSE)). It cannot count as an OSI alternative and the study scores it as a reference row only. Among OSI tools, the category ranking is Caveman 79, Repowise 75, LeanCTX 72, Cloudflare Code Mode 68 and gortex 68. The study's headline names Cloudflare Code Mode as the sandbox challenger, because its one-slot rule gives Caveman the shell slot and Repowise the memory slot, where each has the larger margin. Cloudflare Code Mode is an MIT library for applications on Cloudflare Workers, not a coding-agent plugin, and every host cell is partial. So the statement that the baseline leads in the sandbox slot is true against the best single-slot challenger and against a non-OSI reference, and it is not true against the raw category scores of two all-in-ones that overlap the other owners.

Measured evidence does not favour any sandbox. Context Mode's own report is a 99.4% median reduction in output bytes on its 36 largest benchmark rows, but its own live A/B (Final A/B 2) shows 5.7% worse on small tasks and 19.6% worse on large tasks, which the verification reads as higher session token use even though delivered output bytes fell ([results](https://github.com/mksglu/context-mode/blob/main/bench/RESULTS.md)). An analysis by [Pantheon](https://pantheon-org.github.io/agentic-context/analysis/context-mode/) found its 98% headline applies to the summarisation path only, and a competitor-run strict comparison reports +86.48% tokens ([CodexZero](https://github.com/Retro2512/CodexZero/blob/main/reports/complete-comparison-2026-07-28.md)). In the sweep, point estimates for `ctx_execute` ran from +2.2% to +121.7% cost, with no interval and no grade-A study. The measured fixed overhead was about 2,000 to 6,300 tokens of tool definitions.

The sweep recommended keeping `ctx_execute` only as an analysis sandbox, meaning counting, filtering and parsing data so that only the answer enters the context, with no cost credit. Optimax meets that role with LeanCTX, which provides sandboxed execution that returns only stdout, fused search, URL fetch and automatic externalizing of oversized output. That is why Context Mode was retired, for two recorded reasons: its licence is source-available and not OSI, and LeanCTX already provides the role. Running both would also mean two owners of one route, which the study prices at 11 points for Context Mode plus LeanCTX as sandbox.

### Graph and repository structure

Graphify scores 82 in the code-intelligence category, ahead of codebase-memory-mcp, Repowise and code-review-graph at 81 each and CodeGraph at 77. It has the largest community in the class (about 154k stars on a three-day-old snapshot), all four hosts with hook routing, and a verified OSI licence (Apache-2.0 core with MIT components; the hosted platform is separate SaaS and not scored).

A one-point lead is too small to read as decisive on a rubric whose exact-label error is 5.5%; the study reads it as the baseline still leading. The challenger's case is mixed as well. The maintainer-authored codebase-memory-mcp preprint reports ten times fewer tokens and 2.1 times fewer tool calls, but 83% answer quality against 92% for a file-exploration agent ([preprint](https://arxiv.org/abs/2603.27277)), which is a measured fidelity cost.

Graphify's own evidence is a component saving: -65.5% input artifact tokens in a modelled harness, -0.4% (within noise) in TokenBench, and -8.9% output tokens in a competitor's Codex loop. Its 71 times figure is corpus-specific and excludes extraction cost. Lanes also report that agents rarely call graph tools unless something routes them there (lane-reported, not re-opened). Optimax's routing table tells agents to orient with Graphify first; neither study measured whether that gets the tool used.

### Memory across sessions

agentmemory scores 76. All ten memory features resolve true: automatic hook capture, persistence, keyword, vector and fused recall, a memory graph with temporal facts, lifecycle, budgeted injection, shared memory and export. It is Apache-2.0. Its weaknesses are plain: no token-outcome evidence of any kind (R1 evidence label none, R1 capped at 2), hook auto-routing partial, and local-only operation partial because it sends session content to an outside AI provider once one is configured.

Repowise scores 81 in the memory category, with nine of ten memory features true. It is an all-in-one that scores 81 in five of the six categories and 75 in the sixth (sandbox), and it keeps only the memory slot under the one-slot rule. It is AGPL-3.0 with a hosted product beside it, local-only operation and telemetry opt-out are partial, it is young (created 2026-03-23, about 8.4k stars), and its savings figures are the project's own plus a competitor-run Codex loop on the competitor's own tool comparison (-31.6% output tokens on Django). It would overlap every owner it did not replace.

None of the 68 savings and cost claim entries concerns a coding-agent memory feature, so a pure memory tool is capped at R1 2; the leaders differ in capture method, retrieval and local-only behaviour, not in measured savings. OKF Agent Memory, added at the commissioner's request after the seven-lane run, scores 59 (MIT, created 2026-09-05, emerging). It is a curated, git-native complement to automatic capture and its only savings figure is its own: prompt overhead fell from 3,771 to 917 tokens (-75.7%) on one synthetic fixture. The study treats it as a design complement and not as evidence of a saving.

### Cross-cutting tools: measurement, tool surface, compression

Category C6 holds measurement and compression layers. Caveman leads at 82, then Repowise 81, Graphify 79, codebase-memory-mcp 78, sqz 78, CodeGraph 77, Serena 77, beads 77, agentmemory 76 and mempalace 76; LeanCTX (72) and RTK (68) are outside the top ten.

Two points matter for the decision. First, measurement tools exist and are not part of the stack: ccusage (61 in this category) and claude-code-usage-monitor (58) are the study's two purpose-built examples, and it recommends a meter before any change, with cost per solved task and cache reads and writes counted. Second, hosts are absorbing the tool-surface problem. Claude Code's documentation states that 50 tools can use 10 to 20K tokens ([docs](https://code.claude.com/docs/en/agent-sdk/tool-search)). Anthropic reports that programmatic tool calling cut average usage from 43,588 to 27,297 tokens, a 37% reduction on complex research tasks, and labels its tool-search saving, about 77K to 8.7K tokens, as 85% ([Anthropic](https://www.anthropic.com/research/advanced-tool-use)). These are first-party figures; they make third-party tool-surface gateways less necessary as hosts add native deferral.

## Licences and editions

Licence was a scope gate in the study and a deciding factor for Context Mode. The scored artefact is not always the artefact most people install, so the edition matters.

| Tool | Licence as scored | Edition and telemetry notes |
|---|---|---|
| Graphify | Apache-2.0 core, MIT components | Hosted platform is separate SaaS and not scored. Local-only operation partial; Optimax discloses that documentation indexing may call an LLM API |
| agentmemory | Apache-2.0 | Local-only operation partial; sends session content to a provider once one is configured |
| LeanCTX | Apache-2.0 host | `sdk/` and `ee/` trees carry separate commercial terms and are not scored. From v3.11 product telemetry is on by default, which Optimax discloses and can turn off |
| RTK (retired) | Apache-2.0 `rtk-oss` edition | Standard distribution mixes in BUSL-1.1 components; RTK Pro is separate |
| Context Mode (retired) | Elastic License 2.0 | Source-available, not OSI; a paid hosted gateway exists |
| CodeGraph | MIT | Telemetry opt-out partial |
| Caveman | Apache-2.0 | Telemetry on by default; local-only operation partial |
| Repowise | AGPL-3.0 | Network copyleft; hosted product beside it; telemetry opt-out and local-only partial |
| Serena | GPL-3.0-or-later application, MIT language-server layer | Copyleft applies to the application |
| codebase-memory-mcp | MIT | Local-only and telemetry opt-out verified true |
| Cloudflare Code Mode | MIT | Library for Workers and the Agents SDK |

The study also excluded tools for non-OSI licences: three under PolyForm (alexgreensh-token-optimizer, gitnexus, symforge), byterover and Context Mode under Elastic-2.0, and jcodemunch-mcp under a non-commercial dual-use licence. Closed-source and SaaS-only products, abandoned repositories (no commit in over 183 days) and coding-agent hosts were out of scope. Commercial editions of the scored projects were listed but not evaluated, so a buyer who wants a commercial option needs a separate study.

Licence drift is part of the finding. Five lanes recorded drift toward source-available terms or open-core splits, and the study's advice is to pin the release and the artefact, not the brand. A relicensing of Context Mode to an OSI licence, or an Apache-only RTK default, would change the all-OSI picture.

## One owner per job

The study quantifies the cost of overlap with a composability penalty: 5 points for two owners of the same route, 4 for double compression of one output stream, and 2 for an overlapping hook event, capped at 25. Three anti-patterns are documented:

| Pair | Penalty | Why |
|---|---|---|
| RTK plus a Headroom proxy | 4 | The proxy compresses output RTK already rewrote, and both sit on the Bash path |
| RTK plus LeanCTX in shell mode | 11 | Two owners of the shell route and two PreToolUse:Bash hooks |
| Context Mode plus LeanCTX as sandbox | 11 | Two owners of sandboxed execution and indexing |

All-in-one tools make this worse. LeanCTX reaches a category-specific depth of at least 3 in all six categories, Caveman in five and Repowise in six, so each overlaps several owners. This is why Optimax enforces a single owner per job in code and not only in documentation. The `stack.py` script wires one canonical MCP key per tool, and computes LeanCTX's `disabled_tools` from the live tool lists so that its shell, memory, knowledge, session and graph tools stay hidden: the plain host shell, agentmemory and Graphify own those jobs. `verify` fails when a LeanCTX shell tool is exposed, when any tool name is exposed by two servers, or when a retired tool is still wired. Installation, wiring and retirement need an explicit yes recorded per tool, and `retire` removes only the retired tools' entries.

The study also scored five stack recipes, A to E, between 73.2 and 81.0, against 74.0 for the five-tool stack as it stood. These are model outputs from published evidence, not measured results. The highest, a single Repowise install at 81.0, inherits Repowise's AGPL-3.0 licence and partial local-only operation. The study's own advice is to treat rubric leads as a shortlist for trials behind a meter, and not to choose on stars, which lag by up to 77 days and say nothing about token outcome.

## What would change the decision

The shell decision has explicit reversal criteria. It would be reopened by either of two things:

1. A grade-A study, independent of the tool maker, showing a saving of at least 3% in cache-weighted cost per solved task with an interval excluding zero, on a host and model that Optimax supports.
2. A pre-registered paired A/B on a real workload, run for at least two weeks with matched tasks, a cost-per-solved-task endpoint, a no-op-hook control and a logged count of raw re-runs. A log-heavy Codex workload is the only subgroup with favourable point estimates, and it would need that trial before any conditional status could be granted.

For the rest of the stack, the landscape study lists what would change its picture: a host-native large-output handler measured against RTK-class tools on billed cost; a neutral harness covering the five slots that lets R1 move from capped labels to measured values; a relicensing of Context Mode, or an Apache-only RTK default; and any independent memory benchmark with billed cost, which would remove the R1 cap of 2 for the whole memory class.

The open follow-up is a set of metered trials. The study recommends installing a meter first and then trialling one challenger in one slot, with CodeGraph for reads the least overlapping. Repowise is the other candidate with a rubric lead, for memory; its AGPL-3.0 licence and overlap are costs to weigh before a trial. No such trial has been run, and this page records none. Until one reports, the rubric leads are a shortlist and not a reason to migrate.

## Limitations

- **No hands-on benchmarking.** Neither study installed or ran any tool. R1 rests on published studies, most by interested parties: of 68 savings and cost claim entries, 37 were self-reported by the tool's author, 21 independent, 6 conflict-disclosed and 4 by competitors. 57 were verified true, 6 partial, 3 false and 2 were unreachable.
- **Not documented is not absent.** 1,627 of 4,980 cells (33%) are not documented and earn nothing, so a tool whose repository documents little scores low whatever it can do. The exact label is wrong for about 5.5% of cells and the closed-list false label for about 19.1% (interval 10 to 33%, from 47 audited cells).
- **Rubric weights are a judgement.** A different weighting could reorder close scores. Two sensitivity runs flip no slot winner, category top three or stack order.
- **Thin scores.** 36 scored tools were named by only one lane, so their judgement criteria rest on one lane plus verified cells. The need profile was assumed from the brief, not interviewed.
- **Coverage gaps in the shell sweep.** Reddit and X could not be read, and Hacker News and GitHub over-sample people who removed a tool. Most controlled studies are small, synthetic, low-effort or run by interested parties, and several report API-equivalent rather than provider-billed cost. The pooled estimate is indicative, not a formal meta-analysis, and its interval is narrower than a Hartung-Knapp interval would be, which favours keeping the tool. Pi and OpenCode evidence is thin. snip, tokf, sqz, squeez and l0-compressor have no billed study, so their exclusion rests on the mechanism and the RTK analogy.
- **Newer releases and quota.** The latest independent test is RTK 1.2.0; RTK 1.3.0 (30 November 2026) is untested. Subscription quota effects are not metered.
- **A snapshot.** Both studies are dated 2026-12-01, and 52 of the 83 scored tools were created in 2026. The sweep's own confidence is high for hook filters and for proxies on Claude Code, medium for the sandbox and terse output, and low for filters with no billed study.

## References

Primary sources, as cited by the two studies.

### Shell-compression benchmarks

- JetBrains AI, ["Does rtk skill really cut agent tokens by 60-90%? We tested it"](https://blog.jetbrains.com/ai/2026/07/rtk-claude-code-token-savings/)
- Kotrys and Migdal, Quesma, ["RTK reports huge token savings, but our cost benchmarks disagree"](https://quesma.com/blog/does-rtk-make-ai-coding-cheaper/)
- TokenTrial, [rtk-ai/rtk issue 5087](https://github.com/rtk-ai/rtk/issues/5087) and [v0.3 findings](https://github.com/bishtashish708/tokentrial/blob/main/results/v0.3/FINDINGS.md)
- Weinberger and Hozez, ["Token Reduction Is Not Cost Reduction"](https://arxiv.org/html/2607.12161v5), arXiv 2607.12161
- Glia Intelligence, ["RTK reported 76% less shell output"](https://gliai.com/research/rtk-token-savings-benchmark)
- TokenBench, [results](https://tokenbench.app/llms.txt)
- RTK AI Labs, ["RTK on SkillsBench"](https://rtk-ai.app/blog/rtk-on-skillsbench)
- skilllab, [rtk-ai/rtk issue 4640](https://github.com/rtk-ai/rtk/issues/4640)
- trust-me-bro, [paired benchmark](https://github.com/malochapo/trust-me-bro)
- THOL, ["Do Token Optimizers Really Save Tokens?"](https://tokenade.net/en/thol)
- Daseinlabs, [code-compression-bench](https://github.com/daseinlabs/code-compression-bench)
- Condense, [token compression tools comparison](https://condense.chat/blog/best-token-compression-tools/)
- JetBrains AI, ["Does Speaking to Agents Like Cavemen Really Save 65% of Tokens?"](https://blog.jetbrains.com/ai/2026/07/speak-to-ai-agents-like-cavemen-tosave-tokens/)
- Context Mode, [bench results](https://github.com/mksglu/context-mode/blob/main/bench/RESULTS.md); CodexZero, [complete comparison](https://github.com/Retro2512/CodexZero/blob/main/reports/complete-comparison-2026-07-28.md)
- Yang et al., ["Context Has a Price"](https://arxiv.org/html/2611.22238v1), arXiv 2611.22238
- RTK trackers: [issue 2805](https://github.com/rtk-ai/rtk/issues/2805) (savings accounting), [issue 4421](https://github.com/rtk-ai/rtk/issues/4421) (exit codes), [issue 4627](https://github.com/rtk-ai/rtk/issues/4627) (auto-mode re-checks), [issue 2292](https://github.com/rtk-ai/rtk/issues/2292) (Pi pilot)

### Read, graph and memory benchmarks

- vagkaratzas, [token-consumption-benchmark](https://github.com/vagkaratzas/token-consumption-benchmark/blob/main/REPORT.md)
- Codebase-Memory maintainers, [preprint](https://arxiv.org/abs/2603.27277)
- Repowise, [comparison of Serena, Graphify, CodeGraph and Repowise](https://repowise.dev/blog/comparisons/serena-vs-graphify-vs-codegraph-vs-repowise) (the author's own tool is compared)
- OKF Agent Memory, [repository](https://github.com/okf-memory/okf-agent-memory) and [benchmark result](https://github.com/okf-memory/okf-agent-memory/blob/develop/benchmarks/results/BENCHMARK_RESULTS_DMAA_anthropic_claude-opus-5.md)
- Anthropic, [advanced tool use](https://www.anthropic.com/research/advanced-tool-use) and [code execution with MCP](https://www.anthropic.com/engineering/code-execution-with-mcp); Claude Code, [tool search](https://code.claude.com/docs/en/agent-sdk/tool-search) and [tools reference](https://code.claude.com/docs/en/tools-reference); Cloudflare, [Code Mode](https://blog.cloudflare.com/code-mode-mcp/)

### Tool repositories and licences

- Graphify: [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify)
- agentmemory: [rohitg00/agentmemory](https://github.com/rohitg00/agentmemory)
- LeanCTX: [yvgude/lean-ctx](https://github.com/yvgude/lean-ctx) and its [licence map](https://github.com/yvgude/lean-ctx/blob/main/LICENSE.md)
- RTK: [rtk-ai/rtk](https://github.com/rtk-ai/rtk) and its [editions and licence](https://github.com/rtk-ai/rtk#editions-and-licence)
- Context Mode: [mksglu/context-mode](https://github.com/mksglu/context-mode) and its [licence file](https://github.com/mksglu/context-mode/blob/main/LICENSE)
- Challengers: [CodeGraph](https://github.com/colbymchenry/codegraph), [Caveman](https://github.com/JuliusBrussee/caveman), [Repowise](https://github.com/repowise-dev/repowise), [codebase-memory-mcp](https://github.com/DeusData/codebase-memory-mcp), [Serena](https://github.com/oraios/serena), [Cloudflare agents](https://github.com/cloudflare/agents)

### Optimax

- [0.7.0 changelog](https://github.com/alo-exp/optimax/blob/main/CHANGELOG.md), [context-stack skill](https://github.com/alo-exp/optimax/blob/main/skills/context-stack/SKILL.md) and [routing table](https://github.com/alo-exp/optimax/blob/main/skills/context-stack/references/routing.md)

The two studies' working files are the landscape report (`landscape-report.md`, with `GATES.md` and the verification files under `fullverify/reconcile`) and the shell-compression report (`research_report.md` and `decision-record.md`). They are kept with Optimax's research materials and are named here for provenance.
