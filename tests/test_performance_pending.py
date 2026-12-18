"""Pending reservations: status, prepare and off report this session's unassessed launches.

The list is derived from existing launch and assessment rows only. No event type is added, so
an 0.7.5 controller that replays the same ledger reads it unchanged while the ledger has not
adopted v7 (a ledger that adopted v7 is refused by 0.7.5; the cross-version tests pin that).
Codex Executor prepares use the six-rung v7 ladder (list(range(6))).
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
sys.path.insert(0, str(SCRIPTS))
import performance  # noqa: E402
from performance import Engine  # noqa: E402

SCRIPT = SCRIPTS / "performance.py"
MODELS = {"terra": "terra-v1", "sol": "sol-v1"}
# The event vocabulary an 0.7.5 controller replays. Pending reservations must not extend it.
EVENT_TYPES_0_7_5 = {"metadata", "session", "transition", "launch", "assessment", "legacy_import",
                     "policy_adoption", "advisor_context", "relocation"}
# A Codex reservation also carries the task name the dispatch guard reads (`task_name_marker`); the Claude one does not.
PENDING_FIELDS = {"run_id", "role", "tier", "family", "model_id", "effort", "age_seconds", "task_name_marker"}


class PendingRunTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base / "project"
        self.root.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("OPTIMAX_")}
        self.env.update(HOME=str(base / "home"), OPTIMAX_PREFS_PATH=str(base / "prefs.json"))
        patcher = patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.engine = Engine(self.root, "actual-user")
        self.session = "session-a"
        self.engine.set_enabled(self.session, True)

    def prepare(self, at, session=None):
        """Prepare one low-tier Codex Executor reservation with a fixed timestamp."""
        with patch("performance._now", return_value=at):
            return self.engine.prepare(session or self.session, "codex", "executor", "low", MODELS,
                                       list(range(6)))

    def summary(self, run, age_seconds):
        return {"run_id": run["run_id"], "role": "executor", "tier": "low", "family": run["family"],
                "model_id": run["model_id"], "effort": run["effort"], "age_seconds": age_seconds,
                "task_name_marker": "ox_" + run["run_id"][:12]}

    def test_status_lists_unassessed_reservations_of_the_current_generation_with_age(self):
        first = self.prepare("2026-12-04T10:00:00+00:00")
        second = self.prepare("2026-12-04T10:01:00+00:00")
        self.engine.assess(first["run_id"], 4, first["model_id"], first["effort"], "exec-1", True)
        before = self.engine.path.read_bytes()
        with patch("performance._now", return_value="2026-12-04T10:02:30+00:00"):
            status = self.engine.status(self.session)
        self.assertEqual(self.engine.path.read_bytes(), before, "status must stay read-only")
        self.assertEqual(status["pending_runs"], [self.summary(second, 90)])
        self.assertEqual(set(status["pending_runs"][0]), PENDING_FIELDS)

    def test_prepare_reports_every_pending_reservation_including_the_new_one(self):
        first = self.prepare("2026-12-04T10:00:00+00:00")
        second = self.prepare("2026-12-04T10:00:30+00:00")
        self.engine.assess(first["run_id"], 4, first["model_id"], first["effort"], "exec-1", True)
        third = self.prepare("2026-12-04T10:01:00+00:00")
        self.assertEqual(third["pending_runs"], [self.summary(second, 30), self.summary(third, 0)])

    def test_off_reports_pending_runs_that_its_generation_change_excludes(self):
        pending = self.prepare("2026-12-04T10:00:00+00:00")
        with patch("performance._now", return_value="2026-12-04T10:00:45+00:00"):
            off = self.engine.set_enabled(self.session, False)
        self.assertEqual(off["pending_runs"], [])
        self.assertEqual(off["pending_runs_excluded_by_off"], [self.summary(pending, 45)])
        self.assertEqual(self.engine.status(self.session)["pending_runs"], [])
        again = self.engine.set_enabled(self.session, False)
        self.assertEqual(again["pending_runs_excluded_by_off"], [], "a repeated off ends no generation")
        late = self.engine.assess(pending["run_id"], 5, pending["model_id"], pending["effort"], "exec-late", True)
        self.assertFalse(late["eligible"], "the run excluded by off is recorded but never eligible")

    def test_damaged_off_reports_pending_runs_its_torn_tail_cut_excludes(self):
        pending = self.prepare("2026-12-04T10:00:00+00:00")
        with self.engine.path.open("ab") as stream:
            stream.write(b'1,99,"torn')
        with patch("performance._now", return_value="2026-12-04T10:00:45+00:00"):
            off = self.engine.set_enabled(self.session, False)
        self.assertIn("pending_runs_excluded_by_off", off)
        self.assertEqual(off["pending_runs_excluded_by_off"], [self.summary(pending, 45)])
        self.assertTrue(off["ledger_repaired"], "the torn tail took the damaged-ledger path")
        self.assertFalse(off["ledger_damaged"])
        with self.engine.path.open("ab") as stream:
            stream.write(b'1,99,"torn')
        again = self.engine.set_enabled(self.session, False)
        self.assertTrue(again["ledger_repaired"], "the second torn tail took the damaged-ledger path")
        self.assertEqual(again["pending_runs_excluded_by_off"], [], "a repeat damaged off ends no generation")

    def test_damaged_off_with_no_valid_prefix_reports_null_pending_runs_excluded_by_off(self):
        # F2c: damaging the first (metadata) row leaves no replayable prefix, so
        # off cannot know which pending runs it ended. It must report null,
        # never [] (which would claim nothing was excluded). The key is present
        # since F2a; only the value is wrong today.
        self.prepare("2026-12-04T10:00:00+00:00")
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            records = list(csv.reader(stream))
        records[1][2] = "not-a-time"
        buffer = io.StringIO(newline="")
        csv.writer(buffer).writerows(records)
        self.engine.path.write_bytes(buffer.getvalue().encode("utf-8"))
        off = self.engine.set_enabled(self.session, False)
        self.assertIn("pending_runs_excluded_by_off", off)
        self.assertTrue(off["ledger_damaged"], off)
        self.assertTrue(off["changed"], off)
        self.assertIsNone(off["pending_runs_excluded_by_off"])

    def test_damaged_off_cut_discarding_session_rows_reports_null_pending_runs_excluded_by_off(self):
        # r5e0/F-C1a-2: corrupting row 2 (session-a's "on" row) leaves only the
        # metadata row as the valid prefix, yet the cut discards session-a's
        # session and launch rows. `off` cannot know which pending runs it
        # ended, so it must report null, never [] (which would claim nothing
        # was excluded).
        self.prepare("2026-12-04T10:00:00+00:00")
        self._corrupt_sequence(2)
        off = self.engine.set_enabled(self.session, False)
        self.assertIn("pending_runs_excluded_by_off", off)
        self.assertFalse(off["ledger_damaged"], off)
        self.assertIsNone(off["pending_runs_excluded_by_off"])

    def test_damaged_off_keeps_session_on_but_cuts_its_launch_reports_null(self):
        # Sibling sub-case: the valid prefix keeps session-a's "on" row but
        # the cut discards its launch row, so a replay of the prefix would
        # present a partial (empty) pending list as complete. It is null.
        self.prepare("2026-12-04T10:00:00+00:00")
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            early = list(csv.reader(stream))
        early[3][2] = "not-a-time"  # row 3: the transition before the launch
        buffer = io.StringIO(newline="")
        csv.writer(buffer).writerows(early)
        self.engine.path.write_bytes(buffer.getvalue().encode("utf-8"))
        off = self.engine.set_enabled(self.session, False)
        self.assertIn("pending_runs_excluded_by_off", off)
        self.assertIsNone(off["pending_runs_excluded_by_off"])

    def _corrupt_sequence(self, sequence):
        """Corrupt the timestamp of the row with this sequence number."""
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            records = list(csv.reader(stream))
        self.assertEqual(records[sequence][1], str(sequence))
        records[sequence][2] = "not-a-time"
        buffer = io.StringIO(newline="")
        csv.writer(buffer).writerows(records)
        self.engine.path.write_bytes(buffer.getvalue().encode("utf-8"))

    def test_reenabled_session_does_not_list_runs_from_the_ended_generation(self):
        self.prepare("2026-12-04T10:00:00+00:00")
        self.engine.set_enabled(self.session, False)
        self.engine.set_enabled(self.session, True)
        self.assertEqual(self.engine.status(self.session)["pending_runs"], [])
        fresh = self.prepare("2026-12-04T10:05:00+00:00")
        with patch("performance._now", return_value="2026-12-04T10:05:10+00:00"):
            status = self.engine.status(self.session)
        self.assertEqual(status["pending_runs"], [self.summary(fresh, 10)])

    def test_pending_runs_belong_to_the_requesting_session_only(self):
        self.engine.set_enabled("session-b", True)
        self.prepare("2026-12-04T10:00:00+00:00", session="session-b")
        self.assertEqual(self.engine.status(self.session)["pending_runs"], [])

    def test_cli_outputs_carry_pending_runs_and_the_ledger_stays_within_the_0_7_5_vocabulary(self):
        self.assertEqual(performance.EVENT_TYPES, EVENT_TYPES_0_7_5)
        request = self.root.parent / "prepare.json"
        request.write_text(json.dumps({"platform": "codex", "role": "executor", "tier": "low",
                                       "models": MODELS, "available_steps": list(range(6))}), encoding="utf-8")
        common = [sys.executable, str(SCRIPT), "--root", str(self.root), "--user", "actual-user",
                  "--session", self.session]

        def run(*arguments):
            result = subprocess.run(common + list(arguments), capture_output=True, text=True,
                                    env=self.env, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        prepared = run("prepare", str(request))
        self.assertEqual([item["run_id"] for item in prepared["pending_runs"]], [prepared["run_id"]])
        status = run("status")
        self.assertEqual([item["run_id"] for item in status["pending_runs"]], [prepared["run_id"]])
        off = run("off")
        self.assertEqual(off["pending_runs"], [])
        self.assertEqual([item["run_id"] for item in off["pending_runs_excluded_by_off"]], [prepared["run_id"]])
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            types = {row["event_type"] for row in csv.DictReader(stream)}
        self.assertLessEqual(types, EVENT_TYPES_0_7_5)


if __name__ == "__main__":
    unittest.main()
