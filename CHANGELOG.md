# Changelog

## 0.7.6

Fixes what a live test of 0.7.5 on Claude Code and Codex found, and closes two gaps that 0.7.5 listed as known limits: messages sent to a finished helper, and helpers started by other helpers. The dispatch guard has a strict marker grammar, guards nested helpers and follow-up messages, and has a new `Stop` hook. The controller works on the primary checkout, explains a damaged ledger, and takes requests on stdin. Both plugin manifests and the context-stack version string are 0.7.6, with no behavior change in the context stack.

0.7.6 adds no stored ledger key and changes no stored meaning. Controllers 0.7.4 and 0.7.5 replay a ledger that 0.7.6 wrote and reach the same state, and the reverse holds too. Python 3.9 is now enough for the kernel scripts.

Why.

- The 0.7.5 guard accepted a marker anywhere in a line, so a list item or a sentence that mentioned `optimax-run:` could pass or fail by accident.
- On Codex, a name that merely contained `ox_unscored_review` passed, and a spawn with the right model and effort passed under any name.
- A helper could start helpers with no marker, and a finished helper could be given more work with `SendMessage`, `followup_task` or `send_message`. Neither was checked.
- `performance.py` used the directory it was given as the project root. Run from a subdirectory or a linked worktree, it wrote a second ledger that the guard never saw.
- A damaged ledger, a user mismatch, a held lock and a request file in `/tmp` each cost an agent several tool calls to diagnose.
- On the macOS system Python 3.9, `performance.py` crashed.
- A helper that was prepared but never assessed left no trace, and a stop could end the session silently.

Upgrading from 0.7.5 (steps, in order):

1. Update to 0.7.6. On Claude Code run `claude plugin marketplace update alo-labs`, then `claude plugin update optimax@alo-labs`, and check `claude plugin list`. On Codex run `codex plugin add optimax@alo-labs-codex`: a marketplace upgrade can say up to date while the installed plugin is old. No ledger migration is needed, and the policy stays `optimal-ultra-ladder-v6`.
2. On Codex, start a new session. Codex shows a "Hooks need review" prompt at startup. Trust all three Optimax hooks: `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` and, new in this release, `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`. In-session `/hooks` can show a hook as Trusted while the running session still refuses it, so a new session is the check. An untrusted guard does nothing, and Codex prints no warning.
3. On Codex, run the guard self-test after `on`: spawn one helper named `ox_guard_selftest`. The guard must deny it with a message that starts `Optimax guard active (0.7.6)`. If the helper starts, the hooks are not trusted: start a new session and trust them.
4. In each session that is on, run `prepare` for a helper before you dispatch it, as in 0.7.5. Pass the request on stdin (`prepare - <<'EOF'`) or with `--json`, not as a file in `/tmp`. On Claude Code the brief needs one line that is exactly `optimax-run: <run_id>`. On Codex name the task `ox_<12hex>_<label>`. Do not send new or fix work to a finished helper: prepare a new dispatch.
5. In `claude -p` and auto mode, allow the controller scripts with the permission rule `Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)`. Without it the host may deny the `on` command and Optimax stays off.

Changes.

Dispatch guard (`dispatch_guard.py`):

- A marker is a line that is exactly `optimax-run: <run_id>`. After at most three leading spaces, trailing space and one pair of wrapping backticks, nothing else may be on the line: no list mark, quote, bold, number, heading or trailing text. Only top-level string fields of the tool input are read, `description` excluded, plus `items[].text`. Lines inside a code fence are ignored. More than one distinct marker line denies with `keep exactly one optimax-run line`. A near miss gets a hint that names the exact form.
- Follow-up messages are guarded. The matcher is now `^(Agent|Task|SendMessage)$|spawn_agent$|followup_task$|send_message$`. In an on session, a message from the root to a helper whose run is already assessed is denied: Claude `SendMessage` by the helper's agent id, Codex `followup_task` and `send_message` by the `ox_<12hex>` task name. New or fix work is a new prepared dispatch. A running helper, an unknown target, a teammate, `/root` and a message from a helper to its parent are allowed.
- Nested helpers are guarded like the root. A helper that starts helpers needs a marker for each. A Codex lead that ran `on` and `prepare` under its own thread id has its reservations accepted. The deny text speaks to a helper and never offers `off`.
- Codex escapes are anchored. The last `/`-segment of the task name must fully match `ox_unscored_review` or `ox_unscored_research`, each with an optional `_label`, or the run's `ox_<12hex>` with an optional `_label`. `myox_unscored_review` no longer passes. `ox_unscored_research` is refused when `agent_type` is `worker`. The plaintext `unscored (...)` line is ignored on Codex.
- There is no Rule 2. A Codex spawn no longer passes on a matching model and effort. The deny text lists the pending runs and the exact name to use, for example `Name this task ox_f88eea374ffd_<label> (pending: executor low, gpt-6.1-terra low)`.
- `controller-error` is no longer an escape on Claude Code. A brief with `optimax-run: unscored (controller-error)` is denied, with one hint line that names the `off` and `doctor` commands. There is no `controller_error` escape on Codex either. `off` is the way out of a broken controller.
- Codex spawn tools are `spawn_agent` and `collaborationspawn_agent` exactly. An `mcp__` tool that ends in `spawn_agent` is not a dispatch.
- A marker prepared for the other platform is denied: `Marker run X was prepared for codex, not claude`.
- A Codex task name that copies another run's token says whose run it is: `Marker run <12 hex> was prepared for claude, not codex.` or `Marker run <12 hex> belongs to another session.` A Claude `Agent` call that carries its own `model` or `effort` is checked against the marker's reservation, and a mismatch is denied with the model or effort to pass, for example `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>) or prepare a new run.`
- The guard reads every ledger under `model-perf/` that holds the session, so it copes when more than one ledger holds it. The session is guarded if the latest row of any of them says on, and a marker is valid if any such ledger validates it. `OPTIMAX_USER` naming a ledger that holds the session selects it alone. The deny text names the ledger used and the others.
- A damaged ledger no longer hides the session or crashes the guard. The bad row is skipped, and the deny text switches to a recovery text that names `doctor` and `off`.
- Deny texts are shell-safe: paths and ids are quoted, and Windows gets double quotes and no heredoc. The `prepare` request goes on stdin in a ready heredoc, built from the session's own earlier launch when there is one. The text says `advisor: omit tier`, names the ledger file when a run is unknown, and ends with the exact `off` command.
- The hook payload reader returns as soon as the input is one complete JSON object, and gives up after 3.5 seconds. Partial JSON fails open.
- The base directory is tried in a fixed order. Claude Code and unknown hosts try `CLAUDE_PROJECT_DIR`, then the payload `cwd`. Codex tries `cwd` first, because a Codex started from a Claude terminal inherits another project's `CLAUDE_PROJECT_DIR`. The first project whose ledger says the session is on wins. A nested repository stays its own project.
- A ledger scan reads named users first, then the newest files, at most 256 files and 2.5 seconds. Beyond that the guard allows the dispatch.
- Guard self-test: the task name `ox_guard_selftest` is always denied in an on session, with a message that starts `Optimax guard active (0.7.6)`.
- Standing default bypass: in a session that no ledger holds, in a project whose standing default is on with a recorded user id, a spawn is denied with the `on --source ... --platform ...` and `off` commands. A session that is explicitly off is never affected.
- New Stop hook, in the same script. In an on session, the Stop hook blocks a stop once while this session holds prepared runs that are neither assessed nor abandoned. The reason lists up to four runs with the exact `receipt.py`, `assess` and `abandon` commands, and ends with `If a helper is still running, say so and stop again.` It never blocks when `stop_hook_active` is set, for a helper, while the payload lists a running background subagent, or for a damaged ledger. The same hook blocks once for the standing default bypass above.

Controller (`performance.py`):

