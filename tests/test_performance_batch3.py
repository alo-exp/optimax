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
from test_performance_controller import (CLAUDE_MODELS, SCRIPT, ControllerCase, DamagedLedgerCase, git, read_records,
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


class AssessTypeErrorsTogether(ControllerCase):
    """P2a-R1-02: one ValueError names every unusable field."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def test_a_bad_score_and_a_bad_verified_are_reported_in_one_error(self):
        run = self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])
        before = self.engine.path.read_bytes()
        with self.assertRaises(ValueError) as caught:
            self.engine.assess(run["run_id"], "5", run["model_id"], "low", "exec-1", "yes")
        message = str(caught.exception)
        self.assertIn("score must be an integer from 0 to 5", message)
        self.assertIn("verified must be a boolean", message)
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_one_bad_field_keeps_its_own_message(self):
        run = self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])
        with self.assertRaisesRegex(ValueError, "^verified must be a boolean$"):
            self.engine.assess(run["run_id"], 4, run["model_id"], "low", "exec-1", "yes")


class LenientOffAndDoctor(DamagedLedgerCase):
    """P2b-R1-01..03: `off` on a torn-but-parseable tail stays off; `off` takes any ASCII digit sequence only;
    doctor explains a byte order mark."""

    def test_off_after_a_parseable_short_torn_row_is_not_undone_by_doctor_repair(self):
        torn = self.good + b"2,9,2026-12-04T10:00:00+00:00,"  # a valid CSV row, cut short, no final newline
        self.path.write_bytes(torn)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["session_state"], "off")
        backups = [name for name in os.listdir(self.root / "model-perf") if ".corrupt-" in name]
        self.assertEqual(len(backups), 1, "the longer original is saved")
        self.assertEqual((self.root / "model-perf" / backups[0]).read_bytes(), torn)
        repaired = self.cli(self.root, "u1", "sA", "doctor", "--repair")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])

    def sequences_of_session_rows(self):
        return [row[1] for row in read_records(self.path)[1:] if row[3] == "session"]

    def test_off_ignores_a_superscript_or_arabic_indic_sequence_instead_of_crashing(self):
        for text in ("\u00b2", "\u0663", "\uff13"):
            with self.subTest(sequence=text):
                records = read_records(self.path_with(self.good))
                records[-1][1] = text  # the launch row's sequence field
                write_records(self.path, records)
                self.break_session_row(sequence=3, value='"yes"')  # the ledger no longer validates
                done = self.cli(self.root, "u1", "sA", "off")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(json.loads(done.stdout)["session_state"], "off")

    def path_with(self, payload):
        self.path.write_bytes(payload)
        return self.path

    def test_doctor_on_a_ledger_with_a_byte_order_mark_says_so_and_offers_repair(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + self.good)
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(report["healthy"])
        text = json.dumps(report)
        self.assertIn("byte order mark", text)
        self.assertNotIn("move the file aside", text)
        self.assertTrue(report["repair"]["available"])
        fixed = self.ok(self.root, "u1", "sA", "doctor", "--repair")
        self.assertTrue(fixed["repaired"])
        self.assertTrue(self.path.read_bytes().startswith(b"schema_version,"))
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")
        self.assertEqual(len(list((self.root / "model-perf").glob("*.corrupt-*"))), 1)


class UserSpellingMismatch(DamagedLedgerCase):
    """P2b-R1-04: a ledger recorded for `Alice` read with `--user alice` (a case-insensitive volume) names the
    owner and the command that works, instead of calling the file corrupt."""

    def setUp(self):
        super().setUp()
        records = read_records(self.path)
        for row in records[1:]:
            row[4] = "U1"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"U1"')
        write_records(self.path, records)

    def test_status_on_and_prepare_name_the_owner_and_the_rerun(self):
        for arguments in (("status",), ("on",)):
            with self.subTest(command=arguments[0]):
                done = self.cli(self.root, "u1", "sA", *arguments)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("ledger holds user U1", done.stderr)
                self.assertIn("rerun with --user U1", done.stderr)
                self.assertNotIn("corrupt ledger event", done.stderr)
                self.assertNotIn("Restore the file", done.stderr)

    def test_doctor_names_the_owner_instead_of_moving_the_file_aside(self):
        report = self.ok(self.root, "u1", "sA", "doctor")
        text = json.dumps(report)
        self.assertIn("rerun with --user U1", report["hint"])
        self.assertNotIn("move the file aside", text)
        self.assertEqual(report["ledger_user"], "U1")

    def test_the_owner_spelling_works(self):
        self.path.rename(self.path.with_name("U1-model-perf.csv"))
        self.assertEqual(self.ok(self.root, "U1", "sA", "status")["session_state"], "on")
        self.assertTrue(self.ok(self.root, "U1", "sA", "doctor")["healthy"])


class DoctorLines(DamagedLedgerCase):
    """P2b-R1-05 / P2b-R1-06: doctor names the line where the bad row starts and refuses symlinked paths."""

    def test_an_unparseable_row_is_reported_at_the_line_it_starts_on(self):
        lines = self.good.count(b"\n")
        self.path.write_bytes(self.good + b'1,2,3,"torn')
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(report["healthy"])
        self.assertEqual(report["first_bad"]["line"], lines + 1)
        self.assertEqual(report["first_bad"]["sequence"], lines)  # the row's own number: header is line 1

    def test_a_symlinked_model_perf_directory_says_symlinks_are_not_allowed(self):
        real = self.base / "elsewhere"
        real.mkdir()
        (self.root / "model-perf").rename(real / "model-perf")
        (self.root / "model-perf").symlink_to(real / "model-perf")
        done = self.cli(self.root, "u1", "sA", "doctor")
        self.assertEqual(done.returncode, 1)
        self.assertIn("symlink", done.stderr)
        self.assertNotIn("Errno", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class ReconcileReplacedTransition(ControllerCase):
    """P2b-R1-07: a transition the replay re-derives under another epoch is `replaced`, not `dropped`."""

    MODELS = {"haiku": "h1", "sonnet": "s1", "opus": "o1", "fable": "f1"}

    def test_a_rederived_transition_is_counted_as_replaced_and_still_appended(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("sa", True)
        engine.set_enabled("sb", True)
        path = engine.path
        common = path.read_bytes()
        steps = list(range(6))
        engine.prepare("sa", "claude", "executor", "medium", self.MODELS, steps)  # main's own first epoch
        main_bytes = path.read_bytes()
        path.write_bytes(common)
        for index in range(5):  # ours: the same track started elsewhere, then five low scores
            run = engine.prepare("sb", "claude", "executor", "medium", self.MODELS, steps)
            done = engine.assess(run["run_id"], 1, run["model_id"], run["effort"], "ex-%d" % index, True)
        self.assertEqual(done["transition"]["reason"], "low_performance")
        our_bytes = path.read_bytes()

        def load(payload):
            path.write_bytes(payload)
            with engine._locked() as access:
                return engine._load(access)
        base, ours = load(main_bytes), load(our_bytes)
        merged, report = engine._replay_onto(base, ours, "sb")
        appended = [row["data"]["reason"] for row in merged[len(base):] if row["event_type"] == "transition"]
        self.assertEqual(appended, ["low_performance"])
        self.assertEqual(report["dropped_rows"], {"transition": 1}, "only our superseded `initial` transition")
        self.assertEqual(report["replaced"], 1)


class ReplaceRetry(ControllerCase):
    """P2b-R1-08: a PermissionError from os.replace (a reader holding the file open without share-delete on
    Windows) is retried briefly, then reported clearly; the old ledger stays."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)
        self.sleeps = []

    def refuse_replace(self, times):
        real, calls = os.replace, []

        def replace(*arguments, **keywords):
            calls.append(arguments)
            if len(calls) <= times:
                raise PermissionError(13, "Access is denied")
            return real(*arguments, **keywords)
        return replace, calls

    def test_a_short_denial_is_retried_and_the_write_succeeds(self):
        replace, calls = self.refuse_replace(3)
        with patch("performance.os.replace", replace), patch("performance.time.sleep", self.sleeps.append):
            result = self.engine.set_enabled("s1", False)
        self.assertEqual(result["session_state"], "off")
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(self.sleeps), 3)
        self.assertLess(sum(self.sleeps), 2)
        self.assertEqual(self.engine.status("s1")["session_state"], "off")

    def test_a_lasting_denial_ends_in_a_clear_error_and_keeps_the_old_ledger(self):
        before = self.engine.path.read_bytes()
        replace, calls = self.refuse_replace(10 ** 6)
        with patch("performance.os.replace", replace), patch("performance.time.sleep", self.sleeps.append):
            with self.assertRaisesRegex(ValueError, "could not replace the ledger.*another program.*try again"):
                self.engine.set_enabled("s1", False)
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertEqual([entry.name for entry in self.engine.directory.iterdir()], [self.engine.path.name])
        self.assertLess(sum(self.sleeps), 5, "the wait is bounded")


