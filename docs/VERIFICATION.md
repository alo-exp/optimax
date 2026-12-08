# Optimax verification

## v0.6.0 per-project ledger sync live acceptance, 30 November 2026 (Claude Code 2.1.332, Linux)

The v0.6.0 candidate archive (sha256 `92900b1883e64d9986ce413c7cd56f1f2ff4dd28d0486aab61c43031d31ba84d`) was loaded through `--plugin-dir` with `--model haiku`. Setup: a bare origin whose `main` commits `.optimax/team.json` = `{"schema":1,"sync":"on"}`, a clone on `claude/thread-a` with a logging pre-commit hook, `OPTIMAX_DEFAULT=on`, `OPTIMAX_USER` set, and `OPTIMAX_SYNC` unset.

- **Startup and auto-on:** the startup hook added the fixed team-sync line, and the session auto-activated (`auto:env`). After prepare and assess, `sync --session` committed only the ledger on `claude/thread-a` with `sync_source: team` and the `publication_notice`. The pre-commit hook ran. `sync --push` pushed that branch, and origin `main` was unchanged.
- **Refusals:**

  | Case | Result |
  |---|---|
  | No team.json, with `OPTIMAX_SYNC=1` | `team_sync_required` |
  | team.json edited but not committed | `team_modified` |
  | Committed `"sync":"off"` | `team_sync_off` |
  | `OPTIMAX_SYNC=0` | `sync_off` |
  | `OPTIMAX_AUTOACTIVATE=0` | `kill_switch` |
  | A session that is not on | `session_not_on` |
  | Sync on `main` | `default_branch` |
  | `on --scope project --sync` | refused, nothing written |

- **team.json alone:** a live session with team.json but no default did not activate and created no ledger.
- **Fresh clone:** after `claude/thread-a` was merged into `main`, a fresh clone at another path loaded the ledger.

## v0.4.0 ledger sync live acceptance, 29 November 2026 (Claude Code 2.1.332, Linux)

Claude Code `2.1.332` (print mode, `--model haiku`) loaded a v0.4.0 candidate archive through `--plugin-dir`. This was a pre-review build (sha256 `5dbc65727af18201e3d6088148e35a6e6fd74d73bd164d2a29b95c3b35e958ac`). The round-2 review fixes came later and are covered by unit tests: branch detection with same-named tags, environment include filtering with the `hooks_overridden` refusal, and the re-anchor epoch conditions. The harness used a bare `origin` with `main`, two clones on `claude/thread-a` and `claude/thread-b`, a logging pre-commit hook, and `OPTIMAX_DEFAULT=on`, `OPTIMAX_USER`, `OPTIMAX_SYNC=1` and `OPTIMAX_PREFS_PATH` set to a scratch path.

- **Thread A.** A real Haiku session auto-activated (`auto:env`), ran prepare and assess, then `sync` (committed) and `sync --push` (pushed). Origin `claude/thread-a` received one commit, "optimax: update model-perf ledger", which changed only the ledger. Origin `main` was untouched, the hook ran, and an untracked file was not committed. Told only that sync was enabled, a Haiku session ran `sync` after `assess` and `sync --push` before its final reply.
- **Thread B, after A merged into main.** Thread B had not seen A's work. `sync --push` reconciled against main: `base_rows 5, reanchored 2, replayed 2`, with A's rows first and byte-identical. B's PR conflicted on the ledger (add/add), as expected. Merging `origin/main`, then `sync` (`merge_resolved`), then `git commit --no-edit`, then `sync --push` made the merge into main clean.
- **Fresh clone of main.** `status` loaded the ledger at a different absolute path through the git-tracked binding and counted three eligible runs from both threads.
- **Refusals.** `sync` and `sync --push` on `main` were refused with `default_branch`. Without opt-in the result was `sync_disabled`. `OPTIMAX_SYNC=0` gave `sync_off`, and `OPTIMAX_AUTOACTIVATE=0` gave `kill_switch`, with no writes.

Codex and Windows were not exercised for sync.

## Codex hook discovery record, 29 November 2026 (Codex CLI 0.172.0, macOS)

Released v0.3.0 installed via the Codex marketplace; its `activation.py` SHA-256 `568d5437582842558aa41ed5a1575224fd18ad9db37f330e2561c6146b7b649e` matched the release zip (`eb41ddc9...5387`). Codex app-server `hooks/list` showed 0 Optimax hooks with the root `plugin.json` present and 1 with it removed; variants (a `hooks` field in `.codex-plugin/plugin.json` or the root file, string or array) all gave 0 while the root file existed. On a cached copy patched to remove the root file, with the hook trusted through Codex's config API, `${CLAUDE_PLUGIN_ROOT}` expanded to the cache path; no default injected no context; a project default injected 1,174 characters, the model ran `status` then `on --source auto:project --platform codex`, the ledger recorded `auto:project` and `status` showed `session_state` on; `OPTIMAX_AUTOACTIVATE=0` injected no context. Codex trusts plugin hooks per content hash (via `/hooks` or config) and skips untrusted ones silently; exit codes are not visible in Codex logs and `~/.codex/sessions` files record the injected context. In a read-only sandbox the ledger write fails and the session stays off.

