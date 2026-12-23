"""Read-only PreToolUse dispatch guard: deny a helper dispatch in an enabled session without a prepared run marker."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/optimax/scripts"
FIXTURES = ROOT / "tests/fixtures/guard_payloads"
GUARD = SCRIPTS / "dispatch_guard.py"
PERFORMANCE = SCRIPTS / "performance.py"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
from ladder import POLICY_VERSION, track_ladder
from performance import Engine

def _symlink_or_skip(testcase, link, target, target_is_directory=False):
    try:
        os.symlink(str(target), str(link), target_is_directory=target_is_directory)
    except (OSError, NotImplementedError):
        testcase.skipTest("symlinks unavailable")


MODELS = {"haiku": "haiku-test", "sonnet": "sonnet-test", "opus": "opus-test", "fable": "fable-test"}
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
JSON_PREPARE = " prepare --json "


def _steps(platform, tier="low", *, role="executor"):
    return list(range(len(track_ladder(POLICY_VERSION, platform, role, tier))))


def request_from_reason(reason):
    return json.loads(printed_argv(next(line for line in reason.splitlines() if JSON_PREPARE in line))[-1])


POWERSHELL_LINE = "PowerShell only; in other shells use a request file instead."
STOP_PREFIX = "Stop the guard for this session: "


def printed_argv(command):
    """The argv of one command the guard printed, parsed in the guard child's dialect (never a patched host's)."""
    return _hostcase.child_split(command)


def printed_commands(reason):
    """Every command a guard text prints: whole `python3 -I -B ...` lines (after any prose prefix) and back-quoted ones."""
    commands = []
    for line in reason.splitlines():
        if "`python3 -I -B " in line:
            commands += [command for command in re.findall(r"`([^`]+)`", line) if command.startswith("python3 -I -B ")]
        elif "python3 -I -B " in line:
            commands.append(line[line.index("python3 -I -B "):])
    return commands


def shown_lines(test, reason):
    """The lines of a guard text, laid out as the POSIX text is.

    A Windows child prints the PowerShell-only line right before each prepare line (and nowhere else): that is
    checked here and the line is dropped, so the line positions and the count are the POSIX ones."""
    lines = reason.splitlines()
    if not _hostcase.child_is_windows():
        test.assertNotIn(POWERSHELL_LINE, lines, reason)
        return lines
    prepares = [index for index, line in enumerate(lines) if JSON_PREPARE in line]
    test.assertEqual([index - 1 for index in prepares],
                     [index for index, line in enumerate(lines) if line == POWERSHELL_LINE], reason)
    return [line for line in lines if line != POWERSHELL_LINE]


def prepare_argv(test, reason):
    """(argv up to `--json`, request) of the one prepare command in a guard text."""
    lines = [line for line in reason.splitlines() if JSON_PREPARE in line]
    test.assertEqual(len(lines), 1, reason)
    argv = printed_argv(lines[0])
    if _hostcase.child_is_windows():
        # Windows: `... --json --% <request>`, the request one list2cmdline word after the PowerShell stop-parsing token.
        test.assertEqual(argv[-3:-1], ["--json", "--%"], lines[0])
        return argv[:-2], json.loads(argv[-1])
    test.assertEqual(argv[-2], "--json", lines[0])
    return argv[:-1], json.loads(argv[-1])


def assert_printed_argv(test, reason, expected):
    """One printed command of the text is exactly `expected`, word for word."""
    test.assertIn(expected, [printed_argv(command) for command in printed_commands(reason)], reason)


def assert_adjacent(test, reason, words):
    """Some printed command of the text holds `words` as adjacent argv words."""
    holders = [argv for argv in (printed_argv(command) for command in printed_commands(reason))
               if any(argv[index:index + len(words)] == words for index in range(len(argv)))]
    test.assertTrue(holders, "no printed command holds %r as adjacent words: %s" % (words, reason))


def assert_no_separate_value(test, reason, flags, value):
    """No printed command of the text has one of `flags` followed by `value` as a separate word."""
    commands = printed_commands(reason)
    test.assertTrue(commands, reason)
    separate = [command for command in commands for flag, word in zip(printed_argv(command), printed_argv(command)[1:])
                if flag in flags and word == value]
    test.assertEqual([], separate, reason)


def assert_no_stop_command(test, reason):
    """No printed command of the text stops the guard (its last word is `off`)."""
    commands = printed_commands(reason)
    test.assertTrue(commands, reason)
    test.assertEqual([], [command for command in commands if printed_argv(command)[-1:] == ["off"]], reason)


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base / "project"
        self.home = base / "home"
        self.root.mkdir()
        self.home.mkdir()
        home_env = patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        home_env.start()
        self.addCleanup(home_env.stop)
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

    def prepare(self, engine=None, session=SESSION, tier="low"):
        engine = engine or self.engine()
        return engine.prepare(session, "claude", "executor", tier=tier, models=MODELS,
                              available_steps=_steps("claude", tier))

    def enable_codex(self, session=SESSION, user="alice"):
        engine = self.engine(user)
        engine.set_enabled(session, True, platform="codex")
        return engine

    def prepare_codex(self, engine=None, session=SESSION, tier="low"):
        engine = engine or self.engine()
        return engine.prepare(session, "codex", "executor", tier, CODEX_MODELS, _steps("codex", tier))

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
        result = subprocess.run([sys.executable, "-I", "-B", str(GUARD)], input=stdin, text=True,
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
        process = subprocess.Popen([sys.executable, "-I", "-B", str(GUARD)], stdin=subprocess.PIPE,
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
    def test_in_process_engine_uses_sandbox_home(self):
        self.assertEqual(Path.home(), self.home)
        self.enable()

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
        _symlink_or_skip(self, self.ledger(), real)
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
    def test_headless_prepare_accepts_windows_placeholder(self):
        from unittest.mock import patch
        import dispatch_guard
        original_quote = dispatch_guard._quote
        original_denial = self.denial

        def quote(text, placeholder, windows=None):
            if str(text) == str(self.root):
                return original_quote('x' * 301, placeholder, windows=True)
            return original_quote(text, placeholder, windows=windows)

        def denial(*args, **kwargs):
            return original_denial(*args, **kwargs).replace(str(self.root), '<project-root>')

        with patch.object(dispatch_guard, '_quote', side_effect=quote), patch.object(self, 'denial', side_effect=denial):
            self.test_headless_prepare_corrections_are_single_json_commands()

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_headless_prepare_corrections_are_single_json_commands(self):
        reason = self.denial(self.payload())
        self.assertIn("prepare", reason)
        head, _request = prepare_argv(self, reason)
        self.assertEqual(head, ["python3", "-I", "-B", str(PERFORMANCE), "--root", _hostcase.expected_root(self.root), "--user", "alice",
                                "--session", SESSION, "prepare", "--json"])
        self.assertNotIn("/tmp/optimax-request.json", reason)
        self.assertNotIn("cat >", reason)
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertIn("optimax-run: unscored (review|research)", reason)
        self.assertNotIn("native", reason)
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_, "agent-1")
        nested = self.payload(agent_id="agent-lead-1", agent_type="general-purpose")
        followup = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                    "tool_name": "SendMessage", "tool_input": {"recipient": "agent-1", "content": "fix"}}
        for payload in (self.payload(), nested, followup):
            with self.subTest(tool=payload["tool_name"], nested="agent_id" in payload):
                reason = self.denial(payload)
                commands = [line for line in reason.splitlines() if " prepare --json " in line]
                self.assertEqual(len(commands), 1, reason)
                head, request = prepare_argv(self, reason)
                self.assertEqual(head[-1], "--json")
                self.assertEqual(request["platform"], "claude")
                self.assertNotIn("<<", reason)
                self.assertNotIn("request.json", reason)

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

    def test_live_marker_repairs_keep_the_reservation_and_controller_recovery_is_separate(self):
        run = self.prepare(self.engine_)
        marker = run["brief_marker"]
        for brief, model, starts, correction in (
                (marker + "\noptimax-run: " + "01" * 16, "haiku", "Found more than one", marker),
                (marker, "opus", "Marker run", "Pass model: haiku (and effort: high)"),
                ("optimax-run: unscored (controller-error)", "haiku", "controller-error is no longer", " doctor`"),
                ("optimax-run: unscored (controller-error)", None, "controller-error is no longer", " doctor`")):
            with self.subTest(brief=brief, model=model):
                call = self.claude_payload(brief + "\n\nReply with the single word ok. Do not touch any file.")
                if model is not None:
                    call["tool_input"].update(model=model, effort="high")
                reason = self.denial(call)
                self.assertTrue(reason.splitlines()[1].startswith(starts), reason)
                self.assertIn(correction, reason)
                self.assertNotIn(JSON_PREPARE, reason)
                if starts == "Marker run":
                    self.assertIn(marker, reason.splitlines())
                    self.assertNotIn("or prepare a new run", reason)

    def test_repairs_do_not_offer_foreign_stale_or_assessed_reservations(self):
        stale = self.prepare(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="claude")
        foreign = self.prepare(self.enable("sess-other"), "sess-other")
        assessed = self.prepare(self.engine_)
        self.assess(assessed, self.engine_)
        open_run = self.prepare(self.engine_)
        for bad in (stale, foreign, assessed):
            with self.subTest(bad=bad["run_id"]):
                reason = self.denial(self.claude_payload(open_run["brief_marker"] + "\n" + bad["brief_marker"]))
                self.assertIn(open_run["brief_marker"], reason.splitlines())
                self.assertNotIn(bad["run_id"], reason)
                self.assertNotIn(JSON_PREPARE, reason)

    def test_all_dispatch_tool_names_denied(self):
        for tool in SPAWN_TOOLS:
            with self.subTest(tool=tool):
                self.denial(self.payload(tool=tool))

    def test_fallback_scan_finds_ledger_without_user(self):
        env = {key: value for key, value in self.env.items() if key != "OPTIMAX_USER"}
        self.enable("sess-carol", user="carol")  # a different ledger that lacks this session
        reason = self.denial(self.payload(), env=env)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user alice", reason)
        assert_adjacent(self, reason, ["--user", "alice", "--session", SESSION])

    def test_env_user_without_session_falls_back_to_scan(self):
        self.enable("sess-bob", user="bob")
        reason = self.denial(self.payload(), env=dict(self.env, OPTIMAX_USER="bob"))
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user alice", reason)
        assert_adjacent(self, reason, ["--user", "alice", "--session", SESSION])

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
                                           available_steps=_steps("claude"))), encoding="utf-8")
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
                "%s)." % (run["run_id"], run["model_id"], run["effort"], asked, alias, effort))

    def test_the_live_payload_asking_haiku_is_allowed_for_a_haiku_run_and_denied_for_an_opus_run(self):
        haiku = self.prepare(self.engine_)
        self.assertEqual(haiku["family"], "haiku")
        self.assertAllowed(self.real_call(haiku))
        opus = self.prepare(self.engine_, tier="design")
        self.assertEqual((opus["family"], opus["effort"]), ("opus", "high"))
        reason = self.denial(self.real_call(opus))
        self.assertIn(self.message(opus, "haiku", "opus", "high"), reason.splitlines())

    def test_an_alias_or_a_full_id_naming_another_family_is_denied_the_same_family_is_allowed(self):
        run = self.prepare(self.engine_, tier="high")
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
                              "Pass effort: high (and model: haiku)." % (run["run_id"], asked),
                              reason.splitlines())
        reason = self.denial(self.call(run, effort="low"))  # an effort alone, without a model, is checked too
        self.assertIn("asks for effort low", reason)

    def test_the_effort_spellings_of_the_ladder_are_matched(self):
        run = self.prepare(self.engine_, tier="medium")
        self.assertEqual(run["effort"], "max")
        for asked in ("max", "MAX"):
            self.assertAllowed(self.call(run, effort=asked))
        self.denial(self.call(run, effort="xhigh"))

    def test_both_wrong_names_the_model_and_still_gives_the_right_effort(self):
        run = self.prepare(self.engine_)
        reason = self.denial(self.call(run, model="opus", effort="low"))
        self.assertIn(self.message(run, "opus", "haiku", "high"), reason.splitlines())

    def test_absent_unknown_or_unreadable_fields_change_nothing(self):
        run = self.prepare(self.engine_, tier="design")
        self.assertAllowed(self.call(run))
        self.assertAllowed(self.call(run, model=None, effort=None))
        for asked in ("inherit", "default", "", 5, ["haiku"], {"name": "haiku"}):
            with self.subTest(model=asked):
                self.assertAllowed(self.call(run, model=asked))
        for asked in ("", 3, ["low"]):
            with self.subTest(effort=asked):
                self.assertAllowed(self.call(run, effort=asked))

    def test_an_unscored_review_marker_is_unaffected_by_settings(self):
        data = self.claude_payload("x\noptimax-run: unscored (review)\ny", "general-purpose")
        data["tool_input"].update(model="opus", effort="low")
        self.assertAllowed(data)

    def test_an_already_assessed_or_foreign_marker_keeps_its_own_message(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.call(run, model="opus"))
        self.assertIn("is already assessed; prepare a new run.", reason)
        self.assertNotIn("asks for", reason)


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
                                  "(Explore, Plan, claude-code-guide, web-fetch).", reason)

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
        lines = shown_lines(self, reason)
        self.assertTrue(lines[1].startswith("python3 -I -B ") and JSON_PREPARE in lines[1], lines[1])
        self.assertEqual(request_from_reason(reason)["platform"], "claude")
        self.assertEqual(lines[2], "Then put the run_id from its output on its own line in the brief, exactly:")
        self.assertEqual(lines[3], "optimax-run: <run_id>")
        self.assertEqual(lines[4], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[5], "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
                                   "claude-code-guide or web-fetch), use instead: "
                                   "optimax-run: unscored (review|research)")
        self.assertTrue(lines[6].startswith("Stop the guard for this session: python3 -I -B "), lines[6])
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertTrue(lines[6].endswith(" --session %s off" % SESSION), lines[6])
        self.assertEqual(printed_argv(lines[6][len(STOP_PREFIX):]),
                         ["python3", "-I", "-B", str(PERFORMANCE), "--root", _hostcase.expected_root(self.root), "--user",
                          "alice", "--session", SESSION, "off"])
        self.assertEqual(len(lines), 7, reason)
        self.assertNotIn("ox_", reason)
        self.assertNotIn("`", reason)

    def test_request_example_is_a_json_argument(self):
        placeholder = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(placeholder["platform"], "claude")
        self.assertEqual(placeholder["role"], "executor")
        self.assertEqual(placeholder["tier"], "<low|medium|high|design>")
        self.assertEqual(placeholder["models"], {"<family>": "<model id>"})
        self.prepare(self.engine_)
        filled = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual((filled["platform"], filled["role"], filled["models"], filled["available_steps"]),
                         ("claude", "executor", MODELS, _steps("claude")))
        self.assertEqual(filled["tier"], "<low|medium|high>")

    def test_example_steps_never_cross_tiers_or_policies(self):
        # The printed prepare example must work as printed: an ordinary launch's indices
        # cannot be reused for design, a design launch's indices cannot cap an ordinary
        # tier, and a launch from an older policy cannot be offered under the current one.
        self.prepare(self.engine_, tier="high")
        example = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(example["tier"], "<low|medium|high>")
        self.assertEqual(example["models"], MODELS)
        self.assertEqual(example["available_steps"], _steps("claude"))

        self.prepare(self.engine_, tier="design")
        example = request_from_reason(self.denial(self.claude_payload()))
        # The shared rule (ladder.executor_template, as in performance.py): the newest
        # current-policy ordinary run wins over a later design run, so its models and
        # steps are offered for the ordinary tiers only -- never the design run's steps.
        self.assertEqual(example["tier"], "<low|medium|high>")
        self.assertEqual(example["models"], MODELS)
        self.assertEqual(example["available_steps"], _steps("claude"))

        run_id = "cd" * 16
        self.write_ledger("alice", [self.session_entry(),
                                    ("launch", dict(session=SESSION, session_generation="g" * 32, platform="claude",
                                                    role="executor", tier="low",
                                                    policy_version="optimal-ultra-ladder-v6", models=MODELS,
                                                    available_steps=list(range(8)), model_id="haiku-test",
                                                    effort="high"), run_id)])
        example = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(example["tier"], "<low|medium|high|design>")
        self.assertEqual(example["models"], MODELS)
        self.assertEqual(example["available_steps"], "<ladder step indices available>")

    def test_example_with_a_bad_extra_model_value_offers_no_bad_tier(self):
        # r6e0/F-C1a-1 (guard cycle): a stored launch whose models hold an extra
        # family (not at any listed step) with a bad id must not be printed by
        # the guard example -- `prepare` validates every model value, so filling
        # the printed example is refused. Seed the row directly (today's
        # `prepare` would refuse it; a 0.7.5-style ledger may hold it).
        run_id = "ab" * 16
        bad_models = {"haiku": "haiku-test", "bogus": ""}
        self.write_ledger("alice", [self.session_entry(),
                                    ("launch", dict(session=SESSION, session_generation="g" * 32, platform="claude",
                                                    role="executor", tier="low",
                                                    policy_version=POLICY_VERSION, models=bad_models,
                                                    available_steps=[0], model_id="haiku-test",
                                                    effort="high"), run_id)])
        reason = self.denial(self.claude_payload())
        example = request_from_reason(reason)
        self.assertNotIn("bogus", example["models"])
        self.assertEqual(example["models"], {"<family>": "<model id>"})
        self.assertEqual(example["tier"], "<low|medium|high|design>")
        self.assertEqual(example["available_steps"], "<ladder step indices available>")

    def test_example_offers_only_the_tier_a_restricted_run_can_prepare(self):
        # r5ehi/F-P2a-1: a Claude low run prepared with steps [0] reaches only the low
        # floor, so the guard's printed example must offer `<low>` alone, not
        # `<low|medium|high>` (whose medium/high fills prepare refuses).
        self.engine_.prepare(SESSION, "claude", "executor", "low", MODELS, [0])
        example = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(example["tier"], "<low>")
        self.assertEqual(example["models"], MODELS)
        self.assertEqual(example["available_steps"], [0])
        filled = dict(example, tier="low")
        prepared = self.engine_.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                        filled["models"], filled["available_steps"])
        self.assertEqual(prepared["tier"], "low")

    def test_example_does_not_offer_a_tier_whose_track_cannot_prepare(self):
        # r6exh/F-P1-1 (guard cycle): the same ledger as the status parity --
        # `prepare high` with steps [5] leaves the high track at step 5, then
        # `prepare low` with steps [0,1,2] makes [0,1,2] the newest run's
        # steps. The guard's printed example (built from this session's
        # launches only) must not offer `high` with those steps: filling it
        # as printed is refused, because `prepare` recomputes from the high
        # track. Every tier still offered must prepare as printed.
        engine = self.enable_codex()
        high_run = engine.prepare(SESSION, "codex", "executor", "high", CODEX_MODELS, [5])
        self.assess(high_run, engine)
        low_run = engine.prepare(SESSION, "codex", "executor", "low", CODEX_MODELS, [0, 1, 2])
        self.assess(low_run, engine)
        high_name = "/root/ox_%s_tests" % high_run["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=high_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], CODEX_MODELS)
        self.assertEqual(example["available_steps"], [0, 1, 2])
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("high", offered)
        self.assertEqual(offered, ["low", "medium"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)

    def test_example_does_not_offer_a_retired_tier_that_cannot_prepare(self):
        # r6exh/F-P1-1 (guard cycle, v6 retirement): a retired v6 high track at
        # step 6 migrates onto v7 step 5, outside the printed steps [0,1,2] of the
        # first v7 low run, so filling the guard example for `high` is refused.
        # The guard's scan sees only older-policy rows for `high` (across all
        # sessions), so it cannot prove `high` and must leave it out; every tier
        # still offered must prepare as printed.
        engine = self.engine()
        if engine.path.exists():
            engine.path.unlink()
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="alice",
                                              policy_version="optimal-ultra-ladder-v6"))
        engine._append(rows, "session", dict(session=SESSION, enabled=True,
                                             generation="g" * 32, source="explicit"))
        seeded = {}
        for tier, step in (("high", 6), ("low", 0)):
            track = engine._transition_payload("codex", "executor", tier, step, CODEX_MODELS, [step],
                                               "initial", None, "optimal-ultra-ladder-v6", "medium",
                                               "codex-executor-v6-%s" % tier)
            engine._append(rows, "transition", track)
            run = dict(track, run_id="v6-%s-run" % tier, session=SESSION, user_id="alice",
                       session_generation="g" * 32, mode="direct",
                       policy_version="optimal-ultra-ladder-v6")
            seeded[tier] = run
            engine._append(rows, "launch", run)
        engine._commit(rows)
        engine.adopt_policy()
        low_run = engine.prepare(SESSION, "codex", "executor", "low", CODEX_MODELS, [0, 1, 2])
        self.assess(seeded["high"], engine, "exec-v6-high")
        self.assess(low_run, engine, "exec-v7-low")
        low_name = "/root/ox_%s_tests" % low_run["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=low_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["models"], CODEX_MODELS)
        self.assertEqual(example["available_steps"], [0, 1, 2])
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("high", offered)
        self.assertEqual(offered, ["low", "medium"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)

    def test_example_does_not_offer_a_tier_whose_track_would_refuse_a_model_revert(self):
        # r6exh/F-C1a-1 (guard cycle): the same replay as the status parity --
        # `prepare low` with terra-v1, then `prepare low` again with terra-v2
        # (the low track's current id), then `prepare medium` with terra-v1.
        # The guard's printed example (built from this session's launches, with
        # the track view scanned across all sessions) prints terra-v1 from the
        # medium run, but must not offer `low` with it: filling it as printed
        # is refused, because the low track already left terra-v1. Every tier
        # still offered must prepare as printed.
        engine = self.enable_codex()
        steps = list(range(6))
        v1 = {"terra": "terra-v1", "sol": "sol-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v1"}
        low_v1 = engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        low_v2 = engine.prepare(SESSION, "codex", "executor", "low", v2, steps)
        medium = engine.prepare(SESSION, "codex", "executor", "medium", v1, steps)
        self.assess(low_v1, engine, "exec-low-v1")
        self.assess(low_v2, engine, "exec-low-v2")
        self.assess(medium, engine, "exec-medium-v1")
        medium_name = "/root/ox_%s_tests" % medium["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=medium_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], v1)
        self.assertEqual(example["available_steps"], steps)
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)
        with self.assertRaises(ValueError) as caught:
            engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        self.assertIn("model revert refused", str(caught.exception))

    def test_example_case2_does_not_offer_a_tier_whose_track_left_a_printed_model(self):
        # r7e0/F-C3-2 (QA09-A3-case2-design, guard half): this session has no
        # current ordinary run that qualifies for case 1 (its newest ordinary
        # run holds a bad extra model value, seeded as a transition+launch
        # below), so the guard falls through to case 2 and prints the latest
        # (design) run's v1 models with placeholder steps. The codex low
        # track already moved v1 -> v2, so `prepare low` with the printed v1
        # models is refused ("model revert refused"); the guard example must
        # leave `low` out in case 2 too, judging every offered tier through
        # `ladder.accept`. Every tier still offered must prepare with every
        # supported rung. (Only the design run is assessed, so the
        # pending-run listing does not replace the example.)
        import dispatch_guard as _guard_module
        engine = self.enable_codex()
        steps = list(range(6))
        v1 = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        v2 = {"terra": "terra-v2", "sol": "sol-v2", "astra": "astra-v1"}
        engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        engine.prepare(SESSION, "codex", "executor", "low", v2, steps)
        bogus = dict(v2)
        bogus["bogus"] = ""
        with engine._locked() as access:
            rows = engine._load(access)
            state = engine._state(rows)
            previous = state["tracks"][("codex", "executor", "low")]
            payload = engine._transition_payload("codex", "executor", "low", 3, bogus, [3],
                                                  "capability_fallback", previous,
                                                  POLICY_VERSION, "medium", "bogus-case2-epoch")
            engine._append(rows, "transition", payload)
            engine._append(rows, "launch", dict(
                payload, run_id="bogus-case2-run", session=SESSION, user_id="alice",
                session_generation=state["sessions"][SESSION]["generation"], mode="direct",
                policy_version=POLICY_VERSION))
            engine._commit(rows, access)
        design = engine.prepare(SESSION, "codex", "executor", "design", v1, [0, 1, 2])
        self.assess(design, engine, "exec-design-v1")
        example = request_from_reason(self.denial(
            self.codex_payload(task_name="/root/ox_%s_tests" % design["run_id"][:12])))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], v1)
        self.assertEqual(example["available_steps"], "<ladder step indices available>")
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high", "design"])
        # The _scan histories must also see the design track `prepare`
        # counts (QA09-A3-case2-design): no design history means the
        # design tier's own revert goes unjudged in case 2.
        scan = _guard_module._scan(self.ledger("alice").read_text(encoding="utf-8"), SESSION, ())
        entry = scan.histories.get(("codex", "design"))
        self.assertIsNotNone(entry)
        self.assertEqual(entry[1].get("sol"), ["sol-v1", "sol-v1"])
        self.assertEqual(entry[1].get("astra"), ["astra-v1", "astra-v1"])
        for tier in offered:
            filled = dict(example, tier=tier,
                          available_steps=list(range(len(track_ladder(POLICY_VERSION, "codex", "executor", tier)))))
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)
        with self.assertRaises(ValueError) as caught:
            engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        self.assertIn("model revert refused", str(caught.exception))
        # Every printer routes through `ladder.accept`: refusing every
        # check leaves the guard with placeholders, never the full
        # case-2 offer above.
        import ladder as _ladder_module
        _guard_real_accept = _ladder_module.accept
        def _refuse(*args, **kwargs):
            raise ValueError("accept sentinel refusal")
        try:
            _ladder_module.accept = _refuse
            mining = [(run_id, data) for run_id, data in scan.launches.items()
                      if data.get("session") == SESSION]
            refused_example = json.loads(_guard_module._example("codex", mining, scan))
            self.assertEqual(refused_example["models"], {"<family>": "<model id>"})
            self.assertEqual(refused_example["tier"], "<low|medium|high|design>")
        finally:
            _ladder_module.accept = _guard_real_accept

    def test_example_does_not_offer_a_tier_left_by_another_session_launch(self):
        # r7e0/F-C1b-1 (QA07-A3-sessions): the same replay, but the low track's
        # move from sol-v1 to sol-v2 is recorded only by a launch row of another
        # session (terra, the track's own family, is unchanged, so that prepare
        # writes no transition). `prepare` counts every launch of the track, so
        # printing sol-v1 for `low` from this session's medium run would be
        # refused as a model revert; the guard example must leave `low` out.
        engine = self.enable_codex()
        engine.set_enabled("sess-other", True, platform="codex")
        steps = list(range(6))
        v1 = {"terra": "terra-v1", "sol": "sol-v1"}
        v2 = {"terra": "terra-v1", "sol": "sol-v2"}
        low_v1 = engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        low_v2_other = engine.prepare("sess-other", "codex", "executor", "low", v2, steps)
        medium = engine.prepare(SESSION, "codex", "executor", "medium", v1, steps)
        self.assess(low_v1, engine, "exec-low-v1")
        self.assess(low_v2_other, engine, "exec-low-v2-other")
        self.assess(medium, engine, "exec-medium-v1")
        medium_name = "/root/ox_%s_tests" % medium["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=medium_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], v1)
        self.assertEqual(example["available_steps"], steps)
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)
        with self.assertRaises(ValueError) as caught:
            engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        self.assertIn("model revert refused", str(caught.exception))

    def test_example_does_not_offer_a_launch_of_the_id_prepare_refuses_as_a_revert(self):
        # QA01-A0-parity behaviour (r8e0/F-C1b-1): the diverging shape
        # beside test_example_does_not_offer_a_tier_left_by_another_session_launch
        # above, which covers the track's own family. Here terra (codex
        # low) moves v1 -> v2 as the track's own family, the track falls
        # back to sol, and terra moves to v3 only inside a sol launch's
        # models map. `prepare`'s current terra id is therefore v3
        # (`ids[-1]`) and it refuses terra-v2 for low; the guard must not
        # allow a launch of -- or offer -- that id either. Its printed
        # example (from this session's newest medium run, terra-v2) must
        # leave `low` out, and every tier still offered must prepare.
        engine = self.enable_codex()
        steps = list(range(6))
        def low(terra, wanted_steps):
            return engine.prepare(SESSION, "codex", "executor", "low",
                                  {"terra": terra, "sol": "sol-v1"}, wanted_steps)
        low_v1 = low("terra-v1", steps)
        low_v2 = low("terra-v2", steps)
        fallback = low("terra-v2", [3, 4, 5])
        self.assertEqual((fallback["step"], fallback["family"]), (3, "sol"))
        launched = low("terra-v3", [3, 4, 5])
        self.assertEqual((launched["family"], launched["models"]["terra"]), ("sol", "terra-v3"))
        medium = engine.prepare(SESSION, "codex", "executor", "medium",
                                {"terra": "terra-v2", "sol": "sol-v1"}, steps)
        for run, execution in ((low_v1, "exec-low-v1"), (low_v2, "exec-low-v2"),
                               (fallback, "exec-low-fallback"),
                               (launched, "exec-low-launched"),
                               (medium, "exec-medium-v2")):
            self.assess(run, engine, execution)
        medium_name = "/root/ox_%s_tests" % medium["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=medium_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], {"terra": "terra-v2", "sol": "sol-v1"})
        self.assertEqual(example["available_steps"], steps)
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)
        with self.assertRaises(ValueError) as caught:
            engine.prepare(SESSION, "codex", "executor", "low",
                           {"terra": "terra-v2", "sol": "sol-v1"}, steps)
        self.assertIn("model revert refused: this track already moved from terra-v2 to terra-v3",
                      str(caught.exception))
        accepted = low("terra-v3", steps)
        self.assertEqual((accepted["family"], accepted["models"]["terra"]), ("sol", "terra-v3"))

    def test_example_does_not_offer_a_tier_that_left_a_model_under_an_older_policy_on_a_legacy_ledger(self):
        # r7el/F-C1b-1 (QA08-A3-policy): the reviewer replay on a legacy-header
        # ledger (no tier projection column; schema 1). The codex low track
        # moved sol-v1 -> sol-v2 under policy v6 (a v6 transition+launch and a
        # launch-only v6 move), was adopted to v7, then `prepare low` with
        # sol-v3 created the live v7 track and `prepare medium` with sol-v1 is
        # the newest run. `prepare` reads the tier from each row's payload and
        # counts every transition/launch row regardless of policy for its
        # revert check, so it refuses sol-v1 for `low`; the guard example built
        # from the medium run must therefore leave `low` out, exactly as on a
        # current-header ledger. On the unfixed scan the legacy header drops
        # every track row (no tier column to filter on), so `low` is offered.
        engine = self.engine()
        if engine.path.exists():
            engine.path.unlink()
        rows = []
        engine._append(rows, "metadata", dict(root=str(engine.root), user_id="alice",
                                              policy_version="optimal-ultra-ladder-v6"))
        engine._append(rows, "session", dict(session=SESSION, enabled=True,
                                             generation="g" * 32, source="explicit"))
        v6_first = {"terra": "terra-v1", "sol": "sol-v1", "astra": "astra-v1"}
        v6_second = {"terra": "terra-v1", "sol": "sol-v2", "astra": "astra-v1"}
        first = engine._transition_payload("codex", "executor", "low", 0, v6_first, [0],
                                           "initial", None, "optimal-ultra-ladder-v6", "medium",
                                           "codex-executor-v6-low-first")
        engine._append(rows, "transition", first)
        engine._append(rows, "launch", dict(first, run_id="v6-low-1", session=SESSION, user_id="alice",
                                            session_generation="g" * 32, mode="direct",
                                            policy_version="optimal-ultra-ladder-v6", models=v6_first))
        engine._append(rows, "launch", dict(first, run_id="v6-low-2", session=SESSION, user_id="alice",
                                            session_generation="g" * 32, mode="direct",
                                            policy_version="optimal-ultra-ladder-v6", models=v6_second))
        engine._commit(rows)
        engine.adopt_policy()
        steps = list(range(6))
        v1 = {"terra": "terra-v1", "sol": "sol-v1"}
        v3 = {"terra": "terra-v1", "sol": "sol-v3"}
        low_v3 = engine.prepare(SESSION, "codex", "executor", "low", v3, steps)
        medium = engine.prepare(SESSION, "codex", "executor", "medium", v1, steps)
        self.assess(low_v3, engine, "exec-low-v3")
        self.assess(medium, engine, "exec-medium-v1")
        with engine.path.open(newline="", encoding="utf-8") as stream:
            ledger_rows = list(csv.reader(stream))
        tier_at = ledger_rows[0].index("tier")
        legacy_rows = [[("1" if column == 0 and index else cell)
                        for column, cell in enumerate(row) if column != tier_at]
                       for index, row in enumerate(ledger_rows)]
        buffer = io.StringIO()
        csv.writer(buffer).writerows(legacy_rows)
        engine.path.write_text(buffer.getvalue(), encoding="utf-8")
        medium_name = "/root/ox_%s_tests" % medium["run_id"][:12]
        example = request_from_reason(self.denial(self.codex_payload(task_name=medium_name)))
        self.assertEqual(example["platform"], "codex")
        self.assertEqual(example["role"], "executor")
        self.assertEqual(example["models"], v1)
        self.assertEqual(example["available_steps"], steps)
        offered = example["tier"].strip("<>").split("|")
        self.assertNotIn("low", offered)
        self.assertEqual(offered, ["medium", "high"])
        for tier in offered:
            filled = dict(example, tier=tier)
            prepared = engine.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                      filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], tier)
        with self.assertRaises(ValueError) as caught:
            engine.prepare(SESSION, "codex", "executor", "low", v1, steps)
        self.assertIn("model revert refused", str(caught.exception))

    def test_scan_and_example_do_not_raise_on_malformed_models_or_model_id(self):
        """QA00-P4 pin (r8e0/F-C1b-1, green on C43; ADV-R9 section 3
        fail-open constraint for the coming `track_view` refactor):
        `_scan`, `_example_track_views` and `_example`
        must not raise on malformed `models` (a list, None, a number, a
        map of non-string ids) or `model_id` (a number, None), nor on
        hand-built scans carrying non-dict payloads or the tuple-shaped
        `(current ids, history)` payloads `_example_track_views`
        accepts. Only string ids from well-formed maps/rows enter the
        view; a tier it cannot judge is left as its step alone proves."""
        import dispatch_guard as _guard_module
        bad = [
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id=123, models=["terra-v1"], step=0,
                 policy_version=_guard_module.POLICY_VERSION),
            dict(platform="codex", role="executor", tier="low", family="sol",
                 model_id=None, models=None, step=3,
                 policy_version=_guard_module.POLICY_VERSION),
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id="terra-v1", models={"terra": 456, "sol": None}, step=0,
                 policy_version=_guard_module.POLICY_VERSION),
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id="terra-v1", models=123, step=0,
                 policy_version=_guard_module.POLICY_VERSION),
            dict(platform="codex", role="executor", tier="low", family="terra",
                 model_id=456, models={"terra": 456, "sol": 999}, step=0,
                 policy_version=_guard_module.POLICY_VERSION),
        ]
        rows = [LEDGER_HEADER,
                ["2", "1", "2026-12-04T00:00:00+00:00", "metadata", "alice", "", "", "", "", "",
                 json.dumps({"policy_version": "x", "root": str(self.root), "user_id": "alice"})]]
        for payload in bad:
            rows.append(["2", str(len(rows)), "2026-12-04T00:00:00+00:00", "transition", "alice",
                         "codex", "executor", "low", "run-x", "", json.dumps(payload)])
        buffer = io.StringIO()
        csv.writer(buffer).writerows(rows)
        scan = _guard_module._scan(buffer.getvalue(), SESSION, ())
        self.assertEqual(scan.tracks.get(("codex", "low")), 0)
        self.assertEqual(scan.histories.get(("codex", "low")),
                         ({"terra": "terra-v1"}, {"terra": ["terra-v1"]}))
        steps_view, views = _guard_module._example_track_views("codex", [], scan)
        self.assertEqual(steps_view["low"], 0)
        self.assertEqual(views["low"], (0, {"terra": "terra-v1"}, {"terra": ["terra-v1"]}))
        example = json.loads(_guard_module._example("codex", [], scan))
        self.assertEqual(example["models"], {"<family>": "<model id>"})
        self.assertEqual(example["tier"], "<low|medium|high|design>")

        class _FakeScan(object):
            damaged = False
            tracks = {("codex", "low"): 0}
            histories = {}
            payloads = {("codex", "low"): bad + [
                "not-a-dict", None, 42,
                dict(platform="codex", role="executor", tier="low", family="terra",
                     model_id="terra-v1", models={"terra": "terra-v1", "sol": "sol-v1"}),
                dict(platform="codex", role="executor", tier="low", family="sol",
                     model_id="sol-v1", models={"terra": "terra-v2", "sol": "sol-v1"})]}

        steps_view, views = _guard_module._example_track_views("codex", [], _FakeScan())
        self.assertEqual(steps_view["low"], 0)
        # terra's current id is its last stored id (terra-v2), even
        # though a later sol row's map carries that move and terra's own
        # rows stop at terra-v1: QA02-A1-track-view (r8e0/F-C1b-1) --
        # the one `ladder.track_view` rule `prepare` uses, not the guard
        # copy's last own-family row.
        self.assertEqual(views["low"], (0, {"sol": "sol-v1", "terra": "terra-v2"},
                                        {"sol": ["sol-v1", "sol-v1"],
                                         "terra": ["terra-v1", "terra-v1", "terra-v2"]}))
        tuple_scan = _FakeScan()
        tuple_scan.tracks = {}
        tuple_scan.payloads = {("codex", "low"): ({"terra": "terra-v1"}, {"terra": ["terra-v1"]})}
        steps_view, views = _guard_module._example_track_views("codex", [], tuple_scan)
        self.assertIsNone(steps_view["low"])
        self.assertIsNone(views["low"])
        malformed_run = dict(platform="codex", role="executor", tier="low",
                             models=["terra-v1"], available_steps=[0],
                             policy_version=_guard_module.POLICY_VERSION)
        example = json.loads(_guard_module._example("codex", [("run-x", malformed_run)], _FakeScan()))
        self.assertEqual(example["models"], {"<family>": "<model id>"})

    def test_example_is_never_built_from_an_advisor_launch(self):
        advisor_steps = _steps("claude", None, role="advisor")
        self.engine_.prepare(SESSION, "claude", "advisor", None, MODELS, advisor_steps)
        example = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(example["models"], {"<family>": "<model id>"})
        self.assertNotEqual(example["available_steps"], advisor_steps)
        self.prepare(self.engine_)  # an executor launch after the advisor one
        example = request_from_reason(self.denial(self.claude_payload()))
        self.assertEqual(example["available_steps"], _steps("claude"))

    def test_problem_line_immediately_follows_the_banner(self):
        lines = shown_lines(self, self.denial(self.claude_payload("optimax-run: " + "0" * 32)))
        self.assertEqual(len(lines), 8)
        self.assertEqual(lines[1], "Marker run %s is unknown in model-perf/alice-model-perf.csv; copy the run_id from the "
                                   "prepare output exactly." % ("0" * 32))
        self.assertTrue(lines[6].startswith("Only for a non-implementation helper"))
        self.assertTrue(lines[7].startswith("Stop the guard for this session: "))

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

    @_hostcase.posix_only('a double quote in a directory name is illegal on Windows')
    def test_quoting_survives_hostile_paths(self):
        hostile = self.root.parent / 'we ird "q" $HOME `x` \'s'
        hostile.mkdir()
        self.root = hostile
        self.enable()
        reason = self.denial(self.payload())
        for line in (line for line in reason.splitlines() if (JSON_PREPARE in line or line.endswith(" off"))):
            argv = _hostcase.split(line.replace("Stop the guard for this session: ", ""))
            self.assertEqual(argv[4:10], ["--root", str(hostile), "--user", "alice", "--session", SESSION], line)
            self.assertEqual(argv[3], str(PERFORMANCE))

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

    def test_windows_guard_text_parses_through_the_dialect_helpers(self):
        # Class 2b (R-c): the guard's Windows text from the pure builders, read with the child's dialect set to
        # Windows through the same helpers the child-output tests above use, gives the same argv and line shapes.
        import dispatch_guard
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, SESSION)
        root, scripts, run_id = "C:\\Users\\a b\\proj", "C:\\plug in\\scripts", "0" * 32
        # The scripts path is joined by the host's os.path.join, as the guard joins it (`/` on a POSIX test host).
        base = ["python3", "-I", "-B", os.path.join(scripts, "performance.py"), "--root", root, "--user", "alice",
                "--session", SESSION]
        pending = [(run_id, {"role": "executor", "tier": "low", "platform": "claude", "model_id": "m", "effort": "high"})]
        with patch.object(_hostcase, "child_is_windows", return_value=True):
            deny = dispatch_guard._deny_reason(root, SESSION, scripts, "claude", [holder], [(None, [], [])], windows=True)
            head, request = prepare_argv(self, deny)
            self.assertEqual(head, base + ["prepare", "--json"])
            self.assertEqual(request["platform"], "claude")
            lines = shown_lines(self, deny)
            self.assertEqual(len(lines), 7, deny)
            self.assertEqual(lines[2], "Then put the run_id from its output on its own line in the brief, exactly:")
            self.assertTrue(lines[6].startswith(STOP_PREFIX + "python3 -I -B "), lines[6])
            self.assertEqual(printed_argv(lines[6][len(STOP_PREFIX):]), base + ["off"])
            follow = dispatch_guard._followup_reason(root, SESSION, scripts, "claude", holder, [], ("agent-1", run_id),
                                                     windows=True)
            self.assertEqual(len(shown_lines(self, follow)), 4, follow)
            self.assertEqual(prepare_argv(self, follow)[0], base + ["prepare", "--json"])
            assert_no_stop_command(self, follow)
            stop = dispatch_guard._stop_reason(root, SESSION, scripts, holder, pending, "claude", windows=True, env={})
            assert_printed_argv(self, stop, base + ["--no-helper-id", "abandon", run_id])
            assert_printed_argv(self, stop, ["python3", "-I", "-B", os.path.join(scripts, "receipt.py"), "claude",
                                             "--session-id", SESSION, "--run-id", run_id])
            dash = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, "-dash")
            dashed = dispatch_guard._stop_reason(root, "-dash", scripts, dash, pending, "claude", windows=True, env={})
            assert_adjacent(self, dashed, ["--session=-dash", "--no-helper-id", "abandon"])
            assert_adjacent(self, dashed, ["claude", "--session-id=-dash", "--run-id"])
            assert_no_separate_value(self, dashed, ("--session", "--session-id", "--parent-thread"), "-dash")

    def test_windows_text_uses_double_quotes_and_no_heredoc(self):
        import dispatch_guard
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan)
        judged = [(None, [], [])]
        text = dispatch_guard._deny_reason("C:\\Users\\a b\\proj", "S", "C:\\plug in\\scripts", "claude", [holder],
                                           judged, windows=True)
        self.assertIn('--root "C:\\Users\\a b\\proj" --user "alice" --session "S" prepare --json ', text)
        self.assertIn('python3 -I -B "C:\\plug in\\scripts', text)
        self.assertNotIn("cat >", text)
        self.assertNotIn("request.json", text)
        hostile = dispatch_guard._deny_reason("C:\\100%\\proj", "S", "C:\\x", "claude", [holder], judged, windows=True)
        self.assertIn("--root <project-root>", hostile)
        self.assertIn("prepare --json", hostile)
        # F-P2a-1: a Windows placeholder command stays, with one substitution note explaining it.
        self.assertIn("A path could not be safely quoted for this shell; use the actual paths in your command",
                      hostile)
        self.assertEqual(hostile.count("use the actual paths in your command"), 1, hostile)
        self.assertNotIn("use the actual paths in your command", text)  # safe Windows paths need no note
        hostile_codex = dispatch_guard._deny_reason("C:\\100%\\proj", "S", "C:\\x", "codex", [holder], judged,
                                                  windows=True)
        self.assertIn("--root <project-root>", hostile_codex)
        self.assertIn("prepare --json", hostile_codex)
        self.assertEqual(hostile_codex.count("use the actual paths in your command"), 1, hostile_codex)
        self.assertFalse(hostile_codex.endswith("."))  # Codex deny text still never ends in a period

    def test_windows_path_placeholders_carry_the_substitution_note_on_non_stop_texts(self):
        # F-P2a-1: every non-Stop text that prints a Windows path placeholder (deny branches,
        # follow-up, non-Stop unset) keeps the command and carries the substitution note once;
        # safe paths, POSIX paths and texts printing no command carry no note.
        import dispatch_guard
        note = "A path could not be safely quoted for this shell; use the actual paths in your command"
        rooted = r"C:\100%\proj"
        safe_root = r"C:\proj"
        scripts = r"C:\x"
        unsafe_scripts = r"C:\100%\scripts"
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, "S")
        near_scan = dispatch_guard._Scan()
        near_scan.current = {"enabled": True, "generation": "g" * 32}
        near_scan.launches["a" * 32] = {"session": "S", "platform": "claude", "session_generation": "g" * 32,
                                        "role": "executor", "tier": "low", "model_id": "m", "effort": "high"}
        near_holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", near_scan, "S")
        damaged_scan = dispatch_guard._Scan()
        damaged_scan.current = {"enabled": True, "generation": "g" * 32}
        damaged_scan.flag(7, True)
        damaged_holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", damaged_scan, "S")
        state = {"user_id": "alice", "source": "auto:project", "default": "on"}
        cases = [
            ("damaged", dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [damaged_holder],
                                                    [(None, [], [])], windows=True), "--root <project-root>"),
            ("controller", dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [holder],
                                                       [(("controller",), [], [])], windows=True),
             "--root <project-root>"),
            ("asked", dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [holder],
                                                  [(("asked", "This spawn asks for X.", "model y"), [], [])],
                                                  windows=True), "--root <project-root>"),
            ("near-prepared", dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [near_holder],
                                                          [(("near",), [], [])], windows=True),
             "--root <project-root>"),
            ("nested", dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [holder],
                                                   [(None, [], [])], windows=True, nested=True),
             "--root <project-root>"),
            ("followup-claude", dispatch_guard._followup_reason(rooted, "S", scripts, "claude", holder, [],
                                                                ("agent-1", "0" * 32), windows=True),
             "--root <project-root>"),
            ("followup-codex", dispatch_guard._followup_reason(rooted, "S", scripts, "codex", holder, [],
                                                               ("agent-1", "0" * 32), windows=True),
             "--root <project-root>"),
            ("unset-root", dispatch_guard._unset_reason(rooted, state, "S", scripts, "codex", windows=True),
             "--root <project-root>"),
            ("unset-scripts", dispatch_guard._unset_reason(safe_root, state, "S", unsafe_scripts, "claude",
                                                           windows=True), "<skill scripts dir>/performance.py"),
            ("unset-user", dispatch_guard._unset_reason(safe_root, dict(state, user_id="al%ice"), "S", scripts,
                                                         "claude", windows=True), "--user <user>"),
            ("unset-session", dispatch_guard._unset_reason(safe_root, state, "S%S", scripts, "claude",
                                                           windows=True), "--session <session>"),
        ]
        for label, text, placeholder in cases:
            with self.subTest(case=label):
                self.assertIn(placeholder, text)
                self.assertEqual(text.count(note), 1, text)
        followup_codex = dict((label, text) for label, text, _placeholder in cases)["followup-codex"]
        self.assertFalse(followup_codex.endswith("."), followup_codex)
        safe_deny = dispatch_guard._deny_reason(safe_root, "S", scripts, "claude", [holder], [(None, [], [])],
                                                windows=True)
        self.assertNotIn(note, safe_deny)  # generic prepare/marker placeholders are not path placeholders
        safe_unset = dispatch_guard._unset_reason(safe_root, state, "S", scripts, "codex", windows=True)
        self.assertNotIn(note, safe_unset)
        posix = dispatch_guard._deny_reason("/tmp/100%/proj", "S", "/x", "claude", [holder], [(None, [], [])],
                                            windows=False)
        self.assertIn("/tmp/100%/proj", posix)
        self.assertNotIn(note, posix)
        damaged_nested = dispatch_guard._deny_reason(rooted, "S", scripts, "claude", [damaged_holder],
                                                     [(None, [], [])], windows=True, nested=True)
        self.assertNotIn(note, damaged_nested)  # a helper damaged-ledger text prints no command at all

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

    def test_controller_error_deny_names_only_the_recovery_commands(self):
        lines = self.denial(self.claude_payload("x\noptimax-run: unscored (controller-error)")).splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[1].startswith("controller-error is no longer an escape:"), lines[1])
        commands = re.findall(r"`([^`]+)`", lines[1])
        self.assertEqual(len(commands), 2, lines)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertTrue(commands[0].endswith(" --session %s off" % SESSION), commands)
        self.assertEqual(printed_argv(commands[0])[4:], ["--root", _hostcase.expected_root(self.root), "--user", "alice",
                                                         "--session", SESSION, "off"])
        self.assertEqual(commands[1], commands[0][:-len(" off")] + " doctor")

    def test_controller_error_hint_for_a_nested_helper_never_offers_off(self):
        data = self.claude_payload("x\noptimax-run: unscored (controller-error)")
        data.update(agent_id="agent-lead-1", agent_type="general-purpose")
        reason = self.denial(data)
        self.assertNotIn("Stop the guard", reason)  # a helper never switches the session off
        hint = next(line for line in reason.splitlines() if line.startswith("controller-error is no longer"))
        self.assertTrue(hint.startswith("controller-error is no longer an escape: if the controller fails, stop and "
                                        "report it to your lead, who can run `python3 -I -B "), hint)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertTrue(hint.endswith(" --session %s doctor`" % SESSION), hint)
        self.assertNotIn(" off", hint)
        self.assertEqual([printed_argv(command)[4:] for command in printed_commands(hint)],
                         [["--root", _hostcase.expected_root(self.root), "--user", "alice", "--session", SESSION, "doctor"]])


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
                                           available_steps=_steps("codex"))), encoding="utf-8")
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

    def test_valid_token_does_not_excuse_a_wrong_model(self):
        run = self.prepare_codex(self.engine_)
        name = self.name_for(run)
        reason = self.denial(self.codex_payload(task_name=name, model="sol-test", effort=run["effort"]))
        self.assertIn("model sol-test", reason.splitlines()[1])
        self.assertNotIn(JSON_PREPARE, reason)
        self.assertIn("model: " + run["model_id"], reason)
        self.assertIn("reasoning_effort: " + run["effort"], reason)
        self.assertIn(name, reason)

    def test_valid_token_does_not_excuse_a_wrong_effort(self):
        run = self.prepare_codex(self.engine_)
        name = self.name_for(run)
        reason = self.denial(self.codex_payload(task_name=name, model=run["model_id"], effort="xhigh"))
        self.assertIn("reasoning_effort xhigh", reason)
        self.assertIn("reasoning_effort: " + run["effort"], reason)
        self.assertIn(name, reason)

    def test_normalized_settings_and_unreadable_overrides_allow_with_the_token(self):
        run = self.prepare_codex(self.engine_, tier="high")
        name = self.name_for(run)
        for model, effort in ((" OpenAI/" + run["model_id"].upper() + " ",
                               "Extra-High" if run["effort"] == "xhigh" else run["effort"].upper()),
                              (None, None), (" ", ""), ({"name": "other"}, ["high"]), (1, False)):
            with self.subTest(model=model, effort=effort):
                call = self.codex_payload(task_name=name, model=model, effort=effort, reasoning_effort="max")
                call["model"] = "other"  # the top-level model describes the parent, not the spawn
                self.assertAllowed(call)
        self.denial(self.codex_payload(model=run["model_id"], effort=run["effort"]))
        result = self.engine_.assess(run["run_id"], 5, "a-host-substitution", run["effort"], "effective-1", True)
        self.assertIn("receipt_mismatch", result["exclusions"])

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
        self.assertIn("Name this task " + run["task_name_marker"] + " (pending:", reason)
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
        self.assertIn("Name this task " + second["task_name_marker"] + " (pending:", reason)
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
        lines = shown_lines(self, reason)
        self.assertEqual(len(lines), 6, reason)
        self.assertIn(JSON_PREPARE, lines[1])
        head, request = prepare_argv(self, reason)
        self.assertEqual(head[4:], ["--root", _hostcase.expected_root(self.root), "--user", "alice", "--session", SESSION, "prepare", "--json"])
        self.assertEqual(request["platform"], "codex")
        self.assertEqual(lines[2], "Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare "
                                   "output); Codex hides the brief from hooks.")
        self.assertEqual(lines[3], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[4], "Read-only review and research helpers are documented in the optimax skill")
        self.assertTrue(lines[5].startswith("Stop the guard for this session: "), lines[5])
        self.assertNotIn("optimax-run:", reason)
        self.assertNotIn("unscored", reason)
        self.assertNotIn("controller", reason)

    def test_codex_deny_with_pending_runs_names_the_task_to_use(self):
        run = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertEqual(lines[1], "No usable task_name was supplied for this Codex spawn.")
        self.assertEqual(lines[2], "Name this task ox_%s (pending: executor low, terra-test low)." % run["run_id"][:12])
        self.assertEqual(lines[3], "Read-only review and research helpers are documented in the optimax skill")
        self.assertTrue(lines[4].startswith("Stop the guard for this session: "), lines[4])
        self.assertEqual(len(lines), 5)

    def test_codex_deny_lists_several_pending_runs(self):
        first = self.prepare_codex(self.engine_)
        second = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertTrue(lines[2].startswith("Name this task ox_%s (pending:" % first["run_id"][:12]), lines[2])
        self.assertTrue(lines[3].startswith("Or ox_%s (pending:" % second["run_id"][:12]), lines[3])

    def test_codex_deny_counts_pending_runs_not_named(self):
        runs = [self.prepare_codex(self.engine_) for _ in range(6)]
        reason = self.denial(self.codex_payload(task_name="goodbye"))
        lines = reason.splitlines()
        self.assertTrue(lines[2].startswith("Name this task ox_%s (pending:" % runs[0]["run_id"][:12]), lines[2])
        self.assertTrue(lines[5].startswith("Or ox_%s (pending:" % runs[3]["run_id"][:12]), lines[5])
        self.assertEqual(lines[6], "(2 more pending; `status` lists every pending run's task_name_marker.)", reason)
        self.assertEqual(lines[7], "Read-only review and research helpers are documented in the optimax skill", reason)
        self.assertNotIn("ox_%s" % runs[4]["run_id"][:12], reason)
        self.assertNotIn("ox_%s" % runs[5]["run_id"][:12], reason)

    def test_codex_deny_with_problem_line_has_no_brief_marker_text(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run)))
        lines = shown_lines(self, reason)
        self.assertEqual(len(lines), 7, reason)
        self.assertIn("Marker run %s is already assessed; prepare a new run." % run["run_id"][:12], lines)
        self.assertNotIn("optimax-run:", reason)

    def test_request_example_uses_same_role_launch_and_placeholders(self):
        placeholder = request_from_reason(self.denial(self.codex_payload()))
        self.assertEqual((placeholder["platform"], placeholder["role"], placeholder["tier"]),
                         ("codex", "executor", "<low|medium|high|design>"))
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        filled = request_from_reason(self.denial(self.codex_payload()))
        self.assertEqual((filled["platform"], filled["models"], filled["available_steps"]),
                         ("codex", CODEX_MODELS, _steps("codex")))

    def test_example_from_a_codex_design_only_run_offers_no_ordinary_tier(self):
        # r4emx/F-C1-3: a Codex design run's models (astra, sol) cannot fill an ordinary
        # tier, whose ladder needs terra, so the guard's printed example must not offer
        # low alongside them. Filling the example as printed (design) must prepare;
        # filling it with low and ordinary steps must not be invited by the placeholder.
        design_models = {"astra": "astra-test", "sol": "sol-test"}
        run = self.engine_.prepare(SESSION, "codex", "executor", "design", design_models, [0, 1, 2])
        self.assess(run, self.engine_)
        example = request_from_reason(self.denial(self.codex_payload(task_name=self.name_for(run))))
        self.assertEqual(example["models"], design_models)
        self.assertEqual(example["available_steps"], "<ladder step indices available>")
        offered = example["tier"].strip("<>").split("|")
        if "low" in offered:
            filled = dict(example, tier="low", available_steps=[0, 1, 2, 3, 4, 5])
            prepared = self.engine_.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                             filled["models"], filled["available_steps"])
            self.assertEqual(prepared["tier"], "low")
        self.assertEqual(example["tier"], "<design>")
        filled = dict(example, tier="design", available_steps=[0, 1, 2])
        prepared = self.engine_.prepare(SESSION, filled["platform"], "executor", filled["tier"],
                                         filled["models"], filled["available_steps"])
        self.assertEqual(prepared["tier"], "design")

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
                     "ox_unscored_review_2_extra", "ox_unscored_research_" + "a" * 48,
                     # the documented label: 1 to 64 letters, digits, `_` or `-`
                     "ox_unscored_review_tests-x", "ox_unscored_review_a-b", "ox_unscored_research_Tests",
                     "ox_unscored_review_Fix", "ox_unscored_review_" + "a" * 49, "ox_unscored_research_" + "A-" * 32,
                     "/root/ox_unscored_review_Pass-2"):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))
        for name in ("ox_unscored_researcher", "my_ox_unscored_review_fix_bug", "ox_unscored_controller_errorXYZ",
                     "ox_unscored_controller_error", "ox_unscored_controller_error_2", "xox_unscored_review",
                     "ox_unscored_reviewer", "worker-ox_unscored_review", "ox_unscored_review\nx",
                     "refactor_everything_ox_unscored_research_edit_all_files",
                     "ox_unscored_review_" + "a" * 65, "ox_unscored_research_" + "a" * 65, "ox_unscored_review_a.b",
                     "ox_unscored_review_a b", "ox_unscored_review_é", "ox_unscored_review-", "ox_unscored_review-tests",
                     "ox_unscored_native", "ox_unscored", "ox_unscored_",
                     "ox_unscored_review/x", "OX_UNSCORED_REVIEW", "ox_unscored_misc"):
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
        models = dict(CODEX_MODELS, terra=data["tool_input"]["model"])
        run = engine.prepare(data["session_id"], "codex", "executor", "low", models, _steps("codex"))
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
        self.assertIn("Name this task " + self.codex_run["task_name_marker"] + " (pending:", reason)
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
                self.assertIn("Optimax guard active (0.7.6)", reason)
                self.assertIn("expected", reason)
                self.assertIn("self-test", reason)
                self.assertNotIn("prepare", reason)
                self.assertLessEqual(len(reason.splitlines()), 3)

    @_hostcase.posix_only('a newline in a directory name is illegal on Windows')
    def test_selftest_names_the_running_side_install_not_the_environment(self):
        folder = self.root.parent / "side install\nwith tab\t"
        shutil.copytree(SCRIPTS, folder)
        script = folder / GUARD.name
        data = self.codex_payload(task_name="ox_guard_selftest")
        done = subprocess.run([sys.executable, "-I", "-B", str(script)], input=json.dumps(data),
                              capture_output=True, text=True, env=dict(self.env, CLAUDE_PLUGIN_ROOT="/wrong/install"))
        self.assertEqual(done.returncode, 0, done.stderr)
        reason = json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertTrue(reason.startswith("Optimax guard active (0.7.6)"), reason)
        self.assertIn(str(script).replace("\n", r"\n").replace("\t", r"\t"), reason)
        self.assertNotIn("/wrong/install", reason)
        self.assertNotIn("\n", reason)
        self.assertNotIn("\t", reason)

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
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user bob", reason)
        assert_adjacent(self, reason, ["--user", "bob", "--session", SESSION])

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
        head, _request = prepare_argv(self, reason)
        self.assertIn("--user", head)
        used = head[head.index("--user") + 1]
        self.assertIn(used, ("alice", "bob"), reason)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertEqual(used == "alice", "--user alice" in reason, reason)
        other = "bob" if used == "alice" else "alice"
        self.assertIn("%s-model-perf.csv" % other, reason)
        self.assertIn("%s-model-perf.csv" % used, reason)
        self.assertEqual(len([line for line in reason.splitlines() if "also recorded" in line.lower()]), 1, reason)

    def test_single_holder_deny_has_no_other_ledger_line(self):
        self.enable()
        self.assertNotIn("also recorded", self.denial(self.payload(), env=self.env_without_user()).lower())

    def test_printed_commands_use_the_ledgers_row_one_user_not_the_requested_path_case(self):
        # F-PXa-1: on a case-insensitive volume a path built from another spelling of the user id
        # (here "Alice") opens the "alice" ledger, so the printed --user must be row 1's owner.
        import dispatch_guard

        self.write_ledger("alice", [self.session_entry()])
        scan = dispatch_guard._scan(self.ledger("alice").read_text(encoding="utf-8"), SESSION, ())
        holder = dispatch_guard._Holder(str(self.ledger("Alice")), scan, SESSION)
        judged = [(None, [], [])]
        pending = [("0" * 32, {"role": "executor", "tier": "low", "platform": "claude",
                               "model_id": "model", "effort": "high"})]
        texts = {
            "deny": dispatch_guard._deny_reason(str(self.root), SESSION, str(SCRIPTS), "claude",
                                                 [holder], judged, windows=False),
            "followup": dispatch_guard._followup_reason(str(self.root), SESSION, str(SCRIPTS), "claude",
                                                         holder, [], ("agent-1", "0" * 32), windows=False),
            "stop": dispatch_guard._stop_reason(str(self.root), SESSION, str(SCRIPTS), holder, pending,
                                                 "claude", windows=False, env={}),
        }
        for label, text in texts.items():
            with self.subTest(text=label):
                self.assertIn("--user alice", text, text)
                self.assertNotIn("--user Alice", text, text)

    def test_a_dotted_device_name_ledger_from_0_7_5_does_not_block_a_dispatch(self):
        # A 0.7.5 ledger for a dotted device id (`con.smith-model-perf.csv`) names a device on Windows,
        # so the controller refuses that id and a deny built from it could never be acted on; like
        # activation and the controller scan, the guard must not consider the ledger. A bare device
        # word is different: `aux-model-perf.csv` is not a device and the controller accepts `aux`.
        if os.name == "nt":
            self.skipTest("Windows reserves a dotted device stem, so no such ledger file can be created")
        self.write_ledger("con.smith", [self.session_entry(enabled=True)])
        self.assertAllowed(self.payload(), env=self.env_without_user())

    def test_a_dotted_device_name_ledger_with_a_pending_run_does_not_block_a_stop(self):
        if os.name == "nt":
            self.skipTest("Windows reserves a dotted device stem, so no such ledger file can be created")
        run_id = "ab" * 16
        self.write_ledger("con.smith", [self.session_entry(enabled=True),
                                        ("launch", dict(session=SESSION, session_generation="g" * 32, platform="claude",
                                                        role="executor", tier="low", model_id="m", effort="high"), run_id)])
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop",
                "stop_hook_active": False, "permission_mode": "auto",
                "transcript_path": "/home/x/.claude/projects/p/%s.jsonl" % SESSION}
        self.assertAllowed(stop, env=self.env_without_user())

    def test_a_bare_device_word_ledger_blocks_an_unmarked_dispatch(self):
        # r2sl/F-C1-1: the controller accepts a bare device word (`aux-model-perf.csv` is not a
        # device), so an on session under it must be guarded like any other: an unmarked dispatch
        # is denied and the denial names that ledger's user.
        self.write_ledger("aux", [self.session_entry(enabled=True)])
        reason = self.denial(self.payload(), env=self.env_without_user())
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user aux", reason, reason)
        assert_adjacent(self, reason, ["--user", "aux", "--session", SESSION])

    def test_a_bare_device_word_ledger_with_a_pending_run_blocks_a_stop(self):
        engine = self.engine("aux")
        engine.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(engine)
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop",
                "stop_hook_active": False, "permission_mode": "auto",
                "transcript_path": "/home/x/.claude/projects/p/%s.jsonl" % SESSION}
        result = self.run_guard(stop, env=self.env_without_user())
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stderr)
        self.assertTrue(result.stdout.strip(), "expected a Stop block for the aux ledger's pending run")
        output = json.loads(result.stdout)
        self.assertEqual(output["decision"], "block")
        self.assertIn(run["run_id"], output["reason"])
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user aux", output["reason"], output["reason"])
        assert_adjacent(self, output["reason"], ["--user", "aux", "--session", SESSION, "--no-helper-id", "abandon",
                                                 run["run_id"]])

    def test_device_name_ledgers_are_not_candidates_but_safe_lookalikes_are(self):
        import dispatch_guard

        directory = self.root / "model-perf"
        directory.mkdir(exist_ok=True)
        # A dotted device stem cannot be created on Windows (the OS reserves it), so only the
        # dotted forms carry the check there; everywhere a bare device word (`aux-model-perf.csv`)
        # is not a device and its ledger is a candidate like any other.
        bad = () if os.name == "nt" else ("con.smith", "CON.x")
        good = ("alice", "aux", "con", "auxiliary", "console.x", "alice.con", "com10", "a.com1")
        for user in bad + good:
            (directory / (user + "-model-perf.csv")).touch()
        try:
            paths = [path for path, _ in dispatch_guard._ledger_paths(str(self.root), [])]
            for user in bad:
                with self.subTest(user=user):
                    self.assertNotIn(str(directory / (user + "-model-perf.csv")), paths)
            for user in good:
                with self.subTest(user=user):
                    self.assertIn(str(directory / (user + "-model-perf.csv")), paths)
        finally:
            for user in bad + good:
                (directory / (user + "-model-perf.csv")).unlink(missing_ok=True)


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
        self.assertIn(_hostcase.quote(str(other)), reason)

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
        _hostcase.require_posix_shell(self)
        import identity
        marker = self.root.parent / "git-ran"
        fake = self.root.parent / "bin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\n/usr/bin/touch %s\nprintf 'someone\\n'\n" % shlex.quote(str(marker)), encoding="utf-8")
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
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user alpha", reason)
        assert_adjacent(self, reason, ["--user", "alpha", "--session", SESSION])
        self.assertIn("Session also recorded in zeta-model-perf.csv; this stop is from alpha-model-perf.csv.", reason)

    def test_a_detected_gh_id_is_scanned_first_but_does_not_hide_the_other_holder(self):
        self.two_holders()
        self.gh_user("zeta")
        reason = self.denial(self.payload())
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user zeta", reason)
        assert_adjacent(self, reason, ["--user", "zeta", "--session", SESSION])
        self.assertIn("Session also recorded in alpha-model-perf.csv; this stop is from zeta-model-perf.csv.", reason)

    def test_the_pinned_ledger_is_selected_among_several_holders(self):
        import activation
        self.two_holders()
        self.gh_user("alpha")
        activation.write_pin(self.root, "zeta")
        reason = self.denial(self.payload())
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user zeta", reason)
        assert_adjacent(self, reason, ["--user", "zeta", "--session", SESSION])
        self.assertNotIn("Session also recorded", reason)

    def test_the_environment_user_still_outranks_the_pin(self):
        import activation
        self.two_holders()
        activation.write_pin(self.root, "zeta")
        reason = self.denial(self.payload(), env=dict(self.env, OPTIMAX_USER="alpha"))
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user alpha", reason)
        assert_adjacent(self, reason, ["--user", "alpha", "--session", SESSION])
        self.assertNotIn("Session also recorded", reason)

    def test_reserved_ids_never_select_a_ledger_or_use_the_scan_budget(self):
        import dispatch_guard
        from unittest.mock import patch
        from _legacy_holder import write_legacy_holder

        def write_old(user, enabled, stamp):
            path = write_legacy_holder(self.root, user, SESSION, enabled=enabled)
            os.utime(path, (stamp, stamp))

        write_old("alice", True, 1_700_000_000)
        for user in ("auto", "AUTO", "Auto"):
            with self.subTest(user=user):
                write_old(user, False, 1_800_000_000)
                try:
                    with patch.object(dispatch_guard, "_SCAN_FILES", 1):
                        try:
                            reason = dispatch_guard._decide(self.payload(), dict(self.env, OPTIMAX_USER=user))
                        except dispatch_guard._Allow:
                            self.fail("The reserved id hid the enabled holder")
                    if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
                        self.assertIn("--user alice", reason)
                    assert_adjacent(self, reason, ["--user", "alice", "--session", SESSION])
                    self.assertNotIn("Session also recorded", reason)
                finally:
                    self.ledger(user).unlink()

    def test_legacy_reserved_pin_or_saved_default_never_names_the_guard_ledger(self):
        import activation
        from unittest.mock import patch
        self.two_holders()
        self.write_ledger("AUTO", [self.session_entry(enabled=False)])
        activation.write_pin(self.root, "zeta")
        pin = self.root / ".optimax" / activation.PROJECT_PIN
        record = json.loads(pin.read_text(encoding="utf-8"))
        record["user_id"] = "AUTO"
        pin.write_text(json.dumps(record), encoding="utf-8")
        reason = self.denial(self.payload())
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn("--user alpha", reason)
        assert_adjacent(self, reason, ["--user", "alpha", "--session", SESSION])
        self.assertNotIn("AUTO-model-perf.csv", self.denial(self.payload()))
        with patch.object(activation, "resolve", return_value=dict(default="on", user_id="AUTO", source="auto:project")):
            import dispatch_guard
            with self.assertRaises(dispatch_guard._Allow):
                dispatch_guard._unset_default([str(self.root)], self.env, activation)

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
        argv = [_hostcase.split(line) for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
        self.assertEqual([item[-1] for item in argv], ["doctor", "off"], reason)
        for item in argv:
            self.assertEqual(item[:4], ["python3", "-I", "-B", str(PERFORMANCE)])
            self.assertEqual(item[4:10], ["--root", _hostcase.expected_root(self.root), "--user", "alice", "--session", session])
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

    def test_row_without_a_generation_never_hides_the_session(self):
        # A session row with a bool `enabled` but no string `generation` is damage (the controller refuses it), not
        # the current state: the last parseable state (on) stands, so a marker-less dispatch is still denied.
        for label, data in (("no generation", {"session": SESSION, "enabled": False}),
                            ("generation not a string", {"session": SESSION, "enabled": False, "generation": 5})):
            with self.subTest(label=label):
                before = self.ledger().read_bytes()
                self.append_csv([("session", data, "")])
                self.recovery(self.payload())
                self.ledger().write_bytes(before)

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
        _symlink_or_skip(self, link, self.root, True)
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        data = json.loads(rows[1][-1])
        rows[1][-1] = json.dumps(dict(data, root=str(link)), sort_keys=True)
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)
        reason = self.denial(self.payload())
        self.assertIn("--root %s " % _hostcase.quote(_hostcase.expected_root(link)), reason)
        if _hostcase.expected_root(link) != _hostcase.expected_root(self.root):
            self.assertNotIn(_hostcase.quote(_hostcase.expected_root(self.root)), reason)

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
        self.assertIn("--root %s " % _hostcase.quote(_hostcase.expected_root(self.root)), reason)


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
                    argv = [_hostcase.split(line) for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
                    self.assertEqual([item[-1] for item in argv], ["doctor", "off"], reason)
                    for item in argv:
                        self.assertEqual(item[:4], ["python3", "-I", "-B", str(PERFORMANCE)])
                        self.assertEqual(item[4:8], ["--root", _hostcase.expected_root(self.root), "--user", "shafqat-rt076a"])
                        self.assertEqual(item[8:10], ["--session", session])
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


class OverCapStdinTests(GuardCase):
    """A payload above the stdin cap is denied (fail closed) unless OPTIMAX_GUARD=0 turns the guard off."""

    CAP = 4096

    def setUp(self):
        super().setUp()
        self.enable()

    def main_in_process(self, raw, env):
        """Run dispatch_guard.main() on `raw` as stdin with the cap lowered to CAP; returns (exit code, stdout)."""
        import dispatch_guard
        import functools
        from unittest import mock
        path = Path(self.temp.name) / "stdin.json"
        path.write_bytes(raw)
        out = io.StringIO()
        with open(str(path), "rb") as handle:

            class Stdin(object):
                def fileno(self):
                    return handle.fileno()

            narrow = functools.partial(dispatch_guard._read_stdin, limit=self.CAP)
            with mock.patch.object(dispatch_guard.sys, "stdin", Stdin()), \
                    mock.patch.object(dispatch_guard.sys, "stdout", out), \
                    mock.patch.object(dispatch_guard, "_read_stdin", narrow), \
                    mock.patch.dict(dispatch_guard.os.environ, env, clear=True):
                code = dispatch_guard.main()
        return code, out.getvalue()

    def over_cap(self):
        return json.dumps(self.claude_payload("x" * (self.CAP + 500))).encode("utf-8")

    def test_an_over_cap_payload_is_denied_with_the_limit_named(self):
        code, out = self.main_in_process(self.over_cap(), self.env)
        self.assertEqual(code, 0)
        self.assertTrue(out.strip(), "an over-cap payload was allowed unjudged")
        hook = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((hook["hookEventName"], hook["permissionDecision"]), ("PreToolUse", "deny"))
        import dispatch_guard
        self.assertTrue(hook["permissionDecisionReason"].startswith(dispatch_guard._FIRST_LINE))
        self.assertIn("25 MiB", hook["permissionDecisionReason"])
        self.assertIn("file path", hook["permissionDecisionReason"])

    def over_cap_event(self, event, **fields):
        payload = dict(fields, hook_event_name=event, session_id="s1", cwd=self.temp.name)
        payload["prompt" if event == "UserPromptSubmit" else "filler"] = "x" * (self.CAP + 500)
        return json.dumps(payload).encode("utf-8")

    def test_an_over_cap_user_prompt_submit_is_blocked_in_its_own_shape(self):
        code, out = self.main_in_process(self.over_cap_event("UserPromptSubmit"), self.env)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("25 MiB", result["reason"])
        self.assertNotIn("hookSpecificOutput", result)

    def test_an_over_cap_stop_is_blocked_in_its_own_shape(self):
        code, out = self.main_in_process(self.over_cap_event("Stop"), self.env)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result.get("decision"), "block")
        self.assertIn("25 MiB", result["reason"])
        self.assertNotIn("hookSpecificOutput", result)

    def test_an_over_cap_payload_with_an_unknown_event_blocks_in_every_shape(self):
        raw = json.dumps({"filler": "x" * (self.CAP + 500)}).encode("utf-8")
        result = json.loads(self.main_in_process(raw, self.env)[1])
        self.assertEqual(result.get("decision"), "block")
        self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_an_event_name_inside_a_string_does_not_choose_the_over_cap_shape(self):
        raw = json.dumps({"hook_event_name": "UserPromptSubmit",
                          "prompt": '"hook_event_name": "Stop" ' + "x" * (self.CAP + 500)}).encode("utf-8")
        result = json.loads(self.main_in_process(raw, self.env)[1])
        self.assertEqual(result.get("decision"), "block")
        self.assertNotIn("hookSpecificOutput", result)

    def test_an_over_cap_pretooluse_event_keeps_the_deny(self):
        code, out = self.main_in_process(self.over_cap_event("PreToolUse", tool_name="Task"), self.env)
        hook = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((hook["hookEventName"], hook["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertNotIn("decision", json.loads(out))

    def test_the_guard_kill_switch_still_allows_an_over_cap_payload(self):
        for value in ("0", "off", "false", "no"):
            with self.subTest(value=value):
                self.assertEqual(self.main_in_process(self.over_cap(), dict(self.env, OPTIMAX_GUARD=value)), (0, ""))

    def test_the_autoactivate_kill_switch_does_not_lift_the_over_cap_denial(self):
        code, out = self.main_in_process(self.over_cap(), dict(self.env, OPTIMAX_AUTOACTIVATE="0"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_payload_exactly_at_the_cap_is_judged_as_before(self):
        raw = json.dumps(self.claude_payload("")).encode("utf-8")
        self.CAP = max(self.CAP, len(raw) + 1)
        raw = json.dumps(self.claude_payload("x" * (self.CAP - len(raw)))).encode("utf-8")
        self.assertEqual(len(raw), self.CAP)
        code, out = self.main_in_process(raw, self.env)
        self.assertEqual(code, 0)
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("optimax-run", reason)  # the ordinary no-marker deny
        self.assertNotIn("25 MiB", reason)
        # and a payload that is not over the cap but is cut off still fails open
        self.assertEqual(self.main_in_process(raw[:100], self.env), (0, ""))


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
        run = self.prepare(self.engine_, marked["session_id"])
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
        lines = shown_lines(self, reason)
        self.assertEqual(lines[1], "Helper %s finished run %s and it is assessed. New or fix work is a new prepared "
                                   "dispatch:" % (AGENT_ID, run["run_id"]))
        self.assertTrue(lines[2].startswith("python3 -I -B ") and JSON_PREPARE in lines[2], lines[2])
        self.assertEqual(request_from_reason(reason)["platform"], "claude")
        self.assertEqual(lines[3], "Give the new helper the files and the previous report. If the user asked for the same "
                                   "helper, tell them Optimax scores each piece of work separately.")
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertNotIn(" --session %s off" % SESSION, reason)
        assert_no_stop_command(self, reason)
        self.assertEqual(len(lines), 4, reason)
        self.assertNotIn("optimax-run:", reason)  # no marker escape: a follow-up is never unscored
        self.assertNotIn("unscored", reason)

    def test_real_sendmessage_to_an_abandoned_agent_is_denied(self):
        (self.root / ".git").mkdir()  # keep CLI root discovery inside this fixture
        run = self.prepare(self.engine_)
        closed = subprocess.run([sys.executable, "-I", "-B", str(PERFORMANCE), "--root", str(self.root),
                                 "--session", SESSION, "abandon", run["run_id"], "--agent-id", AGENT_ID],
                                capture_output=True, text=True, env=self.env, timeout=30)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        reason = self.denial(self.claude_followup())
        self.assertIn("abandoned", reason.splitlines()[1])
        self.assertIn("Give the new helper the files and the previous report.", reason)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertNotIn(" --session %s off" % SESSION, reason)
        assert_no_stop_command(self, reason)
        recipient_only = self.claude_followup()
        del recipient_only["tool_input"]["to"]
        self.assertIn("abandoned", self.denial(recipient_only).splitlines()[1])
        self.assertAllowed(self.claude_followup(to="a" + "0" * 16))
        self.assertAllowed(self.claude_followup(agent_id="lead-1", agent_type="general-purpose"))

    def test_recipient_alone_also_names_the_target(self):
        self.assessed_claude_run()
        data = self.claude_followup()
        del data["tool_input"]["to"]
        self.denial(data)

    def test_abandoned_agent_id_is_scoped_to_the_launch_session_and_host(self):
        other = self.enable("sess-other")
        run = self.prepare(other, session="sess-other")
        other.abandon(run["run_id"], agent_id=AGENT_ID)
        self.assertAllowed(self.claude_followup())
        codex = self.enable_codex()
        run = self.prepare_codex(codex)
        self.assess(run, codex, AGENT_ID)
        self.assertAllowed(self.claude_followup())

    def test_legacy_abandon_has_no_agent_target(self):
        run = self.prepare(self.engine_)
        self.engine_.abandon(run["run_id"], no_helper_id=True)
        self.assertAllowed(self.claude_followup())
        self.assertAllowed(self.claude_followup(to="abandoned-" + run["run_id"]))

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
    def test_codex_followup_ignores_assessed_claude_reservation(self):
        run = self.assessed_claude_run()
        target = "/root/ox_" + run["run_id"][:12]
        self.assertAllowed(self.codex_followup(target, tool="followup_task"))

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
                    self.assertIn(JSON_PREPARE, reason)
                    self.assertEqual(request_from_reason(reason)["platform"], "codex")

    def test_followup_to_an_abandoned_run_says_abandoned_not_assessed(self):
        # RT-C1-codex-3: `abandon` closes a run with an assessment row, but its helper never finished or was scored.
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.engine_.abandon(run["run_id"])
        reason = self.denial(self.codex_followup(run["task_name_marker"], tool="followup_task"))
        self.assertIn(run["run_id"], reason)
        self.assertIn("abandoned", reason.splitlines()[1])
        self.assertNotIn("is assessed", reason)
        self.assertIn(JSON_PREPARE, reason)
        done = self.prepare_codex(self.engine_)
        self.assess(done, self.engine_, "thread-2")
        reason = self.denial(self.codex_followup(done["task_name_marker"], tool="followup_task"))
        self.assertIn("and it is assessed.", reason)
        self.assertNotIn("abandoned", reason)

    def test_abandoned_substring_in_an_assessed_codex_receipt_is_not_a_sentinel(self):
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_, "abandoned-" + run["run_id"] + "-other")
        reason = self.denial(self.codex_followup(run["task_name_marker"]))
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
        lines = shown_lines(self, reason)
        self.assertEqual(lines[1], "You are a helper inside an Optimax session. Use the `optimax-run:` line (Codex: task "
                                   "name) your lead gave you for this sub-helper, or prepare one:")
        self.assertTrue(lines[2].startswith("python3 -I -B ") and JSON_PREPARE in lines[2], lines[2])
        self.assertEqual(request_from_reason(reason)["platform"], "claude")
        self.assertEqual(lines[3], "If you cannot run it, stop and report that to your lead.")
        self.assertTrue(lines[4].startswith("Read-only research:"), lines[4])
        self.assertIn("optimax-run: unscored (review|research)", lines[4])
        self.assertEqual(len(lines), 5, reason)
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
        models = dict(CODEX_MODELS, terra=fixture["tool_input"]["model"])
        run = engine.prepare(lead, "codex", "executor", "low", models, _steps("codex"))
        fixture["tool_input"]["task_name"] = run["task_name_marker"]
        self.assertAllowed(fixture)
        # A run reserved under the root's session counts as well.
        root_run = engine.prepare(fixture["session_id"], "codex", "executor", "low", models, _steps("codex"))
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
        models = dict(CODEX_MODELS, terra=fixture["tool_input"]["model"])
        run = engine.prepare(lead, "codex", "executor", "low", models, _steps("codex"))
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
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            base = "python3 -I -B {} --root {} --user alice --session {}".format(
                _hostcase.quote(str(PERFORMANCE)), _hostcase.quote(_hostcase.expected_root(self.root)), SESSION)
            self.assertIn(base + " --no-helper-id abandon " + run["run_id"], lines)
            self.assertIn("python3 -I -B {} claude --session-id {} --run-id {}".format(
                _hostcase.quote(str(SCRIPTS / "receipt.py")), SESSION, run["run_id"]), lines)
        assert_printed_argv(self, reason, ["python3", "-I", "-B", str(PERFORMANCE), "--root", _hostcase.expected_root(self.root),
                                           "--user", "alice", "--session", SESSION, "--no-helper-id", "abandon",
                                           run["run_id"]])
        assert_printed_argv(self, reason, ["python3", "-I", "-B", str(SCRIPTS / "receipt.py"), "claude", "--session-id",
                                           SESSION, "--run-id", run["run_id"]])
        self.assertIn("assess --json", reason)
        self.assertNotIn("<<", reason)
        self.assertNotRegex(reason.replace("<project-root>", ""), r"<[^>]+>")
        self.assertNotIn("hookSpecificOutput", reason)

    def test_pasted_stop_commands_work_for_multiple_runs_on_both_hosts(self):
        from test_receipt import CHILD_A, CHILD_A_REL, LIVE_AGENT, LIVE_AGENT_REL, NESTED_LEAD, read_records, write_records

        self.root = self.root.with_name("project with spaces")
        self.root.mkdir()
        scripts = self.root.parent / "scripts with spaces"
        shutil.copytree(SCRIPTS, scripts)
        env = dict(self.env, CLAUDE_CONFIG_DIR=str(self.home / "claude config"),
                   CODEX_HOME=str(self.home / "codex config"))
        fixture = ROOT / "tests/fixtures/receipt"
        for host, nested in (("claude", False), ("codex", False), ("codex", True)):
            with self.subTest(host=host, nested=nested):
                parent = "session-" + host + ("-nested" if nested else "")
                enable, prepare = ((self.enable, self.prepare) if host == "claude" else
                                   (self.enable_codex, self.prepare_codex))
                engine = enable(parent)
                runs = [prepare(engine, parent) for _ in range(2)]
                expected = []
                for i, run in enumerate(runs):
                    run_id = run["run_id"]
                    if host == "claude":
                        expected.append(LIVE_AGENT + str(i))
                        path = Path(env["CLAUDE_CONFIG_DIR"]) / "projects/p" / parent / "subagents" / (
                            "agent-" + expected[-1] + ".jsonl")
                        records = read_records(fixture / "claude/projects" / (LIVE_AGENT_REL + ".jsonl"))
                        records[0]["message"]["content"] = "optimax-run: " + run_id
                        for record in records:
                            if record.get("agentId") == LIVE_AGENT:
                                record["agentId"] = expected[-1]
                    else:
                        expected.append(CHILD_A + str(i))
                        path = Path(env["CODEX_HOME"]) / "sessions" / CHILD_A_REL.replace(CHILD_A, expected[-1])
                        records = read_records(fixture / "codex/sessions" / CHILD_A_REL)
                        meta = records[0]["payload"]
                        spawn = meta["source"]["subagent"]["thread_spawn"]
                        direct_parent = NESTED_LEAD if nested else parent
                        name = ("/root/lead/" if nested else "/root/") + run["task_name_marker"] + "_label"
                        if nested:
                            dispatch = self.fixture("codex-nested-token-worker", session_id=parent, agent_id=direct_parent)
                            dispatch["tool_input"].update(task_name=name, model=run["model_id"], reasoning_effort=run["effort"])
                            self.assertAllowed(dispatch, env=env)
                        meta.update(id=expected[-1], session_id=parent, parent_thread_id=direct_parent, agent_path=name)
                        spawn.update(parent_thread_id=direct_parent, agent_path=name)
                        self.set_launch_time(run_id, "2026-12-03T00:00:00+00:00")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    write_records(path, records)
                payload = self.stop(session=parent) if host == "claude" else self.fixture("codex-stop", session_id=parent)
                result = subprocess.run([sys.executable, "-I", "-B", str(scripts / GUARD.name)],
                                        input=json.dumps(payload), text=True, capture_output=True, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                reason = json.loads(result.stdout)["reason"]
                commands = [_hostcase.split(line) for line in reason.splitlines() if line.startswith("python3 ")]
                self.assertNotIn("<<", reason)
                self.assertNotRegex(reason.replace("<project-root>", ""), r"<[^>]+>")
                self.assertEqual(sum(Path(words[3]).name == "receipt.py" for words in commands), len(runs))
                found = []
                for words in commands:
                    self.assertEqual(Path(words[3]).parent, scripts)
                    if Path(words[3]).name == "receipt.py" and host == "codex":
                        words += ["--now", "2026-12-04T00:00:00Z"]  # freeze the receipt scanning window
                    words[0] = sys.executable
                    done = subprocess.run(words, capture_output=True, text=True, env=env, timeout=10)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    if Path(words[3]).name == "receipt.py":
                        found.append(json.loads(done.stdout)["execution_id"])
                self.assertEqual(found, expected)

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

    def test_stop_chain_reminds_compactly_until_a_finished_run_is_abandoned(self):
        run = self.prepare(self.engine_)
        first = self.block(self.stop())
        self.assertIn(run["run_id"], first)
        self.assertAllowed(self.stop(stop_hook_active=True))
        reminder = self.block(self.stop())
        self.assertEqual(reminder, first)  # no remembered state; this is a new chain
        self.assertLessEqual(len(reminder.splitlines()), 10, reminder)
        self.assertIn("including when the user declines scoring", reminder)
        self.assertIn("does not cancel a live helper", reminder)
        self.engine_.abandon(run["run_id"], agent_id="a123", reason="User declined scoring")
        self.assertAllowed(self.stop())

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
        self.engine_.abandon(current["run_id"], no_helper_id=True)
        self.assertAllowed(self.stop())

    def test_at_most_four_runs_are_listed(self):
        # fh/F-P2a-3: the end-to-end form of this test went through the checkout's SCRIPTS
        # path and a temp-dir root, so whether _stop_commands trimmed the text to the
        # 3000-character budget depended on both path lengths: at long paths the last
        # listed run's lines were dropped and only three runs were listed. Call
        # _stop_reason directly with fixed short paths, as the budget tests below do,
        # so the four-listed contract is checked at the same lengths on every host.
        # The assertions keep their substance: count at index 1, four listed runs,
        # "2 more", within the character and line budgets.
        import dispatch_guard
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g1", "session": SESSION}
        holder = dispatch_guard._Holder("/p/project/model-perf/alice-model-perf.csv", scan, SESSION)
        pending = []
        for index in range(6):
            run_id = "%032x" % (index + 1)
            pending.append((run_id, {"session": SESSION, "session_generation": "g1", "platform": "claude",
                                     "role": "executor", "tier": "low", "model_id": "sonnet-test",
                                     "effort": "high"}))
            scan.launched[run_id] = "2026-12-01T10:20:30.123456+00:00"
        reason = dispatch_guard._stop_reason("/p/project", SESSION, "/x/scripts", holder, pending, "claude",
                                             windows=False, env={})
        self.assertEqual(reason.splitlines()[1], "6 helper runs of this session are prepared but not assessed:")
        listed = [run_id for run_id, _data in pending if "run %s (" % run_id in reason]
        self.assertEqual(len(listed), 4)
        self.assertIn("2 more", reason)
        self.assertLessEqual(len(reason), 3000, reason)
        self.assertLessEqual(len(reason.splitlines()), 22, reason)

    def test_stop_reason_stays_within_3000_with_long_paths_and_model_ids(self):
        # AV4: the Stop tests assert a 3000-character budget, but four pending runs with long
        # paths, a 128-character session id and long model ids used to exceed it and lose
        # abandon commands. The cap is enforced in _stop_commands: whole lines are dropped
        # last-run-first (the count line, assess guidance and the closing line survive), and
        # the text says how many lines were left out.
        import dispatch_guard
        session = "s" * 128
        user = "u" * 128
        long_root = "/p/" + "r" * 200
        long_model = "m" * 120
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        scan.launched = {}
        holder = dispatch_guard._Holder("/x/model-perf/" + user + "-model-perf.csv", scan, session)
        pending = [("0" * 31 + str(index),
                    {"role": "executor", "tier": "low", "model_id": long_model, "effort": "high",
                     "platform": "claude"}) for index in range(4)]
        text = dispatch_guard._stop_reason(long_root, session, "/x/scripts", holder, pending, "claude",
                                           windows=False, env={})
        self.assertLessEqual(len(text), 3000, text)
        lines = text.splitlines()
        self.assertEqual(lines[0], "Optimax Stop hook: expected policy stop, not a crash.")
        self.assertEqual(lines[-1], "If a helper is still running, say so and stop again.")
        omitted = [line for line in lines if "left out" in line]
        self.assertEqual(len(omitted), 1, text)
        self.assertIn("Claude has no agent ID to block by", text)
        self.assertIn("a Codex token message can still be denied", text)
        # Whole commands are kept or dropped, never cut: every abandon line that survives is a
        # complete command for one of the pending runs, and the note gives the dropped count.
        shown_abandon = [line for line in lines if " abandon " in line]
        self.assertTrue(shown_abandon, text)
        with patch.object(_hostcase, "is_windows", return_value=False):
            for line in shown_abandon:
                self.assertIn(_hostcase.split(line)[-1], [run_id for run_id, _ in pending])
        count = int(omitted[0].split()[0].strip("("))
        self.assertGreaterEqual(count, 1, text)
        with patch.object(_hostcase, "is_windows", return_value=False):
            for line in lines:
                if line.startswith("python3 "):
                    _hostcase.split(line)  # a cut command would still parse, so check it ends whole
                    self.assertTrue(line.rstrip().endswith(tuple(run_id for run_id, _ in pending)) or " status" in line, line)

    def test_ordinary_paths_four_runs_keep_count_and_assess_guidance(self):
        # Four pending runs at ordinary install paths must not lose the count line or the
        # assess guidance when the Stop text is trimmed to 3000 characters: the reason
        # lists up to four runs, and the lead must still see how many are prepared and
        # how to score a finished helper. Paths are fixed directly, not from this
        # checkout or temp dir, so the lengths are the same on every host.
        import dispatch_guard
        here = "/Users/shafqat/.claude/plugins/cache/alo-labs/optimax/0.7.6/skills/optimax/scripts"
        root = "/Users/shafqat/projects/optimax/live-test-076/app"
        self.assertEqual((len(here), len(root)), (82, 49))
        session = "12345678-1234-1234-1234-123456789abc"
        for host, model in (("claude", "claude-sonnet-5-5"), ("codex", "gpt-6.2-sol")):
            with self.subTest(host=host):
                scan = dispatch_guard._Scan()
                scan.current = {"enabled": True, "generation": "g1", "session": session}
                pending = []
                for index in range(4):
                    if host == "codex":
                        run_id = "%012x" % (0xABCDEF012345 + index) + "fedcba9876543210abcd"
                    else:
                        run_id = "%032x" % (index + 1)
                    pending.append((run_id, {"session": session, "session_generation": "g1",
                                              "platform": host, "role": "executor", "tier": "medium",
                                              "model_id": model, "effort": "high"}))
                    scan.launched[run_id] = "2026-12-01T10:20:30.123456+00:00"
                holder = dispatch_guard._Holder(root + "/model-perf/shafqat-model-perf.csv", scan, session)
                text = dispatch_guard._stop_reason(root, session, here, holder, pending, host,
                                                   windows=False,
                                                   env={"CODEX_HOME": str(self.home / "codex-home"),
                                                        "HOME": str(self.home)})
                self.assertLessEqual(len(text), 3000, text)
                self.assertIn("4 helper runs of this session are prepared but not assessed:", text)
                self.assertIn("assess_json_template", text)

    def test_unset_stop_reason_stays_within_3000_with_long_ids(self):
        # The standing-default Stop text goes through the same _stop_commands cap. Even at the
        # longest ids and a root just under the 300-character path text it fits (about 2200
        # characters), so no line is dropped; the budget and the first line still hold.
        import dispatch_guard
        state = {"user_id": "u" * 128, "source": "auto:project", "default": "on"}
        text = dispatch_guard._unset_reason("/p/" + "r" * 297, state, "s" * 128, "/x/scripts",
                                            "<claude|codex>", windows=False, stop=True)
        self.assertLessEqual(len(text), 3000, text)
        lines = text.splitlines()
        self.assertEqual(lines[0], "Optimax Stop hook: expected policy stop, not a crash.")
        self.assertFalse(any("left out" in line for line in lines), text)
        self.assertTrue(any(line.rstrip().endswith(" off") for line in lines), text)

    def test_codex_pending_run_gets_the_codex_receipt_command(self):
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        reason = self.block(self.fixture("codex-stop", session_id=SESSION))
        since = self.launch_since(run["run_id"])
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            receipt = "python3 -I -B {} codex --parent-thread {} --task-name /root/{} --since {}".format(
                _hostcase.quote(str(SCRIPTS / "receipt.py")), SESSION, run["task_name_marker"], since)
            self.assertIn(receipt, reason.splitlines())
        assert_printed_argv(self, reason, ["python3", "-I", "-B", str(SCRIPTS / "receipt.py"), "codex", "--parent-thread",
                                           SESSION, "--task-name", "/root/" + run["task_name_marker"], "--since", since])
        self.assertIn("For a nested helper, use the direct parent's thread ID", reason)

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
        self.assertIn("assess --json", text)
        self.assertNotRegex(text, r"<[^>]+>")
        self.assertNotIn("<<", text)
        self.assertIn('--root "C:\\proj" --user "alice" --session "%s" --no-helper-id abandon %s' % (SESSION, run["run_id"]), text)

    def test_stop_texts_for_windows_paths_with_unsafe_root(self):
        # An unsafe Windows root is printed as <project-root>: the Stop text must keep the
        # status and abandon commands (with the placeholder to substitute) and say so once,
        # not drop every command that carries the placeholder.
        import dispatch_guard
        run = self.prepare(self.engine_)
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, SESSION)
        pending = [(run["run_id"], {"role": "executor", "tier": "low", "platform": "claude"})]
        text = dispatch_guard._stop_reason("C:\\100%\\proj", "S", "C:\\x", holder, pending, "claude",
                                           windows=True)
        self.assertLessEqual(len(text), 3000, text)
        self.assertIn("<project-root>", text)
        self.assertIn('--root <project-root> --user "alice" --session "%s" --no-helper-id abandon %s'
                      % (SESSION, run["run_id"]), text)
        self.assertTrue(any(line.startswith("python3 ") and line.endswith(" status") and "<project-root>" in line
                            for line in text.splitlines()), text)
        self.assertEqual(text.count("use the actual paths in your command"), 1, text)

    def test_stop_text_keeps_placeholder_note_near_the_3000_character_limit(self):
        # r2em/F-C1-1 + r2sl/F-C3-1: a surviving Windows path placeholder must carry the
        # substitution note even when the trimmed text lands just under the 3000-character
        # limit (calculator.md promises a placeholder followed by one such note instead of a
        # bare placeholder). The first case is the reproduced Codex boundary: root
        # C:\bad!root, scripts dir C:\ plus 95 p characters, a 128-character session, four
        # Codex runs and a 120-character model id trimmed to 2914 characters with
        # <project-root> present and no note. The second case pins the same contract
        # directly on _stop_commands at a 2960-character placeholder text.
        import dispatch_guard
        from unittest import mock
        session = "s" * 128
        scan = dispatch_guard._Scan()
        scan.current = {"enabled": True, "generation": "g" * 32, "session": session}
        holder = dispatch_guard._Holder("/p/model-perf/alice-model-perf.csv", scan, session)
        pending = []
        for index in range(4):
            run_id = "%012x" % (0xABCDEF012345 + index) + "fedcba9876543210abcd"
            pending.append((run_id, {"role": "executor", "tier": "low", "model_id": "m" * 120,
                                     "effort": "high", "platform": "codex", "session": session,
                                     "session_generation": "g" * 32}))
            scan.launched[run_id] = "2026-12-01T10:20:30.123456+00:00"
        with mock.patch.object(dispatch_guard, "_codex_stop_parents", return_value={}):
            text = dispatch_guard._stop_reason("C:\\bad!root", session, "C:\\" + "p" * 95, holder,
                                               pending, "codex", windows=True, env={})
        self.assertIn("<project-root>", text)
        self.assertLessEqual(len(text), 3000, text)
        self.assertEqual(text.count("use the actual paths in your command"), 1, text)
        lines = ["Heading", "python3 -I -B <project-root>/performance.py status"]
        lines.append("x" * 2901)  # a constant pad: the exact-length check below pins the 2969 total
        lines.append("Closing.")
        self.assertEqual(len("\n".join(lines)), 2969)
        direct = dispatch_guard._stop_commands(lines, True)
        self.assertIn("<project-root>", direct)
        self.assertLessEqual(len(direct), 3000, direct)
        self.assertEqual(direct.count("use the actual paths in your command"), 1, direct)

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
                self.assertEqual(_hostcase.split(on)[4:], ["--root", _hostcase.expected_root(self.root), "--user", "alice", "--session", SESSION,
                                                       "on", "--source", "auto:project", "--platform", host])
                self.assertEqual(_hostcase.split(off)[4:], ["--root", _hostcase.expected_root(self.root), "--user", "alice", "--session", SESSION,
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

    def test_unset_denials_are_read_only_and_an_unknown_stop_host_offers_concrete_choices(self):
        before = self.tree()
        self.denial(self.payload())
        stop = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop", "stop_hook_active": False}
        reason = json.loads(self.run_guard(stop).stdout)["reason"]
        self.assertNotRegex(reason.replace("<project-root>", ""), r"<[^>]+>")
        choices = [_hostcase.split(line)[-2:] for line in self.commands(reason) if "--platform" in line]
        self.assertEqual(choices, [["--platform", "claude"], ["--platform", "codex"]])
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
        self.assertEqual(_hostcase.split(on)[-2:], ["--platform", "codex"], reason)
        self.assertNotIn("--source", on)  # a Codex hook's OPTIMAX_DEFAULT is not in the agent's shell
        reason = json.loads(self.run_guard(claude, env=env).stdout)["reason"]
        self.assertEqual(_hostcase.split(self.commands(reason)[0])[-2:], ["--platform", "claude"], reason)
        self.assertIn("--source auto:env", reason)
        # without the environment variables the same paths still name no host
        reason = json.loads(self.run_guard(codex, env=dict(env, CODEX_HOME="", CLAUDE_CONFIG_DIR="")).stdout)["reason"]
        claude_on, codex_on, off = (_hostcase.split(line) for line in self.commands(reason))
        self.assertEqual(claude_on[-5:], ["on", "--source", "auto:env", "--platform", "claude"])
        self.assertEqual(codex_on[-3:], ["on", "--platform", "codex"])
        self.assertEqual(off[-1], "off")
        self.assertNotRegex(reason.replace("<project-root>", ""), r"<[^>]+>")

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
        self.assertEqual(_hostcase.split(on)[-2:], ["--platform", "codex"], reason)
        self.assertNotIn("--source", on)

    def test_unset_texts_for_windows_paths(self):
        import dispatch_guard
        state = {"user_id": "alice", "source": "auto:project", "default": "on"}
        text = dispatch_guard._unset_reason("C:\\100%\\proj", state, "S", "C:\\x", "codex", windows=True)
        self.assertIn("--root <project-root> --user \"alice\" --session \"S\" on --source auto:project --platform codex",
                      text)

    def test_unset_stop_texts_for_windows_paths(self):
        # The same unsafe root on the Stop path: _unset_reason(..., stop=True) must keep the
        # on and off commands with <project-root> in place, plus one substitution note.
        import dispatch_guard
        state = {"user_id": "alice", "source": "auto:project", "default": "on"}
        for root in ("C:\\100%\\proj", "\\\\fileserver\\team\\proj"):
            with self.subTest(root=root):
                text = dispatch_guard._unset_reason(root, state, "S", "C:\\x", "claude",
                                                    windows=True, stop=True)
                self.assertLessEqual(len(text), 3000, text)
                self.assertIn("--root <project-root> --user \"alice\" --session \"S\" "
                              "on --source auto:project --platform claude", text)
                self.assertTrue(any(line.startswith("python3 ") and line.endswith(" off")
                                    and "--root <project-root>" in line
                                    for line in text.splitlines()), text)
                self.assertEqual(text.count("use the actual paths in your command"), 1, text)
        # An unsafe scripts directory alone triggers the same note, once.
        text = dispatch_guard._unset_reason("C:\\proj", state, "S", "C:\\100%\\scripts", "claude",
                                            windows=True, stop=True)
        self.assertIn("<skill scripts dir>/performance.py", text)
        self.assertIn("on --source auto:project --platform claude", text)
        self.assertTrue(any(line.startswith("python3 ") and line.endswith(" off") for line in text.splitlines()), text)
        self.assertEqual(text.count("use the actual paths in your command"), 1, text)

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
        self.assertEqual(_hostcase.split(on)[-5:], ["on", "--source", "auto:project", "--platform", "claude"])
        self.assertEqual(_hostcase.split(off)[-1], "off")
        self.assertAllowed(dict(stop, stop_hook_active=True))
        self.assertAllowed(dict(stop, agent_id="a1", hook_event_name="SubagentStop"))
        codex = self.fixture("codex-stop", session_id=SESSION)
        codex_on = self.commands(json.loads(self.run_guard(codex).stdout)["reason"])[0]
        self.assertEqual(_hostcase.split(codex_on)[-2:], ["--platform", "codex"])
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
        self.assertIn(_hostcase.quote(_hostcase.expected_root(self.root)), reason)  # the command names the cwd project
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
    @_hostcase.posix_only('a dollar sign makes Windows print the placeholder')
    def test_command_quotes_user_session_and_root(self):
        # The inline JSON command also quotes the root safely.
        odd = self.root.parent / "my proj's $dir"
        odd.mkdir()
        engine = Engine(odd, "alice")
        engine.set_enabled(SESSION, True, platform="claude")
        data = self.payload()
        data["cwd"] = str(odd)
        reason = self.denial(data)
        self.assertIn("--root %s" % _hostcase.quote(str(odd)), reason)
        self.assertIn("--user alice --session %s prepare" % SESSION, reason)
        line = next(line for line in reason.splitlines() if JSON_PREPARE in line)
        self.assertEqual(_hostcase.split(line)[4:8], ["--root", str(odd), "--user", "alice"])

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
            example = request_from_reason(self.denial(tool_data))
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
        # Adapted: the cloud branch allowed only `_<digits>` after the escape; the merge allows a label
        # (`_[A-Za-z0-9_-]{1,64}`) so parallel reviewers can be told apart, and anchors on the last `/`-segment, which is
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
        self.assertIn("Name this task " + second["task_name_marker"] + " (pending:", reason)
        self.assertNotIn(first["task_name_marker"], reason)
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
        self.assertIn("--root %s" % _hostcase.quote(str(odd)), self.denial(data))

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
    def test_torn_first_session_row_is_damage_not_never_activated(self):
        self.default_on()
        path = self.write_ledger("alice", [self.session_entry(enabled=False)])
        self.assertSpawnAndStopAllowed()
        intact = path.read_bytes().rstrip(b"\r\n")
        self.assertTrue(intact.endswith(b'"'))
        path.write_bytes(intact[:-1])
        for host, data in self.spawn_payloads():
            with self.subTest(spawn=host):
                reason = self.denial(data)
                self.assertNotIn("never activated", reason)
                self.assertIn("doctor", reason)
        for host in ("claude", "codex"):
            with self.subTest(stop=host):
                self.assertAllowed(self.stop_payload(host))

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
        _symlink_or_skip(self, directory / "alice-model-perf.csv", real)
        self.assertSpawnAndStopAllowed()

    def test_px01_symlinked_model_perf_directory_counts_as_seen(self):
        self.default_on()
        elsewhere = self.root.parent / "elsewhere-perf"
        elsewhere.mkdir()
        _symlink_or_skip(self, self.root / "model-perf", elsewhere, True)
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
        self.assertIn("--root %s" % _hostcase.quote(str(project_a)), reason)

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
                self.assertEqual(_hostcase.split(on)[-5:], ["on", "--source", "auto:project", "--platform", "codex"], reason)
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
        argv = [_hostcase.split(line) for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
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
        for name in ("ox_unscored_review_" + "a" * 65, "ox_unscored_research_a.b", "ox_unscored_review_a b",
                     "ox_unscored_review_"):
            with self.subTest(name=name):
                reason = self.denial(self.codex_payload(task_name=name))
                lines = self.problem_of(reason)
                self.assertEqual(len(lines), 1, reason)
                self.assertIn("letters, digits, `_` or `-`", lines[0])
                self.assertIn("64", lines[0])
                self.assertNotIn("lowercase", lines[0])
                self.assertNotIn("48", lines[0])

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
        self.assertAllowed(self.codex_payload(task_name="ox_unscored_research_" + "a" * 64))

    # ------------------------------------------------------------------ P5-18
    def test_stop_assess_json_guidance_names_fields_without_prefilling(self):
        self.prepare(self.enable())
        reason = self.block_stop()
        for field in ("run_id", "score", "effective_model_id", "effective_effort", "execution_id", "verified"):
            self.assertIn(field, reason)
        self.assertIn("assess --json", reason)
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
                receipt = [line for line in lines if " claude --session-id " in line]
                self.assertEqual(len(receipt), 1, lines)
                argv = _hostcase.split(receipt[0])
                self.assertEqual(argv[-4:], ["--session-id", session, "--run-id", run["run_id"]])
                self.ledger().unlink()

    def test_px06_codex_receipt_command_quotes_the_parent_thread(self):
        session = "thread.1:x"
        self.enable_codex(session)
        self.prepare_codex(session=session)
        lines = self.block_for(session, host="codex")
        receipt = [line for line in lines if " codex --parent-thread " in line]
        self.assertEqual(len(receipt), 1, lines)
        self.assertEqual(_hostcase.split(receipt[0])[argv_index(receipt[0], "--parent-thread") + 1], session)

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
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn(" --session=%s " % session, reason)
            self.assertNotIn(" --session %s" % session, reason)
            self.assertIn(" --session=%s off" % session, reason)
        assert_adjacent(self, reason, ["--session=" + session, "prepare", "--json"])
        assert_adjacent(self, reason, ["--session=" + session, "off"])
        assert_no_separate_value(self, reason, ("--session", "--session-id", "--parent-thread"), session)

    def test_leading_dash_stop_text_uses_equals_forms_for_both_hosts(self):
        session = "-thread-dash"
        engine = self.enable(session)
        self.prepare(engine, session)
        reason = self.stop_reason("claude", session)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn(" claude --session-id=%s" % session, reason)
            self.assertIn(" --session=%s --no-helper-id abandon " % session, reason)
            self.assertNotIn("--session-id %s" % session, reason)
            self.assertNotIn("--session %s" % session, reason)
        assert_adjacent(self, reason, ["claude", "--session-id=" + session, "--run-id"])
        assert_adjacent(self, reason, ["--session=" + session, "--no-helper-id", "abandon"])
        assert_no_separate_value(self, reason, ("--session", "--session-id", "--parent-thread"), session)
        engine.set_enabled(session, False)
        engine.set_enabled(session, True, platform="codex")
        self.prepare_codex(engine, session)
        reason = self.stop_reason("codex", session)
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn(" codex --parent-thread=%s --task-name " % session, reason)
            self.assertNotIn("--parent-thread %s" % session, reason)
        assert_adjacent(self, reason, ["codex", "--parent-thread=" + session, "--task-name"])
        assert_no_separate_value(self, reason, ("--session", "--session-id", "--parent-thread"), session)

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
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            env["SYSTEMROOT"] = systemroot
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
        self.assertNotIn(JSON_PREPARE, reason)
        self.assertNotIn('"available_steps"', reason)
        self.assertLessEqual(len(reason.splitlines()), 8, reason)

    def test_near_miss_without_a_prepared_run_still_prints_the_prepare_block(self):
        self.enable()
        reason = self.denial(self.payload(brief="see optimax-run: x"))
        self.assertIn(JSON_PREPARE, reason)
        self.assertIn("No marker line found", reason)
        self.assertNotIn("put this line alone", reason)

    def test_near_miss_ignores_assessed_and_other_session_runs(self):
        engine = self.enable()
        run = self.prepare(engine)
        self.assess(run, engine)
        other = self.enable("sess-other")
        self.prepare(other, "sess-other")
        reason = self.denial(self.payload(brief="see optimax-run: x"))
        self.assertIn(JSON_PREPARE, reason)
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
        self.assertNotIn(JSON_PREPARE, reason)

    def test_whole_ledgers_are_not_damaged_by_the_strict_reader(self):
        run = self.prepare(self.enable())
        self.assertNotIn("damaged", self.denial(self.payload()))
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))
        self.ledger().write_bytes(self.ledger().read_bytes()[:-2])  # no final newline: the quote is closed
        self.assertAllowed(self.payload(brief="optimax-run: " + run["run_id"]))

    # ------------------------------------------------------------ Stop text per host
    def test_codex_stop_text_says_to_wait_for_a_running_helper_then_close_the_run(self):
        engine = self.enable_codex()
        self.prepare_codex(engine)
        reason = self.stop_reason("codex")
        self.assertEqual(reason.splitlines()[-1], "If a helper is still running, wait for it to finish before scoring.")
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
            if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
                self.assertTrue(any(" codex --parent-thread %s --task-name /root/%s" % (SESSION, run["task_name_marker"])
                                    in line for line in lines), (run["task_name_marker"], lines))
            assert_adjacent(self, "\n".join(lines), ["codex", "--parent-thread", SESSION, "--task-name",
                                                     "/root/" + run["task_name_marker"]])

    def test_codex_stop_with_a_run_that_names_no_platform_still_blocks_with_a_receipt_command(self):
        gen = "g" * 32
        run_id = "ab" * 16
        self.write_ledger("alice", [self.session_entry(generation=gen),
                                    ("launch", dict(session=SESSION, session_generation=gen, role="executor", tier="low",
                                                    model_id="m", effort="high"), run_id)])
        reason = self.stop_reason("codex")
        if not _hostcase.child_is_windows():  # the POSIX spelling, kept verbatim
            self.assertIn(" codex --parent-thread %s --task-name /root/ox_%s" % (SESSION, run_id[:12]), reason)
        assert_adjacent(self, reason, ["codex", "--parent-thread", SESSION, "--task-name", "/root/ox_%s" % run_id[:12]])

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
        for bad in ("aux.smith", "con.x", "nul.tar", "com1.5", "lpt1.2", "COM0.x", "Prn.a.b",
                    "auto", "AUTO", "Auto"):
            with self.subTest(user=bad):
                self.assertEqual(dispatch_guard._ledger_paths(str(self.root), [bad]), [])
        for good in ("alice", "aux", "con", "com0", "lpt0", "AUX", "auxiliary", "console.x", "alice.con", "com10",
                     "a.com1", "bob.smith"):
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

    def test_stop_abandon_without_transcript_closes_reservation(self):
        run = self.prepare(self.enable())
        reason = self.stop_reason()
        line = next(line for line in reason.splitlines() if " abandon " in line and line.startswith("python3 "))
        result = subprocess.run(_hostcase.split(line), text=True, capture_output=True, env=self.env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.run_guard(self.stop_payload()).stdout.strip(), "")

    def test_stop_abandon_identifies_transcript_helper(self):
        run = self.prepare(self.enable())
        folder = self.home / ".claude" / "projects" / "project" / SESSION / "subagents"
        folder.mkdir(parents=True)
        (folder / "agent-helper1.jsonl").write_text(json.dumps({"type": "user", "agentId": "helper1",
            "message": {"role": "user", "content": "optimax-run: " + run["run_id"]}}) + "\n", encoding="utf-8")
        line = next(line for line in self.stop_reason().splitlines() if " abandon " in line and line.startswith("python3 "))
        if not _hostcase.child_is_windows():
            self.assertIn("--agent-id helper1", line)
        assert_adjacent(self, line, ["--agent-id", "helper1", "abandon"])
        result = subprocess.run(_hostcase.split(line), text=True, capture_output=True, env=self.env, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.run_guard(self.stop_payload()).stdout.strip(), "")

    def test_stop_performance_commands_parse_for_both_hosts(self):
        # assess --json is guidance, not a command: its receipt and score must come from the user.
        allowlist = {"assess --json": "requires actual receipt, score and verification"}
        self.assertTrue(allowlist["assess --json"])
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                if self.ledger().exists():
                    self.ledger().unlink()
                self.prepare(self.enable()) if host == "claude" else self.prepare_codex(self.enable_codex())
                lines = self.stop_reason(host).splitlines()
                commands = [_hostcase.split(line) for line in lines if line.startswith("python3 ")
                            and "performance.py" in line]
                self.assertEqual(len(commands), 2)
                for command in commands:
                    result = subprocess.run(command, capture_output=True, text=True, env=self.env, timeout=30)
                    self.assertNotIn("unrecognized arguments", result.stderr)
                    self.assertNotIn("the following arguments are required", result.stderr)
                    self.assertNotIn("expected one argument", result.stderr)
                    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    # ------------------------------------------------------------ CL-015
    def test_stop_text_offers_abandon_when_no_receipt_is_found(self):
        for host, prepare in (("claude", lambda: self.prepare(self.enable())),
                              ("codex", lambda: self.prepare_codex(self.enable_codex()))):
            with self.subTest(host=host):
                self.ledger().unlink() if self.ledger().exists() else None
                prepare()
                lines = self.stop_reason(host).splitlines()
                reason = "\n".join(lines)
                for needle in ("requested-only attribution", "abandon", "--no-helper-id",
                               "Claude has no agent ID to block by",
                               "a Codex token message can still be denied"):
                    self.assertIn(needle, reason)
                self.assertNotIn("it cannot block follow-ups by helper ID", reason)
                self.assertIn("--agent-id" if host == "claude" else "--task-name", reason)
                self.assertNotIn("still assess", reason)

    # ------------------------------------------------------------ CL-044
    def test_stop_assessment_guidance_does_not_select_one_of_several_runs(self):
        runs = [self.prepare(self.enable()) for _ in range(3)]
        reason = self.stop_reason("claude")
        instruction = next(line for line in reason.splitlines() if "assess --json" in line)
        for run in runs:
            self.assertNotIn(run["run_id"], instruction)
            self.assertIn("run " + run["run_id"], reason)

    # ------------------------------------------------------------ P1-R1-06
    def test_a_user_id_that_starts_with_a_dash_is_printed_in_the_equals_form(self):
        import dispatch_guard
        base = dispatch_guard._base_command("/p", "s1", "/x", "-x", False)
        self.assertIn("--user=-x ", base)
        self.assertNotIn("--user -x", base)
        self.assertIn("--user alice ", dispatch_guard._base_command("/p", "s1", "/x", "alice", False))  # unchanged
        self.assertIn('--user="-x" ', dispatch_guard._base_command("C:\\p", "s1", "C:\\x", "-x", True))

    def test_a_stray_dash_ledger_file_is_not_a_candidate(self):
        # A file named `-x-model-perf.csv` is not a ledger the controller can open either: `-x`
        # fails its safe user id rule (an alphanumeric first character) just as a device name
        # does, so the guard must not print `--user=-x` commands for it.
        import dispatch_guard

        run_id = "ab" * 16
        path = self.write_ledger("-x", [self.session_entry(), ("launch", dict(session=SESSION, session_generation="g" * 32,
                                                                              role="executor", tier="low", model_id="m",
                                                                              effort="high", platform="claude"), run_id)])
        self.assertNotIn(str(path), [candidate for candidate, _ in dispatch_guard._ledger_paths(str(self.root), [])])
        self.assertAllowed(self.stop_payload("claude"))

    # ------------------------------------------------------------ PX-R1-01
    def test_reference_hook_explanation_promises(self):
        import activation
        references = SCRIPTS.parent / "references"
        env = self.env_default_env()
        reason = self.denial(self.codex_payload(), env=env)
        timeout_message = activation.ask_text({"ask": "none", "reasons": ["git_timeout"]},
                                              lambda user: "on --user " + user)
        promises = (
            ("platforms.md", "If git was too slow, it says so:", timeout_message,
             ("git was too slow", "OPTIMAX_USER", "--user")),
            ("platforms.md", "The hook then prints an `on` command without `--source` and says so", reason,
             ("different environments", "printed without --source", "environment-only default")),
            ("calculator.md", "On Codex the hook then prints an `on` command without `--source` and says so", reason,
             ("different environments", "printed without --source", "environment-only default")),
        )
        for filename, promise, message, expected in promises:
            with self.subTest(document=filename, promise=promise):
                self.assertIn(promise, (references / filename).read_text(encoding="utf-8"))
                for phrase in expected:
                    self.assertIn(phrase, message)

    def test_unset_environment_explanation_spawn_and_stop(self):
        env = self.env_default_env()
        explanation = ("The Codex hook and agent shell can see different environments, so the Codex on command "
                       "is printed without --source for the environment-only default.")
        for host, source, stop in ((host, source, stop) for host in ("codex", "claude")
                                   for source in ("env", "project") for stop in (False, True)):
            with self.subTest(host=host, source=source, stop=stop):
                import activation
                if source == "project":
                    activation.write_default(self.root, "project", "alice", True, env=env, home=self.home)
                    current_env = dict(env, OPTIMAX_DEFAULT="")
                else:
                    activation.clear_default(self.root, "project", env=env, home=self.home)
                    current_env = env
                reason = (self.stop_reason(host, env=current_env) if stop else
                          self.denial(self.codex_payload() if host == "codex" else self.payload(), env=current_env))
                on = next(line for line in reason.splitlines() if " on " in line and "--platform" in line)
                if host == "codex" and source == "env":
                    self.assertNotIn("--source", on)
                    self.assertIn(explanation, reason)
                else:
                    self.assertIn("--source auto:" + source, on)
                    self.assertNotIn(explanation, reason)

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
        argv = _hostcase.split(line)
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
        words = _hostcase.split(line)  # the printed command runs in bash: every word is a plain word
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

    def test_missing_line_is_denied_and_the_text_prints_the_line_and_the_graph_command(self):
        self.manifest()
        reason = self.denial(self.review())
        self.assertIn("optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off", reason)
        self.assertIn("GRAPHIFY_OUT=graphify-out graphify update <copy> --no-cluster", reason)
        self.assertIn("graphify update <copy> --no-cluster", reason)
        self.assertIn("frozen copy", reason)
        self.assertNotIn("prepare", reason)

    def test_review_ladder_skill_does_not_offer_unavailable_for_listed_graphify(self):
        text = (ROOT / "skills/review-ladder/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("or mark Graphify unavailable", text)
        self.assertIn("is denied while the manifest lists Graphify", text)

    def test_bad_graph_path_fixture_with_long_base(self):
        long_base = self.base / ('a' * 150) / ('b' * 150)
        try:
            long_base.mkdir(parents=True)
        except OSError as exc:
            if os.name == 'nt' and getattr(exc, 'winerror', None) in (3, 206):
                self.skipTest('host cannot create ordinary long paths: %s' % exc)
            raise
        self.base = long_base
        self.test_a_bad_graph_path_of_200_characters_is_printed_in_full()

    def test_bad_graph_path_fixture_with_long_base_skips_when_host_cannot_create_long_paths(self):
        # Simulate a Windows host without long-path support: os.name is "nt" and mkdir
        # fails with winerror 206. The fixture must skip, as the activation analogue
        # does, instead of erroring; delegated assertion stays for capable hosts.
        class LongPathError(OSError):
            pass

        error = LongPathError("The specified path is too long")
        error.winerror = 206

        def refuse(*args, **kwargs):
            raise error

        with patch.object(os, "name", "nt"), patch.object(Path, "mkdir", refuse):
            with self.assertRaises(unittest.SkipTest):
                self.test_bad_graph_path_fixture_with_long_base()

    def test_a_bad_graph_path_of_200_characters_is_printed_in_full(self):
        # MAC-C2-F1: a long TMPDIR (macOS) made the deny cut the bad path to 80 characters ("frozen-c...").
        self.manifest()
        head = str(self.base / "frozen-copy-")
        tail = "/graphify-out/graph.json"
        bad = head + "x" * max(0, 200 - len(head) - len(tail)) + tail
        self.assertGreaterEqual(len(bad), 200)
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

    def test_a_manifest_that_lists_only_graphify_needs_the_graph_and_not_leanctx(self):
        self.manifest(("graphify",))
        graph = self.graph()
        self.assertAllowed(self.review("optimax-stack: graphify=%s; agentmemory=off" % graph))
        reason = self.denial(self.review("optimax-stack: leanctx=exact; agentmemory=off"))
        self.assertIn("graphify=<absolute path to graph.json>", reason)
        self.assertNotIn("leanctx=exact;", reason.split("optimax-stack:")[-1].split("\n")[0])

    def test_a_manifest_that_lists_only_leanctx_needs_exact_and_not_a_graph(self):
        self.manifest(("leanctx",))
        self.assertAllowed(self.review("optimax-stack: leanctx=exact; agentmemory=off"))
        self.denial(self.review("optimax-stack: leanctx=unavailable; agentmemory=off"))
        self.denial(self.review("optimax-stack: agentmemory=off"))
        self.denial(self.review())

        # The real planner records a launch definition even for an uninstalled tool.
        from unittest.mock import patch

        with patch.object(sys, "path", [str(ROOT / "skills/context-stack/scripts"), *sys.path]):
            from stack_runtime import plan_manifest
        self.env["PATH"] = str(self.base / "empty-path")
        installed = self.base / STACK_TOOLS["leanctx"]
        installed.write_text("", encoding="utf-8")
        installed.chmod(0o700)
        self.env["OPTIMAX_LEANCTX_COMMAND"] = str(installed)
        payload, _ = plan_manifest(self.env, self.home, versions={"leanctx": "3.0"})
        self.assertIsNone(payload["tools"]["graphify"]["version"])
        self.manifest(text=json.dumps(payload))

        line = self.line("unavailable")
        self.assertAllowed(self.review(line))
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                self.assertAllowed(ReviewPromptTests.prompt_payload(self, REVIEW + "\n" + line, host=host))
        reason = self.denial(self.review(self.line("unavailable", leanctx="unavailable")))
        self.assertIn("leanctx must be exact", reason)

        # A real command still does not mean that the tool was selected for wiring.
        graphify_mcp = self.base / STACK_TOOLS["graphify"]
        graphify_mcp.write_text("", encoding="utf-8")
        graphify_mcp.chmod(0o700)
        payload["tools"]["graphify"].update(command=str(graphify_mcp), version="1.0")
        self.manifest(text=json.dumps(payload))
        consent = {"schema": 1, "tools": {"leanctx": {"wire": {"decision": "granted"}}}}
        consent_path = self.stack_home / "consent.json"
        consent_path.write_text(json.dumps(consent), encoding="utf-8")
        self.assertAllowed(self.review(line))
        consent["tools"]["graphify"] = consent["tools"]["leanctx"]
        consent_path.write_text(json.dumps(consent), encoding="utf-8")
        self.assertIn("graphify must name the graph.json", self.denial(self.review(line)))
        graphify_mcp.unlink()  # a historical version and consent do not keep an uninstalled tool available
        self.assertAllowed(self.review(line))

    def legacy_manifest(self, commands):
        """A five-tool-stack/v1 manifest (the 0.5 to 0.7.2 fallback) at FIVE_TOOL_STACK_HOME; `commands` maps tool to command."""
        legacy_home = self.base / "legacy-home"
        legacy_home.mkdir(exist_ok=True)
        names = {"graphify": "graphify-mcp", "agentmemory": "agentmemory", "context_mode": "context-mode",
                 "leanctx": "lean-ctx", "rtk": "rtk"}
        tools = {}
        for key, name in names.items():
            tools[key] = dict(command=commands.get(key, str(self.base / "absent" / name)), transport="shell-rewrite"
                              if key == "rtk" else "stdio", args=[], env={}, capabilities=["mcp"],
                              identity=dict(name=key, package=key + "-pkg"), version="1.0.0")
        data = dict(schema="five-tool-stack/v1", scope="user-global", tools=tools,
                    hosts={host: {} for host in ("claude", "codex", "opencode", "pi")},
                    coordination=dict(one_global_instance_per_tool=True, rtk_rewrite="single",
                                      context_mode=dict(native_plugin_mutually_exclusive_with_mcp=True)))
        (legacy_home / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        self.env["FIVE_TOOL_STACK_HOME"] = str(legacy_home)
        self.env["OPTIMAX_STACK_HOME"] = str(self.base / "no-current-stack")
        self.env["PATH"] = str(self.base / "empty-path")

    def executable(self, name):
        path = self.base / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("", encoding="utf-8")
        path.chmod(0o700)
        return str(path)

    def test_a_legacy_manifest_lists_no_tool_whose_command_is_not_installed(self):
        self.legacy_manifest({})
        self.assertAllowed(self.review("optimax-stack: graphify=unavailable; leanctx=unavailable; agentmemory=off"))

    def test_a_legacy_manifest_lists_only_the_installed_tool(self):
        self.legacy_manifest({"leanctx": self.executable("lean-ctx")})
        self.assertAllowed(self.review("optimax-stack: graphify=unavailable; leanctx=exact; agentmemory=off"))

    def test_a_legacy_manifest_with_installed_commands_still_needs_the_graph(self):
        self.legacy_manifest({"graphify": self.executable("graphify-mcp"), "leanctx": self.executable("lean-ctx")})
        reason = self.denial(self.review("optimax-stack: graphify=unavailable; leanctx=exact; agentmemory=off"))
        self.assertIn("graphify must name the graph.json", reason)

    def test_a_legacy_manifest_honours_a_consent_file_that_grants_only_leanctx(self):
        self.legacy_manifest({"graphify": self.executable("graphify-mcp"), "leanctx": self.executable("lean-ctx")})
        home = Path(self.env["OPTIMAX_STACK_HOME"])
        home.mkdir(exist_ok=True)
        (home / "consent.json").write_text(json.dumps(
            {"schema": 1, "tools": {"leanctx": {"wire": {"decision": "granted"}}}}), encoding="utf-8")
        self.assertAllowed(self.review("optimax-stack: graphify=unavailable; leanctx=exact; agentmemory=off"))

    def test_a_legacy_manifest_without_a_consent_file_still_lists_both_installed_tools(self):
        self.legacy_manifest({"graphify": self.executable("graphify-mcp"), "leanctx": self.executable("lean-ctx")})
        self.assertFalse((Path(self.env["OPTIMAX_STACK_HOME"]) / "consent.json").exists())
        self.assertIn("graphify must name the graph.json",
                      self.denial(self.review("optimax-stack: graphify=unavailable; leanctx=exact; agentmemory=off")))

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
        _symlink_or_skip(self, link, good)
        other = self.copy / "graphify-out" / "other.json"
        other.write_text("{}", encoding="utf-8")
        folder = self.copy / "folder" / "graph.json"
        folder.mkdir(parents=True)
        for graph in (str(self.copy / "nowhere" / "graph.json"), str(link), str(other), str(folder),
                      "graphify-out/graph.json", "unavailable", "", good + ";x"):
            with self.subTest(graph=graph):
                self.denial(self.review(self.line(graph)))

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

    def test_a_brief_past_4_mib_of_bytes_but_within_the_2_mib_limit_still_reaches_the_decision(self):
        # The stdin byte cap must not fail open before the 2 MiB brief check runs (ASCII, then worst-case JSON escaping).
        self.assertIn("brief is over 2 MiB", self.denial(self.claude_payload("x" * (4 * 1024 * 1024 + 200000))))
        # 1.5 million characters is under 2 MiB of text but over 4 MiB once each is escaped to 6 bytes: the ordinary no-marker deny
        reason = self.denial(self.claude_payload("\u6f22" * 1500000))
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertNotIn("over 2 MiB", reason)

    def test_a_review_brief_past_4_mib_without_a_stack_line_is_denied_whatever_the_ledger(self):
        self.manifest()
        shutil.rmtree(self.root / "model-perf")
        brief = "Review the candidate.\noptimax-run: unscored (review)\n" + "x" * (4 * 1024 * 1024 + 300000)
        self.assertIn("optimax-stack", self.denial(self.claude_payload(brief, subagent_type="reviewer")))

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

    def test_review_marker_conflicts_and_repetitions_are_checked_without_activation(self):
        self.manifest()
        stack = self.line(self.graph())
        review = "optimax-run: unscored (review)"
        off = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        self.engine().set_enabled(SESSION, False)
        for ledger in ("off", "absent"):
            for env in (self.env, off):
                with self.subTest(ledger=ledger, auto=env.get("OPTIMAX_AUTOACTIVATE")):
                    conflict = self.claude_payload(review + "\noptimax-run: abcd\n" + stack)
                    self.assertIn("more than one optimax-run marker", self.denial(conflict, env=env))
                    repeat = review + "\n" + review
                    self.assertIn("optimax-stack:", self.denial(self.claude_payload(repeat), env=env))
                    self.assertAllowed(self.claude_payload(repeat + "\n" + stack), env=env)
                    self.assertAllowed(conflict, env=dict(env, OPTIMAX_GUARD="0"))
            if ledger == "off":
                shutil.rmtree(self.root / "model-perf")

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
        self.assertIn("optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off", reason)
        self.assertIn("GRAPHIFY_OUT=graphify-out graphify update <copy> --no-cluster", reason)
        self.assertIn("graphify update <copy> --no-cluster", reason)

    def test_a_review_prompt_with_a_valid_line_goes_through(self):
        self.manifest()
        self.assertAllowed(self.prompt_payload("x\n%s\n%s\n" % (REVIEW, self.line(self.graph()))))

    def test_the_codex_task_name_line_marks_a_review_prompt(self):
        self.manifest()
        for text in ("ox_unscored_review", "ox_unscored_review_pass2", "task name: ox_unscored_review_pass2",
                     "Task_name = `ox_unscored_review`", "/root/ox_unscored_review_x", "`ox_unscored_review`",
                     "- ox_unscored_review", "* ox_unscored_review_pass2", "- `ox_unscored_review`",
                     "  - task name: ox_unscored_review", "ox_unscored_review_tests-x", "ox_unscored_review_Tests",
                     "- `ox_unscored_review_Pass-2`", "task name: ox_unscored_review_" + "a" * 64):  # PX-C2R1-04: a list-item line is a name line too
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
                     "```\n%s\n```" % REVIEW, "    " + REVIEW, "ox_unscored_review_" + "a" * 65,
                     "ox_unscored_review_a.b", "ox_unscored_review-", "ox_unscored_review-tests"):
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


# Hang guard for the batched node cross-check in HookMatcherTests: it bounds a wedged node
# process on a loaded CI runner, it is not a speed assertion (the check itself takes <1s).
NODE_HANG_GUARD_SECONDS = 60


def _js_regex_failures(node, cases):
    """Check every (pattern, names, negatives) case in ONE node process.

    Returns the patterns the JavaScript RegExp rejects (a required name missing, a
    forbidden name matched, or the pattern uncompilable). One cold node start total,
    whatever the case count; NODE_HANG_GUARD_SECONDS bounds a wedged process.
    """
    script = ("const cases=JSON.parse(process.argv[1]); const bad=[];"
              "for (const [p,yes,no] of cases) { let r; try { r=new RegExp(p); }"
              " catch (e) { bad.push(p); continue; }"
              " if (!yes.every(x=>r.test(x)) || !no.every(x=>!r.test(x))) bad.push(p); }"
              "console.log(JSON.stringify(bad));")
    try:
        result = subprocess.run([node, "-e", script, json.dumps(cases)],
                                capture_output=True, text=True, timeout=NODE_HANG_GUARD_SECONDS)
    except subprocess.TimeoutExpired:
        # A hang is a failure naming the cases, never a skip: which case wedged is unknowable.
        return [case[0] for case in cases]
    if result.returncode != 0:
        return [case[0] for case in cases]
    try:
        return json.loads(result.stdout)
    except ValueError:
        return [case[0] for case in cases]


class HookMatcherTests(unittest.TestCase):
    def test_guard_normalized_tool_families_reach_each_pretooluse_hook(self):
        import dispatch_guard

        paths = [ROOT / "hooks/hooks.json"] + list(ROOT.glob("**/*codex*hooks*.json"))
        # No intentional gaps: all guard-recognised tool families must reach the guard.
        allowlist = {}
        names = ["Agent", "Task", "SendMessage", "spawn_agent", "collaborationspawn_agent",
                 "followup_task", "host_send_message"]
        servers = ("agentmemory", "AgentMemory", "aGeNtMeMoRy", "agent-memory",
                   "agent_memory", "leanctx", "LeanCtx", "lEaNcTx", "Lean_CTX", "lean.ctx")
        names += ["mcp__%s__ctx_read" % server for server in servers]
        negatives = ["mcp__github__get_issue", "mcp__other__ctx_read"]
        cases = []
        for path in paths:
            entries = json.loads(path.read_text(encoding="utf-8"))["hooks"].get("PreToolUse", [])
            for entry in entries:
                pattern = entry.get("matcher", ".*")
                cases.append([pattern, names, negatives])
                regex = re.compile(pattern)
                for name in names:
                    with self.subTest(path=str(path), name=name):
                        payload = {"tool_name": name, "tool_input": {"mode": "map"}}
                        recognised = (dispatch_guard._is_dispatch(name) or dispatch_guard._is_followup(name)
                                      or dispatch_guard._stack_tool(payload))
                        self.assertTrue(recognised, name)
                        if name not in allowlist:
                            self.assertIsNotNone(regex.search(name), name)
                for name in negatives:
                    self.assertIsNone(regex.search(name), name)
        node = shutil.which("node")
        if node:
            self.assertEqual(_js_regex_failures(node, cases), [],
                             "JavaScript RegExp rejected these PreToolUse matchers: %r" % (cases,))

    def test_js_regex_crosscheck_is_one_batched_node_process(self):
        # The JavaScript cross-check must start node once for every (pattern, names, negatives) case:
        # one process, one batched JSON payload, timeout = the named hang guard, failures named.
        node = shutil.which("node")
        real_run = subprocess.run
        node_calls = []

        def counting_run(*args, **kwargs):
            command = args[0] if args else kwargs.get("args", [])
            if command and command[0] == node:
                node_calls.append((list(command), kwargs.get("timeout")))
            return real_run(*args, **kwargs)

        result = unittest.TestResult()
        case = HookMatcherTests("test_guard_normalized_tool_families_reach_each_pretooluse_hook")
        with patch.object(subprocess, "run", counting_run):
            case.run(result)
        self.assertTrue(result.wasSuccessful(),
                        "matcher test failed inside the counting wrapper: %r %r" % (result.failures, result.errors))
        if not node:
            self.skipTest("node not available: the cross-check is skipped, as in the matcher test")
        self.assertEqual(len(node_calls), 1,
                         "expected exactly one batched node process, got %d" % len(node_calls))
        command, timeout = node_calls[0]
        self.assertEqual(timeout, NODE_HANG_GUARD_SECONDS,
                         "node cross-check must use the named hang guard, not a bare speed budget")
        payload = json.loads(command[-1])
        paths = [ROOT / "hooks/hooks.json"] + list(ROOT.glob("**/*codex*hooks*.json"))
        expected = []
        for path in paths:
            for entry in json.loads(path.read_text(encoding="utf-8"))["hooks"].get("PreToolUse", []):
                expected.append(entry.get("matcher", ".*"))
        self.assertTrue(payload and all(isinstance(item, list) and len(item) == 3 for item in payload),
                        "node payload must be one batched list of [pattern, names, negatives] cases: %r" % (payload,))
        self.assertEqual([item[0] for item in payload], expected)
        helper = globals().get("_js_regex_failures")
        self.assertIsNotNone(helper, "the batched cross-check helper _js_regex_failures is missing")
        good = ["^Agent$", ["Agent"], ["Task"]]
        bad = ["^Task$", ["Agent"], []]
        self.assertEqual(helper(node, [good, bad]), ["^Task$"],
                         "the helper must name each pattern the JavaScript RegExp rejects")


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

    def test_capitalized_stack_calls_are_denied_in_review(self):
        path = self.claude_main("You review.\n" + REVIEW)
        for tool, fields, expected in (("mcp__AgentMemory__memory_save", {}, "agentmemory"),
                                       ("mcp__LeanCtx__ctx_read", {"mode": "map"}, "LeanCTX")):
            with self.subTest(tool=tool):
                self.assertIn(expected, self.denial(self.tool_payload(tool, path, tool_input=fields)))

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
        _symlink_or_skip(self, link, good)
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
        for path in ("/root/ox_unscored_review", "/root/ox_unscored_review_pass1", "ox_unscored_review_a2",
                     "/root/ox_unscored_review_tests-x", "/root/ox_unscored_review_Pass-2",
                     "/root/ox_unscored_review_" + "a" * 64):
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
        for path in ("/root/ox_0123456789ab_build", "/root/ox_unscored_research", "/root/ox_unscored_reviewer_x!", "/root/helper",
                     "/root/ox_unscored_review_" + "a" * 65, "/root/ox_unscored_review_a.b"):
            with self.subTest(path=path):
                log = self.child_log("Plan the release.", path)
                self.assertAllowed(self.call(log, agent=True))
                self.assertAllowed(self.call(log, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "map"}))

    def test_any_child_of_a_review_parent_is_denied(self):
        self.env["CODEX_HOME"] = str(self.codex_dir.parent)
        for date in ("2026/12/02", "2026/12/03"):
            (self.codex_dir / date).mkdir(parents=True)
        prompt = "Review.\n" + REVIEW
        parent = "2026/12/02/rollout-2026-12-02T12-00-00-parent-1.jsonl"
        self.root_log(prompt, name=parent)
        for path in ("/root/ox_0123456789ab_build", "/root/ox_unscored_research"):
            with self.subTest(path=path):
                log = self.child_log(prompt, path)
                self.denial(self.call(log, agent=True))

                fresh = self.write("2026/12/03/rollout-2026-12-03T04-10-00-child-1.jsonl",
                                   [self.child_meta_line(path), self.task_line()])
                self.denial(self.call(fresh, agent=True))
                self.denial(self.call(fresh, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "map"}))
                self.assertAllowed(self.call(fresh, "mcp__leanctx__ctx_read", agent=True, tool_input={"mode": "full"}))
        self.root_log("Plan the release.", name=parent)
        self.assertAllowed(self.call(fresh, agent=True))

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
        self.assertIn("optimax-stack: graphify=<absolute path to graph.json>", output["reason"])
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
        _symlink_or_skip(self, link, log)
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

    def test_the_tool_matcher_reaches_agentmemory_and_leanctx_mcp_tools_and_nothing_wider(self):
        matcher = re.compile(self.config["PreToolUse"][0]["matcher"])
        for name in ("mcp__agentmemory__memory_save", "mcp__plugin_agentmemory_agentmemory__memory_recall",
                     "mcp__leanctx__ctx_read", "mcp__lean-ctx__ctx_read", "mcp__plugin_lean-ctx_lean-ctx__ctx_read",
                     "mcp__lean_ctx__ctx_read", "Agent", "spawn_agent", "followup_task"):
            with self.subTest(name=name):
                self.assertIsNotNone(matcher.search(name))
        for name in ("mcp__graphify__query", "mcp__github__get_file", "Bash", "Read", "agentmemory", "ctx_read",
                     "mcp__other__server_tool"):
            with self.subTest(name=name):
                self.assertIsNone(matcher.search(name))

    def test_one_script_serves_every_event(self):
        for event in ("PreToolUse", "UserPromptSubmit", "Stop"):
            with self.subTest(event=event):
                self.assertEqual(self.config[event][0]["hooks"][0]["command"], self.command)


def argv_index(line, flag):
    return _hostcase.split(line).index(flag)


class SymlinkGuardTests(unittest.TestCase):
    """Every test that makes a symlink must skip, not error, when symlinks are unavailable."""

    TARGETS = (
        ("AllowTests", "test_symlinked_ledger"),
        ("BoundRootTests", "test_deny_prints_the_ledgers_bound_root_when_it_is_the_same_directory"),
        ("PreSweepGuardTests", "test_px01_symlinked_ledger_counts_as_seen"),
        ("PreSweepGuardTests", "test_px01_symlinked_model_perf_directory_counts_as_seen"),
        ("ReviewStackDispatchTests", "test_the_graph_path_must_be_an_existing_regular_file_named_graph_json"),
        ("ReviewToolTests", "test_an_unreadable_transcript_allows"),
        ("CodexLiveLogTests", "test_a_missing_or_linked_child_log_allows"),
    )

    def test_each_symlink_test_skips_when_symlinks_are_unavailable(self):
        from unittest import mock

        def refuse(*args, **kwargs):
            raise OSError("symlinks unavailable")

        for cls_name, method in self.TARGETS:
            with self.subTest(test=cls_name + "." + method):
                case = globals()[cls_name](method)
                result = unittest.TestResult()
                with mock.patch.object(os, "symlink", refuse), \
                        mock.patch.object(Path, "symlink_to", refuse):
                    case.run(result)
                self.assertEqual([], [t.id() for t, _ in result.errors])
                self.assertEqual([], [t.id() for t, _ in result.failures])
                self.assertEqual(1, len(result.skipped))


class GenerationParityTests(GuardCase):
    def test_reused_generation_cannot_turn_off_guard(self):
        on = self.session_entry()
        self.write_ledger("alice", [on, self.session_entry(enabled=False, generation="h" * 32)])
        self.assertAllowed(self.payload())
        self.write_ledger("alice", [on, self.session_entry(enabled=False)])
        self.assertIn("doctor", self.denial(self.payload()))


class StackParityTests(unittest.TestCase):
    def test_only_absent_consent_has_legacy_fallback(self):
        import dispatch_guard as guard
        from unittest import mock

        activation = mock.Mock()
        manifest = Path("manifest.json")
        granted = {"graphify": {"wire": {"decision": "granted"}}}
        for status, consent, expected in (
            ("missing", None, True),
            ("ok", {"schema": 1, "tools": []}, False),
            ("ok", {"schema": 1, "tools": {}}, False),
            ("ok", {"schema": 1, "tools": granted}, True),
        ):
            with self.subTest(status=status, consent=consent):
                activation._read_json.return_value = status, consent
                self.assertEqual(guard._wire_granted(guard._consent_grants(activation, manifest), "graphify"), expected)


class StackPathParityTests(StackCase):
    def test_only_absolute_path_entries_supply_a_review_tool(self):
        import dispatch_guard as guard

        self.manifest(("graphify",))
        consent = {"schema": 1, "tools": {"graphify": {"wire": {"decision": "granted"}}}}
        (self.stack_home / "consent.json").write_text(json.dumps(consent), encoding="utf-8")
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        exe = bin_dir / (STACK_TOOLS["graphify"] + (".EXE" if os.name == "nt" else ""))
        exe.write_text("", encoding="utf-8")
        exe.chmod(0o700)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        self.env["PATH"] = str(bin_dir)
        self.assertEqual(guard._stack_listed(self.env, guard._activation()), {"graphify"})
        self.env["PATH"] = "bin"
        self.assertEqual(guard._stack_listed(self.env, guard._activation()), set())


class NestedFenceTests(unittest.TestCase):
    def test_list_fences_hide_markers_and_stack_lines_until_close(self):
        import dispatch_guard as guard

        for prefix, fence in (("- ", "```"), ("1. ", "~~~"), ("  - ", "```")):
            with self.subTest(prefix=prefix, fence=fence):
                indent = " " * len(prefix)
                brief = {"prompt": f"{prefix}{fence}md\n  {REVIEW}\n  optimax-stack: leanctx=map\n"
                                   f"{indent}{fence}\n{REVIEW}\noptimax-stack: leanctx=exact"}
                self.assertEqual(guard._markers(brief), ["unscored (review)"])
                self.assertEqual(guard._scan_lines(brief, "optimax-stack:", guard._stack_value), ["leanctx=exact"])


class ReviewHostParityTests(StackCase):
    def test_name_only_review_prompt_is_codex_specific(self):
        self.manifest(("leanctx",))
        prompt = "Task name: ox_unscored_review"
        self.assertAllowed(ReviewPromptTests.prompt_payload(self, prompt, host="claude"))
        for text, host in ((prompt, "codex"), (REVIEW, "claude")):
            result = self.run_guard(ReviewPromptTests.prompt_payload(self, text, host=host))
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(json.loads(result.stdout)["decision"], "block")


class StopReceiptBudgetTests(GuardCase):
    def test_expired_receipt_budget_still_blocks_without_more_transcript_reads(self):
        import dispatch_guard as guard
        import receipt
        from unittest import mock

        engine = self.enable()
        runs = [self.prepare(engine)["run_id"] for _ in range(4)]
        projects = self.home / "projects"
        agents = projects / "p" / SESSION / "subagents"
        agents.mkdir(parents=True)
        (agents / "agent-one.jsonl").touch()
        (agents / "agent-two.jsonl").touch()
        now = [time.monotonic()]

        def slow_prompt(*args, **kwargs):
            now[0] += 1.0
            return None

        with mock.patch.object(time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(receipt, "_claude_projects", return_value=projects), \
                mock.patch.object(receipt, "_claude_initial_prompt", side_effect=slow_prompt) as read:
            output = guard._output(StopHookTests.stop(self), self.env)
        self.assertEqual(output["decision"], "block")
        for run_id in runs:
            self.assertIn("--no-helper-id abandon " + run_id, output["reason"])
        self.assertEqual(read.call_count, 1)


class CrossLedgerTokenTests(GuardCase):
    def test_foreign_token_in_another_ledger_is_diagnosed_but_never_accepted(self):
        own = self.prepare_codex(self.enable_codex())
        other_session = "sess-other"
        other = self.prepare_codex(self.enable_codex(other_session, user="bob"), other_session)
        self.assertAllowed(self.codex_payload(task_name=own["task_name_marker"]))
        reason = self.denial(self.codex_payload(task_name=other["task_name_marker"]))
        self.assertIn("Marker run %s belongs to another session." % other["run_id"][:12], reason)
        self.assertNotIn(other["run_id"], reason)
class WindowsPrepareShellTests(unittest.TestCase):
    def test_prepare_correction_labels_powershell_and_preserves_json(self):
        from unittest import mock
        import dispatch_guard

        request = json.dumps({"platform": "claude", "model": "model'one\\path"}, separators=(",", ":"))
        with mock.patch.object(dispatch_guard.os, "name", "nt"):
            lines = dispatch_guard._stdin_lines("python3 -I -B script.py", "prepare", request,
                                                dispatch_guard.os.name == "nt")
        self.assertIn("PowerShell", lines[0])
        # fh/F-P4a2-3: the other-shells route must not point at the PowerShell
        # prepare_json_template; it names a request file instead.
        self.assertIn("request file", lines[0])
        self.assertNotIn("prepare_json_template", lines[0])
        command = lines[1]
        prefix, raw = command.split(" --% ", 1)
        self.assertTrue(prefix.endswith(" prepare --json"))
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            self.assertEqual(json.loads(_hostcase.split(raw)[0]), json.loads(request))
            self.assertEqual(len(_hostcase.split(raw)), 1)

    def test_prepare_correction_diverts_on_delayed_expansion_but_prints_quotes(self):
        # AV6: the divert set follows _quote's _WINDOWS_UNSAFE (delayed-expansion '!' included), except
        # '"' -- list2cmdline escapes it for the --% line and every JSON request holds one.
        from unittest import mock
        import dispatch_guard

        for char in ("!", "%", "$", "`"):
            with self.subTest(char=char):
                request = json.dumps({"platform": "claude", "model": "model%sone" % char},
                                     separators=(",", ":"))
                with mock.patch.object(dispatch_guard.os, "name", "nt"):
                    lines = dispatch_guard._stdin_lines("python3 -I -B script.py", "prepare", request,
                                                        dispatch_guard.os.name == "nt")
                self.assertEqual(lines, ["Run python3 -I -B script.py status, fill in its JSON with a request file, "
                                         "or use a request file instead of prepare_json_template."])
        request = json.dumps({"platform": "claude", "model": 'mo"del'}, separators=(",", ":"))
        with mock.patch.object(dispatch_guard.os, "name", "nt"):
            lines = dispatch_guard._stdin_lines("python3 -I -B script.py", "prepare", request,
                                                dispatch_guard.os.name == "nt")
        self.assertEqual(len(lines), 2)
        self.assertIn(" --% ", lines[1])


class WindowsDelayedExpansionTests(unittest.TestCase):
    def test_recovery_paths_with_exclamation_use_placeholders(self):
        from unittest import mock
        import dispatch_guard

        with mock.patch.object(dispatch_guard.os, "name", "nt"):
            command = dispatch_guard._base_command(r"C:\work\!NAME!\project", "session", r"C:\!NAME!\scripts", "alice", dispatch_guard.os.name == "nt")
        self.assertNotIn("!NAME!", command)
        self.assertIn("<project-root>", command)
        self.assertIn("<skill scripts dir>/performance.py", command)
        self.assertEqual(dispatch_guard._quote("/work/!NAME!/project", "<p>", False),
                         "'/work/!NAME!/project'")


class TildeCodexHomeGuardTests(GuardCase):
    """PXa-5: a literal CODEX_HOME=~/.codex-alt root names the expanded sessions directory."""

    def test_the_codex_sessions_root_expands_a_tilde_override(self):
        from unittest import mock
        import dispatch_guard
        home = Path(self.temp.name) / "home"
        (home / ".codex-alt" / "sessions").mkdir(parents=True)
        with mock.patch.dict(dispatch_guard.os.environ, {"HOME": str(home)}):
            tilde = dispatch_guard._codex_sessions_root({"CODEX_HOME": "~/.codex-alt"})
            absolute = dispatch_guard._codex_sessions_root({"CODEX_HOME": str(home / ".codex-alt")})
        self.assertEqual(tilde, absolute)
        self.assertTrue(tilde.endswith(os.path.join("sessions")))
        self.assertNotIn("~", tilde)


class WindowsCorruptLedgerRecoveryTests(GuardCase):
    """PXb-6: on Windows the damaged-ledger recovery commands quote --user/--session; parse them host-aware."""

    def _windows_reason(self, name, session):
        import dispatch_guard
        directory = self.root / "model-perf"
        directory.mkdir(exist_ok=True)
        target = directory / "shafqat-rt076a-model-perf.csv"
        target.write_bytes((FIXTURES / ("ledger-c12-%s.csv" % name)).read_bytes())
        scan = dispatch_guard._scan(target.read_text(encoding="utf-8"), session, ())
        holder = dispatch_guard._Holder(str(target), scan, session)
        return dispatch_guard._deny_reason(str(self.root), session, str(SCRIPTS), "claude",
                                            [holder], [(None, {}, [])], windows=True)

    def test_windows_recovery_commands_accept_placeholders_for_unsafe_or_long_paths(self):
        # F-PXb-1: _quote placeholders an unsafe (>300/%/$/!/`/") root or script
        # path on Windows; the recovery test must accept that word (and the
        # multi-word <skill scripts dir>/performance.py placeholder) instead of
        # pinning the raw paths at fixed slices. Run the existing recovery
        # checks against unsafe and long roots so both spellings are covered.
        import dispatch_guard
        original_root = self.root
        try:
            for label, unsafe in (("percent", "b 100%"),
                                  ("long", "/".join(["a" * 100] * 4))):
                with self.subTest(case=label):
                    parent = Path(self.temp.name) / unsafe
                    try:
                        parent.mkdir(parents=True, exist_ok=True)
                        self.root = parent / "project"
                        self.root.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        if os.name == 'nt' and getattr(exc, 'winerror', None) in (3, 206):
                            self.skipTest('host cannot create ordinary long paths: %s' % exc)
                        raise
                    self.assertEqual(
                        dispatch_guard._quote(str(self.root), "<project-root>", windows=True),
                        "<project-root>", label)
                    self.test_windows_recovery_commands_carry_the_exact_user_and_session()
        finally:
            self.root = original_root

    def test_windows_recovery_long_path_mkdir_winerror_skips_instead_of_erroring(self):
        # Simulate a Windows host without long-path support: the module os
        # reports "nt" and only the long parent's mkdir fails (winerror 206).
        # The long case must skip while the percent case still runs its
        # assertions, instead of the OSError escaping as an error.
        import types

        injected = OSError("The specified path is too long")
        injected.winerror = 206
        real_mkdir = Path.mkdir
        long_suffix = "/".join(["a" * 100] * 4)

        def fake_mkdir(self_path, *args, **kwargs):
            if long_suffix in str(self_path).replace("\\", "/"):
                raise injected
            return real_mkdir(self_path, *args, **kwargs)

        carry_calls = []
        real_carry = type(self).test_windows_recovery_commands_carry_the_exact_user_and_session

        def counting_carry(instance):
            carry_calls.append(str(instance.root))
            return real_carry(instance)

        fake_os = types.SimpleNamespace(**vars(os))
        fake_os.name = "nt"
        suite = unittest.TestSuite()
        suite.addTest(type(self)("test_windows_recovery_commands_accept_placeholders_for_unsafe_or_long_paths"))
        result = unittest.TestResult()
        with patch.dict(globals(), {"os": fake_os}), \
                patch.object(Path, "mkdir", fake_mkdir), \
                patch.object(type(self), "test_windows_recovery_commands_carry_the_exact_user_and_session", counting_carry):
            suite.run(result)
        self.assertEqual(result.failures, [], "percent case must still pass: %s" % (result.failures,))
        self.assertEqual(result.errors, [], "long mkdir must skip, not error: %s" % (result.errors,))
        self.assertEqual(len(result.skipped), 1, "long case must skip once: %r" % (result.skipped,))
        self.assertIn("host cannot create ordinary long paths", result.skipped[0][1])
        self.assertEqual(len(carry_calls), 1, "percent case must still run its assertions: %r" % (carry_calls,))
        self.assertIn("b 100%", carry_calls[0])

    def test_windows_recovery_commands_carry_the_exact_user_and_session(self):
        from unittest import mock
        for letter in ("a", "b"):
            session = "sess-C12%s-other-session-bad-enabled" % letter
            with self.subTest(session=session):
                reason = self._windows_reason("other-session-bad-enabled", session)
                self.assertIn("model-perf/shafqat-rt076a-model-perf.csv has a damaged row", reason)
                lines = [line for line in reason.splitlines() if line.rstrip().endswith((" doctor", " off"))]
                self.assertEqual([line.rsplit(" ", 1)[-1] for line in lines], ["doctor", "off"], reason)
                with mock.patch.object(_hostcase, "is_windows", return_value=True):
                    import dispatch_guard
                    argv = [_hostcase.split(line) for line in lines]
                    script_words = _hostcase.split(dispatch_guard._quote(
                        str(PERFORMANCE), "<skill scripts dir>/performance.py", windows=True))
                    root_word = _hostcase.split(dispatch_guard._quote(
                        str(self.root), "<project-root>", windows=True))[0]
                for item in argv:
                    self.assertEqual(item[:3], ["python3", "-I", "-B"])
                    self.assertEqual(item[3:3 + len(script_words)], script_words)
                    root_at = item.index("--root")
                    self.assertEqual(root_at, 3 + len(script_words))
                    self.assertEqual(item[root_at:root_at + 2], ["--root", root_word])
                    self.assertEqual(item[root_at + 2:root_at + 6],
                                     ["--user", "shafqat-rt076a", "--session", session])
                self.assertNotIn("prepare", reason)


class NoHelperIdStopTextTests(GuardCase):
    """CO-CARRY: the Stop reason must keep the Claude-vs-Codex distinction within the 3000-character budget."""

    def test_stop_reason_distinguishes_claude_id_from_codex_token(self):
        self.prepare(self.enable())
        result = self.run_guard({"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "Stop",
                                 "stop_hook_active": False,
                                 "transcript_path": "/home/x/.claude/projects/p/%s.jsonl" % SESSION})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.strip(), "expected a Stop block")
        reason = json.loads(result.stdout)["reason"]
        for needle in ("Claude has no agent ID to block by",
                       "a Codex token message can still be denied"):
            self.assertIn(needle, reason)
        self.assertNotIn("it cannot block follow-ups by helper ID", reason)
        self.assertLessEqual(len(reason), 3000, reason)


if __name__ == "__main__":
    unittest.main()
