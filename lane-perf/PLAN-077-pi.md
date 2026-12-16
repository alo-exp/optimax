# 0.7.7 vendored Pi: recommended configuration

Status: ADVISOR-REVIEWED, 2026-12-17 04:55 Sydney (2026-12-16 17:55Z). Advisor (Claude Opus 5.5 High, read-only):
"ready with changes", report `run/A1.report.md`. Every finding's accept/reject decision and reason is in
`run/A1-decisions.md`; accepted changes are folded in below and tagged with the finding ID (A1 to A26). Owner choices
still open are in section 11. Earlier draft: 2026-12-17 03:55 Sydney. Pi measurements are from `m1/REPORT-M1.md` (Pi 1.10.0, raw events in
`m1/raw/`); every other number is from today's lanes (see `REPORT.md`) or from the files named. OmniRoute is out of scope here: it belongs to the
"Optimize OmniRoute cost and performance" thread (plan: `handoffs/omniroute-optimize-plan.md`). What Pi needs from
OmniRoute is listed in section 10 as interface points, not as changes.

Each item below has an ID (V1, V2, ...), the recommended setting, the evidence, and the test a 0.7.7 build thread
writes first (red before the change, green after).

## Today's state (inventory, 2026-12-16)

| Thing | Today |
|---|---|
| Pi | 1.10.0 (`@earendil-works/pi-coding-agent`), global npm, `/opt/homebrew/bin/pi`. Upgraded 1.9.0 to 1.10.0 by the 04:15 job's first run at 10:54Z, **while lanes were running**. |
| Upgrade job | `~/.local/share/omni-autoupgrade/autoupgrade.py`, launchd daily 04:15 local. Upgrades OmniRoute, then Pi (`npm i -g @earendil-works/pi-coding-agent@latest`), then pi-freehand (in `~/.pi/agent/npm`), with rollback on a failed verify. No pin, no check for running lanes. |
| Extensions | pi-freehand 0.2.0 (global package, loaded with `--freehand`); `omniroute-allowlist.ts` (global agent only; hides the opencode-go and deepseek catalogs); agentmemory pi integration (global agent only); pi-lean-ctx 3.12.12 (screening and lane-perf agent dirs; removed from `pi-profiles` on 12 Dec). |
| Agent dirs in use | Global `~/.pi/agent`; `pi-profiles/{executor,reviewer}[-claude]`; `sessions/kr-pi/profiles/{orchestrator,worker-*}`; `lane-perf/run/agent`. Every lane passes `--agent-dir`. Settings drift between them (next row). |
| Drift | Lane dirs turn off `builtin:mcp`, `codemode`, `tool-search`, `llama.cpp` and set `defaultProjectTrust: never`; the global agent does not. `free-first` has contextWindow 872 K in the global and `pi-profiles` dirs but 272 K in the screening and lane-perf dirs. Codex models 872 K vs 272 K likewise. |
| Compaction | `reserveTokens 131072` overrides for free-first, Haiku, Sonnet, Opus, Fable (and terra/sol/astra in the global dir). **Ember (`ember-1.1-free`, `muse-code/muse-ember-1.1`) has no override.** The one compaction today (lane-083-1, overflow) failed because its summarization call hit the same 503 outage. |
| Launch | `timeout -k 30 $TO sandbox-exec -f $SB pi -p [EXTRA, e.g. --freehand] --mode json --agent-dir $AD --no-session --model M --thinking T PROMPT` (pirun-next's order, `test-pirun.sh:76`), behind `pigate` (24 pi processes) and pirun slots (`PICAP` 12). |
| Retry | pirun: `--retry-on '"finalError":"(503|502|429)' --tries 3 --backoff 120` (doubling). Pi itself: `auto_retry` 3 attempts, 2 s, seen 67 times today on socket errors. |
| Cold start | Boot (slot to session event) about 1.0 to 1.4 s median; first-call input 0.9 K (screening) to 16 K (Fable reviewers). Small next to lane time. |

## V1. Version pin, and living with the 04:15 upgrade job

Owner decision (2026-12-16 21:05Z, see section 11): Optimax **ships no Pi binaries; it pins a Pi version**, and only
an Optimax PR moves the pin. At plugin install, Optimax asks the user to choose between two modes:

* **Existing Pi**: use the Pi the user already has on `PATH`. Optimax records the choice and the version it found.
  pirun records `pi_version` in `.stop` on every run and logs a warning (once per run, no refusal) when it differs
  from the pin. It still never resumes (V6) across a version change. The 04:15 upgrade job can still move this Pi,
  so the job's wait-while-lanes-run rule (I5, I10; live on the owner's Mac since 2026-12-16) is what protects
  running lanes in this mode.
