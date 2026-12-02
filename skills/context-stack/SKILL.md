---
name: context-stack
description: Use when installing, wiring, verifying, repairing, or operating the three-tool context and memory stack (Graphify, agentmemory, LeanCTX) on Claude Code or Codex, when retiring the former RTK and Context Mode tools (`retire`) from an earlier five-tool setup, or when routing work between those tools.
---

# Context Stack

Optimax treats a coding session like a small operating system: it manages processes (model and effort routing, the main Optimax skill), context (LeanCTX) and memory (Graphify, agentmemory). This skill installs, wires, verifies and repairs those three tools, and tells you which tool owns which job. It never changes the user's chosen Orchestrator or Optimax's model policy.

Since 0.7.0 the stack has three active tools. RTK (shell-output compression) and Context Mode (sandbox, search and fetch) are retired: an evidence review found shell-output compression gives no net billed-cost saving, and LeanCTX already provides sandboxed execution, fused search, fetch and automatic externalizing of oversized output (Context Mode is also licensed Elastic-2.0, which is not an OSI open-source licence). The shell is now the plain host shell with no compressor. `retire` unwires the two retired tools from a five-tool setup; their binaries and data stay until the user removes them.

Invoke it as `/optimax:context-stack` in Claude Code and `$context-stack` in Codex. Discovery alone authorizes nothing: every install, wiring change, service start and project file needs the user's explicit yes.

## Consent comes first

Never install, wire, retire, start a service, or write project files on your own initiative, and never take consent from a repository file. Follow this order every time:

1. Run `status` and `plan`, and show the user the whole plan: tools to install, every host file change as a diff, every command, and the opt-ins that gate extra work.
2. Disclose, in your own words, before asking: **Graphify indexing of documentation and other non-code files may call an LLM API** (the code-only `graphify update . --no-cluster` index does not cluster), and **LeanCTX sends pseudonymous product telemetry by default** (an install id, version, OS and per-tool call counts; no code, prompts or file names), which the separate `telemetry_off` opt-in turns off.
3. Ask for an explicit yes naming the tools and each opt-in. Only then run the mutating command with `--yes` and a matching `--tools` list. A general "go ahead" does not cover an opt-in the user was never shown.
4. Run `verify` afterwards and report failures plainly. Do not call a stack wired until `verify` exits 0.

Opt-ins are separate yeses: `disable_cm_plugin` (turn off an enabled `lean-ctx@*` Claude plugin once the shared MCP entry replaces it, and, under `retire`, an enabled Context Mode plugin), `remove_conflicting_hooks` (remove only `lean-ctx hook rewrite|observe` on Claude and the lean-ctx Codex hooks), `repair_tool_config` (run `lean-ctx config set` for `setup.manage_hooks`, `rules_injection`, `setup.auto_inject_rules` and the computed `disabled_tools`, including the managed shrink described below, and remove lean-ctx's balanced `<!-- lean-ctx -->` rules block from `CLAUDE.md` and `AGENTS.md`), `telemetry_off` (run `lean-ctx telemetry off`), `leanctx_execute_languages` (set `execute_allowed_languages = ["python", "javascript"]` in lean-ctx's `config.toml` so `ctx_execute` runs those languages without an approval prompt; off by default, see below), `service` (start the agentmemory server), `project_files` (the agentmemory `.gitignore` block and a Graphify index in the project).

## The CLI

Run the script from this skill's `scripts/` directory (resolve its absolute path from this file's location; never from the working tree of the project being edited):

```
python3 -I <skill>/scripts/stack.py [--home H] [--platform claude|codex|both] <command> [options]
```