- The controller works on the primary checkout, as the guard does. `--root` at a subdirectory or a linked worktree is normalized, and the output carries `root` and, when it changed, `root_normalized_from`. If a ledger was already left at the given directory, the output carries `stray_ledger` with its path and `pending_runs`. It is not migrated. `--exact-root` uses `--root` verbatim so those runs can still be assessed, and is refused for `on` and `prepare` away from the primary checkout. `sync` and `reconcile` still follow the checkout they are given, and refuse a plain subdirectory with `root_not_primary_checkout`.
- `on` and `off` refuse to record a session under a second user when another user's ledger here already holds it: `session S is recorded under user X here; rerun with --user X (or --allow-second-user)`.
- New `doctor` command. It is read-only: it names the first bad row, the rows after it and whether the committed git copy is valid, and prints the restore or repair command. `doctor --repair` copies the ledger to `<ledger>.corrupt-<time>` and keeps the longest valid prefix. It refuses for a git-tracked ledger whose committed copy is valid. A controller error about a damaged ledger names the file, row, line and reason, and ends with the `doctor` command.
- `off` always works. On a ledger that no longer validates it appends one well-formed `off` row, leaves every other byte alone, and reports `ledger_damaged`.
- The project lock waits instead of failing at once. After 2 seconds it prints `waiting for the project lock...` to stderr. It gives up after 15 seconds with `project lock busy for 15s`. Set `OPTIMAX_LOCK_TIMEOUT` to change the wait (1 to 120 seconds).
- Model ids and efforts are matched to the stored spelling before storage: case, a `vendor/` prefix and a trailing snapshot date such as `-20261201` are ignored. `prepare` reuses the stored id, so a respelled id starts no epoch and trips no revert refusal. `assess` does the same for the receipt, and echoes what the host said as `reported_model_id` and `reported_effort`.
- `assess` accepts a run from another session, for example after `/clear`, and says so in its output: `assessed_from_other_session: true`. Nothing new is stored.
- `off` reports `pending_runs_now_ineligible`, and a later `on` reports `stale_runs`, for runs that the change made ineligible, with a hint to assess before turning a session off.
- New `abandon <run_id> [--reason TEXT]`. It closes a run that will never be assessed with an ordinary assessment row (score 0, `verified` false, the run's own model and effort, execution id `abandoned-<run_id>`). Replay excludes it as `unverified`, so it never enters a window.
- `prepare`, `assess`, `import-history` and `relocate` read their JSON request from stdin (`-`) or from `--json '<json>'` as well as from a file. A request file inside `model-perf/` is refused.
- `status`, `on` and `prepare` return `pending_runs`: this session's prepared runs of the current generation with no assessment, with their age and, on Codex, their `task_name_marker`. `status` and `on` of an on session also return `prepare_template`, `prepare_advisor_template` and `assess_template`: ready-to-fill commands in the stdin form.
- On Codex, `on`, `status` and `prepare` report `guard_trust` (`untrusted`, `unverified` or `unknown`), with `guard_trust_instruction` and `guard_self_test`. The controller reads `$CODEX_HOME/config.toml` for the hook entry and never recomputes Codex's trust hash, so it never reports a hook as trusted. `prepare` adds the notice unless an entry exists.
- `--user auto` takes the user id from a valid project or user activation record. It never takes it from the ledgers in `model-perf/`.
- `assess` reports an already assessed run first: `run <id> is already assessed (score S, verified V, <time>); nothing recorded`. A missing receipt field is named with the `receipt.py` command to run. `--user auto` found no user id: it stops and says to ask the user for their Optimax user id, then prints the `on --user <your-id> --platform <claude|codex>` command.
- Every script sets `sys.dont_write_bytecode` itself, so running one writes no `__pycache__` into the plugin folder, even without `-B`.
- Python 3.9 works. Two calls that need 3.10 are replaced, and a new test parses every shipped script as 3.9 and runs the main commands under a real 3.9 interpreter.

Receipt (`receipt.py`):

- A helper continued with `SendMessage` after its report is now detected on Claude Code. A coordinator message that arrives after the transcript has finished counts as a new prompt segment, and so does a second handback of the report. A steering message during the run does not. Both give exit 3 (`resumed`), and the run cannot be scored.
- A nested Codex helper is found by its task name. When no child's `agent_path` equals `/root/<child>`, the last segment is matched among the children of `--parent-thread`. Exactly one match is accepted, more than one is ambiguous, and a not-found error lists each child's `agent_path`.

Hooks and activation:

- `hooks/hooks.json` declares three hooks: `SessionStart`, `PreToolUse` and the new `Stop`. Each has a `statusMessage` ("Optimax: loading activation context", "Optimax: checking helper dispatch" and "Optimax: checking pending helper runs"). Whether Codex shows the names in `/hooks` is not verified.
- The `SessionStart` text quotes every path, names the session in its `status` command, and says that casual wording ("quick", "no setup") does not waive Optimax and only `off` does. On resume or compaction with a standing default on and an unset session, it directs the activation flow instead of doing nothing. On startup or clear in a project with a ledger but no default, it says nothing. It takes the user id from a project or user activation record when `OPTIMAX_USER` is absent. Its payload reader has the same 3.5 second limit as the guard.
- On Codex the hook looks in the payload `cwd` only.

Docs.

- `INSTALL.md` drops the 0.2.0, 0.4.0 and Claude Code 2.1.283 notes. It gives the Python floor (3.9, and 3.11 only for context-stack TOML edits), the Claude and Codex upgrade commands, the Codex trust steps for three hooks, the guard self-test, `OPTIMAX_USER` and the `claude -p` permission rule.
- The skill and its references describe the marker rule, the escapes as the code has them, the stdin form, `abandon`, the `Stop` hook, the Advisor stall policy and the Codex tool names. The README and the site match.

Known limits.

- The guard checks dispatches and messages, not who does the work. It cannot stop the Orchestrator from doing a helper's work itself (root self-implementation).
- A Claude Code `Agent` payload has no model unless the call sets one, and no role or tier, so the guard cannot bind those at dispatch. It checks a `model` or `effort` that the call carries, and denies a mismatch; an absent field allows, and a model picked only through a pinned agent type is not read. The receipt that `assess` compares with the reservation is the backstop: a mismatch is excluded, never credited. On Claude Code the `general-purpose` agent type without an effort setting cannot match a reservation. Use an agent type pinned to the model and effort.
- The ledger scan is capped. Beyond 256 ledgers or 2.5 seconds the guard allows the dispatch.
- Codex needs a new session and a trust of every changed hook after each upgrade. The new `Stop` hook is one more trust (`optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`). Trust from `/hooks` inside a running session can show Trusted while the runtime still refuses the hook.
- The Codex agent shell inherits the environment of the Codex app-server daemon, not of your terminal, so `OPTIMAX_USER` set in a terminal may not arrive. Pass `--user`, or set a default so that the user id comes from a saved record.
- On Codex, `ox_unscored_review` and `ox_unscored_research` are not tied to read-only work, except that `research` is refused for `agent_type` `worker`. On Claude Code, `unscored (review)` passes for agent types that can edit files.
- The guard cannot tell when one run id is used for two dispatches.
- The new `Stop` hook, the follow-up guard and the changed hook texts have unit tests that replay real payloads. Their live re-check on Claude Code and Codex is not recorded yet.

## 0.7.5

Adds a read-only dispatch guard on Claude Code and Codex. In a session that is on, the guard denies a helper dispatch unless the helper carries a run marker from `prepare`: a brief line on Claude Code, or a task name on Codex, because Codex encrypts the brief for hooks. A realistic live test on both hosts drove the guard design in this release. This release also stops the startup hook from writing cache files, gives Codex the current dated model IDs with a guard against model reverts, and makes the ledger binding error name the bound project root. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.5, with no behavior change in the context stack.

Why.

- In one live test of 0.7.4 on Codex, 2 of 6 sessions skipped `prepare`, so no score was recorded for their helper runs. The guard checks for a prepared run before each helper starts.
- The startup hook could write `__pycache__` into the installed plugin cache. It now runs Python with `-B`.
- Codex sends the helper brief to hooks encrypted, so the guard cannot read a marker in a Codex brief. Codex helpers are named by task instead.
- Editing any plugin file marks both Optimax hooks modified in Codex, and Codex then silently stops running them in open sessions.
- Continuing a finished helper with `SendMessage` for fix work bypasses the guard, so rework is a new prepared dispatch.

Upgrading from 0.7.4 (steps, in order):

1. Update to 0.7.5. No ledger migration is needed, and the policy stays `optimal-ultra-ladder-v6`.
2. On Codex, open `/hooks` and trust both Optimax hooks: `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` (the `SessionStart` hook) and `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` (the dispatch guard). Codex resets trust on every upgrade, and editing any plugin file marks both hooks modified. An untrusted guard does nothing, and Codex prints no warning.
3. Start a new session.
4. In each session that is on, run `prepare` for a helper before you dispatch it. On Claude Code, put the `brief_marker` line from its output in the brief. On Codex, name the task with the `task_name_marker` from its output. A helper outside adaptive scoring uses an escape instead: `optimax-run: unscored (<category>)` on Claude Code, or the task name `ox_unscored_review`, `ox_unscored_research` or `ox_unscored_controller_error` on Codex. Do not continue a finished helper with `SendMessage`; rework is a new prepared dispatch.

Changes.

- `hooks/hooks.json` declares two read-only hooks. The `SessionStart` hook command now runs `python3 -I -B`, so it writes no `__pycache__` into the plugin cache.
- New `PreToolUse` dispatch guard, `skills/optimax/scripts/dispatch_guard.py`, on Claude Code and Codex. Its matcher is `^(Agent|Task)$|spawn_agent$`. In a session that is on, it denies a helper dispatch unless the helper has a prepared run marker or an escape.
  - On Claude Code, the brief needs a line `optimax-run: <run_id>` naming a run that `prepare` reserved in this session, or the escape line `optimax-run: unscored (review|research|native|controller-error)`. `research` and `native` are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). An edit-capable agent type must be prepared.
  - On Codex, the guard reads the task name instead, because the brief is encrypted to hooks. A task named `ox_` plus the first 12 hex characters of a prepared run ID (the `task_name_marker`, for example `ox_1a2b3c4d5e6f_tests`) names that run. A spawn with no marker passes only when its `model` and `reasoning_effort` match a pending prepared Codex reservation of this session. The escapes are the task names `ox_unscored_review`, `ox_unscored_research` and `ox_unscored_controller_error`. There is no `native` escape on Codex.
  - Nested helpers are allowed. The guard writes nothing and fails open: when it is unsure, it allows the dispatch.
