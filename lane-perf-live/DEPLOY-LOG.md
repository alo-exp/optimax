# Pi optimizations: live deploy on the Mac (2026-12-16, UTC)

Source: commit cdd890da (branch claude/project-thread-vfaj01), folder `lane-perf-live/`, checked out detached at
`~/projects/optimax/.wt-pideploy` (verified with `git log -1`). Nothing was stopped; the running PR 65 ladder
(`ladder-pr65/go-r1e.sh`) keeps the old pirun file it already opened, because `pirun-wt` was not edited.
Only light checks ran on the Mac: one tiny smoke plus one freehand on/off pair (three ~1-5K-token Ember calls),
and the 36 unit tests of the upgrade job (0.015 s).

## Step 1 — compaction overrides in agent dirs (18:21:10Z)

All 14 agent dirs were dry-run first. Seven needed overrides. Before the real run I took my own backup of each
settings.json (`settings.json.predeploy-20261216T182110Z`), because fix_compaction.py skips its own backup when an
older `settings.json.bak-*` exists.

| Agent dir | Added |
|---|---|
| ~/.pi/agent | 3: openrouter/meta/muse-ember-1.1:free, muse-code/muse-ember-1.1, ember-1.1-free |
| sessions/kr-pi/profiles/orchestrator | 1: codex/gpt-6.2-sol |
| sessions/kr-pi/profiles/worker-ember | 4: free-first, ember-1.1-free, codex/gpt-6.2-sol, codex/gpt-6.1-terra |
| sessions/kr-pi/profiles/worker-executor | 1: codex/gpt-6.2-sol |
| sessions/kr-pi/profiles/worker-reviewer | 1: codex/gpt-6.2-sol |
| lane-perf/run/agent | 4: free-first, ember-1.1-free, codex/gpt-6.2-sol, codex/gpt-6.1-terra |
| live-test-076/c4run/ladder6/prof-gpt-base | 2: codex/gpt-6.2-sol, codex/gpt-6.1-terra |
| pi-profiles/{executor,executor-claude,reviewer,reviewer-claude}, lane-perf/run/{agent-advisor,agent-claude}, live-test-076/c4run/fix8/pe-Claude | 0 (already covered) |

Checks: every settings.json (all 14) parses as JSON; a second dry-run reports "would add 0" everywhere. **PASS**

Rollback (per changed dir): `cp -p DIR/settings.json.predeploy-20261216T182110Z DIR/settings.json`

## Step 2 — new pirun (18:21:23Z)

- Rollback target (old `readlink ~/.local/bin/pirun`): `/Users/shafqat/projects/optimax/pirun-wt/tools/pirun/pirun.sh`
- Installed `~/.local/share/pirun-live/cdd890d/{pirun.sh,piheavy.sh}` (+x, byte-identical to cdd890d) and swapped
  the symlink atomically (`ln -s … .pirun.new && mv -f`).
- (a) `bash -n ~/.local/bin/pirun`: **PASS**
- (b) `top -l 2 -n 0 -s 1`: second line "46.80% idle", so busy = 53.2%; pirun's own sampler awk printed 57.5 on its
  own run a few seconds later. Parses. **PASS**
- (c) Smoke (18:21:38Z → 18:21:43Z, pi-profiles/executor, Ember, `-- --freehand`): exit 0; s1.stop reason
  "finished" (tries 1, holds 0); s1.model `slot …/slots/s2`; assistant text "OK"; no "unknown option" in stderr
  (one line: pi's warning that model id ember-1.1-free is not in that profile's models.json, so it is used as a custom
  id). First call input tokens: 1699. **PASS**
  - Freehand in that smoke: **not active**. pi-profiles/executor has `"packages": []` and no pi-freehand installed, so
    nothing reads PI_FREEHAND there (this was already so with the old pirun, which passed `--freehand` on argv).
  - To verify the new PI_FREEHAND=1 path I ran one extra pair on lane-perf/run/agent (which loads pi-freehand by path),
    ended 18:22:47Z: with `-- --freehand` first input 809 tokens, without 4735 tokens; both exit 0, "finished", text "OK",
    no "unknown option". Freehand's custom prompt took effect through the environment. **PASS**
- (d) `~/.local/state/pirun/`: cpu.gate, cpu.samples, pools/, slots/, starts.
  - cpu.samples: `1797445298 67.3`, `1797445357 42.3`; cpu.gate: `open`; pools/ember: `3 1797445301 0 1797445363`
    (cap 3, no errors); slots s1, s6–s12 held by the running ladder (old pirun), s2 freed after the smoke.
  - Finding (low, for 0.7.7): the first run left an empty `starts.tmp.63237`. In `start_ok` (and the same pattern in the
    cpu.samples refresh), `awk … "$f" > "$f.tmp.$$" && mv` skips the mv when `$f` does not exist yet, so the temp
    file stays. It happens once per new state dir and is harmless; I removed that one file (my run made it).

Rollback: `ln -s /Users/shafqat/projects/optimax/pirun-wt/tools/pirun/pirun.sh ~/.local/bin/.pirun.new && mv -f ~/.local/bin/.pirun.new ~/.local/bin/pirun`

## Step 3 — upgrade job files (18:23:08Z)

- Backups: `~/.local/share/omni-autoupgrade/{autoupgrade.py,test_autoupgrade.py}.bak-20261216T182308Z`
- New files copied as *.new (mode kept), then `mv -f` over; byte-identical to cdd890d; syntax OK.
- `python3 -m unittest test_autoupgrade`: Ran 36 tests in 0.015s, OK. **PASS**
- The job was not run and launchd was not touched; the plist still runs `omni-autoupgrade/autoupgrade.py` at 04:15.

