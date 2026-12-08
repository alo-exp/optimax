---
name: review-ladder
description: Run an explicitly requested review-and-repair sweep through every rung of the current host's Optimax Executor Ladder, with two complete clean passes per rung, where a blocking finding (a confirmed S1, S2 or S3) stops a pass from being clean, and independent final candidate review.
---

# Review Ladder

Run a fixed review sweep that repeatedly finds, independently verifies, and repairs defects in an agreed scope. Keep the user's chosen Orchestrator. The Orchestrator owns scope, triage, acceptance, evidence, and delivery; reviewers supply evidence and never approve their own work.

This workflow complements Optimax's performance policy; it does not replace that policy or use its five-score adaptive selection to choose review rungs. Follow governing host, project, model, effort, authorization, and test rules. Do not enable Optimax, change permanent ladders, or change session/global settings merely to run a review.

Run this sweep when the user explicitly requests it. Codex invocation is `$review-ladder`; the Claude plugin invocation is `/optimax:review-ladder`, subject to host registration. A bare slash alias is host-dependent. Discovery alone does not authorize this extended workflow or expand an ordinary review request.

This file is the core. The full procedure is in `references/sweep/`; read each topic when its step comes up ([Read when](#read-when)).

## Essentials

- **Rungs.** The ladder is the current host's full Optimax Executor Ladder, lowest rung to ceiling, plus any extra rungs the user authorized for this review only. Resolve exact models and efforts from the installed policy, never from a copied list.
- **Passes.** Each pass is fresh, read-only and covers the whole contracted scope. A rung advances after two consecutive complete clean passes.
- **Blocking.** A confirmed S1, S2 or S3 finding blocks a clean pass and resets the rung to 0/2; repair it, verify it, and repeat the rung. Confirmed S4 findings never reset a streak; they are fixed together as one S4 batch after the last rung reaches 2/2.
- **Reviewers.** Report-only, with one marker: `optimax-run: unscored (review)` on Claude Code (role agent `optimax:optimax-reviewer`, or `optimax:optimax-reviewer-haiku` for Haiku, with `model` and `effort` on the call), or task name `ox_unscored_review` on Codex. Every brief also carries the `optimax-stack:` line for a Graphify graph built on a frozen copy of the candidate.
- **Ownership.** The Orchestrator triages, repairs through bounded Executors, and records evidence; reviewers never approve their own work.
- **Finish.** Run the full required checks on the exact final candidate, then get a fresh independent review at the highest contracted rung. Every confirmed finding is closed or deferred by the user.

## Read when

| Read | When |
| --- | --- |
| [sweep/contract.md](references/sweep/contract.md) | Before launching: scope, candidate, rungs and checks |
| [sweep/partition.md](references/sweep/partition.md) | Splitting a pass and writing reviewer briefs |
| [sweep/reviewer-briefs.md](references/sweep/reviewer-briefs.md) | Markers and the `optimax-stack:` line |
| [sweep/launch-rules.md](references/sweep/launch-rules.md) | Carrying finding IDs, freezing the candidate, launch mechanics |
| [sweep/triage.md](references/sweep/triage.md) | Rating, repairing and qualifying findings |
| [sweep/progression.md](references/sweep/progression.md) | Clean streaks, S4 batches and revisits |
| [sweep/delivery.md](references/sweep/delivery.md) | Final candidate review, delivery and the report |
| [report-template.md](references/report-template.md) | Writing the final report |
