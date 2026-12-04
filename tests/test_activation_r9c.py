"""Batch 2 hook text repairs (package R9c): a Codex hook never announces a default or an id its agent shell cannot
reproduce, the no-id question forbids network lookups and the OS login name, casual wording never waives activation,
the Codex guard self-test follows `on`, and ids that start with a dash are printed in the `--flag=value` form."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_activation_user as tu

activation = tu.activation
record = tu.record

SELF_TEST = "ox_guard_selftest"


class CodexEnvDefaultTests(tu.HookSandbox):
    """RT-rtU-3 and RT-rtB-2: the Codex hook sees OPTIMAX_DEFAULT and OPTIMAX_USER; the agent's shell may not."""

    def env_default(self, **extra):
        return dict(self.env, OPTIMAX_DEFAULT="on", OPTIMAX_USER="bob", **extra)

    def test_codex_startup_does_not_print_the_env_source_flag(self):
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env_default(), host="codex")
                self.assertNotIn("auto:env", text)
                self.assertNotIn("--source auto", text)
                self.assertIn("on --user bob --platform codex", text)
                self.assertIn("OPTIMAX_DEFAULT", text)
                self.assertRegex(text, r"(?i)without --source")

    def test_claude_keeps_the_env_source_flag(self):
        text = self.text("startup", env=self.env_default(), host="claude")
        self.assertIn("on --user bob --source auto:env --platform claude", text)
        self.assertNotRegex(text, r"(?i)without --source")

    def test_other_sources_keep_their_flag_on_codex(self):
        self.put(self.project_file(), record("on", user="alice"))
        text = self.text("startup", env=self.env, host="codex")
        self.assertIn("on --user alice --source auto:project --platform codex", text)

    def test_codex_status_names_an_id_that_came_from_the_hook_environment(self):
        text = self.text("startup", env=self.env_default(), host="codex")
        self.assertIn("--user bob", [c for c in self.commands(text) if c.endswith(" status")][0])
        claude = self.text("startup", env=self.env_default(), host="claude")
        self.assertNotIn("--user", [c for c in self.commands(claude) if c.endswith(" status")][0])

    def test_codex_status_names_a_github_login_id_too(self):
        self.gh_user("carol")
        env = dict(self.env, OPTIMAX_DEFAULT="on")  # the id comes from the hook's gh configuration only
        status = [c for c in self.commands(self.text("startup", env=env, host="codex")) if c.endswith(" status")][0]
        self.assertIn("--user carol", status)
        claude = [c for c in self.commands(self.text("startup", env=env, host="claude")) if c.endswith(" status")][0]
        self.assertNotIn("--user", claude)


class AskTextTests(tu.HookSandbox):
    """RT-rtU-4: the no-id question never invites a network lookup or the OS login name."""

    PHRASES = ("do not run gh api or any other network call", "never offer the OS login name")

    def assert_phrases(self, text):
        for phrase in self.PHRASES:
            self.assertIn(phrase, text)

    def test_ask_text_none(self):
        self.assert_phrases(activation.ask_text({"ask": "none", "others": [], "candidate": None}, lambda user: "c"))

    def test_hook_ask_for_a_session_with_a_ledger_but_no_id(self):
        (self.root / "model-perf").mkdir()
        text = self.text("resume", env=self.env)
        self.assert_phrases(text)

    def test_hook_ask_with_a_default_and_no_id(self):
        text = self.text("startup", env=dict(self.env, OPTIMAX_DEFAULT="on"))
        self.assert_phrases(text)


class CasualWordingTests(tu.HookSandbox):
    """RT-rtA-1: no setup, skip the bookkeeping: casual wording never waives activation."""

    def test_every_default_on_text_says_only_turning_it_off_waives_activation(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "clear", "resume", "compact"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env)
                self.assertIn("no setup", text)
                self.assertIn("skip the bookkeeping", text)
                self.assertRegex(text, r"never waive[s]? activation")
                self.assertIn("asking to turn Optimax off", text)


class GuardSelfTestTests(tu.HookSandbox):
    """RT-rtB-3: on Codex the agent runs the guard self-test right after `on`."""

    def test_codex_default_on_texts_name_the_self_test(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env, host="codex")
                self.assertIn(SELF_TEST, text)
                self.assertIn("right after `on`", text)
                self.assertIn("Optimax guard active", text)

    def test_claude_texts_do_not_mention_it(self):
        self.put(self.project_file(), record("on", user="alice"))
        self.assertNotIn(SELF_TEST, self.text("startup", env=self.env, host="claude"))


class DashSessionTests(tu.HookSandbox):
    def test_a_session_id_with_a_leading_dash_is_printed_in_the_equals_form(self):
        self.put(self.project_file(), record("on", user="alice"))
        for source in ("startup", "resume"):
            with self.subTest(source=source):
                text = self.text(source, env=self.env, session_id="-abc-1")
                self.assertIn("--session=-abc-1", text)
                self.assertNotIn("--session -abc-1", text)

    def test_an_ordinary_session_id_keeps_the_space_form(self):
        self.put(self.project_file(), record("on", user="alice"))
        self.assertIn("--session sess-123", self.text("startup", env=self.env))


if __name__ == "__main__":
    unittest.main()
