---
title: Context stack
summary: The three-tool stack (Graphify, agentmemory, LeanCTX), what each owns, how stack.py installs and verifies it under explicit consent, and how to retire RTK and Context Mode.
order: 23
group: Concepts
keywords: [context stack, graphify, agentmemory, leanctx, stack.py, consent, manifest, verify, retire, rtk, context mode]
---

The context and memory managers are a three-tool stack in which every job has exactly one owner, so two tools never compress, index or remember the same thing twice. The bundled `context-stack` skill installs, wires, verifies and repairs it on Claude Code and Codex. Invoke it as `/optimax:context-stack` in Claude Code or `$context-stack` in Codex. Discovery alone authorizes nothing, and the skill never changes the Orchestrator or the model policy.

The tools are Graphify, agentmemory and LeanCTX. The evidence for the choice, and for removing the two tools that used to be part of the stack, is in the [three-tool stack research report](research/three-tool-stack.md).

## Routing

| Job | Owner | Manager |
| --- | --- | --- |
| Graph and structure; orient first | Graphify | Memory |
| Memory across sessions | agentmemory | Memory |
| Reads, AST views, path jail, injection guard, sandboxed execution, search, web fetch | LeanCTX | Context |
| Shell commands | The plain host shell, with no compressor | Context |

Operating rules from [`references/routing.md`](https://github.com/alo-exp/optimax/blob/main/skills/context-stack/references/routing.md):

1. Orient with Graphify before reading many files; fall back to LeanCTX search only when the graph is missing or stale.
2. A compressed or summarized view is a map, not the file. Re-read the exact bytes before editing, and never write a compression marker such as `[lean-ctx: ...]` into a file.
3. Long jobs get one PID, one log and one exit marker: start once, detached, then poll.
4. Fetch web content with `ctx_url_read` instead of `curl` or `wget` of a large page.
5. Run shell commands in the plain host shell. Keep large output out of context with `ctx_execute` (only its stdout enters context), a redirect to a file, or `head` and `tail`.
6. Memory is for durable facts such as decisions, conventions and fixes. It is not a transcript store, and secrets are never saved.
7. If a tool is missing, unhealthy or blocked, say which one, what `verify` reported and what you did instead.

The overlap between LeanCTX and the other owners is resolved by `disabled_tools` in `~/.config/lean-ctx/config.toml`, computed from live MCP tool lists. It hides only what another owner has: LeanCTX's shell tools (`ctx_shell`, `shell`), memory, knowledge and session tools (agentmemory), and the graph tool (Graphify). While Context Mode is still registered with any host, its overlap rule stays live and also hides the execute, search, fetch, url_read and index families. When the Context Mode state is unknown because a host config cannot be read, those tools stay hidden until the config can be read; the list is never shrunk on an unknown state, and `plan` and `wire` name the unreadable config and the tools kept hidden. Once Context Mode is not registered anywhere, `wire` or `repair` under `repair_tool_config` removes only overlap `disabled_tools` names recorded in Optimax's ownership receipt, so receipt-recorded execute, search and fetch tools become available again; names without a receipt stay hidden.

## Retired in 0.7.0

RTK (shell-output compression) and Context Mode (sandbox, search, fetch) were part of an earlier five-tool stack. The 0.7.0 changelog records the reasons: an evidence review found no net billed-cost saving from shell-output compression (pooled +2.7% cost, interval -0.9% to +6.3%, across 8 independent studies, with hidden exit codes and raw re-runs unresolved); LeanCTX already provides sandboxed execution that returns only stdout, fused search, URL fetch and automatic externalizing of oversized output; and Context Mode is licensed Elastic-2.0, which is source-available rather than OSI open source.

`stack.py` refuses to name `rtk` or `context_mode` in any command except `status` and `retire` (exit 2, with a pointer to `retire`), and stored consent for them is ignored, so they are never re-wired.

## The CLI

Tool installation and update via `install`, `update`, or `repair` (when a tool is missing) are macOS and Linux only. On Windows, install or update each tool using its vendor instructions, then run `doctor` and `wire`. `status`, `doctor`, and wiring remain available subject to their usual prerequisites.

Run the script from the skill's `scripts/` directory, resolved from the installed plugin, never from the working tree being edited. It needs Python 3.9 or newer, and reading the Codex and lean-ctx TOML needs Python 3.11 or newer. On an older Python the commands that need TOML (writing Codex `config.toml`, editing lean-ctx's `config.toml`, removing Context Mode from Codex) refuse before recording consent or changing anything, name the reason, and print the same command line to re-run under the first of `python3.13`, `python3.12` and `python3.11` found on `PATH`; the `--json` body carries it as `rerun`. On Windows, when no `python3.x` name is found, the command is under the `py` launcher (`py -3.13`, `py -3.12` or `py -3.11` probed on `PATH`). If neither a `python3.x` name nor `py` is found, it falls back to a bare `python3.11`. On Windows, if it cannot be safely pasted into `cmd.exe`, the message gives an argv array for a launcher without a shell (`rerun_argv` with `--json`, with `rerun` set to `null`). The script uses only the standard library.

