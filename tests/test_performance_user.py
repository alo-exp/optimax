"""Automatic user id in the controller: `--user` optional (default auto), the pin written by `on`, the output fields
`user`/`user_source`/`user_note`, the one-time questions, and a ledger that stores nothing new.

Every run uses a temporary HOME, a fixture gh configuration directory and a fixture global git config, so nothing here
reads the developer's real gh, glab or git configuration (no token is involved).
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

import unittest

import test_performance_controller as cc

SCRIPT = cc.SCRIPT
STRIPPED = ("GH_CONFIG_DIR", "GH_HOST", "GITLAB_HOST", "GLAB_CONFIG_DIR", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL",
            "OPTIMAX_USER", "OPTIMAX_DEFAULT", "OPTIMAX_AUTOACTIVATE", "OPTIMAX_SYNC", "OPTIMAX_PREFS_PATH")


class UserCase(cc.ControllerCase):
    def setUp(self):
        super().setUp()
        for name in STRIPPED:
            self.env.pop(name, None)
        self.gh = self.base / "gh"
        self.env.update(GH_CONFIG_DIR=str(self.gh), GLAB_CONFIG_DIR=str(self.base / "glab"),
                        GIT_CONFIG_GLOBAL=str(self.base / "gitconfig"))
        self.root = self.repo("proj")

    def gh_user(self, name, *others):
        accounts = "".join("        %s:\n" % item for item in (name,) + others)
        (self.gh).mkdir(exist_ok=True)
        (self.gh / "hosts.yml").write_text("github.com:\n    users:\n%s    user: %s\n" % (accounts, name),
                                           encoding="utf-8")

    def run_user(self, session, *arguments, user=None, root=None, env=None, request=None):
        command = [sys.executable, "-I", "-B", str(SCRIPT), "--root", str(root or self.root)]
        if user is not None:
            command += ["--user", user]
        command += ["--session", session, *arguments]
        if request is not None:
            path = self.base / ("request-%d.json" % len(list(self.base.glob("request-*.json"))))
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        return subprocess.run(command, capture_output=True, text=True, timeout=60, env=dict(self.env, **(env or {})))

    def good(self, *arguments, **keywords):
        done = self.run_user(*arguments, **keywords)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def pin_file(self, root=None):
        return Path(root or self.root) / ".git" / "optimax" / "identity.json"

    def pinned(self, root=None):
        try:
            return json.loads(self.pin_file(root).read_text(encoding="utf-8"))["user_id"]
        except OSError:
            return None


class AutomaticIdTests(UserCase):
    def test_on_without_user_takes_the_github_id_and_names_the_ledger_after_it(self):
        self.gh_user("Alice")
        result = self.good("s1", "on")
        self.assertEqual((result["user"], result["user_id"], result["user_source"]), ("alice", "alice", "gh"))
        self.assertNotIn("user_note", result)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["alice-model-perf.csv"])

    def test_user_auto_is_the_same_as_omitting_it(self):
        self.gh_user("alice")
        result = self.good("s1", "on", user="auto")
        self.assertEqual((result["user"], result["user_source"]), ("alice", "gh"))

    def test_on_writes_the_pin_and_status_does_not(self):
        self.gh_user("alice")
        self.good("s0", "status")
        self.assertIsNone(self.pinned())
        self.good("s1", "on")
        self.assertEqual(self.pinned(), "alice")

    def test_the_pin_makes_a_later_session_independent_of_gh_auth_switch(self):
        self.gh_user("alice")
        self.good("s1", "on")
        self.gh_user("mallory")
        second = self.good("s2", "on")
        self.assertEqual((second["user"], second["user_source"]), ("alice", "pin"))
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["alice-model-perf.csv"])

    def test_a_session_already_held_by_another_ledger_keeps_that_ledger(self):
        self.gh_user("alice")
        self.good("s0", "on")  # pin alice
        self.good("s1", "on", user="bob")  # explicit: bob's ledger holds s1; the pin stays alice
        held = self.good("s1", "status")
        self.assertEqual((held["user"], held["user_source"]), ("bob", "session_ledger"))
        fresh = self.good("s9", "status")
        self.assertEqual((fresh["user"], fresh["user_source"]), ("alice", "pin"))

    def test_an_explicit_id_that_differs_from_the_pin_leaves_the_pin_and_says_so(self):
        self.gh_user("alice")
        self.good("s1", "on")
        other = self.good("s2", "on", user="bob")
        self.assertEqual((other["user"], other["user_source"]), ("bob", "flag"))
        self.assertIn("alice", other["user_note"])
        self.assertIn("--pin-user", other["user_note"])
        self.assertEqual(self.pinned(), "alice")

    def test_pin_user_rewrites_the_pin(self):
        self.gh_user("alice")
        self.good("s1", "on")
        done = self.good("s2", "on", "--pin-user", user="bob")
        self.assertNotIn("user_note", done)
        self.assertEqual(self.pinned(), "bob")
        later = self.good("s3", "status")
        self.assertEqual((later["user"], later["user_source"]), ("bob", "pin"))

    def test_the_first_explicit_id_becomes_the_pin_so_the_answer_is_asked_only_once(self):
        first = self.good("s1", "on", user="carol")
        self.assertEqual(first["user_source"], "flag")
        self.assertEqual(self.pinned(), "carol")
        later = self.good("s2", "on")
        self.assertEqual((later["user"], later["user_source"]), ("carol", "pin"))

    def test_an_explicit_id_equal_to_the_pin_adds_no_note(self):
        self.good("s1", "on", user="carol")
        again = self.good("s2", "on", user="carol")
        self.assertNotIn("user_note", again)

    def test_every_command_reports_the_user_fields(self):
        self.gh_user("alice")
        self.good("s1", "on")
        for arguments in (("status",), ("doctor",), ("off",)):
            with self.subTest(command=arguments):
                result = self.good("s1", *arguments)  # s1 is held by alice's ledger
                self.assertEqual((result["user"], result["user_source"]), ("alice", "session_ledger"))
        self.good("s1", "on")
        prepared = self.good("s1", "prepare", request=self.prepare_request())
        self.assertEqual((prepared["user"], prepared["user_source"]), ("alice", "session_ledger"))
        fresh = self.good("s7", "status")  # no ledger holds s7: the pin answers
        self.assertEqual((fresh["user"], fresh["user_source"]), ("alice", "pin"))

    def test_the_environment_user_is_used_and_pinned(self):
        self.gh_user("alice")
        result = self.good("s1", "on", env={"OPTIMAX_USER": "envuser"})
        self.assertEqual((result["user"], result["user_source"]), ("envuser", "env"))
        self.assertEqual(self.pinned(), "envuser")

    def test_an_unsafe_environment_user_is_an_error_and_never_replaced_by_a_guess(self):
        self.gh_user("alice")
        done = self.run_user("s1", "on", env={"OPTIMAX_USER": "bad id!"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("OPTIMAX_USER", done.stderr)
        self.assertFalse((self.root / "model-perf").exists())
        self.assertIsNone(self.pinned())

    def test_an_unsafe_explicit_id_is_still_refused(self):
        done = self.run_user("s1", "on", user="a b")
        self.assertEqual(done.returncode, 1)
        self.assertIn("safe user ID", done.stderr)

    def test_a_standing_default_record_still_supplies_the_id_over_gh(self):
        self.gh_user("alice")
        self.good("s0", "off", "--scope", "project", user="recorded")
        self.assertIsNone(self.pinned())  # off never pins
        result = self.good("s1", "status")
        self.assertEqual((result["user"], result["user_source"]), ("recorded", "project_record"))

    def test_pin_user_is_only_valid_for_on(self):
        done = self.run_user("s1", "status", "--pin-user", user="alice")
        self.assertEqual(done.returncode, 1)
        self.assertIn("--pin-user is only valid for on", done.stderr)

    def test_no_pin_is_written_when_on_fails(self):
        done = self.run_user("s1", "on", "--source", "auto:env", user="alice")
        self.assertEqual(done.returncode, 1)
        self.assertIsNone(self.pinned())

    def test_a_subdirectory_root_pins_the_primary_checkout(self):
        (self.root / "pkg").mkdir()
        self.gh_user("alice")
        result = self.good("s1", "on", root=self.root / "pkg")
        self.assertEqual(result["user"], "alice")
        self.assertEqual(self.pinned(), "alice")
        self.assertFalse((self.root / "pkg" / ".git").exists())

    def test_a_project_without_git_pins_under_dot_optimax_and_ignores_it(self):
        plain = self.base / "plain"
        plain.mkdir()
        self.gh_user("alice")
        self.good("s1", "on", root=plain)
        self.assertTrue((plain / ".optimax" / "identity.json").is_file())
        self.assertIn("identity.json", (plain / ".optimax" / ".gitignore").read_text(encoding="utf-8").splitlines())

    def test_a_pin_that_cannot_be_written_does_not_stop_on(self):
        self.gh_user("alice")
        (self.root / ".git" / "optimax").write_text("not a directory", encoding="utf-8")
        result = self.good("s1", "on")
        self.assertEqual(result["user"], "alice")
        self.assertTrue(result["user_note"].startswith("pin_not_written"), result["user_note"])
        self.assertTrue((self.root / "model-perf" / "alice-model-perf.csv").is_file())


class AskTests(UserCase):
    def test_no_id_is_one_error_line_that_asks_once_and_gives_the_ready_command(self):
        for platform in ("codex", "claude"):
            with self.subTest(platform=platform):
                done = self.run_user("s9", "--platform", platform, "on")
                self.assertEqual(done.returncode, 1)
                lines = done.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, done.stderr)
                self.assertTrue(lines[0].startswith("error: --user auto found no user id: "), lines[0])
                self.assertIn("Ask the user once", lines[0])
                self.assertIn("python3 -I -B ", lines[0])
                self.assertIn("performance.py --root %s --session s9 on --user <your-id> --platform %s"
                              % (cc.shlex.quote(str(self.root)), platform), lines[0])
                self.assertIn("export OPTIMAX_USER", lines[0])
                self.assertFalse((self.root / "model-perf").exists())
                self.assertIsNone(self.pinned())

    def test_no_platform_leaves_the_platform_a_placeholder(self):
        done = self.run_user("s9", "status")
        self.assertIn("on --user <your-id> --platform <claude|codex>", done.stderr)

    def test_an_existing_ledger_is_never_adopted_or_named_when_no_id_is_detected(self):
        self.good("s1", "on", user="dave")
        (self.root / ".git" / "optimax" / "identity.json").unlink()
        before = sorted(os.listdir(self.root / "model-perf"))
        for command in ("on", "status"):
            with self.subTest(command=command):
                done = self.run_user("s2", command)
                self.assertEqual(done.returncode, 1)
                self.assertNotIn("dave", done.stderr)
                self.assertEqual(sorted(os.listdir(self.root / "model-perf")), before)

    def test_a_lone_foreign_ledger_with_a_github_id_is_one_continuity_question(self):
        self.good("s1", "on", user="bob")
        self.pin_file().unlink()
        self.gh_user("alice")
        before = (self.root / "model-perf" / "bob-model-perf.csv").read_bytes()
        done = self.run_user("s2", "--platform", "codex", "on")
        self.assertEqual(done.returncode, 1)
        line = done.stderr.strip()
        self.assertEqual(len(line.splitlines()), 1)
        self.assertTrue(line.startswith("error: --user auto needs a choice: "), line)
        self.assertIn("ledger for bob and your GitHub id is alice", line)
        self.assertIn("on --user bob --platform codex", line)
        self.assertIn("on --user alice --platform codex", line)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["bob-model-perf.csv"])
        self.assertEqual((self.root / "model-perf" / "bob-model-perf.csv").read_bytes(), before)
        self.assertIsNone(self.pinned())

    def test_the_answer_to_the_continuity_question_is_remembered(self):
        self.good("s1", "on", user="bob")
        self.pin_file().unlink()
        self.gh_user("alice")
        self.assertEqual(self.run_user("s2", "on").returncode, 1)
        answered = self.good("s2", "on", user="bob")
        self.assertEqual(answered["user_source"], "flag")
        later = self.good("s3", "on")
        self.assertEqual((later["user"], later["user_source"]), ("bob", "pin"))

    def test_with_team_sync_on_the_detected_id_is_used_and_teammate_ledgers_stay_untouched(self):
        self.good("s1", "on", user="bob")
        self.pin_file().unlink()
        bob = self.root / "model-perf" / "bob-model-perf.csv"
        before = bob.read_bytes()
        (self.root / ".optimax").mkdir()
        (self.root / ".optimax" / "team.json").write_text(json.dumps({"schema": 1, "sync": "on"}), encoding="utf-8")
        self.gh_user("alice")
        result = self.good("s2", "on")
        self.assertEqual((result["user"], result["user_source"]), ("alice", "gh"))
        self.assertIn("bob", result["user_note"])
        self.assertEqual(bob.read_bytes(), before)
        self.assertTrue((self.root / "model-perf" / "alice-model-perf.csv").is_file())


class StoredBytesTests(UserCase):
    def test_an_auto_id_ledger_has_no_new_column_event_type_or_key(self):
        self.gh_user("alice")
        self.good("s1", "on")
        run = self.good("s1", "prepare", request=self.prepare_request())
        self.good("s1", "assess", request=dict(
            run_id=run["run_id"], score=4, effective_model_id=run["model_id"], effective_effort=run["effort"],
            execution_id="e1", verified=True))
        self.good("s1", "off")
        text = (self.root / "model-perf" / "alice-model-perf.csv").read_text(encoding="utf-8")
        with open(self.root / "model-perf" / "alice-model-perf.csv", newline="", encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(list(rows[0]), list(cc.performance.FIELDS))
        self.assertTrue({row["event_type"] for row in rows} <= {"metadata", "session", "transition", "launch",
                                                                 "assessment", "policy_adoption"},
                        {row["event_type"] for row in rows})
        for word in ("user_source", "user_note", "identity", "pin", "gh", "github", "auto"):
            self.assertNotIn(word, text.replace("github.com", ""), word)

    def test_the_pin_file_is_not_a_ledger_and_is_never_inside_model_perf(self):
        self.gh_user("alice")
        self.good("s1", "on")
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["alice-model-perf.csv"])


if __name__ == "__main__":
    unittest.main()
