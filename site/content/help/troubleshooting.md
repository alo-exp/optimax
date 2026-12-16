---
title: Troubleshooting
summary: Fixes for the hooks not loading in Codex, a helper dispatch or a stop blocked by an Optimax hook, a policy that will not turn on, a status of off, refused sync, failed verify checks and version mismatches.
order: 40
group: Troubleshooting
keywords: [troubleshooting, dispatch guard, pi gateway, hook, codex hooks, status off, auto-activation, sync refused, omniroute, verify, version mismatch, blocked]
---

Start with `status`. It tells you what applies in this session and why, and most problems below show up there.

```text
/optimax:optimax status
```

```text
$optimax status
```

The fields to read are `session_state` (`unset`, `on` or `off`), `source`, and `activation`, which has the standing default that applies, its source, and a list of `reasons`.

## The hook does not load in Codex

Symptom: you set a standing default but new Codex sessions do not start with Optimax on, or `status` shows `unset`.

1. **Trust the hooks.** Start a new Codex session. At startup Codex shows a "Hooks need review" prompt. Review the hooks and trust all four Optimax hooks: the `SessionStart` hook (`optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`), the `PreToolUse` dispatch guard (`optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`), the `UserPromptSubmit` review prompt check, added in 0.7.6 (`optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0`, confirmed live on Codex CLI 0.173.0) and the `Stop` hook, added in 0.7.6 (`optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`). Codex trusts plugin hooks by content hash and plugin version and silently skips ones you have not trusted, so there is no error message. In `/hooks` the Optimax hooks can show as `Unnamed hook`.
2. **Start a new session after you trust them.** In-session `/hooks` can show a hook as Trusted while the running session still refuses it.
3. **Re-trust after every upgrade and after any edit.** An Optimax upgrade resets the trust, even when the hook file is unchanged. Editing any plugin file also marks the hooks modified, and Codex then stops running them in an open session. Trust them again and start a new session.
4. **Run the guard self-test.** After `on`, spawn one helper named `ox_guard_selftest`. In a guarded on session, expect a denial starting `Optimax guard active (0.7.6)` that names the script that ran. It confirms only this `PreToolUse` call. If the helper starts, check `OPTIMAX_GUARD`, `OPTIMAX_AUTOACTIVATE`, the enabled session and project root, and hook delivery before diagnosing trust.
5. **Check the version.** Optimax 0.3.0 shipped a root `plugin.json` that made Codex ignore the hook. 0.3.1 and later removed it. Make sure you run 0.3.1 or later, ideally 0.7.6. See [version mismatch](#version-mismatch).
6. **Check `python3`.** The hook runs `python3`, and it needs Python 3.9 or newer. If your system has none on its path, the hook cannot run.
7. **Check the sandbox.** In a read-only sandbox the ledger write fails and the session stays off.
8. **Start a new session** after changing any of these.
9. **See whether context was injected.** Codex logs do not show hook exit codes, but session files under `~/.codex/sessions` record the context that was injected.

If it still does not load, add this line to your own `AGENTS.md`. Optimax never writes it for you, and it acts only when `status` shows the session state is unset:

```text
At session start, run `python3 -I -B <plugin-root>/skills/optimax/scripts/activation.py resolve --root <project root>`; if `default` is `on`, run the controller `status` and, only if it shows session_state unset, follow the explicit `$optimax on --source <resolved source> --platform codex` flow (instruction audit, recommendation, disclose the source); otherwise do nothing.
```

Replace `<plugin-root>` with the installed plugin folder and `<project root>` with your project folder. You can always turn it on by hand with `$optimax on`.

## A helper dispatch was denied by Optimax

Symptom: in a session that is on, Claude Code or Codex refuses to start a helper, or to send a message to one, and the message says the helper needs a run marker from Optimax.

The dispatch guard is a read-only hook, added in 0.7.5. It denies a helper dispatch (Claude Code `Agent` or `Task`, Codex `spawn_agent`) in a session that is on, unless the helper has a prepared run marker. Its message starts with `Optimax dispatch guard: expected policy stop, not a crash.` Claude Code shows that text after its own `PreToolUse:Agent hook error:` prefix. It is a policy stop, not a fault.

On Claude Code, the brief needs one of these lines. The line must be exactly the text shown, on a line of its own, with no list mark, quote, bold or other text, and not inside a code fence. Use one marker per brief:

- `optimax-run: <run_id>`, for a run that `prepare` reserved for this helper in this session. `prepare` returns the line as `brief_marker`.
- `optimax-run: unscored (review|research|native)`, for a helper outside adaptive scoring. `controller-error` is no longer an escape on Claude Code (0.7.6): a brief with it is denied, and the deny prints the `off` and `doctor` commands. Pick the category that fits. `research` and `native` are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). An edit-capable agent type must be prepared.