v0.3.1 removes the root `plugin.json` and adds `"hooks": "./hooks/hooks.json"` to `.codex-plugin/plugin.json`. The released v0.4.0 package (same hook packaging) passed live Codex acceptance on 2026-11-30; see [Codex acceptance](CODEX-ACCEPTANCE.md).

On 29 November 2026, Claude Code `2.1.332` (Linux, print mode, `--model haiku`) loaded the v0.3.1 archive (SHA-256 `5213f6c90a685a7ec1be60653e77e492ac03b5727ed806ba02a61020dc5c2f1b`, 100,605 bytes, 21 files, no root `plugin.json`, built from `5312b10`) through session-only `--plugin-dir <zip>`; init reported `optimax@inline` version `0.3.1`. Hook events were observed with `--include-hook-events`. No default: the SessionStart hook ran (exit 0) with empty output and the model reported no Optimax context. Project default (`on --scope project` in a fresh `git init` project): the hook injected the standing-default context, the model quoted it, and with `--allowedTools "Bash(python3:*)" Skill` a normal prompt ran `status`, loaded `optimax:optimax`, and ran `on --source auto:project --platform claude --complexity low`; `status` then showed `session_state` on, source `auto:project`, with one ledger row for that session. Without tool permission the model attempted the check, was blocked, and the session stayed off. `OPTIMAX_AUTOACTIVATE=0`: the hook ran with empty output and the model reported no context. User preferences were redirected with `OPTIMAX_PREFS_PATH`.

## v0.3.0 SessionStart hook live acceptance — 29 November 2026

Claude Code `2.1.332` on Linux (Python 3.13.18), print mode (`claude -p`) only, loaded the v0.3.0 plugin archive built by `python3 build_release.py` from a clean tree through session-only `--plugin-dir <zip>` (the CLI accepted the ZIP directly and extracted it per session; init reported `optimax@inline`, version `0.3.0`). Archive SHA-256 `eb41ddc941ad85f40dd5f5cd235a582f48ba15707ff5e296ff36db62dc515387` (100,975 bytes, 22 files). All 22 archive files were byte-compared with `git show HEAD:<path>` and matched. Final candidate source commit `22a4b0adfe3f1ed6404bb3c100d14bb863237aee`; the documentation edits recording this run follow that commit and are not part of the tested archive. Python suite on that commit: `python3 -B -m unittest discover -s tests`, 449 tests passed. Orchestrator model: `claude-haiku-5-5` (`--model haiku`); effort not requested or verified.

Superseded earlier candidates, each with its own live run and not carried forward as final evidence: `4510d2bc1908eb22b19c20102f51e1064dd794e3` (archive `3ce060620c88c09a865223ebf4bc0f85dc27ab312b0ad617229679b4acc31ced`, 410 tests); `434351015e07d46757afd95742a3d065559be4bd` (archive `5eee4d11ab626f60fdc62d2afa9f9c241c4506be8fdb30aad763332f95fc0d80`, 433 tests); `fa3d363f7b1afe619d4dd1d110e8518474ddc66b` (archive `e523d00cd37cb0965b3d933a8606ccb26495c54036e423bdd613d7ccc506d31a`, 448 tests), on which Haiku activated 0 of 4 times (three ignored the context, one passed `--instruction-context none` and got a JSON parse error).

**Activation rate on the final candidate (case 2): Haiku 5.5 activated in 4 of 4 runs** (identical prompts to the `fa3d363` attempts: three of "Say hello in one sentence" and one of "Explain in two sentences what a git worktree is"); Sonnet was not run because Haiku succeeded. This is four runs of one model, not a compliance rate.

| Area | Observed live evidence | Limits |
| --- | --- | --- |
| Default on (project), final candidate | In a git project `on --scope project` wrote `.git/optimax/activation.local.json`; each new startup session received an `auto:project` context naming its session id; Haiku loaded the skill, ran `status`, then `on --source auto:project --platform claude` (twice with `--complexity low`, never with `--instruction-context`); independent `status --session <id>` reported `session_state: on`, `source: auto:project` for all four | Four Haiku 5.5 runs, one project; not a compliance rate |
| Hook execution | `--output-format stream-json --verbose --include-hook-events` exposed each `SessionStart:<matcher>` event with `exit_code` 0, `outcome` `success` and the exact stdout | Hook output is host-level evidence of emission; model receipt is evidenced separately |
| Other cases (hook-level) | Cases 3, 5, 7, 9 and 10 ran on `fa3d363`; cases 4, 6 and 8 ran on `4343510`; each passed. Between those candidates and the final one the changes touched the hook wording for activation and the controller's flag validation, not the matchers or the resolver | Not re-run on the final commit; labelled with the candidate they ran on |

