---
title: Team score sync
summary: How a repository can opt in to syncing the score ledger through git, the gate rules, the main-wins reconcile algorithm and its safety properties.
order: 24
group: Concepts
keywords: [team sync, team.json, ledger sync, reconcile, git, main wins, epoch re-anchor, publication notice, cloud sessions, OPTIMAX_SYNC]
---

Cloud sessions start from a clean checkout, and parallel threads each learn something. Team score sync lets a repository carry the ledger through git so that learning survives. It was introduced as an opt-in in 0.4.0 and became a per-project setting in 0.6.0. The code is the `sync` and `reconcile` commands of `performance.py`. The normative text is [`references/calculator.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/calculator.md#ledger-git-sync) and the [policy reference](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/policy.md).

## Enabling it

Sync is enabled per project, never per person, by committing this file as `.optimax/team.json`:

```json
{"schema":1,"sync":"on"}
```

From the project root, create `.optimax/team.json` with the example above if it is missing. If it already exists, set `"sync":"on"` in that file and keep any existing `"suggest"` setting. This command commits only `.optimax/team.json`; unrelated staged changes stay staged.

```sh
git add .optimax/team.json && git commit -m "Enable Optimax ledger sync" -- .optimax/team.json
```

`"suggest":"on"` may be added; it only suggests `on --scope project`. The schema is strict: `"schema":1` plus at least one of `suggest` and `sync`, each `"on"` or `"off"`, and no other key. Anything else has no effect and reports `corrupt_team`. `"sync":"off"` is an explicit project-level off, equivalent to absent.

The setting applies to everyone who runs Optimax in that repository. A synced ledger publishes user IDs, session IDs, run IDs, exact model IDs, efforts and scores into git history, and removing them later requires rewriting history. Agree on it with contributors first. The first sync returns a fixed `publication_notice` that must be shown to the user. `--sync` on `on --scope` was retired in 0.6.0 and is refused.

## The gate

`performance.sync_gate`, built on `activation.sync_state`, decides whether sync acts. It checks, in order:

| Order | Check | Result |
| --- | --- | --- |
| 1 | `OPTIMAX_AUTOACTIVATE=0` | off (`kill_switch`) |
| 2 | `OPTIMAX_SYNC=0` | off (`sync_off`); a personal opt-out that beats the team setting |
| 3 | `.optimax/team.json` with `"sync":"on"`, committed in git `HEAD` | on, source `team` |
| 4 | Anything else | off (`sync_disabled`) with detail reasons |

For check 3, "committed" means `git ls-tree HEAD -- .optimax/team.json` lists a regular file and its blob equals the working file byte for byte, so an uncommitted, staged-only or locally modified edit cannot silently enable publishing (`team_not_committed`, `team_modified`). `HEAD` includes local, unpushed commits, so the check stops accidents and not a deliberate local commit; `OPTIMAX_SYNC=0` remains each person's opt-out. Neither the file nor `.optimax` may be a symbolic link (`team_symlink`). The check runs in the checkout being synced (the `--root` given to `sync`), so a linked worktree follows its own branch's file, and that root must be the git toplevel (`team_unverified` otherwise). `OPTIMAX_SYNC=1` alone never enables sync (`team_sync_required`), and consent files saved by 0.4.0 and 0.5.0 are ignored and reported as `sync_consent_ignored`.

Even with the gate on, `sync` and `reconcile` refuse with `session_not_on` unless the `--session` they are given is on in the ledger. With no ledger yet they change nothing and exit 0. The relevant fields are `{"status":"nothing_to_commit","reasons":["no_ledger"]}` for `sync` and `{"status":"no_ledger","reasons":["no_ledger"]}` for `reconcile`. When `sync` reports `nothing_to_commit`, check `reasons`: `no_ledger` distinguishes a missing ledger from an existing ledger with nothing to commit. `sync --push` does not contact the remote when the ledger is missing or the session is not on. So `team.json` only matters in sessions that are already on, and it never turns Optimax on. Hooks never sync; the Orchestrator's explicit `performance.py sync` runs sync git operations. SessionStart may also run a bounded, read-only git config lookup for identity.

## The workflow

When sync is enabled, the Orchestrator follows this contract:

```sh
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root PROJECTROOT --user ACTUAL_USER_ID --session SESSION_ID sync          # commit only, after each successful assess
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root PROJECTROOT --user ACTUAL_USER_ID --session SESSION_ID sync --push   # once, before the final reply or your own push
```

`sync` returns JSON with `status` (`disabled`, `refused`, `committed`, `nothing_to_commit`, `pushed`, `commit_failed`, `push_failed` or `merge_resolved`), `committed`, `pushed`, `branch` and `reasons`. Exit status is 1 for `refused`, `commit_failed` and `push_failed`, and 0 otherwise.

## What sync does

1. Requires `PROJECTROOT` to be the git toplevel. A session run from a linked worktree records its ledger in the primary checkout; syncing from the worktree acts on the worktree's own committed copy and its own branch. To sync the session's learning, rerun with the primary checkout as `PROJECTROOT`. A plain subdirectory is refused with `root_not_primary_checkout` instead of syncing the primary checkout. Sync refuses a detached HEAD (`detached_head`), the remote default branch (`default_branch`) and `main`, `master`, `trunk`, `release/*` or any comma-separated glob in `OPTIMAX_SYNC_PROTECTED` (`protected_branch`).
2. Under the ledger lock, loads and replays the ledger and refuses an invalid one (`ledger_invalid`).
3. Stages and commits only the exact ledger path, with `git add -f` and `git commit --only` using literal pathspecs. Other staged changes stay staged. It never passes `--no-verify`, so a rejecting hook returns `commit_failed` with the hook output, and sync stops.
4. With `--push`, fetches the default branch into `refs/remotes/origin/<default>` under the ledger lock and reconciles if the fetch succeeds. It then stages and commits the ledger. If the fetch failed, it reports `fetch_failed` and does not push. Otherwise it runs `git push origin HEAD:refs/heads/<branch>` outside the lock. It never forces.
5. On staging, staged-diff or commit failure, sync rolls back its changes to the working ledger and its index entry. A rejected push after a successful local commit reports `push_failed` with `committed: true` and leaves the local commit in place.

To learn the default branch with `--push`, sync always asks the remote (`git ls-remote --symref origin HEAD`) because a local `origin/HEAD` can be stale. If the remote cannot answer it refuses with `default_branch_unknown`. Without `--push`, a missing `origin/HEAD` refuses with the same reason; fix it with `git remote set-head origin --auto`.

Network retries are limited. Only network-looking failures on git's own `fatal:` or `error:` lines are retried, up to four times after 2, 4, 8 and 16 seconds. Rejections, hook refusals, HTTP 4xx responses and timed-out pushes are not retried, and a rejection returns `push_rejected` at once.

## Reconcile: main wins, replay ours

`reconcile` runs inside `sync --push`, and can run alone. It does no network access and changes only the ledger file, working against the already-fetched default branch.

- If that revision has no ledger, ours stands (`ours_stands`). If its rows are a prefix of ours, nothing changes (`up_to_date`).
- Otherwise main's validated rows become the base; a schema-2 base stays first and byte-identical in the working ledger, and only the replayed suffix is serialized. A schema-1 base is upgraded to schema 2 on write, retaining its event history but not its serialized bytes. Our rows after the longest common prefix are replayed in order through the controller's own validation.
- A launch is kept only if the merged state accepts it: its epoch, rung, model, effort, session and generation must still match.
- A launch that differs only in its epoch is re-anchored to main's current epoch (`reanchored`). This needs the same platform, role, tier, rung, exact model and model map, no reset pending, an epoch unknown to main, and a `previous_epoch` equal to main's current one. That is the case where two threads independently started the same track. A run from an earlier visit to a rung never joins a later visit.
- Each kept run's assessment is re-recorded through the normal path, so eligibility, exclusions and any promotion or demotion are recomputed on the merged window.
- A true mismatch, such as another rung after main promoted or another exact model or effort, is dropped and counted (`dropped_rows.mismatched_launch`), because the event model has no way to record a reservation outside the current epoch.
- Session IDs are unique, so every session's on and off rows that validate are kept. An unassessed launch of the current session is kept if it still validates (`kept_pending`); other unassessed launches are dropped. Our metadata and relocation rows are dropped.

The report lists `replayed`, `excluded`, `newly_excluded`, `reanchored`, `dropped`, `kept_pending` and `dropped_rows`. The rewrite is atomic and under the lock.

A pull request can still conflict in the ledger, because git cannot merge two appended tails. Merge the default branch into the thread branch, then run `sync --push` again. If the ledger is the conflicted file, `sync` resolves it (main's side wins and ours is replayed), stages it and returns `merge_resolved`. It does not commit during a merge, so conclude the merge with `git commit --no-edit` and run `sync --push` once more. A merge in progress without a ledger conflict is refused (`merge_in_progress`).

## Safety properties

- Activation stays a personal choice. A committed file cannot turn Optimax on, and sync acts only in an on session.
- It never force-pushes, never bypasses hooks, never syncs on the default or a protected branch, and commits only the ledger path.
- Hook neutralization is limited. Sync removes `core.hooksPath` entries and `include.*` or `includeIf.*` entries from environment git configuration, and refuses with `hooks_overridden` if a `core.hooksPath` value remains in command scope, or in global scope from an inherited `GIT_CONFIG_GLOBAL` that names a file other than `~/.gitconfig`. `url.*.insteadOf` and `credential.*` entries keep working.
- Commit hooks run while the ledger lock is held, so they must not call the controller.
- The branch name comes from `git symbolic-ref -q HEAD`, never `--short`, so a same-named tag cannot hide `main` or corrupt the push refspec.
- A git-tracked ledger is bound to its repository, which lets a fresh clone at another path load it. See [ledger and controller](ledger-and-controller.md#repository-binding-and-relocation).
- Older controllers read a `team.json` with a `sync` key as `corrupt_team`, so activation is unaffected, and their own sync gate never reads the file.

## Verification

Live acceptance, both on Claude Code 2.1.332 on Linux with a bare origin, was recorded on 29 November 2026 for the 0.4.0 candidate and on 30 November 2026 for the 0.6.0 candidate. The 0.6.0 run exercised the team gate and its refusals (`team_sync_required`, `team_modified`, `team_sync_off`, `sync_off`, `kill_switch`, `session_not_on`, `default_branch`), confirmed that `team.json` alone does not activate a session, and confirmed that a fresh clone after merge loads the ledger. The 0.4.0 run exercised a two-thread reconcile (A's rows first and byte-identical, two re-anchored) and the merge-resolution flow. A Codex smoke test of the released 0.4.0 package ran a prepare, assess and `sync --push` on a branch, with the old `OPTIMAX_SYNC=1` enabler. No Codex run of the 0.6.0 team gate is recorded, and Windows was not exercised for sync. The behaviour is also covered by `tests/test_ledger_sync.py`, which uses real temporary git repositories. See [testing and verification](testing-and-verification.md).
