"""Recommend a supported logical model/effort rung without changing files.

API: recommend(request: dict) -> dict. CLI:
    python3 -I -B scripts/ladder.py REQUEST.json

Request schema:
    {"track": {"platform": "claude"|"codex", "role": "executor"|"advisor",
               "tier": "low"|"medium"|"high"|"business_doc"|"design"|null, "step": int,
               "model_id": nonempty str, "epoch": nonempty str},
     "available_steps": [unique supported integer indices for this ladder],
     "assessments": [{all track fields, "run_id": nonempty str,
                      "timestamp": timezone-aware ISO8601 str,
                      "score": integer 0..5, "verified": bool}]}

Executor tracks require a tier; advisor tracks require tier=null and have one
ladder per platform with no complexity tiers. Business-document and design tiers
are executor-only. The design tier (visual design work and, from v6, final
business-document generation) exists only from v5: v1-v4 reject it with
ValueError. The business_doc tier exists only in v1-v5: v6 merged it into design
and rejects it with ValueError. Indices are zero-based. Executor steps must meet
the tier floor. For v3-v7 Advisors, supply the actual recorded step even below a newly raised
consultation floor; the lowest supported rung at or above the floor is selected
with context_floor_raised and reset_required. Both track.step and assessment.step describe
the independently established effective model/effort rung, rather than only a
requested rung. The caller supplies verified exact model IDs; this helper does
not verify provider identity or resolve aliases. Logical families below contain
no fixed versions. Optional request.policy_version selects a frozen v1-v6
registry for historical replay; the default is optimal-ultra-ladder-v7. Unknown
policy versions are rejected.

Registry. v1-v6 are frozen for replay. v5 keeps the Codex ladders and
replaces only the two Claude ladders, adding the logical family fable (current
target Claude Fable 5.2; no version is fixed here). Claude Executor: haiku high,
haiku xhigh, haiku max, sonnet high, opus medium, fable medium, opus xhigh, fable
high. Claude Advisor: opus medium, fable medium, opus xhigh, fable high. The
design tier starts at index 4 on both platforms (Claude Opus Medium, Codex Sol
High), so its ladder is the suffix of the Executor ladder from that floor and its
performance track is separate from every other tier. V4_TO_V5_STEPS maps a
retired v4 Claude step to its v5 step, never lower in quality.

v6 (historical) keeps all four ladders identical to v5 and merges the business_doc
Executor tier into design: the floors are claude low 0, medium 2, high 3, design 4
and codex low 0, medium 1, high 2, design 4, so final PDF, Word and deck generation
runs on design (Claude Opus Medium, Codex Sol High). The v5 floors, which still
define business_doc, stay frozen for replay. Lineages are unchanged from v5, so
only business_doc tracks are retired at adoption. Contextual Advisor requests
(CONTEXTUAL_ADVISOR_POLICIES: v3, v4, v5, v6, v7) accept advice_level
medium/high/super_high (default medium), constraining the minimum supported rung
to 0/1/2 without creating separate performance tracks.

Every supplied assessment field is validated, including excluded records.
Missing fields, unverified records, and other exact tracks are excluded.
Duplicate supplied run IDs are rejected globally. Sort by UTC timestamp, with
input order breaking ties. The newest five eligible records determine movement:
average <=4.5 moves up; five perfect scores move down; otherwise stay. Fewer
than five never cause performance movement. Skip unsupported rungs. A currently
unavailable rung requires the next supported higher rung regardless of scores;
raise ValueError if none exists.

Output keys: selected_step, selected_family, selected_effort, reason,
eligible_count (all matching verified records, before newest-five selection),
excluded_count (all other records), window_run_ids (chronological newest up to
five), average (null until five eligible records), reset_required.
Reasons: insufficient_evidence, low_performance, perfect_performance,
performance_stable, floor_reached, ceiling_reached, capability_fallback,
context_floor_raised.
Movement sets reset_required=true. The caller creates and persists the fresh
epoch; this helper never creates an epoch or writes files. Invalid inputs raise
ValueError. CLI failures exit nonzero with one compact stderr error line.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

try:
    from .run_identity import model_key as _model_key
except ImportError:
    try:
        from run_identity import model_key as _model_key
    except ImportError:
        def _model_key(model_id):
            """Ignore spelling differences, but preserve explicit snapshot dates."""
            return model_id.strip().casefold().rsplit("/", 1)[-1].strip()


LEGACY_POLICY_VERSION = "optimal-ultra-ladder-v1"
SECOND_POLICY_VERSION = "optimal-ultra-ladder-v2"
THIRD_POLICY_VERSION = "optimal-ultra-ladder-v3"
FOURTH_POLICY_VERSION = "optimal-ultra-ladder-v4"
FIFTH_POLICY_VERSION = "optimal-ultra-ladder-v5"
SIXTH_POLICY_VERSION = "optimal-ultra-ladder-v6"
POLICY_VERSION = "optimal-ultra-ladder-v7"
NEXT_POLICY = {
    LEGACY_POLICY_VERSION: SECOND_POLICY_VERSION,
    SECOND_POLICY_VERSION: THIRD_POLICY_VERSION,
    THIRD_POLICY_VERSION: FOURTH_POLICY_VERSION,
    FOURTH_POLICY_VERSION: FIFTH_POLICY_VERSION,
    FIFTH_POLICY_VERSION: SIXTH_POLICY_VERSION,
    SIXTH_POLICY_VERSION: POLICY_VERSION,
}
CONTEXTUAL_ADVISOR_POLICIES = frozenset({THIRD_POLICY_VERSION, FOURTH_POLICY_VERSION,
                                         FIFTH_POLICY_VERSION, SIXTH_POLICY_VERSION, POLICY_VERSION})
ADVICE_FLOORS = {"medium": 0, "high": 1, "super_high": 2}
_LEGACY_LADDERS = {
    ("claude", "executor"): (
        ("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
        ("sonnet", "xhigh"), ("opus", "low"), ("opus", "medium"),
    ),
    ("codex", "executor"): (
        ("luna", "max"), ("sol", "high"), ("sol", "xhigh"), ("sol", "max"),
    ),
    ("claude", "advisor"): (("opus", "medium"), ("opus", "high")),
    ("codex", "advisor"): (("sol", "xhigh"), ("sol", "max")),
}
_TRACK_FIELDS = ("platform", "role", "tier", "step", "model_id", "epoch")
_ASSESSMENT_FIELDS = (*_TRACK_FIELDS, "run_id", "timestamp", "score", "verified")
_LEGACY_FLOORS = {
    "claude": {"low": 0, "medium": 1, "high": 2, "business_doc": 3},
    "codex": {"low": 0, "medium": 1, "high": 2, "business_doc": 2},
}


_V2_LADDERS = {
    ("claude", "executor"): (
        ("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"),
        ("sonnet", "high"), ("opus", "medium"), ("opus", "high"),
    ),
    ("codex", "executor"): (
        ("terra", "low"), ("terra", "medium"), ("terra", "high"),
        ("sol", "medium"), ("sol", "high"), ("sol", "xhigh"), ("sol", "max"),
    ),
    ("claude", "advisor"): _LEGACY_LADDERS[("claude", "advisor")],
    ("codex", "advisor"): _LEGACY_LADDERS[("codex", "advisor")],
}
_V2_FLOORS = {
    "claude": {"low": 0, "medium": 2, "high": 3, "business_doc": 4},
    "codex": {"low": 0, "medium": 1, "high": 2, "business_doc": 5},
}


_V3_LADDERS = dict(_V2_LADDERS)
_V3_LADDERS.update({
    ("claude", "advisor"): (("opus", "medium"), ("opus", "high"), ("opus", "xhigh")),
    ("codex", "advisor"): (("sol", "xhigh"), ("sol", "max"), ("astra", "max")),
})
_V4_LADDERS = dict(_V3_LADDERS)
_V4_LADDERS[("claude", "advisor")] = (*_V3_LADDERS[("claude", "advisor")], ("opus", "max"))

# v5 replaces only the Claude ladders; the Codex ladders are the frozen v4 objects.
# v6 reuses all four v5 ladders unchanged.
_LADDERS = dict(_V4_LADDERS)
_LADDERS[("claude", "executor")] = (
    ("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
    ("opus", "medium"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high"),
)
_LADDERS[("claude", "advisor")] = (
    ("opus", "medium"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high"),
)
# The design tier exists only from v5; v1-v4 floor tables deliberately lack it.
_V5_FLOORS = {platform: dict(tiers, design=4) for platform, tiers in _V2_FLOORS.items()}
# v6 merges business_doc into design: its floor table has no business_doc tier.
_FLOORS = {platform: {tier: floor for tier, floor in tiers.items() if tier != "business_doc"}
           for platform, tiers in _V5_FLOORS.items()}
_V6_LADDERS, _V6_FLOORS = _LADDERS, _FLOORS
_LADDERS = {
    ("claude", "executor"): _V6_LADDERS[("claude", "executor")][:5] + (("opus", "high"),) + _V6_LADDERS[("claude", "executor")][5:],
    ("codex", "executor"): _V6_LADDERS[("codex", "executor")][:5] + (("sol", "max"),),
    ("claude", "advisor"): (("opus", "high"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")),
    ("codex", "advisor"): (("sol", "high"), ("sol", "max"), ("astra", "xhigh")),
}
_DESIGN_LADDERS = {"claude": _LADDERS[("claude", "advisor")],
                   "codex": (("sol", "high"), ("sol", "max"), ("astra", "max"))}
_FLOORS = {host: dict(tiers, design=0) for host, tiers in _V6_FLOORS.items()}


def track_ladder(version, platform, role, tier=None):
    ladders, _ = policy(version)
    if version == POLICY_VERSION and role == "executor" and tier == "design":
        return _DESIGN_LADDERS[platform]
    return ladders[(platform, role)]


_EXECUTOR_TEMPLATE_TIERS = ("low", "medium", "high", "design")


def model_values_ok(models):
    """Whether every value of a `models` map is a model id `prepare` accepts: a string,
    non-empty after stripping, at most 4096 characters -- the same rule as
    `performance._string`, applied to every family, not only those at a listed step.
    The templates and `prepare` share this one rule, so a tier is offered only when
    `prepare` run now with exactly the printed models and steps would accept it."""
    return isinstance(models, dict) and all(
        isinstance(value, str) and value.strip() and len(value) <= 4096
        for value in models.values())


def model_revert(requested, current, history):
    """Whether `requested` reverts the family whose current id is `current` and whose
    earlier stored ids on this track are `history`: the requested id differs from the
    current one (spelling aside) and equals an earlier one. The one comparison
    `prepare` refuses (performance._refuse_model_revert); the templates share it, so a
    tier is offered only when `prepare` with exactly the printed models would accept it."""
    if not isinstance(requested, str) or not isinstance(current, str):
        return False
    if _model_key(requested) == _model_key(current):
        return False
    requested_key = _model_key(requested)
    return any(isinstance(earlier, str) and _model_key(earlier) == requested_key
               for earlier in history or ())


def tier_or_level_of(role, tier, advice_level):
    """The (`accept` tier_or_level, floor) pair for `role`: the executor tier with
    no explicit floor (`accept` derives it), or, for an Advisor, its null tier
    with the level's advice floor (exactly as `prepare` calls `accept`)."""
    return (tier, None) if role == "executor" else (None, ADVICE_FLOORS[advice_level])


