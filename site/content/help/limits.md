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
| It cannot force a host to follow instructions | Trusted hooks check dispatches and follow-ups, enforce review rules, and block a `Stop` when prepared runs are open. Otherwise the host model still has to act on the instructions |
| It cannot guarantee model availability | The ladders name models and efforts. Whether your host and plan offer them is outside its control |
| It cannot verify hidden native workers | Where a host does not reveal a worker's model or effort, Optimax cannot confirm what actually ran |
| It is an early release | Version 0.7.6 is published for early use. Expect changes between versions |

Optimax also does not change the model you chose. Your session model stays the Orchestrator, and reviewing each delegated result independently remains its job.

## It cannot force a host to follow instructions

The controller computes the right rung. The host model still has to act on it. Optimax reaches your session as a skill and four read-only hooks. The startup hook only gives the model context: it cannot enable a session or enforce anything. The dispatch guard checks helper dispatch. In a session that is on, it denies a helper dispatch that has no run marker from `prepare` or an explicit unscored escape. On Claude Code it reads the brief. On Codex it reads the task name, because the brief is encrypted to hooks. Since 0.7.6 it also denies a follow-up message from the root to a helper whose run is already assessed, and it guards helpers that start other helpers. The `Stop` hook, also new in 0.7.6, blocks a stop once while prepared runs are neither assessed nor abandoned. The `UserPromptSubmit` check, also new in 0.7.6, blocks a review prompt with an invalid `optimax-stack:` line or no line when review tools are listed (a missing or unusable stack manifest permits omission; a present line must be valid and set `agentmemory=off`), and it works on Codex CLI 0.173.0. In the interactive Codex TUI the block shows as `Blocked by hook` with the reason; `codex exec` shows the reason nowhere, so check the stack line before you start a headless Codex review run. In review sessions and subagents the guard also denies agentmemory calls and LeanCTX compressed views (`map` or `signatures`) when it can recognize the review context. A Codex review child gets those tool checks, but no `UserPromptSubmit` event for its task. The hooks run only where the host has trusted them.

`OPTIMAX_AUTOACTIVATE=0` stops auto-activation, scored dispatch and follow-up checks, Stop blocks, and ledger sync. Review checks stay on under it. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does. `OPTIMAX_GUARD=0` stops all guard checks, including review. Neither switch writes an `off` event.

The controller records what it is told. It does not launch helpers or authenticate providers, and a reservation in the ledger is not proof that a helper ran.

What this means for you:

- A model can skip a step. For example, it can ignore the startup context, and the session then stays off.
- A helper can still run without a prepared run. This happens when the helper uses an unscored escape, when the host has not trusted the guard, when `OPTIMAX_GUARD=0` is set, when the session is explicitly off, or when the guard cannot judge (an unreadable or very large ledger, or more than 256 ledgers or 1.5 seconds of scanning). An unset root session that no ledger holds is denied when the standing default is `on` with a recorded user id; activate the session or turn it `off`. A session turned on or off only in a ledger left at a subdirectory or linked worktree by an older controller is treated as unset at the primary checkout and can be denied under a standing default until it is turned on or off again there. The orchestrator can also do helper work itself without dispatching anyone, and the guard cannot stop that.
- The guard reads only the first 2 MiB of a Claude brief. The optimax-run line (and, in a review, the optimax-stack line) must be within it. A longer brief with a valid marker there is judged as usual; in a session that is on, one with no marker there is denied ('put the optimax-run line near the top'). Outside a session that is on it is allowed.
- On Claude Code the guard cannot bind a helper's role or tier at dispatch. It checks the call's `model` and `effort` only when the call carries them, and denies a mismatch with the model or effort to pass, for example `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>).` A model picked only through a pinned agent type is not read. The receipt you submit at `assess` is the backstop: a receipt that differs from the reservation is excluded, never credited.
- A helper continued after its run was assessed cannot be scored. The guard denies the follow-up from the root, and rework needs a new prepared dispatch.
- The review checks have their Claude Code and Codex payload shapes confirmed live (Codex CLI 0.173.0). On Codex the brief is hidden from hooks, so the stack line is not checked at a Codex spawn. The Codex prompt check blocks a review prompt, an agentmemory deny is honoured, and a review subagent is recognised from its own log. A spawned Codex child whose task is not named `ox_unscored_review` counts as a review only when its parent prompt was a review. A block in `codex exec` (also with `--json`) shows no reason, so a headless Codex review run should check its stack line before it starts.
- On Codex, every upgrade resets hook trust, so you must trust each changed hook again and start a new session. The two hooks added in 0.7.6 are `UserPromptSubmit` and `Stop`. Both appear in the startup "Hooks need review" prompt until trusted.
- The Codex agent shell inherits the environment of the Codex app-server daemon, so an `OPTIMAX_USER` set in your terminal may not arrive. Use the id the hook context names, pass `--user`, or let `on` save the project's id. The daemon may also run with another home folder, so it may not see your `gh` login. The same split affects `OPTIMAX_DEFAULT`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME`: `shell_environment_policy.set` reaches only the agent's shell, never the hooks, so a default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is applied with the plain `on` command the hook prints. Save a default with `on --scope project` or `on --scope user` to make both sides see it. The GitLab CLI login layout is not yet verified against a real `glab` install.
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

Version 0.7.6 is published for early use. Expect changes between versions.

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
- Until a run is assessed or abandoned, the guard cannot tell a finished helper from a running one, so it allows the message. Check host completion before messaging: steer a live helper, or assess or abandon a finished helper before preparing rework.
- Full Ultra or Ultracode modes.
- Parallel Executor scheduling.
- Authenticated helper effort.
- Adaptive learning over many runs.
- Complete ladder execution.
- Native Windows installation and execution. Portable tests cover the locking paths on POSIX only.
- The 0.6.0 team gate on Codex and ledger sync on Windows. A Codex smoke test of the released 0.4.0 package ran `prepare`, `assess` and `sync --push` using the old `OPTIMAX_SYNC=1` enabler. No Codex run of the 0.6.0 team gate is recorded, and Windows was not exercised for sync.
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
