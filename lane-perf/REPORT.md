# Parallel Pi lanes: caching, overhead and what to fix

Measured on 2026-12-16 (Sydney: 16 Dec 11:00 to 17 Dec 00:45) from OmniRoute's `call_logs` and from each lane's own
`.events.jsonl`, `.model` and `.stop` files. Nothing running was changed. Scratch parsers: `tools/lanes.py`,
`tools/sum.py`, `tools/sum2.py` (copies of the ones used).

## 1. Is prompt caching on? Yes, on every route

From `~/.omniroute/storage.sqlite` `call_logs` since 16 Dec 11:00 Sydney. Hit rate = `tokens_cache_read / tokens_in`
(OmniRoute's `tokens_in` includes cache reads).

| Route (combo / provider / model) | Calls | Cache hit | Mean queue wait | Mean TTFT | Errors |
|---|---:|---:|---:|---:|---:|
| direct / muse-code / ember 1.1 | 1,512 | 97.6% | 0.8 s | 4.2 s | 8 |
| ember-1.1-free combo / muse-code / ember 1.1 | 1,500 | 89.9% | 0.6 s | 8.3 s | 21 |
| claude / fable | 498 | 90.0% | 0.06 s | 89 s | 1 |
| openrouter / ember free | 197 | 88.5% | 0.05 s | 4.9 s | 3 |
| claude / haiku | 185 | 89.5% | 0.03 s | 45 s | 2 |
| codex / terra | 114 | 73.2% | 0.02 s | n/a | 0 |

* OmniRoute's own queueing is negligible (under 1 s on every route).
* The combo's lower hit rate is not cross-account scatter: every combo call went to the same Muse account and
  connection. By hour it ranges from 82% (10:00Z, the busiest hour, 794 calls during the quota crunch) to 94%, so the gap
  tracks load and the quota episode, not routing. No fix needed in OmniRoute.
* Per lane (Pi's own usage, `cacheRead / (input + cacheRead)`): Fable reviewer lanes 95.5%, verifiers 92%, Ember
  triage 92.4%, screening batch 1 81.9%, batch 2 77.9%, batch 3 71.8%. Pi reports `cacheWrite` as 0 everywhere, so
  write cost is not visible from the lane side.

## 2. Where lane time and tokens go

| Overhead | Measured | Size |
|---|---|---|
| Admission cap below capacity | Rung 9 (0.7.6, Fable High) ran with `LCAP=3`. Parts P4b, P5, PXa and PXb waited until the cap was raised by hand at 10:05Z. Fable had headroom all day (1 error in 498 calls). | Rung took 3 h 40 m. Replaying the measured lane times: cap 3 gives 4 h 18 m, cap 6 gives 2 h 21 m, cap 10 gives 1 h 55 m. **About 1 h 45 m lost.** |
| Blind retry backoff on a quota outage | Screening lane-084 retried 4 times (120 / 240 / 480 s) on `503 all targets were skipped by pre-dispatch filters`, which OmniRoute returned for ~20 min because the Muse plan was out of quota (`429 ... resets at 12:50:39Z`). It still failed. | **14 min of backoff, 4 full lane restarts, no result.** The real wait was knowable from the 429's reset time. |
| Whole-lane reruns after a kill | P2a (killed by a stray SIGTERM after 32 min, 13 calls, 0.64 M tokens), PR 65 hh verifier (sigfix restart), PR 65 hh triage (killed by the quota pause after 45 min), rung 9 entirely rerun after the 14 Dec pause, 5 screening attempts. `--no-session` means nothing can resume. | Each rerun repeats the whole lane. P2a alone cost 32 min and 0.64 M tokens twice. |
| External stall | Muse quota exhausted 10:43Z to ~12:19Z. The PR 65 driver and its triage paused. | 1 h 36 m, outside our control, but see fix 2. |
| Serial ladder | PR 65 runs reviewer, verifier, triage, next rung. | Unmeasured upper bound; triage feeds the next rung's known findings, so overlap needs care. |
| Cold start (first call) | Share of uncached input that is on each lane's first call: Fable lanes 11% (12.4 K tokens), screening 3 to 5% (~800 tokens). | Small. ~0.55 M uncached tokens across rung 9. |
| Shared brief prefix | Rung 9 reviewer briefs share 131 leading chars; only 19% of their lines are common to all 10. Triage briefs 14%, verifiers 7%, the 8 ADV10 briefs 45%. | Reordering to put shared text first would save a few K tokens per lane. Low value. |
| Polling gates | `pigate` sleeps 60 s, pirun 20 s, passt 15 s. Total measured slot wait: 7 min across rung 9. | Minor. |
| Tool time | Sum of `tool_execution_end` durations. | Negligible against model time. |

## 3. Ranked improvements

1. **Capacity-aware admission instead of fixed caps.** One admission gate shared by all projects, with a cap per model
   pool (Claude, Muse, Codex) that rises while calls succeed and halves on a 429 or quota error (additive increase,
   multiplicative decrease). Drivers then stop setting their own job caps. Evidence: ~1 h 45 m on rung 9 alone.
2. **Classify retries.** Treat a quota error as a hold until its stated reset time (bounded), and an "all targets
   skipped" 503 as a capacity signal, not a transient blip. Free the slot while holding and keep one hold per pool, so
   every lane does not burn its own restarts. Evidence: lane-084's 14 min and 4 restarts; the triage and driver that
   had to be restarted by hand after the quota pause.
3. **Resume instead of rerun.** Run Pi with a session file per lane (`--session-dir` + `--session-id`) and, on a
   retry or after a kill, continue the session with a short "continue" prompt. Evidence: P2a, hh verifier, hh triage.
   Needs a check that Pi resumes cleanly mid tool-use; not prototyped here.
4. **Pipeline the PR 65 ladder** where the next rung does not need this rung's triage.
5. **Shared brief prefix** (put the fixed instructions first, byte-identical). Small gain.
6. **Event-driven waiting** in place of sleep loops. Minor.

Prototypes of 1 and 2 are in `lane-perf/pirun-next/` (new copies; the live `~/.local/bin/pirun` and lane scripts are
untouched). Results are in section 4.

## 4. Prototype results

### 4.1 Quota and capacity holds (prototype 1, `pirun-next` at 15fe8d6)

Tests: `PATH=$PWD/testbin:$PATH ./test-pirun.sh` gives pass=63 fail=0 (42 baseline checks kept, 21 added). The
review log is `run/P1-review.md` and the TDD log is `run/P1-TDD.md`. Rungs 1 (Ember 1.1 Max) and 2 (Haiku Max) were
rejected because they loosened committed checks. Rung 3 (Sonnet High) was accepted: one real red (hold line code),
two characterization checks (slot free while holding, SIGTERM during a hold), and the usage docs.

Replay of the 2026-12-16 Muse outage (`tools/replay084.sh`, fake Pi, 1 real minute = 1 s, no model calls; output
`run/replay084.out`):

| pirun | lane-081 | lane-084 | ended (real time) |
|---|---|---|---|
| live (old), `--retry-on 503 --tries 4 --backoff 120` | model-error, 4 tries | model-error, 4 tries | 11:00Z, both failed |
| new, `--hold-on 'ALL_TARGETS_SKIPPED\|Subscription quota exhausted' --hold 5 --max-hold 120` | finished, 16 holds | finished, 16 holds | 12:21Z, both finished |

The real outage ended at 12:11Z. On the day, lane-084 failed for good, and lane-081 was rerun by hand at 12:20 and
finished at 12:22. With the new pirun both lanes finish on their own about 10 minutes after the outage, with nobody
involved, and they hold no Pi slot while they wait. Each hold costs one Pi start and one OmniRoute call that is
refused before dispatch (no model tokens). A `Retry-After` from OmniRoute (interface point I2) would cut the
16 probes to about 1.

Caveats: the replay uses a fake Pi, so the cost of a Pi cold start per probe (section 2) is not in the times. The
`--hold` of 5 real minutes and `--max-hold` of 120 were chosen for this replay; the plan's defaults are 300 s and
1800 s, under which these lanes would end `capacity-exhausted` (exit 75) at about 11:15, a clean signal the queue
can requeue on instead of a model-error.

### 4.2 Adaptive admission (simulation only)

`tools/admit_sim.out`: AIMD-t per pool finishes the rung-9 workload in 120 min with no limit hit, against 258 min at a
fixed cap of 3. When true capacity is 4 it takes 217 min with 9 failed calls, against 228 min and 100 failures at a
fixed 6. This is a simulation with a pessimistic error model, not a measurement.

### 4.3 CPU-aware admission (prototype 2)

Added on 2026-12-17 after the post-restart overload (PLAN V5). Prototype briefed as `run/P2.md` and built test-first
by the rung-1 Executor (Ember 1.1 Max, Pi --freehand) in `pirun-next`, five cycles, each a test commit then a fix
commit (`run/P2-TDD.md`, `run/P2.report.md`):

| Cycle | Behaviour | Test / fix | Claimed red, green |
|---|---|---|---|
| 1 | Default `PICAP = clamp(floor(PINCPU/2), 2, 6)`; explicit wins; above `PINCPU` warns | 23154b1 / c3cd6b4 | 72/7, 79/0 |
| 2 | Load gate: wait while `load1 > PILOADMAX`, logged `load hold`, no try used | e827c23 / f6ea760 | 82/3, 85/0 |
| 3 | Free-core floor `PIFREECORES` (default 2) | 17fe30b / 92584e6 | 86/2, 88/0 |
| 4 | `piheavy.sh` semaphore: serialises heavy commands, passes the exit code, forwards SIGTERM | 84083db / 5fcae76 | 89/5, 94/0 |
| 5 | Usage comment pinned by a test | 9ac8736 / d241e27 | 94/2, 96/0 |

The test diff since P1 (15fe8d6) is additions only (0 removed lines), so no P1 check was loosened. Tests inject
`PINCPU` and `PILOADCMD` and never read the real machine. Orchestrator review: independent reproduction of each red
and the final green on detached worktrees, see `run/P2-review.md`.

Testing rule (owner, 2026-12-17 03:42 Sydney): full suites and coverage run on GitHub CI or in Claude cloud sessions,
only light tests on the Mac. This suite takes about a minute idle but several minutes at today's load, and its timing
checks flake under load (one P1 capacity check flaked once during P2), which is itself an argument for running it in
CI. The heavy shim is therefore a safety net for lanes that ignore the rule, not the main control.