def _accept_prepareable(host, tier, models, steps, policy_version, view, current_step_marker,
                        role="executor", advice_level=None):
    """Whether `ladder.accept` accepts this tier with exactly `models`/`steps`.

    The one acceptance rule the templates share with `prepare` (QA09-A3-
    case2-design): cases 1 and 2, ordinary tiers and `design` alike, are
    judged by calling `accept` itself -- never a second hand-rolled copy
    of its revert/rung rule -- so a tier is offered only when `prepare`
    with the printed models and steps would accept it. `view` is the
    tier's track view (`accept`'s form: None/"unknown" fresh or
    unprovable, a live `(step, current_ids, history)`, or
    `("retired", source)`), or "absent" when the caller passed no views.
    `current_step_marker` is the tier's entry in `current_steps` (the
    same "absent" sentinel when no steps view was passed): case 1 judges
    the rung because its steps are printed, case 2 never judges the rung
    for placeholder steps. The checks, in order:

    * no view at all (run-only callers): only the fresh-track
      recommendation at the tier floor on the printed steps -- the
      historical step/floor checks in `_prepareable_executor_tiers`
      already proved the floor reachable, and placeholder steps in
      case 2 are judged on every supported rung (ADV-R8 section 5);
    * a view mapped to None, or a live view whose step cannot be proved
      in case 1: left out rather than offered;
    * otherwise `accept` on the view (a retired view gets no revert
      check, exactly as `prepare`; a live view's revert over every
      printed family runs first, then its rung from the current step).
    """
    _tol, _floor = tier_or_level_of(role, tier, advice_level)
    if current_step_marker == "absent" and view == "absent":
        try:
            accept(None, role, host, _tol, models, list(steps),
                   version=policy_version, advice_level=advice_level, floor=_floor)
        except (ValueError, KeyError, TypeError, IndexError):
            return False
        return True
    if view is None:
        return False
    if view == "absent":
        # No track view was passed for this tier: in case 1 its rung is
        # judged from `current_steps` alone when track views were given
        # at all (a tier absent from them cannot be proved, exactly as
        # a tier mapped to None), else the historical checks above
        # alone decide; in case 2 (placeholder steps, no rung to judge)
        # the tier is fresh -- nothing to revert. Either way the rung
        # still goes through `accept` when a current step is present.
        if type(current_step_marker) is int:
            try:
                accept((current_step_marker, {}, {}), role, host, _tol, models,
                       list(steps), version=policy_version, advice_level=advice_level, floor=_floor)
            except (ValueError, KeyError, TypeError, IndexError):
                return False
            return True
        if current_step_marker == "absent":
            return True
        return False
    if isinstance(view, tuple) and len(view) == 2 and view[0] == "retired":
        if not isinstance(view[1], dict):
            return False
        # No revert check on a retired track, exactly as `prepare`; the
        # rung is the migrated step, judged in case 1 (printed steps)
        # and never for placeholder steps in case 2.
        if current_step_marker == "absent":
            return True
        try:
            accept(view, role, host, _tol, models, list(steps),
                   version=policy_version, advice_level=advice_level, floor=_floor)
        except (ValueError, KeyError, TypeError, IndexError):
            return False
        return True
    # A live view: (step, current_ids, history).
    try:
        step, current_ids, history = view
    except (TypeError, ValueError):
        return False
    if not isinstance(current_ids, dict) or not isinstance(history, dict):
        return False
    live_step = step if type(step) is int else current_step_marker
    if current_step_marker == "absent":
        # Case 2: judge the printed models (the revert) on every
        # supported rung; the rung itself is never judged for
        # placeholder steps.
        try:
            accept((live_step, current_ids, history), role, host, _tol, models,
                   list(range(len(track_ladder(policy_version, host, role, tier)))),
                   version=policy_version, advice_level=advice_level, floor=_floor)
        except (ValueError, KeyError, TypeError, IndexError):
            return False
        return True
    try:
        accept((live_step, current_ids, history), role, host, _tol, models,
               list(steps), version=policy_version, advice_level=advice_level, floor=_floor)
    except (ValueError, KeyError, TypeError, IndexError):
        return False
    return True


