"""Policy v5 ledger behaviour: v4-to-v5 adoption, Claude track migration, design tier, frozen v4 and v5 replay.

Historical ledgers end at the policy under test; public prepare and adopt-policy target v7."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import performance
from performance import Engine
import ladder

V1 = "optimal-ultra-ladder-v1"
V2 = "optimal-ultra-ladder-v2"
V3 = "optimal-ultra-ladder-v3"
V4 = "optimal-ultra-ladder-v4"
V5 = "optimal-ultra-ladder-v5"
V6 = "optimal-ultra-ladder-v6"
V7 = "optimal-ultra-ladder-v7"
SESSION = "session-a"
OLD_CLAUDE = {"haiku": "haiku-v1", "sonnet": "sonnet-v1", "opus": "opus-v1"}
CLAUDE = dict(OLD_CLAUDE, fable="fable-v1")
CODEX = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}


class V4Ledger:
    """Hand-built ledger rows as Optimax versions before 0.7.1 wrote them (frozen v4 semantics)."""

    def __init__(self, engine, version=V4):
        self.engine, self.rows, self.version = engine, [], version
        engine._append(self.rows, "metadata", dict(root=str(engine.root), user_id=engine.user,
                                                    policy_version=version))
        engine._append(self.rows, "session", dict(session=SESSION, enabled=True,
                                                   generation="gen-v4", source="explicit"))

    def track(self, platform, role, tier, step, models, available, advice_level="medium", epoch=None):
        payload = self.engine._transition_payload(platform, role, tier, step, models, available,
                                                  "initial", None, self.version, advice_level,
                                                  epoch or f"{platform}-{role}-{tier}-v4")
        self.engine._append(self.rows, "transition", payload)
        return payload

    def launch(self, track, run_id, consultation=None):
        run = dict(track, run_id=run_id, session=SESSION, user_id=self.engine.user,
                   session_generation="gen-v4", mode="direct", policy_version=self.version)
        if consultation is not None:
            run["consultation"] = consultation
        self.engine._append(self.rows, "launch", run)
        return run

    def assess(self, run, score, execution_id):
        request = dict(run_id=run["run_id"], score=score, effective_model_id=run["model_id"],
                       effective_effort=run["effort"], execution_id=execution_id, verified=True)
        attribution = {key: run[key] for key in ("platform", "role", "tier", "step", "model_id", "epoch")}
        attribution.update(run_id=run["run_id"], timestamp="2026-11-20T00:00:00+00:00", score=score,
                           verified=True, policy_version=self.version)
        self.engine._append(self.rows, "assessment", dict(
            request=request, attribution=attribution,
            result=dict(run_id=run["run_id"], eligible=True, exclusions=[], transition=None)))

    def write(self):
        self.engine._commit(self.rows)
        return self.engine.path.read_bytes()


@contextmanager
def historical_v6_writer():
    """Construct v6-ending ledgers with historical write defaults; replay normally outside this scope."""
    recommend = performance.recommend
    transition = Engine._transition

    def historical_recommend(request, **kwargs):
        return recommend(dict({"policy_version": V6}, **request), **kwargs)

    def historical_transition(engine, *args, **kwargs):
        if len(args) < 10:
            kwargs.setdefault("policy_version", V6)
        return transition(engine, *args, **kwargs)

    with patch.multiple(performance, POLICY_VERSION=V6, _FLOORS=ladder.policy(V6)[1],
                        recommend=historical_recommend), patch.object(Engine, "_transition", historical_transition):
        yield


V4_CONSULTATION = dict(required=True, allowed=True, consult=True, advice_level="high", starting_step=1,
                       family="opus", effort="high", purpose="planning", complexity="high", needed=False)


class V5Base(unittest.TestCase):
    historical = True

    def adopt(self):
        with historical_v6_writer():
            return self.engine.adopt_policy()
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.engine = Engine(self.root, "actual-user")

    def events(self):
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            return [dict(row, data=json.loads(row["data"])) for row in csv.DictReader(stream)]

    def write_events(self, rows):
        with self.engine.path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(dict(row, data=json.dumps(row["data"])) for row in rows)

    def prepare(self, platform="claude", role="executor", tier="high", **overrides):
        arguments = dict(session=SESSION, platform=platform, role=role)
        if role == "executor":
            arguments["tier"] = tier
        if platform == "claude":
            arguments.update(models=CLAUDE, available_steps=list(range(8 if role == "executor" else 4)))
        else:
            arguments.update(models=CODEX, available_steps=list(range(7 if role == "executor" else 3)))
        arguments.update(overrides)
        if self.historical:
            with historical_v6_writer():
                return self.engine.prepare(**arguments)
        if "available_steps" not in overrides:
            arguments["available_steps"] = list(range(len(ladder.track_ladder(V7, platform, role, tier))))
        return self.engine.prepare(**arguments)

    def assess(self, run, score=4):
        return self.engine.assess(run["run_id"], score, run["model_id"], run["effort"],
                                  "exec-" + run["run_id"], True)

    def transitions(self):
        return [row["data"] for row in self.events() if row["event_type"] == "transition"]

    def v5_ledger(self):
        if self.historical:
            V4Ledger(self.engine, V6).write()
        else:
            self.engine.set_enabled(SESSION, True)


class FreshV5Tests(V5Base):
    historical = False

    def test_fresh_ledger_and_prepare_use_v7(self):
        self.v5_ledger()
        self.assertEqual(self.events()[0]["data"]["policy_version"], V7)
        run = self.prepare()
        self.assertEqual(run["policy_version"], V7)
        self.assertEqual((run["step"], run["family"], run["effort"]), (3, "sonnet", "high"))
        self.assertEqual(self.engine.adopt_policy(), dict(changed=False, policy_version=V7))

    def test_v7_claude_prepare_needs_a_fable_model_only_while_fable_steps_are_available(self):
        self.v5_ledger()
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "resolve every available family"):
            self.prepare(models=OLD_CLAUDE)
        with self.assertRaisesRegex(ValueError, "resolve every available family"):
            self.prepare(role="advisor", models=OLD_CLAUDE, available_steps=[0, 1, 2, 3])
        self.assertEqual(self.engine.path.read_bytes(), before)
        run = self.prepare(models=OLD_CLAUDE, available_steps=[0, 1, 2, 3, 4, 5, 7])
        self.assertEqual(run["step"], 3)

    def test_v7_transition_storing_fable_medium_at_claude_executor_step_5_is_rejected(self):
        self.v5_ledger()
        run = self.prepare(available_steps=[5])
        self.assertEqual((run["step"], run["family"], run["effort"]), (5, "opus", "high"))
        self.assertEqual(self.engine.status(SESSION)["tracks"][0]["family"], "opus")
        rows = self.events()
        for row in rows:
            if row["event_type"] in ("transition", "launch"):
                row["data"].update(family="fable", effort="medium", model_id=CLAUDE["fable"])
        self.write_events(rows)
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "rung"):
            self.engine.status(SESSION)
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_forged_policy_migrated_without_a_retired_track_is_rejected(self):
        self.v5_ledger()
        self.prepare()
        rows = self.events()
        next(row for row in rows if row["event_type"] == "transition")["data"]["reason"] = "policy_migrated"
        for row in rows:
            if row["event_type"] == "launch":
                row["data"]["reason"] = "policy_migrated"
        self.write_events(rows)
        with self.assertRaises(ValueError):
            self.engine.status(SESSION)


class DesignTierTests(V5Base):
    def test_design_prepares_at_its_floor_with_its_own_track(self):
        self.v5_ledger()
        for platform, family, effort in (("claude", "opus", "medium"), ("codex", "sol", "high")):
            design = self.prepare(platform=platform, tier="design")
            high = self.prepare(platform=platform, tier="high")
            self.assertEqual((design["tier"], design["step"], design["family"], design["effort"]),
                             ("design", 4, family, effort))
            self.assertNotEqual(design["epoch"], high["epoch"])
        tracks = {(t["platform"], t["tier"]) for t in self.engine.status(SESSION)["tracks"]}
        self.assertEqual(tracks, {("claude", "design"), ("claude", "high"),
                                  ("codex", "design"), ("codex", "high")})

    def test_v5_ledger_keeps_separate_design_and_business_doc_tracks_with_their_own_floors(self):
        ledger = V4Ledger(self.engine, V5)
        ledger.track("claude", "executor", "design", 4, CLAUDE, list(range(8)), epoch="claude-design")
        ledger.track("claude", "executor", "business_doc", 4, CLAUDE, list(range(8)), epoch="claude-business")
        ledger.track("codex", "executor", "design", 4, CODEX, list(range(7)), epoch="codex-design")
        ledger.track("codex", "executor", "business_doc", 5, CODEX, list(range(7)), epoch="codex-business")
        before = ledger.write()
        status = self.engine.status(SESSION)
        self.assertEqual(status["policy_version"], V5)
        self.assertEqual({(t["platform"], t["tier"]): t["step"] for t in status["tracks"]},
                         {("claude", "design"): 4, ("claude", "business_doc"): 4,
                          ("codex", "design"): 4, ("codex", "business_doc"): 5})
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_design_evidence_moves_only_the_design_track(self):
        self.v5_ledger()
        high = self.prepare(tier="high")
        for _ in range(5):
            self.assess(self.prepare(tier="design"), score=4)
        tracks = {t["tier"]: t for t in self.engine.status(SESSION)["tracks"]}
        self.assertEqual((tracks["design"]["step"], tracks["design"]["family"], tracks["design"]["effort"]),
                         (5, "fable", "medium"))
        self.assertEqual((tracks["high"]["step"], tracks["high"]["epoch"]), (3, high["epoch"]))
        self.assertEqual(self.transitions()[-1]["reason"], "low_performance")

    def test_invalid_tiers_still_rejected_and_design_is_executor_only(self):
        self.v5_ledger()
        with self.assertRaises(ValueError):
            self.prepare(tier="visual_design")
        with self.assertRaises(ValueError):
            self.engine.prepare(SESSION, "claude", "advisor", "design", CLAUDE, [0, 1, 2, 3])

    def test_design_transition_in_a_v4_ledger_is_rejected_on_replay(self):
        ledger = V4Ledger(self.engine)
        ledger.track("claude", "executor", "design", 4, OLD_CLAUDE, [0, 1, 2, 3, 4, 5])
        before = ledger.write()
        with self.assertRaises(ValueError):
            self.engine.status(SESSION)
        self.assertEqual(self.engine.path.read_bytes(), before)


class AdoptionTests(V5Base):
    def test_skipping_v4_in_an_adoption_row_is_rejected(self):
        ledger = V4Ledger(self.engine, V3)
        self.engine._append(ledger.rows, "policy_adoption", {"from_policy_version": V3, "to_policy_version": V5})
        ledger.write()
        with self.assertRaisesRegex(ValueError, "policy adoption"):
            self.engine.status(SESSION)

    def test_v3_ledger_adopts_through_v7_with_four_ordered_rows_and_is_idempotent(self):
        ledger = V4Ledger(self.engine, V3)
        before = ledger.write()
        self.assertTrue(self.engine.adopt_policy()["changed"])
        rows = self.events()
        self.assertEqual([(r["data"]["from_policy_version"], r["data"]["to_policy_version"])
                          for r in rows if r["event_type"] == "policy_adoption"], [(V3, V4), (V4, V5), (V5, V6), (V6, V7)])
        self.assertTrue(self.engine.path.read_bytes().startswith(before))
        after = self.engine.path.read_bytes()
        self.assertFalse(self.engine.adopt_policy()["changed"])
        self.assertEqual(self.engine.path.read_bytes(), after)
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V7)

    def test_claude_advisor_retired_before_v4_starts_initial_not_migrated(self):
        ledger = V4Ledger(self.engine, V3)
        ledger.track("claude", "advisor", None, 0, OLD_CLAUDE, [0, 1, 2], epoch="v3-advisor")
        ledger.write()
        self.adopt()
        run = self.prepare("claude", "advisor")
        self.assertEqual((run["reason"], run["previous_epoch"], run["step"]), ("initial", None, 0))

    def test_v4_ledger_status_never_adopts(self):
        ledger = V4Ledger(self.engine)
        before = ledger.write()
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V4)
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_codex_tracks_epochs_and_windows_survive_v4_to_v5_without_a_new_transition(self):
        ledger = V4Ledger(self.engine)
        executor = ledger.track("codex", "executor", "low", 0, CODEX, list(range(7)), epoch="codex-exec-v4")
        advisor = ledger.track("codex", "advisor", None, 1, CODEX, [0, 1, 2], advice_level="high", epoch="codex-adv-v4")
        run = ledger.launch(executor, "codex-run-0")
        ledger.assess(run, 4, "codex-exec-0")
        ledger.launch(advisor, "codex-adv-run")
        ledger.write()
        transitions = len(self.transitions())
        launched = self.prepare("codex", "executor", "low")
        self.assertEqual((launched["epoch"], launched["policy_version"]), ("codex-exec-v4", V6))
        self.assertEqual(len(self.transitions()), transitions)
        advised = self.prepare("codex", "advisor", advice_level="high")
        self.assertEqual(advised["epoch"], "codex-adv-v4")
        self.assertEqual(len(self.transitions()), transitions)
        tracks = {(t["platform"], t["role"]): t for t in self.engine.status(SESSION)["tracks"]}
        self.assertEqual(tracks[("codex", "executor")]["eligible_count"], 1)
        self.assertEqual(tracks[("codex", "executor")]["epoch"], "codex-exec-v4")
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V6)

    def test_late_v4_claude_run_is_policy_changed_and_codex_run_stays_eligible(self):
        ledger = V4Ledger(self.engine)
        claude = ledger.launch(ledger.track("claude", "executor", "high", 3, OLD_CLAUDE, [3, 4, 5]), "claude-run")
        codex = ledger.launch(ledger.track("codex", "executor", "low", 0, CODEX, list(range(7))), "codex-run")
        ledger.write()
        self.adopt()
        late = self.assess(claude)
        self.assertEqual((late["eligible"], late["exclusions"], late["transition"]), (False, ["policy_changed"], None))
        self.assertEqual(self.assess(codex)["exclusions"], [])
        self.assertEqual(Engine(self.root, "actual-user").status(SESSION)["policy_version"], V6)

    def test_v4_claude_advisor_consultation_replays_and_prefix_is_byte_identical_after_adoption(self):
        ledger = V4Ledger(self.engine)
        advisor = ledger.track("claude", "advisor", None, 1, OLD_CLAUDE, [0, 1, 2, 3], advice_level="high")
        run = ledger.launch(advisor, "claude-advisor-run", V4_CONSULTATION)
        before = ledger.write()
        status = self.engine.status(SESSION)
        self.assertEqual((status["policy_version"], status["tracks"][0]["family"], status["tracks"][0]["effort"]),
                         (V4, "opus", "high"))
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.adopt()
        self.assertTrue(self.engine.path.read_bytes().startswith(before))
        self.assertEqual(self.engine.status(SESSION)["policy_version"], V6)
        self.assertEqual(self.assess(run)["exclusions"], ["policy_changed"])
        # The stored v4 consultation must not be re-derived with the v5 ladder.
        stored = next(row["data"] for row in self.events() if row["event_type"] == "launch")
        self.assertEqual((stored["consultation"]["family"], stored["consultation"]["effort"]), ("opus", "high"))


class MigrationTests(V5Base):
    def retire(self, platform, role, tier, step, available, advice_level="medium"):
        ledger = V4Ledger(self.engine)
        track = ledger.track(platform, role, tier, step, OLD_CLAUDE, available, advice_level, epoch="retired-epoch")
        ledger.launch(track, "retired-run")
        ledger.write()
        self.assertEqual(self.engine.status(SESSION)["tracks"][0]["step"], step)
        return track

    def test_claude_tracks_migrate_per_the_mapping_tables(self):
        cases = [
            ("executor", "low", 0, [0], None, 0, ("haiku", "high")),
            ("executor", "medium", 2, [2], None, 2, ("haiku", "max")),
            ("executor", "high", 3, [3], None, 3, ("sonnet", "high")),
            ("executor", "high", 4, [4], None, 4, ("opus", "medium")),
            ("executor", "high", 5, [5], None, 6, ("opus", "xhigh")),
            ("advisor", None, 0, [0, 1, 2, 3], "medium", 0, ("opus", "medium")),
            ("advisor", None, 1, [1, 2, 3], "high", 2, ("opus", "xhigh")),
            ("advisor", None, 2, [2, 3], "super_high", 2, ("opus", "xhigh")),
            ("advisor", None, 3, [3], "super_high", 3, ("fable", "high")),
        ]
        for role, tier, old_step, old_available, level, step, rung in cases:
            with self.subTest(role=role, tier=tier, old_step=old_step), tempfile.TemporaryDirectory() as root:
                self.engine = Engine(root, "actual-user")
                self.retire("claude", role, tier, old_step, old_available, level or "medium")
                self.assertTrue(self.adopt()["changed"])
                self.assertEqual(self.engine.status(SESSION)["tracks"], [])
                extra = dict(advice_level=level) if level else {}
                run = self.prepare("claude", role, tier, **extra)
                self.assertEqual((run["step"], (run["family"], run["effort"])), (step, rung))
                self.assertEqual((run["reason"], run["previous_epoch"], run["policy_version"]),
                                 ("policy_migrated", "retired-epoch", V6))
                self.assertNotEqual(run["epoch"], "retired-epoch")
                track = self.engine.status(SESSION)["tracks"][0]
                self.assertEqual((track["eligible_count"], track["window_run_ids"], track["average"]), (0, [], None))
                self.assertEqual(self.transitions()[-1]["reason"], "policy_migrated")
                # Replay accepts the migration, and a second prepare reuses the epoch.
                again = self.prepare("claude", role, tier, **extra)
                self.assertEqual(again["epoch"], run["epoch"])
                self.assertEqual(sum(t["reason"] == "policy_migrated" for t in self.transitions()), 1)

    def test_migration_respects_the_context_floor_and_tier_floor(self):
        self.retire("claude", "advisor", None, 0, [0, 1, 2, 3])
        self.adopt()
        run = self.prepare("claude", "advisor", advice_level="super_high")
        self.assertEqual((run["step"], run["reason"], run["context_floor"]), (2, "policy_migrated", 2))

    def test_unavailable_mapped_rung_moves_up_and_never_down(self):
        self.retire("claude", "executor", "high", 5, [5])
        before = self.engine.path.read_bytes()
        self.adopt()
        run = self.prepare("claude", "executor", "high", available_steps=[0, 1, 2, 3, 4, 5, 7])
        self.assertEqual((run["step"], run["family"], run["effort"], run["reason"]),
                         (7, "fable", "high", "policy_migrated"))
        with tempfile.TemporaryDirectory() as root:
            self.engine = Engine(root, "actual-user")
            self.retire("claude", "executor", "high", 5, [5])
            with self.assertRaises(ValueError):
                self.prepare("claude", "executor", "high", available_steps=[0, 1, 2, 3, 4, 5])
            self.assertEqual(self.engine.status(SESSION)["policy_version"], V4)
        with tempfile.TemporaryDirectory() as root:
            self.engine = Engine(root, "actual-user")
            self.retire("claude", "advisor", None, 1, [1, 2, 3], "high")
            run = self.prepare("claude", "advisor", advice_level="high", available_steps=[0, 1, 3])
            self.assertEqual((run["step"], run["reason"]), (3, "policy_migrated"))
        self.assertTrue(before)

    def test_tier_without_a_retired_track_starts_initial_at_its_floor(self):
        self.retire("claude", "executor", "high", 5, [5])
        self.adopt()
        for tier, step in (("design", 4), ("low", 0)):
            run = self.prepare("claude", "executor", tier)
            self.assertEqual((run["step"], run["reason"], run["previous_epoch"]), (step, "initial", None), tier)
        self.assertEqual(self.prepare("claude", "executor", "high")["reason"], "policy_migrated")
        self.assertEqual(self.prepare("claude", "advisor")["reason"], "initial")

    def test_only_the_first_track_after_retirement_is_policy_migrated(self):
        self.retire("claude", "executor", "high", 5, [5])
        self.adopt()
        first = self.prepare("claude", "executor", "high")
        for _ in range(5):
            self.assess(self.prepare("claude", "executor", "high"), score=4)
        moved = self.transitions()[-1]
        self.assertEqual((moved["reason"], moved["step"], moved["previous_epoch"]), ("low_performance", 7, first["epoch"]))
        self.assertEqual(sum(t["reason"] == "policy_migrated" for t in self.transitions()), 1)
        self.assertEqual(Engine(self.root, "actual-user").status(SESSION)["tracks"][0]["step"], 7)

    def test_forged_policy_migrated_transitions_are_rejected_on_replay(self):
        self.retire("claude", "executor", "high", 5, [5])
        self.adopt()
        self.prepare("claude", "executor", "high")
        pristine = self.engine.path.read_bytes()
        self.assertEqual(self.engine.status(SESSION)["tracks"][0]["step"], 6)

        def migrated(rows):
            return next(row["data"] for row in rows if row["event_type"] == "transition"
                        and row["data"]["reason"] == "policy_migrated")

        def other_step(data):
            data.update(step=7, family="fable", effort="high", model_id=CLAUDE["fable"])

        def lower_step(data):
            data.update(step=3, family="sonnet", effort="high", model_id=CLAUDE["sonnet"])

        forgeries = {
            "higher_step": other_step,
            "lower_step": lower_step,
            "no_previous_epoch": lambda data: data.update(previous_epoch=None),
            "wrong_previous_epoch": lambda data: data.update(previous_epoch="somebody-elses-epoch"),
            "initial_instead": lambda data: data.update(reason="initial"),
            "other_reason": lambda data: data.update(reason="low_performance"),
        }
        for name, forge in forgeries.items():
            with self.subTest(forgery=name):
                self.engine.path.write_bytes(pristine)
                rows = self.events()
                target = migrated(rows)
                forge(target)
                for row in rows:
                    if row["event_type"] == "launch":
                        row["data"].update({k: v for k, v in target.items()
                                            if k in ("step", "family", "effort", "model_id", "reason", "previous_epoch")})
                self.write_events(rows)
                forged = self.engine.path.read_bytes()
                with self.assertRaises(ValueError):
                    self.engine.status(SESSION)
                with self.assertRaises(ValueError):
                    self.prepare("claude", "executor", "high")
                self.assertEqual(self.engine.path.read_bytes(), forged)

    def test_second_policy_migrated_transition_for_the_same_key_is_rejected(self):
        self.retire("claude", "executor", "high", 5, [5])
        self.adopt()
        run = self.prepare("claude", "executor", "high")
        rows = self.events()
        track = dict(next(r["data"] for r in rows if r["event_type"] == "transition"))
        track.update(epoch="fresh-epoch", previous_epoch=run["epoch"])
        self.engine._append(rows, "transition", track)
        self.write_events(rows)
        with self.assertRaises(ValueError):
            self.engine.status(SESSION)


if __name__ == "__main__":
    unittest.main()