The Agent call's own `model` and `effort` are checked when the call carries them. A `model` of another family is denied with `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>).`, and an `effort` that differs is denied with `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for effort <effort>. Pass effort: <effort> (and model: <family>).` An absent field allows. A call that picks its model only through a pinned agent type is not read, and the receipt at `assess` is the backstop.

On Codex, the brief is encrypted to hooks, so the guard reads the task name instead. The last `/`-segment of the task name must be one of these:

- The `task_name_marker` that `prepare` returns, which is `ox_` plus the first 12 hex characters of the run ID, with an optional `_label`, for example `ox_1a2b3c4d5e6f_tests`.
- `ox_unscored_review` or `ox_unscored_research`, with an optional `_label`, for a helper outside adaptive scoring. `ox_unscored_research` is refused for an `agent_type` of `worker`. Codex has no `native` escape and no `controller_error` escape. If the controller is broken, run `off`.

There is no fallback on model and effort: a Codex spawn with no usable task name is denied. With a valid token, the guard compares readable spawn `model` and `reasoning_effort` values with the reservation. For a mismatch, pass the settings from the denial with the same token. Omitted or unreadable settings are not proof of a match; check the receipt for actual settings.

To fix it:

1. Read the specific cause immediately after the banner. If the denial gives a correction for a usable reservation, reuse that reservation. Otherwise run `prepare` in an earlier step, not in the same batch of tool calls as the dispatch. For a fresh reservation the denial gives a one-line `prepare --json` command; on Windows that form is PowerShell only, so in another shell use a request file instead.
2. Copy the `brief_marker` line from its output into the brief, or name the Codex task with its `task_name_marker`.
3. Dispatch the helper again.

A helper that starts other helpers is guarded the same way. It must run `prepare` itself and pass the markers on. Its denial text is addressed to a helper and never suggests `off`.

Check host completion before messaging: steer a live helper, or assess or abandon a finished helper before preparing rework. From the root, the guard denies a `SendMessage` (Claude Code) or a `followup_task` or `send_message` (Codex) to a helper whose run is assessed or abandoned, when it can match the target. The follow-up denial does not suggest `off`: give the newly prepared helper the files and the previous report.

