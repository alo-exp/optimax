# Workflow layer backlog

**Status:** Created 2026-12-04 under the kernel re-scope (D21); revised the same day for the policy v7 routing packs (D36) and for the value proposition (D37). It lists the work patterns that moved out of the kernel and the decisions that moved with them. The kernel is described in [architecture-and-design.md](architecture-and-design.md), and the vision is in [product-vision.md](product-vision.md). This is a plan, not a description of shipped behavior.

**What a pack is.** A workflow pack is policy on top of the kernel: it decides whether or how work proceeds, using the kernel's mechanisms (architecture section 4.8). Packs are declared in a manifest (`packs/<name>/pack.json`), compiled into the per-event dispatcher, and inherit the kernel's latency, output, consent and word-cap rules. First-party packs ship inside the same plugin, and a repository file never enables one. Each pack declares a default mode per rule, and managed policy or the user can override it. Solutions (dashboards, usage views, single sign-on, gateways, team reports, managed-policy templates) are built on top of this layer and are not tracked here, except where a moved decision names one.

## Packs

**First priority (D37).** The planning and parallel-decomposition packs deliver Optimax's value proposition: Ultra-level planning and parallelization without the Ultra cost. They are the Advisor (planning before work), the plan card (verdict, width, ownership and rung per node, which is the parallel decomposition) and the workflow benchmark (the width arms that prove it, beside the kernel's Ultra arm). They come first in build order, review and testing, ahead of other packs in the same release. Review ladders, test-first and best-of-N stay ordinary packs.

Open for owner: whether the plan card moves from 0.9 to 0.8, so the Ultra A/B can run in the first release.

One line each: what it enforces or adds, the kernel interface it uses, and its status.

| Pack | What it enforces or adds | Kernel interface used | Status |
|---|---|---|---|
| Advisor [W] (D5, D23, T4) | Mandatory Optimax Advisor consultation before plan exit and before the first high-tier spawn of a phase, with its own ladder. Native advisor output satisfies the gate | `role.register` (advisor, read-only, ladder and floors), rules on `ExitPlanMode` and PreToolUse `Agent`, `run.list(role, phase)`, `phase.current`, `host.settings(advisorModel)`, evidence `host_advisor` | First priority (D37). 0.8, on by default on Claude Code when Optimax is on |
| Plan card [W] (D7, D24, T2 policy) | Verdict, width, ownership and rung per node on top of the host's own plan; learned width per task type | `plan.open` (cap and leases), `ladder.get`, `ipc`, `usage.run`, `width` events | First priority (D37). 0.9, on by default |
| Completion [W] (D13, T5 policy) | Stop held while an Optimax run is open and unassessed, accepting host review and advisor output; assessment sampling; grader and gate agreement | `run.list(awaiting_assessment)`, a Stop rule, `score.record` with `host_review` | 0.8, on by default |
| Delegation discipline [W] (D15, T3) | Opt-in root-write gate with a small-edit allowance and a typed override; optional strict orchestrator profile; visible checkpoints; when-not-to-delegate thresholds | A write-tool rule, root versus subagent identity, `phase.current`, `token.register`, pack state, a compiler-emitted agent | 0.8, opt-in after the false-block probe |
| Review ladder [W] | A fixed sweep through every Executor rung, two clean passes per rung | `ladder.list`, `spawn(rung=fixed:n, role=reviewer)`, receipts, `run.list`, pack state for findings | Shipped as a skill; ported to a pack in 0.8 |
| Coding and test-first [W] | Red and green evidence in briefs; the "no new tests unless asked" implementer line; two failed repairs means diagnose before retrying | `gate.declare`, role instructions, `score.record`, `run.list` | 0.9 |
| Cross-host suggestion [W] (D6) | Suggest moving bounded work when a window is low | `host.rate_limits`, `spawn_remote` | 0.10 |
| Team [W] | Publish expiring team rules; a teammate receipt gate | `memory.publish`, a `TaskCompleted` rule | 0.10 |
| Compliance [W] | `/optimax:ci`: a pre-push hook and CI check that commits map to ledger runs, opt-in | A ledger fold query by commit range | 0.9, opt-in |
| Best-of-N [W] | N candidates at chosen rungs, a reviewer picks one | `spawn(rung=fixed)`, leases or worktrees, `score.record` | Later |
| Swarm and team modes [W] | Host agent teams with width and receipts | `agent.spawn` coverage, a `TaskCompleted` rule, `ipc` | Later |
| Workflow benchmark [W] | Width arms: sequential against planned width, by task type, read beside the kernel's Ultra arm (D37) | `usage.run` | First priority (D37). 0.9 |
| Rung probe [W] (D36, survey item 12) | Runs a small capped slice of eligible tasks one rung lower and reports paired scores | `step_request(source=probe)`, `status`, `run.get`, pack state | After policy v7, opt-in |
| Mid-run escalation [W] (D36, item 13) | Re-runs a task one rung higher when an objective gate fails inside the run | `step_request(source=escalation, parent_run_id)`, gate records, a PostToolUse rule, pack state | After policy v7, opt-in |
| Similar-task step-up [W] (D36, item 15) | Starts a task one rung higher when similar past tasks failed on the current rung | `step_request(source=similar_task)`, `run.list`, pack state | Later, once a cell has hundreds of scored runs |

