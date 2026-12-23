---
title: Testing and verification
summary: The automated test suites, the dated live acceptance records, and an honest account of what is and is not verified for Optimax 0.7.6.
order: 41
group: Contributing
keywords: [testing, verification, acceptance, unittest, live acceptance, claude code, codex, coverage, limits, tests]
---

Optimax separates four kinds of evidence, and so should every claim about it: a test that was written, a test observed passing, an integrated check of a built artifact, and a live host acceptance run. Deployment is a fifth thing again. This page lists what exists and what each kind does and does not establish.

## The Python suite

Run it from the repository root with `python3 -B -m unittest discover -s tests`. On 4 December 2026, a run of the full suite on Linux with Python 3.13.18 ran 2,774 tests with none failing, skipped tests included, against the 0.7.6 source tree. The current source tree collects 3,710 tests; the table below is a collection count, not a new full-suite run. The suite uses temporary directories, fake binaries, fake MCP servers and real temporary git repositories, and its stack tests run against temporary homes.

| File | Tests | What it covers |
| --- | --- | --- |
| `test_path_identity.py` | 18 | One rule for project paths: a case-respelled path to the same directory is the same project wherever a root is compared, pinned, listed or keyed, while two distinct directories stay two projects |
| `test_performance.py` | 144 | The durable controller: ledger validation and replay, locking and directory pinning, schema upgrade, binding and its error messages, durability, identity, assessment rules and the model-revert guard |
| `test_performance_activation.py` | 40 | Activation-aware controller behaviour: `--scope` defaults, `--source`, `session_state`, old-reader compatibility |
| `test_performance_controller.py` | 374 | 0.7.6 controller behaviour: root normalisation, user selection, damaged ledgers, lock timeout, model-id canonicalisation, assess and off notices, and the Codex guard-trust probe |
| `test_performance_crossversion.py` | 13 | Pre-v7-adoption ledgers replayed by the frozen 0.7.5 controller (0.7.6 writing without adopting v7, and the reverse, including a mixed ledger written by both before adoption); a v7-adopted ledger is refused by controllers before 0.7.6, while ledgers that have not adopted v7 keep the older promise in their pre-adoption state; new abandon rows also replay under 0.7.4 |
| `test_performance_pending.py` | 10 | Pending reservations: status, prepare and off report this session's unassessed launches, derived from existing rows with no new event type |
| `test_performance_ledger_parse.py` | 3 | Lenient ledger parsing: an alternate origin spelling reloads, the lenient CSV parse never changes the parent field limit, and later damage reports its own location and reason |
| `test_identity.py` | 74 | The automatic user id detector: GitHub CLI, global git `github.user` and GitLab CLI config files read from fixtures, host choice, hostile and oversized files, the scrubbed git child process and its timeout, and the shared safe-id pattern |
| `test_activation_user.py` | 193 | The user id resolution in the activation module: precedence, the project pin file, matching against existing ledgers, the one-time question, the `SessionStart` hook text and the guard's read-only hint |
| `test_performance_user.py` | 79 | The controller's automatic user id: `--user` optional, `user` and `user_source` output, pin writing and `--pin-user`, the ask errors, and that no id is stored in the ledger |
| `test_platform_guards.py` | 53 | That each test needing a POSIX shell, a symbolic link or a POSIX-only name skips or adapts on a Windows-like host, and that a "nothing ran" check has a positive control |
| `test_activation.py` | 185 | The read-only preference resolver and `SessionStart` hook: precedence, consent records, ownership and root binding, the team file |
| `test_activation_session.py` | 3 | Activation edge cases: legacy `Auto` consent needs reconfirmation, the active payload's project beats an inherited default, and directory probes stop when their time budget runs out |
| `test_dispatch_guard.py` | 492 | The read-only `PreToolUse` dispatch guard: denials and allowances, marker parsing, fail-open paths, and that it writes nothing |
| `test_doc_commands.py` | 392 | Doc contracts: controller commands and their flags, dispatch-guard text, the changelog, the skill and references, the mirrored messages, and this page's counts. They read documents only, so they show what the docs say, not that a host follows it |
| `test_policy_v5.py` | 23 | Policy v5 ledgers: v4-to-v5 adoption, Claude track migration, the Design tier, and frozen v4 and v5 replay |
| `test_policy_v6.py` | 26 | Policy v6 ledgers: `business_doc` merging into `design`, adoption, migration, replay and routing |
| `test_policy_v7.py` | 18 | Policy v7 routing: the ladder registry with frozen v6, composed migration and staged adoption, template indices, track-bound Design limits, capability fallback, and frozen 0.7.5 replay |
| `test_ladder.py` | 59 | The pure calculator and its CLI: windows, thresholds, floors, capability fallback |
| `test_ledger_sync.py` | 38 | Team sync and reconcile using real temporary git repositories |
| `test_instruction_audit.py` | 37 | The activation instruction audit and its safety boundaries |
| `test_session_policy.py` | 14 | Orchestrator recommendation, consultation gate and execution contract helpers |
| `test_work_breakdown.py` | 63 | The readiness and execution-checkpoint validator |
| `test_native_dispatch.py` | 35 | Dispatch argument preparation, fail-closed capability checks and receipt validation |
| `test_receipt.py` | 123 | The receipt finder, tested against sanitised copies of real Claude Code and Codex host records, plus the Pi `pi-preflight` check and the gateway-attested `pi` report against synthetic Pi sessions, `models.json` files and gateway logs |
| `test_receipt_docs.py` | 15 | Packaged instruction contracts for receipts, the Pi gateway section and trusted ids; the module says these do not prove host compliance |
| `test_repair_docs.py` | 1 | Documentation contracts for stack command consent and repair descriptions |
| `test_review_contracts.py` | 30 | Packaged instruction-contract regressions; the module says these do not prove host compliance |
| `test_isolated_mode.py` | 5 | Scripts run under `-I`, `-P` and `PYTHONSAFEPATH=1` from any working directory |
| `test_0_bootstrap.py` | 2 | The shared no-bytecode bootstrap: its flags are set, and a plain unittest run of a copy of `skills/` writes no bytecode |
| `test_no_bytecode.py` | 3 | Entry scripts never write bytecode into the plugin directory: each sets `sys.dont_write_bytecode` before importing a sibling module |
| `test_python_floor.py` | 11 | The kernel scripts parse and run on the Python 3.9 floor: a feature-version parse, an AST deny-list of 3.10-only library calls and syntax, and a smoke run under a real 3.9 interpreter when one is present |
| `test_windows_locking.py` | 18 | Portable regressions for Windows lock selection, errors and cleanup |
| `test_optimax_packaging.py` | 35 | Archive contents, manifests, versions against the changelog, four hooks, no root `plugin.json`, determinism |
| `test_release_safety.py` | 22 | Failure safety for archive building and promotion: rollback, interruption, symlinks, foreign files |
| `test_stack_cli.py` | 470 | The `stack.py` CLI against temporary homes, fake binaries and fake MCP servers |
| `test_stack_hosts.py` | 211 | Claude and Codex host planners and the atomic applier |
| `test_stack_install.py` | 168 | The consent store, install plans, services and project files |
| `test_bom_marker_scan.py` | 1 | Managed marker and header byte order mark audit |
| `test_bom_docs.py` | 2 | BOM documentation and context-stack writer contracts |
| `test_stack_probe.py` | 69 | MCP handshakes, health, identity, versions and duplicate detection |
| `test_stack_runtime.py` | 83 | The manifest runtime |
| `test_stack_toml.py` | 55 | The structural, text-preserving Codex `config.toml` editor |

