# M1 — Pi 1.10.0 settings/flags: cost, start-up time and robustness (measured)

- Binary: `/opt/homebrew/bin/pi` → `../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js` (Pi 1.10.0)
- Agent dir for every measured run: `/Users/shafqat/projects/optimax/lane-perf/run/agent` (passed as `--agent-dir`, never edited)
- Model for measured runs: `--model omniroute/ember-1.1-free --thinking max` (Ember entry in this agent dir: `contextWindow 872000`, `maxTokens 128000` — only those fields read)
- Measurement method: every run is `-p --mode json`; wall time is measured by `scripts/measure.py` with `time.monotonic()` from `Popen` to process exit, and to the `message_end` event with `message.role == "assistant"` as streamed. Each run's events are in `raw/<label>.jsonl` with timing in `raw/<label>.meta.json` (+ empty `raw/<label>.stderr.txt` unless noted). Reproducers are under `scripts/`.
- "System prompt bytes": in Pi 1.10.0 JSON mode the system message is `message.content` (empty string here) plus `message.sections` (dict of strings). I report **chars** = `len(content) + sum(len(section) for section in sections.values())`. All sections here are ASCII, so chars == UTF-8 bytes for these runs. Tool schemas in `toolsAdded` are **not** counted in that number (they are reported separately), because the brief asks for "system message content plus sections".
- "First assistant message usage": usage from the first `message_end` with `role == "assistant"` (the preceding `message_start` carries a zero placeholder usage and is ignored). `cacheWrite` was `0` in every measured run.
- Timing caveat: `wall_exit_s` and `first_assistant_message_end_s` differ by only ~0.01 s in these tiny runs, so "to first message_end" is effectively the whole run; start-up (to first streamed line) is ~0.39–0.44 s for baseline-like runs and is in each `.meta.json` as `first_line_s` / `records`.

**Measured pi run count (accounting). Precisely: Item 1: 18, Item 2: 3, Item 3: 1 create + 2 fresh + 2 resume = 5, Item 5: 3 completed signal runs (`timeout_sigterm_r1`, `direct_sigterm`, `timeout_sigterm_r2`) plus 1 aborted first attempt whose events file `raw/item5_timeout_sigterm.jsonl` is retained and labelled as crashed, Item 6: 13. Total pi processes started for measurement = 18+3+5+4+13 = **43**. (The initial probe `item1a_baseline_r1` is one of the 18, not extra.)

---

## 1. Prompt size and first-call tokens by flag set (n=3 each)

Exact commands (common prefix; prompt is the last argument):

```
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --no-session [EXTRA] "Reply with the single word OK."
```

| Set | EXTRA |
|---|---|
| a baseline | *(none)* |
| b freehand | `--freehand` |
| c no-context | `--no-context-files` |
| d no-skills | `--no-skills` |
| e no-extensions | `--no-extensions` |
| f combo | `--freehand --no-context-files --no-skills` |

Runner: `python3 scripts/measure.py --manifest scripts/manifest_item1.json`

### 1a baseline (`raw/item1a_baseline_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1a_baseline_r1` | 2.164 | 2.156 | 1738 | 1 ['bash'] | 1005 | 0 | 0 | 70 | 1075 | `raw/item1a_baseline_r1.jsonl` |
| `item1a_baseline_r2` | 2.432 | 2.424 | 1738 | 1 ['bash'] | 1005 | 0 | 0 | 46 | 1051 | `raw/item1a_baseline_r2.jsonl` |
| `item1a_baseline_r3` | 2.408 | 2.401 | 1738 | 1 ['bash'] | 121 | 884 | 0 | 19 | 1024 | `raw/item1a_baseline_r3.jsonl` |
Median wall 2.408 s · median to first assistant `message_end` 2.401 s · median system chars 1738 · median first-call `input` 1005 · median first-call `totalTokens` 1051 (n=3).
Sections (every run): `preamble 717 + skills 846 + model 118 + cwd 57 = 1738` chars, `content 0`; tools `[bash]`; plus a `custom` message `pi-lean-ctx-guidance` (104 chars, not counted above).

**Conclusion (1a): baseline system prompt is 1738 chars with 1 tool (`bash`, via lean-ctx extension); first-call total ~1024–1075 tokens, wall median 2.408 s.**

### 1b `--freehand` (`raw/item1b_freehand_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1b_freehand_r1` | 0.41 | — | — | — (no `message_start`) | — | — | — | — | — | `raw/item1b_freehand_r1.jsonl` |
| `item1b_freehand_r2` | 0.413 | — | — | — (no `message_start`) | — | — | — | — | — | `raw/item1b_freehand_r2.jsonl` |
| `item1b_freehand_r3` | 0.42 | — | — | — (no `message_start`) | — | — | — | — | — | `raw/item1b_freehand_r3.jsonl` |
Median wall 0.413 s · median to first assistant `message_end` — s · median system chars — · median first-call `input` — · median first-call `totalTokens` — (n=3).
All three runs contain **only** the `session` event and exit 0 in ~0.41 s; `stderr` is empty. No system message, no assistant message — so first-call tokens cannot be measured in this mode (see note below).

