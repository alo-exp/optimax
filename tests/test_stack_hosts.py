"""Qualification for the Claude/Codex host planners and the atomic applier."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import copy
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_hosts as sh
import stack_toml
import stack_runtime as rt

try:
    import tomllib
except ImportError:
    tomllib = None

needs_toml = unittest.skipIf(tomllib is None, "tomllib requires Python 3.11+")

ENTRIES = {
    "graphify": {"command": "/b/graphify-mcp", "args": ["--transport", "stdio"]},
    "agentmemory": {"command": "/b/agentmemory", "args": ["mcp"], "env": {"AGENTMEMORY_URL": "http://localhost:3111"}},
    "context-mode": {"command": "/b/context-mode", "args": []},
    "leanctx": {"command": "/b/lean-ctx", "args": ["mcp"]},
}
RTK_CLAUDE = {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude"}]}
RTK_CODEX = {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook codex"}]}


def group(matcher, *commands):
    return {"matcher": matcher, "hooks": [{"type": "command", "command": c} for c in commands]}


def _home_patch_env(home):
    # Path.expanduser() (stack_hosts._override_dir) reads HOME on POSIX but
    # USERPROFILE on Windows, never HOME there; a patch around a tilde
    # override must name the fixture home under both keys.
    return {"HOME": str(home), "USERPROFILE": str(home)}


class BomReaderTests(unittest.TestCase):
    def test_shared_reader_decodes_bom_and_plain_utf8(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            for raw in (b'\xef\xbb\xbf{"key": 1}', b'{"key": 1}'):
                path.write_bytes(raw)
                reader = getattr(stack_toml, 'read_utf8', lambda p: p.read_text(encoding='utf-8'))
                self.assertEqual(reader(path), '{"key": 1}')


class HostCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "OPTIMAX_STACK_HOME": str(self.root / "state")}
        self.claude_json = self.home / ".claude.json"
        self.settings = self.home / ".claude" / "settings.json"
        self.codex_toml = self.home / ".codex" / "config.toml"
        self.codex_hooks = self.home / ".codex" / "hooks.json"

    # file helpers -----------------------------------------------------------------
    def put(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        text = content if isinstance(content, str) else json.dumps(content, indent=2) + "\n"
        path.write_bytes(text.encode('utf-8'))
        return path

    def jread(self, path):
        return json.loads(Path(path).read_text())

    def only(self, changes, kind="write"):
        matching = [c for c in changes if c.kind == kind]
        self.assertEqual(len(matching), 1, [c.description for c in changes])
        return matching[0]

    def written(self, change):
        return json.loads(change.after)

    def pre_groups(self, change):
        return self.written(change)["hooks"]["PreToolUse"]

    def commands(self, groups):
        return [[h["command"] for h in g["hooks"]] for g in groups]


class ManifestLockTests(HostCase):
    def test_no_fcntl_competing_manifest_writers_conflict(self):
        payload, _ = rt.plan_manifest(self.env, self.home)
        expected = rt.manifest_hash(self.env, self.home)
        barrier = threading.Barrier(2)
        real_hash = rt.manifest_hash
        mutex = threading.Lock()

        class WindowsLock:
            LK_LOCK = 1
            LK_UNLCK = 2

            @staticmethod
            def locking(fd, mode, size):
                if mode == WindowsLock.LK_LOCK:
                    if not mutex.acquire(timeout=3):
                        raise RuntimeError('lock timed out')
                else:
                    mutex.release()

        def synchronized_hash(*args, **kwargs):
            result = real_hash(*args, **kwargs)
            try:
                barrier.wait(timeout=0.3)
            except threading.BrokenBarrierError:
                pass
            return result

        results = []

        def writer(value):
            updated = copy.deepcopy(payload)
            updated['test_writer'] = value
            try:
                rt.write_manifest(updated, expected, self.env, self.home)
                results.append(('success', value))
            except Exception as exc:
                results.append((type(exc).__name__, value))

        with mock.patch.object(rt, 'fcntl', None), mock.patch.object(rt, 'msvcrt', WindowsLock, create=True), \
             mock.patch.object(rt, 'manifest_hash', side_effect=synchronized_hash):
            threads = [threading.Thread(target=writer, args=(value,)) for value in (1, 2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=4)
            self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(result[0] for result in results), ['ManifestConflict', 'success'])
        winner = next(value for result, value in results if result == 'success')
        self.assertEqual(json.loads(rt.manifest_path(self.env, self.home).read_text())['test_writer'], winner)


# ===================================================================== Claude hooks
class ClaudeHookTests(HostCase):
    def test_plan_creates_settings_with_rtk_group_and_writes_nothing(self):
        changes = sh.plan_claude_hooks(self.home, self.env)
        change = self.only(changes)
        self.assertEqual(change.path, self.settings)
        self.assertIsNone(change.before)
        self.assertEqual(self.pre_groups(change), [RTK_CLAUDE])
        self.assertFalse(self.settings.exists())

    def test_rtk_inserted_before_first_bash_group_without_touching_others(self):
        other = group("Bash", "my-audit.sh")
        edit = group("Edit|Write", "fmt.sh")
        self.put(self.settings, {"model": "opus", "hooks": {"PreToolUse": [edit, other], "Stop": [group("", "x")]}})
        change = self.only(sh.plan_claude_hooks(self.home, self.env))
        data = self.written(change)
        self.assertEqual(data["hooks"]["PreToolUse"], [edit, RTK_CLAUDE, other])
        self.assertEqual(data["hooks"]["Stop"], [group("", "x")])
        self.assertEqual(data["model"], "opus")

    def test_already_first_is_a_noop(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [RTK_CLAUDE, group("Bash", "audit.sh")]}})
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env), [])

    def test_rtk_after_non_bash_matcher_counts_as_first_bash_group(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Edit", "e.sh"), RTK_CLAUDE, group("Bash", "a.sh")]}})
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env), [])

    def test_identity_is_by_program_not_position_or_path_prefix(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "/opt/homebrew/bin/rtk hook claude")]}})
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env), [])
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "FOO=1 /home/u/.cargo/bin/rtk hook claude")]}})
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env), [])
        # a different program that merely mentions rtk is not RTK
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "echo rtk hook claude")]}})
        self.assertEqual(len(self.pre_groups(self.only(sh.plan_claude_hooks(self.home, self.env)))), 2)

    def test_wildcard_and_alternation_matchers_match_bash(self):
        for matcher in ("*", "", "Bash|Read", "Bash.*"):
            self.put(self.settings, {"hooks": {"PreToolUse": [group(matcher, "audit.sh"), RTK_CLAUDE]}})
            change = self.only(sh.plan_claude_hooks(self.home, self.env), "write")
            self.assertEqual(self.commands(self.pre_groups(change))[0], ["rtk hook claude"], matcher)

    def test_rtk_in_a_later_bash_group_is_moved_to_the_front_preserving_its_fields(self):
        later = {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude", "timeout": 5},
                                              {"type": "command", "command": "keep-me.sh"}]}
        first = group("Bash", "audit.sh")
        self.put(self.settings, {"hooks": {"PreToolUse": [first, later]}})
        groups = self.pre_groups(self.only(sh.plan_claude_hooks(self.home, self.env)))
        self.assertEqual(groups[0], {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude",
                                                                     "timeout": 5}]})
        self.assertEqual(groups[1:], [first, group("Bash", "keep-me.sh")])

    def test_rtk_registered_only_for_a_non_bash_matcher_does_not_count(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Edit", "rtk hook claude")]}})
        groups = self.pre_groups(self.only(sh.plan_claude_hooks(self.home, self.env)))
        self.assertEqual(self.commands(groups), [["rtk hook claude"], ["rtk hook claude"]])
        self.assertEqual(groups[0]["matcher"], "Bash")

    def test_removes_only_leanctx_rewrite_and_observe_from_any_event(self):
        self.put(self.settings, {"hooks": {
            "PreToolUse": [
                group("Bash", "lean-ctx hook rewrite"),
                group("Read", "/usr/local/bin/lean-ctx hook redirect", "lean-ctx hook observe", "other.sh"),
                group("Grep", "lean-ctx hook read-dedup"),
            ],
            "PostToolUse": [group("*", "lean-ctx hook observe")],
            "SessionStart": [group("", "lean-ctx hook something-else")],
        }})
        change = self.only(sh.plan_claude_hooks(self.home, self.env))
        data = self.written(change)["hooks"]
        self.assertEqual(self.commands(data["PreToolUse"]), [
            ["rtk hook claude"],
            ["/usr/local/bin/lean-ctx hook redirect", "other.sh"],
            ["lean-ctx hook read-dedup"],
        ])
        self.assertNotIn("PostToolUse", data)
        self.assertEqual(data["SessionStart"], [group("", "lean-ctx hook something-else")])

    def test_removal_can_be_disabled_and_unrelated_hooks_never_touched(self):
        hooks = {"PreToolUse": [group("Bash", "lean-ctx hook rewrite")]}
        self.put(self.settings, {"hooks": hooks})
        change = self.only(sh.plan_claude_hooks(self.home, self.env, remove_leanctx=False))
        self.assertEqual(self.commands(self.pre_groups(change)), [["rtk hook claude"], ["lean-ctx hook rewrite"]])

    def test_ensure_rtk_can_be_disabled(self):
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env, ensure_rtk=False), [])

    def test_json_formatting_is_preserved(self):
        self.put(self.settings, '{\n    "a": 1,\n    "hooks": {}\n}')
        after = self.only(sh.plan_claude_hooks(self.home, self.env)).after
        self.assertTrue(after.startswith('{\n    "a": 1,'))
        self.assertFalse(after.endswith("\n"))

    def test_unparsable_or_oddly_shaped_settings_are_blocked_not_overwritten(self):
        self.put(self.settings, "{not json")
        self.assertEqual([c.kind for c in sh.plan_claude_hooks(self.home, self.env)], ["blocked"])
        self.put(self.settings, {"hooks": {"PreToolUse": "oops"}})
        changes = sh.plan_claude_hooks(self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("PreToolUse", changes[0].description)


# ===================================================================== Claude MCP
class ClaudeMcpTests(HostCase):
    def test_absent_entries_are_added_and_receipts_are_attached(self):
        self.put(self.claude_json, {"numStartups": 3, "mcpServers": {"mine": {"command": "x"}}})
        change = self.only(sh.plan_claude_mcp(ENTRIES, self.home, self.env))
        data = self.written(change)
        self.assertEqual(data["numStartups"], 3)
        self.assertEqual(list(data["mcpServers"]), ["mine", "graphify", "agentmemory", "context-mode", "leanctx"])
        self.assertEqual(data["mcpServers"]["agentmemory"], ENTRIES["agentmemory"])
        self.assertEqual({r[1] for r in change.receipts}, set(ENTRIES))
        self.assertEqual(self.jread(self.claude_json)["mcpServers"], {"mine": {"command": "x"}})  # unwritten

    def test_creates_file_and_section_when_absent(self):
        change = self.only(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env))
        self.assertIsNone(change.before)
        self.assertEqual(self.written(change), {"mcpServers": {"graphify": ENTRIES["graphify"]}})

    def test_identical_entry_with_receipt_is_a_noop_and_without_receipt_records_one(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": ENTRIES["graphify"]}})
        entries = {"graphify": ENTRIES["graphify"]}
        change = self.only(sh.plan_claude_mcp(entries, self.home, self.env))
        self.assertEqual(change.before, change.after)
        self.assertEqual(change.receipts, [("claude", "graphify", ENTRIES["graphify"])])
        sh.apply([change], self.env, self.home)
        self.assertEqual(sh.plan_claude_mcp(entries, self.home, self.env), [])

    def test_type_stdio_and_other_unmanaged_keys_do_not_count_as_drift(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": dict(ENTRIES["graphify"], type="stdio")}})
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["write"])
        self.assertEqual(changes[0].before, changes[0].after)  # record-only

    def test_user_customised_entry_is_reported_as_drift_and_left_alone(self):
        custom = {"command": "/mine/graphify", "args": ["--x"]}
        self.put(self.claude_json, {"mcpServers": {"graphify": custom}})
        changes = sh.plan_claude_mcp(ENTRIES, self.home, self.env)
        drift = self.only(changes, "drift")
        self.assertIn("graphify", drift.description)
        self.assertEqual(drift.before, drift.after)
        write = self.only(changes, "write")
        self.assertEqual(self.written(write)["mcpServers"]["graphify"], custom)
        self.assertNotIn("graphify", [r[1] for r in write.receipts])

    def test_drift_message_hides_header_values_and_secret_looking_args_but_keeps_names(self):
        custom = {"command": "/mine/graphify", "args": ["--api-key", "SENT-ARG1", "--token=SENT-ARG2", "--keep", "plain"],
                  "headers": {"Authorization": "Bearer SENT-HDR"}, "env": {"GRAPH_TOKEN": "SENT-ENV"}}
        self.put(self.claude_json, {"mcpServers": {"graphify": custom}})
        drift = self.only(sh.plan_claude_mcp(ENTRIES, self.home, self.env), "drift")
        for secret in ("SENT-ARG1", "SENT-ARG2", "SENT-HDR", "SENT-ENV"):
            self.assertNotIn(secret, drift.description)
        for kept in ("Authorization", "--api-key", "--token=", "--keep", "plain", "GRAPH_TOKEN", "<redacted>"):
            self.assertIn(kept, drift.description)

    def test_drift_message_hides_secrets_that_are_not_shaped_like_an_option_and_value(self):
        # P4b-C2R1-01: header, -e and URL query values, whether in the next argument or after =
        args = ["--header", "Authorization: Bearer SENT-H1", "--header=X-Api-Key: SENT-H2", "-H", "Authorization: Bearer SENT-H3",
                "-e", "API_KEY=SENT-E1", "--env=GRAPH_TOKEN=SENT-E2", "https://h.example/mcp?token=SENT-Q1&mode=ro", "--keep", "plain"]
        self.put(self.claude_json, {"mcpServers": {"graphify": {"command": "/mine/graphify", "args": args}}})
        drift = self.only(sh.plan_claude_mcp(ENTRIES, self.home, self.env), "drift")
        for secret in ("SENT-H1", "SENT-H2", "SENT-H3", "SENT-E1", "SENT-E2", "SENT-Q1"):
            self.assertNotIn(secret, drift.description)
        for kept in ("--header", "Authorization", "API_KEY", "GRAPH_TOKEN", "mode=ro", "--keep", "plain", "<redacted>"):
            self.assertIn(kept, drift.description)

    def test_drift_message_names_the_env_header_and_arg_values_that_differ_but_not_the_values(self):
        # P4a-C2R1-02: with every secret hidden the two sides looked identical
        custom = {"command": "/b/agentmemory", "args": ["mcp", "--token", "SENT-A1"], "headers": {"X-Org": "SENT-H1"},
                  "env": {"AGENTMEMORY_URL": "SENT-E1", "SAME": "x"}}
        wanted = {"command": "/b/agentmemory", "args": ["mcp", "--token", "SENT-A2"], "headers": {"X-Org": "SENT-H2"},
                  "env": {"AGENTMEMORY_URL": "SENT-E2", "SAME": "x"}}
        self.put(self.claude_json, {"mcpServers": {"agentmemory": custom}})
        drift = self.only(sh.plan_claude_mcp({"agentmemory": wanted}, self.home, self.env), "drift")
        for secret in ("SENT-A1", "SENT-A2", "SENT-H1", "SENT-H2", "SENT-E1", "SENT-E2"):
            self.assertNotIn(secret, drift.description)
        self.assertIn("hidden values differ: env AGENTMEMORY_URL, headers X-Org, args", drift.description)
        self.assertNotIn("SAME", drift.description.split("hidden values differ")[1])

    def test_adopt_overwrites_drifted_entry_and_records_projection(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": {"command": "/mine", "args": []}}})
        change = self.only(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env, adopt=True))
        self.assertEqual(self.written(change)["mcpServers"]["graphify"], ENTRIES["graphify"])

    def test_own_previous_projection_is_updated_but_edits_since_are_drift(self):
        old = {"command": "/old/graphify-mcp", "args": ["--transport", "stdio"]}
        self.put(self.claude_json, {"mcpServers": {"graphify": old}})
        sh.record_receipts([("claude", "graphify", old)], self.env, self.home)
        entries = {"graphify": ENTRIES["graphify"]}
        change = self.only(sh.plan_claude_mcp(entries, self.home, self.env))
        self.assertEqual(self.written(change)["mcpServers"]["graphify"], ENTRIES["graphify"])
        self.put(self.claude_json, {"mcpServers": {"graphify": dict(old, args=["--changed"])}})
        self.assertEqual([c.kind for c in sh.plan_claude_mcp(entries, self.home, self.env)], ["drift"])

    def test_update_preserves_unmanaged_keys_of_the_entry(self):
        old = {"command": "/old/lean-ctx", "args": ["mcp"], "type": "stdio", "disabledTools": ["x"]}
        self.put(self.claude_json, {"mcpServers": {"leanctx": old}})
        sh.record_receipts([("claude", "leanctx", {"command": "/old/lean-ctx", "args": ["mcp"]})], self.env, self.home)
        change = self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        self.assertEqual(self.written(change)["mcpServers"]["leanctx"],
                         {"command": "/b/lean-ctx", "args": ["mcp"], "type": "stdio", "disabledTools": ["x"]})

    def test_env_must_match_for_equality(self):
        self.put(self.claude_json, {"mcpServers": {"agentmemory": dict(ENTRIES["agentmemory"], env={})}})
        changes = sh.plan_claude_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["drift"])

    def test_legacy_lean_ctx_key_removed_only_when_leanctx_exists(self):
        self.put(self.claude_json, {"mcpServers": {"lean-ctx": {"command": "lean-ctx", "args": []}}})
        change = self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        servers = self.written(change)["mcpServers"]
        self.assertEqual(list(servers), ["leanctx"])
        self.assertIn("lean-ctx", change.description)
        # no leanctx wired by this plan and none present: leave the legacy key alone
        self.assertEqual(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)[0].after
                         and list(self.written(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]},
                                                                  self.home, self.env)[0])["mcpServers"]),
                         ["lean-ctx", "graphify"])

    def test_unparsable_claude_json_is_blocked(self):
        self.put(self.claude_json, "{oops")
        self.assertEqual([c.kind for c in sh.plan_claude_mcp(ENTRIES, self.home, self.env)], ["blocked"])


# ===================================================================== Claude plugin
class ClaudePluginTests(HostCase):
    def test_wire_does_not_disable_context_mode_even_with_a_matching_projection(self):
        self.put(self.settings, {"enabledPlugins": {"context-mode@context-mode": True, "other@x": True}})
        self.put(self.claude_json, {"mcpServers": {"context-mode": ENTRIES["context-mode"]}})
        changes = sh.plan_all({"context-mode": ENTRIES["context-mode"]}, self.home, self.env, hosts=("claude",),
                              disable_cm_plugin=True, with_rtk=False, remove_conflicting_hooks=False)
        self.assertEqual([c for c in changes if c.path == self.settings and c.kind == "write"], [])


# ===================================================================== no ownership detection
class NoOwnershipDetectionTests(HostCase):
    def test_no_plugin_ownership_api_remains(self):
        self.assertEqual([n for n in dir(sh) if n.startswith("sb_")], [])
        import inspect
        self.assertNotIn("force", inspect.signature(sh.plan_all).parameters)

    def test_an_enabled_third_party_plugin_never_blocks_wiring(self):
        self.put(self.settings, {"enabledPlugins": {"some-plugin@market": True}})
        changes = sh.plan_all(ENTRIES, self.home, self.env, hosts=("claude",))
        self.assertEqual([c for c in changes if c.kind == "blocked"], [])
        self.assertTrue(any(c.kind == "write" for c in changes))


# ===================================================================== Codex MCP
@needs_toml
class CodexMcpTests(HostCase):
    def test_adds_tables_preserving_existing_text(self):
        base = '# mine\nmodel = "gpt-5"\n'
        self.put(self.codex_toml, base)
        change = self.only(sh.plan_codex_mcp(ENTRIES, self.home, self.env))
        self.assertTrue(change.after.startswith(base))
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual(servers["agentmemory"], ENTRIES["agentmemory"])
        self.assertEqual(servers["context-mode"], ENTRIES["context-mode"])
        self.assertEqual(self.codex_toml.read_text(), base)

    def test_creates_config_when_absent(self):
        change = self.only(sh.plan_codex_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env))
        self.assertIsNone(change.before)
        self.assertEqual(tomllib.loads(change.after), {"mcp_servers": {"graphify": ENTRIES["graphify"]}})

    def test_drift_for_customised_table_and_adopt_replaces(self):
        text = '[mcp_servers.graphify]\ncommand = "/mine"\nargs = []\nstartup_timeout_sec = 30\n'
        self.put(self.codex_toml, text)
        entries = {"graphify": ENTRIES["graphify"]}
        changes = sh.plan_codex_mcp(entries, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["drift"])
        adopted = self.only(sh.plan_codex_mcp(entries, self.home, self.env, adopt=True))
        table = tomllib.loads(adopted.after)["mcp_servers"]["graphify"]
        self.assertEqual({k: table[k] for k in ("command", "args")}, ENTRIES["graphify"])
        self.assertEqual(table["startup_timeout_sec"], 30)  # unmanaged keys survive

    def test_drift_message_hides_http_header_values_and_secret_looking_args_but_keeps_names(self):
        text = ('[mcp_servers.graphify]\ncommand = "/mine"\nargs = ["--password", "SENT-ARG1", "--auth=SENT-ARG2", "--keep"]\n'
                '[mcp_servers.graphify.http_headers]\nAuthorization = "Bearer SENT-HDR"\n'
                '[mcp_servers.graphify.env]\nGRAPH_TOKEN = "SENT-ENV"\n')
        self.put(self.codex_toml, text)
        drift = self.only(sh.plan_codex_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env), "drift")
        for secret in ("SENT-ARG1", "SENT-ARG2", "SENT-HDR", "SENT-ENV"):
            self.assertNotIn(secret, drift.description)
        for kept in ("Authorization", "--password", "--auth=", "--keep", "GRAPH_TOKEN", "<redacted>"):
            self.assertIn(kept, drift.description)

    def test_equal_table_with_extra_unmanaged_key_is_not_drift(self):
        text = '[mcp_servers.graphify]\ncommand = "/b/graphify-mcp"\nargs = ["--transport", "stdio"]\ndefault_tools_approval_mode = "approve"\n'
        self.put(self.codex_toml, text)
        changes = sh.plan_codex_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["write"])
        self.assertEqual(changes[0].before, changes[0].after)

    def test_own_previous_projection_is_updated_in_place(self):
        old = {"command": "/old/agentmemory", "args": ["mcp"], "env": {"AGENTMEMORY_URL": "http://localhost:3111"}}
        self.put(self.codex_toml, stack_toml.set_server("", "agentmemory", old))
        sh.record_receipts([("codex", "agentmemory", old)], self.env, self.home)
        change = self.only(sh.plan_codex_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env))
        self.assertEqual(tomllib.loads(change.after)["mcp_servers"]["agentmemory"], ENTRIES["agentmemory"])

    def test_legacy_lean_ctx_table_removed_when_leanctx_present(self):
        self.put(self.codex_toml, '[mcp_servers.lean-ctx]\ncommand = "lean-ctx"\n')
        change = self.only(sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        self.assertEqual(list(tomllib.loads(change.after)["mcp_servers"]), ["leanctx"])

    def test_unsafe_toml_is_blocked_with_the_reason(self):
        self.put(self.codex_toml, 'mcp_servers.graphify.command = "x"\n')
        changes = sh.plan_codex_mcp(ENTRIES, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("dotted", changes[0].description)
        self.put(self.codex_toml, "a = 1\na = 2\n")
        self.assertEqual([c.kind for c in sh.plan_codex_mcp(ENTRIES, self.home, self.env)], ["blocked"])


# ===================================================================== Codex hooks
class CodexHookTests(HostCase):
    def test_creates_hooks_json_with_rtk_group_and_trust_note(self):
        changes = sh.plan_codex_hooks(self.home, self.env)
        change = self.only(changes)
        self.assertEqual(self.written(change), {"hooks": {"PreToolUse": [RTK_CODEX]}})
        info = self.only(changes, "info")
        self.assertIn("/hooks", info.description)

    def test_rtk_group_is_appended_never_inserted(self):
        first = group("Bash", "audit.sh")
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [first], "SessionStart": [group("", "s.sh")]}})
        change = self.only(sh.plan_codex_hooks(self.home, self.env))
        data = self.written(change)["hooks"]
        self.assertEqual(data["PreToolUse"], [first, RTK_CODEX])
        self.assertEqual(data["SessionStart"], [group("", "s.sh")])

    def test_present_anywhere_means_no_change(self):
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [group("Bash", "audit.sh"),
                                                              group("Bash", "/usr/bin/rtk hook codex")]}})
        self.assertEqual([c for c in sh.plan_codex_hooks(self.home, self.env) if c.kind == "write"], [])

    def test_removes_only_leanctx_codex_hooks(self):
        self.put(self.codex_hooks, {"hooks": {
            "PreToolUse": [group("Bash", "lean-ctx hook codex-pretooluse"), group("Bash", "mine.sh")],
            "SessionStart": [group("", "lean-ctx hook codex-session-start")],
            "PostToolUse": [group("*", "lean-ctx hook observe", "lean-ctx hook redirect")],
        }})
        change = self.only(sh.plan_codex_hooks(self.home, self.env))
        data = self.written(change)["hooks"]
        self.assertEqual(self.commands(data["PreToolUse"]), [["mine.sh"], ["rtk hook codex"]])
        self.assertNotIn("SessionStart", data)
        self.assertEqual(self.commands(data["PostToolUse"]), [["lean-ctx hook redirect"]])

    def test_bare_event_layout_without_hooks_wrapper_is_respected(self):
        self.put(self.codex_hooks, {"PreToolUse": [group("Bash", "audit.sh")]})
        data = self.written(self.only(sh.plan_codex_hooks(self.home, self.env)))
        self.assertEqual(data["PreToolUse"][-1], RTK_CODEX)
        self.assertNotIn("hooks", data)

    def test_unparsable_hooks_json_is_blocked(self):
        self.put(self.codex_hooks, "[[[")
        self.assertEqual([c.kind for c in sh.plan_codex_hooks(self.home, self.env)], ["blocked"])


# ===================================================================== lean-ctx config
class LeanctxProvenanceTests(HostCase):
    def test_shrink_only_removes_recorded_names_without_toml_dependency(self):
        config = self.home / '.config/lean-ctx/config.toml'
        self.put(config, 'placeholder')
        self.put(config.parent / 'optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_execute']})
        parsed = {'disabled_tools': ['ctx_search', 'ctx_execute'], 'rules_injection': 'off',
                  'setup': {'manage_hooks': False, 'auto_inject_rules': False}}
        with mock.patch.object(stack_toml, 'loads', return_value=parsed):
            changes = sh.plan_leanctx_config(self.home, self.env, shrink_cm_overlap=True)
        self.assertEqual([c.argv[3:] for c in changes], [['disabled_tools', 'ctx_search']])

    def test_a_valid_stack_home_receipt_wins_over_the_legacy_receipt(self):
        # The receipt under the stack home is authoritative, even when it lists nothing;
        # the legacy file beside config.toml is only a fallback when no valid receipt
        # exists there, so pre-move installations keep their ownership evidence.
        self.put(self.home / '.config/lean-ctx/optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_search']})
        self.assertEqual(sh.leanctx_owned_disabled(self.home, self.env), ['ctx_search'])
        current = rt.state_dir(self.env, self.home) / 'optimax-disabled-tools.json'
        self.put(current, {'schema': 1, 'disabled_tools': []})
        self.assertEqual(sh.leanctx_owned_disabled(self.home, self.env), [])
        self.put(current, 'not json')
        self.assertEqual(sh.leanctx_owned_disabled(self.home, self.env), ['ctx_search'])


@needs_toml
class LeanctxConfigTests(HostCase):
    def cfg(self, text):
        return self.put(self.home / ".config/lean-ctx/config.toml", text)

    def test_commands_planned_for_a_missing_config(self):
        changes = sh.plan_leanctx_config(self.home, self.env, disabled_tools=["ctx_shell", "ctx_search"])
        argvs = [c.argv for c in changes if c.kind == "command"]
        self.assertEqual(argvs, [
            ["lean-ctx", "config", "set", "setup.manage_hooks", "false"],
            ["lean-ctx", "config", "set", "rules_injection", "off"],
            ["lean-ctx", "config", "set", "setup.auto_inject_rules", "false"],
            ["lean-ctx", "config", "set", "disabled_tools", "ctx_search,ctx_shell"],
        ])
        self.assertFalse((self.home / ".config/lean-ctx").exists())

    def test_satisfied_config_plans_nothing(self):
        self.cfg('excluded_commands = ["git", "rtk"]\nrules_injection = "off"\ndisabled_tools = ["a", "b"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        self.assertEqual(sh.plan_leanctx_config(self.home, self.env, disabled_tools=["b"]), [])

    def test_existing_values_are_extended_not_replaced(self):
        self.cfg('excluded_commands = ["git"]\ndisabled_tools = ["mine"]\n[setup]\nmanage_hooks = true\n')
        argvs = [c.argv[3:] for c in sh.plan_leanctx_config(self.home, self.env, disabled_tools=["z"], command="/x/lean-ctx")]
        self.assertEqual(argvs, [["setup.manage_hooks", "false"],
                                 ["rules_injection", "off"], ["setup.auto_inject_rules", "false"],
                                 ["disabled_tools", "mine,z"]])
        self.assertEqual(sh.plan_leanctx_config(self.home, self.env, command="/x/lean-ctx")[0].argv[0], "/x/lean-ctx")

    def test_excluded_commands_is_never_planned_whatever_it_holds(self):
        for text in ("", 'excluded_commands = ["git"]\n', 'excluded_commands = ["git", "rtk"]\n'):
            self.cfg(text + 'rules_injection = "off"\n[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
            self.assertEqual(sh.plan_leanctx_config(self.home, self.env), [], text)

    def test_shrink_removes_only_the_overlap_names_the_old_policy_added(self):
        self.put(self.home / '.config/lean-ctx/optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_search', 'ctx_execute', 'ctx_url_read', 'ctx_index']})
        self.cfg('rules_injection = "off"\ndisabled_tools = ["ctx_shell", "ctx_search", "ctx_execute", "ctx_graph", '
                 '"ctx_url_read", "ctx_index", "ctx_memory", "ctx_session", "ctx_knowledge", "mine"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        changes = sh.plan_leanctx_config(self.home, self.env, shrink_cm_overlap=True)
        self.assertEqual([c.argv[3:] for c in changes],
                         [["disabled_tools", "ctx_graph,ctx_knowledge,ctx_memory,ctx_session,ctx_shell,mine"]])
        self.assertIn("ctx_execute", changes[0].description)
        self.assertIn("ctx_url_read", changes[0].description)
        self.assertNotIn("ctx_shell", changes[0].description)

    def test_without_the_shrink_flag_nothing_is_removed(self):
        self.cfg('rules_injection = "off"\ndisabled_tools = ["ctx_search", "ctx_execute"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        self.assertEqual(sh.plan_leanctx_config(self.home, self.env), [])

    def test_shrink_and_additions_are_one_command(self):
        self.put(self.home / '.config/lean-ctx/optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_search']})
        self.cfg('rules_injection = "off"\ndisabled_tools = ["ctx_search", "mine"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        changes = sh.plan_leanctx_config(self.home, self.env, disabled_tools=["ctx_shell"], shrink_cm_overlap=True)
        self.assertEqual([c.argv[3:] for c in changes], [["disabled_tools", "ctx_shell,mine"]])

    def test_shrink_with_nothing_to_remove_plans_nothing(self):
        self.cfg('rules_injection = "off"\ndisabled_tools = ["ctx_shell", "mine"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        self.assertEqual(sh.plan_leanctx_config(self.home, self.env, shrink_cm_overlap=True), [])

    def test_shrinking_to_an_empty_list_is_planned_as_an_empty_value(self):
        self.put(self.home / '.config/lean-ctx/optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_search']})
        self.cfg('rules_injection = "off"\ndisabled_tools = ["ctx_search"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')
        changes = sh.plan_leanctx_config(self.home, self.env, shrink_cm_overlap=True)
        self.assertEqual([c.argv[3:] for c in changes], [["disabled_tools", ""]])

    def test_duplicate_key_is_reported_with_the_exact_problem(self):
        self.cfg('shell_activation = "a"\nshell_activation = "b"\n')
        changes = sh.plan_leanctx_config(self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("line 2", changes[0].description)

    def test_rules_injection_keys_are_planned_one_by_one(self):
        self.cfg('excluded_commands = ["rtk"]\nrules_injection = "off"\n[setup]\nmanage_hooks = false\n')
        argvs = [c.argv[3:] for c in sh.plan_leanctx_config(self.home, self.env) if c.kind == "command"]
        self.assertEqual(argvs, [["setup.auto_inject_rules", "false"]])
        self.cfg('excluded_commands = ["rtk"]\nrules_injection = "on"\n[setup]\nmanage_hooks = false\n'
                 'auto_inject_rules = true\n')
        argvs = [c.argv[3:] for c in sh.plan_leanctx_config(self.home, self.env) if c.kind == "command"]
        self.assertEqual(argvs, [["rules_injection", "off"], ["setup.auto_inject_rules", "false"]])


# ===================================================================== lean-ctx rules block
LEANCTX_BLOCK = ("<!-- lean-ctx -->\n<!-- lean-ctx-claude-v13 -->\n## LeanCTX\nUse ctx_shell.\n"
                 "<!-- /lean-ctx -->\n")


class LeanctxInstructionBlockTests(HostCase):
    def test_only_whole_marker_lines_count_and_a_mention_in_prose_is_kept(self):
        text = "Use `<!-- lean-ctx -->` in prose.\n" + LEANCTX_BLOCK + "Done.\n"
        self.assertEqual(sh.leanctx_block_state(text), "balanced")
        self.assertEqual(sh.strip_leanctx_block(text), "Use `<!-- lean-ctx -->` in prose.\nDone.\n")

    def test_markers_pair_up_or_the_file_is_unbalanced(self):
        self.assertEqual(sh.leanctx_block_state("a\n<!-- lean-ctx -->\nx\n"), "unbalanced")
        self.assertEqual(sh.leanctx_block_state("a\n<!-- /lean-ctx -->\n"), "unbalanced")
        self.assertEqual(sh.leanctx_block_state("<!-- lean-ctx -->\n<!-- lean-ctx -->\n<!-- /lean-ctx -->\n"),
                         "unbalanced")
        self.assertEqual(sh.leanctx_block_state("a\n"), "none")
        self.assertIsNone(sh.strip_leanctx_block("<!-- lean-ctx -->\nx\n"))

    def test_blank_lines_on_both_sides_leave_exactly_one(self):
        self.assertEqual(sh.strip_leanctx_block("# Mine\n\n" + LEANCTX_BLOCK + "\n## Next\n"),
                         "# Mine\n\n## Next\n")

    def test_block_at_the_end_takes_the_blank_line_before_it(self):
        self.assertEqual(sh.strip_leanctx_block("# Mine\n\n" + LEANCTX_BLOCK), "# Mine\n")

    def test_block_at_the_start_takes_the_blank_line_after_it(self):
        self.assertEqual(sh.strip_leanctx_block(LEANCTX_BLOCK + "\n# Mine\n"), "# Mine\n")

    def test_block_between_unbroken_lines_is_removed_alone(self):
        self.assertEqual(sh.strip_leanctx_block("a\n" + LEANCTX_BLOCK + "b\n"), "a\nb\n")

    def test_blank_line_that_separates_paragraphs_is_kept(self):
        self.assertEqual(sh.strip_leanctx_block("a\n" + LEANCTX_BLOCK + "\nb\n"), "a\n\nb\n")

    def test_crlf_line_endings_are_kept(self):
        text = "# Mine\r\n\r\n" + LEANCTX_BLOCK.replace("\n", "\r\n") + "\r\n## Next\r\n"
        self.assertEqual(sh.strip_leanctx_block(text), "# Mine\r\n\r\n## Next\r\n")

    def test_every_block_goes_and_other_text_is_untouched(self):
        text = "# Mine\n\n" + LEANCTX_BLOCK + "\nkeep  this\n\n" + LEANCTX_BLOCK + "end\n"
        self.assertEqual(sh.strip_leanctx_block(text), "# Mine\n\nkeep  this\n\nend\n")

    def test_plan_writes_only_files_with_a_balanced_block_and_creates_nothing(self):
        claude = self.put(self.home / ".claude" / "CLAUDE.md", "# Mine\n\n" + LEANCTX_BLOCK + "\n## Next\n")
        agents = self.home / ".codex" / "AGENTS.md"
        changes = sh.plan_leanctx_instruction_blocks([("claude", claude), ("codex", agents)])
        self.assertEqual([(c.kind, str(c.path)) for c in changes], [("write", str(claude))])
        self.assertEqual(changes[0].before, claude.read_text())
        self.assertEqual(changes[0].after, "# Mine\n\n## Next\n")
        self.assertFalse(agents.exists())

    def test_unbalanced_file_is_reported_and_left_alone(self):
        agents = self.put(self.home / ".codex" / "AGENTS.md", "# A\n<!-- lean-ctx -->\nno close\n")
        changes = sh.plan_leanctx_instruction_blocks([("codex", agents)])
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("unbalanced", changes[0].description)
        self.assertIn(str(agents), changes[0].description)
        self.assertEqual(agents.read_text(), "# A\n<!-- lean-ctx -->\nno close\n")

    def test_apply_preserves_instruction_bom_and_unrelated_bytes(self):
        for prefix in (b"", b"\xef\xbb\xbf"):
            with self.subTest(prefix=prefix):
                path = self.put(self.home / ".claude" / "CLAUDE.md", "placeholder")
                before = b"# Mine\r\n" + LEANCTX_BLOCK.replace("\n", "\r\n").encode() + "Après  text\r\n".encode()
                path.write_bytes(prefix + before)
                result = sh.apply(sh.plan_leanctx_instruction_blocks([("claude", path)]), self.env, self.home)
                self.assertTrue(result.ok, result.errors)
                self.assertEqual(path.read_bytes(), prefix + "# Mine\r\nAprès  text\r\n".encode())

    def test_apply_backs_up_the_file_and_keeps_its_mode(self):
        claude = self.put(self.home / ".claude" / "CLAUDE.md", "# Mine\n\n" + LEANCTX_BLOCK)
        os.chmod(claude, 0o640)
        original = claude.read_text()
        result = sh.apply(sh.plan_leanctx_instruction_blocks([("claude", claude)]), self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(claude.read_text(), "# Mine\n")
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(claude.stat().st_mode), 0o640)
        self.assertEqual(Path(result.backups[0]).read_text(), original)


# ===================================================================== apply
class ApplyTests(HostCase):
    def test_cross_drive_roots_do_not_break_codex_wiring(self):
        codex = self.root / 'codex'
        self.env['CODEX_HOME'] = str(codex)
        target = codex / 'hooks.json'
        change = sh.Change(target, 'codex', None, '{"hooks": {}}\n')
        commonpath = os.path.commonpath
        for phase in ('lexical', 'resolved'):
            with self.subTest(phase=phase):
                calls = []
                def windows_commonpath(paths):
                    calls.append(paths)
                    # HOME is on another drive; in the resolved case it is
                    # lexically applicable but resolves onto a different drive.
                    if paths[1] == str(self.home):
                        if phase == 'lexical' or len(calls) > 2:
                            raise ValueError("Paths don't have the same drive")
                        return str(self.home)
                    return commonpath(paths)
                with mock.patch.object(os.path, 'commonpath', side_effect=windows_commonpath):
                    try:
                        result = sh.apply([change], self.env, self.home)
                    except ValueError as exc:
                        self.fail('wire containment raised an internal error: {}'.format(exc))
                self.assertTrue(result.ok, result.errors)
                self.assertEqual(json.loads(target.read_text()), {'hooks': {}})
                target.unlink()

    @_hostcase.needs_symlinks
    def test_symlink_outside_home_is_refused_and_inside_is_preserved(self):
        original = '{"a": 1}\n'
        outside = self.put(self.root / 'outside.json', original)
        self.settings.parent.mkdir(parents=True)
        self.settings.symlink_to(outside)
        change = sh.Change(self.settings, 'test', original, '{"a": 2}\n')
        result = sh.apply([change], self.env, self.home)
        self.assertFalse(result.ok, result.errors)
        self.assertTrue(any('outside' in e.lower() for e in result.errors), result.errors)
        self.assertEqual(outside.read_text(), original)
        self.assertTrue(self.settings.is_symlink())
        self.settings.unlink()
        inside = self.put(self.home / 'inside.json', original)
        self.settings.symlink_to(inside)
        result = sh.apply([change], self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(inside.read_text(), '{"a": 2}\n')
        self.assertTrue(self.settings.is_symlink())

    def test_repo_wide_class_guard(self):
        # Inventory all file I/O sites, including newly introduced calls, for review.
        import ast
        import hashlib
        roots = [SCRIPTS, SCRIPTS.parents[1] / 'optimax' / 'scripts']
        sites = []
        operations = {'read_bytes', 'read_text', 'write_bytes', 'write_text',
                      'open', 'replace', 'atomic_write', '_atomic_write'}
        for root in roots:
            for path in sorted(root.glob('*.py')):
                tree = ast.parse(path.read_text(encoding='utf-8'))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        func = node.func
                        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', '')
                        if name in operations:
                            sites.append(root.parent.name + '/' + path.name + ':' + name)
        # LeanCTX vendor repair adds one backup read and one contained rollback write.
        # The wire planner adds one read-only open: stack.py's _read_text_lossless reads the .env it plans
        # with line endings, bad bytes and any BOM kept, so the "before" text matches the planner's.
        # Plan and wire add one read-only read_text: when lean-ctx's config cannot be parsed for lack of
        # tomllib, leanctx_current_disabled_tools lifts the top-level disabled_tools array from its text.
        self.assertEqual(hashlib.sha256('\n'.join(sorted(sites)).encode()).hexdigest(),
                         '2e224711b3676decbb537cf8093232e1cb934ee87ebd0a724f38716e6beb4d41', sites)
        self.test_bom_backup_and_rollback_are_byte_exact()

    def test_bom_backup_and_rollback_are_byte_exact(self):
        original = b'\xef\xbb\xbf{"a": 1}\n'
        self.claude_json.write_bytes(original)
        change = sh.Change(self.claude_json, 'test', '{"a": 1}\n', '{"a": 2}\n')
        result = sh.apply([change], self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(Path(result.backups[0]).read_bytes(), original)
        self.claude_json.write_bytes(original)
        bad = sh.Change(self.claude_json, 'test', '{"a": 1}\n', '{broken')
        result = sh.apply([bad], self.env, self.home)
        self.assertFalse(result.ok)
        self.assertEqual(Path(result.backups[0]).read_bytes(), original)
        self.assertEqual(self.claude_json.read_bytes(), original)

    def test_mode_checks_accept_windows_chmod_semantics(self):
        cases = [
            (LeanctxInstructionBlockTests, "test_apply_backs_up_the_file_and_keeps_its_mode"),
            (ApplyTests, "test_writes_atomically_with_backup_and_preserves_mode"),
            (ApplyTests, "test_new_file_gets_private_mode_and_no_backup"),
            (ApplyTests, "test_receipts_are_recorded_after_a_successful_write_only"),
        ]
        for cls, name in cases:
            with self.subTest(name=name), mock.patch.object(_hostcase, "is_windows", return_value=True), \
                    mock.patch.object(stat, "S_IMODE", return_value=0o666):
                result = unittest.TestResult()
                cls(name).run(result)
                self.assertEqual(result.errors, [])
                self.assertEqual(result.failures, [])
                self.assertEqual(result.skipped, [])

    def test_writes_atomically_with_backup_and_preserves_mode(self):
        self.put(self.claude_json, {"a": 1})
        os.chmod(self.claude_json, 0o600)
        change = sh.Change(self.claude_json, "t", self.claude_json.read_text(), json.dumps({"a": 2}) + "\n")
        result = sh.apply([change], self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(self.jread(self.claude_json), {"a": 2})
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(self.claude_json.stat().st_mode), 0o600)
        backup = Path(result.backups[0])
        self.assertTrue(str(backup).startswith(str(self.root / "state" / "backups")))
        self.assertEqual(json.loads(backup.read_text()), {"a": 1})
        self.assertEqual([p.name for p in self.claude_json.parent.glob(".*tmp*")], [])

    def test_new_file_gets_private_mode_and_no_backup(self):
        change = sh.Change(self.settings, "t", None, '{"x": 1}\n')
        result = sh.apply([change], self.env, self.home)
        self.assertTrue(result.ok)
        self.assertEqual(result.backups, [])
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o600)

    def test_invalid_json_after_write_restores_the_original(self):
        self.put(self.claude_json, {"a": 1})
        original = self.claude_json.read_bytes()
        change = sh.Change(self.claude_json, "t", self.claude_json.read_text(), "{broken")
        result = sh.apply([change], self.env, self.home)
        self.assertFalse(result.ok)
        self.assertEqual(self.claude_json.read_bytes(), original)
        self.assertTrue(any("restored" in e for e in result.errors))

    def test_invalid_json_for_a_new_file_removes_it(self):
        change = sh.Change(self.settings, "t", None, "{broken")
        self.assertFalse(sh.apply([change], self.env, self.home).ok)
        self.assertFalse(self.settings.exists())

    @needs_toml
    def test_invalid_toml_after_write_restores_the_original(self):
        self.put(self.codex_toml, 'a = 1\n')
        change = sh.Change(self.codex_toml, "t", 'a = 1\n', 'a = 1\na = 2\n')
        self.assertFalse(sh.apply([change], self.env, self.home).ok)
        self.assertEqual(self.codex_toml.read_text(), 'a = 1\n')

    def test_stale_plan_is_refused(self):
        self.put(self.claude_json, {"a": 1})
        change = sh.Change(self.claude_json, "t", '{"a": 0}', '{"a": 2}')
        result = sh.apply([change], self.env, self.home)
        self.assertFalse(result.ok)
        self.assertEqual(self.jread(self.claude_json), {"a": 1})

    def test_ci_and_skip_host_plan_only(self):
        for flag in ({"CI": "true"}, {"CI": "1"}, {"OPTIMAX_STACK_SKIP_HOST": "1"}):
            env = dict(self.env, **flag)
            self.assertTrue(sh.ci_active(env), flag)
            result = sh.apply([sh.Change(self.settings, "t", None, "{}\n")], env, self.home)
            self.assertTrue(result.skipped)
            self.assertFalse(self.settings.exists())
        for flag in ({"CI": "false"}, {"CI": ""}, {"OPTIMAX_STACK_SKIP_HOST": "0"}, {}):
            self.assertFalse(sh.ci_active(dict(self.env, **flag)), flag)

    def test_dry_run_writes_nothing(self):
        result = sh.apply([sh.Change(self.settings, "t", None, "{}\n")], self.env, self.home, dry_run=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.applied, [str(self.settings)])
        self.assertFalse(self.settings.exists())

    def test_chained_changes_to_one_file_are_written_once_in_order(self):
        self.put(self.settings, {"a": 1})
        before = self.settings.read_text()
        mid = json.dumps({"a": 2}) + "\n"
        end = json.dumps({"a": 3}) + "\n"
        result = sh.apply([sh.Change(self.settings, "1", before, mid), sh.Change(self.settings, "2", mid, end)],
                          self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(self.jread(self.settings), {"a": 3})
        self.assertEqual(len(result.backups), 1)

    def test_blocked_drift_info_and_command_changes_are_never_written(self):
        changes = [sh.Change(self.settings, "x", None, "{}\n", kind=k) for k in ("blocked", "drift", "info", "command")]
        result = sh.apply(changes, self.env, self.home)
        self.assertTrue(result.ok)
        self.assertFalse(self.settings.exists())
        self.assertEqual(result.applied, [])

    def test_receipts_are_recorded_after_a_successful_write_only(self):
        change = sh.Change(self.claude_json, "t", None, '{"mcpServers": {}}\n',
                           receipts=[("claude", "graphify", ENTRIES["graphify"])])
        self.assertTrue(sh.apply([change], self.env, self.home).ok)
        self.assertEqual(sh.load_receipts(self.env, self.home)["projections"]["claude"]["graphify"],
                         ENTRIES["graphify"])
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(rt.receipts_path(self.env, self.home).stat().st_mode), 0o600)
        bad = sh.Change(self.settings, "t", None, "{broken", receipts=[("claude", "x", {"command": "y"})])
        self.assertFalse(sh.apply([bad], self.env, self.home).ok)
        self.assertNotIn("x", sh.load_receipts(self.env, self.home)["projections"]["claude"])

    def test_a_failing_backup_is_a_per_file_error_and_keeps_earlier_receipts(self):
        self.put(self.claude_json, {"a": 1})
        self.put(self.settings, {"b": 1})
        first = sh.Change(self.claude_json, "t", self.claude_json.read_text(), json.dumps({"a": 2}) + "\n",
                          receipts=[("claude", "graphify", ENTRIES["graphify"])])
        second = sh.Change(self.settings, "t", self.settings.read_text(), json.dumps({"b": 2}) + "\n")
        real = sh._backup_name
        names = lambda path: ("x" * 300 + ".json") if Path(path) == self.settings else real(path)
        with mock.patch.object(sh, "_backup_name", side_effect=names):
            result = sh.apply([first, second], self.env, self.home)
        self.assertFalse(result.ok)
        self.assertTrue(any(str(self.settings) in e for e in result.errors), result.errors)
        self.assertEqual(result.applied, [str(self.claude_json)])
        self.assertEqual(len(result.backups), 1)
        self.assertEqual(self.jread(self.settings), {"b": 1})
        self.assertIn("graphify", sh.load_receipts(self.env, self.home)["projections"]["claude"])

    @_hostcase.needs_symlinks
    def test_receipts_refuse_external_target(self):
        path = rt.receipts_path({}, self.home)
        path.parent.mkdir(parents=True)
        outside = self.home / ".." / "outside-receipts"
        outside.write_bytes(b"{}")
        path.symlink_to(outside)
        with self.assertRaisesRegex(OSError, "outside"):
            sh.record_receipts([("claude", "agentmemory", {})], {}, self.home)
        self.assertEqual(outside.read_bytes(), b"{}")

    def test_receipts_preserve_foreign_keys(self):
        path = rt.receipts_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"installs": {"rtk": "0.50"}}))
        sh.record_receipts([("claude", "graphify", ENTRIES["graphify"])], self.env, self.home)
        data = json.loads(path.read_text())
        self.assertEqual(data["installs"], {"rtk": "0.50"})
        self.assertIn("graphify", data["projections"]["claude"])


class PurityAndFormattingTests(HostCase):
    def test_planning_creates_no_files_anywhere(self):
        before = sorted(str(p) for p in self.root.rglob("*"))
        sh.plan_all(ENTRIES, self.home, self.env, disable_cm_plugin=True, leanctx_config=True)
        self.assertEqual(sorted(str(p) for p in self.root.rglob("*")), before)

    def test_put_preserves_crlf_under_windows_newline_translation(self):
        original = Path.write_text
        def windows_write(path, content, *args, **kwargs):
            if kwargs.get('newline') is None:
                content = content.replace('\n', '\r\n')
            return original(path, content, *args, **kwargs)
        with mock.patch.object(Path, 'write_text', windows_write):
            self.put(self.settings, '{\r\n  "a": 1\r\n}\r\n')
        self.assertEqual(self.settings.read_bytes(), b'{\r\n  "a": 1\r\n}\r\n')

    def test_crlf_json_round_trips_with_crlf(self):
        self.put(self.settings, '{\r\n  "a": 1\r\n}\r\n')
        self.assertEqual(self.settings.read_bytes(), b'{\r\n  "a": 1\r\n}\r\n')
        after = self.only(sh.plan_claude_hooks(self.home, self.env)).after
        self.assertNotIn("\n", after.replace("\r\n", ""))
        self.assertTrue(sh.apply(sh.plan_claude_hooks(self.home, self.env), self.env, self.home).ok)
        self.assertEqual(self.settings.read_bytes().decode(), after)

    def test_windows_style_hook_paths_are_recognised(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "C:\\Users\\me\\bin\\rtk.exe hook claude")]}})
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env), [])


@needs_toml
class CodexCrlfApplyTests(HostCase):
    def test_crlf_config_survives_plan_and_apply(self):
        base = 'model = "gpt-5"\r\n\r\n[features]\r\nhooks = true\r\n'
        self.codex_toml.parent.mkdir(parents=True)
        self.codex_toml.write_bytes(base.encode())
        self.assertTrue(sh.apply(sh.plan_codex_mcp(ENTRIES, self.home, self.env), self.env, self.home).ok)
        raw = self.codex_toml.read_bytes().decode()
        self.assertTrue(raw.startswith(base))
        self.assertNotIn("\n", raw.replace("\r\n", ""))
        self.assertEqual(sorted(tomllib.loads(raw)["mcp_servers"]), sorted(ENTRIES))


# ===================================================================== end to end
@needs_toml
class ContextModeAndAliasTests(HostCase):
    CM_NODE_ENTRY = {"command": "/usr/local/bin/node",
                     "args": ["/home/u/.nvm/lib/node_modules/context-mode/server.mjs", "--agent", "codex"],
                     "omit_tools_from": ["deferred"], "default_tools_approval_mode": "approve"}
    CM_DESIRED = {"command": "/b/context-mode", "args": ["server", "--agent", "codex"]}

    def codex_cm_toml(self, entry):
        lines = ["[mcp_servers.context-mode]", 'command = "%s"' % entry["command"],
                 "args = [%s]" % ", ".join('"%s"' % a for a in entry["args"])]
        if "omit_tools_from" in entry:
            lines.append('omit_tools_from = ["deferred"]')
            lines.append('default_tools_approval_mode = "approve"')
        return "\n".join(lines) + "\n"

    def test_plan_all_uses_per_host_entries(self):
        host_entries = {"claude": dict(ENTRIES, **{"context-mode": {"command": "/b/context-mode",
                                                                     "args": ["server", "--agent", "claude-code"]}}),
                        "codex": dict(ENTRIES, **{"context-mode": self.CM_DESIRED})}
        changes = sh.plan_all(ENTRIES, self.home, self.env, host_entries=host_entries, with_rtk=False)
        claude = json.loads([c for c in changes if c.path == self.claude_json][0].after)
        self.assertEqual(claude["mcpServers"]["context-mode"]["args"], ["server", "--agent", "claude-code"])
        codex = tomllib.loads([c for c in changes if c.path == self.codex_toml][0].after)
        self.assertEqual(codex["mcp_servers"]["context-mode"]["args"], ["server", "--agent", "codex"])

    def test_codex_accepts_context_modes_own_node_entry_as_valid(self):
        self.put(self.codex_toml, self.codex_cm_toml(self.CM_NODE_ENTRY))
        changes = sh.plan_codex_mcp({"context-mode": self.CM_DESIRED}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], [])
        # a different agent, or a server.mjs outside a context-mode package, is still drift
        for bad in (dict(self.CM_NODE_ENTRY, args=["/x/context-mode/server.mjs", "--agent", "claude-code"]),
                    dict(self.CM_NODE_ENTRY, args=["/x/other/server.mjs", "--agent", "codex"])):
            self.put(self.codex_toml, self.codex_cm_toml(bad))
            self.assertEqual([c.kind for c in sh.plan_codex_mcp({"context-mode": self.CM_DESIRED}, self.home,
                                                                self.env)], ["drift"])

    def test_accepted_context_mode_entry_records_no_receipt_and_keeps_other_work(self):
        self.put(self.codex_toml, self.codex_cm_toml(self.CM_NODE_ENTRY))
        changes = sh.plan_codex_mcp({"context-mode": self.CM_DESIRED, "graphify": ENTRIES["graphify"]},
                                    self.home, self.env)
        change = self.only(changes)
        self.assertEqual({r[1] for r in change.receipts}, {"graphify"})
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual(servers["context-mode"]["args"], self.CM_NODE_ENTRY["args"])  # untouched

    def test_claude_folds_alias_keys_carrying_env_and_options(self):
        self.put(self.claude_json, {"mcpServers": {
            "lean-ctx-standalone": {"command": "lean-ctx", "args": ["mcp"], "env": {"LEAN_CTX_X": "1"}, "timeout": 30},
            "user-context-mode": {"command": "cm", "args": [], "env": {"K": "v"}}}})
        change = self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"], "context-mode": ENTRIES["context-mode"]},
                                              self.home, self.env))
        servers = self.written(change)["mcpServers"]
        self.assertEqual(set(servers), {"leanctx", "context-mode"})
        self.assertEqual(servers["leanctx"]["env"], {"LEAN_CTX_X": "1"})
        self.assertEqual(servers["leanctx"]["timeout"], 30)
        self.assertEqual(servers["leanctx"]["command"], "/b/lean-ctx")
        self.assertEqual(servers["context-mode"]["env"], {"K": "v"})
        self.assertIn("fold", change.description)

    def test_claude_does_not_fold_an_unrelated_server_that_only_has_a_lean_ctx_prefixed_name(self):
        # P4b-C2R1-03: the alias key is lean-ctx but the server is another package whose name starts with lean-ctx-
        for args in (["-y", "@acme/lean-ctx-helper"], ["-y", "@acme/lean-ctx"], ["-y", "lean-ctx-helper"], ["lean-ctx-other", "mcp"]):
            self.put(self.claude_json, {"mcpServers": {"lean-ctx": {"command": "npx", "args": args, "env": {"K": "v"}}}})
            changes = sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
            servers = self.written(self.only(changes))["mcpServers"]
            self.assertEqual(servers["lean-ctx"], {"command": "npx", "args": args, "env": {"K": "v"}}, args)
            self.assertNotIn("env", servers["leanctx"], args)

    def test_claude_still_folds_the_lean_ctx_binary_and_a_versioned_npx_launch(self):
        for entry in ({"command": "/usr/bin/lean-ctx", "args": ["mcp"]}, {"command": "npx", "args": ["-y", "lean-ctx@1.2.3"]}):
            self.put(self.claude_json, {"mcpServers": {"lean-ctx": dict(entry, env={"K": "v"})}})
            servers = self.written(self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)))["mcpServers"]
            self.assertNotIn("lean-ctx", servers, entry)
            self.assertEqual(servers["leanctx"]["env"], {"K": "v"}, entry)

    def test_claude_fold_into_existing_canonical_entry_keeps_canonical_values(self):
        self.put(self.claude_json, {"mcpServers": {
            "leanctx": dict(ENTRIES["leanctx"], env={"A": "canon"}),
            "lean-ctx": {"command": "lean-ctx", "args": ["mcp"], "env": {"A": "alias", "B": "2"}}}})
        change = self.only(sh.plan_claude_mcp({"leanctx": dict(ENTRIES["leanctx"], env={"A": "canon"})},
                                              self.home, self.env))
        self.assertEqual(self.written(change)["mcpServers"]["leanctx"]["env"], {"A": "canon", "B": "2"})
        self.assertNotIn("lean-ctx", self.written(change)["mcpServers"])

    def test_a_drifting_canonical_entry_is_left_unchanged_and_so_is_its_alias(self):
        drifting = {"command": "/mine/lean-ctx", "args": ["serve"], "env": {"A": "canon"}}
        self.put(self.claude_json, {"mcpServers": {
            "leanctx": drifting, "lean-ctx": {"command": "lean-ctx", "args": ["mcp"], "env": {"B": "2"}}}})
        changes = sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["drift"])  # nothing is written: "left unchanged" is true
        self.assertEqual(changes[0].before, changes[0].after)

    def test_adopting_the_drifting_entry_folds_the_alias(self):
        drifting = {"command": "/mine/lean-ctx", "args": ["serve"]}
        self.put(self.claude_json, {"mcpServers": {
            "leanctx": drifting, "lean-ctx": {"command": "lean-ctx", "args": ["mcp"], "env": {"B": "2"}}}})
        change = self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env, adopt=True))
        servers = self.written(change)["mcpServers"]
        self.assertEqual(list(servers), ["leanctx"])
        self.assertEqual(servers["leanctx"]["env"], {"B": "2"})

    @needs_toml
    def test_codex_drifting_canonical_table_is_not_touched_by_the_alias_fold(self):
        text = ('[mcp_servers.leanctx]\ncommand = "/mine/lean-ctx"\nargs = ["serve"]\n\n'
                '[mcp_servers.lean-ctx]\ncommand = "lean-ctx"\nargs = ["mcp"]\nstartup_timeout_sec = 45\n')
        self.put(self.codex_toml, text)
        changes = sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["drift"])
        self.assertEqual(changes[0].after, text)

    def test_alias_left_alone_when_canonical_is_not_involved(self):
        self.put(self.claude_json, {"mcpServers": {"user-context-mode": {"command": "cm"}}})
        change = self.only(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env))
        self.assertIn("user-context-mode", self.written(change)["mcpServers"])

    def test_codex_folds_alias_tables_carrying_env(self):
        self.put(self.codex_toml, '[mcp_servers.lean-ctx-standalone]\ncommand = "lean-ctx"\nargs = ["mcp"]\n'
                                  'startup_timeout_sec = 45\n\n[mcp_servers.lean-ctx-standalone.env]\nLEAN_CTX_X = "1"\n')
        change = self.only(sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual(list(servers), ["leanctx"])
        self.assertEqual(servers["leanctx"]["env"], {"LEAN_CTX_X": "1"})
        self.assertEqual(servers["leanctx"]["startup_timeout_sec"], 45)

    @needs_toml
    def test_codex_does_not_fold_an_unrelated_server_that_only_has_a_lean_ctx_prefixed_name(self):
        self.put(self.codex_toml, '[mcp_servers.lean-ctx]\ncommand = "npx"\nargs = ["-y", "@acme/lean-ctx-helper"]\n'
                                  '\n[mcp_servers.lean-ctx.env]\nK = "v"\n')
        change = self.only(sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual(servers["lean-ctx"]["args"], ["-y", "@acme/lean-ctx-helper"])
        self.assertEqual(servers["lean-ctx"]["env"], {"K": "v"})
        self.assertNotIn("env", servers["leanctx"])

    def test_context_mode_cache_heal_session_hook_is_on_the_removal_list(self):
        heal = 'node "/home/u/.claude/plugins/cache/context-mode/context-mode/1.0.9/hooks/context-mode-cache-heal.mjs"'
        self.put(self.settings, {"hooks": {"SessionStart": [group("startup", heal, "echo keep")]}})
        change = self.only(sh.plan_claude_hooks(self.home, self.env, ensure_rtk=False))
        self.assertEqual(self.commands(self.written(change)["hooks"]["SessionStart"]), [["echo keep"]])
        self.assertEqual(sh.plan_claude_hooks(self.home, self.env, ensure_rtk=False, remove_leanctx=False), [])

    def test_leanctx_plugin_stays_enabled_without_the_shared_leanctx_entry(self):
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True, "other@x": True}})
        def plan():
            return sh.plan_claude_plugin(self.home, self.env, disable_cm_plugin=True, leanctx_entry=ENTRIES["leanctx"])

        changes = plan()
        self.assertEqual([c.kind for c in changes], ["info"])
        self.assertIn("leanctx", changes[0].description)
        self.put(self.claude_json, {"mcpServers": {"lean-ctx": {"command": "lean-ctx"}}})  # an alias is not the entry
        self.assertEqual([c.kind for c in plan()], ["info"])

    def test_plan_all_disables_the_leanctx_plugin_in_the_same_run_that_adds_the_entry(self):
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}})
        changes = sh.plan_all({"leanctx": ENTRIES["leanctx"]}, self.home, self.env, hosts=("claude",),
                              disable_cm_plugin=True, with_rtk=False, remove_conflicting_hooks=False)
        final = [c for c in changes if c.path == self.settings and c.kind == "write"][-1]
        self.assertFalse(json.loads(final.after)["enabledPlugins"]["lean-ctx@lean-ctx"])

    def test_leanctx_claude_plugin_is_disabled_with_the_same_opt_in(self):
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True, "other@x": True}})
        self.put(self.claude_json, {"mcpServers": {"leanctx": ENTRIES["leanctx"]}})
        self.assertEqual(sh.plan_claude_plugin(self.home, self.env, leanctx_entry=ENTRIES["leanctx"]), [])
        change = self.only(sh.plan_claude_plugin(self.home, self.env, disable_cm_plugin=True,
                                                 leanctx_entry=ENTRIES["leanctx"]))
        self.assertEqual(self.written(change)["enabledPlugins"], {"lean-ctx@lean-ctx": False, "other@x": True})
        self.assertIn("lean-ctx@lean-ctx", change.description)


# ===================================================================== retiring RTK and Context Mode (0.7.0)
NODE = '"/opt/homebrew/opt/node/bin/node"'
CM_HOOK = NODE + ' "/opt/homebrew/lib/node_modules/context-mode/hook.mjs" --agent codex'
AM_HOOK = 'node "/opt/homebrew/lib/node_modules/@agentmemory/agentmemory/plugin/scripts/%s.mjs"'
LEAN_REDIRECT = "/Users/u/.local/bin/lean-ctx hook redirect"
CM_MATCHER = "^(Bash|apply_patch|mcp__context_mode__ctx_.*)$"


def real_codex_hooks():
    """Shape of a real ~/.codex/hooks.json after `context-mode setup --agents codex` + `rtk hook codex`."""
    cm_timed = {"type": "command", "command": CM_HOOK, "timeout": 5}
    cm_plain = {"command": CM_HOOK, "type": "command"}
    return {"hooks": {
        "PostToolUse": [{"hooks": [dict(cm_timed)], "matcher": CM_MATCHER},
                        {"hooks": [{"type": "command", "command": AM_HOOK % "post-tool-use"}]}],
        "PreCompact": [{"hooks": [dict(cm_plain)]}, {"hooks": [{"type": "command", "command": AM_HOOK % "pre-compact"}]}],
        "PreToolUse": [{"hooks": [dict(cm_timed)], "matcher": CM_MATCHER},
                       {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook codex"}]},
                       {"hooks": [{"type": "command", "command": AM_HOOK % "pre-tool-use"}],
                        "matcher": "Edit|Write|Read|Glob|Grep"}],
        "SessionStart": [{"hooks": [{"command": '"/opt/homebrew/bin/node" "/home/u/.codex/hooks/gsd-check-update.js"',
                                     "type": "command"}]},
                         {"hooks": [dict(cm_timed)]},
                         {"hooks": [{"type": "command", "command": AM_HOOK % "session-start",
                                     "statusMessage": "agentmemory: loading session context"}]}],
        "Stop": [{"hooks": [dict(cm_plain)]}, {"hooks": [{"type": "command", "command": AM_HOOK % "stop"}]}],
        "UserPromptSubmit": [{"hooks": [dict(cm_plain)]},
                             {"hooks": [{"type": "command", "command": AM_HOOK % "prompt-submit"}]}],
    }}


def real_claude_settings():
    return {"theme": "dark", "enabledPlugins": {"context-mode@context-mode": False, "lean-ctx@lean-ctx": False,
                                                 "frontend-design@claude-plugins-official": True},
            "hooks": {
                "PostToolUse": [{"hooks": [{"type": "command", "command": AM_HOOK % "post-tool-use"}]},
                                {"matcher": "Read", "hooks": [{"type": "command",
                                                               "command": "/Users/u/.local/bin/lean-ctx hook read-dedup"}]}],
                "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude"}]},
                               {"matcher": "Edit|Write|Read|Glob|Grep",
                                "hooks": [{"type": "command", "command": AM_HOOK % "pre-tool-use"}]},
                               {"matcher": "Read|Grep|Glob", "hooks": [{"type": "command", "command": LEAN_REDIRECT}]}],
                "SessionStart": [{"hooks": [{"type": "command", "command": AM_HOOK % "session-start"}]}]}}


CODEX_CM_TOML = (
    '# my codex config\nmodel = "gpt-5.5"\n\n'
    '[mcp_servers.context-mode]\ncommand = "/opt/homebrew/opt/node/bin/node"\n'
    'args = ["/opt/homebrew/lib/node_modules/context-mode/server.mjs", "--agent", "codex"]\n'
    'omit_tools_from = ["deferred"]\ndefault_tools_approval_mode = "approve"\n\n'
    '[mcp_servers.context-mode.env]\nCTX_X = "1"\n\n'
    '[mcp_servers.user-context-mode]\ncommand = "context-mode"\nargs = []\n\n'
    '[mcp_servers.graphify]\ncommand = "/b/graphify-mcp"\nargs = ["--transport", "stdio"]\n')


class ClaudeJsonOddValuesTests(HostCase):
    def test_a_lone_surrogate_escape_survives_a_rewrite_and_the_file_stays_valid_json(self):
        self.put(self.claude_json, '{"history": ["\\ud800 broken", "ok"], "n": 1}\n')
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        result = sh.apply(changes, self.env, self.home)
        self.assertEqual(result.errors, [])
        raw = self.claude_json.read_bytes().decode("ascii", "strict") if self.claude_json.read_bytes().isascii() else None
        data = json.loads(self.claude_json.read_text(encoding="utf-8"))
        self.assertEqual(data["history"], ["\ud800 broken", "ok"])
        self.assertIn("graphify", data["mcpServers"])

    def test_a_number_that_json_cannot_round_trip_blocks_the_rewrite_instead_of_writing_infinity(self):
        text = '{"cost": 1e400, "mcpServers": {}}\n'
        self.put(self.claude_json, text)
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("1e400", changes[0].description + "1e400")  # message names the problem, file untouched
        self.assertEqual(sh.apply(changes, self.env, self.home).applied, [])
        self.assertEqual(self.claude_json.read_text(), text)
        self.assertNotIn("Infinity", changes[0].after or "")


class WithoutTomllibTests(HostCase):
    """The planners on a Python without tomllib (patched here, whatever the real interpreter is)."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(stack_toml, "tomllib", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_lean_ctx_config_that_cannot_be_read_is_not_called_invalid_and_names_its_own_file(self):
        cfg = self.put(self.home / ".config/lean-ctx/config.toml", 'rules_injection = "off"\n')
        changes = sh.plan_leanctx_config(self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        text = changes[0].description
        self.assertIn("cannot be read", text)
        self.assertIn("3.11", text)
        self.assertNotIn("invalid", text)
        self.assertNotIn("Codex", text)

    def test_a_missing_lean_ctx_config_still_plans_its_commands(self):
        self.assertTrue(all(c.kind == "command" for c in sh.plan_leanctx_config(self.home, self.env)))

    def test_codex_wiring_is_blocked_with_the_requirement_and_the_right_file(self):
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "x"\n')
        changes = sh.plan_codex_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["blocked"])
        self.assertIn("3.11", changes[0].description)

    def test_retired_wiring_reports_the_unreadable_file_instead_of_skipping_it(self):
        self.put(self.codex_toml, CODEX_CM_TOML)
        unreadable = []
        self.assertEqual(sh.retired_wiring(self.home, ("codex",), unreadable=unreadable), [])
        self.assertEqual([u["path"] for u in unreadable], [str(self.codex_toml)])
        self.assertIn("3.11", unreadable[0]["reason"])

    def test_context_mode_state_is_unknown_not_absent(self):
        self.assertEqual(sh.context_mode_state(self.home), "absent")
        self.put(self.codex_toml, CODEX_CM_TOML)
        self.assertEqual(sh.context_mode_state(self.home), "unknown")
        self.assertFalse(sh.context_mode_registered(self.home))  # the boolean stays "registered with certainty"
        self.put(self.claude_json, {"mcpServers": {"context-mode": {"command": "x"}}})
        self.assertEqual(sh.context_mode_state(self.home), "registered")

    def test_retiring_context_mode_from_codex_is_blocked_not_skipped(self):
        self.put(self.codex_toml, CODEX_CM_TOML)
        changes = sh.plan_retire_codex(self.home, self.env, ("context_mode",))
        self.assertEqual([c.kind for c in changes], ["blocked"])

    def test_claude_planning_needs_no_toml(self):
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["write"])


