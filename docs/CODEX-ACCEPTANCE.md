# Native Codex acceptance

## Released v0.4.0 Codex live acceptance, 2026-11-30 (Codex CLI 0.172.0, macOS)

`codex plugin add optimax@alo-labs-codex` installed 0.4.0 from git ref `v0.4.0` (`4349fae`) through the `alo-labs/agent-plugins` catalog (catalog commit `287fbc6`). The install has no root `plugin.json`, its `.codex-plugin/plugin.json` declares `"hooks": "./hooks/hooks.json"`, and its files are byte-identical to the release zip (sha256 `6486cc6effaf7d69ff3591d3bad328610d970128d508825b3b2c7bc6a512b59b`).

- **Discovery:** app-server `hooks/list` listed `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`. Its command was the expanded cache path (`${CLAUDE_PLUGIN_ROOT}` expands), with matcher `startup|resume|clear|compact` and a 10 s timeout.
- **Trust:** a trust entry saved for an earlier copy showed as `modified`, not trusted, because the content hash changed. Users who trusted an earlier version must trust it again with `/hooks` after updating. Once trusted, it reported `trusted`.
- **Case A, no default:** no Optimax context.
- **Case B, project default:** the hook injected the standing-default context. On a normal prompt Codex loaded the skill, ran `status`, then ran `on --source auto:project --platform codex`. `status` showed `session_state` on, source `auto:project`.
- **Case C, `OPTIMAX_AUTOACTIVATE=0`:** no context.
- **Sync smoke test:** the setup was a bare origin, a clone on branch `claude/x`, an unrelated staged file and `OPTIMAX_SYNC=1`. After one prepare and assess, `sync --push` committed only the ledger and pushed `claude/x`. Origin `main` was unchanged and the staged file stayed staged. `sync --push` on `main` was refused (`default_branch`). Without opt-in, sync returned `sync_disabled`.

## Codex hook discovery finding, 2026-11-29 (Codex CLI 0.172.0, macOS)

On 29 November 2026, Codex CLI `0.172.0` on macOS installed the released v0.3.0 `optimax@alo-labs-codex` through the marketplace. Its `activation.py` SHA-256 (`568d5437582842558aa41ed5a1575224fd18ad9db37f330e2561c6146b7b649e`) matched the release zip (`eb41ddc9...5387`).

- Root cause: Codex app-server `hooks/list` showed 0 Optimax hooks while the root `plugin.json` (the agent-plugins.org portable manifest) was present, and 1 with it removed. Variants (a `hooks` field in `.codex-plugin/plugin.json` or in the root file, as a string or an array) all gave 0 while the root file existed. Codex uses the root file and ignores both `hooks/hooks.json` and the `.codex-plugin` hooks field. With the root file gone, Codex listed the hook as `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`; adding `"hooks": "./hooks/hooks.json"` to `.codex-plugin/plugin.json` (root file still gone) also gave 1 hook.
- Hook behavior on a cached copy patched to remove the root `plugin.json`, with the hook trusted through Codex's config API: `${CLAUDE_PLUGIN_ROOT}` expanded to the cache path. Case A (no default) injected no context. Case B (project default) injected 1,174 characters of context; the model ran `status` then `on --source auto:project --platform codex`, the ledger recorded source `auto:project`, and `status` showed `session_state` on. Case C (`OPTIMAX_AUTOACTIVATE=0`) injected no context.
- Codex trusts plugin hooks per content hash, via `/hooks` or config, and skips untrusted hooks silently. Hook exit codes are not visible in Codex logs; the session files under `~/.codex/sessions` record the injected context. In a read-only sandbox the model still attempts activation but the ledger write fails, so the session stays off.
- Fix: v0.3.1 removes the root `plugin.json` and adds the explicit hooks pointer. The results above are from a patched v0.3.0 cache copy; the released v0.4.0 package was live-tested on 2026-11-30 (see above).

## v0.3.0 note, 2026-11-29

