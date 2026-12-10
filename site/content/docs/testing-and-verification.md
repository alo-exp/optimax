---
title: Testing and verification
summary: The automated test suites, the dated live acceptance records, and an honest account of what is and is not verified for Optimax 0.7.7.
order: 41
group: Contributing
keywords: [testing, verification, acceptance, unittest, live acceptance, claude code, codex, coverage, limits, tests]
---

Optimax separates four kinds of evidence, and so should every claim about it: a test that was written, a test observed passing, an integrated check of a built artifact, and a live host acceptance run. Deployment is a fifth thing again. This page lists what exists and what each kind does and does not establish.

## The Python suite

Run it from the repository root with `python3 -B -m unittest discover -s tests`. On 10 December 2026, a run of the full suite on Linux with Python 3.13.18 ran 3,523 tests with none failing, skipped tests included, against the 0.7.7 source tree. The suite uses temporary directories, fake binaries, fake MCP servers and real temporary git repositories, and its stack tests run against temporary homes.

| File | Tests | What it covers |
| --- | --- | --- |
| `test_performance.py` | 135 | The durable controller: ledger validation and replay, locking and directory pinning, schema upgrade, binding and its error messages, durability, identity, assessment rules and the model-revert guard |
| `test_performance_activation.py` | 53 | Activation-aware controller behaviour: `--scope` defaults, `--source`, `session_state`, old-reader compatibility |
| `test_performance_controller.py` | 249 | 0.7.6 controller behaviour: root normalisation, user selection, damaged ledgers, lock timeout, model-id canonicalisation, assess and off notices, and the Codex guard-trust probe |
| `test_performance_crossversion.py` | 9 | 0.7.6 ledgers replayed by the frozen 0.7.5 controller, and the reverse, including a mixed ledger written by both |
| `test_performance_pending.py` | 6 | Pending reservations: status, prepare and off report this session's unassessed launches, derived from existing rows with no new event type |
| `test_identity.py` | 73 | The automatic user id detector: GitHub CLI, global git `github.user` and GitLab CLI config files read from fixtures, host choice, hostile and oversized files, the scrubbed git child process and its timeout, and the shared safe-id pattern |
| `test_activation_user.py` | 161 | The user id resolution in the activation module: precedence, the project pin file, matching against existing ledgers, the one-time question, the `SessionStart` hook text and the guard's read-only hint |
| `test_performance_user.py` | 59 | The controller's automatic user id: `--user` optional, `user` and `user_source` output, pin writing and `--pin-user`, the ask errors, and that no id is stored in the ledger |
| `test_performance_usage.py` | 55 | 0.7.7 usage and settings in the controller: usage capture at `assess`, run budgets, the 50-run wave gate, and the `usage` and `settings` sections of `status` |
| `test_activation.py` | 220 | The read-only preference resolver and `SessionStart` hook: precedence, consent records, ownership and root binding, the team file |
| `test_settings_check.py` | 34 | The read-only Claude Code settings check: effective settings across the user, project and local layers, the environment override for `autoCompactWindow`, printed fixes and the `SessionStart` line |
| `test_dispatch_guard.py` | 466 | The read-only `PreToolUse` dispatch guard: denials and allowances, marker parsing, fail-open paths, and that it writes nothing |
| `test_doc_commands.py` | 186 | Doc contracts: controller commands and their flags, dispatch-guard text, the changelog, the skill and references, the mirrored messages, and this page's counts. They read documents only, so they show what the docs say, not that a host follows it |
| `test_context_budget.py` | 6 | The 0.7.7 context budgets: each `SKILL.md` core under its byte cap (10 KiB for Optimax, 5 KiB for the other two), every skill with a budget, the always-loaded total under 15 KiB, every reference file under 8 KiB, and every relative link and heading anchor in the skills resolving |
| `test_policy_v5.py` | 23 | Policy v5 ledgers: v4-to-v5 adoption, Claude track migration, the Design tier, and frozen v4 and v5 replay |
| `test_policy_v6.py` | 26 | Policy v6 ledgers: `business_doc` merging into `design`, adoption, migration, replay and routing |
| `test_ladder.py` | 55 | The pure calculator and its CLI: windows, thresholds, floors, capability fallback |
| `test_ledger_sync.py` | 32 | Team sync and reconcile using real temporary git repositories |
| `test_instruction_audit.py` | 32 | The activation instruction audit and its safety boundaries |
| `test_session_policy.py` | 13 | Orchestrator recommendation, consultation gate and execution contract helpers |
| `test_work_breakdown.py` | 55 | The readiness and execution-checkpoint validator |
| `test_native_dispatch.py` | 42 | Dispatch argument preparation, fail-closed capability checks and receipt validation |
| `test_receipt.py` | 88 | The receipt finder, tested against sanitised copies of real Claude Code and Codex host records, plus the Pi `pi-preflight` check and the gateway-attested `pi` report against synthetic Pi sessions, `models.json` files and gateway logs |
| `test_receipt_docs.py` | 14 | Packaged instruction contracts for receipts, the Pi gateway section and trusted ids; the module says these do not prove host compliance |
| `test_review_contracts.py` | 46 | Packaged instruction-contract regressions; the module says these do not prove host compliance |
| `test_review_run.py` | 33 | The review-run tools: captured `<review-result>` blocks, stable finding IDs and refused dismissal reasons, the known-issues brief, progress derived at one candidate fingerprint for both modes, the cycle cap, skipped rungs, signals with no shell, quota pauses, recurring-class guards, the matrix and the `PostToolUse` capture hook |
| `test_role_agents.py` | 17 | The role subagent definitions in `agents/`: frontmatter, models, effort, turn limits and the Haiku variants |
| `test_usage_cost.py` | 48 | `usage_cost.py`: list-price token cost from Claude transcripts and the observation sidecar, on small synthetic fixtures |
| `test_isolated_mode.py` | 5 | Scripts run under `-I`, `-P` and `PYTHONSAFEPATH=1` from any working directory |
| `test_0_bootstrap.py` | 2 | The shared no-bytecode bootstrap: its flags are set, and a plain unittest run of a copy of `skills/` writes no bytecode |
| `test_no_bytecode.py` | 3 | Entry scripts never write bytecode into the plugin directory: each sets `sys.dont_write_bytecode` before importing a sibling module |
| `test_python_floor.py` | 10 | The kernel scripts parse and run on the Python 3.9 floor: a feature-version parse, an AST deny-list of 3.10-only library calls and syntax, and a smoke run under a real 3.9 interpreter when one is present |
| `test_windows_locking.py` | 17 | Portable regressions for Windows lock selection, errors and cleanup |
| `test_optimax_packaging.py` | 42 | Archive contents, manifests, versions against the changelog, six hooks, no root `plugin.json`, determinism |
| `test_release_safety.py` | 21 | Failure safety for archive building and promotion: rollback, interruption, symlinks, foreign files |
| `test_stack_cli.py` | 402 | The `stack.py` CLI against temporary homes, fake binaries and fake MCP servers |
| `test_stack_cli_surface.py` | 47 | The context CLI surface: trusted tool resolution, the `SessionStart` routing line, and loopback-only agentmemory recall |
| `test_stack_hosts.py` | 197 | Claude and Codex host planners and the atomic applier |
| `test_stack_install.py` | 130 | The consent store, install plans, services and project files |
| `test_stack_pins.py` | 13 | The context-stack pin table: the only tool versions Optimax may auto-install |
| `test_stack_ensure.py` | 139 | The idempotent, consent-gated context-stack auto-installer, against temporary homes and fake installers |
| `test_stack_ensure_live.py` | 1 | A live install of the pinned graphify and agentmemory packages into a temporary stack home. It skips unless `OPTIMAX_LIVE_INSTALL=1` |
| `test_stack_probe.py` | 61 | MCP handshakes, health, identity, versions and duplicate detection |
| `test_stack_runtime.py` | 86 | The manifest runtime |
| `test_graphify_knowledge.py` | 26 | 0.7.7 opt-in team knowledge: `stack.py knowledge` writes the CI workflow, its branch and main stores, the pointer line and the `.ignore` and `.gitignore` entries |
| `test_impact_brief.py` | 30 | The explicit `/optimax:impact-brief` command: the static impact brief of the diff, its pinned-Graphify and text-search fallback, and its arguments |
| `test_stack_toml.py` | 55 | The structural, text-preserving Codex `config.toml` editor |

