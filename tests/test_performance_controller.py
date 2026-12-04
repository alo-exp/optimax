"""0.7.6 controller behaviour: root normalisation, user selection, damaged ledgers, lock timeout,
model-id canonicalisation, assess/off notices and the Codex guard-trust probe.

Everything here is input canonicalisation, refusals or command output: no new stored ledger keys
(tests/test_performance_crossversion.py replays the results with the frozen 0.7.5 controller).
"""
import csv
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import performance
from performance import Engine

SCRIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts" / "performance.py"
CODEX_MODELS = {"terra": "terra-v1", "sol": "sol-v1"}
CLAUDE_MODELS = {"haiku": "haiku-v1", "sonnet": "sonnet-v1", "opus": "opus-v1", "fable": "fable-v1"}
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.test", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def git(directory, *arguments):
    done = subprocess.run(["git", "-C", str(directory), *arguments], capture_output=True, text=True,
                          env=dict(os.environ, **GIT_ENV))
    if done.returncode:
        raise AssertionError("git %s failed: %s" % (" ".join(arguments), done.stderr))
    return done.stdout


class ControllerCase(unittest.TestCase):
    """Temporary base directory, an isolated HOME and a CLI runner."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        for name in ("CODEX_HOME", "OPTIMAX_USER", "OPTIMAX_LOCK_TIMEOUT"):
            self.env.pop(name, None)

    def repo(self, name="repo"):
        path = self.base / name
        path.mkdir()
        git(path, "init", "-q")
        git(path, "commit", "-q", "--allow-empty", "-m", "init")
        return path

    def cli(self, root, user, session, *arguments, request=None, env=None, timeout=60, python=None):
        command = [python or sys.executable, "-I", "-B", str(SCRIPT), "--root", str(root), "--user", user,
                   "--session", session, *arguments]
        if request is not None:
            path = self.base / ("request-%d.json" % time.monotonic_ns())
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              env=dict(self.env, **(env or {})))

    def ok(self, *arguments, **keywords):
        done = self.cli(*arguments, **keywords)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def prepare_request(self, tier="low", **extra):
        return dict(platform="codex", role="executor", tier=tier, models=CODEX_MODELS,
                    available_steps=list(range(7)), **extra)

    def ledger(self, root, user):
        return Path(root) / "model-perf" / (user + "-model-perf.csv")


class RootNormalisationTests(ControllerCase):

    def test_subdirectory_root_acts_on_the_primary_checkout_and_says_so(self):
        repo = self.repo()
        (repo / "pkg" / "sub").mkdir(parents=True)
        result = self.ok(repo / "pkg" / "sub", "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["root_normalized_from"], str(repo / "pkg" / "sub"))
        self.assertTrue(self.ledger(repo, "u1").is_file())
        self.assertFalse((repo / "pkg" / "sub" / "model-perf").exists())

    def test_linked_worktree_root_acts_on_the_primary_checkout(self):
        repo = self.repo()
        worktree = self.base / "wt"
        git(repo, "worktree", "add", "-q", "-b", "side", str(worktree))
        result = self.ok(worktree, "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["root_normalized_from"], str(worktree))
        self.assertTrue(self.ledger(repo, "u1").is_file())
        self.assertFalse((worktree / "model-perf").exists())

    def test_primary_root_is_not_reported_as_normalized(self):
        repo = self.repo()
        result = self.ok(repo, "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertNotIn("root_normalized_from", result)
        self.assertNotIn("stray_ledger", result)

    def test_every_command_echoes_the_root(self):
        repo = self.repo()
        self.ok(repo, "u1", "s1", "on")
        prepared = self.ok(repo, "u1", "s1", "prepare", request=self.prepare_request())
        self.assertEqual(prepared["root"], str(repo))
        assessed = self.ok(repo, "u1", "s1", "assess", request=dict(
            run_id=prepared["run_id"], score=4, effective_model_id=prepared["model_id"],
            effective_effort=prepared["effort"], execution_id="e1", verified=True))
        self.assertEqual(assessed["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "status")["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "off")["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "adopt-policy")["root"], str(repo))

    def make_stray(self, directory):
        """A ledger an older version left at a subdirectory root, with one prepared run."""
        engine = Engine(directory, "u1")
        engine.set_enabled("s1", True)
        return engine.prepare("s1", "codex", "executor", "low", CODEX_MODELS, list(range(7)))

    def test_existing_stray_ledger_is_reported_with_pending_runs_not_migrated(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        self.make_stray(sub)
        stray = self.ledger(sub, "u1")
        before = stray.read_bytes()
        result = self.ok(sub, "u1", "s1", "status")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["stray_ledger"]["path"], str(stray))
        self.assertEqual(result["stray_ledger"]["pending_runs"], 1)
        self.assertEqual(stray.read_bytes(), before)
        self.assertFalse(self.ledger(repo, "u1").exists(), "status never migrates or creates the ledger")

    def test_exact_root_assesses_leftover_runs_in_the_stray_ledger(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        run = self.make_stray(sub)
        assessed = self.ok(sub, "u1", "s1", "--exact-root", "assess", request=dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
            effective_effort=run["effort"], execution_id="e1", verified=True))
        self.assertTrue(assessed["eligible"])
        self.assertEqual(assessed["root"], str(sub))
        self.assertNotIn("root_normalized_from", assessed)
        # Without the flag the leftover run is unknown at the primary root.
        self.ok(repo, "u1", "s1", "on")
        other = self.cli(sub, "u1", "s1", "assess", request=dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
            effective_effort=run["effort"], execution_id="e2", verified=True))
        self.assertEqual(other.returncode, 1)
        self.assertIn("unknown run_id", other.stderr)

    def test_exact_root_is_refused_for_on_and_prepare_away_from_the_primary(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        for command, request in (("on", None), ("prepare", self.prepare_request())):
            with self.subTest(command=command):
                done = self.cli(sub, "u1", "s1", "--exact-root", command, request=request)
                self.assertEqual(done.returncode, 1)
                self.assertIn("--exact-root", done.stderr)
                self.assertIn(str(repo), done.stderr)
        self.assertFalse((sub / "model-perf").exists())
        # At the primary root itself the flag is harmless.
        self.assertEqual(self.ok(repo, "u1", "s1", "--exact-root", "on")["root"], str(repo))

    def test_sync_and_reconcile_keep_their_worktree_semantics(self):
        repo = self.repo()
        worktree = self.base / "wt"
        git(repo, "worktree", "add", "-q", "-b", "side", str(worktree))
        for command in ("sync", "reconcile"):
            with self.subTest(command=command):
                result = json.loads(self.cli(worktree, "u1", "s1", command).stdout)
                self.assertEqual(result["root"], str(worktree))
                self.assertNotIn("root_normalized_from", result)

    def test_binding_mismatch_is_accepted_when_the_bound_root_is_the_same_directory(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        text = engine.path.read_text(encoding="utf-8").replace(str(root), str(root) + "-spelling")
        engine.path.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            engine.status("s1")
        real = os.path.samefile
        with patch("performance.os.path.samefile",
                   side_effect=lambda a, b: True if str(a).endswith("-spelling") else real(a, b)):
            self.assertTrue(engine.status("s1")["enabled"])

    def test_case_variant_root_loads_the_ledger_on_case_insensitive_volumes(self):
        (self.base / "Probe").mkdir()
        if not (self.base / "probe").exists():
            self.skipTest("case-sensitive filesystem")
        Engine(self.base / "Probe", "u1").set_enabled("s1", True)
        self.assertTrue(Engine(self.base / "probe", "u1").status("s1")["enabled"])


class UserSelectionTests(ControllerCase):

    def test_second_user_cannot_write_a_row_for_a_session_held_by_another_ledger(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("S1", True)
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                with self.assertRaisesRegex(
                        ValueError, r"session S1 is recorded under user alice here; "
                                    r"rerun with --user alice \(or --allow-second-user\)"):
                    Engine(root, "bob").set_enabled("S1", enabled)
        self.assertFalse(self.ledger(root, "bob").exists(), "no phantom ledger")

    def test_cli_refuses_then_allows_with_the_override_flag(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "alice", "S1", "on")
        refused = self.cli(root, "bob", "S1", "off")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("rerun with --user alice (or --allow-second-user)", refused.stderr)
        self.assertFalse(self.ledger(root, "bob").exists())
        allowed = self.cli(root, "bob", "S1", "--allow-second-user", "off")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertTrue(self.ledger(root, "bob").is_file())

    def test_unknown_session_and_known_session_are_unaffected(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("S1", True)
        Engine(root, "bob").set_enabled("S2", True)
        self.assertEqual(Engine(root, "alice").set_enabled("S1", False)["session_state"], "off")
        self.assertEqual(Engine(root, "bob").set_enabled("S2", False)["session_state"], "off")
        # off for a session nobody has seen still records the row (it is not a no-op).
        Engine(root, "carol").set_enabled("never", False)
        self.assertEqual(Engine(root, "carol").status("never")["session_state"], "off")

    def test_session_id_is_matched_exactly_not_as_a_substring(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("session-10", True)
        Engine(root, "bob").set_enabled("session-1", True)  # prefix of alice's id: allowed

    def test_file_contains_finds_a_needle_split_across_chunks_and_ignores_symlinks(self):
        path = self.base / "blob"
        path.write_bytes(b"x" * 10 + b'"session":"S1"' + b"y" * 10)
        for chunk in (1, 3, 7, 13, 1 << 20):
            with self.subTest(chunk=chunk):
                self.assertTrue(performance._file_contains(path, (b'"session":"S1"',), chunk))
                self.assertFalse(performance._file_contains(path, (b'"session":"S2"',), chunk))
        link = self.base / "link"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            performance._file_contains(link, (b"x",))

    def test_the_sibling_scan_is_bounded_and_fails_open(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "aaa").set_enabled("other", True)
        Engine(root, "zzz").set_enabled("S1", True)
        with patch.object(performance, "_HOLDER_FILES", 1):
            Engine(root, "bob").set_enabled("S1", True)  # zzz is beyond the file cap: not seen
        self.ledger(root, "bob").unlink()
        with patch.object(performance, "_HOLDER_BUDGET", -1):
            Engine(root, "bob").set_enabled("S1", True)  # budget exhausted before any file: not seen
        self.ledger(root, "bob").unlink()
        with self.assertRaisesRegex(ValueError, "recorded under user zzz here"):
            Engine(root, "bob").set_enabled("S1", True)

    def test_scan_ignores_damaged_sibling_files_and_unreadable_names(self):
        root = self.base / "proj"
        root.mkdir()
        (root / "model-perf").mkdir()
        (root / "model-perf" / "zed-model-perf.csv").write_bytes(b"\xff\xfe not a ledger")
        (root / "model-perf" / "notes.txt").write_text("S1", encoding="utf-8")
        self.assertTrue(Engine(root, "alice").set_enabled("S1", True)["enabled"])


@unittest.skipIf(performance.fcntl is None, "POSIX flock")
class LockTimeoutTests(ControllerCase):

    def hold(self, root):
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        performance.fcntl.flock(descriptor, performance.fcntl.LOCK_EX)
        self.addCleanup(os.close, descriptor)
        return descriptor

    def test_timeout_defaults_to_15_and_the_env_value_is_clamped(self):
        for value, expected in ((None, 15), ("", 15), ("abc", 15), ("nan", 15), ("inf", 15), ("0", 1),
                                ("-5", 1), ("0.2", 1), ("7", 7), ("2.5", 2.5), ("500", 120), ("120", 120)):
            with self.subTest(value=value):
                environment = {} if value is None else {"OPTIMAX_LOCK_TIMEOUT": value}
                self.assertEqual(performance._lock_timeout(environment), expected)

    def test_a_held_lock_ends_in_a_clear_error_after_the_timeout(self):
        root = self.base / "proj"
        root.mkdir()
        descriptor = self.hold(root)
        started = time.monotonic()
        with patch.dict(os.environ, {"OPTIMAX_LOCK_TIMEOUT": "1"}):
            with self.assertRaises(ValueError) as caught:
                Engine(root, "u1").status("s1")
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.9)
        self.assertLess(elapsed, 5)
        self.assertEqual(str(caught.exception),
                         "project lock busy for 1s: another Optimax controller command is running for %s. "
                         "Retry; if it persists: ps aux | grep performance.py" % Engine(root, "u1").root)
        performance.fcntl.flock(descriptor, performance.fcntl.LOCK_UN)

    def test_cli_fails_fast_with_the_message_instead_of_hanging(self):
        root = self.base / "proj"
        root.mkdir()
        self.hold(root)
        for command in ("status", "off"):
            with self.subTest(command=command):
                started = time.monotonic()
                done = self.cli(root, "u1", "s1", command, env={"OPTIMAX_LOCK_TIMEOUT": "1"}, timeout=20)
                self.assertEqual(done.returncode, 1)
                self.assertIn("error: project lock busy for 1s", done.stderr)
                self.assertIn("ps aux | grep performance.py", done.stderr)
                self.assertLess(time.monotonic() - started, 10)

    def test_waiting_notice_after_the_threshold_then_the_command_succeeds(self):
        root = self.base / "proj"
        root.mkdir()
        descriptor = self.hold(root)
        timer = threading.Timer(0.6, lambda: performance.fcntl.flock(descriptor, performance.fcntl.LOCK_UN))
        timer.start()
        self.addCleanup(timer.cancel)
        captured = io.StringIO()
        with patch.object(performance, "_LOCK_NOTICE_AFTER", 0.2), patch("sys.stderr", captured):
            result = Engine(root, "u1").status("s1")
        self.assertEqual(result["session_state"], "unset")
        self.assertEqual(captured.getvalue().count("waiting for the project lock..."), 1)

    def test_no_notice_when_the_lock_is_free(self):
        root = self.base / "proj"
        root.mkdir()
        captured = io.StringIO()
        with patch("sys.stderr", captured):
            Engine(root, "u1").status("s1")
        self.assertEqual(captured.getvalue(), "")


def read_records(path):
    with open(path, newline="", encoding="utf-8") as stream:
        return list(csv.reader(stream))


def write_records(path, records):
    out = io.StringIO(newline="")
    csv.writer(out).writerows(records)  # the ledger's own dialect: comma, \r\n
    Path(path).write_bytes(out.getvalue().encode("utf-8"))


class DamagedLedgerCase(ControllerCase):
    """A project with two sessions and one prepared run, plus ways to damage the ledger."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        engine = Engine(self.root, "u1")
        engine.set_enabled("sA", True)
        engine.set_enabled("sB", True)
        engine.prepare("sA", "codex", "executor", "low", CODEX_MODELS, list(range(7)))
        self.path = self.ledger(self.root, "u1")
        self.good = self.path.read_bytes()
        self.script = shlex.quote(str(SCRIPT.resolve()))

    def doctor_command(self, extra=""):
        return "python3 -I -B %s --root %s%s --user u1 %sdoctor" % (
            self.script, shlex.quote(str(self.root)), "", extra)

    def break_session_row(self, sequence=3, value='"yes"'):
        """Row `sequence` (1 = metadata) gets enabled: <value>, a replay-level corruption."""
        records = read_records(self.path)
        row = records[sequence]
        row[-1] = row[-1].replace('"enabled":true', '"enabled":' + value)
        self.assertIn(value, row[-1])
        write_records(self.path, records)

    def rows(self):
        return len(read_records(self.path)) - 1


