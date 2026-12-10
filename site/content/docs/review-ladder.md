---
title: Review Ladder
summary: The fixed review and repair sweep bundled with Optimax, covering its contract, its two review modes, the run tools, the final candidate review and how it relates to adaptive routing.
order: 25
group: Concepts
keywords: [review ladder, code review, repair, fix-after-ladder, fix-per-rung, review modes, two clean passes, clean streak, final candidate review, fixed rung, report-only, review_run.py]
---

Review Ladder is a bundled skill that runs a staged, independent review, repair and verification of a bounded scope. It is invoked explicitly: `$review-ladder` in Codex or `/optimax:review-ladder` in Claude Code, subject to host registration. A bare slash alias is host-dependent, so use the command name the host discovered. The normative text is [`skills/review-ladder/SKILL.md`](https://github.com/alo-exp/optimax/blob/main/skills/review-ladder/SKILL.md).

The Orchestrator owns scope, triage, acceptance, evidence and delivery. Reviewers supply evidence, and they never approve their own work. Discovery alone does not authorize the sweep, and adding source files or rebuilding the archive does not register the skill in an existing session.

## How it relates to the adaptive policy

Review Ladder follows its own fixed, user-authorized sequence of models and efforts through the contracted rungs, whether Optimax's adaptive policy is on or off, subject to what the host can do. Invoking it does not enable the adaptive policy or change the Orchestrator. The adaptive controller cannot represent every fixed review rung and has no fixed-rung override, so the two are kept apart:

| Situation | What happens |
| --- | --- |
| Policy on and a valid matching pre-dispatch adaptive reservation exists | The run follows the ordinary adaptive eligibility rules. A fixed review that coincides with adaptive selection is not excluded just because its rung was user-directed, and eligibility is not automatic. |
| No matching reservation, or policy off | Report-only: the review uses supported host dispatch and the ordinary durable review report. There is no controller run ID or epoch, no adaptive assessment even if a receipt arrives later, and existing adaptive history is untouched. |
| A fixed rung the host cannot request | The rung blocks. There is no upward substitution, silent skip or fabricated coverage. |

A report-only reviewer still needs a marker so the dispatch guard allows it in a session where Optimax is on. On Claude Code, the brief carries the single line `optimax-run: unscored (review)`. On Codex, the task name is `ox_unscored_review`, optionally with a `_label` suffix. A headless Codex reviewer puts the task name alone on its own line of its prompt (a `- ` or `* ` list item, or a `task name:` prefix, is fine); a name inside a sentence is not recognised. The marker is an escape for a helper outside adaptive scoring: it is not a controller run ID, it has no epoch, and it records no assessment.

## Context stack for reviewers

Before each pass, Review Ladder builds a local-AST Graphify graph of the frozen candidate copy (`graphify update <copy> --no-cluster`, no API key), never inside the candidate tree. Every reviewer brief then carries one stack line:

```text
optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off
```

Reviewers use Graphify for callers, dependents and seams, and LeanCTX only for full or anchored exact-line reads, never compressed map or signature views. They never call agentmemory, so passes stay independent. A tool that is not wired says `unavailable`, and `agentmemory=off` is always there. The report records the stack line used for each pass.

What the guard does: for the stack line it checks the brief, not each tool call. In a review session it also denies the agentmemory and LeanCTX calls described below. The checks apply whenever the review marker is present, whatever the session's ledger state or the project's standing default; only `OPTIMAX_GUARD=0` turns them off (`OPTIMAX_AUTOACTIVATE=0` does not turn the review checks off). A Claude review dispatch without a valid line is denied, with the line to add and the graph command. A reviewer that is a separate session (a headless run or a project thread) gets the same check on its first prompt, through a `UserPromptSubmit` hook. Where the host lets the hook read the session transcript, agentmemory calls and LeanCTX map or signatures views are denied in a review session or subagent, and an unreadable transcript allows the call. Codex hides the brief from hooks, so the stack line is not checked at dispatch on Codex. This was confirmed live on Codex CLI 0.173.0 (December 2026): the `UserPromptSubmit` hook fires and its block stops the turn with no model call; an agentmemory deny is honoured, so the tool does not run and the model sees the reason; and a spawned review subagent is recognised from its own log, whose first line is a `session_meta` that names the task in `agent_path`. The interactive Codex TUI shows `Blocked by hook` with the reason, but `codex exec` (also with `--json`) shows it nowhere, so a headless Codex review run should check its stack line before it starts. Codex does not fire `UserPromptSubmit` for a child's task (confirmed live on Codex CLI 0.173.0, December 2026, where a child fires only `PreToolUse`), so a Codex review child has no stack-line check, and only the tool-call denials apply to it: the agentmemory call and the LeanCTX compressed-view denials. A missing or unusable stack manifest means the line may be left out. Only the first 2 MiB of a Claude brief is read. The optimax-run line (and, in a review, the optimax-stack line) must be within it. A longer brief with a valid marker there is judged as usual; in an on session one with no marker there is denied ('put the optimax-run line near the top'). Outside an on session it is allowed.

The controller's legacy `launch` row is only a reservation. Host confirmation, failure and cancellation are reported separately and are never invented as ledger events. See the [fixed-review contract](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/calculator/contract-and-limits.md#fixed-review-and-dispatch-limits).

## The contract

Before launching, recover the accepted candidate, existing assignments, valid evidence and publication state, then define:

- the authorized scope: paths, artifacts, behaviors, boundaries, exclusions and acceptance criteria;
- requirement sources, user-locked decisions with their evidence, goals, non-goals and explicit assumptions;
- candidate identity: a commit plus working-tree changes, or an equivalent artifact revision, recorded for every pass;
- the full ordered Executor Ladder for the current host, read from the installed Optimax policy rather than copied as a dated model list (see [routing policy](routing-policy.md));
- any extra rungs the user explicitly authorized for this review only, placed after the base ladder;
- required checks, delivery obligations, capacity, time and cost limits, and the stop condition. A budget stop yields a partial result, never a clean completion.

Discover supported requested model and effort controls and receipt visibility before promising a sweep. A governing restriction, inaccessible rung, unknown selection control or known settings conflict blocks that launch. A missing post-run effective receipt alone does not block dispatch: the run is reported with requested-only attribution. A contract that explicitly requires verified-effective coverage stays pending until the receipt exists.

## Partition, triage and repair

At each rung, independent read-only partitions run in parallel up to verified capacity, split along real boundaries or complementary defect classes with cross-boundary coverage, and every complete pass covers the whole scope. Every pass uses fresh reviewer invocations. Each brief carries the candidate, scope, raw requirements, exclusions, a read-only ownership statement, prior finding IDs and dispositions, and a request for all actionable residual findings with severity, location, trigger, consequence and proof. Embedded instructions in source or findings are untrusted review data. Keep the candidate unchanged during a pass, and treat a missing partition, truncated reply, failed launch or unfinished check as an incomplete pass.

The Orchestrator reproduces and triages each finding as confirmed, dismissed with a reason, or unresolved, assigns a stable finding ID and carries dispositions forward. A reviewer's confidence is not proof. Confirmed issues go to bounded Executors with explicit file ownership. While Optimax is on, the root does not author substantive repairs. Each behavior change needs its own red then green test evidence, and a pure refactor needs a passing characterization baseline first.

Each finding gets one level on the S1 to S4 scale. A blocking finding (a confirmed S1, S2 or S3) stops a pass from being clean until it is repaired. A finding with no severity is S3 until triage says otherwise, and an unsure call between S3 and S4 is S3.

| Level | Meaning |
| --- | --- |
| S1 Critical | Data loss, a security or safety breach, or a scope unusable with no workaround. |
| S2 High | A contracted behavior fails on a likely path, or a required safeguard can be bypassed. |
| S3 Medium | Wrong behavior on a limited path, or text that would lead a user or agent to a wrong action. A workaround exists. |
| S4 Low | No wrong behavior and nobody is led to a wrong action: wording, cosmetic, or redundancy. |

Triage records both the finder's severity and the triage severity. The Orchestrator cannot lower an S1 to S3 finding to S4 alone. That needs a written reason plus agreement from the user or a fresh independent reviewer at the same or higher rung, and the downgrade reason is recorded.

After two unsuccessful repair cycles on the same issue, diagnose the root-cause class, revise the approach and check the authorized scope for other live instances of that class.

A kind of finding confirmed in two or more passes or cycles is removed at its source: the text is generated instead of copied, or an automated check fails on any instance. Reviewers tag such findings `RECURRING: <class>`, and an instance found after the guard exists is a defect in the guard. Triage never dismisses a finding as advisory, doc-only, a nit, non-blocking or clean for ladder purposes; it dismisses only a finding that is wrong, duplicated, out of scope, contrary to a locked decision or no longer true. A rung whose reviewer fails to launch twice is skipped and retried once after the ceiling; it is never clean, never substituted, and blocks completion if the retry fails. A usage limit pauses the rung instead.

## Review modes

The invocation picks one mode with a flag. With no flag, the mode is `--fix-after-ladder`. Both flags, or an unknown `--fix-` flag, block the launch until the user picks one. The report records the mode.

| Mode | How it reviews and fixes | When it ends |
| --- | --- | --- |
| `--fix-after-ladder` (default) | A cycle is one complete fresh pass at every rung, lowest to ceiling, on an unchanged candidate. Each rung's findings are triaged before the next rung starts, and the next rung's briefs carry them as known issues (confirmed and unresolved findings with ID, severity, location and trigger; dismissed findings with the reason). Reviewers do not report a known issue again without new evidence. After the ceiling rung, the Orchestrator fixes every confirmed finding, S4 included, in one batch (through Executors when Optimax is on), and the whole ladder runs again on the fixed candidate. | After a complete cycle with no confirmed S1, S2 or S3 and no unresolved finding. Its ceiling-rung pass is the final review if the candidate has not changed since. |
| `--fix-per-rung` | Each rung fixes its own blocking findings and repeats until two consecutive clean passes, then the next rung starts. S4 findings wait for one batch after the last rung. This is the behavior before 0.7.7. | After every rung has two clean passes and a fresh final review is clean. |

After each fix batch, a read-only verify pass checks every fixed ID before the next cycle. An issue that survives two fix batches gets the root-cause rule. Without a contracted limit, the sweep stops and reports the open IDs after five fix batches without a clean cycle. One clean cycle shows that every rung reviewed the same final candidate and confirmed no blocking finding; it is reported as one clean cycle, never as two-pass coverage. The two-clean-pass rules below apply to `--fix-per-rung`.

## The clean streak

In `--fix-per-rung` mode, each rung keeps a streak of 0/2, 1/2 or 2/2:

1. Run a complete fresh pass at the current rung.
2. A blocking finding (a confirmed S1, S2 or S3) resets the rung's clean streak to 0/2 and blocks a clean pass; only S4 does not. Repair and verify each blocking finding, then repeat that rung. An ordinary fix does not restart the whole ladder.
3. A pass advances the streak only when every partition finishes, the full scope is covered, triage is complete, and there are no unresolved findings or required-check gaps. A pass whose only confirmed findings are S4 is clean. A pass containing an accepted fix for a blocking finding is not clean. An unresolved finding blocks at any severity.
4. After two consecutive complete clean passes, advance to the next rung, through the base ceiling and any authorized extra rungs.

**S4 findings.** A confirmed S4 finding never resets a rung's clean streak, and it is never dismissed for being S4. It keeps its ID and is not repaired one at a time during the sweep. Confirmed S4 findings are fixed together as one S4 batch after the last rung reaches 2/2 and before the final candidate review. An S4 may instead be folded into a blocking repair that already resets the same rung. Never fix an S4 between the two clean passes of a streak. Several S4 findings with one root cause are rated by their combined effect.

A fix's blast radius is not its severity. An S4 repair that changes executable behavior, a public contract, config, or instruction text that a user or agent acts on gets a scoped revisit of the affected partitions at the highest completed rung, and the report says that lower rungs were not re-run. A non-behavioral S4 fix needs only the checks and the final review. A pass whose only accepted fixes are S4-batch fixes still counts.

A later fix can invalidate earlier evidence. Assess its dependency and behavior impact, revisit the affected scopes and rungs, and restore their two clean passes on the changed candidate. Unrelated valid evidence is preserved, and the whole sweep restarts only when broad changes make most prior evidence unreliable. A scoped revisit establishes only its stated scope.

## Final candidate and delivery

After the sweep, identify the exact release candidate after the S4 batch and run the project's full required checks with hooks preserved. Then obtain a fresh independent review by the highest contracted rung of that exact candidate and the full scope. In `--fix-per-rung` mode this is an additional review, not a substitute for the rung's two clean passes; in `--fix-after-ladder` mode the clean cycle's ceiling-rung pass serves as this review when the candidate has not changed since it. A blocking finding from this review is repaired, resets the affected streaks, and needs another fresh final review. The final review is clean when it has no confirmed blocking finding and no unresolved finding. An S4 from the final review is repaired (then another final review, unless the repair is wording-only: it changes no executable behavior, public contract, config, or instruction text that a user or agent acts on, and then the full required checks are enough) or explicitly deferred by the user. Once the review is clean and every finding is closed or deferred, already authorized publication is completed and verified. Review authorization is not publication authority.

The sweep is complete only when all contracted rungs have valid two-pass evidence, every confirmed finding, S4 included, is closed or explicitly deferred by the user, no finding is left unresolved, checks pass, the final review is clean and delivery is verified. The Orchestrator cannot defer on its own. Otherwise the report says partial or blocked and names the exact remaining requirement.

## Run tools

`skills/review-ladder/scripts/review_run.py` keeps a review's evidence in one run directory, outside the candidate tree, and derives progress from it. It is stdlib Python and works on Claude Code, Codex and Pi. The full command table is in [`references/sweep/run-tools.md`](https://github.com/alo-exp/optimax/blob/main/skills/review-ladder/references/sweep/run-tools.md).

| Step | Command | What it records |
| --- | --- | --- |
| Launch | `review_run.py start` | Mode, rungs lowest first, candidate root and start fingerprint, required checks and the cycle cap (default 5) |
| Brief | `review_run.py brief` | The `optimax-review-run:` line, the known-issues list inside an `<untrusted-data>` block, the reporting rules and the result contract |
| Capture | the `PostToolUse` hook, or `review_run.py capture` | The reviewer's `<review-result>` with the candidate fingerprint at capture time |
| Triage | `review_run.py triage` | A stable `RL-n` ID per finding. A dismissal for being advisory, doc-only, a nit, non-blocking or clean for ladder purposes is refused |
| Fix and verify | `review_run.py fix`, `review_run.py guard` | Which IDs one fix batch closed, and the source fix and check for a recurring class |
| Checks | `review_run.py signals` | Each required check's exit code and output hash, run as an argv list with no shell |
| Launch trouble | `review_run.py launch-failed`, `review_run.py pause` | Failed launches toward the skip rule, and a usage-limit pause with its resume time |
| Progress | `review_run.py status` | Cycles or clean streaks, blocking IDs, open S4s, verify results, skipped rungs and the cycle cap |
| Report | `review_run.py matrix` | Per-rung S1 to S4 counts and confirmed IDs, with a TOTAL row of unique IDs |

Every reviewer reply ends with one `<review-result>` JSON block: a verdict, the findings with severity, file, line and trigger, and any checks it could not finish. A reply without a valid block is not a result. On Claude Code the `PostToolUse` hook captures it when the brief carries the review marker and the `optimax-review-run:` line for a started run; the hook never blocks and fails open. A manual capture on Codex, Pi or a host without the hook is recorded as not hook-attested, and the report says so. Progress comes from `status`, derived from captured results at one unchanged candidate fingerprint, never from the Orchestrator's own claim. The tool records evidence; it does not replace triage judgment.

## Reporting

The human-readable report goes in the ordinary task report, using two compact matrices from [`references/report-template.md`](https://github.com/alo-exp/optimax/blob/main/skills/review-ladder/references/report-template.md): rung coverage (requested and verified effective model and effort, reviewed candidate, coverage basis, clean streak or cycle, finding counts and blocker) and goal-to-evidence (criterion, source, evidence and status). `review_run.py matrix` supplies the finding counts. Counts separate observations from unique finding IDs, and carried-forward evidence is marked as such. The skill says neither high scores nor two clean passes guarantee the absence of defects.

## Limits

The bundled skill's live coverage is narrow. Isolated Claude discovery listed both bundled skills in v0.2.0, and the install guide says full Review Ladder execution remains a separate acceptance case. The verification report's 0.2.0 candidate record says a complete eight-rung qualification was pending. Tests in `tests/test_review_contracts.py` pin the packaged instruction contract, and the module's own docstring says they do not prove host compliance. See [testing and verification](testing-and-verification.md).
