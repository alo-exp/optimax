# Routing and operating rules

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

## `[BLOCKED]` from `ctx_execute`

`[BLOCKED] ctx_execute runs python code only after the user approves it...` is LeanCTX's approval gate, not a tool failure. LeanCTX asks for approval through an MCP elicitation that neither Claude Code (it does not display it) nor Codex (0.172 rejects its schema) can show, so for `python` and `javascript` the call is refused unless the language is listed in `execute_allowed_languages` in `~/.config/lean-ctx/config.toml`. Do not retry the same call and do not call LeanCTX broken. Do one of these:

1. Use `language=shell`: it runs through lean-ctx's shell allowlist and needs no approval. Pipe to `python3 -c`, `jq`, `awk` or `node -e` only when those are on the allowlist.
2. Ask the user. They can opt in with `stack.py wire --tools leanctx --yes --opt-in leanctx_execute_languages`, which sets `execute_allowed_languages = ["python", "javascript"]` (a union with what they already listed; backed up; idempotent). It is off by default.

The tradeoff is real and belongs in the user's yes: with the language allowed, code the model writes for `ctx_execute` runs as the user, with their files and network, outside the host's permission prompt and without a per-call approval. `stack.py verify` reports the allowed languages (`leanctx-execute-languages`, WARN while python or javascript is missing). A new session is needed after the change.

## Operating rules

1. **Orient with Graphify first.** Before reading many files or guessing where code lives, query the graph. When the graph may be stale, refresh it with `graphify update . --no-cluster` first. Fall back to LeanCTX `ctx_search` only when the graph is missing.
2. **Compressed views are never source for edits.** Anything LeanCTX returned in summarized, signature-only or truncated form is a map, not the file. Before editing, re-read the exact bytes of the region you will change with a plain read, and base the edit on that text.
3. **Never write compression markers.** Lines such as `[lean-ctx: ...]` or a `<name>.plan.md [NNL]` header are tool artifacts. If one appears in text you are about to write, you copied from a compressed view: stop, re-read the real file, redo the edit.
4. **Long jobs get one PID, one log, one exit marker.** Start a long-running command once, detached, with a single PID file, a single log file and an exit-status marker, then poll those files. Do not start duplicates, do not re-run to "check", and do not stream the whole log into context.
5. **No `curl` or `wget` of large pages.** Fetch web content with LeanCTX's `ctx_url_read` so it arrives as Markdown (an oversized result is externalized and can be queried instead of pasted into the conversation).
6. **No shell compressor.** Shell commands run in the plain host shell, so exit codes and output are exactly what the command produced. Never add a rewriter in front of or behind the shell, and do not re-run a command only to see raw output: there is no compressed form to bypass. Keep large output out of context with `ctx_execute` (print only the answer), a redirect to a file, or `head`/`tail`.
7. **Memory is for durable facts**, not transcripts: decisions, conventions, and fixes worth recalling next session. Do not save secrets.
8. **Report degraded tools honestly.** If a tool is missing, unhealthy or blocked, say which one, what `verify` reported, and what you did instead. Do not silently substitute another tool for its job.
9. **Secrets stay out of output.** Plan, wire and drift output show hidden values as `<redacted>`, with their names or options kept. A changed hidden value is marked `(value changed)`, and drift reports list `hidden values differ: env KEY`, never the value.

## Host facts

- On Codex, hooks live in `~/.codex/hooks.json`; after `stack.py` changes that file, start a new Codex session and trust the changed user hooks at the startup "Hooks need review" prompt (`/hooks` lists them). The Optimax hooks need trusting again only after a plugin upgrade. Never run `rtk init --codex`, and never edit `AGENTS.md` except to remove lean-ctx's marked rules block under `repair_tool_config`.
- `lean-ctx update` may rewrite instruction files and hooks. After `stack.py update`, the instruction files are byte-identical to before and the hooks are re-converged.
- One canonical MCP key per tool (`graphify`, `agentmemory`, `leanctx`); aliases are folded, never left as a second registration.
- LeanCTX telemetry is on by default (pseudonymous, no code or prompts). `verify` warns while it is on; `--opt-in telemetry_off` runs `lean-ctx telemetry off`.

## Consent rule (agents)

An agent must show the plan and get the user's explicit yes before install, wire, retire, or any opt-in. Say that Graphify documentation indexing may call an LLM API and that LeanCTX telemetry is on by default. Consent lives in `~/.optimax/stack/consent.json`, never in a repository file, and a repository cannot grant it. `--yes` records consent for exactly the `--tools` and `--opt-in` values on that command line.

## Invocation

Claude Code: `/optimax:context-stack`. Codex: `$context-stack`. Under the cli surface the SessionStart hook adds the `cli_routing` line instead. The SessionStart hook adds a one-line reminder of this table only when a valid Optimax manifest (or, before migration, the 0.5 to 0.7.2 one) exists and the user has recorded wire consent for Graphify, agentmemory or LeanCTX.
