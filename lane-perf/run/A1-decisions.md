# A1 Advisor review: Orchestrator decisions (2026-12-16 17:55Z, cloud)

Advisor report: `A1.report.md` (Opus 5.5 High, read-only). Every finding below was checked against the files before
deciding; "checked" names what I looked at. Accepted items are folded into `../PLAN-077-pi.md` (see its
"Advisor review" note and the items named).

## Checks I ran myself (cloud, 2026-12-16)
- pirun-next full suite at d241e27, Linux cloud container, faked `sandbox-exec` from `testbin`, foreground (no
  `nohup`): **pass=96 fail=0**. This settles A7 and confirms the two P2-review reds were the `nohup` artifact.
  It also shows the suite runs on Linux with the fake sandbox (input to A17).
- pi-freehand 0.2.0 source (github.com/seandavi/pi-freehand, c2c0815): `src/index.ts:29` registers `freehand` as a
  boolean flag; `src/index.ts:111` activates on `process.env.PI_FREEHAND === "1" || pi.getFlag("freehand") === true`;
  `src/index.ts:135-137` swaps the preamble through `systemPromptOptions.customPrompt` in `before_agent_start`.
- `tools/admit_sim.py` rerun with AIMD-t capped by a count gate (scratch driver, model unchanged):
  count gate 4: 211 min; 5: 170 min; 8: 134 min; 12: 120 min (no capacity limit). With true capacity 4 every
  gate of 5 or more gives 217 min / 9 failures; with true capacity 6, gate 12 gives 153 min / 4 failures.

## Decisions