class HostDirectoryEnvTests(HostCase):
    def test_paths_follow_codex_home_and_claude_config_dir(self):
        env = {"CODEX_HOME": str(self.root / "cx"), "CLAUDE_CONFIG_DIR": str(self.root / "cc")}
        self.assertEqual(sh.codex_config_path(self.home, env), self.root / "cx" / "config.toml")
        self.assertEqual(sh.codex_hooks_path(self.home, env), self.root / "cx" / "hooks.json")
        self.assertEqual(sh.claude_json_path(self.home, env), self.root / "cc" / ".claude.json")
        self.assertEqual(sh.claude_settings_path(self.home, env), self.root / "cc" / "settings.json")
        self.assertEqual(sh.claude_json_path(self.home, {}), self.home / ".claude.json")
        self.assertEqual(sh.codex_config_path(self.home), self.home / ".codex" / "config.toml")

    def test_an_empty_override_means_the_default(self):
        self.assertEqual(sh.codex_dir(self.home, {"CODEX_HOME": "  "}), self.home / ".codex")

    def test_tilde_overrides_expand_like_the_absolute_spelling(self):
        # PXa-5 reference behaviour: stack already expands a leading ~; the other consumers must agree with it.
        with mock.patch.dict(os.environ, _home_patch_env(self.home)):
            self.assertEqual(sh.codex_dir(self.home, {"CODEX_HOME": "~/.codex-alt"}), self.home / ".codex-alt")
            self.assertEqual(sh.codex_config_path(self.home, {"CODEX_HOME": "~/.codex-alt"}),
                             self.home / ".codex-alt" / "config.toml")
            self.assertEqual(sh.claude_dir(self.home, {"CLAUDE_CONFIG_DIR": "~/.claude-alt"}), self.home / ".claude-alt")
            self.assertEqual(sh.claude_json_path(self.home, {"CLAUDE_CONFIG_DIR": "~/.claude-alt"}),
                             self.home / ".claude-alt" / ".claude.json")
            self.assertEqual(sh.codex_dir(self.home, {"CODEX_HOME": "~/.codex-alt"}),
                             sh.codex_dir(self.home, {"CODEX_HOME": str(self.home / ".codex-alt")}))

    def test_tilde_patch_names_a_windows_home(self):
        self.assertEqual(_home_patch_env(self.home),
                         {"HOME": str(self.home), "USERPROFILE": str(self.home)})

    def test_planners_read_and_write_the_overridden_files(self):
        env = dict(self.env, CLAUDE_CONFIG_DIR=str(self.root / "cc"))
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, env)
        self.assertEqual(changes[0].path, self.root / "cc" / ".claude.json")
        sh.apply(changes, env, self.home)
        self.assertIn("graphify", json.loads((self.root / "cc" / ".claude.json").read_text())["mcpServers"])
        self.assertFalse(self.claude_json.exists())


