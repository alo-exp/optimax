"""Doc contracts for Optimax controller commands and dispatch-guard text.

These tests read documents only. They show what the docs say, not that a host follows it.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import ast
from collections import Counter
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/optimax/SKILL.md"
REFERENCES = sorted((ROOT / "skills/optimax/references").glob("*.md"))
OWNED_DOCS = [
    SKILL, *REFERENCES, ROOT / "README.md", ROOT / "INSTALL.md",
    *sorted((ROOT / "site/content").rglob("*.md")),
]
# `python3`, optional flags, then a path ending in /scripts/<name>.py. Dev commands such as
# `python3 -m unittest` name no script path, so they are exempt.
SCRIPT_CALL = re.compile(r'python3((?:\s+-\w+)*)\s+"?[^\s"]*/scripts/[\w.-]+\.py\b')
CODEX_KEYS = (
    "optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0",
    "optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0",
    "optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0",
    "optimax@alo-labs-codex:hooks/hooks.json:stop:0:0",
)


def normal(text):
    return re.sub(r"\s+", " ", text).lower()


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


STACK_MUTATING = ("install", "update", "wire", "repair", "retire")


def unguarded_stack_commands(text):
    """Mutating context-stack commands shown in code spans or fences with neither --yes nor --dry-run.

    Without a TTY, install, update, wire, repair and retire refuse unless --yes is given, so a shown
    command that has neither flag is refused when copied. Prose outside code spans is not scanned.
    """
    prose, fenced = text.split("```")[0::2], text.split("```")[1::2]
    segments = re.findall(r"`([^`\n]+)`", "\n".join(prose)) + [line for block in fenced for line in block.splitlines()]
    found = []
    for segment in segments:
        tokens = segment.split()
        for index, token in enumerate(tokens[:-1]):
            if token in STACK_MUTATING and tokens[index + 1].startswith("--"):
                if not {"--yes", "--dry-run"} & set(tokens):
                    found.append(segment.strip())
                break
    return found


GUARD_SCRIPT = "skills/optimax/scripts/dispatch_guard.py"
HOOK_SCRIPT = "skills/optimax/scripts/activation.py"


def code_seconds(relative, name):
    """A timing constant as the docs must quote it, read from the shipped script (never hard-coded here)."""
    match = re.search(rf"^{name} = ([\d.]+)", read(relative), re.M)
    if match is None:
        raise AssertionError(f"{relative} no longer defines {name}")
    return f"{float(match.group(1)):.1f}"


class PinSelectionDocTests(unittest.TestCase):
    def test_project_pin_selects_off_holder_exclusively(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertIn("a project pin naming a ledger that holds the session selects that ledger alone, even when it is off", text)


class ExecutionBoundaryDocTests(unittest.TestCase):
    def test_matcher_families_and_review_visibility_are_documented(self):
        matcher = json.loads(read("hooks/hooks.json"))["hooks"]["PreToolUse"][0]["matcher"]
        boundary = normal(read("skills/optimax/SKILL.md").split("The pure readiness/checkpoint helper", 1)[1].split("\n\n", 1)[0])
        for tool, label in (("Agent", "agent"), ("Task", "task"), ("SendMessage", "sendmessage"),
                            ("spawn_agent", "spawn_agent"), ("followup_task", "followup_task"),
                            ("send_message", "send_message"), ("mcp__agentmemory__search", "agentmemory"),
                            ("mcp__leanctx__read", "leanctx")):
            with self.subTest(tool=tool):
                self.assertRegex(tool, matcher)
                self.assertIn(label, boundary)
        for phrase in ("recognized review", "transcript", "unreadable", "allows", "compressed"):
            self.assertIn(phrase, boundary)
        self.assertNotIn("does not intercept other tools", boundary)

class RecoveryGuidanceDocTests(unittest.TestCase):
    def test_repair_recovery_instructions_include_fallback(self):
        # These are descriptions of the command, not instructions to recover a broken ledger.
        allowlist = {
            ("session-controls.md", "| `doctor` and `doctor --repair` |"): "Command reference table, not recovery advice.",
            ("what-is-optimax.md", "| 0.7.6 |"): "Release summary, not recovery advice.",
        }
        entries = []
        for path in sorted((ROOT / "site/content/help").glob("*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if "doctor --repair" in line and not any(path.name == p and marker in line for p, marker in allowlist):
                    entries.append((path.name, normal(line)))
        # Scan all controller functions, so a newly added error cannot escape the sweep.
        source = read("skills/optimax/scripts/performance.py")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            strings = [child.value for child in ast.walk(node)
                       if isinstance(child, ast.Constant) and isinstance(child.value, str)]
            for value in strings:
                if "doctor --repair" in value:
                    entries.append(("controller " + node.name, normal(value)))
        self.assertGreaterEqual(len(entries), 3)
        for name, text in entries:
            with self.subTest(name=name):
                self.assertRegex(text, r"no (?:valid )?rows? to keep")
                self.assertRegex(text, r"move (?:the file|it|the ledger) aside")
                self.assertIn("backup", text)

class TelemetryUnknownDocTests(unittest.TestCase):
    def test_unknown_telemetry_status_is_documented(self):
        for path in ("skills/context-stack/SKILL.md", "site/content/docs/context-stack.md"):
            with self.subTest(path=path):
                self.assertIn("unknown status still runs", read(path))


class StopAbandonDocTests(unittest.TestCase):
    def test_stop_abandon_commands_describe_helper_identification(self):
        for path in ("skills/optimax/references/calculator.md", "site/content/docs/ledger-and-controller.md",
                     "site/content/help/troubleshooting.md"):
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn("Stop command uses `--agent-id` for a uniquely identified Claude helper", text)
                self.assertIn("`--no-helper-id` when no helper can be identified", text)


class HeaderRecoveryDocTests(unittest.TestCase):
    def test_damaged_header_recovery_never_prescribes_repair(self):
        paths = ("site/content/help/troubleshooting.md", "skills/optimax/references/calculator.md")
        # No sentence prescribing repair for a damaged header is safe: no valid row can be kept.
        allowlist = {}
        seen = 0
        for path in paths:
            text = read(path)
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                if re.search(r"(?:corrupt|damaged|mangled|unsupported)[^.!?\n]*header|header[^.!?\n]*(?:corrupt|damaged|mangled|unsupported)", sentence, re.I):
                    seen += 1
                    if (path, sentence) not in allowlist:
                        self.assertNotIn("doctor --repair", sentence, (path, sentence))
        self.assertGreaterEqual(seen, 2)


class ActivationGitDocTests(unittest.TestCase):
    def test_policy_discloses_hook_identity_lookup(self):
        for path in ("skills/optimax/references/platforms.md", "site/content/docs/hosts-and-native-modes.md",
                     "site/content/help/how-routing-works.md"):
            with self.subTest(path=path):
                text = normal(read(path))
                for phrase in ("always refuses", "codex child rollout", "copied parent history",
                               "inherited_user_message", "cannot be assessed", "fresh context",
                               'fork_turns: "none"', "where the host supports it"):
                    self.assertIn(phrase, text, path)

        text = normal(read("skills/optimax/references/policy.md"))
        for phrase in ("bounded", "read-only", "git config --global --includes --get github.user", "timeout", "team check"):
            self.assertIn(phrase, text)
        self.assertNotIn("`activation.py` never runs git", text)

    def test_git_and_subprocess_claims_are_reviewed(self):
        import io
        import tokenize
        # Exact line fragments and reasons keep exceptions local and reviewable.
        allowlist = {
            ("skills/optimax/references/calculator.md", "It takes no lock, writes nothing and runs no subprocess."): "The dispatch guard does not spawn processes.",
            ("skills/optimax/references/policy.md", "the team check never runs git from `activation.py`"): "The team check is supplied by the controller, not activation.",
            ("docs/next/architecture-and-design.md", "The 0.7.6 stop hook runs no subprocess;"): "The stop hook uses the dispatch guard, which does not spawn processes.",
            ("skills/optimax/scripts/activation.py", "never runs git here: the caller"): "The team check itself is delegated to the caller.",
            ("skills/optimax/scripts/dispatch_guard.py", "runs no subprocess and never validates the ledger"): "The dispatch guard does not spawn processes.",
            ("site/content/help/troubleshooting.md", "`activation.py resolve` never runs git"): "The resolve CLI explicitly disables identity git lookup and has no team checker.",
            ("site/content/docs/ledger-and-controller.md", "`resolve` never runs git"): "The resolve CLI explicitly disables identity git lookup and has no team checker.",
            ("docs/next/architecture-and-design.md", "The contract hooks write only inside an existing run directory"): "These contract hooks are a separate future design and do not run git.",
            ("docs/dev/three-tool-tdd-log.md", "read-only (no subprocess, network or writes)."): "Historical TDD record for a separate component.",
            ("CHANGELOG.md", "`SessionStart` hook: stays read-only and never runs git."): "Historical release description.",
            ("CHANGELOG.md", "Bounded file reads only: no subprocess, no network, no writes."): "Historical release description.",
        }
        pattern = re.compile(r"\b(?:never\s+runs?\s+git|runs?\s+no\s+git|no\s+subprocess)\b", re.I)
        paths = [ROOT / "README.md", ROOT / "CHANGELOG.md"]
        for directory in ("skills", "site/content", "docs"):
            paths.extend((ROOT / directory).rglob("*.md"))
        paths.extend((ROOT / "skills").glob("**/scripts/**/*.py"))
        failures = []
        for path in sorted(set(paths)):
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".py":
                tokens = tokenize.generate_tokens(io.StringIO(text).readline)
                text = "\n".join(t.string for t in tokens if t.type in (tokenize.COMMENT, tokenize.STRING))
            relative = path.relative_to(ROOT).as_posix()
            for line in text.splitlines():
                if pattern.search(line) and not any(relative == p and fragment in line for p, fragment in allowlist):
                    failures.append(f"{relative}: {line.strip()}")
        self.assertEqual(failures, [])

class DefaultStopScopeDocTests(unittest.TestCase):
    def test_stop_guidance_explains_winning_scope(self):
        for path in ("skills/optimax/SKILL.md", "skills/optimax/references/policy.md",
                     "site/content/help/session-controls.md"):
            with self.subTest(path=path):
                text = normal(read(path))
                self.assertIn("a user-scope off cannot override a project default", text)
                self.assertIn("`optimax_default`", text)


class ReviewPromptSummaryDocTests(unittest.TestCase):
    def test_parallel_summary_discloses_missing_manifest_exception(self):
        text = normal(read("skills/optimax/references/parallel-execution.md"))
        summary = text.split("the read-only `userpromptsubmit` review prompt check", 1)[1].split("the read-only `stop` hook", 1)[0]
        self.assertIn("missing or unusable", summary)
        self.assertIn("no review tools", summary)
        self.assertIn("may be omitted", summary)
        self.assertIn("when supplied", summary)
        self.assertIn("validated", summary)


class ContextStackPlatformDocTests(unittest.TestCase):
    def test_leanctx_overlap_repair_documents_provenance(self):
        paths = [ROOT / "INSTALL.md", ROOT / "README.md", ROOT / "skills/context-stack/SKILL.md"]
        for directory in ("site/content/docs", "site/content/help", "skills/context-stack/references", "docs/next"):
            paths.extend((ROOT / directory).glob("*.md"))
        # Exact path and sentence fragments, with reasons for any non-cleanup claims.
        allowlist = {
            ("skills/context-stack/SKILL.md", "# shrinks lean-ctx disabled_tools"): "Command example is qualified by the tool policy below.",
            ("site/content/help/troubleshooting.md", "instruction-leanctx-block"): "Adjacent table rows describe different checks, not overlap removal.",
        }
        action = re.compile(r"\b(?:remov\w*|unhid\w*|restor\w*|shrink\w*)\b", re.I)
        overlap = re.compile(r"overlap|disabled_tools|(?:hidden|hid)\w*.*(?:names|tools)", re.I)
        wiring = re.compile(r"\b(?:wire|wiring|rewir\w*|upgrade\w*|repair)\b", re.I)
        failures = []
        seen = 0
        for path in paths:
            relative = path.relative_to(ROOT).as_posix()
            for paragraph in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
                for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
                    if action.search(sentence) and overlap.search(sentence) and wiring.search(sentence):
                        if any(relative == p and fragment in sentence for p, fragment in allowlist):
                            continue
                        seen += 1
                        if not re.search(r"receipt|recorded as added by optimax|ownership", sentence, re.I):
                            failures.append(relative + ": " + sentence.strip())
        self.assertGreater(seen, 0)
        self.assertEqual(failures, [])
        guide = normal(read("INSTALL.md").split("- Upgrading from the five-tool stack", 1)[1].split("\n\n", 1)[0])
        for phrase in ("only", "ownership receipt", "older wiring", "without a receipt", "stay disabled", "verify", "manual review", "config.toml", "disabled_tools"):
            self.assertIn(phrase, guide)

        guide = normal(read("site/content/help/upgrading-from-0-6.md")).split("4. **re-wire the three tools.**", 1)[1].split("5. **verify.**", 1)[0]
        for phrase in ("only", "ownership receipt", "older wiring", "without a receipt", "user", "kept", "verify", "manual review"):
            self.assertIn(phrase, guide)
        paths = [ROOT / "README.md"]
        for directory in ("site/content/help", "site/content/docs", "skills/context-stack"):
            paths.extend((ROOT / directory).rglob("*.md"))
        # Exceptions must name an exact path and claim, with a reason.
        ALLOWLIST = {
            ("site/content/help/troubleshooting.md", "instruction-leanctx-block"): "Table rows describe distinct checks, not name removal.",
            ("site/content/help/context-stack.md", "| Opt-in | What it allows |"): "Opt-in table describes rules-block removal, not name removal.",
            ("site/content/docs/context-stack.md", "computed `disabled_tools`"): "Rules-block removal is separate from computed settings.",
            ("skills/context-stack/SKILL.md", "Opt-ins are separate yeses"): "The removal described is of a rules block and hooks.",
            ("skills/context-stack/SKILL.md", "# shrinks lean-ctx disabled_tools"): "Command example is qualified by the tool policy below.",
        }
        removal = re.compile(r"\b(?:remov\w*|unhid\w*|restor\w*|shrink\w*)\b", re.I)
        names = re.compile(r"(?:hidden|hid(?:den)?|disabled_tools|overlap names|tool names)", re.I)
        qualifier = re.compile(r"(?:receipt|recorded as added by optimax|ownership)", re.I)
        failures = []
        for path in paths:
            relative = path.relative_to(ROOT).as_posix()
            for paragraph in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
                for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
                    if removal.search(sentence) and names.search(sentence) and re.search(r"\b(?:wire|rewir|repair)", sentence, re.I):
                        if not qualifier.search(sentence) and not any(relative == p and fragment in sentence for p, fragment in ALLOWLIST):
                            failures.append(relative + ": " + sentence.strip())
        self.assertEqual(failures, [])
        text = normal(read('skills/context-stack/SKILL.md'))
        self.assertIn('names without a receipt are kept', text)
        self.assertIn('only names recorded as added by optimax', text)
        self.assertIn("unknown", text)
        unknown_policy = text.split("leanctx tool policy.", 1)[1][:1200] if "leanctx tool policy." in text else text
        self.assertIn("unknown", unknown_policy)
        self.assertIn("cannot be read", unknown_policy)
        self.assertIn("stay hidden", unknown_policy)

    def site_overlap_paragraph(self):
        text = read("site/content/docs/context-stack.md")
        start = text.index("The overlap between LeanCTX and the other owners")
        return normal(text[start:].split("\n\n", 1)[0])

    def test_site_overlap_paragraph_says_a_registered_context_mode_hides_its_families(self):
        paragraph = self.site_overlap_paragraph()
        self.assertIn("while context mode is still registered", paragraph)
        for family in ("execute", "search", "fetch", "url_read", "index"):
            self.assertIn(family, paragraph)

    def test_site_overlap_paragraph_keeps_the_families_hidden_on_an_unknown_state(self):
        paragraph = self.site_overlap_paragraph()
        for phrase in ("unknown", "cannot be read", "stay hidden", "never shrunk"):
            self.assertIn(phrase, paragraph)

    def test_site_overlap_paragraph_says_unregistered_tools_return_only_for_receipt_recorded_names(self):
        paragraph = self.site_overlap_paragraph()
        self.assertNotIn("execute, search and fetch tools stay available", paragraph)
        for phrase in ("removes only overlap `disabled_tools` names recorded in optimax's ownership receipt",
                       "names without a receipt stay hidden"):
            self.assertIn(phrase, paragraph)
        self.assertIn("`wire` or `repair` under `repair_tool_config`", paragraph)
        self.assertNotIn("the `wire` step removes only", paragraph)
        full = normal(read("site/content/docs/context-stack.md"))
        self.assertNotIn("the `wire` step removes only", full)
        self.assertEqual(full.count("`wire` or `repair` under `repair_tool_config` removes only overlap `disabled_tools` names recorded in optimax's ownership receipt"), 2)

    def test_codex_plugin_trust_covers_installed_file_edits(self):
        for path in ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md"):
            with self.subTest(path=path):
                text = normal(read(path))
                self.assertNotIn("only after a plugin upgrade", text)
                for phrase in ("plugin upgrade", "editing any installed plugin file", "silently",
                               "re-trust", "new session", "trust the changed user hooks",
                               "changing the user's hooks file alone does not require re-trusting plugin hooks"):
                    self.assertIn(phrase, text, path)
                self.assertNotIn("trust all four optimax hooks", text)

    def test_wire_missing_tool_policy_is_in_skill_and_help(self):
        import importlib.util
        import sys
        scripts = str(ROOT / "skills/context-stack/scripts")
        sys.path.insert(0, scripts)
        try:
            spec = importlib.util.spec_from_file_location("stack_help_missing", scripts + "/stack.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            help_text = normal(module.build_parser().format_help())
        finally:
            sys.path.remove(scripts)
        skill = normal(read("skills/context-stack/SKILL.md"))
        for text in (skill, help_text):
            self.assertIn("wire skips missing tools with --tools all", text)
            self.assertIn("explicitly named missing tools fail", text)

    def test_toml_rerun_names_the_py_launcher_on_windows(self):
        text = normal(read("skills/context-stack/SKILL.md"))
        self.assertIn("the `py` launcher", text)
        self.assertIn("py -3.13", text)
        self.assertIn("py -3.12", text)
        self.assertIn("py -3.11", text)

    def test_public_docs_name_the_py_launcher_for_the_windows_toml_rerun(self):
        # C36 mirror of ox/F-P3-4: the public pages describing the TOML rerun say what SKILL.md says on Windows.
        for name in ("INSTALL.md", "site/content/docs/context-stack.md", "site/content/help/context-stack.md"):
            with self.subTest(doc=name):
                text = normal(read(name))
                for needle in ("the `py` launcher", "py -3.13", "py -3.12", "py -3.11"):
                    self.assertIn(needle, text, f"{name} lacks {needle!r}")

    def test_toml_rerun_states_bare_python311_fallback_when_no_python_or_py_found(self):
        # r2el/F-C4-1: on Windows with no python3.x name and no py on PATH, stack.py
        # falls back to a bare python3.11 rerun; every doc describing the py-launcher
        # rerun must state that fallback instead of implying py is always used.
        for name in ("INSTALL.md", "site/content/docs/context-stack.md",
                     "site/content/help/context-stack.md", "skills/context-stack/SKILL.md"):
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertIn("if neither a `python3.x` name nor `py` is found", text,
                              f"{name} lacks the no-python3.x-no-py fallback condition")
                self.assertIn("falls back to a bare `python3.11`", text,
                              f"{name} lacks the bare python3.11 fallback")

    def test_install_toml_rerun_names_rerun_argv_for_unsafe_windows_paste(self):
        # r2el/F-C3-1: INSTALL.md's TOML rerun paragraph must name the Windows case where
        # stack.py sets `rerun` to None and carries the command in `rerun_argv`, as
        # skills/context-stack/SKILL.md already does.
        paragraph = next(p for p in read("INSTALL.md").split("\n\n")
                         if "A command that needs TOML on an older Python" in p)
        text = normal(paragraph)
        for phrase in ("if the arguments cannot be safely pasted into `cmd.exe`",
                       "argv array for a launcher without a shell",
                       "`rerun_argv` with `--json`",
                       "with `rerun` set to `null`"):
            self.assertIn(phrase, text)

    def test_verify_withholds_unstructured_server_log_text_in_skill(self):
        # r2emd/F-C3-1: stack.py/stack_redact.py reduce every server.log line to
        # EADDRINUSE or <redacted>; the context-stack SKILL.md must not promise
        # that verify prints the log tail, and must state that only a safe
        # EADDRINUSE diagnostic survives (other log text is <redacted>), as
        # site/content/docs/context-stack.md and CHANGELOG already say.
        paragraph = next(p for p in read("skills/context-stack/SKILL.md").split("\n\n")
                         if "warns when the agentmemory bridge lacks `watchdog`" in p)
        text = normal(paragraph)
        self.assertNotIn("prints the tail of the agentmemory", text)
        for phrase in ("withholds unstructured agentmemory server-log text and keeps only a safe `eaddrinuse` diagnostic",
                       "reduced from the `server.log` tail",
                       "other log text is withheld as `<redacted>`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_install_recipe_windows_workaround(self):
        text = normal(read("INSTALL.md").split("S=\"<plugin dir>/skills/context-stack/scripts/stack.py\"", 1)[1].split("- Upgrading", 1)[0])
        for phrase in ("windows", "macos and linux only", "vendor instructions", "doctor", "wire"):
            self.assertIn(phrase, text)

    def test_homepage_upgrade_wire_opt_ins(self):
        text = read("site/src/index.html").split('data-stack-note="migrate"', 1)[1].split('</div>', 1)[0]
        self.assertIn("stack.py wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config", text)

    def test_repo_wide_stack_command_contract(self):
        import importlib.util
        import shlex
        scripts = str(ROOT / "skills/context-stack/scripts")
        sys.path.insert(0, scripts)
        try:
            spec = importlib.util.spec_from_file_location("stack_doc_guard", scripts + "/stack.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            parser = module.build_parser()
            files = [ROOT / "README.md", ROOT / "INSTALL.md"]
            files += sorted((ROOT / "site/src").rglob("*.html"))
            files += sorted((ROOT / "site/content").rglob("*.md"))
            command = re.compile(r'(?:stack\.py|"\$S")\s+((?:status|plan|install|update|wire|verify|doctor|repair|retire|migrate)\b[^`<\n]*)')
            errors = []
            seen = 0
            for path in files:
                text = path.read_text(encoding="utf-8")
                for match in command.finditer(text):
                    args = shlex.split(match.group(1).strip())
                    try:
                        parsed = parser.parse_args(args)
                    except SystemExit:
                        errors.append(f"{path.relative_to(ROOT)}: invalid arguments {args}")
                        continue
                    seen += 1
                    # A retire followed by wire in the same upgrade section is a migration sequence.
                    prefix = text[:match.start()]
                    section = re.split(r'\n## |<div data-stack-note=', prefix)[-1]
                    if parsed.command == "wire" and parsed.tools == "all" and re.search(r'retire\s+--tools\s+rtk,context_mode', section):
                        opts = set(",".join(parsed.opt_in).split(","))
                        if not {"remove_conflicting_hooks", "repair_tool_config"} <= opts:
                            errors.append(f"{path.relative_to(ROOT)}: migration wire lacks required opt-ins")
            self.assertGreater(seen, 20)
            self.assertEqual(errors, [])
        finally:
            sys.path.remove(scripts)

    def test_installer_platform_limit_and_alternative(self):
        for path in ("skills/context-stack/SKILL.md", "site/content/docs/context-stack.md",
                     "site/content/help/context-stack.md"):
            with self.subTest(path=path):
                text = normal(read(path))
                for phrase in ("macos and linux only", "vendor instructions", "doctor", "wire",
                               "install", "update", "repair"):
                    self.assertIn(phrase, text, path)
        import importlib.util
        import sys
        scripts = str(ROOT / "skills/context-stack/scripts")
        sys.path.insert(0, scripts)
        try:
            spec = importlib.util.spec_from_file_location("stack_help_platform", scripts + "/stack.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            parser = module.build_parser()
            subparsers = next(a for a in parser._actions if isinstance(a, __import__("argparse")._SubParsersAction))
            for command in ("install", "update", "repair"):
                with self.subTest(command=command):
                    help_text = normal(subparsers.choices[command].format_help())
                    self.assertIn("macos and linux only", help_text)
                    self.assertIn("vendor instructions", help_text)
        finally:
            sys.path.remove(scripts)


class DocTestCase(unittest.TestCase):
    def assertDocHas(self, text, needle, label):
        # A short message: the default assertIn message would print the whole document.
        self.assertTrue(needle in text, f"{label} lacks {needle!r}")

    def assertDocLacks(self, text, needle, label):
        self.assertTrue(needle not in text, f"{label} still has {needle!r}")

    def assertDocHasAll(self, text, needles, label):
        missing = [needle for needle in needles if needle not in text]
        self.assertEqual(missing, [], f"{label} lacks: {missing}")


class ByteIdentityDocTests(DocTestCase):
    def test_team_sync_reconcile_schema_exception(self):
        for name in ("site/content/docs/team-sync.md", "skills/optimax/references/calculator.md"):
            with self.subTest(doc=name):
                text = normal(read(name)).split("otherwise main's validated rows become the base", 1)[1].split("our rows after the longest common prefix", 1)[0]
                self.assertDocHasAll(text, ("schema-2", "byte-identical", "schema-1", "upgraded", "event history", "not its serialized bytes"), name)

    def test_byte_identity_claims_have_reviewed_context(self):
        # Each claim is classified by an anchor in its sentence and its necessary context.
        claims = {
            "two builds from the same tree": ("releasing.md", "archives"),
            "manifests inside the archive": ("releasing.md", "source files"),
            "installed files were byte-identical": ("releasing.md", "release zip"),
            "restores the instruction files byte for byte": ("context-stack.md", "snapshots them first"),
            "blob equals the working file byte for byte": ("team-sync.md", "team_not_committed"),
            "main's validated rows become the base": ("team-sync.md", "schema-1"),
            "two-thread reconcile": ("team-sync.md", "0.4.0 run"),
            "instruction files are byte-identical": ("routing.md", "stack.py update"),
            "saves the original byte for byte": ("calculator.md", "ledger_backup"),
            "schema-2 base stays first and byte-identical": ("calculator.md", "schema-1 base"),
            "hooks/hooks.json` is byte-identical": ("platforms.md", "upgrade resets trust"),
            "blob equals the working file byte for byte, so an uncommitted or staged-only": ("policy.md", "team_not_committed"),
        }
        paths = sorted((ROOT / "site/content/docs").glob("*.md"))
        paths += sorted((ROOT / "skills").glob("**/references/*.md"))
        seen = set()
        for path in paths:
            for paragraph in path.read_text(encoding="utf-8").splitlines():
                for sentence in re.split(r'(?<=[.!?])\s+', paragraph):
                    if not re.search(r'byte-identical|byte for byte', sentence, re.I):
                        continue
                    matches = [anchor for anchor in claims if anchor in sentence.lower() and claims[anchor][0] == path.name]
                    with self.subTest(path=str(path.relative_to(ROOT)), sentence=sentence):
                        self.assertEqual(len(matches), 1, "unreviewed or ambiguous byte-identity claim")
                        anchor = matches[0]
                        self.assertNotIn(anchor, seen, "duplicate claim")
                        seen.add(anchor)
                        self.assertIn(claims[anchor][1], paragraph.lower())
        self.assertEqual(seen, set(claims), "reviewed claims disappeared")

class PublicBehaviorDocTests(DocTestCase):
    def test_calculator_overview_separates_ledger_and_review_checks(self):
        text = normal(read("site/content/help/troubleshooting.md").split("The guard has limits:", 1)[1].split("To turn the guard off", 1)[0])
        self.assertDocHasAll(text, ("explicitly off", "unset root session", "standing default", "recorded user id", "denied", "activate", "`off`", "unreadable", "very large", "256 ledgers", "1.5 seconds"), "guard limits")
        self.assertNotIn("a session that is not on", text)
        limits = normal(read("site/content/help/limits.md"))
        self.assertNotIn("when the session is not on", limits)
        self.assertDocHasAll(limits, ("explicitly off", "unset root session", "standing default", "recorded user id", "denied"), "limits page")

        text = read("skills/optimax/references/calculator.md").split("### The dispatch guard", 1)[1].split("\n\n", 2)[1]
        self.assertDocLacks(text, "Only when the session is `on` in a ledger does it check anything", "calculator overview")
        self.assertDocHasAll(text, ("scored-dispatch and follow-up checks", "review checks run independently of ledger state"), "calculator overview")

    def test_install_review_prompt_distinguishes_codex_children(self):
        text = next(line for line in read("INSTALL.md").splitlines() if "The `UserPromptSubmit` hook checks a prompt" in line)
        self.assertDocHasAll(text, ("Codex root", "Codex does not fire `UserPromptSubmit` for a child's task", "a Codex review child has no stack-line check"), "INSTALL.md")

    def test_native_overview_includes_limited_review_checks(self):
        text = next(line for line in read("skills/optimax/references/native-modes.md").splitlines() if "The modes are `direct`" in line)
        self.assertDocLacks(text, "pending runs, nothing else", "native-modes.md")
        self.assertDocHasAll(text, ("review briefs", "review prompt", "review tool calls", "calculator.md#the-dispatch-guard"), "native-modes.md")

    def test_native_modes_codex_model_matching_emits_the_supported_spelling(self):
        text = normal(read("skills/optimax/references/native-modes.md"))
        self.assertDocLacks(text, "codex requires exact model ids", "native-modes.md")
        self.assertDocHasAll(text, (
            "codex refuses `model_aliases`",
            "member that matches the stored model id ignoring case, vendor prefix and surrounding whitespace",
            "an exact member wins",
        ), "native-modes.md")

    def test_site_native_modes_codex_model_matching_emits_the_supported_spelling(self):
        # C36 mirror of fm/F-P5-1: the site page states the same Codex model matching rule as native-modes.md.
        name = "site/content/docs/hosts-and-native-modes.md"
        text = normal(read(name))
        self.assertDocLacks(text, "codex needs exact model ids", name)
        self.assertDocHasAll(text, (
            "codex refuses `model_aliases`",
            "matches the stored model id ignoring case, vendor prefix and surrounding whitespace",
            "an exact member wins",
        ), name)

    def test_platforms_claude_review_marker_has_manifest_condition(self):
        text = next(line for line in read("skills/optimax/references/platforms.md").splitlines() if line.startswith("Hooks: Claude Code"))
        self.assertDocHasAll(text, ("review marker also requires", "stack line", "manifest", "calculator.md#the-dispatch-guard"), "platforms.md")

    def test_other_hook_summaries_qualify_review_boundaries(self):
        anchors = {
            "skills/optimax/references/parallel-execution.md": "The host must render a visible checkpoint",
            "skills/optimax/references/policy.md": "Recover from late deviations",
            "site/content/docs/architecture.md": "The package ships four hooks",
            "site/content/docs/hosts-and-native-modes.md": "The plugin ships four read-only hooks",
            "site/content/docs/roadmap.md": "Today the package ships four read-only hooks",
            "site/content/docs/index.md": "- **Four hooks**",
            "site/content/help/session-controls.md": "The `UserPromptSubmit` hook checks marked review prompts",
        }
        for name, anchor in anchors.items():
            with self.subTest(doc=name):
                text = next(line for line in read(name).splitlines() if anchor in line)
                self.assertDocHasAll(text, ("Codex review child", "no stack-line check"), name)

    def test_calculator_states_the_over_cap_block_follows_the_event(self):
        text = (ROOT / "skills/optimax/references/calculator.md").read_text(encoding="utf-8")
        self.assertDocHasAll(text, ["in the shape of its event", "`decision: block` for a `UserPromptSubmit` or `Stop`",
                                    "both shapes when the event cannot be read"], "calculator.md")

    def test_calculator_states_the_second_user_scan_bound_and_refusal(self):
        text = (ROOT / "skills/optimax/references/calculator.md").read_text(encoding="utf-8")
        self.assertDocHasAll(text, ["at most 256 ledgers", "a 2.5 s budget", "the second-user check could not finish",
                                    "the scan was incomplete"], "calculator.md")

    def test_team_sync_setup_preserves_unrelated_work(self):
        team = ".optimax/team.json"
        for name in ("site/content/docs/team-sync.md", "site/content/help/team-sync.md",
                     "skills/optimax/references/calculator.md"):
            text = read(name)
            with self.subTest(doc=name):
                setup = next(line for line in text.splitlines() if 'git commit -m "Enable Optimax ledger sync"' in line)
                self.assertTrue(setup.endswith(f" -- {team}"), f"unscoped consent commit: {setup}")
                self.assertDocHas(text, f"commits only `{team}`", name)
                self.assertDocHas(text, 'keep any existing `"suggest"` setting', name)
                self.assertNotRegex(text, r">\s*\.optimax/team\.json", "setup overwrites the team file")


    def test_sync_rollback_ends_at_local_commit(self):
        for section in ("docs", "help"):
            name = f"site/content/{section}/team-sync.md"
            with self.subTest(doc=name):
                self.assertDocHasAll(normal(read(name)), (
                    'staging, staged-diff or commit failure', 'working ledger and its index entry',
                    '`push_failed` with `committed: true`', 'leaves the local commit in place',
                ), name)


    def test_codex_startup_fallback_uses_bundled_activation_path(self):
        startup = json.loads(read("hooks/hooks.json"))["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        installed = re.search(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^\"]+)', startup).group(1)
        for name in ("site/content/help/troubleshooting.md", "skills/optimax/references/platforms.md"):
            self.assertDocHas(read(name), f"python3 -I -B <plugin-root>/{installed} resolve", name)


    def test_status_help_separates_session_events_and_defaults(self):
        name = "site/content/help/troubleshooting.md"
        text = read(name).split("## Status shows off or unset", 1)[1].split("\n## ", 1)[0]
        for row in (
            "| No session event | `on` | `unset` |",
            "| No session event | `off` | `unset` |",
            "| Explicit session `off` | `on` | `off` |",
        ):
            self.assertDocHas(text, row, name)


    def test_public_enforcement_keeps_review_checks_under_autoactivation_switch(self):
        for name in ("README.md", "INSTALL.md", "site/content/help/limits.md", "site/src/index.html"):
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocHasAll(text, ("review checks stay on", "optimax_autoactivate=0", "optimax_guard=0"), name)
                self.assertDocLacks(text, "except that a trusted dispatch guard", name)
                self.assertDocLacks(text, "two narrow checks", name)
        limits = normal(read("site/content/help/limits.md"))
        self.assertDocHasAll(limits, ("`userpromptsubmit`", "review child", "compressed views"), "limits.md")
        for name in ("site/content/docs/architecture.md", "site/content/docs/routing-policy.md"):
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertDocLacks(text, "the only enforcement-adjacent code", name)
                self.assertDocHasAll(text, ("`userpromptsubmit`", "review checks stay on"), name)


    def test_pages_guides_match_the_workflow_and_the_site_tree(self):
        workflow = read(".github/workflows/pages.yml").split("\npermissions:", 1)[0]
        paths = set(re.findall(r"^      - '([^']+)'", workflow, re.M)) | {"README.md", "INSTALL.md"}
        for name in ("docs/GITHUB-PAGES.md", "site/content/docs/website.md"):
            with self.subTest(doc=name):
                trigger = next(line for line in read(name).splitlines() if "runs on changes to" in line)
                self.assertDocHasAll(trigger, sorted(f"`{path.removesuffix('**')}`" for path in paths), name)
        # F-P4a-1: the note on the historical website sections names the site/ paths it calls removed. Each must be
        # absent from the tree, and the paths it calls current must still exist.
        note = next(line for line in read("docs/VERIFICATION.md").splitlines() if line.startswith("> Note, 1 December 2026"))
        sentences = note.split(". ")
        removed = [sentence for sentence in sentences if "no longer exist" in sentence]
        current = [sentence for sentence in sentences if "remain current" in sentence]
        self.assertEqual(len(removed), 1, "the note must have one sentence saying what no longer exists")
        for name in re.findall(r"`([^`]+)`", removed[0]):
            with self.subTest(removed=name):
                self.assertFalse((ROOT / name).exists(), f"VERIFICATION.md calls {name} removed, but it exists")
        self.assertEqual(len(current), 1, "the note must have one sentence saying what remains current")
        for name in re.findall(r"`([^`]+)`", current[0]):
            with self.subTest(current=name):
                self.assertTrue((ROOT / name).exists(), f"VERIFICATION.md calls {name} current, but it is absent")

    def test_upgrade_target_matches_installed_release(self):
        version = manifest_version()
        name = "site/content/help/upgrading-from-0-6.md"
        text = read(name)
        self.assertDocHas(text, f"**Update the plugin** to {version}", name)
        self.assertDocHas(text, "In 0.7.0 both are retired", name)
        self.assertDocHas(read("site/content/help/install.md"), version, "install.md")


    def test_pi_help_describes_preflight_not_gateway_proof(self):
        name = "site/content/help/troubleshooting.md"
        text = normal(read(name).split("## The effort was silently dropped", 1)[1].split("\n## ", 1)[0])
        self.assertDocHasAll(text, (
            "inherits the provider", "explicit `false`", "unset support is unknown", "`null` hides",
            "ordinary levels", "`xhigh` and `max` need a string", "does not prove what the gateway received",
        ), name)


    def test_hook_inventories_include_every_bundled_event(self):
        events = json.loads(read("hooks/hooks.json"))["hooks"]
        inventories = {
            "INSTALL.md": "Optimax's own hooks (",
            "skills/optimax/references/native-modes.md": "The helper installs no hooks;",
            "skills/optimax/references/platforms.md": "Hooks: Codex supports hooks",
            "site/content/docs/architecture.md": "The package ships four hooks",
            "site/content/docs/hosts-and-native-modes.md": "The plugin ships four read-only hooks",
            "site/content/help/session-controls.md": "The plugin ships four read-only hooks",
            "site/content/docs/context-stack.md": "re-trust all four plugin hooks:",
            "site/content/help/context-stack.md": "re-trust all four plugin hooks:",
        }
        for name, anchor in inventories.items():
            with self.subTest(doc=name):
                paragraph = next(line for line in read(name).splitlines() if anchor in line)
                self.assertDocHasAll(paragraph, [f"`{event}`" for event in events], name)
        for name in ("skills/optimax/references/native-modes.md", "skills/optimax/references/platforms.md",
                     "site/content/help/install.md", "site/content/help/troubleshooting.md"):
            self.assertDocHas(read(name), "Hooks need review", name)


    def test_startup_ledger_access_is_read_only_and_only_when_resolving_identity(self):
        for name in ("INSTALL.md", "skills/optimax/SKILL.md", "skills/optimax/references/policy.md",
                     "skills/optimax/references/calculator.md", "site/content/help/your-data.md",
                     "site/content/help/session-controls.md", "site/content/docs/ledger-and-controller.md"):
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocHasAll(text, ("search candidate ledger bytes", "does not replay", "status-only"), name)
                self.assertDocLacks(text, "never opens a ledger", name)
                self.assertDocLacks(text, "never reads ledger contents", name)

    def test_identity_continuity_can_require_a_choice_despite_a_detected_login(self):
        for name in ("README.md", "site/content/help/install.md", "site/content/help/faq.md",
                     "site/content/help/troubleshooting.md", "site/content/docs/ledger-and-controller.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(normal(read(name)), ("unsynced", "choose"), name)
        self.assertDocHas(read("site/content/docs/ledger-and-controller.md"), "`auto-model-perf.csv`", "ledger-and-controller.md")


    def test_ledger_recovery_restores_head_only_and_handles_no_valid_rows(self):
        source = read("skills/optimax/scripts/performance.py").split("def _restore_command(self):", 1)[1]
        template = re.search(r'return "(git -C .*?)"', source).group(1)
        command = template % ("<root>", "<ledger>")
        for name in ("site/content/docs/ledger-and-controller.md", "site/content/help/session-controls.md",
                     "site/content/help/troubleshooting.md"):
            with self.subTest(doc=name):
                self.assertDocHas(read(name), f"`{command}`", name)
        self.assertDocHasAll(read("site/content/help/troubleshooting.md"), (
            "`doctor --repair` refuses", "no valid rows to keep", "git history or a backup", "leaves the index unchanged",
        ), "troubleshooting.md")
        for name, lead in (("README.md", "If the header itself is mangled"),
                           ("CHANGELOG.md", "`off` on a damaged ledger depends on the header")):
            with self.subTest(doc=name):
                recipe = next(line for line in read(name).splitlines() if lead in line).split(lead, 1)[1]
                self.assertDocHasAll(recipe, (
                    "run `doctor` first", "valid committed copy", "`restore_command`", f"`{command}`",
                    "leaves the index unchanged", "`doctor --repair` only if",
                ), name)


    def test_install_documents_consent_only_withdrawal(self):
        for name in ("INSTALL.md", "skills/context-stack/SKILL.md", "site/content/docs/context-stack.md",
                     "site/content/help/context-stack.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(normal(read(name)), (
                    "withdrawal-only", "updates `consent.json`", "without running wiring or undoing previous",
                ), name)


    def test_codex_selftest_admission_does_not_diagnose_trust(self):
        for name in ("site/content/help/install.md", "site/content/help/troubleshooting.md", "README.md", "INSTALL.md"):
            with self.subTest(doc=name):
                self.assertDocLacks(normal(read(name)), "starts, the hooks are not trusted", name)
                self.assertDocLacks(normal(read(name)), "starts instead, the hooks are not trusted", name)
                self.assertDocHasAll(read(name), (
                    "only this `PreToolUse` call", "`OPTIMAX_GUARD`", "`OPTIMAX_AUTOACTIVATE`",
                    "enabled session and project root", "hook delivery before diagnosing trust",
                ), name)
        self.assertDocHas(read("site/content/help/install.md"),
                          "Codex `prepare` reports `guard_trust: unverified`", "install.md")

    def test_stop_guidance_uses_one_line_assess_template(self):
        for name in ("site/content/docs/ledger-and-controller.md", "site/content/help/troubleshooting.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(read(name), ("one `assess --json` command", "`assess_json_template`",
                                                "once per Stop chain"), name)

    def test_finished_helper_without_receipt_is_abandoned_not_assessed(self):
        text = normal(read("site/content/help/troubleshooting.md"))
        self.assertDocHasAll(text, ("no recoverable receipt", "requested-only attribution", "known helper id",
                                    "does not cancel a live helper"), "troubleshooting.md")
        self.assertDocLacks(text, "if no receipt could be found the run is assessed", "troubleshooting.md")
        self.assertDocHasAll(normal(read("site/content/help/session-controls.md")),
                             ("no recoverable receipt", "`--agent-id`", "`--task-name`"), "session-controls.md")

    def test_public_followup_guidance_checks_host_completion(self):
        for name in ("site/content/help/troubleshooting.md", "site/content/help/limits.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(normal(read(name)), ("check host completion before messaging", "steer a live helper",
                                                        "assess or abandon a finished helper"), name)

    def test_public_denial_guidance_leads_with_cause_and_does_not_offer_off_for_followup(self):
        text = normal(read("site/content/help/troubleshooting.md"))
        self.assertDocHasAll(text, ("specific cause immediately after the banner", "reuse that reservation",
                                    "follow-up denial does not suggest `off`", "files and the previous report"),
                             "troubleshooting.md")

    def test_codex_spawn_guard_checks_readable_reservation_settings(self):
        for name in ("site/content/help/troubleshooting.md", "site/content/docs/hosts-and-native-modes.md",
                     "site/content/docs/ledger-and-controller.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(read(name), ("`reasoning_effort`", "same token"), name)

    def test_assess_refusal_receipt_lookup_uses_launching_session(self):
        self.assertDocHas(read("site/content/help/troubleshooting.md"),
                          "uses the launching session, not the session submitting the assessment", "troubleshooting.md")


    def test_public_identity_guidance_reports_git_timeout_and_no_gitlab_fallback(self):
        identity = read("skills/optimax/scripts/identity.py")
        controller = float(re.search(r"^def detect\(.*git_timeout=([\d.]+)\)", identity, re.M).group(1))
        hook = code_seconds(HOOK_SCRIPT, "_HOOK_GIT_TIMEOUT")
        for name in ("site/content/docs/ledger-and-controller.md", "site/content/docs/hosts-and-native-modes.md",
                     "site/content/help/install.md", "site/content/help/faq.md", "site/content/help/troubleshooting.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(normal(read(name)), (
                    f"about {controller:g} seconds", f"{hook} seconds", "ignores gitlab candidates",
                    "git was too slow", "`optimax_user` or pass `--user`",
                ), name)


    def test_team_sync_guides_explain_checkout_and_no_ledger_refusal_boundary(self):
        calculator = "skills/optimax/references/calculator.md"
        self.assertDocLacks(read(calculator), "is not synced to that worktree's branch", calculator)
        for section in ("docs", "help"):
            name = f"site/content/{section}/team-sync.md"
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertDocHasAll(text, (
                    "`root_not_primary_checkout`", "own branch", "`no_ledger`", "does not contact the remote",
                    '`{"status":"nothing_to_commit","reasons":["no_ledger"]}`',
                    '`{"status":"no_ledger","reasons":["no_ledger"]}`', "check `reasons`",
                ), name)
                self.assertDocLacks(text, "after each successful scored assessment", name)
        trouble = normal(read("site/content/help/troubleshooting.md"))
        self.assertDocHasAll(trouble, (
            "`root_not_primary_checkout`", "`push_rejected`", "local commit remains", "check `reasons`",
            '`{"status":"nothing_to_commit","reasons":["no_ledger"]}`',
            '`{"status":"no_ledger","reasons":["no_ledger"]}`',
            '`"nothing_to_commit"` means the existing ledger had no changes to commit',
        ), "troubleshooting.md")
        self.assertDocLacks(trouble, "simply means the ledger had not changed", "troubleshooting.md")


class ControllerCommandTests(DocTestCase):
    def test_every_script_call_starts_with_isolated_no_bytecode_flags(self):
        checked = 0
        offenders = []
        for path in [SKILL, *REFERENCES]:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for call in SCRIPT_CALL.finditer(line):
                    checked += 1
                    if call.group(1) != " -I -B":
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertTrue(checked, "no script calls found; the pattern no longer matches the docs")
        self.assertEqual(offenders, [], "script calls must start with `python3 -I -B`:\n" + "\n".join(offenders))


class ReceiptGatewayCommandTests(DocTestCase):
    def test_gateway_commands_are_documented_with_isolated_flags_and_real_options(self):
        text = read("skills/optimax/references/platforms.md")
        for command in ("receipt.py pi-preflight --provider PROVIDER --model MODEL_ID --thinking LEVEL",
                        "receipt.py pi --session-file SESSION.jsonl", "receipt.py pi --session-id SESSION_ID"):
            self.assertDocHas(text, command, "platforms.md")
        calls = [line for line in text.splitlines() if "scripts/receipt.py pi" in line]
        self.assertTrue(len(calls) >= 3, "platforms.md should show pi-preflight and both pi forms")
        for line in calls:
            self.assertTrue(line.lstrip().startswith("python3 -I -B "), line)
        script = read("skills/optimax/scripts/receipt.py")
        for option in ("pi-preflight", "--session-file", "--session-id", "--sessions-dir", "--gateway-log",
                       "--models-json", "--provider", "--thinking"):
            self.assertDocHas(script, option, "receipt.py")

    def test_changelog_names_the_gateway_receipts_and_their_known_limits(self):
        section = ChangelogDocTests().section()
        text = normal(section)
        self.assertDocHasAll(text, ("`pi-preflight`", "`gateway-attested-request`", "`verified: false`",
                                    "issue #49", "`effort_not_sendable`", "`auth.json`"), "the newest CHANGELOG section")
        limits = text.split("known limits.", 1)[1]
        self.assertDocHasAll(limits, ("gateway-attested request at best", "never learning-eligible",
                                      "`storage.sqlite`", "litellm", "pi 1.7.0"), "the Known limits list")


PY_COMMAND = re.compile(r'python3((?:\s+-[A-Za-z]+)*)\s+(?P<target>-m\s|"?(?:[^\s"`]*/)?scripts/[\w.-]+\.py\b)')
OPTIMAX_SCRIPTS = sorted((ROOT / "skills/optimax/scripts").glob("*.py"))


class PythonInvocationTests(DocTestCase):
    def test_every_optimax_python3_command_in_docs_and_usage_strings_is_isolated_no_bytecode(self):
        checked, offenders = 0, []
        for path in [SKILL, *REFERENCES, *OPTIMAX_SCRIPTS]:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for call in PY_COMMAND.finditer(line):
                    checked += 1
                    flags = set(call.group(1).split())
                    # `python3 -m unittest` is the developer exception: it needs -B only, since -I hides the cwd
                    # that test discovery imports from. Script calls need both flags.
                    required = {"-B"} if call.group("target").startswith("-m") else {"-I", "-B"}
                    if not required <= flags:
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertTrue(checked, "no python3 commands found; the pattern no longer matches the docs")
        self.assertEqual(offenders, [], "documented python3 commands must include -B (and -I for scripts):\n"
                         + "\n".join(offenders))


class UsageStringTests(DocTestCase):
    def test_help_output_shows_isolated_no_bytecode_command(self):
        import subprocess
        import sys
        expected = {
            "ladder.py": "python3 -I -B scripts/ladder.py REQUEST.json",
            "native_dispatch.py": "python3 -I -B scripts/native_dispatch.py request.json",
            "work_breakdown.py": "python3 -I -B scripts/work_breakdown.py < request.json",
        }
        for name, usage in expected.items():
            with self.subTest(script=name):
                result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "skills/optimax/scripts" / name),
                                         "--help"], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0)
                self.assertIn(usage, result.stdout)


class DispatchGuardDocTests(DocTestCase):
    def test_codex_guard_root_reference_wording(self):
        for name in ("platforms.md", "calculator.md"):
            with self.subTest(name=name):
                text = normal(read("skills/optimax/references/" + name))
                self.assertIn("uses the payload `cwd` when usable, and `claude_project_dir` only when `cwd` is unusable", text)

    def test_repo_wide_hook_and_guard_claims(self):
        scripts = ROOT / "skills/optimax/scripts"
        bad = re.compile(r"sessionstart\s+hook\s+(?:directly\s+)?(?:activates?|enables?)\s+(?:optimax|(?:the|a)\s+session)", re.I)
        violations = []
        for path in sorted(scripts.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and bad.search(node.value):
                    violations.append("%s:%s: %s" % (path.name, node.lineno, bad.search(node.value).group()))
        sys.path.insert(0, str(scripts))
        try:
            import dispatch_guard
            with tempfile.TemporaryDirectory() as tmp:
                cwd, inherited = Path(tmp) / "cwd", Path(tmp) / "inherited"
                cwd.mkdir()
                inherited.mkdir()
                env = {"CLAUDE_PROJECT_DIR": str(inherited)}
                payload = {"session_id": "test-session", "tool_name": "spawn_agent", "cwd": str(cwd)}
                actual = dispatch_guard._request(payload, env).bases
                payload["cwd"] = str(cwd / "missing")
                fallback = dispatch_guard._request(payload, env).bases
        finally:
            sys.path.pop(0)
        self.assertEqual([str(cwd)], actual)
        self.assertEqual([str(inherited)], fallback)
        for path in REFERENCES:
            for sentence in re.split(r"(?<=[.!?])\s+", path.read_text(encoding="utf-8")):
                lower = normal(sentence)
                if "`cwd`" in lower and "`claude_project_dir`" in lower and ("guard" in lower or "base directory" in lower):
                    if "codex" in lower or path.name == "platforms.md" and "payload `cwd` first" in lower:
                        expected = "uses the payload `cwd` when usable, and `claude_project_dir` only when `cwd` is unusable"
                        if expected not in lower:
                            violations.append("%s: %s" % (path.name, sentence[-300:]))
        self.assertEqual([], violations)

    def test_skill_states_the_followup_rule(self):
        text = normal(read("skills/optimax/SKILL.md"))
        for contract in ("a finished helper whose run is assessed gets no follow-up work",
                         "`sendmessage`", "`followup_task`", "`send_message`",
                         "new or fix work is a new prepared dispatch",
                         "the guard denies it"):
            self.assertDocHas(text, contract, "SKILL.md")
        # The 0.7.5 text said the guard does not check SendMessage; 0.7.6 does.
        self.assertDocLacks(text, "the guard does not check `sendmessage`", "SKILL.md")

    def test_followup_guidance_checks_host_completion_before_messaging(self):
        for name in ("skills/optimax/SKILL.md", "skills/optimax/references/calculator.md"):
            text = normal(read(name))
            with self.subTest(doc=name):
                for phrase in ("before messaging a helper, check its completion in the host",
                               "steer a live helper", "assess or abandon a finished helper", "then prepare rework"):
                    self.assertDocHas(text, phrase, name)

    def test_codex_trust_keys_are_the_verified_ones_and_never_likely(self):
        for name in ("INSTALL.md", "skills/optimax/references/platforms.md",
                     "site/content/help/troubleshooting.md", "site/content/help/install.md"):
            for key in CODEX_KEYS:
                self.assertDocHas(read(name), key, name)
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            self.assertIsNone(
                re.search(r"likely.{0,200}pre_tool_use|pre_tool_use.{0,200}likely", text),
                f"{path.relative_to(ROOT)} still calls a trust key likely",
            )

    def test_codex_task_name_path_and_escapes_are_documented(self):
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md"):
            text = normal(read(name))
            for contract in ("task_name_marker", "ox_unscored_review", "ox_unscored_research"):
                self.assertDocHas(text, contract, name)
            # 0.7.6: Codex has no controller_error escape (`off` is the way out of a broken controller).
            self.assertDocLacks(text, "ox_unscored_controller_error", name)
            # 0.7.6: no model-and-effort fallback on Codex either.
            self.assertDocLacks(text, "match a pending prepared codex reservation", name)
        # The Codex deny names up to four pending runs, says how many more, and `status` lists the rest.
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md",
                     "skills/optimax/scripts/dispatch_guard.py"):
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocLacks(text, "names the task name to use for each pending run", name)
                self.assertDocHas(text, "names the task name to use for up to four pending runs, says how many more, and `status` lists the rest", name)
        self.assertDocHas(normal(read("skills/optimax/references/platforms.md")), "encrypt", "platforms.md")
        guide = "site/content/docs/ledger-and-controller.md"
        self.assertDocHasAll(read(guide), (
            "Claude Code puts the `brief_marker` line", "Codex puts `task_name_marker` in `task_name`",
            '`{"task_name":"ox_1a2b3c4d5e6f"}`', "does not check the brief marker on Codex",
        ), guide)

    def test_research_and_native_escapes_are_limited_to_read_only_agent_types(self):
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md"):
            text = normal(read(name))
            self.assertDocHas(text, "read-only agent types", name)
            for agent_type in ("explore", "plan", "claude-code-guide", "web-fetch"):
                self.assertDocHas(text, agent_type, name)

    def test_claude_controller_error_is_no_escape_in_any_owned_doc(self):
        # 0.7.6: Claude Code denies `unscored (controller-error)`; no owned doc may still list it as an escape.
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            self.assertIsNone(re.search(r"controller[-_ ]error[)|]", text),
                              f"{path.relative_to(ROOT)} still lists controller-error as an escape")

    def test_controller_error_removal_is_stated_where_the_escapes_are_listed(self):
        for name in ("README.md", "skills/optimax/SKILL.md", "skills/optimax/references/calculator.md",
                     "skills/optimax/references/platforms.md", "site/content/help/troubleshooting.md",
                     "site/content/docs/ledger-and-controller.md"):
            self.assertDocHas(normal(read(name)), "`controller-error` is no longer an escape", name)

    def test_deny_message_is_documented(self):
        for name in ("skills/optimax/references/calculator.md", "site/content/help/troubleshooting.md"):
            self.assertDocHas(normal(read(name)), "optimax dispatch guard: expected policy stop, not a crash.", name)


def manifest_version():
    versions = {json.loads(read(name))["version"] for name in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json")}
    assert len(versions) == 1, versions
    return versions.pop()


def hook_key(event):
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()
    return f"optimax@alo-labs-codex:hooks/hooks.json:{snake}:0:0"


class VersionDocTests(DocTestCase):
    def test_every_current_version_statement_matches_the_manifests(self):
        version = manifest_version()
        found = 0
        for path in OWNED_DOCS:
            for stated in re.findall(r"current version is (\d+\.\d+\.\d+)", normal(path.read_text(encoding="utf-8"))):
                found += 1
                self.assertEqual(stated, version, f"{path.relative_to(ROOT)} states the current version {stated}")
        self.assertTrue(found >= 2, "README.md and CONTRACT.md should each state the current version")

    def test_every_codex_hook_in_hooks_json_has_a_documented_trust_key(self):
        events = json.loads(read("hooks/hooks.json"))["hooks"]
        self.assertEqual(sorted(hook_key(event) for event in events), sorted(CODEX_KEYS),
                         "hooks.json changed: update CODEX_KEYS and the install and troubleshooting docs")


class ChangelogDocTests(DocTestCase):
    def section(self):
        text = read("CHANGELOG.md")
        head = text.index("\n## ") + 1
        return text[head:text.index("\n## ", head)]

    def test_newest_section_is_the_manifest_version(self):
        self.assertTrue(self.section().startswith("## " + manifest_version()))

    def test_newest_section_names_every_user_visible_change(self):
        text = normal(self.section())
        self.assertDocHasAll(text, (
            # guard
            "marker", "exactly one", "`sendmessage`", "`followup_task`", "nested", "anchored", "rule 2",
            "controller_error", "platform", "more than one ledger", "damaged", "shell-safe", "stdin", "base directory",
            "256", f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds", "ox_guard_selftest", "python 3.9",
            # controller
            "primary checkout", "stray_ledger", "--exact-root", "--allow-second-user", "doctor", "--repair",
            "`off` works on a damaged ledger", "optimax_lock_timeout", "waiting for the project lock", "snapshot date",
            "assessed_from_other_session", "pending_runs", "stale_runs", "pending_runs_now_ineligible", "abandon",
            "--json", "prepare_template", "assess_template", "guard_trust",
            # receipt
            "coordinator", "second handback", "/root/",
            # hooks
            "statusmessage", "stop hook", "stop:0:0",
        ), "the newest CHANGELOG section")

    def test_newest_section_states_each_batch_three_change(self):
        # 0.7.6 batch 3: each user-visible change from packages S1 to S9 is a plain sentence in the section.
        text = normal(self.section())
        self.assertDocHasAll(text, (
            # S1: guard, controller and receipt
            "windows device name", "whose run was abandoned", "instead of printing a heredoc or placeholder commands",
            "requested-only attribution and `abandon` with the known helper id", "a reader thread does the blocking read",
            "before it opens a ledger", 'fork_turns "none"', "letter case", "names the missing family",
            "family by family", "strips the mark", "about 1.4 seconds", "fails on the merge path", "as `replaced`",
            "git -c <root> restore", "by the rule the hook uses", "the `_<label>` part as optional",
            "reports every bad field", "the two commands that fix it", "not as a raw open error",
            # S7: review stack line and review-session checks
            "review stack line", "optimax-stack: graphify=", "review subagent", "or `signatures` mode",
            "optimax_guard=0",
            # S3: hooks, activation and other scripts
            "keeps the codex self-test line", "name the skill as `$optimax`", "`off --scope user` leaves it alone",
            "up to 64 characters", "reported as `not_directory`",
            # S6: review-ladder clean-pass rule
            "never reset a streak", "completion needs every confirmed finding",
            # S4a, S4b and S8, S9: context stack
            "withdrawn again when the change it gates did not happen", "`all` mixed with other names is refused",
            "`optimax_stack_handshake_timeout` is a usage error", "keeps its consent when the write fails",
            "carry a legacy manifest over", "are expanded and resolved before the check", "scratch home folder",
            "every python child that the context stack starts", "install one first",
            "quoted for `cmd.exe` on windows", "look-alike inside a multi-line toml string",
            "beside the user and project findings", "the lean-ctx config was not changed", "`<redacted>`",
            "secret-looking command-line options", "withheld when the editor cannot redact it",
            "such as an `optimax_<tool>_command` override", "command is unavailable", "drift messages hide",
            "hooks-trust check reports all four", "makes the context mode state unknown",
            "`receipts.json` is backed up", "a `projects` list that is not a list", "wins over a recorded command",
            "are not duplicates", "collapse to one", "is replaced, not followed", "get unique names",
            "consent updates are locked", "restarts a changed or unhealthy service",
            "matches only its exact script", "whose path has spaces",
        ), "the newest CHANGELOG section")

    def test_newest_section_states_the_controller_error_removal(self):
        self.assertDocHas(normal(self.section()), "`controller-error` is no longer an escape",
                          "the newest CHANGELOG section")

    def test_newest_section_has_a_known_limits_list_with_every_required_limit(self):
        text = normal(self.section())
        self.assertDocHas(text, "known limits.", "the newest CHANGELOG section")
        limits = text.split("known limits.", 1)[1]
        self.assertDocHasAll(limits, (
            "self-implementation", "no model", "256 ledgers", f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds",
            "new session", "stop:0:0", "daemon",
            "optimax_user",
        ), "the Known limits list")

    def test_newest_section_says_context_mode_matches_by_key_or_program(self):
        text = normal(self.section())
        self.assertDocHas(text, "context mode is matched by its canonical `context-mode` key or by its program, "
                                "never by any argument's basename", "the newest CHANGELOG section")
        self.assertNotIn("matched by program, not", text, "the newest CHANGELOG section")

    def test_newest_section_has_upgrade_steps(self):
        text = normal(self.section())
        self.assertDocHasAll(text, ("upgrading from 0.7.5", "claude plugin update optimax@alo-labs",
                                    "codex plugin add optimax@alo-labs-codex", "hooks need review"),
                             "the newest CHANGELOG section")

    def test_newest_section_states_the_batch_four_changes_plainly(self):
        # T5 batch 4: each change is a plain sentence, the review-check switch rule is stated, and no em-dash appears.
        section = self.section()
        self.assertNotIn("—", section, "the newest CHANGELOG section must not use em-dashes")
        text = normal(section)
        self.assertDocHasAll(text, (
            "`optimax_autoactivate=0` does not turn these checks off",       # guard: switch rule (item 5)
            "codex does not fire `userpromptsubmit` for a child's task",     # guard: the live child fact (item 7)
            "a codex review child has no stack-line check",
            "list item on its own line",                                     # guard: review name (T1)
            "the codex task-name label is optional",                         # guard: label (item 6)
            "`ox_<12hex>[_<label>]`",
            "prints the bad graph path in full",                             # MAC-C2-F1 (item 3)
            "carry `--since` one day before the run's launch",              # receipt window (item 8, T2)
            "`abandoned_from_other_session`",                                # abandon note (item 8, T2)
            "`ledger_damaged: false`",                                       # BOM or empty ledger (item 8, T2)
            "`symbolic link refused: <path>`",                               # audit (item 9, T3)
            "`codex_max_bytes` is honoured",                                 # audit (item 9, T3)
            "`(value changed)`",                                             # context stack redaction (T4)
            "hidden values differ: env key",
            "a wording-only repair after the final review needs only the full required checks",  # item 2 / P5-C2R1-03
            "one distinct line (an identical repeat counts once)",
        ), "the newest CHANGELOG section")
        self.assertDocLacks(text, "`ox_<12hex>_<label>`", "the newest CHANGELOG section")


class ChangelogFixRoundDocTests(DocTestCase):
    """0.7.6 fix rounds 9 and 10: each user-visible fix is a plain sentence in the newest CHANGELOG section."""

    def newest(self):
        return normal(ChangelogDocTests().section())

    def test_secret_names_list_pass_pwd_passphrase_and_creds(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the whole words `pat`, `sig`, `pass`, `pwd`, `passphrase` and `creds`',), "the newest CHANGELOG section")

    def test_hook_controller_and_status_commands_use_exclamation_placeholders(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the hook, controller and status commands that `activation.py` prints, use placeholders for paths containing exclamation marks',), "the newest CHANGELOG section")

    def test_stop_reason_drops_the_last_runs_lines_first(self):
        text = self.newest()
        self.assertDocHasAll(text, ("starting with the last run's lines and working backwards", 'the count line, the `assess_json_template` guidance', 'no line is ever cut'), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'whole lines are left out from the middle', "the newest CHANGELOG section")

    def test_no_bytecode_claim_is_scoped_to_scripts_run_as_entry_points(self):
        text = self.newest()
        self.assertDocHasAll(text, ('running one as a script writes no `__pycache__`', 'importing a shipped helper still needs `-b`'), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'so running one writes no `__pycache__`', "the newest CHANGELOG section")

    def test_exact_windows_device_word_is_accepted_by_the_controller(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the controller accepts an id that is exactly a device word', '`aux-model-perf.csv` is not a device'), "the newest CHANGELOG section")

    def test_guard_skips_an_older_ledger_with_a_device_name_id(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the guard skips that ledger, so its deny text never prints a command the controller would refuse',), "the newest CHANGELOG section")

    def test_one_line_json_templates_are_powershell_only(self):
        text = self.newest()
        self.assertDocHasAll(text, ('are for powershell only', 'name a request file for any other shell'), "the newest CHANGELOG section")

    def test_sessionstart_skips_a_cut_short_scan_instead_of_stopping(self):
        text = self.newest()
        self.assertDocHasAll(text, ('or the ledgers could not be listed', 'it no longer stops there: it skips that step and the next id step applies'), "the newest CHANGELOG section")

    def test_sessionstart_stops_at_unknown_holder_only_for_byte_limit(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the only case where it stops at the unknown-holder text', 'falls through to the normal status command'), "the newest CHANGELOG section")

    def test_ladder_docstring_names_v7_default_and_frozen_registry(self):
        text = self.newest()
        self.assertDocHasAll(text, ('names v7 as the current default and v1 to v6 as the frozen registry',), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'documents its registry as v1 to v5', "the newest CHANGELOG section")

    def test_drive_prefix_is_refused_even_when_dot_dot_folds_it_away(self):
        text = self.newest()
        self.assertDocHasAll(text, ('even when `..` segments would fold the prefix away',), "the newest CHANGELOG section")

    def test_execute_languages_opt_in_needs_leanctx_selected(self):
        text = self.newest()
        self.assertDocHasAll(text, ('execute-languages opt-in when leanctx is not installed or not selected',), "the newest CHANGELOG section")

    def test_plan_and_wire_name_overlap_tools_kept_hidden(self):
        text = self.newest()
        self.assertDocHasAll(text, ('`plan` and `wire` name the overlap tools kept hidden while the state is unknown',), "the newest CHANGELOG section")

    def test_verify_warns_instead_of_failing_leanctx_execute_and_search(self):
        text = self.newest()
        self.assertDocHasAll(text, ("instead of failing leanctx's own execute and search tools", 'the retained tools (shell, memory, graph, sessions) still fail'), "the newest CHANGELOG section")

    def test_prepare_example_matches_tier_to_steps(self):
        text = self.newest()
        self.assertDocHasAll(text, ("printed `prepare` example and the `status` executor template no longer offer `design` with an ordinary run's steps", 'older-policy run'), "the newest CHANGELOG section")

    def test_guard_commands_spell_user_as_the_row_one_owner(self):
        text = self.newest()
        self.assertDocHasAll(text, ("spell `--user` as the ledger's row 1 owner does",), "the newest CHANGELOG section")

    def test_stop_hook_keeps_commands_with_a_placeholder(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the stop hook still prints its `on`/`off`, `status` and `abandon` commands, with the placeholder',), "the newest CHANGELOG section")

    def test_guard_corrections_explain_path_placeholders(self):
        text = self.newest()
        self.assertDocHasAll(text, ('standing-default corrections explain windows path placeholders',), "the newest CHANGELOG section")

    def test_review_stack_deny_pins_graphify_out(self):
        text = self.newest()
        self.assertDocHasAll(text, ('pins the graph build output with `graphify_out=graphify-out`',), "the newest CHANGELOG section")

    def test_controller_help_qualifies_ledger_compatibility_for_v7(self):
        text = self.newest()
        self.assertDocHasAll(text, ('help text qualifies its ledger-compatibility claim for v7 ledgers',), "the newest CHANGELOG section")

    def test_abandon_says_the_owner_check_could_not_finish(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the owner check could not finish when the scan of other ledgers is incomplete',), "the newest CHANGELOG section")

    def test_abandon_names_the_stray_ledger_and_exact_root(self):
        text = self.newest()
        self.assertDocHasAll(text, ('names that stray ledger and the `--exact-root` rerun',), "the newest CHANGELOG section")

    def test_doctor_repair_commands_use_the_ledger_spelling(self):
        text = self.newest()
        self.assertDocHasAll(text, ("differs only in letter case use the ledger's own spelling",), "the newest CHANGELOG section")

    def test_off_with_case_variant_id_reports_a_healthy_ledger(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer reports a healthy ledger as repaired on the first `off`', "`ledger_damaged: false` means the result loads under the ledger owner's id"), "the newest CHANGELOG section")

    def test_windows_relocate_remedy_uses_a_request_file(self):
        text = self.newest()
        self.assertDocHasAll(text, ('printed `relocate` remedy on windows uses the request-file form',), "the newest CHANGELOG section")

    def test_windows_stdin_templates_carry_a_powershell_caveat(self):
        text = self.newest()
        self.assertDocHasAll(text, ('powershell-only caveat that names the git bash heredoc alternative',), "the newest CHANGELOG section")

    def test_windows_ledger_and_backup_open_in_binary_mode(self):
        text = self.newest()
        self.assertDocHasAll(text, ('damaged-ledger backup in binary mode, so the backup is the original byte for byte',), "the newest CHANGELOG section")

    def test_sessionstart_status_names_the_holder_spelling(self):
        text = self.newest()
        self.assertDocHasAll(text, ("names the session holder's spelling in `--user`",), "the newest CHANGELOG section")

    def test_unfinished_ledger_listing_asks_once(self):
        text = self.newest()
        self.assertDocHasAll(text, ('automatic user resolution asks once instead of quietly adopting the detected login',), "the newest CHANGELOG section")

    def test_dispatch_adapter_matches_a_prefixed_stored_model_id(self):
        text = self.newest()
        self.assertDocHasAll(text, ('ignoring case, a vendor prefix and surrounding whitespace, and emits that member',), "the newest CHANGELOG section")

    def test_new_project_files_root_is_listed_with_an_older_grant(self):
        text = self.newest()
        self.assertDocHasAll(text, ('as `opt-in: project_files (<root>)` even when an older grant or a grant for another root exists',), "the newest CHANGELOG section")

    def test_wire_drops_fresh_opt_ins_for_unwired_tools(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer keeps a fresh `telemetry_off` or `service` opt-in',), "the newest CHANGELOG section")

    def test_wire_drops_repair_and_disable_opt_ins_without_leanctx(self):
        text = self.newest()
        self.assertDocHasAll(text, ('new `repair_tool_config` or `disable_cm_plugin` opt-ins when leanctx is not wired',), "the newest CHANGELOG section")

    def test_drifting_entry_drops_disable_opt_in_when_plugin_stays(self):
        text = self.newest()
        self.assertDocHasAll(text, ('fresh `disable_cm_plugin` opt-in when the plugin is left enabled',), "the newest CHANGELOG section")

    def test_project_files_is_withdrawn_when_no_project_change(self):
        text = self.newest()
        self.assertDocHasAll(text, ('given to a wire that plans no project change',), "the newest CHANGELOG section")

    def test_install_and_update_drop_opt_ins_without_a_gated_change(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer keep a fresh `--opt-in` when no gated change ran',), "the newest CHANGELOG section")

    def test_unified_diffs_mask_credentials_on_every_changed_line(self):
        text = self.newest()
        self.assertDocHasAll(text, ('mask url passwords and secret query values on every changed line',), "the newest CHANGELOG section")

    def test_env_diffs_keep_unchanged_edge_lines(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer show an unchanged first or last line as changed',), "the newest CHANGELOG section")

    def test_retire_records_disable_opt_in_only_when_it_disables(self):
        text = self.newest()
        self.assertDocHasAll(text, ('records `disable_cm_plugin` only when it disables an enabled context mode plugin',), "the newest CHANGELOG section")

    def test_disabled_tools_receipt_lives_under_the_stack_home(self):
        text = self.newest()
        self.assertDocHasAll(text, ('lives under the stack home (`$optimax_stack_home`, default `~/.optimax/stack/`)',), "the newest CHANGELOG section")

    def test_toml_rerun_command_probes_the_py_launcher(self):
        text = self.newest()
        self.assertDocHasAll(text, ('probes the `py` launcher (`py -3.13`, `py -3.12`, `py -3.11`)',), "the newest CHANGELOG section")

    def test_human_plan_prints_wire_errors(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the human `plan` output prints wire errors', 'as `error:` lines'), "the newest CHANGELOG section")

    def test_launchctl_is_found_through_absolute_path_entries(self):
        text = self.newest()
        self.assertDocHasAll(text, ('find `launchctl` through absolute `path` entries only',), "the newest CHANGELOG section")

    def test_windows_service_starts_the_npm_shims_javascript_entry(self):
        text = self.newest()
        self.assertDocHasAll(text, ('resolves the npm `.cmd` or `.ps1` shim to its javascript entry',), "the newest CHANGELOG section")

    def test_review_graph_docs_cover_read_only_and_unavailable(self):
        text = self.newest()
        self.assertDocHasAll(text, ('a read-only graph directory passes', 'offers `unavailable` only for a tool the guard does not require'), "the newest CHANGELOG section")

    def test_headless_guidance_names_the_advisor_template(self):
        text = self.newest()
        self.assertDocHasAll(text, ('names the advisor one-line template beside the executor and assess templates',), "the newest CHANGELOG section")

    def test_headless_docs_explain_a_denied_controller_command(self):
        text = self.newest()
        self.assertDocHasAll(text, ('a denied controller command leaves the session unset and helper dispatch is denied',), "the newest CHANGELOG section")

    def test_context_stack_docs_explain_withheld_server_log_text(self):
        text = self.newest()
        self.assertDocHasAll(text, ('withholds unstructured agentmemory server-log text and keeps only a safe `eaddrinuse` diagnostic',), "the newest CHANGELOG section")

    def test_site_prepare_sample_lists_six_v7_codex_rungs(self):
        text = self.newest()
        self.assertDocHasAll(text, ("the site's `prepare` sample lists the six v7 codex executor rung indices",), "the newest CHANGELOG section")

    def test_routing_page_says_design_tier_exists_from_v5(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the `design` tier exists from v5 onward, including v7',), "the newest CHANGELOG section")


class ChangelogRound2DocTests(DocTestCase):
    """0.7.6 round 2: each user-visible fix is a plain sentence in the newest CHANGELOG section."""

    def newest(self):
        return normal(ChangelogDocTests().section())

    def test_guard_and_hooks_accept_an_exact_windows_device_word(self):
        text = self.newest()
        self.assertDocHasAll(text, ("the dispatch guard and the hooks now accept a user id that is exactly a windows device word",), "the newest CHANGELOG section")

    def test_install_guide_states_the_unset_session_denial_needs_a_recorded_user_id(self):
        text = self.newest()
        self.assertDocHasAll(text, ("the unset-session denial after a denied `on` needs a standing default on with a recorded user id",), "the newest CHANGELOG section")

    def test_stop_hook_keeps_the_placeholder_note_within_the_limit(self):
        text = self.newest()
        self.assertDocHasAll(text, ("keeps the placeholder substitution note within the 3,000-character limit", "instead of leaving a bare placeholder when the trimmed text is near the limit"), "the newest CHANGELOG section")

    def test_project_files_opt_in_kept_only_when_a_gated_change_happened(self):
        text = self.newest()
        self.assertDocHasAll(text, ("a fresh `project_files` opt-in is withdrawn when the `.gitignore` plan is refused", "the graphify index then fails or never runs", "it is kept only when a gated project change demonstrably happened in that command"), "the newest CHANGELOG section")

    def test_rewire_judges_a_fresh_opt_in_by_work_that_completed(self):
        text = self.newest()
        self.assertDocHasAll(text, ("a blocked lean-ctx rules block no longer keeps `repair_tool_config`", "a successful graphify index keeps `project_files`"), "the newest CHANGELOG section")

    def test_approval_diffs_keep_changes_after_a_secret_query_value(self):
        text = self.newest()
        self.assertDocHasAll(text, ("approval diffs for compact one-line host files no longer hide every change after a secret url query value", "only a double quote ends a hidden query value", "the diff still masks the secret and shows the later change"), "the newest CHANGELOG section")

    def test_unified_diffs_mask_secrets_on_header_like_content_lines(self):
        text = self.newest()
        self.assertDocHasAll(text, ("mask url passwords and secret values even on a changed line whose own text starts with `--` or `++`", "so no credential is shown in `plan`, `doctor` or `wire` diffs for such a line"), "the newest CHANGELOG section")

    def test_hidden_tools_warning_names_the_unreadable_host_config(self):
        text = self.newest()
        self.assertDocHasAll(text, ("the context-stack `leanctx-hidden-tools` warning now names the unreadable host config", "advises python 3.11+ only when a toml config cannot be read for lack of `tomllib`"), "the newest CHANGELOG section")

    def test_plan_and_wire_name_tools_an_earlier_wire_already_hid(self):
        text = self.newest()
        self.assertDocHasAll(text, ("name the leanctx overlap tools kept hidden while the context mode state is unknown, including tools an earlier wire already hid",), "the newest CHANGELOG section")
        self.assertDocLacks(text, "`plan` and `wire` name the overlap tools kept hidden while the state is unknown, including", "the newest CHANGELOG section")

    def test_context_stack_doc_limits_removal_to_receipt_recorded_names(self):
        text = self.newest()
        self.assertDocHasAll(text, ("the context-stack page no longer promises leanctx's execute, search and fetch tools stay available once context mode is unregistered", "only overlap names recorded in optimax's ownership receipt are removed by `wire`", "names without a receipt stay hidden"), "the newest CHANGELOG section")
        self.assertDocLacks(text, "once context mode is not registered anywhere, leanctx's execute, search and fetch tools stay available", "the newest CHANGELOG section")

    def test_controller_reference_no_longer_offers_relocate_for_a_cross_os_ledger(self):
        text = self.newest()
        self.assertDocHasAll(text, ("no longer offers `relocate` as a way to make a cross-os ledger readable by 0.7.4 or 0.7.5", "relocation appends a row without rewriting the metadata root", "update the reader instead"), "the newest CHANGELOG section")













class ChangelogRound3DocTests(DocTestCase):
    """0.7.6 round 3: each user-visible fix is a plain sentence in the newest CHANGELOG section."""

    def newest(self):
        return normal(ChangelogDocTests().section())

    def test_plan_and_wiring_previews_escape_a_non_utf8_line(self):
        text = self.newest()
        self.assertDocHasAll(text, ('show a non-utf-8 line in a managed `.env` or `.gitignore` block as its visible escape', 'instead of a character that cannot be written as utf-8', 'so the diff can be read and copied as text'), "the newest CHANGELOG section")

    def test_install_withdraws_a_fresh_opt_in_when_the_snapshot_or_rewire_fails(self):
        text = self.newest()
        self.assertDocHasAll(text, ('when taking the pre-install snapshot, restoring instruction files, or re-wiring fails after consent was recorded', 'the fresh opt-in is withdrawn instead of staying granted although no gated change ran'), "the newest CHANGELOG section")

    def test_install_keeps_a_fresh_telemetry_off_opt_in_when_already_off(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer withdraw a fresh `telemetry_off` opt-in when leanctx telemetry is already off', 'the already-off state counts as done, so a leanctx-only update keeps it'), "the newest CHANGELOG section")

    def test_install_keeps_execute_languages_when_both_languages_are_allowed(self):
        text = self.newest()
        self.assertDocHasAll(text, ('no longer withdraw a fresh `leanctx_execute_languages` opt-in when lean-ctx is wired and both languages are already allowed', 'so the post-install re-wire keeps it as `wire` does'), "the newest CHANGELOG section")

    def test_install_keeps_repair_tool_config_when_the_config_already_matches(self):
        text = self.newest()
        self.assertDocHasAll(text, ('now keep a fresh `repair_tool_config` opt-in when the lean-ctx config already matches what repair would set and no rules-block write is planned', 'instead of withdrawing it as if no gated work had run', 'a blocked config or rules-block plan, or an unverified lean-ctx handshake, still withdraws it'), "the newest CHANGELOG section")

    def test_install_keeps_project_files_when_the_rewire_did_gated_work(self):
        text = self.newest()
        self.assertDocHasAll(text, ('a fresh `project_files` opt-in is kept when the post-install re-wire writes the `.gitignore` block, finds it already correct, or builds the graphify index', 'it is withdrawn only when none of that gated project work happened'), "the newest CHANGELOG section")

    def test_install_keeps_project_files_when_the_index_ran_after_a_refused_plan(self):
        text = self.newest()
        self.assertDocHasAll(text, ('when the `.gitignore` plan was refused but the graphify index ran in the post-install rewire', 'the planning failure is now reported without withdrawing the fresh root grant'), "the newest CHANGELOG section")

    def test_wiring_withdraws_only_the_failing_host_gate(self):
        text = self.newest()
        self.assertDocHasAll(text, ("no longer withdraws both host gate opt-ins when only one gate's file fails", 'a gate whose change actually applied is kept, and only the failing gate is withdrawn'), "the newest CHANGELOG section")

    def test_user_id_resolver_accepts_a_bare_windows_device_word(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the user id resolver now accepts a bare windows device word such as `aux` as a detected login', 'like the controller does'), "the newest CHANGELOG section")

    def test_receipt_validation_matches_the_effective_model_by_meaning(self):
        text = self.newest()
        self.assertDocHasAll(text, ('matches the effective model and effort by meaning rather than exact spelling', 'without a vendor prefix', 'the requested model and effort must still match exactly'), "the newest CHANGELOG section")

    def test_abandon_keeps_the_owner_check_refusal_and_names_the_stray_ledger(self):
        text = self.newest()
        self.assertDocHasAll(text, ('whose owner scan could not finish now keeps that refusal and names the stray ledger and the `--exact-root` rerun',), "the newest CHANGELOG section")

    def test_help_qualifies_the_replay_claim_for_the_other_path_syntax(self):
        text = self.newest()
        self.assertDocHasAll(text, ("now qualifies the identical-replay claim for ledgers whose recorded roots are in the other system's path syntax", 'matching the cross-os limit for 0.7.4 and 0.7.5 readers'), "the newest CHANGELOG section")

    def test_testing_page_qualifies_its_cross_version_row(self):
        text = self.newest()
        self.assertDocHasAll(text, ('only pre-v7-adoption ledgers replay under the frozen 0.7.5 controller', 'a v7-adopted ledger is refused by controllers before 0.7.6'), "the newest CHANGELOG section")

    def test_review_graph_instructions_state_when_graphify_is_required(self):
        text = self.newest()
        self.assertDocHasAll(text, ('is denied while graphify is required (its command is installed and, when wire consent is recorded, it is wired)', 'the skill offers `unavailable` only for a tool the guard does not require'), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'for a listed tool', "the newest CHANGELOG section")

    def test_install_guide_states_the_argv_rerun_case(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the windows toml re-run case where the arguments cannot be safely pasted into `cmd.exe`', 'the command is the `rerun_argv` array with `--json`, with `rerun` null'), "the newest CHANGELOG section")

    def test_windows_rerun_falls_back_to_a_bare_python311(self):
        text = self.newest()
        self.assertDocHasAll(text, ('if neither a `python3.x` name nor `py` is found, the toml re-run command falls back to a bare `python3.11`', 'now say so instead of implying the `py` launcher is always used'), "the newest CHANGELOG section")

    def test_context_stack_guidance_explains_the_withheld_server_log_text(self):
        text = self.newest()
        self.assertDocHasAll(text, ('keeps only a safe `eaddrinuse` diagnostic reduced from the `server.log` tail', 'withholds other log text as `<redacted>`'), "the newest CHANGELOG section")

    def test_standing_default_wording_names_only_a_root_spawn_as_denied(self):
        text = self.newest()
        self.assertDocHasAll(text, ('now names only a root spawn as denied', 'a nested or inherited-cwd dispatch is not judged against the standing default'), "the newest CHANGELOG section")

class ChangelogRound4DocTests(DocTestCase):
    """0.7.6 round 4: each user-visible fix is a plain sentence in the newest CHANGELOG section."""

    def newest(self):
        return normal(ChangelogDocTests().section())

    def test_codex_dispatch_denial_names_up_to_four_pending_runs_and_points_to_status(self):
        text = self.newest()
        self.assertDocHasAll(text, ('the codex dispatch denial that lists pending runs names the task name for up to four of them', 'says how many more it left out', "points to `status`, which lists every pending run's task name"), "the newest CHANGELOG section")

    def test_run_id_receipt_lookup_finds_the_run_through_a_symlinked_projects_directory(self):
        text = self.newest()
        self.assertDocHasAll(text, ('`--run-id` receipt lookup now finds the run when the claude projects directory is a symlink',), "the newest CHANGELOG section")

    def test_context_stack_page_says_wire_or_repair_under_repair_tool_config_removes_overlap_names(self):
        text = self.newest()
        self.assertDocHasAll(text, ("only overlap names recorded in optimax's ownership receipt are removed by `wire` or `repair` under `repair_tool_config`",), "the newest CHANGELOG section")
        self.assertDocLacks(text, "are removed by `wire`, and", "the newest CHANGELOG section")

class ChangelogRound5DocTests(DocTestCase):
    """0.7.6 round 5: each user-visible fix is a plain sentence in the newest CHANGELOG section."""

    def newest(self):
        return normal(ChangelogDocTests().section())

    def test_review_hooks_accept_unavailable_for_a_tool_the_guard_does_not_require(self):
        text = self.newest()
        self.assertDocHasAll(text, ('for a tool the guard does not require', 'accept `unavailable` for a tool the guard does not require in a partial context-stack setup', 'a launch definition alone no longer makes a tool required'), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'for uninstalled or unwired tools', "the newest CHANGELOG section")

    def test_prepare_example_and_status_template_no_longer_offer_mixed_design_runs(self):
        text = self.newest()
        self.assertDocHasAll(text, ("an ordinary tier with the models or steps of a design run or an older-policy run", "the `status` executor template"), "the newest CHANGELOG section")
        self.assertDocLacks(text, 'an ordinary tier with the steps of a design run', "the newest CHANGELOG section")

    def test_off_and_status_clauses_for_recorded_legacy_session_ids(self):
        text = self.newest()
        self.assertDocHasAll(text, ("`off` names another user's ledger holding the id before checking its form", "`status` prints no prepare or receipt template for a legacy id, which `prepare` and the guard do not accept"), "the newest CHANGELOG section")

    def test_damaged_ledger_off_returns_the_healthy_off_fields(self):
        text = self.newest()
        self.assertDocHasAll(text, ("damaged-ledger `off` returns `source`, `activation`, `execution_contract` and `pending_runs_excluded_by_off` like a healthy `off`", "`null` when no valid prefix can be replayed"), "the newest CHANGELOG section")

    def test_wire_withdraws_a_fresh_repair_when_a_blocked_rules_block_was_its_only_repair_work(self):
        text = self.newest()
        self.assertDocHasAll(text, ("`wire` now also withdraws a fresh `repair_tool_config` when a blocked rules block was its only repair work",), "the newest CHANGELOG section")


class ChangelogRound6DocTests(DocTestCase):
    """0.7.6 round 6: each user-visible fix is a plain sentence in its own CHANGELOG bullet."""

    def bullet(self, start):
        lines = [line for line in ChangelogDocTests().section().splitlines() if line.startswith("- " + start)]
        self.assertEqual(len(lines), 1, f"expected exactly one bullet starting with {start!r}, found {len(lines)}")
        return normal(lines[0])

    def test_b1_prepare_example_and_executor_template_offer_only_preparable_tiers(self):
        text = self.bullet("The guard's printed `prepare` example and the `status` Executor template")
        self.assertDocHasAll(text, ("they offer only the tiers their printed models and steps can prepare",), "the CHANGELOG bullet")
        self.assertDocLacks(text, "or an older-policy run.", "the CHANGELOG bullet")

    def test_b2_status_advisor_template_offers_only_reachable_levels_and_complexities(self):
        text = self.bullet("The guard's printed `prepare` example and the `status` Executor template")
        self.assertDocHasAll(text, ("the `status` advisor template offers only the advice levels and complexities its printed steps can reach",), "the CHANGELOG bullet")
        self.assertDocLacks(text, "can prepare.", "the CHANGELOG bullet")

    def test_b3_status_keeps_assess_templates_for_a_legacy_id(self):
        text = self.bullet("Status and off can inspect and disable recorded legacy session IDs")
        self.assertDocHasAll(text, ("`status` keeps `assess_template` and `assess_json_template` for a legacy id",), "the CHANGELOG bullet")
        self.assertDocLacks(text, "which `prepare` and the guard do not accept.", "the CHANGELOG bullet")

    def test_b4_legacy_assess_refusal_prints_an_accepted_receipt_command(self):
        text = self.bullet("Status and off can inspect and disable recorded legacy session IDs")
        self.assertDocHasAll(text, ("an `assess` refusal for a legacy session prints a receipt command `receipt.py` accepts",), "the CHANGELOG bullet")
        self.assertDocLacks(text, "for a legacy id.", "the CHANGELOG bullet")

    def test_b5_off_or_unset_assess_refusal_names_the_missing_fields_and_forms(self):
        text = self.bullet("An `assess` refusal for an off or unset session")
        self.assertDocHasAll(text, ("names the missing fields and the stdin and `--json` forms instead of pointing at `status` templates it does not print",), "the CHANGELOG bullet")

    def test_b6_damaged_ledger_off_null_when_the_cut_discards_session_rows(self):
        text = self.bullet("Damaged-ledger `off` returns `source`, `activation`")
        self.assertDocHasAll(text, ("or when the rows it cuts away hold this session's rows",), "the CHANGELOG bullet")
        self.assertDocLacks(text, "(`null` when no valid prefix can be replayed).", "the CHANGELOG bullet")

    def test_b7_run_id_receipt_lookup_searches_every_project_folder(self):
        text = self.bullet("`receipt.py claude --run-id`")
        self.assertDocHasAll(text, ("no longer stops after 4,096 project folders with exit 5; it searches every project folder, as `--agent-id` does",), "the CHANGELOG bullet")


class ChangelogRound7DocTests(DocTestCase):
    """0.7.6 round 7: each user-visible fix is a plain sentence in its own CHANGELOG bullet."""

    def bullet(self, start):
        lines = [line for line in ChangelogDocTests().section().splitlines() if line.startswith("- " + start)]
        self.assertEqual(len(lines), 1, f"expected exactly one bullet starting with {start!r}, found {len(lines)}")
        return normal(lines[0])

    def test_d1_prepare_example_and_status_templates_offer_no_refusable_tier(self):
        text = self.bullet("The guard's printed `prepare` example and the `status` Executor template")
        self.assertDocHasAll(text, ("neither offers a tier whose own track would refuse it", "no template prefills a model map `prepare` refuses"), "the CHANGELOG bullet")

    def test_d2_unfinished_listing_still_counts_a_ledger_listed_before_the_cut(self):
        text = self.bullet("When the `model-perf/` listing cannot be finished")
        self.assertDocHasAll(text, ("a ledger listed before the cut still counts",), "the CHANGELOG bullet")
        self.assertFalse(text.endswith("starting a second ledger."), "the CHANGELOG bullet still ends with the old ending")

    def test_d3_competing_roots_sessionstart_uses_holders_listed_before_a_cut(self):
        text = self.bullet("With competing roots, SessionStart uses the holders listed before a listing cut")
        self.assertDocHasAll(text, ("with competing roots, sessionstart uses the holders listed before a listing cut", "an active session found there still wins over a standing default"), "the CHANGELOG bullet")

    def test_d4_wire_without_claude_drops_a_fresh_disable_cm_plugin_opt_in(self):
        text = self.bullet("A `wire` or rewire that does not select Claude")
        self.assertDocHasAll(text, ("a `wire` or rewire that does not select claude", "no longer keeps a fresh `disable_cm_plugin` opt-in"), "the CHANGELOG bullet")

class ChangelogRound8DocTests(DocTestCase):
    """0.7.6 round 8: each user-visible fix is a plain sentence in its own CHANGELOG bullet."""

    def bullet(self, start):
        lines = [line for line in ChangelogDocTests().section().splitlines() if line.startswith("- " + start)]
        self.assertEqual(len(lines), 1, f"expected exactly one bullet starting with {start!r}, found {len(lines)}")
        return normal(lines[0])

    def test_r8a_templates_judge_every_launch_policy_and_advice_level(self):
        text = self.bullet("The guard's printed `prepare` example and the `status` Executor template")
        self.assertDocHasAll(text, (
            "this holds over every executor launch of the track in any session",
            "a model id left under an older policy or by a family dropped from the stored model map",
            "a ledger that has not yet adopted the current policy (judged as `prepare` will see it after adopting)",
            "the `status` advisor template judges each advice level the same way and falls back to placeholder models when no level survives",
        ), "the CHANGELOG bullet")

    def test_r8b_refusal_names_the_unavailable_current_rung(self):
        text = self.bullet("When a track's current rung is not among the supported steps")
        self.assertDocHasAll(text, (
            "and no higher rung is supported, `prepare`'s refusal now names that rung (its family and effort)",
            "says to include it or a higher rung in `available_steps` if the host supports it",
        ), "the CHANGELOG bullet")

class InstallDocTests(DocTestCase):
    def test_install_has_no_stale_release_preamble(self):
        text = read("INSTALL.md")
        for stale in ("v0.2.0", "v0.4.0", "2.1.283", "4a39c1e", "published prerelease"):
            self.assertDocLacks(text, stale, "INSTALL.md")

    def test_install_states_the_python_floor_and_upgrade_commands(self):
        text = normal(read("INSTALL.md"))
        self.assertDocHasAll(text, (
            "python 3.9 or newer", "3.11", "toml",
            "claude plugin marketplace update alo-labs", "claude plugin update optimax@alo-labs",
            "codex plugin add optimax@alo-labs-codex", "can say up to date", "claude plugin list",
        ), "INSTALL.md")
        # 0.7.6 F-P4a1-1: a shown install, wire, repair, update or retire needs --yes (or --dry-run) to run without a TTY.
        for name in ("README.md", "INSTALL.md"):
            self.assertEqual(unguarded_stack_commands(read(name)), [], f"{name} shows a refused stack command")

    def test_every_published_stack_command_is_runnable_as_written(self):
        # 0.7.6: a shown mutating stack.py command needs --yes or --dry-run, or it is refused without a TTY.
        for path in OWNED_DOCS + sorted((ROOT / "skills").glob("*/SKILL.md")) + sorted((ROOT / "skills").glob("*/references/*.md")):
            bad = [c for c in unguarded_stack_commands(path.read_text(encoding="utf-8")) if "--adopt" not in c and "retire --tools all" not in c]
            self.assertEqual(bad, [], f"{path.relative_to(ROOT)} shows a refused stack command")

    def test_install_explains_codex_trust_the_self_test_and_the_user_id(self):
        text = normal(read("INSTALL.md"))
        self.assertDocHasAll(text, (
            "hooks need review", "`sessionstart`", "`pretooluse`", "`stop`", "/hooks", "start a new",
            "ox_guard_selftest", "optimax guard active",
            "optimax_user", "stable id", "daemon", "--user",
        ), "INSTALL.md")

    def test_the_context_stack_path_variable_is_quoted(self):
        # 0.7.6 MAC-C1 (INSTALL.md:85): a plugin folder with a space in its path must still reach the script.
        quoted = 'S="<plugin dir>/skills/context-stack/scripts/stack.py"'
        for name in ("INSTALL.md", "site/content/help/context-stack.md", "site/content/help/upgrading-from-0-6.md",
                     "site/content/docs/context-stack.md"):
            with self.subTest(doc=name):
                self.assertDocHas(read(name), quoted, name)
                self.assertDocLacks(read(name), "\nS=<plugin dir>", name)

    def test_install_documents_the_permission_rule_for_noninteractive_claude(self):
        text = read("INSTALL.md")
        self.assertDocHas(text, "Bash(python3 -I -B ", "INSTALL.md")
        self.assertDocHas(normal(text), "claude -p", "INSTALL.md")
        # r2sl/F-C4-3: the unset-session denial needs a standing default ON with a recorded user id
        # (dispatch_guard._unset_default); an env-only ON without an id allows dispatch and Stop.
        # r3e0/F-C3-1: platforms.md carries the same non-interactive Claude paragraph, so it is pinned here too.
        for name in ("site/content/help/install.md", "INSTALL.md", "skills/optimax/references/platforms.md"):
            with self.subTest(doc=name):
                doc_text = normal(read(name))
                self.assertDocHas(doc_text, "under a standing default on with a recorded user id a denied `on` leaves the session unset", name)
                self.assertDocLacks(doc_text, "under a standing default on a denied `on`", name)


class SkillDocTests(DocTestCase):
    def setUp(self):
        self.text = normal(read("skills/optimax/SKILL.md"))

    def test_marker_rule(self):
        self.assertDocHasAll(self.text, (
            "a line that is exactly `optimax-run: <run_id>`", "one distinct marker",
            "ox_<12hex>[_<label>]", "`ox_unscored_review`", "`ox_unscored_research`",
        ), "SKILL.md")
        self.assertDocLacks(self.text, "ox_unscored_controller_error", "SKILL.md")
        self.assertDocLacks(self.text, "match a pending prepared reservation", "SKILL.md")
        self.assertDocHas(self.text, "no fallback on model and effort", "SKILL.md")

    def test_codex_self_test_step(self):
        self.assertDocHasAll(self.text, ("ox_guard_selftest", "optimax guard active", "start a new codex session",
                                         "`optimax_guard`", "`optimax_autoactivate`", "enabled session and project root",
                                         "hook delivery before diagnosing trust"), "SKILL.md")
        self.assertDocLacks(self.text, "starts, the hooks are not trusted", "SKILL.md")

    def test_helpers_can_start_helpers(self):
        self.assertDocHas(self.text, "helpers can start helpers on both hosts", "SKILL.md")
        self.assertDocHas(self.text, "reserve their runs", "SKILL.md")

    def test_controller_requests_go_on_stdin(self):
        self.assertDocHasAll(self.text, (
            "prepare - <<'eof'", "--json", "no /tmp files", "`p=`", "prepare_template", "assess_template",
            "`prepare_json_template`", "`prepare_advisor_json_template`", "`assess_json_template`",
            "pending_runs",
        ), "SKILL.md")

    def test_assess_abandon_and_stop_hook(self):
        self.assertDocHasAll(self.text, (
            "always assess with the actual receipt", "excluded, never credited",
            "abandon <run_id> --reason", "the stop hook", "a helper is still running",
        ), "SKILL.md")

    def test_claude_dispatch_matches_the_reservation(self):
        self.assertDocHasAll(self.text, ("agent tool", "`model` and `effort`", "general-purpose"), "SKILL.md")

    def test_advisor_stall_policy(self):
        stall = normal(read("skills/optimax/SKILL.md").split("**Advisor stall policy.**", 1)[1].split("\n\n", 1)[0])
        self.assertDocHasAll(stall, (
            "3 minutes", "6 minutes at xhigh", "interrupt", "abandon", "at most one replacement",
            "controller-selected rung", "same consultation floor", "never two advisors at once",
            "report the blocker", "continue independent authorized work", "leave the dependent plan/design unfinalized",
        ), "SKILL.md")
        self.assertDocLacks(stall, "next lower effort", "SKILL.md")
        self.assertDocHas(self.text, "a low task with no plan needs no advisor", "SKILL.md")

    def test_behaviour_rules(self):
        self.assertDocHasAll(self.text, (
            "do not read the references unless a controller command fails",
            "never state a host capability limit you have not tried in this session",
            "quote the first line of a stop and name its source", "never report a block you did not trigger",
            "interrupt a wait before asking the user",
            "casual wording", "only `off` does",
            "run every script as `python3 -i -b`",
        ), "SKILL.md")


class ReferenceDocTests(DocTestCase):
    def test_calculator_documents_the_076_controller_surface(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "abandon <run_id>", "doctor", "doctor --repair", "--exact-root", "--allow-second-user", "--json",
            "prepare -", "assess -", "prepare_template", "prepare_advisor_template", "assess_template",
            "pending_runs", "guard_trust", "guard_self_test", "optimax_lock_timeout",
            "waiting for the project lock", "root_normalized_from", "stray_ledger",
            "assessed_from_other_session", "reported_model_id", "stale_runs", "pending_runs_now_ineligible",
            "ledger_damaged", "--user auto", "snapshot date",
        ), "calculator.md")

    def test_calculator_documents_the_guard_contract(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "exactly `optimax-run: <run_id>`", "code fence", "more than one", "ox_guard_selftest",
            "no model or effort fallback", "agent_type", "`worker`", "followup_task", "send_message",
            "the stop hook", "stop_hook_active", "nested", "base directory", "claude_project_dir",
            "256", f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds", "fails open",
        ), "calculator.md")

    def test_the_step_rule_names_the_advisor_policies_the_ladder_code_accepts(self):
        # 0.7.6 MAC-C1 CL-032: ladder.py accepts an actual step for every contextual Advisor policy, v3 through the current one.
        ladder = read("skills/optimax/scripts/ladder.py")
        lowest = re.search(r'^THIRD_POLICY_VERSION = "optimal-ultra-ladder-v(\d+)"', ladder, re.M)
        current = re.search(r'^POLICY_VERSION = "optimal-ultra-ladder-v(\d+)"', ladder, re.M)
        self.assertTrue(lowest and current, "ladder.py no longer defines the policy versions")
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHas(text, f"for a v{lowest.group(1)} to v{current.group(1)} advisor", "calculator.md")

    def test_platforms_documents_the_076_host_contract(self):
        platforms = read("skills/optimax/references/platforms.md")
        self.assertDocHasAll(platforms, ("only this `PreToolUse` call", "`OPTIMAX_GUARD`", "`OPTIMAX_AUTOACTIVATE`",
                                         "enabled session and project root", "hook delivery before diagnosing trust"),
                             "platforms.md")
        self.assertDocLacks(normal(platforms), "starts, the hooks are not trusted", "platforms.md")
        # ox/F-P4a2-3: under a standing default ON a denied `on` leaves the session unset, so the guard
        # denies every helper dispatch (and Stop blocks once); the deny's `on`/`off` are the denied ones.
        # r2exh/F-C3-1: only a root dispatch is judged against the standing default; a nested or
        # inherited-cwd dispatch is allowed before that check (dispatch_guard.py), so each place
        # must qualify the denial as root-only and state that exemption.
        for name in ("skills/optimax/references/platforms.md", "site/content/help/install.md", "INSTALL.md"):
            with self.subTest(doc=name):
                doc_text = normal(read(name))
                self.assertDocHasAll(doc_text, ("a denied `on` leaves the session unset",
                                                "denies every helper dispatch from the root",
                                                "a nested or inherited-cwd dispatch is not judged against the standing default",
                                                "`optimax_autoactivate=0`"), name)
                self.assertDocLacks(doc_text, "denies every helper dispatch (escapes included)", name)
                self.assertDocLacks(doc_text, "and optimax then stays off without a prompt. allow", name)
        calculator_text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(calculator_text, ("a root spawn is denied",
                                               "a nested or inherited-cwd dispatch is not judged against the standing default"),
                             "calculator.md")
        self.assertDocLacks(calculator_text, "was never activated there. a spawn is denied", "calculator.md")
        text = normal(read("skills/optimax/references/platforms.md"))
        self.assertDocHasAll(text, (
            "collaborationspawn_agent", "agent_type", "ox_guard_selftest", "optimax guard active",
            "hooks need review", "stop:0:0", "claude_project_dir", "followup_task", "send_message", "sendmessage",
            "no model", "optimax_user", "daemon", "claude -p", "bash(python3 -i -b",
        ), "platforms.md")

    def test_references_describe_the_stop_hook(self):
        for name in ("skills/optimax/references/policy.md", "skills/optimax/references/native-modes.md",
                     "skills/optimax/references/parallel-execution.md"):
            text = normal(read(name))
            self.assertDocHas(text, "`stop` hook", name)
            self.assertDocLacks(text, "does not check `sendmessage`", name)

    def test_parallel_execution_says_backslash_write_paths_are_rejected(self):
        text = normal(read("skills/optimax/references/parallel-execution.md"))
        self.assertDocHas(text, "a backslash in a write path raises `valueerror`", "parallel-execution.md")

    def test_parallel_execution_says_drive_letter_write_paths_are_rejected(self):
        text = normal(read("skills/optimax/references/parallel-execution.md"))
        self.assertDocHas(text, "windows drive-letter paths such as `c:/x` or `c:x`", "parallel-execution.md")

    def test_the_revert_paragraph_states_the_track_and_retirement_rules(self):
        # P2a-C3R1-01 and P2a-C3R1-03 (the orchestrator decision: a retirement starts a fresh track).
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "`model revert refused`", "held at any earlier point",
            "including one that a launch replaced in the same epoch",
            "a changed id for a family the track is not running does not start a new epoch",
            "a track that a policy migration retired starts a fresh track", "`policy_migrated`",
        ), "calculator.md")
        self.assertDocLacks(text, "in an earlier epoch", "calculator.md")

    def test_every_documented_controller_flag_exists_in_the_cli(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "skills/optimax/scripts/performance.py"),
                                 "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        documented = ("abandon", "doctor", "--exact-root", "--allow-second-user", "--repair", "--json", "--reason",
                      "--agent-id", "--task-name", "--no-helper-id")
        self.assertDocHasAll(result.stdout, documented, "performance.py --help")
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, documented, "calculator.md")


class MirroredMessageDocTests(DocTestCase):
    """0.7.6 F2: the docs repeat the message wordings users meet (WP-P), and no owned doc keeps the WP-D claim."""

    NO_CHECK_CLAIMS = ("cannot bind the role, tier or model", "no model or effort check at dispatch",
                       "no model check at dispatch", "cannot be caught at dispatch",
                       # 0.7.6 stale: the payload is said to carry no model, so the model cannot be checked at all.
                       "payload carries no model", "payload carries none", "cannot bind the model of a helper",
                       "cannot check the role, tier or model", "cannot bind a run's role, tier or model")

    def test_assess_refusals_are_documented(self):
        for name in ("site/content/help/troubleshooting.md", "skills/optimax/references/calculator.md"):
            self.assertDocHasAll(normal(read(name)), ("is already assessed (score", "nothing recorded",
                                                       "from the helper's receipt"), name)

    def test_user_auto_no_id_message_is_documented(self):
        for name in ("site/content/help/troubleshooting.md", "skills/optimax/references/calculator.md"):
            self.assertDocHasAll(normal(read(name)), ("found no user id", "ask the user for their optimax user id",
                                                       "on --user <your-id> --platform"), name)

    def test_claude_model_and_effort_deny_is_documented(self):
        for name in ("skills/optimax/SKILL.md", "skills/optimax/references/calculator.md",
                     "skills/optimax/references/platforms.md", "site/content/help/limits.md"):
            self.assertDocHasAll(normal(read(name)), ("but this agent call asks for", "pass model: <family>",
                                                       "backstop"), name)

    def test_codex_foreign_marker_denies_are_documented(self):
        for name in ("skills/optimax/references/platforms.md", "site/content/help/troubleshooting.md"):
            self.assertDocHasAll(normal(read(name)), ("prepared for claude, not codex",
                                                       "belongs to another session"), name)

    def test_no_bytecode_flag_is_documented(self):
        for name in ("skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md"):
            self.assertDocHas(read(name), "sys.dont_write_bytecode", name)

    def test_no_owned_doc_or_newest_section_keeps_the_no_check_claim(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            for claim in self.NO_CHECK_CLAIMS:
                self.assertDocLacks(text, claim, str(path.relative_to(ROOT)))
        head = read("CHANGELOG.md")
        section = normal(head[head.index("\n## ") + 1:head.index("\n## ", head.index("\n## ") + 1)])
        for claim in self.NO_CHECK_CLAIMS:
            self.assertDocLacks(section, claim, "the newest CHANGELOG section")
        self.assertDocHasAll(section, ("is already assessed (score", "found no user id",
                                       "prepared for claude, not codex", "but this agent call asks for",
                                       "sys.dont_write_bytecode"), "the newest CHANGELOG section")


TESTING_PAGE = "site/content/docs/testing-and-verification.md"
# One row per test file and the current collection total that the rows sum to.
TESTING_ROW = re.compile(r"^\| `(test_\w+\.py)` \| (\d+) \|", re.MULTILINE)
TESTING_TOTAL = re.compile(r"The current source tree collects ([\d,]+) tests")


def collected_counts():
    """Test cases per tests/test_*.py as unittest.TestLoader collects them: skipped tests count, subtests do not."""
    tests = ROOT / "tests"
    counts, errors = {}, []
    for path in sorted(tests.glob("test_*.py")):
        loader = unittest.TestLoader()
        suite = loader.discover(str(tests), pattern=path.name, top_level_dir=str(tests))
        counts[path.name] = suite.countTestCases()
        errors.extend(str(error) for error in loader.errors)
    return counts, errors


class TestingPageCountDocTests(DocTestCase):
    def test_every_test_file_has_a_row_on_the_testing_page(self):
        listed = {name for name, _ in TESTING_ROW.findall(read(TESTING_PAGE))}
        on_disk = {path.name for path in (ROOT / "tests").glob("test_*.py")}
        self.assertEqual(sorted(on_disk - listed), [], "test files with no row on the testing page")

    def test_no_stale_count_wording_remains_on_the_testing_page(self):
        text = read(TESTING_PAGE)
        for stale in ("1178", "pytest", "per-file run for 0.7.5", "were not refreshed"):
            self.assertDocLacks(text, stale, TESTING_PAGE)

    def test_the_page_states_when_the_python_suite_skips_a_test(self):
        # 0.7.6 P5-R1-03: the counts stay as they are until release; the page says which tests skip, and when.
        text = normal(read(TESTING_PAGE))
        self.assertDocHas(text, "### skipped tests", TESTING_PAGE)
        self.assertDocHasAll(text, (
            "python 3.11", "python 3.10", "posix", "`os.name == \"nt\"`", "`git`", "`/usr/bin/python3`",
            "symlinks", "case-sensitive", "case-insensitive", "fifo", "too slow to time", "not counted",
        ), TESTING_PAGE)

    def test_crossversion_skips_distinguish_bundled_fixture_from_local_tag(self):
        fixture_dir = (ROOT / "tests/fixtures/controller").relative_to(ROOT)
        self.assertTrue((ROOT / fixture_dir / "v075/performance.py").is_file())
        self.assertDocHasAll(normal(read(TESTING_PAGE)), (
            f"`{fixture_dir}/v075/`", "hash-pinned", "no git history",
            "the frozen 0.7.5 controller need python 3.10 or newer", "local `v0.7.4` tag is absent",
        ), TESTING_PAGE)

    def test_crossversion_row_qualifies_replay_for_pre_v7_ledgers(self):
        # r2e0/F-C4-1: only pre-v7-adoption ledgers replay under pre-0.7.6 controllers;
        # a v7-adopted ledger is refused (tests/test_performance_crossversion.py docstring).
        row = next(line for line in read(TESTING_PAGE).splitlines()
                   if line.startswith("| `test_performance_crossversion.py`"))
        text = normal(row)
        self.assertDocHasAll(text, (
            "pre-v7-adoption", "have not adopted v7", "mixed ledger written by both",
            "v7-adopted ledger is refused by controllers before 0.7.6",
            "pre-adoption", "new abandon rows", "replay under 0.7.4",
        ), TESTING_PAGE)
        self.assertDocLacks(text, "0.7.6 ledgers replayed by the frozen 0.7.5 controller", TESTING_PAGE)

    def test_the_rows_sum_to_the_collection_total(self):
        text = read(TESTING_PAGE)
        total = TESTING_TOTAL.search(text)
        self.assertTrue(total, "the page must state 'The current source tree collects N tests'")
        rows = sum(int(count) for _, count in TESTING_ROW.findall(text))
        self.assertEqual(rows, int(total.group(1).replace(",", "")))

    def test_each_row_is_the_count_unittest_collects_for_its_file(self):
        # P5-C2R1-01: the page cannot drift from the suite; the counts come from unittest.TestLoader, skips included.
        counts, errors = collected_counts()
        self.assertEqual(errors, [], "a test module does not import")
        rows = {name: int(count) for name, count in TESTING_ROW.findall(read(TESTING_PAGE))}
        differing = {name: (rows.get(name), counts[name]) for name in counts if rows.get(name) != counts[name]}
        self.assertEqual(differing, {}, "rows that differ from unittest.TestLoader (page, collected)")

    def test_the_collection_total_is_the_count_unittest_collects_for_the_suite(self):
        counts, _ = collected_counts()
        total = TESTING_TOTAL.search(read(TESTING_PAGE))
        self.assertTrue(total, "the page must state the collection total")
        self.assertEqual(int(total.group(1).replace(",", "")), sum(counts.values()))


class UserIdDocTests(DocTestCase):
    """0.7.6 WP-U: the automatic user id is documented where users and agents meet it, and the old source is gone."""

    SOURCES = ("github", "gitlab")
    NEVER = ("user.email", "user.name")

    def test_calculator_documents_the_resolution_and_its_output_fields(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "`--user` is optional", "--pin-user", "activation.py user", "`user_source`", "`user_note`",
            "identity.json", "session_ledger", "needs a choice", "`optimax_user`", "lowercased",
            "never uses the network", "output only",
        ), "calculator.md")

    def test_an_unfinished_ledger_listing_stops_with_the_choice(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        sentence = next((part for part in re.split(r"(?<=[.!?])\s+", text) if "cannot all be listed" in part), "")
        self.assertDocHasAll(sentence, ("model-perf/", "4,096", "2.5 s", "needs a choice"), "calculator.md")

    def test_the_pin_file_location_and_privacy_are_documented(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (".git/optimax/", ".optimax/", "never committed", "owner-checked"), "calculator.md")

    def test_the_sources_are_github_and_gitlab_and_never_git_email_or_the_os_user(self):
        for name in ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md", "INSTALL.md",
                     "site/content/help/install.md", "site/content/help/your-data.md",
                     "site/content/docs/ledger-and-controller.md"):
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocHasAll(text, ("github", "gitlab", "user.email", "user.name"), name)
                self.assertDocHas(text, "os user name", name)
        # 0.7.6 F-P2b-1: `activation.py user` passes allow_git=False, so it never reads git github.user, while the
        # SessionStart hook and the controller do. Each doc that describes the command must say so, and must not keep
        # the wording that claims it shows the same resolution as the hook and the controller.
        claim = ("skips the git github.user lookup (it never starts git)", "the hook and the controller would find")
        overclaims = ("the user id optimax would use; read-only", "prints the same resolution", "prints the resolution read-only.")
        for name in ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
                     "site/content/docs/ledger-and-controller.md", "site/content/help/troubleshooting.md"):
            text = normal(read(name)).replace("`", "")
            with self.subTest(doc=name):
                self.assertDocHasAll(text, claim, name)
                for stale in overclaims:
                    self.assertDocLacks(text, stale, name)

    def test_no_doc_names_a_ledger_file_name_as_an_id_source(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            for stale in ("stable id already in the project's ledger file name", "id from an existing ledger file name",
                          "the `<user>` part of an existing"):
                with self.subTest(doc=str(path.relative_to(ROOT)), phrase=stale):
                    self.assertDocLacks(text, stale, str(path.relative_to(ROOT)))

    def test_skill_step_one_names_the_automatic_id_and_still_never_invents_one(self):
        text = normal(read("skills/optimax/SKILL.md"))
        step = text.split("1. identify the host", 1)[1].split("2. read", 1)[0]
        self.assertDocHasAll(step, ("github", "gitlab", "`--user` is optional", "ask the user for their id once",
                                    "never invent", "user.email"), "SKILL.md step 1")

    def test_the_user_facing_pages_explain_it(self):
        for name in ("INSTALL.md", "site/content/help/install.md", "site/content/help/faq.md",
                     "site/content/help/troubleshooting.md"):
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocHasAll(text, ("github", "gitlab", "optimax_user"), name)

    def test_troubleshooting_covers_the_choice_stop_and_the_pin(self):
        text = normal(read("site/content/help/troubleshooting.md"))
        self.assertDocHasAll(text, ("needs a choice", "--pin-user", "identity.json", "activation.py user"),
                             "troubleshooting.md")
        name = "site/content/help/troubleshooting.md"
        identity = next(line for line in read(name).splitlines() if "**Wrong user id detected.**" in line)
        self.assertDocHasAll(identity, (
            "prints `user_id` and `source`", "reports `user` and `user_source`",
            "A non-`auto` `--user` takes precedence over `OPTIMAX_USER`",
        ), name)
        install_identity = next(line for line in read("INSTALL.md").splitlines() if "stable user id:" in line)
        self.assertDocHasAll(install_identity, (
            "takes precedence during automatic resolution", "A non-`auto` `--user` overrides it",
        ), "INSTALL.md")
        for label, paragraph in ((name, identity), ("INSTALL.md", install_identity)):
            self.assertDocLacks(paragraph, "always wins", label)

    def test_the_changelog_names_the_feature_and_its_known_limits(self):
        text = read("CHANGELOG.md")
        text = normal(text[:text.index("\n## ", text.index("\n## ") + 1)])
        self.assertDocHasAll(text, ("automatic user id", "identity.json", "--pin-user", "activation.py user",
                                    "identity.py", "glab", "not verified"), "the newest CHANGELOG section")

    def test_the_readme_install_section_explains_automatic_id_and_continuity(self):
        text = normal(read("README.md"))
        self.assertDocHasAll(text, ("resolves your user id automatically", "unsynced history",
                                    "continuing an existing ledger", "--pin-user"), "README.md")


class NoOtherProductDocTests(DocTestCase):
    # Built from fragments, so this file never spells the names it forbids.
    OTHER_PRODUCT = re.compile("sil" + "ver" + r"[\s_-]?" + "bul" + "let", re.IGNORECASE)
    HYPHENATED_NAME = re.compile("exo" + "-kernel", re.IGNORECASE)
    # One word of the name on its own is refused too (the word has no other use in the tracked files).
    LONE_FRAGMENT = re.compile(r"\b" + "sil" + "ver" + r"\b", re.IGNORECASE)
    PATTERNS = (OTHER_PRODUCT, LONE_FRAGMENT, HYPHENATED_NAME)

    @staticmethod
    def tracked_text_files():
        """(path, text) for every git-tracked file that is text, excluding node_modules; a walk is the fallback."""
        try:
            listing = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
            names = [name for name in listing.decode("utf-8", "surrogateescape").split("\0") if name]
        except (OSError, subprocess.CalledProcessError):
            names = [str(path.relative_to(ROOT)) for path in ROOT.rglob("*") if path.is_file()
                     and not {".git", "node_modules", "dist", "__pycache__"} & set(path.relative_to(ROOT).parts)]
        for name in names:
            if "node_modules" in Path(name).parts:
                continue
            data = (ROOT / name).read_bytes()
            if b"\0" in data:
                continue  # binary
            try:
                yield name, data.decode("utf-8")
            except UnicodeDecodeError:
                continue

    def test_a_lone_word_of_the_forbidden_name_is_refused_as_the_full_name_is(self):
        # 0.7.6 P5-R1-01: a partial literal such as one word of the name is an offence too.
        lone = "Sil" + "ver"
        sample = f'assertNotIn("{lone}", text)'
        self.assertTrue(any(pattern.search(sample) for pattern in self.PATTERNS),
                        "a lone word of the forbidden name passes the repo-wide check")

    def test_no_tracked_text_file_names_another_product_or_the_hyphenated_name(self):
        offenders = []
        checked = 0
        for name, text in self.tracked_text_files():
            checked += 1
            for pattern in self.PATTERNS:
                for match in pattern.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    offenders.append(f"{name}:{line}: {match.group(0)}")
        self.assertTrue(checked > 100, f"only {checked} tracked text files were read")
        self.assertEqual(offenders, [], "tracked files name another product or spell the hyphenated name:\n"
                         + "\n".join(offenders))


class StyleTests(DocTestCase):
    def test_owned_docs_use_no_em_dash(self):
        em_dash = chr(0x2014)
        offenders = [str(path.relative_to(ROOT)) for path in OWNED_DOCS
                     if em_dash in path.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [], "owned docs must not contain an em dash")


class StaleClaimDocTests(DocTestCase):
    """0.7.6 review findings: each stale sentence named here must not come back, and its replacement must be present."""

    def owned_text(self, name):
        return normal(read(name))

    def test_no_doc_says_the_hook_is_the_only_hook_shipped(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            for stale in ("the only hook shipped", "only hook shipped is", "the only hook that ships"):
                with self.subTest(doc=str(path.relative_to(ROOT)), phrase=stale):
                    self.assertDocLacks(text, stale, str(path.relative_to(ROOT)))
        self.assertDocHas(self.owned_text("skills/optimax/references/calculator.md"), "four read-only hooks",
                          "calculator.md")

    def test_no_doc_says_the_hook_only_checks_the_model_perf_folder_exists(self):
        stale = ("existence check only", "never scans `model-perf/`", "only checks that the folder exists",
                 "checked for existence only", "checks whether the `model-perf/` folder exists and reads")
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            for phrase in stale:
                with self.subTest(doc=str(path.relative_to(ROOT)), phrase=phrase):
                    self.assertDocLacks(text, phrase, str(path.relative_to(ROOT)))

    def test_hook_module_documents_the_conditional_read_only_session_id_search(self):
        path = "skills/optimax/scripts/activation.py"
        module_doc = ast.get_docstring(ast.parse(read(path)))
        self.assertDocHasAll(normal(module_doc), ("read-only scan", "session-control events", "no standing default",
                                                  "without opening a ledger"), path)

    def test_the_homepage_steps_trust_all_four_hooks_and_name_the_enforcement_points(self):
        text = normal(read("site/src/index.html"))
        self.assertDocLacks(text, "after trusting the hook with /hooks", "index.html")
        self.assertDocHasAll(text, ("trust the four optimax hooks", "start a new session", "helper dispatch and follow-ups",
                                    "block a stop with open runs", "enforce review rules"), "index.html")

    def test_the_upgrade_page_does_not_say_codex_keeps_trust_across_a_plugin_upgrade(self):
        # 0.7.6 MAC-C1 CL-020: Codex resets hook trust on every plugin upgrade, even when the hook file is unchanged.
        text = self.owned_text("site/content/help/upgrading-from-0-6.md")
        self.assertDocLacks(text, "so its earlier trust stays valid", "upgrading-from-0-6.md")
        self.assertDocHas(text, "resets hook trust", "upgrading-from-0-6.md")

    def test_context_stack_pages_name_the_stop_hook_trust_key(self):
        for name in ("site/content/docs/context-stack.md", "site/content/help/context-stack.md"):
            text = normal(read(name))
            self.assertDocHas(text, "`stop` hook", name)
        self.assertDocHas(normal(read("site/content/docs/context-stack.md")), "stop:0:0", "context-stack.md")
        self.assertDocLacks(normal(read("site/content/docs/context-stack.md")),
                            "the verify codex note names only", "context-stack.md")

    def test_context_stack_retrust_instructions_name_every_plugin_hook(self):
        events = json.loads(read("hooks/hooks.json"))["hooks"]
        for name in ("site/content/docs/context-stack.md", "site/content/help/context-stack.md",
                     "skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md"):
            with self.subTest(name=name):
                text = normal(read(name))
                self.assertDocHasAll(text, tuple("`%s`" % event.lower() for event in events), name)
                self.assertDocHas(text, "`pretooluse` dispatch guard", name)
        text = read("site/content/docs/context-stack.md")
        for event in events:
            self.assertIn(hook_key(event), text)
        self.assertRegex(read("site/content/help/install.md"), r"(?m)^### Trust the hooks in Codex$")
        trust_url = "https://optimax.alolabs.dev/help/install/#trust-the-hooks-in-codex"
        for name in ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md"):
            with self.subTest(name=name):
                self.assertDocHas(read(name), f"[Trust the hooks]({trust_url})", name)

    def test_the_guard_opt_out_turns_off_the_stop_hook_too(self):
        readme = self.owned_text("README.md")
        self.assertDocLacks(readme, "turns off the dispatch guard only", "README.md")
        self.assertDocHas(readme, "turns off the dispatch guard and the `stop` hook", "README.md")
        troubleshooting = self.owned_text("site/content/help/troubleshooting.md")
        self.assertDocLacks(troubleshooting, "only the dispatch check goes away", "troubleshooting.md")
        self.assertDocHas(troubleshooting, "the `stop` hook", "troubleshooting.md")

    def test_no_check_claim_replacements_are_in_place(self):
        # Replacement sentences: what the guard checks, and when, as limits.md states it.
        for name in ("README.md", "skills/optimax/SKILL.md", "site/content/help/troubleshooting.md",
                     "site/content/docs/hosts-and-native-modes.md", "site/content/docs/architecture.md"):
            with self.subTest(doc=name):
                self.assertDocHas(self.owned_text(name), "only when the call carries them", name)

    def test_off_wording_claims_only_what_the_controller_does(self):
        for name in ("skills/optimax/references/calculator.md", "site/content/help/session-controls.md"):
            text = self.owned_text(name)
            self.assertDocLacks(text, "off always works", name)
            self.assertDocHasAll(text, ("header is intact", "doctor --repair"), name)

    def test_abandon_does_not_promise_a_right_user_message_the_controller_may_not_give(self):
        text = self.owned_text("skills/optimax/references/calculator.md")
        self.assertDocLacks(text, "names the right `--user`", "calculator.md")
        self.assertDocHas(text, "a run another user prepared", "calculator.md")

    def test_the_agent_tool_accepts_any_claude_model_and_effort(self):
        text = self.owned_text("skills/optimax/SKILL.md")
        self.assertDocHasAll(text, ("the agent tool accepts any claude model and effort", "failed attempt",
                                    "in this session"), "SKILL.md")

    def test_platforms_does_not_describe_an_agent_alias_for_codex(self):
        text = self.owned_text("skills/optimax/references/platforms.md")
        self.assertDocLacks(text, "its `agent` alias", "platforms.md")
        self.assertDocHas(text, "flattened `collaborationspawn_agent`", "platforms.md")

    def test_limits_uses_early_release_wording_everywhere(self):
        text = self.owned_text("site/content/help/limits.md")
        self.assertDocLacks(text, "prerelease", "limits.md")
        self.assertDocHas(text, "early release", "limits.md")

    def test_website_search_typo_rule_names_the_two_typo_case(self):
        self.assertDocHas(self.owned_text("site/content/docs/website.md"), "two typos", "website.md")

    def test_glossary_defines_the_migrate_command(self):
        self.assertDocHas(read("site/content/help/glossary.md"), "| `migrate` |", "glossary.md")

    def test_no_owned_doc_keeps_the_p_shell_variable_form_of_the_controller_command(self):
        for name in ("site/content/docs/ledger-and-controller.md", "site/content/docs/team-sync.md"):
            text = read(name)
            self.assertNotIn("P=/path/to/optimax", text, name)
            self.assertIn("python3 -I -B /path/to/optimax/skills/optimax/scripts/performance.py", text, name)

    def test_the_homepage_says_optimax_is_an_early_release(self):
        self.assertDocHas(normal(read("site/src/index.html")), "optimax is an early release", "index.html")


class SessionPolicySnippetTests(DocTestCase):
    """0.7.6 P5-07: the example that imports session_policy must run under `python3 -I -B` and write no bytecode."""

    @_hostcase.needs_symlinks
    @_hostcase.posix_only('the example is a bash block')
    def test_the_session_policy_example_is_a_shell_block_that_runs_isolated_without_bytecode(self):
        text = read("skills/optimax/references/calculator.md")
        blocks = re.findall(r"```(\w*)\n(.*?)```", text, re.S)
        found = [(lang, code) for lang, code in blocks if "session_policy" in code]
        self.assertTrue(found, "calculator.md has no session_policy example")
        lang, code = found[0]
        self.assertIn(lang, ("sh", "bash"), "the example must be a shell block that runs `python3 -I -B`")
        self.assertIn("python3 -I -B", code)
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            shutil.copytree(ROOT / "skills", copy / "skills", ignore=shutil.ignore_patterns("__pycache__"))
            shim = Path(tmp) / "bin"
            shim.mkdir()
            (shim / "python3").symlink_to(sys.executable)
            env = dict(os.environ, PATH=f"{shim}{os.pathsep}{os.environ.get('PATH', '')}")
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            result = subprocess.run(["bash", "-e", "-c", code], cwd=copy, env=env, capture_output=True, text=True,
                                    timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])
            self.assertTrue(result.stdout.strip(), "the example printed nothing")
            leftovers = sorted(str(path.relative_to(copy)) for path in copy.rglob("__pycache__"))
            self.assertEqual(leftovers, [], "the example wrote bytecode")


DEV_COMMAND = re.compile(r"python3((?:\s+-[A-Za-z]+)*)\s+(-m\s+unittest|(?:\S*/)?build_release\.py)")


class DevCommandDocTests(DocTestCase):
    """0.7.6 P5-15: the documented developer commands run with -B, and the builder with -I -B."""

    def owned_instruction_docs(self):
        return [ROOT / "README.md", ROOT / "INSTALL.md", *sorted((ROOT / "site/content").rglob("*.md")),
                *sorted((ROOT / "skills").rglob("*.md"))]

    def test_every_documented_test_or_build_command_passes_the_no_bytecode_flags(self):
        offenders, checked = [], 0
        for path in self.owned_instruction_docs():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for call in DEV_COMMAND.finditer(line):
                    checked += 1
                    flags = set(call.group(1).split())
                    needed = {"-B"} | ({"-I"} if "build_release" in call.group(2) else set())
                    if not needed <= flags:
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertTrue(checked >= 4, "the developer commands were not found")
        self.assertEqual(offenders, [], "documented commands must run with -B (and build_release.py with -I -B):\n"
                         + "\n".join(offenders))

    def test_the_readme_test_command_is_the_no_bytecode_form(self):
        self.assertDocHas(read("README.md"), "python3 -B -m unittest discover -s tests", "README.md")
        self.assertDocHas(read("README.md"), "python3 -I -B build_release.py --output dist", "README.md")


class CountDocTests(DocTestCase):
    """0.7.6 P5-10/P5-11: no page but the testing page states a suite count, and the testing page says four hooks."""

    COUNT = re.compile(r"\b\d{1,3}(?:,\d{3})+ tests\b|\b\d{3,} tests\b")

    def test_no_page_outside_the_testing_page_states_a_suite_count(self):
        for name in ("README.md", "INSTALL.md", "site/content/docs/contributing.md", "site/content/docs/releasing.md",
                     "site/content/docs/website.md", "skills/optimax/SKILL.md"):
            self.assertIsNone(self.COUNT.search(read(name)), f"{name} states a suite count; point to the testing page")

    def test_the_testing_page_describes_four_hooks(self):
        text = normal(read(TESTING_PAGE))
        self.assertDocLacks(text, "both hooks", TESTING_PAGE)
        self.assertDocLacks(text, "three hooks", TESTING_PAGE)
        self.assertDocHas(text, "four hooks", TESTING_PAGE)


class HookCountDocTests(DocTestCase):
    """0.7.6 batch 3: Optimax ships four hooks (SessionStart, PreToolUse, UserPromptSubmit and Stop). Every doc that
    counts them says four, names the four Codex trust keys, and says what the review prompt check does."""

    # "three hooks", "three read-only hooks", "all three Optimax hooks"; not "three-day-old snapshot ... hook routing".
    THREE_HOOKS = re.compile(r"\bthree\s+(?:(?:read-only|optimax|codex|plugin|new|all|the|of)\s+)*hooks?\b",
                             re.IGNORECASE)

    def test_no_current_doc_says_three_hooks(self):
        paths = [*OWNED_DOCS, *sorted((ROOT / "docs").rglob("*.md")), *sorted((ROOT / "site/src").glob("*.html"))]
        offenders = []
        for path in paths:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if self.THREE_HOOKS.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:120]}")
        self.assertEqual(offenders, [], "docs still count three hooks:\n" + "\n".join(offenders))

    def test_the_newest_section_upgrade_step_two_lists_all_four_codex_trust_keys(self):
        step = ChangelogDocTests().section().split("\n2. ", 1)[1].split("\n3. ", 1)[0]
        for key in CODEX_KEYS:
            self.assertDocHas(step, key, "the 0.7.6 upgrade step 2")

    def test_the_readme_and_the_hosts_page_list_all_four_codex_trust_keys(self):
        for name in ("README.md", "site/content/docs/hosts-and-native-modes.md"):
            for key in CODEX_KEYS:
                self.assertDocHas(read(name), key, name)

    def test_the_install_guide_says_what_the_review_prompt_check_blocks_and_that_it_is_confirmed_on_codex(self):
        text = normal(read("INSTALL.md"))
        self.assertDocHasAll(text, ("`userpromptsubmit`", "`optimax-stack:`", "codex cli 0.173.0", "confirmed live"),
                             "INSTALL.md")
        self.assertDocLacks(text, "not confirmed live", "INSTALL.md")


TIMING_PAGES = ("skills/optimax/references/calculator.md", "site/content/help/troubleshooting.md",
                "site/content/help/limits.md", "site/content/help/your-data.md",
                "site/content/docs/ledger-and-controller.md")


class TimingDocTests(DocTestCase):
    """0.7.6 batch 3 (P5-R1-02, P1-R1-02): the seconds the docs give for the guard and the hook are the seconds the
    code uses. The numbers come from the scripts, so a changed constant fails here until the docs follow."""

    def test_every_guard_scan_figure_is_the_scan_constant(self):
        scan = f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds"
        for name in TIMING_PAGES:
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertDocHas(text, "256", name)
                self.assertDocHas(text, scan, name)
                self.assertDocLacks(text, "2.5 seconds", name)

    def test_the_guard_stdin_deadline_is_the_guard_constant(self):
        deadline = f"{code_seconds(GUARD_SCRIPT, '_STDIN_DEADLINE')} second"
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHas(text, f"{deadline} deadline", "calculator.md")
        self.assertDocLacks(text, "3.5 second deadline", "calculator.md")
        self.assertDocHas(text, "caps the payload at 25 mib of stdin", "calculator.md")
        self.assertDocHas(text, "above that cap is denied unless optimax_guard=0", "calculator.md")
        self.assertDocLacks(text, "allowed unjudged", "calculator.md")

    def test_the_newest_section_gives_the_guard_and_hook_limits_as_the_code_has_them(self):
        section = normal(ChangelogDocTests().section())
        guard_stdin = f"{code_seconds(GUARD_SCRIPT, '_STDIN_DEADLINE')} second"
        hook_stdin = f"{code_seconds(HOOK_SCRIPT, '_STDIN_DEADLINE')} second"
        scan = f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds"
        self.assertDocHasAll(section, (guard_stdin, hook_stdin, scan, f"256 ledgers or {scan}"),
                             "the newest CHANGELOG section")
        self.assertDocLacks(section, "2.5 seconds", "the newest CHANGELOG section")
        self.assertDocLacks(section, "same 3.5 second limit as the guard", "the newest CHANGELOG section")


class LinkedWorktreeSyncDocTests(DocTestCase):
    def test_team_sync_distinguishes_session_ledger_and_worktree_copy(self):
        text = normal(read("site/content/docs/team-sync.md"))
        self.assertDocHasAll(text, (
            "session run from a linked worktree records its ledger in the primary checkout",
            "syncing from the worktree acts on the worktree's own committed copy",
            "rerun with the primary checkout as `projectroot`",
        ), "team-sync.md")


class SyncNoLedgerDocTests(DocTestCase):
    """0.7.6 MAC-C1 CL-013: with no ledger yet, sync and reconcile change nothing and exit 0 with `no_ledger`; the
    session_not_on refusal is for a ledger that does not show the session on."""

    def test_the_calculator_says_no_ledger_exits_zero_and_is_not_session_not_on(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHas(text, "with no ledger yet, `sync` and `reconcile` change nothing and return the reason `no_ledger` with exit 0, not `session_not_on`",
                          "calculator.md")

    def test_the_policy_and_team_sync_pages_keep_the_no_ledger_case(self):
        for name in ("skills/optimax/references/policy.md", "site/content/docs/team-sync.md"):
            self.assertDocHas(normal(read(name)), "no ledger yet", name)


class ReceiptFailureDocTests(DocTestCase):
    """Close a finished helper without a receipt without inventing an assessment."""

    PAGES = ("skills/optimax/SKILL.md", "skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md",
             "README.md", "site/content/docs/hosts-and-native-modes.md")

    def test_pages_close_finished_runs_without_a_receipt_via_abandon(self):
        for name in self.PAGES:
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocHas(text, "requested-only attribution", name)
                self.assertDocHas(text, "`abandon`", name)
                for stale in ("still assess", "still `assess`", "still assessed"):
                    self.assertDocLacks(text, stale, name)


class RoadmapDocTests(DocTestCase):
    """0.7.6 P5-13: the public roadmap follows the plan in docs/next."""

    ROW = re.compile(r'^\| \*{0,2}(\d+\.\d+|Later)(?:, "([^"]+)")?\*{0,2} \|', re.M)

    def plan_rows(self, text):
        return {(version, name or None) for version, name in self.ROW.findall(text)}

    def test_the_release_table_names_the_same_releases_as_the_plan(self):
        plan = self.plan_rows(read("docs/next/product-vision.md"))
        self.assertEqual(self.plan_rows(read("site/content/docs/roadmap.md")), plan)
        self.assertIn(("0.8", "Routing that is never skipped silently"), plan)

    def test_the_roadmap_plans_0_8_onward_from_the_0_7_5_baseline_and_cites_the_decision_range(self):
        # 0.7.6 P5-R1-04: 0.7.6 is shipped, so the plan is for 0.8 and later, measured against the 0.7.5 baseline.
        text = read("site/content/docs/roadmap.md")
        self.assertDocHasAll(normal(text), ("0.8 and the releases after it", "v0.7.5 baseline"), "roadmap.md")
        self.assertDocLacks(normal(text), "version after v0.7.5", "roadmap.md")
        plan = read("docs/next/architecture-and-design.md")
        highest = re.search(r"Decisions D1 to D(\d+) are recorded", plan)
        self.assertIsNotNone(highest, "the plan must state its decision range")
        self.assertDocHas(text, f"D1 to D{highest.group(1)}", "roadmap.md")

    def test_the_roadmap_defers_the_meter_as_the_plan_does(self):
        text = normal(read("site/content/docs/roadmap.md"))
        self.assertDocHas(text, "no user-facing meter", "roadmap.md")
        self.assertDocLacks(text, "a meter for both hosts", "roadmap.md")
        self.assertDocLacks(text, "meter and ledger v2", "roadmap.md")


class PlanDocTests(DocTestCase):
    """0.7.6 P4-20: the design plan does not claim that the shipped Stop hook runs git."""

    def test_the_plan_header_names_0_8_as_its_first_release(self):
        header = normal(read("docs/next/architecture-and-design.md").splitlines()[2])
        self.assertDocHas(header, "design for 0.8 and later releases", "architecture-and-design.md")
        self.assertDocLacks(header, "after v0.7.5", "architecture-and-design.md")

    def test_the_plan_does_not_say_the_stop_hook_runs_git_status(self):
        text = normal(read("docs/next/architecture-and-design.md"))
        self.assertDocLacks(text, "run one read-only `git status --porcelain` in the stop hook", "architecture-and-design.md")
        self.assertDocHas(text, "the 0.7.6 stop hook runs no subprocess", "architecture-and-design.md")


class ReadmeHeadlineTests(DocTestCase):
    """0.7.6 P5-16: the README tagline and the homepage h1 say the same thing."""

    def test_the_readme_tagline_matches_the_homepage_headline(self):
        readme = read("README.md")
        tagline = re.search(r"^\*\*(.+?)\*\*\s*$", readme, re.M)
        self.assertIsNotNone(tagline)
        index = read("site/src/index.html")
        h1 = re.search(r"<h1\b[^>]*>(.*?)</h1>", index, re.S)
        self.assertIsNotNone(h1)
        headline = re.sub(r"<[^>]+>", "", h1.group(1)).replace("&nbsp;", " ")
        self.assertEqual(normal(tagline.group(1)).rstrip("."), normal(headline))


class Release076RepairDocTests(DocTestCase):
    """R10: the behaviour added by the 0.7.6 pre-sweep repairs and live-test follow-ups is documented where users
    and agents meet it, and the wordings the code no longer supports are gone. Doc contracts only."""

    NEEDLES = {
        "skills/optimax/references/calculator.md": (
            # off on a damaged ledger
            "`ledger_backup`", "`<ledger>.corrupt-<time>`",
            normal("git -C <root> restore --source=HEAD --worktree -- <ledger>"),
            "cuts the file before the first row that does not validate", "`doctor --repair` itself refuses",
            "the printed repair command runs as printed", "use the ledger's own spelling",
            # output keys
            "`linked_worktree_note`", "`hooks_trust`", "`receipt_command`", "`assess_instruction`",
            "`prepare_json_template`", "`prepare_advisor_json_template`", "`assess_json_template`",
            "`unverified_runs`", "`unverified_runs_count`", "`unverified_notice`", "`required_next_step`",
            # stray ledger, trust, ids
            "a prefix of the primary checkout's ledger", "a missing `config.toml` is `untrusted`",
            "only entries of that marketplace count", "leaves out `--user`",
            "`--session=<id>`", "`--session-id=<id>`", "`--parent-thread=<id>`",
            "do not run `gh api` or any other network call",
            # timestamps, follow-ups, stop, assess
            "one timestamp grammar", "a fraction of 1 to 9 digits",
            "cannot tell a finished helper from a running one", "no marker escape",
            "wait for it to finish before scoring",
            "if `exclusions` lists `session_disabled_or_changed`, tell the user",
            "the same marker line twice is allowed",
            "the hook's environment", "`shell_environment_policy.set`",
        ),
        "skills/optimax/references/platforms.md": (
            "`claude plugin validate` accepts", "was run live in december 2026", "one command per call",
            "no heredoc", "`prepare_json_template`", "does not cover",
            "`shell_environment_policy.set`", "the agent's shell", "a missing `config.toml` is `untrusted`",
            "do not run `gh api` or any other network call", "host's own question interface",
            "auto mode can block the instruction-audit reads", "wait for it to finish",
            "leaves out `--user`", "one distinct marker",
        ),
        "skills/optimax/SKILL.md": (
            "do not grep the plugin docs or your own transcript",
            "an on session is the explicit skill instruction that codex `multi_agent_mode` requires",
            "never waive activation", "one distinct marker", "host's own question interface",
            "never right after `on`", "`session_disabled_or_changed`", "`required_next_step`",
            "cannot tell a finished helper from a running one", "one command per call",
        ),
        "INSTALL.md": (
            "was run live in december 2026", "one command per call", "no heredoc", "`--json`", "does not cover",
            "`shell_environment_policy.set`", "`--opt-out`", "`rerun`",
        ),
        "README.md": (
            "one distinct marker", "never waive activation", "one command per call", "`--opt-out`",
            "`rerun`", "`shell_environment_policy.set`", "`ledger_backup`", "was run live in december 2026",
        ),
        "skills/optimax/references/native-modes.md": (
            "`task_name_marker` as `task_name`", "`brief_marker` line",
        ),
        "site/content/help/install.md": (
            "was run live in december 2026", "one command per call", "no heredoc", "`--json`", "does not cover",
            "`rerun`", "`shell_environment_policy.set`",
        ),
        "site/content/help/troubleshooting.md": (
            "`ledger_backup`", "restore --source=head --worktree", "`session_disabled_or_changed`", "`unverified_runs`",
            "one command per call", "`shell_environment_policy.set`", "cannot tell a finished helper from a running one",
            "`linked_worktree_note`", "a prefix of the primary checkout's ledger",
        ),
        "site/content/help/session-controls.md": (
            "`ledger_backup`", "restore --source=head --worktree", "never waive activation",
        ),
        "site/content/help/limits.md": (
            "`shell_environment_policy.set`", "auto mode can block the instruction-audit reads",
            "cannot tell a finished helper from a running one", "one command per call",
        ),
        "site/content/docs/ledger-and-controller.md": (
            "`linked_worktree_note`", "`hooks_trust`", "`receipt_command`", "`prepare_json_template`",
            "`unverified_runs`", "`required_next_step`", "one timestamp grammar", "`ledger_backup`",
        ),
        "site/content/docs/hosts-and-native-modes.md": (
            "`task_name_marker` as `task_name`", "`claude plugin validate` accepts",
            "`shell_environment_policy.set`", "a missing `config.toml` is `untrusted`",
        ),
        "site/content/docs/context-stack.md": ("`--opt-out`", "`rerun`", "git repository root"),
        "site/content/help/context-stack.md": ("`--opt-out`", "`rerun`", "git repository root"),
        "skills/context-stack/SKILL.md": ("`rerun`", "--opt-out", "git repository"),
    }

    def test_every_new_behaviour_is_documented_where_it_is_met(self):
        for name, needles in self.NEEDLES.items():
            self.assertDocHasAll(normal(read(name)), needles, name)
        # F-P3-3: verify withholds unstructured server.log text; only a safe EADDRINUSE diagnostic survives.
        text = normal(read("site/content/docs/context-stack.md"))
        self.assertDocLacks(text, "includes the `server.log` tail", "site/content/docs/context-stack.md")
        self.assertDocHasAll(text, ("eaddrinuse", "withheld"), "site/content/docs/context-stack.md")

    def test_follow_up_text_hands_off_the_prior_report_without_suggesting_off(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHas(text, "give the new helper the files and the previous report", "calculator.md")
        self.assertDocLacks(text, "prints the `off` command for the session", "calculator.md")

    def test_off_is_never_said_to_work_on_every_damaged_ledger(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            self.assertDocLacks(text, "`off` always works", str(path.relative_to(ROOT)))

    def test_off_on_a_damaged_ledger_is_described_as_the_cut_before_the_bad_row(self):
        # U2 (P2b-C3R1-01 and the BOM item): `off` saves the original, cuts the file before the first row that does not
        # validate and appends the off row. The torn-tail wording (cut after the last parseable row, append only) is gone.
        for name in ("skills/optimax/references/calculator.md", "site/content/help/troubleshooting.md",
                     "site/content/help/session-controls.md", "site/content/docs/ledger-and-controller.md"):
            text = normal(read(name))
            self.assertDocHas(text, "cuts the file before the first row that does not validate", name)
            self.assertDocLacks(text, "cut after its last parseable row", name)
            self.assertDocLacks(text, "cuts it after the last row that parses", name)
            self.assertDocLacks(text, "appends one well-formed row and reports", name)

    def test_the_newest_changelog_section_does_not_say_off_always_works(self):
        # 0.7.6 CL-016: off cuts a torn tail first and refuses a mangled header, so "always" overclaims.
        text = normal(ChangelogDocTests().section())
        self.assertDocLacks(text, "`off` always works", "the newest CHANGELOG section")
        self.assertDocHas(text, "header is intact", "the newest CHANGELOG section")

    def test_the_readme_states_the_review_stack_line_and_the_review_session_checks(self):
        self.assertDocHasAll(normal(read("README.md")), (
            "optimax-stack: graphify=", "a separate reviewer session", "agentmemory calls",
            "`signatures` views", "not checked at a codex spawn",
        ), "README.md")

    def test_the_guard_limits_page_says_the_review_checks_are_confirmed_live_on_both_hosts(self):
        self.assertDocHasAll(normal(read("site/content/help/limits.md")), (
            "have their claude code and codex payload shapes confirmed live",
            "not checked at a codex spawn",
        ), "site/content/help/limits.md")

    def test_no_doc_says_the_stop_entry_or_the_headless_rule_is_untested(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            label = str(path.relative_to(ROOT))
            self.assertDocLacks(text, "has not been run in a live headless session", label)
            self.assertDocLacks(text, "acceptance of the new `stop` entry were not confirmed live", label)

    def test_no_doc_says_a_brief_carries_only_one_marker_line(self):
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            self.assertDocLacks(text, "one marker line per brief", str(path.relative_to(ROOT)))
            self.assertDocLacks(text, "a brief carries one marker line", str(path.relative_to(ROOT)))

    def test_the_newest_changelog_section_covers_the_repairs_and_the_live_test_follow_ups(self):
        text = normal(ChangelogDocTests().section())
        self.assertDocHasAll(text, (
            "`ledger_backup`", "`linked_worktree_note`", "`hooks_trust`", "`receipt_command`",
            "`assess_instruction`", "`prepare_json_template`", "`unverified_runs`", "`unverified_notice`",
            "`required_next_step`", "one timestamp grammar", "`rerun`", "`--opt-out", "`project_files`",
            "git restore", "`doctor --repair`", "`=` form", "`--session-id=<id>`", "one command per call",
            "was run live in december 2026", "never waive activation", "do not run `gh api`",
            "cannot tell a finished helper from a running one", "`stop_hook_active`", "`task_name_marker`",
            "`shell_environment_policy.set`", "a missing `config.toml` is `untrusted`", "issue #49",
            "python 3.9", "`mixed_or_unknown_settings`", "`incomplete` (exit 5)", "`abandon`",
            "`build_release.py`", "`path` entries only", "`session_disabled_or_changed`",
        ), "the newest CHANGELOG section")
        self.assertDocLacks(text, "no behavior change in the context stack", "the newest CHANGELOG section")


if __name__ == "__main__":
    unittest.main()


# The files that talk about the Codex review checks. The hosts and architecture pages were added in S12.
CODEX_REVIEW_DOCS = (
    "CHANGELOG.md", "README.md", "INSTALL.md", "site/content/help/limits.md", "site/content/help/install.md",
    "site/content/help/troubleshooting.md", "site/content/docs/review-ladder.md", "skills/review-ladder/SKILL.md",
    "skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
    "site/content/docs/hosts-and-native-modes.md", "site/content/docs/architecture.md",
)


class CodexReviewLiveFactsDocTests(DocTestCase):
    """S11: Codex CLI 0.173.0 was run live (December 2026). The review prompt check fires and blocks, an agentmemory deny is
    honoured, a review subagent is recognised from its own log, `codex exec` shows no block reason, and an upgrade asks
    for hook review again. No doc may still call the Codex payload shapes unconfirmed."""

    STALE = ("not confirmed live", "documented hook schema", "is not established", "are not confirmed",
             "is not confirmed live")

    def text(self, path):
        text = read(path)
        if path == "CHANGELOG.md":
            text = ChangelogDocTests().section()
        return normal(text)

    def test_no_doc_calls_the_codex_review_payload_shapes_unconfirmed(self):
        for path in CODEX_REVIEW_DOCS:
            text = self.text(path)
            for stale in self.STALE:
                self.assertDocLacks(text, stale, path)

    def test_the_guard_script_no_longer_calls_the_codex_shapes_unconfirmed(self):
        text = normal(read(GUARD_SCRIPT))
        self.assertDocLacks(text, "not confirmed live", GUARD_SCRIPT)
        self.assertDocHas(text, "agent_path", GUARD_SCRIPT)

    def test_each_doc_that_describes_the_check_says_it_is_confirmed_on_codex_0_173_0(self):
        for path in ("CHANGELOG.md", "README.md", "INSTALL.md", "site/content/help/limits.md",
                     "site/content/docs/review-ladder.md", "skills/review-ladder/SKILL.md",
                     "skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md"):
            text = self.text(path)
            self.assertDocHas(text, "0.173.0", path)
            self.assertDocHas(text, "confirmed live", path)

    def test_the_docs_say_a_review_subagent_is_recognised_from_its_own_log(self):
        for path in ("CHANGELOG.md", "skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
                     "skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md"):
            text = self.text(path)
            self.assertDocHas(text, "agent_path", path)
            self.assertDocHas(text, "session_meta" if "calculator" in path else "log", path)

    def test_the_docs_say_codex_exec_shows_no_block_reason_and_headless_reviews_check_the_stack_line_first(self):
        for path in ("CHANGELOG.md", "INSTALL.md", "site/content/help/limits.md", "site/content/help/troubleshooting.md",
                     "site/content/docs/review-ladder.md", "skills/review-ladder/SKILL.md",
                     "skills/optimax/references/calculator.md"):
            text = self.text(path)
            self.assertDocHasAll(text, ("`codex exec`", "blocked by hook"), path)
            self.assertDocHas(text, "stack line", path)

    def test_the_docs_say_an_agentmemory_deny_is_honoured_on_codex(self):
        for path in ("CHANGELOG.md", "skills/optimax/references/calculator.md"):
            text = self.text(path)
            self.assertDocHas(text, "honoured", path)

    def test_the_trust_key_is_no_longer_called_unconfirmed(self):
        for path in ("CHANGELOG.md", "README.md", "INSTALL.md", "site/content/help/install.md",
                     "site/content/help/troubleshooting.md", "skills/optimax/references/platforms.md"):
            text = self.text(path)
            self.assertDocHas(text, "user_prompt_submit:0:0", path)
            self.assertDocLacks(text, "key is not confirmed", path)
            self.assertDocLacks(text, "not confirmed live", path)

    def test_the_hosts_and_architecture_pages_state_the_codex_0_173_0_live_facts(self):
        for path in ("site/content/docs/hosts-and-native-modes.md", "site/content/docs/architecture.md"):
            text = self.text(path)
            self.assertDocHasAll(text, (
                "0.173.0", "confirmed live", "agent_path", "mcp__agentmemory__", "honoured",
            ), path)

    def test_the_hosts_page_names_the_review_prompt_key_and_the_codex_exec_block_rule(self):
        path = "site/content/docs/hosts-and-native-modes.md"
        text = self.text(path)
        self.assertDocHas(text, "user_prompt_submit:0:0", path)
        self.assertDocHasAll(text, ("`codex exec`", "blocked by hook"), path)

    def test_no_owned_doc_or_the_changelog_calls_the_codex_review_checks_unconfirmed(self):
        # Repo-wide: the review prompt check's payloads and its user_prompt_submit key are confirmed on 0.173.0.
        for path in [*OWNED_DOCS, ROOT / "README.md", ROOT / "INSTALL.md", ROOT / "CHANGELOG.md"]:
            text = normal(path.read_text(encoding="utf-8"))
            label = str(path.relative_to(ROOT))
            for stale in ("not confirmed live", "key is not confirmed", "follow the hook schema"):
                self.assertDocLacks(text, stale, label)


class PreToolUseMatcherDocTests(DocTestCase):
    """S12: every doc that quotes a PreToolUse matcher quotes the one hooks/hooks.json ships, exactly."""

    QUOTED = re.compile(r"\^\(Agent\|Task\|SendMessage\)\$[^\s`\"']*")

    @staticmethod
    def shipped_matcher():
        for entry in json.loads(read("hooks/hooks.json"))["hooks"]["PreToolUse"]:
            for hook in entry["hooks"]:
                if GUARD_SCRIPT.rsplit("/", 1)[1] in hook["command"]:
                    return entry["matcher"]
        raise AssertionError("hooks/hooks.json has no PreToolUse dispatch guard")

    @staticmethod
    def scanned_files():
        for path in sorted(ROOT.rglob("*")):
            if path.suffix not in (".md", ".html", ".js") or not path.is_file():
                continue
            if set(path.relative_to(ROOT).parts) & {"node_modules", ".git", "tests"}:
                continue
            yield path

    def test_every_quoted_pretooluse_matcher_is_the_shipped_one(self):
        shipped = self.shipped_matcher()
        found, mismatches = set(), []
        for path in self.scanned_files():
            label = str(path.relative_to(ROOT))
            for quoted in self.QUOTED.findall(path.read_text(encoding="utf-8")):
                found.add(label)
                if quoted != shipped:
                    mismatches.append(f"{label}: {quoted}")
        self.assertTrue({"CHANGELOG.md", "skills/optimax/references/calculator.md",
                         "skills/optimax/references/platforms.md",
                         "site/content/docs/hosts-and-native-modes.md"} <= found,
                        "the scan no longer finds the known quotes")
        self.assertEqual(mismatches, [], f"matcher quotes differ from hooks/hooks.json: {shipped}")


class Batch4DocTests(DocTestCase):
    """T5 batch 4: the context-stack trust advice (item 2), the receipt window (item 8), the abandon note and the
    damaged-ledger line (item 8), the instruction audit (item 9) and the context-stack redaction rule (item 10)."""

    TRUST_PAGES = ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md")
    FULL_REDACTION_PAGES = ("skills/context-stack/SKILL.md", "site/content/docs/context-stack.md",
                            "site/content/help/context-stack.md")
    REDACTION_PAGES = (*FULL_REDACTION_PAGES, "skills/context-stack/references/routing.md")

    def test_every_codex_receipt_command_in_the_docs_carries_since(self):
        for path in OWNED_DOCS:
            label = str(path.relative_to(ROOT))
            for line in path.read_text(encoding="utf-8").splitlines():
                if re.search(r"receipt\.py codex --", line):  # a command with options, not a mention in prose
                    with self.subTest(doc=label, line=line.strip()[:70]):
                        self.assertIn("--since", line)

    def test_the_abandon_note_is_abandoned_from_other_session(self):
        lines = read("skills/optimax/references/calculator.md").splitlines()
        abandon = next(line for line in lines if line.startswith("- **abandon.**"))
        self.assertIn("`abandoned_from_other_session`", abandon)
        self.assertNotIn("assessed_from_other_session", abandon)

    def test_off_on_a_byte_order_mark_or_empty_ledger_reports_ledger_damaged_false(self):
        lines = read("skills/optimax/references/calculator.md").splitlines()
        off = next(line for line in lines if line.startswith("- **`off` on a damaged ledger.**"))
        self.assertIn("`ledger_damaged: false`", off)
        self.assertIn("byte order mark", off)
        self.assertIn("empty", off)

    def test_the_instruction_audit_states_the_symlink_rule_and_the_codex_cap(self):
        raw = read("skills/optimax/references/calculator.md")
        section = normal(raw.split("### Instruction audit on activation", 1)[1].split("\n## ", 1)[0])
        self.assertDocHasAll(section, (
            "a symbolic link to ~/.claude or ~/.codex is followed as the working directory is; a symbolic link to a "
            "candidate file is refused and reported as 'symbolic link refused'.",
            "the codex cap honours `codex_max_bytes`",
        ), "calculator.md instruction audit")

    def test_hook_removal_opt_in_discloses_the_obsolete_context_mode_cache_heal_hook(self):
        for path in ("site/content/docs/context-stack.md", "site/content/help/context-stack.md"):
            with self.subTest(path=path):
                row = next(line for line in read(path).splitlines() if line.startswith("| `remove_conflicting_hooks` |"))
                self.assertIn("obsolete Context Mode cache-heal hook", row)

    def test_the_context_stack_pages_state_the_redaction_rule(self):
        for path in self.REDACTION_PAGES:
            text = normal(read(path))
            with self.subTest(path=path):
                self.assertDocHasAll(text, ("`<redacted>`", "`(value changed)`", "hidden values differ: env key"), path)
        for path in self.FULL_REDACTION_PAGES:
            text = normal(read(path))
            with self.subTest(path=path):
                self.assertDocHasAll(text, (
                    "hidden values show as `<redacted>`, with their names or options kept",
                    "a name looks secret when it contains token, secret, password, passwd, key, credential, auth, cookie, bearer, jwt or signature, or when it is the whole word `pat`, `sig`, `pass`, `pwd`, `passphrase` or `creds`",
                    "is marked `(value changed)` in a diff",
                    "the drift report lists `hidden values differ: env key` without printing the value",
                ), path)


class ReviewStackLineDocTests(unittest.TestCase):
    def test_denial_claims_disclose_manifest_exception(self):
        paths = [ROOT / "README.md"]
        paths += sorted((ROOT / "site/content").rglob("*.md"))
        paths += sorted((ROOT / "skills").glob("*/SKILL.md"))
        paths += sorted((ROOT / "skills").glob("*/references/*.md"))
        paths += sorted((ROOT / "docs/next").glob("*.md"))
        # Exact (path, sentence) exceptions must carry a reason.
        allowlist = {}
        claim = re.compile(r"(?:without|no|unless)[^.!?\n]{0,100}(?:valid|bad)[^.!?\n]{0,60}line|(?:without|no)[^.!?\n]{0,60}valid line|invalid[^.!?\n]{0,60}line", re.I)
        denied = re.compile(r"\b(?:denied|denies|blocks?|blocked)\b", re.I)
        failures = []
        seen = 0
        for path in paths:
            relative = path.relative_to(ROOT).as_posix()
            for sentence in re.split(r"(?<=[.!?])\s+", path.read_text(encoding="utf-8")):
                if claim.search(sentence) and denied.search(sentence) and re.search(r"review|stack", sentence, re.I):
                    seen += 1
                    if (relative, sentence) in allowlist:
                        continue
                    if (not re.search(r"missing or unusable (?:stack )?manifest", sentence, re.I)
                            or "agentmemory=off" not in sentence.lower()):
                        failures.append(relative + ": " + sentence.strip())
        help_text = normal(read("site/content/help/review-ladder.md"))
        self.assertIn("missing or unusable stack manifest permits omission without denial", help_text)
        self.assertGreater(seen, 0)
        self.assertEqual(failures, [])


class V7LadderDocContracts(unittest.TestCase):
    SKILL = 'skills/optimax/SKILL.md'
    POLICY = 'skills/optimax/references/policy.md'
    CALCULATOR = 'skills/optimax/references/calculator.md'
    PLATFORMS = 'skills/optimax/references/platforms.md'
    ROUTING = 'site/content/docs/routing-policy.md'
    HELP = 'site/content/help/how-routing-works.md'
    HOSTS = ('claude', 'codex')
    ALLOWLIST = {
        ('README.md', 'Policy v5 (0.7.1)'): '0.7.1 release history, not current routing',
        ('README.md', 'Policy v6 (0.7.4)'): '0.7.4 release history, not current routing',
        (POLICY, 'v4 → v5'): 'frozen source and destination rungs for historical replay',
        (POLICY, 'v5 → v6'): 'frozen business_doc migration and historical replay',
        ('docs/next/workflow-layer-backlog.md', 'Advisor'): 'future pack proposal based on v0.7.5',
        ('docs/next/workflow-layer-backlog.md', 'Relocated decisions'): 'dated design decisions',
        ('docs/next/architecture-and-design.md', '12. Decision references'): 'dated design decisions',
        ('docs/next/architecture-and-design.md', 'Scheduler tables'):
            'v0.7.5 baseline for the future architecture, not current routing',
        **{('CHANGELOG.md', version): 'dated release history before v7'
           for version in ('0.7.5', '0.7.4', '0.7.3', '0.7.2', '0.7.1', '0.7.0',
                           '0.6.1', '0.6.0', '0.5.0', '0.4.0', '0.3.1',
                           '0.3.0 (prerelease)', '0.2.0 (prerelease)', '0.1.1 (prerelease)', '0.1.0')},
    }

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('ladder', ROOT / 'skills/optimax/scripts/ladder.py')
        cls.ladder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.ladder)
        cls.version = cls.ladder.POLICY_VERSION
        _, cls.floors = cls.ladder.policy(cls.version)

    def rungs(self, host, track):
        role, tier = ('advisor', None) if track == 'advisor' else ('executor', track)
        pairs = self.ladder.track_ladder(self.version, host, role, tier)
        floor = self.floors[host][tier] if tier else 0
        return [' '.join(pair) for pair in pairs[floor:]]

    def current_lines(self, path):
        section = ''
        for line in read(path).splitlines():
            title = re.match(r'^#+ (.*)|^For (v\d+ → v\d+)\b', line)
            if path == 'CHANGELOG.md' and not line.startswith('## '):
                title = None
            if title:
                section = title.group(1) or title.group(2)
            if (path, section) not in self.ALLOWLIST:
                yield line

    def test_current_ladders_and_floors_match_the_registry(self):
        # Required locations (not alternate catalogs). Count each claim so removing a
        # row or leaving a duplicate, unlabelled or otherwise unclassified chain fails.
        both = {(host, track) for host in self.HOSTS for track in ('low', 'advisor', 'design')}
        expected = {path: Counter(both) for path in ('README.md', self.ROUTING, self.HELP, self.SKILL)}
        for host in self.HOSTS:
            del expected[self.SKILL][host, 'design']  # documented inline and in the tier table
        expected[self.SKILL].update((host, tier) for host in self.HOSTS for tier in self.floors[host])
        for path in (self.SKILL, self.ROUTING, self.POLICY):
            expected.setdefault(path, Counter()).update((host, 'design') for host in self.HOSTS)
        expected_floors = {
            path: {(host, tier) for host in self.HOSTS for tier in self.floors[host]}
            for path in ('README.md', self.SKILL, self.ROUTING, self.HELP)
        }
        for path in (self.SKILL, self.POLICY, self.CALCULATOR, self.ROUTING, self.HELP):
            expected_floors.setdefault(path, set()).update(
                (host, 'advisor:' + level) for host in self.HOSTS for level in self.ladder.ADVICE_FLOORS)
        expected_floors[self.POLICY].update((host, 'design') for host in self.HOSTS)

        families = {family for version in (*self.ladder.NEXT_POLICY, self.version)
                    for ladder in self.ladder.policy(version)[0].values() for family, _ in ladder}
        pair_pattern = rf"(?:{'|'.join(sorted(families))}) (?:low|medium|high|xhigh|max)"
        separator = r'(?:\s*(?:→|->|>)\s*|,\s*(?:and\s+)?|\s+and\s+)'
        chain_pattern = re.compile(rf'\b{pair_pattern}(?:{separator}{pair_pattern}\b)+')
        paths = {*OWNED_DOCS, *ROOT.glob('docs/**/*.md'), ROOT / 'CHANGELOG.md'}
        for file in sorted(paths):
            path = file.relative_to(ROOT).as_posix()
            chains, floors = Counter(), Counter()
            columns, heading = [], ''

            def chain(host, track, values):
                chains[host, track] += 1
                self.assertEqual(values, self.rungs(host, track), f'{path}: {host}/{track}')

            def floor(host, track, value, index=None):
                floors[host, track] += 1
                if track.startswith('advisor:'):
                    step = self.ladder.ADVICE_FLOORS[track.split(':')[1]]
                    pair = self.rungs(host, 'advisor')[step]
                else:
                    step = self.floors[host][track]
                    pair = self.rungs(host, track)[0]
                self.assertEqual(value, pair, f'{path}: {host}/{track} floor')
                if index is not None:
                    self.assertEqual(int(index), step, f'{path}: {host}/{track} floor index')

            for raw in self.current_lines(path):
                line = html.unescape(raw).lower().replace('`', '').replace('**', '')
                if path == self.HELP and re.match(r'^(executor|advisor|design) ladder', line):
                    heading = line
                if line.startswith('|'):
                    cells = [cell.strip() for cell in line.strip('|').split('|')]
                    if cells[0] in ('host', 'tier', 'executor tier', 'consultation level', 'advice level'):
                        columns = cells if cells[0] == 'host' or all(
                            any(column.startswith(host) for column in cells[1:]) for host in self.HOSTS) else []
                        continue
                else:
                    cells, columns = [], []

                with self.subTest(path=path, claim=raw[:150]):
                    candidates = list(chain_pattern.finditer(line))
                    if cells and columns and columns[0] == 'host' and cells[0] in self.HOSTS and candidates:
                        label = re.search(r'(executor|advisor|design) ladder', columns[1] + ' ' + heading)
                        self.assertIsNotNone(label, 'unclassified host ladder')
                        track = {'executor': 'low', 'advisor': 'advisor', 'design': 'design'}[label[1]]
                        self.assertEqual(len(candidates), 1, 'unclassified extra chain')
                        chain(cells[0], track, re.findall(pair_pattern, candidates[0][0]))
                    elif candidates and cells and columns and columns[0] == 'executor tier':
                        self.assertEqual(len(candidates), 2, 'expected one progression for each host')
                        for host in self.HOSTS:
                            i = next(i for i, column in enumerate(columns) if column.startswith(host))
                            self.assertIsNotNone(chain_pattern.fullmatch(cells[i]), 'missing tier progression')
                            chain(host, cells[0], re.findall(pair_pattern, cells[i]))
                    elif candidates and 'independent rungs are' in line:
                        self.assertEqual(len(candidates), 2, 'expected a named Design ladder for each host')
                        for item in candidates:
                            host = re.search(r'\b(claude|codex) $', line[:item.start()])
                            self.assertIsNotNone(host, 'unclassified Design ladder')
                            chain(host[1], 'design', re.findall(pair_pattern, item[0]))
                    elif candidates and ('context floors are rungs' in line or 'minimum advisor rungs' in line
                                         or 'use the consultation context to establish' in line):
                        self.assertEqual(len(candidates), 2, 'expected a named Advisor floor list for each host')
                        if path == self.SKILL:
                            steps = re.findall(r'(medium|super high|high) → (\d+)', line)
                            self.assertEqual(dict((k.replace(' ', '_'), int(v)) for k, v in steps), self.ladder.ADVICE_FLOORS)
                        else:
                            steps = re.search(r'rungs (\d+)[/,] ?(\d+)[/,](?: and)? ?(\d+)', line)
                            self.assertIsNotNone(steps)
                        for item in candidates:
                            host = re.search(r'\b(claude|codex) $', line[:item.start()])
                            self.assertIsNotNone(host, 'unclassified Advisor floor list')
                            pairs = re.findall(pair_pattern, item[0])
                            self.assertEqual(len(pairs), len(self.ladder.ADVICE_FLOORS))
                            for pos, (level, pair) in enumerate(zip(self.ladder.ADVICE_FLOORS, pairs)):
                                floor(host[1], 'advisor:' + level, pair, steps[pos + 1] if path != self.SKILL else pos)
                    else:
                        self.assertFalse(any(re.search(r'(?:→|->|>|,)', m[0]) for m in candidates),
                                         'unclassified ladder chain')

                    if cells and columns and columns[0] in ('tier', 'consultation level', 'advice level') and re.fullmatch(r'[\w ]+', cells[0]):
                        for host in self.HOSTS:
                            i = next(i for i, column in enumerate(columns) if column.startswith(host))
                            match = re.fullmatch(rf'({pair_pattern})(?: \((\d+)\))?', cells[i])
                            self.assertIsNotNone(match, f'{host} floor missing')
                            track = cells[0] if columns[0] == 'tier' else 'advisor:' + cells[0].replace(' ', '_')
                            if columns[0] == 'tier' and path in (self.SKILL, self.ROUTING):
                                self.assertIsNotNone(match[2], 'missing zero-based floor index')
                            floor(host, track, match[1], cells[1] if columns[0] == 'advice level' else match[2])
                    if path == self.POLICY and 'its independent rungs are' in line:
                        for host, pair, index in re.findall(rf'(claude|codex) ({pair_pattern}) \((\d+)\)', line):
                            floor(host, 'design', pair, index)
            with self.subTest(path=path):
                self.assertEqual(chains, expected.get(path, Counter()), 'missing or unclassified ladder')
                self.assertEqual(floors, Counter(expected_floors.get(path, ())), 'missing or unclassified floor')

    def test_host_guidance_distinguishes_v7_pair_requirements(self):
        for path in (self.SKILL, self.ROUTING):
            with self.subTest(path=path):
                self.assertTrue('astra for the final codex design and advisor rungs' in normal(read(path)), path)
        hosts = 'site/content/docs/hosts-and-native-modes.md'
        for tier in ('design', 'advisor'):
            with self.subTest(path=hosts, tier=tier):
                self.assertTrue(f"{tier} ends at {self.rungs('codex', tier)[-1]}" in normal(read(hosts)))
        acceptance = 'docs/CLAUDE-ACCEPTANCE.md'
        with self.subTest(path=acceptance):
            procedure = normal(read(acceptance).split('## Fresh enabled-session execution', 1)[1])
            pair = self.rungs('claude', 'advisor')[self.ladder.ADVICE_FLOORS['medium']]
            self.assertTrue(f'under policy v7, low-task planning uses the medium floor ({pair})' in procedure)

    def test_codex_capability_pairs_and_consultation_example(self):
        text = normal(read(self.PLATFORMS))
        caps = re.search(r'local metadata supports the selected executor (.*?) pairs, design (.*?), and advisor (.*?)\.', text)
        self.assertIsNotNone(caps, 'missing local Codex supported-pair list')
        for tier, names in zip(('low', 'design', 'advisor'), caps.groups()):
            pairs = []
            for group in names.split(' and '):
                family = ''
                for token in group.split('/'):
                    if ' ' in token:
                        family, token = token.split()
                    pairs.append(f'{family} {token}')
            self.assertEqual(pairs, self.rungs('codex', tier), tier)
        example = re.search(r'medium-context codex consultation starts at ([^;]+); high requires at least ([^,]+), and super high requires ([^.]+)', text)
        self.assertIsNotNone(example, 'missing Codex consultation floor example')
        self.assertEqual(list(example.groups()), [self.rungs('codex', 'advisor')[i]
                                                  for i in self.ladder.ADVICE_FLOORS.values()])

    def test_site_simulator_and_html_chains_match_the_registry(self):
        js = read('site/src/app.js')
        arrays = re.search(r'const LADDERS = \{(.*?)\};', js, re.S)
        floors = re.search(r'const FLOORS = \{(.*?)\};', js, re.S)
        self.assertIsNotNone(arrays)
        self.assertIsNotNone(floors)
        tracks = re.findall(r'(\w+):\s*(\[[^\]]*\])', arrays[1])
        self.assertCountEqual([host for host, _ in tracks], self.HOSTS)
        for host, items in tracks:
            self.assertEqual([pair.lower() for pair in ast.literal_eval(items)], self.rungs(host, 'low'))
        self.assertEqual({host: {tier: int(step) for tier, step in re.findall(r'(\w+): (\d+)', body)}
                          for host, body in re.findall(r'(\w+):\s*\{([^}]+)\}', floors[1])},
                         {host: {tier: step for tier, step in tiers.items() if tier != 'design'}
                          for host, tiers in self.floors.items()})
        page = read('site/src/index.html')
        seen = Counter()
        for match in re.finditer(r'<dl class="chain">(.*?)</dl>', page, re.S):
            heading = re.findall(r'<h3>(.*?)</h3>', page[:match.start()])[-1].lower()
            track = {'advisor ladder': 'advisor'}.get(heading)
            hosts = re.findall(r'<dt>(.*?)</dt>', match[1])
            self.assertEqual(len(hosts), 1)
            host = {'Claude Code': 'claude', 'Codex': 'codex'}.get(hosts[0])
            self.assertTrue(host and track, 'unclassified site chain')
            self.assertEqual([r.lower() for r in re.findall(r'<dd>(.*?)</dd>', match[1])], self.rungs(host, track))
            seen[host, track] += 1
        self.assertEqual(seen, Counter((host, 'advisor') for host in self.HOSTS))
        for host, display in zip(self.HOSTS, ('Claude starts at', 'Codex at')):
            self.assertIn(f'{display.lower()} {self.rungs(host, "design")[0]}', page.lower())
        self.assertIn('high-context claude consultations start at ' +
                      self.rungs('claude', 'advisor')[self.ladder.ADVICE_FLOORS['high']], page.lower())

    def test_runnable_calculator_examples_use_current_track_indices(self):
        examples = [json.loads(block) for block in re.findall(r'```json\n(.*?)\n```', read(self.CALCULATOR), re.S)]
        requests = [example for example in examples if 'available_steps' in example]
        self.assertEqual(len(requests), 3)
        for example in requests:
            track = example.get('track', example)
            with self.subTest(track=track):
                host, role = track['platform'], track['role']
                tier = track.get('tier')
                rungs = self.ladder.track_ladder(self.version, host, role, tier)
                self.assertEqual(example['available_steps'], list(range(len(rungs))), 'stale runnable availability')
                if 'track' in example:
                    self.assertEqual(example['policy_version'], self.version)
                    self.ladder.recommend(example)

    def test_design_is_not_described_as_an_executor_suffix(self):
        for path in (self.SKILL, self.ROUTING):
            with self.subTest(path=path):
                text = normal(read(path))
                self.assertNotIn('each tier is a suffix', text)
                self.assertIn('not a suffix of the codex executor ladder', text)

    def test_upgrade_guides_warn_before_v7_adoption(self):
        paths = ('README.md', 'INSTALL.md', self.POLICY, self.CALCULATOR,
                 self.ROUTING, 'site/content/docs/ledger-and-controller.md',
                 'site/content/help/install.md', 'site/content/help/what-is-optimax.md', 'CHANGELOG.md')
        for path in paths:
            with self.subTest(path=path):
                text = normal('\n'.join(self.current_lines(path)))
                self.assertIn('versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption', text)
                self.assertNotIn('no ledger migration', text)
        for path in (self.POLICY, self.ROUTING, 'site/content/docs/ledger-and-controller.md'):
            self.assertIn(f'current policy is `{self.version}`', normal(read(path)), path)

    def test_v7_migration_describes_fresh_lineage_and_epoch(self):
        text = read(self.POLICY).split('For v6 → v7', 1)[1].split('New transition,', 1)[0]
        for phrase in ('`executor-v7`', '`advisor-v7`', 'fresh epoch', '`previous_epoch`',
                       'empty window', '`policy_migrated`', 'not a performance promotion or demotion',
                       '`policy_changed`', 'top rung'):
            self.assertIn(phrase, text)

    def test_v7_migration_table_covers_removed_pairs_by_track(self):
        text = read(self.POLICY).split('For v6 → v7', 1)[1].split('New transition,', 1)[0]
        rows = re.findall(r'^\| (Claude|Codex) (Executor|Design|Advisor) \| ([^|]+) \| ([^|]+) \|$', text, re.M)
        covered = set()
        for host, role, before, after in rows:
            host, role = host.lower(), role.lower()
            tier = 'design' if role == 'design' else 'low' if role == 'executor' else None
            registry_role = 'executor' if tier else role
            old = [' '.join(pair) for pair in self.ladder.track_ladder(
                self.ladder.SIXTH_POLICY_VERSION, host, registry_role, tier)]
            if tier:
                old = old[self.ladder.policy(self.ladder.SIXTH_POLICY_VERSION)[1][host][tier]:]
            new = self.rungs(host, tier or role)
            self.assertIn(before.strip().lower(), old)
            self.assertNotIn(before.strip().lower(), new)
            self.assertIn(after.strip().lower(), new)
            covered.add((host, role, before.strip().lower()))
        expected = set()
        for host in self.HOSTS:
            for tier in ('low', 'design', 'advisor'):
                role = 'advisor' if tier == 'advisor' else 'executor'
                old = self.ladder.track_ladder(self.ladder.SIXTH_POLICY_VERSION, host, role, tier)
                start = self.ladder.policy(self.ladder.SIXTH_POLICY_VERSION)[1][host].get(tier, 0)
                expected.update((host, role if tier == 'low' else tier, pair)
                                for pair in (' '.join(p) for p in old[start:]) if pair not in self.rungs(host, tier))
        self.assertEqual(covered, expected)

    def test_075_upgrade_instruction_preserves_its_historical_policy(self):
        entry = read('CHANGELOG.md').split('## 0.7.5\n', 1)[1].split('\n## 0.7.4', 1)[0]
        self.assertIn('1. Update to 0.7.5. No ledger migration is needed, and the policy stays '
                      '`optimal-ultra-ladder-v6`.', entry)


class CalculatorActivationFollowupDocTests(DocTestCase):
    def test_standing_defaults_describe_root_scan_and_legacy_consent(self):
        text = normal(read('skills/optimax/references/calculator.md').split('### Standing defaults', 1)[1]
                      .split('### Controller commands', 1)[0])
        for phrase in (
            'checks other roots for an active session before considering standing defaults',
            'a recorded off session is not treated as unset',
            'a legacy `auto` default requires fresh consent with an explicit user id',
        ):
            with self.subTest(phrase=phrase):
                self.assertDocHas(text, phrase, 'calculator standing defaults')
class SearchThresholdDocTests(unittest.TestCase):
    def test_pages_guide_states_query_length_thresholds(self):
        text = normal(read('docs/GITHUB-PAGES.md'))
        self.assertIn('fuzzy matching starts at four query characters', text)
        self.assertIn('two edits are allowed at eight query characters', text)


class InstallPlanPreviewDocTests(unittest.TestCase):
    def test_install_previews_wiring_after_install_with_matching_opt_ins(self):
        text = read('INSTALL.md').split('## Context and memory: the three-tool stack', 1)[1].split('```sh', 1)[1].split('```', 1)[0]
        install = 'python3 -I "$S" install --tools all --yes'
        plan = 'python3 -I "$S" plan --tools all --opt-in remove_conflicting_hooks,repair_tool_config'
        wire = 'python3 -I "$S" wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config'
        self.assertIn(plan, text)
        self.assertLess(text.index(install), text.index(plan))
        self.assertLess(text.index(plan), text.index(wire))


class InstallAllToolsDocTests(unittest.TestCase):
    def test_all_is_qualified_by_command(self):
        text = read('INSTALL.md')
        self.assertIn('For `plan` and active-tool commands, `all` means Graphify, agentmemory and LeanCTX.', text)
        self.assertIn('For `retire`, `all` means RTK and Context Mode.', text)


class InstallHostSelectionDocTests(unittest.TestCase):
    def test_default_host_selection_and_overrides(self):
        hosts = read("INSTALL.md").split("- Hosts:", 1)[1].split("\n- ", 1)[0]
        self.assertIn("Claude is selected when either `~/.claude` or `~/.claude.json` exists", hosts)
        self.assertIn("Codex is selected when `~/.codex` exists", hosts)
        self.assertIn("`CLAUDE_CONFIG_DIR`", hosts)
        self.assertIn("`CODEX_HOME`", hosts)
        self.assertIn("`.claude.json` inside `CLAUDE_CONFIG_DIR`", hosts)
        self.assertIn("explicit `--platform` to isolate", hosts)


class ReadmeRetirementDocTests(unittest.TestCase):
    def test_upgrade_explains_plugin_and_project_registration_exceptions(self):
        upgrade = read('README.md').split('Upgrading from the five-tool stack:', 1)[1].split('\n', 1)[0]
        self.assertIn('add `--opt-in disable_cm_plugin` to both retire commands', upgrade)
        self.assertIn('Without it, an enabled plugin stays enabled', upgrade)
        self.assertIn('project-scoped registrations are not removed', upgrade)
        self.assertIn('`verify` reports them as a warning', upgrade)
        self.assertIn('review and remove them manually', upgrade)


class InstallTomlRequirementsDocTests(unittest.TestCase):
    def test_requirements_cover_reading_and_retirement_preview(self):
        requirements = next(line for line in read("INSTALL.md").splitlines() if line.startswith("- Python 3.9"))
        self.assertIn("read or edit Codex or lean-ctx TOML files", requirements)
        self.assertIn("including a Context Mode retirement dry run with a nonempty Codex config", requirements)


class DamagedOffSummaryDocTests(unittest.TestCase):
    def test_summaries_qualify_size_and_append_only_backup(self):
        for path in ('README.md', 'CHANGELOG.md'):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn('Damaged-ledger `off` refuses files over 64 MiB', text)
                self.assertIn('append-only recovery can leave the ledger damaged without a backup', text)


class AbandonSummaryDocTests(unittest.TestCase):
    def test_target_choices_and_execution_ids(self):
        summary = read('README.md').split('A denial starts with', 1)[1].split('\n', 1)[0]
        self.assertIn('`--agent-id`', summary)
        self.assertIn('uniquely matching transcript', summary)
        self.assertIn('`--no-helper-id`', summary)
        self.assertIn('Codex defaults to the reservation token', summary)
        entry = next(line for line in read('CHANGELOG.md').splitlines() if line.startswith('- New `abandon <run_id>'))
        self.assertIn('`abandoned-<run_id>:<target>` when a helper is identified', entry)
        self.assertIn('`abandoned-<run_id>` without a target', entry)


class WorktreeSummaryDocTests(unittest.TestCase):
    def test_checkout_and_note_conditions(self):
        summary = read('README.md').split('### Controller commands (0.7.6)', 1)[1].split('\n\n', 2)[1]
        self.assertIn('`sync` and `reconcile` follow the supplied checkout', summary)
        self.assertIn('its branch and ledger', summary)
        entry = next(line for line in read('CHANGELOG.md').splitlines() if line.startswith('  - `stray_ledger`'))
        self.assertIn('only when their `reasons` include `session_not_on`, `no_ledger` or `nothing_to_commit`', entry)




class FollowupScopeDocTests(unittest.TestCase):
    def test_followup_enforcement_scope_and_matching(self):
        for path in ("README.md", "INSTALL.md"):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("root senders only", text)
                self.assertIn("nested senders are not checked", text)
                self.assertIn("matchable Claude recipient", text)
                self.assertIn("unambiguous assessed Codex run token", text)
                self.assertIn("new prepared dispatch", text)


class InputCapSwitchDocTests(unittest.TestCase):
    def test_public_switch_summaries_include_over_cap_exception(self):
        readme = read('README.md')
        summaries = [
            readme.split('A denial starts with', 1)[1].split('\n', 1)[0],
            next(line for line in readme.splitlines() if line.startswith('| `OPTIMAX_AUTOACTIVATE=0`')),
            next(line for line in read('INSTALL.md').splitlines() if line.startswith('The Optimax plugin ships four hooks')),
            next(line for line in read('CHANGELOG.md').splitlines() if line.startswith('- `OPTIMAX_AUTOACTIVATE=0` no longer')),
        ]
        for summary in summaries:
            with self.subTest(summary=summary[:80]):
                self.assertIn('over the 25 MiB input cap', summary)
                self.assertIn('`OPTIMAX_AUTOACTIVATE=0` does not lift', summary)
                self.assertIn('`OPTIMAX_GUARD=0`', summary)


class UserIdResolutionOrderDocTests(unittest.TestCase):
    def test_user_facing_summaries_put_the_unique_session_holder_before_the_saved_id(self):
        readme = read('README.md')
        summaries = [
            next(line for line in readme.splitlines() if line.startswith('Controller commands normally use')),
            next(line for line in readme.splitlines() if 'A session also never invents its ids' in line),
            next(line for line in read('skills/optimax/SKILL.md').splitlines()
                 if 'the `user ID` is `$OPTIMAX_USER`' not in line and 'Optimax finds it itself' in line),
            next(line for line in read('INSTALL.md').splitlines() if line.startswith('Optimax names your ledger after')),
            next(line for line in read('site/content/docs/architecture.md').splitlines()
                 if line.startswith('- **Identity and session.**')),
            next(line for line in read('site/content/help/install.md').splitlines()
                 if line.startswith('Optimax names your ledger after')),
        ]
        for summary in summaries:
            with self.subTest(summary=summary[:80]):
                self.assertIn('already holds this session', summary)
                self.assertIn("project's saved id", summary)
                self.assertLess(summary.index('already holds this session'),
                                summary.index("project's saved id"))
                self.assertIn('valid project or user activation record', summary)
                self.assertLess(summary.index('valid project or user activation record'),
                                summary.index('GitHub or GitLab login'))
        self.assertIn('verified only when one ledger holds the session', summaries[1])

class TranscriptFirstPromptLimitDocTests(unittest.TestCase):
    def test_transcript_first_prompt_limit_is_serialized_bytes_and_clipped_record_is_dropped(self):
        # P2a-4 fix sketch, doc lane: clarify the release-note promise. The transcript read is capped
        # in serialized bytes, the brief path in decoded text, and a clipped final record is discarded.
        calculator = read('skills/optimax/references/calculator.md')
        self.assertIn('the first 2 MiB of serialized transcript bytes', calculator)
        self.assertIn('a record cut by that cap is discarded before its prompt is read', calculator)
        self.assertIn('a decoded prompt under 2 MiB whose serialized record crosses the cap is not recognised', calculator)
        self.assertIn('the 2 MiB limit for a dispatched brief counts decoded text', calculator)
        self.assertNotIn('a Claude first prompt is read up to 2 MiB', calculator)
        entry = next(line for line in read('CHANGELOG.md').splitlines()
                     if line.startswith('- A review brief or first prompt longer than 256 KiB'))
        self.assertIn('the first 2 MiB of serialized transcript bytes', entry)
        self.assertIn('a record cut by that cap is discarded', entry)
        self.assertNotIn('a Claude first prompt is read up to 2 MiB', entry)

class OldSubdirectoryLedgerDocTests(unittest.TestCase):
    def test_stray_ledger_rows_do_not_govern_primary_checkout(self):
        # P2a-5: a ledger left at a subdirectory by an older controller is not migrated; its on/off
        # rows are invisible at the primary checkout, so the standing-default guidance, the upgrade
        # notes and the changelog must say so instead of calling such a session simply explicitly
        # off or never activated.
        calculator = read('skills/optimax/references/calculator.md')
        root_line = next(line for line in calculator.splitlines()
                         if line.startswith('- **Root normalisation.**'))
        self.assertIn('Nothing is migrated', root_line)
        self.assertIn('does not govern the primary checkout', root_line)
        self.assertIn('neither `on` nor `off` is carried over', root_line)
        self.assertIn('turned on or off again at the primary checkout', root_line)
        standing = next(line for line in calculator.splitlines()
                        if line.startswith('Standing default bypass.'))
        self.assertIn('no ledger at the primary checkout holds', standing)
        self.assertNotIn('A session that no ledger holds, in a project whose standing default is on', standing)
        self.assertIn('does not count as seen', standing)
        self.assertIn('treated as never activated at the primary checkout', standing)
        self.assertIn('--exact-root', standing)
        upgrade = read('INSTALL.md').split('## Upgrading', 1)[1].split('## Context', 1)[0]
        self.assertIn('does not govern the primary checkout', upgrade)
        self.assertIn('treated as never activated there', upgrade)
        self.assertIn('--exact-root', upgrade)
        for name in ('site/content/help/troubleshooting.md', 'site/content/help/limits.md'):
            with self.subTest(doc=name):
                self.assertIn('treated as unset at the primary checkout', read(name))
        self.assertIn('looks only at the primary checkout',
                      read('site/content/help/troubleshooting.md'))
        section = read('CHANGELOG.md').split('\n## 0.7.5', 1)[0]
        self.assertIn('does not govern the primary checkout', section)
        entry = next(line for line in section.splitlines()
                     if line.startswith('- The controller works on the primary checkout'))
        self.assertIn('does not govern the primary checkout', entry)
        known = next(line for line in section.splitlines()
                     if line.startswith('- A ledger left at a subdirectory or linked worktree '
                                         'by an older controller is not migrated'))
        self.assertIn('does not govern the primary checkout', known)
        self.assertIn('--exact-root', known)

class GuardDenialPrepareFormDocTests(unittest.TestCase):
    def test_denial_prepare_is_inline_json_not_a_stdin_heredoc(self):
        # P2a-12: _stdin_lines emits one inline `prepare --json` line (or, on Windows
        # with unsafe expansions in the request, a pointer to `status` for
        # prepare_json_template). Neither is a stdin heredoc, and saying so sends a
        # headless user toward a form the script permission rule does not cover.
        for name in ('skills/optimax/references/calculator.md',
                     'skills/optimax/references/platforms.md',
                     'site/content/help/troubleshooting.md'):
            with self.subTest(doc=name):
                text = read(name)
                self.assertNotIn('stdin heredoc example', text)
                self.assertNotIn('passes the request on stdin', text)
                self.assertNotIn('using stdin on POSIX', text)
        calculator = read('skills/optimax/references/calculator.md')
        denial = next(line for line in calculator.splitlines()
                      if line.startswith('A denial starts with `Optimax dispatch guard:'))
        self.assertIn('one-line `prepare --json`', denial)
        self.assertIn('prepare_json_template', denial)
        self.assertIn('unsafe', denial)
        self.assertIn('manual stdin', denial)
        platforms = read('skills/optimax/references/platforms.md')
        guard = next(line for line in platforms.splitlines()
                     if line.startswith('Codex dispatch guard.'))
        self.assertIn('one-line `prepare --json`', guard)
        self.assertIn('prepare_json_template', guard)
        self.assertIn('shell-safe', guard)
        self.assertIn('manual stdin', guard)
        # fh/F-P4a2-3: on Windows the one-line templates are the PowerShell `--%` form
        # (performance.py one_line), so another shell is pointed at a request file instead.
        self.assertIn('PowerShell only', guard)
        self.assertIn('request file', guard)
        skill_bullet = next(line for line in read('skills/optimax/SKILL.md').splitlines()
                            if line.startswith('- Pass `prepare` and `assess` requests on stdin'))
        self.assertIn('PowerShell only', skill_bullet)
        self.assertIn('request file', skill_bullet)
        self.assertIn('prepare_json_template', skill_bullet)
        site = read('site/content/help/troubleshooting.md')
        self.assertIn('one-line `prepare --json` command', site)
        trouble = next(line for line in site.splitlines()
                       if 'one-line `prepare --json` command' in line)
        self.assertIn('PowerShell only', trouble)
        self.assertIn('request file', trouble)
        section = read('CHANGELOG.md').split('\n## 0.7.5', 1)[0]
        entry = next(line for line in section.splitlines()
                     if line.startswith('- The references describe the guard'))
        self.assertIn('one-line `prepare --json`', entry)
        self.assertIn('prepare_json_template', entry)

    def test_calculator_denial_names_the_windows_template_as_powershell_only(self):
        # C36 mirror of fh/F-P4a2-3 (Db06): calculator.md's denial paragraph says, as platforms.md does, that
        # the Windows prepare_json_template is PowerShell only and another shell uses a request file.
        calculator = normal(read('skills/optimax/references/calculator.md'))
        self.assertIn('powershell only', calculator.lower())
        self.assertIn('request file', calculator)

    def test_shell_safe_claims_name_the_windows_path_placeholder_note(self):
        # C36 mirror of embermax/F-P2a-1 (Da06): on Windows a path that cannot be safely quoted is printed as a
        # placeholder such as `<project-root>` with one note to use the actual paths, so each "shell-safe"
        # claim about the deny text says so.
        for name in ('skills/optimax/references/calculator.md', 'skills/optimax/references/platforms.md'):
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertIn('`<project-root>`', text, name)
                self.assertIn('use the actual paths', text, name)


    def test_troubleshooting_headless_entry_names_all_three_json_templates(self):
        # C36 mirror of embermax/F-P4a2-3 (Db05): status and on print three one-line templates, and the help
        # troubleshooting entry for a denied headless controller call names all three, as INSTALL.md does.
        text = read('site/content/help/troubleshooting.md')
        entry = next(line for line in text.splitlines()
                     if line.startswith('- **The controller command is denied in `claude -p` or auto mode.**'))
        for name in ('`prepare_json_template`', '`prepare_advisor_json_template`', '`assess_json_template`'):
            self.assertIn(name, entry)

class CrossOsReplayClaimDocTests(unittest.TestCase):
    def test_replay_compatibility_claim_excludes_cross_os_root_histories(self):
        # P1-2: 0.7.6 accepts a recorded root in either system's syntax as text and can
        # use a committed copy as binding evidence, but 0.7.4/0.7.5 validate the root
        # before that check with the host's own path rules, so they reject a ledger
        # whose recorded root (metadata or a relocation target) is in the other
        # system's syntax even when git vouches for the committed copy. An unqualified
        # bidirectional replay claim must therefore be qualified wherever it appears.
        calculator = read('skills/optimax/references/calculator.md')
        abandon = next(line for line in calculator.splitlines()
                       if line.startswith('Abandon adds no ledger key'))
        joined = ' '.join(abandon.split())
        # The replay sentence is now conditioned on the recorded roots being in the
        # reading host's own syntax; the bare legacy sentence must be gone. Check that
        # the qualifier text precedes the replay clause rather than banning the clause
        # itself, which a correct qualified form still contains.
        self.assertIn('in this host', joined)
        self.assertLess(joined.index('in this host'),
                        joined.index('controllers replay the new abandon rows'))
        for phrase in ('ordinary excluded assessments',
                       'cross-OS', "other system's", 'binding mismatch'):
            with self.subTest(phrase=phrase):
                self.assertTrue(phrase in abandon or phrase in calculator,
                                phrase + ' names the cross-OS limit near the abandon replay claim')
        self.assertIn('Windows', abandon)
        self.assertIn('POSIX', abandon)
        self.assertIn('relocation target', abandon)
        self.assertIn('0.7.4', abandon)
        self.assertIn('0.7.5', abandon)
        # Unqualified legacy form: no qualifier anywhere before the replay clause.
        legacy = ('the 0.7.4 and 0.7.5 controllers replay the new abandon rows as ordinary '
                  'excluded assessments. On ledgers that have not adopted v7,')
        self.assertNotIn(legacy, joined)
        self.assertNotIn('that have not adopted v7, the 0.7.4 and 0.7.5 controllers replay',
                         joined)
        # Relocate appends a row and leaves row 1 unchanged, so it cannot make a
        # foreign-syntax metadata root readable by 0.7.4/0.7.5, which reject row 1
        # before reading relocation rows. Updating the reader is the remedy.
        self.assertNotIn('or relocate the ledger on the host that will read it', joined)
        self.assertIn('update it first', joined)
        self.assertIn('does not rewrite the metadata root', joined)
        self.assertIn('before they read any relocation row', joined)
        for path in ('site/content/docs/ledger-and-controller.md',
                     'site/content/help/troubleshooting.md'):
            with self.subTest(path=path):
                site = read(path)
                self.assertNotIn('relocate the ledger on the host that will read it', site)
                self.assertIn('cannot read a relocated ledger', site)
        changelog = read('CHANGELOG.md')
        section = changelog.split('\n## 0.7.5', 1)[0]
        self.assertNotIn('Controllers 0.7.4 and 0.7.5 replay a ledger that 0.7.6 wrote', section)
        self.assertNotIn('replay its ledgers identically', section)
        entry = next(line for line in section.splitlines()
                     if line.startswith('- The replay compatibility'))
        self.assertIn('0.7.5', entry)
        self.assertIn('Windows', entry)
        self.assertTrue('POSIX' in entry or 'other system' in entry or 'other OS' in entry)
        self.assertIn('binding mismatch', entry)


    def test_every_v7_forward_incompatibility_warning_covers_a_fresh_v7_ledger(self):
        # C36 mirror of oh/F-P1-2: a ledger that 0.7.6 creates starts on v7 with no adoption row, so each public
        # warning that pre-0.7.6 versions cannot read the v6 to v7 adoption also says they cannot read a fresh one.
        warning = 'before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption'
        names = ('README.md', 'INSTALL.md', 'skills/optimax/SKILL.md', 'skills/optimax/references/policy.md',
                 'site/content/docs/ledger-and-controller.md', 'site/content/docs/routing-policy.md',
                 'site/content/help/install.md', 'site/content/help/what-is-optimax.md', 'CHANGELOG.md')
        for name in names:
            text = read(name)
            if name == 'CHANGELOG.md':
                text = text.split('\n## 0.7.5', 1)[0]
            lines = [line for line in text.splitlines() if warning in line]
            with self.subTest(doc=name):
                self.assertTrue(lines, f'{name} no longer carries the v7 forward-incompatibility warning')
                for line in lines:
                    self.assertIn('starts on v7 even before any adoption row', line, name)

class ReviewGraphDestinationDocTests(unittest.TestCase):
    def test_build_pins_destination_and_rejects_stale_graph(self):
        text = normal(read('skills/review-ladder/SKILL.md').split('**Context stack for reviewers.**', 1)[1].split('What enforces it:', 1)[0])
        for phrase in ('graphify_out=graphify-out graphify update <copy> --no-cluster',
                       'fresh copy', 'verify the build succeeded',
                       'verify the graph indexes the frozen candidate',
                       'do not use a stale graph'):
            self.assertIn(phrase, text)

    def test_unavailable_is_offered_only_for_a_tool_the_guard_does_not_require(self):
        # r2e0b/F-C3-2 (+ r2sl/F-C3-4): both unavailable offers in the Context-stack paragraph
        # must carry calculator.md's rule -- a tool is required when its command is installed
        # and, when wire consent is recorded, it is wired; `unavailable` is only for a tool
        # the guard does not require. An unqualified "not wired" offer denies a brief for a
        # manifest-listed Graphify whose command is installed with consent recorded.
        text = normal(read('skills/review-ladder/SKILL.md').split('**Context stack for reviewers.**', 1)[1].split('What enforces it:', 1)[0])
        for phrase in ('is denied while the manifest lists graphify and graphify is required',
                       'its command is installed and, when wire consent is recorded, it is wired',
                       'a tool the guard does not require says `unavailable`',
                       '`graphify=unavailable`, `leanctx=unavailable`',
                       'a required tool never says `unavailable`'):
            self.assertIn(phrase, text)
        self.assertNotIn('a tool that is not wired says `unavailable`', text)
        self.assertNotIn('is denied while the manifest lists graphify)', text)
        # r3el/F-C3-2: the site page must carry the same rule, not the unqualified
        # "not wired" offer a required (installed, consent-recorded) tool denies.
        site = normal(read('site/content/docs/review-ladder.md'))
        for phrase in ('a tool the guard does not require says `unavailable`',
                       '`graphify=unavailable`, `leanctx=unavailable`',
                       'a required tool never says `unavailable`'):
            self.assertIn(phrase, site)
        self.assertNotIn('a tool that is not wired says `unavailable`', site)
        # r4emd/F-C3-1: the Optimax SKILL Claude Code dispatch-marker bullet must
        # carry the same rule, scoped to that bullet (not the whole file). The
        # guard denies `unavailable` for an installed tool with no consent file
        # (dispatch_guard.py _wire_granted treats a missing map as granted, then
        # _stack_problems requires the graph), so "absent or unwired" would get
        # a brief denied; `unavailable` is only for a tool the guard does not require.
        skill_bullet = normal(read('skills/optimax/SKILL.md')
                              .split('- Claude Code: the brief has a line', 1)[1]
                              .split('- Codex: name the task', 1)[0])
        for phrase in ('the review-ladder skill builds the graph',
                       'a tool the guard does not require says `unavailable`',
                       'a required tool never says `unavailable`',
                       '`agentmemory` is always `off`'):
            self.assertIn(phrase, skill_bullet)
        self.assertNotIn('absent or unwired', skill_bullet)
        self.assertNotIn('uninstalled or unwired', skill_bullet)
        # r4emd/F-C3-2: the platforms.md "Review stack line and review sessions"
        # paragraph must carry the same rule, scoped to that paragraph (not the
        # whole file, so calculator.md:91 -- which defines "required" in its
        # preceding sentence -- is untouched). The guard denies `unavailable`
        # for an installed tool with no consent file (dispatch_guard.py
        # _wire_granted treats a missing map as granted, then _stack_problems
        # requires the graph), so "absent or unwired" would get a brief denied;
        # `unavailable` is only for a tool the guard does not require.
        platforms_paragraph = normal(next(
            para for para in read('skills/optimax/references/platforms.md').split('\n\n')
            if para.startswith('Review stack line and review sessions.')))
        for phrase in ('agentmemory=off` for available tools; a tool the guard does not require says `unavailable`',
                       'a tool the guard does not require says `unavailable`',
                       'a required tool never says `unavailable`',
                       'a tool is required when its command is installed and, when wire consent is recorded, it is wired'):
            self.assertIn(phrase, platforms_paragraph)
        self.assertNotIn('absent or unwired', platforms_paragraph)
        self.assertNotIn('uninstalled or unwired', platforms_paragraph)


    def test_every_printed_build_command_pins_the_destination(self):
        # C36 mirror of hh/F-P4a2-1 (Db01): the guard now prints the pinned build command, so each page that
        # quotes it pins GRAPHIFY_OUT too; an inherited override would otherwise write the graph elsewhere.
        for name in ('skills/optimax/references/calculator.md', 'site/content/docs/review-ladder.md',
                     'site/content/help/review-ladder.md'):
            with self.subTest(doc=name):
                text = normal(read(name))
                self.assertIn('graphify_out=graphify-out graphify update <copy> --no-cluster', text, name)
                self.assertEqual(text.count('graphify update <copy>'),
                                 text.count('graphify_out=graphify-out graphify update <copy>'), name)

class ReviewGraphWriteBoundaryDocTests(unittest.TestCase):
    def test_graphify_review_discloses_and_limits_writes(self):
        text = normal(read("skills/review-ladder/SKILL.md").split("**Context stack for reviewers.**", 1)[1].split("What enforces it:", 1)[0])
        for phrase in ("graphify_no_auto_refresh=1", "update, query, path and explain",
                       "user-scope skills", "cache/last_query_stamp",
                       "writable graph directory", "authorized copy"):
            self.assertIn(phrase, text)


class HookActivationPrecedenceDocTests(unittest.TestCase):
    def test_hook_command_takes_precedence_for_codex_environment_default(self):
        text = normal(read("skills/optimax/SKILL.md").split("At session start", 1)[1].split("Every explicit bare invocation", 1)[0])
        for phrase in ("run the hook’s printed `on` command exactly as printed",
                       "codex", "hook environment", "agent shell",
                       "without `--source`", "disclose the environment source",
                       "on resume and compaction"):
            self.assertIn(phrase, text)


class LinkedWorktreeStatusGateDocTests(unittest.TestCase):
    def test_status_and_target_sync_gate_are_distinguished(self):
        text = normal(read('skills/optimax/SKILL.md').split('Ledger git sync is enabled', 1)[1].split('Use [scripts/performance.py]', 1)[0])
        for phrase in ('ordinary `status` normalizes a linked worktree to the primary checkout',
                       '`sync` and `reconcile` check the target checkout',
                       'inspect the target checkout read-only',
                       'git ls-tree head', 'git show head:.optimax/team.json',
                       'byte for byte', 'not symlinked', '`optimax_sync=0`',
                       '`optimax_autoactivate=0`', '`team_unverified`'):
            self.assertIn(phrase, text)


class HookIdentityGuidanceDocTests(unittest.TestCase):
    def test_identity_guidance_describes_hook_exceptions_and_refusal(self):
        skill = normal(read("skills/optimax/SKILL.md").split("1. Identify the host", 1)[1].split("2. Resolve", 1)[0])
        platforms = normal(read("skills/optimax/references/platforms.md").split("## Trusted ids", 1)[1].split("## Claude", 1)[0])
        calculator = normal(read("skills/optimax/references/calculator.md").split("**User id.**", 1)[1].split("**", 1)[0])
        self.assertIn("`auto` in any letter case means resolve, not an id", skill)
        for text in (platforms, calculator):
            for phrase in ("codex", "hook environment", "standing default", "project",
                           "no ledger holds the session", "`--user`"):
                self.assertIn(phrase, text)
            self.assertNotIn("once an id is known, the `status` command", text)
        for phrase in ("wrong session id", "phantom session", "wrong user",
                       "refuses", "`--allow-second-user`"):
            self.assertIn(phrase, platforms)


class DispatchDenialRecoveryDocTests(unittest.TestCase):
    def test_recovery_depends_on_denial_and_prepare_uses_json(self):
        skill = normal(read("skills/optimax/SKILL.md"))
        platforms = normal(read("skills/optimax/references/platforms.md"))
        for phrase in ("optimax guard active (0.7.6)", "self-test",
                       "correct the review stack line", "reuse the existing reservation",
                       "only when a new reservation is needed", "`--json`"):
            self.assertTrue(phrase in skill, "missing skill guidance: " + phrase)
        self.assertIn("inline `--json`", platforms)
        self.assertNotIn("the deny text is shell-safe and passes the request on stdin", platforms)


class FollowupEnforcementScopeDocTests(unittest.TestCase):
    def test_followup_policy_and_root_sender_only_enforcement(self):
        skill = read("skills/optimax/SKILL.md")
        paragraphs = [
            next(p for p in skill.split("\n\n") if p.startswith("The pure readiness/checkpoint helper")),
            next(line for line in skill.splitlines() if line.startswith("- A finished helper whose run is assessed")),
            next(p for p in read("skills/optimax/references/native-modes.md").split("\n\n") if p.startswith("The optional checkpoint")),
            next(p for p in read("skills/optimax/references/parallel-execution.md").split("\n\n") if p.startswith("The host must render a visible checkpoint")),
        ]
        for paragraph in paragraphs:
            with self.subTest(paragraph=paragraph[:65]):
                text = normal(paragraph)
                self.assertIn("root sender", text)
                self.assertIn("nested sender", text)
        self.assertIn("a finished helper whose run is assessed gets no follow-up work", normal(paragraphs[1]))
        self.assertIn("new or fix work is a new prepared dispatch", normal(paragraphs[1]))


class NoHelperIdFollowupDocTests(unittest.TestCase):
    def test_no_helper_id_distinguishes_claude_id_from_codex_token(self):
        skill = next(line for line in read("skills/optimax/SKILL.md").splitlines()
                     if line.startswith("- Always assess with the actual receipt"))
        text = normal(skill)
        for phrase in ("use `--no-helper-id` only if no helper can be identified",
                       "on claude code it records no agent id to match",
                       "cannot block a follow-up by helper id",
                       "on codex a root message whose target carries the run's reservation token",
                       "can still be denied",
                       "does not cancel a running helper"):
            self.assertIn(phrase, text)
        self.assertNotIn("it cannot block follow-ups by helper id and does not cancel", text)

    def test_calculator_abandon_and_followups_distinguish_hosts(self):
        calculator = read("skills/optimax/references/calculator.md")
        abandon = normal(next(line for line in calculator.splitlines() if line.startswith("- **abandon.**")))
        for phrase in ("on claude, that records no agent id to match",
                       "a follow-up by helper id cannot be blocked",
                       "on codex a root message whose target carries the run's reservation token is still denied",
                       "does not cancel a helper"):
            self.assertIn(phrase, abandon)
        self.assertNotIn("this cannot block follow-ups by helper id and does not cancel a helper", abandon)
        followups = normal(next(p for p in calculator.split("\n\n") if p.startswith("Follow-ups. From the root only")))
        for phrase in ("a legacy or `--no-helper-id` claude abandon row has no id to match",
                       "even when `abandon --no-helper-id` stored no target"):
            self.assertIn(phrase, followups)

    def test_platforms_and_troubleshooting_warn_codex_token_still_denies(self):
        platforms = normal(next(p for p in read("skills/optimax/references/platforms.md").split("\n\n")
                                if p.startswith("Codex follow-ups.")))
        for phrase in ("matching an assessed run of this session is denied when the sender is the root",
                       "even when the run was closed with `abandon --no-helper-id`",
                       "no target is stored",
                       "reservation token",
                       "still denied"):
            self.assertIn(phrase, platforms)
        troubleshooting = next(line for line in read("site/content/help/troubleshooting.md").splitlines()
                               if line.startswith("- For any run that will not be scored"))
        text = normal(troubleshooting)
        for phrase in ("only if the helper cannot be identified",
                       "records no agent id",
                       "cannot block follow-ups by helper id",
                       "on codex a root message whose target carries the run's reservation token can still be denied",
                       "does not cancel a live helper"):
            self.assertIn(phrase, text)
        self.assertNotIn("only if the helper cannot be identified; it cannot block follow-ups by helper id. abandon closes", text)


class CodexReceiptAmbiguityRemedyDocTests(unittest.TestCase):
    def test_agent_path_remedy_distinguishes_labelled_and_unlabelled_tasks(self):
        for path in ("skills/optimax/references/platforms.md",
                     "skills/optimax/references/calculator.md",
                     "site/content/docs/hosts-and-native-modes.md"):
            text = normal(read(path))
            with self.subTest(path=path):
                for phrase in ("if two tasks share the 12 hex the lookup is ambiguous (exit 3",
                               "a labelled task's full",
                               "resolves it",
                               "the unlabelled task's full",
                               "does not: a bare",
                               "matches that task and any labelled twin",
                               "stays ambiguous",
                               "report requested-only attribution and use `abandon`"):
                    self.assertIn(phrase, text)
                self.assertNotIn("pass the `agent_path`)", text)
        platforms = normal(next(p for p in read("skills/optimax/references/platforms.md").split("\n\n")
                                if p.startswith("Codex. Each child thread")))
        for phrase in ("exactly one match is accepted",
                       "more than one is ambiguous (exit 3) and lists the candidates",
                       "a labelled task's full `agent_path` resolves it",
                       "the unlabelled task's full `agent_path` does not",
                       "a bare `/root/ox_<12hex>` still matches",
                       "its receipt cannot be selected by `--task-name` alone"):
            self.assertIn(phrase, platforms)
        self.assertNotIn("so pass the full `agent_path`", platforms)


class NativeReceiptBridgeDocTests(unittest.TestCase):
    def test_native_modes_explains_reservation_fields_added_to_finder_output(self):
        paragraph = next(p for p in read("skills/optimax/references/native-modes.md").split("\n\n")
                         if "validate_receipt(reservation, receipt)" in p)
        text = normal(paragraph)
        for phrase in ("the successful finder output by itself is not that receipt object",
                       "only `effective_model_id`, `effective_effort`, `execution_id`, `source_path`, `host` and `record_count`",
                       "contains none of `run_id`, `epoch`, `requested_model_id` or `requested_effort`",
                       "build the validator input by adding those four fields from the original reservation",
                       "take only the finder's `effective_model_id`, `effective_effort` and `execution_id` from its output",
                       "do not invent any of them",
                       "the validator then checks those added fields and the finder's effective pair against the reservation"):
            self.assertIn(phrase, text)

    def test_site_native_modes_explains_reservation_fields_added_to_finder_output(self):
        text = normal(read("site/content/docs/hosts-and-native-modes.md"))
        for phrase in ("the successful finder output by itself is not that receipt object",
                       "contains none of `run_id`, `epoch`, `requested_model_id` or `requested_effort`",
                       "adding those four fields from the original reservation",
                       "take only the finder's `effective_model_id`, `effective_effort` and `execution_id` from its output",
                       "do not invent any of them"):
            self.assertIn(phrase, text)

    def test_finder_schema_named_in_bridge_docs_matches_receipt_py(self):
        # The six finder fields the bridge docs name are the six both host finders return.
        source = read("skills/optimax/scripts/receipt.py")
        for host in ("claude", "codex"):
            self.assertIn(f'host="{host}"', source)
        self.assertIn("return dict(effective_model_id=model, effective_effort=effort, execution_id=agent_id,", source)
        self.assertIn("return dict(effective_model_id=model, effective_effort=effort, execution_id=execution_id,", source)
        platforms = normal(read("skills/optimax/references/platforms.md"))
        self.assertIn("{effective_model_id, effective_effort, execution_id, source_path, host, record_count}", platforms)


class ClaudeCompletionFallbackDocTests(unittest.TestCase):
    def test_platforms_states_explicit_finished_false_does_not_block_transcript_fallback(self):
        paragraph = next(p for p in read("skills/optimax/references/platforms.md").split("\n\n")
                         if p.startswith("Claude Code. Each subagent writes"))
        text = normal(paragraph)
        for phrase in ("treats the run as complete when the meta file has `finished: true`",
                       "otherwise, when the transcript ends with a final reply or a completed report handback",
                       "an explicit `finished: false` does not block that transcript-ending fallback",
                       "the fallback also applies when the field is absent or the meta file is missing"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertNotIn("or, without that field, when the transcript ends", text)

    def test_receipt_py_fallback_ignores_present_false_finished(self):
        # The doc wording above matches _claude_completion: only finished is True,
        # stoppedByUser is True, or truncation short-circuits the transcript fallback;
        # a present-and-false finished falls through to _claude_transcript_finished.
        source = read("skills/optimax/scripts/receipt.py")
        completion = source.split("def _claude_completion(", 1)[1].split("\ndef _claude_projects(", 1)[0]
        self.assertIn('meta.get("finished") is True', completion)
        self.assertIn('meta.get("stoppedByUser") is True', completion)
        self.assertIn("if _claude_transcript_finished(records):", completion)
        self.assertNotIn('meta.get("finished") is False', completion)
        self.assertNotIn('"finished" not in meta', completion)
        self.assertNotIn("'finished' not in meta", completion)


class ResumedSettingsPrecedenceDocTests(unittest.TestCase):
    def test_platforms_states_settings_error_precedes_resumed(self):
        text = normal(read("skills/optimax/references/platforms.md"))
        for phrase in ("when a run is both resumed and has mixed or unknown model/effort settings, the finder reports the settings problem first: exit 4, not exit 3",
                       "a resumed run whose settings are consistent still exits 3"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        claude = normal(next(p for p in read("skills/optimax/references/platforms.md").split("\n\n")
                             if p.startswith("Claude Code. Each subagent writes")))
        for phrase in ("a helper continued with `sendmessage` is a resumed transcript, which the finder refuses, so that run cannot be scored; prepare a new run for rework",
                       "the settings check comes first: if the resumed segments ran with mixed or unknown settings, the finder exits 4 rather than 3; exit 3 (`resumed`) is reported only when the segments share one consistent pair"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, claude)
        self.assertNotIn("which the finder refuses with exit 3,", claude)
        codex = normal(next(p for p in read("skills/optimax/references/platforms.md").split("\n\n")
                            if p.startswith("Codex. Each child thread")))
        self.assertIn("a second turn (more than one `task_started`) is a resumed run and exits 3, unless its turn settings are mixed or unknown, in which case the settings error (exit 4) comes first", codex)

    def test_site_hosts_states_settings_error_precedes_resumed(self):
        text = normal(read("site/content/docs/hosts-and-native-modes.md"))
        self.assertIn("when a run is both resumed and has mixed or unknown settings, the finder reports the settings error (exit 4) first, not the resumed error (exit 3)", text)

    def test_receipt_py_checks_settings_before_resumed_on_both_hosts(self):
        # The wording above matches the check order: _single_pair (exit 4) runs before either
        # resumed check (exit 3) on Claude, and before the multiple task_started check on Codex.
        source = read("skills/optimax/scripts/receipt.py")
        claude = source.split("def _claude_receipt(", 1)[1].split("# --- Codex", 1)[0]
        self.assertLess(claude.index("_single_pair(pairs"), claude.index('_fail("resumed"'))
        codex = source.split("def find_codex(", 1)[1].split("# --- Pi", 1)[0]
        self.assertLess(codex.index("_single_pair(pairs"), codex.index('_fail("resumed"'))
        pi = source.split("def _pi_session(", 1)[1].split("def _gateway_scan", 1)[0]
        self.assertLess(pi.index("mixed_or_unknown_settings"), pi.index('_fail("resumed"'))


class PiGatewayScopeDocTests(unittest.TestCase):
    def test_skill_scopes_pi_preflight_to_pi_and_leaves_other_routes_requested_only(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertNotIn("before dispatching a helper through pi or another openai-compatible gateway", text)
        for phrase in ("before dispatching a helper through pi, run `receipt.py pi-preflight` and do not dispatch on exit 7",
                       "that preflight checks pi's `models.json` configuration only; it does not validate another client or gateway",
                       "a non-7 result is not a clearance for a lane dispatched through another client or gateway",
                       "such a lane is requested-only unless its actual route is separately verified",
                       "never assessed with `verified: true`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_platforms_scopes_preflight_and_pi_to_supported_evidence(self):
        text = normal(read("skills/optimax/references/platforms.md"))
        self.assertNotIn("before every pi or gateway dispatch", text)
        for phrase in ("before every pi dispatch, run the read-only preflight",
                       "it checks pi's `models.json` configuration for the dispatching pi client only and has no generic client or gateway probe",
                       "a `pi-preflight` result does not validate another client's configuration or the actual gateway route",
                       "a non-pi client, or pi through a gateway whose logs are not in omniroute's format, cannot be attested by `receipt.py pi`",
                       "such a lane remains requested-only unless its actual route is separately verified",
                       "the gateway log it reads by default is omniroute's application log",
                       "its output identifies the gateway as `omniroute`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_receipt_py_reads_pi_config_and_omniroute_log_shape_only(self):
        # Anchors for the wording above: preflight resolves only Pi models.json, and
        # the pi report attests only a Pi session against OmniRoute-format gateway records.
        source = read("skills/optimax/scripts/receipt.py")
        models_path = source.split("def _models_json_path(", 1)[1].split("def _load_models(", 1)[0]
        self.assertIn("PI_CODING_AGENT_DIR", models_path)
        self.assertIn('".pi" / "agent"', models_path)
        self.assertIn('"models.json"', models_path)
        preflight = source.split("def preflight_pi(", 1)[1].split("INSTANT_PATTERN", 1)[0]
        self.assertIn("_load_models(path)", preflight)
        self.assertIn("_resolve_pi_model(providers, model, provider)", preflight)
        find_pi = source.split("def find_pi(", 1)[1].split("# --- CLI", 1)[0]
        self.assertIn('".omniroute" / "logs" / "application" / "app.log"', find_pi)
        self.assertIn('gateway="omniroute"', find_pi)
        scan = source.split("def _gateway_scan(", 1)[1].split("def _pi_window(", 1)[0]
        self.assertIn("GATEWAY_REQUEST.match(msg)", scan)
        self.assertIn('tag not in ("ROUTING", "HTTP")', scan)


class S4InvalidatedEvidencePrecedenceDocTests(unittest.TestCase):
    def test_skill_and_site_state_invalidation_precedence_over_scoped_revisit(self):
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md"):
            text = normal(read(path))
            for phrase in ("gets a scoped revisit of the affected partitions at the highest completed rung",
                           "that scoped revisit suffices only when the repair does not invalidate earlier evidence",
                           "when it does invalidate earlier evidence, the invalidation rule below takes precedence: "
                           "revisit the affected earlier scopes and rungs and restore their two clean passes "
                           "on the changed candidate before accepting that coverage",
                           "say lower rungs were not re-run only for unaffected scopes",
                           "this restoration takes precedence over a highest-rung scoped revisit for a behavioral "
                           "s4 repair; the scoped revisit suffices only for evidence the repair does not invalidate"):
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)


class StatusReceiptTemplateScopeDocTests(unittest.TestCase):
    def test_skill_scopes_status_receipt_template_to_an_on_session_and_points_to_per_run_recovery(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertNotIn("`status` and `prepare` print the exact `receipt_command` for the host", text)
        for phrase in ("`prepare` prints the exact `receipt_command` for the run it just reserved",
                       "while the session is on, `status` also prints a `receipt_command` template",
                       "an off or unset `status` prints no templates",
                       "do not turn the session back on just to fetch one",
                       "recover a lost one by submitting `assess` without the receipt fields",
                       "whose refusal names the receipt command built from the run's own session, run token and launch time",
                       "while the session is on, `on` and `status` print `prepare_template`",
                       "an off or unset `status` still reports `pending_runs` (empty)",
                       "prints neither set of templates"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_calculator_scopes_templates_and_receipt_command_and_gives_cross_session_recovery(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        for phrase in ("while off or unset, `status` prints none of these templates and `pending_runs` is empty",
                       "the run token is a placeholder and the launch cutoff is also a placeholder",
                       "`prepare` returns `receipt_command` for the run it just reserved",
                       "if it is lost after turning off or moving to a new session, do not turn the session back on "
                       "just to fetch a template",
                       "the refusal names the receipt command built from the run's own session, run token and "
                       "launch time"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_readme_and_site_scopes_status_templates_to_an_on_session(self):
        expectations = {
            "README.md": ("while the session is on, `on` and `status` print ready-to-fill `prepare_template` and "
                           "`assess_template` commands",
                          "an off or unset `status` still reports `pending_runs` (empty)",
                          "prints none of those templates",
                          "`prepare` prints the exact `receipt_command` for the run it just reserved"),
            "site/content/docs/ledger-and-controller.md": (
                "while the session is on, `status` and `on` print `prepare_template`",
                "an off or unset `status` prints none of them",
                "`prepare` returns the exact `receipt_command` for its run"),
            "site/content/help/session-controls.md": (
                "while the session is on, the `status` and `on` output prints",
                "an off or unset `status` still reports `pending_runs` (empty)",
                "prints none of those templates",
                "`prepare` prints the exact `receipt_command` for the run it reserved"),
        }
        for path, phrases in expectations.items():
            text = normal(read(path))
            for phrase in phrases:
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)
        troubleshooting = normal(read("site/content/help/troubleshooting.md"))
        self.assertNotIn("use the `receipt_command` from `status` or `prepare` to find the receipt", troubleshooting)
        for phrase in ("do not turn the session back on just to fetch a template",
                       "the refusal names the receipt command built from the run's own session, run token and "
                       "launch time"):
            with self.subTest(path="site/content/help/troubleshooting.md", phrase=phrase):
                self.assertIn(phrase, troubleshooting)
        install = normal(read("INSTALL.md"))
        self.assertNotIn("templates that `on` and `status` print", install)
        self.assertIn("`on` and an on-session `status` print", install)

    def test_receipt_template_code_anchors_match_the_wording(self):
        # _status adds templates only when enabled; _templates builds a generic (run-less) command for one
        # platform or both; prepare builds the per-run command with the run's launch; an assess refusal for a
        # known run builds it from the run's own session and launch.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("if enabled:\n            notices.update(self._templates(session, state, platform, rows=rows))", source)
        self.assertIn("_receipt_commands(platforms, session, None, windows)", source)
        self.assertIn('platforms = [platform] if platform in ("claude", "codex") else ["claude", "codex"]', source)
        self.assertIn('_receipt_commands([platform], session, run["run_id"],', source)
        self.assertIn('launched=written["launched"][run["run_id"]]', source)
        self.assertIn('parent = run["session"] if run else session', source)
        self.assertIn("_receipt_commands(platforms, parent, run_id if run else None, launched=launched)", source)


class KillSwitchScopeDocTests(unittest.TestCase):
    def test_entry_point_distinguishes_ledger_state_from_hook_enforcement(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertNotIn("`optimax_autoactivate=0` is a kill switch.", text)
        for phrase in ("ledger state and hook enforcement are different things",
                       "an explicit `on` can coexist with `optimax_autoactivate=0` in the hook environment",
                       "`status` still reports the session as enabled from the recorded ledger state",
                       "that does not show the ordinary guard checks are enforcing policy",
                       "do not infer a verified host guard from `session_state: \"on\"`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_guard_enforcement_paragraph_carries_the_switch_exception(self):
        skill = read("skills/optimax/SKILL.md")
        paragraph = next(p for p in skill.split("\n\n") if p.startswith("The pure readiness/checkpoint helper"))
        text = normal(paragraph)
        for phrase in ("does not run when `optimax_autoactivate=0` is set in the hook environment",
                       "even in a session the ledger reports as on",
                       "the `stop` hook is off under it too",
                       "but the review checks keep running",
                       "only `optimax_guard=0` turns them off"):
            with self.subTest(paragraph="guard", phrase=phrase):
                self.assertIn(phrase, text)
        line = next(line for line in skill.splitlines() if line.startswith("- Codex: name the task"))
        text = normal(line)
        for phrase in ("under `optimax_autoactivate=0` the self-test helper starts",
                       "that start does not by itself show the hooks are untrusted"):
            with self.subTest(paragraph="self-test", phrase=phrase):
                self.assertIn(phrase, text)

    def test_code_anchors_for_the_switch_split_match_the_wording(self):
        guard = read(GUARD_SCRIPT)
        prompt_region = guard.split("def _decide_prompt", 1)[1].split("def _decide_stop", 1)[0]
        self.assertIn("_guard_off(env)", prompt_region)
        self.assertNotIn("_switched_off", prompt_region)
        stack_region = guard.split("def _decide_stack_tool", 1)[1].split("def _decide_prompt", 1)[0]
        self.assertNotIn("_switched_off", stack_region)
        stop_region = guard.split("def _decide_stop", 1)[1].split("def _output", 1)[0]
        self.assertIn("_switched_off(env)", stop_region)
        decide_region = guard.split("def _decide(payload, env):", 1)[1].split("def _review_dispatch_check", 1)[0]
        switched = [index for index in range(len(decide_region))
                      if decide_region.startswith("_switched_off(env)", index)]
        self.assertEqual(len(switched), 2)
        review_call = decide_region.index("_review_dispatch_check(")
        self.assertLess(switched[0], review_call)
        self.assertLess(review_call, switched[1])
        self.assertIn('if str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _OFF_VALUES:', guard)
        calculator = normal(read("skills/optimax/references/calculator.md"))
        for phrase in ("except that the review checks below honour only `optimax_guard=0`",
                       "only `optimax_guard=0` switches them off "
                       "(`optimax_autoactivate=0` does not turn the review checks off)"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, calculator)
        policy = normal(read("skills/optimax/references/policy.md"))
        for phrase in ("it turns off the scored dispatch rules, the follow-up checks and the `stop` hook",
                       "it does not turn off the review checks: only `optimax_guard=0` does"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, policy)
        performance = read("skills/optimax/scripts/performance.py")
        self.assertIn('enabled = state["sessions"].get(session, {}).get("enabled", False)', performance)
        self.assertIn("return dict(notices, enabled=enabled,", performance)


class StatusTemplatesOnlyWhenOnDocTests(unittest.TestCase):
    def test_status_templates_and_receipt_command_are_on_only_but_pending_runs_always_reported(self):
        # _status adds _templates (incl. receipt_command/assess_instruction) only when enabled;
        # pending_runs is set unconditionally and _pending_runs returns [] off/unset.
        expectations = {
            "README.md": (
                "while the session is on, `on` and `status` print ready-to-fill `prepare_template` and "
                "`assess_template` commands",
                "an off or unset `status` still reports `pending_runs` (empty)",
                "prints none of those templates",
            ),
            "site/content/help/session-controls.md": (
                "while the session is on, the `status` and `on` output prints",
                "the `receipt_command` template for your host",
                "an off or unset `status` still reports `pending_runs` (empty)",
                "prints none of those templates",
            ),
            "site/content/docs/ledger-and-controller.md": (
                "while the session is on, `status` and `on` print `prepare_template`",
                "`receipt_command` and `assess_instruction`",
                "an off or unset `status` prints none of them",
                "`status` always reports `pending_runs` (empty while off or unset)",
                "`prepare` returns the exact `receipt_command` for its run",
            ),
            "skills/optimax/SKILL.md": (
                "while the session is on, `on` and `status` print `prepare_template`",
                "an off or unset `status` still reports `pending_runs` (empty)",
                "prints neither set of templates",
            ),
            "skills/optimax/references/calculator.md": (
                "while off or unset, `status` prints none of these templates and `pending_runs` is empty",
                "while the session is on they also print",
                "on windows the stdin templates are powershell here-strings",
                "in git bash use",
                "or a request file instead",
            ),
        }
        for path, phrases in expectations.items():
            text = normal(read(path))
            for phrase in phrases:
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)
        for path in ("README.md", "site/content/help/session-controls.md"):
            with self.subTest(path=path, phrase="stale none-of-them including pending_runs"):
                self.assertNotIn("and `pending_runs`; an off or unset `status` prints none of them", normal(read(path)))
        with self.subTest(path="skills/optimax/SKILL.md", phrase="stale neither including pending_runs"):
            self.assertNotIn("an off or unset `status` prints neither.", normal(read("skills/optimax/SKILL.md")))

    def test_status_code_anchors_keep_templates_on_only_and_pending_runs_always(self):
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("if enabled:\n            notices.update(self._templates(session, state, platform, rows=rows))", source)
        self.assertIn('notices["pending_runs"] = self._pending_runs(session, state, latest)', source)
        self.assertIn('if latest is None or not latest["enabled"]:\n            return []', source)
        self.assertIn("receipt_command=receipt,", source)


class DamagedLedgerOffAppendDocTests(unittest.TestCase):
    def test_damaged_ledger_off_appends_a_row_only_when_needed(self):
        # _lenient_off backs up and repairs, and appends a session event only when `changed`
        # (latest is not False): a prefix already holding this session off repairs with
        # changed false and no new row, while ledger_repaired reports the repair.
        expectations = {
            "README.md": (
                "cuts a torn tail",
                "records a new off event only when the retained state needs one",
                "already has the session off appends no",
                "`changed` is false and `ledger_repaired`",
            ),
            "site/content/help/session-controls.md": (
                "cuts the file before the first row that does not validate",
                "records a new off event only when the retained state needs one",
                "already has the session off appends no",
                "`changed` is false and `ledger_repaired`",
            ),
            "site/content/help/troubleshooting.md": (
                "cuts the file before the first row that does not validate",
                "records a new off event only when the retained state needs one",
                "already has the session off appends no",
                "`changed` is false and `ledger_repaired`",
            ),
            "site/content/docs/ledger-and-controller.md": (
                "cuts the file before the first row that does not validate",
                "records a new off event only when the retained state needs one",
                "already has the session off appends no",
                "`changed` is false and `ledger_repaired`",
            ),
        }
        for path, phrases in expectations.items():
            text = normal(read(path))
            for phrase in phrases:
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)
            for stale in ("appends one row", "appends one `off` row"):
                with self.subTest(path=path, phrase=stale):
                    self.assertNotIn(stale, text)

    def test_off_code_records_only_when_retained_state_needs_it(self):
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("changed = latest is not False", source)
        self.assertIn("ledger_repaired=repair", source)
        self.assertIn("record `off` only if the retained state needs it", source)
        calculator = normal(read("skills/optimax/references/calculator.md"))
        self.assertIn("records an off row only if the retained state needs one", calculator)


class EnvDefaultTurnsSessionOnDocTests(unittest.TestCase):
    def test_exhaustive_on_lists_include_the_environment_default(self):
        # activation.resolve treats OPTIMAX_DEFAULT=on as the env standing default
        # (source auto:env, below a project preference and above a user one); the
        # SessionStart hook then tells the model to run the explicit `on` flow and
        # never records an on event itself ("saved user consent, not an active session").
        # Every exhaustive "what turns a session on" list must name that path, and
        # must not keep a two-case list whose only cases are a typed `on` and a saved
        # `on --scope project|user` preference.
        expectations = {
            "README.md": (
                "environment default `optimax_default=on`",
                "by a standing default you set yourself with `on --scope`",
                "the hook does not itself record an `on` event",
            ),
            "site/content/help/session-controls.md": (
                "a session is on only in three cases",
                "`optimax_default=on`",
                "the hook does not itself record an `on` event",
            ),
            "site/content/docs/ledger-and-controller.md": (
                "or when a standing default the user set with `on --scope project|user` or `optimax_default=on`",
                "the hook does not itself record an `on` event",
            ),
            "site/content/docs/architecture.md": (
                "by a standing default the user set with `on --scope` or `optimax_default=on`",
                "the hook does not itself record an `on` event",
            ),
            "site/content/help/what-is-optimax.md": (
                "or an environment default `optimax_default=on` you set yourself",
                "the hook does not itself record an `on` event",
            ),
            "site/content/help/faq.md": (
                "or set `optimax_default=on` for this environment",
            ),
            "site/content/help/index.md": (
                "or set `optimax_default=on` for this environment",
            ),
            "site/content/help/install.md": (
                "or set `optimax_default=on` for this environment",
            ),
            "skills/optimax/SKILL.md": (
                "or (c) an environment default the user set with `optimax_default=on`",
                "the hook does not itself record an `on` event",
            ),
            "skills/optimax/references/policy.md": (
                "or (c) a standing default the user set with `optimax_default=on`",
                "the hook does not itself record an `on` event",
            ),
        }
        stale = {
            "README.md": (
                "enabled only by an explicit `on` or by a standing default you set yourself with `on --scope`.",
            ),
            "site/content/help/session-controls.md": (
                "a session is on only in two cases",
            ),
            "site/content/docs/ledger-and-controller.md": (
                "a session is on only after an explicit `on`, or when a standing default the user set with `on --scope project|user` applies at session start.",
            ),
            "site/content/docs/architecture.md": (
                "a session is enabled only by an explicit `on` or by a standing default the user set with `on --scope`.",
            ),
            "site/content/help/what-is-optimax.md": (
                "only an explicit `on`, or a standing default you set yourself, does.",
            ),
            "site/content/help/faq.md": (
                "it applies only after you run `on` in a session or set a standing default yourself.",
            ),
            "site/content/help/index.md": (
                "it applies only after you turn it on for a session, or after you set a standing default yourself.",
            ),
            "site/content/help/install.md": (
                "optimax applies only after you [turn it on](quick-start.md) or set a [standing default]",
            ),
            "skills/optimax/SKILL.md": (
                "a session is enabled only by (a) an explicit invocation or `on` in that session, or (b) a standing default the user explicitly set with `on --scope project|user`.",
            ),
            "skills/optimax/references/policy.md": (
                "a session is enabled only by (a) an explicit invocation or `on` in that session, or (b) a standing default the user explicitly set with `on --scope project|user`.",
            ),
        }
        for path, phrases in expectations.items():
            text = normal(read(path))
            for phrase in phrases:
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)
            for phrase in stale.get(path, ()):
                with self.subTest(path=path, phrase=phrase):
                    self.assertNotIn(phrase, text)

    def test_activation_code_anchors_env_default_and_hook_as_flow_only(self):
        source = read("skills/optimax/scripts/activation.py")
        self.assertIn('raw = str(env.get("OPTIMAX_DEFAULT", "")).strip().lower()', source)
        self.assertIn("default, source = env_default, _SOURCES[\"env\"]", source)
        self.assertIn("It is saved user consent, not an active session.", source)
        self.assertIn("if it is skipped the session stays off.", source)


class GuardSelfTestAfterOnDocTests(unittest.TestCase):
    def test_update_and_upgrade_sequences_turn_on_before_the_guard_self_test(self):
        # The guard self-test presupposes an enabled session: `on` on Codex is what prints the
        # required self-test step (performance.py, `if enabled and platform == "codex"`), and the
        # step text itself names "the enabled session" as the thing to check. The update/upgrade
        # sequences must therefore turn Optimax on (or confirm `session_state: on`) between trusting
        # the hooks and running the self-test, not send a fresh no-default session straight to it.
        expectations = {
            "site/content/help/install.md": (
                "turn optimax on (`$optimax on`) or confirm `session_state: on`",
                "then run the guard self-test",
            ),
            "INSTALL.md": (
                "turn optimax on (`$optimax on`) or confirm `session_state: on`",
                "then run the guard self-test.",
            ),
        }
        stale = {
            "site/content/help/install.md": (
                "hooks that 0.7.6 added, then run the guard self-test.",
                "added, then run the guard self-test. codex resets"
            ),
            "INSTALL.md": (
                "trusting each optimax hook (all four keys above), then run the guard self-test.",
            ),
        }
        trust_marker = {
            "site/content/help/install.md": "trust all four",
            "INSTALL.md": "trusting each optimax hook",
        }
        for path, phrases in expectations.items():
            text = normal(read(path))
            for phrase in phrases:
                with self.subTest(path=path, phrase=phrase):
                    self.assertIn(phrase, text)
            for phrase in stale[path]:
                with self.subTest(path=path, phrase=phrase):
                    self.assertNotIn(phrase, text)
            with self.subTest(path=path, order="trust < on < self-test"):
                self.assertLess(text.index(trust_marker[path]), text.index("turn optimax on"))
                self.assertLess(text.index("turn optimax on"), text.index("then run the guard self-test"))

    def test_activation_code_anchors_the_self_test_behind_on(self):
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn('if enabled and platform == "codex":', source)
        self.assertIn('result["required_next_step"] = "Right after `on`: " + _SELF_TEST_STEP', source)
        self.assertIn("the enabled session and project root", source)


class DamagedLedgerSiteRecoveryDocTests(unittest.TestCase):
    def test_site_ledger_page_states_the_64_mib_cap_and_conditional_repair(self):
        text = normal(read("site/content/docs/ledger-and-controller.md"))
        self.assertIn("damaged-ledger `off` and `doctor --repair` refuse files over 64 mib; larger files require manual inspection", text)
        self.assertIn("only if the report says repair is available", text)
        self.assertIn("if no valid rows can be kept, move the file aside or restore it from git history or a backup", text)
        self.assertNotIn("otherwise try `doctor --repair` and then `off`", text)
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("_DAMAGED_LEDGER_LIMIT = 64 << 20", source)
        self.assertIn("available = keep >= 1 and not head_valid and binding_error is None", source)

    def test_site_ledger_page_distinguishes_the_first_row_cases(self):
        text = normal(read("site/content/docs/ledger-and-controller.md"))
        calculator = normal(read("skills/optimax/references/calculator.md"))
        for phrase in (
            "if the first row parses but is damaged, there is no valid prefix to keep; `off` only appends as needed and reports `ledger_damaged: true` with `ledger_error`",
            "an unreadable first csv record is backed up before starting over from the intact header",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
                self.assertIn(phrase, calculator)
        self.assertNotIn("a damaged first row is only appended to", text)
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn('parsed["failure"] is not None', source)
        self.assertIn("ledger_damaged=not healthy", source)


class SiteKillSwitchInputCapDocTests(unittest.TestCase):
    def test_session_controls_kill_switch_row_states_over_cap_exception(self):
        row = next(line for line in read("site/content/help/session-controls.md").splitlines()
                   if line.startswith("| `OPTIMAX_AUTOACTIVATE=0` | Kill switch"))
        text = normal(row)
        for phrase in (
            "a payload over the 25 mib input cap is still denied or blocked",
            "`optimax_autoactivate=0` does not lift that refusal",
            "but `optimax_guard=0` does",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_limits_kill_switch_paragraph_states_over_cap_exception(self):
        paragraph = next(line for line in read("site/content/help/limits.md").splitlines()
                         if line.startswith("`OPTIMAX_AUTOACTIVATE=0` stops"))
        text = normal(paragraph)
        for phrase in (
            "a payload over the 25 mib input cap is still denied or blocked",
            "`optimax_autoactivate=0` does not lift that refusal",
            "but `optimax_guard=0` does",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_guard_code_anchors_over_cap_honours_only_guard_switch(self):
        source = read("skills/optimax/scripts/dispatch_guard.py")
        self.assertIn("_STDIN_LIMIT = 12 * _TEXT_LIMIT + 1024 * 1024", source)
        self.assertIn("over the guard's 25 MiB limit", source)
        overflow = source.split("def _overflow_output", 1)[1].split("def main", 1)[0]
        self.assertIn("_guard_off(env)", overflow)
        self.assertNotIn("_switched_off", overflow)


class Round5CalculatorDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_documents_legacy_session_ids(self):
        # F1c: `prepare`, the guard and `receipt.py` do not accept a legacy session id,
        # so `status` prints only the two assess templates for one (no prepare
        # template, `receipt_command` or `assess_instruction`); `assess` only labels
        # the session. The scoped paragraph keeps that exception next to the
        # ready-to-fill promise at calculator.md:64.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        text = normal(paragraph)
        for phrase in (
            "for a legacy session id `status` prints only `assess_template` and `assess_json_template`",
            "no prepare template, `receipt_command` or `assess_instruction`",
            "because `prepare`, the guard and `receipt.py` do not accept one",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_performance_code_anchors_withhold_prepare_and_receipt_templates_for_legacy_ids(self):
        # _templates returns only the two assess templates for a non-dispatch-compatible
        # id, so `status` and `on` (both via _status) withhold the prepare templates,
        # their one-line forms, receipt_command and assess_instruction for it.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("def _dispatch_compatible(session):", source)
        self.assertIn("if not _dispatch_compatible(session):\n            return dict(assess_template=command(\"assess\", assess_fields), assess_json_template=one_line(\"assess\", assess_fields))", source)
        self.assertIn("if not _dispatch_compatible(value):", source)

    def test_calculator_pending_paragraph_documents_null_when_no_valid_prefix_can_be_replayed(self):
        # F2c-doc: with no replayable prefix, a damaged-ledger `off` cannot know
        # which pending runs it ended, so `pending_runs_excluded_by_off` is `null`,
        # never `[]` (which would claim nothing was excluded). Scoped to the
        # pending paragraph that promises the key, so the clause stays beside it.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Pending and stale notices.**")
        )
        text = normal(paragraph)
        for phrase in (
            "`off` reports `pending_runs_excluded_by_off` for the runs it just ended",
            "`pending_runs_excluded_by_off` is `null`",
            "no valid prefix",
            "can be replayed",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        # Code anchor: the lenient-off builder defaults to null when there is no
        # replayable prefix (and on a _state failure), never silently to [].
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("unknown_excluded = no_replayable_prefix or cut_discards_session", source)
        self.assertIn("excluded = None if unknown_excluded else ([] if latest is False else None)", source)
        self.assertIn("no_replayable_prefix = found[\"keep_bytes\"] is None and bad is not None", source)
        self.assertIn("cut_discards_session = cut and _discards_session_rows(", source)
        self.assertIn("pending_runs_excluded_by_off=excluded", source)


class Round5ExecutorTemplateDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_states_the_executor_tier_models_rule(self):
        # F3 (r4ehi/F-P1-2): the Executor template is ready to fill because its tier offers only
        # the tiers its filled-in models and steps can prepare as printed; design-run or
        # older-policy models that cannot fill an ordinary tier must not be paired with one.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        text = normal(paragraph)
        for phrase in (
            "copy a template and fill the placeholders",
            "offers only the tiers its filled-in `models` and steps can prepare as printed under the current policy",
            "newest current-policy ordinary run",
            "latest run's models for exactly the tiers whose full ladder they cover",
            "when they cover none",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_performance_code_anchors_executor_template_in_the_shared_ladder_helper(self):
        # `status`/`on` build the Executor template through ladder.executor_template (shared with
        # the dispatch guard's example), so design or older-policy models are never offered for a
        # tier whose full current ladder they do not cover.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("executor_template(executor_runs, platform, POLICY_VERSION,", source)
        helper = read("skills/optimax/scripts/ladder.py")
        self.assertIn("def executor_template(runs, platform=None, policy_version=POLICY_VERSION, current_steps=None, track_views=None):", helper)


class Round6ExecutorTemplateDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_states_the_executor_template_steps_rule(self):
        # r5e0/F-C1a-1: the Executor template offers only the tiers its filled-in
        # `models` and steps can prepare as printed: the newest current-policy
        # ordinary run's models and steps with the tiers those steps reach, otherwise
        # the latest run's models for the tiers whose full ladder they cover.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        text = normal(paragraph)
        for phrase in (
            "the executor template offers only the tiers its filled-in `models` and steps can prepare as printed under the current policy",
            "the newest current-policy ordinary run's models and steps with the ordinary tiers those steps reach",
            "(a step at or above the tier's floor)",
            "otherwise the latest run's models for exactly the tiers whose full ladder they cover",
            "with placeholder steps; when they cover none, placeholder models with all four tiers",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertNotIn("offers only the tiers the filled-in `models` can resolve", text)

class Round6AdvisorTemplateDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_states_the_advisor_template_rule(self):
        # r5el/F-C1a-1: the Advisor template likewise offers only the advice levels
        # and complexities its filled-in steps reach, and prefills an older run's
        # models only when they cover the full Advisor ladder (calculator.md:64).
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        text = normal(paragraph)
        phrase = (
            "the advisor template likewise offers only the advice levels and complexities "
            "its filled-in steps reach, and prefills an older run's models only when they cover "
            "the full advisor ladder"
        )
        self.assertIn(phrase, text)


class Round6LegacyAssessTemplateDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_states_the_legacy_assess_templates(self):
        # r5e0/F-C3-3: for a legacy session id `status` prints only
        # `assess_template` and `assess_json_template` (no prepare template,
        # `receipt_command` or `assess_instruction`), because `prepare`, the
        # guard and `receipt.py` do not accept one (calculator.md:64).
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        text = normal(paragraph)
        phrase = (
            "for a legacy session id `status` prints only `assess_template` and "
            "`assess_json_template`: no prepare template, `receipt_command` or "
            "`assess_instruction`, because `prepare`, the guard and `receipt.py` do not accept one"
        )
        self.assertIn(phrase, text)
        self.assertNotIn("its template stays", text)
        self.assertNotIn("prints no `prepare_template` or `receipt_command`", text)

    def test_performance_code_anchors_legacy_assess_templates_certain(self):
        # The legacy branch keeps assess_template and its one-line form, and
        # nothing else: no prepare template in either form, no receipt_command
        # and no assess_instruction for a non-dispatch-compatible id.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("if not _dispatch_compatible(session):\n            return dict(assess_template=command(\"assess\", assess_fields), assess_json_template=one_line(\"assess\", assess_fields))", source)
        legacy = source.split("if not _dispatch_compatible(session):", 1)[1].split("platforms = [platform]", 1)[0]
        self.assertIn("assess_template=command(", legacy)
        self.assertNotIn("receipt_command", legacy)
        self.assertNotIn("assess_instruction", legacy)
        self.assertNotIn("prepare", legacy)


class Round6OffSessionAssessRefusalDocTests(unittest.TestCase):
    def test_calculator_receipts_paragraph_states_the_off_session_refusal(self):
        # r5exh/F-P1-2: while off or unset `status` prints no templates, so a refusal for a
        # missing non-receipt field names the missing fields and the stdin and `--json` forms
        # instead of pointing at `status` (calculator.md:65).
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Receipts and unverified runs.**")
        )
        text = normal(paragraph)
        phrase = (
            "while the session is off or unset, a refusal names the missing fields and the stdin and "
            "`--json` forms instead of `status`"
        )
        self.assertIn(phrase, text)

    def test_performance_code_anchors_the_assess_refusal_hint_to_the_session_state(self):
        # On: the hint names both templates `status` prints. Off/unset/damaged: the refusal
        # spells the stdin and `--json` forms itself instead of pointing at `status`.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("(see assess_template or assess_json_template in `status`)", source)
        self.assertIn("on stdin (`assess -`) or inline", source)
        self.assertIn("(`assess --json '<request>'`)", source)

class Round6LegacyReceiptCommandDocTests(unittest.TestCase):
    def test_calculator_receipts_paragraph_states_the_legacy_receipt_commands(self):
        # r5emd/F-C1a-1: when the run's session is a legacy id, which `receipt.py`
        # refuses, the refusal's Claude command takes `--agent-id` without
        # `--session-id` and the Codex command leaves `--parent-thread` for the
        # parent's thread id (calculator.md:65, before the off-session refusal
        # sentence).
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Receipts and unverified runs.**")
        )
        text = normal(paragraph)
        phrase = (
            "when that session is a legacy id, which `receipt.py` refuses, the claude command "
            "takes `--agent-id` without `--session-id` and the codex command leaves "
            "`--parent-thread` for the parent's thread id"
        )
        self.assertIn(phrase, text)
        self.assertLess(text.index(phrase),
                        text.index("while the session is off or unset, a refusal names"))

    def test_performance_code_anchors_the_legacy_receipt_commands(self):
        # `_receipt_commands` prints the parent-thread placeholder for a session
        # `receipt.py` refuses, and the assess refusal adds the
        # requested-only/`abandon` fallback for such a run.
        source = read("skills/optimax/scripts/performance.py")
        self.assertIn("<parent thread id>", source)
        self.assertIn("if no receipt can be found, report requested-only attribution and use `abandon`", source)


class Round6DamagedOffPendingDocTests(unittest.TestCase):
    def test_calculator_pending_paragraph_states_null_when_the_cut_discards_session_rows(self):
        # r5e0/F-C1a-2: on a damaged ledger `pending_runs_excluded_by_off` is
        # `null` not only where no valid prefix can be replayed, but also
        # where the rows `off` cuts away hold this session's rows; `[]` only
        # claims nothing was excluded when the retained rows say so.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Pending and stale notices.**")
        )
        text = normal(paragraph)
        phrase = (
            "on a damaged ledger where no valid prefix can be replayed, or where the rows `off` "
            "cuts away hold this session's rows, `pending_runs_excluded_by_off` is `null`"
        )
        self.assertIn(phrase, text)
        self.assertIn("`off` reports `pending_runs_excluded_by_off` for the runs it just ended", text)


class Round8TemplatesParagraphTrackRefusalDocTests(unittest.TestCase):
    def test_calculator_templates_paragraph_states_the_track_refusal_and_placeholder_fill_rules(self):
        # r7e0/F-C3-3 / ADV-R8 section 5: the Templates paragraph is pinned
        # whole, as separate sentences. It cannot keep the detached fragment
        # ". and never a tier ..." (that suffix alone passed the old endswith
        # pin). It states that neither template offers a tier or advice level
        # its own track would refuse, and the placeholder-step fill rule:
        # list every rung the host supports, because a list without the
        # track's current rung or a higher one is refused and the refusal
        # names that rung.
        paragraph = next(
            line for line in read("skills/optimax/references/calculator.md").splitlines()
            if line.startswith("- **Templates and pending runs.**")
        )
        sentences = re.split(r"(?<=\.)\s+", normal(paragraph))
        expected = (
            "`prepare` also returns `pending_runs`.",
            "neither template offers a tier or advice level whose own track would refuse the printed request "
            "(its current rung outside the printed steps, or a model id it already left).",
            "where the steps are a placeholder, list every rung the host supports: `prepare` never moves a track down, "
            "so a list without the track's current rung or a higher one is refused, and the refusal names that rung.",
        )
        wanted = sentences[-3:] if len(sentences) >= 3 else sentences
        self.assertEqual(wanted, list(expected),
                         "templates paragraph must end with these three sentences; it ends with %r" % (sentences[-3:],))