def _prepareable_executor_tiers(host, models, steps, policy_version, floors, current_steps=None, track_views=None):
    """The ordinary tiers (low, medium, high) that `prepare` accepts with exactly these
    models and steps on `host` under `policy_version`, in that order: every step is an
    index into the tier's ladder, the families at those steps are keys of `models`,
    the largest step reaches the tier's floor, -- when `current_steps` is given --
    the rung check above passes for that tier's current step, and -- when
    `track_views` is given -- no printed model id reverts that tier's own track.
    An empty list when the printed models or steps are malformed (not a dict / a
    nonempty list of unique ints) or no tier qualifies."""
    if host not in ("claude", "codex") or not isinstance(models, dict):
        return []
    if not isinstance(steps, list) or not steps or any(type(step) is not int for step in steps):
        return []
    if len(set(steps)) != len(steps):
        return []
    if not model_values_ok(models):
        return []
    tiers = []
    for tier in ("low", "medium", "high"):
        ladder = track_ladder(policy_version, host, "executor", tier)
        if any(step < 0 or step >= len(ladder) for step in steps):
            continue
        if max(steps) < floors[host][tier]:
            continue
        if any(ladder[step][0] not in models for step in steps):
            continue
        if not _accept_prepareable(host, tier, models, steps, policy_version,
                                   "absent" if track_views is None else track_views.get(tier, "absent"),
                                   "absent" if current_steps is None else current_steps.get(tier, "absent")):
            continue
        tiers.append(tier)
    return tiers