```sh
S="<plugin dir>/skills/context-stack/scripts/stack.py"
python3 -I "$S" status
python3 -I "$S" plan --tools all
python3 -I "$S" install --tools all --yes
python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
python3 -I "$S" verify
```

| Command | What it does |
| --- | --- |
| `status` | Manifest source (`current`, `legacy` or `none`) with `migration_pending`, consent, and the versions of the three active tools (any retired entry flagged). Read only. |
| `plan` | Dry run of install, update and wire, with a diff of every host file and every command. Writes nothing. |
| `install`, `update` | Install missing tools or upgrade to latest, from a built-in table only. Records install consent. |
| `wire` | Writes the manifest, MCP entries and tool setup commands. Records wire consent. Opt-ins gate the rest. |
| `verify` | Checks the stack end to end; exits nonzero on any failure. |
| `doctor` | `verify` plus the repair plan. Writes nothing. |
| `repair` | With `--yes`, re-proposes and records wire consent and install consent for a missing tool, then re-converges and re-verifies. Without `--yes`, it refuses when there is no interactive approval. |
| `retire` | Unwires RTK and Context Mode and revokes their consent. |
| `migrate` | Writes the Optimax manifest from an Optimax 0.5 to 0.7.2 manifest. `--dry-run` shows the result first. Idempotent; reports `changed`. |

Options: `--platform claude|codex|both` (default: every host whose config directory exists), `--tools graphify,agentmemory,leanctx` or `all`, `--yes`, `--dry-run`, `--opt-in LIST`, `--adopt`, `--project DIR`, `--home DIR` and `--json`. Exit codes are 0 for success, 1 for a failure and 2 for a refusal. Without a TTY and without `--yes`, a mutating command prints its plan and exits 2. `install`, `update`, `wire`, `repair` and `retire` need an explicit `--tools` list even with stored consent, except for withdrawal-only `--opt-out`, which needs no tools. Host writes are skipped when `CI=true` or `OPTIMAX_STACK_SKIP_HOST=1`. `wire --dry-run` and `repair --dry-run` report drift and exit 1 when the real run would fail, because a drifted entry is left unchanged unless `--adopt` overwrites it.

## Consent model

Consent comes before every mutation, and it is never taken from a repository file.

1. Run `status` and `plan` and show the whole plan: tools to install, every host file change as a diff, every command and the opt-ins that gate extra work.
2. Disclose two things before asking. Graphify indexing of documentation and other non-code files may call an LLM API (the code-only `graphify update . --no-cluster` index does not cluster). LeanCTX sends pseudonymous product telemetry by default (an install ID, version, OS and per-tool call counts, no code, prompts or file names).
3. Get an explicit yes naming the tools and each opt-in. `--yes` records consent for exactly the `--tools` and `--opt-in` values on that command line.
4. Run `verify` and report failures plainly. A stack is not wired until `verify` exits 0.

