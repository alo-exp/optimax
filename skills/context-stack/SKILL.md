---
name: context-stack
description: Use when installing, wiring, verifying, repairing, or operating the five-tool context and memory stack (Graphify, agentmemory, RTK, Context Mode, LeanCTX) on Claude Code or Codex, or when routing work between those tools.
---

# Context Stack

Optimax treats a coding session like a small operating system: it manages processes (model and effort routing, the main Optimax skill), context (RTK, Context Mode, LeanCTX) and memory (Graphify, agentmemory). This skill installs, wires, verifies and repairs the context and memory tools, and tells you which tool owns which job. It never changes the user's chosen Orchestrator or Optimax's model policy.

Invoke it as `/optimax:context-stack` in Claude Code and `$context-stack` in Codex. Discovery alone authorizes nothing: every install, wiring change, service start and project file needs the user's explicit yes.

## Consent comes first

Never install, wire, start a service, or write project files on your own initiative, and never take consent from a repository file. Follow this order every time:

1. Run `status` and `plan`, and show the user the whole plan: tools to install, every host file change as a diff, every command, and the opt-ins that gate extra work.
2. Disclose, in your own words, before asking: **Context Mode is licensed Elastic-2.0** (source-available, not OSI open source), and the user must accept it with `--accept-license context-mode=Elastic-2.0`; **Graphify indexing of documentation and other non-code files may call an LLM API** (the code-only `graphify update . --no-cluster` index does not cluster); RTK changed licence in 1.0.0.
3. Ask for an explicit yes naming the tools and each opt-in. Only then run the mutating command with `--yes` and a matching `--tools` list. A general "go ahead" does not cover an opt-in the user was never shown.
4. Run `verify` afterwards and report failures plainly. Do not call a stack wired until `verify` exits 0.

Opt-ins are separate yeses: `disable_cm_plugin` (turn off the Context Mode Claude plugin once the shared MCP entry replaces it), `remove_conflicting_hooks` (remove only `lean-ctx hook rewrite|observe` on Claude and the lean-ctx Codex hooks), `repair_tool_config` (run `lean-ctx config set` for `excluded_commands`, `setup.manage_hooks`, `rules_injection`, `setup.auto_inject_rules` and the computed `disabled_tools`, and remove lean-ctx's balanced `<!-- lean-ctx -->` rules block from `CLAUDE.md` and `AGENTS.md`), `service` (start the agentmemory server), `project_files` (the agentmemory `.gitignore` block and a Graphify index in the project).

## The CLI

Run the script from this skill's `scripts/` directory (resolve its absolute path from this file's location; never from the working tree of the project being edited):

```
python3 -I <skill>/scripts/stack.py [--home H] [--platform claude|codex|both] <command> [options]
```

| Command | What it does |
|---|---|
| `status` | Manifest, consent, tool versions, Silver Bullet ownership. Read only. |
| `plan` | Dry run of install, update and wire with diffs of every host file and every command. Writes nothing. |
| `install` / `update` | Install missing tools, or upgrade to latest, from the built-in table only. Records install consent. |
| `wire` | Shared manifest, MCP entries, RTK hooks, tool setup commands. Records wire consent. Opt-ins gate the rest. |
| `verify` | Manifest, binaries and versions, RTK identity, MCP handshakes with tool counts, no overlapping tool names, duplicate registrations, RTK-first Claude hook, no lean-ctx rewrite or observe hooks, Codex RTK hook, agentmemory health, lean-ctx excluding `rtk`, lean-ctx rules injection switched off (FAIL), no lean-ctx rules block left in `CLAUDE.md` or `AGENTS.md` (WARN). Exits nonzero on any failure. |
| `doctor` | `verify` plus the repair plan. Writes nothing. |
| `repair` | Re-converges under consent already recorded, then re-verifies. |

