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

## Round 8/9 deferred items (r9-2)

Round 8/9 items deferred from the ladder reviews; each is a test-strength or
hardening gap with shipped behaviour correct today, and none blocks PR 65.

- r8 elb/F-P1-1 (S4): piheavy.sh cannot trap an INT that was ignored on entry
  (trap at :143): bash starts a background job without job control with INT
  ignored, so kill -INT to the shim is not forwarded and the child runs to its
  end, against the doc comment (:16-17). Safe to defer: the bare command
  ignores INT the same way, and the slot is still freed (:167), so there is
  no wrong outcome. Fix: document the inherited-ignore limit in the doc
  comment, or forward TERM instead; needs a design note first.
- r8 ehia/F-P1-3 (S4): _write_exit in pirun.sh (:485) names its tmp file
  PREFIX.exit.<helper pid>.tmp, but release_scan (:462-468) removes only
  .tmp.<pirun pid> and finpid-suffixed tmps, and _clear_run (:395) omits it.
  A SIGKILL of the commit helper inside its write-replace window leaves the
  tmp file behind for good. Safe to defer: the window is a few ms and the
  stray file holds no state anything reads. Fix: name the tmp after the
  pirun pid or the ending finpid so the existing cleanup removes it.
- r8 ehib/F-P1-3 (S4): test-workflow.sh check_jobs (:255-256) records only
  jobs named pirun and mutants, and the step count (:146-147) counts only
  "      - name:" lines, so a step-less job such as
  "uses: ./.github/workflows/evil.yml" inserted before pirun still passes.
  Safe to defer: the shipped workflow is correct; this is a guard gap. Fix:
  record every column-2 key under jobs: and fail on any unknown job.
- r9 (S4): piheavy's WAITED total (:159) sums the nominal sleep lengths, not
  wall-clock time, so it under-reports how long the heavy slot wait has run
  when the machine is loaded. Safe to defer: the bound still fires and exits
  75; only the reported wait understates the real one. Fix: compute it from
  the start time.
- r9 (S4): in pirun.sh start_ok, _rc (:952) is not in the function's local
  list (:945), so it leaks into the caller's scope. Safe to defer: no caller
  reads it today. Fix: add _rc to the local list.
- r8 exha/F-P1-2 (S4): the spawn wrapper in pirun.sh (:1260) names its tmp
  PREFIX.child.tmp.<wrapper pid>, but release_scan (:490-496) removes only
  .tmp.<pirun pid> and finpid-suffixed tmps, and _clear_run (:416) omits it,
  so a wrapper killed between printf and mv leaves the tmp behind for good,
  against the release contract (:31-32). Safe to defer: it is a stray file
  only, and the shipped .child write is unaffected. Fix: name the tmp after
  the pirun pid or list it in the cleanup, alongside ehia/F-P1-3.
- r8 exhb/F-P1-1 (S4): test-workflow.sh (:146-147 and :264) recognises a
  step only by "      - name:", so a nameless step such as
  "      - uses: evil/action@abc123" inserted in the pirun job folds into
  the previous block. Safe to defer: the shipped workflow is correct and
  the replay still passed clean (41/0); this is a guard gap only. Fix:
  split steps on "      - " and pin the count.
- r8 emxa/F-P1-3 (S4): test-workflow.sh check_jobs (:248-308) never lists
  the top-level keys of pirun.yml, so a top-level env: (PIRUN_WORKFLOW) or
  defaults.run.shell block inserted before jobs: still passes (replayed
  41/0). Safe to defer: the shipped workflow is correct; this is a guard
  gap only. Fix: pin the exact top-level key set.
- r8 emxb/F-P1-4 (S4): test-pirun.sh (:269-272) seeds poolG cap =
  PIPOOLMAX = 12, so only the growth guard in pirun.sh (:1038) is checked;
  the clamp at pirun.sh (:1041) for a stored cap above PIPOOLMAX (operator
  lowered PIPOOLMAX) has no check. Safe to defer: shipped behaviour is
  correct today, and replacing the clamp with ':' still passed the pool
  cases, so only the clamp row is unpinned. Fix: seed cap 99 and assert
  the written cap is 12.

## Round 9 deferred items (r9-6)

- r9 elb/F-P1-1 (S4): test-mutants.sh (:320-324) waits only for
  PIRUN_PARK_DIR/pid, which the fake writes (:94-96) before the python
  execv renames the child, then calls alive_of pkchild (pgrep -f,
  :16-22) once with no retry; replaying that timing missed 4/30 (5 ms
  after spawn missed 20/20). Safe to defer: this is a flaky setup
  check only, the gate checks (:332-335) are unaffected and a rerun
  clears it (3 full suite runs passed 70/0). Fix: poll for alive_of
  pkchild=1 before computing pk_up.
- r9 emda/F-P1-3 (S4): a deferred SIGP (pirun.sh:143, carried
  :874-882) is dropped when a trapped signal in the startup band plus
  an invalid invocation fails validation before sig_replay (:1225):
  usage() (:113) calls usage_failed (:769), which writes
  2/launch-failed and exits, and the PISTATE exit (:906) likewise
  exits without replaying it. Safe to defer: records still agree and
  nothing runs, so S4 not S3. Fix: replay SIGP (or record killed)
  before the exit in the usage_failed/launch exits.
- r9 emdb/F-P1-5 (S4): test-fixes.sh (:5394-5400) skips "shim gone
  after pirun died" with only an echo (no check, counts untouched)
  when /bin/ps -o ppid= fails (psok=0, :5367). Safe to defer: CI runs
  it and the depth<=2 check (:5388) still catches the cpu_avg orphan,
  so this is a guard gap only on ps-denied hosts. Fix: report the
  skip as unrun or add a pgrep-based gone check.
- r9 exhb/F-P1-1 (S4): no case stages a lock-pid mismatch for the
  documented pass-2 check (pirun.sh:30, check at :819); replacing :819
  with ':' still passes t_startup_sig_r4_pass2_lock_read 4/0
  (test-fixes.sh:10113-10122 takes the rc0 branch). Safe to defer: the
  shipped check is correct and the mismatch is near-unreachable (execv
  keeps the pid). Fix: stage it by rewriting $OUT.lock/pid during the
  re-exec park and assert 125.
- r9 emxa/F-P1-2 (S4): pool_write (pirun.sh:1142/:1148) writes or
  clears the pool hold without PSF.lock when lk fails (lock dir cannot
  be made, :936) and logs undocumented "pool hold write/clear without
  lock" lines, against pirun.sh:49/README.md:148 "runs under the pool
  lock". Safe to defer: this happens only when PISTATE/pools cannot be
  created or written, and the hold is still applied and logged. Fix:
  document the fallback as README:112 does for pool state.
- r9 emxb/F-P1-1 (S4): test-fixes.sh (:9586-9594) fakepi9b.sh never
  seeds $PIHOLDS/codex_m1 (only fakepi9.sh does, :9552), so the check
  at :9601 "hold removed anyway" is vacuous; replaying the
  pirun.sh:1142 fallback rm as ':' passed 14/0. Safe to defer: the
  shipped code is correct, so this is a guard gap only. Fix: seed the
  hold in fakepi9b.sh and assert it exists before the clear.
