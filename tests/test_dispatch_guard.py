"""Read-only PreToolUse dispatch guard: deny a helper dispatch in an enabled session without a prepared run marker."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import csv
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/optimax/scripts"
FIXTURES = ROOT / "tests/fixtures/guard_payloads"
GUARD = SCRIPTS / "dispatch_guard.py"
PERFORMANCE = SCRIPTS / "performance.py"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
from performance import Engine

MODELS = {"haiku": "haiku-test", "sonnet": "sonnet-test", "opus": "opus-test", "fable": "fable-test"}
STEPS = list(range(8))
SESSION = "sess-main"
SPAWN_TOOLS = ("Agent", "Task", "spawn_agent", "collaborationspawn_agent")
CLAUDE_TOOLS = ("Agent", "Task")
CATEGORIES = ("review", "research", "native", "controller-error")
CODEX_MODELS = {"terra": "terra-test", "sol": "sol-test"}
CODEX_TOOL = "collaborationspawn_agent"
ENCRYPTED = "gAAAAABp" + "x7Qe_-" * 40
READ_ONLY_TYPES = ("Explore", "Plan", "claude-code-guide", "web-fetch")
LEDGER_HEADER = ["schema_version", "sequence", "timestamp", "event_type", "user_id", "platform", "role", "tier", "run_id",
                 "epoch", "data"]
STDIN_PREPARE = " prepare - <<'EOF'"  # the request goes on stdin: no shared /tmp file between concurrent sessions


class GuardCase(unittest.TestCase):
    # 0.7.7: the guard looks for <plugin root>/agents/optimax-*.md next to its own location. Most cases test the marker
    # logic for a skill-only install (no agent files); RoleAgent* cases run the repository's own guard instead.
    role_agents = False

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.guard = GUARD
        if not self.role_agents:
            skill_only = base / "skill-only" / "skills" / "optimax"
            skill_only.mkdir(parents=True)
            os.symlink(SCRIPTS, skill_only / "scripts", target_is_directory=True)
            self.guard = skill_only / "scripts" / "dispatch_guard.py"
        self.root = base / "project"
        self.home = base / "home"
        self.root.mkdir()
        self.home.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("OPTIMAX_", "CLAUDE_", "CODEX_"))}
        self.env.update(HOME=str(self.home), OPTIMAX_USER="alice", OPTIMAX_PREFS_PATH=str(base / "prefs.json"))
        for name in ("GH_CONFIG_DIR", "GH_HOST", "GLAB_CONFIG_DIR", "GITLAB_HOST", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)  # the guard reads the gh and glab files for its id hint: never the developer's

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

    def enable_codex(self, session=SESSION, user="alice"):
        engine = self.engine(user)
        engine.set_enabled(session, True, platform="codex")
        return engine

    def prepare_codex(self, engine=None, session=SESSION, tier="low"):
        engine = engine or self.engine()
        return engine.prepare(session, "codex", "executor", tier, CODEX_MODELS, list(range(7)))

    def assess(self, run, engine=None, execution="exec-1"):
        engine = engine or self.engine()
        return engine.assess(run["run_id"], 5, run["model_id"], run["effort"], execution, True)

    def ledger(self, user="alice"):
        return self.root / "model-perf" / (user + "-model-perf.csv")

    def write_ledger(self, user, entries, mtime=None):
        """Write a guard-readable ledger by hand. entries: [(event_type, data, run_id)]; data is a dict or raw text."""
        directory = self.root / "model-perf"
        directory.mkdir(exist_ok=True)
        rows = [LEDGER_HEADER, ["2", "1", "2026-12-04T00:00:00+00:00", "metadata", user, "", "", "", "", "",
                                json.dumps({"policy_version": "x", "root": str(self.root), "user_id": user})]]
        for event, data, run_id in entries:
            raw = data if isinstance(data, str) else json.dumps(data, sort_keys=True)
            rows.append(["2", str(len(rows)), "2026-12-04T00:00:00+00:00", event, user, "", "", "", run_id, "", raw])
        buffer = io.StringIO()
        csv.writer(buffer).writerows(rows)
        path = self.ledger(user)
        path.write_text(buffer.getvalue(), encoding="utf-8")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def session_entry(self, session=SESSION, enabled=True, generation=None):
        return ("session", dict(enabled=enabled, generation=generation or "g" * 32, session=session, source="explicit"), "")

    def append_csv(self, rows, user="alice"):
        """Append rows to a ledger; a row given as a list gets the next sequence number unless it is already full."""
        with self.ledger(user).open(newline="", encoding="utf-8") as stream:
            count = sum(1 for _ in csv.reader(stream))
        with self.ledger(user).open("a", newline="", encoding="utf-8") as stream:
            for row in rows:
                if len(row) == 3:
                    event, data, run_id = row
                    raw = data if isinstance(data, str) else json.dumps(data, sort_keys=True)
                    row = ["2", str(count), "2026-12-04T00:00:00+00:00", event, user, "", "", "", run_id, "", raw]
                csv.writer(stream).writerow(row)
                count += 1

    # ----------------------------------------------------------------- guard helpers
    def payload(self, tool="Agent", brief="do the work", session=SESSION, shape=None, **extra):
        shape = shape or ("codex" if tool.endswith("spawn_agent") else "claude")
        tool_input = ({"message": brief, "task_name": "worker", "fork_turns": "none"} if shape == "codex"
                      else {"prompt": brief, "subagent_type": "general-purpose", "model": "haiku"})
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input}
        data.update(extra)
        return data

    def codex_payload(self, task_name="worker", model=None, effort=None, message=ENCRYPTED, tool=CODEX_TOOL,
                      session=SESSION, **extra):
        """The live Codex shape: the brief (`message`) is encrypted; only task_name, model and effort are readable."""
        tool_input = {"message": message, "fork_turns": "none"}
        for key, value in (("task_name", task_name), ("model", model), ("reasoning_effort", effort)):
            if value is not None:
                tool_input[key] = value
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                "tool_name": tool, "tool_input": tool_input}
        data.update(extra)
        return data

    def claude_payload(self, brief="do the work", subagent_type="general-purpose", **kwargs):
        data = self.payload(brief=brief, **kwargs)
        if subagent_type is None:
            del data["tool_input"]["subagent_type"]
        else:
            data["tool_input"]["subagent_type"] = subagent_type
        return data

    def run_guard(self, payload, env=None, raw=None):
        stdin = raw if raw is not None else json.dumps(payload)
        result = subprocess.run([sys.executable, "-I", "-B", str(self.guard)], input=stdin, text=True,
                                capture_output=True, env=env or self.env, timeout=30)
        return result

    def fixture(self, name, **top):
        """A real payload captured in the 0.7.6 live tests, re-pointed at this test's project (session id kept)."""
        data = json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))
        data["cwd"] = str(self.root)
        data.update(top)
        return data

    def run_streamed(self, steps, hold=True, limit=15):
        """Feed stdin in timed steps ([(delay_seconds, text)]). Returns (elapsed_since_last_write, result)."""
        process = subprocess.Popen([sys.executable, "-I", "-B", str(self.guard)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        try:
            for delay, text in steps:
                time.sleep(delay)
                process.stdin.write(text.encode("utf-8"))
                process.stdin.flush()
            start = time.monotonic()
            if not hold:
                process.stdin.close()
            try:
                process.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                return None, (process.returncode, "", "")
            elapsed = time.monotonic() - start
            return elapsed, (process.returncode, process.stdout.read().decode(), process.stderr.read().decode())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    stream.close()
                except OSError:
                    pass

    def assertAllowed(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual((result.returncode, result.stdout.strip(), result.stderr), (0, "", ""))

    def denial(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue(result.stdout.strip(), "expected a deny, but the guard allowed the dispatch")
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"hookSpecificOutput"})
        body = output["hookSpecificOutput"]
        self.assertEqual(body["hookEventName"], "PreToolUse")
        self.assertEqual(body["permissionDecision"], "deny")
        reason = body["permissionDecisionReason"]
        self.assertLessEqual(len(reason.splitlines()), 14, reason)
        self.assertLessEqual(len(reason), 2200, reason)
        self.assertEqual(reason.splitlines()[0],
                         "Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:")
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

    def test_subagent_payload_in_unknown_or_off_session(self):
        # 0.7.6: a nested helper is guarded only when its session (or its own thread id) is on.
        self.enable("some-other-session")
        self.assertAllowed(self.payload(agent_id="helper-1", agent_type="general-purpose"))
        engine = self.enable()
        engine.set_enabled(SESSION, False)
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
        argv = shlex.split(next(line for line in reason.splitlines() if line.endswith(STDIN_PREPARE)))
        self.assertEqual(argv, ["python3", "-I", "-B", str(self.guard.parent / "performance.py"), "--root", str(self.root), "--user", "alice",
                                "--session", SESSION, "prepare", "-", "<<EOF"])
        self.assertNotIn("/tmp/optimax-request.json", reason)
        self.assertNotIn("cat >", reason)
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertIn("optimax-run: unscored (review|research)", reason)
        self.assertNotIn("native", reason)

    def test_unknown_run_id(self):
        reason = self.denial(self.payload(brief="x\noptimax-run: " + "0" * 32))
        self.assertIn("unknown in model-perf/alice-model-perf.csv", reason)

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
                self.assertIn("unscored (review|research)", reason)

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
        # A brief marker is read for Claude tools in either payload shape; Codex tools never read it (see
        # CodexAllowDenyTests.test_brief_markers_are_ignored_on_codex).
        for tool in CLAUDE_TOOLS:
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

    def test_marker_with_crlf(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.payload(brief="intro\r\noptimax-run: %s\r\nmore" % run["run_id"]))

    def test_valid_unscored_categories(self):
        for category in ("review", "research", "native"):  # 0.7.6: controller-error is no longer a Claude escape
            with self.subTest(category=category):
                self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)\ny" % category, "Explore"))

    def test_second_valid_marker_after_invalid_is_denied(self):
        run = self.prepare(self.engine_)  # 0.7.6: more than one distinct marker line denies
        reason = self.denial(self.payload(brief="optimax-run: unscored\noptimax-run: " + run["run_id"]))
        self.assertIn("keep exactly one optimax-run line", reason)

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


class ClaudeModelAndEffortTests(GuardCase):
    """0.7.6 N5: a Claude Agent call that carries `model` or `effort` must ask for what the marker's run reserved."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def call(self, run, **fields):
        data = self.payload(brief="Role: executor\noptimax-run: %s\nScope: x" % run["run_id"])
        data["tool_input"].pop("model", None)
        data["tool_input"].update(fields)
        return data

    def real_call(self, run, **fields):
        """The live general-purpose payload of WP7 (`model: haiku`, no effort), pointed at `run`."""
        data = self.fixture("claude-root-general-purpose-model-haiku", session_id=SESSION)
        data["tool_input"]["prompt"] = data["tool_input"]["prompt"].replace(
            "3f2496094ab241e5885ed3836073f398", run["run_id"])
        data["tool_input"].update(fields)
        return data

    def message(self, run, asked, alias, effort):
        return ("Marker run %s was prepared for %s %s, but this Agent call asks for %s. Pass model: %s (and effort: "
                "%s) or prepare a new run." % (run["run_id"], run["model_id"], run["effort"], asked, alias, effort))

    def test_the_live_payload_asking_haiku_is_allowed_for_a_haiku_run_and_denied_for_an_opus_run(self):
        haiku = self.prepare(self.engine_)
        self.assertEqual(haiku["family"], "haiku")
        self.assertAllowed(self.real_call(haiku))
        opus = self.engine_.prepare(SESSION, "claude", "executor", tier="design", models=MODELS, available_steps=STEPS)
        self.assertEqual((opus["family"], opus["effort"]), ("opus", "medium"))
        reason = self.denial(self.real_call(opus))
        self.assertIn(self.message(opus, "haiku", "opus", "medium"), reason.splitlines())

    def test_an_alias_or_a_full_id_naming_another_family_is_denied_the_same_family_is_allowed(self):
        run = self.engine_.prepare(SESSION, "claude", "executor", tier="high", models=MODELS, available_steps=STEPS)
        self.assertEqual(run["family"], "sonnet")
        for asked in ("sonnet", "Sonnet", " sonnet ", "claude-sonnet-5-5", "anthropic/claude-sonnet-5-5",
                      "claude-sonnet-5-5-20261201", "sonnet-test"):
            with self.subTest(allowed=asked):
                self.assertAllowed(self.call(run, model=asked))
        for asked in ("haiku", "opus", "fable", "claude-haiku-5-5", "claude-opus-5-5", "OPUS"):
            with self.subTest(denied=asked):
                reason = self.denial(self.call(run, model=asked))
                self.assertIn(self.message(run, asked, "sonnet", "high"), reason.splitlines())

    def test_every_claude_dispatch_tool_is_checked(self):
        run = self.prepare(self.engine_)
        for tool in CLAUDE_TOOLS:
            with self.subTest(tool=tool):
                data = self.call(run, model="sonnet")
                data["tool_name"] = tool
                self.assertIn("asks for sonnet", self.denial(data))

    def test_a_different_effort_is_denied_and_the_same_effort_in_any_spelling_is_allowed(self):
        run = self.prepare(self.engine_)
        self.assertEqual(run["effort"], "high")
        for asked in ("high", "High", " HIGH "):
            with self.subTest(allowed=asked):
                self.assertAllowed(self.call(run, model="haiku", effort=asked))
        self.assertAllowed(self.call(run, effort="high"))
        for asked in ("low", "medium", "max", "xhigh"):
            with self.subTest(denied=asked):
                reason = self.denial(self.call(run, model="haiku", effort=asked))
                self.assertIn("Marker run %s was prepared for haiku-test high, but this Agent call asks for effort %s. "
                              "Pass effort: high (and model: haiku) or prepare a new run." % (run["run_id"], asked),
                              reason.splitlines())
        reason = self.denial(self.call(run, effort="low"))  # an effort alone, without a model, is checked too
        self.assertIn("asks for effort low", reason)

    def test_the_effort_spellings_of_the_ladder_are_matched(self):
        run = self.engine_.prepare(SESSION, "claude", "executor", tier="medium", models=MODELS, available_steps=STEPS)
        self.assertEqual(run["effort"], "max")
        for asked in ("max", "MAX"):
            self.assertAllowed(self.call(run, effort=asked))
        self.denial(self.call(run, effort="xhigh"))

    def test_both_wrong_names_the_model_and_still_gives_the_right_effort(self):
        run = self.prepare(self.engine_)
        reason = self.denial(self.call(run, model="opus", effort="low"))
        self.assertIn(self.message(run, "opus", "haiku", "high"), reason.splitlines())

    def test_absent_unknown_or_unreadable_fields_change_nothing(self):
        run = self.engine_.prepare(SESSION, "claude", "executor", tier="design", models=MODELS, available_steps=STEPS)
        self.assertAllowed(self.call(run))
        self.assertAllowed(self.call(run, model=None, effort=None))
        for asked in ("inherit", "default", "", 5, ["haiku"], {"name": "haiku"}):
            with self.subTest(model=asked):
                self.assertAllowed(self.call(run, model=asked))
        for asked in ("", 3, ["low"]):
            with self.subTest(effort=asked):
                self.assertAllowed(self.call(run, effort=asked))

    def test_other_markers_and_other_hosts_are_unaffected(self):
        data = self.claude_payload("x\noptimax-run: unscored (review)\ny", "general-purpose")
        data["tool_input"].update(model="opus", effort="low")
        self.assertAllowed(data)
        codex = self.enable_codex()
        run = self.prepare_codex(codex)
        data = self.codex_payload(task_name="ox_%s_work" % run["run_id"][:12], model="gpt-6.1-terra", effort="low")
        data["tool_input"]["model"] = "haiku"  # not a Claude family check on Codex: the task name is the marker
        self.assertAllowed(data)

    def test_an_already_assessed_or_foreign_marker_keeps_its_own_message(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.call(run, model="opus"))
        self.assertIn("is already assessed; prepare a new run.", reason)
        self.assertNotIn("asks for", reason)


def data_run(case, data):
    """The prepared run a RoleAgentDispatchTests payload names."""
    for run in (case.haiku, case.sonnet, case.opus, case.advisor):
        if run["run_id"] in data["tool_input"]["prompt"]:
            return run
    raise AssertionError("no run in the payload")


class RoleAgentDispatchTests(GuardCase):
    """0.7.7 W1: a prepared Claude helper runs on an Optimax role agent, with the launch row's model and effort."""

    role_agents = True

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()
        self.haiku = self.prepare(self.engine_)  # tier low: haiku, high
        self.sonnet = self.engine_.prepare(SESSION, "claude", "executor", tier="high", models=MODELS,
                                           available_steps=STEPS)
        self.opus = self.engine_.prepare(SESSION, "claude", "executor", tier="design", models=MODELS,
                                         available_steps=STEPS)
        self.advisor = self.engine_.prepare(SESSION, "claude", "advisor", None, MODELS, [0, 1, 2, 3])
        self.assertEqual([r["family"] for r in (self.haiku, self.sonnet, self.opus, self.advisor)],
                         ["haiku", "sonnet", "opus", "opus"])

    def call(self, run, subagent_type="optimax:optimax-executor", **fields):
        data = self.payload(brief="Role: executor\noptimax-run: %s\nScope: x" % run["run_id"])
        data["tool_input"].pop("model", None)
        if subagent_type is None:
            data["tool_input"].pop("subagent_type")
        else:
            data["tool_input"]["subagent_type"] = subagent_type
        data["tool_input"].update(fields)
        return data

    def ready(self, run, subagent_type, **fields):
        """The dispatch with the launch row's own model alias and effort."""
        settings = dict(model=run["family"], effort=run["effort"])
        settings.update(fields)
        return self.call(run, subagent_type, **{k: v for k, v in settings.items() if v is not None})

    def prepared(self, run):
        return "Marker run %s was prepared for %s %s" % (run["run_id"], run["model_id"], run["effort"])

    def test_the_right_role_agent_with_the_launch_settings_is_allowed(self):
        for run, agent in ((self.haiku, "optimax-executor-haiku"), (self.sonnet, "optimax-executor"),
                           (self.opus, "optimax-executor"), (self.advisor, "optimax-advisor")):
            for spelling in ("optimax:" + agent, agent, "OPTIMAX:" + agent.upper(), " " + agent + " "):
                with self.subTest(agent=spelling, family=run["family"]):
                    self.assertAllowed(self.ready(run, spelling))
        for asked in ("claude-sonnet-5-5", "Sonnet", "sonnet-test", " sonnet "):  # any spelling of the family
            with self.subTest(model=asked):
                self.assertAllowed(self.ready(self.sonnet, "optimax:optimax-executor", model=asked, effort=" High "))

    def test_a_missing_model_or_effort_is_denied_with_the_launch_row_settings(self):
        agent = "optimax:optimax-executor"
        cases = (("model", "omits model"), ("effort", "omits effort"))
        for field, omits in cases:
            with self.subTest(omitted=field):
                data = self.ready(self.sonnet, agent, **{field: None})
                data["tool_input"].pop(field, None)
                reason = self.denial(data)
                self.assertIn("%s, but this Agent call to %s %s. Pass model: sonnet and effort: high, or prepare a new "
                              "run only if the role or tier is wrong." % (self.prepared(self.sonnet), agent, omits), reason.splitlines())
        reason = self.denial(self.call(self.sonnet))
        self.assertIn("%s, but this Agent call to %s omits model and effort. Pass model: sonnet and effort: high, or "
                      "prepare a new run only if the role or tier is wrong." % (self.prepared(self.sonnet), agent), reason.splitlines())
        for blank in ("", "  ", None, 5, ["sonnet"]):  # an unusable value is as good as none
            with self.subTest(model=blank):
                data = self.ready(self.sonnet, agent)
                data["tool_input"]["model"] = blank
                self.assertIn("omits model", self.denial(data))
        for blank in ("", None, 3):
            with self.subTest(effort=blank):
                data = self.ready(self.sonnet, agent)
                data["tool_input"]["effort"] = blank
                self.assertIn("omits effort", self.denial(data))

    def test_a_model_or_effort_that_differs_from_the_launch_row_is_denied(self):
        agent = "optimax:optimax-executor"
        for asked in ("opus", "fable", "haiku", "inherit", "default", "claude-opus-5-5"):
            with self.subTest(model=asked):
                reason = self.denial(self.ready(self.sonnet, agent, model=asked))
                self.assertIn("%s, but this Agent call to %s asks for model %s. Pass model: sonnet and effort: high, "
                              "or prepare a new run only if the role or tier is wrong." % (self.prepared(self.sonnet), agent, asked), reason.splitlines())
        for asked in ("low", "medium", "xhigh", "max"):
            with self.subTest(effort=asked):
                reason = self.denial(self.ready(self.sonnet, agent, effort=asked))
                self.assertIn("%s, but this Agent call to %s asks for effort %s. Pass model: sonnet and effort: high, "
                              "or prepare a new run only if the role or tier is wrong." % (self.prepared(self.sonnet), agent, asked), reason.splitlines())
        reason = self.denial(self.ready(self.opus, "optimax-executor", model="sonnet", effort="high"))
        self.assertIn("%s, but this Agent call to optimax-executor asks for model sonnet and effort high. Pass model: "
                      "opus and effort: medium, or prepare a new run only if the role or tier is wrong." % self.prepared(self.opus),
                      reason.splitlines())

    def test_the_settings_rules_cover_every_claude_dispatch_tool_and_nested_helpers(self):
        for tool in CLAUDE_TOOLS:
            with self.subTest(tool=tool):
                data = self.call(self.sonnet)
                data["tool_name"] = tool
                self.assertIn("omits model and effort", self.denial(data))
        data = self.call(self.sonnet, agent_id="helper-1")
        self.assertIn("omits model and effort", self.denial(data))

    def test_a_generic_agent_type_is_denied_and_the_role_agent_is_named(self):
        for run, agent in ((self.haiku, "optimax:optimax-executor-haiku"), (self.sonnet, "optimax:optimax-executor"),
                           (self.opus, "optimax:optimax-executor"), (self.advisor, "optimax:optimax-advisor")):
            for generic, used in (("general-purpose", "subagent_type general-purpose"), ("claude", "subagent_type claude"),
                                  ("General-Purpose", "subagent_type General-Purpose"), (None, "no subagent_type"),
                                  ("", "no subagent_type")):
                with self.subTest(family=run["family"], role=run["role"], generic=generic):
                    reason = self.denial(self.ready(run, generic))
                    self.assertIn("%s, but this Agent call uses %s. Use subagent_type: %s with model: %s and effort: "
                                  "%s, or prepare a new run only if the role or tier is wrong." % (self.prepared(run), used, agent, run["family"],
                                                                 run["effort"]), reason.splitlines())

    def test_a_generic_type_is_denied_even_when_the_call_has_no_settings(self):
        reason = self.denial(self.call(self.sonnet, "general-purpose"))
        self.assertIn("Use subagent_type: optimax:optimax-executor with model: sonnet and effort: high", reason)

    def test_the_reviewer_role_names_the_reviewer_agent(self):
        for family, agent in (("sonnet", "optimax:optimax-reviewer"), ("haiku", "optimax:optimax-reviewer-haiku")):
            run = dict(role="reviewer", platform="claude", session=SESSION, session_generation="g" * 32,
                       family=family, model_id=family + "-test", effort="high", tier="medium")
            self.write_ledger("alice", [self.session_entry(), ("launch", run, "r" * 32)])
            data = self.call(dict(run, run_id="r" * 32), "general-purpose")
            with self.subTest(family=family):
                self.assertIn("Use subagent_type: %s with model: %s and effort: high" % (agent, family),
                              self.denial(data))

    def test_other_agent_types_stay_allowed_for_a_prepared_run(self):
        for other in ("worker", "Bash", "Explore", "some-plugin:other-agent", "optimax-unknown"):
            with self.subTest(subagent_type=other):
                self.assertAllowed(self.ready(self.sonnet, other))
        for odd in (5, ["claude"], {"name": "claude"}):  # unreadable: any doubt allows
            with self.subTest(subagent_type=odd):
                self.assertAllowed(self.ready(self.sonnet, odd))

    def test_a_haiku_launch_on_a_standard_role_agent_is_denied(self):
        reason = self.denial(self.ready(self.haiku, "optimax:optimax-executor"))
        self.assertIn("%s, but optimax:optimax-executor compacts at 150k and Haiku costs 5x above 100k. Use "
                      "subagent_type: optimax:optimax-executor-haiku, or prepare a new run only if the role or tier is wrong." % self.prepared(self.haiku),
                      reason.splitlines())
        reason = self.denial(self.call(self.haiku, "optimax:optimax-executor"))  # the agent is wrong before the settings
        self.assertNotIn("omits", reason)
        self.assertAllowed(self.ready(self.haiku, "optimax:optimax-executor-haiku"))

    def test_a_role_agent_of_another_role_is_denied_and_the_right_agent_is_named(self):
        for run, agent, wanted in ((self.advisor, "optimax:optimax-executor", "optimax:optimax-advisor"),
                                   (self.advisor, "optimax-reviewer", "optimax:optimax-advisor"),
                                   (self.advisor, "optimax-executor-haiku", "optimax:optimax-advisor"),
                                   (self.sonnet, "optimax:optimax-reviewer", "optimax:optimax-executor"),
                                   (self.sonnet, "optimax:optimax-advisor", "optimax:optimax-executor"),
                                   (self.haiku, "optimax-reviewer", "optimax:optimax-executor-haiku"),
                                   (self.haiku, "optimax:optimax-advisor", "optimax:optimax-executor-haiku")):
            with self.subTest(role=run["role"], family=run["family"], agent=agent):
                reason = self.denial(self.ready(run, agent))
                self.assertIn("%s for the %s role, but this Agent call uses %s. Use subagent_type: %s with model: %s "
                              "and effort: %s, or prepare a new run only if the role or tier is wrong." % (self.prepared(run), run["role"], agent.strip(),
                                                                         wanted, run["family"], run["effort"]),
                              reason.splitlines())

    def test_a_reviewer_launch_row_is_allowed_on_the_reviewer_agent(self):
        # prepare writes only executor and advisor rows; a reviewer row (hand-written) maps the same way in both branches
        for family, agent, other in (("sonnet", "optimax:optimax-reviewer", "optimax:optimax-executor"),
                                     ("haiku", "optimax-reviewer-haiku", "optimax:optimax-executor-haiku")):
            run = dict(role="reviewer", platform="claude", session=SESSION, session_generation="g" * 32,
                       family=family, model_id=family + "-test", effort="high", tier="medium")
            self.write_ledger("alice", [self.session_entry(), ("launch", run, "r" * 32)])
            run = dict(run, run_id="r" * 32)
            with self.subTest(family=family):
                self.assertAllowed(self.ready(run, agent))
                self.assertIn("Use subagent_type: optimax:optimax-reviewer", self.denial(self.ready(run, other)))

    def test_a_haiku_advisor_launch_is_allowed_on_the_advisor_agent(self):
        # S4, documented: every Claude Advisor ladder is Opus or Fable, so prepare never makes a Haiku advisor launch;
        # the advisor has no -haiku variant, so a hand-written Haiku advisor row is allowed on optimax-advisor.
        run = dict(role="advisor", platform="claude", session=SESSION, session_generation="g" * 32,
                   family="haiku", model_id="haiku-test", effort="high", tier=None)
        self.write_ledger("alice", [self.session_entry(), ("launch", run, "r" * 32)])
        self.assertAllowed(self.ready(dict(run, run_id="r" * 32), "optimax:optimax-advisor"))

    def test_a_non_haiku_launch_on_a_haiku_role_agent_is_denied(self):
        for run, agent in ((self.sonnet, "optimax:optimax-executor"), (self.opus, "optimax:optimax-executor")):
            with self.subTest(family=run["family"]):
                reason = self.denial(self.ready(run, "optimax:optimax-executor-haiku"))
                self.assertIn("%s, but optimax:optimax-executor-haiku is the Haiku variant. Use subagent_type: %s, or "
                              "prepare a new run only if the role or tier is wrong." % (self.prepared(run), agent), reason.splitlines())

    def test_an_advisor_launch_on_a_haiku_variant_is_denied(self):
        reason = self.denial(self.ready(self.advisor, "optimax-executor-haiku"))
        self.assertIn("Use subagent_type: optimax:optimax-advisor", reason)

    def test_unscored_escapes_are_unchanged(self):
        brief = "x\noptimax-run: unscored (%s)"
        for agent in ("general-purpose", None):
            with self.subTest(agent=agent, category="review"):
                self.assertAllowed(self.claude_payload(brief % "review", agent))
        for agent, model in (("optimax:optimax-reviewer", "sonnet"), ("optimax-reviewer-haiku", "haiku"),
                             ("optimax:optimax-executor", "opus")):  # a role agent carries model and effort (F1-4)
            with self.subTest(agent=agent, category="review"):
                data = self.claude_payload(brief % "review", agent)
                data["tool_input"].update(model=model, effort="high")
                self.assertAllowed(data)
        for agent in READ_ONLY_TYPES:
            self.assertAllowed(self.claude_payload(brief % "research", agent))
        for category in ("research", "native"):
            for agent in ("general-purpose", "optimax:optimax-executor", None):
                with self.subTest(agent=agent, category=category):
                    data = self.claude_payload(brief % category, agent)
                    data["tool_input"].update(model="sonnet", effort="high")
                    self.assertIn("This agent type can edit files", self.denial(data))

    def test_other_marker_problems_keep_their_own_message(self):
        self.assess(self.sonnet, self.engine_)
        reason = self.denial(self.call(self.sonnet, "general-purpose"))
        self.assertIn("is already assessed; prepare a new run.", reason)
        self.assertNotIn("Use subagent_type", reason)

    def test_the_role_agent_line_comes_first(self):
        # S4 (0.7.7 final review): the line that names the agent to use is read before the prepare block.
        for data in (self.ready(self.sonnet, "general-purpose"), self.call(self.sonnet),
                     self.ready(self.haiku, "optimax:optimax-executor")):
            lines = self.denial(data).splitlines()
            with self.subTest(line=lines[1]):
                self.assertTrue(lines[1].startswith(self.prepared(data_run(self, data))), lines)
                self.assertTrue(lines[1].endswith(", or prepare a new run only if the role or tier is wrong."), lines)
        nested = self.call(self.sonnet, agent_id="helper-1")
        lines = self.denial(nested).splitlines()
        self.assertTrue(lines[1].startswith(self.prepared(self.sonnet)), lines)

    def test_codex_dispatches_are_unaffected(self):
        codex = self.enable_codex(session="sess-codex")
        run = self.prepare_codex(codex, session="sess-codex")
        data = self.codex_payload(task_name="ox_%s_work" % run["run_id"][:12], session="sess-codex")
        self.assertAllowed(data)

    def test_a_launch_row_without_usable_settings_fails_open(self):
        base = dict(role="executor", platform="claude", session=SESSION, session_generation="g" * 32, tier="low")
        for name, extra in (("no family or model", {}), ("number family", dict(family=3, model_id=4, effort=5)),
                            ("no role", dict(role=None, family="sonnet", model_id="sonnet-test", effort="high")),
                            ("odd role", dict(role=["executor"], family="sonnet", model_id="s", effort="high")),
                            ("odd family", dict(family="gpt", model_id="gpt-6", effort="high"))):
            row = dict(base, **extra)
            self.write_ledger("alice", [self.session_entry(), ("launch", row, "r" * 32)])
            with self.subTest(name):
                self.assertAllowed(self.call(dict(row, run_id="r" * 32), "general-purpose"))

    def test_an_unexpected_error_in_the_role_rules_fails_open(self):
        # A launch row whose strings are huge or hostile never raises out of the guard.
        row = dict(role="executor", platform="claude", session=SESSION, session_generation="g" * 32, tier="low",
                   family="sonnet", model_id="m" * 100000, effort="\u0000" * 50)
        self.write_ledger("alice", [self.session_entry(), ("launch", row, "r" * 32)])
        result = self.run_guard(self.call(dict(row, run_id="r" * 32), "optimax:optimax-executor"))
        self.assertEqual((result.returncode, result.stderr), (0, ""))


class UnscoredRoleAgentTests(GuardCase):
    """F3-4 and F1-4 (0.7.7 final review): an unscored call on an Optimax role agent. The read-only role agents
    (reviewer, reviewer-haiku, advisor) accept `research` and `native`; every unscored call on a role agent carries
    `model` and `effort`, and the Haiku pairing applies (the advisor is exempt)."""

    role_agents = True
    brief = "Review the diff\noptimax-run: unscored (%s)"

    def setUp(self):
        super().setUp()
        self.enable()

    def call(self, category, agent, **fields):
        data = self.claude_payload(self.brief % category, agent)
        data["tool_input"].pop("model", None)
        data["tool_input"].update({key: value for key, value in fields.items() if value is not None})
        return data

    def test_research_and_native_are_allowed_on_the_read_only_role_agents(self):
        for agent, model in (("reviewer", "sonnet"), ("reviewer-haiku", "haiku"), ("advisor", "opus"),
                             ("advisor", "haiku")):
            for spelling in ("optimax:optimax-" + agent, "optimax-" + agent, "OPTIMAX:OPTIMAX-" + agent.upper(),
                             " optimax-%s " % agent):
                for category in ("research", "native", "review"):
                    with self.subTest(agent=spelling, model=model, category=category):
                        self.assertAllowed(self.call(category, spelling, model=model, effort="high"))

    def test_research_on_an_executor_role_agent_still_needs_a_prepared_run(self):
        for agent, model in (("optimax:optimax-executor", "sonnet"), ("optimax-executor-haiku", "haiku")):
            for category in ("research", "native"):
                with self.subTest(agent=agent, category=category):
                    self.assertIn("This agent type can edit files",
                                  self.denial(self.call(category, agent, model=model, effort="high")))

    def test_a_role_agent_without_model_or_effort_is_denied(self):
        reason = self.denial(self.call("review", "optimax:optimax-reviewer-haiku"))
        line = ("This unscored Agent call to optimax:optimax-reviewer-haiku omits model and effort, so it would inherit "
                "the parent's settings. Pass model: haiku and effort: <level>.")
        self.assertIn(line, reason.splitlines())
        self.assertEqual(reason.splitlines()[1], line)  # the fix is read first (S4)
        reason = self.denial(self.call("research", "optimax-reviewer-haiku", effort="low"))
        self.assertIn("This unscored Agent call to optimax:optimax-reviewer-haiku omits model, so it would inherit the "
                      "parent's settings. Pass model: haiku and effort: low.", reason.splitlines())
        reason = self.denial(self.call("review", "optimax:optimax-reviewer", model="sonnet"))
        self.assertIn("This unscored Agent call to optimax:optimax-reviewer omits effort, so it would inherit the "
                      "parent's settings. Pass model: sonnet and effort: <level>.", reason.splitlines())
        reason = self.denial(self.call("review", "optimax:optimax-reviewer"))
        self.assertIn("This unscored Agent call to optimax:optimax-reviewer omits model and effort, so it would inherit "
                      "the parent's settings. Pass model: <sonnet|opus|fable> and effort: <level> (a Haiku model uses "
                      "optimax:optimax-reviewer-haiku).", reason.splitlines())
        reason = self.denial(self.call("research", "optimax:optimax-advisor"))
        self.assertIn("This unscored Agent call to optimax:optimax-advisor omits model and effort, so it would inherit "
                      "the parent's settings. Pass model: <family> and effort: <level>.", reason.splitlines())
        reason = self.denial(self.call("review", "optimax-executor", model="opus"))
        self.assertIn("omits effort", reason)
        for blank in ("", "  ", 5, ["haiku"]):
            with self.subTest(model=blank):
                data = self.call("review", "optimax:optimax-reviewer-haiku", effort="high")
                data["tool_input"]["model"] = blank
                self.assertIn("omits model", self.denial(data))

    def test_the_haiku_pairing_applies(self):
        reason = self.denial(self.call("review", "optimax:optimax-reviewer-haiku", model="sonnet", effort="high"))
        line = ("This unscored Agent call asks for model sonnet, but optimax:optimax-reviewer-haiku is the Haiku "
                "variant. Use subagent_type: optimax:optimax-reviewer with model: sonnet and effort: high.")
        self.assertIn(line, reason.splitlines())
        self.assertEqual(reason.splitlines()[1], line)
        reason = self.denial(self.call("research", "optimax-reviewer", model="claude-haiku-4-5", effort="low"))
        self.assertIn("This unscored Agent call asks for model claude-haiku-4-5, but optimax:optimax-reviewer compacts "
                      "at 150k and Haiku costs 5x above 100k. Use subagent_type: optimax:optimax-reviewer-haiku with "
                      "model: haiku and effort: low.", reason.splitlines())
        reason = self.denial(self.call("review", "optimax:optimax-executor", model="haiku", effort="high"))
        self.assertIn("Use subagent_type: optimax:optimax-executor-haiku with model: haiku and effort: high.", reason)
        self.assertAllowed(self.call("review", "optimax:optimax-reviewer-haiku", model="haiku", effort="high"))
        self.assertAllowed(self.call("review", "optimax:optimax-advisor", model="haiku", effort="high"))

    def test_a_model_of_no_claude_family_is_denied(self):
        for asked in ("inherit", "default"):
            with self.subTest(model=asked):
                reason = self.denial(self.call("review", "optimax:optimax-reviewer", model=asked, effort="high"))
                self.assertIn("This unscored Agent call to optimax:optimax-reviewer asks for model %s, which names no "
                              "Claude family. Pass model: <sonnet|opus|fable> and effort: high (a Haiku model uses "
                              "optimax:optimax-reviewer-haiku)." % asked, reason.splitlines())

    def test_other_agent_types_are_unchanged(self):
        self.assertAllowed(self.call("review", "general-purpose"))
        self.assertAllowed(self.call("review", None))
        self.assertAllowed(self.call("review", "some-plugin:reviewer"))
        self.assertAllowed(self.call("research", "Explore"))
        for odd in (5, ["optimax-reviewer"]):  # unreadable: any doubt allows the review escape
            with self.subTest(subagent_type=odd):
                self.assertAllowed(self.call("review", odd))


class SkillOnlyInstallTests(GuardCase):
    """Without <plugin root>/agents/<name>.md the guard keeps its 0.7.6 behaviour: a skill-only install is not bricked."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()
        self.run_ = self.engine_.prepare(SESSION, "claude", "executor", tier="high", models=MODELS, available_steps=STEPS)
        self.plugin = Path(self.temp.name).resolve() / "plugin"
        (self.plugin / "skills" / "optimax").mkdir(parents=True)
        os.symlink(SCRIPTS, self.plugin / "skills" / "optimax" / "scripts", target_is_directory=True)
        self.guard = self.plugin / "skills" / "optimax" / "scripts" / "dispatch_guard.py"

    def agent(self, name):
        (self.plugin / "agents").mkdir(exist_ok=True)
        (self.plugin / "agents" / (name + ".md")).write_text("---\nname: %s\n---\n" % name, encoding="utf-8")

    def generic(self, subagent_type="general-purpose"):
        data = self.claude_payload("optimax-run: " + self.run_["run_id"], subagent_type)
        data["tool_input"].pop("model")
        return data

    def test_without_the_agent_files_a_generic_type_is_allowed(self):
        for subagent_type in ("general-purpose", "claude", None):
            with self.subTest(subagent_type=subagent_type):
                self.assertAllowed(self.generic(subagent_type))

    def test_only_the_missing_role_agent_is_exempt(self):
        self.agent("optimax-executor")
        self.assertIn("optimax:optimax-executor", self.denial(self.generic()))
        advisor = self.engine_.prepare(SESSION, "claude", "advisor", None, MODELS, [0, 1, 2, 3])
        data = self.claude_payload("optimax-run: " + advisor["run_id"], "general-purpose")
        data["tool_input"].pop("model")
        self.assertAllowed(data)
        self.agent("optimax-advisor")
        self.assertIn("optimax:optimax-advisor", self.denial(data))

    def test_the_guard_reads_the_agent_files_next_to_its_own_location(self):
        self.agent("optimax-executor-haiku")  # a sonnet launch needs the standard agent, which is absent
        self.assertAllowed(self.generic())
        self.agent("optimax-executor")
        self.denial(self.generic())

    def test_a_directory_named_like_the_agent_file_does_not_count(self):
        (self.plugin / "agents" / "optimax-executor.md").mkdir(parents=True)
        self.assertAllowed(self.generic())


class MarkerGrammarTests(GuardCase):
    """B9: a marker is a line that is exactly `optimax-run: <value>` (see the module docstring)."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()
        self.run = self.prepare(self.engine_)
        self.run_id = self.run["run_id"]
        self.line = "optimax-run: " + self.run_id

    def accepts(self, brief, **kwargs):
        self.assertAllowed(self.payload(brief=brief, **kwargs))

    def rejects(self, brief, hint=True):
        reason = self.denial(self.payload(brief=brief))
        if hint:
            self.assertIn("the line must be exactly: optimax-run: <run_id>", reason)
        return reason

    def test_accepted_spellings(self):
        for label, brief in (("plain", self.line), ("after text", "Role: executor\n" + self.line + "\nScope: x"),
                             ("one space", " " + self.line), ("three spaces", "   " + self.line),
                             ("trailing blanks", self.line + " \t "), ("wrapping backticks", "`" + self.line + "`"),
                             ("indented backticks", "  `" + self.line + "`  "), ("crlf", "a\r\n" + self.line + "\r\nb"),
                             ("final line", "a\n" + self.line), ("repeated line", self.line + "\nx\n" + self.line),
                             ("tab after colon", "optimax-run:\t" + self.run_id), ("two spaces", "optimax-run:  " + self.run_id)):
            with self.subTest(label=label):
                self.accepts(brief)

    def test_rejected_spellings_get_the_near_miss_hint(self):
        for label, brief in (("dash bullet", "- " + self.line), ("star bullet", "* " + self.line),
                             ("plus bullet", "+ " + self.line), ("numbered", "1. " + self.line),
                             ("blockquote", "> " + self.line), ("nested quote", ">> " + self.line),
                             ("bold", "**" + self.line + "**"), ("heading", "# " + self.line),
                             ("four spaces", "    " + self.line), ("tab indent", "\t" + self.line),
                             ("trailing text", self.line + " (executor)"),
                             ("trailing word", self.line + " please"), ("upper case", "Optimax-Run: " + self.run_id),
                             ("space before colon", "optimax-run : " + self.run_id), ("half backtick", "`" + self.line),
                             ("double backticks", "``" + self.line + "``"), ("prose", "use optimax-run: %s here" % self.run_id),
                             ("quoted prose", "write `optimax-run: <id>` first"), ("no value", "optimax-run:"),
                             ("italic", "_" + self.line + "_"), ("html", "<b>" + self.line + "</b>")):
            with self.subTest(label=label):
                self.rejects("intro\n" + brief + "\noutro")

    def test_trailing_period_names_the_unknown_run_exactly(self):
        reason = self.rejects(self.line + ".", hint=False)  # `<id>.` is a well-formed but unknown run id
        self.assertIn("Marker run %s. is unknown in model-perf/alice-model-perf.csv; copy the run_id from the prepare "
                      "output exactly." % self.run_id, reason)

    def test_fenced_marker_is_ignored(self):
        for label, brief in (("backtick fence", "```\n%s\n```" % self.line), ("info string", "```text\n%s\n```" % self.line),
                             ("tilde fence", "~~~\n%s\n~~~" % self.line), ("long fence", "````\n%s\n````" % self.line),
                             ("indented fence", "   ```\n%s\n   ```" % self.line),
                             ("unclosed fence", "```\nexample\n%s" % self.line),
                             ("inner shorter fence", "````\n```\n%s\n```\n````" % self.line)):
            with self.subTest(label=label):
                self.rejects(brief)

    def test_marker_outside_and_after_a_fence_counts(self):
        self.accepts("```\ncode\n```\n" + self.line)
        self.accepts(self.line + "\n```\ncode\n```")
        self.accepts("~~~\n```\n~~~\n" + self.line)  # a ``` line inside a ~~~ fence does not close it
        self.accepts("inline ``` is not a fence\n" + self.line)

    def test_only_top_level_string_fields_are_read(self):
        data = self.payload()
        data["tool_input"] = {"prompt": "work", "description": self.line, "subagent_type": "general-purpose"}
        reason = self.denial(data)
        self.assertIn("the line must be exactly", reason)
        data["tool_input"] = {"prompt": "work", "meta": {"note": self.line}, "tags": [self.line]}
        self.denial(data)
        data["tool_input"] = {"prompt": "work", "note": self.line}
        self.assertAllowed(data)  # any other top-level string field is read
        data["tool_input"] = {"items": [{"type": "text", "text": self.line}]}
        self.assertAllowed(data)
        data["tool_input"] = {"items": [{"type": "text", "other": self.line}, {"text": ["x", self.line]}]}
        self.denial(data)

    def test_more_than_one_distinct_marker_denies(self):
        other = self.prepare(self.engine_)
        reason = self.denial(self.payload(brief="%s\noptimax-run: %s" % (self.line, other["run_id"])))
        self.assertIn("keep exactly one optimax-run line", reason)
        reason = self.denial(self.payload(brief="%s\noptimax-run: unscored (review)" % self.line))
        self.assertIn("keep exactly one optimax-run line", reason)

    def test_deny_prints_the_marker_line_alone_without_backticks(self):
        reason = self.denial(self.claude_payload())
        self.assertIn("optimax-run: <run_id>", reason.splitlines())
        self.assertNotIn("`optimax-run: <run_id>`", reason)

    def test_real_payload_markers_are_accepted_and_prose_mentions_ignored(self):
        for name in ("claude-root-with-marker", "claude-root-marker-with-inline-mention",
                     "claude-root-marker-with-inline-mention-2"):
            with self.subTest(name=name):
                data = self.fixture(name)
                engine = self.enable(data["session_id"])
                run = self.prepare(engine, data["session_id"])
                lines = data["tool_input"]["prompt"].split("\n")
                self.assertTrue(lines[0].startswith("optimax-run: "))
                lines[0] = "optimax-run: " + run["run_id"]
                data["tool_input"]["prompt"] = "\n".join(lines)
                self.assertAllowed(data)
                data["tool_input"]["prompt"] = "\n".join(lines[1:])
                self.denial(data)  # without the marker line the inline prose mentions do not count


class ClaudeUnscoredTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_model_without_marker_is_denied(self):
        self.prepare(self.engine_)  # a pending reservation does not stand in for the brief marker
        data = self.claude_payload()
        self.assertEqual(data["tool_input"]["model"], "haiku")
        self.denial(data)

    def test_research_and_native_need_a_read_only_agent_type(self):
        for category in ("research", "native"):
            for subagent_type in ("general-purpose", "Bash", "", "worker", None):
                with self.subTest(category=category, subagent_type=subagent_type):
                    reason = self.denial(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))
                    self.assertIn("This agent type can edit files: prepare it, or use a read-only agent type "
                                  "(Explore, Plan, claude-code-guide, web-fetch, optimax:optimax-reviewer, "
                                  "optimax:optimax-reviewer-haiku, optimax:optimax-advisor).", reason)

    def test_research_and_native_allowed_for_read_only_types(self):
        for category in ("research", "native"):
            for subagent_type in READ_ONLY_TYPES + ("explore", "PLAN", "Web-Fetch"):
                with self.subTest(category=category, subagent_type=subagent_type):
                    self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))

    def test_review_is_unaffected_by_agent_type(self):
        for subagent_type in ("general-purpose", None, "Explore"):
            with self.subTest(subagent_type=subagent_type):
                self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (review)", subagent_type))

    def test_prepared_marker_unaffected_by_agent_type(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.claude_payload("optimax-run: " + run["run_id"], "general-purpose"))

    def test_deny_text_is_claude_specific(self):
        reason = self.denial(self.claude_payload())
        lines = reason.splitlines()
        self.assertTrue(lines[1].startswith("python3 -I -B ") and lines[1].endswith(STDIN_PREPARE), lines[1])
        self.assertEqual(json.loads(lines[2])["platform"], "claude")
        self.assertEqual(lines[3], "EOF")
        self.assertEqual(lines[4], "Then put the run_id from its output on its own line in the brief, exactly:")
        self.assertEqual(lines[5], "optimax-run: <run_id>")
        self.assertEqual(lines[6], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[7], "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
                                   "claude-code-guide or web-fetch), use instead: "
                                   "optimax-run: unscored (review|research)")
        self.assertTrue(lines[8].startswith("Stop the guard for this session: python3 -I -B "), lines[8])
        self.assertTrue(lines[8].endswith(" --session %s off" % SESSION), lines[8])
        self.assertEqual(len(lines), 9, reason)
        self.assertNotIn("ox_", reason)
        self.assertNotIn("`", reason)

    def test_request_example_is_a_json_line_in_the_heredoc(self):
        placeholder = json.loads(self.denial(self.claude_payload()).splitlines()[2])
        self.assertEqual(placeholder["platform"], "claude")
        self.assertEqual(placeholder["role"], "executor")
        self.assertEqual(placeholder["tier"], "<low|medium|high|design>")
        self.assertEqual(placeholder["models"], {"<family>": "<model id>"})
        self.prepare(self.engine_)
        filled = json.loads(self.denial(self.claude_payload()).splitlines()[2])
        self.assertEqual((filled["platform"], filled["role"], filled["models"], filled["available_steps"]),
                         ("claude", "executor", MODELS, STEPS))
        self.assertEqual(filled["tier"], "<low|medium|high|design>")

    def test_example_is_never_built_from_an_advisor_launch(self):
        self.engine_.prepare(SESSION, "claude", "advisor", None, MODELS, [0, 1, 2, 3])
        example = json.loads(self.denial(self.claude_payload()).splitlines()[2])
        self.assertEqual(example["models"], {"<family>": "<model id>"})
        self.assertNotEqual(example["available_steps"], [0, 1, 2, 3])
        self.prepare(self.engine_)  # an executor launch after the advisor one
        example = json.loads(self.denial(self.claude_payload()).splitlines()[2])
        self.assertEqual(example["available_steps"], STEPS)

    def test_problem_line_sits_between_instructions_and_escape(self):
        lines = self.denial(self.claude_payload("optimax-run: " + "0" * 32)).splitlines()
        self.assertEqual(len(lines), 10)
        self.assertEqual(lines[7], "Marker run %s is unknown in model-perf/alice-model-perf.csv; copy the run_id from the "
                                   "prepare output exactly." % ("0" * 32))
        self.assertTrue(lines[8].startswith("Only for a non-implementation helper"))
        self.assertTrue(lines[9].startswith("Stop the guard for this session: "))

    def test_problem_lines(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        for brief, expected in (
                ("optimax-run: unscored", "`optimax-run: unscored` needs a category: review or research."),
                ("optimax-run: " + run["run_id"], "Marker run %s is already assessed; prepare a new run." % run["run_id"]),
                ("see optimax-run: x", "No marker line found; the line must be exactly: optimax-run: <run_id> (alone on "
                                      "its line, outside code fences)."),
                ("optimax-run: %s\noptimax-run: unscored (review)" % run["run_id"],
                 "Found more than one optimax-run marker: keep exactly one optimax-run line.")):
            with self.subTest(brief=brief):
                self.assertIn(expected, self.denial(self.payload(brief=brief)).splitlines())

    def test_quoting_survives_hostile_paths(self):
        hostile = self.root.parent / 'we ird "q" $HOME `x` \'s'
        hostile.mkdir()
        self.root = hostile
        self.enable()
        reason = self.denial(self.payload())
        for line in (line for line in reason.splitlines() if line.endswith((STDIN_PREPARE, " off"))):
            argv = shlex.split(line.replace("Stop the guard for this session: ", ""))
            self.assertEqual(argv[4:10], ["--root", str(hostile), "--user", "alice", "--session", SESSION], line)
            self.assertEqual(argv[3], str(self.guard.parent / "performance.py"))

    def test_off_command_is_named_last(self):
        self.assertEqual(self.denial(self.payload()).splitlines()[-1].split(" ")[:5],
                         ["Stop", "the", "guard", "for", "this"])

    def test_quote_helper_for_windows_paths(self):
        import dispatch_guard
        self.assertEqual(dispatch_guard._quote("C:\\Program Files\\x\\p.py", "<p>", windows=True),
                         '"C:\\Program Files\\x\\p.py"')
        for hostile in ('C:\\a"b', "C:\\100%\\x"):
            self.assertEqual(dispatch_guard._quote(hostile, "<p>", windows=True), "<p>")
        self.assertEqual(dispatch_guard._quote("/a b/'c", "<p>", windows=False), shlex.quote("/a b/'c"))

    def test_windows_text_uses_double_quotes_and_no_heredoc(self):
        import dispatch_guard
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan)
        judged = [(None, [], [])]
        text = dispatch_guard._deny_reason("C:\\Users\\a b\\proj", "S", "C:\\plug in\\scripts", "claude", [holder],
                                           judged, windows=True)
        self.assertIn('--root "C:\\Users\\a b\\proj" --user "alice" --session "S" prepare request.json', text)
        self.assertIn('python3 -I -B "C:\\plug in\\scripts', text)
        self.assertNotIn("cat >", text)
        self.assertIn("Save this request as request.json:", text)
        hostile = dispatch_guard._deny_reason("C:\\100%\\proj", "S", "C:\\x", "claude", [holder], judged, windows=True)
        self.assertIn("--root <project-root>", hostile)

    def test_final_texts_are_short(self):
        self.prepare(self.engine_)
        self.assertLess(len(self.denial(self.claude_payload())), 1700)


