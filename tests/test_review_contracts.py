"""Packaged instruction-contract regressions; these do not prove host compliance."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import re
import unittest

import test_doc_commands  # ChangelogDocTests().section() reads the newest CHANGELOG section


ROOT = Path(__file__).resolve().parents[1]


class ReviewContractTests(unittest.TestCase):
    def assertIn(self, member, container, msg=None):
        self.assertTrue(member in container, msg or f"Missing contract: {member}")

    def assertNotIn(self, member, container, msg=None):
        self.assertTrue(member not in container, msg or f"Conflicting contract: {member}")

    def document(self, path):
        return re.sub(r"\s+", " ", self.raw(path)).lower()

    def raw(self, path):
        self.assertTrue((ROOT / path).is_file(), f"Missing file: {path}")
        return (ROOT / path).read_text(encoding="utf-8")

    def per_rung_section(self, path):
        """Whitespace-normalised lowercase text of the page's `## Per-rung mode` section ('' when absent)."""
        match = re.search(r"(?ms)^## Per-rung mode[ \t]*$.*?(?=^## |\Z)", self.raw(path))
        return re.sub(r"\s+", " ", match.group(0)).lower() if match else ""

    def outside_per_rung_section(self, path):
        """The page without its `## Per-rung mode` section: the default-mode text."""
        raw = re.sub(r"(?ms)^## Per-rung mode[ \t]*$.*?(?=^## |\Z)", "", self.raw(path))
        return re.sub(r"\s+", " ", raw).lower()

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
            for label in ("S1 Critical", "S2 High", "S3 Medium", "S4 Low"):
                with self.subTest(path=path, label=label):
                    self.assertIn(label, raw)

    def test_blocking_finding_term_lives_in_per_rung_mode(self):
        # Round mode stops on "no accepted S1, S2 or S3"; the "blocking finding" term belongs to per-rung mode.
        for path, text in (("skills/review-ladder/references/per-rung-mode.md",
                            self.document("skills/review-ladder/references/per-rung-mode.md")),
                           ("site/content/docs/review-ladder.md (per-rung section)",
                            self.per_rung_section("site/content/docs/review-ladder.md"))):
            with self.subTest(path=path):
                self.assertIn("a blocking finding (a confirmed s1, s2 or s3)", text)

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
        # The old two-clean-pass flow is now opt-in per-rung mode: its text lives in the reference file and in the
        # docs page's "Per-rung mode" section.
        for path, text in (("skills/review-ladder/references/per-rung-mode.md",
                            self.document("skills/review-ladder/references/per-rung-mode.md")),
                           ("site/content/docs/review-ladder.md",
                            self.per_rung_section("site/content/docs/review-ladder.md"))):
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
                     "site/content/help/review-ladder.md", "skills/review-ladder/references/per-rung-mode.md"):
            text = self.document(path)
            for old in (
                "a pass containing an accepted fix is not clean",
                "a pass that contains an accepted fix is not clean",
                "if any finding is confirmed, repair and verify it",
            ):
                with self.subTest(path=path, old=old):
                    self.assertNotIn(old, text)

    def test_skill_description_states_the_round_default(self):
        match = re.search(r"^description: (.*)$", self.raw("skills/review-ladder/SKILL.md"), re.MULTILINE)
        self.assertIsNotNone(match, "SKILL.md has no description line")
        description = match.group(1).lower()
        self.assertIn("every rung from lowest to highest", description)
        self.assertIn("no fixes between rungs", description)
        self.assertNotIn("two complete clean passes per rung", description)

    def test_per_rung_report_columns_and_streak_note_live_in_per_rung_mode(self):
        report = self.document("skills/review-ladder/references/per-rung-mode.md")
        for contract in (
            "unique confirmed ids (blocking / s4) / closed / deferred",
            "a blocking finding (a confirmed s1, s2 or s3) resets the clean streak to 0/2 "
            "and blocks a clean pass; only s4 does not",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, report)

    def test_report_template_keeps_the_severity_attribution_and_points_to_per_rung_mode(self):
        report = self.document("skills/review-ladder/references/report-template.md")
        for contract in (
            "the finder's severity and the triage severity",
            "downgrade reason",
            "per-rung-mode.md",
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
            "every accepted in-scope finding is fixed or explicitly deferred by you",
            "per-rung mode",
        ):
            with self.subTest(path="help", contract=contract):
                self.assertIn(contract, help_page)

    def test_glossary_defines_round_and_unproven_and_marks_the_per_rung_terms(self):
        rows = {}
        for line in self.raw("site/content/help/glossary.md").splitlines():
            if line.startswith("| "):
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                rows[cells[0].lower()] = line.lower()
        for term in ("round", "unproven"):
            with self.subTest(term=term):
                self.assertIn(term, rows, f"glossary has no | {term} | row")
        self.assertIn("from lowest to highest", rows.get("round", ""))
        self.assertIn("next rung", rows.get("unproven", ""))
        for term in ("clean pass", "clean streak"):
            with self.subTest(term=term):
                self.assertIn("per-rung mode", rows.get(term, ""))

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
        # The separate extra final review belongs to per-rung mode; round mode's closing S4 batch pins the same
        # wording-only rule in RoundModeContractTests.
        for path, text in (("skills/review-ladder/references/per-rung-mode.md",
                            self.document("skills/review-ladder/references/per-rung-mode.md")),
                           ("site/content/docs/review-ladder.md",
                            self.per_rung_section("site/content/docs/review-ladder.md"))):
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