Each count is the number of tests that `unittest.TestLoader` collects from that file on the same date. Skipped tests are included, subtests are not, and the rows sum to the total above. The table lists every `test_*.py` file in `tests/`.

The suites also cover the current two-tool agent behaviour, the retirement of RTK and Context Mode, and Graphify's removal from the agent stack in 0.7.7. A compatibility fixture, `tests/fixtures/legacy-manifest-v0.6.1.json`, is the 0.6.1 legacy manifest that the migration tests read.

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
- Checkout: the cross-version tests compare against released controller commits. A shallow or partial checkout without those commits skips the comparison.
- Speed: the guard's timing test skips on a machine that is too slow to time a tiny ledger run.
- Live install: the one test in `test_stack_ensure_live.py` downloads packages, so it skips unless `OPTIMAX_LIVE_INSTALL=1` is set. It is counted in the total.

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

There is no dated live acceptance record in this repository for 0.7.1 to 0.7.7, including the v5 and v6 ladders, the Design Ladder, the receipt finder, the `ctx_execute` opt-in, the 0.7.3 manifest migration, the 0.7.5 dispatch guard, the 0.7.6 hooks, and the 0.7.7 role agents, `SubagentStart` hook and settings check. Live runs on Claude Code and Codex motivated the 0.7.2 fixes, but their results are described in the changelog, not recorded here as acceptance. For the 0.7.0 context-stack retirement flow, which has no dated live record either, the evidence is the automated suite and the red and green development log at [`docs/dev/three-tool-tdd-log.md`](https://github.com/alo-exp/optimax/blob/main/docs/dev/three-tool-tdd-log.md).

## What is not verified

The README and the records state these limits, and they apply to 0.7.7:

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