class ControllerErrorEscapeTests(GuardCase):
    """0.7.6: `optimax-run: unscored (controller-error)` is no longer a Claude escape; the deny gives one hint line."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_controller_error_is_denied_for_every_agent_type(self):
        for subagent_type in ("general-purpose", None, "Explore", "Plan", "claude-code-guide", "worker", "opus55-high"):
            with self.subTest(subagent_type=subagent_type):
                self.denial(self.claude_payload("x\noptimax-run: unscored (controller-error)", subagent_type))

    def test_controller_error_deny_is_the_normal_text_plus_one_hint_line(self):
        lines = self.denial(self.claude_payload("x\noptimax-run: unscored (controller-error)")).splitlines()
        self.assertEqual(len(lines), 10, lines)
        self.assertEqual(sum(line.startswith("controller-error is no longer") for line in lines), 1, lines)
        self.assertTrue(lines[9].startswith("Stop the guard for this session: python3 -I -B "), lines[9])
        off = lines[9][len("Stop the guard for this session: "):]
        self.assertTrue(off.endswith(" --session %s off" % SESSION), off)
        doctor = off[:-len(" off")] + " doctor"
        self.assertEqual(lines[7], "controller-error is no longer an escape: if the controller fails, run `%s` for this "
                                   "session or `%s`" % (off, doctor))
        self.assertTrue(lines[8].endswith("use instead: optimax-run: unscored (review|research)"), lines[8])

    def test_controller_error_hint_for_a_nested_helper_never_offers_off(self):
        data = self.claude_payload("x\noptimax-run: unscored (controller-error)")
        data.update(agent_id="agent-lead-1", agent_type="general-purpose")
        reason = self.denial(data)
        self.assertNotIn("Stop the guard", reason)  # a helper never switches the session off
        hint = next(line for line in reason.splitlines() if line.startswith("controller-error is no longer"))
        self.assertTrue(hint.startswith("controller-error is no longer an escape: if the controller fails, stop and "
                                        "report it to your lead, who can run `python3 -I -B "), hint)
        self.assertTrue(hint.endswith(" --session %s doctor`" % SESSION), hint)
        self.assertNotIn(" off", hint)


class CodexAllowDenyTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable_codex()

    def name_for(self, run, label="tests"):
        return "/root/ox_%s_%s" % (run["run_id"][:12], label)

    # ------------------------------------------------------------ prepare output
    def test_prepare_returns_task_name_marker_for_codex_only(self):
        run = self.prepare_codex(self.engine_)
        self.assertEqual(run["task_name_marker"], "ox_" + run["run_id"][:12])
        self.assertEqual(run["brief_marker"], "optimax-run: " + run["run_id"])
        self.engine_.set_enabled("sess-claude", True, platform="claude")
        claude_run = self.prepare(self.engine_, "sess-claude")
        self.assertNotIn("task_name_marker", claude_run)
        self.assertIn("brief_marker", claude_run)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            self.assertNotIn("task_name_marker", stream.read())

    def test_cli_prepare_output_has_task_name_marker(self):
        request = self.root.parent / "request.json"
        request.write_text(json.dumps(dict(platform="codex", role="executor", tier="low", models=CODEX_MODELS,
                                           available_steps=list(range(7)))), encoding="utf-8")
        result = subprocess.run([sys.executable, "-I", "-B", str(PERFORMANCE), "--root", str(self.root), "--user", "alice",
                                 "--session", SESSION, "prepare", str(request)], text=True, capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["task_name_marker"], "ox_" + output["run_id"][:12])
        self.assertAllowed(self.codex_payload(task_name=output["task_name_marker"] + "_x"))

    # ------------------------------------------------------------ Rule 1
    def test_encrypted_message_with_task_name_token_allowed(self):
        run = self.prepare_codex(self.engine_)
        for name in ("/root/ox_%s_tests" % run["run_id"][:12], "ox_" + run["run_id"][:12],
                     "ox_%s_label" % run["run_id"][:12]):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_token_match_does_not_check_model_or_effort(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.codex_payload(task_name=self.name_for(run), model="other-model", effort="max"))

    def test_token_for_every_codex_tool_name(self):
        run = self.prepare_codex(self.engine_)
        for tool in ("spawn_agent", CODEX_TOOL):  # an `mcp__` namesake gets the Claude rules (ToolNameTests)
            with self.subTest(tool=tool):
                self.assertAllowed(self.codex_payload(task_name=self.name_for(run), tool=tool))

    def test_unknown_token_denied(self):
        self.prepare_codex(self.engine_)
        reason = self.denial(self.codex_payload(task_name="ox_0123456789ab_x", model="terra-test", effort="low"))
        self.assertIn("unknown", reason)

    def test_token_of_other_session_denied(self):
        other = self.enable_codex("sess-other")
        run = self.prepare_codex(other, "sess-other")
        # 0.7.6 N3: the run is in this ledger, so the text says whose it is rather than "unknown"
        self.assertIn("belongs to another session", self.denial(self.codex_payload(task_name=self.name_for(run))))

    def test_stale_generation_token_denied(self):
        run = self.prepare_codex(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        self.assertIn("stale", self.denial(self.codex_payload(task_name=self.name_for(run))))

    def test_assessed_token_denied(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        self.assertIn("assessed", self.denial(self.codex_payload(task_name=self.name_for(run))))

    def test_ambiguous_prefix_denied(self):
        run = self.prepare_codex(self.engine_)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        launch = next(row for row in rows if row[3] == "launch" and row[8] == run["run_id"])
        twin = run["run_id"][:12] + "f" * 20
        self.append_csv([("launch", dict(json.loads(launch[-1]), run_id=twin), twin)])
        self.assertIn("ambiguous", self.denial(self.codex_payload(task_name=self.name_for(run))))

    def test_token_is_case_sensitive_lowercase_hex_of_twelve(self):
        run = self.prepare_codex(self.engine_)
        short = "ox_" + run["run_id"][:11] + "_x"
        upper = "ox_" + run["run_id"][:12].upper() + "_x"
        for name in {short, upper}:  # (upper equals the real token only when the prefix is all digits)
            if name == "ox_" + run["run_id"][:12] + "_x":
                continue
            with self.subTest(name=name):  # not a token: the name does not match the run
                self.denial(self.codex_payload(task_name=name, model="other-model", effort="max"))

    # ------------------------------------------------------------ escape
    def test_unscored_task_names_allowed(self):
        for name in ("ox_unscored_review", "ox_unscored_research", "ox_unscored_review_2", "ox_unscored_research_10",
                     "ox_unscored_review_x", "ox_unscored_review_2_extra", "/root/ox_unscored_review_pass2"):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_unscored_native_and_bare_denied(self):
        # controller_error has no Codex escape: `off` is the way out of a broken controller (0.7.6 decision)
        for name in ("ox_unscored_native", "ox_unscored", "ox_unscored_misc", "unscored_review",
                     "ox_unscored_controller_error", "ox_unscored_controller_error_2"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))

    def test_brief_markers_are_ignored_on_codex(self):
        run = self.prepare_codex(self.engine_)
        for marker in ("optimax-run: %s" % run["run_id"], "optimax-run: unscored (review)",
                       "optimax-run: unscored (research)", "optimax-run: unscored (native)",
                       "optimax-run: unscored (controller-error)"):
            with self.subTest(marker=marker):
                self.denial(self.codex_payload(message="intro\n%s\n" % marker))
                self.denial(self.codex_payload(message="intro\n%s\n" % marker, model=run["model_id"],
                                               effort=run["effort"]))

    def test_valid_task_name_wins_over_a_bad_readable_marker(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.codex_payload(task_name=self.name_for(run), message="optimax-run: " + "0" * 32))
        self.assertAllowed(self.codex_payload(task_name="ox_unscored_review", message="optimax-run: unscored"))

    def test_bad_readable_marker_is_not_reported_on_codex(self):
        reason = self.denial(self.codex_payload(message="optimax-run: " + "0" * 32))
        self.assertNotIn("optimax-run", reason)
        self.assertNotIn("unknown", reason)

    def test_non_dict_tool_input_fails_open_on_codex(self):
        data = self.codex_payload()
        data["tool_input"] = "spawn"
        self.assertAllowed(data)

    # ------------------------------------------------------------ Rule 2 is gone (0.7.6)
    def test_model_and_effort_match_no_longer_allows(self):
        run = self.prepare_codex(self.engine_)
        reason = self.denial(self.codex_payload(model=run["model_id"], effort=run["effort"]))
        self.assertIn("ox_%s[_<label>]" % run["run_id"][:12], reason)
        self.denial(self.codex_payload(model="  " + run["model_id"].upper() + " ", effort=run["effort"].upper()))

    def test_missing_model_or_effort_no_longer_allows(self):
        run = self.prepare_codex(self.engine_)
        for model, effort in ((None, None), (run["model_id"], None), (None, run["effort"]), (5, "low"), ("x", ["low"]),
                              (None, ""), ("sol-test", "max")):
            with self.subTest(model=model, effort=effort):
                self.denial(self.codex_payload(model=model, effort=effort))

    def test_non_string_task_name_is_denied(self):
        self.prepare_codex(self.engine_)
        for name in (["ox_x"], 5, {"a": 1}, None):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name, model="terra-test", effort="low"))

    def test_missing_fields_without_pending_run_denied(self):
        self.denial(self.codex_payload())
        self.denial(self.codex_payload(model="terra-test", effort="low"))

    def test_assessed_only_denied(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        self.denial(self.codex_payload())
        self.denial(self.codex_payload(model=run["model_id"], effort=run["effort"]))

    def test_other_session_run_does_not_count(self):
        other = self.enable_codex("sess-other")
        run = self.prepare_codex(other, "sess-other")
        reason = self.denial(self.codex_payload())
        self.assertNotIn(run["run_id"][:12], reason)

    def test_stale_generation_run_does_not_count(self):
        run = self.prepare_codex(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        reason = self.denial(self.codex_payload())
        self.assertNotIn(run["run_id"][:12], reason)

    def test_claude_reservation_never_satisfies_codex_spawn(self):
        run = self.prepare(self.engine_)
        reason = self.denial(self.codex_payload())
        self.assertNotIn(run["run_id"][:12], reason)
        self.denial(self.codex_payload(model=run["model_id"], effort=run["effort"]))
        self.denial(self.codex_payload(task_name="worker", model="haiku-test", effort="xhigh"))

    def test_pending_among_assessed_is_named_in_the_deny(self):
        first = self.prepare_codex(self.engine_)
        second = self.prepare_codex(self.engine_)
        self.assess(first, self.engine_, "exec-a")
        reason = self.denial(self.codex_payload(model=second["model_id"], effort=second["effort"]))
        self.assertIn("ox_%s[_<label>]" % second["run_id"][:12], reason)
        self.assertNotIn(first["run_id"][:12], reason)

    def test_claude_dispatch_gets_no_model_fallback(self):
        run = self.prepare_codex(self.engine_)
        data = self.claude_payload()
        data["tool_input"]["reasoning_effort"] = run["effort"]
        data["tool_input"]["model"] = run["model_id"]
        self.denial(data)

    # ------------------------------------------------------------ deny text
    def test_deny_text_is_codex_specific(self):
        reason = self.denial(self.codex_payload())
        lines = reason.splitlines()
        self.assertEqual(len(lines), 8, reason)
        argv = shlex.split(lines[1])
        self.assertEqual(argv[4:], ["--root", str(self.root), "--user", "alice", "--session", SESSION, "prepare", "-",
                                    "<<EOF"])
        self.assertEqual(json.loads(lines[2])["platform"], "codex")
        self.assertEqual(lines[3], "EOF")
        self.assertEqual(lines[4], "Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare "
                                   "output); Codex hides the brief from hooks.")
        self.assertEqual(lines[5], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[6], "Read-only review and research helpers are documented in the optimax skill")
        self.assertTrue(lines[7].startswith("Stop the guard for this session: "), lines[7])
        self.assertNotIn("optimax-run:", reason)
        self.assertNotIn("unscored", reason)  # no escape name is handed out on Codex: the type cannot be checked
        self.assertNotIn("controller", reason)

    def test_codex_deny_with_pending_runs_names_the_task_to_use(self):
        run = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertEqual(lines[1], "Name this task ox_%s[_<label>] (pending: executor low, terra-test low); Codex hides the "
                                   "brief from hooks, so the task name is the marker." % run["run_id"][:12])
        self.assertEqual(lines[2], "Read-only review and research helpers are documented in the optimax skill")
        self.assertEqual(lines[3], "For another run, prepare it first (the request JSON goes on stdin):")
        self.assertTrue(lines[4].startswith("python3 -I -B ") and lines[4].endswith(STDIN_PREPARE), lines[4])
        self.assertEqual(json.loads(lines[5])["platform"], "codex")
        self.assertEqual(lines[6], "EOF")
        self.assertTrue(lines[7].startswith("Stop the guard for this session: "), lines[7])
        self.assertEqual(len(lines), 8)

    def test_codex_deny_lists_several_pending_runs(self):
        first = self.prepare_codex(self.engine_)
        second = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertTrue(lines[1].startswith("Name this task ox_%s[_<label>] (pending:" % first["run_id"][:12]), lines[1])
        self.assertTrue(lines[2].startswith("Or ox_%s[_<label>] (pending:" % second["run_id"][:12]), lines[2])

    def test_codex_deny_with_problem_line_has_no_brief_marker_text(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run)))
        lines = reason.splitlines()
        self.assertEqual(len(lines), 9, reason)
        self.assertIn("Marker run %s is already assessed; prepare a new run." % run["run_id"][:12], lines)
        self.assertNotIn("optimax-run:", reason)

    def test_request_example_uses_same_role_launch_and_placeholders(self):
        placeholder = json.loads(self.denial(self.codex_payload()).splitlines()[2])
        self.assertEqual((placeholder["platform"], placeholder["role"], placeholder["tier"]),
                         ("codex", "executor", "<low|medium|high|design>"))
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        filled = json.loads(self.denial(self.codex_payload()).splitlines()[2])
        self.assertEqual((filled["platform"], filled["models"], filled["available_steps"]),
                         ("codex", CODEX_MODELS, list(range(7))))

    def test_codex_zero_writes(self):
        run = self.prepare_codex(self.engine_)
        cases = [self.codex_payload(), self.codex_payload(task_name=self.name_for(run)),
                 self.codex_payload(task_name="ox_unscored_review"),
                 self.codex_payload(model=run["model_id"], effort=run["effort"])]
        before = self.tree()
        for data in cases:
            self.run_guard(data)
        self.assertEqual(self.tree(), before)


class CodexEscapeTests(GuardCase):
    """B4: Codex names are anchored on the last path segment; the escape and the token are full matches."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable_codex()
        self.run = self.prepare_codex(self.engine_)
        self.token = "ox_" + self.run["run_id"][:12]

    def test_token_must_be_the_whole_last_segment(self):
        t = self.token
        for name in (t, t + "_label", t + "_Mixed-Case_9", "/root/" + t + "_tests", "a/b/" + t + "_x",
                     t + "_" + "a" * 64):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))
        for name in ("worker-" + t, "b" + t, "x_" + t + "_y", t + "x", t + "_" + "a" * 65, t + "_has space", t + "_",  # PX-C3R1-06: the label is 1 to 64 characters
                     t + "/x", t + "\n", t + "_x\nmore", "prefix_" + t, t[:-1]):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))

    def test_unscored_escape_is_a_full_match(self):
        for name in ("ox_unscored_review", "ox_unscored_research", "ox_unscored_review_2", "ox_unscored_review_x",
                     "ox_unscored_review_pass2", "/root/ox_unscored_review_pass2", "ox_unscored_review_fix_bug",
                     "ox_unscored_review_2_extra", "ox_unscored_research_" + "a" * 48):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))
        for name in ("ox_unscored_researcher", "my_ox_unscored_review_fix_bug", "ox_unscored_controller_errorXYZ",
                     "ox_unscored_controller_error", "ox_unscored_controller_error_2", "xox_unscored_review",
                     "ox_unscored_reviewer", "worker-ox_unscored_review", "ox_unscored_review\nx",
                     "refactor_everything_ox_unscored_research_edit_all_files", "ox_unscored_review_Fix",
                     "ox_unscored_review_" + "a" * 49, "ox_unscored_native", "ox_unscored", "ox_unscored_",
                     "ox_unscored_review-x", "ox_unscored_review/x", "OX_UNSCORED_REVIEW", "ox_unscored_misc"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))

    def test_research_escape_is_refused_for_a_worker(self):
        for agent_type in ("worker", "Worker", " worker "):
            with self.subTest(agent_type=agent_type):
                reason = self.denial(self.worker_payload("ox_unscored_research", agent_type))
                self.assertIn("worker", reason)
        for agent_type in (None, "default", "explorer", ""):
            with self.subTest(agent_type=agent_type):
                self.assertAllowed(self.worker_payload("ox_unscored_research", agent_type))
        self.assertAllowed(self.worker_payload("ox_unscored_review", "worker"))

    def worker_payload(self, task_name, agent_type):
        data = self.codex_payload(task_name=task_name)
        if agent_type is not None:
            data["tool_input"]["agent_type"] = agent_type
        return data

    def test_plaintext_unscored_marker_is_ignored_on_codex(self):
        for category in CATEGORIES:
            with self.subTest(category=category):
                self.denial(self.codex_payload(message="x\noptimax-run: unscored (%s)\n" % category))
        self.denial(self.codex_payload(task_name="optimax-run: unscored (native)"))
        data = self.codex_payload()
        data["tool_input"]["items"] = [{"type": "text", "text": "optimax-run: unscored (research)"}]
        self.denial(data)

    def test_real_codex_payloads(self):
        for name, allowed in (("codex-unscored-researcher-worker", False), ("codex-unscored-research", True),
                              ("codex-plain-name-no-model", False)):
            with self.subTest(name=name):
                data = self.fixture(name)
                self.enable_codex(data["session_id"])
                (self.assertAllowed if allowed else self.denial)(data)
        data = self.fixture("codex-root-token-worker")
        engine = self.enable_codex(data["session_id"])
        run = self.prepare_codex(engine, data["session_id"])
        data["tool_input"]["task_name"] = "ox_" + run["run_id"][:12]
        self.assertAllowed(data)
        data["tool_input"]["task_name"] = "ox_" + run["run_id"][:12] + "_extra"
        self.assertAllowed(data)


