---
title: Testing and verification
summary: The automated test suites, the dated live acceptance records, and an honest account of what is and is not verified for Optimax 0.7.4.
order: 41
group: Contributing
keywords: [testing, verification, acceptance, unittest, live acceptance, claude code, codex, coverage, limits, tests]
---

Optimax separates four kinds of evidence, and so should every claim about it: a test that was written, a test observed passing, an integrated check of a built artifact, and a live host acceptance run. Deployment is a fifth thing again. This page lists what exists and what each kind does and does not establish.

## The Python suite

Run it from the repository root with `python3 -m unittest discover -s tests`. A run on macOS with Python 3.15.0, made while these pages were written, reported 982 tests, all passing, with 5 skipped. The suite uses temporary directories, fake binaries, fake MCP servers and real temporary git repositories, and its stack tests run against temporary homes.

| File | Tests | What it covers |
| --- | --- | --- |
| `test_performance.py` | 109 | The durable controller: ledger validation and replay, locking and directory pinning, schema upgrade, binding, durability, identity and assessment rules |
| `test_performance_activation.py` | 38 | Activation-aware controller behaviour: `--scope` defaults, `--source`, `session_state`, old-reader compatibility |
| `test_activation.py` | 139 | The read-only preference resolver and `SessionStart` hook: precedence, consent records, ownership and root binding, the team file |
| `test_ladder.py` | 37 | The pure calculator and its CLI: windows, thresholds, floors, capability fallback |
| `test_ledger_sync.py` | 30 | Team sync and reconcile using real temporary git repositories |
| `test_instruction_audit.py` | 13 | The activation instruction audit and its safety boundaries |
| `test_session_policy.py` | 6 | Orchestrator recommendation, consultation gate and execution contract helpers |
| `test_work_breakdown.py` | 50 | The readiness and execution-checkpoint validator |
| `test_native_dispatch.py` | 19 | Dispatch argument preparation, fail-closed capability checks and receipt validation |
| `test_review_contracts.py` | 7 | Packaged instruction-contract regressions; the module says these do not prove host compliance |
| `test_isolated_mode.py` | 5 | Scripts run under `-I`, `-P` and `PYTHONSAFEPATH=1` from any working directory |
| `test_windows_locking.py` | 14 | Portable regressions for Windows lock selection, errors and cleanup |
| `test_optimax_packaging.py` | 23 | Archive contents, manifests, versions against the changelog, the hook, no root `plugin.json`, determinism |
| `test_release_safety.py` | 21 | Failure safety for archive building and promotion: rollback, interruption, symlinks, foreign files |
| `test_stack_cli.py` | 131 | The `stack.py` CLI against temporary homes, fake binaries and fake MCP servers |
| `test_stack_hosts.py` | 126 | Claude and Codex host planners and the atomic applier |
| `test_stack_install.py` | 88 | The consent store, install plans, services and project files |
| `test_stack_probe.py` | 42 | MCP handshakes, health, identity, versions and duplicate detection |
| `test_stack_runtime.py` | 45 | The manifest runtime |
| `test_stack_toml.py` | 39 | The structural, text-preserving Codex `config.toml` editor |

The module docstrings of the stack tests still use the older "five-tool" wording. The suites also cover the current three-tool behaviour and the retirement of the other two. A compatibility fixture, `tests/fixtures/manifest-v0.6.1.json`, pins the manifest's bytes.

Limits of this suite:

- It qualifies the code paths it exercises, not a host's behaviour. Static instruction tests do not prove a host follows the skill.
- Windows is covered only by portable regression tests run on POSIX. Native Windows installation and execution are untested.
- Passing tests on one machine do not establish published catalog resolution or a persistent host installation.

## The website suites

The website has its own checks, described on [the website page](website.md): `npm test` for the build output and the deployment workflow, and `npm run test:browser` for rendered pages in Chromium at desktop and narrow widths. They run in the Pages workflow on every pull request that touches `site/`.

## Live acceptance records

