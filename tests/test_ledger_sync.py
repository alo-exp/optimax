"""Ledger git sync, repository binding and main-wins reconcile, using real temporary git repositories."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import ast
import csv
import io
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
sys.path.insert(0, str(SCRIPTS))
import activation  # noqa: E402
import performance  # noqa: E402
from performance import Engine  # noqa: E402

MODELS = {"terra": "terra-v1", "sol": "sol-v1"}
CLAUDE_MODELS = {"haiku": "haiku-v1", "sonnet": "sonnet-v1", "opus": "opus-v1", "fable": "fable-v1"}
USER = "actual-user"
LEDGER = "model-perf/%s-model-perf.csv" % USER
OLD_READER_COMMIT = "bf4df04"
TEAM = ".optimax/team.json"
TEAM_SYNC_ON = '{"schema": 1, "sync": "on"}\n'
REPOSITORY = Path(__file__).resolve().parents[1]


def git(cwd, *args, check=True):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), result.stderr))
    return result


def rows_of(text):
    return list(csv.DictReader(io.StringIO(text)))


@unittest.skipUnless(shutil.which("git"), "requires git")
class LedgerSyncTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        (self.base / "home").mkdir()
        self.environment = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.base / "home"),
            # Windows Path.home() (performance._locked_windows) reads USERPROFILE, never HOME.
            "USERPROFILE": str(self.base / "home"),
            "GIT_CONFIG_GLOBAL": str(self.base / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Optimax Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Optimax Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "OPTIMAX_PREFS_PATH": str(self.base / "home" / "prefs.json"),
        }
        self._expected_systemroot = os.environ.get("SYSTEMROOT")
        if self._expected_systemroot is not None:
            # clear=True below would otherwise drop SYSTEMROOT for git/child processes on Windows.
            self.environment["SYSTEMROOT"] = self._expected_systemroot
        patcher = patch.dict(os.environ, self.environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.temporary.cleanup)
        (self.base / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n", encoding="utf-8")
        self.origin = self.base / "origin.git"
        git(self.base, "init", "-q", "--bare", str(self.origin))
        seed = self.base / "seed"
        git(self.base, "clone", "-q", str(self.origin), str(seed))
        (seed / "README.md").write_text("project\n", encoding="utf-8")
        # Since 0.6.0 sync is enabled per project only, by this committed team setting.
        (seed / ".optimax").mkdir()
        (seed / TEAM).write_text(TEAM_SYNC_ON, encoding="utf-8")
        git(seed, "add", "README.md", TEAM)
        git(seed, "commit", "-q", "-m", "seed")
        git(seed, "push", "-q", "origin", "HEAD:refs/heads/main")
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        self.sleeps = []

    # ---------------------------------------------------------------- helpers

    def clone(self, name, branch):
        path = self.base / name
        git(self.base, "clone", "-q", str(self.origin), str(path))
        if branch != "main":
            git(path, "checkout", "-q", "-b", branch)
        return path

    def work(self, engine, session, platform="codex", tier="low", pairs=1, verified=True, label="x"):
        engine.set_enabled(session, True)
        models = MODELS if platform == "codex" else CLAUDE_MODELS
        steps = list(range(6)) if platform == "codex" else list(range(6))
        runs = []
        for index in range(pairs):
            run = engine.prepare(session, platform, "executor", tier, models, steps)
            engine.assess(run["run_id"], 4, run["model_id"], run["effort"],
                          "exec-%s-%s-%d" % (label, run["run_id"], index), verified=verified)
            runs.append(run)
        return runs

    def sync(self, engine, session, push=False):
        return engine.sync(session, push=push, sleep=self.sleeps.append)

    def head(self, path):
        return git(path, "rev-parse", "HEAD").stdout.strip()

    def ledger_text(self, path):
        return (path / LEDGER).read_text(encoding="utf-8")

    def origin_ledger(self, ref):
        return git(self.origin, "show", "%s:%s" % (ref, LEDGER)).stdout

    def merge_to_main(self, path, branch):
        """Simulate a PR merge that fast-forwards origin/main to the thread branch."""
        git(path, "push", "-q", "origin", "refs/heads/%s:refs/heads/main" % branch)

    def test_in_process_engine_uses_sandbox_home(self):
        self.assertEqual(self.environment.get("USERPROFILE"), str(self.base / "home"))
        if self._expected_systemroot is not None:
            self.assertEqual(self.environment.get("SYSTEMROOT"), self._expected_systemroot)
        self.assertEqual(Path.home(), self.base / "home")

    def test_large_valid_ledger_sync_and_doctor_ignore_damage_cap(self):
        root = self.clone("large", "thread-large")
        engine = Engine(root, USER)
        self.work(engine, "session-large")
        before = (root / LEDGER).read_bytes()
        with patch.object(performance, "_DAMAGED_LEDGER_LIMIT", 16):
            report = engine.doctor()
            self.assertTrue(report["healthy"])
            self.assertEqual((root / LEDGER).read_bytes(), before)
            self.assertEqual(self.sync(engine, "session-large")["status"], "committed")
        committed = subprocess.check_output(["git", "-C", str(root), "show", "HEAD:" + LEDGER])
        self.assertEqual(committed, before)

    def test_bounded_reader_callers_are_only_damaged_rewrites(self):
        tree = ast.parse((SCRIPTS / "performance.py").read_text(encoding="utf-8"))
        callers = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                       and call.func.attr == "_read_ledger_bytes" for call in ast.walk(node)):
                    callers.add(node.name)
        # Rewrites of damaged files must not buffer unbounded input.
        allowlist = {"_doctor": "repair only", "_lenient_off": "damaged off rewrite",
                     "_sync_merge": "conflict-marker rollback"}
        self.assertEqual(callers, set(allowlist))

    # ---------------------------------------------------------------- binding

    def test_git_tracked_ledger_binds_to_repository_not_path(self):
        first = self.clone("first", "thread-a")
        engine = Engine(first, USER)
        self.work(engine, "session-a")
        self.assertEqual(self.sync(engine, "session-a", push=True)["status"], "pushed")
        # A fresh clone at another path: the ledger is tracked, so its recorded root is accepted.
        second = self.base / "second"
        git(self.base, "clone", "-q", "-b", "thread-a", str(self.origin), str(second))
        status = Engine(second, USER).status("session-b")
        self.assertEqual(status["root"], str(second))
        self.assertEqual(rows_of(self.ledger_text(second))[0]["event_type"], "metadata")
        self.assertEqual(json.loads(rows_of(self.ledger_text(second))[0]["data"])["root"], str(first))
        # Reads never append relocation rows.
        before = self.ledger_text(second)
        Engine(second, USER).status("session-b")
        self.assertEqual(self.ledger_text(second), before)
        # Writes in the new clone keep the original metadata row unchanged.
        Engine(second, USER).set_enabled("session-b", True)
        rows = rows_of(self.ledger_text(second))
        self.assertEqual(rows[0], rows_of(before)[0])
        self.assertNotIn("relocation", [row["event_type"] for row in rows])

        # The same bytes untracked in another repository, outside git, or below the toplevel fail closed.
        untracked = self.base / "untracked"
        git(self.base, "init", "-q", str(untracked))
        (untracked / "model-perf").mkdir()
        shutil.copy(second / LEDGER, untracked / LEDGER)
        plain = self.base / "plain"
        (plain / "model-perf").mkdir(parents=True)
        shutil.copy(second / LEDGER, plain / LEDGER)
        nested_repo = self.base / "nested"
        git(self.base, "init", "-q", str(nested_repo))
        nested = nested_repo / "sub"
        (nested / "model-perf").mkdir(parents=True)
        shutil.copy(second / LEDGER, nested / LEDGER)
        git(nested_repo, "add", "-f", "sub/" + LEDGER)
        for root in (untracked, plain, nested):
            with self.subTest(root=root.name), self.assertRaisesRegex(ValueError, "binding mismatch"):
                Engine(root, USER).status("session-c")
        # An index entry alone (git add -f without a commit) never binds a copied ledger.
        git(untracked, "add", "-f", LEDGER)
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            Engine(untracked, USER).status("session-c")
        # Committed in HEAD, the same ledger is bound to that repository; another user id never binds.
        git(untracked, "commit", "-q", "-m", "ledger")
        Engine(untracked, USER).status("session-c")
        other = untracked / "model-perf" / "other-user-model-perf.csv"
        shutil.copy(untracked / LEDGER, other)
        git(untracked, "add", "-f", "model-perf/other-user-model-perf.csv")
        git(untracked, "commit", "-q", "-m", "other")
        with self.assertRaises(ValueError):
            Engine(untracked, "other-user").status("session-c")

    def test_tracked_path_does_not_bind_a_forged_or_rewritten_working_ledger(self):
        foreign = self.base / "foreign-project"
        git(self.base, "init", "-q", str(foreign))
        self.work(Engine(foreign, USER), "session-f", pairs=3, label="forged")
        first = self.clone("first", "thread-a")
        self.work(Engine(first, USER), "session-a", label="a")
        self.sync(Engine(first, USER), "session-a", push=True)
        clone = self.base / "clone"
        git(self.base, "clone", "-q", "-b", "thread-a", str(self.origin), str(clone))
        committed = self.ledger_text(clone)
        # Another project's ledger copied over the tracked path: its metadata row differs from HEAD's.
        shutil.copy(foreign / LEDGER, clone / LEDGER)
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            Engine(clone, USER).status("session-x")
        # Same metadata row but rewritten history: HEAD's rows are no longer a prefix.
        rows = committed.splitlines(keepends=True)
        (clone / LEDGER).write_text("".join(rows[:2]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            Engine(clone, USER).status("session-x")
        # The committed ledger plus appended rows still loads.
        (clone / LEDGER).write_text(committed, encoding="utf-8")
        Engine(clone, USER).set_enabled("session-x", True)
        Engine(clone, USER).status("session-x")
        # A ledger only in another commit or in a different repository's HEAD does not count either.
        fresh = self.clone("fresh", "thread-z")
        (fresh / "model-perf").mkdir()
        shutil.copy(clone / LEDGER, fresh / LEDGER)
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            Engine(fresh, USER).status("session-x")

    # ---------------------------------------------------------------- refusals and gate

    def test_sync_refused_on_default_protected_detached_and_when_disabled(self):
        path = self.clone("refusals", "main")
        engine = Engine(path, USER)
        self.work(engine, "session-r")
        start = self.head(path)
        result = self.sync(engine, "session-r")
        self.assertEqual((result["status"], result["reasons"], result["committed"]),
                         ("refused", ["default_branch"], False))
        for branch in ("master", "trunk", "release/2.0"):
            git(path, "checkout", "-q", "-b", branch, start)
            with self.subTest(branch=branch):
                self.assertEqual(self.sync(engine, "session-r")["reasons"], ["protected_branch"])
        git(path, "checkout", "-q", "-b", "team/feature", start)
        with patch.dict(os.environ, {"OPTIMAX_SYNC_PROTECTED": "hotfix/*, team/*"}):
            self.assertEqual(self.sync(engine, "session-r")["reasons"], ["protected_branch"])
        git(path, "checkout", "-q", "--detach", start)
        detached = self.sync(engine, "session-r")
        self.assertEqual((detached["status"], detached["reasons"], detached["branch"]),
                         ("refused", ["detached_head"], None))
        git(path, "checkout", "-q", "-b", "thread-r", start)
        for env, team, reasons in (({}, '{"schema":1,"sync":"off"}', ["sync_disabled", "team_sync_off"]),
                                   ({"OPTIMAX_SYNC": "1"}, None, ["sync_disabled", "team_modified",
                                                                  "team_sync_required"]),
                                   ({"OPTIMAX_SYNC": "0"}, TEAM_SYNC_ON, ["sync_off"]),
                                   ({"OPTIMAX_AUTOACTIVATE": "0"}, TEAM_SYNC_ON, ["kill_switch"])):
            with self.subTest(reasons=reasons), patch.dict(os.environ, env):
                (path / TEAM).write_text(team or TEAM_SYNC_ON + " ", encoding="utf-8")
                result = self.sync(engine, "session-r", push=True)
                self.assertEqual((result["status"], result["reasons"], result["committed"], result["pushed"]),
                                 ("disabled", reasons, False, False))
                self.assertEqual(engine.reconcile("session-r")["reasons"], reasons)
        (path / TEAM).write_text(TEAM_SYNC_ON, encoding="utf-8")
        for ref in ("main", "master", "trunk", "release/2.0", "team/feature", "thread-r"):
            self.assertEqual(git(path, "rev-parse", ref).stdout.strip(), start)
        self.assertEqual(git(path, "status", "--porcelain").stdout, "?? model-perf/\n")
        # The branch is enabled once the kill switches are clear.
        self.assertEqual(self.sync(engine, "session-r")["status"], "committed")

    def gate(self, path, **env):
        with patch.dict(os.environ, env):
            return performance.sync_gate(path)

    def commit_team(self, path, text=TEAM_SYNC_ON, message="team"):
        (path / ".optimax").mkdir(exist_ok=True)
        (path / TEAM).write_text(text, encoding="utf-8")
        git(path, "add", TEAM)
        git(path, "commit", "-q", "-m", message)

    def test_committed_team_json_enables_sync_and_personal_controls_cannot(self):
        path = self.clone("team", "thread-t")
        engine = Engine(path, USER)
        self.assertEqual(self.gate(path), (True, "team", []))
        status = engine.status("session-t")["activation"]
        self.assertEqual((status["sync"], status["sync_source"], status["sync_reasons"], status["team_sync"]),
                         (True, "team", ["team"], "on"))
        # team.json never enables activation, even with sync on.
        self.assertEqual((status["default"], status["source"], status["suggest"]), ("unset", None, False))
        self.assertEqual(engine.status("session-t")["session_state"], "unset")
        self.assert_no_network_for_inactive_sync(path, engine)
        self.work(engine, "session-t")
        # Team sync only matters for a session that is on: an unset or off session is refused.
        start = self.head(path)
        for session in ("session-unset", "session-off"):
            if session == "session-off":
                engine.set_enabled(session, False)
            with self.subTest(session=session):
                with patch.object(engine, "_network", wraps=engine._network) as network:
                    for result in (self.sync(engine, session, push=True), engine.reconcile(session)):
                        self.assertEqual((result["status"], result["reasons"]), ("refused", ["session_not_on"]))
                    network.assert_not_called()
        self.assertEqual(self.head(path), start)
        output = io.StringIO()
        with patch("sys.stdout", output):
            code = performance.main(["--root", str(path), "--user", USER, "--session", "session-off", "sync"])
        self.assertEqual((code, json.loads(output.getvalue())["reasons"]), (1, ["session_not_on"]))
        committed = self.sync(engine, "session-t")
        self.assertEqual((committed["status"], committed["sync_source"]), ("committed", "team"))
        self.assertEqual(committed["publication_notice"], performance.PUBLICATION_NOTICE)
        self.assertEqual(git(path, "show", "--name-only", "--format=", "HEAD").stdout.split(), [LEDGER])
        # The personal opt-out beats the team setting, and the kill switch beats both.
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="0"), (False, "sync_off", []))
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="1", OPTIMAX_AUTOACTIVATE="0"), (False, "kill_switch", []))
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="1"), (True, "team", []))
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="maybe"), (True, "team", ["invalid_env_sync"]))
        # An explicit team off equals absent; OPTIMAX_SYNC=1 cannot override it.
        self.commit_team(path, '{"schema": 1, "sync": "off", "suggest": "on"}\n')
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_sync_off"]))
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="1"),
                         (False, "sync_disabled", ["team_sync_off", "team_sync_required"]))
        git(path, "rm", "-q", TEAM)
        git(path, "commit", "-q", "-m", "no team")
        self.assertEqual(self.gate(path), (False, "sync_disabled", []))
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="1"), (False, "sync_disabled", ["team_sync_required"]))
        self.work(engine, "session-t2", label="t2")
        start = self.head(path)
        with patch.dict(os.environ, {"OPTIMAX_SYNC": "1"}):
            refused = self.sync(engine, "session-t2", push=True)
        self.assertEqual((refused["status"], refused["reasons"]),
                         ("disabled", ["sync_disabled", "team_sync_required"]))
        self.assertEqual(self.head(path), start)

    @_hostcase.needs_symlinks
    def test_uncommitted_modified_symlinked_or_invalid_team_json_is_refused(self):
        path = self.clone("local", "thread-l")
        git(path, "rm", "-q", TEAM)
        git(path, "commit", "-q", "-m", "no team")
        team = path / TEAM
        # Untracked, then staged only: an index entry never counts.
        (path / ".optimax").mkdir()
        team.write_text(TEAM_SYNC_ON, encoding="utf-8")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_not_committed"]))
        git(path, "add", TEAM)
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_not_committed"]))
        git(path, "commit", "-q", "-m", "team")
        self.assertEqual(self.gate(path), (True, "team", []))
        # A local edit, even a semantically equal one, is not what HEAD says.
        team.write_text('{"sync": "on", "schema": 1}\n', encoding="utf-8")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_modified"]))
        # Committed off, locally switched on: still off.
        self.commit_team(path, '{"schema": 1, "sync": "off"}\n')
        team.write_text(TEAM_SYNC_ON, encoding="utf-8")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_modified"]))
        git(path, "checkout", "-q", "--", TEAM)
        # Strict schema: unknown keys, other values or another schema have no effect.
        for text in ('{"schema": 1, "sync": true}', '{"schema": 1, "sync": "ON"}', '{"schema": 2, "sync": "on"}',
                     '{"schema": 1, "sync": "on", "push": "on"}', '{"schema": true, "sync": "on"}',
                     '{"sync": "on"}', '{"schema": 1}', '["schema", 1]', 'not json'):
            with self.subTest(text=text):
                self.commit_team(path, text)
                self.assertEqual(self.gate(path), (False, "sync_disabled", ["corrupt_team"]))
                self.assertIn("corrupt_team", activation.resolve(path)["reasons"])
        # A symlinked team.json, or a symlinked .optimax, is refused even when HEAD has the same bytes.
        self.commit_team(path)
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "team.json").write_text(TEAM_SYNC_ON, encoding="utf-8")
        team.unlink()
        team.symlink_to(elsewhere / "team.json")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_symlink"]))
        team.unlink()
        (path / ".optimax").rmdir()
        (path / ".optimax").symlink_to(elsewhere)
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_symlink"]))
        self.assertIn("team_symlink", activation.resolve(path)["reasons"])
        # A symbolic link committed in HEAD is refused too.
        (path / ".optimax").unlink()
        git(path, "rm", "-q", "--cached", TEAM)
        (path / ".optimax").mkdir()
        os.symlink("../elsewhere-team.json", path / TEAM)
        git(path, "add", TEAM)
        git(path, "commit", "-q", "-m", "symlink")
        (path / TEAM).unlink()
        (path / TEAM).write_text(TEAM_SYNC_ON, encoding="utf-8")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["team_symlink"]))
        # Outside git or below the toplevel the commit cannot be verified.
        plain = self.base / "plain"
        (plain / ".optimax").mkdir(parents=True)
        (plain / TEAM).write_text(TEAM_SYNC_ON, encoding="utf-8")
        self.assertEqual(self.gate(plain), (False, "sync_disabled", ["team_unverified"]))

    def test_linked_worktree_and_subdirectory_are_judged_by_their_own_checkout(self):
        primary = self.clone("primary", "thread-p")  # thread-p has the committed team setting
        git(primary, "checkout", "-q", "-b", "no-team")
        git(primary, "rm", "-q", TEAM)
        git(primary, "commit", "-q", "-m", "no team")
        git(primary, "checkout", "-q", "thread-p")
        # Primary's branch has team.json, the worktree's branch does not: the worktree never syncs.
        bare = self.base / "wt-none"
        git(primary, "worktree", "add", "-q", str(bare), "no-team")
        self.assertEqual(self.gate(primary), (True, "team", []))
        self.assertEqual(self.gate(bare), (False, "sync_disabled", []))
        resolved = activation.resolve(bare, team_check=performance.team_committed)
        self.assertEqual((resolved["sync"], resolved["team_sync"]), (False, None))
        engine = Engine(bare, USER)
        self.work(engine, "session-w")
        start = self.head(bare)
        self.assertEqual(self.sync(engine, "session-w")["reasons"], ["sync_disabled"])
        self.assertEqual(self.head(bare), start)
        # A team.json copied into the worktree but not committed on its branch is still refused.
        (bare / ".optimax").mkdir()
        (bare / TEAM).write_text(TEAM_SYNC_ON, encoding="utf-8")
        self.assertEqual(self.gate(bare), (False, "sync_disabled", ["team_not_committed"]))
        (bare / TEAM).unlink()
        # The reverse: the worktree's branch commits team.json, the primary's branch does not.
        git(primary, "checkout", "-q", "-b", "primary-off", "no-team")
        teamed = self.base / "wt-team"
        git(primary, "worktree", "add", "-q", "-b", "thread-w", str(teamed), "thread-p")
        self.assertEqual(self.gate(primary), (False, "sync_disabled", []))
        self.assertEqual(self.gate(teamed), (True, "team", []))
        worktree_engine = Engine(teamed, USER)
        self.work(worktree_engine, "session-x", label="w")
        committed = self.sync(worktree_engine, "session-x")
        self.assertEqual((committed["status"], committed["branch"]), ("committed", "thread-w"))
        # A plain subdirectory of a repository with a committed team.json is not its checkout.
        nested = primary / "nested"
        git(primary, "checkout", "-q", "thread-p")
        nested.mkdir()
        self.assertEqual(self.gate(nested), (False, "sync_disabled", []))
        (nested / ".optimax").mkdir()
        shutil.copy(primary / TEAM, nested / TEAM)
        self.assertEqual(self.gate(nested), (False, "sync_disabled", ["team_unverified"]))
        git(primary, "add", "nested/" + TEAM)
        git(primary, "commit", "-q", "-m", "nested team")
        self.assertEqual(self.gate(nested), (False, "sync_disabled", ["team_unverified"]))

    def test_sync_flag_is_refused_and_old_consent_files_are_ignored(self):
        path = self.clone("consent", "thread-c")
        engine = Engine(path, USER)
        before = sorted(str(item) for item in path.rglob("*") if ".git" not in item.parts)
        for scope in (None, "project", "user"):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "--sync was retired.*team.json"):
                engine.set_enabled("session-c", True, scope=scope, sync=True)
        self.assertEqual(sorted(str(item) for item in path.rglob("*") if ".git" not in item.parts), before)
        self.assertFalse((path / ".git" / "optimax").exists())
        output, errors = io.StringIO(), io.StringIO()
        with patch("sys.stdout", output), patch("sys.stderr", errors):
            code = performance.main(["--root", str(path), "--user", USER, "--session", "s", "on",
                                     "--scope", "project", "--sync"])
        self.assertEqual((code, output.getvalue()), (1, ""))
        self.assertIn("team.json", errors.getvalue())
        self.assertFalse((path / ".git" / "optimax").exists())
        # A 0.4.0-0.5.0 consent file is ignored and reported, never deleted, never an enabler.
        record = {"schema": 1, "user_id": USER, "sync": True, "scope": "project", "set_at": "2026-11-29T00:00:00Z",
                  "set_by": "explicit", "root": str(path)}
        engine.set_enabled("session-c", True, scope="project")
        consent = path / ".git" / "optimax" / "sync.local.json"
        consent.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.gate(path), (True, "team", ["sync_consent_ignored"]))
        git(path, "rm", "-q", TEAM)
        git(path, "commit", "-q", "-m", "no team")
        self.assertEqual(self.gate(path), (False, "sync_disabled", ["sync_consent_ignored"]))
        resolved = activation.resolve(path)
        self.assertEqual((resolved["sync"], resolved["sync_reasons"]),
                         (False, ["sync_disabled", "sync_consent_ignored"]))
        self.assertTrue(consent.exists())
        user_consent = Path(self.environment["OPTIMAX_PREFS_PATH"]).parent / "sync.json"
        user_consent.write_text(json.dumps(dict(record, scope="user")), encoding="utf-8")
        consent.unlink()
        self.assertEqual(self.gate(path, OPTIMAX_SYNC="1"),
                         (False, "sync_disabled", ["sync_consent_ignored", "team_sync_required"]))
        self.assertTrue(user_consent.exists())
        # An explicit off --scope still removes the retired file it finds.
        engine.set_enabled("session-c", True, scope="user")
        self.assertTrue(engine.set_enabled("session-c", False, scope="user")["sync_consent_cleared"])
        self.assertFalse(user_consent.exists())
        self.assertEqual(self.gate(path), (False, "sync_disabled", []))

    def test_team_json_never_enables_activation_and_the_hook_stays_read_only(self):
        path = self.clone("hooked-team", "thread-h")
        self.commit_team(path, '{"schema": 1, "suggest": "on", "sync": "on"}\n')
        resolved = activation.resolve(path, team_check=performance.team_committed)
        self.assertEqual((resolved["default"], resolved["source"], resolved["suggest"], resolved["sync"]),
                         ("unset", None, True, True))
        # The hook and activation.py's own resolve never run git, so they never claim sync is on.
        plain = activation.resolve(path)
        self.assertEqual((plain["sync"], plain["sync_reasons"]), (False, ["sync_disabled", "team_unverified"]))
        payload = {"source": "startup", "session_id": "s-1", "cwd": str(path)}
        with patch("subprocess.run", side_effect=AssertionError("spawned")), \
                patch("subprocess.Popen", side_effect=AssertionError("spawned")):
            quiet = activation.hook_output(payload, env={"CLAUDE_PROJECT_DIR": str(path)})
            self.assertNotIn("ledger sync", quiet["hookSpecificOutput"]["additionalContext"])  # Optimax not on here
            self.assertIn("suggests a standing default", quiet["hookSpecificOutput"]["additionalContext"])
            env = {"CLAUDE_PROJECT_DIR": str(path), "OPTIMAX_DEFAULT": "on", "OPTIMAX_USER": USER}
            text = activation.hook_output(payload, env=env)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(activation._TEAM_SYNC_LINE, text)
            self.assertIn("publication_notice", text)
            for opt_out in ({"OPTIMAX_SYNC": "0"}, {"OPTIMAX_AUTOACTIVATE": "0"}):
                silent = activation.hook_output(payload, env=dict(env, **opt_out))
                self.assertNotIn(activation._TEAM_SYNC_LINE, json.dumps(silent))

    # ---------------------------------------------------------------- committing

    def test_commits_exactly_the_ledger_and_leaves_other_staged_changes(self):
        path = self.clone("exact", "thread-e")
        engine = Engine(path, USER)
        self.work(engine, "session-e")
        (path / "other.txt").write_text("staged\n", encoding="utf-8")
        git(path, "add", "other.txt")
        (path / "README.md").write_text("unstaged edit\n", encoding="utf-8")
        start = self.head(path)
        first = self.sync(engine, "session-e")
        self.assertEqual((first["status"], first["committed"], first["branch"]), ("committed", True, "thread-e"))
        self.assertEqual(first["publication_notice"], performance.PUBLICATION_NOTICE)
        self.assertIn("user id, session ids", first["publication_notice"])
        self.assertEqual(first["commit"], self.head(path))
        self.assertEqual(git(path, "rev-parse", "HEAD~1").stdout.strip(), start)
        self.assertEqual(git(path, "show", "--name-only", "--format=%s", "HEAD").stdout.split(),
                         performance.SYNC_COMMIT_MESSAGE.split() + [LEDGER])
        self.assertEqual(git(path, "diff", "--cached", "--name-only").stdout.split(), ["other.txt"])
        self.assertEqual(git(path, "diff", "--name-only").stdout.split(), ["README.md"])
        again = self.sync(engine, "session-e")
        self.assertEqual((again["status"], again["committed"], again["reasons"]),
                         ("nothing_to_commit", False, ["nothing_to_commit"]))
        self.assertNotIn("publication_notice", again)
        # A gitignored ledger is still added with -f; only that path.
        (path / ".gitignore").write_text("model-perf/\n", encoding="utf-8")
        self.work(engine, "session-e2", label="second")
        self.assertTrue(self.sync(engine, "session-e2")["committed"])
        self.assertEqual(git(path, "show", "--name-only", "--format=", "HEAD").stdout.split(), [LEDGER])
        self.assertEqual(git(path, "diff", "--cached", "--name-only").stdout.split(), ["other.txt"])

    def test_invalid_ledger_is_refused_without_a_commit(self):
        path = self.clone("invalid", "thread-i")
        engine = Engine(path, USER)
        self.work(engine, "session-i")
        (path / LEDGER).write_text("not,a,ledger\n", encoding="utf-8")
        start = self.head(path)
        result = self.sync(engine, "session-i")
        self.assertEqual((result["status"], result["reasons"]), ("refused", ["ledger_invalid"]))
        self.assertEqual(self.head(path), start)
        self.assertEqual(git(path, "diff", "--cached", "--name-only").stdout, "")

    def test_sync_commit_field_does_not_echo_non_commit_stdout(self):
        path = self.clone("commit-id", "thread-commit-id")
        engine = Engine(path, USER)
        self.work(engine, "session")
        real_git = performance._git

        def run(root, *args, **kwargs):
            if args == ("rev-parse", "HEAD"):
                return performance._GitResult(0, b"token-secret-xyz", "")
            return real_git(root, *args, **kwargs)

        with patch.object(performance, "_git", side_effect=run):
            result = self.sync(engine, "session")
        self.assertEqual(result["status"], "committed")
        self.assertIsNone(result["commit"])

    def test_git_toplevel_mismatch_does_not_echo_stdout(self):
        wrong = self.base / "token-secret-xyz"
        wrong.mkdir()
        engine = Engine(self.base, USER)
        with patch.object(performance, "_git", return_value=performance._GitResult(0, os.fsencode(wrong), "")):
            _, reason, detail = engine._repository()
        self.assertEqual(reason, "root_not_git_toplevel")
        self.assertNotIn("token-secret-xyz", detail)

    def test_sync_git_failures_hide_command_output(self):
        path = self.clone("diagnostics", "thread-diagnostics")
        engine = Engine(path, USER)
        self.work(engine, "session")
        real_git = performance._git
        # Mock only the failing command. A fresh unsuccessful attempt uses the same temporary ledger.
        cases = (
            (("rev-parse", "--show-toplevel"), False, "not_git_repository"),
            (("config", "--show-scope"), False, "hooks_overridden"),
            (("-c", "core.fsmonitor=false", "ls-files"), False, "index_not_restorable"),
            (("ls-remote",), True, "default_branch_unknown"),
            (("add",), False, "add_failed"),
            (("diff", "--cached"), False, "diff_failed"),
            (("commit",), False, "commit_failed"),
            (("fetch",), True, "fetch_failed"),
            (("push",), True, "push_rejected"),
        )
        for prefix, push, reason in cases:
            with self.subTest(command=prefix):
                def run(root, *args, **kwargs):
                    if args[:len(prefix)] == prefix:
                        return performance._GitResult(3, b"stdout-token-secret-xyz", "stderr-token-secret-xyz")
                    return real_git(root, *args, **kwargs)

                with patch.object(performance, "_git", side_effect=run):
                    result = self.sync(engine, "session", push=push)
                self.assertIn(reason, result["reasons"], result)
                self.assertNotIn("token-secret-xyz", result["detail"])

    def test_hook_rejected_commit_is_reported_and_not_bypassed(self):
        path = self.clone("hooked", "thread-h")
        engine = Engine(path, USER)
        self.work(engine, "session-h")
        hook = path / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho 'ledger blocked by policy hook' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        start = self.head(path)
        result = self.sync(engine, "session-h", push=True)
        self.assertEqual((result["status"], result["reasons"], result["committed"], result["pushed"]),
                         ("commit_failed", ["commit_failed"], False, False))
        self.assertEqual(result["detail"], "<redacted>")
        self.assertEqual(self.head(path), start)
        self.assertEqual(git(self.origin, "branch", "--list", "thread-h").stdout, "")
        output = io.StringIO()
        with patch("sys.stdout", output):
            code = performance.main(["--root", str(path), "--user", USER, "--session", "session-h", "sync"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue())["status"], "commit_failed")

    # ---------------------------------------------------------------- pushing

    def assert_no_network_for_inactive_sync(self, path, engine):
        upstream = self.clone("advanced", "main")
        git(upstream, "commit", "-qm", "advance origin", "--allow-empty")
        git(upstream, "push", "-q", "origin", "main")
        refs = git(path, "show-ref").stdout
        with patch.object(engine, "_network", wraps=engine._network) as network:
            result = self.sync(engine, "session-t", push=True)
        self.assertEqual(git(path, "show-ref").stdout, refs)
        network.assert_not_called()
        self.assertEqual(result["reasons"], ["no_ledger"])
        self.assertFalse(engine.path.exists())
        git(path, "remote", "set-head", "origin", "-d")
        git(path, "remote", "set-url", "origin", str(self.base / "missing-origin"))
        output = io.StringIO()
        with patch("sys.stdout", output):
            code = performance.main(["--root", str(path), "--user", USER, "--session", "session-t", "sync", "--push"])
        self.assertEqual((code, json.loads(output.getvalue())["reasons"]), (0, ["no_ledger"]))
        self.assertEqual(engine.reconcile("session-t")["reasons"], ["no_ledger"])
        git(path, "remote", "set-url", "origin", str(self.origin))
        git(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def test_push_updates_only_the_current_non_default_branch(self):
        path = self.clone("pusher", "thread-p")
        engine = Engine(path, USER)
        self.work(engine, "session-p")
        main_before = git(self.origin, "rev-parse", "refs/heads/main").stdout.strip()
        result = self.sync(engine, "session-p", push=True)
        self.assertEqual((result["status"], result["committed"], result["pushed"], result["branch"]),
                         ("pushed", True, True, "thread-p"))
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/thread-p").stdout.strip(), self.head(path))
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main").stdout.strip(), main_before)
        self.assertEqual(result["reconcile"], {"changed": False, "base_rows": 0})
        self.assertEqual(self.sleeps, [])
        # Nothing new to commit still pushes (idempotent), and the CLI reports success.
        output = io.StringIO()
        with patch("sys.stdout", output):
            code = performance.main(["--root", str(path), "--user", USER, "--session", "session-p", "sync", "--push"])
        self.assertEqual(code, 0)
        again = json.loads(output.getvalue())
        self.assertEqual((again["status"], again["committed"], again["pushed"], again["reasons"]),
                         ("pushed", False, True, ["nothing_to_commit"]))

    def test_push_retries_only_network_failures_with_backoff(self):
        path = self.clone("flaky", "thread-f")
        engine = Engine(path, USER)
        self.work(engine, "session-f")
        real = performance._git
        failures = {"push": 2}
        seen = []

        def flaky(root, *args, **kwargs):
            if args and args[0] == "push":
                seen.append(args)
                if failures["push"]:
                    failures["push"] -= 1
                    return performance._GitResult(128, b"", "fatal: unable to access 'https://h/': "
                                                            "Could not resolve host: h")
            return real(root, *args, **kwargs)

        with patch.object(performance, "_git", side_effect=flaky):
            result = self.sync(engine, "session-f", push=True)
        self.assertEqual((result["status"], result["push_attempts"]), ("pushed", 3))
        self.assertEqual(self.sleeps, [2, 4])
        self.assertTrue(all("--force" not in args and "-f" not in args and not any(a.startswith("+") for a in args)
                            for args in seen))
        # A rejection (here a pre-push hook) is never retried, and a persistent outage stops after 4 retries.
        hook = path / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho 'push refused by hook' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.sleeps.clear()
        self.work(engine, "session-f2", label="again")
        pre_push_head = self.head(path)
        remote_head = git(self.origin, "rev-parse", "refs/heads/thread-f").stdout
        rejected = self.sync(engine, "session-f2", push=True)
        self.assertEqual((rejected["status"], rejected["reasons"], rejected["push_attempts"], rejected["committed"]),
                         ("push_failed", ["push_rejected"], 1, True))
        self.assertEqual(rejected["detail"], "<redacted>")
        self.assertEqual(self.head(path), rejected["commit"])
        self.assertNotEqual(self.head(path), pre_push_head)
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/thread-f").stdout, remote_head)
        self.assertNotIn("restored", rejected)
        self.assertIn("a failed push leaves the local commit in place", Engine.sync.__doc__)
        self.assertEqual(self.sleeps, [])
        hook.unlink()
        failures["push"] = 99
        with patch.object(performance, "_git", side_effect=flaky):
            outage = self.sync(engine, "session-f2", push=True)
        self.assertEqual((outage["status"], outage["reasons"], outage["push_attempts"]),
                         ("push_failed", ["nothing_to_commit", "push_failed"], 5))
        self.assertEqual(self.sleeps, [2, 4, 8, 16])

    # ---------------------------------------------------------------- reconcile

    def test_reconcile_diverged_clones_main_wins_and_ours_replays(self):
        thread_a = self.clone("thread-a", "thread-a")
        thread_b = self.clone("thread-b", "thread-b")  # cloned before A's ledger reached main
        engine_a, engine_b = Engine(thread_a, USER), Engine(thread_b, USER)
        self.work(engine_a, "session-a", pairs=2, label="a")
        engine_a.path.write_bytes(engine_a.path.read_bytes().replace(b"\r\n", b"\n").rstrip(b"\n"))
        self.assertEqual(self.sync(engine_a, "session-a", push=True)["status"], "pushed")
        self.merge_to_main(thread_a, "thread-a")
        base = subprocess.run(["git", "-C", str(self.origin), "cat-file", "blob", "refs/heads/main:" + LEDGER],
                              capture_output=True, check=True).stdout
        self.assertIn(b"\n", base)
        self.assertNotIn(b"\r\n", base)
        main_rows = rows_of(base.decode("utf-8"))

        # B: one pair on the track A also started (same rung and model, another epoch), two on its own
        # track, one unverified.
        self.work(engine_b, "session-b", pairs=1, label="b-shared")
        self.work(engine_b, "session-b", platform="claude", tier="medium", pairs=2, label="b-own")
        self.work(engine_b, "session-b", platform="claude", tier="medium", pairs=1, verified=False, label="b-unv")
        in_flight = engine_b.prepare("session-b", "claude", "executor", "medium", CLAUDE_MODELS, list(range(6)))
        result = self.sync(engine_b, "session-b", push=True)
        self.assertEqual((result["status"], result["committed"], result["pushed"]), ("pushed", True, True))
        report = result["reconcile"]
        self.assertTrue(report["changed"])
        self.assertEqual((report["common_prefix"], report["replayed"], report["excluded"], report["dropped"],
                          report["reanchored"]), (0, 3, 1, 0, 1))
        # B's own "initial" transition for the shared track is superseded by A's epoch.
        self.assertEqual(report["dropped_rows"], {"metadata": 1, "transition": 1})
        self.assertEqual(report["kept_pending"], 1)  # the current session's in-flight reservation survives

        merged = rows_of(self.ledger_text(thread_b))
        self.assertEqual(merged[:len(main_rows)], main_rows)
        self.assertEqual(engine_b.path.read_bytes()[:len(base)], base)  # exact Git blob, even without a final newline
        self.assertEqual([row["sequence"] for row in merged], [str(i) for i in range(1, len(merged) + 1)])
        status = engine_b.status("session-b")  # the result loads
        self.assertTrue(status["enabled"])
        tracks = {(t["platform"], t["tier"]): t for t in status["tracks"]}
        self.assertEqual(tracks[("codex", "low")]["eligible_count"], 3)  # A's two plus B's re-anchored run
        self.assertEqual(tracks[("claude", "medium")]["eligible_count"], 2)
        self.assertEqual(self.ledger_text(thread_b), self.origin_ledger("refs/heads/thread-b"))
        # A second run is a no-op: main's ledger is now a prefix of ours.
        again = engine_b.reconcile("session-b")
        self.assertEqual((again["status"], again["changed"]), ("up_to_date", False))
        late = engine_b.assess(in_flight["run_id"], 5, in_flight["model_id"], in_flight["effort"], "exec-late", True)
        self.assertTrue(late["eligible"])

    def test_reconcile_replays_runs_in_a_shared_epoch_and_fixes_pr_conflict(self):
        thread_a = self.clone("thread-a", "thread-a")
        engine_a = Engine(thread_a, USER)
        self.work(engine_a, "session-a", pairs=1, label="a1")
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        thread_b = self.clone("thread-b", "thread-b")  # starts from main with A's ledger and epoch
        engine_b = Engine(thread_b, USER)
        self.work(engine_b, "session-b", pairs=2, label="b")
        self.assertEqual(self.sync(engine_b, "session-b", push=True)["reconcile"]["changed"], False)
        self.work(engine_a, "session-a", pairs=1, label="a2")  # A continues in the same epoch
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")

        # The PR of thread-b now conflicts in the ledger: merge main in, then run sync again.
        git(thread_b, "fetch", "-q", "origin")
        conflicted = git(thread_b, "merge", "--no-edit", "origin/main", check=False)
        self.assertNotEqual(conflicted.returncode, 0)
        self.assertIn(LEDGER, git(thread_b, "diff", "--name-only", "--diff-filter=U").stdout)
        # During the merge the session is read from stage 2, before any network command.
        with patch.object(engine_b, "_network", wraps=engine_b._network) as network:
            stranger = self.sync(engine_b, "session-unknown", push=True)
            network.assert_not_called()
        self.assertEqual((stranger["status"], stranger["reasons"]), ("refused", ["session_not_on"]))
        self.assertIn(LEDGER, git(thread_b, "diff", "--name-only", "--diff-filter=U").stdout)
        resolved = self.sync(engine_b, "session-b", push=True)
        self.assertEqual((resolved["status"], resolved["committed"], resolved["pushed"]),
                         ("merge_resolved", False, False))
        self.assertEqual((resolved["reconcile"]["replayed"], resolved["reconcile"]["dropped"]), (2, 0))
        self.assertEqual(git(thread_b, "diff", "--name-only", "--diff-filter=U").stdout, "")
        git(thread_b, "commit", "-q", "--no-edit")
        final = self.sync(engine_b, "session-b", push=True)
        self.assertEqual((final["status"], final["committed"], final["pushed"]), ("pushed", False, True))
        main_text = self.origin_ledger("refs/heads/main")
        self.assertTrue(self.ledger_text(thread_b).startswith(main_text))
        status = engine_b.status("session-b")
        self.assertEqual(status["tracks"][0]["eligible_count"], 4)
        self.assertTrue(status["enabled"])
        # The PR now merges cleanly into main.
        check = self.base / "check"
        git(self.base, "clone", "-q", str(self.origin), str(check))
        merged = git(check, "merge", "--no-edit", "origin/thread-b", check=False)
        self.assertEqual(merged.returncode, 0, merged.stdout + merged.stderr)

    def test_replayed_promotion_keeps_its_epoch_so_later_runs_still_match(self):
        thread_a = self.clone("thread-a", "thread-a")
        thread_b = self.clone("thread-b", "thread-b")
        engine_a, engine_b = Engine(thread_a, USER), Engine(thread_b, USER)
        self.work(engine_a, "session-a", label="a")
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        runs = self.work(engine_b, "session-b", platform="claude", pairs=6, label="b")  # 5 x score 4 promotes
        self.assertNotEqual(runs[0]["epoch"], runs[5]["epoch"])
        self.assertEqual(runs[5]["step"], runs[0]["step"] + 1)
        report = self.sync(engine_b, "session-b", push=True)["reconcile"]
        self.assertEqual((report["replayed"], report["dropped"], report["dropped_rows"]), (6, 0, {"metadata": 1}))
        track = [t for t in engine_b.status("session-b")["tracks"] if t["platform"] == "claude"][0]
        self.assertEqual((track["epoch"], track["step"], track["eligible_count"]),
                         (runs[5]["epoch"], runs[5]["step"], 1))

    def test_a_failed_add_while_resolving_a_merge_conflict_restores_the_working_ledger(self):
        """CL-014 (calculator.md): after a failure sync restores the working ledger, also on the merge path."""
        thread_a = self.clone("thread-a", "thread-a")
        engine_a = Engine(thread_a, USER)
        self.work(engine_a, "session-a", pairs=1, label="a1")
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        thread_b = self.clone("thread-b", "thread-b")
        engine_b = Engine(thread_b, USER)
        self.work(engine_b, "session-b", pairs=2, label="b")
        self.sync(engine_b, "session-b", push=True)
        self.work(engine_a, "session-a", pairs=1, label="a2")
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        git(thread_b, "fetch", "-q", "origin")
        self.assertNotEqual(git(thread_b, "merge", "--no-edit", "origin/main", check=False).returncode, 0)
        before = (thread_b / LEDGER).read_bytes()
        unmerged = git(thread_b, "ls-files", "--stage").stdout
        self.assertIn(b"<<<<<<<", before)
        real = performance._git

        def refuse_add(root, *args, **kwargs):
            result = real(root, *args, **kwargs)
            if args and args[0] == "add":
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(git(thread_b, "ls-files", "-u", "--", LEDGER).stdout, "")
                return performance._GitResult(1, b"", "staging failed: token-secret-xyz")
            return result

        with patch.object(performance, "_git", side_effect=refuse_add):
            failed = self.sync(engine_b, "session-b", push=True)
        self.assertEqual((failed["status"], failed["reasons"], failed["restored"]),
                         ("commit_failed", ["add_failed"], True))
        self.assertNotIn("token-secret-xyz", failed["detail"])
        self.assertEqual((thread_b / LEDGER).read_bytes(), before, "the working ledger is as it was before sync")
        self.assertEqual(git(thread_b, "ls-files", "--stage").stdout, unmerged)
        resolved = self.sync(engine_b, "session-b", push=True)  # and a later sync still resolves the conflict
        self.assertEqual(resolved["status"], "merge_resolved")

    def test_reconcile_keeps_ours_when_main_has_no_ledger_and_adopts_main_when_ours_is_a_prefix(self):
        path = self.clone("solo", "thread-s")
        engine = Engine(path, USER)
        self.work(engine, "session-s")
        git(path, "add", "-f", LEDGER)
        self.assertEqual(engine.reconcile("session-s")["status"], "ours_stands")
        self.sync(engine, "session-s", push=True)
        self.merge_to_main(path, "thread-s")
        later = self.clone("later", "thread-l")
        self.work(Engine(later, USER), "session-l", label="l")
        self.sync(Engine(later, USER), "session-l", push=True)
        self.merge_to_main(later, "thread-l")
        git(path, "fetch", "-q", "origin")
        before = engine.status("session-s")["enabled"]
        result = engine.reconcile("session-s")
        self.assertEqual((result["status"], result["reconcile"]["replayed"]), ("reconciled", 0))
        self.assertEqual(self.ledger_text(path), self.origin_ledger("refs/heads/main"))
        self.assertEqual(engine.status("session-s")["enabled"], before)

    def test_reconcile_replays_completed_runs_of_earlier_sessions(self):
        seed = self.clone("seed-thread", "thread-m")
        self.work(Engine(seed, USER), "session-m", label="m")
        self.sync(Engine(seed, USER), "session-m", push=True)
        self.merge_to_main(seed, "thread-m")
        thread_a, thread_b = self.clone("thread-a", "thread-a"), self.clone("thread-b", "thread-b")
        engine = Engine(thread_a, USER)
        self.work(engine, "session-1", pairs=2, label="s1")
        engine.set_enabled("session-1", False)
        start = self.head(thread_a)
        off = self.sync(engine, "session-1")  # only an on session syncs
        self.assertEqual((off["status"], off["reasons"], off["committed"]), ("refused", ["session_not_on"], False))
        self.assertEqual(engine.reconcile("session-1")["reasons"], ["session_not_on"])
        self.assertEqual(self.head(thread_a), start)
        self.work(Engine(thread_b, USER), "session-b", label="b")
        self.sync(Engine(thread_b, USER), "session-b", push=True)
        self.merge_to_main(thread_b, "thread-b")
        self.work(engine, "session-2", label="s2")
        result = self.sync(engine, "session-2", push=True)
        report = result["reconcile"]
        self.assertEqual((report["replayed"], report["dropped"], report["dropped_rows"]), (3, 0, {}))
        rows = rows_of(self.ledger_text(thread_a))
        self.assertEqual(sum(row["event_type"] == "assessment" for row in rows), 5)
        sessions = [json.loads(row["data"])["session"] for row in rows if row["event_type"] == "session"]
        self.assertEqual(sessions, ["session-m", "session-b", "session-1", "session-1", "session-2"])
        # All five scores of 4 (main, thread b, both sessions here) form one window and promote.
        track = engine.status("session-2")["tracks"][0]
        self.assertEqual((track["step"], track["reason"], track["eligible_count"]), (1, "low_performance", 0))
        self.assertFalse(engine.status("session-1")["enabled"])

    def test_completed_runs_after_a_promotion_on_main_are_true_mismatches(self):
        thread_a = self.clone("thread-a", "thread-a")
        engine_a = Engine(thread_a, USER)
        self.work(engine_a, "session-a", label="a1")
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        thread_b = self.clone("thread-b", "thread-b")
        engine_b = Engine(thread_b, USER)
        stale = self.work(engine_b, "session-b", label="b")[0]
        promoted = self.work(engine_a, "session-a", pairs=4, label="a2")  # fifth score 4 promotes on main
        step = engine_a.status("session-a")["tracks"][0]["step"]
        self.assertEqual(step, stale["step"] + 1)
        self.sync(engine_a, "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        report = self.sync(engine_b, "session-b", push=True)["reconcile"]
        self.assertEqual((report["replayed"], report["reanchored"], report["dropped"]), (0, 0, 1))
        self.assertEqual(report["dropped_rows"], {"mismatched_launch": 1})
        track = engine_b.status("session-b")["tracks"][0]
        self.assertEqual((track["step"], track["eligible_count"]), (step, 0))
        self.assertTrue(promoted)

    def test_a_different_exact_model_is_never_reanchored(self):
        thread_a, thread_b = self.clone("thread-a", "thread-a"), self.clone("thread-b", "thread-b")
        self.work(Engine(thread_a, USER), "session-a", label="a")
        self.sync(Engine(thread_a, USER), "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        engine_b = Engine(thread_b, USER)
        engine_b.set_enabled("session-b", True)
        run = engine_b.prepare("session-b", "codex", "executor", "low", dict(MODELS, terra="terra-v2"), list(range(6)))
        engine_b.assess(run["run_id"], 5, run["model_id"], run["effort"], "exec-v2", verified=True)
        report = self.sync(engine_b, "session-b", push=True)["reconcile"]
        self.assertEqual((report["replayed"], report["reanchored"], report["dropped"]), (0, 0, 1))

    # ---------------------------------------------------------------- default branch detection

    def test_stale_or_missing_origin_head_never_lets_sync_touch_the_real_default(self):
        seed = self.clone("seed2", "main")
        git(seed, "push", "-q", "origin", "HEAD:refs/heads/develop")
        stale = self.clone("stale", "main")
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/develop")  # remote default moves after clone
        git(stale, "checkout", "-q", "-b", "develop", "origin/develop")
        self.assertEqual(git(stale, "symbolic-ref", "refs/remotes/origin/HEAD").stdout.strip(),
                         "refs/remotes/origin/main")
        engine = Engine(stale, USER)
        self.work(engine, "session-s", label="s")
        result = self.sync(engine, "session-s", push=True)
        self.assertEqual((result["status"], result["reasons"]), ("refused", ["default_branch"]))
        self.assertNotEqual(git(self.origin, "cat-file", "-e", "refs/heads/develop:" + LEDGER,
                                check=False).returncode, 0)
        # Without origin/HEAD, commit-only sync refuses instead of guessing.
        git(stale, "remote", "set-head", "origin", "-d")
        git(stale, "checkout", "-q", "-b", "thread-s")
        start = self.head(stale)
        missing = self.sync(engine, "session-s")
        self.assertEqual((missing["status"], missing["reasons"]), ("refused", ["default_branch_unknown"]))
        self.assertEqual(self.head(stale), start)
        # With push the remote's own answer is used, also as the reconcile base.
        other = self.clone("other", "thread-o")
        git(other, "fetch", "-q", "origin")
        git(other, "reset", "-q", "--hard", "origin/develop")
        self.work(Engine(other, USER), "session-o", platform="claude", label="o")
        self.sync(Engine(other, USER), "session-o", push=True)
        git(other, "push", "-q", "origin", "refs/heads/thread-o:refs/heads/develop")
        pushed = self.sync(engine, "session-s", push=True)
        self.assertEqual((pushed["status"], pushed["default_branch"]), ("pushed", "develop"))
        self.assertTrue(pushed["reconcile"]["changed"])
        self.assertTrue(self.ledger_text(stale).startswith(self.origin_ledger("refs/heads/develop")))

    # ---------------------------------------------------------------- failure hygiene

    def test_failed_commit_restores_the_ledger_and_its_index_entry(self):
        thread_a, thread_b = self.clone("thread-a", "thread-a"), self.clone("thread-b", "thread-b")
        self.work(Engine(thread_a, USER), "session-a", label="a")
        self.sync(Engine(thread_a, USER), "session-a", push=True)
        self.merge_to_main(thread_a, "thread-a")
        engine = Engine(thread_b, USER)
        self.work(engine, "session-b", platform="claude", label="b")
        hook = thread_b / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        before = engine.path.read_bytes().replace(b"\r\n", b"\n")
        engine.path.write_bytes(before)
        head = self.head(thread_b)
        result = self.sync(engine, "session-b", push=True)  # reconcile rewrites, then the commit is rejected
        self.assertEqual((result["status"], result["reasons"], result["restored"], result["committed"]),
                         ("commit_failed", ["commit_failed"], True, False))
        self.assertEqual(self.head(thread_b), head)
        self.assertTrue(result["reconcile"]["changed"])
        with self.subTest(rollback="raw worktree bytes"):
            self.assertEqual(engine.path.read_bytes(), before)
        self.assertEqual(git(thread_b, "ls-files", "--", LEDGER).stdout, "")  # never staged before: still not
        self.assertEqual(git(thread_b, "diff", "--cached", "--name-only").stdout, "")
        engine.status("session-b")
        # Exercise flagged entries independently of the rollback assertion above.
        engine.path.write_bytes(before)
        # An index entry with flags is refused rather than being staged or incorrectly restored.
        (thread_b / "unrelated").write_text("staged separately\n", encoding="utf-8")
        git(thread_b, "add", "unrelated")
        git(thread_b, "add", "-N", "-f", LEDGER)
        for flag in (None, "--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                if flag:
                    git(thread_b, "add", "-f", LEDGER)
                    git(thread_b, "update-index", flag, "--", LEDGER)
                index = git(thread_b, "ls-files", "--stage", "--debug").stdout
                cached = git(thread_b, "diff", "--cached", "--binary").stdout
                start = self.head(thread_b)
                refused = self.sync(engine, "session-b", push=True)
                self.assertEqual(git(thread_b, "ls-files", "--stage", "--debug").stdout, index)
                self.assertEqual(git(thread_b, "diff", "--cached", "--binary").stdout, cached)
                self.assertEqual(self.head(thread_b), start)
                self.assertEqual(engine.path.read_bytes(), before)
                self.assertEqual((refused["status"], refused["reasons"]), ("refused", ["index_not_restorable"]))
                self.assertNotIn("reconcile", refused)
            if flag:
                git(thread_b, "update-index", flag.replace("--", "--no-", 1), "--", LEDGER)
        git(thread_b, "update-index", "--force-remove", "--", LEDGER)
        # A previously staged entry is put back exactly as it was.
        git(thread_b, "add", "-f", LEDGER)
        staged = git(thread_b, "ls-files", "-s", "--", LEDGER).stdout
        self.work(engine, "session-b2", platform="claude", label="b2")
        self.assertEqual(self.sync(engine, "session-b2")["status"], "commit_failed")
        self.assertEqual(git(thread_b, "ls-files", "-s", "--", LEDGER).stdout, staged)

    def test_retry_classifier_ignores_hook_output_rejections_and_client_errors(self):
        result = performance._GitResult
        network = ("fatal: unable to access 'https://h/': Could not resolve host: h",
                   "fatal: unable to access 'https://h/': Failed to connect to h port 443: Connection refused",
                   "error: RPC failed; HTTP 503 curl 22 The requested URL returned error: 503")
        for text in network:
            with self.subTest(text=text):
                self.assertTrue(performance._network_failure(result(128, b"", text), push=True))
        never = ("tests: 1 test timed out\nerror: failed to push some refs to 'origin'",
                 "error: RPC failed; HTTP 413 curl 22 The requested URL returned error: 413\n"
                 "fatal: the remote end hung up unexpectedly",
                 "remote: error: GH006: Protected branch update failed\n"
                 " ! [remote rejected] main -> main (protected branch hook declined)",
                 " ! [rejected] thread -> thread (fetch first)",
                 "hook: could not resolve host for the test database",  # not a git fatal:/error: line
                 "fatal: the remote end hung up unexpectedly")
        for text in never:
            with self.subTest(text=text):
                self.assertFalse(performance._network_failure(result(1, b"", text), push=True))
        timed_out = result(None, b"", "git timed out after 180 seconds")
        self.assertFalse(performance._network_failure(timed_out, push=True))  # maybe a hung pre-push hook
        self.assertTrue(performance._network_failure(timed_out, push=False))  # fetch runs no hooks
        # End to end: a pre-push hook printing "timed out" runs once and is not retried.
        path = self.clone("hooked-push", "thread-t")
        hook = path / ".git" / "hooks" / "pre-push"
        runs = self.base / "hook-runs"
        hook.write_text("#!/bin/sh\necho 'error: tests timed out' >&2\necho run >> %s\nexit 1\n" % shlex.quote(str(runs)),
                        encoding="utf-8")
        hook.chmod(0o755)
        engine = Engine(path, USER)
        self.work(engine, "session-t", label="t")
        pushed = self.sync(engine, "session-t", push=True)
        self.assertEqual((pushed["reasons"], pushed["push_attempts"]), (["push_rejected"], 1))
        self.assertEqual(runs.read_text().count("run"), 1)
        self.assertEqual(self.sleeps, [])

    def test_inherited_pathspec_and_hook_config_cannot_widen_or_bypass(self):
        path = self.clone("environment", "thread-x")
        engine = Engine(path, USER)
        self.work(engine, "session-x", label="x")
        if (path / "MODEL-PERF").exists():  # case-insensitive filesystem (default macOS): the probe is meaningless
            self.skipTest("case-insensitive filesystem: MODEL-PERF is the same directory as model-perf")
        (path / "MODEL-PERF").mkdir()
        (path / "MODEL-PERF" / (USER.upper() + "-MODEL-PERF.CSV")).write_text("secret\n", encoding="utf-8")
        with patch.dict(os.environ, {"GIT_ICASE_PATHSPECS": "1", "GIT_GLOB_PATHSPECS": "1"}):
            self.assertEqual(self.sync(engine, "session-x")["status"], "committed")
        self.assertEqual(git(path, "show", "--name-only", "--format=", "HEAD").stdout.split(), [LEDGER])
        hook = path / ".git" / "hooks" / "pre-commit"
        proof = path / ".git" / "hook-ran"
        hook.write_text("#!/bin/sh\nprintf ran > .git/hook-ran\necho 'hook ran' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.work(engine, "session-y", label="y")
        bypass = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null",
                  "GIT_CONFIG_KEY_1": "url.https://example.invalid/.insteadOf", "GIT_CONFIG_VALUE_1": "x:",
                  "GIT_CONFIG_PARAMETERS": "'core.hookspath'='/dev/null'"}
        with patch.dict(os.environ, bypass):
            environment = performance._git_environment(literal=False)
            result = self.sync(engine, "session-y")
        self.assertEqual((result["status"], result["detail"]), ("commit_failed", "<redacted>"))
        self.assertEqual(proof.read_text(), "ran")
        # Other environment configuration (cloud URL rewrites, credentials) is preserved.
        self.assertEqual((environment["GIT_CONFIG_COUNT"], environment["GIT_CONFIG_KEY_0"]),
                         ("1", "url.https://example.invalid/.insteadOf"))
        self.assertNotIn("GIT_CONFIG_PARAMETERS", environment)
        self.assertNotIn("GIT_LITERAL_PATHSPECS", environment)
        self.assertEqual(performance._git_environment(literal=True)["GIT_LITERAL_PATHSPECS"], "1")

    def test_a_same_named_tag_never_hides_a_protected_branch_or_corrupts_the_push_ref(self):
        path = self.clone("tagged", "main")
        git(path, "tag", "main")
        self.assertEqual(git(path, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip(), "heads/main")
        engine = Engine(path, USER)
        self.work(engine, "session-t", label="t")
        start = self.head(path)
        for push in (False, True):
            with self.subTest(push=push):
                result = self.sync(engine, "session-t", push=push)
                self.assertEqual((result["status"], result["reasons"], result["branch"]),
                                 ("refused", ["default_branch"], "main"))
        git(path, "checkout", "-q", "-b", "release/1.0")
        git(path, "tag", "release/1.0")
        self.assertEqual(self.sync(engine, "session-t", push=True)["reasons"], ["protected_branch"])
        git(path, "checkout", "-q", "-b", "thread-t", start)
        git(path, "tag", "thread-t")
        pushed = self.sync(engine, "session-t", push=True)
        self.assertEqual((pushed["status"], pushed["branch"]), ("pushed", "thread-t"))
        self.assertEqual(self.head(path), git(path, "rev-parse", "refs/heads/thread-t").stdout.strip())
        refs = git(self.origin, "for-each-ref", "--format=%(refname)").stdout.split()
        self.assertEqual(sorted(refs), ["refs/heads/main", "refs/heads/thread-t"])
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main").stdout.strip(), start)

    def test_environment_includes_and_global_config_cannot_disable_hooks(self):
        evil = self.base / "evil.cfg"
        evil.write_text("[core]\n\thooksPath = /nonexistent-hooks\n", encoding="utf-8")
        path = self.clone("includes", "thread-i")
        engine = Engine(path, USER)
        hook = path / ".git" / "hooks" / "pre-commit"
        proof = path / ".git" / "hook-ran"
        hook.write_text("#!/bin/sh\nprintf ran > .git/hook-ran\necho 'hook ran' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.work(engine, "session-i", label="i")
        cases = {
            "count_include": {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "include.path",
                              "GIT_CONFIG_VALUE_0": str(evil)},
            "count_includeif": {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "includeIf.onbranch:thread-i.path",
                                "GIT_CONFIG_VALUE_0": str(evil)},
            "parameters_include": {"GIT_CONFIG_PARAMETERS": "'include.path'='%s'" % evil},
            "parameters_hookspath": {"GIT_CONFIG_PARAMETERS": "'core.hooksPath'='/dev/null'"},
        }
        for name, env in cases.items():
            with self.subTest(case=name), patch.dict(os.environ, env):
                result = self.sync(engine, "session-i")
                self.assertEqual(result["status"], "commit_failed")
                self.assertEqual(result["detail"], "<redacted>")
                self.assertEqual(proof.read_text(), "ran")
                proof.unlink()
        # An inherited custom global config that sets hooksPath is refused before any git write.
        evil_global = self.base / "evil-global"
        evil_global.write_text("[core]\n\thooksPath = /nonexistent-hooks\n", encoding="utf-8")
        start = self.head(path)
        with patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(evil_global)}):
            refused = self.sync(engine, "session-i", push=True)
        self.assertEqual((refused["status"], refused["reasons"]), ("refused", ["hooks_overridden"]))
        self.assertEqual((self.head(path), git(path, "diff", "--cached", "--name-only").stdout), (start, ""))
        # Any command-scope hooksPath that survived filtering is refused too.
        with patch.object(performance, "_hook_config_key", return_value=False), patch.dict(
                os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                             "GIT_CONFIG_VALUE_0": "/dev/null"}):
            self.assertIn("command-scope", performance._hooks_overridden(path))
        self.assertIsNone(performance._hooks_overridden(path))
        # Cloud URL rewrites and credential settings in the environment still reach git.
        cloud = {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "credential.interactive", "GIT_CONFIG_VALUE_0": "false",
                 "GIT_CONFIG_KEY_1": "include.path", "GIT_CONFIG_VALUE_1": str(evil),
                 "GIT_CONFIG_KEY_2": "url.%s.insteadOf" % self.origin, "GIT_CONFIG_VALUE_2": "cloud:"}
        with patch.dict(os.environ, cloud):
            environment = performance._git_environment(literal=True)
            self.assertEqual([environment["GIT_CONFIG_KEY_%d" % i] for i in range(int(environment["GIT_CONFIG_COUNT"]))],
                             ["credential.interactive", "url.%s.insteadOf" % self.origin])
            self.assertEqual(performance._git(path, "ls-remote", "cloud:").returncode, 0)
            hook.unlink()
            git(path, "remote", "set-url", "origin", "cloud:")
            self.assertEqual(self.sync(engine, "session-i", push=True)["status"], "pushed")

    def test_a_run_from_an_earlier_visit_never_joins_a_later_visit_to_the_same_rung(self):
        main_thread = self.clone("thread-m", "thread-m")
        engine_m = Engine(main_thread, USER)
        first = self.work(engine_m, "session-m", label="m0")[0]
        self.sync(engine_m, "session-m", push=True)
        self.merge_to_main(main_thread, "thread-m")
        thread_a = self.clone("thread-a", "thread-a")
        engine_a = Engine(thread_a, USER)
        late = self.work(engine_a, "session-a", label="a")[0]
        self.assertEqual(late["epoch"], first["epoch"])  # a run in main's first visit (E1)
        self.sync(engine_a, "session-a")
        self.work(engine_m, "session-m", pairs=4, label="m1")  # promotes: E2 one rung up
        engine_m.set_enabled("session-m", True)
        for index in range(5):  # five perfect scores demote back to the first rung: E3
            run = engine_m.prepare("session-m", "codex", "executor", "low", MODELS, list(range(6)))
            engine_m.assess(run["run_id"], 5, run["model_id"], run["effort"], "m2-%d" % index, verified=True)
        track = engine_m.status("session-m")["tracks"][0]
        self.assertEqual(track["step"], first["step"])
        self.assertNotEqual(track["epoch"], first["epoch"])
        self.sync(engine_m, "session-m", push=True)
        self.merge_to_main(main_thread, "thread-m")
        report = self.sync(engine_a, "session-a", push=True)["reconcile"]
        self.assertEqual((report["replayed"], report["reanchored"], report["dropped"], report["dropped_rows"]),
                         (0, 0, 1, {"mismatched_launch": 1}))
        merged = rows_of(self.ledger_text(thread_a))
        self.assertNotIn(late["run_id"], [json.loads(row["data"]).get("run_id") for row in merged
                                          if row["event_type"] == "launch"])
        self.assertEqual(engine_a.status("session-a")["tracks"][0]["eligible_count"], 0)

    # ---------------------------------------------------------------- older readers

    def old_reader(self):
        if sys.version_info < (3, 10):
            self.skipTest("the released controllers call Path.stat(follow_symlinks=), which needs Python 3.10")
        target = self.base / "old-scripts"
        target.mkdir()
        for name in ("performance.py", "ladder.py", "session_policy.py", "instruction_audit.py", "activation.py"):
            shown = subprocess.run(["git", "-C", str(REPOSITORY), "show",
                                    "%s:skills/optimax/scripts/%s" % (OLD_READER_COMMIT, name)],
                                   capture_output=True)
            if shown.returncode != 0:
                self.skipTest("commit %s is not available in this checkout" % OLD_READER_COMMIT)
            (target / name).write_bytes(shown.stdout)
        return target

    def run_old(self, scripts, root, session):
        return subprocess.run([sys.executable, "-I", str(scripts / "performance.py"), "--root", str(root),
                               "--user", USER, "--session", session, "status"], capture_output=True, text=True)

    def old_work(self, scripts, root, session, platform="codex", tier="low", pairs=1, label="x"):
        """Record runs with the older controller itself: this version's first prepare adopts policy v5."""
        program = (
            "import sys, json\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from performance import Engine\n"
            "root, user, session, platform, tier, pairs, label = sys.argv[2:9]\n"
            "models = {'terra': 'terra-v1', 'sol': 'sol-v1'} if platform == 'codex' else "
            "{'haiku': 'haiku-v1', 'sonnet': 'sonnet-v1', 'opus': 'opus-v1'}\n"
            "steps = list(range(7 if platform == 'codex' else 6))\n"
            "engine = Engine(root, user)\n"
            "engine.set_enabled(session, True)\n"
            "for index in range(int(pairs)):\n"
            "    run = engine.prepare(session, platform, 'executor', tier, models, steps)\n"
            "    engine.assess(run['run_id'], 4, run['model_id'], run['effort'],\n"
            "                  'exec-%s-%s-%d' % (label, run['run_id'], index), verified=True)\n")
        done = subprocess.run([sys.executable, "-I", "-c", program, str(scripts), str(root), USER, session,
                               platform, tier, str(pairs), label], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_older_reader_loads_a_ledger_written_and_reconciled_by_this_version(self):
        """This version syncs and reconciles an older ledger without adopting policy v5, so an older reader still loads it.

        The first prepare under this version adopts v5, which older controllers reject by design
        (test_older_reader_rejects_a_ledger_that_this_version_adopted_to_v5); the runs are therefore recorded by
        the older controller and this version only syncs, merges and reconciles them.
        """
        scripts = self.old_reader()
        home = self.clone("home-checkout", "thread-a")
        engine = Engine(home, USER)
        self.old_work(scripts, home, "session-a", pairs=1, label="a1")
        self.sync(engine, "session-a", push=True)
        self.merge_to_main(home, "thread-a")
        # Another thread's work, at the same path so the older controller's path binding still holds.
        git(home, "checkout", "-q", "-b", "thread-c", "origin/main")
        self.old_work(scripts, home, "session-c", platform="claude", label="c")
        self.sync(engine, "session-c", push=True)
        self.merge_to_main(home, "thread-c")
        git(home, "checkout", "-q", "thread-a")
        self.old_work(scripts, home, "session-a", pairs=2, label="a2")
        result = self.sync(engine, "session-a", push=True)
        self.assertEqual((result["reconcile"]["changed"], result["reconcile"]["replayed"]), (True, 2))
        old = self.run_old(scripts, home, "session-a")
        self.assertEqual(old.returncode, 0, old.stderr)
        payload = json.loads(old.stdout)
        self.assertTrue(payload["enabled"])
        self.assertEqual(sorted(t["eligible_count"] for t in payload["tracks"]), [1, 3])
        self.assertEqual(payload, dict(payload, **{k: v for k, v in engine.status("session-a").items()
                                                   if k in ("enabled", "policy_version", "tracks")}))
        # Documented: an older reader keeps the path binding, so a clone at another path fails as before.
        other = self.clone("other-checkout", "thread-d")
        stale = self.run_old(scripts, other, "session-c")
        self.assertEqual(stale.returncode, 1)
        self.assertIn("binding mismatch", stale.stderr)
        Engine(other, USER).status("session-c")

    def test_older_reader_rejects_a_ledger_that_this_version_adopted_to_v5(self):
        """Documented forward incompatibility: after this version's first prepare the ledger is v5 and older readers refuse it."""
        scripts = self.old_reader()
        home = self.clone("home-checkout", "thread-a")
        self.work(Engine(home, USER), "session-a", label="v5")
        old = self.run_old(scripts, home, "session-a")
        self.assertEqual(old.returncode, 1)
        self.assertIn("unsupported policy version", old.stderr)

    def test_older_activation_reader_with_a_team_sync_key(self):
        """Documented: the bf4df04 resolver reads any extra team.json key as corrupt_team (no suggestion)."""
        scripts = self.old_reader()
        path = self.clone("activation", "thread-v")

        def old_resolve(**env):
            done = subprocess.run([sys.executable, "-I", str(scripts / "activation.py"), "resolve",
                                   "--root", str(path)], capture_output=True, text=True,
                                  env=dict(os.environ, **env))
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)

        layers = ({}, {"OPTIMAX_DEFAULT": "on", "OPTIMAX_USER": USER})
        with_sync = [old_resolve(**env) for env in layers]
        self.commit_team(path, '{"schema": 1, "suggest": "on", "sync": "on"}\n')
        with_both = [old_resolve(**env) for env in layers]
        self.commit_team(path, '{"schema": 1, "suggest": "on"}\n')
        suggest_only = [old_resolve(**env) for env in layers]
        git(path, "rm", "-q", TEAM)
        git(path, "commit", "-q", "-m", "no team")
        absent = [old_resolve(**env) for env in layers]
        for old, base in zip(with_sync + with_both, absent + absent):
            # The extra key never changes the old resolver's default, source or user: activation is unaffected.
            self.assertEqual({k: old[k] for k in ("default", "source", "user_id")},
                             {k: base[k] for k in ("default", "source", "user_id")})
            self.assertEqual((old["suggest"], old["reasons"]), (False, ["corrupt_team"]))
        self.assertEqual([item["suggest"] for item in suggest_only], [True, True])
        self.assertEqual(with_both[1]["default"], "on")
        # This version reads all three shapes as valid.
        for text, suggest in (('{"schema": 1, "sync": "on"}', False), ('{"schema": 1, "suggest": "on", "sync": "on"}', True)):
            self.commit_team(path, text)
            resolved = activation.resolve(path, team_check=performance.team_committed)
            self.assertEqual((resolved["suggest"], resolved["sync"], resolved["reasons"]), (suggest, True, []))


@unittest.skipUnless(shutil.which("git"), "requires git")
class SyncRecordTests(unittest.TestCase):
    def test_cli_flag_scoping(self):
        with tempfile.TemporaryDirectory() as base:
            for argv, message in ((["on", "--sync"], "--sync was retired"), (["on", "--scope", "user", "--sync"], "team.json"),
                                  (["status", "--push"], "--push is only valid for sync"),
                                  (["sync", "request.json"], "does not accept a request file")):
                with self.subTest(argv=argv):
                    result = subprocess.run([sys.executable, "-I", str(SCRIPTS / "performance.py"), "--root", base,
                                             "--user", USER, "--session", "s"] + argv,
                                            capture_output=True, text=True,
                                            env=dict(os.environ, OPTIMAX_PREFS_PATH=str(Path(base) / "p.json")))
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(message, result.stderr)
            self.assertFalse((Path(base) / "model-perf").exists())


if __name__ == "__main__":
    unittest.main()
