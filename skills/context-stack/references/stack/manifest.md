# Manifest location, operating rules and routing

## Manifest location and migration

Optimax's manifest is `optimax-context-stack/v1` at `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`). It records the three active tools and, optionally, the `surface` (`cli` or `mcp`; absent means `mcp`) and the `cli_routing` line. An Optimax 0.5 to 0.7.2 manifest (`five-tool-stack/v1`) is read once and carried over by `stack.py migrate`, or by the next `install`, `update`, `wire` or `retire`; the old file is never changed or deleted. `status`, `plan` and `verify` report `migration_pending` while only the old manifest exists, and write nothing. Optimax keeps its own consent and receipts under `~/.optimax/stack/`. `--force` is accepted for compatibility and does nothing.

## Operating rules and routing

Load [the routing table and operating rules](../routing.md) before using the tools in a task. The short version: orient with Graphify first; memory goes to agentmemory; reads, AST, path jail, injection guard, sandbox execution, search and web fetch go to LeanCTX; shell commands run in the plain host shell with no compressor. Under the cli surface the same jobs go through the tools' CLIs (see above). A compressed view is never the source for an edit, so re-read the exact bytes before editing and never write a compression marker into a file.