## Pack notes

### Advisor

Claude Code's native `advisor` tool (experimental: `/advisor`, `advisorModel`, `--advisor`) lets the main model consult a stronger one. It is Anthropic-API-only, rank-checked, and toggling it keeps the cache.

- **Gate.** On Claude Code the Optimax Advisor is mandatory (D23). The first high-tier plan or executor spawn of a phase is denied until an Advisor consultation is recorded, and the same check runs at `ExitPlanMode`. The `ExitPlanMode` half needs verify item 7 (architecture section 11.1), so that is an entry check for 0.8.
- **Native advisor output satisfies the gate.** When the native advisor has already advised, the gate is met, recorded as `host_advisor`, and there is no second consultation, so advisor tokens are not billed twice. Whether a native `advisor` call is visible to any hook or the transcript is verify item 8. Until it is, satisfaction is detected from `advisorModel` in user, project and managed settings (a mid-session `/advisor` toggle or `--advisor` flag is invisible, so detection is best effort and says so), and the gate records that it relied on the setting.
- **Ladder.** The Advisor ladder is pack data: Opus Medium > Fable Medium > Opus XHigh > Fable High, with context floors Medium 0, High 1 and Super High 2 (D17). It uses the same learner through `role.register`. Under policy v7 the Advisor role is never-down: its cell moves down only after 10 consecutive eligible 5s (D35), and its context floors still bound every move.
- **Codex.** No native advisor was found (unverified negative), so the Optimax Advisor is a custom agent TOML on a stronger model following the Advisor ladder. The spawn gate applies only if spawn is hookable.
- **Recommend** setting the native advisor if absent; no settings write without consent.
- **Open:** attributing an accepted outcome to the preceding advice (question 4 in the old list).

### Plan card

The plan card and the Advisor are the first-priority packs (D37): together they are how Optimax aims to plan and parallelize at Ultra level without the Ultra cost. The host decomposes (plan mode, the task list, `/batch`, workflows; Codex `update_plan`) and executes. The plan card is kept alongside plan mode (D24): it adds a verdict, width, ownership and a rung per node, and it reads the host plan and writes none, so it does not contradict plan mode. Optimax does not write a second plan (T2).

| Output | Rule |
|---|---|
| Verdict | `parallel`, `partial` or `sequential`, from the work breakdown (`work_breakdown.py`). `readiness` is rewritten to match D7: 3 to 5 wide, not a maximal ready set |
| Width | Parallelize only independent parts with clear file ownership, usually 3 to 5 workers, never above the host cap; sequential and dependent work stays sequential. Learned per task type |
| Ownership | Write sets disjoint by path and, where Graphify's graph exists, by symbol and import. Overlapping or unproven nodes run sequentially. Read-only research nodes own non-overlapping questions |
| Isolation | Parallel writes use worktrees; the kernel selects the worktree variant for the second concurrent writer |
| Rung per node | The role's current rung, from `ladder.get` |

The card is rendered as compact text in the brief and saved in the run directory as `plan.json`, and the width reaches the host as constraints (a brief line, `max_concurrent_threads_per_session` on Codex). The kernel enforces the cap and leases at spawn; the pack sets them through `plan.open`. A `parallel` verdict with write nodes puts the shared interfaces first in the contract. Starting widths use vendor multiples (about 4 times a chat for an agent, 15 times for multi-agent research) as priors; none is a proven saving. Evidence: a 180-configuration study found coordinated gains near 81% on a parallelizable task and losses of 39% to 70% on sequential ones, and CooperBench found two cooperating agents succeeded about 30% less often than one. Learned width ships as recording and starting widths in 0.9, and the per-type rule after the width benchmark supplies thresholds. `parallel-execution.md` still asks for a maximal ready set and continuous dispatch, which contradicts D7, and is rewritten with the pack.