def executor_template(runs, platform=None, policy_version=POLICY_VERSION, current_steps=None, track_views=None):
    """The Executor template's (models, available_steps, tier placeholder) for one platform.

    `runs` are this platform's Executor runs, oldest first, each a mapping with `tier`,
    `models`, `available_steps` and `policy_version` keys; `platform` selects the runs on
    that platform (already filtered runs pass None). `current_steps`, when given, maps
    each ordinary tier to the step its track currently sits at on this ledger (None for
    a tier with no provable current track); case 1 then offers a tier only when
    `ladder.accept` on that tier's track accepts the printed steps, which is
    the rung `prepare` recomputes from. `track_views`, when given, maps each offered
    tier (`low`, `medium`, `high`, `design`) to `(step, current_ids, history)` for
    that tier's own live track on this ledger, or `("retired", source)` when the
    tier has only a retired track (None for a tier with no provable current
    track); cases 1 and 2 then leave out a tier whose printed model id would
    revert its own live track (`model_revert`), as `prepare` refuses it. A
    retired view is not left out for a revert: `prepare` needs a live track for
    that check, so it does not apply to a retired tier, whose migrated rung
    `current_steps` still judges in case 1. Case 2 falls through to case 3 when
    no tier survives. Exactly one rule, shared by the
    controller's status template and the dispatch guard's printed prepare example, so a
    template never pairs a tier with models or steps from a design or older-policy run:

    1. If a current-policy, non-design run exists, the newest one's models and steps with
       exactly the ordinary tiers (low, medium, high) those models and steps can prepare
       as printed: every step is an index into that tier's ladder, the families at those
       steps are keys of the models, and the largest step is at or above the tier's floor
       (steps are not None). If no ordinary tier qualifies, fall through to case 2.
    2. Otherwise the latest run's models, offering exactly the tiers whose full
       current-policy (`policy_version`) Executor ladder families are all keys of those
       models and whose printed models `accept` -- judged as printed, so the revert
       check runs but the rung is not judged for placeholder steps -- with
       placeholder steps (None).
    3. If no tier qualifies (or there is no run, or the latest models are not a dict),
       placeholder models with all four tiers and placeholder steps.

    `available_steps` is None exactly in cases 2 and 3, where the caller prints its own
    placeholder steps. Models are returned as stored (not copied or reordered)."""
    executor_runs = [run for run in runs if platform is None or run.get("platform") == platform]
    _, floors = policy(policy_version)
    for run in reversed(executor_runs):
        if run.get("policy_version") != policy_version or run.get("tier") == "design":
            continue
        models, steps = run.get("models"), run.get("available_steps")
        host = platform if platform is not None else run.get("platform")
        tiers = _prepareable_executor_tiers(host, models, steps, policy_version, floors,
                                            current_steps, track_views)
        if tiers:
            return models, steps, "<%s>" % "|".join(tiers)
        break
    latest = executor_runs[-1] if executor_runs else None
    models = latest.get("models") if latest is not None else None
    host = platform if platform is not None else (latest.get("platform") if latest is not None else None)
    if isinstance(models, dict) and host in ("claude", "codex") and model_values_ok(models):
        tiers = [tier for tier in _EXECUTOR_TEMPLATE_TIERS
                 if {family for family, _effort in track_ladder(policy_version, host, "executor", tier)} <= models.keys()
                 and _accept_prepareable(host, tier, models,
                                         list(range(len(track_ladder(policy_version, host, "executor", tier)))),
                                         policy_version,
                                         "absent" if track_views is None else track_views.get(tier, "absent"),
                                         "absent")]
        if tiers:
            return models, None, "<%s>" % "|".join(tiers)
    return {"<family>": "<model id>"}, None, "<low|medium|high|design>"


_ADVISOR_TEMPLATE_LEVELS = ("medium", "high", "super_high")


def _prepareable_advisor_levels(host, models, steps, policy_version, view="absent"):
    """The advice levels that `prepare` accepts with exactly these models and steps on
    `host` under `policy_version`, in that order: every step is an index into the
    Advisor ladder, the families at those steps are keys of `models` with nonempty
    string ids, the largest step reaches the level's floor (ADVICE_FLOORS), and --
    when `view` is given -- `ladder.accept` on the Advisor track accepts the printed
    models and steps for that level (case 1's rung, and its revert, included).
    An empty list when the printed models or steps are malformed or no level qualifies.
    `view` is the Advisor track view in `accept`'s form ((step, current_ids, history)
    for a live track, ("retired", source) for a retired one, None when it cannot be
    proved), or "absent" when the caller passed no view (run-only callers keep the
    historical checks alone, routed through `accept` on a fresh track)."""
    if host not in ("claude", "codex") or not isinstance(models, dict):
        return []
    if not isinstance(steps, list) or not steps or any(type(step) is not int for step in steps):
        return []
    if len(set(steps)) != len(steps):
        return []
    ladder = track_ladder(policy_version, host, "advisor")
    if any(step < 0 or step >= len(ladder) for step in steps):
        return []
    if any(ladder[step][0] not in models for step in steps):
        return []
    # `prepare` validates every model value, not only those at a listed step.
    if not model_values_ok(models):
        return []
    return [level for level in _ADVISOR_TEMPLATE_LEVELS
            if max(steps) >= ADVICE_FLOORS[level]
            and _accept_prepareable(host, None, models, steps, policy_version, view,
                                    "absent" if view == "absent" else (view[1].get("step") if isinstance(view, tuple) and len(view) == 2 and view[0] == "retired" and isinstance(view[1], dict) else (view[0] if isinstance(view, tuple) and view else 0)),
                                    role="advisor", advice_level=level)]


