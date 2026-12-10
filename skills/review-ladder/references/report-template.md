# Final review report sections

Put these sections in the ordinary task report or existing project artifact; do not create a second assessment ledger or mandatory state file. Adapt columns to the evidence while preserving the distinctions below.

Record the mode (`--fix-after-ladder` or `--fix-per-rung`) and any recorded mode change. State the authorized scope, requirement sources, accepted decisions, goals/non-goals, final candidate and delivered revision. Record which [fixed-review branch](../../optimax/references/calculator/contract-and-limits.md#fixed-review-and-dispatch-limits) applies: policy enabled with a valid matching pre-dispatch adaptive reservation follows existing adaptive eligibility rules; an unmatched review, or one run when the policy is off, is report-only, with no adaptive assessment even with a later receipt. Preserve existing history and host controls. Declare denominators: contracted rungs, covered scope/partitions, acceptance criteria, and any exclusions. Report incomplete and blocked items explicitly.

## Rung coverage

Record per pass the stack line used (`optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off`, or the `unavailable` form), the graph build command on the frozen copy and the candidate revision it indexed. The guard checks the brief, not each tool call, so a reviewer's actual tool use is reported only as far as the report can show it.

| Rung: requested / verified effective model and effort | Reviewed candidate | Covered scope and coverage basis | Clean streak | Observations / unique confirmed IDs (blocking / S4) / closed / deferred | Blocker |
| --- | --- | --- | --- | --- | --- |
| Actual assignment ID; requested pair; effective pair or unavailable | Exact revision | Fresh full pass, scoped revisit, or carried-forward evidence; requested-only or verified-effective coverage; cite source revision and validity reason | 0/2, 1/2, or 2/2 for stated scope and attribution contract | Counts with stated per-row denominator | None or exact gap |

Clean streak column: a blocking finding (a confirmed S1, S2 or S3) resets the clean streak to 0/2 and blocks a clean pass; only S4 does not. Confirmed S4 IDs are counted in the observation totals and marked closed by the S4 batch or deferred by the user. For each finding, record the finder's severity and the triage severity, and the downgrade reason when triage lowers it.

Use separate rows where candidate or scope differs. Include the pass, actual host assignment ID (or explicitly no returned assignment ID), requested settings and dispatch outcome: confirmed dispatch, failure, uncertainty, or cancellation as actually observed. Separate controller reservation from host dispatch. Report-only rows have no controller run ID and no invented epoch; include genuine reservation/run/epoch only for the matching adaptive branch. Unsupported fixed rungs remain blocked, without upward substitution. An affected-scope revisit does not imply a fresh full-scope review, and retained evidence is not a new run. Give requested settings separately from observed settings; missing effective receipts alone do not block permitted requested-rung dispatch or establish verified-effective coverage. If the contract explicitly requires verified-effective rungs, mark that obligation pending until actual receipts establish it. Exclude requested-only results from model-specific learning. Include the visible execution checkpoint, actual host-returned owner/assignment ID or concrete blocker/permitted exception, and any late-correction deviation with preserved work and remaining delegated scope. Identify the extra fresh highest-rung final review and its exact unchanged candidate.

An observation is a report of a possible issue; several observations can map to one stable finding ID. State the statuses included in each count. Overall unique counts use the union of IDs, not the sum of overlapping rung counts. Preserve duplicate observations and finder attribution without counting them as new defects. Link unresolved IDs to their triggers, evidence, dispositions, accepted repairs, and test results in the existing report.

## Cycles (`--fix-after-ladder`)

| Cycle | Reviewed candidate | Per rung: new / known IDs | Fix batch: IDs fixed / commit | Blocking IDs open after the cycle |
| --- | --- | --- | --- | --- |
| 1, 2, ... | Exact revision, unchanged across the cycle's rungs | One entry per rung in ladder order, with incomplete rung passes marked | Confirmed IDs the batch closed, S4 included, and the candidate it produced | Confirmed S1-S3 or unresolved IDs; none means a clean cycle |

In this mode the clean streak column of the rung table is not used: each rung row is one pass of one cycle. Name the clean cycle, and say whether its ceiling-rung pass served as the final review or a fresh final review ran.

## Goal and acceptance evidence

| Goal / acceptance criterion | Requirement source and accepted decision | Candidate / evidence and observed result | Status / remaining gap |
| --- | --- | --- | --- |
| Stable goal or criterion identifier | Authoritative source | Test command and observed outcome, artifact or live result; exact revision | Met, unmet, unverified, or explicitly excluded |

Map every contracted goal and acceptance criterion to evidence; report verified/contracted totals and explicit exclusions. Include the required integrated checks, final independent review, and authorized delivery verification. Distinguish written tests from observed runs, local checks from deployment/live acceptance, and host-specific verification from untested platforms. Close with remaining defects, blockers, limitations, and the next necessary action when incomplete.
