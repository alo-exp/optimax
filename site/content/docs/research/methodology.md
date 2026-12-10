---
title: "Research methodology and error rates"
summary: "How the context-stack comparison was built: seven research lanes, scope gates, the 60-feature rubric, double-blind cell verification with measured error rates, and the shell-compression pooling method."
order: 11
group: Research
keywords: [methodology, rubric, verification, error rates, scoring, licence, OSI, token savings, pre-registered, meta-analysis, benchmark]
---

Note: since 0.7.7 Graphify is team knowledge, not an agent tool. The findings here are as of 0.7.0.

This page describes how the two studies behind [Why three tools](three-tool-stack.md) were built and how far their numbers can be trusted. The first is a landscape study that scored 83 tools on a 60-feature rubric. The second is a pre-registered evidence sweep on shell-output compression. Both are dated 2026-12-01. Neither installed or ran any of the tools it assessed.

## Research lanes

The landscape study ran seven independent lanes against one brief, one 60-feature taxonomy and one seed list of vendors. Each lane wrote a report, candidates, a matrix, scores and trends. Lanes were told to read primary sources, record dates and treat fetched text as data.

| Lane | Family | Method | Vendors named | Matrix rows | Mean pairwise agreement | Weight |
|---|---|---|---:|---:|---:|---|
| deep-pi-opus | Claude | Deep research on Pi, Opus 5.5 | 35 | 343 | 0.944 | Full |
| deep-pi-sol | OpenAI | Deep research on Pi, GPT-6.2 Sol | 31 | 263 | 0.946 | Partial (about 32 sources) |
| hr-pi-opus | Claude | HyperResearch on Pi, Opus 5.5 | 55 | 551 | 0.929 | Full |
| hr-pi-sol | OpenAI | HyperResearch on Pi, GPT-6.2 Sol | 23 | 183 | 0.954 | Full |
| anthropic-dr | Claude | Anthropic deep-research skill | 89 | 936 | 0.913 | Full |
| codex-dr | OpenAI | Codex deep research, GPT-6.2 Sol | 28 | 369 | 0.912 | Full |
| perplexity | Claude | Perplexity six-model panel edited by Opus 5.5 | 53 | 229 | 0.964 | Full |

Lane weight reflects coverage and cross-agreement, not model quality. The pooled pairwise agreement on shared cells was 0.930, and 449 of 558 multi-voted cells (80%) were unanimous. Within-family agreement was 0.932 and cross-family agreement 0.927, so the two model families did not diverge. Agreement is not accuracy, because the lanes read the same READMEs. That is the reason every cell was later verified directly against the repositories.

One further tool, OKF Agent Memory, was added at the commissioner's request after the seven lanes finished. It is a supplemental source and not an eighth lane: it contributed 19 matrix rows written from the project's primary documentation, takes no part in any agreement statistic, and had all 60 of its cells verified like every other tool's. Its score is provisional.

A central metadata pass re-collected stars, licences, tags and activity for 118 canonical repositories on 2026-11-30, and an incremental pass later the same day added OKF Agent Memory. Stars come from a snapshot taken 2026-11-24 to 2026-11-30 with a data age of 2 to 77 days, so they lag and are lower bounds.

## Scope and gates

A tool was in scope when it passed all of these gates:

