---
name: review-ladder
description: Run an explicitly requested review-and-repair sweep through every rung of the current host's Optimax Executor Ladder. It by default fixes after the whole ladder has reviewed, then reruns the ladder; `--fix-per-rung` fixes at each rung and needs two clean passes per rung. A blocking finding (a confirmed S1, S2 or S3) stops a pass from being clean.
---

# Review Ladder

Run a fixed review sweep that repeatedly finds, independently verifies, and repairs defects in an agreed scope. Keep the user's chosen Orchestrator. The Orchestrator owns scope, triage, acceptance, evidence, and delivery; reviewers supply evidence and never approve their own work.

This workflow complements Optimax's performance policy; it does not replace that policy or use its five-score adaptive selection to choose review rungs. Follow governing host, project, model, effort, authorization, and test rules. Do not enable Optimax, change permanent ladders, or change session/global settings merely to run a review.

Run this sweep when the user explicitly requests it. Codex invocation is `$review-ladder`; the Claude plugin invocation is `/optimax:review-ladder`, subject to host registration. A bare slash alias is host-dependent. Discovery alone does not authorize this extended workflow or expand an ordinary review request.

This file is the core. The full procedure is in `references/sweep/`; read each topic when its step comes up ([Read when](#read-when)).

## Essentials

- **Mode.** `--fix-after-ladder` (default): each rung reviews once and passes its findings up as known issues; one fix batch after the ceiling, then the ladder reruns until a full run confirms no S1-S3. `--fix-per-rung`: a confirmed S1-S3 resets the rung to 0/2; fix, repeat the rung, advance after two consecutive clean passes; S4 batch after the last rung. Read [sweep/modes.md](references/sweep/modes.md) before launching.
- **Rungs.** The host's full Optimax Executor Ladder, lowest rung to ceiling, plus extra rungs the user authorized for this review only, resolved from the installed policy. Each pass is fresh, read-only and covers the whole scope.
- **Reviewers.** Report-only, with one marker: `optimax-run: unscored (review)` on Claude Code (role agent `optimax:optimax-reviewer`, or `optimax:optimax-reviewer-haiku` for Haiku, with `model` and `effort` on the call), or task name `ox_unscored_review` on Codex. Every brief also carries the `optimax-stack:` line for a Graphify graph built on a frozen copy of the candidate.
- **Ownership.** The Orchestrator triages, repairs through bounded Executors, and records evidence; reviewers never approve their own work.
- **Finish.** Full required checks on the exact final candidate, then an independent final review at the highest contracted rung. Every confirmed finding is closed or deferred by the user.

## Read when

| Read | When |
| --- | --- |
| [sweep/contract.md](references/sweep/contract.md) | Before launching: scope, candidate, rungs and checks |
| [sweep/modes.md](references/sweep/modes.md) | Before launching: mode and cycle |
| [sweep/partition.md](references/sweep/partition.md) | Splitting a pass and writing reviewer briefs |
| [sweep/reviewer-briefs.md](references/sweep/reviewer-briefs.md) | Markers and the `optimax-stack:` line |
| [sweep/launch-rules.md](references/sweep/launch-rules.md) | Carrying finding IDs, freezing the candidate, launch mechanics |
| [sweep/run-tools.md](references/sweep/run-tools.md) | Run dir, briefs, captures, status |
| [sweep/triage.md](references/sweep/triage.md) | Rating, repairing and qualifying findings |
| [sweep/progression.md](references/sweep/progression.md) | `--fix-per-rung`: clean streaks, S4 batches and revisits |
| [sweep/delivery.md](references/sweep/delivery.md) | Final candidate review, delivery and the report |
| [report-template.md](references/report-template.md) | Writing the final report |
