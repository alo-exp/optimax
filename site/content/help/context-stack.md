---
title: Context and memory stack
summary: What Graphify, agentmemory and LeanCTX do for you, and how to install, wire and verify them with explicit consent.
order: 30
group: Context and memory
keywords: [context stack, graphify, agentmemory, leanctx, memory, stack.py, install, wire, verify, consent, ctx_execute, manifest]
---

Optimax manages what enters your context window and what persists between sessions with three tools, each owning exactly one job so two tools never compress, index or remember the same thing twice. A bundled skill installs, wires, verifies and repairs them. Nothing is installed, wired or started without your explicit yes.

## What each tool does for you

| Job | Tool | In practice |
| --- | --- | --- |
| Graph and structure of your code | Graphify | The agent orients by querying a graph of your repository before reading many files |
| Memory across sessions | agentmemory | Durable decisions, conventions and fixes are saved and recalled in later sessions |
| Reads, outlines, search, sandboxed execution, web fetch | LeanCTX | Large files are read as outlines or ranges, a sandbox returns only the answer of a script, and web pages arrive as Markdown |
| Shell commands | The plain host shell | Commands run normally. There is no output compressor |

Since 0.7.0 there is no shell-output compressor. RTK and Context Mode, part of the earlier five-tool stack, are retired. If you used them, see [upgrading from 0.6](upgrading-from-0-6.md).

Two operating rules you will notice: a compressed or summarized view is a map, never the source for an edit, so the agent re-reads the exact bytes before editing; and memory holds durable facts only, never secrets.

## Before you start

- Python 3.9 or newer. Python 3.11 or newer is needed to read Codex and LeanCTX TOML files. On an older Python a command that needs them refuses before it records consent or changes anything, and prints the exact command to re-run under `python3.13`, `3.12` or `3.11` found on `PATH`; with `--json` that command is the `rerun` key. On Windows, when no `python3.x` name is found, the command is under the `py` launcher (`py -3.13`, `py -3.12` or `py -3.11` probed on `PATH`). If neither a `python3.x` name nor `py` is found, it falls back to a bare `python3.11`. On Windows, if it cannot be safely pasted into `cmd.exe`, use the argv array with a launcher that does not invoke a shell (`rerun_argv` with `--json`, with `rerun` set to `null`).
- `uv` or `pipx` for Graphify, Node 20 or newer with `npm` for agentmemory, and Homebrew or `cargo` for LeanCTX.
- Two things you should know before saying yes. Graphify indexing of documentation and other non-code files may call an LLM API (the code-only index does not). LeanCTX sends pseudonymous product telemetry by default. The `telemetry_off` opt-in runs `lean-ctx telemetry off`.

## Start the skill

In Claude Code:

```text
/optimax:context-stack
```

In Codex:

```text
$context-stack
```

Your agent then runs the command line tool, `stack.py`, from the installed plugin. You can also run it yourself. Set a variable to its path, replacing `<plugin dir>` with the folder your host installed the plugin into:

```sh
S="<plugin dir>/skills/context-stack/scripts/stack.py"
python3 -I "$S" status
```

## Install, wire and verify

Tool installation and update via `install`, `update`, or `repair` (when a tool is missing) are macOS and Linux only. On Windows, install or update each tool using its vendor instructions, then run `doctor` and `wire`. `status`, `doctor`, and wiring remain available subject to their usual prerequisites.

1. **Look first.** `status` shows what is installed and recorded. `plan` is a dry run that lists every install command, every host file change as a diff and the opt-ins that gate extra work. It writes nothing.

   ```sh
   python3 -I "$S" status
   python3 -I "$S" plan --tools all
   ```

   `all` means Graphify, agentmemory and LeanCTX.

2. **Say yes.** Read the plan and the two disclosures above. A general "go ahead" does not cover an opt-in you were never shown. `--yes` records consent for exactly the tools and opt-ins on that command line.

3. **Install the tools.**

   ```sh
   python3 -I "$S" install --tools all --yes
   ```

4. **Wire them into your host.**

   ```sh
   python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config
   ```

   Add `telemetry_off` to the opt-ins, for example `--opt-in remove_conflicting_hooks,repair_tool_config,telemetry_off`, if you want LeanCTX telemetry turned off.

5. **Verify.**

   ```sh
   python3 -I "$S" verify
   ```

   Expected result: `verify` exits 0. Do not treat the stack as wired until it does.