def advisor_template(runs, platform=None, policy_version=POLICY_VERSION, advisor_view="absent"):
    """The Advisor template's (models, available_steps, advice_level placeholder,
    complexity placeholder) for one platform.

    `runs` are this platform's Advisor runs, oldest first, each a mapping with
    `models`, `available_steps` and `policy_version` keys; `platform` selects the
    runs on that platform (already filtered runs pass None). Exactly the Advisor
    mirror of `executor_template`, so the two rules cannot drift. `advisor_view`,
    when given, is the Advisor track's view in `accept`'s form -- `(step,
    current_ids, history)` for a live track on this ledger, or `("retired",
    source)` when the platform has only a retired Advisor track (None when the
    track cannot be proved); cases 1 and 2 then offer a level only when
    `ladder.accept` on that view accepts the printed models and steps, as
    `prepare` refuses it otherwise (a retired view gets no revert check, exactly
    as `prepare`, and case 2 never judges the rung for placeholder steps). A
    level left out in case 1 is not offered with other complexities either: the
    complexities are restricted to the offered levels, and when no level is
    left the template falls through to case 2, then to case 3.

    1. If a current-policy Advisor run exists, the newest one's models and steps with
       exactly the advice levels (medium, high, super_high) those models and steps
       can prepare as printed, and `complexity` restricted to {low, medium} plus each
       of {high, super_high} that is an offered level (complexity maps to the advice
       floor). Steps are not None. If no level qualifies, fall through to case 2.
    2. Otherwise the latest run's models, offering exactly the levels whose
       printed models `accept` -- judged as printed, so the revert check runs
       but the rung is not judged for placeholder steps -- when they cover the
       full current-policy (`policy_version`) Advisor ladder, with placeholder
       steps (None) and all complexities the offered levels reach. If no level
       survives, fall through to case 3.
    3. If the latest models do not cover the full Advisor ladder (or there is no
       run, or the latest models are not a dict), placeholder models with all
       three levels, all four complexities and placeholder steps.

    `available_steps` is None exactly in cases 2 and 3, where the caller prints its
    own placeholder steps. Models are returned as stored (not copied or reordered)."""
    advisor_runs = [run for run in runs if platform is None or run.get("platform") == platform]
    for run in reversed(advisor_runs):
        if run.get("policy_version") != policy_version:
            continue
        models, steps = run.get("models"), run.get("available_steps")
        host = platform if platform is not None else run.get("platform")
        levels = _prepareable_advisor_levels(host, models, steps, policy_version, advisor_view)
        if levels:
            complexities = ["low", "medium"] + [level for level in ("high", "super_high") if level in levels]
            return models, steps, "<%s>" % "|".join(levels), "<%s>" % "|".join(complexities)
        break
    latest = advisor_runs[-1] if advisor_runs else None
    models = latest.get("models") if latest is not None else None
    host = platform if platform is not None else (latest.get("platform") if latest is not None else None)
    if isinstance(models, dict) and host in ("claude", "codex") and model_values_ok(models):
        ladder = track_ladder(policy_version, host, "advisor")
        if {family for family, _effort in ladder} <= models.keys():
            all_steps = list(range(len(ladder)))
            levels = [level for level in _ADVISOR_TEMPLATE_LEVELS
                      if _accept_prepareable(host, None, models, all_steps, policy_version,
                                              advisor_view, "absent",
                                              role="advisor", advice_level=level)]
            if levels:
                complexities = ["low", "medium"] + [level for level in ("high", "super_high") if level in levels]
                return models, None, "<%s>" % "|".join(levels), "<%s>" % "|".join(complexities)
    return {"<family>": "<model id>"}, None, "<medium|high|super_high>", "<low|medium|high|super_high>"


# Retired v4 Claude step -> v5 step: the rung nearest at or above its quality.
V4_TO_V5_STEPS = {
    ("claude", "executor"): {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 6},
    ("claude", "advisor"): {0: 0, 1: 2, 2: 2, 3: 3},
}


def family_history(payloads, key, family):
    """The ids one track stored for `family`, oldest first, over row payloads.

    `payloads` are the data mappings of transition or launch rows (any
    iterable, consumed once); `key` is the track identity
    `(platform, role, tier)`. Both store the whole `models` map (a launch can
    change a family the track is not running), so a family the track no
    longer runs keeps its history: the map value when present, else the
    row's `model_id` when the row's own family is `family`. Only string
    ids are kept. The one history both `prepare` and the printers read, so
    a tier is judged on every row `prepare` would count."""
    ids = []
    for data in payloads:
        if not isinstance(data, dict):
            continue
        if (data.get("platform"), data.get("role"), data.get("tier")) != key:
            continue
        stored = data.get("models")
        value = stored.get(family) if isinstance(stored, dict) else None
        if value is None and data.get("family") == family:
            value = data.get("model_id")
        if isinstance(value, str):
            ids.append(value)
    return ids


