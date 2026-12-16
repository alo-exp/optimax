# P1 TDD log (rung 3, Sonnet High, plain Pi)

Command for every run: `PATH=$PWD/testbin:$PATH ./test-pirun.sh` in /Users/shafqat/projects/optimax/lane-perf/pirun-next.
Checks committed at 68cda4e were not changed, loosened, deleted or reordered: `git diff 68cda4e HEAD -- test-pirun.sh` has 0 removed lines. Only checks were added.

## Earlier cycles (rungs 1-2, from git history, not redone here)
- cf15a1d baseline 42 checks green; a712e58 test / 38fe7dc fix (quota hold, quota-exhausted, hold beats retry);
  a4ec89b test (capacity pool hold, same-model wait, capacity budget, never-earlier); 7a6f902 fix (rung 2, kept); 68cda4e restored a4ec89b checks.

## Cycle 2 (capacity hold line code). Test commit a4ec89b (already committed), fix commit 9b4e2e0
Check: `capacity: hold line with capacity reason in .model`
Red, before any change (HEAD 68cda4e, run by me):
    FAIL capacity: hold line with capacity reason in .model :: grep -Eq "^try 1 ended on 503; hold until 20[0-9-]+T[0-9:]+Z \(capacity\) 20" $T/c1.model
    pass=58 fail=1
Cause: the code came from the text matched by --hold-on ("ALL_TARGETS_SKIPPED", no digits), so the line said "a hold".
Fix (pirun.sh only): new `final_code` helper takes the leading 3 digits of the try's last finalError; "a hold" only if none. Used in both the quota and capacity paths.
Green: `pass=59 fail=0`. Commit 9b4e2e0 "fix: hold line code from final error".

## Behaviour e: slot free while holding (PICAP=1, other model's run gets the slot during the hold)
Checks: `slot free while holding: other model finishes during the hold`, `slot free while holding: the holder then finishes on try 2`.
Result: PASSED AT ONCE, no red (pirun already frees the slot before holding). No fix needed.
    pass=61 fail=0
Commit 6c4ca70 "test: characterize slot free while holding (passes at once)". No fix commit.

## Behaviour f: SIGTERM during a hold
Checks: `hold SIGTERM: quick exit 143, reason killed`, `hold SIGTERM: holds counted and held time recorded`.
Result: PASSED AT ONCE, no red (hold_sleep runs in the background and onsig handles it). No fix needed.
    pass=63 fail=0
Commit daeff93 "test: characterize SIGTERM during a hold (passes at once)". No fix commit.

## Docs
Usage comment at the top of pirun.sh extended (log lines, exit 75 reasons, holds/held_secs, SIGTERM during a hold). No behaviour change; suite `pass=63 fail=0`.
Commit 15fe8d6 "docs: usage for holds".

## Speed and flakiness
Full suite takes about 55 s (two consecutive runs: 55 s and 56 s, both pass=63 fail=0). No flaky failure seen in 5 full runs. No bound was changed.
