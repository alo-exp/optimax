"""One rule for "is this the same project path": respelling the case of a project path on a case-insensitive volume
names the same project everywhere a script compares, matches or dedupes a project root.

Each test respells a real temporary directory (`Proj` vs `proj`). Where the temporary volume is case-sensitive the two
spellings are different directories and the respelling tests are skipped at runtime.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
sys.path.insert(0, str(SCRIPTS))
import activation  # noqa: E402
import dispatch_guard  # noqa: E402
import instruction_audit  # noqa: E402
import performance  # noqa: E402
from performance import Engine  # noqa: E402

USER = "alice"
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def git(cwd, *args):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), result.stderr))
    return result


class Respelled(unittest.TestCase):
    """A temporary `Proj` directory and its case-respelled `proj` path (skipped on a case-sensitive volume)."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(os.path.realpath(temporary.name))
        self.home = self.base / "home"
        self.home.mkdir()
        self.root = self.base / "Proj"
        self.root.mkdir()
        self.other = self.base / "proj"
        try:
            insensitive = self.other.exists() and os.path.samefile(self.root, self.other)
        except OSError:
            insensitive = False
        if not insensitive:
            self.skipTest("the temporary volume is case-sensitive: Proj and proj are different directories")

    def repository(self):
        git(self.root, "init", "-q")
        (self.root / "README.md").write_text("x\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, *IDENTITY, "commit", "-q", "-m", "seed")


class SharedHelperTests(unittest.TestCase):
    def test_equal_text_and_the_same_existing_directory_are_the_same_path(self):
        with tempfile.TemporaryDirectory() as name:
            base = Path(os.path.realpath(name))
            (base / "a").mkdir()
            self.assertTrue(activation.same_path(str(base / "a"), str(base / "a")))
            self.assertTrue(activation.same_path(str(base / "a"), str(base / "a" / ".." / "a")))
            (base / "b").mkdir()
            self.assertFalse(activation.same_path(str(base / "a"), str(base / "b")))

    def test_two_existing_case_variants_on_a_case_sensitive_volume_are_different_projects(self):
        with tempfile.TemporaryDirectory() as name:
            base = Path(os.path.realpath(name))
            (base / "Proj").mkdir()
            try:
                (base / "proj").mkdir()
            except FileExistsError:
                self.skipTest("case-insensitive volume: Proj and proj are one directory")
            self.assertFalse(activation.same_path(str(base / "Proj"), str(base / "proj")))

    def test_paths_that_do_not_exist_compare_by_the_platform_case_rule(self):
        # Neither exists: no identity to ask, so the documented rule applies: normpath, then normcase
        # (case-folded on Windows, exact on POSIX).
        text = "/nonexistent-path-identity/Proj"
        self.assertTrue(activation.same_path(text, text + "/"))
        self.assertEqual(activation.same_path(text, text.lower()), os.path.normcase("A") == os.path.normcase("a"))
        with patch.object(os.path, "normcase", lambda value: value.lower()):
            self.assertTrue(activation.same_path(text, text.lower()))


class ActivationSites(Respelled):
    def test_read_pin_honours_a_case_respelled_checkout(self):
        self.assertTrue(activation.write_pin(self.root, USER))
        self.assertEqual(activation.read_pin(self.root), USER)
        self.assertEqual(activation.read_pin(self.other), USER)

    def test_resolve_user_uses_the_pin_through_a_respelled_checkout(self):
        activation.write_pin(self.root, USER)
        found = activation.resolve_user(str(self.other), env={}, home=self.home, allow_git=False)
        self.assertEqual((found.get("user_id"), found.get("source")), (USER, "pin"))

    def test_hook_project_visits_one_checkout_spelled_two_ways_once(self):
        calls = []
        real = activation.resolve

        def counting(root, *args, **kwargs):
            calls.append(str(root))
            return real(root, *args, **kwargs)

        data = {"cwd": str(self.other), "source": "startup"}
        env = {"CLAUDE_PROJECT_DIR": str(self.root)}
        with patch.object(activation, "resolve", counting):
            activation._hook_project(data, env, self.home)
        self.assertEqual(len(calls), 1, calls)

    def test_a_prefs_file_that_is_the_sync_file_under_another_spelling_is_not_a_consent_file(self):
        prefs = self.root / "SYNC.json"
        prefs.write_text("{}", encoding="utf-8")
        env = {"OPTIMAX_PREFS_PATH": str(prefs)}
        self.assertIsNone(activation._user_sync_path(env, self.home))


class GuardSites(Respelled):
    def test_survey_looks_in_one_checkout_spelled_two_ways_once(self):
        request = types.SimpleNamespace(bases=[str(self.root), str(self.other)], activation=activation,
                                        sessions=["s"])
        seen = []

        def holders(root, *args, **kwargs):
            seen.append(root)
            return []

        with patch.object(dispatch_guard, "_holders", holders):
            _, _, roots, _ = dispatch_guard._survey(request, {})
        self.assertEqual((len(roots), len(seen)), (1, 1), (roots, seen))


class EngineSites(Respelled):
    def test_repository_check_accepts_a_respelled_git_toplevel(self):
        self.repository()
        repo, why, _ = Engine(self.other, USER)._repository()
        self.assertIsNone(why)
        self.assertIsNotNone(repo)

    def test_git_bound_accepts_a_respelled_checkout(self):
        self.repository()
        engine = Engine(self.root, USER)
        engine.set_enabled("s", True)
        git(self.root, "add", "-f", "model-perf/%s-model-perf.csv" % USER)
        git(self.root, *IDENTITY, "commit", "-q", "-m", "ledger")
        rows = engine._load()
        self.assertTrue(Engine(self.other, USER)._git_bound(rows))

    def test_team_committed_accepts_a_respelled_checkout(self):
        self.repository()
        payload = b'{"schema": 1, "sync": "on"}\n'
        (self.root / ".optimax").mkdir()
        (self.root / ".optimax" / "team.json").write_bytes(payload)
        git(self.root, "add", ".optimax/team.json")
        git(self.root, *IDENTITY, "commit", "-q", "-m", "team")
        self.assertIsNone(performance.team_committed(self.root, payload))
        self.assertIsNone(performance.team_committed(self.other, payload))

    def test_relocate_refuses_the_same_directory_under_another_spelling(self):
        Engine(self.root, USER).set_enabled("s", True)
        with self.assertRaisesRegex(ValueError, "different absolute"):
            Engine(self.root, USER).relocate(str(self.other))


class MoreEngineSites(Respelled):
    def test_relocate_accepts_the_bound_root_given_in_another_spelling(self):
        Engine(self.root, USER).set_enabled("s", True)
        moved = self.base / "moved"
        (moved / "model-perf").mkdir(parents=True)
        (moved / "model-perf" / ("%s-model-perf.csv" % USER)).write_bytes(
            (self.root / "model-perf" / ("%s-model-perf.csv" % USER)).read_bytes())
        result = Engine(moved, USER).relocate(str(self.other))
        self.assertEqual(result["to_root"], str(moved))


class HostDirectorySites(Respelled):
    def test_activation_under_accepts_a_respelled_directory(self):
        self.assertTrue(activation._under(str(self.other / "sessions" / "t.jsonl"), str(self.root)))
        self.assertFalse(activation._under(str(self.base / "elsewhere" / "t.jsonl"), str(self.root)))

    def test_guard_under_accepts_a_respelled_directory(self):
        self.assertTrue(dispatch_guard._under(str(self.other / "sessions" / "t.jsonl"), str(self.root)))
        self.assertFalse(dispatch_guard._under(str(self.base / "elsewhere" / "t.jsonl"), str(self.root)))


class GuardRolloutSite(Respelled):
    def test_a_parent_rollout_is_found_when_codex_home_is_respelled(self):
        day = self.root / "sessions" / "2026" / "01" / "02"
        day.mkdir(parents=True)
        thread = "0190aaaa-bbbb-cccc-dddd-eeeeffff0000"
        rollout = day / ("rollout-2026-01-02T00-00-00-%s.jsonl" % thread)
        rollout.write_text('{"type": "session_meta", "payload": {"id": "%s"}}\n' % thread, encoding="utf-8")
        env = {"CODEX_HOME": str(self.other)}
        found = dispatch_guard._parent_rollout(str(rollout), thread, env, dispatch_guard.time.monotonic() + 5)
        self.assertEqual(found and os.path.basename(found), rollout.name)


class InstructionAuditSite(Respelled):
    def test_one_claude_file_reached_through_two_spellings_is_one_candidate(self):
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.root)
        (self.root / "CLAUDE.md").write_text("plain\n", encoding="utf-8")
        env = {"CLAUDE_CONFIG_DIR": str(self.other), "HOME": str(self.home)}
        with patch.dict(os.environ, env):
            result = instruction_audit.audit_instructions("claude")
        listed = [item["path"] for item in result["candidates"]
                  if os.path.exists(item["path"]) and os.path.samefile(item["path"], self.root / "CLAUDE.md")]
        self.assertEqual(len(listed), 1, listed)

    def test_the_context_cwd_may_be_a_respelling_of_the_working_directory(self):
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.root)
        self.assertEqual(instruction_audit.validate_context({"cwd": str(self.other)}), {"cwd": str(self.other)})


if __name__ == "__main__":
    unittest.main()
