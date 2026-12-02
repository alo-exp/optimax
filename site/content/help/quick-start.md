---
title: Quick start
summary: Turn Optimax on for a session, check its status, and know what you will see while it works.
order: 12
group: Getting started
keywords: [quick start, turn on, enable, activate, status, off, first session, orchestrator recommendation, instruction audit, checkpoint]
---

This page takes you from an installed plugin to a working session in four steps. If you have not installed it yet, start with [install](install.md).

## Turn it on

In Claude Code:

```text
/optimax:optimax on
```

In Codex:

```text
$optimax on
```

A bare `/optimax:optimax` or `$optimax` does the same as `on`. This enables the policy for the current session only.

## What happens when you turn it on

Every explicit `on`, even a repeated one, does three things before the policy applies.

1. **An instruction audit.** Optimax reads the conventional instruction files for your host: `AGENTS.md` candidates on Codex, and `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` candidates on Claude. Your host then reviews whether any of them restrict model or effort choices, delegation, Advisor use or score storage. The audit lists potential conflicts. It cannot prove which files your host actually loaded, so treat it as a check, not a ruling. If something conflicts, only the affected work is blocked and the rest continues.
2. **An Orchestrator recommendation.** For a low-complexity task Optimax recommends Claude Haiku XHigh or Codex Terra Medium. For anything else it recommends Claude Sonnet High or Codex Terra High. If the task level is unknown it says it assumed the conservative non-low case. If your current model already matches, it says so. It never switches your model or effort. You decide.
3. **A disclosed source.** The result says whether the session was turned on explicitly or by a standing default, and which one.

## Check status

```text
/optimax:optimax status
```

```text
$optimax status
```

Status reports what applies in this session and why. Look for these fields:

| Field | Meaning |
| --- | --- |
| `session_state` | `unset` (not on yet), `on` or `off` for this session |
| `source` | How the latest state was set: `explicit`, or `auto:project`, `auto:env`, `auto:user` for a standing default |
| `activation` | The standing default that applies (`on`, `off` or `unset`), its source, and a list of `reasons` such as `kill_switch` |

Running `status` never turns Optimax on and does not write anything.

## What you will see while it is on

- **Delegation.** Optimax hands substantive work (implementation, writing tests, research, documentation, release preparation) to bounded Executors, even small tasks. The Orchestrator coordinates, reviews and verifies. Before each substantive phase it shows a visible checkpoint naming who owns the work.
- **Advisor consultation.** Before any plan or design is finalized, the Orchestrator consults an Advisor in a separate call, then checks the advice itself.
- **Test-first briefs.** Briefs for code changes require a failing test first, then the smallest fix, then a passing run.
- **Reports.** Each delegated run is reported with its requested model and effort, and the verified effective settings or an explicit note that they are unknown, followed by the independent assessment and the ladder decision.

See [how routing works](how-routing-works.md) for the reasoning behind these.

## Turn it off

```text
/optimax:optimax off
```

```text
$optimax off
```

`off` ends the policy for this session only. Dispatch policy, the required Advisor consultation and score learning stop. Work already in flight is allowed to finish safely, and prior evidence is kept. Work finished while off is not silently added to your learned scores. `off` does not uninstall the plugin or change your model or native settings.

To keep Optimax on or off beyond this session, see [session controls](session-controls.md).

## If something goes wrong

- `status` shows `unset` or `off` when you expected `on`: see [troubleshooting](troubleshooting.md#status-shows-off-or-unset).
- Nothing happens when you run the command: see [troubleshooting](troubleshooting.md#the-policy-does-not-activate).
- The instruction audit reports a conflict: this is a prompt to review that file, not an error. See the [FAQ](faq.md).
