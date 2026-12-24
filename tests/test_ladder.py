"""Observable policy and read-only CLI contracts for the ladder calculator."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from _deepjson import run_unlimited_depth
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'skills/optimax'
SPEC = importlib.util.spec_from_file_location("ladder", ROOT / "scripts" / "ladder.py")
ladder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ladder)


DEFAULT_TIER = object()


def request(platform="codex", role="executor", tier=DEFAULT_TIER, step=0, scores=()):
    if tier is DEFAULT_TIER:
        tier = None if role == "advisor" else "low"
    track = dict(platform=platform, role=role, tier=tier, step=step,
                 model_id="actual-model-v1", epoch="initial")
    sizes = {("claude", "executor"): 9, ("codex", "executor"): 6,
             ("claude", "advisor"): 4, ("codex", "advisor"): 3}
    records = [dict(track, run_id=f"run-{i}", timestamp=f"2026-11-01T00:00:0{i}+00:00",
                    score=score, verified=True) for i, score in enumerate(scores)]
    return dict(track=track, available_steps=list(range(sizes[(platform, role)])),
                assessments=records)


class LadderTests(unittest.TestCase):
    def test_current_claude_advisor_escalates_from_xhigh_to_fable_high(self):
        base = request(platform="claude", role="advisor", step=2, scores=[4] * 5)
        base.update(available_steps=[0, 1, 2, 3], advice_level="super_high")
        result = ladder.recommend(base)
        self.assertEqual(result["selected_step"], 3)
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("fable", "high"))

    def test_v4_claude_max_boundaries_and_v3_frozen(self):
        for scores, expected in (([5] * 5, 2), ([4] * 5, 3)):
            base = request(platform="claude", role="advisor", step=3, scores=scores)
            base.update(available_steps=[0, 1, 2, 3], advice_level="super_high", policy_version="optimal-ultra-ladder-v4")
            self.assertEqual(ladder.recommend(base)["selected_step"], expected)
        base = request(platform="claude", role="advisor", step=2, scores=[4] * 5)
        base.update(available_steps=[0, 2, 3], advice_level="super_high", policy_version="optimal-ultra-ladder-v4")
        self.assertEqual(ladder.recommend(base)["selected_step"], 3)
        base["available_steps"] = [0, 2]
        self.assertEqual(ladder.recommend(base)["selected_step"], 2)
        base["track"]["step"] = 3
        with self.assertRaises(ValueError):
            ladder.recommend(base)
        old = request(platform="claude", role="advisor", step=2, scores=[4] * 5)
        old.update(policy_version="optimal-ultra-ladder-v3", advice_level="super_high", available_steps=[0, 1, 2])
        self.assertEqual(ladder.recommend(old)["selected_step"], 2)
        old["track"]["step"] = 0
        self.assertEqual(ladder.recommend(old)["selected_step"], 2)
        self.assertEqual(ladder.policy_lineage("optimal-ultra-ladder-v3", "advisor"), "advisor-v3")
        self.assertEqual(ladder.policy_lineage("optimal-ultra-ladder-v4", "advisor", "claude"), "advisor-v4")
        self.assertEqual(ladder.policy_lineage("optimal-ultra-ladder-v4", "advisor", "codex"), "advisor-v3")
        with self.assertRaises(ValueError):
            ladder.policy_lineage("optimal-ultra-ladder-v4", "advisor")

    def test_advisor_v3_ceiling_and_contextual_floors(self):
        expected = {"claude": [("opus", "medium"), ("opus", "high"), ("opus", "xhigh")],
                    "codex": [("sol", "xhigh"), ("sol", "max"), ("astra", "max")]}
        for platform, rungs in expected.items():
            for level, floor in (("medium", 0), ("high", 1), ("super_high", 2)):
                base = request(platform=platform, role="advisor")
                base.update(policy_version="optimal-ultra-ladder-v3", available_steps=[0, 1, 2], advice_level=level)
                result = ladder.recommend(base)
                self.assertEqual(result["selected_step"], floor)
                self.assertEqual((result["selected_family"], result["selected_effort"]), rungs[floor])

    def test_lower_advisor_context_alone_does_not_demote_but_perfect_window_can(self):
        base = request(role="advisor", step=2, scores=[4, 5])
        base.update(available_steps=[0, 1, 2], advice_level="medium")
        self.assertEqual(ladder.recommend(base)["selected_step"], 2)
        base = request(role="advisor", step=2, scores=[5] * 5)
        base.update(available_steps=[0, 1, 2], advice_level="high")
        self.assertEqual(ladder.recommend(base)["selected_step"], 1)
        base["advice_level"] = "super_high"
        self.assertEqual(ladder.recommend(base)["selected_step"], 2)

    def test_executor_template_offers_only_the_tiers_the_latest_models_can_fill(self):
        def run(platform, tier, models, steps, policy_version=ladder.POLICY_VERSION):
            return dict(platform=platform, role="executor", tier=tier, models=models,
                        available_steps=steps, policy_version=policy_version)

        placeholder = {"<family>": "<model id>"}
        # (1) A current-policy ordinary run wins over a later design run: its models and steps,
        # with the ordinary tiers only.
        ordinary = run("codex", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 5])
        design = run("codex", "design", {"astra": "astra-v1", "sol": "sol-v1"}, [0, 1, 2])
        self.assertEqual(ladder.executor_template([ordinary, design], "codex"),
                         ({"terra": "terra-v1", "sol": "sol-v1"}, [0, 5], "<low|medium|high>"))
        # (1b) A restricted current ordinary run offers exactly the tiers its printed
        # models and steps can prepare: every step inside the tier ladder, the families
        # at those steps among the models, and the largest step at or above the floor.
        codex_restricted = run("codex", "low", {"terra": "terra-v1"}, [0, 1])
        self.assertEqual(ladder.executor_template([codex_restricted], "codex"),
                         ({"terra": "terra-v1"}, [0, 1], "<low|medium>"))
        claude_low = run("claude", "low", {"haiku": "haiku-v1"}, [0])
        self.assertEqual(ladder.executor_template([claude_low], "claude"),
                         ({"haiku": "haiku-v1"}, [0], "<low>"))
        claude_all_models = {"haiku": "haiku-v1", "sonnet": "sonnet-v1",
                             "opus": "opus-v1", "fable": "fable-v1"}
        claude_all = run("claude", "low", claude_all_models, list(range(9)))
        self.assertEqual(ladder.executor_template([claude_all], "claude"),
                         (claude_all_models, list(range(9)), "<low|medium|high>"))
        # (1c) A current run with an extra family outside the listed steps whose id is
        # bad (empty, whitespace, non-string, or over 4096 chars) offers no tier from
        # case 1: `prepare` validates every model value, so a filled-as-printed
        # prepare is refused. Case 2 must not re-offer it either; with terra only at
        # the listed steps the models cover no full ladder, so placeholders win.
        for bad in ("", "   ", 17, None, "x" * 4097):
            with self.subTest(bad=repr(bad)[:30]):
                extra_bad = run("codex", "low", {"terra": "terra-v1", "bogus": bad}, [0, 1])
                self.assertEqual(ladder.executor_template([extra_bad], "codex"),
                                 (placeholder, None, "<low|medium|high|design>"))
        # The same bad extra value in an older-policy run's models that otherwise
        # cover a full ladder (case 2) must fall through to placeholders too.
        older_bad = run("codex", "low", {"terra": "terra-v1", "sol": "sol-v1", "bogus": ""},
                        list(range(6)), policy_version=ladder.SIXTH_POLICY_VERSION)
        self.assertEqual(ladder.executor_template([older_bad], "codex"),
                         (placeholder, None, "<low|medium|high|design>"))
        # No tier qualifies from the printed models and steps (step 0 is terra, absent
        # from a sol-only model set): fall through to the placeholder cases.
        unfillable = run("codex", "low", {"sol": "sol-v1"}, [0])
        self.assertEqual(ladder.executor_template([unfillable], "codex"),
                         (placeholder, None, "<low|medium|high|design>"))
        # (2) No current ordinary run: the latest run's models, exactly the tiers whose full
        # current-policy ladder they cover, with placeholder steps (None).
        self.assertEqual(ladder.executor_template([design], "codex"),
                         ({"astra": "astra-v1", "sol": "sol-v1"}, None, "<design>"))
        older = run("codex", "low", {"terra": "terra-v1", "sol": "sol-v1"}, list(range(7)),
                    policy_version=ladder.SIXTH_POLICY_VERSION)
        self.assertEqual(ladder.executor_template([older], "codex"),
                         ({"terra": "terra-v1", "sol": "sol-v1"}, None, "<low|medium|high>"))
        claude_design = run("claude", "design", {"opus": "opus-v1", "fable": "fable-v1"}, [0, 1, 2, 3])
        self.assertEqual(ladder.executor_template([claude_design], "claude"),
                         ({"opus": "opus-v1", "fable": "fable-v1"}, None, "<design>"))
        # (2b) Case 2 judges the printed models against `track_views` too (r7e0/F-C3-2):
        # a tier whose own track already left a printed id is left out -- `design`
        # included -- a tier absent from the views is fresh and stays in, and a tier
        # mapped to None cannot be proved and stays out. Without views the historical
        # coverage checks alone decide (the run-only assertions above).
        full = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        revert_views = {
            "low": (0, {"terra": "terra-v2", "sol": "sol-v2"},
                    {"terra": ["terra-v1", "terra-v2"], "sol": ["sol-v1", "sol-v2"]}),
            "design": (0, {"sol": "sol-v2", "astra": "astra-v2"},
                       {"sol": ["sol-v1", "sol-v2"], "astra": ["astra-v1", "astra-v2"]}),
        }
        self.assertEqual(
            ladder.executor_template([run("codex", "design", full, [0, 1, 2])], "codex",
                                     track_views=revert_views),
            (full, None, "<medium|high>"))
        self.assertEqual(
            ladder.executor_template([run("codex", "design", full, [0, 1, 2])], "codex",
                                     track_views={"low": None}),
            (full, None, "<medium|high|design>"))
        self.assertEqual(
            ladder.executor_template([run("codex", "design", full, [0, 1, 2])], "codex",
                                     track_views={}),
            (full, None, "<low|medium|high|design>"))
        # (2c) Every printer calls `ladder.accept` (QA09-A3-case2-design,
        # r7e0/F-C3-2): cases 1 and 2 both route the printed models/steps
        # through the one check instead of a second hand-rolled copy of its
        # revert/rung rule. A sentinel that refuses every check must leave
        # both forms with placeholders; a sentinel that refuses one live
        # track's revert must leave only that tier out. Without routing
        # through `accept`, the sentinel is never called and both forms
        # still offer a tier `prepare` would refuse.
        _real_accept = ladder.accept
        def _refuse_all(*args, **kwargs):
            raise ValueError("accept sentinel refusal")
        try:
            ladder.accept = _refuse_all
            self.assertEqual(ladder.executor_template([ordinary], "codex"),
                             (placeholder, None, "<low|medium|high|design>"))
            self.assertEqual(
                ladder.executor_template([run("codex", "design", full, [0, 1, 2])], "codex",
                                         track_views={}),
                ({"<family>": "<model id>"}, None, "<low|medium|high|design>"))
        finally:
            ladder.accept = _real_accept
        def _refuse_low(view, role, host, tier, *args, **kwargs):
            if tier == "low" and isinstance(view, tuple) and len(view) == 3:
                raise ValueError("accept sentinel refusal")
            return _real_accept(view, role, host, tier, *args, **kwargs)
        try:
            ladder.accept = _refuse_low
            self.assertFalse(hasattr(ladder, "_model_revert_prepareable"))
            self.assertFalse(hasattr(ladder, "_current_rung_prepareable"))
            self.assertEqual(
                ladder.executor_template(
                    [run("codex", "design", full, [0, 1, 2])], "codex",
                    track_views={"low": (0, {"terra": "terra-v1", "sol": "sol-v1"},
                                         {"terra": ["terra-v1"], "sol": ["sol-v1"]})}),
                (full, None, "<medium|high|design>"))
            self.assertEqual(
                ladder.executor_template([ordinary], "codex",
                                         current_steps={"low": 0, "medium": 1, "high": 2},
                                         track_views={"low": (0, {"terra": "terra-v1", "sol": "sol-v1"},
                                                              {"terra": ["terra-v1"],
                                                               "sol": ["sol-v1"]})}),
                ({"terra": "terra-v1", "sol": "sol-v1"}, [0, 5], "<medium|high>"))
        finally:
            ladder.accept = _real_accept
        # (3) Models covering no tier, and no runs at all: placeholder models with all four tiers.
        partial = run("codex", "design", {"sol": "sol-v1"}, [0])
        self.assertEqual(ladder.executor_template([partial], "codex"),
                         (placeholder, None, "<low|medium|high|design>"))
        self.assertEqual(ladder.executor_template([], "codex"),
                         (placeholder, None, "<low|medium|high|design>"))

    def test_advisor_template_offers_only_the_levels_its_steps_reach(self):
        def run(platform, models, steps, policy_version=ladder.POLICY_VERSION):
            return dict(platform=platform, role="advisor", tier=None, models=models,
                        available_steps=steps, policy_version=policy_version)

        placeholder = {"<family>": "<model id>"}
        # Case 1: newest current-policy advisor run, its models and steps.
        self.assertEqual(ladder.advisor_template([run("codex", {"sol": "sol-v1"}, [0])], "codex"),
                         ({"sol": "sol-v1"}, [0], "<medium>", "<low|medium>"))
        self.assertEqual(ladder.advisor_template([run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1])], "codex"),
                         ({"sol": "sol-v1", "astra": "astra-v1"}, [0, 1], "<medium|high>", "<low|medium|high>"))
        self.assertEqual(ladder.advisor_template([run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2])], "codex"),
                         ({"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2], "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(ladder.advisor_template([run("claude", {"opus": "opus-v1"}, [0])], "claude"),
                         ({"opus": "opus-v1"}, [0], "<medium>", "<low|medium>"))
        claude_all = {"opus": "opus-v1", "fable": "fable-v1"}
        self.assertEqual(ladder.advisor_template([run("claude", claude_all, [0, 1, 2, 3])], "claude"),
                         (claude_all, [0, 1, 2, 3], "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # Case 1 with an extra family outside the listed steps: a bad id (empty,
        # whitespace, non-string, or over 4096 chars) offers no level -- `prepare`
        # validates every model value. Case 2 must not re-offer it either.
        for bad in ("", "   ", 17, None, "x" * 4097):
            with self.subTest(bad=repr(bad)[:30]):
                self.assertEqual(ladder.advisor_template(
                    [run("codex", {"sol": "sol-v1", "bogus": bad}, [0])], "codex"),
                    (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        older_bad = run("codex", {"sol": "sol-v1", "astra": "astra-v1", "bogus": ""}, [0, 1, 2],
                        policy_version=ladder.SIXTH_POLICY_VERSION)
        self.assertEqual(ladder.advisor_template([older_bad], "codex"),
                         (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # Case 2: latest (older-policy) run's models cover the full v7 advisor ladder.
        older_full = run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2],
                         policy_version=ladder.SIXTH_POLICY_VERSION)
        self.assertEqual(ladder.advisor_template([older_full], "codex"),
                         ({"sol": "sol-v1", "astra": "astra-v1"}, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # Case 3: older run covering only part of the ladder must not be prefilled.
        older_sol = run("codex", {"sol": "sol-v1"}, [0], policy_version=ladder.SIXTH_POLICY_VERSION)
        self.assertEqual(ladder.advisor_template([older_sol], "codex"),
                         (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(ladder.advisor_template([], "codex"),
                         (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # (2b) Cases 2 and 1 judge the printed models through `ladder.accept`
        # (QA10-A4-advisor, r7exh/F-C1a-1): a level whose track already left a
        # printed id (live view) is left out in both cases -- case 2 falls
        # through to placeholders when every level is left out -- and a
        # retired track is not judged for a revert (case 2 never judges the
        # rung for placeholder steps, so a case-1 rung failure falls through
        # to case 2 with the same models and placeholder steps). Without views the historical coverage checks alone decide
        # (the run-only assertions above). A view mapped to None cannot be
        # proved and is left out.
        retired = dict(platform="codex", role="advisor", tier=None, step=2,
                       model_id="astra-v1", epoch="retired-epoch",
                       policy_version=ladder.SIXTH_POLICY_VERSION,
                       models={"sol": "sol-v1", "astra": "astra-v1"})
        live_revert = (1, {"sol": "sol-v2", "astra": "astra-v2"},
                       {"sol": ["sol-v1", "sol-v2"], "astra": ["astra-v1", "astra-v2"]})
        self.assertEqual(
            ladder.advisor_template([older_full], "codex", advisor_view=live_revert),
            (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(
            ladder.advisor_template([older_full], "codex", advisor_view=("retired", retired)),
            ({"sol": "sol-v1", "astra": "astra-v1"}, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(
            ladder.advisor_template([older_full], "codex", advisor_view=None),
            (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(
            ladder.advisor_template([run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0])], "codex",
                                    advisor_view=live_revert),
            (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # Case 1 with a retired view: the migrated rung (2) is outside the
        # printed steps [0], so no level qualifies in case 1; case 2 then
        # offers the same models with placeholder steps (the rung is never
        # judged for placeholder steps), which `prepare` accepts with every
        # supported rung filled.
        self.assertEqual(
            ladder.advisor_template([run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0])], "codex",
                                    advisor_view=("retired", retired)),
            ({"sol": "sol-v1", "astra": "astra-v1"}, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        self.assertEqual(
            ladder.advisor_template([run("codex", {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2])], "codex",
                                    advisor_view=("retired", retired)),
            ({"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2], "<medium|high|super_high>", "<low|medium|high|super_high>"))
        # (2c) Every printer calls `ladder.accept` (QA10-A4-advisor): cases 1
        # and 2 both route the printed models/steps through the one check. A
        # sentinel that refuses every check must leave both forms with
        # placeholders; without routing through `accept`, the sentinel is
        # never called and both forms still offer a level `prepare` would
        # refuse.
        _real_accept = ladder.accept
        def _refuse_all(*args, **kwargs):
            raise ValueError("accept sentinel refusal")
        try:
            ladder.accept = _refuse_all
            self.assertEqual(ladder.advisor_template(
                [run("codex", {"sol": "sol-v1"}, [0])], "codex"),
                (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
            self.assertEqual(
                ladder.advisor_template([older_full], "codex", advisor_view=live_revert),
                (placeholder, None, "<medium|high|super_high>", "<low|medium|high|super_high>"))
        finally:
            ladder.accept = _real_accept

    def test_latest_executor_ladders_are_exact(self):
        expected = {
            "claude": [("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
                       ("opus", "medium"), ("opus", "high"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")],
            "codex": [("terra", "low"), ("terra", "medium"), ("terra", "high"),
                      ("sol", "medium"), ("sol", "high"), ("sol", "max")],
        }
        for platform, rungs in expected.items():
            for step, pair in enumerate(rungs):
                base = request(platform=platform, step=step)
                base["available_steps"] = list(range(len(rungs)))
                with self.subTest(platform=platform, step=step):
                    result = ladder.recommend(base)
                    self.assertEqual((result["selected_family"], result["selected_effort"]), pair)

    def test_latest_normal_starts_and_preserved_business_exception_floors(self):
        for platform, floors in (("claude", [0, 2, 3, 4]), ("codex", [0, 1, 2, 5])):
            for tier, floor in zip(("low", "medium", "high", "business_doc"), floors):
                base = request(platform=platform, tier=tier, step=floor, scores=[5] * 5)
                base["policy_version"] = "optimal-ultra-ladder-v5"  # business_doc exists through v5
                base["available_steps"] = list(range(6 if platform == "claude" else 7))
                with self.subTest(platform=platform, tier=tier):
                    self.assertEqual(ladder.recommend(base)["selected_step"], floor)

    def test_policy_registry_preserves_old_ordinals_and_rejects_unknown_policy(self):
        previous = {
            "claude": [("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
                       ("sonnet", "xhigh"), ("opus", "low"), ("opus", "medium")],
            "codex": [("luna", "max"), ("sol", "high"), ("sol", "xhigh"), ("sol", "max")],
        }
        for platform, rungs in previous.items():
            for step, expected in enumerate(rungs):
                base = request(platform=platform, step=step)
                base.update(policy_version="optimal-ultra-ladder-v1",
                            available_steps=list(range(len(rungs))))
                result = ladder.recommend(base)
                self.assertEqual((result["selected_family"], result["selected_effort"]), expected)
        for value in (None, "unknown", 2, {}):
            with self.subTest(policy=value), self.assertRaises(ValueError):
                ladder.recommend(request() | {"policy_version": value})

    def test_four_results_do_not_move(self):
        result = ladder.recommend(request(scores=[0, 0, 0, 0]))
        self.assertEqual(result["selected_step"], 0)
        self.assertEqual(result["eligible_count"], 4)
        self.assertEqual(result["average"], None)
        self.assertEqual(result["reason"], "insufficient_evidence")
        self.assertFalse(result["reset_required"])

    def test_five_average_44_escalates(self):
        result = ladder.recommend(request(scores=[4, 4, 4, 5, 5]))
        self.assertEqual(result["selected_step"], 1)
        self.assertEqual(result["average"], 4.4)
        self.assertEqual(result["reason"], "low_performance")
        self.assertTrue(result["reset_required"])

    def test_average_46_stays(self):
        result = ladder.recommend(request(scores=[4, 4, 5, 5, 5]))
        self.assertEqual(result["selected_step"], 0)
        self.assertEqual(result["reason"], "performance_stable")
        self.assertFalse(result["reset_required"])

    def test_five_perfect_moves_down(self):
        result = ladder.recommend(request(step=2, scores=[5] * 5))
        self.assertEqual(result["selected_step"], 1)
        self.assertEqual(result["reason"], "perfect_performance")
        self.assertTrue(result["reset_required"])

    def test_perfect_at_floor_stays(self):
        result = ladder.recommend(request(tier="high", step=2, scores=[5] * 5))
        self.assertEqual(result["selected_step"], 2)
        self.assertEqual(result["reason"], "floor_reached")

    def test_bad_at_ceiling_stays(self):
        result = ladder.recommend(request(step=5, scores=[0] * 5))
        self.assertEqual(result["selected_step"], 5)
        self.assertEqual(result["reason"], "ceiling_reached")
        self.assertFalse(result["reset_required"])

    def test_every_ladder_mapping(self):
        ladders = {
            ("claude", "executor"): [("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"),
                ("sonnet", "high"), ("opus", "medium"), ("opus", "high"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")],
            ("codex", "executor"): [("terra", "low"), ("terra", "medium"), ("terra", "high"),
                ("sol", "medium"), ("sol", "high"), ("sol", "max")],
            ("claude", "advisor"): [("opus", "high"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")],
            ("codex", "advisor"): [("sol", "high"), ("sol", "max"), ("astra", "xhigh")],
        }
        for (platform, role), steps in ladders.items():
            for step, expected in enumerate(steps):
                with self.subTest(platform=platform, role=role, step=step):
                    result = ladder.recommend(request(platform, role, step=step))
                    self.assertEqual((result["selected_family"], result["selected_effort"]), expected)

    def test_executor_floors_and_business_document_floor(self):
        for platform, floors in [("claude", [0, 2, 3, 4]), ("codex", [0, 1, 2, 5])]:
            for tier, floor in zip(["low", "medium", "high", "business_doc"], floors):
                with self.subTest(platform=platform, tier=tier):
                    result = ladder.recommend(dict(request(platform, tier=tier, step=floor, scores=[5] * 5),
                                                   policy_version="optimal-ultra-ladder-v5",
                                                   available_steps=list(range(8 if platform == "claude" else 7))))
                    self.assertEqual(result["selected_step"], floor)
                    if floor:
                        with self.assertRaises(ValueError):
                            ladder.recommend(dict(request(platform, tier=tier, step=floor - 1),
                                                  policy_version="optimal-ultra-ladder-v5",
                                                   available_steps=list(range(8 if platform == "claude" else 7))))

    def test_advisor_has_one_track_without_complexity_and_rejects_supplied_tier(self):
        for platform in ["claude", "codex"]:
            self.assertEqual(ladder.recommend(request(platform, "advisor", None, 1, [5] * 5))["selected_step"], 0)
            for tier in ["low", "medium", "high", "business_doc", "", 1]:
                with self.subTest(platform=platform, tier=tier), self.assertRaises(ValueError):
                    ladder.recommend(request(platform, "advisor", tier))

    def test_exact_track_version_and_epoch_isolation(self):
        base = request(scores=[0] * 4)
        variants = dict(platform="claude", role="advisor", tier="medium", step=1,
                        model_id="actual-model-v2", epoch="previous")
        for key, value in variants.items():
            item = dict(base["assessments"][0], run_id=key)
            item[key] = value
            if key == "role":
                item["tier"] = None
            base["assessments"].append(item)
        result = ladder.recommend(base)
        self.assertEqual(result["eligible_count"], 4)
        self.assertEqual(result["excluded_count"], 6)
        self.assertEqual(result["selected_step"], 0)

    def test_latest_five_by_timestamp_not_array_order(self):
        base = request(scores=[0, 5, 5, 5, 5, 5])
        base["assessments"] = list(reversed(base["assessments"]))
        result = ladder.recommend(base)
        self.assertEqual(result["window_run_ids"], ["run-1", "run-2", "run-3", "run-4", "run-5"])
        self.assertEqual(result["eligible_count"], 6)
        self.assertEqual(result["average"], 5)
        with self.subTest(precision="submicrosecond"):
            self._submicrosecond_timestamps_keep_the_strictly_newest_score()

    def _submicrosecond_timestamps_keep_the_strictly_newest_score(self):
        base = request(scores=[2, 5, 5, 5, 5, 5])
        base["assessments"][0]["timestamp"] = "2026-11-01T01:00:00.0000002+01:00"
        for item in base["assessments"][1:]:
            item["timestamp"] = "2026-11-01T00:00:00.0000001Z"
        result = ladder.recommend(base)
        self.assertEqual(result["window_run_ids"], ["run-2", "run-3", "run-4", "run-5", "run-0"])
        self.assertEqual(result["average"], 4.4)
        self.assertEqual(result["selected_step"], 1)

    def test_timestamp_offsets_normalized_and_ties_preserve_order(self):
        base = request(scores=[0, 1, 2, 3, 4, 5])
        base["assessments"][0]["timestamp"] = "2026-11-01T01:00:00.000000200+01:00"
        for item in base["assessments"][1:]:
            item["timestamp"] = "2026-11-01T00:00:00,0000002Z"
        result = ladder.recommend(base)
        self.assertEqual(result["window_run_ids"], ["run-1", "run-2", "run-3", "run-4", "run-5"])

    def test_unverified_and_each_missing_attribution_excluded(self):
        base = request(scores=[5])
        fields = ["run_id", "timestamp", "platform", "role", "tier", "step", "model_id", "epoch", "score", "verified"]
        for field in fields:
            item = dict(base["assessments"][0], run_id="missing-" + field)
            del item[field]
            base["assessments"].append(item)
        base["assessments"].append(dict(base["assessments"][0], run_id="unverified", verified=False))
        result = ladder.recommend(base)
        self.assertEqual(result["eligible_count"], 1)
        self.assertEqual(result["excluded_count"], 11)

    def test_incomplete_advisor_missing_role_is_excluded_without_inventing_tier(self):
        base = request(role="advisor", scores=[5])
        record = base["assessments"][0]
        del record["role"]
        result = ladder.recommend(base)
        self.assertEqual(result["eligible_count"], 0)
        self.assertEqual(result["excluded_count"], 1)
        self.assertEqual(result["selected_step"], 0)

    def test_explicit_executor_null_tier_remains_invalid(self):
        with self.assertRaises(ValueError):
            ladder.recommend(request(tier=None))

    def test_duplicate_run_ids_rejected_even_on_other_track(self):
        base = request(scores=[5])
        base["assessments"].append(dict(base["assessments"][0], epoch="different"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            ladder.recommend(base)

    def test_invalid_scores_rejected(self):
        for value in [True, False, -1, 6, 4.0, "5", None]:
            with self.subTest(value=value):
                base = request(scores=[value])
                with self.assertRaises(ValueError):
                    ladder.recommend(base)

    def test_invalid_timestamps_rejected(self):
        for value in ["2026-11-01", "2026-11-01T00:00:00", "not-a-date", None, 123]:
            with self.subTest(value=value):
                base = request(scores=[5])
                base["assessments"][0]["timestamp"] = value
                with self.assertRaises(ValueError):
                    ladder.recommend(base)

    def test_malformed_excluded_record_still_rejected(self):
        base = request(scores=[True])
        base["assessments"][0]["epoch"] = "other"
        with self.assertRaises(ValueError):
            ladder.recommend(base)

    def test_invalid_record_types_and_indices_rejected(self):
        for field, value in [("verified", 1), ("step", True), ("step", -1), ("step", 6),
                             ("platform", "other"), ("role", "other"), ("tier", "other"),
                             ("model_id", ""), ("epoch", ""), ("run_id", 1)]:
            with self.subTest(field=field, value=value):
                base = request(scores=[5])
                base["assessments"][0][field] = value
                with self.assertRaises(ValueError):
                    ladder.recommend(base)
        for record in [None, 1, []]:
            base = request()
            base["assessments"].append(record)
            with self.assertRaises(ValueError):
                ladder.recommend(base)

    def test_invalid_request_shapes_and_track_fields_rejected(self):
        for base in [None, [], {}, {"track": {}}, request() | {"assessments": {}},
                     request() | {"track": None}]:
            with self.subTest(base=base), self.assertRaises(ValueError):
                ladder.recommend(base)
        for field, value in [("platform", "other"), ("role", "other"), ("tier", "other"),
                             ("step", True), ("step", -1), ("step", 6),
                             ("model_id", ""), ("epoch", None)]:
            base = request()
            base["track"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                ladder.recommend(base)
        for field in request()["track"]:
            base = request()
            del base["track"][field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                ladder.recommend(base)

    def test_invalid_availability_rejected(self):
        for available in [None, [], [0, 0], [True], [0.0], [-1], [6], "0"]:
            base = request()
            base["available_steps"] = available
            with self.subTest(available=available), self.assertRaises(ValueError):
                ladder.recommend(base)
        base = request()
        del base["available_steps"]
        with self.assertRaises(ValueError):
            ladder.recommend(base)

    def test_availability_skip_up_and_down(self):
        base = request(scores=[0] * 5)
        base["available_steps"] = [3, 0]
        self.assertEqual(ladder.recommend(base)["selected_step"], 3)
        base = request(step=3, scores=[5] * 5)
        base["available_steps"] = [3, 0]
        self.assertEqual(ladder.recommend(base)["selected_step"], 0)

    def test_capability_fallback_precedes_evidence(self):
        base = request(step=1, scores=[5] * 5)
        base["available_steps"] = [0, 3]
        result = ladder.recommend(base)
        self.assertEqual(result["selected_step"], 3)
        self.assertEqual(result["reason"], "capability_fallback")
        self.assertTrue(result["reset_required"])

    def test_no_supported_higher_fallback_rejected(self):
        # QA11-A5-refusal: the refusal names the current rung (family effort)
        # and tells the caller to include that rung or a higher one, while
        # keeping the "no supported higher rung" text existing pins match.
        for step, pair, available in (
                (2, "terra high", [0, 1]),
                (3, "sonnet high", [0, 1])):
            with self.subTest(step=step):
                base = request(platform="codex" if step == 2 else "claude", step=step)
                base["available_steps"] = available
                with self.assertRaises(ValueError) as caught:
                    ladder.recommend(base)
                message = str(caught.exception)
                self.assertIn(f"current rung {step} ({pair}) unavailable", message)
                self.assertIn("no supported higher rung", message)
                self.assertIn(f"; include rung {step} or higher in available_steps "
                              "if the host supports it", message)

    def test_availability_below_floor_does_not_allow_downshift(self):
        base = request(tier="medium", step=2, scores=[5] * 5)
        base["available_steps"] = [0, 2]
        result = ladder.recommend(base)
        self.assertEqual(result["selected_step"], 2)
        self.assertEqual(result["reason"], "floor_reached")

    def test_no_input_mutation_and_repeatable_output(self):
        base = request(scores=[4] * 5)
        original = copy.deepcopy(base)
        first = ladder.recommend(base)
        self.assertEqual(base, original)
        self.assertEqual(ladder.recommend(base), first)

    def test_cli_json_success_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.json"
            path.write_text(json.dumps(request(scores=[4] * 5)), encoding="utf-8")
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(ROOT / "scripts" / "ladder.py"), str(path)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["selected_step"], 1)
            self.assertEqual(result.stderr, "")
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_cli_request_file_with_a_utf8_bom_is_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.json"
            path.write_bytes(b"\xef\xbb\xbf" + json.dumps(request(scores=[4] * 5)).encode("utf-8"))
            result = subprocess.run([sys.executable, str(ROOT / "scripts" / "ladder.py"), str(path)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["selected_step"], 1)

    def test_cli_compact_failure(self):
        for content in ["{", "{}", json.dumps(request(scores=[True]))]:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "bad.json"
                path.write_text(content, encoding="utf-8")
                result = subprocess.run([sys.executable, str(ROOT / "scripts" / "ladder.py"), str(path)],
                                        capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertEqual(len(result.stderr.strip().splitlines()), 1)
                self.assertNotIn("Traceback", result.stderr)

    def test_cli_missing_file_and_argument_fail_cleanly(self):
        for arguments in [[], ["/nonexistent/ladder-request.json"]]:
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, str(ROOT / "scripts" / "ladder.py"), *arguments],
                                        capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_cli_deeply_nested_request_fails_with_one_error_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deep.json"
            path.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
            result = subprocess.run([sys.executable, str(ROOT / "scripts" / "ladder.py"), str(path)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)
            self.assertNotIn("Traceback", result.stderr)

    def test_cl_003_cli_deep_nesting_fails_with_one_error_line_when_the_parser_has_no_depth_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deep.json"
            path.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
            result = run_unlimited_depth(ROOT / "scripts" / "ladder.py", [path])
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(len(result.stderr.strip().splitlines()), 1)
            self.assertTrue(result.stderr.startswith("error: "), result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_module_documents_the_frozen_registry_through_v6(self):
        doc = ladder.__doc__
        self.assertRegex(doc, r"frozen\s+v1-v6\s+registry")
        self.assertRegex(doc, r"Registry\.\s+v1-v6 are frozen for replay")
        self.assertRegex(doc, r"default is\s+optimal-ultra-ladder-v7")
        self.assertIn("default is " + ladder.POLICY_VERSION, doc)
        self.assertNotRegex(doc, r"default is\s+optimal-ultra-ladder-v6\b")
        self.assertNotRegex(doc, r"v6 \(current\)")
        self.assertRegex(doc, r"v3-v7 Advisors")
        self.assertNotRegex(doc, r"v3-v6 Advisors")
        self.assertRegex(doc, r"CONTEXTUAL_ADVISOR_POLICIES:\s+v3, v4, v5, v6, v7")
        self.assertNotRegex(doc, r"CONTEXTUAL_ADVISOR_POLICIES:\s+v3, v4, v5, v6\)")
        self.assertNotRegex(doc, r"frozen\s+v1-v5\s+registry")
        self.assertNotRegex(doc, r"frozen\s+v1-v4")

    def test_timestamp_forms_normalise_to_one_instant_on_every_python(self):
        # fromisoformat differs between Python 3.9 and 3.11+ (offsets without colons, short fractions, comma
        # separators), so the accepted forms are parsed by the module itself and must agree everywhere.
        expected = datetime(2026, 11, 1, 0, 0, 0, tzinfo=timezone.utc)
        for text in ("2026-11-01T00:00:00Z", "2026-11-01T00:00:00+00:00", "2026-11-01T00:00:00+0000",
                     "2026-11-01T00:00:00+00", "2026-11-01 00:00:00Z", "2026-11-01T00:00Z",
                     "2026-11-01T00:00:00,000Z", "2026-11-01T00:00:00.0Z", "2026-11-01T00:00:00.000000Z",
                     "2026-11-01T01:00:00+0100", "2026-11-01T01:00:00+01", "2026-11-01T01:00:00+01:00"):
            with self.subTest(text=text):
                self.assertEqual(ladder._timestamp(text), expected)
        for text, microseconds in (("2026-11-01T00:00:00.5Z", 500000), ("2026-11-01T00:00:00.123Z", 123000),
                                   ("2026-11-01T00:00:00.1234567Z", 123456),
                                   ("2026-11-01T00:00:00.123456789Z", 123456)):
            with self.subTest(text=text):
                self.assertEqual(ladder._timestamp(text), expected.replace(microsecond=microseconds))
        self.assertEqual(ladder._timestamp("2026-11-01T01:00:00+0100").utcoffset(), timedelta(0))

    def test_parse_timestamp_is_the_shared_grammar_and_keeps_the_written_offset(self):
        # performance.py reads its ledger timestamps with this function (R9c): one grammar for both modules.
        parsed = ladder.parse_timestamp("2026-11-01 01:00:00,5+0100")
        self.assertEqual(parsed.isoformat(), "2026-11-01T01:00:00.500000+01:00")
        self.assertEqual(ladder._timestamp("2026-11-01 01:00:00,5+0100"), parsed.astimezone(timezone.utc))
        for text in ("0001-01-01T00:00:00+23:59", "2026-11-01T00:00:00.1234567890Z", "2026-11-01T00:00:00+0175"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "timezone-aware ISO8601"):
                ladder.parse_timestamp(text)

    def test_timestamp_outside_the_accepted_forms_is_rejected_on_every_python(self):
        for text in ("2026-11-01T00:00:00", "2026-11-01", "20261101T000000Z", "2026-11-01T00:00:00z",
                     "2026-11-01T24:00:00Z", "2026-11-01T00:00:00+24:00", "2026-11-01T00:00:00+0160",
                     " 2026-11-01T00:00:00Z", "2026-13-01T00:00:00Z", "2026-11-01T00:00:60Z",
                     "2026-11-01T00:00:00.Z", "2026-11-01T00:00:00+01:00:30", "٢٠٢٦-١١-٠١T00:00:00Z"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "timezone-aware ISO8601"):
                ladder._timestamp(text)

    def test_ladder_exports_the_shared_acceptance_and_history(self):
        # QA02-A1-extract anchor (green-to-green refactor): ladder owns prepare's
        # side-effect-free acceptance check, the migrated-step mapping and the
        # per-family history; performance re-exports the mapping and prepare
        # calls ladder.accept inside its lock before any transition, so the
        # status templates and the dispatch guard can share the one rule
        # without importing performance. No behaviour changes here; every
        # QA01 pin and Keep-green test must pass before and after.
        import tempfile
        from pathlib import Path as _Path
        from unittest.mock import patch as _patch
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
        import performance as _perf
        _perf_ladder = sys.modules.get("ladder")
        self.assertIsNotNone(_perf_ladder, "performance imports the ladder module")
        for name in ("accept", "family_history", "_migrated_step"):
            with self.subTest(export=name):
                self.assertTrue(callable(getattr(ladder, name, None)), name)
        for name, view in (
                ("live revert and unavailable rung", (5, {"sol": "sol-v2"},
                 {"terra": ["terra-v1"], "sol": ["sol-v1", "sol-v2"]})),
                ("live unavailable rung", (5, {"sol": "sol-v2"}, {"sol": ["sol-v2"]}))):
            with self.subTest(view=name):
                with self.assertRaises(ValueError):
                    ladder.accept(view, "executor", "codex", "low",
                                  {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2, 3, 4])
        # An unknown view still refuses a request whose steps reach no rung at
        # or above the tier floor (codex high starts at 2): the fresh-track
        # recommendation prepare runs before any transition.
        with self.assertRaises(ValueError):
            ladder.accept(None, "executor", "codex", "high",
                          {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1])
        retired = dict(platform="codex", role="executor", tier="high", step=5,
                       policy_version=ladder.SIXTH_POLICY_VERSION)
        # Retired exemption (P1): no revert check on the retired source, and
        # v6 sol xhigh (step 5) migrates to v7 sol max (step 5).
        ladder.accept(("retired", retired), "executor", "codex", "high",
                      {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}, list(range(6)))
        ladder.accept("unknown", "executor", "codex", "low",
                      {"terra": "terra-v1", "sol": "sol-v1"}, list(range(6)))
        ladder.accept(None, "executor", "codex", "low",
                      {"terra": "terra-v1", "sol": "sol-v1"}, list(range(6)))
        payloads = [
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id="terra-v0", models={"terra": "terra-v1", "sol": "sol-v1"}),
            dict(platform="codex", role="executor", tier="low", family="sol",
                 model_id="sol-v2", models={"terra": "terra-v2"}),
            dict(platform="codex", role="executor", tier="medium", family="terra",
                 model_id="terra-v9", models={"terra": "terra-v9"}),
            dict(platform="claude", role="executor", tier="low", family="terra",
                 model_id="terra-v8", models={"terra": "terra-v8"}),
        ]
        key = ("codex", "executor", "low")
        self.assertEqual(ladder.family_history(payloads, key, "terra"), ["terra-v1", "terra-v2"])
        self.assertEqual(ladder.family_history(payloads, key, "sol"), ["sol-v1", "sol-v2"])
        # QA02-A1-track-view (r8e0/F-C1b-1): the one current-id rule
        # beside `family_history`. The track's own family's current id
        # is the state track's `model_id` when one is given, else the
        # last scanned row for the key's `model_id`; every other
        # family's current id is its last stored id (`ids[-1]`), even
        # when a family's last own-family row is older -- the
        # `prepare` rule the guard copy disagreed with.
        self.assertTrue(hasattr(ladder, "track_view"), "ladder.track_view")
        self.assertEqual(
            ladder.track_view(payloads, key),
            ({"terra": "terra-v2", "sol": "sol-v2"},
             {"terra": ["terra-v1", "terra-v2"], "sol": ["sol-v1", "sol-v2"]}))
        self.assertEqual(
            ladder.track_view(payloads, key, current={
                "family": "sol", "model_id": "sol-current"}),
            ({"terra": "terra-v2", "sol": "sol-current"},
             {"terra": ["terra-v1", "terra-v2"], "sol": ["sol-v1", "sol-v2"]}))
        diverging = [
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id="terra-v1", models={"terra": "terra-v1", "sol": "sol-v1"}),
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id="terra-v2", models={"terra": "terra-v2", "sol": "sol-v1"}),
            dict(platform="codex", role="executor", tier="low", family="sol",
                 model_id="sol-v1", models={"terra": "terra-v2", "sol": "sol-v1"}),
            dict(platform="codex", role="executor", tier="low", family="sol",
                 model_id="sol-v1", models={"terra": "terra-v3", "sol": "sol-v1"}),
        ]
        self.assertEqual(
            ladder.track_view(diverging, key, current=diverging[-1]),
            ({"sol": "sol-v1", "terra": "terra-v3"},
             {"sol": ["sol-v1", "sol-v1", "sol-v1", "sol-v1"],
              "terra": ["terra-v1", "terra-v2", "terra-v2", "terra-v3"]}))
        # Fail-open: malformed payloads never raise, and a tier it
        # cannot judge comes back empty (left out, never offered).
        self.assertEqual(ladder.track_view([], key), ({}, {}))
        self.assertEqual(ladder.track_view(
            [{"platform": "codex", "role": "executor", "tier": "low",
              "family": "terra", "model_id": 123,
              "models": {"terra": 456, "sol": None}}], key), ({}, {}))
        self.assertEqual(ladder.track_view(
            ({"terra": "terra-v1"}, {"terra": ["terra-v1"]}), key), ({}, {}))
        self.assertEqual(ladder.track_view(None, key), ({}, {}))
        self.assertEqual(ladder.track_view(diverging, None), ({}, {}))
        self.assertEqual(ladder.track_view(
            diverging, key, current={"family": "terra", "model_id": 42}),
            ({"sol": "sol-v1", "terra": "terra-v3"},
             {"sol": ["sol-v1", "sol-v1", "sol-v1", "sol-v1"],
              "terra": ["terra-v1", "terra-v2", "terra-v2", "terra-v3"]}))
        self.assertEqual(ladder.family_history((p for p in payloads), key, "sol"),
                         ["sol-v1", "sol-v2"], "a one-shot payload iterable is consumed once")
        self.assertIs(_perf._migrated_step, _perf_ladder._migrated_step,
                      "performance re-exports the one migration mapping")
        with tempfile.TemporaryDirectory() as tmp:
            root = _Path(tmp)
            engine = _perf.Engine(root, "u1")
            engine.set_enabled("s1", True)
            engine.prepare("s1", "codex", "executor", "low",
                           {"terra": "terra-v1", "sol": "sol-v1"}, list(range(6)))
            before = engine.path.read_bytes()
            def refuse(*args, **kwargs):
                raise ValueError("accept sentinel refusal")
            with _patch.object(_perf_ladder, "accept", refuse):
                with self.assertRaisesRegex(ValueError, "accept sentinel refusal"):
                    engine.prepare("s1", "codex", "executor", "low",
                                   {"terra": "terra-v1", "sol": "sol-v1"}, list(range(6)))
            self.assertEqual(engine.path.read_bytes(), before,
                             "a refused accept writes nothing")

        # QA03-A2-callers structural anchor (r8e0/F-C1b-1, ADV-R9 section
        # 2 A2): the current-id rule lives only in `ladder.track_view`.
        # Neither `performance.py` nor `dispatch_guard.py` may keep its
        # own `else ids[-1]` / `else _ids[-1]` copy (advisor view, status
        # Executor track_views, prepare, and the dead
        # `_refuse_model_revert`), and the dead helper is gone.
        _scripts = Path(__file__).resolve().parents[1] / "skills" / "optimax" / "scripts"
        _offenders = []
        for _name in ("performance.py", "dispatch_guard.py"):
            _text = (_scripts / _name).read_text(encoding="utf-8")
            for _lineno, _line in enumerate(_text.splitlines(), 1):
                if "else ids[-1]" in _line or "else _ids[-1]" in _line:
                    _offenders.append("%s:%d: %s" % (_name, _lineno, _line.strip()))
        self.assertEqual([], _offenders,
                         "a current-id copy remains outside ladder.track_view")
        self.assertIn("track_view(", (_scripts / "performance.py").read_text(encoding="utf-8"))
        self.assertFalse(hasattr(_perf.Engine, "_refuse_model_revert"),
                         "the dead _refuse_model_revert copy is deleted")

        # QA04-A3-docstring (r8emx/F-C1a-1, ADV-R9 section 5): every
        # `performance.<name>` a ladder docstring names exists in
        # performance.py, and `model_revert` names the function `prepare`
        # actually calls (`ladder.accept`, proved above by the sentinel
        # patch) -- not a deleted helper. `_refuse_model_revert` was
        # deleted in QA03, so the stale docstring named nothing.
        import ast as _ast
        import re as _re
        _ladder_tree = _ast.parse((_scripts / "ladder.py").read_text(encoding="utf-8"))
        _performance_tree = _ast.parse((_scripts / "performance.py").read_text(encoding="utf-8"))
        self.assertIn("_ladder_module.accept",
                      (_scripts / "performance.py").read_text(encoding="utf-8"),
                      "prepare calls ladder.accept")
        _performance_names = set()
        for _node in _ast.walk(_performance_tree):
            if isinstance(_node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                _performance_names.add(_node.name)
            elif isinstance(_node, _ast.Assign):
                for _target in _node.targets:
                    if isinstance(_target, _ast.Name):
                        _performance_names.add(_target.id)
        _doc_refs = []
        for _node in _ast.walk(_ladder_tree):
            if isinstance(_node, (_ast.Module, _ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                _doc = _ast.get_docstring(_node) or ""
                for _match in _re.finditer(r"performance\.([A-Za-z_][A-Za-z0-9_]*)", _doc):
                    _doc_refs.append(_match.group(1))
        self.assertIn("_string", _doc_refs,
                      "the scan found the live performance._string doc reference")
        self.assertEqual([], [_name for _name in _doc_refs if _name not in _performance_names],
                         "a ladder docstring names a performance name that does not exist: %r" % (_doc_refs,))
        _revert_doc = ladder.model_revert.__doc__ or ""
        self.assertNotIn("_refuse_model_revert", _revert_doc,
                         "model_revert must not name the deleted helper")
        self.assertIn("`ladder.accept`", _revert_doc,
                      "model_revert must name ladder.accept, the function prepare actually calls")


V4 = "optimal-ultra-ladder-v4"
V5 = "optimal-ultra-ladder-v5"
V6 = "optimal-ultra-ladder-v6"
CLAUDE_V5_EXECUTOR = [("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
                      ("opus", "medium"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")]
CLAUDE_V5_ADVISOR = [("opus", "medium"), ("fable", "medium"), ("opus", "xhigh"), ("fable", "high")]
CODEX_EXECUTOR = [("terra", "low"), ("terra", "medium"), ("terra", "high"),
                  ("sol", "medium"), ("sol", "high"), ("sol", "xhigh"), ("sol", "max")]
CODEX_ADVISOR = [("sol", "xhigh"), ("sol", "max"), ("astra", "max")]


def v5_request(platform="claude", role="executor", tier="high", step=3, scores=(), available=None, **extra):
    base = request(platform, role, tier, step, scores)
    size = {("claude", "executor"): 8, ("codex", "executor"): 7,
            ("claude", "advisor"): 4, ("codex", "advisor"): 3}[(platform, role)]
    base["available_steps"] = list(range(size)) if available is None else available
    base["policy_version"] = V5  # the v5 ladder tests stay pinned to the frozen v5 registry
    base.update(extra)
    return base


class PolicyV5LadderTests(unittest.TestCase):
    def test_policy_identifiers_and_default(self):
        self.assertEqual(ladder.POLICY_VERSION, "optimal-ultra-ladder-v7")
        self.assertEqual(ladder.FIFTH_POLICY_VERSION, V5)
        self.assertEqual(ladder.FOURTH_POLICY_VERSION, V4)
        result = ladder.recommend(v5_request("claude", step=5))
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("fable", "medium"))
        default = v5_request("claude", step=5)
        del default["policy_version"]
        current = ladder.recommend(default)
        self.assertEqual((current["selected_family"], current["selected_effort"]), ("opus", "high"))
        self.assertEqual(ladder.NEXT_POLICY, {
            "optimal-ultra-ladder-v1": "optimal-ultra-ladder-v2", "optimal-ultra-ladder-v2": "optimal-ultra-ladder-v3",
            "optimal-ultra-ladder-v3": V4, V4: V5, V5: V6, V6: "optimal-ultra-ladder-v7"})
        self.assertEqual(ladder.CONTEXTUAL_ADVISOR_POLICIES,
                         {"optimal-ultra-ladder-v3", V4, V5, V6, "optimal-ultra-ladder-v7"})

    def test_v5_ladders_are_exact(self):
        expected = {("claude", "executor"): CLAUDE_V5_EXECUTOR, ("codex", "executor"): CODEX_EXECUTOR,
                    ("claude", "advisor"): CLAUDE_V5_ADVISOR, ("codex", "advisor"): CODEX_ADVISOR}
        ladders, _ = ladder.policy(V5)
        for key, rungs in expected.items():
            self.assertEqual(list(ladders[key]), rungs)
            for step, pair in enumerate(rungs):
                result = ladder.recommend(v5_request(*key, tier=None if key[1] == "advisor" else "low", step=step))
                self.assertEqual((result["selected_family"], result["selected_effort"]), pair)
        self.assertIs(ladders, ladder.policy(V6)[0])

    def test_v5_floors_include_design_and_old_floor_tables_do_not(self):
        _, floors = ladder.policy(V5)
        self.assertEqual(floors, {
            "claude": {"low": 0, "medium": 2, "high": 3, "business_doc": 4, "design": 4},
            "codex": {"low": 0, "medium": 1, "high": 2, "business_doc": 5, "design": 4}})
        self.assertIs(floors, ladder._V5_FLOORS)
        for version in ("optimal-ultra-ladder-v1", "optimal-ultra-ladder-v2", "optimal-ultra-ladder-v3", V4):
            for table in ladder.policy(version)[1].values():
                self.assertNotIn("design", table)

    def test_v4_ladders_and_floors_are_frozen(self):
        ladders, floors = ladder.policy(V4)
        self.assertEqual(list(ladders[("claude", "executor")]), [
            ("haiku", "high"), ("haiku", "xhigh"), ("haiku", "max"), ("sonnet", "high"),
            ("opus", "medium"), ("opus", "high")])
        self.assertEqual(list(ladders[("claude", "advisor")]), [
            ("opus", "medium"), ("opus", "high"), ("opus", "xhigh"), ("opus", "max")])
        self.assertEqual(list(ladders[("codex", "executor")]), CODEX_EXECUTOR)
        self.assertEqual(list(ladders[("codex", "advisor")]), CODEX_ADVISOR)
        self.assertEqual(floors["claude"], {"low": 0, "medium": 2, "high": 3, "business_doc": 4})
        executor = v5_request("claude", step=5, available=list(range(6)), policy_version=V4)
        result = ladder.recommend(executor)
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("opus", "high"))
        advisor = v5_request("claude", "advisor", None, 3, available=list(range(4)),
                             policy_version=V4, advice_level="super_high")
        result = ladder.recommend(advisor)
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("opus", "max"))

    def test_step_7_is_rejected_under_v4_and_accepted_under_v5(self):
        self.assertEqual(ladder.recommend(v5_request("claude", step=7))["selected_step"], 7)
        with self.assertRaises(ValueError):
            ladder.recommend(v5_request("claude", step=7, policy_version=V4))
        with self.assertRaises(ValueError):
            ladder.recommend(v5_request("claude", step=6, policy_version=V4))

    def test_lineage_values(self):
        lineage = ladder.policy_lineage
        self.assertEqual(lineage(V5, "executor", "claude"), "executor-v5")
        self.assertEqual(lineage(V5, "executor", "codex"), "executor-v2")
        self.assertEqual(lineage(V5, "advisor", "claude"), "advisor-v5")
        self.assertEqual(lineage(V5, "advisor", "codex"), "advisor-v3")
        for role in ("executor", "advisor"):
            with self.assertRaises(ValueError):
                lineage(V5, role)
        for version, expected in (("optimal-ultra-ladder-v1", "executor-v1"), ("optimal-ultra-ladder-v2", "executor-v2"),
                                  ("optimal-ultra-ladder-v3", "executor-v2"), (V4, "executor-v2")):
            self.assertEqual(lineage(version, "executor"), expected)
            self.assertEqual(lineage(version, "executor", "claude"), expected)
        self.assertEqual(lineage(V4, "advisor", "claude"), "advisor-v4")
        self.assertEqual(lineage(V4, "advisor", "codex"), "advisor-v3")
        self.assertEqual(lineage("optimal-ultra-ladder-v3", "advisor"), "advisor-v3")
        self.assertEqual(lineage("optimal-ultra-ladder-v2", "advisor"), "advisor-v1")

    def test_claude_advisor_context_floors_v5(self):
        expected = {"medium": ("opus", "medium"), "high": ("fable", "medium"), "super_high": ("opus", "xhigh")}
        for level, pair in expected.items():
            result = ladder.recommend(v5_request("claude", "advisor", None, 0, advice_level=level))
            self.assertEqual((result["selected_family"], result["selected_effort"]), pair, level)
        self.assertEqual(ladder.recommend(v5_request("claude", "advisor", None, 0, advice_level="high"))["reason"],
                         "context_floor_raised")

    def test_claude_advisor_capability_fallback_and_fable_high_ceiling(self):
        base = v5_request("claude", "advisor", None, 1, available=[0, 2, 3], advice_level="high")
        result = ladder.recommend(base)
        self.assertEqual((result["selected_step"], result["reason"]), (2, "capability_fallback"))
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("opus", "xhigh"))
        ceiling = v5_request("claude", "advisor", None, 3, scores=[4] * 5, advice_level="super_high")
        result = ladder.recommend(ceiling)
        self.assertEqual((result["selected_step"], result["reason"]), (3, "ceiling_reached"))
        self.assertEqual((result["selected_family"], result["selected_effort"]), ("fable", "high"))
        climb = v5_request("claude", "advisor", None, 2, scores=[4] * 5, advice_level="super_high")
        self.assertEqual(ladder.recommend(climb)["selected_step"], 3)
        with self.assertRaises(ValueError):
            ladder.recommend(v5_request("claude", "advisor", None, 2, available=[0, 1, 2], advice_level="super_high") |
                             {"track": dict(v5_request("claude", "advisor", None, 3)["track"])})

    def test_claude_high_tier_promotion_path_and_ceiling_7(self):
        path = [(4, 5, ("fable", "medium")), (5, 6, ("opus", "xhigh")), (6, 7, ("fable", "high"))]
        for current, expected, pair in path:
            result = ladder.recommend(v5_request("claude", step=current, scores=[4] * 5))
            self.assertEqual((result["selected_step"], result["reason"]), (expected, "low_performance"))
            self.assertEqual((result["selected_family"], result["selected_effort"]), pair)
        result = ladder.recommend(v5_request("claude", step=7, scores=[0] * 5))
        self.assertEqual((result["selected_step"], result["reason"]), (7, "ceiling_reached"))
        down = ladder.recommend(v5_request("claude", step=6, scores=[5] * 5))
        self.assertEqual(down["selected_step"], 5)

    def test_design_tier_floors_and_separate_track(self):
        for platform, size in (("claude", 8), ("codex", 7)):
            floor = 4
            result = ladder.recommend(v5_request(platform, tier="design", step=floor, scores=[5] * 5))
            self.assertEqual((result["selected_step"], result["reason"]), (floor, "floor_reached"))
            with self.assertRaisesRegex(ValueError, "floor"):
                ladder.recommend(v5_request(platform, tier="design", step=floor - 1))
            self.assertEqual(ladder.recommend(v5_request(platform, tier="design", step=floor,
                                                         available=list(range(floor + 1, size))))["selected_step"],
                             floor + 1)
        self.assertEqual(ladder.recommend(v5_request("codex", tier="design", step=4))["selected_family"], "sol")
        # Evidence for a business_doc track never counts toward a design track.
        base = v5_request("claude", tier="design", step=4, scores=[0] * 5)
        for record in base["assessments"]:
            record["tier"] = "business_doc"
        result = ladder.recommend(base)
        self.assertEqual((result["eligible_count"], result["excluded_count"], result["selected_step"]), (0, 5, 4))

    def test_design_tier_is_a_value_error_not_key_error_under_v1_to_v4(self):
        for version in ("optimal-ultra-ladder-v1", "optimal-ultra-ladder-v2", "optimal-ultra-ladder-v3", V4):
            for platform in ("claude", "codex"):
                base = v5_request(platform, tier="design", step=4, available=[4], policy_version=version)
                with self.subTest(version=version, platform=platform), self.assertRaises(ValueError):
                    ladder.recommend(base)
                # An assessment record is validated even when it would be excluded.
                good = v5_request(platform, tier="low", step=0, available=[0], policy_version=version)
                good["assessments"] = [dict(good["track"], run_id="r", timestamp="2026-11-01T00:00:00+00:00",
                                            score=5, verified=True, tier="design")]
                with self.subTest(version=version, platform=platform, record=True), self.assertRaises(ValueError):
                    ladder.recommend(good)
        with self.assertRaises(ValueError):
            ladder._validate_fields(dict(platform="claude", role="executor", tier="design"),
                                    V4)
        ladder._validate_fields(dict(platform="claude", role="executor", tier="design"),
                                V5)

    def test_migration_step_tables(self):
        self.assertEqual(ladder.V4_TO_V5_STEPS[("claude", "executor")], {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 6})
        self.assertEqual(ladder.V4_TO_V5_STEPS[("claude", "advisor")], {0: 0, 1: 2, 2: 2, 3: 3})
        self.assertNotIn(("codex", "executor"), ladder.V4_TO_V5_STEPS)


if __name__ == "__main__":
    unittest.main()
