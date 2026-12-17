---
title: Install Optimax
summary: Install the Optimax plugin in Claude Code or Codex, trust its hooks in Codex, check the version and update.
order: 11
group: Getting started
keywords: [install, installation, plugin, marketplace, claude code, codex, update, upgrade, version, hooks, trust, alo-labs]
---

Optimax installs as a plugin from the Ālo Labs marketplace, the [agent-plugins catalog](https://github.com/alo-labs/agent-plugins). One plugin carries both the Optimax skill and the bundled Review Ladder and Context Stack skills. Installing it enables nothing: Optimax applies only after you [turn it on](quick-start.md), set a [standing default](session-controls.md#standing-defaults), or set `OPTIMAX_DEFAULT=on` for this environment.

## Before you start

- Your client must support plugin marketplaces. Catalog resolution and host installation are separate steps, so always check the installed version afterwards.
- Python 3.9 or newer must be available as `python3`. The hooks and the controller scripts run with it. Only the context stack tool needs Python 3.11 or newer, and only to edit Codex and LeanCTX TOML files. On an older Python those commands refuse before they record anything and print the exact command to re-run (the `rerun` key with `--json`) under `python3.13`, `3.12` or `3.11`.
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

Claude Code auto-discovers the plugin's four hooks, so there is nothing to trust. If a skill or command is missing after install, start a new session: a skill added while a session is running is not registered in that session.

Limit: the verification runs on Claude Code loaded the plugin archive for a single session only. They do not establish a persistent marketplace installation through the commands above. See [what has been tested](what-is-optimax.md#what-has-been-tested).

## Codex

Run these in your shell:

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

Expected result: the plugin list includes Optimax. Confirm that it reports version 0.7.6 (see [check the installed version](#check-the-installed-version)).

### Trust the hooks in Codex

Optimax ships four read-only hooks: `SessionStart`, `PreToolUse` (the dispatch guard), `UserPromptSubmit` (the review prompt check) and `Stop`. Codex trusts plugin hooks by content hash and silently skips any hook you have not trusted. Without this step a standing default never loads, the dispatch guard checks nothing and the `Stop` hook does nothing.

1. Start a new Codex session after you install or upgrade. Codex shows a "Hooks need review" prompt at startup. In a live test on Codex CLI 0.173.0 it offered to review the hooks, to trust all and continue, or to continue without trusting.
2. Review the hooks and trust each Optimax hook. In `/hooks` they can show as `Unnamed hook`. Tell them apart by their source, `Plugin - optimax@alo-labs-codex`, and by their event and matcher.
3. Start a new session after you trust them. In-session `/hooks` can show a hook as Trusted while the running session still refuses it.

You do this after installing, and again after every Optimax upgrade. Codex keys the trust to the plugin version as well as the hook's content, so an upgrade resets it even when `hooks/hooks.json` is byte-identical. Editing any file in the plugin does the same. Codex does not run a modified hook and prints no warning, so Optimax does not auto-activate, and helper dispatches are not checked, until you trust the hooks again and start a new session. The verified trust keys are:

- `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` for the `SessionStart` hook.
- `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` for the dispatch guard.
- `optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0` for the `UserPromptSubmit` hook, which 0.7.6 added to check review prompts (this key is confirmed live on Codex CLI 0.173.0).
- `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0` for the `Stop` hook, which 0.7.6 added.

If the plugin came from another marketplace, replace `alo-labs-codex` with `<marketplace>` in each key. Claude Code needs no re-trust.

### Check that the guard runs

After `on`, the controller prints `guard_trust` and a required self-test step. Spawn one helper named `ox_guard_selftest`. In a guarded on session, expect a denial starting `Optimax guard active (0.7.6)` that names the script that ran. No helper starts, and the denial confirms only this `PreToolUse` call. If the helper starts, check `OPTIMAX_GUARD`, `OPTIMAX_AUTOACTIVATE`, the enabled session and project root, and hook delivery before diagnosing trust. `guard_trust` is `untrusted` when Codex's `config.toml` has no entry for the hook, `unverified` when an entry exists (only the self-test proves it runs) and `unknown` when the file cannot be read. It is never `trusted`. Codex `prepare` reports `guard_trust: unverified` when an entry exists, without the approval notice; the entry alone does not prove the guard ran.

### Your user id

Optimax names your ledger after a stable user id: `model-perf/<user>-model-perf.csv`. Optimax usually resolves it automatically. After `OPTIMAX_USER`, it tries the one ledger that already holds this session, the project's saved id, a valid project or user activation record, then it can find it from your GitHub or GitLab login (the GitHub CLI login (`gh auth login`), a global git `github.user`, or the GitLab CLI login (`glab auth login`)) already on your machine, lowercases it, and remembers it for the project in `.git/optimax/identity.json`, which is never committed. It reads local files only, with no network, no token, and never your git `user.email`, `user.name` or OS user name. If it resolves no id, the agent asks you once. If the detected login matches no ledger and there is other unsynced history, it may ask you to choose between continuing an existing ledger and starting a new one. To choose the ID yourself, set `OPTIMAX_USER` or pass `--user`; use `on --user <id> --pin-user` to replace the project's saved ID. The controller allows about 5 seconds for the git lookup; `SessionStart` allows 0.5 seconds. On a git timeout the resolver ignores GitLab candidates, and if no ID resolves the prompt says git was too slow. On Codex, the agent shell inherits the environment of the Codex app-server daemon, not of your terminal, so an `OPTIMAX_USER` set in a terminal may not arrive. Use the id the hook context names, pass `--user <id>` to the controller, or let `on` save the project's id. The hook and the agent's shell can differ in other variables too, such as `OPTIMAX_DEFAULT`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME`, and `shell_environment_policy.set` in the Codex config reaches only the shell, never the hooks. A default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is then applied with the plain `on` command the hook prints; save a default with `on --scope project` or `on --scope user` to make both sides see it. When Optimax has to ask for an id it uses the host's own question interface, runs no `gh api` or other network call, and never offers your OS login name.

Then use Optimax in the conversation:

```text
$optimax status
$optimax on
```

Use `$review-ladder` and `$context-stack` for the bundled skills once Codex has discovered them.

## Check the installed version

The version you installed can differ from what the catalog advertises, so check it:

- Codex: run `codex plugin list --json` and look for `optimax` at 0.7.6.
- Claude Code: run `claude plugin list`, or check the plugin manager of your client.

If the version is older than 0.7.6, [update](#update) before following these pages. The `Stop` hook, the guard on follow-ups and the guard self-test arrived in 0.7.6, and the dispatch guard itself in 0.7.5. The context stack and team sync behavior described here arrived in 0.7.0, and the routing policy in [how routing works](how-routing-works.md) is policy v7, introduced in 0.7.6.

## Update

1. Upgrade the plugin:
   - Claude Code: run `claude plugin marketplace update alo-labs`, then `claude plugin update optimax@alo-labs`.
   - Codex: run `codex plugin add optimax@alo-labs-codex`. Do not rely on `codex plugin marketplace upgrade`: it can say up to date while the installed plugin is old.
2. Check the version as described above.
3. Start a new session. A running session does not register skills or hooks that arrived with the upgrade.
4. In Codex, trust the hooks again at the "Hooks need review" prompt. Trust all four, including the `UserPromptSubmit` and `Stop` hooks that 0.7.6 added. Turn Optimax on (`$optimax on`) or confirm `session_state: on` (a standing default may already have applied it), then run the guard self-test. Codex resets the trust on each upgrade even when the hook file is unchanged, and prints no warning. Until you trust them, Optimax does not auto-activate and the dispatch guard does not run.
5. If you used Optimax 0.5 or 0.6, follow [upgrading from 0.6](upgrading-from-0-6.md).
6. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. A ledger created by 0.7.6 starts on v7 even before any adoption row, so versions before 0.7.6 cannot read it either. Update every machine and thread that shares a synced ledger before any of them adopts v7.

## Headless runs and auto mode

In `claude -p` and in auto mode, the host can deny the controller command. Without a standing default ON, Optimax then stays off without a prompt; under a standing default ON with a recorded user id a denied `on` leaves the session unset, the guard denies every helper dispatch from the root (escapes included), and a nested or inherited-cwd dispatch is not judged against the standing default, and Stop blocks once, and the deny's `on`/`off` commands are the denied ones. The way out is that allow rule or `OPTIMAX_AUTOACTIVATE=0` (or `OPTIMAX_GUARD=0`) in the hook environment. Allow the controller scripts with a permission rule such as `Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)`. Replace `<plugin>` with the installed plugin directory. Optimax prints each command on its own, never joined with `;` or `&&`, so one rule matches them. The rule was run live in December 2026 in `claude -p`: it let a single `python3 -I -B <plugin>/skills/optimax/scripts/...` command through. It does not cover a call that joins commands with `;` or `&&`, a call with a heredoc, or any other command; the host still denies those. In a headless run use one command per call, with no heredoc and no `;`, and fill in the one-line `--json` templates that `on` and an on-session `status` print (`prepare_json_template`, `prepare_advisor_json_template` and `assess_json_template`) instead of the heredoc forms. In auto mode the host can also block the reads that the activation instruction audit makes; that is a host limit, and the agent should say which reads were blocked.

## If something goes wrong

- The hook never loads in Codex: see [troubleshooting](troubleshooting.md#the-hook-does-not-load-in-codex).
- The version is not what you expected: see [troubleshooting](troubleshooting.md#version-mismatch).
- You want it in cloud sessions: see [cloud sessions and Claude Projects](cloud-and-projects.md).
- You want the full repository install notes: [INSTALL.md on GitHub](https://github.com/alo-exp/optimax/blob/main/INSTALL.md).
