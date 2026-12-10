"""Doc contracts for Optimax controller commands and dispatch-guard text.

These tests read documents only. They show what the docs say, not that a host follows it.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from _docs import full_text, owner

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/optimax/SKILL.md"
REFERENCES = sorted((ROOT / "skills/optimax/references").rglob("*.md"))  # indexes and their topic files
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
    "optimax@alo-labs-codex:hooks/hooks.json:subagent_start:0:0",
    "optimax@alo-labs-codex:hooks/hooks.json:post_tool_use:0:0",
)


def normal(text):
    return re.sub(r"\s+", " ", text).lower()


def read(path):
    return full_text(path)  # a split document reads as its core plus its topic files


GUARD_SCRIPT = "skills/optimax/scripts/dispatch_guard.py"
HOOK_SCRIPT = "skills/optimax/scripts/activation.py"


def code_seconds(relative, name):
    """A timing constant as the docs must quote it, read from the shipped script (never hard-coded here)."""
    match = re.search(rf"^{name} = ([\d.]+)", read(relative), re.M)
    if match is None:
        raise AssertionError(f"{relative} no longer defines {name}")
    return f"{float(match.group(1)):.1f}"


class DocTestCase(unittest.TestCase):
    def assertDocHas(self, text, needle, label):
        # A short message: the default assertIn message would print the whole document.
        self.assertTrue(needle in text, f"{label} lacks {needle!r}")

    def assertDocLacks(self, text, needle, label):
        self.assertTrue(needle not in text, f"{label} still has {needle!r}")

    def assertDocHasAll(self, text, needles, label):
        missing = [needle for needle in needles if needle not in text]
        self.assertEqual(missing, [], f"{label} lacks: {missing}")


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
        section = release_section("0.7.6")
        text = normal(section)
        self.assertDocHasAll(text, ("`pi-preflight`", "`gateway-attested-request`", "`verified: false`",
                                    "issue #49", "`effort_not_sendable`", "`auth.json`"), "the 0.7.6 CHANGELOG section")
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
    def test_skill_states_the_followup_rule(self):
        text = normal(read("skills/optimax/SKILL.md"))
        for contract in ("a finished helper whose run is assessed gets no follow-up work",
                         "`sendmessage`", "`followup_task`", "`send_message`",
                         "new adaptive work, including fixes, is a new prepared dispatch",
                         "the guard denies it"):
            self.assertDocHas(text, contract, "SKILL.md")
        # The 0.7.5 text said the guard does not check SendMessage; 0.7.6 does.
        self.assertDocLacks(text, "the guard does not check `sendmessage`", "SKILL.md")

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
        self.assertDocHas(normal(read("skills/optimax/references/platforms.md")), "encrypt", "platforms.md")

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

    def test_help_pages_use_the_current_version_for_prerelease_and_upgrade_advice(self):
        version = manifest_version()
        for page, claim in (
            ("faq.md", r"version (\d+\.\d+\.\d+) is a prerelease"),
            ("troubleshooting.md", r"ideally (\d+\.\d+\.\d+)"),
        ):
            with self.subTest(page=page):
                self.assertEqual(re.findall(claim, normal(read(f"site/content/help/{page}"))), [version])

    def test_every_codex_hook_in_hooks_json_has_a_documented_trust_key(self):
        events = json.loads(read("hooks/hooks.json"))["hooks"]
        self.assertEqual(sorted(hook_key(event) for event in events), sorted(CODEX_KEYS),
                         "hooks.json changed: update CODEX_KEYS and the install and troubleshooting docs")


def release_section(version=None):
    """One `## x.y.z` section of CHANGELOG.md: the newest one, or the one for `version`."""
    text = read("CHANGELOG.md")
    head = text.index("\n## ") + 1 if version is None else text.index("\n## %s\n" % version) + 1
    end = text.find("\n## ", head)
    return text[head:end if end != -1 else len(text)]


class ChangelogDocTests(DocTestCase):
    """The newest section is the release the manifests name. The 0.7.6 tests pin the 0.7.6 section by its version, so
    they keep their full strength after a later release is cut."""

    def section(self, version=None):
        return release_section(version)

    def test_newest_section_is_the_manifest_version(self):
        self.assertTrue(self.section().startswith("## " + manifest_version()))

    def test_the_newest_section_is_0_7_7_and_the_draft_is_gone(self):
        self.assertTrue(self.section().startswith("## 0.7.7\n"))
        self.assertFalse((ROOT / "docs/next/0.7.7-changelog-draft.md").exists(),
                         "the 0.7.7 draft is merged into CHANGELOG.md at the cut")

    def test_the_0_7_7_section_names_every_user_visible_change(self):
        text = normal(self.section("0.7.7"))
        self.assertDocHasAll(text, (
            # role agents and the guard
            "`optimax:optimax-*` role agents", "release archive", "`maxturns`", "haiku variants",
            "a role agent must match the run's role", "or prepare a new run only if the role or tier is wrong",
            "`unscored (research)`", "`unscored (native)`", "optimax:optimax-reviewer-haiku",
            "omits model and effort, so it would inherit the parent's settings", "the advisor is exempt",
            "skill, webfetch, websearch and agent", "|^bash$`", "subagent_type",
            # hooks
            "six hooks", "`subagentstart`", "optimax: loading helper context", "subagent_start:0:0", "post_tool_use:0:0",
            "settings-check line", "claude code only", "context-size line", "`optimax_context_nudge`",
            "`python3 -i -c`", "invalid (inf)",
            # controller
            "multiple of 50", "`wave_ok`", "turn-budget line", "`brief_budget_line`", "capped at 200",
            "computed at assess", "80%", "handed off", "`.git/optimax/usage.local.jsonl`", "`.optimax/`",
            "`status` usage section", "`not_recorded`", "`over_budget`", "`usage`", "`assess_template`",
            "`status` adds `settings`", "user settings only", "first `.bak`", "`usage_cost.py`",
            # TL1 follow-ups
            "project auto-install consent is refused", "reports why", "cannot be git-ignored",
            "an identical re-assess can add a missed usage observation",
            "over-budget runs at their measured values", "pi runs' measured tokens",
            "no longer needs the tool's mcp launcher", "keeps every tool routed",
            "native dispatch adds `brief_budget_line` to the task brief when `prepare` supplied it and the brief "
            "does not already contain that exact line.",
            # TL4 follow-ups
            "native dispatch keeps the skill-only fallback even when the scripts are symlinked to a checkout",
            "paste the `brief_budget_line` from `prepare` into each prepared brief",
            "for report-only work, the orchestrator chooses and states an explicit `turn budget: n turns` "
            "and requests a handoff at about 80%",
            # context stack
            "`wire --surface cli`", "`--remove-mcp`", "`ensure`", "`recall`", "`on --auto-install`",
            "per-host back-off", "24-hour per-tool failure back-off", "a new pin table resets", "256 kib",
            "registry, mirror and ca variables", "`xdg_config_home`", "~/.optimax/stack/bin",
            "`node_modules/.bin`", "stale", "`stack.py repair`", "inside the project or the working directory",
            "`ensure --tools \"\"` is a usage error", "a relative `optimax_stack_home`",
            "the role agents' tools now include the stack's mcp servers", "no line is printed on windows",
            # review ladder
            "two full-scope clean passes", "blast radius", "60k", "120k",
        ), "the 0.7.7 CHANGELOG section")
        self.assertDocLacks(text, "about 50 ms", "the 0.7.7 CHANGELOG section")
        self.assertDocLacks(text, "manifests still say 0.7.6", "the 0.7.7 CHANGELOG section")

    def test_the_0_7_7_upgrade_steps_name_the_trust_keys_the_consent_and_the_role_rule(self):
        text = normal(self.section("0.7.7"))
        self.assertDocHasAll(text, (
            "upgrading from 0.7.6", "claude plugin update optimax@alo-labs", "codex plugin add optimax@alo-labs-codex",
            "hooks need review", "all six optimax hooks", "optimax guard active (0.7.7)",
            "auto-install consent must be given again", "pins hash changed", "a 0.7.6 reader rejects",
            "stack.py knowledge", "retire --tools graphify", "impact-brief", "$impact-brief",
            "a role agent must match the run's role",
        ), "the 0.7.7 upgrade steps")
        steps = text.split("upgrading from 0.7.6", 1)[1].split("changes.", 1)[0]
        for key in CODEX_KEYS:
            self.assertDocHas(steps, key, "the 0.7.7 upgrade steps")

    def test_the_0_7_7_section_keeps_the_release_structure(self):
        section = self.section("0.7.7")
        self.assertNotIn("\u2014", section, "the 0.7.7 CHANGELOG section must not use em-dashes")
        text = normal(section)
        for label in ("why.", "upgrading from 0.7.6 (steps, in order):", "changes.", "behaviour changes.",
                      "known limits."):
            self.assertDocHas(text, label, "the 0.7.7 CHANGELOG section")
        limits = text.split("known limits.", 1)[1]
        self.assertDocHasAll(limits, ("not yet verified in a live session", "bare name", "self-implementation"),
                             "the 0.7.7 Known limits list")

    def test_the_0_7_6_section_names_every_user_visible_change(self):
        text = normal(self.section("0.7.6"))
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
        ), "the 0.7.6 CHANGELOG section")

    def test_the_0_7_6_section_states_each_batch_three_change(self):
        # 0.7.6 batch 3: each user-visible change from packages S1 to S9 is a plain sentence in the section.
        text = normal(self.section("0.7.6"))
        self.assertDocHasAll(text, (
            # S1: guard, controller and receipt
            "windows device name", "whose run was abandoned", "from the list above",
            "assess the run with `verified` false", "a reader thread does the blocking read",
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
        ), "the 0.7.6 CHANGELOG section")

    def test_the_0_7_6_section_states_the_controller_error_removal(self):
        self.assertDocHas(normal(self.section("0.7.6")), "`controller-error` is no longer an escape",
                          "the 0.7.6 CHANGELOG section")

    def test_the_0_7_6_section_has_a_known_limits_list_with_every_required_limit(self):
        text = normal(self.section("0.7.6"))
        self.assertDocHas(text, "known limits.", "the 0.7.6 CHANGELOG section")
        limits = text.split("known limits.", 1)[1]
        self.assertDocHasAll(limits, (
            "self-implementation", "no model", "256 ledgers", f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds",
            "new session", "stop:0:0", "daemon",
            "optimax_user",
        ), "the Known limits list")

    def test_the_0_7_6_section_has_upgrade_steps(self):
        text = normal(self.section("0.7.6"))
        self.assertDocHasAll(text, ("upgrading from 0.7.5", "claude plugin update optimax@alo-labs",
                                    "codex plugin add optimax@alo-labs-codex", "hooks need review"),
                             "the 0.7.6 CHANGELOG section")

    def test_the_0_7_6_section_states_the_batch_four_changes_plainly(self):
        # T5 batch 4: each change is a plain sentence, the review-check switch rule is stated, and no em-dash appears.
        section = self.section("0.7.6")
        self.assertNotIn("—", section, "the 0.7.6 CHANGELOG section must not use em-dashes")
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
        ), "the 0.7.6 CHANGELOG section")
        self.assertDocLacks(text, "`ox_<12hex>_<label>`", "the 0.7.6 CHANGELOG section")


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
        self.assertDocHasAll(self.text, ("ox_guard_selftest", "optimax guard active", "start a new codex session"),
                             "SKILL.md")

    def test_helpers_can_start_helpers(self):
        self.assertDocHas(self.text, "helpers can start helpers on both hosts", "SKILL.md")
        self.assertDocHas(self.text, "reserve their runs", "SKILL.md")

    def test_controller_requests_go_on_stdin(self):
        self.assertDocHasAll(self.text, (
            "prepare - <<'eof'", "--json", "no /tmp files", "`p=`", "prepare_template", "assess_template",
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
        self.assertDocHasAll(self.text, (
            "advisor stall", "3 minutes", "6 minutes at xhigh", "interrupt", "abandon",
            "one replacement at the next lower effort", "never two advisors for one consultation",
            "proceed and disclose", "do not ask the user",
        ), "SKILL.md")
        self.assertDocHas(self.text, "a low task with no plan needs no advisor", "SKILL.md")
        # 0.7.6 MAC-C1 CL-018: the lowest Advisor rung has no lower effort, so the replacement stays on that rung.
        self.assertDocHasAll(self.text, ("at the lowest rung of the advisor ladder", "same rung"), "SKILL.md")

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
        documented = ("abandon", "doctor", "--exact-root", "--allow-second-user", "--repair", "--json", "--reason")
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

    def test_claude_role_agent_deny_is_documented(self):
        # 0.7.7 W1: a prepared Claude helper runs on an Optimax role agent with the launch row's model and effort.
        self.assertDocHasAll(normal(read("skills/optimax/SKILL.md")), (
            "`subagent_type`", "optimax:optimax-executor-haiku", "optimax:optimax-advisor",
            "pass `model` and `effort` from the `prepare` output", "every brief states a turn budget",
        ), "SKILL.md")
        for name in ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
                     "site/content/help/limits.md", "site/content/help/troubleshooting.md"):
            self.assertDocHasAll(normal(read(name)), (
                "but this agent call uses", "use subagent_type: optimax:optimax-executor with model: <family>",
                "but this agent call to optimax:optimax-executor omits model and effort",
                "compacts at 150k and haiku costs 5x above 100k", "is the haiku variant",
            ), name)
        self.assertDocHas(normal(read("skills/optimax/SKILL.md")), "for other agent types an absent field allows",
                          "SKILL.md")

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
        for version in (None, "0.7.6"):
            for claim in self.NO_CHECK_CLAIMS:
                self.assertDocLacks(normal(release_section(version)), claim, "CHANGELOG section %s" % version)
        section = normal(release_section("0.7.6"))
        self.assertDocHasAll(section, ("is already assessed (score", "found no user id",
                                       "prepared for claude, not codex", "but this agent call asks for",
                                       "sys.dont_write_bytecode"), "the 0.7.6 CHANGELOG section")


TESTING_PAGE = "site/content/docs/testing-and-verification.md"
# One row per test file (the tests that passed in that file's run), and one dated total that the rows sum to.
TESTING_ROW = re.compile(r"^\| `(test_\w+\.py)` \| (\d+) \|", re.MULTILINE)
TESTING_TOTAL = re.compile(r"On (\d{1,2} [A-Z][a-z]+ \d{4}),[^\n]*? ran ([\d,]+) tests with none failing")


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

    def test_the_page_names_the_source_tree_it_was_counted_against_and_no_removed_coverage(self):
        # 0.7.7 P6-8: the label names 0.7.7, and the CLI surface row no longer claims graph staleness (removed in P5b-5).
        text = read(TESTING_PAGE)
        self.assertDocHas(text, "against the 0.7.7 source tree", TESTING_PAGE)
        self.assertDocLacks(text, "against the 0.7.6 source tree", TESTING_PAGE)
        row = next(line for line in text.splitlines() if line.startswith("| `test_stack_cli_surface.py`"))
        self.assertDocLacks(row, "staleness", "the test_stack_cli_surface.py row")

    def test_the_rows_sum_to_the_dated_total(self):
        text = read(TESTING_PAGE)
        total = TESTING_TOTAL.search(text)
        self.assertTrue(total, "the page must state 'On <date>, ... ran N tests with none failing'")
        rows = sum(int(count) for _, count in TESTING_ROW.findall(text))
        self.assertEqual(rows, int(total.group(2).replace(",", "")))

    def test_each_row_is_the_count_unittest_collects_for_its_file(self):
        # P5-C2R1-01: the page cannot drift from the suite; the counts come from unittest.TestLoader, skips included.
        counts, errors = collected_counts()
        self.assertEqual(errors, [], "a test module does not import")
        rows = {name: int(count) for name, count in TESTING_ROW.findall(read(TESTING_PAGE))}
        differing = {name: (rows.get(name), counts[name]) for name in counts if rows.get(name) != counts[name]}
        self.assertEqual(differing, {}, "rows that differ from unittest.TestLoader (page, collected)")

    def test_the_dated_total_is_the_count_unittest_collects_for_the_suite(self):
        counts, _ = collected_counts()
        total = TESTING_TOTAL.search(read(TESTING_PAGE))
        self.assertTrue(total, "the page must state the dated total")
        self.assertEqual(int(total.group(2).replace(",", "")), sum(counts.values()))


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

    def test_the_changelog_names_the_feature_and_its_known_limits(self):
        text = normal(release_section("0.7.6"))
        self.assertDocHasAll(text, ("automatic user id", "identity.json", "--pin-user", "activation.py user",
                                    "identity.py", "glab", "not verified"), "the 0.7.6 CHANGELOG section")

    def test_the_readme_install_section_says_there_is_no_id_to_set(self):
        text = normal(read("README.md"))
        self.assertDocHasAll(text, ("there is no user id to set", "--pin-user"), "README.md")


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
        self.assertDocHas(self.owned_text("skills/optimax/references/calculator.md"), "six hooks",
                          "calculator.md")

    def test_no_doc_says_the_hook_only_checks_the_model_perf_folder_exists(self):
        stale = ("existence check only", "never scans `model-perf/`", "only checks that the folder exists",
                 "checked for existence only", "checks whether the `model-perf/` folder exists and reads")
        for path in OWNED_DOCS:
            text = normal(path.read_text(encoding="utf-8"))
            for phrase in stale:
                with self.subTest(doc=str(path.relative_to(ROOT)), phrase=phrase):
                    self.assertDocLacks(text, phrase, str(path.relative_to(ROOT)))

    def test_every_hook_description_of_model_perf_names_the_file_name_listing(self):
        for name in ("skills/optimax/SKILL.md", "INSTALL.md", "skills/optimax/references/policy.md",
                     "site/content/docs/ledger-and-controller.md", "site/content/help/session-controls.md",
                     "site/content/help/your-data.md"):
            with self.subTest(doc=name):
                self.assertDocHasAll(self.owned_text(name), ("file name", "never opens"), name)

    def test_the_homepage_steps_trust_all_six_hooks_and_name_the_guard_exception(self):
        text = normal(read("site/src/index.html"))
        self.assertDocLacks(text, "after trusting the hook with /hooks", "index.html")
        self.assertDocHasAll(text, ("trust the six optimax hooks", "start a new session",
                                    "except that a trusted dispatch guard"), "index.html")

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


class StackSurfaceDocTests(DocTestCase):
    """0.7.7 W2/W3: SKILL.md tells the cli routing line, auto-install and the Bash review rule, with the real flags and keys."""

    def test_skill_documents_the_cli_surface_auto_install_and_bash_review_rule(self):
        text = re.sub(r"\s+", " ", read("skills/optimax/SKILL.md"))
        self.assertDocHasAll(text, ("`surface: cli`", "`Optimax context CLIs:`", "`on --auto-install`", "`--no-auto-install`",
                                    "`stack_auto_install`", "`OPTIMAX_STACK_AUTO_INSTALL=1`", "never `.optimax/team.json`",
                                    "stack_ensure.py ensure --background", "The hook itself never starts anything",
                                    "a `Bash` command that runs the agentmemory CLI", "`-m map` or `-m signatures`",
                                    "`lean-ctx read <file> -m full`"), "SKILL.md")

    def test_the_documented_flags_exist_in_the_controller(self):
        # P6-9: the documented `on` command parses, so its help lists both flags (not just a substring in the source).
        result = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "skills/optimax/scripts/performance.py"),
                                 "--root", str(ROOT), "--session", "doc-test", "on", "--help"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-300:])
        for option in ("--auto-install", "--no-auto-install"):
            self.assertDocHas(result.stdout, option, "performance.py on --help")

    def test_the_matcher_docs_say_bash_is_in_the_guard(self):
        for name in ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md"):
            text = re.sub(r"\s+", " ", read(name))
            self.assertDocHasAll(text, ("|^Bash$`", "since 0.7.7", "every other `Bash` command is allowed"), name)


class CountDocTests(DocTestCase):
    """0.7.6 P5-10/P5-11: no page but the testing page states a suite count, and the testing page says five hooks
    (0.7.7 added the SubagentStart hook)."""

    COUNT = re.compile(r"\b\d{1,3}(?:,\d{3})+ tests\b|\b\d{3,} tests\b")

    def test_no_page_outside_the_testing_page_states_a_suite_count(self):
        for name in ("README.md", "INSTALL.md", "site/content/docs/contributing.md", "site/content/docs/releasing.md",
                     "site/content/docs/website.md", "skills/optimax/SKILL.md"):
            self.assertIsNone(self.COUNT.search(read(name)), f"{name} states a suite count; point to the testing page")

    def test_the_testing_page_describes_six_hooks(self):
        text = normal(read(TESTING_PAGE))
        self.assertDocLacks(text, "both hooks", TESTING_PAGE)
        self.assertDocLacks(text, "three hooks", TESTING_PAGE)
        self.assertDocLacks(text, "four hooks", TESTING_PAGE)
        self.assertDocHas(text, "six hooks", TESTING_PAGE)


class HookCountDocTests(DocTestCase):
    """0.7.6 batch 3, 0.7.7: Optimax ships five hooks (SessionStart, SubagentStart, PreToolUse, UserPromptSubmit and
    Stop). Every doc that counts them says five, names the five Codex trust keys, and says what the review prompt check
    does."""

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

    # "four hooks", "five read-only hooks", "all five Optimax hooks", "four trust keys"; not "all four hosts" or "ladders".
    # 0.7.7 ships six hooks (the PostToolUse review-result capture), so a count of four or five is stale.
    FOUR_HOOKS = re.compile(r"\b(?:four|five)\s+(?:(?:read-only|optimax|codex|plugin|new|all|the|of)\s+)*"
                            r"(?:hooks?|trust keys)\b"
                            r"|\ball (?:four|five)\b(?=\s*(?:optimax|codex|plugin|hooks?|trust|keys|,))", re.IGNORECASE)

    def test_no_current_doc_says_four_hooks(self):
        paths = [*OWNED_DOCS, *sorted((ROOT / "skills").rglob("*.md")), *sorted((ROOT / "site/src").glob("*.html")),
                 ROOT / "docs/architecture.md"]
        offenders = []
        for path in dict.fromkeys(paths):
            if not path.exists():
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if self.FOUR_HOOKS.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:120]}")
        self.assertEqual(offenders, [], "docs still count four hooks:\n" + "\n".join(offenders))

    def test_the_newest_section_upgrade_step_two_lists_all_five_codex_trust_keys(self):
        step = ChangelogDocTests().section().split("\n2. ", 1)[1].split("\n3. ", 1)[0]
        for key in CODEX_KEYS:
            self.assertDocHas(step, key, "the 0.7.7 upgrade step 2")

    def test_the_0_7_6_upgrade_step_two_lists_its_four_codex_trust_keys(self):
        step = release_section("0.7.6").split("\n2. ", 1)[1].split("\n3. ", 1)[0]
        for key in CODEX_KEYS[:4]:
            self.assertDocHas(step, key, "the 0.7.6 upgrade step 2")

    def test_the_docs_that_describe_the_hooks_describe_the_subagent_start_hook(self):
        for name in ("README.md", "INSTALL.md", "skills/optimax/references/platforms.md",
                     "site/content/docs/hosts-and-native-modes.md", "site/content/docs/architecture.md",
                     "site/content/help/limits.md"):
            text = normal(read(name))
            self.assertDocHas(text, "subagentstart", name)
            self.assertDocHas(text, "six", name)
        platforms = normal(read("skills/optimax/references/platforms.md"))
        self.assertDocHasAll(platforms, ("optimax: loading helper context", "writes nothing", "cli_routing"),
                             "platforms.md")
        self.assertDocHas(normal(read("skills/optimax/SKILL.md")), "subagentstart", "SKILL.md")

    def test_the_readme_and_the_hosts_page_list_all_five_codex_trust_keys(self):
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

    def test_the_0_7_6_section_gives_the_guard_and_hook_limits_as_the_code_has_them(self):
        section = normal(release_section("0.7.6"))
        guard_stdin = f"{code_seconds(GUARD_SCRIPT, '_STDIN_DEADLINE')} second"
        hook_stdin = f"{code_seconds(HOOK_SCRIPT, '_STDIN_DEADLINE')} second"
        scan = f"{code_seconds(GUARD_SCRIPT, '_SCAN_SECONDS')} seconds"
        self.assertDocHasAll(section, (guard_stdin, hook_stdin, scan, f"256 ledgers or {scan}"),
                             "the 0.7.6 CHANGELOG section")
        for version in (None, "0.7.6"):
            section = normal(release_section(version))
            self.assertDocLacks(section, "2.5 seconds", "CHANGELOG section %s" % version)
            self.assertDocLacks(section, "same 3.5 second limit as the guard", "CHANGELOG section %s" % version)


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
    """0.7.6 MAC-C1 CL-015: when no receipt can be found, the run is still assessed, with verified false. The
    controller's assess_instruction says so, and no page may say the run is left unassessed."""

    PAGES = ("skills/optimax/SKILL.md", "skills/optimax/references/platforms.md", "skills/optimax/references/calculator.md",
             "README.md", "site/content/docs/hosts-and-native-modes.md")

    def test_no_page_leaves_a_run_without_a_receipt_unassessed(self):
        for name in self.PAGES:
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocLacks(text, "requested-only attribution and do not assess", name)
                self.assertDocLacks(text, "requested only and is not assessed", name)
                self.assertDocHas(text, "`verified` false", name)

    def test_the_controller_instruction_says_the_same_as_the_pages(self):
        script = read("skills/optimax/scripts/performance.py")
        self.assertDocHas(script, "still assess, with verified false", "performance.py assess_instruction")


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
            "`ledger_backup`", "`<ledger>.corrupt-<time>`", "git restore -- <ledger>",
            "cuts the file before the first row that does not validate", "`doctor --repair` itself refuses",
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
            "cannot tell a finished helper from a running one", "no marker escape", "last resort",
            "wait for it to finish, then get its receipt and assess",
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
            "`ledger_backup`", "git restore", "`session_disabled_or_changed`", "`unverified_runs`",
            "one command per call", "`shell_environment_policy.set`", "cannot tell a finished helper from a running one",
            "`linked_worktree_note`", "a prefix of the primary checkout's ledger",
        ),
        "site/content/help/session-controls.md": (
            "`ledger_backup`", "git restore", "never waive activation",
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

    def test_follow_up_text_matches_the_guard_which_offers_off_as_a_last_resort(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocLacks(text, "there is no escape", "calculator.md")
        script = read("skills/optimax/scripts/dispatch_guard.py")
        self.assertDocHas(script, "stop the guard for this session", "dispatch_guard.py")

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

    def test_the_0_7_6_changelog_section_does_not_say_off_always_works(self):
        # 0.7.6 CL-016: off cuts a torn tail first and refuses a mangled header, so "always" overclaims.
        text = normal(release_section("0.7.6"))
        self.assertDocLacks(text, "`off` always works", "the 0.7.6 CHANGELOG section")
        self.assertDocLacks(normal(release_section()), "`off` always works", "the newest CHANGELOG section")
        self.assertDocHas(text, "header is intact", "the 0.7.6 CHANGELOG section")

    def test_the_readme_states_the_review_stack_line_and_the_review_session_checks(self):
        self.assertDocHasAll(normal(read("README.md")), (
            "optimax-stack: leanctx=exact", "a separate reviewer session", "agentmemory calls",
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

    def test_the_0_7_6_changelog_section_covers_the_repairs_and_the_live_test_follow_ups(self):
        text = normal(release_section("0.7.6"))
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
        ), "the 0.7.6 CHANGELOG section")
        self.assertDocLacks(text, "no behavior change in the context stack", "the 0.7.6 CHANGELOG section")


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
            # The newest section and the 0.7.6 section, where these Codex facts were first stated.
            text = release_section() + "\n" + release_section("0.7.6")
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

    @staticmethod
    def changelog_text_to_check(changelog):
        """The newest CHANGELOG section when its version is 0.7.7 or later; older sections are exempt (empty text)."""
        head = changelog.index("\n## ") + 1
        end = changelog.find("\n## ", head)
        section = changelog[head:end if end != -1 else len(changelog)]
        if re.match(r"## \[?unreleased\b", section, re.IGNORECASE):
            return section  # an unreleased head describes the code as it is now
        version = re.match(r"## \[?v?(\d+)\.(\d+)\.(\d+)", section)
        if version is None or tuple(int(part) for part in version.groups()) < (0, 7, 7):
            return ""
        return section

    def test_the_newest_changelog_section_is_checked_from_0_7_7_on(self):
        old = "# Changelog\n\n## 0.7.6\n\n`^(Agent|Task|SendMessage)$|old`\n\n## 0.7.5\n"
        new = "# Changelog\n\n## 0.7.7\n\n`^(Agent|Task|SendMessage)$|new`\n\n## 0.7.6\n\n`^(Agent|Task|SendMessage)$|old`\n"
        self.assertEqual(self.changelog_text_to_check(old), "")
        checked = self.QUOTED.findall(self.changelog_text_to_check(new))
        self.assertEqual(checked, ["^(Agent|Task|SendMessage)$|new"])
        self.assertEqual(self.changelog_text_to_check(new.replace("## 0.7.7", "## 0.8.0")).count("|old"), 0)
        unreleased = new.replace("## 0.7.7", "## [Unreleased]")
        self.assertEqual(self.QUOTED.findall(self.changelog_text_to_check(unreleased)), ["^(Agent|Task|SendMessage)$|new"])

    def test_every_quoted_pretooluse_matcher_is_the_shipped_one(self):
        shipped = self.shipped_matcher()
        found, mismatches = set(), []
        for path in self.scanned_files():
            label = str(path.relative_to(ROOT))
            text = path.read_text(encoding="utf-8")
            if label == "CHANGELOG.md":
                text = self.changelog_text_to_check(text)  # older sections keep the matcher of the release they shipped in
            for quoted in self.QUOTED.findall(text):
                found.add(owner(label))  # a topic file counts for the index it was split from
                if quoted != shipped:
                    mismatches.append(f"{label}: {quoted}")
        self.assertTrue({"CHANGELOG.md", "skills/optimax/references/calculator.md",
                         "skills/optimax/references/platforms.md",
                         "site/content/docs/hosts-and-native-modes.md"} <= found,
                        "the scan no longer finds the known quotes")
        self.assertEqual(mismatches, [], f"matcher quotes differ from hooks/hooks.json: {shipped}")


class PublishedPlanDocTests(DocTestCase):
    """Published pages and all next-plan docs carry no prices, even with the unit stated separately."""

    @staticmethod
    def published_plan_docs():
        return re.findall(r"file: '(docs/next/[\w.-]+\.md)'", read("site/scripts/content.mjs"))

    def test_the_site_publishes_the_two_plan_documents(self):
        self.assertTrue({"docs/next/product-vision.md", "docs/next/architecture-and-design.md"}
                        <= set(self.published_plan_docs()), "content.mjs no longer lists the plan documents")

    # "$9", "$ 9", "9 dollars", "9,364 USD", "USD 9", "€9", "9 €", "9 euros". F3-1: worded amounts count too.
    AMOUNT = re.compile(r"[$€£]\s?\d|\d\s?[€£]|\b\d[\d,.]*\s*(?:dollars?|usd|euros?|eur|cents?)\b|"
                        r"\b(?:usd|eur)\s?\d", re.IGNORECASE)

    PRICE_HEADING = re.compile(r"\bprices?\b|\bper[- ]million[- ]tokens\b", re.IGNORECASE)
    HEADING = re.compile(r"^#{1,6}\s+")
    TABLE_DELIMITER = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?")
    NUMBER_CELL = re.compile(r"[+-]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)")

    @classmethod
    def currency_amounts(cls, text):
        price_section = price_caption = price_table = False
        lines = text.splitlines()
        for number, raw in enumerate(lines, 1):
            line = raw.strip()
            amount = cls.AMOUNT.search(line)
            if amount:
                yield number, amount.group(0)
            if cls.HEADING.match(line):
                price_section = bool(cls.PRICE_HEADING.search(line))
                price_caption = price_table = False
            elif "|" in line:
                if number < len(lines) and cls.TABLE_DELIMITER.fullmatch(lines[number].strip()):
                    price_table = price_section or price_caption
                    price_caption = False
                if price_table:
                    for cell in line.split("|"):
                        cell = cell.strip(" `*_")
                        if cls.NUMBER_CELL.fullmatch(cell):
                            yield number, cell
            else:
                price_table = False
                if line:
                    price_caption = bool(cls.PRICE_HEADING.search(line))

    def test_the_amount_pattern_catches_worded_amounts(self):
        for line in ("cost $9", "about $ 12", "9,364 dollars", "9 USD", "USD 9", "€9", "9 €", "12 euros", "1 dollar"):
            self.assertRegex(line, self.AMOUNT)
        for line in ("v0.7.7 ships", "a $HOME path", "100k tokens", "5x input", "dollar-free"):
            self.assertNotRegex(line, self.AMOUNT)

    def test_numeric_table_cells_count_only_under_a_price_heading(self):
        table = "Model | Input\n--- | ---:\nModel 2.0 | `0.20`\n"
        for heading in ("### Price\n\nRates by model.\n", "**List price:**", "Per million tokens:"):
            with self.subTest(heading=heading):
                self.assertEqual(list(self.currency_amounts(f"{heading}\n\n{table}")),
                                 [(heading.count("\n") + 5, "0.20")])
        self.assertEqual(list(self.currency_amounts(f"### Price\n\n### Token counts\n\n{table}")), [])

    def test_published_pages_hold_no_currency_amounts(self):
        paths = sorted((ROOT / "docs/next").glob("*.md")) + sorted((ROOT / "site/content").rglob("*.md"))
        offenders = []
        for path in paths:
            for number, amount in self.currency_amounts(read(path)):
                offenders.append(f"{path.relative_to(ROOT)}:{number}: {amount}")
        self.assertFalse(offenders, "prices in the site or next-plan docs:\n" + "\n".join(offenders))


class YourDataDocTests(DocTestCase):
    """F3-5 (0.7.7 final review): the data page lists every store 0.7.7 writes and every file it reads."""

    PAGE = "site/content/help/your-data.md"

    def test_the_data_page_lists_the_0_7_7_stores(self):
        text = normal(read(self.PAGE))
        self.assertDocHasAll(text, (
            "usage.local.jsonl", ".git/optimax/usage.local.jsonl", ".optimax/usage.local.jsonl", "0600",
            "git-ignored", "activation-stack.local.json", "~/.optimax/activation-stack.json",
            "~/.optimax/stack/install-log.jsonl", "ensure.out", "ensure-state.json",
        ), self.PAGE)

    def test_the_data_page_lists_the_0_7_7_reads(self):
        text = normal(read(self.PAGE))
        self.assertDocHasAll(text, (
            "~/.claude/settings.json", ".claude/settings.local.json", "settings check",
            "every `bash` call", "transcript", "256 kib", "`subagentstart`", "manifest",
        ), self.PAGE)


class RoleAgentEscapeDocTests(DocTestCase):
    """F3-4, F3-7 and G2 (0.7.7 final review): the read-only role agents take the unscored escapes with model and effort,
    `prepare` makes no reviewer run, a user copy of a role agent is dispatched by its bare name, and the deny texts end
    the way the guard prints them."""

    PAGES = ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
             "site/content/help/limits.md", "site/content/help/troubleshooting.md")

    def test_the_guard_pages_describe_the_unscored_role_agent_rules(self):
        for name in self.PAGES:
            text = normal(read(name))
            with self.subTest(doc=name):
                self.assertDocLacks(text, "a reviewer run `optimax:optimax-reviewer`", name)
                self.assertDocLacks(text, "the `unscored (...)` escapes are unchanged", name)
                self.assertDocLacks(text, "cannot bind a helper's role or tier", name)
                self.assertDocHasAll(text, (
                    "or prepare a new run only if the role or tier is wrong.",
                    "optimax:optimax-reviewer-haiku", "optimax:optimax-advisor",
                    "this unscored agent call to optimax:optimax-reviewer-haiku omits model and effort, so it would "
                    "inherit the parent's settings. pass model: haiku and effort: <level>.",
                    "the advisor is exempt", "`prepare` makes no reviewer run",
                ), name)

    def test_every_read_only_type_list_names_the_role_agents(self):
        for name in ("skills/optimax/SKILL.md", *self.PAGES):
            text = normal(read(name))
            self.assertDocLacks(text, "(explore, plan, claude-code-guide and web-fetch)", name)
            self.assertDocLacks(text, "(explore, plan, claude-code-guide, web-fetch)", name)
            self.assertDocHas(text, "web-fetch, optimax:optimax-reviewer, optimax:optimax-reviewer-haiku, "
                                    "optimax:optimax-advisor", name)

    def test_the_review_ladder_names_the_reviewer_agent_with_model_and_effort(self):
        text = normal(read("skills/review-ladder/SKILL.md"))
        self.assertDocHasAll(text, (
            "subagent_type `optimax:optimax-reviewer`", "`optimax:optimax-reviewer-haiku`", "plugin install",
            "with `model` and `effort` on the call",
        ), "review-ladder SKILL.md")

    def test_troubleshooting_says_how_to_reach_a_user_copy_of_a_role_agent(self):
        text = normal(read("site/content/help/troubleshooting.md"))
        self.assertDocHasAll(text, ("bare name", "`optimax-executor`", "not yet verified in a live session"),
                             "troubleshooting.md")

    def test_skill_md_no_longer_says_the_role_cannot_be_bound(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertDocLacks(text, "cannot bind a helper's role or tier at dispatch", "SKILL.md")
        self.assertDocHas(text, "a role agent must match the run's role", "SKILL.md")


class FinalReviewDocTodoTests(DocTestCase):
    """The code Executors' doc to-dos from the 0.7.7 final review (G1 to G4) and the S4 doc items."""

    def test_calculator_documents_status_settings_the_80_percent_rule_and_the_usage_field(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "`status` also adds `settings`", "`keys`", "`summary`", "`command`", "omitted on codex",
            "never stored", "fails open to no keys",
            "reached 80% of its own recorded turn", "counts at that budget", "counts as observed",
            "pass the receipt's source_path as `usage` (optional)",
        ), "calculator.md")

    def test_platforms_uses_isolated_fix_commands_and_names_a_non_finite_window(self):
        text = normal(read("skills/optimax/references/platforms.md"))
        self.assertDocHas(text, "`python3 -i -c` command", "platforms.md")
        self.assertDocLacks(text, "a `python3 -c` command", "platforms.md")
        self.assertDocHas(text, "invalid (inf)", "platforms.md")
        self.assertDocHas(text, "claude code only; a codex session never gets it", "platforms.md")

    def test_the_agent_tools_are_documented(self):
        for name in ("skills/optimax/references/calculator.md", "site/content/help/limits.md"):
            text = normal(read(name))
            self.assertDocHasAll(text, ("skill, webfetch, websearch and agent", "nested helpers"), name)

    def test_the_context_stack_docs_state_the_g1_behaviour(self):
        skill = normal(read("skills/context-stack/SKILL.md"))
        routing = normal(read("skills/context-stack/references/routing.md"))
        both = skill + " " + routing
        self.assertDocHasAll(both, (
            "~/.optimax/stack/bin", "`$optimax_stack_home/bin`", "node_modules/.bin", "even off path",
            "only the mcp entries of tools the recorded routing line names", "keeps its entry",
            "stale", "`stack.py wire --yes`", "`stack.py repair`", "inside the project or the working directory",
            "even as a symlink",
        ), "context-stack SKILL.md and routing.md")
        self.assertDocLacks(routing, "no mcp tool exists", "routing.md")
        self.assertDocHas(skill, "when none is recorded", "context-stack SKILL.md")

    def test_the_skill_says_helpers_get_the_routing_line_from_the_subagent_start_hook(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertDocHas(text, "briefs need not repeat it", "SKILL.md")

    def test_releasing_states_the_current_version(self):
        text = normal(read("site/content/docs/releasing.md"))
        self.assertDocHas(text, "currently %s" % manifest_version(), "releasing.md")
        self.assertDocHas(text, "six hooks", "releasing.md")


class ReviewLadderBriefDocTests(DocTestCase):
    """0.7.7 P6-3 and X2-2: the review-ladder skill does not contradict itself, and reviewer briefs state a turn budget."""

    def test_fix_verification_is_diff_scoped_while_every_clean_pass_stays_full_scope(self):
        text = normal(read("skills/review-ladder/SKILL.md"))
        self.assertDocHas(text, "verifying a fix batch is scoped to the diff and its blast radius (callers and tests "
                                "found by search); every clean pass still covers the full scope.", "review-ladder SKILL.md")
        self.assertDocLacks(text, "graphify", "review-ladder SKILL.md")
        self.assertDocLacks(text, "impact-brief", "review-ladder SKILL.md")  # not part of the review ladder
        self.assertDocLacks(text, "require a fresh full-scope inspection and verification of claimed fixes", "review-ladder SKILL.md")
        # The two-clean-pass rule itself is unchanged.
        self.assertDocHas(text, "after two consecutive complete clean passes, advance to the next rung.", "review-ladder SKILL.md")

    def test_the_orchestrator_states_a_turn_budget_in_each_reviewer_brief(self):
        text = normal(read("skills/review-ladder/SKILL.md"))
        self.assertDocHas(text, "`turn budget: n turns`", "review-ladder SKILL.md")
        self.assertDocHas(text, "as well as the work limit", "review-ladder SKILL.md")


class GraphifyLeftAgentsDocTests(DocTestCase):
    """0.7.7: Graphify is opt-in team knowledge (`stack.py knowledge`); no agent-facing text routes to it."""

    AGENT_FILES = ("agents/optimax-executor.md", "agents/optimax-executor-haiku.md", "agents/optimax-reviewer.md",
                   "agents/optimax-reviewer-haiku.md", "agents/optimax-advisor.md")
    AGENT_DOCS = ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md",
                  "skills/context-stack/references/routing/table.md", "skills/context-stack/references/routing/rules.md",
                  "skills/context-stack/references/stack/consent.md", "skills/context-stack/references/stack/manifest.md",
                  "skills/context-stack/references/stack/cli-surface.md", "skills/review-ladder/SKILL.md",
                  "skills/review-ladder/references/sweep/launch-rules.md",
                  "skills/review-ladder/references/sweep/reviewer-briefs.md",
                  "skills/review-ladder/references/report-template.md")

    def test_no_agent_file_lists_a_graphify_mcp_tool(self):
        for path in self.AGENT_FILES:
            with self.subTest(path=path):
                self.assertNotIn("mcp__graphify__", read(path))

    def test_the_routing_table_has_no_graphify_owner_or_cli_route(self):
        for path in ("skills/context-stack/references/routing/table.md", "skills/context-stack/SKILL.md"):
            with self.subTest(path=path):
                text = normal(read(path))
                self.assertDocLacks(text, "graphify query", path)
                self.assertDocLacks(text, "orient with graphify", path)
                self.assertDocLacks(text, "| graphify |", path)

    def test_context_stack_docs_name_the_knowledge_command_and_the_retire_step(self):
        cmds = normal(read("skills/context-stack/references/stack/commands.md"))
        self.assertDocHasAll(cmds, ("`knowledge`", "`stack.py knowledge`", "`retire --tools graphify`"),
                             "context-stack commands.md")
        skill = normal(read("skills/context-stack/SKILL.md"))
        self.assertDocHasAll(skill, ("stack.py knowledge", "retire --tools graphify"), "context-stack SKILL.md")

    def test_consent_no_longer_discloses_a_graphify_llm_step(self):
        text = normal(read("skills/context-stack/references/stack/consent.md"))
        self.assertDocLacks(text, "graphify indexing", "consent.md")
        self.assertDocLacks(text, "may call an llm api", "consent.md")

    def test_agent_docs_do_not_orient_with_graphify(self):
        for path in self.AGENT_DOCS:
            with self.subTest(path=path):
                text = normal(read(path))
                self.assertDocLacks(text, "orient with graphify", path)
                self.assertDocLacks(text, "graphify affected", path)
                self.assertDocLacks(text, "mcp__graphify__", path)

    def test_impact_brief_is_not_part_of_the_review_ladder(self):
        for path in ("skills/review-ladder/SKILL.md", "skills/review-ladder/references/sweep/launch-rules.md",
                     "skills/review-ladder/references/sweep/reviewer-briefs.md",
                     "skills/review-ladder/references/report-template.md"):
            with self.subTest(path=path):
                self.assertDocLacks(normal(read(path)), "impact-brief", path)


class Release077DocsBatchTests(DocTestCase):
    """0.7.7 review pass 1, docs batch (P6-2, P6-6, P6-10 and the code Executors' doc to-dos): each claim is checked
    against the shipped code elsewhere; here the docs must say it."""

    def test_platforms_states_the_one_hour_write_ratio_and_the_fix_command_details(self):
        text = normal(read("skills/optimax/references/platforms.md"))
        self.assertDocHasAll(text, (
            "2x input (1.6x a 5-minute write)", "--root <project>", "only the first `.bak` is kept",
            "a project, local or `env`-block value gets a note", "names the file and the key",
        ), "platforms.md")
        self.assertDocLacks(text, "cost 1.6x input", "platforms.md")

    def test_the_settings_line_condition_is_the_real_one(self):
        # activation._hook_text adds the line for a standing default, or after resume or compact with a ledger.
        for name in ("skills/optimax/references/platforms.md", "site/content/help/troubleshooting.md"):
            text = normal(read(name))
            self.assertDocLacks(text, "while optimax is on", name)
            self.assertDocHas(text, "a standing default is on, or on resume or compact when a ledger exists", name)

    def test_calculator_documents_the_budget_cap_the_prelaunch_rule_and_not_recorded(self):
        text = normal(read("skills/optimax/references/calculator.md"))
        self.assertDocHasAll(text, (
            "a finding's `fix` is null", "when there is no command, and each finding has a `note`",
            "never above 200", "the role agents' `maxturns`",
            "`assess` computes the budget only from observations recorded before the run's launch",
            "`not_recorded`", "the gitignore warning",
        ), "calculator.md")

    def test_context_stack_skill_documents_backoff_rotation_and_installer_environment(self):
        text = normal(read("skills/context-stack/SKILL.md"))
        self.assertDocHasAll(text, (
            "the back-off is per host", "24 hours", "per-tool failure back-off", "a new pin table resets",
            "`install-log.jsonl` and `ensure.out` rotate to `.1` at 256 kib",
            "registry, mirror and ca variables", "passed to the installers",
        ), "context-stack SKILL.md")

    def test_no_doc_says_windows_gets_the_auto_install_line(self):
        for name in ("skills/optimax/SKILL.md", "skills/context-stack/SKILL.md"):
            self.assertDocHas(normal(read(name)), "no line is printed on windows", name)

    def test_the_0_7_7_section_lists_the_user_visible_0_7_7_behaviour(self):
        text = normal(release_section("0.7.7"))
        self.assertDocHasAll(text, (
            "multiple of 50", "`wave_ok`", "settings-check line", "context-size line", "turn-budget line",
            "`.git/optimax/usage.local.jsonl`", "`.optimax/`", "`status` usage section",
            "per-host back-off", "24-hour per-tool failure back-off", "a new pin table resets",
            "256 kib", "registry, mirror and ca variables", "`--remove-mcp` keeps",
            "the role agents' tools now include the stack's mcp servers", "user settings only",
            "stack.py knowledge", "retire --tools graphify", "impact-brief", "code-only", "no llm step",
            "a role agent must match the run's role", "capped at 200", "computed at assess",
        ), "the 0.7.7 CHANGELOG section")
        self.assertDocLacks(text, "about 50 ms", "the 0.7.7 CHANGELOG section")


class Batch4DocTests(DocTestCase):
    """T5 batch 4: the context-stack trust advice (item 2), the receipt window (item 8), the abandon note and the
    damaged-ledger line (item 8), the instruction audit (item 9) and the context-stack redaction rule (item 10)."""

    TRUST_PAGES = ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md")
    FULL_REDACTION_PAGES = ("skills/context-stack/SKILL.md", "site/content/docs/context-stack.md",
                            "site/content/help/context-stack.md")
    REDACTION_PAGES = (*FULL_REDACTION_PAGES, "skills/context-stack/references/routing.md")

    def test_the_context_stack_trust_advice_trusts_only_the_changed_user_hooks(self):
        for path in self.TRUST_PAGES:
            text = normal(read(path))
            with self.subTest(path=path):
                self.assertDocHasAll(text, ("trust the changed user hooks", "need trusting again only after a plugin upgrade"),
                                     path)
                self.assertDocLacks(text, "trust all four optimax hooks", path)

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
                    "a name looks secret when it contains token, secret, password, passwd, key, credential, auth, cookie, bearer, jwt or signature, or when it is the whole word `pat` or `sig`",
                    "is marked `(value changed)` in a diff",
                    "the drift report lists `hidden values differ: env key` without printing the value",
                ), path)