- A denial starts with `Optimax dispatch guard: expected policy stop, not a crash.` It names the `prepare` command and gives a one-line `request.json` example. Claude Code shows it after its own `PreToolUse:Agent hook error:` prefix, which is host text.
- Rework is a new prepared dispatch. `SendMessage` is for clarifying questions only, and the guard does not check it.
- `prepare` returns `brief_marker`, the exact line a Claude Code brief must carry, and `task_name_marker`, the task name a Codex helper must carry. The markers are not stored in the ledger.
- Opt out with `OPTIMAX_GUARD=0`. The existing kill switch, `OPTIMAX_AUTOACTIVATE=0`, also turns the guard off.
- Codex model guidance uses the current dated IDs `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6-astra`. Before `prepare`, read `status` and reuse each track's recorded `model_id`.
- `prepare` refuses to switch a track back to a model ID it already left, because that revert would start a spurious epoch. A real host rollback can set `"allow_model_revert": true` in the request.
- The ledger root-binding error names the bound root and prints the exact `relocate` command to run after a move you have verified. When the `from_root` you pass does not match, the error names the bound root and gives no relocate command.
- Docs, the website and the README describe the guard, the two verified Codex trust keys, the Codex hook-modified behavior and the current model IDs.
- Controller commands in the skill and its references run as `python3 -I -B`, so a documented call writes no `__pycache__` into the plugin folder. The developer test command is the only exception.

Known limits.

- The guard cannot tell when one run ID is used for two dispatches. On Codex, the model and effort fallback lets any number of spawns pass one pending reservation, and only one of them can be assessed.
- The guard does not check `SendMessage`. On Claude Code 2.1.335, `receipt.py` accepts some continued helpers, so continuing a finished helper for fix work bypasses the guard. Rework should be a new prepared dispatch.
- The guard does nothing on a host that has not trusted the hook. Codex trusts hooks again after every upgrade and after any edit to a plugin file.
- Two realistic live test rounds on Claude Code and Codex drove these changes and then confirmed them. Round 2, at commit 7bafd19, allowed 28 of 28 prepared helpers on Claude Code and 30 of 30 on Codex (28 by task name, 2 by the model and effort fallback). Every deny was recovered with a real prepare in one round trip, the plugin had no `__pycache__`, and resume worked.
- On Codex, `ox_unscored_*` task names are not verified: an implementation helper can be named `ox_unscored_controller_error` and pass. Codex has no agent type for the guard to check.
- On Claude Code, `unscored (review)` and `unscored (controller-error)` pass for agent types that can edit files, and the read-only types Explore and Plan still have Bash.
- On Claude Code, the `general-purpose` agent type may not hold the prepared effort (a Haiku High run ran at medium). Agent types pinned to a model and effort held it in every run.
- On a session's first dispatch the deny text shows a placeholder request.json, and Codex adds a double period after the reason.

## 0.7.4

Policy v6 merges the `business_doc` Executor tier into the `design` tier. Final PDF, Word and deck generation now runs on the Design Ladder, so Codex starts that work at Sol High instead of Sol XHigh. The ladders and lineages are unchanged, and both plugin manifests are 0.7.4.

Why.

- The `business_doc` tier was a preserved compatibility exception with its own track. The project now classifies final business-document generation as design work, so it moves onto the Design Ladder, which has its own track and five-run rule.
- Prose and code stay on the ordinary `low`, `medium` and `high` tiers. Spreadsheets and research that feed a business document stay on those tiers too.

Upgrading from 0.7.3 (steps, in order):

1. Update every machine and thread that shares a synced ledger to 0.7.4 before any of them runs `adopt-policy` or `prepare`. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption row, and they report `invalid policy adoption`.
2. The first `adopt-policy` or successful `prepare` appends the v6 adoption rows. Rows before adoption stay byte-identical. `status` reports `pending_migrations`, the retired tracks that the next `prepare` will move.
3. Each `business_doc` track moves to a `design` track on the next `prepare` for its platform, with reason `policy_migrated`, a fresh epoch and an empty window. A track at its old floor starts at the design floor, so Codex Sol XHigh becomes Sol High and Claude Opus Medium stays Opus Medium. A track above its old floor keeps its rung. The move is not a performance promotion.
4. If a `design` track already exists for that platform, it wins, and the `business_doc` track is dropped without migration.
5. Route final PDF, Word and deck generation through `session_policy.executor_tier(complexity, work_kind="business_doc")`, which returns `design`. `prepare` rejects `tier: business_doc` under v6. A `business_doc` run assessed after adoption is excluded as `policy_changed`, even if it was prepared before the upgrade.

Changes.

- Policy `optimal-ultra-ladder-v6`. The v1 to v5 registries stay frozen, so historical events replay unchanged. `business_doc` is rejected under v6 with a `ValueError` that names `design`.
- Design Ladder: final PDF, Word, PowerPoint, Google Docs and Slides generation is a `design` assignment, alongside UI, web pages, slides and decks as visuals, images, illustrations and design systems. Claude starts at Opus Medium and Codex at Sol High.
- Migration: `business_doc` tracks retire into `design` as described in step 3. A v4 to v5 retirement that no prepare has consumed yet survives the v5 to v6 adoption, so a ledger that adopts v4 through v6 in one prepare still migrates its Claude tracks.
- Exclusion: a `business_doc` run assessed after adoption is excluded as `policy_changed`. Other v5 runs of the same lineage stay eligible.
- Status: `pending_migrations` lists the retired tracks that the next `prepare` will migrate, with platform, role, tier, previous epoch and step.
- Routing helper: `session_policy.executor_tier(complexity, work_kind="business_doc")` returns `design`. `work_kind` still accepts `general`, `visual_design` and `business_doc`.
- Lineages are unchanged: Claude `executor-v5` and `advisor-v5`, and Codex `executor-v2` and `advisor-v3`. Every track except `business_doc` keeps its epochs and windows.
- Forward incompatibility: Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption row. Upgrade every machine and thread that shares a synced ledger together.
- Docs, the website and the README describe policy v6 and the merged Design Ladder. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.4, with no behavior change in the context stack.

## 0.7.3

