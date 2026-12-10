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

The context-stack auto-install consent (0.7.7, `on --auto-install`) is a separate local file. It is never written to `team.json` or any committed file. Outside a git checkout, Optimax refuses to save project auto-install consent if it cannot ensure that `.optimax/.gitignore` contains the `activation*.json` rule.

| File | What it holds |
| --- | --- |
| `activation-stack.local.json` | Your project consent to the auto-install, beside the project default (`.git/optimax/`, or `.optimax/` outside a git checkout, git-ignored there). Mode 0600 |
| `~/.optimax/activation-stack.json` | Your user consent to the auto-install, beside the user default. Mode 0600 |

## Run usage

Since 0.7.7, `assess` can record what a helper run used. When the assessment carries the receipt's `source_path` as `usage`, an observation is appended to a local sidecar:

```text
<project root>/.git/optimax/usage.local.jsonl     (in a git checkout)
<project root>/.optimax/usage.local.jsonl         (outside git)
```

- Each line holds the run id, the session and its generation, the platform, role, tier, model and effort, the request count, the token counts by kind, a list-price cost estimate, the run's turn and token budgets, `over_budget`, a status and reason, and the time it was recorded. It holds no prompt, brief, code or file content.
- The file is created with mode 0600. Inside `.git/` git never transmits it. Outside git the folder gets a `usage*.jsonl` git-ignore line, and when that line cannot be written nothing is recorded (`not_recorded`). The sidecar is never committed, never synced and never part of the ledger.
- A retry can append another observation until usage is measured. Budgets and status count only the last observation per run.
- `status` reads at most the last 2 MiB of it for its usage section, and `prepare` reads it to size turn budgets.


## Context stack records

The [context stack](context-stack.md) keeps its own records under `~/.optimax/stack/` (the location can be overridden with `OPTIMAX_STACK_HOME`):

- `consent.json` records what you said yes to, per user. It is never read from a repository file, so a repository cannot grant consent for you.
- `receipts.json` records the MCP registrations Optimax projected into your host configuration.
- `backups/` holds a copy of every host file the stack edited, made before each edit.

- `manifest.json` is the stack manifest, the record of which tools the stack manages. Its schema is `optimax-context-stack/v1`, and the default path is `~/.optimax/stack/manifest.json`.
- `auto_install.json` records your consent to `stack.py ensure` installing the missing tools, with the hash of the pins table you agreed to (0.7.7). It lapses when the pins table changes.
- `ensure-state.json` holds the auto-installer's state: the per-host and per-tool failure back-offs.
- `install-log.jsonl` (`~/.optimax/stack/install-log.jsonl`) logs one line per install attempt: the time, the tool, its pinned version, the channel, the installer command, the outcome, how long it took and where the consent came from. `ensure.out` holds the output of a detached `ensure` run. Both rotate to `.1` at 256 KiB and are written with mode 0600.
- `bin/` and `node_modules/` hold the tools that `ensure` installed (`~/.optimax/stack/bin`, or `$OPTIMAX_STACK_HOME/bin`).

If you used Optimax 0.5 to 0.7.2, an older manifest (`five-tool-stack/v1`) may exist elsewhere on your machine. Since 0.7.3 Optimax reads it once, carries the three active tools over into its own manifest, and leaves the old file as it is: it is never changed or deleted. Commands that only look, such as `status`, `plan` and `verify`, write nothing and report the migration as pending until the first command that writes.

## Lock files

On Windows, controllers lock a per-project file under `~/.optimax/locks/`. Leave lock files alone while controllers might be running.

## What the hooks read

The read-only startup hook never opens your ledger. It checks that the `model-perf/` folder exists and lists its file names only to match a detected id's spelling. It also reads your standing default and `team.json`. It writes nothing.

The read-only dispatch guard (added in 0.7.5) runs before each helper dispatch and, since 0.7.6, before each follow-up message to a helper. The read-only `Stop` hook (added in 0.7.6) uses the same script when the host is about to stop. In a session that is on, they read the session, run and assessment rows of the ledgers under `model-perf/` that hold the session, without a lock, to check the run marker in the brief (on Claude Code) or in the task name (on Codex), and to see which runs are still open. They scan at most 256 files and 1.5 seconds, and they write nothing.

Since 0.7.7 the hooks also read these files, and still write nothing:

- **The settings check.** On Claude Code, when a standing default is on, or on resume or compact when a ledger exists, the startup hook reads the Claude settings files: `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR/settings.json`), the project's `.claude/settings.json` and `.claude/settings.local.json`, and checks whether `~/.claude/agents/general-purpose.md` exists. It reads only the cost settings it reports. `status` reads the same files for its `settings` section. Optimax never writes a settings file.
- **The guard on every Bash call.** The dispatch guard now runs on every `Bash` call. A command that names no context-stack tool is allowed before any file is read. A command that names one (`lean-ctx`, `agentmemory`, its loopback port or `stack.py`) makes the guard read the session's transcript up to its first prompt, to see whether this is a review.
- **The transcript tail on prompts.** In a session that is on, the `UserPromptSubmit` hook reads at most the last 256 KiB of the session transcript, for the token counts of the latest assistant record and its time. It reads the ledgers only when the context-size line would be added.
- **The `SubagentStart` hook.** When a helper starts, this hook reads the context-stack manifest (`~/.optimax/stack/manifest.json`) and your recorded wire consent, to give the helper the routing line the main thread got. It reads no ledger.

## What leaves your machine

| Item | When |
| --- | --- |
| Ledger rows: user ID, session IDs, run IDs, model IDs, efforts, scores | Only if [team sync](team-sync.md) is enabled for the repository and a push happens. They then sit in git history |
| Repository code, for a team Graphify map | Only if you run `stack.py knowledge` and its CI workflow runs. The map is built from code only, with no LLM step and no secret, and is published to the `optimax-knowledge` branch (or `docs/knowledge/`) |
| LeanCTX usage telemetry | LeanCTX sends pseudonymous product telemetry by default: an install ID, version, OS and per-tool call counts, with no code, prompts or file names. You can turn it off with the `telemetry_off` opt-in |

Optimax asks before installing, wiring, retiring or starting anything in the context stack, and it tells you about the last two items first.

## If something goes wrong

- A ledger error or a refusal after moving a project: [troubleshooting](troubleshooting.md).
- You want to share the ledger with a team, or stop sharing it: [team sync](team-sync.md).
