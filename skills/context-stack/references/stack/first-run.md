# First run, migration and retire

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