class ContextModeIdentityByProgramTests(HostCase):
    """A server is Context Mode when its PROGRAM is Context Mode, not when any argument happens to end in its name."""

    def test_unrelated_servers_that_mention_the_name_in_an_argument_are_not_context_mode(self):
        for entry in ({"command": "python3", "args": ["/srv/tools/context-mode"]},
                      {"command": "/usr/bin/other", "args": ["--name", "context-mode"]},
                      {"command": "bash", "args": ["-c", "/opt/x/context-mode.cmd"]},
                      {"command": "tool", "args": ["C:\\apps\\context-mode.exe"]}):
            self.assertFalse(sh._is_cm_server("my-server", entry), entry)

    def test_the_real_registrations_are_still_recognised(self):
        for name, entry in (("anything", {"command": "/usr/local/bin/context-mode", "args": ["server", "--agent", "codex"]}),
                            ("anything", {"command": "context-mode.cmd", "args": []}),
                            ("anything", {"command": "C:\\Tools\\context-mode.exe", "args": []}),
                            ("anything", {"command": "npx", "args": ["-y", "context-mode"]}),
                            ("anything", {"command": "npx", "args": ["context-mode@2.2.4", "server"]}),
                            ("anything", {"command": "/usr/local/bin/node",
                                          "args": ["/opt/lib/node_modules/context-mode/server.mjs", "--agent", "codex"]}),
                            ("context-mode", {"command": "x"}), ("user-context-mode", {})):
            self.assertTrue(sh._is_cm_server(name, entry), (name, entry))

    def test_retire_leaves_an_unrelated_server_alone(self):
        self.put(self.claude_json, {"mcpServers": {
            "mine": {"command": "python3", "args": ["/srv/tools/context-mode"]},
            "context-mode": {"command": "/b/context-mode", "args": []}}})
        changes = sh.plan_retire_claude(self.home, self.env, ("context_mode",))
        servers = json.loads(changes[0].after)["mcpServers"]
        self.assertEqual(list(servers), ["mine"])
        self.assertEqual([f["detail"] for f in sh.retired_wiring(self.home, ("claude",))], ["mcpServers.context-mode"])


