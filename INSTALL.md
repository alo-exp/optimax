# Install Optimax

Use the unified Ālo Labs marketplace for a plugin installation. Optimax v0.2.0 is a [published prerelease](https://github.com/alo-exp/optimax/releases/tag/v0.2.0) from source commit `4a39c1e`. The commands below resolve the published catalog; inspect the installed version to establish which revision your host loaded. Catalog publication and host installation are separate gates; see the [verification report](docs/VERIFICATION.md) for tested support.

## Codex plugin

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

After installing, open `/hooks` in Codex and trust both Optimax hooks: the `SessionStart` hook and the `PreToolUse` dispatch guard. Codex trusts plugin hooks by content hash and silently skips untrusted ones, so without this step the standing-default context never loads and helper dispatches are not checked. Optimax 0.3.1 and later ship no root `plugin.json`, which would otherwise make Codex ignore the hook. Every later upgrade resets that trust, even when the hook is unchanged; see [Upgrading](#upgrading). The released v0.4.0 package was live-tested in Codex CLI 0.172.0.

Then invoke `$optimax on`, `$optimax status`, or `$optimax off` in the Codex conversation. This source checkout's plugin archive also bundles Review Ladder at `skills/review-ladder/`; after host discovery, invoke `$review-ladder` with a bounded review scope. The v0.2.0 archive is published, and isolated Claude discovery listed both bundled skills. Full review-ladder execution remains a separate acceptance case.

## Claude Code plugin

Run these commands in Claude Code:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
/optimax:optimax status
/optimax:optimax on
```

Use `/optimax:optimax off` to disable the policy. Claude Code `2.1.283` passed isolated v0.2.0 discovery, controls/resume and direct Advisor/Executor TDD acceptance on 15 November 2026. That run loaded the exact release archive with session-only `--plugin-dir`; it does not establish persistent main-profile installation through these marketplace commands. See the [Claude acceptance record and historical runbook](docs/CLAUDE-ACCEPTANCE.md) for requested versus observed settings and incomplete Ultracode/other cases.

After the host discovers the bundled review skill, invoke `/optimax:review-ladder` with a bounded review scope. Any shorter alias depends on the host. The plugin archive contains both Optimax and Review Ladder; adding source files or rebuilding an archive does not register the new skill in an existing session.

Installation does not enable the session policy; a default you set explicitly does (below). Establish your actual stable user ID and canonical project root on first use; private learning stays under that project's `model-perf/` directory. Skill off does not uninstall the plugin or change native mode settings. A sandbox that cannot write your host configuration or skill directory cannot complete a global installation; run the appropriate command in an authorized host session.

## Upgrading

After any Optimax upgrade on Codex, open Codex, run `/hooks`, and trust both Optimax hooks. The `SessionStart` hook is under the key `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`. The dispatch guard is under `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`. Both keys are verified in Codex. If the plugin came from another marketplace, the keys are `optimax@<marketplace>:hooks/hooks.json:session_start:0:0` and `optimax@<marketplace>:hooks/hooks.json:pre_tool_use:0:0`. Then start a new session.

Codex keys plugin hook trust to the plugin version as well as the hook's content, so an upgrade resets trust even when `hooks/hooks.json` is byte-identical to the previous release. The hooks then show as `modified` and Codex does not run them. Editing any file in the plugin does the same: both Optimax hooks show as modified, and Codex silently stops running them in open sessions. Re-trust them in `/hooks` and restart Codex. An untrusted hook means no dispatch guard.

The failure is silent. Optimax does not auto-activate, a standing default you set does not apply, the dispatch guard does not check helper dispatches, and `codex exec` prints no warning. If a Codex session that should be on shows no Optimax context, check `/hooks` first.

Claude Code needs no re-trust after an upgrade. `stack.py verify` cannot read Codex trust state; its Codex note names the same key.

## Context and memory: the three-tool stack

The plugin bundles the `context-stack` skill. It installs and wires Graphify, agentmemory and LeanCTX on Claude Code and Codex, and verifies the result. It runs only on your explicit yes; installing the plugin changes nothing on its own. In Claude Code invoke `/optimax:context-stack`; in Codex invoke `$context-stack`. The CLI is `skills/context-stack/scripts/stack.py` inside the installed plugin (Python 3.9 or newer; reading Codex and lean-ctx TOML needs Python 3.11 or newer). RTK and Context Mode, part of the stack before 0.7.0, are retired: see the upgrade steps below.

```sh
S=<plugin dir>/skills/context-stack/scripts/stack.py
python3 -I "$S" status
python3 -I "$S" plan --tools all
python3 -I "$S" install --tools all --yes
python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
python3 -I "$S" verify
```

- Review the `plan` output first: it lists every tool install command, every host file change as a diff, and which opt-ins gate extra work. Without a TTY, `install`, `update`, `wire`, `repair` and `retire` refuse to run without `--yes` and print the plan (exit 2). Mutating commands need an explicit `--tools`; `all` means Graphify, agentmemory and LeanCTX.
- Prerequisites: `uv` or `pipx` (Graphify), Node 20 or newer with `npm` (agentmemory), Homebrew or `cargo` (LeanCTX). Graphify indexing of documentation may call an LLM API; the project index is code-only (`graphify update . --no-cluster`). LeanCTX sends pseudonymous product telemetry by default; `verify` warns while it is on, and `--opt-in telemetry_off` runs `lean-ctx telemetry off`.
- Upgrading from the five-tool stack (Optimax 0.5.x and 0.6.x wired RTK and Context Mode): run `plan --tools all`, then `retire --tools rtk,context_mode --dry-run` to see every diff, then `retire --tools rtk,context_mode --yes` (add `--opt-in disable_cm_plugin` if a Context Mode Claude plugin is enabled), then `wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config`, then `verify`. `retire` removes only the RTK and Context Mode hook entries and MCP registrations (every other hook and server stays), backs each file up, revokes their consent and keeps their binaries and data; it prints how to uninstall them. The `wire` step lets LeanCTX serve execution, search and fetch again by removing the overlap names the old policy had hidden from `disabled_tools`. Open Codex, run `/hooks` and trust the changed hooks, then start a new session.
- `ctx_execute` and `[BLOCKED]`: LeanCTX runs `python` and `javascript` code only after an approval that neither Claude Code nor Codex can show, so `ctx_execute` returns `[BLOCKED] ctx_execute runs python code only after the user approves it...` until the language is allowed. That is the approval gate, not a failure. `language=shell` works without it. To allow the interpreters, opt in once: `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages`. It adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml` (existing entries are kept, every other byte is unchanged, the file is backed up under `~/.optimax/stack/backups/`, and re-running is a no-op). It is off by default because of the tradeoff: afterwards, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt and without a per-call approval. Start a new session afterwards; `verify` shows the allowed languages as `leanctx-execute-languages`.
- Codex: after `wire` or `retire` changes `~/.codex/hooks.json` (`wire` removes lean-ctx Codex hooks; `retire` removes `rtk hook codex` and Context Mode's six hooks), open `/hooks` in Codex and trust the updated hooks. Codex trusts hooks by content hash and silently skips changed ones; `verify` cannot see trust state. Optimax's own hooks (`SessionStart` and the dispatch guard) need re-trust after every Optimax upgrade; see [Upgrading](#upgrading).
- Hosts: `--platform claude|codex|both`. By default every host whose config directory exists (`~/.claude`, `~/.codex`) is used. Start a new Claude Code or Codex session after wiring.
- Host writes are skipped when `CI=true` or `OPTIMAX_STACK_SKIP_HOST=1`. Every edit is backed up under `~/.optimax/stack/backups/` and re-validated; a failed validation restores the backup.
- `doctor` runs `verify` and prints the repair plan without changing anything; `repair --tools all --yes` re-converges under the consent already recorded and re-verifies. Neither `repair`, `update` nor `wire` ever re-wires a retired tool, even if old consent says granted.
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

The Optimax plugin ships two read-only hooks in `hooks/hooks.json`. The `SessionStart` hook tells the model a default applies and, on resume or compaction, reminds the model to re-apply the enabled-session execution contract when a default is on or this project has a `model-perf/` ledger directory (existence check only). It cannot enable anything itself, enforces nothing, and writes nothing. The `PreToolUse` dispatch guard checks each helper dispatch (Claude Code `Agent` or `Task`, Codex `spawn_agent`) in a session that is on. On Claude Code it denies the dispatch unless the brief has an `optimax-run:` marker from `prepare`, or an explicit `unscored` category. Codex encrypts the brief for hooks, so on Codex the guard reads the task name instead: name the helper with the `task_name_marker` from `prepare` (`ox_` plus the first 12 hex characters of the run ID). On Claude Code, the `research` and `native` escapes are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). It writes nothing, allows any dispatch it cannot judge, and stays off with `OPTIMAX_GUARD=0` or the kill switch `OPTIMAX_AUTOACTIVATE=0`. Codex requires trusting both plugin hooks via `/hooks` after installing and after every upgrade (see [Upgrading](#upgrading)), and the 0.3.1 package is not yet live-verified in Codex; see [platforms](skills/optimax/references/platforms.md) for a user-added `AGENTS.md` fallback (it activates only if `status` shows session_state unset).

## Cloud and Claude Projects

In cloud sessions `~` is ephemeral, so `~/.optimax/activation.json` does not persist. Set `OPTIMAX_DEFAULT=on` and `OPTIMAX_USER=<your stable id>` in the cloud environment's variables, or point `OPTIMAX_PREFS_PATH` at a persistent project folder such as `/mnt/project-files/.optimax/activation.json`. The ledger under `model-perf/` is lost with each container unless it reaches git. To keep it, commit `.optimax/team.json` with `{"schema":1,"sync":"on"}` (add `"suggest":"on"` if you like) to the repository instead of setting `OPTIMAX_SYNC=1`, which no longer enables sync on its own since 0.6.0. The Orchestrator then commits the ledger to the thread's branch after each assessment and pushes it before its final reply, and the ledger reaches the default branch through the normal pull request, so the next thread's clone continues learning. The file must be committed unchanged in `HEAD` and must not be a symbolic link. It applies to everyone who runs Optimax in that repository, and a synced ledger publishes its user id, session ids, model ids and scores in git history, so agree on it with the repository's contributors first; anyone can opt out with `OPTIMAX_SYNC=0`. `on --scope ... --sync` is refused, and consent files that 0.4.0 or 0.5.0 saved with it are ignored. Without the team setting, learning windows restart in each thread. See [ledger git sync](skills/optimax/references/calculator.md#ledger-git-sync). Whether account-synced plugin hooks fire in cloud sessions is unverified; keep a project note telling each thread to run `/optimax:optimax on` as a fallback.

On Windows, use an available Python 3 interpreter for the controller. Controllers for the same project must share the same resolved user profile and be able to write its `~/.optimax/locks` cache. Network filesystems remain unsupported. Windows compatibility has portable regression coverage on POSIX; native Windows installation and execution remain untested.
