"""Qualification for the context-stack pin table: the only versions Optimax may auto-install."""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_pins as sp


class PinsTests(unittest.TestCase):
    def test_allowlist_is_exactly_three_tools(self):
        self.assertEqual(sp.ALLOWED_TOOLS, ("graphify", "agentmemory", "leanctx"))
        self.assertEqual(set(sp.PINS), set(sp.ALLOWED_TOOLS))

    def test_shipped_pins_match_the_reviewed_versions(self):
        self.assertEqual(sp.PINS["graphify"]["version"], "0.9.126")
        self.assertEqual(
            [(c["channel"], c["argv"]) for c in sp.PINS["graphify"]["channels"]],
            [("uv", ["uv", "tool", "install", "graphifyy==0.9.126"]),
             ("pipx", ["pipx", "install", "graphifyy==0.9.126"])],
        )
        self.assertEqual(sp.PINS["agentmemory"]["version"], "0.9.34")
        self.assertEqual(
            [(c["channel"], c["argv"]) for c in sp.PINS["agentmemory"]["channels"]],
            [("npm", ["npm", "install", "--prefix", "{prefix}", "@agentmemory/agentmemory@0.9.34"])],
        )
        self.assertEqual(sp.PINS["leanctx"]["version"], "3.12.12")
        self.assertEqual(
            [(c["channel"], c["argv"]) for c in sp.PINS["leanctx"]["channels"]],
            [("npm-bin", ["npm", "install", "--prefix", "{prefix}", "lean-ctx-bin@3.12.12"]),
             ("cargo", ["cargo", "install", "--locked", "--root", "{prefix}", "lean-ctx",
                        "--version", "3.12.12"])],
        )

    def test_verify_and_binaries_per_tool(self):
        self.assertEqual(sp.PINS["graphify"]["verify"], ["graphify", "--help"])
        self.assertEqual(sp.PINS["agentmemory"]["verify"], ["agentmemory", "--help"])
        self.assertEqual(sp.PINS["leanctx"]["verify"], ["lean-ctx", "--version"])
        self.assertEqual(tuple(sp.PINS["graphify"]["binaries"]), ("graphify", "graphify-mcp"))
        self.assertEqual(tuple(sp.PINS["agentmemory"]["binaries"]), ("agentmemory",))
        self.assertEqual(tuple(sp.PINS["leanctx"]["binaries"]), ("lean-ctx",))

    def test_no_latest_anywhere_in_the_table(self):
        self.assertNotIn("latest", json.dumps(sp.PINS).lower())
        self.assertNotIn("latest", json.dumps(sp.ALLOWED_TOOLS).lower())

    def test_pins_hash_is_sha256_of_canonical_json_and_stable(self):
        expected = hashlib.sha256(
            json.dumps(sp.PINS, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.assertEqual(sp.pins_hash(), expected)
        self.assertEqual(sp.pins_hash(), sp.pins_hash())

    def test_pins_hash_golden_digest(self):
        # Pinned literal: a change to the table or to the canonical JSON form must update this on purpose,
        # because recorded consent binds to it.
        self.assertEqual(sp.pins_hash(), "e2401e45585ba5b4832b8bc3a5bda9beb56fb7dc776ee8e3b7205a57a3a158e8")

    def test_pins_hash_changes_when_a_version_changes(self):
        before = sp.pins_hash()
        changed = copy.deepcopy(sp.PINS)
        changed["agentmemory"]["version"] = "0.9.35"
        with mock.patch.object(sp, "PINS", changed):
            after = sp.pins_hash()
        self.assertNotEqual(before, after)

    def test_channel_argv_substitutes_prefix_and_returns_a_fresh_list(self):
        argv = sp.channel_argv("agentmemory", "npm", "/opt/optimax/prefix")
        self.assertEqual(argv, ["npm", "install", "--prefix", "/opt/optimax/prefix",
                                "@agentmemory/agentmemory@0.9.34"])
        argv.append("tampered")
        self.assertNotIn("tampered", sp.channel_argv("agentmemory", "npm", "/opt/optimax/prefix"))
        self.assertNotIn("{prefix}", " ".join(sp.channel_argv("leanctx", "cargo", "/a/b")))

    def test_channel_argv_rejects_relative_or_empty_prefix(self):
        for prefix in ("relative/dir", "", "./x", "~/x"):
            with self.subTest(prefix=prefix):
                with self.assertRaises(ValueError):
                    sp.channel_argv("agentmemory", "npm", prefix)

    def test_channel_argv_rejects_unknown_tool_or_channel(self):
        with self.assertRaises(ValueError):
            sp.channel_argv("curlbox", "npm", "/x")
        with self.assertRaises(ValueError):
            sp.channel_argv("graphify", "npm", "/x")

    def test_validate_accepts_the_shipped_table(self):
        sp.validate()

    def test_validate_rejects_a_tampered_table(self):
        def tamper(mutate):
            table = copy.deepcopy(sp.PINS)
            mutate(table)
            return table

        cases = {
            "latest tag": lambda t: t["agentmemory"]["channels"][0]["argv"].__setitem__(
                -1, "@agentmemory/agentmemory@latest"),
            "shell program": lambda t: t["graphify"]["channels"][0].update(
                {"argv": ["bash", "-c", "uv tool install graphifyy==0.9.126"], "program": "bash"}),
            "unknown tool": lambda t: t.update({"evil": copy.deepcopy(t["graphify"])}),
            "range version": lambda t: t["leanctx"].update({"version": "^3.12.0"}),
            "version with trailing newline": lambda t: t["leanctx"].update({"version": "3.12.12\n"}),
            "channel argv without the pinned version": lambda t: t["leanctx"]["channels"][0]["argv"].__setitem__(
                -1, "lean-ctx-bin@3.12.13"),
            "channel argv with a longer version": lambda t: t["graphify"]["channels"][0]["argv"].__setitem__(
                -1, "graphifyy==0.9.1260"),
            "unpinned package": lambda t: t["agentmemory"]["channels"][0]["argv"].__setitem__(
                -1, "@agentmemory/agentmemory"),
            "channel program outside allowlist": lambda t: t["graphify"]["channels"][0].update(
                {"argv": ["python3", "-m", "pip", "install", "graphifyy==0.9.126"], "program": "python3"}),
            "dash program": lambda t: t["graphify"]["channels"][0].update(
                {"argv": ["dash", "graphifyy==0.9.126"], "program": "dash"}),
            "program differs from argv[0]": lambda t: t["graphify"]["channels"][0].update({"program": "npm"}),
            "verify runs another program": lambda t: t["graphify"].update({"verify": ["python3", "--help"]}),
            "verify runs another tool's binary": lambda t: t["graphify"].update({"verify": ["lean-ctx", "--help"]}),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                with mock.patch.object(sp, "PINS", tamper(mutate)):
                    with self.assertRaises(ValueError):
                        sp.validate()

    def test_import_has_no_side_effects(self):
        probe = (
            "import sys\n"
            "def hook(event, args):\n"
            "    if event in ('socket.connect', 'subprocess.Popen', 'os.system', 'os.posix_spawn'):\n"
            "        raise SystemExit('forbidden:' + event)\n"
            "sys.addaudithook(hook)\n"
            f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
            "import stack_pins\n"
            "print('imported')\n"
        )
        done = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("imported", done.stdout)


if __name__ == "__main__":
    unittest.main()
