# Optimax

**A cost-optimizing exokernel for Claude and Codex.**

Ultra-level planning and parallelization for Claude Code and Codex, without the Ultra cost. The right model for every step: routing keeps the cost down.

Ultracode in Claude Code and Ultra in Codex are the hosts' own multi-agent orchestration modes. Optimax is built to plan and parallelize as well as they do, or better, in an ordinary session, and to spend a strong model only where your results call for it.

Optimax keeps the model you chose in charge. It routes each delegated task to the lightest model and effort that scores well on your own work, and gives every context and memory job one owner. It is one thin layer under your Orchestrator that manages the three resources of an agent session: which model, at which effort, does each delegated task (process); what enters the context window (context); and what persists between sessions (memory). It works with Claude Code and Codex, is MIT licensed and is made by [Ālo Labs](https://alolabs.dev).

- **Ultra-level planning.** For substantial work, the Orchestrator breaks the job into bounded tasks, each with an outcome, acceptance criteria, dependencies and one owner, and consults an Advisor before any plan or design is final.
- **Ultra-level parallelization.** Work runs as the widest set of tasks that are ready and do not conflict. A task starts as soon as a slot is free, conflicting writes run one at a time, and a dependency counts as met only when the Orchestrator accepts the work.
- **Without the Ultra cost.** Each delegated task starts on the lightest model and effort for its class and moves up a rung only when independently reviewed results say so.
- **Your model stays in charge.** The session model you chose remains the Orchestrator. It plans, delegates, reviews every result and decides.
- **Routing that learns from your results.** Each delegated result is reviewed independently and scored from 0 to 5. Once a kind of task has five eligible runs, the newest five decide its next rung: up, down or the same. An Advisor is consulted before any plan or design is finalized.
- **Three tools, one owner per job.** Graphify, agentmemory and LeanCTX are all OSI open source. There is no shell compressor, because an evidence review found that shell-output compression gives no net saving on the bill.
- **Nothing changes without your yes.** Installing enables nothing, and the stack tool shows every file diff and command before anything runs.

Matching or beating the Ultra modes at a lower cost is the design goal, not a measured result. No benchmark yet compares Optimax with Ultracode or Ultra, live testing has not covered parallel Executor scheduling, and Optimax does not claim a measured saving. It cannot force a host to follow its instructions. Trusted read-only hooks check helper dispatch and follow-ups, block a stop with open runs, and enforce review rules on supported prompts and tool calls. It cannot stop the Orchestrator from doing a helper's work itself. [What Optimax cannot do](https://optimax.alolabs.dev/help/limits/) explains the limits.

- Website: [optimax.alolabs.dev](https://optimax.alolabs.dev/)
- [Docs](https://optimax.alolabs.dev/docs/): architecture, routing policy, the ledger and controller, and contributing, for contributors and technical readers
- [Help](https://optimax.alolabs.dev/help/): [install](https://optimax.alolabs.dev/help/install/), [quick start](https://optimax.alolabs.dev/help/quick-start/), [troubleshooting](https://optimax.alolabs.dev/help/troubleshooting/) and [what Optimax cannot do](https://optimax.alolabs.dev/help/limits/), for people using Optimax
- Research: [Why three tools: the evidence behind the context stack](https://optimax.alolabs.dev/docs/research/three-tool-stack/)
- Plans for the next version (not yet shipped): [product vision](https://optimax.alolabs.dev/docs/vision/) and [architecture and design](https://optimax.alolabs.dev/docs/architecture-and-design/)
- Source and releases: [alo-exp/optimax](https://github.com/alo-exp/optimax), [releases](https://github.com/alo-exp/optimax/releases)
- [Changelog](CHANGELOG.md) and [install guide](INSTALL.md)

Optimax is in alpha. The current version is 0.7.6, and things may change between versions.

## Three managers, one for each scarce resource

An operating system kernel answers three questions about scarce resources. An agent session has the same three. Optimax answers each one with a single owner.

| Manager | Question it answers | Run by |
|---|---|---|
| Process | Which model, at which effort, does this delegated task? | The controller and a score ledger |
| Context | What enters the context window, and how compressed? | LeanCTX |
| Memory | What persists after the session ends? | Graphify and agentmemory |

The application stays above the layer. Your session model remains the Orchestrator: it plans, delegates and decides. Optimax does not change it.

## Routing that learns from your results

Optimax delegates bounded work to an **Executor** and asks an **Advisor** for planning and design advice. Each has its own ladder of model and effort pairs, ordered from lowest to highest rung. The policy lives in the [Optimax skill](skills/optimax/SKILL.md).

| Host | Executor Ladder |
|---|---|
| Claude | Haiku High → Haiku XHigh → Haiku Max → Sonnet High → Opus Medium → Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Terra Low → Terra Medium → Terra High → Sol Medium → Sol High → Sol Max |

| Host | Advisor Ladder |
|---|---|
| Claude | Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Sol High → Sol Max → Astra XHigh |

| Host | Design Ladder, for visual design work and final business documents |
|---|---|
| Claude | Opus High → Fable Medium → Opus XHigh → Fable High |
| Codex | Sol High → Sol Max → Astra Max |

Each bounded Executor assignment is classified by tier. The tier sets the rung it starts on, and that rung is also its floor: results can move a task up from it, but never below it.

| Tier | When it applies | Claude start and floor | Codex start and floor |
|---|---|---|---|
| `low` | Localized, explicit behavior, few dependencies | Haiku High | Terra Low |
| `medium` | Connected decisions or investigation | Haiku Max | Terra Medium |
| `high` | Substantial uncertainty, interacting invariants, consequential failure modes | Sonnet High | Terra High |
| `design` | Visual design work: UI and screens, web pages and landing pages, slides and decks as visuals, images, illustrations, design systems, and final PDF, Word, PowerPoint, Google Docs or Slides files | Opus High | Sol High |

Final PDF, Word, PowerPoint, Google Docs or Slides generation runs on the `design` tier and the Design Ladder. Policy v6 merged the old `business_doc` tier into `design`. Prose and code stay on the `low`, `medium` and `high` tiers. Each tier has its own track, so design results never mix with other tiers. See the skill for the rungs and the routing rules.

The Advisor has one track per host and no tier. Its minimum starting rung comes from the consultation context: Medium starts at the first rung, High at the second and Super High at the third. The Orchestrator consults the Advisor before any plan or design is finalized, including planning for a low task. It then checks the advice itself and owns the decision. The Advisor does not implement its own recommendation.

### Dispatch guard (0.7.5, hardened in 0.7.6)

Version 0.7.5 added a read-only `PreToolUse` hook, the dispatch guard. In a session that is on, it denies a helper dispatch (Claude Code `Agent` or `Task`, Codex `spawn_agent`) that has no prepared run marker. Run `prepare` for the helper first, in an earlier step. Version 0.7.6 tightens the marker rules, guards helpers that start helpers, and checks messages to finished helpers.

- **Claude Code:** put one line in the brief that is exactly `optimax-run: <run_id>`, the `brief_marker` from `prepare`. Nothing else may be on that line (no list mark, quote, bold or trailing text), it must not sit inside a code fence, and a brief carries one distinct marker (the same line written twice is allowed, two different markers deny). A helper outside adaptive scoring uses `optimax-run: unscored (review|research|native)`. `controller-error` is no longer an escape on Claude Code (0.7.6): a brief with it is denied, and the deny prints a hint line with the `off` and `doctor` commands. `research` and `native` are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). An edit-capable agent must be prepared. Only the first 2 MiB of a Claude brief is read. The optimax-run line (and, in a review, the optimax-stack line) must be within it. A longer brief with a valid marker there is judged as usual; in an on session one with no marker there is denied ('put the optimax-run line near the top'). Outside an on session it is allowed.
- **Codex:** Codex encrypts the brief for hooks, so the guard reads the task name. Name the task `ox_<12hex>[_<label>]`, where `ox_<12hex>` is the `task_name_marker` from `prepare`, such as `ox_1a2b3c4d5e6f_tests`. The label, when present, is 1 to 64 characters of letters, digits, `_` or `-`. The escapes are the task names `ox_unscored_review` and `ox_unscored_research`, each with an optional label. There is no fallback on model and effort, and no `native` or `controller_error` escape. After `on`, run the guard self-test: spawn a helper named `ox_guard_selftest`. In a guarded on session, expect a denial with `Optimax guard active`; it confirms only this `PreToolUse` call. If the helper starts, check `OPTIMAX_GUARD`, `OPTIMAX_AUTOACTIVATE`, the enabled session and project root, and hook delivery before diagnosing trust.
- **Helpers that start helpers** are guarded the same way, on both hosts. Reserve their runs and give them their markers.
- **Finished helpers** get no follow-up work. For root senders only, the guard denies `SendMessage` (Claude Code) and `followup_task` or `send_message` (Codex) when it can match an assessed helper: it needs a matchable Claude recipient or an unambiguous assessed Codex run token. Follow-ups from nested senders are not checked. New or fix work is a new prepared dispatch. A message to a helper that has finished but is not yet assessed is allowed, because the guard cannot tell a finished helper from a running one: assess or abandon a finished helper promptly.
- **Review briefs and review sessions:** a Claude review brief (`optimax-run: unscored (review)`) also carries one line `optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off` while the context-stack manifest lists tools. A separate reviewer session gets the same check on its first prompt (`UserPromptSubmit`). Where the host lets the hook read the session transcript, the guard also denies agentmemory calls and LeanCTX `map` or `signatures` views inside a review session or subagent. Codex hides the brief from hooks, so the stack line is not checked at a Codex spawn, and the Codex prompt and tool checks are confirmed live on Codex CLI 0.173.0: the prompt check blocks the turn, an agentmemory deny is honoured, and a review subagent is recognised from its own log (`agent_path`). The block reason shows in the interactive Codex TUI (`Blocked by hook`) but not in `codex exec`, so a headless Codex review run should check its stack line before it starts. Only `OPTIMAX_GUARD=0` switches these checks off (`OPTIMAX_AUTOACTIVATE=0` does not turn the review checks off). On Codex, a headless reviewer puts the task name `ox_unscored_review` alone on its own line of its prompt (a `- ` or `* ` list item, or a `task name:` prefix, is fine); a name inside a sentence is not recognised. Codex does not fire `UserPromptSubmit` for a child's task (confirmed live on Codex CLI 0.173.0, December 2026, where a child fires only `PreToolUse`), so a Codex review child has no stack-line check, and only the tool-call denials apply to it: the agentmemory call and the LeanCTX compressed-view denials.

A denial starts with `Optimax dispatch guard: expected policy stop, not a crash.` A new `Stop` hook blocks a stop once while this session has prepared runs that are neither assessed nor abandoned: assess them, abandon them with `abandon <run_id>`, or say that a helper is still running. For a Claude run, supply the known helper ID with `--agent-id`, let the controller find a uniquely matching transcript, or explicitly use `--no-helper-id` when closing without a target. Codex defaults to the reservation token; use `--task-name` for a known task name or `--no-helper-id` for no target. Abandon does not cancel a helper. The guard allows any dispatch it cannot judge and writes nothing. It cannot catch one run ID reused for two dispatches. Set `OPTIMAX_GUARD=0` to turn off all guard checks. `OPTIMAX_AUTOACTIVATE=0` stops auto-activation, scored dispatch and follow-up checks, Stop blocks, and ledger sync; the review checks stay on under it. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does. It does nothing until the host trusts the hooks. In Codex, trust all four Optimax hooks (`SessionStart`, `PreToolUse`, `UserPromptSubmit` and `Stop`) in the startup "Hooks need review" prompt, then start a new session.

### Controller commands (0.7.6)

Controller commands normally use the primary checkout; `sync` and `reconcile` follow the supplied checkout, using its branch and ledger. Pass `prepare` and `assess` requests on stdin (`prepare - <<'EOF'`) or with `--json`. While the session is on, `on` and `status` print ready-to-fill `prepare_template` and `assess_template` commands and `pending_runs`; an off or unset `status` still reports `pending_runs` (empty) and prints none of those templates. Two commands help when something goes wrong: `doctor` explains a damaged ledger (`doctor --repair` keeps its longest valid prefix after saving a copy), and `abandon <run_id>` closes a run that will never be assessed. `off` works on a damaged ledger whose header is intact: it cuts a torn tail after saving the longer original as `<ledger>.corrupt-<time>` (reported as `ledger_backup`), and records a new off event only when the retained state needs one: a torn tail after a prefix that already has the session off appends no new event, so `changed` is false and `ledger_repaired` reports the repair on its own. Damaged-ledger `off` refuses files over 64 MiB; append-only recovery can leave the ledger damaged without a backup when the first data row fails validation. If the header itself is mangled, run `doctor` first. If it reports a valid committed copy, use its printed `restore_command` (`git -C <root> restore --source=HEAD --worktree -- <ledger>`), which leaves the index unchanged. Otherwise run `doctor --repair` only if the report says repair is available. If no valid rows can be kept, move the file aside or restore it from git history or a backup. Run `off` again after recovery. `on` and an on-session `status` also print one-line `--json` versions of the templates (`prepare_json_template`, `assess_json_template`); `prepare` prints the exact `receipt_command` for the run it just reserved. A busy project lock waits up to 15 seconds (`OPTIMAX_LOCK_TIMEOUT`). Your user id is automatic: `--user` is optional, and Optimax uses `OPTIMAX_USER`, then the one ledger in `model-perf/` that already holds this session, then the project's saved id, then a valid project or user activation record, then your GitHub or GitLab login (`gh`, a global git `github.user`, or `glab`), and asks you only when none exists. It reads local files, never the network, git `user.email`, `user.name` or your OS user name. `on --pin-user` replaces the project's saved id, and every result reports `user` and `user_source`. See the [controller reference](skills/optimax/references/calculator.md) and the [changelog](CHANGELOG.md).

### Policy v7 (0.7.6)

Policy `optimal-ultra-ladder-v7` updates Executor, Design and Advisor routing. Both hosts retire their prior tracks; the next preparation for each retired track starts a fresh epoch and an empty scoring window. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. A ledger created by 0.7.6 starts on v7 even before any adoption row, so versions before 0.7.6 cannot read it either. Update every machine and thread that shares a synced ledger before any of them adopts v7.

### Policy v6 (0.7.4)

Version 0.7.4 adopts policy `optimal-ultra-ladder-v6`. It merges the `business_doc` tier into `design`, so final PDF, Word, PowerPoint, Google Docs and Slides generation runs on the Design Ladder. Codex business-document work starts at Sol High instead of Sol XHigh. A `business_doc` track at its old floor starts at the design floor, and a track above its floor keeps its rung. The move is recorded as `policy_migrated`. It is a migration, not a performance promotion. Ladders and lineages are unchanged. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption, so update every machine and thread that shares a synced ledger together.

### Policy v5 (0.7.1)

Version 0.7.1 adopts policy `optimal-ultra-ladder-v5`. It adds the Fable rungs to the Claude ladders, removes Opus High from the Executor ladder and Opus High and Opus Max from the Advisor ladder, and adds the Design Ladder. The Codex ladders are unchanged. Fable 5.2 costs about twice Opus 5.5 per token. High-context Claude consultations now start at Fable Medium. Claude Executor and Advisor tracks start a fresh epoch at the nearest new rung, recorded as `policy_migrated`. That is a migration, not a performance promotion. Optimax versions before 0.7.1 cannot read a v5 ledger, so update every machine and thread that shares a synced ledger together.

### The five-run rule

Every delegated result is assessed independently on a 0 to 5 rubric, defined in the [policy](skills/optimax/references/policy.md): 0 unusable, 1 major failure, 2 substantial deficiencies requiring rework, 3 useful with material gaps or incomplete verification, 4 strong with minor deficits, 5 fully verified and complete within the assigned scope. Once a track has five eligible runs, the five newest decide the next move:

- Average of 4.5 or less: move up one rung.
- Five straight 5s: move down one rung, never below the floor.
- Anything else: stay on the same rung.

Individual defects still require bounded rework whatever the average. With five whole-number scores, the highest average that triggers a move up is 4.4, so an average of 4.6 stays put.

Scores are kept in a plain CSV ledger, one per user and project, at `model-perf/<user>-model-perf.csv`. Executor tracks are kept per host, tier, exact model, effort and epoch. Advisor tracks use the same key without a tier. The [controller reference](skills/optimax/references/calculator.md) describes the serialized controller that reads and writes the ledger. Keep project ledgers private.

To assess a helper, the Orchestrator needs the model and effort that actually ran. The read-only [`receipt.py`](skills/optimax/scripts/receipt.py) finds them in the host's own records (the subagent transcript on Claude Code, the child rollout on Codex) and exits nonzero when it cannot. For a finished helper with no recoverable receipt, report requested-only attribution and close the run with `abandon` and the known helper ID, not an invented assessment. A session also never invents its ids: the session id is `$CLAUDE_CODE_SESSION_ID` on Claude Code and `$CODEX_THREAD_ID` on Codex, and the user id is `$OPTIMAX_USER`, the one ledger that already holds this session (verified only when one ledger holds the session), the project's saved id, a valid project or user activation record, or your GitHub or GitLab login, never a name read from a ledger file.

### Review Ladder

The bundled [Review Ladder](skills/review-ladder/SKILL.md) skill runs staged independent review, repair and verification of a bounded scope. Once the host discovers the bundled skill, invoke `$review-ladder` in Codex or `/optimax:review-ladder` in Claude Code and supply the review scope. Short aliases depend on the host; use the discovered command name.

Review Ladder follows its explicit, user-authorized model and effort sequence through the contracted rungs independently of whether Optimax's adaptive policy is on or off, subject to the host's model, effort, and delegation capabilities. Invoking it does not enable the adaptive policy or change the selected Orchestrator. The adaptive controller cannot represent every fixed review rung and has no fixed-rung override.

A review with policy enabled and a valid matching pre-dispatch adaptive reservation follows ordinary adaptive eligibility rules. An unmatched fixed review, or one run when the policy is off, uses supported host dispatch and an ordinary durable review report with actual assignment IDs, requested settings, candidate/scope/pass and outcomes. These report-only reviews are excluded from adaptive learning even with a later receipt, and existing adaptive history is preserved. Unsupported fixed rungs block without substitution. Missing effective receipts remain explicit unknowns. Controller `launch` rows are reservations, and host confirmation, failure and cancellation are reported separately; see [the limited recording path](skills/optimax/references/calculator.md#fixed-review-and-dispatch-limits).

## Context and memory: the three-tool stack

The context and memory managers are a three-tool stack with exactly one owner per job. The bundled [Context Stack](skills/context-stack/SKILL.md) skill installs, wires, verifies and repairs it on Claude Code and Codex. Invoke `/optimax:context-stack` in Claude Code or `$context-stack` in Codex. For why these three tools and not others, read the research report, [Why three tools: the evidence behind the context stack](https://optimax.alolabs.dev/docs/research/three-tool-stack/): it compared 120 candidates and found that no other tool demonstrated enough measured value to justify inclusion.

| Job | Owner | Manager |
|---|---|---|
| Graph and structure (orient first) | Graphify | Memory |
| Memory across sessions | agentmemory | Memory |
| Read, AST, path jail, injection guard, sandbox execution, search, web fetch | LeanCTX | Context |
| Shell commands | the plain host shell (no compressor) | Context |

RTK and Context Mode were part of an earlier five-tool stack and are retired in 0.7.0. An evidence review found that shell-output compression gives no net billed-cost saving (pooled +2.7% cost, interval -0.9% to +6.3%, across eight studies with usable intervals, five graded A and three graded B, one of them from the RTK maintainers and counted at half weight, with hidden exit codes and raw re-runs unresolved), and LeanCTX already provides sandboxed execution that returns only stdout, fused search, URL fetch and automatic externalizing of oversized output. Context Mode is also licensed Elastic-2.0, which is source-available rather than OSI open source. `stack.py retire --tools rtk,context_mode --yes` unwires them from an existing setup; their binaries and data stay until you remove them.

Nothing is installed, wired or retired without your explicit yes. The commands are `plan`, `install`, `wire`, `verify`, `repair` and `retire` on `skills/context-stack/scripts/stack.py`:

- `python3 skills/context-stack/scripts/stack.py plan --tools all` shows every host file diff and command first (`all` is Graphify, agentmemory and LeanCTX).
- `install`, `wire`, `repair` and `retire` then need `--yes` with an explicit `--tools` list. Without a TTY they only print the plan and exit 2.
- Consent is recorded per user in `~/.optimax/stack/consent.json`, never read from a repository. Extra steps are separate opt-ins: `disable_cm_plugin`, `remove_conflicting_hooks`, `repair_tool_config`, `telemetry_off`, `leanctx_execute_languages`, `service`, `project_files` (recorded for one git repository root, never for another directory; the home directory and a directory without `.git` are an error). `wire` and `repair` take `--opt-out` with a name to withdraw a stored opt-in. Writing Codex or lean-ctx TOML needs Python 3.11 or newer: on an older Python those commands refuse before recording consent or changing anything and print the exact command to re-run under `python3.13`, `3.12` or `3.11` (the `rerun` key with `--json`). Graphify indexing of documentation may call an LLM API, and LeanCTX sends pseudonymous telemetry by default (`telemetry_off` runs `lean-ctx telemetry off`). `ctx_execute` runs `language=shell` freely, but `python` and `javascript` return `[BLOCKED]` because LeanCTX's approval prompt cannot be shown in Claude Code or Codex; `leanctx_execute_languages` allows them, with the tradeoff that the code then runs as you outside the host's permission prompt.
- `stack.py verify` exits nonzero on any failed check: manifest, versions, MCP handshakes, overlapping tool names, a LeanCTX shell tool left exposed, duplicate registrations, leftover RTK or Context Mode wiring, lean-ctx hooks and agentmemory health. It warns while LeanCTX telemetry is on, host settings still hide LeanCTX's execute, search or fetch tools, or `ctx_execute` is not allowed to run Python and JavaScript.

Upgrading from the five-tool stack: run `plan`, then `retire --tools rtk,context_mode --dry-run` to see every diff, then `retire --tools rtk,context_mode --yes`, then `wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config` and `verify`; trust the changed hooks with `/hooks` in Codex and start a new session. If a Context Mode Claude plugin is enabled, add `--opt-in disable_cm_plugin` to both retire commands so the dry run previews its removal. Without it, an enabled plugin stays enabled and keeps Context Mode running. Context Mode project-scoped registrations are not removed by Optimax; `verify` reports them as a warning, so review and remove them manually if retiring Context Mode completely. Once Context Mode is no longer registered, `wire` removes only overlap names in the Optimax ownership receipt. Names from older wiring without a receipt stay disabled; `verify` reports them for manual review. To restore those tools, review and remove the names by hand in lean-ctx `config.toml` `disabled_tools`. [CHANGELOG.md](CHANGELOG.md) has the full steps.

Optimax never runs `rtk init --codex`, and it touches `AGENTS.md` or `CLAUDE.md` only to remove LeanCTX's marked rules block when you opt in to `repair_tool_config`. After an updater such as `lean-ctx update` it restores your instruction files byte for byte and re-wires. See [INSTALL.md](INSTALL.md#context-and-memory-the-three-tool-stack) for host setup.

**Manifest location and migration.** Optimax's manifest is `optimax-context-stack/v1` at `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`). It records the three active tools: Graphify, agentmemory and LeanCTX. An Optimax 0.5 to 0.7.2 manifest (`five-tool-stack/v1`) is read once and carried over by `stack.py migrate`, or by the next `install`, `update`, `wire` or `retire`. The old file is never changed or deleted. `status`, `plan` and `verify` report the migration as pending and write nothing. Entries for the retired RTK and Context Mode tools, if the old file had them, are kept under a `retired` key for information only.

## Team score sync (0.6.0)

Cloud sessions start from a clean checkout, and parallel threads each learn something. A repository can opt in to syncing the score ledger through git so that learning survives. To enable it, commit this file:

```json
{"schema":1,"sync":"on"}
```

Save it as `.optimax/team.json` in the project. Sync is enabled per project, never per person.

- Each session's ledger is committed on its thread branch and pushed. It is reconciled against the default branch: main wins, then this session's rows are replayed on top.
- Sync acts only in sessions that are already on. `team.json` never turns Optimax on; its `suggest` setting can only suggest a default.
- `OPTIMAX_SYNC=0` is a personal opt-out. `OPTIMAX_AUTOACTIVATE=0` also stops it.
- It never force-pushes, never bypasses hooks and never syncs on the default branch.
- A synced ledger publishes user IDs, session IDs, model IDs and scores in git history, and it applies to everyone who runs Optimax in that repository. Agree on it with contributors first. The first sync reports a publication notice.

The [controller reference](skills/optimax/references/calculator.md#ledger-git-sync) has the full gate rules.

## Install

Installation alone enables nothing. Optimax applies only after you turn it on, for a session or as a standing default. Install through the unified Ālo Labs [agent-plugins catalog](https://github.com/alo-labs/agent-plugins). These commands require marketplace support in your client, and you should check the installed version afterwards, because catalog resolution and host installation are separate steps. Avoid loading a second standalone copy of Optimax alongside the plugin.

Optimax normally resolves your user id automatically. If it cannot resolve one, it asks for an id. If the detected login matches no ledger and there is other unsynced history, it may ask you to choose between continuing an existing ledger and starting a new one (see [your user id](INSTALL.md#your-user-id)).

Claude Code:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
/optimax:optimax on
```

Codex:

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

Then, in a Codex conversation, run `$optimax on`. Codex trusts plugin hooks per content hash and resets that trust on every Optimax upgrade, even when the hook file is unchanged. At startup Codex shows a "Hooks need review" prompt: review and trust all four Optimax hooks, the `SessionStart` hook (`optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`), the `PreToolUse` dispatch guard (`optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`) the `UserPromptSubmit` review prompt check (`optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0`, confirmed live on Codex CLI 0.173.0) and the `Stop` hook (`optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`). Then start a new session: in-session `/hooks` can show a hook as Trusted while the running session still refuses it. Editing any plugin file also marks the hooks modified. Without the `SessionStart` trust, Optimax does not auto-activate. Without the guard trust, helper dispatches are not checked. Codex prints no warning in a running session, so run the guard self-test right after `on` (`on` prints it as `required_next_step`). A missing `config.toml` counts as untrusted. Set `OPTIMAX_USER` to a stable id (your login name is a good one), or pass `--user`: the Codex agent shell inherits the environment of the Codex daemon, so a variable set in your terminal may not reach it. The hook and the agent's shell can differ in other variables too, and `shell_environment_policy.set` reaches only the shell, never the hooks, so a default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is applied with a plain `on` that the hook prints; save a default with `on --scope project` or `on --scope user` to make both sides see it. To upgrade, run `codex plugin add optimax@alo-labs-codex` again; a marketplace upgrade can say up to date. On Claude Code run `claude plugin marketplace update alo-labs` and `claude plugin update optimax@alo-labs`, and check `claude plugin list`. In `claude -p` and auto mode, allow the controller with the permission rule `Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)`. The rule was run live in December 2026: it lets a single script command through and does not cover a call that joins commands with `;` or `&&`, uses a heredoc or runs anything else, so use one command per call, no heredoc and no `;`, with the one-line `--json` templates. The [install guide](INSTALL.md) covers cloud sessions, Claude Projects and the context stack.

## Control a session

| Command | Effect |
|---|---|
| `/optimax:optimax on` or `$optimax on` | Enable the policy for this session |
| `/optimax:optimax off` or `$optimax off` | Disable it for this session |
| `/optimax:optimax status` or `$optimax status` | Show what applies here and why |
| `on --scope project` | On for every new session in this project |
| `on --scope user` | On for every project you open |
| `off --scope project\|user` | Remove that default or override a broader one |
| `OPTIMAX_AUTOACTIVATE=0` | Kill switch: no default applies, and the dispatch rules and the `stop` hook are off, while it is set. The review checks stay on. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does |
| `OPTIMAX_GUARD=0` | Turns off the dispatch guard and the `stop` hook, and the review checks. The session stays on |

A session is enabled only by an explicit `on`, by a standing default you set yourself with `on --scope`, or by an environment default `OPTIMAX_DEFAULT=on` you set for this environment. Each new session then applies the default through the same explicit `on` path, with an instruction audit, a recommendation and a disclosed source; the hook does not itself record an `on` event. A read-only `SessionStart` plugin hook only injects context and cannot enable a session or enforce anything. A read-only `PreToolUse` dispatch guard can deny a helper dispatch in an enabled session, and a read-only `Stop` hook can block a stop once while prepared runs are unassessed, but neither can enable a session. Casual wording such as "quick", "no setup" or "skip the bookkeeping" does not turn Optimax off, and such words never waive activation. Only the user asking for `off` does. A committed `.optimax/team.json` can only suggest activation. Preferences hold consent metadata only. In cloud sessions use `OPTIMAX_DEFAULT`, `OPTIMAX_USER` or `OPTIMAX_PREFS_PATH`; see [INSTALL.md](INSTALL.md#cloud-and-claude-projects).

Each explicit activation, including repeated `on`, checks conventional host instruction files for potential conflicts. The host must review their applicability and priority; the audit cannot prove which files loaded or that all instructions are compatible. See [instruction audit usage and limits](skills/optimax/references/calculator.md#instruction-audit-on-activation). Status and off do not run the audit.

Standing defaults live outside the ledger. A project default is at `PROJECTROOT/.git/optimax/activation.local.json` in a git checkout, or `PROJECTROOT/.optimax/activation.local.json` otherwise, and is bound to its checkout. A user default is at `~/.optimax/activation.json`. The controller uses `PROJECTROOT/model-perf/<actual-user-id>-model-perf.csv`, where the project root is the canonical primary checkout and the user ID is found automatically from your GitHub or GitLab login, or is the id you give once, and is saved for the project in `identity.json` beside the project default (never committed). Policy versions do not rewrite history: the historical `optimal-ultra-ladder-v1` through `v5` identifiers, lineage, events and epochs remain intact. Under v5, Claude tracks started fresh epochs (`policy_migrated`), and Codex tracks continued. Under v6, `business_doc` tracks move to the `design` tier with reason `policy_migrated`, and every other track continues.

## Limits and verification

Optimax provides instructions and a deterministic controller. It cannot guarantee model availability, verify hidden native workers, or change the user's orchestrator. Only the specific dispatch, follow-up, Stop and review checks are enforced by trusted hooks. On Claude Code the guard cannot bind a helper's role or tier at dispatch. It checks the call's `model` and `effort` only when the call carries them, and the receipt check at `assess` is the backstop. Native orchestration is only partially optimizable when worker model, effort, or attribution is opaque. Independent review remains the Orchestrator's responsibility. See the [skill](skills/optimax/SKILL.md) and its references for policy, safety, and recovery. The Help page [What Optimax cannot do](https://optimax.alolabs.dev/help/limits/) explains each limit for people using Optimax, with what it means and what to do about it.

Verification is dated and narrow. On 15 November 2026, installed Codex v0.2.0 passed discovery, session controls and one bounded native Advisor/Executor TDD fixture on CLI `0.167.0-alpha.4.1`, and Claude Code `2.1.283` passed isolated exact-archive discovery, controls/resume and a separate direct Agent TDD fixture. Claude used session-only plugin loading, which does not qualify a persistent main-profile marketplace installation. The released v0.4.0 package was later live-tested in Codex CLI 0.172.0. Full Ultra/Ultracode, parallel Executor scheduling, authenticated helper effort, adaptive learning, native Windows and complete ladder execution remain outside the live coverage. A realistic live test of 0.7.5 on both Claude Code and Codex drove the changes in 0.7.5 and 0.7.6. The 0.7.6 guard, `Stop` hook and controller changes have unit tests that replay real payloads, and their live re-check is not yet recorded. See the [verification report](docs/VERIFICATION.md), the [Claude acceptance record](docs/CLAUDE-ACCEPTANCE.md) and the [Codex acceptance record](docs/CODEX-ACCEPTANCE.md) for exact evidence and limits.

Windows controllers sharing a project must use the same resolved user profile with a writable `~/.optimax/locks` cache. Portable regression tests cover the locking paths on POSIX; native Windows execution remains untested.

## Development

Run the local test suite from the repository root:

```sh
python3 -B -m unittest discover -s tests
python3 -I -B build_release.py --output dist
```

The second command builds the allowlisted, deterministic plugin archive. If the output directory contains the older `optimax-skill.zip`, the builder rejects it, so choose a fresh directory. Use an output directory under your exclusive control: a concurrent uncooperative replacement may be overwritten, and a normal rebuild intentionally replaces the archive. The archive excludes project ledgers, caches, tests and session reports. Live host discovery, control behavior and published catalog resolution are separate acceptance gates.

The website source is in [site/](site/): plain HTML, CSS and JavaScript with a small Node build script and no framework. From `site/`, run `npm ci`, `npm test`, `npm run build` and `npm run test:browser` to install the locked dependencies, test, build `site/dist` and check the rendered pages in a browser. GitHub Pages serves it; see [website deployment](docs/GITHUB-PAGES.md). It is served at `https://optimax.alolabs.dev/`.

The Docs (contributors and technical readers) and Help (end users) sections are written as Markdown in [site/content/](site/content/): `site/content/docs/` becomes `/docs/<slug>/` and `site/content/help/` becomes `/help/<slug>/`, each with search. The [content contract](site/content/CONTRACT.md) sets the page format, and the contributor docs page [The website](https://optimax.alolabs.dev/docs/website/) explains the build, search, link checking and deployment. Whenever the website changes, update this README to match.

## License

MIT licensed; see [LICENSE](LICENSE).
