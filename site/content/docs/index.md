---
title: Optimax documentation
summary: Technical documentation for contributors and engineers on how Optimax 0.7.6 routes models, manages context and memory, and how to change it safely.
order: 0
keywords: [optimax, documentation, exokernel, architecture, contributing, agent plugins, claude code, codex, model routing]
---

Optimax brings Ultra-level planning and parallelization to Claude Code and Codex, without the Ultra cost, with the right model for every step. Its design goal is to plan and parallelize as well as the hosts' native Ultracode and Ultra orchestration modes, or better, while routing each delegated task to the lightest model and effort that scores well. No benchmark yet compares it with those modes.

Optimax is a cost-optimizing exokernel for Claude and Codex. It stays thin and leaves your session model in charge, and under it one layer manages the three scarce resources of an agent session: which model at which effort does each delegated task (process), what enters the context window (context), and what persists between sessions (memory). It runs on Claude Code and Codex. The current version is 0.7.6, it is MIT licensed, and it is made by Ālo Labs. Expect changes between versions.

These pages are for contributors and technical readers. They describe what the repository ships and how it behaves, and they say plainly where something is only instructions, only planned, or not verified.

## What Optimax is, technically

Optimax is a plugin for Claude Code and Codex. It is made of four kinds of artifact:

- **Skills**: Markdown instruction packages the host loads. Three ship in 0.7.6: `optimax` (routing policy), `review-ladder` (staged review and repair) and `context-stack` (installs and verifies the three-tool stack).
- **Standard-library Python scripts**: a serialized controller (`performance.py`), a pure ladder calculator, an activation resolver, an instruction audit, helpers for scheduling and native dispatch, and the context-stack installer `stack.py`.
- **Four hooks**: a read-only `SessionStart` hook that injects fixed context, a read-only `PreToolUse` dispatch guard that denies a helper dispatch with no run marker, or a follow-up to an assessed helper, in a session that is on, a read-only `UserPromptSubmit` check that blocks a review prompt with an invalid `optimax-stack:` line or no line when review tools are listed (a missing or unusable stack manifest permits omission; a present line must be valid and set `agentmemory=off`), and a read-only `Stop` hook that blocks a stop once while prepared runs are open. None of them can enable anything. A Codex review child has no stack-line check: Codex does not fire `UserPromptSubmit` for its task. See [review check limits](review-ladder.md).
- **A plain CSV ledger** per user and project, which holds the scores that drive routing.

Optimax provides instructions and a deterministic controller. Apart from the dispatch guard and the `Stop` hook, which act only where the host has trusted them, it cannot force a host to follow instructions. It cannot verify hidden native workers or change your chosen Orchestrator. The [architecture page](architecture.md) draws the boundary between what the code enforces and what the model is asked to do.

## How these docs are organised

| Group | Page | Answers |
| --- | --- | --- |
| Concepts | [Architecture](architecture.md) | What the parts are and how data flows between them |
| Concepts | [Routing policy](routing-policy.md) | Ladders, tiers, floors, the Advisor, the 0 to 5 rubric and the five-run rule |
| Concepts | [Ledger and controller](ledger-and-controller.md) | `performance.py`, the ledger format, locking, policy versions, activation defaults and the instruction audit |
| Concepts | [Context stack](context-stack.md) | Graphify, agentmemory and LeanCTX, `stack.py` and its consent model |
| Concepts | [Team score sync](team-sync.md) | Sharing the ledger through git |
| Concepts | [Review Ladder](review-ladder.md) | The fixed review and repair sweep |
| Concepts | [Hosts and native modes](hosts-and-native-modes.md) | Claude Code and Codex differences, hook trust, native orchestration limits |
| Contributing | [Contributing](contributing.md) | Repository layout, setup, TDD, pull requests |
| Contributing | [Testing and verification](testing-and-verification.md) | The test suites and what live acceptance covers |
| Contributing | [Releasing](releasing.md) | The release archive, manifests and catalog |
| Contributing | [The website](website.md) | This site's build, content contract and deployment |
| Contributing | [Roadmap](roadmap.md) | Planned work, clearly marked as not shipped |

## Where to start

- To understand the design, read [architecture](architecture.md), then [routing policy](routing-policy.md).
- To change the controller or the ledger, read [ledger and controller](ledger-and-controller.md) and then [contributing](contributing.md).
- To change how the three tools are installed or verified, read [context stack](context-stack.md).
- To add or edit a page on this site, read [the website](website.md).
- For the evidence behind dropping RTK and Context Mode from the stack, read the [three-tool stack research report](research/three-tool-stack.md).

## Conventions in these pages

- Commands and file paths are exact. Placeholders such as `PROJECTROOT` and `ACTUAL_USER_ID` stand for values you must establish yourself.
- Anything taken from the planning documents under `docs/next` is labelled as planned. Nothing on the [roadmap](roadmap.md) is shipped.
- Claims about live host behaviour carry a date and a host version, because host interfaces change. Prefer the host's own capability listing over any dated snapshot here.
- The primary sources are the repository files linked from each page, starting with the [README](https://github.com/alo-exp/optimax/blob/main/README.md), the [install guide](https://github.com/alo-exp/optimax/blob/main/INSTALL.md) and the [changelog](https://github.com/alo-exp/optimax/blob/main/CHANGELOG.md).