Live host runs are recorded, dated and scoped to one build and host in [`docs/VERIFICATION.md`](https://github.com/alo-exp/optimax/blob/main/docs/VERIFICATION.md), [`docs/CLAUDE-ACCEPTANCE.md`](https://github.com/alo-exp/optimax/blob/main/docs/CLAUDE-ACCEPTANCE.md) and [`docs/CODEX-ACCEPTANCE.md`](https://github.com/alo-exp/optimax/blob/main/docs/CODEX-ACCEPTANCE.md).

| Date | Build and host | What was exercised |
| --- | --- | --- |
| 15 Nov 2026 | v0.2.0; Codex CLI 0.167.0-alpha.4.1 | Installed-skill discovery, session controls, and one bounded native Advisor and Executor TDD fixture. Helpers requested Sol XHigh and Terra Low, with effective receipts unavailable. |
| 15 Nov 2026 | v0.2.0; Claude Code 2.1.283 | Exact-archive discovery with session-only plugin loading, controls and resume, and a separate direct Agent TDD fixture. Effort and receipt authenticity unverified. |
| 29 Nov 2026 | v0.3.0 and v0.3.1; Claude Code 2.1.332, Linux | The `SessionStart` hook: startup, resume, compact and clear, standing defaults, kill switch, forged and foreign preferences. Haiku 5.5 activated in 4 of 4 runs on the final candidate, which is four runs of one model and not a compliance rate. |
| 29 Nov 2026 | v0.3.0; Codex CLI 0.172.0, macOS | Finding: a root `plugin.json` hid the hook from Codex. Fixed in 0.3.1. |
| 29 Nov 2026 | v0.4.0 candidate; Claude Code 2.1.332 | Ledger sync across two threads and a fresh clone. A pre-review build. Later review fixes are covered by unit tests only. |
| 30 Nov 2026 | Released v0.4.0; Codex CLI 0.172.0, macOS | Hook discovery, trust, standing-default activation, and a sync smoke test, installed from the catalog. |
| 30 Nov 2026 | v0.6.0 candidate; Claude Code 2.1.332, Linux | The team gate and its refusals, `team.json` alone not activating, and a fresh clone loading the ledger. |

There is no dated live acceptance record in this repository for 0.7.1 to 0.7.4, including the v5 and v6 ladders, the Design Ladder, the receipt finder, the `ctx_execute` opt-in and the 0.7.3 manifest migration. Live runs on Claude Code and Codex motivated the 0.7.2 fixes, but their results are described in the changelog, not recorded here as acceptance. For the 0.7.0 context-stack retirement flow, which has no dated live record either, the evidence is the automated suite and the red and green development log at [`docs/dev/three-tool-tdd-log.md`](https://github.com/alo-exp/optimax/blob/main/docs/dev/three-tool-tdd-log.md).

## What is not verified

The README and the records state these limits, and they apply to 0.7.4:

- Full Ultra and Ultracode orchestration, parallel Executor scheduling, authenticated helper effort, adaptive learning and complete ladder execution are outside live coverage.
- The Claude runs used session-only plugin loading, which does not qualify a persistent main-profile marketplace installation.
- Native Windows execution is untested.
- Whether account-synced plugin hooks fire in cloud sessions is unverified.
- The Review Ladder sweep has had discovery checks but no complete live execution record. See [Review Ladder](review-ladder.md).
- Print-mode runs do not cover the interactive terminal UI.
- No savings or learning-quality claim is made. Optimax provides instructions and a deterministic controller. It cannot guarantee model availability, force a host to follow instructions, verify hidden native workers or change the user's Orchestrator.

Each record carries its own deviations, such as preliminary runs that failed and requested settings that were not confirmed. Read the record, not only its summary, before relying on a result.

## Adding evidence

When you add a live run, record the date, host and version, the exact build or archive hash, what you did, what you observed, and what you did not cover. Keep failed and superseded candidates labelled rather than deleting them, keep raw logs, credentials and private paths out, and never fabricate receipts or assessments. A live acceptance of the adaptive controller needs a real accessible helper API, an observed selected model and effective effort, a distinct execution receipt, actual output review, a persisted assessment and a later preparation that shows the restored state.
