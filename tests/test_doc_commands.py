"""Doc contracts for Optimax controller commands and dispatch-guard text.

These tests read documents only. They show what the docs say, not that a host follows it.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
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
    "optimax@alo-labs-codex:hooks/hooks.json:stop:0:0",
)


def normal(text):
    return re.sub(r"\s+", " ", text).lower()


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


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
    def test_skill_states_the_followup_rule(self):
        text = normal(read("skills/optimax/SKILL.md"))
        for contract in ("a finished helper whose run is assessed gets no follow-up work",
                         "`sendmessage`", "`followup_task`", "`send_message`",
                         "new or fix work is a new prepared dispatch",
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
            "256", "2.5", "ox_guard_selftest", "python 3.9",
            # controller
            "primary checkout", "stray_ledger", "--exact-root", "--allow-second-user", "doctor", "--repair",
            "`off` always", "optimax_lock_timeout", "waiting for the project lock", "snapshot date",
            "assessed_from_other_session", "pending_runs", "stale_runs", "pending_runs_now_ineligible", "abandon",
            "--json", "prepare_template", "assess_template", "guard_trust",
            # receipt
            "coordinator", "second handback", "/root/",
            # hooks
            "statusmessage", "stop hook", "stop:0:0",
        ), "the newest CHANGELOG section")

    def test_newest_section_states_the_controller_error_removal(self):
        self.assertDocHas(normal(self.section()), "`controller-error` is no longer an escape",
                          "the newest CHANGELOG section")

    def test_newest_section_has_a_known_limits_list_with_every_required_limit(self):
        text = normal(self.section())
        self.assertDocHas(text, "known limits.", "the newest CHANGELOG section")
        limits = text.split("known limits.", 1)[1]
        self.assertDocHasAll(limits, (
            "self-implementation", "no model", "256 ledgers", "2.5 seconds", "new session", "stop:0:0", "daemon",
            "optimax_user",
        ), "the Known limits list")

    def test_newest_section_has_upgrade_steps(self):
        text = normal(self.section())
        self.assertDocHasAll(text, ("upgrading from 0.7.5", "claude plugin update optimax@alo-labs",
                                    "codex plugin add optimax@alo-labs-codex", "hooks need review"),
                             "the newest CHANGELOG section")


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

    def test_install_documents_the_permission_rule_for_noninteractive_claude(self):
        text = read("INSTALL.md")
        self.assertDocHas(text, "Bash(python3 -I -B ", "INSTALL.md")
        self.assertDocHas(normal(text), "claude -p", "INSTALL.md")


class SkillDocTests(DocTestCase):
    def setUp(self):
        self.text = normal(read("skills/optimax/SKILL.md"))

    def test_marker_rule(self):
        self.assertDocHasAll(self.text, (
            "a line that is exactly `optimax-run: <run_id>`", "one marker line per brief",
            "ox_<12hex>_<label>", "`ox_unscored_review`", "`ox_unscored_research`",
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
            "256", "2.5 seconds", "fails open",
        ), "calculator.md")

    def test_platforms_documents_the_076_host_contract(self):
        text = normal(read("skills/optimax/references/platforms.md"))
        self.assertDocHasAll(text, (
            "collaborationspawn_agent", "agent_type", "ox_guard_selftest", "optimax guard active",
            "hooks need review", "stop:0:0", "claude_project_dir", "followup_task", "send_message", "sendmessage",
            "no model", "optimax_user", "daemon", "claude -p", "bash(python3 -i -b",
        ), "platforms.md")

    def test_references_describe_all_three_hooks(self):
        for name in ("skills/optimax/references/policy.md", "skills/optimax/references/native-modes.md",
                     "skills/optimax/references/parallel-execution.md"):
            text = normal(read(name))
            self.assertDocHas(text, "`stop` hook", name)
            self.assertDocLacks(text, "does not check `sendmessage`", name)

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
                       "no model check at dispatch", "cannot be caught at dispatch")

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
# One row per test file (the tests that passed in that file's run), and one dated total that the rows sum to.
TESTING_ROW = re.compile(r"^\| `(test_\w+\.py)` \| (\d+) \|", re.MULTILINE)
TESTING_TOTAL = re.compile(r"On (\d{1,2} [A-Z][a-z]+ \d{4}),[^\n]*? reported ([\d,]+) tests passing")


class TestingPageCountDocTests(DocTestCase):
    def test_every_test_file_has_a_row_on_the_testing_page(self):
        listed = {name for name, _ in TESTING_ROW.findall(read(TESTING_PAGE))}
        on_disk = {path.name for path in (ROOT / "tests").glob("test_*.py")}
        self.assertEqual(sorted(on_disk - listed), [], "test files with no row on the testing page")

    def test_no_stale_count_wording_remains_on_the_testing_page(self):
        text = read(TESTING_PAGE)
        for stale in ("1178", "pytest", "per-file run for 0.7.5", "were not refreshed"):
            self.assertDocLacks(text, stale, TESTING_PAGE)

    def test_the_rows_sum_to_the_dated_total(self):
        text = read(TESTING_PAGE)
        total = TESTING_TOTAL.search(text)
        self.assertTrue(total, "the page must state 'On <date>, ... reported N tests passing'")
        rows = sum(int(count) for _, count in TESTING_ROW.findall(text))
        self.assertEqual(rows, int(total.group(2).replace(",", "")))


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
        text = read("CHANGELOG.md")
        text = normal(text[:text.index("\n## ", text.index("\n## ") + 1)])
        self.assertDocHasAll(text, ("automatic user id", "identity.json", "--pin-user", "activation.py user",
                                    "identity.py", "glab", "not verified"), "the newest CHANGELOG section")

    def test_the_readme_install_section_says_there_is_no_id_to_set(self):
        text = normal(read("README.md"))
        self.assertDocHasAll(text, ("there is no user id to set", "--pin-user"), "README.md")


class NoOtherProductDocTests(DocTestCase):
    def test_no_doc_names_another_product(self):
        forbidden = re.compile(r"silver[\s_-]?bullet", re.IGNORECASE)
        section = read("CHANGELOG.md")
        section = section[:section.index("\n## ", section.index("\n## ") + 1)]
        for label, text in [(str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")) for path in OWNED_DOCS] + [
                ("CHANGELOG.md newest section", section)]:
            self.assertIsNone(forbidden.search(text), f"{label} names another product")


class StyleTests(DocTestCase):
    def test_owned_docs_use_no_em_dash(self):
        em_dash = chr(0x2014)
        offenders = [str(path.relative_to(ROOT)) for path in OWNED_DOCS
                     if em_dash in path.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [], "owned docs must not contain an em dash")


if __name__ == "__main__":
    unittest.main()
