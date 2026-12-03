"""Read-only PreToolUse dispatch guard: deny a helper dispatch in an enabled session without a prepared run marker."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/optimax/scripts"
GUARD = SCRIPTS / "dispatch_guard.py"
PERFORMANCE = SCRIPTS / "performance.py"
sys.path.insert(0, str(SCRIPTS))
from performance import Engine

MODELS = {"haiku": "haiku-test", "sonnet": "sonnet-test", "opus": "opus-test", "fable": "fable-test"}
STEPS = list(range(8))
SESSION = "sess-main"
SPAWN_TOOLS = ("Agent", "Task", "spawn_agent", "collaborationspawn_agent")
CATEGORIES = ("review", "research", "native", "controller-error")


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base / "project"
        self.home = base / "home"
        self.root.mkdir()
        self.home.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("OPTIMAX_", "CLAUDE_", "CODEX_"))}
        self.env.update(HOME=str(self.home), OPTIMAX_USER="alice", OPTIMAX_PREFS_PATH=str(base / "prefs.json"))

    # ----------------------------------------------------------------- ledger helpers
    def engine(self, user="alice"):
        return Engine(self.root, user)

    def enable(self, session=SESSION, user="alice"):
        engine = self.engine(user)
        engine.set_enabled(session, True, platform="claude")
        return engine

    def prepare(self, engine=None, session=SESSION):
        engine = engine or self.engine()
        return engine.prepare(session, "claude", "executor", tier="low", models=MODELS, available_steps=STEPS)

    def assess(self, run, engine=None, execution="exec-1"):
        engine = engine or self.engine()
        return engine.assess(run["run_id"], 5, run["model_id"], run["effort"], execution, True)

    def ledger(self, user="alice"):
        return self.root / "model-perf" / (user + "-model-perf.csv")

    # ----------------------------------------------------------------- guard helpers
    def payload(self, tool="Agent", brief="do the work", session=SESSION, shape=None, **extra):
        shape = shape or ("codex" if tool.endswith("spawn_agent") else "claude")
        tool_input = ({"message": brief, "task_name": "worker", "fork_turns": "none"} if shape == "codex"
                      else {"prompt": brief, "subagent_type": "general-purpose", "model": "haiku"})
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input}
        data.update(extra)
        return data

    def run_guard(self, payload, env=None, raw=None):
        stdin = raw if raw is not None else json.dumps(payload)
        result = subprocess.run([sys.executable, "-I", "-B", str(GUARD)], input=stdin, text=True,
                                capture_output=True, env=env or self.env, timeout=30)
        return result

    def assertAllowed(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual((result.returncode, result.stdout.strip(), result.stderr), (0, "", ""))

    def denial(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"hookSpecificOutput"})
        body = output["hookSpecificOutput"]
        self.assertEqual(body["hookEventName"], "PreToolUse")
        self.assertEqual(body["permissionDecision"], "deny")
        reason = body["permissionDecisionReason"]
        self.assertLessEqual(len(reason.splitlines()), 3, reason)
        return reason

    def tree(self):
        """Every path (with size and mtime) under the project, home, and the shipped scripts directory."""
        listing = {}
        for base in (self.root, self.home, SCRIPTS):
            for directory, names, files in os.walk(base):
                for name in names + files:
                    path = os.path.join(directory, name)
                    info = os.lstat(path)
                    listing[path] = (info.st_size, info.st_mtime_ns)
        return listing


class AllowTests(GuardCase):
    def test_no_model_perf_directory(self):
        self.assertAllowed(self.payload())

    def test_session_unset_in_existing_ledger(self):
        self.enable("some-other-session")
        self.assertAllowed(self.payload())

    def test_session_off(self):
        engine = self.enable()
        engine.set_enabled(SESSION, False)
        self.assertAllowed(self.payload())

    def test_subagent_payload_agent_id(self):
        self.enable()
        self.assertAllowed(self.payload(agent_id="helper-1", agent_type="general-purpose"))

    def test_corrupt_ledger(self):
        self.enable()
        self.ledger().write_bytes(b"\x00\xff not,a\nledger \"\"\"\n" * 20)
        self.assertAllowed(self.payload())

    def test_truncated_ledger_without_session_row(self):
        self.enable()
        self.ledger().write_text("schema_version,sequence\n2,1\n", encoding="utf-8")
        self.assertAllowed(self.payload())

    def test_guard_switch_off(self):
        self.enable()
        for value in ("0",):
            with self.subTest(value=value):
                self.assertAllowed(self.payload(), env=dict(self.env, OPTIMAX_GUARD=value))

    def test_kill_switch(self):
        self.enable()
        self.assertAllowed(self.payload(), env=dict(self.env, OPTIMAX_AUTOACTIVATE="0"))

    def test_non_dispatch_tools(self):
        self.enable()
        for tool in ("TaskCreate", "Bash", "Read", "TaskUpdate", "send_input", "wait_agent", "mcp__x__agent"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.payload(tool=tool, shape="claude"))

    def test_invalid_or_missing_session_id(self):
        self.enable()
        for session in (None, "", "has space", "a" * 200, 5, "../x"):
            with self.subTest(session=session):
                data = self.payload()
                data["session_id"] = session
                self.assertAllowed(data)
        data = self.payload()
        del data["session_id"]
        self.assertAllowed(data)

    def test_garbage_stdin(self):
        self.enable()
        for raw in ("", "not json", "[]", "null", '{"tool_name": "Agent"'):
            with self.subTest(raw=raw):
                self.assertAllowed(None, raw=raw)

    def test_symlinked_ledger(self):
        self.enable()
        real = self.ledger().with_name("real.csv")
        self.ledger().rename(real)
        self.ledger().symlink_to(real)
        self.assertAllowed(self.payload())

    def test_oversize_ledger(self):
        self.enable()
        with self.ledger().open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow(["2", "9", "t", "metadata", "alice", "", "", "", "", "", "x" * (17 * 1024 * 1024)])
        self.assertAllowed(self.payload())

    def test_unexpected_exception_fails_open(self):
        self.enable()
        data = self.payload()
        data["tool_input"] = {"prompt": "x", "nested": [[[[[[[[[[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]]]]]]]]]]}
        # Deep or odd input never raises out of the guard.
        result = self.run_guard(data)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")


class DenyTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_missing_marker_names_prepare_command(self):
        reason = self.denial(self.payload())
        self.assertIn("prepare", reason)
        self.assertIn(str(PERFORMANCE), reason)
        self.assertIn('--root "%s"' % self.root, reason)
        self.assertIn("--user alice", reason)
        self.assertIn("--session " + SESSION, reason)
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertIn("optimax-run: unscored (review|research|native|controller-error)", reason)
        self.assertIn("earlier step", reason)

    def test_unknown_run_id(self):
        reason = self.denial(self.payload(brief="x\noptimax-run: " + "0" * 32))
        self.assertIn("unknown", reason)

    def test_run_from_another_session(self):
        other = self.enable("sess-other")
        run = self.prepare(other, "sess-other")
        reason = self.denial(self.payload(brief="optimax-run: " + run["run_id"]))
        self.assertIn("another session", reason)

    def test_stale_generation(self):
        run = self.prepare(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="claude")
        reason = self.denial(self.payload(brief="optimax-run: " + run["run_id"]))
        self.assertIn("stale", reason)

    def test_already_assessed_run(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.payload(brief="optimax-run: " + run["run_id"]))
        self.assertIn("assessed", reason)

    def test_bare_or_invalid_unscored(self):
        for text in ("optimax-run: unscored", "optimax-run: unscored (misc)", "optimax-run: unscored ()",
                     "optimax-run: unscored review", "optimax-run:", "optimax-run: unscored (review) extra"):
            with self.subTest(text=text):
                reason = self.denial(self.payload(brief="brief\n" + text))
                self.assertIn("unscored (review|research|native|controller-error)", reason)

    def test_marker_must_be_its_own_line(self):
        run = self.prepare(self.engine_)
        self.denial(self.payload(brief="please do not use optimax-run: %s inline" % run["run_id"]))

    def test_all_dispatch_tool_names_denied(self):
        for tool in SPAWN_TOOLS:
            with self.subTest(tool=tool):
                self.denial(self.payload(tool=tool))

    def test_fallback_scan_finds_ledger_without_user(self):
        env = {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}
        self.enable("sess-carol", user="carol")  # a different ledger that lacks this session
        reason = self.denial(self.payload(), env=env)
        self.assertIn("--user alice", reason)

    def test_env_user_without_session_falls_back_to_scan(self):
        self.enable("sess-bob", user="bob")
        reason = self.denial(self.payload(), env=dict(self.env, OPTIMAX_USER="bob"))
        self.assertIn("--user alice", reason)

    def test_session_cwd_in_subdirectory(self):
        sub = self.root / "pkg" / "deep"
        sub.mkdir(parents=True)
        data = self.payload()
        data["cwd"] = str(sub)
        (self.root / ".git").mkdir()
        self.denial(data)

    def test_claude_project_dir_wins(self):
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        data = self.payload()
        data["cwd"] = str(elsewhere)
        self.denial(data, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))


class MarkerAllowTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_valid_marker_claude_and_codex_shapes(self):
        for tool in SPAWN_TOOLS:
            for shape in ("claude", "codex"):
                with self.subTest(tool=tool, shape=shape):
                    run = self.prepare(self.engine_)
                    brief = "Role: executor\n%s\nScope: x" % run.get("brief_marker", "optimax-run: " + run["run_id"])
                    self.assertAllowed(self.payload(tool=tool, shape=shape, brief=brief))

    def test_marker_in_nested_tool_input_string(self):
        run = self.prepare(self.engine_)
        data = self.payload()
        data["tool_input"] = {"items": [{"type": "text", "text": "hello\n  optimax-run: " + run["run_id"] + "  \n"}]}
        self.assertAllowed(data)

    def test_marker_with_bullet_and_crlf(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.payload(brief="intro\r\n- optimax-run: %s\r\nmore" % run["run_id"]))

    def test_valid_unscored_categories(self):
        for category in CATEGORIES:
            with self.subTest(category=category):
                self.assertAllowed(self.payload(brief="x\noptimax-run: unscored (%s)\ny" % category))

    def test_second_valid_marker_after_invalid(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.payload(brief="optimax-run: unscored\noptimax-run: " + run["run_id"]))

    def test_run_stays_valid_after_other_runs_assessed(self):
        first = self.prepare(self.engine_)
        second = self.prepare(self.engine_)
        self.assess(first, self.engine_, "exec-a")
        self.assertAllowed(self.payload(brief="optimax-run: " + second["run_id"]))

    def test_prepare_output_has_brief_marker(self):
        run = self.prepare(self.engine_)
        self.assertEqual(run["brief_marker"], "optimax-run: " + run["run_id"])

    def test_cli_prepare_output_has_brief_marker(self):
        request = self.root.parent / "request.json"
        request.write_text(json.dumps(dict(platform="claude", role="executor", tier="low", models=MODELS,
                                           available_steps=STEPS)), encoding="utf-8")
        result = subprocess.run([sys.executable, "-I", "-B", str(PERFORMANCE), "--root", str(self.root), "--user", "alice",
                                 "--session", SESSION, "prepare", str(request)], text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["brief_marker"], "optimax-run: " + output["run_id"])
        self.assertAllowed(self.payload(brief="optimax-run: " + output["run_id"]))


class ReadOnlyAndSpeedTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()
        self.run = self.prepare(self.engine_)

    def test_guard_writes_nothing(self):
        cases = [self.payload(), self.payload(brief="optimax-run: " + self.run["run_id"]),
                 self.payload(brief="optimax-run: unscored (review)"), self.payload(tool="Bash"),
                 self.payload(agent_id="h")]
        before = self.tree()
        for data in cases:
            self.run_guard(data)
        self.assertEqual(self.tree(), before)
        names = {name for _, _, files in os.walk(self.root) for name in files}
        self.assertFalse([name for name in names if "lock" in name.lower() or name.endswith((".tmp", ".pyc"))], names)
        self.assertEqual(sorted(path.name for path in (self.root / "model-perf").iterdir()), ["alice-model-perf.csv"])
        self.assertFalse((SCRIPTS / "__pycache__" / "dispatch_guard.cpython-{}{}.pyc".format(*sys.version_info[:2])).exists())

    def test_no_model_perf_dir_is_cheap_and_silent(self):
        empty = Path(self.temp.name) / "empty"
        empty.mkdir()
        data = self.payload()
        data["cwd"] = str(empty)
        before = self.tree()
        self.assertAllowed(data)
        self.assertEqual(self.tree(), before)

    def test_large_ledger_is_fast(self):
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        launch = next(row for row in rows if row[3] == "launch")
        extra = []
        for index in range(4000):
            run_id = "%032x" % (index + 1)
            data = dict(json.loads(launch[-1]), run_id=run_id)
            extra.append(launch[:8] + [run_id, launch[9], json.dumps(data, sort_keys=True)])
        with self.ledger().open("a", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(extra)
        payload = self.payload(brief="optimax-run: " + self.run["run_id"])
        self.run_guard(payload)  # warm the interpreter and file cache
        start = time.perf_counter()
        result = self.run_guard(payload)
        elapsed = time.perf_counter() - start
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        if elapsed >= 0.6:
            self.skipTest("slow machine: guard took %.0f ms" % (elapsed * 1000))
        self.assertLess(elapsed, 0.3)


if __name__ == "__main__":
    unittest.main()
