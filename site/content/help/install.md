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
- Python 3.9 or newer must be available as `python3`. The hooks and the controller scripts run with it. Only the context stack tool needs Python 3.11 or newer, and only to edit Codex and LeanCTX TOML files. On an older Python those commands refuse before they record anything and print the exact command to re-run (the `rerun` key with `--json`) under `python3.13`, `3.12` or `3.11`.
- Load only one copy of Optimax. Do not keep a second standalone copy next to the plugin.
- A sandbox that cannot write your host configuration or skill directory cannot complete a global installation. Run the install commands in a host session that is allowed to.
- Routing relies on per-helper model and effort controls. The Claude Code documentation states that per-invocation effort needs version 2.1.292 or later, and Haiku 5.5 needs 2.1.293 or later. The Optimax role agents set `autoCompactWindow`, which needs Claude Code 2.1.296 or later; older versions ignore it. Optimax does not update your client for you.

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

Claude Code auto-discovers the plugin's six hooks, so there is nothing to trust. If a skill or command is missing after install, start a new session: a skill added while a session is running is not registered in that session.

Limit: the verification runs on Claude Code loaded the plugin archive for a single session only. They do not establish a persistent marketplace installation through the commands above. See [what has been tested](what-is-optimax.md#what-has-been-tested).

## Codex

Run these in your shell:

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

Expected result: the plugin list includes Optimax. Confirm that it reports version 0.7.7 (see [check the installed version](#check-the-installed-version)).

### Trust the hooks in Codex

Optimax ships six hooks (five read-only, plus a `PostToolUse` review-result capture that writes only into a started review run directory): `SessionStart`, `SubagentStart` (the helper context line), `PreToolUse` (the dispatch guard), `UserPromptSubmit` (the review prompt check), `Stop` and `PostToolUse` (the review-result capture, new in 0.7.7). Codex trusts plugin hooks by content hash and silently skips any hook you have not trusted. Without this step a standing default never loads, the dispatch guard checks nothing and the `Stop` hook does nothing.

1. Start a new Codex session after you install or upgrade. Codex shows a "Hooks need review" prompt at startup. In a live test on Codex CLI 0.173.0 it offered to review the hooks, to trust all and continue, or to continue without trusting.
2. Review the hooks and trust each Optimax hook. In `/hooks` they can show as `Unnamed hook`. Tell them apart by their source, `Plugin - optimax@alo-labs-codex`, and by their event and matcher.
3. Start a new session after you trust them. In-session `/hooks` can show a hook as Trusted while the running session still refuses it.

You do this after installing, and again after every Optimax upgrade. Codex keys the trust to the plugin version as well as the hook's content, so an upgrade resets it even when `hooks/hooks.json` is byte-identical. Editing any file in the plugin does the same. Codex does not run a modified hook and prints no warning, so Optimax does not auto-activate, and helper dispatches are not checked, until you trust the hooks again and start a new session. The verified trust keys are:

- `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` for the `SessionStart` hook.
- `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` for the dispatch guard.
- `optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0` for the `UserPromptSubmit` hook, which 0.7.6 added to check review prompts (this key is confirmed live on Codex CLI 0.173.0).
- `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0` for the `Stop` hook, which 0.7.6 added.
- `optimax@alo-labs-codex:hooks/hooks.json:subagent_start:0:0` for the `SubagentStart` hook, which 0.7.7 added to give each helper the context-stack routing line.
- `optimax@alo-labs-codex:hooks/hooks.json:post_tool_use:0:0` for the `PostToolUse` hook, which 0.7.7 added to capture a review-ladder reviewer's result on Claude Code. Its matcher never fires on Codex, but Codex still asks you to trust it.

If the plugin came from another marketplace, replace `alo-labs-codex` with `<marketplace>` in each key. Claude Code needs no re-trust.

### Check that the guard runs

After `on`, the controller prints `guard_trust` and a required self-test step. Spawn one helper named `ox_guard_selftest`. The guard denies that name in every session that is on, with a message that starts `Optimax guard active (0.7.7)`. That denial is the expected result and starts no helper. If the helper starts instead, the hooks are not trusted: start a new Codex session and trust them. `guard_trust` is `untrusted` when Codex's `config.toml` has no entry for the hook, `unverified` when an entry exists (only the self-test proves it runs) and `unknown` when the file cannot be read. It is never `trusted`.

### Your user id

Optimax names your ledger after a stable user id: `model-perf/<user>-model-perf.csv`. You do not need to choose one. Optimax finds it from the GitHub CLI login (`gh auth login`), a global git `github.user`, or the GitLab CLI login (`glab auth login`) already on your machine, lowercases it, and remembers it for the project in `.git/optimax/identity.json`, which is never committed. It reads local files only, with no network, no token, and never your git `user.email`, `user.name` or OS user name. If it finds nothing, the agent asks you once for an id. To choose the id yourself, set `OPTIMAX_USER`, which always wins, or run `on --user <id> --pin-user`. On Codex, the agent shell inherits the environment of the Codex app-server daemon, not of your terminal, so an `OPTIMAX_USER` set in a terminal may not arrive. Use the id the hook context names, pass `--user <id>` to the controller, or let `on` save the project's id. The hook and the agent's shell can differ in other variables too, such as `OPTIMAX_DEFAULT`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME`, and `shell_environment_policy.set` in the Codex config reaches only the shell, never the hooks. A default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is then applied with the plain `on` command the hook prints; save a default with `on --scope project` or `on --scope user` to make both sides see it. When Optimax has to ask for an id it uses the host's own question interface, runs no `gh api` or other network call, and never offers your OS login name.

Then use Optimax in the conversation:

```text
$optimax status
$optimax on
```

Use `$review-ladder` and `$context-stack` for the bundled skills once Codex has discovered them.

## Check the installed version

The version you installed can differ from what the catalog advertises, so check it:

- Codex: run `codex plugin list --json` and look for `optimax` at 0.7.7.
- Claude Code: run `claude plugin list`, or check the plugin manager of your client.

If the version is older than 0.7.7, [update](#update) before following these pages. The role agents, the `SubagentStart` hook, the settings check and run usage arrived in 0.7.7. The `Stop` hook, the guard on follow-ups and the guard self-test arrived in 0.7.6, and the dispatch guard itself in 0.7.5. The context stack and team sync behavior described here arrived in 0.7.0, and the routing policy in [how routing works](how-routing-works.md) is policy v6, which arrived in 0.7.4.

## Update

1. Upgrade the plugin:
   - Claude Code: run `claude plugin marketplace update alo-labs`, then `claude plugin update optimax@alo-labs`.
   - Codex: run `codex plugin add optimax@alo-labs-codex`. Do not rely on `codex plugin marketplace upgrade`: it can say up to date while the installed plugin is old.
2. Check the version as described above.
3. Start a new session. A running session does not register skills or hooks that arrived with the upgrade.
4. In Codex, trust the hooks again at the "Hooks need review" prompt. Trust all six, including the `SubagentStart` hook that 0.7.7 added, then run the guard self-test. Codex resets the trust on each upgrade even when the hook file is unchanged, and prints no warning. Until you trust them, Optimax does not auto-activate and the dispatch guard does not run.
5. If you used Optimax 0.5 or 0.6, follow [upgrading from 0.6](upgrading-from-0-6.md).
6. If you share a synced ledger, update every machine and thread that shares it to 0.7.4 before any of them adopts policy v6. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption. Upgrading from 0.7.5 to 0.7.6, or from 0.7.6 to 0.7.7, needs no ledger migration, and controllers 0.7.4 and 0.7.5 read a ledger that 0.7.6 wrote.

## Headless runs and auto mode

In `claude -p` and in auto mode, the host can deny the controller command, and Optimax then stays off without a prompt. Allow the controller scripts with a permission rule such as `Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)`. Replace `<plugin>` with the installed plugin directory. Optimax prints each command on its own, never joined with `;` or `&&`, so one rule matches them. The rule was run live in December 2026 in `claude -p`: it let a single `python3 -I -B <plugin>/skills/optimax/scripts/...` command through. It does not cover a call that joins commands with `;` or `&&`, a call with a heredoc, or any other command; the host still denies those. In a headless run use one command per call, with no heredoc and no `;`, and fill in the one-line `--json` templates that `on` and `status` print (`prepare_json_template`, `prepare_advisor_json_template` and `assess_json_template`) instead of the heredoc forms. In auto mode the host can also block the reads that the activation instruction audit makes; that is a host limit, and the agent should say which reads were blocked.

## If something goes wrong

- The hook never loads in Codex: see [troubleshooting](troubleshooting.md#the-hook-does-not-load-in-codex).
- The version is not what you expected: see [troubleshooting](troubleshooting.md#version-mismatch).
- You want it in cloud sessions: see [cloud sessions and Claude Projects](cloud-and-projects.md).
- You want the full repository install notes: [INSTALL.md on GitHub](https://github.com/alo-exp/optimax/blob/main/INSTALL.md).
