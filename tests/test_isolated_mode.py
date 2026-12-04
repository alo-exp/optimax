"""Optimax helper scripts must run under -I, -P, and PYTHONSAFEPATH=1 from any working directory.

Regression tests for GitHub issue #3: sibling-import fallbacks relied on sys.path[0],
which isolated and safe-path modes do not provide, and two CLIs treated --help as a path.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "optimax" / "scripts"
# Scripts with a command-line interface must print usage for --help.
CLI_SCRIPTS = ("performance.py", "work_breakdown.py", "native_dispatch.py", "ladder.py", "instruction_audit.py")
# session_policy.py and identity.py have no command-line interface; they must still load and exit cleanly.
IMPORT_ONLY_SCRIPTS = ("session_policy.py", "identity.py")
# PYTHONPATH still applies under -P, so an inherited value naming the scripts directory would hide the bug.
BASE_ENV = {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "PYTHONSAFEPATH")}
SAFE_PATH_ENV = dict(BASE_ENV, PYTHONSAFEPATH="1")


def run_python(arguments, cwd, env=BASE_ENV):
    # -B keeps child interpreters from writing bytecode into the repository.
    return subprocess.run([sys.executable, "-B", *arguments], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=120)


class IsolatedModeTests(unittest.TestCase):
    def setUp(self):
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        # Neither the scripts directory nor the repository root is the working directory.
        self.workdir = workdir.name

    def assert_help_exits_cleanly(self, mode, flags, env=BASE_ENV):
        for name in CLI_SCRIPTS:
            with self.subTest(script=name, mode=mode):
                completed = run_python([*flags, str(SCRIPTS / name), "--help"], self.workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("usage", completed.stdout.lower(), completed.stdout + completed.stderr)
        for name in IMPORT_ONLY_SCRIPTS:
            with self.subTest(script=name, mode=mode):
                completed = run_python([*flags, str(SCRIPTS / name), "--help"], self.workdir, env)
                self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_help_under_isolated_mode(self):
        self.assert_help_exits_cleanly("-I", ["-I"])

    @unittest.skipUnless(sys.version_info >= (3, 11), "-P and PYTHONSAFEPATH need Python 3.11+")
    def test_help_under_safe_path_mode(self):
        self.assert_help_exits_cleanly("-P", ["-P"])

    @unittest.skipUnless(sys.version_info >= (3, 11), "-P and PYTHONSAFEPATH need Python 3.11+")
    def test_help_under_pythonsafepath_environment(self):
        self.assert_help_exits_cleanly("PYTHONSAFEPATH=1", [], SAFE_PATH_ENV)

    def test_performance_status_under_isolated_mode(self):
        with tempfile.TemporaryDirectory() as project:
            completed = run_python(["-I", str(SCRIPTS / "performance.py"), "--root", project,
                                    "--user", "tester", "--session", "s1", "status"], self.workdir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["session"], "s1")
        self.assertEqual(payload["user_id"], "tester")
        self.assertIs(payload["enabled"], False)

    def test_package_imports_still_resolve_siblings_through_the_package(self):
        # Mirrors the existing tests' style: skills.optimax.scripts is imported from the repository root.
        code = textwrap.dedent("""
            import importlib
            import sys
            for name in ("performance", "work_breakdown"):
                importlib.import_module("skills.optimax.scripts." + name)
            leaked = [name for name in ("ladder", "session_policy", "instruction_audit") if name in sys.modules]
            assert not leaked, "bare sibling imports used for package import: " + ", ".join(leaked)
            print("ok")
        """)
        completed = run_python(["-c", code], str(ROOT))
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
