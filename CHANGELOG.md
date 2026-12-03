# Changelog

## 0.7.5

Adds a read-only dispatch guard on Claude Code and Codex. In a session that is on, the guard denies a helper dispatch unless its brief carries a run marker from `prepare`. This release also stops the startup hook from writing cache files, gives Codex the current dated model IDs with a guard against model reverts, and makes the ledger binding error name the bound project root. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.5, with no behavior change in the context stack.

Why.

- In one live test of 0.7.4 on Codex, 2 of 6 sessions skipped `prepare`, so no score was recorded for their helper runs. The guard checks for a prepared run before each helper starts.
- The startup hook could write `__pycache__` into the installed plugin cache. It now runs Python with `-B`.

Upgrading from 0.7.4 (steps, in order):

1. Update to 0.7.5. No ledger migration is needed, and the policy stays `optimal-ultra-ladder-v6`.
2. On Codex, open `/hooks` and trust both Optimax hooks: the `SessionStart` hook and the dispatch guard. Codex resets trust on every upgrade. An untrusted guard does nothing, and Codex prints no warning.
3. Start a new session.
4. In each session that is on, run `prepare` for a helper before you dispatch it, and put the `brief_marker` line from its output in the brief. A helper outside adaptive scoring (review, research, native or controller-error) uses `optimax-run: unscored (<category>)` instead.

Changes.

- `hooks/hooks.json` declares two read-only hooks. The `SessionStart` hook command now runs `python3 -I -B`, so it writes no `__pycache__` into the plugin cache.
- New `PreToolUse` dispatch guard, `skills/optimax/scripts/dispatch_guard.py`, on Claude Code and Codex. Its matcher is `^(Agent|Task)$|spawn_agent$`. In a session that is on, it denies a helper dispatch unless the brief has a line `optimax-run: <run_id>` naming a run that `prepare` reserved in this session, or a line `optimax-run: unscored (review|research|native|controller-error)`. Nested helpers are allowed. The guard writes nothing and fails open: when it is unsure, it allows the dispatch.
- `prepare` returns `brief_marker`, the exact line the brief must carry. The marker is not stored in the ledger.
- Opt out with `OPTIMAX_GUARD=0`. The existing kill switch, `OPTIMAX_AUTOACTIVATE=0`, also turns the guard off.
- Codex model guidance uses the current dated IDs `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6-astra`. Before `prepare`, read `status` and reuse each track's recorded `model_id`.
- `prepare` refuses to switch a track back to a model ID it already left, because that revert would start a spurious epoch. A real host rollback can set `"allow_model_revert": true` in the request.
- The ledger root-binding error names the bound root and prints the exact `relocate` command to run after a move you have verified. When the `from_root` you pass does not match, the error names the bound root and gives no relocate command.
- Docs, the website and the README describe the guard, the hook trust steps and the current model IDs.

Known limits.

- The guard cannot tell when one run ID is used for two spawns.
- The guard does nothing on a host that has not trusted the hook. Codex trusts hooks again after every upgrade.
- The guard is covered by unit tests that run the script with fake hook input. No live Claude Code or Codex run of it is recorded.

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