class DamageMessageTests(DamagedLedgerCase):

    def test_status_error_names_file_sequence_line_reason_and_ends_with_the_doctor_command(self):
        self.break_session_row(sequence=3)  # sB's on row: line 4
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        message = done.stderr.strip()
        self.assertTrue(message.startswith("error: "), message)
        self.assertIn("model-perf/u1-model-perf.csv", message)
        self.assertIn("sequence 3", message)
        self.assertIn("line 4", message)
        self.assertIn("invalid enabled state", message)
        self.assertTrue(message.endswith(self.doctor_command()), message)

    def test_every_command_gets_the_precise_message(self):
        self.break_session_row(sequence=3)
        for command in ("on", "prepare", "assess"):
            with self.subTest(command=command):
                request = (self.prepare_request() if command == "prepare" else
                           dict(run_id="x", score=1, effective_model_id="m", effective_effort="low",
                                execution_id="e", verified=True) if command == "assess" else None)
                done = self.cli(self.root, "u1", "sA", command, request=request)
                self.assertEqual(done.returncode, 1)
                self.assertIn("sequence 3", done.stderr)
                self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)

    def test_corrupt_event_fields_and_unparseable_csv_are_named_too(self):
        records = read_records(self.path)
        records[2][2] = "not-a-timestamp"
        write_records(self.path, records)
        message = self.cli(self.root, "u1", "sA", "status").stderr
        self.assertIn("sequence 2", message)
        self.assertIn("corrupt ledger timestamp, projections or event data", message)
        self.path.write_bytes(self.good + b'7,"unterminated\r\n')
        message = self.cli(self.root, "u1", "sA", "status").stderr
        self.assertIn("model-perf/u1-model-perf.csv", message)
        self.assertTrue(message.strip().endswith(self.doctor_command()), message)

    def test_invalid_utf8_names_the_file_and_the_doctor_command_and_keeps_its_type(self):
        lines = self.good.split(b"\r\n")
        lines[3] = lines[3].replace(b"sB", b"s\xff")
        self.path.write_bytes(b"\r\n".join(lines))
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("model-perf/u1-model-perf.csv", done.stderr)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        with self.assertRaises(UnicodeDecodeError):
            Engine(self.root, "u1").status("sA")
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual(result["first_bad"]["reason"], "invalid UTF-8 bytes")
        self.assertEqual((result["first_bad"]["sequence"], result["first_bad"]["line"]), (3, 4))
        self.assertEqual(result["valid_prefix_rows"], 2)

    def test_a_healthy_ledger_is_untouched_by_the_new_error_paths(self):
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")