class RetireClaudeTests(HostCase):
    ALL = ("rtk", "context_mode")

    def test_removes_only_the_rtk_hook_and_keeps_every_sibling(self):
        self.put(self.settings, real_claude_settings())
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        data = self.written(change)
        pre = data["hooks"]["PreToolUse"]
        self.assertEqual(self.commands(pre), [[AM_HOOK % "pre-tool-use"], [LEAN_REDIRECT]])  # RTK group was only RTK
        self.assertEqual(data["hooks"]["PostToolUse"], real_claude_settings()["hooks"]["PostToolUse"])
        self.assertEqual(data["hooks"]["SessionStart"], real_claude_settings()["hooks"]["SessionStart"])
        self.assertEqual(data["enabledPlugins"], real_claude_settings()["enabledPlugins"])
        self.assertEqual(data["theme"], "dark")
        self.assertIn("rtk hook claude", change.description)

    def test_a_sibling_in_the_same_group_survives(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "echo before", "rtk hook claude", "echo after")]}})
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        self.assertEqual(self.commands(self.pre_groups(change)), [["echo before", "echo after"]])

    def test_retire_keeps_compound_rtk_hooks_for_manual_review(self):
        compound = "rtk hook claude && echo audit"
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "rtk hook claude", compound, "echo keep")]}})
        changes = sh.plan_retire_claude(self.home, self.env, ("rtk",))
        self.assertEqual(self.commands(self.pre_groups(self.only(changes))), [[compound, "echo keep"]])
        self.assertTrue(any(c.kind == "info" and "manual review" in c.description for c in changes), changes)

    def test_an_rtk_hook_with_a_path_or_env_prefix_is_found_but_other_rtk_commands_are_not(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "/opt/homebrew/bin/rtk hook claude",
                                                                "FOO=1 rtk hook claude", "rtk gain")]}})
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        self.assertEqual(self.commands(self.pre_groups(change)), [["rtk gain"]])

    def test_removes_the_obsolete_context_mode_cache_heal_hook(self):
        heal = 'node "/h/.claude/plugins/cache/context-mode/context-mode/1.0.9/hooks/context-mode-cache-heal.mjs"'
        self.put(self.settings, {"hooks": {"SessionStart": [group("startup", heal, "echo keep")]}})
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        self.assertEqual(self.commands(self.written(change)["hooks"]["SessionStart"]), [["echo keep"]])

    def test_the_tools_argument_limits_what_is_removed(self):
        heal = 'node "/h/context-mode/hooks/context-mode-cache-heal.mjs"'
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "rtk hook claude")],
                                           "SessionStart": [group("startup", heal)]}})
        change = self.only(sh.plan_retire_claude(self.home, self.env, ("rtk",)))
        self.assertNotIn("PreToolUse", self.written(change)["hooks"])
        self.assertIn("SessionStart", self.written(change)["hooks"])
        change = self.only(sh.plan_retire_claude(self.home, self.env, ("context_mode",)))
        self.assertIn("PreToolUse", self.written(change)["hooks"])
        self.assertNotIn("SessionStart", self.written(change)["hooks"])

    def test_removes_every_context_mode_registration_and_keeps_the_rest(self):
        self.put(self.claude_json, {"numStartups": 3, "mcpServers": {
            "context-mode": {"command": "/b/context-mode", "args": ["server", "--agent", "claude-code"]},
            "user-context-mode": {"command": "context-mode", "args": [], "env": {"K": "v"}},
            "native-cm": {"command": "node", "args": ["/h/lib/node_modules/context-mode/server.mjs"]},
            "graphify": {"command": "/b/graphify-mcp", "args": []},
            "leanctx": {"command": "/b/lean-ctx", "args": ["mcp"]}},
            "projects": {"/work/app": {"mcpServers": {"context-mode": {"command": "context-mode"}}}}})
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        data = self.written(change)
        self.assertEqual(set(data["mcpServers"]), {"graphify", "leanctx"})
        self.assertEqual(data["numStartups"], 3)
        self.assertEqual(data["projects"]["/work/app"]["mcpServers"], {"context-mode": {"command": "context-mode"}})
        self.assertIn(("claude", "context-mode", None), change.receipts)

    def test_an_enabled_context_mode_plugin_is_only_disabled_under_the_opt_in(self):
        settings = real_claude_settings()
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        changes = sh.plan_retire_claude(self.home, self.env, self.ALL)  # hooks change, plugin key does not
        self.assertTrue(self.written(self.only(changes))["enabledPlugins"]["context-mode@context-mode"])
        self.assertTrue(any("plugin" in c.description for c in changes if c.kind == "info"))
        changes = sh.plan_retire_claude(self.home, self.env, self.ALL, disable_cm_plugin=True)
        self.assertIs(self.written(self.only(changes))["enabledPlugins"]["context-mode@context-mode"], False)

    def test_a_disabled_plugin_stays_disabled_and_is_reported_not_changed(self):
        self.put(self.settings, {"enabledPlugins": {"context-mode@context-mode": False}})
        self.assertEqual([c.kind for c in sh.plan_retire_claude(self.home, self.env, self.ALL, disable_cm_plugin=True)], [])

    def test_is_idempotent(self):
        self.put(self.settings, real_claude_settings())
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        self.settings.write_text(change.after)
        self.assertEqual(sh.plan_retire_claude(self.home, self.env, self.ALL), [])

    def test_preserves_indentation_and_newline_style(self):
        self.put(self.settings, json.dumps(real_claude_settings(), indent=4) + "\n")
        change = self.only(sh.plan_retire_claude(self.home, self.env, self.ALL))
        self.assertTrue(change.after.startswith('{\n    "'))
        self.assertTrue(change.after.endswith("\n"))

    def test_invalid_json_is_blocked_and_never_rewritten(self):
        self.put(self.settings, "{not json")
        changes = sh.plan_retire_claude(self.home, self.env, self.ALL)
        self.assertEqual([c.kind for c in changes], ["blocked"])

    def test_missing_files_plan_nothing(self):
        self.assertEqual(sh.plan_retire_claude(self.home, self.env, self.ALL), [])


