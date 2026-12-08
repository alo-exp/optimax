"""Activation-aware controller behavior: --scope defaults, --source, session_state and old-reader compatibility."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
sys.path.insert(0, str(SCRIPTS))
import activation
from performance import Engine

SCRIPT = SCRIPTS / "performance.py"
OLD_COMMIT = "4a39c1e"  # released v0.2.0 controller


class ActivationControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "project"
        self.home = base / "home"
        self.root.mkdir()
        self.home.mkdir()
        self.user_prefs = base / "prefs" / "activation.json"
        self.project_prefs = self.root / ".optimax" / "activation.local.json"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("OPTIMAX_")}
        self.env.update(HOME=str(self.home), OPTIMAX_PREFS_PATH=str(self.user_prefs))
        patcher = patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in list(os.environ):
            if key.startswith("OPTIMAX_"):
                del os.environ[key]
        os.environ.update(HOME=str(self.home), OPTIMAX_PREFS_PATH=str(self.user_prefs))

    def run_cli(self, *arguments, session="s1", user="alice", env=None):
        command = [sys.executable, "-I", str(SCRIPT), "--root", str(self.root), "--user", user,
                   "--session", session, *arguments]
        return subprocess.run(command, text=True, capture_output=True, env=env or self.env)

    def ok(self, *arguments, **kwargs):
        result = self.run_cli(*arguments, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def ledger(self, user="alice"):
        return self.root / "model-perf" / (user + "-model-perf.csv")

    def ledger_bytes(self, user="alice"):
        path = self.ledger(user)
        return path.read_bytes() if path.exists() else None

    def session_rows(self):
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            return [json.loads(row["data"]) for row in csv.DictReader(stream) if row["event_type"] == "session"]

    def rewrite_sessions(self, change):
        path = self.ledger()
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            fields = reader.fieldnames
            rows = list(reader)
        for row in rows:
            if row["event_type"] == "session":
                data = json.loads(row["data"])
                change(data)
                row["data"] = json.dumps(data, separators=(",", ":"), sort_keys=True)
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    # --- scope -------------------------------------------------------------

    def test_on_scope_project_writes_project_pref_and_reports_record(self):
        result = self.ok("on", "--scope", "project")
        record = json.loads(self.project_prefs.read_text(encoding="utf-8"))
        self.assertEqual((record["default"], record["scope"], record["user_id"]), ("on", "project", "alice"))
        self.assertEqual(result["activation_default"], record)
        self.assertFalse(self.user_prefs.exists())
        self.assertTrue(result["enabled"])

    def test_on_scope_user_writes_user_pref_only(self):
        result = self.ok("on", "--scope", "user")
        record = json.loads(self.user_prefs.read_text(encoding="utf-8"))
        self.assertEqual((record["default"], record["scope"]), ("on", "user"))
        self.assertEqual(result["activation_default"], record)
        self.assertFalse(self.project_prefs.exists())

    def test_off_scope_writes_default_off(self):
        self.ok("on", "--scope", "project")
        result = self.ok("off", "--scope", "project")
        record = json.loads(self.project_prefs.read_text(encoding="utf-8"))
        self.assertEqual(record["default"], "off")
        self.assertEqual(result["activation_default"]["default"], "off")
        self.assertFalse(result["enabled"])
        self.check_concurrent_scope_ordering()

    def check_concurrent_scope_ordering(self):
        on, off = Engine(self.root, "alice"), Engine(self.root, "alice")
        on_before_default, off_observed = threading.Event(), threading.Event()
        write_default, poll_lock = activation.write_default, off._poll_lock

        def pause_on(root, scope, user, enabled):
            if enabled:
                on_before_default.set()
                if not off_observed.wait(10):
                    raise AssertionError("off did not contend for the lock or finish")
            return write_default(root, scope, user, enabled)

        def observe_off_lock(attempt, busy, pause):
            def observed_attempt():
                try:
                    return attempt()
                except OSError as error:
                    if busy(error):
                        off_observed.set()
                    raise
            return poll_lock(observed_attempt, busy, pause)

        def turn_off():
            try:
                return off.set_enabled("s1", False, scope="project")
            finally:
                off_observed.set()

        with patch.object(activation, "write_default", side_effect=pause_on), \
                patch.object(off, "_poll_lock", side_effect=observe_off_lock), ThreadPoolExecutor(2) as pool:
            turning_on = pool.submit(on.set_enabled, "s1", True, scope="project")
            self.assertTrue(on_before_default.wait(10), "on did not reach preference publication")
            turning_off = pool.submit(turn_off)
            self.assertEqual(turning_on.result(timeout=10)["activation_default"]["default"], "on")
            self.assertEqual(turning_off.result(timeout=10)["activation_default"]["default"], "off")
        final = off.status("s1")
        self.assertEqual((final["session_state"], final["activation"]["default"]), ("off", "off"))

    def _user_scope_refuses_ledger_target_and_parent_alias_before_mutation(self):
        engine = Engine(self.root, "alice")
        engine.set_enabled("s1", True)
        run = engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1"}, [0])
        engine.assess(run["run_id"], 4, run["model_id"], run["effort"], "e1", True)
        target = engine.path
        alias = self.root / "ledger-alias"
        alias.symlink_to(target.parent, target_is_directory=True)
        before = target.read_bytes()
        for path in (target, alias / target.name):
            with self.subTest(path=path):
                target.write_bytes(before)
                with patch.dict(os.environ, OPTIMAX_PREFS_PATH=str(path)):
                    with self.assertRaisesRegex(ValueError, "preference path.*ledger"):
                        engine.set_enabled("s1", False, scope="user")
                self.assertEqual(target.read_bytes(), before, "scoped off must not change the ledger")

    def _user_scope_rechecks_target_at_preference_publication(self):
        engine = Engine(self.root, "alice")
        engine.set_enabled("s1", True)
        alias = self.root / "prefs-alias"
        pref_dir = self.user_prefs.parent
        pref_dir.mkdir()
        alias.symlink_to(pref_dir, target_is_directory=True)
        real_fsync = os.fsync

        def redirect_pref_parent(fd):
            real_fsync(fd)
            if tuple(pref_dir.glob(".*.tmp")) and alias.resolve() == pref_dir.resolve():
                # Redirect after preflight and after the preference temp file was written.
                alias.unlink()
                alias.symlink_to(engine.directory, target_is_directory=True)

        with patch.dict(os.environ, OPTIMAX_PREFS_PATH=str(alias / engine.path.name)):
            with patch.object(os, "fsync", side_effect=redirect_pref_parent):
                result = engine.set_enabled("s1", False, scope="user")
        self.assertEqual(engine.status("s1")["session_state"], "off")
        self.assertIn("ledger", result["activation_default_error"])

    def test_without_scope_no_pref_and_no_activation_default_key(self):
        result = self.ok("on")
        self.assertNotIn("activation_default", result)
        self.assertFalse(self.project_prefs.exists())
        self.assertFalse(self.user_prefs.exists())

    def test_scope_rejected_for_other_commands(self):
        for command in ("status", "prepare", "assess", "import-history", "adopt-policy", "relocate"):
            with self.subTest(command=command):
                result = self.run_cli(command, "--scope", "project")
                self.assertEqual(result.returncode, 1)
                self.assertIn("--scope is only valid for on and off", result.stderr)
        self.assertFalse(self.project_prefs.exists())
        self.assertIsNone(self.ledger_bytes())

    def test_invalid_scope_value_rejected(self):
        self.assertEqual(self.run_cli("on", "--scope", "galaxy").returncode, 1)
        self.assertIsNone(self.ledger_bytes())

    # --- source ------------------------------------------------------------

    def test_source_rejected_for_non_on_commands(self):
        for command in ("status", "off", "prepare"):
            with self.subTest(command=command):
                result = self.run_cli(command, "--source", "explicit")
                self.assertEqual(result.returncode, 1)
                self.assertIn("--source is only valid for on", result.stderr)
        self.assertIsNone(self.ledger_bytes())

    def test_explicit_source_recorded_and_reported(self):
        result = self.ok("on")
        self.assertEqual(result["source"], "explicit")
        self.assertEqual(self.session_rows()[-1]["source"], "explicit")

    def test_auto_source_refused_without_backing_and_ledger_untouched(self):
        for source in ("auto:project", "auto:env", "auto:user"):
            with self.subTest(source=source):
                result = self.run_cli("on", "--source", source)
                self.assertEqual(result.returncode, 1)
                self.assertIn("not backed", result.stderr)
                self.assertIsNone(self.ledger_bytes())

    def test_auto_source_refused_when_default_is_off(self):
        activation.write_default(self.root, "project", "alice", False)
        result = self.run_cli("on", "--source", "auto:project")
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(self.ledger_bytes())

    def test_auto_source_refused_when_source_differs(self):
        activation.write_default(self.root, "project", "alice", True)
        result = self.run_cli("on", "--source", "auto:user")
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(self.ledger_bytes())

    def test_auto_source_refused_when_kill_switch_set(self):
        activation.write_default(self.root, "project", "alice", True)
        env = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        result = self.run_cli("on", "--source", "auto:project", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(self.ledger_bytes())

    def test_auto_source_refused_for_user_mismatch(self):
        activation.write_default(self.root, "project", "alice", True)
        result = self.run_cli("on", "--source", "auto:project", user="mallory")
        self.assertEqual(result.returncode, 1)
        self.assertIn("user", result.stderr)
        self.assertIsNone(self.ledger_bytes("mallory"))

    def test_auto_project_accepted_when_backed(self):
        activation.write_default(self.root, "project", "alice", True)
        result = self.ok("on", "--source", "auto:project")
        self.assertEqual(result["source"], "auto:project")
        self.assertEqual(result["session_state"], "on")
        self.assertEqual(self.session_rows()[-1]["source"], "auto:project")

    def test_auto_user_accepted_when_backed(self):
        activation.write_default(self.root, "user", "alice", True)
        self.assertEqual(self.ok("on", "--source", "auto:user")["source"], "auto:user")

    def test_auto_env_accepted_when_backed(self):
        env = dict(self.env, OPTIMAX_DEFAULT="on")
        result = self.ok("on", "--source", "auto:env", env=env)
        self.assertEqual(result["source"], "auto:env")

    def test_auto_source_with_scope_is_allowed_and_writes_default(self):
        activation.write_default(self.root, "user", "alice", True)
        result = self.ok("on", "--source", "auto:user", "--scope", "user")
        self.assertEqual(result["activation_default"]["scope"], "user")

    def test_python_api_rejects_unknown_source_and_off_with_auto(self):
        engine = Engine(self.root, "alice")
        with self.assertRaises(ValueError):
            engine.set_enabled("s1", True, source="auto:bogus")
        with self.assertRaises(ValueError):
            engine.set_enabled("s1", False, source="auto:project")
        self.assertIsNone(self.ledger_bytes())

    def test_python_api_scope_and_source_mirror(self):
        engine = Engine(self.root, "alice")
        result = engine.set_enabled("s1", True, source="explicit", scope="project")
        self.assertEqual(result["activation_default"]["scope"], "project")
        self.assertEqual(result["source"], "explicit")

    # --- idempotence -------------------------------------------------------

    def test_auto_source_refused_when_session_already_has_any_state(self):
        activation.write_default(self.root, "project", "alice", True)
        for first in ("on", "off"):
            with self.subTest(first=first):
                self.ok(first)
                before = self.ledger_bytes()
                result = self.run_cli("on", "--source", "auto:project")
                self.assertEqual(result.returncode, 1)
                self.assertIn("session", result.stderr)
                self.assertEqual(self.ledger_bytes(), before)
                self.assertEqual(self.ok("status")["session_state"], first)
                self.ledger().unlink()

    def test_auto_source_allowed_for_session_without_events_even_if_other_session_has_state(self):
        activation.write_default(self.root, "project", "alice", True)
        self.ok("off", session="other")
        self.assertEqual(self.ok("on", "--source", "auto:project")["source"], "auto:project")

    def test_idempotent_on_still_writes_requested_scope_default(self):
        self.ok("on")
        result = self.ok("on", "--scope", "project")
        self.assertEqual(result["activation_default"]["default"], "on")
        self.assertTrue(self.project_prefs.exists())

    # --- target validation, ordering and failure reporting -------------------

    @_hostcase.needs_symlinks
    def test_bad_target_fails_before_any_ledger_write(self):
        env = dict(self.env, OPTIMAX_PREFS_PATH="relative/prefs.json")
        result = self.run_cli("on", "--scope", "user", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(self.ledger_bytes())
        self.assertFalse((self.root / "model-perf").exists())
        elsewhere = Path(self.temp.name) / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, self.root / ".optimax")
        for command in ("on", "off"):
            result = self.run_cli(command, "--scope", "project")
            self.assertEqual(result.returncode, 1)
            self.assertIsNone(self.ledger_bytes())
        self.assertEqual(list(elsewhere.iterdir()), [])
        with self.subTest(target="ledger or parent alias"):
            self._user_scope_refuses_ledger_target_and_parent_alias_before_mutation()

    def test_default_write_failure_after_commit_is_reported_not_fatal(self):
        with self.subTest(failure="preference target redirected before publication"):
            self._user_scope_rechecks_target_at_preference_publication()
        self.ledger().unlink()
        engine = Engine(self.root, "alice")
        with patch.object(activation, "write_default", side_effect=OSError("disk gone\nsecond line")):
            result = engine.set_enabled("s1", True, scope="project")
        self.assertTrue(result["enabled"])
        self.assertIn("disk gone", result["activation_default_error"])
        self.assertNotIn("\n", result["activation_default_error"])
        self.assertNotIn("activation_default", result)
        self.assertEqual(engine.status("s1")["session_state"], "on")

    @_hostcase.needs_symlinks
    def test_gitignore_warning_reaches_response(self):
        directory = self.root / ".optimax"
        directory.mkdir()
        os.symlink(Path(self.temp.name) / "x", directory / ".gitignore")
        result = self.ok("on", "--scope", "project")
        self.assertIn("gitignore_warning", result)
        self.assertEqual(result["activation_default"]["default"], "on")

    def test_default_not_applied_warning_reaches_response(self):
        result = self.ok("on", "--scope", "project", env=dict(self.env, OPTIMAX_USER="bob"))
        self.assertIn("user_mismatch", result["default_not_applied_warning"])
        result = self.ok("on", "--scope", "project", env=dict(self.env, OPTIMAX_AUTOACTIVATE="0"))
        self.assertIn("kill_switch", result["default_not_applied_warning"])
        self.assertNotIn("default_not_applied_warning", self.ok("on", "--scope", "project"))

    def test_git_project_pref_goes_inside_git_dir(self):
        (self.root / ".git").mkdir()
        self.ok("on", "--scope", "project")
        self.assertTrue((self.root / ".git" / "optimax" / "activation.local.json").is_file())
        self.assertFalse((self.root / ".optimax").exists())
        self.assertEqual(self.ok("status")["activation"]["source"], "auto:project")

    def test_non_json_context_flags_give_clear_error(self):
        for flag in ("--instruction-context", "--native-context"):
            for value in ("none", "{bad", "", "[1]", "null"):
                with self.subTest(flag=flag, value=value):
                    result = self.run_cli("--platform", "claude", "on", flag, value)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(flag + " must be a JSON object", result.stderr)
                    self.assertNotIn("Expecting", result.stderr)
                    self.assertIsNone(self.ledger_bytes())

    # --- session_state / source / activation ------------------------------

    def test_status_unset_session_state_and_null_source(self):
        result = self.ok("status")
        self.assertEqual(result["session_state"], "unset")
        self.assertIsNone(result["source"])
        self.assertFalse(result["enabled"])
        self.assertEqual(result["activation"], activation.resolve(self.root))

    def test_session_state_on_and_off(self):
        self.assertEqual(self.ok("on")["session_state"], "on")
        self.assertEqual(self.ok("status")["session_state"], "on")
        off = self.ok("off")
        self.assertEqual(off["session_state"], "off")
        self.assertEqual(self.ok("status")["session_state"], "off")

    def test_session_state_is_per_session(self):
        self.ok("on", session="s1")
        self.assertEqual(self.ok("status", session="s2")["session_state"], "unset")

    def test_off_event_carries_source_explicit(self):
        self.ok("on")
        self.ok("off")
        self.assertEqual(self.session_rows()[-1]["source"], "explicit")
        self.assertEqual(self.ok("status")["source"], "explicit")

    def test_activation_field_reflects_resolve(self):
        activation.write_default(self.root, "project", "alice", True)
        result = self.ok("status")
        self.assertEqual(result["activation"]["default"], "on")
        self.assertEqual(result["activation"]["source"], "auto:project")

    def test_historic_session_event_without_source_reports_null(self):
        engine = Engine(self.root, "alice")
        engine.set_enabled("s1", True)
        self.rewrite_sessions(lambda data: data.pop("source", None))
        for row in self.session_rows():
            self.assertNotIn("source", row)
        result = self.ok("status")
        self.assertEqual((result["session_state"], result["source"]), ("on", None))

    def test_existing_status_keys_preserved(self):
        result = self.ok("on")
        for key in ("enabled", "session", "user_id", "root", "ledger", "policy_version", "tracks",
                    "execution_contract", "orchestrator_suggestion", "instruction_audit"):
            self.assertIn(key, result)

    def test_stored_unknown_string_source_is_tolerated_and_reported_unknown(self):
        self.ok("on")
        self.rewrite_sessions(lambda data: data.update(source="auto:future"))
        result = self.ok("status")
        self.assertEqual((result["session_state"], result["source"]), ("on", "unknown"))
        self.assertTrue(result["enabled"])
        self.ok("off")  # the ledger stays writable after an unrecognized source

    def test_stored_non_string_source_is_rejected_as_corrupt(self):
        self.ok("on")
        self.rewrite_sessions(lambda data: data.update(source=["explicit"]))
        self.assertEqual(self.run_cli("status").returncode, 1)

    # --- old reader compatibility -----------------------------------------

    def old_controller(self):
        if sys.version_info < (3, 10):
            self.skipTest("the released controllers call Path.stat(follow_symlinks=), which needs Python 3.10")
        old = Path(self.temp.name) / "old"
        old.mkdir()
        for name in ("performance.py", "ladder.py", "session_policy.py", "instruction_audit.py"):
            shown = subprocess.run(["git", "-C", str(SCRIPTS.parents[2]), "show",
                                    "%s:skills/optimax/scripts/%s" % (OLD_COMMIT, name)],
                                   capture_output=True)
            if shown.returncode != 0:
                self.skipTest("release commit %s unavailable" % OLD_COMMIT)
            (old / name).write_bytes(shown.stdout)
        return old

    def run_old(self, old, *arguments, session="s2"):
        # v0.2.0 predates the -I import fix, so it is run without isolated mode.
        return subprocess.run([sys.executable, str(old / "performance.py"), "--root", str(self.root),
                               "--user", "alice", "--session", session, *arguments],
                              text=True, capture_output=True, env=self.env)

    def ledger_events(self):
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            return [row["event_type"] for row in csv.DictReader(stream)]

    def test_released_v020_controller_reads_ledger_with_source(self):
        old = self.old_controller()
        # The older controller creates the ledger, so its metadata carries that release's policy version; the
        # current controller's session commands must not adopt policy v5, which the older one would reject.
        created = self.run_old(old, "on", session="s0")
        self.assertEqual(created.returncode, 0, created.stderr)
        self.ok("on", "--scope", "project")
        self.ok("off")
        activation.write_default(self.root, "project", "alice", True)
        self.ok("on", "--source", "auto:project", session="s2")
        self.assertEqual(self.session_rows()[-1]["source"], "auto:project")
        self.assertNotIn("policy_adoption", self.ledger_events())
        result = self.run_old(old, "status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["enabled"])

    def test_released_v020_controller_rejects_a_ledger_created_with_current_policy(self):
        """Documented forward incompatibility: v5 metadata is refused by older controllers."""
        old = self.old_controller()
        self.ok("on", session="s2")
        result = self.run_old(old, "status")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unsupported policy version", result.stderr)


if __name__ == "__main__":
    unittest.main()