class DoctorTests(DamagedLedgerCase):

    def test_doctor_on_a_healthy_ledger_changes_nothing(self):
        before = sorted(os.listdir(self.root / "model-perf"))
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertTrue(result["healthy"])
        self.assertIsNone(result["first_bad"])
        self.assertEqual(result["rows"], self.rows())
        self.assertEqual(self.path.read_bytes(), self.good)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), before)

    def test_doctor_needs_no_session_and_reports_a_missing_ledger(self):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "nobody",
                               "doctor"], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(json.loads(done.stdout)["exists"])
        refused = self.cli(self.root, "u1", "sA", "status")  # other commands still need --session
        self.assertEqual(refused.returncode, 0)
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "u1",
                               "status"], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 1)
        self.assertIn("the following arguments are required: --session", done.stderr)

    def test_doctor_reports_the_first_bad_row_rows_after_it_and_what_repair_would_do(self):
        self.break_session_row(sequence=3)
        damaged = self.path.read_bytes()
        total = self.rows()
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(result["healthy"])
        self.assertEqual(result["first_bad"], {"sequence": 3, "line": 4, "reason": "invalid enabled state"})
        self.assertEqual(result["valid_prefix_rows"], 2)
        self.assertEqual(result["rows_after_first_bad"], total - 3)
        self.assertEqual(result["repair"]["keep_rows"], 2)
        self.assertEqual(result["repair"]["drop_rows"], total - 2)
        self.assertTrue(result["repair"]["truncates"])
        self.assertEqual(result["repair"]["command"], self.doctor_command("--repair "))
        self.assertFalse(result["git_tracked"])
        self.assertIsNone(result["head_copy_valid"])
        self.assertNotIn("restore_command", result)
        self.assertEqual(self.path.read_bytes(), damaged, "doctor is read-only")
        self.assertEqual(os.listdir(self.root / "model-perf"), [self.path.name])

    def test_doctor_reports_header_and_csv_level_damage(self):
        records = read_records(self.path)
        records[0][3] = "kind"
        write_records(self.path, records)
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(result["healthy"])
        self.assertIsNone(result["first_bad"]["sequence"])
        self.assertIn("header", result["first_bad"]["reason"])
        self.assertFalse(result["repair"]["available"])
        self.path.write_bytes(self.good + b'4,"unterminated\r\n')
        result = self.ok(self.root, "u1", "sA", "doctor")
        parsed = len(read_records_good(self.good)) - 1
        self.assertFalse(result["healthy"])
        self.assertEqual(result["first_bad"]["sequence"], parsed + 1)
        self.assertEqual(result["valid_prefix_rows"], parsed)
        self.assertTrue(result["repair"]["available"])

    def test_doctor_points_at_git_restore_when_the_committed_copy_is_valid(self):
        repo = self.repo()
        engine = Engine(repo, "u1")
        engine.set_enabled("sA", True)
        git(repo, "add", "-f", "model-perf")
        git(repo, "commit", "-q", "-m", "ledger")
        ledger = self.ledger(repo, "u1")
        records = read_records(ledger)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')
        write_records(ledger, records)
        result = self.ok(repo, "u1", "sA", "doctor")
        self.assertTrue(result["git_tracked"])
        self.assertTrue(result["head_copy_valid"])
        self.assertEqual(result["restore_command"], "git restore -- model-perf/u1-model-perf.csv")
        refused = self.cli(repo, "u1", "sA", "--repair", "doctor")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("git restore -- model-perf/u1-model-perf.csv", refused.stderr)
        self.assertEqual(os.listdir(repo / "model-perf"), [ledger.name], "no backup written on refusal")

    def test_tracked_ledger_with_an_invalid_committed_copy_can_be_repaired(self):
        repo = self.repo()
        Engine(repo, "u1").set_enabled("sA", True)
        ledger = self.ledger(repo, "u1")
        records = read_records(ledger)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')
        write_records(ledger, records)
        git(repo, "add", "-f", "model-perf")
        git(repo, "commit", "-q", "-m", "committed damage")
        result = self.ok(repo, "u1", "sA", "doctor")
        self.assertTrue(result["git_tracked"])
        self.assertFalse(result["head_copy_valid"])
        self.assertNotIn("restore_command", result)
        self.assertTrue(self.ok(repo, "u1", "sA", "--repair", "doctor")["repaired"])

    def test_repair_keeps_the_longest_valid_prefix_and_saves_a_copy(self):
        self.break_session_row(sequence=3)
        damaged = self.path.read_bytes()
        records = read_records(self.path)
        result = self.ok(self.root, "u1", "sA", "--repair", "doctor")
        self.assertTrue(result["repaired"])
        self.assertEqual((result["kept_rows"], result["dropped_rows"]), (2, len(records) - 1 - 2))
        backup = Path(result["backup"])
        self.assertRegex(backup.name, r"^u1-model-perf\.csv\.corrupt-\d{8}T\d{6}Z")
        self.assertEqual(backup.read_bytes(), damaged)
        self.assertEqual(backup.parent, self.root / "model-perf")
        self.assertTrue(damaged.startswith(self.path.read_bytes()), "only the damaged tail is removed")
        self.assertEqual(len(read_records(self.path)) - 1, 2)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])
        self.assertIn("off", result["note"])

    def test_repair_is_a_noop_on_a_healthy_ledger_and_refuses_when_no_prefix_survives(self):
        result = self.ok(self.root, "u1", "sA", "--repair", "doctor")
        self.assertFalse(result["repaired"])
        self.assertEqual(self.path.read_bytes(), self.good)
        self.assertEqual(os.listdir(self.root / "model-perf"), [self.path.name])
        records = read_records(self.path)
        records[1][-1] = "{}"
        write_records(self.path, records)
        refused = self.cli(self.root, "u1", "sA", "--repair", "doctor")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("no valid rows", refused.stderr)

    def test_repair_flag_is_only_valid_for_doctor(self):
        done = self.cli(self.root, "u1", "sA", "--repair", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("--repair is only valid for doctor", done.stderr)


def read_records_good(payload):
    return list(csv.reader(io.StringIO(payload.decode("utf-8"), newline="")))


class LenientOffTests(DamagedLedgerCase):

    def last_record(self):
        return read_records(self.path)[-1]

    def test_off_works_on_a_damaged_ledger_by_appending_one_well_formed_row(self):
        self.break_session_row(sequence=3)  # sB's row: damage unrelated to sA's
        damaged = self.path.read_bytes()
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertTrue(result["ledger_damaged"])
        self.assertEqual(result["session_state"], "off")
        self.assertFalse(result["enabled"])
        self.assertIn("sequence 3", result["ledger_error"])
        self.assertTrue(result["ledger_error"].endswith(self.doctor_command()), result["ledger_error"])
        written = self.path.read_bytes()
        self.assertTrue(written.startswith(damaged), "append-only: earlier bytes are untouched")
        extra = read_records_good(written[len(damaged):])
        self.assertEqual(len(extra), 1)
        sequence, event_type, user = extra[0][1], extra[0][3], extra[0][4]
        self.assertEqual((sequence, event_type, user), (str(len(read_records(self.path))-1), "session", "u1"))
        data = json.loads(extra[0][-1])
        self.assertEqual((data["session"], data["enabled"], data["source"]), ("sA", False, "explicit"))
        self.assertTrue(data["generation"])
        self.assertEqual(os.listdir(self.root / "model-perf"), [self.path.name], "no temporary leftovers")

    def test_off_is_idempotent_on_a_damaged_ledger(self):
        self.break_session_row(sequence=3)
        self.ok(self.root, "u1", "sA", "off")
        after_first = self.path.read_bytes()
        again = self.ok(self.root, "u1", "sA", "off")
        self.assertTrue(again["ledger_damaged"])
        self.assertEqual(self.path.read_bytes(), after_first)

    def test_a_missing_final_newline_is_added_before_the_new_row(self):
        self.break_session_row(sequence=3)
        stripped = self.path.read_bytes().rstrip(b"\r\n")
        self.path.write_bytes(stripped)
        self.ok(self.root, "u1", "sA", "off")
        written = self.path.read_bytes()
        self.assertTrue(written.startswith(stripped + b"\r\n"))
        self.assertEqual(self.last_record()[3], "session")

    def test_damage_in_the_sessions_own_rows_is_handled_too(self):
        self.break_session_row(sequence=2)  # sA's own on row
        self.assertEqual(self.ok(self.root, "u1", "sA", "off")["session_state"], "off")

    def test_other_commands_stay_refused_with_the_precise_message(self):
        self.break_session_row(sequence=3)
        self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(self.cli(self.root, "u1", "sA", "status").returncode, 1)
        on = self.cli(self.root, "u1", "sA", "on")
        self.assertEqual(on.returncode, 1)
        self.assertIn("sequence 3", on.stderr)

    def test_a_damaged_header_is_not_extended(self):
        records = read_records(self.path)
        records[0][3] = "kind"
        write_records(self.path, records)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("header", done.stderr)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        self.assertEqual(self.path.read_bytes(), damaged)

    def test_on_a_healthy_ledger_off_is_the_ordinary_path(self):
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertNotIn("ledger_damaged", result)
        self.assertEqual(self.ok(self.root, "u1", "sB", "status")["session_state"], "on")

    def test_other_failures_are_not_swallowed(self):
        # Not damage: a project binding mismatch keeps its relocate instructions.
        text = self.path.read_text(encoding="utf-8").replace(str(self.root), str(self.root) + "-moved")
        self.path.write_text(text, encoding="utf-8")
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("binding mismatch", done.stderr)


class ModelKeyTests(unittest.TestCase):

    def test_key_strips_casefolds_drops_vendor_prefix_and_trailing_date(self):
        for value, expected in (("  Claude-Sonnet-5-5  ", "claude-sonnet-5-5"),
                                ("anthropic/claude-sonnet-5-5-20261101", "claude-sonnet-5-5"),
                                ("openai/GPT-6.1-Terra", "gpt-6.1-terra"),
                                ("a/b/model-1", "model-1"),
                                ("terra-v1-20261101", "terra-v1"),
                                ("terra-v1-2026110", "terra-v1-2026110"),
                                ("terra-v1-202611011", "terra-v1-202611011"),
                                ("terra-v2", "terra-v2")):
            with self.subTest(value=value):
                self.assertEqual(performance._model_key(value), expected)

    def test_effort_normalisation_matches_the_guards(self):
        for value, expected in (("Extra High", "xhigh"), ("extra-high", "xhigh"), (" Low ", "low"),
                                ("MED", "medium"), ("high", "high"), ("x_high", "xhigh")):
            with self.subTest(value=value):
                self.assertEqual(performance._normalize_effort(value), expected)


class ModelIdCanonicalisationTests(ControllerCase):

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def prepare(self, terra="terra-v1", sol="sol-v1", **extra):
        return self.engine.prepare("s1", "codex", "executor", "low", {"terra": terra, "sol": sol},
                                   list(range(7)), **extra)

    def assess(self, run, model=None, effort=None, execution="e1", **extra):
        return self.engine.assess(run["run_id"], 4, run["model_id"] if model is None else model,
                                  run["effort"] if effort is None else effort, execution, True, **extra)

    def test_alternating_spellings_of_one_model_stay_in_one_epoch(self):
        first = self.prepare()
        spellings = ("Terra-V1-20261101", "terra-v1", "openai/TERRA-V1", " terra-v1-20261101 ", "terra-v1")
        for spelling in spellings:
            run = self.prepare(terra=spelling)
            self.assertEqual(run["epoch"], first["epoch"], spelling)
            self.assertEqual(run["model_id"], "terra-v1", "the stored id is substituted")
            self.assertEqual(run["models"]["terra"], "terra-v1")
        transitions = [row for row in self.engine._load() if row["event_type"] == "transition"]
        self.assertEqual(len(transitions), 1)

    def test_output_echoes_what_the_host_reported_without_storing_it(self):
        self.prepare()
        run = self.prepare(terra="OpenAI/Terra-V1-20261101")
        self.assertEqual(run["reported_model_ids"], {"terra": "OpenAI/Terra-V1-20261101"})
        self.assertNotIn("reported_model_ids", self.prepare())
        self.assertNotIn(b"reported_model", self.engine.path.read_bytes())
        self.assertNotIn(b"Terra-V1-2026", self.engine.path.read_bytes())

    def test_a_genuinely_different_model_still_starts_a_new_epoch_and_reverts_stay_refused(self):
        first = self.prepare()
        moved = self.prepare(terra="terra-v2")
        self.assertNotEqual(moved["epoch"], first["epoch"])
        self.assertEqual(moved["reason"], "model_version_changed")
        self.assertEqual(self.prepare(terra="Terra-V2-20261201")["epoch"], moved["epoch"])
        for spelling in ("terra-v1", "TERRA-V1-20261101"):
            with self.subTest(spelling=spelling):
                with self.assertRaisesRegex(ValueError, "model revert refused"):
                    self.prepare(terra=spelling)
        self.assertEqual(self.prepare(terra="terra-v1", allow_model_revert=True)["reason"], "model_version_changed")

    def test_assess_accepts_equivalent_spellings_and_normalises_effort(self):
        run = self.prepare()
        result = self.assess(run, model="openai/Terra-V1-20261101", effort=" LOW ")
        self.assertTrue(result["eligible"], result["exclusions"])
        self.assertEqual(result["reported_model_id"], "openai/Terra-V1-20261101")
        stored = [row for row in self.engine._load() if row["event_type"] == "assessment"][-1]["data"]["request"]
        self.assertEqual((stored["effective_model_id"], stored["effective_effort"]), ("terra-v1", "low"))
        self.assertNotIn(b"reported_", self.engine.path.read_bytes())
        # The same assessment repeated with another spelling is idempotent.
        again = self.assess(run, model="terra-v1", effort="low")
        self.assertEqual(again["eligible"], True)

    def test_assess_still_flags_a_different_model_or_effort(self):
        run = self.prepare()
        self.assertEqual(self.assess(run, model="terra-v2")["exclusions"], ["receipt_mismatch"])
        other = self.prepare()
        self.assertEqual(self.assess(other, effort="medium", execution="e2")["exclusions"], ["receipt_mismatch"])
        self.assertNotIn("reported_model_id", self.assess(self.prepare(), execution="e3"))

    def test_extra_high_is_xhigh(self):
        self.engine.prepare("s1", "codex", "advisor", None, {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2])
        run = self.engine.prepare("s1", "codex", "advisor", None, {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2])
        self.assertEqual(run["effort"], "xhigh")
        result = self.assess(run, model="SOL-V1", effort="Extra High")
        self.assertTrue(result["eligible"], result["exclusions"])


class AssessSessionTests(ControllerCase):

    def assess_request(self, run):
        return dict(run_id=run["run_id"], score=4, effective_model_id=run["model_id"],
                    effective_effort=run["effort"], execution_id="e1", verified=True)

    def test_assess_from_another_session_is_accepted_and_flagged_in_the_output_only(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "u1", "s1", "on")
        run = self.ok(root, "u1", "s1", "prepare", request=self.prepare_request())
        before = self.ledger(root, "u1").read_bytes()
        result = self.ok(root, "u1", "other-session", "assess", request=self.assess_request(run))
        self.assertTrue(result["eligible"])
        self.assertIs(result["assessed_from_other_session"], True)
        self.assertNotIn(b"assessed_from_other_session", self.ledger(root, "u1").read_bytes())
        self.assertTrue(self.ledger(root, "u1").read_bytes().startswith(before))

    def test_assess_from_the_preparing_session_has_no_flag(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "u1", "s1", "on")
        run = self.ok(root, "u1", "s1", "prepare", request=self.prepare_request())
        result = self.ok(root, "u1", "s1", "assess", request=self.assess_request(run))
        self.assertNotIn("assessed_from_other_session", result)
        # Repeating the same assessment from another session is idempotent and flagged.
        again = self.ok(root, "u1", "s2", "assess", request=self.assess_request(run))
        self.assertIs(again["assessed_from_other_session"], True)


class PendingRunNoticeTests(ControllerCase):

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")
        self.run = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        self.entry = dict(run=self.run["run_id"], role="executor", tier="low", model="terra-v1")

    def test_off_lists_the_pending_runs_that_became_ineligible_and_hints_to_assess_first(self):
        result = self.ok(self.root, "u1", "s1", "off")
        self.assertEqual(result["pending_runs_now_ineligible"], [self.entry])
        self.assertIn("assess", result["pending_runs_hint"])
        self.assertNotIn("stale_runs", result)

    def test_re_on_lists_them_as_stale_and_status_shows_both_states(self):
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertNotIn("pending_runs_now_ineligible", status)
        self.assertNotIn("stale_runs", status)
        self.ok(self.root, "u1", "s1", "off")
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs_now_ineligible"], [self.entry])
        again = self.ok(self.root, "u1", "s1", "on")
        self.assertEqual(again["stale_runs"], [self.entry])
        self.assertNotIn("pending_runs_now_ineligible", again)
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["stale_runs"], [self.entry])

    def test_assessed_runs_and_other_sessions_are_not_listed(self):
        self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=self.run["run_id"], score=4, effective_model_id="terra-v1", effective_effort="low",
            execution_id="e1", verified=True))
        self.ok(self.root, "u1", "s2", "on")
        other = self.ok(self.root, "u1", "s2", "prepare", request=self.prepare_request())
        off = self.ok(self.root, "u1", "s1", "off")
        self.assertNotIn("pending_runs_now_ineligible", off)
        self.assertEqual(self.ok(self.root, "u1", "s2", "status").get("stale_runs"), None)
        self.assertEqual(self.run["run_id"] != other["run_id"], True)

    def test_assessing_a_stale_run_removes_it_from_the_notice(self):
        self.ok(self.root, "u1", "s1", "off")
        self.ok(self.root, "u1", "s1", "on")
        late = self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=self.run["run_id"], score=4, effective_model_id="terra-v1", effective_effort="low",
            execution_id="e1", verified=True))
        self.assertEqual(late["exclusions"], ["session_disabled_or_changed"])
        self.assertNotIn("stale_runs", self.ok(self.root, "u1", "s1", "status"))


