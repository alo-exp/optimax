# Install Optimax

Use the unified Ālo Labs marketplace for a plugin installation. The commands below resolve the published catalog, so check the installed version afterwards: catalog publication and host installation are separate gates. See the [verification report](docs/VERIFICATION.md) for tested support.

Requirements:

- Python 3.9 or newer, available as `python3`. The controller scripts and the hooks run with it. Python 3.11 or newer is needed when context-stack commands must read or edit Codex or lean-ctx TOML files, including a Context Mode retirement dry run with a nonempty Codex config.
- Load one copy of Optimax. Do not keep a second standalone copy next to the plugin.

## Codex plugin

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

Then invoke `$optimax on`, `$optimax status` or `$optimax off` in the Codex conversation. The plugin also bundles Review Ladder at `skills/review-ladder/`; after host discovery, invoke `$review-ladder` with a bounded review scope.

### Trust the hooks

Optimax ships four read-only hooks in `hooks/hooks.json`: `SessionStart`, `PreToolUse` (the dispatch guard), `UserPromptSubmit` (the review prompt check) and `Stop`. Codex trusts a plugin hook by its content hash and plugin version, and a hook it has not trusted does not run, so trust all four.

1. Start a new Codex session after installing or upgrading. Codex shows a "Hooks need review" prompt at startup. In a live test on Codex CLI 0.173.0 it offered to review the hooks, to trust all and continue, or to continue without trusting. Review them and trust each Optimax hook.
2. In `/hooks`, the Optimax hooks can show as `Unnamed hook`. Tell them apart by their source (`Plugin - optimax@alo-labs-codex`) and their event and matcher.
3. Start a new session after you trust them. In-session `/hooks` can show a hook as Trusted while the running session still refuses it.

The trust keys are `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0` (the review prompt check, new in 0.7.6; its key is confirmed live on Codex CLI 0.173.0) and `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`. If the plugin came from another marketplace, replace `alo-labs-codex` with `<marketplace>`.

An untrusted hook is silent: a standing default does not apply, the dispatch guard checks nothing and the `Stop` hook does nothing, and `codex exec` prints no warning. `stack.py verify` cannot read Codex trust state.

### Check that the guard runs

After `on`, `performance.py` prints `guard_trust` and a required self-test step. Spawn one helper named `ox_guard_selftest`. In a guarded on session, expect a denial that starts `Optimax guard active (0.7.6)`. No helper starts, and the denial confirms only this `PreToolUse` call. If the helper starts, check `OPTIMAX_GUARD`, `OPTIMAX_AUTOACTIVATE`, the enabled session and project root, and hook delivery before diagnosing trust. `guard_trust` is `untrusted` when Codex's `config.toml` has no entry for the hook, `unverified` when an entry exists (the entry alone does not prove the guard ran) and `unknown` when the file cannot be read. A missing `config.toml` counts as `untrusted`, because Codex has then trusted nothing. `hooks_trust` gives the answer for each of the four hooks. When the plugin's path names its marketplace, only that marketplace's entries count. The self-test step is printed again as `required_next_step`: run it right after `on`, and do not skip it.

### Your user id

Optimax names your ledger after a stable user id: `model-perf/<user>-model-perf.csv`. You do not need to pick one. Optimax finds it itself, after `OPTIMAX_USER`: the one ledger that already holds this session, the project's saved id, a valid project or user activation record, then your GitHub or GitLab login (the GitHub CLI login (`gh auth login`), a global git `github.user`, or the GitLab CLI login (`glab auth login`)) already on your machine, lowercased, and remembers it for the project (`.git/optimax/identity.json`, never committed). It reads local config files only: no network, no token, never git `user.email` or `user.name`, and never your OS user name. If it finds none, the agent asks you once for an id and prints the ready command. To choose the id yourself, set `OPTIMAX_USER` in your environment, which takes precedence during automatic resolution, or run `on --user <id> --pin-user`. A non-`auto` `--user` overrides it for that controller invocation. If the project already has a ledger under a different id, Optimax asks once whether to continue it or start a new one, then remembers. When it has to ask for an id, it asks with the host's own question interface where there is one, runs no `gh api` or other network call, and never offers your OS login name. On Codex the agent shell inherits the environment of the Codex app-server daemon, not of your terminal, so `OPTIMAX_USER` set in a terminal may not arrive. Use the id the hook context names, pass `--user <id>` to the controller, or let `on` save the project's id, which later sessions take from the saved record. The hook and the agent's shell can differ in more than the user id. `OPTIMAX_DEFAULT`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME` can differ too, and `shell_environment_policy.set` in the Codex config reaches only the agent's shell, never the hooks. A standing default that comes only from `OPTIMAX_DEFAULT` in the hook's environment cannot be backed in the shell, so the hook prints an `on` command without `--source`: run it as printed. To make a default visible to both, save it with `on --scope project` or `on --scope user`.

## Claude Code plugin

Run these commands in Claude Code:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
/optimax:optimax status
/optimax:optimax on
```