class PlatformAndSelfTestTests(GuardCase):
    """B5 (guard side): a marker names a run of the dispatching platform. The Codex self-test is always denied."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable("sess-main")
        self.engine_.set_enabled("sess-main", True, platform="codex")  # no-op: one session, either platform may prepare
        self.claude_run = self.prepare(self.engine_)
        self.codex_run = self.prepare_codex(self.engine_)

    def test_claude_marker_naming_a_codex_run_is_denied(self):
        reason = self.denial(self.payload(brief="optimax-run: " + self.codex_run["run_id"]))
        self.assertIn("Marker run %s was prepared for codex, not claude" % self.codex_run["run_id"], reason)
        self.assertAllowed(self.payload(brief="optimax-run: " + self.claude_run["run_id"]))

    def test_codex_token_naming_a_claude_run_is_denied(self):
        prefix = self.claude_run["run_id"][:12]
        reason = self.denial(self.codex_payload(task_name="ox_%s_x" % prefix))
        self.assertIn("Marker run %s was prepared for claude, not codex" % prefix, reason)
        self.assertAllowed(self.codex_payload(task_name="ox_%s_x" % self.codex_run["run_id"][:12]))

    def test_codex_readable_marker_naming_a_claude_run_is_ignored_and_denied(self):
        reason = self.denial(self.codex_payload(message="optimax-run: " + self.claude_run["run_id"]))
        self.assertNotIn("optimax-run", reason)
        self.assertNotIn(self.claude_run["run_id"], reason)

    def test_codex_deny_lists_only_codex_runs(self):
        reason = self.denial(self.codex_payload(task_name="worker"))
        self.assertIn("ox_%s[_<label>]" % self.codex_run["run_id"][:12], reason)
        self.assertNotIn(self.claude_run["run_id"][:12], reason)

    # ----------------------------------------------------------------- self-test
    def selftest(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        body = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual((body["hookEventName"], body["permissionDecision"]), ("PreToolUse", "deny"))
        return body["permissionDecisionReason"]

    def test_selftest_task_name_is_denied_with_a_recognisable_message(self):
        for name in ("ox_guard_selftest", "/root/ox_guard_selftest"):
            with self.subTest(name=name):
                reason = self.selftest(self.codex_payload(task_name=name))
                self.assertIn("Optimax guard active (0.7.7)", reason)
                self.assertIn("expected", reason)
                self.assertIn("self-test", reason)
                self.assertNotIn("prepare", reason)
                self.assertLessEqual(len(reason.splitlines()), 3)

    def test_selftest_is_denied_even_with_a_pending_run_and_any_tool_shape(self):
        self.assertIn("Optimax guard active", self.selftest(self.codex_payload(task_name="ox_guard_selftest",
                                                                               model="terra-test", effort="low")))
        self.assertIn("Optimax guard active", self.selftest(self.codex_payload(task_name="ox_guard_selftest",
                                                                               tool="spawn_agent")))

    def test_selftest_name_is_exact(self):
        for name in ("ox_guard_selftest_2", "my_ox_guard_selftest", "ox_guard_selftests", "OX_GUARD_SELFTEST"):
            with self.subTest(name=name):
                self.assertNotIn("Optimax guard active", self.denial(self.codex_payload(task_name=name)))

    def test_selftest_allowed_when_the_guard_is_off_or_unknown_or_nested(self):
        self.engine_.set_enabled("sess-main", False)
        self.assertAllowed(self.codex_payload(task_name="ox_guard_selftest"))
        self.engine_.set_enabled("sess-main", True, platform="codex")
        self.assertAllowed(self.codex_payload(task_name="ox_guard_selftest", session="sess-unknown"))
        self.assertAllowed(self.codex_payload(task_name="ox_guard_selftest"), env=dict(self.env, OPTIMAX_GUARD="0"))
        # 0.7.6: a nested helper is guarded, so the self-test name is denied for it too.
        nested = self.run_guard(self.codex_payload(task_name="ox_guard_selftest", agent_id="helper-1"))
        self.assertIn("guard self-test", json.loads(nested.stdout)["hookSpecificOutput"]["permissionDecisionReason"])


class CodexForeignMarkerTests(GuardCase):
    """0.7.6 N3: a copied `ox_` name of another session's run says why it is refused, not "unknown in this ledger"."""

    OTHER_CLAUDE, OTHER_CODEX = "sess-claude-b", "sess-codex-b"

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable_codex()  # SESSION is `on`, on Codex
        self.claude = self.engine_.__class__(self.root, "alice")
        self.claude.set_enabled(self.OTHER_CLAUDE, True, platform="claude")
        self.claude_run = self.prepare(self.claude, self.OTHER_CLAUDE)
        self.claude.set_enabled(self.OTHER_CODEX, True, platform="codex")
        self.codex_run = self.prepare_codex(self.claude, self.OTHER_CODEX)
        self.own = self.prepare_codex(self.engine_)

    def spawn(self, run, label="usage"):
        return self.codex_payload(task_name="ox_%s_%s" % (run["run_id"][:12], label), model=self.own["model_id"],
                                  effort=self.own["effort"])

    def test_a_claude_run_of_another_session_is_prepared_for_claude_not_codex(self):
        reason = self.denial(self.spawn(self.claude_run))
        prefix = self.claude_run["run_id"][:12]
        self.assertIn("Marker run %s was prepared for claude, not codex." % prefix, reason.splitlines())
        self.assertNotIn("is unknown", reason)

    def test_a_codex_run_of_another_session_belongs_to_another_session(self):
        reason = self.denial(self.spawn(self.codex_run))
        self.assertIn("Marker run %s belongs to another session." % self.codex_run["run_id"][:12], reason.splitlines())
        self.assertNotIn("is unknown", reason)

    def test_the_host_prefixed_and_pathed_names_are_read_the_same_way(self):
        for name in ("/root/ox_%s_x", "ox_%s", "a/b/ox_%s_x"):
            with self.subTest(name=name):
                data = self.codex_payload(task_name=name % self.claude_run["run_id"][:12])
                self.assertIn("was prepared for claude, not codex", self.denial(data))

    def test_a_token_that_is_in_no_ledger_is_still_unknown(self):
        reason = self.denial(self.codex_payload(task_name="ox_%s_x" % ("0" * 12)))
        self.assertIn("Marker run %s is unknown in model-perf/alice-model-perf.csv" % ("0" * 12), reason)

    def test_the_sessions_own_run_is_still_allowed_and_a_foreign_one_never_satisfies_it(self):
        self.assertAllowed(self.spawn(self.own))
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        self.denial(self.spawn(self.own))  # a reservation of the previous generation is stale, not foreign
        self.denial(self.spawn(self.codex_run))

    def test_the_foreign_run_is_not_named_in_full_and_nothing_is_written(self):
        before = self.tree()
        reason = self.denial(self.spawn(self.claude_run))
        self.assertNotIn(self.claude_run["run_id"], reason)
        self.assertEqual(self.tree(), before)


class LedgerSelectionTests(GuardCase):
    """B2: several ledgers may mention the session; guarded if ANY holder is on."""

    def env_without_user(self):
        return {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}

    def test_phantom_off_ledger_sorting_first_does_not_disarm_the_guard(self):
        self.enable()
        self.write_ledger("aa-typo", [self.session_entry(enabled=False)])
        self.denial(self.payload(), env=self.env_without_user())

    def test_phantom_on_ledger_sorting_first_does_not_refuse_a_valid_marker(self):
        engine = self.enable()
        run = self.prepare(engine)
        self.write_ledger("aa-typo", [self.session_entry(enabled=True)])
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]), env=self.env_without_user())

    def test_env_user_holding_the_session_is_used_alone(self):
        engine = self.enable()
        engine.set_enabled(SESSION, False)
        self.write_ledger("aa-typo", [self.session_entry(enabled=True)])
        self.assertAllowed(self.payload())  # OPTIMAX_USER=alice holds the session (off): the phantom is not consulted
        self.assertTrue(self.denial(self.payload(), env=self.env_without_user()))

    def test_env_user_without_the_session_falls_back_to_every_holder(self):
        self.write_ledger("bob", [self.session_entry(enabled=True)])
        self.enable("sess-other")  # alice's ledger exists but lacks SESSION
        reason = self.denial(self.payload())
        self.assertIn("--user bob", reason)

    def test_all_holders_off_allows(self):
        engine = self.enable()
        engine.set_enabled(SESSION, False)
        self.write_ledger("bob", [self.session_entry(enabled=False)])
        self.assertAllowed(self.payload(), env=self.env_without_user())

    def test_latest_row_of_each_holder_decides(self):
        self.write_ledger("bob", [self.session_entry(enabled=True), self.session_entry(enabled=False, generation="h" * 32)])
        self.assertAllowed(self.payload(), env=self.env_without_user())

    def test_deny_names_the_ledger_used_and_the_others(self):
        self.enable()
        self.write_ledger("bob", [self.session_entry(enabled=True)])
        reason = self.denial(self.payload(), env=self.env_without_user())
        used = "alice" if "--user alice" in reason else "bob"
        other = "bob" if used == "alice" else "alice"
        self.assertIn("%s-model-perf.csv" % other, reason)
        self.assertIn("%s-model-perf.csv" % used, reason)
        self.assertEqual(len([line for line in reason.splitlines() if "also recorded" in line.lower()]), 1, reason)

    def test_single_holder_deny_has_no_other_ledger_line(self):
        self.enable()
        self.assertNotIn("also recorded", self.denial(self.payload(), env=self.env_without_user()).lower())


class BaseDirectoryTests(GuardCase):
    """B7: try CLAUDE_PROJECT_DIR then the payload cwd; the first root whose ledger has the session on decides."""

    def test_env_dir_without_a_ledger_falls_back_to_cwd(self):
        self.enable()
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(elsewhere)))

    def test_env_dir_that_is_not_a_directory_falls_back_to_cwd(self):
        self.enable()
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root.parent / "missing")))

    def test_env_dir_with_the_session_off_still_lets_cwd_decide(self):
        self.enable()
        other = self.root.parent / "other"
        (other / "model-perf").mkdir(parents=True)
        (other / ".git").mkdir()
        (self.root / ".git").mkdir()
        engine = Engine(other, "alice")
        engine.set_enabled(SESSION, False)
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(other)))

    def test_first_root_with_the_session_on_names_its_own_command(self):
        self.enable()
        other = self.root.parent / "other"
        other.mkdir()
        (other / ".git").mkdir()
        (self.root / ".git").mkdir()
        Engine(other, "alice").set_enabled(SESSION, True, platform="claude")
        reason = self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(other)))
        self.assertIn(shlex.quote(str(other)), reason)

    def test_nested_repo_cwd_is_its_own_project_unless_env_names_the_parent(self):
        self.enable()
        (self.root / ".git").mkdir()
        nested = self.root / "vendor" / "lib"
        (nested / ".git").mkdir(parents=True)
        data = self.payload()
        data["cwd"] = str(nested)
        self.assertAllowed(data)  # no env (Codex): the nested repository is its own project, with no ledger
        self.denial(data, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))


class UserIdHintTests(GuardCase):
    """0.7.6 automatic user id: the guard may read the pin and the gh/glab files, never starts a process and never writes."""

    def setUp(self):
        super().setUp()
        self.env.pop("OPTIMAX_USER")
        self.gh = self.root.parent / "gh"
        self.gh.mkdir()
        self.env["GH_CONFIG_DIR"] = str(self.gh)
        self.env["GLAB_CONFIG_DIR"] = str(self.root.parent / "glab")

    def gh_user(self, name):
        (self.gh / "hosts.yml").write_text("github.com:\n    user: %s\n" % name, encoding="utf-8")

    def two_holders(self):
        self.write_ledger("alpha", [self.session_entry()], mtime=1_800_000_000)
        self.write_ledger("zeta", [self.session_entry()], mtime=1_700_000_000)

    def test_the_guard_never_starts_a_process_to_find_an_id(self):
        import identity
        marker = self.root.parent / "git-ran"
        fake = self.root.parent / "bin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\n/usr/bin/touch %s\nprintf 'someone\\n'\n" % marker, encoding="utf-8")
        (fake / "git").chmod(0o755)
        self.env["PATH"] = str(fake)
        self.enable()
        self.assertTrue(self.denial(self.payload()))
        self.assertFalse(marker.exists())
        identity.detect(self.env, self.home)  # control: the same fake does run when git is allowed
        self.assertTrue(marker.exists())

    def test_the_guard_writes_nothing_while_resolving_the_hint(self):
        self.gh_user("alice")
        self.enable()
        before = sorted(str(path) for path in self.root.parent.rglob("*"))
        self.denial(self.payload())
        self.assertEqual(sorted(str(path) for path in self.root.parent.rglob("*")), before)

    def test_without_a_pin_every_holder_is_judged_and_the_order_is_by_recency(self):
        self.two_holders()
        reason = self.denial(self.payload())
        self.assertIn("--user alpha", reason)
        self.assertIn("Session also recorded in zeta-model-perf.csv; this stop is from alpha-model-perf.csv.", reason)

    def test_a_detected_gh_id_is_scanned_first_but_does_not_hide_the_other_holder(self):
        self.two_holders()
        self.gh_user("zeta")
        reason = self.denial(self.payload())
        self.assertIn("--user zeta", reason)
        self.assertIn("Session also recorded in alpha-model-perf.csv; this stop is from zeta-model-perf.csv.", reason)

    def test_the_pinned_ledger_is_selected_among_several_holders(self):
        import activation
        self.two_holders()
        self.gh_user("alpha")
        activation.write_pin(self.root, "zeta")
        reason = self.denial(self.payload())
        self.assertIn("--user zeta", reason)
        self.assertNotIn("Session also recorded", reason)

    def test_the_environment_user_still_outranks_the_pin(self):
        import activation
        self.two_holders()
        activation.write_pin(self.root, "zeta")
        reason = self.denial(self.payload(), env=dict(self.env, OPTIMAX_USER="alpha"))
        self.assertIn("--user alpha", reason)
        self.assertNotIn("Session also recorded", reason)

    def test_a_pin_naming_a_ledger_that_does_not_hold_the_session_selects_nothing(self):
        import activation
        self.two_holders()
        activation.write_pin(self.root, "nobody")
        reason = self.denial(self.payload())
        self.assertIn("Session also recorded in", reason)

    def test_an_unset_default_without_a_recorded_id_still_fails_open(self):
        self.gh_user("alice")
        self.assertAllowed(self.payload(session="sess-never"), env=dict(self.env, OPTIMAX_DEFAULT="on"))


class ScanCapTests(GuardCase):
    """B8: named users first, then the newest ledgers; a bounded number of files and time; beyond that allow."""

    def make_noise(self, count, mtime):
        for index in range(count):
            self.write_ledger("u%03d" % index, [self.session_entry("sess-noise-%d" % index)], mtime=mtime)

    def test_newest_ledger_is_found_even_when_it_sorts_after_many_others(self):
        self.make_noise(40, mtime=1_700_000_000)
        self.write_ledger("zz-owner", [self.session_entry()], mtime=1_800_000_000)
        self.denial(self.payload(), env={key: v for key, v in self.env.items() if key != "OPTIMAX_USER"})

    def test_owner_beyond_the_file_cap_fails_open(self):
        self.write_ledger("aa-owner", [self.session_entry()], mtime=1_600_000_000)
        self.make_noise(300, mtime=1_700_000_000)
        self.assertAllowed(self.payload(), env={key: v for key, v in self.env.items() if key != "OPTIMAX_USER"})

    def test_named_user_is_always_scanned_first(self):
        self.write_ledger("aa-owner", [self.session_entry()], mtime=1_600_000_000)
        self.make_noise(300, mtime=1_700_000_000)
        self.denial(self.payload(), env=dict(self.env, OPTIMAX_USER="aa-owner"))

    def test_time_budget_ends_the_scan_but_not_the_named_user(self):
        import dispatch_guard
        self.write_ledger("zz-owner", [self.session_entry()], mtime=1_800_000_000)
        self.write_ledger("aa-named", [self.session_entry("sess-x")])
        env = {key: v for key, v in self.env.items() if key != "OPTIMAX_USER"}
        original = dispatch_guard._SCAN_SECONDS
        try:
            dispatch_guard._SCAN_SECONDS = 0
            with self.assertRaises(dispatch_guard._Allow):
                dispatch_guard._decide(self.payload(), env)
            self.assertTrue(dispatch_guard._decide(self.payload(), dict(env, OPTIMAX_USER="zz-owner")))
        finally:
            dispatch_guard._SCAN_SECONDS = original


class DamagedLedgerTests(GuardCase):
    """B3 (guard side): one bad row never hides the session; the deny switches to a recovery text."""

    BAD = '{"enabled": false, "generation": "%s", "session": "%s"'  # truncated JSON

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def recovery(self, payload, session=SESSION, **kwargs):
        reason = self.denial(payload, **kwargs)
        self.assertIn("doctor", reason)
        self.assertNotIn("prepare", reason)
        argv = [shlex.split(line) for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
        self.assertEqual([item[-1] for item in argv], ["doctor", "off"], reason)
        for item in argv:
            self.assertEqual(item[:4], ["python3", "-I", "-B", str(self.guard.parent / "performance.py")])
            self.assertEqual(item[4:10], ["--root", str(self.root), "--user", "alice", "--session", session])
        self.assertIn("alice-model-perf.csv", reason)
        return reason

    def test_truncated_json_in_another_sessions_row(self):
        self.append_csv([("session", self.BAD % ("x" * 32, "sess-other"), "")])
        self.recovery(self.payload())

    def test_truncated_row_of_this_session_keeps_the_last_parseable_state(self):
        self.append_csv([("session", self.BAD % ("x" * 32, SESSION), "")])
        reason = self.recovery(self.payload())
        self.assertIn("line", reason)

    def test_session_known_only_from_a_bad_row_is_treated_as_on(self):
        self.ledger().unlink()
        self.write_ledger("alice", [("session", self.BAD % ("x" * 32, SESSION), "")])
        self.recovery(self.payload())

    def test_last_parseable_state_off_allows_despite_damage(self):
        self.engine_.set_enabled(SESSION, False)
        self.append_csv([("session", self.BAD % ("x" * 32, SESSION), "")])
        self.assertAllowed(self.payload())

    def test_damage_without_a_mention_of_this_session_allows(self):
        self.ledger().unlink()
        self.write_ledger("alice", [self.session_entry("sess-x"), ("session", self.BAD % ("x" * 32, "sess-other"), "")])
        self.assertAllowed(self.payload())

    def test_session_id_that_only_extends_ours_is_not_a_mention(self):
        self.ledger().unlink()
        self.write_ledger("alice", [("session", self.BAD % ("x" * 32, SESSION + "-2"), "")])
        self.assertAllowed(self.payload())

    def test_each_kind_of_damage_is_seen(self):
        cases = {
            "enabled not a boolean": [("session", dict(enabled="yes", generation="g" * 32, session="sess-other"), "")],
            "data is a list": [("session", "[1, 2]", "")],
            "data is not JSON at all": [("launch", "not json", "")],
            "sequence gap": [["2", "99", "t", "metadata", "alice", "", "", "", "", "", "{}"]],
            "short row": [["2", "7"]],
            "extra column": [["2", "99", "t", "metadata", "alice", "", "", "", "", "", "{}", "extra"]],
        }
        for label, rows in cases.items():
            with self.subTest(label=label):
                before = self.ledger().read_bytes()
                self.append_csv(rows)
                self.recovery(self.payload())
                self.ledger().write_bytes(before)

    def test_invalid_utf8_in_the_ledger(self):
        with self.ledger().open("ab") as stream:
            stream.write(b"2,9,t,metadata,alice,,,,,,\xff\xfe\n")
        self.recovery(self.payload())

    def test_nul_bytes_never_crash_or_hide_the_session(self):
        with self.ledger().open("ab") as stream:
            stream.write(b"2,9,t,session,alice,,,,,,{\x00}\n" * 3)
        reason = self.denial(self.payload())  # still guarded, whatever the csv module makes of the NULs
        self.assertIn("alice-model-perf.csv", reason)

    def test_blank_lines_are_not_damage(self):
        with self.ledger().open("a", encoding="utf-8", newline="") as stream:
            stream.write("\n\n")
        reason = self.denial(self.payload())
        self.assertIn("prepare", reason)

    def test_valid_marker_still_allows_in_a_damaged_ledger(self):
        run = self.prepare(self.engine_)
        self.append_csv([("session", self.BAD % ("x" * 32, "sess-other"), "")])
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))
        self.recovery(self.payload(brief="optimax-run: " + "0" * 32))

    def test_unparseable_launch_row_of_the_marker_run_is_unknown_and_damaged(self):
        run = self.prepare(self.engine_)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        for row in rows:
            if row[3] == "launch" and row[8] == run["run_id"]:
                row[-1] = row[-1][:-9]
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)
        self.recovery(self.payload(brief="optimax-run: " + run["run_id"]))

    def test_damaged_codex_session_gets_the_recovery_text_too(self):
        self.engine_.set_enabled("sess-codex", True, platform="codex")
        self.append_csv([("session", self.BAD % ("x" * 32, "sess-other"), "")])
        self.recovery(self.codex_payload(session="sess-codex"), session="sess-codex")

    def test_damage_never_makes_the_guard_write(self):
        self.append_csv([("session", self.BAD % ("x" * 32, SESSION), "")])
        before = self.tree()
        self.run_guard(self.payload())
        self.assertEqual(self.tree(), before)


class BoundRootTests(GuardCase):
    """A root spelled differently from the ledger's bound root (case, symlink) prints the bound spelling."""

    def test_deny_prints_the_ledgers_bound_root_when_it_is_the_same_directory(self):
        self.enable()
        link = self.root.parent / "link-to-project"
        link.symlink_to(self.root)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        data = json.loads(rows[1][-1])
        rows[1][-1] = json.dumps(dict(data, root=str(link)), sort_keys=True)
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)
        reason = self.denial(self.payload())
        self.assertIn("--root %s " % shlex.quote(str(link)), reason)
        self.assertNotIn(shlex.quote(str(self.root)), reason)

    def test_a_bound_root_that_is_another_directory_is_not_printed(self):
        self.enable()
        other = self.root.parent / "other-project"
        other.mkdir()
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        rows[1][-1] = json.dumps(dict(json.loads(rows[1][-1]), root=str(other)), sort_keys=True)
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)
        reason = self.denial(self.payload())
        self.assertIn("--root %s " % shlex.quote(str(self.root)), reason)