### Completion

The Stop gate holds the stop only while an Optimax run is open and unassessed, and it accepts host review and advisor output as evidence (D13, 2026-12-04). It runs under the kernel's shared loop guard, so the bound is at most 2 blocks per turn, after which the failure is ledgered as `unassessed`. It never denies the action a Stop block demands. With the pack off, the kernel still records `unassessed` at session end, so the learner does not starve silently.

- **Sampling.** Once a cell is stable, LLM assessments are sampled (for example one run in three). Executable gates never are. An unsampled run is accepted on gate and signals alone, and the gate does not wait on it.
- **Agreement.** For runs with both a grader and a gate, record whether they agree. Below about 85% the grader is distrusted: its score cannot overturn a gate result, and the cell assesses every run. Cells without a gate are labelled lower confidence.
- **No second review** on top of a qualifying host review (the T5 clause).
- **Not assessor calibration.** The agreement check compares a grader with a gate the project already runs. It is not the human-graded calibration of survey item 14, which the owner rejected on 2026-12-04 (below).
- **Brief field.** An acceptance check, executable where possible.

### Delegation discipline

The root orchestrates and does not author large edits itself. This is one pattern, so it is a pack, and it is opt-in on Claude Code after a probe shows few false blocks (D15 amended 2026-12-03; D13 addition 2026-12-04: the root-edit block is non-critical).

- **Allowance.** Edits of at most 1 file and 10 changed lines per phase (proposed, measured from the Edit input) are allowed and logged as `direct` events. Larger Edit, Write, MultiEdit and NotebookEdit calls are denied with a one-line reason naming `optimax-implementer` and the override. A user-typed `/optimax:direct [reason]` allows root writes for one phase; it is a pack token minted only from typed text. Subagent writes are always allowed, and so are root writes to Optimax run and plan files and root `git commit`, `merge` and `push`.
- **Bash.** Root shell writes are recorded, not blocked: the kernel's Stop working-tree fingerprint records `unattributed_change`, and the audit counts it. MCP write tools are matched by a maintained list.
- **Why an allowance.** The brief tax runs about 2.6 to 6 times on small tasks, so small edits stay allowed. When-not-to-delegate thresholds (small tasks, late in a session, large shared context) are policy parameters of this pack.
- **Strict profile.** An optional main-thread profile, `optimax-orchestrator` (`--agent` or the settings `agent` key, `model: inherit`, `disallowedTools: Edit, Write, MultiEdit, NotebookEdit`), set at session start so it is cache-safe. It is offered, not the default, because it applies even when Optimax is off.
- **Gate for opt-in.** The pack's own false-block corpus (CP-E7: 50 or more real sessions through each gate, content-free fixtures, a pre-registered labelling rule) must show near-zero false blocks before it is offered, and CP-E6 measures the fingerprint's precision and recall on seeded Bash and subagent writes. 0.8 no longer waits on this corpus. What counts as a phase is the kernel's definition (architecture question 7).
- **Checkpoints.** Visible checkpoints and the substantive-execution boundary (`native-modes.md`, `parallel-execution.md`) belong to this pack, as does the execution-contract text now in `calculator.md`.

### Routing packs (policy v7)

Three packs use the kernel's `step_request` hook (architecture section 4.2). The kernel clamps every request to every floor, records and assesses the run normally, and marks it `off_cell_rung`, so these runs never feed a cell's windows. The kernel never decides when to probe or escalate and never acts on the results. The packs decide, and read the results from `status` and `run.get`. Numbers marked proposed are set when the pack is built.