**Conclusion (1b): `--freehand` produces no model call at all in `-p --mode json` here (3/3 runs, exit 0, session event only) — cost/start-up numbers for it are therefore "no call", not a saving.**

> Why 1b (and the freehand part of 1f's label) is surprising — read before recommending: `--freehand` is **not a Pi core flag**. `pi --help` lists it under "Extension CLI Flags" from the installed package `@seandavi/pi-freehand` (referenced by absolute path in this agent dir's `settings.json` `packages`). Its source (`~/.pi/agent/npm/node_modules/@seandavi/pi-freehand/src/index.ts:111,128-141`, outside m1/agent-dir, read-only) activates on `session_start` when the flag is set and swaps `systemPromptOptions.customPrompt` in `before_agent_start`. In `-p --mode json` these runs never reached `before_agent_start`/any model call. I did **not** spend extra runs trying interactive/TUI or other modes: the brief fixes `-p --mode json` for measured runs, so the honest measured result is "no call in the measured mode". The combo set 1f below *did* call the model — see its note.
>
### 1c `--no-context-files` (`raw/item1c_nocontext_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1c_nocontext_r1` | 1.829 | 1.822 | 1738 | 1 ['bash'] | 1005 | 0 | 0 | 24 | 1029 | `raw/item1c_nocontext_r1.jsonl` |
| `item1c_nocontext_r2` | 2.173 | 2.166 | 1738 | 1 ['bash'] | 121 | 884 | 0 | 138 | 1143 | `raw/item1c_nocontext_r2.jsonl` |
| `item1c_nocontext_r3` | 2.023 | 2.015 | 1738 | 1 ['bash'] | 121 | 884 | 0 | 85 | 1090 | `raw/item1c_nocontext_r3.jsonl` |
Median wall 2.023 s · median to first assistant `message_end` 2.015 s · median system chars 1738 · median first-call `input` 121 · median first-call `totalTokens` 1090 (n=3).
Sections identical to baseline (1738 chars) in all 3 runs — no `AGENTS.md`/`CLAUDE.md` content was being loaded from this cwd in the first place, so the flag is a no-op here.

**Conclusion (1c): `--no-context-files` changes nothing measurable in this cwd (1738 chars, same tools, wall median 2.023 s vs 2.408 s baseline — within run-to-run noise).**

### 1d `--no-skills` (`raw/item1d_noskills_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1d_noskills_r1` | 1.97 | 1.963 | 892 | 1 ['bash'] | 818 | 0 | 0 | 55 | 873 | `raw/item1d_noskills_r1.jsonl` |
| `item1d_noskills_r2` | 1.842 | 1.835 | 892 | 1 ['bash'] | 818 | 0 | 0 | 50 | 868 | `raw/item1d_noskills_r2.jsonl` |
| `item1d_noskills_r3` | 1.887 | 1.879 | 892 | 1 ['bash'] | 818 | 0 | 0 | 19 | 837 | `raw/item1d_noskills_r3.jsonl` |
Median wall 1.887 s · median to first assistant `message_end` 1.879 s · median system chars 892 · median first-call `input` 818 · median first-call `totalTokens` 868 (n=3).
Sections: `preamble 717 + model 118 + cwd 57 = 892` (the 846-char `skills` section is gone); tools still `[bash]`.

**Conclusion (1d): `--no-skills` removes exactly the 846-char skills section (1738→892 chars) and ~187 first-call input tokens (1005→818 uncached); wall median 1.887 s.**

### 1e `--no-extensions` (`raw/item1e_noextensions_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1e_noextensions_r1` | 1.577 | 1.571 | 3258 | 4 ['read', 'bash', 'edit', 'write'] | 1910 | 0 | 0 | 17 | 1927 | `raw/item1e_noextensions_r1.jsonl` |
| `item1e_noextensions_r2` | 1.792 | 1.785 | 3258 | 4 ['read', 'bash', 'edit', 'write'] | 2 | 1908 | 0 | 20 | 1930 | `raw/item1e_noextensions_r2.jsonl` |
| `item1e_noextensions_r3` | 2.295 | 2.288 | 3258 | 4 ['read', 'bash', 'edit', 'write'] | 2 | 1908 | 0 | 18 | 1928 | `raw/item1e_noextensions_r3.jsonl` |
Median wall 1.792 s · median to first assistant `message_end` 1.785 s · median system chars 3258 · median first-call `input` 2 · median first-call `totalTokens` 1928 (n=3).
Sections: `preamble 126 + tools 274 + rules 589 + docs 1239 + skills 855 + model 118 + cwd 57 = 3258` chars; tools `[read, bash, edit, write]` (4); **no** `custom` lean-ctx message. Note first-call `input` medians are distorted by cache hits (r2/r3 show `input 2 + cacheRead 1908`) — compare `totalTokens` (~1928) instead.

**Conclusion (1e): `--no-extensions` *increases* the measured system prompt (1738→3258 chars) and first-call total (1051→1928 tokens) because the lean-ctx extension's compact prompt/tool-mask is disabled and stock Pi tools/prompt return; wall median 1.792 s is slightly lower despite the larger prompt.**

