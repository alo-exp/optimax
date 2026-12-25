# pirun

`pirun` is the one launcher for headless Pi runs. A harness launcher sets up its own model, sandbox profile and prompt. It then hands the run to `pirun`. Fixes to the run step land in one place.

## Usage

```
pirun --out PREFIX --timeout SECS --sandbox PROFILE --cwd DIR --agent-dir DIR --model SPEC --thinking LEVEL
      --prompt TEXT [--report EXTRACT.py] [--retry-on ERE [--tries N] [--backoff SECS]] [--pi BIN]
      [--hold-on ERE [--hold SECS] [--hold-pad SECS] [--max-hold SECS]] [-- EXTRA PI FLAGS...]
```

`-h` and `--help` print the usage text and exit with code 2.

| Option | Meaning |
| --- | --- |
| `--out PREFIX` | Prefix for every output file. |
| `--timeout SECS` | Kill the run after this many seconds. Must be at least 1 (`>= 1`). |
| `--sandbox PROFILE` | Sandbox profile file passed to `sandbox-exec`. |
| `--cwd DIR` | Work directory for the run. |
| `--agent-dir DIR` | Pi agent directory. |
| `--model SPEC` | Model spec passed to pi. |
| `--thinking LEVEL` | Thinking level passed to pi. |
| `--prompt TEXT` | The prompt text. It is sent on pi's stdin. Pi trims it, so leading and trailing whitespace does not reach the model. |
| `--report EXTRACT.py` | Run this script on the events file to make the report. |
| `--retry-on ERE` | Retry a try when its final lines match this pattern. |
| `--tries N` | Number of tries for `--retry-on`. Default is 4. |
| `--backoff SECS` | First wait before a retry. Default is 120. It doubles each retry. |
| `--pi BIN` | Pi binary. Default is `$PIBIN`, else `pi` on PATH. |
| `--hold-on ERE` | Hold a try when its final lines match this pattern. See Holds. |
| `--hold SECS` | Hold length when no reset time is known. Must be at least 1. Default is 300. |
| `--hold-pad SECS` | Extra seconds after a stated reset time. Default is 15. |
| `--max-hold SECS` | Total hold budget for this run. Default is 7200. |
| `-- EXTRA...` | Extra flags passed through to pi. |

`pirun` then runs, from the working directory, with the prompt sent on pi's stdin:

```
timeout -k 30 SECS sandbox-exec -f PROFILE BIN -p EXTRA... --mode json --agent-dir DIR --session-dir DIR
        --model SPEC --thinking LEVEL   (prompt on stdin)
```

`PIREPORTTO` (default 300) bounds the `--report` extract: past the limit the extract and its children are killed with its process group.

Lean launch is on by default (`PILEAN` default 1). It adds `--no-skills`, `--offline` and `--no-context-files` unless already passed. `--freehand` in the extra flags is not put on argv. It is passed to pi as `PI_FREEHAND=1` in the environment instead.

## What it writes

| File | Contents |
| --- | --- |
| `PREFIX.events.jsonl` | pi's stdout. |
| `PREFIX.stderr` | pi's stderr. |
| `PREFIX.model` | One `slot ...` line per try. The launcher writes its header line first. Default-group env notes also go here, or to stderr when there is no `--out`. |
| `PREFIX.try<k>.events.jsonl` | Events of a try that was retried or held. |
| `PREFIX.report.md` | Output of the `--report` script. It is written even after a kill. Exception: no report.md is written when the run failed before pi started (a usage or launch failure, with no events file); `.exit` and `.stop` are still written. |
| `PREFIX.stop` | JSON record. See below. |
| `PREFIX.exit` | The exit code. It is written last. Its presence means the rest is in place. |
| `PREFIX.lock` | Lock directory. One `pirun` runs per `--out`. |
| `PREFIX.paths` | Absolute `PISLOTS`, `PISTATE` and `PIHOLDS` for this run (one `NAME=value` line each). It is left in place after the run. |
| `PREFIX.child`, if present | The spawned wrapper writes PREFIX.child with pirun's pid and pi's pid before pi starts (atomically, tmp file plus move), and it is emptied when pi ends. The wrapper refuses to start pi if pirun is gone. The watcher uses it if the running `.stop` record has no child yet. |