- **Rung probe (item 12).** On a small slice of eligible runs, chosen by a hash of the run id so the choice is reproducible, the pack asks for the next lower rung (`source: probe`). The slice is small (proposed 1 run in 10) with a per-cell daily cap (proposed 3). It never probes a protected run (risk 3, a risk flag, class `review` or `security`) or the Advisor, never a cell in down-move probation or flagged `not_tier_problem`, and never a cell whose current epoch began with an up move, since that floor was set by a quality failure. The kernel's clamp means a probe never goes below a floor. The pack reports paired scores for the cell's rung and the rung below; in this release the results are evidence for reports and never move a rung.
- **Mid-run escalation (item 13).** Inside one task, objective gates trigger a step up: a timeout, an empty diff, a failed build or test gate, or a stall (proposed: the same tool call failing 3 times in 6). The host runs the work, so the pack does not stop a run; it asks the orchestrator to re-run the task one rung higher with `source: escalation` and `parent_run_id`. Escalations are capped per task (proposed 1). The parent is scored as an ordinary run on its starting rung, so its failure still counts there, and the discarded attempt's tokens stay attributed to the parent. Gates measure validity, not correctness, so a passing escalated run still needs its normal assessment.
- **Similar-task step-up (item 15).** If similar past tasks in the same class failed on the cell's rung, the pack asks for one rung higher (`source: similar_task`); it only ever steps up. The proposed trigger is at least 2 similar runs with at least half failed. The ledger holds no prompt text, so any similarity index lives in pack state on the user's machine. It waits until cells have hundreds of scored runs, because embedding-only difficulty prediction has a weak record.

**Considered and rejected (owner, 2026-12-04).** Observe-only mode (item 11: each new rule first logs its shadow decision before it acts) and assessor calibration (item 14: agreement with a human-graded sample, tracked for drift) are not planned. The characterization replay and review checks of the v7 delivery plan (architecture section 10.1) stay the safeguards for a rule change.

### Other packs

- **Review ladder.** The shipped `skills/review-ladder/` runs a fixed sweep through every Executor rung with two clean passes each. Fixed-rung runs are excluded from learning unless they match a reservation (kernel). It moves to a manifest and under the word caps in 0.8.
- **Cross-host suggestion.** Suggest moving bounded work to the other host when a window runs low, for example "Claude window about 85%, Codex about 20%: consider handing this bounded task to Codex". It reads the host's own rate-limit fields and calls the kernel's transport. The headroom view across hosts is a solution [S].
- **Team.** Which rules to publish, and a `TaskCompleted` gate that holds a teammate's task until its run has a receipt (teammate model through the `agent.spawn` mod hook). Cross-user aggregation (pooled priors, reporting only) is a solution [S].
- **Compliance.** `/optimax:ci` installs a pre-push hook and a CI script (opt-in, recorded yes, never installed unasked): every commit in the checked range must map to ledger runs with outcomes, otherwise warn or fail. `--no-verify` skips a local hook, so a required CI check is the backstop.
- **Width benchmark.** The public benchmark's width arms (sequential against planned width, by task type) run here. The kernel's benchmark keeps the routing and cache arms only.

## Relocated decisions

These rows were moved here from the kernel documents on 2026-12-04, with the layer tag added. D36 was decided the same day as a workflow decision, and D37 has a workflow half recorded here. Each is also listed as a one-line row in the architecture document.

