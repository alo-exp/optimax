"""Batch 3 controller repairs (ladder rung 1 pass 1): cross-family model revert, assess type errors, lenient `off`,
doctor messages, session id grammar, printed command forms and user id device names.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import activation
from performance import Engine
from test_performance_controller import (CLAUDE_MODELS, SCRIPT, ControllerCase, DamagedLedgerCase, read_records,
                                         write_records)


class CrossFamilyRevert(ControllerCase):
    """P2a-R1-01: the revert rule is judged per model family, not only for the track's current family."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def medium(self, sonnet, steps, **extra):
        models = dict(CLAUDE_MODELS, sonnet=sonnet)
        return self.engine.prepare("s1", "claude", "executor", "medium", models, steps, **extra)

    def walk_to_opus(self):
        first = self.medium("sonnet-v1", [3])
        self.assertEqual(first["family"], "sonnet")
        moved = self.medium("sonnet-v2", [3])
        self.assertEqual(moved["reason"], "model_version_changed")
        fallback = self.medium("sonnet-v2", [4])
        self.assertEqual((fallback["reason"], fallback["family"]), ("capability_fallback", "opus"))

    def test_a_flip_back_to_an_earlier_sonnet_id_is_refused_while_the_track_is_on_opus(self):
        self.walk_to_opus()
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from sonnet-v1 "
                                                "to sonnet-v2"):
            self.medium("sonnet-v1", [3, 4])
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")

    def test_allow_model_revert_permits_the_flip_back_in_another_family(self):
        self.walk_to_opus()
        again = self.medium("sonnet-v1", [3, 4], allow_model_revert=True)
        self.assertEqual(again["models"]["sonnet"], "sonnet-v1")

    def test_a_step_down_to_an_unchanged_sonnet_id_is_still_allowed(self):
        self.medium("sonnet-v1", [3, 4])
        fallback = self.medium("sonnet-v1", [4])
        self.assertEqual(fallback["family"], "opus")
        back = self.medium("sonnet-v1", [3, 4])
        self.assertEqual(back["models"]["sonnet"], "sonnet-v1")


class DefaultOwnerMismatch(ControllerCase):
    """RT-rtB-2 / RT-C1-codex-1: a refused auto source names both users and prints the commands that would work."""

    def test_the_refusal_names_both_users_and_prints_both_ways_forward(self):
        root = self.base / "proj"
        root.mkdir()
        prefs = self.base / "prefs" / "activation.json"
        env = dict(self.env, OPTIMAX_PREFS_PATH=str(prefs))
        with patch.dict(os.environ, env):
            activation.write_default(root, "user", "alice", True)
        done = self.cli(root, "bob", "s1", "on", "--source", "auto:user", env=dict(env))
        self.assertEqual(done.returncode, 1)
        message = done.stderr
        self.assertIn("standing default belongs to a different user than --user", message)
        self.assertIn("belongs to alice", message)
        self.assertIn("resolved user is bob", message)
        script = " ".join(("python3", "-I", "-B", shlex.quote(str(SCRIPT.resolve())), "--root", shlex.quote(str(root)),
                           "--session", "s1"))
        self.assertIn("%s on --user alice --source auto:user" % script, message)
        self.assertIn("%s on --user bob" % script, message)
        self.assertNotIn("--user bob --source", message)
        self.assertFalse((root / "model-perf").exists(), "a refusal writes nothing")
        for line in message.splitlines():  # the printed commands really work
            line = line.strip()
            if line.startswith("python3 -I -B") and " on --user alice " in line:
                again = subprocess.run(shlex.split(line), capture_output=True, text=True, env=env)
                self.assertEqual(again.returncode, 0, again.stderr)


class MissingFamilyNamed(ControllerCase):
    """The prepare refusal for an unresolved family names every missing family, so one retry fixes it."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def test_a_missing_codex_family_is_named(self):
        with self.assertRaisesRegex(ValueError, r"models must resolve every available family; missing: sol\b"):
            self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1"}, [0, 1, 2, 3, 4, 5, 6])

    def test_every_missing_family_is_named_once_in_ladder_order(self):
        with self.assertRaisesRegex(ValueError, r"missing: haiku, sonnet, opus\b") as caught:
            self.engine.prepare("s1", "claude", "executor", "medium", {"fable": "fable-v1"}, [0, 1, 2, 3, 4, 5, 6])
        self.assertNotIn("fable", str(caught.exception).split("missing:")[1])

    def test_a_blank_family_value_is_still_refused_by_its_own_message(self):
        with self.assertRaisesRegex(ValueError, "must be a nonempty string"):
            self.engine.prepare("s1", "codex", "executor", "low", {"terra": " ", "sol": "sol-v1"}, [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