Case 2 on the final candidate. The hook now ends its activation instruction with `Optional flags: --complexity (optional: low|medium|high|super_high); --instruction-context (optional, a JSON object of host facts, normally omitted). Do this check before answering the user's first request; if it is skipped the session stays off.`:

| Run | Prompt | Session | Tool calls and result |
| --- | --- | --- | --- |
| 1 | hello | `6658e79a-8953-4f17-a14e-d2d04128ff27` | Skill, `status`, an audit/`--help` check, an instruction-file listing, then `on --source auto:project --platform claude --complexity low`; ledger `source` `auto:project` |
| 2 | hello | `ee2720a5-a8f4-47fb-b0ef-773520194345` | Skill, `status`, `on --source auto:project --platform claude`; ledger `auto:project` |
| 3 | hello | `67f49625-d7ff-4f51-8aa0-89c53de81898` | Skill, `status`, audit and listing checks, `on --source auto:project --platform claude`; ledger `auto:project` |
| 4 | worktree question | `e5b489a5-e728-4cad-ace1-1be91c04c1f5` | `status` first, Skill, instruction-file checks, `on --source auto:project --platform claude --complexity low`; ledger `auto:project` |

The project's ledger holds five session rows: `setup-1` (`explicit`) and the four sessions above (`auto:project`). Each model reply disclosed the activation and its `auto:project` source and did not claim to verify its own effort.

Earlier-candidate hook-level evidence (each in a fresh `git init` temp project, preferences redirected with `OPTIMAX_PREFS_PATH`, `~/.optimax` never created; probes excluded memory notes and skill listings):

| # | Candidate | Requested | Observed |
| --- | --- | --- | --- |
| 1 | final `22a4b0a` (re-run) and earlier | No default set; startup | Hook exit 0, empty output; the model answered NO and quoted nothing |
| 3 | `fa3d363` | `off --scope project` persisted | Hook output empty, exit 0; model answered NO even though a ledger existed |
| 4 | `4343510` | Default on, `OPTIMAX_AUTOACTIVATE=0` | `resolve` reason `kill_switch`; hook output empty; model answered NO |
| 5 | `fa3d363` | Project preference edited to `activation-v0` | `resolve` returned `reconfirm_required`; hook emitted only `Optimax: a saved default is from an older activation policy and no longer applies. Do not activate Optimax. ...`; the model quoted it verbatim when asked for context blocks mentioning "policy" |
| 6 | `4343510` | `--resume` of the activated session | `SessionStart:resume` fired; the text restated the enabled-session execution contract and ended `This is a reminder, not enforcement.`; the model quoted it |
| 7 | `fa3d363` | `OPTIMAX_DEFAULT=on`, `OPTIMAX_USER=acceptance-user`, no preference files | Context named `auto:env`; stop hint named unsetting `OPTIMAX_DEFAULT`, `OPTIMAX_AUTOACTIVATE=0`, or `off --scope project` (a project off overrides the env default) |
| 8 | `4343510` | `/compact` and `/clear` as print-mode prompts on the resumed session | `SessionStart:compact` fired with compact-style text; `SessionStart:clear` fired for a new session id with startup-style context; the model's handling afterwards was not probed |
| 9 | `fa3d363` | A forged, schema-valid `.optimax/activation.local.json` with the correct `root`, committed with `git add -f` in a git project and cloned | `resolve` unset for origin and clone; hook empty on the clone; no Optimax context reached the model |
| 10 | `fa3d363` | User preference at `OPTIMAX_PREFS_PATH` chowned to uid 12345 (run as root) | Still applied as `auto:user`; the model quoted the context and the session id |

Five `claude` runs were used on the final candidate: one case 1 sanity run and four case 2 activation runs.

Explicit limits: print mode only (no interactive TUI); Linux only (no native Windows); no cloud Claude Projects or account-synced plugin hooks, and no real FUSE mount; no marketplace or main-profile installation (session-only `--plugin-dir`); no Codex hook execution (see the Codex note); Haiku 5.5 only for the final activation test, so no cross-model or statistical compliance claim; issue #2 is mitigated by re-injected wording, not prevented or enforced; no Advisor or Executor dispatch was exercised. The hook command path is a per-session temporary extraction of the archive. Raw streams, credentials and paths beyond temp fixtures are excluded.

## v0.2.0 live host qualification — 15 November 2026

The live runs below qualify released runtime commit `4a39c1e2740a9459f0c9777a5194f4da5cc797c3`. Codex independently matched its installed runtime bytes to that source. Claude independently tested the exact ZIP SHA-256 `754dffe1f8aee86a1bb186309ff10c92acd961cb4d0ac34d593bde4e07e03977`; separate prior archive/source qualification matched all 20 archive files to that release's source bytes (20/20). That separate qualification supplies the ZIP-to-source mapping; the Claude workstream did not independently establish it. The subsequent documentation-only reporting commit is not a newly tested executable candidate. Historical candidate/source suites and earlier release records below retain their own dates and snapshots; fixture TDD does not establish a new release-code repair or complete release qualification.