### 1f `--freehand --no-context-files --no-skills` (`raw/item1f_combo_r*.jsonl`)

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools offered (`toolsAdded`) | input | cacheRead | cacheWrite | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|---|
| `item1f_combo_r1` | 2.58 | 2.573 | 892 | 1 ['bash'] | 62 | 756 | 0 | 42 | 860 | `raw/item1f_combo_r1.jsonl` |
| `item1f_combo_r2` | 2.066 | 2.059 | 892 | 1 ['bash'] | 818 | 0 | 0 | 104 | 922 | `raw/item1f_combo_r2.jsonl` |
| `item1f_combo_r3` | 2.491 | 2.483 | 892 | 1 ['bash'] | 62 | 756 | 0 | 84 | 902 | `raw/item1f_combo_r3.jsonl` |
Median wall 2.491 s · median to first assistant `message_end` 2.483 s · median system chars 892 · median first-call `input` 62 · median first-call `totalTokens` 902 (n=3).
Sections: `preamble 717 + model 118 + cwd 57 = 892` — identical to 1d (`--no-skills` alone); the lean-ctx `custom` message is present, tools `[bash]`. Unlike 1b, these runs **did** call the model.

**Conclusion (1f): combo is indistinguishable from `--no-skills` alone (892 chars, median total 902 tokens); `--freehand` and `--no-context-files` added nothing measurable on top — but 1b shows freehand-alone does not call the model in this mode, so treat 1f as no-skills-with-inert-extras, not as evidence freehand works.**

> Cache-read warning for all of §1: `input` vs `cacheRead` flips between runs (e.g. baseline r3: `input 121 + cacheRead 884` vs r1 `input 1005 + cacheRead 0`, same `totalTokens` ~1024–1075). Never compare raw `input` alone across flag sets; use `totalTokens` (and system chars) — this report does. `output` varies with `--thinking max` reasoning length even for OK (14–138 tokens seen).

## 2. `--offline` (n=3 with, vs baseline n=3 without)

Commands: baseline is §1a; offline adds `--offline`:

```
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --no-session --offline "Reply with the single word OK."
```

Runner: `python3 scripts/measure.py --manifest scripts/manifest_item2.json`

| Run | wall exit (s) | to first asst `message_end` (s) | system chars | tools | input | cacheRead | output | totalTokens | Events |
|---|---|---|---|---|---|---|---|---|---|
| `item2_offline_r1` | 2.258 | 2.25 | 1738 | 1 ['bash'] | 121 | 884 | 39 | 1044 | `raw/item2_offline_r1.jsonl` |
| `item2_offline_r2` | 1.882 | 1.871 | 1738 | 1 ['bash'] | 121 | 884 | 40 | 1045 | `raw/item2_offline_r2.jsonl` |
| `item2_offline_r3` | 2.441 | 2.433 | 1738 | 1 ['bash'] | 121 | 884 | 58 | 1063 | `raw/item2_offline_r3.jsonl` |
Median wall 2.258 s · median to first assistant `message_end` 2.25 s · median system chars 1738 · median first-call `input` 121 · median first-call `totalTokens` 1045 (n=3). Baseline median (§1a): wall 2.408 s, first-end 2.401 s. Offline system prompt/tools identical (1738 chars, `[bash]`).

What `--offline` disables (from `pi --help` + source, installed package `/opt/homebrew/lib/node_modules/@earendil-works/pi-coding-agent/`):

- Help text: `--offline  Disable startup network operations (same as PI_OFFLINE=1)` (`dist/cli/args.js:379`).
- `dist/main.js:501-505`: sets `PI_OFFLINE=1` and `PI_SKIP_VERSION_CHECK=1` for the process.
- Version check: `dist/utils/version-check.js:36-37` returns immediately when `PI_OFFLINE` is set; `checkForNewPiVersion` (`dist/utils/version-check.js:65-66`) is only invoked from interactive mode (`dist/modes/interactive/interactive-mode.js:951`), so in `-p` mode this check was not on the critical path anyway.
- Model catalog refresh: `dist/main.js:854` skips the background `modelRuntime.refresh(...)` in RPC mode when offline (print mode does not do that refresh there).
- Package/tool downloads: `dist/core/package-manager.js` (`isOfflineModeEnabled()`, multiple call sites e.g. lines 910, 1063, 1134, 1346, 1393, 1829) skips installs/updates; `dist/utils/tools-manager.js:297` skips downloading `fd`/`ripgrep` binaries when offline.
- It does **not** disable model calls (all 3 offline runs completed normally) and does not change the system prompt or tools in these runs.

**Conclusion (2): `--offline` shows no measurable start-up gain in `-p` mode here (median wall 2.258 s offline vs 2.408 s baseline, overlapping ranges 1.882–2.441 vs 2.164–2.432); its value is robustness (no version-check/catalog/package network on startup), not speed.**

## 3. Session resume vs rerun

Create (1 run, session kept under `m1/sessions/item3/`):

```
mkdir -p work3 sessions/item3
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --session-dir /Users/shafqat/projects/optimax/lane-perf/m1/sessions/item3 "Use the bash tool to create a file notes.txt with exactly 5 lines: alpha, beta, gamma, delta, epsilon (one per line). Then use bash to count lines with wc -l notes.txt and reply with the count."
```