Optimax now owns its context-stack manifest. It has its own schema and path, its own record of the three active tools, and an automatic, read-only migration from the 0.5 to 0.7.2 manifest. Optimax no longer checks whether another plugin is installed before it wires or retires tools.

Why. The context-stack manifest was shared with another product. Optimax could not change its file without affecting that product, and it had to detect that product's plugin to decide who owned the host wiring. Optimax now keeps its own manifest and reads the old one only as a migration input.

Migrating from 0.7.2 or earlier (steps, in order):

1. Update to 0.7.3. Nothing else is required. The next `install`, `update`, `wire`, `retire` or `stack.py migrate` writes the new manifest to `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`).
2. Optional: run `stack.py migrate --dry-run` to see the result, then `stack.py migrate`. It is idempotent and reports `changed`.
3. `status`, `plan`, `verify` and any `--dry-run` write nothing. Until migration they report `manifest.source` as `legacy` and `migration_pending: true`.
4. If you set `FIVE_TOOL_STACK_HOME` to move the manifest, set `OPTIMAX_STACK_HOME` instead. If you set a per-tool command override, rename it from `FIVE_TOOL_<TOOL>_COMMAND` to `OPTIMAX_<TOOL>_COMMAND`. The old name is still read until 1.0.
5. Run `stack.py verify`. Expect exit 0 once the stack is clean.

Changes.

- Manifest: schema `optimax-context-stack/v1`, at `$OPTIMAX_STACK_HOME/manifest.json` on every OS. It holds `tools` for the three active tools (Graphify, agentmemory and LeanCTX), the `hosts` block, a `coordination` block, an optional `retired` object with informational entries for RTK and Context Mode, and an optional `migration` record.
- Automatic migration: when the new manifest is absent, the 0.5 to 0.7.2 manifest (`five-tool-stack/v1`) is read and its three active tool entries are carried over. The old file is never changed or deleted. Other software that reads the old file will see it frozen at its last state.
- New `stack.py migrate [--dry-run]`.
- Plugin-ownership detection is removed. `wire` and `retire` no longer refuse because another plugin is installed. `status` has no ownership field. `verify` no longer downgrades retired-wiring to a warning for that reason. The SessionStart reminder no longer goes silent for that reason.
- `--force` is accepted but does nothing. It will be removed in a later release.
- agentmemory `.env` managed block: the marker is now `# === optimax context-stack managed block ===`. An old `optimax five-tool` block is renamed in place. Any other tool's managed block that sets the same keys is left untouched, and those keys are reported as differing instead of being overwritten.
- Per-tool command override renamed to `OPTIMAX_<TOOL>_COMMAND`. The old `FIVE_TOOL_<TOOL>_COMMAND` is still read until 1.0.
- SessionStart reminder reads the new manifest and falls back to the old one until migration.
- `docs/review-ladder-comparison.md` is removed.

### Breaking changes

- The manifest moved. Its path is now `$OPTIMAX_STACK_HOME/manifest.json` and its schema is `optimax-context-stack/v1`. Optimax no longer writes `five-tool-stack/v1`, and no longer writes to `$FIVE_TOOL_STACK_HOME` or the XDG and LOCALAPPDATA locations.
- The ownership field is removed from `status` output. Scripts that read it must stop.
- `--force` is inert. Commands that relied on it to act while another plugin owned the wiring now act without it, and it has no other effect.

## 0.7.2

