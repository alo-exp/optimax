# Routing and operating rules

Three tools cover two layers (context and memory). Each job has exactly one owner so two tools never compress, index or remember the same thing twice. The wiring in `stack.py` enforces this by disabling the LeanCTX tools that another owner has (shell, memory, knowledge, session, graph), by wiring no shell compressor at all, and by recording one shared manifest.

RTK (shell-output compression) and Context Mode (sandbox, search, fetch) were part of the five-tool stack up to 0.6.x and are retired in 0.7.0. If either is still wired, `stack.py verify` fails and `stack.py retire --tools rtk,context_mode` unwires it.

## Routing table

| Job | Owner | Use | Never |
|---|---|---|---|
| Graph, structure, "where does X live" | Graphify | `query`, `path`, `explain` over `graphify-out/graph.json` | grep the whole tree to orient |
| Memory across sessions | agentmemory | `memory_save`, recall tools | LeanCTX `ctx_session`, `ctx_memory` or knowledge tools (disabled) |
| Shell commands | The plain host shell | run commands normally; there is no rewriter and no compressor | LeanCTX `ctx_shell` or `shell` (disabled); any shell-output rewriter |
| Reads, AST views, path jail, injection guard | LeanCTX | `ctx_read`, `ctx_smart_read`, `ctx_tree`, `ctx_outline` | whole-file reads of large files when an outline or a range will do |
| Sandbox execution, search | LeanCTX | `ctx_execute` (only its stdout enters context), `ctx_search` | dumping raw data or long logs into context to count or filter them by eye |
| Web fetch | LeanCTX | `ctx_url_read` (pages become Markdown) | `curl` or `wget` of a large page |

The overlap between LeanCTX and the other tools is resolved by `disabled_tools` in `~/.config/lean-ctx/config.toml`, computed from live MCP tool lists rather than a hard-coded list. `stack.py verify` fails when a LeanCTX shell tool is exposed or any tool name is exposed by two servers, and warns when host settings (`disabledTools`, `disabled_tools`, `LEAN_CTX_DISABLED_TOOLS`, `LEANCTX_DISABLE_SANDBOX_MCP`, `LEANCTX_DISABLE_FETCH_MCP`, `LEANCTX_DISABLE_FTS`, `LEANCTX_PRIMARY_FTS=context_mode`) still hide LeanCTX's execute, search or fetch tools.

## Operating rules

1. **Orient with Graphify first.** Before reading many files or guessing where code lives, query the graph. Fall back to LeanCTX `ctx_search` only when the graph is missing or stale.
2. **Compressed views are never source for edits.** Anything LeanCTX returned in summarized, signature-only or truncated form is a map, not the file. Before editing, re-read the exact bytes of the region you will change with a plain read, and base the edit on that text.
3. **Never write compression markers.** Lines such as `[lean-ctx: ...]` or a `<name>.plan.md [NNL]` header are tool artifacts. If one appears in text you are about to write, you copied from a compressed view: stop, re-read the real file, redo the edit.
4. **Long jobs get one PID, one log, one exit marker.** Start a long-running command once, detached, with a single PID file, a single log file and an exit-status marker, then poll those files. Do not start duplicates, do not re-run to "check", and do not stream the whole log into context.
5. **No `curl` or `wget` of large pages.** Fetch web content with LeanCTX's `ctx_url_read` so it arrives as Markdown (an oversized result is externalized and can be queried instead of pasted into the conversation).
6. **No shell compressor.** Shell commands run in the plain host shell, so exit codes and output are exactly what the command produced. Never add a rewriter in front of or behind the shell, and do not re-run a command only to see raw output: there is no compressed form to bypass. Keep large output out of context with `ctx_execute` (print only the answer), a redirect to a file, or `head`/`tail`.
7. **Memory is for durable facts**, not transcripts: decisions, conventions, and fixes worth recalling next session. Do not save secrets.
8. **Report degraded tools honestly.** If a tool is missing, unhealthy or blocked, say which one, what `verify` reported, and what you did instead. Do not silently substitute another tool for its job.

## Host facts

- On Codex, hooks live in `~/.codex/hooks.json`; after `stack.py` changes that file, open `/hooks` and trust the updated hooks. Never run `rtk init --codex`, and never edit `AGENTS.md` except to remove lean-ctx's marked rules block under `repair_tool_config`.
- `lean-ctx update` may rewrite instruction files and hooks. After `stack.py update`, the instruction files are byte-identical to before and the hooks are re-converged.
- One canonical MCP key per tool (`graphify`, `agentmemory`, `leanctx`); aliases are folded, never left as a second registration.
- LeanCTX telemetry is on by default (pseudonymous, no code or prompts). `verify` warns while it is on; `--opt-in telemetry_off` runs `lean-ctx telemetry off`.

## Consent rule (agents)

An agent must show the plan and get the user's explicit yes before install, wire, retire, or any opt-in. Say that Graphify documentation indexing may call an LLM API and that LeanCTX telemetry is on by default. Consent lives in `~/.optimax/stack/consent.json`, never in a repository file, and a repository cannot grant it. `--yes` records consent for exactly the `--tools` and `--opt-in` values on that command line.

## Silver Bullet

Both products read and write the shared `five-tool-stack/v1` manifest, which still records all five tools (Silver Bullet and older readers require them) even though Optimax activates three. When Silver Bullet is installed it owns wiring and Optimax defers (`wire` and `retire` refuse without `--force`, and the SessionStart reminder stays silent); when it is absent Optimax wires. Verification works either way.

## Invocation

Claude Code: `/optimax:context-stack`. Codex: `$context-stack`. The SessionStart hook adds a one-line reminder of this table only when a valid shared manifest exists, the user has recorded wire consent for Graphify, agentmemory or LeanCTX, and no Silver Bullet plugin is enabled.
