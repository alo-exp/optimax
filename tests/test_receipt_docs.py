"""Packaged instruction contracts for receipts and trusted ids; these do not prove host compliance."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReceiptDocContractTests(unittest.TestCase):
    def assertIn(self, member, container, msg=None):
        self.assertTrue(member in container, msg or f"Missing contract: {member}")

    def assertNotIn(self, member, container, msg=None):
        self.assertTrue(member not in container, msg or f"Conflicting contract: {member}")

    def document(self, path):
        return re.sub(r"\s+", " ", (ROOT / path).read_text(encoding="utf-8")).lower()

    def test_performance_loop_runs_receipt_finder_before_assess(self):
        text = self.document("skills/optimax/SKILL.md")
        loop = text.split("## performance loop", 1)[1].split("## ", 1)[0]
        for contract in ("scripts/receipt.py", "exit 0", "`assess`", "requested-only attribution"):
            with self.subTest(contract=contract):
                self.assertIn(contract, loop)

    def test_platforms_documents_where_each_host_keeps_receipts(self):
        text = self.document("skills/optimax/references/platforms.md")
        for contract in (
            "subagents/agent-<agentid>.jsonl", "agentid:", "claude_code_session_id",
            "~/.codex/sessions/yyyy/mm/dd/", "$codex_thread_id", "parent_thread_id", "agent_path",
            "turn_context", "local host evidence, not provider authentication", "receipt.py",
            "labels it internal",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_platforms_run_id_lookup_searches_every_project_folder(self):
        # Optional doc line for r5emx/F-P2b-2 (Advisor Question E): the --run-id
        # Claude lookup has no count bound, like the --agent-id glob.
        text = self.document("skills/optimax/references/platforms.md")
        for contract in (
            "`--run-id run --session-id sid` can replace `--agent-id`",
            "it searches every project folder, as `--agent-id` does",
            "5 (incomplete: still running or stopped)",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_native_modes_points_to_receipt_finder(self):
        text = self.document("skills/optimax/references/native-modes.md")
        self.assertIn("scripts/receipt.py", text)
        self.assertIn("platforms.md#receipts", text)

    def test_calculator_assess_example_uses_receipt_output(self):
        text = self.document("skills/optimax/references/calculator.md")
        for contract in ("receipt.py claude --agent-id", "effective_model_id", "execution_id",
                         "copy `effective_model_id`, `effective_effort` and `execution_id`"):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_consultation_context_is_scoped_to_advisor_preparation(self):
        text = self.document("skills/optimax/references/calculator.md")
        self.assertNotIn("when known, pass `purpose` (`planning`, `design`, or `execution`), task/consultation "
                         "`complexity`, and optional boolean `needed` to preparation", text)
        self.assertIn("for advisor preparation only, pass `purpose`", text)
        self.assertIn("executor preparation rejects `purpose`, `complexity` and `needed`", text)
        self.assertIn("consultation context is advisor-only", text)

    def test_skill_names_trusted_session_and_user_id_sources(self):
        text = self.document("skills/optimax/SKILL.md")
        step = text.split("1. identify the host", 1)[1].split("2. read", 1)[0]
        for contract in ("$claude_code_session_id", "$codex_thread_id", "$optimax_user",
                         "never invent", "id -un", "ask the user"):
            with self.subTest(contract=contract):
                self.assertIn(contract, step)

    def test_platforms_has_trusted_ids_passage(self):
        text = self.document("skills/optimax/references/platforms.md")
        passage = text.split("## trusted ids", 1)[1].split("## ", 1)[0]
        for contract in ("$claude_code_session_id", "directory name of the session transcript",
                         "$codex_thread_id", "$optimax_user", "model-perf/<user>-model-perf.csv",
                         "hook context", "never invent", "id -un", "ask the user"):
            with self.subTest(contract=contract):
                self.assertIn(contract, passage)

    def test_platforms_documents_how_a_continued_helper_is_detected(self):
        text = self.document("skills/optimax/references/platforms.md")
        for contract in (
            "origin kind `coordinator`", "arrives after the transcript already finished",
            "a steering message while the run is live is not a continuation",
            "second report handback", "exit 3",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_platforms_documents_the_nested_codex_task_name_match(self):
        text = self.document("skills/optimax/references/platforms.md")
        for contract in (
            "/root/<lead>/<child>", "last segment of the task name", "children of `--parent-thread`",
            "exactly one match is accepted", "more than one is ambiguous", "not-found error lists",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_skill_runs_the_receipt_before_assess_and_never_credits_a_mismatch(self):
        text = self.document("skills/optimax/SKILL.md")
        loop = text.split("## performance loop", 1)[1].split("## ", 1)[0]
        for contract in ("always assess with the actual receipt", "excluded, never credited", "abandon"):
            with self.subTest(contract=contract):
                self.assertIn(contract, loop)


    def test_platforms_documents_the_gateway_route_and_its_limits(self):
        text = self.document("skills/optimax/references/platforms.md")
        section = text.split("## gateways (pi, omniroute)", 1)[1].split(" ## ", 1)[0]
        for contract in (
            "pi-preflight", "gateway-attested request", "--thinking", "supportsreasoningeffort", "keepalive",
            "never learning-eligible", "exit 7", "do not dispatch", "`verified: false`", "no `effective_*` keys",
            "does not show what the provider applied", "--no-session", "observed on pi 1.7.0",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, section)
        self.assertNotIn("provider-verified", section)

        # Each shipped map sentence is reviewed against _pi_blocker and _sent_effort.
        allowed = {
            "in `thinkinglevelmap`, `null` hides that level.": "Troubleshooting explains the hidden-level blocker.",
            "for an ordinary level, pi sends its own name when there is no `thinkinglevelmap` string for it; `xhigh` and `max` require a `thinkinglevelmap` string.": "Canonical fallback and extended-level opt-in.",
            "a level mapped to `null` in `thinkinglevelmap` is hidden and cannot be sent.": "Canonical hidden-level blocker.",
        }
        paths = [ROOT / "README.md", ROOT / "INSTALL.md"]
        for directory in ("site/content/docs", "site/content/help", "skills", "docs/next"):
            paths.extend((ROOT / directory).rglob("*.md"))
        seen = []
        for path in paths:
            if not path.is_file():
                continue
            for sentence in re.split(r"(?<=[.!?])\s+", self.document(path.relative_to(ROOT))):
                if "thinkinglevelmap" in sentence:
                    seen.append(sentence)
                    with self.subTest(path=str(path.relative_to(ROOT)), sentence=sentence):
                        self.assertIn(sentence, allowed, "Unreviewed thinkingLevelMap sentence: " + sentence)
        canonical = self.document("skills/optimax/references/platforms.md")
        for sentence in list(allowed)[1:]:
            self.assertIn(sentence, canonical)
        self.assertTrue(seen, "No thinkingLevelMap documentation found")

    def test_platforms_receipts_section_lists_the_pi_commands_and_exit_7(self):
        text = self.document("skills/optimax/references/platforms.md")
        receipts = text.split("## receipts", 1)[1]
        for contract in ("receipt.py pi-preflight", "receipt.py pi", "exit 7", "never submitted with `verified: true`"):
            with self.subTest(contract=contract):
                self.assertIn(contract, receipts)

    def test_skill_names_the_preflight_before_a_gateway_dispatch(self):
        text = self.document("skills/optimax/SKILL.md")
        for contract in ("receipt.py pi-preflight", "do not dispatch on exit 7", "never learning-eligible",
                         "references/platforms.md#gateways-pi-omniroute"):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_the_help_pages_name_the_pi_gateway_limit_and_fix(self):
        limits = self.document("site/content/help/limits.md")
        for contract in ("pi and gateway helpers", "receipt.py pi-preflight", "gateway-attested request",
                         "never count toward learning"):
            with self.subTest(page="limits", contract=contract):
                self.assertIn(contract, limits)
        trouble = self.document("site/content/help/troubleshooting.md")
        section = trouble.split("## the effort was silently dropped through pi or omniroute", 1)[1]
        section = section.split(" ## ", 1)[0]
        for contract in ("pi-preflight", "exit 7", "exact model id", "--thinking", "exit 4"):
            with self.subTest(page="troubleshooting", contract=contract):
                self.assertIn(contract, section)


if __name__ == "__main__":
    unittest.main()