class UsageBudgetDocTests(DocTestCase):
    """0.7.7 W4/W5: budgets, the wave gate, usage capture and the brief rules, in SKILL.md and calculator.md."""

    def test_skill_brief_rules(self):
        text = normal(read("skills/optimax/SKILL.md"))
        self.assertDocHasAll(text, (
            "haiku about 60k tokens of material per partition", "other models about 120k",
            "5x above 100k prompt tokens", "about 23k tokens below",
            "batch independent read-only tool calls into one message",
            "polled at most every 4 minutes", "\"wave_ok\": true", "multiple of 50", "question ui",
            "the receipt's `source_path` as `usage`",
        ), "SKILL.md")
        section = text.split("## delegate and accept", 1)[1].split(" ## ", 1)[0]
        self.assertDocHasAll(section, (
            "with a valid matching adaptive reservation, paste the exact `brief_budget_line` from `prepare`: "
            "`turn budget: n turns (~x tokens). at about 80% of it, stop and write a handoff report (done, not done, "
            "next step).` include the corresponding prepared marker, controller run id and epoch",
            "for report-only or other unscored work, the orchestrator independently chooses and states "
            "`turn budget: n turns` and instructs the helper to stop at about 80% and write a handoff report. "
            "use the applicable unscored marker, with no controller run id or epoch. "
            "do not run `prepare` just to get a budget or submit an adaptive score for unscored work",
            "the controller prepares executor and advisor runs",
            "run `prepare` before dispatching adaptive work that does not already have a valid matching reservation",
            "for adaptive work, reserve their runs with `prepare` and pass each helper its marker. "
            "for permitted unscored work, use the applicable unscored marker",
            "for permitted unscored work, use the applicable marker without preparing a run",
        ), "SKILL.md Delegate and accept")
        self.assertDocLacks(section, "run `prepare` for each helper", "SKILL.md Delegate and accept")

    def test_calculator_documents_prepare_keys_and_the_sidecar(self):
        self.assertDocHasAll(normal(read("skills/optimax/references/calculator.md")), (
            "`turn_budget`", "`token_budget`", "`budget_source`", "`brief_budget_line`", "`wave_ok`",
            "`usage_observation`", ".git/optimax/usage.local.jsonl", ".optimax/usage.local.jsonl",
            "`usage*.jsonl`", "`over_budget`", "at most 2 mib of the sidecar, tail first",
            "`low` 40 turns and 1.5m tokens", "`medium` 80 and 4m", "`high` 120 and 8m", "`super_high` 160 and 12m",
            "every advisor run 40 and 2m", "never 0",
        ), "calculator.md")

    def test_documented_tier_budgets_match_the_controller(self):
        scripts = str(ROOT / "skills/optimax/scripts")
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        import performance
        self.assertEqual(performance.TIER_BUDGETS, {
            "low": (40, 1_500_000), "medium": (80, 4_000_000), "high": (120, 8_000_000),
            "super_high": (160, 12_000_000), "design": (120, 8_000_000), "advisor": (40, 2_000_000)})
        self.assertEqual(performance.WAVE_SIZE, 50)


