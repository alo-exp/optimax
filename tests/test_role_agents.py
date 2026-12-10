"""Checks for the Optimax role subagent definitions in agents/.

Stdlib only. The frontmatter parser is deliberately tiny: it reads the
block between the first two '---' lines and splits `key: value` pairs.
"""

import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = ROOT / "agents"

# An explicit tools allowlist drops every MCP tool it does not list (Claude Code sub-agents docs), so each role agent
# lists the context stack's own MCP servers (stack_runtime.MCP_NAMES, context-mode retired) and nothing wider: the
# user's other MCP servers stay out by design. Reviews run with agentmemory off, so reviewers do not list it.
STACK_MCP = {"mcp__leanctx__*", "mcp__agentmemory__*"}  # 0.7.7: Graphify left the agent stack
READ_MCP = {"mcp__leanctx__*"}
# 0.7.7 F1-6: executors run document-generation skills, research and start nested helpers (Skill, WebFetch, WebSearch,
# Agent); reviewers and the advisor research (WebFetch, WebSearch). The MCP exclusion above stays.
EXECUTOR_EXTRA = {"Skill", "WebFetch", "WebSearch", "Agent"}
RESEARCH = {"WebFetch", "WebSearch"}
EXPECTED_TOOLS = {
    "optimax-executor": {"Read", "Edit", "Write", "Grep", "Glob", "Bash"} | EXECUTOR_EXTRA | STACK_MCP,
    "optimax-reviewer": {"Read", "Grep", "Glob", "Bash"} | RESEARCH | READ_MCP,
    "optimax-advisor": {"Read", "Grep", "Glob"} | RESEARCH | READ_MCP,
    "optimax-executor-haiku": {"Read", "Edit", "Write", "Grep", "Glob", "Bash"} | EXECUTOR_EXTRA | STACK_MCP,
    "optimax-reviewer-haiku": {"Read", "Grep", "Glob", "Bash"} | RESEARCH | READ_MCP,
}
HAIKU_VARIANTS = {"optimax-executor-haiku": "optimax-executor", "optimax-reviewer-haiku": "optimax-reviewer"}
MAX_TURNS = "200"
COMPACT_WINDOW = {"standard": "150000", "haiku": "100000"}
MAX_DESCRIPTION = 120
MAX_BODY_LINES = 40
# Static operating rules every role agent body must state (matched case-insensitively, whitespace-collapsed).
BATCH_RULE = re.compile(r"batch[^.\n]*independent[^.\n]*read-only[^.\n]*(one|single) message")
IMAGE_RULE = re.compile(r"avoid[^.\n]*image[^.\n]*unless")
BACKGROUND_RULE = re.compile(r"over 4 minutes[^.\n]*background[^.\n]*poll[^.\n]*at most every 4 minutes")
OUTPUT_RULE = re.compile(r"(test|build)[^.\n]*output[^.\n]*to a file[^.\n]*tail")
TURN_BUDGET_RULE = re.compile(r"your brief states a turn budget \(or a work limit\); at about 80% of it, stop and write a "
                              r"handoff report")
FORBIDDEN_KEYS = {"model", "effort", "hooks", "mcpServers"}