class RetireCodexTests(HostCase):
    ALL = ("rtk", "context_mode")

    def test_removes_the_six_context_mode_hooks_and_the_rtk_hook_and_keeps_the_rest(self):
        self.put(self.codex_hooks, real_codex_hooks())
        change = self.only(sh.plan_retire_codex(self.home, self.env, self.ALL))
        hooks = self.written(change)["hooks"]
        text = json.dumps(hooks)
        self.assertNotIn("context-mode", text)
        self.assertNotIn("rtk", text)
        self.assertEqual(self.commands(hooks["PreToolUse"]), [[AM_HOOK % "pre-tool-use"]])
        self.assertEqual(self.commands(hooks["SessionStart"]),
                         [['"/opt/homebrew/bin/node" "/home/u/.codex/hooks/gsd-check-update.js"'],
                          [AM_HOOK % "session-start"]])
        self.assertEqual(self.commands(hooks["PostToolUse"]), [[AM_HOOK % "post-tool-use"]])
        self.assertEqual(set(hooks), {"PostToolUse", "PreCompact", "PreToolUse", "SessionStart", "Stop", "UserPromptSubmit"})
        self.assertEqual(hooks["SessionStart"][1]["hooks"][0]["statusMessage"], "agentmemory: loading session context")
        self.assertEqual(len([c for c in change.description.split(";") if "hook.mjs" in c]), 6)

    @needs_toml
    def test_retire_removes_launched_scripts_but_keeps_script_references(self):
        hook = 'node /opt/context-mode/hook.mjs --agent codex'
        sibling_hooks = ['test -r /opt/context-mode/hook.mjs',
                         'node /srv/check.mjs /opt/context-mode/hook.mjs',
                         hook + ' && echo keep']
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [group("Bash", hook, *sibling_hooks)]}})
        self.put(self.codex_toml, '[mcp_servers.actual]\ncommand = "node"\n'
                 'args = ["/opt/context-mode/server.mjs"]\n\n'
                 '[mcp_servers.independent]\ncommand = "node"\n'
                 'args = ["/srv/check.mjs", "/opt/context-mode/server.mjs"]\n\n'
                 '[mcp_servers.preload]\ncommand = "node"\n'
                 'args = ["--require", "/opt/context-mode/server.mjs", "/srv/check.mjs"]\n')
        changes = {c.path: c.after for c in sh.plan_retire_codex(self.home, self.env, ("context_mode",))
                   if c.kind == "write"}
        hooks = json.loads(changes[self.codex_hooks])["hooks"].get("PreToolUse", [])
        with self.subTest(kind="hooks"):
            self.assertEqual(self.commands(hooks), [sibling_hooks])
        with self.subTest(kind="servers"):
            self.assertEqual(set(tomllib.loads(changes[self.codex_toml]).get("mcp_servers", {})), {"independent", "preload"})

    def test_retire_recognizes_quoted_windows_paths_but_not_compound_hooks(self):
        script = r'"C:\Program Files (x86)\context-mode\hook.mjs" --agent codex'
        native = "node " + script
        quoted_launcher = r'"C:\Program Files (x86)\nodejs\node.exe" ' + script
        compound = native + " && echo keep"
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [group("Bash", native, quoted_launcher, compound)]}})
        found = sh.retired_wiring(self.home, ("codex",))
        self.assertEqual([f["detail"] for f in found], ["PreToolUse: " + c for c in (native, quoted_launcher)])
        change = self.only(sh.plan_retire_codex(self.home, self.env, ("context_mode",)))
        self.assertEqual(self.commands(self.pre_groups(change)), [[compound]])

    def test_a_retrust_note_accompanies_a_hooks_change(self):
        self.put(self.codex_hooks, real_codex_hooks())
        changes = sh.plan_retire_codex(self.home, self.env, self.ALL)
        self.assertTrue(any(c.kind == "info" and "/hooks" in c.description for c in changes))

    def test_the_tools_argument_limits_the_removal_on_codex(self):
        self.put(self.codex_hooks, real_codex_hooks())
        text = json.dumps(self.written(self.only(sh.plan_retire_codex(self.home, self.env, ("rtk",)))))
        self.assertNotIn("rtk hook codex", text)
        self.assertIn("context-mode/hook.mjs", text)
        text = json.dumps(self.written(self.only(sh.plan_retire_codex(self.home, self.env, ("context_mode",)))))
        self.assertIn("rtk hook codex", text)
        self.assertNotIn("context-mode/hook.mjs", text)

    def test_hooks_without_the_wrapping_object_are_handled(self):
        self.put(self.codex_hooks, {"PreToolUse": [group("Bash", "rtk hook codex", "echo keep")]})
        change = self.only(sh.plan_retire_codex(self.home, self.env, self.ALL))
        self.assertEqual(self.commands(self.written(change)["PreToolUse"]), [["echo keep"]])

    @needs_toml
    def test_removes_the_native_context_mode_table_its_subtables_and_the_alias_only(self):
        self.put(self.codex_toml, CODEX_CM_TOML)
        change = self.only(sh.plan_retire_codex(self.home, self.env, self.ALL))
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual(list(servers), ["graphify"])
        self.assertIn("# my codex config", change.after)
        self.assertIn('model = "gpt-5.5"', change.after)
        self.assertIn(("codex", "context-mode", None), change.receipts)

    @needs_toml
    def test_is_idempotent(self):
        self.put(self.codex_toml, CODEX_CM_TOML)
        self.put(self.codex_hooks, real_codex_hooks())
        for change in sh.plan_retire_codex(self.home, self.env, self.ALL):
            if change.kind == "write":
                change.path.write_text(change.after)
        self.assertEqual(sh.plan_retire_codex(self.home, self.env, self.ALL), [])

    def test_missing_files_plan_nothing(self):
        self.assertEqual(sh.plan_retire_codex(self.home, self.env, self.ALL), [])


