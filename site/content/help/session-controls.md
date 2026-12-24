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
| `off --scope project` or `off --scope user` | Replace that scope's default with off; project scope can override broader defaults |

A bare `/optimax:optimax` or `$optimax` means `on`. These are instructions your host interprets. Optimax cannot promise that every host registers every slash command, so use the name your host discovered.

## What turns a session on

A session is on only in three cases:

1. You ran `on` in that session.
2. A standing default that you set yourself with `on --scope project` or `on --scope user` applies at session start.
3. An environment default `OPTIMAX_DEFAULT=on` (for example in a cloud container) is set for this environment.

In cases 2 and 3 the plugin's `SessionStart` hook only tells the model to run the explicit `on` flow at session start: the hook does not itself record an `on` event, and if the model skips that check the session stays off. Installing the plugin, loading the skill, a teammate's settings or a committed `.optimax/team.json` never turn a session on. An explicit `off` in a session always wins for that session. Casual wording such as "quick", "no setup" or "skip the bookkeeping" does not turn Optimax off: such words never waive activation, at startup, on resume or after compaction. Only you asking for `off` does.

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

Set `OPTIMAX_AUTOACTIVATE=0` in your environment to stop every standing default from applying, without deleting any of them. It is the quickest way to stop auto-activation. Sessions you turn on by hand with `on` still work. It also stops [team sync](team-sync.md), the scored dispatch and follow-up checks, and the `Stop` hook. The review checks keep running while it is set: only `OPTIMAX_GUARD=0` turns them off.

When you run `off` in a session that was auto-activated, use `off --scope project` for a project default, `off --scope user` for a user default, or unset `OPTIMAX_DEFAULT` for an environment default. A user-scope off cannot override a project default. `OPTIMAX_AUTOACTIVATE=0` is the kill switch.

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
| `OPTIMAX_AUTOACTIVATE=0` | Kill switch for all defaults, for sync, and for the dispatch rules and the `Stop` hook. The review checks stay on. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does |
| `OPTIMAX_GUARD=0` | Turns off the dispatch guard, the `Stop` hook and the review checks. The session stays on |
| `OPTIMAX_DEFAULT=on` or `off` | A default for this environment, for example a cloud container |
| `OPTIMAX_USER` | Your user ID for the environment layer. It overrides the GitHub or GitLab login Optimax would otherwise find. A Codex agent shell may not inherit it from your terminal: pass `--user` instead |
| `OPTIMAX_LOCK_TIMEOUT` | Seconds a controller command waits for the project lock before it gives up. Default 15, from 1 to 120 |
| `OPTIMAX_PREFS_PATH` | Where the user default file lives |
| `OPTIMAX_SYNC=0` | Personal opt-out from [team sync](team-sync.md) |

## Commands for helper runs

The controller commands below are normally run by the model. They are listed so you can read what it does. While the session is on, the `status` and `on` output prints ready-to-fill `prepare_template`, `prepare_advisor_template` and `assess_template` commands, one-line `--json` versions of them for a headless shell, the `receipt_command` template for your host, and a `pending_runs` list; an off or unset `status` still reports `pending_runs` (empty) and prints none of those templates. `prepare` prints the exact `receipt_command` for the run it reserved. Runs assessed without a receipt are listed as `unverified_runs`: they do not count toward model choice.

| Command | Effect |
| --- | --- |
| `prepare -` | Reserve a run for one helper. The JSON request goes on stdin (`prepare - <<'EOF'`) or in `--json`, so no temporary file is needed |
| `assess -` | Record the score of a finished helper, with the model and effort from its receipt. A receipt that differs from the reservation is recorded as excluded, never credited |
| `abandon <run_id> --reason "..."` | Close a run that will not be scored, including a finished helper with no recoverable receipt. Pass the known helper ID with `--agent-id` (Claude Code) or `--task-name` (Codex). It scores 0, never enters a window and does not cancel a running helper |
| `doctor` and `doctor --repair` | Check a ledger without changing it, or keep its longest valid prefix after saving a copy |

`off` works on a damaged ledger whose header is intact. It saves the original as `ledger_backup` (`<ledger>.corrupt-<time>`), cuts the file before the first row that does not validate (or after the last row that parses, when the end of the file cannot be read). It records a new off event only when the retained state needs one: a torn tail after a prefix that already has the session off appends no new event, so `changed` is false and `ledger_repaired` reports the repair on its own. A damaged first row is only appended to. It reports `ledger_damaged: false` when that leaves a ledger that loads, and `ledger_damaged: true` otherwise. If the header is not intact, `off` refuses: run `doctor --repair` and then `off` again if repair succeeds. If there are no valid rows to keep, repair refuses: move the ledger aside or restore it from git history or a backup. Alternatively, when `doctor` says the committed git copy is valid, `git -C <root> restore --source=HEAD --worktree -- <ledger>` and run `off` again. Assess or abandon pending runs before you turn a session off: runs prepared before `off` are recorded as ineligible.

## What the hooks do

The plugin ships four read-only hooks: `SessionStart`, the `PreToolUse` dispatch guard, the `UserPromptSubmit` review prompt check and `Stop`. Codex shows "Hooks need review" at startup until the hooks are trusted. When a default applies, `SessionStart` tells the model to run `status` and, if the session state is unset and the default is on, to run the explicit `on` flow with the default's source. On resume and after compaction it reminds the model to re-apply the enabled-session rules when a default is on or the project has a `model-perf/` folder. When resolving identity, the hook may search candidate ledger bytes for the session ID. It does not replay or modify the ledger or follow symbolic links. A status-only hint on startup or clear does not resolve identity or read ledger contents. It cannot enable anything, writes nothing and does not enforce anything. If the model ignores its context, the session stays off.

The second is the dispatch guard, added in 0.7.5. It runs before each helper dispatch, and, since 0.7.6, before each follow-up message to a helper. In a session that is on, it denies the dispatch unless the helper has a run marker from `prepare` or an explicit unscored escape. On Claude Code that marker is a line in the brief that reads exactly `optimax-run: <run_id>`. On Codex the brief is encrypted to hooks, so the marker is the task name. A helper that starts other helpers is guarded the same way. The guard also denies a message from the root to a helper whose run is assessed or abandoned, when the guard can match the target. Check host completion before messaging: steer a live helper or assess or abandon a finished one before preparing rework. It reads your ledger without a lock, only to learn whether the session is on and whether the marker is valid. It writes nothing, and it allows any dispatch it cannot judge. Like the other hooks, it cannot enable a session. For the message and the fix, see [a helper dispatch was denied by Optimax](troubleshooting.md#a-helper-dispatch-was-denied-by-optimax).

The `UserPromptSubmit` hook checks marked review prompts for a valid `optimax-stack:` line. The `Stop` hook runs the guard script as the host is about to stop. While the session is on and prepared runs are neither assessed nor abandoned, it blocks once per Stop chain and lists the open runs. It does not block when the payload lists a running background subagent. See [a stop was blocked](troubleshooting.md#claude-code-or-codex-will-not-stop). A Codex review child has no stack-line check: Codex does not fire `UserPromptSubmit` for its task. See [review check limits](../docs/review-ladder.md).

## If something goes wrong

- The default does not apply: [troubleshooting](troubleshooting.md#the-policy-does-not-activate).
- Status is off: [troubleshooting](troubleshooting.md#status-shows-off-or-unset).
- Auto-activation is refused: [troubleshooting](troubleshooting.md#auto-activation-is-refused).
- Where files live: [your data](your-data.md).