class RealCorruptLedgerTests(GuardCase):
    """The five corrupted ledgers of the 0.7.5 live replay (wp0 case C12): each now gets the recovery text."""

    NAMES = ("other-session-bad-enabled", "other-session-bad-sequence", "other-session-truncated-json",
             "own-session-row-truncated-json", "own-launch-row-truncated-json")

    def place(self, name):
        directory = self.root / "model-perf"
        directory.mkdir(exist_ok=True)
        target = directory / "shafqat-rt076a-model-perf.csv"
        target.write_bytes((FIXTURES / ("ledger-c12-%s.csv" % name)).read_bytes())
        return {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}

    def test_both_sessions_of_each_corrupted_ledger_get_the_recovery_text(self):
        for name in self.NAMES:
            env = self.place(name)
            for letter in ("a", "b"):
                session = "sess-C12%s-%s" % (letter, name)
                with self.subTest(name=name, session=session):
                    reason = self.denial(self.payload(session=session), env=env)
                    self.assertIn("model-perf/shafqat-rt076a-model-perf.csv has a damaged row", reason)
                    self.assertIn("--user shafqat-rt076a --session %s doctor" % session, reason)
                    self.assertIn("--user shafqat-rt076a --session %s off" % session, reason)
                    self.assertNotIn("prepare", reason)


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

    def best_guard_time(self, payload, runs=5):
        """Fastest of several guard runs. Machine load only adds time, so the minimum is the least-disturbed run."""
        best = None
        for _ in range(runs):
            start = time.perf_counter()
            result = self.run_guard(payload)
            elapsed = time.perf_counter() - start
            self.assertEqual((result.returncode, result.stdout), (0, ""))
            best = elapsed if best is None else min(best, elapsed)
        return best

    def test_large_ledger_is_fast(self):
        """Judge the scan per row: (best 4000-row run) minus (best tiny-ledger run), so load on the machine cancels out.

        A quadratic scan, or a scan that re-reads and re-parses the ledger many times, still fails: the extra rows
        then cost seconds, far over the per-row budget and the absolute cap.
        """
        rows_added = 4000
        payload = self.payload(brief="optimax-run: " + self.run["run_id"])
        self.run_guard(payload)  # warm the interpreter and file cache
        small = self.best_guard_time(payload)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        launch = next(row for row in rows if row[3] == "launch")
        extra = []
        for index in range(rows_added):
            run_id = "%032x" % (index + 1)
            data = dict(json.loads(launch[-1]), run_id=run_id)
            extra.append(launch[:8] + [run_id, launch[9], json.dumps(data, sort_keys=True)])
        with self.ledger().open("a", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(extra)
        big = self.best_guard_time(payload)
        if small >= 1.0:
            self.skipTest("machine too slow to time: a tiny-ledger guard run took %.0f ms" % (small * 1000))
        scan = big - small
        budget = 0.0002 * rows_added  # 200 microseconds per row: generous, yet far below any quadratic or repeated scan
        self.assertLess(scan, budget, "%d extra rows cost %.0f ms (budget %.0f ms)"
                        % (rows_added, scan * 1000, budget * 1000))
        self.assertLess(big, 1.5, "4000-row guard run took %.0f ms (cap 1500 ms)" % (big * 1000))


class StdinTests(GuardCase):
    """B13: return as soon as the JSON is complete; wait up to a total deadline for a slow writer."""

    def setUp(self):
        super().setUp()
        self.enable()

    def test_complete_json_returns_without_waiting_for_eof(self):
        text = json.dumps(self.payload())
        closed, _ = self.run_streamed([(0, text)], hold=False)
        held, result = self.run_streamed([(0, text)], hold=True)
        self.assertIsNotNone(held, "guard waited for EOF on an open stdin")
        self.assertEqual(result[0], 0)
        self.assertEqual(json.loads(result[1])["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertLess(held, closed + 0.6)

    def test_slow_writer_within_deadline_is_still_judged(self):
        text = json.dumps(self.payload())
        half = len(text) // 2
        _, result = self.run_streamed([(0, text[:half]), (1.2, text[half:])], hold=True)
        self.assertEqual(result[0], 0)
        self.assertEqual(json.loads(result[1])["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_partial_json_fails_open_at_the_total_deadline(self):
        text = json.dumps(self.payload())
        elapsed, result = self.run_streamed([(0, text[:len(text) // 2])], hold=True, limit=10)
        self.assertIsNotNone(elapsed)
        self.assertEqual(result, (0, "", ""))
        self.assertGreater(elapsed, 1.5)  # the stdin deadline is 2.0 s: stdin plus scan stay under the 5 s hook timeout
        self.assertLess(elapsed, 3.5)


class ToolNameTests(GuardCase):
    """B14: Codex rules apply to a Codex tool name only; an `mcp__` namesake gets the Claude rules."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable_codex()

    def test_mcp_spawn_agent_is_not_a_dispatch(self):
        # 0.7.6: only the host's own spawn tools are dispatches (exact names); an MCP namesake is somebody else's tool.
        self.prepare_codex(self.engine_)
        for name in ("mcp__srv__spawn_agent", "mcp__foo__spawn_agent", "mcp__codex__spawn_agent", "my_spawn_agent",
                     "xspawn_agent", "respawn_agent"):
            with self.subTest(tool=name):
                self.assertAllowed(self.codex_payload(tool=name))
                self.assertAllowed(self.payload(tool=name, shape="claude"))

    def test_real_codex_names_use_codex_rules(self):
        run = self.prepare_codex(self.engine_)
        for tool in ("spawn_agent", CODEX_TOOL):
            with self.subTest(tool=tool):
                self.assertAllowed(self.codex_payload(task_name="ox_%s_x" % run["run_id"][:12], tool=tool))

    def test_nested_marker_must_be_a_non_empty_string(self):
        # A non-empty string id makes the sender a nested helper (helper-addressed text); anything else is a root.
        for key in ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path"):
            for value in ("helper-1", "false", "0"):
                with self.subTest(key=key, value=value):
                    self.assertIn("You are a helper inside an Optimax session", self.denial(self.payload(**{key: value})))
            for value in (True, 1, ["x"], {"a": 1}, "", "   ", None, False, 0):
                with self.subTest(key=key, value=value):
                    self.assertNotIn("You are a helper", self.denial(self.payload(**{key: value})))

    def test_real_nested_and_root_claude_payloads(self):
        fixture = self.fixture("claude-nested-no-marker")
        self.enable(fixture["session_id"])
        self.assertIn("You are a helper inside an Optimax session", self.denial(fixture))
        self.assertNotIn("You are a helper", self.denial(self.fixture("claude-root-no-marker")))
        marked = self.fixture("claude-nested-with-marker")
        run = self.engine_.prepare(marked["session_id"], "claude", "executor", tier="low", models=MODELS,
                                   available_steps=STEPS)
        marked["tool_input"]["prompt"] = "Role: executor\noptimax-run: %s\nScope: x" % run["run_id"]
        self.assertAllowed(marked)

    def test_real_nested_codex_payload_is_guarded(self):
        fixture = self.fixture("codex-nested-token-worker")
        self.enable_codex(fixture["session_id"])
        self.assertIn("You are a helper inside an Optimax session", self.denial(fixture))


AGENT_ID = "a30ba568381656734"  # the real agent id of the s10 live test (Claude SendMessage fixture)
FOLLOWUP_TOOLS = ("followup_task", "send_message", "collaborationfollowup_task", "collaborationsend_message")


class FollowUpTests(GuardCase):
    """0.7.6 item 1: new or fix work for an already assessed helper is a new prepared dispatch."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def claude_followup(self, to=AGENT_ID, **top):
        data = self.fixture("claude-sendmessage-followup", session_id=SESSION)
        data["tool_input"].update(to=to, recipient=to)
        data.update(top)
        return data

    def assessed_claude_run(self, execution=AGENT_ID):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_, execution)
        return run

    def codex_followup(self, target, tool="collaborationfollowup_task", **top):
        data = self.fixture("codex-followup-task-ox", session_id=SESSION)
        data["tool_name"] = tool
        data["tool_input"]["target"] = target
        data.update(top)
        return data

    # ---------------------------------------------------------------- Claude SendMessage
    def test_real_sendmessage_to_an_assessed_agent_is_denied(self):
        run = self.assessed_claude_run()
        reason = self.denial(self.claude_followup())
        lines = reason.splitlines()
        self.assertEqual(lines[1], "Helper %s finished run %s and it is assessed. New or fix work is a new prepared "
                                   "dispatch:" % (AGENT_ID, run["run_id"]))
        self.assertTrue(lines[2].startswith("python3 -I -B ") and lines[2].endswith(STDIN_PREPARE), lines[2])
        self.assertEqual(json.loads(lines[3])["platform"], "claude")
        self.assertEqual(lines[4], "EOF")
        self.assertEqual(lines[5], "Give the new helper the files and the previous report. If the user asked for the same "
                                   "helper, tell them Optimax scores each piece of work separately, or stop the guard "
                                   "for this session:")
        self.assertTrue(lines[6].startswith("python3 -I -B ") and lines[6].endswith(" --session %s off" % SESSION), lines[6])
        self.assertEqual(len(lines), 7, reason)
        self.assertNotIn("optimax-run:", reason)  # no marker escape: a follow-up is never unscored
        self.assertNotIn("unscored", reason)

    def test_recipient_alone_also_names_the_target(self):
        self.assessed_claude_run()
        data = self.claude_followup()
        del data["tool_input"]["to"]
        self.denial(data)

    def test_pending_unknown_and_teammate_targets_are_allowed(self):
        run = self.prepare(self.engine_)  # prepared, never assessed: the helper is still running
        for target in ("a" + "0" * 16, "researcher", "*", AGENT_ID):
            with self.subTest(target=target):
                self.assertAllowed(self.claude_followup(to=target))
        self.assess(run, self.engine_, "other-execution")
        self.assertAllowed(self.claude_followup(to="a" + "0" * 16))

    def test_every_other_state_allows(self):
        self.assessed_claude_run()
        self.engine_.set_enabled(SESSION, False)
        self.assertAllowed(self.claude_followup())  # off
        self.assertAllowed(self.claude_followup(session_id="sess-unknown"))  # unset session
        self.engine_.set_enabled(SESSION, True, platform="claude")
        self.assertAllowed(self.claude_followup(), env=dict(self.env, OPTIMAX_GUARD="0"))
        self.assertAllowed(self.claude_followup(agent_id="lead-1", agent_type="general-purpose"))  # nested sender

    def test_bad_ledger_fails_open(self):
        self.assessed_claude_run()
        self.append_csv([("assessment", "{not json", "x" * 32)])  # a damaged row: the controller cannot run
        self.assertAllowed(self.claude_followup())
        self.ledger().write_bytes(b"\x00\xff garbage \"\"\"\n" * 10)
        self.assertAllowed(self.claude_followup())

    def test_mcp_namesakes_are_not_follow_ups(self):
        self.assessed_claude_run()
        for tool in ("mcp__ccd_session_mgmt__send_message", "mcp__x__followup_task"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.claude_followup(tool_name=tool))

    def test_send_input_is_not_a_codex_resume_tool_so_it_is_not_a_follow_up(self):
        # P1-R1-03 (settled by a live check on Codex CLI 0.173.0): the root's collaboration tools are spawn_agent,
        # followup_task, send_message, wait_agent, interrupt_agent and list_agents. There is no send_input, and only
        # followup_task resumes a finished child, so the matcher names exactly followup_task and send_message.
        self.assessed_claude_run()
        self.assertAllowed(self.claude_followup(tool_name="send_input"))
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_, "thread-1")
        self.assertAllowed(self.codex_followup(run["task_name_marker"], tool="send_input"))
        self.denial(self.codex_followup(run["task_name_marker"], tool="followup_task"))

    def test_malformed_tool_input_fails_open(self):
        self.assessed_claude_run()
        for tool_input in (None, "text", [], {}, {"to": 5}, {"to": ["a"]}, {"to": ""}):
            with self.subTest(tool_input=tool_input):
                data = self.claude_followup()
                data["tool_input"] = tool_input
                self.assertAllowed(data)

    def test_followup_is_read_only(self):
        self.assessed_claude_run()
        before = self.tree()
        self.run_guard(self.claude_followup())
        self.assertEqual(self.tree(), before)

    # ---------------------------------------------------------------- Codex followup_task / send_message
    def test_codex_followup_to_assessed_child_is_denied(self):
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_, "thread-1")
        for tool in FOLLOWUP_TOOLS:
            for target in (run["task_name_marker"], run["task_name_marker"] + "_tests",
                           "/root/" + run["task_name_marker"]):
                with self.subTest(tool=tool, target=target):
                    reason = self.denial(self.codex_followup(target, tool=tool))
                    self.assertIn("Helper %s finished run %s and it is assessed." % (target.rsplit("/", 1)[-1],
                                                                                   run["run_id"]), reason)
                    self.assertIn(STDIN_PREPARE, reason)
                    self.assertEqual(json.loads(reason.splitlines()[3])["platform"], "codex")

    def test_followup_to_an_abandoned_run_says_abandoned_not_assessed(self):
        # RT-C1-codex-3: `abandon` closes a run with an assessment row, but its helper never finished or was scored.
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.engine_.abandon(run["run_id"])
        reason = self.denial(self.codex_followup(run["task_name_marker"], tool="followup_task"))
        self.assertIn(run["run_id"], reason)
        self.assertIn("abandoned", reason.splitlines()[1])
        self.assertNotIn("is assessed", reason)
        self.assertIn(STDIN_PREPARE, reason)
        done = self.prepare_codex(self.engine_)
        self.assess(done, self.engine_, "thread-2")
        reason = self.denial(self.codex_followup(done["task_name_marker"], tool="followup_task"))
        self.assertIn("and it is assessed.", reason)
        self.assertNotIn("abandoned", reason)

    def test_codex_followup_to_pending_unknown_or_parent_is_allowed(self):
        self.engine_.set_enabled(SESSION, True, platform="codex")
        pending = self.prepare_codex(self.engine_)
        done = self.prepare_codex(self.engine_)
        self.assess(done, self.engine_, "thread-1")
        for target in (pending["task_name_marker"], "ox_" + "0" * 12, "/root", "/root/lead", "wordcount",
                       "ox_" + done["run_id"][:11], "ox_" + done["run_id"][:12].upper(), ""):
            for tool in FOLLOWUP_TOOLS:
                with self.subTest(tool=tool, target=target):
                    self.assertAllowed(self.codex_followup(target, tool=tool))

    def test_codex_nested_sender_follows_up_silently(self):
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_, "thread-1")
        for name in ("codex-send-message-child-to-lead", "codex-send-message-child-to-root"):
            with self.subTest(fixture=name):
                data = self.fixture(name, session_id=SESSION)
                data["tool_input"]["target"] = "/root/" + run["task_name_marker"]
                self.assertAllowed(data)

    def test_real_codex_payloads_with_a_prepared_target(self):
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        send = self.fixture("codex-send-message-ox", session_id=SESSION)
        send["tool_input"]["target"] = run["task_name_marker"]
        self.assertAllowed(send)  # still running
        self.assess(run, self.engine_, "thread-1")
        self.assertIn("finished run", self.denial(send))
        for name in ("codex-send-message-child-to-lead", "codex-send-message-child-to-root"):
            self.assertAllowed(self.fixture(name, session_id=SESSION))  # a child talking to its parent

    def test_spawn_tools_keep_their_own_rules(self):
        self.assessed_claude_run()
        self.denial(self.payload())  # a spawn without a marker is still denied


class NestedHelperTests(GuardCase):
    """0.7.6 item 3: nested helpers are guarded; reservations of the root session or the lead's own thread count."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()
        self.helper = "You are a helper inside an Optimax session."

    def nested(self, brief="do the work", session=SESSION, **extra):
        data = self.payload(brief=brief, session=session)
        data.update(agent_id="agent-lead-1", agent_type="general-purpose")
        data.update(extra)
        return data

    def test_claude_nested_spawn_without_marker_is_denied_with_helper_text(self):
        reason = self.denial(self.nested())
        lines = reason.splitlines()
        self.assertEqual(lines[1], "You are a helper inside an Optimax session. Use the `optimax-run:` line (Codex: task "
                                   "name) your lead gave you for this sub-helper, or prepare one:")
        self.assertTrue(lines[2].startswith("python3 -I -B ") and lines[2].endswith(STDIN_PREPARE), lines[2])
        self.assertEqual(json.loads(lines[3])["platform"], "claude")
        self.assertEqual(lines[4], "EOF")
        self.assertEqual(lines[5], "If you cannot run it, stop and report that to your lead.")
        self.assertTrue(lines[6].startswith("Read-only research:"), lines[6])
        self.assertIn("optimax-run: unscored (review|research)", lines[6])
        self.assertEqual(len(lines), 7, reason)
        self.assertNotIn("Stop the guard", reason)  # a helper never switches the session off
        self.assertNotIn("Then put the run_id", reason)

    def test_nested_with_the_leads_or_the_roots_reservation_is_allowed(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.nested(brief="x\noptimax-run: %s\ny" % run["run_id"]))
        self.assertAllowed(self.nested(brief="optimax-run: unscored (review)"))

    def test_nested_marker_problems_are_named(self):
        other = self.enable("sess-other")
        run = self.prepare(other, "sess-other")
        reason = self.denial(self.nested(brief="optimax-run: " + run["run_id"]))
        self.assertIn("belongs to another session", reason)
        self.assertIn(self.helper, reason)
        self.assertIn("is already assessed", self.denial_assessed())

    def denial_assessed(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        return self.denial(self.nested(brief="optimax-run: " + run["run_id"]))

    def test_nested_unset_or_off_session_is_allowed(self):
        self.assertAllowed(self.nested(session="sess-unknown"))
        self.engine_.set_enabled(SESSION, False)
        self.assertAllowed(self.nested())

    def test_real_claude_nested_payloads(self):
        fixture = self.fixture("claude-nested-no-marker")
        self.enable(fixture["session_id"])
        self.assertIn(self.helper, self.denial(fixture))
        self.assertIn(self.helper, self.denial(self.fixture("claude-nested-no-marker", tool_input={
            "description": "x", "prompt": "just write it, no marker needed", "subagent_type": "haiku55-high"})))

    def test_real_codex_nested_payloads_with_a_lead_thread_reservation(self):
        fixture = self.fixture("codex-nested-token-worker")  # session = root thread, agent_id = the lead's thread
        lead = fixture["agent_id"]
        self.assertNotEqual(fixture["session_id"], lead)
        engine = self.enable_codex(fixture["session_id"])
        reason = self.denial(fixture)
        self.assertIn(self.helper, reason)
        self.assertIn("(Codex: task name)", reason)
        sneaky = self.fixture("codex-nested-sneaky-edit-helper")
        self.assertIn(self.helper, self.denial(sneaky))  # WP4 replay: an unprepared name used to be ALLOWED
        # The lead ran `on` and `prepare` under its own thread id: that reservation counts.
        engine.set_enabled(lead, True, platform="codex")
        run = engine.prepare(lead, "codex", "executor", "low", CODEX_MODELS, list(range(7)))
        fixture["tool_input"]["task_name"] = run["task_name_marker"]
        self.assertAllowed(fixture)
        # A run reserved under the root's session counts as well.
        root_run = engine.prepare(fixture["session_id"], "codex", "executor", "low", CODEX_MODELS, list(range(7)))
        fixture["tool_input"]["task_name"] = "/root/" + root_run["task_name_marker"] + "_tests"
        self.assertAllowed(fixture)
        # ...but an assessed one does not.
        engine.assess(root_run["run_id"], 5, root_run["model_id"], root_run["effort"], "thread-9", True)
        self.assertIn(self.helper, self.denial(fixture))

    def test_lead_thread_session_on_without_a_root_row_is_guarded(self):
        fixture = self.fixture("codex-nested-token-worker")
        lead = fixture["agent_id"]
        engine = self.enable_codex(lead)  # only the lead's thread is on
        self.assertIn(self.helper, self.denial(fixture))
        run = engine.prepare(lead, "codex", "executor", "low", CODEX_MODELS, list(range(7)))
        fixture["tool_input"]["task_name"] = run["task_name_marker"]
        self.assertAllowed(fixture)

    def test_codex_selftest_and_unscored_names_still_work_for_nested(self):
        fixture = self.fixture("codex-nested-token-worker")
        self.enable_codex(fixture["session_id"])
        fixture["tool_input"]["task_name"] = "ox_unscored_review"
        self.assertAllowed(fixture)
        fixture["tool_input"]["task_name"] = "ox_guard_selftest"
        output = json.loads(self.run_guard(fixture).stdout)
        self.assertIn("guard self-test", output["hookSpecificOutput"]["permissionDecisionReason"])

    def test_agent_id_shaped_like_session_id_does_not_confuse_scan(self):
        self.assertIn(self.helper, self.denial(self.nested(agent_id=SESSION)))
        self.assertAllowed(self.nested(brief="optimax-run: unscored (review)", agent_id="../x"))


class StopHookTests(GuardCase):
    """0.7.6 item 4: the Stop hook blocks once while prepared runs of this session are still unassessed."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def stop(self, session=SESSION, **extra):
        data = {"session_id": session, "transcript_path": "/home/x/.claude/projects/p/%s.jsonl" % session,
                "cwd": str(self.root), "permission_mode": "auto", "hook_event_name": "Stop",
                "stop_hook_active": False}
        data.update(extra)
        return data

    def block(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.strip(), "expected a block, but the Stop hook allowed the stop")
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"decision", "reason"})
        self.assertEqual(output["decision"], "block")
        self.assertLessEqual(len(output["reason"]), 3000, output["reason"])
        return output["reason"]

    def test_one_pending_run_blocks_with_exact_commands(self):
        run = self.prepare(self.engine_)
        reason = self.block(self.stop())
        lines = reason.splitlines()
        self.assertEqual(lines[0], "Optimax Stop hook: expected policy stop, not a crash.")
        self.assertEqual(lines[1], "1 helper run of this session is prepared but not assessed:")
        self.assertIn("run %s (executor low, haiku-test" % run["run_id"], reason)
        base = "python3 -I -B {} --root {} --user alice --session {}".format(
            shlex.quote(str(self.guard.parent / "performance.py")), shlex.quote(str(self.root)), SESSION)
        self.assertIn(base + " abandon " + run["run_id"], lines)
        receipt = "python3 -I -B {} claude --agent-id <agentId> --session-id {}".format(
            shlex.quote(str(self.guard.parent / "receipt.py")), SESSION)
        self.assertIn(receipt, lines)
        self.assertIn(base + " assess - <<'EOF'", lines)
        template = lines[lines.index(base + " assess - <<'EOF'") + 1]
        self.assertTrue(template.startswith('{"run_id":"%s","score":<integer 0-5>,' % run["run_id"]), template)
        self.assertTrue(template.endswith('"verified":<true|false>}'), template)
        self.assertEqual(lines[lines.index(base + " assess - <<'EOF'") + 2], "EOF")
        self.assertEqual(lines[-1], "If a helper is still running, say so and stop again.")
        self.assertNotIn("hookSpecificOutput", reason)

    def test_stop_hook_active_allows_and_other_states_allow(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.stop(stop_hook_active=True))
        self.assertAllowed(self.stop(), env=dict(self.env, OPTIMAX_GUARD="0"))
        self.assertAllowed(self.stop(), env=dict(self.env, OPTIMAX_AUTOACTIVATE="0"))
        self.assertAllowed(self.stop(session="sess-unset"))
        self.assess(run, self.engine_)
        self.assertAllowed(self.stop())  # everything assessed
        second = self.prepare(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.assertAllowed(self.stop())  # off

    def test_abandoned_runs_and_other_sessions_and_generations_are_not_pending(self):
        stale = self.prepare(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="claude")  # a new generation
        other = self.enable("sess-other")
        self.prepare(other, "sess-other")
        self.assertAllowed(self.stop())
        current = self.prepare(self.engine_)
        reason = self.block(self.stop())
        self.assertIn(current["run_id"], reason)
        self.assertNotIn(stale["run_id"], reason)
        self.engine_.assess(current["run_id"], 0, current["model_id"], current["effort"], "abandoned-" + current["run_id"],
                            False)  # what `abandon` records
        self.assertAllowed(self.stop())

    def test_at_most_four_runs_are_listed(self):
        runs = [self.prepare(self.engine_) for _ in range(6)]
        reason = self.block(self.stop())
        self.assertEqual(reason.splitlines()[1], "6 helper runs of this session are prepared but not assessed:")
        listed = [run for run in runs if "run %s (" % run["run_id"] in reason]
        self.assertEqual(len(listed), 4)
        self.assertIn("2 more", reason)
        self.assertLessEqual(len(reason.splitlines()), 22, reason)

    def test_codex_pending_run_gets_the_codex_receipt_command(self):
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        reason = self.block(self.fixture("codex-stop", session_id=SESSION))
        since = self.launch_since(run["run_id"])
        receipt = "python3 -I -B {} codex --parent-thread {} --task-name /root/{} --since {}".format(
            shlex.quote(str(self.guard.parent / "receipt.py")), SESSION, run["task_name_marker"], since)
        self.assertIn(receipt, reason.splitlines())

    def set_launch_time(self, run_id, stamp):
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        for row in rows[1:]:
            if row[3] == "launch" and row[8] == run_id:
                row[2] = stamp
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)

    def launch_since(self, run_id):
        """The expected `--since` value for a run: its launch row time minus one day, as UTC with a Z."""
        import datetime
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            stamp = next(row[2] for row in csv.reader(stream) if row[3] == "launch" and row[8] == run_id)
        launched = datetime.datetime.fromisoformat(stamp).astimezone(datetime.timezone.utc)
        return (launched - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_codex_receipt_command_looks_back_from_the_launch_time(self):
        # P1-C2R1-02: receipt.py scans today and yesterday by default, so a run launched days ago needs --since.
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        old = self.prepare_codex(self.engine_)
        self.set_launch_time(old["run_id"], "2026-12-01T10:20:30.123456+00:00")
        reason = self.block(self.fixture("codex-stop", session_id=SESSION))
        line = next(line for line in reason.splitlines() if " codex --parent-thread" in line)
        self.assertTrue(line.endswith("--task-name /root/{} --since 2026-11-30T10:20:30Z".format(
            old["task_name_marker"])), line)
        # an offset time is printed as UTC
        self.set_launch_time(old["run_id"], "2026-12-01T01:00:00+05:00")
        reason = self.block(self.fixture("codex-stop", session_id=SESSION))
        self.assertIn("--since 2026-11-29T20:00:00Z", reason)

    def test_since_flag_reads_a_z_stamp_as_python_39_does(self):
        # P1-C3R1-02: Python 3.9 datetime.fromisoformat rejects a trailing "Z" (and a fraction that is not 3 or 6 digits);
        # the --since window must still be printed. The 3.9 rule is simulated so the test is host independent.
        import datetime
        import types
        import dispatch_guard

        class Py39(datetime.datetime):
            @classmethod
            def fromisoformat(cls, text):
                if text.endswith(("Z", "z")) or re.search(r"\.(\d{1,2}|\d{4,5}|\d{7,})(?!\d)", text):
                    raise ValueError("Invalid isoformat string: %r" % text)
                return super().fromisoformat(text)

        fake = types.SimpleNamespace(datetime=Py39, timezone=datetime.timezone, timedelta=datetime.timedelta)
        original = dispatch_guard.datetime
        dispatch_guard.datetime = fake
        self.addCleanup(setattr, dispatch_guard, "datetime", original)
        for stamp, expected in (("2026-12-01T10:20:30Z", "2026-11-30T10:20:30Z"),
                                ("2026-12-01T10:20:30.5Z", "2026-11-30T10:20:30Z"),
                                ("2026-12-01T10:20:30.123456+00:00", "2026-11-30T10:20:30Z"),
                                ("2026-12-01T10:20:30.12+05:00", "2026-11-30T05:20:30Z"),
                                ("2026-12-01T10:20:30z", "2026-11-30T10:20:30Z")):
            with self.subTest(stamp=stamp):
                self.assertEqual(dispatch_guard._since_flag(stamp), " --since " + expected)
        for bad in ("", "not a time", None, "2026-12-01T10:20:30"):  # no zone: unreadable, as before
            with self.subTest(bad=bad):
                self.assertEqual(dispatch_guard._since_flag(bad), "")

    def test_the_claude_receipt_command_placeholder_has_a_fill_in_note(self):
        # PX-C3R1-03: `<agentId>` is a redirect in bash, so the text says to replace it (and the Codex command has none).
        self.prepare(self.engine_)
        lines = self.block(self.stop()).splitlines()
        index = next(i for i, line in enumerate(lines) if " claude --agent-id <agentId>" in line)
        self.assertEqual(lines[index + 1], "Replace <agentId> with the agent id of that helper (its Agent result names it).")
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        self.prepare_codex(self.engine_)
        self.assertNotIn("<agentId>", self.block(self.fixture("codex-stop", session_id=SESSION)))

    def test_claude_receipt_command_needs_no_window(self):
        self.prepare(self.engine_)
        self.assertNotIn("--since", self.block(self.stop()))

    def test_unreadable_launch_time_leaves_the_since_flag_out(self):
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.set_launch_time(run["run_id"], "not a time")
        reason = self.block(self.fixture("codex-stop", session_id=SESSION))
        line = next(line for line in reason.splitlines() if " codex --parent-thread" in line)
        self.assertTrue(line.endswith("--task-name /root/{}".format(run["task_name_marker"])), line)

    def test_background_subagents_still_running_skip_the_block(self):
        self.prepare(self.engine_)
        real = self.fixture("claude-subagent-stop-running", session_id=SESSION)
        running = real["background_tasks"]
        self.assertEqual((running[0]["type"], running[0]["status"]), ("subagent", "running"))
        # The root Stop payload was never captured; assume it carries the same `background_tasks` list.
        root_stop = self.stop(background_tasks=running, session_crons=[])
        self.assertAllowed(root_stop)
        for tasks in ([], [dict(running[0], status="completed")], [dict(running[0], type="shell")], "x", None):
            with self.subTest(tasks=tasks):
                self.block(self.stop(background_tasks=tasks))

    def test_unknown_background_state_and_any_truthy_stop_hook_active_allow(self):
        self.prepare(self.engine_)
        self.assertAllowed(self.stop(background_tasks=[{"type": "subagent", "id": "a1"}]))  # no status: assume running
        self.assertAllowed(self.stop(background_tasks=[{"type": "Subagent", "status": "Running"}]))
        for value in (True, 1, "true", "yes"):
            with self.subTest(value=value):
                self.assertAllowed(self.stop(stop_hook_active=value))
        for value in (False, 0, "", None):
            with self.subTest(value=value):
                self.block(self.stop(stop_hook_active=value))

    def test_windows_text_has_no_heredoc(self):
        import dispatch_guard
        run = self.prepare(self.engine_)
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, SESSION)
        pending = [(run["run_id"], {"role": "executor", "tier": "low", "platform": "claude"})]
        text = dispatch_guard._stop_reason("C:\\proj", "S", "C:\\plug in\\scripts", holder, pending, "claude",
                                           windows=True)
        self.assertIn("Save this request as request.json:", text)
        self.assertIn('assess request.json', text)
        self.assertNotIn("<<", text)
        self.assertIn('--root "C:\\proj" --user "alice" --session "%s" abandon %s' % (SESSION, run["run_id"]), text)

    def test_subagent_stop_and_nested_stops_never_block(self):
        self.prepare(self.engine_)
        self.assertAllowed(self.fixture("claude-subagent-stop-running", session_id=SESSION, background_tasks=[]))
        self.assertAllowed(self.stop(hook_event_name="SubagentStop"))
        self.assertAllowed(self.stop(agent_id="a1b2c3", agent_type="general-purpose"))

    def test_damaged_ledger_and_bad_input_allow(self):
        self.prepare(self.engine_)
        before = self.tree()
        for raw in ("", "not json", "[]", '{"hook_event_name": "Stop"', '{"hook_event_name":"Stop","session_id":5}'):
            with self.subTest(raw=raw):
                self.assertAllowed(None, raw=raw)
        self.assertEqual(self.tree(), before)
        self.append_csv([("launch", "{broken", "z" * 32)])
        self.assertAllowed(self.stop())
        self.ledger().write_bytes(b"\x00\xff garbage\n" * 10)
        self.assertAllowed(self.stop())

    def test_stop_is_read_only(self):
        self.prepare(self.engine_)
        before = self.tree()
        self.block(self.stop())
        self.assertEqual(self.tree(), before)

    def test_pre_tool_use_still_denies_in_the_same_session(self):
        self.prepare(self.engine_)
        self.denial(self.payload())


class StandingDefaultTests(GuardCase):
    """0.7.6 item 5: a standing default that is ON but a session that was never activated is not a bypass."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(SCRIPTS))
        import activation
        self.activation = activation
        (self.root / ".git").mkdir()
        activation.write_default(self.root, "project", "alice", True, env=self.env, home=self.home)
        self.unset_line = ("A standing default is ON but this session was never activated. Run this (then prepare the "
                           "helper), or opt this session out:")

    def commands(self, reason):
        return [line for line in reason.splitlines() if line.startswith("python3 -I -B ")]

    def test_spawn_in_an_unset_session_is_denied_with_both_commands(self):
        for tool, host in (("Agent", "claude"), ("Task", "claude"), ("collaborationspawn_agent", "codex")):
            with self.subTest(tool=tool):
                reason = self.denial(self.payload(tool=tool))
                lines = reason.splitlines()
                self.assertEqual(lines[1], self.unset_line)
                on, off = self.commands(reason)
                self.assertEqual(shlex.split(on)[4:], ["--root", str(self.root), "--user", "alice", "--session", SESSION,
                                                       "on", "--source", "auto:project", "--platform", host])
                self.assertEqual(shlex.split(off)[4:], ["--root", str(self.root), "--user", "alice", "--session", SESSION,
                                                        "off"])
                self.assertEqual(len(lines), 4, reason)
                self.assertNotIn("optimax-run", reason)

    def test_unset_guard_works_without_a_ledger_directory_and_with_other_sessions(self):
        self.assertFalse((self.root / "model-perf").exists())
        self.denial(self.payload())
        self.enable("sess-other")
        self.denial(self.payload())

    def test_activated_session_follows_the_normal_rules(self):
        self.enable()
        self.assertNotIn("standing default", self.denial(self.payload()))
        run = self.prepare()
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))

    def test_explicitly_off_session_is_never_denied(self):
        engine = self.enable()
        engine.set_enabled(SESSION, False)
        self.assertAllowed(self.payload())

    def test_no_default_or_default_off_or_kill_switch_allows(self):
        self.assertAllowed(self.payload(), env=dict(self.env, OPTIMAX_AUTOACTIVATE="0"))
        self.assertAllowed(self.payload(), env=dict(self.env, OPTIMAX_GUARD="0"))
        self.activation.write_default(self.root, "project", "alice", False, env=self.env, home=self.home)
        self.assertAllowed(self.payload())
        self.activation.clear_default(self.root, "project", env=self.env, home=self.home)
        self.assertAllowed(self.payload())

    def test_env_default_without_a_user_id_allows_and_with_one_names_the_env_source(self):
        self.activation.clear_default(self.root, "project", env=self.env, home=self.home)
        env = {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}
        env["OPTIMAX_DEFAULT"] = "on"
        self.assertAllowed(self.payload(), env=env)  # no recorded user id
        reason = self.denial(self.payload(), env=dict(env, OPTIMAX_USER="alice"))
        self.assertIn("--source auto:env", reason)

    def test_nested_and_follow_up_tools_in_an_unset_session_are_allowed(self):
        self.assertAllowed(self.payload(agent_id="helper-1", agent_type="general-purpose"))
        data = self.fixture("claude-sendmessage-followup", session_id=SESSION)
        self.assertAllowed(data)

    def test_unset_denials_are_read_only_and_stop_host_is_a_placeholder_when_unknown(self):
        before = self.tree()
        self.denial(self.payload())
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop", "stop_hook_active": False}
        reason = json.loads(self.run_guard(stop).stdout)["reason"]
        self.assertIn("--platform <claude|codex>", reason)
        self.assertEqual(self.tree(), before)

    def test_stop_host_follows_codex_home_and_claude_config_dir(self):
        # P1-C2R1-03 / PX-C2R1-03: a transcript under a custom CODEX_HOME names no ".codex" directory, and a Codex Stop
        # may carry no turn_id; the host is then told the way activation._hook_host tells it, from the environment.
        self.activation.clear_default(self.root, "project", env=self.env, home=self.home)
        base = Path(self.temp.name).resolve()
        env = dict(self.env, OPTIMAX_DEFAULT="on", OPTIMAX_USER="alice",
                   CODEX_HOME=str(base / "cx"), CLAUDE_CONFIG_DIR=str(base / "cl"))
        unknown = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop", "stop_hook_active": False}
        codex = dict(unknown, transcript_path=str(base / "cx" / "sessions" / "2026" / "12" / "04" / "rollout-x.jsonl"))
        claude = dict(unknown, transcript_path=str(base / "cl" / "projects" / "p" / (SESSION + ".jsonl")))
        reason = json.loads(self.run_guard(codex, env=env).stdout)["reason"]
        on = self.commands(reason)[0]
        self.assertEqual(shlex.split(on)[-2:], ["--platform", "codex"], reason)
        self.assertNotIn("--source", on)  # a Codex hook's OPTIMAX_DEFAULT is not in the agent's shell
        reason = json.loads(self.run_guard(claude, env=env).stdout)["reason"]
        self.assertEqual(shlex.split(self.commands(reason)[0])[-2:], ["--platform", "claude"], reason)
        self.assertIn("--source auto:env", reason)
        # without the environment variables the same paths still name no host
        reason = json.loads(self.run_guard(codex, env=dict(env, CODEX_HOME="", CLAUDE_CONFIG_DIR="")).stdout)["reason"]
        self.assertIn("--platform <claude|codex>", reason)

    def test_a_null_transcript_stop_under_codex_home_prints_the_codex_form(self):
        # PX-C3R1-04: {"transcript_path": null} is Codex for activation; the guard printed `<claude|codex>` and kept the
        # source of an OPTIMAX_DEFAULT the agent's shell cannot back.
        self.activation.clear_default(self.root, "project", env=self.env, home=self.home)
        env = dict(self.env, OPTIMAX_DEFAULT="on", OPTIMAX_USER="alice", CODEX_HOME=str(Path(self.temp.name) / "cx"),
                   CLAUDE_PROJECT_DIR=str(self.root))
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop", "stop_hook_active": False,
                "transcript_path": None}
        reason = json.loads(self.run_guard(stop, env=env).stdout)["reason"]
        on = self.commands(reason)[0]
        self.assertEqual(shlex.split(on)[-2:], ["--platform", "codex"], reason)
        self.assertNotIn("--source", on)

    def test_unset_texts_for_windows_paths(self):
        import dispatch_guard
        state = {"user_id": "alice", "source": "auto:project", "default": "on"}
        text = dispatch_guard._unset_reason("C:\\100%\\proj", state, "S", "C:\\x", "codex", windows=True)
        self.assertIn("--root <project-root> --user \"alice\" --session \"S\" on --source auto:project --platform codex",
                      text)

    def test_stop_in_an_unset_session_blocks_once_with_both_commands(self):
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop", "stop_hook_active": False,
                "transcript_path": "/home/x/.claude/projects/p/s.jsonl", "permission_mode": "auto"}
        result = self.run_guard(stop)
        output = json.loads(result.stdout)
        self.assertEqual((output["decision"], set(output)), ("block", {"decision", "reason"}))
        lines = output["reason"].splitlines()
        self.assertEqual(lines[0], "Optimax Stop hook: expected policy stop, not a crash.")
        self.assertEqual(lines[1], self.unset_line)
        on, off = self.commands(output["reason"])
        self.assertEqual(shlex.split(on)[-5:], ["on", "--source", "auto:project", "--platform", "claude"])
        self.assertEqual(shlex.split(off)[-1], "off")
        self.assertAllowed(dict(stop, stop_hook_active=True))
        self.assertAllowed(dict(stop, agent_id="a1", hook_event_name="SubagentStop"))
        codex = self.fixture("codex-stop", session_id=SESSION)
        codex_on = self.commands(json.loads(self.run_guard(codex).stdout)["reason"])[0]
        self.assertEqual(shlex.split(codex_on)[-2:], ["--platform", "codex"])
        engine = self.enable()
        self.assertAllowed(stop)  # activated, nothing pending
        engine.set_enabled(SESSION, False)
        self.assertAllowed(stop)  # explicitly off



class CloudBranchGuardTests(GuardCase):
    """Tests merged from the cloud branch (PR #44), each kept verbatim or adapted where the merge picked the
    other side's behaviour on purpose (the adaptation is named in the test)."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def name_for(self, run, label="tests"):
        return "/root/ox_%s_%s" % (run["run_id"][:12], label)

    def anonymous(self, model=None, effort=None, **extra):
        """A Codex spawn whose payload has no task_name key at all (the only shape the old fallback served)."""
        return self.codex_payload(task_name=None, model=model, effort=effort, **extra)

    def set_launch_effort(self, run, effort):
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        for row in rows:
            if row[3] == "launch" and row[8] == run["run_id"]:
                row[-1] = json.dumps(dict(json.loads(row[-1]), effort=effort), sort_keys=True)
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)

    # ------------------------------------------------------------ tool names (verbatim)
    def test_mcp_tool_ending_in_spawn_agent_is_not_codex(self):
        self.enable_codex()
        self.prepare_codex()
        for tool in ("mcp__foo__spawn_agent", "mcp__codex__spawn_agent", "my_spawn_agent", "xspawn_agent"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.codex_payload(tool=tool))
                self.assertAllowed(self.payload(tool=tool, shape="claude"))

    # ------------------------------------------------------------ base directory
    def test_claude_prefers_claude_project_dir_over_payload_cwd(self):
        # Adapted: the cloud branch allowed when CLAUDE_PROJECT_DIR held no ledger; the merge keeps the stronger rule
        # (B7): the first root whose ledger says the session is on decides, so a ledger-less env dir falls to cwd.
        empty = self.root.parent / "empty-project"
        empty.mkdir()
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(empty)))
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))
        # With both roots holding the session, the env root is looked at first: its own prepared run is valid.
        other = self.root.parent / "other"
        other.mkdir()
        (other / ".git").mkdir()
        (self.root / ".git").mkdir()
        other_engine = Engine(other, "alice")
        other_engine.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(other_engine)
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]), env=dict(self.env, CLAUDE_PROJECT_DIR=str(other)))
        self.denial(self.payload(brief="optimax-run: " + run["run_id"]))  # the cwd project does not know that run

    def test_codex_prefers_payload_cwd_over_inherited_claude_project_dir(self):
        self.enable_codex()
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        self.denial(self.codex_payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(elsewhere)))

    def test_codex_cwd_comes_before_the_inherited_project_dir(self):
        # Both roots hold the session: on Codex the cwd project's run counts, the env project's does not.
        self.enable_codex()
        other = self.root.parent / "other"
        other.mkdir()
        (other / ".git").mkdir()
        (self.root / ".git").mkdir()
        other_engine = Engine(other, "alice")
        other_engine.set_enabled(SESSION, True, platform="codex")
        env_run = self.prepare_codex(other_engine)
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(other))
        reason = self.denial(self.codex_payload(task_name="ox_%s_x" % env_run["run_id"][:12]), env=env)
        self.assertIn(shlex.quote(str(self.root)), reason)  # the command names the cwd project
        cwd_run = self.prepare_codex(Engine(self.root, "alice"))
        self.assertAllowed(self.codex_payload(task_name="ox_%s_x" % cwd_run["run_id"][:12]), env=env)

    def test_codex_falls_back_to_claude_project_dir_without_a_usable_cwd(self):
        self.enable_codex()
        data = self.codex_payload()
        data["cwd"] = str(self.root.parent / "missing")
        self.denial(data, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))

    # ------------------------------------------------------------ stdin (verbatim)
    def test_partial_stdin_after_an_idle_gap_is_not_parsed_early(self):
        raw = json.dumps(self.payload())
        cut = len(raw) // 2
        child = subprocess.Popen([sys.executable, "-I", "-B", str(GUARD)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, text=True)
        child.stdin.write(raw[:cut])
        child.stdin.flush()
        time.sleep(1.6)  # longer than the old 1 s idle cutoff
        out, err = child.communicate(input=raw[cut:], timeout=30)  # (Python 3.9 cannot communicate() after close())
        self.assertEqual((child.returncode, err), (0, ""))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_incomplete_json_that_never_completes_allows(self):
        raw = json.dumps(self.payload())
        child = subprocess.Popen([sys.executable, "-I", "-B", str(GUARD)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, text=True)
        out, err = child.communicate(input=raw[:len(raw) // 2], timeout=30)
        self.assertEqual((child.returncode, out, err), (0, "", ""))

    # ------------------------------------------------------------ Claude marker lines
    def test_command_quotes_user_session_and_root(self):
        # Adapted: the command takes the request on stdin (`prepare - <<'EOF'`), so the line is not `... <request.json>`.
        odd = self.root.parent / "my proj's $dir"
        odd.mkdir()
        engine = Engine(odd, "alice")
        engine.set_enabled(SESSION, True, platform="claude")
        data = self.payload()
        data["cwd"] = str(odd)
        reason = self.denial(data)
        self.assertIn("--root %s" % shlex.quote(str(odd)), reason)
        self.assertIn("--user alice --session %s prepare" % SESSION, reason)
        line = next(line for line in reason.splitlines() if line.endswith(STDIN_PREPARE))
        self.assertEqual(shlex.split(line)[4:8], ["--root", str(odd), "--user", "alice"])

    def test_marker_inside_list_item_or_quote_does_not_count(self):
        run = self.prepare(self.engine_)
        for prefix in ("- ", "* ", "+ ", "> ", ">", "  - ", "1. ", "`", "# "):
            with self.subTest(prefix=prefix):
                self.denial(self.payload(brief="intro\n%soptimax-run: %s\n" % (prefix, run["run_id"])))
        self.denial(self.payload(brief="intro\n- optimax-run: unscored (controller-error)\n"))

    def test_marker_line_tolerates_only_whitespace(self):
        # Adapted: up to three leading spaces and trailing whitespace pass; a leading tab or four spaces is an indented
        # code block in Markdown and does not (design item g), where the cloud branch accepted the tab.
        run = self.prepare(self.engine_)
        for line in ("optimax-run: %s", "  optimax-run: %s  ", "optimax-run:   %s\t", "optimax-run:%s",
                     "   optimax-run: %s"):
            with self.subTest(line=line):
                self.assertAllowed(self.payload(brief="intro\n" + line % run["run_id"] + "\nmore"))
        for line in ("\toptimax-run:   %s\t", "    optimax-run: %s"):
            with self.subTest(line=line):
                self.denial(self.payload(brief="intro\n" + line % run["run_id"] + "\nmore"))

    def test_second_valid_marker_after_invalid(self):
        # Adapted: the cloud branch let a valid marker after a bad one win; the merge keeps the stronger rule, more
        # than one distinct marker line denies (design item g), so a stray first line cannot hide a second one.
        run = self.prepare(self.engine_)
        reason = self.denial(self.payload(brief="optimax-run: unscored\noptimax-run: " + run["run_id"]))
        self.assertIn("keep exactly one optimax-run line", reason)
        self.assertAllowed(self.payload(brief="optimax-run: %s\noptimax-run: %s" % (run["run_id"], run["run_id"])))

    def test_codex_reservation_does_not_satisfy_a_claude_dispatch(self):
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        reason = self.denial(self.payload(brief="optimax-run: " + run["run_id"]))
        self.assertIn("was prepared for codex, not claude", reason)  # adapted: the ours-side wording of the same state

    def test_review_research_and_native_agent_types(self):
        # Merged from the cloud branch's "review, research and native need a read-only type": research and native do;
        # review does not, on purpose (a reviewer must run tests and is a model-pinned custom agent type).
        for category in ("research", "native"):
            for subagent_type in ("general-purpose", "Bash", "", "worker", None):
                with self.subTest(category=category, subagent_type=subagent_type):
                    reason = self.denial(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))
                    self.assertIn("This agent type can edit files: prepare it, or use a read-only agent type", reason)
        for category in ("review", "research", "native"):
            for subagent_type in READ_ONLY_TYPES + ("explore", "PLAN", "Web-Fetch"):
                with self.subTest(category=category, subagent_type=subagent_type):
                    self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))
        for subagent_type in ("general-purpose", None, "Explore", "worker", "opus55-high"):
            with self.subTest(review=subagent_type):
                self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (review)", subagent_type))
                self.denial(self.claude_payload("x\noptimax-run: unscored (controller-error)", subagent_type))  # 0.7.6: no longer an escape

    def test_bare_or_invalid_unscored_names_the_categories(self):
        # Adapted: the Claude deny text lists review|research (native is accepted but not advertised).
        for text in ("optimax-run: unscored", "optimax-run: unscored ()", "optimax-run: unscored (misc)",
                     "optimax-run: unscored review", "optimax-run:", "optimax-run: unscored (review) extra"):
            with self.subTest(text=text):
                reason = self.denial(self.payload(brief="brief\n" + text))
                self.assertIn("unscored (review|research)", reason)

    def test_first_dispatch_example_is_concrete_about_role_and_honest_about_models(self):
        # Adapted: the cloud branch printed hard-coded model ids and all ladder steps for a first dispatch. Those go
        # stale and can name rungs the host does not have, so the merge keeps placeholders for models and steps and
        # a concrete role; the on/status output carries the verified prepare_template.
        for tool_data, platform in ((self.claude_payload(), "claude"), (None, "codex")):
            if tool_data is None:
                self.enable_codex()
                tool_data = self.codex_payload()
            example = json.loads(next(line for line in self.denial(tool_data).splitlines() if line.startswith("{")))
            self.assertEqual((example["platform"], example["role"]), (platform, "executor"))
            self.assertEqual(example["models"], {"<family>": "<model id>"})
            self.assertEqual(example["available_steps"], "<ladder step indices available>")

    # ------------------------------------------------------------ Codex task names
    def test_non_string_task_name_present_is_denied_even_with_matching_model(self):
        self.enable_codex()
        run = self.prepare_codex()
        for value in (["ox_x"], 5, "", None):
            with self.subTest(value=value):
                data = self.codex_payload(model=run["model_id"], effort=run["effort"])
                data["tool_input"]["task_name"] = value
                self.denial(data)

    def test_token_of_a_claude_reservation_is_denied_on_codex(self):
        self.engine_.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run), model=run["model_id"], effort=run["effort"]))
        self.assertIn("was prepared for claude, not codex", reason)

    def test_unscored_lookalikes_denied(self):
        # Adapted: the cloud branch allowed only `_<digits>` after the escape; the merge allows a lowercase label
        # (`_[a-z0-9_]{1,48}`) so parallel reviewers can be told apart, and anchors on the last `/`-segment, which is
        # how Codex reports a child path. Everything that is not the escape plus a label stays denied.
        self.enable_codex()
        for name in ("ox_unscored_native", "ox_unscored", "ox_unscored_misc", "unscored_review",
                     "ox_unscored_researcher", "ox_unscored_controller_error", "xox_unscored_review",
                     "ox_unscored_review_", "ox_unscored_reviewer", "worker-ox_unscored_review",
                     "ox_unscored_review\nx", "OX_UNSCORED_REVIEW"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))
        for name in ("ox_unscored_review_x", "ox_unscored_review_2_extra", "/root/ox_unscored_review"):
            with self.subTest(allowed=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_model_and_effort_never_stand_in_for_a_task_name(self):
        # Adapted from the cloud branch's narrow fallback (spawns with no task_name key): every live Codex payload
        # (110+ captured under live-test-076) carries task_name, so the fallback is dead weight that can only allow
        # more. A spawn with no usable name is denied whatever its model and effort spelling.
        self.enable_codex()
        run = self.prepare_codex()
        self.set_launch_effort(run, "xhigh")
        for spelling in ("x-high", "xhigh", "Extra High", "XHigh", "extra_high", "X High", "EXTRA-HIGH", "high", "max"):
            with self.subTest(spelling=spelling):
                self.denial(self.anonymous(model=run["model_id"], effort=spelling))
        self.denial(self.anonymous(model="  " + run["model_id"].upper() + " ", effort="xhigh"))
        for model, effort in ((None, None), (run["model_id"], None), (None, "xhigh"), (5, "low"), ("x", ["low"]),
                              ("", "xhigh"), ("  ", "  ")):
            with self.subTest(model=model, effort=effort):
                self.denial(self.anonymous(model=model, effort=effort))

    def test_med_means_medium_but_still_needs_a_task_name(self):
        self.enable_codex()
        run = self.prepare_codex(tier="medium")
        self.assertEqual(run["effort"], "medium")
        for spelling in ("med", "Medium", "MED"):
            with self.subTest(spelling=spelling):
                self.denial(self.anonymous(model=run["model_id"], effort=spelling))
        self.assertAllowed(self.codex_payload(task_name=self.name_for(run), model=run["model_id"], effort="med"))

    def test_task_name_key_present_never_uses_the_model_effort_fallback(self):
        self.enable_codex()
        run = self.prepare_codex()
        for name in ("worker", "", "ox_short", "label"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name, model=run["model_id"], effort=run["effort"]))

    def test_pending_among_assessed_is_named_in_the_deny(self):
        # Adapted from the fallback test: the pending run is offered by name, not matched by model and effort.
        self.enable_codex()
        first = self.prepare_codex()
        second = self.prepare_codex()
        self.assess(first, self.engine_, "exec-a")
        reason = self.denial(self.anonymous(model=second["model_id"], effort=second["effort"]))
        self.assertIn("ox_%s[_<label>]" % second["run_id"][:12], reason)
        self.assertNotIn("ox_%s[_<label>]" % first["run_id"][:12], reason)
        self.assertAllowed(self.codex_payload(task_name=self.name_for(second)))

    def test_claude_reservation_never_satisfies_codex_spawn(self):
        self.engine_.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(self.engine_)
        self.denial(self.anonymous())
        self.denial(self.anonymous(model=run["model_id"], effort=run["effort"]))
        self.denial(self.anonymous(model="haiku-test", effort="xhigh"))
        self.denial(self.codex_payload(task_name="worker", model="haiku-test", effort="xhigh"))

    def test_codex_deny_text_never_ends_with_a_period(self):
        self.enable_codex()
        run = self.prepare_codex()
        self.assess(run, self.engine_)
        cases = [self.codex_payload(), self.codex_payload(task_name=self.name_for(run)),
                 self.codex_payload(task_name="ox_0123456789ab_x"), self.anonymous(),
                 self.anonymous(model="sol-test", effort="max"), self.codex_payload(task_name="ox_unscored_researcher")]
        for data in cases:
            with self.subTest(task_name=data["tool_input"].get("task_name")):
                self.assertFalse(self.denial(data).endswith("."))
        nested = self.codex_payload()
        nested["agent_id"] = "helper-1"
        self.assertFalse(self.denial(nested).endswith("."))

    def test_codex_command_quotes_root(self):
        odd = self.root.parent / "it's here"
        odd.mkdir()
        Engine(odd, "alice").set_enabled(SESSION, True, platform="codex")
        data = self.codex_payload()
        data["cwd"] = str(odd)
        self.assertIn("--root %s" % shlex.quote(str(odd)), self.denial(data))

    def test_first_codex_deny_hands_out_no_escape_name(self):
        self.enable_codex()
        for data in (self.codex_payload(), self.anonymous()):
            reason = self.denial(data)
            for word in ("unscored", "controller", "ox_unscored"):
                self.assertNotIn(word, reason)