Runner: `scripts/run_item3_create.py`. Result: `work3/notes.txt` has the 5 lines (`alpha…epsilon`, `wc -l` = 5); session file `sessions/item3/2026-12-16T15-20-36-295Z_01a27f70-eac6-7665-a510-9e8c5d21b3cf.jsonl` (5704 bytes at create; snapshot copy `raw/item3_create_session_snapshot.jsonl`).

Fresh rerun (n=2, `--no-session`, same create prompt + follow-up appended):

```
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --no-session "Use the bash tool to create a file notes.txt with exactly 5 lines: alpha, beta, gamma, delta, epsilon (one per line). Then use bash to count lines with wc -l notes.txt and reply with the count. How many lines are in notes.txt?"
```

Resume (n=2 sequential `--continue`, follow-up only):

```
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --session-dir /Users/shafqat/projects/optimax/lane-perf/m1/sessions/item3 --continue "How many lines are in notes.txt? Reply with just the number."
```

Runners: `scripts/make_item3_manifest.py` + `scripts/measure.py --manifest scripts/manifest_item3_fresh.json`; `scripts/run_item3_resume.py`.

| Run | wall (s) | to first asst end (s) | asst calls (msg_end) | **first-call input** | **first-call cacheRead** | first-call output | first-call total | **sum totalTokens** | sum input | sum cacheRead | Events |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `item3_create` | 8.811 | 6.526 | 2 | 1048 | 0 | 217 | 1265 | 2621 | 1284 | 1012 | `raw/item3_create.jsonl` |
| `item3_fresh_r1` | 5.893 | 3.808 | 2 | 1056 | 0 | 248 | 1304 | 2639 | 2320 | 0 | `raw/item3_fresh_r1.jsonl` |
| `item3_fresh_r2` | 4.727 | 2.573 | 2 | 44 | 1012 | 309 | 1365 | 2725 | 1314 | 1012 | `raw/item3_fresh_r2.jsonl` |
| `item3_resume_r1` | 2.357 | 2.35 | 1 | 1310 | 0 | 95 | 1405 | 1405 | 1310 | 0 | `raw/item3_resume_r1.jsonl` |
| `item3_resume_r2` | 2.95 | 2.943 | 1 | 1335 | 0 | 209 | 1544 | 1544 | 1335 | 0 | `raw/item3_resume_r2.jsonl` |
Notes: resume runs emit **no** system `message_start` in `--mode json` (history is replayed from the session file; the system message lives in `sessions/item3/…jsonl` as a `message` entry with `role: system`), so §1's system-char extraction returns `—` for resume — this is an events-format fact, not a missing prompt. Resume r2 continues the same session after r1 (history includes r1's Q&A), so r1/r2 are sequential continuations, not independent branches.

