"""Packaged instruction-contract regressions; these do not prove host compliance."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import re
import unittest

from _docs import full_text


ROOT = Path(__file__).resolve().parents[1]


class ReviewContractTests(unittest.TestCase):
    def assertIn(self, member, container, msg=None):
        self.assertTrue(member in container, msg or f"Missing contract: {member}")

    def assertNotIn(self, member, container, msg=None):
        self.assertTrue(member not in container, msg or f"Conflicting contract: {member}")

    def document(self, path):
        return re.sub(r"\s+", " ", full_text(path)).lower()

    def raw(self, path):
        return full_text(path)

    def test_controller_reservation_and_dispatch_outcomes_are_distinct(self):
        text = self.document("skills/optimax/references/calculator.md")
        for contract in (
            "legacy `launch` event is a reservation",
            "does not record host dispatch confirmation, failure, or cancellation",
            "unused reservations remain unused",
            "failed, uncertain, or cancelled dispatch",
            "do not invent an event or assessment",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_fixed_review_uses_durable_report_without_contaminating_learning(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "fixed rung differs from adaptive selection",
            "ordinary durable review report",
            "actual host assignment id",
            "candidate, scope, pass",
            "dispatch outcome",
            "provider-effective settings as unknown",
            "never attach a mismatched reservation",
            "do not submit a score",
            "preserve the adaptive track",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_optimax_entry_points_expose_limited_fixed_review_path(self):
        for path in ("skills/optimax/SKILL.md",
                     "skills/optimax/references/parallel-execution.md"):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("fixed user-directed review", text)
                self.assertIn("ordinary durable review report", text)
                self.assertIn("reservation", text)
                self.assertNotIn("follow the controller's failure and cancellation protocol", text)
        parallel = self.document("skills/optimax/references/parallel-execution.md")
        self.assertIn("does not record host dispatch confirmation, failure, or cancellation", parallel)

    def test_every_entry_point_distinguishes_matching_adaptive_and_report_only_reviews(self):
        paths = (
            "README.md",
            "skills/optimax/SKILL.md",
            "skills/optimax/references/calculator.md",
            "skills/optimax/references/parallel-execution.md",
            "skills/optimax/references/native-modes.md",
            "skills/optimax/references/platforms.md",
            "skills/optimax/references/policy.md",
            "skills/review-ladder/SKILL.md",
            "skills/review-ladder/references/report-template.md",
        )
        for path in paths:
            text = self.document(path)
            for contract in ("matching pre-dispatch adaptive reservation",
                             "policy is off", "report-only"):
                with self.subTest(path=path, contract=contract):
                    self.assertIn(contract, text)

    def test_fixed_selection_does_not_inherit_adaptive_upward_substitution(self):
        for path in ("skills/optimax/SKILL.md",
                     "skills/optimax/references/calculator.md",
                     "skills/optimax/references/platforms.md",
                     "skills/optimax/references/policy.md",
                     "skills/review-ladder/SKILL.md"):
            with self.subTest(path=path):
                self.assertIn("no upward substitution", self.document(path))
        native = self.document("skills/optimax/references/native-modes.md")
        self.assertNotIn("for every controlled stage, obtain a controller", native)
        self.assertNotIn("dispatch independent controlled stages in parallel only after preparation", native)

    def test_report_only_has_no_retroactive_learning_or_fabricated_identifiers(self):
        calculator = self.document("skills/optimax/references/calculator.md")
        self.assertIn("all existing eligibility rules", calculator)
        self.assertIn("no adaptive assessment even with a later receipt", calculator)
        self.assertIn("no controller run id or epoch", calculator)
        report = self.document("skills/review-ladder/references/report-template.md")
        for contract in ("dispatch outcome", "no returned assignment id",
                         "reservation", "no invented epoch"):
            with self.subTest(contract=contract):
                self.assertIn(contract, report)

    def test_readme_discloses_fixed_rung_controller_limit(self):
        text = self.document("README.md")
        self.assertIn("cannot represent every fixed review rung", text)
        self.assertIn("ordinary durable review report", text)
        self.assertIn("excluded from adaptive learning", text)

    def test_report_only_reviewers_carry_the_unscored_marker_the_guard_allows(self):
        # Without the marker the dispatch guard denies a report-only reviewer in a session that is on.
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md",
                     "site/content/help/review-ladder.md"):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("optimax-run: unscored (review)", text)
                self.assertIn("ox_unscored_review", text)
                self.assertIn("no controller run id or epoch", text)

    def test_severity_scale_is_named_in_the_skill_and_site_pages(self):
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md",
                     "site/content/help/review-ladder.md"):
            raw = self.raw(path)
            with self.subTest(path=path, contract="blocking finding term"):
                self.assertIn("a blocking finding (a confirmed s1, s2 or s3)", self.document(path))
            for label in ("S1 Critical", "S2 High", "S3 Medium", "S4 Low"):
                with self.subTest(path=path, label=label):
                    self.assertIn(label, raw)

    def test_skill_defines_triage_and_downgrade_rules(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "include severity on the s1 to s4 scale, location",
            "a finding with no severity is s3 until triage says otherwise",
            "unsure between s3 and s4: choose s3",
            "several s4 findings with one root cause are rated by their combined effect",
            "record both the finder's severity and the triage severity",
            "the orchestrator cannot lower an s1-s3 finding to s4 alone",
            "a written reason plus agreement from the user or a fresh independent reviewer at the same or higher rung",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_clean_pass_and_s4_rules_match_the_refined_wording(self):
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md"):
            text = self.document(path)
            for contract in (
                "a blocking finding (a confirmed s1, s2 or s3) resets the rung's clean streak to 0/2 "
                "and blocks a clean pass; only s4 does not",
                "a pass whose only confirmed findings are s4 is clean",
                "a pass containing an accepted fix for a blocking finding is not clean",
                "an unresolved finding blocks at any severity",
                "a confirmed s4 finding never resets a rung's clean streak",
                "never dismissed for being s4",
                "a pass whose only accepted fixes are s4-batch fixes still counts",
                "one s4 batch after the last rung reaches 2/2 and before the final candidate review",
                "folded into a blocking repair that already resets the same rung",
                "never fix an s4 between the two clean passes of a streak",
                "a fix's blast radius is not its severity",
                "gets a scoped revisit of the affected partitions at the highest completed rung",
                "a non-behavioral s4 fix needs only the checks and the final review",
                "an s4 from the final review is repaired (then another final review",
                "or explicitly deferred by the user",
                "the final review is clean when it has no confirmed blocking finding and no unresolved finding",
                "every confirmed finding, s4 included, is closed or explicitly deferred by the user",
                "the orchestrator cannot defer on its own",
            ):
                with self.subTest(path=path, contract=contract):
                    self.assertIn(contract, text)

    def test_low_severity_keeps_the_no_dismissal_rule_and_adds_the_repair_rule(self):
        self.assertIn("a low severity alone never dismisses an in-scope defect. "
                      "low severity changes when a defect is repaired, never whether it is.",
                      self.document("skills/review-ladder/SKILL.md"))

    def test_old_clean_pass_wording_is_gone_from_every_page(self):
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md",
                     "site/content/help/review-ladder.md"):
            text = self.document(path)
            for old in (
                "a pass containing an accepted fix is not clean",
                "a pass that contains an accepted fix is not clean",
                "if any finding is confirmed, repair and verify it",
            ):
                with self.subTest(path=path, old=old):
                    self.assertNotIn(old, text)

    def test_skill_description_states_the_blocking_rule(self):
        match = re.search(r"^description: (.*)$", self.raw("skills/review-ladder/SKILL.md"), re.MULTILINE)
        self.assertIsNotNone(match, "SKILL.md has no description line")
        self.assertIn("a blocking finding (a confirmed s1, s2 or s3) stops a pass from being clean",
                      match.group(1).lower())

    def test_report_template_counts_and_streak_note_follow_the_refined_rules(self):
        report = self.document("skills/review-ladder/references/report-template.md")
        for contract in (
            "unique confirmed ids (blocking / s4) / closed / deferred",
            "a blocking finding (a confirmed s1, s2 or s3) resets the clean streak to 0/2 "
            "and blocks a clean pass; only s4 does not",
            "the finder's severity and the triage severity",
            "downgrade reason",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, report)

    def test_glossary_and_help_pages_follow_the_refined_rules(self):
        glossary = self.document("site/content/help/glossary.md")
        for contract in (
            "| blocking finding |",
            "| severity (s1 to s4) |",
            "a blocking finding resets it to 0/2; only s4 does not",
            "a pass whose only confirmed findings are s4 is clean",
        ):
            with self.subTest(path="glossary", contract=contract):
                self.assertIn(contract, glossary)
        help_page = self.document("site/content/help/review-ladder.md")
        for contract in (
            "a pass whose only confirmed findings are s4 is clean",
            "a pass containing an accepted fix for a blocking finding is not clean",
            "every confirmed finding, s4 included, is closed or explicitly deferred by you",
        ):
            with self.subTest(path="help", contract=contract):
                self.assertIn(contract, help_page)

    # ---- S7: the context stack for review reviewers (the guard checks the brief and the session's first prompt)
    STACK_LINE = "optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off"
    REVIEW_PAGES = ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md",
                    "site/content/help/review-ladder.md")

    def test_review_ladder_skill_requires_the_graph_and_the_stack_line_in_every_reviewer_brief(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            self.STACK_LINE,
            "before each pass, build a local-ast graphify graph of the frozen candidate copy",
            "graphify update <copy> --no-cluster",
            "no api key",
            "never inside the candidate tree",
            "every reviewer brief carries the stack line",
            "callers, dependents and seams",
            "full or anchored exact-line reads",
            "never compressed map or signature views",
            "never copy compression markers",
            "never call agentmemory",
            "pass independence",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_review_ladder_skill_states_what_the_guard_checks_and_its_limits(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "the guard checks the brief, not each tool call",
            "a reviewer that runs as a separate session",
            "first prompt",
            "agentmemory tool calls and leanctx map or signatures views are denied",
            "codex hides the brief from hooks",
            "the stack line is not checked at dispatch on codex",
            "a missing or unusable stack manifest",
            "graphify=unavailable",
            "on codex, also put the marker line and the stack line in the brief",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_site_review_pages_state_the_stack_rule_and_the_honest_limit(self):
        for path in self.REVIEW_PAGES[1:]:
            text = self.document(path)
            for contract in ("optimax-stack:", "agentmemory=off", "graphify update", "leanctx=exact",
                             "checks the brief, not each tool call", "codex"):
                with self.subTest(path=path, contract=contract):
                    self.assertIn(contract, text)

    def test_the_review_checks_apply_whenever_the_marker_is_present(self):
        for path in self.REVIEW_PAGES + ("skills/optimax/references/calculator.md",):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("whenever the review marker is present", text)
                self.assertIn("optimax_guard=0", text)
                self.assertNotIn("while optimax is on, a claude review dispatch", text)
                self.assertNotIn("when that session is on", text)
                self.assertNotIn("standing default is on (a separate", text)

    GUARD_PAGES = REVIEW_PAGES + ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md",
                                  "README.md")

    def test_only_optimax_guard_switches_the_review_checks_off(self):
        # PX-C2R1-01 / P5-C2R1-02 (Orchestrator decision): OPTIMAX_AUTOACTIVATE=0 does not turn the review checks off.
        for path in self.REVIEW_PAGES + ("skills/optimax/references/calculator.md", "README.md"):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("`optimax_autoactivate=0` does not turn the review checks off", text)
                self.assertNotIn("(and `optimax_autoactivate=0`)", text)

    def test_the_codex_review_name_must_stand_on_its_own_line(self):
        # PX-C2R1-04: the line-level rule is documented exactly, so a headless Codex reviewer is not left unmarked.
        for path in self.GUARD_PAGES:
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("alone on its own line", text)
                self.assertIn("a name inside a sentence is not recognised", text)

    def test_the_codex_review_child_has_no_prompt_check_as_a_live_fact(self):
        # PX-C2R1-05 and the live Mac fact (Codex 0.173.0): UserPromptSubmit does not fire for a child's task, so a
        # Codex review child has no stack-line check; only the tool-call denials apply. It is stated as fact.
        for path in self.GUARD_PAGES:
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("codex does not fire `userpromptsubmit` for a child's task", text)
                self.assertIn("a codex review child has no stack-line check", text)
                self.assertIn("only the tool-call denials apply", text)
                self.assertNotIn("has not been confirmed live", text)

    KILL_SWITCH_NEEDLES = {
        # T1 decision, pinned page by page: the kill switch keeps the review checks on; only OPTIMAX_GUARD=0 turns them off.
        "site/content/help/session-controls.md": ("the review checks keep running while it is set",
                                                  "only `optimax_guard=0` turns them off"),
        "site/content/help/troubleshooting.md": ("the review checks stay on under it",),
        "site/content/docs/ledger-and-controller.md": ("but not the review checks",),
        "skills/optimax/references/policy.md": ("it does not turn off the review checks: only `optimax_guard=0` does",),
        "README.md": ("the review checks stay on under it",),
        "skills/optimax/references/calculator.md": ("except that the review checks below honour only `optimax_guard=0`",),
    }
    KILL_SWITCH_STALE = (
        "it also stops [team sync](team-sync.md) and the dispatch guard",
        "for sync and for the dispatch guard and the `stop` hook",
        "turns it off too",
        "both the dispatch guard and the `stop` hook turn off",
        "`optimax_guard=0` or `optimax_autoactivate=0` turns it off",
    )

    def test_the_kill_switch_keeps_the_review_check_exception_on_every_page(self):
        for path, needles in self.KILL_SWITCH_NEEDLES.items():
            text = self.document(path)
            for needle in needles:
                with self.subTest(path=path, needle=needle):
                    self.assertIn(needle, text)
            for stale in self.KILL_SWITCH_STALE:
                with self.subTest(path=path, stale=stale):
                    self.assertNotIn(stale, text)

    def test_the_codex_task_label_is_optional_in_the_readme_install_and_skill(self):
        # Item 6: the label after `ox_<12hex>` is optional, so the form is written `ox_<12hex>[_<label>]`.
        for path in ("README.md", "INSTALL.md", "skills/optimax/SKILL.md"):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("ox_<12hex>[_<label>]", text)
                self.assertNotIn("ox_<12hex>_<label>", text)

    def test_the_stack_line_is_one_distinct_line(self):
        # P1-C2R1-04: an identical repeat counts once, so the pages do not say "exactly one line".
        text = self.document("skills/review-ladder/SKILL.md")
        self.assertIn("one distinct line (an identical repeat counts once)", text)
        self.assertNotIn("exactly one line", text)

    def test_the_guard_reference_states_the_prompt_read_the_host_rule_and_the_receipt_window(self):
        text = self.document("skills/optimax/references/calculator.md")
        with self.subTest(contract="prompt read"):  # PX-C2R1-02
            self.assertIn("the first 2 mib", text)
            self.assertNotIn("256 kib", text)
        with self.subTest(contract="host"):  # P1-C2R1-03 / PX-C2R1-03
            self.assertIn("under `$codex_home` or `$claude_config_dir`", text)
        with self.subTest(contract="receipt window"):  # P1-C2R1-02
            self.assertIn("`--since` with the run's launch time minus one day", text)

    def test_a_wording_only_repair_after_the_final_review_needs_only_the_checks(self):
        # P5-C2R1-03: only a repair that changes behaviour (or a contract, config or acted-on text) needs a new final review.
        for path in ("skills/review-ladder/SKILL.md", "site/content/docs/review-ladder.md"):
            text = self.document(path)
            with self.subTest(path=path):
                self.assertIn("unless the repair is wording-only", text)
                self.assertIn("the full required checks are enough", text)

    def test_report_template_records_the_stack_line_of_each_pass(self):
        text = self.document("skills/review-ladder/references/report-template.md")
        for contract in ("stack line used", "per pass", "graph.json", "agentmemory=off"):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_marker_sections_of_the_optimax_pages_name_the_stack_line(self):
        for path in ("skills/optimax/SKILL.md", "skills/optimax/references/calculator.md",
                     "skills/optimax/references/platforms.md"):
            text = self.document(path)
            for contract in ("optimax-stack:", "agentmemory=off", "userpromptsubmit"):
                with self.subTest(path=path, contract=contract):
                    self.assertIn(contract, text)
        calculator = self.document("skills/optimax/references/calculator.md")
        for contract in ("graphify update <copy>", "codex hides the brief from hooks",
                         "a missing or unusable manifest", "bounded read of the transcript",
                         "fails open"):
            with self.subTest(contract=contract):
                self.assertIn(contract, calculator)

    # ---- Review modes: --fix-after-ladder (default) and --fix-per-rung
    def test_the_skill_names_both_modes_and_the_default(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "`--fix-after-ladder` (the default)",
            "`--fix-per-rung`",
            "with no mode flag, the mode is `--fix-after-ladder`",
            "both mode flags, or an unknown `--fix-` flag, block the launch until the user picks one mode",
            "record the mode in the contract and the report",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_the_core_points_at_the_modes_topic_file(self):
        raw = self.raw("skills/review-ladder/SKILL.md")
        self.assertIn("(references/sweep/modes.md)", open(ROOT / "skills/review-ladder/SKILL.md").read())
        self.assertIn("# Review modes", raw)

    def test_the_description_names_the_default_mode(self):
        match = re.search(r"^description: (.*)$", self.raw("skills/review-ladder/SKILL.md"), re.MULTILINE)
        self.assertIsNotNone(match, "SKILL.md has no description line")
        description = match.group(1).lower()
        self.assertIn("by default fixes after the whole ladder has reviewed", description)
        self.assertIn("`--fix-per-rung`", description)

    def test_fix_after_ladder_accumulates_known_issues_and_fixes_once_per_cycle(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "a cycle is one complete fresh pass at every rung, lowest to ceiling, then one fix batch",
            "triage each rung's findings before the next rung starts",
            "the next rung's briefs carry the known-issues list",
            "confirmed and unresolved findings with their ids, severity, location and trigger, and dismissed findings with the reason",
            "a reviewer does not report a known issue again unless it has new evidence",
            "no repair runs while a cycle is reviewing; the candidate stays unchanged from the lowest rung to the ceiling",
            "after the ceiling rung, the orchestrator fixes every confirmed finding of the cycle, s4 included, in one batch",
            "through bounded executors when optimax is enabled",
            "then the whole ladder runs again on the fixed candidate, from the lowest rung",
            "the sweep ends after a complete cycle with no confirmed blocking finding and no unresolved finding",
            "a cycle with an incomplete rung pass is incomplete, never clean",
            "an issue that survives two fix batches gets the root-cause rule",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_fix_after_ladder_reuses_the_clean_cycle_ceiling_pass_as_the_final_review_only_when_unchanged(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "the clean cycle's ceiling-rung pass is the final review when the candidate has not changed since that pass",
            "otherwise get a fresh final review at the highest contracted rung",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_fix_per_rung_keeps_the_two_clean_pass_state_machine(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "in `--fix-per-rung` mode, each rung's confirmed blocking findings are fixed before the rung repeats",
            "two consecutive complete clean passes",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_report_template_records_the_mode_and_the_cycles(self):
        text = self.document("skills/review-ladder/references/report-template.md")
        for contract in (
            "record the mode (`--fix-after-ladder` or `--fix-per-rung`)",
            "## cycles (`--fix-after-ladder`)",
            "| cycle | reviewed candidate | per rung: new / known ids | fix batch: ids fixed / commit | blocking ids open after the cycle |",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_codex_default_prompt_names_the_default_mode(self):
        text = (ROOT / "skills/review-ladder/agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn("--fix-after-ladder", text)
        self.assertIn("--fix-per-rung", text)

    def test_every_review_ladder_topic_file_ships_in_the_plugin(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("build_release_for_test", ROOT / "build_release.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        on_disk = {p.relative_to(ROOT / "skills/review-ladder").as_posix()
                   for p in (ROOT / "skills/review-ladder/references").rglob("*.md")}
        self.assertTrue({"references/sweep/modes.md"} <= on_disk, "modes.md topic file is missing")
        self.assertEqual(on_disk - set(builder.REVIEW_LADDER_FILES), set())

    # ---- Borrowed process rules (Dec 10 2026): recurring classes, failed launches, verify pass, cycle cap, dismissals
    def test_a_recurring_class_is_removed_at_its_source(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "when the same kind of finding is confirmed in two or more passes or cycles, remove the class at its source",
            "an automated check that fails on any instance",
            "reviewers tag such a finding `recurring: <class>`",
            "an instance found after the guard exists is a defect in the guard",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_a_rung_that_fails_to_launch_is_skipped_then_retried_once(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "after two failed launch attempts at the same rung",
            "mark the rung skipped and continue up the ladder",
            "retry each skipped rung once after the ceiling",
            "a skipped rung is never clean, never substituted",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_fix_after_ladder_verifies_the_fix_batch_before_the_next_cycle(self):
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "a fresh read-only verify pass checks each fixed id, resolved or open with evidence",
            "an open id goes back to the fix batch before the next cycle starts",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_fix_after_ladder_has_a_default_cycle_cap(self):
        self.assertIn("after five fix batches without a clean cycle, stop and report the open ids with file and line",
                      self.document("skills/review-ladder/SKILL.md"))

    def test_triage_names_the_reasons_that_never_dismiss_a_finding(self):
        self.assertIn("never dismiss a finding as advisory, doc-only, a nit, non-blocking, or clean for ladder purposes",
                      self.document("skills/review-ladder/SKILL.md"))

    # ---- Review-run tools (scripts/review_run.py) and the capture hook
    def test_the_skill_points_at_the_review_run_tools(self):
        raw = open(ROOT / "skills/review-ladder/SKILL.md", encoding="utf-8").read()
        self.assertIn("(references/sweep/run-tools.md)", raw)
        text = self.document("skills/review-ladder/SKILL.md")
        for contract in (
            "`review_run.py start`", "`review_run.py brief`", "`review_run.py triage`", "`review_run.py fix`",
            "`review_run.py status`", "`review_run.py signals`", "`review_run.py matrix`",
            "`review_run.py launch-failed`", "`review_run.py pause`", "`review_run.py guard`",
            "the end of every reviewer reply is one `<review-result>` json block",
            "progress comes from `status`, derived from captured results at one unchanged candidate fingerprint, "
            "never from the orchestrator's own claim",
            "the posttooluse hook captures a claude code reviewer's result when its brief carries the review marker "
            "and the `optimax-review-run:` line",
            "a manual capture (codex, pi or any host without the hook) is recorded as not hook-attested",
            "keep the run directory outside the candidate tree",
            "signals run as argv lists with no shell",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_site_pages_and_readme_describe_the_review_run_tools(self):
        # The site must not still say the ladder has no state store once review_run.py keeps a run directory.
        for path in ("site/content/docs/review-ladder.md", "site/content/help/review-ladder.md", "README.md"):
            text = self.document(path)
            for contract in ("review_run.py", "<review-result>", "posttooluse"):
                with self.subTest(path=path, contract=contract):
                    self.assertIn(contract, text)
        docs = self.document("site/content/docs/review-ladder.md")
        self.assertNotIn("there is no new state store", docs)
        for contract in ("never from the orchestrator's own claim", "not hook-attested",
                         "`review_run.py matrix`", "`review_run.py status`"):
            with self.subTest(contract=contract):
                self.assertIn(contract, docs)
        help_text = self.document("site/content/help/review-ladder.md")
        self.assertNotIn("until two complete clean passes at every rung", help_text)


if __name__ == "__main__":
    unittest.main()
