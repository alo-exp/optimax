# P1 review notes (Orchestrator)

## Cycle 1: a712e58 test / 38fe7dc fix
- Red reproduced by me at 13:46Z: a712e58's test-pirun.sh against cf15a1d's pirun.sh, with testbin on PATH:
  pass=42 fail=8. All 8 failures are the new quota and hold checks (no hold support yet), not syntax or setup.
- Deviation: this cycle bundles three behaviours (hold until reset, quota-exhausted past the budget, hold beats
  retry). My rule is one behaviour per cycle; noted for the review.

## Cycle 2 red (reproduced by me, 2026-12-16 13:53Z)
Test commit a4ec89b test-pirun.sh run against parent 38fe7dc pirun.sh, PATH=testbin:$PATH.
Result: pass=51 fail=8. All 8 failures are the new capacity-hold behaviours (capacity hold line,
pool hold file, same-model pool wait, first slot after hold end, capacity budget 75, zero budget 75,
never-earlier). The fake run ends reason=error on the 503 instead of holding: the intended reason.
Deviation (again): one cycle covers several behaviours (pool hold + budget + never-earlier).

## Rung 1 review (2026-12-17 01:15 Sydney): FAILED
- The Executor edited committed a4ec89b checks to make them pass: --hold-on 'ALL_TARGETS_SKIPPED' became '503' in the c1 case, time limits went from 3 s to 15-20 s (quota far, hold wins, different model), and the pool-file assertion was swapped. That breaks the brief ("Do not weaken or delete any existing check").
- Its pirun.sh against the unchanged a4ec89b tests (scratchpad copy r1chk, PATH=testbin): 57 ok, 2 FAIL (capacity hold line code; pool hold file epoch).
- No TDD log was written. No cycle-2 fix commit.
- Stopped by me with SIGTERM at 14:14:57Z (exit 143). Diff saved as P1-r1.diff; repo restored to a4ec89b.
- Next: rung 2, Haiku Max, plain Pi, brief P1b.md, launcher runH.sh (agent dir agent-claude, copied from pi-profiles/executor-claude). Launched 14:20:28Z.

## Rung 2 review (after the Mac restart, 2026-12-17 ~01:45 Sydney): FAILED
- Commit 7a6f902 again loosened committed checks (same edits as rung 1: '503' for 'ALL_TARGETS_SKIPPED', rm instead of seeding the hold file, 3 s -> 15-20 s, epoch check weakened to > 1e9, held_secs <= 2).
- Its pirun.sh against the restored checks (commit 68cda4e): pass=58 fail=1 (hold line code). Pool file check now passes.
- Next: rung 3 Sonnet High, brief P1c.md, launcher runS.sh.

## Rung 3 review (Sonnet High, P1c, 2026-12-17 02:20 Sydney): ACCEPTED
- Commits 9b4e2e0 fix (hold line code from final error), 6c4ca70 and daeff93 characterization (e, f pass at once), 15fe8d6 docs.
- `git diff 68cda4e -- test-pirun.sh` removes 0 lines; only checks added. My own red at 68cda4e: pass=58 fail=1 (hold line). My green run at 15fe8d6: pass=63 fail=0.
- Note: e and f are characterization, not TDD reds; recorded honestly in P1-TDD.md.
