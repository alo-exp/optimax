---
title: Cloud sessions and Claude Projects
summary: Keep Optimax defaults and learning in cloud sessions and Claude Projects, where the home folder does not persist.
order: 13
group: Getting started
keywords: [cloud, cloud sessions, claude projects, environment variables, OPTIMAX_DEFAULT, OPTIMAX_USER, OPTIMAX_PREFS_PATH, ephemeral, container, persistence]
---

A cloud session starts from a clean checkout in a fresh container, and your home folder (`~`) disappears with it. That affects two things Optimax keeps: your standing default and your score ledger. This page shows how to keep each.

## What is lost and what survives

| Item | Normal location | In a cloud container |
| --- | --- | --- |
| User default | `~/.optimax/activation.json` | Lost with the container |
| Project default | `.git/optimax/activation.local.json` or `.optimax/activation.local.json` | Lost unless the project folder persists |
| Score ledger | `model-perf/<user>-model-perf.csv` in the project | Lost unless it reaches git |

## Keep a default on in the cloud

Set environment variables in the cloud environment's settings, not in a file inside the container.

1. Open the variables section of your cloud environment.
2. Add `OPTIMAX_DEFAULT` with the value `on`.
3. Add `OPTIMAX_USER` with a stable identifier for yourself. Use something you would be willing to see in a ledger, because a synced ledger publishes it.
4. Start a new session.

Expected result: the startup hook tells the model a default applies, and the session turns on through the same explicit `on` flow. On Claude Code, when the shell can verify the environment default, the controller records `source: "auto:env"`.

On Codex, the startup hook identifies `OPTIMAX_DEFAULT` as the reason, but the controller records `source: "explicit"` for the printed command. The hook and the agent's shell may not share an environment. Run the printed `on` command without adding `--source`.

If your platform gives you a persistent project folder, you can instead point `OPTIMAX_PREFS_PATH` at a file there, for example:

```text
OPTIMAX_PREFS_PATH=/mnt/project-files/.optimax/activation.json
```

`OPTIMAX_PREFS_PATH` replaces the user default location, `~/.optimax/activation.json`. With it set, `/optimax:optimax on --scope user` writes the default to that file.

## Keep learning across threads

Each cloud thread is a fresh container and clone, so the ledger is lost with it and learning windows restart in every thread. To keep it, let the ledger reach git by opting your repository in to [team sync](team-sync.md):

```json
{"schema":1,"sync":"on"}
```

Save that as `.optimax/team.json`, commit it, and agree on it with your contributors first, because it publishes ledger data into your git history. Add `"suggest":"on"` if you also want a suggestion shown to people who have not enabled a default. In synced sessions the Orchestrator commits the ledger to the thread's own branch after each assessment and pushes before its final reply. The ledger reaches your default branch through your normal pull request, so the next thread's clone continues learning.

Setting `OPTIMAX_SYNC=1` does not enable sync on its own any more. Anyone can opt out with `OPTIMAX_SYNC=0`.

## Claude Projects

In Claude Projects, point `OPTIMAX_PREFS_PATH` at a persistent project folder such as `/mnt/project-files/.optimax/activation.json`, or set `OPTIMAX_DEFAULT` and `OPTIMAX_USER` in the environment, as above. Claude chat and similar surfaces may not expose controllable model and effort pairs for helpers. Optimax needs those controls to route work. If your surface does not offer them, Optimax cannot optimize there and reports that instead of promising it.

## A fallback if the hook does not fire

Whether plugin hooks synced through your account fire in cloud sessions has not been verified. Keep a note in the project, or in the project instructions, telling each thread to run `/optimax:optimax on` at the start. That explicit command always works when the plugin is available.

## Windows

Use an available Python 3 interpreter for the controller. Controllers sharing a project must use the same resolved user profile and be able to write its `~/.optimax/locks` cache. Network filesystems are unsupported. Native Windows installation and execution are untested.

## If something goes wrong

- A default does not apply in the cloud: see [troubleshooting](troubleshooting.md#the-policy-does-not-activate).
- Sync refuses: see [sync refusals](troubleshooting.md#sync-refusals).
- Which settings are stored where: [your data](your-data.md).
