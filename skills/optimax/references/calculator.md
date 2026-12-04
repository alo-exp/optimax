# Persistent controller and read-only calculator

Use Python 3 and the bundled `scripts/performance.py` for normal operation. The controller persists the canonical per-user/project CSV, validates and replays its versioned events, and serializes updates using POSIX `flock` on the project directory, or on Windows `msvcrt` locking of a per-project file at `~/.optimax/locks/<project-hash>.lock` outside the project. Windows controllers for a project must share the same resolved user profile on a local filesystem with a writable profile cache. Different temporary-directory environments do not change the lock namespace. Lock files remain after use; do not remove them while controllers may be active. An unavailable cache fails without a temporary-directory fallback or ledger mutation. Lock contention is retried every 50 ms. After 2 seconds the controller prints `waiting for the project lock...` on stderr. It gives up with an error after `OPTIMAX_LOCK_TIMEOUT` seconds (default 15, clamped to 1 through 120). Other locking errors are reported. A host without the required filesystem/locking support must report that blocker rather than claim persisted continuity. The host supplies trusted identity/session values and authentic execution metadata; neither script authenticates those values or launches agents.

The locks coordinate cooperating controllers; all ledger writers must use the same shared lock. Keep the ledger itself, project root, its ancestors, and the ledger directory stable while a controller runs. Replacing an existing ledger is not an atomic replace-if-unchanged operation: a replacement by a noncooperating writer can be overwritten. Pinned POSIX descriptors keep publication anchored to the opened directory; identity checks before and after publication detect observed movement, including movement during publication or synchronization, but cannot prevent movement after the final observation. A binding error after publication can leave complete updated history in the moved original object while a replacement path remains unchanged. Locate and independently verify that original history before recovery; `status` on an empty replacement project is not proof of recovery. The controller does not delete or roll back published history when reporting such an error.

The controller preserves the parent interpreter's `csv.field_size_limit`, including when imported or used alongside unrelated CSV readers. It first parses with the parent's strict `DictReader`. On `csv.Error`, it discards the partial parse, rewinds the same already-open guarded ledger stream, and passes that descriptor as stdin to fixed stdlib-only code in an isolated `sys.executable -I` child with `shell=False`; it never reopens the ledger pathname. Only the child configures a larger parser limit. Header, schema, identity and event-replay validation remain in the parent. A helper startup, parse or response error fails without changing the ledger.

The writer and isolated codec share a private decoded-character ceiling: the smaller of `sys.maxsize` and the platform's signed C-long maximum, supporting older Python codecs as well as newer ones. Every header and serialized event field is checked before final publication. CSV quote expansion and UTF-8 byte length do not count, while JSON escape characters stored inside `data` do count. A field over the private ceiling raises `ValueError`, preserves the original ledger, and removes the pending file. The caller's mutable global CSV limit does not change this write bound.

The fallback adds process startup and serialization work only after a CSV parse error. It requires a runnable matching Python executable, stdlib modules, and permission to spawn a process with the opened file as stdin. It retains the existing lock and directory guard until reading completes. It holds parsed rows and the helper response in memory; available memory and OS resource policy bound large histories. There is no arbitrary helper timeout. Cancellation kills and waits for the child before propagating the interruption and closing the guarded stream. POSIX descriptor anchoring and cancellation are tested; native Windows process/handle behavior remains unqualified.

`Engine.import_history` accepts a list of JSON objects and requires string keys in every nested object, including objects inside arrays or tuples. Non-string keys raise `ValueError` before any mutation; the API does not coerce numeric, boolean, or null keys to strings or merge colliding keys. This tightens the Python API compatibility contract for inputs that older versions sometimes accepted through JSON key coercion. Normal CLI JSON objects already have string keys. Non-finite numbers and circular references remain rejected. Previously persisted valid history keeps its original digest and bytes, including compatible old records whose stored keys are already strings; damaged digests remain errors. Accepted string-key payload serialization and the private CSV size ceiling are unchanged.

## Session and controller commands

Replace the example paths and identifiers with the canonical primary project root, the actual safe stable user ID established under [the policy](policy.md), and the host's trusted session ID. Do not copy a sample user identity into a real ledger. `--user` is optional since 0.7.6: leave it out (or pass `--user auto`) and the controller resolves the id itself, as [User id](#controller-commands-added-in-076) describes; the examples below keep `--user ACTUAL_USER_ID` to show the explicit form. The bare `$optimax` invocation in Codex or `/optimax:optimax` in Claude Code maps to `on`; `off` and `status` map to the matching commands. Running `status` alone does not enable the policy.

Every script call in these references uses one prefix, `python3 -I -B`. `-I` isolates the run from the working directory and from environment settings, and `-B` stops Python from writing `__pycache__` into the plugin folder. Each script also sets `sys.dont_write_bytecode` itself, so a run writes no `__pycache__` there even without `-B`. The developer test command in the last section is the only exception.

```sh
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform codex --complexity low on
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID status
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID adopt-policy
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID prepare - <<'EOF'
{...the prepare request as one JSON object...}
EOF
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID assess - <<'EOF'
{...the assess request as one JSON object...}
EOF
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID abandon RUN_ID --reason "helper never started"
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID doctor
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID doctor --repair
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID off
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform claude on --scope project
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID off --scope user
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform claude on --source auto:project
python3 -I -B /path/to/optimax/scripts/activation.py resolve --root /canonical/project
python3 -I -B /path/to/optimax/scripts/activation.py clear-default --root /canonical/project --scope project
python3 -I -B /path/to/optimax/scripts/activation.py user --root /canonical/project   # the user id Optimax would use; read-only
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --session TRUSTED_SESSION_ID --platform claude on --pin-user   # no --user: auto
python3 -I -B /path/to/optimax/scripts/activation.py hook   # reads SessionStart JSON on stdin; read-only
```

### Standing defaults

