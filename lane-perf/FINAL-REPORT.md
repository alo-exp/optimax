# Vendored Pi settings for 0.7.7: final report (2026-12-16 18:05Z, cloud)

Result: the plan `PLAN-077-pi.md` is Advisor-reviewed and revised. The Advisor (Claude Opus 5.5 High, read-only, run
in a Claude cloud session) said "ready with changes" with 26 findings (`run/A1.report.md`). I checked each against
the files and accepted 25 in full and one in part (`run/A1-decisions.md`). Five owner choices are on decision
cards; their answers go into PLAN section 11.

## What the plan now recommends (one line each)
- V1: Optimax ships no Pi binaries; it pins a Pi version (bumped only by Optimax PRs). At plugin install the user picks
  their existing Pi or an Optimax-managed Pi; managed mode downloads the pin into `~/.optimax/vendor/pi/<version>` by
  `npm ci` from a lock committed in Optimax, Node major checked, one Pi version per run. The 04:15 job stays as it is for the
  global Pi but defers its OmniRoute step while pirun is busy or holding.
- V2: one generated agent dir per Pi version, read-only to lanes; freehand only, no lean-ctx, no user skills.
- V3: a compaction override for every model, Ember included, proven by a behaviour test with a small fake window.
- V4: `--no-skills --offline --no-context-files`; freehand through `PI_FREEHAND=1` (freehand 0.2.0 reads it), and its
  activation is asserted, not assumed.
- V5 (owner's rule, 17:46Z): **no fixed or core-count cap on Pi runs**. New runs stop being admitted while real CPU
  use, averaged over 3 minutes, is 80% or more of all cores, and resume below 70%; running lanes are never stopped;
  at most 2 starts per 15 s so bursts ramp up. Each model pool starts at 3 runs at once and grows to 12 (the
  OmniRoute bound). Tests and builds still queue 2 at a time through a real PATH shim as a safety net. Holds match
  only a failed try's final error, are keyed by quota pool, clear on success, and last up to 2 hours by default.
- V6: resume interrupted lanes instead of rerunning, with a fallback to a fresh rerun, a worktree fingerprint, a
  session lock and limits.
- V7 to V9: unchanged apart from the sandbox allowlist (agent dir read-only, pirun state dirs writable) and
  `PI_FREEHAND=1` in the rung table.
- Section 10 adds interface points I9 to I13 for the OmniRoute thread (pool identity, drain signal, quota endpoint,
  internal retries, recorded fixtures).

## Evidence gathered in this cloud session
- pirun-next d241e27 full suite, Linux container, faked `sandbox-exec`, foreground: **96 pass, 0 fail**. This
  confirms the prototype's claim and shows the suite can run on Linux CI runners.
- pi-freehand 0.2.0 source: boolean flag (`src/index.ts:29`), `PI_FREEHAND=1` activation (`:111`), preamble swap
  (`:135-137`).
- `tools/admit_sim_gate.py` (output `tools/admit_sim_gate.out`): on the rung-9 workload, a count gate of 4 takes
  211 min, 5 takes 170 min, 12 takes 120 min.
- Advisor finding A1 (S1) confirmed in code: `pirun-next/pirun.sh:316` greps the whole events file for the hold
  pattern on every try, so a finished lane can be rerun. It must be fixed before pirun-next goes live.

## Decision cards (2026-12-16)
1. How many Pi runs at once: card withdrawn; the owner decided in words (CPU-use gate, no core-count cap).
2. Outage hold: owner chose up to 2 hours.
3. Vendored location and pin bumps: owner chose `~/.optimax/vendor`, bumped only by Optimax PRs (21:05Z), with no Pi
   binaries shipped and an install-time choice between existing Pi and Optimax-managed Pi (downloaded at install).
4. Resume in 0.7.7: owner chose yes.
5. pirun-next adoption: owner chose it as the base of the 0.7.7 vendored pirun. At 17:49Z he asked for the Pi-side
   optimizations live on his Mac now; that live pirun is in PR 70 (installed 18:21Z and 18:46Z, log in PR 69).

## Not done, on purpose
- For this plan, nothing heavy was run on the Mac, in Pi, or on a non-Claude model. The live pirun work (PR 70) was
   tested in the cloud; the Mac only installed it and ran light smoke checks.
- The A1, A18-A22 fixes, AIMD-t, the PATH shim and the V6 safety rules are not prototyped; they are test-first cycles
  for the 0.7.7 build thread.
- `m1/raw/` and secrets stay on the Mac.