**Conclusion (3): resume saves wall time (~2.35–2.95 s vs fresh 4.73–5.89 s, because it skips the create+bash+count tool round-trip) and total tokens for the follow-up task (1405/1544 vs fresh 2639/2725, ≈45% fewer), but the single resumed call itself carries the full replayed history (`input 1310/1335`, `cacheRead 0` — *more* uncached input than a fresh first call's 44–1056), so resume is cheaper end-to-end here only because the fresh path must redo the work; it does not make the follow-up call's prompt smaller.**

## 4. Pi's own retry and compaction behaviour (from installed source)

Package root: `/opt/homebrew/lib/node_modules/@earendil-works/pi-coding-agent/` (`/opt/homebrew/bin/pi` → `dist/bundle/cli.js`). Line numbers below are from the non-bundled `dist/` files (grep-verified this session); the `pi-ai` retry classifier lives in the nested dependency `node_modules/@earendil-works/pi-ai/dist/utils/retry.js` inside the same package. Items 4a–4c were **not** measured with live failing-provider runs (no fault-injection harness; the brief asks for source reading here) — the classifier was additionally executed directly under `node --input-type=module` importing the installed `isRetryableAssistantError` (no pi run, no model call).

### 4a. Automatic retry settings, defaults, retryable errors, backoff

Agent-level retry settings (`settings.json` → `retry.*`), defaults in `dist/core/settings-defaults.js:19-27` and schema in `dist/core/settings-schema.js:40-48`, accessor `dist/core/settings-manager.js:726-733` (`getRetrySettings()`):

| Key | Default | Meaning |
|---|---|---|
| `retry.enabled` | `true` | Agent-level auto-retry on/off |
| `retry.maxRetries` | `3` | Max agent-level retry attempts after the first failure |
| `retry.baseDelayMs` | `2000` | Initial backoff delay |
| `retry.maxAgentDelayMs` | `60000` (`DEFAULT_MAX_AGENT_RETRY_DELAY_MS`, `pi-ai/dist/utils/retry.js:168`) | Cap on agent-level delay |
| `retry.provider.timeoutMs` | *(unset → `httpIdleTimeoutMs`)* | Provider request timeout (`settings-manager.js:757`) |
| `retry.provider.maxRetries` | *(unset; docs `docs/settings.md:136` describe effective default `0`)* | SDK/provider-level retries (`getProviderRetrySettings()`, `settings-manager.js:756-761`; wired in `dist/core/sdk.js:202`) |
| `retry.provider.maxRetryDelayMs` | `60000` | Cap on server-requested delay; `0` disables the cap (`docs/settings.md:137`) |

Backoff: `retryDelayMs(policy, attempt) = min(baseDelayMs * 2^(attempt-1), maxAgentDelayMs)` (`pi-ai/dist/utils/retry.js:169-173`) — with defaults: 2 s, 4 s, 8 s (then capped at 60 s beyond the default 3 retries). Agent loop: `_prepareRetry()` in `dist/core/agent-session.js:3254-3285` increments the attempt, gives up when `attempt > maxRetries`, emits `auto_retry_start {attempt, maxAttempts, delayMs, errorMessage}`, sleeps abortably, and re-runs the turn; `_isRetryableError()` (`agent-session.js:3204-3211`) first excludes context overflow (handled by compaction).

Which errors count: `isRetryableAssistantError(message)` (`pi-ai/dist/utils/retry.js:267-275`) returns true iff `stopReason == "error"` with an `errorMessage` matching `RETRYABLE_PROVIDER_ERROR_PATTERN` (`retry.js:34-166`, case-insensitive) **and not** matching `NON_RETRYABLE_PROVIDER_LIMIT_ERROR_PATTERN` (`retry.js:4-32`). Retryable examples in the pattern: `overloaded`, `rate.?limit`, `too many requests`, standalone status codes `429|500|502|503|504|520|524|525` (not part of a longer number/word), `service virtually unavailable` variants, `server error`, network/timeout/stream-drop wording. Non-retryable (fail-fast) examples: `insufficient_quota`, `quota exceeded`, `billing`, `out of budget`, monthly/Google-allowance limits, Zhipu code `1308`, etc.

Directly executed checks (installed function, this session):

```
"503 Service Unavailable: all targets were skipped" → true
"503 all targets were skipped"                      → true
"Error: 503"                                         → true
"429 Too Many Requests"                              → true
"429 rate limit exceeded"                            → true
"429 insufficient_quota quota exceeded billing"      → false
"all targets were skipped"   (no status code)        → false
```

So: **a 503 whose message contains `503` is retried by Pi itself** (agent-level, up to `retry.maxRetries` = 3 with 2 s/4 s/8 s backoff by default), **including** when the body says "all targets were skipped" — that phrase alone is not in either pattern, the `503` token is what matches. **A plain 429 is likewise retried**, *unless* the message also matches a quota/billing pattern (then it fails fast by design). Caveat: classification is purely textual on `errorMessage`; if OmniRoute's 503 reaches Pi without the digits `503` (or the 429 without `429`/`rate limit`/`too many requests`), Pi will **not** retry it. Provider-level (`retry.provider.maxRetries`) retries are a separate SDK layer and default off/unset — do not enable them casually (`docs/settings.md:139` warns they delay Pi's own quota/error handling).

### 4b. Compaction settings, trigger, summarization model, retry of summarization

Settings (`settings.json` → `compaction.*`), defaults in `dist/core/settings-defaults.js:8-12`, schema `dist/core/settings-schema.js:11-18`, resolver `dist/core/settings-manager.js:675-705`:

| Key | Default | Meaning |
|---|---|---|
| `compaction.enabled` | `true` | Automatic compaction on/off |
| `compaction.reserveTokens` | `16384` | Headroom kept free; trigger threshold (below) |
| `compaction.keepRecentTokens` | `20000` | Approx. recent tokens retained unsummarized after the cut |
| `compaction.modelOverrides` | *(none)* | Per-model `reserveTokens`/`keepRecentTokens`, keyed by exact `"<provider>/<modelId>"` (`settings-schema.js:18-22`) |

Resolution order per field (independently): `compaction.modelOverrides["<provider>/<modelId>"][field]` → `compaction[field]` → built-in default (`settings-manager.js:675-695`, comment at 698). Same defaults duplicated in `dist/core/compaction/compaction.js:54-58` (`DEFAULT_COMPACTION_SETTINGS`) and `docs/settings.md:76-79`.

Trigger: `shouldCompact(contextTokens, contextWindow, settings)` = `contextTokens > contextWindow - reserveTokens` (`compaction.js:171-177`). `contextTokens` comes from `calculateContextTokens(usage)` (`compaction.js:64-66`: `totalTokens` or input+output+cacheRead+cacheWrite) on the last valid assistant message, with estimate-based fallbacks (`estimateContextTokens`, `compaction.js:105-130`; projected-context estimate when edits/compaction invalidate usage, `compaction.js:136-169`). Dispatch lives in `dist/core/agent-session.js:2547-2666` (`_checkCompaction`): (1) overflow error / recoverable length → compact-and-retry-once, (2) successful response already over window → compact without retry, (3) threshold crossed → compact without retrying the completed response. Manual `/compact` uses the same generator via `agent-session.js:2387-2513`.

Which model summarizes: the **current session model** (the `_runDefaultCompaction(preparation, model, …)` argument is `this.model`, `agent-session.js:2361-2366`; auto path `agent-session.js:2677-2735`), after virtual-model routing/auth resolution in `_getSummarizationRequestAuth()` (`agent-session.js:292-320`) — i.e. a virtual selection (e.g. `omniroute/ember-1.1-free` resolved to a physical model) summarizes with the resolved physical model, with the session's thinking level. There is no separate "compaction model" setting in 1.10.0 other than switching the session model itself. Summary requests use `cacheRetention: "none"` (`compaction.js:483-488`).

