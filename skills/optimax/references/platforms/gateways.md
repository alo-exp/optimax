# Gateways

## Gateways (Pi, OmniRoute)

A helper run through the Pi coding agent (`pi -p`) and an OpenAI-compatible gateway such as OmniRoute is outside the host ladder: Optimax cannot read what the provider applied, and a gateway can drop or rewrite the reasoning effort without saying so. Treat such a lane as report-only. It is never learning-eligible, and it is never submitted to `assess` with `verified: true`.

Set the effort with `--thinking` on an exact model id whose `models.json` entry has `compat.supportsReasoningEffort: true`, plus a `thinkingLevelMap` string for the level. Do not rely on an alias whose name carries the effort (`claude/claude-opus-5-xhigh`): a suffix does not set the effort. When the provider has `supportsReasoningEffort: false` and the model entry does not override it, Pi sends no `reasoning_effort` at all, the gateway runs its default effort, and Pi's own log still records a `thinkingLevel`. Pi offers `xhigh` and `max` only when the map gives a string for them, and hides a level whose map value is `null`.

Before every Pi or gateway dispatch, run the read-only preflight. Exit 7 means Pi cannot send that effort for that model: do not dispatch that lane (pick one of the `alternatives` it lists, or run without a claimed effort and report requested-only).

```sh
python3 -I -B /path/to/optimax/scripts/receipt.py pi-preflight --provider PROVIDER --model MODEL_ID --thinking LEVEL
```

It reads `$PI_CODING_AGENT_DIR/models.json` (else `~/.pi/agent/models.json`; `--models-json` overrides) and prints `{check, status, provider, model_id, thinking, sent_effort, supports_reasoning_effort, supports_source, warnings, models_json}`. It never prints `apiKey`, `headers` or any other provider field, and never opens `auth.json`. `status` `warn` lists `level_remapped`, `effort_support_unknown` (neither the model nor the provider sets `supportsReasoningEffort`) and `effort_suffix_alias` (the id ends in an effort word; `kimi-k3-max` is a real model name, so this is a warning only). Disclose a warning. Only exact ids from `models.json` are checked.

Dispatch with the exact model id and `--thinking`, and keep the Pi session: do not pass `--no-session`, and give each lane its own `--session-dir` when you can. After the lane ends, report what it asked the gateway for:

```sh
python3 -I -B /path/to/optimax/scripts/receipt.py pi --session-file SESSION.jsonl [--gateway-log APP.log]...
python3 -I -B /path/to/optimax/scripts/receipt.py pi --session-id SESSION_ID [--sessions-dir DIR]
```

Receipt levels, lowest first:

1. Requested-only: nothing recorded beyond what the Orchestrator asked for.
2. Gateway-attested request: the Pi session shows one model and one thinking level, and every inbound gateway request line for that model in the session's time window (5 s slack each side) carries the same `effort=`. It shows what Pi sent and the gateway received. It does not show what the provider applied.
3. Host-effective receipt: what `receipt.py claude` and `receipt.py codex` return (see Receipts).

`pi` exit 0 prints `{level: "gateway-attested-request", verified: false, host, gateway, attested_model_id, attested_effort, client_thinking_level, upstream_model_id, execution_id, record_count, gateway_request_count, source_path, gateway_paths, note}`. It has no `effective_*` keys on purpose. `execution_id` is `pi-<session id>`. `upstream_model_id` is the right side of the gateway's `<model> → <upstream>` routing lines in the window when they all agree, else `null`. Exit 4 means the effort was not sent or cannot be attributed: report "effort not sent or not attributable", not "xhigh". Any other nonzero exit is requested-only.

If a prepared run exists for the lane, you may close it with `assess` using `verified: false`, `effective_model_id` and `effective_effort` copied from `attested_model_id` and `attested_effort`, and the real review score. Replay then excludes it as `unverified` (and as `receipt_mismatch` when it differs from the reservation), under the 0.7.5 and 0.7.6 controllers alike. A lane with no prepared run is reported only, and nothing is written. A gateway lane is never learning-eligible because: it attests a request, not an applied setting; there is no shared key between a Pi session and a gateway record (Pi's response id is a constant and the gateway stores no client session id), so the check is a universal claim over a time window and a model; the ledger has no field that could mark a gateway row, so a `verified: true` row would look host-effective forever; and Pi's prompt, tools and request translation differ from the host's own helper.

Pi's `responseModel` and `responseId` read `keepalive` behind OmniRoute streaming, so `receipt.py pi` never reads them: take the model from the gateway's records. The gateway log is read as a stream (it can be tens of MB); the default is `~/.omniroute/logs/application/app.log`, and `--gateway-log` can be repeated for rotated files.

Observed on Pi 1.7.0 and OmniRoute on 2026-12-04. The `models.json`, session and `app.log` formats can change. This is local evidence, not provider authentication.
