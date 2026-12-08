# Fixed review, decision and reporting

## Fixed review eligibility

Follow [the two-branch contract](../calculator/contract-and-limits.md#fixed-review-and-dispatch-limits). With policy enabled, a valid matching pre-dispatch adaptive reservation for the actual review follows all existing eligibility rules, including authentic matching effective settings, independent acceptance, distinct execution ID, and valid session generation/lineage/epoch. A coincident user-directed rung does not itself exclude that run. Without a valid matching reservation, or when the policy is off, an otherwise authorized fixed review uses supported host dispatch and the ordinary durable report-only path: no adaptive assessment even with a later receipt, no invented controller run ID or epoch, no mismatched reservation, and no alteration of adaptive history. Unsupported fixed rungs block: no upward substitution. The ledger's legacy `launch` event is a reservation; host confirmation/failure/cancellation remain actual report evidence, never invented ledger events. Preserve all existing host controls and authorization.

## Deterministic decision

1. Identify the current track and its initial floor. Discover available model/effort pairs without changing session settings.
2. For adaptive selection only, if the current rung is unavailable, select the nearest supported higher rung, start a fresh epoch, and report a capability fallback. If none exists, report the blocker. Never lower a floor to bypass access limits.
3. Filter assessments to the exact track and current epoch. Exclude unverified or unattributed results. Sort by assessment timestamp in UTC; use original CSV append order for ties, and take the newest five.
4. With fewer than five, retain the current rung. With five and average ≤4.5, move to the nearest available higher rung. With five perfect scores, move to the nearest available lower rung at or above the floor. Otherwise retain the rung. At a bound, retain it and report the bound.
5. Start a fresh epoch on a rung change, a changed exact model version, a capability fallback, a changed role-policy lineage, or explicitly unrecoverable attribution. A context change that retains the rung preserves the epoch and window. If a full window retains the current rung, the next eligible assessment rolls that window forward. Other tracks never affect it. The v4 to v5 migration of a retired Claude track is a changed role-policy lineage: it starts a fresh epoch with reason `policy_migrated`, and it is never a promotion.

With five integer scores, the largest average triggering promotion is 4.4; 4.6 and 4.8 retain the rung, and 5.0 triggers a downward move when permitted. There is no attainable 4.5 average in a five-integer window. The policy retains the source threshold exactly.

Availability changes apply prospectively. They must not rewrite past transitions. Recheck skipped rungs on a new session or after a known capability change; do not silently descend into a newly available rung without the required performance evidence or explicit user policy revision. A model-version change invalidates that version's old performance window, even at the same logical rung.

## Reporting and bounds

Before launch, identify the actual role, requested model/effort, and selection basis. After dispatch, identify the actual assignment and run, and report the verified effective model/effort when available or an explicit unknown or receipt gap. After independent assessment, give a concise result, verified evidence, material deficits, unverified items, rework status, and ladder decision, following any required project micro-report format. Keep verbose arithmetic out of ordinary progress updates unless required or requested. The source's silence rule cannot suppress required reporting.

After two unsuccessful repair cycles for one issue, stop repeating the approach and diagnose inputs, decomposition, assumptions, or verification. There is no automatic permission to skip five-run evidence because one result failed. Consult the current Advisor when complexity or Orchestrator difficulty requires it. At the ladder ceiling, change the approach and report unresolved limitations; never lower acceptance criteria or create endless advisory/rework chains.