The same steps work from a shell as `claude plugin marketplace add alo-labs/agent-plugins` and `claude plugin install optimax@alo-labs`. Use `/optimax:optimax off` to disable the policy. Claude Code discovers the plugin's hooks by itself, so there is no trust step.

Check the installed version with `claude plugin list`. It prints `optimax@alo-labs` with its version, which should match the newest `## x.y.z` heading in [CHANGELOG.md](CHANGELOG.md).

After the host discovers the bundled review skill, invoke `/optimax:review-ladder` with a bounded review scope. Any shorter alias depends on the host. The plugin archive contains both Optimax and Review Ladder; adding source files or rebuilding an archive does not register a new skill in an existing session.

### Headless runs and auto mode

In `claude -p` and in auto mode, the host can deny the controller command, and Optimax then stays off without a prompt. Allow the controller scripts with a permission rule such as:

```text
Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)
```

Replace `<plugin>` with the installed plugin directory, for example `~/.claude/plugins/cache/alo-labs/optimax/<version>`. Optimax prints each command on its own, never joined with `;` or `&&`, so one rule matches them. The rule was run live in December 2026 in `claude -p`: it let a single `python3 -I -B <plugin>/skills/optimax/scripts/...` command through. It does not cover a call that joins commands with `;` or `&&`, a call with a heredoc, or any other command; the host still denies those. In a headless run use one command per call, with no heredoc and no `;`, and fill in the one-line `--json` templates that `on` and `status` print (`prepare_json_template`, `prepare_advisor_json_template`, `assess_json_template`) instead of the heredoc forms. In auto mode the host can also block the reads that the activation instruction audit makes; that is a host limit, and the agent should say which reads were blocked.

Installation does not enable the session policy; a default you set explicitly does (below). Optimax finds your user ID from your GitHub or GitLab login (see Your user id); the canonical project root is established on first use; private learning stays under that project's `model-perf/` directory. Skill off does not uninstall the plugin or change native mode settings. A sandbox that cannot write your host configuration or skill directory cannot complete a global installation; run the appropriate command in an authorized host session. The [Claude acceptance record](docs/CLAUDE-ACCEPTANCE.md) is a dated historical runbook, not a statement about the current version.

## Upgrading

Upgrade, check the version, then start a new session. A running session does not register skills or hooks that arrived with the upgrade.

- Claude Code: run `claude plugin marketplace update alo-labs`, then `claude plugin update optimax@alo-labs`, then `claude plugin list`. Claude Code needs no re-trust.
- Codex: run `codex plugin add optimax@alo-labs-codex`, then `codex plugin list --json`. Do not rely on `codex plugin marketplace upgrade`: it can say up to date while the installed plugin is old.

On Codex, every upgrade resets hook trust, even when `hooks/hooks.json` is byte-identical, because Codex keys trust to the plugin version as well as the hook content. Editing any file in the plugin does the same. Start a new session, answer the "Hooks need review" prompt by trusting each Optimax hook (all four keys above), then run the guard self-test. Optimax 0.7.6 added the `UserPromptSubmit` and `Stop` hooks, so an upgrade from 0.7.5 has two more hooks to trust.

Optimax 0.7.6 introduces policy `optimal-ultra-ladder-v7`. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. Update every machine and thread that shares a synced ledger before any of them adopts v7. See [CHANGELOG.md](CHANGELOG.md).

## Context and memory: the three-tool stack

The plugin bundles the `context-stack` skill. It installs and wires Graphify, agentmemory and LeanCTX on Claude Code and Codex, and verifies the result. It runs only on your explicit yes; installing the plugin changes nothing on its own. In Claude Code invoke `/optimax:context-stack`; in Codex invoke `$context-stack`. The CLI is `skills/context-stack/scripts/stack.py` inside the installed plugin (Python 3.9 or newer; reading Codex and lean-ctx TOML needs Python 3.11 or newer). A command that needs TOML on an older Python refuses before it records consent or changes anything, and prints the exact command to re-run under `python3.13`, `python3.12` or `python3.11` found on `PATH`; with `--json` that command is the `rerun` key. RTK and Context Mode, part of the stack before 0.7.0, are retired: see the upgrade steps below.