Consent lives per user in `~/.optimax/stack/consent.json` (override with `OPTIMAX_STACK_HOME`). Every edit to a host file is backed up under `~/.optimax/stack/backups/` and re-validated, and a failed validation restores the backup. Before running tool host commands, `wire` saves a recoverable copy of `CLAUDE.md` and `AGENTS.md` there. It restores the originals independently of saving the command receipt.

The opt-ins are separate yeses:

| Opt-in | Effect |
| --- | --- |
| `disable_cm_plugin` | Turns off an enabled `lean-ctx@*` Claude plugin only after confirming the shared MCP entry on disk, and under `retire` an enabled Context Mode plugin. |
| `remove_conflicting_hooks` | Removes LeanCTX's rewrite and observe hooks and the obsolete Context Mode cache-heal hook on Claude, plus LeanCTX's pre-tool-use, session-start and observe hooks on Codex. |
| `repair_tool_config` | Runs `lean-ctx config set` for `setup.manage_hooks`, `rules_injection`, `setup.auto_inject_rules` and the computed `disabled_tools`, and removes lean-ctx's balanced rules block from `CLAUDE.md` and `AGENTS.md`. |
| `telemetry_off` | Runs `lean-ctx telemetry off` unless already off; unknown status still runs the command. |
| `leanctx_execute_languages` | Adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml`, so `ctx_execute` runs them without LeanCTX's approval prompt. Existing entries are kept, the file is backed up, and an invalid config is left alone. Off by default, and shown in `plan` only once requested. With it on, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt. |
| `service` | Starts the agentmemory server. |
| `project_files` | Writes the agentmemory `.gitignore` block and a Graphify index in the project. The opt-in is recorded for one git repository root, so it never reaches another directory; the home directory and a directory without `.git` are refused with an error and a fresh opt-in there is not kept, and an opt-in stored by an older release applies nowhere until it is given again with `--project`. The `.gitignore` block is written only for the repository root that the opt-in covers. A failed project change withdraws only the new root grant, not grants for other repositories. |

Use `--opt-out` to withdraw an opt-in: `wire --opt-out NAME --yes` (or `repair --opt-out NAME --yes`). This is withdrawal-only: it updates `consent.json` so the opt-in no longer applies, without running wiring or undoing previous configuration changes. Use `--dry-run` to preview the withdrawal. Run any wiring or new opt-in separately. Optimax edits `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`, because that block routes agents to `ctx_shell` and `ctx_search` instead of this stack's tools. It never runs `rtk init --codex`. When `lean-ctx update` rewrites instruction files and hooks, `stack.py update` snapshots them first, restores the instruction files byte for byte and re-wires under stored consent.

## The manifest

Since 0.7.3 Optimax owns its manifest. Its schema is `optimax-context-stack/v1` and it lives at `$OPTIMAX_STACK_HOME/manifest.json` on every OS (default `~/.optimax/stack/manifest.json`). It holds `tools` for the three active tools (Graphify, agentmemory and LeanCTX), the `hosts` block, a `coordination` block, an optional `retired` object with informational entries for RTK and Context Mode, and an optional `migration` record. Optimax keeps its consent and receipts in the same folder.

### Migration from the five-tool-stack manifest

Optimax 0.5 to 0.7.2 wrote a `five-tool-stack/v1` manifest. When the new manifest is absent, that file is read as a migration input and its three active tool entries are carried over. The old file is never changed or deleted, so other software that reads it sees it frozen at its last state.

- The next `install`, `update`, `wire`, `retire` or `migrate` writes the new manifest. `migrate --dry-run` shows the result first, and `migrate` is idempotent.
- `status`, `plan`, `verify` and any `--dry-run` write nothing. Until migration they report `manifest.source` as `legacy` and `migration_pending: true`.
- `FIVE_TOOL_STACK_HOME` is replaced by `OPTIMAX_STACK_HOME`. The per-tool command override is now `OPTIMAX_<TOOL>_COMMAND`; the old `FIVE_TOOL_<TOOL>_COMMAND` is still read until 1.0.
- The agentmemory `.env` managed block is marked `# === optimax context-stack managed block ===`. An old Optimax block is renamed in place, and a block another tool manages is left untouched, with any key it sets differently reported rather than overwritten.
- The stack tool no longer checks whether another plugin is installed before it wires or retires tools, and `status` has no ownership field.

