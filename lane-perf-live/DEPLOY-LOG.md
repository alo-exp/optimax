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