Is the summarization call retried on a 503? **Yes — same policy.** Every summarization goes through `completeSummarization()` (`compaction.js:474-496`), described as "Shared choke point for every compaction/branch-summary summarization call", which wraps the single LLM call in `retryAssistantCall(produce, retry, …)` (`pi-ai/dist/utils/retry.js:220-261`) using `this.settingsManager.getRetrySettings()` (`agent-session.js:2365`, also branch summary at 3510/3735). So a retryable 503/429 during summarization gets up to `retry.maxRetries` (default 3) attempts with the same exponential backoff, emitting `summarization_retry_scheduled/attempt_start/finished` (`agent-session.js:3218-3236`); deterministic/quota errors and aborts fail immediately. After exhaustion, `generateSummaryWithUsage()` throws (`compaction.js:535-538`) and auto-compaction surfaces `Auto-compaction failed: …` without retrying the turn (`agent-session.js:2773-2785`).

### 4c. Compaction when there is no `modelOverrides` entry (Ember, contextWindow 872000)

Nothing breaks and nothing is special-cased: with no `compaction.modelOverrides["omniroute/ember-1.1-free"]` entry, both fields fall back to ordinary `compaction.*` settings if present, else defaults `reserveTokens 16384` / `keepRecentTokens 20000` (`settings-manager.js:690-704`). For Ember (`contextWindow 872000`) the overflow/threshold trigger is therefore at `872000 − 16384 = 855616` context tokens — i.e. with defaults Pi will not even *attempt* compaction until ~98% of the nominal window is used, and will then keep only the most recent ~20k tokens unsummarized. Two consequences worth shipping around: (i) if OmniRoute's effective Ember limit is lower than the declared 872000, Pi's threshold trigger will fire too late (the overflow-error path in `_checkCompaction` is the safety net, and overflow recovery is attempted only once — `agent-session.js:2596-2628`); (ii) the only per-model lever is `compaction.modelOverrides`, which changes *when* Pi compacts and *how much* it keeps — it does not change which model summarizes (still the session/resolved model, §4b) and there is no override key that disables compaction for one model other than the global `compaction.enabled: false`.

**Conclusion (4): by default Pi retries transient agent failures 3× (2 s→4 s→8 s, cap 60 s) including textual 503s (even "all targets were skipped") and plain 429s — but not quota/billing 429s, and not bare phrases without a status token; compaction triggers at `contextWindow − 16384` keeping ~20k recent tokens, summarizes with the current/resolved session model, and that summarization call is retried under the same retry policy; a missing Ember `modelOverrides` entry simply means those defaults apply against the declared 872k window (trigger ≈855,616 tokens).**

## 5. Signal isolation (n=2 via `timeout`, + n=1 direct)

Commands (per case; `timeout` is `/usr/bin/timeout`):

```
# A (n=2): timeout -k 5 25 pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --no-session --model omniroute/ember-1.1-free --thinking max "Use the bash tool to run: sleep 300; then reply DONE"
# B (n=1): same pi command without the timeout wrapper
```

Method (`scripts/run_signal2.py`): start in background, poll the events file until `tool_execution_start` for `bash` appears, snapshot `pgrep -fl sleep`, send `SIGTERM` (to the `timeout` pid in A, to the `pi` pid in B), wait for outer exit (≤12 s), wait until 10 s after the signal, re-snapshot, probe each pre-signal pid with `kill(pid, 0)`, then `SIGKILL` only our own exact survivors. (`ps` is blocked by the sandbox — `/bin/ps: Operation not permitted` — so `pgrep -fl sleep` + `kill(pid,0)` is the process listing used; an exact survivor is a process whose command is exactly `sleep 300`. A first combined attempt `scripts/run_signal.py` crashed on the blocked `ps` call; its partial events are retained as `raw/item5_timeout_sigterm.jsonl` (9 lines, no tool start, no meta) and counted in the run total, but no conclusion is drawn from it.)

| Case | outer pid | bash start seen after | exact `sleep 300` pid before signal | SIGTERM to | outer exit | outer exit time | exact survivors 10 s after | pre-signal pid alive after? | Events/meta |
|---|---|---|---|---|---|---|---|---|---|
| `timeout_sigterm_r1` | 88739 | 2.83 s | [89784] | 88739 | 143 | 0.01 s | [] | {'89784': False} | `raw/item5_timeout_sigterm_r1.jsonl`, `raw/item5_timeout_sigterm_r1.meta.json` |
| `timeout_sigterm_r2` | 91752 | 2.83 s | [91823] | 91752 | 143 | 0.01 s | [] | {'91823': False} | `raw/item5_timeout_sigterm_r2.jsonl`, `raw/item5_timeout_sigterm_r2.meta.json` |
| `direct_sigterm` | 90814 | 2.42 s | [90922] | 90814 | 143 | 0.01 s | [] | {'90922': False} | `raw/item5_direct_sigterm.jsonl`, `raw/item5_direct_sigterm.meta.json` |

