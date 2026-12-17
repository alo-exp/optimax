# Adversarial review: Optimax next-version vision and architecture

2026-12-17 · Read-only review of `docs/next/` at commit `b99b1fd` (main). Simulation script for H10: `planning/next-version-review-v7sim.py`.

## Verdict

The plan is not ready to build as written. It has 2 critical, 10 high, 12 medium and 12 low findings. The two critical ones: the A/B gates cannot prove “Ultra-level planning and parallelization, without the Ultra cost”, and enforcement trusts a host event that is not user-only. Many items the documents mark “verify” are now answered by the vendors’ documentation, and several answers contradict the design.

Fix first, in this order:

1. Restate the A/B gates in cost, add normal-mode gates and control arms, and tie the claim to the powered run (C1).
2. Move user tokens off UserPromptSubmit and say what tampering is detected (C2).
3. Measure how much delegated work the router can reach before building it (H1).
4. Fold the 2026-12-10 deltas into the body and settle the mod question (H3, H4).
5. Fix the v7 probation rule and keep the simulation as a test (H10).

| ID | Finding | Recommended fix |
| --- | --- | --- |
| C1 | The A/B gates cannot prove the value proposition, and the 30-task pilot cannot decide them | Gate on cost per accepted task, add normal-mode gates and two control arms, pin the comparators, tie the claim to the powered run |
| C2 | User tokens come from an event that also carries subagent reports, scheduled prompts and pasted text, and their state file is writable | Mint tokens only from typed commands, drop natural-language tokens, detect state tampering |
| H1 | Routing assumes named foreground spawns; the host default is forks and background subagents | Measure the routed share first, redesign read-back for background runs, set a fork policy |
| H2 | “Internal only” gates are on the public site, and public copy states the tagline as achieved | Publish the gates on purpose as a pre-registration and reword copy to goal language |
| H3 | The `agent.spawn` hook needs an in-process JavaScript mod, against “pure Python” and “command hooks only”, and it sets the model only | Drop it from 0.8, or ship a mod deliberately and use it for usage read-back too |
| H4 | The 2026-12-10 deltas (D38) are a table only; the body still states the superseded design | Fold each delta into the sections it names; update both headers and the vision’s decision log |
| H5 | Ledger sync has no actor, and the Stop hold makes it a forced extra turn | Name who commits and pushes, hold at most once at session end, never hold when a push cannot succeed |
| H6 | Self-protection blocks auto memory, plan files, settings edits and plugin work, and fails closed | Guard Optimax’s own paths only, rely on the host’s protected paths, fail open |
| H7 | The Codex design is stale and cannot read its own spawn header, because Codex encrypts the brief for hooks | Design the Codex spawn interface on fields hooks can read; rewrite the Codex column from 0.7.5 evidence |
| H8 | The down-move tie-break compares tokens across models that differ up to 20 times in price | Compare list-price cost per accepted run |
| H9 | 0.8 is a full rewrite with the proof as its first declared cut | Ship the smallest slice that lets the A/B run; extract the pack interface later |
| H10 | The v7 probation revert cannot fire for the relaxed thresholds, so cells oscillate | Probation of at least five runs, treat an early move back up as a revert, add a convergence test |
| M1 | Other v7 gaps: `not_tier_problem` freezes a cell inside one model family; protected streaks; self-labelled causes | Count model changes, not rungs; define the protected rule; audit cause labels |
| M2 | Roles multiply the cells five times, and a missing header sends unknown work to the cheapest rung | Specify migration and scoring per role; keep headerless runs out of learning and off the floor |
| M3 | The score line declares its own assessor kind | Take the assessor from the hook’s own record of who wrote the line |
| M4 | Read-back is weaker than the 0.7.5 receipt, and per-invocation effort did not hold on `general-purpose` | Keep the transcript receipt as primary; pin or test effort for the mapped roles |
| M5 | Ledger shards live on feature branches: branch-dependent learning, late shards, clock skew | State the limits, add a clock drift bound, settle session-ID and worktree rules |
| M6 | A repository file turns on publication of user and session IDs for every user | One-time consent per user and repository; off by default on public remotes |
| M7 | Guarantees are “checked in CI”, but main has no Python test workflow | Stand up CI first; split hermetic and live-host tests |
| M8 | Normative evidence and test criteria live in private files | Commit the protocols and pass criteria next to the documents |
| M9 | On Claude Code the compiler writes static files, and the vision misdescribes it | Ship static plugin agents; keep compile for Codex only |
| M10 | The SessionStart budget is unrealistic: today’s notice alone uses 1,123 of 1,500 characters | Budget from measured sizes; move detail behind a command |
| M11 | The kernel boundary is applied inconsistently (“minimal”, “no scheduler”, “runs no agents”) | Say the learner is built-in policy, or make it a pack; rename the scheduler |
| M12 | Host events that answer open items are unused | Re-read the hook reference for each open item before building |
| L1 to L12 | Stale headers and counts, wrong manifest fields, mixed terms and small contradictions | See the low findings |

## Scope and evidence

The review covers `docs/next/product-vision.md` (309 lines) and `docs/next/architecture-and-design.md` (994 lines) at commit `b99b1fd` on main. Nothing in the repository was changed.

What each finding was checked against:

- **The shipped product.** The workflow backlog, CHANGELOG, README, site copy and the 0.7.5 code: `ladder.py`, `dispatch_guard.py`, `hooks/hooks.json`, both plugin manifests, `performance.py`, `platforms.md` and `native-modes.md`.
- **Vendor documentation.** The current Claude Code pages, fetched 2026-12-16 UTC, and the Codex subagents page, as a stored copy dated the same day. Other Codex facts come from stored copies dated 2026-12-15 and 16.
- **A simulation.** A small Monte Carlo model of the v7 rule, written as a scratch script and not committed.
- **Arithmetic.** The A/B sample-size numbers in section 9.3 are correct.

