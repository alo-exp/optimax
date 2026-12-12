---
title: Review Ladder
summary: Run a staged, independent review, repair and verification of a scope you define, in rounds that climb every rung of the Executor ladder.
order: 22
group: Using Optimax
keywords: [review ladder, code review, review and repair, round mode, per-rung mode, clean pass, audit, verification, review-ladder, staged review, independent review]
---

Review Ladder is a bundled skill for an explicitly requested review. It works in round mode by default. Each round sends fresh reviewers up every rung from lowest to highest, with no fixes between rungs. After the top rung, the accepted findings are fixed in one fix round, and the whole ladder runs again. The review stops when a full round leaves no accepted S1, S2 or S3 finding. It keeps your chosen Orchestrator and is independent of whether the adaptive Optimax policy is on.

An older flow, per-rung mode, is opt-in: it runs only when you name it (see below).

It is thorough, which also means it takes time and model usage. Set a budget or stop condition when you start (see the limits below).

## Start a review

Once your host has discovered the bundled skill, invoke it and describe the scope.

Claude Code:

```text
/optimax:review-ladder Review and repair the payment module in src/payments, including its tests. Exclude vendored code.
```

Codex:

```text
$review-ladder Review and repair the payment module in src/payments, including its tests. Exclude vendored code.
```

Short aliases depend on your host. Use the command name your host shows. Discovery alone does not start a review: it runs only when you ask for it, and it does not expand an ordinary request for a code review.

A good scope names the paths or behaviors, what is out of scope, the checks that must pass, and when to stop. Optimax asks only for what is genuinely missing.

## What it does

1. **Establishes a contract.** It records the scope, requirement sources, the exact candidate being reviewed (commit plus working-tree changes), the ladder for your host (the one you or your project define, otherwise the Optimax Executor ladder), required checks, delivery obligations, capacity and any time or cost limit.
2. **Runs every rung from lowest to highest.** Each round, fresh read-only reviewers work in parallel on partitions of the scope at every rung, with no fixes between rungs. Every rung looks at all lenses: security, correctness, tests and docs/UX. Nothing is skipped and the round does not stop early. Reviewers never edit files and never approve their own work.
3. **Triages after each rung.** The Orchestrator checks each finding against the source and evidence, and decides to accept it, revise its severity or reject with a one-line reason. The severity scale is S1 to S4: S1 Critical for data loss, a security or safety breach, or a scope unusable with no workaround; S2 High for a contracted behavior that fails on a likely path, or a required safeguard that can be bypassed; S3 Medium for wrong behavior on a limited path, or text that could lead a user or agent to a wrong action; and S4 Low for wording, cosmetic or redundancy only. Medium and above need evidence: a repro, a failing test or an exact code path. A finding without it is marked unproven and passed to the next rung to prove or reject. An unproven finding that is still open at the top rung is unresolved and blocks completion.
4. **Keeps scope tight.** A real issue outside the change under review is deferred and never fixed in this review. Something rejected that is still worth doing goes on a "could do later" list. Both are logged with a reason in your project's backlog when it has one. Each next rung gets the triaged list, including rejections and deferrals, and hunts only for what is not already reported or rejected.
5. **Repairs in one fix round after the top rung.** All accepted in-scope findings go to bounded Executor assignments with explicit file ownership. Code changes follow test-first rules: a failing test, then the smallest fix, then a passing run. The Orchestrator inspects every patch. The result is a new candidate with green required checks.
6. **Reruns.** Rerun the whole ladder on the new candidate. Lower rungs review the changed files plus a regression check. The top rungs (three by default, or all rungs when the ladder has three or fewer) review the full scope again. Rejections and deferrals carry forward unless there is new evidence.
7. **Stops when a full round finds nothing serious.** The review ends when a full round leaves no accepted S1, S2 or S3. Accepted S4 findings are fixed in the fix round, or in a short closing batch after the last round. The last round's top rung reviews the final candidate, so there is no separate extra final review.

## Per-rung mode

