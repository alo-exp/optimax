# Native Claude acceptance

## Live v0.3.1 acceptance, 2026-11-29

On 29 November 2026, Claude Code `2.1.332` (Linux, print mode, `--model haiku`) loaded the v0.3.1 archive (SHA-256 `5213f6c90a685a7ec1be60653e77e492ac03b5727ed806ba02a61020dc5c2f1b`, 100,605 bytes, 21 files, no root `plugin.json`, built from `5312b10`) through session-only `--plugin-dir <zip>`; init reported `optimax@inline` version `0.3.1`. Hook events were observed with `--include-hook-events`. No default: the SessionStart hook ran (exit 0) with empty output and the model reported no Optimax context. Project default (`on --scope project` in a fresh `git init` project): the hook injected the standing-default context, the model quoted it, and with `--allowedTools "Bash(python3:*)" Skill` a normal prompt ran `status`, loaded `optimax:optimax`, and ran `on --source auto:project --platform claude --complexity low`; `status` then showed `session_state` on, source `auto:project`, with one ledger row for that session. Without tool permission the model attempted the check, was blocked, and the session stayed off. `OPTIMAX_AUTOACTIVATE=0`: the hook ran with empty output and the model reported no context. User preferences were redirected with `OPTIMAX_PREFS_PATH`.

## Live v0.3.0 SessionStart hook acceptance, 2026-11-29

On 29 November 2026, Claude Code `2.1.332` (Linux, Python 3.13.18, print mode) loaded the v0.3.0 plugin archive (SHA-256 `eb41ddc941ad85f40dd5f5cd235a582f48ba15707ff5e296ff36db62dc515387`, 22 files, all byte-identical to `git show HEAD:<path>` at final candidate source commit `22a4b0adfe3f1ed6404bb3c100d14bb863237aee`; 449 unit tests passed) through session-only `--plugin-dir <zip>`; native init reported `optimax@inline` version `0.3.0`. The documentation edits recording this run follow that commit. Superseded candidates, not carried forward as final evidence: `4510d2bc1908eb22b19c20102f51e1064dd794e3`, `434351015e07d46757afd95742a3d065559be4bd`, and `fa3d363f7b1afe619d4dd1d110e8518474ddc66b` (archive `e523d00cd37cb0965b3d933a8606ccb26495c54036e423bdd613d7ccc506d31a`), on which Haiku activated 0 of 4 times. All model work used `--model haiku` (`claude-haiku-5-5`); effort was not requested or verified. The harness was a scratch directory outside the repository, with a fresh `git init` temp project per case, user preferences redirected by `OPTIMAX_PREFS_PATH`, and no real `~/.claude` settings or `~/.optimax` changes (`~/.optimax` remained absent). Hook execution was observed with `--output-format stream-json --verbose --include-hook-events`; model receipt was checked separately by asking the model to quote the context while excluding memory notes and skill listings.

**Activation rate on the final candidate: Haiku 5.5 activated in 4 of 4 case 2 runs** (same prompts as the `fa3d363` attempts; Sonnet not run because Haiku succeeded). That is four runs of one model, not a compliance rate.

