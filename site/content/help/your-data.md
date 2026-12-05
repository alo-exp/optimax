---
title: Your data
summary: Where Optimax keeps your scores, settings and consent records, what is private, and what team sync publishes.
order: 24
group: Using Optimax
keywords: [data, privacy, ledger, model-perf, csv, preferences, consent, storage, files, telemetry, private, where are my scores]
---

Optimax keeps a small set of plain files. This page lists each one, what it holds, what stays private and what leaves your machine only if you choose it.

## The score ledger

Your scores live in a CSV file inside the project:

```text
<project root>/model-perf/<your-user-id>-model-perf.csv
```

- There is one ledger per user and project. The project root is the canonical primary checkout, even when work is launched from a linked git worktree.
- The user ID is found for you: your GitHub or GitLab login (read from local `gh`, git `github.user` or `glab` settings, never the network or a token), or the ID you give once. It is saved for the project in `identity.json`, in the same private folder as the project default (`.git/optimax/`, or `.optimax/` outside a git checkout), and never committed. Optimax never uses your git `user.email`, `user.name` or OS user name, and never takes an ID from another person's ledger file. Two different people are never merged into one file.
- It is an append-only event ledger. It records session on and off events, the contract for each delegated run, the host, role and tier, the requested model and effort, the rung and epoch, which rungs were available, each assessment and any effective-settings receipt, and each ladder move. Those are its documented contents.
- Never edit it by hand, delete failures or keep a second score file. The controller validates and replays it, and a hand edit can make it invalid.
- It is bound to the project. A ledger copied to a different path fails closed. The exception is a git-tracked ledger, which is bound to its repository, so a fresh clone elsewhere loads fine.
- Keep project ledgers private. The release archive excludes them.

If you deliberately move a project to a new folder, the old binding no longer matches and ordinary commands refuse. See [troubleshooting](troubleshooting.md#moved-or-copied-project).

## Preference files

Standing defaults hold consent metadata only. They never contain scores or session state.

| File | What it holds |
| --- | --- |
| `.git/optimax/activation.local.json` | Your project default, in a git project. Git never transmits it |
| `.optimax/activation.local.json` | Your project default in a project without a real `.git` folder (git-ignored) |
| `~/.optimax/activation.json` or `$OPTIMAX_PREFS_PATH` | Your user default |
| `.optimax/team.json` | A committed team setting that can only suggest a default and enable sync. Everyone who clones the repository sees it |

See [session controls](session-controls.md#standing-defaults) for how they apply.

## Context stack records

The [context stack](context-stack.md) keeps its own records under `~/.optimax/stack/` (the location can be overridden with `OPTIMAX_STACK_HOME`):

- `consent.json` records what you said yes to, per user. It is never read from a repository file, so a repository cannot grant consent for you.
- `receipts.json` records the MCP registrations Optimax projected into your host configuration.
- `backups/` holds a copy of every host file the stack edited, made before each edit.

- `manifest.json` is the stack manifest, the record of which tools the stack manages. Its schema is `optimax-context-stack/v1`, and the default path is `~/.optimax/stack/manifest.json`.

If you used Optimax 0.5 to 0.7.2, an older manifest (`five-tool-stack/v1`) may exist elsewhere on your machine. Since 0.7.3 Optimax reads it once, carries the three active tools over into its own manifest, and leaves the old file as it is: it is never changed or deleted. Commands that only look, such as `status`, `plan` and `verify`, write nothing and report the migration as pending until the first command that writes.

## Lock files

On Windows, controllers lock a per-project file under `~/.optimax/locks/`. Leave lock files alone while controllers might be running.

## What the hooks read

The read-only startup hook checks for the `model-perf/` folder and reads your standing default and `team.json`. When resolving identity, the hook may search candidate ledger bytes for the session ID. It does not replay or modify the ledger or follow symbolic links. A status-only hint on startup or clear does not resolve identity or read ledger contents. It writes nothing.

The read-only dispatch guard (added in 0.7.5) runs before each helper dispatch and, since 0.7.6, before each follow-up message to a helper. The read-only `Stop` hook (added in 0.7.6) uses the same script when the host is about to stop. In a session that is on, they read the session, run and assessment rows of the ledgers under `model-perf/` that hold the session, without a lock, to check the run marker in the brief (on Claude Code) or in the task name (on Codex), and to see which runs are still open. They scan at most 256 files and 1.5 seconds, and they write nothing.

## What leaves your machine

| Item | When |
| --- | --- |
| Ledger rows: user ID, session IDs, run IDs, model IDs, efforts, scores | Only if [team sync](team-sync.md) is enabled for the repository and a push happens. They then sit in git history |
| Documentation text for Graphify indexing | Graphify indexing of documentation and other non-code files may call an LLM API. The code-only index does not |
| LeanCTX usage telemetry | LeanCTX sends pseudonymous product telemetry by default: an install ID, version, OS and per-tool call counts, with no code, prompts or file names. You can turn it off with the `telemetry_off` opt-in |

Optimax asks before installing, wiring, retiring or starting anything in the context stack, and it tells you about the last two items first.

## If something goes wrong

- A ledger error or a refusal after moving a project: [troubleshooting](troubleshooting.md).
- You want to share the ledger with a team, or stop sharing it: [team sync](team-sync.md).
