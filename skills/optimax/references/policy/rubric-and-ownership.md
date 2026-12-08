# Rubric, ownership and Advisor context

## Assessment rubric

The Orchestrator owns every score. Assess the assignment's acceptance criteria and actual evidence, including correctness, completeness, verification, maintainability, and presentation where relevant.

| Score | Meaning |
| --- | --- |
| 0 | Unusable result |
| 1 | Major failure |
| 2 | Substantial deficiencies requiring rework |
| 3 | Useful result with material gaps or incomplete verification |
| 4 | Strong result with minor deficits |
| 5 | Fully verified and complete within the assigned scope |

Score the delivered bounded assignment, not how much the Orchestrator later repaired it. Preserve independently established failed outputs from eligible reserved executions as separate assessments. Dispatch failures, uncertain dispatch and cancellations without qualifying execution/output evidence stay in the ordinary report, without invented assessments. An independently established eligible execution failure can receive a low score; lack of evidence is provisional and cannot be invented into either success or failure. Never use cost, latency, or self-confidence as a quality score. Report observed usage separately; do not invent charges.

For Advisor runs, assess the advice itself: factual grounding, constraint compliance, completeness of the decision analysis, handling of failure modes, and usefulness of its validation plan. Check feasibility against actual interfaces and source facts. If an acceptance criterion depends on a later experiment, keep that criterion and assessment provisional until checked. An attractive recommendation is not a proven result.

## Execution ownership and checkpoints

The enabled-session contract requires a bounded Executor for substantive implementation, test authoring, research, documentation, release preparation, and semantic repairs, including Low-complexity tasks, rework and work resumed after compaction. An Advisor supplies advice and cannot satisfy execution ownership. The root retains coordination, planning with required consultation, source inspection, independent source/evidence review, running existing tests for acceptance, integration coordination, and authorized publication; this is not authority to author substantive deliverables.

Before substantive execution, show an actual host assignment ID and owner or a concrete dispatch blocker/permitted exception. Reservations and planned briefs do not prove execution. Recheck at material phase transitions, resume, late correction and before acceptance. Available useful capacity calls for feasible bounded dispatch; quota, dependency and capacity limits call for queuing/replanning, not automatic root implementation. Any required direct-execution exception must come explicitly from the user for that work. Off mode leaves governing host and user restrictions intact.

Recover from late deviations without losing useful work: preserve artifacts and running assignments, disclose the root-authored work accurately, assign remaining work only, and avoid duplicate owners or retrospective fabricated records. Pure checkpoint validation checks supplied facts; enforcement depends on host invocation and accurate input. The plugin ships a read-only `SessionStart` activation hook (see session mode), a read-only `PreToolUse` dispatch guard and a read-only `Stop` hook. The guard denies a helper dispatch in an enabled session unless the brief carries a line that is exactly `optimax-run: <run_id>` or `optimax-run: unscored (<category>)` on Claude Code, or the helper's task name carries the `task_name_marker` or an unscored escape on Codex. It also denies a follow-up message from the root to a helper whose run is already assessed. The `Stop` hook blocks a stop once while prepared runs are neither assessed nor abandoned. No other interception and no universal interception is claimed.

## Advisor context and consultation

Planning and design always require a separate eligible Advisor, including Low-task plans using the Medium baseline. For other work, consult only when needed at Medium or above; routine Low execution does not require advice. Super High describes an advisory consultation context and is not a new Executor complexity tier.

Medium, High, and Super High set minimum Advisor rungs 0, 1, and 2 respectively, which under v5 are Claude Opus Medium, Fable Medium and Opus XHigh. The current performance-selected rung may be higher. Raising context enforces its floor; lowering context alone never demotes the selected Advisor. Five-run quality evidence still governs performance promotion and demotion, with demotion bounded by the consultation floor. An already eligible perfect-score window can permit a demotion once a lower context floor allows it; that is evidence-based movement, and the resulting fresh epoch prevents using the same window for another move. Bind the level and floor to each prepared run so later context changes cannot reclassify in-flight advice. One shared Advisor track per host remains isolated by actual model, effort, and epoch; advice level is provenance rather than a track partition.
