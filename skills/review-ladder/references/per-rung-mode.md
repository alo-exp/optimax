# Per-rung mode

Per-rung mode is the opt-in review flow that runs only when the user names it ("per-rung mode" or "two clean passes per rung"). Round mode, in [SKILL.md](../SKILL.md), is the default. Everything in SKILL.md still applies in per-rung mode: the contract, partition and launch rules, context stack, triage scale, repair and TDD rules, and evidence rules. This file replaces only the progression, the final candidate and delivery steps, and the rung-coverage parts of the report. In round-mode terms, run each rung as a pass, repair between passes as described here, and use the clean-streak report columns below in place of the per-round severity table in [the report template](report-template.md).

## Partition and briefs

Partition by real boundaries or complementary defect classes; include cross-boundary integration coverage. Every complete pass must cover the entire contracted scope. Use fresh reviewer invocations for every pass.

Carry prior finding IDs, dispositions, triggers, reviewed candidates, and resolution evidence into later briefs for deduplication. Require a fresh full-scope inspection and verification of claimed fixes and prior-fix regressions; previous dispositions never exempt an area from review.

Keep the candidate unchanged while a pass runs. If concurrent changes affect it, identify the reviewed snapshot and invalidate affected coverage; do not combine findings from different revisions into one complete clean pass. A missing partition, truncated response, failed launch, or unfinished check leaves the pass incomplete.

## Blocking findings

A blocking finding (a confirmed S1, S2 or S3) stops a pass from being clean until it is repaired. The Orchestrator cannot lower an S1-S3 finding to S4 alone: that needs a written reason plus agreement from the user or a fresh independent reviewer at the same or higher rung. Record the downgrade reason. Confirmed S4 findings keep their IDs for the S4 batch below.

## Two-clean-pass progression

Maintain a clean streak of 0/2, 1/2, or 2/2 for each rung and its covered scope:

1. Run a complete fresh pass at the current rung.
2. A blocking finding (a confirmed S1, S2 or S3) resets the rung's clean streak to 0/2 and blocks a clean pass; only S4 does not. Repair and verify each blocking finding, then repeat that rung. Continue at the current rung; an ordinary fix does not restart the entire ladder.
3. A pass advances the streak only when every partition finishes, the full scope is covered, triage is complete, and there are no unresolved findings or required-check gaps. A pass whose only confirmed findings are S4 is clean. A pass containing an accepted fix for a blocking finding is not clean. An unresolved finding blocks at any severity.
4. After two consecutive complete clean passes, advance to the next rung. Repeat through the base ceiling and any authorized extra rungs.

**S4 findings.** A confirmed S4 finding never resets a rung's clean streak, and it is never dismissed for being S4. It keeps its ID and is not repaired one at a time during the sweep. Confirmed S4 findings are fixed together as one S4 batch after the last rung reaches 2/2 and before the final candidate review. An S4 may instead be folded into a blocking repair that already resets the same rung. Never fix an S4 between the two clean passes of a streak.

A fix's blast radius is not its severity. An S4 repair that changes executable behavior, a public contract, config, or instruction text that a user or agent acts on gets a scoped revisit of the affected partitions at the highest completed rung, and the report says that lower rungs were not re-run. That scoped revisit suffices only when the repair does not invalidate earlier evidence; when it does invalidate earlier evidence, the invalidation rule below takes precedence: revisit the affected earlier scopes and rungs and restore their two clean passes on the changed candidate before accepting that coverage. Say lower rungs were not re-run only for unaffected scopes. A non-behavioral S4 fix needs only the checks and the final review. A pass whose only accepted fixes are S4-batch fixes still counts.

A later fix can invalidate earlier evidence. Assess its dependency and behavior impact explicitly: revisit affected earlier scopes/rungs and restore their two clean passes on the changed candidate before accepting that coverage. This restoration takes precedence over a highest-rung scoped revisit for a behavioral S4 repair; the scoped revisit suffices only for evidence the repair does not invalidate. Preserve unrelated valid evidence. Restart the whole sweep only when broad changes make most prior evidence unreliable; explain that decision.

Report candidate identities honestly. Earlier clean passes on an earlier revision do not prove every rung reviewed final source. A scoped revisit establishes only its stated scope; it does not become a fresh full-rung pass by implication.

## Final candidate and delivery

After the sweep and repairs:

1. Identify the exact release candidate after the S4 batch, and run the project's full required checks, preserving hooks and safeguards. Reuse earlier evidence only where candidate, dependencies, configuration, and scope still match.
2. Obtain a fresh independent review by the highest contracted rung against that exact candidate and the full authorized scope. This is an additional final review, not a substitute for the rung's two clean passes.
3. Triage any new findings. A blocking finding is repaired with the same requirements, resets affected clean streaks, redoes invalidated coverage and final checks, and needs another fresh final review. The final review is clean when it has no confirmed blocking finding and no unresolved finding. An S4 from the final review is repaired (then another final review, unless the repair is wording-only: it changes no executable behavior, public contract, config, or instruction text that a user or agent acts on, and then the full required checks are enough) or explicitly deferred by the user.
4. Complete already authorized publication or delivery through the normal workflow, and verify the delivered revision where applicable. Do not infer new publication authority from review authorization.

Every confirmed finding, S4 included, is closed or explicitly deferred by the user before the sweep is complete. The Orchestrator cannot defer on its own.

Report complete only when all contracted rungs have valid two-pass evidence, every confirmed finding, S4 included, is closed or explicitly deferred by the user, no finding is left unresolved, required checks pass, the final review is clean, and requested delivery is verified. Otherwise report partial or blocked with the exact remaining requirement. Distinguish local tests, static checks, live host acceptance, deployment, and delivered behavior. Never generalize one host's verification to another; disclose untested Windows or Claude/native paths when relevant.

## Per-rung report

In the report, use the rung-coverage table below instead of the per-round severity table. Record per pass the stack line used, the graph build command and the candidate revision it indexed, as in the report template.

| Rung: requested / verified effective model and effort | Reviewed candidate | Covered scope and coverage basis | Clean streak | Observations / unique confirmed IDs (blocking / S4) / closed / deferred | Blocker |
| --- | --- | --- | --- | --- | --- |
| Actual assignment ID; requested pair; effective pair or unavailable | Exact revision | Fresh full pass, scoped revisit, or carried-forward evidence; requested-only or verified-effective coverage; cite source revision and validity reason | 0/2, 1/2, or 2/2 for stated scope and attribution contract | Counts with stated per-row denominator | None or exact gap |

Clean streak column: a blocking finding (a confirmed S1, S2 or S3) resets the clean streak to 0/2 and blocks a clean pass; only S4 does not. Confirmed S4 IDs are counted in the observation totals and marked closed by the S4 batch or deferred by the user. For each finding, record the finder's severity and the triage severity, and the downgrade reason when triage lowers it.

The evidence list in SKILL.md carries a clean streak per rung, and each update carries the current clean streak with the severity, finder, accepted fix, observed tests and next bounded step. Identify the extra fresh highest-rung final review and its exact unchanged candidate.
