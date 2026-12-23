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