Live acceptance on Claude Code and Codex of 0.7.0 and 0.7.1 found five gaps. This release fixes them in two pull requests: the receipt finder and trusted-ids guidance (#32), and upgrade hygiene with an opt-in for `ctx_execute` (the second pull request). The routing policy stays `optimal-ultra-ladder-v5`, the ledger format and CSV schema are unchanged, and both plugin manifests are 0.7.2.

Why.

- Sessions never located the effective-model receipt for a helper they had dispatched, so no run could be assessed and learning never started. Claude Code writes the receipt under the parent session's `subagents/` directory and Codex writes it as a child rollout, and nothing told the session where to look.
- Sessions invented session and user ids (for example a made-up `claude-session-...` string or an OS user name), which applied `on` to a phantom session and started a second ledger file.
- Codex silently drops trust in Optimax's `SessionStart` hook after every Optimax upgrade, even when `hooks/hooks.json` is byte-identical, so Optimax stopped activating with no warning. The docs said earlier trust stayed valid, which was wrong.
- `ctx_execute` with `language=python` or `language=javascript` always returned `[BLOCKED]`, because LeanCTX asks for approval through an MCP prompt that neither Claude Code nor Codex can show.
- `stack.py verify` said "no lean-ctx rewrite/observe hooks" without saying that the `redirect` and `read-dedup` hooks stay by design, and its Codex note did not name the Optimax hook to re-trust.

Upgrading from 0.7.1 (steps, in order):

1. Update the plugin on each host, then start a new session.
2. Codex only: open Codex, run `/hooks`, and trust the Optimax `SessionStart` hook again under the key `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` (for a plugin from another marketplace the key is `optimax@<marketplace>:hooks/hooks.json:session_start:0:0`). Codex keys the trust to the plugin version as well as the content, so every Optimax upgrade resets it. Until you do, Optimax does not auto-activate and `codex exec` prints no warning. Claude Code needs no re-trust.
3. Optional: allow `ctx_execute` to run Python and JavaScript with `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages`, where `$S` is the path to `skills/context-stack/scripts/stack.py`. Run `plan` first to see the diff. The tradeoff is real. With the languages allowed, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt and without a per-call approval. It is off by default, and `language=shell` keeps working without it. Start a new session afterwards.
4. Run `stack.py verify`. It now reports the `leanctx-execute-languages` check, which warns while the opt-in is off. That warning is expected if you decline step 3.

No policy adoption, ledger or schema step is needed, and ledgers written by 0.7.1 are read unchanged.

Changes.

- Receipt finder (#32). New read-only `skills/optimax/scripts/receipt.py` (stdlib only, shipped in the plugin archive). `receipt.py claude --agent-id ID --session-id SID` reads the subagent transcript under `~/.claude/projects/<cwd-slug>/<session id>/subagents/`, and `receipt.py codex --parent-thread ID [--task-name NAME]` scans the Codex session rollouts for a direct child of that thread. On success it prints `{effective_model_id, effective_effort, execution_id, source_path, host, record_count}` and exits 0. Otherwise it prints a JSON error on stderr and exits 1 (invalid argument), 2 (not found), 3 (ambiguous, or a resumed run), 4 (mixed or unknown model or effort), 5 (incomplete) or 6 (unrecognised record format). A nonzero exit means no receipt, so the session discloses requested-only attribution and does not assess. It is local host evidence, not provider authentication.
- Trusted ids (#32). The Optimax skill and `references/platforms.md` name the trusted ids: the session id is `$CLAUDE_CODE_SESSION_ID` on Claude Code and `$CODEX_THREAD_ID` on Codex, and the user id is `$OPTIMAX_USER`, else the stable id already in the project's ledger file name or the hook context. A session never invents an id and never falls back to `id -un` or another OS user name. If none can be established, it asks.
- Advisor-only consultation context (#32). `references/calculator.md` now says `purpose`, `complexity` and `needed` apply to Advisor preparation only. Executor preparation rejects them with `consultation context is Advisor-only` and carries its routing `tier` instead. The controller's behavior is unchanged; this corrects the documentation.
- Hook command. `hooks/hooks.json` runs the `SessionStart` hook as `python3 -I -B`, so the hook no longer writes `__pycache__` into the installed plugin cache.
- Verify wording. `stack.py verify` now says the `redirect` and `read-dedup` lean-ctx hooks stay on Claude Code by design and lists them when present, and its Codex note names the key to re-trust after an Optimax upgrade.
- Opt-in `leanctx_execute_languages`. `stack.py wire --tools leanctx --yes --opt-in leanctx_execute_languages` adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml`, keeping any languages already listed, backing the file up and doing nothing when both are present. `plan` shows the diff only once the opt-in is requested. A config that is not valid TOML is left untouched and reported as blocked. `verify` adds `leanctx-execute-languages` (pass when both are allowed, warn otherwise). The context-stack skill, its routing table and INSTALL explain the `[BLOCKED]` message as LeanCTX's approval gate, not a tool failure, and tell sessions not to retry the same call.
- Docs. INSTALL gains an "Upgrading" section for the Codex re-trust and corrects the statement that Optimax's hook trust survives an upgrade. The website and the README carry the same corrections, list the new opt-in and check, and describe the receipt finder and trusted ids. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.2.

## 0.7.1

Policy v5 adds the Fable rungs to both Claude ladders, removes Opus High and Opus Max, and adds a Design Ladder for visual design work. The Codex ladders and the context stack are unchanged. Both plugin manifests are 0.7.1.

Why. Claude Fable 5.2 joins the Claude ladders as a new family. Its rungs sit between Opus Medium and Opus XHigh, and above Opus XHigh as Fable High. Visual design work is judged differently from code and documents, so it gets its own tier and its own five-run track, which keeps its scores from mixing with other results.

Migrating from 0.7.0 or earlier (steps, in order):

1. Update every machine and thread that shares a synced ledger to 0.7.1 before any of them runs `adopt-policy` or `prepare`. Optimax versions before 0.7.1 cannot read a ledger that contains the v4 to v5 adoption row, and they report `invalid policy adoption`.
2. The first `adopt-policy` or successful `prepare` appends the v5 adoption rows. `status` only reports the policy. Rows before adoption stay byte-identical.
3. Each Claude Executor tier that has a track, and the Claude Advisor track, migrates on its next prepare. Each starts a fresh epoch with reason `policy_migrated` at the nearest v5 rung at or above its old rung. Opus High moves to Opus XHigh for the Executor. For the Advisor, Opus High moves to Opus XHigh and Opus Max moves to Fable High. The new window is empty, and this is not a performance promotion.
4. Codex tracks, epochs and windows continue unchanged. No Codex step is needed.
5. Optional: route visual design work to the `design` tier, which starts at Claude Opus Medium or Codex Sol High. It is a new tier, so its first track starts with reason `initial`.

Changes.

- Policy `optimal-ultra-ladder-v5`. The v1 to v4 registries stay frozen so historical events replay unchanged. The `design` tier is rejected under v1 to v4 with a `ValueError`.
- Claude Executor ladder: Haiku High, Haiku XHigh, Haiku Max, Sonnet High, Opus Medium, Fable Medium, Opus XHigh, Fable High. Opus High is removed. Tier starts are unchanged: `low` at Haiku High, `medium` at Haiku Max, `high` at Sonnet High, and `business_doc` at Opus Medium.
- Claude Advisor ladder: Opus Medium, Fable Medium, Opus XHigh, Fable High. Opus High and Opus Max are removed. Context floors keep their rung indices: Medium is rung 0 (Opus Medium), High is rung 1 (Fable Medium), and Super High is rung 2 (Opus XHigh). Fable High is the escalation rung.
- Fable family: the logical `fable` family, with the current target Claude Fable 5.2, API identifier `claude-fable-5-2`, and Agent-tool alias `fable`.
- Design Ladder: a new `design` Executor tier for visual design work. That covers UI and screen design, web pages and landing pages, slides and decks as visual artifacts, images, illustrations, visual diagrams, design systems and visual styling. It is its own track. Its rungs are the suffix of the host ladder from its floor: Claude Opus Medium, Fable Medium, Opus XHigh, Fable High, and Codex Sol High, Sol XHigh, Sol Max. Prose, copy, non-visual code and architecture documents are not design, and a mixed task is split.
- Routing helper: `session_policy.executor_tier(complexity, work_kind="general")`. `work_kind` accepts `general`, `visual_design` (always `design`) and `business_doc`. A `work_breakdown.readiness` item accepts the same optional `work_kind`, validated and defaulting to `general`. Other values raise `ValueError`.
- Migration: Claude Executor and Advisor tracks retire and start a fresh lineage (`executor-v5` and `advisor-v5`). A v4 Claude run assessed after adoption is excluded with `policy_changed`. Codex lineage stays `executor-v2` and `advisor-v3`.
- Cost: Fable 5.2 is about twice Opus 5.5 per token ($8 and $40 per million input and output tokens, against $4 and $20). High-context Claude Advisor consultations now start at Fable Medium.
- Native advisor caveat: Claude Code's native advisor (`/advisor`, `advisorModel`, `--advisor`) runs on the Claude API advisor tool, where a Fable 5.2 executor accepts only `claude-fable-5-2` or `claude-mythos-5-2` as its advisor and any other advisor returns HTTP 400. Claude Code does not attach a lower-ranked advisor and resends a refused pairing without one, so a Fable rung under an Opus `advisorModel` runs without advisor calls instead of failing. Optimax's own Advisor is a separate subagent invocation and is not affected. Only callers that use the API advisor tool directly must treat an unpaired Fable rung as unavailable, so the capability rule moves up.
- Forward incompatibility: Optimax versions before 0.7.1 cannot read a ledger that contains the v5 adoption row. Upgrade every machine and thread that shares a synced ledger together.
- Docs, the website and the README describe the v5 ladders and the Design Ladder. Both plugin manifests are 0.7.1. The context-stack version string and its MCP client identity are 0.7.1 as well, with no behavior change.

## 0.7.0

The context and memory stack goes from five tools to three: Graphify, agentmemory and LeanCTX. RTK and Context Mode are retired.

Why. An ultradeep evidence review found that shell-output compression gives no net billed-cost saving (pooled +2.7% cost, interval -0.9% to +6.3%, across 8 independent studies), and that hidden exit codes and raw re-runs of compressed commands remain unresolved. Context Mode is licensed Elastic-2.0 (source-available, not OSI open source), while LeanCTX already provides sandboxed execution that returns only stdout (`ctx_execute`), fused search (`ctx_search`), URL fetch (`ctx_url_read`) and automatic externalizing of oversized output. The shell is now the plain host shell with no compressor; LeanCTX's own shell tools stay disabled.

Migrating from 0.5.x or 0.6.x (steps, in order):

1. `stack.py plan --tools all` and `stack.py retire --tools rtk,context_mode --dry-run` show every host file diff first. Nothing changes without `--yes`.
2. `stack.py retire --tools rtk,context_mode --yes` (add `--opt-in disable_cm_plugin` if a Context Mode Claude plugin is enabled). Each touched file is backed up under `~/.optimax/stack/backups/`.
3. `stack.py wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config` converges LeanCTX: it removes the `disabled_tools` names the old policy added only for Context Mode, so `ctx_execute`, `ctx_search` and `ctx_url_read` become available again. Add `--opt-in telemetry_off` to turn LeanCTX telemetry off.
4. `stack.py verify` exits 0 when the stack is clean.
5. In Codex, run `/hooks` and trust the changed `~/.codex/hooks.json` (hooks are trusted by content hash). Start a new Claude Code or Codex session.
6. Optional: uninstall what is no longer used. `retire` keeps the binaries and data and prints how: `npm uninstall -g context-mode`, `brew uninstall rtk` or `cargo uninstall rtk`, and the `~/.context-mode` data directory.

Changes.

- New `stack.py retire --tools rtk,context_mode [--yes|--dry-run] [--opt-in disable_cm_plugin] [--force]`. It plans with diffs, then removes only the retired tools' entries and leaves every sibling alone: `rtk hook claude` (the hook entry, not its group's other hooks), `rtk hook codex`, the six `node .../context-mode/hook.mjs --agent codex` hooks that `context-mode setup` registers, Context Mode's obsolete Claude cache-heal hook, and Context Mode's MCP registrations in `~/.claude.json`, Claude `settings.json` and Codex `config.toml` (the canonical `context-mode` key, the native `server.mjs` entry and the `user-context-mode` alias). It backs up every file, forgets the recorded MCP projections in `receipts.json`, revokes the retired tools' install and wire consent, and is idempotent. A Context Mode Claude plugin that is enabled stays enabled unless `disable_cm_plugin` is given; a disabled one stays disabled; project-scope registrations are reported, never edited. It keeps binaries and data (and reports how to remove them), and refuses while Silver Bullet owns the wiring unless `--force`.
- `ACTIVE_TOOLS` is Graphify, agentmemory and LeanCTX; `--tools all`, consent-driven tool selection, the post-update re-wire, `install`, `update`, `wire`, `repair`, `plan`, `doctor` and `verify` use only those. Naming `rtk` or `context_mode` to any of them is refused (exit 2) with a pointer to `retire`, and recorded consent for them is ignored, so they are never re-wired. `status` still reports all five manifest tools.
- The shared `five-tool-stack/v1` manifest is unchanged byte for byte from 0.6.1: all five tool entries, the `five_tool_routed` profile and the `rtk_rewrite` and Context Mode coordination rules stay, because Silver Bullet shares the file and Optimax's own readers still validate it. Optimax now only treats RTK and Context Mode as retired. A byte-compatibility test pins the 0.6.1 output (`tests/fixtures/manifest-v0.6.1.json`), and `verify` no longer requires a retired tool's binary to exist.
- LeanCTX config: `excluded_commands` is no longer required or planned (an existing value is left alone), and the `leanctx-excluded-rtk` check is removed. `disabled_tools` keeps shell, memory, knowledge, session and graph tools disabled (plain host shell; agentmemory; Graphify) while Context Mode's collision rule stays live as long as Context Mode is registered with any host; once it is not, `repair_tool_config` removes only the execute, search, fetch, url_read and index names the old policy added for Context Mode (user-added names are kept). Rules injection stays off.
- `verify`: FAIL when a retired tool is still wired by Optimax (`retired-wiring`; WARN when Silver Bullet owns the wiring or the registration is project-scoped); FAIL when any LeanCTX shell tool is exposed (`leanctx-no-shell`); WARN when host-level settings still hide LeanCTX's execute, search or fetch tools (`leanctx-hidden-tools`: config `disabled_tools`, Claude `disabledTools`, Codex `disabled_tools`, `LEAN_CTX_DISABLED_TOOLS`, `LEANCTX_DISABLE_SANDBOX_MCP`, `LEANCTX_DISABLE_FETCH_MCP`, `LEANCTX_DISABLE_FTS`, `LEANCTX_PRIMARY_FTS=context_mode`); WARN while LeanCTX telemetry is on (`leanctx-telemetry`). New opt-in `telemetry_off` runs `lean-ctx telemetry off` under its own consent.
- `wire` no longer runs `context-mode setup`, never adds `rtk hook`, and no longer folds a `user-context-mode` alias (it only folds aliases of the entries it projects). Plans no longer disclose Context Mode's licence or RTK's, and disclose LeanCTX's telemetry default.
- `SessionStart` hook: the reminder routes graph to Graphify, memory to agentmemory, reads, AST, sandbox, search and web fetch (`ctx_url_read`) to LeanCTX, and shell to the plain host shell with no compressor; it appears only for a valid manifest plus wire consent for Graphify, agentmemory or LeanCTX (consent for a retired tool alone no longer counts), and nothing is emitted while a `silver-bullet@` plugin is enabled. It stays read-only. `hooks/hooks.json` is unchanged, so Codex hook trust is unaffected.
- Docs: SKILL.md (its description still names RTK and Context Mode so the retire path can be found), the routing table, README, INSTALL and the skill's agent card describe the three-tool stack and the migration. The development log of the red and green runs is `docs/dev/three-tool-tdd-log.md`. Both plugin manifests are 0.7.0.

## 0.6.1

- Plugin manifests, LICENSE, README and website now credit Ālo Labs as author and copyright holder, with no personal name. Both plugin manifests are 0.6.1.
- README rewritten to match the new site.
- No runtime or behavior change.

## 0.6.0

- Ledger git sync is now enabled per project, never per person: it runs only in repositories that commit a team.json setting asking for it. `PROJECTROOT/.optimax/team.json` may contain `"sync": "on"` (for example `{"schema":1,"sync":"on"}`, with `"suggest"` optional). It enables `performance.py sync [--push]` and `reconcile` only when the file is committed in git `HEAD` (`git ls-tree HEAD -- .optimax/team.json` lists a regular file) and its blob equals the working file byte for byte. Neither the file nor `.optimax` may be a symbolic link, and `PROJECTROOT` must be the git toplevel. An uncommitted, staged-only or locally modified file is refused (`team_not_committed`, `team_modified`, `team_symlink`, `team_unverified`). `"sync": "off"` is an explicit project-level off, equivalent to absent (`team_sync_off`). The schema is strict: `schema` 1 plus at least one of `suggest` and `sync`, each `"on"` or `"off"`, and no other key; anything else has no effect (`corrupt_team`).
- Gate precedence: kill switch `OPTIMAX_AUTOACTIVATE=0`, then `OPTIMAX_SYNC=0` (a personal opt-out that beats team.json), then the committed team setting (source `team`), otherwise `sync_disabled`. `SYNC_DEFAULT` is removed; the gate lives in `activation.sync_state`, and `performance.sync_gate` now returns `(enabled, reason, details)`. A disabled `sync` or `reconcile` reports `sync_disabled` followed by its details; an enabled one reports details as `sync_notes`.
- The gate verifies the checkout being synced, not its primary checkout: `.optimax/team.json` is read from the `--root` given to `sync`/`reconcile`, and `ls-tree HEAD` runs there, so a linked worktree follows its own branch's setting in both directions. That root must be its git toplevel, so a subdirectory of a repository with a committed team.json gets `team_unverified`. Activation and `suggest` still use the primary checkout. "Committed in HEAD" includes local, unpushed commits: it stops accidental, uncommitted edits, not deliberate local ones; `OPTIMAX_SYNC=0` is the personal opt-out.
- `sync` and `reconcile` act only for an on session: unless `--session` has `session_state` `on` in the ledger they refuse with `session_not_on` before any fetch or write. During a merge of the default branch the session is read from our side of the conflicted ledger, so the merge-resolution flow still works for the on session.
- Retired personal enablers: `OPTIMAX_SYNC=1` alone no longer enables sync (`sync_disabled` with `team_sync_required`). `on --scope project|user --sync` is refused before any write, with a message pointing to team.json (`Engine.set_enabled(sync=True)` raises the same). Consent files saved by 0.4.0 or 0.5.0 (`sync.local.json`, `sync.json`) are ignored and reported (`sync_consent_ignored`), never deleted automatically; `off --scope` and `clear-default` still remove them. `activation.write_sync` is removed.
- Activation is unchanged: team.json still never enables Optimax; it only suggests, and its sync setting matters only in sessions that are already on. `resolve` (and so `status`'s `activation`) adds `team_sync`, `sync` (bool), `sync_source` (`team` or `null`) and `sync_reasons`. The HEAD check runs read-only git queries with timeouts in `performance.py`; `activation.py` still never imports `subprocess`, so its own `resolve` command and the hook report a team `"sync": "on"` as `team_unverified`. A symlinked team.json or `.optimax` no longer yields a suggestion either (`team_symlink`).
- `SessionStart` hook: stays read-only and never runs git. At startup, when a default is on or the project has a `model-perf/` directory, and the working team.json asks for sync, it adds one fixed line saying the ledger will be committed and pushed and that the first sync's `publication_notice` must be shown. The `publication_notice` on first sync is unchanged.
- Older readers: the 0.3.0-0.5.0 resolver (checked against bf4df04) accepts only `{"schema":1,"suggest":...}`, so a team.json with a `sync` key reads to it as `corrupt_team`: no suggestion line, but default, source and user id are unchanged, so activation is unaffected. Older sync gates never read team.json, so the team setting never makes an older controller sync.
- Docs: SKILL.md, the policy (team.json never enables activation but may enable ledger sync; why; everyone's ledger in that repository gets committed), the controller reference, INSTALL (cloud: commit `.optimax/team.json` with `"sync":"on"` instead of `OPTIMAX_SYNC=1`) and README. Both plugin manifests are 0.6.0.

## 0.5.0

- Add the `context-stack` skill (`/optimax:context-stack`, Codex `$context-stack`) and its CLI, `skills/context-stack/scripts/stack.py`, for installing, wiring, verifying and repairing the five-tool context and memory stack: Graphify and agentmemory (memory), RTK, Context Mode and LeanCTX (context). Commands: `status`, `plan`, `install`, `update`, `wire`, `verify`, `doctor`, `repair`, with `--platform claude|codex|both`, `--tools`, `--yes`, `--dry-run`, `--accept-license`, `--opt-in`, `--force`, `--adopt`, `--home` and `--json`. Without a TTY and without `--yes` a mutating command prints the plan and exits 2; verification exits nonzero on any failed check.
- Consent: nothing is installed, wired, started or written to a project without a recorded yes. Consent lives per user in `~/.optimax/stack/consent.json` (override `OPTIMAX_STACK_HOME`), never in a repository file. Per tool `install` and `wire`; separate opt-ins `service`, `disable_cm_plugin`, `remove_conflicting_hooks`, `repair_tool_config` and `project_files`; Context Mode's Elastic-2.0 licence must be accepted with `--accept-license context-mode=Elastic-2.0`. Plans disclose that Graphify documentation indexing may call an LLM API. Install commands come only from a built-in table; no `curl | sh`, and Node for Context Mode (>= 24.15) is provisioned with SHA-256 verification when the default node is older.
- Shared manifest: Optimax reads and writes the same `five-tool-stack/v1` manifest as Silver Bullet (same path, same bytes, compare-and-swap writes), so either reports no change on the other's output. When Silver Bullet is installed it owns host wiring and `wire` refuses unless `--force`. Optimax never writes under `~/.silver-bullet` or Silver Bullet's config.
- Host wiring: structural, backed-up, re-validated edits of `~/.claude.json`, `~/.claude/settings.json`, `~/.codex/config.toml` and `~/.codex/hooks.json` (MCP entries only when absent or still equal to what Optimax wrote; RTK first in Claude's Bash `PreToolUse`; `rtk hook codex` appended for Codex; only the built-in lean-ctx hook removal list; skipped under `CI` or `OPTIMAX_STACK_SKIP_HOST=1`). LeanCTX `disabled_tools` is computed from live MCP handshakes against Context Mode and agentmemory, and applied with `lean-ctx config set`, falling back to a structural edit of `config.toml`. After a Codex hooks change, re-trust the hooks with `/hooks`.
- `verify` checks the manifest, binaries and versions, RTK identity (`rtk gain --help`), an MCP handshake with tool count for every MCP tool, overlapping tool names, duplicate registrations, RTK-first Claude hook order, absence of lean-ctx rewrite and observe hooks, the Codex RTK hook, agentmemory health, and `rtk` in lean-ctx `excluded_commands`.
- `SessionStart` hook: adds one routing-reminder line (Graphify first, memory/shell/sandbox/read ownership, re-read before editing) only when the shared manifest validates and wire consent is recorded for at least one tool. Bounded file reads only: no subprocess, no network, no writes. `hooks/hooks.json` is unchanged, so Codex hook trust is unaffected.
- Live-verified host facts: Context Mode 2.x is projected as `context-mode server --agent claude-code|codex` in host entries only (the shared manifest keeps `args: []`; 1.x keeps no args), and on Codex `context-mode setup --agents codex --yes --no-input` runs first and its native entry is accepted. Optimax never runs `rtk init --codex` and touches `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`. Duplicate MCP keys (`lean-ctx`, `lean-ctx-standalone`, `user-context-mode`) fold into the canonical keys with env preserved, and an enabled `lean-ctx@*` plugin is disabled under `disable_cm_plugin`. `update` snapshots host and instruction files, restores `CLAUDE.md` and `AGENTS.md` byte for byte after an updater, and re-wires under stored consent. `verify` adds an agentmemory bridge `watchdog` warning, the `server.log` tail on a failed health check, and an obsolete cache-heal hook warning. The prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is read once as a migration source and never written.
- Packaging: `build_release.py` bundles the skill (`CONTEXT_STACK_FILES`) in `optimax-plugin.zip`; both plugin manifests are 0.5.0. README gains "Context and memory: the five-tool stack"; INSTALL gains stack installation, verification and Silver Bullet coexistence.
- LeanCTX rules block: under `repair_tool_config`, `wire`/`repair` set lean-ctx `rules_injection = "off"` and `setup.auto_inject_rules = false` and remove its balanced `<!-- lean-ctx -->` block from `CLAUDE.md` and `AGENTS.md` (backed up; unbalanced markers are reported and left alone). `verify` FAILs (`leanctx-rules-injection`) until both settings are set and WARNs (`instruction-leanctx-block`) while a block remains.
- Instruction files are safe across tool commands: `wire` snapshots `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` before host tool commands such as `graphify install` and restores them byte for byte in a `finally` block, so a failed or aborted command can no longer leave them truncated; `install`/`update` restore in a `finally` block too.
- The agentmemory service is restarted only when its launchd plist or systemd unit changes or the server is not healthy; re-running `wire` leaves a healthy, unchanged service running.

## 0.4.0

- Ledger binding: a git-tracked ledger is bound to its repository, not its path. A ledger whose recorded root differs from `PROJECTROOT` now loads when the git toplevel equals `PROJECTROOT` and the exact ledger path is committed in `HEAD` (or in `MERGE_HEAD` during a merge). That committed copy must validate for the same `user_id`, share the working metadata row, and its rows must be a prefix of the working rows. An index entry alone, or a copied or forged file at a tracked path, never binds. The check uses read-only `git` subprocesses with timeouts. No relocation row is written and the metadata row format is unchanged, so older controllers keep the path-only binding (they still refuse such a clone, as before). Untracked, non-git and below-toplevel ledgers still fail closed.
- Add opt-in ledger git sync so model-perf learning survives across fresh cloud containers and parallel threads: `performance.py sync [--push]`, `performance.py reconcile`, and `Engine.sync` / `Engine.reconcile`. Sync is enabled by `OPTIMAX_SYNC=1` or by consent saved with `on --scope project|user --sync`. `OPTIMAX_SYNC=0` and `OPTIMAX_AUTOACTIVATE=0` make it a reported no-op, and without opt-in it reports `sync_disabled`. The default policy is the single constant `SYNC_DEFAULT = "opt-in"`. Sync refuses detached HEAD, `main`/`master`/`trunk`/`release/*` and `OPTIMAX_SYNC_PROTECTED` globs. It also refuses the default branch, whether named by the local `origin/HEAD` or, with `--push`, by the remote itself (`ls-remote --symref`). An unset `origin/HEAD` refuses commit-only sync with `default_branch_unknown`. Sync validates the ledger under its lock. It then commits only the exact ledger path (`git add -f`, `git commit --only` with `:(literal)` pathspecs), leaves other staged changes staged, and restores the ledger and its index entry if a later step fails. It never bypasses hooks. Environment `core.hooksPath`, `include.*` and `includeIf.*` entries are removed. Sync refuses with `hooks_overridden` when `core.hooksPath` still comes from command-scope configuration or from an inherited custom `GIT_CONFIG_GLOBAL`. The branch name comes from `symbolic-ref HEAD` without `--short`, so a same-named tag cannot hide `main` or corrupt the push refspec. `--push` fetches the remote's default branch, reconciles, and pushes `HEAD` to the current branch without force. It retries only network-looking failures on git's own error lines (2, 4, 8 and 16 seconds), never rejections, hook refusals, HTTP 4xx or a timed-out push. The first sync of a ledger returns a fixed `publication_notice`: user id, session ids, model ids and scores become git history.
- Reconcile ("main wins, replay ours"): when the default branch's ledger is not a prefix of ours, main's rows are kept first and our rows after the common prefix are replayed through the controller's own validation. Completed pairs go in, re-anchored to main's current epoch when only the epoch differs (same rung, exact model, model map and effort, for example both threads starting the same track). Re-anchoring also requires an epoch unknown to main and the same previous epoch, so an earlier visit to a rung never joins a later one. Their assessments are re-recorded through the normal path, so eligibility, exclusions and transitions are recomputed. True mismatches, such as another rung after a promotion on main or another model, are dropped and counted. Every session's on/off rows that validate are kept, so earlier sessions' runs replay, and the current session's in-flight reservations are kept. A ledger conflict while merging the default branch into a thread branch is resolved by `sync`, which stages the ledger. Conclude the merge with `git commit --no-edit` and run `sync --push` again.
- Activation: the activation-v1 consent record is unchanged. `on --scope project|user --sync` stores sync consent in a separate file that 0.3.x readers never open: `sync.local.json` beside the project preference, or `sync.json` beside `$OPTIMAX_PREFS_PATH` or in `~/.optimax/`. Older resolvers therefore give the same result for every layer. `off --scope` and `clear-default` remove it. `resolve` adds `sync`.
- Contract: when sync is enabled, the Orchestrator runs `sync` after each successful assessment and `sync --push` once before its final reply or its own push. Hooks stay read-only, with no git side effects. Cloud guidance adds `OPTIMAX_SYNC=1` alongside `OPTIMAX_DEFAULT` and `OPTIMAX_USER`.

## 0.3.1

- Fix: Codex ignored the Optimax `SessionStart` hook. When a plugin has a root `plugin.json` (the agent-plugins.org portable manifest), Codex uses that file and ignores both `hooks/hooks.json` and any `hooks` field in `.codex-plugin/plugin.json`, so the hook never loaded (observed on Codex CLI 0.172.0). The root agent-plugins.org manifest is removed, `.codex-plugin/plugin.json` now declares `"hooks": "./hooks/hooks.json"` explicitly, and `build_release.py` refuses to build if a root `plugin.json` exists. The Claude manifest is unchanged apart from the version; Claude Code auto-discovers `hooks/hooks.json`, so it declares no `hooks` field (a duplicate declaration could double-load).
- Codex users must trust the Optimax hook once with `/hooks` after install or update; Codex skips untrusted plugin hooks silently.
- The 0.3.1 package itself has not yet been live-tested in Codex; see [Codex acceptance](docs/CODEX-ACCEPTANCE.md).

## 0.3.0 (prerelease)

- Add standing activation defaults. `on --scope project|user` and `off --scope project|user` save a per-user default (project: `.git/optimax/activation.local.json` inside the primary checkout's real `.git` directory, which git never transmits, or `.optimax/activation.local.json` with a `.gitignore` for a project root without one; user: `~/.optimax/activation.json` or `$OPTIMAX_PREFS_PATH`). Precedence is kill switch (`OPTIMAX_AUTOACTIVATE=0`), then project preference, then `OPTIMAX_DEFAULT`, then user preference. A saved default is consent to run the explicit activation flow, not an active session; an older activation policy version requires reconfirmation. A committed `.optimax/team.json` can only suggest a default and never enables Optimax.
- Add a read-only `SessionStart` hook (`hooks/hooks.json`, `skills/optimax/scripts/activation.py hook`). It writes nothing, never reads ledger contents, always exits 0, and emits fixed-template context. On startup/clear with a default on it tells the model to load the Optimax skill and run `on --source auto:<source>`; on resume/compact it emits a reminder to re-apply the enabled-session execution contract (see issue #2 below).
- Add `on --source explicit|auto:project|auto:env|auto:user`; `auto:*` is refused unless the resolved default is on and matches the requested source. Session events record the activation `source`, and `status` now reports `session_state`, `source` and the resolved `activation` default.
- Fix [issue #3](https://github.com/alo-exp/optimax/issues/3): the controller scripts (`performance.py`, `work_breakdown.py`) no longer rely on the script directory being on `sys.path` and run under `python3 -I` and `-P` (including `--help`).
- Fix release-build rollback when a replaced archive reuses its predecessor's inode: promotion now compares identity plus content digest before restoring a backup.
- Mitigate (not enforce) [issue #2](https://github.com/alo-exp/optimax/issues/2): on resume and compact the hook emits a reminder to check `status` and re-apply the enabled-session execution contract. It fires when a standing default is on or when the project has an Optimax ledger directory (`PROJECTROOT/model-perf/` exists; existence check only, never listed or read), even if the user ID is unknown (the command then uses a `<user>` placeholder). It is conditional context, not enforcement; compliance depends on the model following it. No Executor/Advisor checkpoint wording changed.
- Review fixes: project preferences now record the canonical primary `root` and are ignored (`foreign_pref`) when copied from another checkout, lack `root`, or (POSIX) are not owned by the current uid. The owner check applies to project preferences only, because user preferences may live on mounts such as `/mnt/project-files` that another uid owns. An existing but invalid project preference blocks lower layers instead of falling through (a valid project `off` still wins), and the hook never emits the activation and reconfirmation paragraphs together. The kill switch also suppresses the reconfirmation notice. The resolved `user_id` comes from the winning layer only.
- Review fixes: `on --source auto:*` is refused (no ledger write) when the session already has an `on` or `off` state; the Codex `AGENTS.md` fallback now activates only if `status` shows session_state unset. `.optimax` symlinks or non-directories are refused for writes and clears, an existing `.gitignore` keeps its mode when appended, and an un-ensurable `.gitignore` line is reported as `gitignore_warning`.
- Preference location and binding: a project with a real `.git` directory keeps its preference at `.git/optimax/activation.local.json` (worktrees use the primary's `.git`), so a committed or cloned file can never supply one and a `.optimax/activation.local.json` file never applies there. A project root without `.git` keeps `.optimax/activation.local.json` (git-ignored) and additionally binds the root directory's device and inode (`root_id`), so a forged file with the expected path is `foreign_pref`. A symlinked `.git/optimax` is refused like `.optimax`. After a write, `write_default` re-resolves and reports `default_not_applied_warning` (with the resolve reasons) when the saved record is not the one that applies. `team.json` stays in `.optimax/`.
- A stale, copied, moved or corrupt project preference still blocks all defaults (fail safe), but the startup/clear hook now says so in one fixed line and names `on|off --scope project` and `clear-default`.
- Review fixes: `on|off --scope` validates the preference target before taking the ledger lock, so a bad target changes nothing; a write failure after the commit returns exit 0 with `activation_default_error`. The activation text now names `--platform <claude|codex>`, marks `--complexity` (`low|medium|high|super_high`) and `--instruction-context` (a JSON object, normally omitted) as optional, and tells the model to run the check before answering the first request; a non-JSON `--instruction-context`/`--native-context` now fails with `--... must be a JSON object` instead of the raw parser message. The stop hint for `auto:env` names unsetting `OPTIMAX_DEFAULT`, `OPTIMAX_AUTOACTIVATE=0`, or `off --scope project`.
- Release archive now includes `hooks/hooks.json` and `skills/optimax/scripts/activation.py`.

## 0.2.0 (prerelease)

- Publish the plugin-only prerelease bundling Review Ladder and Optimax; remove the standalone ZIP installer and fallback. The released runtime source is `4a39c1e`.
- Add the explicit review and repair ladder, Opus Max policy, and audit corrections to the skill instructions.
- Address [issue #2](https://github.com/alo-exp/optimax/issues/2) with explicit substantive Executor ownership and readiness checkpoints before test, implementation and documentation changes; keep root acceptance independent.
- Permit dispatch when the host supports the requested model and effort controls even if effective-setting receipts are unavailable. Unknown effective settings remain ineligible for learned scores, and late recovery must report earlier unprepared work honestly rather than inventing retroactive compliance.
- Add a bounded, read-only instruction audit on explicit activation for Codex and Claude candidates. The host reviews applicability and conflicts; discovery is not proof of loading or complete coverage.
- Preserve historical local automated checks against the earlier two-archive snapshot with their original scope. Separate release qualification matched all 20 v0.2.0 archive files to release-source bytes; 15 November live checks observed installed Codex controls/direct TDD dispatch and isolated exact-archive Claude discovery, controls/resume and direct Agent TDD dispatch. See the [verification report](docs/VERIFICATION.md). Claude's main-profile marketplace installation, full Ultra/Ultracode, complete ladder execution, helper parallelism, authenticated helper effort, adaptive learning and native Windows remain outside that live coverage; catalog resolution and publication retain their separate evidence.

## 0.1.1 (prerelease)

- Add a Windows-compatible performance-controller lock path and filesystem handling while retaining POSIX directory locking.
- Keep Windows lock files in the resolved user profile cache so controllers with different temporary-directory settings share one project lock.
- Retry Windows lock acquisition only for contention; propagate permanent lock errors without retrying indefinitely.
- Add portable regression coverage for Windows lock selection, error handling, cleanup and cross-process coordination. At that historical v0.1.1 qualification, native Windows execution remained untested and Claude live acceptance remained deferred; the later bounded v0.2.0 Claude result is recorded separately above.

## 0.1.0

- Introduce Optimax branding and a single canonical skill shared by thin plugin packages.
- Provide deterministic allowlisted standalone and plugin release archives.
- Preserve historical policy identifiers, event history, and project/user ledger locations.