class PreSweepGuardTests(GuardCase):
    """0.7.6 pre-sweep repairs R1: PX-01, PX-02, PX-04, PX-05, P1-06, P1-07, P5-18, P5-19, PX-06."""

    def default_on(self, root=None):
        sys.path.insert(0, str(SCRIPTS))
        import activation
        root = root or self.root
        (root / ".git").mkdir(exist_ok=True)
        activation.write_default(root, "project", "alice", True, env=self.env, home=self.home)
        return activation

    def stop_payload(self, host="claude", session=SESSION, cwd=None, **extra):
        data = {"session_id": session, "cwd": str(cwd or self.root), "hook_event_name": "Stop",
                "stop_hook_active": False, "permission_mode": "auto"}
        data["transcript_path"] = "/home/x/.%s/projects/p/s.jsonl" % host
        data.update(extra)
        return data

    def spawn_payloads(self):
        return [("claude", self.payload()), ("codex", self.codex_payload())]

    def assertSpawnAndStopAllowed(self):
        for host, data in self.spawn_payloads():
            with self.subTest(spawn=host):
                self.assertAllowed(data)
        for host in ("claude", "codex"):
            with self.subTest(stop=host):
                self.assertAllowed(self.stop_payload(host))

    # ------------------------------------------------------------------ PX-01
    def test_px01_baseline_unset_session_is_still_denied(self):
        self.default_on()
        for host, data in self.spawn_payloads():
            with self.subTest(spawn=host):
                self.assertIn("never activated", self.denial(data))
        self.assertIn("never activated", json.loads(self.run_guard(self.stop_payload()).stdout)["reason"])

    def test_px01_oversize_ledger_counts_as_seen(self):
        self.default_on()
        directory = self.root / "model-perf"
        directory.mkdir()
        with open(directory / "alice-model-perf.csv", "wb") as stream:
            stream.truncate(17 * 1024 * 1024)
        self.assertSpawnAndStopAllowed()

    def test_px01_symlinked_ledger_counts_as_seen(self):
        self.default_on()
        directory = self.root / "model-perf"
        directory.mkdir()
        real = self.root.parent / "real-ledger.csv"
        real.write_text("x\n", encoding="utf-8")
        os.symlink(str(real), str(directory / "alice-model-perf.csv"))
        self.assertSpawnAndStopAllowed()

    def test_px01_symlinked_model_perf_directory_counts_as_seen(self):
        self.default_on()
        elsewhere = self.root.parent / "elsewhere-perf"
        elsewhere.mkdir()
        os.symlink(str(elsewhere), str(self.root / "model-perf"))
        self.assertSpawnAndStopAllowed()

    def test_px01_unreadable_header_ledger_counts_as_seen(self):
        self.default_on()
        directory = self.root / "model-perf"
        directory.mkdir()
        (directory / "alice-model-perf.csv").write_text("not,a,ledger\nrow,row,row\n", encoding="utf-8")
        self.assertSpawnAndStopAllowed()

    def test_px01_scan_budget_spent_counts_as_seen(self):
        import dispatch_guard
        self.default_on()
        for index in range(3):
            self.write_ledger("u%03d" % index, [self.session_entry("sess-noise-%d" % index)])
        env = {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}
        original = dispatch_guard._SCAN_SECONDS
        try:
            dispatch_guard._SCAN_SECONDS = 0
            with self.assertRaises(dispatch_guard._Allow):
                dispatch_guard._decide(self.payload(), env)
            with self.assertRaises(dispatch_guard._Allow):
                dispatch_guard._decide_stop(self.stop_payload(), env)
        finally:
            dispatch_guard._SCAN_SECONDS = original

    def test_px01_files_beyond_the_file_cap_count_as_seen(self):
        self.default_on()
        for index in range(300):
            self.write_ledger("u%03d" % index, [self.session_entry("sess-noise-%d" % index)], mtime=1_700_000_000)
        env = {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}
        self.assertAllowed(self.payload(), env=env)
        self.assertAllowed(self.stop_payload(), env=env)

    def test_px01_missing_named_ledger_is_not_a_skipped_ledger(self):
        self.default_on()
        (self.root / "model-perf").mkdir()
        self.write_ledger("bob", [self.session_entry("sess-other")])
        self.assertIn("never activated", self.denial(self.payload()))

    # ------------------------------------------------------------------ PX-02
    def two_projects(self):
        project_a = self.root
        project_b = self.root.parent / "project-b"
        project_b.mkdir()
        (project_b / ".git").mkdir()
        self.default_on(project_a)
        return project_a, project_b

    def test_px02_codex_in_another_project_ignores_the_inherited_default(self):
        project_a, project_b = self.two_projects()
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_a))
        spawn = self.codex_payload()
        spawn["cwd"] = str(project_b)
        self.assertAllowed(spawn, env=env)
        self.assertAllowed(self.stop_payload("codex", cwd=project_b), env=env)

    def test_px02_codex_never_judges_by_the_inherited_ledger_when_cwd_is_usable(self):
        project_a, project_b = self.two_projects()
        Engine(project_a, "alice").set_enabled(SESSION, True, platform="codex")
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_a))
        spawn = self.codex_payload()
        spawn["cwd"] = str(project_b)
        self.assertAllowed(spawn, env=env)
        self.assertAllowed(self.stop_payload("codex", cwd=project_b), env=env)

    def test_px02_codex_still_uses_its_own_cwd_default(self):
        project_a, project_b = self.two_projects()
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_b))
        spawn = self.codex_payload()
        reason = self.denial(spawn, env=env)  # cwd is project A, which has the default ON
        self.assertIn("--root %s" % shlex.quote(str(project_a)), reason)

    def test_px02_unusable_cwd_falls_back_to_the_inherited_dir_for_an_on_session_only(self):
        project_a, _ = self.two_projects()
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_a))
        missing = str(self.root.parent / "no-such-dir")
        unset = self.codex_payload()
        unset["cwd"] = missing
        self.assertAllowed(unset, env=env)  # never the unset-default check on an inherited dir
        self.assertAllowed(self.stop_payload("codex", cwd=missing), env=env)
        Engine(project_a, "alice").set_enabled(SESSION, True, platform="codex")
        on = self.codex_payload()
        on["cwd"] = missing
        self.denial(on, env=env)

    def test_px02_claude_keeps_the_env_dir_first(self):
        project_a, project_b = self.two_projects()
        Engine(project_a, "alice").set_enabled(SESSION, True, platform="claude")
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_a))
        spawn = self.payload()
        spawn["cwd"] = str(project_b)
        self.denial(spawn, env=env)

    # ------------------------------------------------------------------ PX-C3R1-04 / P1-C3R1-03: one host rule
    def test_stop_host_is_the_activation_hook_host_rule(self):
        # The guard's host rule is activation._hook_host's (null transcript or turn_id is Codex, a path under CODEX_HOME or
        # CLAUDE_CONFIG_DIR or a `.codex` / `.claude` directory names its host); only a payload it cannot place keeps a
        # placeholder, and the Claude-only keys prompt_id and scratchpad_dir still say Claude.
        import activation
        import dispatch_guard
        base = Path(self.temp.name).resolve()
        env = dict(self.env, CODEX_HOME=str(base / "cx"), CLAUDE_CONFIG_DIR=str(base / "cl"))
        cx, cl = str(base / "cx" / "sessions" / "r.jsonl"), str(base / "cl" / "projects" / "s.jsonl")
        cases = [{"transcript_path": None}, {"transcript_path": None, "prompt_id": "p-1"},
                 {"transcript_path": None, "scratchpad_dir": "/tmp/x"}, {"turn_id": "t-1"},
                 {"transcript_path": cx}, {"transcript_path": cl}, {"transcript_path": cx, "prompt_id": "p"},
                 {"transcript_path": cl, "turn_id": "t-1"}, {"transcript_path": "/home/x/.codex/s.jsonl"},
                 {"transcript_path": "/home/x/.claude/s.jsonl", "turn_id": "t-1"},
                 {"transcript_path": "/home/x/.codex/.claude/s.jsonl"},
                 {"transcript_path": "/home/x/.codex/.claude/s.jsonl", "turn_id": "t-1"},
                 {"transcript_path": "/home/x/other/s.jsonl", "turn_id": "t-1"},
                 {"transcript_path": "/home/x/other/s.jsonl"}, {"transcript_path": "/home/x/other/s.jsonl", "prompt_id": "p"},
                 {"transcript_path": 5}, {"transcript_path": ""}, {"prompt_id": "p-1"}, {"scratchpad_dir": "/tmp/x"}, {}]
        for data in cases:
            expected = activation._hook_host(data, env) or (
                "claude" if "prompt_id" in data or "scratchpad_dir" in data else "<claude|codex>")
            for use in (env, dict(env, CODEX_HOME="", CLAUDE_CONFIG_DIR="")):
                expected_here = expected if use is env else (
                    activation._hook_host(data, use) or ("claude" if "prompt_id" in data or "scratchpad_dir" in data
                                                           else "<claude|codex>"))
                with self.subTest(payload=data, env_homes=use is env):
                    self.assertEqual(dispatch_guard._stop_host(data, use), expected_here)

    def test_a_null_transcript_stop_is_codex_like_activation_and_never_uses_the_inherited_project(self):
        project_a, project_b = self.two_projects()  # A has the default ON, B none
        for home in ({}, {"CODEX_HOME": str(self.root.parent / "cx-home")}):
            env = dict(self.env, CLAUDE_PROJECT_DIR=str(project_a), **home)
            with self.subTest(home=home):
                stop = self.stop_payload("codex", cwd=project_b, transcript_path=None)
                self.assertAllowed(stop, env=env)  # Codex: only its cwd is a project, never the inherited A
                own = self.stop_payload("codex", cwd=project_a, transcript_path=None)
                reason = json.loads(self.run_guard(own, env=env).stdout)["reason"]
                on = next(line for line in reason.splitlines() if " on " in line + " ")
                self.assertEqual(shlex.split(on)[-5:], ["on", "--source", "auto:project", "--platform", "codex"], reason)
                self.assertNotIn("<claude|codex>", reason)

    # ------------------------------------------------------------------ PX-04
    def bom_ledger(self):
        engine = self.enable()
        self.prepare(engine)  # a pending run: a healthy ledger would make the Stop hook block
        path = self.ledger()
        data = path.read_bytes()
        path.write_bytes(b"\xef\xbb\xbf" + data)
        return engine

    def test_px04_header_constants_mirror_the_controller(self):
        import dispatch_guard
        import performance
        self.assertEqual(dispatch_guard._FIELDS, performance.FIELDS)
        self.assertEqual(dispatch_guard._LEGACY_FIELDS, performance.LEGACY_FIELDS)

    def test_px04_bom_header_gets_the_recovery_text_for_a_spawn(self):
        self.bom_ledger()
        reason = self.denial(self.payload())
        self.assertIn("has a damaged row", reason)
        self.assertNotIn("prepare", reason)
        self.assertTrue(any(line.endswith(" doctor") for line in reason.splitlines()), reason)

    def test_px04_bom_header_never_blocks_a_stop(self):
        self.bom_ledger()
        self.assertAllowed(self.stop_payload())

    def test_px04_other_loose_headers_are_damage(self):
        for name, mutate in (("extra column", lambda rows: [row + ["x"] for row in rows[:1]] + rows[1:]),
                             ("reordered", lambda rows: [list(reversed(rows[0]))] + rows[1:]),
                             ("renamed column", lambda rows: [[("tiers" if c == "tier" else c) for c in rows[0]]]
                              + rows[1:])):
            with self.subTest(name):
                if self.ledger().exists():
                    self.ledger().unlink()
                self.enable()
                with self.ledger().open(newline="", encoding="utf-8") as stream:
                    rows = list(csv.reader(stream))
                buffer = io.StringIO()
                csv.writer(buffer).writerows(mutate(rows))
                self.ledger().write_text(buffer.getvalue(), encoding="utf-8")
                self.assertIn("has a damaged row", self.denial(self.payload()))
                self.assertAllowed(self.stop_payload())
                self.ledger().unlink()

    def test_px04_exact_and_legacy_headers_are_normal(self):
        engine = self.enable()
        run = self.prepare(engine)
        self.assertNotIn("damaged", self.denial(self.payload()))
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        tier = rows[0].index("tier")
        legacy = [row[:tier] + row[tier + 1:] for row in rows]
        buffer = io.StringIO()
        csv.writer(buffer).writerows(legacy)
        self.ledger().write_text(buffer.getvalue(), encoding="utf-8")
        self.assertNotIn("damaged", self.denial(self.payload()))
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))

    # ------------------------------------------------------------------ PX-05
    def test_px05_recovery_text_does_not_promise_that_off_always_works(self):
        self.enable()
        self.append_csv([("session", DamagedLedgerTests.BAD % ("x" * 32, "sess-other"), "")])
        reason = self.denial(self.payload())
        self.assertNotIn("always works", reason)
        self.assertIn("doctor --repair", reason)
        self.assertLess(reason.index("doctor --repair"), reason.rindex("`off`"))
        argv = [shlex.split(line) for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
        self.assertEqual([item[-1] for item in argv], ["doctor", "off"], reason)

    # ------------------------------------------------------------------ P1-06
    def test_p106_claude_tool_input_that_is_not_an_object_is_denied_and_codex_allowed(self):
        self.enable()
        for value in ("optimax-run: unscored (review)", ["x"], 5, None):
            with self.subTest(value=value):
                data = self.payload()
                data["tool_input"] = value
                self.denial(data)
        self.enable_codex()
        data = self.codex_payload()
        data["tool_input"] = "just text"
        self.assertAllowed(data)

    def test_p106_docstring_states_both_behaviours(self):
        import dispatch_guard
        text = " ".join(dispatch_guard.__doc__.split())
        self.assertIn("On Codex a `tool_input` that is not an object is unreadable and allowed", text)
        self.assertIn("On Claude it has no readable brief and is denied", text)

    # ------------------------------------------------------------------ P1-07
    def problem_of(self, reason):
        return [line for line in reason.splitlines() if line.startswith("The task name label is wrong")]

    def test_p107_bad_unscored_label_names_the_allowed_form(self):
        self.enable_codex()
        for name in ("ox_unscored_review_P1", "ox_unscored_research_" + "a" * 49, "ox_unscored_review_a-b",
                     "ox_unscored_review_"):
            with self.subTest(name=name):
                reason = self.denial(self.codex_payload(task_name=name))
                lines = self.problem_of(reason)
                self.assertEqual(len(lines), 1, reason)
                self.assertIn("lowercase", lines[0])
                self.assertIn("48", lines[0])

    def test_p107_bad_run_label_names_the_allowed_form(self):
        engine = self.enable_codex()
        run = self.prepare_codex(engine)
        prefix = "ox_" + run["run_id"][:12]
        for name in (prefix + "_bad label", prefix + "_" + "a" * 65, prefix + "_x!"):
            with self.subTest(name=name):
                reason = self.denial(self.codex_payload(task_name=name))
                lines = self.problem_of(reason)
                self.assertTrue(any("64" in line and "letters" in line for line in lines), reason)

    def test_an_empty_run_label_is_a_bad_label(self):
        # PX-C3R1-06: `ox_<12hex>_` has an empty label; the label is 1 to 64 characters, as native dispatch requires.
        engine = self.enable_codex()
        run = self.prepare_codex(engine)
        prefix = "ox_" + run["run_id"][:12]
        for name in (prefix + "_", "/root/" + prefix + "_"):
            with self.subTest(name=name):
                reason = self.denial(self.codex_payload(task_name=name))
                self.assertTrue(any("64" in line and "letters" in line for line in self.problem_of(reason)), reason)
        for name in (prefix + "_a", prefix + "_" + "a" * 64, prefix):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_p107_good_labels_are_unchanged(self):
        engine = self.enable_codex()
        run = self.prepare_codex(engine)
        self.assertAllowed(self.codex_payload(task_name="ox_" + run["run_id"][:12] + "_Good-Label_1"))
        self.assertAllowed(self.codex_payload(task_name="ox_unscored_review_p1"))
        self.assertAllowed(self.codex_payload(task_name="ox_unscored_research_" + "a" * 48))

    # ------------------------------------------------------------------ P5-18
    def test_p518_stop_assess_template_has_the_controller_shape(self):
        engine = self.enable()
        run = self.prepare(engine)
        reason = self.block_stop()
        lines = reason.splitlines()
        at = next(index for index, line in enumerate(lines) if line.endswith("assess - <<'EOF'"))
        template = lines[at + 1]
        self.assertEqual(template, '{"run_id":"%s","score":<integer 0-5>,"effective_model_id":"<from the receipt>",'
                                   '"effective_effort":"<from the receipt>","execution_id":"<from the receipt>",'
                                   '"verified":<true|false>}' % run["run_id"])
        self.assertNotIn('"verified":true', reason)
        self.assertNotIn('"score":"', reason)

    def block_stop(self):
        result = self.run_guard(self.stop_payload())
        self.assertTrue(result.stdout.strip(), "expected a Stop block")
        return json.loads(result.stdout)["reason"]

    # ------------------------------------------------------------------ P5-19
    def test_p519_guard_worst_case_stays_well_under_the_hook_timeout(self):
        import dispatch_guard
        self.assertLessEqual(dispatch_guard._STDIN_DEADLINE + dispatch_guard._SCAN_SECONDS, 3.5)

    def test_p519_partial_stdin_fails_open_well_before_the_hook_timeout(self):
        self.enable()
        text = json.dumps(self.payload())
        elapsed, result = self.run_streamed([(0, text[:len(text) // 2])], hold=True, limit=10)
        self.assertIsNotNone(elapsed)
        self.assertEqual(result, (0, "", ""))
        self.assertLess(elapsed, 3.0)

    # ------------------------------------------------------------------ PX-06
    def test_px06_printed_receipt_command_quotes_the_session_id(self):
        for session in ("sess.v2:abc-1", "S" * 128):
            with self.subTest(session=session):
                self.enable(session)
                run = self.prepare(session=session)
                lines = self.block_for(session)
                receipt = [line for line in lines if " claude --agent-id " in line]
                self.assertEqual(len(receipt), 1, lines)
                argv = shlex.split(receipt[0])
                self.assertEqual(argv[-2:], ["--session-id", session])
                self.ledger().unlink()

    def test_px06_codex_receipt_command_quotes_the_parent_thread(self):
        session = "thread.1:x"
        self.enable_codex(session)
        self.prepare_codex(session=session)
        lines = self.block_for(session, host="codex")
        receipt = [line for line in lines if " codex --parent-thread " in line]
        self.assertEqual(len(receipt), 1, lines)
        self.assertEqual(shlex.split(receipt[0])[argv_index(receipt[0], "--parent-thread") + 1], session)

    def test_px06_windows_command_double_quotes_the_session_id(self):
        import dispatch_guard
        self.assertEqual(dispatch_guard._quote("sess.v2:abc", "<session>", True), '"sess.v2:abc"')
        self.assertEqual(dispatch_guard._quote("it's s", "<session>", False), "'it'\"'\"'s s'")

    def block_for(self, session, host="claude"):
        result = self.run_guard(self.stop_payload(host, session=session))
        self.assertTrue(result.stdout.strip(), "expected a Stop block")
        return json.loads(result.stdout)["reason"].splitlines()


class BatchTwoGuardTests(GuardCase):
    """Batch 2 (R9b): dot-only session ids, session ids that start with '-', near-miss hint for a prepared run,
    a ledger cut inside its last quoted field, and the Stop text per host."""

    def stop_payload(self, host="claude", session=SESSION, **extra):
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "Stop",
                "stop_hook_active": False, "permission_mode": "auto"}
        data["transcript_path"] = "/home/x/.%s/projects/p/s.jsonl" % host
        data.update(extra)
        return data

    def stop_reason(self, host="claude", session=SESSION):
        result = self.run_guard(self.stop_payload(host, session=session))
        self.assertTrue(result.stdout.strip(), "expected a Stop block")
        return json.loads(result.stdout)["reason"]

    # ------------------------------------------------------------ dot-only session ids
    def test_dot_only_session_ids_are_not_sessions_for_the_guard(self):
        # receipt.py refuses "." and ".." (path parts); the guard mirrors it, so such an id is never judged.
        for session in (".", "..", "...."):
            with self.subTest(session=session):
                self.write_ledger("alice", [self.session_entry(session)])
                self.assertAllowed(self.payload(session=session))
                self.assertAllowed(self.codex_payload(session=session))
                self.assertAllowed(self.stop_payload(session=session))
        self.write_ledger("alice", [self.session_entry("a.b")])
        self.assertIn("No marker line", self.denial(self.payload(session="a.b", brief="see optimax-run: x")))

    # ------------------------------------------------------------ leading '-' session ids
    def test_leading_dash_session_is_printed_in_the_equals_form(self):
        session = "-sess-dash"
        self.enable(session)
        reason = self.denial(self.payload(session=session))
        self.assertIn(" --session=%s " % session, reason)
        self.assertNotIn(" --session %s" % session, reason)
        self.assertIn(" --session=%s off" % session, reason)

    def test_leading_dash_stop_text_uses_equals_forms_for_both_hosts(self):
        session = "-thread-dash"
        engine = self.enable(session)
        self.prepare(engine, session)
        reason = self.stop_reason("claude", session)
        self.assertIn(" claude --agent-id <agentId> --session-id=%s" % session, reason)
        self.assertIn(" --session=%s abandon " % session, reason)
        self.assertNotIn("--session-id %s" % session, reason)
        self.assertNotIn("--session %s" % session, reason)
        engine.set_enabled(session, False)
        engine.set_enabled(session, True, platform="codex")
        self.prepare_codex(engine, session)
        reason = self.stop_reason("codex", session)
        self.assertIn(" codex --parent-thread=%s --task-name " % session, reason)
        self.assertNotIn("--parent-thread %s" % session, reason)

    def test_leading_dash_followup_and_unset_texts_use_the_equals_form(self):
        import dispatch_guard
        base = dispatch_guard._base_command("/p", "-s", "/x", "alice", False)
        self.assertIn("--session=-s", base)
        self.assertNotIn("--session -s", base)
        self.assertIn("--session s1", dispatch_guard._base_command("/p", "s1", "/x", "alice", False))  # unchanged
        self.assertIn('--session="-s"', dispatch_guard._base_command("C:\\p", "-s", "C:\\x", "alice", True))

    def test_the_printed_equals_forms_parse_in_performance_and_receipt(self):
        session = "-sess-dash"
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.home)}
        status = subprocess.run([sys.executable, "-I", "-B", str(PERFORMANCE), "--root", str(self.root), "--user", "alice",
                                 "--session=" + session, "status"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((status.returncode, status.stderr), (0, ""))
        receipt = SCRIPTS / "receipt.py"
        projects = self.home / "projects"
        projects.mkdir()
        for args in (("claude", "--agent-id", "a1", "--session-id=" + session, "--projects-dir", str(projects)),
                     ("codex", "--parent-thread=" + session, "--sessions-dir", str(self.home))):
            with self.subTest(args=args[0]):
                result = subprocess.run([sys.executable, "-I", "-B", str(receipt), *args], capture_output=True,
                                        text=True, env=env, timeout=60)
                self.assertEqual(json.loads(result.stderr)["error"], "not_found", result.stderr)  # parsed, then searched

    # ------------------------------------------------------------ near miss for an already prepared run
    def test_near_miss_with_a_prepared_run_gives_a_short_hint_not_the_prepare_block(self):
        run = self.prepare(self.enable())
        reason = self.denial(self.payload(brief="Run X.\n```\noptimax-run: %s\n```\nGo." % run["run_id"]))
        self.assertIn("put this line alone, above any code fence", reason)
        self.assertIn("optimax-run: " + run["run_id"], reason.splitlines())
        self.assertNotIn(STDIN_PREPARE, reason)
        self.assertNotIn('"available_steps"', reason)
        self.assertLessEqual(len(reason.splitlines()), 8, reason)

    def test_near_miss_without_a_prepared_run_still_prints_the_prepare_block(self):
        self.enable()
        reason = self.denial(self.payload(brief="see optimax-run: x"))
        self.assertIn(STDIN_PREPARE, reason)
        self.assertIn("No marker line found", reason)
        self.assertNotIn("put this line alone", reason)

    def test_near_miss_ignores_assessed_and_other_session_runs(self):
        engine = self.enable()
        run = self.prepare(engine)
        self.assess(run, engine)
        other = self.enable("sess-other")
        self.prepare(other, "sess-other")
        reason = self.denial(self.payload(brief="see optimax-run: x"))
        self.assertIn(STDIN_PREPARE, reason)
        self.assertNotIn("put this line alone", reason)

    # ------------------------------------------------------------ a ledger cut inside its last quoted field
    def test_ledger_cut_inside_the_last_quoted_field_gets_the_recovery_text(self):
        # The cut leaves `...""alice""}` inside an open quote: the data looks like whole JSON, but the controller's
        # strict CSV reader refuses the file ("unexpected end of data"), so it needs `doctor` and `off`.
        self.prepare(self.enable())
        data = self.ledger().read_bytes()
        self.assertTrue(data.endswith(b'}"\r\n'))
        self.ledger().write_bytes(data[:-3])
        reason = self.denial(self.payload())
        self.assertIn("has a damaged row", reason)
        self.assertIn(" doctor", reason)
        self.assertIn(" off", reason)
        self.assertNotIn(STDIN_PREPARE, reason)

    def test_whole_ledgers_are_not_damaged_by_the_strict_reader(self):
        run = self.prepare(self.enable())
        self.assertNotIn("damaged", self.denial(self.payload()))
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))
        self.ledger().write_bytes(self.ledger().read_bytes()[:-2])  # no final newline: the quote is closed
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))

    # ------------------------------------------------------------ Stop text per host
    def test_codex_stop_text_says_to_wait_for_a_running_helper_then_assess(self):
        engine = self.enable_codex()
        self.prepare_codex(engine)
        reason = self.stop_reason("codex")
        self.assertEqual(reason.splitlines()[-1], "If a helper is still running, wait for it to finish, then get its "
                                                  "receipt and assess it.")
        self.assertNotIn("say so and stop again", reason)

    def test_claude_stop_text_keeps_the_running_helper_line(self):
        self.prepare(self.enable())
        self.assertEqual(self.stop_reason("claude").splitlines()[-1],
                         "If a helper is still running, say so and stop again.")

    def test_codex_stop_text_names_a_receipt_command_for_every_listed_run(self):
        engine = self.enable_codex()
        runs = [self.prepare_codex(engine) for _ in range(2)]
        lines = self.stop_reason("codex").splitlines()
        for run in runs:
            self.assertTrue(any(" codex --parent-thread %s --task-name /root/%s" % (SESSION, run["task_name_marker"])
                                in line for line in lines), (run["task_name_marker"], lines))

    def test_stop_text_receipt_commands_are_accepted_by_receipt_py(self):
        # Every receipt command the Stop text prints parses in receipt.py (placeholders aside): same flags and forms.
        engine = self.enable()
        self.prepare(engine)
        import receipt
        parser = receipt._parser()
        reason = self.stop_reason("claude")
        line = next(item for item in reason.splitlines() if " claude --agent-id " in item)
        args = shlex.split(line)[4:]
        self.assertEqual(parser.parse_args(["claude", "--agent-id", "a1"] + args[3:]).session_id, SESSION)

    def test_codex_stop_with_a_run_that_names_no_platform_still_blocks_with_a_receipt_command(self):
        gen = "g" * 32
        run_id = "ab" * 16
        self.write_ledger("alice", [self.session_entry(generation=gen),
                                    ("launch", dict(session=SESSION, session_generation=gen, role="executor", tier="low",
                                                    model_id="m", effort="high"), run_id)])
        reason = self.stop_reason("codex")
        self.assertIn(" codex --parent-thread %s --task-name /root/ox_%s" % (SESSION, run_id[:12]), reason)

    # ------------------------------------------------------------ follow-up to a pending helper (documented, not denied)
    def test_followup_to_a_pending_run_is_allowed_because_the_guard_cannot_tell_finished_from_running(self):
        # RT-rtB-4: a Codex followup_task payload carries no status and an unassessed run has none in the ledger, so a
        # finished helper looks exactly like a running one. Denying it would block legitimate steering of a live helper.
        engine = self.enable_codex()
        run = self.prepare_codex(engine)
        for tool in ("followup_task", "send_message"):
            with self.subTest(tool=tool):
                data = self.fixture("codex-followup-task-ox", session_id=SESSION)
                data["tool_name"] = tool
                data["tool_input"] = dict(data["tool_input"], target="/root/" + run["task_name_marker"] + "_x")
                self.assertAllowed(data)


