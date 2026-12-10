"""Entry scripts never write bytecode into the plugin directory.

Editing a plugin directory untrusts Codex hooks, and an agent shell runs `python3 script.py` without `-B`. Every script
with a `__main__` therefore sets `sys.dont_write_bytecode = True` before importing a sibling module.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIRS = (ROOT / "skills/optimax/scripts", ROOT / "skills/context-stack/scripts",
               ROOT / "skills/impact-brief/scripts")
MAIN_GUARD = re.compile(r'^if __name__ == "__main__":', re.M)
FLAG = re.compile(r"^sys\.dont_write_bytecode = True\b", re.M)
# A sibling import: `from .x import`, `from x import`, `import x` where x is a module in the same directory.
SCRIPT_NAMES = {path.stem for directory in SCRIPT_DIRS for path in directory.glob("*.py")}


def entry_scripts():
    return sorted(path for directory in SCRIPT_DIRS for path in directory.glob("*.py")
                  if MAIN_GUARD.search(path.read_text(encoding="utf-8")))


def clean_env():
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    return env


def first_sibling_import_offset(source):
    names = "|".join(sorted(SCRIPT_NAMES - {"__init__"}))
    pattern = re.compile(r"^\s*(?:from\s+\.\s*(?:%s)?\s+import|from\s+(?:%s)\s+import|import\s+(?:%s)\b|from\s+\.\s+import)"
                         % (names, names, names), re.M)
    match = pattern.search(source)
    return match.start() if match else None


class EntryScriptBytecodeTests(unittest.TestCase):
    def test_every_entry_script_is_found(self):
        names = {path.name for path in entry_scripts()}
        for expected in ("performance.py", "dispatch_guard.py", "activation.py", "receipt.py", "stack.py", "impact_brief.py"):
            self.assertIn(expected, names)

    def test_flag_is_set_before_any_sibling_import(self):
        for script in entry_scripts():
            with self.subTest(script=script.name):
                source = script.read_text(encoding="utf-8")
                flag = FLAG.search(source)
                self.assertIsNotNone(flag, "%s does not set sys.dont_write_bytecode = True" % script.name)
                sibling = first_sibling_import_offset(source)
                if sibling is not None:
                    self.assertLess(flag.start(), sibling, "%s sets the flag after a sibling import" % script.name)

    def test_running_without_dash_B_writes_no_pycache(self):
        for script in entry_scripts():
            with self.subTest(script=script.name), tempfile.TemporaryDirectory() as temp:
                copy = Path(temp) / "plugin" / script.parent.name
                shutil.copytree(script.parent, copy, ignore=shutil.ignore_patterns("__pycache__"))
                command = [sys.executable, str(copy / script.name)]
                stdin = ""
                if script.name == "dispatch_guard.py":
                    # the guard reads a hook payload on stdin; this one reaches its lazy `import activation`
                    stdin = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                                        "session_id": "no-bytecode", "cwd": temp, "tool_input": {}})
                else:
                    command.append("--help")
                result = subprocess.run(command, input=stdin, text=True, capture_output=True, cwd=temp,
                                        env=clean_env(), timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                leftovers = sorted(str(path.relative_to(temp)) for path in Path(temp).rglob("__pycache__"))
                self.assertEqual(leftovers, [], "%s wrote bytecode" % script.name)


if __name__ == "__main__":
    unittest.main()
