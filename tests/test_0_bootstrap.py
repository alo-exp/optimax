"""A plain `python3 -m unittest` run leaves no bytecode under skills/.

Editing a plugin folder untrusts Codex hooks (platforms.md), and the test modules import the skill scripts at load time.
This module sorts first in `unittest discover`, so it is imported before the others and sets the no-bytecode flags for the
whole run (see `_bootstrap.py`). The nested run below is a plain run without -B.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import _bootstrap  # sets sys.dont_write_bytecode and PYTHONDONTWRITEBYTECODE before any other test module loads

ROOT = Path(__file__).resolve().parents[1]
NESTED = "OPTIMAX_BOOTSTRAP_NESTED_RUN"


class BootstrapFlagTests(unittest.TestCase):
    def test_the_run_sets_the_no_bytecode_flags_for_itself_and_its_subprocesses(self):
        self.assertIs(sys.dont_write_bytecode, True)
        self.assertEqual(os.environ.get("PYTHONDONTWRITEBYTECODE"), "1")
        self.assertIsNotNone(_bootstrap)


class PlainRunBytecodeTests(unittest.TestCase):
    def test_a_plain_run_writes_no_bytecode_under_skills(self):
        if os.environ.get(NESTED):
            self.skipTest("this is the nested run")
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        env[NESTED] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            shutil.copytree(ROOT / "skills", copy / "skills", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "tests", copy / "tests", ignore=shutil.ignore_patterns("__pycache__"))
            # Plain interpreter, no -B: the bootstrap, not the command line, must keep the skills folder clean.
            result = subprocess.run([sys.executable, "-m", "unittest", "test_0_bootstrap", "test_identity"],
                                    cwd=copy / "tests", env=env, capture_output=True, text=True, timeout=900)
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
            leftovers = sorted(str(path.relative_to(copy)) for path in (copy / "skills").rglob("__pycache__"))
            self.assertEqual(leftovers, [], "a plain run wrote bytecode under skills/")


if __name__ == "__main__":
    unittest.main()
