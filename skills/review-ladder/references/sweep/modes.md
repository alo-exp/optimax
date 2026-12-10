# Review modes

## Choosing the mode

The invocation picks one mode with a flag:

- `--fix-after-ladder` (the default): the whole ladder reviews before anything is fixed, then one fix batch, and the ladder runs again.
- `--fix-per-rung`: each rung fixes its own blocking findings and needs two complete clean passes before the next rung.

With no mode flag, the mode is `--fix-after-ladder`. Both mode flags, or an unknown `--fix-` flag, block the launch until the user picks one mode. Record the mode in the contract and the report. Changing the mode mid-sweep is a contract change: record it, and treat the evidence gathered under the old mode only as far as its own rules establish it.

Both modes share the contract, partitioning, reviewer briefs and markers, the stack line, triage and the S1 to S4 scale, Executor repairs under TDD, the final candidate checks and the report. Only the order of reviewing and fixing differs.

## The `--fix-after-ladder` cycle

A cycle is one complete fresh pass at every rung, lowest to ceiling, then one fix batch. Extra rungs the user authorized for this review run after the base ceiling, inside the cycle.

1. **Review up the ladder.** Run one complete fresh pass at the lowest rung, with the usual partitions and full scope. No repair runs while a cycle is reviewing; the candidate stays unchanged from the lowest rung to the ceiling. If the candidate changes anyway, the cycle restarts from the lowest rung on the new candidate.
2. **Triage, then pass findings up.** Triage each rung's findings before the next rung starts: confirm, dismiss with a reason, or mark unresolved, and give each a stable ID, as in [triage](triage.md). The next rung's briefs carry the known-issues list: confirmed and unresolved findings with their IDs, severity, location and trigger, and dismissed findings with the reason. A reviewer does not report a known issue again unless it has new evidence: a higher severity, a wider reach, another trigger, or proof that a dismissal was wrong. It spends its turns on issues not yet on the list. A known issue still covers only what its finding states; the rung still reviews the whole scope.
3. **Fix once, after the ceiling.** After the ceiling rung, the Orchestrator fixes every confirmed finding of the cycle, S4 included, in one batch. The Orchestrator is the agent that launched the ladder, and it fixes through bounded Executors when Optimax is enabled, with the same file ownership, TDD red/green evidence and independent patch inspection as any repair. Related fixes can share one Executor; each behavior change keeps its own red/green proof. Unresolved findings are investigated before the batch closes: each one ends confirmed (and fixed) or dismissed with a reason.
4. **Verify, then repeat.** Run the project's focused checks on the fixed candidate. A fresh read-only verify pass checks each fixed ID, resolved or open with evidence, on the diff and its blast radius; an open ID goes back to the fix batch before the next cycle starts. Then the whole ladder runs again on the fixed candidate, from the lowest rung. Carry every finding ID, disposition and fix into the new cycle's briefs, so reviewers verify the fixes and look for regressions without re-reporting closed issues.
5. **Stop.** The sweep ends after a complete cycle with no confirmed blocking finding and no unresolved finding. Confirmed S4 findings of that clean cycle are fixed in one batch, then handled by the S4 rule of the [final candidate review](delivery.md#final-candidate-and-delivery). A cycle with an incomplete rung pass is incomplete, never clean: a missing partition, truncated reply, failed launch or unfinished check at any rung means that rung reruns before the cycle can count.

An issue that survives two fix batches gets the root-cause rule of [triage](triage.md): diagnose the root-cause class, revise the approach, and check the scope for other live instances. The contract's time, cost or cycle limit still applies; hitting it yields a partial result with the open IDs listed. Without a contracted cycle limit, after five fix batches without a clean cycle, stop and report the open IDs with file and line, and ask the user how to continue.

**Final review.** The clean cycle's ceiling-rung pass is the final review when the candidate has not changed since that pass and the full required checks ran on that candidate. Otherwise get a fresh final review at the highest contracted rung, as in [delivery](delivery.md). A clean final review completes the sweep under the same completion rules as `--fix-per-rung`, with complete clean cycle evidence in place of per-rung two-pass evidence.

**What a cycle proves.** One clean cycle shows that every rung reviewed the same final candidate and confirmed no blocking finding. It does not show two clean passes per rung; report it as one clean cycle, never as two-pass coverage.

## The `--fix-per-rung` mode

In `--fix-per-rung` mode, each rung's confirmed blocking findings are fixed before the rung repeats, and a rung advances only after two consecutive complete clean passes. Confirmed S4 findings wait for one S4 batch after the last rung. The full state machine is in [progression](progression.md).
