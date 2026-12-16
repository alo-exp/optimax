# Mac Pi inventory (read-only, redacted)

Snapshot of what is live on the Mac for the Pi lanes, taken 2026-12-16 ~17:53Z, for the vendored-Pi-settings work in
`lane-perf/PLAN-077-pi.md`. Nothing on the Mac was changed, started or stopped to make it.

- `ENV.md`: Pi/node/pi-freehand versions, CPU, load, running Pi/pirun counts, slot dir, where PICAP/PIMAX/PILOAD are set.
- `scripts/`: verbatim copies, named `<source-dir>.<file>`.
  - `live.pirun.sh` (+ `live.test-pirun.sh`, `live.pirun.README.md`): `~/.local/bin/pirun` is a symlink to
    `~/projects/optimax/pirun-wt/tools/pirun/pirun.sh` (branch claude/project-thread-nhbnrh, 6edc273b).
  - `ladder-pr65.pigate.sh`: the only pigate on the Mac (not on PATH; sourced by `ladder-pr65/rung.sh`).
    `lane-perf/run/run?.sh` inline their own pigate loop (no load gate).
  - `ladder-pr65.{rung,lane-pr65,go-r1e,triage}.sh`, `ladder-pr65.sb-pr65.tmpl`: the PR 65 ladder driver running now.
  - `lane-perf-run.run{A,S,H,L}.sh`, `lane-perf-run.rw.tmpl.sb`: lane-perf launchers and their sandbox template.
  - `live-test-076-c4run.pislot.sh`, `live-test-076-ladder6.{launchq.sh,sb.tmpl}`: older slot helper and queue.
  - `omni-autoupgrade.{autoupgrade,test_autoupgrade}.py`, `com.omniroute.autoupgrade.plist`: the daily 04:15 job.
  - There is no `pigate` or `passt` under `~/.local/bin`, and no `*.sb` under `~/.local`, `~/.pi` or `~/.config`:
    lane sandboxes are rendered per run from the templates above.
- `agent-dirs/`: per agent dir, `<path>.settings.json` (secret-like keys masked), `<path>.models-summary.json`
  (provider, api, compat, model ids, contextWindow, maxTokens, reasoning, thinkingLevelMap, input; no apiKey,
  baseUrl or headers), and `<path>.files.txt` (other file names in the dir; auth.json never read).
  Includes the two lane profile sources `live-test-076/c4run/fix8/pe-Claude` and `ladder6/prof-gpt-base`,
  which `lane-pr65.sh` copies per lane.

Redaction: scripts were grepped for key/token/bearer/email patterns (only identifiers matched, nothing masked);
settings had no secret-like keys. auth.json and full models.json were never printed or copied.
