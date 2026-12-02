"""Qualification for the five-tool manifest runtime (stack_runtime)."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_runtime as rt

SB_LIB = Path("/home/claude/alo-exp/silver-bullet/scripts/lib")
try:
    sys.path.insert(0, str(SB_LIB))
    import five_tool_runtime as sb_rt
except Exception:  # SB checkout absent: golden tests skip
    sb_rt = None
finally:
    if str(SB_LIB) in sys.path:
        sys.path.remove(str(SB_LIB))

EXECUTABLES = {"graphify": "graphify-mcp", "agentmemory": "agentmemory", "context_mode": "context-mode",
               "leanctx": "lean-ctx", "rtk": "rtk"}


class Sandbox:
    """A temp HOME plus a bin dir of fake executables; never touches the real HOME."""

    def __init__(self, tools=EXECUTABLES.keys()):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in tools:
            self.fake(EXECUTABLES[tool])
        self.env = {"PATH": str(self.bin), "HOME": str(self.home)}

    def fake(self, name, directory=None):
        directory = Path(directory or self.bin)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
        return path

    def close(self):
        self._tmp.cleanup()


class SandboxCase(unittest.TestCase):
    tools = EXECUTABLES.keys()

    def setUp(self):
        self.sb = Sandbox(self.tools)
        self.addCleanup(self.sb.close)
        self.home = self.sb.home
        self.env = dict(self.sb.env)


class ManifestPathTests(SandboxCase):
    def test_explicit_home_override_wins(self):
        env = dict(self.env, FIVE_TOOL_STACK_HOME=str(self.sb.root / "custom"),
                   XDG_STATE_HOME=str(self.sb.root / "xs"))
        self.assertEqual(rt.manifest_path(env, self.home), self.sb.root / "custom" / "manifest.json")

    def test_xdg_state_then_xdg_data_then_default(self):
        env = dict(self.env, XDG_STATE_HOME=str(self.sb.root / "xs"), XDG_DATA_HOME=str(self.sb.root / "xd"))
        self.assertEqual(rt.manifest_path(env, self.home), self.sb.root / "xs/five-tool-stack/manifest.json")
        del env["XDG_STATE_HOME"]
        self.assertEqual(rt.manifest_path(env, self.home), self.sb.root / "xd/five-tool-stack/manifest.json")
        del env["XDG_DATA_HOME"]
        self.assertEqual(rt.manifest_path(env, self.home),
                         self.home / ".local/state/five-tool-stack/manifest.json")

    def test_windows_uses_localappdata_then_appdata(self):
        env = {"LOCALAPPDATA": "C:/L", "APPDATA": "C:/R"}
        self.assertEqual(rt.manifest_path(env, self.home, platform_name="win32"),
                         Path("C:/L/five-tool-stack/manifest.json"))
        self.assertEqual(rt.manifest_path({"APPDATA": "C:/R"}, self.home, platform_name="win32"),
                         Path("C:/R/five-tool-stack/manifest.json"))


class PlanManifestTests(SandboxCase):
    def put_raw(self, payload):
        """Simulate a manifest written by another tool (bypassing write_manifest's validation)."""
        path = rt.manifest_path(self.env, self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n")

    def test_fresh_plan_resolves_every_tool_to_an_absolute_path(self):
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["schema"], "five-tool-stack/v1")
        self.assertEqual(payload["scope"], "user-global")
        self.assertEqual(payload["profile"], "five_tool_routed")
        for tool, exe in EXECUTABLES.items():
            self.assertEqual(payload["tools"][tool]["command"], str(self.sb.bin / exe))
        self.assertEqual(payload["tools"]["agentmemory"]["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        self.assertEqual(payload["tools"]["graphify"]["args"], ["--transport", "stdio"])
        self.assertEqual(payload["tools"]["rtk"]["transport"], "shell-rewrite")
        self.assertNotIn("_result", payload)

    def test_plan_never_writes(self):
        rt.plan_manifest(self.env, self.home)
        self.assertFalse(rt.manifest_path(self.env, self.home).exists())

    def test_existing_resolvable_command_wins_over_path_default(self):
        other = self.sb.fake("rtk", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["rtk"]["command"] = str(other)
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["rtk"]["command"], str(other))
        self.assertFalse(changed)

    def test_reselect_replaces_existing_command(self):
        other = self.sb.fake("rtk", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["rtk"]["command"] = str(other)
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home, reselect=True)
        self.assertEqual(again["tools"]["rtk"]["command"], str(self.sb.bin / "rtk"))
        self.assertTrue(changed)

    def test_unresolvable_existing_command_is_replaced(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(self.sb.root / "gone" / "lean-ctx")
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))
        self.assertTrue(changed)

    def test_host_scoped_existing_command_is_replaced(self):
        scoped = self.sb.fake("context-mode", self.home / ".claude" / "plugins" / "bin")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["context_mode"]["command"] = str(scoped)
        self.put_raw(payload)
        again, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["context_mode"]["command"], str(self.sb.bin / "context-mode"))

    def test_env_override_used_when_nothing_recorded(self):
        alt = self.sb.fake("lean-ctx", self.sb.root / "alt")
        env = dict(self.env, FIVE_TOOL_LEANCTX_COMMAND=str(alt))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(alt))

    def test_env_union_existing_values_win_and_args_are_fixed(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["env"] = {"AGENTMEMORY_URL": "http://localhost:9999", "EXTRA": "1"}
        payload["tools"]["agentmemory"]["args"] = ["serve"]
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["agentmemory"]["env"],
                         {"AGENTMEMORY_URL": "http://localhost:9999", "EXTRA": "1"})
        self.assertEqual(again["tools"]["agentmemory"]["args"], ["mcp"])

    def test_missing_tool_keeps_bare_executable_name(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["graphify"]["command"], "graphify-mcp")

    def test_symlinked_entrypoint_alias_is_accepted(self):
        pkg = self.sb.root / "node" / "context-mode"
        pkg.mkdir(parents=True)
        bundle = pkg / "cli.bundle.mjs"
        bundle.write_text("//js\n")
        bundle.chmod(0o755)
        link = self.sb.bin / "context-mode"
        link.unlink()
        link.symlink_to(bundle)
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(payload["tools"]["context_mode"]["command"], str(bundle))
        self.assertEqual(rt.validate(payload)["errors"], [])

    def test_legacy_instances_json_is_migration_input_only(self):
        legacy = self.home / ".silver-bullet" / "five-tool-stack" / "instances.json"
        legacy.parent.mkdir(parents=True)
        alt = self.sb.fake("agentmemory", self.sb.root / "alt")
        legacy.write_text(json.dumps({"tools": {"agentmemory": {"command": str(alt), "env": {"K": "v"}}}}))
        before = legacy.read_bytes()
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(alt))
        self.assertEqual(payload["tools"]["agentmemory"]["env"]["K"], "v")
        self.assertEqual(payload["migration"], {"source": "legacy", "completed": True})
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        self.assertEqual(legacy.read_bytes(), before)


