"""Policy v6 ledger behaviour: business_doc merges into design; adoption, migration, replay, routing."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import ladder
import session_policy
from performance import Engine
from test_policy_v5 import (CLAUDE, CODEX, OLD_CLAUDE, SESSION, V1, V2, V3, V4, V4_CONSULTATION, V5,
                            V4Ledger, V5Base)

V6 = "optimal-ultra-ladder-v6"
SCRIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts/performance.py"
CLAUDE_STEPS = list(range(8))
CODEX_STEPS = list(range(7))
MERGE_MESSAGE = "business_doc merged into design in policy v6"


class V6Base(V5Base):
    def v5_ledger(self, version=V5):
        return V4Ledger(self.engine, version)

    def design(self, platform, **overrides):
        return self.prepare(platform=platform, tier="design", **overrides)

    def migrated(self, platform):
        return next(t for t in self.transitions() if t["platform"] == platform and t["tier"] == "design"
                    and t["reason"] == "policy_migrated")


class RegistryTests(unittest.TestCase):
    def test_constants_registry_and_floors(self):
        self.assertEqual(ladder.POLICY_VERSION, V6)
        self.assertEqual(ladder.FIFTH_POLICY_VERSION, V5)
        self.assertEqual(ladder.NEXT_POLICY[V5], V6)
        self.assertIn(V6, ladder.CONTEXTUAL_ADVISOR_POLICIES)
        v5_ladders, v5_floors = ladder.policy(V5)
        v6_ladders, v6_floors = ladder.policy(V6)
        self.assertEqual(v6_ladders, v5_ladders)
        self.assertEqual(v6_floors, {"claude": {"low": 0, "medium": 2, "high": 3, "design": 4},
                                     "codex": {"low": 0, "medium": 1, "high": 2, "design": 4}})
        self.assertEqual(v5_floors["claude"]["business_doc"], 4)
        self.assertEqual(v5_floors["codex"]["business_doc"], 5)
        self.assertIs(v6_floors, ladder._FLOORS)
        self.assertIs(v5_floors, ladder._V5_FLOORS)

    def test_lineages_equal_v5(self):
        for role, platform in (("executor", "claude"), ("executor", "codex"),
                               ("advisor", "claude"), ("advisor", "codex")):
            self.assertEqual(ladder.policy_lineage(V6, role, platform), ladder.policy_lineage(V5, role, platform))
        self.assertEqual(ladder.policy_lineage(V6, "executor", "claude"), "executor-v5")
        self.assertEqual(ladder.policy_lineage(V6, "executor", "codex"), "executor-v2")
        self.assertEqual(ladder.policy_lineage(V6, "advisor", "claude"), "advisor-v5")
        self.assertEqual(ladder.policy_lineage(V6, "advisor", "codex"), "advisor-v3")
        with self.assertRaises(ValueError):
            ladder.policy_lineage(V6, "executor")

    def request(self, platform, tier, step, version):
        return dict(track=dict(platform=platform, role="executor", tier=tier, step=step,
                               model_id="m", epoch="e"),
                    available_steps=list(range(8 if platform == "claude" else 7)),
                    assessments=[], policy_version=version)

    def test_business_doc_is_a_value_error_under_v6_and_still_works_under_v5(self):
        for platform, floor in (("claude", 4), ("codex", 5)):
            self.assertEqual(ladder.recommend(self.request(platform, "business_doc", floor, V5))["selected_step"], floor)
            with self.subTest(platform=platform), self.assertRaisesRegex(ValueError, "not defined"):
                ladder.recommend(self.request(platform, "business_doc", floor, V6))
            self.assertEqual(ladder.recommend(self.request(platform, "design", 4, V6))["selected_step"], 4)
        default = self.request("claude", "business_doc", 4, V6)
        del default["policy_version"]
        with self.assertRaises(ValueError):
            ladder.recommend(default)

    def test_design_and_ordinary_tiers_are_unchanged(self):
        for platform, expected in (("claude", {"low": 0, "medium": 2, "high": 3, "design": 4}),
                                   ("codex", {"low": 0, "medium": 1, "high": 2, "design": 4})):
            for tier, floor in expected.items():
                result = ladder.recommend(self.request(platform, tier, floor, V6))
                self.assertEqual(result["selected_step"], floor)
        self.assertEqual(ladder.recommend(self.request("codex", "design", 4, V6))["selected_effort"], "high")
        self.assertEqual(ladder.recommend(self.request("claude", "design", 4, V6))["selected_family"], "opus")


class RoutingTests(unittest.TestCase):
    def test_business_documents_route_to_design(self):
        for complexity in (None, "low", "medium", "high"):
            self.assertEqual(session_policy.executor_tier(complexity, "business_doc"), "design")
            self.assertEqual(session_policy.executor_tier(complexity, "visual_design"), "design")
        self.assertEqual(session_policy.executor_tier(None, "general"), "medium")
        self.assertEqual(session_policy.executor_tier("high"), "high")
        self.assertEqual(session_policy.WORK_KINDS, ("general", "visual_design", "business_doc"))
        for line in ("business-document", "PDF", "Word", "deck"):
            self.assertIn(line, session_policy.executor_tier.__doc__)


class PrepareTests(V6Base):
    def test_prepare_rejects_business_doc_and_leaves_the_ledger_alone(self):
        self.v5_ledger().write()
        before = self.engine.path.read_bytes()
        for platform, models, steps in (("claude", CLAUDE, CLAUDE_STEPS), ("codex", CODEX, CODEX_STEPS)):
            with self.subTest(platform=platform), self.assertRaisesRegex(ValueError, MERGE_MESSAGE) as caught:
                self.prepare(platform=platform, tier="business_doc", models=models, available_steps=steps)
            self.assertIn("use tier design", str(caught.exception))
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_fresh_ledger_prepares_design_at_the_new_floor(self):
        self.engine.set_enabled(SESSION, True)
        with self.assertRaisesRegex(ValueError, MERGE_MESSAGE):
            self.prepare(tier="business_doc")
        for platform, family, effort in (("claude", "opus", "medium"), ("codex", "sol", "high")):
            run = self.design(platform)
            self.assertEqual((run["tier"], run["step"], run["family"], run["effort"], run["reason"]),
                             ("design", 4, family, effort, "initial"))
        self.assertEqual(self.engine.status(SESSION)["pending_migrations"], [])
        for tier in ("low", "medium", "high"):
            self.assertEqual(self.prepare(tier=tier)["tier"], tier)

    def test_forged_business_doc_transition_in_a_v6_ledger_is_rejected(self):
        ledger = V4Ledger(self.engine, V6)
        ledger.track("claude", "executor", "business_doc", 4, CLAUDE, CLAUDE_STEPS)
        ledger.write()
        with self.assertRaises(ValueError):
            self.engine.status(SESSION)

    def test_v1_to_v6_adoption_chain(self):
        ledger = V4Ledger(self.engine, V1)
        before = ledger.write()
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V1)
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertTrue(self.engine.adopt_policy()["changed"])
        rows = self.events()
        self.assertEqual([(r["data"]["from_policy_version"], r["data"]["to_policy_version"])
                          for r in rows if r["event_type"] == "policy_adoption"],
                         [(V1, V2), (V2, V3), (V3, V4), (V4, V5), (V5, V6)])
        self.assertTrue(self.engine.path.read_bytes().startswith(before))
        after = self.engine.path.read_bytes()
        self.assertFalse(self.engine.adopt_policy()["changed"])
        self.assertEqual(self.engine.path.read_bytes(), after)
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V6)

    def test_skipping_v5_in_an_adoption_row_is_rejected(self):
        ledger = V4Ledger(self.engine, V4)
        self.engine._append(ledger.rows, "policy_adoption", {"from_policy_version": V4, "to_policy_version": V6})
        ledger.write()
        with self.assertRaisesRegex(ValueError, "policy adoption"):
            self.engine.status(SESSION)

    def test_cli_adopts_a_v5_ledger_to_v6(self):
        self.v5_ledger().write()
        command = [sys.executable, str(SCRIPT), "--root", str(self.root), "--user", "actual-user",
                   "--session", SESSION, "adopt-policy"]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         {"changed": True, "policy_version": V6, "root": str(self.engine.root),
                          "user": "actual-user", "user_source": "flag"})  # 0.7.6: every result echoes root and user


class AdoptionAndMigrationTests(V6Base):
    def business_doc_ledger(self, platform, step, epoch="business-epoch", launch=False):
        ledger = self.v5_ledger()
        models = CLAUDE if platform == "claude" else CODEX
        # A single available rung makes an `initial` transition legitimately start above the floor.
        track = ledger.track(platform, "executor", "business_doc", step, models, [step], epoch=epoch)
        if launch:
            ledger.launch(track, "business-run")
        ledger.write()
        return track

    def test_business_doc_tracks_migrate_to_design_with_the_revised_floor_rule(self):
        cases = [  # platform, v5 business_doc step, design step, rung
            ("codex", 5, 4, ("sol", "high")),
            ("codex", 6, 6, ("sol", "max")),
            ("claude", 4, 4, ("opus", "medium")),
            ("claude", 5, 5, ("fable", "medium")),
            ("claude", 6, 6, ("opus", "xhigh")),
            ("claude", 7, 7, ("fable", "high")),
        ]
        for platform, old_step, step, rung in cases:
            with self.subTest(platform=platform, old_step=old_step), tempfile.TemporaryDirectory() as root:
                self.engine = Engine(root, "actual-user")
                self.business_doc_ledger(platform, old_step, launch=True)
                before = self.engine.path.read_bytes()
                self.assertEqual(self.engine.status(SESSION)["tracks"][0]["step"], old_step)
                self.assertTrue(self.engine.adopt_policy()["changed"])
                self.assertTrue(self.engine.path.read_bytes().startswith(before))
                status = self.engine.status(SESSION)
                self.assertEqual((status["policy_version"], status["tracks"]), (V6, []))
                self.assertEqual(status["pending_migrations"], [dict(
                    platform=platform, role="executor", tier="design",
                    from_epoch="business-epoch", from_step=old_step)])
                run = self.design(platform)
                self.assertEqual((run["tier"], run["step"], (run["family"], run["effort"])), ("design", step, rung))
                self.assertEqual((run["reason"], run["previous_epoch"], run["policy_version"]),
                                 ("policy_migrated", "business-epoch", V6))
                self.assertNotEqual(run["epoch"], "business-epoch")
                track = self.engine.status(SESSION)["tracks"][0]
                self.assertEqual((track["tier"], track["eligible_count"], track["window_run_ids"], track["average"]),
                                 ("design", 0, [], None))
                self.assertEqual(self.engine.status(SESSION)["pending_migrations"], [])
                self.assertEqual(self.design(platform)["epoch"], run["epoch"])
                self.assertEqual(sum(t["reason"] == "policy_migrated" for t in self.transitions()), 1)
                self.assertFalse(any(t["tier"] == "business_doc" for t in self.engine.status(SESSION)["tracks"]))
                # The move is a policy migration, not a performance promotion.
                self.assertNotIn(self.transitions()[-1]["reason"], ("low_performance", "perfect_performance"))

    def test_migration_moves_up_when_the_target_rung_is_unavailable_and_never_down(self):
        self.business_doc_ledger("codex", 5)
        run = self.design("codex", available_steps=[5, 6])
        self.assertEqual((run["step"], run["reason"]), (5, "policy_migrated"))
        with tempfile.TemporaryDirectory() as root:
            self.engine = Engine(root, "actual-user")
            self.business_doc_ledger("claude", 7)
            before = self.engine.path.read_bytes()
            with self.assertRaises(ValueError):
                self.design("claude", available_steps=[0, 1, 2, 3, 4, 5, 6])
            self.assertEqual(self.engine.path.read_bytes(), before)

    def test_a_live_design_track_wins_and_the_business_doc_track_is_dropped(self):
        ledger = self.v5_ledger()
        for platform, models, steps in (("claude", CLAUDE, CLAUDE_STEPS), ("codex", CODEX, CODEX_STEPS)):
            ledger.track(platform, "executor", "design", 4, models, steps, epoch=f"{platform}-design")
            ledger.track(platform, "executor", "business_doc", 6, models, [6], epoch=f"{platform}-business")
        ledger.write()
        self.assertTrue(self.engine.adopt_policy()["changed"])
        status = self.engine.status(SESSION)
        self.assertEqual(status["pending_migrations"], [])
        self.assertEqual({(t["platform"], t["tier"]): (t["epoch"], t["step"]) for t in status["tracks"]},
                         {("claude", "design"): ("claude-design", 4), ("codex", "design"): ("codex-design", 4)})
        transitions = len(self.transitions())
        for platform in ("claude", "codex"):
            run = self.design(platform)
            self.assertEqual((run["epoch"], run["step"], run["reason"]), (f"{platform}-design", 4, "initial"))
        self.assertEqual(len(self.transitions()), transitions)

    def test_v4_ledger_adopts_to_v6_in_one_prepare_and_migrates_claude_business_doc_and_advisor(self):
        ledger = V4Ledger(self.engine, V4)
        ledger.track("claude", "executor", "business_doc", 5, OLD_CLAUDE, [5], epoch="v4-claude-business")
        ledger.track("claude", "executor", "high", 3, OLD_CLAUDE, [3], epoch="v4-claude-high")
        ledger.track("claude", "advisor", None, 1, OLD_CLAUDE, [0, 1, 2, 3], advice_level="high", epoch="v4-claude-advisor")
        ledger.track("codex", "executor", "business_doc", 5, CODEX, CODEX_STEPS, epoch="v4-codex-business")
        ledger.write()
        run = self.design("claude")
        self.assertEqual((run["step"], (run["family"], run["effort"]), run["reason"], run["previous_epoch"]),
                         (6, ("opus", "xhigh"), "policy_migrated", "v4-claude-business"))
        self.assertEqual(run["policy_version"], V6)
        self.assertEqual([r["data"]["to_policy_version"] for r in self.events() if r["event_type"] == "policy_adoption"],
                         [V5, V6])
        status = self.engine.status(SESSION)
        self.assertEqual([(m["platform"], m["role"], m["tier"], m["from_epoch"], m["from_step"])
                          for m in status["pending_migrations"]],
                         [("claude", "advisor", None, "v4-claude-advisor", 1),
                          ("claude", "executor", "high", "v4-claude-high", 3),
                          ("codex", "executor", "design", "v4-codex-business", 5)])
        advisor = self.prepare("claude", "advisor", advice_level="high")
        self.assertEqual((advisor["step"], advisor["reason"], advisor["previous_epoch"]),
                         (2, "policy_migrated", "v4-claude-advisor"))
        high = self.prepare("claude", "executor", "high")
        self.assertEqual((high["step"], high["reason"], high["previous_epoch"]),
                         (3, "policy_migrated", "v4-claude-high"))
        self.assertEqual([m["platform"] for m in self.engine.status(SESSION)["pending_migrations"]], ["codex"])
        # The Codex v4 track kept its v4 policy_version; its migration must not need a Claude mapping.
        codex = self.design("codex")
        self.assertEqual((codex["step"], codex["reason"], codex["previous_epoch"]),
                         (4, "policy_migrated", "v4-codex-business"))
        self.assertEqual(self.engine.status(SESSION)["pending_migrations"], [])
        Engine(self.root, "actual-user").status(SESSION)

    def test_v4_claude_business_doc_at_its_floor_starts_at_the_design_floor(self):
        ledger = V4Ledger(self.engine, V4)
        ledger.track("claude", "executor", "business_doc", 4, OLD_CLAUDE, [0, 1, 2, 3, 4, 5], epoch="v4-business")
        ledger.write()
        run = self.design("claude")
        self.assertEqual((run["step"], run["reason"]), (4, "policy_migrated"))

    def test_pending_v4_retirement_survives_v5_to_v6_when_adopted_in_separate_prepares(self):
        ledger = V4Ledger(self.engine, V4)
        ledger.track("claude", "executor", "high", 5, OLD_CLAUDE, [5], epoch="v4-claude-high")
        ledger.write()
        self.engine.adopt_policy()
        self.assertEqual(self.engine.status(SESSION)["pending_migrations"][0]["from_epoch"], "v4-claude-high")
        high = self.prepare("claude", "executor", "high")
        self.assertEqual((high["step"], high["reason"]), (6, "policy_migrated"))

    def test_strict_replay_of_a_migrated_ledger(self):
        for platform, old_step in (("claude", 6), ("codex", 5)):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as root:
                self.engine = Engine(root, "actual-user")
                self.business_doc_ledger(platform, old_step)
                run = self.design(platform)
                replayed = Engine(root, "actual-user").status(SESSION)["tracks"][0]
                self.assertEqual((replayed["tier"], replayed["epoch"], replayed["reason"]),
                                 ("design", run["epoch"], "policy_migrated"))
        # A launch-and-assess cycle on a migrated track also replays, and moves it normally.
        self.engine = Engine(self.root, "actual-user")
        self.business_doc_ledger("claude", 4)
        for _ in range(5):
            self.assess(self.design("claude"), score=4)
        track = Engine(self.root, "actual-user").status(SESSION)["tracks"][0]
        self.assertEqual((track["tier"], track["step"], track["reason"]), ("design", 5, "low_performance"))

    def test_tampered_migrated_steps_are_rejected_on_replay(self):
        cases = {"codex": (5, 4, {"identity_step": 5, "higher": 6, "lower": 3}),
                 "claude": (7, 7, {"lower": 6, "other_rung": 5})}
        for platform, (old_step, expected, forged_steps) in cases.items():
            for name, forged in forged_steps.items():
                with self.subTest(platform=platform, forgery=name), tempfile.TemporaryDirectory() as root:
                    self.engine = Engine(root, "actual-user")
                    self.business_doc_ledger(platform, old_step)
                    self.design(platform)
                    pristine = self.engine.path.read_bytes()
                    self.assertEqual(self.engine.status(SESSION)["tracks"][0]["step"], expected)
                    models = CLAUDE if platform == "claude" else CODEX
                    ladders, _ = ladder.policy(V6)
                    family, effort = ladders[(platform, "executor")][forged]
                    rows = self.events()
                    for row in rows:
                        if row["event_type"] in ("transition", "launch") and row["data"].get("reason") == "policy_migrated":
                            row["data"].update(step=forged, family=family, effort=effort, model_id=models[family])
                    self.write_events(rows)
                    tampered = self.engine.path.read_bytes()
                    with self.assertRaises(ValueError):
                        self.engine.status(SESSION)
                    with self.assertRaises(ValueError):
                        self.design(platform)
                    self.assertEqual(self.engine.path.read_bytes(), tampered)
                    self.assertNotEqual(tampered, pristine)

    def test_other_forgeries_of_the_migrated_transition_are_rejected(self):
        self.business_doc_ledger("codex", 5)
        self.design("codex")
        pristine = self.engine.path.read_bytes()
        forgeries = {
            "initial_instead": lambda data: data.update(reason="initial"),
            "no_previous_epoch": lambda data: data.update(previous_epoch=None),
            "wrong_previous_epoch": lambda data: data.update(previous_epoch="somebody-elses-epoch"),
        }
        for name, forge in forgeries.items():
            with self.subTest(forgery=name):
                self.engine.path.write_bytes(pristine)
                rows = self.events()
                for row in rows:
                    if row["event_type"] in ("transition", "launch") and row["data"].get("tier") == "design":
                        forge(row["data"])
                self.write_events(rows)
                with self.assertRaises(ValueError):
                    self.engine.status(SESSION)

    def test_a_second_migrated_design_transition_is_rejected(self):
        self.business_doc_ledger("codex", 6)
        run = self.design("codex")
        rows = self.events()
        track = dict(next(r["data"] for r in rows if r["event_type"] == "transition" and r["data"]["tier"] == "design"))
        track.update(epoch="fresh-epoch", previous_epoch=run["epoch"])
        self.engine._append(rows, "transition", track)
        self.write_events(rows)
        with self.assertRaises(ValueError):
            self.engine.status(SESSION)


class AssessmentTests(V6Base):
    def test_business_doc_run_assessed_after_adoption_is_policy_changed_while_earlier_rows_replay(self):
        ledger = self.v5_ledger()
        business = ledger.track("claude", "executor", "business_doc", 4, CLAUDE, CLAUDE_STEPS, epoch="business-epoch")
        high = ledger.track("claude", "executor", "high", 3, CLAUDE, CLAUDE_STEPS, epoch="high-epoch")
        assessed = ledger.launch(business, "business-assessed")
        ledger.assess(assessed, 5, "exec-assessed")
        pending = ledger.launch(business, "business-pending")
        survivor = ledger.launch(high, "high-pending")
        before = ledger.write()
        self.assertEqual(self.engine.status(SESSION)["tracks"][0]["eligible_count"], 1)
        self.assertTrue(self.engine.adopt_policy()["changed"])
        self.assertTrue(self.engine.path.read_bytes().startswith(before))
        late = self.assess(pending)
        self.assertEqual((late["eligible"], late["exclusions"], late["transition"]), (False, ["policy_changed"], None))
        # Same-lineage v5 runs of a tier v6 still defines stay eligible.
        ok = self.assess(survivor)
        self.assertEqual((ok["eligible"], ok["exclusions"]), (True, []))
        fresh = Engine(self.root, "actual-user")
        status = fresh.status(SESSION)
        self.assertEqual(status["policy_version"], V6)
        self.assertEqual({t["tier"]: t["eligible_count"] for t in status["tracks"]}, {"high": 1})
        self.assertEqual(self.assess(pending), late)

    def test_v4_claude_business_doc_run_gets_policy_changed_exactly_once(self):
        ledger = V4Ledger(self.engine, V4)
        track = ledger.track("claude", "executor", "business_doc", 4, OLD_CLAUDE, [0, 1, 2, 3, 4, 5], epoch="v4-business")
        run = ledger.launch(track, "v4-business-run")
        ledger.write()
        self.engine.adopt_policy()
        self.assertEqual(self.assess(run)["exclusions"], ["policy_changed"])

    def test_exclusion_order_is_stable(self):
        ledger = self.v5_ledger()
        track = ledger.track("claude", "executor", "business_doc", 4, CLAUDE, CLAUDE_STEPS)
        run = ledger.launch(track, "business-run")
        ledger.write()
        self.engine.adopt_policy()
        result = self.engine.assess(run["run_id"], 4, "other-model", run["effort"], "exec-1", False)
        self.assertEqual(result["exclusions"], ["unverified", "policy_changed", "receipt_mismatch"])
        self.assertEqual(Engine(self.root, "actual-user").status(SESSION)["policy_version"], V6)

    def test_codex_business_doc_run_after_adoption_is_excluded_too(self):
        ledger = self.v5_ledger()
        track = ledger.track("codex", "executor", "business_doc", 5, CODEX, CODEX_STEPS)
        run = ledger.launch(track, "codex-business-run")
        ledger.write()
        self.engine.adopt_policy()
        self.assertEqual(self.assess(run)["exclusions"], ["policy_changed"])


class StatusTests(V6Base):
    def test_pending_migrations_are_sorted_and_cleared_by_prepare(self):
        ledger = V4Ledger(self.engine, V4)
        ledger.track("claude", "executor", "medium", 2, OLD_CLAUDE, [0, 1, 2, 3, 4, 5], epoch="m-epoch")
        ledger.track("claude", "executor", "business_doc", 4, OLD_CLAUDE, [0, 1, 2, 3, 4, 5], epoch="b-epoch")
        ledger.track("claude", "advisor", None, 0, OLD_CLAUDE, [0, 1, 2, 3], epoch="a-epoch")
        ledger.write()
        self.assertEqual(self.engine.status(SESSION)["pending_migrations"], [])
        self.engine.adopt_policy()
        self.assertEqual(self.engine.status(SESSION)["pending_migrations"], [
            dict(platform="claude", role="advisor", tier=None, from_epoch="a-epoch", from_step=0),
            dict(platform="claude", role="executor", tier="design", from_epoch="b-epoch", from_step=4),
            dict(platform="claude", role="executor", tier="medium", from_epoch="m-epoch", from_step=2),
        ])
        self.design("claude")
        self.assertEqual([m["tier"] for m in self.engine.status(SESSION)["pending_migrations"]], [None, "medium"])


if __name__ == "__main__":
    unittest.main()