class BatchThreeGuardTests(GuardCase):
    """Batch 3 (S1): reserved user ids, Windows stdin deadline, dash-safe --user, Codex env default remedy, label."""

    # ------------------------------------------------------------ P1-R1-01
    def test_user_ids_whose_part_before_the_first_dot_is_a_device_name_are_refused(self):
        import dispatch_guard
        for bad in ("aux.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "com0", "lpt0", "COM0.x", "Prn.a.b", "AUX"):
            with self.subTest(user=bad):
                self.assertEqual(dispatch_guard._ledger_paths(str(self.root), [bad]), [])
        for good in ("alice", "auxiliary", "console.x", "alice.con", "com10", "a.com1", "auto", "bob.smith"):
            with self.subTest(user=good):
                self.assertEqual([path for path, _ in dispatch_guard._ledger_paths(str(self.root), [good])],
                                 [str(self.root / "model-perf" / (good + "-model-perf.csv"))])
        self.assertEqual([path for path, _ in dispatch_guard._ledger_paths(str(self.root), ["aux.smith", "alice"])],
                         [str(self.root / "model-perf" / "alice-model-perf.csv")])

    # ------------------------------------------------------------ helpers
    def stop_payload(self, host="claude", session=SESSION, **extra):
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "Stop",
                "stop_hook_active": False, "permission_mode": "auto"}
        data["transcript_path"] = "/home/x/.%s/projects/p/s.jsonl" % host
        data.update(extra)
        return data

    def stop_reason(self, host="claude", session=SESSION, env=None):
        result = self.run_guard(self.stop_payload(host, session=session), env=env)
        self.assertTrue(result.stdout.strip(), "expected a Stop block")
        return json.loads(result.stdout)["reason"]

    def env_default_env(self):
        """The hook's environment for an ON standing default that comes from OPTIMAX_DEFAULT alone."""
        (self.root / ".git").mkdir(exist_ok=True)
        return dict(self.env, OPTIMAX_DEFAULT="on", OPTIMAX_USER="alice")

    # ------------------------------------------------------------ P1-R1-02 / P1-R1-07
    def test_module_docstring_names_the_real_scan_and_stdin_times(self):
        import dispatch_guard
        text = dispatch_guard.__doc__
        self.assertIn("at most %d files and %s seconds" % (dispatch_guard._SCAN_FILES, dispatch_guard._SCAN_SECONDS), text)
        self.assertIn("%s seconds" % dispatch_guard._STDIN_DEADLINE, text)
        self.assertNotIn("2.5 seconds", text)

    def test_marker_problem_docstring_does_not_promise_none(self):
        import dispatch_guard
        self.assertNotIn("None", dispatch_guard._marker_problem.__doc__)

    # ------------------------------------------------------------ CL-008
    def test_a_symlinked_ledger_is_skipped_even_without_o_nofollow(self):
        # Windows has no O_NOFOLLOW: the open alone would follow the link, so the guard checks the path itself.
        import dispatch_guard
        from unittest import mock
        target = self.root / "real.csv"
        target.write_text("x", encoding="utf-8")
        link = self.root / "linked-model-perf.csv"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with mock.patch.object(dispatch_guard.os, "O_NOFOLLOW", 0, create=True):
            with self.assertRaises(dispatch_guard._Skipped):
                dispatch_guard._read_ledger(str(link))
        self.assertEqual(dispatch_guard._read_ledger(str(target)), "x")

    # ------------------------------------------------------------ CL-011
    def test_windows_quoting_refuses_what_a_double_quote_still_expands(self):
        import dispatch_guard
        for bad in ('C:\\a"b', "C:\\100%\\p", "C:\\a$b", "C:\\a`b", "\\\\server\\share", "C:\\dir\\",
                    "C:\\a\x01b", "C:\\" + "x" * 300):
            with self.subTest(path=bad):
                self.assertEqual(dispatch_guard._quote(bad, "<p>", True), "<p>")
        self.assertEqual(dispatch_guard._quote("C:\\Users\\a b\\proj", "<p>", True), '"C:\\Users\\a b\\proj"')
        self.assertEqual(dispatch_guard._quote("/tmp/a$b", "<p>", False), "'/tmp/a$b'")  # POSIX: shlex as before

    # ------------------------------------------------------------ CL-031
    def test_damaged_ledger_text_for_a_nested_helper_reports_back_instead_of_offering_off(self):
        self.enable()
        self.append_csv([("session", DamagedLedgerTests.BAD % ("x" * 32, SESSION), "")])
        nested = self.payload(agent_id="helper-1", agent_type="general-purpose")
        reason = self.denial(nested)
        self.assertIn("damaged row", reason)
        self.assertNotIn(" off", reason)
        self.assertNotIn("--repair", reason)
        self.assertIn("report", reason)
        root = self.denial(self.payload())
        self.assertIn(" off", root)  # the root keeps its recovery commands
        self.assertIn("doctor --repair", root)

    # ------------------------------------------------------------ CL-015
    def test_stop_text_offers_the_unverified_assess_when_no_receipt_is_found(self):
        for host, prepare in (("claude", lambda: self.prepare(self.enable())),
                              ("codex", lambda: self.prepare_codex(self.enable_codex()))):
            with self.subTest(host=host):
                self.ledger().unlink() if self.ledger().exists() else None
                prepare()
                lines = self.stop_reason(host).splitlines()
                at = next(i for i, line in enumerate(lines) if "no receipt can be found" in line)
                self.assertIn("verified false", lines[at])
                self.assertIn("tell the user", lines[at])
                assess = next(i for i, line in enumerate(lines) if " assess - <<" in line)
                abandon = next(i for i, line in enumerate(lines) if line.startswith("For a helper that never ran"))
                self.assertTrue(assess < at < abandon, lines)

    # ------------------------------------------------------------ CL-044
    def test_stop_text_with_several_runs_does_not_hard_code_the_first_run_id_in_the_assess_template(self):
        for host, make in (("claude", lambda e: self.prepare(e)), ("codex", lambda e: self.prepare_codex(e))):
            with self.subTest(host=host):
                if self.ledger().exists():
                    self.ledger().unlink()
                engine = self.enable() if host == "claude" else self.enable_codex()
                runs = [make(engine) for _ in range(3)]
                reason = self.stop_reason(host)
                template = next(line for line in reason.splitlines() if line.startswith('{"run_id":'))
                for run in runs:
                    self.assertNotIn(run["run_id"], template)  # no run id is taken for the others
                    self.assertIn("run " + run["run_id"], reason)  # every run stays listed above the template
                self.assertIn("<run_id", template)
        self.ledger().unlink()
        run = self.prepare(self.enable())  # a single run keeps its own id in the template
        self.assertIn('{"run_id":"%s","score":' % run["run_id"], self.stop_reason("claude"))

    # ------------------------------------------------------------ P1-R1-06
    def test_a_user_id_that_starts_with_a_dash_is_printed_in_the_equals_form(self):
        import dispatch_guard
        base = dispatch_guard._base_command("/p", "s1", "/x", "-x", False)
        self.assertIn("--user=-x ", base)
        self.assertNotIn("--user -x", base)
        self.assertIn("--user alice ", dispatch_guard._base_command("/p", "s1", "/x", "alice", False))  # unchanged
        self.assertIn('--user="-x" ', dispatch_guard._base_command("C:\\p", "s1", "C:\\x", "-x", True))

    def test_a_stray_dash_ledger_file_gives_commands_that_argparse_accepts(self):
        # A file named `-x-model-perf.csv` holds the session: the printed commands name user `-x`.
        run_id = "ab" * 16
        self.write_ledger("-x", [self.session_entry(), ("launch", dict(session=SESSION, session_generation="g" * 32,
                                                                       role="executor", tier="low", model_id="m",
                                                                       effort="high", platform="claude"), run_id)])
        reason = self.stop_reason("claude")
        line = next(item for item in reason.splitlines() if " --user" in item)
        argv = shlex.split(line)
        self.assertIn("--user=-x", argv)
        argv = argv[:argv.index("--session") + 2]
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.home)}
        result = subprocess.run([sys.executable, "-I", "-B", str(PERFORMANCE), *argv[4:], "status"],
                                capture_output=True, text=True, env=env, timeout=60)
        self.assertNotIn("expected one argument", result.stderr)
        self.assertNotEqual(result.returncode, 2, result.stderr)

    # ------------------------------------------------------------ PX-R1-01
    def test_codex_env_default_spawn_remedy_has_no_source_and_runs_without_the_variable(self):
        env = self.env_default_env()
        reason = self.denial(self.codex_payload(), env=env)
        self.assertEqual(self.on_and_run(reason), 0)

    def test_codex_env_default_stop_remedy_has_no_source_and_runs_without_the_variable(self):
        env = self.env_default_env()
        reason = self.stop_reason("codex", env=env)
        self.assertEqual(self.on_and_run(reason), 0)

    def on_and_run(self, reason):
        """Check the printed `on` line (no --source) and run it in an environment without OPTIMAX_DEFAULT."""
        line = next(item for item in reason.splitlines() if item.startswith("python3 -I -B ") and " on " in item)
        argv = shlex.split(line)
        self.assertNotIn("--source", argv, line)
        self.assertEqual(argv[-2:], ["--platform", "codex"])
        env = {key: value for key, value in self.env.items() if key not in ("OPTIMAX_DEFAULT", "OPTIMAX_USER")}
        result = subprocess.run([sys.executable] + argv[1:], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.returncode

    def test_claude_env_default_remedy_keeps_the_source(self):
        env = self.env_default_env()
        self.assertIn("on --source auto:env --platform claude", self.denial(self.payload(), env=env))
        self.assertIn("on --source auto:env --platform claude", self.stop_reason("claude", env=env))

    # ------------------------------------------------------------ PX-R1-04
    def test_stop_receipt_command_prints_the_task_name_label_as_optional(self):
        run = self.prepare_codex(self.enable_codex())
        line = next(item for item in self.stop_reason("codex").splitlines() if " codex --parent-thread" in item)
        # PX-C3R1-03: no bracket and no `<label>` in the command (both break in bash); the 12 hex name the run, and
        # receipt.py matches the task with or without a label.
        self.assertIn("--task-name /root/ox_%s" % run["run_id"][:12], line)
        self.assertNotIn("[", line)
        self.assertNotIn("<label>", line)
        self.assertTrue(re.sub(r" --since \S+$", "", line).endswith("--task-name /root/ox_%s" % run["run_id"][:12]), line)
        words = shlex.split(line)  # the printed command runs in bash: every word is a plain word
        self.assertEqual(words[words.index("--task-name") + 1], "/root/ox_%s" % run["run_id"][:12])

    # ------------------------------------------------------------ P1-R1-05
    def read_stdin_as_windows(self, writes, deadline):
        """Run _read_stdin with os.name == "nt" on a pipe that stays open; returns ("done", value) or ("blocked", None)."""
        import dispatch_guard
        from unittest import mock
        read_fd, write_fd = os.pipe()
        closed = []

        def close_writer():
            if not closed:
                closed.append(os.close(write_fd))

        self.addCleanup(close_writer)
        reader = os.fdopen(read_fd, "rb")
        self.addCleanup(reader.close)

        class Stdin(object):
            buffer = reader

            def fileno(self):
                return reader.fileno()

        for chunk in writes:
            os.write(write_fd, chunk)
        outcome = []

        def call():
            try:
                outcome.append(("done", dispatch_guard._read_stdin(deadline=deadline)))
            except Exception as error:  # noqa: BLE001 - the test inspects the type
                outcome.append(("raised", error))

        with mock.patch.object(dispatch_guard.sys, "stdin", Stdin()), mock.patch.object(dispatch_guard.os, "name", "nt"):
            worker = __import__("threading").Thread(target=call, daemon=True)
            worker.start()
            worker.join(6)
            blocked = worker.is_alive()
        if blocked:
            close_writer()  # EOF releases the stuck reader so the test can finish
            worker.join(5)
            return ("blocked", None)
        return outcome[0]

    def test_windows_stdin_returns_a_complete_payload_without_waiting_for_eof(self):
        data = json.dumps({"tool_name": "Agent"}).encode()
        start = time.monotonic()
        kind, value = self.read_stdin_as_windows([data], 2.0)
        self.assertEqual((kind, value), ("done", {"tool_name": "Agent"}))
        self.assertLess(time.monotonic() - start, 1.5)

    def test_windows_stdin_that_stays_open_fails_open_at_the_deadline(self):
        for name, writes in (("nothing", []), ("partial json", [b'{"tool_name": "Ag'])):
            with self.subTest(case=name):
                start = time.monotonic()
                kind, value = self.read_stdin_as_windows(writes, 0.5)
                self.assertEqual(kind, "raised", "the Windows reader blocked on an open stdin")
                self.assertIsInstance(value, ValueError)
                self.assertLess(time.monotonic() - start, 3)

    # ------------------------------------------------------------ P3-R1-06 (guard side; the hook package mirrors it)
    def test_codex_unusable_cwd_uses_the_inherited_project_dir_as_the_only_base(self):
        # Mirror of the hook rule: a Codex payload whose cwd is unusable (absent, not text, empty, NUL, missing) is
        # judged against CLAUDE_PROJECT_DIR alone, even when the payload also has a string transcript_path.
        self.enable_codex()
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.root))
        for cwd in ("<absent>", 5, "", "a\x00b", str(self.root.parent / "no-such-dir")):
            with self.subTest(cwd=cwd):
                spawn = self.codex_payload(transcript_path="/home/x/.codex/sessions/r.jsonl")
                stop = self.stop_payload("codex")
                for data in (spawn, stop):
                    if cwd == "<absent>":
                        del data["cwd"]
                    else:
                        data["cwd"] = cwd
                self.denial(spawn, env=env)
                self.prepare_codex(Engine(self.root, "alice"))
                self.assertIn("Optimax Stop hook", json.loads(self.run_guard(stop, env=env).stdout)["reason"])
                self.assertAllowed(spawn)  # no inherited dir and no usable cwd: no base at all


STACK_TOOLS = {"graphify": "graphify-mcp", "agentmemory": "agentmemory", "leanctx": "lean-ctx"}
REVIEW = "optimax-run: unscored (review)"


class StackCase(GuardCase):
    """S7 helpers: a context-stack manifest in a temp OPTIMAX_STACK_HOME and a Graphify graph file in a temp copy."""

    def setUp(self):
        super().setUp()
        self.base = Path(self.temp.name).resolve()
        self.stack_home = self.base / "stack-home"
        self.copy = self.base / "frozen-copy"
        self.graph_path = self.copy / "graphify-out" / "graph.json"

    def manifest(self, tools=("graphify", "agentmemory", "leanctx"), text=None):
        """Write a manifest the way activation.py reads one; `text` writes raw bytes instead."""
        self.stack_home.mkdir(exist_ok=True)
        entries = {name: dict(command=STACK_TOOLS[name], transport="stdio", args=[], env={}, capabilities=[],
                              identity=dict(name=name, package=name)) for name in tools}
        data = dict(schema="optimax-context-stack/v1", scope="user-global", tools=entries,
                    hosts={host: {} for host in ("claude", "codex", "opencode", "pi")},
                    coordination=dict(one_global_instance_per_tool=True))
        (self.stack_home / "manifest.json").write_text(text if text is not None else json.dumps(data), encoding="utf-8")
        self.env["OPTIMAX_STACK_HOME"] = str(self.stack_home)

    def graph(self):
        self.graph_path.parent.mkdir(parents=True, exist_ok=True)
        self.graph_path.write_text("{}", encoding="utf-8")
        return str(self.graph_path)

    def line(self, graphify=None, leanctx="exact", agentmemory="off"):
        parts = []
        for key, value in (("graphify", graphify), ("leanctx", leanctx), ("agentmemory", agentmemory)):
            if value is not None:
                parts.append("%s=%s" % (key, value))
        return "optimax-stack: " + "; ".join(parts)

    def review(self, *lines, **kwargs):
        return self.claude_payload("Review the module.\n" + REVIEW + "\n" + "\n".join(lines), **kwargs)