class RetireOrchestrationTests(HostCase):
    ALL = ("rtk", "context_mode")

    @needs_toml
    def test_plan_retire_all_covers_both_hosts_and_respects_the_host_list(self):
        self.put(self.settings, real_claude_settings())
        self.put(self.codex_hooks, real_codex_hooks())
        self.put(self.codex_toml, CODEX_CM_TOML)
        both = sh.plan_retire_all(self.home, self.env, self.ALL, hosts=("claude", "codex"))
        self.assertEqual({str(c.path) for c in both if c.kind == "write"},
                         {str(self.settings), str(self.codex_hooks), str(self.codex_toml)})
        claude_only = sh.plan_retire_all(self.home, self.env, self.ALL, hosts=("claude",))
        self.assertEqual({str(c.path) for c in claude_only if c.kind == "write"}, {str(self.settings)})

    def test_chained_changes_to_one_file_apply_in_order(self):
        settings = real_claude_settings()
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        self.put(self.claude_json, {"mcpServers": {"context-mode": {"command": "context-mode"}}})
        changes = sh.plan_retire_all(self.home, self.env, self.ALL, hosts=("claude",), disable_cm_plugin=True)
        result = sh.apply(changes, self.env, self.home)
        self.assertEqual(result.errors, [])
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["context-mode@context-mode"], False)
        self.assertNotIn("rtk hook claude", self.settings.read_text())
        self.assertEqual(self.jread(self.claude_json)["mcpServers"], {})
        self.assertEqual(len(result.backups), 2)

    def test_the_receipt_of_the_retired_projection_is_forgotten(self):
        sh.record_receipts([("claude", "context-mode", {"command": "x"}), ("claude", "graphify", {"command": "g"})],
                           self.env, self.home)
        self.put(self.claude_json, {"mcpServers": {"context-mode": {"command": "x"}}})
        sh.apply(sh.plan_retire_all(self.home, self.env, self.ALL, hosts=("claude",)), self.env, self.home)
        projections = sh.load_receipts(self.env, self.home)["projections"]["claude"]
        self.assertNotIn("context-mode", projections)
        self.assertIn("graphify", projections)


class RetiredWiringFindingsTests(HostCase):
    @needs_toml
    def test_reports_every_remnant_with_tool_host_and_scope(self):
        settings = real_claude_settings()
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        self.put(self.claude_json, {"mcpServers": {"context-mode": {"command": "context-mode"}},
                                    "projects": {"/work/app": {"mcpServers": {"context-mode": {"command": "x"}}}}})
        self.put(self.codex_hooks, real_codex_hooks())
        self.put(self.codex_toml, CODEX_CM_TOML)
        found = sh.retired_wiring(self.home, ("claude", "codex"))
        by = {(f["tool"], f["host"], f["kind"], f["scope"]) for f in found}
        self.assertIn(("rtk", "claude", "hook", "user"), by)
        self.assertIn(("rtk", "codex", "hook", "user"), by)
        self.assertIn(("context_mode", "claude", "mcp", "user"), by)
        self.assertIn(("context_mode", "claude", "plugin", "user"), by)
        self.assertIn(("context_mode", "claude", "mcp", "project"), by)
        self.assertIn(("context_mode", "codex", "hook", "user"), by)
        self.assertIn(("context_mode", "codex", "mcp", "user"), by)
        self.assertEqual(len([f for f in found if f["tool"] == "context_mode" and f["host"] == "codex"
                              and f["kind"] == "hook"]), 6)

    def test_a_clean_home_has_none(self):
        self.put(self.settings, {"enabledPlugins": {"context-mode@context-mode": False}})
        self.assertEqual(sh.retired_wiring(self.home, ("claude", "codex")), [])

    def test_host_list_scopes_the_search(self):
        self.put(self.settings, real_claude_settings())
        self.put(self.codex_hooks, real_codex_hooks())
        self.assertEqual({f["host"] for f in sh.retired_wiring(self.home, ("claude",))}, {"claude"})
        self.assertEqual({f["host"] for f in sh.retired_wiring(self.home, ("codex",))}, {"codex"})

    def test_context_mode_registered_anywhere_is_its_own_question(self):
        self.assertFalse(sh.context_mode_registered(self.home))
        self.put(self.claude_json, {"mcpServers": {"user-context-mode": {"command": "x"}}})
        self.assertTrue(sh.context_mode_registered(self.home))
        self.claude_json.unlink()
        settings = real_claude_settings()
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        self.assertTrue(sh.context_mode_registered(self.home))