What could not be verified:

- The research files the documents cite as “project files”: the deep research report, the control-plugin study and the kernel research file. They are not in the repository or the shared project folder, and the Mac was unreachable during the review.
- The GitHub issue numbers and arXiv papers the documents cite.
- Runtime behaviour. Every host fact here comes from documentation, not from a live test.

Sources read: Claude Code [hooks](https://code.claude.com/docs/en/hooks), [subagents](https://code.claude.com/docs/en/sub-agents), [workflows](https://code.claude.com/docs/en/workflows), [permission modes](https://code.claude.com/docs/en/permission-modes), [prompt caching](https://code.claude.com/docs/en/prompt-caching), [model configuration](https://code.claude.com/docs/en/model-config), [settings reference](https://code.claude.com/docs/en/settings-reference), [status line](https://code.claude.com/docs/en/statusline), [advisor](https://code.claude.com/docs/en/advisor), [mods overview](https://code.claude.com/docs/en/plugins/mods/overview), [mod events](https://code.claude.com/docs/en/plugins/mods/events) and [mods reference](https://code.claude.com/docs/en/plugins/mods/reference); Codex [subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents.md); the live [vision page](https://optimax.alolabs.dev/docs/vision/).

## Critical findings

### C1. The A/B gates cannot prove the value proposition, and the pilot cannot decide them

Where: vision “Measurable goals” and “Internal release gates”; architecture 9.3, 10 and 11 (question 19).

Evidence:

- **No normal-mode gate.** All three gates compare Optimax with Ultra only. They pass even if plain normal mode would pass them too. Goal 2, parallel speedup, has no gate, although parallelization is half of the tagline.
- **Tokens are not cost.** Gate 2 is a token ratio. The price seed in 6.4 runs from $0.10 (Haiku 5.5) to $8 (Fable 5.2) per million input tokens. Example: 2M Fable plus 8M Haiku tokens against 9M Fable tokens is a token ratio of 1.11, which fails, at a list-price ratio of about 0.23. The reverse case passes a costlier arm. Section 9.4 already uses “cost per accepted task (API list price)” for the public benchmark.
- **A weak bar with an untested baseline.** The bar is “at least 10% cheaper”. Claude Code workflows already take a cheaper model per stage on request: “Ask Claude to use a smaller model for stages that don’t need the strongest one” ([workflows](https://code.claude.com/docs/en/workflows)). Ultra plus that one instruction may clear the bar with no plugin.
- **Comparators are not pinned.** Question 19 still lists “the Codex mode that counts as Ultra and how each host’s Ultra mode is pinned” as open. On Claude Code, `--effort ultracode` also sets effort to `xhigh` ([model configuration](https://code.claude.com/docs/en/model-config)). On Codex, Ultra “uses maximum reasoning and lets ChatGPT proactively delegate” ([Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents.md)), so effort and delegation come bundled.
- **The pilot cannot pass or fail gate 1.** With 30 pairs and 10% to 20% discordance, the one-sided 95% bound sits 9.5 to 13.4 points below the observed difference. Optimax would have to beat Ultra by 2 or 3 tasks in the sample. Section 11.3 says the same about its own trials: a pilot “cannot clear a quality non-inferiority claim”.
- **The proof is the first cut.** The 0.8 exit criterion is only that the pilot “has run and reported”. Section 10 says: “If 0.8 scope has to give, move the own-workload A/B”.
- **The learner’s starting state is not stated.** Section 9.3 does not say whether the Optimax arm starts at floors or with a trained ledger. K5 (D38) requires per-arm snapshots and subtracting tuning cost, but the protocol text was not updated.

Recommended fix:

- Gate on list-price cost per accepted task, from host-reported tokens priced by model, with cache reads and writes included. Report quota share beside it on subscriptions and keep the token ratio as a secondary figure. This uses the fallback table in 6.4 and adds no user-facing meter, so D22 stands.
- Add normal-mode gates: better than normal mode on acceptance or on wall time for decomposable tasks, and not slower on sequential ones. Add a wall-time gate against Ultra for goal 2.
- Add two control arms: Ultra with a static cheaper-model instruction, and Optimax with the learner frozen at floors. They show what learning adds.
- Pin each comparator before any run: host version, model, effort and how the mode is switched on. If Codex has no comparable mode, scope the claim to Claude Code.
- Pick a cost bar that matches the words, for example at most half of Ultra’s cost, or soften the tagline.
- Tie the claim to the powered run, and treat the pilot as a variance estimate only.

### C2. User tokens come from an event that is not user-only, and their state is writable

Where: architecture 4.1 (user tokens), 4.7 (hook table, self-protection), 6.6 and question 7.

Evidence:

- **The event is shared.** The design says “UserPromptSubmit is the only authentic user channel” and “The model cannot mint one.” The hook reference says “`UserPromptSubmit` hooks don’t fire only on prompts you type”. It also fires for a scheduled task or `/loop` iteration, a background subagent reporting back, and a message from another session ([hooks](https://code.claude.com/docs/en/hooks)).
- **That is the normal path.** Background is the default for subagents, and with fork mode on Claude cannot wait for one in interactive sessions ([subagents](https://code.claude.com/docs/en/sub-agents)). Each delegated run then returns model-written text through this event.
- **Tokens are matched in free text.** They include “explicit user model instructions”, and pasted content arrives expanded in the same `prompt` field. A subagent report or a pasted file that contains `/optimax:off` or “use Opus for this” can mint a token.
- **The phase breaks too.** The phase is the span between two UserPromptSubmit events (question 7). Each background report starts a new phase and ends one-turn tokens early. The Advisor gate is defined per phase.
- **The state file is writable.** Tokens and session state sit in a JSON file under `.git/optimax/` (6.6), described as not writable by the model. Self-protection denies only root writes, and a hook can match shell commands only by pattern. Subagents are not covered, and 4.7 itself says Bash can write through `python -c`.
- **Tampering leaves no trace.** The Stop fingerprint is `git status --porcelain`, which does not see `.git/` or `~/.optimax/`.
- **The verify list misses it.** Item 6 asks only whether UserPromptSubmit shows typed commands. Nothing asks whether the event fires for anything else.

Recommended fix:

- Mint tokens from `UserPromptExpansion`, which “runs when a user-typed command expands” and carries `command_name` and `command_source`. Verify that scheduled and cross-session prompts cannot trigger it.
- Drop natural-language model instructions as tokens. Offer a typed command instead, such as `/optimax:model opus`.
- Define the phase from typed prompts only, and treat an unknown source as not typed.
- Call the guarantee tamper-evident, not tamper-proof. Have hooks record a hash of the state file in the session shard on each write and check it on each read. A mismatch marks the session `degraded` and counts against the compliance rate.
- Add two entry tests: a background report containing `/optimax:off` mints nothing, and a subagent write to the state file is detected.

## High findings

### H1. Routing assumes named foreground spawns; the host default is forks and background subagents

Where: architecture 4.2 (router, read-back), 4.5 (settings audit), 4.7 (bypass table) and D27.

Evidence:

- “Fork mode is on by default from Claude Code v2.1.302”, and Claude can start a fork on its own ([subagents](https://code.claude.com/docs/en/sub-agents)). A fork runs on the parent’s model. The bypass table already says “Forks ignore `model`”.
- Section 4.2 says “Read-back covers foreground spawns; background ones return `async_launched`.” Background is the default, so by the document’s own statement read-back misses the normal case. The reference says `resolvedModel` is present on `async_launched` responses and the usage fields are not ([hooks](https://code.claude.com/docs/en/hooks)), so the limit is misdescribed.
- `Explore` and `Plan` are exempt (D27), and the bypass table says workflow `agent()` calls fire no spawn hook. Workflows are the Ultra mode the product is compared with.
- T1 claims “model and effort of every subagent spawn”. The router’s behaviour for user-defined and third-party agent types is not specified. For an explicit `model` from the orchestrator the text gives two readings: it “needs a user token”, and it is “recorded as `orchestrator_override`”.
- The Stop hook fires while background subagents still run. The host passes `background_tasks` so a hook can tell “done” from “paused waiting for background work”. The design does not use it.
- No metric reports what share of delegated tokens the router set. The compliance rate counts events, and the settings audit omits fork mode.

Recommended fix:

- Before building, count spawns by path on about 20 real sessions: named foreground, named background, fork, built-in and workflow. If the routed share is small, the cost half of the promise needs another mechanism.
- Add “routed share” to `/optimax:audit` and to the A/B report: delegated tokens and cost whose model and effort the router set, over all delegated tokens.
- Take the start model from PostToolUse, and the final model, effort and usage at SubagentStop from the subagent transcript, as the 0.7.5 receipt does.
- State a fork policy, add fork mode to the settings audit, and observe only for agent types Optimax did not generate.
- Read `background_tasks` in every Stop rule.

### H2. “Internal only” gates are public, and public copy states the tagline as achieved

Where: vision “Honest status” and “Internal release gates”; architecture 9.3; README; site.

Evidence:

- Both documents are built into the public site by `site/scripts/content.mjs` (lines 24 and 30), from a public repository. The live [vision page](https://optimax.alolabs.dev/docs/vision/) shows “These gates are internal only and never public; D12 stands” next to the three gate numbers (read 2026-12-16 UTC).
- The vision says “copy that states it as achieved waits for the same A/B.” The site’s meta description, which search results and link previews show, reads “It brings Ultra-level planning and parallelization, without the Ultra cost.”
- README line 5 states the tagline without a qualifier, and line 7 says “as well as they do, or better”.
- The README and home page do carry a caveat (“the design goal, not a measured result”). Previews and a marketplace listing do not.
- “Ultra” is also a subscription tier. The [status line](https://code.claude.com/docs/en/statusline) page lists “Pro, Max, and Ultra subscribers”, and the repository’s `native-modes.md` says “Ultra is a subscription name”. “Without the Ultra cost” can be read as a claim about a plan price.

Recommended fix:

- Publish the gates on purpose as a pre-registration, which is more credible than private gates. Amend D12 to “no public pledge of results; the test and its results are public”. The alternative is to move the numbers to a private file and stop publishing both documents.
- Reword the meta descriptions and the README lead to goal language until the powered A/B reports. Remove “or better” until gate 3 passes.
- Define “Ultra mode” once, by host and setting, wherever the tagline appears.

### H3. The `agent.spawn` hook needs an in-process JavaScript mod, and it sets the model only

Where: D28; architecture 2.3, 2.5, 4.2, 4.7 and 10.

Evidence:

- Section 2.3 fixes “Pure Python standard library” and “Command hooks only”. D28 puts the router on the `agent.spawn` mod hook in 0.8.
- A mod is “made of JavaScript or TypeScript event handlers”. It is “code that runs with your permissions, inside Claude Code”, and “Mods aren’t sandboxed” ([mods overview](https://code.claude.com/docs/en/plugins/mods/overview)). That changes the plugin’s trust posture and needs its own tests and consent text.
- The reference gives one use: “To choose the model of one that is starting, call `next({ ...e, model })`”. For a resumed run, “Claude Code ignores the change” ([mods reference](https://code.claude.com/docs/en/plugins/mods/reference)). Effort is not mentioned.
- Seven of the eight Claude rungs share a model with another rung and differ from it only by effort. A model-only hook cannot apply the ladder, and the claim that the mod hook “covers teammates and resumes” does not hold for resumes.
- Section 2.5 still lists the hook as “Availability and fields unverified”. The documentation now answers it.
- If a mod ships anyway, `turn.step` gives each request’s token usage and answering model per `agentId` ([mod events](https://code.claude.com/docs/en/plugins/mods/events)). That is the supported source for what the attribution adapters rebuild from logs the vendors call internal. The plan cuts “plugin mods as a default beyond `agent.spawn`”.

Recommended fix:

- For 0.8, ship no mod. Keep “command hooks only”, leave teammates and resumes audited, and amend D28.
- Otherwise ship the mod as a separate, consented component and use it fully: `turn.step` for usage and read-back, `agent.spawn` for the teammate model. Do not ship a mod for a model-only spawn hook.

### H4. The D38 deltas are a table at the back; the body still states the superseded design

Where: architecture 4.2, 4.6, 4.7, 9.3 and 11.3; vision header, section 5 and decision log.

Evidence:

- Sections 4.2 and 4.7 say the router returns `permissionDecision: "allow"` on every rewritten call, and the bypass table says “the hook always sends `allow`”. K2 says “Replace the unconditional `allow`”.
- Section 4.7 says “Optimax never answers a permission prompt.” An `allow` “skips the permission prompt” ([hooks](https://code.claude.com/docs/en/hooks)), so the router answers it on every spawn. In auto mode the plugin’s answer then stands in for the classifier’s review. The vendor states that effect outright for `SendMessage` ([permission modes](https://code.claude.com/docs/en/permission-modes)); for `Agent` it should be tested.
- Vision section 5 says “The kernel controls duplicate recall between the two.” K8 accepts duplication and adds no gate.
- Section 4.2 calls effort eligibility “open (question 2)”. K1 closed it.
- K6 makes enforced parallel-writer admission “Test first”. Vision section 5 has admission “on by default” in 0.8, and the parity table says “Enforced”.
- The architecture status line says “revised 2026-12-04” and “D1 to D37”, although D38 is in section 12. The vision stops at D37.
- Both documents are published and are the build specification. A reader of section 4 builds the superseded design.

Recommended fix:

- Fold each K row into the sections it names, mark the replaced sentences, and update 9.3 for K5.
- Update both headers and add D38 to the vision’s decision log.
- Add a site test that the highest decision number is the same in both documents.

### H5. Ledger sync has no actor, and the Stop hold makes it a forced extra turn

Where: architecture 2.3, 4.3 (sync path, seal), 4.6, 4.7 (Stop) and 5.4; vision section 5.

Evidence:

- Hooks may run no git except one `git status --porcelain` (2.3). Sync “turns on automatically” with “no model-run step” (4.6). Yet “each session commits only its own shards on the thread branch and pushes” (5.4). Nothing is left to run the commit and the push. In 0.7.5 the Orchestrator runs `sync`, and “Hooks never run sync” (`calculator.md`).
- The Stop hold blocks while a shard is ahead of its pushed marker. Stop fires at the end of every turn, although the vision calls it “ending a session”. Each turn that writes a ledger row then costs a blocked stop, a model turn to commit and push, and a second stop. Section 11.2 admits that “no run measured its cost”.
- Each push adds a commit to the user’s branch and starts any CI that runs on push.
- Pushes that cannot succeed are not handled. Today `sync` refuses on `main`, `master`, `trunk`, `release/*`, the default branch and a detached HEAD. A solo developer on `main`, the first persona, would hit the hold on every turn until the loop guard releases it.
- “A shard’s last row is a `seal`, written at Stop after the push.” The seal is then an unpushed row, and Stop is per turn. Either every turn adds a seal, or pushed shards stay unsealed, and “unsealed shards are never compacted”.

Recommended fix:

- Name the actor. Either allow one bounded, consented git subprocess in a hook and amend 2.3, or keep sync model-run and delete “no model-run step”.
- Hold at most once, at session end, and batch pushes. Never hold when the push cannot succeed; record `sync_deferred` instead.
- Write the seal at `SessionEnd`, or replace it with `shard_seq` plus a closed marker.
- Count the sync turns and pushes as overhead in the A/B.

### H6. Self-protection blocks ordinary work, duplicates the host and fails closed

Where: architecture 4.7 (self-protection row, fail modes).

Evidence:

- The rule denies root writes, “including through Bash”, to `.claude/settings*.json`, `~/.claude/`, plugin directories, `~/.codex/config.toml` and hook files.
- `~/.claude/` holds auto memory (`~/.claude/projects/<project>/memory/`) and plan files (`~/.claude/plans/`). The host exempts both from its own protected paths ([permission modes](https://code.claude.com/docs/en/permission-modes)), and D29 keeps auto memory on. As written the rule blocks them.
- The host already protects `.git`, `.claude`, settings files and plugin folders, per permission mode. D20 says Optimax “does not do what the host already does”.
- A user who asks Claude to edit `.claude/settings.json` is refused, although the conflict order puts the user above Optimax. Work on any plugin, Optimax included, is refused for the root model.
- “Only self-protection sets `onFailure: "block"`.” Its matcher must cover Bash, Write and Edit, so a crash, a timeout or a missing `python3` blocks every shell and edit call. A kill switch read inside the hook cannot help when the hook cannot start.

Recommended fix:

- Guard Optimax’s own paths only: `model-perf/`, `~/.optimax/` and the session-state directory, for subagents as well as the root.
- Leave `.claude`, settings and plugin folders to the host’s protected paths.
- Fail open with a ledgered `hook_error`, like every other rule.
- Let a typed user token pass a guarded write.

### H7. The Codex design is stale and cannot read its own spawn header

Where: architecture 4.2 (Spawn ABI, read-back), 4.7 (hook table, parity) and 11.1 item 12.

Evidence:

- The 0.7.5 release notes record that “Codex encrypts the brief for hooks”, and `dispatch_guard.py` reads only `task_name`, `model` and `reasoning_effort`. The new Spawn ABI puts tier, class, rubric, `owns=` and `plan=` in a header line of the brief and retires the `ox_` task names. Neither document mentions the encryption. On Codex the router could not read the tier, the rubric or the leases.
- Section 4.7 says the Codex spawn hook “was not tested” and “the only Codex run showed untrusted hooks skipped”. 0.7.5, released the day before that revision, live-tested a trusted deny on `spawn_agent`: “30 of 30 on Codex”.
- `platforms.md` says “`spawn_agent`, `wait_agent` and `list_agents` do not return model, effort or thread id, so the rollout is the receipt.” The planned `agentId` join has no Codex equivalent.
- Codex in 0.8 is “static role agent TOML plus SubagentStart capture”. One TOML per role holds one model and effort, so every tier of a role shares a rung. That is less than the prepared, guarded spawns 0.7.5 ships.
- The Codex documentation now answers several “unverified” items: PreToolUse covers `spawn_agent` and `apply_patch`, `updatedInput` needs `permissionDecision: "allow"`, a Stop block and `stop_hook_active` are documented, and untrusted hooks print a startup warning (stored copies, 2026-12-15 and 16).

Recommended fix:

- Design the Codex spawn interface on fields hooks can read: the task name for the run and tier, and `model` and `reasoning_effort` for the rung. Or keep `prepare` as a model step on Codex.
- Rewrite the Codex column and the parity table from 0.7.5 evidence and the current documentation.
- Add “the hook can read the header” as the first step of the 0.9 gate.
- Do not ship less on Codex than 0.7.5 enforces.

### H8. The down-move tie-break compares tokens across models

Where: architecture 4.2 step 7; D9 as amended.

Evidence:

- A permitted down move goes ahead only if the target rung’s tokens per accepted run are at least 10% lower.
- Five of the seven adjacent Claude rung pairs change model. List prices per million input tokens in 6.4 are $0.10 for Haiku, $2 for Sonnet, $4 for Opus and $8 for Fable.
- A move from Sonnet High down to Haiku Max that uses 50% more tokens is held as `no_cost_saving`, although it costs about 13 times less.
- A move from Opus XHigh down to Fable Medium that uses 20% fewer tokens goes ahead, although Fable costs twice as much per token, so cost rises about 60%.
- The ladder is not monotone in token price: step 5 (Fable Medium) to step 6 (Opus XHigh) halves it. The static test checks effort order within a model family only.
- “Tokens per accepted run” is undefined when a rung has no accepted run, and the text does not say whether rejected runs’ tokens count. They should, because rework is the cost of a cheaper rung.

Recommended fix:

- Compare list-price cost per accepted run: all tokens of all eligible runs on the rung, priced by model, divided by accepted runs. The fallback table in 6.4 is enough.
- This is an internal figure, so D22 is untouched. D9’s wording needs an owner amendment.
- Use the same unit in the A/B gate (C1).

### H9. 0.8 is a full rewrite, with the proof as its first declared cut

Where: architecture 10, 11 and 11.1; vision roadmap; workflow backlog.

Evidence:

- The 0.8 row lists about 25 kernel components. The release also carries five first-party packs, the v7 prerequisite in nine slices, and the K2 to K7 trials.
- Section 11.1 lists 18 host behaviours to verify before building, and the paragraph above it lists about 20 more.
- A versioned pack interface, a manifest schema and a conformance suite ship in 0.8, while “packs are not separate plugins in 0.8” and third-party packs come later. The interface is fixed before any outside pack uses it.
- The word caps require cutting the main skill from 4,560 to 1,500 words in the same release.
- “If 0.8 scope has to give, move the own-workload A/B and the marketplace submission, not the dispatcher.” The release whose purpose is the proof drops the proof first.

Recommended fix:

- Make the first release the smallest slice that lets the A/B run on Claude Code: the spawn router with receipts on today’s ledger and the v7 rule, per-run attribution from transcripts, the Advisor and plan card as they are, and the harness.
- Hard-code first-party rules now, and extract the pack interface after two packs exist.
- Move ledger shards, self-protection, memory scopes and Codex parity to the next release.
- Make “the A/B has reported” the gate for a marketplace listing with comparative copy.

### H10. The v7 probation revert cannot fire for the relaxed thresholds, so cells oscillate

Where: architecture 4.2 steps 5 and 8; vision section 5 (“a down move that does not hold is reverted”).

Evidence:

- Probation is “the first `need` eligible runs on the lower rung”. A revert needs “a hard failure, or a full window averaging 4.5 or lower, during probation”. A full window is five runs. With `need` 3 or 4 it cannot fill inside probation, so only a hard failure in the first three or four runs can revert the move and double `need`.
- A simulation of the rule as written shows the effect. Assumptions: independent scores per run; the cheaper rung scores 5 half the time and never fails hard; the dearer rung scores 5 in 85% of runs; 300 runs per cell; 4,000 cells.

| Rule | Runs spent on the weaker rung | Rung moves per 100 runs | `down_reverted` per 100 runs |
| --- | --- | --- | --- |
| v6 today (five straight 5s to move down) | 45.5% | 12.8 | not in v6 |
| v7 as written, `need` 3 | 62.6% | 17.6 | 0 |
| v7 as written, `need` 4 | 53.4% | 15.0 | 0 |
| v7 as written, `need` 5 | 22.5% | 6.3 | 2.5 |
| v7 with probation of at least five runs, `need` 3 | 24.8% | 6.9 | 2.7 |

- When the cheaper rung is just as good, every variant settles on it for about 90% of runs. The fix costs no savings.
- The down rule reads only the current rung’s streak. By the cited source’s own method, three straight 5s bound that rung’s pass rate at 0.58 with 80% confidence. They say nothing about the rung below.
- `need` is capped at 10, so a rung that failed many times is still retried on a fixed cycle.

Recommended fix:

- Make probation last at least five runs, and count any move back up inside the first full window after a down move as `down_reverted`.
- Let `need` also depend on the lower rung’s own record: how the cell last left it, and its pass rate there.
- Replace the cap of 10 with a longer back-off.
- Keep the simulation as a test with convergence properties, such as a bound on the share of runs spent on a rung whose expected score is below target.
- Reconsider observe-only mode (rejected in D36) for the first weeks of v7, so the rule is checked on real ledgers before it moves rungs.

## Medium findings

### M1. Other gaps in the v7 rule

Where: architecture 4.2 steps 2, 5, 6 and 10; 6.2.

Evidence:

- `not_tier_problem` sets after “two consecutive up moves with no window above 4.5 between them”, and the cell then “climbs no further”. The first three Claude rungs are all Haiku and the first three Codex rungs are all Terra. A low-tier task class the small model cannot do climbs two rungs, is flagged and stays on that model, one step short of the first different model.
- Protected runs keep “their own slow-path streak” (6.2), but a cell has one position. When ordinary work reaches `need`, the cell moves down for reviews and security work too.
- The cause label decides eligibility. A low score labelled `spec`, `environment` or `tooling` leaves every window. The orchestrator writes that label, and its own brief may be the cause. The share is reported but not bounded.
- “The last three runs” in step 5 does not say whether it means the streak or the epoch.

Recommended fix: count changes of model, not rungs, before setting the flag. State whether a normal-streak move applies to protected runs; the safer rule keeps them on the old rung until their own streak allows the move. Sample and audit cause labels, and alert above a set share. Define the terms.

### M2. Roles multiply the cells, and a missing header sends unknown work to the cheapest rung

Where: architecture 4.2 (role registry, floor table, learner) and 5.3; D13.

Evidence:

- `ladder.py` knows two roles today, `executor` and `advisor`. The new cell is host, role and tier, with five executor-type roles. That is about five times as many cells for the same runs. The document’s own alert fires when fewer than half the runs sit in cells with five runs.
- How existing `executor` tracks become role cells is not specified.
- Reviewer and verifier are roles with ladders, but who scores a reviewer’s run independently is not stated.
- “A missing header takes the role floor.” A forgotten header sends work of unknown difficulty to the cheapest rung with unknown risk. The text does not say which cell those runs feed. If they feed the low-tier cell, hard work pushes that cell up.

Recommended fix: specify the migration, for example by copying each `executor` track to the role cells as a starting rung. Name the assessor for each role. Keep headerless runs out of learning, and run them without a rewrite or at the medium floor.

### M3. The score line declares its own assessor

Where: architecture 4.3 (Score ABI).

Evidence:

- `optimax-score: run=<id> score=<0-5> assessor=<reviewer|gate|host_review>` is text in an agent’s report, parsed at SubagentStop. Eligibility depends on the assessor kind, and the line states its own kind.
- The text does not say that a line from the run’s own agent is refused.
- The hook already knows who wrote the line: the agent type, and the reservation with `assesses=`.

Recommended fix: ignore the `assessor=` field. Take the kind from the emitting agent’s reservation, and refuse a line from the run’s own agent.

### M4. Read-back is weaker than the 0.7.5 receipt

Where: architecture 4.2 (read-back), 4.5 (settings audit) and K1; vision section 5.

Evidence:

- The primary source is `resolvedModel`, the “Model the subagent started on” ([hooks](https://code.claude.com/docs/en/hooks)). It misses a change during the run. `receipt.py` in 0.7.5 reads the model and effort of every assistant message and reports mixed runs.
- The 0.7.5 live test found that “the `general-purpose` agent type may not hold the prepared effort (a Haiku High run ran at medium). Agent types pinned to a model and effort held it in every run.” The new design maps researcher and writer to `general-purpose`, uses one agent per role with the rung set per invocation, and K1 makes requested-only effort eligible.
- “Subagents inherit the configured advisor” ([advisor](https://code.claude.com/docs/en/advisor)). A run on a Haiku rung with `advisorModel` set is not a Haiku-only run, in cost or in score. The settings audit does not flag it.

Recommended fix: keep the transcript receipt as the primary read-back at SubagentStop. Use the hook input’s `effort.level` as the observed effort. Test per-invocation effort on `general-purpose` before relying on it, or pin one agent per rung for those roles. Record advisor use per run and treat it as a separate condition.

### M5. Ledger shards live on feature branches

Where: architecture 4.3 (D16), 5.4 and 11.2.

Evidence:

- Shards are committed to the thread branch. A new branch from main does not see shards on unmerged branches, so the learner’s position depends on the checkout. This is true today; the new fold adds that a late shard can turn earlier evidence `off_rung`.
- The clock rule takes “max(wall clock, last HLC + 1)” and folds in the largest value read. One machine with a clock far ahead pulls every later writer forward. The test covers 10 minutes of skew only.
- “Session ID uniqueness across resume and fork” is still open, and it decides whether one shard can have two writers.
- In a linked worktree `.git` is a file. Where `.git/optimax/` resolves there, and how a hook inside a worktree subagent finds the session state, is not stated.

Recommended fix: state the branch limits and count `off_rung` losses in `status`. Add the usual drift bound at write time, so a writer refuses to adopt a clock value far ahead of its own. Resolve the session-ID question before fixing the layout. Key state by session ID, not by working directory.

### M6. A repository file turns on publication for every user

Where: architecture 4.6, 5.4, 8.2a and question 10; vision principle 5.

Evidence:

- Committing `.optimax/team.json` turns sync on “for every on session, with no extra step”. A synced ledger “publishes user IDs, session IDs, model IDs and scores in git history”.
- Section 8.2a says “A repository file never turns on activation or enforcement”, and principle 5 is “Consent before change”. Publication is switched by a repository file, with one notice per session.
- On a public repository this is public disclosure. Removing the model-run sync step also removes the last point where the user would notice.

Recommended fix: ask each user once per repository before the first push, and record the answer in user state. Default to off when the remote is public. Offer a pseudonymous user ID.

### M7. “Checked in CI” has no CI behind it

Where: architecture 2.6, 4.7, 4.8, 9.1 and 9.6. The architecture document names CI 22 times.

Evidence:

- `.github/workflows/` on main holds only `pages.yml`, which builds the site. No workflow runs the Python tests.
- Many of the checks need a live host: plugin delivery, the spawn rewrite, Stop blocking and Codex trust. They need credentials and paid model calls, so they cannot run on a pull request.
- The latency budgets are absolute, such as 150 ms at p95 for PreToolUse. On shared runners, timing noise can exceed a budget of that size.

Recommended fix: add the Python test workflow first, since the v7 slices need it too. Split the tests into hermetic ones for CI and live-host ones for a scheduled canary on a machine with credentials. Check latency as a regression against a baseline on the same runner.

### M8. Normative evidence and test criteria are in private files

Where: architecture 4.7, 9.5, 11 and 11.3; vision sources.

Evidence:

- The documents cite “project files” for the deep research report, the control-plugin study, the D20 audit, the routing survey and the kernel research file. Section 11.3 says “Pass criteria, controls and arms for each test are in the research file”.
- None of these is in the repository or in the project’s shared folder.
- Labels such as E1 to E9, CP-E1 to CP-E10, T9 and A12 are defined only there.
- Both documents are public, so readers see claims whose evidence they cannot check.

Recommended fix: commit the normative parts next to the documents: test protocols, pass criteria and the experiment list with results. Cite them by path.

### M9. On Claude Code the compiler writes static files

Where: architecture 4.2 (compiler), 5.2 and 6.5; vision summary.

Evidence:

- “There is one agent per role, not per rung”, with a default at the role floor, and the learned rung “travels with each delegation”. The generated Claude Code agent files never change with learning.
- The dry run, apply, revert, consent, backup and manifest steps then exist to write a few static files. The plugin could ship them in its own agents folder. Where generated files live is still “unverified and is the first 0.8 task”.
- The vision says Optimax “compiles what it learns on the user’s own work into per-role agents”. On Claude Code it does not.

Recommended fix: ship static plugin agents on Claude Code. Keep `compile` for Codex, where the rung does live in a file. Correct the vision sentence.

### M10. The SessionStart budget is unrealistic

Where: architecture 4.5, 4.7 (takeovers) and 9.6.

Evidence:

- The target is “about 1,500 characters in total”, of which the takeover block may use 600.
- The same output must carry the state, mode and enforcement level, the settings-audit findings, the publication notice when sync is on, the identity disclosure in cloud sessions, and pack notices.
- Measured on 0.7.5 in a test project: the startup notice alone is 1,123 characters, and the one after compaction is 504.

Recommended fix: set the budget from measured sizes per item. Keep only state and takeovers in the block, and put the audit findings behind `/optimax:audit` with a one-line pointer.

### M11. The kernel boundary is applied inconsistently

Where: vision sections 2 and 7; architecture 2.2, 4.2 and 4.7.

Evidence:

- By the documents’ own test, “a decision about whether or how work proceeds is workflow”. The v7 learning rule, the rubric floor table and the rejection of a tier below the rubric floor decide exactly that, and they are kernel.
- “The host decides and executes” sits beside takeover T1, in which Optimax sets the model and effort of every spawn.
- “No runtime, scheduler” and “It runs no agents” sit beside a kernel component named Scheduler, `/optimax:dispatch`, which starts the other host’s CLI, and `bench ab`, which runs headless sessions.

Recommended fix: say plainly that the kernel has one built-in policy, the learner, or move the rule into a first-party pack over a smaller hook. Rename the component. Reword “runs no agents” to leave out the two commands.

### M12. Host events that answer open items are unused

Where: architecture 4.7 (hook set), 4.8 and 11.1. The document counts 34 events and uses about ten.

Evidence, all from the [hooks](https://code.claude.com/docs/en/hooks) reference unless noted:

- `UserPromptExpansion` fires for typed commands (C2 and verify item 6).
- `SessionEnd`, `Interrupt` and `StopFailure` fit the seal, the final sync and `abandoned` runs.
- `ConfigChange` and `FileChanged` fit settings that change mid-session and state-file tampering.
- `WorktreeCreate` and `WorktreeRemove` fit the worktree identity K6 needs.
- `PermissionDenied` fits the denials the router says it logs.
- `ExitPlanMode` is a tool matched by PreToolUse, which settles verify item 7.
- A mod’s `turn.step` shows native advisor calls in `serverToolUses` ([mod events](https://code.claude.com/docs/en/plugins/mods/events)). That answers verify item 8 for mods only.
- Codex documents `PreModelRequest` and `PostModelRequest` (stored copy, 2026-12-15).

Recommended fix: before building each rule, re-read the hook reference for the event that fits it, and close the verify items the documentation now answers.

## Low findings

These are inaccuracies and small contradictions. None changes the design.

| ID | Where | Issue | Fix |
| --- | --- | --- | --- |
| L1 | Both headers | The architecture status line says “revised 2026-12-04” and “D1 to D37”, but D38 (2026-12-10) is in section 12. The vision header and decision log stop at D37 | Update with H4 |
| L2 | Architecture 3.1, 4.8 and 7 | “34 hook events”; the reference lists 35. `ExitPlanMode` is listed as a dispatcher event, but it is a tool | Correct the count; register that rule on PreToolUse |
| L3 | Architecture 6.4 and 7 | Cache reads are “0.1 for other models” and Codex “cached input at 0.1 times”. The price seed gives 0.05 for gpt-6.2-astra, gpt-6.2-sol and gpt-6.1-terra | Make the text and the table agree |
| L4 | Architecture 4.9 | `homepage`, `repository` and `license` “are in the Codex manifest”. They are in `.claude-plugin/plugin.json`; `.codex-plugin/plugin.json` has none of them | Correct the sentence or add the fields |
| L5 | Architecture 2.6 and 9.6 | The over-cap list omits `context-stack/SKILL.md`, at 2,014 words | Add it |
| L6 | Architecture 4.7 | “Never exit 2, which the host shows as a hook error.” 0.7.5 records that a JSON deny also follows the host’s `PreToolUse:Agent hook error:` prefix. The 300-character cap must also hold “the literal corrected call and the user’s escape”, and today’s deny runs to several lines | Restate the reason; test the cap against real deny texts |
| L7 | Vision section 1 | Plus limits of “6 to 50 messages per five hours on its top model” are dated. The pricing page copy read on 2026-12-16 lists a newer top model with other limits | Re-check and date the figure |
| L8 | Both roadmaps | A “Later” row sits between 0.10 and 1.0 | Give it a version or move it after 1.0 |
| L9 | Both documents | “Stop” is the end of a turn in the host and “ending a session” in the vision. “Ultra” covers a Claude Code setting, a Codex intelligence level and a subscription tier | Define each term once |
| L10 | Architecture 6.2 | The cell-key table lists rung and epoch as key parts. Section 4.2 defines the cell as host, role and tier floor, plus lineage | Split the table into key and state |
| L11 | Architecture 2.4 rule 7 | The ban on per-call context rests on one issue number (“a measured 22k-token cache rewrite”). The same rule’s “(believed not to; verify)” is answered: scoped deny rules “don’t change which tools Claude sees” ([prompt caching](https://code.claude.com/docs/en/prompt-caching)) | Re-measure with CP-E2; cite the page |
| L12 | Architecture 5.4 step 3 | The fold over all shards “never moves a rung”, while 4.3 derives rung moves at fold time | Say that teammates’ shards never move a rung and the user’s own do |

## Logged separately

These sit outside the two documents. They are recorded here and were not acted on.

- The GitHub repository description still says “a five-tool context and memory stack”. The stack has had three tools since 0.7.0.
- `site/content/docs/roadmap.md` says “None of it is in Optimax 0.7.0” and that the plans “record decisions D1 to D14”. The release is 0.7.5 and the decisions run to D38.
- README line 12 promises “the widest set of tasks that are ready and do not conflict”. The backlog says the plan card is “rewritten to match D7: 3 to 5 wide, not a maximal ready set”.
- The `alo-exp/optimax-bench` repository was not examined.

## What held up

These claims were checked and are correct, so they need no rework.

- The ladders and tier floors in section 4.2 match `ladder.py`.
- The Claude prices in 6.4 and the cache multipliers match the vendor price page: reads at 0.025, 0.05 and 0.1 times input, writes at 1.25 and 2 times.
- Subagent model precedence, per-invocation effort from 2.1.292, `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` from 2.1.257, and plugin agents ignoring `hooks`, `mcpServers` and `permissionMode`.
- The Stop cap of 8 that resets on each tool call, `onFailure: "block"`, and the 10,000-character cap on hook output.
- Plugin skills, agents and hooks do not invalidate the prompt cache, and a bare tool deny removes the tool definition.
- The cost figures in vision section 1: $13 per developer per active day, $150 to $250 per month, and about 7 times for agent teams.
- The sample-size arithmetic in 9.3.

The documentation now answers these verify items in section 11.1, so they can be closed:

- Item 1: `agent_id` and `agent_type` are documented hook input fields.
- Item 4: SubagentStop carries `agent_transcript_path` and `last_assistant_message`.
- Item 5: `stop_hook_active` is documented.
- Items 6, 7 and 8: see M12.
- Item 10: “Only managed settings can disable managed hooks.” A user’s `disableAllHooks` does not stop managed hooks or the hooks of force-enabled plugins ([settings reference](https://code.claude.com/docs/en/settings-reference)).
- Item 11: `agent.spawn` exists and sets the model only (H3).
- Item 13: on most events, “when a hook fails or times out, Claude Code still carries out the action”.
- Item 17: the status line input documents `rate_limits.five_hour` and `rate_limits.seven_day` ([status line](https://code.claude.com/docs/en/statusline)).
- `maxTurns` and `isolation` are documented agent fields.

## Suggested order of work

1. **Decide the claim and its test** (C1, H2, H8): the cost unit, the gates, the comparators, and what public copy says until the powered run reports.
2. **Measure before designing further** (H1, M4, M10): spawn paths and routed share on real sessions, effort fidelity on `general-purpose`, and SessionStart sizes.
3. **Correct the documents** (H4, H7, M12, L1 to L12): fold in D38, rewrite the Codex column, and close the verify items the documentation answers.
4. **Redesign trust and enforcement** (C2, H3, H5, H6, M3, M6): tokens, the mod question, sync, self-protection, the score line and consent.
5. **Fix the learner specification before building policy v7** (H10, M1, M2), with the simulation as a test. Stand up CI first (M7).
6. **Re-scope 0.8 around the A/B** (H9, M9, M11), and commit the evidence files (M8).
