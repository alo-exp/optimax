---
title: Frequently asked questions
summary: Short answers about what Optimax changes, what it costs you, who can see your data and what its limits are.
order: 41
group: Troubleshooting
keywords: [faq, questions, cost, privacy, windows, uninstall, instruction audit, delegation, tdd, reset, model change, limits]
---

## Using it

### Does installing Optimax turn it on?

No. It applies only after you run `on` in a session, set a standing default yourself, or set `OPTIMAX_DEFAULT=on` for this environment. See [session controls](session-controls.md).

### Does Optimax change my model?

No. Your session model stays the Orchestrator. When you turn it on, Optimax may recommend a model for the task level, but it never switches your model, effort or native controls. You decide. Helper model and effort are set on each helper call only.

### Why does the agent hand even small edits to a helper?

While Optimax is on, substantive work such as implementation, tests, research, documentation and release preparation goes to a bounded Executor, even when it is small. The Orchestrator coordinates, reviews and verifies. Running out of capacity does not move the work to the Orchestrator on its own. If you want it to, say so explicitly. Turning Optimax off ends this behavior for the session.

### Why was a helper dispatch denied?

From 0.7.5, while Optimax is on and the host has trusted the dispatch guard, a helper dispatch is denied when it has no run marker from `prepare`. Run `prepare` for that helper first. On Claude Code, put the `brief_marker` line it returns into the brief, on a line of its own. On Codex, which encrypts the brief for hooks, name the task with the `task_name_marker` it returns. For a helper outside adaptive scoring, use an `optimax-run: unscored` line with a category instead, or on Codex a task name such as `ox_unscored_review`. Since 0.7.6 a message to a helper whose run is already assessed is denied too: new or fix work is a new prepared dispatch. See [troubleshooting](troubleshooting.md#a-helper-dispatch-was-denied-by-optimax).

### Why does it consult an Advisor before planning, even for a small task?

A plan or design must be checked against an Advisor in a separate call before it is finalized. A small task uses the Medium baseline, which starts at the first Advisor rung. See [how routing works](how-routing-works.md).

### Why do my code tasks start with a failing test?

Briefs for new or changed behavior require test-first work: a failing test, then the smallest fix, then a passing run. Behavior-preserving refactors start from a passing baseline instead.

### What does the instruction audit report mean?

When you turn Optimax on, it reads your conventional instruction files (`AGENTS.md`, `CLAUDE.md`, `CLAUDE.local.md` candidates) for lines that might restrict model or effort choices, delegation, Advisor use or score storage. A finding is a possible conflict for you and your host to review, not a ruling. The audit cannot prove which files your host loaded or that nothing else conflicts. Optimax blocks only the affected work and continues the rest. It never edits your instructions.

### Can I use it with both Claude Code and Codex?

Yes. The plugin supports both. Each host uses its own ladders, and score tracks are kept per host. A Claude Orchestrator uses Claude helpers and a Codex Orchestrator uses Codex helpers.

### Does it work in Claude chat or other surfaces?

Only where the surface lets Optimax choose a helper's model and effort. Some surfaces do not, and Optimax says so instead of claiming to optimize.

### Does it work on Windows?

The controller supports Windows and uses a lock file under `~/.optimax/locks`, but native Windows installation and execution are untested. Portable tests cover the locking on POSIX.

### What happens to my scores when I turn it off?

Prior evidence is kept. Learning stops while it is off, and work finished while off is not silently added to your scores.

### How do I reset or edit my scores?

Optimax does not document a reset command. Never hand-edit or delete rows. The controller validates the ledger and an edited file can stop loading. See [your data](your-data.md).

### How do I remove Optimax?

Turning it off does not uninstall it. Removing the plugin is a host action, and the sources for this guide do not document an Optimax-specific uninstall command. Use your host's plugin commands.

## Cost and quality

### How does Optimax compare with Ultracode and Ultra modes?

Ultracode in Claude Code and Ultra in Codex are the hosts' own multi-agent orchestration modes. Optimax is built to give an ordinary session the same kind of planning and parallel work, or better, without their cost: the plan is checked by an Advisor, the host dispatches every ready task in parallel, and each delegated task starts on the lightest model and effort for its class. That is the design goal, not a measured result. No benchmark yet compares Optimax with those modes, and live testing has not covered parallel Executor scheduling or the native modes themselves. Optimax cooperates with a native mode but cannot score the hidden workers inside it. See [hosts and native modes](../docs/hosts-and-native-modes.md) and [what Optimax cannot do](limits.md).

### Will it save me money?

Optimax does not claim a measured saving. Its design keeps strong models for the work whose results need them, which is how it aims to cost less than an Ultra mode, but no benchmark has measured that. A ladder is a policy order, not a promise that a later rung is smarter or cheaper, and cost and speed are never used as a score. It aims to put each kind of task on a model and effort that the independently scored results support.

### Can I trust the scores?

The Orchestrator assigns every score after reviewing the actual result, and results from unverified runs or unknown model settings are left out of learning. Scores are only as good as that review. Neither a high score nor a clean review guarantees there are no defects.

### What is not tested?

See [what has been tested](what-is-optimax.md#what-has-been-tested). Live testing has not covered full Ultra or Ultracode modes, parallel Executor scheduling, authenticated helper effort, adaptive learning, native Windows or complete ladder execution.

### What can Optimax not do?

Optimax cannot force a host to follow its instructions, except for the dispatch guard and the `Stop` hook. The guard denies a helper dispatch with no prepared run marker, and the `Stop` hook blocks a stop once while prepared runs are neither assessed nor abandoned. Both work only where the host has trusted them. Optimax also cannot guarantee that a model is available to your account, or verify what a hidden native worker did. Version 0.7.6 is a prerelease. [What Optimax cannot do](limits.md) explains each limit and what to do about it.

## Privacy and data

### Where are my scores stored?

In `model-perf/<your-user-id>-model-perf.csv` inside the project. Keep it private. See [your data](your-data.md).

### Where does my user ID come from?

Optimax finds it for you, from your GitHub CLI login, a global git `github.user` or your GitLab CLI login, and remembers it for the project. It reads local files only (no network, no token) and never your git email, git name or OS user name. If it resolves no ID, the agent asks you once. If the detected login matches no ledger and there is other unsynced history, it may ask you to choose between continuing an existing ledger and starting a new one. The git lookup has about 5 seconds in the controller and 0.5 seconds at `SessionStart`. On a timeout Optimax ignores GitLab candidates. If no ID resolves, the prompt says git was too slow. Set `OPTIMAX_USER` or pass `--user` to supply the ID. See [install](install.md#your-user-id).

### Who can see my settings?

A project default in a git project is stored inside `.git`, which git never transmits. A committed `.optimax/team.json` is visible to everyone who can read the repository, but it cannot turn Optimax on for anyone.

### What does team sync publish?

Your user ID, session IDs, run IDs, model IDs, efforts and scores, into git history. It applies to everyone who runs Optimax in that repository, and you can opt out with `OPTIMAX_SYNC=0`. See [team sync](team-sync.md).

### Does the context stack send anything off my machine?

Graphify indexing of documentation and other non-code files may call an LLM API. LeanCTX sends pseudonymous product telemetry by default, which you can switch off with the `telemetry_off` opt-in. Neither runs without your yes. See [context stack](context-stack.md).

## Context and memory

### Do I have to install the context stack?

No. It is optional and separate from model routing. It installs only when you say yes.

### What happened to RTK and Context Mode?

They were retired in 0.7.0. See [upgrading from 0.6](upgrading-from-0-6.md).

### Can the agent change my instruction files?

Optimax edits `AGENTS.md` or `CLAUDE.md` only to remove LeanCTX's marked rules block, and only with your `repair_tool_config` opt-in. It never runs `rtk init --codex`.

## More

- Terms: [glossary](glossary.md).
- Fixes: [troubleshooting](troubleshooting.md).
- Technical depth: the [Docs section](https://optimax.alolabs.dev/docs/).