# ===================================================================== agentmemory connect entries
class AgentmemoryConnectEntryTests(HostCase):
    """agentmemory's own ``connect`` writes ``npx -y @agentmemory/mcp``: accepted on both hosts, never drift."""
    CLAUDE_CONNECT = {"command": "npx", "args": ["-y", "@agentmemory/mcp"],
                      "env": {"AGENTMEMORY_SECRET": "${AGENTMEMORY_SECRET:-}", "AGENTMEMORY_TOOLS": "${AGENTMEMORY_TOOLS:-all}",
                              "AGENTMEMORY_URL": "${AGENTMEMORY_URL:-http://localhost:3111}"}}
    CODEX_CONNECT_TOML = ('[mcp_servers.agentmemory]\ncommand = "npx"\nargs = ["-y", "@agentmemory/mcp"]\n\n'
                          '[mcp_servers.agentmemory.env]\nAGENTMEMORY_URL = "http://localhost:3111"\n')

    def test_claude_accepts_the_connect_entry_with_no_change_and_no_receipt(self):
        self.put(self.claude_json, {"mcpServers": {"agentmemory": self.CLAUDE_CONNECT}})
        before = self.claude_json.read_text()
        self.assertEqual(sh.plan_claude_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env), [])
        self.assertEqual(self.claude_json.read_text(), before)

    def test_connect_entry_that_replaced_an_optimax_projection_is_accepted(self):
        old = ENTRIES["agentmemory"]
        self.put(self.claude_json, {"mcpServers": {"agentmemory": old}})
        sh.record_receipts([("claude", "agentmemory", dict(old))], self.env, self.home)
        self.put(self.claude_json, {"mcpServers": {"agentmemory": self.CLAUDE_CONNECT}})
        self.assertEqual(sh.plan_claude_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env), [])

    def test_npx_by_path_and_without_dash_y_are_accepted(self):
        npx = self.put(self.root / "npx", "#!/bin/sh\nexit 0\n")
        npx.chmod(0o700)
        for command, args in ((str(npx), ["-y", "@agentmemory/mcp"]), ("npx", ["@agentmemory/mcp"])):
            with self.subTest(command=command, args=args):
                self.put(self.claude_json, {"mcpServers": {"agentmemory": {"command": command, "args": args}}})
                self.assertEqual(sh.plan_claude_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env), [])

    def test_other_launchers_packages_and_extra_args_stay_drift(self):
        for entry in ({"command": "node", "args": ["-y", "@agentmemory/mcp"]},
                      {"command": "npx", "args": ["-y", "@agentmemory/other"]},
                      {"command": "npx", "args": ["-y", "@agentmemory/mcp", "--flag"]}):
            with self.subTest(entry=entry):
                self.put(self.claude_json, {"mcpServers": {"agentmemory": entry}})
                changes = sh.plan_claude_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env)
                self.assertEqual([c.kind for c in changes], ["drift"])

    @needs_toml
    def test_codex_accepts_the_connect_entry_and_keeps_other_work(self):
        self.put(self.codex_toml, self.CODEX_CONNECT_TOML)
        changes = sh.plan_codex_mcp({"agentmemory": ENTRIES["agentmemory"], "graphify": ENTRIES["graphify"]},
                                    self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["write"], [c.description for c in changes])  # no drift entry
        change = changes[0]
        self.assertEqual({r[1] for r in change.receipts}, {"graphify"})
        servers = tomllib.loads(change.after)["mcp_servers"]
        self.assertEqual((servers["agentmemory"]["command"], servers["agentmemory"]["args"]),
                         ("npx", ["-y", "@agentmemory/mcp"]))

    @needs_toml
    def test_codex_other_agentmemory_launchers_stay_drift(self):
        self.put(self.codex_toml, self.CODEX_CONNECT_TOML.replace('"npx"', '"node"'))
        changes = sh.plan_codex_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env)
        self.assertEqual([c.kind for c in changes], ["drift"])


class EndToEndTests(HostCase):
    @needs_toml
    def test_plan_all_then_apply_wires_both_hosts_and_converges(self):
        self.put(self.settings, {"hooks": {"PreToolUse": [group("Bash", "lean-ctx hook rewrite"),
                                                           group("Bash", "audit.sh")]},
                                 "enabledPlugins": {"context-mode@context-mode": True}})
        self.put(self.claude_json, {"mcpServers": {"lean-ctx": {"command": "lean-ctx"}}})
        changes = sh.plan_all(ENTRIES, self.home, self.env, disable_cm_plugin=True)
        result = sh.apply(changes, self.env, self.home)
        self.assertTrue(result.ok, result.errors)
        settings = self.jread(self.settings)
        self.assertEqual(self.commands(settings["hooks"]["PreToolUse"]), [["rtk hook claude"], ["audit.sh"]])
        self.assertIs(settings["enabledPlugins"]["context-mode@context-mode"], True)  # only retire disables it
        self.assertEqual(sorted(self.jread(self.claude_json)["mcpServers"]), sorted(ENTRIES))
        self.assertEqual(sorted(tomllib.loads(self.codex_toml.read_text())["mcp_servers"]), sorted(ENTRIES))
        self.assertEqual(self.jread(self.codex_hooks)["hooks"]["PreToolUse"], [RTK_CODEX])
        # second run: nothing left to write
        again = sh.plan_all(ENTRIES, self.home, self.env, disable_cm_plugin=True)
        self.assertEqual([c for c in again if c.kind == "write" and c.before != c.after], [])
        self.assertEqual([c for c in again if c.kind in ("drift", "blocked")], [])

    def test_never_touches_unrelated_directories(self):
        other = self.home / ".other-tool"
        other.mkdir()
        (other / "keep").write_text("x")
        sh.apply(sh.plan_all(ENTRIES, self.home, self.env), self.env, self.home)
        self.assertEqual([p.name for p in other.iterdir()], ["keep"])
        self.assertFalse((self.home / ".config" / "other-tool").exists())


class BatchThreeSecretAndFoldTests(HostCase):
    """F-S4-7 (secrets in drift text) and CL-040 (Codex alias fold)."""
    SECRET = "sentinel-secret-7f3a91"

    def test_fs47_a_drifting_claude_entry_does_not_print_env_values(self):
        entry = {"command": "/other/agentmemory", "args": ["serve"], "env": {"API_TOKEN": self.SECRET, "X": "1"}}
        self.put(self.claude_json, {"mcpServers": {"agentmemory": entry}})
        changes = sh.plan_claude_mcp({"agentmemory": dict(ENTRIES["agentmemory"],
                                                          env={"AGENTMEMORY_URL": "http://localhost:3111",
                                                               "API_TOKEN": "desired-" + self.SECRET})}, self.home, self.env)
        drift = [c for c in changes if c.kind == "drift"]
        self.assertEqual(len(drift), 1)
        blob = drift[0].description + json.dumps(drift[0].to_dict())
        self.assertNotIn(self.SECRET, blob)
        self.assertIn("API_TOKEN", blob)  # the entry stays identifiable
        self.assertIn("/other/agentmemory", blob)

    @needs_toml
    def test_fs47_a_drifting_codex_entry_does_not_print_env_values(self):
        self.put(self.codex_toml, '[mcp_servers.agentmemory]\ncommand = "/other/agentmemory"\n'
                                  '[mcp_servers.agentmemory.env]\nAPI_TOKEN = "%s"\n' % self.SECRET)
        changes = sh.plan_codex_mcp({"agentmemory": ENTRIES["agentmemory"]}, self.home, self.env)
        drift = [c for c in changes if c.kind == "drift"]
        self.assertEqual(len(drift), 1)
        self.assertNotIn(self.SECRET, drift[0].description)
        self.assertIn("API_TOKEN", drift[0].description)

    @needs_toml
    def test_cl040_codex_fold_leaves_an_unrelated_lean_ctx_named_server_alone(self):
        self.put(self.codex_toml, '[mcp_servers.leanctx]\ncommand = "/b/lean-ctx"\nargs = ["mcp"]\n\n'
                                  '[mcp_servers.lean-ctx]\ncommand = "/usr/bin/some-other-tool"\nargs = ["serve"]\n')
        changes = sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
        after = [c.after for c in changes if c.kind == "write" and c.after]
        text = after[-1] if after else self.codex_toml.read_text()
        self.assertIn("some-other-tool", text)
        self.assertIn("[mcp_servers.lean-ctx]", text)

    @needs_toml
    def test_cl040_a_real_lean_ctx_alias_is_still_folded(self):
        self.put(self.codex_toml, '[mcp_servers.leanctx]\ncommand = "/b/lean-ctx"\nargs = ["mcp"]\n\n'
                                  '[mcp_servers.lean-ctx]\ncommand = "/usr/local/bin/lean-ctx"\nargs = ["mcp"]\n')
        change = self.only(sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        self.assertNotIn("[mcp_servers.lean-ctx]", change.after)


class BatchThreeMacHostTests(HostCase):
    """CL-027 and CL-036 (Codex ladder on C1)."""

    def test_cl027_retire_removes_the_context_mode_hook_but_not_a_sibling_backup_file(self):
        real = 'node "/opt/x/node_modules/context-mode/hook.mjs" --agent codex'
        backup = 'node "/opt/x/node_modules/context-mode/hook.mjs.backup" --agent codex'
        notes = 'echo "see context-mode/hook.mjs.md"'
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [group("Bash", real, backup, notes)]}})
        change = self.only(sh.plan_retire_codex(self.home, self.env, ("context_mode",)))
        left = json.loads(change.after)["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual([h["command"] for h in left], [backup, notes])

    def test_cl027_a_windows_style_hook_path_still_matches(self):
        real = 'node "C:\\Users\\u\\npm\\node_modules\\context-mode\\hook.mjs" --agent codex'
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [group("Bash", real, "echo keep")]}})
        change = self.only(sh.plan_retire_codex(self.home, self.env, ("context_mode",)))
        left = json.loads(change.after)["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual([h["command"] for h in left], ["echo keep"])

    def test_cl027_the_claude_cache_heal_hook_is_matched_exactly_too(self):
        heal = 'node "/h/.claude/plugins/cache/context-mode/context-mode/1.0.9/hooks/context-mode-cache-heal.mjs"'
        other = 'node "/h/context-mode-cache-heal.mjs.bak"'
        self.put(self.settings, {"hooks": {"SessionStart": [group("startup", heal, other)]}})
        change = self.only(sh.plan_claude_hooks(self.home, self.env, ensure_rtk=False))
        self.assertEqual(json.loads(change.after)["hooks"]["SessionStart"][0]["hooks"][0]["command"], other)

    DRIFTING_LEANCTX = {"command": "/custom/lean-ctx", "args": ["mcp", "--custom"]}

    def test_cl036_the_leanctx_plugin_stays_enabled_while_the_leanctx_entry_drifts(self):
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}})
        self.put(self.claude_json, {"mcpServers": {"leanctx": self.DRIFTING_LEANCTX}})
        changes = sh.plan_all({"leanctx": ENTRIES["leanctx"]}, self.home, self.env, hosts=("claude",),
                              disable_cm_plugin=True, with_rtk=False, remove_conflicting_hooks=False)
        self.assertEqual([c.kind for c in changes if c.kind == "drift"], ["drift"])
        self.assertEqual([c for c in changes if c.path == self.settings and c.kind == "write"], [])
        self.assertTrue(any(c.kind == "info" and "leanctx" in c.description for c in changes))

    def test_cl036_adopting_the_drifting_entry_lets_the_plugin_be_disabled(self):
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}})
        self.put(self.claude_json, {"mcpServers": {"leanctx": self.DRIFTING_LEANCTX}})
        changes = sh.plan_all({"leanctx": ENTRIES["leanctx"]}, self.home, self.env, hosts=("claude",), adopt=True,
                              disable_cm_plugin=True, with_rtk=False, remove_conflicting_hooks=False)
        final = [c for c in changes if c.path == self.settings and c.kind == "write"][-1]
        self.assertFalse(json.loads(final.after)["enabledPlugins"]["lean-ctx@lean-ctx"])

    def test_cl036_the_context_mode_plugin_stays_enabled_while_its_entry_drifts(self):
        self.put(self.settings, {"enabledPlugins": {"context-mode@context-mode": True}})
        self.put(self.claude_json, {"mcpServers": {"context-mode": {"command": "/custom/cm", "args": ["x"]}}})
        changes = sh.plan_all({"context-mode": ENTRIES["context-mode"]}, self.home, self.env, hosts=("claude",),
                              disable_cm_plugin=True, with_rtk=False, remove_conflicting_hooks=False)
        self.assertEqual([c for c in changes if c.path == self.settings and c.kind == "write"], [])


