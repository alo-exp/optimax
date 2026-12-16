# Final review report sections

Put these sections in the ordinary task report or existing project artifact; do not create a second assessment ledger or mandatory state file. Adapt columns to the evidence while preserving the distinctions below.

State the authorized scope, requirement sources, accepted decisions, goals/non-goals, final candidate and delivered revision. Record which [fixed-review branch](../../optimax/references/calculator.md#fixed-review-and-dispatch-limits) applies: policy enabled with a valid matching pre-dispatch adaptive reservation follows existing adaptive eligibility rules; an unmatched review, or one run when the policy is off, is report-only, with no adaptive assessment even with a later receipt. Preserve existing history and host controls. Declare denominators: contracted rungs, covered scope/partitions, acceptance criteria, and any exclusions. Report incomplete and blocked items explicitly.

## Round and rung coverage

Round mode is the default. In a per-rung-mode review, use the clean-streak columns in [per-rung-mode.md](per-rung-mode.md) instead of this table.

Record per pass the stack line used (`optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off`, or the `unavailable` form), the graph build command on the frozen copy and the candidate revision it indexed. The guard checks the brief, not each tool call, so a reviewer's actual tool use is reported only as far as the report can show it.

Record the number of full-scope top rungs (n) for the review, and which rungs of each rerun were full scope and which reviewed only the changed files plus the regression check. Each cell of the five count columns gives counts by severity as S1 / S2 / S3 / S4, for example 0 / 1 / 2 / 3.

| Round | Rung: requested / verified effective model and effort | Reviewed candidate | Covered scope and coverage basis | Reported | Accepted | Rejected | Deferred | Unproven | Fixed | Blocker |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Round number | Actual assignment ID; requested pair; effective pair or unavailable | Exact revision | Full scope, or changed files plus regression check; requested-only or verified-effective coverage; cite source revision and validity reason | S1 / S2 / S3 / S4 | S1 / S2 / S3 / S4 | S1 / S2 / S3 / S4 | S1 / S2 / S3 / S4 | S1 / S2 / S3 / S4 | S1 / S2 / S3 / S4 | None or exact gap |

An unproven finding is carried to the next rung and is unresolved if it is still unproven at the top rung. For each finding, record the finder's severity and the triage severity, and the downgrade reason when triage lowers it. Out-of-scope findings are listed as deferred with their reason, and "could do later" items are listed separately.

Use separate rows where candidate or scope differs. Include the pass, actual host assignment ID (or explicitly no returned assignment ID), requested settings and dispatch outcome: confirmed dispatch, failure, uncertainty, or cancellation as actually observed. Separate controller reservation from host dispatch. Report-only rows have no controller run ID and no invented epoch; include genuine reservation/run/epoch only for the matching adaptive branch. Unsupported fixed rungs remain blocked, without upward substitution. An affected-scope revisit does not imply a fresh full-scope review, and retained evidence is not a new run. Give requested settings separately from observed settings; missing effective receipts alone do not block permitted requested-rung dispatch or establish verified-effective coverage. If the contract explicitly requires verified-effective rungs, mark that obligation pending until actual receipts establish it. Exclude requested-only results from model-specific learning. Include the visible execution checkpoint, actual host-returned owner/assignment ID or concrete blocker/permitted exception, and any late-correction deviation with preserved work and remaining delegated scope. Identify the last round's top-rung review and its exact unchanged final candidate.

An observation is a report of a possible issue; several observations can map to one stable finding ID. State the statuses included in each count. Overall unique counts use the union of IDs, not the sum of overlapping rung counts. Preserve duplicate observations and finder attribution without counting them as new defects. Link unresolved IDs to their triggers, evidence, dispositions, accepted repairs, and test results in the existing report.

## Goal and acceptance evidence

| Goal / acceptance criterion | Requirement source and accepted decision | Candidate / evidence and observed result | Status / remaining gap |
| --- | --- | --- | --- |
| Stable goal or criterion identifier | Authoritative source | Test command and observed outcome, artifact or live result; exact revision | Met, unmet, unverified, or explicitly excluded |

Map every contracted goal and acceptance criterion to evidence; report verified/contracted totals and explicit exclusions. Include the required integrated checks, final independent review, and authorized delivery verification. Distinguish written tests from observed runs, local checks from deployment/live acceptance, and host-specific verification from untested platforms. Close with remaining defects, blockers, limitations, and the next necessary action when incomplete.
