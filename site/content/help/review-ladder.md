---
title: Review Ladder
summary: Run a staged, independent review, repair and verification of a scope you define, climbing every rung of the Executor ladder.
order: 22
group: Using Optimax
keywords: [review ladder, review_run.py, fix-after-ladder, fix-per-rung, review modes, code review, review and repair, clean pass, audit, review-ladder, staged review, independent review]
---

Review Ladder is a bundled skill for an explicitly requested review. It repeatedly finds, independently checks and repairs defects in a scope you agree, using fresh reviewers at each rung of your host's Executor ladder, until a full run of the ladder finds no Critical, High or Medium issue (or, with `--fix-per-rung`, two clean passes at every rung) and a final review of the finished candidate is clean. It keeps your chosen Orchestrator and is independent of whether the adaptive Optimax policy is on.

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

## Choose a mode

Add a mode flag after the command, or leave it out for the default:

- `--fix-after-ladder` (default): every rung reviews first, each passing its findings up to the next rung as known issues. Once the top rung has reviewed, all confirmed findings are fixed in one batch and the whole ladder runs again, until a full run finds no Critical, High or Medium issue. This spends fewer fix rounds when many rungs would report the same issues.
- `--fix-per-rung`: each rung fixes its own findings and needs two clean passes in a row before the next rung starts.

```text
/optimax:review-ladder --fix-per-rung Review and repair src/payments, including its tests.
```

## What it does

1. **Establishes a contract.** It records the scope, requirement sources, the exact candidate being reviewed (commit plus working-tree changes), the full Executor ladder for your host, required checks, delivery obligations, capacity and any time or cost limit.
2. **Launches fresh read-only reviewers at each rung.** Reviewers work in parallel on partitions of the scope, report every actionable finding with its location and proof, and say what they did not check. They never edit files and never approve their own work.
3. **Triages independently.** The Orchestrator checks each finding against the source and evidence. It marks each as confirmed, dismissed with a reason, or unresolved, and gives it a stable ID. Each finding gets a severity on the S1 to S4 scale: S1 Critical for data loss, a security or safety breach, or a scope unusable with no workaround; S2 High for a contracted behavior that fails on a likely path, or a required safeguard that can be bypassed; S3 Medium for wrong behavior on a limited path, or text that could lead a user or agent to a wrong action; and S4 Low for wording, cosmetic or redundancy only.
4. **Repairs through Executors.** Confirmed defects go to bounded Executor assignments with explicit file ownership. Code changes follow test-first rules: a failing test, then the smallest fix, then a passing run. The Orchestrator inspects every patch.
5. **Finishes the ladder in the chosen mode.** In `--fix-after-ladder` mode (the default), step 4 waits until every rung has reviewed; then all confirmed findings are fixed together and the ladder runs again until a full run confirms no blocking finding. In `--fix-per-rung` mode, it needs two clean passes per rung. A pass is clean only if every partition finished, the whole scope was covered, and nothing blocks it. A blocking finding (a confirmed S1, S2 or S3) stops a pass from being clean until it is repaired. A pass whose only confirmed findings are S4 is clean. A pass containing an accepted fix for a blocking finding is not clean. An unresolved finding blocks at any severity. Confirmed S4 findings (wording, cosmetic or redundancy only) are fixed together in one batch after the last rung reaches two clean passes, or folded into a repair that already resets the same rung. After a blocking fix, the current rung repeats until it has two clean passes in a row, then the review moves up to the next rung.
6. **Ends with a final independent review.** After the sweep, the project's required checks run on the exact release candidate, and a fresh reviewer at the highest contracted rung reviews that candidate over the full scope. New findings send the review back through repair.

A later fix can invalidate earlier clean passes. Optimax reassesses the affected scope and restores its coverage on the changed code, rather than restarting everything, unless the change is broad enough to make most prior evidence unreliable.

## How progress is tracked

