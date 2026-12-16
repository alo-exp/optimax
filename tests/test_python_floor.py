"""The kernel scripts run on Python 3.9 (the floor), whatever interpreter runs this suite.

Three layers: every shipped script parses with feature_version=(3, 9); an AST deny-list rejects the
library calls and syntax that only exist from 3.10 (they parse fine, then fail at run time, like
Path.stat(follow_symlinks=False) did in 0.7.5); and a subprocess smoke runs the real commands under an
actual 3.9 interpreter when the machine has one. Release checklist:
    /usr/bin/python3 -B -m unittest discover -s tests
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "optimax" / "scripts"
FLOOR = (3, 9)

# Attributes and names introduced after 3.9 (module-level function, class or method names).
LATE_ATTRIBUTES = {
    "bit_count": "int.bit_count is 3.10",
    "hardlink_to": "Path.hardlink_to is 3.10",
    "pairwise": "itertools.pairwise is 3.10",
    "set_int_max_str_digits": "sys.set_int_max_str_digits is 3.11",
    "cbrt": "math.cbrt is 3.11",
    "exp2": "math.exp2 is 3.11",
    "StrEnum": "enum.StrEnum is 3.11",
    "UTC": "datetime.UTC is 3.11",
    "TaskGroup": "asyncio.TaskGroup is 3.11",
    "Self": "typing.Self is 3.11",
    "TypeAlias": "typing.TypeAlias is 3.10",
    "ParamSpec": "typing.ParamSpec is 3.10",
    "TypeGuard": "typing.TypeGuard is 3.10",
    "assert_never": "typing.assert_never is 3.11",
    "LiteralString": "typing.LiteralString is 3.11",
    "NotRequired": "typing.NotRequired is 3.11",
    "aclosing": "contextlib.aclosing is 3.10",
    "get_overloads": "typing.get_overloads is 3.11",
}
LATE_NAMES = {"aiter": "3.10", "anext": "3.10", "ExceptionGroup": "3.11", "BaseExceptionGroup": "3.11",
              "EncodingWarning": "3.10"}
LATE_MODULES = {"tomllib": "3.11"}
# Receivers whose follow_symlinks= keyword is old (os functions since 3.3).
OLD_FOLLOW_SYMLINKS_RECEIVERS = {"os", "shutil"}
LATE_KEYWORDS = {("dataclass", "slots"), ("dataclass", "kw_only"), ("zip", "strict"),
                 ("bisect_left", "key"), ("bisect_right", "key"), ("bisect", "key")}


def shipped_scripts():
    return sorted(path for path in (ROOT / "skills").rglob("*.py") if "__pycache__" not in path.parts)


def _is_union(node):
    return isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)


def violations(source, name="<source>"):
    """(line, message) for every construct in `source` that needs a Python newer than 3.9."""
    tree = ast.parse(source, name, feature_version=FLOOR)
    found = []
    future_annotations = any(isinstance(node, ast.ImportFrom) and node.module == "__future__"
                             and any(alias.name == "annotations" for alias in node.names)
                             for node in ast.walk(tree))
    annotations = []
    guarded = set()  # imports wrapped in try/except ImportError are optional features, not requirements
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
                isinstance(handler.type, ast.Name) and handler.type.id in ("ImportError", "ModuleNotFoundError")
                for handler in node.handlers):
            guarded.update(id(inner) for statement in node.body for inner in ast.walk(statement))
    for node in ast.walk(tree):
        if hasattr(ast, "Match") and isinstance(node, ast.Match):
            found.append((node.lineno, "match statement is 3.10"))
        if hasattr(ast, "TryStar") and isinstance(node, ast.TryStar):
            found.append((node.lineno, "except* is 3.11"))
        if isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations.extend(argument.annotation for argument in
                               node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                               + [item for item in (node.args.vararg, node.args.kwarg) if item]
                               if argument.annotation is not None)
            if node.returns is not None:
                annotations.append(node.returns)
        if isinstance(node, ast.Attribute) and node.attr in LATE_ATTRIBUTES:
            found.append((node.lineno, LATE_ATTRIBUTES[node.attr]))
        if isinstance(node, ast.Name) and node.id in LATE_NAMES:
            found.append((node.lineno, "%s is %s" % (node.id, LATE_NAMES[node.id])))
        if isinstance(node, (ast.Import, ast.ImportFrom)) and id(node) in guarded:
            continue
        if isinstance(node, ast.Import):
            found.extend((node.lineno, "%s is %s" % (alias.name, LATE_MODULES[alias.name]))
                         for alias in node.names if alias.name in LATE_MODULES)
        if isinstance(node, ast.ImportFrom):
            if node.module in LATE_MODULES:
                found.append((node.lineno, "%s is %s" % (node.module, LATE_MODULES[node.module])))
            found.extend((node.lineno, LATE_ATTRIBUTES[alias.name]) for alias in node.names
                         if alias.name in LATE_ATTRIBUTES)
        if isinstance(node, ast.Call):
            function = node.func
            callee = function.id if isinstance(function, ast.Name) else (
                function.attr if isinstance(function, ast.Attribute) else None)
            for keyword in node.keywords:
                if (callee, keyword.arg) in LATE_KEYWORDS:
                    found.append((node.lineno, "%s(%s=) is 3.10" % (callee, keyword.arg)))
                if keyword.arg == "follow_symlinks":
                    receiver = function.value if isinstance(function, ast.Attribute) else None
                    if not (isinstance(receiver, ast.Name) and receiver.id in OLD_FOLLOW_SYMLINKS_RECEIVERS):
                        found.append((node.lineno, "%s(follow_symlinks=) on a non-os receiver is 3.10+ "
                                      "(Path.stat/exists/chmod...); use os.lstat or os.stat" % (callee,)))
            if callee in ("isinstance", "issubclass") and len(node.args) == 2 and any(
                    _is_union(part) for part in ast.walk(node.args[1])):
                found.append((node.lineno, "a X | Y union as a runtime isinstance argument is 3.10"))
    if not future_annotations:
        for annotation in annotations:
            for part in ast.walk(annotation):
                if _is_union(part):
                    found.append((part.lineno, "X | Y in an evaluated annotation is 3.10 (TypeError at def time)"))
    return sorted(set(found))


def find_python39():
    """A real 3.9 interpreter on this machine, or None."""
    for candidate in ("/usr/bin/python3", shutil.which("python3.9"), shutil.which("python3")):
        if not candidate:
            continue
        try:
            done = subprocess.run([candidate, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                                  capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0 and done.stdout.strip() == "%d.%d" % FLOOR:
            return candidate
    return None


class FloorSyntaxTests(unittest.TestCase):
    def test_there_are_scripts_to_check(self):
        names = {path.name for path in shipped_scripts()}
        self.assertTrue({"performance.py", "activation.py", "dispatch_guard.py", "ladder.py"} <= names, names)

    def test_every_shipped_script_parses_as_python_39(self):
        for path in shipped_scripts():
            with self.subTest(script=str(path.relative_to(ROOT))):
                ast.parse(path.read_text(encoding="utf-8"), str(path), feature_version=FLOOR)

    def test_no_shipped_script_uses_a_post_39_library_feature(self):
        for path in shipped_scripts():
            with self.subTest(script=str(path.relative_to(ROOT))):
                self.assertEqual(violations(path.read_text(encoding="utf-8"), str(path)), [])

    def test_python39_smoke_env_names_a_windows_home(self):
        # Windows Path.home() (performance._locked_windows) reads USERPROFILE, never HOME, and
        # a scrubbed env needs SYSTEMROOT for 3.9 child startup; the smoke env must name both.
        case = Python39SmokeTests("test_the_controller_commands_run_under_python_39")
        try:
            with patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}):
                case.setUp()
            self.assertEqual(case.env["USERPROFILE"], str(case.home))
            self.assertEqual(case.env["SYSTEMROOT"], "C:\\Windows")
        finally:
            case.doCleanups()


class DenyListSelfTests(unittest.TestCase):
    """The checker itself: it must flag what broke 0.7.5 on 3.9 and leave valid 3.9 code alone."""

    def test_it_flags_the_0_7_5_pathlib_calls(self):
        legacy = (ROOT / "tests/fixtures/controller/v075/performance.py").read_text(encoding="utf-8")
        flagged = violations(legacy)
        self.assertEqual(len(flagged), 2, flagged)
        self.assertTrue(all("follow_symlinks" in message for _, message in flagged), flagged)

    def test_it_flags_each_denied_construct(self):
        cases = {
            "from pathlib import Path\nPath('x').stat(follow_symlinks=False)\n": "follow_symlinks",
            "self.root.stat(follow_symlinks=False)\n": "follow_symlinks",
            "list(zip(a, b, strict=True))\n": "zip(strict=)",
            "def f(x: int | None): pass\n": "annotation",
            "x: str | None = None\n": "annotation",
            "isinstance(x, int | str)\n": "union",
            "import itertools\nitertools.pairwise(x)\n": "pairwise",
            "from itertools import pairwise\n": "pairwise",
            "import tomllib\n": "tomllib",
            "try:\n    pass\nexcept ValueError:\n    import tomllib\n": "tomllib",
            "(5).bit_count()\n": "bit_count",
            "from dataclasses import dataclass\n@dataclass(slots=True)\nclass A: pass\n": "slots",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                messages = " ".join(message for _, message in violations(source))
                self.assertIn(expected, messages)

    def test_it_accepts_valid_39_code(self):
        source = (
            "from __future__ import annotations\nimport os\nfrom pathlib import Path\n"
            "os.stat('x', follow_symlinks=False)\nos.lstat('x')\n"
            "os.link('a', 'b', follow_symlinks=False)\n"
            "def f(x: 'int | None', y=None): return {**{}} | {}\n"
            "isinstance(1, (int, str))\nPath('x').stat()\n")
        self.assertEqual(violations(source), [])
        self.assertEqual(violations("from __future__ import annotations\ndef f(x: int | None): pass\n"), [])
        self.assertEqual(len(violations("def f(x: int | None): pass\n")), 1)
        self.assertEqual(violations("try:\n    import tomllib\nexcept ImportError:\n    tomllib = None\n"), [])

    def test_the_parse_check_itself_rejects_match_statements(self):
        with self.assertRaises(SyntaxError):
            ast.parse("match x:\n    case 1:\n        pass\n", feature_version=FLOOR)


@unittest.skipUnless(find_python39(), "no Python 3.9 interpreter found (looked for /usr/bin/python3 and python3.9)")
class Python39SmokeTests(unittest.TestCase):
    """Run the real commands under a genuine 3.9 interpreter."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.root = self.base / "proj"
        self.home.mkdir()
        self.root.mkdir()
        self.python = find_python39()
        self.env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    # Windows Path.home() (performance._locked_windows) reads USERPROFILE, never HOME.
                    "USERPROFILE": str(self.home), "LANG": "C.UTF-8"}
        if "SYSTEMROOT" in os.environ:
            # A scrubbed child env needs SYSTEMROOT for Windows 3.9 startup.
            self.env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

    def run39(self, script, *arguments, stdin=None):
        return subprocess.run([self.python, "-I", "-B", str(SCRIPTS / script), *arguments], input=stdin,
                              capture_output=True, text=True, env=self.env, timeout=120)

    def controller(self, *arguments, request=None):
        command = ["--root", str(self.root), "--user", "smoke", "--session", "s1", *arguments]
        if request is not None:
            path = self.base / ("request-%d.json" % len(list(self.base.glob("request-*.json"))))
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        done = self.run39("performance.py", *command)
        self.assertEqual(done.returncode, 0, "%s failed under 3.9:\n%s" % (arguments, done.stderr))
        self.assertNotIn("Traceback", done.stderr)
        return json.loads(done.stdout)

    def test_the_controller_commands_run_under_python_39(self):
        self.assertEqual(self.controller("on")["session_state"], "on")
        run = self.controller("prepare", request=dict(
            platform="codex", role="executor", tier="low", models={"terra": "terra-v1", "sol": "sol-v1"},
            available_steps=list(range(6))))
        assessed = self.controller("assess", request=dict(
            run_id=run["run_id"], score=4, effective_model_id=run["model_id"], effective_effort=run["effort"],
            execution_id="e1", verified=True))
        self.assertTrue(assessed["eligible"])
        self.assertEqual(self.controller("status")["tracks"][0]["eligible_count"], 1)
        self.assertTrue(self.controller("doctor")["healthy"])
        self.assertEqual(self.controller("off")["session_state"], "off")

    def test_the_automatic_user_id_runs_under_python_39(self):
        gh = self.base / "gh"
        gh.mkdir()
        (gh / "hosts.yml").write_text("github.com:\n    users:\n        floor:\n    user: floor\n", encoding="utf-8")
        self.env.update(GH_CONFIG_DIR=str(gh), GIT_CONFIG_GLOBAL=os.devnull)
        done = self.run39("performance.py", "--root", str(self.root), "--session", "s1", "on")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["user"], result["user_source"]), ("floor", "gh"))
        self.assertTrue((self.root / "model-perf" / "floor-model-perf.csv").is_file())
        found = self.run39("activation.py", "user", "--root", str(self.root))
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(json.loads(found.stdout)["source"], "pin")
        hook = self.run39("activation.py", "hook", stdin=json.dumps(
            {"session_id": "s2", "cwd": str(self.root), "hook_event_name": "SessionStart", "source": "resume"}))
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertIn("Optimax user id: floor (from this project's saved id)", hook.stdout)

    def test_the_guard_and_the_hook_run_under_python_39(self):
        self.controller("on")
        payload = json.dumps({"session_id": "s1", "cwd": str(self.root), "hook_event_name": "PreToolUse",
                              "tool_name": "Agent", "tool_input": {
                                  "description": "x", "prompt": "do it", "subagent_type": "general-purpose"}})
        guard = self.run39("dispatch_guard.py", stdin=payload)
        self.assertEqual(guard.returncode, 0, guard.stderr)
        self.assertNotIn("Traceback", guard.stderr)
        self.assertTrue(guard.stdout.strip(), "an on session without a marker is denied")
        self.assertIn("deny", guard.stdout)
        hook = self.run39("activation.py", "hook", stdin=json.dumps(
            {"session_id": "s1", "cwd": str(self.root), "hook_event_name": "SessionStart", "source": "startup"}))
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertNotIn("Traceback", hook.stderr)


if __name__ == "__main__":
    unittest.main()