`on` and `off` accept `--scope project|user` (only for those commands). The controller first validates the target (`activation.check_target`: a bad `OPTIMAX_PREFS_PATH`, a symlinked `.optimax` or `.git/optimax`, etc. fail with no ledger change), then after the session change succeeds writes the consent record through `activation.py`: project scope to `PROJECTROOT/.git/optimax/activation.local.json` inside a real `.git` directory (git never transmits it; for a linked worktree, the primary checkout's `.git`), or, for a project root without one, `PROJECTROOT/.optimax/activation.local.json` (with a `.gitignore` for `activation*.json`), user scope to `$OPTIMAX_PREFS_PATH` or `~/.optimax/activation.json`. The response adds `activation_default` with the record (project records include `root`), plus `gitignore_warning` when `.optimax/.gitignore` could not be updated and `default_not_applied_warning` (with the resolve reasons) when re-resolving shows the saved record is not the one that applies. If the write fails after the ledger commit (a race), the response still exits 0 and carries `activation_default_error` instead. Without `--scope`, `on`/`off` change only the session. There is no `set-default` command; a default is written only by an explicit `on|off --scope`.

`on --source` accepts `explicit` (default), `auto:project`, `auto:env`, or `auto:user`. An `auto:*` source is accepted only when `activation.resolve` for the root returns `default` `on`, the same `source`, and (when it has one) the same user ID as `--user`; otherwise the command fails nonzero and writes nothing to the ledger. It is also refused, inside the ledger lock and without a write, when the session already has any `on` or `off` event. The audit and recommendation still run. The session event records `source`, and older controllers still load it.

`status`, `on`, and `off` responses add `session_state` (`unset`, `on`, `off`), `source` (of the latest session event, or `null`), and `activation`, the resolve result: `default` (`on`/`off`/`unset`), `source` (`auto:project`/`auto:env`/`auto:user`/`null`), `user_id`, `policy_version`, `suggest`, `team_sync` (the working `team.json`'s valid `sync` value or `null`), the ledger sync gate `sync` (bool), `sync_source` (`team` or `null`) and `sync_reasons` (gate reason first, then details; see below), and `reasons` (for example `kill_switch`, `reconfirm_required`, `corrupt_pref`, `foreign_pref`, `unsafe_user_id`, `user_mismatch`). `activation.py resolve --root R` prints the same object, except that it never runs git, so a team `"sync":"on"` shows `sync` false with `team_unverified`; `clear-default --root R --scope project|user` removes a saved default. `OPTIMAX_AUTOACTIVATE=0` disables any default, `OPTIMAX_DEFAULT=on|off` and `OPTIMAX_USER` supply the env layer, and `OPTIMAX_PREFS_PATH` relocates the user file. Precedence and consent semantics are in [the policy](policy.md#standing-defaults-and-activation-preferences).

`activation.py hook` is the plugin's read-only `SessionStart` hook: it exits 0, writes nothing, never reads ledger contents, and prints only fixed-template context with validated ids, including the user id it resolved and where it came from (it may run one short `git config --global` call, with a 0.5 second limit, and nothing else). It is context for the model, not enablement.

### Controller commands added in 0.7.6

0.7.6 changes input handling, refusals and output only. It stores no new ledger key and changes no stored meaning, so 0.7.4 and 0.7.5 controllers replay a 0.7.6 ledger identically.

- **Requests on stdin.** `prepare` and `assess` (and `import-history` and `relocate`) read their JSON from a file, from stdin with `-`, or inline with `--json`. Prefer `prepare - <<'EOF'` and `assess - <<'EOF'` with the JSON in the heredoc: it needs no temporary file and no shell variable. A request file inside `model-perf/` is refused. A request on stdin is limited to 4 MiB. A wrong field gives a one-line error that names the field.
- **Templates and pending runs.** `status` and `on` report `pending_runs`: each run of this session and generation that has no assessment, with its `run_id`, `role`, `tier`, `family`, `model_id`, `effort` and `age_seconds` (and, on Codex, its `task_name_marker`). While the session is on they also print three ready-to-fill commands in the stdin form: `prepare_template` (an Executor), `prepare_advisor_template` (an Advisor) and `assess_template`. Copy a template and fill the placeholders. `prepare` also returns `pending_runs`.
- **Pending and stale notices.** `status` for an off session lists `pending_runs_now_ineligible`: runs prepared before the session was turned off, which `assess` now records as ineligible (`session_disabled_or_changed`). For an on session, `stale_runs` lists runs prepared before the session was last turned off and on again, with the same effect. `off` reports `pending_runs_excluded_by_off` for the runs it just ended. Assess pending runs before turning the session off.
- **abandon.** `abandon <run_id> [--reason TEXT]` closes a prepared run that will never be assessed (the helper never started, was skipped or died). It appends an ordinary assessment row: score 0, `verified` false, the run's own model and effort, execution id `abandoned-<run_id>`. Replay excludes it as `unverified`, so it never enters a window, and older controllers read it as an assessment. `--reason` is echoed in the output and never stored. `abandon` refuses a run that is already assessed, a run that is not in this ledger, and a run another user prepared (the error asks for that run's `--user` and `--root`). It reports `assessed_from_other_session` when the run belongs to another session.
- **doctor.** `doctor` reads this user's ledger without a lock and writes nothing. It reports `healthy`, the row count, `first_bad` (file, row, line and reason) and `valid_prefix_rows`. `doctor --repair` keeps the longest valid prefix after saving a copy named `<ledger>.corrupt-<time>`, and says how many rows it discards. A ledger from a newer Optimax can look damaged: upgrade instead of repairing. Any command that meets a damaged ledger names the file, row, line and reason, and ends with the exact `doctor` command.
- **`off` on a damaged ledger.** When the ledger header is intact, `off` appends one well-formed row and reports `ledger_damaged: true` with `ledger_error`. The session is then off, and the other commands still fail until `doctor --repair`. When the header is not intact, `off` refuses and names `doctor --repair`.
- **Root normalisation.** The controller works on the primary checkout, as the guard does. `--root` at a subdirectory or a linked worktree is normalised, and the response carries `root_normalized_from`. When a ledger already exists at the given path for this user, the response adds `stray_ledger` with its path, its pending run count and the rerun hint. Nothing is migrated. `sync` and `reconcile` keep following the checkout they are given. `--exact-root` uses `--root` verbatim, so `assess` or `abandon` can close runs left in a ledger at a subdirectory or worktree. `--exact-root` is refused for `on` and `prepare` away from the primary checkout.
- **Second user.** A session that another user's ledger in this project already holds is refused by `on` and `off` (the error names the holders). `--allow-second-user` records it under `--user` anyway.
- **User id.** `--user` is optional; omitted, or `auto`, the controller resolves the id in this order and reports it in the output fields `user` and `user_source`, plus `user_note` when there is something to say (all output only, never stored in the ledger). 1. `--user <id>` (`flag`). 2. `OPTIMAX_USER` (`env`); an unsafe value stops with `unsafe_user_id` rather than falling through. 3. The one ledger in `model-perf/` that already holds this session (`session_ledger`). 4. The project's saved id, `identity.json` (`pin`), in the same folder as the project default: `PROJECTROOT/.git/optimax/` in a git checkout, or `PROJECTROOT/.optimax/` (which must be git-ignored) otherwise. It is owner-checked and never committed. 5. The id in a valid project or user activation record (`project_record`, `user_record`). 6. The login of the GitHub CLI (`gh`: `GH_CONFIG_DIR`, `XDG_CONFIG_HOME/gh`, or `~/.config/gh`, preferring the active `github.com` account), a global git `github.user`, or the GitLab CLI (`glab`) (`detected`; `user_source` is `gh`, `git_github_user` or `glab`). Detected ids are lowercased, and an existing ledger's spelling of the same id wins. It reads local config files and runs at most one short `git config --global` call; it never uses the network, a token, git `user.email` or `user.name`, or an OS user name, and it never takes an id from a ledger file name just because it is the only one. If nothing is found it stops: `--user auto found no user id`. Its message says to ask the user for their Optimax user id (the name used for their ledger file, never a name read from `model-perf/`), and it prints the `on --user <your-id> --platform <claude|codex>` command to run once you have the id. If the project already has an un-synced ledger under another id and the machine's login differs, it stops with `--user auto needs a choice`: ask the user once whether to continue the existing ledger or start a new one, and run the printed `on --user ...` command; the choice is then remembered. With team sync on, the detected id is used and the other ledgers are named in `user_note`. `on` saves the resolved id as the project's id when none is saved; `on --pin-user` replaces a different saved id (and is refused for other commands). `activation.py user --root R` prints the resolution as JSON without running a command or writing anything. The SessionStart hook and the dispatch guard use the same resolution, never write, and the guard never starts a process.
- **Model ids and efforts.** A model id is matched to the stored spelling before storage (case, vendor prefix and snapshot date aside), so a changed spelling does not start an epoch or trip the revert guard. `prepare` reports what it was given in `reported_model_ids`. `assess` does the same for a receipt, in `reported_model_id` and `reported_effort`. These are output only.
- **Assess refusals.** A run that is already assessed is reported first: `run <id> is already assessed (score S, verified true or false, <time>); nothing recorded`. Assessing it again with the same result is accepted and changes nothing; a different result is refused with `nothing recorded` too. A missing receipt field is named with the `receipt.py` command to run: the line lists every missing field and says which of them the receipt supplies. When only receipt fields are missing it reads `assess needs ... from the helper's receipt: <command>`.
- **assess from another session.** `assess` takes the run's own session. When `--session` differs from the run's session, the output carries `run_session`, `cross_session` and `assessed_from_other_session`. Use this to assess a run a previous session left behind.
- **Codex guard trust.** For `--platform codex`, `status`, `on` and `prepare` add `guard_trust`: `untrusted` (no Optimax `pre_tool_use` entry in `$CODEX_HOME/config.toml`), `unverified` (an entry exists, but only the self-test can prove the hook runs) or `unknown` (the config cannot be read). It is never `trusted`. With it come `guard_trust_instruction` and `guard_self_test`, which names the task `ox_guard_selftest` and the text a denial contains (`Optimax guard active`). `prepare` adds `guard_trust_notice` unless the hook entry exists.
- **Python.** The controller and the guard need Python 3.9 or newer.

### The dispatch guard

`dispatch_guard.py` is the plugin's read-only dispatch guard. One script serves two hooks: `PreToolUse` (matcher `^(Agent|Task|SendMessage)$|spawn_agent$|followup_task$|send_message$`) and `Stop`. It reads hook JSON on stdin and branches on `hook_event_name`. Only when the session is `on` in a ledger does it check anything, and it fails open: it allows on any doubt (no ledger, session off, unreadable or oversize ledger, an unexpected error, a spent scan budget). It takes no lock, writes nothing and runs no subprocess. `OPTIMAX_GUARD=0` turns it off, and so does the kill switch `OPTIMAX_AUTOACTIVATE=0`. It does nothing where the host has not trusted the hook, and a modified or untrusted hook means no guard at all. Run it with `-B`. It also sets `sys.dont_write_bytecode` itself, so it never leaves a `__pycache__` in the plugin folder.

What the guard accepts, by host:

- **Claude Code** (`Agent` or `Task`): the brief has a line that is exactly `optimax-run: <run_id>` naming an unassessed reservation from this session and its current generation. `prepare` returns that line as `brief_marker`. The line may have up to three leading spaces, trailing whitespace and one pair of wrapping backticks, and nothing else: no list mark, quote, bold, numbering, heading or trailing text. The guard reads the top-level string fields of the tool input, except `description`, and `items[].text`. A line inside a code fence (``` or ~~~) is ignored. More than one distinct marker line in a brief denies. The escapes `optimax-run: unscored (review)`, and `unscored (research)` or `unscored (native)` for read-only agent types, are accepted. `controller-error` is no longer an escape on Claude Code (0.7.6): the guard denies it with a hint line that names the `off` and `doctor` commands. `research` and `native` are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch), so an edit-capable agent type must be prepared. `review` is accepted for any agent type, because a reviewer runs the tests and is dispatched as a model-pinned custom agent type. When the Agent call carries its own `model` or `effort`, the guard checks it against the reservation. A `model` of another family is denied with `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>) or prepare a new run.`, and an `effort` that differs is denied with `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for effort <effort>. Pass effort: <effort> (and model: <family>) or prepare a new run.` An absent field allows, and a model picked only through a pinned agent type is not read. The receipt at `assess` is the backstop.
- **Codex** (exactly `spawn_agent` or `collaborationspawn_agent`; no other tool name, such as an `mcp__` tool, is a Codex spawn): Codex encrypts the helper brief for hooks, so the guard cannot read a marker in it and ignores any `optimax-run:` line in a readable field. Name the task with `task_name_marker` from `prepare`, which is `ox_` plus the first 12 hex characters of the run ID, for example `ox_1a2b3c4d5e6f_tests`. The last `/`-segment of `task_name` must fully match `ox_<12 hex>` with an optional `_label`, and its 12 characters must be the prefix of a pending Codex run of this session and generation. The Codex escapes are the task names `ox_unscored_review` and `ox_unscored_research`, each with an optional `_label`. `ox_unscored_research` is refused when the `agent_type` is `worker`, because a worker can edit. There is no `native` escape and no `controller_error` escape on Codex: `off` is the way out of a broken controller. There is no model or effort fallback, because every live Codex spawn payload carries a `task_name`. A spawn with no usable name is denied, and the text names the task name to use for each pending run. A reservation of the other platform never satisfies a spawn.
- **Self-test.** The task name `ox_guard_selftest` is always denied in an `on` session, with a message that starts `Optimax guard active (0.7.6)`. It starts no helper. On Codex, run it once after `on`. A spawn that goes through proves the hooks are not trusted.

Which ledgers it reads. The guard looks at every ledger under `model-perf/` that holds the session: named users first, then the newest files, at most 256 files and 2.5 seconds. The session is guarded if the latest session row of any holder says on, and a marker is valid if any such holder validates it. `OPTIMAX_USER` naming a ledger that holds the session selects that ledger alone. A damaged row never hides the session: the guard skips it, and a session known only from bad rows counts as on. The deny text then switches to a recovery variant that names `doctor` and `off`. The base directory comes from `CLAUDE_PROJECT_DIR` and then the payload `cwd` on Claude, and from the payload `cwd` and then `CLAUDE_PROJECT_DIR` on Codex (a Codex started from a Claude terminal can inherit another project's `CLAUDE_PROJECT_DIR`). It uses the primary checkout of each. Beyond 256 files or 2.5 seconds it allows.

Nested helpers are guarded like the root. A payload with a non-empty `agent_id`, `subagent_id`, `parent_session_id`, `parent_thread_id` or `agent_path` comes from a nested helper. It carries the root's `session_id`, and a Codex lead's own thread id is its `agent_id`. The dispatch is guarded when either session is on, and a reservation of either session is accepted. The deny text is addressed to a helper and never offers `off`.

Follow-ups. From the root only, a message to a helper whose run is already assessed is denied: Claude `SendMessage`, and Codex `followup_task` and `send_message` (also with a host prefix). On Claude the target is the `to` or `recipient` that equals the `execution_id` of an assessment. On Codex the last `/`-segment of `target` is the `ox_<12 hex>` marker of an assessed run. A message to a running or unknown helper, to a teammate, to `/root`, or from a nested helper to its parent is allowed. There is no escape: new or fix work is a new prepared dispatch.

The Stop hook. The same script, on the `Stop` event. In an `on` session it blocks once, with `{"decision": "block", "reason": ...}`, while this session and generation still hold prepared runs that are neither assessed nor abandoned. The reason lists up to four runs with the exact receipt, `assess` and `abandon` commands. Assess or abandon them, or say that a helper is still running. The Stop hook never blocks when `stop_hook_active` is set, for a nested sender, or while `background_tasks` lists a subagent that is still running, and a damaged ledger allows. A session that is explicitly off is never affected.

Standing default bypass. A session that no ledger holds, in a project whose standing default is on with a recorded user id and no kill switch, was never activated. A spawn is denied and the Stop hook blocks once, with the `on --source ... --platform ...` and `off` commands.

A denial starts with `Optimax dispatch guard: expected policy stop, not a crash.` and names the `prepare` command with a stdin heredoc example. The text is shell-safe. Claude Code shows it after its own `PreToolUse:Agent hook error:` prefix. Run `prepare` for the helper, then dispatch it again. The guard reads stdin with a 3.5 second deadline, so a hung writer cannot hang the host.

The guard cannot tell when one run ID is reused for two dispatches. It cannot stop the orchestrator from doing helper work itself without a dispatch, and it does nothing on a host that has not trusted the hook. The Codex trust steps are in [platforms](platforms.md#codex).

### Ledger git sync

Sync keeps model-perf learning when every thread is a fresh container and clone that can push only its own branch, with work reaching the default branch by pull request. It is enabled per project only: by `PROJECTROOT/.optimax/team.json` with `"sync":"on"` (for example `{"schema":1,"sync":"on"}`, `"suggest"` optional), committed unchanged in git `HEAD` and not symlinked. The gate (`performance.sync_gate`, built on `activation.sync_state`) checks, in order, `OPTIMAX_AUTOACTIVATE=0` (`kill_switch`), `OPTIMAX_SYNC=0` (`sync_off`), then the committed team setting (`team`). Otherwise `sync` and `reconcile` are no-ops whose `reasons` are `sync_disabled` followed by details: `team_sync_required` (`OPTIMAX_SYNC=1` without a committed team setting), `team_sync_off`, `team_not_committed`, `team_modified`, `team_symlink`, `team_unverified`, `corrupt_team`, `invalid_env_sync`, and `sync_consent_ignored` for a retired 0.4.0-0.5.0 consent file (`sync.local.json` or `sync.json`, left in place). An enabled result carries the same details as `sync_notes`. The gate verifies the checkout given as `--root` (its own `.optimax/team.json`, `HEAD` and toplevel), so a linked worktree follows its own branch and a subdirectory gives `team_unverified`; a local commit that was never pushed counts as committed. Both commands then refuse (`refused`, exit 1 for `sync`) with `session_not_on` unless `--session` is on in the ledger; during a merge that is read from our side of the conflicted ledger. `on --scope ... --sync` is refused before any write. See [the policy](policy.md#ledger-git-sync).

When sync is enabled, the Orchestrator runs `sync` (commit only) after each successful `assess`. It runs `sync --push` once before its final reply, or before it pushes its own work, whichever comes first. Hooks never run sync. In the cloud, commit `.optimax/team.json` with `"sync":"on"` to the repository and set `OPTIMAX_DEFAULT=on` and `OPTIMAX_USER=<stable id>` in the environment's variables.

```sh
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID sync
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID sync --push
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID reconcile
```

To enable sync for a repository, commit the team setting; it applies to everyone who runs Optimax there:

```sh
mkdir -p .optimax && printf '{"schema":1,"sync":"on"}\n' > .optimax/team.json
git add .optimax/team.json && git commit -m "Enable Optimax ledger sync"
```

`sync` first requires `PROJECTROOT` to be the git toplevel. It commits on `PROJECTROOT`'s own checkout and branch, so work in a linked worktree is not synced to that worktree's branch. It refuses (`status` `refused`, exit 1) on a detached HEAD (`detached_head`), on the remote default branch (`default_branch`), and on `main`, `master`, `trunk`, `release/*` or any comma-separated glob in `OPTIMAX_SYNC_PROTECTED` (`protected_branch`). Under the ledger lock it loads and replays the ledger and refuses an invalid one (`ledger_invalid`). It then runs `git add -f -- <ledger>` and `git commit --only -m "optimax: update model-perf ledger" -- ':(literal)<ledger>'`. Hook-free git commands run with `GIT_LITERAL_PATHSPECS=1`. `commit` and `push` run hooks, so they use `:(literal)` instead, which leaves hooks ordinary pathspec semantics. Inherited `GIT_GLOB_PATHSPECS`, `GIT_ICASE_PATHSPECS` and `GIT_NOGLOB_PATHSPECS` are removed, as are repository-redirecting variables such as `GIT_DIR`. Environment configuration (`GIT_CONFIG_COUNT`/`KEY_n`/`VALUE_n`, `GIT_CONFIG_PARAMETERS`) is kept, because cloud hosts use it for URL rewriting and credentials. Only entries that could disable hooks are removed:

- `core.hooksPath` entries;
- `include.*` and `includeIf.*` entries, renumbered, since an included file could set `core.hooksPath`;
- the whole `GIT_CONFIG_PARAMETERS` variable when it mentions either.

Sync then asks git with that final environment (`git config --show-scope --get-all core.hooksPath`). It refuses with `hooks_overridden` if a value has `command` scope, or `global` scope while an inherited `GIT_CONFIG_GLOBAL` names a file other than `~/.gitconfig`. `url.*.insteadOf` and `credential.*` entries keep working. The branch comes from `git symbolic-ref -q HEAD` with its `refs/heads/` prefix stripped, never `--short`, which yields `heads/<name>` when a same-named tag exists. That one name drives the protected-branch check and the push refspec. No other path is staged or committed, and other staged changes stay staged. It never passes `--no-verify`. A rejecting hook or other commit failure returns `commit_failed` (exit 1) with the hook output in `detail`, and sync stops there. On any failure after sync rewrote the ledger or staged it (`commit_failed`, `reconcile_failed`, `diff_failed`, `add_failed`), it restores both: the working ledger goes back to its pre-sync rows, and that path's index entry goes back exactly as it was (`restored`). An unchanged ledger reports `nothing_to_commit`.

With `--push`, network steps run outside the ledger lock. Sync fetches `+refs/heads/<default>:refs/remotes/origin/<default>` from `origin`. This explicit refspec still updates `origin/<default>` in a single-branch clone, and it updates only the remote-tracking ref. Under the lock, sync reconciles (below) and commits. Finally it runs `git push origin HEAD:refs/heads/<current branch>`. It never forces. Only network-looking failures are retried, up to 4 times after 2, 4, 8 and 16 seconds. These are DNS, connection, TLS and HTTP 5xx errors, matched only on git's own `fatal:`/`error:` lines and never on hook output. Nothing is retried when the output shows `failed to push some refs`, `hook declined`, `[rejected]`, `[remote rejected]`, `pre-push hook` or an HTTP 4xx, or when a push timed out, since a hung pre-push hook may be the cause. A rejection returns `push_rejected` at once. `Engine.sync(..., sleep=)` injects the sleep for tests.

Default-branch detection: a local `origin/HEAD` can be stale. With `--push`, sync therefore always asks the remote (`git ls-remote --symref origin HEAD`). It refuses if the current branch equals either the local `origin/HEAD` or the remote's answer, and it uses the remote's answer as the fetch and reconcile base (`default_branch` in the result). If the remote cannot answer, sync refuses with `default_branch_unknown`. Without `--push`, a missing `origin/HEAD` refuses with `default_branch_unknown` rather than guessing; fix it with `git remote set-head origin --auto`.

The JSON result has `status` (`disabled`, `refused`, `committed`, `nothing_to_commit`, `pushed`, `commit_failed`, `push_failed`, `merge_resolved`), `committed`, `pushed`, `branch` and `reasons`. As applicable it also has `sync_source`, `commit`, `detail`, `fetch_attempts`, `push_attempts`, `reconcile` and `next_step`. While the ledger is not yet in `HEAD`, the result carries the fixed `publication_notice`: the ledger's user id, session ids, run ids, model ids, efforts and scores will be in git history. Exit status is 1 for `refused`, `commit_failed` and `push_failed`, and 0 otherwise.

`reconcile`, which `sync --push` runs itself, applies "main wins, replay ours" against the already-fetched `refs/remotes/origin/<default>`. It does no network access and changes only the ledger file. If that revision has no ledger, ours stands (`ours_stands`). If its rows are a prefix of ours, nothing changes (`up_to_date`). Otherwise main's validated rows become the base and stay first and byte-identical, and our rows after the longest common prefix (same sequence and content) are replayed in order through the controller's replay validation:

- A launch is kept only if the merged state accepts it. Its epoch, rung, model, effort, session and generation must still match. The policy-adoption, transition and Advisor-context rows written by that same `prepare` go with it.
- Each assessment of a kept run is re-recorded through the normal assessment path, with its original timestamps. Eligibility, exclusions (for example `duplicate_execution` or `session_disabled_or_changed`) and any promotion or demotion are therefore recomputed on the merged window. A recomputed transition identical to ours keeps our epoch.
- A launch that differs only in its epoch is re-anchored to main's current epoch (`reanchored`), together with any Advisor-context row from the same `prepare`. This happens when main's current track has the same platform, role, tier, step, family, effort, exact model and model map, and the controller would launch there now (no reset pending). Two further conditions keep this to one visit to one rung. Our epoch must be unknown to main for that track, and our launch's `previous_epoch` must equal the current track's. This is the case where both threads started the same track. A run from an earlier visit (E1) is never moved into a later visit (E3) to the same rung; it is a true mismatch.
- A completed pair that is a true mismatch has no exclusion path in the event model, so it is dropped and counted (`dropped_rows.mismatched_launch`). Examples are another rung after main promoted, or another exact model or effort.
- Our metadata and relocation rows are dropped. Session ids are unique, so every session's on/off rows that still validate are kept in order, and launches and assessments of earlier sessions on the branch replay. The reconcile is refused rather than lose the current session's state.
- An unassessed launch of the current session is kept if it still validates (`kept_pending`), so an in-flight run can still be assessed. Other unassessed launches are dropped.

The report gives `replayed` (pairs recorded eligible), `excluded` (pairs recorded through the exclusion path), `newly_excluded`, `reanchored`, `dropped`, `kept_pending` and `dropped_rows` by event type. The rewrite is atomic and under the lock. A merged ledger whose recorded root is another checkout's loads only once a committed ledger vouches for it (see the binding rule). Standalone `reconcile` therefore refuses, without writing, a result that `HEAD` or `MERGE_HEAD` would not vouch for. `sync` commits it at once, and restores the previous ledger if that commit fails.

A pull request can still conflict in the ledger, because git cannot merge two appended tails. To fix it, merge the default branch into the thread branch (`git fetch origin && git merge origin/<default>`), then run `sync --push` again. If the ledger is the conflicted file, `sync` resolves it (main's stage wins and our stage is replayed), stages it, and returns `merge_resolved`. It does not commit during a merge, because `git commit --only` cannot run then. Conclude the merge you started with `git commit --no-edit`, then run `sync --push` once more. A merge in progress without a ledger conflict is refused (`merge_in_progress`): finish the merge first. Commit hooks run while the ledger lock is held, so they must not call this controller.

Compatibility: sync and reconcile write only existing event types and leave the metadata row unchanged, so an older controller reads a reconciled ledger whose recorded root is its own path. Older controllers keep the path-only binding, so they still refuse a tracked ledger in a clone at another path, as they did before. Older readers and `team.json`: 0.3.0-0.5.0 resolvers accept only `{"schema":1,"suggest":...}`, so a `team.json` with a `sync` key reads to them as `corrupt_team`. They then show no suggestion line, but their default, source and user id are unchanged, so activation is unaffected. Their sync gate never reads `team.json`, so a team setting never makes an older controller sync; an older controller still syncs with its own `OPTIMAX_SYNC=1` or consent file.

### Project relocation

When a project is deliberately moved, the ledger remains bound to its previously recorded canonical path and ordinary commands fail closed. The exception is a git-tracked ledger, which is bound to its repository rather than its path (see [the policy](policy.md#durable-identity-and-ledger)). A fresh clone at another path loads without relocation, and no relocation row is written. It needs a toplevel equal to `PROJECTROOT`, the ledger committed in `HEAD` with the same metadata row and those committed rows as a prefix of the working rows, and a matching `user_id`. First independently verify the old and new project identities and ensure all controllers using the old location have stopped. Run the current controller against the new canonical root with `relocate /path/to/relocation.json`, where the request is `{"from_root":"/verified/previous/canonical/root"}`. The operation validates the existing ledger and appends the old-to-new binding without rewriting prior events. A wrong origin or damaged history fails without changing the ledger. Use a controller version that understands relocation events afterward; older versions cannot read the relocated ledger. The command does not establish that a copied project is the same project: the operator must verify that fact before requesting it. A moved or copied project also invalidates its saved project default (`foreign_pref`, because the recorded root no longer matches), which blocks all standing defaults fail-safe and is announced at startup; run `on|off --scope project` at the new root to replace it, or `activation.py clear-default --root <project> --scope project`.

A relocation error after publication can leave the new binding visible with durability unconfirmed. Inspect `status` at the independently verified new root; status is not durability proof. If the new binding is already recorded, repeating relocation with the old origin correctly rejects it. To confirm the POSIX namespace without rewriting history, use `adopt-policy` only when status shows the policy is already current, or repeat unchanged `on`/`off` for a known existing session. These operations must succeed in syncing the ledger directory before acknowledging success. If status fails or the binding does not match the verified move, reverify project identity and origin instead of guessing another origin. This recovery does not provide POSIX directory-sync durability on Windows.

For `on`, `--platform` accepts `claude` or `codex`, and `--complexity` accepts `low`, `medium`, `high`, or `super_high`. Supply the observed host and current task context. The response includes `orchestrator_suggestion` with `applied: false` and a `recommendations` list. Every explicit `on` returns it, including an idempotent call. Omitting platform returns both hosts' suggestions; omitting complexity discloses a conservative Medium assumption. These flags and returned suggestions never change model, effort, or native controls. The host renders the recommendation, or states that the selected pair already meets it.

To preserve a known or possibly active native configuration in the recommendation, pass `--platform codex --native-context '{"mode":"codex-ultra","active":true,"model_id":"CURRENT_MODEL_ID","effort":"CURRENT_EFFORT"}' on` (use `claude-ultracode` with `claude`). `active` is `true`, `false`, or `null` for unknown; true and unknown require the current nonempty model ID and effort. Active or unknown context retains the current pair in the recommendation and includes the ordinary recommendation as `baseline`; `applied` remains false. False returns the ordinary baseline with context. This is advice only: it does not activate, disable, or cancel native work.

### Instruction audit on activation

Every explicit `on`, including an idempotent call, performs a fresh bounded read of instruction candidates and returns `instruction_audit`: `candidates` identify path, scope and read status; `findings` identify path, scope, category, line and excerpt; `coverage` reports `complete: false` and gaps; and `host_confirmed_loaded` contains only host assertions. Supply the actual platform and optional `--instruction-context` JSON with host-known facts. Its optional `cwd` must equal the actual working directory; `host_confirmed_loaded`, `codex_fallback_names`, and `codex_max_bytes` are caller claims subject to helper bounds, not independently authenticated host state. The Python controller accepts `instruction_context` on `Engine.set_enabled`. `status` and `off` do no instruction-audit I/O and do not alter the ledger for an audit.

The standalone read-only `scripts/instruction_audit.py --platform codex|claude` accepts the same optional `--instruction-context` JSON and can be run even when enabling the ledger fails. It provides bounded conventional discovery, not an exhaustive host-loader trace: Codex checks global candidates and project candidates from the nearest Git root to the current directory, including override and caller-supplied fallback names. If no Git root is found, it checks the current directory and reports a gap. The supplied Codex byte cap applies to Codex candidates, not Claude candidates. Claude checks conventional global and local `CLAUDE.md`, `CLAUDE.local.md`, and `AGENTS.md` candidates. Safe directory and file traversal is required; when the platform lacks the necessary primitives, affected sources remain unreviewed and coverage reports a gap. Host settings determine which files actually apply; rules, imports, managed instructions, unknown configuration and other host behavior can create gaps. A candidate is not proof it was loaded, and no regex hits do not establish compatibility.

The host must semantically review potential fixed helper model or effort, delegation or Advisor restrictions, and assessment, storage or performance-policy evidence against governing priority, scope and later conversation. Disclose conflicts and block only affected work while continuing authorized independent work; never infer permission for root fallback. Do not edit instructions, change models, add an approval gate, install or change host hooks or settings, or claim automatic interception as a consequence of the audit.

`adopt-policy` takes no request file and records adoption of `optimal-ultra-ladder-v6` when needed. The first successful `prepare` also adopts atomically. Status and idempotent adoption do not fabricate a launch. Adoption proceeds in order through v2, v3, v4 and v5 to v6. V5 keeps the Codex Executor and Advisor lineage, epochs and windows. Each retired Claude track starts a fresh epoch on the next prepare for its platform, role and tier, with reason `policy_migrated`, at the mapped v5 rung. Executor v4 rung 5 (Opus High) maps to rung 6 (Opus XHigh). Advisor v4 rung 1 (Opus High) maps to rung 2 (Opus XHigh), and rung 3 (Opus Max) maps to rung 3 (Fable High). Other mapped rungs keep their index. An unavailable mapped rung moves up under the normal capability rule, still as `policy_migrated`. The migration is never a performance promotion, and its window starts empty. A v4 Claude run assessed after adoption is excluded with `policy_changed`; a v4 Codex run stays eligible. A `design` track starts with reason `initial` unless a `business_doc` track migrated into it under v6, in which case it starts with `policy_migrated`. Under v6 every track except the `business_doc` tracks is kept, and each `business_doc` track moves to `design` on the next prepare for its platform, as described in [the policy](policy.md#policy-versions-and-adoption). A `business_doc` run assessed after adoption is excluded with `policy_changed`. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption (`invalid policy adoption`), so upgrade every machine and thread that shares a synced ledger together before adoption. Policy adoption and CSV schema upgrade are distinct; see [the policy](policy.md).

An example preparation request for a low-complexity Codex Executor is:

```json
{
  "platform": "codex",
  "role": "executor",
  "tier": "low",
  "models": {"terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol"},
  "available_steps": [0, 1, 2, 3, 4, 5, 6],
  "mode": "direct"
}
```

The Advisor has one performance track per platform and no complexity tier. Omit `tier` (or supply `null`) and specify the consultation's `advice_level`, for example:

```json
{
  "platform": "codex",
  "role": "advisor",
  "advice_level": "medium",
  "purpose": "planning",
  "complexity": "low",
  "models": {"sol": "gpt-6.2-sol", "astra": "gpt-6-astra"},
  "available_steps": [0, 1, 2],
  "mode": "direct"
}
```

A non-null Advisor tier is invalid. `advice_level` accepts `medium`, `high`, or `super_high` and defaults to `medium` when omitted for Advisor preparation. Their context floors are rungs 0/1/2: under v5, Claude Opus Medium, Fable Medium and Opus XHigh, and Codex Sol XHigh, Sol Max and Astra Max. Each preparation binds its level/floor to the run. Raising context enforces its floor; lowering context alone retains the current selected rung. Executor requests require their actual routing tier, with no new Super High Executor tier.

For Advisor preparation only, pass `purpose` (`planning`, `design`, or `execution`), task/consultation `complexity`, and optional boolean `needed` when known so the shared consultation gate validates the request. Executor preparation rejects `purpose`, `complexity` and `needed` with `consultation context is Advisor-only`; an Executor request carries its routing `tier` instead. Supplying a non-null complexity or `needed: true` requires a purpose; `needed` must always be an actual boolean, even when purpose is omitted. Low planning/design uses Medium advice; Low execution is blocked; other execution requires `needed: true`. An explicit advice level cannot lower the floor derived from context. The manual path with only `advice_level` and no task context remains valid for a trusted host that already established consultation need; the engine cannot infer or verify that need from advice level alone.

These IDs are dated examples, not capability discovery. Use the exact models and supported rung list actually verified for the host. For Claude use the corresponding `haiku`, `sonnet`, `opus` and `fable` model map. Mode is `direct`, `codex-ultra`, or `claude-ultracode`; it is attribution and never activates a host feature. Keep native feature activation, stage execution owner, and dispatch route as three separate facts; a direct fallback does not establish native integration. A preparation returns a flat reservation containing the stable `run_id`, `epoch`, `platform`, `role`, `family`, exact `model_id`, `effort`, and `mode`. Pass that reservation to the native dispatch adapter; the engine does not return tool-call arguments. Prepare once for each adaptive controllable run before dispatch; use the limited fixed-review path below when the controller cannot represent a user-directed review rung. Opaque native workers are unscored and outside this preparation contract. Never treat a reservation as proof that execution happened.

Before `prepare`, read `status` and reuse each track's recorded `model_id` ([platform ids](platforms.md#codex)). The request takes an optional boolean `allow_model_revert` (default `false`; any other type is rejected). When a request changes a family to an id that the same track already held in an earlier epoch, the controller refuses it with `model revert refused` and writes nothing; a first change to a new id starts a fresh epoch (`model_version_changed`). Set `allow_model_revert` to `true` only when the host really rolled that track back.

A Fable 5.2 Executor rung follows the native advisor pairing rule in [the policy](policy.md#design-tier-and-fable-rungs). Claude Code's native advisor runs on the Claude API advisor tool, where a Fable 5.2 executor needs `claude-fable-5-2` or `claude-mythos-5-2` as its advisor, or the request returns HTTP 400. Claude Code does not attach a lower-ranked advisor and resends a refused pairing without one, so a Fable rung under an Opus `advisorModel` runs without advisor calls instead of failing. Only a caller that uses the API advisor tool directly must leave an unpaired Fable rung out of `available_steps`, so the capability rule moves up, never down.

After the helper completes, find its receipt with the read-only finder ([where receipts live](platforms.md#receipts)):

```sh
python3 -I -B /path/to/optimax/scripts/receipt.py claude --agent-id AGENT_ID --session-id "$CLAUDE_CODE_SESSION_ID"
python3 -I -B /path/to/optimax/scripts/receipt.py codex --parent-thread "$CODEX_THREAD_ID" --task-name /root/executor_one
```

On exit 0 it prints, for example:

```json
{"effective_effort": "low", "effective_model_id": "gpt-6.1-terra", "execution_id": "01a237ac-986c-7a03-a1db-7372d35d4840", "host": "codex", "record_count": 1, "source_path": "/home/me/.codex/sessions/2026/12/03/rollout-2026-12-03T03-53-07-01a237ac-986c-7a03-a1db-7372d35d4840.jsonl"}
```

Any nonzero exit means there is no receipt: disclose requested-only attribution and do not assess. After independently reviewing the actual output, submit the returned run ID and that receipt. Copy `effective_model_id`, `effective_effort` and `execution_id` unchanged from the finder's output, for example:

```json
{
  "run_id": "RUN_ID_RETURNED_BY_PREPARE",
  "score": 5,
  "effective_model_id": "gpt-6.1-terra",
  "effective_effort": "low",
  "execution_id": "01a237ac-986c-7a03-a1db-7372d35d4840",
  "verified": true
}
```

`verified: true` attests that the Orchestrator independently checked the output and actual receipt; the controller cannot perform that review. Keep the reviewed evidence and explanation in the required user-facing report. Invalid or mismatched settings are ineligible; do not change a receipt to fit the requested rung. Stable execution IDs distinguish actual runs from cached replay. Retried submission of the same assessment must not create a second eligible result.

Both the Python `Engine.assess` API and CLI assessment request require an explicit boolean `verified`. Omitting it rejects the request before recording an assessment or changing the ledger, leaving the run available for a corrected submission. Explicit `false` records an unverified, ineligible historical outcome; use `true` only after the independent review described above.

`status` never writes the ledger. A supported schema 1 ledger remains unchanged on read; the next actual mutation atomically upgrades it to schema 2 with the explicit top-level Executor `tier` column. An idempotent on/off or repeated identical assessment/import does not force a write or upgrade. This preserves history without deriving missing role or complexity attribution.

On POSIX, successful mutations confirm the ledger directory namespace with `fsync` while holding the transaction lock and directory guard. An error after publication can leave a complete, readable ledger whose durability is unconfirmed; the controller preserves that visible history. Retrying unchanged on/off, an identical assessment, policy adoption, or a duplicate import attempts the directory sync before reporting success without rewriting rows. `status` performs no sync and is not durability confirmation. These barriers do not establish power-loss guarantees for every filesystem, and the Windows branch does not provide this POSIX directory-sync durability confirmation.

On POSIX first publication, the pending name is hard-linked to the canonical ledger, the directory is synced, and the pending name is then unlinked. Filesystem crash semantics can leave or revive a temporary `.pending` name. It initially shares the first published inode, but later canonical replacements can leave it pointing to an older, stale snapshot; it is not a second ledger authority. An interruption earlier in staging can also leave residue. The controller reads only the canonical filename. This is a possible filesystem-semantics limitation, not an observed crash outcome or a guarantee about recovery.

A fresh session is disabled unless explicitly enabled or a standing default applies, in which case the same explicit `on` path runs at session start. While off, preparation and learning stop; prior evidence and in-flight work remain. Disabling invalidates pending learning from that session generation, including pre-off work finishing after re-enable. Re-enable for newly prepared runs rather than retroactively importing suspended work. See [native-mode integration](native-modes.md) for staged workflow operation and receipt boundaries.

## Execution contract and visible checkpoint

The `on`, `status`, and `off` responses include `execution_contract`. Enabled mode requires an Executor for substantive code, test authoring, research, documentation, release preparation and semantic integration. The listed root activities cover coordination, source inspection, independent verification and acceptance. `advisor_authorizes_execution`, `automatic_root_fallback`, `blanket_root_permission`, `provider_verified`, and `learning_eligible` are false. Off mode defers to governing host policy; it grants no blanket root authority. This contract describes policy and does not authenticate actual assignments.

Before substantive work, material phase changes, resume/compaction, late correction and acceptance, show an actual host-returned Executor assignment or a concrete blocker/permitted explicit exception. A controller reservation or Advisor consultation alone is insufficient. Use the optional task `execution` metadata and explicit `enabled` boolean in [the readiness helper](parallel-execution.md) to validate the supplied checkpoint snapshot. Its CLI accepts stdin JSON and returns `execution_checkpoints`; the host must invoke it and enforce the decision. The plugin ships three read-only hooks. The `SessionStart` activation hook re-injects the execution contract on resume and compaction as a mitigation. The `PreToolUse` dispatch guard and the `Stop` hook are the enforcement points for helper dispatch and stops; no universal tool interception is claimed. Optional `root_start_authorized` in that snapshot records authorization when `root_started` work began, using exactly true/false/null (omitted means unknown). Current exceptions and off mode do not rewrite prior known or unknown history; prior authorization does not grant current permission. See the readiness reference for the separate `deviation` and current `execution_allowed` semantics.

Schema-checked supported requested controls permit dispatch without an effective runtime receipt. Record the actual assignment ID and requested-only pair; retain useful output for independent review, but do not submit fabricated effective fields or an eligible assessment. Only a genuine matching receipt plus independent acceptance permits model-specific learning. Known precedence conflicts or unsupported selection fields remain capability blockers.

## Fixed-review and dispatch limits

The legacy `launch` event is a reservation created by `prepare`, not proof that a helper was dispatched or ran. Preserve that historical event meaning and the adaptive ledger; the controller does not record host dispatch confirmation, failure, or cancellation. Unused reservations remain unused. Record a failed, uncertain, or cancelled dispatch truthfully in the ordinary durable task/review report, using the actual host result and assignment ID when one exists; if none was returned, say so. Do not invent an event or assessment, fabricate receipts, edit ledger rows, or describe an unavailable failure/cancellation protocol.

A fixed user-directed review can require a rung that differs from adaptive selection, including an authorized extra rung. The controller has no fixed-rung override. Apply exactly these two branches:

1. With the policy enabled and a valid matching pre-dispatch adaptive reservation for this actual review assignment, retain that reservation and follow all existing eligibility rules: genuine matching effective receipt, independent output review, distinct actual execution ID, valid session generation and policy lineage/epoch. A fixed review that coincides with adaptive selection is not excluded merely because its rung was user-directed; eligibility is not automatic.
2. Without a valid matching reservation, or when the policy is off, an otherwise user-authorized fixed review uses supported host dispatch and the ordinary durable review report only. This is report-only execution: no adaptive assessment even with a later receipt. Do not prepare a different selection as a proxy, change availability to force it, relabel the task tier, or enable policy merely to run the fixed review. Record the actual host assignment ID (or explicitly no returned ID), requested model/effort, candidate, scope, pass and dispatch outcome, plus the independently reviewed result. State provider-effective settings as unknown when no genuine receipt is available. There is no controller run ID or epoch for this branch; use an ordinary report label if needed, never an invented controller ID or epoch. Never attach a mismatched reservation to that review or submit a score for it. Preserve the adaptive track and existing ledger history.

An unsupported fixed rung blocks that rung: no upward substitution, silent skip, or fabricated coverage. A compatible supported direct route may request the same fixed pair without changing native controls. Adaptive upward capability fallback applies only to adaptive selection, never the fixed review sequence. The ordinary report is execution/review evidence, not another score store; requested-versus-effective coverage obligations remain unchanged.

## Session decision helpers

The pure [scripts/session_policy.py](../scripts/session_policy.py) module supplies decision helpers without invoking helpers or changing settings:

```sh
cd skills/optimax
python3 -I -B - <<'EOF'
import sys
sys.path.insert(0, ".")
from scripts.session_policy import advisor_context, execution_contract, orchestrator_recommendation

print(orchestrator_recommendation("codex", "low"))
print(advisor_context("codex", "low", "planning"))
print(advisor_context("codex", "medium", "execution", needed=True))
print(execution_contract(enabled=True))
EOF
```

Run the block from the repository root; it changes into the skill root first. `orchestrator_recommendation(platform, complexity=None, native_context=None)` returns a recommendation and `applied: False`; a missing level includes its conservative Medium assumption. The optional native context uses the CLI facts above; active or unknown state preserves the supplied pair and nests the ordinary baseline. Omitting it retains the existing behavior and does not detect native state. The host must discover and supply the facts: use `active: null` for an inconclusive probe when the current pair is known. If that pair is unknown, disclose that a safe switch cannot be recommended and preserve settings; do not invent facts or treat an omitted context as inactive. `Engine.set_enabled` also accepts this optional context. The host displays it on **every explicit enabling invocation**, including idempotent `on`, and compares it with the selected Orchestrator. If already satisfied, state that; never apply settings automatically. Low maps to Claude Haiku XHigh or Codex Terra Medium; every other level maps to Claude Sonnet High or Codex Terra High.

`advisor_context(platform, complexity, purpose, needed=False)` accepts `planning`, `design`, or `execution`. Planning/design always return mandatory consultation, including Low with Medium advice baseline. Low execution disallows consultation even when `needed=True`; execution at Medium or above consults only when needed. Results include `required`, `allowed`, `consult`, `advice_level`, `starting_step`, `family`, and `effort`. Complexity here describes task/consultation context (`low`, `medium`, `high`, `super_high`, or `None`), not a score tier. `super_high` creates no Executor tier. `needed` must be a boolean; invalid inputs fail validation. These helpers make no runtime authentication or model-availability claim.

`session_policy.executor_tier(complexity, work_kind="general")` returns the Executor tier. `work_kind` is `general` (complexity decides, and a missing complexity counts as medium), `visual_design` (always `design`) or `business_doc` (always `design` under v6). Any other value raises `ValueError`. A `work_breakdown.readiness` item may carry an optional `work_kind` with the same values, validated and defaulting to `general`. See [the policy](policy.md#design-tier-and-fable-rungs).

## Read-only calculator

`scripts/ladder.py` remains a pure recommendation helper with no dependencies, network calls, launches, settings changes, or persistent writes. The controller builds its attributed input from the ledger. For an isolated policy calculation, supply an existing JSON request and run:

```sh
python3 -I -B /path/to/optimax/scripts/ladder.py /path/to/request.json
```

The helper does not ingest either CSV schema directly. A standalone caller must build its request only from independently reviewed attributed records. A field saying `verified: true` is the caller's assertion, not verification performed by this script.

### Calculator request

This empty-history example selects the starting Codex Executor rung for a low-complexity assignment:

```json
{
  "policy_version": "optimal-ultra-ladder-v6",
  "track": {
    "platform": "codex",
    "role": "executor",
    "tier": "low",
    "step": 0,
    "model_id": "gpt-6.1-terra",
    "epoch": "session-42-executor-low-1"
  },
  "available_steps": [0, 1, 2, 3, 4, 5, 6],
  "assessments": []
}
```

- `policy_version`: top-level ladder registry selector. Use `optimal-ultra-ladder-v6` for current decisions; frozen v1 through v5 remain available for historical validation. It defaults to current v6 when omitted. Never mix assessments from different role-policy lineages into one standalone request.
- `platform`: `claude` or `codex`.
- `role`: `executor` or `advisor`.
- `tier`: Executor uses its actual `low`, `medium`, `high`, or `design` tier. `business_doc` is valid only under v1 through v5, and v6 rejects it. `design` exists under v5 and v6 only. Advisor uses JSON `null`; it has one unpartitioned track per platform. The pure calculator requires the `tier` field, unlike the controller which permits omission for Advisor preparation.
- `step`: the actual recorded zero-based rung from the applicable SKILL.md ladder, not a pre-raised selection. An Executor step must meet its tier floor. For a v3 to v5 Advisor, the actual step may be below a newly raised consultation floor: the calculator selects the lowest supported rung at or above that floor, returns `context_floor_raised`, and requires a reset. If the current rung is unavailable at or above the floor, it selects the next supported higher rung as `capability_fallback`. It raises an error if no supported rung meets the floor, or if an unavailable current rung has no supported higher rung; it does not substitute downward.
- `model_id`: exact, independently established runtime model identifier.
- `epoch`: attributable identifier for this visit to the rung with this exact version.
- `available_steps`: nonempty list of unique, supported rung indices. Discover support before calling; this script does not discover it.
- `assessments`: attributed records in original assessment append order, used to break equal-timestamp ties.

Every attributed assessment contains all six track fields above, plus:

```json
{
  "run_id": "executor-run-42",
  "timestamp": "2026-11-07T05:00:00Z",
  "platform": "codex",
  "role": "executor",
  "tier": "low",
  "step": 0,
  "model_id": "gpt-6.1-terra",
  "epoch": "session-42-executor-low-1",
  "score": 5,
  "verified": true
}
```

For an Advisor calculator request, set `role: "advisor"`, `tier: null`, and its own Advisor rung/model/epoch in both the current track and attributed assessments. Supply supported Advisor availability indices discovered on the host (Claude can include `[0, 1, 2, 3]`; Codex can include `[0, 1, 2]`) and top-level `advice_level: "medium"`, `"high"`, or `"super_high"` to enforce the consultation floor (default Medium). Supply that advice level explicitly for a non-Medium consultation floor. Keep advice level as consultation provenance rather than a score partition. Never reuse an Executor epoch or split the Advisor's shared window by advice level.

`step` denotes the actual effective model/effort rung, not merely the requested setting. Verify actual effort against the ladder when attributing a row. A requested Max run that actually used High is not a Max assessment. Unknown effective effort or version makes the record ineligible. The helper trusts the caller's attribution and does not derive a model family from opaque provider deployment identifiers.

Timestamps must be timezone-aware ISO 8601. Scores must be integers 0–5; booleans are rejected as scores. `verified` must be a boolean. Missing attribution fields and unverified records are excluded from windows. Malformed present values, duplicate run IDs, invalid track/rung combinations, and invalid availability lists are errors; fix the input rather than deleting inconvenient scores. Conflicting records cannot be silently deduplicated.

## Result and follow-through

The result includes `selected_step`, `selected_family`, `selected_effort`, `reason`, `eligible_count`, `excluded_count`, `window_run_ids`, `average`, and `reset_required`. Average is `null` until five eligible results exist. Eligible count includes all matching current-epoch records, while the window contains at most the newest five.

Reasons distinguish insufficient evidence, stable performance, performance-driven movement, a reached floor or ceiling, and capability fallback. The controller also records migration reasons: `policy_migrated` for the fresh epoch of a retired track, never a promotion (under v5 a Claude track, under v6 a `business_doc` track moving to `design`), `initial` for a tier with no retired track, and `policy_changed` for a v4 Claude run or a `business_doc` run assessed after adoption, which is excluded. A recommendation names a logical family/effort pair; resolve the exact available model version separately before launching. If `reset_required` is true, establish a fresh durable epoch **before** launching the selected rung; the persistent controller performs this when used normally. A later version change also requires a fresh epoch even if the numerical rung stays the same. The pure calculator never creates an epoch or changes state.

Invalid input produces a compact error on stderr and a nonzero exit. No available rung at or above a required upward fallback is a blocker. Do not turn a calculator error into a guessed launch.

Run the observable-behavior tests with:

```sh
python3 -B -m unittest discover -s tests -v
```