| Case | Candidate | Requested | Observed |
| --- | --- | --- | --- |
| 1 No default | final (and earlier) | Startup with nothing set | Hook exit 0, empty output; model reported no hook context |
| 2 Project default and activation | final | `on --scope project` (user `acceptance-user`) in a git project (preference in `.git/optimax/`), then four new sessions allowed `Bash(python3:*)` and `Skill` | The hook named the `auto:project` default and session id and marked `--complexity` and `--instruction-context` optional ("normally omitted"), with "Do this check before answering the user's first request". All four runs (`6658e79a-8953-4f17-a14e-d2d04128ff27`, `ee2720a5-a8f4-47fb-b0ef-773520194345`, `67f49625-d7ff-4f51-8aa0-89c53de81898`, `e5b489a5-e728-4cad-ace1-1be91c04c1f5`) ran `status` then `on --source auto:project --platform claude` (two with `--complexity low`, none with `--instruction-context`). Independent `status --session` returned `session_state: on`, `source: auto:project` for each, and the ledger holds exactly four `auto:project` session rows plus the explicit `setup-1` row. The replies disclosed the `auto:project` source |
| 3 Persisted off | `fa3d363` | `off --scope project` | Hook output empty; no activation instruction |
| 4 Kill switch | `4343510` | Default on, `OPTIMAX_AUTOACTIVATE=0` | `resolve` reason `kill_switch`; hook output empty |
| 5 Policy mismatch | `fa3d363` | Preference edited to `activation-v0` | `resolve` reason `reconfirm_required`; hook emitted only the reconfirm line and `Do not activate Optimax`; the model quoted it verbatim; no activation |
| 6 Resume | `4343510` | `--resume` of the activated session | `SessionStart:resume` fired; text restated the enabled-session execution contract and ended `This is a reminder, not enforcement.`; the model quoted it |
| 7 Environment default | `fa3d363` | No preference files, `OPTIMAX_DEFAULT=on`, `OPTIMAX_USER=acceptance-user` | Context named `auto:env`; stop hint mentions unsetting `OPTIMAX_DEFAULT`, `OPTIMAX_AUTOACTIVATE=0` and `off --scope project` |
| 8 Compact and clear | `4343510` | `/compact` and `/clear` as print-mode prompts on the resumed session | `SessionStart:compact` fired with compact-style text; `SessionStart:clear` fired for a new session id with startup-style context; the model's later handling was not probed |
| 9 Forged committed preference | `fa3d363` | Schema-valid `.optimax/activation.local.json` with the correct `root`, committed (`git add -f`) and cloned | `resolve` unset for origin and clone; hook empty on the clone; no Optimax context reached the model |
| 10 User preference owned by another uid | `fa3d363` | `on --scope user` at `OPTIMAX_PREFS_PATH`, file and directory chowned to uid 12345 (run as root) | Still applied as `auto:user`; the model quoted the context and session id |

Cases 3 to 10 (other than case 2) were not re-run on the final commit; the changes after those candidates touched the hook's activation wording and the controller's flag validation, not the hook matchers or the resolver. Five `claude` runs were used on the final candidate (one case 1, four case 2).

Limits: print mode only, not the interactive TUI; no cloud Claude Projects, account-synced hook firing or real FUSE mount; no marketplace or main-profile installation; no Windows; no Codex; no Advisor or Executor dispatch in this run; Haiku 5.5 only, so no cross-model or statistical compliance claim; issue #2 is mitigated by re-injected reminder text, not prevented or enforced; the hook path is a per-session temporary extraction of the archive. Earlier sections below keep their original dates and scope.

## Live v0.2.0 acceptance, 2026-11-15

On 15 November 2026 (Australia/Sydney), Claude Code `2.1.283` loaded the exact v0.2.0 archive through session-only `--plugin-dir` and discovered `optimax:optimax` and `optimax:review-ladder`. The archive SHA-256 was `754dffe1f8aee86a1bb186309ff10c92acd961cb4d0ac34d593bde4e07e03977`. The coordinated source candidate was released commit `4a39c1e2740a9459f0c9777a5194f4da5cc797c3`; this Claude workstream verified archive identity and native discovery, rather than independently proving archive-to-source or marketplace publication mapping. Live results apply to that runtime, not the later documentation-only reporting commit.

### Runtime settings and subscription constraints

All acceptance Orchestrators after the user's steering requested `claude-haiku-5-5` / `xhigh` (Extra). Native init, assistant response model fields and canonical-model metadata independently identified exact Haiku 5.5. The served catalog advertised that model and effort; the CLI's older baked catalog emitted `unrecognized_model`. No alias substitution was used. Effective effort remains unverified: a supported request and actual response model are not a provider-authenticated model/effort receipt.

