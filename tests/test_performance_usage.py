"""0.7.7 W4/W5 in performance.py: usage capture at assess, run budgets, the 50-run gate and `status` usage.

The usage sidecar is local state beside the activation record; the ledger never gains an event type or column.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import performance  # noqa: E402
from performance import Engine  # noqa: E402
import settings_check  # noqa: E402
import usage_cost  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts" / "performance.py"
CLAUDE = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
          "fable": "claude-fable-5-2"}
CODEX = {"terra": "terra-v1", "sol": "sol-v1"}
LINE = ("Turn budget: %s turns (~%s tokens). At about 80%% of it, stop and write a handoff report "
        "(done, not done, next step).")


def transcript(path, requests=1, prompts=1, per_request=None):
    per_request = per_request or {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 1000}
    records = [{"type": "user", "message": {"role": "user", "content": "go"}} for _ in range(prompts)]
    for n in range(requests):
        records.append({"type": "assistant", "message": {"id": "m%d" % n, "model": "claude-opus-5-5",
                                                         "role": "assistant", "content": [],
                                                         "usage": per_request}})
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def observation(run_id, total, requests, platform="claude", role="executor", tier="high", status="ok",
                cost=1.0, session="s1", when=None, **budgets):
    tokens = dict.fromkeys(usage_cost.TOKEN_NAMES, 0)
    tokens["cache_read"] = total
    return {**budgets, "schema": "observation-1", "run_id": run_id, "tokens": tokens, "requests": requests,
            "cost_usd": cost if status == "ok" else None, "price_table": usage_cost.PRICE_TABLE_VERSION,
            "status": status, "reason": None, "platform": platform, "role": role, "tier": tier,
            "session": session, "recorded_at": (when or datetime.now(timezone.utc)).isoformat()}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.engine = Engine(self.root, "alice")
        self.engine.set_enabled("s1", True)
        self.sidecar = performance.usage_sidecar_path(self.root)

    def prepare(self, tier="high", platform="claude", **extra):
        models, steps = (CLAUDE, list(range(6))) if platform == "claude" else (CODEX, list(range(7)))
        return self.engine.prepare("s1", platform, "executor", tier, models, steps, **extra)

    def assess(self, run, **extra):
        return self.engine.assess(run["run_id"], 4, run["model_id"], run["effort"], "exec-" + run["run_id"],
                                  True, **extra)

    def seed(self, records):
        for record in records:
            usage_cost.append_sidecar(self.sidecar, record)


class SidecarPathTest(Base):
    def test_outside_git_the_sidecar_is_under_dot_optimax_and_ignored(self):
        self.assertEqual(self.sidecar, self.root.resolve() / ".optimax" / "usage.local.jsonl")
        run = self.prepare()
        self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        self.assertTrue(self.sidecar.is_file())
        self.assertIn("usage*.jsonl", (self.root / ".optimax" / ".gitignore").read_text().splitlines())

    def test_a_gitignore_that_cannot_be_updated_keeps_the_sidecar_unwritten(self):
        directory = self.root / ".optimax"
        directory.mkdir()
        target = self.root / "elsewhere"
        target.write_text("", encoding="utf-8")
        os.symlink(target, directory / ".gitignore")
        run = self.prepare()
        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        self.assertTrue(result["eligible"])  # the assessment itself is recorded
        observation_ = result["usage_observation"]
        self.assertEqual(observation_["status"], "not_recorded")
        self.assertIn("symlink", observation_["reason"])
        self.assertFalse(self.sidecar.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "")

    def test_in_a_git_checkout_the_sidecar_is_inside_dot_git(self):
        (self.root / ".git").mkdir()
        self.assertEqual(performance.usage_sidecar_path(self.root),
                         self.root.resolve() / ".git" / "optimax" / "usage.local.jsonl")


    def test_a_symlinked_sidecar_directory_is_refused_and_nothing_is_written(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, self.root / ".optimax")
        with self.assertRaises(ValueError):
            performance.usage_sidecar_path(self.root)
        run = self.prepare()
        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        self.assertTrue(result["eligible"])
        self.assertEqual(result["usage_observation"]["status"], "error")
        self.assertEqual(list(elsewhere.iterdir()), [])
        self.assertIn("error", self.engine.status("s1")["usage"])

    def test_the_tail_read_refuses_a_symlinked_sidecar(self):
        real = self.root / "real.jsonl"
        usage_cost.append_sidecar(real, observation("r", 1, 1))
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(real, self.sidecar)
        self.assertEqual(performance._read_usage_tail(self.sidecar)[0], [])
        self.assertEqual(len(performance._read_usage_tail(real)[0]), 1)


class BudgetTest(Base):
    def test_tier_table(self):
        table = performance.TIER_BUDGETS
        self.assertEqual(table["low"], (40, 1_500_000))
        self.assertEqual(table["medium"], (80, 4_000_000))
        self.assertEqual(table["high"], (120, 8_000_000))
        self.assertEqual(table["super_high"], (160, 12_000_000))
        self.assertEqual(table["design"], table["high"])
        self.assertEqual(table["advisor"], (40, 2_000_000))

    def test_prepare_carries_tier_default_budgets_and_the_brief_line(self):
        run = self.prepare("high")
        self.assertEqual((run["turn_budget"], run["token_budget"]), (120, 8_000_000))
        self.assertEqual(run["budget_source"], "tier_default")
        self.assertEqual(run["brief_budget_line"], LINE % (120, "8M"))
        low = self.prepare("low")
        self.assertEqual(low["brief_budget_line"], LINE % (40, "1.5M"))

    def test_advisor_budget(self):
        run = self.engine.prepare("s1", "claude", "advisor", None, CLAUDE, list(range(4)))
        self.assertEqual((run["turn_budget"], run["token_budget"]), (40, 2_000_000))

    def test_budget_fields_are_not_stored_in_the_ledger(self):
        self.prepare()
        text = self.engine.path.read_text(encoding="utf-8")
        self.assertNotIn("turn_budget", text)
        self.assertNotIn("brief_budget_line", text)

    def test_p75_needs_five_matching_observations(self):
        self.seed([observation("r%d" % n, 9_000_000 + n * 1_000_000, 100 + n * 10) for n in range(4)])
        self.seed([observation("x%d" % n, 1, 1, platform="codex") for n in range(3)])
        self.seed([observation("u%d" % n, 1, 1, status="unknown") for n in range(3)])
        self.assertEqual(self.prepare()["budget_source"], "tier_default")
        self.seed([observation("r4", 13_000_000, 150)])
        run = self.prepare()
        self.assertEqual(run["budget_source"], "p75")
        self.assertEqual(run["budget_observations"], 5)
        self.assertEqual((run["turn_budget"], run["token_budget"]), (130, 12_000_000))
        self.assertEqual(run["brief_budget_line"], LINE % (130, "12M"))

    def test_budget_uses_only_the_last_observation_per_run(self):
        self.seed([observation("r0", 12_000_000, 190)] +
                  [observation("r%d" % n, 8_000_000, 60 + n * 10) for n in range(1, 4)])
        self.seed([observation("r0", 8_000_000, 65)])
        self.assertEqual(self.prepare()["budget_source"], "tier_default")

        self.seed([observation("r4", 8_000_000, 100)])
        run = self.prepare()
        self.assertEqual((run["budget_source"], run["budget_observations"], run["turn_budget"]), ("p75", 5, 90))

    def test_measured_pi_runs_inform_p75_without_a_cost(self):
        receipt = self.root / "pi.jsonl"
        records = [{"type": "session"}] + [
            {"type": "message", "message": {"role": "assistant", "usage": {"cacheRead": 40_000}}}
            for _ in range(25)]
        receipt.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        self.seed([dict(observation("no-tokens", 0, 99, tier="low", status="unknown"), reason=usage_cost.PI_REASON),
                   dict(observation("no-requests", 900_000, 0, tier="low", status="unknown"),
                        reason=usage_cost.PI_REASON)])
        for _ in range(5):
            result = self.assess(self.prepare("low"), usage=str(receipt))["usage_observation"]
            self.assertEqual((result["status"], result["reason"]), ("unknown", usage_cost.PI_REASON))
            self.assertIsNone(result["cost_usd"])

        run = self.prepare("low")

        self.assertEqual(run["budget_source"], "p75")
        self.assertEqual(run["budget_observations"], 5)
        self.assertEqual((run["turn_budget"], run["token_budget"]), (25, 1_000_000))

    def test_p75_is_clamped_to_half_and_double_the_default(self):
        self.seed([observation("r%d" % n, 100, 2) for n in range(5)])
        run = self.prepare("high")
        self.assertEqual((run["turn_budget"], run["token_budget"]), (60, 4_000_000))
        self.seed([observation("b%d" % n, 90_000_000, 900, tier="low") for n in range(5)])
        low = self.prepare("low")
        self.assertEqual((low["turn_budget"], low["token_budget"]), (80, 3_000_000))

    def test_runs_capped_at_eighty_percent_of_their_budget_hold_it_steady(self):
        # F1-2: helpers obey the 80% handoff rule, so their observed requests sit at about 80% of the budget. Such a
        # run is censored and counts at its recorded budget; without that each p75 is lower and the budget ratchets.
        for n in range(20):
            run = self.prepare("high")
            turns, tokens = run["turn_budget"], run["token_budget"]
            self.seed([observation("c%d" % n, int(tokens * 0.8), int(turns * 0.8), turn_budget=turns,
                                   token_budget=tokens)])
        run = self.prepare("high")
        self.assertEqual(run["budget_source"], "p75")
        self.assertEqual((run["turn_budget"], run["token_budget"]), (120, 8_000_000))

    def test_only_runs_that_reached_eighty_percent_count_at_their_budget(self):
        # Below 80% of its own budget a run is observed; a run with no recorded budget is observed too.
        self.seed([observation("o%d" % n, 2_000_000, 50, turn_budget=120, token_budget=8_000_000) for n in range(3)])
        self.seed([observation("c%d" % n, 6_400_000, 96, turn_budget=100, token_budget=7_000_000) for n in range(2)])
        run = self.prepare("high")  # observed 50,50,50 and censored 100,100: p75 100; tokens 2M x3, 7M x2: p75 7M
        self.assertEqual((run["turn_budget"], run["token_budget"]), (100, 7_000_000))
        self.seed([observation("n%d" % n, 1_000_000, 30) for n in range(5)])
        run = self.prepare("high")  # ten observations: 30 x5, 50 x3, 100 x2; p75 (8th) 50
        self.assertEqual((run["turn_budget"], run["token_budget"]), (60, 4_000_000))

    def test_five_over_budget_runs_raise_p75(self):
        self.seed([observation("r%d" % n, 9_000_000 + n * 500_000, 130 + n * 5,
                               turn_budget=120, token_budget=8_000_000) for n in range(5)])

        run = self.prepare("high")

        self.assertEqual(run["budget_source"], "p75")
        self.assertEqual((run["turn_budget"], run["token_budget"]), (145, 10_500_000))

    def test_token_text_never_prints_a_thousand_k(self):
        self.assertEqual(performance._token_text(999_999), "1M")
        self.assertEqual(performance._token_text(999_400), "999k")
        self.assertEqual(performance._token_text(1_500_000), "1.5M")

    def test_the_turn_budget_never_passes_the_agents_max_turns(self):
        self.assertEqual(performance.AGENT_MAX_TURNS, 200)
        self.seed([observation("r%d" % n, 100, 900) for n in range(5)])
        run = self.prepare("high")  # p75 900 turns, 2x the default is 240: capped at maxTurns
        self.assertEqual(run["turn_budget"], 200)
        self.assertEqual(run["brief_budget_line"], LINE % (200, "4M"))

    def test_assess_records_the_budget_prepare_briefed(self):
        self.seed([observation("r%d" % n, 9_000_000 + n * 1_000_000, 100 + n * 10) for n in range(4)])
        run = self.prepare("high")
        self.assertEqual(run["budget_source"], "tier_default")
        self.seed([observation("r4", 13_000_000, 150)])  # a 5th observation after prepare would switch to p75
        self.assertEqual(self.prepare("high")["budget_source"], "p75")
        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl", requests=125)))
        record = usage_cost.read_sidecar(self.sidecar)[-1]
        self.assertEqual((record["turn_budget"], record["token_budget"]), (run["turn_budget"], run["token_budget"]))
        self.assertEqual(result["usage_observation"]["turn_budget"], run["turn_budget"])
        self.assertIs(record["over_budget"], True)  # 125 > the briefed 120, not > the later p75 of 130

    def test_unreadable_sidecar_falls_back_to_defaults(self):
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        self.sidecar.mkdir()
        run = self.prepare()
        self.assertEqual(run["budget_source"], "tier_default")


class CaptureTest(Base):
    def records(self):
        return usage_cost.read_sidecar(self.sidecar)

    def test_claude_receipt_transcript_is_recorded(self):
        run = self.prepare("high")
        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl", requests=3)))
        [record] = self.records()
        self.assertEqual(record["run_id"], run["run_id"])
        self.assertEqual(record["status"], "ok")
        self.assertEqual(record["requests"], 3)
        self.assertGreater(record["cost_usd"], 0)
        for key, value in (("platform", "claude"), ("role", "executor"), ("tier", "high"),
                           ("model_id", run["model_id"]), ("session", "s1"), ("source", "claude"),
                           ("turn_budget", 120), ("token_budget", 8_000_000), ("over_budget", False)):
            self.assertEqual(record[key], value, key)
        self.assertIn("recorded_at", record)
        self.assertEqual(result["usage_observation"]["status"], "ok")
        self.assertEqual(result["usage_observation"]["sidecar"], str(self.sidecar))
        self.assertTrue(result["eligible"])

    def test_missing_transcript_is_unknown_never_zero(self):
        run = self.prepare()
        result = self.assess(run, usage=str(self.root / "absent.jsonl"))
        [record] = self.records()
        self.assertEqual(record["status"], "unknown")
        self.assertIsNone(record["cost_usd"])
        self.assertIsNone(record["over_budget"])
        self.assertEqual(result["usage_observation"]["status"], "unknown")

    def test_resumed_transcript_is_unknown(self):
        run = self.prepare()
        self.assess(run, usage=str(transcript(self.root / "t.jsonl", prompts=2)))
        [record] = self.records()
        self.assertEqual(record["status"], "unknown")
        self.assertIn("resumed", record["reason"])
        self.assertIsNone(record["over_budget"])

    def test_over_budget_on_requests(self):
        run = self.prepare("low")
        self.assess(run, usage=str(transcript(self.root / "t.jsonl", requests=41)))
        self.assertIs(self.records()[0]["over_budget"], True)

    def test_over_budget_on_tokens_past_one_and_a_half_times(self):
        run = self.prepare("low")
        big = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 2_250_001}
        self.assess(run, usage=str(transcript(self.root / "t.jsonl", per_request=big)))
        self.assertIs(self.records()[0]["over_budget"], True)
        run = self.prepare("low")
        exact = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 2_250_000}
        self.assess(run, usage=str(transcript(self.root / "u.jsonl", per_request=exact)))
        self.assertIs(self.records()[1]["over_budget"], False)

    def test_over_budget_does_not_change_scoring(self):
        run = self.prepare("low")
        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl", requests=41)))
        self.assertTrue(result["eligible"])
        self.assertEqual(result["exclusions"], [])

    def test_codex_run_records_unknown_without_cost(self):
        run = self.prepare("low", platform="codex")
        path = self.root / "rollout.jsonl"
        path.write_text(json.dumps({"type": "session_meta", "payload": {}}) + "\n", encoding="utf-8")
        self.assess(run, usage=str(path))
        [record] = self.records()
        self.assertEqual((record["status"], record["source"], record["platform"]), ("unknown", "codex", "codex"))
        self.assertIsNone(record["cost_usd"])

    def test_capture_failure_never_fails_assess(self):
        run = self.prepare()
        with patch.object(usage_cost, "summarize_usage_file", side_effect=RuntimeError("boom")):
            result = self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        self.assertTrue(result["eligible"])
        self.assertEqual(result["usage_observation"]["status"], "error")
        self.assertIn("boom", result["usage_observation"]["error"])
        self.assertIn(run["run_id"], self.engine.status("s1")["tracks"][0]["window_run_ids"])

    def test_unwritable_sidecar_never_fails_assess(self):
        run = self.prepare()
        with patch.object(usage_cost, "append_sidecar", side_effect=OSError("read-only")):
            result = self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        self.assertEqual(result["usage_observation"]["status"], "error")
        self.assertTrue(result["eligible"])

    def test_bad_usage_value_is_reported_not_raised(self):
        run = self.prepare()
        result = self.assess(run, usage=7)
        self.assertEqual(result["usage_observation"]["status"], "error")

    def test_without_usage_the_shape_is_unchanged_and_nothing_is_written(self):
        run = self.prepare()
        result = self.assess(run)
        self.assertEqual(set(result), {"run_id", "eligible", "exclusions", "transition"})
        self.assertFalse(self.sidecar.exists())

    def test_replayed_assess_captures_usage_missing_from_first_assess(self):
        run = self.prepare()
        original = self.assess(run)
        ledger = self.engine.path.read_bytes()

        result = self.assess(run, usage=str(transcript(self.root / "t.jsonl", requests=3)))

        self.assertIn("usage_observation", result)
        self.assertEqual(result.pop("usage_observation")["status"], "ok")
        self.assertEqual(result, original)
        self.assertEqual(self.engine.path.read_bytes(), ledger)
        [record] = self.records()
        self.assertEqual((record["run_id"], record["requests"]), (run["run_id"], 3))

    def test_replayed_assess_retries_an_unknown_observation(self):
        run = self.prepare()
        path = self.root / "t.jsonl"
        original = self.assess(run, usage=str(path))
        ledger = self.engine.path.read_bytes()
        self.assertEqual(original["usage_observation"]["status"], "unknown")

        result = self.assess(run, usage=str(transcript(path, requests=3)))

        self.assertEqual(result.get("usage_observation", {}).get("status"), "ok")
        self.assertEqual(self.engine.path.read_bytes(), ledger)
        raw = [json.loads(line) for line in self.sidecar.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["status"] for r in raw], ["unknown", "ok"])
        [record] = self.records()
        self.assertEqual((record["run_id"], record["requests"]), (run["run_id"], 3))
        usage = self.engine.status("s1")["usage"]["session"]["last_7_days"]
        self.assertEqual((usage["runs"], usage["requests"], usage["unknown_runs"]), (1, 3, 0))

    def test_replayed_assess_skips_only_measured_pi_usage(self):
        path = self.root / "pi.jsonl"
        for tokens in (0, 100):
            with self.subTest(tokens=tokens):
                run = self.prepare()
                records = [{"type": "session"}, {"type": "message", "message": {
                    "role": "assistant", "usage": {"input": tokens}}}]
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
                first = self.assess(run, usage=str(path))["usage_observation"]
                self.assertEqual((first["status"], first["reason"]), ("unknown", usage_cost.PI_REASON))
                before = self.sidecar.read_bytes()

                result = self.assess(run, usage=str(transcript(self.root / "t.jsonl")))

                if tokens:
                    self.assertNotIn("usage_observation", result)
                    self.assertEqual(self.sidecar.read_bytes(), before)
                else:
                    self.assertEqual(result.get("usage_observation", {}).get("status"), "ok")

    def test_replayed_assess_records_once(self):
        run = self.prepare()
        path = str(transcript(self.root / "t.jsonl"))
        self.assess(run, usage=path)
        # Deduplication must see even observations older than the budget/status tail.
        with self.sidecar.open("ab") as stream:
            stream.write(b" " * performance.USAGE_SCAN_LIMIT + b"\n")
        before = self.sidecar.read_bytes()

        result = self.assess(run, usage=path)

        self.assertNotIn("usage_observation", result)
        self.assertEqual(self.sidecar.read_bytes(), before)
        self.assertEqual(len(self.records()), 1)

    def test_ledger_keeps_its_columns_and_event_types(self):
        run = self.prepare()
        self.assess(run, usage=str(transcript(self.root / "t.jsonl")))
        with open(self.engine.path, newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(tuple(rows[0].keys()), performance.FIELDS)
        self.assertLessEqual({row["event_type"] for row in rows}, performance.EVENT_TYPES)
        self.assertNotIn("usage", self.engine.path.read_text(encoding="utf-8"))


class WaveGateTest(Base):
    def setUp(self):
        super().setUp()
        patcher = patch.object(performance, "WAVE_SIZE", 3)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_launch_that_reaches_the_wave_size_is_refused_without_wave_ok(self):
        self.prepare()
        self.prepare()
        with self.assertRaises(ValueError) as caught:
            self.prepare()
        text = str(caught.exception)
        self.assertIn("wave_ok", text)
        self.assertIn("2 runs prepared so far", text)
        self.assertIn("24000000 tokens", text)
        self.assertIn("$", text)
        self.assertEqual(len(self.engine._state(self.engine._load())["runs"]), 2)

    def test_wave_ok_passes_and_the_next_multiple_asks_again(self):
        self.prepare()
        self.prepare()
        self.assertIn("run_id", self.prepare(wave_ok=True))
        self.prepare()
        self.prepare()
        with self.assertRaises(ValueError):
            self.prepare()
        self.prepare(wave_ok=True)

    def test_a_new_session_generation_counts_from_zero(self):
        self.prepare()
        self.prepare()
        self.engine.set_enabled("s1", False)
        self.engine.set_enabled("s1", True)
        self.prepare()
        self.prepare()

    def test_wave_ok_must_be_a_boolean(self):
        with self.assertRaises(ValueError):
            self.prepare(wave_ok="yes")

    def test_codex_runs_are_counted_but_unpriced(self):
        self.prepare(platform="codex", tier="low")
        self.prepare(platform="codex", tier="low")
        with self.assertRaises(ValueError) as caught:
            self.prepare(platform="codex", tier="low")
        self.assertIn("3 runs unpriced", str(caught.exception))


class StatusSettingsTest(Base):
    FINDINGS = [{"key": "k", "fix": "python3 -I -c 'long program'", "why": "w", "note": None},
                {"key": "j", "fix": None, "note": "change it yourself", "content": "agent text"}]

    def test_status_carries_the_keys_summary_and_command_of_the_primary_root(self):
        with patch.object(settings_check, "check", return_value=self.FINDINGS) as check:
            report = self.engine.status("s1", "claude")
        settings = report["settings"]
        self.assertEqual(settings["keys"], ["k", "j"])
        self.assertIn("2 cost settings differ from recommended (k, j)", settings["summary"])
        self.assertIn("settings_check.py --root", settings["command"])
        self.assertTrue(settings["command"].startswith("python3 -I -B "))
        self.assertNotIn("long program", json.dumps(report))  # the fix programs stay in settings_check
        self.assertNotIn("agent text", json.dumps(report))
        env, home, root = check.call_args[0]
        self.assertIs(env, os.environ)
        self.assertEqual(Path(home), Path.home())
        self.assertEqual(Path(root), self.engine.root)

    def test_no_findings_is_an_empty_key_list_and_no_summary(self):
        with patch.object(settings_check, "check", return_value=[]):
            settings = self.engine.status("s1", "claude")["settings"]
        self.assertEqual((settings["keys"], settings["summary"]), ([], None))

    def test_the_settings_section_is_omitted_on_codex_only(self):
        with patch.object(settings_check, "check", return_value=self.FINDINGS) as check:
            self.assertNotIn("settings", self.engine.status("s1", "codex"))
            check.assert_not_called()
            settings = self.engine.status("s1")["settings"]
            self.assertEqual(settings["keys"], ["k", "j"])
            self.assertEqual(settings.get("applies_to"), "claude")
            self.assertEqual(self.engine.status("s1", "claude")["settings"], settings)

    def test_status_settings_fails_open_to_no_keys(self):
        with patch.object(settings_check, "check", side_effect=RuntimeError("boom")):
            settings = self.engine.status("s1", "claude")["settings"]
        self.assertEqual((settings["keys"], settings["summary"]), ([], None))


class AssessTemplateUsageTest(Base):
    # F3-2: the templates `on` and `status` print carry the optional usage (the receipt's source_path).
    def test_both_assess_templates_and_the_instruction_carry_usage(self):
        for platform in ("claude", "codex"):
            report = self.engine.status("s1", platform)
            with self.subTest(platform=platform):
                self.assertIn('"usage"', report["assess_template"])
                self.assertIn('"usage"', report["assess_json_template"])
                self.assertIn("source_path", report["assess_template"])
                self.assertIn("`usage`", report["assess_instruction"])
                self.assertIn("source_path", report["assess_instruction"])
                self.assertIn("still assess, with verified false", report["assess_instruction"])

    def test_the_filled_json_template_is_accepted_with_and_without_usage(self):
        run = self.prepare()
        receipt = transcript(Path(self._tmp.name) / "t.jsonl", requests=2)
        result = self.assess(run, usage=str(receipt))
        self.assertEqual(result["usage_observation"]["status"], "ok")
        other = self.prepare()
        self.assertNotIn("usage_observation", self.assess(other))  # 0.7.6 requests still pass


class StatusUsageTest(Base):
    def test_status_usage_windows_and_top_runs(self):
        now = datetime.now(timezone.utc)
        self.seed([
            observation("a", 1000, 3, cost=0.5, when=now),
            observation("b", 2000, 4, cost=2.0, when=now - timedelta(days=3)),
            observation("c", 4000, 5, cost=9.0, when=now - timedelta(days=10)),
            observation("d", 500, 0, status="unknown", when=now),
            observation("e", 3000, 2, cost=1.0, session="other", when=now),
        ])
        usage = self.engine.status("s1")["usage"]
        self.assertEqual(usage["sidecar"], str(self.sidecar))
        today = usage["session"]["today"]
        self.assertEqual(today["runs"], 2)
        self.assertEqual(today["unknown_runs"], 1)
        self.assertAlmostEqual(today["cost_usd"], 0.5)
        self.assertEqual(today["tokens"]["cache_read"], 1500)
        week = usage["project"]["last_7_days"]
        self.assertEqual(week["runs"], 4)
        self.assertAlmostEqual(week["cost_usd"], 3.5)
        self.assertEqual([r["run_id"] for r in week["top_runs"]], ["b", "e", "a"])
        self.assertEqual(usage["session"]["last_7_days"]["runs"], 3)
        self.assertEqual(usage["price_table"], usage_cost.PRICE_TABLE_VERSION)

    def test_status_uses_only_the_last_observation_per_run(self):
        self.seed([observation("a", 1000, 7, cost=8.0), observation("a", 2000, 3, cost=1.0)])

        usage = self.engine.status("s1")["usage"]
        for scope in ("project", "session"):
            with self.subTest(scope=scope):
                window = usage[scope]["last_7_days"]
                self.assertEqual((window["runs"], window["requests"], window["tokens"]["cache_read"],
                                  window["cost_usd"]), (1, 3, 2000, 1.0))
                self.assertEqual([r["run_id"] for r in window["top_runs"]], ["a"])

    def test_top_runs_hold_at_most_five(self):
        self.seed([observation("r%d" % n, 10, 1, cost=float(n)) for n in range(8)])
        top = self.engine.status("s1")["usage"]["project"]["today"]["top_runs"]
        self.assertEqual([r["run_id"] for r in top], ["r7", "r6", "r5", "r4", "r3"])

    def test_scan_reads_at_most_two_mebibytes_from_the_tail(self):
        old = datetime.now(timezone.utc)
        filler = observation("old", 1, 1, when=old)
        filler["pad"] = "x" * 1000
        lines = (json.dumps(filler) + "\n") * 2200
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        self.sidecar.write_text(lines, encoding="utf-8")
        self.seed([observation("new", 7, 1, cost=4.0)])
        usage = self.engine.status("s1")["usage"]
        self.assertTrue(usage["scan"]["truncated"])
        self.assertLessEqual(usage["scan"]["bytes_read"], 2 << 20)
        self.assertLess(usage["project"]["today"]["runs"], 2201)
        self.assertEqual(usage["project"]["today"]["top_runs"][0]["run_id"], "new")

    def test_a_tail_window_that_starts_after_a_newline_keeps_its_first_record(self):
        self.seed([observation("a", 1, 1), observation("b", 2, 1), observation("c", 3, 1)])
        data = self.sidecar.read_bytes()
        lines = data.splitlines(keepends=True)
        limit = len(lines[1]) + len(lines[2])  # the window starts exactly at record b
        records, scan = performance._read_usage_tail(self.sidecar, limit)
        self.assertTrue(scan["truncated"])
        self.assertEqual([r["run_id"] for r in records], ["b", "c"])
        records, _ = performance._read_usage_tail(self.sidecar, limit - 1)  # cut inside b: b is dropped
        self.assertEqual([r["run_id"] for r in records], ["c"])

    def test_no_sidecar_is_empty_usage(self):
        usage = self.engine.status("s1")["usage"]
        self.assertEqual(usage["project"]["today"]["runs"], 0)
        self.assertEqual(usage["project"]["today"]["cost_usd"], 0)
        self.assertFalse(self.sidecar.exists())


class CliTest(Base):
    def cli(self, *arguments):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.root), "--user", "alice",
                               "--session", "s1", *arguments], capture_output=True, text=True, env=env,
                              timeout=60)

    def test_prepare_and_assess_requests_accept_the_new_keys(self):
        request = {"platform": "claude", "role": "executor", "tier": "medium", "models": CLAUDE,
                   "available_steps": list(range(6)), "wave_ok": False}
        done = self.cli("prepare", "--json", json.dumps(request))
        self.assertEqual(done.returncode, 0, done.stderr)
        run = json.loads(done.stdout)
        self.assertEqual(run["turn_budget"], 80)
        assess = {"run_id": run["run_id"], "score": 4, "effective_model_id": run["model_id"],
                  "effective_effort": run["effort"], "execution_id": "e1", "verified": True,
                  "usage": str(transcript(self.root / "t.jsonl"))}
        done = self.cli("assess", "--json", json.dumps(assess))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["usage_observation"]["status"], "ok")

    def test_wave_refusal_is_one_error_line(self):
        request = {"platform": "claude", "role": "executor", "tier": "medium", "models": CLAUDE,
                   "available_steps": list(range(6)), "wave_ok": "no"}
        done = self.cli("prepare", "--json", json.dumps(request))
        self.assertNotEqual(done.returncode, 0)
        self.assertTrue(done.stderr.startswith("error: "), done.stderr)
        self.assertIn("wave_ok", done.stderr)


if __name__ == "__main__":
    unittest.main()