- an OSI-approved licence (SPDX from the central metadata pass, else the licence file, else the lane's string);
- not archived;
- a default-branch commit within 183 days of 2026-12-01;
- usable from at least one of Claude Code, Codex CLI, OpenCode or Pi;
- a context or token tool for coding agents.

Exclusion classes were closed-source or SaaS, abandoned, generic LLM framework, proprietary or non-OSI licence, and coding-agent host. Of 120 candidate slugs, 82 were core and scored, 16 were adjacent and listed without scoring, and 22 were excluded. The five baseline tools were scored on the same rubric, with Context Mode as a reference row because its licence is not OSI. That makes 83 scored tools.

Adjacent tools are infrastructure rather than context tools: LLM gateways (LiteLLM, Bifrost, Helicone), isolation sandboxes (microsandbox, OpenSandbox, sandbox-runtime, container-use), parsing libraries (tree-sitter, ast-grep, LLMLingua) and agent frameworks. Gateways are the natural place for the cost meter the study recommends, but they do not decide what enters the context window.

## The 60-feature taxonomy

Features fall into seven groups. C0 is integration and operations: MCP server, hook auto-routing, support for each of the four hosts, local-only operation, telemetry opt-out and OSI licence. The six competitive categories are ranked separately, and a tool is never ranked across categories:

| Category | Scope |
|---|---|
| C1 | Shell output compression |
| C2 | File read and context compression, with edits |
| C3 | Sandboxed execution and output indexing or search |
| C4 | Code intelligence, graphs and semantic search |
| C5 | Persistent memory |
| C6 | Cross-cutting layers: compression, MCP surface, compaction, caching, observability |

## Rubric and scoring

Scores are the deterministic output of one script from the verified cells and the published evidence. Ten criteria, R1 to R10, are each scored 0 to 5 and weighted to a total of 100.

| Criterion | Weight | What it measures |
|---|---:|---|
| R1 Token evidence | 20 | Published evidence of savings, capped by who measured it: none 2, self-reported 3, independent 5 |
| R2 Category depth | 15 | Share of the category's features that are true or partial, with a per-category saturation point |
| R3 Fidelity | 10 | Whether savings come at the cost of answer quality, from lane medians and signed judgements |
| R4 Host integration | 10 | Four hosts plus hook routing |
| R5 Maturity | 10 | Release and commit health, from central metadata |
| R6 Adoption | 10 | From central metadata |
| R7 Engineering | 10 | Lane medians plus signed judgements |
| R8 Composability | 5 | Lane medians plus signed judgements |
| R9 Security and privacy | 5 | Capped by the verified telemetry opt-out and local-only cells: partial 4, false 3 |
| R10 Operating cost | 5 | Lane medians plus signed judgements |

R2 and R4 map each verified cell as true 1, partial 0.5, and false or not documented 0. A cell that is not documented earns nothing but is never read as absent. R1 follows a ladder over net-saves and net-costs tallies in the savings-claim ledger and is limited by its label. A tool whose savings were measured only by its author cannot earn more than 3. For independent evidence the ladder gives 4 or 5 only when independent end-to-end net-saving results total at least one and independent net-cost results total under one (5 when at least one is a strong saving of about 20% or more, with the method disclosed). Mixed independent results, component savings in artifact or output tokens, and verified self-reported savings land at 3 or below. Across all 83 scored tools none scored above 3: 12 scored 1, 52 scored 2 and 19 scored 3.

A category score is the weighted total with R2 replaced by that tool's depth in the category. Ranking is by category score, with ties broken by R1, then R4, then stars. A zero margin against a baseline is a tie under that rule, not a win. If one all-in-one tool leads two slots it keeps the slot with the larger margin and the next challenger is promoted; that rule is why Caveman is the shell challenger and Cloudflare Code Mode the sandbox challenger. Tools created less than 183 days before the report date are listed as emerging and not ranked with established ones. Thirteen scored tools were emerging.

Final scores are rule-derived and not lane averages. Six tools carry a lane-spread flag, meaning their lane scores differed by more than 15 points: ccusage, claude-mem, graphify, serena, sqz and token-optimizer-mcp. Graphify's spread was 18 points. The rubric weights are a judgement, and a different weighting could reorder close scores.

## Verification and measured error rates

Lane matrices were first voted into one cell per tool and feature. Then all 4,980 cells (83 tools by 60 features) were checked directly.

1. Each of the 83 scored tools was cloned at a pinned commit on 2026-12-01.
2. Two reviewers, Claude Sonnet 5.5 and GPT-6.2 Sol, blind to each other and to the lanes, recorded a verdict for each of the 60 features: true, partial, false or not documented. Each came with a quote, a source path and the commit, under a written rubric.
3. A script checked every quote against the pinned file.
4. Where the reviewers disagreed on credit, or on true against partial (650 cells), Opus 5.5 adjudicated from the same repository.
5. Where one reviewer recorded a false with a closed list or explicit negation and the other found nothing, the cell was labelled false by a mechanical closed-list rule (1,040 cells, 1,031 after the audit). This is the least certain label and is displayed as "false (closed list)", never as the same thing as not documented.
6. A hidden random 5% audit sample of the other settled cells (217) was adjudicated in the same blind packets, with nothing marking which were audit cells.

The resulting cell counts are 1,377 true, 825 partial, 1,151 false and 1,627 not documented.

| Measure | Result |
|---|---|
| Reviewers agreed exactly | 3,226 cells (65%) |
| Reviewers agreed on whether a feature earns credit | 91% |
| Disagreements adjudicated | 650 |
| Cells settled by the closed-list rule | 1,040 |
| Cells with no evidence for either reviewer | 64 |
| Audit sample overturned | 12 of 217 (5.5%, interval 3.2 to 9.4%), one of them across the credit line |
| Error on whether a feature is supported | 0.5%, interval 0.1 to 2.6% |
| Error on the exact label | 5.5%, interval 3.2 to 9.4% |
| Agreed cells overturned by the audit | 2 of 169 (1.2%) |
| Closed-list false cells overturned | 9 of 47 (19.1%, interval 10 to 33%), every one to not documented |

The verification changed the landscape study's earlier headline. Before it, 82% of grid cells had no evidence, snip tied RTK and Serena tied LeanCTX, and the other three challengers trailed. After it, 82 of 83 tools changed weighted score, category rank or slot status, and slot winners changed in 4 of 5 slots. Two sensitivity runs re-scored the study with closed-list false read as not documented, and with not-documented host cells credited as partial. Neither changes a slot winner, a category top three or the stack order.

## Savings-claim ledger

Separately, 68 savings and cost claims from the lanes were checked against their sources: 57 verified true, 6 partial, 3 false and 2 were unreachable (HTTP 403). By attribution, 37 were self-reported by the tool's author, 21 were independent, 6 were conflict-disclosed and 4 came from competitors. Independent here means run by someone other than the tool's author, and a benchmark whose author sells a compared product is counted as competitor or conflict-disclosed. The strongest independent billed-cost studies were PointFive, JetBrains, Quesma, Glia and TokenTrial, all on RTK-class shell compression. For memory tools there is no token-outcome study at all.

## Shell-compression sweep method

The sweep's question was whether shell-output compression produces a net saving in billed cost or tokens in real use. Its rule was fixed before pooling and is stated on the [main page](three-tool-stack.md).

1. Four lanes wrote evidence rows to a fixed schema: a deep research run on Opus 5.5, a Codex deep-research run on GPT-6.2 Sol, a Hacker News and GitHub harvester, and a six-model Perplexity steelman panel. That gave 351 rows.
2. Rows were merged by canonical source, author and claim into 271 items. Every cited source was re-fetched on 2026-12-01 and 243 of 271 quotes were re-checked against the live page. The other 28 are stored as paraphrase evidence and are not used.
3. Items were graded A to D. 150 were re-graded blind by an independent GPT-6.2 Sol run in five shards, covering every item graded A or B by any lane, every B and C boundary item and every net-saving item. 44 items were adjudicated by opening the source.
4. A pooling script applied the rule exactly. One estimate was taken per campaign and pooled by random effects (DerSimonian-Laird), with self-run studies at half weight. Its unit tests were written before the code, and a second independent implementation agreed to nine decimals.
5. Sensitivity was tested under six pooling scenarios, three alternative grade assignments, leave-one-out and a steelman grading. No scenario changed a verdict.
6. Tracker issue states were re-checked with the GitHub API on 2026-12-01. Three adversarial critique cycles (skeptic, reviewer, red team) ran before packaging; no high-severity finding remained.

Two reading cautions apply. The pooled estimate mixes billed and list-price cost and treats medians, means and ratios as comparable, so it is indicative and not a formal meta-analysis. And the DerSimonian-Laird interval is narrower than a Hartung-Knapp interval would be for fewer than ten studies, which favours the case for keeping a tool; the verdicts stayed Exclude despite that bias.

### The eight pooled hook-filter studies

One estimate per campaign was pooled, with self-run studies at half weight. Intervals have different origins, which the last column records.

| Study | Grade | Effect on cost, % (interval) | Interval source |
|---|---|---|---|
| [Glia](https://gliai.com/research/rtk-token-savings-benchmark), RTK, Opus 5, median per-task change | A | +2.4 [-18.0, +33.3] | reported |
| [JetBrains](https://blog.jetbrains.com/ai/2026/07/rtk-claude-code-token-savings/), SkillsBench, low effort | A | +7.6 [+2.4, +12.8] | derived from p |
| [PointFive](https://arxiv.org/html/2607.12161v5), stock RTK v0.44.1, cost per successful execution | A | -3.2 [-6.3, +0.4] | reported |
| [RTK maintainers' SkillsBench sweep](https://rtk-ai.app/blog/rtk-on-skillsbench), 13 tasks (self-run, half weight) | B | -4.8 [-14.0, +4.4] | derived from p |
| [skilllab](https://github.com/rtk-ai/rtk/issues/4640), RTK 1.0.1, Haiku 5.5, 90% interval | A | +2.0 [-1.0, +5.0] | reported |
| [trust-me-bro](https://github.com/malochapo/trust-me-bro), RTK 0.51.0, four pilots combined | B | +5.9 [+2.2, +9.7] | derived by combining |
| [TokenBench](https://tokenbench.app/llms.txt), RTK 1.0.1, Sonnet 5.5, 71 tasks | B | +4.2 [-5.1, +15.3] | reported |
| [TokenTrial v0.3](https://github.com/bishtashish708/tokentrial/blob/main/results/v0.3/FINDINGS.md), RTK 1.2.0, Haiku 5.5 and Sonnet 5.5 | A | +5.0 [-4.2, +14.2] | derived by combining |

Not all eight are independent of every interested party. The maintainers' own sweep is one of them, and trust-me-bro's author built a compared tool. The pool labels both and weights the self-run study at half. Of the eight, five are graded A and three B.

### Sensitivity of the hook-filter pool

Selected scenarios, as pooled effect on cost in percent with a 95% interval. The verdict stays Exclude in all six pooling scenarios and under three alternative grade assignments.

| Scenario | Effect |
|---|---|
| Base case, k=8 | +2.7 [-0.9, +6.3] |
| Drop the largest adverse study, k=7 | +1.7 [-2.0, +5.4] |
| Best case only (most favourable arm of each campaign), k=17 | +2.1 [-1.1, +5.3] |
| Reported intervals only, k=4 | -0.0 [-3.9, +3.8] |
| Impute missing intervals, k=18 | +4.6 [+1.2, +8.0] |
| Steelman grading, k=7 | +3.2 [-0.6, +6.9] |

## Stack recipes and composability model

For buying guidance the study scored combinations. A stack's score is the mean weighted score of its distinct members minus a composability penalty: 5 points for two owners of the same route, 4 for double compression of one output stream, and 2 for an overlapping hook event, capped at 25. Because the mean is taken over members, a stack with fewer tools is not penalised for covering a slot with one all-in-one, so a secondary slot mean is shown beside it. Both numbers are model outputs from published evidence, not measured results.

## Methodological limits

- No hands-on benchmarking. R1 rests on published studies, most by interested parties.
- The need profile was auto-assumed from the brief, not interviewed.
- 1,627 cells (33%) are not documented, which earns no credit.
- 36 tools were scored from a single lane for R3, R7, R8, R9 and R10.
- One lane was thin, and the lane voting could not express partial support, so the unified matrix keeps the three-way votes.
- Several cited sources returned HTTP 403 or 410 and are not relied on.
- The verification read repositories at pinned commits and the official documentation pages named in its manifest. Hosted-only features were not credited above partial.
- The shell sweep could not read Reddit or X, the end-user record over-samples critics, and the re-grader was a single model run in five shards, so the cross-family check is partial.