Rollback: `cd ~/.local/share/omni-autoupgrade && cp -p autoupgrade.py.bak-20261216T182308Z autoupgrade.py && cp -p test_autoupgrade.py.bak-20261216T182308Z test_autoupgrade.py`

## Other findings (not fixed here)

- Freehand never loads for pi-profiles/{executor,executor-claude,reviewer,reviewer-claude},
  sessions/kr-pi/profiles/{orchestrator,worker-executor,worker-reviewer}, lane-perf/run/agent-claude and
  live-test-076/c4run/fix8/pe-Claude: their settings.json `packages` list has no pi-freehand. Runs on those dirs that
  pass `--freehand` get the plain prompt. If those lanes are meant to be freehand, add
  `~/.pi/agent/npm/node_modules/@seandavi/pi-freehand` to their `packages` (decision for the owner/cloud thread).
- pi-profiles/executor's models.json has no `ember-1.1-free` entry (pi warns and uses it as a custom id), so it gets
  no contextWindow/maxTokens from that file and fix_compaction could add no override for it there.

Both worktrees (`.wt-pideploy`, `.wt-pilive`) are left in place.

---

# Batch 2: cba04d8 (2026-12-16, 18:46–18:53Z)

Source: `claude/project-thread-vfaj01` at `cba04d8c56955220a16554d788425887e194b5fa`, in the detached worktree
`.wt-pideploy2`. New since cdd890d: PATH shims (python3, pytest, npm, go and cargo queue through piheavy.sh), a
bounded heavy wait (exit 75 after 600 s), resumable sessions under `AGENT_DIR/pirun-sessions`, one pirun per `--out`
(a lock dir), the empty-tmp-file fix in `start_ok` and the cpu.samples refresh, and fix_compaction.py `--model` and
`--ensure-freehand`. Before the install I reviewed the diff for rm, kill and write paths, and checked that Pi 1.10.0
takes `--session-dir` and `--continue`.

## Step 1: pirun with shim (18:46:47Z)

- Copied `pirun.sh`, `piheavy.sh` and `shim/` to `~/.local/share/pirun-live/cba04d8/` with `cp -a`. Both scripts are
  byte-identical to the worktree and executable; `bash -n` passes for each; `shim/{cargo,go,npm,pytest,python3}` are
  symlinks to `../piheavy.sh`.
- Swapped `~/.local/bin/pirun` atomically (`ln -s` to `.pirun.new`, then `mv -f`). It was
  `~/.local/share/pirun-live/cdd890d/pirun.sh` and is now `~/.local/share/pirun-live/cba04d8/pirun.sh`. The cdd890d
  copy is kept.

Rollback: `ln -s ~/.local/share/pirun-live/cdd890d/pirun.sh ~/.local/bin/.pirun.new && mv -f ~/.local/bin/.pirun.new ~/.local/bin/pirun`

## Step 2: freehand and the Ember compaction override in 9 dirs (18:47:20Z)

- Command: `fix_compaction.py --ensure-freehand ~/.pi/agent/npm/node_modules/@seandavi/pi-freehand --model omniroute/ember-1.1-free=872000 <dirs>`.
  The dry run first said "would add 1: omniroute/ember-1.1-free; freehand would be added" for every dir.
- Dirs: pi-profiles/{executor,executor-claude,reviewer,reviewer-claude},
  sessions/kr-pi/profiles/{orchestrator,worker-executor,worker-reviewer}, lane-perf/run/agent-claude and
  live-test-076/c4run/fix8/pe-Claude. Each gained
  `compaction.modelOverrides["omniroute/ember-1.1-free"] = {reserveTokens 131072, keepRecentTokens 20000}`, and
  pi-freehand was added to its `packages`.
- pi-freehand's hooks all return early unless `PI_FREEHAND=1` or `--freehand` is set, so loading it changes nothing
  for runs that don't ask for it.
- Backups:
  - `settings.json.predeploy-20261216T184720Z` in every dir (mine).
  - `settings.json.bak-20261217T054721` in lane-perf/run/agent-claude, made by the script because the dir had no
    `.bak-*` yet (its timestamp is local time).
- Checks: all 9 files parse as JSON, each has the override and freehand, and a second dry run reports
  "would add 0: -; freehand already loaded" for all 9. **PASS**
- models.json was not touched. pi-profiles/executor still has no Ember entry in models.json; with this override it
  now compacts like the other Ember dirs.

Rollback (per dir): `cp -p settings.json.predeploy-20261216T184720Z settings.json`

## Step 3: smoke checks

- (a) `pirun ... --agent-dir lane-perf/run/agent --model omniroute/ember-1.1-free --thinking low --prompt "reply with OK" -- --freehand`
  (out prefix under `/private/tmp/pirun-smoke2/`): exit 0, reason "finished", 1 try, final text "OK". A session dir
  `a-2808540553/` (one `.jsonl`) was created under `lane-perf/run/agent/pirun-sessions/`, and the `a.lock` dir was
  removed at the end. The CPU gate held the start from 18:47:53Z to 18:52:25Z (busy 83%, threshold 80), then gave
  slot s13. **PASS**
- (b) `~/.local/share/pirun-live/cba04d8/shim/python3 -c 'print(1)'` printed `1`, rc 0. **PASS**
- (c) `pirun` with no arguments printed the usage text and exited 2. **PASS**
- No `*.tmp.*` file was left in `~/.local/state/pirun/` (the batch 1 empty-tmp finding is fixed).

The running PR 65 ladder was not stopped; its rungs pick up the new pirun at their next launch. `.wt-pideploy2` is
left in place.
