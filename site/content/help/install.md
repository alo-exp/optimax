---
title: Install Optimax
summary: Install the Optimax plugin in Claude Code or Codex, trust its hooks in Codex, check the version and update.
order: 11
group: Getting started
keywords: [install, installation, plugin, marketplace, claude code, codex, update, upgrade, version, hooks, trust, alo-labs]
---

Optimax installs as a plugin from the Ālo Labs marketplace, the [agent-plugins catalog](https://github.com/alo-labs/agent-plugins). One plugin carries both the Optimax skill and the bundled Review Ladder and Context Stack skills. Installing it enables nothing: Optimax applies only after you [turn it on](quick-start.md) or set a [standing default](session-controls.md#standing-defaults).

## Before you start

- Your client must support plugin marketplaces. Catalog resolution and host installation are separate steps, so always check the installed version afterwards.
- Python 3 must be available as `python3`. The startup hook and the controller scripts run with it. The context stack tool needs Python 3.9 or newer, and 3.11 or newer to read Codex and LeanCTX TOML files.
- Load only one copy of Optimax. Do not keep a second standalone copy next to the plugin.
- A sandbox that cannot write your host configuration or skill directory cannot complete a global installation. Run the install commands in a host session that is allowed to.
- Routing relies on per-helper model and effort controls. The Claude Code documentation states that per-invocation effort needs version 2.1.292 or later, and Haiku 5.5 needs 2.1.293 or later. Optimax does not update your client for you.

## Claude Code

Run these commands inside Claude Code:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
/optimax:optimax status
```

Expected result: the marketplace is added, the plugin installs, and `status` answers without turning anything on. In a project with no standing default, `session_state` is `unset`. Then, when you want it:

```text
/optimax:optimax on
```

Claude Code auto-discovers the plugin's hooks, so there is nothing to trust. If a skill or command is missing after install, start a new session: a skill added while a session is running is not registered in that session.

Limit: the verification runs on Claude Code loaded the plugin archive for a single session only. They do not establish a persistent marketplace installation through the commands above. See [what has been tested](what-is-optimax.md#what-has-been-tested).

## Codex

Run these in your shell:

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

Expected result: the plugin list includes Optimax. Confirm that it reports version 0.7.5 (see [check the installed version](#check-the-installed-version)).

### Trust the hooks in Codex

Codex trusts plugin hooks by content hash and silently skips any hook you have not trusted. Without this step a standing default never loads, and the dispatch guard checks nothing.

1. Open a Codex conversation.
2. Run `/hooks`.
3. Find the two Optimax hooks, the `SessionStart` hook and the `PreToolUse` dispatch guard, and trust both.

You do this after installing, and again after every Optimax upgrade. Codex keys the trust to the plugin version as well as the hook's content, so an upgrade resets it even when `hooks/hooks.json` is byte-identical, and `/hooks` then shows the hooks as modified. Editing any file in the plugin does the same. Codex does not run a modified hook and prints no warning, so Optimax does not auto-activate, and helper dispatches are not checked, until you trust them again and restart Codex. The two verified keys are `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` for the `SessionStart` hook and `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` for the dispatch guard. If the plugin came from another marketplace, replace `alo-labs-codex` with `<marketplace>` in both keys. Claude Code needs no re-trust.

Then use Optimax in the conversation:

```text
$optimax status
$optimax on
```

Use `$review-ladder` and `$context-stack` for the bundled skills once Codex has discovered them.

## Check the installed version

The version you installed can differ from what the catalog advertises, so check it:

- Codex: run `codex plugin list --json` and look for `optimax` at 0.7.5.
- Claude Code: check the installed version in the plugin manager of your client. Optimax does not document a dedicated version command.

If the version is older than 0.7.5, [update](#update) before following these pages. The hook trust steps and the dispatch guard arrived in 0.7.5. The context stack and team sync behavior described here arrived in 0.7.0, and the routing policy in [how routing works](how-routing-works.md) is policy v6, which arrived in 0.7.4.

## Update

1. Update or reinstall the plugin through your host's plugin commands, using the same catalog commands shown above.
2. Check the version as described above.
3. In Codex, open `/hooks` and trust both Optimax hooks again, every time you upgrade. Codex resets the trust on each upgrade even when the hook file is unchanged, and the hooks then show as modified. Editing any plugin file has the same effect. Until you do, Optimax does not auto-activate, the dispatch guard does not run, and Codex prints no warning.
4. Start a new session. A running session does not register newly added skills.
5. If you used Optimax 0.5 or 0.6, follow [upgrading from 0.6](upgrading-from-0-6.md).
6. If you share a synced ledger, update every machine and thread that shares it to 0.7.4 before any of them adopts policy v6. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption.

## If something goes wrong

- The hook never loads in Codex: see [troubleshooting](troubleshooting.md#the-hook-does-not-load-in-codex).
- The version is not what you expected: see [troubleshooting](troubleshooting.md#version-mismatch).
- You want it in cloud sessions: see [cloud sessions and Claude Projects](cloud-and-projects.md).
- You want the full repository install notes: [INSTALL.md on GitHub](https://github.com/alo-exp/optimax/blob/main/INSTALL.md).
