---
title: Architecture
summary: The exokernel framing, the components Optimax ships, and how a delegated task flows from activation to a scored ledger row.
order: 20
group: Concepts
keywords: [architecture, exokernel, components, data flow, controller, ledger, hook, skills, orchestrator, executor, advisor]
---

## The exokernel framing

An operating system kernel answers three questions about scarce resources. An agent session has the same three, and Optimax answers each with one owner.

| Manager | Question it answers | Run by |
| --- | --- | --- |
| Process | Which model, at which effort, does this delegated task? | The controller and a score ledger |
| Context | What enters the context window, and how compressed? | LeanCTX |
| Memory | What persists after the session ends? | Graphify and agentmemory |

The word "exokernel" describes the stance: the layer stays minimal and the application decides. The application here is your session. Your chosen model remains the **Orchestrator**: it plans, delegates and decides, and Optimax does not change it. Optimax recommends a model for the Orchestrator when you turn it on, but it never applies the recommendation.

Optimax also does not run agents. The host (Claude Code or Codex) spawns helpers and executes them. Optimax tells the Orchestrator which model and effort to request for each helper, records what happened, and uses independently assessed scores to move future selections up or down a ladder.

## Components

Everything below is in the [repository](https://github.com/alo-exp/optimax). The scripts use only the Python standard library.

| Component | Location | Role |
| --- | --- | --- |
| Optimax skill | `skills/optimax/SKILL.md` and `references/` | The policy the Orchestrator follows: ladders, consultation, delegation, acceptance. Loaded by the host. |
| Controller | `skills/optimax/scripts/performance.py` | Serialized reader and writer of the ledger: session on and off, reservations (`prepare`), assessments (`assess`), policy adoption, relocation, git sync. |
| Calculator | `skills/optimax/scripts/ladder.py` | Pure, read-only function from track and assessments to a recommended rung. No writes, network or launches. |
| Activation | `skills/optimax/scripts/activation.py` | Resolves standing defaults and the team file, and the user id (`resolve_user`, `activation.py user`); also the `SessionStart` hook entry point. |
| Identity | `skills/optimax/scripts/identity.py` | Pure standard-library detector for the GitHub CLI, global git `github.user` and GitLab CLI logins. It reads local config files and runs at most one `git config --global` call; it never uses the network, a token, git `user.email` or `user.name`. |
| Instruction audit | `skills/optimax/scripts/instruction_audit.py` | Bounded read of `AGENTS.md` and `CLAUDE.md` candidates on activation. Finds potential conflicts; it does not rule on them. |
| Session policy | `skills/optimax/scripts/session_policy.py` | Pure helpers: Orchestrator recommendation, Advisor consultation gate, execution contract. |
| Work breakdown | `skills/optimax/scripts/work_breakdown.py` | Pure readiness and execution-checkpoint validator for a snapshot the host supplies. |
| Native dispatch | `skills/optimax/scripts/native_dispatch.py` | Builds schema-checked launch arguments from a reservation. It invokes no tool. |
| Dispatch guard | `skills/optimax/scripts/dispatch_guard.py` | Read-only `PreToolUse` guard, added in 0.7.5, and the `Stop` hook (0.7.6), which runs the same script. In an enabled session the guard denies a helper dispatch that has no run marker from `prepare`: a line that reads exactly `optimax-run: <run_id>` on Claude Code, a task name on Codex. Since 0.7.6 it also denies a follow-up from the root to an assessed helper, and the `Stop` hook blocks a stop once while prepared runs are open. Takes no lock, fails open, writes nothing. |
| Review Ladder skill | `skills/review-ladder/` | Instructions for a fixed review and repair sweep. See [Review Ladder](review-ladder.md). |
| Context Stack skill | `skills/context-stack/` | Instructions plus the `stack.py` installer and verifier. See [context stack](context-stack.md). |
| Hooks | `hooks/hooks.json` | Four read-only hooks, each with a `statusMessage`: a `SessionStart` hook that runs `activation.py hook`, a `PreToolUse` hook that runs `dispatch_guard.py` before a helper dispatch or a follow-up message, a `UserPromptSubmit` hook that runs `dispatch_guard.py` before a review prompt is sent and blocks one with an invalid `optimax-stack:` line or with no line when review tools are listed (a missing or unusable stack manifest permits omission; a present line must be valid and set `agentmemory=off`), and a `Stop` hook that runs `dispatch_guard.py` when the host is about to stop. |
| Ledger | `PROJECTROOT/model-perf/<user>-model-perf.csv` | The only score store. See [ledger and controller](ledger-and-controller.md). |
| Manifests | `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json` | Plugin metadata for each host. |

The context-stack installer is split by concern: `stack.py` (commands and verification), `stack_runtime.py` (the manifest), `stack_toml.py` (a structural, text-preserving editor for the Codex `config.toml`), `stack_hosts.py` (Claude and Codex host planners and the atomic applier), `stack_probe.py` (MCP handshakes, health, identity, versions and duplicate detection), `stack_redact.py` (the shared helpers that hide secret values and secret-looking arguments in MCP server entries, used by `stack.py` and `stack_hosts.py`) and `stack_install.py` (consent store, install plans, services and project files).

## Data flow

A session moves through these steps. Steps 3 to 7 repeat for every bounded assignment.

```text
1. activation   explicit `on`, or a standing default applied by the host at session start
2. audit        controller reads instruction-file candidates; host reviews them
3. plan         Orchestrator builds a work breakdown, then consults the Advisor
4. prepare      controller selects a rung from the ledger and returns a reservation
5. dispatch     the host launches the helper with the reserved model and effort
6. review       Orchestrator independently inspects output and any runtime receipt
7. assess       Orchestrator submits a 0 to 5 score; the controller appends it
8. transition   five eligible runs on a track may move the next selection up or down
9. sync         optional: commit and push the ledger on a thread branch (team setting)
```

Details that matter when you change any step:

- **Activation is consent.** A session is enabled only by an explicit `on`, by a standing default the user set with `on --scope` or `OPTIMAX_DEFAULT=on`, through the same explicit `on` path. The `SessionStart` hook only injects context and directs that flow; the hook does not itself record an `on` event. The other hooks can block specific dispatches, follow-ups, review prompts, review tool calls or stops. None of them can enable a session. See [ledger and controller](ledger-and-controller.md#activation-defaults-and-precedence).
- **The marker travels with the helper.** `prepare` returns `brief_marker`, the `optimax-run:` line that a Claude Code brief must carry, and `task_name_marker`, the task name a Codex helper must carry. The dispatch guard reads the brief on Claude Code (`Agent`, `Task`): a line that is exactly `optimax-run: <run_id>`. Codex encrypts the brief for hooks, so on Codex (`spawn_agent` or `collaborationspawn_agent`) the guard reads the last segment of the task name. The marker is not stored in the ledger.
- **A reservation is not a dispatch.** `prepare` appends a `launch` row that reserves a run ID and epoch. The controller does not record that a helper actually ran. The host's returned assignment ID and any effective-settings receipt are separate evidence, and a missing receipt means the run is excluded from learning.
- **The controller cannot score.** The Orchestrator owns every score. `assess` requires an explicit boolean `verified`, which attests that the Orchestrator reviewed the output and the receipt. The controller validates attribution and cannot authenticate a user or observe a provider runtime.
- **Transitions are prospective.** A promotion or demotion applies to later `prepare` calls. Runs already in flight keep their original epoch.

## What is enforced and what is not

Optimax mixes two kinds of mechanism, and contributors should keep them apart.

**Enforced by code.** Ledger validation and replay, identity and path safety, the lock that serializes writers, the five-run window arithmetic, the activation precedence order, the sync gate and its git safety rules, consent handling in `stack.py`, the dispatch guard's denial of a helper dispatch without a run marker (only where the host has trusted the hook), and the deterministic release build. These have automated tests; see [testing and verification](testing-and-verification.md).

**Requested by instructions.** Consulting the Advisor before a plan, delegating substantive execution to an Executor, independently reviewing output, showing a visible checkpoint before substantive phases, and reporting honestly. These live in the skill text. The pure helpers such as `work_breakdown.py` validate a snapshot only when the host invokes them.

The package ships four hooks, and all are read-only. The `SessionStart` hook only injects context. The `PreToolUse` dispatch guard, `UserPromptSubmit` and `Stop` hooks are enforcement points. Where the host has trusted them, the guard denies a helper dispatch in an enabled session unless the helper carries a run marker from `prepare` or an explicit unscored escape, and denies a follow-up from the root to a helper whose run is assessed or abandoned when the guard can match the target (`SendMessage` on Claude Code, `followup_task` and `send_message` on Codex). The `Stop` hook blocks a stop once while prepared runs are neither assessed nor abandoned. The `UserPromptSubmit` hook blocks a marked review prompt with an invalid `optimax-stack:` line, or with no line when review tools are listed; a missing or unusable stack manifest permits omission, but a present line must be valid and set `agentmemory=off`. On Codex CLI 0.173.0 (confirmed live, December 2026) the hook fires and its block is honoured, a review subagent is recognised from its own log's `agent_path`, and an agentmemory call arrives as `mcp__agentmemory__<tool>` whose PreToolUse deny is honoured. `OPTIMAX_AUTOACTIVATE=0` disables scored dispatch, follow-up and Stop checks, but review checks stay on unless `OPTIMAX_GUARD=0` is set. Apart from the agentmemory and LeanCTX calls that a review forbids, they intercept no other tool, and there is no claim that every tool call is intercepted. The guard cannot stop the orchestrator doing helper work itself, and on Claude Code it cannot bind a helper's role or tier at dispatch. It checks the call's `model` and `effort` only when the call carries them. If the model ignores the hook's context, the session stays off. A Codex review child has no stack-line check: Codex does not fire `UserPromptSubmit` for its task. See [review check limits](review-ladder.md).

## Trust boundaries

- **Identity and session.** The host supplies the session ID. The user ID is `OPTIMAX_USER`, the one ledger that already holds this session, the project's saved id, a valid project or user activation record, or the machine's GitHub or GitLab login, found by `identity.py` and `activation.resolve_user`, or asked of the user once. The controller validates that the user ID is a safe single filename component but does not authenticate the person.
- **Receipts.** The effective model, effort and a distinct execution ID come from the host's actual runtime metadata. The controller checks consistency with the reservation, not provider authenticity.
- **Opaque native workers.** Workers created inside a native orchestration mode (Codex Ultra or Claude Ultracode) cannot be selected or verified per worker, so they are not scored. See [hosts and native modes](hosts-and-native-modes.md).
- **Repository files never grant consent.** A committed `.optimax/team.json` can suggest a default and can enable ledger sync in sessions that are already on, but it never enables Optimax. Stack consent lives in `~/.optimax/stack/consent.json`, outside any repository.
- **Instruction files.** The activation audit reports potential conflicts with governing instructions; it does not edit them, and the host decides applicability and priority.

## Design constraints worth knowing

- **One score store.** There is no second CSV, state sidecar or transition log. An activation preference file holds consent metadata only.
- **History is preserved, not reinterpreted.** Policy versions are frozen, and a changed ladder starts a fresh epoch rather than rewriting old rows.
- **Isolated execution.** The helper scripts run under `python3 -I` and `-P` from any working directory, and the hook commands use `python3 -I -B`.
- **Deterministic packaging.** The release archive is built from an allowlist. See [releasing](releasing.md).
