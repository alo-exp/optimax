"""Batch 3 repairs for the activation hook (S3): P3-R1-01, P3-R1-06, P3-R1-08, P1-R1-01, CL-002."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import shlex
import unittest
from unittest.mock import patch

import test_activation as base
import test_activation_user as user_tests

activation = base.activation
record = base.record
SELF_TEST = "ox_guard_selftest"


class OverlongFallbackTests(user_tests.HookSandbox):
    """P3-R1-01: the fixed fallback text keeps what a Codex session needs after `on`."""

    def worst_case(self, host, source="startup", **env_extra):
        self.gh_user("g" * 128)
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        env = dict(self.env, OPTIMAX_DEFAULT="on", **env_extra)
        return self.text(source, env=env, host=host, session_id="s" * 128)

    def test_p3_r1_01_codex_env_default_with_128_char_ids_keeps_the_self_test_line(self):
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.worst_case("codex", source)
                self.assertLessEqual(len(text), activation.HOOK_CONTEXT_LIMIT)
                self.assertIn(SELF_TEST, text)
                self.assertIn("Optimax guard active", text)
                self.assertRegex(text, r"(?i)without --source")
                self.assertIn("optimax:optimax", text)  # the skill still gets loaded first

    def test_p3_r1_01_claude_keeps_the_plain_fixed_text(self):
        text = self.worst_case("claude")
        self.assertEqual(text, activation._OVERLONG_TEXT)

    def test_p3_r1_01_codex_without_a_default_gets_no_self_test_line(self):
        self.gh_user("g" * 128)
        for index in range(5):
            self.ledger(("%d" % index) * 128)
        text = self.text("resume", env=self.env, host="codex", session_id="s" * 128)
        self.assertNotIn(SELF_TEST, text)


class UnusableCodexCwdTests(user_tests.HookSandbox):
    """P3-R1-06: the hook mirrors the guard: an unusable Codex cwd uses the inherited project dir, and only it."""

    def test_px02_unusable_codex_cwd_uses_the_inherited_project_dir_as_the_only_base(self):
        self.put(self.project_file(), record("on", user="alice"))
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.root))
        for cwd in ("relative", str(self.base / "no-such-dir"), None, 5):
            with self.subTest(cwd=cwd):
                text = self.text("startup", env=env, host="codex", cwd=cwd)
                self.assertIsNotNone(text)
                self.assertIn("--root " + shlex.quote(str(self.root)), text)
                self.assertIn("--platform codex", text)

    def test_px02_unusable_codex_cwd_never_falls_through_to_another_base(self):
        # the inherited dir is unusable too: nothing to print
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.base / "no-such-dir"))
        self.assertIsNone(self.text("startup", env=env, host="codex", cwd="relative"))

    def test_px02_a_usable_codex_cwd_still_wins_over_the_inherited_dir(self):
        other = self.base / "other"
        other.mkdir()
        activation.write_default(other, "project", "bob", True, env={}, home=self.home, now=base.NOW)
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text("startup", env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)), host="codex",
                         cwd=str(other))
        self.assertIn("--root " + shlex.quote(str(other)), text)
        self.assertNotIn(str(self.root), text)


class StatusUserTests(user_tests.HookSandbox):
    """P3-R1-03 and P3-R1-02: the status command names the user the text tells the model to use."""

    def status_command(self, text):
        return [c for c in self.commands(text) if c.endswith(" status")][0]

    def test_p3_r1_03_the_text_does_not_tell_the_model_to_pass_the_default_user_to_status(self):
        # The status command stays without --user (P3-05: the controller finds the ledger that already holds the
        # session), so the text may not say "Use it as --user" without saying it is for the `on` command.
        self.put(self.project_file(), record("on", user="bob"))
        activation.write_pin(self.root, "carol", now=base.NOW)
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertIn("Optimax user id: bob", text)
                self.assertIn("on --user bob", text)
                self.assertNotIn("--user", self.status_command(text))
                self.assertNotIn("Use it as --user;", text)
                self.assertIn("Use it as --user in the `on` command; the status command finds the id by itself", text)

    def test_p3_r1_02_the_hook_comment_does_not_claim_git_is_never_run(self):
        source = activation.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        self.assertFalse("the hook never runs git" in text, "the comment in _hook_project is false")
        self.assertFalse("This module\nnever runs git:" in text, "the module docstring is false for the hook's id lookup")


class HostFromTurnIdTests(unittest.TestCase):
    """P3-R1-08: a turn_id marks Codex when the transcript path names no host."""

    def test_p3_r1_08_turn_id_with_an_unnamed_transcript_path_is_codex(self):
        data = {"turn_id": "t", "transcript_path": "/x/logs/a.jsonl"}
        self.assertEqual(activation._hook_host(data, {}), "codex")

    def test_p3_r1_08_no_turn_id_and_an_unnamed_path_stays_unknown(self):
        self.assertIsNone(activation._hook_host({"transcript_path": "/x/logs/a.jsonl"}, {}))

    def test_p3_r1_08_a_path_that_names_a_host_still_wins_over_turn_id(self):
        data = {"turn_id": "t", "transcript_path": "/home/u/.claude/projects/p/s.jsonl"}
        self.assertEqual(activation._hook_host(data, {}), "claude")


class ReservedDeviceNameTests(user_tests.UserSandbox):
    """P1-R1-01: an id whose part before the first dot is a Windows device name is refused."""

    NAMES = ("aux.smith", "AUX.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "com0", "lpt0", "com0.x",
             "prn", "NUL", "Com9.a.b")

    def test_p1_r1_01_the_id_check_refuses_device_names_with_or_without_a_suffix(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertFalse(activation._safe_id(name))

    def test_p1_r1_01_ordinary_ids_that_only_contain_a_device_name_stay_valid(self):
        for name in ("smith.aux", "auxiliary", "console", "com10", "lpt10.x", "a.con", "com", "nully", "alice"):
            with self.subTest(name=name):
                self.assertTrue(activation._safe_id(name))

    def test_p1_r1_01_writers_refuse_a_device_name_before_writing(self):
        with self.assertRaises(ValueError):
            activation.write_pin(self.root, "aux.smith", now=base.NOW)
        with self.assertRaises(ValueError):
            activation.write_default(self.root, "project", "con.x", True, env={}, home=self.home, now=base.NOW)
        self.assertFalse((self.root / ".optimax").exists())

    def test_p1_r1_01_an_environment_user_that_is_a_device_name_is_not_an_id(self):
        result = self.who(env=dict(self.env, OPTIMAX_USER="aux.smith"))
        self.assertIsNone(result["user_id"])


class HookTextBoundTests(user_tests.HookSandbox):
    """CL-002: the casual-wording sentence appears once, and the long-path fixtures fit under macOS TMPDIR."""

    def test_cl_002_the_casual_wording_rule_is_stated_once(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertEqual(text.count("Casual wording"), 1)
                self.assertEqual(text.count("skip the bookkeeping"), 1)
                self.assertEqual(text.count("waive"), 1)  # one sentence, not two that say the same
                self.assertEqual(text.count("only the user asking to turn Optimax off"), 1)

    def test_cl_002_the_single_sentence_still_names_the_waiver_rule(self):
        self.assertIn("no setup", activation._CASUAL_LINE)
        self.assertIn("skip the bookkeeping", activation._CASUAL_LINE)
        self.assertRegex(activation._CASUAL_LINE, r"never waive[s]? activation")
        self.assertIn("asking to turn Optimax off", activation._CASUAL_LINE)


if __name__ == "__main__":
    unittest.main()