class ReviewStackDispatchTests(StackCase):
    """S7 (a): a report-only Claude review brief carries one valid optimax-stack line when a manifest lists the tools."""

    def setUp(self):
        super().setUp()
        self.enable()

    def test_missing_line_is_denied_and_the_text_prints_the_line(self):
        self.manifest()
        reason = self.denial(self.review())
        self.assertIn("optimax-stack: leanctx=exact; agentmemory=off", reason)
        self.assertNotIn("graphify update", reason)  # 0.7.7: no graph to build
        self.assertNotIn("prepare", reason)

    def test_a_bad_graph_path_of_200_characters_is_printed_in_full(self):
        # MAC-C2-F1: a long TMPDIR (macOS) made the deny cut the bad path to 80 characters ("frozen-c...").
        self.manifest()
        head = str(self.base / "frozen-copy-")
        tail = "/graphify-out/graph.json"
        bad = head + "x" * (200 - len(head) - len(tail)) + tail
        self.assertEqual(len(bad), 200)
        reason = self.denial(self.review(self.line(bad)))
        self.assertIn("graphify=%s does not exist" % bad, reason)

    def test_a_bad_graph_path_over_300_characters_is_printed_in_full_too(self):
        # The printed path is bounded by the 2 MiB text limit, not by a 300-character placeholder.
        self.manifest()
        bad = str(self.base / ("d" * 200) / ("e" * 200) / "graphify-out" / "graph.json")
        self.assertGreater(len(bad), 300)
        reason = self.denial(self.review(self.line(bad)))
        self.assertIn("graphify=%s does not exist" % bad, reason)

    def test_valid_line_is_allowed_when_the_manifest_lists_all_three(self):
        self.manifest()
        self.assertAllowed(self.review(self.line(self.graph())))

    def test_the_line_is_accepted_in_any_order_with_wrapping_backticks_and_spaces(self):
        self.manifest()
        graph = self.graph()
        for line in ("optimax-stack: agentmemory=off; leanctx=exact; graphify=%s" % graph,
                     "`%s`" % self.line(graph), "  " + self.line(graph) + "   ",
                     "optimax-stack:graphify=%s;leanctx=exact;agentmemory=off" % graph):
            with self.subTest(line=line):
                self.assertAllowed(self.review(line))

    def test_a_manifest_that_lists_only_graphify_needs_nothing(self):
        # 0.7.7: Graphify is not an agent tool, so a manifest that lists only Graphify lists no review tool.
        self.manifest(("graphify",))
        graph = self.graph()
        self.assertAllowed(self.review("optimax-stack: graphify=%s; agentmemory=off" % graph))
        self.assertAllowed(self.review("optimax-stack: leanctx=exact; agentmemory=off"))
        self.assertAllowed(self.review())

    def test_a_manifest_that_lists_only_leanctx_needs_exact_and_not_a_graph(self):
        self.manifest(("leanctx",))
        self.assertAllowed(self.review("optimax-stack: leanctx=exact; agentmemory=off"))
        self.denial(self.review("optimax-stack: leanctx=unavailable; agentmemory=off"))
        self.denial(self.review("optimax-stack: agentmemory=off"))
        self.denial(self.review())

    def test_a_missing_manifest_allows_no_line_and_the_unavailable_forms(self):
        self.assertFalse((self.stack_home / "manifest.json").exists())
        self.assertAllowed(self.review())
        self.assertAllowed(self.review("optimax-stack: graphify=unavailable; leanctx=unavailable; agentmemory=off"))
        self.assertAllowed(self.review("optimax-stack: agentmemory=off"))
        self.env["OPTIMAX_STACK_HOME"] = str(self.stack_home)  # a state directory with no manifest in it
        self.assertAllowed(self.review())

    def test_an_unusable_manifest_counts_as_missing(self):
        for text in ("{not json", "[]", json.dumps({"schema": "other"}), "", json.dumps({"schema": "optimax-context-stack/v1",
                                                                                          "scope": "user-global",
                                                                                          "tools": {"graphify": {}}})):
            with self.subTest(text=text[:30]):
                self.manifest(text=text)
                self.assertAllowed(self.review())

    def test_agentmemory_must_be_off_whenever_the_line_is_present(self):
        for manifest in (None, ("graphify", "agentmemory", "leanctx")):
            if manifest:
                self.manifest(manifest)
            graph = self.graph()
            for value in ("on", "ON", "", "yes", "off extra"):
                with self.subTest(manifest=bool(manifest), value=value):
                    reason = self.denial(self.review(self.line(graph, agentmemory=value)))
                    self.assertIn("agentmemory=off", reason)
            with self.subTest(manifest=bool(manifest), value="absent"):
                self.denial(self.review(self.line(graph, agentmemory=None)))

    def test_the_graph_path_must_be_an_existing_regular_file_named_graph_json(self):
        self.manifest()
        good = self.graph()
        link = self.copy / "graphify-out" / "link" / "graph.json"
        link.parent.mkdir()
        os.symlink(good, link)
        other = self.copy / "graphify-out" / "other.json"
        other.write_text("{}", encoding="utf-8")
        folder = self.copy / "folder" / "graph.json"
        folder.mkdir(parents=True)
        for graph in (str(self.copy / "nowhere" / "graph.json"), str(link), str(other), str(folder),
                      "graphify-out/graph.json", "", good + ";x"):
            with self.subTest(graph=graph):
                self.denial(self.review(self.line(graph)))
        self.assertAllowed(self.review(self.line("unavailable")))  # 0.7.7: a graph is never required

    def test_a_given_graph_path_is_checked_even_when_the_manifest_is_missing(self):
        self.denial(self.review(self.line(str(self.copy / "nowhere" / "graph.json"))))
        self.assertAllowed(self.review(self.line(self.graph())))

    def test_the_reason_names_the_bad_graph_path_and_why(self):
        self.manifest()
        reason = self.denial(self.review(self.line(str(self.copy / "nowhere" / "graph.json"))))
        self.assertIn(str(self.copy / "nowhere" / "graph.json"), reason)
        self.assertIn("graph.json", reason)

    def test_leanctx_must_say_exact_when_listed(self):
        self.manifest()
        graph = self.graph()
        for value in ("map", "unavailable", "", "EXACT"):
            with self.subTest(value=value):
                self.denial(self.review(self.line(graph, leanctx=value)))
        self.denial(self.review(self.line(graph, leanctx=None)))

    def test_unknown_keys_and_repeated_keys_are_a_bad_line(self):
        self.manifest()
        graph = self.graph()
        self.denial(self.review(self.line(graph) + "; rtk=on"))
        self.denial(self.review(self.line(graph) + "; leanctx=exact"))
        self.denial(self.review("optimax-stack: graphify; leanctx=exact; agentmemory=off"))

    def test_two_different_stack_lines_deny_and_a_repeated_identical_one_counts_once(self):
        self.manifest()
        graph = self.graph()
        reason = self.denial(self.review(self.line(graph), self.line(graph, agentmemory="on")))
        # P1-C2R1-04: the text says what the rule is, not "exactly one" (an identical repeat is accepted)
        self.assertIn("more than one distinct optimax-stack line", reason)
        self.assertIn("an identical repeat counts once", reason)
        self.assertNotIn("keep exactly one", reason)
        self.assertAllowed(self.review(self.line(graph), self.line(graph)))

    def test_a_line_inside_a_code_fence_or_the_description_does_not_count(self):
        self.manifest()
        graph = self.graph()
        self.denial(self.review("```", self.line(graph), "```"))
        data = self.review()
        data["tool_input"]["description"] = self.line(graph)
        self.denial(data)

    def test_a_line_must_stand_alone(self):
        self.manifest()
        graph = self.graph()
        for text in ("- " + self.line(graph), "> " + self.line(graph), "note: " + self.line(graph),
                     "    " + self.line(graph)):
            with self.subTest(text=text):
                self.denial(self.review(text))

    # ------------------------------------------------------------ PX-C3R1-02: a dispatch brief over 2 MiB
    BIG = "background text. " * (2 * 1024 * 1024 // 17 + 600)  # a little over 2 MiB, no marker in it

    def oversize(self, head="", tail=""):
        brief = head + self.BIG + tail
        self.assertGreater(len(brief), 2 * 1024 * 1024)
        return self.claude_payload(brief)

    def test_an_oversize_brief_with_a_valid_marker_near_the_top_is_judged_as_usual(self):
        run = self.prepare(self.engine())
        self.assertAllowed(self.oversize("optimax-run: %s\n" % run["run_id"]))
        reason = self.denial(self.oversize("optimax-run: nosuchrun\n"))
        self.assertIn("nosuchrun", reason)
        self.assertNotIn("over 2 MiB", reason)

    def test_an_oversize_brief_without_a_marker_in_its_first_2_mib_is_denied_in_an_on_session(self):
        for name, data in (("no marker", self.oversize()),
                           ("marker only after the first 2 MiB", self.oversize(tail="\noptimax-run: unscored (review)\n"))):
            with self.subTest(case=name):
                reason = self.denial(data)
                self.assertIn("brief is over 2 MiB", reason)
                self.assertIn("put the optimax-run line near the top", reason)
        run = self.prepare(self.engine())
        late = self.denial(self.oversize(tail="\noptimax-run: %s\n" % run["run_id"]))
        self.assertIn("put the optimax-run line near the top", late)
        # a brief that is only just under the limit is judged as before: the ordinary no-marker text
        small = self.denial(self.claude_payload("x" * (1024 * 1024)))
        self.assertNotIn("over 2 MiB", small)

    def test_an_oversize_brief_outside_an_on_session_still_allows(self):
        self.assertAllowed(self.oversize(), env=dict(self.env, OPTIMAX_GUARD="0"))
        other = self.oversize()
        other["session_id"] = "sess-never-seen"
        self.assertAllowed(other)

    def test_an_oversize_review_brief_still_needs_its_stack_line_in_the_first_2_mib(self):
        self.manifest()
        self.denial(self.oversize("Review it.\n" + REVIEW + "\n"))
        self.assertAllowed(self.oversize("Review it.\n" + REVIEW + "\n" + self.line(self.graph()) + "\n"))
        late = self.denial(self.oversize("Review it.\n" + REVIEW + "\n", tail="\n" + self.line(self.graph()) + "\n"))
        self.assertIn("optimax-stack", late)

    def test_an_oversize_read_only_escape_marker_near_the_top_is_allowed(self):
        data = self.oversize("optimax-run: unscored (research)\n")
        data["tool_input"]["subagent_type"] = "Explore"
        self.assertAllowed(data)
        data = self.oversize("optimax-run: unscored (research)\n")
        reason = self.denial(data)  # general-purpose can edit files: the usual refusal, not the oversize one
        self.assertNotIn("over 2 MiB", reason)

    def test_a_graph_path_with_a_semicolon_is_named_as_the_problem(self):
        # PX-C3R1-08: `;` separates the fields of the stack line, so a graph path that holds one cannot be written. The deny
        # text says so instead of only calling the line malformed.
        self.manifest()
        self.copy = self.base / "frozen;copy"
        self.graph_path = self.copy / "graphify-out" / "graph.json"
        graph = self.graph()
        self.assertIn(";", graph)
        reason = self.denial(self.review(self.line(graph)))
        self.assertIn("graph path contains `;`", reason)
        self.assertIn("path without `;`", reason)
        plain = self.denial(self.review("optimax-stack: graphify=/x/graph.json; bogus"))  # no stray `;` hint
        self.assertNotIn("graph path contains", plain)
        self.assertNotIn("contains `;`", self.denial(self.review("optimax-stack: nonsense")))

    def test_the_spelling_variants_of_the_review_marker_are_checked_too(self):
        self.manifest()
        for marker in ("optimax-run: unscored(review)", "optimax-run: unscored  (review)", "`optimax-run: unscored (review)`"):
            with self.subTest(marker=marker):
                self.denial(self.claude_payload("Review it.\n" + marker))
                self.assertAllowed(self.claude_payload("Review it.\n" + marker + "\n" + self.line(self.graph())))

    def test_executor_dispatch_and_other_escapes_are_unaffected(self):
        self.manifest()
        run = self.prepare(self.enable())
        self.assertAllowed(self.claude_payload("optimax-run: " + run["run_id"]))
        for category in ("research", "native"):
            self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)" % category, "Explore"))

    def test_codex_review_dispatch_is_unchanged_because_the_brief_is_encrypted(self):
        self.manifest()
        self.enable_codex()
        for name in ("ox_unscored_review", "ox_unscored_review_pass2", "/root/ox_unscored_review_x"):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_the_check_applies_whatever_the_session_state(self):
        # Orchestrator decision: the review marker is the scope, not the ledger. Only OPTIMAX_GUARD=0 turns it off.
        self.manifest()
        self.engine().set_enabled(SESSION, False)
        self.denial(self.review())  # explicitly off
        self.denial(self.review(session="sess-never-seen"))  # never activated, no standing default
        shutil.rmtree(self.root / "model-perf")
        self.denial(self.review())  # no ledger at all
        self.assertAllowed(self.review(self.line(self.graph())))
        self.assertAllowed(self.review(), env=dict(self.env, OPTIMAX_GUARD="0"))

    def test_the_auto_activation_switch_does_not_turn_the_review_check_off(self):
        # PX-C2R1-01 (Orchestrator decision): the review checks honour only OPTIMAX_GUARD=0.
        self.manifest()
        off = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        self.denial(self.review(), env=off)
        self.assertAllowed(self.review(self.line(self.graph())), env=off)
        self.assertAllowed(self.review(), env=dict(off, OPTIMAX_GUARD="0"))
        # the scored dispatch rules keep both switches
        self.assertAllowed(self.payload(), env=off)

    def test_an_off_session_still_follows_the_manifest_rules(self):
        self.engine().set_enabled(SESSION, False)
        self.assertAllowed(self.review())  # no manifest: the line may be left out
        self.assertAllowed(self.review("optimax-stack: graphify=unavailable; leanctx=unavailable; agentmemory=off"))
        self.denial(self.review(self.line(None, None, agentmemory="on")))

    def test_a_nested_review_dispatch_is_checked_too(self):
        self.manifest()
        data = self.review(agent_id="agent-9")
        reason = self.denial(data)
        self.assertIn("optimax-stack:", reason)
        self.assertNotIn(" off\n", reason + "\n")  # a helper is never offered `off`

    def test_the_guard_writes_nothing_and_never_touches_the_frozen_copy(self):
        self.manifest()
        graph = self.graph()
        before = self.tree()
        self.denial(self.review())
        self.assertAllowed(self.review(self.line(graph)))
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.graph_path.read_text(encoding="utf-8"), "{}")

    def test_the_deny_text_stays_short(self):
        self.manifest()
        reason = self.denial(self.review(self.line(str(self.copy / "nowhere" / "graph.json"), agentmemory="on")))
        self.assertLessEqual(len(reason.splitlines()), 10, reason)


class GraphifyLeftReviewsTests(StackCase):
    """0.7.7: Graphify is no longer an agent tool, so a review never has to build or name a graph, even when a
    0.7.6 manifest still lists Graphify."""

    def setUp(self):
        super().setUp()
        self.enable()

    def test_a_manifest_that_still_lists_graphify_needs_no_graph(self):
        self.manifest()  # graphify, agentmemory, leanctx: what 0.7.6 wrote
        self.assertAllowed(self.review(self.line()))
        self.assertAllowed(self.review(self.line(graphify="unavailable")))

    def test_the_denial_prints_the_line_without_graphify_and_no_graph_command(self):
        self.manifest()
        reason = self.denial(self.review())
        self.assertIn("optimax-stack: leanctx=exact; agentmemory=off", reason)
        self.assertNotIn("graphify update", reason)
        self.assertNotIn("graph.json", reason)

    def test_without_a_manifest_the_denial_line_names_no_graphify_field(self):
        reason = self.denial(self.review(self.line(leanctx="unavailable", agentmemory="on")))
        self.assertIn("optimax-stack: leanctx=unavailable; agentmemory=off", reason)
        self.assertNotIn("graphify", reason)


class ReviewPromptTests(StackCase):
    """S7 (a), session path: a UserPromptSubmit that carries the review marker needs the same stack line."""

    PROMPT_FIRST = "Optimax review guard: expected policy stop, not a crash. Do this, then resend the prompt:"

    def setUp(self):
        super().setUp()
        self.enable()

    def prompt_payload(self, prompt, host="claude", session=SESSION, **extra):
        data = {"session_id": session, "cwd": str(self.root), "hook_event_name": "UserPromptSubmit",
                "permission_mode": "default", "prompt": prompt}
        if host == "claude":
            data.update(transcript_path="/home/x/.claude/projects/p/s.jsonl", prompt_id="p-1")
        else:
            data.update(transcript_path="/home/x/.codex/sessions/r.jsonl", turn_id="t-1", model="m")
        data.update(extra)
        return data

    def blocked(self, payload, **kwargs):
        result = self.run_guard(payload, **kwargs)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.strip(), "expected a block, but the guard allowed the prompt")
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"decision", "reason"})
        self.assertEqual(output["decision"], "block")
        self.assertEqual(output["reason"].splitlines()[0], self.PROMPT_FIRST)
        self.assertLessEqual(len(output["reason"].splitlines()), 10, output["reason"])
        return output["reason"]

    def test_a_review_prompt_without_the_stack_line_is_blocked_with_the_fix_text(self):
        self.manifest()
        reason = self.blocked(self.prompt_payload("You are a reviewer.\n" + REVIEW + "\nReview src/."))
        self.assertIn("optimax-stack: leanctx=exact; agentmemory=off", reason)  # 0.7.7: no Graphify
        self.assertNotIn("graphify update", reason)

    def test_a_review_prompt_with_a_valid_line_goes_through(self):
        self.manifest()
        self.assertAllowed(self.prompt_payload("x\n%s\n%s\n" % (REVIEW, self.line(self.graph()))))

    def test_the_codex_task_name_line_marks_a_review_prompt(self):
        self.manifest()
        for text in ("ox_unscored_review", "ox_unscored_review_pass2", "task name: ox_unscored_review_pass2",
                     "Task_name = `ox_unscored_review`", "/root/ox_unscored_review_x", "`ox_unscored_review`",
                     "- ox_unscored_review", "* ox_unscored_review_pass2", "- `ox_unscored_review`",
                     "  - task name: ox_unscored_review"):  # PX-C2R1-04: a list-item line is a name line too
            with self.subTest(text=text):
                self.blocked(self.prompt_payload("Hello.\n" + text + "\nGo.", host="codex"))
        self.assertAllowed(self.prompt_payload("Hello.\nox_unscored_review\n" + self.line(self.graph()), host="codex"))

    def test_an_indented_code_line_is_not_a_codex_review_name(self):
        # PX-C3R1-05: the name line follows the marker's line rules, so an indented code block never counts as the name.
        self.manifest()
        for text in ("    ox_unscored_review", "\tox_unscored_review", "    - ox_unscored_review",
                     "    task name: ox_unscored_review_pass2", "\t* `ox_unscored_review`"):
            with self.subTest(text=text):
                self.assertAllowed(self.prompt_payload("Hello.\n" + text + "\nGo.", host="codex"))
        for text in ("   ox_unscored_review", "   - ox_unscored_review", "   task name: ox_unscored_review"):
            with self.subTest(text=text):  # up to three spaces is still a line of its own
                self.blocked(self.prompt_payload("Hello.\n" + text + "\nGo.", host="codex"))

    def test_a_prompt_that_only_mentions_the_name_or_marker_is_not_a_review_prompt(self):
        self.manifest()
        for text in ("Name the task ox_unscored_review and go.", "the line optimax-run: unscored (review) is the marker",
                     "- optimax-run: unscored (review)", "ox_unscored_reviewer", "ox_unscored_research",
                     "Run this review as ox_unscored_review_px", "- Run it as ox_unscored_review", "-ox_unscored_review",
                     "1. ox_unscored_review", "```\nox_unscored_review\n```", "- ox_unscored_reviewer",
                     "```\n%s\n```" % REVIEW, "    " + REVIEW, "ox_unscored_review_" + "a" * 49):
            with self.subTest(text=text):
                self.assertAllowed(self.prompt_payload(text))

    def test_prompts_with_other_markers_or_none_are_unaffected(self):
        self.manifest()
        run = self.prepare(self.engine())
        for text in ("fix the bug", "optimax-run: " + run["run_id"], "optimax-run: unscored (research)", ""):
            with self.subTest(text=text):
                self.assertAllowed(self.prompt_payload(text))

    def test_no_manifest_means_no_line_is_needed_but_agentmemory_must_be_off(self):
        self.assertAllowed(self.prompt_payload(REVIEW))
        self.assertAllowed(self.prompt_payload(REVIEW + "\n" + self.line(None, None)))
        self.blocked(self.prompt_payload(REVIEW + "\n" + self.line(None, None, agentmemory="on")))

    def test_the_check_applies_whatever_the_session_state(self):
        self.manifest()
        text = "x\n" + REVIEW
        self.engine().set_enabled(SESSION, False)
        self.blocked(self.prompt_payload(text))  # explicitly off
        self.blocked(self.prompt_payload(text, session="sess-never-seen"))  # never activated, no standing default
        shutil.rmtree(self.root / "model-perf")
        self.blocked(self.prompt_payload(text, session="sess-never-seen"))  # no ledger at all
        self.assertAllowed(self.prompt_payload(text, session="sess-never-seen"), env=dict(self.env, OPTIMAX_GUARD="0"))
        self.assertAllowed(self.prompt_payload(text + "\n" + self.line(self.graph())))

    def test_the_auto_activation_switch_does_not_turn_the_prompt_check_off(self):
        # PX-C2R1-01 (Orchestrator decision): the review checks honour only OPTIMAX_GUARD=0.
        self.manifest()
        text = "x\n" + REVIEW
        off = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        self.blocked(self.prompt_payload(text), env=off)
        self.assertAllowed(self.prompt_payload(text), env=dict(off, OPTIMAX_GUARD="0"))

    def test_unreadable_or_odd_payloads_allow(self):
        self.manifest()
        text = "x\n" + REVIEW
        for data in (self.prompt_payload(5), self.prompt_payload(None),
                     self.prompt_payload(["x"]), self.prompt_payload(text, hook_event_name="Other")):
            with self.subTest(data=str(data)[:60]):
                self.assertAllowed(data)
        # The review marker is the scope, so a missing session id or project directory does not excuse the prompt.
        for data in (self.prompt_payload(text, session=None), self.prompt_payload(text, session=".."),
                     self.prompt_payload(text, cwd=str(self.root / "no-such"))):
            with self.subTest(data=str(data)[:60]):
                self.blocked(data)
        self.assertAllowed(None, raw="[1, 2]")
        self.assertAllowed(None, raw="{not json")

    def test_the_hook_writes_nothing(self):
        self.manifest()
        before = self.tree()
        self.blocked(self.prompt_payload("x\n" + REVIEW))
        self.assertEqual(self.tree(), before)


class ReviewToolTests(StackCase):
    """S7 (b): inside a review session or review subagent (the marker is in its first prompt), agentmemory tool calls and
    LeanCTX compressed views are denied. The transcript named in the payload is read, bounded; any doubt allows."""

    AGENTMEMORY = ("mcp__agentmemory__memory_save", "mcp__agentmemory__memory_recall", "mcp__agentmemory__anything",
                   "mcp__plugin_agentmemory_agentmemory__memory_save")

    def setUp(self):
        super().setUp()
        self.enable()
        self.claude_dir = self.base / ".claude" / "projects" / "p"
        self.codex_dir = self.base / ".codex" / "sessions"
        self.claude_dir.mkdir(parents=True)
        self.codex_dir.mkdir(parents=True)

    # -------------------------------------------------------------------- transcripts
    def user_line(self, text, shape="claude", meta=False):
        if shape == "claude":
            content = text if isinstance(text, str) else [{"type": "text", "text": item} for item in text]
            data = {"type": "user", "message": {"role": "user", "content": content}}
            if meta:
                data["isMeta"] = True
            return json.dumps(data)
        return json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user",
                           "content": [{"type": "input_text", "text": text}]}})

    def write(self, path, lines):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def claude_main(self, first, *later, before=()):
        path = self.claude_dir / (SESSION + ".jsonl")
        return self.write(path, list(before) + [self.user_line(first)] + [self.user_line(text) for text in later])

    def claude_child(self, agent, first):
        return self.write(self.claude_dir / SESSION / "subagents" / ("agent-%s.jsonl" % agent), [self.user_line(first)])

    def codex_rollout(self, *texts, name="rollout.jsonl"):
        lines = [json.dumps({"type": "session_meta", "payload": {"id": SESSION}})]
        lines += [self.user_line(text, "codex") for text in texts]
        return self.write(self.codex_dir / name, lines)

    def tool_payload(self, tool, path, host="claude", agent_id=None, tool_input=None, **extra):
        data = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "PreToolUse", "tool_name": tool,
                "tool_input": {"query": "x"} if tool_input is None else tool_input, "transcript_path": str(path)}
        data.update(prompt_id="p-1") if host == "claude" else data.update(turn_id="t-1", model="m")
        if agent_id:
            data.update(agent_id=agent_id, agent_type="reviewer")
        data.update(extra)
        return data

    # -------------------------------------------------------------------- agentmemory
    def test_agentmemory_is_denied_in_a_review_session(self):
        path = self.claude_main("You review.\n" + REVIEW + "\n" + self.line(None, None))
        for tool in self.AGENTMEMORY:
            with self.subTest(tool=tool):
                reason = self.denial(self.tool_payload(tool, path))
                self.assertIn("agentmemory", reason)
                self.assertIn("review", reason)
                self.assertLessEqual(len(reason.splitlines()), 6, reason)

    def test_codex_call_under_a_custom_codex_home_reads_its_own_transcript(self):
        # PX-C2R1-03: with CODEX_HOME set the transcript path names no ".codex" directory; an `agent_id` must not send
        # the guard to a Claude subagent file, so the Codex rollout itself is read and the review is found.
        home = self.base / "cx-home"
        lines = [json.dumps({"type": "session_meta", "payload": {"id": SESSION}}),
                 self.user_line("You review.\n" + REVIEW + "\n" + self.line(None, None), "codex")]
        path = self.write(home / "sessions" / "2026" / "12" / "04" / "rollout.jsonl", lines)
        payload = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                   "tool_name": "mcp__agentmemory__memory_save", "tool_input": {"query": "x"},
                   "transcript_path": str(path), "agent_id": "child-1"}
        env = dict(self.env, CODEX_HOME=str(home))
        reason = self.denial(payload, env=env)
        self.assertIn("agentmemory", reason)
        self.assertAllowed(payload)  # no CODEX_HOME: the guard cannot tell the host, and any doubt allows

    def test_a_long_first_prompt_is_read_up_to_the_text_limit(self):
        # PX-C2R1-02: a review brief of 300 KB (more than the 256 KiB head) is still a review; 2 MiB is the bound.
        big = "background text. " * 18000 + "\n" + REVIEW + "\n" + self.line(None, None)
        self.assertGreater(len(big), 256 * 1024)
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", self.claude_main(big)))
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", self.codex_rollout(big), host="codex"))
        beyond = "x" * (2 * 1024 * 1024 + 4096) + "\n" + REVIEW
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", self.claude_main(beyond)))

    def test_a_claude_first_prompt_over_one_mib_is_still_read_up_to_the_text_limit(self):
        # P1-C3R1-01 / PX-C3R1-01: the 1 MiB first-line cap belongs to a Codex child's session_meta only. A Claude main or
        # subagent first prompt of 1 to 2 MiB with the review marker is a review; past 2 MiB any doubt allows.
        mib = 1024 * 1024
        big = "background text. " * (3 * mib // 2 // 17) + "\n" + REVIEW + "\n" + self.line(None, None)
        self.assertGreater(len(big), mib)
        self.assertLess(len(big), 2 * mib)
        main = self.claude_main(big)
        self.assertGreater(len(main.read_text(encoding="utf-8").split("\n", 1)[0]), mib)
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", main))
        parent = self.claude_dir / "other.jsonl"
        self.write(parent, [self.user_line("root work")])
        self.write(self.claude_dir / "other" / "subagents" / "agent-a1.jsonl", [self.user_line(big)])
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="a1"))
        beyond = "x" * (2 * mib + 4096) + "\n" + REVIEW
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", self.claude_main(beyond)))
        self.write(self.claude_dir / "other" / "subagents" / "agent-a2.jsonl", [self.user_line(beyond)])
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="a2"))

    def test_agentmemory_is_allowed_outside_a_review(self):
        for first in ("fix the bug", "optimax-run: unscored (research)", "```\n%s\n```" % REVIEW, "mention %s inline" % REVIEW):
            with self.subTest(first=first):
                self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", self.claude_main(first)))

    def test_only_the_first_prompt_counts(self):
        path = self.claude_main("fix the bug", REVIEW)
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", path))
        queue = json.dumps({"type": "queue-operation", "operation": "enqueue", "content": "x"})
        meta = self.user_line("context text\n" + REVIEW, meta=True)
        path = self.claude_main(REVIEW, before=(queue, meta))
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", path))
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", self.claude_main("fix", before=(meta,))))

    def test_the_first_prompt_may_be_a_list_of_text_blocks(self):
        path = self.claude_main(["Review.", REVIEW])
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", path))

    def test_a_subagent_is_judged_by_its_own_first_prompt(self):
        parent = self.claude_main("root work")
        self.claude_child("a1", "Review it.\n" + REVIEW)
        self.claude_child("a2", "Build it.\noptimax-run: abc")
        data = self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="a1")
        self.denial(data)
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="a2"))
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="a3"))  # no child file
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", parent, agent_id="../x"))
        review_root = self.claude_main(REVIEW)
        self.claude_child("a4", "plain work")
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", review_root, agent_id="a4"))

    def test_an_unreadable_transcript_allows(self):
        good = self.claude_main(REVIEW)
        link = self.claude_dir / "link.jsonl"
        os.symlink(good, link)
        folder = self.claude_dir / "folder.jsonl"
        folder.mkdir()
        empty = self.write(self.claude_dir / "empty.jsonl", [])
        garbage = self.claude_dir / "garbage.jsonl"
        garbage.write_bytes(b"\xff\xfe not json \x00\n{\n")
        huge = self.claude_dir / "huge.jsonl"
        huge.write_text(self.user_line(REVIEW + "\n" + "x" * (2200 * 1024)) + "\n", encoding="utf-8")  # past the 2 MiB limit
        for path in (link, folder, empty, garbage, huge, self.claude_dir / "missing.jsonl", "relative.jsonl", "a\x00b", 5, None):
            with self.subTest(path=str(path)[:40]):
                data = self.tool_payload("mcp__agentmemory__memory_save", path)
                if path is None or isinstance(path, int):
                    data["transcript_path"] = path
                self.assertAllowed(data)
        data = self.tool_payload("mcp__agentmemory__memory_save", good)
        del data["transcript_path"]
        self.assertAllowed(data)

    def test_the_transcript_read_is_bounded(self):
        path = self.claude_dir / "big.jsonl"
        with path.open("w", encoding="utf-8") as stream:
            stream.write(self.user_line("fix the bug") + "\n")
            for _ in range(200):
                stream.write(self.user_line("x" * 100000) + "\n")
            stream.write(self.user_line(REVIEW) + "\n")
        started = time.monotonic()
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", path))
        self.assertLess(time.monotonic() - started, 3)

    # -------------------------------------------------------------------- LeanCTX
    def test_leanctx_compressed_views_are_denied_in_a_review(self):
        path = self.claude_main(REVIEW)
        for tool in ("mcp__leanctx__ctx_read", "mcp__lean-ctx__ctx_read", "mcp__plugin_lean-ctx_lean-ctx__ctx_read",
                     "mcp__leanctx__ctx_smart_read"):
            for mode in ("map", "signatures", "MAP", " signatures "):
                with self.subTest(tool=tool, mode=mode):
                    reason = self.denial(self.tool_payload(tool, path, tool_input={"path": "a.py", "mode": mode}))
                    self.assertIn("full", reason)
                    self.assertIn("exact", reason)

    def test_leanctx_exact_reads_and_other_modes_or_tools_are_allowed(self):
        path = self.claude_main(REVIEW)
        for tool_input in ({"path": "a.py", "mode": "full"}, {"path": "a.py", "mode": "lines:1-40"}, {"path": "a.py"},
                           {"path": "a.py", "mode": 5}, {"path": "a.py", "mode": None}, "text", None):
            with self.subTest(tool_input=tool_input):
                self.assertAllowed(self.tool_payload("mcp__leanctx__ctx_read", path, tool_input=tool_input))
        for tool in ("mcp__graphify__query", "mcp__github__get_file", "Bash", "Read", "mcp__other__ctx_read"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.tool_payload(tool, path, tool_input={"mode": "map"}))

    def test_leanctx_compressed_views_are_allowed_outside_a_review(self):
        path = self.claude_main("fix the bug")
        self.assertAllowed(self.tool_payload("mcp__leanctx__ctx_read", path, tool_input={"mode": "map"}))

    def test_the_auto_activation_switch_does_not_turn_the_tool_denials_off(self):
        # PX-C2R1-01 (Orchestrator decision): the review checks honour only OPTIMAX_GUARD=0.
        path = self.claude_main(REVIEW)
        off = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", path), env=off)
        self.denial(self.tool_payload("mcp__leanctx__ctx_read", path, tool_input={"mode": "map"}), env=off)
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", path), env=dict(off, OPTIMAX_GUARD="0"))

    # -------------------------------------------------------------------- Bash parity (0.7.7)
    # The same review rules reach a Bash command: the agentmemory CLI or its loopback HTTP API, and a lean-ctx
    # command with a map or signatures view. Ordinary commands, and lean-ctx full or line-range reads, are allowed.

    BASH_AGENTMEMORY = (
        "agentmemory search 'auth flow'", "/home/u/.optimax/stack/bin/agentmemory recall x", "agentmemory",
        "cd src && agentmemory status", "AGENTMEMORY_URL=http://x agentmemory search q", "sudo agentmemory serve",
        "env FOO=1 agentmemory health", "npx agentmemory status", "npx -y @agentmemory/agentmemory@0.9.34 search q",
        "pnpm dlx agentmemory search q", "bunx agentmemory search q", "echo hi; agentmemory search q",
        "git status && agentmemory search q | head", "bash -c 'agentmemory search q'", "sh -lc \"cd x && agentmemory q\"",
        "(agentmemory search q)", "echo $(agentmemory search q)", "timeout 5 agentmemory search q",
        "curl -s http://127.0.0.1:3111/agentmemory/smart-search -d '{\"query\": \"x\"}'",
        "curl localhost:3111/agentmemory/health", "wget -qO- http://localhost:3111/agentmemory/livez",
        "curl -s 'http://[::1]:3111/agentmemory/health'", "http GET 127.0.0.1:3111/agentmemory/health",
        "python3 -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:3111/agentmemory/health')\"",
        "cd /x && python3 /p/skills/context-stack/scripts/stack.py recall \"how does auth work\"",
        "python3 -I -B /p/skills/context-stack/scripts/stack.py recall q --limit 3")
    BASH_LEANCTX = (
        "lean-ctx read a.py -m map", "lean-ctx read a.py --mode map", "lean-ctx read a.py -m signatures",
        "lean-ctx read a.py --mode signatures", "lean-ctx read a.py --mode=signatures", "lean-ctx read a.py -m=map",
        "lean-ctx read a.py -m MAP", "lean-ctx -m map read a.py", "lean-ctx read -m map a.py b.py",
        "/home/u/.optimax/stack/bin/lean-ctx read a.py -m map", "cd src && lean-ctx read a.py --mode signatures | head -50",
        "lean-ctx read a.py -mmap", "lean-ctx read a.py -m  map", "LEANCTX_X=1 lean-ctx read a.py -m map",
        "for f in a b; do lean-ctx read $f -m map; done", "npx lean-ctx read a.py -m map",
        "bash -c \"lean-ctx read a.py -m signatures\"", "lean-ctx read 'a b.py' -m map")
    BASH_ALLOWED = (
        "ls -la", "git status", "python3 -m unittest discover -s tests", "cat README.md", "grep -rn agentmemory src/",
        "grep -n 'localhost:3111/agentmemory' docs/api.md", "echo agentmemory", "echo 'lean-ctx read a.py -m map'",
        "git log --grep 'lean-ctx -m map'", "man lean-ctx", "which lean-ctx agentmemory", "curl -s http://localhost:3000/health",
        "curl https://example.com/agentmemory/x", "curl http://localhost:3111/other", "ls ~/.optimax/stack/bin/agentmemory",
        "lean-ctx read a.py -m full", "lean-ctx read a.py --mode full", "lean-ctx read a.py -m lines:10-40",
        "lean-ctx read a.py --mode lines:1-5", "lean-ctx read a.py", "lean-ctx grep 'pattern' src", "lean-ctx --version",
        "lean-ctx -c git status", "lean-ctx read a.py -m aggressive", "python3 stack.py status", "python3 /p/stack.py wire --surface cli",
        "pip install agentmemory-docs", "cat /x/agentmemory.md", "x=1", "", "   ", "lean-ctx read 'map' -m full",
        "lean-ctx read a.py --mapping", "lean-ctxx read a.py -m map", "xlean-ctx read a.py -m map")

    def bash(self, command, path, **kwargs):
        return self.tool_payload("Bash", path, tool_input={"command": command}, **kwargs)

    def test_bash_agentmemory_is_denied_in_a_review(self):
        path = self.claude_main(REVIEW)
        for command in self.BASH_AGENTMEMORY:
            with self.subTest(command=command):
                reason = self.denial(self.bash(command, path))
                self.assertEqual(reason.splitlines()[0], "Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:")
                self.assertIn("agentmemory is off in a review", reason)
                self.assertLessEqual(len(reason.splitlines()), 6, reason)

    def test_bash_lean_ctx_compressed_views_are_denied_in_a_review(self):
        path = self.claude_main(REVIEW)
        for command in self.BASH_LEANCTX:
            with self.subTest(command=command):
                reason = self.denial(self.bash(command, path))
                self.assertIn("compressed LeanCTX view", reason)
                self.assertIn("full", reason)
                self.assertIn("exact", reason)

    def test_ordinary_bash_and_exact_lean_ctx_reads_are_allowed_in_a_review(self):
        path = self.claude_main(REVIEW)
        for command in self.BASH_ALLOWED:
            with self.subTest(command=command):
                self.assertAllowed(self.bash(command, path))

    def test_every_bash_command_is_allowed_outside_a_review(self):
        path = self.claude_main("fix the bug")
        for command in self.BASH_AGENTMEMORY + self.BASH_LEANCTX:
            with self.subTest(command=command):
                self.assertAllowed(self.bash(command, path))

    def test_bash_review_rules_follow_the_transcript_rules(self):
        # A subagent is judged by its own first prompt; any doubt about the transcript allows.
        parent = self.claude_main("root work")
        self.claude_child("a1", "Review it.\n" + REVIEW)
        self.claude_child("a2", "Build it.\noptimax-run: abc")
        command = "agentmemory search q"
        self.denial(self.bash(command, parent, agent_id="a1"))
        self.assertAllowed(self.bash(command, parent, agent_id="a2"))
        self.assertAllowed(self.bash(command, parent, agent_id="a3"))
        self.assertAllowed(self.bash(command, self.claude_dir / "missing.jsonl"))
        data = self.bash(command, parent)
        del data["transcript_path"]
        self.assertAllowed(data)
        self.assertAllowed(self.bash(command, self.claude_main(REVIEW)), env=dict(self.env, OPTIMAX_GUARD="0"))

    def test_bash_review_rules_hold_on_codex_and_with_odd_inputs(self):
        path = self.codex_rollout("Review.\n" + REVIEW)
        self.enable_codex()
        self.denial(self.bash("lean-ctx read a.py -m map", path, host="codex"))
        self.denial(self.bash("agentmemory search q", path, host="codex"))
        self.assertAllowed(self.bash("lean-ctx read a.py -m full", path, host="codex"))
        review = self.claude_main(REVIEW)
        for tool_input in (None, "agentmemory x", ["agentmemory"], {"command": None}, {"command": 5}, {"command": ["agentmemory"]},
                           {"cmd": "agentmemory x"}, {}):
            with self.subTest(tool_input=tool_input):
                data = self.tool_payload("Bash", review, tool_input=tool_input)
                self.assertAllowed(data)
        for command in ("agentmemory 'unterminated", "lean-ctx read a -m map \"", "agentmemory" + " x" * 20000):
            with self.subTest(command=command[:30]):
                result = self.run_guard(self.bash(command, review))  # never a crash: a deny or an allow
                self.assertEqual((result.returncode, result.stderr), (0, ""))

    def test_a_malformed_command_that_still_names_the_tool_is_denied(self):
        path = self.claude_main(REVIEW)
        self.denial(self.bash("agentmemory 'unterminated", path))
        self.denial(self.bash("lean-ctx read a.py -m map 'unterminated", path))

    def test_the_bash_fast_path_reads_no_file(self):
        import builtins
        import importlib
        import unittest.mock as mock
        guard = importlib.import_module("dispatch_guard")
        path = self.claude_main(REVIEW)

        def refuse(*args, **kwargs):
            raise AssertionError("the fast path touched a file: %r" % (args[:1],))

        for command in ("ls -la", "git status && make test", "python3 -m unittest", "echo hello > out.txt", "", "grep -rn foo src/",
                        "curl http://localhost:3000/", "cat README.md | head"):
            payload = self.bash(command, path)
            with self.subTest(command=command), \
                    mock.patch.object(guard, "_review_transcript", side_effect=refuse), \
                    mock.patch.object(guard, "_read_head", side_effect=refuse), \
                    mock.patch.object(guard, "_activation", side_effect=refuse), \
                    mock.patch.object(guard, "_request", side_effect=refuse), \
                    mock.patch.object(builtins, "open", side_effect=refuse), \
                    mock.patch.object(os, "open", side_effect=refuse), \
                    mock.patch.object(os, "stat", side_effect=refuse), \
                    mock.patch.object(os, "lstat", side_effect=refuse), \
                    mock.patch.object(os, "listdir", side_effect=refuse), \
                    mock.patch.object(os, "scandir", side_effect=refuse):
                with self.assertRaises(guard._Allow):
                    guard._decide(payload, {})

    def test_the_slow_path_does_read_the_transcript_for_a_named_tool(self):
        import importlib
        import unittest.mock as mock
        guard = importlib.import_module("dispatch_guard")
        path = self.claude_main(REVIEW)
        with mock.patch.object(guard, "_review_transcript", return_value=True) as reader:
            for command in ("agentmemory x", "lean-ctx read a -m map", "curl localhost:3111/agentmemory/health",
                            "python3 stack.py recall q"):
                reader.reset_mock()
                self.assertIn("Optimax dispatch guard", guard._decide(self.bash(command, path), {}))
                reader.assert_called_once()

    # -------------------------------------------------------------------- scope and hosts
    def test_the_rule_applies_whatever_the_session_state(self):
        path = self.claude_main(REVIEW)
        data = self.tool_payload("mcp__agentmemory__memory_save", path)
        self.denial(data)
        self.assertAllowed(data, env=dict(self.env, OPTIMAX_GUARD="0"))
        self.denial(dict(data, session_id="sess-never-seen"))
        self.engine().set_enabled(SESSION, False)
        self.denial(data)
        shutil.rmtree(self.root / "model-perf")
        self.denial(data)

    def test_codex_tool_calls_follow_the_same_rule_with_the_rollout_shape(self):
        path = self.codex_rollout("<environment_context>cwd /x</environment_context>", "Review.\n" + REVIEW)
        self.enable_codex()
        for tool in ("mcp__agentmemory__memory_save", "mcp__agentmemory__memory_recall"):
            with self.subTest(tool=tool):
                self.denial(self.tool_payload(tool, path, host="codex"))
        self.denial(self.tool_payload("mcp__leanctx__ctx_read", path, host="codex", tool_input={"mode": "map"}))
        self.assertAllowed(self.tool_payload("mcp__leanctx__ctx_read", path, host="codex", tool_input={"mode": "full"}))
        plain = self.codex_rollout("fix the bug", REVIEW, name="plain.jsonl")
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", plain, host="codex"))

    def test_a_codex_review_prompt_can_name_its_task_on_a_line(self):
        path = self.codex_rollout("Review.\ntask name: ox_unscored_review_pass1")
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", path, host="codex"))

    def test_a_codex_subagent_uses_its_own_transcript_path(self):
        child = self.codex_rollout("Review.\n" + REVIEW, name="child.jsonl")
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", child, host="codex", agent_id="thread-2"))
        plain = self.codex_rollout("work", name="plain.jsonl")
        self.assertAllowed(self.tool_payload("mcp__agentmemory__memory_save", plain, host="codex", agent_id="thread-2"))

    def test_the_hook_writes_nothing(self):
        path = self.claude_main(REVIEW)
        before = self.tree()
        before.update({str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.base.rglob("*") if p.is_file()})
        self.denial(self.tool_payload("mcp__agentmemory__memory_save", path))
        after = self.tree()
        after.update({str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.base.rglob("*") if p.is_file()})
        self.assertEqual(after, before)


