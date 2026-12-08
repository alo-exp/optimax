# Decision helpers for a session

## Session decision helpers

The pure [scripts/session_policy.py](../../scripts/session_policy.py) module supplies decision helpers without invoking helpers or changing settings:

```sh
cd skills/optimax
python3 -I -B - <<'EOF'
import sys
sys.path.insert(0, ".")
from scripts.session_policy import advisor_context, execution_contract, orchestrator_recommendation

print(orchestrator_recommendation("codex", "low"))
print(advisor_context("codex", "low", "planning"))
print(advisor_context("codex", "medium", "execution", needed=True))
print(execution_contract(enabled=True))
EOF
```

Run the block from the repository root; it changes into the skill root first. `orchestrator_recommendation(platform, complexity=None, native_context=None)` returns a recommendation and `applied: False`; a missing level includes its conservative Medium assumption. The optional native context uses the CLI facts above; active or unknown state preserves the supplied pair and nests the ordinary baseline. Omitting it retains the existing behavior and does not detect native state. The host must discover and supply the facts: use `active: null` for an inconclusive probe when the current pair is known. If that pair is unknown, disclose that a safe switch cannot be recommended and preserve settings; do not invent facts or treat an omitted context as inactive. `Engine.set_enabled` also accepts this optional context. The host displays it on **every explicit enabling invocation**, including idempotent `on`, and compares it with the selected Orchestrator. If already satisfied, state that; never apply settings automatically. Low maps to Claude Haiku XHigh or Codex Terra Medium; every other level maps to Claude Sonnet High or Codex Terra High.

`advisor_context(platform, complexity, purpose, needed=False)` accepts `planning`, `design`, or `execution`. Planning/design always return mandatory consultation, including Low with Medium advice baseline. Low execution disallows consultation even when `needed=True`; execution at Medium or above consults only when needed. Results include `required`, `allowed`, `consult`, `advice_level`, `starting_step`, `family`, and `effort`. Complexity here describes task/consultation context (`low`, `medium`, `high`, `super_high`, or `None`), not a score tier. `super_high` creates no Executor tier. `needed` must be a boolean; invalid inputs fail validation. These helpers make no runtime authentication or model-availability claim.

`session_policy.executor_tier(complexity, work_kind="general")` returns the Executor tier. `work_kind` is `general` (complexity decides, and a missing complexity counts as medium), `visual_design` (always `design`) or `business_doc` (always `design` under v6). Any other value raises `ValueError`. A `work_breakdown.readiness` item may carry an optional `work_kind` with the same values, validated and defaulting to `general`. See [the policy](../policy/design-tier.md#design-tier-and-fable-rungs).
