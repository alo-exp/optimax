---
title: Ledger and controller
summary: The performance.py commands, the ledger's location, format and locking, policy versions, activation defaults and their precedence, and the activation instruction audit.
order: 22
group: Concepts
keywords: [ledger, controller, performance.py, csv, locking, prepare, assess, activation, precedence, instruction audit, policy version, relocation]
---

The controller is [`skills/optimax/scripts/performance.py`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/scripts/performance.py). It is the only writer of the score ledger and the only place that turns assessments into rung transitions. The normative reference is [`references/calculator.md`](https://github.com/alo-exp/optimax/blob/main/skills/optimax/references/calculator.md). The controller does not launch helpers, verify provider claims, authenticate users or change native settings. The host supplies trusted identity, session and receipt values.

## Commands

All commands take `--root` (the canonical primary project root), `--user` (optional: the ledger's user ID, found automatically when omitted) and `--session` (the host's trusted session ID). Replace the placeholders; never copy a sample identity into a real ledger. The trusted session ID is `$CLAUDE_CODE_SESSION_ID` on Claude Code and `$CODEX_THREAD_ID` on Codex, and the user ID is `$OPTIMAX_USER` when set, otherwise the ID the hook context names or the controller resolves itself (below). Do not invent an ID: a wrong session ID applies `on` to a phantom session, and a wrong user ID starts a second ledger file.

```sh
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID --platform claude --complexity low on
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID status
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID off
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID prepare prepare.json
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID assess assessment.json
python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session SESSION_ID adopt-policy
```

| Command | What it does |
| --- | --- |
| `on`, `off` | Enable or disable the policy for the session. `on` also returns an Orchestrator recommendation and runs the instruction audit. With `--scope project\|user` it also saves a standing default. |
| `status` | Reports `session_state` (`unset`, `on`, `off`), `source`, the resolved `activation` and the execution contract. Never writes. |
| `prepare FILE` | Selects a rung from the ledger and returns a flat reservation: `run_id`, `epoch`, `platform`, `role`, `family`, exact `model_id`, `effort` and `mode`. Adopts the current policy first if needed. |
| `assess FILE` | Records an independently reviewed score and effective-settings receipt for a prepared run, recomputing the window and any transition. The receipt comes from the host's own records, found with the read-only `scripts/receipt.py` (see [hosts and native modes](hosts-and-native-modes.md#dispatch-adapter)). |
| `adopt-policy` | Records adoption of the current policy version without fabricating a launch. Idempotent. |
| `import-history FILE` | Imports historical rows from a JSON request as excluded legacy events, never as eligible assessments. Non-string keys anywhere in the payload are rejected before any mutation. |
| `relocate FILE` | Appends an old-to-new project binding after a deliberate move. |
| `sync [--push]`, `reconcile` | Git sync of the ledger. See [team score sync](team-sync.md). |

`prepare` takes a request such as `{"platform":"codex","role":"executor","tier":"low","models":{"terra":"gpt-6.1-terra","sol":"gpt-6.2-sol"},"available_steps":[0,1,2,3,4,5,6],"mode":"direct"}`. An Advisor request omits `tier` (or sends `null`) and adds `advice_level`; when known, `purpose` (`planning`, `design` or `execution`), `complexity` and a boolean `needed` let the shared consultation gate validate the request. `mode` is `direct`, `codex-ultra` or `claude-ultracode`; it is attribution and never activates a host feature. The model IDs in the documentation are dated examples, not capability discovery: reuse each track's recorded `model_id` from `status`, and a request that goes back to an id the track already left is refused unless it sets `allow_model_revert` to `true`.

Use the marker for the host that dispatches the helper:

- Claude Code puts the `brief_marker` line (`optimax-run: <run_id>`) on its own line in the helper's brief.
- Codex puts `task_name_marker` in `task_name`, for example `{"task_name":"ox_1a2b3c4d5e6f"}` if `prepare` returned `ox_1a2b3c4d5e6f`. The dispatch guard does not check the brief marker on Codex.

The markers are not stored in the ledger.

`assess` takes a run ID, an integer score from 0 to 5, `effective_model_id`, `effective_effort`, a distinct `execution_id` and an explicit boolean `verified`. Omitting `verified` rejects the request and leaves the run available for correction. `verified: false` records an unverified, ineligible outcome. Booleans are not accepted as scores. A resubmitted identical assessment does not create a second eligible result.

Two further scripts are relevant. `ladder.py` is a pure calculator: given a JSON request with a track, available rungs and attributed assessments it returns `selected_step`, `selected_family`, `selected_effort`, `reason`, `eligible_count`, `excluded_count`, `window_run_ids`, `average` and `reset_required`, and it performs no writes. `work_breakdown.py` reads one JSON object on stdin and returns a readiness snapshot and execution checkpoints. See [routing policy](routing-policy.md) for the rules they implement.

## Ledger location and identity

The ledger is exactly `PROJECTROOT/model-perf/<actual-user-id>-model-perf.csv`. `PROJECTROOT` is the canonical primary checkout, including when work starts in a linked worktree. There is no second score store, state sidecar or transition log. The Optimax repository's own `.gitignore` excludes `model-perf/`, and project ledgers should be kept private unless the project opts in to [team score sync](team-sync.md).

The user ID is resolved, not guessed. `--user` is optional; without it (or with `--user auto`) the controller tries, in order: `--user`, `OPTIMAX_USER`, the one ledger that already holds the session, the project's saved id (`identity.json`, in the same folder as the project default, never committed), a valid project or user activation record, then the login of the GitHub CLI (`gh`), a global git `github.user` or the GitLab CLI (`glab`), lowercased. The result is reported as `user` and `user_source` (and `user_note`), output only and never stored in the ledger. If none exists it stops with `--user auto found no user id` and the session asks the user once; if the detected login matches no ledger and the project has other unsynced history, it can stop with `--user auto needs a choice` so you can choose which ledger to continue or start a new one. A legacy `auto-model-perf.csv` (any casing) is ignored; it does not count as a session holder or trigger that question. `on` saves the id for the project, and `on --pin-user` replaces a different saved one. `activation.py user --root R` is read-only. It skips the git `github.user` lookup (it never starts git), so when the id would come from `git config github.user` it reports none, even though the hook and the controller would find it. Detection reads local config files and makes at most one `git config --global` lookup. It uses no network or token, never reads git `user.email` or `user.name`, and never takes an OS user name or a ledger file name just because it is the only one. The git lookup has about 5 seconds in the controller and 0.5 seconds in `SessionStart`. If git times out, the resolver ignores GitLab candidates but can still use a GitHub CLI candidate. If no ID resolves, the prompt says git was too slow to read `github.user`: set `OPTIMAX_USER` or pass `--user`. A sanitized email, OS username or display name is not enough if it could collide or name the wrong person, and a session must never fall back to `id -un` or invent one. The controller validates that the ID is a safe single filename component and rejects traversal, separators, symlink redirection and a file that belongs to another identity.

## Format

The schema 2 file is an append-only CSV with eleven columns:

```csv
schema_version,sequence,timestamp,event_type,user_id,platform,role,tier,run_id,epoch,data
```

`data` is compact JSON holding the event payload. Events record trusted session controls, prepare and launch contracts, role, host, routing tier, requested model and effort, rung and epoch, capability availability, assessments, effective runtime receipts and transitions. The `tier` column is the Executor's routing tier; it is blank for Advisor and non-track events. Never hand-edit rows or delete failures. The controller validates and replays the file, and versioned event validation, stable run IDs and assessment deduplication stop replayed results from inflating a window.

Schema 1 ledgers are read without modification and upgraded losslessly to schema 2 on the next real mutation. Status and idempotent operations never force an upgrade. The earlier five-column `subagent-model-scores.csv` is historical evidence. It lacks reliable attribution, cannot drive new learning, and can be preserved only as excluded legacy events.

## Locking and durability

Writers serialize on a POSIX `flock` of the project directory, or on Windows an `msvcrt` lock on a per-project file at `~/.optimax/locks/<project-hash>.lock`. Windows controllers sharing a project must share the same resolved user profile and a writable lock cache. If the cache is unavailable the command fails without a ledger change. Lock files stay after use. The locks coordinate cooperating controllers only: a non-cooperating writer that replaces the ledger can be overwritten.

On POSIX, successful mutations `fsync` the ledger directory while holding the lock. An error after publication can leave a complete, readable ledger whose durability is unconfirmed, and the controller does not roll it back. Retrying an unchanged `on`, `off`, identical assessment or `adopt-policy` re-attempts the directory sync. The Windows branch does not provide this directory-sync confirmation, and native Windows execution is untested; portable regression tests cover the locking paths on POSIX.

If a CSV parse error occurs, the controller falls back to an isolated `python3 -I` child with a larger parser limit, handing it the already-open ledger descriptor. Validation stays in the parent. A field over the writer's private size ceiling raises `ValueError` and preserves the original ledger.

## Repository binding and relocation

A ledger records the root that created it. A git-tracked ledger is bound to its repository, not its path. A recorded root that differs from `PROJECTROOT` is accepted only when the git toplevel equals `PROJECTROOT`, the exact ledger path is committed in `HEAD` (or in `MERGE_HEAD` during a merge), and that committed copy validates for the same `user_id`, shares the working metadata row and is a prefix of the working rows. An index entry alone never counts. A copied, forged or untracked ledger at another path fails closed.

For a deliberate move of an untracked ledger, `relocate` takes `{"from_root":"/verified/previous/canonical/root"}`. First verify the old and new project identities and stop controllers using the old location. The command appends the binding without rewriting prior events, and older controllers cannot read a relocated ledger. A moved or copied project also invalidates its saved project default.

## Policy versions and adoption

The ledger is event-sourced, and policy versions are separate from the CSV schema. The current policy is `optimal-ultra-ladder-v7`. `adopt-policy`, or the first successful `prepare`, adopts atomically, stepping through v2, v3, v4, v5 and v6 to v7 when needed. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. Update every machine and thread that shares a synced ledger before any of them adopts v7. `status` reports `pending_migrations`, the retired tracks that the next `prepare` will migrate. Adoption preserves historical attribution and never rewrites outcomes to fit new pairs. See [routing policy](routing-policy.md#policy-versions) for what each version changed.

## Activation defaults and precedence

Installing the plugin enables nothing. A session is on only after an explicit `on`, or when a standing default the user set with `on --scope project|user` or `OPTIMAX_DEFAULT=on` applies at session start. The default is applied through the same `on` path, with a fresh instruction audit and recommendation, and its source is disclosed; the hook does not itself record an `on` event.

Each layer is tri-state (on, off, unset) and the first set layer wins:

| Rank | Layer | Notes |
| --- | --- | --- |
| 1 | Explicit session `on` or `off` | Read from `status`; wins for that session |
| 2 | `OPTIMAX_AUTOACTIVATE=0` | Kill switch: no default applies |
| 3 | Project preference | `PROJECTROOT/.git/optimax/activation.local.json` in a real `.git` directory, else `PROJECTROOT/.optimax/activation.local.json` (gitignored) |
| 4 | `OPTIMAX_DEFAULT=on\|off` | Per environment; acts like project scope in the cloud |
| 5 | User preference | `$OPTIMAX_PREFS_PATH`, else `~/.optimax/activation.json` |
| 6 | Built-in | Off |

Properties that affect how you change this code:

- **Consent record.** The saved record is `{"schema":1,"user_id","default","scope","policy_version","set_at","set_by":"explicit"}` with `policy_version` `activation-v1`, independent of the ladder policy version. Project records also carry the canonical `root` and, outside git, a `root_id`. A record from another checkout, owned by another POSIX user, saved under an older activation policy, or otherwise invalid is ignored with a reason code (`foreign_pref`, `corrupt_pref`, `user_mismatch`, `reconfirm_required`), and an invalid project preference blocks the lower layers rather than falling through. A valid project `off` wins.
- **`on --source`.** Accepts `explicit`, `auto:project`, `auto:env` or `auto:user`. An `auto:*` source is refused unless `activation.py resolve` confirms a matching default, and is refused when the session already has any `on` or `off` event.
- **Team file.** A committed `PROJECTROOT/.optimax/team.json` never enables activation. Its schema is strict: `{"schema":1}` plus at least one of `suggest` and `sync`, each `"on"` or `"off"`. `suggest` yields at most one line recommending `on --scope project`. `sync` is covered in [team score sync](team-sync.md).
- **The hook.** `activation.py hook` is read-only, always exits 0 and prints only fixed-template context. On startup it tells the model to run `status` and, if the session is unset and a default is on, the explicit `on --source auto:*` flow. On resume and compaction it reminds the model to re-apply the enabled-session execution contract when a default is on or `model-perf/` exists. When resolving identity, the hook may search candidate ledger bytes for the session ID. It does not replay or modify the ledger or follow symbolic links. A status-only hint on startup or clear does not resolve identity or read ledger contents. This mitigates drift and is not enforcement.
- **The dispatch guard.** `dispatch_guard.py` is a read-only `PreToolUse` hook, added in 0.7.5. In a session that is on, it denies a helper dispatch unless the helper carries a run marker from `prepare` for a run reserved in this session and generation, or an unscored escape. On Claude Code the marker is a brief line that is exactly `optimax-run: <run_id>` (one distinct marker per brief, not inside a code fence; the same line twice is allowed), and the escapes are `optimax-run: unscored (review|research|native)`. `research` and `native` are accepted only for read-only agent types. `controller-error` is no longer an escape on Claude Code (0.7.6): the deny prints a hint line with the `off` and `doctor` commands. On Codex (`spawn_agent` or `collaborationspawn_agent`) the brief is encrypted to hooks, so the guard reads the last `/`-segment of the task name: `ox_` plus the first 12 hex characters of the run ID with an optional `_label`, or one of the escapes `ox_unscored_review` and `ox_unscored_research`. `ox_unscored_research` is refused for an `agent_type` of `worker`. There is no model and effort fallback, no `native` escape and no `controller_error` escape on Codex. With a valid token, readable spawn `model` and `reasoning_effort` values are checked against the reservation; fix any mismatch using the same token. In a guarded on session the `ox_guard_selftest` denial confirms only the tested `PreToolUse` call. Nested helpers are guarded like the root. From the root, a follow-up to a helper whose run is assessed or abandoned is denied when the guard can match the target (`SendMessage`, `followup_task`, `send_message`). Until the run is closed, the guard cannot tell a finished helper from a running one. Check host completion before messaging. The guard reads every ledger under `model-perf/` that holds the session (at most 256 files and 1.5 seconds), tolerates a damaged row, writes nothing, and allows any dispatch it cannot judge. `OPTIMAX_GUARD=0` turns all of it off. `OPTIMAX_AUTOACTIVATE=0` turns off the scored dispatch rules, the follow-up checks and the Stop hook, but not the review checks, which only `OPTIMAX_GUARD=0` turns off.
- **The Stop hook.** The same script on the `Stop` event, added in 0.7.6. In a session that is on, it blocks once per Stop chain while this session holds prepared runs that are neither assessed nor abandoned. It prints `status`, receipt lookup and `abandon` commands, and points to `assess_json_template` in `status` to build one `assess --json` command with the actual receipt, score and verification decision. For a finished helper with no recoverable receipt, report requested-only attribution and close it with `abandon` and the known helper ID. The Stop command uses `--agent-id` for a uniquely identified Claude helper and `--no-helper-id` when no helper can be identified; supply the known helper ID instead whenever available. It never blocks when `stop_hook_active` is set, for a nested sender, while a background subagent runs, or on a damaged ledger.
- **Controller input and recovery.** `prepare` and `assess` read their JSON from a file, from stdin (`prepare -`) or from `--json`. `abandon <run_id> --reason` closes a run that will never be assessed. `doctor` and `doctor --repair` check and repair a damaged ledger. `off` works on a ledger whose header is intact: it saves the original (`ledger_backup`, `<ledger>.corrupt-<time>`), cuts the file before the first row that does not validate. It records a new off event only when the retained state needs one: a torn tail after a prefix that already has the session off appends no new event, so `changed` is false and `ledger_repaired` reports the repair on its own. A damaged first row is only appended to. With an unsupported or corrupt header, `off` cannot be recorded. If `doctor` validates the committed copy, run its printed restore command, `git -C <root> restore --source=HEAD --worktree -- <ledger>`, then retry `off`. Otherwise try `doctor --repair` and then `off`; if no valid row can be kept, recover from git history or a backup first. `--exact-root` and `--allow-second-user` override the primary-checkout and one-user-per-session rules, and `--user auto` reads the id from an activation record. `OPTIMAX_LOCK_TIMEOUT` sets how long a command waits for the lock.
- **Output keys and templates.** The controller adds output-only keys and never stores them: while the session is on, `status` and `on` print `prepare_template`, `prepare_advisor_template` and `assess_template` (stdin forms), the one-line `prepare_json_template`, `prepare_advisor_json_template` and `assess_json_template` for a headless shell, `receipt_command` and `assess_instruction`; an off or unset `status` prints none of them (the templates, `receipt_command` and `assess_instruction`), but `status` always reports `pending_runs` (empty while off or unset); `prepare` returns the exact `receipt_command` for its run. Runs assessed with `verified` false are listed as `unverified_runs` (with `unverified_runs_count` and `unverified_runs_hint`), and `assess` adds `unverified_notice`. On Codex, `guard_trust` comes with `hooks_trust` for each hook, and `on` adds `required_next_step` (the guard self-test). `sync` and `reconcile` from a linked worktree can add `linked_worktree_note`, and `stray_ledger` is not reported for a copy that is only a prefix of the primary checkout's ledger. `off` on a torn ledger reports `ledger_backup`. A session or thread id that starts with a dash is printed in the `=` form (`--session=<id>`, `--session-id=<id>`).
- **One timestamp grammar.** The calculator and the ledger share one timestamp grammar on Python 3.9 to 3.15: a date, `T` or a space, `hh:mm` with optional `:ss` and a fraction of 1 to 9 digits after a dot or comma, then `Z` or an offset `+hh`, `+hhmm` or `+hh:mm`. It is narrower than Python 3.11's `fromisoformat` on purpose.
- **Resolving and clearing.** `activation.py resolve --root PROJECT` prints the resolved default as JSON, and `activation.py clear-default --root PROJECT --scope project|user` removes a saved default. `resolve` never runs git, so a team `"sync":"on"` reads as `team_unverified` there.
- **Cloud.** `~` is ephemeral in cloud sessions. Use `OPTIMAX_DEFAULT`, `OPTIMAX_USER` or `OPTIMAX_PREFS_PATH`, as [INSTALL.md](https://github.com/alo-exp/optimax/blob/main/INSTALL.md) describes. Whether account-synced plugin hooks fire in cloud sessions is unverified.

## Instruction audit

Every explicit `on`, including a repeated one, performs a fresh, bounded read of instruction-file candidates and returns `instruction_audit` with `candidates`, `findings`, `coverage` (always `complete: false` with its gaps) and `host_confirmed_loaded`, which holds only host assertions. On Claude it checks conventional global and local `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` candidates. On Codex it checks global candidates and project candidates from the nearest Git root to the current directory. `status` and `off` do no audit I/O.

You can run it alone with `scripts/instruction_audit.py --platform codex|claude`, optionally with `--instruction-context` JSON of host facts. A candidate is not proof of loading, and a lack of regex hits does not establish compatibility. The host must semantically review potential conflicts about fixed helper models, delegation or Advisor limits, and assessment or storage rules against their priority and scope. The audit never edits instructions, changes models, adds an approval gate or claims interception, and a conflict blocks only the affected scope.