* **Optimax-managed Pi**: during plugin install, Optimax downloads the pinned Pi and pi-freehand (`npm ci` from the
  committed lock below) into `~/.optimax/vendor/pi/<version>/`. pirun uses that binary, never `PATH`. The rest of
  this section describes this mode.

Install is the only time anything is downloaded. A pin bump in a later Optimax release downloads the new version on
plugin update (managed mode only), and the old dir is kept until nothing references it (below). The install prompt
recommends Optimax-managed, because it is the only mode that stops mid-run upgrades.


* Install Pi and pi-freehand into an Optimax-owned prefix, one directory per version, for example
  `~/.optimax/vendor/pi/<version>/`. Optimax commits a `package.json` and `package-lock.json` per pinned version
  (both packages and every transitive dependency with integrity hashes) and installs with `npm ci` into
  `<version>.tmp`, verifies (`pi --version`, the contract test), then renames it into place, so a half-finished
  install is never used (A12). `npm i --prefix dir pkg@ver` is not used: it does not honour a committed lock.
  In managed mode pirun gets the binary path from Optimax config (`--pi <vendored path>`), never from `PATH`.
* Node: the lockfile records the Node major the pin was tested on, and pirun refuses to launch (exit 127, logged)
  when the `node` the vendored `pi` shebang finds has a different major (A15).
* Per run, pirun resolves the binary once, records `pi_version` in `.stop`, and never resumes (V6) a session across a
  version change. A version dir is removed only when no running pirun and no resumable session references it.
  Rollback is repointing the config at the previous dir (A14).
* Agent dirs are generated per Pi version (V2) and are read-only to lanes in the sandbox profile, so a lane or a newer
  Pi cannot migrate settings under an older one (A16).
* The 04:15 job keeps upgrading the global Pi for interactive use. It cannot reach the vendored copy because it only
  runs `npm i -g` and `npm i` in `~/.pi/agent/npm`. So the two coexist with no change to the job.
* Optimax moves its pin forward on purpose: a version bump is a normal Optimax change (lockfile + the pinning tests
  below + one smoke lane), released like any other.
* The job and running lanes: today the job can swap the global Pi under running lanes (it did at 10:54Z). With V1 the
  lanes no longer use the global Pi or global freehand, so the Pi steps stop mattering. The OmniRoute step still
  matters (A13): it upgrades and restarts OmniRoute under running lanes, Pi retries a refused connection for only
  about 14 s (2, 4, 8 s), and pirun's hold regex does not match connection errors. So: the job keeps deferring its
  OmniRoute step while pirun is busy (I5, I10), where busy means a held slot **or** an active hold (holding lanes have
  freed their slot, so `slots/*` alone cannot see them); and pirun classes a refused connection to OmniRoute as a
  short capacity hold.
* Why pin at all: Pi's behaviour that pirun relies on (event names `auto_retry_start`, `compaction_end`, `agent_end`,
  `message_end.usage`, the `finalError` format, exit codes) is not a stable public contract. An unplanned upgrade
  mid-run is the failure mode to remove.

Tests first: (a) a pirun test that runs, in managed mode, with a `PATH` whose `pi` is a fake that exits 99 and
asserts the vendored binary was used; (a2) in existing-Pi mode, a fake `pi` on `PATH` whose `--version` differs from
the pin: the run goes ahead, `.stop` records that version and one warning is logged; (a3) the install step: each answer
to the install prompt writes the mode to Optimax config, and managed mode with no network fails the install cleanly
(no half dir, existing-Pi mode still offered); (b) a lockfile check that the vendored `pi --version` equals the pinned version; (c) a contract test
that runs the vendored Pi against a fake OpenAI-compatible server (no network) and asserts the event names and fields
pirun parses, using recorded real OmniRoute error and SSE fixtures (I13); (d) an install test where verification
fails and the `.tmp` dir is never renamed; (e) a Node-major mismatch refusing to launch; (f) a busy-check test where a
lane is holding (no slot) and the job's deferral still sees it; (g) a refused connection to the fake OmniRoute held
and resumed, not failed.
Where the tests run (A17): unit and contract tests on Linux GitHub runners with the faked `sandbox-exec` (the
pirun-next suite ran 96/0 that way in a cloud session on 2026-12-16), plus one `macos-latest` job with a real
`sandbox-exec` smoke. Not on the Mac (owner testing rule).