def split_agent(text):
    """Return (frontmatter dict, body lines). Raises ValueError if malformed."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing opening ---")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise ValueError("missing closing ---") from exc
    frontmatter = {}
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        key, sep, value = raw.partition(":")
        if not sep:
            raise ValueError(f"unparseable frontmatter line: {raw!r}")
        frontmatter[key.strip()] = value.strip()
    return frontmatter, lines[end + 1:]


def load_agent(name):
    path = AGENTS_DIR / f"{name}.md"
    frontmatter, body = split_agent(path.read_text(encoding="utf-8"))
    tools = {t.strip() for t in frontmatter.get("tools", "").split(",") if t.strip()}
    return path, frontmatter, body, tools


class RoleAgentFilesTest(unittest.TestCase):
    def test_role_agent_files_exist(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                self.assertTrue((AGENTS_DIR / f"{name}.md").is_file())

    def test_name_matches_file_stem(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                self.assertEqual(frontmatter.get("name"), name)

    def test_description_present(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                self.assertTrue(frontmatter.get("description"))

    def test_tools_allowlist_is_exact(self):
        for name, expected in EXPECTED_TOOLS.items():
            with self.subTest(agent=name):
                _, _, _, tools = load_agent(name)
                self.assertEqual(tools, expected)

    def test_no_forbidden_frontmatter_keys(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                self.assertFalse(FORBIDDEN_KEYS & frontmatter.keys())

    def test_mcp_entries_name_only_the_stack_servers(self):
        sys.path.insert(0, str(ROOT / "skills/context-stack/scripts"))
        import stack_runtime
        # 0.7.7: Graphify is team knowledge, never an agent MCP server, so it is left out of the stack set by rule.
        servers = {"mcp__%s__*" % server for server in stack_runtime.MCP_NAMES.values()
                   if server not in ("context-mode", "graphify")}
        self.assertEqual(servers, STACK_MCP)
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, _, _, tools = load_agent(name)
                self.assertLessEqual({t for t in tools if t.startswith("mcp__")}, servers)

    def test_agents_without_bash_do_not_mention_running_commands(self):
        for name, tools in EXPECTED_TOOLS.items():
            if "Bash" in tools:
                continue
            with self.subTest(agent=name):
                _, _, body, _ = load_agent(name)
                self.assertNotIn("command", " ".join(body).lower())

    def test_the_help_pages_say_how_to_add_an_mcp_server_and_the_version_floor(self):
        page = (ROOT / "site/content/help/troubleshooting.md").read_text(encoding="utf-8")
        self.assertIn("a user-level agent file with the same name overrides the plugin's", page)
        self.assertIn("2.1.296 or later", page)

    def test_agent_files_role_agents_tests_and_release_list_agree(self):
        stems = {path.stem for path in AGENTS_DIR.glob("*.md")}
        sys.path.insert(0, str(ROOT / "skills/optimax/scripts"))
        import dispatch_guard
        spec = importlib.util.spec_from_file_location("role_agents_builder", ROOT / "build_release.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        self.assertEqual(stems, set(EXPECTED_TOOLS))
        self.assertEqual(stems, set(dispatch_guard._ROLE_AGENTS))
        self.assertEqual(stems, {Path(relative).stem for relative in builder.AGENT_FILES})

    def test_reviewer_and_advisor_are_read_only(self):
        for name in ("optimax-reviewer", "optimax-advisor"):
            with self.subTest(agent=name):
                _, _, _, tools = load_agent(name)
                self.assertFalse({"Edit", "Write"} & tools)

    def test_body_under_forty_lines(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, _, body, _ = load_agent(name)
                self.assertLessEqual(len(body), MAX_BODY_LINES)

    def test_every_role_agent_carries_max_turns(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                self.assertEqual(frontmatter.get("maxTurns"), MAX_TURNS)

    def test_every_role_agent_carries_its_auto_compact_window(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                kind = "haiku" if name in HAIKU_VARIANTS else "standard"
                self.assertEqual(frontmatter.get("autoCompactWindow"), COMPACT_WINDOW[kind])

    def test_description_is_at_most_120_characters(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, frontmatter, _, _ = load_agent(name)
                self.assertLessEqual(len(frontmatter.get("description", "")), MAX_DESCRIPTION)

    def test_body_states_the_static_operating_rules(self):
        for name, tools in EXPECTED_TOOLS.items():
            with self.subTest(agent=name):
                _, _, body, _ = load_agent(name)
                text = " ".join(" ".join(body).lower().split())
                self.assertRegex(text, BATCH_RULE)
                self.assertRegex(text, IMAGE_RULE)
                if "Bash" in tools:
                    self.assertRegex(text, BACKGROUND_RULE)
                    self.assertRegex(text, OUTPUT_RULE)

    def test_body_states_the_turn_budget_handoff_rule(self):
        for name in EXPECTED_TOOLS:
            with self.subTest(agent=name):
                _, _, body, _ = load_agent(name)
                text = " ".join(" ".join(body).lower().split())
                self.assertRegex(text, TURN_BUDGET_RULE)

    def test_haiku_variants_mirror_their_standard_agent(self):
        for variant, standard in HAIKU_VARIANTS.items():
            with self.subTest(agent=variant):
                _, _, variant_body, variant_tools = load_agent(variant)
                _, _, standard_body, standard_tools = load_agent(standard)
                self.assertEqual(variant_tools, standard_tools)
                self.assertTrue(standard_body)
                self.assertEqual(variant_body, standard_body)


if __name__ == "__main__":
    unittest.main()