def track_view(payloads, key, current=None):
    """`(current_ids, history)` for one track over row payloads, fail-open.

    The one current-id rule every caller shares: the history is
    `family_history` over `payloads` for every family any of them
    stored, and a family's current id is `current["model_id"]` when
    `current` names that family (the state track's own / the last
    scanned row's stored spelling), else the family's last stored id
    (`ids[-1]`) -- a later row of another family can move a non-track
    family in its `models` map, past its last own-family row.

    Never raises: `payloads` may be None, a tuple-shaped scan, or hold
    non-dict payloads, non-dict `models` and non-string ids; a `key`
    that is not a 3-tuple or a `current` that is not a mapping with a
    string `model_id` leaves the tier out (empty view) instead of
    raising, so a tier it cannot judge is never offered.
    """
    if not (isinstance(key, tuple) and len(key) == 3):
        return {}, {}
    try:
        rows = [data for data in payloads if isinstance(data, dict)]
    except TypeError:
        return {}, {}
    families = set()
    current_family, current_id = None, None
    if isinstance(current, dict):
        if isinstance(current.get("family"), str):
            current_family = current["family"]
        if isinstance(current.get("model_id"), str):
            current_id = current["model_id"]
    for data in rows:
        if (data.get("platform"), data.get("role"), data.get("tier")) != key:
            continue
        stored = data.get("models")
        if isinstance(stored, dict):
            families.update(stored)
        if isinstance(data.get("family"), str):
            families.add(data["family"])
    if current_family is None or current_id is None:
        for data in reversed(rows):
            if (data.get("platform"), data.get("role"), data.get("tier")) != key:
                continue
            if isinstance(data.get("family"), str) and isinstance(data.get("model_id"), str):
                current_family, current_id = data["family"], data["model_id"]
                break
    history, current_ids = {}, {}
    for family in families:
        ids = family_history(rows, key, family)
        if not ids:
            continue
        history[family] = ids
        current_ids[family] = current_id if family == current_family else ids[-1]
    return current_ids, history


def _migrated_step(source, tier, floor, available, version, advice_level):
    """Compose retired-track mappings before applying the current capability filter."""
    platform, role = source["platform"], source["role"]
    current, current_tier, mapped = source["policy_version"], source["tier"], source["step"]
    while current != version:
        target = NEXT_POLICY[current]
        if current == FOURTH_POLICY_VERSION and platform == "claude":
            mapped = V4_TO_V5_STEPS[(platform, role)][mapped]
        elif target == SIXTH_POLICY_VERSION and current_tier == "business_doc":
            if mapped <= policy(current)[1][platform][current_tier]:
                mapped = policy(target)[1][platform]["design"]
            current_tier = "design"
        elif current == SIXTH_POLICY_VERSION:
            # A retired step outside the v6 ladder, or below its floor so that no v7 rung
            # carries the pair, cannot be migrated: refuse it, never a traceback or a wrap.
            if type(mapped) is not int or not 0 <= mapped < len(track_ladder(current, platform, role, current_tier)):
                raise ValueError("cannot migrate retired v6 track %s %s %s at step %r to %s"
                                 % (platform, role, current_tier, mapped, target))
            pair = track_ladder(current, platform, role, current_tier)[mapped]
            new_ladder = track_ladder(target, platform, role, current_tier)
            # These are all the removed v6 pairs; the rest retain their exact quality.
            replacements = {("opus", "medium"): ("opus", "high"),
                            ("sol", "xhigh"): ("sol", "max"),
                            ("astra", "max"): ("astra", "xhigh")}
            pair = pair if pair in new_ladder else replacements.get(pair)
            if pair is None or pair not in new_ladder:
                raise ValueError("cannot migrate retired v6 track %s %s %s at step %r to %s: "
                                 "no rung in the %s ladder carries %r"
                                 % (platform, role, current_tier, mapped, target, target,
                                    track_ladder(current, platform, role, current_tier)[mapped]))
            mapped = new_ladder.index(pair)
        current = target
    provisional = dict(platform=platform, role=role, tier=tier,
                       step=max(mapped, floor), model_id="validation", epoch="validation")
    return recommend(dict(track=provisional, available_steps=available, assessments=[],
                          policy_version=version, advice_level=advice_level))["selected_step"]


def accept(view, role, host, tier_or_level, models, steps, *,
           floor=None, advice_level=None, allow_model_revert=False,
           version=POLICY_VERSION, assessments=()):
    """Raise `prepare`'s exact ValueError when this request would be refused.

    Side-effect free: the one acceptance rule `prepare` calls inside its
    lock, before any transition, and the same check the status templates
    and the dispatch guard ask per offered tier or level (a ValueError
    there means leave this tier out). `view` is the track's state on this
    ledger: fresh or unknown (None or "unknown" -- no track to judge, so
    only the fresh-track recommendation runs), live
    `(step, current_ids, history)` (the revert check over every requested
    family, then the rung recommendation from the current step, so a
    revert is refused first), or retired `("retired", source)` (no revert
    check -- a flip back to an id the retired track held is not refused --
    and the rung is the migrated step). `models` are the requested ids
    already canonicalised to the track's stored spellings when it has one;
    `steps` the available rungs; `floor` and `advice_level` mirror
    `prepare`'s (the tier floor, or the advice-level floor for an
    Advisor); `assessments` the recorded window the recommendation reads
    (empty when called from a template, which judges only from the
    printed steps and models)."""
    if floor is None:
        floor = ADVICE_FLOORS[tier_or_level] if role == "advisor" else policy(version)[1][host][tier_or_level]
    if view is None or view == "unknown":
        recommend({"track": {"platform": host, "role": role, "tier": tier_or_level,
                             "step": floor, "model_id": "validation",
                             "epoch": "validation"},
                   "available_steps": list(steps), "assessments": list(assessments),
                   "policy_version": version, "advice_level": advice_level})
        return
    if isinstance(view, tuple) and len(view) == 2 and view[0] == "retired":
        _migrated_step(view[1], tier_or_level, floor, list(steps), version, advice_level)
        return
    step, current_ids, history = view
    if not allow_model_revert:
        for family, requested in models.items():
            if family not in current_ids:
                continue
            if model_revert(requested, current_ids[family], history.get(family, ())):
                raise ValueError("model revert refused: this track already moved from %s to %s; pass the current "
                                 "id from `status` (%s), or set \"allow_model_revert\": true in the prepare "
                                 "request if the host really rolled back" % (requested, current_ids[family],
                                                                          current_ids[family]))
    track = {"platform": host, "role": role, "tier": tier_or_level, "step": step,
             "model_id": current_ids.get(track_ladder(version, host, role, tier_or_level)[step][0],
                                         "validation") if type(step) is int
             and 0 <= step < len(track_ladder(version, host, role, tier_or_level)) else "validation",
             "epoch": "validation"}
    recommend({"track": track, "available_steps": list(steps),
               "assessments": list(assessments), "policy_version": version,
               "advice_level": advice_level})



