"""Automatic user id in the controller: `--user` optional (default auto), the pin written by `on`, the output fields
`user`/`user_source`/`user_note`, the one-time questions, and a ledger that stores nothing new.

Every run uses a temporary HOME, a fixture gh configuration directory and a fixture global git config, so nothing here
reads the developer's real gh, glab or git configuration (no token is involved).
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import csv
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timezone
from unittest.mock import patch

import unittest

import test_performance_controller as cc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import activation
import ladder
import performance
from performance import Engine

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
    def _imported_session_does_not_select_or_block_a_user(self):
        archive = Engine(self.root, "archive-owner")
        archive.import_history([{"session": "new-session"}])
        before = archive.path.read_bytes()

        auto = self.run_user("new-session", "on")
        self.assertEqual(auto.returncode, 1, auto.stdout or auto.stderr)
        self.assertIn("Ask the user once", auto.stderr)
        self.assertIsNone(self.pinned())
        self.assertEqual(archive.path.read_bytes(), before)

        explicit = self.good("new-session", "on", user="alice")
        self.assertEqual((explicit["user"], explicit["session_state"]), ("alice", "on"))
        self.assertEqual(archive.path.read_bytes(), before)

    def test_no_id_is_one_error_line_that_asks_once_and_gives_the_ready_command(self):
        with self.subTest(option="--user help"):
            done = self.run_user("s9", "--help")
            self.assertEqual(done.returncode, 0, done.stderr)
            user_help = " ".join(done.stdout.partition("\n  --user ")[2].split("\n  --", 1)[0].split())
            self.assertNotIn("asks only when none exists", user_help)
            for phrase in ("no id is found", "conflicts with an unsynced ledger", "git times out", "GitLab is skipped"):
                self.assertIn(phrase, user_help)
        for platform in ("codex", "claude"):
            with self.subTest(platform=platform):
                done = self.run_user("s9", "--platform", platform, "on")
                self.assertEqual(done.returncode, 1)
                lines = done.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, done.stderr)
                self.assertTrue(lines[0].startswith("error: --user auto found no user id: "), lines[0])
                self.assertIn("Ask the user once", lines[0])
                self.assertIn("python3 -I -B ", lines[0])
                self.assertIn("%s --root %s --session %s on --user <your-id> --platform %s"
                              % (_hostcase.quote(SCRIPT), _hostcase.quote(_hostcase.expected_root(self.root)), _hostcase.quote("s9"), platform), lines[0])
                self.assertIn("export OPTIMAX_USER", lines[0])
                self.assertFalse((self.root / "model-perf").exists())
                self.assertIsNone(self.pinned())
        with self.subTest(history="imported session is not an owner"):
            self._imported_session_does_not_select_or_block_a_user()

    def test_unresolved_status_points_back_to_status_without_activating(self):
        self.good("s1", "on", user="bob")
        self.pin_file().unlink()
        ledger = self.root / "model-perf" / "bob-model-perf.csv"
        before = ledger.read_bytes()
        for login, placeholder in ((None, "<your-id>"), ("alice", "<chosen-id>")):
            with self.subTest(login=login):
                if login:
                    self.gh_user(login)
                done = self.run_user("s9", "status")
                self.assertEqual(done.returncode, 1)
                self.assertIn("--session %s status --user " % _hostcase.quote("s9") + placeholder, done.stderr)
                self.assertIn("Ask the user once", done.stderr)
                self.assertNotIn(" on --user", done.stderr)
                self.assertEqual(ledger.read_bytes(), before)
                self.assertEqual(list(ledger.parent.glob("*.csv")), [ledger])
                self.assertIsNone(self.pinned())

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
        self.gh_user("alice")

        def assert_continuity(env=None):
            done = self.run_user("s2", "status", env=env)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("--user auto needs a choice", done.stderr)
            self.assertEqual(bob.read_bytes(), before)
            self.assertIsNone(self.pinned())
            self.assertFalse(self.ledger(self.root, "alice").exists())

        assert_continuity()  # no team setting
        (self.root / ".optimax").mkdir()
        (self.root / ".optimax" / "team.json").write_text(json.dumps({"schema": 1, "sync": "on"}), encoding="utf-8")
        with self.subTest(sync="uncommitted"):
            assert_continuity()
        cc.git(self.root, "add", ".optimax/team.json")
        tree = cc.git(self.root, "write-tree").strip()
        head = cc.git(self.root, "commit-tree", tree, "-p", "HEAD", "-m", "team sync").strip()
        cc.git(self.root, "update-ref", "HEAD", head)
        with self.subTest(sync="opted out"):
            assert_continuity(env={"OPTIMAX_SYNC": "0"})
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
            # The project root is a random temp path that can itself contain "gh".
            self.assertNotIn(word, text.replace(str(self.root), "").replace("github.com", ""), word)

    def test_the_pin_file_is_not_a_ledger_and_is_never_inside_model_perf(self):
        self.gh_user("alice")
        self.good("s1", "on")
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["alice-model-perf.csv"])


# ---------------------------------------------------------------- batch 2 (package R9c)
# `--user auto` in any letter case, the ready `on` command quoting, one timestamp grammar for the controller and the
# ladder, receipt commands and unverified runs in the templates and status, one-line `--json` templates, dash-led
# session ids and the Codex env-default refusal.

class UserAutoLetterCaseTests(UserCase):
    def test_auto_in_any_letter_case_resolves_like_auto(self):
        self.gh_user("alice")
        for value in ("auto", "AUTO", "Auto", "aUtO"):
            with self.subTest(value=value):
                done = self.run_user("s-%s" % value.lower() + str(len(value)), "status", user=value)
                self.assertEqual(done.returncode, 0, done.stderr)
                result = json.loads(done.stdout)
                self.assertEqual(result["user_id"], "alice")
                self.assertEqual(result["user"], "alice")

    def test_auto_in_any_letter_case_asks_when_nothing_is_known(self):
        for value in ("AUTO", "Auto"):
            with self.subTest(value=value):
                done = self.run_user("s9", "status", user=value)
                self.assertEqual(done.returncode, 1)
                self.assertIn("--user auto found no user id", done.stderr)
                self.assertFalse((self.root / "model-perf").exists())


class ReadyCommandQuotingTests(unittest.TestCase):
    """_ready_command quotes a path like activation._shell_path (one rule, one placeholder fallback)."""

    def command(self, root, windows):
        with patch.object(performance.sys, "platform", "win32" if windows else "linux"), \
                patch.object(activation, "_WINDOWS", windows):
            return performance._ready_command(root, "sess", "claude")("me")

    def test_windows_roots_with_expandable_characters_get_the_placeholder(self):
        for root in ("C:\\a$b", "C:\\a`b", 'C:\\a"b', "C:\\a%b%", "C:\\a!b", "C:\\!NAME!\\proj", "C:\\\\server\\share", "C:\\proj\\", "C:\\a\\\\b"):
            with self.subTest(root=root):
                text = self.command(root, True)
                self.assertIn('--root "<project-root>"', text)
                self.assertNotIn(root, text)

    def test_windows_plain_roots_stay_in_double_quotes(self):
        text = self.command("C:\\work\\proj", True)
        self.assertIn('--root "C:\\work\\proj"', text)

    def test_posix_quoting_is_unchanged(self):
        text = self.command("/tmp/a b", False)
        self.assertIn("--root '/tmp/a b'", text)


class DashSessionCommandTests(unittest.TestCase):
    """A session id that starts with a dash is printed as --session=<id>, never as a separate word a parser reads
    as another option."""

    def test_ready_command(self):
        for windows in (False, True):
            with self.subTest(windows=windows):
                with patch.object(activation, "_WINDOWS", windows), \
                        patch.object(_hostcase, "is_windows", return_value=windows):
                    text = performance._ready_command("/tmp/p", "-abc", "claude")("me")
                    self.assertIn(" --session=%s on --user me" % _hostcase.quote("-abc"), text)
                    self.assertNotIn("--session -abc", text)
                    self.assertIn(" --session %s on --user me" % _hostcase.quote("abc"),
                                  performance._ready_command("/tmp/p", "abc", "claude")("me"))

    def check_printed_commands_parse_with_performance_py(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            text = performance._ready_command(str(root), "-abc", "claude")("bob")
            self.assertIn(" --session=%s on --user bob" % _hostcase.quote("-abc"), text)
            if len(str(root)) > 300:
                self.assertIn("<project-root>", text)
            command = _hostcase.split(text)
            command = [str(root) if arg == '<project-root>' else arg for arg in command]
            done = subprocess.run(command, capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, HOME=directory))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["session"], "-abc")
            engine = Engine(root, "bob")
            template = engine._templates("-abc", engine._state(engine._load()), "claude", windows=False)["assess_json_template"]
            self.assertIn(" --session=-abc assess --json ", template)
            if len(str(root)) > 300:
                self.assertIn("<project-root>", template)
            with patch.object(_hostcase, "is_windows", return_value=False):
                command = _hostcase.split(template)
            replacements = {'<project-root>': str(root), '<run_id>': 'r', '<integer 0-5>': '5',
                            '<model id from the receipt>': 'm', '<effort from the receipt>': 'high',
                            '<agent or thread id>': 'a', '<true|false>': 'true'}
            for index, arg in enumerate(command):
                for placeholder, value in replacements.items():
                    arg = arg.replace(placeholder, value)
                command[index] = arg
            done = subprocess.run(command, capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, HOME=directory))
            self.assertEqual(done.returncode, 1)
            self.assertIn('unknown run_id', done.stderr)  # parsed and reached the controller

    def test_mutated_printed_command_is_rejected(self):
        original = performance._ready_command

        def broken(*args, **kwargs):
            ready = original(*args, **kwargs)
            return lambda user: ready(user).replace('--root', '--broken-root')

        with patch.object(performance, '_ready_command', side_effect=broken):
            with self.assertRaises(AssertionError):
                self.check_printed_commands_parse_with_performance_py()

    def test_the_printed_commands_parse_with_performance_py(self):
        # The short real root and the synthetic long root: the long case needs no real
        # long directory, so this HOST_QUOTING entry has no skip path on any host.
        self.check_printed_commands_parse_with_performance_py()
        self.check_printed_commands_parse_with_synthetic_long_root()

    def test_the_printed_commands_parse_with_performance_py_on_a_windows_like_host(self):
        with patch.object(activation, "_WINDOWS", True), \
                patch.object(_hostcase, "is_windows", return_value=True):
            self.check_printed_commands_parse_with_performance_py()

    def check_printed_commands_parse_with_synthetic_long_root(self):
        # The >300 branch needs no real long directory: a synthetic root string is long
        # enough for _shell_path to substitute <project-root>, and the short real root
        # below stands in for the placeholder when the command actually runs. This is the
        # HOST_QUOTING long-root case that needs no skip at all, so it passes on a
        # Windows host without long-path support too.
        synthetic_root = "/" + "a" * 320
        self.assertGreater(len(synthetic_root), 300)
        text = performance._ready_command(synthetic_root, "-abc", "claude")("bob")
        self.assertIn("<project-root>", text)
        self.assertNotIn(synthetic_root, text)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            command = [str(root) if arg == '<project-root>' else arg for arg in _hostcase.split(text)]
            done = subprocess.run(command, capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, HOME=directory))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["session"], "-abc")
            engine = Engine(root, "bob")
            state = engine._state(engine._load())
            real_root = engine.root
            engine.root = synthetic_root
            try:
                template = engine._templates("-abc", state, "claude", windows=False)["assess_json_template"]
            finally:
                engine.root = real_root
            self.assertIn("--root '<project-root>'", template)
            self.assertNotIn(synthetic_root, template)
            with patch.object(_hostcase, "is_windows", return_value=False):
                command = _hostcase.split(template)
            replacements = {'<project-root>': str(root), '<run_id>': 'r', '<integer 0-5>': '5',
                            '<model id from the receipt>': 'm', '<effort from the receipt>': 'high',
                            '<agent or thread id>': 'a', '<true|false>': 'true'}
            for index, arg in enumerate(command):
                for placeholder, value in replacements.items():
                    arg = arg.replace(placeholder, value)
                command[index] = arg
            done = subprocess.run(command, capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, HOME=directory))
            self.assertEqual(done.returncode, 1)
            self.assertIn('unknown run_id', done.stderr)  # parsed and reached the controller

    def test_a_synthetic_long_root_prints_the_placeholder_without_a_long_path(self):
        self.check_printed_commands_parse_with_synthetic_long_root()

    def test_long_root_mkdir_skips_instead_of_erroring_on_a_long_path_host(self):
        """A real long path past the host limit (winerror 3/206 on Windows) is a host limit, so it
        skips; it is no longer reachable from the HOST_QUOTING entry above, which uses a synthetic
        root instead. The mkdir is faked here, so this test needs no long path itself."""
        injected = OSError("The filename or extension is too long.")
        injected.winerror = 206

        real_mkdir = Path.mkdir

        def long_root_mkdir_long_paths_cannot_make(path, *args, **kwargs):
            if len(str(path)) > 300:
                try:
                    raise injected
                except OSError as exc:
                    if os.name == "nt" and getattr(exc, "winerror", None) in (3, 206):
                        raise unittest.SkipTest("host cannot create ordinary long paths: %s" % exc) from exc
                    raise
            return real_mkdir(path, *args, **kwargs)

        # Only this module's os sees "nt" (pathlib keeps the real os on POSIX); the mkdir fake
        # delegates short paths to the real one, and the long path reaches its winerror branch.
        fake_os = types.SimpleNamespace(**vars(os))
        fake_os.name = "nt"
        with patch.dict(globals(), {"os": fake_os}), patch.object(Path, "mkdir", long_root_mkdir_long_paths_cannot_make):
            with self.assertRaisesRegex(unittest.SkipTest, "host cannot create ordinary long paths"):
                long_root_mkdir_long_paths_cannot_make(Path("/", "a" * 320))

    def test_templates(self):
        for windows, word in ((False, "-abc"), (True, '"-abc"')):
            with self.subTest(windows=windows):
                with tempfile.TemporaryDirectory() as directory:
                    engine = Engine(Path(directory), "u1")
                    engine.set_enabled("-abc", True)
                    templates = engine._templates("-abc", engine._state(engine._load()), "claude", windows=windows)
                    for key in ("prepare_template", "assess_json_template"):
                        self.assertIn(" --session=%s " % word, templates[key])
                        self.assertNotIn(" --session %s" % word, templates[key])


class WindowsJsonTemplateTests(unittest.TestCase):
    def test_templates_use_powershell_stop_parsing_and_preserve_json(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = Engine(Path(directory), "u1")
            state = {"runs": {}}
            with patch.object(performance.sys, "platform", "win32"):
                templates = engine._templates("s1", state, "claude")
            for key in ("prepare_json_template", "prepare_advisor_json_template", "assess_json_template"):
                with self.subTest(key=key):
                    command = templates[key]
                    self.assertIn(" --json --% ", command)
                    argument = command.split(" --json --% ", 1)[1]
                    with patch.object(_hostcase, "is_windows", return_value=True):
                        parsed = _hostcase.split(argument)
                    self.assertEqual(len(parsed), 1)
                    self.assertTrue(parsed[0].startswith('{"'))
                    self.assertIn('"', parsed[0])
            filled = templates["assess_json_template"]
            for old, new in (("<run_id>", "abc"), ("<integer 0-5>", "5"),
                             ("<model id from the receipt>", "model"), ("<effort from the receipt>", "high"),
                             ("<agent or thread id>", "agent"), ("<true|false>", "true")):
                filled = filled.replace(old, new)
            with patch.object(_hostcase, "is_windows", return_value=True):
                payload = _hostcase.split(filled.split(" --json --% ", 1)[1])
            self.assertEqual(len(payload), 1)
            self.assertEqual(json.loads(payload[0])["execution_id"], "agent")
            self.assertIn("PowerShell", templates["assess_instruction"])
            self.assertIn("request file", templates["assess_instruction"])


class TimestampGrammarTests(unittest.TestCase):
    """performance._parse_timestamp and ladder._timestamp read exactly the same forms, on every Python."""

    SAMPLES = (
        "2026-12-04T10:00:00Z", "2026-12-04T10:00:00+00:00", "2026-12-04T10:00:00+0000", "2026-12-04T10:00:00+00",
        "2026-12-04 10:00:00-05", "2026-12-04T10:00Z", "2026-12-04T10:00:00.5Z", "2026-12-04T10:00:00,5Z",
        "2026-12-04T10:00:00.123456789Z", "2026-12-04T10:00:00.1234567890Z", "2026-12-04T10:00:00,Z",
        "2026-12-04T10:00:00.Z", "2026-12-04T10:00:00+0175", "2026-12-04T10:00:00+01:60",
        "2026-12-04T10:00:00+24:00", "2026-12-04T10:00:00", "2026-12-04", "20261204T100000Z", "2026-12-04T10:00:00z",
        "2026-12-04T24:00:00Z", "2026-13-04T10:00:00Z", "2026-12-04T10:00:60Z", "2026-12-04T10:00:00+00:00\n",
        " 2026-12-04T10:00:00Z", "", None, 5, "0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-23:59",
        "\u0662\u0660\u0662\u0666-12-04T10:00:00Z", "2026-12-04T10:00:00+01:00:30",
    )

    @staticmethod
    def outcome(function, text):
        try:
            return str(function(text) - datetime(2000, 1, 1, tzinfo=timezone.utc))
        except ValueError:
            return None

    def test_both_sides_accept_and_reject_the_same_inputs_with_the_same_instant(self):
        for text in self.SAMPLES:
            with self.subTest(text=text):
                self.assertEqual(self.outcome(performance._parse_timestamp, text),
                                 self.outcome(ladder._timestamp, text))

    def test_the_controller_reuses_the_ladder_grammar(self):
        # the stricter grammar: offset minutes above 59 and more than nine fraction digits are refused
        for text in ("2026-12-04T10:00:00+0175", "2026-12-04T10:00:00+01:60", "2026-12-04T10:00:00.1234567890Z"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    performance._parse_timestamp(text)
        # and the comma fraction the ladder documents is read by the controller too
        self.assertEqual(performance._parse_timestamp("2026-12-04T10:00:00,5Z").microsecond, 500000)

    def test_the_controller_keeps_the_stored_offset(self):
        self.assertEqual(performance._parse_timestamp("2026-12-04 10:00:00-05").isoformat(),
                         "2026-12-04T10:00:00-05:00")


RECEIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts" / "receipt.py"


class ReceiptCommandInTheTemplatesTests(cc.ControllerCase):
    """RT-rtB-1: on and status print the exact receipt.py command of the host next to the assess template."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def test_receipt_expectations_under_windows_formatting(self):
        command = performance._receipt_commands(["claude"], "s1", None, windows=True)[0]
        result = {"receipt_command": command,
                  "assess_instruction": "receipt_command verified tell the user"}
        with patch.object(_hostcase, "is_windows", return_value=True), patch.object(self, "ok", return_value=result):
            self.test_claude_on_and_status_carry_the_claude_receipt_command()
            result["receipt_command"] = performance._receipt_commands(["codex"], "s1", None, windows=True)[0]
            self.test_codex_carries_the_codex_receipt_command()
            result["receipt_command"] = "\n".join(performance._receipt_commands(["claude", "codex"], "s1", None, windows=True))
            self.test_unknown_host_names_both_commands()
            for host, flag in (("claude", "--session-id=-dash-1"), ("codex", "--parent-thread=-dash-1")):
                command = performance._receipt_commands([host], "-dash-1", None, windows=True)[0]
                self.assertIn(flag, _hostcase.split(command))

    def test_claude_on_and_status_carry_the_claude_receipt_command(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "claude")
        expected = "python3 -I -B %s claude --agent-id <agentId> --session-id %s" % (_hostcase.quote(RECEIPT), _hostcase.quote("s1"))
        self.assertEqual(on["receipt_command"], expected)
        self.assertEqual(self.ok(self.root, "u1", "s1", "status", "--platform", "claude")["receipt_command"],
                         expected)
        self.assertIn("receipt_command", on["assess_instruction"])
        self.assertIn("verified", on["assess_instruction"])
        self.assertIn("tell the user", on["assess_instruction"].lower())

    def test_codex_carries_the_codex_receipt_command(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.assertEqual(on["receipt_command"], "python3 -I -B %s codex --parent-thread %s "
                         "--task-name /root/ox_<run_id first 12> "
                         "--since <launch timestamp minus one day, ISO 8601 UTC with Z>" % (_hostcase.quote(RECEIPT), _hostcase.quote("s1")))

    def test_unknown_host_names_both_commands(self):
        on = self.ok(self.root, "u1", "s1", "on")
        self.assertIn(" claude --agent-id <agentId> --session-id " + _hostcase.quote("s1"), on["receipt_command"])
        self.assertIn(" codex --parent-thread %s " % _hostcase.quote("s1"), on["receipt_command"])

    def test_no_receipt_command_when_the_session_is_off(self):
        self.ok(self.root, "u1", "s1", "on")
        off = self.ok(self.root, "u1", "s1", "off")
        for key in ("receipt_command", "assess_instruction"):
            self.assertNotIn(key, off)

    def on_with_dash_session(self, session, platform):
        done = subprocess.run([sys.executable, "-I", "-B", str(cc.SCRIPT), "--root", str(self.root), "--user", "u1",
                               "--session=" + session, "on", "--platform", platform],
                              capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_receipt_parser_check_uses_test_interpreter_without_python3_alias(self):
        real_run = subprocess.run
        receipt_calls = []

        def run_without_alias(argv, *args, **kwargs):
            if len(argv) > 3 and Path(argv[3]).name == "receipt.py":
                receipt_calls.append(argv)
                self.assertEqual(argv[0], sys.executable, "receipt check must not depend on a python3 alias")
            return real_run(argv, *args, **kwargs)

        with patch("subprocess.run", side_effect=run_without_alias):
            self.test_the_printed_receipt_forms_are_accepted_by_receipt_py_for_an_id_with_a_leading_dash()
        self.assertEqual(len(receipt_calls), 2)

    def test_the_printed_receipt_forms_are_accepted_by_receipt_py_for_an_id_with_a_leading_dash(self):
        on = self.on_with_dash_session("-dash-1", "claude")
        words = _hostcase.split(on["receipt_command"].replace("<agentId>", "agent-x"))
        self.assertEqual(words[:3], ["python3", "-I", "-B"])
        self.assertIn("--session-id=-dash-1", words)
        done = subprocess.run([sys.executable] + words[1:] + ["--projects-dir=" + str(self.base / "none")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(json.loads(done.stderr)["error"], "not_found", done.stderr)
        codex = _hostcase.split(self.on_with_dash_session("-dash-2", "codex")["receipt_command"]
                            .replace("<run_id first 12>", "abc")
                            .replace("<launch timestamp minus one day, ISO 8601 UTC with Z>", "2026-12-03T00:00:00Z"))
        self.assertEqual(codex[:3], ["python3", "-I", "-B"])
        self.assertIn("--parent-thread=-dash-2", codex)
        done = subprocess.run([sys.executable] + codex[1:] + ["--sessions-dir=" + str(self.base / "none")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(json.loads(done.stderr)["error"], "not_found", done.stderr)


class PrepareCarriesTheReceiptCommandTests(cc.ControllerCase):
    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")

    def test_codex_prepare_names_the_run_marker_in_the_receipt_command(self):
        run = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=cc.CODEX_MODELS, available_steps=list(range(6))))
        self.assertIn(" codex --parent-thread %s --task-name /root/ox_%s --since " % (_hostcase.quote("s1"), run["run_id"][:12]),
                      run["receipt_command"])
        self.assertNotIn("[_<label>]", run["receipt_command"])
        self.assertIn("receipt.py", run["receipt_command"])

    def test_claude_prepare_names_the_claude_form(self):
        run = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="claude", role="executor", tier="low", models=cc.CLAUDE_MODELS, available_steps=list(range(7))))
        self.assertIn(" claude --session-id %s --run-id " % _hostcase.quote("s1") + run["run_id"], run["receipt_command"])


class UnverifiedAssessmentsAreFlaggedTests(cc.ControllerCase):
    """RT-rtB-1: status says which runs were assessed with verified false and tells the agent to tell the user."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")

    def prepared(self):
        return self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=cc.CODEX_MODELS, available_steps=list(range(6))))

    def assess(self, run, verified, execution="e-%s"):
        return self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=run["run_id"], score=4, effective_model_id=run["model_id"], effective_effort=run["effort"],
            execution_id=execution % run["run_id"][:6], verified=verified))

    def test_status_lists_runs_assessed_unverified_and_counts_them(self):
        good, bad = self.prepared(), self.prepared()
        self.assess(good, True)
        self.assess(bad, False)
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertEqual(status["unverified_runs_count"], 1)
        self.assertEqual([item["run_id"] for item in status["unverified_runs"]], [bad["run_id"]])
        self.assertIn("tell the user", status["unverified_runs_hint"].lower())
        self.assertIn("receipt", status["unverified_runs_hint"])

    def test_nothing_is_flagged_when_every_assessment_is_verified(self):
        self.assess(self.prepared(), True)
        status = self.ok(self.root, "u1", "s1", "status")
        for key in ("unverified_runs", "unverified_runs_count", "unverified_runs_hint"):
            self.assertNotIn(key, status)

    def test_an_abandoned_run_is_not_reported_as_a_missing_receipt(self):
        run = self.prepared()
        self.ok(self.root, "u1", "s1", "abandon", run["run_id"])
        self.assertNotIn("unverified_runs", self.ok(self.root, "u1", "s1", "status"))

    def test_an_unverified_receipt_whose_execution_id_merely_starts_with_abandoned_is_still_flagged(self):
        """P2a-C2R1-03: only the execution id `abandoned-<run_id>` that `abandon` writes means abandoned."""
        run = self.prepared()
        result = self.assess(run, False, execution="abandoned-%s-from-a-helper")
        self.assertIn("tell the user", result["unverified_notice"].lower())
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertEqual([item["run_id"] for item in status["unverified_runs"]], [run["run_id"]])

    def test_another_sessions_unverified_runs_are_not_this_sessions_count(self):
        run = self.prepared()
        self.assess(run, False)
        self.ok(self.root, "u1", "s2", "on")
        self.assertNotIn("unverified_runs", self.ok(self.root, "u1", "s2", "status"))

    def test_assess_returns_the_unverified_notice_on_record_and_identical_retry(self):
        run = self.prepared()
        first = self.assess(run, False)
        path = self.ledger(self.root, "u1")
        before = path.read_bytes()
        retry = self.assess(run, False)
        self.assertIn("tell the user", first["unverified_notice"].lower())
        self.assertIn("unverified", first["exclusions"])
        self.assertEqual(retry, first)
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn("unverified_notice", self.assess(self.prepared(), True))


class OneLineJsonTemplatesTests(cc.ControllerCase):
    """RT-rtA-2: headless-safe forms, one command per call: --json '<one line>', no heredoc, no semicolon."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def test_on_and_status_carry_one_line_json_templates(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        for key, command in (("prepare_json_template", "prepare"), ("prepare_advisor_json_template", "prepare"),
                             ("assess_json_template", "assess")):
            with self.subTest(key=key):
                text = on[key]
                self.assertEqual(self.ok(self.root, "u1", "s1", "status", "--platform", "codex")[key], text)
                self.assertNotIn("\n", text)
                self.assertNotIn("<<", text)
                self.assertNotIn(";", text)
                opening = ' --json --% "{\\"' if sys.platform == "win32" else " --json '{"
                self.assertIn(" %s%s" % (command, opening), text)
                self.assertTrue(text.startswith("python3 -I -B "))
        for role, key in (("executor", "prepare_json_template"), ("advisor", "prepare_advisor_json_template")):
            fragment = '"role":"%s"' % role
            if sys.platform == "win32":
                fragment = fragment.replace('"', '\\"')
            self.assertIn(fragment, on[key])

    def test_on_and_status_assertions_accept_windows_templates(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        templates = engine._templates("s1", engine._state(engine._load()), "codex", windows=True)
        with patch.object(self, "ok", return_value=templates), patch.object(performance.sys, "platform", "win32"):
            self.test_on_and_status_carry_one_line_json_templates()

    @_hostcase.needs_posix_shell
    def test_a_filled_json_template_runs_as_written(self):
        self.ok(self.root, "u1", "s1", "on")
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_json_template"]
        filled = template.replace("<low|medium|high|design>", "medium").replace(
            '{"<family>":"<model id>"}', json.dumps(cc.CODEX_MODELS)).replace(
            "[<supported rung indices>]", "[0,1,2,3,4,5]")
        done = subprocess.run(["bash", "-c", filled], capture_output=True, text=True, env=self.env, timeout=60,
                              cwd=str(self.base))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["tier"], "medium")

    def test_the_windows_form_is_one_line_with_a_quoted_argument(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        templates = engine._templates("s1", engine._state(engine._load()), "claude", windows=True)
        text = templates["assess_json_template"]
        self.assertNotIn("\n", text)
        self.assertIn(' assess --json --% "{\\"run_id\\":\\"<run_id>\\"', text)
        self.assertIn('--root "%s"' % self.root, text)


class CodexEnvDefaultControllerTests(UserCase):
    """RT-rtU-3: an auto:env source the shell cannot back is refused with a way forward."""

    def test_the_refusal_names_the_variable_and_the_explicit_on(self):
        done = self.run_user("s1", "--platform", "codex", "on", "--source", "auto:env", user="bob")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        for needle in ("auto:env", "not backed", "OPTIMAX_DEFAULT", "rerun `on` without --source"):
            self.assertIn(needle, done.stderr)
        self.assertFalse((self.root / "model-perf").exists())

    def test_the_explicit_on_it_recommends_works(self):
        result = self.good("s1", "--platform", "codex", "on", user="bob")
        self.assertEqual(result["session_state"], "on")
        self.assertEqual(result["source"], "explicit")

    def test_a_backed_env_default_still_activates(self):
        result = self.good("s1", "--platform", "codex", "on", "--source", "auto:env", user="bob",
                           env={"OPTIMAX_DEFAULT": "on"})
        self.assertEqual(result["source"], "auto:env")


class GuardSelfTestAfterOnTests(cc.ControllerCase):
    """RT-rtB-3: `on` on Codex says, as its own key, to run the guard self-test right after."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def test_on_for_codex_carries_the_required_next_step(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        step = on["required_next_step"]
        self.assertIn("Right after `on`", step)
        self.assertIn("ox_guard_selftest", step)
        self.assertIn("Optimax guard active", step)
        self.assertEqual(on["guard_self_test"]["task_name"], "ox_guard_selftest")

    def test_admitted_self_test_does_not_by_itself_diagnose_trust(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        for text in (on["required_next_step"], on["guard_self_test"]["instruction"], activation._SELF_TEST_LINE):
            self.assertIn("PreToolUse", text)
            for needle in ("OPTIMAX_GUARD", "OPTIMAX_AUTOACTIVATE", "session", "root", "hook delivery"):
                self.assertIn(needle, text)
            self.assertNotIn("hooks are not trusted", text)

    def test_other_outputs_do_not_carry_it(self):
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "on", "--platform", "claude"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s2", "on"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "status", "--platform", "codex"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "off", "--platform", "codex"))


if __name__ == "__main__":
    unittest.main()