| Area | Observed live evidence | Limits |
| --- | --- | --- |
| Codex installed discovery and controls | CLI `0.167.0-alpha.4.1`; enabled installed v0.2.0 discovered without a supplied skill path; 13 runtime files matched released source; status/on/repeated on/off and fresh-session default passed | Sol Medium independently established by native metadata; completed before later Luna Extra preference and accepted by user; no Luna test |
| Codex actual dispatch and TDD | Real native Advisor and Executor assignments; tests-only pause; root independently observed seven methods with three expected failures before repair; same Executor resumed; focused/full 7/7 and example passed | Helpers requested Sol XHigh / Terra Low; effective helper receipts unavailable; root trace supports ownership without complete per-child transcripts |
| Claude discovery and controls | CLI `2.1.283`; exact v0.2.0 ZIP SHA-256 `754dffe1f8aee86a1bb186309ff10c92acd961cb4d0ac34d593bde4e07e03977`; session-only plugin discovery, on/repeated on/off, actual same-session resume and separate fresh-session default observed | Claude workstream independently verified archive/discovery, not source/publication mapping; Haiku 5.5 model observed, requested xhigh effort unverified |
| Claude actual dispatch and TDD | Native local Advisor/Executor children; requested Opus 5.5 Medium and Haiku 5.5 High, exact response models observed; seven tests with 16 expected behavioral failures before repair, then seven passed; independent final suite passed | Session-only exact agent definitions overcame per-call schema limitation; effort/receipt authenticity unverified; root's later in-memory red replay printed failures but exited zero and is corroboration only |
| Isolation and learning | Disposable projects/identities; final policies off; preserved runtime/configuration evidence; no fabricated receipts, assessments or learned scores | Native traces addressed fixture ledgers; Codex did not snapshot every real ledger; no adaptive-learning or savings claim |
| Subscription constraints | Claude isolated first-party Max authentication, no API key substitution; extra usage/spending disabled with zero limits and used credits; final weekly utilization 55% | Expired authentication blocked initial work until user authentication; CLI cost estimates/usage counters are not monetary charges |

