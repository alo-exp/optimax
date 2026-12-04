"""Read-only PreToolUse dispatch guard: deny a helper dispatch in an enabled session without a prepared run marker."""
import csv
import io
import json
import os
from pathlib import Path
import shlex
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
CATEGORIES = ("review", "research", "native", "controller-error")
CODEX_MODELS = {"terra": "terra-test", "sol": "sol-test"}
CODEX_TOOL = "collaborationspawn_agent"
ENCRYPTED = "gAAAAABp" + "x7Qe_-" * 40
READ_ONLY_TYPES = ("Explore", "Plan", "claude-code-guide", "web-fetch")
LEDGER_HEADER = ["schema_version", "sequence", "timestamp", "event_type", "user_id", "platform", "role", "tier", "run_id",
                 "epoch", "data"]
REQUEST_PATH = "/tmp/optimax-request.json"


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
        self.assertLessEqual(len(reason.splitlines()), 12, reason)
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
        argv = shlex.split(next(line for line in reason.splitlines() if line.endswith(" prepare " + REQUEST_PATH)))
        self.assertEqual(argv, ["python3", "-I", "-B", str(PERFORMANCE), "--root", str(self.root), "--user", "alice",
                                "--session", SESSION, "prepare", REQUEST_PATH])
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertIn("optimax-run: unscored (review|research|controller-error)", reason)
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
                self.assertIn("unscored (review|research|controller-error)", reason)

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
                    run = self.prepare_codex(self.engine_) if tool.endswith("spawn_agent") else self.prepare(self.engine_)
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
        for category in CATEGORIES:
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

    def test_review_and_controller_error_unaffected_by_agent_type(self):
        for category in ("review", "controller-error"):
            for subagent_type in ("general-purpose", None, "Explore"):
                with self.subTest(category=category, subagent_type=subagent_type):
                    self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))

    def test_prepared_marker_unaffected_by_agent_type(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.claude_payload("optimax-run: " + run["run_id"], "general-purpose"))

    def test_deny_text_is_claude_specific(self):
        reason = self.denial(self.claude_payload())
        lines = reason.splitlines()
        self.assertEqual(lines[1], "cat > %s <<'EOF'" % REQUEST_PATH)
        self.assertEqual(lines[3], "EOF")
        self.assertTrue(lines[4].endswith(" prepare " + REQUEST_PATH), lines[4])
        self.assertEqual(lines[5], "Then put the run_id from its output on its own line in the brief, exactly:")
        self.assertEqual(lines[6], "optimax-run: <run_id>")
        self.assertEqual(lines[7], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[8], "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
                                   "claude-code-guide or web-fetch), use instead: "
                                   "optimax-run: unscored (review|research|controller-error)")
        self.assertTrue(lines[9].startswith("Stop the guard for this session: python3 -I -B "), lines[9])
        self.assertTrue(lines[9].endswith(" --session %s off" % SESSION), lines[9])
        self.assertEqual(len(lines), 10, reason)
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
        self.assertEqual(len(lines), 11)
        self.assertEqual(lines[8], "Marker run %s is unknown in model-perf/alice-model-perf.csv; copy the run_id from the "
                                   "prepare output exactly." % ("0" * 32))
        self.assertTrue(lines[9].startswith("Only for a non-implementation helper"))
        self.assertTrue(lines[10].startswith("Stop the guard for this session: "))

    def test_problem_lines(self):
        run = self.prepare(self.engine_)
        self.assess(run, self.engine_)
        for brief, expected in (
                ("optimax-run: unscored", "`optimax-run: unscored` needs a category: review, research or controller-error."),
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
        for line in (line for line in reason.splitlines() if line.endswith((" prepare " + REQUEST_PATH, " off"))):
            argv = shlex.split(line.replace("Stop the guard for this session: ", ""))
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
        self.assertIn("unknown", self.denial(self.codex_payload(task_name=self.name_for(run))))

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
        for name in ("ox_unscored_review", "ox_unscored_research", "ox_unscored_controller_error",
                     "/root/ox_unscored_review_pass2"):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_unscored_native_and_bare_denied(self):
        for name in ("ox_unscored_native", "ox_unscored", "ox_unscored_misc", "unscored_review"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))

    def test_readable_brief_marker_still_wins_on_codex(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.codex_payload(message="intro\noptimax-run: %s\n" % run["run_id"]))

    def test_valid_task_name_wins_over_a_bad_readable_marker(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.codex_payload(task_name=self.name_for(run), message="optimax-run: " + "0" * 32))
        self.assertAllowed(self.codex_payload(task_name="ox_unscored_review", message="optimax-run: unscored"))

    def test_bad_readable_marker_denied_without_fallback_run(self):
        reason = self.denial(self.codex_payload(message="optimax-run: " + "0" * 32))
        self.assertIn("unknown", reason)

    # ------------------------------------------------------------ Rule 2 is gone (0.7.6)
    def test_model_and_effort_match_no_longer_allows(self):
        run = self.prepare_codex(self.engine_)
        reason = self.denial(self.codex_payload(model=run["model_id"], effort=run["effort"]))
        self.assertIn("ox_%s_<label>" % run["run_id"][:12], reason)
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
        self.assertIn("ox_%s_<label>" % second["run_id"][:12], reason)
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
        self.assertEqual(len(lines), 9, reason)
        self.assertEqual(lines[1], "cat > %s <<'EOF'" % REQUEST_PATH)
        self.assertEqual(json.loads(lines[2])["platform"], "codex")
        self.assertEqual(lines[3], "EOF")
        argv = shlex.split(lines[4])
        self.assertEqual(argv[4:], ["--root", str(self.root), "--user", "alice", "--session", SESSION, "prepare",
                                    REQUEST_PATH])
        self.assertEqual(lines[5], "Then name the task `ox_<first 12 of run_id>_<label>` (task_name_marker in the prepare "
                                   "output); Codex hides the brief from hooks.")
        self.assertEqual(lines[6], 'For an advisor run use "role":"advisor" and omit "tier".')
        self.assertEqual(lines[7], "Only for a non-implementation helper: name it `ox_unscored_review`, "
                                   "`ox_unscored_research` or `ox_unscored_controller_error`.")
        self.assertTrue(lines[8].startswith("Stop the guard for this session: "), lines[8])
        self.assertNotIn("optimax-run:", reason)

    def test_codex_deny_with_pending_runs_names_the_task_to_use(self):
        run = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertEqual(lines[1], "Name this task ox_%s_<label> (pending: executor low, terra-test low); Codex hides the "
                                   "brief from hooks, so the task name is the marker." % run["run_id"][:12])
        self.assertTrue(lines[2].startswith("Only for a non-implementation helper: name it `ox_unscored_review`"), lines[2])
        self.assertTrue(lines[3].startswith("For another run, prepare it first: python3 -I -B "), lines[3])
        self.assertTrue(lines[3].endswith(" prepare <request.json>"), lines[3])
        self.assertTrue(lines[4].startswith("Stop the guard for this session: "), lines[4])
        self.assertEqual(len(lines), 5)

    def test_codex_deny_lists_several_pending_runs(self):
        first = self.prepare_codex(self.engine_)
        second = self.prepare_codex(self.engine_)
        lines = self.denial(self.codex_payload(task_name="goodbye")).splitlines()
        self.assertTrue(lines[1].startswith("Name this task ox_%s_<label> (pending:" % first["run_id"][:12]), lines[1])
        self.assertTrue(lines[2].startswith("Or ox_%s_<label> (pending:" % second["run_id"][:12]), lines[2])

    def test_codex_deny_with_problem_line_has_no_brief_marker_text(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run)))
        lines = reason.splitlines()
        self.assertEqual(len(lines), 10, reason)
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
        for name in (t, t + "_", t + "_label", t + "_Mixed-Case_9", "/root/" + t + "_tests", "a/b/" + t + "_x",
                     t + "_" + "a" * 64):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))
        for name in ("worker-" + t, "b" + t, "x_" + t + "_y", t + "x", t + "_" + "a" * 65, t + "_has space",
                     t + "/x", t + "\n", t + "_x\nmore", "prefix_" + t, t[:-1]):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name))

    def test_unscored_escape_is_a_full_match(self):
        for name in ("ox_unscored_review", "ox_unscored_research", "ox_unscored_controller_error",
                     "ox_unscored_review_pass2", "/root/ox_unscored_review_pass2", "ox_unscored_review_fix_bug",
                     "ox_unscored_research_" + "a" * 48):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))
        for name in ("ox_unscored_researcher", "my_ox_unscored_review_fix_bug", "ox_unscored_controller_errorXYZ",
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
        for name in ("ox_unscored_review", "ox_unscored_controller_error"):
            with self.subTest(name=name):
                self.assertAllowed(self.worker_payload(name, "worker"))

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

    def test_codex_readable_marker_naming_a_claude_run_is_denied(self):
        reason = self.denial(self.codex_payload(message="optimax-run: " + self.claude_run["run_id"]))
        self.assertIn("was prepared for claude, not codex", reason)

    def test_codex_deny_lists_only_codex_runs(self):
        reason = self.denial(self.codex_payload(task_name="worker"))
        self.assertIn("ox_%s_<label>" % self.codex_run["run_id"][:12], reason)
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
        self.assertAllowed(self.codex_payload(task_name="ox_guard_selftest", agent_id="helper-1"))
        self.assertAllowed(self.codex_payload(task_name="ox_guard_selftest"), env=dict(self.env, OPTIMAX_GUARD="0"))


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
            self.assertEqual(item[:4], ["python3", "-I", "-B", str(PERFORMANCE)])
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
        _, result = self.run_streamed([(0, text[:half]), (1.6, text[half:])], hold=True)
        self.assertEqual(result[0], 0)
        self.assertEqual(json.loads(result[1])["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_partial_json_fails_open_at_the_total_deadline(self):
        text = json.dumps(self.payload())
        elapsed, result = self.run_streamed([(0, text[:len(text) // 2])], hold=True, limit=10)
        self.assertIsNotNone(elapsed)
        self.assertEqual(result, (0, "", ""))
        self.assertGreater(elapsed, 3.0)
        self.assertLess(elapsed, 5.5)


class ToolNameTests(GuardCase):
    """B14: Codex rules apply to a Codex tool name only; an `mcp__` namesake gets the Claude rules."""

    def setUp(self):
        super().setUp()
        self.engine_ = self.enable_codex()

    def test_mcp_spawn_agent_uses_claude_rules(self):
        codex_run = self.prepare_codex(self.engine_)
        claude_run = self.prepare(self.engine_)
        name = "mcp__srv__spawn_agent"
        reason = self.denial(self.codex_payload(task_name="ox_%s_x" % codex_run["run_id"][:12], tool=name))
        self.assertIn("optimax-run: <run_id>", reason)  # the Claude text: a task name is no marker here
        self.assertNotIn("Then name the task", reason)
        self.assertAllowed(self.payload(tool=name, shape="claude", brief="optimax-run: " + claude_run["run_id"]))

    def test_real_codex_names_use_codex_rules(self):
        run = self.prepare_codex(self.engine_)
        for tool in ("spawn_agent", CODEX_TOOL):
            with self.subTest(tool=tool):
                self.assertAllowed(self.codex_payload(task_name="ox_%s_x" % run["run_id"][:12], tool=tool))

    def test_nested_marker_must_be_a_non_empty_string(self):
        for key in ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path"):
            for value in ("helper-1", "false", "0"):
                with self.subTest(key=key, value=value):
                    self.assertAllowed(self.payload(**{key: value}))
            for value in (True, 1, ["x"], {"a": 1}, "", "   ", None, False, 0):
                with self.subTest(key=key, value=value):
                    self.denial(self.payload(**{key: value}))

    def test_real_nested_and_root_claude_payloads(self):
        fixture = self.fixture("claude-nested-no-marker")
        self.enable(fixture["session_id"])
        self.assertAllowed(fixture)
        self.denial(self.fixture("claude-root-no-marker"))
        self.assertAllowed(self.fixture("claude-nested-with-marker"))

    def test_real_nested_codex_payload_is_exempt(self):
        fixture = self.fixture("codex-nested-token-worker")
        self.enable_codex(fixture["session_id"])
        self.assertAllowed(fixture)


if __name__ == "__main__":
    unittest.main()
