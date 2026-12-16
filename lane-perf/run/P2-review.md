# P2 review (CPU-aware admission), orchestrator, 2026-12-17 04:20 Sydney

Verdict: ACCEPTED (rung 1, Ember 1.1 Max, Pi --freehand). No escalation needed.

## Evidence (own reproduction, not the Executor's report)
Each test commit was checked out detached in a scratch worktree and the suite was run there
(`PATH=$PWD/testbin:$PATH ./test-pirun.sh`). Results:

| Commit | Kind | Observed | New-behaviour reds seen |
|---|---|---|---|
| 23154b1 | test, cycle 1 | 70 / 9 | 7 "cpu cap" checks (default PICAP from PINCPU 2/10/20, warning above PINCPU) |
| e827c23 | test, cycle 2 | 80 / 5 | 3 "load gate" checks (no `load hold` before a slot) |
| 17fe30b | test, cycle 3 | 84 / 4 | 2 "free cores" checks |
| 84083db | test, cycle 4 | 87 / 7 | 5 "heavy shim" checks (shim missing) |
| 9ac8736 | test, cycle 5 | 92 / 4 | 2 "usage" checks |
| d241e27 | final fix | 94 / 2 | none |

Each red failed for its intended behavioural reason (the behaviour was absent), not a syntax or harness error.

The two extra failures at every commit are "SIGINT: reason killed" and "SIGHUP: reason killed". They are an
artifact of how I ran the suite, not a P2 defect and not a load flake: I started the runner with `nohup ... &`,
so INT and HUP were ignored on entry and bash could not trap them (pirun then ran to its 60 s timeout, exit 124).
I confirmed this with a 3-line probe: a script that traps INT and HUP catches both when run directly or as a
plain background job, and catches neither under `nohup ... &`. They also fail at 23154b1, whose pirun.sh is
P1's unchanged code. P2's diff adds no trap or signal-handling line to pirun.sh. Counting them back, the
observed numbers match the Executor's claims exactly (72/7, 82/3, 86/2, 89/5, 94/2, 96/0).

Test integrity: `git diff 15fe8d6 d241e27 -- test-pirun.sh` removes 0 lines (155 added), so no P1 check was
loosened or deleted. Tests inject PINCPU and PILOADCMD and never read the real machine.

## Plan consequence
A pirun started from a script under `nohup ... &` cannot be stopped with SIGINT or SIGHUP, only SIGTERM (or
KILL). The vendored stop contract must use SIGTERM, which PLAN V7 already does. That is now stated there.

## Not done locally (testing rule)
I did not rerun the full suite a seventh time in the foreground to see the signal checks green, because full
suites now belong on GitHub CI or in a Claude cloud session. When pirun-next is adopted, its branch CI run is
the confirming full-suite green.