Each count is the number of tests that `unittest.TestLoader` collects from that file in the current source tree. Skipped tests are included, subtests are not, and the rows sum to the total above. The table lists every `test_*.py` file in `tests/`.

The suites also cover the current three-tool behaviour and the retirement of the other two. A compatibility fixture, `tests/fixtures/legacy-manifest-v0.6.1.json`, is the 0.6.1 legacy manifest that the migration tests read.

Limits of this suite:

- It qualifies the code paths it exercises, not a host's behaviour. Static instruction tests do not prove a host follows the skill.
- Windows is covered only by portable regression tests run on POSIX. Native Windows installation and execution are untested.
- Passing tests on one machine do not establish published catalog resolution or a persistent host installation.

### Skipped tests

A skipped test is not counted as passing. Some tests skip, rather than fail, when the host lacks something they need. The reasons are the ones the test files give:

- Python version: the `-P` flag and `PYTHONSAFEPATH` tests need Python 3.11 or newer. The tests that run the frozen 0.7.5 controller need Python 3.10 or newer, because that controller calls `Path.stat(follow_symlinks=)`. The test that runs the controller under `/usr/bin/python3` skips when that interpreter is absent.
- Windows: tests that need POSIX permission bits, owner ids, `/bin/sh` or a fake `git` shell script skip where `os.name == "nt"`. File locks (`flock`), directory fsync, hard-link publication, moves of a pinned directory, directory symlinks, FIFOs and `O_NONBLOCK` are POSIX only, so they skip on Windows as well.
- Tools: tests that need `git` skip when it is not on `PATH`. A test that needs a FIFO or `os.getuid` skips where the platform lacks it.
- Symlinks: tests that need a symlink skip when the account cannot create one.
- Filesystem case: the case-sensitive and case-insensitive checks skip the case test that does not apply to the disk they run on.
- Checkout: the 0.7.5 comparisons use the hash-pinned controller fixture in `tests/fixtures/controller/v075/` and need no git history. Only the additional abandon replay comparison with 0.7.4 reads a release tag. It skips with an explicit message when the local `v0.7.4` tag is absent; that skip is not 0.7.4 coverage.
- Speed: the guard's timing test skips on a machine that is too slow to time a tiny ledger run.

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

