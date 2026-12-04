"""Doc contracts for Optimax controller commands and dispatch-guard text.

These tests read documents only. They show what the docs say, not that a host follows it.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/optimax/SKILL.md"
REFERENCES = sorted((ROOT / "skills/optimax/references").glob("*.md"))
OWNED_DOCS = [
    SKILL, *REFERENCES, ROOT / "README.md", ROOT / "INSTALL.md",
    *sorted((ROOT / "site/content").rglob("*.md")),
]
# `python3`, optional flags, then a path ending in /scripts/<name>.py. Dev commands such as
# `python3 -m unittest` name no script path, so they are exempt.
SCRIPT_CALL = re.compile(r'python3((?:\s+-\w+)*)\s+"?[^\s"]*/scripts/[\w.-]+\.py\b')
CODEX_KEYS = (
    "optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0",
    "optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0",
)


def normal(text):
    return re.sub(r"\s+", " ", text).lower()


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class DocTestCase(unittest.TestCase):
    def assertDocHas(self, text, needle, label):
        # A short message: the default assertIn message would print the whole document.
        self.assertTrue(needle in text, f"{label} lacks {needle!r}")


class ControllerCommandTests(DocTestCase):
    def test_every_script_call_starts_with_isolated_no_bytecode_flags(self):
        checked = 0
        offenders = []
        for path in [SKILL, *REFERENCES]:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for call in SCRIPT_CALL.finditer(line):
                    checked += 1
                    if call.group(1) != " -I -B":
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertTrue(checked, "no script calls found; the pattern no longer matches the docs")
        self.assertEqual(offenders, [], "script calls must start with `python3 -I -B`:\n" + "\n".join(offenders))


PY_COMMAND = re.compile(r'python3((?:\s+-[A-Za-z]+)*)\s+(?P<target>-m\s|"?(?:[^\s"`]*/)?scripts/[\w.-]+\.py\b)')
OPTIMAX_SCRIPTS = sorted((ROOT / "skills/optimax/scripts").glob("*.py"))


class PythonInvocationTests(DocTestCase):
    def test_every_optimax_python3_command_in_docs_and_usage_strings_is_isolated_no_bytecode(self):
        checked, offenders = 0, []
        for path in [SKILL, *REFERENCES, *OPTIMAX_SCRIPTS]:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for call in PY_COMMAND.finditer(line):
                    checked += 1
                    flags = set(call.group(1).split())
                    # `python3 -m unittest` is the developer exception: it needs -B only, since -I hides the cwd
                    # that test discovery imports from. Script calls need both flags.
                    required = {"-B"} if call.group("target").startswith("-m") else {"-I", "-B"}
                    if not required <= flags:
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertTrue(checked, "no python3 commands found; the pattern no longer matches the docs")
        self.assertEqual(offenders, [], "documented python3 commands must include -B (and -I for scripts):\n"
                         + "\n".join(offenders))


class UsageStringTests(DocTestCase):
    def test_help_output_shows_isolated_no_bytecode_command(self):
        import subprocess
        import sys
        expected = {
            "ladder.py": "python3 -I -B scripts/ladder.py REQUEST.json",
            "native_dispatch.py": "python3 -I -B scripts/native_dispatch.py request.json",
            "work_breakdown.py": "python3 -I -B scripts/work_breakdown.py < request.json",
        }
        for name, usage in expected.items():
            with self.subTest(script=name):
                result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "skills/optimax/scripts" / name),
                                         "--help"], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0)
                self.assertIn(usage, result.stdout)


class DispatchGuardDocTests(DocTestCase):
    def test_skill_states_the_sendmessage_rework_rule(self):
        self.assertDocHas(
            normal(read("skills/optimax/SKILL.md")),
            "do not continue a finished helper with `sendmessage` for new or fix work; "
            "rework is a new prepared dispatch. `sendmessage` is for clarifying questions only.",
            "SKILL.md",
        )

    def test_codex_trust_keys_are_the_verified_ones_and_never_likely(self):
        for name in ("INSTALL.md", "skills/optimax/references/platforms.md",
                     "site/content/help/troubleshooting.md", "site/content/help/install.md"):
            for key in CODEX_KEYS:
                self.assertDocHas(read(name), key, name)
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            self.assertIsNone(
                re.search(r"likely.{0,200}pre_tool_use|pre_tool_use.{0,200}likely", text),
                f"{path.relative_to(ROOT)} still calls a trust key likely",
            )

    def test_codex_task_name_path_and_escapes_are_documented(self):
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md"):
            text = normal(read(name))
            for contract in ("task_name_marker", "ox_unscored_review", "ox_unscored_research"):
                self.assertDocHas(text, contract, name)
            # 0.7.6: Codex has no controller_error escape (`off` is the way out of a broken controller).
            self.assertNotIn("ox_unscored_controller_error", text, name)
        self.assertDocHas(normal(read("skills/optimax/references/platforms.md")), "encrypt", "platforms.md")

    def test_research_and_native_escapes_are_limited_to_read_only_agent_types(self):
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md"):
            text = normal(read(name))
            self.assertDocHas(text, "read-only agent types", name)
            for agent_type in ("explore", "plan", "claude-code-guide", "web-fetch"):
                self.assertDocHas(text, agent_type, name)

    def test_deny_message_is_documented(self):
        for name in ("skills/optimax/references/calculator.md", "site/content/help/troubleshooting.md"):
            self.assertDocHas(normal(read(name)), "optimax dispatch guard: expected policy stop, not a crash.", name)


class StyleTests(DocTestCase):
    def test_owned_docs_use_no_em_dash(self):
        em_dash = chr(0x2014)
        offenders = [str(path.relative_to(ROOT)) for path in OWNED_DOCS
                     if em_dash in path.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [], "owned docs must not contain an em dash")


if __name__ == "__main__":
    unittest.main()