class RoundModeContractTests(unittest.TestCase):
    """Round mode is the default of the review-ladder skill; the old two-clean-pass flow is opt-in per-rung mode.

    PINNED PHRASES (implementers: copy these exactly; the checks are lowercase and whitespace-normalised, so case and
    line breaks do not matter, but backticks, hyphens, commas and slashes do). Markdown emphasis inside a phrase breaks it.

    skills/review-ladder/SKILL.md (default text):
      mode:      "round mode is the default" | "per-rung mode is opt-in" | "only when the user names it"
                 | link "](references/per-rung-mode.md)"
      rule 1:    "every rung from lowest to highest" | "no fixes between rungs" | "all lenses"
                 | "security, correctness, tests, docs/ux" | "never skip a rung or stop early"
      rule 2:    "triage after each rung" | "accept, revise severity, reject with a one-line reason"
                 | "medium and above need evidence" | "a repro, a failing test or an exact code path"
                 | "marked unproven and carried to the next rung" | "an unproven finding is unresolved at the top rung"
      rule 3:    "out-of-scope findings are deferred and never fixed in this review"
                 | "`planning/backlog.md` when present" | "could do later"
                 | "the orchestrator cannot defer an in-scope finding on its own"
                 | "every accepted in-scope finding is fixed or explicitly deferred by the user"
                 | "out-of-scope findings are logged with a reason"
      rule 4:    "the triaged, de-duplicated list, including rejections and deferrals"
                 | "hunts only for what is not already reported or rejected"
      rule 5:    "one fix round after the top rung" | "a new candidate with green required checks"
      rule 6:    "rerun the whole ladder" | "lower rungs review the changed files plus a regression check"
                 | "the top n rungs review the full scope" | "n is recorded in the contract" | "n defaults to 3"
                 | "all rungs when the ladder has 3 rungs or fewer" | "authorized extra rungs count as top rungs"
                 | "the report states n"
                 | "changed files are the diff from the previous to the new candidate plus their graphify callers"
                 | "the regression check re-verifies each fixed id and its callers"
                 | "carry rejections and deferrals forward" | "reopen only with new evidence"
      rule 7:    "stop when a full round leaves no accepted s1, s2 or s3" | "closing s4 batch"
                 | "accepted in-scope s4 findings are fixed in the round's fix round" | "wording-only"
                 | "the full required checks are enough" | "the top rung reviews the diff"
                 | "starts a new full round" | "the last round's top rung" | "no separate extra final review"
      rule 8:    "the governing user or project ladder" | "is read, never written" | "its first rung is the floor"
                 | "otherwise the host's optimax executor ladder" | "`receipt.py pi-preflight`" | "off-host lane"
                 | "exit 7 blocks the rung" | "never learning-eligible"
                 | "the marker, stack-line and `userpromptsubmit` checks do not see an off-host run"
      rule 9:    "every update and the report give counts by severity (s1 / s2 / s3 / s4)"
                 | "reported, accepted, rejected, deferred, unproven, fixed"
      description line: "every rung from lowest to highest" | "no fixes between rungs"

    skills/review-ladder/references/report-template.md:
      "| round | rung: requested / verified effective model and effort |"
      "| reported | accepted | rejected | deferred | unproven | fixed |" | "s1 / s2 / s3 / s4"
      "the number of full-scope top rungs (n)" | "per-rung-mode.md"
      (plus the kept "the finder's severity and the triage severity" and "downgrade reason")

    skills/review-ladder/references/per-rung-mode.md: the old flow verbatim (see the re-pointed tests above), including
      "unique confirmed ids (blocking / s4) / closed / deferred" and the streak note.

    site/content/docs/review-ladder.md (text outside "## Per-rung mode"):
      "round mode" | "every rung from lowest to highest" | "no fixes between rungs"
      | "security, correctness, tests, docs/ux" | "triage after each rung" | "unproven"
      | "`planning/backlog.md` when present" | "could do later" | "one fix round after the top rung"
      | "rerun the whole ladder" | "the top n rungs review the full scope"
      | "stop when a full round leaves no accepted s1, s2 or s3" | "the governing user or project ladder"
      | "`receipt.py pi-preflight`" | "counts by severity"
      and a "## Per-rung mode" section that names "skills/review-ladder/references/per-rung-mode.md".

    site/content/help/review-ladder.md:
      "round mode" | "every rung from lowest to highest" | "no fixes between rungs" | "reject with a one-line reason"
      | "unproven" | "could do later" | "one fix round after the top rung" | "rerun the whole ladder"
      | "no accepted s1, s2 or s3" | "counts by severity" | "per-rung mode"
      | "every accepted in-scope finding is fixed or explicitly deferred by you"

    site/content/help/glossary.md: rows "| Round |" (mentions "from lowest to highest") and "| Unproven |" (mentions
      "next rung"); the "| Clean pass |" and "| Clean streak |" rows mention "per-rung mode".

    Absent from SKILL.md: "two complete clean passes per rung", "an ordinary fix does not restart the entire ladder",
      "complementary defect classes", "every complete pass must cover the entire contracted scope",
      "previous dispositions never exempt", "an additional final review, not a substitute".
    Absent from the default text of the docs page: "two complete clean passes", "two-clean-pass state machine",
      "an ordinary fix does not restart the whole ladder", "complementary defect classes".
    Absent from the help page: "two complete clean passes", "needs two clean passes per rung".
    Absent from SKILL.md, per-rung-mode.md and both site pages: the word "ember", "freehand", "free-first".
    """

    SKILL = "skills/review-ladder/SKILL.md"
    TEMPLATE = "skills/review-ladder/references/report-template.md"
    PER_RUNG = "skills/review-ladder/references/per-rung-mode.md"
    DOCS = "site/content/docs/review-ladder.md"
    HELP = "site/content/help/review-ladder.md"

    def assertHas(self, member, container, label=""):
        self.assertTrue(member in container, f"Missing contract{label}: {member}")

    def raw(self, path):
        self.assertTrue((ROOT / path).is_file(), f"Missing file: {path}")
        return (ROOT / path).read_text(encoding="utf-8")

    def document(self, path):
        return re.sub(r"\s+", " ", self.raw(path)).lower()

    def outside_per_rung_section(self, path):
        raw = re.sub(r"(?ms)^## Per-rung mode[ \t]*$.*?(?=^## |\Z)", "", self.raw(path))
        return re.sub(r"\s+", " ", raw).lower()

    def check(self, text, phrases, label):
        for phrase in phrases:
            with self.subTest(file=label, phrase=phrase):
                self.assertHas(phrase, text, f" in {label}")

    # ---- the default mode and the opt-in per-rung mode
    def test_round_mode_is_the_default_and_per_rung_mode_is_opt_in(self):
        text = self.document(self.SKILL)
        self.check(text, ("round mode is the default", "per-rung mode is opt-in", "only when the user names it",
                          "](references/per-rung-mode.md)"), self.SKILL)
        for path in (self.DOCS, self.HELP):
            self.check(self.outside_per_rung_section(path), ("round mode", "per-rung mode"), path)

    def test_skill_links_the_per_rung_reference_and_the_file_exists(self):
        self.assertTrue((ROOT / self.PER_RUNG).is_file(), f"Missing file: {self.PER_RUNG}")
        text = self.raw(self.SKILL)
        links = re.findall(r"\]\((references/[^)#\s]+)(?:#[^)]*)?\)", text)
        self.assertIn("references/per-rung-mode.md", links, "SKILL.md must link references/per-rung-mode.md")
        for link in links:
            with self.subTest(link=link):
                self.assertTrue((ROOT / "skills/review-ladder" / link).is_file(), f"Broken link: {link}")

    def test_docs_page_has_a_per_rung_mode_section_that_names_the_reference(self):
        raw = self.raw(self.DOCS)
        self.assertTrue(re.search(r"(?m)^## Per-rung mode[ \t]*$", raw), "docs page has no '## Per-rung mode' section")
        section = re.search(r"(?ms)^## Per-rung mode[ \t]*$.*?(?=^## |\Z)", raw).group(0).lower()
        self.assertHas("skills/review-ladder/references/per-rung-mode.md", section, " in the docs per-rung section")

    # ---- rule 1: every rung, lowest to highest, no repairs between rungs, all lenses, never skip
    def test_rule_1_each_round_runs_every_rung_lowest_to_highest_with_no_fixes_between(self):
        self.check(self.document(self.SKILL), (
            "every rung from lowest to highest", "no fixes between rungs", "all lenses",
            "security, correctness, tests, docs/ux", "never skip a rung or stop early"), self.SKILL)
        for path in (self.DOCS, self.HELP):
            self.check(self.outside_per_rung_section(path),
                       ("every rung from lowest to highest", "no fixes between rungs"), path)
        self.check(self.outside_per_rung_section(self.DOCS), ("security, correctness, tests, docs/ux",), self.DOCS)

    # ---- rule 2: triage after each rung; evidence from Medium up; unproven
    def test_rule_2_triage_after_each_rung_accepts_revises_or_rejects_with_a_reason(self):
        self.check(self.document(self.SKILL), (
            "triage after each rung", "accept, revise severity, reject with a one-line reason"), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS), ("triage after each rung",), self.DOCS)
        self.check(self.outside_per_rung_section(self.HELP), ("reject with a one-line reason",), self.HELP)

    def test_rule_2_medium_and_above_need_evidence_and_unproven_findings_move_up(self):
        self.check(self.document(self.SKILL), (
            "medium and above need evidence", "a repro, a failing test or an exact code path",
            "marked unproven and carried to the next rung", "an unproven finding is unresolved at the top rung"),
            self.SKILL)
        for path in (self.DOCS, self.HELP):
            self.check(self.outside_per_rung_section(path), ("unproven",), path)

    # ---- rule 3: scope, deferral, backlog
    def test_rule_3_out_of_scope_findings_are_deferred_never_fixed_and_logged(self):
        self.check(self.document(self.SKILL), (
            "out-of-scope findings are deferred and never fixed in this review",
            "`planning/backlog.md` when present", "could do later",
            "out-of-scope findings are logged with a reason"), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS),
                   ("`planning/backlog.md` when present", "could do later"), self.DOCS)
        self.check(self.outside_per_rung_section(self.HELP), ("could do later",), self.HELP)

    def test_rule_3_the_orchestrator_cannot_defer_an_in_scope_finding_on_its_own(self):
        self.check(self.document(self.SKILL), (
            "the orchestrator cannot defer an in-scope finding on its own",
            "every accepted in-scope finding is fixed or explicitly deferred by the user"), self.SKILL)
        self.check(self.outside_per_rung_section(self.HELP),
                   ("every accepted in-scope finding is fixed or explicitly deferred by you",), self.HELP)

    # ---- rule 4: the next rung's brief
    def test_rule_4_the_next_rung_gets_the_triaged_list_and_hunts_only_for_the_rest(self):
        self.check(self.document(self.SKILL), (
            "the triaged, de-duplicated list, including rejections and deferrals",
            "hunts only for what is not already reported or rejected"), self.SKILL)

    # ---- rule 5: one fix round after the top rung
    def test_rule_5_one_fix_round_after_the_top_rung_with_a_new_candidate_and_green_checks(self):
        self.check(self.document(self.SKILL), (
            "one fix round after the top rung", "a new candidate with green required checks"), self.SKILL)
        for path in (self.DOCS, self.HELP):
            self.check(self.outside_per_rung_section(path), ("one fix round after the top rung",), path)

    # ---- rule 6: rerun the whole ladder with a scoped lower tier
    def test_rule_6_the_rerun_is_scoped_by_rung_with_n_full_scope_top_rungs(self):
        self.check(self.document(self.SKILL), (
            "rerun the whole ladder", "lower rungs review the changed files plus a regression check",
            "the top n rungs review the full scope", "n is recorded in the contract", "n defaults to 3",
            "all rungs when the ladder has 3 rungs or fewer", "authorized extra rungs count as top rungs",
            "the report states n"), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS),
                   ("rerun the whole ladder", "the top n rungs review the full scope"), self.DOCS)
        self.check(self.outside_per_rung_section(self.HELP), ("rerun the whole ladder",), self.HELP)

    def test_rule_6_defines_changed_files_and_the_regression_check(self):
        self.check(self.document(self.SKILL), (
            "changed files are the diff from the previous to the new candidate plus their graphify callers",
            "the regression check re-verifies each fixed id and its callers"), self.SKILL)

    def test_rule_6_rejections_and_deferrals_carry_forward_until_new_evidence(self):
        self.check(self.document(self.SKILL), (
            "carry rejections and deferrals forward", "reopen only with new evidence"), self.SKILL)

    # ---- rule 7: stop condition, closing S4 batch, final review
    def test_rule_7_the_review_stops_when_a_full_round_leaves_no_accepted_s1_s2_or_s3(self):
        self.check(self.document(self.SKILL),
                   ("stop when a full round leaves no accepted s1, s2 or s3",), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS),
                   ("stop when a full round leaves no accepted s1, s2 or s3",), self.DOCS)
        self.check(self.outside_per_rung_section(self.HELP), ("no accepted s1, s2 or s3",), self.HELP)

    def test_rule_7_accepted_s4_findings_are_fixed_in_the_fix_round_or_a_closing_batch(self):
        self.check(self.document(self.SKILL), (
            "accepted in-scope s4 findings are fixed in the round's fix round", "closing s4 batch",
            "wording-only", "the full required checks are enough", "the top rung reviews the diff",
            "starts a new full round"), self.SKILL)

    def test_rule_7_the_final_review_is_the_last_rounds_top_rung(self):
        self.check(self.document(self.SKILL), (
            "the last round's top rung", "no separate extra final review"), self.SKILL)

    # ---- rule 8: the ladder, the floor, off-host lanes
    def test_rule_8_the_governing_ladder_is_read_never_written_and_its_first_rung_is_the_floor(self):
        self.check(self.document(self.SKILL), (
            "the governing user or project ladder", "is read, never written", "its first rung is the floor",
            "otherwise the host's optimax executor ladder"), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS), ("the governing user or project ladder",), self.DOCS)

    def test_rule_8_off_host_lanes_run_pi_preflight_and_stay_report_only(self):
        self.check(self.document(self.SKILL), (
            "`receipt.py pi-preflight`", "off-host lane", "exit 7 blocks the rung", "report-only",
            "never learning-eligible", "no upward substitution",
            "the marker, stack-line and `userpromptsubmit` checks do not see an off-host run"), self.SKILL)
        self.check(self.outside_per_rung_section(self.DOCS), ("`receipt.py pi-preflight`",), self.DOCS)

    # ---- rule 9: counts by severity
    def test_rule_9_updates_and_the_report_give_counts_by_severity(self):
        self.check(self.document(self.SKILL), (
            "every update and the report give counts by severity (s1 / s2 / s3 / s4)",
            "reported, accepted, rejected, deferred, unproven, fixed"), self.SKILL)
        for path in (self.DOCS, self.HELP):
            self.check(self.outside_per_rung_section(path), ("counts by severity",), path)

    def test_rule_9_the_report_template_has_a_per_round_per_rung_severity_table(self):
        self.check(self.document(self.TEMPLATE), (
            "| round | rung: requested / verified effective model and effort |",
            "| reported | accepted | rejected | deferred | unproven | fixed |",
            "s1 / s2 / s3 / s4", "the number of full-scope top rungs (n)", "per-rung-mode.md"), self.TEMPLATE)

    # ---- the description line
    def test_description_names_the_round_default(self):
        match = re.search(r"^description: (.*)$", self.raw(self.SKILL), re.MULTILINE)
        self.assertIsNotNone(match, "SKILL.md has no description line")
        self.check(match.group(1).lower(), ("every rung from lowest to highest", "no fixes between rungs"),
                   "the SKILL.md description")

    # ---- absences (the default text must not carry the old flow or personal setup names)
    def test_the_default_skill_text_drops_the_old_per_rung_flow(self):
        text = self.document(self.SKILL)
        for old in ("two complete clean passes per rung", "an ordinary fix does not restart the entire ladder",
                    "complementary defect classes", "every complete pass must cover the entire contracted scope",
                    "previous dispositions never exempt",
                    "an additional final review, not a substitute"):
            with self.subTest(old=old):
                self.assertNotIn(old, text)

    def test_the_default_site_text_drops_the_old_per_rung_flow(self):
        docs = self.outside_per_rung_section(self.DOCS)
        for old in ("two complete clean passes", "two-clean-pass state machine",
                    "an ordinary fix does not restart the whole ladder", "complementary defect classes"):
            with self.subTest(path=self.DOCS, old=old):
                self.assertNotIn(old, docs)
        help_text = self.document(self.HELP)
        for old in ("two complete clean passes", "needs two clean passes per rung"):
            with self.subTest(path=self.HELP, old=old):
                self.assertNotIn(old, help_text)

    def test_no_personal_setup_names_in_the_review_ladder_product_text(self):
        # Rule 8 / A2: Ember, Pi freehand and free-first are one user's setup, not product text.
        for path in (self.SKILL, self.PER_RUNG, self.DOCS, self.HELP):
            text = self.document(path)
            for pattern in (r"\bember\b", r"freehand", r"free-first"):
                with self.subTest(path=path, pattern=pattern):
                    self.assertIsNone(re.search(pattern, text), f"{path} must not mention {pattern}")