def policy_lineage(version, role, platform=None):
    """Identify definitions whose unchanged epochs may share evidence."""
    policy(version)
    if role not in ("executor", "advisor"):
        raise ValueError("invalid role")
    if platform is not None and platform not in ("claude", "codex"):
        raise ValueError("invalid platform")
    if version == POLICY_VERSION:
        return role + "-v7"
    if version in (FIFTH_POLICY_VERSION, SIXTH_POLICY_VERSION):
        if platform is None:
            raise ValueError("platform required for current lineage")
        if role == "executor":
            return "executor-v5" if platform == "claude" else "executor-v2"
        return "advisor-v5" if platform == "claude" else "advisor-v3"
    if role == "executor":
        return "executor-v1" if version == LEGACY_POLICY_VERSION else "executor-v2"
    if version == FOURTH_POLICY_VERSION:
        if platform is None:
            raise ValueError("platform required for v4 Advisor lineage")
        return "advisor-v4" if platform == "claude" else "advisor-v3"
    return "advisor-v3" if version == THIRD_POLICY_VERSION else "advisor-v1"


def policy(version=POLICY_VERSION):
    """Return a known immutable-by-convention version's ladder and floor maps."""
    if version == LEGACY_POLICY_VERSION:
        return _LEGACY_LADDERS, _LEGACY_FLOORS
    if version == SECOND_POLICY_VERSION:
        return _V2_LADDERS, _V2_FLOORS
    if version == THIRD_POLICY_VERSION:
        return _V3_LADDERS, _V2_FLOORS
    if version == FOURTH_POLICY_VERSION:
        return _V4_LADDERS, _V2_FLOORS
    if version == FIFTH_POLICY_VERSION:
        return _V6_LADDERS, _V5_FLOORS
    if version == SIXTH_POLICY_VERSION:
        return _V6_LADDERS, _V6_FLOORS
    if version == POLICY_VERSION:
        return _LADDERS, _FLOORS
    raise ValueError("unsupported policy version")


def _nonempty_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")


# Parsed by this module, not datetime.fromisoformat, which differs between Python 3.9 and 3.11+.
_TIMESTAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2})(?::([0-9]{2})(?:[.,]([0-9]{1,9}))?)?"
                        r"(Z|[+-][0-9]{2}(?::?[0-9]{2})?)")
_TIMESTAMP_ERROR = "timestamp must be a timezone-aware ISO8601 string"


def parse_timestamp(value):
    """The timezone-aware datetime of an ISO 8601 timestamp that carries a zone, in the offset it was written in.

    This is the one timestamp grammar of Optimax (the ladder and the controller's ledger both read it), identical on
    Python 3.9 to 3.15 because it does not use fromisoformat. Accepted: a date, T or a space, HH:MM with optional :SS
    and a fraction of 1 to 9 digits after a dot or comma (read to microseconds), then Z or an offset of +HH, +HHMM or
    +HH:MM (hours up to 23, minutes up to 59). Anything else is a ValueError, as is an instant that cannot be
    expressed in UTC.
    """
    if not isinstance(value, str):
        raise ValueError(_TIMESTAMP_ERROR)
    match = _TIMESTAMP.fullmatch(value)
    if match is None:
        raise ValueError(_TIMESTAMP_ERROR)
    day, clock, seconds, fraction, zone = match.groups()
    try:
        year, month, day_of_month = (int(part) for part in day.split("-"))
        hour, minute = (int(part) for part in clock.split(":"))
        offset = timedelta(0)
        if zone != "Z":
            digits = zone[1:].replace(":", "")
            offset_hours, offset_minutes = int(digits[:2]), int(digits[2:] or 0)
            if offset_hours > 23 or offset_minutes > 59:
                raise ValueError(_TIMESTAMP_ERROR)
            offset = timedelta(hours=offset_hours, minutes=offset_minutes) * (-1 if zone[0] == "-" else 1)
        microsecond = int((fraction or "0")[:6].ljust(6, "0"))
        parsed = datetime(year, month, day_of_month, hour, minute, int(seconds or 0), microsecond,
                          tzinfo=timezone(offset))
        parsed.astimezone(timezone.utc)  # an instant outside the representable range is refused here, not later
        return parsed
    except (ValueError, OverflowError):
        raise ValueError(_TIMESTAMP_ERROR) from None


def _timestamp(value):
    """The UTC instant of `value` (see parse_timestamp for the accepted forms)."""
    return parse_timestamp(value).astimezone(timezone.utc)