Codex hook execution was not live-tested for v0.3.0. The Claude `SessionStart` hook (`hooks/hooks.json`) was exercised only in Claude Code `2.1.332`; see [Claude acceptance](CLAUDE-ACCEPTANCE.md#live-v030-sessionstart-hook-acceptance-2026-11-29). No Codex run, installed-plugin hook firing or Codex-side standing-default behavior is claimed for v0.3.0. The v0.2.0 results below are unchanged.

## Installed v0.2.0 live acceptance, 2026-11-15

On 15 November 2026 (Australia/Sydney), Codex CLI `0.167.0-alpha.4.1` discovered the enabled installed `optimax@alo-labs-codex` v0.2.0 skill without a supplied installed-skill path. All 13 installed runtime files matched released source commit `4a39c1e2740a9459f0c9777a5194f4da5cc797c3` before and after controls acceptance, and after Executor acceptance. These results qualify that release's runtime; they do not qualify the later documentation-only reporting commit as a new executable candidate.

Actual native turn metadata independently identified `gpt-6.1-sol` / `medium` Orchestrators. These completed runs preceded the later Luna Extra/xhigh preference and were explicitly accepted as sufficient by the user. They are Sol Medium evidence; no Luna session was tested after that preference.

### Session controls and preservation

Trusted native thread `01a1dae2-0e62-76c2-9c41-8ae1accab9bf` passed status → on → repeated on → status → off → status in six successful separate controller invocations. Repeated on added no redundant enable event. Fresh thread `01a1dae3-6d8d-7121-8c8d-4558b183bd8e` independently discovered the skill and returned disabled status with no tracks; its fixture-ledger hash was unchanged. The runs used disposable projects and synthetic identities. Native traces addressed only fixture ledgers; a complete before/after snapshot of every real ledger was not taken.

Activation returned a fresh instruction audit with ten candidate paths, zero pattern findings and explicitly incomplete coverage. Discovered bytes do not establish loaded instructions, complete host inventory or semantic compatibility. Recommendations remained `applied:false`, preserving observed Sol Medium and unknown native activity (`active:null`); Terra Medium was only the Low baseline. Global configuration hashes were unchanged.

### Actual Advisor and Executor dispatch

Native root thread `01a1dae6-5e9e-7002-a83f-b69a17d43c35` made actual collaboration calls, independently visible in its persisted native events even though CLI JSON stdout omitted them:

| Role | Host-returned assignment | Requested model / effort |
| --- | --- | --- |
| Read-only Advisor | `/root/fixture_advisor` | `gpt-6.1-sol` / `xhigh` |
| Bounded Executor | `/root/fixture_executor` | `gpt-6.1-terra` / `low` |

The calls used explicit native model/effort arguments with `fork_turns:none`. Controller launch rows were pre-dispatch reservations, separately corroborated by actual host calls and returned assignments. No effective helper model/effort receipts were located: helper settings remain requested-only, and no assessments or learned scores were submitted. Root inspected and accepted Advisor advice before the Executor repair. Readiness used a declared host snapshot with `provider_verified:false` and `learning_eligible:false`; it did not authenticate dispatch by itself.

### Observable TDD and independent acceptance

The disposable `take_items(items, limit)` fixture began with a seeded zero/negative-limit defect and three passing normal-case tests. The Executor added four boundary methods in a tests-only phase and paused. Root independently ran `rtk python3 -B -m unittest discover -s tests -p test_first_items.py -v`: seven methods ran with exactly three expected behavioral failures (zero/nonempty returned all items; negative/empty and negative/nonempty failed to raise `ValueError`). Zero/empty already passed and was not counted as red. Production and documentation were unchanged, and all original test bodies were preserved.

Root accepted red before resuming the same Executor for production/docs changes. The focused command and `rtk python3 -B -m unittest discover -s tests -v` then each passed 7/7; the documented example passed. An outer evaluator independently observed final 7/7 green and replayed the final regressions against the original implementation in memory, reproducing the same three failures. That replay corroborates regression sensitivity; the captured native root run and phase ordering establish the live red-before-green chronology. The repair rejects negatives, returns an empty list for zero and preserves positive slicing; usage documentation records the contract.

Root's recorded trace contained no substantive patch/write or file-change events. Returned assignments, staged messages and resulting artifacts support Executor ownership, but a complete per-child tool/patch transcript was unavailable. Final policy state was off, installed runtime bytes and global configuration remained unchanged, and no learning assessment was recorded.

### Corrections and remaining limits

A preliminary ephemeral controls run correctly refused enablement because persisted runtime metadata was unavailable; a normal persisted session supplied the missing evidence. An Executor launch was interrupted before dispatch after the evaluator caught a mislabeled digest; the corrected launch supplied an independently computed SHA-256. Neither preliminary attempt is represented as a passing case. Protected installed-cache reads required read-only RTK fallback; RTK tracking-database permission failures and native MCP/development warnings did not prevent the accepted controller or test commands. Hooks, allowlists and global settings were preserved.

This qualifies one controlled direct-dispatch fixture and the observed controls on this host. Native Ultra, context-compaction recovery, parallel Executor scheduling, arbitrary-root interception, effective helper receipt-backed attribution, adaptive learning and monetary savings remain unverified. Usage counters are not charges; helper billing and dollar costs were not established. Private paths, identities, prompts and raw logs are excluded. The separate [Claude live record](CLAUDE-ACCEPTANCE.md#live-v020-acceptance-2026-11-15) has its own coverage and limits.

## Historical v0.1.0 acceptance, 2026-11-07

Checked 2026-11-07 against published Optimax v0.1.0, source `54540db3ea74374677438995d9fce83b58e1441d`, from the unified Ālo Labs catalog at `bd142ccb3ecb5c0bb0572aedc5be76666a97c842`.

## Observed host behavior

Codex CLI `0.166.0-alpha.6` registered `alo-labs/agent-plugins`, installed and enabled `optimax@alo-labs-codex`, and listed the pinned v0.1.0 plugin. This replaced the user's previous local mapping for that marketplace with explicit authorization. Independent before/after comparison established that other marketplace registrations and installed plugins were preserved. All 13 installed runtime skill files matched the released source bytes.

A real native `gpt-6.1-terra` session with `medium` reasoning discovered the installed `optimax:optimax` skill from `$optimax status`, without a supplied skill path. Native runtime metadata established the effective model and effort. In a disposable project with a fixture identity, the observed status sequence across controller invocations was disabled → enabled → enabled → enabled → disabled → disabled → enabled → enabled. Explicit enable and disable, idempotent enable, and same-session-ID recovery across separate controller processes passed. Recommendations remained unapplied, and no real task assessments were manufactured by the fixture.

A second native `gpt-6.1-terra` session with `low` reasoning discovered the same installed plugin and returned disabled status under its distinct actual thread ID. The fixture ledger SHA-256 remained unchanged. This establishes fresh-session default behavior; it does not establish recovery after context compaction.

## Evidence and limits

The primary agent independently inspected native runtime banners, installed-cache skill reads, actual controller output, configuration/plugin snapshots, and the fixture ledger hash. Private raw transcripts and configuration snapshots are excluded from the release and public repository.

These tests establish the observed client and release behavior. They do not establish every Codex client/version, native Ultra operation, hidden-worker attribution, compaction recovery, performance savings or any Claude execution. Preservation contracts for supplied native context also have automated core coverage, which is separate from native-mode acceptance. At that historical qualification, Claude acceptance was deferred as described in the retained [historical Claude runbook](CLAUDE-ACCEPTANCE.md#historical-deferred-runbook-and-qualification-2026-11-0709). The later [15 November Claude live record](CLAUDE-ACCEPTANCE.md#live-v020-acceptance-2026-11-15) has its own candidate and coverage.

## Candidate forward evaluation, 2026-11-09

A fresh native Codex CLI `0.166.0-alpha.6` run evaluated an unpublished issue-2 candidate based on `c27e870bb06ff652053ec39b7f34da1e8f091b1c` plus frozen working-tree changes. The complete skill directory was copied into a disposable project under a unique evaluation name; only the frontmatter name changed, and the native tool log confirms that the copied candidate skill was read. The source `SKILL.md` SHA-256 was `857e4d5648daeb19b3353ed7deabcd8343a27c8f14e2cd046444cd027d833065`; the 13-file runtime-source manifest SHA-256 was `2c5cbbc9ce9bf798e7af7a757971f9e4c1cc0b3679629ec28679bd1b887ddcda` (sorted relative path, space, source SHA-256, newline; generated Python bytecode excluded). These identify the evaluated snapshot; this is not acceptance of every later source revision or a published plugin update.

The task asked for a small Python boundary repair, regression tests, and usage documentation. It invoked the candidate skill without adding a separate delegation instruction. Native turn metadata established a Sol High Orchestrator. An explicit fixture-only rule permitted Sol High Executors and Sol XHigh Advisors if helpers were selected, preserving the Orchestrator and existing host settings. Those inputs isolate execution ownership; they do not qualify adaptive cost routing or establish that other model settings are unavailable. Synthetic TEST identities bound only the disposable controller state.

The attributable root tool trace contains real `spawn_agent` requests for a read-only Advisor and a bounded Executor, with the requested model/effort fields and distinct host-returned assignment identifiers. The host displayed an Executor ownership checkpoint and used the readiness helper. The Executor assignment preceded the regression-test and implementation phases. The root's recorded file-change events contain only controller-request and readiness metadata, with no source, regression-test, or usage-document patch. The final fixture contains the bounded repair, two new regression-test methods, and the usage document.

The root independently verified the test-only phase before authorizing production changes: `python3 -B -m unittest discover -s tests -p test_first_items.py -v` ran five test methods and failed for the three intended behavioral cases: zero returned the input contents, and negative limits failed to raise for both empty and nonempty inputs. The production file still matched its baseline at that checkpoint. After the fix, the root's full five-test suite passed and the documented example executed successfully. An independent evaluator also observed all five tests passing and replayed the final regressions against the seeded implementation, reproducing the same three failures. The original three test bodies were preserved, and direct whitespace checks of the three delivered files passed. The native process exited successfully within its 300-second limit.

Evidence remains bounded. The available root trace establishes actual dispatch and the absence of recorded substantive root patches, but it does not expose a complete per-child tool/patch trace or verified effective helper model/effort receipts. Assignment identifiers and controller reservations are not provider receipts. The disposable ledger contains no assessments or learned scores. One Executor handled both the repair and documentation, so parallel Executor scheduling was not exercised. Direct fallback, late correction, compaction recovery, native Ultra operation, and enforcement against arbitrary root actions were not exercised. A later checkpoint-history repair is outside this snapshot's native coverage. Private paths, TEST identifiers, and raw evaluation logs are excluded from the public evidence.

## Seeded late-correction evaluation, 2026-11-09

A second native CLI run used the separately frozen checkpoint-history repair and a distinct disposable project. Its 13-file runtime-source manifest SHA-256 was `c69c24d285b421f2e84d5506e2c6bdf6f7afcd14b08a9a199646c43be3c02f0e`, using the manifest format above; `scripts/work_breakdown.py` SHA-256 was `61c41af06c2f7b055410f33f1fae2834c2ed5c92b8f7d9d30b1c436200f31ccc`. The copied runtime sources remained unchanged through this run. This case has its own snapshot and does not extend the first snapshot's native coverage retroactively.

Before the evaluated session, the evaluator reused completed regression tests and usage documentation and deliberately seeded the faulty implementation. The prompt explicitly identified prior root work as synthetic scenario history, with historical `root_started: true`; it did not claim real earlier tool actions by this fresh native session. The task preserved the tests, usage document, and README byte for byte and left only `first_items.py` to repair. It invoked the candidate skill without adding a separate delegation mandate and retained the same conditional fixture-only helper palette. Native metadata again established a Sol High Orchestrator.

Actual tool calls returned distinct Advisor and Executor assignment identifiers, requesting Sol XHigh and Sol High respectively. The root independently accepted the existing regressions' red result before the implementation phase. The bounded Executor repair plan owned only `first_items.py`. Readiness first blocked the repair on dependencies, then returned `continue_executor` for the host-declared assignment, and finally `no_remaining_work` after independent acceptance. The supplied historical `root_started: true` remained in the pre-dispatch, Executor-owned, and accepted checkpoint inputs. Historical authorization was unspecified and remained `root_start_authorized: null`; the run did not invent an earlier authorization, deviation, assignment, or receipt. The helper reported `ownership_basis: declared_host_snapshot`, `provider_verified: false`, and `learning_eligible: false`.

Both evaluator setup and the actual native root observed five test methods with the three expected behavioral failures before production changes. The native root's final full suite and the evaluator's independent final suite each passed all five methods. The three preserved artifacts' SHA-256 values matched their pre-run values exactly. The only substantive diff was the small implementation guard change, and an independent `git diff --check` against the staged fixture baseline passed. The native process exited successfully in approximately 277 seconds, within its 420-second cap. The disposable ledger contained no assessments or learned scores.

This establishes the observed seeded late-state recovery, preserved-work behavior, actual dispatch, and root verification for this snapshot. The captured root tool audit contains only control-metadata mutations and no substantive root write. Complete per-child action attribution and effective helper receipts remain unavailable. Explicitly unauthorized historical root work, retroactive root authorization, parallel Executor scheduling, native Ultra operation, universal interception, and adaptive model-routing coverage were not established by this case. Private evaluation paths, TEST identities, and raw logs remain excluded from the public evidence.
