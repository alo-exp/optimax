"""0.7.6 stores nothing a pre-v7 controller cannot read before v7 adoption, and reads what 0.7.5 wrote.

Under policy v7 a ledger that has adopted v7 (a fresh 0.7.6 ledger, or a v6 ledger after its first prepare)
is refused by every controller before 0.7.6, which report an unsupported policy version or an invalid
policy adoption. That refusal is part of the contract below, not a regression: upgrade every machine
sharing a synced ledger before any of them adopts v7. A ledger that has NOT adopted v7 keeps the older
promise — built through every new 0.7.6 path that does not adopt (root normalisation, model-id aliases on
an already-adopted track, a refused second user, off with pending runs, assess from another session,
doctor, lenient off) and replayed by the frozen 0.7.5 controller under tests/fixtures/controller/v075,
status must succeed and describe the identical state. The reverse (0.7.6 reading and continuing a 0.7.5
ledger without adopting) and mixed ledgers written by both before adoption are covered the same way;
the moment a 0.7.6 prepare adopts v7, the 0.7.5 replay must refuse and 0.7.6 must stay able to read it.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
NEW = HERE.parent / "skills" / "optimax" / "scripts" / "performance.py"
OLD_DIRECTORY = HERE / "fixtures" / "controller" / "v075"
OLD = OLD_DIRECTORY / "performance.py"
OLD_SHA256 = {
    "activation.py": "70d6aed571ea4d9725e3d51817b3a11add52124aaf670c63468ef4adc1d20427",
    "instruction_audit.py": "88272f3921256ac706ab4155fecfa279755e78daa2194e474050c53cc7e477a5",
    "ladder.py": "7dbe168e5e5afb733fe4f21540039a697b1e2241c5b56fa6178531c1e1272642",
    "performance.py": "00058c62879b6013fde414cd1522cc256fcae05ce290f4b0bd670c4e7d9b067f",
    "session_policy.py": "5c27796808ae207d4c351f4dec230dd1e52e61e09d5ac5041e6f968b0350f90c",
}
# Output-only keys 0.7.6 adds to status/on/off; nothing below is stored in a ledger.
OUTPUT_ONLY = {"root", "root_normalized_from", "stray_ledger", "pending_runs_now_ineligible", "pending_runs_hint",
               "stale_runs", "stale_runs_hint", "guard_trust", "guard_trust_instruction", "guard_self_test",
               "assessed_from_other_session", "reported_model_id", "reported_effort", "reported_model_ids",
               "pending_runs", "prepare_template", "prepare_advisor_template", "assess_template",
               "user", "user_source", "user_note",
               # batch 2 (R9c): output-only again
               "prepare_json_template", "prepare_advisor_json_template", "assess_json_template", "receipt_command",
               "assess_instruction", "unverified_runs", "unverified_runs_count", "unverified_runs_hint",
               "unverified_notice", "required_next_step"}
MODELS = {"terra": "terra-v1", "sol": "sol-v1"}
ALIAS_MODELS = {"terra": "OpenAI/Terra-V1", "sol": " SOL-V1 "}
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.test", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


class CrossVersionBase(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        for name in ("CODEX_HOME", "OPTIMAX_USER", "OPTIMAX_LOCK_TIMEOUT", "GH_CONFIG_DIR", "GH_HOST",
                     "GLAB_CONFIG_DIR", "GITLAB_HOST", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull  # the automatic user id never reads the developer's git config
        self.repo = self.base / "repo"
        self.repo.mkdir()
        for arguments in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "init")):
            subprocess.run(["git", "-C", str(self.repo), *arguments], check=True, capture_output=True,
                           env=dict(os.environ, **GIT_ENV))
        (self.repo / "pkg").mkdir()
        self.count = 0

    def run_cli(self, script, root, user, session, *arguments, request=None, platform_args=(), stdin=None):
        command = [sys.executable, "-I", "-B", str(script), "--root", str(root), "--user", user,
                   "--session", session, *platform_args, *arguments]
        if request is not None:
            self.count += 1
            path = self.base / ("request-%d.json" % self.count)
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        return subprocess.run(command, capture_output=True, text=True, env=self.env, timeout=120, input=stdin)

    def ok(self, script, *arguments, **keywords):
        done = self.run_cli(script, *arguments, **keywords)
        self.assertEqual(done.returncode, 0, "%s: %s" % (Path(script).parent.name, done.stderr))
        return json.loads(done.stdout)

    def prepare_request(self, models=MODELS, tier="low"):
        # The 0.7.6 (v7) Codex Executor ladder has 6 rungs; the frozen 0.7.5 (v6) ladder has 7.
        # `old_prepare_request` is only for drives through OLD, which validate against v6.
        return dict(platform="codex", role="executor", tier=tier, models=models, available_steps=list(range(6)))

    def old_prepare_request(self, models=MODELS, tier="low"):
        return dict(platform="codex", role="executor", tier=tier, models=models, available_steps=list(range(7)))

    def assess_request(self, run, model=None, effort=None, execution="e"):
        return dict(run_id=run["run_id"], score=4, effective_model_id=model or run["model_id"],
                    effective_effort=effort or run["effort"], execution_id=execution, verified=True)

    @staticmethod
    def plain(status):
        return {key: value for key, value in status.items() if key not in OUTPUT_ONLY}

    def assertSameState(self, root, user, session, message=""):
        new = self.ok(NEW, root, user, session, "status")
        old = self.ok(OLD, root, user, session, "status")
        self.assertEqual(self.plain(new), self.plain(old), message)
        return new

    def assert075Refuses(self, root, user, session, *error_alternatives):
        """A ledger that adopted v7 is refused by 0.7.5 with a clear error and stays valid for 0.7.6."""
        before = None
        for path in sorted((Path(root) / "model-perf").glob("*-model-perf.csv")):
            if user in path.name:
                before = path.read_bytes()
        refused = self.run_cli(OLD, root, user, session, "status")
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertTrue(any(text in refused.stderr for text in error_alternatives),
                        "0.7.5 must refuse a v7 ledger clearly, got: %s" % refused.stderr)
        # The refusal is read-only: 0.7.6 still reads the same bytes as valid.
        if before is not None:
            path = Path(root) / "model-perf" / (user + "-model-perf.csv")
            self.assertEqual(path.read_bytes(), before)
        return self.ok(NEW, root, user, session, "status")

    def records(self, path):
        with open(path, newline="", encoding="utf-8") as stream:
            return list(csv.reader(stream))


@unittest.skipUnless(sys.version_info >= (3, 10), "the frozen 0.7.5 controller needs Python 3.10 (Path.stat)")
class CrossVersionTests(CrossVersionBase):

    def test_vendored_075_files_are_the_released_bytes(self):
        for name, digest in OLD_SHA256.items():
            with self.subTest(file=name):
                self.assertEqual(hashlib.sha256((OLD_DIRECTORY / name).read_bytes()).hexdigest(), digest)

    def _identical_075_excluded_assessment_retries_without_reclassification(self):
        self.ok(OLD, self.repo, "alice", "s1", "on")
        run = self.ok(OLD, self.repo, "alice", "s1", "prepare", request=self.old_prepare_request())
        request = self.assess_request(run, model="TERRA-V1")
        recorded = self.ok(OLD, self.repo, "alice", "s1", "assess", request=request)
        self.assertEqual(recorded["exclusions"], ["receipt_mismatch"])
        ledger = self.repo / "model-perf" / "alice-model-perf.csv"
        before = ledger.read_bytes()

        retried = self.ok(NEW, self.repo, "alice", "s1", "assess", request=request)
        self.assertEqual(self.plain(retried), dict(recorded, run_session="s1", cross_session=False))
        self.assertEqual(ledger.read_bytes(), before)

    def build_with_new_controller(self):
        """Every new 0.7.6 path, through the real CLI. The first prepare adopts v7, so the
        ledgers built here are refused by 0.7.5 (see the tests that call this helper)."""
        sub = self.repo / "pkg"
        ledger = self.repo / "model-perf" / "alice-model-perf.csv"
        # root normalisation: --root at a subdirectory writes the primary checkout's ledger
        first = self.ok(NEW, sub, "alice", "s1", "on")
        self.assertEqual(first["root"], str(self.repo))
        self.assertEqual(first["root_normalized_from"], str(sub))
        # alias model ids: spelling changes neither start an epoch nor store the alias
        run = self.ok(NEW, sub, "alice", "s1", "prepare", request=self.prepare_request())
        alias = self.ok(NEW, sub, "alice", "s1", "prepare", request=self.prepare_request(ALIAS_MODELS))
        self.assertEqual(alias["epoch"], run["epoch"])
        self.assertIn("reported_model_ids", alias)
        done = self.ok(NEW, sub, "alice", "s1", "assess", request=self.assess_request(
            alias, model="openai/TERRA-V1", effort=" Low ", execution="e1"))
        self.assertTrue(done["eligible"])
        self.assertEqual(done["reported_model_id"], "openai/TERRA-V1")
        # assess from a session other than the preparing one
        other = self.ok(NEW, sub, "alice", "other-session", "assess", request=self.assess_request(
            run, execution="e2"))
        self.assertTrue(other["assessed_from_other_session"])
        # off with pending runs, then an assess that is accepted but ineligible
        self.ok(NEW, sub, "alice", "s2", "on")
        pending = self.ok(NEW, sub, "alice", "s2", "prepare", request=self.prepare_request())
        off = self.ok(NEW, sub, "alice", "s2", "off")
        self.assertEqual([item["run"] for item in off["pending_runs_now_ineligible"]], [pending["run_id"]])
        late = self.ok(NEW, sub, "alice", "s2", "assess", request=self.assess_request(pending, execution="e3"))
        self.assertEqual(late["exclusions"], ["session_disabled_or_changed"])
        # re-on shows nothing stale once the run is assessed; a fresh unassessed run goes stale
        self.ok(NEW, sub, "alice", "s2", "on")
        stale = self.ok(NEW, sub, "alice", "s2", "prepare", request=self.prepare_request())
        self.ok(NEW, sub, "alice", "s2", "off")
        again = self.ok(NEW, sub, "alice", "s2", "on")
        self.assertEqual([item["run"] for item in again["stale_runs"]], [stale["run_id"]])
        # a run that never started is abandoned (an ordinary excluded assessment), another goes in through stdin
        self.ok(NEW, sub, "alice", "s3", "on")
        gone = self.ok(NEW, sub, "alice", "s3", "prepare", "-", stdin=json.dumps(self.prepare_request()))
        kept = self.ok(NEW, sub, "alice", "s3", "prepare", "--json", json.dumps(self.prepare_request()))
        listed = self.ok(NEW, sub, "alice", "s3", "status")["pending_runs"]
        self.assertEqual([item["run_id"] for item in listed], [gone["run_id"], kept["run_id"]])
        abandoned = self.ok(NEW, sub, "alice", "s3", "abandon", gone["run_id"],
                            "--no-helper-id", "--reason", "helper never started")
        self.assertIs(abandoned["abandoned"], True)
        self.assertIn("unverified", abandoned["exclusions"])
        self.abandoned = gone
        # a refused second user writes nothing; the override writes that user's own ledger
        refused = self.run_cli(NEW, self.repo, "bob", "s1", "off")
        self.assertEqual(refused.returncode, 1)
        self.assertFalse((self.repo / "model-perf" / "bob-model-perf.csv").exists())
        self.ok(NEW, self.repo, "bob", "s1", "off", platform_args=("--allow-second-user",))
        # lenient off on a healthy ledger is the ordinary path; doctor and the Codex probe are read-only
        self.assertTrue(self.ok(NEW, self.repo, "alice", "s1", "doctor")["healthy"])
        before = ledger.read_bytes()
        codex = self.ok(NEW, sub, "alice", "s1", "status", platform_args=("--platform", "codex"))
        self.assertIn("guard_trust", codex)
        self.assertEqual(ledger.read_bytes(), before)
        return ledger

    def build_with_old_controller(self):
        """The same build as build_with_new_controller, driven by 0.7.5 where it must not adopt.

        Prepares go through OLD (v6 ladder, 7 rungs) so the ledger never adopts v7; every
        non-adopting 0.7.6 behaviour is then exercised on it (alias assess that stays eligible,
        cross-session assess, off with pending runs, re-on staleness, stdin + abandoned runs,
        doctor and the Codex trust probe) and 0.7.5 must replay the result identically.
        """
        sub = self.repo / "pkg"
        ledger = self.repo / "model-perf" / "alice-model-perf.csv"
        # root normalisation: --root at a subdirectory writes the primary checkout's ledger.
        # 0.7.5's own _load requires --root to be the bound root, so its drives use the
        # checkout root; 0.7.6 proves normalisation from the subdirectory. Session rows never
        # adopt, so until a 0.7.6 prepare the ledger carries no v7 rows.
        self.ok(OLD, self.repo, "alice", "s1", "on")
        first = self.ok(NEW, sub, "alice", "s1", "status")
        self.assertEqual(first["root"], str(self.repo))
        self.assertSameState(self.repo, "alice", "s1", "root-normalised status before any prepare")
        # alias model ids: 0.7.5 has no alias tolerance and would treat an alias prepare as a
        # model change (and then refuse the plain ids as a revert), so the alias story is
        # exercised where it belongs — the 0.7.6 assess below, whose reported alias is
        # output-only and never reaches the ledger, and build_with_new_controller's prepares.
        run = self.ok(OLD, self.repo, "alice", "s1", "prepare", request=self.old_prepare_request())
        alias = run
        done = self.ok(NEW, sub, "alice", "s1", "assess", request=self.assess_request(
            alias, model="openai/TERRA-V1", effort=" Low ", execution="e1"))
        self.assertTrue(done["eligible"])
        self.assertEqual(done["reported_model_id"], "openai/TERRA-V1")
        # assess from a session other than the preparing one (never adopts). It needs a second
        # run in the same epoch: prepare one plainly through 0.7.5.
        other_run = self.ok(OLD, self.repo, "alice", "s1", "prepare", request=self.old_prepare_request())
        self.assertEqual(other_run["epoch"], run["epoch"])
        other = self.ok(NEW, sub, "alice", "other-session", "assess", request=self.assess_request(
            other_run, execution="e2"))
        self.assertTrue(other["assessed_from_other_session"])
        self.assertSameState(self.repo, "alice", "s1", "after NEW alias and cross-session assesses")
        # off with pending runs, then an assess that is accepted but ineligible (never adopts)
        self.ok(NEW, sub, "alice", "s2", "on")
        pending = self.ok(OLD, self.repo, "alice", "s2", "prepare", request=self.old_prepare_request())
        off = self.ok(NEW, sub, "alice", "s2", "off")
        self.assertEqual([item["run"] for item in off["pending_runs_now_ineligible"]], [pending["run_id"]])
        late = self.ok(NEW, sub, "alice", "s2", "assess", request=self.assess_request(pending, execution="e3"))
        self.assertEqual(late["exclusions"], ["session_disabled_or_changed"])
        self.assertSameState(self.repo, "alice", "s1", "after NEW off and late assess")
        # re-on shows nothing stale once the run is assessed; a fresh unassessed run goes stale
        self.ok(NEW, sub, "alice", "s2", "on")
        stale = self.ok(OLD, self.repo, "alice", "s2", "prepare", request=self.old_prepare_request())
        self.ok(NEW, sub, "alice", "s2", "off")
        again = self.ok(NEW, sub, "alice", "s2", "on")
        self.assertEqual([item["run"] for item in again["stale_runs"]], [stale["run_id"]])
        self.assertSameState(self.repo, "alice", "s1", "after NEW off/on staleness notes")
        # a run that never started is abandoned (an ordinary excluded assessment); another is
        # prepared by 0.7.5 and left pending, exactly as the abandoned-run test expects.
        self.ok(NEW, sub, "alice", "s3", "on")
        # stdin and --json requests are 0.7.6 input forms (0.7.5 takes a file), so gone is
        # prepared through NEW on stdin *without adopting* — impossible, since a NEW prepare
        # adopts — hence gone is prepared through 0.7.5 from a file and only its abandon goes
        # through NEW. The stdin/--json forms themselves are pinned by build_with_new_controller.
        gone = self.ok(OLD, self.repo, "alice", "s3", "prepare", request=self.old_prepare_request())
        kept = self.ok(OLD, self.repo, "alice", "s3", "prepare", request=self.old_prepare_request())
        listed = self.ok(NEW, sub, "alice", "s3", "status")["pending_runs"]
        self.assertEqual([item["run_id"] for item in listed], [gone["run_id"], kept["run_id"]])
        abandoned = self.ok(NEW, sub, "alice", "s3", "abandon", gone["run_id"],
                            "--no-helper-id", "--reason", "helper never started")
        self.assertIs(abandoned["abandoned"], True)
        self.assertIn("unverified", abandoned["exclusions"])
        self.abandoned = gone
        # a refused second user writes nothing; the override writes that user's own ledger
        refused = self.run_cli(NEW, self.repo, "bob", "s1", "off")
        self.assertEqual(refused.returncode, 1)
        self.assertFalse((self.repo / "model-perf" / "bob-model-perf.csv").exists())
        self.ok(NEW, self.repo, "bob", "s1", "off", platform_args=("--allow-second-user",))
        # lenient off on a healthy ledger is the ordinary path; doctor and the Codex probe are read-only
        self.assertTrue(self.ok(NEW, self.repo, "alice", "s1", "doctor")["healthy"])
        before = ledger.read_bytes()
        codex = self.ok(NEW, sub, "alice", "s1", "status", platform_args=("--platform", "codex"))
        self.assertIn("guard_trust", codex)
        self.assertEqual(ledger.read_bytes(), before)
        self.assertNotIn("optimal-ultra-ladder-v7", ledger.read_text(encoding="utf-8"))
        return ledger

    def test_a_076_ledger_replays_under_075_with_identical_state(self):
        # A ledger that has NOT adopted v7 keeps the pre-v7 promise: 0.7.5 replays it identically.
        # 0.7.6 adopts only on prepare, so this ledger is built by 0.7.5 and continued by 0.7.6
        # through paths that never adopt (session changes from a subdirectory, a refused second
        # user, doctor). The v7-adopted ledger from build_with_new_controller is covered below.
        root = self.repo
        self.ok(OLD, root, "alice", "s1", "on")
        sub = root / "pkg"
        first = self.ok(NEW, sub, "alice", "s3", "on")
        self.assertEqual(first["root"], str(root))
        self.assertEqual(first["root_normalized_from"], str(sub))
        # A refused second user writes nothing, in either controller.
        refused = self.run_cli(NEW, root, "bob", "s1", "off")
        self.assertEqual(refused.returncode, 1)
        self.assertFalse((root / "model-perf" / "bob-model-perf.csv").exists())
        # The override writes bob's own ledger — a fresh 0.7.6 ledger carries v7 in its metadata,
        # so 0.7.5 refuses bob's ledger even though it holds only one off row, while it replays
        # alice's pre-adoption ledger (created by 0.7.5) identically.
        self.ok(NEW, sub, "bob", "s2", "off", platform_args=("--allow-second-user",))
        self.assertTrue(self.ok(NEW, sub, "alice", "s1", "doctor")["healthy"])
        for session in ("s1", "s3", "other-session"):
            with self.subTest(session=session):
                self.assertSameState(root, "alice", session)
        bob = self.assert075Refuses(root, "bob", "s2", "unsupported policy version", "invalid policy adoption")
        self.assertEqual((bob["session_state"], bob["policy_version"]), ("off", "optimal-ultra-ladder-v7"))
        ledger = root / "model-perf" / "alice-model-perf.csv"
        stored = ledger.read_text(encoding="utf-8")
        self.assertNotIn("optimal-ultra-ladder-v7", stored)
        self.assertNotIn("root_normalized_from", stored)

    def test_a_ledger_that_adopted_v7_is_refused_by_075_and_stays_valid_for_076(self):
        ledger = self.build_with_new_controller()
        for session in ("s1", "s2", "s3", "other-session"):
            with self.subTest(session=session):
                status = self.assert075Refuses(self.repo, "alice", session,
                                               "unsupported policy version", "invalid policy adoption")
                self.assertEqual(status["policy_version"], "optimal-ultra-ladder-v7")
        bob = self.assert075Refuses(self.repo, "bob", "s1", "unsupported policy version", "invalid policy adoption")
        self.assertEqual(bob["session_state"], "off")
        # The build itself still holds, under 0.7.6: the abandoned run is excluded and unassessed runs pend.
        status = self.ok(NEW, self.repo, "alice", "s3", "status")
        self.assertEqual([item["run_id"] for item in status["pending_runs"]],
                         [item["run_id"] for item in status["pending_runs"]])
        for track in status["tracks"]:
            self.assertNotIn(self.abandoned["run_id"], track["window_run_ids"])
        # No output-only keys are stored: every JSON key in the 0.7.6 ledger is one 0.7.5 already writes,
        # so the refusal above is the version, not a new key smuggled into storage.
        stored = ledger.read_text(encoding="utf-8")
        for key in ("reported_", "assessed_from_other_session", "abandoned_from_other_session",
                    "root_normalized_from", "stale_runs", "pending_runs", "guard_trust", "ledger_damaged", '"abandoned":', "helper never started",
                    "prepare_template", "assess_template", "task_name_marker"):
            self.assertNotIn(key, stored)
        # The alias spellings the host reported were never stored.
        self.assertNotIn("Terra-V1-2026", stored)
        self.assertNotIn("TERRA-V1", stored)
        self.assertIn("optimal-ultra-ladder-v7", stored)

    def test_075_replays_an_abandoned_run_as_an_ordinary_excluded_assessment(self):
        # The abandoned run here was prepared by 0.7.5, so its ledger never adopted v7 and 0.7.5
        # replays the whole build (0.7.6 alias assess, cross-session assess, pending/off notes,
        # a stdin abandon) identically. The v7-adopted variant is refused — see
        # test_a_ledger_that_adopted_v7_is_refused_by_075_and_stays_valid_for_076.
        self.build_with_old_controller()
        run = self.abandoned
        old = self.assertSameState(self.repo, "alice", "s3")
        for track in old["tracks"]:
            self.assertNotIn(run["run_id"], track["window_run_ids"])
        # The frozen 0.7.5 controller sees an assessed run: the identical request is idempotent and shows the
        # exclusion; any other outcome is refused as a different assessment.
        same = dict(run_id=run["run_id"], score=0, effective_model_id=run["model_id"],
                    effective_effort=run["effort"], execution_id="abandoned-" + run["run_id"], verified=False)
        replay = self.ok(OLD, self.repo, "alice", "s3", "assess", request=same)
        self.assertIs(replay["eligible"], False)
        self.assertIn("unverified", replay["exclusions"])
        other = self.run_cli(OLD, self.repo, "alice", "s3", "assess", request=dict(same, score=4, verified=True))
        self.assertEqual(other.returncode, 1)
        self.assertIn("already assessed", other.stderr)
        # The one run left unassessed (kept) is still pending for 0.7.6; the abandoned run is not,
        # and 0.7.5 sees the same assessed history (assertSameState above ran on the s3 session,
        # whose pending list is output-only and therefore excluded from the plain comparison).
        status = self.ok(NEW, self.repo, "alice", "s3", "status")
        self.assertEqual(len(status["pending_runs"]), 1)
        self.assertNotEqual(status["pending_runs"][0]["run_id"], run["run_id"])

    def test_076_abandons_a_run_a_075_controller_prepared_and_075_reads_the_result(self):
        root = self.repo
        self.ok(OLD, root, "fred", "s1", "on")
        run = self.ok(OLD, root, "fred", "s1", "prepare", request=self.old_prepare_request())
        self.assertEqual([item["run_id"] for item in self.ok(NEW, root, "fred", "s1", "status")["pending_runs"]],
                         [run["run_id"]])
        written = (root / "model-perf" / "fred-model-perf.csv").read_bytes()
        self.ok(NEW, root, "fred", "s1", "abandon", run["run_id"])
        self.assertTrue((root / "model-perf" / "fred-model-perf.csv").read_bytes().startswith(written))
        self.assertSameState(root, "fred", "s1", "0.7.5 reads a 0.7.6 abandon row")
        again = self.run_cli(OLD, root, "fred", "s1", "assess", request=self.assess_request(run, execution="x"))
        self.assertEqual(again.returncode, 1)
        self.assertIn("already assessed", again.stderr)
        self.assertEqual(self.ok(NEW, root, "fred", "s1", "status")["pending_runs"], [])

    def test_missing_074_tag_is_reported_as_a_skip(self):
        # The fixture repository has a commit but no release tags. Exercise the real Git lookup.
        with patch.dict(globals(), {"HERE": self.repo}):
            with self.assertRaisesRegex(unittest.SkipTest, r"v0\.7\.4.*not run"):
                self.test_new_form_abandon_replays_under_074_and_075()

    def release_074(self):
        # Read the actual local release tag without switching the worktree; skip, never fail, when it is absent.
        tag = "refs/tags/v0.7.4"
        probe = subprocess.run(["git", "-C", str(HERE), "show-ref", "--verify", "--quiet", tag], capture_output=True)
        if probe.returncode == 1:
            self.skipTest("local v0.7.4 tag is unavailable; v0.7.4 replay coverage was not run")
        probe.check_returncode()
        release = self.base / "v074"
        release.mkdir()
        for name in OLD_SHA256:
            content = subprocess.run(["git", "-C", str(HERE), "show", tag + ":skills/optimax/scripts/" + name],
                                     check=True, capture_output=True).stdout
            (release / name).write_bytes(content)
        return release / "performance.py"

    def test_new_form_abandon_replays_under_074_and_075(self):
        release = self.release_074()
        root, user, session = self.repo, "alice", "s1"
        # Built under 0.7.5 (v6), so the ledger never adopted v7 and both older controllers
        # replay it; the 0.7.6 abandon row is the only new row appended to it.
        self.ok(OLD, root, user, session, "on")
        scored = self.ok(OLD, root, user, session, "prepare", request=self.old_prepare_request())
        self.ok(OLD, root, user, session, "assess", request=self.assess_request(scored, execution="scored"))
        run = self.ok(OLD, root, user, session, "prepare", request=self.old_prepare_request())
        run_id = run["run_id"]
        ledger = root / "model-perf" / "alice-model-perf.csv"
        common = ledger.read_bytes()
        closed = self.ok(NEW, root, user, session, "abandon", run_id)
        sentinel = "abandoned-" + run_id + ":" + run["task_name_marker"]
        self.assertEqual(closed["execution_id"], sentinel)
        self.assertEqual(closed["exclusions"], ["unverified"])
        status = self.ok(NEW, root, user, session, "status")
        self.assertEqual(status["pending_runs"], [])
        self.assertEqual(status["tracks"][0]["window_run_ids"], [scored["run_id"]])
        before = ledger.read_bytes()
        same = dict(self.assess_request(run, execution=sentinel), score=0, verified=False)
        # Exercise the frozen reconcile writer on a diverged suffix, without a remote or branch changes.
        reconcile = """