`verify` and `doctor` are always safe to run.

## Secrets in output

Hidden values show as `<redacted>`, with their names or options kept, in plan, wire and drift output: every value in an MCP entry's `env`, `headers` and `http_headers` tables, and every secret-looking value in a server argument (a `--token` or `--api-key` option value, a `--header` or `-H` value or an `-e` or `--env` value whose name looks secret, or a secret-looking URL query value). A name looks secret when it contains token, secret, password, passwd, key, credential, auth, cookie, bearer, jwt or signature, or when it is the whole word `pat`, `sig`, `pass`, `pwd`, `passphrase` or `creds`. A URL's password and secret-looking query values are redacted in a server `url` or argument, including a pair option such as `--env BASE_URL=...`. Redaction uses decoded MCP keys; a diff that cannot be redacted safely is withheld. A changed hidden value is marked `(value changed)` in a diff, and the drift report lists `hidden values differ: env KEY` without printing the value; `wire --adopt` names the changed key the same way.

## What verify checks

Each check reports `pass`, `warn`, `fail` or `skip`, and `verify` exits nonzero when any check fails. Check IDs are stable in `--json` output.

| Check | Status when not clean |
| --- | --- |
| `manifest` | fail when absent or invalid, warn when valid with warnings |
| `tool:<name>` | fail when the binary or version cannot be established |
| `mcp:<name>` | fail when the MCP handshake fails; a pass reports the tool count |
| `mcp-overlap` | fail when two servers expose the same tool name |
| `leanctx-no-shell` | fail when a LeanCTX shell tool is exposed |
| `leanctx-disabled-tools` | fail when LeanCTX still exposes tools another owner has |
| `leanctx-hidden-tools` | warn when host settings still hide LeanCTX's execute, search or fetch tools |
| `leanctx-execute-languages` | warn while `python` or `javascript` is missing from `execute_allowed_languages` (see [the `[BLOCKED]` message](#ctx_execute-and-blocked)) |
| `duplicates` | fail or warn on duplicate registrations of one tool; warn (unknown) when Codex TOML cannot be read |
| `claude-mcp`, `codex-mcp` | fail when a selected MCP server is missing or the Codex entry is disabled; warn (unknown) when Codex TOML cannot be read |
| `claude-leanctx-hooks`, `codex-leanctx-hooks` | fail while lean-ctx rewrite, observe or Codex hooks remain. The `redirect` and `read-dedup` hooks stay on Claude by design and are listed in the pass message |
| `claude-cm-cache-heal` | warn on the obsolete Context Mode cache-heal hook |
| `retired-wiring` | fail while RTK or Context Mode wiring is left; warn when it is project-scoped |
| `agentmemory-health` | fail when the server is unhealthy; includes only a safe `EADDRINUSE` diagnostic reduced from the `server.log` tail (other log text is withheld as `<redacted>`) |
| `agentmemory-bridge` | warn when the bridge is installed but Python `watchdog` is missing |
| `leanctx-telemetry` | warn while telemetry is on |
| `leanctx-config`, `leanctx-manage-hooks` | fail on invalid TOML, warn when `setup.manage_hooks` is not false |
| `leanctx-rules-injection` | fail until rules injection is off |
| `instruction-leanctx-block` | warn while a lean-ctx rules block remains in `CLAUDE.md` or `AGENTS.md` |

`verify` cannot see Codex hook trust. After any change to `~/.codex/hooks.json`, open Codex, run `/hooks` and trust the updated hooks, because Codex trusts hooks by content hash and silently skips changed ones. After every Optimax upgrade, re-trust all four plugin hooks: `SessionStart`, the `PreToolUse` dispatch guard, the `UserPromptSubmit` review prompt check, and the `Stop` hook. Their keys are `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0`, and `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`. See [Trust the hooks in Codex](../help/install.md#trust-the-hooks-in-codex) for the procedure, including other marketplaces. Start a new Claude Code or Codex session after wiring.

## ctx_execute and [BLOCKED]

LeanCTX runs `language=python` and `language=javascript` code in `ctx_execute` only after the user approves it through an MCP prompt that neither Claude Code (it does not display it) nor Codex (0.172 rejects its schema) can show. By default those calls return `[BLOCKED] ctx_execute runs python code only after the user approves it...`. That is the approval gate working, not a tool failure, so do not retry the same call. Use `language=shell`, which runs through lean-ctx's shell allowlist and needs no approval, or opt in once with `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages` and start a new session. The security tradeoff belongs in your yes: with the languages allowed, code the model writes runs as you, with your files and network, outside the host's permission prompt and without a per-call approval.

If the agentmemory server log shows `Worker registry unavailable` or `REGISTRY_UNREACHABLE`, the failed health check says to allow `api.workers.iii.dev` or to set `AGENTMEMORY_WORKER_BIN_DIR` to a directory with executable `state` and `http` workers.

## Migrating from the five-tool stack

If you wired RTK and Context Mode with Optimax 0.5.x or 0.6.x:

```sh
python3 -I "$S" plan --tools all
python3 -I "$S" retire --tools rtk,context_mode --dry-run
python3 -I "$S" retire --tools rtk,context_mode --yes
python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
python3 -I "$S" verify
```

Add `--opt-in disable_cm_plugin` to the `retire` step if a Context Mode Claude plugin is enabled. Then trust the changed hooks with `/hooks` in Codex and start a new session.

`retire` removes only the retired tools' entries and leaves every sibling hook and server alone (including entries that merely mention a Context Mode script): Claude's `rtk hook claude` entry, Context Mode's obsolete Claude cache-heal hook, Codex's `rtk hook codex`, the six Codex `hook.mjs` hooks that `context-mode setup` registers, and Context Mode's MCP registrations in `~/.claude.json`, Claude `settings.json` and Codex `config.toml`. It reports project-scoped registrations without editing them, backs up every touched file, forgets recorded MCP projections in `receipts.json`, revokes the retired tools' install and wire consent, and is idempotent. It never uninstalls anything: binaries and data stay, and it prints how to remove them. Once Context Mode is not registered anywhere, `wire` or `repair` under `repair_tool_config` removes only overlap `disabled_tools` names recorded in Optimax's ownership receipt. Names without a receipt, including names from older wiring or added by the user, are kept; `verify` warns about remaining overlap names for manual review. To restore those tools, review and remove the names by hand in lean-ctx `config.toml` `disabled_tools`.

## Limits

- The install guide and changelog record specific host behaviours as live-verified. The dated acceptance report does not, however, contain a live acceptance run of the 0.7.0 stack as a whole, and the stack's automated tests use temporary home directories, fake binaries and fake MCP servers. See [testing and verification](testing-and-verification.md). The red and green development log for 0.7.0 is [`docs/dev/three-tool-tdd-log.md`](https://github.com/alo-exp/optimax/blob/main/docs/dev/three-tool-tdd-log.md).
- `verify` reports configuration and health. It does not prove the models will use the tools as the routing table intends.
- LeanCTX telemetry is on until the user turns it off, and Graphify documentation indexing may send content to an LLM provider. These are disclosed in every plan because the stack's consent depends on it.