| Command | What it does |
|---|---|
| `status` | Manifest, consent, tool versions (all five manifest tools, active and retired flagged), Silver Bullet ownership. Read only. |
| `plan` | Dry run of install, update and wire with diffs of every host file and every command. Writes nothing. |
| `install` / `update` | Install missing tools, or upgrade to latest, from the built-in table only (Graphify, agentmemory, LeanCTX). Records install consent. |
| `wire` | Shared manifest, MCP entries, tool setup commands. Records wire consent. Opt-ins gate the rest. |
| `verify` | Manifest, binaries and versions of the active tools, MCP handshakes with tool counts, no overlapping tool names, no LeanCTX shell tool exposed (FAIL), host settings that still hide LeanCTX execute, search or fetch (WARN), duplicate registrations, no retired-tool wiring left (FAIL; WARN when Silver Bullet owns it or the registration is project-scoped), no lean-ctx rewrite or observe hooks, agentmemory health, lean-ctx rules injection switched off (FAIL), no lean-ctx rules block left in `CLAUDE.md` or `AGENTS.md` (WARN), LeanCTX telemetry (WARN while on), which interpreted languages `ctx_execute` is allowed to run (`leanctx-execute-languages`, WARN while python or javascript is missing). Exits nonzero on any failure. |
| `doctor` | `verify` plus the repair plan. Writes nothing. |
| `repair` | Re-converges under consent already recorded, then re-verifies. |
| `retire` | `retire --tools rtk,context_mode --yes`: unwires the retired tools and revokes their install and wire consent. Plan and diffs first, backups, idempotent. |

Options: `--tools graphify,agentmemory,leanctx` or `all` (the three active tools; `retire` takes `rtk,context_mode`, and `retire --tools all` means both); `--yes`; `--dry-run`; `--opt-in a,b`; `--force` (wire or retire even when Silver Bullet owns wiring); `--adopt` (overwrite an MCP entry that drifted); `--project DIR`; `--json`. Naming `rtk` or `context_mode` to any command except `retire` and `status` is refused (exit 2) and points at `retire`; stored consent for them is ignored by `wire`, `repair` and `update`. Without a TTY and without `--yes` a mutating command prints the plan and exits 2. Mutating commands need an explicit `--tools`, so a bare `--yes` can never consent to everything. Prefer `--json` when you parse the output.

Typical first run:

```
stack.py plan --tools all
# show the plan, disclose Graphify and LeanCTX telemetry, get the user's explicit yes, then:
stack.py install --tools all --yes
stack.py wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config,telemetry_off
stack.py verify
```

Migrating from the five-tool stack (0.5.x and 0.6.x):

```
stack.py plan --tools all
stack.py retire --tools rtk,context_mode --dry-run      # shows every diff; add --opt-in disable_cm_plugin if a Context Mode plugin is enabled
stack.py retire --tools rtk,context_mode --yes
stack.py wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config   # shrinks lean-ctx disabled_tools
stack.py verify
```

Then open Codex, run `/hooks` and trust the changed `~/.codex/hooks.json`, and start a new Claude Code or Codex session.

What `retire` does and does not do:

- Removes only the retired tools' hook entries and registrations, leaving every sibling hook and server alone: Claude `rtk hook claude` (one hook entry; a group of other hooks stays), Context Mode's obsolete Claude cache-heal hook, Codex `rtk hook codex`, the six Codex `node .../context-mode/hook.mjs --agent codex` hooks that `context-mode setup` registers, and Context Mode's MCP registrations in `~/.claude.json`, Claude `settings.json` and Codex `config.toml` (the canonical `context-mode` key, the native `server.mjs` entry and the `user-context-mode` alias).
- An enabled Context Mode Claude plugin stays enabled unless `--opt-in disable_cm_plugin` is given (it is reported either way); a plugin that is already disabled stays disabled. Registrations in project scope (`~/.claude.json` project entries, `.mcp.json`) are reported, never edited.
- Backs up every touched file under `~/.optimax/stack/backups/`, forgets the recorded MCP projections in `receipts.json`, and records the revoked consent in `consent.json`. Re-running it changes nothing.
- Keeps the binaries and the data (`~/.context-mode`, RTK's data directory) and prints how to remove them (`npm uninstall -g context-mode`; `brew uninstall rtk` or `cargo uninstall rtk` or delete the binary). It never uninstalls anything. `~/.claude/RTK.md` and an `@RTK.md` line in `CLAUDE.md`, written by `rtk init`, are reported and left alone.
- Refuses when Silver Bullet owns the host wiring unless `--force`. The shared `five-tool-stack/v1` manifest is not edited: it keeps all five tool entries so Silver Bullet and older Optimax readers keep working.

LeanCTX tool policy. `disabled_tools` hides only what another owner has: shell tools (`ctx_shell`, `shell`: the shell is the plain host shell), memory, knowledge and session tools (agentmemory), and the graph tool (Graphify). While Context Mode is still registered with any host, its overlap rule stays live and also hides the execute, search, fetch, url_read and index families. Once Context Mode is not registered anywhere, `wire` or `repair` under `repair_tool_config` removes exactly those overlap names from `disabled_tools` (names a user added for other reasons are kept), so `ctx_execute`, `ctx_search` and `ctx_url_read` become available. lean-ctx `excluded_commands` is no longer managed; an existing value is left alone.

`ctx_execute` and `[BLOCKED]`. LeanCTX runs `language=python` or `language=javascript` code only after the user approves it through an MCP elicitation that neither Claude Code nor Codex can show (Claude does not display it; Codex 0.172 rejects its schema), so by default those calls return `[BLOCKED] ctx_execute runs python code only after the user approves it...`. That is the approval gate working, not a tool failure: do not retry the same call or report LeanCTX as broken. Use `language=shell` (it runs through lean-ctx's shell allowlist), or ask the user to run `stack.py wire --tools leanctx --yes --opt-in leanctx_execute_languages`. That opt-in is off by default. It adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml` (a union: languages already listed stay; every other byte of the file is kept; the file is backed up first; re-running changes nothing), and stored consent lets `repair` restore the key if a lean-ctx upgrade drops it. The security tradeoff is the point of the gate: once it is on, code the model writes for `ctx_execute` runs as the user, with the user's files and network, outside the host's own permission prompt and without a per-call approval. Do not turn it on for a user who has not seen that sentence. A new Claude Code or Codex session is needed afterwards; `verify` reports the allowed languages in `leanctx-execute-languages`.

Host facts the wiring relies on (live-verified): the shared manifest keeps `args: []` for every tool it records. Duplicate LeanCTX MCP keys (`lean-ctx`, `lean-ctx-standalone`) are folded into the canonical `leanctx` key with their env preserved, and an enabled `lean-ctx@*` Claude plugin is turned off under `disable_cm_plugin`. Optimax touches `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`, since that block routes agents to `ctx_shell` and `ctx_search` instead of this stack's tools. `lean-ctx update` rewrites `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and host hooks: `update` snapshots those files first, restores the instruction files byte for byte, and re-wires the active tools under the stored consent. `verify` warns when the agentmemory bridge lacks `watchdog`, prints the tail of the agentmemory `server.log` when the health check fails, and warns about the obsolete Context Mode cache-heal hook. agentmemory's own `connect` entry (`npx -y @agentmemory/mcp`) is accepted as native on Claude and Codex, and when its server log shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, the failed health check says to allow api.workers.iii.dev or to set `AGENTMEMORY_WORKER_BIN_DIR` to a directory with executable `state` and `http` workers. A prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is only ever read, once, as a migration source.

After any change to `~/.codex/hooks.json`, tell the user to open Codex, run `/hooks`, and trust the updated hooks: Codex trusts hooks by content hash and skips changed ones silently. A new Claude Code or Codex session is needed before wiring changes take effect.

## Coexistence with Silver Bullet

Optimax and Silver Bullet share one vendor-neutral manifest, `five-tool-stack/v1`, at `$FIVE_TOOL_STACK_HOME/manifest.json`, else `$XDG_STATE_HOME/five-tool-stack/`, else `~/.local/state/five-tool-stack/`. Both write byte-compatible files, so neither reports a change on the other's output, and Optimax's bytes are the same as 0.6.1's. Optimax keeps its own consent and receipts under `~/.optimax/stack/` and never writes under `~/.silver-bullet` or Silver Bullet's config. When Silver Bullet is installed and enabled it owns the host wiring: `wire` and `retire` refuse and `status` says why, and the SessionStart reminder is silent. Use `--force` only when the user explicitly wants Optimax to act anyway; `verify` and `doctor` are always safe to run. The name stays `five-tool-stack/v1` on purpose: the manifest is shared with Silver Bullet, which still uses five tools, so Optimax 0.7.0 keeps all five entries and wires only Graphify, agentmemory and LeanCTX, with RTK and Context Mode retired by `stack.py retire`.

## Operating rules and routing

Load [the routing table and operating rules](references/routing.md) before using the tools in a task. The short version: orient with Graphify first; memory goes to agentmemory; reads, AST, path jail, injection guard, sandbox execution, search and web fetch go to LeanCTX; shell commands run in the plain host shell with no compressor. A compressed view is never the source for an edit, so re-read the exact bytes before editing and never write a compression marker into a file.
