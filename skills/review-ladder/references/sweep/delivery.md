# Final candidate, delivery and evidence

## Final candidate and delivery

After the sweep and repairs:

1. Identify the exact release candidate after the S4 batch, and run the project's full required checks, preserving hooks and safeguards. Reuse earlier evidence only where candidate, dependencies, configuration, and scope still match.
2. Obtain a fresh independent review by the highest contracted rung against that exact candidate and the full authorized scope. In `--fix-per-rung` mode this is an additional final review, not a substitute for the rung's two clean passes. In `--fix-after-ladder` mode, the clean cycle's ceiling-rung pass serves as this review only under the rule in [modes](modes.md#the---fix-after-ladder-cycle).
3. Triage any new findings. A blocking finding is repaired with the same requirements, resets affected clean streaks, redoes invalidated coverage and final checks, and needs another fresh final review. The final review is clean when it has no confirmed blocking finding and no unresolved finding. An S4 from the final review is repaired (then another final review, unless the repair is wording-only: it changes no executable behavior, public contract, config, or instruction text that a user or agent acts on, and then the full required checks are enough) or explicitly deferred by the user.
4. Complete already authorized publication or delivery through the normal workflow, and verify the delivered revision where applicable. Do not infer new publication authority from review authorization.

Every confirmed finding, S4 included, is closed or explicitly deferred by the user before the sweep is complete. The Orchestrator cannot defer on its own.

Report complete only when all contracted rungs have valid two-pass evidence (`--fix-per-rung`) or a complete clean cycle that covers every contracted rung (`--fix-after-ladder`), every confirmed finding, S4 included, is closed or explicitly deferred by the user, no finding is left unresolved, required checks pass, the final review is clean, and requested delivery is verified. Otherwise report partial or blocked with the exact remaining requirement. Distinguish local tests, static checks, live host acceptance, deployment, and delivered behavior. Never generalize one host's verification to another; disclose untested Windows or Claude/native paths when relevant.

## Evidence and updates

Use the host's governing canonical assessment ledger only for eligible matching adaptive runs, and use the ordinary durable review report for the fixed-review path above. Do not create a parallel score CSV, assessment sidecar, hidden tracking store, or self-score. Separate fixed review progression from adaptive performance learning. Preserve requested-versus-observed settings and exclude unverifiable or opaque runs from learned scores. Respect disabled-policy state.

Keep necessary review evidence in the ordinary task report or existing project artifacts, with minimal non-sensitive details. Finish with compact rung-coverage and goal-to-evidence matrices; use [the report template](../report-template.md) when preparing them. These are report sections, not another state or scoring store. Count reported observations separately from unique finding IDs; state denominators and exclusions, and deduplicate recurring IDs in totals. Mark candidate-specific fresh coverage, scoped revisits, and carried-forward evidence explicitly. Include:

- Scope/acceptance contract, ordered requested and executable rungs, capabilities and blockers.
- Each run's actual assignment ID, requested pair and verified effective model/effort or receipt gap, candidate, partition coverage, findings and independent disposition.
- Repair, test commands and observed outcomes; invalidated/revisited coverage; clean streak per rung.
- Required-check results, final independent review, publication/delivery revision, and limitations.

Give concise updates after meaningful passes and repairs: severity, finder assignment and requested model/effort, verified effective model/effort or receipt gap, accepted fix, observed tests, current clean streak, and next bounded step. Do not expose credentials, private paths, account identifiers, or unrelated source in public reports. Scores are independently assigned under the governing policy; neither high scores nor two clean passes guarantee absence of defects.
