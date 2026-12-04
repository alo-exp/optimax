"""Live install check for the context-stack installer. Skipped unless OPTIMAX_LIVE_INSTALL=1.

Downloads the pinned graphify (PyPI via uv/pipx) and agentmemory (npm) packages into a temporary stack
home and runs the installed binaries through <stack_home>/bin. Never touches the real ~/.optimax.
leanctx is skipped on purpose (GitHub release downloads or a long cargo build).
"""
import os
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_ensure as se


@unittest.skipUnless(os.environ.get("OPTIMAX_LIVE_INSTALL") == "1", "set OPTIMAX_LIVE_INSTALL=1 to download packages")
class LiveInstallTests(unittest.TestCase):
    def test_graphify_and_agentmemory_install_and_run_from_stack_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            stack_home = Path(tmp) / "stack"
            home = Path(tmp) / "home"
            home.mkdir()
            # Shim PATH exposing only the installers, so a graphify/agentmemory already on the machine's
            # PATH cannot make the installer think there is nothing to do.
            shim = Path(tmp) / "shim"
            shim.mkdir()
            for program in ("uv", "pipx", "npm", "node", "npx"):
                found = shutil.which(program)
                if found:
                    os.symlink(found, str(shim / program))
            path = os.pathsep.join([str(shim), "/usr/bin", "/bin"])
            env = dict(os.environ)
            env.update(OPTIMAX_STACK_HOME=str(stack_home), OPTIMAX_STACK_AUTO_INSTALL="1", HOME=str(home),
                       PATH=path)
            env.pop("OPTIMAX_AUTOACTIVATE", None)
            result = se.ensure("graphify,agentmemory", env=env, home=home)
            self.assertTrue(result["ok"], result)
            self.assertEqual(sorted(result["installed"]), ["agentmemory", "graphify"], result)
            for name in ("graphify", "agentmemory"):
                link = stack_home / "bin" / name
                self.assertTrue(link.is_symlink(), name)
                proc = subprocess.run([str(link), "--help"], capture_output=True, text=True, timeout=120,
                                      env={"PATH": path, "HOME": str(home)})
                self.assertEqual(proc.returncode, 0, "%s: %s" % (name, proc.stderr[-500:]))


if __name__ == "__main__":
    unittest.main()
