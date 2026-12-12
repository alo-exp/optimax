# pirun

`pirun` is the one launcher for headless Pi runs. A harness launcher sets up what is its own (the model, the profile, the sandbox profile and the prompt) and hands the run itself to `pirun`, so fixes to the run step land in one place.

```
pirun --out PREFIX --timeout SECS --sandbox PROFILE --cwd DIR --agent-dir DIR --model SPEC --thinking LEVEL
      --prompt TEXT [--report EXTRACT.py] [--retry-on ERE [--tries N] [--backoff SECS]] [--pi BIN]
      [-- EXTRA PI FLAGS...]
```

It takes a Pi slot, then runs `pi -p EXTRA... --mode json --agent-dir DIR --no-session --model SPEC --thinking LEVEL TEXT` from `DIR`, under `timeout` and `sandbox-exec`, with stdin from `/dev/null`.

## What it writes

| File | Contents |
| --- | --- |
| `PREFIX.events.jsonl`, `PREFIX.stderr` | pi's output |
| `PREFIX.model` | one `slot ...` line per try, appended after the launcher's own header line |
| `PREFIX.try<k>.events.jsonl` | the events of a try that was retried |
| `PREFIX.report.md` | the `--report` script's output, also after a kill |
| `PREFIX.stop` | JSON record of when and why the run ended |
| `PREFIX.exit` | the exit code, written last |

`.exit` and `.stop` are written on every ending: a finished run, a timeout, a launch failure, TERM, INT or HUP (pi's process group is stopped, then killed after 10 s), and SIGKILL of `pirun` itself, which a small detached watcher covers.

The `.stop` reasons are `finished`, `cut-off-length`, `cut-off-aborted`, `model-error`, `error`, `timeout`, `launch-failed` and `killed` (with the signal). The record also has the start and end times, the number of tries, the last event type, the last assistant `stopReason` and any OmniRoute `finalError`.

## Slots and retries

At most `PICAP` runs (default 4) share one slot directory, `PISLOTS` (default `~/.local/state/pirun/slots`). The lock format is the same as `pislot.sh`, so older launchers and `pirun` can share one directory. A slot whose owner is gone is reclaimed.

With `--retry-on '"finalError":"503'`, a try whose events match is retried after a backoff (default 4 tries, 120 s, doubling). The slot is freed during the backoff.

## Install and test

```bash
ln -sfn "$PWD/tools/pirun/pirun.sh" ~/.local/bin/pirun
tools/pirun/test-pirun.sh
```

The test uses a fake `pi` and takes about 30 seconds.
