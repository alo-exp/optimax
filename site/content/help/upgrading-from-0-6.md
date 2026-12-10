---
title: Upgrading from 0.6
summary: Retire RTK and Context Mode, re-wire LeanCTX, remove Graphify's agent wiring, and verify the stack after upgrading from Optimax 0.5 or 0.6.
order: 31
group: Context and memory
keywords: [upgrade, migrate, manifest, optimax-context-stack, upgrade from 0.6, retire, rtk, context mode, five-tool, graphify, version 0.7.3]
---

Optimax 0.5.x and 0.6.x wired a five-tool stack that included RTK (shell-output compression) and Context Mode (sandbox, search and fetch). In 0.7.0 both are retired and the stack became Graphify, agentmemory and LeanCTX. Since 0.7.7 Graphify is no longer an agent tool, so the stack is agentmemory and LeanCTX. Upgrading the plugin does not unwire anything by itself. This page takes you through it step by step.

## Why they were retired

An evidence review found that shell-output compression gives no net billed-cost saving (pooled +2.7% cost, interval -0.9% to +6.3%, across 8 independent studies), and that hidden exit codes and raw re-runs of compressed commands remain unresolved. LeanCTX already provides sandboxed execution that returns only stdout, fused search, URL fetch and automatic externalizing of oversized output. Context Mode is also licensed Elastic-2.0, which is source-available rather than OSI open source. The shell is now the plain host shell with no compressor.

## What the migration does and does not touch

- It removes only RTK's and Context Mode's hook entries and registrations. Every other hook and server stays.
- It backs up each file it changes under `~/.optimax/stack/backups/`.
- It revokes the consent that was recorded for the two retired tools.
- It keeps their programs and data. Nothing is uninstalled for you.
- It is safe to re-run: a second run changes nothing.

## Steps

Set the path to the stack tool first, replacing `<plugin dir>` with the folder your host installed the plugin into (or ask your agent to run these with `/optimax:context-stack` or `$context-stack`):

```sh
S="<plugin dir>/skills/context-stack/scripts/stack.py"
```

1. **Update the plugin** to 0.7.0 and [check the version](install.md#check-the-installed-version).

2. **Preview.** See every host file difference before anything changes:

   ```sh
   python3 -I "$S" plan --tools all
   python3 -I "$S" retire --tools rtk,context_mode --dry-run
   ```

   If a Context Mode Claude plugin is enabled, add `--opt-in disable_cm_plugin` to the dry run so the plan covers it.

3. **Retire the two tools.** Nothing changes without `--yes`:

   ```sh
   python3 -I "$S" retire --tools rtk,context_mode --yes
   ```

   Add `--opt-in disable_cm_plugin` if a Context Mode Claude plugin is enabled. Without it, an enabled plugin stays enabled and is only reported.

4. **Re-wire the two active tools.** This lets LeanCTX serve execution, search and fetch again, by removing the tool names the old policy had hidden only to avoid overlapping with Context Mode. Names you hid yourself for other reasons are kept.

   ```sh
   python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
   ```

   To turn LeanCTX telemetry off at the same time, add `telemetry_off` to the opt-in list.

5. **Verify.**

   ```sh
   python3 -I "$S" verify
   ```

   Expected result: it exits 0 and reports no retired wiring.

6. **Trust the hooks and restart.** In Codex, open `/hooks` and trust the changed `~/.codex/hooks.json` (`retire` removes RTK's Codex hook and Context Mode's six Codex hooks, and `wire` removes LeanCTX's Codex hooks). Codex skips changed hooks silently until you trust them. Then start a new Claude Code or Codex session. Optimax's own hook file is unchanged in 0.7.0. Codex still resets hook trust when the plugin version changes, so after upgrading the Optimax plugin on Codex, trust its hooks again at the "Hooks need review" prompt ([install guide](install.md)).

7. **Optional: remove the leftovers.** `retire` prints how. Typically: `npm uninstall -g context-mode`, and `brew uninstall rtk` or `cargo uninstall rtk` (or delete the binary), plus the `~/.context-mode` data folder and RTK's data folder if you no longer want them. `~/.claude/RTK.md` and an `@RTK.md` line in `CLAUDE.md`, written by `rtk init`, are reported and left alone, so remove them yourself if you wish.

## Graphify from 0.7.7

Graphify is no longer an agent tool. If 0.7.6 or earlier wired it for agents, remove that wiring once. Read the plan first:

```sh
python3 -I "$S" retire --tools graphify --dry-run
python3 -I "$S" retire --tools graphify --yes
python3 -I "$S" verify
```

This removes Graphify's MCP entries, skill copies and routing, and revokes its consent. It keeps the Graphify CLI, because the team map below still uses it.

For your team, `knowledge` writes a CI workflow that builds a code-only Graphify map on each push to the default branch. Run it as a dry run first, then with `--yes`:

```sh
python3 -I "$S" knowledge --dry-run
python3 -I "$S" knowledge --yes
```

Commit `.github/workflows/optimax-knowledge.yml` yourself: `knowledge` never commits it. Agents never load the map. The Graphify section of [context stack](context-stack.md) has the details.

## Good to know

- From 0.7.0, naming `rtk` or `context_mode` to any stack command other than `retire` and `status` is refused with exit 2 and a pointer to `retire`. Stored consent for them is ignored, so `wire`, `repair` and `update` never bring them back.
- Registrations in project scope (`.mcp.json`, or project entries in `~/.claude.json`) are reported, never edited. Remove them yourself.
- Since 0.7.3 Optimax keeps its own manifest, `optimax-context-stack/v1` at `~/.optimax/stack/manifest.json`, with entries for the two active tools only. The older five-tool manifest is read once as a migration input and is never changed or deleted. See [the manifest](#the-optimax-manifest).
- There is no documented restore command. The backups are copies you can restore from by hand if you must.

## The Optimax manifest

Since 0.7.3 you do not need to do anything. The first command that writes (`install`, `update`, `wire`, `retire` or `migrate`) creates the Optimax manifest at `~/.optimax/stack/manifest.json` from the older one. The old file is never changed or deleted. To see the result first:

```sh
python3 -I "$S" migrate --dry-run
python3 -I "$S" migrate
```

Until then, `status` reports the manifest source as `legacy` with `migration_pending: true`. If you had set `FIVE_TOOL_STACK_HOME`, set `OPTIMAX_STACK_HOME` instead. A per-tool override named `FIVE_TOOL_<TOOL>_COMMAND` becomes `OPTIMAX_<TOOL>_COMMAND`; the old name is still read until 1.0. Finish with `verify`.

## If something goes wrong

- `verify` still fails with retired wiring: [troubleshooting](troubleshooting.md#verify-failures).
- `retire` refused: [troubleshooting](troubleshooting.md#verify-failures).
- A Codex hook does not run: [troubleshooting](troubleshooting.md#the-hook-does-not-load-in-codex).