class CodexGuardTrustTests(ControllerCase):
    KEY = 'optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0'

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.codex_home = self.base / "codex-home"
        self.codex_home.mkdir()
        self.config = self.codex_home / "config.toml"
        self.env_extra = {"CODEX_HOME": str(self.codex_home)}

    def run_on(self, *arguments, session="s1"):
        return self.ok(self.root, "u1", session, "--platform", "codex", *arguments, env=self.env_extra)

    def test_key_absent_is_untrusted_with_the_exact_instruction_and_the_self_test(self):
        self.config.write_text('[hooks.state."context-mode@context-mode:.codex-plugin/hooks.json:pre_tool_use:0:0"]\n'
                               'trusted_hash = "sha256:1"\n'
                               '[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0"]\n'
                               'trusted_hash = "sha256:2"\n', encoding="utf-8")
        result = self.run_on("on")
        self.assertEqual(result["guard_trust"], "untrusted")
        text = result["guard_trust_instruction"]
        for needle in ("Hooks need review", "`t`", "new Codex session", "/hooks", "ox_guard_selftest",
                       "Optimax guard active"):
            self.assertIn(needle, text)
        self.assertEqual(result["guard_self_test"]["task_name"], "ox_guard_selftest")
        self.assertTrue(result["guard_self_test"]["required"])
        self.assertEqual(result["guard_self_test"]["expect_deny_containing"], "Optimax guard active")
        self.assertIn("ox_guard_selftest", result["guard_self_test"]["instruction"])

    def test_key_present_is_unverified_for_any_marketplace_and_status_reports_it_too(self):
        for marketplace in ("alo-labs-codex", "optimax-local", "some.other_market-1"):
            with self.subTest(marketplace=marketplace):
                self.config.write_text('[hooks.state."optimax@%s:hooks/hooks.json:pre_tool_use:0:0"]\n'
                                       'trusted_hash = "sha256:abc"\n' % marketplace, encoding="utf-8")
                self.assertEqual(self.run_on("status")["guard_trust"], "unverified")
        self.assertEqual(self.run_on("on")["guard_trust"], "unverified")
        self.assertIn("ox_guard_selftest", self.run_on("on")["guard_self_test"]["instruction"])

    def test_commented_or_look_alike_entries_do_not_count(self):
        self.config.write_text('# [hooks.state."%s"]\n'
                               '[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use"]\n'
                               '[hooks.state."xoptimax@m:hooks/hooks.json:pre_tool_use:0:0"]\n'
                               '[hooks.state."optimax@m:.codex-plugin/hooks.json:pre_tool_use:0:0"]\n' % self.KEY,
                               encoding="utf-8")
        self.assertEqual(self.run_on("status")["guard_trust"], "untrusted")

    def test_unreadable_missing_or_oversized_config_is_unknown_never_trusted(self):
        self.assertEqual(self.run_on("status")["guard_trust"], "unknown")  # no config.toml
        self.config.mkdir()  # a directory where the file should be
        self.assertEqual(self.run_on("status")["guard_trust"], "unknown")
        self.config.rmdir()
        self.config.write_text('[hooks.state."%s"]\n' % self.KEY + "#" * (3 << 20), encoding="utf-8")
        result = self.run_on("status")
        self.assertEqual(result["guard_trust"], "unknown")
        self.assertIn("ox_guard_selftest", result["guard_self_test"]["instruction"])

    def test_codex_home_defaults_to_dot_codex_in_the_home_directory(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "config.toml").write_text('[hooks.state."%s"]\n' % self.KEY, encoding="utf-8")
        result = self.ok(self.root, "u1", "s1", "--platform", "codex", "status")
        self.assertEqual(result["guard_trust"], "unverified")

    def test_nothing_is_added_for_other_platforms_and_the_file_is_never_written(self):
        self.config.write_text('[hooks.state."%s"]\n' % self.KEY, encoding="utf-8")
        before = (self.config.read_bytes(), self.config.stat().st_mtime_ns, sorted(os.listdir(self.codex_home)))
        for arguments in (("status",), ("--platform", "claude", "status"), ("--platform", "claude", "on")):
            result = self.ok(self.root, "u1", "s1", *arguments, env=self.env_extra)
            self.assertNotIn("guard_trust", result)
            self.assertNotIn("guard_self_test", result)
        self.run_on("on")
        self.run_on("status")
        self.assertEqual((self.config.read_bytes(), self.config.stat().st_mtime_ns,
                          sorted(os.listdir(self.codex_home))), before)
        os.remove(self.config)
        self.run_on("status")
        self.assertFalse(self.config.exists(), "a missing config.toml is not created")


if __name__ == "__main__":
    unittest.main()
