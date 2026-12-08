# CLI-first surface

## CLI-first surface (0.7.7)

MCP tool schemas are sent with every request, so three MCP servers cost real money in a long session. The `cli` surface keeps the same three tools installed and running. The session reaches tools named in the routing line through their CLIs with Bash instead of loading their MCP schemas, if their MCP entries have been removed.

- `stack.py wire --tools all --yes --surface cli` records `"surface": "cli"` and a `"cli_routing"` line (at most 400 characters, starting `Optimax context CLIs:`, with the resolved CLI paths) in the manifest rather than projecting MCP entries by default. It skips the MCP handshakes and does not run `agentmemory connect` (that registers an MCP server). Wire consent is required exactly as for `--surface mcp`.
- `wire`, `verify` and `status` find the CLIs that `ensure` installed in `~/.optimax/stack/bin` (or `$OPTIMAX_STACK_HOME/bin`) and its `node_modules/.bin` even off PATH. `ensure` also links graphify-mcp. The `graphify` CLI is enough to wire Graphify on the CLI surface; `graphify-mcp` is required only for MCP wiring. A CLI is refused when the PATH directory it is found in lies inside the project or the working directory, even as a symlink to a binary outside them.
- `--remove-mcp` (only with `--surface cli`) removes only the MCP entries of tools the recorded routing line names: a tool the 400-character line leaves out keeps its entry, and `wire` says so. It removes the MCP entries for the tools that Optimax itself wrote, from `~/.claude.json` and Codex `config.toml`, using the same atomic, backed-up host writer. An entry the user wrote, or that was edited after Optimax wrote it, is never touched: it is left and reported. Without the flag the existing entries stay registered and `wire` and `verify` say so.
- If a later CLI wire drops a previously routed tool because its CLI no longer resolves or the 400-character line cannot fit it, Optimax restores its missing MCP entry and names the tool, but only if its MCP launcher resolves. If the launcher does not resolve, Optimax refuses the wire, names the tool, and leaves the manifest, CLI routing, and host files unchanged. Install the launcher or shorten the CLI paths. Other fallback registration failures also leave the recorded CLI routing unchanged.
- Upgrade Optimax on every host (Claude and Codex) before `wire --surface cli`: a 0.7.6 plugin still prints the MCP routing line, and a 0.7.6 `wire` reverts the surface to `mcp`.
- Switching back with `--surface mcp` requires every tool in the recorded routing line to be selected, with its MCP launcher available, on every detected host. Use `--tools all --platform both` if both hosts are installed. If the switch cannot register all routes, it names the affected tools and keeps CLI routing unchanged. The surface defaults to `mcp` when none is recorded in the manifest. `repair` and the `update` re-wire keep the recorded surface.
- The manifest stays `optimax-context-stack/v1`: `surface` and `cli_routing` are optional keys, and an older reader that does not know them still accepts the manifest.
- `stack.py ensure` installs a missing tool from the pinned table, and only with recorded auto-install consent or `OPTIMAX_STACK_AUTO_INSTALL=1`; it never prompts, and every runtime outcome exits 0 with a summary. `stack.py recall "<query>"` is the agentmemory route under this surface.
- The routing line records the path of `stack.py`, which changes on a plugin update. `verify` and `status` warn when the recorded line is stale; run `stack.py wire --yes` (a bare wire keeps the cli surface) or `stack.py repair` to rewrite it.
- `status` reports `surface` and the routing line. When Optimax's SessionStart hook sees the cli surface it announces the routing line instead of the MCP reminder.

Under the cli surface, route each job like this (the full table is in [routing.md](../routing.md)):

- Where does X live, what depends on it: `graphify query "<q>" --graph graphify-out/graph.json`, `graphify affected`, `graphify explain`.
- Orientation in a file you have not read: `lean-ctx read <file> -m map`; search with `lean-ctx grep <pattern>`.
- Before any edit: an exact host Read (a ranged read or the full file), never a map.
- Durable memory: `python3 <skill>/scripts/stack.py recall "<query>"`.

Review rule. Inside a review-ladder review, never use LeanCTX `map` or `signatures` views or agentmemory: a review judges the exact bytes, so use exact reads only (mode `full`, or a line range) and let the reviewer's own evidence stand without recalled memory.