class TL2DocTests(DocTestCase):
    """0.7.7 second review pass: lock the user-visible repairs in the release docs."""

    def test_reassess_and_last_observation_are_documented(self):
        calculator = "skills/optimax/references/calculator.md"
        self.assertDocHasAll(normal(read(calculator)), (
            "an identical retry with `usage` appends an observation unless the run already has one with "
            "`status` `ok` or measured pi usage",
            "budgets and `status` usage count only the last observation per `run_id`",
        ), calculator)
        page = "site/content/help/your-data.md"
        text = normal(read(page))
        self.assertDocHasAll(text, (
            "an observation is appended",
            "a retry can append another observation until usage is measured. budgets and status count only the "
            "last observation per run.",
        ), page)
        self.assertDocLacks(text, "one line per run is appended", page)

    def test_a_later_cli_wire_documents_restoring_the_mcp_fallback(self):
        for name in ("skills/context-stack/SKILL.md", "skills/context-stack/references/routing.md"):
            with self.subTest(doc=name):
                self.assertDocHas(normal(read(name)), normal(
                    "If a later CLI wire drops a previously routed tool because its CLI no longer resolves or the "
                    "400-character line cannot fit it, Optimax restores its missing MCP entry and names the tool, "
                    "but only if its MCP launcher resolves. If the launcher does not resolve, Optimax refuses the "
                    "wire, names the tool, and leaves the manifest, CLI routing, and host files unchanged. Install "
                    "the launcher or shorten the CLI paths. Other fallback registration failures also leave the "
                    "recorded CLI routing unchanged."
                ), name)

    def test_background_ensure_documents_both_skip_reasons(self):
        name = "skills/context-stack/SKILL.md"
        self.assertDocHas(normal(read(name)), normal(
            "Without effective consent, `--background` reports `no_consent`; with consent, if no consented tool "
            "is missing or all are backed off, it reports `nothing_to_spawn`."
        ), name)

    def test_calculator_names_the_claude_platform_in_status(self):
        name = "skills/optimax/references/calculator.md"
        self.assertDocHasAll(normal(read(name)), (
            "--platform claude status", '"applies_to": "claude"',
        ), name)

    def test_troubleshooting_explains_the_status_settings_scope(self):
        name = "site/content/help/troubleshooting.md"
        self.assertDocHasAll(normal(read(name)), (
            'with no `--platform` or with `--platform claude`, `status` labels its `settings` section with '
            '`"applies_to": "claude"`',
            '`--platform codex` omits the section',
        ), name)

    def test_native_dispatch_docs_mirror_the_static_type_rule(self):
        rule = normal(
            "On the `claude-agent` route, if the schema allows `subagent_type`, the adapter looks for the "
            "matching regular `agents/<name>.md` beside the `skills/` directory of the installation it runs "
            "from, not in a checkout reached by following a scripts symlink. When that file exists, the "
            "adapter sets `subagent_type` to the run's role agent (`optimax:optimax-executor`, "
            "`optimax:optimax-executor-haiku` for a Haiku launch, or `optimax:optimax-advisor`) if no static "
            "type is set, and accepts a matching static type. A generic static `subagent_type` "
            "(`general-purpose`, `claude`, or an empty value) or a different Optimax role agent (including "
            "the wrong Haiku variant) raises `ValueError` during preparation and names the matching agent. "
            "Without the matching local file, a skill-only installation keeps the previous dispatch behavior: "
            "the adapter does not add `subagent_type` and preserves otherwise valid static types such as "
            "`general-purpose`. The schema's required arguments still apply."
        )
        for name in ("skills/optimax/references/native-modes.md", "site/content/docs/hosts-and-native-modes.md"):
            with self.subTest(doc=name):
                self.assertDocHas(normal(read(name)), rule, name)

    def test_the_release_notes_list_the_second_review_repairs(self):
        name = "the 0.7.7 CHANGELOG section"
        text = normal(release_section("0.7.7"))
        self.assertDocHasAll(text, (
            "an identical re-assess can add a missed usage observation unless the run already has `ok` usage or "
            "measured pi usage. budgets and status count only the last observation per run.",
            "a later cli wire restores a missing mcp entry for a tool it drops from the routing line only when "
            "its mcp launcher resolves; otherwise the wire is refused and nothing changes",
            'with no `--platform`, the section still appears and marks itself with `"applies_to": "claude"`',
            "non-regular settings paths such as fifos are skipped",
            "malformed claude token counts leave usage `unknown`",
            "stack rollback preserves regular bin files",
            "recall keeps its deadline even if the server trickles bytes",
            "`ensure --background` reports `no_consent` without effective consent",
            "native dispatch preparation rejects a generic or wrong-role `subagent_type`",
        ), name)
        self.assertDocLacks(text, "appends one observation per run", name)
