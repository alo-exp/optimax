# 0.7.7 vendored Pi: recommended configuration (draft)

Status: DRAFT, 2026-12-17 03:55 Sydney. Pi measurements are from `m1/REPORT-M1.md` (Pi 1.10.0, raw events in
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
| Launch | `timeout -k 30 $TO sandbox-exec -f $SB pi -p --mode json --agent-dir $AD --no-session --model M --thinking T [--freehand] PROMPT`, behind `pigate` (24 pi processes) and pirun slots (`PICAP` 12). |
| Retry | pirun: `--retry-on '"finalError":"(503|502|429)' --tries 3 --backoff 120` (doubling). Pi itself: `auto_retry` 3 attempts, 2 s, seen 67 times today on socket errors. |
| Cold start | Boot (slot to session event) about 1.0 to 1.4 s median; first-call input 0.9 K (screening) to 16 K (Fable reviewers). Small next to lane time. |

## V1. Version pin, and living with the 04:15 upgrade job

Recommendation: Optimax vendors its own Pi install and never uses the global one.

* Install Pi and pi-freehand into an Optimax-owned prefix, one directory per version, for example
  `~/.optimax/vendor/pi/<version>/` (`npm i --prefix <dir> @earendil-works/pi-coding-agent@<version>
  @seandavi/pi-freehand@<version>`), with a lockfile committed in Optimax that pins both versions and their integrity
  hashes. pirun gets the binary path from Optimax config (`--pi <vendored path>`), never from `PATH`.
* The 04:15 job keeps upgrading the global Pi for interactive use. It cannot reach the vendored copy because it only
  runs `npm i -g` and `npm i` in `~/.pi/agent/npm`. So the two coexist with no change to the job.
* Optimax moves its pin forward on purpose: a version bump is a normal Optimax change (lockfile + the pinning tests
  below + one smoke lane), released like any other.
* The job and running lanes: today the job can swap the global Pi under running lanes (it did at 10:54Z). With V1 the
  lanes no longer use the global Pi, so this stops mattering for Optimax. One interface point remains (I5): the job
  should still skip the pi-freehand step while any pirun slot is busy, if lanes keep loading freehand from
  `~/.pi/agent/npm`. V1 removes that too by vendoring freehand.
* Why pin at all: Pi's behaviour that pirun relies on (event names `auto_retry_start`, `compaction_end`, `agent_end`,
  `message_end.usage`, the `finalError` format, exit codes) is not a stable public contract. An unplanned upgrade
  mid-run is the failure mode to remove.

Tests first: (a) a pirun test that runs with a `PATH` whose `pi` is a fake that exits 99 and asserts the vendored
binary was used; (b) a lockfile check that the vendored `pi --version` equals the pinned version; (c) a contract test
that runs the vendored Pi against a fake OpenAI-compatible server (no network) and asserts the event names and fields
pirun parses.

## V2. One Optimax agent dir, generated, not hand-copied

Recommendation: ship one agent-dir template in Optimax and generate per-role dirs from it at install time
(`executor`, `reviewer`, `orchestrator`), so the drift above cannot recur. Settings in the template:

* `extensions`: `["-builtin:mcp", "-builtin:codemode", "-builtin:tool-search", "-builtin:llama.cpp"]`, and
  `defaultProjectTrust: "never"` (lanes run unattended; nothing in a repo under review should change Pi's config).
* `packages`: pi-freehand only, from the vendored prefix. pi-lean-ctx and agentmemory: off for lanes. Measured (M1 1a,
  1e): do not strip extensions wholesale to save tokens. The lean baseline was 1738 system chars with one tool (`bash`),
  about 1051 first-call tokens; `--no-extensions` grew it to 3258 chars, 4 tools and about 1928 tokens, because the
  extensions narrow Pi's default tool set. LeanCTX was already removed from `pi-profiles` on 12 Dec.
* `skills: ["!~/.agents/**"]` (keeps user skills out of lanes), `quietStartup: true`.
* The OmniRoute allowlist extension: in the template (lanes must only see OmniRoute models).
* `models.json`: generated from one Optimax model table (id, contextWindow, maxTokens, thinking map), with the API key
  read from the Optimax secret store at generation time and the file written mode 600.

Tests first: a generator test that builds the dirs from the template and asserts byte-equal settings across roles
except the documented role fields; a test that no generated file contains a key outside `models.json`/`auth.json`.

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

Tests first: a test that fails when any model in the table lacks a compaction override; a pirun test where the fake Pi
emits today's failed `compaction_end` and pirun holds instead of failing.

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
* `--freehand`: argument order matters. An extension boolean flag placed before the positional prompt made no model
  call at all in 3 of 3 runs (exit 0, only the `session` event), while the same command with the prompt first called
  the model normally. Today's pirun passes the prompt first and `--freehand` after it, which is why live lanes work.
  The vendored launcher keeps that order, or sets `PI_FREEHAND=1` in the environment instead of passing the flag.
  Remeasured with `PI_FREEHAND=1` (`m1/raw/item1g_*`, `item1h_*`, n=3 each): first-call input was 1005 tokens, the
  same as the baseline, and 818 with `--no-skills`, the same as `--no-skills` alone. So freehand costs no prompt
  tokens in this agent dir, and its value is its tool mask and budget meter, not size. The events do not show
  whether its prompt swap ran, so the contract test above also asserts freehand's activation marker.

Tests first: a contract test that runs the vendored Pi against a fake OmniRoute with the exact launch argv pirun builds
for every rung and fails unless a `message_start` follows the `session` event (this would have caught the freehand
ordering trap); a pirun test that the argv contains `--no-skills --offline --no-context-files`.

## V5. Concurrency: quota-aware holds and adaptive admission

From the ranked list (REPORT.md section 3, items 1 and 2), prototyped in `lane-perf/pirun-next/`:

* Holds: a quota error with a reset time holds until the reset plus a pad (bounded by `--max-hold`); an
  "all targets skipped" 503 is a capacity hold for `--hold` seconds; holds are shared per model pool through a hold
  file so one lane learns for all; the slot is freed while holding; a hold does not use a try.
* Admission: per-pool AIMD with time-based increase (AIMD-t): start 3, +1 per 5 error-free minutes, halve on a 429 or
  capacity 503, max 12 per pool (inside the Omni thread's tested 72-concurrent ceiling and the pigate 24 / PICAP 12
  gates). Simulated on rung 9 (`tools/admit_sim.out`): 120 min with no limit hit vs 258 min at fixed cap 3; 217 min
  and 9 failed calls when true capacity is 4, vs 228 min and 100 failures at fixed 6.
* CPU-aware admission (added 2026-12-17 after the post-restart overload). Evidence: at 01:51 Sydney, 15 fix10 queues
  restarted at once under PICAP 12 gave 12 to 13 Pi agents, about 89 Python processes on 10 cores (8 performance,
  2 efficiency) and a 1-minute load of 290 to 371. Memory was 76% free, so the limit was local CPU from the tests the
  agents run (`python3 -m unittest test_platform_guards` parses the whole repo), not OmniRoute. A count-only cap cannot
  see this. The vendored pirun therefore admits a run only when all three gates pass:
  1. Count gate: `PICAP` defaults to `clamp(floor(ncpu / 2), 2, 6)`, which is 5 on this Mac (the coordinator's 4 to 6
     range). An explicit `PICAP` still wins, but values above `ncpu` are logged as a warning.
  2. Load gate: before taking a slot, wait while the 1-minute load average is above `PILOADMAX` (default `ncpu`) or
     fewer than `PIFREECORES` (default 2) cores are idle, re-checking every 15 s. The wait is logged (`load hold`) and
     does not use a try. A run already holding a slot is never stopped by this gate.
  3. Heavy-command semaphore (a safety net, not the plan; see the testing rule below): test and build commands (`python3 -m unittest`, `pytest`, `npm test`, `go test`,
     `cargo test` and a configurable list) run through a PATH shim inside the sandbox that takes one of
     `PIHEAVY` slots (default `clamp(floor(ncpu / 4), 1, 3)`, so 2 here) from a shared slot dir before it execs the
     real command. Agents keep thinking and editing in parallel, and only the CPU-heavy steps queue.
  Effective admission is the minimum of the per-pool AIMD-t limit, the count gate and the load gate.
  Testing rule (owner, 2026-12-17 03:42 Sydney): CI runs on GitHub CI from a pushed branch; bulk or heavy pre-CI
  testing (full suites, coverage) runs in Claude cloud sessions on the Claude ladders, never in Pi lanes or on
  non-Claude models; only light testing runs on the Mac. So lane briefs and the vendored Pi system prompt say "run
  only the focused tests for your change; push the branch for the full suite", and pirun's brief template carries that
  line. The heavy shim stays only to stop a lane that ignores the rule from overloading the Mac (as the 89 concurrent
  `unittest` processes did on 17 Dec); it queues the step, logs it as `heavy`, and the review counts a `heavy` line
  as a brief violation to fix, not as normal use.
  Tests first, one cycle per behaviour: the default from a faked `ncpu`; the load gate with a faked load source
  (`PILOADCMD`) holding then admitting; the free-core floor; the heavy shim limiting two concurrent fake tests to
  one at `PIHEAVY=1` while a non-heavy command runs at once; and the shim passing the real exit code and signals.
* Replay of the lane-084 outage (REPORT 4.1): old pirun failed both lanes at 11:00Z; new pirun finished both at 12:21Z,
  10 minutes after the outage ended, with no human rerun. Prototype accepted at 63 of 63 checks (pirun-next 15fe8d6).
* CPU-aware admission prototype accepted at 96 of 96 checks (pirun-next d241e27, five TDD cycles). I reproduced each
  cycle's red myself; see `run/P2-review.md`. AIMD-t is not prototyped yet and stays a build-thread cycle.

Tests first: already written for holds (pirun-next cycles 1-2, see `run/P1-review.md`); AIMD gets its own cycle per
behaviour (increase, halve, floor, per-pool isolation, shared state under concurrent writers); a test that pirun's
brief template contains the light-tests-only line.

## V6. Resume instead of rerun

Run every lane with a session (`--session-dir`, `--session-id`), and on a retry or a hold that outlived the process,
continue the session with a short "continue from where you stopped" prompt instead of rerunning the brief.
Measured (M1 section 3, n=2): a `--continue` follow-up took 2.35 and 2.95 s and 1405 and 1544 total tokens, against
4.73 and 5.89 s and 2639 and 2725 tokens for a fresh rerun that redoes the work, so about 45% fewer tokens and half
the time on a tiny task. The resumed call replays the whole history as uncached input (`cacheRead 0` in both runs),
so the saving grows with the work a rerun would redo, not from caching. For a lane that dies 30 minutes in, the
rerun redoes 30 minutes of calls; the resume pays one call carrying the history. Keep `--no-session` only for
independent reruns (a new rung after a failed review, which should start clean with the prior report).

Tests first: a pirun test where the fake Pi fails on try 1 and asserts try 2 is launched with `--continue` and the
same session dir; a contract test that the vendored Pi resumes a session that stopped mid tool call.

## V7. Sandbox and signal isolation

* Keep `sandbox-exec` with a write allowlist per lane (worktree, agent dir, run dir, tmp, caches).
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

(The `--freehand` column follows the owner's rule: above Sonnet/Sol and always for Ember.) The rung table lives in
Optimax config, and pirun refuses a run whose model or thinking level is missing.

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
| I5 | The 04:15 job: with V1 nothing is needed; until V1 ships, skip the Pi and pi-freehand steps while any `~/.local/state/pirun/slots/*` is held, and log the skip. | It upgraded Pi mid-lanes on 16 Dec. |
| I6 | The per-pool concurrency the Omni side considers safe (72 heavy requests tested clean) and any per-account caps, so AIMD's max is set below them. | V5. |
| I7 | Which route a compaction summary should use when the lane's own pool is out (for example Haiku for an Ember lane). | V3: summarization failed on the same outage. |
| I8 | Whether `client_session_id` or a similar header lets OmniRoute keep one lane on one account for cache hits. | Cache hit rate fell to 72-82% for some lanes. |

## 11. Open choices (to the coordinator for cards)

* CPU defaults (new): default `PICAP = clamp(floor(ncpu/2), 2, 6)` (5 here), `PILOADMAX = ncpu`, `PIHEAVY = 2`.
  Recommended: adopt these. The alternative is a fixed `PICAP 4` with no load gate, which is simpler but does not
  adapt to other machines or to load from outside Optimax.

1. Vendored Pi location and who bumps the pin (recommended: `~/.optimax/vendor/pi/<version>`, bumped by an Optimax PR).
2. Whether lanes keep `--no-session` until V6 is proven, or switch with V6 in 0.7.7 (recommended: switch in 0.7.7,
   behind the contract test).
3. AIMD max per pool (recommended: 12, below the Omni thread's 72 tested).
4. Summarization fallback route (recommended: ask the Omni thread, I7).