| ID | Sev | Decision | Why |
|---|---|---|---|
| A1 | S1 | Accept | Checked `pirun.sh:316`: `grep -Eq -e "$HOLDON" "$OUT.events.jsonl"` runs on every try, whatever `rc`. A lane reviewing pirun itself would match. Build cycle: hold only when `rc != 0` and the match is in the final error (`agent_end`/last `message_end` `errorMessage`). |
| A3 | S2 | Accept | Checked M1 1a: the 1-tool prompt is "via lean-ctx extension". V2 reworded; the shipped agent dir gets its own measurement in the contract test. |
| A4 | S2 | Accept in part | Accept: the claim about live pirun's order is not shown by the prototype (`test-pirun.sh:76` builds `-p --freehand --mode json ... prompt`); rule becomes "nothing that is not a flag may follow `--freehand`", tested on the exact argv. Reject "drop `PI_FREEHAND=1`": freehand 0.2.0 reads it (`src/index.ts:111`). The env var becomes the recommended form because it removes the argv trap. |
| A5 | S2 | Accept | Checked REPORT 4.1 caveat. Defaults chosen (`--hold 300`, `--max-hold 7200`, covering the 1 h 36 m outage) and put to the owner as a card; exit 75 requeue owned by pirun's queue with backoff. Replay rerun under them is a build-thread test. |
| A6 | S2 | Accept | Confirmed by my sim rerun (gate 5 = 170 min vs 120). Count gate default changes to 12; CPU protection moves to the load gate and the heavy shim, which target the real cause (tests). Put to the owner as the parallelism card. |
| A7 | S3 | Settled | My own foreground run: 96/0 (above). |
| A8 | S2 | Accept | V6 contract test now kills Pi after `tool_execution_start`. |
| A9 | S2 | Accept | V3 test becomes a behaviour test with a small fake window; also pins which key (virtual or resolved id) Pi looks up. |
| A10 | S3 | Accept, done | Sim rerun above. An outage episode in the sim is left to the build thread (the replay already covers it). |
| A11 | S3 | Accept | Source shows activation (above). The contract test asserts the preamble swap (freehand's prompt text present, Pi's default preamble absent) and freehand's marker. |
| A12 | S2 | Accept | `npm ci` from a committed `package.json` + `package-lock.json` per version, into `<ver>.tmp`, verify, `mv` into place. |
| A13 | S2 | Accept | I5 rewritten: the job keeps deferring its OmniRoute step while lanes run or hold; "busy" is read from pirun's state (`slots/*` and active holds), not slots alone. Connection-refused during an OmniRoute restart is classed as a short capacity hold. |
| A14 | S2 | Accept | Per-run binary resolution and version in `.stop`; no resume across versions; version dirs kept while referenced; rollback = repoint config. |
| A15 | S3 | Accept | Node major recorded in the lockfile and checked at launch. |
| A16 | S3 | Accept | Generated agent dirs per Pi version, read-only to lanes in the sandbox profile (sessions go to `--session-dir`). Test: a lane write to the agent dir is denied. |
| A17 | S3 | Accept | Decided: unit and contract tests run on Linux GitHub runners with the faked sandbox (shown to work today); one `macos-latest` job runs a real `sandbox-exec` smoke. Not a card. |
| A18 | S2 | Accept | Success clears the pool hold; holds keyed by pool identity (I9), not model string; a stated reset is an upper bound, probed every `--hold`; past `--max-hold`, exit 75 and requeue with backoff, no instant spin. |
| A19 | S2 | Accept | Checked `piheavy.sh:14-15`: `case $1 in ''|-*) exec "$@"` and unused `DIR`. Rebuild as a real PATH shim (`argv0` dispatch, real binary found on PATH minus the shim dir), and pirun puts the shim dir first on the sandboxed PATH. |
| A20 | S2 | Accept | Re-entry guard (`PIHEAVY_HELD`), bounded wait (`PIHEAVYWAIT`, default 600 s) that fails with "push the branch for CI", slot dir in the sandbox allowlist, `kill -0` failure not treated as dead unless the pid is gone from `ps`. |
| A21 | S3 | Accept | Load gate rechecked after the slot is taken (release and re-wait if over). Gates simplified: `PILOADMAX = ncpu` is the main gate, `PIFREECORES` default 1. |
| A22 | S3 | Accept | AIMD-t grows only while the pool has a running lane; quota signals go to holds only; halve only on non-quota capacity errors. |
| A23 | S3 | Accept | FIFO ticket order for slots, plus a priority class (`PIPRIO=high` goes first). Default classes decided in the plan, not a card. |
| A24 | S1 | Accept | V6 spec: resume rejected (4xx on the first resumed call) falls back to a fresh rerun logged `resume-rejected`; no assistant turn yet means resend the brief. |
| A25 | S2 | Accept | Worktree fingerprint per try (HEAD + `git status --porcelain` hash); mismatch means fresh rerun; stale `index.lock` cleared only when no process holds it; the continue prompt asks to re-check `git status` and the diff. |
| A26 | S3 | Accept | Session dir lock, at most 2 resumes per lane, no resume after exit 124; `--session-id` existence checked against the pinned `pi --help` in the contract test, else `--session-dir` + `--continue` only. |
| I9-I13 | - | Accept | Added to section 10. |
| Open choices | - | Accept in part | Owner cards only for choices that change the goal or cost: parallelism, hold defaults, vendored location/pin, V6 in 0.7.7, pirun-next adoption. Decided in the plan (recorded): shim max wait, priority classes, AIMD state location/reset, Node pinning, session retention, CI runner OS, AIMD max, PIHEAVY. |

## Owner follow-up, 2026-12-16 17:46Z (in words, original Pi thread)
"It should be dynamically based on current CPU load, not core count. Throttle only if sustained load over combined
80%+ across all CPUs ... and dynamically unthrottle again." So A6's fix becomes: no count gate at all; a CPU-use gate
(3-minute average, close at 80%, reopen below 70%, at most 2 starts per 15 s) plus the per-pool AIMD-t limit. The
load-average and `PIFREECORES` checks of A21 are replaced by that gate (the post-slot recheck stays). The parallelism
card was withdrawn. Hold card answered 17:47Z: up to 2 hours.