.exit and .stop are written on every ending. `HUP` `INT` `QUIT` `ABRT` `PIPE` `ALRM` `TERM` `XCPU` `XFSZ` `VTALRM` `PROF` `USR1` `USR2` are trapped. `INT` and `QUIT` are handled even when pirun started with them ignored (bash ignores them for jobs started with `&`): pirun re-execs once with `INT` and `QUIT` reset to default, and `PIPE` and `XFSZ` are reset to default in the same re-exec. Any other signal that was ignored when pirun started stays ignored (for example `HUP` under nohup, or `TERM`). The fault signals `ILL` `TRAP` `EMT` `FPE` `BUS` `SEGV` `SYS` are not trapped: they take the default action, and the watcher records a pirun killed by one as 137, killed, KILL, and stops pi. The stop signals `TSTP` `TTIN` `TTOU` and the discard signals `URG` `CONT` `CHLD` `IO` `WINCH` `INFO` also take the default action: the run stops or carries on and is not ended. For any of these signals, pirun sends `TERM` to pi's process group, then pi is killed after 10 seconds if it has not stopped. When pi ends, pirun also sends `TERM` to anything pi left running in its process group, and `KILL` 2 seconds later. A detached watcher writes `.exit` and `.stop` if `pirun` itself is killed with `SIGKILL`. It also stops pi in that case: it sends `TERM` to pi and kills it after 10 seconds, the same grace as above. The watcher stops the child by its process group, and falls back to signalling the pid itself before that group exists (until `timeout` has made the child a group leader), with the same `TERM`, wait up to 10 seconds, `KILL` sequence.

`.exit`, the `.stop` `exit` field and `pirun`'s own exit code always agree, also when a signal arrives while the report is being written. The exception is a pirun killed by a fault signal or by `KILL`: it has no exit code of its own, and the watcher writes 137 instead.


The `.stop` record is JSON. Fields: `state` (`running`, `ending` or `ended`), `pid`, `started`, `ended`, `exit`, `reason`, `signal`, `tries`, `holds`, `held_secs`, `last_event`, `last_stop_reason`, `final_error`, `report_error`. `report_error` is set only when the report timed out, failed to run or exited non-zero; `.stop` and `.exit` are written either way. With `report_error`, `report.md` holds what the extract printed before it stopped. When a run ends between tries (during a backoff or a hold), the report and `final_error` come from the latest try's events. Apart from that between-tries case, the reason and the `last_*`/`final_error` fields are decided by the LAST try (an empty last try after an earlier try wrote events ends as a launch failure, no report); this is distinct from the ends-between-tries rule above. A running record also has `try`, `child` and `slot`. While a hold is open it also has `hold_start` (epoch seconds) and `hold_cap` (seconds); when no hold is open both are `null`. The ended record has neither `hold_start` nor `hold_cap`. While `ending`, the finalizer releases the slot and writes the report; it can last up to the report bound, and `.exit`, written last, is the signal that the record is final.

## Stop reasons

