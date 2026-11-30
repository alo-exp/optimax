# Five-tool stack: context and memory management

Optimax manages processes (which model and effort each Executor and Advisor gets) and, through this
stack, the context and memory those processes use. The stack is five open-source tools, each owning
one route. It is adapted from Silver Bullet's five-tool runtime and targets Claude Code and Codex.

| Route | Owner | Use |
| --- | --- | --- |
| Shell commands and their output | RTK | Claude: the `rtk hook claude` PreToolUse hook rewrites Bash. Codex cannot rewrite in a hook, so write `rtk <command>` yourself. |
| Reading, orienting in and editing code | LeanCTX | `ctx_read` with `map` or `signatures`; `full` only to prepare an edit; `ctx_patch` to edit. |
| Search, data analysis and web content | Context Mode | `ctx_search`, `ctx_execute` / `ctx_execute_file` (only stdout enters context), `ctx_batch_execute`, `ctx_fetch_and_index`. |
| Repository structure and relationships | Graphify | With `graphify-out/graph.json`: `graphify query`, `graphify path`, `graphify explain` before grepping. |
| Prior decisions and cross-session memory | agentmemory | `memory_recall` at the start of substantive work; `memory_save` for durable decisions. |

## Rules

1. One compressor per output. RTK owns shell output, LeanCTX owns reads and edits, Context Mode owns
   search, analysis and web content. Never stack a second compressor on the same output.
2. LeanCTX's shell, execute, search, index, URL-read and memory tools are disabled
   (`LEAN_CTX_DISABLED_TOOLS` and `disabled_tools`), so `ctx_search`, `ctx_execute`,
   `ctx_batch_execute` and `ctx_fetch_and_index` always mean Context Mode's tools.
3. If a route's tool is missing or fails, say so in one line, run `toolstack.py doctor`, and use the
   next tool in that route. Do not fall back to a native tool silently.
4. Delegated Executors inherit the same routes; include the routing table in a brief when the helper
   does not load this skill.

## Commands

All commands live in `scripts/toolstack.py`, use only the Python standard library, and print JSON.

| Command | Effect |
| --- | --- |
| `python3 -I scripts/toolstack.py doctor` | Read-only. Tools and versions, manifest, Claude and Codex wiring, every conflict below, agentmemory health. Exit 1 on any failure. |
| `python3 -I scripts/toolstack.py apply [--dry-run]` | Writes the manifest and enforces the invariants. Backs up every changed file under the toolstack home, refuses unparseable files, never touches `CLAUDE.md` or `AGENTS.md`. Loads the agentmemory LaunchAgent on macOS unless `--no-services` or `CI` is set. |
| `python3 -I scripts/toolstack.py update [--dry-run]` | Updates each tool with the package manager that installed it, restores `CLAUDE.md` and `AGENTS.md` if an updater rewrote them, then runs `apply`. |
| `python3 -I scripts/toolstack.py routing` | Prints the routing contract. |

`apply` and `update` change user-global configuration. Run them only when the user asked for it.
After `apply` reports `restart_required`, restart that host; after a Codex `hooks.json` change, trust
the remaining hooks once with `/hooks`.

## Manifest

`$OPTIMAX_TOOLSTACK_HOME/manifest.json`, default `~/.local/state/optimax/toolstack/manifest.json`
(`$XDG_STATE_HOME/optimax/toolstack` when set). It records one launcher per tool. The launcher on
`PATH` is preferred over a package-internal file, because those move between releases: Context Mode
2.x removed `cli.bundle.mjs` and needs `context-mode server --agent <claude-code|codex>`. Claude
`~/.claude.json` and Codex `~/.codex/config.toml` MCP entries (`graphify`, `agentmemory`,
`context-mode`, `leanctx`) are rendered from it.

## Invariants `apply` enforces

| Conflict | Repair |
| --- | --- |
| A second shell rewriter on Claude (`lean-ctx hook rewrite`) or lean-ctx's `observe` hook | Removed; `rtk hook claude` becomes the first Bash PreToolUse hook. |
| Context Mode or lean-ctx Claude plugins enabled | Disabled. Context Mode runs as an MCP server only; its plugin hooks would double-own Bash and reads. |
| lean-ctx Codex hooks (`codex-pretooluse`, `codex-session-start`, `observe`) | Removed; they deny native Bash, so RTK never runs. |
| Duplicate MCP keys (`lean-ctx`, `lean-ctx-standalone`, `user-context-mode`, ...) | Removed; their env and host options carry over to the canonical key. |
| MCP entries that drift from the manifest | Re-rendered; host options such as `default_tools_approval_mode` are kept. A Context Mode entry written by `context-mode setup` itself (`node …/context-mode/server.mjs --agent <agent>`) is accepted as is: Context Mode 2.x calls every other form stale, and on Codex its setup also keeps the hook trust hashes current. |
| Context Mode 1.x `context-mode-cache-heal.mjs` SessionStart hook on Claude | Removed (obsolete; Context Mode runs as MCP only). |
| LeanCTX tools that overlap other owners | Added to `disabled_tools` and `LEAN_CTX_DISABLED_TOOLS`. |
| LeanCTX wrapping RTK output | `rtk` added to `excluded_commands`. |
| LeanCTX re-rendering its hooks on start and update | `setup.manage_hooks = false`. |

Tool updaters re-render their own wiring. lean-ctx's updater, for one, re-adds its Bash rewrite hook
and rewrites the user's global `CLAUDE.md`, even with `--skip-rules`. Always update through
`toolstack.py update`, which restores the instruction files and re-applies the invariants.

## Not managed

- Installing a missing tool. `doctor` names it; the user installs it with that tool's own installer.
- agentmemory's `iii` engine and `.env`, and its bridge's Python dependencies. `doctor` reports
  server health and a bridge Python without `watchdog`.
- Codex hook trust hashes. Codex keeps them; trust changed hooks with `/hooks`.
