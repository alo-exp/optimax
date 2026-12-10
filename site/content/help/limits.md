---
title: What Optimax cannot do
summary: The four limits Optimax cannot get past, what each one means for you and what to do about it, and what has and has not been tested on real hosts.
order: 25
group: Using Optimax
keywords: [limits, limitations, guarantees, cannot, verification, early release, tested, untested, native workers, model availability, known issues]
---

Optimax is a set of instructions plus a deterministic controller. That is a deliberate design, and it has edges. There are four limits it cannot get past. This page says what each one means for you and what to do about it, then lists what has and has not been tested on real hosts.

| Limit | In short |
| --- | --- |
| It cannot force a host to follow instructions | Two narrow checks are enforced where the host trusts the hooks: the dispatch guard and the `Stop` hook. Otherwise the host model still has to act on the instructions |
| It cannot guarantee model availability | The ladders name models and efforts. Whether your host and plan offer them is outside its control |
| It cannot verify hidden native workers | Where a host does not reveal a worker's model or effort, Optimax cannot confirm what actually ran |
| It is an early release | Version 0.7.7 is published for early use. Expect changes between versions |

Optimax also does not change the model you chose. Your session model stays the Orchestrator, and reviewing each delegated result independently remains its job.

## It cannot force a host to follow instructions

The controller computes the right rung. The host model still has to act on it. Optimax reaches your session as a skill and six hooks (five read-only, plus a `PostToolUse` review-result capture that writes only into a started review run directory). The startup hook only gives the model context: it cannot enable a session or enforce anything. The `SubagentStart` hook (0.7.7) only gives each helper the context-stack routing line the main thread got, and writes nothing. The dispatch guard checks helper dispatch. In a session that is on, it denies a helper dispatch that has no run marker from `prepare` or an explicit unscored escape. On Claude Code it reads the brief. On Codex it reads the task name, because the brief is encrypted to hooks. Since 0.7.6 it also denies a follow-up message from the root to a helper whose run is already assessed, and it guards helpers that start other helpers. The `Stop` hook, also new in 0.7.6, blocks a stop once while prepared runs are neither assessed nor abandoned. The `UserPromptSubmit` check, also new in 0.7.6, blocks a review prompt that has no valid `optimax-stack:` line, and it works on Codex CLI 0.173.0. In the interactive Codex TUI the block shows as `Blocked by hook` with the reason; `codex exec` shows the reason nowhere, so check the stack line before you start a headless Codex review run. The hooks run only where the host has trusted them, and they check no other tool call. The controller records what it is told. It does not launch helpers or authenticate providers, and a reservation in the ledger is not proof that a helper ran.

What this means for you:

- A model can skip a step. For example, it can ignore the startup context, and the session then stays off.
- A helper can still run without a prepared run. This happens when the helper uses an unscored escape, when the host has not trusted the guard, when `OPTIMAX_GUARD=0` is set, when the session is not on, or when the guard cannot judge (a damaged or very large ledger, or more than 256 ledgers or 1.5 seconds of scanning). The orchestrator can also do helper work itself without dispatching anyone, and the guard cannot stop that.
- The guard reads only the first 2 MiB of a Claude brief. The optimax-run line (and, in a review, the optimax-stack line) must be within it. A longer brief with a valid marker there is judged as usual; in a session that is on, one with no marker there is denied ('put the optimax-run line near the top'). Outside a session that is on it is allowed.
- On Claude Code the guard binds a prepared helper's role through its role agent (below), but it cannot bind the tier at dispatch. `research` and `native` escapes are accepted only for read-only agent types (Explore, Plan, claude-code-guide, web-fetch, optimax:optimax-reviewer, optimax:optimax-reviewer-haiku, optimax:optimax-advisor; the role agents bare or `optimax:`-prefixed). The guard checks the call's `model` and `effort` only when the call carries them, and denies a mismatch with the model or effort to pass, for example `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>) or prepare a new run.` A model picked only through a pinned agent type is not read. On a plugin install that ships the role agents (`agents/<name>.md` beside `skills/`), a prepared Claude helper must run on the matching Optimax role agent. A `general-purpose`, `claude` or untyped call is denied with `Marker run <id> was prepared for <model id> <effort>, but this Agent call uses subagent_type general-purpose. Use subagent_type: optimax:optimax-executor with model: <family> and effort: <effort>, or prepare a new run only if the role or tier is wrong.` (an Advisor run names `optimax:optimax-advisor`, and a Haiku Executor launch `optimax:optimax-executor-haiku`). A role agent must match the run's role: an Executor run on a reviewer or advisor agent, or an Advisor run on an executor agent, is denied with the right agent named, for example `Marker run <id> was prepared for <model id> <effort> for the executor role, but this Agent call uses optimax:optimax-reviewer. Use subagent_type: optimax:optimax-executor with model: <family> and effort: <effort>, or prepare a new run only if the role or tier is wrong.` The role-agent deny line is printed first, above the `prepare` block. A role agent called without `model` or `effort`, or with different ones, is denied with the launch row's settings, for example `Marker run <id> was prepared for <model id> <effort>, but this Agent call to optimax:optimax-executor omits model and effort. Pass model: <family> and effort: <effort>, or prepare a new run only if the role or tier is wrong.` A Haiku launch on a standard role agent is denied (`..., but optimax:optimax-executor compacts at 150k and Haiku costs 5x above 100k. Use subagent_type: optimax:optimax-executor-haiku, or prepare a new run only if the role or tier is wrong.`), and so is a non-Haiku launch on a `-haiku` agent (`..., but optimax:optimax-executor-haiku is the Haiku variant. Use subagent_type: optimax:optimax-executor, or prepare a new run only if the role or tier is wrong.`). Without the role-agent file in the plugin the generic-type rule stays off, so a skill-only install is not blocked. The role agents' tools (0.7.7): the Executors (`optimax-executor`, `optimax-executor-haiku`) have Read, Edit, Write, Grep, Glob, Bash, Skill, WebFetch, WebSearch and Agent, so nested helpers are allowed (each needs its own marker), plus the stack's MCP servers Graphify, LeanCTX and agentmemory. The reviewers have Read, Grep, Glob, Bash, WebFetch and WebSearch, and the advisor Read, Grep, Glob, WebFetch and WebSearch, each plus Graphify and LeanCTX. Other MCP servers and plugin tools are left out. `prepare` makes no reviewer run, so a report-only reviewer is not prepared: it carries `optimax-run: unscored (review)` and runs on `optimax:optimax-reviewer`, or `optimax:optimax-reviewer-haiku` for a Haiku model. `unscored (research)` and `unscored (native)` are also accepted on the read-only role agents (optimax:optimax-reviewer, optimax:optimax-reviewer-haiku and optimax:optimax-advisor, bare or prefixed). Any unscored call on an Optimax role agent must carry `model` and `effort`, or it is denied: `This unscored Agent call to optimax:optimax-reviewer-haiku omits model and effort, so it would inherit the parent's settings. Pass model: haiku and effort: <level>.` A Haiku model must use the `-haiku` variant and a non-Haiku model must not; the advisor is exempt, because it has no `-haiku` variant. The receipt you submit at `assess` is the backstop: a receipt that differs from the reservation is excluded, never credited.
- A helper continued after its run was assessed cannot be scored. The guard denies the follow-up from the root, and rework needs a new prepared dispatch.
- The review checks have their Claude Code and Codex payload shapes confirmed live (Codex CLI 0.173.0). On Codex the brief is hidden from hooks, so the stack line is not checked at a Codex spawn. The Codex prompt check blocks a review prompt, an agentmemory deny is honoured, and a review subagent is recognised from its own log. A spawned Codex child whose task is not named `ox_unscored_review` counts as a review only when its parent prompt was a review. A block in `codex exec` (also with `--json`) shows no reason, so a headless Codex review run should check its stack line before it starts.
- On Codex, every upgrade resets hook trust, so you must trust each changed hook again and start a new session. The `Stop` hook is one more hook to trust (`...:stop:0:0`).
- The Codex agent shell inherits the environment of the Codex app-server daemon, so an `OPTIMAX_USER` set in your terminal may not arrive. Use the id the hook context names, pass `--user`, or let `on` save the project's id. The daemon may also run with another home folder, so it may not see your `gh` login. The same split affects `OPTIMAX_DEFAULT`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME`: `shell_environment_policy.set` reaches only the agent's shell, never the hooks, so a default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is applied with the plain `on` command the hook prints. Save a default with `on --scope project` or `on --scope user` to make both sides see it. The GitLab CLI login layout is not yet verified against a real `glab` install.
- The settings check (0.7.7) only names Claude Code cost settings that differ from the recommended values and prints the fix for each. It never changes a setting, and it cannot see managed (enterprise) settings. The context-size line on a prompt is a reminder: it cannot compact a session or start a fresh one. See [troubleshooting](troubleshooting.md#optimax-says-cost-settings-differ-from-recommended).
- The instruction audit that runs when you turn Optimax on reports possible conflicts in your instruction files. It cannot prove which files your host loaded or that nothing else conflicts.

What to do:

- Run `status` to see what applies in this session and why. If a standing default did not take effect, run `on` yourself. See [session controls](session-controls.md).
- Read the checkpoint shown before each substantive phase. It names the owner of the work and the actual assignment, or a concrete blocker. See [how routing works](how-routing-works.md#what-you-will-see).
- If the policy will not turn on, follow [troubleshooting](troubleshooting.md#the-policy-does-not-activate).
- If a helper dispatch is denied, follow [troubleshooting](troubleshooting.md#a-helper-dispatch-was-denied-by-optimax).

## It cannot guarantee model availability

The ladders name models and efforts. Whether your host and plan offer them is outside Optimax's control. Optimax cannot create a model selector that your host does not offer, and it never mixes providers or calls an outside paid API because a rung is missing.

What this means for you:

- For adaptive routing, an unsupported rung is skipped upward to the next supported rung.
- For a fixed [Review Ladder](review-ladder.md) rung, Optimax blocks that rung and never substitutes another model.
- If no eligible Advisor can be called, the plan or design that depends on it is left unfinalized until one can.
- Where a surface cannot choose a helper's model and effort at all, Optimax says so instead of claiming to optimize.
- Capacity or quota problems queue or replan the work. They do not move it to the Orchestrator on their own.

What to do:

- Read the stated blocker first. It names what to grant or change. See [Optimax says it is blocked](troubleshooting.md#optimax-says-it-is-blocked).
- If you want the Orchestrator to do the work itself, say so explicitly.

## It cannot verify hidden native workers

Where a host does not reveal a worker's model or effort, Optimax cannot confirm what actually ran. Native modes such as Codex Ultra and Claude Ultracode can hide helper models or effort.

What this means for you:

- Work can still be dispatched with the requested settings, but the result is reported as requested only and is left out of learning.
- Opaque native workers are not scored, so optimization in native modes is partial.
- A score is only as good as the Orchestrator's review of the actual result. Neither a high score nor a clean review guarantees there are no defects.

What to do:

- In each run report, compare the requested model and effort with the verified effective settings. An explicit "unknown" means the run could not be confirmed.
- Keep reviewing delegated results yourself where it matters. See [can I trust the scores](faq.md#can-i-trust-the-scores).

## It is an early release

Version 0.7.7 is published for early use. Expect changes between versions.

What this means for you:

- Behavior and file formats have changed between versions and can change again. [What is Optimax](what-is-optimax.md#version-history-that-you-may-notice) lists the changes you may have noticed so far.
- Older controllers (0.3.0 to 0.5.0) cannot read a relocated ledger.
- Optimax does not claim that it saves money. A ladder is a policy order, not a promise that a later rung is smarter or cheaper.

What to do:

- Read the [changelog](https://github.com/alo-exp/optimax/blob/main/CHANGELOG.md) before you update, and check which version is loaded if something looks different. See [version mismatch](troubleshooting.md#version-mismatch).
- Coming from 0.5 or 0.6, follow [upgrading from 0.6](upgrading-from-0-6.md).
- Never hand-edit or delete ledger rows. See [your data](your-data.md).

## What has been tested on real hosts

Verification is dated and narrow. The [verification report](https://github.com/alo-exp/optimax/blob/main/docs/VERIFICATION.md) has the exact evidence, and [what is Optimax](what-is-optimax.md#what-has-been-tested) summarizes it by host. In short:

- **Codex.** On 15 November 2026, installed version 0.2.0 passed discovery, session controls and one bounded native Advisor/Executor test-driven fixture on Codex CLI 0.167.0-alpha.4.1. The released 0.4.0 package was later live-tested on Codex CLI 0.172.0.
- **Claude Code.** Version 0.2.0 passed isolated discovery, controls and resume, and a separate direct helper test-driven fixture on Claude Code 2.1.283. Later runs on Claude Code 2.1.332 (Linux) exercised the startup hook, standing defaults and ledger sync.
- **Automated tests.** The controller, the release builder and the stack tool have automated tests that run without a live host. The move from five tools to three in 0.7.0 is covered by those tests. The verification report does not record a live-host run of it.

## Not covered by live testing

- The repairs made after the December 2026 live re-test of the 0.7.6 candidate on Claude Code and Codex. That re-test confirmed that Codex honours a `Stop` block (the second stop, with `stop_hook_active` set, passes), that `claude plugin validate` accepts the `Stop` entry, and that the `claude -p` permission rule lets a single script command through. The repairs that followed have unit tests that run the scripts with fake hook input, and their live re-check on both hosts is not recorded. Whether the `statusMessage` names show in Codex `/hooks` is not confirmed.
- The permission rule for `claude -p` and auto mode beyond a single script command. It does not cover a call that joins commands, uses a heredoc or runs anything else, so use one command per call. In auto mode the host can also block the reads that the instruction audit makes; auto mode can block the instruction-audit reads, and Optimax cannot work around that.
- A follow-up message to a helper that has finished but is not yet assessed is not denied: the guard cannot tell a finished helper from a running one, so it allows the message. Assess or abandon a finished helper promptly.
- Full Ultra or Ultracode modes.
- Parallel Executor scheduling.
- Authenticated helper effort.
- Adaptive learning over many runs.
- Complete ladder execution.
- Native Windows installation and execution. Portable tests cover the locking paths on POSIX only.
- Ledger sync on Codex or Windows.
- A persistent marketplace installation on Claude Code. The Claude Code runs loaded the plugin for one session only.

If you depend on one of these, treat it as unverified and check the result yourself.

## Limits of specific features

Each feature page ends with the limits that apply to it:

- [How routing works](how-routing-works.md#limits)
- [Review Ladder](review-ladder.md#limits)
- [Team sync](team-sync.md#limits)
- [Context stack](context-stack.md#limits)

- **Pi and gateway helpers.** Optimax can check that Pi will send the effort you asked for (`receipt.py pi-preflight`) and can report what a saved Pi session asked an OmniRoute gateway for (`receipt.py pi`). That is a gateway-attested request: it does not show what the provider applied, so these lanes never count toward learning.
- **Controller requests.** A request file, and a request on stdin, are each limited to 4 MiB. `prepare`, `assess`, `import-history` and `relocate` take their JSON either way, and a request file inside `model-perf/` is refused.

## Report a problem

If Optimax did something this page says it should not, or a limit is missing here, open an issue on the [Optimax repository](https://github.com/alo-exp/optimax/issues) with the `status` output, your host and its version, and the plugin version.