If you name per-rung mode (or ask for two clean passes per rung), Review Ladder uses the older flow instead: each rung repeats until it has two clean passes in a row before the review moves up, repairs happen between passes, and a separate final review follows the sweep. It is slower and costs more. Ask for it only when you want that stricter, rung-by-rung evidence. Its full rules are in the [docs page](../docs/review-ladder.md#per-rung-mode).

## What you get at the end

A report with a table of each round and rung (the model and effort requested and, where known, the effective ones), counts by severity for what was reported, accepted, rejected, deferred, unproven and fixed, each finding and how it was resolved, the commands and results of the checks that ran, the candidate each round reviewed, and any limits. A review is reported complete only when a full round leaves no accepted S1, S2 or S3, every accepted in-scope finding is fixed or explicitly deferred by you, anything out of scope is logged, required checks pass and any delivery you authorized is verified. Otherwise it is reported as partial or blocked, with the exact remaining requirement.

## How it relates to routing

- It follows the model and effort sequence you authorized, through the contracted rungs, whether or not the adaptive policy is on. Invoking it does not turn the policy on or change your Orchestrator.
- If the policy is on and a valid matching reservation exists before the review is dispatched, that review follows the normal adaptive eligibility rules. Otherwise it is a report-only review: it is recorded in the review report with the actual assignment, requested settings and result, and it adds nothing to your learned scores.
- A report-only review is marked for the dispatch guard, so a session where Optimax is on allows it. On Claude Code its brief has the line `optimax-run: unscored (review)`. On Codex its task name is `ox_unscored_review`, optionally with a `_label` suffix; a headless Codex reviewer puts the task name alone on its own line of its prompt (a `- ` or `* ` list item, or a `task name:` prefix, is fine), and a name inside a sentence is not recognised. The marker is not a controller run ID: a report-only review has no controller run ID or epoch, and it records no assessment.
- Reviewers get the context stack. Before each pass, Optimax builds a local Graphify graph of a frozen copy of the code (`graphify update <copy> --no-cluster`, no API key), and every reviewer brief carries one line: `optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off`. Reviewers use the graph for callers and seams, read exact lines only with LeanCTX, and never call agentmemory. The guard checks the brief, not each tool call: a marked review brief with an invalid line, or no line when review tools are listed, is denied whenever the review marker is present, whether or not Optimax is on for that session; a missing or unusable stack manifest permits omission without denial, but a present line must be valid and set `agentmemory=off` (only `OPTIMAX_GUARD=0` turns these checks off; `OPTIMAX_AUTOACTIVATE=0` does not turn the review checks off); a reviewer that is a separate session is checked on its first prompt, and agentmemory calls and LeanCTX map or signatures views are denied where the host lets the hook read the transcript. On Codex the brief is hidden from hooks, so the line is not checked at dispatch there. Codex does not fire `UserPromptSubmit` for a child's task (confirmed live on Codex CLI 0.173.0, December 2026, where a child fires only `PreToolUse`), so a Codex review child has no stack-line check, and only the tool-call denials apply to it: the agentmemory call and the LeanCTX compressed-view denials. The report records the line used for each pass.
- You can authorize extra rungs for one review, such as a stronger model at Max. They do not change the permanent ladders.

## Limits

- If a rung is unavailable or blocked, that rung is reported as incomplete. Review Ladder does not substitute a higher model or claim coverage it did not get, though other authorized work can continue.
- If your host does not report the effective model and effort, the review can still run with requested settings, and the report says the effective settings are unknown. A contract that explicitly demands verified effective coverage stays pending in that case.
- Hitting a time or cost limit gives a partial result, never a clean completion.
- Neither a high score nor a clean final round guarantees the code has no defects.
- It works only within your host's model, effort and delegation capabilities. Full review-ladder execution is a separate acceptance case that live testing has not completed. See [what has been tested](what-is-optimax.md#what-has-been-tested).

## If something goes wrong

- The command is not found: start a new session so the host registers the bundled skill, and check [install](install.md).
- A rung is blocked: read the report for the blocker, then see [troubleshooting](troubleshooting.md#optimax-says-it-is-blocked).
- Terms such as rung, candidate, round and unproven: [glossary](glossary.md).
