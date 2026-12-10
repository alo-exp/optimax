"""0.7.7: Graphify leaves the agent stack and becomes opt-in team knowledge built by CI.

Agents get no Graphify MCP server, skill file, CLAUDE.md registration, hook or routing line (measured: ~12k tokens
per request and no saving). `retire --tools graphify` removes what earlier Optimax versions wired, and
`knowledge` writes a CI workflow that builds the Graphify report and HTML for people, never for agents.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
from pathlib import Path
import sys
import unittest

from test_stack_cli import StackCase, needs_toml, tomllib  # noqa: F401  (StackCase holds no tests of its own)

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack  # noqa: E402
import stack_knowledge as kn  # noqa: E402
import stack_pins  # noqa: E402
import stack_runtime as rt  # noqa: E402

REGISTRATION = ("# graphify\n- **graphify** (`~/.claude/skills/graphify/SKILL.md`) - any input to knowledge graph. "
                "Trigger: `/graphify`\nWhen the user types `/graphify`, use the installed graphify skill or "
                "instructions before doing anything else.\n")
USER_RULES = "# My rules\n- keep this\n\n"
LATER_RULES = "\n# Later\n- keep this too\n"


class GraphifyIsNotAnAgentToolTests(StackCase):

    def test_graphify_is_retired_from_the_agent_stack(self):
        self.assertNotIn("graphify", rt.ACTIVE_TOOLS)
        self.assertIn("graphify", rt.RETIRED_TOOLS)
        self.assertNotIn("graphify", stack_pins.ALLOWED_TOOLS)  # `ensure` never auto-installs it

    def test_a_current_manifest_keeps_its_graphify_entry_under_retired(self):
        payload, _ = rt.plan_manifest(self.mf_env(), self.home)
        entry = {"command": str(self.bin / "graphify-mcp"), "args": ["--transport", "stdio"], "env": {},
                 "transport": "stdio", "capabilities": ["mcp"], "identity": {"name": "graphify", "package": "graphify"}}
        payload["tools"]["graphify"] = entry
        self.put(self.manifest, payload)
        planned, changed = rt.plan_manifest(self.mf_env(), self.home)
        self.assertTrue(changed)
        self.assertNotIn("graphify", planned["tools"])
        self.assertEqual(planned["retired"]["graphify"], entry)
        self.assertTrue(rt.validate(planned)["valid"], rt.validate(planned))

    def test_install_and_wire_refuse_graphify_and_name_the_retire_command(self):
        self.fake_tools()
        self.hosts()
        for command in ("install", "wire", "update"):
            code, result = self.js(command, "--tools", "graphify", "--yes")
            self.assertEqual(code, 2, (command, result))
            self.assertIn("retire --tools graphify", result["error"])

    def test_wire_all_writes_no_graphify_mcp_entry_and_runs_no_graphify_install(self):
        self.full_stack()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        self.assertNotIn("graphify", self.jread(self.claude_json).get("mcpServers", {}))
        self.assertFalse(list(self.home.glob(".graphify-installed-*")))  # the fake `graphify install` never ran
        self.assertFalse((self.proj / "graphify-index-built").exists())
        self.assertNotIn("graphify", json.dumps(result.get("items", [])).lower().replace("retire --tools graphify", ""))


class RetireGraphifyTests(StackCase):
    """What Optimax 0.7.6 and earlier wired for Graphify, then `retire --tools graphify`."""

    def wired(self):
        self.legacy_stack()  # graphify MCP entries in ~/.claude.json and config.toml, receipts, graphify consent
        claude_dir = self.home / ".claude"
        for host_dir in (claude_dir, self.home / ".codex"):
            skill = host_dir / "skills" / "graphify"
            self.put(skill / "SKILL.md", "---\nname: graphify\n---\n" + "x" * 5000)
            self.put(skill / "references" / "query.md", "query")
            self.put(skill / ".graphify_version", "0.9.126")
        self.put(claude_dir / "skills" / "mine" / "SKILL.md", "my own skill")
        self.claude_md = self.put(claude_dir / "CLAUDE.md", USER_RULES + REGISTRATION + LATER_RULES)

    def retire(self, *extra):
        return self.js("retire", "--tools", "graphify", "--yes", "--platform", "both", *extra)

    @needs_toml
    def test_removes_the_mcp_entries_skill_copies_and_registration_and_keeps_the_rest(self):
        self.wired()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertNotIn("graphify", self.jread(self.claude_json)["mcpServers"])
        self.assertIn("context-mode", self.jread(self.claude_json)["mcpServers"])  # not graphify's: stays
        self.assertNotIn("graphify", tomllib.loads(self.codex_toml.read_text()).get("mcp_servers", {}))
        for host_dir in (self.home / ".claude", self.home / ".codex"):
            self.assertFalse((host_dir / "skills" / "graphify").exists(), host_dir)
        self.assertEqual((self.home / ".claude" / "skills" / "mine" / "SKILL.md").read_text(), "my own skill")
        text = self.claude_md.read_text()
        self.assertNotIn("graphify", text)
        self.assertIn("- keep this\n", text)
        self.assertIn("# Later\n- keep this too", text)
        self.assertFalse(stack.si.granted("graphify", "wire", self.home, self.env))

    @needs_toml
    def test_every_removed_file_is_backed_up(self):
        self.wired()
        skill_text = (self.home / ".claude" / "skills" / "graphify" / "SKILL.md").read_bytes()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        backed = {Path(b).read_bytes() for b in result["backups"]}
        self.assertIn(skill_text, backed)
        self.assertIn((USER_RULES + REGISTRATION + LATER_RULES).encode(), backed)

    @needs_toml
    def test_without_yes_it_shows_the_plan_and_changes_nothing(self):
        self.wired()
        before = self.snapshot()
        code, result = self.js("retire", "--tools", "graphify", "--platform", "both")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)
        paths = {i["path"] for i in result["items"]}
        self.assertIn(str(self.claude_md), paths)
        self.assertIn(str(self.home / ".claude" / "skills" / "graphify" / "SKILL.md"), paths)

    def test_a_hand_written_graphify_section_and_a_foreign_skill_are_left_alone(self):
        self.hosts()
        self.put(self.home / ".claude" / "skills" / "graphify" / "SKILL.md", "someone else's skill, no version stamp")
        own = USER_RULES + "# graphify\nmy own notes about graphs\n"
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", own)
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertEqual(claude_md.read_text(), own)
        self.assertTrue((self.home / ".claude" / "skills" / "graphify" / "SKILL.md").exists())

    @needs_toml
    def test_verify_flags_leftover_graphify_wiring_until_it_is_retired(self):
        self.wired()
        result = self.js("verify", "--platform", "both")[1]
        check = self.check(result, "retired-wiring")
        self.assertEqual(check["status"], "fail", check)
        self.assertIn("graphify on claude", check["message"])
        self.assertIn("retire --tools rtk,context_mode,graphify", check["message"])
        self.assertEqual(self.retire()[0], 0)
        self.assertEqual(self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "both")[0], 0)
        result = self.js("verify", "--platform", "both")[1]
        self.assertEqual(self.check(result, "retired-wiring")["status"], "pass")


class KnowledgeWorkflowTests(StackCase):
    """`stack.py knowledge`: a CI workflow builds the Graphify report and HTML; agents never load any of it."""

    def setUp(self):
        super().setUp()
        self.workflow = self.proj / ".github" / "workflows" / kn.WORKFLOW_NAME

    def knowledge(self, *extra):
        return self.js("knowledge", "--project", str(self.proj), *extra)

    def test_without_yes_it_shows_the_plan_and_writes_nothing(self):
        code, result = self.knowledge()
        self.assertEqual(code, 2, result)
        self.assertFalse(self.workflow.exists())
        self.assertFalse((self.proj / ".ignore").exists())
        paths = {i["path"] for i in result["items"]}
        self.assertEqual(paths, {str(self.workflow), str(self.proj / ".ignore"), str(self.proj / ".gitignore")})

    def test_yes_writes_the_workflow_and_the_ignore_entries(self):
        self.put(self.proj / ".gitignore", "node_modules/\n")
        code, result = self.knowledge("--yes")
        self.assertEqual(code, 0, result)
        text = self.workflow.read_text()
        self.assertIn("graphifyy==%s" % kn.GRAPHIFY_VERSION, text)
        self.assertIn("graphify update .", text)
        self.assertIn("graphify extract .", text)  # the encouraged LLM path, used when a key secret is set
        self.assertIn("graphify export html", text)
        self.assertIn(kn.BRANCH, text)
        for forbidden in ("graphify install", "claude install", "codex install", "hook install", "mcp"):
            self.assertNotIn(forbidden, text)
        ignore = (self.proj / ".ignore").read_text().splitlines()
        self.assertIn(kn.LOCAL_DIR + "/", ignore)
        self.assertIn("graphify-out/", ignore)
        gitignore = (self.proj / ".gitignore").read_text()
        self.assertTrue(gitignore.startswith("node_modules/\n"))
        self.assertIn(kn.LOCAL_DIR + "/", gitignore.splitlines())

    def test_a_second_run_changes_nothing(self):
        self.assertEqual(self.knowledge("--yes")[0], 0)
        before = {p: p.read_bytes() for p in self.proj.rglob("*") if p.is_file()}
        code, result = self.knowledge("--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual({p: p.read_bytes() for p in self.proj.rglob("*") if p.is_file()}, before)
        self.assertIn("already", result["message"])

    def test_no_instruction_file_is_touched_unless_the_pointer_is_asked_for(self):
        claude_md = self.put(self.proj / "CLAUDE.md", "# Project\n")
        self.assertEqual(self.knowledge("--yes")[0], 0)
        self.assertEqual(claude_md.read_text(), "# Project\n")
        self.assertFalse((self.proj / "AGENTS.md").exists())

    def test_the_pointer_is_one_short_line_in_existing_instruction_files_only(self):
        claude_md = self.put(self.proj / "CLAUDE.md", "# Project\n")
        self.assertEqual(self.knowledge("--yes", "--pointer")[0], 0)
        added = claude_md.read_text().splitlines()[1:]
        self.assertEqual(added, [kn.POINTER_LINE])
        self.assertLessEqual(len(kn.POINTER_LINE), 200)
        self.assertNotIn("graph.json", kn.POINTER_LINE)
        self.assertFalse((self.proj / "AGENTS.md").exists())  # never created
        self.assertEqual(self.knowledge("--yes", "--pointer")[0], 0)
        self.assertEqual(claude_md.read_text().count(kn.POINTER_LINE), 1)

    def test_main_store_commits_to_a_folder_and_skips_ci(self):
        code, result = self.knowledge("--yes", "--store", "main")
        self.assertEqual(code, 0, result)
        text = self.workflow.read_text()
        self.assertIn(kn.MAIN_DIR, text)
        self.assertIn("[skip ci]", text)
        self.assertNotIn("--force", text)
        self.assertIn(kn.MAIN_DIR + "/", (self.proj / ".ignore").read_text().splitlines())

    def test_branch_store_replaces_one_commit_on_its_own_branch(self):
        self.assertEqual(self.knowledge("--yes")[0], 0)
        text = self.workflow.read_text()
        self.assertIn("--orphan", text)
        self.assertIn("refs/heads/%s" % kn.BRANCH, text)
        self.assertIn("contents: write", text)
        self.assertIn("graph.html", text)
        self.assertIn("GRAPH_REPORT.md", text)

    def test_the_trigger_is_the_named_default_branch(self):
        self.assertEqual(self.knowledge("--yes", "--branch", "trunk")[0], 0)
        self.assertIn("branches: [trunk]", self.workflow.read_text())

    def test_a_changed_workflow_is_never_overwritten(self):
        self.put(self.workflow, "name: mine\n")
        code, result = self.knowledge("--yes")
        self.assertEqual(code, 1, result)
        self.assertEqual(self.workflow.read_text(), "name: mine\n")
        self.assertIn(str(self.workflow), result["error"])

    def test_the_rendered_workflow_holds_no_secret_values_and_reads_keys_from_secrets_only(self):
        text = kn.render_workflow("main", "branch")
        for key in kn.LLM_KEYS:
            self.assertIn("${{ secrets.%s }}" % key, text)
        self.assertIn("persist-credentials", text)
        self.assertTrue(text.startswith("# Written by Optimax"))


if __name__ == "__main__":
    unittest.main()
