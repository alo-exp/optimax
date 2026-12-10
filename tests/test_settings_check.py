"""0.7.7 W6: the read-only Claude Code settings check (settings_check.py)."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/optimax/scripts"
SCRIPT = SCRIPTS / "settings_check.py"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import settings_check  # noqa: E402
import usage_cost  # noqa: E402

SETTINGS_KEYS = ("subagentPromptCacheTtl", "autoCompactWindow", "bashOutputMaxChars", "skillListingBudgetFraction",
                 "skillListingMaxDescChars")
AGENT_KEY = "agents/general-purpose.md"
GOOD = {"subagentPromptCacheTtl": "5m", "autoCompactWindow": 200000, "bashOutputMaxChars": 10000,
        "skillListingBudgetFraction": 0.005, "skillListingMaxDescChars": 300}

# The shared vector: (user settings, project settings, local settings, env, flagged keys). activation.py reads the
# findings through settings_check, and the activation tests run the same vector through the hook line.
VECTOR = [
    ({}, {}, {}, {}, set(SETTINGS_KEYS)),
    (GOOD, {}, {}, {}, set()),
    (dict(GOOD, subagentPromptCacheTtl="1h"), {}, {}, {}, {"subagentPromptCacheTtl"}),
    (GOOD, {"autoCompactWindow": 400000}, {}, {}, {"autoCompactWindow"}),
    (dict(GOOD, autoCompactWindow=400000), {"autoCompactWindow": 150000}, {}, {}, set()),
    (GOOD, {"bashOutputMaxChars": 50000}, {"bashOutputMaxChars": 12000}, {}, set()),
    (GOOD, {}, {"skillListingMaxDescChars": 1536}, {}, {"skillListingMaxDescChars"}),
    (GOOD, {}, {}, {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "500000"}, {"autoCompactWindow"}),
    (dict(GOOD, autoCompactWindow="auto"), {}, {}, {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "180000"}, set()),
    (dict(GOOD, autoCompactWindow="auto"), {}, {}, {}, {"autoCompactWindow"}),
    (dict(GOOD, skillListingBudgetFraction=0.01), {}, {}, {}, {"skillListingBudgetFraction"}),
    (dict(GOOD, bashOutputMaxChars=15000), {}, {}, {}, set()),
    (dict(GOOD, bashOutputMaxChars=15001), {}, {}, {}, {"bashOutputMaxChars"}),
    (GOOD, {}, {}, {"BASH_MAX_OUTPUT_LENGTH": "50000"}, set()),  # sizes the read-back window, not the inline cap
    (dict(GOOD, bashOutputMaxChars=50000), {}, {}, {"BASH_MAX_OUTPUT_LENGTH": "5000"}, {"bashOutputMaxChars"}),
    ({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}}, {}, dict(GOOD, autoCompactWindow=100000), {},
     {"autoCompactWindow"}),
]


class SettingsCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = base / "home"
        self.root = base / "project"
        (self.home / ".claude").mkdir(parents=True)
        (self.root / ".claude").mkdir(parents=True)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def layers(self, user=None, project=None, local=None):
        for data, path in ((user, self.home / ".claude/settings.json"),
                           (project, self.root / ".claude/settings.json"),
                           (local, self.root / ".claude/settings.local.json")):
            if data is not None:
                self.write(path, data)

    def agent(self):
        return self.write(self.home / ".claude/agents/general-purpose.md", "---\nname: general-purpose\n---\nx\n")

    def check(self, env=None):
        return settings_check.check(env or {}, self.home, self.root)

    def keys(self, env=None):
        return {finding["key"] for finding in self.check(env)}


class FindingTests(SettingsCase):
    def test_the_shared_vector(self):
        self.agent()
        for user, project, local, env, flagged in VECTOR:
            with self.subTest(user=user, project=project, local=local, env=env):
                for path in (self.home / ".claude/settings.json", self.root / ".claude/settings.json",
                             self.root / ".claude/settings.local.json"):
                    if path.exists():
                        path.unlink()
                self.layers(user, project, local)
                self.assertEqual(self.keys(env), flagged)

    def test_nothing_configured_flags_every_key_and_the_agent(self):
        self.assertEqual([finding["key"] for finding in self.check()], list(SETTINGS_KEYS) + [AGENT_KEY])

    def test_a_finding_carries_key_current_recommended_why_and_fix(self):
        self.agent()
        self.layers(user=dict(GOOD, subagentPromptCacheTtl="1h"))
        (finding,) = self.check()
        self.assertEqual(finding["key"], "subagentPromptCacheTtl")
        self.assertEqual(finding["current"], "1h")
        self.assertEqual(finding["recommended"], "5m")
        self.assertEqual(finding["source"], "user")
        self.assertIn("2x input", finding["why"])
        self.assertIn("1.6x a 5-minute write", finding["why"])
        self.assertNotIn("\n", finding["why"])
        self.assertIn("python3 -I -c", finding["fix"])

    def test_absent_values_name_the_default(self):
        self.agent()
        self.layers(user={k: v for k, v in GOOD.items() if k != "bashOutputMaxChars"})
        (finding,) = self.check()
        self.assertEqual(finding["source"], "default")
        self.assertIn("30000", str(finding["current"]))
        self.assertEqual(finding["recommended"], 10000)

    def test_compact_window_mentions_the_23k_offset(self):
        self.agent()
        self.layers(user=dict(GOOD, autoCompactWindow=300000))
        (finding,) = self.check()
        self.assertIn("23k", finding["why"])
        self.assertEqual(finding["recommended"], 200000)

    def test_main_thread_prompt_cache_ttl_is_never_flagged_or_recommended(self):
        self.agent()
        self.layers(user=dict(GOOD, promptCacheTtl="1h"))
        self.assertEqual(self.check(), [])
        self.layers(user={})
        for finding in self.check():
            self.assertNotEqual(finding["key"], "promptCacheTtl")
            self.assertNotIn("promptCacheTtl'", finding["fix"])
            self.assertNotIn('"promptCacheTtl"', finding["fix"])

    def test_booleans_and_junk_values_never_count_as_numbers(self):
        self.agent()
        self.layers(user=dict(GOOD, bashOutputMaxChars=True, skillListingMaxDescChars="lots"))
        self.assertEqual(self.keys(), set())

    def test_an_unreadable_or_corrupt_settings_file_means_no_settings_finding(self):
        self.layers(user="{not json", project=GOOD)
        self.assertEqual(self.keys(), {AGENT_KEY})
        self.layers(user=GOOD, project="[1, 2]")
        self.assertEqual(self.keys(), {AGENT_KEY})

    def test_an_oversize_settings_file_means_no_settings_finding(self):
        self.agent()
        self.layers(user=dict(GOOD, padding="x" * (settings_check.SETTINGS_LIMIT + 1)))
        self.assertEqual(self.check(), [])

    def test_a_settings_directory_in_place_of_a_file_fails_open(self):
        self.agent()
        (self.root / ".claude/settings.json").mkdir()
        self.assertEqual(self.check(), [])

    def test_no_project_root_reads_the_user_layer_only(self):
        self.agent()
        self.layers(user=GOOD, project={"bashOutputMaxChars": 99999})
        self.assertEqual(settings_check.check({}, self.home, None), [])

    def test_claude_config_dir_moves_the_user_layer(self):
        other = Path(self.temp.name) / "config"
        self.write(other / "settings.json", GOOD)
        self.write(other / "agents/general-purpose.md", "x")
        self.assertEqual(self.keys({"CLAUDE_CONFIG_DIR": str(other)}), set())

    def test_the_agent_finding_prints_a_create_only_command(self):
        self.layers(user=GOOD)
        (finding,) = self.check()
        self.assertEqual(finding["key"], AGENT_KEY)
        self.assertEqual(finding["current"], "absent")
        fix = finding["fix"]
        self.assertIn(str(self.home / ".claude/agents/general-purpose.md"), fix)
        for text in ("maxTurns: 200", "autoCompactWindow: 150000", "tools: "):
            self.assertIn(text, fix)
        self.assertNotIn("model:", fix)

    def test_the_agent_text_keeps_the_stack_mcp_tools_and_nothing_wider(self):
        # an explicit tools allowlist drops every MCP tool that it does not list (Claude Code sub-agents docs)
        tools_line = [line for line in settings_check.AGENT_TEXT.splitlines() if line.startswith("tools: ")][0]
        tools = {tool.strip() for tool in tools_line[len("tools: "):].split(",")}
        self.assertEqual({tool for tool in tools if tool.startswith("mcp__")},
                         {"mcp__leanctx__*", "mcp__agentmemory__*"})
        self.assertNotIn("mcp__graphify__*", tools)  # 0.7.7: Graphify is not an agent tool
        self.assertNotIn("mcp__context-mode__*", tools)

    def test_the_troubleshooting_page_states_the_same_1h_write_ratio(self):
        page = (ROOT / "site/content/help/troubleshooting.md").read_text(encoding="utf-8")
        self.assertIn("1h cache writes cost 2x input (1.6x a 5-minute write)", page)
        self.assertNotIn("1.6x input", page)

    def test_the_stated_1h_write_ratio_matches_the_usage_cost_price_table(self):
        why = dict((check[0], check[4]) for check in settings_check._CHECKS)["subagentPromptCacheTtl"]
        self.assertIn("2x input", why)
        self.assertIn("1.6x a 5-minute write", why)
        for model, tiers in usage_cost.PRICES.items():
            for _, rates in tiers:
                with self.subTest(model=model):
                    self.assertAlmostEqual(rates["cw1h"] / rates["input"], 2)
                    self.assertAlmostEqual(rates["cw1h"] / rates["cw5m"], 1.6)

    def test_check_never_writes(self):
        before = sorted(str(p) for p in Path(self.temp.name).rglob("*"))
        self.check()
        self.assertEqual(sorted(str(p) for p in Path(self.temp.name).rglob("*")), before)


class FixCommandTests(SettingsCase):
    def run_fix(self, finding):
        env = dict(os.environ, HOME=str(self.home))
        result = subprocess.run(finding["fix"], shell=True, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fixes_edit_user_settings_with_a_backup_and_keep_other_keys(self):
        self.agent()
        path = self.write(self.home / ".claude/settings.json", {"theme": "dark", "subagentPromptCacheTtl": "1h"})
        original = path.read_text(encoding="utf-8")
        findings = self.check()
        self.assertEqual({f["key"] for f in findings}, set(SETTINGS_KEYS))
        self.run_fix(findings[0])
        self.assertEqual((self.home / ".claude/settings.json.bak").read_text(encoding="utf-8"), original)
        for finding in findings[1:]:
            self.run_fix(finding)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(self.check(), [])

    def test_a_fix_creates_missing_user_settings(self):
        self.agent()
        (finding,) = [f for f in self.check() if f["key"] == "bashOutputMaxChars"]
        self.run_fix(finding)
        self.assertEqual(json.loads((self.home / ".claude/settings.json").read_text())["bashOutputMaxChars"], 10000)

    def test_a_project_or_local_value_gets_a_note_and_no_command(self):
        # PLAN W6: the fixes write user settings only
        self.agent()
        for layer, name in (("project", "settings.json"), ("local", "settings.local.json")):
            with self.subTest(layer=layer):
                for path in (self.root / ".claude/settings.json", self.root / ".claude/settings.local.json"):
                    if path.exists():
                        path.unlink()
                self.layers(user=GOOD, **{layer: {"bashOutputMaxChars": 40000}})
                (finding,) = self.check()
                self.assertEqual(finding["source"], layer)
                self.assertIsNone(finding["fix"])
                self.assertIn(str(self.root / ".claude" / name), finding["note"])
                self.assertIn("bashOutputMaxChars", finding["note"])

    def test_a_second_fix_keeps_the_first_backup(self):
        self.agent()
        path = self.write(self.home / ".claude/settings.json", {"theme": "dark"})
        original = path.read_text(encoding="utf-8")
        findings = self.check()
        self.run_fix(findings[0])
        self.run_fix(findings[1])
        self.assertEqual((self.home / ".claude/settings.json.bak").read_text(encoding="utf-8"), original)

    def test_a_fix_reads_a_settings_file_with_a_bom(self):
        self.agent()
        path = self.home / ".claude/settings.json"
        path.write_bytes(b"\xef\xbb\xbf" + json.dumps(dict(GOOD, bashOutputMaxChars=40000)).encode("utf-8"))
        (finding,) = self.check()
        self.run_fix(finding)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8-sig"))["bashOutputMaxChars"], 10000)

    def test_a_value_from_a_settings_env_block_says_to_remove_that_entry(self):
        self.agent()
        self.layers(user=dict(GOOD, env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}))
        (finding,) = self.check()
        self.assertEqual(finding["source"], "env")
        self.assertIsNone(finding["fix"])
        self.assertIn("remove", finding["note"])
        self.assertIn("CLAUDE_CODE_AUTO_COMPACT_WINDOW", finding["note"])
        self.assertIn(str(self.home / ".claude/settings.json"), finding["note"])
        self.assertNotIn("export", finding["note"])

    def test_an_env_value_is_fixed_in_the_environment(self):
        self.agent()
        self.layers(user=GOOD)
        (finding,) = self.check({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "900000"})
        self.assertEqual(finding["source"], "env")
        self.assertIn("CLAUDE_CODE_AUTO_COMPACT_WINDOW", finding["fix"])

    def test_every_fix_program_runs_isolated(self):
        for finding in self.check():
            with self.subTest(key=finding["key"]):
                self.assertTrue(finding["fix"].startswith("python3 -I -c "), finding["fix"])

    def test_a_non_finite_compact_window_is_reported_invalid_never_as_json_infinity(self):
        self.agent()
        for text in ("inf", "nan", "-inf", "1e999"):
            with self.subTest(text=text):
                self.layers(user=GOOD)
                (finding,) = self.check({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": text})
                self.assertEqual(finding["key"], "autoCompactWindow")
                self.assertEqual(finding["source"], "env")
                self.assertTrue(str(finding["current"]).startswith("invalid"), finding["current"])
                json.dumps(finding, allow_nan=False)
        self.layers(user=dict(GOOD, autoCompactWindow=float("inf")))  # a settings file may hold Infinity too
        (finding,) = self.check()
        self.assertTrue(str(finding["current"]).startswith("invalid"), finding["current"])
        json.dumps(finding, allow_nan=False)

    def test_the_agent_fix_creates_the_file_and_never_overwrites(self):
        self.layers(user=GOOD)
        (finding,) = self.check()
        self.run_fix(finding)
        path = self.home / ".claude/agents/general-purpose.md"
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: general-purpose\n"), text)
        self.assertEqual(self.check(), [])
        path.write_text("mine", encoding="utf-8")
        self.run_fix(finding)
        self.assertEqual(path.read_text(encoding="utf-8"), "mine")

    def test_a_path_with_quotes_and_spaces_survives_the_shell(self):
        self.home = Path(self.temp.name) / "it's a home"
        (self.home / ".claude").mkdir(parents=True)
        self.agent()
        (finding,) = [f for f in self.check() if f["key"] == "subagentPromptCacheTtl"]
        self.run_fix(finding)
        data = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertEqual(data, {"subagentPromptCacheTtl": "5m"})


class SummaryTests(SettingsCase):
    def test_summary_line_names_the_keys_and_the_command(self):
        findings = self.check()
        line = settings_check.summary_line(findings, "/p/settings_check.py")
        self.assertTrue(line.startswith("Optimax settings check: 6 cost settings differ from recommended ("), line)
        self.assertIn("subagentPromptCacheTtl, autoCompactWindow", line)
        self.assertIn("run `python3 -I -B /p/settings_check.py` for the fixes", line)
        self.assertNotIn("\n", line)
        rooted = settings_check.summary_line(findings, "/p/settings_check.py", "'/my project'")
        self.assertIn("run `python3 -I -B /p/settings_check.py --root '/my project'` for the fixes", rooted)
        self.assertLess(len(line), 400)
        self.assertIsNone(settings_check.summary_line([], "/p/settings_check.py"))

    def test_one_finding_is_singular(self):
        self.agent()
        self.layers(user=dict(GOOD, bashOutputMaxChars=20000))
        line = settings_check.summary_line(self.check(), "x.py")
        self.assertIn("1 cost setting differs from recommended (bashOutputMaxChars)", line)


class MainTests(SettingsCase):
    def test_main_prints_findings_as_json_and_writes_nothing(self):
        self.layers(user=dict(GOOD, subagentPromptCacheTtl="1h"))
        env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE_", "OPTIMAX_"))}
        env["HOME"] = str(self.home)
        before = sorted(str(p) for p in Path(self.temp.name).rglob("*"))
        start = time.monotonic()
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root)], env=env,
                                capture_output=True, text=True, timeout=30)
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        data = json.loads(result.stdout)
        self.assertEqual([f["key"] for f in data["findings"]], ["subagentPromptCacheTtl", AGENT_KEY])
        self.assertIn("never runs", data["note"])
        self.assertEqual(sorted(str(p) for p in Path(self.temp.name).rglob("*")), before)
        self.assertEqual(list((SCRIPTS / "__pycache__").glob("settings_check*")) if (SCRIPTS / "__pycache__").exists() else [], [])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "os.mkfifo is unavailable")
    def test_a_settings_fifo_fails_open_without_blocking(self):
        self.agent()
        os.mkfifo(self.root / ".claude/settings.json")
        env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE_", "OPTIMAX_"))}
        env["HOME"] = str(self.home)
        try:
            result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root)], env=env,
                                    capture_output=True, text=True, timeout=5)
        except subprocess.TimeoutExpired:
            self.fail("settings check blocked on a FIFO with no writer")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["findings"], [])

    def test_main_never_prints_json_infinity(self):
        self.layers(user=GOOD)
        env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE_", "OPTIMAX_"))}
        env.update(HOME=str(self.home), CLAUDE_CODE_AUTO_COMPACT_WINDOW="inf")
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root)], env=env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertNotIn("Infinity", result.stdout)
        self.assertIn("autoCompactWindow", [f["key"] for f in json.loads(result.stdout)["findings"]])

    def test_main_fix_commands_are_shell_parsable(self):
        for finding in self.check():
            with self.subTest(key=finding["key"]):
                self.assertTrue(shlex.split(finding["fix"]))
        self.agent()
        self.layers(user=GOOD, local={"bashOutputMaxChars": 40000})
        for finding in self.check():
            self.assertTrue(finding["fix"] is None or shlex.split(finding["fix"]))


if __name__ == "__main__":
    unittest.main()