```sh
S="<plugin dir>/skills/context-stack/scripts/stack.py"
python3 -I "$S" status
python3 -I "$S" plan --tools all
python3 -I "$S" install --tools all --yes
python3 -I "$S" plan --tools all --opt-in remove_conflicting_hooks,repair_tool_config
python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
python3 -I "$S" verify
```

- On Windows, skip `install`: tool installation and update are macOS and Linux only. Install the tools using their vendor instructions, then run `doctor` and `wire`.
- Review the first `plan` output before approving installation. After installation, review the second `plan` with the same tools and opt-ins as the intended `wire` before approving wiring: an earlier plan can omit host changes for tools not yet installed and changes gated by those opt-ins. Without a TTY, `install`, `update`, `wire`, `repair` and `retire` refuse to run without `--yes` and print the plan (exit 2). Mutating commands need an explicit `--tools`. For `plan` and active-tool commands, `all` means Graphify, agentmemory and LeanCTX. For `retire`, `all` means RTK and Context Mode.
- Prerequisites: `uv` or `pipx` (Graphify), Node 20 or newer with `npm` (agentmemory), Homebrew or `cargo` (LeanCTX). Graphify indexing of documentation may call an LLM API; the project index is code-only (`graphify update . --no-cluster`). LeanCTX sends pseudonymous product telemetry by default; `verify` warns while it is on, and `--opt-in telemetry_off` runs `lean-ctx telemetry off`.
- Upgrading from the five-tool stack (Optimax 0.5.x and 0.6.x wired RTK and Context Mode): run `plan --tools all`, then `retire --tools rtk,context_mode --dry-run` to see every diff, then `retire --tools rtk,context_mode --yes` (add `--opt-in disable_cm_plugin` if a Context Mode Claude plugin is enabled), then `wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config`, then `verify`. `retire` removes only the RTK and Context Mode hook entries and MCP registrations (every other hook and server stays), backs each file up, revokes their consent and keeps their binaries and data; it prints how to uninstall them. Once Context Mode is no longer registered, `wire` removes only overlap names in the Optimax ownership receipt from LeanCTX `disabled_tools`. Names from older wiring without a receipt stay disabled; `verify` reports them for manual review. To restore those tools, review and remove the names by hand in lean-ctx `config.toml` `disabled_tools`. Open Codex, run `/hooks` and trust the changed hooks, then start a new session.
- `ctx_execute` and `[BLOCKED]`: LeanCTX runs `python` and `javascript` code only after an approval that neither Claude Code nor Codex can show, so `ctx_execute` returns `[BLOCKED] ctx_execute runs python code only after the user approves it...` until the language is allowed. That is the approval gate, not a failure. `language=shell` works without it. To allow the interpreters, opt in once: `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages`. It adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml` (existing entries are kept, every other byte is unchanged, the file is backed up under `~/.optimax/stack/backups/`, and re-running is a no-op). It is off by default because of the tradeoff: afterwards, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt and without a per-call approval. Start a new session afterwards; `verify` shows the allowed languages as `leanctx-execute-languages`.
- Codex: after `wire` or `retire` changes `~/.codex/hooks.json` (`wire` removes lean-ctx Codex hooks; `retire` removes `rtk hook codex` and Context Mode's six hooks), open `/hooks` in Codex and trust the updated hooks. Codex trusts hooks by content hash and silently skips changed ones; `verify` cannot see trust state. Optimax's own hooks (`SessionStart`, the `PreToolUse` dispatch guard, the `UserPromptSubmit` review prompt check and `Stop`) need re-trust at the Codex startup "Hooks need review" prompt after every Optimax upgrade; see [Upgrading](#upgrading).
- Opt-outs and project files: To withdraw a stored opt-in with `--opt-out`, run `wire --opt-out NAME --yes` or `repair --opt-out NAME --yes`. This is withdrawal-only: it updates `consent.json` without running wiring or undoing previous configuration changes. No `--tools` list is needed. Use `--dry-run` to preview without recording the withdrawal. The `project_files` opt-in is recorded for one git repository root (pass `--project DIR`); it never reaches another directory, and the home directory and a directory without `.git` are refused with an error, and a fresh opt-in there is not kept.
- Hosts: `--platform claude|codex|both`. By default Claude is selected when either `~/.claude` or `~/.claude.json` exists; Codex is selected when `~/.codex` exists. `CLAUDE_CONFIG_DIR` overrides the Claude directory and places the global config at `.claude.json` inside `CLAUDE_CONFIG_DIR`; `CODEX_HOME` overrides the Codex directory. Use an explicit `--platform` to isolate changes to one host. Start a new Claude Code or Codex session after wiring.
- Host writes are skipped when `CI=true` or `OPTIMAX_STACK_SKIP_HOST=1`. Every edit is backed up under `~/.optimax/stack/backups/` and re-validated; a failed validation restores the backup.
- `doctor` runs `verify` and prints the repair plan without changing anything; `repair --tools all --yes` re-proposes and records wire consent and install consent for a missing tool, then re-converges and re-verifies. Without `--yes`, repair refuses when there is no interactive approval. Neither `repair`, `update` nor `wire` ever re-wires a retired tool, even if old consent says granted.
- Live-verified host details: Optimax edits `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`, where `wire` also sets lean-ctx's `rules_injection = "off"` and `setup.auto_inject_rules = false`, because that block routes agents to `ctx_shell` and `ctx_search` instead of this stack's tools. `stack.py update` snapshots those files, restores them byte for byte after `lean-ctx update`, and re-wires under your stored consent. Duplicate keys such as `lean-ctx-standalone` are folded into the canonical `leanctx` entry. A prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is read once for migration and never written.
- agentmemory's own `connect` entry (`npx -y @agentmemory/mcp`) is accepted as native on Claude Code and Codex, and when its server log shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, the failed health check says to allow api.workers.iii.dev or to set `AGENTMEMORY_WORKER_BIN_DIR` to a directory with executable `state` and `http` workers.
- Manifest location and migration: Optimax's manifest is `optimax-context-stack/v1` at `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`), and it records the three active tools: Graphify, agentmemory and LeanCTX. An Optimax 0.5 to 0.7.2 manifest (`five-tool-stack/v1`, at `$FIVE_TOOL_STACK_HOME/manifest.json`, else `$XDG_STATE_HOME/five-tool-stack/`, else `~/.local/state/five-tool-stack/`) is read once and carried over by `stack.py migrate`, or by the next `install`, `update`, `wire` or `retire`. The old file is never changed or deleted. `status`, `plan` and `verify` report the migration as pending and write nothing. Optimax keeps its consent under `~/.optimax/stack/` (override `OPTIMAX_STACK_HOME`).

## Turn it on by default

A standing default is never set by installation or implicit loading. You set it, and each new session then applies it through the same explicit `on` path (instruction audit, recommendation, disclosed source):

```text
/optimax:optimax on --scope project   # this project only; writes .git/optimax/activation.local.json (or .optimax/activation.local.json, gitignored, outside git)
/optimax:optimax on --scope user      # every project; writes ~/.optimax/activation.json
/optimax:optimax off --scope project  # opt out here, overriding a user default
/optimax:optimax off --scope user     # opt out everywhere
```

In Codex use `$optimax on --scope project` and so on. Set `OPTIMAX_AUTOACTIVATE=0` as a kill switch that stops every default applying without deleting it. To remove a saved default, run `python3 -I -B skills/optimax/scripts/activation.py clear-default --root <project> --scope project|user`; `activation.py resolve --root <project>` shows what applies. Precedence: explicit session `on`/`off`, kill switch, project preference, `OPTIMAX_DEFAULT`, user preference, then off. A committed `.optimax/team.json` never turns Optimax on: `"suggest":"on"` only suggests `on --scope project`, and `"sync":"on"` only enables ledger git sync in sessions that are already on (see below). A default saved under an older activation policy must be reconfirmed. A project preference is bound to its checkout (and, in a git project, stored inside `.git/`, which git never transmits) and must be owned by you, so one copied from another checkout or moved with the project is ignored with a startup notice, and an invalid project preference blocks the lower layers rather than falling through; replace it with `on|off --scope project` or remove it with `clear-default`. `off` in a session ends only that session unless you pass `--scope`.

The Optimax plugin ships four hooks in `hooks/hooks.json`, and none of them can enable a session. The `SessionStart` hook tells the model a default applies and, on resume or compaction, reminds the model to re-apply the enabled-session execution contract when a default is on or this project has a `model-perf/` ledger directory. When resolving identity, the hook may search candidate ledger bytes for the session ID. It does not replay or modify the ledger or follow symbolic links. A status-only hint on startup or clear does not resolve identity or read ledger contents. It writes nothing. The `PreToolUse` dispatch guard checks each helper dispatch (Claude Code `Agent` or `Task`, Codex `spawn_agent`) in a session that is on. It checks follow-ups (`SendMessage`, `followup_task`, `send_message`) from root senders only; nested senders are not checked. Denial requires a matchable Claude recipient or an unambiguous assessed Codex run token. Do not give finished helpers new work; use a new prepared dispatch. On Claude Code it denies a dispatch unless the brief has a line that is exactly `optimax-run: <run_id>` from `prepare`, or an explicit `unscored` category. Codex encrypts the brief for hooks, so on Codex the guard reads the task name: name the helper `ox_<12hex>[_<label>]`, where `ox_<12hex>` is the `task_name_marker` from `prepare`. On Claude Code, the `research` and `native` escapes are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). The `Stop` hook blocks a stop once while this session has prepared runs that are neither assessed nor abandoned. The `UserPromptSubmit` hook checks a prompt that carries the review marker (`optimax-run: unscored (review)`, or the Codex task name `ox_unscored_review`) and checks its `optimax-stack:` line under the [manifest rules](skills/optimax/references/calculator.md#the-dispatch-guard). This applies to a Codex root prompt; Codex does not fire `UserPromptSubmit` for a child's task, so a Codex review child has no stack-line check. Confirmed live on Codex CLI 0.173.0: the hook fires and its block stops the turn, and the interactive Codex TUI shows `Blocked by hook` with the reason, but `codex exec` (also with `--json`) shows the reason nowhere, so check the stack line before you start a headless Codex review run. A Codex review subagent is recognised from its own log (its `agent_path`), and an agentmemory deny is honoured. The guard and the `Stop` hook write nothing and allow anything they cannot judge. Set `OPTIMAX_GUARD=0` to turn off all guard checks. `OPTIMAX_AUTOACTIVATE=0` stops auto-activation, scored dispatch and follow-up checks, Stop blocks, and ledger sync; the review checks stay on. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does. Codex requires trusting all four hooks after installing and after every upgrade (see [Upgrading](#upgrading)). See [platforms](skills/optimax/references/platforms.md) for a user-added `AGENTS.md` fallback (it activates only if `status` shows session_state unset).

## Cloud and Claude Projects

In cloud sessions `~` is ephemeral, so `~/.optimax/activation.json` does not persist. Set `OPTIMAX_DEFAULT=on` and `OPTIMAX_USER=<your stable id>` in the cloud environment's variables (a cloud container usually has no `gh` or `glab` login to detect, and no saved project id survives it), or point `OPTIMAX_PREFS_PATH` at a persistent project folder such as `/mnt/project-files/.optimax/activation.json`. The ledger under `model-perf/` is lost with each container unless it reaches git. To keep it, commit `.optimax/team.json` with `{"schema":1,"sync":"on"}` (add `"suggest":"on"` if you like) to the repository instead of setting `OPTIMAX_SYNC=1`, which no longer enables sync on its own since 0.6.0. The Orchestrator then commits the ledger to the thread's branch after each assessment and pushes it before its final reply, and the ledger reaches the default branch through the normal pull request, so the next thread's clone continues learning. The file must be committed unchanged in `HEAD` and must not be a symbolic link. It applies to everyone who runs Optimax in that repository, and a synced ledger publishes its user id, session ids, model ids and scores in git history, so agree on it with the repository's contributors first; anyone can opt out with `OPTIMAX_SYNC=0`. `on --scope ... --sync` is refused, and consent files that 0.4.0 or 0.5.0 saved with it are ignored. Without the team setting, learning windows restart in each thread. See [ledger git sync](skills/optimax/references/calculator.md#ledger-git-sync). Whether account-synced plugin hooks fire in cloud sessions is unverified; keep a project note telling each thread to run `/optimax:optimax on` as a fallback.

On Windows, use an available Python 3 interpreter for the controller. Controllers for the same project must share the same resolved user profile and be able to write its `~/.optimax/locks` cache. Network filesystems remain unsupported. Windows compatibility has portable regression coverage on POSIX; native Windows installation and execution remain untested.