A helper script, `review_run.py`, keeps the review's evidence in a run directory outside your code: the candidate fingerprint, every reviewer's result, each finding's ID and decision, the fix batches and the required checks. Each reviewer ends its reply with one `<review-result>` block that lists its findings. On Claude Code a `PostToolUse` hook saves that block to the run automatically; on Codex or Pi the Orchestrator saves it by hand, and the report says the result was not hook-attested. Progress, such as whether a cycle or a rung is clean, is worked out from these saved results, not from the Orchestrator's own say-so. The script also refuses to dismiss a finding just because it is "only a nit" or "doc-only".

## What you get at the end

A report with a rung-by-rung coverage matrix, each finding and how it was resolved, the commands and results of the checks that ran, the candidate each pass reviewed, the clean-pass streak per rung, final review result and any limits. A review is reported complete only when all contracted rungs have two valid clean passes (`--fix-per-rung`) or a complete clean ladder run covers every rung (`--fix-after-ladder`), every confirmed finding, S4 included, is closed or explicitly deferred by you, required checks pass, the final review is clean and any delivery you authorized is verified. Otherwise it is reported as partial or blocked, with the exact remaining requirement.

## How it relates to routing

- It follows the model and effort sequence you authorized, through the contracted rungs, whether or not the adaptive policy is on. Invoking it does not turn the policy on or change your Orchestrator.
- If the policy is on and a valid matching reservation exists before the review is dispatched, that review follows the normal adaptive eligibility rules. Otherwise it is a report-only review: it is recorded in the review report with the actual assignment, requested settings and result, and it adds nothing to your learned scores.
- A report-only review is marked for the dispatch guard, so a session where Optimax is on allows it. On Claude Code its brief has the line `optimax-run: unscored (review)`. On Codex its task name is `ox_unscored_review`, optionally with a `_label` suffix; a headless Codex reviewer puts the task name alone on its own line of its prompt (a `- ` or `* ` list item, or a `task name:` prefix, is fine), and a name inside a sentence is not recognised. The marker is not a controller run ID: a report-only review has no controller run ID or epoch, and it records no assessment.
- Reviewers get the context stack. Before each pass, Optimax builds a local Graphify graph of a frozen copy of the code (`graphify update <copy> --no-cluster`, no API key), and every reviewer brief carries one line: `optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off`. Reviewers use the graph for callers and seams, read exact lines only with LeanCTX, and never call agentmemory. The guard checks the brief, not each tool call: a review brief without a valid line is denied whenever the review marker is present, whether or not Optimax is on for that session (only `OPTIMAX_GUARD=0` turns these checks off; `OPTIMAX_AUTOACTIVATE=0` does not turn the review checks off), a reviewer that is a separate session is checked on its first prompt, and agentmemory calls and LeanCTX map or signatures views are denied where the host lets the hook read the transcript. On Codex the brief is hidden from hooks, so the line is not checked at dispatch there. Codex does not fire `UserPromptSubmit` for a child's task (confirmed live on Codex CLI 0.173.0, December 2026, where a child fires only `PreToolUse`), so a Codex review child has no stack-line check, and only the tool-call denials apply to it: the agentmemory call and the LeanCTX compressed-view denials. The report records the line used for each pass.
- You can authorize extra rungs for one review, such as a stronger model at Max. They do not change the permanent ladders.

## Limits

- If a rung is unavailable or blocked, that rung is reported as incomplete. Review Ladder does not substitute a higher model or claim coverage it did not get, though other authorized work can continue.
- If your host does not report the effective model and effort, the review can still run with requested settings, and the report says the effective settings are unknown. A contract that explicitly demands verified effective coverage stays pending in that case.
- Hitting a time or cost limit gives a partial result, never a clean completion.
- Neither a high score nor two clean passes guarantees the code has no defects.
- It works only within your host's model, effort and delegation capabilities. Full review-ladder execution is a separate acceptance case that live testing has not completed. See [what has been tested](what-is-optimax.md#what-has-been-tested).

## If something goes wrong

- The command is not found: start a new session so the host registers the bundled skill, and check [install](install.md).
- A rung is blocked: read the report for the blocker, then see [troubleshooting](troubleshooting.md#optimax-says-it-is-blocked).
- Terms such as rung, candidate and clean pass: [glossary](glossary.md).