class SessionGrammar(ControllerCase):
    """PX-R1-02: the controller accepts exactly the session ids the guard and receipt accept."""

    BAD = ("a+b c", ".", "..", "...", "a/b", "x" * 129, "a\nb", "caf\u00e9", "a;b")
    GOOD = ("s1", "-lead", "a.b", ".hidden", "a:b_c-d", "x" * 128, "..a")

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")

    def test_on_off_status_and_prepare_refuse_a_bad_id_and_write_nothing(self):
        for session in self.BAD:
            with self.subTest(session=session):
                for call in (lambda: self.engine.set_enabled(session, True), lambda: self.engine.set_enabled(session, False),
                             lambda: self.engine.status(session),
                             lambda: self.engine.prepare(session, "codex", "executor", "low",
                                                         {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])):
                    with self.assertRaisesRegex(ValueError, "session must be 1 to 128 characters"):
                        call()
        self.assertFalse((self.root / "model-perf").exists())

    def test_every_id_the_guard_accepts_is_accepted(self):
        for session in self.GOOD:
            with self.subTest(session=session):
                self.assertEqual(self.engine.set_enabled(session, True)["session_state"], "on")
                self.assertEqual(self.engine.status(session)["session_state"], "on")

    def test_the_cli_refuses_a_bad_id_for_on_off_and_status_before_writing(self):
        for command in ("on", "off", "status"):
            for session in ("a+b c", ".."):
                with self.subTest(command=command, session=session):
                    done = self.cli(self.root, "u1", session, command)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("session must be 1 to 128 characters", done.stderr)
        self.assertFalse((self.root / "model-perf").exists())


