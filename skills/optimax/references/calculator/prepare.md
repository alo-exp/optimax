# Preparing a run

`adopt-policy` takes no request file and records adoption of `optimal-ultra-ladder-v6` when needed. The first successful `prepare` also adopts atomically. Status and idempotent adoption do not fabricate a launch. Adoption proceeds in order through v2, v3, v4 and v5 to v6. V5 keeps the Codex Executor and Advisor lineage, epochs and windows. Each retired Claude track starts a fresh epoch on the next prepare for its platform, role and tier, with reason `policy_migrated`, at the mapped v5 rung. Executor v4 rung 5 (Opus High) maps to rung 6 (Opus XHigh). Advisor v4 rung 1 (Opus High) maps to rung 2 (Opus XHigh), and rung 3 (Opus Max) maps to rung 3 (Fable High). Other mapped rungs keep their index. An unavailable mapped rung moves up under the normal capability rule, still as `policy_migrated`. The migration is never a performance promotion, and its window starts empty. A v4 Claude run assessed after adoption is excluded with `policy_changed`; a v4 Codex run stays eligible. A `design` track starts with reason `initial` unless a `business_doc` track migrated into it under v6, in which case it starts with `policy_migrated`. Under v6 every track except the `business_doc` tracks is kept, and each `business_doc` track moves to `design` on the next prepare for its platform, as described in [the policy](../policy/versions.md#policy-versions-and-adoption). A `business_doc` run assessed after adoption is excluded with `policy_changed`. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption (`invalid policy adoption`), so upgrade every machine and thread that shares a synced ledger together before adoption. Policy adoption and CSV schema upgrade are distinct; see [the policy](../policy.md).

An example preparation request for a low-complexity Codex Executor is:

```json
{
  "platform": "codex",
  "role": "executor",
  "tier": "low",
  "models": {"terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol"},
  "available_steps": [0, 1, 2, 3, 4, 5, 6],
  "mode": "direct"
}
```

The Advisor has one performance track per platform and no complexity tier. Omit `tier` (or supply `null`) and specify the consultation's `advice_level`, for example:

```json
{
  "platform": "codex",
  "role": "advisor",
  "advice_level": "medium",
  "purpose": "planning",
  "complexity": "low",
  "models": {"sol": "gpt-6.2-sol", "astra": "gpt-6-astra"},
  "available_steps": [0, 1, 2],
  "mode": "direct"
}
```

A non-null Advisor tier is invalid. `advice_level` accepts `medium`, `high`, or `super_high` and defaults to `medium` when omitted for Advisor preparation. Their context floors are rungs 0/1/2: under v5, Claude Opus Medium, Fable Medium and Opus XHigh, and Codex Sol XHigh, Sol Max and Astra Max. Each preparation binds its level/floor to the run. Raising context enforces its floor; lowering context alone retains the current selected rung. Executor requests require their actual routing tier, with no new Super High Executor tier.

For Advisor preparation only, pass `purpose` (`planning`, `design`, or `execution`), task/consultation `complexity`, and optional boolean `needed` when known so the shared consultation gate validates the request. Executor preparation rejects `purpose`, `complexity` and `needed` with `consultation context is Advisor-only`; an Executor request carries its routing `tier` instead. Supplying a non-null complexity or `needed: true` requires a purpose; `needed` must always be an actual boolean, even when purpose is omitted. Low planning/design uses Medium advice; Low execution is blocked; other execution requires `needed: true`. An explicit advice level cannot lower the floor derived from context. The manual path with only `advice_level` and no task context remains valid for a trusted host that already established consultation need; the engine cannot infer or verify that need from advice level alone.

These IDs are dated examples, not capability discovery. Use the exact models and supported rung list actually verified for the host. For Claude use the corresponding `haiku`, `sonnet`, `opus` and `fable` model map. Mode is `direct`, `codex-ultra`, or `claude-ultracode`; it is attribution and never activates a host feature. Keep native feature activation, stage execution owner, and dispatch route as three separate facts; a direct fallback does not establish native integration. A preparation returns a flat reservation containing the stable `run_id`, `epoch`, `platform`, `role`, `family`, exact `model_id`, `effort`, and `mode`. Pass that reservation to the native dispatch adapter; the engine does not return tool-call arguments. Prepare once for each adaptive controllable run before dispatch; use the limited fixed-review path below when the controller cannot represent a user-directed review rung. Opaque native workers are unscored and outside this preparation contract. Never treat a reservation as proof that execution happened.

Before `prepare`, read `status` and reuse each track's recorded `model_id` ([platform ids](../platforms/codex-models.md#codex)). The request takes an optional boolean `allow_model_revert` (default `false`; any other type is rejected). The controller refuses a request with `model revert refused` and writes nothing when, for a model family it names, the id differs from the one the track runs for that family and equals an id that the same track held at any earlier point, including one that a launch replaced in the same epoch. A changed id for a family the track is not running does not start a new epoch. A first change of the track's own family to a new id starts a fresh epoch (`model_version_changed`). A track that a policy migration retired starts a fresh track at its next `prepare` (`policy_migrated`); the v4 to v5 adoption retired every Claude Executor and Advisor track. The revert check needs a live track, so it does not apply to that first `prepare`, and a flip back to an id the retired track held is not refused there. Set `allow_model_revert` to `true` only when the host really rolled that track back.

A Fable 5.2 Executor rung follows the native advisor pairing rule in [the policy](../policy/design-tier.md#design-tier-and-fable-rungs). Claude Code's native advisor runs on the Claude API advisor tool, where a Fable 5.2 executor needs `claude-fable-5-2` or `claude-mythos-5-2` as its advisor, or the request returns HTTP 400. Claude Code does not attach a lower-ranked advisor and resends a refused pairing without one, so a Fable rung under an Opus `advisorModel` runs without advisor calls instead of failing. Only a caller that uses the API advisor tool directly must leave an unpaired Fable rung out of `available_steps`, so the capability rule moves up, never down.
