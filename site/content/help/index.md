---
title: Optimax Help
summary: Task-by-task help for installing, turning on and using Optimax 0.7.6 in Claude Code or Codex.
order: 0
keywords: [help, optimax, getting started, claude code, codex, install, user guide, how to]
---

Optimax brings Ultra-level planning and parallelization to Claude Code and Codex, without the Ultra cost, with the right model for every step. It is built to plan and parallelize as well as the hosts' own Ultracode and Ultra modes, or better, while light models take the easy work. That is the design goal, not a measured result: see [what Optimax cannot do](limits.md).

Under the hood, Optimax is a cost-optimizing exokernel for Claude and Codex. It sits underneath the model you already chose and manages three things for a coding session: which model, at which effort level, does each delegated task; what goes into the context window; and what is remembered between sessions. Your session model stays in charge as the **Orchestrator**. Optimax routes bounded work to helper models (Executors) and asks a stronger helper (the Advisor) for planning and design advice. It scores each delegated result, and over time moves a kind of task up or down a ladder of model and effort pairs.

Installing Optimax changes nothing on its own. It applies only after you turn it on for a session, set a standing default yourself, or set `OPTIMAX_DEFAULT=on` for this environment. Everything that installs software or edits your host configuration, such as the context and memory stack, asks for your explicit yes first. These pages are written for people using the plugin. If you want the policy, controller and file formats in depth, see the [Docs section](https://optimax.alolabs.dev/docs/).

## Start here

1. Read [What is Optimax](what-is-optimax.md) for a two-minute picture of what it does and does not do.
2. [Install it](install.md) in Claude Code or Codex. In Codex you must also trust all four Optimax hooks, and trust them again after every upgrade.
3. Follow the [quick start](quick-start.md): turn it on, check status, and see what to expect.
4. Decide whether you want it on by default, using [session controls](session-controls.md).
5. When you are ready, set up the [context and memory stack](context-stack.md).

If you used Optimax 0.5 or 0.6, go straight to [upgrading from 0.6](upgrading-from-0-6.md).

## Common tasks

| I want to | Go to |
| --- | --- |
| Install the plugin | [Install](install.md) |
| Turn Optimax on or off for this session | [Quick start](quick-start.md), [Session controls](session-controls.md) |
| Have it on in every session of a project, or everywhere | [Session controls](session-controls.md#standing-defaults) |
| Understand which models do the work and why they change | [How routing works](how-routing-works.md) |
| Run a staged review and repair of a codebase | [Review Ladder](review-ladder.md) |
| Keep learning across cloud threads and teammates | [Team sync](team-sync.md) |
| Use it in cloud sessions or Claude Projects | [Cloud sessions and Claude Projects](cloud-and-projects.md) |
| Know where my scores and settings are stored | [Your data](your-data.md) |
| Know what Optimax cannot do, and what has been tested | [What Optimax cannot do](limits.md) |
| Install and check Graphify, agentmemory and LeanCTX | [Context stack](context-stack.md) |
| Remove RTK and Context Mode after upgrading | [Upgrading from 0.6](upgrading-from-0-6.md) |
| Fix something that is not working | [Troubleshooting](troubleshooting.md) |
| Look up a term | [Glossary](glossary.md), [FAQ](faq.md) |

## What to expect honestly

Optimax is instructions, a deterministic controller and four read-only hooks. The dispatch guard denies a helper dispatch that has no prepared run marker, and the `Stop` hook blocks a stop once while prepared runs are open, but only where the host has trusted them. Otherwise Optimax cannot force a host to follow its instructions, guarantee that a model is available to your account, verify what a hidden native worker did, or change the model you chose. Where a host cannot select the model or effort for a helper, Optimax says so instead of pretending. Version 0.7.6 is a prerelease, published for early use, so expect changes between versions. Testing is dated and narrow. [What Optimax cannot do](limits.md) explains each limit, what it means for you and what to do about it, and lists what has and has not been exercised on real hosts.
