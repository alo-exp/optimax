"""Batch 2 controller repairs (package R9c): `--user auto` in any letter case, the ready `on` command quoting,
one timestamp grammar for the controller and the ladder, receipt commands and unverified runs in the templates and
status, one-line `--json` templates, and the Codex env-backed default hint."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_performance_controller as cc
import test_performance_user as tu

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import activation
import ladder
import performance
from performance import Engine


class UserAutoLetterCaseTests(tu.UserCase):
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
        for root in ("C:\\a$b", "C:\\a`b", 'C:\\a"b', "C:\\a%b%", "C:\\\\server\\share", "C:\\proj\\", "C:\\a\\\\b"):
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
        text = performance._ready_command("/tmp/p", "-abc", "claude")("me")
        self.assertIn(" --session=-abc on --user me", text)
        self.assertNotIn("--session -abc", text)
        self.assertIn(" --session abc on --user me", performance._ready_command("/tmp/p", "abc", "claude")("me"))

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

    def test_claude_on_and_status_carry_the_claude_receipt_command(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "claude")
        expected = "python3 -I -B %s claude --agent-id <agentId> --session-id=s1" % shlex.quote(str(RECEIPT))
        self.assertEqual(on["receipt_command"], expected)
        self.assertEqual(self.ok(self.root, "u1", "s1", "status", "--platform", "claude")["receipt_command"],
                         expected)
        self.assertIn("receipt_command", on["assess_instruction"])
        self.assertIn("verified", on["assess_instruction"])
        self.assertIn("tell the user", on["assess_instruction"].lower())

    def test_codex_carries_the_codex_receipt_command(self):
        on = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.assertEqual(on["receipt_command"], "python3 -I -B %s codex --parent-thread=s1 "
                         "--task-name /root/ox_<run_id first 12>_<label>" % shlex.quote(str(RECEIPT)))

    def test_unknown_host_names_both_commands(self):
        on = self.ok(self.root, "u1", "s1", "on")
        self.assertIn(" claude --agent-id <agentId> --session-id=s1", on["receipt_command"])
        self.assertIn(" codex --parent-thread=s1 ", on["receipt_command"])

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

    def test_the_printed_receipt_forms_are_accepted_by_receipt_py_for_an_id_with_a_leading_dash(self):
        on = self.on_with_dash_session("-dash-1", "claude")
        words = shlex.split(on["receipt_command"].replace("<agentId>", "agent-x"))
        self.assertIn("--session-id=-dash-1", words)
        done = subprocess.run(words + ["--projects-dir=" + str(self.base / "none")], capture_output=True, text=True)
        self.assertEqual(json.loads(done.stderr)["error"], "not_found", done.stderr)  # exit 2, not a usage error
        codex = shlex.split(self.on_with_dash_session("-dash-2", "codex")["receipt_command"]
                            .replace("<run_id first 12>", "abc").replace("<label>", "x"))
        self.assertIn("--parent-thread=-dash-2", codex)
        done = subprocess.run(codex + ["--sessions-dir=" + str(self.base / "none")], capture_output=True, text=True)
        self.assertEqual(json.loads(done.stderr)["error"], "not_found", done.stderr)


class UnverifiedAssessmentsAreFlaggedTests(cc.ControllerCase):
    """RT-rtB-1: status says which runs were assessed with verified false and tells the agent to tell the user."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")

    def prepared(self):
        return self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=cc.CODEX_MODELS, available_steps=list(range(7))))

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

    def test_another_sessions_unverified_runs_are_not_this_sessions_count(self):
        run = self.prepared()
        self.assess(run, False)
        self.ok(self.root, "u1", "s2", "on")
        self.assertNotIn("unverified_runs", self.ok(self.root, "u1", "s2", "status"))

    def test_assess_itself_says_so_when_it_records_an_unverified_run(self):
        result = self.assess(self.prepared(), False)
        self.assertIn("tell the user", result["unverified_notice"].lower())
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
                self.assertIn(" %s --json '{" % command, text)
                self.assertTrue(text.startswith("python3 -I -B "))
        self.assertIn('"role":"executor"', on["prepare_json_template"])
        self.assertIn('"role":"advisor"', on["prepare_advisor_json_template"])

    def test_a_filled_json_template_runs_as_written(self):
        self.ok(self.root, "u1", "s1", "on")
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_json_template"]
        filled = template.replace("<low|medium|high|design>", "medium").replace(
            '{"<family>":"<model id>"}', json.dumps(cc.CODEX_MODELS)).replace(
            "[<supported rung indices>]", "[0,1,2,3,4,5,6]")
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
        self.assertIn(' assess --json "{\\"run_id\\":\\"<run_id>\\"', text)
        self.assertIn('--root "%s"' % self.root, text)


class CodexEnvDefaultControllerTests(tu.UserCase):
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

    def test_other_outputs_do_not_carry_it(self):
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "on", "--platform", "claude"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s2", "on"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "status", "--platform", "codex"))
        self.assertNotIn("required_next_step", self.ok(self.root, "u1", "s1", "off", "--platform", "codex"))


if __name__ == "__main__":
    unittest.main()