6. **Finish in your host.** Start a new Claude Code or Codex session. In Codex, if wiring changed `~/.codex/hooks.json`, open `/hooks` and trust the updated hooks. Codex trusts hooks by content hash and silently skips changed ones, and `verify` cannot see trust state. After every Optimax upgrade, re-trust all four plugin hooks: `SessionStart`, the `PreToolUse` dispatch guard, the `UserPromptSubmit` review prompt check, and the `Stop` hook. See [Trust the hooks in Codex](install.md#trust-the-hooks-in-codex).

### The opt-ins

Each is a separate yes:

| Opt-in | What it allows |
| --- | --- |
| `remove_conflicting_hooks` | Removes LeanCTX's rewrite and observe hooks and the obsolete Context Mode cache-heal hook on Claude, plus LeanCTX's pre-tool-use, session-start and observe hooks on Codex |
| `repair_tool_config` | Sets LeanCTX configuration (hooks, rules injection, which of its tools are hidden) and removes LeanCTX's marked rules block from `CLAUDE.md` and `AGENTS.md` |
| `disable_cm_plugin` | Turns off an enabled LeanCTX Claude plugin once the shared registration replaces it, and during `retire` an enabled Context Mode plugin |
| `telemetry_off` | Runs `lean-ctx telemetry off` |
| `leanctx_execute_languages` | Lets LeanCTX's `ctx_execute` run Python and JavaScript without its approval prompt, which neither Claude Code nor Codex can show. Off by default. With it on, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt, so say yes only if you accept that. Without it, those calls return `[BLOCKED]`, and `language=shell` still works |
| `service` | Starts the agentmemory server |
| `project_files` | Adds an agentmemory block to `.gitignore` and builds a Graphify index in the project. It is recorded for one git repository root (the project you name with `--project`) and never reaches another directory; the home directory and a directory without `.git` are refused with an error, and a fresh opt-in there is not kept |

Use `--opt-out` to withdraw an opt-in: `wire --opt-out NAME --yes` (or use `repair` instead of `wire`). This is withdrawal-only: it updates `consent.json` so the opt-in no longer applies, without running wiring or undoing previous configuration changes. Use `--dry-run` to preview the withdrawal. Run any wiring or new opt-in separately.

Without a terminal, a command that changes things prints the plan and exits with status 2 unless you give `--yes`. `install`, `update`, `wire`, `repair` and `retire` need an explicit `--tools` list even with stored consent, except for withdrawal-only `--opt-out`, which needs no tools. Host file writes are skipped when the `CI` environment variable is `true` or `OPTIMAX_STACK_SKIP_HOST=1` is set. Use `--platform claude|codex|both` to pick hosts; by default every host whose folder (`~/.claude`, `~/.codex`) exists is used.

## Let ctx_execute run Python and JavaScript

LeanCTX's `ctx_execute` runs code in a sandbox and returns only its output. Shell code works out of the box. Python and JavaScript need LeanCTX's approval prompt, which neither Claude Code nor Codex can show, so by default those calls return `[BLOCKED]`. That message is the approval gate working, not a fault, so the agent should not retry the same call.

If you want those languages, opt in once (added in 0.7.2):

1. See the change first: `python3 -I "$S" plan --tools leanctx --opt-in leanctx_execute_languages`.
2. Apply it: `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages`. It adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml`, keeps any languages already listed and backs the file up.
3. Start a new session. `verify` then passes its `leanctx-execute-languages` check.

Say yes only if you accept the tradeoff: with these languages allowed, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt and without a per-call approval. If you decline, `verify` keeps a warning for this check, which is fine.

## Where the stack is recorded

The stack keeps one manifest, owned by Optimax: `optimax-context-stack/v1` at `~/.optimax/stack/manifest.json` (or under `OPTIMAX_STACK_HOME`). If you used Optimax 0.5 to 0.7.2, your older manifest is migrated automatically the next time a stack command writes, and the old file is never changed. See [upgrading from 0.6](upgrading-from-0-6.md#the-optimax-manifest) and [your data](your-data.md#context-stack-records).

## Safety you can rely on

- Every host file edit is backed up under `~/.optimax/stack/backups/`, re-validated, and restored if validation fails.
- Optimax edits `AGENTS.md` or `CLAUDE.md` only to remove LeanCTX's marked rules block, and only under `repair_tool_config`. It never runs `rtk init --codex`.
- On macOS and Linux, upgrade LeanCTX through the stack's `update` command rather than running `lean-ctx update` yourself. LeanCTX's own updater rewrites `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and host hooks. The stack's `update` saves those instruction files first, restores them byte for byte afterwards and re-wires under the consent you already gave.
- Install commands come from a built-in table, with no `curl | sh`.

Hidden values show as `<redacted>`, with their names or options kept, in plan, wire and drift output: every value in an MCP entry's `env`, `headers` and `http_headers` tables, and every secret-looking value in a server argument (a `--token` or `--api-key` option value, a `--header` or `-H` value or an `-e` or `--env` value whose name looks secret, or a secret-looking URL query value). A name looks secret when it contains token, secret, password, passwd, key, credential, auth, cookie, bearer, jwt or signature, or when it is the whole word `pat`, `sig`, `pass`, `pwd`, `passphrase` or `creds`. A server `url` shows its password and any secret-looking query value as `<redacted>` too. A changed hidden value is marked `(value changed)` in a diff, and the drift report lists `hidden values differ: env KEY` without printing the value; `wire --adopt` names the changed key the same way.

## Keep it healthy

| Command | What it does |
| --- | --- |
| `verify` | Checks everything and exits nonzero on any failure |
| `doctor` | Runs `verify` and prints the repair plan without changing anything |
| `repair --tools all --yes` | Re-proposes and records wire consent and install consent for a missing tool, then re-converges and re-verifies; without `--yes`, it refuses when there is no interactive approval |
| `update --tools all --yes` | Upgrades the tools and re-wires them |

`verify` checks the manifest, tool versions, that each tool answers over MCP, that no tool name is exposed by two servers, that no LeanCTX shell tool is exposed, that nothing from a retired tool is still wired, that LeanCTX's rules injection is off, and that agentmemory is healthy. It warns while LeanCTX telemetry is on, when host settings still hide LeanCTX's execute, search or fetch tools, and while `ctx_execute` is not allowed to run Python and JavaScript. `repair`, `update` and `wire` never re-wire a retired tool.

## Limits

- Tool installation needs the prerequisites above. Optimax does not provide them.
- Graphify, agentmemory and LeanCTX are separate tools with their own behavior. Optimax wires and verifies them.
- The 0.7.0 stack changes are covered by automated tests. The verification report does not record a live-host run of them.

## If something goes wrong

See [verify failures in troubleshooting](troubleshooting.md#verify-failures). For consent and backup file locations, see [your data](your-data.md).