Detail: in all 3 completed cases the bash tool ran `sleep 300…` with `timeout: 400` (see `tool_execution_start` in each events file); the wrapper bash (`/bin/bash -c sleep 300; …`) and the exact `sleep 300` child were both present before the signal, both gone 10 s after, and `kill(pid,0)` confirms the exact pids no longer exist. No leftovers needed killing (`killed_own_sleep_pids: []`); post-cleanup `pgrep` snapshots (`raw/item5_pgrep_*_postcleanup.txt`) are also empty. Exit `143 = 128+15` (SIGTERM) in ~0.01 s in every case.

Why (source): Pi's bash tool spawns the shell `detached` (own process group) and tracks its pid (`dist/core/tools/bash.js:80-95`, `trackDetachedChildPid`); print mode registers SIGTERM/SIGHUP handlers that call `killTrackedDetachedChildren()` then dispose and exit 143/129 (`dist/modes/print-mode.js:34-55`); `killProcessTree()` on macOS SIGSTOPs then SIGKILLs the whole group (`dist/utils/shell.js:263-285`). In case A, SIGTERM to `timeout` terminates its child (pi), whose handler then kills the tracked shell group — hence nothing survived there either. Note the asymmetry this does *not* prove: a grandchild that double-forks/setsid's away or ignores SIGKILL-able group membership could still escape; plain `sleep 300` in the tracked group does not.

**Conclusion (5): neither SIGTERM-to-`timeout` (2/2) nor SIGTERM-direct-to-pi (1/1) left a surviving `sleep 300` 10 s later — Pi's print-mode SIGTERM handler kills the tracked bash process group, so signal isolation for normal tool children is sound in this build.**

## 6. Concurrency start-up cost (groups of 1, 4, 8 simultaneous starts; 13 runs)

Command per run (baseline flags, tiny prompt), all in a group started together:

```
/opt/homebrew/bin/pi -p --mode json --agent-dir /Users/shafqat/projects/optimax/lane-perf/run/agent --model omniroute/ember-1.1-free --thinking max --no-session "Reply with the single word OK."
```

Runner: `python3 scripts/measure.py --manifest scripts/manifest_item6_conc<N>.json --concurrent` (threads launch `Popen` back-to-back; each thread times from its own spawn, so times are per-process, not from a common barrier — spawn stagger is sub-ms to a few ms and included below as part of the measurement).

| Group | Run | wall exit (s) | to first asst `message_end` (s) | Events |
|---|---|---|---|---|
| 1 | `item6_conc1_i1` | 2.72 | 2.711 | `raw/item6_conc1_i1.jsonl` |
| 4 | `item6_conc4_i1` | 2.63 | 2.62 | `raw/item6_conc4_i1.jsonl` |
| 4 | `item6_conc4_i2` | 3.122 | 3.114 | `raw/item6_conc4_i2.jsonl` |
| 4 | `item6_conc4_i3` | 5.713 | 5.705 | `raw/item6_conc4_i3.jsonl` |
| 4 | `item6_conc4_i4` | 2.621 | 2.612 | `raw/item6_conc4_i4.jsonl` |
| 8 | `item6_conc8_i1` | 2.957 | 2.946 | `raw/item6_conc8_i1.jsonl` |
| 8 | `item6_conc8_i2` | 3.259 | 3.25 | `raw/item6_conc8_i2.jsonl` |
| 8 | `item6_conc8_i3` | 3.437 | 3.429 | `raw/item6_conc8_i3.jsonl` |
| 8 | `item6_conc8_i4` | 3.271 | 3.261 | `raw/item6_conc8_i4.jsonl` |
| 8 | `item6_conc8_i5` | 3.217 | 3.207 | `raw/item6_conc8_i5.jsonl` |
| 8 | `item6_conc8_i6` | 2.895 | 2.885 | `raw/item6_conc8_i6.jsonl` |
| 8 | `item6_conc8_i7` | 2.942 | 2.933 | `raw/item6_conc8_i7.jsonl` |
| 8 | `item6_conc8_i8` | 3.097 | 3.088 | `raw/item6_conc8_i8.jsonl` |
- conc1: n=1, values [2.711], **median 2.711 s, max 2.711 s**
- conc4: n=4, values [2.62, 3.114, 5.705, 2.612], **median 2.867 s, max 5.705 s**
- conc8: n=8, values [2.946, 3.25, 3.429, 3.261, 3.207, 2.885, 2.933, 3.088], **median 3.147 s, max 3.429 s**

**Conclusion (6): median time-to-first-message-end rises only modestly with simultaneous starts (1: 2.711 s [n=1] → 4: 2.867 s → 8: 3.147 s) and the max stays ≤3.43 s at 8-way except one 5.705 s outlier at 4-way — local start-up contention is small at this scale; generation/queueing latency dominates.**

## Recommendations (vendored 0.7.7 Pi configuration)

Marked **measured** (evidence in `raw/` this session) or **from source** (installed 1.10.0 source/docs; no live fault-injection).

