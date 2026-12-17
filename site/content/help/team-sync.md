---
title: Team score sync
summary: Share the Optimax score ledger through git so cloud threads and teammates keep learning, and how to opt out.
order: 23
group: Using Optimax
keywords: [team sync, ledger sync, team.json, git, OPTIMAX_SYNC, publication notice, cloud threads, shared learning, reconcile, opt out]
---

Cloud threads and parallel sessions each start from a clean checkout, so each one learns something and then forgets it. Ledger git sync lets a repository opt in to committing the score ledger to the thread's branch and pushing it, so the learning reaches the default branch through your normal pull request and the next session continues from it.

Read [what gets published](#what-gets-published) before you turn it on. Sync is a decision for the whole repository, not for one person.

## Enable sync for a repository

Sync is enabled per project, never per person, by one committed file. Start in the project root.

Create `.optimax/team.json` with `{"schema":1,"sync":"on"}` if it is missing. If it already exists, set `"sync":"on"` in that file and keep any existing `"suggest"` setting. This command commits only `.optimax/team.json`; unrelated staged changes stay staged.

```sh
git add .optimax/team.json && git commit -m "Enable Optimax ledger sync" -- .optimax/team.json
```

Rules for the file:

- It must be committed in git `HEAD`, unchanged. An uncommitted, staged-only or edited file does not count.
- It must not be a symbolic link, and neither may the `.optimax` folder.
- The project root must be the git top-level folder.
- The format is strict: `"schema":1` plus at least one of `"suggest"` and `"sync"`, each `"on"` or `"off"`, and no other keys. Anything else has no effect. `"sync":"off"` is an explicit project-level off.
- You can add `"suggest":"on"` to show people a suggestion to set their own project default. It never turns anything on for them.

## When sync acts

Sync acts only in a session that is already on. With no ledger, `sync` and `reconcile` exit 0 without changing anything. The relevant fields are `{"status":"nothing_to_commit","reasons":["no_ledger"]}` for `sync` and `{"status":"no_ledger","reasons":["no_ledger"]}` for `reconcile`. When `sync` reports `nothing_to_commit`, check `reasons`: `no_ledger` means the ledger is missing, not that it is unchanged. `sync --push` does not contact the remote when the ledger is missing or the session is off. The team file never turns Optimax on. `OPTIMAX_SYNC=1` on its own no longer enables sync, and `on --scope ... --sync` is refused. Consent files saved by 0.4.0 or 0.5.0 are ignored and reported.

In an enabled, on session, the Orchestrator does the following, and you do not run anything yourself:

1. After each successful assessment, it runs `sync`, which commits only the ledger file to your thread branch.
2. Once before its final reply, or before it pushes your own work, it runs `sync --push`.

For reference, these are the commands it runs, from the installed plugin folder, with your project root, your stable user ID and the session ID filled in:

```sh
python3 -I -B skills/optimax/scripts/performance.py --root <project> --user <user-id> --session <session-id> sync
python3 -I -B skills/optimax/scripts/performance.py --root <project> --user <user-id> --session <session-id> sync --push
```

The hook never runs sync.

## What sync does and does not do

- It commits only the exact ledger path. Other staged changes stay staged. A session in a linked worktree records learning in the primary checkout's ledger. Syncing the worktree acts on its own committed ledger copy and its own branch. To publish the learning, rerun sync with the primary checkout. Give sync the checkout root, not a subdirectory (`root_not_primary_checkout`).
- It never force-pushes and never bypasses your git hooks. On staging, staged-diff or commit failure, sync rolls back its changes to the working ledger and its index entry. A rejected push after a successful local commit reports `push_failed` with `committed: true` and leaves the local commit in place.
- It refuses on a detached HEAD, on the remote's default branch, on `main`, `master`, `trunk` and `release/*`, and on any branch matching the comma-separated globs in `OPTIMAX_SYNC_PROTECTED`.
- It fetches the default branch and brings the ledger in line with it before pushing. If the fetch fails, sync can still commit locally but does not push. The default branch wins: its rows stay first and unchanged, and your session's rows are replayed on top through the controller's normal validation. A row that no longer fits the merged history, for example a run for a rung the default branch has since moved away from, is dropped and counted in the report.
- Network failures are retried a few times. A rejection is returned at once.

## What gets published

A synced ledger puts these into your git history: your user ID, session IDs, run IDs, model IDs, effort levels and scores. Anyone who can read the repository or its pushed branches can see them, and removing them later means rewriting history.

The team file applies to everyone who runs Optimax in that repository, so every such person's ledger is committed unless they opt out. Before you commit it:

1. Use only a stable user ID you are willing to publish.
2. Tell your contributors and agree on it.
3. Do not enable it in a repository whose readers should not see this data.

The first sync that publishes a ledger returns a fixed publication notice saying this, and Optimax shows it to you.

## Opt out

- **For yourself:** set `OPTIMAX_SYNC=0` in your environment. It beats the team file.
- **Auto-activation switch:** `OPTIMAX_AUTOACTIVATE=0` also stops sync.
- **For the repository:** change the file to `"sync":"off"`, or remove it, and commit that.

## Check whether sync is enabled

Run status:

```text
/optimax:optimax status
```

In the `activation` section, `sync` is true or false, `sync_source` is `team` when the committed file enables it, and `sync_reasons` gives the first reason it is off or on, followed by details.

## Fix a pull request that conflicts in the ledger

Git cannot merge two appended ledger tails, so a pull request can still conflict in the ledger file.

1. Merge the default branch into your thread branch: `git fetch origin && git merge origin/<default>`.
2. Run `sync --push` again. If the ledger is the conflicted file, sync resolves it (the default branch's version wins and yours is replayed), stages it and returns `merge_resolved`. It does not commit during a merge.
3. Finish the merge you started: `git commit --no-edit`.
4. Run `sync --push` once more.

A merge in progress without a ledger conflict is refused until you finish it.

## Limits

- Live testing exercised sync with Claude Code on Linux. A Codex smoke test of the released 0.4.0 package ran `prepare`, `assess` and `sync --push` on a branch, using the old `OPTIMAX_SYNC=1` enabler. No Codex run of the 0.6.0 team gate is recorded, and Windows was not exercised for sync.
- The ledger commit runs your repository's commit hooks while the ledger is locked, so those hooks must not call the controller.
- Older controllers (0.3.0 to 0.5.0) read a team file with a `sync` key as invalid. This does not affect activation, and they never sync from it.

## If something goes wrong

Sync reports a status (`disabled`, `refused`, `commit_failed`, `push_failed` and so on) and a list of reasons. See [sync refusals](troubleshooting.md#sync-refusals) for what each means and the fix. For where the ledger lives, see [your data](your-data.md).