Expired default-profile authentication initially blocked model work. The user authenticated an isolated subscription profile before execution; native auth identified the first-party Max subscription and no API key source. Final weekly utilization was 55%; paid extra usage and spending remained disabled with zero limits and zero used credits. No API substitute, overage activation or spending-setting change occurred. CLI cost estimates and resumed-session counters do not establish subscription charges.

### Controls, recovery and actual dispatch

Disposable project/configuration and a synthetic identity isolated the run. Main trusted session `d98a5133-a58b-4b0c-af3b-876d8bbd9258` observed initial disabled status, explicit on, repeated on and enabled status. Independent ledger inspection found exactly one enable event. Actual CLI resume of that session recovered enabled state; separate fresh session `1b607a71-fb28-4a8f-9be8-5ee13c984baa` remained off and performed no dispatch or write. Final resumed off/status returned disabled and preserved completed files. Enabled ownership was Executor, with no Advisor authorization or automatic root fallback; off deferred to governing host policy with no blanket root permission. Recommendations remained unapplied and preserved Haiku and unknown native state.

The literal per-call Agent schema initially blocked exact requested controls because it exposed aliases and no effort argument. Installed CLI schema inspection established session-only `--agents` definitions supporting exact model strings and effort. Real Agent calls used those custom definitions without per-call alias overrides, and native `task_started` events identified completed `local_agent` children at spawn depth one:

| Role | Actual host assignment | Requested model / effort | Observed child response model |
| --- | --- | --- | --- |
| Read-only Advisor | `a8855f5e487491adc` | `claude-opus-5-5` / `medium` | `claude-opus-5-5` |
| Low Executor | `aa22e8ed520c9ed6f` | `claude-haiku-5-5` / `high` | `claude-haiku-5-5` |

Controller reservations were separate from those actual dispatch events and are not receipts. Child model fields identify exact response models, but effective effort and complete receipt authenticity remain unverified; no assessments or model-specific learning were submitted. Advisor advice preceded root's independent contract decision and Executor authoring. Root wrote only coordination requests outside the fixture; implementation/test write events were attributable exclusively to the Executor's parent tool-use ID. No persistent agent-definition file, real project ledger, existing plugin configuration or global settings were edited.

### Fixture TDD and independent acceptance

The Executor owned only `port_parser.py` and `test_port_parser.py`. It established the supplied reproduction baseline `def parse_port(value): return int(value)`, authored tests and observed behavioral red before implementation. Both phases ran `rtk proxy python3 -m unittest discover -s <disposable-project> -p test_port_parser.py -v` (the project placeholder redacts its private path). Red ran seven tests with 16 expected behavioral failures for missing `ValueError`/`TypeError`, without syntax/import/harness failure; the verbose body was partly truncated but the failure summary was retained. After repair, the same seven tests passed.

Native root independently reran green and reproduced all 16 failures against the exact baseline in memory. That corroborating replay printed failures but exited zero because runner status was not propagated; it is not the primary red gate. Separate evaluator inspection and suite execution also passed all seven tests. Boundaries include accepted ports 1/65535 and leading zeros; rejected 0/65536, bool, whitespace, signs, underscores and Unicode digits; and `TypeError` for float, `None` and bytes inputs. No assertions were weakened or tests skipped. This qualifies a disposable TDD repair, not a release-code change.

### Deviations and unverified cases

A historical Sonnet inspection started before Haiku-only steering and was immediately interrupted on that instruction; it is excluded from Haiku claims. Its initial read-only commands bypassed RTK routing; later Haiku commands used RTK. Older global instruction conflicts were resolved by later explicit bounded authority without editing global files, and audit coverage remained incomplete. Initial hand-backs lacked generation/model evidence; independent ledger and forwarded child events supplied those observations, while effort remains unverified. Changing extraction paths caused stale-path failures before current paths were discovered; those failed calls are retained as failures.

