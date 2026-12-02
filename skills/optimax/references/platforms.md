# Platform model selection

Checked 2026-11-07. The Fable 5.2 entry was added in 0.7.1 and is not covered by that check. Interfaces, account access, model versions, and effort support change. At use time, prefer the runtime's actual capability listing and official documentation over this dated snapshot. A skill is instructions; it cannot add a model selector or make unsupported calls possible.

## Shared rules

On each explicit activation, use the bounded [instruction audit](calculator.md#instruction-audit-on-activation) and host semantic review to identify applicable restrictions before selecting helpers. Actual host settings and governing instructions determine applicability; candidate discovery is not proof of loading.

Select helpers from the host's ladder, independently of the Orchestrator model family. A user-selected Claude Orchestrator uses the Claude helper ladders; a Codex Orchestrator uses the Codex helper ladders. Do not mix providers or invoke an external paid API merely because a requested rung is missing.

Resolve the latest available version within Haiku, Sonnet, Opus, Fable, Terra, Sol, or Astra as applicable. Preserve explicit user version pins. Record the exact requested model ID and effort at dispatch, and the verified effective pair only when an actual receipt establishes it. A family alias or a requested setting alone does not prove what ran. Use stable versions unless the user explicitly permits previews. Newer unrelated families do not enter the ladder automatically.

If the runtime exposes only an alias, use it only when official mapping or launch metadata establishes its exact version. If the actual version or effort remains unverifiable, report that limit and exclude the result from performance windows. Do not label inherited defaults as an explicitly selected rung.

Discover model and effort support before launch. For adaptive selection, if a pair is unsupported or inaccessible, skip upward to the nearest supported rung and report a capability fallback. A user-directed fixed rung instead blocks when unsupported: no upward substitution. If none exists, report the exact blocker. A transient network failure is not evidence that a rung is unsupported. A later availability change must not rewrite previous decisions. For adaptive runs, start a fresh epoch when the resolved version changes; report-only fixed reviews never receive a controller epoch.

Select model and effort on the **helper invocation or helper definition**. Never use a session-wide `/model`, `/effort`, global environment override, or parent config edit to simulate per-helper settings. Avoid persistent agent-definition changes unless necessary and authorized. Do not reuse a resumed helper if its retained model/effort would differ from the newly selected rung.

Use [native-mode integration](native-modes.md) for direct, Codex native, and Claude Ultracode stage contracts. Native-mode labels do not select models. Apply [the two-branch fixed-review contract](calculator.md#fixed-review-and-dispatch-limits): policy enabled with a valid matching pre-dispatch adaptive reservation follows existing adaptive eligibility rules. An unmatched fixed review, or one run when the policy is off, uses supported host dispatch and the ordinary durable report-only path, with no controller run/epoch or adaptive assessment even with a later receipt. Prepare adaptive runs through the durable controller; report-only fixed reviews need no fabricated reservation. For either branch apply only fields accepted by the actual interface, preserve host controls and existing adaptive history, and obtain an effective receipt when exposed. If the native path lacks supported requested controls for the required pair or has a known conflicting override, use a supported direct helper. Missing effective receipts alone do not block permitted dispatch: disclose requested-only attribution and exclude that result from learning. If neither path can request the pair, report the capability blocker; do not automatically move substantive work to the root. Keep opaque runtime workers outside policy learning and disclose that coverage.

## Trusted ids

The controller's `--session` and `--user` must be real, stable ids; a wrong one silently applies `on` to a phantom session and starts a second ledger file.

- Session id. Claude Code: `$CLAUDE_CODE_SESSION_ID`, which is also the directory name of the session transcript (`~/.claude/projects/<cwd-slug>/<session id>/`). Codex: `$CODEX_THREAD_ID`. Read the variable with a shell command; do not guess a similar name.
- User id. `$OPTIMAX_USER` when set. Otherwise the stable id already recorded for this project: the `<user>` part of an existing `model-perf/<user>-model-perf.csv`, or the user id named in the hook context or by `activation.py resolve`.
- Never invent an id (for example `claude-session-…`) and never fall back to `id -un`, `$USER` or another OS user name. If an id cannot be established, ask the user before running `on` or `prepare`.

## Claude

The target families are Haiku 5.5, Sonnet 5.5, Opus 5.5, and Fable 5.2, or their latest available successors within the same family. The Fable family is the logical `fable` family: its current target is Claude Fable 5.2, with the API identifier `claude-fable-5-2` and the Agent-tool alias `fable`. Resolve actual API/provider identifiers from the runtime; do not construct IDs from marketing names. Examples documented for Anthropic include `claude-opus-5-5`; gateways and cloud providers can use deployment identifiers instead.

Activation hook: Claude Code auto-discovers the plugin's `hooks/hooks.json` and expands `${CLAUDE_PLUGIN_ROOT}` in its command. It registers one read-only `SessionStart` hook (matcher `startup|resume|clear|compact`) that injects fixed context when a standing default applies, and, on resume and compaction when a default is on or the project has a `model-perf/` directory, emits a reminder to re-apply the execution contract. It is not an enforcement hook. Verify live firing, context delivery and `python3` availability on your client before relying on it; this document does not record that verification.

Claude Code supports helper `model` and `effort` fields, with explicit per-invocation effort on supported clients. Prefer a non-fork helper with both settings specified. The official documentation states that per-invocation effort requires Claude Code v2.1.292 or later, and Haiku 5.5 requires v2.1.293 or later. These are dated compatibility checks, not an instruction to update the user's client.

For a supported Agent tool, use its actual schema: typically `model: "haiku"`, `"sonnet"`, `"opus"`, or `"fable"`, plus `effort: "low" | "medium" | "high" | "xhigh" | "max"`. Resolve aliases and verify effective settings. A configured helper definition can supply `model` and `effort` when the invocation schema cannot. Do not send invented fields to a tool.

The docs list all five effort levels on Haiku/Sonnet/Opus 5.5. Older models and account policies can differ. Claude Code can silently reduce unsupported effort, and `CLAUDE_CODE_EFFORT_LEVEL` can override a helper's effort. Verify the effective effort; if a requested Max actually ran at High, record High and do not count it as a Max result. Report the mismatch and use a compatible invocation without changing the Orchestrator's settings.

Claude chat/Cowork surfaces may not expose controllable model/effort pairs for every helper. Check the actual tools. If no eligible Advisor can be selected, leave dependent planning/design unfinalized and explain the blocker. Do not promise automatic optimization on an interface that cannot select the models.

For Ultracode Workflow stages, verify the live schema separately: direct Agent support does not prove Workflow exposes an equivalent effort argument. The [SDK WorkflowInput](https://code.claude.com/docs/en/agent-sdk/typescript#workflow) describes script, name, scriptPath and args, not a flat model/effort/prompt helper call. The unsupported flat `claude-workflow` adapter route is not available; direct `claude-agent` remains supported. Use a controller bridge to preselect stages and collect receipts; do not import Python/filesystem operations into restricted Workflow JavaScript. This package does not claim universal native interception or verified live Claude execution.

Claude child skills are not automatically inherited, and configurable child spawn depth does not give the root per-worker control. Official sources: [Claude Code subagents](https://code.claude.com/docs/en/sub-agents), [model and effort configuration](https://code.claude.com/docs/en/model-config), [model identifiers](https://platform.claude.com/docs/en/about-claude/models/overview).

Fable 5.2 advisor pairing: the Optimax Advisor is a separate subagent invocation, so this rule does not constrain it. Claude Code's native advisor (`/advisor`, `advisorModel`, `--advisor`) runs on the Claude API advisor tool, where a Fable 5.2 executor accepts only `claude-fable-5-2` or `claude-mythos-5-2` as its advisor and any other advisor returns HTTP 400. Claude Code skips an advisor that ranks below the model and resends a refused pairing without it, so a Fable Executor rung under an Opus `advisorModel` runs without native advisor calls rather than failing; `--advisor` at launch errors only when the main model does not support the advisor. Only a host that calls the API advisor tool directly must treat a Fable rung it cannot pair with Fable 5.2 or Mythos 5.2 as unavailable: omit it from `available_steps` so the capability rule moves up, never down.

## Codex

Current target IDs verified in this environment are `gpt-6.1-terra`, `gpt-6.1-sol`, and `gpt-6-astra`; resolve the latest available successors within each family at use time. Do not invent a `gpt-6.1-astra` identifier. Local metadata supports the selected Executor Terra Low/Medium/High and Sol Medium/High/XHigh/Max pairs, plus Advisor Sol XHigh/Sol Max/Astra Max. These dated local capabilities do not prove another installation's access.

When the exposed subagent API accepts per-run overrides, pass the exact `model` and `reasoning_effort` explicitly. On hosts where full-history forks inherit the parent's configuration and reject overrides, use a fresh-context launch such as `fork_turns: "none"` and supply a self-contained brief. Inspect the actual tool schema rather than assuming this parameter exists everywhere.

For configuration-based hosts, official Codex custom agent TOML definitions use `model` and `model_reasoning_effort`; explicit spawn overrides and inherited skills are documented separately. Scope those settings to the helper. Do not confuse the config key with a tool parameter named `reasoning_effort`. Do not change the main conversation's model or reasoning level. If configured helper roles or spawn overrides are unavailable, report the capability limit.

For example, a Medium-context Codex consultation starts at Sol XHigh; High requires at least Sol Max, and Super High requires Astra Max. A higher performance-selected rung remains valid. These are distinct helper invocations; inheriting a Sol High Orchestrator does not meet the requirement. Performance evidence may adjust the track within the current context floor. If the required pair is unavailable, only an eligible higher fallback may substitute; at the ceiling, report a blocker. Governing model policy may restrict this skill; disclose that restriction.

ChatGPT Ultra's proactive delegation and local Codex delegation are different surfaces: local Codex delegates when explicitly requested or directed by project or skill instructions. Do not infer feature activation, stage ownership, or dispatch route from the subscription name.

Activation hook: Codex supports hooks, including `SessionStart` and plugin-bundled `hooks/hooks.json`, per [Codex hooks](https://learn.chatgpt.com/docs/hooks). Codex requires you to review and trust plugin hooks before they run, and it provides `CLAUDE_PLUGIN_ROOT` for compatibility with Claude plugin hooks, so the same `hooks/hooks.json` is expected to load; Codex execution is not live-verified in this release, so do not assume a standing default auto-applies in Codex. Fallback: the user may add this line to their own `AGENTS.md`; Optimax never writes it automatically:

```text
At session start, run `python3 /path/to/optimax/scripts/activation.py resolve --root <project root>`; if `default` is `on`, run the controller `status` and, only if it shows session_state unset, follow the explicit `$optimax on --source <resolved source> --platform codex` flow (instruction audit, recommendation, disclose the source); otherwise do nothing.
```

Official source: [Codex subagents and model/reasoning selection](https://developers.openai.com/codex/multi-agent/).

## Receipts

An effective receipt is what the host itself recorded about the helper run that actually executed: model, effort, and a distinct execution id. Find it with the bundled read-only finder after the helper completes, and submit `assess` only when it exits 0:

```sh
python3 -I -B /path/to/optimax/scripts/receipt.py claude --agent-id AGENT_ID --session-id "$CLAUDE_CODE_SESSION_ID"
python3 -I -B /path/to/optimax/scripts/receipt.py codex --parent-thread "$CODEX_THREAD_ID" --task-name /root/TASK_NAME
```

On success it prints one JSON object `{effective_model_id, effective_effort, execution_id, source_path, host, record_count}`. Otherwise it prints a JSON error on stderr and exits 1 (invalid argument), 2 (not found), 3 (ambiguous, or a resumed/re-prompted run), 4 (mixed or unknown model/effort), 5 (incomplete: still running or stopped) or 6 (unrecognised record format). Any nonzero exit means no receipt: disclose requested-only attribution and do not assess. Never edit a receipt to match the requested rung; a receipt whose effective settings differ is still the honest one to submit.

This is local host evidence, not provider authentication: it shows what the local client wrote, which the user or another process could alter. The formats below were observed on Claude Code 2.1.326 and Codex CLI 0.173.0 (checked 2026-12-03) and can change.

Claude Code. Each subagent writes `~/.claude/projects/<cwd-slug>/<session id>/subagents/agent-<agentId>.jsonl` (under `$CLAUDE_CONFIG_DIR/projects` when that is set) plus a sibling `agent-<agentId>.meta.json`. The Agent tool result ends with `agentId: <id> (use SendMessage ...)`; that agentId is the execution id to pass to `receipt.py`, even though the harness labels it internal. It is not shown to the user, only passed to the script. The session id is `$CLAUDE_CODE_SESSION_ID`, the parent session that owns the `subagents/` directory. Assistant records carry `message.model` and `effort` (and `perTurnEffort`); the finder skips `<synthetic>` API-error records and compaction records, refuses a transcript with a second prompt segment (a resumed or re-prompted agent), and treats the run as complete when the meta file has `finished: true`, or, without that field, when the transcript ends with a final reply or a completed report handback. The meta file's `model`/`effort` are requested settings, not a receipt.

Codex. Each child thread writes `~/.codex/sessions/YYYY/MM/DD/rollout-<local time>-<thread id>.jsonl` (under `$CODEX_HOME/sessions` when set); the date folder is the writer's local date, which can differ from the UTC date in the record. The first record is `session_meta`, whose `id` is the execution id and whose `parent_thread_id` and `agent_path` identify the parent thread and the task (`agent_path` equals the `task_name` that `spawn_agent` returned, such as `/root/executor_one`). The parent's own thread id is `$CODEX_THREAD_ID`. `turn_context` records carry `model` and `effort`; `thread_settings_applied` repeats them; `task_complete` marks the end of a turn. `spawn_agent`, `wait_agent` and `list_agents` do not return model, effort or thread id, so the rollout is the receipt. By default the finder scans today's and yesterday's folders in UTC and local time; pass `--since` with the dispatch time for older runs, and `--task-name` when the parent has several children.