| Item | Ship this | Why | Basis |
|---|---|---|---|
| 1a baseline prompt | Keep lean-ctx extension prompt/tool-mask as the baseline (do not strip extensions to "save tokens") | Baseline is 1738 chars / 1 tool (`bash`) / ~1051 first-call total tokens; stripping extensions (`--no-extensions`) *enlarges* prompt to 3258 chars / 4 tools / ~1928 tokens | measured (§1a, §1e) |
| 1b/1f freehand | **Do not ship `--freehand` in `-p --mode json` automation until its no-call behaviour is understood/fixed upstream** | Alone it made no model call in 3/3 print-mode runs; in combo it was inert vs `--no-skills` alone | measured (§1b, §1f) |
| 1c context files | `--no-context-files` optional (defence-in-depth), expect no saving in clean cwds | Byte-identical prompt/tools with/without in this cwd; still prevents stray `AGENTS.md`/`CLAUDE.md` surprises in other cwds | measured (§1c) |
| 1d skills | Ship `--no-skills` for unattended/vendored runs unless a skill is explicitly needed | Saves 846 system chars and ~187 first-call input tokens per call, every call; no other observed effect | measured (§1d) |
| 2 offline | Ship `--offline` (or `PI_OFFLINE=1`) | No measured speed gain/loss in print mode, but removes version-check/catalog/package/tool-download network from startup — deterministic, hermetic starts | measured + from source (§2) |
| 3 sessions | Prefer `--continue` resume for follow-ups on the same task; use fresh `--no-session` only for independent reruns | Resume follow-up cost 1405/1544 total tokens & 2.35/2.95 s vs fresh redo 2639/2725 & 4.73/5.89 s; but resumed call prompt still replays full history (`cacheRead 0` here) — don't expect cache savings without provider caching | measured (§3) |
| 4a retry | Ship defaults (`retry.enabled true, maxRetries 3, baseDelayMs 2000, maxAgentDelayMs 60000`); leave `retry.provider.maxRetries` unset/0; do not rely on Pi retrying bare "all targets were skipped" text without a `503`/`429` token | Textual classifier retries 503/429-with-token (executed proof), fails fast on quota/billing; backoff 2/4/8 s | from source (§4a) |
| 4b compaction | Ship defaults (`enabled true, reserveTokens 16384, keepRecentTokens 20000`) **plus** an explicit per-model override for Ember sized to OmniRoute's *effective* limit, not the declared 872k (see next row) | Summarization uses current/resolved model and is retried under the same policy; trigger is `window − reserveTokens` | from source (§4b) |
| 4c Ember override | Add `compaction.modelOverrides: {"omniroute/ember-1.1-free": {reserveTokens: <effectiveWindow headroom>, keepRecentTokens: 20000}}` once the effective Ember window is known; until then treat declared-872k trigger (≈855,616) as "compaction may fire too late" | No entry ⇒ defaults vs 872k; overflow path is single-shot recovery | from source (§4c) |
| 5 signals | Rely on `timeout … pi -p …` + SIGTERM for worker cleanup; no extra process-group wrapper needed for normal bash-tool children | 0 survivors in 3/3 signal cases; Pi kills tracked detached shell group on SIGTERM (exit 143) | measured + from source (§5) |
| 6 concurrency | Cap simultaneous Pi workers at 8 without start-up penalty concerns; investigate outliers (>5 s) as provider latency, not local contention | Median 2.71→2.87→3.15 s for 1/4/8; max 3.43 s at 8-way | measured (§6) |

## Caveats / not measured

- No live 503/429 fault injection, no compaction actually triggered (would need ~856k tokens of context), no `--freehand` measurement outside `-p --mode json`, no interactive/TUI or RPC mode timings, no cost in money (`usage.cost.total` was 0 / `totalFromProvider false` via this provider — token counts are the cost proxy).
- All §1/§2/§6 runs share one agent dir, one cwd, and back-to-back execution against the same provider pool; `cacheRead` hits vary run-to-run, and `--thinking max` output/reasoning length varies even on "OK". Medians over n=3 (n=2 in §3, n=1 group in §6) are indicative, not tight estimates.
- Nothing in `run/agent` was edited; no OmniRoute admin/settings APIs were called; no secrets/emails were printed (verified by scan of `raw/`+`scripts/` for email-like strings and `apiKey`/`Authorization`/`Bearer` keywords — zero hits). Emails, had any appeared, would be masked as `<email>`.

## Addendum (2026-12-17 03:58 Sydney, orchestrator): the 1b freehand result was an argument-order artifact

`measure.py` put `--freehand` before the positional prompt. Pi then ran with no prompt (session event only, exit 0).
The same command with the prompt first and `--freehand` after it called the model normally (checked once by hand),
which is the order live pirun lanes use. Remeasured with `PI_FREEHAND=1` and no flag (`scripts/manifest_item1_fix.json`,
`raw/item1g_*`, `raw/item1h_*`, n=3 each): first-call input 1005 tokens (same as 1a baseline) and 818 with
`--no-context-files --no-skills` (same as 1d). Wall to first answer 2.5 to 2.9 s. So recommendation 1b/1f changes to:
freehand is safe in `-p --mode json` when the prompt comes first or `PI_FREEHAND=1` is used, and it adds no prompt tokens.