There is no dated live acceptance record in this repository for 0.7.1 to 0.7.6, including the v5 and v6 ladders, the Design Ladder, the receipt finder, the `ctx_execute` opt-in, the 0.7.3 manifest migration, the 0.7.5 dispatch guard and the 0.7.6 hooks. Live runs on Claude Code and Codex motivated the 0.7.2 fixes, but their results are described in the changelog, not recorded here as acceptance. For the 0.7.0 context-stack retirement flow, which has no dated live record either, the evidence is the automated suite and the red and green development log at [`docs/dev/three-tool-tdd-log.md`](https://github.com/alo-exp/optimax/blob/main/docs/dev/three-tool-tdd-log.md).

## What is not verified

The README and the records state these limits, and they apply to 0.7.6:

- Full Ultra and Ultracode orchestration, parallel Executor scheduling, authenticated helper effort, adaptive learning and complete ladder execution are outside live coverage.
- A realistic live test of 0.7.5 on Claude Code and Codex drove the 0.7.6 guard changes. The changed guard and the `Stop` hook have unit tests that run the script with fake hook input, and their live re-check on both hosts is not recorded yet. The December 2026 live re-test of the 0.7.6 candidate confirmed that Codex honours a `Stop` block, that `claude plugin validate` accepts the `Stop` entry, and that the headless permission rule lets a single script command through; it did not cover a call that joins commands or uses a heredoc. The `statusMessage` display in Codex `/hooks` was not confirmed, and the repairs made after that re-test have unit tests only.
- The Claude runs used session-only plugin loading, which does not qualify a persistent main-profile marketplace installation.
- Native Windows execution is untested.
- Whether account-synced plugin hooks fire in cloud sessions is unverified.
- The Review Ladder sweep has had discovery checks but no complete live execution record. See [Review Ladder](review-ladder.md).
- Print-mode runs do not cover the interactive terminal UI.
- No savings or learning-quality claim is made. Optimax provides instructions and a deterministic controller. It cannot guarantee model availability, force a host to follow instructions, verify hidden native workers or change the user's Orchestrator.

Each record carries its own deviations, such as preliminary runs that failed and requested settings that were not confirmed. Read the record, not only its summary, before relying on a result.

## Adding evidence

When you add a live run, record the date, host and version, the exact build or archive hash, what you did, what you observed, and what you did not cover. Keep failed and superseded candidates labelled rather than deleting them, keep raw logs, credentials and private paths out, and never fabricate receipts or assessments. A live acceptance of the adaptive controller needs a real accessible helper API, an observed selected model and effective effort, a distinct execution receipt, actual output review, a persisted assessment and a later preparation that shows the restored state.
