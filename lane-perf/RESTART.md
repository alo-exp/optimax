# lane-perf restart notes (written 2026-12-17 01:29 Sydney, before Mac restart)

Finished: caching check, overhead measurement, ranking, inventory, admit_sim (tools/admit_sim.out), replay084.sh dry run (old pirun reproduces the failure), PLAN-077-pi.md draft, REPORT.md sections 1-3, P1 cycle 1 (38fe7dc), cycle-2 tests (a4ec89b).

Interrupted (RESUMED 14:45Z: M1 relaunched rung 1; P1b failed review, P1c launched at rung 3 Sonnet High) (stopped by me with SIGTERM at 14:27:00Z, exit 143):
- M1 (measurements, Ember 1.1 Max rung 1): run/M1.md, worktree m1 (WIP commit dc0f92a, almost empty). Rerun from scratch: cd ~/projects/optimax/lane-perf/run && nohup ./runL.sh M1 ~/projects/optimax/lane-perf/m1 5400 > M1.launcher.log 2>&1 &
- P1b NOTE: 7a6f902 changes test-pirun.sh by 16 lines, so rung 2 likely failed review the same way; check the diff, then escalate to rung 3 Sonnet High with run/P1-r1.diff and this diff as prior reports.
- P1b (cycle-2 fix + e, f; Haiku Max rung 2): run/P1b.md, launcher run/runH.sh (agent dir run/agent-claude). It committed 7a6f902 "fix: shared pool hold and capacity path (plus load-robust test bounds)". REVIEW FIRST: `git diff a4ec89b -- test-pirun.sh` must be empty; if it changed checks, the review fails again (go to rung 3 Sonnet High). If tests are untouched and green, relaunch P1b to finish e, f and the usage comment: nohup ./runH.sh P1b ~/projects/optimax/lane-perf/pirun-next 5400 > P1b.launcher.log 2>&1 &

Not started: replay (tools/replay084.sh OLD NEW), REPORT.md section 4, plan update with M1 + replay, Advisor review (Opus High via Pi), coordinator proposal, handoff entry.

Rules: pigate 24 / PICAP 12; never touch ~/.local/bin/pirun or ~/.local/state/pirun; never commit run/agent*/auth.json or models.json.

## 14:52Z update
- The coordinator added CPU-aware admission (count, load and heavy-command gates). It is now in PLAN V5 and open choices.
- M1 and P1c were requeued with PICAP=4, so they start only when 0.7.6 (now at PICAP 4-6) leaves s1-s4 free.
- After P1c is accepted, run P2 (brief run/P2.md): CPU-aware admission cycles in pirun-next, rung 1 Ember first.

## State at 2026-12-17 04:15 Sydney
- M1 is done and committed (m1 2c53a59). The freehand finding is corrected (see the REPORT-M1 addendum).
- P2 is done (pirun-next d241e27, claims 96/0). REPORT 4.3 is filled. My red reproduction is in the scratchpad (p2red/summary): every test commit shows its own expected reds plus 2 load-flaky signal checks (SIGINT, SIGHUP exit 124).
- PLAN-077-pi.md has no pending markers, and the testing rule is in V5.
- Advisor: run/A1.md, launcher run/runA.sh (agent dir run/agent-advisor, a secret copy of agent-claude plus pi-freehand). Started 16:47Z and waiting for a pirun slot. Output: run/A1.report.md.
- Left: record the P2 review in run/P2-review.md, fold in the Advisor's findings, send the section 11 choices to the coordinator, then the final report.

## Moved to the cloud, 2026-12-17 04:31 Sydney (owner: "do rest of the tasks of this session in cloud itself, not in mac")
These files were pushed to branch `claude/project-thread-89l4e6` under `lane-perf/` (secrets, raw logs and sessions
left on the Mac). The Mac Advisor run A1 was stopped (exit 143) before it got a slot. Nothing of this thread runs
on the Mac now.
Left to do, in the cloud:
1. Advisor review: one separate Claude Opus High reviewer (not the orchestrator), read-only, brief = `run/A1.md`
   (its "Pi" and launcher lines do not apply in the cloud). Output `run/A1.report.md`, verdict line first.
2. Apply the accepted advice to PLAN-077-pi.md and record each decision and why (accepted or rejected).
3. Send PLAN section 11 open choices (CPU defaults, vendored location, --no-session, AIMD max 12, summarization
   route, PIHEAVY default) and the adoption proposal for pirun-next to the coordinator for decision cards.
   Do not adopt into the live `~/.local/bin/pirun`.
4. Final report in the thread with PLAN and REPORT attached; resolve the thread once the owner accepts.
Note: the pirun-next prototypes need macOS `sandbox-exec` (testbin fakes it) and are Mac code; do not run their full
suite in the cloud unless asked. Full suites go to GitHub CI per the owner's testing rule.

## Cloud steps done, 2026-12-16 18:05Z
1 to 4 above are done: Advisor report `run/A1.report.md`, decisions `run/A1-decisions.md`, plan revised (commit
28b72b8 and after), five decision cards posted in the thread, `FINAL-REPORT.md` written. Left: record the owner's card
answers in PLAN section 11, then the thread resolves. pirun-next's suite ran 96/0 in the cloud on Linux.
