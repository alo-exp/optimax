"""Read-only PreToolUse dispatch guard: deny a helper dispatch in an enabled session without a prepared run marker."""
import csv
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
GUARD = SCRIPTS / "dispatch_guard.py"
PERFORMANCE = SCRIPTS / "performance.py"
sys.path.insert(0, str(SCRIPTS))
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
CLAUDE_FIRST_EXAMPLE = {"platform": "claude", "role": "executor", "tier": "low",
                        "models": {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5",
                                   "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"},
                        "available_steps": list(range(8))}
CODEX_FIRST_EXAMPLE = {"platform": "codex", "role": "executor", "tier": "low",
                       "models": {"terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol"},
                       "available_steps": list(range(7))}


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

    def set_launch_effort(self, run, effort):
        """Rewrite one launch row's effort in place (the shipped ladder has no xhigh Codex rung at the start)."""
        with self.ledger().open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        for row in rows:
            if row[3] == "launch" and row[8] == run["run_id"]:
                row[-1] = json.dumps(dict(json.loads(row[-1]), effort=effort), sort_keys=True)
        with self.ledger().open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)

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
        self.assertLessEqual(len(reason.splitlines()), 6, reason)
        self.assertLessEqual(len(reason), 1536, reason)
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

    def test_mcp_tool_ending_in_spawn_agent_is_not_codex(self):
        self.enable_codex()
        self.prepare_codex()
        for tool in ("mcp__foo__spawn_agent", "mcp__codex__spawn_agent", "my_spawn_agent", "xspawn_agent"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.codex_payload(tool=tool))
                self.assertAllowed(self.payload(tool=tool, shape="claude"))

    def test_claude_prefers_claude_project_dir_over_payload_cwd(self):
        self.enable()
        empty = self.root.parent / "empty-project"
        empty.mkdir()
        self.assertAllowed(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(empty)))
        self.denial(self.payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))

    def test_nested_helper_keys_allow_the_dispatch(self):
        self.enable()
        for key in ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path"):
            for tool in ("Agent", CODEX_TOOL):
                with self.subTest(key=key, tool=tool):
                    data = self.payload(tool=tool, **{key: "helper-1"})
                    self.assertAllowed(data)
            with self.subTest(key=key, value="falsy"):
                self.denial(self.payload(**{key: ""}))

    def test_partial_stdin_after_an_idle_gap_is_not_parsed_early(self):
        self.enable()
        raw = json.dumps(self.payload())
        cut = len(raw) // 2
        child = subprocess.Popen([sys.executable, "-I", "-B", str(GUARD)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, text=True)
        child.stdin.write(raw[:cut])
        child.stdin.flush()
        time.sleep(1.6)  # longer than the old 1 s idle cutoff
        child.stdin.write(raw[cut:])
        child.stdin.close()
        out, err = child.communicate(timeout=30)
        self.assertEqual((child.returncode, err), (0, ""))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_incomplete_json_that_never_completes_allows(self):
        self.enable()
        raw = json.dumps(self.payload())
        child = subprocess.Popen([sys.executable, "-I", "-B", str(GUARD)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, text=True)
        child.stdin.write(raw[:len(raw) // 2])
        child.stdin.close()
        out, err = child.communicate(timeout=30)
        self.assertEqual((child.returncode, out, err), (0, "", ""))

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
        self.assertIn("--root %s" % shlex.quote(str(self.root)), reason)
        self.assertIn("--user alice", reason)
        self.assertIn("--session " + SESSION, reason)
        self.assertIn("optimax-run: <run_id>", reason)
        self.assertIn("optimax-run: unscored (review|research|native|controller-error)", reason)

    def test_command_quotes_user_session_and_root(self):
        odd = self.root.parent / "my proj's $dir"
        odd.mkdir()
        engine = Engine(odd, "alice")
        engine.set_enabled(SESSION, True, platform="claude")
        data = self.payload()
        data["cwd"] = str(odd)
        reason = self.denial(data)
        self.assertIn("--root %s" % shlex.quote(str(odd)), reason)
        self.assertIn("--user alice --session %s prepare" % SESSION, reason)
        self.assertEqual(shlex.split(reason.splitlines()[1])[4:8], ["--root", str(odd), "--user", "alice"])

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

    def test_marker_inside_list_item_or_quote_does_not_count(self):
        run = self.prepare(self.engine_)
        for prefix in ("- ", "* ", "+ ", "> ", ">", "  - ", "1. ", "`", "# "):
            with self.subTest(prefix=prefix):
                self.denial(self.payload(brief="intro\n%soptimax-run: %s\n" % (prefix, run["run_id"])))
        self.denial(self.payload(brief="intro\n- optimax-run: unscored (controller-error)\n"))

    def test_marker_line_tolerates_only_whitespace(self):
        run = self.prepare(self.engine_)
        for line in ("optimax-run: %s", "  optimax-run: %s  ", "\toptimax-run:   %s\t", "optimax-run:%s"):
            with self.subTest(line=line):
                self.assertAllowed(self.payload(brief="intro\n" + line % run["run_id"] + "\nmore"))

    def test_codex_reservation_does_not_satisfy_a_claude_dispatch(self):
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        run = self.prepare_codex(self.engine_)
        reason = self.denial(self.payload(brief="optimax-run: " + run["run_id"]))
        self.assertIn("another platform", reason)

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
        for category in CATEGORIES:
            with self.subTest(category=category):
                self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)\ny" % category, "Explore"))
        self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (controller-error)\ny", "general-purpose"))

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


class ClaudeUnscoredTests(GuardCase):
    def setUp(self):
        super().setUp()
        self.engine_ = self.enable()

    def test_model_without_marker_is_denied(self):
        self.prepare(self.engine_)  # a pending reservation does not stand in for the brief marker
        data = self.claude_payload()
        self.assertEqual(data["tool_input"]["model"], "haiku")
        self.denial(data)

    def test_review_research_and_native_need_a_read_only_agent_type(self):
        for category in ("review", "research", "native"):
            for subagent_type in ("general-purpose", "Bash", "", "worker", None):
                with self.subTest(category=category, subagent_type=subagent_type):
                    reason = self.denial(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))
                    self.assertIn("This agent type can edit files: prepare it, or use a read-only agent type (Explore, Plan)",
                                  reason)

    def test_review_research_and_native_allowed_for_read_only_types(self):
        for category in ("review", "research", "native"):
            for subagent_type in READ_ONLY_TYPES + ("explore", "PLAN", "Web-Fetch"):
                with self.subTest(category=category, subagent_type=subagent_type):
                    self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (%s)" % category, subagent_type))

    def test_controller_error_unaffected_by_agent_type(self):
        for subagent_type in ("general-purpose", None, "Explore", "worker"):
            with self.subTest(subagent_type=subagent_type):
                self.assertAllowed(self.claude_payload("x\noptimax-run: unscored (controller-error)", subagent_type))

    def test_prepared_marker_unaffected_by_agent_type(self):
        run = self.prepare(self.engine_)
        self.assertAllowed(self.claude_payload("optimax-run: " + run["run_id"], "general-purpose"))

    def test_deny_text_is_claude_specific(self):
        reason = self.denial(self.claude_payload())
        lines = reason.splitlines()
        self.assertIn("prepare <request.json>", lines[1])
        self.assertEqual(lines[3], "Then put `optimax-run: <run_id>` on its own line in the brief.")
        self.assertEqual(len(lines), 5, reason)
        self.assertEqual(lines[-1],
                         "Only for a non-implementation helper: `optimax-run: unscored (review|research|native|controller-error)`; "
                         "review, research and native need a read-only agent type (Explore, Plan, claude-code-guide, web-fetch).")
        self.assertNotIn("ox_", reason)

    def test_first_dispatch_example_is_concrete(self):
        self.assertEqual(json.loads(self.denial(self.claude_payload()).splitlines()[2]), CLAUDE_FIRST_EXAMPLE)

    def test_request_example_reuses_the_session_launch_models(self):
        self.prepare(self.engine_)
        filled = json.loads(self.denial(self.claude_payload()).splitlines()[2])
        self.assertEqual((filled["platform"], filled["models"], filled["available_steps"]),
                         ("claude", MODELS, STEPS))
        self.assertEqual((filled["role"], filled["tier"]), ("<executor|advisor>", "<low|medium|high|design>"))

    def test_problem_line_sits_between_instructions_and_escape(self):
        lines = self.denial(self.claude_payload("optimax-run: " + "0" * 32)).splitlines()
        self.assertEqual(len(lines), 6)
        self.assertIn("unknown", lines[4])
        self.assertTrue(lines[5].startswith("Only for a non-implementation helper"))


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
                     "worker-ox_%s" % run["run_id"][:12], "ox_%s_label" % run["run_id"][:12]):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_token_match_does_not_check_model_or_effort(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.codex_payload(task_name=self.name_for(run), model="other-model", effort="max"))

    def test_token_for_every_codex_tool_name(self):
        run = self.prepare_codex(self.engine_)
        for tool in ("spawn_agent", CODEX_TOOL):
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
        data = dict(json.loads(launch[-1]), run_id=twin)
        with self.ledger().open("a", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerow(launch[:8] + [twin, launch[9], json.dumps(data, sort_keys=True)])
        self.assertIn("ambiguous", self.denial(self.codex_payload(task_name=self.name_for(run))))

    def test_token_is_case_sensitive_lowercase_hex_of_twelve(self):
        run = self.prepare_codex(self.engine_)
        short = "ox_" + run["run_id"][:11] + "_x"
        upper = "ox_" + run["run_id"][:12].upper() + "_x"
        for name in {short, upper}:  # (upper equals the real token only when the prefix is all digits)
            if name == "ox_" + run["run_id"][:12] + "_x":
                continue
            with self.subTest(name=name):  # no ox_ token, so the Rule 2 fallback applies and the mismatch denies
                self.denial(self.codex_payload(task_name=name, model="other-model", effort="max"))

    def test_non_string_task_name_present_is_denied_even_with_matching_model(self):
        run = self.prepare_codex(self.engine_)
        for value in (["ox_x"], 5, "", None):
            with self.subTest(value=value):
                data = self.codex_payload(model=run["model_id"], effort=run["effort"])
                data["tool_input"]["task_name"] = value
                self.denial(data)

    def test_token_of_a_claude_reservation_is_denied_on_codex(self):
        self.engine_.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run), model=run["model_id"], effort=run["effort"]))
        self.assertIn("another platform", reason)

    # ------------------------------------------------------------ escape
    def test_unscored_task_names_allowed(self):
        for name in ("ox_unscored_review", "ox_unscored_research", "ox_unscored_review_2", "ox_unscored_research_10"):
            with self.subTest(name=name):
                self.assertAllowed(self.codex_payload(task_name=name))

    def test_unscored_lookalikes_denied(self):
        for name in ("ox_unscored_native", "ox_unscored", "ox_unscored_misc", "unscored_review",
                     "ox_unscored_researcher", "ox_unscored_controller_error", "xox_unscored_review",
                     "ox_unscored_review_", "ox_unscored_review_x", "ox_unscored_review_2_extra",
                     "ox_unscored_reviewer", "worker-ox_unscored_review", "/root/ox_unscored_review",
                     "ox_unscored_review\nx", "OX_UNSCORED_REVIEW"):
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

    def test_bad_readable_marker_is_not_reported_on_codex(self):
        reason = self.denial(self.codex_payload(message="optimax-run: " + "0" * 32))
        self.assertNotIn("optimax-run", reason)
        self.assertNotIn("unknown", reason)

    def test_non_dict_tool_input_fails_open_on_codex(self):
        data = self.codex_payload()
        data["tool_input"] = "spawn"
        self.assertAllowed(data)

    # ------------------------------------------------------------ Rule 2
    def anonymous(self, model=None, effort=None, **extra):
        """A spawn whose payload has no task_name key at all (the only shape the model+effort fallback serves)."""
        return self.codex_payload(task_name=None, model=model, effort=effort, **extra)

    def test_model_and_effort_match_allowed_when_task_name_key_is_absent(self):
        run = self.prepare_codex(self.engine_)
        self.assertAllowed(self.anonymous(model=run["model_id"], effort=run["effort"]))
        self.assertAllowed(self.anonymous(model="  " + run["model_id"].upper() + " ", effort=run["effort"].upper()))

    def test_task_name_key_present_never_uses_the_model_effort_fallback(self):
        run = self.prepare_codex(self.engine_)
        for name in ("worker", "", "ox_short", "label"):
            with self.subTest(name=name):
                self.denial(self.codex_payload(task_name=name, model=run["model_id"], effort=run["effort"]))

    def test_model_or_effort_mismatch_denied(self):
        run = self.prepare_codex(self.engine_)
        self.denial(self.anonymous(model="sol-test", effort=run["effort"]))
        self.denial(self.anonymous(model=run["model_id"], effort="max"))
        self.denial(self.anonymous(model="sol-test", effort="max"))

    def test_effort_normalization(self):
        run = self.prepare_codex(self.engine_)
        self.set_launch_effort(run, "xhigh")
        for spelling in ("x-high", "xhigh", "Extra High", "XHigh", "extra_high", "X High", "EXTRA-HIGH"):
            with self.subTest(spelling=spelling):
                self.assertAllowed(self.anonymous(model=run["model_id"], effort=spelling))
        for spelling in ("high", "max", "medium", "ultrahigh"):
            with self.subTest(spelling=spelling):
                self.denial(self.anonymous(model=run["model_id"], effort=spelling))
        self.set_launch_effort(run, "extra high")
        self.assertAllowed(self.anonymous(model=run["model_id"], effort="xhigh"))

    def test_med_means_medium(self):
        run = self.prepare_codex(self.engine_, tier="medium")
        self.assertEqual(run["effort"], "medium")
        for spelling in ("med", "Medium", "MED"):
            with self.subTest(spelling=spelling):
                self.assertAllowed(self.anonymous(model=run["model_id"], effort=spelling))

    def test_missing_model_or_effort_is_denied_when_task_name_key_is_absent(self):
        run = self.prepare_codex(self.engine_)
        for model, effort in ((None, None), (run["model_id"], None), (None, run["effort"]), (5, "low"), ("x", ["low"]),
                              (None, ""), ("", run["effort"]), ("  ", "  ")):
            with self.subTest(model=model, effort=effort):
                self.denial(self.anonymous(model=model, effort=effort))

    def test_missing_fields_without_pending_run_denied(self):
        self.denial(self.anonymous())
        self.denial(self.anonymous(model="terra-test", effort="low"))

    def test_assessed_only_denied(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        self.denial(self.anonymous())
        self.denial(self.anonymous(model=run["model_id"], effort=run["effort"]))

    def test_other_session_run_does_not_count(self):
        other = self.enable_codex("sess-other")
        run = self.prepare_codex(other, "sess-other")
        self.denial(self.anonymous())
        self.denial(self.anonymous(model=run["model_id"], effort=run["effort"]))

    def test_stale_generation_run_does_not_count(self):
        run = self.prepare_codex(self.engine_)
        self.engine_.set_enabled(SESSION, False)
        self.engine_.set_enabled(SESSION, True, platform="codex")
        self.denial(self.anonymous())
        self.denial(self.anonymous(model=run["model_id"], effort=run["effort"]))

    def test_claude_reservation_never_satisfies_codex_spawn(self):
        self.engine_.set_enabled(SESSION, True, platform="claude")
        run = self.prepare(self.engine_)
        self.denial(self.anonymous())
        self.denial(self.anonymous(model=run["model_id"], effort=run["effort"]))
        self.denial(self.anonymous(model="haiku-test", effort="xhigh"))
        self.denial(self.codex_payload(task_name="worker", model="haiku-test", effort="xhigh"))

    def test_pending_among_assessed_allows(self):
        first = self.prepare_codex(self.engine_)
        second = self.prepare_codex(self.engine_)
        self.assess(first, self.engine_, "exec-a")
        self.assertAllowed(self.anonymous(model=second["model_id"], effort=second["effort"]))

    def test_claude_dispatch_gets_no_rule_two_fallback(self):
        run = self.prepare_codex(self.engine_)
        data = self.claude_payload()
        data["tool_input"]["reasoning_effort"] = run["effort"]
        data["tool_input"]["model"] = run["model_id"]
        self.denial(data)

    # ------------------------------------------------------------ deny text
    def test_deny_text_is_codex_specific(self):
        reason = self.denial(self.codex_payload())
        lines = reason.splitlines()
        self.assertEqual(len(lines), 5, reason)
        self.assertIn("--root %s" % shlex.quote(str(self.root)), lines[1])
        self.assertIn("--session " + SESSION, lines[1])
        self.assertTrue(lines[1].endswith("prepare <request.json>"))
        self.assertEqual(lines[3], "Then name the task `ox_<first 12 of run_id>_<label>` (task_name_marker in the prepare "
                                   "output); Codex hides the brief from hooks.")
        self.assertEqual(lines[4], "Read-only review and research helpers are documented in the optimax skill")
        self.assertNotIn("optimax-run:", reason)
        self.assertNotIn("unscored", reason)
        self.assertNotIn("controller", reason)

    def test_codex_deny_text_never_ends_with_a_period(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        cases = [self.codex_payload(), self.codex_payload(task_name=self.name_for(run)),
                 self.codex_payload(task_name="ox_0123456789ab_x"), self.anonymous(),
                 self.anonymous(model="sol-test", effort="max"), self.codex_payload(task_name="ox_unscored_researcher")]
        for data in cases:
            with self.subTest(task_name=data["tool_input"].get("task_name")):
                self.assertFalse(self.denial(data).endswith("."))

    def test_codex_command_quotes_root(self):
        odd = self.root.parent / "it's here"
        odd.mkdir()
        Engine(odd, "alice").set_enabled(SESSION, True, platform="codex")
        data = self.codex_payload()
        data["cwd"] = str(odd)
        self.assertIn("--root %s" % shlex.quote(str(odd)), self.denial(data))

    def test_codex_prefers_payload_cwd_over_inherited_claude_project_dir(self):
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        self.denial(self.codex_payload(), env=dict(self.env, CLAUDE_PROJECT_DIR=str(elsewhere)))

    def test_codex_falls_back_to_claude_project_dir_without_a_usable_cwd(self):
        data = self.codex_payload()
        data["cwd"] = str(self.root.parent / "missing")
        self.denial(data, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.root)))

    def test_codex_deny_with_problem_line_has_no_brief_marker_text(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        reason = self.denial(self.codex_payload(task_name=self.name_for(run)))
        lines = reason.splitlines()
        self.assertEqual(len(lines), 6, reason)
        self.assertIn("assessed", lines[4])
        self.assertNotIn("optimax-run:", reason)

    def test_first_dispatch_example_is_concrete(self):
        self.assertEqual(json.loads(self.denial(self.codex_payload()).splitlines()[2]), CODEX_FIRST_EXAMPLE)

    def test_request_example_reuses_the_session_launch_models(self):
        run = self.prepare_codex(self.engine_)
        self.assess(run, self.engine_)
        filled = json.loads(self.denial(self.codex_payload()).splitlines()[2])
        self.assertEqual((filled["platform"], filled["models"], filled["available_steps"]),
                         ("codex", CODEX_MODELS, list(range(7))))

    def test_codex_zero_writes(self):
        run = self.prepare_codex(self.engine_)
        cases = [self.codex_payload(), self.codex_payload(task_name=self.name_for(run)),
                 self.codex_payload(task_name="ox_unscored_review"),
                 self.anonymous(model=run["model_id"], effort=run["effort"])]
        before = self.tree()
        for data in cases:
            self.run_guard(data)
        self.assertEqual(self.tree(), before)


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
