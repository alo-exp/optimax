# Routing and operating rules

Five tools cover three layers. Each job has exactly one owner so two tools never compress, index or remember the same thing twice. The wiring in `stack.py` enforces this by disabling LeanCTX tools that overlap Context Mode or agentmemory, keeping RTK as the only shell rewriter, and recording one shared manifest.

## Routing table

| Job | Owner | Use | Never |
|---|---|---|---|
| Graph, structure, "where does X live" | Graphify | `query`, `path`, `explain` over `graphify-out/graph.json` | grep the whole tree to orient |
| Memory across sessions | agentmemory | `memory_save`, recall tools | LeanCTX `ctx_remember` or knowledge tools (disabled) |
| Shell commands | RTK | the `rtk hook` rewrite is transparent: run commands normally | a second rewriter in front of or behind RTK |
| Sandbox, grep, slice, web fetch | Context Mode | `ctx_execute`, `ctx_batch_execute`, `ctx_search`, `ctx_fetch_and_index` | `curl` or `wget` of a large page; LeanCTX shell, execute, fetch, search tools (disabled) |
| Reads, AST views, path jail, injection guard, wire | LeanCTX | `ctx_read`, `ctx_smart_read`, `ctx_tree` and its read-side tools | LeanCTX shell rewrite (RTK owns shell) |

The overlap between LeanCTX and Context Mode is resolved by `disabled_tools` in `~/.config/lean-ctx/config.toml`, computed from live MCP tool lists rather than a hard-coded list. `stack.py verify` fails when any tool name is still exposed twice.

## Operating rules

1. **Orient with Graphify first.** Before reading many files or guessing where code lives, query the graph. Fall back to Context Mode search only when the graph is missing or stale.
2. **Compressed views are never source for edits.** Anything LeanCTX, Context Mode or RTK returned in summarized, signature-only or truncated form is a map, not the file. Before editing, re-read the exact bytes of the region you will change with a plain read, and base the edit on that text.
3. **Never write compression markers.** Lines such as `[lean-ctx: ...]` or a `<name>.plan.md [NNL]` header are tool artifacts. If one appears in text you are about to write, you copied from a compressed view: stop, re-read the real file, redo the edit.
4. **Long jobs get one PID, one log, one exit marker.** Start a long-running command once, detached, with a single PID file, a single log file and an exit-status marker, then poll those files. Do not start duplicates, do not re-run to "check", and do not stream the whole log into context.
5. **No `curl` or `wget` of large pages.** Fetch web content with `ctx_fetch_and_index` so it is indexed and queried instead of pasted into the conversation.
6. **Do not fight the rewriter.** RTK rewrites shell output transparently. If you need raw output for a diagnosis, ask for it explicitly (for example with RTK's bypass) rather than piping around the hook.
7. **Memory is for durable facts**, not transcripts: decisions, conventions, and fixes worth recalling next session. Do not save secrets.
8. **Report degraded tools honestly.** If a tool is missing, unhealthy or blocked, say which one, what `verify` reported, and what you did instead. Do not silently substitute another tool for its job.

## Host facts

- Context Mode 2.x is started as `server --agent claude-code` or `server --agent codex`; 1.x has no arguments. The shared manifest always stores `args: []`.
- RTK on Codex is `rtk hook codex` in `~/.codex/hooks.json`. Never run `rtk init --codex`, and never edit `AGENTS.md` except to remove lean-ctx's marked rules block under `repair_tool_config`.
- `lean-ctx update` may rewrite instruction files and hooks. After `stack.py update`, the instruction files are byte-identical to before and the hooks are re-converged.
- One canonical MCP key per tool (`graphify`, `agentmemory`, `context-mode`, `leanctx`); aliases are folded, never left as a second registration.

## Consent rule (agents)

An agent must show the plan and get the user's explicit yes before install, wire, or any opt-in. Say that Context Mode is Elastic-2.0 and that Graphify documentation indexing may call an LLM API. Consent lives in `~/.optimax/stack/consent.json`, never in a repository file, and a repository cannot grant it. `--yes` records consent for exactly the `--tools`, `--opt-in` and `--accept-license` values on that command line.

## Silver Bullet

Both products read and write the shared `five-tool-stack/v1` manifest. When Silver Bullet is installed it owns wiring and Optimax defers (`wire` refuses without `--force`); when it is absent Optimax wires. Verification works either way.

## Invocation

Claude Code: `/optimax:context-stack`. Codex: `$context-stack`. The SessionStart hook adds a one-line reminder of this table only when a valid shared manifest exists and the user has recorded wire consent for at least one tool.
