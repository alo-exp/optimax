# Two-clean-pass progression

## Two-clean-pass progression

This is the `--fix-per-rung` state machine. The default `--fix-after-ladder` mode uses the cycle in [modes](modes.md) instead.

Maintain a clean streak of 0/2, 1/2, or 2/2 for each rung and its covered scope:

1. Run a complete fresh pass at the current rung.
2. A blocking finding (a confirmed S1, S2 or S3) resets the rung's clean streak to 0/2 and blocks a clean pass; only S4 does not. Repair and verify each blocking finding, then repeat that rung. Continue at the current rung; an ordinary fix does not restart the entire ladder.
3. A pass advances the streak only when every partition finishes, the full scope is covered, triage is complete, and there are no unresolved findings or required-check gaps. A pass whose only confirmed findings are S4 is clean. A pass containing an accepted fix for a blocking finding is not clean. An unresolved finding blocks at any severity.
4. After two consecutive complete clean passes, advance to the next rung. Repeat through the base ceiling and any authorized extra rungs.

**S4 findings.** A confirmed S4 finding never resets a rung's clean streak, and it is never dismissed for being S4. It keeps its ID and is not repaired one at a time during the sweep. Confirmed S4 findings are fixed together as one S4 batch after the last rung reaches 2/2 and before the final candidate review. An S4 may instead be folded into a blocking repair that already resets the same rung. Never fix an S4 between the two clean passes of a streak.

A fix's blast radius is not its severity. An S4 repair that changes executable behavior, a public contract, config, or instruction text that a user or agent acts on gets a scoped revisit of the affected partitions at the highest completed rung, and the report says that lower rungs were not re-run. A non-behavioral S4 fix needs only the checks and the final review. A pass whose only accepted fixes are S4-batch fixes still counts.

A later fix can invalidate earlier evidence. Assess its dependency and behavior impact explicitly: revisit affected earlier scopes/rungs and restore their two clean passes on the changed candidate before accepting that coverage. Preserve unrelated valid evidence. Restart the whole sweep only when broad changes make most prior evidence unreliable; explain that decision.

Report candidate identities honestly. Earlier clean passes on an earlier revision do not prove every rung reviewed final source. A scoped revisit establishes only its stated scope; it does not become a fresh full-rung pass by implication.
