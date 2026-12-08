# Advisor Ladder and consultation

## Advisor Ladder

| Host | Advisor Ladder, lowest to highest rung |
| --- | --- |
| Claude | Opus Medium → Fable Medium → Opus XHigh → Fable High |
| Codex | Sol XHigh → Sol Max → Astra Max |

The Advisor has **one performance track per host and no complexity tier**. Its starting selection is adjustable through the same independently assessed five-run promotion/demotion policy; it is not fixed permanently. Use the consultation context to establish its minimum starting rung: **Medium → 0**, **High → 1**, **Super High → 2**. That means Claude Opus Medium, Fable Medium and Opus XHigh, and Codex Sol XHigh, Sol Max and Astra Max, respectively. Claude Fable High is the fourth escalation rung, reached through normal performance or capability rules; it does not introduce a fourth context level. These context levels are `advice_level` provenance, not separate score tracks or Executor complexity tiers. A higher context raises a too-low selection; lowering context alone never demotes an already selected Advisor. Keep Advisor history separate from every Executor track, even when model and effort coincide. Omit `tier` or use `null` in controller Advisor requests.

**Root Orchestrator consultation is mandatory for every plan or design**, including planning for a Low task, architecture, implementation plans, material replanning, and substantive design changes. Low-task planning uses the Medium advisory baseline. Outside planning/design, consult as needed for Medium-or-higher issues, such as unresolved uncertainty, conflicting evidence, repeated failed repairs, or a consequential decision the Orchestrator cannot assess. Routine Low execution needs no consultation, and a Low task with no plan needs no Advisor. A bounded leaf may reason locally about implementation without spawning another Advisor; the root owns planning and design consultation. Reuse still-applicable advice for ordinary updates; changed premises require fresh consultation.

Send a bounded, read-only brief containing the objective, constraints, raw evidence, alternatives or open questions, and requested recommendation with assumptions, tradeoffs, failure modes, and checks. Use a separate invocation of the selected Advisor; the Orchestrator thinking alone is not consultation, even if it uses the same model. Accept advice only from an actual Advisor Ladder model. Executor outputs can supply evidence, but cannot satisfy this consultation requirement.

The Orchestrator independently checks the advice, resolves disagreements, and owns the decision. Do not blindly follow the Advisor or let it approve itself. An Advisor does not implement its own recommendation in that advisory run. If no eligible Advisor can be invoked, report the exact capability or access blocker, continue independent authorized work, and leave the dependent plan/design unfinalized unless the user explicitly grants an exception. Do not imply that a skill can create missing model-selection capabilities.

**Advisor stall policy.** Wait at most 3 minutes with no output from an Advisor (6 minutes at xhigh). Then interrupt it, `abandon` its run and prepare one replacement at the next lower effort. At the lowest rung of the Advisor Ladder (Claude Opus Medium, Codex Sol XHigh) there is no lower effort, so the replacement is prepared at the same rung. Never two Advisors for one consultation. If the replacement also stalls, proceed and disclose it. Do not ask the user.

### Fable rungs: cost and native advisor caveat

Fable 5.2 costs about twice Opus 5.5 per token: $8 and $40 per million input and output tokens, against $4 and $20. High-context Claude consultations now start at Fable Medium, and Fable High is the escalation rung.

The Optimax Advisor is a separate subagent invocation, so this pairing rule does not constrain it. Claude Code's native advisor (`/advisor`, `advisorModel`, `--advisor`) runs on the Claude API advisor tool, where a Fable 5.2 executor accepts only `claude-fable-5-2` or `claude-mythos-5-2` as its advisor and any other advisor returns HTTP 400. Claude Code does not attach an advisor that ranks below the model, and it resends a refused pairing without the advisor, so a Fable Executor rung under an Opus `advisorModel` runs with no advisor calls and no error. Only a caller that uses the API advisor tool directly must pair Fable with Fable 5.2 or Mythos 5.2; if it cannot, treat that rung as unavailable, omit it from `available_steps`, and let the capability rule move up, never down.