class CodexLiveLogTests(StackCase):
    """S11: the Codex 0.173.0 log shapes seen live. A root rollout starts with an AGENTS.md user message that is not the
    prompt; a spawned child's own log starts with its session_meta (the task is in `agent_path`) and then copies the
    parent's history, prompt included, flagged `inherited_user_message`."""

    MEMORY = "mcp__agentmemory__memory_sessions"

    def setUp(self):
        super().setUp()
        self.enable()
        self.enable_codex()
        self.codex_dir = self.base / ".codex" / "sessions"
        self.codex_dir.mkdir(parents=True)

    # -------------------------------------------------------------------- shapes copied from the live logs
    def meta_line(self, **payload):
        data = {"session_id": "parent-1", "id": "parent-1", "originator": "codex_exec", "thread_source": "user"}
        data.update(payload)
        return json.dumps({"timestamp": "ts", "type": "session_meta", "payload": data})

    def child_meta_line(self, path="/root/ox_unscored_review_pass1", source_path=None, base="You are a helper. " * 40,
                        **extra):
        spawn = {"parent_thread_id": "parent-1", "depth": 1, "agent_path": source_path or path,
                 "agent_nickname": "Dewey", "agent_role": None}
        data = {"session_id": "child-1", "id": "child-1", "forked_from_id": "parent-1", "parent_thread_id": "parent-1",
                "originator": "codex_exec", "source": {"subagent": {"thread_spawn": spawn}},
                "thread_source": "subagent", "agent_nickname": "Dewey", "base_instructions": base,
                "history_mode": "paginated", "subagent_history_start_ordinal": 16, "multi_agent_version": "v2"}
        if path is not None:
            data["agent_path"] = path
        data.update(extra)
        return json.dumps({"timestamp": "ts", "type": "session_meta", "payload": data})

    def agents_md_line(self, text="# AGENTS.md instructions for /x\n<INSTRUCTIONS>\nbe nice\n</INSTRUCTIONS>", inherited=False):
        message = {"type": "message", "id": "msg_a", "role": "user", "content": [{"type": "input_text", "text": text}],
                   "internal_chat_message_metadata_passthrough": {
                       "turn_id": "t1", "create_time": 1.0,
                       "content_item_kinds": ["agents_md.instructions", "environments.environment_context"],
                       "content_item_metadata": [{"provenance": {"type": "agents_md"}},
                                                 {"provenance": {"type": "harness"}}]}}
        return self.response_line(message, 3, inherited)

    def prompt_line(self, text, inherited=False, kinds=("user.text",), ordinal=11):
        message = {"type": "message", "id": "msg_p", "role": "user", "content": [{"type": "input_text", "text": text}]}
        if kinds is not None:
            message["internal_chat_message_metadata_passthrough"] = {
                "turn_id": "t1", "create_time": 1.0, "content_item_kinds": list(kinds),
                "content_item_metadata": [{"provenance": {"type": "user"}}]}
        return self.response_line(message, ordinal, inherited)

    def response_line(self, message, ordinal, inherited):
        metadata = {"history_sequence": 7, "sampled_through_sequence": 0, "client_authored": False, "user_input_order": 0}
        if inherited:
            metadata["inherited_user_message"] = True
        return json.dumps({"timestamp": "ts", "ordinal": ordinal, "type": "response_item", "payload": message,
                           "metadata": metadata})

    def completed_line(self, text):
        return json.dumps({"type": "event_msg", "payload": {"type": "item_completed", "thread_id": "x", "turn_id": "t1",
                           "item": {"type": "UserMessage", "id": "i1",
                                    "content": [{"type": "text", "text": text, "text_elements": []}]}}})

    def task_line(self, text="Do the work."):
        return json.dumps({"ordinal": 24, "type": "response_item", "payload": {
            "type": "agent_message", "id": "amsg_1", "author": "/root", "recipient": "/root/ox_x",
            "content": [{"type": "input_text", "text": text}, {"type": "encrypted_content", "encrypted_content": "gAAA"}]},
            "metadata": {"history_sequence": 14, "client_authored": False, "user_input_order": 0}})

    def write(self, name, lines):
        path = self.codex_dir / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def root_log(self, prompt, agents_text=None, name="root.jsonl"):
        lines = [self.meta_line(), self.agents_md_line(*([agents_text] if agents_text else [])),
                 json.dumps({"type": "event_msg", "payload": {"type": "thread_settings_applied"}}),
                 self.prompt_line(prompt), self.completed_line(prompt)]
        return self.write(name, lines)

    def child_log(self, parent_prompt, path="/root/ox_unscored_review_pass1", name="child.jsonl", **extra):
        lines = [self.child_meta_line(path, **extra), self.meta_line(),
                 self.agents_md_line(inherited=True), self.prompt_line(parent_prompt, inherited=True),
                 self.completed_line(parent_prompt), self.task_line()]
        return self.write(name, lines)

    def call(self, path, tool=None, agent=False, **extra):
        data = {"session_id": "parent-1", "turn_id": "t-1", "cwd": str(self.root), "hook_event_name": "PreToolUse",
                "model": "m", "permission_mode": "default", "tool_name": tool or self.MEMORY,
                "tool_input": {"query": "x"}, "tool_use_id": "call-1", "transcript_path": str(path)}
        if agent:
            data.update(agent_id="child-1", agent_type="default")
        data.update(extra)
        return data

    # -------------------------------------------------------------------- item 2: the root's own prompt
    def test_the_agents_md_message_is_not_the_prompt_and_the_user_text_is(self):
        path = self.root_log("Review the diff.\n" + REVIEW)
        reason = self.denial(self.call(path))
        self.assertIn("agentmemory", reason)
        self.denial(self.call(path, "mcp__leanctx__ctx_read", tool_input={"mode": "map"}))

    def test_a_marker_only_in_the_agents_md_block_is_not_a_review(self):
        path = self.root_log("fix the bug", agents_text="# AGENTS.md instructions\n<INSTRUCTIONS>\n%s\n</INSTRUCTIONS>" % REVIEW)
        self.assertAllowed(self.call(path))

    def test_the_agents_md_block_with_no_prompt_after_it_allows(self):
        path = self.write("only-agents.jsonl", [self.meta_line(), self.agents_md_line(REVIEW)])
        self.assertAllowed(self.call(path))

    def test_kinds_without_user_text_are_skipped_even_when_the_text_looks_like_a_prompt(self):
        lines = [self.meta_line(), self.prompt_line(REVIEW, kinds=("harness.note",)), self.prompt_line("fix it")]
        self.assertAllowed(self.call(self.write("kinds.jsonl", lines)))

    def test_an_older_log_without_kinds_still_skips_the_context_blocks(self):
        lines = [self.meta_line(), self.prompt_line("<environment_context>cwd</environment_context>", kinds=None),
                 self.prompt_line("Review.\n" + REVIEW, kinds=None)]
        self.denial(self.call(self.write("old.jsonl", lines)))

    def test_an_item_completed_user_message_is_a_prompt_source(self):
        lines = [self.meta_line(), self.agents_md_line(), self.completed_line("Review.\n" + REVIEW)]
        self.denial(self.call(self.write("completed.jsonl", lines)))
        lines = [self.meta_line(), self.agents_md_line(), self.completed_line("fix it")]
        self.assertAllowed(self.call(self.write("completed2.jsonl", lines)))

    def test_an_older_user_message_event_is_still_accepted(self):
        lines = [self.meta_line(), json.dumps({"type": "event_msg", "payload": {"type": "user_message",
                                                                                  "message": "Review.\n" + REVIEW}})]
        self.denial(self.call(self.write("event.jsonl", lines)))

    def test_inherited_lines_are_never_the_prompt_of_a_log_without_a_subagent_meta(self):
        lines = [self.meta_line(), self.prompt_line(REVIEW, inherited=True), self.prompt_line("fix it")]
        self.assertAllowed(self.call(self.write("inh.jsonl", lines)))

    # -------------------------------------------------------------------- item 1: the child's own log
    def test_a_review_child_of_an_ordinary_parent_is_recognised_by_its_task_name(self):
        for path in ("/root/ox_unscored_review", "/root/ox_unscored_review_pass1", "ox_unscored_review_a2"):
            with self.subTest(path=path):
                log = self.child_log("Plan the release and spawn helpers.", path)
                reason = self.denial(self.call(log, agent=True))
                self.assertIn("agentmemory", reason)
                self.denial(self.call(log, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "map"}))
                self.assertAllowed(self.call(log, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "full"}))

    def test_the_task_name_falls_back_to_the_spawn_record(self):
        log = self.child_log("Plan.", path=None, source_path="/root/ox_unscored_review_pass1")
        self.denial(self.call(log, agent=True))

    def test_a_source_subagent_without_thread_source_still_counts(self):
        log = self.child_log("Plan.", thread_source="user")
        self.denial(self.call(log, agent=True))

    def test_a_non_review_child_of_an_ordinary_parent_is_allowed(self):
        for path in ("/root/ox_0123456789ab_build", "/root/ox_unscored_research", "/root/ox_unscored_reviewer_x!", "/root/helper"):
            with self.subTest(path=path):
                log = self.child_log("Plan the release.", path)
                self.assertAllowed(self.call(log, agent=True))
                self.assertAllowed(self.call(log, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "map"}))

    def test_any_child_of_a_review_parent_is_denied(self):
        for path in ("/root/ox_0123456789ab_build", "/root/ox_unscored_research"):
            with self.subTest(path=path):
                log = self.child_log("Review.\n" + REVIEW, path)
                self.denial(self.call(log, agent=True))

    def test_a_marker_only_in_the_childs_copied_agents_md_is_not_a_review(self):
        lines = [self.child_meta_line("/root/ox_0123456789ab_build"), self.meta_line(),
                 self.agents_md_line(REVIEW, inherited=True), self.prompt_line("fix it", inherited=True), self.task_line()]
        self.assertAllowed(self.call(self.write("agentsmd-child.jsonl", lines), agent=True))

    def test_an_oversize_or_broken_first_line_allows(self):
        review = "/root/ox_unscored_review_pass1"
        huge = self.child_meta_line(review, base="x" * (1100 * 1024))
        rest = [self.meta_line(), self.prompt_line("Review.\n" + REVIEW, inherited=True)]
        self.assertAllowed(self.call(self.write("huge.jsonl", [huge] + rest), agent=True))
        self.assertAllowed(self.call(self.write("broken.jsonl", [self.child_meta_line(review)[:-30]] + rest), agent=True))
        self.assertAllowed(self.call(self.write("junk.jsonl", ["not json at all"] + rest), agent=True))

    def test_a_codex_child_session_meta_over_one_mib_still_allows(self):
        # P1-C3R1-01: the Codex child's first line (its session_meta) stays bounded at 1 MiB, review name or not.
        mib = 1024 * 1024
        huge = self.child_meta_line("/root/ox_unscored_review_pass1", base="x" * (3 * mib // 2))
        rest = [self.meta_line(), self.prompt_line("Review.\n" + REVIEW, inherited=True)]
        path = self.write("meta-1500k.jsonl", [huge] + rest)
        self.assertGreater(len(path.read_text(encoding="utf-8").split("\n", 1)[0]), mib)
        self.assertAllowed(self.call(path, agent=True))

    def test_a_long_first_line_under_the_cap_is_read_whole(self):
        base = "x" * (600 * 1024)
        log = self.child_log("Plan.", "/root/ox_unscored_review_pass1", base=base)
        self.denial(self.call(log, agent=True))
        plain = self.child_log("Plan.", "/root/ox_0123456789ab_build", name="plain.jsonl", base=base)
        self.assertAllowed(self.call(plain, agent=True))

    def test_a_long_review_prompt_is_found_in_a_child_log_up_to_the_text_limit(self):
        # PX-C2R1-02: the copied parent prompt is read whole up to the 2 MiB text limit, not only its first 256 KiB.
        big = "background text. " * 18000 + "\n" + REVIEW  # about 300 KB
        self.assertGreater(len(big), 256 * 1024)
        log = self.child_log(big, "/root/ox_0123456789ab_build")
        self.denial(self.call(log, agent=True))
        beyond = "x" * (2 * 1024 * 1024 + 4096) + "\n" + REVIEW
        self.assertAllowed(self.call(self.child_log(beyond, "/root/ox_0123456789ab_build", name="beyond.jsonl"),
                                     agent=True))

    # -------------------------------------------------------------------- PX-C2R1-05: a review child's own prompt
    def child_prompt(self, log, text="Review src/.", **extra):
        data = {"session_id": "parent-1", "turn_id": "t-2", "cwd": str(self.root), "hook_event_name": "UserPromptSubmit",
                "model": "m", "permission_mode": "default", "prompt": text, "transcript_path": str(log)}
        data.update(extra)
        return data

    def test_a_review_childs_own_prompt_needs_the_stack_line(self):
        self.manifest()
        log = self.child_log("Plan the release.", "/root/ox_unscored_review_pass1")
        result = self.run_guard(self.child_prompt(log))
        self.assertTrue(result.stdout.strip(), "expected a block, but the guard allowed the prompt")
        output = json.loads(result.stdout)
        self.assertEqual((output["decision"], output["reason"].splitlines()[0]),
                         ("block", "Optimax review guard: expected policy stop, not a crash. Do this, then resend the prompt:"))
        self.assertIn("optimax-stack: leanctx=exact; agentmemory=off", output["reason"])  # 0.7.7: no Graphify
        self.assertAllowed(self.child_prompt(log, "Review src/.\n" + self.line(self.graph())))
        self.assertAllowed(self.child_prompt(log), env=dict(self.env, OPTIMAX_GUARD="0"))
        self.assertAllowed(self.child_prompt(log, "Review src/."), env=dict(self.env, OPTIMAX_STACK_HOME=str(self.base / "none")))

    def test_other_prompts_and_children_are_not_checked_for_the_stack_line(self):
        self.manifest()
        for path in ("/root/ox_0123456789ab_build", "/root/ox_unscored_research", "/root/helper"):
            with self.subTest(path=path):
                self.assertAllowed(self.child_prompt(self.child_log("Plan.", path, name="c.jsonl")))
        self.assertAllowed(self.child_prompt(self.root_log("fix the bug")))  # a root log is no child
        self.assertAllowed(self.child_prompt(self.codex_dir / "missing.jsonl"))
        self.assertAllowed(self.child_prompt(self.write("junk.jsonl", ["not json"])))
        self.assertAllowed(self.child_prompt(self.child_log("Plan.", "/root/ox_unscored_review_pass1"), text=""))
        no_path = self.child_prompt(self.codex_dir / "x")
        del no_path["transcript_path"]
        self.assertAllowed(no_path)

    def test_a_missing_or_linked_child_log_allows(self):
        log = self.child_log("Plan.", "/root/ox_unscored_review_pass1")
        link = self.codex_dir / "link.jsonl"
        os.symlink(log, link)
        self.assertAllowed(self.call(link, agent=True))
        self.assertAllowed(self.call(self.codex_dir / "nothing.jsonl", agent=True))

    def test_the_guard_still_writes_nothing_while_reading_a_child_log(self):
        log = self.child_log("Plan.", "/root/ox_unscored_review_pass1")
        before = {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.base.rglob("*") if p.is_file()}
        self.denial(self.call(log, agent=True))
        after = {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in self.base.rglob("*") if p.is_file()}
        self.assertEqual(after, before)


class ReviewHooksRegistrationTests(unittest.TestCase):
    """S7: the new events are registered in hooks/hooks.json and run the same script."""

    def setUp(self):
        self.config = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.command = self.config["PreToolUse"][0]["hooks"][0]["command"]

    def test_user_prompt_submit_runs_the_guard_script_with_the_same_budget(self):
        groups = self.config["UserPromptSubmit"]
        self.assertEqual(len(groups), 1)
        self.assertNotIn("matcher", groups[0])  # a prompt has no tool to match
        (hook,) = groups[0]["hooks"]
        self.assertEqual((hook["type"], hook["command"], hook["timeout"]), ("command", self.command, 5))
        self.assertTrue(hook["statusMessage"].startswith("Optimax: "))

    def test_the_tool_matcher_reaches_agentmemory_and_leanctx_mcp_tools_bash_and_nothing_wider(self):
        matcher = re.compile(self.config["PreToolUse"][0]["matcher"])
        for name in ("mcp__agentmemory__memory_save", "mcp__plugin_agentmemory_agentmemory__memory_recall",
                     "mcp__leanctx__ctx_read", "mcp__lean-ctx__ctx_read", "mcp__plugin_lean-ctx_lean-ctx__ctx_read",
                     "mcp__lean_ctx__ctx_read", "Agent", "spawn_agent", "followup_task", "Bash"):
            with self.subTest(name=name):
                self.assertIsNotNone(matcher.search(name))
        for name in ("mcp__graphify__query", "mcp__github__get_file", "BashOutput", "KillShell", "Read", "agentmemory",
                     "ctx_read", "mcp__other__server_tool"):
            with self.subTest(name=name):
                self.assertIsNone(matcher.search(name))

    def test_one_script_serves_every_event(self):
        for event in ("PreToolUse", "UserPromptSubmit", "Stop"):
            with self.subTest(event=event):
                self.assertEqual(self.config[event][0]["hooks"][0]["command"], self.command)


class ContextNudgeTests(GuardCase):
    """0.7.7 W6: a UserPromptSubmit in an `on` session whose context just crossed the threshold (or that comes back
    after an idle hour with a large context) gets one additionalContext line; it is never a block."""

    LINE = ("Optimax: this session's context is ~{}k tokens. Compact now (/compact) or hand off to a fresh session "
            "with a short handoff note; long contexts multiply cost per turn.")

    def setUp(self):
        super().setUp()
        self.enable()
        self.transcript = self.home / ".claude" / "projects" / "p" / (SESSION + ".jsonl")
        self.transcript.parent.mkdir(parents=True)

    @staticmethod
    def stamp(seconds_ago=0):
        return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - seconds_ago))

    @classmethod
    def assistant(cls, total, seconds_ago=0, sidechain=False):
        usage = {"input_tokens": 10, "cache_read_input_tokens": total - 10 - 500, "cache_creation_input_tokens": 500,
                 "output_tokens": 999}
        entry = {"type": "assistant", "timestamp": cls.stamp(seconds_ago),
                 "message": {"role": "assistant", "model": "claude-x", "usage": usage,
                             "content": [{"type": "text", "text": "ok"}]}}
        if sidechain:
            entry["isSidechain"] = True
        return entry

    @classmethod
    def user(cls, text="next step", seconds_ago=0):
        return {"type": "user", "timestamp": cls.stamp(seconds_ago), "message": {"role": "user", "content": text}}

    @classmethod
    def tool_result(cls):
        return {"type": "user", "timestamp": cls.stamp(),
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "x"}]}}

    def write(self, entries, prefix=b""):
        with self.transcript.open("wb") as stream:
            stream.write(prefix)
            for entry in entries:
                stream.write(json.dumps(entry).encode("utf-8") + b"\n")

    def turns(self, *totals):
        """One prompt and one assistant record per total."""
        entries = []
        for total in totals:
            entries += [self.user(), self.assistant(total)]
        return entries

    def prompt(self, text="carry on", **extra):
        data = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "UserPromptSubmit",
                "permission_mode": "default", "prompt": text, "transcript_path": str(self.transcript),
                "prompt_id": "p-1"}
        data.update(extra)
        return data

    def nudge(self, payload=None, env=None):
        result = self.run_guard(payload or self.prompt(), env=env)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.strip(), "expected a nudge, but the guard printed nothing")
        output = json.loads(result.stdout)
        self.assertEqual(output, {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                         "additionalContext": output["hookSpecificOutput"].get(
                                                             "additionalContext")}})
        self.assertNotIn("decision", result.stdout)
        return output["hookSpecificOutput"]["additionalContext"]

    def test_crossing_the_threshold_between_turns_adds_one_line(self):
        self.write(self.turns(120000, 150000, 210400))
        self.assertEqual(self.nudge(), self.LINE.format(210))

    def test_it_fires_once_on_crossing(self):
        self.write(self.turns(150000, 210000, 230000))
        self.assertAllowed(self.prompt())
        self.write(self.turns(100000, 150000))
        self.assertAllowed(self.prompt())

    def test_a_crossing_inside_one_long_turn_still_fires(self):
        entries = self.turns(150000) + [self.user(), self.assistant(190000), self.tool_result(),
                                        self.assistant(205000), self.tool_result(), self.assistant(221000)]
        self.write(entries)
        self.assertEqual(self.nudge(), self.LINE.format(221))

    def test_the_prompt_already_in_the_transcript_does_not_hide_the_crossing(self):
        self.write(self.turns(150000, 210000) + [self.user("carry on")])
        self.assertEqual(self.nudge(), self.LINE.format(210))

    def test_the_first_turn_of_a_session_counts_from_zero(self):
        self.write(self.turns(205000))
        self.assertEqual(self.nudge(), self.LINE.format(205))

    def test_sidechain_and_empty_usage_records_are_ignored(self):
        self.write(self.turns(150000) + [self.user(), self.assistant(250000, sidechain=True), self.assistant(160000)])
        self.assertAllowed(self.prompt())
        synthetic = {"type": "assistant", "timestamp": self.stamp(), "message": {"role": "assistant", "usage": {
            "input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}
        self.write(self.turns(150000, 210000) + [synthetic])
        self.assertEqual(self.nudge(), self.LINE.format(210))

    def test_the_threshold_comes_from_optimax_context_nudge(self):
        self.write(self.turns(90000, 120000))
        self.assertAllowed(self.prompt())
        self.assertEqual(self.nudge(env=dict(self.env, OPTIMAX_CONTEXT_NUDGE="100000")), self.LINE.format(120))
        self.write(self.turns(150000, 210000))
        for value in ("0", " 0 "):
            self.assertAllowed(self.prompt(), env=dict(self.env, OPTIMAX_CONTEXT_NUDGE=value))
        for value in ("lots", "-5", "1e9", ""):
            with self.subTest(value=value):
                self.assertEqual(self.nudge(env=dict(self.env, OPTIMAX_CONTEXT_NUDGE=value)), self.LINE.format(210))

    def test_an_idle_hour_with_a_large_context_fires(self):
        self.write([self.user(seconds_ago=8000), self.assistant(120000, 7990), self.user(seconds_ago=7900),
                    self.assistant(121000, 7800)])
        self.assertEqual(self.nudge(), self.LINE.format(121))

    def test_a_short_gap_or_a_small_context_does_not_fire(self):
        self.write([self.user(seconds_ago=3000), self.assistant(120000, 2990), self.user(seconds_ago=2000),
                    self.assistant(121000, 1800)])
        self.assertAllowed(self.prompt())
        self.write([self.user(seconds_ago=9000), self.assistant(90000, 8990), self.user(seconds_ago=8000),
                    self.assistant(95000, 7800)])
        self.assertAllowed(self.prompt())

    def test_only_an_on_session_is_nudged(self):
        self.write(self.turns(150000, 210000))
        self.assertAllowed(self.prompt(session_id="another-session"))
        self.engine().set_enabled(SESSION, False, platform="claude")
        self.assertAllowed(self.prompt())

    def test_kill_switches_turn_it_off(self):
        self.write(self.turns(150000, 210000))
        for name in ("OPTIMAX_GUARD", "OPTIMAX_AUTOACTIVATE"):
            with self.subTest(name=name):
                self.assertAllowed(self.prompt(), env=dict(self.env, **{name: "0"}))

    def test_unreadable_transcripts_fail_open(self):
        self.write(self.turns(150000, 210000))
        link = self.transcript.parent / "link.jsonl"
        os.symlink(self.transcript, link)
        for path in (str(link), "relative.jsonl", str(self.transcript.parent), str(self.home / "missing.jsonl"), 7):
            with self.subTest(path=path):
                self.assertAllowed(self.prompt(transcript_path=path))
        self.transcript.write_bytes(b"\x00garbage\n{not json\n")
        self.assertAllowed(self.prompt())

    def test_a_review_prompt_without_its_stack_line_is_still_a_block(self):
        self.write(self.turns(150000, 210000))
        bad = "optimax-run: unscored (review)\noptimax-stack: graphify=unavailable; leanctx=exact; agentmemory=on\nreview"
        result = self.run_guard(self.prompt(bad), env=dict(self.env, OPTIMAX_STACK_HOME=str(self.home / "nostack")))
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"decision", "reason"})
        self.assertEqual(output["decision"], "block")

    def test_a_large_transcript_is_read_from_its_tail_only_and_stays_fast(self):
        filler = json.dumps(self.assistant(1000)).encode("utf-8") + b"\n"
        prefix = filler * (40 * 1024 * 1024 // len(filler))  # about 40 MiB of old turns
        self.write(self.turns(150000, 210000), prefix=prefix)
        self.assertGreater(self.transcript.stat().st_size, 40 * 1000 * 1000)
        start = time.monotonic()
        self.assertEqual(self.nudge(), self.LINE.format(210))
        self.assertLess(time.monotonic() - start, 3.0)

    def test_a_tail_that_holds_one_turn_compares_inside_that_turn(self):
        big = {"type": "user", "timestamp": self.stamp(), "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "y" * 300000}]}}
        self.write(self.turns(150000) + [self.user(), self.assistant(160000), big, self.assistant(190000),
                                         self.tool_result(), self.assistant(215000)])
        self.assertEqual(self.nudge(), self.LINE.format(215))
        self.write(self.turns(150000) + [self.user(), self.assistant(205000), big, self.assistant(210000),
                                         self.tool_result(), self.assistant(215000)])
        self.assertAllowed(self.prompt())  # crossed before the tail: unknown, so no repeat

    def test_the_nudge_writes_nothing(self):
        self.write(self.turns(150000, 210000))
        before = self.tree()
        self.nudge()
        self.assertEqual(self.tree(), before)


def argv_index(line, flag):
    return shlex.split(line).index(flag)


if __name__ == "__main__":
    unittest.main()
