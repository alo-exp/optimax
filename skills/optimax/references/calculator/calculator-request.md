# Using the read-only calculator

## Read-only calculator

`scripts/ladder.py` remains a pure recommendation helper with no dependencies, network calls, launches, settings changes, or persistent writes. The controller builds its attributed input from the ledger. For an isolated policy calculation, supply an existing JSON request and run:

```sh
python3 -I -B /path/to/optimax/scripts/ladder.py /path/to/request.json
```

The helper does not ingest either CSV schema directly. A standalone caller must build its request only from independently reviewed attributed records. A field saying `verified: true` is the caller's assertion, not verification performed by this script.

### Calculator request

This empty-history example selects the starting Codex Executor rung for a low-complexity assignment:

```json
{
  "policy_version": "optimal-ultra-ladder-v6",
  "track": {
    "platform": "codex",
    "role": "executor",
    "tier": "low",
    "step": 0,
    "model_id": "gpt-6.1-terra",
    "epoch": "session-42-executor-low-1"
  },
  "available_steps": [0, 1, 2, 3, 4, 5, 6],
  "assessments": []
}
```

- `policy_version`: top-level ladder registry selector. Use `optimal-ultra-ladder-v6` for current decisions; frozen v1 through v5 remain available for historical validation. It defaults to current v6 when omitted. Never mix assessments from different role-policy lineages into one standalone request.
- `platform`: `claude` or `codex`.
- `role`: `executor` or `advisor`.
- `tier`: Executor uses its actual `low`, `medium`, `high`, or `design` tier. `business_doc` is valid only under v1 through v5, and v6 rejects it. `design` exists under v5 and v6 only. Advisor uses JSON `null`; it has one unpartitioned track per platform. The pure calculator requires the `tier` field, unlike the controller which permits omission for Advisor preparation.
- `step`: the actual recorded zero-based rung from the applicable SKILL.md ladder, not a pre-raised selection. An Executor step must meet its tier floor. For a v3 to v6 Advisor, the actual step may be below a newly raised consultation floor: the calculator selects the lowest supported rung at or above that floor, returns `context_floor_raised`, and requires a reset. If the current rung is unavailable at or above the floor, it selects the next supported higher rung as `capability_fallback`. It raises an error if no supported rung meets the floor, or if an unavailable current rung has no supported higher rung; it does not substitute downward.
- `model_id`: exact, independently established runtime model identifier.
- `epoch`: attributable identifier for this visit to the rung with this exact version.
- `available_steps`: nonempty list of unique, supported rung indices. Discover support before calling; this script does not discover it.
- `assessments`: attributed records in original assessment append order, used to break equal-timestamp ties.

Every attributed assessment contains all six track fields above, plus:

```json
{
  "run_id": "executor-run-42",
  "timestamp": "2026-11-07T05:00:00Z",
  "platform": "codex",
  "role": "executor",
  "tier": "low",
  "step": 0,
  "model_id": "gpt-6.1-terra",
  "epoch": "session-42-executor-low-1",
  "score": 5,
  "verified": true
}
```

For an Advisor calculator request, set `role: "advisor"`, `tier: null`, and its own Advisor rung/model/epoch in both the current track and attributed assessments. Supply supported Advisor availability indices discovered on the host (Claude can include `[0, 1, 2, 3]`; Codex can include `[0, 1, 2]`) and top-level `advice_level: "medium"`, `"high"`, or `"super_high"` to enforce the consultation floor (default Medium). Supply that advice level explicitly for a non-Medium consultation floor. Keep advice level as consultation provenance rather than a score partition. Never reuse an Executor epoch or split the Advisor's shared window by advice level.

`step` denotes the actual effective model/effort rung, not merely the requested setting. Verify actual effort against the ladder when attributing a row. A requested Max run that actually used High is not a Max assessment. Unknown effective effort or version makes the record ineligible. The helper trusts the caller's attribution and does not derive a model family from opaque provider deployment identifiers.

Timestamps must be timezone-aware ISO 8601, in one timestamp grammar that the calculator (`ladder.py`) and the controller's ledger share, on Python 3.9 to 3.15 alike: a date, `T` or a space, `hh:mm` with optional `:ss` and a fraction of 1 to 9 digits after a dot or comma, then `Z` or an offset `+hh`, `+hhmm` or `+hh:mm` (hours up to 23, minutes up to 59). It is deliberately narrower than Python 3.11's `fromisoformat`; anything else, and a time that cannot be expressed in UTC, is refused. Scores must be integers 0–5; booleans are rejected as scores. `verified` must be a boolean. Missing attribution fields and unverified records are excluded from windows. Malformed present values, duplicate run IDs, invalid track/rung combinations, and invalid availability lists are errors; fix the input rather than deleting inconvenient scores. Conflicting records cannot be silently deduplicated.

## Result and follow-through

The result includes `selected_step`, `selected_family`, `selected_effort`, `reason`, `eligible_count`, `excluded_count`, `window_run_ids`, `average`, and `reset_required`. Average is `null` until five eligible results exist. Eligible count includes all matching current-epoch records, while the window contains at most the newest five.

Reasons distinguish insufficient evidence, stable performance, performance-driven movement, a reached floor or ceiling, and capability fallback. The controller also records migration reasons: `policy_migrated` for the fresh epoch of a retired track, never a promotion (under v5 a Claude track, under v6 a `business_doc` track moving to `design`), `initial` for a tier with no retired track, and `policy_changed` for a v4 Claude run or a `business_doc` run assessed after adoption, which is excluded. A recommendation names a logical family/effort pair; resolve the exact available model version separately before launching. If `reset_required` is true, establish a fresh durable epoch **before** launching the selected rung; the persistent controller performs this when used normally. A later version change also requires a fresh epoch even if the numerical rung stays the same. The pure calculator never creates an epoch or changes state.

Invalid input produces a compact error on stderr and a nonzero exit. No available rung at or above a required upward fallback is a blocker. Do not turn a calculator error into a guessed launch.

Run the observable-behavior tests with:

```sh
python3 -B -m unittest discover -s tests -v
```