def _validate_fields(record, version):
    """Validate present fields; absent assessment attribution remains excludable.

    Reject executor tiers that the policy does not define."""
    _, floors = policy(version)
    for key in ("platform", "role", "model_id", "epoch", "run_id"):
        if key in record:
            _nonempty_string(record[key], key)
    if "platform" in record and record["platform"] not in ("claude", "codex"):
        raise ValueError("platform must be claude or codex")
    if "role" in record and record["role"] not in ("executor", "advisor"):
        raise ValueError("role must be executor or advisor")
    if "tier" in record:
        if record.get("role") == "advisor":
            if record["tier"] is not None:
                raise ValueError("advisor has no complexity tier; use null")
        elif (record["tier"] not in ("low", "medium", "high", "business_doc", "design")
              and not ("role" not in record and record["tier"] is None)):
            raise ValueError("invalid executor tier")
        elif (record["tier"] is not None
              and any(record["tier"] not in tiers for tiers in floors.values())):
            raise ValueError("tier is not defined by this policy version")
    if "step" in record:
        step = record["step"]
        if type(step) is not int or step < 0:
            raise ValueError("step must be a nonnegative integer index")
        if "platform" in record and "role" in record:
            if step >= len(track_ladder(version, record["platform"], record["role"], record.get("tier"))):
                raise ValueError("step is outside its ladder")
    if "score" in record and (type(record["score"]) is not int or not 0 <= record["score"] <= 5):
        raise ValueError("score must be an integer from 0 to 5")
    if "verified" in record and type(record["verified"]) is not bool:
        raise ValueError("verified must be a boolean")
    return _timestamp(record["timestamp"]) if "timestamp" in record else None


def recommend(request, *, ledger_replay=False):
    """Return a deterministic, read-only recommendation; invalid inputs raise ValueError.

    The controller keeps historical microsecond ordering when it derives or replays ledger transitions.
    The standalone calculator compares all accepted fractional digits.
    """
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    version = request.get("policy_version", POLICY_VERSION)
    _, floors = policy(version)
    track = request.get("track")
    if not isinstance(track, dict) or any(key not in track for key in _TRACK_FIELDS):
        raise ValueError("track must include platform, role, tier, step, model_id, and epoch")
    _validate_fields(track, version)
    ladder = track_ladder(version, track["platform"], track["role"], track["tier"])
    floor = 0 if track["role"] == "advisor" else floors[track["platform"]][track["tier"]]
    contextual = track["role"] == "advisor" and version in CONTEXTUAL_ADVISOR_POLICIES
    if contextual:
        level = request.get("advice_level", "medium")
        if not isinstance(level, str) or level not in ADVICE_FLOORS:
            raise ValueError("advice_level must be medium, high, or super_high")
        floor = ADVICE_FLOORS[level]
    current = track["step"]
    if current < floor and not contextual:
        raise ValueError("current step is below the tier starting floor")
    available = request.get("available_steps")
    if not isinstance(available, list) or not available:
        raise ValueError("available_steps must be a nonempty list")
    if any(type(step) is not int or not 0 <= step < len(ladder) for step in available):
        raise ValueError("available_steps must contain integer indices within the ladder")
    if len(set(available)) != len(available):
        raise ValueError("available_steps must be unique")
    supported = sorted(step for step in available if step >= floor)
    if not supported:
        raise ValueError("no supported rung at or above the tier floor")
    records = request.get("assessments")
    if not isinstance(records, list):
        raise ValueError("assessments must be a list")

    eligible = []
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("each assessment must be an object")
        timestamp = _validate_fields(record, version)
        if "run_id" in record:
            run_id = record["run_id"]
            if run_id in seen:
                raise ValueError(f"duplicate run_id: {run_id}")
            seen.add(run_id)
        if (all(key in record for key in _ASSESSMENT_FIELDS)
                and record["verified"]
                and all(record[key] == track[key] for key in _TRACK_FIELDS)):
            # UTC offsets are whole minutes, so they cannot change the submicrosecond remainder.
            fraction = None if ledger_replay else _TIMESTAMP.fullmatch(record["timestamp"])[4]
            remainder = (fraction or "").ljust(9, "0")[6:]
            eligible.append(((timestamp, remainder), record))
    # Stable sort preserves input array order for equal UTC instants.
    eligible.sort(key=lambda item: item[0])
    window = [record for _, record in eligible[-5:]]
    average = sum(record["score"] for record in window) / 5 if len(window) == 5 else None

    selected = current
    if current not in supported:
        higher = [step for step in supported if step > current]
        if not higher:
            current_family, current_effort = ladder[current]
            raise ValueError("current rung unavailable and no supported higher rung: "
                             f"current rung {current} ({current_family} {current_effort}) unavailable; "
                             f"include rung {current} or higher in available_steps "
                             "if the host supports it")
        selected, reason = higher[0], "context_floor_raised" if current < floor else "capability_fallback"
    elif average is None:
        reason = "insufficient_evidence"
    elif average <= 4.5:
        higher = [step for step in supported if step > current]
        selected, reason = (higher[0], "low_performance") if higher else (current, "ceiling_reached")
    elif all(record["score"] == 5 for record in window):
        lower = [step for step in supported if step < current]
        selected, reason = (lower[-1], "perfect_performance") if lower else (current, "floor_reached")
    else:
        reason = "performance_stable"
    family, effort = ladder[selected]
    return {
        "selected_step": selected,
        "selected_family": family,
        "selected_effort": effort,
        "reason": reason,
        "eligible_count": len(eligible),
        "excluded_count": len(records) - len(eligible),
        "window_run_ids": [record["run_id"] for record in window],
        "average": average,
        "reset_required": selected != current,
    }


def main(argv=None):
    """Read one JSON request and print one JSON recommendation."""
    arguments = sys.argv[1:] if argv is None else argv
    if "-h" in arguments or "--help" in arguments:
        print("usage: python3 -I -B scripts/ladder.py REQUEST.json")
        return 0
    try:
        if len(arguments) != 1:
            raise ValueError("usage: python3 -I -B scripts/ladder.py REQUEST.json")
        request = json.loads(Path(arguments[0]).read_text(encoding="utf-8-sig"))
        result = recommend(request)
    except RecursionError:
        print("error: request is nested too deeply", file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError) as error:
        print("error: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