Full Ultracode was not run: the observed Workflow schema did not expose the requested flat model/effort controls or an active Ultracode indicator. Advisor → decision → Executor were dependent, so useful helper parallelism was not qualified; overlapping fresh-session status does not establish it. Compaction, late correction, conflicting overrides, authenticated receipt learning, duplicate/cache/epoch learning and full coverage of the runbook below remain unverified by this live run. Publication, marketplace mapping and current automation scheduling are separate checks. Private paths, credentials, personal identities and raw streams are excluded from this public report.

## Historical deferred runbook and qualification, 2026-11-07–09

The following scheduling notes, static results and procedure retain their original historical scope. The former NOT RUN status below describes that earlier qualification; the bounded direct Agent live result above supersedes it only for the observed 15 November cases. Remaining procedure cases are not implied to have passed.

Live Claude execution is authorized only from **Tuesday 10 November 2026, 14:00 Australia/Sydney** (03:00 UTC). Do not run Claude model work before this window. Static package inspection and shared controller tests are permitted now. The requested time is an execution window, not evidence that a job is currently scheduled or has run.

Historical scheduling note, dated 2026-11-07: the earlier acceptance record reported an active, one-occurrence native automation for that time, with the host timezone and one-run recurrence checked. This qualification has not reverified that saved configuration. Recheck the actual job configuration and report its state before relying on it; the host and credentials must be available. Neither the historical note nor a saved schedule establishes live Claude acceptance.

## Before model work

1. Verify the `alo-exp/optimax` release tag, matching source commit and release archive hashes. Check the `optimax` entry in both catalogs in `alo-labs/agent-plugins` resolves that tested revision.
2. Confirm current time and Claude quota. If quota is still unavailable, report the exact blocker; do not substitute a simulated receipt or claim live acceptance. Do not spend Anthropic API funds as a substitute for the authorized native session.
3. Use a disposable project and a test user identity for fixtures. Preserve the person's real project ledger, Orchestrator selection, native settings, existing plugin configuration and useful work.
4. Run the committed Python suite and website checks only if source/dependencies changed or prior evidence is no longer applicable. Use static Claude manifest and path checks to establish package integrity; they do not establish native execution.
5. Reconcile the accepted candidate, existing evidence, actual assignments and their host-returned IDs, useful running work, dependencies and verified free capacity. State remaining deliverables and execution owners before dispatch.
6. Inspect the installed client's actual Agent schema, model/effort controls and known precedence. Use local help and non-secret configuration first; consult current official host documentation if needed. Do not infer Claude host limitations from this package's lack of hooks at that 0.2.0 stage (v0.3.0 later added a read-only SessionStart hook; see the v0.3.0 section above).

## Automated qualification and limits

Qualification recorded on 2026-11-09 against source commit `7a1eaa977b3cf120c08471914e6782fa59a9efda` passed 61 existing tests: 19 in `test_native_dispatch.py`, 27 in `test_work_breakdown.py`, 6 in `test_session_policy.py`, and 9 focused `test_performance.py` cases covering mode state, strict receipt eligibility, duplicate execution, role/provider separation, late epochs and explicit-on recommendations. These are passing qualification checks on existing behavior, not a new red → green cycle or native Claude execution.

The adapter's missing-effective-evidence, known-conflicting-override and role-fence tests explicitly exercise both `claude-agent` and `codex-spawn`. The execution contract and readiness/history helper are shared and have no host-specific ownership branch. Most selected controller receipt/mode fixtures use Codex defaults; their passes qualify shared controller logic, not Claude host behavior. Two additional disposable Claude-parameterized controller qualification tests passed: on/status/off and generation exclusion; strict receipt learning and Advisor/Executor separation. These used only temporary fixture storage, with `direct` and `claude-ultracode` mode labels and synthetic fixture identities; they called no helper or provider and created no real assessment.

Static inspection confirmed that Claude uses the same `skills/optimax/SKILL.md` boundary and that this 0.2.0 package contained no installed hooks (the 0.3.0 package adds a read-only SessionStart hook, recorded above). A supplied snapshot or `host_returned: true` remains a host claim; the helper does not authenticate an actual launch or intercept arbitrary tools.

