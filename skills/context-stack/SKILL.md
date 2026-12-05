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

Opt-ins are separate yeses: `disable_cm_plugin` (turn off an enabled `lean-ctx@*` Claude plugin once the shared MCP entry replaces it, and, under `retire`, an enabled Context Mode plugin), `remove_conflicting_hooks` (remove only `lean-ctx hook rewrite|observe` on Claude, Context Mode 1.x's obsolete Claude cache-heal hook, and the lean-ctx Codex hooks), `repair_tool_config` (run `lean-ctx config set` for `setup.manage_hooks`, `rules_injection`, `setup.auto_inject_rules` and the computed `disabled_tools`, including the managed shrink described below, and remove lean-ctx's balanced `<!-- lean-ctx -->` rules block from `CLAUDE.md` and `AGENTS.md`), `telemetry_off` (run `lean-ctx telemetry off`), `leanctx_execute_languages` (set `execute_allowed_languages = ["python", "javascript"]` in lean-ctx's `config.toml` so `ctx_execute` runs those languages without an approval prompt; off by default, see below), `service` (start the agentmemory server), `project_files` (the agentmemory `.gitignore` block and a Graphify index in one project: the opt-in is recorded for that git repository root, so it never reaches another directory; the home directory and a directory without `.git` are refused, and a stored opt-in from an older release applies nowhere until it is given again with `--project`).

An opt-in can be withdrawn: `stack.py wire --tools leanctx --yes --opt-out leanctx_execute_languages` (or `repair`) stops it applying to later `wire` and `repair` runs, records the withdrawal in `consent.json`, and changes no file. Use it when you tightened a setting by hand (for example `execute_allowed_languages`) and do not want a later `repair` to restore it.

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

`ensure` trust model. Installs are pinned to exact versions from `stack_pins`, with no integrity hashes; npm lifecycle scripts run and transitive dependencies resolve at install time, so trust rests on the registries and the pinned upstream releases. Consent comes from one of three places: `OPTIMAX_STACK_AUTO_INSTALL=1` in the environment (standing consent, so it skips the pins re-consent); the local preference saved by `python3 -I -B <plugin>/skills/optimax/scripts/performance.py --root <project-root> --session <session> on --user <user> --platform claude|codex --auto-install`, which the SessionStart line turns into that variable; or a recorded consent bound to `pins_hash` (`stack_ensure.py consent --record <source>`), which lapses when the pins change. A recorded consent drives a manual `stack.py ensure` only: the SessionStart install line reads only the environment variable and the `on --auto-install` preference. A project's committed `.claude/settings.json` `env` block could set the variable; Claude Code applies it only in a trusted workspace, and it can install only Optimax's pinned tools. Runs hold `ensure.lock` (a stale lock is retired by an atomic rename, so only one process takes it over) and, before installing, restore a tool tree that a killed uv or pipx install left moved aside, logging that in `install-log.jsonl`.

`ensure` back-off, logs and environment. A refused host is skipped for 24 hours: the back-off is per host (a refusal such as 403 or 407, a proxy tunnel error, or a name or certificate failure on `github.com`, `registry.npmjs.org`, `pypi.org` and the other known hosts), and a tool is skipped only when every channel it could install from needs a blocked host. A tool whose install failed also has a 24-hour per-tool failure back-off, tied to the pin table: a new pin table resets it. Only `ensure --background` honours these back-offs; a person's `ensure` run tries every wanted tool. `install-log.jsonl` and `ensure.out` rotate to `.1` at 256 KiB. Registry, mirror and CA variables (proxy and certificate settings, npm, uv, pip and cargo registry or index settings, `CARGO_HOME` and `RUSTUP_HOME`) are passed to the installers from an explicit list; tokens and cloud keys never are. `ensure` does nothing on Windows (`windows_unsupported`), and the SessionStart hook prints no install line there: no line is printed on Windows.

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
- The legacy `five-tool-stack/v1` manifest is never edited or deleted. The Optimax manifest keeps no active entry for the retired tools, only an informational `retired` record.

LeanCTX tool policy. `disabled_tools` hides only what another owner has: shell tools (`ctx_shell`, `shell`: the shell is the plain host shell), memory, knowledge and session tools (agentmemory), and the graph tool (Graphify). While Context Mode is still registered with any host, its overlap rule stays live and also hides the execute, search, fetch, url_read and index families. Once Context Mode is not registered anywhere, `wire` or `repair` under `repair_tool_config` removes exactly those overlap names from `disabled_tools` (names a user added for other reasons are kept), so `ctx_execute`, `ctx_search` and `ctx_url_read` become available. lean-ctx `excluded_commands` is no longer managed; an existing value is left alone.

`ctx_execute` and `[BLOCKED]`. LeanCTX runs `language=python` or `language=javascript` code only after the user approves it through an MCP elicitation that neither Claude Code nor Codex can show (Claude does not display it; Codex 0.172 rejects its schema), so by default those calls return `[BLOCKED] ctx_execute runs python code only after the user approves it...`. That is the approval gate working, not a tool failure: do not retry the same call or report LeanCTX as broken. Use `language=shell` (it runs through lean-ctx's shell allowlist), or ask the user to run `stack.py wire --tools leanctx --yes --opt-in leanctx_execute_languages`. That opt-in is off by default. It adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml` (a union: languages already listed stay; every other byte of the file is kept; the file is backed up first; re-running changes nothing), and stored consent lets `repair` restore the key if a lean-ctx upgrade drops it (`--opt-out leanctx_execute_languages` withdraws that consent, so a list you tightened by hand stays as you left it). The security tradeoff is the point of the gate: once it is on, code the model writes for `ctx_execute` runs as the user, with the user's files and network, outside the host's own permission prompt and without a per-call approval. Do not turn it on for a user who has not seen that sentence. A new Claude Code or Codex session is needed afterwards; `verify` reports the allowed languages in `leanctx-execute-languages`.

Host facts the wiring relies on (live-verified): the manifest records each tool's launch arguments (`graphify-mcp --transport stdio`, `agentmemory mcp`, `lean-ctx mcp`). Duplicate LeanCTX MCP keys (`lean-ctx`, `lean-ctx-standalone`) are folded into the canonical `leanctx` key with their env preserved, and an enabled `lean-ctx@*` Claude plugin is turned off under `disable_cm_plugin`. Optimax touches `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`, since that block routes agents to `ctx_shell` and `ctx_search` instead of this stack's tools. `lean-ctx update` rewrites `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and host hooks: `update` snapshots those files first, restores the instruction files byte for byte, and re-wires the active tools under the stored consent. `verify` warns when the agentmemory bridge lacks `watchdog`, prints the tail of the agentmemory `server.log` when the health check fails, and warns about the obsolete Context Mode cache-heal hook. agentmemory's own `connect` entry (`npx -y @agentmemory/mcp`) is accepted as native on Claude and Codex, and when its server log shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, the failed health check says to allow api.workers.iii.dev or to set `AGENTMEMORY_WORKER_BIN_DIR` to a directory with executable `state` and `http` workers. A prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is only ever read, once, as a migration source.

After any change to `~/.codex/hooks.json`, tell the user to start a new Codex session and to trust the changed user hooks at the startup "Hooks need review" prompt (`/hooks` lists them): Codex trusts hooks by content hash and skips changed ones silently. The Optimax hooks keep their trust when the user's hooks file changes; they need trusting again only after a plugin upgrade. A new Claude Code or Codex session is needed before wiring changes take effect.

Secrets in output. Hidden values show as `<redacted>`, with their names or options kept, in plan, wire and drift output: every value in an MCP entry's `env`, `headers` and `http_headers` tables, and every secret-looking value in a server argument (a `--token` or `--api-key` option value, a `--header` or `-H` value or an `-e` or `--env` value whose name looks secret, or a secret-looking URL query value). A name looks secret when it contains token, secret, password, passwd, key, credential, auth, cookie, bearer, jwt or signature, or when it is the whole word `pat` or `sig`. A server `url` shows its password and any secret-looking query value as `<redacted>` too. A changed hidden value is marked `(value changed)` in a diff, and the drift report lists `hidden values differ: env KEY` without printing the value; `wire --adopt` names the changed key the same way.

Host directories. `CLAUDE_CONFIG_DIR` (Claude settings, `.claude.json` and `CLAUDE.md` live inside it) and `CODEX_HOME` (Codex `config.toml`, `hooks.json` and `AGENTS.md`) are honoured; with `--home`, a value pointing outside that home is ignored. `CI=true` or `OPTIMAX_STACK_SKIP_HOST=1` stops `wire`, `repair` and `retire` from writing any host file, the agentmemory `.env`, a project `.gitignore` or running the Graphify index and tool commands, and `retire` then revokes no consent; the consent record of `wire` and `repair` and the installers of `install` and `update` are not host writes and still run.

## CLI-first surface (0.7.7)

MCP tool schemas are sent with every request, so three MCP servers cost real money in a long session. The `cli` surface keeps the same three tools installed and running. The session reaches tools named in the routing line through their CLIs with Bash instead of loading their MCP schemas, if their MCP entries have been removed.

- `stack.py wire --tools all --yes --surface cli` records `"surface": "cli"` and a `"cli_routing"` line (at most 400 characters, starting `Optimax context CLIs:`, with the resolved CLI paths) in the manifest rather than projecting MCP entries by default. It skips the MCP handshakes and does not run `agentmemory connect` (that registers an MCP server). Wire consent is required exactly as for `--surface mcp`.
- `wire`, `verify` and `status` find the CLIs that `ensure` installed in `~/.optimax/stack/bin` (or `$OPTIMAX_STACK_HOME/bin`) and its `node_modules/.bin` even off PATH. `ensure` also links graphify-mcp. The `graphify` CLI is enough to wire Graphify on the CLI surface; `graphify-mcp` is required only for MCP wiring. A CLI is refused when the PATH directory it is found in lies inside the project or the working directory, even as a symlink to a binary outside them.
- `--remove-mcp` (only with `--surface cli`) removes only the MCP entries of tools the recorded routing line names: a tool the 400-character line leaves out keeps its entry, and `wire` says so. It removes the MCP entries for the tools that Optimax itself wrote, from `~/.claude.json` and Codex `config.toml`, using the same atomic, backed-up host writer. An entry the user wrote, or that was edited after Optimax wrote it, is never touched: it is left and reported. Without the flag the existing entries stay registered and `wire` and `verify` say so.
- If a later CLI wire drops a previously routed tool because its CLI no longer resolves or the 400-character line cannot fit it, Optimax restores its missing MCP entry and names the tool. If it cannot register the fallback, the recorded CLI routing stays unchanged.
- Upgrade Optimax on every host (Claude and Codex) before `wire --surface cli`: a 0.7.6 plugin still prints the MCP routing line, and a 0.7.6 `wire` reverts the surface to `mcp`.
- Switching back with `--surface mcp` requires every tool in the recorded routing line to be selected, with its MCP launcher available, on every detected host. Use `--tools all --platform both` if both hosts are installed. If the switch cannot register all routes, it names the affected tools and keeps CLI routing unchanged. The surface defaults to `mcp` when none is recorded in the manifest. `repair` and the `update` re-wire keep the recorded surface.
- The manifest stays `optimax-context-stack/v1`: `surface` and `cli_routing` are optional keys, and an older reader that does not know them still accepts the manifest.
- `stack.py ensure` installs a missing tool from the pinned table, and only with recorded auto-install consent or `OPTIMAX_STACK_AUTO_INSTALL=1`; it never prompts, and every runtime outcome exits 0 with a summary. `stack.py recall "<query>"` is the agentmemory route under this surface.
- The routing line records the path of `stack.py`, which changes on a plugin update. `verify` and `status` warn when the recorded line is stale; run `stack.py wire --yes` (a bare wire keeps the cli surface) or `stack.py repair` to rewrite it.
- `status` reports `surface` and the routing line. When Optimax's SessionStart hook sees the cli surface it announces the routing line instead of the MCP reminder.

Under the cli surface, route each job like this (the full table is in [routing.md](references/routing.md)):

- Where does X live, what depends on it: `graphify query "<q>" --graph graphify-out/graph.json`, `graphify affected`, `graphify explain`.
- Orientation in a file you have not read: `lean-ctx read <file> -m map`; search with `lean-ctx grep <pattern>`.
- Before any edit: an exact host Read (a ranged read or the full file), never a map.
- Durable memory: `python3 <skill>/scripts/stack.py recall "<query>"`.

Review rule. Inside a review-ladder review, never use LeanCTX `map` or `signatures` views or agentmemory: a review judges the exact bytes, so use exact reads only (mode `full`, or a line range) and let the reviewer's own evidence stand without recalled memory.

## Manifest location and migration

Optimax's manifest is `optimax-context-stack/v1` at `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`). It records the three active tools and, optionally, the `surface` (`cli` or `mcp`; absent means `mcp`) and the `cli_routing` line. An Optimax 0.5 to 0.7.2 manifest (`five-tool-stack/v1`) is read once and carried over by `stack.py migrate`, or by the next `install`, `update`, `wire` or `retire`; the old file is never changed or deleted. `status`, `plan` and `verify` report `migration_pending` while only the old manifest exists, and write nothing. Optimax keeps its own consent and receipts under `~/.optimax/stack/`. `--force` is accepted for compatibility and does nothing.

## Operating rules and routing

Load [the routing table and operating rules](references/routing.md) before using the tools in a task. The short version: orient with Graphify first; memory goes to agentmemory; reads, AST, path jail, injection guard, sandbox execution, search and web fetch go to LeanCTX; shell commands run in the plain host shell with no compressor. Under the cli surface the same jobs go through the tools' CLIs (see above). A compressed view is never the source for an edit, so re-read the exact bytes before editing and never write a compression marker into a file.