class PrototypeManifestAndHostProjectionTests(SandboxCase):
    def test_abandoned_prototype_manifest_is_read_only_migration_input(self):
        proto = self.home / ".local" / "state" / "optimax" / "toolstack" / "manifest.json"
        proto.parent.mkdir(parents=True)
        alt = self.sb.fake("agentmemory", self.sb.root / "alt")
        proto.write_text(json.dumps({"tools": {"agentmemory": {"command": str(alt), "env": {"P": "1"}}}}))
        before = proto.read_bytes()
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(alt))
        self.assertEqual(payload["tools"]["agentmemory"]["env"]["P"], "1")
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        self.assertEqual(proto.read_bytes(), before)
        # the canonical manifest, once present, wins over the prototype
        payload2, _ = rt.plan_manifest(self.env, self.home)
        self.assertNotIn("migration", payload2)

    def test_silver_bullet_legacy_wins_over_the_prototype(self):
        proto = self.home / ".local" / "state" / "optimax" / "toolstack" / "manifest.json"
        proto.parent.mkdir(parents=True)
        legacy = self.home / ".silver-bullet" / "five-tool-stack" / "instances.json"
        legacy.parent.mkdir(parents=True)
        a = self.sb.fake("agentmemory", self.sb.root / "a")
        b = self.sb.fake("agentmemory", self.sb.root / "b")
        proto.write_text(json.dumps({"tools": {"agentmemory": {"command": str(b)}}}))
        legacy.write_text(json.dumps({"tools": {"agentmemory": {"command": str(a)}}}))
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(a))

    def test_prototype_location_is_never_written(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        target = self.home / ".local" / "state" / "optimax" / "toolstack" / "manifest.json"
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, None, env=self.env, home=self.home, path=target)
        self.assertFalse(target.exists())

    def test_mcp_entries_default_projection_is_unchanged(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        entries = rt.mcp_entries(payload)
        self.assertEqual(entries["context-mode"]["args"], [])
        self.assertEqual(payload["tools"]["context_mode"]["args"], [])

    def test_context_mode_2x_projection_adds_server_agent_per_host_only(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(rt.mcp_entries(payload, host="claude")["context-mode"]["args"],
                         ["server", "--agent", "claude-code"])
        self.assertEqual(rt.mcp_entries(payload, host="codex")["context-mode"]["args"],
                         ["server", "--agent", "codex"])
        self.assertEqual(rt.mcp_entries(payload, host="codex", cm_major=2)["context-mode"]["args"],
                         ["server", "--agent", "codex"])
        self.assertEqual(payload["tools"]["context_mode"]["args"], [])  # manifest stays Silver Bullet compatible
        for name in ("graphify", "agentmemory", "leanctx"):
            self.assertEqual(rt.mcp_entries(payload, host="codex")[name], rt.mcp_entries(payload)[name])

    def test_context_mode_1x_keeps_the_no_args_form(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(rt.mcp_entries(payload, host="claude", cm_major=1)["context-mode"]["args"], [])


class WriteManifestTests(SandboxCase):
    def write(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        path = rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        return payload, path

    def test_written_bytes_modes_and_roundtrip(self):
        payload, path = self.write()
        self.assertEqual(path, rt.manifest_path(self.env, self.home))
        raw = path.read_text(encoding="utf-8")
        self.assertEqual(raw, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(rt.load(self.env, self.home), payload)
        self.assertEqual(list(path.parent.glob(".manifest-*")), [])
        _, changed = rt.plan_manifest(self.env, self.home)
        self.assertFalse(changed)

    def test_compare_and_swap_refuses_when_file_changed_since_read(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        stale = rt.manifest_hash(self.env, self.home)
        rt.write_manifest(payload, stale, env=self.env, home=self.home)
        with self.assertRaises(rt.ManifestConflict):
            rt.write_manifest(payload, stale, env=self.env, home=self.home)

    def test_underscore_keys_are_not_persisted(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["_result"] = {"x": 1}
        path = rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        self.assertNotIn("_result", json.loads(path.read_text()))

    def test_refuses_to_write_under_silver_bullet_dirs(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        for rel in (".silver-bullet/five-tool-stack", ".config/silver-bullet"):
            env = dict(self.env, FIVE_TOOL_STACK_HOME=str(self.home / rel))
            with self.assertRaises(rt.ForbiddenPath):
                rt.write_manifest(payload, None, env=env, home=self.home)
            self.assertFalse((self.home / rel).exists())

    def test_invalid_payload_is_refused(self):
        with self.assertRaises(ValueError):
            rt.write_manifest({"schema": "nope"}, None, env=self.env, home=self.home)

    def test_manifest_hash_of_missing_file_is_none(self):
        self.assertIsNone(rt.manifest_hash(self.env, self.home))


class EnsureManifestTests(SandboxCase):
    def test_dry_run_then_write_then_idempotent(self):
        dry = rt.ensure_manifest(self.env, self.home, dry_run=True)
        self.assertTrue(dry["changed"])
        self.assertFalse(Path(dry["path"]).exists())
        first = rt.ensure_manifest(self.env, self.home)
        self.assertTrue(first["changed"] and Path(first["path"]).is_file())
        self.assertTrue(first["validation"]["valid"])
        self.assertFalse(rt.ensure_manifest(self.env, self.home)["changed"])

    def test_recorded_versions_are_stored(self):
        out = rt.ensure_manifest(self.env, self.home, versions={"rtk": "0.50.1"})
        self.assertEqual(rt.load(self.env, self.home)["tools"]["rtk"]["version"], "0.50.1")


class ValidateTests(SandboxCase):
    def test_valid_payload(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        result = rt.validate(payload)
        self.assertEqual((result["valid"], result["errors"]), (True, []))

    def test_errors_for_broken_payload(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["rtk"]["command"] = str(self.home / ".codex" / "bin" / "rtk")
        payload["tools"]["graphify"]["transport"] = "http"
        del payload["tools"]["leanctx"]
        payload["schema"] = "other"
        errors = " | ".join(rt.validate(payload)["errors"])
        for needle in ("schema", "rtk command is not a global entrypoint", "graphify transport", "missing tool: leanctx"):
            self.assertIn(needle, errors)

    def test_require_commands_turns_unresolvable_warning_into_error(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertTrue(rt.validate(payload, env=env)["valid"])
        self.assertTrue(rt.validate(payload, env=env)["warnings"])
        strict = rt.validate(payload, require_commands=True, env=env)
        self.assertFalse(strict["valid"])
        self.assertIn("graphify command is unavailable", " ".join(strict["errors"]))


class ToolSplitTests(unittest.TestCase):
    """0.7.0: the shared manifest keeps five entries; only three tools are active in Optimax."""

    def test_manifest_keeps_five_tools_in_the_v0_6_1_order(self):
        self.assertEqual(rt.MANIFEST_TOOLS, ("graphify", "agentmemory", "context_mode", "leanctx", "rtk"))
        self.assertEqual(rt.TOOLS, rt.MANIFEST_TOOLS)

    def test_active_and_retired_tools_partition_the_manifest(self):
        self.assertEqual(rt.ACTIVE_TOOLS, ("graphify", "agentmemory", "leanctx"))
        self.assertEqual(rt.RETIRED_TOOLS, ("context_mode", "rtk"))
        self.assertEqual(set(rt.ACTIVE_TOOLS) | set(rt.RETIRED_TOOLS), set(rt.MANIFEST_TOOLS))
        self.assertFalse(set(rt.ACTIVE_TOOLS) & set(rt.RETIRED_TOOLS))


class V061ByteCompatibilityTests(unittest.TestCase):
    """Silver Bullet shares five-tool-stack/v1: the bytes Optimax writes must stay what 0.6.1 wrote."""
    FIXTURE = Path(__file__).resolve().parent / "fixtures" / "manifest-v0.6.1.json"
    VERSIONS = {"graphify": "0.9.123", "agentmemory": "0.9.34", "context_mode": "2.2.4", "leanctx": "3.12.9",
                "rtk": "1.3.0"}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name).resolve()
        self.env = {"HOME": str(self.home), "PATH": "/nonexistent"}
        for tool in rt.TOOLS:
            self.env["FIVE_TOOL_%s_COMMAND" % tool.upper()] = "/opt/five/bin/" + EXECUTABLES[tool]

    def test_planned_payload_encodes_to_the_v0_6_1_bytes(self):
        payload, changed = rt.plan_manifest(self.env, self.home, versions=self.VERSIONS)
        self.assertTrue(changed)
        self.assertEqual(rt._encode(payload), self.FIXTURE.read_text(encoding="utf-8"))

    def test_written_file_is_byte_identical_to_the_v0_6_1_fixture(self):
        payload, _ = rt.plan_manifest(self.env, self.home, versions=self.VERSIONS)
        target = rt.write_manifest(payload, None, self.env, self.home)
        self.assertEqual(target.read_bytes(), self.FIXTURE.read_bytes())

    def test_a_v0_6_1_manifest_is_unchanged_by_a_0_7_0_replan(self):
        path = rt.manifest_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        path.write_bytes(self.FIXTURE.read_bytes())
        payload, changed = rt.plan_manifest(self.env, self.home, versions=self.VERSIONS)
        self.assertFalse(changed)
        self.assertEqual(rt._encode(payload).encode("utf-8"), self.FIXTURE.read_bytes())

    def test_the_five_tool_coordination_rules_and_profile_are_kept(self):
        payload = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(payload["profile"], "five_tool_routed")
        self.assertEqual(payload["coordination"]["rtk_rewrite"], "single")
        self.assertTrue(rt.validate(payload)["valid"])


class RequiredToolsValidationTests(SandboxCase):
    """A retired tool whose binary was uninstalled must not make the shared manifest invalid for Optimax."""

    def test_only_the_required_tools_must_resolve_when_commands_are_required(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["rtk"]["command"] = "rtk"
        payload["tools"]["context_mode"]["command"] = "context-mode"
        for tool in rt.ACTIVE_TOOLS:
            payload["tools"][tool]["command"] = str(self.sb.bin / EXECUTABLES[tool])
        strict = rt.validate(payload, require_commands=True, env=env)
        self.assertFalse(strict["valid"])
        scoped = rt.validate(payload, require_commands=True, env=env, required_tools=rt.ACTIVE_TOOLS)
        self.assertEqual((scoped["valid"], scoped["errors"]), (True, []))
        self.assertTrue(any("rtk command is unavailable" in w for w in scoped["warnings"]))

    def test_a_missing_required_tool_still_fails(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = "lean-ctx"
        scoped = rt.validate(payload, require_commands=True, env=env, required_tools=rt.ACTIVE_TOOLS)
        self.assertFalse(scoped["valid"])
        self.assertTrue(any("leanctx command is unavailable" in e for e in scoped["errors"]))


class ProjectionTests(SandboxCase):
    def test_launch_spec_and_mcp_entries(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        spec = rt.launch_spec(payload, "agentmemory")
        self.assertEqual(spec["command"], str(self.sb.bin / "agentmemory"))
        self.assertEqual(spec["args"], ["mcp"])
        self.assertEqual(spec["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        with self.assertRaises(KeyError):
            rt.launch_spec(payload, "nonesuch")
        entries = rt.mcp_entries(payload)
        self.assertEqual(sorted(entries), ["agentmemory", "context-mode", "graphify", "leanctx"])
        self.assertEqual(entries["graphify"], {"command": str(self.sb.bin / "graphify-mcp"),
                                                "args": ["--transport", "stdio"]})
        self.assertEqual(entries["agentmemory"]["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        self.assertNotIn("env", entries["context-mode"])


class StateDirTests(SandboxCase):
    def test_default_and_override(self):
        self.assertEqual(rt.state_dir(self.env, self.home), self.home / ".optimax" / "stack")
        env = dict(self.env, OPTIMAX_STACK_HOME=str(self.sb.root / "st"))
        self.assertEqual(rt.state_dir(env, self.home), self.sb.root / "st")
        self.assertEqual(rt.consent_path(env, self.home), self.sb.root / "st" / "consent.json")
        self.assertEqual(rt.receipts_path(env, self.home), self.sb.root / "st" / "receipts.json")
        self.assertEqual(rt.backups_dir(env, self.home), self.sb.root / "st" / "backups")


@unittest.skipIf(sb_rt is None, "Silver Bullet runtime not present")
class GoldenCompatibilityTests(SandboxCase):
    def sb_ensure(self, path):
        with mock.patch.dict(os.environ, {"PATH": self.env["PATH"], "HOME": str(self.home)}):
            return sb_rt.ensure_manifest(manifest_path=path, env=self.env, home=self.home,
                                         dry_run=getattr(self, "dry", False))

    def test_sb_reports_unchanged_over_optimax_output(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        path = rt.write_manifest(payload, None, env=self.env, home=self.home)
        result = self.sb_ensure(path)
        self.assertFalse(result["_result"]["changed"])
        self.assertTrue(result["_result"]["validation"]["valid"])

    def test_optimax_reports_unchanged_over_sb_output(self):
        path = rt.manifest_path(self.env, self.home)
        result = self.sb_ensure(path)
        self.assertTrue(result["_result"]["changed"])
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertFalse(changed)
        self.assertEqual(rt.load(self.env, self.home), payload)

    def test_bytes_identical_to_sb_writer(self):
        sb_path = self.sb.root / "sb" / "manifest.json"
        self.sb_ensure(sb_path)
        payload, _ = rt.plan_manifest(self.env, self.home)
        ours = rt.write_manifest(payload, None, env=self.env, home=self.home)
        self.assertEqual(ours.read_bytes(), sb_path.read_bytes())

    def test_sb_validation_accepts_ours_and_vice_versa(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertTrue(sb_rt.validate_manifest(payload)["valid"])
        sb_payload = self.sb_ensure(self.sb.root / "sb2" / "manifest.json")
        sb_payload.pop("_result")
        self.assertTrue(rt.validate(sb_payload)["valid"])


if __name__ == "__main__":
    unittest.main()
