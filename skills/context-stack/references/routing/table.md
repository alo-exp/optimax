# Routing table and CLI routing

Three tools cover two layers (context and memory). Each job has exactly one owner so two tools never compress, index or remember the same thing twice. The wiring in `stack.py` enforces this by disabling the LeanCTX tools that another owner has (shell, memory, knowledge, session, graph), by wiring no shell compressor at all, and by recording one Optimax manifest.

RTK (shell-output compression) and Context Mode (sandbox, search, fetch) were part of the five-tool stack up to 0.6.x and are retired in 0.7.0. If either is still wired, `stack.py verify` fails and `stack.py retire --tools rtk,context_mode` unwires it.

## Routing table

| Job | Owner | Use | Never |
|---|---|---|---|
| Graph, structure, "where does X live" | Graphify | `query`, `path`, `explain` over `graphify-out/graph.json` | grep the whole tree to orient |
| Memory across sessions | agentmemory | `memory_save`, recall tools | LeanCTX `ctx_session`, `ctx_memory` or knowledge tools (disabled) |
| Shell commands | The plain host shell | run commands normally; there is no rewriter and no compressor | LeanCTX `ctx_shell` or `shell` (disabled); any shell-output rewriter |
| Reads, AST views, path jail, injection guard | LeanCTX | `ctx_read`, `ctx_smart_read`, `ctx_tree`, `ctx_outline` | whole-file reads of large files when an outline or a range will do |
| Sandbox execution, search | LeanCTX | `ctx_execute` (only its stdout enters context; `language=shell` always works, `python` and `javascript` need the `leanctx_execute_languages` opt-in, see below), `ctx_search` | dumping raw data or long logs into context to count or filter them by eye; retrying a `[BLOCKED]` ctx_execute call unchanged |
| Web fetch | LeanCTX | `ctx_url_read` (pages become Markdown) | `curl` or `wget` of a large page |

The overlap between LeanCTX and the other tools is resolved by `disabled_tools` in `~/.config/lean-ctx/config.toml`, computed from live MCP tool lists rather than a hard-coded list. `stack.py verify` fails when a LeanCTX shell tool is exposed or any tool name is exposed by two servers, and warns when host settings (`disabledTools`, `disabled_tools`, `LEAN_CTX_DISABLED_TOOLS`, `LEANCTX_DISABLE_SANDBOX_MCP`, `LEANCTX_DISABLE_FETCH_MCP`, `LEANCTX_DISABLE_FTS`, `LEANCTX_PRIMARY_FTS=context_mode`) still hide LeanCTX's execute, search or fetch tools.

## CLI routing (surface `cli`)

When the manifest records `"surface": "cli"` (`stack.py wire --surface cli`, optionally with `--remove-mcp`), use the CLIs named in the routing line through Bash. Without `--remove-mcp`, the old entries stay registered. `--remove-mcp` removes only Optimax-owned MCP entries for tools the recorded routing line names, so a tool the 400-character line leaves out keeps its entry. If a later CLI wire drops a previously routed tool because its CLI no longer resolves or the 400-character line cannot fit it, Optimax restores its missing MCP entry and names the tool, but only if its MCP launcher resolves. If the launcher does not resolve, Optimax refuses the wire, names the tool, and leaves the manifest, CLI routing, and host files unchanged. Install the launcher or shorten the CLI paths. Other fallback registration failures also leave the recorded CLI routing unchanged. The CLIs are found on PATH and in `~/.optimax/stack/bin` (or `$OPTIMAX_STACK_HOME/bin`) and its `node_modules/.bin`, even off PATH; a CLI is refused when the PATH directory it is found in lies inside the project or the working directory, even as a symlink. The line records the `stack.py` path, which a plugin update changes: `verify` and `status` warn when it is stale, and `stack.py wire --yes` or `stack.py repair` rewrites it. The owners above do not change; only the way in does. SessionStart announces one line, `Optimax context CLIs: ...`, naming the resolved paths. Use those absolute paths.

Graphify can be wired with just the `graphify` CLI; `graphify-mcp` is required only for MCP wiring. Switching back with `--surface mcp` requires every tool in the recorded routing line to be selected and ready for MCP registration on every detected host. If any route cannot be registered, `wire` names the affected tools and keeps CLI routing unchanged.

| Job | CLI route | Notes |
|---|---|---|
| Graph, structure, impact | `graphify query "<q>" --graph graphify-out/graph.json`; `graphify affected <file-or-symbol>`; `graphify explain <node>` | Orient here before reading many files. When the graph may be stale (files changed since it was built), run `graphify update . --no-cluster` first (the code-only AST index Optimax itself builds; nothing records which commit a graph was built at, so judge staleness from what changed); when the graph is missing, fall back to `lean-ctx grep`. |
| Orientation in an unread file | `lean-ctx read <file> -m map` | A map is for orientation only. |
| Search | `lean-ctx grep <pattern>` | |
| Reads before an edit | the host Read tool, ranged or whole | Never base an edit on a map or signatures view. |
| Memory across sessions | `python3 <skill>/scripts/stack.py recall "<query>" [--limit N]` | Loopback only. It prints hits, or one `unavailable` line when the server is down; neither is an error. Saving memory stays with agentmemory's own tools or its CLI. |
| Sandbox execution, web fetch | the host shell and `lean-ctx` CLI | If LeanCTX's MCP entry has been removed, `ctx_execute` and `ctx_url_read` are unavailable. Keep large output out of context with a redirect and `head`/`tail`. |

Review rule: inside a review-ladder review, never use LeanCTX `-m map` or signatures views or agentmemory recall. A review judges exact bytes, so read with mode `full` or an explicit line range, and let the diff and the files themselves be the evidence.

`stack.py verify` under this surface checks that each CLI resolves (`cli:graphify`, `cli:leanctx`, `cli:agentmemory`) and runs no MCP handshake. If a CLI does not resolve, say so and use the host's own Read and Grep for that job; do not guess a path. `stack.py ensure` installs a missing tool only with recorded consent or `OPTIMAX_STACK_AUTO_INSTALL=1`; it installs only the pinned versions, without integrity hashes (the trust model is in `SKILL.md` under `ensure`).
