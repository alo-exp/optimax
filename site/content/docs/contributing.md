---
title: Contributing
summary: Repository layout, local setup, the test-driven development requirement with red and green evidence, the checks to run, and pull request conventions.
order: 40
group: Contributing
keywords: [contributing, development setup, repository layout, tdd, red green, unittest, pull request, conventions, changelog]
---

Optimax is MIT licensed and developed in the open at [alo-exp/optimax](https://github.com/alo-exp/optimax). The repository has no separate contributor guide, so this page collects what the source, tests and history establish. When a rule here and the code disagree, the code and its tests win; please fix the page.

## Repository layout

| Path | Contents |
| --- | --- |
| `skills/optimax/` | The routing skill: `SKILL.md`, `references/` (policy, calculator, platforms, native-modes, parallel-execution), `scripts/` (`performance.py`, `ladder.py`, `activation.py`, `instruction_audit.py`, `session_policy.py`, `work_breakdown.py`, `native_dispatch.py`, `identity.py`, `dispatch_guard.py`, `receipt.py`) and `agents/openai.yaml` |
| `skills/review-ladder/` | The Review Ladder skill and its report template |
| `skills/context-stack/` | The context-stack skill, `references/routing.md` and the `stack*.py` modules |
| `hooks/hooks.json` | The six hooks (five read-only, plus a `PostToolUse` review-result capture that writes only into a started review run directory): the `SessionStart` activation hook, the `SubagentStart` helper-context hook, the `PreToolUse` dispatch guard, the `UserPromptSubmit` review prompt check, the `Stop` hook and the `PostToolUse` review-result capture |
| `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json` | Plugin manifests, both at 0.7.7 |
| `build_release.py`, `release_validation.py` | The deterministic, allowlisted release builder and its validators |
| `tests/` | The Python suite, with fixtures under `tests/fixtures/` |
| `docs/` | Verification and acceptance records, the website deployment note, `docs/dev/` development logs and `docs/next/` plans |
| `site/` | The website: build script, source, content, design system, tests |
| `.github/workflows/pages.yml` | The only workflow: website build, test and deploy |
| `README.md`, `INSTALL.md`, `CHANGELOG.md` | Public documentation. `CHANGELOG.md` starts with `# Changelog` followed by the newest release heading. |
| `subagent-model-scores.csv` | Historical scores from before the per-user ledger. It cannot drive new learning. |

## Setup

The Python code needs Python 3 and nothing else: the scripts and the tests use only the standard library. Reading Codex and lean-ctx TOML in the context stack needs Python 3.11 or newer, and the `-P` and `PYTHONSAFEPATH` isolation checks also need 3.11. Some tests skip when a prerequisite is missing, such as git, a POSIX feature or a filesystem that distinguishes case. The website needs Node 22 or newer and an `npm ci` inside `site/`.

```sh
git clone https://github.com/alo-exp/optimax.git
cd optimax
python3 -B -m unittest discover -s tests          # the Python suite
python3 -I -B build_release.py --output /tmp/optimax-dist   # build the plugin archive into a fresh directory
```

The helper scripts are designed to run in isolated mode (`python3 -I`, `-P` and `PYTHONSAFEPATH=1`) from any working directory, and `tests/test_isolated_mode.py` checks that. Do not make a script depend on its own directory being on `sys.path`.

## Test-driven development

New or changed executable behavior is developed test first, and the project's own policy says so: the Optimax skill requires TDD in every implementation brief it hands to an Executor, with commands and observed red and green evidence in the report. The development logs, such as [`docs/dev/three-tool-tdd-log.md`](https://github.com/alo-exp/optimax/blob/main/docs/dev/three-tool-tdd-log.md), show the practice for 0.7.0.

For each bounded behavior change:

1. **Red.** Write or extend the smallest meaningful automated test that expresses the required behavior, then run it and confirm it fails for the expected behavioral reason. A syntax error, missing import or environment failure is not a red phase. For a bug, reproduce the reported failure first.
2. **Green.** Make the smallest maintainable change that passes. Do not weaken assertions, skip tests or change intended behavior merely to get a pass.
3. **Refactor.** Improve structure while the tests stay green, then run the impacted integration checks and the full suite.

For a pure behavior-preserving refactor, establish and run a passing characterization baseline first and do not invent a failing test. Documentation-only changes need appropriate validation rather than an artificial executable test. Tests added after the production change are retrospective coverage, and the report should say so. Tests should check observable behavior and failure cases, mock external dependencies, and use real temporary git repositories or fake binaries where the contract needs them, as the existing suites do. Put the command and the observed red and green outcomes in the pull request description.

## Checks to run

| Change | Run |
| --- | --- |
| Anything under `skills/`, `hooks/`, manifests or the builder | `python3 -B -m unittest discover -s tests` |
| One area | `python3 -B -m unittest discover -s tests -p "test_ledger_sync.py"` |
| Release packaging | `python3 -I -B build_release.py --output <fresh directory>` |
| Anything under `site/` | From `site/`: `npm ci`, `npm test`, `npm run build`, `npm run test:browser` |

The full Python suite is long. The dated total and the per-file counts are on the testing page. No workflow runs the Python suite, because the only workflow in the repository is the website one, so run it yourself before opening a pull request. The suites are described in [testing and verification](testing-and-verification.md).

## Rules the tests enforce

Several repository rules exist only as tests, so they are easy to trip over:

- **Packaging is an allowlist.** The files in the archive are listed in `build_release.py`. A new runtime file must be added to the matching list, and a test checks that the context-stack file list covers every module.
- **Versions agree.** Both manifests must carry the same version as the newest `## x.y.z` heading in `CHANGELOG.md`, and the changelog must start `# Changelog` then that heading. The archive's bytes must equal the source files.
- **Credit and names.** Manifests and README credit Ālo Labs as author and must not name a person.
- **No root `plugin.json`.** The builder refuses to build, because Codex would then ignore the hook. See [hosts and native modes](hosts-and-native-modes.md).
- **Skill frontmatter** is validated by a deliberately small plain-scalar parser: `name` and a plain single-line `description` only.
- **Ledger and history are append-only.** Do not hand-edit ledger rows, rewrite frozen policy registries or reinterpret old rung indices. Add a new policy version and a migration with explicit adoption instead.
- **Writes are guarded.** Code that writes outside the repository (consent files, host configs, preferences) backs up, validates and fails closed, and its tests run against temporary directories and fake binaries rather than the real home. Follow the same pattern for new code.

## Pull requests

The history shows short imperative subjects with an optional area prefix and the pull request number, for example "Docs: ...", "Site: ..." and "Optimax 0.7.0: ...". Practical conventions:

- Keep each pull request to one bounded change, and say what is verified and what is not. Distinguish tests written, tests observed passing, and live host acceptance.
- Update the documentation that describes the behavior. For a user-visible change that means `CHANGELOG.md` and, where relevant, `README.md`, `INSTALL.md` and the skill or reference text, which are also what the host reads.
- Do not commit ledgers (`model-perf/`), activation preferences, credentials or session reports. Do not enable team score sync in a repository without agreeing it with its contributors first.
- Release preparation and publication are covered in [releasing](releasing.md), and the website has its own checks in [the website page](website.md).
- Record dated host evidence in `docs/VERIFICATION.md` or the matching acceptance file, with the host version, what ran, and what was not covered.