The message can also say that the run ID is unknown in this ledger, that it belongs to another session, that it was prepared for claude, not codex (a Codex task name that copies a Claude run), or that it is stale because the session was turned on again after `prepare`. For a stale run, or one that is already assessed, prepare a new run. For a bare marker, add the category. A marker that is not a run ID is refused too. A message that mentions a damaged ledger names `doctor` and `off`: see [a damaged ledger](#a-damaged-ledger).

The guard has limits:

- It allows dispatch for an explicitly off session, an unreadable or very large ledger, or a scan of more than 256 ledgers or more than 1.5 seconds. But an unset root session that no ledger holds is denied when the standing default is `on` with a recorded user id: activate the session or turn it `off`. An unreadable ledger or exhausted scan is treated as seen, not as an unset session for this exception. A session turned on or off only in a ledger left at a subdirectory or linked worktree by an older controller is treated as unset at the primary checkout (the guard looks only at the primary checkout) and can be denied under a standing default until it is turned on or off again there; close that ledger's runs with `--exact-root`.
- It does nothing until the host has trusted the hook. See [the hook does not load in Codex](#the-hook-does-not-load-in-codex).
- It cannot tell when one run ID is used for two dispatches, and it cannot stop the orchestrator from doing helper work itself.
- On Claude Code the guard cannot bind a helper's role or tier at dispatch. It checks the call's `model` and `effort` only when the call carries them. The receipt you submit at `assess` is the backstop.

To turn the guard off, set `OPTIMAX_GUARD=0` in your environment. `false`, `no` and `off` also work. That turns off every check, the review checks included. The kill switch `OPTIMAX_AUTOACTIVATE=0` turns off only the dispatch rules and the `stop` hook: the review checks stay on under it. Either way the session stays on.

## Claude Code or Codex will not stop

Symptom: the host tries to end the turn and Optimax blocks the stop once, listing runs that `prepare` reserved.

This is the `Stop` hook, added in 0.7.6. While the session is on, it blocks once per Stop chain if prepared runs are neither assessed nor abandoned. Its message lists up to four runs and gives the receipt, `status` and `abandon` commands. The Stop command uses `--agent-id` for a uniquely identified Claude helper and `--no-helper-id` when no helper can be identified; supply the known helper ID instead whenever available. For each run:

- Once the helper finishes, get its receipt and build one `assess --json` command using `assess_json_template` from `status`. Fill in the run ID, score, verification decision, effective model, effective effort and execution ID. See [session controls](session-controls.md).
- For any run that will not be scored, use `abandon`. If a finished helper has no recoverable receipt, report requested-only attribution and pass the known helper ID (`--agent-id` on Claude Code or `--task-name` on Codex). Use `--no-helper-id` only if the helper cannot be identified; on Claude Code it records no agent ID to match and cannot block follow-ups by helper ID, but on Codex a root message whose target carries the run's reservation token can still be denied. Abandon closes the run as unscored and does not cancel a live helper.
- If a helper is still running, follow the host-specific guidance in the Stop message.

The hook does not block again in the same Stop chain. It does not block while a background subagent is running, when the sender is a nested helper, or when the ledger is damaged. Codex honours a `Stop` block (confirmed live, December 2026), but its `Stop` payload has no key that says a helper is still running, so there the message ends with: if a helper is still running, wait for it to finish, then get its receipt and assess it.

## A damaged ledger

Symptom: a controller command stops with an error that names a ledger file, a row, a line and a reason.

1. Run `doctor`. It reads the ledger without a lock, writes nothing, and says whether the ledger is healthy and where the first bad row is.
2. If `doctor` reports a valid committed copy, use the printed `restore_command`: `git -C <root> restore --source=HEAD --worktree -- <ledger>`. It restores from `HEAD` and leaves the index unchanged. `doctor --repair` refuses in this case. Otherwise `doctor --repair` keeps the longest valid prefix after saving the original as `<ledger>.corrupt-<time>`. If there are no valid rows to keep, it refuses without changing the file: move it aside or restore it from git history or a backup. If the ledger came from a newer Optimax, upgrade instead of repairing.
3. If you only need the session off, run `off`. It works on a damaged ledger whose header is intact. It saves the original as `ledger_backup` (`<ledger>.corrupt-<time>`), cuts the file before the first row that does not validate (or after the last row that parses, when the end of the file cannot be read). It records a new off event only when the retained state needs one: a torn tail after a prefix that already has the session off appends no new event, so `changed` is false and `ledger_repaired` reports the repair on its own. A damaged first row is only appended to. An unsupported or corrupt header means `off` cannot be recorded: when `doctor` says the committed git copy is valid, run `git -C <root> restore --source=HEAD --worktree -- <ledger>`; otherwise move the ledger aside or restore a backup, then run `off` again.

## The effort was silently dropped through Pi or OmniRoute

Symptom: a helper run with `pi -p --thinking xhigh` shows `thinkingLevel: "high"` in Pi's log, or the gateway's request log has no `effort=` for it.

Preflight checks the model in `~/.pi/agent/models.json`. For a level other than `off`, the entry must have `reasoning: true`. The model's `compat.supportsReasoningEffort` overrides the provider's; otherwise the model inherits the provider setting. An explicit `false` blocks the effort; unset support is unknown, not a preflight failure. In `thinkingLevelMap`, `null` hides that level. Ordinary levels use their own name unless mapped to a string; `xhigh` and `max` need a string mapping to opt in. An alias ending in `-xhigh` does not set the effort. Preflight checks configuration; it does not prove what the gateway received. Look for that evidence in the gateway request log.

Fix: run `python3 -I -B <plugin>/skills/optimax/scripts/receipt.py pi-preflight --provider PROVIDER --model MODEL_ID --thinking LEVEL`. Exit 7 names the reason and lists models that can send the effort. Dispatch with the exact model id and `--thinking`, and keep the Pi session so `receipt.py pi` can report it afterwards. Exit 4 from `receipt.py pi` means the effort was not sent or cannot be attributed to this session.

## Other controller messages

- **`waiting for the project lock...`** Another controller command holds the project lock. The command retries and gives up after 15 seconds. Set `OPTIMAX_LOCK_TIMEOUT` (1 to 120 seconds) to change that.
- **`root_normalized_from` and `stray_ledger`.** The controller works on the primary checkout, so a subdirectory or a linked worktree is normalised. If `stray_ledger` appears, an earlier run left a ledger at the other path. Rerun `assess` or `abandon` with `--exact-root --root <that path>` to close its runs.
- **`stray_ledger` for a worktree that carries the committed ledger.** A ledger at the given path that is only a prefix of the primary checkout's ledger holds nothing the primary lacks, so it is not reported. `sync` or `reconcile` run from a linked worktree can add `linked_worktree_note`: the session's ledger lives in the primary checkout, so rerun with `--root` set to it.
- **A second user is refused.** Another user's ledger in this project already holds this session. Use that user's id, or pass `--allow-second-user` if you mean it.
- **`--user auto` found no user id.** Optimax could not resolve an ID. If no ID resolves after a git timeout, the prompt says git was too slow to read `github.user`. The controller gives git about 5 seconds; `SessionStart` gives it 0.5 seconds. On a timeout the resolver ignores GitLab candidates even if a GitLab ID matches a ledger. Set `OPTIMAX_USER` or pass `--user` with your stable ID, not a guess based on ledger filenames. Ask the user for their Optimax user ID and follow the printed command. An `on` refusal offers `on --user <your-id> --platform <claude|codex>`; a `status` retry remains read-only.
- **`--user auto` needs a choice.** The detected login matches no ledger and the project has unsynced history under another ID. Choose whether to continue that ledger or start a new one, then run the `on --user ...` command the message prints. The choice is remembered. To change the project's saved id later, run `on --pin-user` (with `--user <id>`), or delete `.git/optimax/identity.json` (`.optimax/identity.json` outside a git checkout).
- **Wrong user id detected.** Check `activation.py user --root <project>`: it prints `user_id` and `source`. It skips the git `github.user` lookup (it never starts git), so when the id would come from `git config github.user` it reports none, even though the hook and the controller would find it. Controller `status` instead reports `user` and `user_source`. A non-`auto` `--user` takes precedence over `OPTIMAX_USER` for that controller invocation; `OPTIMAX_USER` takes precedence during automatic resolution. `on --user <id> --pin-user` replaces the saved id. Optimax never uses git `user.email` or `user.name`.
- **`assess` refuses.** A run that is already assessed is reported first: `run <id> is already assessed (score S, verified true or false, <time>); nothing recorded`. Assessing it again with the same result is accepted and changes nothing; a different result is refused with `nothing recorded` too. A missing receipt field is named with the `receipt.py` command to run: the line lists every missing field and says which of them the receipt supplies. When only receipt fields are missing it reads `assess needs ... from the helper's receipt: <command>`. The receipt command uses the launching session, not the session submitting the assessment.
- **A finished helper was not scored.** `assess` with `exclusions` that list `session_disabled_or_changed` means the session was turned off, or off and on again, after the run was prepared: the run is recorded but never scored. Tell the user. A finished helper with no recoverable receipt should be reported with requested-only attribution and closed with `abandon`, not assessed with invented receipt fields. An assessment recorded with `verified` false adds `unverified_notice`; `status` lists these runs as `unverified_runs` (with `unverified_runs_count`). They do not count toward model choice. Use the `receipt_command` that `prepare` printed for that run to find the receipt. If it is lost after turning off or moving to a new session, do not turn the session back on just to fetch a template: submit `assess` without the receipt fields, and the refusal names the receipt command built from the run's own session, run token and launch time.
- **A message to a finished helper was allowed.** The guard denies a follow-up when it can match an assessed or abandoned run. Until a run is closed, the guard cannot tell a finished helper from a running one and allows the message. Check host completion before messaging; resuming a finished helper can make its receipt unusable.
- **Pending run notices.** `pending_runs` lists runs that are not assessed. `pending_runs_now_ineligible` and `stale_runs` list runs prepared before the session was turned off, which `assess` now records as ineligible.
- **No `OPTIMAX_USER` in a Codex session.** The Codex agent shell inherits the environment of the Codex app-server daemon, not of your terminal. Use the id the hook context names, pass `--user <id>`, or let `on` save the project's id. If the daemon runs with another home folder, it also may not see your `gh` login.
- **The controller command is denied in `claude -p` or auto mode.** Allow the scripts with a permission rule: see [install](install.md#headless-runs-and-auto-mode). The rule covers one script command per call. A call with a heredoc, a `;` or `&&` is still denied, so use one command per call, with no heredoc, and the one-line `--json` templates (`prepare_json_template`, `prepare_advisor_json_template`, `assess_json_template`); on Windows the one-line templates are PowerShell only, so in another shell use a request file instead. In auto mode the host can also block the instruction-audit reads; that is a host limit.
- **The Codex hook and the agent's shell disagree.** `shell_environment_policy.set` reaches only the agent's shell, never the hooks, and `OPTIMAX_DEFAULT`, `OPTIMAX_USER`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME` can differ between them. If `on --source auto:env` is refused (`OPTIMAX_DEFAULT is not set to on here`), run the plain `on` command the hook prints, or save a default with `on --scope project` or `on --scope user`.

## The policy does not activate

Work through these in order.

1. **Run `on` by hand.** `/optimax:optimax on` or `$optimax on`. If that works, the issue is with the automatic default.
2. **Is the plugin loaded?** If the command or skill is not found, start a new session. A skill added while a session is running is not registered in it.
3. **Is there a default?** Check with `python3 -I -B skills/optimax/scripts/activation.py resolve --root <project>` from the plugin folder, or read `activation` in `status`. No default means Optimax stays off. Set one with `on --scope project` or `on --scope user`.
4. **Is the kill switch set?** `OPTIMAX_AUTOACTIVATE=0` stops every default. Unset it. The reason shows as `kill_switch`.
5. **Is the project default invalid?** An invalid project default blocks the lower layers instead of falling through. See the table below.
6. **Did the model skip the check?** The startup hook only gives the model context. It cannot enable a session. If the model ignores it, the session stays off. Run `on` yourself.
7. **Is it a cloud session?** Your home folder does not persist there. See [cloud sessions](cloud-and-projects.md).
8. **Is the folder read-only?** The ledger must be writable.

These are the `reasons` you may see in `activation`:

| Reason | Meaning | Fix |
| --- | --- | --- |
| `kill_switch` | `OPTIMAX_AUTOACTIVATE=0` is set | Unset it |
| `reconfirm_required` | The default was saved under an older activation policy | Run `on --scope project` or `--scope user` again |
| `corrupt_pref` | The saved default file is damaged | Replace it with `on --scope` or remove it with `clear-default` |
| `foreign_pref` | The project default was copied from another checkout, moved with the project, or is owned by someone else | Run `on --scope project` here, or `clear-default` |
| `user_mismatch` | The default belongs to a different user ID | Set the default again as the right user |
| `unsafe_user_id` | The user ID is not a safe single file name | Use a different stable ID |
| `corrupt_team`, `team_symlink` | `.optimax/team.json` is invalid or a symbolic link | Fix the file. It never affects activation, only suggestions and sync |

## Status shows off or unset

`session_state` comes from the latest event for this session in the ledger. Read the resolved standing default separately in `activation.default`:

| Session event | Standing default | `session_state` |
| --- | --- | --- |
| No session event | `on` | `unset` |
| No session event | `off` | `unset` |
| Explicit session `off` | `on` | `off` |

A standing default is not a session event. If the session says `unset` and you expected it to turn on automatically, check `activation.source` and `activation.reasons`. Run `on` to enable this session, or use `on --scope project` to set a project default. `status` never turns anything on and never writes.

## Auto-activation is refused

Starting a session through a default uses `on --source auto:project`, `auto:env` or `auto:user`. It is refused, and writes nothing, when:

- `activation.py resolve` does not report a default of `on` with that same source.
- The default records a user ID that differs from the one you are running as. The model also checks the ID against your trusted identity and does not activate on a mismatch.
- The session already has an `on` or `off` state. An explicit state always wins over a default.

Fix the default (see the reason table above) or simply run `on` yourself.

## Sync refusals

`sync` reports a `status` and a list of `reasons`. A status of `refused`, `commit_failed` or `push_failed` returns exit 1.

### When sync is simply off

These come back as `disabled` with `sync_disabled` first, then details:

| Reason | Meaning | Fix |
| --- | --- | --- |
| `kill_switch` | `OPTIMAX_AUTOACTIVATE=0` | Unset it |
| `sync_off` | `OPTIMAX_SYNC=0` | Unset it if you want to sync |
| `team_sync_required` | `OPTIMAX_SYNC=1` with no committed team setting | Commit `.optimax/team.json` with `"sync":"on"` |
| `team_sync_off` | The team file says `"sync":"off"` | Change it and commit |
| `team_not_committed` | The team file is not committed in `HEAD` | Commit it |
| `team_modified` | The team file differs from the committed one | Commit or revert the change |
| `team_symlink` | The file or `.optimax` is a symbolic link | Replace it with a regular file |
| `team_unverified` | The folder is not the git top level, or git could not verify it | Run from the git top-level folder |
| `corrupt_team` | The team file does not match the strict format | Fix the format (see [team sync](team-sync.md)) |
| `invalid_env_sync` | `OPTIMAX_SYNC` has a value Optimax does not accept | Unset it or set it to `0` |
| `sync_consent_ignored` | An old 0.4.0 or 0.5.0 consent file is present | Ignored. `clear-default` or `off --scope` removes it |

`activation.py resolve` never runs git, so it always shows a team `"sync":"on"` as `team_unverified`. Read `status` instead.

### When sync refuses to run

| Reason | Meaning | Fix |
| --- | --- | --- |
| `session_not_on` | The session given to sync is not on | Run `on` if you want to enable the session |
| `root_not_primary_checkout` | The root given is a plain subdirectory, not a checkout root | Use the checkout root named in the error |
| `detached_head` | Git is on a detached HEAD | Check out a branch |
| `default_branch` | You are on the remote's default branch | Work on a thread or feature branch |
| `protected_branch` | The branch is `main`, `master`, `trunk`, `release/*` or matches `OPTIMAX_SYNC_PROTECTED` | Use another branch |
| `default_branch_unknown` | The default branch could not be determined | Without push, run `git remote set-head origin --auto`. With push, the remote must be reachable |
| `ledger_invalid` | The ledger failed validation | Do not edit it by hand. See [your data](your-data.md) |
| `hooks_overridden` | Hook settings come from a place sync cannot trust (command-line configuration, or a custom global git config file) | Remove that override |
| `merge_in_progress` | A merge is in progress without a ledger conflict | Finish the merge first |
| `commit_failed` | A commit hook or the commit itself failed. The hook output is in `detail` | Fix what the hook reports. Sync restores your previous ledger |
| `push_rejected` | The remote or a push hook rejected the push. It is not retried; a successful local commit remains | Read `detail` and fix the rejection before retrying. For a ledger conflict see [team sync](team-sync.md#fix-a-pull-request-that-conflicts-in-the-ledger) |

If `sync` reports `nothing_to_commit`, check `reasons`. A reason of `"nothing_to_commit"` means the existing ledger had no changes to commit. If no ledger exists, the relevant fields are `{"status":"nothing_to_commit","reasons":["no_ledger"]}` for `sync` and `{"status":"no_ledger","reasons":["no_ledger"]}` for `reconcile`. Both missing-ledger results exit 0.

`merge_resolved` means sync resolved a ledger conflict for you and you must finish the merge with `git commit --no-edit`. Sync never bypasses hooks and never force-pushes.

## Verify failures

`stack.py verify` exits nonzero on any failure. Run `doctor` first to see the repair plan without changing anything:

```sh
python3 -I "$S" doctor
```

Here `$S` is the path to the stack tool, as set in [context stack](context-stack.md#start-the-skill). Common results:

| Check | Meaning | Fix |
| --- | --- | --- |
| `retired-wiring` (fail) | RTK or Context Mode is still wired | Run [the retire steps](upgrading-from-0-6.md). It is a warning only when the registration is project-scoped |
| `leanctx-no-shell` (fail) | A LeanCTX shell tool is exposed | After reviewing the plan and approving the change, run `wire --tools leanctx --yes --opt-in repair_tool_config` |
| `leanctx-rules-injection` (fail) | LeanCTX rules injection is still on | Run `wire --tools all --yes --opt-in repair_tool_config` |
| `instruction-leanctx-block` (warn) | LeanCTX's marked rules block is still in `CLAUDE.md` or `AGENTS.md` | Same `repair_tool_config` wiring removes it |
| `leanctx-hidden-tools` (warn) | Host settings still hide LeanCTX's execute, search or fetch tools | Run `wire` with `repair_tool_config` after retiring Context Mode. Also check the environment variables and settings named in the check output |
| `leanctx-telemetry` (warn) | LeanCTX telemetry is on | Add the `telemetry_off` opt-in, or accept the warning |
| `leanctx-execute-languages` (warn) | `ctx_execute` with `python` or `javascript` returns `[BLOCKED]` because LeanCTX's approval prompt cannot be shown | Use `language=shell`, or opt in with `wire --tools leanctx --yes --opt-in leanctx_execute_languages` and accept that the code then runs as you without a per-call approval. Accepting the warning is fine |
| agentmemory health fails | The server is not healthy | Read the log tail the check prints. If it shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, allow `api.workers.iii.dev` or set `AGENTMEMORY_WORKER_BIN_DIR` to a folder with executable `state` and `http` workers |

Other things to know:

- Naming `rtk` or `context_mode` to any stack command other than `retire` and `status` exits with status 2 and points to `retire`.
- Without a terminal and without `--yes`, a changing command prints the plan and exits 2. Add `--yes` and an explicit `--tools` list.
- Verify cannot see whether Codex trusts your hooks. After any change to `~/.codex/hooks.json`, trust the changes in `/hooks`.

## Moved or copied project

The ledger is bound to the project path it was created in, so ordinary commands fail closed after you move or copy a project. A ledger that is committed in git is bound to its repository instead, so a fresh clone at another path loads without any step.

- **Standing default:** a moved or copied project default is ignored (`foreign_pref`). Run `on --scope project` at the new location, or `clear-default`.
- **Ledger:** only if you moved the project on purpose, verify the old and new locations yourself and stop any controller still using the old one. Then the controller's `relocate` command takes a small file containing `{"from_root":"/verified/previous/canonical/root"}`. It appends a binding and rewrites nothing. It cannot tell whether a copy is really the same project, so you must be sure first. Ask your agent to run it. When the ledger refuses to load for this reason, the error names the bound root and prints the exact `relocate` command. Older Optimax versions cannot read a relocated ledger.

## The ledger will not load or save

The controller refuses to write when it cannot validate the ledger, resolve your identity or lock the project. It reports the exact blocker and does not create a second score file. Common causes are a read-only folder, a user ID that is not a safe file name, a ledger that was edited by hand, or on Windows an unwritable `~/.optimax/locks` folder. Controllers sharing a project on Windows must use the same user profile, and network file systems are unsupported.

## Optimax says it is blocked

Optimax reports a blocker instead of working around it. Common ones:

- **No eligible Advisor can be called.** The dependent plan or design is left unfinalized until one can. This happens when your account or surface cannot choose the Advisor's model and effort, or access is missing.
- **A rung is unsupported.** For adaptive routing Optimax skips upward to the next supported rung. For a fixed Review Ladder rung it blocks that rung and never substitutes.
- **An instruction file conflicts.** The audit found something in `AGENTS.md` or `CLAUDE.md` that restricts models, delegation or score storage. Only the affected work is blocked. Review that instruction.
- **Capacity or quota.** The work is queued or replanned. It does not move to the Orchestrator on its own. If you want the Orchestrator to do the work itself, you must say so explicitly.

Read the stated blocker first. It names what to grant or change. Some blockers come from limits that Optimax cannot get past, such as a model your host or plan does not offer. See [what Optimax cannot do](limits.md).

## A Codex review prompt did nothing, with no message

Symptom: a review prompt in `codex exec` ends at once with no answer and no error, and the model never ran.

The review prompt check blocked it because the prompt has an invalid `optimax-stack:` line, or no line while review tools are listed; a missing or unusable stack manifest permits omission without denial, but a present line must be valid and set `agentmemory=off`. This was confirmed live on Codex CLI 0.173.0. The interactive Codex TUI shows `Blocked by hook` with the reason, but `codex exec` (also with `--json`) shows the reason nowhere. Add the stack line to the prompt, as in the [review ladder page](../docs/review-ladder.md), and run it again. For a headless Codex review run, check the stack line before you start.

## Version mismatch

Installing from the catalog and installing in your host are separate steps, so the loaded version can differ from what you expect.

1. Check the installed version: in Codex, `codex plugin list --json`. In Claude Code, use your client's plugin manager.
2. Update through your host's plugin commands. See [install](install.md#update).
3. Make sure only one copy of Optimax is loaded. A second standalone copy can conflict with the plugin.
4. Start a new session.
5. Remember compatibility between versions. Older controllers (0.3.0 to 0.5.0) cannot read a relocated ledger. They read a `team.json` with a `sync` key as invalid, which does not change their activation.

## Still stuck

Open an issue on the [Optimax repository](https://github.com/alo-exp/optimax/issues) and include the `status` output, your host and its version, and the plugin version.