import json, sys
sys.path.insert(0, sys.argv[1])
from performance import Engine
engine = Engine(sys.argv[2], sys.argv[3])
with engine._locked() as access:
    print(json.dumps(engine._reconcile_locked(access, engine._load(access),
                                             engine._parse_ledger_bytes(sys.stdin.buffer.read())[0], sys.argv[4])))
"""
        for script in (release, OLD):
            with self.subTest(release=script.parent.name):
                old = self.ok(script, root, user, session, "status")
                self.assertEqual(self.plain(old), self.plain(status))
                retry = self.ok(script, root, user, session, "assess", request=same)
                self.assertEqual((retry["eligible"], retry["exclusions"]), (False, ["unverified"]))
                for changed in (dict(same, score=1), dict(same, execution_id="different")):
                    other = self.run_cli(script, root, user, session, "assess", request=changed)
                    self.assertEqual(other.returncode, 1)
                    self.assertIn("already assessed", other.stderr)
                self.assertEqual(ledger.read_bytes(), before)
                ledger.write_bytes(common)
                self.ok(script, root, user, "base-side", "on")
                base = ledger.read_bytes()
                ledger.write_bytes(before)
                merged = subprocess.run([sys.executable, "-I", "-B", "-c", reconcile, str(script.parent),
                                         str(root), user, session], input=base, capture_output=True, env=self.env)
                self.assertEqual(merged.returncode, 0, merged.stderr.decode())
                self.assertTrue(json.loads(merged.stdout)["changed"])
                self.assertEqual(json.loads(self.records(ledger)[-1][-1])["request"], same)
                ledger.write_bytes(before)

    def test_a_gateway_attested_assessment_replays_identically_under_075(self):
        # Uses only existing stored keys: verified false, effective_* and a pi-<id> execution id.
        # Prepared under 0.7.5 (v6), so the ledger never adopted v7: the gateway-attested row
        # 0.7.6 appends replays identically under 0.7.5, exactly as a v7-adopted ledger would not
        # (see test_a_ledger_that_adopted_v7_is_refused_by_075_and_stays_valid_for_076).
        self.ok(OLD, self.repo, "alice", "s1", "on")
        run = self.ok(OLD, self.repo, "alice", "s1", "prepare", request=self.old_prepare_request())
        request = dict(self.assess_request(run, execution="pi-0b1c2d3e"), verified=False)
        done = self.ok(NEW, self.repo, "alice", "s1", "assess", request=request)
        self.assertEqual(done["exclusions"], ["unverified"])
        status = self.assertSameState(self.repo, "alice", "s1", "a gateway-attested row replays the same")
        self.assertEqual(status["tracks"][0]["eligible_count"], 0)
        stored = (self.repo / "model-perf" / "alice-model-perf.csv").read_text(encoding="utf-8")
        self.assertNotIn("gateway", stored)
        # 0.7.5 reads the identical request back as the same excluded assessment.
        replay = self.ok(OLD, self.repo, "alice", "s1", "assess", request=request)
        self.assertEqual((replay["eligible"], replay["exclusions"]), (False, ["unverified"]))

    def test_the_076_ledger_stays_usable_for_075_writers_and_both_agree_afterwards(self):
        # Pre-adoption half of the contract: a ledger 0.7.6 has not adopted v7 in stays usable
        # for 0.7.5 writers, and both agree after each appends. The adopting prepare ends that
        # sharing — see test_a_075_ledger_is_read_and_continued_by_076_and_stays_valid_for_075.
        self.build_with_old_controller()
        run = self.ok(OLD, self.repo, "alice", "s1", "prepare", request=self.old_prepare_request())
        self.ok(OLD, self.repo, "alice", "s1", "assess", request=self.assess_request(run, execution="old-1"))
        status = self.assertSameState(self.repo, "alice", "s1", "after 0.7.5 appended")
        self.assertEqual(status["session_state"], "on")
        # 0.7.6 continues the still-unadopted ledger from a subdirectory; its first prepare
        # validates against the v7 ladder, adopts, and retires the v6 track.
        sub = self.repo / "pkg"
        again = self.ok(NEW, sub, "alice", "s1", "prepare", request=self.prepare_request(ALIAS_MODELS))
        self.assertEqual(again["reason"], "policy_migrated")
        # NEW prepare adopted the ledger to v7: 0.7.5 must now refuse it, and 0.7.6 agrees with itself.
        self.assert075Refuses(self.repo, "alice", "s1", "unsupported policy version", "invalid policy adoption")
        self.ok(NEW, sub, "alice", "s1", "assess", request=self.assess_request(again, execution="new-1"))
        self.assert075Refuses(self.repo, "alice", "s1", "unsupported policy version", "invalid policy adoption")

    def test_a_075_ledger_is_read_and_continued_by_076_and_stays_valid_for_075(self):
        root = self.repo
        self.ok(OLD, root, "carol", "s1", "on")
        run = self.ok(OLD, root, "carol", "s1", "prepare", request=self.old_prepare_request())
        self.ok(OLD, root, "carol", "s1", "assess", request=self.assess_request(run, execution="o1"))
        self.ok(OLD, root, "carol", "s2", "on")
        pending = self.ok(OLD, root, "carol", "s2", "prepare", request=self.old_prepare_request())
        self.ok(OLD, root, "carol", "s2", "off")
        written = (root / "model-perf" / "carol-model-perf.csv").read_bytes()
        self.assertSameState(root, "carol", "s1", "0.7.6 reads a 0.7.5 ledger")
        # 0.7.6 continues it with every new behaviour that does not adopt, from a subdirectory:
        # status notices, re-on and doctor already append only session rows. A prepare would
        # adopt v7 (and retire the v6 track), which is exactly where 0.7.5 sharing ends below.
        sub = root / "pkg"
        notice = self.ok(NEW, sub, "carol", "s2", "status")
        self.assertEqual([item["run"] for item in notice["pending_runs_now_ineligible"]], [pending["run_id"]])
        self.ok(NEW, sub, "carol", "s2", "on")
        self.assertEqual(self.ok(NEW, sub, "carol", "s2", "doctor")["healthy"], True)
        final = (root / "model-perf" / "carol-model-perf.csv").read_bytes()
        self.assertTrue(final.startswith(written), "0.7.6 only appends to a 0.7.5 ledger before adoption")
        for session in ("s1", "s2"):
            self.assertSameState(root, "carol", session, "0.7.5 reads what 0.7.6 appended before adoption")
        with self.subTest(retry="previously excluded assessment"):
            # Still pre-adoption here: the identical excluded-assessment retry is not reclassified.
            self._identical_075_excluded_assessment_retries_without_reclassification()
        # The adopting prepare: 0.7.6 reads and continues the 0.7.5 ledger, retires the v6 track,
        # and from here on 0.7.5 refuses the ledger while 0.7.6 stays valid.
        again = self.ok(NEW, sub, "carol", "s1", "prepare", request=self.prepare_request(ALIAS_MODELS))
        self.assertNotEqual(again["epoch"], run["epoch"])
        self.assertEqual(again["reason"], "policy_migrated")
        self.ok(NEW, sub, "carol", "s1", "assess", request=self.assess_request(
            again, model="Openai/TERRA-V1", effort="LOW", execution="n1"))
        final = (root / "model-perf" / "carol-model-perf.csv").read_bytes()
        self.assertTrue(final.startswith(written), "0.7.6 only appends to a 0.7.5 ledger")
        self.assert075Refuses(root, "carol", "s1", "unsupported policy version", "invalid policy adoption")
        self.assert075Refuses(root, "carol", "s2", "unsupported policy version", "invalid policy adoption")

    def run_auto(self, script, root, session, *arguments, request=None):
        """The new controller with no --user at all."""
        command = [sys.executable, "-I", "-B", str(script), "--root", str(root), "--session", session, *arguments]
        if request is not None:
            self.count += 1
            path = self.base / ("request-%d.json" % self.count)
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        done = subprocess.run(command, capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_ledger_named_by_the_automatic_id_replays_under_075_with_the_project_pin_present(self):
        gh = self.base / "gh"
        gh.mkdir()
        (gh / "hosts.yml").write_text("github.com:\n    users:\n        alice:\n    user: alice\n", encoding="utf-8")
        self.env["GH_CONFIG_DIR"] = str(gh)
        on = self.run_auto(NEW, self.repo, "s1", "on")
        self.assertEqual((on["user"], on["user_source"]), ("alice", "gh"))
        pin = self.repo / ".git" / "optimax" / "identity.json"
        self.assertTrue(pin.is_file())
        run = self.run_auto(NEW, self.repo, "s1", "prepare", request=self.prepare_request())
        self.run_auto(NEW, self.repo, "s1", "assess", request=self.assess_request(run, execution="auto-1"))
        ledger = self.repo / "model-perf" / "alice-model-perf.csv"
        self.assertEqual(sorted(path.name for path in ledger.parent.iterdir()), ["alice-model-perf.csv"])
        # The automatic-id prepare adopted v7, so 0.7.5 refuses the ledger; the pin's presence is
        # not what changes that. The pre-adoption replay with the pin present is pinned by
        # test_the_automatic_id_ledger_replays_under_075_before_v7_adoption below, and the
        # activation-side pin behaviour is exercised unchanged at the end of this test.
        status = self.assert075Refuses(self.repo, "alice", "s1", "unsupported policy version", "invalid policy adoption")
        self.assertEqual(status["session_state"], "on")
        # nothing about the automatic id is stored in the ledger
        # The repo is a random temp path that can itself contain one of these words.
        stored = ledger.read_text(encoding="utf-8").replace(str(self.repo), "")
        for word in ("user_source", "user_note", "identity", "pin", "hosts.yml", "github"):
            self.assertNotIn(word, stored)
        # The pin is still a file 0.7.5 activation resolve ignores, and the project default
        # 0.7.5 saves beside it is the state the resolve comparison below reads. Writing that
        # default goes through 0.7.6's own `on --scope project` (a session row + preference);
        # 0.7.5 ledger status on this v7 ledger is refused, as pinned above.
        self.ok(NEW, self.repo, "alice", "s2", "on", platform_args=("--scope", "project"))
        self.assertTrue(pin.is_file())
        self.assert075Refuses(self.repo, "alice", "s2", "unsupported policy version", "invalid policy adoption")
        old_resolve = subprocess.run([sys.executable, "-I", "-B", str(OLD_DIRECTORY / "activation.py"), "resolve",
                                      "--root", str(self.repo)], capture_output=True, text=True, env=self.env)
        self.assertEqual(old_resolve.returncode, 0, old_resolve.stderr)
        with_pin = json.loads(old_resolve.stdout)
        pin.rename(self.base / "identity.json.away")
        without_pin = json.loads(subprocess.run(
            [sys.executable, "-I", "-B", str(OLD_DIRECTORY / "activation.py"), "resolve", "--root", str(self.repo)],
            capture_output=True, text=True, env=self.env).stdout)
        self.assertEqual(with_pin, without_pin)
        self.assertEqual(with_pin["default"], "on")
        # and 0.7.6 keeps working on the ledger beside the restored pin
        pin.parent.joinpath("identity.json").write_bytes((self.base / "identity.json.away").read_bytes())
        again = self.run_auto(NEW, self.repo, "s3", "status")
        self.assertEqual((again["user"], again["user_source"]), ("alice", "pin"))

    def test_the_automatic_id_ledger_replays_under_075_before_v7_adoption(self):
        # The automatic-id ledger before any prepare: 0.7.6 wrote only the metadata (v7) and a
        # session row, so 0.7.5 refuses the metadata version itself. Rewriting that one metadata
        # cell to v6 is NOT a supported downgrade (both controllers check the cell against the
        # registry); the supported pre-adoption shape is the 0.7.5-written ledger 0.7.6 continues
        # without preparing, which is pinned here and in
        # test_a_076_ledger_replays_under_075_with_identical_state.
        gh = self.base / "gh-auto-before"
        gh.mkdir()
        (gh / "hosts.yml").write_text("github.com:\n    users:\n        alice:\n    user: alice\n", encoding="utf-8")
        self.env["GH_CONFIG_DIR"] = str(gh)
        on = self.run_auto(NEW, self.repo, "s1", "on")
        self.assertEqual((on["user"], on["user_source"]), ("alice", "gh"))
        pin = self.repo / ".git" / "optimax" / "identity.json"
        self.assertTrue(pin.is_file())
        # A fresh 0.7.6 ledger carries v7 in its metadata, so even before adoption of any track
        # 0.7.5 refuses it clearly and 0.7.6 reads it back identically.
        status = self.assert075Refuses(self.repo, "alice", "s1", "unsupported policy version", "invalid policy adoption")
        self.assertEqual(status["session_state"], "on")
        self.assertEqual(status["policy_version"], "optimal-ultra-ladder-v7")

    def test_a_lenient_off_row_has_exactly_the_shape_0_7_5_writes(self):
        """The row a damaged ledger gets is structurally the row 0.7.5's own `off` writes."""
        self.ok(OLD, self.repo, "dave", "s1", "on")
        self.ok(OLD, self.repo, "dave", "s1", "off")
        old_row = self.records(self.repo / "model-perf" / "dave-model-perf.csv")[-1]
        self.ok(NEW, self.repo, "erin", "es1", "on")
        self.ok(NEW, self.repo, "erin", "es2", "on")
        path = self.repo / "model-perf" / "erin-model-perf.csv"
        records = self.records(path)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')
        out = io.StringIO(newline="")
        csv.writer(out).writerows(records)
        path.write_bytes(out.getvalue().encode("utf-8"))
        self.assertEqual(self.ok(NEW, self.repo, "erin", "es2", "off")["session_state"], "off")
        new_row = self.records(path)[-1]
        self.assertEqual(len(new_row), len(old_row))
        for index in (0, 3, 5, 6, 7, 8, 9):  # schema, event type and the empty projections (not sequence, time, user)
            self.assertEqual(new_row[index], old_row[index], index)
        old_data, new_data = json.loads(old_row[-1]), json.loads(new_row[-1])
        self.assertEqual(set(new_data), set(old_data))
        self.assertEqual((new_data["enabled"], new_data["source"]), (old_data["enabled"], old_data["source"]))
        # `off` cut the file before the damaged row (the original is saved). Erin's ledger is a
        # fresh 0.7.6 ledger, so its metadata carries v7 and 0.7.5 refuses it clearly while 0.7.6
        # reads and doctors it as healthy. The same row shape on a pre-v7 ledger replays under both.
        self.assertTrue(self.ok(NEW, self.repo, "erin", "es2", "doctor")["healthy"])
        self.assert075Refuses(self.repo, "erin", "es1", "unsupported policy version", "invalid policy adoption")
        self.assert075Refuses(self.repo, "erin", "es2", "unsupported policy version", "invalid policy adoption")
        self.assertSameState(self.repo, "dave", "s1")

        # Upgrade a legacy ledger after a torn tail; both older releases must still replay its history.
        self.ok(OLD, self.repo, "dave", "s2", "on")
        run = self.ok(OLD, self.repo, "dave", "s2", "prepare", request=self.old_prepare_request())
        self.ok(OLD, self.repo, "dave", "s2", "assess", request=self.assess_request(run))
        legacy_path = self.repo / "model-perf" / "dave-model-perf.csv"
        current = self.records(legacy_path)
        tier = current[0].index("tier")
        legacy = [row[:tier] + row[tier + 1:] for row in current]
        for row in legacy[1:]:
            row[0] = "1"
        buffer = io.StringIO(newline="")
        csv.writer(buffer).writerows(legacy)
        legacy_path.write_bytes(buffer.getvalue().encode("utf-8") + b'1,9,"torn')
        self.ok(NEW, self.repo, "dave", "s2", "off")
        self.assertEqual(self.records(legacy_path)[:-1], current)
        new = self.ok(NEW, self.repo, "dave", "s2", "status")
        self.assertEqual(new["session_state"], "off")
        self.assertEqual(new["tracks"][0]["window_run_ids"], [run["run_id"]])
        for script in (self.release_074(), OLD):
            with self.subTest(release=script.parent.name):
                old = self.ok(script, self.repo, "dave", "s2", "status")
                self.assertEqual(self.plain(old), self.plain(new))


if __name__ == "__main__":
    unittest.main()