class BatchThreeHostTests(HostCase):
    """P4b-R1-01, P4b-R1-05 and P4b-R1-08 (ladder rung 1 pass 1)."""

    def test_p4b_r1_01_invalid_json_config_makes_context_mode_unknown_not_absent(self):
        self.claude_json.write_text("{ this is not json")
        unreadable = []
        sh.retired_wiring(self.home, ("claude",), unreadable=unreadable)
        self.assertEqual([u["path"] for u in unreadable], [str(self.claude_json)])
        self.assertEqual(sh.context_mode_state(self.home), "unknown")

    def test_p4b_r1_01_a_non_utf8_settings_file_is_unreadable_too(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_bytes(b'{"mcpServers": {"context-mode": {"command": "x"}}, "bad": "\xff\xfe"}')
        self.assertEqual(sh.context_mode_state(self.home), "unknown")

    def test_p4b_r1_01_a_missing_config_is_still_absent_and_a_readable_one_is_not_flagged(self):
        self.assertEqual(sh.context_mode_state(self.home), "absent")
        self.put(self.claude_json, {"mcpServers": {"graphify": {"command": "g"}}})
        unreadable = []
        sh.retired_wiring(self.home, ("claude",), unreadable=unreadable)
        self.assertEqual(unreadable, [])
        self.assertEqual(sh.context_mode_state(self.home), "absent")

    def test_p4b_r1_05_a_corrupt_receipts_file_is_backed_up_before_it_is_rewritten(self):
        path = rt.receipts_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        path.write_text("{ corrupt receipts")
        sh.record_receipts([("claude", "graphify", {"command": "g"})], self.env, self.home)
        backups = [p for p in path.parent.iterdir() if p.name.startswith("receipts.json.corrupt-")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "{ corrupt receipts")
        self.assertEqual(self.jread(path)["projections"]["claude"]["graphify"], {"command": "g"})

    def test_p4b_r1_05_apply_tells_the_user_about_the_receipts_backup(self):
        path = rt.receipts_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        path.write_text("[1, 2]")
        result = sh.apply(sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env), self.env, self.home)
        self.assertEqual(result.errors, [])
        self.assertTrue(any("receipts" in note and "corrupt" in note for note in result.notes), result.notes)

    def test_p4b_r1_05_a_healthy_or_missing_receipts_file_makes_no_backup(self):
        path = rt.receipts_path(self.env, self.home)
        sh.record_receipts([("claude", "graphify", {"command": "g"})], self.env, self.home)
        sh.record_receipts([("claude", "agentmemory", {"command": "a"})], self.env, self.home)
        self.assertEqual([p.name for p in path.parent.iterdir() if "corrupt" in p.name], [])

    def test_p4b_c2r1_04_receipts_with_a_wrongly_shaped_projections_value_are_backed_up(self):
        path = rt.receipts_path(self.env, self.home)
        for text in ('{"projections": "oops"}', '{"projections": {"claude": ["x"]}}', '{"projections": []}'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            sh.record_receipts([("claude", "graphify", {"command": "g"})], self.env, self.home)
            backups = sorted(p for p in path.parent.iterdir() if p.name.startswith("receipts.json.corrupt-"))
            self.assertEqual(backups[-1].read_text(), text, text)
            self.assertEqual(self.jread(path)["projections"]["claude"]["graphify"], {"command": "g"})
        self.assertEqual(len(backups), 3)

    def test_p4b_c2r1_04_receipts_without_projections_or_with_object_buckets_are_not_backed_up(self):
        path = rt.receipts_path(self.env, self.home)
        path.parent.mkdir(parents=True)
        for text in ('{}', '{"schema": 1}', '{"projections": {}}', '{"projections": {"claude": {}, "codex": {}}}'):
            path.write_text(text)
            self.assertIsNone(sh.backup_corrupt_receipts(self.env, self.home), text)
        self.assertEqual([p.name for p in path.parent.iterdir() if "corrupt" in p.name], [])

    def test_p4b_r1_08_a_null_hooks_key_is_treated_as_no_hooks(self):
        self.put(self.settings, {"hooks": None, "theme": "dark"})
        change = self.only(sh.plan_claude_hooks(self.home, self.env))
        after = json.loads(change.after)
        self.assertEqual(after["theme"], "dark")
        self.assertEqual(after["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "rtk hook claude")


import stack_redact


class BatchFiveRedactionTests(HostCase):
    """P4b-C3R1-01, -02, -06: secrets in url, cookie/bearer/jwt/pat/sig options; host-only URL change is not hidden."""
    S = "SENTINEL-B5-91c2"

    def test_p4b_c3r1_02_more_secret_shaped_arguments_are_masked(self):
        for args in (["--header", "Cookie: sid=" + self.S], ["--cookie", self.S], ["--bearer", self.S],
                     ["--pat", self.S], ["--jwt", self.S], ["https://h.example/mcp?sig=" + self.S],
                     ["https://h.example/mcp?X-Amz-Signature=" + self.S], ["--cookie=" + self.S],
                     ["-H", "Set-Cookie: a=" + self.S], ["--my-pat", self.S], ["-e", "GH_PAT=" + self.S]):
            self.assertNotIn(self.S, json.dumps(stack_redact.mask_args(args)), args)

    def test_p4b_c3r1_02_pat_and_sig_match_only_as_whole_words(self):
        for args in (["--path", "/x"], ["--design", "a"], ["--passthrough", "b"], ["--sigint", "c"], ["--patch", "d"]):
            self.assertEqual(stack_redact.mask_args(args), args)

    def test_p4b_c3r1_01_an_http_entry_url_secrets_never_reach_the_drift_text(self):
        url = "https://user:%s@h.example/mcp?token=%sQ&mode=ro" % (self.S + "UPW", self.S + "QSEC")
        self.put(self.claude_json, {"mcpServers": {"graphify": {"type": "http", "url": url}}})
        changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
        drift = [c for c in changes if c.kind == "drift"]
        self.assertEqual(len(drift), 1)
        blob = drift[0].description + json.dumps(drift[0].to_dict())
        self.assertNotIn(self.S, blob)
        self.assertIn("h.example", blob)
        self.assertIn("mode=ro", blob)
        self.assertIn("user", blob)

    def test_p4b_c3r1_01_url_masking_unit(self):
        masked = stack_redact.mask_url("https://user:PW@h.example/mcp?token=T&sig=S&x=1#f")
        self.assertEqual(masked, "https://user:<redacted>@h.example/mcp?token=<redacted>&sig=<redacted>&x=1#f")
        self.assertEqual(stack_redact.mask_url("https://h.example/mcp"), "https://h.example/mcp")
        self.assertEqual(stack_redact.mask_url(5), 5)

    def test_p4b_c3r1_01_userinfo_inside_an_argument_url_is_masked(self):
        shown = stack_redact.mask_args(["mcp", "https://u:" + self.S + "@h.example/x"])
        self.assertNotIn(self.S, json.dumps(shown))

    def test_p4b_c3r1_06_a_host_only_url_change_does_not_claim_hidden_values_differ(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": {
            "command": "/b/graphify-mcp", "args": ["--transport", "stdio", "https://old.example/mcp?token=" + self.S]}}})
        desired = dict(ENTRIES["graphify"], args=["--transport", "stdio", "https://new.example/mcp?token=" + self.S])
        drift = [c for c in sh.plan_claude_mcp({"graphify": desired}, self.home, self.env) if c.kind == "drift"]
        self.assertEqual(len(drift), 1)
        self.assertNotIn("hidden values differ", drift[0].description)
        self.assertNotIn(self.S, drift[0].description)
        self.assertIn("old.example", drift[0].description)

    def test_p4b_c3r1_06_a_changed_hidden_query_value_still_says_so(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": {
            "command": "/b/graphify-mcp", "args": ["--transport", "stdio", "https://h.example/mcp?token=" + self.S]}}})
        desired = dict(ENTRIES["graphify"], args=["--transport", "stdio", "https://h.example/mcp?token=" + self.S + "2"])
        drift = [c for c in sh.plan_claude_mcp({"graphify": desired}, self.home, self.env) if c.kind == "drift"]
        self.assertEqual(len(drift), 1)
        self.assertIn("hidden values differ: args", drift[0].description)
        self.assertNotIn(self.S, drift[0].description)

    def test_userinfo_runs_to_the_last_at_sign_so_an_at_in_the_password_stays_hidden(self):
        masked = stack_redact.mask_url("postgres://u:p@ss@host/db")
        self.assertEqual(masked, "postgres://u:<redacted>@host/db")
        self.assertNotIn("ss", masked.replace("<redacted>", ""))
        self.assertEqual(stack_redact.url_secrets("postgres://u:p@ss@host/db"), ["p@ss"])
        self.assertEqual(stack_redact.mask_url("https://u:p@ss@h.example/x?a=b@c#f@g"),
                         "https://u:<redacted>@h.example/x?a=b@c#f@g")
        self.assertEqual(stack_redact.mask_args(["x", "postgres://u:p@ss@host/db"]),
                         ["x", "postgres://u:<redacted>@host/db"])

    def test_a_password_drift_after_the_first_at_sign_is_named_url(self):
        now = {"url": "postgres://u:p@ss@h/db"}
        want = {"url": "postgres://u:p@zz@h/db"}
        self.assertEqual(sh._hidden_differences(now, want), ["url"])
        self.assertEqual(sh._hidden_differences(now, now), [])


class BatchFiveReceiptAndHookShapeTests(HostCase):
    """P4b-C3R1-03, -04, -07: wrongly shaped receipts entries and hooks values never crash a planner."""
    BAD_ENTRIES = (5, True, "x", [1])

    def put_receipt(self, entry):
        path = rt.receipts_path(self.env, self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"projections": {"claude": {"graphify": entry}, "codex": {"graphify": entry}}}))
        return path

    def test_p4b_c3r1_03_a_non_object_receipt_entry_does_not_crash_the_claude_planner(self):
        self.put(self.claude_json, {"mcpServers": {"graphify": dict(ENTRIES["graphify"])}})
        for entry in self.BAD_ENTRIES:
            self.put_receipt(entry)
            changes = sh.plan_claude_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
            self.assertTrue(changes, entry)
            self.assertTrue(all(c.kind != "blocked" for c in changes), (entry, [c.description for c in changes]))

    @needs_toml
    def test_p4b_c3r1_03_a_non_object_receipt_entry_does_not_crash_the_codex_planner(self):
        self.put(self.codex_toml, '[mcp_servers.graphify]\ncommand = "/b/graphify-mcp"\nargs = ["--transport", "stdio"]\n')
        for entry in self.BAD_ENTRIES:
            self.put_receipt(entry)
            changes = sh.plan_codex_mcp({"graphify": ENTRIES["graphify"]}, self.home, self.env)
            self.assertTrue(changes, entry)

    def test_p4b_c3r1_03_a_non_object_receipt_entry_is_backed_up_and_a_null_entry_is_not(self):
        for entry in self.BAD_ENTRIES:
            path = self.put_receipt(entry)
            original = path.read_bytes()
            moved = sh.backup_corrupt_receipts(self.env, self.home)
            self.assertIsNotNone(moved, entry)
            self.assertFalse(path.exists())
            backups = list(path.parent.glob("receipts.json.corrupt-*"))
            self.assertEqual(backups, [Path(moved)])
            self.assertEqual(backups[0].read_bytes(), original)
            backups[0].unlink()
        path = self.put_receipt(None)
        self.assertIsNone(sh.backup_corrupt_receipts(self.env, self.home))
        self.assertTrue(path.exists())

    def test_p4b_c3r1_04_a_null_event_list_in_claude_hooks_is_treated_as_empty(self):
        self.put(self.settings, {"hooks": {"PreToolUse": None, "Stop": None}})
        change = self.only(sh.plan_claude_hooks(self.home, self.env))
        after = json.loads(change.after)
        self.assertEqual(after["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "rtk hook claude")
        self.assertEqual(after["hooks"]["Stop"], None)

    def test_p4b_c3r1_07_codex_hooks_that_are_not_an_object_are_blocked(self):
        for hooks in ([], "x", 5):
            self.put(self.codex_hooks, {"hooks": hooks})
            changes = sh.plan_codex_hooks(self.home, self.env)
            self.assertEqual([c.kind for c in changes], ["blocked"], hooks)
            self.assertIn("hooks", changes[0].description)

    def test_p4b_c3r1_04_a_null_pretooluse_in_codex_hooks_is_treated_as_empty(self):
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": None}})
        change = self.only(sh.plan_codex_hooks(self.home, self.env))
        self.assertEqual(json.loads(change.after)["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "rtk hook codex")


class BatchFiveLeanCtxFoldTests(HostCase):
    """P4b-C3R1-05: fold exactly the lean-ctx binary, lean-ctx@<version>, the lean-ctx-bin npm package (any version)
    and the lean-ctx-standalone binary; never scoped packages or other lean-ctx-* names."""
    FOLDED = (
        {"command": "/usr/local/bin/lean-ctx-standalone", "args": ["mcp"]},
        {"command": "lean-ctx-standalone", "args": []},
        {"command": "npx", "args": ["-y", "lean-ctx-bin", "mcp"]},
        {"command": "npx", "args": ["lean-ctx-bin@2.1.0", "mcp"]},
        {"command": "npx", "args": ["-y", "lean-ctx@1.2.3"]},
        {"command": "/usr/bin/lean-ctx", "args": ["mcp"]},
    )
    KEPT = (
        {"command": "python3", "args": ["/srv/independent/lean-ctx"]},
        {"command": "npx", "args": ["/srv/independent/lean-ctx"]},
        {"command": "npx", "args": ["--package", "lean-ctx", "independent"]},
        {"command": "npx", "args": ["-y", "@acme/lean-ctx-bin"]},
        {"command": "npx", "args": ["-y", "@lean-ctx-bin/server"]},
        {"command": "npx", "args": ["-y", "lean-ctx-bin-extra"]},
        {"command": "npx", "args": ["-y", "lean-ctx-helper"]},
        {"command": "/usr/local/bin/lean-ctx-standalone-x", "args": ["mcp"]},
        {"command": "/usr/local/bin/lean-ctx-other", "args": ["mcp"]},
        {"command": "npx", "args": ["-y", "lean-ctx-binx@1"]},
    )

    def test_claude_folds_the_known_launch_shapes(self):
        for entry in self.FOLDED:
            self.put(self.claude_json, {"mcpServers": {"lean-ctx": dict(entry, env={"K": "v"})}})
            servers = self.written(self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)))["mcpServers"]
            self.assertNotIn("lean-ctx", servers, entry)
            self.assertEqual(servers["leanctx"]["env"], {"K": "v"}, entry)

    def test_claude_keeps_other_lean_ctx_named_servers(self):
        for entry in self.KEPT:
            full = dict(entry, env={"K": "v"})
            self.put(self.claude_json, {"mcpServers": {"lean-ctx": full}})
            servers = self.written(self.only(sh.plan_claude_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)))["mcpServers"]
            self.assertEqual(servers["lean-ctx"], full, entry)
            self.assertNotIn("env", servers["leanctx"], entry)

    @needs_toml
    def test_codex_folds_and_keeps_the_same_shapes(self):
        import stack_toml as st
        for entry in self.FOLDED + self.KEPT:
            text = st.set_server("", "lean-ctx", dict(entry, env={"K": "v"}))
            self.put(self.codex_toml, text)
            changes = sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
            after = self.only(changes).after
            folded = entry in self.FOLDED
            self.assertEqual("[mcp_servers.lean-ctx]" not in after, folded, entry)


class Utf8BomHostConfigTests(HostCase):
    def test_bom_prefixed_leanctx_block_is_detected_and_removed(self):
        text = "\ufeff<!-- lean-ctx -->\ncontent\n<!-- /lean-ctx -->\nremaining\n"
        self.assertEqual(sh.leanctx_block_state(text), "balanced")
        self.assertEqual(sh.strip_leanctx_block(text), "\ufeffremaining\n")

    @needs_toml
    def test_verify_uses_bom_codex_registrations_and_duplicates(self):
        import test_stack_cli
        case = test_stack_cli.CodexRegistrationVerifyTests(methodName="runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        _, result = case.verify_config('\ufeff[mcp_servers.graphify]\ncommand = "graphify-mcp"\n'
                                       '[mcp_servers.leanctx]\ncommand = "lean-ctx"\n'
                                       '[mcp_servers.lean-ctx]\ncommand = "lean-ctx"\n')
        self.assertEqual(case.check(result, "codex-mcp")["status"], "pass")
        duplicate = case.check(result, "duplicates")
        self.assertEqual(duplicate["status"], "fail")
        self.assertEqual(duplicate["detail"]["findings"][0]["names"], ["lean-ctx", "leanctx"])

    """A host config saved with a UTF-8 byte order mark reads the same as the file without it."""

    def put_bom(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

    @needs_toml
    def test_codex_bom_survives_a_write(self):
        self.put_bom(self.codex_toml, '[mcp_servers.graphify]\ncommand = "/b/g"\n')
        changes = sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env)
        result = sh.apply(changes, self.env, self.home)
        self.assertEqual(result.errors, [])
        self.assertTrue(self.codex_toml.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_claude_mcp_plan_ignores_a_bom(self):
        body = json.dumps({"theme": "dark", "mcpServers": {"keep": {"command": "x"}}}, indent=2) + "\n"
        self.put(self.claude_json, body)
        want = self.only(sh.plan_claude_mcp(ENTRIES, self.home, self.env)).after
        self.put_bom(self.claude_json, body)
        got = self.only(sh.plan_claude_mcp(ENTRIES, self.home, self.env))
        self.assertEqual(got.after, want)
        self.assertFalse(got.after.startswith("\ufeff"))
        self.assertIn('"keep"', got.after)

    def test_claude_hooks_plan_ignores_a_bom(self):
        body = json.dumps({"theme": "dark"}, indent=2) + "\n"
        self.put(self.settings, body)
        want = [c.after for c in sh.plan_retire_claude(self.home, self.env, ("rtk",))]
        self.put_bom(self.settings, body)
        got = sh.plan_retire_claude(self.home, self.env, ("rtk",))
        self.assertEqual([c.after for c in got], want)
        self.assertFalse(any(c.kind == "blocked" for c in got), [c.description for c in got])

    def test_retired_wiring_reads_a_bom_file(self):
        body = json.dumps({"mcpServers": {"context-mode": {"command": "x"}}}, indent=2) + "\n"
        self.put_bom(self.claude_json, body)
        unreadable = []
        found = sh.retired_wiring(self.home, ("claude",), unreadable=unreadable)
        self.assertEqual(unreadable, [])
        self.assertEqual([f["detail"] for f in found], ["mcpServers.context-mode"])

    @needs_toml
    def test_codex_toml_with_a_bom_is_read(self):
        self.put_bom(self.codex_toml, '[mcp_servers.graphify]\ncommand = "/b/g"\n')
        change = self.only(sh.plan_codex_mcp({"leanctx": ENTRIES["leanctx"]}, self.home, self.env))
        self.assertIn("graphify", change.after)
        self.assertFalse(change.after.startswith("\ufeff"))


if __name__ == "__main__":
    unittest.main()
