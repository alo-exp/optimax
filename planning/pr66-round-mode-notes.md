# PR 66 handoff notes: review-ladder round mode (paused 2026-12-14 03:15Z)

Working notes for whoever resumes PR 66 (Claude or Codex). Delete this file in the last commit before merge.

## Goal
Make round mode the default of `/optimax:review-ladder` (`$review-ladder` on Codex). Round mode follows Shafqat's ladder-review rules. The old two-clean-passes-per-rung flow becomes an opt-in "per-rung mode".
PR: https://github.com/alo-exp/optimax/pull/66 (draft). It is assigned to shafqatevo; GitHub refused the review request because the PR author is the same account. Shafqat's review is not required (2026-12-14).

## State at pause
- Branch: `claude/project-thread-iny6r9`, head `db7521c` plus this notes commit. Base: `claude/c34-int` (0.7.6 integration), forked at `ca3bed2`.
- `claude/c34-int` is now at `18b60e9`, 7 commits ahead of the fork point, all `planning/` backlog commits. GitHub reports the PR mergeable and clean.
- `main` is at `b99b1fd`, which is 0.7.5. 0.7.6 has NOT landed yet.
- Commits on the branch:
  - `7e61a14`: tests first, the red step. 125 failures in test_review_contracts, test_doc_commands and test_optimax_packaging, all missing-text or missing-file assertions.
  - `6738f57`: the skill, references, docs and build change (green).
  - `170ef81`: moves a misplaced packaging test into the class that has its fixture. Its first red was an AttributeError; it was re-verified red for the intended reason, then green.
  - `db7521c`: `DocEditPinTests` pins README, CHANGELOG, releasing (38 files), docs/next backlog and glossary edits. Red against the 7e61a14 docs (5 tests, 35 assertion failures), green on head.
- Checks: full suite 3,403 OK (30 skipped) at 170ef81, run in the cloud container on Python 3.13. At db7521c, test_review_contracts plus test_doc_commands pass (324) and test_optimax_packaging passes. Site `npm test` 152/152. GitHub Pages build check green. No test CI ran: neither `main` nor `c34-int` has `tests.yml`; tests run only on `ci/verify-*` branches.

## Files changed
- `skills/review-ladder/SKILL.md`:
  - new description and a "Modes" paragraph;
  - "Round mode" section with rules 1-9 and a "Delivery" section;
  - partition, brief and carry-forward text adjusted.
- `skills/review-ladder/references/per-rung-mode.md` (new): the old flow, verbatim.
- `skills/review-ladder/references/report-template.md`: a per-round by per-rung table with S1/S2/S3/S4 counts.
- `build_release.py`: ships `per-rung-mode.md`.
- Site pages:
  - `site/content/docs/review-ladder.md`: round mode, plus a `## Per-rung mode` section that holds the old text;
  - `site/content/help/review-ladder.md`;
  - `site/content/help/glossary.md`;
  - `site/content/docs/releasing.md`;
  - `site/content/docs/testing-and-verification.md`: counts 3,408.
- Other docs: `README.md`, `CHANGELOG.md` (bullet in the 0.7.6 section, see below), `docs/next/workflow-layer-backlog.md`.
- Tests:
  - `tests/test_review_contracts.py`: RoundModeContractTests, DocEditPinTests, re-pointed old-flow tests;
  - `tests/test_doc_commands.py`;
  - `tests/test_optimax_packaging.py`.
- The PR description maps each of the 9 rules to its text and tests.

## Decisions (with source)
- Ship after 0.7.6, as a stacked PR: decision card, Shafqat, 2026-12-12.
- Run the ladder review after 0.7.6 lands, on the retargeted candidate: decision card, Shafqat, 2026-12-14.
- Rule 8 reading (the Orchestrator's, stated in the PR): product text never names Ember, freehand or free-first. The skill reads the governing user or project ladder, and that ladder's first rung is the floor. Off-host lanes run `receipt.py pi-preflight` and stay report-only.
- Advisor advice A1-A9 (keep per-rung mode as a reference file, N=3 top full-scope rungs, the unproven path, the in-scope and out-of-scope deferral split): see the project file `ladder-default-mode/plan.md`.
- Models (Shafqat, 2026-12-14 03:10Z): ladder rungs keep their usual models (Ember 1.1 Max floor, then the Claude high ladder through Pi). ALL other work (triage, Advisor, fix lanes, executors) uses only Ember 1.1 Max via Pi on the Mac (`omniroute/free-first`, thinking max, `--freehand`).
- Strict TDD with zero gaps, docs included. Every PR gets the round-mode ladder before merge.

## Pickup steps (in order)
1. Check whether 0.7.6 is on main: `git fetch origin main claude/c34-int && git merge-base --is-ancestor origin/claude/c34-int origin/main`. Until it is, do nothing on PR 66.
2. When it is: check out `claude/project-thread-iny6r9` and merge `origin/main` (no rebase or force-push).
3. Changelog, test first. Add a test that the round-mode bullet sits in the 0.7.7 section and not in 0.7.6, and watch it fail. Then move the bullet. `DocEditPinTests.test_changelog_0_7_6_bullet_*` and the S6 phrases in test_doc_commands near line 1016 read the newest section, so update those tests first. The newest CHANGELOG section must match the manifest version, so coordinate with 0.7.7 release prep: only the 0.7.7 release prep bumps the version.
4. Retarget the PR to main: `gh api -X PATCH repos/alo-exp/optimax/pulls/66 -f base=main`. Remove the "merge only after 0.7.6" banner from the body.
5. Run the full review ladder in round mode on that candidate, on the Mac:
   - Use the tooling in `~/projects/optimax/live-test-076/c4run/ladder6`, and copy the launchers; never edit ones in use.
   - Rungs: Ember 1.1 Max, then Sonnet High > Opus Medium > Opus High > Fable Medium > Opus XHigh > Fable High (Claude high ladder).
   - Triage after each rung, on Ember 1.1 Max. Write deferred and could-do-later items to `planning/backlog.md`.
   - One fix round on Ember 1.1 Max, strict TDD. Then a new candidate with green checks; push a `ci/verify-*` branch for GitHub CI.
   - Rerun: lower rungs review the diff plus a regression check, and the top 3 rungs review full scope.
   - Repeat until no accepted S1, S2 or S3. Report counts by severity.
6. Delete this notes file (TDD rule: it is process notes, not product). Run the full suite on GitHub CI, mark the PR ready, and merge once checks are green.
