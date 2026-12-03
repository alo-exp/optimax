---
title: Session controls and standing defaults
summary: Turn Optimax on or off for a session, set project or user defaults, use the kill switch, and understand which setting wins.
order: 20
group: Using Optimax
keywords: [on, off, status, scope, standing default, kill switch, OPTIMAX_AUTOACTIVATE, OPTIMAX_DEFAULT, precedence, activation, auto-activate, clear default]
---

You control Optimax with one command: `/optimax:optimax` in Claude Code or `$optimax` in Codex. This page covers the command, standing defaults that turn it on for you, the kill switch, and how Optimax decides when settings disagree.

## The commands

| Command (Claude Code, then Codex) | Effect |
| --- | --- |
| `/optimax:optimax on` or `$optimax on` | Enable the policy for this session |
| `/optimax:optimax off` or `$optimax off` | Disable it for this session |
| `/optimax:optimax status` or `$optimax status` | Show what applies here and why, without changing anything |
| `on --scope project` | On for every new session in this project |
| `on --scope user` | On for every project you open |
| `off --scope project` or `off --scope user` | Remove that default, or override a broader one |

A bare `/optimax:optimax` or `$optimax` means `on`. These are instructions your host interprets. Optimax cannot promise that every host registers every slash command, so use the name your host discovered.

## What turns a session on

A session is on only in two cases:

1. You ran `on` in that session.
2. A standing default that you set yourself with `on --scope project` or `on --scope user` applies at session start.

Installing the plugin, loading the skill, a teammate's settings or a committed `.optimax/team.json` never turn a session on. An explicit `off` in a session always wins for that session.

## Standing defaults

A standing default is your own saved choice to start sessions with Optimax on, or off.

```text
/optimax:optimax on --scope project
/optimax:optimax on --scope user
/optimax:optimax off --scope project
/optimax:optimax off --scope user
```

In Codex write the same with `$optimax`. Each new session then applies the default through the same explicit `on` path as typing it: instruction audit, recommendation and a disclosed source. A default is consent to run that flow, not an active session by itself.

Where defaults are stored:

| Scope | File |
| --- | --- |
| Project, in a git checkout | `.git/optimax/activation.local.json` (git never transmits it) |
| Project, without a real `.git` folder | `.optimax/activation.local.json` (git-ignored) |
| User | `~/.optimax/activation.json`, or the file named by `OPTIMAX_PREFS_PATH` |

A project default is bound to its checkout and must be owned by you. If it is copied from another checkout, moved with the project, or owned by someone else, it is ignored with a startup notice. A default saved under an older activation policy must be reconfirmed by running `on --scope` again.

### Inspect or remove a default

Run these from the installed plugin directory, replacing `<project>` with your project folder:

```sh
python3 -I -B skills/optimax/scripts/activation.py resolve --root <project>
python3 -I -B skills/optimax/scripts/activation.py clear-default --root <project> --scope project
python3 -I -B skills/optimax/scripts/activation.py clear-default --root <project> --scope user
```

`resolve` shows which default applies and why. `clear-default` removes a saved one. If you prefer, ask your agent to run them for you.

## The kill switch

Set `OPTIMAX_AUTOACTIVATE=0` in your environment to stop every standing default from applying, without deleting any of them. It is the quickest way to stop auto-activation. Sessions you turn on by hand with `on` still work. It also stops [team sync](team-sync.md) and the dispatch guard.

When you run `off` in a session that was auto-activated, Optimax reminds you that `off --scope project` or `off --scope user` stops auto-activation for good, and that `OPTIMAX_AUTOACTIVATE=0` is the kill switch.

## Which setting wins

From strongest to weakest:

| Rank | Setting | Notes |
| --- | --- | --- |
| 1 | `on` or `off` typed in this session | Always wins for that session |
| 2 | `OPTIMAX_AUTOACTIVATE=0` | No default applies |
| 3 | Project default | A project `off` beats a user `on` |
| 4 | `OPTIMAX_DEFAULT=on` or `off` | Per environment. Behaves like a project default in the cloud |
| 5 | User default | |
| 6 | Built in | Off |

A project default that exists but is invalid (corrupt, copied from another checkout, wrong owner, or saved under an older policy) does not fall through to lower layers. It blocks them, so nothing auto-activates until you fix it. Replace it with `on` or `off --scope project`, or remove it with `clear-default`.

## Other environment variables

| Variable | Use |
| --- | --- |
| `OPTIMAX_AUTOACTIVATE=0` | Kill switch for all defaults, for sync and for the dispatch guard |
| `OPTIMAX_GUARD=0` | Turns off the dispatch guard, which checks helper dispatches. The session stays on |
| `OPTIMAX_DEFAULT=on` or `off` | A default for this environment, for example a cloud container |
| `OPTIMAX_USER` | Your stable user ID for the environment layer |
| `OPTIMAX_PREFS_PATH` | Where the user default file lives |
| `OPTIMAX_SYNC=0` | Personal opt-out from [team sync](team-sync.md) |

## What the hooks do

The plugin ships two read-only hooks. The first is a `SessionStart` hook. When a default applies it tells the model to run `status` and, if the session state is unset and the default is on, to run the explicit `on` flow with the default's source. On resume and after compaction it reminds the model to re-apply the enabled-session rules when a default is on or the project has a `model-perf/` folder. The hook only checks that the folder exists. It cannot enable anything, writes nothing, never reads your ledger and does not enforce anything. If the model ignores its context, the session stays off.

The second is the dispatch guard, added in 0.7.5. It runs before each helper dispatch. In a session that is on, it denies the dispatch unless the helper has a run marker from `prepare` or an explicit unscored escape. On Claude Code that marker is a line in the brief. On Codex the brief is encrypted to hooks, so the marker is the task name. It reads your ledger without a lock, only to learn whether the session is on and whether the marker is valid. It writes nothing, and it allows any dispatch it cannot judge. It does not check `SendMessage`. Like the other hook, it cannot enable a session. For the message and the fix, see [a helper dispatch was denied by Optimax](troubleshooting.md#a-helper-dispatch-was-denied-by-optimax).

## If something goes wrong

- The default does not apply: [troubleshooting](troubleshooting.md#the-policy-does-not-activate).
- Status is off: [troubleshooting](troubleshooting.md#status-shows-off-or-unset).
- Auto-activation is refused: [troubleshooting](troubleshooting.md#auto-activation-is-refused).
- Where files live: [your data](your-data.md).
