---
title: Hosts and native modes
summary: How Optimax selects helper models on Claude Code and Codex, how plugin hooks differ and need trust, and where native orchestration limits what can be controlled or scored.
order: 26
group: Concepts
keywords: [claude code, codex, hosts, native modes, ultracode, codex ultra, hook trust, model selection, effort, receipts, native dispatch]
---

Optimax runs on Claude Code and Codex, and the two hosts differ in how helpers are selected, how plugin hooks load and how much of a native orchestration mode can be controlled. The normative references are [`references/platforms.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/platforms.md) and [`references/native-modes.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/native-modes.md). Interfaces, model versions and account access change, and the platform reference is a snapshot checked on 2026-11-07. At use time, prefer the runtime's own capability listing and official documentation. A skill is instructions, and it cannot add a model selector or make an unsupported call possible.

## Shared rules

- **Per-helper settings only.** Select model and effort on the helper invocation or helper definition. Never use a session-wide `/model`, `/effort`, a global environment override or a parent config edit to simulate per-helper settings, and do not reuse a resumed helper whose retained settings differ from the selected rung.
- **Same-family helpers.** A Claude Orchestrator uses the Claude helper ladders and a Codex Orchestrator uses the Codex ladders. Optimax does not mix providers or call an external paid API because a rung is missing.
- **Exact versions.** Resolve the latest available version within the prescribed family, preserve explicit user pins, and record the exact requested model ID and effort at dispatch. An alias or a requested setting alone does not prove what ran. If the actual version or effort cannot be verified, say so and exclude the result from learning.
- **Discover before launch.** Check supported model and effort pairs. See the capability-gap rules in [routing policy](routing-policy.md#capability-gaps).

## Claude Code

- **Helper fields.** Claude Code supports helper `model` and `effort` fields. Prefer a non-fork helper with both set. For a supported Agent tool use its actual schema, typically `model` as `haiku`, `sonnet`, `opus` or `fable`, and `effort` as `low`, `medium`, `high`, `xhigh` or `max`. A configured helper definition can supply them when the invocation schema cannot. Do not send fields the tool does not define.
- **Versions.** The platform reference records the official documentation as saying per-invocation effort needs Claude Code v2.1.292 or later and Haiku 5.5 needs v2.1.293 or later. These are dated compatibility checks, not an instruction to update the client.
- **Effort mismatches.** Claude Code can silently reduce unsupported effort, and `CLAUDE_CODE_EFFORT_LEVEL` can override a helper's effort. Verify the effective effort. A requested Max that ran at High is recorded as High.
- **Hook loading.** Claude Code auto-discovers the plugin's `hooks/hooks.json` and expands `${CLAUDE_PLUGIN_ROOT}` in its command. The manifest therefore declares no `hooks` field, since a duplicate declaration could double-load.
- **Child skills** are not inherited automatically, and configurable child spawn depth does not give the root per-worker control.
- **Chat and Cowork surfaces** may not expose controllable model and effort pairs for every helper. If no eligible Advisor can be selected, planning and design stay unfinalized with the blocker explained.

## Codex

- **Helper fields.** The current target IDs are `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6-astra`, with the latest available successors resolved at use time. Do not invent a `gpt-6.1-astra` identifier. Before `prepare`, reuse each track's recorded `model_id` from `status`; going back to an id the track already left is refused unless `allow_model_revert` is set for a real host rollback. When the subagent API accepts per-run overrides, pass the exact `model` and `reasoning_effort`. Where full-history forks inherit the parent's configuration and reject overrides, launch a fresh-context helper (`fork_turns: "none"`) with a self-contained brief. Inspect the actual tool schema rather than assuming a parameter exists.
- **Config-based helpers.** Codex custom agent TOML uses `model` and `model_reasoning_effort`. Do not confuse that config key with the tool parameter `reasoning_effort`, and never change the main conversation's model or reasoning level.
- **Inheritance.** A Sol High Orchestrator does not satisfy an Advisor requirement. The Advisor must be a distinct invocation at the required pair.
- **ChatGPT Ultra versus local Codex.** Proactive delegation on one surface and delegation on explicit request or by project and skill instruction on the other are different. Do not infer feature activation, stage ownership or dispatch route from a subscription name.

## Hook trust and manifest packaging

The plugin ships three read-only hooks, all declared in `hooks/hooks.json`. The `SessionStart` hook's matcher is `startup|resume|clear|compact`, its command is `python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/optimax/scripts/activation.py" hook`, and its timeout is 10 seconds. The `PreToolUse` dispatch guard, added in 0.7.5, has the matcher `^(Agent|Task|SendMessage)$|spawn_agent$|followup_task$|send_message$`, the command `python3 -I -B "${CLAUDE_PLUGIN_ROOT}/skills/optimax/scripts/dispatch_guard.py"` and a 5 second timeout. The `Stop` hook, added in 0.7.6, has no matcher, runs the same script and has a 5 second timeout. Each hook has a `statusMessage` that names it. The `-B` flag keeps all three from writing `__pycache__` into the installed plugin cache. `claude plugin validate` accepts the `Stop` entry (confirmed live, December 2026), and Codex honours a `Stop` block.

| Behaviour | Claude Code | Codex |
| --- | --- | --- |
| Hook discovery | Auto-discovers `hooks/hooks.json` | Needs `.codex-plugin/plugin.json` to declare `"hooks": "./hooks/hooks.json"` |
| Trust | No separate trust step is recorded in the acceptance files | The user must trust all three plugin hooks: Codex shows a "Hooks need review" prompt at startup, and a new session is needed after trusting. Codex trusts hooks by content hash and by plugin version, and silently skips untrusted or modified ones, so trust them again after every Optimax upgrade even when the hook file is unchanged. The `SessionStart` key is `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`. Editing any plugin file also marks the hooks modified, and Codex then stops running them in open sessions until you re-trust them and restart. The controller's `guard_trust` reads `$CODEX_HOME/config.toml`: a missing `config.toml` is `untrusted` (Codex has trusted nothing), and when the plugin's path names its marketplace only that marketplace's entries count. A Codex hook runs with the environment of the Codex process, and `shell_environment_policy.set` reaches only the agent's shell, never the hooks, so a default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is applied with the plain `on` command the hook prints. The verified keys are `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` for the `SessionStart` hook, `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` for the dispatch guard and `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0` for the `Stop` hook. |
| Dispatch marker | The brief has a line that is exactly `optimax-run: <run_id>` from `brief_marker`, and the guard reads the brief. The guard checks the call's `model` and `effort` only when the call carries them | Codex encrypts the brief for hooks, so the helper's task name carries the `task_name_marker` from `prepare`, and the guard reads the last segment of the task name. Self-test: spawn `ox_guard_selftest` and expect a denial |
| Variable | `${CLAUDE_PLUGIN_ROOT}` | `${CLAUDE_PLUGIN_ROOT}` is provided for compatibility and expanded to the cache path |
| In a read-only sandbox | Not recorded | The model attempts activation but the ledger write fails, so the session stays off |

**The root `plugin.json` trap.** When a plugin has a root `plugin.json` (the agent-plugins.org portable manifest), Codex CLI 0.172.0 prefers it and ignores both `hooks/hooks.json` and any `hooks` field in `.codex-plugin/plugin.json`, so the hook never loads. Version 0.3.1 removed the root file and added the explicit hooks pointer, and `build_release.py` now refuses to build if a root `plugin.json` exists. Do not add one without re-verifying hook loading on Codex.

If hooks do not load, a user can add a line to their own `AGENTS.md` that runs `activation.py resolve` and the explicit activation flow. Optimax never writes that line. The `SessionStart` hook is context only: it cannot enable a session, and if the model ignores its output the session stays off. The dispatch guard cannot enable a session either. Until the host trusts it, the guard checks nothing.

## Native modes

Optimax controls the assignments it prepares and verifies. Native orchestration supplies execution mechanics but not this policy's persistent scores, mandatory Advisor consultation or ladders. Enabling or disabling the skill never enables or disables a native feature.

The mode labels `direct`, `codex-ultra` and `claude-ultracode` attribute a prepared stage. They do not activate a feature and they do not select models. Keep three facts separate and record each: whether the native feature is active, who owns execution of the stage, and which dispatch route was used. A direct fallback is not full native integration.

- **Claude Ultracode** is Claude Code's native dynamic-workflow mechanism. Ultra is a subscription name and ultrathink is a one-turn reasoning request, and they are separate concepts. The reference checked on 2026-11-07 describes `/effort ultracode` as enabling session orchestration without changing effort, and CLI `--effort ultracode` as enabling it with `xhigh`. The SDK `WorkflowInput` takes script, name, scriptPath and args, not a flat model, effort and prompt helper call, so the flat `claude-workflow` route is unsupported and direct `claude-agent` remains supported. Workflow JavaScript cannot import Python or filesystem operations, so a controller bridge outside it prepares stages and collects receipts.
- **Codex native orchestration**: an Ultra or other label is not proof of a controllable interface. When the scheduler lacks per-worker selection controls, use the supported direct helper path for controlled Executor and Advisor stages, and report the coverage boundary.

### Dispatch adapter

`skills/optimax/scripts/native_dispatch.py` takes a JSON request with the controller `reservation`, a self-contained `brief`, a `route` (`codex-spawn` or `claude-agent`) and verified `capabilities`. It returns the route, tool, checked `arguments` and `provenance`, and it invokes nothing. Capabilities must state `schema_verified: true`, the actual tool name, allowed and required arguments, an argument map and supported models and efforts. Codex needs exact model IDs. Claude mappings can include verified model aliases. `static_arguments` can supply other required fields, but they cannot override mapped arguments. The adapter uses the reservation's own markers and never invents one: a Claude prompt starts with the reservation's `brief_marker` line, which the dispatch guard reads there, and a Codex spawn carries the reservation's `task_name_marker` as `task_name`, so the guard can match the run. A static `task_name` may only add an optional `_label`, and a Codex schema with no `task_name` argument is refused. Do not declare a schema verified without inspecting the real interface.

The host then calls the actual tool with the checked arguments and retains the returned assignment ID. `validate_receipt` checks that a receipt matches the run, epoch and requested settings and has a nonempty execution ID. That is a consistency check, not provider authentication, and the persistent ledger separately enforces execution ID uniqueness across assessments.

To find the receipt for a direct Claude Agent or Codex `spawn_agent` helper, run the read-only finder `skills/optimax/scripts/receipt.py` after the helper completes. `receipt.py claude --agent-id ID --session-id "$CLAUDE_CODE_SESSION_ID"` reads the subagent transcript Claude Code writes under the parent session's `subagents/` directory, and `receipt.py codex --parent-thread "$CODEX_THREAD_ID" --task-name NAME` finds the child rollout under `~/.codex/sessions`. On exit 0 it prints the effective model, effort and execution ID to pass to `assess`. A nonzero exit (1 invalid argument, 2 not found, 3 ambiguous or resumed, 4 mixed or unknown settings, 5 incomplete, 6 unrecognised format) means there is no receipt, so the result is reported as requested only and is not assessed. It reads local host records, so it is evidence, not provider authentication, and the record formats it reads were observed on Claude Code 2.1.326 and Codex CLI 0.173.0.

### Ownership, receipts and hidden workers

- Each bounded stage has one execution owner, native or direct. Never mirror a native subtree with competing direct workers, and treat an opaque subtree as one work-breakdown stage unlocked by the Orchestrator's acceptance.
- Trusted ids. The session ID is `$CLAUDE_CODE_SESSION_ID` on Claude Code and `$CODEX_THREAD_ID` on Codex, and the user ID is `$OPTIMAX_USER` when set, otherwise the ID in the hook context, which Optimax resolves from the project's saved id or the GitHub or GitLab login on the machine. A session never invents an ID, never takes one from a ledger file name and never falls back to an OS user name; when nothing resolves it asks once.
- Missing effective receipts alone do not block permitted dispatch. Report requested-only attribution and exclude the result from learning.
- Hidden or opaque native workers cannot be selected or verified, so they are not scored. Optimization of a native mode is only partial.
- Cached or replayed results are evidence reuse. Never generate a new execution ID to make a cached result count again.
- Unknown native occupancy is unknown capacity, not zero. See [`references/parallel-execution.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/parallel-execution.md) for the scheduling rules and the readiness helper.

## What has been exercised live

Acceptance records are dated and narrow, and each applies to one host and one build. The next page, [testing and verification](testing-and-verification.md), lists them. In summary: Codex discovery, session controls and one native Advisor and Executor TDD fixture passed on v0.2.0, and the released v0.4.0 package passed Codex hook discovery, trust and standing-default activation on Codex CLI 0.172.0. Claude Code passed isolated discovery, controls and a direct Agent fixture for v0.2.0, and hook and sync acceptance through 0.6.0 on Claude Code 2.1.332 with session-only plugin loading. Live Claude Ultracode, Codex Ultra, parallel Executor scheduling, authenticated helper effort and native Windows remain outside live coverage.
