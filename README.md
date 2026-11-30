# Optimax

Optimax is a portable skill and thin plugin for choosing delegated Executor and Advisor models using independently assessed results. It keeps your selected orchestrator in charge and stores learning per user and project. Created by Shafqat Ullah at Ālo Labs. Source: [alo-exp/optimax](https://github.com/alo-exp/optimax); [website on GitHub Pages](https://alo-exp.github.io/optimax/). The custom hostname `optimax.alolabs.dev` awaits a separate DNS cutover.

## Install

Optimax v0.2.0 is a [published prerelease](https://github.com/alo-exp/optimax/releases/tag/v0.2.0) from source commit `4a39c1e`; see the [release notes](CHANGELOG.md). The commands below resolve the published catalog; check the installed version because catalog resolution and host installation are separate from archive qualification. Install through the unified Ālo Labs [agent-plugins catalog](https://github.com/alo-labs/agent-plugins), with host-specific catalog entries. These commands require marketplace support in your client. This source checkout bundles two skills in `optimax-plugin.zip`: the model-selection policy at `skills/optimax/` and the staged review workflow at `skills/review-ladder/`. Claude's isolated v0.2.0 archive session discovered both skill names; discovery does not establish completion of the full review ladder. Avoid loading a second standalone copy of Optimax alongside the plugin.

For Codex, register the catalog, install, and list installed plugins:

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

In Claude Code, use:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
```

On 15 November 2026, installed Codex v0.2.0 passed discovery, session controls and one bounded native Advisor/Executor TDD fixture on CLI `0.167.0-alpha.4.1`. Claude Code `2.1.283` passed isolated exact-archive discovery, controls/resume and a separate direct Agent TDD fixture. Claude used session-only plugin loading; this does not qualify a persistent main-profile marketplace installation. See the [Codex record](docs/CODEX-ACCEPTANCE.md), [Claude record](docs/CLAUDE-ACCEPTANCE.md) and [verification report](docs/VERIFICATION.md) for exact evidence and limits.

## Run a review ladder

Use [Review Ladder](skills/review-ladder/SKILL.md) for staged independent review, repair, and verification of a bounded scope. Once the host discovers the bundled skill, invoke `$review-ladder` in Codex or `/optimax:review-ladder` in Claude Code and supply the review scope. Short aliases depend on the host; use the discovered command name. Review Ladder follows its explicit, user-authorized model and effort sequence through the contracted rungs independently of whether Optimax's adaptive policy is on or off, subject to the host's model, effort, and delegation capabilities. Invoking it does not enable the adaptive policy or change the selected Orchestrator. The adaptive controller cannot represent every fixed review rung and has no fixed-rung override. A review with policy enabled and a valid matching pre-dispatch adaptive reservation follows ordinary adaptive eligibility rules. An unmatched fixed review, or one run when the policy is off, uses supported host dispatch and an ordinary durable review report with actual assignment IDs, requested settings, candidate/scope/pass and outcomes; these report-only reviews are excluded from adaptive learning even with a later receipt, and existing adaptive history is preserved. Unsupported fixed rungs block without substitution. Missing effective receipts remain explicit unknowns. Controller `launch` rows are reservations, and host confirmation, failure and cancellation are reported separately; see [the limited recording path](skills/optimax/references/calculator.md#fixed-review-and-dispatch-limits).

## Context and memory: the five-tool stack

Optimax is an exo-kernel for agent sessions: it manages **processes** (model and effort routing, above), **context** (RTK, Context Mode, LeanCTX) and **memory** (Graphify, agentmemory), and leaves the application, your Orchestrator, in charge. The bundled [Context Stack](skills/context-stack/SKILL.md) skill installs, wires, verifies and repairs those five tools on Claude Code and Codex. Invoke `/optimax:context-stack` in Claude Code or `$context-stack` in Codex.

| Job | Owner |
|---|---|
| Graph and structure | Graphify (orient first) |
| Memory across sessions | agentmemory |
| Shell | RTK |
| Sandbox, grep, slice, web fetch | Context Mode |
| Read, AST, path jail, injection guard, wire | LeanCTX |

Nothing is installed or wired without your explicit yes. `python3 skills/context-stack/scripts/stack.py plan --tools all` shows every host file diff and command first; `install`, `wire`, `repair` then need `--yes` with an explicit `--tools` list (without a TTY they only print the plan and exit 2). Consent is recorded per user in `~/.optimax/stack/consent.json`, never read from a repository. Extra steps are separate opt-ins: `disable_cm_plugin`, `remove_conflicting_hooks`, `repair_tool_config`, `service`, `project_files`. Context Mode is licensed Elastic-2.0 and must be accepted with `--accept-license context-mode=Elastic-2.0`; Graphify indexing of documentation may call an LLM API. `stack.py verify` exits nonzero on any failed check (manifest, versions, RTK identity, MCP handshakes, overlapping tool names, duplicate registrations, hook order, agentmemory health).

Optimax shares the vendor-neutral `five-tool-stack/v1` manifest with Silver Bullet; when Silver Bullet is installed it owns wiring and Optimax only verifies. Context Mode 2.x is wired as `server --agent <host>`; Optimax never runs `rtk init --codex` or edits `AGENTS.md`, and after an updater such as `lean-ctx update` it restores your instruction files byte for byte and re-wires. See [INSTALL.md](INSTALL.md#context-and-memory-the-five-tool-stack) for host setup.

## Control a session

In Claude Code use `/optimax:optimax on`, `/optimax:optimax off`, or `/optimax:optimax status` to control or inspect the session. In Codex, invoke `$optimax` and supply the same options. Native Codex v0.2.0 controls and isolated Claude v0.2.0 controls/resume passed on the tested clients; their dated acceptance records describe the scope. Installation alone does not enable the policy; a default you set explicitly does.

To turn it on once for a project, run `/optimax:optimax on --scope project`; for every project, `on --scope user`. Opt out with `off --scope project|user`, or set `OPTIMAX_AUTOACTIVATE=0` as a kill switch. Each new session then applies the default through the same explicit `on` path (instruction audit, recommendation, disclosed source). A read-only `SessionStart` plugin hook only injects context and cannot enable a session or enforce anything; a committed `.optimax/team.json` can only suggest activation, though its `"sync":"on"` turns on ledger git sync for that repository (everyone's ledger there is committed; `OPTIMAX_SYNC=0` opts out). Preferences hold consent metadata only. In cloud sessions use `OPTIMAX_DEFAULT`, `OPTIMAX_USER` or `OPTIMAX_PREFS_PATH`; see [INSTALL.md](INSTALL.md#cloud-and-claude-projects).

Each explicit activation, including repeated `on`, checks conventional host instruction candidates for potential conflicts. The host must review their applicability and priority; the audit cannot prove which files loaded or that all instructions are compatible. See [instruction audit usage and limits](skills/optimax/references/calculator.md#instruction-audit-on-activation). Status and off do not run the audit.

Standing defaults live outside the ledger at `PROJECTROOT/.git/optimax/activation.local.json` (project in a git checkout; `PROJECTROOT/.optimax/activation.local.json` otherwise; bound to its checkout) or `~/.optimax/activation.json` (user). The controller uses `PROJECTROOT/model-perf/<actual-user-id>-model-perf.csv`, where the project root is the canonical primary checkout and the user ID is a stable, verified identity. The rename does not reset or migrate learning: the historical `optimal-ultra-ladder-v1`, `v2`, and `v3` identifiers, lineage, events, and epochs remain intact. Keep project ledgers private.

Version 0.1.1 adds Windows-compatible controller locking and filesystem handling. Windows controllers sharing a project must use the same resolved user profile with a writable `~/.optimax/locks` cache; the shared profile location keeps lock coordination independent of temporary-directory settings. Permanent lock errors fail promptly. Portable regression tests cover these paths on POSIX; native Windows execution remains untested.

## Limits and verification

Optimax provides instructions and a deterministic controller; it cannot guarantee model availability, force a host to follow instructions, verify hidden native workers, or change the user's orchestrator. Native orchestration is only partially optimizable when worker model, effort, or attribution is opaque. Independent review remains the orchestrator's responsibility. See the [skill](skills/optimax/SKILL.md) and its references for policy, safety, and recovery.

Run `python3 -m unittest discover -s tests` for the local suite. Build the allowlisted, deterministic plugin archive with `python3 build_release.py --output dist`. If that directory contains the older `optimax-skill.zip`, the builder rejects it; choose a fresh output directory instead. Use a trusted output directory under exclusive control during the build: a concurrent uncooperative replacement may be overwritten, and a normal rebuild intentionally replaces the archive. The archive excludes project ledgers, caches, tests, and session reports. Live host discovery, control behavior, and published catalog resolution are separate acceptance gates.

The [verification report](docs/VERIFICATION.md) records checked revisions, artifact digests, the scope of native Codex and website qualification, and remaining coverage. The [Claude acceptance record](docs/CLAUDE-ACCEPTANCE.md) separates the 15 November isolated direct Agent result from the historical runbook. Full Ultra/Ultracode, parallel Executor scheduling, authenticated helper effort, adaptive learning, native Windows and complete ladder execution remain outside the live coverage.

The website source is in [site/](site/): plain HTML, CSS and JavaScript with a small Node build script and no framework. From `site/`, run `npm ci`, `npm test`, `npm run build` and `npm run test:browser` to install the locked dependencies, test, build `site/dist` and check the rendered pages in a browser. See [website deployment](docs/GITHUB-PAGES.md).

MIT licensed; see [LICENSE](LICENSE).
