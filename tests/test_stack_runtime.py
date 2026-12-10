"""Qualification for the Optimax context-stack manifest runtime (stack_runtime)."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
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
    def test_default_is_under_the_optimax_state_dir_on_every_platform(self):
        want = self.home / ".optimax" / "stack" / "manifest.json"
        self.assertEqual(rt.manifest_path(self.env, self.home), want)
        self.assertEqual(rt.manifest_path(self.env, self.home, platform_name="win32"), want)
        self.assertEqual(rt.manifest_dir(self.env, self.home, platform_name="win32"), want.parent)
        self.assertEqual(rt.manifest_dir(self.env, self.home), rt.state_dir(self.env, self.home))

    def test_optimax_stack_home_override_wins_and_old_variables_are_ignored(self):
        env = dict(self.env, OPTIMAX_STACK_HOME=str(self.sb.root / "custom"),
                   FIVE_TOOL_STACK_HOME=str(self.sb.root / "old"), XDG_STATE_HOME=str(self.sb.root / "xs"),
                   LOCALAPPDATA="C:/L")
        self.assertEqual(rt.manifest_path(env, self.home), self.sb.root / "custom" / "manifest.json")
        self.assertEqual(rt.manifest_path(env, self.home, platform_name="win32"),
                         self.sb.root / "custom" / "manifest.json")
        ignored = dict(self.env, FIVE_TOOL_STACK_HOME=str(self.sb.root / "old"),
                       XDG_STATE_HOME=str(self.sb.root / "xs"), LOCALAPPDATA="C:/L")
        self.assertEqual(rt.manifest_path(ignored, self.home), self.home / ".optimax/stack/manifest.json")

    def test_schema_constants(self):
        self.assertEqual(rt.MANIFEST_SCHEMA, "optimax-context-stack/v1")
        self.assertEqual(rt.LEGACY_MANIFEST_SCHEMA, "five-tool-stack/v1")


class LegacyManifestPathTests(SandboxCase):
    def test_explicit_home_override_wins(self):
        env = dict(self.env, FIVE_TOOL_STACK_HOME=str(self.sb.root / "custom"),
                   XDG_STATE_HOME=str(self.sb.root / "xs"))
        self.assertEqual(rt.legacy_manifest_path(env, self.home), self.sb.root / "custom" / "manifest.json")

    def test_xdg_state_then_xdg_data_then_default(self):
        env = dict(self.env, XDG_STATE_HOME=str(self.sb.root / "xs"), XDG_DATA_HOME=str(self.sb.root / "xd"))
        self.assertEqual(rt.legacy_manifest_path(env, self.home), self.sb.root / "xs/five-tool-stack/manifest.json")
        del env["XDG_STATE_HOME"]
        self.assertEqual(rt.legacy_manifest_path(env, self.home), self.sb.root / "xd/five-tool-stack/manifest.json")
        del env["XDG_DATA_HOME"]
        self.assertEqual(rt.legacy_manifest_path(env, self.home),
                         self.home / ".local/state/five-tool-stack/manifest.json")

    def test_windows_uses_localappdata_then_appdata(self):
        env = {"LOCALAPPDATA": "C:/L", "APPDATA": "C:/R"}
        self.assertEqual(rt.legacy_manifest_path(env, self.home, platform_name="win32"),
                         Path("C:/L/five-tool-stack/manifest.json"))
        self.assertEqual(rt.legacy_manifest_path({"APPDATA": "C:/R"}, self.home, platform_name="win32"),
                         Path("C:/R/five-tool-stack/manifest.json"))
        self.assertEqual(rt.legacy_manifest_path({}, self.home, platform_name="win32"),
                         self.home / "AppData/Local/five-tool-stack/manifest.json")


class PlanManifestTests(SandboxCase):
    def put_raw(self, payload):
        """Simulate a manifest written by another tool (bypassing write_manifest's validation)."""
        path = rt.manifest_path(self.env, self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n")

    def test_fresh_plan_resolves_every_tool_to_an_absolute_path(self):
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["schema"], "optimax-context-stack/v1")
        self.assertEqual(payload["scope"], "user-global")
        self.assertEqual(payload["profile"], "context_stack")
        self.assertEqual(list(payload["tools"]), ["agentmemory", "leanctx"])
        for tool in rt.ACTIVE_TOOLS:
            self.assertEqual(payload["tools"][tool]["command"], str(self.sb.bin / EXECUTABLES[tool]))
        self.assertEqual(payload["tools"]["agentmemory"]["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        self.assertNotIn("graphify", payload["tools"])  # 0.7.7: not an agent tool
        self.assertEqual(payload["tools"]["leanctx"]["identity"], {"name": "leanctx", "package": "lean-ctx",
                                                                    "executable": "lean-ctx"})
        self.assertEqual(payload["coordination"], {"one_global_instance_per_tool": True,
                                                   "aliases_are_compatibility_only": True})
        self.assertEqual(sorted(payload["hosts"]), ["claude", "codex", "opencode", "pi"])
        for key in ("retired", "migration", "_result"):
            self.assertNotIn(key, payload)

    def test_plan_never_writes(self):
        rt.plan_manifest(self.env, self.home)
        self.assertFalse(rt.manifest_path(self.env, self.home).exists())

    def test_existing_resolvable_command_wins_over_path_default(self):
        other = self.sb.fake("lean-ctx", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(other)
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["leanctx"]["command"], str(other))
        self.assertFalse(changed)

    def test_reselect_replaces_existing_command(self):
        other = self.sb.fake("lean-ctx", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(other)
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home, reselect=True)
        self.assertEqual(again["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))
        self.assertTrue(changed)

    def test_unresolvable_existing_command_is_replaced(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(self.sb.root / "gone" / "lean-ctx")
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))
        self.assertTrue(changed)

    def test_host_scoped_existing_command_is_replaced(self):
        scoped = self.sb.fake("lean-ctx", self.home / ".claude" / "plugins" / "bin")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(scoped)
        self.put_raw(payload)
        again, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(again["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))

    def test_env_override_used_when_nothing_recorded(self):
        alt = self.sb.fake("lean-ctx", self.sb.root / "alt")
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(alt))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(alt))

    def test_legacy_env_override_name_is_still_a_fallback_and_the_new_name_wins(self):
        old = self.sb.fake("lean-ctx", self.sb.root / "old-alt")
        new = self.sb.fake("lean-ctx", self.sb.root / "new-alt")
        payload, _ = rt.plan_manifest(dict(self.env, FIVE_TOOL_LEANCTX_COMMAND=str(old)), self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(old))
        both = dict(self.env, FIVE_TOOL_LEANCTX_COMMAND=str(old), OPTIMAX_LEANCTX_COMMAND=str(new))
        payload, _ = rt.plan_manifest(both, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(new))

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
        self.assertEqual(payload["tools"]["leanctx"]["command"], "lean-ctx")

    def test_symlinked_entrypoint_alias_is_accepted(self):
        pkg = self.sb.root / "node" / "agentmemory"
        pkg.mkdir(parents=True)
        bundle = pkg / "cli.mjs"
        bundle.write_text("//js\n")
        bundle.chmod(0o755)
        link = self.sb.bin / "agentmemory"
        link.unlink()
        link.symlink_to(bundle)
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(bundle))
        self.assertEqual(rt.validate(payload)["errors"], [])


class LegacyMigrationTests(SandboxCase):
    FIXTURE = Path(__file__).resolve().parent / "fixtures" / "legacy-manifest-v0.6.1.json"

    def setUp(self):
        super().setUp()
        self.legacy = rt.legacy_manifest_path(self.env, self.home)
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_bytes(self.FIXTURE.read_bytes())
        os.utime(str(self.legacy), (1_000_000_000, 1_000_000_000))
        self.before = (self.legacy.read_bytes(), self.legacy.stat().st_mtime_ns)

    def assertLegacyUntouched(self):
        self.assertEqual((self.legacy.read_bytes(), self.legacy.stat().st_mtime_ns), self.before)

    def test_load_with_source_reports_legacy_read_only(self):
        payload, source = rt.load_with_source(self.env, self.home)
        self.assertEqual(source, "legacy")
        self.assertEqual(payload["schema"], "five-tool-stack/v1")
        self.assertFalse(rt.manifest_path(self.env, self.home).exists())
        self.assertLegacyUntouched()

    def test_load_with_source_none_when_nothing_exists(self):
        self.legacy.unlink()
        self.assertEqual(rt.load_with_source(self.env, self.home), ({}, "none"))

    def test_load_with_source_ignores_a_legacy_file_with_another_schema(self):
        self.legacy.write_text(json.dumps({"schema": "something/else", "tools": {}}))
        self.assertEqual(rt.load_with_source(self.env, self.home), ({}, "none"))
        self.legacy.write_text("not json {")
        self.assertEqual(rt.load_with_source(self.env, self.home), ({}, "none"))

    def test_plan_seeds_the_new_manifest_from_the_legacy_one_without_writing(self):
        bare = dict(self.env, PATH=str(self.sb.root / "empty"))  # recorded commands are not resolvable here
        payload, changed = rt.plan_manifest(bare, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["schema"], "optimax-context-stack/v1")
        self.assertEqual(payload["profile"], "context_stack")
        self.assertEqual(list(payload["tools"]), ["agentmemory", "leanctx"])
        legacy_tools = json.loads(self.before[0])["tools"]
        for tool in rt.ACTIVE_TOOLS:  # recorded commands and versions are carried over
            self.assertEqual(payload["tools"][tool]["command"], legacy_tools[tool]["command"])
            self.assertEqual(payload["tools"][tool]["version"], legacy_tools[tool]["version"])
        self.assertEqual(sorted(payload["retired"]), ["context_mode", "graphify", "rtk"])
        self.assertEqual(payload["retired"]["rtk"], legacy_tools["rtk"])
        self.assertEqual(payload["retired"]["graphify"], legacy_tools["graphify"])
        self.assertEqual(payload["retired"]["context_mode"], legacy_tools["context_mode"])
        self.assertEqual(payload["migration"], {"from_schema": "five-tool-stack/v1",
                                                "from_path": str(self.legacy), "completed": True})
        self.assertNotIn("rtk_rewrite", payload["coordination"])
        self.assertNotIn("context_mode", payload["coordination"])
        self.assertFalse(rt.manifest_path(self.env, self.home).exists())
        self.assertLegacyUntouched()

    def test_write_after_plan_writes_only_the_new_path_and_replan_is_idempotent(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        target = rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), self.env, self.home)
        self.assertEqual(target, rt.state_dir(self.env, self.home) / "manifest.json")
        self.assertLegacyUntouched()
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertFalse(changed)
        self.assertEqual(again, payload)
        self.assertTrue(rt.validate(rt.load(self.env, self.home))["valid"])

    def test_ensure_manifest_migrates_and_leaves_the_legacy_file_alone(self):
        result = rt.ensure_manifest(self.env, self.home)
        self.assertTrue(result["changed"])
        self.assertEqual(rt.load_with_source(self.env, self.home)[1], "current")
        self.assertLegacyUntouched()

    def test_current_manifest_wins_over_a_present_legacy_one(self):
        other = self.sb.fake("agentmemory", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["command"] = str(other)
        del payload["migration"]
        del payload["retired"]
        rt.write_manifest(payload, None, self.env, self.home)
        loaded, source = rt.load_with_source(self.env, self.home)
        self.assertEqual((source, loaded), ("current", payload))
        again, changed = rt.plan_manifest(self.env, self.home)
        self.assertFalse(changed)
        self.assertEqual(again["tools"]["agentmemory"]["command"], str(other))
        self.assertNotIn("migration", again)
        self.assertNotIn("retired", again)
        self.assertLegacyUntouched()

    def test_invalid_legacy_plans_fresh_without_crashing(self):
        for text in ("not json {", "[1, 2]", json.dumps({"schema": "five-tool-stack/v1", "tools": "x"}),
                     json.dumps({"schema": "other/v9", "tools": {}})):
            self.legacy.write_text(text)
            payload, changed = rt.plan_manifest(self.env, self.home)
            self.assertTrue(changed)
            self.assertEqual(payload["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))
            self.assertNotIn("migration", payload)
            self.assertNotIn("retired", payload)

    def test_legacy_directory_is_never_written(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, rt.manifest_hash(path=self.legacy), path=self.legacy,
                              env=self.env, home=self.home)
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, None, path=self.legacy.parent / "other.json",
                              env=self.env, home=self.home)
        self.assertLegacyUntouched()

    def test_legacy_directory_resolved_from_the_environment_is_never_written(self):
        custom = self.sb.root / "custom-legacy"
        env = dict(self.env, FIVE_TOOL_STACK_HOME=str(custom))
        payload, _ = rt.plan_manifest(env, self.home)
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, None, path=custom / "manifest.json", env=env, home=self.home)
        self.assertFalse(custom.exists())

    def test_prototype_manifest_is_a_lower_priority_read_only_input(self):
        proto = rt.prototype_manifest_path(self.home)
        proto.parent.mkdir(parents=True)
        alt = self.sb.fake("agentmemory", self.sb.root / "alt")
        proto.write_text(json.dumps({"tools": {"agentmemory": {"command": str(alt), "env": {"P": "1"}}}}))
        bare = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(bare, self.home)  # the legacy manifest outranks the prototype
        self.assertEqual(payload["tools"]["agentmemory"]["command"],
                         json.loads(self.before[0])["tools"]["agentmemory"]["command"])
        self.legacy.unlink()
        payload, changed = rt.plan_manifest(bare, self.home)
        self.assertTrue(changed)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(alt))
        self.assertEqual(payload["tools"]["agentmemory"]["env"]["P"], "1")
        self.assertTrue(payload["migration"]["completed"])
        before = proto.read_bytes()
        rt.write_manifest(payload, None, self.env, self.home)
        self.assertEqual(proto.read_bytes(), before)

    def test_prototype_location_is_never_written(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        target = rt.prototype_manifest_path(self.home)
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, None, env=self.env, home=self.home, path=target)
        self.assertFalse(target.exists())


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
        self.assertEqual(sorted(entries), ["agentmemory", "leanctx"])  # 0.7.7: no Graphify MCP entry
        self.assertEqual(entries["agentmemory"]["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        self.assertNotIn("env", entries["leanctx"])

    def test_tool_missing_from_tools_does_not_raise(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        del payload["tools"]["leanctx"]
        spec = rt.launch_spec(payload, "leanctx")  # falls back to the built-in definition
        self.assertEqual((spec["command"], spec["args"]), ("lean-ctx", ["mcp"]))
        entries = rt.mcp_entries(payload)
        self.assertEqual(entries["leanctx"], {"command": "lean-ctx", "args": ["mcp"]})
        del payload["tools"]
        self.assertEqual(sorted(rt.mcp_entries(payload, host="claude")), ["agentmemory", "leanctx"])
        self.assertEqual(rt.launch_spec({}, "graphify")["command"], "graphify-mcp")

    def test_retired_entries_are_used_before_the_definitions(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["retired"] = {"context_mode": {"command": "/opt/cm/context-mode", "args": [], "env": {},
                                               "transport": "stdio"}}
        self.assertEqual(rt.launch_spec(payload, "context_mode")["command"], "/opt/cm/context-mode")
        self.assertEqual(rt.mcp_entries(payload)["context-mode"], {"command": "/opt/cm/context-mode", "args": []})
        self.assertEqual(rt.mcp_entries(payload, host="codex")["context-mode"]["args"],
                         ["server", "--agent", "codex"])
        # a retired tool absent from tools and retired is skipped, not invented
        del payload["retired"]
        self.assertNotIn("context-mode", rt.mcp_entries(payload))
        self.assertEqual(rt.launch_spec(payload, "rtk")["command"], "rtk")

    def test_context_mode_1x_keeps_the_no_args_form(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["retired"] = {"context_mode": {"command": "/opt/cm/context-mode", "args": []}}
        self.assertEqual(rt.mcp_entries(payload, host="claude", cm_major=1)["context-mode"]["args"], [])
        self.assertEqual(rt.mcp_entries(payload, host="claude")["context-mode"]["args"],
                         ["server", "--agent", "claude-code"])
        for name in ("agentmemory", "leanctx"):
            self.assertEqual(rt.mcp_entries(payload, host="codex")[name], rt.mcp_entries(payload)[name])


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

    def test_default_legacy_directory_is_refused(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        legacy_dir = rt.legacy_manifest_path(self.env, self.home).parent
        with self.assertRaises(rt.ForbiddenPath):
            rt.write_manifest(payload, None, env=self.env, home=self.home, path=legacy_dir / "manifest.json")
        self.assertFalse(legacy_dir.exists())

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
        out = rt.ensure_manifest(self.env, self.home, versions={"leanctx": "3.12.9"})
        self.assertEqual(rt.load(self.env, self.home)["tools"]["leanctx"]["version"], "3.12.9")


class ValidateTests(SandboxCase):
    def test_valid_payload(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        result = rt.validate(payload)
        self.assertEqual((result["valid"], result["errors"]), (True, []))

    def test_errors_for_broken_payload(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["command"] = str(self.home / ".codex" / "bin" / "agentmemory")
        payload["tools"]["agentmemory"]["transport"] = "http"
        del payload["tools"]["leanctx"]
        payload["schema"] = "other"
        del payload["coordination"]["one_global_instance_per_tool"]
        errors = " | ".join(rt.validate(payload)["errors"])
        for needle in ("schema", "agentmemory command is not a global entrypoint", "agentmemory transport", "missing tool: leanctx",
                       "one-global-instance rule"):
            self.assertIn(needle, errors)

    def test_retired_tools_are_never_required_or_validated(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(rt.validate(payload)["errors"], [])
        payload["retired"] = {"rtk": {"command": "/gone/rtk"}, "context_mode": "garbage"}
        self.assertEqual(rt.validate(payload)["errors"], [])
        self.assertEqual(rt.validate(payload)["tools"], 2)

    def test_the_legacy_schema_is_not_a_valid_current_manifest(self):
        legacy = json.loads((Path(__file__).resolve().parent / "fixtures" / "legacy-manifest-v0.6.1.json")
                            .read_text(encoding="utf-8"))
        self.assertIn("schema must be optimax-context-stack/v1", rt.validate(legacy)["errors"])

    def test_require_commands_turns_unresolvable_warning_into_error(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertTrue(rt.validate(payload, env=env)["valid"])
        self.assertTrue(rt.validate(payload, env=env)["warnings"])
        strict = rt.validate(payload, require_commands=True, env=env)
        self.assertFalse(strict["valid"])
        self.assertIn("agentmemory command is unavailable", " ".join(strict["errors"]))


class ToolSplitTests(unittest.TestCase):
    def test_manifest_tools_are_the_active_tools(self):
        self.assertEqual(rt.ACTIVE_TOOLS, ("agentmemory", "leanctx"))
        self.assertEqual(rt.MANIFEST_TOOLS, rt.ACTIVE_TOOLS)

    def test_active_and_retired_tools_are_disjoint_and_defined(self):
        self.assertEqual(rt.RETIRED_TOOLS, ("context_mode", "rtk", "graphify"))
        self.assertFalse(set(rt.ACTIVE_TOOLS) & set(rt.RETIRED_TOOLS))
        self.assertEqual(set(rt.TOOL_DEFINITIONS), set(rt.ACTIVE_TOOLS) | set(rt.RETIRED_TOOLS))
        self.assertEqual(rt.MCP_TOOLS, ("graphify", "agentmemory", "context_mode", "leanctx"))
        self.assertEqual(rt.MCP_NAMES["context_mode"], "context-mode")


class RequiredToolsValidationTests(SandboxCase):
    def test_only_the_required_tools_must_resolve_when_commands_are_required(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["command"] = "agentmemory"
        payload["tools"]["leanctx"]["command"] = str(self.sb.bin / "lean-ctx")
        strict = rt.validate(payload, require_commands=True, env=env)
        self.assertFalse(strict["valid"])
        scoped = rt.validate(payload, require_commands=True, env=env, required_tools=("graphify", "leanctx"))
        self.assertEqual((scoped["valid"], scoped["errors"]), (True, []))
        self.assertTrue(any("agentmemory command is unavailable" in w for w in scoped["warnings"]))

    def test_a_missing_required_tool_still_fails(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = "lean-ctx"
        scoped = rt.validate(payload, require_commands=True, env=env, required_tools=rt.ACTIVE_TOOLS)
        self.assertFalse(scoped["valid"])
        self.assertTrue(any("leanctx command is unavailable" in e for e in scoped["errors"]))


class StateDirTests(SandboxCase):
    def test_default_and_override(self):
        self.assertEqual(rt.state_dir(self.env, self.home), self.home / ".optimax" / "stack")
        env = dict(self.env, OPTIMAX_STACK_HOME=str(self.sb.root / "st"))
        self.assertEqual(rt.state_dir(env, self.home), self.sb.root / "st")
        self.assertEqual(rt.consent_path(env, self.home), self.sb.root / "st" / "consent.json")
        self.assertEqual(rt.receipts_path(env, self.home), self.sb.root / "st" / "receipts.json")
        self.assertEqual(rt.backups_dir(env, self.home), self.sb.root / "st" / "backups")


class CwdExecutableTests(SandboxCase):
    """P4-01: a bare tool name resolves through PATH only; only absolute paths count as paths."""
    tools = ()

    def setUp(self):
        super().setUp()
        self.work = self.sb.root / "work"
        self.work.mkdir()
        for name in ("agentmemory", "lean-ctx", "graphify-mcp"):
            self.sb.fake(name, self.work)
        self._cwd = os.getcwd()
        os.chdir(str(self.work))
        self.addCleanup(os.chdir, self._cwd)

    def assert_never_cwd(self, env):
        payload, _ = rt.plan_manifest(env, self.home)
        for tool in rt.ACTIVE_TOOLS:
            command = payload["tools"][tool]["command"]
            self.assertNotIn(str(self.work), command, tool)
            self.assertEqual(command, rt.TOOL_DEFINITIONS[tool]["executable"], tool)

    def test_bare_names_are_not_taken_from_the_current_directory(self):
        self.assert_never_cwd(dict(self.env, PATH=str(self.sb.root / "empty")))

    def test_relative_and_empty_path_entries_do_not_reach_the_current_directory(self):
        for path in ("", os.pathsep, os.curdir, os.curdir + os.pathsep + str(self.sb.root / "empty")):
            self.assert_never_cwd(dict(self.env, PATH=path))

    def test_a_relative_override_is_neither_selected_nor_recorded(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        for tool in ("agentmemory", "leanctx", "graphify"):
            env[rt.command_override_name(tool)] = "./" + rt.TOOL_DEFINITIONS[tool]["executable"]
        self.assert_never_cwd(env)

    def test_a_recorded_relative_command_is_never_launched_or_projected(self):
        payload, _ = rt.plan_manifest(dict(self.env, PATH=str(self.sb.root / "empty")), self.home)
        payload["tools"]["agentmemory"]["command"] = "./agentmemory"
        self.assertEqual(rt.launch_spec(payload, "agentmemory")["command"], "agentmemory")
        self.assertEqual(rt.mcp_entries(payload)["agentmemory"]["command"], "agentmemory")
        verdict = rt.validate(payload)
        self.assertFalse(verdict["valid"])

    def test_absolute_paths_are_still_accepted(self):
        absolute = self.sb.fake("agentmemory", self.sb.root / "elsewhere")
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        env[rt.command_override_name("agentmemory")] = str(absolute)
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["agentmemory"]["command"], str(absolute.resolve()))

    def test_resolve_executable_is_path_only_for_bare_names(self):
        env = dict(self.env, PATH=str(self.sb.root / "empty"))
        self.assertIsNone(rt.resolve_executable("agentmemory", env))
        self.assertIsNone(rt.resolve_executable("./agentmemory", env))
        self.assertIsNone(rt.resolve_executable("work/agentmemory", env))
        self.assertEqual(rt.resolve_executable(str(self.work / "agentmemory"), env), str(self.work / "agentmemory"))
        found = self.sb.fake("agentmemory", self.sb.root / "onpath")
        self.assertEqual(rt.resolve_executable("agentmemory", dict(env, PATH=str(found.parent))), str(found))


class StateDirResolverTests(SandboxCase):
    """P4-19: one resolver for OPTIMAX_STACK_HOME (strip + expanduser), shared by every module."""

    def test_stack_install_and_runtime_resolve_the_same_directory(self):
        import stack_install as si
        for raw in ("~/stk", "  ~/stk  ", str(self.sb.root / "plain"), " " + str(self.sb.root / "padded") + " "):
            env = dict(self.env, OPTIMAX_STACK_HOME=raw)
            self.assertEqual(si.stack_home(self.home, env), rt.state_dir(env, self.home), raw)
            self.assertEqual(si.consent_path(self.home, env), rt.consent_path(env, self.home), raw)
        env = dict(self.env, OPTIMAX_STACK_HOME="~/stk")
        self.assertEqual(rt.state_dir(env, self.home), Path("~/stk").expanduser())


class ShapeGuardTests(SandboxCase):
    """R9a: a manifest entry of the wrong type never raises; the built-in definition fills the gap."""

    def test_launch_spec_falls_back_for_wrongly_typed_parts(self):
        definition = rt.TOOL_DEFINITIONS["graphify"]
        for bad in ({"args": 5}, {"args": "x"}, {"args": None}, {"args": [1, None]}, {"env": 5}, {"identity": []},
                    {"identity": "x"}, {"capabilities": 5}, {"capabilities": None}):
            entry = {"command": "graphify-mcp"}
            entry.update(bad)
            spec = rt.launch_spec({"tools": {"graphify": entry}}, "graphify")
            self.assertEqual(spec["command"], "graphify-mcp", bad)
            self.assertIsInstance(spec["args"], list, bad)
            self.assertTrue(all(isinstance(a, str) for a in spec["args"]), bad)
            self.assertIsInstance(spec["env"], dict, bad)
            self.assertIsInstance(spec["identity"], dict, bad)
            self.assertIsInstance(spec["capabilities"], list, bad)
            if "args" in bad:
                self.assertEqual(spec["args"], list(definition["args"]), bad)

    def test_mcp_entries_survive_wrongly_typed_entries(self):
        payload = {"tools": {"graphify": {"command": "graphify-mcp", "args": 5, "env": []},
                             "agentmemory": [], "leanctx": "x"},
                   "retired": {"context_mode": {"command": "context-mode", "args": "x"}, "rtk": 5}}
        entries = rt.mcp_entries(payload, host="claude")
        self.assertIn("graphify", entries)
        self.assertIsInstance(entries["graphify"]["args"], list)

    def test_validate_reports_instead_of_raising_for_a_non_object_payload(self):
        for payload in ([], "x", 5, None):
            report = rt.validate(payload)
            self.assertFalse(report["valid"], payload)
            self.assertTrue(report["errors"], payload)

    def test_validate_reports_wrongly_typed_tool_parts(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["identity"] = []
        payload["tools"]["agentmemory"]["capabilities"] = 5
        payload["tools"]["leanctx"] = []
        payload["hosts"] = []
        payload["coordination"] = 5
        report = rt.validate(payload)
        self.assertFalse(report["valid"])
        self.assertIn("agentmemory identity is missing", report["errors"])
        self.assertIn("missing tool: leanctx", report["errors"])

    def test_plan_manifest_tolerates_wrongly_typed_existing_entries(self):
        path = rt.manifest_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"tools": {"graphify": {"command": 5, "env": 5, "identity": 5, "version": []},
                                              "agentmemory": []},
                                    "retired": {"rtk": 5}, "migration": []}))
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertTrue(changed)
        self.assertTrue(rt.validate(payload)["valid"], rt.validate(payload))


def same_file(found, expected):
    """True when `found` is `expected` under either spelling. A case-insensitive disk (APFS, NTFS) can return the PATHEXT
    spelling (rtk.EXE) of rtk.exe, and os.path.normcase changes no case on POSIX, so the two paths are compared as files."""
    return found is not None and os.path.samefile(found, expected)


class WindowsPathLookupTests(SandboxCase):
    """CL-029: a tool on PATH is found on Windows even when the current directory also holds a copy."""

    def test_cl029_windows_lookup_uses_pathext_and_ignores_the_current_directory(self):
        exe = self.sb.fake("rtk.exe", self.sb.root / "winbin")
        with mock.patch.object(rt, "_windows_host", return_value=True), \
                mock.patch.dict(os.environ, {"PATHEXT": ".COM;.EXE;.BAT;.CMD"}), \
                mock.patch("shutil.which", return_value=".\\rtk.exe"):  # what Windows returns for a cwd copy
            found = rt.find_on_path("rtk", str(self.sb.root / "winbin"))
            self.assertTrue(same_file(found, str(exe)), found)  # either spelling of the one file
            self.assertEqual(rt.find_on_path("rtk.exe", str(self.sb.root / "winbin")), str(exe))
            self.assertIsNone(rt.find_on_path("graphify", str(self.sb.root / "winbin")))

    def test_cl029_a_case_insensitive_disk_finds_the_file_under_its_pathext_spelling(self):
        # MAC-C2-F2: on a case-insensitive disk (APFS) "rtk.EXE" names the same file as "rtk.exe", so the PATHEXT loop
        # returns the PATHEXT spelling. Simulated here with a symbolic link that both spellings resolve to.
        exe = self.sb.fake("rtk.exe", self.sb.root / "winbin")
        try:
            (exe.parent / "rtk.EXE").symlink_to(exe)
        except (OSError, NotImplementedError):
            self.skipTest("this account cannot create a symbolic link")
        with mock.patch.object(rt, "_windows_host", return_value=True), \
                mock.patch.dict(os.environ, {"PATHEXT": ".COM;.EXE;.BAT;.CMD"}):
            found = rt.find_on_path("rtk", str(self.sb.root / "winbin"))
            self.assertTrue(same_file(found, str(exe)), found)

    def test_cl029_posix_lookup_is_unchanged(self):
        exe = self.sb.fake("rtk", self.sb.root / "pbin")
        self.assertEqual(rt.find_on_path("rtk", str(self.sb.root / "pbin")), str(exe))


class BatchFiveRuntimeTests(SandboxCase):
    """P4b-C3R1-08: corrupt receipts copies are bounded like corrupt consent copies."""

    def test_p4b_c3r1_08_old_corrupt_receipts_copies_are_pruned_and_the_newest_kept(self):
        state = rt.state_dir(self.env, self.home)
        state.mkdir(parents=True, exist_ok=True)
        stamps = ["2026010100000%d" % i for i in range(8)]
        for stamp in stamps:
            (state / ("receipts.json.corrupt-" + stamp)).write_text("{}")
            (state / ("consent.json.corrupt-" + stamp)).write_text("{}")
        (state / "receipts.json").write_text("{}")
        removed = rt.prune_backups(self.env, self.home)
        left = sorted(p.name for p in state.glob("receipts.json.corrupt-*"))
        self.assertEqual(left, ["receipts.json.corrupt-" + s for s in stamps[-rt.CORRUPT_KEEP:]])
        self.assertEqual(len(sorted(state.glob("consent.json.corrupt-*"))), rt.CORRUPT_KEEP)
        self.assertEqual(len(removed), 6)
        self.assertTrue((state / "receipts.json").exists())


class BatchThreeRuntimeTests(SandboxCase):
    """P4b-R1-02, -03, -11 and -13 (ladder rung 1 pass 1)."""

    def write_recorded(self, command):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["leanctx"]["command"] = str(command)
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), env=self.env, home=self.home)

    def test_p4b_r1_02_an_override_replaces_the_recorded_command(self):
        recorded = self.sb.fake("lean-ctx", self.sb.root / "old")
        alt = self.sb.fake("lean-ctx", self.sb.root / "alt")
        self.write_recorded(recorded)
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(alt))
        payload, changed = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(alt))
        self.assertTrue(changed)

    def test_p4b_r1_02_without_an_override_the_recorded_command_still_wins(self):
        recorded = self.sb.fake("lean-ctx", self.sb.root / "old")
        self.write_recorded(recorded)
        payload, changed = rt.plan_manifest(self.env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(recorded))
        self.assertFalse(changed)

    def test_p4b_r1_02_an_override_that_cannot_be_used_keeps_the_recorded_command(self):
        recorded = self.sb.fake("lean-ctx", self.sb.root / "old")
        self.write_recorded(recorded)
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(self.sb.root / "gone" / "lean-ctx"))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(recorded))

    def test_p4b_r1_03_a_non_canonical_override_is_reported_not_silently_dropped(self):
        odd = self.sb.fake("my-leanctx-wrapper", self.sb.root / "alt")
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(odd))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(payload["tools"]["leanctx"]["command"], str(self.sb.bin / "lean-ctx"))
        warnings = rt.validate(payload, env=env)["warnings"]
        self.assertTrue(any("OPTIMAX_LEANCTX_COMMAND" in w and "lean-ctx" in w for w in warnings), warnings)

    def test_p4b_r1_03_an_override_that_does_not_exist_is_reported(self):
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(self.sb.root / "gone" / "lean-ctx"))
        payload, _ = rt.plan_manifest(env, self.home)
        warnings = rt.validate(payload, env=env)["warnings"]
        self.assertTrue(any("OPTIMAX_LEANCTX_COMMAND" in w for w in warnings), warnings)

    def test_p4b_r1_03_a_usable_override_or_none_gives_no_warning(self):
        alt = self.sb.fake("lean-ctx", self.sb.root / "alt")
        payload, _ = rt.plan_manifest(self.env, self.home)
        self.assertEqual(rt.validate(payload, env=self.env)["warnings"], [])
        env = dict(self.env, OPTIMAX_LEANCTX_COMMAND=str(alt))
        payload, _ = rt.plan_manifest(env, self.home)
        self.assertEqual(rt.validate(payload, env=env)["warnings"], [])

    def test_p4b_r1_11_writing_the_manifest_leaves_a_shared_state_folder_mode_alone(self):
        shared = self.sb.root / "shared-state"
        shared.mkdir()
        shared.chmod(0o755)
        env = dict(self.env, OPTIMAX_STACK_HOME=str(shared))
        payload, _ = rt.plan_manifest(env, self.home)
        rt.write_manifest(payload, None, env=env, home=self.home)
        self.assertEqual(stat.S_IMODE(shared.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE((shared / "manifest.json").stat().st_mode), 0o600)

    def test_p4b_r1_11_a_state_folder_created_by_the_write_is_private(self):
        fresh = self.sb.root / "fresh" / "state"
        env = dict(self.env, OPTIMAX_STACK_HOME=str(fresh))
        payload, _ = rt.plan_manifest(env, self.home)
        rt.write_manifest(payload, None, env=env, home=self.home)
        self.assertEqual(stat.S_IMODE(fresh.stat().st_mode), 0o700)

    def test_p4b_r1_13_non_string_env_values_fall_back_to_the_built_in_env(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["env"] = {"AGENTMEMORY_URL": 3111, "FLAG": True}
        spec = rt.launch_spec(payload, "agentmemory")
        self.assertEqual(spec["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})
        self.assertTrue(all(isinstance(k, str) and isinstance(v, str) for k, v in spec["env"].items()))
        entry = rt.mcp_entries(payload)["agentmemory"]
        self.assertEqual(entry["env"], {"AGENTMEMORY_URL": "http://localhost:3111"})

    def test_p4b_r1_13_string_env_values_are_kept(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        payload["tools"]["agentmemory"]["env"] = {"AGENTMEMORY_URL": "http://localhost:9", "X": "1"}
        self.assertEqual(rt.launch_spec(payload, "agentmemory")["env"],
                         {"AGENTMEMORY_URL": "http://localhost:9", "X": "1"})


ROUTING = "Optimax context CLIs: graphify: `/b/graphify`; leanctx: `/b/lean-ctx`."


def structural_check_0_7_6(payload):
    """A frozen copy of the Optimax 0.7.6 SessionStart structural check (activation._stack_manifest_ok): a 0.7.6
    reader must keep accepting a manifest that carries the optional surface keys."""
    expected = {"graphify": ("graphify-mcp", "stdio"), "agentmemory": ("agentmemory", "stdio"),
                "leanctx": ("lean-ctx", "stdio")}
    aliases = {"agentmemory": ("cli",)}
    if not isinstance(payload, dict) or payload.get("schema") != "optimax-context-stack/v1" \
            or payload.get("scope") != "user-global" or not isinstance(payload.get("tools"), dict):
        return False
    for tool, (name, transport) in expected.items():
        value = payload["tools"].get(tool)
        if not isinstance(value, dict) or not isinstance(value.get("command"), str):
            return False
        base = Path(value["command"].replace("\\", "/")).name.lower()
        if base != name and base not in aliases.get(tool, ()):
            return False
        identity = value.get("identity")
        if (value.get("transport") != transport or not isinstance(value.get("args"), list)
                or not isinstance(value.get("env"), dict) or not isinstance(value.get("capabilities"), list)
                or not isinstance(identity, dict) or identity.get("name") != tool or not identity.get("package")):
            return False
    hosts = payload.get("hosts")
    if not isinstance(hosts, dict) or not all(isinstance(hosts.get(h), dict) for h in ("claude", "codex", "opencode", "pi")):
        return False
    rules = payload.get("coordination")
    return isinstance(rules, dict) and rules.get("one_global_instance_per_tool") is True


class SurfaceKeysTests(SandboxCase):
    def base(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        return payload

    def test_manifests_without_the_keys_stay_valid_and_mean_mcp(self):
        payload = self.base()
        self.assertTrue(rt.validate(payload)["valid"])
        self.assertEqual(rt.surface_of(payload), "mcp")

    def test_cli_and_mcp_surfaces_validate(self):
        payload = self.base()
        payload["surface"] = "cli"
        payload["cli_routing"] = ROUTING
        self.assertEqual(rt.validate(payload)["errors"], [])
        self.assertEqual(rt.surface_of(payload), "cli")
        payload = self.base()
        payload["surface"] = "mcp"
        self.assertEqual(rt.validate(payload)["errors"], [])

    def test_a_cli_surface_without_routing_is_valid(self):
        payload = self.base()
        payload["surface"] = "cli"
        self.assertEqual(rt.validate(payload)["errors"], [])

    def test_bad_values_are_rejected(self):
        for surface in ("CLI", "http", "", None, 1, ["cli"]):
            payload = self.base()
            payload["surface"] = surface
            self.assertIn("surface must be cli or mcp", " | ".join(rt.validate(payload)["errors"]), surface)
        bad = (("x" * 10, "must start with"), (ROUTING + "x" * 400, "400"), (ROUTING + "\nrm -rf", "control"),
               (ROUTING + "\x07", "control"), (5, "string"), (["Optimax context CLIs:"], "string"), ("", "must start with"))
        for routing, needle in bad:
            payload = self.base()
            payload["surface"] = "cli"
            payload["cli_routing"] = routing
            errors = " | ".join(rt.validate(payload)["errors"])
            self.assertIn("cli_routing", errors, routing)
            self.assertIn(needle, errors, routing)

    def test_routing_exactly_at_the_cap_is_accepted(self):
        payload = self.base()
        payload["surface"] = "cli"
        payload["cli_routing"] = ROUTING + "x" * (400 - len(ROUTING))
        self.assertEqual(len(payload["cli_routing"]), 400)
        self.assertEqual(rt.validate(payload)["errors"], [])

    def test_routing_is_refused_unless_the_surface_is_cli(self):
        for surface in (None, "mcp"):
            payload = self.base()
            if surface:
                payload["surface"] = surface
            payload["cli_routing"] = ROUTING
            self.assertIn("cli_routing is only allowed when surface is cli", " | ".join(rt.validate(payload)["errors"]))

    def test_plan_manifest_records_and_preserves_the_surface(self):
        rt.ensure_manifest(self.env, self.home)
        payload, changed = rt.plan_manifest(self.env, self.home, surface="cli", cli_routing=ROUTING)
        self.assertTrue(changed)
        self.assertEqual((payload["surface"], payload["cli_routing"]), ("cli", ROUTING))
        rt.write_manifest(payload, rt.manifest_hash(self.env, self.home), self.env, self.home)
        again, changed = rt.plan_manifest(self.env, self.home)  # surface not named: the recorded one is kept
        self.assertFalse(changed)
        self.assertEqual(again["surface"], "cli")
        dropped, changed = rt.plan_manifest(self.env, self.home, surface="mcp")
        self.assertTrue(changed)
        self.assertNotIn("surface", dropped)
        self.assertNotIn("cli_routing", dropped)
        self.assertEqual(rt.validate(dropped)["errors"], [])

    def test_plan_manifest_refuses_an_unknown_surface(self):
        with self.assertRaises(ValueError):
            rt.plan_manifest(self.env, self.home, surface="http")

    def test_a_0_7_6_reader_rejects_a_0_7_7_manifest_instead_of_routing_to_graphify(self):
        # 0.7.6 requires a Graphify entry and its reminder routes agents to Graphify. A 0.7.7 manifest has none, so a
        # 0.7.6 reader adds no reminder until it is upgraded (better than sending agents to a tool that is gone).
        payload = self.base()
        self.assertFalse(structural_check_0_7_6(payload))
        payload["tools"]["graphify"] = {"command": "/usr/local/bin/graphify-mcp", "args": [], "env": {},
                                        "transport": "stdio", "capabilities": [],
                                        "identity": {"name": "graphify", "package": "graphify"}}
        self.assertTrue(structural_check_0_7_6(payload))  # the frozen copy still accepts what 0.7.6 wrote
        payload = self.base()
        payload["surface"] = "cli"
        payload["cli_routing"] = ROUTING
        self.assertTrue(rt.validate(payload)["valid"])
        self.assertEqual(payload["schema"], "optimax-context-stack/v1")
        self.assertFalse(structural_check_0_7_6({}))  # the frozen copy is not vacuous


if __name__ == "__main__":
    unittest.main()