class DeviceNameUsers(ControllerCase):
    """P1-R1-01 (controller copy): an id whose part before its first dot is a Windows device name is refused."""

    REFUSED = ("aux.smith", "AUX.smith", "con", "con.x", "nul.tar", "com1.5", "COM0", "lpt0", "lpt9.txt", "prn.a.b",
               "com0.x")
    ALLOWED = ("auxiliary", "console.x", "smith.aux", "a.con", "com10", "lpt", "com", "nulled.x")

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def test_the_engine_refuses_device_names_and_creates_nothing(self):
        for user in self.REFUSED:
            with self.subTest(user=user), self.assertRaisesRegex(ValueError, "user must be an explicit safe user ID"):
                Engine(self.root, user)
        self.assertFalse((self.root / "model-perf").exists())

    def test_other_ids_stay_valid(self):
        for user in self.ALLOWED:
            with self.subTest(user=user):
                self.assertEqual(Engine(self.root, user).user, user)

    def test_the_cli_refuses_aux_smith_with_a_nonzero_exit_and_writes_nothing(self):
        done = self.cli(self.root, "aux.smith", "s1", "on")
        self.assertEqual(done.returncode, 1)
        self.assertIn("safe user ID", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse((self.root / "model-perf").exists())


class NoFollowWithoutOnofollow(ControllerCase):
    """CL-008: where os.O_NOFOLLOW does not exist (Windows) a symlinked ledger is still refused."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)
        real = self.engine.path.with_name("real.csv")
        self.engine.path.rename(real)
        self.engine.path.symlink_to(real)
        self.real = real

    def test_reading_a_symlinked_ledger_is_refused(self):
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            with self.engine._transaction(None) as access:
                with self.assertRaisesRegex(ValueError, "symlink"):
                    self.engine._read_ledger_bytes(access)
                with self.assertRaisesRegex(ValueError, "symlink"):
                    self.engine._load(access)

    def test_scanning_a_symlinked_file_for_a_needle_is_refused(self):
        import performance
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            with self.assertRaisesRegex(ValueError, "symlink"):
                performance._file_contains(self.engine.path, (b"s1",))

    def test_a_regular_ledger_and_a_missing_one_behave_as_before(self):
        import performance
        self.engine.path.unlink()
        self.real.rename(self.engine.path)
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            self.assertEqual(self.engine.status("s1")["session_state"], "on")
            self.assertTrue(performance._file_contains(self.engine.path, (b"s1",)))
            self.engine.path.unlink()
            with self.engine._transaction(None) as access:
                self.assertIsNone(self.engine._read_ledger_bytes(access))


class TrackedDamagedLedger(ControllerCase):
    """CL-010 (doctor reads the committed copy in memory) and CL-012 (a restore command that works anywhere)."""

    def setUp(self):
        super().setUp()
        self.root = self.repo()
        engine = Engine(self.root, "u1")
        engine.set_enabled("sA", True)
        self.path = engine.path
        git(self.root, "add", "-f", "model-perf")
        git(self.root, "commit", "-q", "-m", "ledger")
        self.good = self.path.read_bytes()
        self.path.write_bytes(self.good + b'1,2,3,"torn')

    def test_read_only_doctor_needs_no_temporary_file(self):
        with patch("tempfile.TemporaryFile", side_effect=OSError("no usable temporary directory")):
            report = Engine(self.root, "u1").doctor()
        self.assertTrue(report["git_tracked"])
        self.assertTrue(report["head_copy_valid"])
        self.assertIn("restore_command", report)

    def test_a_committed_copy_that_is_unparseable_is_reported_as_not_valid_without_a_temporary_file(self):
        git(self.root, "commit", "-q", "-a", "-m", "damaged")
        with patch("tempfile.TemporaryFile", side_effect=OSError("no usable temporary directory")):
            report = Engine(self.root, "u1").doctor()
        self.assertTrue(report["git_tracked"])
        self.assertFalse(report["head_copy_valid"])

    def test_the_restore_command_works_from_any_directory(self):
        report = Engine(self.root, "u1").doctor()
        command = report["restore_command"]
        self.assertIn("-C", command)
        outside = self.base / "elsewhere"
        outside.mkdir()
        done = subprocess.run(shlex.split(command), cwd=outside, capture_output=True, text=True,
                              env=dict(os.environ, **{"GIT_CONFIG_GLOBAL": os.devnull}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.path.read_bytes(), self.good)

    def test_the_restore_hint_in_the_off_refusal_is_root_anchored_too(self):
        self.path.write_bytes(b"not a ledger\n")
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("git -C %s restore -- model-perf/u1-model-perf.csv" % shlex.quote(str(self.root)), done.stderr)


class WindowsQuoting(ControllerCase):
    """CL-011: the printed doctor command uses the hook's quoting rule on Windows."""

    def command_for(self, name):
        root = self.base / name
        root.mkdir()
        engine = Engine(root, "u1")
        with patch.object(sys, "platform", "win32"):
            return engine.doctor_command()

    def test_dollar_backtick_percent_and_quote_in_the_root_give_the_placeholder(self):
        for name in ("p$x", "b`t", "pc%x"):
            with self.subTest(root=name):
                command = self.command_for(name)
                self.assertIn("--root \"<path>\" --user u1", command)

    def test_a_plain_windows_root_is_double_quoted(self):
        command = self.command_for("plain dir")
        self.assertIn('--root "%s" --user u1' % (self.base / "plain dir"), command)


if __name__ == "__main__":
    unittest.main()