class DocEditPinTests(unittest.TestCase):
    """Pins the doc edits of commit 6738f57 that no other test covers: round mode is the default, per-rung mode is opt-in.

    PINNED PHRASES (lowercase, whitespace-normalised; backticks, hyphens, commas and slashes count):
      README.md: "review ladder runs in round mode by default" | "each round reviews at every rung from lowest to highest"
                 | "with no fixes between rungs" | "triages each finding after its rung" | "name per-rung mode to opt in"
                 | "two clean passes per rung" | "](skills/review-ladder/references/per-rung-mode.md)"
      CHANGELOG.md (newest section): "review ladder now runs in round mode by default" | "a rerun of the whole ladder"
                 | "a stop when a full round leaves no accepted s1, s2 or s3" | "used only when you name it"
                 | "ships as `references/per-rung-mode.md`"
      site/content/docs/releasing.md: "it holds 38 files in this checkout:"
      docs/next/workflow-layer-backlog.md: "round mode is the default: each round runs every rung from lowest to highest"
                 | "rounds repeat until a full round leaves no accepted s1, s2 or s3" | "defaults to round mode"
                 | "per-rung mode (a fixed sweep with two clean passes per rung) is opt-in"
      site/content/help/glossary.md: the Per-rung mode, Finding and Blocking finding rows (see the tests).

    ABSENT (replaced wording): "it holds 37 files in this checkout"; "- the clean-pass rule uses the skill's severity scale"
      (old CHANGELOG bullet); "a fixed sweep through every executor rung, two clean passes per rung" and "runs a fixed
      sweep through every executor rung with two clean passes each" (old backlog wording); the old Finding row
      "marked confirmed, dismissed or unresolved |" and the old Blocking finding row ending "until it is repaired |".
    """

    README = "README.md"
    CHANGELOG_SECTION = "the newest CHANGELOG section"
    RELEASING = "site/content/docs/releasing.md"
    BACKLOG = "docs/next/workflow-layer-backlog.md"
    GLOSSARY = "site/content/help/glossary.md"

    def raw(self, path):
        self.assertTrue((ROOT / path).is_file(), f"Missing file: {path}")
        return (ROOT / path).read_text(encoding="utf-8")

    def document(self, path):
        return re.sub(r"\s+", " ", self.raw(path)).lower()

    def row(self, path, term):
        """The whitespace-normalised lowercase glossary-style table row whose first cell is `term` ('' when absent)."""
        match = re.search(r"(?m)^\| " + re.escape(term) + r" \|.*$", self.raw(path))
        return re.sub(r"\s+", " ", match.group(0)).lower() if match else ""

    def check(self, text, phrases, label):
        for phrase in phrases:
            with self.subTest(file=label, phrase=phrase):
                self.assertTrue(phrase in text, f"Missing doc edit in {label}: {phrase}")

    def absent(self, text, old, label):
        with self.subTest(file=label, old=old):
            self.assertTrue(old not in text, f"Replaced wording still present in {label}: {old}")

    def test_readme_review_ladder_paragraph_makes_round_mode_the_default(self):
        self.check(self.document(self.README), (
            "review ladder runs in round mode by default",
            "each round reviews at every rung from lowest to highest",
            "with no fixes between rungs",
            "triages each finding after its rung",
            "makes one fix round for the accepted in-scope findings",
            "reruns the ladder until a full round leaves no accepted s1, s2 or s3",
            "name per-rung mode to opt in to the older flow of two clean passes per rung",
            "](skills/review-ladder/references/per-rung-mode.md)",
        ), self.README)
        self.assertTrue((ROOT / "skills/review-ladder/references/per-rung-mode.md").is_file(),
                        "the README per-rung link target is missing")

    def test_changelog_0_7_6_bullet_makes_round_mode_the_default_and_names_per_rung_mode(self):
        text = re.sub(r"\s+", " ", test_doc_commands.ChangelogDocTests().section()).lower()
        self.check(text, (
            "review ladder now runs in round mode by default",
            "every rung from lowest to highest with no fixes between rungs",
            "one fix round after the top rung",
            "a rerun of the whole ladder",
            "a stop when a full round leaves no accepted s1, s2 or s3",
            "the old flow of two clean passes per rung is opt-in per-rung mode",
            "used only when you name it",
            "ships as `references/per-rung-mode.md`",
        ), self.CHANGELOG_SECTION)
        self.absent(text, "- the clean-pass rule uses the skill's severity scale", self.CHANGELOG_SECTION)

    def test_releasing_page_counts_the_38_file_archive(self):
        text = self.document(self.RELEASING)
        self.check(text, ("it holds 38 files in this checkout:",), self.RELEASING)
        self.absent(text, "it holds 37 files in this checkout", self.RELEASING)

    def test_backlog_review_ladder_passages_make_round_mode_the_default(self):
        text = self.document(self.BACKLOG)
        self.check(text, (
            "round mode is the default: each round runs every rung from lowest to highest",
            "rounds repeat until a full round leaves no accepted s1, s2 or s3",
            "per-rung mode (two clean passes per rung) is opt-in",
            "the shipped `skills/review-ladder/` defaults to round mode",
            "per-rung mode (a fixed sweep with two clean passes per rung) is opt-in",
        ), self.BACKLOG)
        self.absent(text, "a fixed sweep through every executor rung, two clean passes per rung", self.BACKLOG)
        self.absent(text, "runs a fixed sweep through every executor rung with two clean passes each", self.BACKLOG)

    def test_glossary_per_rung_finding_and_blocking_rows_follow_round_mode(self):
        self.check(self.row(self.GLOSSARY, "Per-rung mode"), (
            "the opt-in older flow, used only when you name it",
            "two clean passes at each rung before moving to the next",
        ), "the glossary Per-rung mode row")
        self.check(self.row(self.GLOSSARY, "Finding"), (
            "marked accepted, rejected, deferred, unproven or fixed",
            "(confirmed, dismissed or unresolved in per-rung mode)",
        ), "the glossary Finding row")
        self.check(self.row(self.GLOSSARY, "Blocking finding"), (
            "in per-rung mode it stops a pass from being clean until it is repaired",
            "in round mode, an accepted s1, s2 or s3 plays that role",
        ), "the glossary Blocking finding row")
        glossary = self.document(self.GLOSSARY)
        self.absent(glossary, "| finding | a reported issue, tracked with a stable id and marked confirmed, dismissed or unresolved |",
                    self.GLOSSARY)
        self.absent(glossary, "| blocking finding | a confirmed s1, s2 or s3 finding. it stops a pass from being clean until it is repaired |",
                    self.GLOSSARY)


if __name__ == "__main__":
    unittest.main()