## V2. One Optimax agent dir, generated, not hand-copied

Recommendation: ship one agent-dir template in Optimax and generate per-role dirs from it at install time
(`executor`, `reviewer`, `orchestrator`), so the drift above cannot recur. Settings in the template:

* `extensions`: `["-builtin:mcp", "-builtin:codemode", "-builtin:tool-search", "-builtin:llama.cpp"]`, and
  `defaultProjectTrust: "never"` (lanes run unattended; nothing in a repo under review should change Pi's config).
* `packages`: pi-freehand only, from the vendored prefix. pi-lean-ctx and agentmemory: off for lanes. Correction (A3):
  M1's lean 1738-char, 1-tool (`bash`) baseline came from **pi-lean-ctx's** prompt and tool mask (M1 1a), and
  `--no-extensions` grew it to 3258 chars, 4 tools and about 1928 tokens. The shipped dir (freehand only, no lean-ctx)
  was not measured. Freehand masks tools to bash and MCP and swaps the preamble (pi-freehand 0.2.0 `src/index.ts:132-137`),
  so lanes that run with freehand should land near the lean baseline, and lanes without it (Haiku, Sonnet, Terra) get
  Pi's stock 4-tool prompt. The contract test measures the generated dir per rung and records system chars, tools
  and first-call tokens; a build thread only revisits lean-ctx if the non-freehand rungs come out much larger.
  LeanCTX was already removed from `pi-profiles` on 12 Dec.
* `skills: ["!~/.agents/**"]` (keeps user skills out of lanes), `quietStartup: true`.
* The OmniRoute allowlist extension: in the template (lanes must only see OmniRoute models).
* `models.json`: generated from one Optimax model table (id, contextWindow, maxTokens, thinking map), with the API key
  read from the Optimax secret store at generation time and the file written mode 600.

Tests first: a generator test that builds the dirs from the template and asserts byte-equal settings across roles
except the documented role fields; a test that no generated file contains a key outside `models.json`/`auth.json`;
a sandbox test that a lane's write into its agent dir is denied (A16).

## V3. Context and compaction

* Every model in the table gets a compaction override, Ember included, keyed `"omniroute/<model id>"` under
  `compaction.modelOverrides`. Recommended `reserveTokens 131072` for all (keeps the 128 K max output available) and
  `keepRecentTokens 20000`. From source (M1 4b, 4c): Pi's defaults are `reserveTokens 16384`, `keepRecentTokens 20000`;
  compaction fires when context tokens exceed `contextWindow - reserveTokens`; a model with no override silently uses
  the defaults, so Ember today would compact only at about 855,600 tokens of a declared 872 K window. If OmniRoute's
  effective Ember window is smaller than 872 K (I4), the override must be sized to the effective window, or compaction
  fires too late and the call fails on overflow instead.
* Use one contextWindow per model across all dirs: Ember 872 K (Muse's window), Claude 1 M, Codex 272 K unless the Omni
  thread confirms more (interface point I4).
* Summarization must survive an outage: compaction failed today on the same 503 as the lane. From source (M1 4b): Pi
  already retries the summarization call under its normal retry policy (3 tries, 2, 4 and 8 s), which is far shorter
  than an 80-minute outage, so that is not enough on its own. Either the summarization model is set to a different pool than the lane's model
  (interface point I7), or pirun treats `compaction_end` with an error as a capacity hold (V5) and resumes (V6).

Tests first (A9): a behaviour test, not a presence check: the vendored Pi against a fake model with a 50 K window and a
40 K reserve, asserting `compaction_start` fires once context passes 10 K, run once with the override keyed by the
virtual id (`omniroute/ember-1.1-free`) and once by the resolved id, which settles which key Pi looks up; a table test
that fails when any model lacks an override; a pirun test where the fake Pi emits today's failed `compaction_end` and
pirun holds instead of failing.

## V4. Launch flags per run

Recommended fixed flags: `-p --mode json --agent-dir <generated> --session-dir <lane dir> --session-id <lane id>`
(replacing `--no-session`, see V6), `--model` and `--thinking` always explicit, `--freehand` per the rung rule.
Measured on Pi 1.10.0 (M1 sections 1 and 2, n=3 each, Ember, `-p --mode json`):

* `--no-skills`: ship it for lanes. It removes 846 system-prompt chars and about 187 input tokens from every call,
  with no other observed effect. A lane that needs a skill names it in the brief instead.
* `--offline` (or `PI_OFFLINE=1`): ship it. No measured start-up change (median 2.26 s vs 2.41 s), but it removes the
  version check, catalog refresh and package downloads from start-up, so a lane start never depends on npm or the
  network beyond OmniRoute. With V1 the vendored prefix already has everything it needs.
* `--no-context-files`: ship it as defence in depth. No saving in a clean cwd (byte-identical prompt), but it keeps a
  stray `AGENTS.md` or `CLAUDE.md` in a reviewed repo out of the system prompt.
* `--freehand`: corrected after review (A4, A11). In M1 1b, `--freehand` placed directly before the positional prompt
  made no model call in 3 of 3 runs (exit 0, only the `session` event); in 1f it was followed by another flag and the
  model was called; pirun-next builds `-p --freehand --mode json ...` (`test-pirun.sh:76`), also followed by a flag.
  The data fit "Pi's parser gives `--freehand` the next bare word as a value" (freehand registers a boolean flag at
  runtime, `src/index.ts:29`, after argv may already be split). Rule: **use `PI_FREEHAND=1` in the lane environment**,
  which freehand 0.2.0 reads directly (`src/index.ts:111`), and never put a bare word right after `--freehand` if the
  flag is used. The M1 `PI_FREEHAND=1` reruns (n=3, 1005 and 818 first-call tokens, identical to the runs without
  freehand) cannot show freehand switched on: its preamble swap should change the prompt, and `m1/raw/` stayed on the
  Mac. So the contract test asserts activation (freehand's preamble present, Pi's default preamble absent, freehand's
  marker written) and records the token size; no claim about freehand's token cost stands until it passes.

Tests first: a contract test that runs the vendored Pi against a fake OmniRoute with the exact launch argv and
environment pirun builds for every rung and fails unless a `message_start` follows the `session` event (this would have
caught the freehand ordering trap) and, on freehand rungs, unless freehand's activation is visible (A11); a pirun test
that the argv contains `--no-skills --offline --no-context-files` and that freehand rungs set `PI_FREEHAND=1`.

## V5. Concurrency: how many Pi runs at once, quota-aware holds, adaptive admission

From the ranked list (REPORT.md section 3, items 1 and 2), prototyped in `lane-perf/pirun-next/`, revised after the
Advisor review (A1, A5, A6, A18-A23).

**How many Pi runs can go in parallel (owner's rule, 2026-12-16 17:46Z):** there is **no fixed or core-count cap**.
The number of Pi runs is set by sustained CPU use and by OmniRoute's per-pool limit only:
* CPU gate: pirun measures real CPU use (busy share of all cores, from `top -l 2 -n 0` on macOS, or `/proc/stat` on
  Linux; not the 1-minute load average, which counts waiting processes and overstated use on 17 Dec), sampled every
  15 s and averaged over the last 3 minutes. New runs stop being admitted while that average is **80% or more** of
  total capacity (800% of 1000% on this 10-core Mac) and start again once it falls **below 70%** (hysteresis, so it
  does not flap). Running lanes are never stopped or paused. Because CPU use lags a start, at most 2 new runs start
  per 15 s sample, so a burst of queued lanes ramps up over about a minute instead of all at once.
* Per-pool limit (the OmniRoute bound, AIMD-t below): each model pool, such as all Ember lanes, starts with **3 runs
  at once**, gains one per 5 busy error-free minutes up to 12, and halves on a capacity error.
* So on this Mac the ceiling is 12 per pool times the pools in use, and the CPU gate is the only Mac-wide limit. Today's
  `pigate 24` and `PICAP` caps are not used by the vendored pirun (the per-pool limit covers OmniRoute).
* Test and build commands inside lanes still go through the heavy shim (2 at a time here) as a safety net; full
  suites do not run on the Mac (testing rule), so it should rarely queue.
Why: the 17 Dec overload came from lanes running test suites (below), not from Pi; Pi starts light (8 at once cost
0.44 s more to first answer than 1, V9) and most of a reviewer lane is waiting for the model (about 89 s to a first
token on Fable). The core-count cap (`clamp(ncpu/2, 2, 6)`, 5 here) and the `PIFREECORES` check are withdrawn (A6 and
the owner's rule). Simulated on the rung-9 workload (`tools/admit_sim_gate.py`): a fixed cap of 4 takes 211 min,
5 takes 170 min, and per-pool AIMD-t with no other cap takes 120 min.

* Holds:
  - A quota error with a reset time holds until the reset plus a pad, bounded by `--max-hold`; the stated reset is an
    upper bound, not a promise (on 16 Dec it said 12:50:39Z and the pool recovered at about 12:11 to 12:19), so a
    held pool is probed every `--hold` seconds and the first success ends the hold (A18).
  - An "all targets skipped" 503 and a refused connection to OmniRoute are capacity holds for `--hold` seconds.
  - Holds are shared per **pool**, keyed by pool identity from the Omni side (I9: which models share an upstream
    account or quota, so the Ember combo and direct Ember share one), not by model string. A success in the pool
    clears the hold (A18).
  - Only the final error of a failed try (rc not 0; `errorMessage` of the last `message_end` or `agent_end`) is
    matched against the hold patterns. Retry events and tool output are never matched, so a lane that finished is
    never filed as a failed try (A1, S1; the prototype greps the whole events file at `pirun.sh:316`).
  - The slot is freed while holding; a hold does not use a try.
  - Defaults (A5): `--hold 300`, `--max-hold 7200`. Two hours covers the 16 Dec Muse outage (1 h 36 m), so the
    lane-084 replay finishes on its own under the defaults, not only under the replay's 5 s / 120 s. Past
    `--max-hold` pirun exits 75 (`quota-exhausted` or `capacity-exhausted`); pirun's own queue requeues an exit-75 lane
    once after a further `--max-hold`, never instantly (no spin), and a second 75 is reported to the driver.
* Admission, gates composed: a new run starts only when its pool's AIMD-t limit has room **and** the CPU gate is open.
  1. Per-pool AIMD-t: start 3, +1 per 5 minutes **in which the pool had a running lane and no capacity error**
     (no growth while idle or holding, so the cap is not back at 12 the moment an outage ends, A22), halve on a
     non-quota capacity error (quota signals go to holds only), max 12 per pool (inside the Omni thread's tested
     72-concurrent ceiling, I6). State lives in `~/.local/state/pirun/pools/<pool>`, written atomically, and resets
     to the start value when it is older than one hour.
  2. CPU gate (above): closed at a 3-minute average of 80% or more of all cores, reopened below 70%, at most 2 starts
     per 15 s sample. The CPU source is a command (`PICPUCMD`, default the platform sampler) so tests can fake it. It
     is checked again **after** the pool slot is taken; if closed, the slot is released and the run waits again
     (A21). Waits are logged `cpu hold` and use no try. A running lane is never stopped by it.
  Slots are given in FIFO ticket order, and `PIPRIO=high` (resumed lanes and the driver's critical path) goes ahead of
  normal tickets (A23).
* CPU evidence (2026-12-17 01:51 Sydney): 15 fix10 queues restarted at once under PICAP 12 gave 12 to 13 Pi agents,
  about 89 Python processes on 10 cores (8 performance, 2 efficiency) and a 1-minute load of 290 to 371, with 76% of
  memory free. The limit was the tests the agents ran (`python3 -m unittest test_platform_guards` parses the whole
  repo), not Pi and not OmniRoute. That is why the CPU gate and the heavy queue, not a count cap, carry the CPU
  protection. The 1-minute load (290 to 371) also shows why load is the wrong signal: it counts runnable processes,
  so it reads many times the core count while CPU use cannot exceed 100% of capacity.
* Heavy-command queue (a safety net, not the plan; testing rule below), rebuilt as a real PATH shim (A19, A20): pirun
  puts the shim dir first on the sandboxed `PATH`; the shim dispatches on its own name (`python3`, `pytest`, `npm`,
  `go`, `cargo` symlinks), finds the real binary on `PATH` minus its own dir, and queues only heavy argv
  (`python3 -m unittest`, `pytest`, `npm test`, `go test`, `cargo test`, configurable). `PIHEAVY` slots default
  `clamp(floor(ncpu / 4), 1, 3)` (2 here). A re-entry guard (`PIHEAVY_HELD=1` in the child's env) lets a nested
  heavy command (`npm test` running `pytest`) run inside its parent's slot instead of deadlocking. The wait is bounded
  (`PIHEAVYWAIT`, default 600 s), after which the command fails with "heavy queue full: push the branch for CI". The
  slot dir is in the sandbox write allowlist (V7), and a slot is reclaimed only when its pid is absent from `ps`, not
  when a sandboxed `kill -0` fails.
  Testing rule (owner, 2026-12-17 03:42 Sydney, made stricter 2026-12-16 17:32Z): CI runs on GitHub CI from a pushed
  branch; bulk or heavy pre-CI testing (full suites, coverage) runs in Claude cloud sessions on the Claude ladders,
  never on the Mac, in Pi lanes or on non-Claude models; the Mac does light testing only. So lane briefs and the
  vendored Pi system prompt say "run only the focused tests for your change; push the branch for the full suite", and
  pirun's brief template carries that line. A `heavy` log line counts in review as a brief violation to fix.
* Replay of the lane-084 outage (REPORT 4.1): old pirun failed both lanes at 11:00Z; pirun-next finished both at
  12:21Z, 10 minutes after the outage ended, with no human rerun, under `--hold 5 --max-hold 120`. The build thread
  reruns the replay under the defaults above and the fixed hold classification (A5). Prototype accepted at 63 of 63
  checks (pirun-next 15fe8d6).
* CPU-aware admission prototype: accepted at 96 of 96 checks (pirun-next d241e27, five TDD cycles); each cycle's red
  reproduced by the orchestrator (`run/P2-review.md`), and the full suite rerun independently in a Claude cloud
  session on 2026-12-16 in the foreground with the faked sandbox: **96 pass, 0 fail** (A7). AIMD-t, the A1 and A18
  hold fixes, the PATH shim and the CPU-use gate (which replaces P2's load-average, free-core and `PICAP` cycles) are not prototyped and are build-thread cycles.

Tests first, one cycle per behaviour: hold only on a failed try's final error (a finished lane whose tool output
contains the pattern is not held, A1); a pool success clears the hold; pool keys from the pool table; exit 75 and one
delayed requeue; the replay under the default hold values; no core-count cap (a faked 2-core machine still admits
per the pool limit); the CPU gate closing at a faked 80% 3-minute average, staying closed at 75%, reopening below 70%,
and at most 2 starts per sample; AIMD-t increase
only while busy, halve, floor, per-pool isolation, shared state under concurrent writers, stale-state reset; CPU
recheck after the slot; FIFO and `PIPRIO` order; shim via a `python3` symlink, nested heavy command at `PIHEAVY=1`,
bounded wait failure, exit code and signals passed through; a test that pirun's brief template contains the
light-tests-only line.

## V6. Resume instead of rerun

Run every lane with a session (`--session-dir`, plus `--session-id` only if the pinned `pi --help` lists it; M1 used
only `--session-dir` and `--continue`, A26), and on a retry or a hold that outlived the process, continue the session
with a short prompt instead of rerunning the brief.
Measured (M1 section 3, n=2): a `--continue` follow-up took 2.35 and 2.95 s and 1405 and 1544 total tokens, against
4.73 and 5.89 s and 2639 and 2725 tokens for a fresh rerun that redoes the work, so about 45% fewer tokens and half
the time on a tiny task. The measurement is weak (A8): n=2, a task far below providers' minimum cacheable size (so
`cacheRead 0` says nothing about caching), and no stop mid tool call. The saving grows with the work a rerun would
redo: for a lane that dies 30 minutes in, the rerun redoes 30 minutes of calls; the resume pays one call carrying the
history. Keep `--no-session` for independent reruns (a new rung after a failed review starts clean with the prior
report).

Safety rules (A24-A26, A14):
* Stopped mid tool call: a session can end on a tool call with no result, which Anthropic-style APIs reject with a
  400 that Pi does not retry. If the first resumed call fails with a 4xx, pirun falls back to a fresh rerun of the
  brief and logs `resume-rejected`. If the stop came before any assistant turn, pirun resends the brief instead of
  "continue".
* Worktree changed between tries: pirun records HEAD and a hash of `git status --porcelain` at the end of each try.
  On a mismatch at resume time, it reruns fresh. A stale `.git/index.lock` is removed only when no process holds it.
  The continue prompt is: "You were interrupted. Run `git status` and `git diff` first, check what is already done,
  then continue the task."
* One writer: the session dir is locked (`mkdir` lock with pid), so a lane restarted by its driver cannot append to
  the same session.
* Limits: at most 2 resumes per lane; no resume after a timeout (exit 124), which means the lane is too big, not
  interrupted; no resume across a Pi version change (V1).
* Retention: session dirs live under the run dir and are deleted with it; pirun keeps them 7 days at most.

Tests first: a pirun test where the fake Pi fails on try 1 and asserts try 2 is launched with `--continue` and the
same session dir; a contract test that SIGKILLs the vendored Pi after `tool_execution_start` against the fake server
and asserts that the resume either succeeds or falls back to `resume-rejected` with a fresh rerun (A8, A24); a
fingerprint-mismatch test; a lock test with two pirun processes on one session; the resume limit and the no-resume
after 124 and across a version change.

## V7. Sandbox and signal isolation

* Keep `sandbox-exec` with a write allowlist per lane: worktree, run dir (including the session dir), tmp, caches,
  and pirun's shared state dirs the shim and gates use (`~/.local/state/pirun/{heavy,pools}`). The agent dir is
  readable but not writable (A16).
* Measured (M1 section 5): SIGTERM to `timeout` (2 of 2) and SIGTERM straight to Pi (1 of 1) both left no surviving
  tool child 10 s later; Pi exits 143 within 0.01 s. From source: Pi's bash tool spawns each command in its own
  process group and print mode's SIGTERM and SIGHUP handlers kill those groups before exiting. So `timeout -k` plus
  SIGTERM is enough for cleanup, and no extra process-group wrapper is needed for normal tool children.
* What M1 did not cover: a tool child that starts its own daemon outside its group, and the stray SIGTERM that killed
  P2a after 32 min on 16 Dec. The second is about who sent the signal, not about cleanup, so it stays an open item
  for the build thread: a shell trap cannot see the sender on macOS, so the check is that every `kill` in Optimax's
  own scripts targets a recorded pid, never a pattern match such as `pkill -f pi`.
* Stop with SIGTERM, never SIGINT or SIGHUP. A script that starts pirun with `nohup ... &` hands it INT and HUP
  already ignored, and bash cannot trap an ignored signal, so those two never reach pirun's cleanup (seen in the P2
  review: both signal checks ran to the 60 s timeout under `nohup`, and pass when run in the foreground). SIGTERM is
  trapped in every launch mode. The build thread adds a test that a `nohup`-started pirun stops cleanly on SIGTERM.

## V8. Defaults per rung

| Rung | `--model` | `--thinking` | `--freehand` |
|---|---|---|---|
| Ember 1.1 Max | `omniroute/ember-1.1-free` | max | yes |
| Haiku High/XHigh/Max | `omniroute/claude/claude-haiku-5-5` | as named | no |
| Sonnet High | `omniroute/claude/claude-sonnet-5-5` | high | no |
| Opus Medium/High/XHigh | `omniroute/claude/claude-opus-5-5` | as named | yes |
| Fable Medium/High | `omniroute/claude/claude-fable-5-2` | as named | yes |
| Codex Terra/Sol/Astra | `omniroute/codex/...` | as named | Sol and Astra yes, Terra no |

(The `--freehand` column follows the owner's rule: above Sonnet/Sol and always for Ember.) Freehand rungs get
`PI_FREEHAND=1` in the environment (V4). The rung table lives in Optimax config, and pirun refuses a run whose model
or thinking level is missing.

## V9. Cold start and rerun cost

Cold start is small. Measured (M1 sections 1, 2 and 6): the first event arrives 0.39 to 0.44 s after launch, and the
first answer of a one-word task ends at about 2.3 to 2.7 s, most of it model latency. Starting 1, 4 or 8 Pi
processes at once gave median times to first answer of 2.71, 2.87 and 3.15 s (max 3.43 s at 8-way, one 5.7 s outlier at
4-way), so local start-up contention is small at this scale and the CPU problem on 17 Dec came from the tests lanes ran,
not from Pi starting. From today's lanes, the first call is under 16 K tokens, 3 to 11% of a lane's uncached input.
The cost that matters is the rerun (V6).

## 10. Pi / OmniRoute interface points (for the Omni thread; no Omni changes made here)

| ID | What Pi/pirun relies on | Why |
|---|---|---|
| I1 | The error body formats: `429 ... resets at <ISO time>` for a quota limit, and `503 ... all targets were skipped by pre-dispatch filters` when a combo has no usable target. Keep them stable, or give a machine-readable field (`retry_after`, `reset_at`, `reason: quota|capacity|cooldown`). | pirun's hold logic parses them (V5). |
| I2 | A `Retry-After` header on 429 and 503. | Lets the hold use the real wait instead of a fixed `--hold`. |
| I3 | Combo and model names used by the rung table: `ember-1.1-free`, `claude/claude-{haiku,sonnet,opus}-5-5`, `claude/claude-fable-5-2`, `codex/gpt-6.1-terra`, `codex/gpt-6.2-sol`, `codex/gpt-6.2-astra`. Renames need a heads-up. | V8. |
| I4 | The real context window and max output per model (Ember 872 K? Codex 272 K or 872 K?). | V3: one value per model. |
| I5 | The 04:15 job keeps deferring its **OmniRoute** step while pirun is busy (a held slot or an active hold under `~/.local/state/pirun/`) and logs the skip. Until V1 ships, it also defers the Pi and pi-freehand steps. | It upgraded Pi mid-lanes on 16 Dec; an OmniRoute restart under lanes is still a failure after V1 (A13). |
| I6 | The per-pool concurrency the Omni side considers safe (72 heavy requests tested clean) and any per-account caps, so AIMD's max is set below them. | V5. |
| I7 | Which route a compaction summary should use when the lane's own pool is out (for example Haiku for an Ember lane). | V3: summarization failed on the same outage. |
| I8 | Whether `client_session_id` or a similar header lets OmniRoute keep one lane on one account for cache hits. | Cache hit rate fell to 72-82% for some lanes. |
| I9 | Pool identity: which model ids and combos share an upstream account or quota (for example the Ember combo and direct Ember). A small table or an endpoint. | V5 holds and AIMD are keyed by pool (A18). |
| I10 | A readiness or drain signal for OmniRoute restarts (for example `/health` plus a "draining" state), so pirun holds instead of failing during an upgrade. | A13. |
| I11 | A quota/health endpoint per pool, cheaper than a Pi cold start per probe. | A held pool is probed every `--hold` (V5). |
| I12 | Whether OmniRoute retries internally, and how many times. | Avoids stacking OmniRoute retries, Pi's 3 retries and pirun's holds. |
| I13 | Recorded real error bodies and SSE streams (429 quota, 503 skipped, a refused connection, a normal stream), secrets removed. | The fake OmniRoute in the contract tests must match the real one (V1 test c). |

## 11. Open choices

Put to the owner as decision cards on 2026-12-16 (each with a recommended option; answers are recorded here when they
arrive):

1. **How many Pi runs at once** (V5): decided by the owner in words on 2026-12-16 17:46Z (the card was withdrawn):
   no core-count cap; sustained CPU use decides (throttle new starts at 80%+ of all cores, unthrottle below 70%),
   with the per-pool limit (3 to start, up to 12) as the OmniRoute bound.
2. **Hold defaults** (V5): decided by the owner on the card, 2026-12-16 17:47Z: **up to 2 hours**
   (`--hold 300 --max-hold 7200`).
3. **Vendored Pi location and pin bumps** (V1): decided by the owner on the card, 2026-12-16 21:05Z:
   **`~/.optimax/vendor`, bumped only by Optimax PRs**, with his note in words (21:05Z): Optimax ships **no Pi
   binaries**, only a pinned version. At plugin install it asks the user whether to use their existing Pi or keep a
   separate Pi install under Optimax; for the separate install it downloads the pinned binaries during install. V1 now
   describes both modes.
4. **Resume (V6) in 0.7.7**: decided by the owner on the card, 2026-12-16 17:47Z: **resume in 0.7.7**, behind the V6
   contract and safety tests.
5. **pirun-next adoption**: decided by the owner on the card, 2026-12-16 17:48Z: **pirun-next (15fe8d6 + d241e27) is the
   base of the 0.7.7 vendored pirun**. The 0.7.7 build thread does the A1, A18-A22 fixes and the CPU-use gate there
   test-first. Superseded in part at 17:49Z: the owner asked for all Pi-side optimizations live on his Mac now, so a
   live pirun built and tested in the cloud has run there since 18:21Z (source in PR 70, deploy log in PR 69).

Decided here, not carded (reasons in `run/A1-decisions.md`): AIMD max 12 per pool; `PIHEAVY` 2 and its 600 s wait;
priority classes (normal, high); AIMD state location and one-hour reset; Node-major pin; session retention 7 days;
CI on Linux runners with the faked sandbox plus one macOS smoke. Summarization fallback route: asked of the Omni
thread (I7), not the owner.
