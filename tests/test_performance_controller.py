"""0.7.6 controller behaviour: root normalisation, user selection, damaged ledgers, lock timeout,
model-id canonicalisation, assess/off notices and the Codex guard-trust probe.

Everything here is input canonicalisation, refusals or command output: no new stored ledger keys
(tests/test_performance_crossversion.py replays the results with the frozen 0.7.5 controller).
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import ast
import csv
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/optimax/scripts"))
import activation
import dispatch_guard
import ladder
import performance
from performance import Engine

SCRIPT = Path(__file__).resolve().parents[1] / "skills/optimax/scripts" / "performance.py"
CODEX_MODELS = {"terra": "terra-v1", "sol": "sol-v1"}
CLAUDE_MODELS = {"haiku": "haiku-v1", "sonnet": "sonnet-v1", "opus": "opus-v1", "fable": "fable-v1"}
GIT_ENV = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.test", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def fixture_git_env():
    # Git's own list includes all repository, index and object selectors.
    names = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
                           check=True).stdout.splitlines()
    return {key: value for key, value in os.environ.items() if key.upper() not in names}


def git(directory, *arguments):
    done = subprocess.run(["git", "-C", str(directory), *arguments], capture_output=True, text=True,
                          env=dict(fixture_git_env(), **GIT_ENV))
    if done.returncode:
        raise AssertionError("git %s failed: %s" % (" ".join(arguments), done.stderr))
    return done.stdout


class ControllerCase(unittest.TestCase):
    """Temporary base directory, an isolated HOME and a CLI runner."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        home_env = patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        home_env.start()
        self.addCleanup(home_env.stop)
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        for name in ("CODEX_HOME", "OPTIMAX_USER", "OPTIMAX_LOCK_TIMEOUT"):
            self.env.pop(name, None)
        # The automatic user id reads the gh/glab configuration and `git config --global`: never the developer's.
        for name in ("GH_CONFIG_DIR", "GH_HOST", "GLAB_CONFIG_DIR", "GITLAB_HOST", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull

    def test_git_fixture_ignores_inherited_repository_selectors(self):
        if not shutil.which("git"):
            self.skipTest("requires git")
        import test_performance
        a = self.repo("foreign")
        (a / "staged").write_text("sentinel", encoding="utf-8")
        git(a, "add", "staged")
        head = git(a, "rev-parse", "HEAD")
        index = (a / ".git/index").read_bytes()
        selectors = {"GIT_DIR": str(a / ".git"), "GIT_WORK_TREE": str(a),
                     "GIT_INDEX_FILE": str(a / ".git/index"),
                     "GIT_OBJECT_DIRECTORY": str(a / ".git/objects")}
        with patch.dict(os.environ, selectors):
            b = self.repo("target")
            c = self.base / "other"
            c.mkdir()
            test_performance.git(c, "init", "-q")
            test_performance.git(c, "commit", "-q", "--allow-empty", "-m", "init")
        self.assertTrue((b / ".git/HEAD").is_file())
        self.assertTrue((c / ".git/HEAD").is_file())
        self.assertEqual(git(a, "rev-parse", "HEAD"), head)
        self.assertEqual((a / ".git/index").read_bytes(), index)

    def repo(self, name="repo"):
        path = self.base / name
        path.mkdir()
        git(path, "init", "-q")
        git(path, "commit", "-q", "--allow-empty", "-m", "init")
        return path

    def cli(self, root, user, session, *arguments, request=None, env=None, timeout=60, python=None, stdin=None):
        command = [python or sys.executable, "-I", "-B", str(SCRIPT), "--root", str(root), "--user", user,
                   "--session", session, *arguments]
        if request is not None:
            path = self.base / ("request-%d.json" % time.monotonic_ns())
            path.write_text(json.dumps(request), encoding="utf-8")
            command.append(str(path))
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, input=stdin,
                              env=dict(self.env, **(env or {})))

    def ok(self, *arguments, **keywords):
        done = self.cli(*arguments, **keywords)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def prepare_request(self, tier="low", **extra):
        return dict(platform="codex", role="executor", tier=tier, models=CODEX_MODELS,
                    available_steps=list(range(6)), **extra)

    def ledger(self, root, user):
        return Path(root) / "model-perf" / (user + "-model-perf.csv")


@unittest.skipUnless(shutil.which("git"), "requires git")
class SyncNoLedgerPrecedenceTests(ControllerCase):
    def test_no_ledger_precedes_branch_and_hooks_but_not_disabled_gate(self):
        repo = self.repo()
        git(repo, "branch", "-M", "main")
        (repo / ".optimax").mkdir()
        (repo / ".optimax/team.json").write_text('{"schema":1,"sync":"on"}\n', encoding="utf-8")
        git(repo, "add", ".optimax/team.json")
        git(repo, "commit", "-q", "-m", "team")
        git(repo, "config", "core.hooksPath", "custom-hooks")
        for env, expected in (({"OPTIMAX_AUTOACTIVATE": "0"}, "kill_switch"),
                              ({"OPTIMAX_SYNC": "0"}, "sync_off"),
                              ({}, "no_ledger")):
            with self.subTest(env=env):
                done = self.cli(repo, "u1", "s1", "sync", env=env, timeout=10)
                self.assertEqual(json.loads(done.stdout)["reasons"][0], expected)
                self.assertEqual(done.returncode, 0)
        git(repo, "checkout", "-q", "--detach")
        done = self.cli(repo, "u1", "s1", "sync", timeout=10)
        self.assertEqual(json.loads(done.stdout)["reasons"], ["no_ledger"])
        self.assertEqual(done.returncode, 0)

    def test_cli_no_ledger_on_main_and_protection_with_ledger(self):
        repo = self.repo()
        git(repo, "branch", "-M", "main")
        (repo / ".optimax").mkdir()
        (repo / ".optimax/team.json").write_text('{"schema":1,"sync":"on"}\n', encoding="utf-8")
        git(repo, "add", ".optimax/team.json")
        git(repo, "commit", "-q", "-m", "team")
        before = git(repo, "status", "--porcelain")
        done = self.cli(repo, "u1", "s1", "sync", timeout=10)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["reasons"], ["no_ledger"])
        self.assertEqual(git(repo, "status", "--porcelain"), before)
        self.ok(repo, "u1", "s1", "on")
        done = self.cli(repo, "u1", "s1", "sync", timeout=10)
        self.assertEqual(done.returncode, 1)
        self.assertIn("protected_branch", json.loads(done.stdout)["reasons"])


class RootNormalisationTests(ControllerCase):

    def test_subdirectory_root_acts_on_the_primary_checkout_and_says_so(self):
        repo = self.repo()
        (repo / "pkg" / "sub").mkdir(parents=True)
        result = self.ok(repo / "pkg" / "sub", "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["root_normalized_from"], str(repo / "pkg" / "sub"))
        self.assertTrue(self.ledger(repo, "u1").is_file())
        self.assertFalse((repo / "pkg" / "sub" / "model-perf").exists())

    def test_linked_worktree_root_acts_on_the_primary_checkout(self):
        repo = self.repo()
        worktree = self.base / "wt"
        git(repo, "worktree", "add", "-q", "-b", "side", str(worktree))
        result = self.ok(worktree, "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["root_normalized_from"], str(worktree))
        self.assertTrue(self.ledger(repo, "u1").is_file())
        self.assertFalse((worktree / "model-perf").exists())

    def test_primary_root_is_not_reported_as_normalized(self):
        repo = self.repo()
        result = self.ok(repo, "u1", "s1", "on")
        self.assertEqual(result["root"], str(repo))
        self.assertNotIn("root_normalized_from", result)
        self.assertNotIn("stray_ledger", result)

    def test_every_command_echoes_the_root(self):
        repo = self.repo()
        self.ok(repo, "u1", "s1", "on")
        prepared = self.ok(repo, "u1", "s1", "prepare", request=self.prepare_request())
        self.assertEqual(prepared["root"], str(repo))
        assessed = self.ok(repo, "u1", "s1", "assess", request=dict(
            run_id=prepared["run_id"], score=4, effective_model_id=prepared["model_id"],
            effective_effort=prepared["effort"], execution_id="e1", verified=True))
        self.assertEqual(assessed["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "status")["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "off")["root"], str(repo))
        self.assertEqual(self.ok(repo, "u1", "s1", "adopt-policy")["root"], str(repo))

    def make_stray(self, directory):
        """A ledger an older version left at a subdirectory root, with one prepared run."""
        engine = Engine(directory, "u1")
        engine.set_enabled("s1", True)
        return engine.prepare("s1", "codex", "executor", "low", CODEX_MODELS, list(range(6)))

    def test_existing_stray_ledger_is_reported_with_pending_runs_not_migrated(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        self.make_stray(sub)
        stray = self.ledger(sub, "u1")
        before = stray.read_bytes()
        result = self.ok(sub, "u1", "s1", "status")
        self.assertEqual(result["root"], str(repo))
        self.assertEqual(result["stray_ledger"]["path"], str(stray))
        self.assertEqual(result["stray_ledger"]["pending_runs"], 1)
        self.assertEqual(stray.read_bytes(), before)
        self.assertFalse(self.ledger(repo, "u1").exists(), "status never migrates or creates the ledger")

    def test_exact_root_assesses_leftover_runs_in_the_stray_ledger(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        run = self.make_stray(sub)
        assessed = self.ok(sub, "u1", "s1", "--exact-root", "assess", request=dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
            effective_effort=run["effort"], execution_id="e1", verified=True))
        self.assertTrue(assessed["eligible"])
        self.assertEqual(assessed["root"], str(sub))
        self.assertNotIn("root_normalized_from", assessed)
        # Without the flag the leftover run is unknown at the primary root.
        self.ok(repo, "u1", "s1", "on")
        other = self.cli(sub, "u1", "s1", "assess", request=dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
            effective_effort=run["effort"], execution_id="e2", verified=True))
        self.assertEqual(other.returncode, 1)
        self.assertIn("unknown run_id", other.stderr)

    def test_unknown_run_from_a_subdirectory_names_the_stray_ledger_and_exact_root(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        run = self.make_stray(sub)
        self.ok(repo, "u1", "s1", "on")
        request = dict(run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
                       effective_effort=run["effort"], execution_id="e2", verified=True)
        done = self.cli(sub, "u1", "s1", "assess", request=request)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn("unknown run_id", done.stderr)
        self.assertIn(str(self.ledger(sub, "u1")), done.stderr)
        self.assertIn("--exact-root --root " + performance._shell_word(sub), done.stderr)
        self.assertIn(str(repo), done.stderr)

    def test_abandon_from_a_subdirectory_names_the_stray_ledger_and_exact_root(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        run = self.make_stray(sub)
        self.ok(repo, "u1", "s1", "on")
        done = self.cli(sub, "u1", "s1", "abandon", run["run_id"], "--no-helper-id")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn("not in this ledger", done.stderr)
        self.assertIn("--exact-root --root " + performance._shell_word(sub), done.stderr)
        self.assertIn(str(self.ledger(sub, "u1")), done.stderr)
        self.assertIn(str(repo), done.stderr)
        self.assertNotIn("another project", done.stderr)

    def test_abandon_from_a_subdirectory_with_an_incomplete_owner_scan_still_names_the_stray_ledger_and_exact_root(self):
        # The stray run is in the subdirectory ledger, but the owner scan over the primary
        # checkout's ledgers is incomplete (cap 1, two decoys beyond it), so abandon raises
        # the owner-check-could-not-finish text instead of belongs-to-another-project. From a
        # subdirectory that text must be kept and gain the stray ledger / --exact-root hint.
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        run = self.make_stray(sub)
        self.ok(repo, "u1", "s1", "on")
        for name in ("aaa-model-perf.csv", "bbb-model-perf.csv"):
            (repo / "model-perf" / name).write_text("decoy\n", encoding="utf-8")
        with patch.object(performance, "_HOLDER_FILES", 1), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr, \
                patch("sys.stdout", new_callable=io.StringIO):
            code = performance.main(["--root", str(sub), "--user", "u1", "--session", "s1",
                                     "abandon", run["run_id"], "--no-helper-id"])
        self.assertEqual(code, 1)
        text = stderr.getvalue()
        self.assertEqual(len(text.strip().splitlines()), 1)
        self.assertIn("is not in this ledger", text)
        self.assertIn("the owner check could not finish", text)
        self.assertIn(str(self.ledger(sub, "u1")), text)
        self.assertIn("--exact-root --root " + performance._shell_word(sub), text)
        self.assertNotIn("another project", text)

    def test_unknown_run_from_a_subdirectory_without_a_stray_ledger_still_names_exact_root(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        self.ok(repo, "u1", "s1", "on")
        done = self.cli(sub, "u1", "s1", "assess", request=dict(
            run_id="r" * 32, score=5, effective_model_id="m", effective_effort="low", execution_id="e", verified=True))
        self.assertEqual(done.returncode, 1)
        self.assertIn("unknown run_id", done.stderr)
        self.assertIn("--exact-root", done.stderr)
        self.assertIn(str(repo), done.stderr)
        done = self.cli(repo, "u1", "s1", "assess", request=dict(
            run_id="r" * 32, score=5, effective_model_id="m", effective_effort="low", execution_id="e", verified=True))
        self.assertEqual(done.stderr.strip(), "error: unknown run_id", "at the primary root the text is unchanged")

    def test_exact_root_hints_quote_a_spaced_subdirectory_as_one_word(self):
        def printed_root(text):
            words = _hostcase.split(text)
            index = words.index("--exact-root")
            self.assertEqual(words[index + 1], "--root")
            return words[index + 2]

        repo = self.repo()
        sub = repo / "my dir"
        sub.mkdir()
        run = self.make_stray(sub)
        result = self.ok(sub, "u1", "s1", "status")
        self.assertEqual(printed_root(result["stray_ledger"]["hint"]), str(sub))
        self.ok(repo, "u1", "s1", "on")
        request = dict(run_id=run["run_id"], score=5, effective_model_id=run["model_id"],
                       effective_effort=run["effort"], execution_id="e2", verified=True)
        done = self.cli(sub, "u1", "s1", "assess", request=request)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(printed_root(done.stderr), str(sub))
        done = self.cli(sub, "u1", "s1", "abandon", run["run_id"], "--no-helper-id")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(printed_root(done.stderr), str(sub))
        other = repo / "other dir"
        other.mkdir()
        done = self.cli(other, "u1", "s1", "assess", request=dict(
            run_id="r" * 32, score=5, effective_model_id="m", effective_effort="low", execution_id="e", verified=True))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(printed_root(done.stderr), str(other))

    def test_exact_root_is_refused_for_on_and_prepare_away_from_the_primary(self):
        repo = self.repo()
        sub = repo / "pkg"
        sub.mkdir()
        for command, request in (("on", None), ("prepare", self.prepare_request())):
            with self.subTest(command=command):
                done = self.cli(sub, "u1", "s1", "--exact-root", command, request=request)
                self.assertEqual(done.returncode, 1)
                self.assertIn("--exact-root", done.stderr)
                self.assertIn(str(repo), done.stderr)
        self.assertFalse((sub / "model-perf").exists())
        # At the primary root itself the flag is harmless.
        self.assertEqual(self.ok(repo, "u1", "s1", "--exact-root", "on")["root"], str(repo))

    def test_sync_and_reconcile_keep_their_worktree_semantics(self):
        repo = self.repo()
        worktree = self.base / "wt"
        git(repo, "worktree", "add", "-q", "-b", "side", str(worktree))
        for command in ("sync", "reconcile"):
            with self.subTest(command=command):
                result = json.loads(self.cli(worktree, "u1", "s1", command).stdout)
                self.assertEqual(result["root"], str(worktree))
                self.assertNotIn("root_normalized_from", result)

    def test_binding_mismatch_is_accepted_when_the_bound_root_is_the_same_directory(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        text = engine.path.read_text(encoding="utf-8").replace(str(root), str(root) + "-spelling")
        engine.path.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            engine.status("s1")
        real = os.path.samefile
        with patch("performance.os.path.samefile",
                   side_effect=lambda a, b: True if str(a).endswith("-spelling") else real(a, b)):
            self.assertTrue(engine.status("s1")["enabled"])

    def test_case_variant_root_loads_the_ledger_on_case_insensitive_volumes(self):
        (self.base / "Probe").mkdir()
        if not (self.base / "probe").exists():
            self.skipTest("case-sensitive filesystem")
        Engine(self.base / "Probe", "u1").set_enabled("s1", True)
        self.assertTrue(Engine(self.base / "probe", "u1").status("s1")["enabled"])


class UserSelectionTests(ControllerCase):

    def test_second_user_cannot_write_a_row_for_a_session_held_by_another_ledger(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("S1", True)
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                with self.assertRaisesRegex(
                        ValueError, r"session S1 is recorded under user alice here; "
                                    r"rerun with --user alice \(or --allow-second-user\)"):
                    Engine(root, "bob").set_enabled("S1", enabled)
        self.assertFalse(self.ledger(root, "bob").exists(), "no phantom ledger")

    def test_cli_refuses_then_allows_with_the_override_flag(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "alice", "S1", "on")
        refused = self.cli(root, "bob", "S1", "off")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("rerun with --user alice (or --allow-second-user)", refused.stderr)
        self.assertFalse(self.ledger(root, "bob").exists())
        allowed = self.cli(root, "bob", "S1", "--allow-second-user", "off")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertTrue(self.ledger(root, "bob").is_file())
        self.check_second_user_refusal_before_recovery()

    def check_second_user_refusal_before_recovery(self):
        root = self.base / "damaged-proj"
        root.mkdir()
        alice, bob = Engine(root, "alice"), Engine(root, "bob")
        alice.set_enabled("S1", True)
        bob.set_enabled("S2", True)
        for damage in (b"", b'3,"torn'):
            with self.subTest(damage=damage):
                with bob.path.open("ab") as stream:
                    stream.write(damage)
                before = alice.path.read_bytes(), bob.path.read_bytes()
                with self.assertRaisesRegex(ValueError, "session S1 is recorded under user alice"):
                    bob.set_enabled("S1", False)
                self.assertEqual((alice.path.read_bytes(), bob.path.read_bytes()), before)
                self.assertFalse(list(bob.directory.glob("*.corrupt-*")))
        # The same damaged ledger can be stopped for a session it already holds, even when shared.
        alice.set_enabled("S2", True, allow_second_user=True)
        self.assertEqual(bob.set_enabled("S2", False)["session_state"], "off")
        bob.path.write_bytes(bob.path.read_bytes() + b'5,"torn')
        self.assertEqual(bob.set_enabled("S1", False, allow_second_user=True)["session_state"], "off")
        self.assertEqual(alice.status("S1")["session_state"], "on")

    def test_unknown_session_and_known_session_are_unaffected(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("S1", True)
        Engine(root, "bob").set_enabled("S2", True)
        self.assertEqual(Engine(root, "alice").set_enabled("S1", False)["session_state"], "off")
        self.assertEqual(Engine(root, "bob").set_enabled("S2", False)["session_state"], "off")
        # off for a session nobody has seen still records the row (it is not a no-op).
        Engine(root, "carol").set_enabled("never", False)
        self.assertEqual(Engine(root, "carol").status("never")["session_state"], "off")

    def test_session_id_is_matched_exactly_not_as_a_substring(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "alice").set_enabled("session-10", True)
        Engine(root, "bob").set_enabled("session-1", True)  # prefix of alice's id: allowed

    @_hostcase.needs_symlinks
    def test_file_contains_finds_a_needle_split_across_chunks_and_ignores_symlinks(self):
        path = self.base / "blob"
        path.write_bytes(b"x" * 10 + b'"session":"S1"' + b"y" * 10)
        for chunk in (1, 3, 7, 13, 1 << 20):
            with self.subTest(chunk=chunk):
                self.assertTrue(performance._file_contains(path, (b'"session":"S1"',), chunk))
                self.assertFalse(performance._file_contains(path, (b'"session":"S2"',), chunk))
        link = self.base / "link"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            performance._file_contains(link, (b"x",))

    def test_the_sibling_scan_is_bounded_and_fails_open(self):
        root = self.base / "proj"
        root.mkdir()
        Engine(root, "aaa").set_enabled("other", True)
        Engine(root, "zzz").set_enabled("S1", True)
        with patch.object(performance, "_HOLDER_FILES", 1):
            with self.assertRaisesRegex(ValueError, "second-user check could not finish"):
                Engine(root, "bob").set_enabled("S1", True)  # zzz is beyond the file cap: refused, not silent
            Engine(root, "bob").set_enabled("S1", True, allow_second_user=True)
        self.ledger(root, "bob").unlink()
        with patch.object(performance, "_HOLDER_BUDGET", -1):
            with self.assertRaisesRegex(ValueError, "second-user check could not finish"):
                Engine(root, "bob").set_enabled("S1", True)  # budget exhausted before any file: refused
            Engine(root, "bob").set_enabled("S1", True, allow_second_user=True)
        self.ledger(root, "bob").unlink()
        with self.assertRaisesRegex(ValueError, "recorded under user zzz here"):
            Engine(root, "bob").set_enabled("S1", True)

    def test_scan_ignores_damaged_sibling_files_and_unreadable_names(self):
        root = self.base / "proj"
        root.mkdir()
        (root / "model-perf").mkdir()
        (root / "model-perf" / "zed-model-perf.csv").write_bytes(b"\xff\xfe not a ledger")
        (root / "model-perf" / "notes.txt").write_text("S1", encoding="utf-8")
        self.assertTrue(Engine(root, "alice").set_enabled("S1", True)["enabled"])


@unittest.skipIf(performance.fcntl is None, "POSIX flock")
class LockTimeoutTests(ControllerCase):

    def hold(self, root):
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        performance.fcntl.flock(descriptor, performance.fcntl.LOCK_EX)
        self.addCleanup(os.close, descriptor)
        return descriptor

    def test_timeout_defaults_to_15_and_the_env_value_is_clamped(self):
        for value, expected in ((None, 15), ("", 15), ("abc", 15), ("nan", 15), ("inf", 15), ("0", 1),
                                ("-5", 1), ("0.2", 1), ("7", 7), ("2.5", 2.5), ("500", 120), ("120", 120)):
            with self.subTest(value=value):
                environment = {} if value is None else {"OPTIMAX_LOCK_TIMEOUT": value}
                self.assertEqual(performance._lock_timeout(environment), expected)

    def test_a_held_lock_ends_in_a_clear_error_after_the_timeout(self):
        root = self.base / "proj"
        root.mkdir()
        descriptor = self.hold(root)
        started = time.monotonic()
        with patch.dict(os.environ, {"OPTIMAX_LOCK_TIMEOUT": "1"}):
            with self.assertRaises(ValueError) as caught:
                Engine(root, "u1").status("s1")
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.9)
        self.assertLess(elapsed, 5)
        self.assertEqual(str(caught.exception),
                         "project lock busy for 1s: another Optimax controller command is running for %s. "
                         "Retry; if it persists: ps aux | grep performance.py" % Engine(root, "u1").root)
        performance.fcntl.flock(descriptor, performance.fcntl.LOCK_UN)

    def test_cli_fails_fast_with_the_message_instead_of_hanging(self):
        root = self.base / "proj"
        root.mkdir()
        self.hold(root)
        for command in ("status", "off"):
            with self.subTest(command=command):
                started = time.monotonic()
                done = self.cli(root, "u1", "s1", command, env={"OPTIMAX_LOCK_TIMEOUT": "1"}, timeout=20)
                self.assertEqual(done.returncode, 1)
                self.assertIn("error: project lock busy for 1s", done.stderr)
                self.assertIn("ps aux | grep performance.py", done.stderr)
                self.assertLess(time.monotonic() - started, 10)

    def test_waiting_notice_after_the_threshold_then_the_command_succeeds(self):
        root = self.base / "proj"
        root.mkdir()
        descriptor = self.hold(root)
        timer = threading.Timer(0.6, lambda: performance.fcntl.flock(descriptor, performance.fcntl.LOCK_UN))
        timer.start()
        self.addCleanup(timer.cancel)
        captured = io.StringIO()
        with patch.object(performance, "_LOCK_NOTICE_AFTER", 0.2), patch("sys.stderr", captured):
            result = Engine(root, "u1").status("s1")
        self.assertEqual(result["session_state"], "unset")
        self.assertEqual(captured.getvalue().count("waiting for the project lock..."), 1)

    def test_no_notice_when_the_lock_is_free(self):
        root = self.base / "proj"
        root.mkdir()
        captured = io.StringIO()
        with patch("sys.stderr", captured):
            Engine(root, "u1").status("s1")
        self.assertEqual(captured.getvalue(), "")


def read_records(path):
    with open(path, newline="", encoding="utf-8") as stream:
        return list(csv.reader(stream))


def write_records(path, records):
    out = io.StringIO(newline="")
    csv.writer(out).writerows(records)  # the ledger's own dialect: comma, \r\n
    Path(path).write_bytes(out.getvalue().encode("utf-8"))


class DamagedLedgerCase(ControllerCase):
    """A project with two sessions and one prepared run, plus ways to damage the ledger."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        engine = Engine(self.root, "u1")
        engine.set_enabled("sA", True)
        engine.set_enabled("sB", True)
        engine.prepare("sA", "codex", "executor", "low", CODEX_MODELS, list(range(6)))
        self.path = self.ledger(self.root, "u1")
        self.good = self.path.read_bytes()
        self.script = _hostcase.quote(str(SCRIPT.resolve()))

    def doctor_command(self, extra=""):
        return "python3 -I -B %s --root %s%s --user u1 %sdoctor" % (
            self.script, _hostcase.quote(_hostcase.expected_root(self.root)), "", extra)

    def break_session_row(self, sequence=3, value='"yes"'):
        """Row `sequence` (1 = metadata) gets enabled: <value>, a replay-level corruption."""
        records = read_records(self.path)
        row = records[sequence]
        row[-1] = row[-1].replace('"enabled":true', '"enabled":' + value)
        self.assertIn(value, row[-1])
        write_records(self.path, records)

    def rows(self):
        return len(read_records(self.path)) - 1


class DamageMessageTests(DamagedLedgerCase):

    def test_status_error_names_file_sequence_line_reason_and_ends_with_the_doctor_command(self):
        self.break_session_row(sequence=3)  # sB's on row: line 4
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        message = done.stderr.strip()
        self.assertTrue(message.startswith("error: "), message)
        self.assertIn("model-perf/u1-model-perf.csv", message)
        self.assertIn("sequence 3", message)
        self.assertIn("line 4", message)
        self.assertIn("invalid enabled state", message)
        self.assertTrue(message.endswith(self.doctor_command()), message)

    def test_every_command_gets_the_precise_message(self):
        self.break_session_row(sequence=3)
        for command in ("on", "prepare", "assess"):
            with self.subTest(command=command):
                request = (self.prepare_request() if command == "prepare" else
                           dict(run_id="x", score=1, effective_model_id="m", effective_effort="low",
                                execution_id="e", verified=True) if command == "assess" else None)
                done = self.cli(self.root, "u1", "sA", command, request=request)
                self.assertEqual(done.returncode, 1)
                self.assertIn("sequence 3", done.stderr)
                self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)

    def test_corrupt_event_fields_and_unparseable_csv_are_named_too(self):
        records = read_records(self.path)
        records[2][2] = "not-a-timestamp"
        write_records(self.path, records)
        message = self.cli(self.root, "u1", "sA", "status").stderr
        self.assertIn("sequence 2", message)
        self.assertIn("corrupt ledger timestamp, projections or event data", message)
        self.path.write_bytes(self.good + b'7,"unterminated\r\n')
        message = self.cli(self.root, "u1", "sA", "status").stderr
        self.assertIn("model-perf/u1-model-perf.csv", message)
        self.assertTrue(message.strip().endswith(self.doctor_command()), message)

    def test_invalid_utf8_names_the_file_and_the_doctor_command_and_keeps_its_type(self):
        lines = self.good.split(b"\r\n")
        lines[3] = lines[3].replace(b"sB", b"s\xff")
        self.path.write_bytes(b"\r\n".join(lines))
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("model-perf/u1-model-perf.csv", done.stderr)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        with self.assertRaises(UnicodeDecodeError):
            Engine(self.root, "u1").status("sA")
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual(result["first_bad"]["reason"], "invalid UTF-8 bytes")
        self.assertEqual((result["first_bad"]["sequence"], result["first_bad"]["line"]), (3, 4))
        self.assertEqual(result["valid_prefix_rows"], 2)

    def test_a_healthy_ledger_is_untouched_by_the_new_error_paths(self):
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")


class DoctorTests(DamagedLedgerCase):

    def _recovery_keeps_neither_half_of_a_corrupt_assessment_transition_pair(self):
        engine = Engine(self.root, "u1")
        old_epoch = engine.status("sA")["tracks"][0]["epoch"]
        models = dict(CODEX_MODELS, terra="terra-v2")
        for index in range(5):
            run = engine.prepare("sA", "codex", "executor", "low", models, list(range(6)))
            result = engine.assess(run["run_id"], 4, run["model_id"], run["effort"], "e%d" % index, True)
        self.assertIsNotNone(result["transition"])
        rows = engine._load()
        self.assertEqual([row["event_type"] for row in rows[-2:]], ["assessment", "transition"])
        rows[-2]["data"]["result"]["transition"]["epoch"] = old_epoch
        rows[-1]["data"]["epoch"] = rows[-1]["epoch"] = old_epoch
        with self.path.open("w", newline="", encoding="utf-8") as stream:
            performance._write_ledger_csv(stream, rows)
        damaged = self.path.read_bytes()
        keep = len(rows) - 2

        report = engine.doctor()
        self.assertEqual(report["first_bad"]["sequence"], len(rows))
        self.assertEqual(report["valid_prefix_rows"], keep)
        self.assertEqual(report["repair"]["keep_rows"], keep)
        repaired = engine.doctor(repair=True)
        self.assertEqual(repaired["kept_rows"], keep)
        self.assertEqual(Path(repaired["backup"]).read_bytes(), damaged)
        self.assertEqual(engine.status("sA")["session_state"], "on")

        self.path.write_bytes(damaged)
        off = engine.set_enabled("sA", False)
        self.assertTrue(off["ledger_repaired"])
        self.assertEqual(Path(off["ledger_backup"]).read_bytes(), damaged)
        self.assertEqual(self.rows(), keep + 1)
        self.assertEqual(engine.status("sA")["session_state"], "off")

    def _moved_ledger_diagnosis_and_recovery_respect_project_binding(self):
        old_root = self.root
        moved = old_root.rename(self.base / "moved")
        engine = Engine(moved, "u1")
        report = engine.doctor()
        self.assertFalse(report["healthy"])
        self.assertIsNone(report["first_bad"])
        self.assertIn("ledger project binding mismatch", report["hint"])
        self.assertIn(str(old_root), report["hint"])
        self.assertIn("relocate", report["hint"])

        damaged = self.good + b'6,"unterminated\r\n'
        engine.path.write_bytes(damaged)
        report = engine.doctor()
        self.assertFalse(report["healthy"])
        self.assertIsNotNone(report["first_bad"])
        self.assertFalse(report["repair"]["available"])
        self.assertIn("relocate", report["hint"])
        for recover in (lambda: engine.doctor(repair=True), lambda: engine.set_enabled("sA", False)):
            with self.assertRaisesRegex(ValueError, "ledger project binding mismatch.*relocate"):
                recover()
            self.assertEqual(engine.path.read_bytes(), damaged)
            self.assertEqual(list(engine.directory.iterdir()), [engine.path])

    def test_doctor_on_a_healthy_ledger_changes_nothing(self):
        before = sorted(os.listdir(self.root / "model-perf"))
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertTrue(result["healthy"])
        self.assertIsNone(result["first_bad"])
        self.assertEqual(result["rows"], self.rows())
        self.assertEqual(self.path.read_bytes(), self.good)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), before)
        with self.subTest(binding="moved project"):
            self._moved_ledger_diagnosis_and_recovery_respect_project_binding()

    def test_doctor_needs_no_session_and_reports_a_missing_ledger(self):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "nobody",
                               "doctor"], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(json.loads(done.stdout)["exists"])
        refused = self.cli(self.root, "u1", "sA", "status")  # other commands still need --session
        self.assertEqual(refused.returncode, 0)
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "u1",
                               "status"], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 1)
        self.assertIn("the following arguments are required: --session", done.stderr)

    def test_doctor_reports_the_first_bad_row_rows_after_it_and_what_repair_would_do(self):
        self.break_session_row(sequence=3)
        damaged = self.path.read_bytes()
        total = self.rows()
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(result["healthy"])
        self.assertEqual(result["first_bad"], {"sequence": 3, "line": 4, "reason": "invalid enabled state"})
        self.assertEqual(result["valid_prefix_rows"], 2)
        self.assertEqual(result["rows_after_first_bad"], total - 3)
        self.assertEqual(result["repair"]["keep_rows"], 2)
        self.assertEqual(result["repair"]["drop_rows"], total - 2)
        self.assertTrue(result["repair"]["truncates"])
        self.assertEqual(result["repair"]["command"], self.doctor_command("--repair "))
        self.assertFalse(result["git_tracked"])
        self.assertIsNone(result["head_copy_valid"])
        self.assertNotIn("restore_command", result)
        self.assertEqual(self.path.read_bytes(), damaged, "doctor is read-only")
        self.assertEqual(os.listdir(self.root / "model-perf"), [self.path.name])
        self.path.write_bytes(self.good)
        with self.subTest(damage="assessment transition reuses an earlier epoch"):
            self._recovery_keeps_neither_half_of_a_corrupt_assessment_transition_pair()

    def test_doctor_reports_header_and_csv_level_damage(self):
        records = read_records(self.path)
        records[0][3] = "kind"
        write_records(self.path, records)
        result = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(result["healthy"])
        self.assertIsNone(result["first_bad"]["sequence"])
        self.assertIn("header", result["first_bad"]["reason"])
        self.assertFalse(result["repair"]["available"])
        self.path.write_bytes(self.good + b'4,"unterminated\r\n')
        result = self.ok(self.root, "u1", "sA", "doctor")
        parsed = len(read_records_good(self.good)) - 1
        self.assertFalse(result["healthy"])
        self.assertEqual(result["first_bad"]["sequence"], parsed + 1)
        self.assertEqual(result["valid_prefix_rows"], parsed)
        self.assertTrue(result["repair"]["available"])

    def test_doctor_points_at_git_restore_when_the_committed_copy_is_valid(self):
        repo = self.repo()
        engine = Engine(repo, "u1")
        engine.set_enabled("sA", True)
        git(repo, "add", "-f", "model-perf")
        git(repo, "commit", "-q", "-m", "ledger")
        ledger = self.ledger(repo, "u1")
        records = read_records(ledger)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')
        write_records(ledger, records)
        result = self.ok(repo, "u1", "sA", "doctor")
        self.assertTrue(result["git_tracked"])
        self.assertTrue(result["head_copy_valid"])
        restore = "git -C %s restore --source=HEAD --worktree -- model-perf/u1-model-perf.csv" % _hostcase.quote(str(repo.resolve()))
        self.assertEqual(result["restore_command"], restore)
        refused = self.cli(repo, "u1", "sA", "--repair", "doctor")
        self.assertEqual(refused.returncode, 1)
        self.assertIn(restore, refused.stderr)
        self.assertEqual(os.listdir(repo / "model-perf"), [ledger.name], "no backup written on refusal")

    def test_tracked_ledger_with_an_invalid_committed_copy_can_be_repaired(self):
        repo = self.repo()
        Engine(repo, "u1").set_enabled("sA", True)
        ledger = self.ledger(repo, "u1")
        records = read_records(ledger)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')
        write_records(ledger, records)
        git(repo, "add", "-f", "model-perf")
        git(repo, "commit", "-q", "-m", "committed damage")
        result = self.ok(repo, "u1", "sA", "doctor")
        self.assertTrue(result["git_tracked"])
        self.assertFalse(result["head_copy_valid"])
        self.assertNotIn("restore_command", result)
        self.assertTrue(self.ok(repo, "u1", "sA", "--repair", "doctor")["repaired"])

    def test_repair_keeps_the_longest_valid_prefix_and_saves_a_copy(self):
        self.break_session_row(sequence=3)
        damaged = self.path.read_bytes()
        records = read_records(self.path)
        result = self.ok(self.root, "u1", "sA", "--repair", "doctor")
        self.assertTrue(result["repaired"])
        self.assertEqual((result["kept_rows"], result["dropped_rows"]), (2, len(records) - 1 - 2))
        backup = Path(result["backup"])
        self.assertRegex(backup.name, r"^u1-model-perf\.csv\.corrupt-\d{8}T\d{6}Z")
        self.assertEqual(backup.read_bytes(), damaged)
        self.assertEqual(backup.parent, self.root / "model-perf")
        self.assertTrue(damaged.startswith(self.path.read_bytes()), "only the damaged tail is removed")
        self.assertEqual(len(read_records(self.path)) - 1, 2)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])
        self.assertIn("off", result["note"])

    def test_repair_is_a_noop_on_a_healthy_ledger_and_refuses_when_no_prefix_survives(self):
        result = self.ok(self.root, "u1", "sA", "--repair", "doctor")
        self.assertFalse(result["repaired"])
        self.assertEqual(self.path.read_bytes(), self.good)
        self.assertEqual(os.listdir(self.root / "model-perf"), [self.path.name])
        records = read_records(self.path)
        records[1][-1] = "{}"
        write_records(self.path, records)
        refused = self.cli(self.root, "u1", "sA", "--repair", "doctor")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("no valid rows", refused.stderr)

    def test_repair_flag_is_only_valid_for_doctor(self):
        done = self.cli(self.root, "u1", "sA", "--repair", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("--repair is only valid for doctor", done.stderr)

    def test_printed_repair_command_runs_under_a_case_variant_user(self):
        records = read_records(self.path)
        for row in records[1:]:
            row[4] = "U1"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"U1"')
        write_records(self.path, records)
        self.break_session_row(sequence=3)
        damaged = self.path.read_bytes()
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual(report["ledger_user"], "U1")
        self.assertTrue(report["repair"]["available"], report)
        command = report["repair"]["command"]
        self.assertIn("--user U1", command)
        self.assertNotIn("--user u1", command)
        # The file a `--user U1` command opens: on a case-insensitive volume the rename is the same file,
        # as in the owner-spelling tests above.
        self.path.rename(self.path.with_name("U1-model-perf.csv"))
        done = subprocess.run(_hostcase.split(command), capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        repaired = json.loads(done.stdout)
        self.assertTrue(repaired["repaired"], repaired)
        self.assertEqual(Path(repaired["backup"]).read_bytes(), damaged)
        self.assertTrue(self.ok(self.root, "U1", "sA", "doctor")["healthy"])


def read_records_good(payload):
    return list(csv.reader(io.StringIO(payload.decode("utf-8"), newline="")))


class LenientOffTests(DamagedLedgerCase):

    def test_damaged_off_carries_source_activation_and_execution_contract_like_healthy_off(self):
        # A torn tail beyond sA's on row (DamagedLedgerCase already prepared one low run for sA).
        # The cut repairs the ledger, so a following status is the healthy comparison.
        with self.path.open("ab") as stream:
            stream.write(b'1,99,"torn')
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertTrue(result["changed"], result)
        self.assertIn("source", result)
        self.assertIn("activation", result)
        self.assertIn("execution_contract", result)
        self.assertEqual(result["source"], "explicit")
        status = self.ok(self.root, "u1", "sA", "status")
        self.assertEqual(result["activation"], status["activation"])
        self.assertEqual(result["execution_contract"], status["execution_contract"])
        self.assertFalse(result["execution_contract"]["enabled"])
        with self.subTest("idempotent damaged off keeps the retained row source"):
            # Re-damage after the first off. The retained latest sA event is the explicit off
            # appended above; a repeat off appends nothing, so source is its reported source.
            with self.path.open("ab") as stream:
                stream.write(b'1,99,"torn')
            again = self.ok(self.root, "u1", "sA", "off")
            self.assertFalse(again["changed"], again)
            self.assertIn("source", again)
            self.assertEqual(again["source"], "explicit")
            status = self.ok(self.root, "u1", "sA", "status")
            self.assertEqual(again["activation"], status["activation"])
            self.assertEqual(again["execution_contract"], status["execution_contract"])
        with self.subTest("no valid prefix still carries the keys"):
            self.break_first_row()
            # break_first_row lost sA's retained rows from the valid prefix, but an earlier
            # lenient off row is parseable in the retained rows, so off reports its source.
            result = self.ok(self.root, "u1", "sA", "off")
            self.assertTrue(result["ledger_damaged"], result)
            self.assertIn("source", result)
            self.assertEqual(result["source"], "explicit")
            self.assertIn("default", result["activation"])
            self.assertFalse(result["execution_contract"]["enabled"])

    def last_record(self):
        return read_records(self.path)[-1]

    def break_first_row(self):
        """The metadata row (sequence 1) no longer validates: there is no valid prefix to cut back to."""
        records = read_records(self.path)
        records[1][2] = "not-a-time"
        write_records(self.path, records)

    def test_off_on_a_damaged_ledger_cuts_at_the_first_bad_row_and_appends_one_well_formed_row(self):
        self.break_session_row(sequence=3)  # sB's row: damage unrelated to sA's
        damaged = self.path.read_bytes()
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertFalse(result["ledger_damaged"], "the file loads again: the cut removed the damage")
        self.assertEqual(result["session_state"], "off")
        self.assertFalse(result["enabled"])
        self.assertIn("sequence 3", result["ledger_error"])
        self.assertTrue(result["ledger_error"].endswith(self.doctor_command()), result["ledger_error"])
        backups = list((self.root / "model-perf").glob("*.corrupt-*"))
        self.assertEqual([item.read_bytes() for item in backups], [damaged], "the longer original is saved")
        self.assertEqual(result["ledger_backup"], str(backups[0]))
        written = self.path.read_bytes()
        kept = b"".join(damaged.splitlines(keepends=True)[:3])  # header, metadata and sA's on row
        self.assertTrue(written.startswith(kept))
        extra = read_records_good(written[len(kept):])
        self.assertEqual(len(extra), 1)
        sequence, event_type, user = extra[0][1], extra[0][3], extra[0][4]
        self.assertEqual((sequence, event_type, user), ("3", "session", "u1"))
        data = json.loads(extra[0][-1])
        self.assertEqual((data["session"], data["enabled"], data["source"]), ("sA", False, "explicit"))
        self.assertTrue(data["generation"])
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), sorted([self.path.name, backups[0].name]))
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_off_is_idempotent_on_a_damaged_ledger(self):
        self.break_session_row(sequence=3)
        self.ok(self.root, "u1", "sA", "off")
        after_first = self.path.read_bytes()
        again = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(again["session_state"], "off")
        self.assertEqual(self.path.read_bytes(), after_first)
        self.break_first_row()
        damaged = self.path.read_bytes()
        self.ok(self.root, "u1", "sA", "off")
        after_second = self.path.read_bytes()
        self.assertTrue(after_second.startswith(damaged), "a damaged first row: off only appends")
        self.assertTrue(self.ok(self.root, "u1", "sA", "off")["ledger_damaged"])
        self.assertEqual(self.path.read_bytes(), after_second)

    def test_a_missing_final_newline_is_added_before_the_new_row(self):
        self.break_first_row()
        stripped = self.path.read_bytes().rstrip(b"\r\n")
        self.path.write_bytes(stripped)
        self.ok(self.root, "u1", "sA", "off")
        written = self.path.read_bytes()
        self.assertTrue(written.startswith(stripped + b"\r\n"))
        self.assertEqual(self.last_record()[3], "session")

    def test_damage_in_the_sessions_own_rows_is_handled_too(self):
        self.break_session_row(sequence=2)  # sA's own on row
        self.assertEqual(self.ok(self.root, "u1", "sA", "off")["session_state"], "off")

    def test_other_commands_stay_refused_when_the_first_row_is_the_damage(self):
        self.break_first_row()
        kept = self.path.read_bytes()
        damaged = kept + b'2,6,"torn'
        self.path.write_bytes(damaged)
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertTrue(result["ledger_damaged"], "the first row is still corrupt")
        self.assertEqual(Path(result["ledger_backup"]).read_bytes(), damaged)
        self.assertTrue(self.path.read_bytes().startswith(kept))
        self.assertEqual(json.loads(self.last_record()[-1])["enabled"], False)
        self.assertEqual(self.cli(self.root, "u1", "sA", "status").returncode, 1)
        on = self.cli(self.root, "u1", "sA", "on")
        self.assertEqual(on.returncode, 1)
        self.assertIn("sequence 1", on.stderr)

    def test_other_commands_work_after_off_cut_the_damage_away(self):
        self.break_session_row(sequence=3)
        self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertEqual(self.ok(self.root, "u1", "sA", "on")["session_state"], "on")

    def test_a_damaged_header_is_not_extended(self):
        records = read_records(self.path)
        records[0][3] = "kind"
        write_records(self.path, records)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("header", done.stderr)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        self.assertEqual(self.path.read_bytes(), damaged)

    def test_on_a_healthy_ledger_off_is_the_ordinary_path(self):
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertNotIn("ledger_damaged", result)
        self.assertEqual(self.ok(self.root, "u1", "sB", "status")["session_state"], "on")

    def test_other_failures_are_not_swallowed(self):
        # Not damage: a project binding mismatch keeps its relocate instructions.
        text = self.path.read_text(encoding="utf-8").replace(str(self.root), str(self.root) + "-moved")
        self.path.write_text(text, encoding="utf-8")
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("binding mismatch", done.stderr)


class OffAfterAValidatedPrefix(DamagedLedgerCase):
    """P2b-C3R1-01: a newline-terminated invalid row (enabled:false, unreadable time) after a valid `on` row. `off` cuts
    the file at the first bad row (the longer original is saved), appends the off row, and the ledger then loads."""

    def setUp(self):
        super().setUp()
        engine = Engine(self.root, "u1")
        engine.set_enabled("sC", True)
        records = read_records(self.path)
        last_on = [row for row in records if row[3] == "session"][-1]
        bad = list(last_on)
        bad[1], bad[2] = str(len(records)), "not-a-time"
        bad[-1] = json.dumps(dict(session="sC", enabled=False, generation="x", source="explicit"), separators=(",", ":"))
        write_records(self.path, records + [bad])
        self.before = self.path.read_bytes()

    def test_off_cuts_at_the_bad_row_and_the_ledger_then_says_off(self):
        done = self.cli(self.root, "u1", "sC", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["session_state"], "off")
        self.assertTrue(result["changed"])
        backups = list((self.root / "model-perf").glob("*.corrupt-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.before)
        self.assertEqual(result["ledger_backup"], str(backups[0]))
        self.assertIn(backups[0].name, result["hint"])
        self.assertTrue(self.ok(self.root, "u1", "sC", "doctor")["healthy"])
        self.assertEqual(self.ok(self.root, "u1", "sC", "status")["session_state"], "off")

    def test_doctor_repair_after_off_changes_nothing_and_status_stays_off(self):
        self.ok(self.root, "u1", "sC", "off")
        after = self.path.read_bytes()
        repaired = self.ok(self.root, "u1", "sC", "doctor", "--repair")
        self.assertTrue(repaired["healthy"])
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(self.ok(self.root, "u1", "sC", "status")["session_state"], "off")

    def test_a_second_off_is_idempotent(self):
        self.ok(self.root, "u1", "sC", "off")
        after = self.path.read_bytes()
        again = self.ok(self.root, "u1", "sC", "off")
        self.assertEqual(again["session_state"], "off")
        self.assertFalse(again.get("changed", False))
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(len(list((self.root / "model-perf").glob("*.corrupt-*"))), 1)

    def test_the_same_with_the_row_ending_without_a_newline_still_works(self):
        self.path.write_bytes(self.before.rstrip(b"\r\n"))
        self.assertEqual(self.ok(self.root, "u1", "sC", "off")["session_state"], "off")
        self.assertEqual(self.ok(self.root, "u1", "sC", "status")["session_state"], "off")


class ModelKeyTests(unittest.TestCase):

    def test_key_strips_casefolds_drops_vendor_prefix_and_preserves_trailing_date(self):
        for value, expected in (("  Claude-Sonnet-5-5  ", "claude-sonnet-5-5"),
                                ("anthropic/claude-sonnet-5-5-20261101", "claude-sonnet-5-5-20261101"),
                                ("openai/GPT-6.1-Terra", "gpt-6.1-terra"),
                                ("a/b/model-1", "model-1"),
                                ("terra-v1-20261101", "terra-v1-20261101"),
                                ("terra-v1-2026110", "terra-v1-2026110"),
                                ("terra-v1-202611011", "terra-v1-202611011"),
                                ("terra-v2", "terra-v2")):
            with self.subTest(value=value):
                self.assertEqual(performance._model_key(value), expected)

    def test_effort_normalisation_matches_the_guards(self):
        for value, expected in (("Extra High", "xhigh"), ("extra-high", "xhigh"), (" Low ", "low"),
                                ("MED", "medium"), ("high", "high"), ("x_high", "xhigh")):
            with self.subTest(value=value):
                self.assertEqual(performance._normalize_effort(value), expected)


class ModelIdCanonicalisationTests(ControllerCase):

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def prepare(self, terra="terra-v1", sol="sol-v1", **extra):
        return self.engine.prepare("s1", "codex", "executor", "low", {"terra": terra, "sol": sol},
                                   list(range(6)), **extra)

    def assess(self, run, model=None, effort=None, execution="e1", **extra):
        return self.engine.assess(run["run_id"], 4, run["model_id"] if model is None else model,
                                  run["effort"] if effort is None else effort, execution, True, **extra)

    def test_alternating_spellings_of_one_model_stay_in_one_epoch(self):
        first = self.prepare(terra="terra-v1-20261101")
        spellings = ("Terra-V1-20261101", "openai/TERRA-V1-20261101", " terra-v1-20261101 ")
        for spelling in spellings:
            run = self.prepare(terra=spelling)
            self.assertEqual(run["epoch"], first["epoch"], spelling)
            self.assertEqual(run["model_id"], "terra-v1-20261101", "the stored id is substituted")
            self.assertEqual(run["models"]["terra"], "terra-v1-20261101")
        transitions = [row for row in self.engine._load() if row["event_type"] == "transition"]
        self.assertEqual(len(transitions), 1)

    def test_output_echoes_what_the_host_reported_without_storing_it(self):
        self.prepare(terra="terra-v1-20261101")
        run = self.prepare(terra="OpenAI/Terra-V1-20261101")
        self.assertEqual(run["reported_model_ids"], {"terra": "OpenAI/Terra-V1-20261101"})
        self.assertNotIn("reported_model_ids", self.prepare(terra="terra-v1-20261101"))
        self.assertNotIn(b"reported_model", self.engine.path.read_bytes())
        self.assertNotIn(b"Terra-V1-2026", self.engine.path.read_bytes())

    def test_a_genuinely_different_model_still_starts_a_new_epoch_and_reverts_stay_refused(self):
        first = self.prepare()
        moved = self.prepare(terra="terra-v2-20261201")
        self.assertNotEqual(moved["epoch"], first["epoch"])
        self.assertEqual(moved["reason"], "model_version_changed")
        self.assertEqual(self.prepare(terra="Terra-V2-20261201")["epoch"], moved["epoch"])
        for spelling in ("terra-v1", "openai/TERRA-V1"):
            with self.subTest(spelling=spelling):
                with self.assertRaisesRegex(ValueError, "model revert refused"):
                    self.prepare(terra=spelling)
        self.assertEqual(self.prepare(terra="terra-v1", allow_model_revert=True)["reason"], "model_version_changed")
        with self.subTest(change="explicit snapshot date only"):
            first = self.prepare(terra="terra-v1-20261101")
            second = self.prepare(terra="terra-v1-20261201")
            self.assertNotEqual(first["epoch"], second["epoch"])
            self.assertEqual(second["model_id"], "terra-v1-20261201")
            self.assertEqual(second["reason"], "model_version_changed")

    def test_assess_accepts_equivalent_spellings_and_normalises_effort(self):
        run = self.prepare(terra="terra-v1-20261101")
        result = self.assess(run, model="openai/Terra-V1-20261101", effort=" LOW ")
        self.assertTrue(result["eligible"], result["exclusions"])
        self.assertEqual(result["reported_model_id"], "openai/Terra-V1-20261101")
        stored = [row for row in self.engine._load() if row["event_type"] == "assessment"][-1]["data"]["request"]
        self.assertEqual((stored["effective_model_id"], stored["effective_effort"]), ("terra-v1-20261101", "low"))
        self.assertNotIn(b"reported_", self.engine.path.read_bytes())
        # The same assessment repeated with another spelling is idempotent.
        again = self.assess(run, model="terra-v1-20261101", effort="low")
        self.assertEqual(again["eligible"], True)

    def test_assess_still_flags_a_different_model_or_effort(self):
        run = self.prepare()
        self.assertEqual(self.assess(run, model="terra-v2")["exclusions"], ["receipt_mismatch"])
        other = self.prepare()
        self.assertEqual(self.assess(other, effort="medium", execution="e2")["exclusions"], ["receipt_mismatch"])
        self.assertNotIn("reported_model_id", self.assess(self.prepare(), execution="e3"))
        with self.subTest(mismatch="explicit snapshot date only"):
            run = self.prepare(terra="terra-v1-20261101")
            outcome = self.assess(run, model="openai/Terra-V1-20261201", execution="e4")
            self.assertEqual(outcome["exclusions"], ["receipt_mismatch"])
            self.assertFalse(outcome["eligible"])
            self.assertIsNone(outcome["transition"])

    def test_extra_high_is_xhigh(self):
        run = self.engine.prepare("s1", "codex", "advisor", None, {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2], advice_level="super_high")
        self.assertEqual(run["effort"], "xhigh")
        result = self.assess(run, model="ASTRA-V1", effort="Extra High")
        self.assertTrue(result["eligible"], result["exclusions"])


class AssessSessionTests(ControllerCase):

    def assess_request(self, run):
        return dict(run_id=run["run_id"], score=4, effective_model_id=run["model_id"],
                    effective_effort=run["effort"], execution_id="e1", verified=True)

    def test_assess_from_another_session_is_accepted_and_flagged_in_the_output_only(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "u1", "s1", "on")
        run = self.ok(root, "u1", "s1", "prepare", request=self.prepare_request())
        before = self.ledger(root, "u1").read_bytes()
        result = self.ok(root, "u1", "other-session", "assess", request=self.assess_request(run))
        self.assertTrue(result["eligible"])
        self.assertIs(result["assessed_from_other_session"], True)
        self.assertNotIn(b"assessed_from_other_session", self.ledger(root, "u1").read_bytes())
        self.assertTrue(self.ledger(root, "u1").read_bytes().startswith(before))

    def test_assess_from_the_preparing_session_has_no_flag(self):
        root = self.base / "proj"
        root.mkdir()
        self.ok(root, "u1", "s1", "on")
        run = self.ok(root, "u1", "s1", "prepare", request=self.prepare_request())
        result = self.ok(root, "u1", "s1", "assess", request=self.assess_request(run))
        self.assertNotIn("assessed_from_other_session", result)
        # Repeating the same assessment from another session is idempotent and flagged.
        again = self.ok(root, "u1", "s2", "assess", request=self.assess_request(run))
        self.assertIs(again["assessed_from_other_session"], True)


class PendingRunNoticeTests(ControllerCase):

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")
        self.run = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        self.entry = dict(run=self.run["run_id"], role="executor", tier="low", model="terra-v1")

    def test_off_lists_the_pending_runs_that_became_ineligible_and_hints_to_assess_first(self):
        result = self.ok(self.root, "u1", "s1", "off")
        self.assertEqual(result["pending_runs_now_ineligible"], [self.entry])
        self.assertIn("assess", result["pending_runs_hint"])
        self.assertNotIn("stale_runs", result)

    def test_re_on_lists_them_as_stale_and_status_shows_both_states(self):
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertNotIn("pending_runs_now_ineligible", status)
        self.assertNotIn("stale_runs", status)
        self.ok(self.root, "u1", "s1", "off")
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs_now_ineligible"], [self.entry])
        again = self.ok(self.root, "u1", "s1", "on")
        self.assertEqual(again["stale_runs"], [self.entry])
        self.assertNotIn("pending_runs_now_ineligible", again)
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["stale_runs"], [self.entry])

    def test_assessed_runs_and_other_sessions_are_not_listed(self):
        self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=self.run["run_id"], score=4, effective_model_id="terra-v1", effective_effort="low",
            execution_id="e1", verified=True))
        self.ok(self.root, "u1", "s2", "on")
        other = self.ok(self.root, "u1", "s2", "prepare", request=self.prepare_request())
        off = self.ok(self.root, "u1", "s1", "off")
        self.assertNotIn("pending_runs_now_ineligible", off)
        self.assertEqual(self.ok(self.root, "u1", "s2", "status").get("stale_runs"), None)
        self.assertEqual(self.run["run_id"] != other["run_id"], True)

    def test_assessing_a_stale_run_removes_it_from_the_notice(self):
        self.ok(self.root, "u1", "s1", "off")
        self.ok(self.root, "u1", "s1", "on")
        late = self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=self.run["run_id"], score=4, effective_model_id="terra-v1", effective_effort="low",
            execution_id="e1", verified=True))
        self.assertEqual(late["exclusions"], ["session_disabled_or_changed"])
        self.assertNotIn("stale_runs", self.ok(self.root, "u1", "s1", "status"))


class CodexGuardTrustTests(ControllerCase):
    KEY = 'optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0'

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.codex_home = self.base / "codex-home"
        self.codex_home.mkdir()
        self.config = self.codex_home / "config.toml"
        self.env_extra = {"CODEX_HOME": str(self.codex_home)}

    def run_on(self, *arguments, session="s1"):
        return self.ok(self.root, "u1", session, "--platform", "codex", *arguments, env=self.env_extra)

    def test_key_absent_is_untrusted_with_the_exact_instruction_and_the_self_test(self):
        self.config.write_text('[hooks.state."context-mode@context-mode:.codex-plugin/hooks.json:pre_tool_use:0:0"]\n'
                               'trusted_hash = "sha256:1"\n'
                               '[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0"]\n'
                               'trusted_hash = "sha256:2"\n', encoding="utf-8")
        result = self.run_on("on")
        self.assertEqual(result["guard_trust"], "untrusted")
        text = result["guard_trust_instruction"]
        for needle in ("Hooks need review", "`t`", "new Codex session", "/hooks", "ox_guard_selftest",
                       "Optimax guard active"):
            self.assertIn(needle, text)
        self.assertEqual(result["guard_self_test"]["task_name"], "ox_guard_selftest")
        self.assertTrue(result["guard_self_test"]["required"])
        self.assertEqual(result["guard_self_test"]["expect_deny_containing"], "Optimax guard active")
        self.assertIn("ox_guard_selftest", result["guard_self_test"]["instruction"])

    def test_key_present_is_unverified_for_any_marketplace_and_status_reports_it_too(self):
        for marketplace in ("alo-labs-codex", "optimax-local", "some.other_market-1"):
            with self.subTest(marketplace=marketplace):
                self.config.write_text('[hooks.state."optimax@%s:hooks/hooks.json:pre_tool_use:0:0"]\n'
                                       'trusted_hash = "sha256:abc"\n' % marketplace, encoding="utf-8")
                self.assertEqual(self.run_on("status")["guard_trust"], "unverified")
        self.assertEqual(self.run_on("on")["guard_trust"], "unverified")
        self.assertIn("ox_guard_selftest", self.run_on("on")["guard_self_test"]["instruction"])

    def test_commented_or_look_alike_entries_do_not_count(self):
        self.config.write_text('# [hooks.state."%s"]\n'
                               '[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use"]\n'
                               '[hooks.state."xoptimax@m:hooks/hooks.json:pre_tool_use:0:0"]\n'
                               '[hooks.state."optimax@m:.codex-plugin/hooks.json:pre_tool_use:0:0"]\n' % self.KEY,
                               encoding="utf-8")
        self.assertEqual(self.run_on("status")["guard_trust"], "untrusted")

    def test_a_missing_config_is_untrusted_an_unreadable_or_oversized_one_is_unknown_never_trusted(self):
        missing = self.run_on("status")  # no config.toml: Codex has trusted nothing
        self.assertEqual(missing["guard_trust"], "untrusted")
        self.assertEqual(set(missing["hooks_trust"].values()), {"untrusted"})
        self.assertIn("no Codex config", missing["guard_trust_instruction"])
        self.config.mkdir()  # a directory where the file should be
        self.assertEqual(self.run_on("status")["guard_trust"], "unknown")
        self.config.rmdir()
        self.config.write_text('[hooks.state."%s"]\n' % self.KEY + "#" * (3 << 20), encoding="utf-8")
        result = self.run_on("status")
        self.assertEqual(result["guard_trust"], "unknown")
        self.assertIn("ox_guard_selftest", result["guard_self_test"]["instruction"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX named pipes")
    def test_fifo_config_does_not_block_the_output_only_probe(self):
        os.mkfifo(self.config)
        command = [sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "u1",
                   "--session", "s1", "--platform", "codex", "status"]
        try:
            done = subprocess.run(command, env=dict(os.environ, HOME=str(self.home), **self.env_extra),
                                  capture_output=True, text=True, timeout=2)
        except subprocess.TimeoutExpired:
            self.fail("Codex status blocked on a FIFO config.toml with no writer")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["guard_trust"], "unknown")
        self.assertEqual(set(result["hooks_trust"].values()), {"unknown"})
        self.assertFalse(self.ledger(self.root, "u1").exists())

    def test_codex_home_defaults_to_dot_codex_in_the_home_directory(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "config.toml").write_text('[hooks.state."%s"]\n' % self.KEY, encoding="utf-8")
        result = self.ok(self.root, "u1", "s1", "--platform", "codex", "status")
        self.assertEqual(result["guard_trust"], "unverified")

    def test_nothing_is_added_for_other_platforms_and_the_file_is_never_written(self):
        self.config.write_text('[hooks.state."%s"]\n' % self.KEY, encoding="utf-8")
        before = (self.config.read_bytes(), self.config.stat().st_mtime_ns, sorted(os.listdir(self.codex_home)))
        for arguments in (("status",), ("--platform", "claude", "status"), ("--platform", "claude", "on")):
            result = self.ok(self.root, "u1", "s1", *arguments, env=self.env_extra)
            self.assertNotIn("guard_trust", result)
            self.assertNotIn("guard_self_test", result)
        self.run_on("on")
        self.run_on("status")
        self.assertEqual((self.config.read_bytes(), self.config.stat().st_mtime_ns,
                          sorted(os.listdir(self.codex_home))), before)
        os.remove(self.config)
        self.run_on("status")
        self.assertFalse(self.config.exists(), "a missing config.toml is not created")


def assessment_rows(path):
    """(request, result) of every assessment row in a ledger file."""
    with open(path, newline="", encoding="utf-8") as stream:
        rows = [row for row in csv.DictReader(stream) if row["event_type"] == "assessment"]
    return [json.loads(row["data"]) for row in rows]


class AbandonTests(ControllerCase):
    """`abandon <run_id>`: a normal, excluded assessment so a skipped run stops showing as pending."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        (self.root / ".git").mkdir()  # keep root discovery inside this fixture
        self.ok(self.root, "u1", "s1", "on")
        self.run = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())

    def prepare_claude_abandon(self):
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude")
        return self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="claude", role="executor", tier="low", available_steps=list(range(8)),
            models={name: name + "-test" for name in ("haiku", "sonnet", "opus", "fable")}))

    def claude_transcript(self, agent, *prompts, session="s1", project="fixture"):
        directory = self.home / ".claude" / "projects" / project / session / "subagents"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ("agent-" + agent + ".jsonl")
        path.write_text("".join(json.dumps(dict(type="user", agentId=agent, message={"content": content})) + "\n"
                                for content in prompts), encoding="utf-8")
        return path

    def test_claude_abandon_resolves_only_the_exact_initial_marker_in_the_run_session(self):
        run = self.prepare_claude_abandon()
        marker = "optimax-run: " + run["run_id"]
        self.claude_transcript("a-hit", [{"type": "text", "text": "Role: executor\n`" + marker + "`\nScope: x"}])
        self.claude_transcript("a-other-session", marker, session="other")
        self.claude_transcript("a-later", "original brief", marker)
        self.claude_transcript("a-near-miss", "example: " + marker)
        self.claude_transcript("a-fenced", "```\n" + marker + "\n```")
        closed = self.ok(self.root, "u1", "other", "abandon", run["run_id"])
        self.assertEqual(closed["execution_id"], "abandoned-" + run["run_id"] + ":a-hit")
        self.assertTrue(closed["abandoned_from_other_session"])
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertEqual([item["run_id"] for item in status["pending_runs"]], [self.run["run_id"]])
        self.assertEqual(status.get("unverified_runs", []), [])

    @_hostcase.needs_symlinks
    def test_claude_abandon_refuses_missing_or_ambiguous_evidence_and_accepts_no_helper(self):
        run = self.prepare_claude_abandon()
        run_id = run["run_id"]
        marker = "optimax-run: " + run_id
        before = self.ledger(self.root, "u1").read_bytes()
        outside = self.claude_transcript("a-linked", marker, session="other")
        link = self.claude_transcript("a-link", "")
        link.unlink()
        link.symlink_to(outside)
        for detail in ("no subagent", "more than one"):
            with self.subTest(detail=detail):
                if detail == "more than one":
                    self.claude_transcript("a-first", marker)
                    self.claude_transcript("a-first", marker, project="second-fixture")
                done = self.cli(self.root, "u1", "s1", "abandon", run_id)
                self.assertEqual(done.returncode, 1, done.stdout)
                for text in (detail, "--agent-id", "--no-helper-id"):
                    self.assertIn(text, done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        closed = self.ok(self.root, "u1", "s1", "abandon", run_id, "--no-helper-id")
        self.assertEqual(closed["execution_id"], "abandoned-" + run_id)

    def test_claude_abandon_refuses_conflicting_or_invalid_identity(self):
        run = self.prepare_claude_abandon()
        self.claude_transcript("a-wrong", "optimax-run: " + self.run["run_id"])
        before = self.ledger(self.root, "u1").read_bytes()
        for flags, message in ((["--agent-id", "a-wrong"], "conflicts"),
                               (["--agent-id", "a/b"], "--agent-id must match"),
                               (["--agent-id", "a" * 129], "--agent-id must match"),
                               (["--task-name", "worker"], "--task-name is only valid for a Codex run"),
                               (["--agent-id", "a-right", "--no-helper-id"], "not allowed with")):
            with self.subTest(flags=flags):
                done = self.cli(self.root, "u1", "s1", "abandon", run["run_id"], *flags)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(message, done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        self.claude_transcript("a-right", "optimax-run: " + run["run_id"])
        self.ok(self.root, "u1", "s1", "abandon", run["run_id"], "--agent-id", "a-right")

    def test_codex_abandon_accepts_a_labeled_task_name_with_the_reservation_token(self):
        run_id = self.run["run_id"]
        marker = self.run["task_name_marker"]
        before = self.ledger(self.root, "u1").read_bytes()
        for flags, message in ((["--task-name", marker + "/wrong"], "reservation token"),
                               (["--task-name", "/root?/" + marker], "reservation token"),
                               (["--agent-id", "a-helper"], "--agent-id is only valid for a Claude run")):
            with self.subTest(flags=flags):
                done = self.cli(self.root, "u1", "s1", "abandon", run_id, *flags)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(message, done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        label = "/root/" + marker + "_tests"
        closed = self.ok(self.root, "u1", "s1", "abandon", run_id, "--task-name", label)
        self.assertEqual(closed["execution_id"], "abandoned-" + run_id + ":" + label)

    def test_assess_reserves_abandoned_sentinels_on_new_writes(self):
        run_id = self.run["run_id"]
        before = self.ledger(self.root, "u1").read_bytes()
        for suffix in ("", ":" + self.run["task_name_marker"], ":", ":invalid target"):
            with self.subTest(suffix=suffix):
                request = dict(run_id=run_id, score=0, effective_model_id=self.run["model_id"],
                               effective_effort=self.run["effort"], execution_id="abandoned-" + run_id + suffix,
                               verified=False)
                done = self.cli(self.root, "u1", "s1", "assess", request=request)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("execution_id is reserved for abandon", done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_abandon_appends_a_zero_score_unverified_assessment_with_the_runs_own_model_and_effort(self):
        result = self.ok(self.root, "u1", "s1", "abandon", self.run["run_id"], "--no-helper-id")
        self.assertIs(result["abandoned"], True)
        self.assertEqual(result["run_id"], self.run["run_id"])
        self.assertIs(result["eligible"], False)
        self.assertIn("unverified", result["exclusions"])
        (data,) = assessment_rows(self.ledger(self.root, "u1"))
        self.assertEqual(data["request"], dict(
            run_id=self.run["run_id"], score=0, effective_model_id=self.run["model_id"],
            effective_effort=self.run["effort"], execution_id="abandoned-" + self.run["run_id"], verified=False))
        self.assertIs(data["attribution"]["verified"], False)
        self.assertEqual(data["attribution"]["score"], 0)

    def test_codex_abandon_defaults_to_the_canonical_task_selector(self):
        result = self.ok(self.root, "u1", "s1", "abandon", self.run["run_id"])
        self.assertEqual(result["execution_id"], "abandoned-" + self.run["run_id"] + ":" + self.run["task_name_marker"])

    def test_an_abandoned_run_is_no_longer_pending_and_never_enters_a_window(self):
        self.ok(self.root, "u1", "s1", "abandon", self.run["run_id"])
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertEqual(status["pending_runs"], [])
        for track in status["tracks"]:
            self.assertEqual(track["window_run_ids"], [])
            self.assertEqual(track["eligible_count"], 0)

    def test_reason_is_echoed_in_the_output_and_never_stored(self):
        result = self.ok(self.root, "u1", "s1", "abandon", self.run["run_id"], "--reason", "helper never started")
        self.assertEqual(result["reason"], "helper never started")
        self.assertNotIn(b"helper never started", self.ledger(self.root, "u1").read_bytes())
        self.assertNotIn(b'"reason":"helper', self.ledger(self.root, "u1").read_bytes())

    def test_an_assessed_run_is_refused_and_nothing_is_written(self):
        self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=self.run["run_id"], score=4, effective_model_id=self.run["model_id"],
            effective_effort=self.run["effort"], execution_id="e1", verified=True))
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.cli(self.root, "u1", "s1", "abandon", self.run["run_id"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("already assessed", done.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_abandoning_twice_is_refused_the_second_time(self):
        self.ok(self.root, "u1", "s1", "abandon", self.run["run_id"])
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.cli(self.root, "u1", "s1", "abandon", self.run["run_id"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("already assessed", done.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_a_run_of_another_user_is_refused_with_a_message_naming_the_ledgers(self):
        self.ok(self.root, "u2", "t1", "on")
        other = self.ok(self.root, "u2", "t1", "prepare", request=self.prepare_request())
        before = self.ledger(self.root, "u2").read_bytes()
        done = self.cli(self.root, "u1", "s1", "abandon", other["run_id"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("not in this ledger", done.stderr)
        self.assertIn("u1-model-perf.csv", done.stderr)
        self.assertIn("another user", done.stderr)
        self.assertEqual(self.ledger(self.root, "u2").read_bytes(), before)
        self.assertEqual(assessment_rows(self.ledger(self.root, "u1")), [])

    def test_an_unknown_run_is_refused_the_same_way(self):
        done = self.cli(self.root, "u1", "s1", "abandon", "0" * 32)
        self.assertEqual(done.returncode, 1)
        self.assertIn("not in this ledger", done.stderr)

    def test_a_run_id_is_required_and_reason_is_abandon_only(self):
        done = self.cli(self.root, "u1", "s1", "abandon")
        self.assertEqual(done.returncode, 1)
        self.assertIn("run_id", done.stderr)
        done = self.cli(self.root, "u1", "s1", "status", "--reason", "x")
        self.assertEqual(done.returncode, 1)
        self.assertIn("--reason is only valid for abandon", done.stderr)

    def test_abandon_works_from_any_session_and_after_the_session_was_turned_off(self):
        self.ok(self.root, "u1", "s1", "off")
        result = self.ok(self.root, "u1", "other", "abandon", self.run["run_id"])
        self.assertIs(result["abandoned"], True)
        self.assertIn("session_disabled_or_changed", result["exclusions"])
        self.assertEqual(self.ok(self.root, "u1", "s1", "status").get("pending_runs_now_ineligible"), None)

    def test_abandon_checks_the_session_grammar_like_the_other_commands(self):
        """PX-C2R1-06: a session the guard and the receipt command would not accept is refused, nothing is written."""
        before = self.ledger(self.root, "u1").read_bytes()
        for session in ("bad session", "a/b", "x" * 129, ".."):
            with self.subTest(session=session):
                done = self.cli(self.root, "u1", session, "abandon", self.run["run_id"])
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("session must be 1 to 128 characters", done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_abandon_from_another_session_says_so_under_its_own_name(self):
        result = self.ok(self.root, "u1", "other", "abandon", self.run["run_id"])
        self.assertIs(result["abandoned_from_other_session"], True)
        self.assertNotIn("assessed_from_other_session", result)
        self.assertNotIn(b"from_other_session", self.ledger(self.root, "u1").read_bytes())

    def test_abandon_on_a_damaged_ledger_gives_the_precise_message(self):
        path = self.ledger(self.root, "u1")
        path.write_bytes(path.read_bytes() + b"garbage,row\r\n")
        done = self.cli(self.root, "u1", "s1", "abandon", self.run["run_id"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("doctor", done.stderr)


class AssessErrorTests(ControllerCase):
    """0.7.6 N4: `assess` says first that a run is already assessed, then names every missing receipt field with the
    command that yields it; no raw Python TypeError text reaches the user from any request command."""

    RAW = ("Engine.", "positional argument", "keyword argument", "TypeError", "Traceback", "NoneType")

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")
        self.run = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())

    def request(self, run=None, **changes):
        run = run or self.run
        request = dict(run_id=run["run_id"], score=4, effective_model_id=run["model_id"],
                       effective_effort=run["effort"], execution_id="e1", verified=True)
        request.update(changes)
        return {key: value for key, value in request.items() if value is not None}

    def assert_one_clean_line(self, done):
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(done.stdout, "")
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        for raw in self.RAW:
            self.assertNotIn(raw, done.stderr)

    def assess_without(self, *names, run=None):
        return self.cli(self.root, "u1", "s1", "assess", request=self.request(run, **{name: None for name in names}))

    def test_missing_receipt_fields_are_named_with_the_codex_receipt_command(self):
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.assess_without("effective_model_id", "effective_effort", "execution_id")
        self.assert_one_clean_line(done)
        self.assertIn("error: assess needs effective_model_id, effective_effort and execution_id from the helper's "
                      "receipt: python3 -I -B ", done.stderr)
        self.assertIn("%s codex --parent-thread %s --task-name /root/ox_%s --since " % (_hostcase.quote(SCRIPT.with_name("receipt.py")), _hostcase.quote("s1"), self.run["run_id"][:12]),
                      done.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_legacy_run_refusal_prints_receipt_commands_receipt_py_accepts(self):
        """r5emd/F-C1a-1: a run whose own session is a legacy id (`sess/123`) gets an assess
        refusal whose receipt commands `receipt.py` accepts: Claude by `--agent-id` alone
        (it globs every session), Codex with `--parent-thread` left for the parent's thread
        id, never the legacy id -- plus the requested-only/`abandon` fallback."""
        claude_run = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="claude", role="executor", tier="low", models=CLAUDE_MODELS,
            available_steps=list(range(7))))
        ledger = self.ledger(self.root, "u1")
        records = read_records(ledger)
        rewritten = []
        for row in records:
            row = list(row)
            if row and '"session":"s1"' in row[-1]:
                row[-1] = row[-1].replace('"session":"s1"', '"session":"sess/123"')
            rewritten.append(row)
        self.assertTrue(any('"session":"sess/123"' in row[-1] for row in rewritten))
        write_records(ledger, rewritten)
        for run, host in ((self.run, "codex"), (claude_run, "claude")):
            with self.subTest(host=host):
                done = self.assess_without("effective_model_id", "effective_effort", "execution_id", run=run)
                self.assert_one_clean_line(done)
                self.assertIn("assess needs effective_model_id, effective_effort and execution_id from the "
                              "helper's receipt: ", done.stderr)
                self.assertIn("if no receipt can be found, report requested-only attribution and use `abandon`",
                              done.stderr)
                self.assertNotIn("sess/123", done.stderr)
                if host == "claude":
                    self.assertIn("claude --agent-id <agentId>", done.stderr)
                    self.assertNotIn("--session-id", done.stderr)
                    self.assertNotIn("--run-id", done.stderr)
                    # The filled command runs as printed (against this fixture transcript)
                    # and is not refused as `invalid_argument` for carrying the legacy id.
                    printed = done.stderr.split("receipt: ", 1)[1]
                    printed = printed.split("; if no receipt can be found", 1)[0].strip()
                    filled = printed.replace("<agentId>", "a3e0dfe24d022cad5")
                    projects = Path(__file__).resolve().parents[1] / "tests/fixtures/receipt/claude/projects"
                    words = _hostcase.split(filled)
                    self.assertEqual(words[:3], ["python3", "-I", "-B"])
                    found = subprocess.run([sys.executable] + words[1:] + ["--projects-dir", str(projects)],
                                           capture_output=True, text=True, timeout=60, env=self.env)
                    self.assertNotEqual(found.returncode, 1, found.stderr)
                    self.assertEqual(found.returncode, 0, found.stderr)
                    self.assertEqual(json.loads(found.stdout)["execution_id"], "a3e0dfe24d022cad5")
                else:
                    self.assertIn("--parent-thread <parent thread id>", done.stderr)
                    self.assertIn("--task-name /root/ox_%s" % run["run_id"][:12], done.stderr)

    def test_only_the_missing_field_is_named(self):
        done = self.assess_without("execution_id")
        self.assert_one_clean_line(done)
        self.assertIn("assess needs execution_id from the helper's receipt: ", done.stderr)
        self.assertNotIn("effective_model_id", done.stderr)

    def test_the_command_is_the_claude_one_for_a_claude_run(self):
        claude = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="claude", role="executor", tier="low", models=CLAUDE_MODELS, available_steps=list(range(7))))
        done = self.assess_without("effective_model_id", "execution_id", run=claude)
        self.assert_one_clean_line(done)
        self.assertIn("assess needs effective_model_id and execution_id from the helper's receipt: ", done.stderr)
        self.assertIn("%s claude --session-id %s --run-id " % (_hostcase.quote(SCRIPT.with_name("receipt.py")), _hostcase.quote("s1")) + claude["run_id"], done.stderr)
        self.assertNotIn("codex", done.stderr)

    def test_an_invalid_receipt_field_is_reported_like_a_missing_one(self):
        for value in ("", "   ", 5, ["x"], {"a": 1}, True):
            with self.subTest(value=value):
                done = self.cli(self.root, "u1", "s1", "assess", request=self.request(execution_id=value))
                self.assert_one_clean_line(done)
                self.assertIn("assess needs execution_id from the helper's receipt: ", done.stderr)

    def test_new_assess_rejects_placeholders_without_closing_or_writing_the_run(self):
        ledger = self.ledger(self.root, "u1")
        before = ledger.read_bytes()
        for field in ("run_id", "effective_model_id", "effective_effort", "execution_id"):
            for value in ("<from the receipt>", "  &lt;integer 0-5&gt;  "):
                with self.subTest(field=field, value=value):
                    done = self.cli(self.root, "u1", "s1", "assess", "--json",
                                    json.dumps(self.request(**{field: value, "verified": False})))
                    self.assert_one_clean_line(done)
                    self.assertIn(field, done.stderr)
                    self.assertIn("placeholder", done.stderr)
                    self.assertEqual(ledger.read_bytes(), before)
                    self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs"][0]["run_id"],
                                     self.run["run_id"])

    def test_assess_placeholder_rejection_does_not_change_historical_replay(self):
        engine = Engine(self.root, "u1")
        request = self.request(execution_id="<from the receipt>", verified=False)
        with engine._locked() as access:
            rows = engine._load(access)
            engine._append_assessment(rows, engine._state(rows), request)
            engine._commit(rows, access)
        ledger = self.ledger(self.root, "u1")
        before = ledger.read_bytes()
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs"], [])
        self.assertEqual(self.ok(self.root, "u1", "s1", "assess", request=request)["exclusions"], ["unverified"])
        self.assertEqual(ledger.read_bytes(), before)

    def test_an_unknown_run_with_missing_fields_still_gets_the_receipt_line(self):
        done = self.cli(self.root, "u1", "s1", "assess", request=dict(run_id="0" * 32, score=3, verified=False))
        self.assert_one_clean_line(done)
        self.assertIn("assess needs effective_model_id, effective_effort and execution_id from the helper's "
                      "receipt: ", done.stderr)
        self.assertIn("receipt.py", done.stderr)

    def test_a_missing_field_and_a_bad_score_are_both_named_in_one_line(self):
        """P2a-C2R1-02: the gap no longer hides a bad score or verified."""
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.cli(self.root, "u1", "s1", "assess", request=self.request(execution_id=None, score=9))
        self.assert_one_clean_line(done)
        self.assertIn("score must be an integer from 0 to 5", done.stderr)
        self.assertIn("assess needs execution_id from the helper's receipt: ", done.stderr)
        both = self.cli(self.root, "u1", "s1", "assess",
                        request=self.request(effective_effort=None, score="x", verified="yes"))
        self.assert_one_clean_line(both)
        self.assertIn("score must be an integer from 0 to 5; verified must be a boolean", both.stderr)
        self.assertIn("assess needs effective_effort from the helper's receipt: ", both.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_an_empty_request_names_every_field_and_still_no_python_text(self):
        done = self.cli(self.root, "u1", "s1", "assess", request={})
        self.assert_one_clean_line(done)
        for name in ("run_id", "score", "verified", "effective_model_id", "effective_effort", "execution_id"):
            self.assertIn(name, done.stderr)

    def test_an_unknown_or_reserved_field_is_refused_cleanly(self):
        for extra in ({"foo": 1}, {"session": "other"}, {"platform_hint": "codex"}):
            with self.subTest(extra=extra):
                done = self.cli(self.root, "u1", "s1", "assess", request=dict(self.request(), **extra))
                self.assert_one_clean_line(done)
                self.assertIn("assess does not accept %s" % list(extra)[0], done.stderr)

    def test_an_assessed_run_is_reported_before_the_fields_are_checked(self):
        first = self.ok(self.root, "u1", "s1", "assess", request=self.request(score=4, verified=True))
        (data,) = assessment_rows(self.ledger(self.root, "u1"))
        stamp = data["attribution"]["timestamp"]
        before = self.ledger(self.root, "u1").read_bytes()
        expected = "run %s is already assessed (score 4, verified true, %s); nothing recorded" % (
            self.run["run_id"], stamp)
        for case, request in (
                ("missing receipt", self.request(effective_model_id=None, effective_effort=None, execution_id=None)),
                ("only run_id", dict(run_id=self.run["run_id"])),
                ("bad receipt value", self.request(execution_id="")),
                ("bad score", self.request(score=9))):
            with self.subTest(case=case):
                done = self.cli(self.root, "u1", "s1", "assess", request=request)
                self.assert_one_clean_line(done)
                self.assertEqual(done.stderr.strip(), "error: " + expected)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        self.assertTrue(first["eligible"])

    def test_an_identical_resubmission_is_still_idempotent_and_a_conflicting_one_still_refused(self):
        first = self.ok(self.root, "u1", "s1", "assess", request=self.request())
        before = self.ledger(self.root, "u1").read_bytes()
        self.assertEqual(self.ok(self.root, "u1", "s1", "assess", request=self.request()), first)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        for changes in (dict(score=3), dict(verified=False), dict(execution_id="e2")):
            with self.subTest(changes=changes):
                done = self.cli(self.root, "u1", "s1", "assess", request=self.request(**changes))
                self.assert_one_clean_line(done)
                self.assertIn("run is already assessed with a different outcome", done.stderr)
                self.assertIn("nothing recorded", done.stderr)
                self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)

    def test_other_request_commands_refuse_a_wrong_field_set_cleanly(self):
        for command, request, expected in (
                ("prepare", {}, "prepare needs platform and role"),
                ("prepare", dict(self.prepare_request(), bogus=1), "prepare does not accept bogus"),
                ("prepare", dict(self.prepare_request(), session="x"), "prepare does not accept session"),
                ("relocate", {}, "relocate needs from_root"),
                ("relocate", {"from_root": "/x", "extra": 1}, "relocate does not accept extra"),
                ("import-history", {}, "import-history needs rows"),
                ("import-history", {"rows": [], "extra": 1}, "import-history does not accept extra")):
            with self.subTest(command=command, request=sorted(request)):
                done = self.cli(self.root, "u1", "s1", command, request=request)
                self.assert_one_clean_line(done)
                self.assertIn(expected, done.stderr)

    def test_a_value_of_the_wrong_type_never_leaks_python_text(self):
        for request in (dict(self.prepare_request(), models=[1]), dict(self.prepare_request(), available_steps="x"),
                        dict(self.prepare_request(), tier={"a": 1}), dict(self.prepare_request(), mode=[])):
            with self.subTest(request=request):
                done = self.cli(self.root, "u1", "s1", "prepare", request=request)
                self.assertEqual(done.returncode, 1)
                for raw in self.RAW:
                    self.assertNotIn(raw, done.stderr)

    def test_a_type_error_from_inside_a_command_is_reported_without_its_python_text(self):
        stderr = io.StringIO()
        with patch.object(Engine, "status", side_effect=TypeError("unsupported operand type(s) for +: 'int' and 'str'")), \
                patch("sys.stderr", stderr), patch("sys.stdout", io.StringIO()):
            code = performance.main(["--root", str(self.root), "--user", "u1", "--session", "s1", "status"])
        self.assertEqual(code, 1)
        self.assertEqual(len(stderr.getvalue().strip().splitlines()), 1)
        self.assertTrue(stderr.getvalue().startswith("error: "))
        for raw in ("operand", "TypeError", "'int'"):
            self.assertNotIn(raw, stderr.getvalue())

    def test_the_engine_raises_value_error_not_type_error(self):
        engine = Engine(self.root, "u1")
        with self.assertRaisesRegex(ValueError, "assess needs execution_id from the helper's receipt"):
            engine.assess(run_id=self.run["run_id"], score=4, effective_model_id="m", effective_effort="e",
                          verified=True, session="s1")
        engine.assess(**dict(self.request(), session="s1"))
        with self.assertRaisesRegex(ValueError, "is already assessed \\(score 4, verified true, .*; nothing recorded"):
            engine.assess(run_id=self.run["run_id"], session="s1")

    def test_a_missing_field_touches_neither_a_fresh_root_nor_a_damaged_ledger(self):
        fresh = self.base / "fresh"
        fresh.mkdir()
        done = self.cli(fresh, "u9", "s1", "assess", request=dict(run_id="a" * 32, score=4, verified=True))
        self.assert_one_clean_line(done)
        self.assertEqual(sorted(path.name for path in fresh.iterdir()), [])
        path = self.ledger(self.root, "u1")
        path.write_bytes(path.read_bytes() + b"garbage,row\r\n")
        damaged = path.read_bytes()
        done = self.assess_without("execution_id")
        self.assert_one_clean_line(done)
        self.assertIn("assess needs execution_id", done.stderr)
        self.assertEqual(path.read_bytes(), damaged)

    def test_a_missing_non_receipt_field_refusal_matches_the_session_state(self):
        # r5exh/F-P1-2: while on, `status` prints both assess templates, so the refusal may point
        # there; off, unset or on a damaged ledger (state unknown), it must name the missing fields
        # and both request forms instead, never `status`.
        all_fields = "run_id, score, effective_model_id, effective_effort, execution_id and verified"
        forms = "on stdin (`assess -`) or inline (`assess --json '<request>'`)"
        with self.subTest(state="on"):
            done = self.cli(self.root, "u1", "s1", "assess", request=self.request(run_id=None))
            self.assert_one_clean_line(done)
            self.assertIn("assess needs run_id in its JSON request (see assess_template or assess_json_template in `status`)",
                          done.stderr)

        def refused(session, missing):
            done = self.cli(self.root, "u1", session, "assess", request=self.request(**missing))
            self.assert_one_clean_line(done)
            return done.stderr

        with self.subTest(state="unset"):
            stderr = refused("s2", dict(run_id=None))
            self.assertIn("assess needs run_id in its JSON request: %s, %s" % (all_fields, forms), stderr)
            self.assertNotIn("status", stderr)
        with self.subTest(state="off"):
            self.ok(self.root, "u1", "s1", "off")
            for missing, field in ((dict(run_id=None), "run_id"), (dict(score=None), "score")):
                with self.subTest(missing=field):
                    stderr = refused("s1", missing)
                    self.assertIn("assess needs %s in its JSON request: %s, %s" % (field, all_fields, forms), stderr)
                    self.assertNotIn("status", stderr)
        with self.subTest(state="damaged"):
            path = self.ledger(self.root, "u1")
            path.write_bytes(path.read_bytes() + b"garbage,row\r\n")
            stderr = refused("s1", dict(run_id=None))
            self.assertIn("assess needs run_id in its JSON request: %s, %s" % (all_fields, forms), stderr)
            self.assertNotIn("status", stderr)


class PendingRunsTests(ControllerCase):

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def entry(self, run, **extra):
        return dict(run_id=run["run_id"], role=run["role"], tier=run["tier"], family=run["family"],
                    model_id=run["model_id"], effort=run["effort"], **extra)

    def listed(self, items):
        """The pending items without `age_seconds` (merged from the cloud branch: seconds since the launch row)."""
        for item in items:
            self.assertIsInstance(item.pop("age_seconds"), int)
        return items

    def test_status_lists_this_sessions_unassessed_runs_with_the_codex_task_marker(self):
        self.ok(self.root, "u1", "s1", "on")
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs"], [])
        run = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        self.assertEqual(self.listed(self.ok(self.root, "u1", "s1", "status")["pending_runs"]),
                         [self.entry(run, task_name_marker="ox_" + run["run_id"][:12])])
        self.assertEqual(self.listed(self.ok(self.root, "u1", "s1", "on")["pending_runs"]),
                         [self.entry(run, task_name_marker=run["task_name_marker"])])

    def test_claude_runs_have_no_task_name_marker(self):
        self.ok(self.root, "u1", "s1", "on")
        run = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="claude", role="executor", tier="low", models=CLAUDE_MODELS, available_steps=list(range(7))))
        (item,) = self.listed(self.ok(self.root, "u1", "s1", "status")["pending_runs"])
        self.assertEqual(item, self.entry(run))
        self.assertNotIn("task_name_marker", item)

    def test_advisor_runs_are_listed_with_a_null_tier(self):
        self.ok(self.root, "u1", "s1", "on")
        run = self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="advisor", models={"sol": "sol-v1", "astra": "astra-v1"},
            available_steps=[0, 1, 2]))
        (item,) = self.ok(self.root, "u1", "s1", "status")["pending_runs"]
        self.assertEqual((item["run_id"], item["role"], item["tier"]), (run["run_id"], "advisor", None))

    def test_assessed_other_session_and_stale_runs_are_not_pending(self):
        self.ok(self.root, "u1", "s1", "on")
        assessed = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        self.ok(self.root, "u1", "s1", "assess", request=dict(
            run_id=assessed["run_id"], score=4, effective_model_id=assessed["model_id"],
            effective_effort=assessed["effort"], execution_id="e1", verified=True))
        self.ok(self.root, "u1", "s2", "on")
        self.ok(self.root, "u1", "s2", "prepare", request=self.prepare_request())
        self.assertEqual(self.ok(self.root, "u1", "s1", "status")["pending_runs"], [])
        stale = self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        self.ok(self.root, "u1", "s1", "off")
        self.ok(self.root, "u1", "s1", "on")
        status = self.ok(self.root, "u1", "s1", "status")
        self.assertEqual(status["pending_runs"], [])  # a re-enabled session is a new generation
        self.assertEqual([item["run"] for item in status["stale_runs"]], [stale["run_id"]])

    def test_nothing_is_stored_for_pending_runs(self):
        self.ok(self.root, "u1", "s1", "on")
        self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        before = self.ledger(self.root, "u1").read_bytes()
        self.ok(self.root, "u1", "s1", "status")
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)


class RequestInputTests(ControllerCase):
    """prepare/assess read the request from stdin (`-`) or --json; a path inside model-perf/ is refused."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.ok(self.root, "u1", "s1", "on")

    def test_prepare_and_assess_read_json_from_stdin(self):
        done = self.cli(self.root, "u1", "s1", "prepare", "-", stdin=json.dumps(self.prepare_request()))
        self.assertEqual(done.returncode, 0, done.stderr)
        run = json.loads(done.stdout)
        done = self.cli(self.root, "u1", "s1", "assess", "-", stdin=json.dumps(dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"], effective_effort=run["effort"],
            execution_id="e1", verified=True)))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["eligible"])

    def test_prepare_and_assess_accept_inline_json(self):
        ledger = self.ledger(self.root, "u1")
        before = ledger.read_bytes()
        for needed, message in ((0, "needed must be a boolean"), (None, "needed must be a boolean"),
                                (False, "needed is only valid for an Advisor"),
                                (True, "needed is only valid for an Advisor")):
            with self.subTest(needed=needed):
                bad = self.cli(self.root, "u1", "s1", "prepare", "--json",
                               json.dumps(self.prepare_request(needed=needed)))
                self.assertEqual(bad.returncode, 1, bad.stdout)
                self.assertIn(message, bad.stderr)
                self.assertEqual(ledger.read_bytes(), before)
        done = self.cli(self.root, "u1", "s1", "prepare", "--json", json.dumps(self.prepare_request()))
        self.assertEqual(done.returncode, 0, done.stderr)
        run = json.loads(done.stdout)
        done = self.cli(self.root, "u1", "s1", "assess", "--json", json.dumps(dict(
            run_id=run["run_id"], score=5, effective_model_id=run["model_id"], effective_effort=run["effort"],
            execution_id="e1", verified=True)))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_stdin_input_is_the_same_as_a_file_for_errors(self):
        for stdin, needle in (("", "empty"), ("[1]", "request must be an object"), ("{not json", "")):
            with self.subTest(stdin=stdin):
                done = self.cli(self.root, "u1", "s1", "prepare", "-", stdin=stdin)
                self.assertEqual(done.returncode, 1)
                self.assertTrue(done.stderr.startswith("error: "))
                self.assertIn(needle, done.stderr)
        done = self.cli(self.root, "u1", "s1", "prepare", "--json", "[1]")
        self.assertEqual(done.returncode, 1)
        self.assertIn("request must be an object", done.stderr)

    def test_a_request_file_and_stdin_with_a_utf8_bom_are_read(self):
        body = json.dumps(self.prepare_request()).encode("utf-8")
        path = self.base / "bom-request.json"
        path.write_bytes(b"\xef\xbb\xbf" + body)
        done = self.cli(self.root, "u1", "s1", "prepare", str(path))
        self.assertEqual(done.returncode, 0, done.stderr)
        command = [sys.executable, "-I", "-B", str(SCRIPT), "--root", str(self.root), "--user", "u1",
                   "--session", "s1", "prepare", "-"]
        done = subprocess.run(command, input=b"\xef\xbb\xbf" + body, capture_output=True, timeout=60,
                              env=dict(self.env))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_request_file_is_capped_like_stdin(self):
        limit = performance._REQUEST_LIMIT
        padding = "x" * (limit + 10)
        path = self.base / "big-request.json"
        path.write_text(json.dumps(dict(self.prepare_request(), note=padding)), encoding="utf-8")
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.cli(self.root, "u1", "s1", "prepare", str(path))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn("request file is larger than %d bytes" % limit, done.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        stdin = self.cli(self.root, "u1", "s1", "prepare", "-", stdin=json.dumps(dict(self.prepare_request(),
                                                                                     note=padding)))
        self.assertEqual(stdin.returncode, 1)
        self.assertIn("request on stdin is larger than", stdin.stderr)

    def test_conflicting_or_misplaced_inputs_are_refused(self):
        done = self.cli(self.root, "u1", "s1", "prepare", "-", "--json", "{}", stdin="{}")
        self.assertEqual(done.returncode, 1)
        self.assertIn("one of", done.stderr)
        done = self.cli(self.root, "u1", "s1", "status", "--json", "{}")
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not accept", done.stderr)
        done = self.cli(self.root, "u1", "s1", "status", "-")
        self.assertEqual(done.returncode, 1)

    def test_a_request_file_inside_model_perf_is_refused_naming_stdin_in_one_line(self):
        inside = self.root / "model-perf" / "request.json"
        inside.write_text(json.dumps(self.prepare_request()), encoding="utf-8")
        before = self.ledger(self.root, "u1").read_bytes()
        done = self.cli(self.root, "u1", "s1", "prepare", str(inside))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn("model-perf", done.stderr)
        self.assertIn("stdin", done.stderr)
        self.assertEqual(self.ledger(self.root, "u1").read_bytes(), before)
        nested = self.root / "model-perf" / "deeper"
        nested.mkdir()
        (nested / "r.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.cli(self.root, "u1", "s1", "assess", str(nested / "r.json")).returncode, 1)

        alternate = self.root / "MODEL-PERF" / inside.name
        ledger = self.ledger(self.root, "u1")
        before = ledger.read_bytes()
        if alternate.exists():  # The two spellings refer to the same directory on this volume.
            for path in (inside, alternate):
                with self.subTest(path=path):
                    done = self.cli(self.root, "u1", "s1", "prepare", str(path))
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn("stdin", done.stderr)
                    self.assertEqual(ledger.read_bytes(), before)
        else:  # On a case-sensitive volume an unrelated uppercase directory is valid.
            alternate.parent.mkdir()
            alternate.write_bytes(inside.read_bytes())
            self.ok(self.root, "u1", "s1", "prepare", str(alternate))

    def test_a_symlink_into_model_perf_is_refused_too_and_an_outside_file_still_works(self):
        inside = self.root / "model-perf" / "request.json"
        inside.write_text(json.dumps(self.prepare_request()), encoding="utf-8")
        link = self.base / "link.json"
        try:
            link.symlink_to(inside)
        except OSError:
            self.skipTest("symlinks unavailable")
        done = self.cli(self.root, "u1", "s1", "prepare", str(link))
        self.assertEqual(done.returncode, 1)
        self.assertIn("stdin", done.stderr)
        self.assertEqual(self.cli(self.root, "u1", "s1", "prepare", request=self.prepare_request()).returncode, 0)


class UserAutoTests(ControllerCase):
    """`--user auto` resolves the id from an activation record; it never scans model-perf/."""

    def setUp(self):
        super().setUp()
        self.root = self.repo("proj")

    def test_a_project_activation_record_supplies_the_user_whatever_its_value(self):
        self.ok(self.root, "alice", "s1", "on", "--scope", "project")
        self.assertEqual(self.ok(self.root, "auto", "s1", "status")["user_id"], "alice")
        self.ok(self.root, "alice", "s1", "off", "--scope", "project")
        result = self.ok(self.root, "auto", "s2", "on")
        self.assertEqual(result["user_id"], "alice")
        self.assertTrue(self.ledger(self.root, "alice").is_file())
        self.assertFalse(self.ledger(self.root, "auto").exists())

    def test_a_user_preference_record_is_used_when_the_project_has_none(self):
        elsewhere = self.repo("elsewhere")
        self.ok(elsewhere, "bob", "s1", "on", "--scope", "user")
        self.assertEqual(self.ok(self.root, "auto", "s1", "status")["user_id"], "bob")

    def test_the_environment_user_wins_when_no_record_names_one(self):
        self.assertEqual(self.ok(self.root, "auto", "s1", "status", env={"OPTIMAX_USER": "carol"})["user_id"],
                         "carol")

    def test_without_any_record_it_is_refused_and_never_guessed_from_model_perf(self):
        self.ok(self.root, "dave", "s1", "on")  # a ledger but no activation record
        (self.root / ".git" / "optimax" / "identity.json").unlink()  # ... and no saved project id (e.g. a cloned ledger)
        before = sorted(os.listdir(self.root / "model-perf"))
        done = self.cli(self.root, "auto", "s2", "status")  # a session no ledger holds (s1 would prove dave)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Ask the user", done.stderr)
        self.assertIn("--user", done.stderr)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), before)

    def test_a_plain_user_value_is_unchanged(self):
        self.assertEqual(self.ok(self.root, "erin", "s1", "status")["user_id"], "erin")

    # 0.7.6 item 11 on Codex: on, status and prepare all resolve the id the same way, with no OPTIMAX_USER.
    def test_codex_on_status_and_prepare_resolve_the_id_from_a_project_record_then_a_user_record(self):
        elsewhere = self.repo("elsewhere")
        self.ok(elsewhere, "bob", "s0", "on", "--scope", "user")  # user preferences record: bob (on)
        self.ok(self.root, "alice", "s0", "off", "--scope", "project")  # project record: alice (off)
        on = self.ok(self.root, "auto", "s1", "--platform", "codex", "on")
        self.assertEqual(on["user_id"], "alice")  # the project record wins, whatever its value
        self.assertEqual(self.ok(self.root, "auto", "s1", "--platform", "codex", "status")["user_id"], "alice")
        self.ok(self.root, "auto", "s1", "--platform", "codex", "prepare", request=self.prepare_request())
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), ["alice-model-perf.csv"])
        self.assertIn(b",launch,alice,codex,executor,low,", self.ledger(self.root, "alice").read_bytes())
        fresh = self.repo("fresh")  # no project record here: the user record (bob) is used
        self.assertEqual(self.ok(fresh, "auto", "s1", "--platform", "codex", "on")["user_id"], "bob")
        self.ok(fresh, "auto", "s1", "--platform", "codex", "prepare", request=self.prepare_request())
        self.assertEqual(sorted(os.listdir(fresh / "model-perf")), ["bob-model-perf.csv"])

    def test_codex_never_takes_the_id_from_the_only_ledger_in_model_perf(self):
        self.ok(self.root, "dave", "s1", "--platform", "codex", "on")  # the only ledger, but no activation record
        (self.root / ".git" / "optimax" / "identity.json").unlink()  # ... and no saved project id
        before = sorted(os.listdir(self.root / "model-perf"))
        for command, extra in (("on", []), ("status", []), ("prepare", [])):
            with self.subTest(command=command):
                done = self.cli(self.root, "auto", "s2", "--platform", "codex", command, *extra,
                                request=self.prepare_request() if command == "prepare" else None)
                self.assertEqual(done.returncode, 1)
                self.assertNotIn("dave", done.stderr)
                self.assertEqual(sorted(os.listdir(self.root / "model-perf")), before)

    def test_no_id_gives_one_ready_command_and_says_what_the_id_is(self):
        for command, platform in (("on", "codex"), ("status", "codex"), ("prepare", "codex"), ("on", "claude")):
            with self.subTest(command=command, platform=platform):
                done = self.cli(self.root, "auto", "s9", "--platform", platform, command)
                self.assertEqual(done.returncode, 1)
                lines = done.stderr.strip().splitlines()
                self.assertEqual(len(lines), 1, done.stderr)
                self.assertTrue(lines[0].startswith("error: --user auto found no user id"))
                self.assertIn("python3 -I -B ", lines[0])
                remedy = ("on --user <your-id> --platform " + platform if command == "on"
                          else "status --user <your-id>")
                self.assertIn("%s --root %s --session %s %s"
                              % (_hostcase.quote(SCRIPT), _hostcase.quote(_hostcase.expected_root(self.root)), _hostcase.quote("s9"), remedy), lines[0])
                self.assertIn("it names their ledger file, model-perf/<id>-model-perf.csv", lines[0])
                self.assertIn("Ask the user once", lines[0])
                self.assertFalse((self.root / "model-perf").exists())

    def test_no_id_for_on_without_a_platform_leaves_the_platform_a_placeholder(self):
        done = self.cli(self.root, "auto", "s9", "on")
        self.assertIn("on --user <your-id> --platform <claude|codex>", done.stderr)


class TemplateTests(ControllerCase):
    """on/status carry ready-to-fill prepare and assess commands in the stdin form."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    @staticmethod
    def body(template):
        """(command line, JSON line) of a stdin template in either host form.

        POSIX: ``<command> - <<'EOF'`` on line 0, the JSON, then ``EOF``.
        Windows: ``@'`` on line 0, the JSON, then ``'@ | <command> -`` -- the
        command line is the last line, after the pipe."""
        lines = template.split("\n")
        if lines[0] == "@'" and lines[-1].startswith("'@ | "):
            return lines[-1][len("'@ | "):], "\n".join(lines[1:-1])
        assert lines[-1] == "EOF" and lines[0].endswith("<<'EOF'"), template
        return lines[0], "\n".join(lines[1:-1])

    def _assert_prepare_template_command(self, command):
        self.assertTrue(command.startswith("python3 -I -B "))
        for needle in (_hostcase.quote(str(SCRIPT)), "--root " + _hostcase.quote(_hostcase.expected_root(self.root)),
                       "--session " + _hostcase.quote("s1"), " prepare -"):
            self.assertIn(needle, command)
        if not _hostcase.child_is_windows():
            self.assertIn("--user u1", command)  # a Windows child prints --user "u1"; the adjacent check covers it
        words = _hostcase.child_split(command)
        expected = ["--user", "u1", "--session", "s1", "prepare", "-"]
        self.assertTrue(any(words[index:index + len(expected)] == expected for index in range(len(words))),
                        "no adjacent %r in %r" % (expected, words))

    def test_templates_appear_for_an_on_session_only(self):
        self.assertNotIn("prepare_template", self.ok(self.root, "u1", "s1", "status"))
        on = self.ok(self.root, "u1", "s1", "on")
        for key in ("prepare_template", "prepare_advisor_template", "assess_template"):
            self.assertIsInstance(on[key], str)
            self.assertEqual(self.ok(self.root, "u1", "s1", "status")[key], on[key])
        off = self.ok(self.root, "u1", "s1", "off")
        for key in ("prepare_template", "prepare_advisor_template", "assess_template"):
            self.assertNotIn(key, off)
            self.assertNotIn(key, self.ok(self.root, "u1", "s1", "status"))

    def test_the_prepare_template_is_one_stdin_command_with_the_executor_fields(self):
        template = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")["prepare_template"]
        command, text = self.body(template)
        self._assert_prepare_template_command(command)
        self.assertEqual(len(text.splitlines()), 1)
        for needle in ('"platform":"codex"', '"role":"executor"', '"tier":"<low|medium|high|design>"',
                       '"models":', '"available_steps":'):
            self.assertIn(needle, text)

    def test_prepare_template_command_checks_the_user_in_the_childs_dialect(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        state = engine._state(engine._load())
        with patch.object(sys, "platform", "win32"), \
                patch.object(_hostcase, "child_is_windows", return_value=True), \
                patch.object(_hostcase, "is_windows", return_value=True):
            templates = engine._templates("s1", state, "codex")
            command, _text = self.body(templates["prepare_template"])
            self._assert_prepare_template_command(command)

    def test_prepare_template_command_checks_the_script_and_root_on_a_windows_child(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        state = engine._state(engine._load())
        with patch.object(sys, "platform", "win32"), \
                patch.object(_hostcase, "child_is_windows", return_value=True), \
                patch.object(_hostcase, "is_windows", return_value=True):
            command, _text = self.body(engine._templates("s1", state, "codex")["prepare_template"])
            self._assert_prepare_template_command(command)
            script = _hostcase.quote(str(SCRIPT))
            root = _hostcase.quote(_hostcase.expected_root(self.root))
            self.assertIn(script, command)
            self.assertIn("--root " + root, command)
            wrong_script = command.replace(script, _hostcase.quote("C:\\wrong\\other.py"))
            wrong_root = command.replace("--root " + root, "--root " + _hostcase.quote("C:\\nowhere"))
            self.assertNotEqual(wrong_script, command)
            self.assertNotEqual(wrong_root, command)
            for bad in (wrong_script, wrong_root):
                with self.subTest(command=bad):
                    with self.assertRaises(AssertionError):
                        self._assert_prepare_template_command(bad)

    def test_the_advisor_template_carries_the_advisor_fields_and_no_tier(self):
        template = self.ok(self.root, "u1", "s1", "on", "--platform", "codex")["prepare_advisor_template"]
        command, text = self.body(template)
        self.assertIn(" prepare -", command)
        for needle in ('"role":"advisor"', '"advice_level":', '"purpose":', '"complexity":', '"needed":'):
            self.assertIn(needle, text)
        self.assertNotIn('"tier"', text)

    def test_the_assess_template_asks_for_the_actual_receipt(self):
        command, text = self.body(self.ok(self.root, "u1", "s1", "on")["assess_template"])
        self.assertIn(" assess -", command)
        for field in ("run_id", "score", "effective_model_id", "effective_effort", "execution_id", "verified"):
            self.assertIn('"%s":' % field, text)
        self.assertIn("receipt", text)

    def test_no_receipt_closeout_uses_abandon_without_fabricated_fields(self):
        text = self.ok(self.root, "u1", "s1", "on")["assess_instruction"]
        for needle in ("requested-only attribution", "abandon", "--agent-id", "--task-name",
                       "--no-helper-id", "on Claude Code it records no agent ID to match",
                       "on Codex a root message carrying the reservation token can still be denied"):
            self.assertIn(needle, text)
        self.assertNotIn("still assess", text)
        self.assertNotIn("; it cannot block follow-ups by helper ID", text)

    def test_known_models_and_steps_of_this_session_are_prefilled_so_only_the_tier_is_left(self):
        self.ok(self.root, "u1", "s1", "on")
        self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request(), )
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn(json.dumps(CODEX_MODELS, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[0,1,2,3,4,5]', text)

    def test_design_only_models_offer_only_design_in_the_executor_template(self):
        """r4ehi/F-P1-2: a Codex design-only run's models (astra, sol) must not be paired with the
        ordinary tiers, whose ladders need terra; the template offers design only, and filling it
        as printed runs."""
        design_models = {"astra": "astra-v1", "sol": "sol-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="design", models=design_models,
            available_steps=[0, 1, 2]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"tier":"<design>"', text)
        self.assertNotIn('"tier":"<low|medium|high|design>"', text)
        self.assertIn(json.dumps(design_models, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)
        filled = json.loads(text.replace('"<design>"', '"design"')
                            .replace("[<supported rung indices>]", "[0,1,2]"))
        result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
        self.assertEqual(result["tier"], "design")

    def test_restricted_current_run_template_offers_only_prepareable_tiers(self):
        """r5e0/F-C1a-1: a Codex low run prepared with terra-only models and steps [0,1]
        must not offer `high` in the Executor template; every tier it does offer must
        fill and prepare as printed."""
        models = {"terra": "terra-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=models,
            available_steps=[0, 1]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"tier":"<low|medium>"', text)
        self.assertNotIn('"tier":"<low|medium|high>"', text)
        self.assertIn(json.dumps(models, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[0,1]', text)
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertEqual(offered, ["low", "medium"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)

    def test_executor_template_with_a_bad_extra_model_value_offers_no_bad_tier(self):
        """r6e0/F-C1a-1: a stored run whose models hold an extra family (not at any
        listed step) with a bad id must not be offered by the status template --
        `prepare` validates every model value, so filling it as printed is refused.
        The bad shapes mirror `performance._string`: empty, whitespace, non-string,
        and over 4096 characters. Today's `prepare` would refuse such a row, but a
        0.7.5-style ledger may hold it, so the row is seeded directly (as in the
        older-advisor template test) rather than via `prepare`."""
        for index, bad in enumerate(("", "   ", 17, "x" * 4097)):
            with self.subTest(bad=repr(bad)[:30]):
                root = self.base / ("proj-bad-%d" % index)
                root.mkdir()
                models = {"terra": "terra-v1", "bogus": bad}
                engine = Engine(root, "u1")
                rows = []
                engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                                      policy_version=performance.POLICY_VERSION))
                engine._append(rows, "session", dict(session="s1", enabled=True,
                                                     generation="gen-bad-%d" % index, source="explicit"))
                track = engine._transition_payload("codex", "executor", "low", 0, models, [0, 1],
                                                   "initial", None, performance.POLICY_VERSION, "medium",
                                                   "codex-executor-bad-%d" % index)
                engine._append(rows, "transition", track)
                run_row = dict(track, run_id="bad-executor-%d" % index, session="s1", user_id="u1",
                               session_generation="gen-bad-%d" % index, mode="direct",
                               policy_version=performance.POLICY_VERSION)
                engine._append(rows, "launch", run_row)
                engine._commit(rows)
                template = self.ok(root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
                _, text = self.body(template)
                self.assertNotIn('"bogus"', text)
                self.assertIn('"models":{"<family>":"<model id>"}', text)
                self.assertIn('"tier":"<low|medium|high|design>"', text)
                self.assertIn('"available_steps":[<supported rung indices>]', text)

    def test_executor_template_does_not_offer_a_tier_whose_track_cannot_prepare(self):
        """r6exh/F-P1-1: `prepare high` with steps [5] leaves the high track at sol
        step 5; a later `prepare low` with steps [0,1,2] makes [0,1,2] the newest
        run's steps. The status template printed from that newest run must not
        offer `high`: filling it as printed is refused ("current rung unavailable
        and no supported higher rung"), because `prepare` recomputes from the
        high track. Every tier still offered must prepare as printed, and the
        tier left out must be refused by `prepare`."""
        models = {"terra": "terra-v1", "sol": "sol-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="high", models=models,
            available_steps=[5]))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=models,
            available_steps=[0, 1, 2]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"available_steps":[0,1,2]', text)
        self.assertIn(json.dumps(models, sort_keys=True, separators=(",", ":")), text)
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertNotIn("high", offered)
        self.assertEqual(offered, ["low", "medium"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="high", models=models,
            available_steps=[0, 1, 2]))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("current rung unavailable and no supported higher rung", refused.stderr)

    def test_executor_template_does_not_offer_a_retired_tier_that_cannot_prepare(self):
        """r6exh/F-P1-1 (v6 retirement parity): a retired v6 high track at step 6
        (sol max) migrates onto v7 step 5, outside the printed steps [0,1,2] of the
        first v7 low run, so `prepare high` as printed is refused ("current rung
        unavailable and no supported higher rung" via `_migrated_step`). The status
        template must leave `high` out; every tier still offered must prepare."""
        models = {"terra": "terra-v1", "sol": "sol-v1"}
        engine = Engine(self.root, "u1")
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                              policy_version="optimal-ultra-ladder-v6"))
        engine._append(rows, "session", dict(session="s1", enabled=True,
                                             generation="gen-v6-retired", source="explicit"))
        for tier, step in (("high", 6), ("low", 0)):
            track = engine._transition_payload("codex", "executor", tier, step, models, [step],
                                               "initial", None, "optimal-ultra-ladder-v6", "medium",
                                               "codex-executor-v6-%s" % tier)
            engine._append(rows, "transition", track)
            engine._append(rows, "launch", dict(track, run_id="v6-%s-run" % tier, session="s1", user_id="u1",
                                                session_generation="gen-v6-retired", mode="direct",
                                                policy_version="optimal-ultra-ladder-v6"))
        engine._commit(rows)
        engine.adopt_policy()
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=models,
            available_steps=[0, 1, 2]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"available_steps":[0,1,2]', text)
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertNotIn("high", offered)
        self.assertEqual(offered, ["low", "medium"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="high", models=models,
            available_steps=[0, 1, 2]))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("current rung unavailable and no supported higher rung", refused.stderr)

    def test_executor_template_offers_a_retired_tier_whose_printed_id_the_retired_track_left(self):
        """r7exh/F-P1-1 (retired exemption): a retired v6 Codex low track whose
        sol history is sol-v1 -> sol-v2, adopted to v7, then a v7 medium
        prepare with sol-v1. `prepare` applies the revert check only when a
        live track exists, so the retired low tier prepares as printed
        (reason policy_migrated); the status Executor template must offer
        `low`, not leave it out as if the retired track were live."""
        version = "optimal-ultra-ladder-v6"
        first_models = {"terra": "terra-v1", "sol": "sol-v1"}
        second_models = {"terra": "terra-v1", "sol": "sol-v2"}
        engine = Engine(self.root, "u1")
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                              policy_version=version))
        engine._append(rows, "session", dict(session="s1", enabled=True,
                                             generation="gen-v6-retired-revert", source="explicit"))
        first = engine._transition_payload("codex", "executor", "low", 0, first_models, [0],
                                           "initial", None, version, "medium",
                                           "codex-executor-v6-low-first")
        engine._append(rows, "transition", first)
        engine._append(rows, "launch", dict(first, run_id="v6-low-run-1", session="s1", user_id="u1",
                                            session_generation="gen-v6-retired-revert", mode="direct",
                                            policy_version=version))
        # The sol change is a launch under the same terra track (step 0), as a
        # real second `prepare` with sol-v2 records it: no new transition.
        engine._append(rows, "launch", dict(first, run_id="v6-low-run-2", session="s1", user_id="u1",
                                            session_generation="gen-v6-retired-revert", mode="direct",
                                            policy_version=version, models=second_models))
        engine._commit(rows)
        engine.adopt_policy()
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="medium", models=first_models,
            available_steps=[0, 1, 2]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"available_steps":[0,1,2]', text)
        self.assertIn(json.dumps(first_models, sort_keys=True, separators=(",", ":")), text)
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertEqual(offered, ["low", "medium", "high"])
        filled = json.loads(text)
        filled["tier"] = "low"
        result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
        self.assertEqual(result["tier"], "low")
        self.assertEqual(result["reason"], "policy_migrated")

    def test_executor_template_does_not_offer_a_tier_whose_track_would_refuse_a_model_revert(self):
        """r6exh/F-C1a-1: `prepare low` with terra-v1, then `prepare low` again with
        terra-v2 (the low track's current id), then `prepare medium` with terra-v1
        (the medium track's own first id). The newest run's models (terra-v1) are
        printed, but filling them for `low` is refused ("model revert refused"),
        because the low track already left terra-v1. The status template must
        leave `low` out; every tier still offered must prepare as printed, and
        the tier left out must be refused by `prepare`."""
        steps = [0, 1, 2, 3, 4, 5]
        v1 = {"terra": "terra-v1", "sol": "sol-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v1,
            available_steps=steps))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v2,
            available_steps=steps))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="medium", models=v1,
            available_steps=steps))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"available_steps":[0,1,2,3,4,5]', text)
        self.assertIn(json.dumps(v1, sort_keys=True, separators=(",", ":")), text)
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v1,
            available_steps=steps))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused", refused.stderr)

    def test_executor_template_leaves_out_a_tier_whose_non_track_family_moved_in_a_sol_launch(self):
        """QA00-P2 pin (r8e0/F-C1b-1, green on C43): P1's diverging shape,
        seen through the status Executor template. The low track fell back
        to sol and moved terra to terra-v3 only inside sol launches, so
        its current terra id is terra-v3 (`ids[-1]`, performance.py:2083);
        the newest run (medium) prints terra-v2, which `prepare` refuses
        for low (QA00-P1). The template must therefore leave `low` out --
        correct today through the status copy of the rule -- while every
        tier still offered prepares as printed."""
        steps = [0, 1, 2, 3, 4, 5]
        def low(terra, wanted_steps):
            return self.ok(self.root, "u1", "s1", "prepare", request=dict(
                platform="codex", role="executor", tier="low",
                models={"terra": terra, "sol": "sol-v1"}, available_steps=wanted_steps))
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        low("terra-v1", steps)
        low("terra-v2", steps)
        fallback = low("terra-v2", [3, 4, 5])
        self.assertEqual((fallback["step"], fallback["family"]), (3, "sol"))
        low("terra-v3", [3, 4, 5])
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="medium",
            models={"terra": "terra-v2", "sol": "sol-v1"}, available_steps=steps))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertEqual(json.loads(text)["models"], {"terra": "terra-v2", "sol": "sol-v1"})
        offered = json.loads(text)["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low",
            models={"terra": "terra-v2", "sol": "sol-v1"}, available_steps=steps))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused: this track already moved from terra-v2 to terra-v3",
                      refused.stderr)

    def test_executor_template_on_an_unadopted_v6_ledger_judges_the_post_adoption_tracks(self):
        """QA06-A2-unadopted: on an unadopted v6 ledger, `prepare` adopts v7
        first, so the v6 low/medium tracks become retired and migrate with no
        revert check (and replays of their history still count), while a
        post-adoption live track's revert check fires. Status must judge the
        post-adoption tracks on a copy and write nothing: it must offer `low`
        here (the templated v1 models revert the stored v6 live track, but
        prepare accepts them after adoption as policy_migrated), and every
        tier it offers must prepare as printed; status itself must leave the
        ledger byte-identical."""
        version = ladder.SIXTH_POLICY_VERSION
        first_models = {"terra": "terra-v1", "sol": "sol-v1"}
        second_models = {"terra": "terra-v2", "sol": "sol-v1"}
        engine = Engine(self.root, "u1")
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                              policy_version=version))
        engine._append(rows, "session", dict(session="s1", enabled=True,
                                             generation="gen-v6-unadopted", source="explicit"))
        low_first = engine._transition_payload("codex", "executor", "low", 0, first_models, [0],
                                               "initial", None, version, "medium",
                                               "codex-executor-v6-low-first")
        engine._append(rows, "transition", low_first)
        engine._append(rows, "launch", dict(low_first, run_id="v6-low-run-1", session="s1", user_id="u1",
                                            session_generation="gen-v6-unadopted", mode="direct",
                                            policy_version=version, models=first_models))
        low_second = engine._transition_payload("codex", "executor", "low", 0, second_models, [0],
                                                "model_version_changed", low_first, version, "medium",
                                                "codex-executor-v6-low-second")
        engine._append(rows, "transition", low_second)
        engine._append(rows, "launch", dict(low_second, run_id="v6-low-run-2", session="s1", user_id="u1",
                                            session_generation="gen-v6-unadopted", mode="direct",
                                            policy_version=version, models=second_models))
        # The newest run on the ledger is a medium run carrying the first
        # models: judged against the stored v6 live low track those models
        # revert terra (v2 -> v1), but after prepare's adoption the low track
        # is retired, so the revert check does not fire for low.
        medium = engine._transition_payload("codex", "executor", "medium", 1, first_models, [1],
                                            "initial", None, version, "medium",
                                            "codex-executor-v6-medium")
        engine._append(rows, "transition", medium)
        engine._append(rows, "launch", dict(medium, run_id="v6-medium-run", session="s1", user_id="u1",
                                            session_generation="gen-v6-unadopted", mode="direct",
                                            policy_version=version, models=first_models))
        engine._commit(rows)
        before = self.root.joinpath("model-perf", "u1-model-perf.csv").read_bytes()
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        # Status writes nothing: the ledger is still unadopted and byte-identical.
        self.assertEqual(self.root.joinpath("model-perf", "u1-model-perf.csv").read_bytes(), before)
        filled_text = text.replace("[<supported rung indices>]", "[0,1,2,3,4,5]")
        request = json.loads(filled_text)
        self.assertEqual(request["models"], first_models)
        self.assertEqual(request["available_steps"], [0, 1, 2, 3, 4, 5])
        offered = request["tier"].strip("<>").split("|")
        self.assertIn("low", offered)
        self.assertEqual(offered, ["low", "medium", "high"])
        for tier in offered:
            filled = json.loads(filled_text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
            if tier == "low":
                self.assertEqual(result["reason"], "policy_migrated")
            self.root.joinpath("model-perf", "u1-model-perf.csv").write_bytes(before)

    def test_executor_template_does_not_offer_a_tier_whose_dropped_family_would_revert(self):
        """r7el/F-C1a-1: the low track moves sol v1 -> v2 -> v3, then a low run
        with terra-only models drops sol from its stored model map. The newest
        run (medium, terra-v2/sol-v1) is printed by status, but filling it for
        `low` is refused ("model revert refused": sol already left v1 for v3
        on the low track, judged over every row), so status must leave `low`
        out; every tier still offered must prepare as printed."""
        steps = [0, 1, 2, 3]
        printed = {"terra": "terra-v2", "sol": "sol-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        for sol in ("sol-v1", "sol-v2", "sol-v3"):
            self.ok(self.root, "u1", "s1", "prepare", request=dict(
                platform="codex", role="executor", tier="low",
                models={"terra": "terra-v1", "sol": sol}, available_steps=steps))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low",
            models={"terra": "terra-v2"}, available_steps=[0, 1, 2]))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="medium", models=printed,
            available_steps=steps))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        request = json.loads(text)
        self.assertEqual(request["models"], printed)
        self.assertEqual(request["available_steps"], steps)
        offered = request["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = json.loads(text)
            filled["tier"] = tier
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=printed,
            available_steps=steps))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused", refused.stderr)
        self.assertIn("sol-v1 to sol-v3", refused.stderr)

    def test_executor_template_case2_does_not_offer_a_tier_whose_track_would_refuse_the_printed_models(self):
        """r7e0/F-C3-2: the low track moves v1 -> v2, then a seeded current
        ordinary run holding a bad extra model value makes case 1 yield no
        tier, so status falls through to case 2 and prints the latest
        (design) run's v1 models with placeholder steps. Filling them for
        `low` is refused ("model revert refused": the low track already left
        v1), so case 2 must leave `low` out -- status builds track views even
        without a current ordinary run -- while every tier it still offers
        prepares with the fill the docs prescribe (every supported rung)."""
        steps = [0, 1, 2, 3, 4, 5]
        v1 = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v2", "astra": "astra-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v1,
            available_steps=steps))
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v2,
            available_steps=steps))
        engine = Engine(self.root, "u1")
        bogus = dict(v2)
        bogus["bogus"] = ""
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            previous = state["tracks"][("codex", "executor", "low")]
            payload = engine._transition_payload("codex", "executor", "low", 3, bogus, [3],
                                                  "capability_fallback", previous,
                                                  performance.POLICY_VERSION, "medium",
                                                  "bogus-case2-epoch")
            engine._append(rows, "transition", payload)
            engine._append(rows, "launch", dict(
                payload, run_id="bogus-case2-run", session="s1", user_id="u1",
                session_generation=state["sessions"]["s1"]["generation"], mode="direct",
                policy_version=performance.POLICY_VERSION))
            engine._commit(rows, access)
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="design", models=v1,
            available_steps=[0, 1, 2]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn(json.dumps(v1, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)
        offered = text.split('"tier":"<')[1].split('>"')[0].split("|")
        self.assertEqual(offered, ["medium", "high", "design"])
        for tier in offered:
            filled = json.loads(text.replace("[<supported rung indices>]", "[]"))
            filled["tier"] = tier
            filled["available_steps"] = list(range(len(ladder.track_ladder(
                performance.POLICY_VERSION, "codex", "executor", tier))))
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="low", models=v1,
            available_steps=steps))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused", refused.stderr)

    def test_restricted_current_advisor_template_offers_only_reachable_levels(self):
        """r5el/F-C1a-1: a Codex advisor run prepared with sol-only models and step [0]
        must offer only <medium> (complexity <low|medium>); every offered level must
        fill and prepare as printed."""
        models = {"sol": "sol-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="advisor", models=models, available_steps=[0]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_advisor_template"]
        _, text = self.body(template)
        self.assertIn('"advice_level":"<medium>"', text)
        self.assertIn('"complexity":"<low|medium>"', text)
        self.assertNotIn('"advice_level":"<medium|high|super_high>"', text)
        self.assertNotIn('"complexity":"<low|medium|high|super_high>"', text)
        self.assertIn(json.dumps(models, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[0]', text)
        offered = text.split('"advice_level":"<')[1].split('>"')[0].split("|")
        self.assertEqual(offered, ["medium"])
        complexities = text.split('"complexity":"<')[1].split('>"')[0].split("|")
        self.assertEqual(complexities, ["low", "medium"])
        for level in offered:
            filled = json.loads(text.replace('"<planning|design|execution>"', '"planning"')
                                .replace('"<low|medium>"', '"low"')
                                .replace('"<medium>"', '"%s"' % level)
                                .replace("<true|false>", "true"))
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["advice_level"], level)

    def test_older_advisor_run_models_not_prefilled_unless_they_cover_the_full_ladder(self):
        """r5el/F-C1a-1 (case 2): the latest Advisor run's models are prefilled with
        placeholder steps only when they cover the full v7 Advisor ladder; a
        {sol}-only older run's models must not be prefilled."""
        engine = Engine(self.root, "u1")
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                              policy_version="optimal-ultra-ladder-v6"))
        engine._append(rows, "session", dict(session="s1", enabled=True,
                                             generation="gen-v6", source="explicit"))
        track = engine._transition_payload("codex", "advisor", None, 0, {"sol": "sol-v1"}, [0],
                                           "initial", None, "optimal-ultra-ladder-v6", "medium",
                                           "codex-advisor-v6")
        engine._append(rows, "transition", track)
        run = dict(track, run_id="old-advisor", session="s1", user_id="u1",
                   session_generation="gen-v6", mode="direct", policy_version="optimal-ultra-ladder-v6")
        engine._append(rows, "launch", run)
        engine._commit(rows)
        engine.adopt_policy()
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_advisor_template"]
        _, text = self.body(template)
        self.assertIn('"advice_level":"<medium|high|super_high>"', text)
        self.assertIn('"complexity":"<low|medium|high|super_high>"', text)
        self.assertIn('"models":{"<family>":"<model id>"}', text)
        self.assertNotIn('"sol":"sol-v1"', text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)

    def test_executor_template_case2_and_design_are_judged_through_the_shared_acceptance(self):
        """QA09-A3-case2-design (r7e0/F-C3-2): the status Executor template
        judges case 2 -- design included -- through `ladder.accept`, so a
        refused tier is left out by the one rule `prepare` calls, and a
        design track that already left a printed id is left out too. This
        pins the template (not only its helper): a sentinel refusing every
        `accept` call leaves the template with placeholders, and a design
        track whose history holds sol-v1 -> sol-v2 leaves `design` out
        while a fresh medium/high stay in."""
        steps = [0, 1, 2, 3, 4, 5]
        v1 = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v2", "astra": "astra-v1"}
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="design", models=v1,
            available_steps=[0, 1, 2]))
        engine = Engine(self.root, "u1")
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            previous = state["tracks"][("codex", "executor", "design")]
            payload = engine._transition_payload("codex", "executor", "design", 0, v2, [0, 1, 2],
                                                  "model_version_changed", previous,
                                                  performance.POLICY_VERSION, "medium",
                                                  "design-move-epoch")
            engine._append(rows, "transition", payload)
            engine._commit(rows, access)
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn(json.dumps(v1, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)
        offered = text.split('"tier":"<')[1].split('>"')[0].split("|")
        self.assertNotIn("design", offered)
        for tier in offered:
            filled = json.loads(text.replace("[<supported rung indices>]", "[]"))
            filled["tier"] = tier
            filled["available_steps"] = list(range(len(ladder.track_ladder(
                performance.POLICY_VERSION, "codex", "executor", tier))))
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["tier"], tier)
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="design", models=v1,
            available_steps=[0, 1, 2]))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused", refused.stderr)
        before = (self.root / "model-perf" / "u1-model-perf.csv").read_bytes()
        real_accept = ladder.accept
        def refuse_all(*args, **kwargs):
            raise ValueError("accept sentinel refusal")
        try:
            ladder.accept = refuse_all
            engine = Engine(self.root, "u1")
            with engine._locked(create=False) as access:
                rows = engine._load(access)
            state = engine._state(rows)
            templates = engine._templates("s1", state, "codex", windows=False, rows=rows)
            _head, body = self.body(templates["prepare_template"])
            refused_body = json.loads(body.replace("[<supported rung indices>]", "[]"))
            self.assertEqual(refused_body["models"], {"<family>": "<model id>"})
            self.assertEqual(refused_body["tier"], "<low|medium|high|design>")
        finally:
            ladder.accept = real_accept
        self.assertEqual((self.root / "model-perf" / "u1-model-perf.csv").read_bytes(), before)

    def test_advisor_template_does_not_offer_a_level_whose_track_left_a_printed_model(self):
        """QA10-A4-advisor (r7exh/F-C1a-1): the status Advisor template goes
        through `ladder.accept` in case 2 then case 1. The latest Advisor
        run is a v6 run with the v1 models (covering the full v7 Advisor
        ladder), while the live v7 advisor track already moved to v2 (a
        seeded policy_migrated transition, as the A0 parity shape does):
        filling the printed v1 models for any level is refused ("model
        revert refused": the advisor track already left v1), so case 2
        must leave every level out and fall through to placeholders --
        status builds the advisor view even without a current Advisor
        run -- while every level still offered (the placeholders) must
        prepare with the fill the docs prescribe (every supported rung, a
        consultable purpose/complexity). A sentinel refusing every
        `accept` call must likewise leave the template with placeholders."""
        v1 = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v2", "astra": "astra-v2"}
        engine = Engine(self.root, "u1")
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="u1",
                                              policy_version=ladder.SIXTH_POLICY_VERSION))
        engine._append(rows, "session", dict(session="s1", enabled=True,
                                             generation="gen-v6-advisor", source="explicit"))
        track = engine._transition_payload("codex", "advisor", None, 0, v1, [0],
                                           "initial", None, ladder.SIXTH_POLICY_VERSION,
                                           "medium", "codex-advisor-v6-v1")
        engine._append(rows, "transition", track)
        engine._append(rows, "launch", dict(
            track, run_id="v6-advisor-v1", session="s1", user_id="u1",
            session_generation="gen-v6-advisor", mode="direct",
            policy_version=ladder.SIXTH_POLICY_VERSION, models=v1))
        engine._commit(rows)
        engine.adopt_policy()
        # The live v7 advisor track holds v2 (a transition only, no run: the
        # latest Advisor run -- and so case 2's printed models -- stays v1).
        available = list(range(len(ladder.track_ladder(performance.POLICY_VERSION, "codex", "advisor"))))
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            retired = state["retired"][("codex", "advisor", None)]
            step = performance._migrated_step(retired, None, 0, available,
                                              performance.POLICY_VERSION, "medium")
            payload = engine._transition_payload("codex", "advisor", None, step, v2, available,
                                                 "policy_migrated", retired,
                                                 performance.POLICY_VERSION, "medium",
                                                 "advisor-live-epoch")
            engine._append(rows, "transition", payload)
            engine._commit(rows, access)
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_advisor_template"]
        _, text = self.body(template)
        # Every level is left out: case 2 falls through to placeholders, and
        # the v1 models are no longer prefilled.
        self.assertIn('"models":{"<family>":"<model id>"}', text)
        self.assertNotIn(json.dumps(v1, sort_keys=True, separators=(",", ":")), text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)
        offered = text.split('"advice_level":"<')[1].split('>"')[0].split("|")
        self.assertEqual(offered, ["medium", "high", "super_high"])
        # The placeholder offer itself prepares with a fresh fill.
        before_fill = (self.root / "model-perf" / "u1-model-perf.csv").read_bytes()
        for level in offered:
            filled = json.loads(text.replace("[<supported rung indices>]", "[]")
                                .replace('"<planning|design|execution>"', '"planning"')
                                .replace('"<low|medium|high|super_high>"', '"low"')
                                .replace('"<medium|high|super_high>"', '"%s"' % level)
                                .replace("<true|false>", "true"))
            filled["models"] = {"sol": "sol-v2", "astra": "astra-v2"}
            filled["available_steps"] = available
            result = self.ok(self.root, "u1", "s1", "prepare", request=filled)
            self.assertEqual(result["advice_level"], level)
            self.root.joinpath("model-perf", "u1-model-perf.csv").write_bytes(before_fill)
        # The refusal this template must not offer: v1 reverts the live track.
        refused = self.cli(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="advisor", models=v1, available_steps=available,
            advice_level="medium", purpose="planning", complexity="low", needed=True))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("model revert refused", refused.stderr)
        before = (self.root / "model-perf" / "u1-model-perf.csv").read_bytes()
        real_accept = ladder.accept
        def refuse_all(*args, **kwargs):
            raise ValueError("accept sentinel refusal")
        try:
            ladder.accept = refuse_all
            engine = Engine(self.root, "u1")
            with engine._locked(create=False) as access:
                rows = engine._load(access)
            state = engine._state(rows)
            templates = engine._templates("s1", state, "codex", windows=False, rows=rows)
            _head, body = self.body(templates["prepare_advisor_template"])
            refused_body = json.loads(body.replace("[<supported rung indices>]", '"<steps>"')
                                          .replace("<true|false>", "true"))
            self.assertEqual(refused_body["models"], {"<family>": "<model id>"})
            self.assertEqual(refused_body["advice_level"], "<medium|high|super_high>")
        finally:
            ladder.accept = real_accept
        self.assertEqual((self.root / "model-perf" / "u1-model-perf.csv").read_bytes(), before)

    def test_advisor_template_prints_the_current_non_track_family_id_not_its_last_own_row_id(self):
        """QA00-P3 pin (r8e0/F-C1b-1, green on C43): the Advisor mirror of
        P1/P2 on the Claude Advisor ladder, which alternates opus and
        fable. Real prepares move the advisor track opus-v1 -> opus-v2;
        a seeded capability-fallback transition (the payload its real
        prepare writes, as at :2742) then moves it to fable, and a
        launch-only move -- exactly the shape a real prepare writes for
        a non-track family change, with no transition -- carries opus-v3
        in that fable launch's `models` map. Opus is no longer the
        track's family, so its current id is opus-v3 (`ids[-1]`,
        performance.py:1989), not the opus-v2 of its last own-family
        row. The newest Advisor run therefore prints opus-v3, `prepare`
        refuses opus-v2 for this track and accepts opus-v3, and the
        status Advisor template must not print opus-v2: under the guard
        copy of the rule opus-v3 itself would look like a revert to
        opus-v2 and every level would fall through to placeholders."""
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        engine.prepare("s1", "claude", "advisor", None,
                       {"opus": "opus-v1", "fable": "fable-v1"}, [0, 1, 2, 3], advice_level="medium")
        engine.prepare("s1", "claude", "advisor", None,
                       {"opus": "opus-v2", "fable": "fable-v1"}, [0, 1, 2, 3], advice_level="medium")
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            previous = state["tracks"][("claude", "advisor", None)]
            fable = engine._transition_payload(
                "claude", "advisor", None, 1, {"opus": "opus-v2", "fable": "fable-v1"}, [1, 3],
                "capability_fallback", previous, ladder.POLICY_VERSION, "medium", "advisor-fable-epoch")
            engine._append(rows, "transition", fable)
            engine._append(rows, "launch", dict(
                fable, run_id="advisor-moved-run", session="s1", user_id="u1",
                session_generation=state["sessions"]["s1"]["generation"], mode="direct",
                policy_version=ladder.POLICY_VERSION,
                models={"opus": "opus-v3", "fable": "fable-v1"}))
            engine._commit(rows, access)
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "claude")["prepare_advisor_template"]
        _, text = self.body(template)
        self.assertNotIn("opus-v2", text)
        self.assertIn("opus-v3", text)
        self.assertIn('"available_steps":[1,3]', text)
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from opus-v2 "
                                                "to opus-v3"):
            engine.prepare("s1", "claude", "advisor", None,
                           {"opus": "opus-v2", "fable": "fable-v1"}, [0, 1, 2, 3], advice_level="medium")
        accepted = engine.prepare("s1", "claude", "advisor", None,
                                  {"opus": "opus-v3", "fable": "fable-v1"}, [0, 1, 2, 3], advice_level="medium")
        self.assertEqual((accepted["family"], accepted["models"]["opus"]), ("fable", "opus-v3"))

    def test_executor_template_falls_back_to_placeholders_when_latest_models_cover_no_tier(self):
        """A latest run whose models cover no tier's full ladder (here sol alone) must not be
        prefilled as a partial fill; the template falls back to placeholder models with all tiers."""
        self.ok(self.root, "u1", "s1", "on", "--platform", "codex")
        self.ok(self.root, "u1", "s1", "prepare", request=dict(
            platform="codex", role="executor", tier="design", models={"sol": "sol-v1"},
            available_steps=[0]))
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        _, text = self.body(template)
        self.assertIn('"tier":"<low|medium|high|design>"', text)
        self.assertIn('"models":{"<family>":"<model id>"}', text)
        self.assertNotIn('"sol":"sol-v1"', text)
        self.assertIn('"available_steps":[<supported rung indices>]', text)

    @_hostcase.needs_posix_shell
    def test_a_filled_template_runs_as_written_in_a_shell(self):
        self.ok(self.root, "u1", "s1", "on")
        self.ok(self.root, "u1", "s1", "prepare", request=self.prepare_request())
        template = self.ok(self.root, "u1", "s1", "status", "--platform", "codex")["prepare_template"]
        filled = template.replace("<low|medium|high>", "medium")
        done = subprocess.run(["bash", "-c", filled], capture_output=True, text=True, env=self.env, timeout=60,
                              cwd=str(self.base))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["tier"], "medium")
        status = self.ok(self.root, "u1", "s1", "status")
        assess = status["assess_template"]
        run = status["pending_runs"][-1]
        for old, new in (("<run_id>", run["run_id"]), ("<model id from the receipt>", run["model_id"]),
                         ("<effort from the receipt>", run["effort"]), ("<agent or thread id>", "e-1"),
                         ("<integer 0-5>", "4"), ("<true|false>", "true")):
            self.assertIn(old, assess)
            assess = assess.replace(old, new)
        done = subprocess.run(["bash", "-c", assess], capture_output=True, text=True, env=self.env, timeout=60,
                              cwd=str(self.base))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["eligible"])

    def test_placeholders_for_an_unknown_platform_and_unknown_models(self):
        _, text = self.body(self.ok(self.root, "u1", "s1", "on")["prepare_template"])
        self.assertIn('"platform":"<claude|codex>"', text)
        self.assertIn("<model id>", text)

    def test_the_windows_form_pipes_a_here_string(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        state = engine._state(engine._load())
        templates = engine._templates("s1", state, "claude", windows=True)
        lines = templates["prepare_template"].split("\n")
        self.assertEqual(lines[0], "@'")
        self.assertEqual(lines[2].split(" | ")[0], "'@")
        self.assertIn("prepare -", lines[2])
        self.assertIn('--session "s1"', lines[2])
        self.assertNotIn("<<'EOF'", templates["prepare_template"])

    def test_windows_stdin_templates_carry_a_powershell_caveat(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        state = engine._state(engine._load())
        templates = engine._templates("s1", state, "claude", windows=True)
        instruction = templates["assess_instruction"]
        self.assertIn("Windows stdin templates are PowerShell here-strings", instruction)
        self.assertIn("Git Bash", instruction)
        self.assertIn("<<'EOF'", instruction)
        self.assertIn("request file", instruction)
        # The stdin form itself stays a PowerShell here-string on Windows.
        self.assertEqual(templates["prepare_template"].split("\n")[0], "@'")
        # The POSIX wording carries no Windows shell caveat.
        posix = engine._templates("s1", state, "claude", windows=False)["assess_instruction"]
        self.assertNotIn("Git Bash", posix)
        self.assertNotIn("Windows stdin templates", posix)

    def test_body_parses_the_windows_here_string_form(self):
        engine = Engine(self.root, "u1")
        engine.set_enabled("s1", True)
        state = engine._state(engine._load())
        templates = engine._templates("s1", state, "claude", windows=True)
        command, text = self.body(templates["prepare_template"])
        self.assertTrue(command.startswith("python3 -I -B "))
        self.assertIn(" prepare -", command)
        self.assertIn('"role":"executor"', text)
        command, text = self.body(templates["assess_template"])
        self.assertIn(" assess -", command)
        self.assertIn('"run_id":', text)

    def test_status_prints_no_prepare_or_receipt_templates_for_a_recorded_legacy_session(self):
        """r4exh/F-P1-2: status accepts a recorded legacy id and reports it on, but `prepare` and
        `receipt.py` refuse that id, so status must not print prepare or receipt templates for it.
        `assess` only labels the session, so its templates may stay."""
        root = self.base / "legacy-templates"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("legacy-session", True)
        records = read_records(engine.path)
        event_type_index = records[0].index("event_type")
        expected = [list(row) for row in records]
        for row in expected:
            if row[event_type_index] == "session":
                row[-1] = row[-1].replace('"session":"legacy-session"', '"session":"sess/123"')
                self.assertIn('"session":"sess/123"', row[-1])
        tier_index = records[0].index("tier")
        legacy = [row[:tier_index] + row[tier_index + 1:] for row in expected]
        for row in legacy[1:]:
            row[0] = "1"
        write_records(engine.path, legacy)
        status = self.ok(root, "u1", "sess/123", "status")
        self.assertEqual((status["session_state"], status["enabled"]), ("on", True))
        for key in ("prepare_template", "prepare_advisor_template", "prepare_json_template",
                    "prepare_advisor_json_template", "receipt_command"):
            self.assertNotIn(key, status)
        self.assertIn("assess_template", status)
        self.assertIn("assess_json_template", status)
        self.assertNotIn("assess_instruction", status)
        # The printed one-line command must run as printed: filled in, it reaches the
        # controller and ends in "unknown run_id" (assess only labels the legacy id).
        template = status["assess_json_template"]
        self.assertNotIn("\n", template)
        for placeholder, value in {'<run_id>': 'r', '<integer 0-5>': '5',
                                   '<model id from the receipt>': 'm', '<effort from the receipt>': 'high',
                                   '<agent or thread id>': 'a', '<true|false>': 'true'}.items():
            template = template.replace(placeholder, value)
        if " --json --% " in template:
            with patch.object(_hostcase, "is_windows", return_value=True):
                command = _hostcase.split(template)
            command = [word for word in command if word != "--%"]
        else:
            with patch.object(_hostcase, "is_windows", return_value=False):
                command = _hostcase.split(template)
        command = [str(root) if word == "<project-root>" else
                   str(SCRIPT.resolve()) if word == "<path>" else word for word in command]
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, env=self.env)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("unknown run_id", done.stderr)


class A0OfferParityTests(ControllerCase):
    """A0 class parity (QA00-A0-class): every tier or level printed by the status
    Executor/Advisor templates (stdin and one-line forms) and by the dispatch
    guard's example must be accepted by `prepare` on a fresh copy of the same
    ledger (same user and session, allow_model_revert false), and every ordinary
    tier the Executor template leaves out in case 1 must be refused. Ledgers are
    built through the real Engine (`prepare`/`assess`/`adopt_policy`, plus
    `_append`/`_transition_payload` seeding for older-policy history, as the
    bad-extra template test above does), never hand-built views. Step
    placeholders are filled with every rung the host supports for that tier;
    Advisor placeholders only with combinations that pass `advisor_context`
    consult within the level floor. The guard's scanned histories must also
    equal `_family_model_ids` for every (host, executor tier, family)."""

    def setUp(self):
        super().setUp()
        self._exec_n = 0
        self._left_out = False

    # ------------------------------------------------------------ builders
    def _families(self, host):
        return ("terra", "sol", "astra") if host == "codex" else ("haiku", "sonnet", "opus", "fable")

    def _models_for(self, host, gen, **overrides):
        if gen == "fill":
            models = {family: family + "-fill" for family in self._families(host)}
        else:
            models = {family: "%s-v%s" % (family, gen) for family in self._families(host)}
        models.update(overrides)
        return models

    def _extra_family(self, host):
        return "sol" if host == "codex" else "opus"

    def _all_steps(self, host, role, tier=None):
        return list(range(len(ladder.track_ladder(performance.POLICY_VERSION, host, role, tier))))

    def _prep_exec(self, engine, host, tier, models, steps, session="s1", **extra):
        return engine.prepare(session, host, "executor", tier, models, steps, **extra)

    def _prep_adv(self, engine, host, models, steps, session="s1", **extra):
        return engine.prepare(session, host, "advisor", None, models, steps, **extra)

    def _assess_run(self, engine, run, score=4):
        self._exec_n += 1
        return engine.assess(run["run_id"], score, run["model_id"], run["effort"],
                             "a0-exec-%d" % self._exec_n, True)

    def _seed_start(self, engine, version, sessions=("s1",)):
        rows, gens = [], {}
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id=engine.user,
                                              policy_version=version))
        for session in sessions:
            gens[session] = "gen-%s-%s" % (session, version[-2:])
            engine._append(rows, "session", dict(session=session, enabled=True,
                                                 generation=gens[session], source="explicit"))
        return rows, gens

    def _seed_launch(self, engine, rows, gens, version, track, models, session, run_id):
        run = dict(track, run_id=run_id, session=session, user_id=engine.user,
                   session_generation=gens[session], mode="direct",
                   policy_version=version, models=models)
        engine._append(rows, "launch", run)
        return run

    def _seed_track(self, engine, rows, gens, version, host, role, tier, step, models,
                    available, session="s1", reason="initial", previous=None, run_id=None,
                    epoch=None, advice_level="medium"):
        track = engine._transition_payload(host, role, tier, step, models, available, reason,
                                           previous, version, advice_level,
                                           epoch or "ep-%d" % len(rows))
        engine._append(rows, "transition", track)
        run = None
        if run_id:
            run = self._seed_launch(engine, rows, gens, version, track, models, session, run_id)
        return track, run

    def _seed_bogus_fallthrough(self, engine, host):
        """Append a current-policy ordinary run whose models hold a bad extra value:
        case 1 then yields no tier and falls through to the latest run's models."""
        models = self._models_for(host, 2)
        models["bogus"] = ""
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            prev = state["tracks"][(host, "executor", "low")]
            payload = engine._transition_payload(host, "executor", "low", 3, models, [3],
                                                 "capability_fallback", prev,
                                                 performance.POLICY_VERSION, "medium", "bogus-epoch")
            engine._append(rows, "transition", payload)
            self._seed_launch(engine, rows, {"s1": state["sessions"]["s1"]["generation"]},
                              performance.POLICY_VERSION, payload, models, "s1", "bogus-run")
            engine._commit(rows, access)

    # ------------------------------------------------------------ shapes
    def _shape_clean(self, engine, host):
        engine.set_enabled("s1", True)
        models = self._models_for(host, 1)
        self._prep_exec(engine, host, "low", models, self._all_steps(host, "executor", "low"))
        self._prep_adv(engine, host, models, self._all_steps(host, "advisor"), advice_level="medium")
        self._prep_exec(engine, host, "medium", models, self._all_steps(host, "executor", "low"))

    def _shape_design_only(self, engine, host):
        engine.set_enabled("s1", True)
        self._prep_exec(engine, host, "design", self._models_for(host, 1),
                        self._all_steps(host, "executor", "design"))

    def _shape_design_newest_revert(self, engine, host):
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
        self._prep_exec(engine, host, "low", self._models_for(host, 2), steps)
        self._seed_bogus_fallthrough(engine, host)
        self._prep_exec(engine, host, "design", self._models_for(host, 1),
                        self._all_steps(host, "executor", "design"))

    def _shape_retired_high_rung(self, engine, host):
        version = ladder.SIXTH_POLICY_VERSION
        rows, gens = self._seed_start(engine, version)
        models = self._models_for(host, 1)
        high_step = len(ladder.track_ladder(version, host, "executor", "high")) - 1
        self._seed_track(engine, rows, gens, version, host, "executor", "high", high_step,
                         models, [high_step], run_id="v6-high-run")
        self._seed_track(engine, rows, gens, version, host, "executor", "low", 0,
                         models, [0], run_id="v6-low-run")
        engine._commit(rows)
        engine.adopt_policy()
        self._prep_exec(engine, host, "low", models, [0, 1, 2])

    def _seed_two_generation_low(self, engine, host, version):
        rows, gens = self._seed_start(engine, version)
        first, _run = self._seed_track(engine, rows, gens, version, host, "executor", "low", 0,
                                       self._models_for(host, 1), [0], run_id="old-low-1")
        self._seed_track(engine, rows, gens, version, host, "executor", "low", 0,
                         self._models_for(host, 2), [0], reason="model_version_changed",
                         previous=first, run_id="old-low-2")
        return rows, gens

    def _shape_retired_revert_exempt(self, engine, host):
        rows, _gens = self._seed_two_generation_low(engine, host, ladder.SIXTH_POLICY_VERSION)
        engine._commit(rows)
        engine.adopt_policy()
        self._prep_exec(engine, host, "medium", self._models_for(host, 1),
                        self._all_steps(host, "executor", "low"))

    def _shape_launch_only_this(self, engine, host):
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        extra = self._extra_family(host)
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
        self._prep_exec(engine, host, "low",
                        self._models_for(host, 1, **{extra: extra + "-v2"}), steps)
        self._prep_exec(engine, host, "medium", self._models_for(host, 1), steps)

    def _shape_launch_only_other(self, engine, host):
        engine.set_enabled("s1", True)
        engine.set_enabled("s2", True)
        steps = self._all_steps(host, "executor", "low")
        extra = self._extra_family(host)
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
        self._prep_exec(engine, host, "low",
                        self._models_for(host, 1, **{extra: extra + "-v2"}), steps, session="s2")
        self._prep_exec(engine, host, "medium", self._models_for(host, 1), steps)

    def _shape_dropped_family(self, engine, host):
        engine.set_enabled("s1", True)
        if host == "codex":
            self._prep_exec(engine, host, "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2, 3])
            self._prep_exec(engine, host, "low", {"terra": "terra-v1", "sol": "sol-v2"}, [0, 1, 2, 3])
            self._prep_exec(engine, host, "low", {"terra": "terra-v1", "sol": "sol-v3"}, [0, 1, 2, 3])
            self._prep_exec(engine, host, "low", {"terra": "terra-v2"}, [0, 1, 2])
            self._prep_exec(engine, host, "medium", {"terra": "terra-v2", "sol": "sol-v1"}, [0, 1, 2, 3])
        else:
            steps = self._all_steps(host, "executor", "low")
            self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
            self._prep_exec(engine, host, "low", self._models_for(host, 1, opus="opus-v2"), steps)
            self._prep_exec(engine, host, "low", self._models_for(host, 1, opus="opus-v3"), steps)
            self._prep_exec(engine, host, "low",
                            {"haiku": "haiku-v2", "sonnet": "sonnet-v1", "fable": "fable-v1"},
                            [0, 1, 2, 3])
            self._prep_exec(engine, host, "medium", self._models_for(host, 1), steps)

    def _shape_rollback_aba(self, engine, host):
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
        self._prep_exec(engine, host, "low", self._models_for(host, 2), steps)
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps,
                        allow_model_revert=True)
        self._prep_exec(engine, host, "medium", self._models_for(host, 1), steps)

    def _shape_alias_spellings(self, engine, host):
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        families = self._families(host)
        aliased = {family: family.capitalize() + "-V1" for family in families}
        self._prep_exec(engine, host, "low", aliased, steps)
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps)
        self._prep_exec(engine, host, "low", self._models_for(host, 2), steps)
        loud = {family: (family + "-v1").upper() for family in families}
        self._prep_exec(engine, host, "medium", loud, steps)

    def _shape_promoted_track(self, engine, host):
        engine.set_enabled("s1", True)
        models = self._models_for(host, 1)
        for _attempt in range(40):
            status = engine.status("s1")
            step = next((track["step"] for track in status["tracks"]
                         if track["platform"] == host and track["role"] == "executor"
                         and track["tier"] == "low"), 0)
            if step >= 2:
                break
            run = self._prep_exec(engine, host, "low", models, [0, 1, 2])
            self._assess_run(engine, run, score=4)
        self.assertTrue(step >= 2, "promoted-track builder did not promote the low track")
        self._prep_exec(engine, host, "high" if host == "claude" else "medium", models,
                        [0, 1, 2, 3])

    def _shape_capability_fallback(self, engine, host):
        engine.set_enabled("s1", True)
        if host == "codex":
            self._prep_exec(engine, host, "low", {"terra": "terra-v1", "sol": "sol-v1"}, [1, 2])
            self._prep_exec(engine, host, "low", {"terra": "terra-v2", "sol": "sol-v1"}, [1, 2])
            self._prep_exec(engine, host, "low", {"terra": "terra-v2", "sol": "sol-v1"}, [2])
            self._prep_exec(engine, host, "medium", {"terra": "terra-v2", "sol": "sol-v1"}, [1, 2])
        else:
            self._prep_exec(engine, host, "low", self._models_for(host, 1), [1, 2])
            self._prep_exec(engine, host, "low", self._models_for(host, 2), [1, 2])
            self._prep_exec(engine, host, "low", self._models_for(host, 2), [2])
            self._prep_exec(engine, host, "medium", self._models_for(host, 2), [1, 2])

    def _shape_older_policy_guard(self, engine, host):
        version = ladder.SIXTH_POLICY_VERSION
        rows, gens = self._seed_start(engine, version)
        extra = self._extra_family(host)
        track, _run = self._seed_track(engine, rows, gens, version, host, "executor", "low", 0,
                                       self._models_for(host, 1), [0], run_id="v6-low-1")
        self._seed_launch(engine, rows, gens, version, track,
                          self._models_for(host, 1, **{extra: extra + "-v2"}), "s1", "v6-low-2")
        engine._commit(rows)
        engine.adopt_policy()
        steps = self._all_steps(host, "executor", "low")
        self._prep_exec(engine, host, "low",
                        self._models_for(host, 1, **{extra: extra + "-v3"}), steps)
        self._prep_exec(engine, host, "medium", self._models_for(host, 1), steps)

    def _shape_guard_case2_design(self, engine, host):
        engine.set_enabled("s1", True)
        engine.set_enabled("s2", True)
        steps = self._all_steps(host, "executor", "low")
        self._prep_exec(engine, host, "low", self._models_for(host, 1), steps, session="s2")
        self._prep_exec(engine, host, "low", self._models_for(host, 2), steps, session="s2")
        self._prep_exec(engine, host, "design", self._models_for(host, 1),
                        self._all_steps(host, "executor", "design"))

    def _shape_advisor_retired_replacement(self, engine, host):
        version = ladder.SIXTH_POLICY_VERSION
        rows, gens = self._seed_start(engine, version)
        step = 2 if host == "codex" else 3
        self._seed_track(engine, rows, gens, version, host, "advisor", None, step,
                         self._models_for(host, 1), [step], run_id="v6-advisor-run")
        engine._commit(rows)
        engine.adopt_policy()

    def _shape_advisor_case2_live_revert(self, engine, host):
        version = ladder.SIXTH_POLICY_VERSION
        rows, gens = self._seed_start(engine, version)
        self._seed_track(engine, rows, gens, version, host, "advisor", None, 0,
                         self._models_for(host, 1), [0], run_id="v6-advisor-run")
        engine._commit(rows)
        engine.adopt_policy()
        available = self._all_steps(host, "advisor")
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            retired = state["retired"][(host, "advisor", None)]
            step = performance._migrated_step(retired, None, 0, available,
                                              performance.POLICY_VERSION, "medium")
            payload = engine._transition_payload(host, "advisor", None, step,
                                                 self._models_for(host, 2), available,
                                                 "policy_migrated", retired,
                                                 performance.POLICY_VERSION, "medium",
                                                 "advisor-live-epoch")
            engine._append(rows, "transition", payload)
            engine._commit(rows, access)

    def _shape_advisor_raised_floor(self, engine, host):
        engine.set_enabled("s1", True)
        models = self._models_for(host, 1)
        steps = self._all_steps(host, "advisor")
        self._prep_adv(engine, host, models, steps, advice_level="medium")
        self._prep_adv(engine, host, models, steps, advice_level="super_high")

    def _shape_v4_retired(self, engine, host):
        if host == "claude":
            version = ladder.FOURTH_POLICY_VERSION
            rows, gens = self._seed_start(engine, version)
            old = {"haiku": "haiku-v1", "sonnet": "sonnet-v1", "opus": "opus-v1"}
            self._seed_track(engine, rows, gens, version, host, "executor", "high", 5,
                             old, [5], run_id="v4-high-run")
            engine._commit(rows)
            engine.adopt_policy()
            self._prep_exec(engine, host, "low", self._models_for(host, 1), [0, 1, 2])
        else:
            version = ladder.FOURTH_POLICY_VERSION
            rows, gens = self._seed_start(engine, version)
            self._seed_track(engine, rows, gens, version, host, "executor", "business_doc", 5,
                             self._models_for(host, 1), [5], run_id="v4-business-run")
            engine._commit(rows)
            engine.adopt_policy()
            self._prep_exec(engine, host, "low", self._models_for(host, 1), [0, 1, 2])

    def _shape_unadopted_v6(self, engine, host):
        version = ladder.SIXTH_POLICY_VERSION
        rows, gens = self._seed_two_generation_low(engine, host, version)
        _floors = ladder.policy(version)[1][host]
        self._seed_track(engine, rows, gens, version, host, "executor", "medium",
                         _floors["medium"], self._models_for(host, 1), [_floors["medium"]],
                         run_id="v6-medium-run")
        engine._commit(rows)

    def _shape_other_platform_only(self, engine, host):
        engine.set_enabled("s1", True)
        other = "claude" if host == "codex" else "codex"
        self._prep_exec(engine, other, "low", self._models_for(other, 1),
                        self._all_steps(other, "executor", "low"))

    def _shape_no_runs(self, engine, host):
        engine.set_enabled("s1", True)

    # ------------------------------------------------------------ printing
    @staticmethod
    def _loads_template(text):
        return json.loads(text.replace("[<supported rung indices>]", '"<steps>"')
                          .replace("<true|false>", "true"))

    def _body_of_stdin(self, template):
        lines = template.split("\n")
        return self._loads_template("\n".join(lines[1:-1]))

    def _body_of_json(self, template):
        rest = template[template.index(" --json ") + len(" --json "):].strip()
        if rest.startswith("--% "):
            rest = rest[4:].strip()
        if len(rest) >= 2 and rest[0] in "'\"" and rest[-1] == rest[0]:
            rest = rest[1:-1]
        return self._loads_template(rest.replace('\\"', '"'))

    @staticmethod
    def _case_of(request):
        if request.get("models") == {"<family>": "<model id>"}:
            return 3
        if isinstance(request.get("available_steps"), str):
            return 2
        return 1

    @staticmethod
    def _offered(text):
        if not isinstance(text, str):
            return []
        text = text.strip()
        if text.startswith("<") and text.endswith(">"):
            text = text[1:-1]
        return [part for part in text.split("|") if part]

    def _filled_executor(self, host, tier, request):
        models = request["models"]
        if models == {"<family>": "<model id>"}:
            models = self._models_for(host, "fill")
        steps = request["available_steps"]
        if isinstance(steps, str):
            steps = self._all_steps(host, "executor", tier)
        return dict(platform=host, role="executor", tier=tier, models=dict(models),
                    available_steps=list(steps))

    def _advisor_fill(self, host, level, complexities):
        for complexity in complexities:
            for purpose in ("planning", "design", "execution"):
                for needed in (False, True):
                    try:
                        context = performance.advisor_context(host, complexity, purpose, needed)
                    except ValueError:
                        continue
                    if context["consult"] and context["starting_step"] <= ladder.ADVICE_FLOORS[level]:
                        return dict(purpose=purpose, complexity=complexity, needed=needed)
        return None

    def _filled_advisor(self, host, level, request, fill):
        models = request["models"]
        if models == {"<family>": "<model id>"}:
            models = self._models_for(host, "fill")
        steps = request["available_steps"]
        if isinstance(steps, str):
            steps = self._all_steps(host, "advisor")
        return dict(platform=host, role="advisor", advice_level=level, models=dict(models),
                    available_steps=list(steps), purpose=fill["purpose"],
                    complexity=fill["complexity"], needed=fill["needed"])

    def _attempt(self, engine, original, request):
        engine.path.write_bytes(original)
        fresh = Engine(engine.root, engine.user)
        try:
            if request["role"] == "advisor":
                fresh.prepare("s1", request["platform"], "advisor", None, request["models"],
                              request["available_steps"], advice_level=request["advice_level"],
                              purpose=request["purpose"], complexity=request["complexity"],
                              needed=request["needed"], allow_model_revert=False)
            else:
                fresh.prepare("s1", request["platform"], "executor", request["tier"],
                              request["models"], request["available_steps"],
                              allow_model_revert=False)
        except Exception as error:
            return False, "%s: %s" % (type(error).__name__, error)
        return True, ""

    @staticmethod
    def _history_mismatches(rows, scan):
        wanted = set()
        for row in rows:
            if row["event_type"] not in ("transition", "launch"):
                continue
            data = row["data"]
            if data.get("role") != "executor":
                continue
            platform, tier = data.get("platform"), data.get("tier")
            if platform not in ("claude", "codex") or tier not in ("low", "medium", "high", "design"):
                continue
            families = set()
            if isinstance(data.get("models"), dict):
                families.update(data["models"])
            if isinstance(data.get("family"), str):
                families.add(data["family"])
            for family in families:
                wanted.add((platform, tier, family))
        mismatches = []
        for platform, tier, family in sorted(wanted):
            expected = performance._family_model_ids(
                rows, {"platform": platform, "role": "executor", "tier": tier}, family)
            entry = scan.histories.get((platform, tier))
            got = list(entry[1].get(family, [])) if entry else []
            if got != list(expected):
                mismatches.append((platform, tier, family, list(expected), got))
        return mismatches

    # ------------------------------------------------------------ the parity sweep
    def test_offer_paths_match_prepare(self):
        seen = set()
        shapes = [
            ("clean-current", self._shape_clean),
            ("design-only", self._shape_design_only),
            ("design-newest-revert", self._shape_design_newest_revert),
            ("retired-high-rung", self._shape_retired_high_rung),
            ("retired-revert-exempt", self._shape_retired_revert_exempt),
            ("launch-only-this-session", self._shape_launch_only_this),
            ("launch-only-other-session", self._shape_launch_only_other),
            ("dropped-family", self._shape_dropped_family),
            ("rollback-aba", self._shape_rollback_aba),
            ("alias-spellings", self._shape_alias_spellings),
            ("promoted-track", self._shape_promoted_track),
            ("capability-fallback", self._shape_capability_fallback),
            ("older-policy-history", self._shape_older_policy_guard),
            ("guard-case2-design", self._shape_guard_case2_design),
            ("advisor-retired-replacement", self._shape_advisor_retired_replacement),
            ("advisor-case2-live-revert", self._shape_advisor_case2_live_revert),
            ("advisor-raised-floor", self._shape_advisor_raised_floor),
            ("v4-v5-retired", self._shape_v4_retired),
            ("unadopted-v6", self._shape_unadopted_v6),
            ("other-platform-only", self._shape_other_platform_only),
            ("no-runs-this-session", self._shape_no_runs),
        ]
        for shape_name, builder in shapes:
            for host in ("claude", "codex"):
                with self.subTest(shape=shape_name, host=host):
                    root = self.base / ("a0-%s-%s" % (shape_name, host))
                    root.mkdir()
                    engine = Engine(root, "u1")
                    builder(engine, host)
                    original = engine.path.read_bytes()
                    with engine._locked(create=False) as access:
                        rows = engine._load(access)
                    state = engine._state(rows)
                    forms = []
                    for windows in (False, True):
                        templates = engine._templates("s1", state, host, windows=windows, rows=rows)
                        forms.append((
                            self._body_of_stdin(templates["prepare_template"]),
                            self._body_of_json(templates["prepare_json_template"]),
                            self._body_of_stdin(templates["prepare_advisor_template"]),
                            self._body_of_json(templates["prepare_advisor_json_template"]),
                        ))
                    self.assertEqual(forms[0], forms[1],
                                     "POSIX and Windows template bodies differ")
                    exec_req, _exec_json, adv_req, _adv_json = forms[0]
                    with self.subTest(printer="status-executor-forms-agree", shape=shape_name, host=host):
                        self.assertEqual(exec_req, _exec_json)
                        self.assertEqual(adv_req, _adv_json)
                    case = self._case_of(exec_req)
                    seen.add(("status-executor", case))
                    offered = self._offered(exec_req.get("tier"))
                    for tier in offered:
                        with self.subTest(printer="status-executor", case=case,
                                          shape=shape_name, host=host, tier=tier):
                            ok, error = self._attempt(
                                engine, original, self._filled_executor(host, tier, exec_req))
                            self.assertTrue(
                                ok, "status executor offered %s but prepare refused: %s" % (tier, error))
                    if case == 1:
                        for tier in ("low", "medium", "high"):
                            if tier in offered:
                                continue
                            self._left_out = True
                            with self.subTest(printer="status-executor-left-out", case=case,
                                              shape=shape_name, host=host, tier=tier):
                                ok, _error = self._attempt(
                                    engine, original, self._filled_executor(host, tier, exec_req))
                                self.assertFalse(
                                    ok, "status executor left out %s in case 1 but prepare accepted it" % tier)
                    acase = self._case_of(adv_req)
                    seen.add(("status-advisor", acase))
                    levels = self._offered(adv_req.get("advice_level"))
                    complexities = self._offered(adv_req.get("complexity"))
                    for level in levels:
                        with self.subTest(printer="status-advisor", case=acase,
                                          shape=shape_name, host=host, level=level):
                            fill = self._advisor_fill(host, level, complexities)
                            self.assertIsNotNone(
                                fill, "no consultable advisor fill remains for level %s" % level)
                            ok, error = self._attempt(
                                engine, original, self._filled_advisor(host, level, adv_req, fill))
                            self.assertTrue(
                                ok, "status advisor offered %s but prepare refused: %s" % (level, error))
                    scan = dispatch_guard._scan(engine.path.read_text(encoding="utf-8"), "s1", ())
                    mine = [(run_id, data) for run_id, data in scan.launches.items()
                            if data.get("session") == "s1"]
                    guard_req = json.loads(dispatch_guard._example(host, mine, scan))
                    gcase = self._case_of(guard_req)
                    seen.add(("guard", gcase))
                    for tier in self._offered(guard_req.get("tier")):
                        with self.subTest(printer="guard", case=gcase,
                                          shape=shape_name, host=host, tier=tier):
                            ok, error = self._attempt(
                                engine, original, self._filled_executor(host, tier, guard_req))
                            self.assertTrue(
                                ok, "guard offered %s but prepare refused: %s" % (tier, error))
                    with self.subTest(printer="guard-history-equality", shape=shape_name, host=host):
                        self.assertEqual([], self._history_mismatches(rows, scan))
                    engine.path.write_bytes(original)
        for printer in ("status-executor", "status-advisor", "guard"):
            for case in (1, 2, 3):
                self.assertIn((printer, case), seen,
                              "printer %s never hit case %d" % (printer, case))
        self.assertTrue(self._left_out, "no shape left a tier out in executor case 1")

class A0ViewParityTests(ControllerCase):
    """QA01-A0-parity (r8e0/F-C1b-1, ADV-R9 section 2): the views the
    printers judge against must equal the view `prepare` really uses.

    Comparing guard output with a recomputation through the same helper
    proves nothing once there is one helper, so this test spies on
    `ladder.accept`: a recording wrapper stores its `view` argument and
    then calls the real function. `prepare` is run on a copy of the
    ledger with every family filled in (the view is recorded before any
    refusal, so even a refused probe records it), and the guard's
    `views[tier]`, the status Executor `track_views` and the status
    Advisor view must equal the recorded `(step, current_ids, history)`
    over the families `prepare` checks. Ledgers are built through the
    real Engine (the existing A0 sweep shapes plus four new ones), never
    hand-built views.

    The assessment window cannot differ: `prepare` passes the recorded
    window (performance.py:3060-3062) while the templates pass none, but
    `recommend`'s refusals do not depend on the window
    (ladder.py:837-845 decides availability before the window is read
    for a move, and the window only picks among supported rungs), so
    only the view -- step, current ids, history -- is compared here.

    Expected red today (QA02 turns it green; no production edit in this
    cycle): the guard subTests of the four new shapes fail, because the
    guard copy of the current-id rule takes a non-track family's id
    from its last own-family row while `prepare` takes `ids[-1]`; the
    status and prepare comparisons pass.
    """

    # ------------------------------------------------------------ builders
    def _families(self, host):
        return ("terra", "sol", "astra") if host == "codex" else ("haiku", "sonnet", "opus", "fable")

    def _gen(self, host, gen):
        return {family: "%s-v%s" % (family, gen) for family in self._families(host)}

    def _all_steps(self, host, role, tier=None):
        return list(range(len(ladder.track_ladder(performance.POLICY_VERSION, host, role, tier))))

    def _low(self, engine, host, gen, steps, session="s1", **extra):
        return engine.prepare(session, host, "executor", "low",
                              self._gen(host, gen), steps, **extra)

    def _diverge(self, engine, host, moved_gen, session="s1"):
        """Own-family move, fallback up, then a launch-only move of the old
        family inside the new family's launches (shapes 1 and 4)."""
        if host == "codex":
            own, new_steps = "terra", [3, 4, 5]
        else:
            own, new_steps = "haiku", [3]
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        self._low(engine, host, 1, steps)
        self._low(engine, host, 2, steps)
        fallen = self._low(engine, host, 2, new_steps)
        self.assertEqual(fallen["family"], "sol" if host == "codex" else "sonnet")
        moved = self._gen(host, 2)
        moved[own] = "%s-v%s" % (own, moved_gen)
        return engine.prepare(session, host, "executor", "low", moved, new_steps)

    def _shape_fallback_then_launch_move(self, engine, host):
        # r8e0, r8el/F-C1b-1, r8ehi/F-P2a-1: terra (codex) / haiku (claude)
        # moves v1 -> v2 as the track's own family, the track falls back
        # up into sol/sonnet, then the old family moves to v3 only inside
        # a sol/sonnet launch's models map.
        launched = self._diverge(engine, host, 3)
        own = "terra" if host == "codex" else "haiku"
        self.assertEqual(launched["models"][own], own + "-v3")

    def _shape_rollback_aba_across_family(self, engine, host):
        # r8el/F-C1a-1: an allow_model_revert A>B>A rollback across a family
        # switch (v2 -> v1 while on the new family), then the old family
        # advances to v3 launch-only. The last own-family row is the v2
        # transition; the recorded current id is v3.
        if host == "codex":
            own, new_steps = "terra", [3, 4, 5]
        else:
            own, new_steps = "haiku", [3]
        engine.set_enabled("s1", True)
        steps = self._all_steps(host, "executor", "low")
        self._low(engine, host, 1, steps)
        self._low(engine, host, 2, steps)
        self._low(engine, host, 2, new_steps)
        self._low(engine, host, 1, steps, allow_model_revert=True)
        moved = self._gen(host, 1)
        moved[own] = own + "-v3"
        engine.prepare("s1", host, "executor", "low", moved, new_steps)

    def _shape_demotion_then_launch_move(self, engine, host):
        # r8exh/F-C1a-1: perfect scores demote the track, it bumps its own
        # family, falls back up, then the old family moves launch-only.
        engine.set_enabled("s1", True)
        if host == "codex":
            start_steps, lower_steps, new_steps = [1], [0, 1], [3, 4, 5]
            own = "terra"
        else:
            start_steps, lower_steps, new_steps = [2], [0, 1, 2], [3]
            own = "haiku"
        # setUp enabled s1 already in other shapes via _low; the demotion
        # seed needs its own prepares from a fresh engine here.
        run = self._low(engine, host, 1, start_steps)
        for index in range(5):
            engine.assess(run["run_id"], 5, run["model_id"], run["effort"],
                          "a0-demote-%d" % index, True)
            if index < 4:
                run = self._low(engine, host, 1, start_steps)
        demoted = self._low(engine, host, 1, lower_steps)
        self.assertEqual(demoted["reason"], "perfect_performance")
        self._low(engine, host, 2, lower_steps, allow_model_revert=False)
        self._low(engine, host, 2, new_steps)
        moved = self._gen(host, 2)
        moved[own] = own + "-v3"
        engine.prepare("s1", host, "executor", "low", moved, new_steps)

    def _shape_two_session_models_move(self, engine, host):
        # r8ehi/F-PXa-1, r8emx/F-PXa-1: same diverging route as shape 1,
        # but the launch-only move is written by a second session.
        engine.set_enabled("s2", True)
        self._diverge(engine, host, 3, session="s2")

    # ------------------------------------------------------------ spy
    @staticmethod
    def _clone_view(view):
        if isinstance(view, tuple) and len(view) == 3:
            step, current_ids, history = view
            return (step, dict(current_ids),
                    {family: list(ids) for family, ids in history.items()})
        if isinstance(view, tuple) and len(view) == 2 and view[0] == "retired":
            return ("retired", view[1])
        return view

    def _recorded_view(self, engine, original, host, role, tier, models, steps):
        """Run `prepare` on a restored copy under a recording `ladder.accept`
        wrapper; return the cloned view it was called with (or None when
        `prepare` never reached `accept`, e.g. a fresh-track refusal)."""
        engine.path.write_bytes(original)
        recorded = []
        real_accept = ladder.accept

        def recording(view, *args, **kwargs):
            recorded.append(self._clone_view(view))
            return real_accept(view, *args, **kwargs)

        ladder.accept = recording
        try:
            try:
                engine.prepare("s1", host, role, tier, dict(models), list(steps),
                               advice_level="medium" if role == "advisor" else None)
            except Exception:
                pass  # the view is recorded before any refusal
        finally:
            ladder.accept = real_accept
            engine.path.write_bytes(original)
        return recorded[0] if recorded else None

    def _status_views(self, engine, rows, host):
        """The status Executor `track_views` and Advisor view `_templates`
        hands to `executor_template`/`advisor_template`, captured by
        wrapping those two template functions in the performance module
        and calling the real ones. Returns (track_views dict, advisor
        view); a tier absent from the dict is "absent" (fresh)."""
        with engine._locked(create=False) as access:
            state = engine._state(engine._load(access))
        captured = {}

        def executor_template(runs, platform=None, policy_version=performance.POLICY_VERSION,
                              current_steps=None, track_views=None):
            if track_views is not None:
                captured["executor"] = {tier: self._clone_view(view)
                                        for tier, view in track_views.items()}
            return ladder.executor_template(runs, platform, policy_version,
                                            current_steps, track_views)

        def advisor_template(runs, platform=None, policy_version=performance.POLICY_VERSION,
                             advisor_view="absent"):
            captured["advisor"] = self._clone_view(advisor_view)
            return ladder.advisor_template(runs, platform, policy_version, advisor_view)

        real_executor, real_advisor = performance.executor_template, performance.advisor_template
        performance.executor_template, performance.advisor_template = executor_template, advisor_template
        try:
            engine._templates("s1", state, host, windows=False, rows=rows)
        finally:
            performance.executor_template, performance.advisor_template = real_executor, real_advisor
        return captured.get("executor", {}), captured.get("advisor", "absent")

    @staticmethod
    def _project(view, families):
        """`(step, current_ids, history)` restricted to `families` (the set
        `prepare` checks when every family is filled in), or None."""
        if not (isinstance(view, tuple) and len(view) == 3):
            return None
        step, current_ids, history = view
        return (step,
                {family: current_ids[family] for family in families if family in current_ids},
                {family: list(history[family]) for family in families if family in history})

    def _assert_view_parity(self, host, role, tier, label, recorded, other):
        """Assert `other` equals the recorded `prepare` view over the checked
        families. A recorded retired/fresh view is not a live triple: the
        guard may then only leave the tier unknown (step None) or absent,
        and status may only carry the retired form -- one-directional
        live/retired/unknown parity (guard-offered means
        prepare-accepted; the guard cannot see retirement)."""
        families = set(self._families(host))
        if isinstance(recorded, tuple) and len(recorded) == 2 and recorded[0] == "retired":
            if label == "guard":
                self.assertTrue(
                    other is None or (isinstance(other, tuple) and len(other) == 3 and other[0] is None),
                    "guard view %r for a retired %s/%s track (recorded retired)" % (other, host, tier))
            else:
                # Status carries the retired form when it can judge the
                # migrated rung with the printed steps, else None (its
                # `track_views` catches the migration refusal): both mean
                # "no revert check", exactly as prepare. When it carries
                # the form, the source must be prepare's source.
                if other is not None:
                    self.assertEqual(("retired", recorded[1]), other,
                                     "%s view for retired %s/%s" % (label, host, tier))
            return
        if recorded is None:
            if label == "guard":
                self.assertTrue(
                    other is None or (isinstance(other, tuple) and len(other) == 3 and other[0] is None),
                    "guard view %r for a fresh %s/%s track (recorded None)" % (other, host, tier))
            else:
                self.assertTrue(
                    other in (None, "absent"),
                    "%s view %r for a fresh %s/%s track" % (label, other, host, tier))
            return
        expected = self._project(recorded, families)
        self.assertIsNotNone(expected, "recorded view for %s/%s is not a live triple" % (host, tier))
        self.assertEqual(expected, self._project(other, families),
                         "%s view != prepare's recorded view for %s %s %s"
                         % (label, host, role, tier))
        if other is not None and isinstance(other, tuple) and len(other) == 3:
            # Track step parity: the step is part of the triple above;
            # assert it by name so a step-only drift is quoted.
            self.assertEqual(expected[0], other[0],
                             "%s track step != prepare's step for %s %s %s"
                             % (label, host, role, tier))

    # ------------------------------------------------------------ sweep
    def test_views_match_what_prepare_uses(self):
        shapes = [
            ("clean-current", A0OfferParityTests._shape_clean),
            ("design-only", A0OfferParityTests._shape_design_only),
            ("design-newest-revert", A0OfferParityTests._shape_design_newest_revert),
            ("retired-high-rung", A0OfferParityTests._shape_retired_high_rung),
            ("retired-revert-exempt", A0OfferParityTests._shape_retired_revert_exempt),
            ("launch-only-this-session", A0OfferParityTests._shape_launch_only_this),
            ("launch-only-other-session", A0OfferParityTests._shape_launch_only_other),
            ("dropped-family", A0OfferParityTests._shape_dropped_family),
            ("rollback-aba", A0OfferParityTests._shape_rollback_aba),
            ("alias-spellings", A0OfferParityTests._shape_alias_spellings),
            ("promoted-track", A0OfferParityTests._shape_promoted_track),
            ("capability-fallback", A0OfferParityTests._shape_capability_fallback),
            ("older-policy-history", A0OfferParityTests._shape_older_policy_guard),
            ("guard-case2-design", A0OfferParityTests._shape_guard_case2_design),
            ("advisor-retired-replacement", A0OfferParityTests._shape_advisor_retired_replacement),
            ("advisor-case2-live-revert", A0OfferParityTests._shape_advisor_case2_live_revert),
            ("advisor-raised-floor", A0OfferParityTests._shape_advisor_raised_floor),
            ("v4-v5-retired", A0OfferParityTests._shape_v4_retired),
            ("unadopted-v6", A0OfferParityTests._shape_unadopted_v6),
            ("other-platform-only", A0OfferParityTests._shape_other_platform_only),
            ("no-runs-this-session", A0OfferParityTests._shape_no_runs),
            ("fallback-then-launch-move", self._shape_fallback_then_launch_move),
            ("rollback-aba-across-family", self._shape_rollback_aba_across_family),
            ("demotion-then-launch-move", self._shape_demotion_then_launch_move),
            ("two-session-models-move", self._shape_two_session_models_move),
        ]
        offer_helper = A0OfferParityTests("test_offer_paths_match_prepare")
        offer_helper._exec_n = 0
        offer_helper._left_out = False
        diverging = False
        for shape_name, builder in shapes:
            for host in ("claude", "codex"):
                with self.subTest(shape=shape_name, host=host):
                    root = self.base / ("a0view-%s-%s" % (shape_name, host))
                    root.mkdir()
                    engine = Engine(root, "u1")
                    # Existing A0 shapes run on a fresh sweep helper (their
                    # builders carry sweep state); the four new shapes are
                    # bound helpers of this class.
                    if getattr(builder, "__self__", None) is self:
                        builder(engine, host)
                    else:
                        builder(offer_helper, engine, host)
                    original = engine.path.read_bytes()
                    with engine._locked(create=False) as access:
                        rows = engine._load(access)
                    scan = dispatch_guard._scan(
                        engine.path.read_text(encoding="utf-8"), "s1", ())
                    _steps_view, guard_views = dispatch_guard._example_track_views(
                        host, [], scan)
                    guard_views = guard_views or {}
                    status_exec, status_adv = self._status_views(engine, rows, host)
                    families = self._families(host)
                    probe = {family: family + "-probe" for family in families}
                    for tier in ("low", "medium", "high", "design"):
                        recorded = self._recorded_view(
                            engine, original, host, "executor", tier, probe,
                            self._all_steps(host, "executor", tier))
                        with self.subTest(check="guard-executor", shape=shape_name,
                                          host=host, tier=tier):
                            self._assert_view_parity(
                                host, "executor", tier, "guard", recorded,
                                guard_views.get(tier))
                        with self.subTest(check="status-executor", shape=shape_name,
                                          host=host, tier=tier):
                            self._assert_view_parity(
                                host, "executor", tier, "status-executor", recorded,
                                status_exec.get(tier, "absent"))
                    recorded_adv = self._recorded_view(
                        engine, original, host, "advisor", None, probe,
                        self._all_steps(host, "advisor"))
                    # The guard builds no Advisor view (Executor-only by
                    # design); Advisor parity is status-only, asserted next.
                    with self.subTest(check="status-advisor", shape=shape_name, host=host):
                        self._assert_view_parity(
                            host, "advisor", None, "status-advisor", recorded_adv,
                            status_adv)
                    # Non-vacuity: at least one shape has a family whose
                    # last own-family row id differs from the last id
                    # (the two current-id rules disagree there).
                    for tier in ("low", "medium", "high", "design"):
                        entry = scan.histories.get((host, tier))
                        if not entry:
                            continue
                        current_ids, history = entry
                        for family, ids in history.items():
                            own_row_ids = [
                                data.get("model_id")
                                for row in rows
                                if row["event_type"] in ("transition", "launch")
                                for data in [row["data"]]
                                if (data.get("platform"), data.get("role"), data.get("tier"))
                                == (host, "executor", tier)
                                and data.get("family") == family
                                and isinstance(data.get("model_id"), str)]
                            if own_row_ids and own_row_ids[-1] != ids[-1]:
                                diverging = True
                    engine.path.write_bytes(original)
        self.assertTrue(diverging,
                        "no shape has a family whose last own-family row differs from the last id")

class PrepareCharacterisationPins(ControllerCase):
    """ADV-R8 section 4 pins (QA01-pins): retrospective characterisation of
    prepare behaviour that is green on C42r1 and must not move while prepare
    is later refactored behind one shared acceptance check (QA02-A1-extract).
    These pin current behaviour; they are not a red cycle. Each pin is
    mutation-sensitive: see the run report for the one-line mutations that
    make it fail in a scratch copy.

    P1: a flip back to an id the retired track held is NOT refused
    (calculator.md: the revert check needs a live track, so it does not apply
    to the first prepare after a retirement).
    P2: a request that is both a revert and has its current rung unavailable
    gets "model revert refused" (the revert check runs before the rung
    recommendation).
    P3: a refused prepare on an unadopted v6 ledger writes no adoption rows,
    on the migration-refusal path and on the revert path.
    P4: a refused Advisor request appends no advisor_context row.
    """

    V6_CODEX = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
    V6_CODEX_TERRA2 = {"terra": "terra-v2", "sol": "sol-v1", "astra": "astra-v1"}

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")

    def _rows(self):
        with self.engine.path.open(newline="", encoding="utf-8") as stream:
            return [dict(row, data=json.loads(row["data"])) for row in csv.DictReader(stream)]

    def _event_types(self):
        return [row["event_type"] for row in self._rows()]

    def _seed_v6_codex_low(self, second_models=None):
        """Commit a v6 codex low track at step 0 on `second_models` (or V6_CODEX),
        with a first generation on V6_CODEX retained in its history."""
        version = ladder.SIXTH_POLICY_VERSION
        rows = []
        self.engine._append(rows, "metadata", dict(root=str(self.engine.root), user_id=self.engine.user,
                                                    policy_version=version))
        self.engine._append(rows, "session", dict(session="s1", enabled=True,
                                                  generation="gen-v6", source="explicit"))
        first = self.engine._transition_payload("codex", "executor", "low", 0, self.V6_CODEX, [0],
                                                "initial", None, version, "medium", "v6-low-ep1")
        self.engine._append(rows, "transition", first)
        self.engine._append(rows, "launch", dict(first, run_id="v6-low-1", session="s1",
                                                 user_id=self.engine.user, session_generation="gen-v6",
                                                 mode="direct", policy_version=version,
                                                 models=self.V6_CODEX))
        if second_models is not None:
            second = self.engine._transition_payload("codex", "executor", "low", 0, second_models, [0],
                                                     "model_version_changed", first, version, "medium",
                                                     "v6-low-ep2")
            self.engine._append(rows, "transition", second)
            self.engine._append(rows, "launch", dict(second, run_id="v6-low-2", session="s1",
                                                     user_id=self.engine.user, session_generation="gen-v6",
                                                     mode="direct", policy_version=version,
                                                     models=second_models))
        self.engine._commit(rows)
        return rows

    def test_p1_flip_back_to_an_id_the_retired_track_held_is_not_refused(self):
        self._seed_v6_codex_low(second_models=self.V6_CODEX_TERRA2)
        result = self.engine.prepare("s1", "codex", "executor", "low", self.V6_CODEX, list(range(6)))
        self.assertEqual(result["reason"], "policy_migrated")
        self.assertEqual(result["model_id"], "terra-v1")
        self.assertEqual(result["models"]["terra"], "terra-v1")
        self.assertEqual(result["previous_epoch"], "v6-low-ep2")
        self.assertNotEqual(result["epoch"], "v6-low-ep2")
        self.assertEqual(self._event_types().count("policy_adoption"), 1)
        # The exemption is narrow: the fresh track now lives on terra-v1, so the
        # id the retired track ended on (terra-v2) is refused as a revert of the
        # live track, terra-v3 is a new first change, and flipping back to
        # terra-v1 after that move is refused again.
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from terra-v2 "
                                                "to terra-v1"):
            self.engine.prepare("s1", "codex", "executor", "low", self.V6_CODEX_TERRA2,
                                list(range(6)))
        moved = self.engine.prepare("s1", "codex", "executor", "low",
                                    {"terra": "terra-v3", "sol": "sol-v1", "astra": "astra-v1"},
                                    list(range(6)))
        self.assertEqual(moved["reason"], "model_version_changed")
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from terra-v1 "
                                                "to terra-v3"):
            self.engine.prepare("s1", "codex", "executor", "low", self.V6_CODEX, list(range(6)))

    def test_p2_a_revert_with_the_current_rung_unavailable_is_refused_as_a_revert(self):
        self.engine.set_enabled("s1", True)
        first = self.engine.prepare("s1", "codex", "executor", "low",
                                    {"terra": "terra-v1", "sol": "sol-v1"}, [5])
        self.assertEqual((first["step"], first["family"]), (5, "sol"))
        upgraded = self.engine.prepare("s1", "codex", "executor", "low",
                                       {"terra": "terra-v1", "sol": "sol-v2"}, [5])
        self.assertEqual(upgraded["reason"], "model_version_changed")
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused") as caught:
            self.engine.prepare("s1", "codex", "executor", "low",
                                {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2, 3, 4])
        self.assertNotIn("current rung unavailable", str(caught.exception))
        self.assertEqual(self.engine.path.read_bytes(), before)
        # Control: the same unavailable rung without a revert is refused for the rung.
        with self.assertRaisesRegex(ValueError, "current rung unavailable and no supported higher rung"):
            self.engine.prepare("s1", "codex", "executor", "low",
                                {"terra": "terra-v1", "sol": "sol-v2"}, [0, 1, 2, 3, 4])
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_p3a_refused_migration_on_an_unadopted_v6_ledger_writes_no_adoption_rows(self):
        version = ladder.SIXTH_POLICY_VERSION
        rows = []
        self.engine._append(rows, "metadata", dict(root=str(self.engine.root), user_id=self.engine.user,
                                                    policy_version=version))
        self.engine._append(rows, "session", dict(session="s1", enabled=True,
                                                  generation="gen-v6", source="explicit"))
        top = len(ladder.track_ladder(version, "codex", "executor", "high")) - 1
        track = self.engine._transition_payload("codex", "executor", "high", top, self.V6_CODEX, [top],
                                                "initial", None, version, "medium", "v6-high-ep")
        self.engine._append(rows, "transition", track)
        self.engine._append(rows, "launch", dict(track, run_id="v6-high-1", session="s1",
                                                 user_id=self.engine.user, session_generation="gen-v6",
                                                 mode="direct", policy_version=version,
                                                 models=self.V6_CODEX))
        self.engine._commit(rows)
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "current rung unavailable and no supported higher rung"):
            self.engine.prepare("s1", "codex", "executor", "high", self.V6_CODEX, [2])
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertNotIn("policy_adoption", self._event_types())
        # The ledger is still unadopted and usable: a migratable request adopts it.
        migrated = self.engine.prepare("s1", "codex", "executor", "high", self.V6_CODEX, list(range(6)))
        self.assertEqual(migrated["reason"], "policy_migrated")
        self.assertEqual(self._event_types().count("policy_adoption"), 1)

    def test_p3b_refused_prepare_after_adoption_on_a_v6_history_writes_nothing(self):
        self._seed_v6_codex_low(second_models=self.V6_CODEX_TERRA2)
        migrated = self.engine.prepare("s1", "codex", "executor", "low", self.V6_CODEX_TERRA2,
                                       list(range(6)))
        self.assertEqual((migrated["reason"], migrated["model_id"]), ("policy_migrated", "terra-v2"))
        self.assertEqual(self._event_types().count("policy_adoption"), 1)
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from terra-v1 "
                                                "to terra-v2"):
            self.engine.prepare("s1", "codex", "executor", "low", self.V6_CODEX, list(range(6)))
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertEqual(self._event_types().count("policy_adoption"), 1)

    def test_p4_a_refused_advisor_request_appends_no_advisor_context_row(self):
        self.engine.set_enabled("s1", True)
        started = self.engine.prepare("s1", "codex", "advisor", None,
                                      {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2],
                                      advice_level="high")
        self.assertEqual((started["step"], started["advice_level"]), (1, "high"))
        lowered = self.engine.prepare("s1", "codex", "advisor", None,
                                      {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2],
                                      advice_level="medium")
        self.assertEqual(lowered["epoch"], started["epoch"])
        contexts = [row["data"] for row in self._rows() if row["event_type"] == "advisor_context"]
        self.assertEqual(len(contexts), 1, "positive control: a surviving-epoch level change appends a row")
        self.assertEqual(contexts[0]["advice_level"], "medium")
        upgraded = self.engine.prepare("s1", "codex", "advisor", None,
                                       {"sol": "sol-v2", "astra": "astra-v1"}, [0, 1, 2],
                                       advice_level="medium")
        self.assertEqual(upgraded["reason"], "model_version_changed")
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused"):
            self.engine.prepare("s1", "codex", "advisor", None,
                                {"sol": "sol-v1", "astra": "astra-v1"}, [0, 1, 2],
                                advice_level="high")
        self.assertEqual(self.engine.path.read_bytes(), before)
        contexts = [row["data"] for row in self._rows() if row["event_type"] == "advisor_context"]
        self.assertEqual(len(contexts), 1)


class CodexPrepareNoticeTests(ControllerCase):
    NOTICE = ("Tell the user now. In-session /hooks may show Trusted while the runtime refuses; start a new "
              "Codex session and approve in the startup review.")
    KEY = 'optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0'

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.codex_home = self.base / "codex-home"
        self.codex_home.mkdir()
        self.env_extra = {"CODEX_HOME": str(self.codex_home)}
        self.ok(self.root, "u1", "s1", "on", env=self.env_extra)

    def prepare(self, platform="codex"):
        request = self.prepare_request() if platform == "codex" else dict(
            platform="claude", role="executor", tier="low", models=CLAUDE_MODELS, available_steps=list(range(7)))
        return self.ok(self.root, "u1", "s1", "prepare", request=request, env=self.env_extra)

    def test_prepare_on_codex_carries_the_notice_when_trust_is_not_unverified(self):
        for config, state in ((None, "untrusted"), ('[hooks.state."other:x:pre_tool_use:0:0"]\n', "untrusted")):
            with self.subTest(state=state):
                if config is not None:
                    (self.codex_home / "config.toml").write_text(config, encoding="utf-8")
                result = self.prepare()
                self.assertEqual(result["guard_trust"], state)
                self.assertEqual(result["guard_trust_notice"], self.NOTICE)

    def test_prepare_reports_unverified_without_a_notice_when_an_entry_exists(self):
        (self.codex_home / "config.toml").write_text('[hooks.state."%s"]\n' % self.KEY, encoding="utf-8")
        result = self.prepare()
        self.assertEqual(result.get("guard_trust"), "unverified")
        self.assertEqual(result["hooks_trust"], {"pre_tool_use": "unverified", "session_start": "untrusted",
                                                "stop": "untrusted", "user_prompt_submit": "untrusted"})
        self.assertIn("user_prompt_submit", result["guard_trust_instruction"])
        self.assertEqual(result["guard_self_test"]["task_name"], "ox_guard_selftest")
        self.assertNotIn("guard_trust_notice", result)
        (self.codex_home / "config.toml").unlink()
        result = self.prepare("claude")
        self.assertNotIn("guard_trust", result)
        self.assertNotIn("guard_trust_notice", result)

    def test_the_notice_is_never_stored(self):
        self.prepare()
        self.assertNotIn(b"guard_trust", self.ledger(self.root, "u1").read_bytes())


@unittest.skipUnless(os.path.exists("/usr/bin/python3"), "no /usr/bin/python3")
class SystemPythonTests(ControllerCase):
    """The new commands also run on the interpreter macOS ships (Python 3.9)."""

    def test_abandon_pending_runs_templates_and_stdin_work_under_usr_bin_python3(self):
        python = "/usr/bin/python3"
        root = self.base / "proj"
        root.mkdir()
        on = json.loads(self.cli(root, "u1", "s1", "on", python=python).stdout)
        self.assertIn("prepare_template", on)
        done = self.cli(root, "u1", "s1", "prepare", "-", python=python, stdin=json.dumps(self.prepare_request()))
        self.assertEqual(done.returncode, 0, done.stderr)
        run = json.loads(done.stdout)
        status = json.loads(self.cli(root, "u1", "s1", "status", python=python).stdout)
        self.assertEqual([item["run_id"] for item in status["pending_runs"]], [run["run_id"]])
        self.assertIn("assess_template", status)
        done = self.cli(root, "u1", "s1", "abandon", run["run_id"], "--reason", "x", python=python)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIs(json.loads(done.stdout)["abandoned"], True)
        status = json.loads(self.cli(root, "u1", "s1", "status", python=python).stdout)
        self.assertEqual(status["pending_runs"], [])



# ---------------------------------------------------------------- 0.7.6 pre-sweep repairs (package R4)

def nested_list(depth):
    value = []
    for _ in range(depth):
        value = [value]
    return value


def nested_json(depth):
    return "[" * depth + "]" * depth


class RevertRefusalOnEveryTransition(ControllerCase):
    """P2-01: the model-revert refusal applies to context_floor_raised and capability_fallback too."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def executor(self, terra, steps, **extra):
        return self.engine.prepare("s1", "codex", "executor", "low", {"terra": terra, "sol": "sol-v1"}, steps, **extra)

    def advisor(self, sol, level, **extra):
        return self.engine.prepare("s1", "codex", "advisor", None, {"sol": sol, "astra": "astra-v1"}, [0, 1, 2],
                                   advice_level=level, **extra)

    def test_capability_fallback_refuses_a_flip_back_to_an_id_the_track_already_left(self):
        self.executor("terra-v1", [1, 2])
        moved = self.executor("terra-v2", [1, 2])
        self.assertEqual(moved["reason"], "model_version_changed")
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused"):
            self.executor("terra-v1", [2])  # rung 1 is gone: capability_fallback, and terra-v1 is a revert
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")
        again = self.executor("terra-v1", [2], allow_model_revert=True)
        self.assertEqual((again["reason"], again["model_id"]), ("capability_fallback", "terra-v1"))

    def test_the_current_id_is_still_accepted_on_a_capability_fallback(self):
        self.executor("terra-v1", [1, 2])
        self.executor("terra-v2", [1, 2])
        fallback = self.executor("terra-v2", [2])
        self.assertEqual((fallback["reason"], fallback["model_id"]), ("capability_fallback", "terra-v2"))

    def test_context_floor_raised_refuses_a_flip_back_to_an_id_the_track_already_left(self):
        self.advisor("sol-v1", "medium")
        moved = self.advisor("sol-v2", "medium")
        self.assertEqual(moved["reason"], "model_version_changed")
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused"):
            self.advisor("sol-v1", "super_high")
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")
        raised = self.advisor("sol-v2", "super_high")
        self.assertEqual(raised["reason"], "context_floor_raised", "the current id is not a revert")

    def test_a_bypassed_revert_no_longer_makes_the_real_current_id_look_like_one(self):
        self.advisor("sol-v1", "medium")
        self.advisor("sol-v2", "medium")
        with self.assertRaises(ValueError):
            self.advisor("sol-v1", "super_high")
        status = self.engine.status("s1")
        self.assertEqual([track["model_id"] for track in status["tracks"]], ["sol-v2"])


class LenientOffRepairTests(DamagedLedgerCase):
    """P2-02 / PX-05: `off` works whenever the header line is intact, and says what to do when it cannot."""

    def last_rows(self):
        return read_records(self.path)

    def test_off_works_on_a_torn_tail_inside_a_quoted_field_and_keeps_a_copy_of_every_byte(self):
        torn = self.good[:-40]  # cut inside the launch row's quoted data field
        self.path.write_bytes(torn)
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual((result["session_state"], result["enabled"]), ("off", False))
        self.assertFalse(result["ledger_damaged"])
        self.assertTrue(result["ledger_repaired"])
        backups = [name for name in os.listdir(self.root / "model-perf") if ".corrupt-" in name]
        self.assertEqual(len(backups), 1)
        self.assertEqual((self.root / "model-perf" / backups[0]).read_bytes(), torn, "the damaged bytes are kept")
        status = self.ok(self.root, "u1", "sA", "status")
        self.assertEqual(status["session_state"], "off")
        self.assertEqual(self.ok(self.root, "u1", "sB", "status")["session_state"], "on")
        self.check_torn_legacy_ledger()

    def test_off_on_a_torn_tail_is_idempotent_and_the_second_call_writes_nothing(self):
        self.path.write_bytes(self.good[:-40])
        self.ok(self.root, "u1", "sA", "off")
        after = self.path.read_bytes()
        names = sorted(os.listdir(self.root / "model-perf"))
        self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(sorted(os.listdir(self.root / "model-perf")), names)

    def test_off_works_when_a_row_is_not_valid_utf8(self):
        lines = self.good.split(b"\r\n")
        lines[3] = lines[3].replace(b"sB", b"s\xff")
        damaged = b"\r\n".join(lines)
        self.path.write_bytes(damaged)
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual((report["first_bad"]["sequence"], report["first_bad"]["reason"]), (3, "invalid UTF-8 bytes"))
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual((result["session_state"], result["enabled"]), ("off", False))
        self.assertFalse(result["ledger_damaged"])
        self.assertEqual(Path(result["ledger_backup"]).read_bytes(), damaged)
        self.assertTrue(self.path.read_bytes().startswith(b"\r\n".join(lines[:3]) + b"\r\n"))
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor", "--repair")["healthy"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_off_works_on_a_header_only_ledger_and_leaves_a_healthy_one(self):
        header = self.good.split(b"\r\n")[0] + b"\r\n"
        self.path.write_bytes(header)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["session_state"], "off")
        self.assertTrue(self.path.read_bytes().startswith(header))
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_a_cut_after_the_header_leaves_a_ledger_off_can_still_use(self):
        header = self.good.split(b"\r\n")[0]
        for tail in (b"", b"\r\n", b"1,1,2026"):
            with self.subTest(tail=tail):
                self.path.write_bytes(header + b"\r\n" + tail if tail else header)
                done = self.cli(self.root, "u1", "sA", "off")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout)["session_state"], "off")

    def test_mangled_header_without_valid_copy_gives_repair_fallback(self):
        damaged = b"mangled header\n"
        self.path.write_bytes(damaged)
        repair = self.cli(self.root, "u1", "sA", "doctor", "--repair")
        self.assertEqual(repair.returncode, 1)
        self.assertIn("no valid rows to keep", repair.stderr)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("move the file aside", done.stderr)
        self.assertIn("backup", done.stderr)
        self.assertEqual(self.path.read_bytes(), damaged)

    def test_a_damaged_header_says_to_run_doctor_repair_and_then_off(self):
        records = read_records(self.path)
        records[0][3] = "kind"
        write_records(self.path, records)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        message = " ".join(done.stderr.split())
        self.assertIn("--repair", message)
        self.assertIn("doctor", message)
        self.assertIn("and then `off`", message)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        self.assertEqual(self.path.read_bytes(), damaged)

    def test_off_refusal_for_a_case_variant_ledger_prints_the_owner_repair_command(self):
        records = read_records(self.path)
        for row in records[1:]:
            row[4] = "U1"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"U1"')
        records[0][3] = "kind"
        write_records(self.path, records)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("--user U1 --repair doctor", done.stderr)
        self.assertTrue(done.stderr.strip().endswith("--user U1 doctor"), done.stderr)
        self.assertEqual(self.path.read_bytes(), damaged)

    def check_torn_legacy_ledger(self):
        for tracked in (False, True):
            with self.subTest(tracked=tracked):
                repo = self.repo("legacy with history") if tracked else self.root
                engine = Engine(repo, "u1")
                engine.set_enabled("legacy-session", True)
                records = read_records(engine.path)
                tier = records[0].index("tier")
                legacy = [row[:tier] + row[tier + 1:] for row in records]
                for row in legacy[1:]:
                    row[0] = "1"
                write_records(engine.path, legacy)
                healthy = engine.path.read_bytes()
                self.assertEqual(self.ok(repo, "u1", "legacy-session", "status")["session_state"], "on")
                self.assertEqual(engine.path.read_bytes(), healthy)
                if tracked:
                    git(repo, "add", "-f", str(engine.path))
                    git(repo, "commit", "-qm", "legacy ledger")
                damaged = healthy + b'1,3,"torn'
                engine.path.write_bytes(damaged)
                self.assertEqual(self.ok(repo, "u1", "sA", "doctor")["valid_prefix_rows"], len(legacy) - 1)
                prefs = self.base / "prefs.json"
                result = self.ok(repo, "u1", "legacy-session", "off", env={"OPTIMAX_PREFS_PATH": str(prefs)})
                self.assertFalse(prefs.exists())
                self.assertFalse(result["ledger_damaged"])
                self.assertEqual(Path(result["ledger_backup"]).read_bytes(), damaged)
                repaired = read_records(engine.path)
                self.assertEqual(repaired[:-1], records)
                self.assertEqual(repaired[-1][0], "2")
                self.assertEqual(self.ok(repo, "u1", "legacy-session", "status")["session_state"], "off")

    def test_off_accepts_a_recorded_legacy_session_id_on_a_damaged_ledger_only(self):
        """A legacy session id recorded in the valid prefix can be turned off on a damaged ledger (as on a
        healthy one); the same id, unrecorded there, is still refused by the session grammar."""
        with self.subTest(case="recorded"):
            root = self.base / "recorded-legacy-id"
            root.mkdir()
            engine = Engine(root, "u1")
            engine.set_enabled("legacy-session", True)
            records = read_records(engine.path)
            event_type_index = records[0].index("event_type")
            expected = [list(row) for row in records]
            for row in expected:
                if row[event_type_index] == "session":
                    row[-1] = row[-1].replace('"session":"legacy-session"', '"session":"sess/123"')
                    self.assertIn('"session":"sess/123"', row[-1])
            tier = records[0].index("tier")
            legacy = [row[:tier] + row[tier + 1:] for row in expected]
            for row in legacy[1:]:
                row[0] = "1"
            write_records(engine.path, legacy)
            healthy = engine.path.read_bytes()
            self.assertEqual(self.ok(root, "u1", "sess/123", "status")["session_state"], "on")
            self.assertEqual(engine.path.read_bytes(), healthy)
            damaged = healthy + b'1,3,"torn'
            engine.path.write_bytes(damaged)
            self.assertEqual(self.ok(root, "u1", "sA", "doctor")["valid_prefix_rows"], 2)
            result = self.ok(root, "u1", "sess/123", "off")
            self.assertEqual((result["session_state"], result["enabled"]), ("off", False))
            self.assertFalse(result["ledger_damaged"])
            self.assertTrue(result["ledger_repaired"])
            self.assertEqual(Path(result["ledger_backup"]).read_bytes(), damaged)
            repaired = read_records(engine.path)
            self.assertEqual(repaired[:-1], expected)
            self.assertEqual((repaired[-1][0], repaired[-1][1], repaired[-1][event_type_index]),
                             ("2", "3", "session"))
            off_data = json.loads(repaired[-1][-1])
            self.assertEqual((off_data["session"], off_data["enabled"]), ("sess/123", False))
            self.assertEqual(self.ok(root, "u1", "sess/123", "status")["session_state"], "off")
        with self.subTest(case="unrecorded"):
            other = self.base / "unrecorded-legacy-id"
            other.mkdir()
            engine = Engine(other, "u1")
            engine.set_enabled("sA", True)
            damaged = engine.path.read_bytes() + b'1,3,"torn'
            engine.path.write_bytes(damaged)
            done = self.cli(other, "u1", "sess/123", "off")
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("session must be 1 to 128 characters", done.stderr)
            self.assertEqual(engine.path.read_bytes(), damaged, "nothing was written")
            self.assertEqual(os.listdir(other / "model-perf"), [engine.path.name], "no backup was written")

    def test_off_accepts_a_legacy_session_id_recorded_only_outside_the_valid_prefix(self):
        """A recorded legacy id counts for `off` even when its row is outside the valid prefix: with no
        valid prefix at all, and when its own row is the first bad row that a repair would cut."""
        def legacy_ledger(name):
            root = self.base / name
            root.mkdir()
            engine = Engine(root, "u1")
            engine.set_enabled("legacy-session", True)
            records = read_records(engine.path)
            event_type_index = records[0].index("event_type")
            timestamp_index = records[0].index("timestamp")
            expected = [list(row) for row in records]
            for row in expected:
                if row[event_type_index] == "session":
                    row[-1] = row[-1].replace('"session":"legacy-session"', '"session":"sess/123"')
                    self.assertIn('"session":"sess/123"', row[-1])
            tier = records[0].index("tier")
            legacy = [row[:tier] + row[tier + 1:] for row in expected]
            for row in legacy[1:]:
                row[0] = "1"
            write_records(engine.path, legacy)
            return root, engine, legacy, timestamp_index

        with self.subTest(case="no-valid-prefix"):
            root, engine, legacy, timestamp_index = legacy_ledger("legacy-no-valid-prefix")
            legacy[1][timestamp_index] = "not-a-time"  # the metadata row (sequence 1) is bad
            write_records(engine.path, legacy)
            self.assertEqual(self.ok(root, "u1", "sA", "doctor")["valid_prefix_rows"], 0)
            done = self.cli(root, "u1", "sess/123", "off")
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
            self.assertEqual((result["session_state"], result["enabled"]), ("off", False))
            repaired = read_records(engine.path)
            self.assertEqual(len(repaired), len(legacy) + 1)
            self.assertEqual(repaired[-1][repaired[0].index("event_type")], "session")
            off_data = json.loads(repaired[-1][-1])
            self.assertEqual((off_data["session"], off_data["enabled"]), ("sess/123", False))
        with self.subTest(case="own-row-is-the-bad-row"):
            root, engine, legacy, timestamp_index = legacy_ledger("legacy-own-row-bad")
            legacy[2][timestamp_index] = "not-a-time"  # sess/123's own session row (sequence 2) is bad
            write_records(engine.path, legacy)
            self.assertEqual(self.ok(root, "u1", "sA", "doctor")["valid_prefix_rows"], 1)
            done = self.cli(root, "u1", "sess/123", "off")
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
            self.assertEqual((result["session_state"], result["enabled"]), ("off", False))
            repaired = read_records(engine.path)
            self.assertEqual(repaired[-1][repaired[0].index("event_type")], "session")
            off_data = json.loads(repaired[-1][-1])
            self.assertEqual((off_data["session"], off_data["enabled"]), ("sess/123", False))

    def test_an_empty_file_or_a_cut_header_starts_a_fresh_ledger_with_off_recorded(self):
        for content in (b"", b"\r\n", self.good[:20], self.good.split(b"\r\n")[0][:-1]):
            with self.subTest(content=content[:20]):
                self.path.write_bytes(content)
                done = self.cli(self.root, "u1", "sA", "off")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout)["session_state"], "off")
                self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])
                self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
                for name in os.listdir(self.root / "model-perf"):
                    if ".corrupt-" in name:
                        self.assertEqual((self.root / "model-perf" / name).read_bytes(), content)
                        (self.root / "model-perf" / name).unlink()

    def test_off_works_after_a_stray_quote_in_the_middle_of_the_file(self):
        lines = self.good.split(b"\r\n")
        lines[3] += b"x"  # sB's row ends with a stray character after its closing quote
        damaged = b"\r\n".join(lines)
        self.path.write_bytes(damaged)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["session_state"], "off")
        self.assertEqual([(self.root / "model-perf" / name).read_bytes() for name in os.listdir(self.root / "model-perf")
                          if ".corrupt-" in name], [damaged])

    def test_off_works_with_a_nul_byte_in_a_row(self):
        lines = self.good.split(b"\r\n")
        lines[3] = lines[3].replace(b"sB", b"s\x00B")
        self.path.write_bytes(b"\r\n".join(lines))
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["session_state"], "off")

    def test_off_works_when_the_file_starts_with_a_byte_order_mark(self):
        marked = b"\xef\xbb\xbf" + self.good
        self.path.write_bytes(marked)
        self.assertEqual(self.cli(self.root, "u1", "sA", "status").returncode, 1)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertEqual(self.ok(self.root, "u1", "sB", "status")["session_state"], "on")
        self.assertEqual([(self.root / "model-perf" / name).read_bytes() for name in os.listdir(self.root / "model-perf")
                          if ".corrupt-" in name], [marked])

    def test_a_mangled_header_with_a_valid_committed_copy_names_git_restore(self):
        repo = self.repo("tracked")
        engine = Engine(repo, "u1")
        engine.set_enabled("sA", True)
        git(repo, "add", "model-perf")
        git(repo, "commit", "-q", "-m", "ledger")
        path = self.ledger(repo, "u1")
        path.write_bytes(path.read_bytes().replace(b"event_type", b"kind", 1))
        done = self.cli(repo, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assertIn("git -C %s restore --source=HEAD --worktree -- model-perf/u1-model-perf.csv"
                      % _hostcase.quote(str(repo.resolve())), done.stderr)
        self.assertNotIn("--repair", done.stderr.split("Or diagnose")[0])


class OffNamesAnotherUsersLegacyHolder(ControllerCase):
    """r4emx/F-C1-1: `off` names another user's ledger holding a legacy id before its form is checked
    (calculator.md:71); the owner's own legacy `off` still works, and `--allow-second-user` never
    lets an unrecorded legacy id be written."""

    def bob_legacy_ledger(self, name, damage="healthy"):
        root = self.base / name
        root.mkdir()
        engine = Engine(root, "bob")
        engine.set_enabled("legacy-session", True)
        records = read_records(engine.path)
        event_type_index = records[0].index("event_type")
        timestamp_index = records[0].index("timestamp")
        expected = [list(row) for row in records]
        for row in expected:
            if row[event_type_index] == "session":
                row[-1] = row[-1].replace('"session":"legacy-session"', '"session":"sess/123"')
                self.assertIn('"session":"sess/123"', row[-1])
        tier = records[0].index("tier")
        legacy = [row[:tier] + row[tier + 1:] for row in expected]
        for row in legacy[1:]:
            row[0] = "1"
        if damage == "bad-own-row":
            legacy[2][timestamp_index] = "not-a-time"  # sess/123's own session row is the first bad row
        elif damage == "no-valid-prefix":
            legacy[1][timestamp_index] = "not-a-time"  # the metadata row is bad: no valid prefix at all
        write_records(engine.path, legacy)
        if damage == "torn-tail":
            engine.path.write_bytes(engine.path.read_bytes() + b'1,3,"torn')
        self.assertIn(damage, ("healthy", "torn-tail", "bad-own-row", "no-valid-prefix"))
        return root

    def torn_alice_ledger(self, root):
        alice = Engine(root, "alice")
        alice.set_enabled("sA", True)
        alice.path.write_bytes(alice.path.read_bytes() + b'1,3,"torn')
        return alice

    def test_off_names_bob_for_alices_legacy_id_on_healthy_and_damaged_ledgers(self):
        for case in ("healthy", "damaged"):
            with self.subTest(case=case):
                root = self.bob_legacy_ledger("second-user-" + case)
                bob_before = self.ledger(root, "bob").read_bytes()
                if case == "healthy":
                    done = self.cli(root, "alice", "sess/123", "off")
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn("session sess/123 is recorded under user bob here; "
                                  "rerun with --user bob (or --allow-second-user)", done.stderr)
                    self.assertNotIn("session must be 1 to 128 characters", done.stderr)
                    self.assertFalse(self.ledger(root, "alice").exists(), "no phantom ledger")
                    refused = self.cli(root, "alice", "sess/123", "--allow-second-user", "off")
                    self.assertEqual(refused.returncode, 1, refused.stdout)
                    self.assertIn("session must be 1 to 128 characters", refused.stderr)
                    self.assertFalse(self.ledger(root, "alice").exists(), "no phantom ledger")
                else:
                    alice = self.torn_alice_ledger(root)
                    before = alice.path.read_bytes()
                    names_before = sorted(os.listdir(root / "model-perf"))
                    done = self.cli(root, "alice", "sess/123", "off")
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn("session sess/123 is recorded under user bob here; "
                                  "rerun with --user bob (or --allow-second-user)", done.stderr)
                    self.assertNotIn("session must be 1 to 128 characters", done.stderr)
                    self.assertEqual(alice.path.read_bytes(), before, "nothing was written")
                    self.assertEqual(sorted(os.listdir(root / "model-perf")), names_before, "no backup was written")
                    with self.assertRaisesRegex(ValueError, "session must be 1 to 128 characters"):
                        Engine(root, "alice").set_enabled("sess/123", False, allow_second_user=True)
                    self.assertEqual(alice.path.read_bytes(), before, "nothing was written")
                self.assertEqual(self.ledger(root, "bob").read_bytes(), bob_before)
                # The holder himself can still turn the legacy id off.
                self.assertEqual(Engine(root, "bob").set_enabled("sess/123", False)["session_state"], "off")

    def test_legacy_id_matrix_status_off_and_second_user(self):
        """One pass over `sess/123`: bob's status/off and alice's off, healthy and in each damaged form.
        The holder scan is positional, not validating: even with no valid prefix it still reaches bob's
        session row, so alice's `off` names bob there too."""
        for damage in ("healthy", "torn-tail", "bad-own-row", "no-valid-prefix"):
            with self.subTest(damage=damage):
                root = self.bob_legacy_ledger("legacy-matrix-" + damage, damage)
                if damage == "healthy":
                    self.assertEqual(Engine(root, "bob").status("sess/123")["session_state"], "on")
                    with self.assertRaisesRegex(
                            ValueError, r"session sess/123 is recorded under user bob here; "
                                        r"rerun with --user bob \(or --allow-second-user\)"):
                        Engine(root, "alice").set_enabled("sess/123", False)
                    self.assertFalse(self.ledger(root, "alice").exists(), "no phantom ledger")
                else:
                    alice = self.torn_alice_ledger(root)
                    before = alice.path.read_bytes()
                    with self.assertRaisesRegex(
                            ValueError, r"session sess/123 is recorded under user bob here; "
                                        r"rerun with --user bob \(or --allow-second-user\)"):
                        Engine(root, "alice").set_enabled("sess/123", False)
                    self.assertEqual(alice.path.read_bytes(), before, "nothing was written")
                self.assertEqual(Engine(root, "bob").set_enabled("sess/123", False)["session_state"], "off")


class CsvDamageNamesTheLine(DamagedLedgerCase):
    """P2-02: a ledger the CSV reader cannot parse is reported with its file and line."""

    def test_status_names_file_and_line_of_an_unterminated_quoted_field(self):
        self.path.write_bytes(self.good[:-40])
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("model-perf/u1-model-perf.csv", done.stderr)
        self.assertIn("line 6", done.stderr)
        self.assertTrue(done.stderr.strip().endswith(self.doctor_command()), done.stderr)
        self.assertEqual(done.stderr.count("\n"), 1, "one line")


class CaseVariantUserTests(ControllerCase):
    """P2-06: on a case-insensitive volume `U1` opens the file `u1` wrote; off must not damage it."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        owner = Engine(self.root, "u1")
        owner.set_enabled("s1", True)
        owner.prepare("s1", "codex", "executor", "low", CODEX_MODELS, list(range(6)))
        self.path = owner.path
        records = read_records(self.path)
        records[2][-1] = records[2][-1].replace('"enabled":true', '"enabled":"yes"')  # damage s1's own row
        write_records(self.path, records)

    def case_folded(self, user):
        engine = Engine(self.root, user)
        engine.path = self.path  # what a case-insensitive volume resolves `U1-model-perf.csv` to
        return engine

    def test_off_adopts_the_spelling_the_ledger_already_holds(self):
        damaged = self.path.read_bytes()
        result = self.case_folded("U1").set_enabled("s1", False)
        self.assertFalse(result["ledger_damaged"])
        self.assertEqual(Path(result["ledger_backup"]).read_bytes(), damaged)
        self.assertEqual(Engine(self.root, "u1").status("s1")["session_state"], "off")
        last = read_records(self.path)[-1]
        self.assertEqual(last[4], "u1", "the appended row carries the owner's spelling")
        self.assertEqual(json.loads(last[-1])["enabled"], False)
        self.assertEqual({row[4] for row in read_records(self.path)[1:]}, {"u1"})

    def test_case_only_off_reports_neither_repaired_nor_damaged_twice(self):
        owner = Engine(self.root, "Alice")
        owner.set_enabled("s2", True)
        folded = Engine(self.root, "alice")
        folded.path = owner.path  # what a case-insensitive volume resolves `alice-model-perf.csv` to
        first = folded.set_enabled("s2", False)
        self.assertTrue(first["changed"])
        self.assertIs(first["ledger_repaired"], False)
        self.assertIs(first["ledger_damaged"], False)
        second = folded.set_enabled("s2", False)
        self.assertFalse(second["changed"])
        self.assertIs(second["ledger_repaired"], False)
        self.assertIs(second["ledger_damaged"], False)
        self.assertNotIn("other commands still fail", second["hint"])
        self.assertEqual(Engine(self.root, "Alice").status("s2")["session_state"], "off")

    def test_off_refuses_when_the_ledger_belongs_to_a_different_user(self):
        before = self.path.read_bytes()
        engine = Engine(self.root, "someone-else")
        engine.path = self.path
        with self.assertRaisesRegex(ValueError, r"recorded for user u1.*--user u1"):
            engine.set_enabled("s1", False)
        self.assertEqual(self.path.read_bytes(), before)


class ModelValuesAreValidated(ControllerCase):
    """P2-04: every value of `models` is a model id string, one line, never a traceback."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def test_a_non_string_id_for_an_unused_family_is_refused_before_anything_is_stored(self):
        before = self.engine.path.read_bytes()
        for bad in (None, 5, "", ["x"], {"a": 1}, True, "x" * 5000):
            with self.subTest(bad=repr(bad)[:20]):
                with self.assertRaisesRegex(ValueError, r"models\[sol\] must be a nonempty string"):
                    self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": bad},
                                        [0, 1, 2])
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_the_cli_reports_one_line_and_no_traceback_even_on_the_second_prepare(self):
        request = dict(platform="codex", role="executor", tier="low", models={"terra": "terra-v1", "sol": None},
                       available_steps=[0, 1, 2])
        self.ok(self.root, "u1", "s1", "on")
        for _ in range(2):
            done = self.cli(self.root, "u1", "s1", "prepare", request=request)
            self.assertEqual(done.returncode, 1)
            self.assertTrue(done.stderr.startswith("error: "), done.stderr)
            self.assertEqual(done.stderr.count("\n"), 1)
            self.assertNotIn("Traceback", done.stderr)

    def test_a_valid_extra_family_is_still_stored(self):
        run = self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])
        self.assertEqual(run["models"], {"terra": "terra-v1", "sol": "sol-v1"})


class ForeignAbsoluteRoots(ControllerCase):
    """P2-05: a recorded Windows root on POSIX (and the reverse) is syntactically fine, not damage."""

    ABSOLUTE = ("/a/b", "/", "C:\\work\\proj", "c:\\", "\\\\server\\share\\proj")
    NOT_ABSOLUTE = ("", "a/b", "a\\b", "C:proj", "/a/../b", "/a/", "C:\\a\\..\\b", "C:\\a\\", "\\\\server",
                    "C:\\a\\\\b", "C:/", "C:/a", 5, None)

    def test_absolute_normalized_is_judged_syntactically_for_both_systems(self):
        for text in self.ABSOLUTE:
            with self.subTest(text=text):
                self.assertTrue(performance._absolute_root(text), text)
        for text in self.NOT_ABSOLUTE:
            with self.subTest(text=text):
                self.assertFalse(performance._absolute_root(text), text)

    def make_windows_bound(self):
        root = self.base / "my proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        windows = "C:\\work\\proj"
        text = engine.path.read_text(encoding="utf-8").replace(json.dumps(str(root))[1:-1], json.dumps(windows)[1:-1])
        engine.path.write_bytes(text.encode("utf-8"))
        return root, engine, windows

    def test_in_process_engine_uses_sandbox_home(self):
        self.assertEqual(Path.home(), self.home)
        self.make_windows_bound()

    def test_foreign_root_fixture_replaces_json_escaped_source(self):
        self.base = self.base / "é"
        self.base.mkdir()
        root, engine, windows = self.make_windows_bound()
        with engine.path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        recorded = json.loads(rows[0]["data"])["root"]
        self.assertEqual(recorded, windows)
        self.assertNotEqual(recorded, str(root))

    def test_a_windows_rooted_ledger_is_a_binding_mismatch_with_a_relocate_remedy_not_damage(self):
        _, engine, windows = self.make_windows_bound()
        with self.assertRaises(ValueError) as caught:
            engine.status("s1")
        message = str(caught.exception)
        self.assertIn("ledger project binding mismatch", message)
        self.assertIn(windows, message)
        self.assertNotIsInstance(caught.exception, performance.LedgerError)

    def test_relocate_accepts_the_windows_root_and_the_ledger_loads_afterwards(self):
        _, engine, windows = self.make_windows_bound()
        self.assertEqual(engine.relocate(windows)["from_root"], windows)
        self.assertEqual(engine.status("s1")["session_state"], "on")

    def test_a_windows_rooted_ledger_is_trusted_through_git_binding(self):
        repo = self.repo("my repo")
        engine = Engine(repo, "u1")
        engine.set_enabled("s1", True)
        windows = "C:\\work\\proj"
        text = engine.path.read_text(encoding="utf-8").replace(json.dumps(str(repo))[1:-1], json.dumps(windows)[1:-1])
        engine.path.write_bytes(text.encode("utf-8"))
        git(repo, "add", "model-perf")
        git(repo, "commit", "-q", "-m", "ledger")
        self.assertEqual(engine.status("s1")["session_state"], "on")
        self.assertTrue(engine.doctor()["healthy"])
        with engine.path.open("ab") as stream:
            stream.write(b'3,"unterminated\r\n')
        off = engine.set_enabled("s1", False)
        self.assertTrue(off["ledger_repaired"])
        self.assertEqual(engine.status("s1")["session_state"], "off")


class DeepNestingIsDamageNotATraceback(DamagedLedgerCase):
    """P2-08: RecursionError from a deeply nested row or request is a reported error."""

    def deep_row(self):
        records = read_records(self.path)
        records[2][-1] = nested_json(200000)
        write_records(self.path, records)

    def test_status_doctor_and_off_report_a_deeply_nested_row_without_a_traceback(self):
        self.deep_row()
        status = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(status.returncode, 1)
        self.assertTrue(status.stderr.startswith("error: "), status.stderr)
        self.assertNotIn("Traceback", status.stderr)
        self.assertIn("sequence 2", status.stderr)
        doctor = self.cli(self.root, "u1", "sA", "doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        self.assertEqual(json.loads(doctor.stdout)["first_bad"]["sequence"], 2)
        off = self.cli(self.root, "u1", "sB", "off")
        self.assertEqual(off.returncode, 0, off.stderr)
        self.assertEqual(json.loads(off.stdout)["session_state"], "off")

    def test_import_history_of_a_deeply_nested_row_is_one_error(self):
        engine = Engine(self.root, "u1")
        with self.assertRaisesRegex(ValueError, "nested too deeply"):
            engine.import_history([{"value": nested_list(200000)}])

    def test_main_reports_any_recursion_error_as_one_error_line(self):
        with patch.object(Engine, "status", side_effect=RecursionError("maximum recursion depth exceeded")), \
                patch("sys.stderr", new_callable=__import__("io").StringIO) as stderr:
            code = performance.main(["--root", str(self.root), "--user", "u1", "--session", "sA", "status"])
        self.assertEqual(code, 1)
        self.assertTrue(stderr.getvalue().startswith("error: "))
        self.assertEqual(stderr.getvalue().count("\n"), 1)


class AbandonNamesTheRightUser(ControllerCase):
    """P2-11: a run another user prepared is abandoned with that user's id, which the error names."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        alice = Engine(self.root, "alice")
        alice.set_enabled("s1", True)
        self.run = alice.prepare("s1", "codex", "executor", "low", CODEX_MODELS, list(range(6)))
        bob = Engine(self.root, "bob")
        bob.set_enabled("s2", True)

    def test_the_error_names_the_user_whose_ledger_holds_the_run(self):
        before = (self.root / "model-perf" / "bob-model-perf.csv").read_bytes()
        with self.assertRaisesRegex(ValueError, r"prepared by another user, alice\. Abandon it with --user alice"):
            Engine(self.root, "bob").abandon(self.run["run_id"])
        self.assertEqual((self.root / "model-perf" / "bob-model-perf.csv").read_bytes(), before)

    def test_the_cli_names_it_too_and_that_command_works(self):
        done = self.cli(self.root, "bob", "s2", "abandon", self.run["run_id"])
        self.assertEqual(done.returncode, 1)
        self.assertIn("--user alice", done.stderr)
        closed = self.ok(self.root, "alice", "s1", "abandon", self.run["run_id"])
        self.assertTrue(closed["abandoned"])

    def test_an_unknown_run_still_says_it_is_not_in_this_ledger(self):
        with self.assertRaisesRegex(ValueError, "is not in this ledger"):
            Engine(self.root, "bob").abandon("0" * 32)

    def test_abandon_says_the_owner_check_could_not_finish_on_an_incomplete_scan(self):
        # A decoy ledger sorting before alice's: with the file cap at 1 the scan never reaches
        # alice's ledger, so no owner is seen but the scan is incomplete -- the refusal must say
        # the owner check could not finish, not that the run belongs to another project.
        (self.root / "model-perf" / "aaa-model-perf.csv").write_text("decoy\n", encoding="utf-8")
        with patch.object(performance, "_HOLDER_FILES", 1):
            with self.assertRaises(ValueError) as caught:
                Engine(self.root, "bob").abandon(self.run["run_id"])
        message = str(caught.exception)
        self.assertRegex(message, r"is not in this ledger.*could not finish")
        self.assertNotIn("another project", message)


def assert_relocate_names_the_bound(test, words, text, old):
    """The printed relocate command (`words`, parsed from `text`) carries the bound root `old`.

    POSIX prints it inline (`relocate --json '{"from_root": ...}'`); Windows prints the request-file form
    (`relocate <request.json>`) and the raw bound stays in the text around the command."""
    test.assertIn("relocate", words, "no relocate word in %r" % (words,))
    if _hostcase.child_is_windows():
        test.assertEqual(words[words.index("relocate"):], ["relocate", "<request.json>"])
        test.assertNotIn("--json", words)
        test.assertIn(str(old), text)
        return
    test.assertEqual(words[words.index("relocate") + 1], "--json")
    test.assertIn("--json", words)
    test.assertEqual(json.loads(words[words.index("--json") + 1]), {"from_root": str(old)})


class BindingMismatchRemedyRuns(ControllerCase):
    """P2-12: the printed relocate command is complete, quoted and runnable."""

    def test_the_remedy_command_moves_the_binding_when_run_as_printed(self):
        old = self.base / "old proj"
        old.mkdir()
        Engine(old, "u1").set_enabled("s1", True)
        new = self.base / "new proj"
        shutil.copytree(old, new)
        with self.assertRaises(ValueError) as caught:
            Engine(new, "u1").status("s1")
        message = str(caught.exception)
        self.assertIn("binding mismatch", message)
        command = message.split("run: ", 1)[1]
        # In-process at the default dialect: the command is in this host's (the child's) form.
        tokens = _hostcase.child_split(command)
        self.assertEqual(tokens[:3], ["python3", "-I", "-B"])
        self.assertIn("--root", tokens)
        self.assertEqual(tokens[tokens.index("--root") + 1], str(new))
        self.assertIn("--user", tokens)
        self.assertEqual(tokens[tokens.index("--user") + 1], "u1")
        assert_relocate_names_the_bound(self, tokens, message, old)
        if _hostcase.child_is_windows():
            # The request-file form: the user writes {"from_root": <bound>} into the named file first.
            request = self.base / "relocate.json"
            request.write_text(json.dumps({"from_root": str(old)}), encoding="utf-8")
            self.assertEqual(tokens[-1], "<request.json>")
            tokens[-1] = str(request)
        else:
            self.assertNotIn("<", command, "no placeholder is left in the command")
        done = subprocess.run([sys.executable, *tokens[1:]], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["to_root"], str(new))
        self.assertEqual(Engine(new, "u1").status("s1")["session_state"], "on")


class ReconcileIsIncremental(ControllerCase):
    """P2-13: replaying a suffix row validates that row, not the whole ledger again."""

    def test_replaying_300_rows_onto_a_5000_row_base_stays_linear(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")

        def session_rows(rows, prefix, count):
            for index in range(count):
                engine._append(rows, "session", dict(session="%s-%d" % (prefix, index), enabled=True,
                                                    generation=prefix + str(index), source="explicit"))

        common = []
        engine._initialize(common)
        session_rows(common, "common", 2999)
        base = [dict(row) for row in common]
        session_rows(base, "base", 2000)
        ours = [dict(row) for row in common]
        session_rows(ours, "ours", 300)
        for rows in (base, ours):
            engine._state(rows)
        calls = []
        real = performance._string
        with patch.object(performance, "_string", side_effect=lambda *a: (calls.append(1), real(*a))[1]):
            merged, report = engine._replay_onto(base, ours, "ours-0")
        self.assertEqual(len(merged), 5000 + 300)
        self.assertEqual(report["common_prefix"], 3000)
        self.assertLess(len(calls), 60000, "%d row validations for 5300 rows" % len(calls))
        engine._state(merged)


class WindowsStatusCreatesNothing(unittest.TestCase):
    """P2-14: a read-only status on Windows must not create the per-project lock file."""

    def setUp(self):
        import test_windows_locking as base
        self.base_module = base
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "project"
        self.home = self.base / "profile"
        self.root.mkdir()
        self.home.mkdir()
        environment = patch.dict(os.environ, dict(HOME=str(self.home), USERPROFILE=str(self.home)))
        environment.start()
        self.addCleanup(environment.stop)

    def windows(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        stack = __import__("contextlib").ExitStack()
        stack.enter_context(patch.object(performance, "fcntl", None))
        stack.enter_context(patch.object(performance, "msvcrt", self.base_module.FlockAdapter(), create=True))
        stack.enter_context(patch.object(performance, "time", SimpleNamespace(sleep=Mock()), create=True))
        self.addCleanup(stack.close)

    def test_status_before_any_write_leaves_the_profile_untouched(self):
        self.windows()
        engine = Engine(self.root, "u1")
        self.assertEqual(engine.status("s1")["session_state"], "unset")
        self.assertEqual(list(self.home.rglob("*")), [], "status created %s" % list(self.home.rglob("*")))

    def test_a_write_still_creates_and_uses_the_lock_file(self):
        self.windows()
        Engine(self.root, "u1").set_enabled("s1", True)
        self.assertEqual(len(list((self.home / ".optimax" / "locks").glob("*.lock"))), 1)
        self.assertEqual(Engine(self.root, "u1").status("s1")["session_state"], "on")


class InstructionAuditCannotRun(ControllerCase):
    """P3-09: an unknown home directory is a coverage gap of `on`, never a traceback."""

    def test_on_reports_a_gap_when_the_instruction_audit_cannot_find_a_home_directory(self):
        root = self.base / "proj"
        root.mkdir()
        with patch("performance.audit_instructions", side_effect=RuntimeError("Could not determine home directory.")):
            result = Engine(root, "u1").set_enabled("s1", True, platform="claude")
        audit = result["instruction_audit"]
        self.assertFalse(audit["coverage"]["complete"])
        self.assertTrue(any("home directory" in gap for gap in audit["coverage"]["gaps"]), audit)
        self.assertEqual(result["session_state"], "on")

    def test_main_reports_a_runtime_error_as_one_error_line(self):
        root = self.base / "proj"
        root.mkdir()
        with patch.object(Engine, "status", side_effect=RuntimeError("Could not determine home directory.")), \
                patch("sys.stderr", new_callable=__import__("io").StringIO) as stderr:
            code = performance.main(["--root", str(root), "--user", "u1", "--session", "s1", "status"])
        self.assertEqual(code, 1)
        self.assertEqual(stderr.getvalue(), "error: Could not determine home directory.\n")


class TimestampsParseTheSameEverywhere(ControllerCase):
    """P3-15: stored timestamps are read by one strict grammar, not by the running Python's fromisoformat."""

    def _ledger_replays_transitions_using_historical_timestamp_precision(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        for index, score in enumerate([2, 5, 5, 5, 5, 5]):
            run = engine.prepare("s1", "codex", "executor", "low", CODEX_MODELS, [1])
            timestamp = "2026-11-01T00:00:00.000000%sZ" % ("2" if index == 0 else "1")
            with patch.object(performance, "_now", return_value=timestamp):
                engine.assess(run["run_id"], score, run["model_id"], run["effort"], "e%d" % index, True)
        track = engine.status("s1")["tracks"][0]
        self.assertEqual(track["average"], 5)
        moved = engine.prepare("s1", "codex", "executor", "low", CODEX_MODELS, [0, 1])
        self.assertEqual((moved["reason"], moved["step"]), ("perfect_performance", 0))
        before = engine.path.read_bytes()
        self.assertEqual(Engine(root, "u1").status("s1")["tracks"][0]["step"], 0)
        self.assertEqual(engine.path.read_bytes(), before)

    ACCEPTED = {
        "2026-12-04T10:00:00+00:00": "2026-12-04T10:00:00+00:00",
        "2026-12-04T10:00:00Z": "2026-12-04T10:00:00+00:00",
        "2026-12-04T10:00:00.5Z": "2026-12-04T10:00:00.500000+00:00",
        "2026-12-04T10:00:00.123456789+0100": "2026-12-04T10:00:00.123456+01:00",
        "2026-12-04 10:00:00-05": "2026-12-04T10:00:00-05:00",
        "2026-12-04T10:00:00.250000+00:00": "2026-12-04T10:00:00.250000+00:00",
    }
    REJECTED = ("2026-12-04T10:00:00", "20261204T100000+0000", "2026-W49-4T10:00:00+00:00", "2026-12-04",
                "2026-12-04T24:00:00+00:00", "2026-12-04X10:00:00+00:00", "2026-13-04T10:00:00+00:00",
                "2026-12-04T10:00:00+24:00", "", "2026-12-04T10:00:00z", "2026-12-04T10:00:00+00:00\n")

    def test_the_grammar_is_the_same_on_every_python(self):
        for text, expected in self.ACCEPTED.items():
            with self.subTest(text=text):
                self.assertEqual(performance._parse_timestamp(text).isoformat(), expected)
        for text in self.REJECTED:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    performance._parse_timestamp(text)
        with self.subTest(precision="historical ledger transitions"):
            self._ledger_replays_transitions_using_historical_timestamp_precision()

    def test_a_ledger_row_in_a_form_only_new_pythons_read_is_corrupt_on_all_of_them(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        records = read_records(engine.path)
        records[1][2] = "20261204T100000+0000"
        write_records(engine.path, records)
        with self.assertRaisesRegex(ValueError, "corrupt ledger timestamp"):
            engine.status("s1")

    def test_a_z_suffixed_ledger_loads(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("s1", True)
        records = read_records(engine.path)
        for record in records[1:]:
            record[2] = record[2].replace("+00:00", "Z")
        write_records(engine.path, records)
        self.assertEqual(engine.status("s1")["session_state"], "on")

    def test_other_interpreters_agree(self):
        probe = ("import json,sys; sys.path.insert(0, %r); import performance; out = {}\n"
                 "for text in json.loads(sys.argv[1]):\n"
                 "    try: out[text] = performance._parse_timestamp(text).isoformat()\n"
                 "    except ValueError: out[text] = None\n"
                 "print(json.dumps(out, sort_keys=True))" % str(Path(performance.__file__).parent))
        samples = json.dumps(list(self.ACCEPTED) + list(self.REJECTED))
        results = {}
        for name in ("python3.9", "python3.11", "python3.12", sys.executable):
            path = shutil.which(name) or (name if os.path.isabs(name) else None)
            if path is None:
                continue
            done = subprocess.run([path, "-I", "-B", "-c", probe, samples], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, "%s: %s" % (name, done.stderr))
            results[name] = done.stdout
        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(len(set(results.values())), 1, results)


class CodexTrustIsScopedToThisInstall(ControllerCase):
    """RL-TRUST-MASK: an Optimax hook entry of another marketplace does not vouch for this install."""

    def setUp(self):
        super().setUp()
        self.codex_home = self.base / "codex-home"
        self.codex_home.mkdir()
        self.config = self.codex_home / "config.toml"
        self.env = {"CODEX_HOME": str(self.codex_home)}

    def entry(self, marketplace):
        return '[hooks.state."optimax@%s:hooks/hooks.json:pre_tool_use:0:0"]\ntrusted_hash = "sha256:1"\n' % marketplace

    def trust(self, script):
        return performance.codex_guard_trust(self.env, script=script)

    def cache_script(self, marketplace):
        return self.base / "home" / ".codex" / "plugins" / "cache" / marketplace / "optimax" / "0.7.6" \
            / "skills" / "optimax" / "scripts" / "performance.py"

    def test_marketplace_is_read_from_the_plugin_cache_path(self):
        self.assertEqual(performance._plugin_marketplace(self.cache_script("alo-labs-codex")), "alo-labs-codex")
        self.assertEqual(performance._plugin_marketplace(self.cache_script("other.market_1")), "other.market_1")
        self.assertIsNone(performance._plugin_marketplace(self.base / "elsewhere" / "scripts" / "performance.py"))

    def test_an_entry_of_another_marketplace_is_untrusted_for_a_known_install(self):
        self.config.write_text(self.entry("optimax-local"), encoding="utf-8")
        result = self.trust(self.cache_script("alo-labs-codex"))
        self.assertEqual(result["guard_trust"], "untrusted")
        self.assertIn("alo-labs-codex", result["guard_trust_instruction"])
        self.assertIn("optimax-local", result["guard_trust_instruction"])
        self.assertIn("ox_guard_selftest", result["guard_trust_instruction"])

    def test_an_entry_of_this_marketplace_stays_unverified(self):
        self.config.write_text(self.entry("optimax-local") + self.entry("alo-labs-codex"), encoding="utf-8")
        self.assertEqual(self.trust(self.cache_script("alo-labs-codex"))["guard_trust"], "unverified")

    def test_missing_session_start_describes_context_not_activation(self):
        self.config.write_text(self.entry("alo-labs-codex"), encoding="utf-8")
        text = self.trust(self.cache_script("alo-labs-codex"))["guard_trust_instruction"]
        self.assertIn("supplies activation context and reminders", text)
        self.assertIn("cannot enable a session", text)
        self.assertNotIn("hook activates Optimax", text)

    def test_all_four_hooks_are_checked_and_missing_ones_are_named(self):
        script = self.cache_script("alo-labs-codex")
        self.config.write_text(self.entry("alo-labs-codex"), encoding="utf-8")  # pre_tool_use only
        result = self.trust(script)
        self.assertEqual(result["guard_trust"], "unverified")
        self.assertEqual(result["hooks_trust"], {"session_start": "untrusted", "pre_tool_use": "unverified",
                                                 "stop": "untrusted", "user_prompt_submit": "untrusted"})
        self.assertIn("session_start, stop and user_prompt_submit hooks", result["guard_trust_instruction"])
        full = "".join('[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:%s:0:0"]\ntrusted_hash = "sha256:1"\n'
                       % event for event in ("session_start", "pre_tool_use", "stop", "user_prompt_submit"))
        self.config.write_text(full, encoding="utf-8")
        result = self.trust(script)
        self.assertEqual(set(result["hooks_trust"].values()), {"unverified"})
        self.assertNotIn("no entry for", result["guard_trust_instruction"])
        self.config.write_text(full.replace("alo-labs-codex", "optimax-local"), encoding="utf-8")
        self.assertEqual(self.trust(script)["hooks_trust"]["stop"], "untrusted")

    def test_the_fourth_hook_user_prompt_submit_is_checked_and_named_when_missing(self):
        script = self.cache_script("alo-labs-codex")
        key = '[hooks.state."optimax@alo-labs-codex:hooks/hooks.json:%s:0:0"]\ntrusted_hash = "sha256:1"\n'
        self.config.write_text("".join(key % event for event in ("session_start", "pre_tool_use", "stop")),
                               encoding="utf-8")  # only the old three hooks are trusted
        result = self.trust(script)
        self.assertEqual(result["hooks_trust"]["user_prompt_submit"], "untrusted")
        self.assertEqual(result["hooks_trust"]["stop"], "unverified")
        self.assertIn("no entry for the user_prompt_submit hook", result["guard_trust_instruction"])
        self.config.write_text("".join(key % event for event in
                                       ("session_start", "pre_tool_use", "stop", "user_prompt_submit")),
                               encoding="utf-8")
        result = self.trust(script)
        self.assertEqual(set(result["hooks_trust"]), {"session_start", "pre_tool_use", "stop", "user_prompt_submit"})
        self.assertEqual(set(result["hooks_trust"].values()), {"unverified"})
        self.assertNotIn("no entry for", result["guard_trust_instruction"])

    def test_when_the_install_cannot_be_told_an_entry_is_unverified_and_the_text_says_so(self):
        self.config.write_text(self.entry("optimax-local"), encoding="utf-8")
        result = self.trust(self.base / "elsewhere" / "performance.py")
        self.assertEqual(result["guard_trust"], "unverified")
        self.assertIn("cannot tell which Optimax install", result["guard_trust_instruction"])
        self.assertIn("optimax-local", result["guard_trust_instruction"])


@unittest.skipUnless(shutil.which("git"), "requires git")
class LinkedWorktreeWithCommittedLedger(ControllerCase):
    """P2-03: a worktree that carries the committed ledger is not a stray one, and sync there explains itself."""

    TEAM = '{"schema": 1, "sync": "on"}\n'

    def setUp(self):
        super().setUp()
        self.repo_path = self.repo()
        (self.repo_path / ".optimax").mkdir()
        (self.repo_path / ".optimax" / "team.json").write_text(self.TEAM, encoding="utf-8")
        git(self.repo_path, "add", ".optimax/team.json")
        git(self.repo_path, "commit", "-q", "-m", "team")
        git(self.repo_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.ok(self.repo_path, "u1", "s1", "on")
        self.prepared = self.ok(self.repo_path, "u1", "s1", "prepare", request=self.prepare_request())
        git(self.repo_path, "add", "model-perf")
        git(self.repo_path, "commit", "-q", "-m", "ledger")
        self.worktree = self.base / "wt"
        git(self.repo_path, "worktree", "add", "-q", "-b", "side", str(self.worktree))

    def test_status_at_the_worktree_reports_no_stray_ledger_for_the_committed_copy(self):
        self.assertTrue((self.worktree / "model-perf" / "u1-model-perf.csv").is_file())
        result = self.ok(self.worktree, "u1", "s1", "status")
        self.assertEqual(result["root"], str(self.repo_path))
        self.assertEqual(result["root_normalized_from"], str(self.worktree))
        self.assertNotIn("stray_ledger", result)

    def test_a_worktree_ledger_with_rows_the_primary_lacks_is_still_stray(self):
        extra = Engine(self.worktree, "u1")
        extra.set_enabled("s9", True)
        result = self.ok(self.worktree, "u1", "s1", "status")
        self.assertEqual(result["stray_ledger"]["path"], str(self.worktree / "model-perf" / "u1-model-perf.csv"))

    def test_sync_at_the_worktree_says_the_session_ledger_lives_in_the_primary_checkout(self):
        self.ok(self.repo_path, "u1", "s2", "on")  # recorded in the primary's ledger only
        result = json.loads(self.cli(self.worktree, "u1", "s2", "sync").stdout)
        self.assertIn("session_not_on", result["reasons"])
        note = result["linked_worktree_note"]
        self.assertIn("linked worktree", note)
        self.assertIn(str(self.repo_path), note)
        self.assertIn("primary checkout", note)

    def test_sync_at_the_primary_has_no_such_note(self):
        result = json.loads(self.cli(self.repo_path, "u1", "s2", "sync").stdout)
        self.assertNotIn("linked_worktree_note", result)


@unittest.skipUnless(shutil.which("git"), "requires git")
class PrintedPathQuotingTests(ControllerCase):
    """A5: every path word printed after a path-taking flag is shell-quoted as one word.

    Sweep over the product scripts (AST, not text): a string holding a path flag
    (or the script slot after ``python3 -I -B``) followed by a placeholder must be
    filled through a recognised quoter. Anything unresolvable fails closed.
    """

    _PATH_FLAGS = ("python3 -I -B", "--root set to", "--projects-dir", "--sessions-dir",
                   "--session-file", "--gateway-log", "--root", "--home", "--project", "-C")
    _FLAG_RE = re.compile(r"(?:^|[^A-Za-z0-9_-])(?:"
                          + "|".join(re.escape(flag) for flag in _PATH_FLAGS)
                          + r")(?:[ \t]+|[ \t]*=[ \t]*)$")
    _QUOTER_WORDS = ("_shell_word", "_shell_path", "_quote")

    # -- placeholder indexing -------------------------------------------------
    @staticmethod
    def _percent_fields(text):
        fields = []
        i = 0
        position = 0
        while i < len(text):
            if text[i] != "%":
                i += 1
                continue
            if i + 1 < len(text) and text[i + 1] == "%":
                i += 2
                continue
            j = i + 1
            key = None
            if j < len(text) and text[j] == "(":
                end = text.find(")", j + 1)
                if end < 0:
                    break
                key = text[j + 1:end]
                j = end + 1
            while j < len(text) and text[j] in "#0- +":
                j += 1
            if j < len(text) and text[j] == "*":
                j += 1
            else:
                while j < len(text) and text[j].isdigit():
                    j += 1
            if j < len(text) and text[j] == ".":
                j += 1
                if j < len(text) and text[j] == "*":
                    j += 1
                else:
                    while j < len(text) and text[j].isdigit():
                        j += 1
            while j < len(text) and text[j] in "hlL":
                j += 1
            if j >= len(text):
                break
            conversion = text[j]
            j += 1
            if conversion in "diouxXeEfFgGcrsa":
                if key is None:
                    index = position
                    position += 1
                else:
                    index = None
                fields.append((i, j, key, index))
            i = j
        return fields

    @staticmethod
    def _format_fields(text):
        try:
            return list(string.Formatter().parse(text))
        except ValueError:
            return []

    @classmethod
    def _has_path_slot(cls, text):
        for start, _end, _key, _index in cls._percent_fields(text):
            if cls._FLAG_RE.search(text[:start]):
                return True
        for literal, field, _spec, _conv in cls._format_fields(text):
            if field is not None and literal and cls._FLAG_RE.search(literal):
                return True
        return False

    @classmethod
    def _has_any_field(cls, text):
        if cls._percent_fields(text):
            return True
        return any(field is not None for _lit, field, _s, _c in cls._format_fields(text))

    # -- scanner ---------------------------------------------------------------
    class _Scanner:
        def __init__(self, sources):
            self.sources = sources
            self.trees = {}
            self.parents = {}
            self.module_consts = {}
            self.module_defs = {}
            self.violations = []
            self.seen = 0
            self.covered = set()
            for fname, source in sources.items():
                tree = ast.parse(source, filename=fname)
                self.trees[fname] = tree
                for node in ast.walk(tree):
                    for child in ast.iter_child_nodes(node):
                        self.parents[id(child)] = node
                defs = {}
                for stmt in tree.body:
                    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        defs[stmt.name] = stmt
                    elif (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                            and isinstance(stmt.targets[0], ast.Name)
                            and isinstance(stmt.value, ast.Constant)
                            and isinstance(stmt.value.value, str)):
                        self.module_consts[(fname, stmt.targets[0].id)] = stmt.value.value
                    elif (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
                            and isinstance(stmt.value, ast.Constant)
                            and isinstance(stmt.value.value, str)):
                        self.module_consts[(fname, stmt.target.id)] = stmt.value.value
                self.module_defs[fname] = defs

        def _parent(self, node):
            return self.parents.get(id(node))

        def _scopes(self, node):
            out = []
            current = self._parent(node)
            while current is not None:
                if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append(current)
                elif isinstance(current, ast.Module):
                    out.append(current)
                    break
                current = self._parent(current)
            return out

        @staticmethod
        def _pos(node):
            return (getattr(node, "lineno", 0), getattr(node, "col_offset", 0))

        def _assignments(self, scope, name):
            results = []
            stack = list(ast.iter_child_nodes(scope))
            while stack:
                node = stack.pop()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    continue
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == name:
                            results.append((node, node.value))
                        else:
                            for sub in ast.walk(target):
                                if (isinstance(sub, ast.Name) and sub.id == name
                                        and isinstance(sub.ctx, ast.Store)):
                                    results.append((node, None))
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
                    results.append((node, node.value))
                elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
                    results.append((node, None))
                elif isinstance(node, (ast.For, ast.AsyncFor)):
                    for sub in ast.walk(node.target):
                        if isinstance(sub, ast.Name) and sub.id == name:
                            results.append((node, None))
                elif isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        if item.optional_vars is not None:
                            for sub in ast.walk(item.optional_vars):
                                if isinstance(sub, ast.Name) and sub.id == name:
                                    results.append((node, None))
                elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name) and node.target.id == name:
                    results.append((node, node.value))
                stack.extend(ast.iter_child_nodes(node))
            return results

        @staticmethod
        def _param_names(func):
            args = func.args
            names = {arg.arg for arg in list(getattr(args, "posonlyargs", [])) + list(args.args) + list(args.kwonlyargs)}
            if args.vararg:
                names.add(args.vararg.arg)
            if args.kwarg:
                names.add(args.kwarg.arg)
            return names

        def _resolve_name(self, name, use_node):
            use_pos = self._pos(use_node)
            for scope in self._scopes(use_node):
                found = [(node, value) for node, value in self._assignments(scope, name)
                         if self._pos(node) <= use_pos]
                if found:
                    found.sort(key=lambda item: self._pos(item[0]))
                    return found[-1][1]
                if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) and name in self._param_names(scope):
                    return None
                if isinstance(scope, ast.Module):
                    break
            return None

        def _defs_in_scope(self, scope):
            out = {}
            stack = list(ast.iter_child_nodes(scope))
            while stack:
                node = stack.pop()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.setdefault(node.name, node)
                    continue
                if isinstance(node, (ast.ClassDef, ast.Lambda)):
                    continue
                stack.extend(ast.iter_child_nodes(node))
            return out

        def _find_def(self, name, use_node, fname):
            for scope in self._scopes(use_node):
                defs = self._defs_in_scope(scope)
                if name in defs:
                    return defs[name], fname
                if isinstance(scope, ast.Module) and name in self.module_defs.get(fname, {}):
                    return self.module_defs[fname][name], fname
            return None, fname

        def _is_direct_quoter(self, node):
            if not isinstance(node, ast.Call):
                return False
            func = node.func
            if isinstance(func, ast.Attribute):
                if func.attr in PrintedPathQuotingTests._QUOTER_WORDS:
                    return True
                if func.attr == "quote":
                    owner = func.value
                    if isinstance(owner, ast.Name) and owner.id == "shlex":
                        return True
                    if isinstance(owner, ast.Attribute) and owner.attr == "shlex":
                        return True
                return False
            if isinstance(func, ast.Name):
                return func.id in PrintedPathQuotingTests._QUOTER_WORDS
            return False

        def _wrapper_is_quoter(self, funcdef, fname, depth):
            stack = list(funcdef.body)
            while stack:
                node = stack.pop()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    continue
                if isinstance(node, ast.Return) and node.value is not None:
                    if self._is_direct_quoter(node.value):
                        return True
                    if depth < 3 and self._is_quoted(node.value, node, fname, depth + 1):
                        return True
                stack.extend(ast.iter_child_nodes(node))
            return False

        def _is_quoted(self, node, use_node, fname, depth=0):
            if depth > 6 or node is None:
                return False
            if self._is_direct_quoter(node):
                return True
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    bound = self._resolve_name(func.id, node)
                    if isinstance(bound, (ast.Name, ast.Attribute)):
                        last = bound.id if isinstance(bound, ast.Name) else bound.attr
                        if last in PrintedPathQuotingTests._QUOTER_WORDS:
                            return True
                        if isinstance(bound, ast.Attribute) and bound.attr == "quote":
                            owner = bound.value
                            if isinstance(owner, ast.Name) and owner.id == "shlex":
                                return True
                    funcdef, def_file = self._find_def(func.id, node, fname)
                    if funcdef is not None:
                        return self._wrapper_is_quoter(funcdef, def_file, depth)
                    return False
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    stem = func.value.id
                    for mod_file, defs in self.module_defs.items():
                        if Path(mod_file).stem == stem and func.attr in defs:
                            return self._wrapper_is_quoter(defs[func.attr], mod_file, depth)
                    return False
                return False
            if isinstance(node, ast.Name):
                bound = self._resolve_name(node.id, use_node)
                if bound is None or bound is node:
                    return False
                return self._is_quoted(bound, bound, fname, depth + 1)
            if isinstance(node, ast.IfExp):
                return (self._is_quoted(node.body, use_node, fname, depth + 1)
                        and self._is_quoted(node.orelse, use_node, fname, depth + 1))
            return False

        def _resolve_template(self, expr, fname, use_node):
            if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
                return [(expr.value, expr)]
            if isinstance(expr, ast.IfExp):
                return (self._resolve_template(expr.body, fname, use_node)
                        + self._resolve_template(expr.orelse, fname, use_node))
            if isinstance(expr, ast.Name):
                bound = self._resolve_name(expr.id, use_node)
                if isinstance(bound, ast.Constant) and isinstance(bound.value, str):
                    return [(bound.value, bound)]
                if isinstance(bound, (ast.Name, ast.Attribute)):
                    return self._resolve_template(bound, fname, use_node)
                if (fname, expr.id) in self.module_consts:
                    return [(self.module_consts[(fname, expr.id)], None)]
                return []
            if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
                stem = expr.value.id
                for (mod_file, const_name), text in self.module_consts.items():
                    if Path(mod_file).stem == stem and const_name == expr.attr:
                        return [(text, None)]
                return []
            return []

        def _check_slot(self, arg, use_node, fname, keyline):
            self.seen += 1
            if not self._is_quoted(arg, use_node, fname, 0):
                self.violations.append("%s:%s" % (Path(fname).name, keyline))

        def _flatten_add(self, node):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                return self._flatten_add(node.left) + self._flatten_add(node.right)
            return [node]

        def _check_joined(self, node, fname, prefix):
            acc = prefix
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    acc += part.value
                elif isinstance(part, ast.FormattedValue):
                    if PrintedPathQuotingTests._FLAG_RE.search(acc):
                        self._check_slot(part.value, part, fname, getattr(part, "lineno", node.lineno))
                    acc = ""
                    if isinstance(part.format_spec, ast.JoinedStr):
                        self._check_joined(part.format_spec, fname, "")
                else:
                    acc = ""
            return acc

        def _check_add(self, node, fname):
            parent = self._parent(node)
            if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Add):
                return
            acc = ""
            for segment in self._flatten_add(node):
                if isinstance(segment, ast.Constant) and isinstance(segment.value, str):
                    acc += segment.value
                elif isinstance(segment, ast.JoinedStr):
                    acc = self._check_joined(segment, fname, acc)
                elif isinstance(segment, (ast.Name, ast.Attribute)):
                    templates = self._resolve_template(segment, fname, segment)
                    if (len(templates) == 1 and not PrintedPathQuotingTests._has_any_field(templates[0][0])):
                        acc += templates[0][0]
                        continue
                    if PrintedPathQuotingTests._FLAG_RE.search(acc):
                        self._check_slot(segment, segment, fname, getattr(segment, "lineno", node.lineno))
                    acc = ""
                else:
                    if PrintedPathQuotingTests._FLAG_RE.search(acc):
                        self._check_slot(segment, segment, fname, getattr(segment, "lineno", node.lineno))
                    acc = ""

        def run(self):
            for fname, tree in self.trees.items():
                in_add = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                        for sub in ast.walk(node):
                            if isinstance(sub, ast.JoinedStr):
                                in_add.add(id(sub))
                for node in ast.walk(tree):
                    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
                        templates = self._resolve_template(node.left, fname, node)
                        if not templates:
                            continue
                        right = node.right
                        if isinstance(right, ast.Tuple):
                            positional = list(right.elts)
                            named = None
                        elif isinstance(right, ast.Dict):
                            positional = []
                            named = {}
                            for dict_key, dict_value in zip(right.keys, right.values):
                                if isinstance(dict_key, ast.Constant) and isinstance(dict_key.value, str):
                                    named[dict_key.value] = dict_value
                        else:
                            positional = [right]
                            named = {}
                        keyline = getattr(right, "lineno", node.lineno)
                        for text, const_node in templates:
                            if const_node is not None:
                                self.covered.add(id(const_node))
                            for start, _end, key, index in PrintedPathQuotingTests._percent_fields(text):
                                if not PrintedPathQuotingTests._FLAG_RE.search(text[:start]):
                                    continue
                                if key is not None:
                                    arg = named.get(key) if named is not None else None
                                else:
                                    arg = positional[index] if index is not None and index < len(positional) else None
                                self._check_slot(arg, node, fname, keyline)
                    elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and node.func.attr == "format"):
                        templates = self._resolve_template(node.func.value, fname, node)
                        if not templates:
                            continue
                        positional = list(node.args)
                        named = {kw.arg: kw.value for kw in node.keywords if kw.arg is not None}
                        for text, const_node in templates:
                            if const_node is not None:
                                self.covered.add(id(const_node))
                            auto = 0
                            for literal, field, _spec, _conv in PrintedPathQuotingTests._format_fields(text):
                                if field is None:
                                    continue
                                if not literal or not PrintedPathQuotingTests._FLAG_RE.search(literal):
                                    if field == "":
                                        auto += 1
                                    continue
                                if field == "":
                                    index = auto
                                    auto += 1
                                    arg = positional[index] if index < len(positional) else None
                                else:
                                    base_field = re.split(r"[.\[]", field, maxsplit=1)[0]
                                    if base_field.isdigit():
                                        arg = positional[int(base_field)] if int(base_field) < len(positional) else None
                                    elif base_field == "":
                                        index = auto
                                        auto += 1
                                        arg = positional[index] if index < len(positional) else None
                                    else:
                                        arg = named.get(base_field)
                                self._check_slot(arg, node, fname, node.lineno)
                    elif isinstance(node, ast.JoinedStr) and id(node) not in in_add:
                        self._check_joined(node, fname, "")
                    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                        self._check_add(node, fname)
            for fname, tree in self.trees.items():
                doc_ids = set()
                for node in ast.walk(tree):
                    if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                            and node.body and isinstance(node.body[0], ast.Expr)
                            and isinstance(node.body[0].value, ast.Constant)):
                        doc_ids.add(id(node.body[0].value))
                for node in ast.walk(tree):
                    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                        continue
                    if id(node) in doc_ids or id(node) in self.covered:
                        continue
                    if isinstance(self._parent(node), (ast.JoinedStr, ast.FormattedValue)):
                        continue
                    if PrintedPathQuotingTests._has_path_slot(node.value):
                        self.violations.append("%s:%s" % (Path(fname).name, node.lineno))
            return self.violations, self.seen

    def _scan_sources(self, sources):
        return self._Scanner(sources).run()

    def test_every_printed_path_word_is_quoted_onto_one_word(self):
        here = Path(__file__).resolve().parents[1]
        sources = {}
        for folder in ("skills/optimax/scripts", "skills/context-stack/scripts"):
            for script in sorted((here / folder).glob("*.py")):
                sources[str(script)] = script.read_text(encoding="utf-8")
        violations, seen = self._scan_sources(sources)
        self.assertGreaterEqual(seen, 15, "the sweep must see the known quoted path slots")
        self.assertEqual(sorted(violations), [], "unquoted printed path words")

    def test_the_printed_path_sweep_rejects_raw_and_accepts_quoted_words(self):
        bad = [
            'x = "--root %s" % p\n',
            'C = "--root %s"\ny = C % p\n',
            'y = "--root {}".format(p)\n',
            'y = "--root {where}".format(where=p)\n',
            'y = f"--root {p}"\n',
            'y = "--root " + p\n',
            'y = "--root set to %s" % p\n',
            'y = "git -C %s status" % p\n',
            'y = "python3 -I -B %s --root %s" % (p, _shell_word(p))\n',
            'y = "--root {}".format(word)\n',
            'def f(p):\n word = _shell_word(p)\n word = str(p)\n return "--root {}".format(word)\n',
            'y = "--root=%s" % p\n',
            'y = "--root %(where)s" % {"where": p}\n',
            'C = "--root %s"\n',
        ]
        for snippet in bad:
            with self.subTest(snippet=snippet):
                violations, _seen = self._scan_sources({"synthetic.py": snippet})
                self.assertTrue(violations, "raw printed path must be named: %r" % snippet)
        good = [
            'y = "--root %s" % _shell_word(p)\n',
            'import activation\ny = "--root %s" % activation._shell_path(p, "<x>")\n',
            'y = "--root {}".format(_quote(p, "<x>"))\n',
            'import shlex\ny = "--root %s" % shlex.quote(p)\n',
            'def outer(p):\n word = _shell_word(p)\n def inner():\n  return "--root {}".format(word)\n return inner()\n',
            'def f(p):\n def quote(v):\n  return activation._shell_path(v, "<x>")\n return "python3 -I -B {} --root {}".format(quote(p), quote(p))\n',
            'y = "--user %s --source %s" % (p, p)\n',
            'y = "ledger at %s" % p\n',
            'def f(p):\n word = _shell_word(p)\n return "--root {}".format(word)\n',
            'C = "--root %s"\ny = C % _shell_word(p)\n',
            'y = "--root=%s" % _shell_word(p)\n',
            'y = "--root %(where)s" % {"where": _shell_word(p)}\n',
            'y = "python3 -I -B scripts/x.py --root <p>"\n',
        ]
        for snippet in good:
            with self.subTest(snippet=snippet):
                violations, _seen = self._scan_sources({"synthetic.py": snippet})
                self.assertEqual(violations, [], "quoted printed path must pass: %r" % snippet)

    # -- behavioural tests ------------------------------------------------------
    def _spaced_primary(self):
        checkout = self.repo("my  $repo")
        (checkout / ".optimax").mkdir()
        (checkout / ".optimax" / "team.json").write_text('{"schema": 1, "sync": "on"}\n', encoding="utf-8")
        git(checkout, "add", ".optimax/team.json")
        git(checkout, "commit", "-q", "-m", "team")
        git(checkout, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        return checkout

    def _assert_quoted_path_word(self, text, marker, checkout):
        # Independent oracle: the printed word must parse back to the real
        # checkout path. Never derive the expectation from the code's quoter.
        tail = text.split(marker, 1)[1]
        words = _hostcase.split(tail)
        expected = "<path>" if _hostcase.is_windows() else str(checkout)
        self.assertEqual(words[0], expected)

    def test_sync_and_reconcile_from_a_subdirectory_quote_the_primary_root(self):
        checkout = self._spaced_primary()
        subdir = checkout / "src"
        subdir.mkdir()
        for verb in ("sync", "reconcile"):
            with self.subTest(verb=verb):
                done = self.cli(subdir, "u1", "s1", verb)
                payload = json.loads(done.stdout)
                self.assertEqual(payload["reasons"], ["root_not_primary_checkout"], done.stderr)
                detail = payload["detail"]
                self._assert_quoted_path_word(detail, "--root set to ", checkout)

    def test_linked_worktree_note_and_exact_root_refusal_quote_the_primary_root(self):
        checkout = self._spaced_primary()
        self.ok(checkout, "u1", "s1", "on")
        self.ok(checkout, "u1", "s1", "prepare", request=self.prepare_request())
        git(checkout, "add", "model-perf")
        git(checkout, "commit", "-q", "-m", "ledger")
        worktree = self.base / "wt"
        git(checkout, "worktree", "add", "-q", "-b", "side", str(worktree))
        self.ok(checkout, "u1", "s2", "on")
        result = json.loads(self.cli(worktree, "u1", "s2", "sync").stdout)
        self.assertIn("session_not_on", result["reasons"])
        note = result["linked_worktree_note"]
        self._assert_quoted_path_word(note, "--root ", checkout)
        subdir = checkout / "src"
        subdir.mkdir(exist_ok=True)
        done = self.cli(subdir, "u1", "s1", "--exact-root", "on")
        self.assertEqual(done.returncode, 1)
        self._assert_quoted_path_word(done.stderr, "rerun with --root ", checkout)

    def test_unknown_run_from_other_dir_quotes_the_given_root_as_one_word(self):
        checkout = self.repo()
        self.ok(checkout, "u1", "s1", "on")
        other = checkout / "other dir"
        other.mkdir()
        done = self.cli(other, "u1", "s1", "assess", request=dict(
            run_id="r" * 32, score=5, effective_model_id="m", effective_effort="low", execution_id="e", verified=True))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self._assert_quoted_path_word(done.stderr, "--root ", other)


class PrintedCommandOutputTests(ControllerCase):
    """QA07-R10-printed-commands: a printed command reaches the output unaltered.

    The oracle is always the real path recovered with ``_hostcase.split``
    (host pinned, POSIX cases) or a hard-coded literal (Windows) -- never the
    code's own quoter, and never ``_hostcase.expected_root``.
    """

    _HOSTILE_NAME = "my  repo$'`x"

    def _posix_words(self, text):
        # The child prints in its own host's dialect: parse in that dialect, not a pinned one.
        try:
            return _hostcase.child_split(text)
        except ValueError as error:
            self.fail("printed command does not parse: %s (%s)" % (error, text[:200]))

    def _printed_command_words(self, text, expected):
        # `expected` is the fixture's own --root word: the real path, or a literal such as "<path>".
        anchor = "python3 -I -B "
        self.assertIn(anchor, text, "no printed command in %r" % text[:300])
        words = self._posix_words(anchor + text.split(anchor, 1)[1])
        self.assertIn("--root", words, "no --root word in %r" % (words,))
        self.assertEqual(words[words.index("--root") + 1], expected)
        return words

    def _hostile_name(self):
        # The doctor-command cases' hostile checkout name, one the child's dialect prints verbatim:
        # Windows prints "<path>" for `$` or a backtick, so its name keeps the double space and the quote.
        return "my  repo'x" if _hostcase.child_is_windows() else self._HOSTILE_NAME

    def _sync_ready(self, name=None):
        checkout = self.repo(name or self._hostile_name())
        git(checkout, "branch", "-M", "main")
        (checkout / ".optimax").mkdir()
        (checkout / ".optimax" / "team.json").write_text('{"schema": 1, "sync": "on"}\n', encoding="utf-8")
        git(checkout, "add", ".optimax/team.json")
        git(checkout, "commit", "-q", "-m", "team")
        git(checkout, "branch", "side")
        git(checkout, "checkout", "-q", "side")
        git(checkout, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(checkout, "update-ref", "refs/remotes/origin/main", "main")
        return checkout

    # R0: the normaliser invariant, tied to the characters a path may hold.
    def test_detail_leaves_every_path_character_unchanged(self):
        hostile = "x  y\u00a0z\u0085w\u2028v\u2029u't\"s$r`t\\"
        for length in (299, 300, 301):
            with self.subTest(length=length):
                text = (hostile + "y" * length)[:length]
                self.assertEqual(len(text), length)
                self.assertEqual(performance._detail(text), text)
        self.assertEqual(performance._detail("one\ntwo\tthree\r\nfour"), "one two three four")

    # R1: reconcile -- ledger_invalid and reconcile_failed keep the doctor command.
    def test_reconcile_doctor_command_keeps_the_hostile_root(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        ledger.write_bytes(ledger.read_bytes() + b'9,"torn')
        done = self.cli(checkout, "u1", "s1", "reconcile")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["ledger_invalid"], done.stderr)
        self.assertNotIn("\n", payload["detail"])
        self._printed_command_words(payload["detail"], str(checkout))

    def test_reconcile_failed_detail_is_not_cut_or_collapsed(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        git(checkout, "add", "-f", "model-perf/u1-model-perf.csv")
        git(checkout, "commit", "-q", "-m", "ledger")
        healthy = ledger.read_bytes()
        ledger.write_bytes(healthy + b'9,"torn')
        git(checkout, "add", "-f", "model-perf/u1-model-perf.csv")
        git(checkout, "commit", "-q", "-m", "damaged base")
        git(checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
        ledger.write_bytes(healthy)
        done = self.cli(checkout, "u1", "s1", "reconcile")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["reconcile_failed"], done.stderr)
        # The damaged default-branch ledger's error carries no printed command;
        # its detail must still reach the user whole and on one line.
        self.assertEqual(payload["detail"],
                         "invalid CSV: unexpected end of data (sequence 3, line 4)")

    # R2: sync -- ledger_invalid at the sync refuse, and the merge refuse.
    def test_sync_doctor_command_keeps_the_hostile_root(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        ledger.write_bytes(ledger.read_bytes() + b'9,"torn')
        done = self.cli(checkout, "u1", "s1", "sync")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["ledger_invalid"], done.stderr)
        self._printed_command_words(payload["detail"], str(checkout))

    def test_sync_merge_refuse_keeps_the_error_whole(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        git(checkout, "add", "-f", "model-perf/u1-model-perf.csv")
        git(checkout, "commit", "-q", "-m", "ours")
        git(checkout, "checkout", "-q", "main")
        self.ok(checkout, "u1", "s9", "on")
        git(checkout, "add", "-f", "model-perf/u1-model-perf.csv")
        git(checkout, "commit", "-q", "-m", "main ledger")
        git(checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(checkout, "checkout", "-q", "side")
        merge = subprocess.run(["git", "-C", str(checkout), "merge", "--no-edit", "origin/main"],
                               capture_output=True, text=True, env=dict(self.env, **GIT_ENV))
        self.assertNotEqual(merge.returncode, 0, merge.stdout + merge.stderr)
        stages = git(checkout, "ls-files", "-u").splitlines()
        self.assertEqual(len(stages), 2, stages)
        blob_theirs = stages[1].split()[1]
        torn = subprocess.run(["git", "-C", str(checkout), "cat-file", "blob", stages[0].split()[1]],
                              capture_output=True, env=dict(self.env, **GIT_ENV)).stdout + b'9,"torn'
        new_blob = subprocess.run(["git", "-C", str(checkout), "hash-object", "-w", "--stdin"],
                                  input=torn, capture_output=True,
                                  env=dict(self.env, **GIT_ENV)).stdout.decode().strip()
        info = "100644 %s 2\tmodel-perf/u1-model-perf.csv\n100644 %s 3\tmodel-perf/u1-model-perf.csv\n" % (
            new_blob, blob_theirs)
        indexed = subprocess.run(["git", "-C", str(checkout), "update-index", "--index-info"],
                                 input=info, capture_output=True, text=True,
                                 env=dict(self.env, **GIT_ENV))
        self.assertEqual(indexed.returncode, 0, indexed.stderr)
        done = self.cli(checkout, "u1", "s1", "sync")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["ledger_invalid"], done.stderr)
        # Stage blobs carry no printed command; the refuse detail must neither
        # be collapsed nor cut (the merge path goes through the same refuse).
        self.assertEqual(payload["detail"],
                         "invalid CSV: unexpected end of data (sequence 3, line 4)")

    # R3: no truncation inside a command, and the relocate bound survives.
    def test_long_quoted_root_command_is_not_cut(self):
        checkout = self._sync_ready("'" * 120)
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        ledger.write_bytes(ledger.read_bytes() + b'9,"torn')
        done = self.cli(checkout, "u1", "s1", "reconcile")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["ledger_invalid"], done.stderr)
        self._printed_command_words(payload["detail"], str(checkout))

    def test_relocate_command_keeps_the_long_hostile_bound(self):
        old = self.base / ("old  bound$'`" + "x" * 180)
        old.mkdir()
        Engine(old, "u1").set_enabled("s1", True)
        checkout = self._sync_ready("new  proj$'`y")
        shutil.copytree(old / "model-perf", checkout / "model-perf")
        done = self.cli(checkout, "u1", "s1", "reconcile")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["reasons"], ["ledger_invalid"], done.stderr)
        # Windows prints "<path>" for a root holding `$` or a backtick.
        expected = "<path>" if _hostcase.child_is_windows() else str(checkout)
        words = self._printed_command_words(payload["detail"], expected)
        assert_relocate_names_the_bound(self, words, payload["detail"], old)

    # R3b: the CLI error line keeps U+2028 inside a quoted root.
    def test_stderr_keeps_u2028_inside_the_quoted_root(self):
        checkout = self.repo("repo\u2028x")
        self.ok(checkout, "u1", "s1", "on")
        ledger = self.ledger(checkout, "u1")
        ledger.write_bytes(ledger.read_bytes() + b'9,"torn')
        done = self.cli(checkout, "u1", "s1", "status")
        self.assertEqual(done.returncode, 1, done.stdout)
        self._printed_command_words(done.stderr, str(checkout))

    # R5: static sweep -- no new collapsing join or except-slice outside the
    # shared normaliser or the allow-list.
    def test_no_new_collapsing_join_outside_the_allowlist(self):
        allowlist = {
            ("performance.py", "codex_guard_trust"): "Codex config OSError/ValueError text: no command",
            ("performance.py", "set_enabled"): "instruction_audit errors: no command",
            ("performance.py", "_save_scoped_default"): "activation write_default/clear_sync errors: no command",
            ("performance.py", "abandon"): "the abandon reason is the user's own prose",
            ("performance.py", "_user_fields"): "write_pin warning names a line to add, not a command",
            ("activation.py", "main"): "activation errors name no --root or printed command",
            ("ladder.py", "main"): "ladder errors carry no command",
        }
        here = Path(__file__).resolve().parents[1]
        violations = []
        seen = 0
        for script in sorted((here / "skills/optimax/scripts").glob("*.py")):
            source_text = script.read_text(encoding="utf-8")
            tree = ast.parse(source_text, filename=script.name)
            parents = {}
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    parents[id(child)] = node

            def enclosing(node):
                current = node
                while id(current) in parents:
                    current = parents[id(current)]
                    if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        return current.name
                return "<module>"

            funcs = {}
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names = set()
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.ExceptHandler) and sub.name:
                            names.add(sub.name)
                    funcs[node.name] = names
            for node in ast.walk(tree):
                fname = enclosing(node)
                is_join = (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                           and node.func.attr == "join" and node.args
                           and isinstance(node.args[0], ast.Call)
                           and isinstance(node.args[0].func, ast.Attribute)
                           and node.args[0].func.attr in ("split", "splitlines"))
                is_slice = False
                if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
                    names = funcs.get(fname, set())
                    is_slice = any(isinstance(item, ast.Name) and item.id in names
                                   for item in ast.walk(node.value))
                if not (is_join or is_slice):
                    continue
                seen += 1
                if (script.name, fname) == ("performance.py", "_detail"):
                    continue
                if (script.name, fname) in allowlist:
                    continue
                violations.append("%s:%s:%s" % (script.name, fname, getattr(node, "lineno", 0)))
        self.assertGreaterEqual(seen, 10, "the sweep must see the known join/slice sites")
        self.assertEqual(violations, [], "unlisted collapsing join or except-slice")

    # R6: dynamic sweep through the CLI -- every printed command parses back
    # to the real checkout, and one runs as printed under bash.
    def _cli_payload(self, checkout, *arguments):
        done = self.cli(checkout, "u1", "s1", *arguments)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def _damage(self, checkout):
        ledger = self.ledger(checkout, "u1")
        ledger.write_bytes(ledger.read_bytes() + b'9,"torn')

    def _assert_command_in(self, text, expected):
        # Every caller's output carries a printed command; the helper fails on a missing anchor.
        return self._printed_command_words(text, expected)

    def test_printed_commands_survive_every_cli_output_path(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        self._damage(checkout)
        self._assert_command_in(json.loads(self.cli(checkout, "u1", "s1", "reconcile").stdout)["detail"], str(checkout))
        self._assert_command_in(json.loads(self.cli(checkout, "u1", "s1", "sync").stdout)["detail"], str(checkout))
        done = self.cli(checkout, "u1", "s1", "status")
        self.assertEqual(done.returncode, 1)
        self._assert_command_in(done.stderr, str(checkout))
        report = self._cli_payload(checkout, "doctor")
        self.assertFalse(report["healthy"])
        self._assert_command_in(report["repair"]["command"], str(checkout))

    @_hostcase.needs_posix_shell
    def test_printed_doctor_command_runs_as_printed(self):
        checkout = self._sync_ready()
        self.ok(checkout, "u1", "s1", "on")
        self._damage(checkout)
        done = self.cli(checkout, "u1", "s1", "reconcile")
        detail = json.loads(done.stdout)["detail"]
        command = "python3 -I -B " + detail.split("python3 -I -B ", 1)[1]
        words = self._posix_words(command)
        self.assertEqual(words[words.index("--root") + 1], str(checkout))
        ran = subprocess.run(["bash", "-c", command], capture_output=True, text=True,
                             env=dict(self.env, **GIT_ENV))
        self.assertEqual(ran.returncode, 0, ran.stderr)
        report = json.loads(ran.stdout)
        self.assertIn("doctor", command)
        self.assertEqual(report["ledger"], str(self.ledger(checkout, "u1")))

    def test_root_not_primary_and_worktree_notes_keep_the_hostile_root(self):
        checkout = self._sync_ready()
        subdir = checkout / "src"
        subdir.mkdir()
        for verb in ("sync", "reconcile"):
            with self.subTest(verb=verb):
                payload = json.loads(self.cli(subdir, "u1", "s1", verb).stdout)
                self.assertEqual(payload["reasons"], ["root_not_primary_checkout"])
                detail = payload["detail"]
                # The note names the primary with --root set to <word>.
                tail = detail.split("--root set to ", 1)[1]
                words = self._posix_words(tail)
                self.assertEqual(words[0], str(checkout))
        # The linked-worktree note, through the CLI, with the hostile primary.
        self.ok(checkout, "u1", "s1", "on")
        self.ok(checkout, "u1", "s1", "prepare", request=self.prepare_request())
        git(checkout, "add", "model-perf")
        git(checkout, "commit", "-q", "-m", "ledger")
        worktree = self.base / "wt"
        git(checkout, "worktree", "add", "-q", "-b", "side2", str(worktree))
        result = json.loads(self.cli(worktree, "u1", "s2", "sync").stdout)
        note = result["linked_worktree_note"]
        tail = note.split("--root ", 1)[1].split(" (the primary checkout ", 1)[0]
        words = self._posix_words(tail)
        self.assertEqual(words[0], str(checkout))

    def test_allowlisted_abandon_reason_still_collapses_prose(self):
        # Canary for the allow-list: the abandon reason is user prose and is
        # still collapsed, so a stale reason would be visible here.
        checkout = self.repo()
        self.ok(checkout, "u1", "s1", "on")
        prepared = self.ok(checkout, "u1", "s1", "prepare", request=self.prepare_request())
        done = self.cli(checkout, "u1", "s1", "abandon", prepared["run_id"], "--no-helper-id",
                        "--reason", "waited  twice")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["reason"], "waited twice")

    # R-a (class 2b): the child's printed text is parsed in the child's dialect (sys.platform, as
    # performance.py reads it), never in the dialect a patched _hostcase.is_windows simulates.
    def test_child_split_follows_the_child_dialect_not_the_patched_host(self):
        self.assertTrue(hasattr(_hostcase, "child_split"), "_hostcase.child_split must exist")
        self.assertTrue(hasattr(_hostcase, "child_is_windows"), "_hostcase.child_is_windows must exist")
        posix_table = [
            ("python3 -I -B '/opt/checkout x/performance.py' --root '/tmp/my  repo'\"'\"'x' --user u1 doctor",
             ["python3", "-I", "-B", "/opt/checkout x/performance.py", "--root", "/tmp/my  repo'x", "--user", "u1",
              "doctor"]),
            ('C:\\opt\\a "b c"', ["C:opta", "b c"]),
        ]
        windows_table = [
            ('python3 -I -B C:\\opt\\performance.py --root "C:\\my  repo\'x" --user u1 doctor',
             ["python3", "-I", "-B", "C:\\opt\\performance.py", "--root", "C:\\my  repo'x", "--user", "u1", "doctor"]),
            ("'/tmp/my  repo'", ["'/tmp/my", "repo'"]),
            ('"ab\\"c" "\\\\" d', ['ab"c', "\\", "d"]),
        ]
        for child, table in ((False, posix_table), (True, windows_table)):
            for host in (False, True):
                with patch.object(_hostcase, "child_is_windows", return_value=child), \
                        patch.object(_hostcase, "is_windows", return_value=host):
                    for text, expected in table:
                        with self.subTest(child=child, host=host, text=text):
                            self.assertEqual(_hostcase.child_split(text), expected)
        for platform, host, expected in (("win32", False, True), ("darwin", True, False), ("linux", True, False)):
            with self.subTest(platform=platform, host=host):
                with patch.object(sys, "platform", platform), \
                        patch.object(_hostcase, "is_windows", return_value=host):
                    self.assertIs(_hostcase.child_is_windows(), expected)

    # R-b (class 2b): Windows text from the pure builders (as WindowsQuoting builds it), fed with the
    # child dialect set to Windows to the helpers the CLI tests above use, gives the Windows expectations.
    def test_windows_printed_commands_parse_to_the_windows_expectations(self):
        script = str(Path(performance.__file__).resolve())
        with patch.object(_hostcase, "child_is_windows", return_value=True):
            with self.subTest("the doctor cases' hostile name is one Windows prints verbatim"):
                self.assertEqual(self._hostile_name(), "my  repo'x")
            with self.subTest("the helper parses in the child's dialect"), \
                    patch.object(_hostcase, "is_windows", return_value=False):
                self.assertEqual(self._posix_words('C:\\opt\\performance.py --root "C:\\my  repo\'x"'),
                                 ["C:\\opt\\performance.py", "--root", "C:\\my  repo'x"])
        for name, placeholder in (("my  repo'x", None), ("my  repo$'`x", "<path>"), ("'" * 120, None)):
            with self.subTest(name=name):
                checkout = self.base / name
                checkout.mkdir()
                expected = str(checkout) if placeholder is None else placeholder
                bound = str(self.base / ("old  bound$'`" + "x" * 20))
                engine = Engine(checkout, "u1")
                with patch.object(sys, "platform", "win32"):
                    doctor = engine.doctor_command()
                    relocate = engine._relocate_command(bound)
                detail = ("ledger project binding mismatch: ledger is bound to project root %s, not %s; "
                          "if this project moved, verify it and run: %s" % (bound, checkout, relocate))
                with patch.object(_hostcase, "child_is_windows", return_value=True):
                    words = self._assert_command_in(doctor, expected)
                    self.assertEqual(words, ["python3", "-I", "-B", script, "--root", expected, "--user", "u1", "doctor"])
                    relocated = self._printed_command_words(detail, expected)
                    self.assertEqual(relocated, ["python3", "-I", "-B", script, "--root", expected, "--user", "u1",
                                                 "--session", "optimax-relocate", "relocate", "<request.json>"])
                    assert_relocate_names_the_bound(self, relocated, detail, bound)

    # Windows literal table: hard-coded expectations, never the quoter itself.
    def test_windows_shell_word_literal_table(self):
        cases = [
            (r"C:\my  repo", '"C:\\my  repo"'),
            (r"C:\a$b", '"<path>"'),
            (r"C:\a`b", '"<path>"'),
            (r"C:\a%b", '"<path>"'),
            (r"C:\a!b", '"<path>"'),
            ('C:\\a"b', '"<path>"'),
            (r"C:\a\\b", '"<path>"'),
            ("C:\\a\\", '"<path>"'),
            ("C:\\a\x01b", '"<path>"'),
            ("C:\\" + "x" * 301, '"<path>"'),
        ]
        for path_text, expected in cases:
            with self.subTest(path=path_text):
                with patch.object(sys, "platform", "win32"), \
                        patch.object(_hostcase, "is_windows", return_value=True):
                    self.assertEqual(performance._shell_word(path_text), expected)


# ---- batch 3 (ladder rung 1 pass 1) ----

class CrossFamilyRevert(ControllerCase):
    """P2a-R1-01: the revert rule is judged per model family, not only for the track's current family."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def medium(self, sonnet, steps, **extra):
        models = dict(CLAUDE_MODELS, sonnet=sonnet)
        return self.engine.prepare("s1", "claude", "executor", "medium", models, steps, **extra)

    def walk_to_opus(self):
        first = self.medium("sonnet-v1", [3])
        self.assertEqual(first["family"], "sonnet")
        moved = self.medium("sonnet-v2", [3])
        self.assertEqual(moved["reason"], "model_version_changed")
        fallback = self.medium("sonnet-v2", [4])
        self.assertEqual((fallback["reason"], fallback["family"]), ("capability_fallback", "opus"))

    def test_a_flip_back_to_an_earlier_sonnet_id_is_refused_while_the_track_is_on_opus(self):
        self.walk_to_opus()
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from sonnet-v1 "
                                                "to sonnet-v2"):
            self.medium("sonnet-v1", [3, 4])
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")

    def test_allow_model_revert_permits_the_flip_back_in_another_family(self):
        self.walk_to_opus()
        again = self.medium("sonnet-v1", [3, 4], allow_model_revert=True)
        self.assertEqual(again["models"]["sonnet"], "sonnet-v1")

    def test_a_step_down_to_an_unchanged_sonnet_id_is_still_allowed(self):
        self.medium("sonnet-v1", [3, 4])
        fallback = self.medium("sonnet-v1", [4])
        self.assertEqual(fallback["family"], "opus")
        back = self.medium("sonnet-v1", [3, 4])
        self.assertEqual(back["models"]["sonnet"], "sonnet-v1")

    def test_prepare_refuses_a_stale_non_track_family_id_moved_only_in_a_launched_models_map(self):
        """QA00-P1 pin (r8e0/F-C1b-1, green on C43): the diverging shape the
        A0 sweep cannot build. The codex low track starts on terra, moves
        terra-v1 -> terra-v2 while terra is its own family, falls back to
        sol, and only then moves terra to terra-v3 inside a sol launch's
        stored `models` map (terra is no longer the track's family). Both
        current-id rules agree on the older sonnet shape at :4848 (the
        family never owned a row there); here they differ -- the last
        own-family row says terra-v2, `ids[-1]` says terra-v3 -- and
        `prepare` uses `ids[-1]` (performance.py:3055): it refuses
        terra-v2 as a revert to terra-v3 and accepts terra-v3."""
        steps = [0, 1, 2, 3, 4, 5]
        def low(terra, wanted_steps):
            return self.engine.prepare("s1", "codex", "executor", "low",
                                       {"terra": terra, "sol": "sol-v1"}, wanted_steps)
        first = low("terra-v1", steps)
        self.assertEqual((first["family"], first["model_id"]), ("terra", "terra-v1"))
        moved = low("terra-v2", steps)
        self.assertEqual(moved["reason"], "model_version_changed")
        fallback = low("terra-v2", [3, 4, 5])
        self.assertEqual((fallback["step"], fallback["family"]), (3, "sol"))
        launched = low("terra-v3", [3, 4, 5])
        self.assertEqual((launched["family"], launched["models"]["terra"]), ("sol", "terra-v3"))
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from terra-v2 "
                                                "to terra-v3"):
            low("terra-v2", steps)
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")
        accepted = low("terra-v3", steps)
        self.assertEqual((accepted["family"], accepted["models"]["terra"]), ("sol", "terra-v3"))


class DefaultOwnerMismatch(ControllerCase):
    """RT-rtB-2 / RT-C1-codex-1: a refused auto source names both users and prints the commands that would work."""

    def test_the_refusal_names_both_users_and_prints_both_ways_forward(self):
        root = self.base / "proj"
        root.mkdir()
        prefs = self.base / "prefs" / "activation.json"
        env = dict(self.env, OPTIMAX_PREFS_PATH=str(prefs))
        with patch.dict(os.environ, env):
            activation.write_default(root, "user", "alice", True)
        done = self.cli(root, "bob", "s1", "on", "--source", "auto:user", env=dict(env))
        self.assertEqual(done.returncode, 1)
        message = done.stderr
        self.assertIn("standing default belongs to a different user than --user", message)
        self.assertIn("belongs to alice", message)
        self.assertIn("resolved user is bob", message)
        script = " ".join(("python3", "-I", "-B", _hostcase.quote(str(SCRIPT.resolve())), "--root", _hostcase.quote(_hostcase.expected_root(root)),
                           "--session", _hostcase.quote("s1")))
        self.assertIn("%s on --user alice --source auto:user" % script, message)
        self.assertIn("%s on --user bob" % script, message)
        self.assertNotIn("--user bob --source", message)
        self.assertFalse((root / "model-perf").exists(), "a refusal writes nothing")
        for line in message.splitlines():  # the printed commands really work
            line = line.strip()
            if line.startswith("python3 -I -B") and " on --user alice " in line:
                again = subprocess.run(_hostcase.split(line), capture_output=True, text=True, env=env)
                self.assertEqual(again.returncode, 0, again.stderr)


class MissingFamilyNamed(ControllerCase):
    """The prepare refusal for an unresolved family names every missing family, so one retry fixes it."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def test_a_missing_codex_family_is_named(self):
        with self.assertRaisesRegex(ValueError, r"models must resolve every available family; missing: sol\b"):
            self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1"}, [0, 1, 2, 3, 4, 5])

    def test_every_missing_family_is_named_once_in_ladder_order(self):
        with self.assertRaisesRegex(ValueError, r"missing: haiku, sonnet, opus\b") as caught:
            self.engine.prepare("s1", "claude", "executor", "medium", {"fable": "fable-v1"}, [0, 1, 2, 3, 4, 5, 6])
        self.assertNotIn("fable", str(caught.exception).split("missing:")[1])

    def test_a_blank_family_value_is_still_refused_by_its_own_message(self):
        with self.assertRaisesRegex(ValueError, "must be a nonempty string"):
            self.engine.prepare("s1", "codex", "executor", "low", {"terra": " ", "sol": "sol-v1"}, [0, 1, 2])


class AssessTypeErrorsTogether(ControllerCase):
    """P2a-R1-02: one ValueError names every unusable field."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def test_a_bad_score_and_a_bad_verified_are_reported_in_one_error(self):
        run = self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])
        before = self.engine.path.read_bytes()
        with self.assertRaises(ValueError) as caught:
            self.engine.assess(run["run_id"], "5", run["model_id"], "low", "exec-1", "yes")
        message = str(caught.exception)
        self.assertIn("score must be an integer from 0 to 5", message)
        self.assertIn("verified must be a boolean", message)
        self.assertEqual(self.engine.path.read_bytes(), before)

    def test_one_bad_field_keeps_its_own_message(self):
        run = self.engine.prepare("s1", "codex", "executor", "low", {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])
        with self.assertRaisesRegex(ValueError, "^verified must be a boolean$"):
            self.engine.assess(run["run_id"], 4, run["model_id"], "low", "exec-1", "yes")


class LenientOffAndDoctor(DamagedLedgerCase):
    """P2b-R1-01..03: `off` on a torn-but-parseable tail stays off; `off` takes any ASCII digit sequence only;
    doctor explains a byte order mark."""

    def test_off_after_a_parseable_short_torn_row_is_not_undone_by_doctor_repair(self):
        torn = self.good + b"2,9,2026-12-04T10:00:00+00:00,"  # a valid CSV row, cut short, no final newline
        self.path.write_bytes(torn)
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["session_state"], "off")
        backups = [name for name in os.listdir(self.root / "model-perf") if ".corrupt-" in name]
        self.assertEqual(len(backups), 1, "the longer original is saved")
        self.assertEqual((self.root / "model-perf" / backups[0]).read_bytes(), torn)
        repaired = self.cli(self.root, "u1", "sA", "doctor", "--repair")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])

    def sequences_of_session_rows(self):
        return [row[1] for row in read_records(self.path)[1:] if row[3] == "session"]

    def test_off_ignores_a_superscript_or_arabic_indic_sequence_instead_of_crashing(self):
        for text in ("\u00b2", "\u0663", "\uff13"):
            with self.subTest(sequence=text):
                records = read_records(self.path_with(self.good))
                records[-1][1] = text  # the launch row's sequence field
                write_records(self.path, records)
                self.break_session_row(sequence=3, value='"yes"')  # the ledger no longer validates
                done = self.cli(self.root, "u1", "sA", "off")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(json.loads(done.stdout)["session_state"], "off")

    def path_with(self, payload):
        self.path.write_bytes(payload)
        return self.path

    def test_doctor_on_a_ledger_with_a_byte_order_mark_says_so_and_offers_repair(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + self.good)
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(report["healthy"])
        text = json.dumps(report)
        self.assertIn("byte order mark", text)
        self.assertNotIn("move the file aside", text)
        self.assertTrue(report["repair"]["available"])
        fixed = self.ok(self.root, "u1", "sA", "doctor", "--repair")
        self.assertTrue(fixed["repaired"])
        self.assertTrue(self.path.read_bytes().startswith(b"schema_version,"))
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "on")
        self.assertEqual(len(list((self.root / "model-perf").glob("*.corrupt-*"))), 1)


class UserSpellingMismatch(DamagedLedgerCase):
    """P2b-R1-04: a ledger recorded for `Alice` read with `--user alice` (a case-insensitive volume) names the
    owner and the command that works, instead of calling the file corrupt."""

    def setUp(self):
        super().setUp()
        records = read_records(self.path)
        for row in records[1:]:
            row[4] = "U1"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"U1"')
        write_records(self.path, records)

    def test_status_on_and_prepare_name_the_owner_and_the_rerun(self):
        for arguments in (("status",), ("on",)):
            with self.subTest(command=arguments[0]):
                done = self.cli(self.root, "u1", "sA", *arguments)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("ledger holds user U1", done.stderr)
                self.assertIn("rerun with --user U1", done.stderr)
                self.assertNotIn("corrupt ledger event", done.stderr)
                self.assertNotIn("Restore the file", done.stderr)

    def test_doctor_names_the_owner_instead_of_moving_the_file_aside(self):
        report = self.ok(self.root, "u1", "sA", "doctor")
        text = json.dumps(report)
        self.assertIn("rerun with --user U1", report["hint"])
        self.assertNotIn("move the file aside", text)
        self.assertEqual(report["ledger_user"], "U1")

    def test_the_owner_spelling_works(self):
        self.path.rename(self.path.with_name("U1-model-perf.csv"))
        self.assertEqual(self.ok(self.root, "U1", "sA", "status")["session_state"], "on")
        self.assertTrue(self.ok(self.root, "U1", "sA", "doctor")["healthy"])


class DoctorLines(DamagedLedgerCase):
    """P2b-R1-05 / P2b-R1-06: doctor names the line where the bad row starts and refuses symlinked paths."""

    def test_an_unparseable_row_is_reported_at_the_line_it_starts_on(self):
        lines = self.good.count(b"\n")
        self.path.write_bytes(self.good + b'1,2,3,"torn')
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertFalse(report["healthy"])
        self.assertEqual(report["first_bad"]["line"], lines + 1)
        self.assertEqual(report["first_bad"]["sequence"], lines)  # the row's own number: header is line 1

    @_hostcase.needs_symlinks
    def test_a_symlinked_model_perf_directory_says_symlinks_are_not_allowed(self):
        real = self.base / "elsewhere"
        real.mkdir()
        (self.root / "model-perf").rename(real / "model-perf")
        (self.root / "model-perf").symlink_to(real / "model-perf")
        done = self.cli(self.root, "u1", "sA", "doctor")
        self.assertEqual(done.returncode, 1)
        self.assertIn("symlink", done.stderr)
        self.assertNotIn("Errno", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class ReconcileReplacedTransition(ControllerCase):
    """P2b-R1-07: a transition the replay re-derives under another epoch is `replaced`, not `dropped`."""

    MODELS = {"haiku": "h1", "sonnet": "s1", "opus": "o1", "fable": "f1"}

    def test_a_rederived_transition_is_counted_as_replaced_and_still_appended(self):
        root = self.base / "proj"
        root.mkdir()
        engine = Engine(root, "u1")
        engine.set_enabled("sa", True)
        engine.set_enabled("sb", True)
        path = engine.path
        common = path.read_bytes()
        steps = list(range(6))
        engine.prepare("sa", "claude", "executor", "medium", self.MODELS, steps)  # main's own first epoch
        main_bytes = path.read_bytes()
        path.write_bytes(common)
        for index in range(5):  # ours: the same track started elsewhere, then five low scores
            run = engine.prepare("sb", "claude", "executor", "medium", self.MODELS, steps)
            done = engine.assess(run["run_id"], 1, run["model_id"], run["effort"], "ex-%d" % index, True)
        self.assertEqual(done["transition"]["reason"], "low_performance")
        our_bytes = path.read_bytes()

        def load(payload):
            path.write_bytes(payload)
            with engine._locked() as access:
                return engine._load(access)
        base, ours = load(main_bytes), load(our_bytes)
        merged, report = engine._replay_onto(base, ours, "sb")
        appended = [row["data"]["reason"] for row in merged[len(base):] if row["event_type"] == "transition"]
        self.assertEqual(appended, ["low_performance"])
        self.assertEqual(report["dropped_rows"], {"transition": 1}, "only our superseded `initial` transition")
        self.assertEqual(report["replaced"], 1)


class ReplaceRetry(ControllerCase):
    """P2b-R1-08: a PermissionError from os.replace (a reader holding the file open without share-delete on
    Windows) is retried briefly, then reported clearly; the old ledger stays."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)
        self.sleeps = []

    def refuse_replace(self, times):
        real, calls = os.replace, []

        def replace(*arguments, **keywords):
            calls.append(arguments)
            if len(calls) <= times:
                raise PermissionError(13, "Access is denied")
            return real(*arguments, **keywords)
        return replace, calls

    def test_a_short_denial_is_retried_and_the_write_succeeds(self):
        replace, calls = self.refuse_replace(3)
        with patch("performance.os.replace", replace), patch("performance.time.sleep", self.sleeps.append):
            result = self.engine.set_enabled("s1", False)
        self.assertEqual(result["session_state"], "off")
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(self.sleeps), 3)
        self.assertLess(sum(self.sleeps), 2)
        self.assertEqual(self.engine.status("s1")["session_state"], "off")

    def test_a_lasting_denial_ends_in_a_clear_error_and_keeps_the_old_ledger(self):
        before = self.engine.path.read_bytes()
        replace, calls = self.refuse_replace(10 ** 6)
        with patch("performance.os.replace", replace), patch("performance.time.sleep", self.sleeps.append):
            with self.assertRaisesRegex(PermissionError, "could not replace the ledger.*another program.*try again"):
                self.engine.set_enabled("s1", False)
        self.assertEqual(self.engine.path.read_bytes(), before)
        self.assertEqual([entry.name for entry in self.engine.directory.iterdir()], [self.engine.path.name])
        self.assertLess(sum(self.sleeps), 5, "the wait is bounded")


class SessionGrammar(ControllerCase):
    """PX-R1-02: the controller accepts exactly the session ids the guard and receipt accept."""

    BAD = ("a+b c", ".", "..", "...", "a/b", "x" * 129, "a\nb", "caf\u00e9", "a;b")
    GOOD = ("s1", "-lead", "a.b", ".hidden", "a:b_c-d", "x" * 128, "..a")

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")

    def test_on_off_status_and_prepare_refuse_a_bad_id_and_write_nothing(self):
        for session in self.BAD:
            with self.subTest(session=session):
                for call in (lambda: self.engine.set_enabled(session, True), lambda: self.engine.set_enabled(session, False),
                             lambda: self.engine.status(session),
                             lambda: self.engine.prepare(session, "codex", "executor", "low",
                                                         {"terra": "terra-v1", "sol": "sol-v1"}, [0, 1, 2])):
                    with self.assertRaisesRegex(ValueError, "session must be 1 to 128 characters"):
                        call()
        self.assertFalse((self.root / "model-perf").exists())

    def test_every_id_the_guard_accepts_is_accepted(self):
        for session in self.GOOD:
            with self.subTest(session=session):
                self.assertEqual(self.engine.set_enabled(session, True)["session_state"], "on")
                self.assertEqual(self.engine.status(session)["session_state"], "on")

    def test_the_cli_refuses_a_bad_id_for_on_off_and_status_before_writing(self):
        for command in ("on", "off", "status"):
            for session in ("a+b c", ".."):
                with self.subTest(command=command, session=session):
                    done = self.cli(self.root, "u1", session, command)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("session must be 1 to 128 characters", done.stderr)
        self.assertFalse((self.root / "model-perf").exists())


class DeviceNameUsers(ControllerCase):
    """P1-R1-01 (controller copy): a dotted id whose part before its first dot is a Windows device name is refused;
    a dot-less device word (aux, con, COM0) names <id>-model-perf.csv, whose part before its first dot is not a
    device name, so it stays valid and a 0.7.5 ledger written for it loads."""

    REFUSED = ("aux.smith", "AUX.smith", "con.x", "nul.tar", "com1.5", "lpt9.txt", "prn.a.b", "com0.x")
    ALLOWED = ("aux", "con", "COM0", "lpt0", "auxiliary", "console.x", "smith.aux", "a.con", "com10", "lpt", "com",
               "nulled.x")

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()

    def test_the_engine_refuses_device_names_and_creates_nothing(self):
        for user in self.REFUSED:
            with self.subTest(user=user), self.assertRaisesRegex(ValueError, "user must be an explicit safe user ID"):
                Engine(self.root, user)
        self.assertFalse((self.root / "model-perf").exists())

    def test_other_ids_stay_valid(self):
        for user in self.ALLOWED:
            with self.subTest(user=user):
                self.assertEqual(Engine(self.root, user).user, user)

    def test_a_dotless_device_id_with_an_existing_ledger_loads_and_turns_off(self):
        seeded = Engine(self.root, "u1")
        seeded.set_enabled("s1", True)
        path = seeded.path
        records = read_records(path)
        for row in records[1:]:
            row[4] = "aux"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"aux"')
        write_records(path, records)
        path.rename(path.with_name("aux-model-perf.csv"))
        engine = Engine(self.root, "aux")
        self.assertEqual(engine.status("s1")["session_state"], "on")
        self.assertEqual(engine.set_enabled("s1", False)["session_state"], "off")
        self.assertTrue(engine.doctor()["healthy"])
        with self.assertRaisesRegex(ValueError, "user must be an explicit safe user ID"):
            Engine(self.root, "aux.smith")

    def test_the_cli_refuses_aux_smith_with_a_nonzero_exit_and_writes_nothing(self):
        done = self.cli(self.root, "aux.smith", "s1", "on")
        self.assertEqual(done.returncode, 1)
        self.assertIn("safe user ID", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse((self.root / "model-perf").exists())


class NoFollowWithoutOnofollow(ControllerCase):
    """CL-008: where os.O_NOFOLLOW does not exist (Windows) a symlinked ledger is still refused."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)
        _hostcase.require_symlinks(self)
        real = self.engine.path.with_name("real.csv")
        self.engine.path.rename(real)
        self.engine.path.symlink_to(real)
        self.real = real

    def test_reading_a_symlinked_ledger_is_refused(self):
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            with self.engine._transaction(None) as access:
                with self.assertRaisesRegex(ValueError, "symlink"):
                    self.engine._read_ledger_bytes(access)
                with self.assertRaisesRegex(ValueError, "symlink"):
                    self.engine._load(access)

    def test_scanning_a_symlinked_file_for_a_needle_is_refused(self):
        import performance
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            with self.assertRaisesRegex(ValueError, "symlink"):
                performance._file_contains(self.engine.path, (b"s1",))

    def test_a_regular_ledger_and_a_missing_one_behave_as_before(self):
        import performance
        self.engine.path.unlink()
        self.real.rename(self.engine.path)
        with patch.object(os, "O_NOFOLLOW", 0, create=True):
            self.assertEqual(self.engine.status("s1")["session_state"], "on")
            self.assertTrue(performance._file_contains(self.engine.path, (b"s1",)))
            self.engine.path.unlink()
            with self.engine._transaction(None) as access:
                self.assertIsNone(self.engine._read_ledger_bytes(access))


    def test_ledger_and_backup_opens_request_o_binary(self):
        """om/F-P1-1: _load, _ledger_bytes and _write_backup must request O_BINARY where it exists.

        On Windows the ledger and its byte-for-byte backup must not have line ends
        translated or reading stop at a Ctrl-Z byte (calculator.md promises the
        backup is the original byte for byte). FLAG stands in for os.O_BINARY,
        which only Windows has; the spy strips it so the real open stays valid
        on any platform.
        """
        FLAG = 1 << 30
        # setUp left the ledger as a symlink; restore the regular file for this test.
        self.engine.path.unlink()
        self.real.rename(self.engine.path)
        seen = []
        real_open = os.open

        def spy(file, flags, *args, **keywords):
            seen.append((str(file), flags))
            return real_open(file, flags & ~FLAG, *args, **keywords)

        def ledger_flags(records):
            return [flags for path, flags in records if path.endswith(self.engine.path.name)]

        def backup_flags(records):
            return [flags for path, flags in records if ".corrupt-" in path]

        with patch.object(os, "O_BINARY", FLAG, create=True), patch.object(os, "open", spy):
            start = len(seen)
            self.engine.status("s1")
            status_flags = ledger_flags(seen[start:])
            start = len(seen)
            self.engine.doctor()
            doctor_flags = ledger_flags(seen[start:])
            good = self.engine.path.read_bytes()
            damaged = good + b'1,2,3,"torn'
            self.engine.path.write_bytes(damaged)
            start = len(seen)
            report = self.engine.doctor(repair=True)
            repair_records = seen[start:]
        self.assertTrue(report["repaired"])
        self.assertTrue(status_flags and all(flags & FLAG for flags in status_flags),
                        "_load (status) did not request O_BINARY: %r" % (status_flags,))
        self.assertTrue(doctor_flags and all(flags & FLAG for flags in doctor_flags),
                        "_ledger_bytes (doctor) did not request O_BINARY: %r" % (doctor_flags,))
        repair_backup_flags = backup_flags(repair_records)
        self.assertTrue(repair_backup_flags and all(flags & FLAG for flags in repair_backup_flags),
                        "_write_backup (doctor --repair) did not request O_BINARY: %r" % (repair_backup_flags,))


class TrackedDamagedLedger(ControllerCase):
    """CL-010 (doctor reads the committed copy in memory) and CL-012 (a restore command that works anywhere)."""

    def setUp(self):
        super().setUp()
        self.root = self.repo("checkout with spaces")
        engine = Engine(self.root, "u1")
        engine.set_enabled("sA", True)
        self.path = engine.path
        git(self.root, "add", "-f", "model-perf")
        git(self.root, "commit", "-q", "-m", "ledger")
        self.good = self.path.read_bytes()
        self.path.write_bytes(self.good + b'1,2,3,"torn')

    def test_read_only_doctor_needs_no_temporary_file(self):
        with patch("tempfile.TemporaryFile", side_effect=OSError("no usable temporary directory")):
            report = Engine(self.root, "u1").doctor()
        self.assertTrue(report["git_tracked"])
        self.assertTrue(report["head_copy_valid"])
        self.assertIn("restore_command", report)

    def test_a_committed_copy_that_is_unparseable_is_reported_as_not_valid_without_a_temporary_file(self):
        git(self.root, "commit", "-q", "-a", "-m", "damaged")
        with patch("tempfile.TemporaryFile", side_effect=OSError("no usable temporary directory")):
            report = Engine(self.root, "u1").doctor()
        self.assertTrue(report["git_tracked"])
        self.assertFalse(report["head_copy_valid"])

    def assert_restores_head(self, command, staged):
        outside = self.base / "elsewhere"
        outside.mkdir()
        done = subprocess.run(_hostcase.split(command), cwd=outside, capture_output=True, text=True,
                              env=dict(os.environ, **GIT_ENV))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.path.read_bytes(), self.good)
        self.assertEqual(git(self.root, "ls-files", "-s", "--", str(self.path)), staged)
        self.assertEqual(_hostcase.split(command), ["git", "-C", str(self.root), "restore", "--source=HEAD",
                                               "--worktree", "--", "model-perf/u1-model-perf.csv"])

    def stage_distinct_copy(self):
        self.path.write_bytes(b"staged, not committed\n")
        git(self.root, "add", "-f", str(self.path))
        self.path.write_bytes(b"damaged worktree header\n")
        return git(self.root, "ls-files", "-s", "--", str(self.path))

    def test_the_restore_command_works_from_any_directory(self):
        staged = self.stage_distinct_copy()
        report = Engine(self.root, "u1").doctor()
        self.assertTrue(report["head_copy_valid"])
        self.assert_restores_head(report["restore_command"], staged)

    def test_the_restore_hint_in_the_off_refusal_is_root_anchored_too(self):
        staged = self.stage_distinct_copy()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 1)
        self.assert_restores_head(done.stderr.split("restore it with `", 1)[1].split("`", 1)[0], staged)


class WindowsQuoting(ControllerCase):
    """CL-011: the printed doctor command uses the hook's quoting rule on Windows."""

    def command_for(self, name):
        root = self.base / name
        root.mkdir()
        engine = Engine(root, "u1")
        with patch.object(sys, "platform", "win32"):
            return engine.doctor_command()

    def test_dollar_backtick_percent_and_quote_in_the_root_give_the_placeholder(self):
        for name in ("p$x", "b`t", "pc%x"):
            with self.subTest(root=name):
                command = self.command_for(name)
                self.assertIn("--root \"<path>\" --user u1", command)

    def test_a_plain_windows_root_is_double_quoted(self):
        command = self.command_for("plain dir")
        self.assertIn('--root "%s" --user u1' % (self.base / "plain dir"), command)

    def test_relocate_command_on_windows_uses_the_request_file_form(self):
        root = self.base / "plain dir"
        root.mkdir()
        engine = Engine(root, "u1")
        for bound in (r"C:\old\proj", r"C:\old\%proj", "/old/proj"):
            with self.subTest(bound=bound):
                with patch.object(sys, "platform", "win32"):
                    command = engine._relocate_command(bound)
                self.assertIn("relocate <request.json>", command)
                self.assertNotIn("--json", command)


if __name__ == "__main__":
    unittest.main()


# ---- batch 4 (ladder rung C2 pass 1) ----

class LaunchRowRevertHistory(ControllerCase):
    """P2a-C2R1-01: a launch row can change a non-current family's id; the revert history must read it."""

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def medium(self, opus, steps, **extra):
        models = dict(CLAUDE_MODELS, sonnet="s1", opus=opus)
        return self.engine.prepare("s1", "claude", "executor", "medium", models, steps, **extra)

    def moved_opus_by_a_launch_only(self):
        self.assertEqual(self.medium("o1", [3])["family"], "sonnet")
        launched = self.medium("o2", [3])
        self.assertEqual(launched["family"], "sonnet")
        self.assertNotEqual(launched.get("reason"), "model_version_changed")

    def test_a_flip_back_to_an_opus_id_that_only_a_launch_row_replaced_is_refused(self):
        self.moved_opus_by_a_launch_only()
        before = self.engine.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "model revert refused: this track already moved from o1 to o2"):
            self.medium("o1", [4])
        self.assertEqual(self.engine.path.read_bytes(), before, "a refusal writes nothing")

    def test_allow_model_revert_permits_that_flip_back(self):
        self.moved_opus_by_a_launch_only()
        again = self.medium("o1", [4], allow_model_revert=True)
        self.assertEqual(again["models"]["opus"], "o1")

    def test_a_forward_launch_only_change_is_still_accepted(self):
        self.moved_opus_by_a_launch_only()
        forward = self.medium("o3", [4])
        self.assertEqual((forward["reason"], forward["family"]), ("capability_fallback", "opus"))
        self.assertEqual(forward["models"]["opus"], "o3")


def datetime_from(text):
    from datetime import datetime
    return datetime.fromisoformat(text)


class ReceiptCommandCarriesSince(ControllerCase):
    """P1-C2R1-02 (template part): a Codex receipt looks only at today and yesterday unless told where to start, so the
    printed command carries `--since` one day before the run's launch (the dispatch guard prints the same form)."""

    LAUNCHED = "2026-12-04T10:20:30.123456+00:00"
    SINCE = "--since 2026-12-03T10:20:30Z"
    PLACEHOLDER = "--since <launch timestamp minus one day, ISO 8601 UTC with Z>"

    def setUp(self):
        super().setUp()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.engine = Engine(self.root, "u1")
        self.engine.set_enabled("s1", True)

    def prepare(self, platform="codex"):
        models = CODEX_MODELS if platform == "codex" else CLAUDE_MODELS
        with patch.object(performance, "_now", return_value=self.LAUNCHED):
            return self.engine.prepare("s1", platform, "executor", "low", models, list(range(6)))

    def test_prepare_prints_the_since_one_day_before_the_launch_row(self):
        run = self.prepare()
        self.assertTrue(run["receipt_command"].endswith("--task-name /root/ox_%s %s" % (run["run_id"][:12], self.SINCE)),
                        run["receipt_command"])
        self.assertNotIn("[", run["receipt_command"])
        self.assertNotIn("_<label>", run["receipt_command"])

    def test_the_assess_refusal_for_a_known_run_prints_it_too(self):
        run = self.prepare()
        with self.assertRaises(ValueError) as caught:
            self.engine.assess(run["run_id"], 4, "m", "e", verified=True, session="s1")
        self.assertIn("/root/ox_%s %s" % (run["run_id"][:12], self.SINCE), str(caught.exception))
        self.assertNotIn("[_<label>]", str(caught.exception))

    def test_cross_session_refusal_looks_up_the_run_in_its_launch_session(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                run = self.prepare(host)
                with self.assertRaises(ValueError) as caught:
                    self.engine.assess(run["run_id"], 4, verified=True, session="s2")
                flag = "--session-id" if host == "claude" else "--parent-thread"
                self.assertIn(flag + " s1", str(caught.exception))
                self.assertIn(run["run_id"] if host == "claude" else run["run_id"][:12], str(caught.exception))
                self.assertNotIn(flag + " s2", str(caught.exception))

    def test_a_command_without_a_known_launch_names_the_form_to_fill_in(self):
        on = self.ok(self.root, "u1", "s9", "on", "--platform", "codex")
        self.assertTrue(on["receipt_command"].endswith("--task-name /root/ox_<run_id first 12> " + self.PLACEHOLDER),
                        on["receipt_command"])
        done = self.cli(self.root, "u1", "s9", "assess", request=dict(run_id="0" * 32, score=3, verified=False))
        self.assertIn("/root/ox_<run_id first 12> " + self.PLACEHOLDER, done.stderr)
        self.assertNotIn("[_<label>]", done.stderr)

    def test_the_claude_command_has_no_since(self):
        run = self.prepare("claude")
        self.assertNotIn("--since", run["receipt_command"])

    def test_the_printed_command_finds_a_rollout_older_than_the_default_window(self):
        run = self.prepare()
        launched = datetime_from(self.LAUNCHED)
        sessions = self.base / "sessions"
        day = sessions / launched.strftime("%Y/%m/%d")
        day.mkdir(parents=True)
        meta = {"type": "session_meta", "payload": {"id": "child-1", "forked_from_id": None, "source": {
            "subagent": {"thread_spawn": {"parent_thread_id": "s1", "agent_path": "/root/ox_" + run["run_id"][:12]}}},
            "timestamp": self.LAUNCHED}}
        (day / "rollout-x.jsonl").write_text(json.dumps(meta) + "\n", encoding="utf-8")
        words = _hostcase.split(run["receipt_command"])
        done = subprocess.run(words + ["--sessions-dir", str(sessions), "--now", "2026-12-07T12:00:00Z"],
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 2, done.stderr)  # 2 is not_found


class LenientOffReadsValidatedRowsOnly(DamagedLedgerCase):
    """P2b-C2R1-01 / P2b-C2R1-02: `off` takes the session's state from rows that validate, so a last row that does
    not validate cannot make an `on` session look off; a huge sequence number does not crash it."""

    def invalid_off_row(self, trailing_newline):
        records = read_records(self.path)
        row = list(records[2])  # sA's on row
        row[1] = str(len(records))
        row[2] = "not-a-time"
        row[-1] = row[-1].replace('"enabled":true', '"enabled":false')
        self.assertIn('"enabled":false', row[-1])
        out = io.StringIO(newline="")
        csv.writer(out).writerow(row)
        text = out.getvalue().encode("utf-8")
        self.path.write_bytes(self.good + (text if trailing_newline else text.rstrip(b"\r\n")))

    def check_bad_on_row_after_an_off_prefix_with_guard(self):
        self.ok(self.root, "u1", "sA", "off")
        prefix = self.path.read_bytes()
        self.ok(self.root, "u1", "sA", "on")
        self.ok(self.root, "u1", "sA", "prepare", request=self.prepare_request())
        valid_on = self.path.read_bytes()
        records = read_records(self.path)
        self.assertEqual(records[-2][3], "session")
        records[-2][1] = "bad-sequence"
        write_records(self.path, records)
        damaged = self.path.read_bytes()
        self.assertTrue(damaged.startswith(prefix))
        env = {k: v for k, v in self.env.items() if not k.startswith(("OPTIMAX_", "CODEX_", "CLAUDE_"))}
        env.update(OPTIMAX_USER="u1", OPTIMAX_PREFS_PATH=str(self.base / "prefs.json"))
        guard = [sys.executable, "-I", "-B", str(SCRIPT.with_name("dispatch_guard.py"))]

        def run_guard(event, **fields):
            payload = dict(fields, cwd=str(self.root), session_id="sA", hook_event_name=event)
            done = subprocess.run(guard, input=json.dumps(payload), text=True, capture_output=True,
                                  env=env, timeout=30)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return done.stdout

        def dispatch():
            return run_guard("PreToolUse", tool_name="Agent", tool_input={"prompt": "do the work",
                             "subagent_type": "general-purpose", "model": "haiku"})

        # Check hook delivery with an on ledger independent of how the guard handles a bad row.
        self.path.write_bytes(valid_on)
        self.assertEqual(json.loads(dispatch())["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(json.loads(run_guard("Stop", stop_hook_active=False))["decision"], "block")
        self.path.write_bytes(damaged)
        result = self.ok(self.root, "u1", "sA", "off", env=env)
        self.assertFalse(result["ledger_damaged"], "the bad on row must be removed even without a state change")
        self.assertFalse(result["changed"])
        self.assertTrue(result["ledger_repaired"])
        backup = Path(result["ledger_backup"])
        self.assertEqual(backup.read_bytes(), damaged)
        self.assertEqual(self.path.read_bytes(), prefix)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertEqual(dispatch(), "")
        self.assertEqual(run_guard("Stop", stop_hook_active=False), "")
        mtime = self.path.stat().st_mtime_ns
        repeat = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(repeat["session_state"], "off")
        self.assertEqual(self.path.read_bytes(), prefix)
        self.assertEqual(self.path.stat().st_mtime_ns, mtime)
        self.assertEqual(list(self.path.parent.glob("*.corrupt-*")), [backup])
        self.assertFalse(Path(env["OPTIMAX_PREFS_PATH"]).exists())
        backup.unlink()

    def test_off_repairs_damage_after_a_validated_prefix(self):
        with self.subTest(damage="bad on row after off"):
            self.check_bad_on_row_after_an_off_prefix_with_guard()
        self.path.write_bytes(self.good)
        self.invalid_off_row(trailing_newline=False)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["session_state"], result["changed"]), ("off", True))
        backups = [name for name in os.listdir(self.root / "model-perf") if ".corrupt-" in name]
        self.assertEqual([(self.root / "model-perf" / name).read_bytes() for name in backups], [damaged])
        repaired = self.cli(self.root, "u1", "sA", "doctor", "--repair")
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertEqual(self.ok(self.root, "u1", "sB", "status")["session_state"], "on")

    def test_an_invalid_terminated_last_row_that_says_off_is_cut_and_the_off_survives_repair(self):
        self.invalid_off_row(trailing_newline=True)
        damaged = self.path.read_bytes()
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["session_state"], result["changed"]), ("off", True))
        backups = [name for name in os.listdir(self.root / "model-perf") if ".corrupt-" in name]
        self.assertEqual([(self.root / "model-perf" / name).read_bytes() for name in backups], [damaged])
        after = self.path.read_bytes()
        self.assertEqual(self.cli(self.root, "u1", "sA", "off").returncode, 0)
        self.assertEqual(self.path.read_bytes(), after, "the second off writes nothing")
        self.assertEqual(self.cli(self.root, "u1", "sA", "doctor", "--repair").returncode, 0)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_a_5000_digit_sequence_does_not_crash_off(self):
        records = read_records(self.path)
        records[3][1] = "7" * 5000
        write_records(self.path, records)
        self.break_session_row(sequence=2, value='"yes"')  # the ledger no longer validates: the lenient path
        done = self.cli(self.root, "u1", "sA", "off")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["session_state"], "off")


class BomDoctorHint(DamagedLedgerCase):
    """P2b-C2R1-03: a ledger whose only fault is a byte order mark is told what --repair really does (keeps every
    row), not that it discards 0 rows written after some damage."""

    def test_the_hint_is_the_byte_order_mark_text_alone(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + self.good)
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual(report["hint"], performance._BOM_HINT)
        self.assertEqual(report["repair"]["note"], performance._BOM_HINT)
        for text in (report["hint"], report["repair"]["note"]):
            self.assertNotIn("discards the other", text)
            self.assertNotIn("written after the damage", text)


class BomWithTheSessionAlreadyOff(DamagedLedgerCase):
    """P2b-C3R1-03: the hint says `off` drops a byte order mark, so it does so even when the session is already off."""

    def setUp(self):
        super().setUp()
        Engine(self.root, "u1").set_enabled("sA", False)
        self.clean = self.path.read_bytes()
        self.path.write_bytes(b"\xef\xbb\xbf" + self.clean)

    def test_off_drops_the_mark_keeps_every_row_and_status_then_loads(self):
        self.assertEqual(self.cli(self.root, "u1", "sA", "status").returncode, 1)
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(result["session_state"], "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertEqual(self.path.read_bytes(), self.clean, "no row is added or lost")
        backups = list((self.root / "model-perf").glob("*.corrupt-*"))
        self.assertEqual([item.read_bytes() for item in backups], [b"\xef\xbb\xbf" + self.clean])
        self.assertEqual(result["ledger_backup"], str(backups[0]))
        self.assertIn("byte order mark", result["hint"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_a_second_off_changes_nothing(self):
        self.ok(self.root, "u1", "sA", "off")
        self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(self.path.read_bytes(), self.clean)
        self.assertEqual(len(list((self.root / "model-perf").glob("*.corrupt-*"))), 1)


class LenientOffWording(DamagedLedgerCase):
    """P2b-C2R1-04: `off` on a ledger whose only fault is a byte order mark (or an empty file) cuts nothing, so it says
    nothing about a cut and does not call the repaired ledger damaged; a real cut still does."""

    def test_a_byte_order_mark_only_is_dropped_and_not_called_a_cut(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + self.good)
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertEqual(result["session_state"], "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertNotIn("could not be read past", result["hint"])
        self.assertNotIn("other commands still fail", result["hint"])
        self.assertIn("byte order mark", result["hint"])
        self.assertIn(Path(result["ledger_backup"]).name, result["hint"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])

    def test_an_empty_ledger_is_started_over_without_a_cut_claim(self):
        self.path.write_bytes(b"  \r\n")
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertNotIn("could not be read past", result["hint"])
        self.assertIn("started over", result["hint"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")

    def test_a_csv_cut_says_which_row_was_removed_and_leaves_a_healthy_ledger(self):
        self.path.write_bytes(self.good[:-40])
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertIn("Row %d" % (len(read_records_good(self.good)) - 1), result["hint"])
        self.assertIn(Path(result["ledger_backup"]).name, result["hint"])
        self.assertTrue(self.ok(self.root, "u1", "sA", "doctor")["healthy"])

    def test_damage_that_stays_is_still_reported_as_damaged(self):
        records = read_records(self.path)
        records[1][2] = "not-a-time"  # the first row: nothing valid to cut back to
        write_records(self.path, records)
        self.assertIs(self.ok(self.root, "u1", "sA", "off")["ledger_damaged"], True)

    def test_damage_that_off_cuts_away_is_not_reported_as_damaged(self):
        self.break_session_row(sequence=3)
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertNotIn("could not be read past", result["hint"])
        self.assertNotIn("other commands still fail", result["hint"])
        self.assertIn("Row 3", result["hint"])
        self.assertIn(Path(result["ledger_backup"]).name, result["hint"])

    def test_a_byte_order_mark_with_damage_behind_it_is_cut_and_claims_no_csv_failure(self):
        self.break_session_row(sequence=3)
        self.path.write_bytes(b"\xef\xbb\xbf" + self.path.read_bytes())
        result = self.ok(self.root, "u1", "sA", "off")
        self.assertIs(result["ledger_damaged"], False)
        self.assertNotIn("could not be read past", result["hint"])
        self.assertIn(Path(result["ledger_backup"]).name, result["hint"])
        self.assertEqual(self.ok(self.root, "u1", "sA", "status")["session_state"], "off")


class UserSpellingWithDamage(DamagedLedgerCase):
    """P2b-C2R1-05: a ledger recorded for `U1`, read as `u1`, that is also damaged further down must not be called
    healthy: the checks go on under the owner's spelling and the damage is named with the owner."""

    def setUp(self):
        super().setUp()
        records = read_records(self.path)
        for row in records[1:]:
            row[4] = "U1"
            row[-1] = row[-1].replace('"user_id":"u1"', '"user_id":"U1"')
        records[3][2] = "not-a-time"  # sB's on row (sequence 3)
        write_records(self.path, records)

    def test_status_names_the_damage_and_the_owner_not_nothing_is_wrong(self):
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("sequence 3", done.stderr)
        self.assertIn("line 4", done.stderr)
        self.assertIn("rerun with --user U1", done.stderr)
        self.assertNotIn("Nothing is wrong", done.stderr)
        self.assertNotIn("ledger holds user U1, not u1", done.stderr.split("sequence 3")[0])

    def test_doctor_reports_the_damage_row_and_still_names_the_owner(self):
        invalid_time = self.path.read_bytes()
        invalid_utf8 = invalid_time.replace(b"not-a-time", b"2026-12-04T10:00:00+00:00").replace(b"sB", b"s\xff")
        for damaged in (invalid_time, invalid_utf8):
            with self.subTest(utf8=damaged == invalid_utf8):
                self.path.write_bytes(damaged)
                report = self.ok(self.root, "u1", "sA", "doctor")
                self.assertFalse(report["healthy"])
                self.assertEqual(report["first_bad"]["sequence"], 3)
                self.assertEqual(report["ledger_user"], "U1")
                self.assertIn("rerun with --user U1", report["hint"])
                self.assertNotIn("Nothing is wrong", report["hint"])
                if damaged == invalid_utf8:
                    self.assertEqual(report["first_bad"]["reason"], "invalid UTF-8 bytes")

    def test_doctor_under_the_owner_spelling_reports_the_same_damage(self):
        self.path.rename(self.path.with_name("U1-model-perf.csv"))
        report = self.ok(self.root, "U1", "sA", "doctor")
        self.assertEqual(report["first_bad"]["sequence"], 3)
        self.assertNotIn("ledger_user", report)

    def test_a_ledger_that_is_only_spelled_differently_still_gets_the_plain_remedy(self):
        write_records(self.path, [row if i != 3 else row[:2] + ["2026-12-04T10:00:00+00:00"] + row[3:]
                                  for i, row in enumerate(read_records(self.path))])
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertIn("Nothing is wrong with the file: rerun with --user U1", done.stderr)
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertIn("Nothing is wrong with the file: rerun with --user U1", report["hint"])


class MixedUserSpelling(DamagedLedgerCase):
    """P2b-C3R1-02: the metadata row holds `U1` and a later row holds `u1`, read as `u1`: the owner check does not
    recurse; the file is reported damaged at row 2 (the first row whose spelling is not the owner's)."""

    def setUp(self):
        super().setUp()
        records = read_records(self.path)
        records[1][4] = "U1"
        records[1][-1] = records[1][-1].replace('"user_id":"u1"', '"user_id":"U1"')
        write_records(self.path, records)

    def test_doctor_reports_row_two_instead_of_recursing(self):
        done = self.cli(self.root, "u1", "sA", "doctor")
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertFalse(report["healthy"])
        self.assertEqual(report["first_bad"]["sequence"], 2)
        self.assertNotIn("recursion", done.stdout)

    def test_status_and_off_name_the_damage_not_a_recursion_error(self):
        for arguments in (("status",), ("off",)):
            with self.subTest(command=arguments[0]):
                done = self.cli(self.root, "u1", "sA", *arguments)
                self.assertNotIn("recursion", done.stderr + done.stdout)
                if arguments == ("status",):
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("sequence 2", done.stderr)

    def test_doctor_under_the_other_spelling_also_reports_row_two(self):
        self.path.rename(self.path.with_name("U1-model-perf.csv"))
        done = self.cli(self.root, "U1", "sA", "doctor")
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        self.assertFalse(report["healthy"])
        self.assertEqual(report["first_bad"]["sequence"], 2)


class MultiLineRowDamageLine(DamagedLedgerCase):
    """P2b-C2R1-06: a damaged row that spans several lines is reported at the line it starts on, like an
    unparseable one."""

    def setUp(self):
        super().setUp()
        records = read_records(self.path)
        records[3][2] = "not\na-time"  # sB's on row (sequence 3): starts on line 4, ends on line 5
        write_records(self.path, records)

    def test_status_names_the_start_line(self):
        done = self.cli(self.root, "u1", "sA", "status")
        self.assertEqual(done.returncode, 1)
        self.assertIn("sequence 3", done.stderr)
        self.assertRegex(done.stderr, r"sequence 3, line 4\)")

    def test_doctor_names_the_start_line(self):
        report = self.ok(self.root, "u1", "sA", "doctor")
        self.assertEqual((report["first_bad"]["sequence"], report["first_bad"]["line"]), (3, 4))

    def test_the_first_row_of_a_ledger_starts_on_line_two(self):
        records = read_records(self.path)
        records[1][2] = "not\na-time"
        write_records(self.path, records)
        self.assertEqual(self.ok(self.root, "u1", "sA", "doctor")["first_bad"]["line"], 2)
        self.assertRegex(self.cli(self.root, "u1", "sA", "status").stderr, r"sequence 1, line 2\)")


class TildeCodexHomeTrustTests(ControllerCase):
    """PXa-5: a literal CODEX_HOME=~/.codex-alt names the same config stack and activation expand."""

    def setUp(self):
        super().setUp()
        self.alt = self.home / ".codex-alt"
        self.alt.mkdir()
        (self.alt / "config.toml").write_text(
            '[hooks.state."optimax@optimax-local:hooks/hooks.json:pre_tool_use:0:0"]\ntrusted_hash = "sha256:1"\n',
            encoding="utf-8")
        self.script = self.base / "elsewhere" / "performance.py"

    def test_a_tilde_codex_home_reads_the_same_config_as_its_absolute_spelling(self):
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            tilde = performance.codex_guard_trust({"CODEX_HOME": "~/.codex-alt"}, script=self.script)
            absolute = performance.codex_guard_trust({"CODEX_HOME": str(self.alt)}, script=self.script)
        self.assertEqual(tilde["guard_trust"], "unverified")
        self.assertEqual(tilde["guard_trust"], absolute["guard_trust"])
        self.assertEqual(tilde["hooks_trust"], absolute["hooks_trust"])

    def test_a_missing_tilde_codex_home_is_untrusted_not_unknown(self):
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            result = performance.codex_guard_trust({"CODEX_HOME": "~/.codex-missing"}, script=self.script)
        self.assertEqual(result["guard_trust"], "untrusted")


class NoHelperIdHelpTextTests(ControllerCase):
    """CO-CARRY: --no-helper-id help must keep the Claude-vs-Codex distinction, not the blanket claim."""

    def test_no_helper_id_help_distinguishes_claude_from_codex(self):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--help"],
                              capture_output=True, text=True, timeout=60, env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        folded = " ".join(done.stdout.split())
        self.assertIn("on Claude Code it records no agent ID to match", folded)
        self.assertIn("cannot block by ID", folded)
        self.assertIn("on Codex a root token message can still be denied", folded)
        self.assertNotIn("cannot block follow-ups by ID", folded)

    def test_help_docstring_qualifies_replay_for_v7_ledgers(self):
        # F-P1-2: the --help docstring must not claim 0.7.4/0.7.5 replay every
        # 0.7.6 ledger identically. Adoption runs through v7, and a ledger that
        # adopted v7 or starts on v7 cannot be read by versions before 0.7.6.
        folded = " ".join(performance.__doc__.split())
        self.assertIn("v5-to-v6-to-v7", folded)
        self.assertIn("versions before 0.7.6 cannot read a ledger", folded)
        self.assertIn("adds no stored ledger key", folded)
        # Any identical-replay claim must be qualified before it is made: the
        # qualifier precedes the claim, and the unqualified form is gone.
        self.assertNotIn("replay its ledgers identically. The controller",
                         folded)
        self.assertIn("has not adopted v7 and does not start on v7", folded)
        self.assertLess(folded.index("has not adopted v7 and does not start on v7"),
                        folded.index("replay its ledgers identically"))
        # r2emx/F-C3-1: the identical-replay claim is also qualified for
        # cross-OS root histories (calculator.md's own-syntax limit): a
        # 0.7.4/0.7.5 reader rejects a ledger recorded at a root in the
        # other system's syntax before any relocation row, so the --help
        # text must not promise identical replay for such ledgers.
        self.assertIn("whose recorded roots are in the reading host's own path syntax",
                      folded)
        self.assertLess(
            folded.index("whose recorded roots are in the reading host's own path syntax"),
            folded.index("replay its ledgers identically"))

    def test_calculator_says_a_fresh_076_ledger_starts_on_v7(self):
        # oh/F-P1-2: _initialize writes policy_version v7 into every new ledger, so a
        # ledger created by 0.7.6 starts on v7 (with no adoption row) and is unreadable
        # before 0.7.6. calculator.md must say so, not only name adoption ledgers, and
        # the :61 replay promise must exclude start-on-v7 ledgers as well as adopted ones.
        text = (Path(__file__).resolve().parents[1]
                / "skills/optimax/references/calculator.md").read_text(encoding="utf-8")
        folded = " ".join(text.split())
        self.assertIn("created by 0.7.6", folded)
        self.assertIn("starts on v7", folded)
        self.assertIn("versions before 0.7.6 cannot read a ledger that contains "
                      "the v6 to v7 adoption", folded)
        self.assertIn("have not adopted v7 and do not start on v7", folded)
