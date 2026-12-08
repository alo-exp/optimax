# The CLI: commands and options

## The CLI

Run the script from this skill's `scripts/` directory (resolve its absolute path from this file's location; never from the working tree of the project being edited):

```
python3 -I <skill>/scripts/stack.py [--home H] [--platform claude|codex|both] <command> [options]
```

Python 3.9 or newer runs everything that needs no TOML (Claude Code wiring, `status`, `plan`, `verify`, `doctor`, `migrate`, `retire` of RTK). Writing Codex `config.toml`, reading or editing lean-ctx's `config.toml` (`repair_tool_config`, `leanctx_execute_languages`) and removing Context Mode from Codex need Python 3.11 or newer (`tomllib`). On an older Python those commands refuse before recording consent or changing anything, print one message, and give the exact command to re-run under `python3.13`, `python3.12` or `python3.11` found on `PATH` (the same arguments, with `-I`); the `--json` body carries it as `rerun`. `verify` reports a `config.toml` it cannot read as WARN (unknown), never PASS.

| Command | What it does |
|---|---|
| `status` | Manifest source (`current`, `legacy` or `none`) with `migration_pending`, consent, and tool versions of the three active tools (any retired entry flagged). Read only. |
| `plan` | Dry run of install, update and wire with diffs of every host file and every command. Writes nothing. |
| `install` / `update` | Install missing tools, or upgrade to latest, from the built-in table only (Graphify, agentmemory, LeanCTX). Records install consent. |
| `wire` | Shared manifest, MCP entries, tool setup commands. Records wire consent. Opt-ins gate the rest. `--surface cli` wires the CLI-first surface instead of MCP entries (see below). |
| `verify` | Manifest, binaries and versions of the active tools, MCP handshakes with tool counts, no overlapping tool names, no LeanCTX shell tool exposed (FAIL), host settings that still hide LeanCTX execute, search or fetch (WARN), duplicate registrations, no retired-tool wiring left (FAIL; WARN when the registration is project-scoped), no lean-ctx rewrite or observe hooks, agentmemory health, lean-ctx rules injection switched off (FAIL), no lean-ctx rules block left in `CLAUDE.md` or `AGENTS.md` (WARN), LeanCTX telemetry (WARN while on), which interpreted languages `ctx_execute` is allowed to run (`leanctx-execute-languages`, WARN while python or javascript is missing). Under the cli surface `verify` checks that each tool's own CLI resolves (`cli:<tool>`) and runs no MCP handshake; it warns about Optimax MCP entries that are still registered. It always reports the surface. Exits nonzero on any failure. |
| `ensure` | `ensure [--tools a,b] [--background] [--json]`: installs the missing tools from the pinned table, but only with recorded auto-install consent or `OPTIMAX_STACK_AUTO_INSTALL=1`. Every runtime outcome exits 0 with a one-line summary (`no_consent`, `nothing_to_do`, `installed`, `blocked`, ...); bad arguments are a usage error (exit 2). `--background` can start a detached run covering every consented tool. Without effective consent, `--background` reports `no_consent`; with consent, if no consented tool is missing or all are backed off, it reports `nothing_to_spawn`. |
| `recall` | `recall <query> [--limit N] [--json]`: searches agentmemory over loopback only (127.0.0.1, localhost or ::1) and prints the hits, or one `unavailable` line with the reason. Every runtime outcome exits 0; bad arguments are a usage error (exit 2). |
| `doctor` | `verify` plus the repair plan. Writes nothing. |
| `migrate` | Writes the Optimax manifest (`$OPTIMAX_STACK_HOME/manifest.json`) from an Optimax 0.5 to 0.7.2 manifest. `--dry-run` shows the result first. Idempotent; reports `changed`. The old file is never changed or deleted. |
| `repair` | Re-converges under consent already recorded, then re-verifies. |
| `retire` | `retire --tools rtk,context_mode --yes`: unwires the retired tools and revokes their install and wire consent. Plan and diffs first, backups, idempotent. |

Options: `--tools graphify,agentmemory,leanctx` or `all` (the three active tools; `retire` takes `rtk,context_mode`, and `retire --tools all` means both); `--yes`; `--dry-run`; `--opt-in a,b`; `--force` (accepted and does nothing; it will be removed in a later release); `--adopt` (overwrite an MCP entry that drifted); `--project DIR`; `--opt-out a,b` (`wire` and `repair`: withdraw stored opt-ins); `--surface cli|mcp` and `--remove-mcp` (`wire` only, below); `--json`. An empty `--tools` is a usage error (exit 2), never "all". Naming `rtk` or `context_mode` to any command except `retire` and `status` (including `migrate`) is refused (exit 2) and points at `retire`; stored consent for them is ignored by `wire`, `repair` and `update`. Without a TTY and without `--yes` a mutating command prints the plan and exits 2. Mutating commands need an explicit `--tools`, so a bare `--yes` can never consent to everything. `wire --dry-run` and `repair --dry-run` report drift and exit 1 when the real run would fail, since a drifted entry stays unchanged unless `--adopt` overwrites it. Prefer `--json` when you parse the output.