| ID | Chosen option | Status | Rationale |
|---|---|---|---|
| D5 [W] | Yield to the native advisor when `advisorModel` is set; Optimax Advisor otherwise and on Codex. **Amended by D23 (2026-12-03 and 2026-12-04):** the Optimax Advisor stays mandatory on Claude Code with its own ladder, enforced at plan exit; native advisor output satisfies the gate rather than the Optimax Advisor yielding | Decided 2026-12-02. Relocated 2026-12-04 under the kernel split | Two consult paths would double-bill. Codex has no equivalent [5] |
| D6 suggestion [W] | When one plan's limits run low, suggest handing bounded tasks to the other host's first-party CLI or plugin, and dispatch on the user's yes (automatic only if a project opts in). The transport is kernel; the headroom view across hosts is [S] | Decided 2026-12-02; reconfirmed under D20 on 2026-12-02 (decision card): Optimax keeps `/optimax:dispatch`. Split 2026-12-04 | Moves work to the plan with headroom while subscription credentials stay with each vendor's own tools |
| D7 verdict and plan card [W] | Evidence-gated width: a plan card (task graph) with ownership, verdict, width and rung per node; independent parts only, usually 3 to 5 workers; width learned per task type; the host executes and decomposes, Optimax adds verdict, width and ownership (D20). The width cap and write leases it sets stay in the kernel | Decided 2026-12-02. Relocated 2026-12-04 under the kernel split | The parallel effect flips sign by task type, and parallel writers are the failure frontier |
| D11 [S] | Community priors: opt-in export of anonymized aggregate cells; schema reserved now, built later, off by default | Decided 2026-12-02. Relocated 2026-12-04 under the kernel split | Helps sparse cells show context without breaking the no-telemetry principle |
| D13 relocated parts [W] | Hold or deny at: a large root edit (the root-write gate, now non-critical and opt-in), a high-tier plan or executor spawn with no Advisor consultation recorded in the current phase (native advisor output counts), and Stop while Optimax runs are open and unassessed (only while a run is open, accepting host review and advisor output). The kernel part of D13 (dispatcher, spawn cap and leases, control-file writes, model-run off, unpushed shard bytes, Codex partial/audit, the managed tier, the T9 refinements) stays in the architecture document | Decided 2026-12-02 (typed by the owner); refined 2026-12-03; confirmed with additions 2026-12-04. Relocated 2026-12-04 under the kernel split | Compliance is free and skipping is never silent |
| D15 [W] | Root-write gate. Original text: strict from 0.8; large edits by the main agent are blocked; edits of at most 1 file and 10 lines per phase are allowed and logged; a user-typed `/optimax:direct` gets through; 0.8 waits for a near-zero false-block corpus. **Amended 2026-12-02 (decision card):** root shell writes are recorded through the Stop working-tree fingerprint, not blocked; file-edit tools stay strict. **Superseded in part 2026-12-03 (decision card, O-ROOT):** the gate is not strict in 0.8; it is opt-in on Claude Code after a probe shows few false blocks | Decided 2026-12-02 (owner, decision card); amended 2026-12-02 and 2026-12-03. Relocated 2026-12-04 under the kernel split | The owner asked for every enforcement mechanism; a probe limits user friction |
| D17 Advisor ladder [W] | Advisor: Opus Medium > Fable Medium > Opus XHigh > Fable High (Opus High and Opus Max removed); context floors Medium 0, High 1, Super High 2. The Executor half stays in the kernel | Decided 2026-12-02. Implemented in 0.7.1. Data relocated 2026-12-04 | Same learner (never-down under policy v7, with the slow path of D35); the ladder is registered by the advisor pack |
| D23 [W] | The Optimax Advisor is kept: mandatory on Claude Code, with its own ladder, enforced at plan exit. Native advisor output satisfies the gate, so there is no second consultation when the native advisor already advised | Decided 2026-12-03 (keep) and 2026-12-04 (native output satisfies the gate) | Keeps the independent consultation while avoiding double billing |
| D24 [W] | The plan card is kept alongside plan mode, adding verdict, width, ownership and rung per node without contradicting plan mode. The owner overrode a recommendation to drop it | Decided 2026-12-03 | Verdict and ownership are what the host's plan lacks |
| D36 [W] | Rung probes (survey item 12), mid-run escalation (13) and similar-task step-up (15) are workflow packs on the kernel's `step_request` hook. Observe-only mode (11) and assessor calibration (14) were considered and rejected | Decided 2026-12-04 (owner) | The kernel offers the hook and never acts on the results, so when to probe or escalate is policy |
| D37 workflow half [W] | The planning and parallel-decomposition packs (the Advisor and the plan card, with the workflow benchmark) deliver the value proposition, Ultra-level planning and parallelization without the Ultra cost, and are the first-priority packs. Planning and parallelization are core value and count in comparisons. The kernel half (mechanisms and the Ultra arm) is in the architecture document | Decided 2026-12-04 (owner) | Placement in the workflow layer is kept; priority follows the value proposition |

## Relocated risks, tests and questions

- **Width makes things more expensive.** Parallel work can raise cost without raising quality. The plan pack parallelizes only independent parts with clear ownership, keeps dependent work sequential, and the width benchmark compares sequential against planned width.
- **Root-edit gating causes false blocks or friction.** The allowance, the typed override, the shared loop guard and the pack's own corpus limit it, and the pack stays opt-in until the corpus is clean.
- **Experiments.** CP-E6 (Stop fingerprint precision and recall on seeded writes) and CP-E7 (false-block corpus of 50 or more sessions) belong to delegation discipline.
- **Open questions.** Attributing an accepted outcome to the preceding advice (advisor), the final small-edit numbers (set by the corpus), and the release placement of compliance and team extras.
- **Flow.** A skipped step caught: the orchestrator starts editing five files itself, the write rule denies the edit above the allowance with a reason under 300 characters naming `optimax-implementer`, the corrected call and the override, and a Bash `sed -i` is not denied but is recorded by the stop fingerprint and counted against the compliance rate. A parallel read-heavy fan-out: the host plans a multi-module review, the plan card returns verdict `parallel` and width 3 for three read-only nodes, the first spawn carrying the plan id opens the contract, each reviewer reports a contract delta, and later workers skip duplicate findings.