**Native Claude direct Agent and Ultracode acceptance: NOT RUN in this qualification.** Native installation/discovery, actual Executor dispatch, effective model/effort receipts, useful native parallelism and delivered behavior remain to be observed in the authorized window. Preserve earlier evidence with its original date and scope; do not relabel it as evidence for a later candidate.

## Session controls

In Claude Code, verify these namespace commands against the installed client's supported interface:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
/optimax:optimax status
/optimax:optimax on
/optimax:optimax on
/optimax:optimax off
/optimax:optimax status
```

Verify installation/discovery, the installed client's supported commands and actual namespace. Record responses and ledger effects. Status before enablement must not enable the policy or launch work; explicit and idempotent on must give an unapplied native-aware recommendation. Repeated on must not create another enablement generation. While enabled, `execution_contract` must report substantive ownership by an Executor, `advisor_authorizes_execution: false` and `automatic_root_fallback: false`. Status must preserve mode and remain read-only.

Off must stop policy dispatch, required consultation and learning while preserving native settings, the selected Orchestrator and useful in-flight work. Its contract must defer to `governing_host_policy` with `blanket_root_permission: false`; off does not waive other user/host rules or erase earlier authorization history. Reopen the same trusted session to verify durable recovery, and check that a different session remains off until explicitly enabled. Deliberately enable again before the enabled-session cases, then return the disposable session to off when finished.

## Fresh enabled-session execution

Use a small real task with an observable deliverable and meaningful TDD where behavior changes. Capture actual host conversation/tool events and resulting artifacts so an independent reviewer can distinguish each role and stage.

1. Obtain a separate, read-only Advisor consultation before finalizing the plan/design. Under policy v7, low-task planning uses the Medium floor (Opus High); use the pair selected by the controller, which may be higher. Record its host-returned assignment ID and the root's independent decision. Advisors have no complexity tier, do not implement their recommendation in that advisory run, and cannot satisfy the Executor requirement. A leaf's local implementation reasoning must not start another policy scheduler. Do not let helpers score themselves.
2. Before substantive authoring, publish a visible checkpoint with remaining work, actual execution owner, dependencies, verified useful capacity, the host-returned Executor assignment ID, and either actual dispatch or a concrete blocker/permitted exception. A brief, controller reservation, prepared JSON or Advisor call alone is not dispatch. Refresh the checkpoint on material phase changes, resume/compaction, late correction and before acceptance.
3. Prepare a bounded Claude Executor on an actually available ladder pair, inspect the `claude-agent` adapter's checked arguments, then invoke the actual supported Agent tool. Retain the returned assignment ID, output and owned-file diff. Verify that implementation, test authoring, research, documentation, release preparation or semantic fixes were authored by that Executor. The root may inspect source, coordinate, run existing tests for independent verification, review and accept; those actions do not authorize root authoring.
4. Exercise useful parallelism with disjoint ready tasks when independently verified capacity exists. Record actual overlapping assignments, ownership and resource/dependency checks; do not count announced work or reservations as parallel dispatch. A dependent task starts after root acceptance. Unknown Ultracode occupancy is unknown, not zero; avoid competing direct fan-out without independently established disjoint capacity.
5. Before acceptance, reconcile every remaining substantive task with its actual Executor assignment or scoped permitted exception and independently inspect source, artifacts and test execution. Advisor output or a high assessment score does not close unassigned work. If the host fails to apply the boundary, report the deviation and leave live acceptance incomplete; a static helper pass is not enforcement evidence.

## Late correction and authorization history

Replay these declared-history cases through the checkpoint using disposable fixtures, then verify the host's correction behavior on any actual late correction. Fixture assignment IDs and receipts must never be reported as real native dispatch. Do not deliberately perform an unauthorized root edit to produce a deviation case.

| Declared situation | Required decision and evidence |
| --- | --- |
| Fresh enabled substantive work has only Advisor/planning evidence | Require actual Executor dispatch; root authoring remains disallowed. |
| Root work began with known unauthorized start | Preserve artifacts, `root_start_authorized: false` and `deviation: true`; delegate only remaining work. A new exception cannot erase the prior deviation. |
| Start authorization is unknown | Preserve `null` history. Current owner, off state or a new exception cannot establish prior authorization. |
| Root work began with known authorization | Preserve that history; it does not grant current permission for remaining enabled-session work. |
| An actual Executor or opaque native subtree already owns the stage | Continue or return to that owner and reconcile its actual host ID. Do not duplicate work to manufacture policy coverage. Accepted work has no remaining assignment. |
| Capacity, quota, capability, authentication, budget, host policy or dependencies block dispatch | Queue/replan and report the blocker. No automatic root fallback. Any exception for remaining root work needs applicable explicit authority and exact scope. |

A current exception governs only its supported scope and current permission. It does not rewrite prior authorization or override an already assigned execution owner. Record missing historical evidence instead of inventing retrospective assignments, authorizations or receipts.

## Requested controls, receipts and learning

Verify these separate boundaries for Claude:

- Supported requested model/effort controls permit otherwise authorized dispatch when effective receipt visibility is absent. Record the actual host assignment and requested-only settings; do not block merely for missing receipts and do not invent effective model, effort or execution ID.
- A known conflicting model or effort override must block the incompatible prepared route even without a verification flag. Missing supported requested controls require a compatible supported direct helper or a concrete capability blocker. Neither condition automatically permits root execution.
- Adapter provenance must retain `effective_settings_verified: false`. A caller's capability assertion, alias, completed call or matching fixture cannot authenticate effective settings. Establish real model/version, effort and execution ID from attributable runtime evidence.
- Only independently reviewed, genuinely executed and correctly attributed results enter learned model-specific windows. Requested-only, mismatched, unverified, duplicate/cached and off-generation results remain excluded. Never use synthetic identities to fill missing receipts or put quality-score fixtures in the person's actual learning ledger.
- With real receipts, check exact run/epoch/requested/effective consistency, independent review, serialized persistence and a later preparation restoring the state. Check duplicate execution exclusion, cached output reuse, off→on generation exclusion and late-epoch recovery in disposable fixtures. Receipt consistency does not establish provider authenticity or actual launch identity by itself.

## Claude Ultracode scope

Where actual Ultracode access exists, preserve existing native settings and use one actual execution owner per bounded stage. Record native state, actual dispatch route and supported stage controls separately. A `claude-ultracode` mode label does not activate that feature or prove a native launch. Preserve opaque native subtrees as single owned stages and leave hidden workers unscored.

Do not send flat model/effort/prompt fields to WorkflowInput; the package's `claude-workflow` adapter route is explicitly unsupported. Verify any real stage bridge's schema, return boundary and root acceptance independently. A supported direct `claude-agent` fallback qualifies only that direct controlled stage, not full Workflow integration. Missing requested controls block that route; missing only effective receipts permit requested-only dispatch with the learning limits above. Record partial coverage and exact blockers without claiming a host-wide hooks limitation.

## Report and repair

Record the exact source and installed revision/archive hashes, host/client version, current scheduling state, controls, native state, actual invocations/assignment IDs, ownership checkpoints, output/artifact observations, independent review, real effective-setting evidence and unverified cases. Separate observed automated/static qualification, real direct Agent results and real Ultracode results. Native cases remain NOT RUN or blocked until observed.

For every executable repair, write the smallest meaningful observable-behavior regression and record its expected behavioral failure before editing production code; implement, verify green, refactor with relevant tests passing and run required integration checks. Record exact red/green commands and outcomes. A new test that already passes is qualification/coverage, not a completed red phase. For behavior-preserving refactors, establish a passing characterization baseline; validate documentation-only changes without artificial failing tests.

Independently review the repaired candidate and run impacted checks before publishing. Update the public verification report, marketplace pin and website claims only with observed evidence for that candidate. Preserve historical evidence with its original date and scope. Successful direct Agent execution alone does not establish full Ultracode acceptance.