| Reason | Meaning | Exit |
| --- | --- | --- |
| `finished` | Pi finished. The assistant stopped normally. | 0 |
| `cut-off-length` | Assistant stopped on `length`. | pi's exit code |
| `cut-off-aborted` | Assistant stopped on `aborted`. | pi's exit code |
| `model-error` | Assistant stopped on `error`. | pi's exit code |
| `error` | Pi failed with no model stop reason above. | pi's exit code |
| `timeout` | The timeout fired: 124 or 137 once the bound is reached. The timeout verdict uses elapsed time in milliseconds (at least the timeout in milliseconds), measured from just before the spawn to after `wait` returns 124 or 137. Residual window: `timeout(1)`'s clock starts a little after the start stamp (the spawn of the wrapper, timeout and sandbox-exec), so a 124 from pi itself within about 0.1 s before the bound may be called a timeout. | 124, or 137 if killed at the bound |
| `launch-failed` | Pi never started: 65, 71, 125, 126 or 127 with no events written. The same codes after pi wrote events go through the stop-reason map. For `launch-failed` the record describes the last try only: `last_event`, `last_stop_reason` and `final_error` come from the last try only (so they are `null`/`null`/the last try's stderr text), and no report is written. | 65, 71, 125, 126 or 127 |
| `killed` | A trapped signal ended the run: 128 plus a signal number (129 to 159). The signal name is in `signal`. A pirun killed by a fault signal or by `KILL` is recorded as 137, killed, KILL by the watcher. Other codes are treated like any other pi exit (stop-reason map, else `error`). | 128 plus the signal number, or 137 for a fault signal or `SIGKILL` |
| `quota-exhausted` | A quota reset is beyond the hold budget. | 75 |
| `capacity-exhausted` | The hold budget is used up. | 75 |

## Exit codes

`pirun` exits with the run's exit code. The codes are:

| Code | Meaning |
| --- | --- |
| 0 | Finished. |
| 2 | Usage error. A required option is missing, an option is unknown, or a number is not a whole number. |
| 75 | Hold budget exhausted (`quota-exhausted` or `capacity-exhausted`). The piheavy queue also uses 75. |
| 65 | Launch failed (`sandbox-exec` bad profile), with no events written. |
| 71 | Launch failed (`sandbox-exec` nested or denied), with no events written. |
| 99 | Never made by `pirun` itself. The spawned wrapper exits 99 without starting pi when its parent `pirun` is already gone; the watcher then writes 137 for that run. A pi exit 99 passes through like any other code (reason `error`, or the stop-reason map when pi wrote a stop reason). |
| 124 | Timeout. |
| 125 | Launch failed (including an unusable `PISLOTS` or `PISTATE` that cannot be created, or a lock that cannot be taken at all because its dir cannot be made), or another `pirun` already uses this `--out`. The second run exits at once and touches none of the first run's files. |
| 126 | Launch failed (the command exists but cannot run). |
| 127 | Pi not found. This is also `launch-failed`. |
| 137 | Killed by `SIGKILL` or by a fault signal (the watcher records it; pirun has no exit code of its own), or killed at the timeout bound. |

Other codes pass through from pi. A signal gives 128 plus the signal number.

## Slots and pools

Admission is per model pool, decided by the CPU gate. `PICAP` is ignored. `pirun` logs once in `PREFIX.model` when `PICAP` is set.

An optional hard cap is `PIHARDCAP`. If set, it limits all live slots in `PISLOTS` together, checked under one Mac-wide lock. That lock is taken only by runs that set PIHARDCAP, so the cap holds only among capped runs. For `PISTARTS`, `PIWAIT` and `PIHARDCAP`, a value below 1 counts as 1.

Pools come from the model. The `omniroute/` prefix is dropped. The Ember aliases (`ember-1.1-free`, `*muse-ember*`, and any `muse-code/` model whose name contains `ember`) share pool `ember`. A `PIPOOLS` file of `GLOB POOL` lines can add more pools. Any other model is its own pool, with each non `[A-Za-z0-9._-]` character replaced by `_`.

Each pool has an AIMD-t limit in `PISTATE/pools/<pool>`. A pool starts at `PIPOOLSTART` (default 3) runs at once. It gains 1 per `PIPOOLSTEP` (default 300) seconds while it has a running lane and no recent error. The most is `PIPOOLMAX` (default 12). A `--retry-on` error halves the limit, to at least 1. A hold freezes growth. A pool unused for `PIPOOLIDLE` (default 3600) seconds starts again at `PIPOOLSTART`. A wait for room logs `pool wait <pool> cap=<n>` in `PREFIX.model`. When the pool's lock cannot be taken after an error, the limit is not changed and `pool state not updated: cannot take lock <dir> <time>` is logged in `PREFIX.model`; the run goes on.

Slots are lock directories `PISLOTS/s<n>` with `n` from 1 up, so `s1`, `s2`, and so on. Each holds the owner's pid and pool. They are polled every `PIWAIT` (default 20) seconds. A slot whose owner is gone is reclaimed. The default `PISLOTS` is `~/.local/state/pirun/slots`.

`PISLOTGRACE` (default 5) is the grace in seconds before a stale slot is reclaimed: a slot with no pid is reclaimed only once older than `PISLOTGRACE` seconds, and a slot whose pid is gone is reclaimed at once.

One Python releaser (`finalize`) releases everything a run owns: every slot and lock dir whose `pid` file names the run, every `*.tmp.<pid>` file, and `PREFIX.child`, then the report and `.stop`, then `.exit` and `PREFIX.lock` last. `.exit` is the commit point: a signal after it does not change the exit code, and a second pass only releases. The watcher runs the same release, under a `.reap.<name>` guard per dir, when `pirun` is killed. Three windows remain. A lock dir made before its `pid` file is written is pidless and is taken over by the next run after it ages out. `.reap.*` guard dirs are not released by the releaser and expire by age (`PISLOTGRACE`). A `SIGKILL` before the lock is taken leaves no records.

A reclaim takes a `.reap.<name>` guard dir next to the dir it removes (`$(dirname DIR)/.reap.$(basename DIR)`), re-checks the owner under the guard (it re-reads `DIR/pid` under the guard), and removes the guard when done. If the guard is held, the pass gives up and counts the dir as live.

A slot whose pid cannot be signalled for lack of permission (EPERM, "Operation not permitted") is treated as live; only "No such process" (ESRCH) means the owner is gone.

`pislot.sh` interop: `pislot.sh` shares the `PISLOTS` slot names `s1..sN` but uses its own admission rule. `pirun` counts a pislot-held slot as a live slot. It counts it in the pool total for `PIHARDCAP`, and it takes the next free name. `pislot.sh` ignores the cap and its lock, so the cap holds only among capped `pirun` runs.

### CPU gate

The CPU gate is Mac-wide. State is in `PISTATE` (default `~/.local/state/pirun`). Busy percent of all cores is sampled every `PICPUSTEP` (default 15) seconds. It is averaged over `PICPUWIN` (default 180) seconds. Samples go to `PISTATE/cpu.samples`.

`PISTATE/cpu.samples` and `PISTATE/starts` are kept for one env-independent retention of 86400 seconds by every run, whatever its own `PICPUWIN`/`PICPUSTEP`; values above 86400 are refused with exit 2.

New runs wait while the gate is closed. It closes at an average of `PICPUHI` (default 80) or more. It reopens below `PICPULO` (default 70). At most `PISTARTS` (default 2) runs start per `PICPUSTEP` seconds. It uses no try. A running lane is never stopped by any gate. The CPU gate update runs under cpu.lock.

Every blocking reason logs one line to `PREFIX.model` once per change of reason: a CPU-blocked wait logs `cpu hold busy=<avg>% hi=<PICPUHI> lo=<PICPULO> <now>`, a pool-room wait logs `pool wait <pool> cap=<n> running=<n> <now>`, a `PIHARDCAP`-blocked wait logs `hardcap wait cap=<PIHARDCAP> running=<tot> <now>`, and a `PISTARTS`-blocked wait logs `starts wait max=<PISTARTS> per=<PICPUSTEP>s <now>`. A steady wait logs once; the next line appears only when the blocking reason changes.

On macOS the sample uses `top`. On Linux it uses `/proc/stat`. Tests can set `PICPUCMD` to a command that prints the percent.

## Holds and `--max-hold`

`--hold-on ERE` is like `--retry-on`, but a matching try is a hold, not a retry. It does not use up `--tries`. `--hold-on` wins over `--retry-on` when both match. The Pi slot is free while holding.

Holds are bounded by `--max-hold SECS` (default 7200) total holding time for this run.

If the try's `finalError` says `resets at <ISO-8601 UTC>`, hold until then plus `--hold-pad SECS` (default 15). If that is beyond the hold budget left, end at once with exit 75 and reason `quota-exhausted`. With no reset time, hold `--hold SECS` (default 300), capped by the budget left. If the budget is used up, end with exit 75 and reason `capacity-exhausted`.

A quota hold probes every `--hold` seconds even when the stated reset is later. A success clears the pool hold. A reset time already past holds 1 s.

Holds are shared by every run in the same pool. `PIHOLDS` (default `~/.local/state/pirun/holds`) holds one file per pool. It contains the epoch the hold ends. Writers only move it later, atomically (temp file plus `mv`). The hold write runs under the pool lock. Before every try a run waits out its pool's hold. That wait counts against `--max-hold`. The hold and every admission gate are re-checked when the slot is taken, so a hold or gate that appears during the waits before the slot is taken is not missed.

With no `--hold-on`, `PIHOLDDEFAULT` (default 1) holds on a 429 with `resets at`, and on a 503 `all targets were skipped`. Set `PIHOLDDEFAULT=0` to turn this off.

Only how a failed try ended is matched. That is `finalError`, or an assistant `message_end` with `stopReason` `error`. Tool output is never matched. A retry that later succeeded is never matched.

A hold is logged to `PREFIX.model` as `try K ended on <code>; hold until <ISO> (quota|capacity) <now>`. `<code>` is the leading 3 digits of the try's `final_error`, or `a hold` if it has none. A pool wait is logged as `pool hold until <ISO>; waiting <now>`. A hold or pool wait that would pass `--max-hold` ends the run with exit 75. It is `quota-exhausted` when the try's reset time is too far away. Otherwise it is `capacity-exhausted`. `SIGTERM`, `SIGINT` or `SIGHUP` during a hold ends the run at once.

`.stop` gains `holds` (count) and `held_secs` (total time held). While a hold is open the running record carries `hold_start` (epoch seconds) and `hold_cap` (seconds). If `pirun` is killed during a hold, the watcher credits the open hold up to its cap: `held_secs` gains the time since `hold_start`, capped at `hold_cap`, the same cap rule as a finished hold.

## Retries

`--retry-on ERE`: when the final lines of a try match the pattern and tries are left, the try's events are kept as `PREFIX.try<k>.events.jsonl`. `pirun` retries after a backoff. The default is 4 tries and 120 seconds, doubling. The slot is freed during the backoff.

## Resume

Resume is on by default (`PIRESUME` default 1). Each try runs with `--session-dir AGENT_DIR/pirun-sessions/<name>-<cksum of PREFIX>`. `PISESSROOT` overrides the root. The agent dir is writable in every lane sandbox. The run dir often is not.

A try that failed (not a timeout) after an assistant turn is continued with `--continue` and a short "you were interrupted" prompt only when the try is retried (`--retry-on`) or held (`--hold-on`). It resumes at most `PIMAXRESUME` (default 2) times. Otherwise the brief is rerun fresh. That happens if the git worktree in `--cwd` changed since the try ended. The old session is kept as `<session dir>.try<k>`.

A resumed try that fails with a 4xx (not 429) is logged `resume-rejected`. It is rerun fresh without using a try. `PIRESUME=0` restores `--no-session`.

One `pirun` per `--out`. A second one exits 125 at once. It uses `PREFIX.lock` and touches none of the first one's files.

## PATH shim and `piheavy.sh`

`PIHEAVY` is the heavy-command semaphore size. The default is `clamp(floor(PINCPU/4),1,3)`. It is enforced by `piheavy.sh`.

`pirun` puts its `shim/` dir first on the lane's PATH, unless `PIHEAVYPATH=0`. The shim dir has `python3`, `pytest`, `npm`, `go` and `cargo` links to `piheavy.sh`. Test and build steps then queue while thinking goes on in parallel.

A command is heavy when it matches `PIHEAVYCMDS`. The default matches `python3 -m unittest`, `pytest`, `npm test`, `go test` and `cargo test`. `PIHEAVYCMDS` is a list of phrases separated by commas or newlines; spaces stay inside a phrase (leading/trailing blanks trimmed, empty phrases ignored), and glob characters match literally. A list made only of empty phrases matches nothing (it does not fall back to the defaults). Heavy slots come from `PIHEAVYDIR` (default `~/.local/state/pirun/heavy`). Lock dirs are `h<n>` holding the owner's pid. The wait is bounded by `PIHEAVYWAIT` (default 600) seconds. Then it exits 75.

The shim polls every `PIWAIT` seconds, at least 1. With no args, or a
dash-first first arg, `piheavy.sh` prints a usage line
(`usage: piheavy.sh CMD [ARGS...]`) on stderr and exits 2 at once, before
any slot work. A signal during the slot wait is handled at once: the wait
sleep is interruptible (`sleep & wait`), so TERM/INT/HUP run the trap
immediately instead of after the current poll step elapses.

Only `TERM`, `INT` and `HUP` are forwarded to the child; any other signal takes its default action, the shim dies and the child is not signalled. A slot dir `h<n>` whose owner died is reclaimed by `reap()` (`pid_gone` on the pid file, under the `.reap.<name>` guard; a pidless dir only once older than `PISLOTGRACE`).

A usage failure with `--out` writes `.stop` with reason `launch-failed` and `.exit` 2 (usage failure exit 2). A reused `--out` starts with no earlier `.exit`, `.stop`, report or events: the watcher clears the old record before the run starts (the shell waits for the watcher parent to clear and fork), keeping `.model`. The watcher parent runs in its own process group until it has cleared and forked; if it fails, the run ends 125 launch-failed. A `.exit` counts as this run's commit only when `.stop` is this run's ended record with the same exit. The lock and the watcher are taken before the re-exec, so the old record is cleared before the re-exec and a signal during the re-exec (the python step) is recorded by the watcher as 137, killed, KILL instead of leaving the previous run's `.exit`/`.stop` in place. Ownership is lock pid first, `.stop` second. The finalizer marks `ending` with its pid and the watcher waits for it, so `.exit` and `.stop` always agree. Residual window: a signal before pirun's first line (before the startup trap is installed, and before the lock is taken) kills pirun with the default action and leaves the previous run's records in place; the old records then still belong to the run that wrote them.

Relative `PISLOTS`, `PISTATE`, `PIHOLDS`, `PISESSROOT` and `PIHEAVYDIR` are taken from the caller's directory (the directory `pirun` was started in), not from `--cwd`. `PICPUCMD` runs in `--cwd`.


## Environment

Numeric environment variables must be a whole number of at most 9 digits after removing leading zeros, so `08` is 8 and `0` is 0; anything else (`abc`, `1x`, `-1`, `1.5`, ` 1`, a 20-digit number) is a bad value. An unset or empty variable still means its default. What 0 does is in the table.

| Variable | Default | Policy | Value below 1 |
|---|---|---|---|
| `PIWAIT` | 20 | refuse with exit 2 | counts as 1 |
| `PIPOOLSTART` | 3 | refuse with exit 2 | counts as 1 |
| `PIPOOLMAX` | 12 | refuse with exit 2 | below `PIPOOLSTART` becomes `PIPOOLSTART` |
| `PIPOOLSTEP` | 300 | refuse with exit 2 | used as given (0) |
| `PIPOOLIDLE` | 3600 | refuse with exit 2 | used as given (0) |
| `PICPUHI` | 80 | refuse with exit 2 | used as given (0) |
| `PICPULO` | 70 | refuse with exit 2 | used as given (0) |
| `PICPUWIN` | 180 | refuse with exit 2 | used as given (0); above 86400 refused with exit 2 |
| `PICPUSTEP` | 15 | refuse with exit 2 | used as given (0); above 86400 refused with exit 2 |
| `PISTARTS` | 2 | refuse with exit 2 | counts as 1 |
| `PIHARDCAP` | (none) | refuse with exit 2 | counts as 1 |
| `PIREPORTTO` | 300 | default with a note in `PREFIX.model`, or to stderr when there is no `--out` | 0 gives 300 |
| `PISLOTGRACE` | 5 | default with a note in `PREFIX.model`, or to stderr when there is no `--out` | stays 0 |
| `PIMAXRESUME` | 2 | default with a note in `PREFIX.model`, or to stderr when there is no `--out` | stays 0 |
| `PIHOLDDEFAULT` | 1 | flag: 0 is off | 0 turns it off |
| `PIRESUME` | 1 | flag: 0 is off | 0 turns it off |
| `PILEAN` | 1 | flag: 0 is off | 0 turns it off |

Refuse means a bad value is a usage error before any slot is taken: `<NAME> must be a whole number of at most 9 digits`, exit 2. Default with a note means a bad value uses the default and writes one line to `PREFIX.model`, or to stderr when there is no `--out`: `<NAME>=<value> is not a whole number of at most 9 digits: using <default> <time>`, with `<value>` printed by `printf %q`. Flag means 0 turns it off and any other value leaves it on; flags are not number-checked.

## Install and test

```bash
ln -sfn "$PWD/tools/pirun/pirun.sh" ~/.local/bin/pirun
tools/pirun/test-pirun.sh
tools/pirun/test-fixes.sh
tools/pirun/test-workflow.sh
```

The tests use a fake pi. They take private slot and state dirs under `/private/tmp`. They never use real lanes.
