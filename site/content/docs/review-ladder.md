---
title: Review Ladder
summary: The fixed review and repair sweep bundled with Optimax, covering its contract, the two-clean-pass state machine, the final candidate review and how it relates to adaptive routing.
order: 25
group: Concepts
keywords: [review ladder, code review, repair, two clean passes, clean streak, final candidate review, fixed rung, report-only, rung coverage]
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

A report-only reviewer still needs a marker so the dispatch guard allows it in a session where Optimax is on. On Claude Code, the brief carries the single line `optimax-run: unscored (review)`. On Codex, the task name is `ox_unscored_review`, optionally with a `_label` suffix. The marker is an escape for a helper outside adaptive scoring: it is not a controller run ID, it has no epoch, and it records no assessment.

The controller's legacy `launch` row is only a reservation. Host confirmation, failure and cancellation are reported separately and are never invented as ledger events. See the [fixed-review contract](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/calculator.md#fixed-review-and-dispatch-limits).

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

After two unsuccessful repair cycles on the same issue, diagnose the root-cause class, revise the approach and check the authorized scope for other live instances of that class.

## The clean streak

Each rung keeps a streak of 0/2, 1/2 or 2/2:

1. Run a complete fresh pass at the current rung.
2. If any finding is confirmed, repair and verify it, reset that rung's streak to 0/2 and repeat the rung. An ordinary fix does not restart the whole ladder.
3. A pass advances the streak only when every partition finishes, the full scope is covered, triage is complete and no confirmed issue, unresolved finding or required-check gap remains. A pass containing an accepted fix is not clean.
4. After two consecutive complete clean passes, advance to the next rung, through the base ceiling and any authorized extra rungs.

A later fix can invalidate earlier evidence. Assess its dependency and behavior impact, revisit the affected scopes and rungs, and restore their two clean passes on the changed candidate. Unrelated valid evidence is preserved, and the whole sweep restarts only when broad changes make most prior evidence unreliable. A scoped revisit establishes only its stated scope.

## Final candidate and delivery

After the sweep, identify the exact release candidate and run the project's full required checks with hooks preserved. Then obtain a fresh independent review by the highest contracted rung of that exact candidate and the full scope. This is an additional review, not a substitute for the rung's two clean passes. Any new finding repeats repair, affected coverage, checks and a new final review. Completion needs a clean final review of an unchanged candidate, and already authorized publication is then completed and verified. Review authorization is not publication authority.

The sweep is complete only when all contracted rungs have valid two-pass evidence, findings are closed, checks pass, the final review is clean and delivery is verified. Otherwise the report says partial or blocked and names the exact remaining requirement.

## Reporting

There is no new state store. Review evidence goes in the ordinary task report, using two compact matrices from [`references/report-template.md`](https://github.com/alo-exp/optimax/blob/main/skills/review-ladder/references/report-template.md): rung coverage (requested and verified effective model and effort, reviewed candidate, coverage basis, clean streak, finding counts and blocker) and goal-to-evidence (criterion, source, evidence and status). Counts separate observations from unique finding IDs, and carried-forward evidence is marked as such. The skill says neither high scores nor two clean passes guarantee the absence of defects.

## Limits

The bundled skill's live coverage is narrow. Isolated Claude discovery listed both bundled skills in v0.2.0, and the install guide says full Review Ladder execution remains a separate acceptance case. The verification report's 0.2.0 candidate record says a complete eight-rung qualification was pending. Tests in `tests/test_review_contracts.py` pin the packaged instruction contract, and the module's own docstring says they do not prove host compliance. See [testing and verification](testing-and-verification.md).