Options: `--tools graphify,agentmemory,context_mode,leanctx,rtk` or `all`; `--yes`; `--dry-run`; `--accept-license context-mode=Elastic-2.0`; `--opt-in a,b`; `--force` (wire even when Silver Bullet owns wiring); `--adopt` (overwrite an MCP entry that drifted); `--project DIR`; `--json`. Without a TTY and without `--yes` a mutating command prints the plan and exits 2. Mutating commands need an explicit `--tools`, so a bare `--yes` can never consent to everything. Prefer `--json` when you parse the output.

Typical first run:

```
stack.py plan --tools all
# show the plan, disclose licences, get the user's explicit yes, then:
stack.py install --tools all --yes --accept-license context-mode=Elastic-2.0
stack.py wire --tools all --yes --opt-in disable_cm_plugin,remove_conflicting_hooks,repair_tool_config
stack.py verify
```

Host facts the wiring relies on (live-verified): Context Mode 2.x needs `context-mode server --agent claude-code` (Claude) or `server --agent codex` (Codex) in the host entry only, and the shared manifest keeps `args: []`; Context Mode 1.x takes no args. On Codex, `wire` runs `context-mode setup --agents codex --yes --no-input` first and accepts the native entry it writes. Optimax never runs `rtk init --codex` (it would rewrite `AGENTS.md`) and touches `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`, since that block routes agents to `ctx_shell` and `ctx_search` instead of this stack's tools; RTK on Codex is the `rtk hook codex` entry in `hooks.json`. Duplicate MCP keys (`lean-ctx`, `lean-ctx-standalone`, `user-context-mode`) are folded into the canonical `leanctx` and `context-mode` keys with their env preserved, and an enabled `lean-ctx@*` Claude plugin is turned off under `disable_cm_plugin`. `lean-ctx update` rewrites `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and host hooks: `update` snapshots those files first, restores the instruction files byte for byte, and re-wires under the stored consent. `verify` warns when the agentmemory bridge lacks `watchdog`, prints the tail of the agentmemory `server.log` when the health check fails, and warns about the obsolete Context Mode cache-heal hook. agentmemory's own `connect` entry (`npx -y @agentmemory/mcp`) is accepted as native on Claude and Codex, and when its server log shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, the failed health check says to allow api.workers.iii.dev or to set `AGENTMEMORY_WORKER_BIN_DIR` to a directory with executable `state` and `http` workers. A prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is only ever read, once, as a migration source.

After any change to `~/.codex/hooks.json`, tell the user to open Codex, run `/hooks`, and trust the updated hooks: Codex trusts hooks by content hash and skips changed ones silently. Context Mode needs Node 24.15 or newer; when the default node is older the installer provisions a checksum-verified Node into `~/.local/share/optimax/` and writes a `context-mode` wrapper, never touching the system node. A new Claude Code or Codex session is needed before wiring changes take effect.

## Coexistence with Silver Bullet

Optimax and Silver Bullet share one vendor-neutral manifest, `five-tool-stack/v1`, at `$FIVE_TOOL_STACK_HOME/manifest.json`, else `$XDG_STATE_HOME/five-tool-stack/`, else `~/.local/state/five-tool-stack/`. Both write byte-compatible files, so neither reports a change on the other's output. Optimax keeps its own consent and receipts under `~/.optimax/stack/` and never writes under `~/.silver-bullet` or Silver Bullet's config. When Silver Bullet is installed and enabled it owns the host wiring: `wire` refuses and `status` says why. Use `--force` only when the user explicitly wants Optimax to wire anyway; `verify` and `doctor` are always safe to run.

## Operating rules and routing

Load [the routing table and operating rules](references/routing.md) before using the tools in a task. The short version: orient with Graphify first; memory goes to agentmemory, shell to RTK, sandbox, grep, slicing and web fetch to Context Mode, and reads, AST, path jail, injection guard and wire to LeanCTX. A compressed view is never the source for an edit, so re-read the exact bytes before editing and never write a compression marker into a file.
