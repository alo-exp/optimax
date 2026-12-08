# Session commands and standing defaults

## Session and controller commands

Replace the example paths and identifiers with the canonical primary project root, the actual safe stable user ID established under [the policy](../policy.md), and the host's trusted session ID. Do not copy a sample user identity into a real ledger. `--user` is optional since 0.7.6: leave it out (or pass `--user auto`) and the controller resolves the id itself, as [User id](controller-input.md#controller-commands-added-in-076) describes; the examples below keep `--user ACTUAL_USER_ID` to show the explicit form. The bare `$optimax` invocation in Codex or `/optimax:optimax` in Claude Code maps to `on`; `off` and `status` map to the matching commands. Running `status` alone does not enable the policy.

Every script call in these references uses one prefix, `python3 -I -B`. `-I` isolates the run from the working directory and from environment settings, and `-B` stops Python from writing `__pycache__` into the plugin folder. Each script also sets `sys.dont_write_bytecode` itself, so a run writes no `__pycache__` there even without `-B`. The developer test command in the last section is the only exception.

```sh
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform codex --complexity low on
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform claude status
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID adopt-policy
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID prepare - <<'EOF'
{...the prepare request as one JSON object...}
EOF
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID assess - <<'EOF'
{...the assess request as one JSON object...}
EOF
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID abandon RUN_ID --reason "helper never started"
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID doctor
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID doctor --repair
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID off
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform claude on --scope project
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID off --scope user
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --user ACTUAL_USER_ID --session TRUSTED_SESSION_ID --platform claude on --source auto:project
python3 -I -B /path/to/optimax/scripts/activation.py resolve --root /canonical/project
python3 -I -B /path/to/optimax/scripts/activation.py clear-default --root /canonical/project --scope project
python3 -I -B /path/to/optimax/scripts/activation.py user --root /canonical/project   # the user id Optimax would use; read-only
python3 -I -B /path/to/optimax/scripts/performance.py --root /canonical/project --session TRUSTED_SESSION_ID --platform claude on --pin-user   # no --user: auto
python3 -I -B /path/to/optimax/scripts/activation.py hook   # reads SessionStart JSON on stdin; read-only
```

### Standing defaults

`on` and `off` accept `--scope project|user` (only for those commands). The controller first validates the target (`activation.check_target`: a bad `OPTIMAX_PREFS_PATH`, a symlinked `.optimax` or `.git/optimax`, etc. fail with no ledger change), then after the session change succeeds writes the consent record through `activation.py`: project scope to `PROJECTROOT/.git/optimax/activation.local.json` inside a real `.git` directory (git never transmits it; for a linked worktree, the primary checkout's `.git`), or, for a project root without one, `PROJECTROOT/.optimax/activation.local.json` (with a `.gitignore` for `activation*.json`), user scope to `$OPTIMAX_PREFS_PATH` or `~/.optimax/activation.json`. The response adds `activation_default` with the record (project records include `root`), plus `gitignore_warning` when `.optimax/.gitignore` could not be updated and `default_not_applied_warning` (with the resolve reasons) when re-resolving shows the saved record is not the one that applies. If the write fails after the ledger commit (a race), the response still exits 0 and carries `activation_default_error` instead. Without `--scope`, `on`/`off` change only the session. There is no `set-default` command; a default is written only by an explicit `on|off --scope`.

`on --source` accepts `explicit` (default), `auto:project`, `auto:env`, or `auto:user`. An `auto:*` source is accepted only when `activation.resolve` for the root returns `default` `on`, the same `source`, and (when it has one) the same user ID as `--user`; otherwise the command fails nonzero and writes nothing to the ledger. It is also refused, inside the ledger lock and without a write, when the session already has any `on` or `off` event. The audit and recommendation still run. The session event records `source`, and older controllers still load it.

`status`, `on`, and `off` responses add `session_state` (`unset`, `on`, `off`), `source` (of the latest session event, or `null`), and `activation`, the resolve result: `default` (`on`/`off`/`unset`), `source` (`auto:project`/`auto:env`/`auto:user`/`null`), `user_id`, `policy_version`, `suggest`, `team_sync` (the working `team.json`'s valid `sync` value or `null`), the ledger sync gate `sync` (bool), `sync_source` (`team` or `null`) and `sync_reasons` (gate reason first, then details; see below), and `reasons` (for example `kill_switch`, `reconfirm_required`, `corrupt_pref`, `foreign_pref`, `unsafe_user_id`, `user_mismatch`). `activation.py resolve --root R` prints the same object, except that it never runs git, so a team `"sync":"on"` shows `sync` false with `team_unverified`; `clear-default --root R --scope project|user` removes a saved default. `OPTIMAX_AUTOACTIVATE=0` disables any default, `OPTIMAX_DEFAULT=on|off` and `OPTIMAX_USER` supply the env layer, and `OPTIMAX_PREFS_PATH` relocates the user file. Precedence and consent semantics are in [the policy](../policy/activation.md#standing-defaults-and-activation-preferences).

`activation.py hook` is the plugin's read-only `SessionStart` hook: it exits 0, writes nothing, never reads ledger contents, and prints only fixed-template context with validated ids, including the user id it resolved and where it came from (it may run one short `git config --global` call, with a 0.5 second limit, and nothing else). It is context for the model, not enablement.