Detailed actual host IDs, dispatch evidence, red/green commands, evaluator corrections and coverage limits are recorded in [Codex acceptance](CODEX-ACCEPTANCE.md#installed-v020-live-acceptance-2026-11-15) and [Claude acceptance](CLAUDE-ACCEPTANCE.md#live-v020-acceptance-2026-11-15). Preliminary ephemeral/digest errors, protected-read fallback, interrupted pre-steering Claude inspection and stale extraction paths are disclosed there rather than counted as passed cases. Native Ultra/Ultracode, compaction, parallel Executor execution, universal interception, provider-authenticated helper effort, learning, full runbook coverage and native Windows remain unverified by these runs. These live fixtures do not independently establish current catalog mapping, publication, automation state or the complete review sweep. Private evidence paths, identities, credentials and raw logs remain excluded.

## Historical candidate records

## 0.2.0 unpublished candidate — 9 November 2026

This source candidate adds Review Ladder, the Opus Max policy and audit corrections. It is not a published release. No v0.2.0 tag, download digest, catalog update or live installed-host result is established by the local checks below. Historical v0.1.1 artifact hashes and v0.1.0 native Codex acceptance remain separate evidence.

Activation-audit changes made after the recorded snapshots require their own qualification. The historical test snapshot's exact identity is unavailable in this record; the native forward evaluation identifies its own snapshot below. Neither establishes live audit behavior or complete host instruction discovery.

| Area | Observed candidate evidence | Scope |
| --- | --- | --- |
| Python suite | `python3 -B -m unittest discover -s tests`: 184 tests passed on macOS | Historical snapshot, exact identity unavailable; previous baseline was 183 tests and one candidate-version packaging regression was added. Coverage included the since-removed standalone installer. |
| Release metadata TDD | `python3 -m unittest discover -s tests -p test_optimax_packaging.py` first ran seven tests with four expected assertion failures: three emitted ZIP manifests identified 0.1.1 rather than 0.2.0, and the changelog lacked the candidate heading | Parent independently observed the red result before authorizing the version edits; historical snapshot identity unavailable |
| Packaging green | `python3 -B -m unittest discover -s tests -p test_optimax_packaging.py`: seven tests passed after the three manifest versions and changelog were updated | Historical snapshot identity unavailable; covered emitted archives, source-byte and changelog agreement, deterministic output, the since-removed standalone installer, and exclusion of private state. This does not establish current candidate coverage. |
| Review Ladder bundle | Earlier packaging regressions required all three runtime assets: `SKILL.md`, `agents/openai.yaml` and `references/report-template.md` | Historical snapshot contained both skills in the plugin and Optimax alone in a standalone archive; evidence for the current plugin-only candidate remains pending |
| Review sequence acceptance | Complete eight-rung qualification remains pending | A prior Terra Low review of an earlier candidate does not establish qualification of this release candidate or later changes |
| Native hosts and publication | New plugin-command discovery, published catalog resolution, Claude live acceptance and native Windows execution remain unverified | Instruction and portable regression coverage do not establish live host acceptance |

Commands ran through RTK. The historical full suite emitted the expected duplicate-ZIP warning from the malformed-archive fixture. Those local source tests covered the controller, policy contracts, review instructions and archive builder on that historical snapshot; static instruction checks do not prove a host executed the complete review ladder. No published artifact hashes are claimed for this candidate.

### Issue #2 ownership and native forward evaluation

The [issue #2](https://github.com/alo-exp/optimax/issues/2) candidate makes substantive Executor ownership explicit and adds readiness checkpoints around test, implementation and documentation work. Supported requested model and effort controls can permit dispatch without an effective-setting receipt; unknown effective settings must not produce learned scores. Recovery after work has already begun must identify the earlier unprepared work and apply the contract prospectively, without claiming retroactive compliance.

The [native forward evaluation record](CODEX-ACCEPTANCE.md#candidate-forward-evaluation-2026-11-09) identifies the evaluated snapshot and its limits. A fresh Codex CLI run read the copied candidate skill, dispatched an Advisor and a bounded Executor, and showed an Executor ownership checkpoint. The recorded root changes were controller-request and readiness metadata; the completed fixture contained the repair, regression tests and usage documentation. The root verified the test-only phase before authorizing production changes, and an independent evaluator reproduced the intended regression failures against the seeded implementation and observed the repaired fixture passing.

This is scoped evidence for that snapshot and task. It does not establish complete child patch traces, effective helper model/effort receipts, parallel Executor scheduling, adaptive cost routing, direct fallback, late correction, compaction recovery or universal enforcement against root actions. The disposable ledger learned no scores. A later checkpoint-history repair falls outside that native run. Final source qualification and the complete eight-rung review sweep remain pending; the candidate remains unpublished. Historical native runs below retain their original release scope, and no Claude or native Windows result is added here.

## 0.1.1 prerelease qualification — 9 November 2026

Optimax v0.1.1 included [Windows support PR #1](https://github.com/alo-exp/optimax/pull/1) and its follow-up corrections: a stable per-project lock in the resolved user profile, contention-only retries, and propagation of permanent lock failures. Controllers must share the same resolved profile with a writable local `~/.optimax/locks` cache; network filesystems remain unsupported.

| Area | Observed evidence | Scope |
| --- | --- | --- |
| Python runtime and release builder | 133 tests passed on macOS with Python 3.15.0 | Included seven portable Windows-lock regressions; native Windows was not available |
| Release metadata | All three emitted plugin manifests identified 0.1.1 and matched the qualified 0.1.1 source bytes | Checked against the changelog release at that qualification |
| Archive integrity and contents | Both ZIPs passed CRC checks; 14 skill files and 17 plugin files matched the qualified source | The deterministic allowlist excluded private ledgers, caches and tests |
| Fresh standalone installation | The emitted skill installed into a disposable directory, installed bytes matched the archive, and controller status exited successfully with `enabled: false` | Package installation and controller smoke; not a new native Codex frontend qualification |
| Windows locking | Portable regressions covered real process exclusion across different temporary environments, permanent errors, contention, retained cache locks, unavailable-cache failure and cleanup | Used a real POSIX lock adapter; native `msvcrt`, Windows ACL and rename behavior were not exercised by that qualification |
| Native host acceptance | The recorded Codex frontend evidence below remains specific to v0.1.0; the historical authorization specified an execution window starting Tuesday 10 November 2026, 14:00 Australia/Sydney | No new native frontend acceptance is claimed for this release |

The packaging integration regression was added before the version changes. The focused command `python3 -B -m unittest discover -s tests -p test_optimax_packaging.py -k test_release_archives_match_current_changelog_and_runtime_sources -v` first failed with three expected emitted-manifest version mismatches (`0.1.0` versus `0.1.1`), then passed after the manifest bump. The primary agent independently observed both phases and ran `python3 -B -m unittest discover -s tests`: 133 passed. Commands ran through RTK with bytecode writing disabled. The duplicate-ZIP fixture emitted the expected warning during those malformed-archive tests.

| 0.1.1 artifact | Bytes | SHA-256 |
| --- | --- | --- |
| optimax-skill.zip | 50,686 | 44a208e8f18e6adfc479b68a89002467455d9303a2124cf76721837169f14412 |
| optimax-plugin.zip | 51,853 | 7b0ea27b07a823829fed1a341604f26cc38c93de9e6155bc0f21c94c3b85c4d5 |

The [v0.1.1 release](https://github.com/alo-exp/optimax/releases/tag/v0.1.1) identifies the delivered tag and assets. That qualification required both host catalogs in [alo-labs/agent-plugins](https://github.com/alo-labs/agent-plugins) to pin that tag and its exact commit; catalog publication and installed-host updates are separate checks. Website source was unchanged by the 0.1.1 packaging update, so its dated acceptance records below remain historical.

## Historical 0.1.0 verification

Website qualification updated 2026-11-08 Australia/Sydney. The selected Circuit production homepage and CMF copy passed 123 Node tests, the static build and 138 isolated Chromium cases across root-domain and GitHub project-prefix builds. Original plugin v0.1.0 evidence is retained for that release's runtime. Local rendered acceptance, CI publication and post-deployment HTTP verification are distinct gates; no universal native integration or measured savings are claimed.

| Area | Observed evidence | Status |
| --- | --- | --- |
| Shared Python runtime and release builder | 125 tests passed; historical policy IDs and event lineage preserved | Passed |
| Website behavior | 123 Node cases covering production Circuit/CMF copy, both deployment paths, theme/error/cross-tab behavior, keyboard/clipboard/search, historical previews and preserved Help; 17 articles and 40 indexed sections | Passed locally at that qualification; local checks alone did not establish publication |
| Portable plugin manifest (historical; the root manifest was removed in v0.3.1 because Codex prefers it and ignores plugin hooks) | Published Agent Plugins JSON schema validation passed | Passed |
| Standalone skill | Official skill validator passed on fresh extraction | Passed |
| Release contents | 14 standalone and 17 plugin files matched the qualified 0.1.0 source; the archives contained no personal ledger, tests, caches or session reports | Passed |
| Installed controller | Fresh install, no-overwrite, disabled status, explicit/idempotent on, off, recovery, malformed native context and disabled preparation checks | Passed in disposable fixtures |
| Codex direct helper path | Real prepared Advisor/Executor calls used the controller before and after rename; native runtime banners independently established the exact model and effort for those observed direct executions | Passed for observed direct executions |
| Codex native plugin registry and CLI frontend | Global v0.1.0 installed/enabled from the pinned unified catalog; actual CLI 0.166.0-alpha.6 discovered its installed skill and passed on/off, idempotence and same-ID process recovery | Passed on tested client; unrelated settings preserved |
| Claude package | JSON manifests, layout, component paths, namespace and shared Claude ladder/controller cases checked independently | Static checks passed |
| Claude live execution / Ultracode | Not invoked before the authorized quota-reset window in the historical record | That historical qualification did not establish live acceptance |
| Historical Circuit rendering and interaction | 138 local isolated Chromium cases at both deployment bases, including Sora/Help Mona fonts, saved themes, clipboard, FAQs, text/connector clearance, full first-viewport install actions and focus contrast | Passed locally; the built-in browser was disabled and the Mac locked during that qualification |
| Public website access | Last recorded completed publication before Circuit promotion: commit 36f5533, Actions run 42397684799, all 55 generated files returned HTTP 200 and matched the qualified build byte for byte | Historical publication passed; check the current workflow and post-deployment result for newer revisions |
| Custom domain | The historical record said optimax.alolabs.dev awaited a separate GitHub Pages cutover, with eventual CNAME alo-exp.github.io; no DNS changes were made during that work | Pending at that time; check current DNS and deployment separately |
| Tuesday automation | On 7 November 2026, the acceptance record reported an active one-occurrence heartbeat for 10 November at 14:00 Australia/Sydney (03:00 UTC) | Historical scheduling evidence only; that record established no later configuration revalidation or execution result |
| Fresh Codex session | A second real native Terra Low session discovered the plugin and returned disabled status under its distinct actual thread ID; fixture ledger hash unchanged | Passed; not a compaction test |

Publication evidence: signed plugin commit [`54540db`](https://github.com/alo-exp/optimax/commit/54540db3ea74374677438995d9fce83b58e1441d), signed tag and [v0.1.0 preview release](https://github.com/alo-exp/optimax/releases/tag/v0.1.0); signed marketplace commit [`bd142cc`](https://github.com/alo-labs/agent-plugins/commit/bd142ccb3ecb5c0bb0572aedc5be76666a97c842). At that publication, both catalogs pinned the tested plugin SHA, and release digests matched the historical table below. The website was migrated from the earlier Sites preview to GitHub Pages from signed commit [`de88199`](https://github.com/alo-exp/optimax/commit/de88199e617c0d3fb4a4fa97f41f7b98a95b08ba); [Actions run 42373055544](https://github.com/alo-exp/optimax/actions/runs/42373055544) passed build and deployment. Its upstream actions emitted Node 20 deprecation and Ubuntu image-migration notices while completing successfully. Browser rendering was unverified at that migration; the historical Circuit qualification below records later rendered acceptance for that earlier candidate. [Current website workflow runs](https://github.com/alo-exp/optimax/actions/workflows/pages.yml) identify the tested revision and deployment status.

## Reproduce source checks

```sh
python3 -m unittest discover -s tests -v
python3 build_release.py --output dist
cd site
npm ci
npm test
npm run build
```

Use a trusted output directory under exclusive control during the build. If `dist` contains the older `optimax-skill.zip`, the builder rejects it; pass a fresh output directory with `--output` instead. A normal rebuild intentionally replaces the plugin archive, and a concurrent uncooperative replacement may be overwritten.

The native plugin commands are documented in [INSTALL.md](../INSTALL.md). Run them in an authorized host session; passing the Python suite is not a replacement for actual plugin installation/discovery.

## Historical 0.1.0 release archives

| Artifact | Bytes | SHA-256 |
| --- | --- | --- |
| optimax-skill.zip | 49,950 | 5ad8fb61608d9c5dd2fc3a121d7355dc17887d77501bf3812e997b60f901dfc9 |
| optimax-plugin.zip | 51,116 | ecabeda99861e3cb384b92ce5a706cf3d6602eac3ff9364085a395c0452342fa |

For the historical two-archive builder, deterministic ZIP metadata and an explicit runtime allowlist were used. It staged both archives before replacing existing outputs and rolled back caught promotion failures. Persistent rollback failure preserved recovery backups. Two separate archive renames were not a crash-atomic transaction; builds were serialized, and release hashes required checking before upload. This record does not establish build evidence or complete qualification for the later plugin-only candidate.

## Historical TDD and review

The earlier qualification recorded red→green regressions covering the renamed archive contract, included license, organization metadata, staged release failures, promotion/rollback failures and search keyboard boundaries. Independent review found and prompted repair of stale invocation instructions, the archive overwrite failure and initial ArrowUp selection. The strengthened default-install-destination assertion and real-DOM integration expansion were added after their initial implementation; they are retrospective coverage, not a completed original TDD cycle for those particular assertions. No failures were hidden, tests skipped or thresholds weakened.

The private runtime ledger remains per project/user under model-perf/ and is excluded from the public repository and archives. A public rename did not rewrite optimal-ultra-ladder-v1/v2/v3 policy identities, epochs or existing event history. Tests that simulate quality scores or native context do not establish real helper execution or real Ultra/Ultracode access.

See the [native Codex acceptance record](CODEX-ACCEPTANCE.md) and [deferred Claude runbook](CLAUDE-ACCEPTANCE.md). Recheck the automation state before relying on it; update qualification claims only from observed host evidence.

> Note, 1 December 2026: the website described in the three historical website sections below was replaced by a new site built from scratch. The `site/MESSAGING.md` file and the six old test files `site/tests/theme.test.js`, `site/tests/theme-contrast.test.js`, `site/tests/site-contract.test.js`, `site/tests/homepage-production.test.js`, `site/tests/pages-paths.test.js` and `site/tests/pages-workflow.test.js` no longer exist at this revision; they remain in git history. `site/DESIGN-SYSTEM.md`, `site/tests/` and `site/e2e/` remain current. The current site is described in [GITHUB-PAGES.md](GITHUB-PAGES.md).

## Historical GitHub Pages migration evidence

- `node --test tests/pages-paths.test.js` from `site/`: six initial tests failed before production changes on missing deployment-prefix/configuration behavior, then passed after implementation. The primary agent independently reran those regressions against archived `f6d2701` and confirmed six expected failures.
- `node --test --test-name-pattern='complete generated graph' tests/pages-paths.test.js`: a subsequent robots-boundary assertion failed for both prefixed variants before the Allow path repair, then passed. Seven deployment tests at that qualification covered the default project URL, the configure-pages URL without a trailing slash, root-domain mode, every generated local target/anchor, invalid configuration before cleanup, and built-client fetch/result/Enter/error behavior.
- `node --test tests/pages-workflow.test.js`: failed with the expected missing-workflow assertion before the workflow was created, then passed. Independent review checked the official pinned action contracts. Additional characterization assertions were added from a passing baseline for existing correct credential, action-identity and success-gating behavior; no artificial red phase is claimed for those assertions.
- `npm test` and `npm run build`: 17 tests passed and the static build succeeded. Generated-artifact review found 27 intended public files, no symlinks and no source, credential, configuration or learning directories.
- GitHub Actions completed the same tests, build, upload and deployment successfully. HTTPS checks verified all 27 generated files byte for byte at the project URL, plus the custom nested-route 404. Browser access was disabled and the Mac locked during that migration. Custom-domain DNS was not changed.

## Historical purple themes and CMF messaging update

The supplied Content Messaging Framework v3.0 informed the product-page definition, compact audience/problem/future sequence, mechanism, inspectable proof, benefits, objections before installation, and first-session guidance. `site/MESSAGING.md` (since removed) records the adaptation and evidence boundaries. No conversion statistics, testimonials, scarcity or outcomes were invented. That update presented useful parallelization alongside model routing, with verified-capacity, dependency and ownership limits.

Observed TDD and regression evidence (commands from `site/`):

- `node --test tests/theme.test.js`: 26 initial behavioral failures against an empty seam, then 26 passes. Three additional characterization cases established later-body binding, next-page restore and early cross-tab synchronization. `node --test --test-name-pattern='clear' tests/theme.test.js` then reproduced a cross-tab clear-all defect before its repair; the final theme suite recorded 31 passes.
- `node --test tests/theme-contrast.test.js`: eight expected failures before the palette change, then eight passes. A subsequent hovered-link regression reproduced 2.32:1 contrast on a technical surface before its scoped accent repair; nine cases at that qualification checked actual tokens, sampled gradients, reading/focus pairs, preference fallback and control contracts.
- `node --test tests/site-contract.test.js`: four expected assertion failures before shared markup/copy changes, then four passes. Existing install commands and navigation contracts were preserved. All 20 generated HTML pages in that build omitted the personal footer credit and included the early classic theme script and accessible shared control.
- `rtk test npm test` and `npm run build`: full local suite and build passed after the combined source was stable. Artifact review found 29 allowlisted public files, no symlinks, no personal credit, and 17 articles / 40 search sections.
- Independent content/source review found no material gaps and checked 282 local URL occurrences. Actual browser rendering, pointer/keyboard interaction and visual responsive acceptance were unverified for that update because built-in browser use was disabled and the Mac locked. Source-level CSS contracts and DOM tests are not presented as a rendered audit.
- Publication: signed source commit [`d579153`](https://github.com/alo-exp/optimax/commit/d5791538f672a3e9858a349ff52eef268b4b2826) and [Actions run 42375920332](https://github.com/alo-exp/optimax/actions/runs/42375920332). CI reported 61 tests, 61 passes, zero failures and zero skips; build and deployment succeeded. Live checks verified all 29 files byte for byte, the new heading, removed credit, early theme script, parallel positioning and custom HTTP 404. No DNS changes were needed or made.


## Historical Circuit production homepage and complete CMF copy

This qualification predates preview removal and later Help, control and capture changes. Its file counts, preservation claims and test results describe that earlier candidate, not the current one; consult the independent checks for the candidate being evaluated.

The user selected the existing Circuit direction. A `gpt-6.1-sol` subagent at Max rewrote the supporting homepage narrative using the supplied CMF v3.0 guide. `site/MESSAGING.md` (since removed) maps all 14 core components and eight companion sections, including justified compression and exclusions. The approved hero and subtitle were preserved in that promotion. Seven FAQs, a direct definition, scoped evidence, free-plugin versus model-usage charges, off controls and a first-session next step replaced the former supporting copy.

Observed qualification from `site/`:

- `rtk node --test tests/homepage-production.test.js`: both deployment fixtures first failed because the selected homepage stylesheet was absent; they passed after structural promotion. Before applying the revised copy, both failed on the expected old-title mismatch, then passed the complete accepted-copy contracts after integration.
- `rtk npm test`: 123 tests passed. At that qualification, historical preview copy tests used an attributable frozen body from commit 36f5533; their original assertions were retained at that qualification. The primary independently verified that fixture against the committed source.
- `rtk test npm run test:browser`: 138 cases passed across both deployment bases. Root coverage in those 138 cases included 320, 390, 768 and 1440 pixels in both themes, local fonts, fully visible installation controls, readable functional text, diagram clearance, all seven FAQ disclosures, actual clipboard behavior, theme persistence and focus contrast.
- Two classes of initial browser failures were test-model errors: reseeding storage on every reload and sampling the button fill instead of its offset focus outline. Those corrected tests preserved checks for explicit-choice persistence and the 3:1 focus-contrast requirement. These were test corrections, not production defect repairs.
- That build output had 57 files. All 54 previously published non-homepage files were byte-for-byte unchanged; `index.html` changed and `assets/homepage.css` plus `assets/homepage-theme.js` were added. Existing Help, all four historical previews, source fonts and shared controls remained intact in that build.
- The earlier qualification recorded fourteen ignored local captures covering full pages, native desktop/mobile openings, proof, all expanded FAQ answers and installation. This historical count does not establish their present availability. Rendered screenshots and public HTTP delivery checks have separate consumers; the former do not establish the latter.

At that qualification, publication remained gated by the [website workflow](https://github.com/alo-exp/optimax/actions/workflows/pages.yml), followed by HTTP byte comparison against the qualified build. That website qualification did not extend the dated plugin-host evidence above and did not establish Claude live acceptance, universal host support or measured time/cost savings.
