# Backlog

Items found in review that are out of scope for the change that found them.
Each has a severity (S1 worst, S4 least) and where it came from.

## pirun (PR 65 review ladder)

Round 5 counts: 6 S3 and 16 S4 found, no S1 or S2. The items below were deferred; the rest are fixed in PR 65 itself.

- em0b/F-P1-3 (S4): mutant-gate.sh builds its patch list from "$*" instead of "$@". Fails closed today (a bad list
  aborts the gate), so it is hardening only.
- elb/F-P1-2 (S4): testlib procalive marker check on macOS is weaker than on Linux. The child-process checks still
  guard the same cases.
- exhb/F-P1-4 (S4): an empty or garbage slot pid file is not reported bad by _clean_owns_bad. The slot reclaims itself
  on the next reap.
- Residual (S4, from round 5 fixes): case cleanup reaps only recorded pids; a guard that fails a case when any process
  still names $C would catch strays.
- Round 2 nits: usage() reads QUEUED before it is reset; piheavy's 10# with "-03" depends on the bash version (the
  -ge 1 guard resets it).
- Harness (S4): t_testlib_park_parent_dies and the ps leg of t_testlib_park_self_cmd need a working /bin/ps.
  In a sandbox where /bin/ps is not permitted, parent_dies fails and the ps leg reports a skip. It passes on a
  normal macOS shell.

## Round 6/7 deferred items (r8-5)

Round 6/7 items deferred from the ladder reviews. Each is a test-strength or
hardening gap with shipped behaviour correct today; none blocks PR 65.

- r7 em0b/F-P1-1 (S3): t_heavy_cmds_list c2glob pins only that a '*' phrase is
  literal in a cwd holding files; a pure-glob mutant is killed only
  incidentally by the word-splitting checks. Safe to defer: the shipped
  glob mutant is killed, and phrase splitting is pinned.
- r7 elb/F-P1-3 (S3): no t_heavy_cmds_list case passes a newline-separated
  PIHEAVYCMDS list, so a mutant collapsing newlines to spaces survives
  there. Safe to defer: comma separation and the doc pin cover the rule
  today; shipped code splits on both.
- r7 emdb/F-P1-2 (S3): piheavy pidless-young-slot keeping is untested (only
  the old-slot reclaim row exists for piheavy; pirun has both rows). Safe
  to defer: shipped reap() gates on dir age, and pirun's copy is pinned.
- r7 emdb/F-P1-3 (S3): piheavy reap under a held .reap guard is untested
  (pirun's copy is killed-tested). Safe to defer: both copies guard and
  re-read the same way today.
- r7 emdb/F-P1-6 (S4): only TERM is exercised during the heavy slot wait;
  INT/HUP promptness there relies on the shared sleep-and-wait shape. Safe
  to defer: the TERM case pins the mechanism for all three traps.
- r7 emdb/F-P1-7 (S4): no case sets PIHEAVYWAIT=0, so a mutant mapping 0 to
  the 600 s default survives. Safe to defer: shipped code exits 75 at once
  with 0 (replayed), and the bad-value case pins the fallback.
- r7 ehib/F-P1-1 (S4): test-mutants.sh section E sends only TERM to the gate;
  INT/HUP gate-trap rows are untested. Safe to defer: shipped gate traps
  all three the same way; test gap only.
- r7 emxb/F-P1-1 (S4): test-mutants.sh has no timeout-plus-FAIL multi-killer
  precedence case for the gate. Safe to defer: shipped TIMEOUT precedence
  is documented; only the combination row is unpinned.
- r7 emxb/F-P1-2 (S4): guard cases cover only PISTATE under $HOME and the
  positive case; empty/outside-$C rows for the other vars are untested.
  Safe to defer: shipped guard checks all four vars the same way.
- r7 emxb/F-P1-4 (S4): behavioural zero rows exist only for some env vars;
  the used-as-given (0) group has doc pins but no zero-value runs. Safe to
  defer: shipped below-1 handling is per-var and pinned for the clamped
  group; doc table states the rest.
- r6 em0b/F-P1-3 (S3): mutant-gate verdict priority puts TIMEOUT ahead of a
  genuine FAIL kill across killers, so a killed mutant can report as bad.
  Safe to defer: fails closed (gate goes red); no mutant passes silently.
- r6 ela/F-P1-3 (S3): heavy wait overshoots PIHEAVYWAIT by up to one poll
  step (WAITED re-checked only on the next pass). Safe to defer: the bound
  still fires and exits 75; only the timing is coarse by one step.
- r6 elb/F-P1-3 (S3): t_doc_resume_only_when_retried_or_held greps are
  tightened to the resume paragraph/header lines but the row is a doc-grep
  strength gap only. Safe to defer: the behavioural resume cases pin the
  rule itself.
- r6 emda/F-P1-4 (S3): pirun reap re-read-then-rm is not atomic against a
  non-honouring peer (pislot.sh); the residual window is undocumented.
  Safe to defer: honouring peers are guarded; only a non-honouring peer
  can race, and slots reclaim by age thereafter.
- r6 emdb/F-P1-2 (S4): t_doc_past_reset_holds_one fallback greps make the
  holds-1 duration weakly pinned. Safe to defer: shipped hold code sets 1 s
  for a past reset; doc text is correct today.
- r6 ehib/F-P1-1 (S4): t_doc_signals_trapped equality loop only collects
  the pinned signals plus USR3, so an invented signal word on the trapped
  line is never compared. Safe to defer: the pinned-set rows still fail
  on any missing/extra known signal; only a novel word escapes.
- r6 exhb/F-P1-3 (S4): the PIHARDCAP=2 check greps all of test-pirun.sh,
  not line 8, so it passes via later lines if line 8 drifts. Safe to defer:
  line 8 value is correct today and later uses keep the suite coherent.
- r6 emxb/F-P1-2 (S4): no behavioural case sends a non-TERM/INT/HUP signal
  to the shim; other-signal default action is doc-pinned only. Safe to
  defer: shipped shim traps only TERM/INT/HUP, so others take defaults.
