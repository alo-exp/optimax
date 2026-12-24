"""Receipt finder contracts against sanitised copies of real host records.

Fixtures under tests/fixtures/receipt were produced by sanitize.py from real
Claude Code subagent transcripts and Codex child rollouts (prompts, tool payloads,
paths and account ids stripped). Variants that no real record exhibits (mixed
model, missing effort, a fresh resume prompt, truncation) are derived from those
copies inside the tests and say so. The S10 coordinator copy keeps toolEndsTurn, which
sanitize.py does not list. The nested Codex child is synthetic: a real child's record shapes
with its ids and agent paths replaced.

Fixtures under tests/fixtures/receipt/pi (a Pi models.json, two saved Pi sessions and an
OmniRoute app log) are synthetic: the record shapes follow Pi 1.7.0 and OmniRoute as observed
on 2026-12-04, with invented ids, prompts and fixture-only key strings. The Pi variants are
derived from them inside the tests.
"""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/optimax/scripts/receipt.py"
FIXTURES = ROOT / "tests/fixtures/receipt"

LIVE_SESSION = "b50e55a0-b268-4119-bc6d-d840e1fa70f7"
LIVE_AGENT = "a3e0dfe24d022cad5"
LIVE_AGENT_REL = f"-fixture-live-r2/{LIVE_SESSION}/subagents/agent-{LIVE_AGENT}"
SYNTHETIC_AGENT = "a4f0eaab09b362dea"
COMPACT_AGENT = "a3428971fc68cf888"
INTERRUPTED_AGENT = "a041151de01155b3f"
S10_SESSION = "5362ac50-85a3-44da-802a-4e12b36ea45a"  # Real: a helper that was followed up after its report.
S10_AGENT = "a30ba568381656734"
STEER_SESSION = "6f1d2c3b-4a5e-4b6c-8d7e-9f0a1b2c3d4e"  # Derived: a finished live-r2 run with a steer mid-run.
STEER_AGENT = "a6e21c9f4b7d3e801"
NESTED_ROOT = "01a2a200-1111-7000-8000-000000000001"  # Synthetic nested Codex tree.
NESTED_LEAD = "01a2a201-2222-7000-8000-000000000002"
NESTED_CHILD = "01a2a202-3333-7000-8000-000000000003"
NESTED_PATH = "/root/ox_00801b2a8cc1/ox_46fae34dbc00"
NESTED_REL = "2026/12/03/rollout-2026-12-03T04-10-00-" + NESTED_CHILD + ".jsonl"

PARENT_A = "01a237ab-ed87-7600-967b-f80e06644860"
CHILD_A = "01a237ac-986c-7a03-a1db-7372d35d4840"
PARENT_B = "01a237af-c73c-7531-b008-282ccf6286a7"
CHILD_B2 = "01a237b0-86af-7243-a844-b2e7c5719bde"
CHILD_B3 = "01a237b1-2023-7141-9b9e-c5c50380448c"
MIXED_PARENT = "01a22ec8-2cf9-7481-b10c-f67178579d51"
CHILD_A_REL = "2026/12/03/rollout-2026-12-03T03-53-07-" + CHILD_A + ".jsonl"
FIXTURE_NOW = "2026-12-03T12:00:00Z"  # Midday on the fixture's date folder, so "today" is fixed.
PI_OPUS_ID = "0b1c2d3e-0000-4000-8000-0000000000a1"  # Synthetic Pi session: claude/claude-opus-5-5, --thinking xhigh.
PI_ALIAS_ID = "0b1c2d3e-0000-4000-8000-0000000000a2"  # Synthetic Pi session: the effort-suffixed alias, three turns.
PI_OPUS_REL = f"sessions/--fixture-cwd--/2026-12-04T08-04-00-000Z_{PI_OPUS_ID}.jsonl"
PI_ALIAS_REL = f"sessions/--fixture-cwd--/2026-12-04T08-02-00-000Z_{PI_ALIAS_ID}.jsonl"
PI_RECEIPT_KEYS = {"level", "verified", "host", "gateway", "attested_model_id", "attested_effort",
                   "client_thinking_level", "upstream_model_id", "execution_id", "record_count",
                   "gateway_request_count", "source_path", "gateway_paths", "note"}
RECEIPT_KEYS = {"effective_model_id", "effective_effort", "execution_id", "source_path", "host", "record_count"}


def tree_state(root):
    state = {}
    for path in sorted(Path(root).rglob("*")):
        info = path.lstat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        state[str(path.relative_to(root))] = (info.st_mode, info.st_size, info.st_mtime_ns, digest)
    return state


def imported_top_level_names(source):
    """Top-level module names imported by source text, at any indentation.

    Relative imports (level > 0) are skipped: they name sibling modules by
    construction. Absolute sibling fallbacks appear as their own names.
    """
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                names.add(node.module.split(".")[0])
    return names


def read_records(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_records(path, records):
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


class ReceiptTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.projects = self.tmp / "projects"
        self.sessions = self.tmp / "sessions"
        shutil.copytree(FIXTURES / "claude/projects", self.projects)
        shutil.copytree(FIXTURES / "codex/sessions", self.sessions)
        self.pi = self.tmp / "pi"
        shutil.copytree(FIXTURES / "pi", self.pi)
        self.work = self.tmp / "cwd"
        self.work.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *args, tz=None, extra_env=None):
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.tmp / "home"),
               "USERPROFILE": str(self.tmp / "home")}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            env["SYSTEMROOT"] = systemroot
        if tz:
            env["TZ"] = tz
        env.update(extra_env or {})
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], cwd=self.work,
                                capture_output=True, text=True, env=env, timeout=60)
        self.raw_output = result.stdout + result.stderr
        out = self.json_object(result, result.stdout, "stdout")
        err = self.json_object(result, result.stderr, "stderr")
        return result.returncode, out, err

    @staticmethod
    def json_object(result, text, stream):
        """The one JSON object a stream holds, or None when it is empty. Any other output fails the test with its text."""
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError:
            raise AssertionError(f"exit {result.returncode}: {stream} is not one JSON object:\n{text[-2000:]}") from None

    def test_run_script_child_env_names_the_fixture_home_on_windows(self):
        # Windows ntpath/Path.home() read USERPROFILE, never HOME: the child env
        # run_script hands to receipt.py must name the fixture home under both keys
        # or tilde/default-location lookups miss the fixture there.
        captured = {}

        def fake_run(args, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        with patch.object(subprocess, "run", side_effect=fake_run):
            self.run_script("claude", "--agent-id", "x")
        env = captured.get("env", {})
        self.assertEqual(env.get("USERPROFILE"), str(self.tmp / "home"))
        self.assertEqual(env.get("HOME"), str(self.tmp / "home"))

    def test_run_script_child_env_carries_systemroot_when_present(self):
        # Windows Python 3.9/3.10 child interpreters started with a scrubbed
        # env can fail at startup without SYSTEMROOT; run_script must carry
        # it over when the parent environment has it (as
        # tests/test_activation.py CommandLineTests does).
        captured = {}

        def fake_run(args, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        with patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}):
            with patch.object(subprocess, "run", side_effect=fake_run):
                self.run_script("claude", "--agent-id", "x")
        env = captured.get("env", {})
        self.assertEqual(env.get("SYSTEMROOT"), "C:\\Windows")

    def claude(self, agent, *extra):
        return self.run_script("claude", "--agent-id", agent, "--projects-dir", str(self.projects), *extra)

    def codex(self, parent, *extra, tz=None):
        # Pin "today" to the fixture day so the scan never depends on the machine clock.
        now = () if "--now" in extra else ("--now", FIXTURE_NOW)
        return self.run_script("codex", "--parent-thread", parent, "--sessions-dir", str(self.sessions), *now, *extra, tz=tz)

    def preflight(self, *args, **kwargs):
        return self.run_script("pi-preflight", *args, **kwargs)

    def pi_receipt(self, *args, **kwargs):
        return self.run_script("pi", *args, **kwargs)

    def assertError(self, result, code, error):
        returncode, out, err = result
        self.assertEqual(returncode, code, (out, err))
        self.assertIsNone(out, "errors must not print a receipt on stdout")
        self.assertIsNotNone(err, "errors must print a JSON object on stderr")
        self.assertEqual(err["error"], error, err)
        self.assertTrue(err.get("message"))
        return err


class CodexBomDiscoveryTests(ReceiptTestCase):
    def test_bom_rollout_matches_plain_receipt(self):
        plain = self.codex(PARENT_A)
        self.assertEqual(plain[0], 0, plain[2])
        path = self.sessions / CHILD_A_REL
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assertEqual(self.codex(PARENT_A), plain)


class ClaudeReceiptTests(ReceiptTestCase):
    def live_path(self, suffix=".jsonl"):
        return self.projects / (LIVE_AGENT_REL + suffix)

    def s10_path(self, suffix=".jsonl"):
        return self.projects / f"-fixture-s10-coordinator/{S10_SESSION}/subagents/agent-{S10_AGENT}{suffix}"

    def steer_path(self, suffix=".jsonl"):
        return self.projects / f"-fixture-midrun-steer/{STEER_SESSION}/subagents/agent-{STEER_AGENT}{suffix}"

    def test_live_subagent_yields_exact_receipt(self):
        code, out, err = self.claude(LIVE_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual(set(out), RECEIPT_KEYS)
        self.assertEqual(out["effective_model_id"], "claude-haiku-5-5")
        self.assertEqual(out["effective_effort"], "high")
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["host"], "claude")
        self.assertEqual(out["record_count"], 9)
        self.assertEqual(Path(out["source_path"]), self.live_path())

    def test_run_lookup_uses_only_the_exact_initial_marker_and_reports_ambiguity(self):
        run = "a" * 32
        marker = "optimax-run: " + run
        def lookup():
            return self.run_script("claude", "--session-id", LIVE_SESSION, "--run-id", run,
                                   "--projects-dir", str(self.projects))

        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = marker + "extra"
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        self.assertError(lookup(), 2, "not_found")
        first["message"]["content"] = marker
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        code, out, err = lookup()
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["source_path"], str(path))
        alternate = path.with_name("agent-a123.jsonl")
        first["agentId"] = "a123"
        alternate.write_text(json.dumps(first) + "\n", encoding="utf-8")
        self.assertError(lookup(), 3, "ambiguous")

    @_hostcase.needs_symlinks
    def test_run_lookup_follows_a_symlinked_projects_root(self):
        run = "b" * 32
        marker = "optimax-run: " + run
        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = marker
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))

        def lookup(projects_dir):
            return self.run_script("claude", "--session-id", LIVE_SESSION, "--run-id", run,
                                   "--projects-dir", str(projects_dir))

        code, out, err = lookup(self.projects)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["source_path"], str(path))

        link = self.tmp / "projects-link"
        link.symlink_to(self.projects, target_is_directory=True)
        code, out, err = lookup(link)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["source_path"], str(link / (LIVE_AGENT_REL + ".jsonl")))

    @_hostcase.needs_symlinks
    def test_run_lookup_skips_a_symlinked_project_dir_inside_the_root(self):
        run = "c" * 32
        marker = "optimax-run: " + run
        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = marker
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        project = self.projects / "-fixture-live-r2"
        self.assertTrue(project.is_dir())
        link = self.projects / "-fixture-linked-project"
        link.symlink_to(project, target_is_directory=True)
        # The real project dir still resolves; the linked alias must not
        # add a second match (that would be ambiguous) or replace the real one.
        code, out, err = self.run_script("claude", "--session-id", LIVE_SESSION, "--run-id", run,
                                         "--projects-dir", str(self.projects))
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["source_path"], str(path))

    @_hostcase.needs_symlinks
    def test_run_lookup_skips_a_symlinked_session_dir_inside_the_root(self):
        run = "d" * 32
        marker = "optimax-run: " + run
        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = marker
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        real_session = self.projects / "-fixture-live-r2" / LIVE_SESSION
        self.assertTrue(real_session.is_dir())
        holder = self.projects / "-fixture-linked-session"
        holder.mkdir()
        link = holder / LIVE_SESSION
        link.symlink_to(real_session, target_is_directory=True)
        code, out, err = self.run_script("claude", "--session-id", LIVE_SESSION, "--run-id", run,
                                         "--projects-dir", str(self.projects))
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertEqual(out["source_path"], str(path))

    def test_run_lookup_searches_every_project_folder_beyond_the_rejected_count_bound(self):
        # r5emx/F-P2b-2: the --run-id scan must not stop after a count budget and
        # exit 5 (incomplete: still running or stopped) when a unique match sits
        # in a later folder. The --agent-id glob has no such bound.
        # r6el/F-C1a-2: os.scandir order is unspecified, and on this filesystem the
        # fixture folder sits at position 1714 of 4107, inside the rejected 4,096
        # bound, so creating the empty folders alone would pass with the bound
        # restored. Run the lookup in-process with scan order forced instead: the
        # 4,101 empty folders first and the matching folder last.
        run = "e" * 32
        marker = "optimax-run: " + run
        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = marker
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        for index in range(4101):
            (self.projects / f"empty-project-{index}").mkdir()
        spec = importlib.util.spec_from_file_location("receipt_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fixture_project = "-fixture-live-r2"
        scanned = []
        real_scandir = os.scandir

        @contextlib.contextmanager
        def ordered_scandir(directory):
            with real_scandir(directory) as iterator:
                entries = list(iterator)
            if Path(directory).resolve() == self.projects:

                def rank(entry):
                    if entry.name.startswith("empty-project-"):
                        return (0, entry.name)
                    if entry.name == fixture_project:
                        return (2, entry.name)
                    return (1, entry.name)

                entries.sort(key=rank)
                scanned.extend(entry.name for entry in entries)
            yield iter(entries)

        out, err = io.StringIO(), io.StringIO()
        with patch.object(os, "scandir", ordered_scandir), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(["claude", "--session-id", LIVE_SESSION, "--run-id", run,
                                "--projects-dir", str(self.projects)])
        # The match was scanned only after every empty folder: a 4,096 bound stops first.
        self.assertIn(fixture_project, scanned)
        self.assertGreaterEqual(scanned.index(fixture_project), 4101)
        self.assertEqual(scanned[-1], fixture_project)
        self.assertEqual(code, 0, err.getvalue())
        receipt = json.loads(out.getvalue())
        self.assertEqual(receipt["execution_id"], LIVE_AGENT)
        self.assertEqual(receipt["source_path"], str(path))

    def test_run_lookup_expired_deadline_still_stops_the_scan(self):
        # Pin for r5emx/F-P2b-2: removing the count bound keeps the time bound for
        # callers that pass `expired` (only the guard does), so an expired scan
        # still stops instead of reading every transcript.
        spec = importlib.util.spec_from_file_location("receipt_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        path = self.live_path()
        lines = path.read_bytes().split(b"\n")
        first = json.loads(lines[0])
        first["message"]["content"] = "optimax-run: " + "f" * 32
        lines[0] = json.dumps(first).encode()
        path.write_bytes(b"\n".join(lines))
        with self.assertRaises(module.ReceiptError) as caught:
            module.claude_agents_for_run("f" * 32, LIVE_SESSION, self.projects,
                                         expired=lambda: True)
        self.assertEqual(caught.exception.error, "incomplete")
        self.assertIn("deadline", caught.exception.details["message"])

    def test_session_id_narrows_and_wrong_session_is_not_found(self):
        code, out, err = self.claude(LIVE_AGENT, "--session-id", LIVE_SESSION)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertError(self.claude(LIVE_AGENT, "--session-id", "209add1c-7ade-410b-9e4c-363a69c145d0"), 2, "not_found")

    def check_session_ids_may_hold_dots_and_colons(self):
        # dispatch_guard._SESSION_ID allows "." and ":", and the receipt command it prints carries the session as it is.
        session = "sess.2026:12-03"
        if os.name == "nt":
            self.assertError(self.claude(LIVE_AGENT, "--session-id", session), 2, "not_found")
            session = "sess.2026-12-03"
        folder = self.projects / f"-fixture-live-r2/{session}/subagents"
        folder.mkdir(parents=True)
        shutil.copy(self.live_path(), folder / f"agent-{LIVE_AGENT}.jsonl")
        code, out, err = self.claude(LIVE_AGENT, "--session-id", session)
        self.assertEqual(code, 0, err)
        self.assertEqual(Path(out["source_path"]), folder / f"agent-{LIVE_AGENT}.jsonl")

    def test_session_ids_may_hold_dots_and_colons_as_the_guard_prints_them(self):
        mkdir = Path.mkdir

        def windows_mkdir(path, *args, **kwargs):
            if any(":" in part for part in path.parts[1:]):
                raise OSError("invalid Windows filename")
            return mkdir(path, *args, **kwargs)

        fake_os = Mock(wraps=os)
        fake_os.name = "nt"
        with patch.dict(globals(), os=fake_os), patch.object(Path, "mkdir", windows_mkdir):
            self.check_session_ids_may_hold_dots_and_colons()
        if os.name != "nt":
            self.check_session_ids_may_hold_dots_and_colons()

    def test_unknown_agent_is_not_found(self):
        self.assertError(self.claude("affffffffffffffff"), 2, "not_found")

    def test_same_agent_id_in_two_sessions_is_ambiguous_until_narrowed(self):
        other = self.projects / "-fixture-other/11111111-2222-3333-4444-555555555555/subagents"
        other.mkdir(parents=True)
        shutil.copy(self.live_path(), other / f"agent-{LIVE_AGENT}.jsonl")
        err = self.assertError(self.claude(LIVE_AGENT), 3, "ambiguous")
        self.assertEqual(len(err["candidates"]), 2)
        code, out, _ = self.claude(LIVE_AGENT, "--session-id", LIVE_SESSION)
        self.assertEqual((code, Path(out["source_path"])), (0, self.live_path()))

    def test_mixed_model_or_effort_is_refused(self):
        # Derived: no real file mixes settings, so one real assistant record is altered.
        for field, value in (("model", "claude-sonnet-5-5"), ("effort", "max"), ("perTurnEffort", "low")):
            with self.subTest(field=field):
                records = read_records(FIXTURES / "claude/projects" / (LIVE_AGENT_REL + ".jsonl"))
                target = [r for r in records if r["type"] == "assistant"][-1]
                if field == "model":
                    target["message"]["model"] = value
                else:
                    target[field] = value
                write_records(self.live_path(), records)
                self.assertError(self.claude(LIVE_AGENT), 4, "mixed_or_unknown_settings")

    def test_non_text_effort_or_model_is_mixed_or_unknown_settings_not_a_format_error(self):
        # Derived: one real assistant record gets an effort, perTurnEffort or model that is not text. A setting the
        # receipt cannot read as text is an unknown setting (exit 4), never a shape error (6) or a traceback.
        for field, value in (("effort", 5), ("effort", ["high"]), ("effort", {"level": "high"}), ("effort", True),
                             ("perTurnEffort", ["low"]), ("perTurnEffort", 3), ("model", 5), ("model", ["x"]),
                             ("model", {"id": "x"})):
            with self.subTest(field=field, value=value):
                records = read_records(FIXTURES / "claude/projects" / (LIVE_AGENT_REL + ".jsonl"))
                target = [r for r in records if r["type"] == "assistant"][-1]
                if field == "model":
                    target["message"]["model"] = value
                else:
                    target[field] = value
                write_records(self.live_path(), records)
                self.assertError(self.claude(LIVE_AGENT), 4, "mixed_or_unknown_settings")

    def test_missing_effort_is_unknown_and_refused(self):
        # Derived: strip effort from the real records.
        records = read_records(self.live_path())
        for record in records:
            record.pop("effort", None)
            record.pop("perTurnEffort", None)
        write_records(self.live_path(), records)
        self.assertError(self.claude(LIVE_AGENT), 4, "mixed_or_unknown_settings")

    def test_synthetic_error_records_are_skipped(self):
        code, out, err = self.claude(SYNTHETIC_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["effective_model_id"], out["effective_effort"]), ("claude-haiku-5-5", "max"))
        path = Path(out["source_path"])
        real = [r for r in read_records(path) if r["type"] == "assistant" and r["message"]["model"] != "<synthetic>"]
        self.assertEqual(out["record_count"], len(real))

    def test_session_directory_is_authoritative_over_record_session_ids(self):
        # Real: this transcript sits under session cb90e3cf... while its records say fe2d4757...
        code, out, err = self.claude(SYNTHETIC_AGENT, "--session-id", "cb90e3cf-f4c3-4004-ba9b-c1cd4bb5d609")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], SYNTHETIC_AGENT)

    def test_unicode_line_separators_inside_records_are_not_record_breaks(self):
        # Real transcripts contain U+2028/U+0085 inside JSON strings; only \n ends a record.
        records = read_records(self.live_path())
        records[0]["message"]["content"] = "a b\u0085c"
        self.live_path().write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        code, out, err = self.claude(LIVE_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["record_count"], 9)

    def test_compaction_boundary_and_summary_are_not_a_new_segment(self):
        code, out, err = self.claude(COMPACT_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["effective_model_id"], out["effective_effort"]), ("claude-sonnet-5-5", "max"))

    def test_second_prompt_segment_is_refused(self):
        # Real: a user-side prompt record appended after the agent's end_turn.
        self.assertError(self.claude(INTERRUPTED_AGENT), 3, "resumed")
        # Derived: a fresh prompt and reply appended to the live run, as a resume writes.
        records = read_records(self.live_path())
        last = records[-1]
        prompt = {k: last[k] for k in ("isSidechain", "agentId", "sessionId", "version", "cwd")}
        prompt.update(type="user", uuid="resume-prompt", parentUuid=last["uuid"],
                      message={"role": "user", "content": "[redacted]"})
        reply = dict(last, uuid="resume-reply", parentUuid="resume-prompt")
        write_records(self.live_path(), records + [prompt, reply])
        self.assertError(self.claude(LIVE_AGENT), 3, "resumed")

    def test_coordinator_follow_up_after_a_finished_report_is_resumed(self):
        # Real (sanitised): the helper handed back, the coordinator sent a follow-up
        # (isMeta, origin.kind "coordinator") and the helper handed back again.
        self.assertError(self.claude(S10_AGENT, "--session-id", S10_SESSION), 3, "resumed")

    def test_two_handbacks_are_resumed_without_the_coordinator_record(self):
        # Derived: the same real transcript with its coordinator record removed.
        records = read_records(self.s10_path())
        write_records(self.s10_path(), [r for r in records if (r.get("origin") or {}).get("kind") != "coordinator"])
        self.assertError(self.claude(S10_AGENT), 3, "resumed")

    def test_mid_run_steer_is_not_a_new_segment(self):
        # Derived from a finished real run: a coordinator message after its first tool result.
        steers = [r for r in read_records(self.steer_path()) if (r.get("origin") or {}).get("kind") == "coordinator"]
        self.assertEqual(len(steers), 1)
        code, out, err = self.claude(STEER_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["effective_model_id"], out["effective_effort"]), ("claude-haiku-5-5", "high"))
        self.assertEqual(out["record_count"], 9)

    def test_prompt_shaped_mid_run_coordinator_message_is_not_a_new_segment(self):
        # Derived: the same steer without isMeta, which the prompt rule alone would count.
        records = read_records(self.steer_path())
        steers = [r for r in records if (r.get("origin") or {}).get("kind") == "coordinator"]
        self.assertEqual(len(steers), 1)
        for record in steers:
            record.pop("isMeta", None)
        write_records(self.steer_path(), records)
        code, out, err = self.claude(STEER_AGENT)
        self.assertEqual(code, 0, err)

    def test_unfinished_run_is_incomplete(self):
        meta = json.loads(self.live_path(".meta.json").read_text())
        meta.pop("finished")
        self.live_path(".meta.json").write_text(json.dumps(meta))
        records = read_records(self.live_path())
        while records[-1]["type"] != "user":
            records.pop()
        write_records(self.live_path(), records)
        self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")
        meta["stoppedByUser"] = True
        self.live_path(".meta.json").write_text(json.dumps(meta))
        self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")

    def test_finished_marker_or_end_turn_marks_completion(self):
        meta = json.loads(self.live_path(".meta.json").read_text())
        meta.pop("finished")
        self.live_path(".meta.json").write_text(json.dumps(meta))
        code, _, err = self.claude(LIVE_AGENT)
        self.assertEqual(code, 0, err)
        self.live_path(".meta.json").unlink()
        code, _, err = self.claude(LIVE_AGENT)
        self.assertEqual(code, 0, err)

    def test_unrecognised_format_is_refused(self):
        original = self.live_path().read_text(encoding="utf-8").splitlines()
        cases = {
            "not json": original[:3] + ["{not json"] + original[3:],
            "no model": [json.dumps(dict(r, message={k: v for k, v in r["message"].items() if k != "model"}))
                         if r.get("type") == "assistant" else json.dumps(r) for r in map(json.loads, original)],
            "foreign agent": [json.dumps(dict(r, agentId="aotheragent")) if r.get("type") == "assistant"
                              else json.dumps(r) for r in map(json.loads, original)],
            "no assistant": [line for line in original if '"type": "assistant"' not in line
                             and '"type":"assistant"' not in line],
        }
        for name, lines in cases.items():
            with self.subTest(case=name):
                self.live_path().write_text("\n".join(lines) + "\n", encoding="utf-8")
                self.assertError(self.claude(LIVE_AGENT), 6, "unrecognised_format")

    def test_unexpected_failure_is_a_json_error_not_a_traceback(self):
        # A line nested too deep for the JSON reader is a shape the finder does not read: a JSON error, never a traceback.
        lines = self.live_path().read_text(encoding="utf-8").splitlines()
        lines.insert(3, "[" * 200000)
        self.live_path().write_text("\n".join(lines) + "\n", encoding="utf-8")
        err = self.assertError(self.claude(LIVE_AGENT), 6, "unrecognised_format")
        self.assertNotIn("Traceback", self.raw_output)
        self.assertIn("RecursionError", err["message"])

    def test_empty_or_partly_written_transcript_is_incomplete(self):
        # The host has created the transcript but has not finished writing its first record.
        self.live_path().write_bytes(b"")
        self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")
        self.live_path().write_text('{"type": "user", "mess', encoding="utf-8")
        self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")
        # Cut inside a multi-byte character: the first byte of "é" is written, the second is not.
        raw = json.dumps({"type": "user", "message": {"role": "user", "content": "café"}}, ensure_ascii=False).encode("utf-8")
        self.live_path().write_bytes(raw[:raw.index("é".encode("utf-8")) + 1])
        self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")

    def test_crlf_line_endings_read_like_lf(self):
        # Guard, green before and after the byte-level reader: a CR before each line end is not part of the record.
        text = self.live_path().read_text(encoding="utf-8")
        self.live_path().write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        code, out, err = self.claude(LIVE_AGENT)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["effective_model_id"], out["effective_effort"], out["record_count"]),
                         ("claude-haiku-5-5", "high", 9))

    def test_half_written_meta_file_is_incomplete(self):
        # The host writes the meta file as the run ends: text that is not yet a whole JSON object is still being written.
        for text in ("", '{"finished": tr', '{"finished": true'):
            with self.subTest(meta=text):
                self.live_path(".meta.json").write_text(text, encoding="utf-8")
                self.assertError(self.claude(LIVE_AGENT), 5, "incomplete")
        # A whole meta file that is not an object is a format error, not a run in progress.
        self.live_path(".meta.json").write_text("[]", encoding="utf-8")
        self.assertError(self.claude(LIVE_AGENT), 6, "unrecognised_format")

    def test_traversal_and_glob_ids_are_rejected(self):
        for bad in ("../a3e0dfe24d022cad5", "a/b", "*", "a?", "", "..", "a3e0 dfe"):
            with self.subTest(agent=bad):
                self.assertError(self.claude(bad), 1, "invalid_argument")
        self.assertError(self.claude(LIVE_AGENT, "--session-id", "../" + LIVE_SESSION), 1, "invalid_argument")


class CodexReceiptTests(ReceiptTestCase):
    def test_live_child_yields_exact_receipt(self):
        code, out, err = self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
        self.assertEqual(code, 0, err)
        self.assertEqual(set(out), RECEIPT_KEYS)
        self.assertEqual((out["effective_model_id"], out["effective_effort"]), ("gpt-6.1-terra", "low"))
        self.assertEqual(out["execution_id"], CHILD_A)
        self.assertEqual(out["host"], "codex")
        self.assertEqual(out["record_count"], 1)
        self.assertEqual(Path(out["source_path"]), self.sessions / CHILD_A_REL)

    def test_several_children_are_ambiguous_until_task_name_matches(self):
        err = self.assertError(self.codex(PARENT_B, "--since", "2026-12-02T00:00:00Z"), 3, "ambiguous")
        self.assertEqual({c["execution_id"] for c in err["candidates"]}, {CHILD_B2, CHILD_B3})
        self.assertEqual({c["agent_path"] for c in err["candidates"]}, {"/root/executor_2", "/root/executor_3"})
        for name, child in (("/root/executor_2", CHILD_B2), ("executor_3", CHILD_B3)):
            with self.subTest(task=name):
                code, out, err = self.codex(PARENT_B, "--since", "2026-12-02T00:00:00Z", "--task-name", name)
                self.assertEqual(code, 0, err)
                self.assertEqual(out["execution_id"], child)
        self.assertError(self.codex(PARENT_B, "--since", "2026-12-02T00:00:00Z", "--task-name", "executor_9"),
                         2, "not_found")

    def test_parent_thread_ids_may_hold_dots_and_colons(self):
        # The guard prints the session as --parent-thread too, so the finder takes the same grammar.
        parent = "thread.a:01"
        path = self.sessions / CHILD_A_REL
        path.write_text(path.read_text(encoding="utf-8").replace(PARENT_A, parent), encoding="utf-8")
        code, out, err = self.codex(parent, "--since", "2026-12-02T00:00:00Z")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], CHILD_A)

    def test_session_ids_outside_the_guard_grammar_are_invalid_arguments(self):
        # "." and ".." are path parts, not ids: as a glob part ".." steps out of the session folder. Ids are 1 to 128 characters.
        for bad in (".", "..", "...", "a b", "a/b", "x" * 129):
            with self.subTest(session=bad):
                self.assertError(self.claude(LIVE_AGENT, "--session-id", bad), 1, "invalid_argument")
                self.assertError(self.codex(bad), 1, "invalid_argument")

    def test_wrong_parent_thread_finds_nothing(self):
        # A child's own id, the root of the root, and an unrelated thread have no children here.
        for parent in (CHILD_A, CHILD_B2, "01a237ff-0000-7000-8000-000000000000"):
            with self.subTest(parent=parent):
                self.assertError(self.codex(parent, "--since", "2026-12-01T00:00:00Z"), 2, "not_found")

    def test_mixed_turn_settings_are_refused(self):
        # Real: a child that inherited its parent's history (a fork), so its turn contexts name two different
        # model/effort pairs. It is refused (fails closed) and the message says why and what to do (CL-045).
        err = self.assertError(self.codex(MIXED_PARENT, "--since", "2026-11-30T00:00:00Z"), 4,
                               "mixed_or_unknown_settings")
        self.assertIn("inherited its parent's history", err["message"])
        self.assertIn('fork_turns "none"', err["message"])

        # Synthetic parent and child contexts cover matching and differing settings.
        path = self.sessions / CHILD_A_REL
        child = read_records(path)
        context = next(r for r in child if r["type"] == "turn_context")
        parent_meta = {"type": "session_meta", "payload": {"id": PARENT_A}}
        started = {"type": "event_msg", "payload": {"type": "task_started"}}
        for variant in ("same", "different", "no_parent_start", "control"):
            with self.subTest(variant=variant):
                parent_context = json.loads(json.dumps(context))
                if variant == "different":
                    parent_context["payload"]["effort"] = "different"
                history = [parent_meta, parent_context]
                if variant not in ("no_parent_start", "control"):
                    history.insert(1, started)
                write_records(path, child if variant == "control" else child[:1] + history + child[1:])
                result = self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
                if variant == "control":
                    code, out, err = result
                    self.assertEqual(code, 0, err)
                    self.assertEqual(out["execution_id"], CHILD_A)
                    self.assertEqual(out["effective_model_id"], context["payload"]["model"])
                    self.assertEqual(out["effective_effort"], context["payload"]["effort"])
                else:
                    err = self.assertError(result, 4, "mixed_or_unknown_settings")
                    self.assertIn("inherited its parent's history", err["message"])
                    self.assertIn('fork_turns "none"', err["message"])

    def test_marked_inherited_history_is_refused_before_child_evidence(self):
        path = self.sessions / CHILD_A_REL
        child = read_records(path)
        context = next(r for r in child if r["type"] == "turn_context")
        start = {"type": "event_msg", "payload": {"type": "task_started"}}
        marker = {"type": "response_item", "payload": {"type": "message", "role": "user"},
                  "metadata": {"inherited_user_message": True}}
        for variant in ("same", "different", "no_parent_start", "control"):
            with self.subTest(variant=variant):
                parent_context = json.loads(json.dumps(context))
                if variant == "different":
                    parent_context["payload"]["effort"] = "different"
                history = [marker, parent_context]
                if variant not in ("no_parent_start", "control"):
                    history.insert(1, start)
                write_records(path, child if variant == "control" else child[:1] + history + child[1:])
                result = self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
                if variant == "control":
                    code, out, err = result
                    self.assertEqual(code, 0, err)
                    self.assertEqual(out["record_count"], 1)
                else:
                    err = self.assertError(result, 4, "mixed_or_unknown_settings")
                    self.assertIn("inherited its parent's history", err["message"])
                    self.assertIn('fork_turns "none"', err["message"])

    def test_repo_rollout_inheritance_markers_are_refused(self):
        # Discover marker names in all Python fixture builders and JSONL fixtures; an unfamiliar
        # marker forces an explicit interpretation here instead of silently losing coverage.
        marker_name = re.compile(r"(?:inherited|copied|forked_from)_[a-z_]+$")
        markers = set()
        for source in (ROOT / "tests").rglob("*.py"):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            markers.update(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                           and isinstance(n.value, str) and marker_name.fullmatch(n.value))
        for source in (ROOT / "tests/fixtures").rglob("*.jsonl"):
            text = source.read_text(encoding="utf-8")
            markers.update(re.findall(r'"((?:inherited|copied|forked_from)_[a-z_]+)"\s*:', text))
        variants = {
            "inherited_user_message": {"type": "response_item", "payload": {"type": "message", "role": "user"},
                                       "metadata": {"inherited_user_message": True}},
            "forked_from_id": None,  # A non-null fork source is on the initial child session_meta.
            "later_session_meta": {"type": "session_meta", "payload": {"id": PARENT_A}},
        }
        self.assertEqual(markers, set(variants) - {"later_session_meta"})
        # Verify later session_meta occurs in actual rollout fixtures, not just our synthetic variant.
        self.assertTrue(any(sum(r.get("type") == "session_meta" for r in read_records(p)) > 1
                            for p in (FIXTURES / "codex/sessions").rglob("*.jsonl")))
        path = self.sessions / CHILD_A_REL
        child = read_records(path)
        for name, marker in variants.items():
            with self.subTest(marker=name):
                records = json.loads(json.dumps(child))
                if name == "forked_from_id":
                    records[0]["payload"][name] = PARENT_A
                else:
                    records.insert(1, marker)
                write_records(path, records)
                err = self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"),
                                       4, "mixed_or_unknown_settings")
                self.assertIn("inherited its parent's history", err["message"])

    def test_thread_settings_disagreeing_with_turn_context_are_refused(self):
        # Derived: the applied thread settings disagree with the turn context.
        path = self.sessions / CHILD_A_REL
        records = read_records(path)
        for record in records:
            if record.get("payload", {}).get("type") == "thread_settings_applied":
                record["payload"]["thread_settings"]["reasoning_effort"] = "high"
        write_records(path, records)
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 4, "mixed_or_unknown_settings")

    def test_missing_effort_is_refused(self):
        path = self.sessions / CHILD_A_REL
        records = read_records(path)
        for record in records:
            if record["type"] == "turn_context":
                record["payload"].pop("effort")
        write_records(path, records)
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 4, "mixed_or_unknown_settings")

    def test_non_text_model_or_effort_is_mixed_or_unknown_settings(self):
        # Derived: a turn context whose model or effort is not text (a number, a list or an object) is an unknown
        # setting (exit 4), never a shape error (6) or a traceback; so is a thread settings record that is not text.
        for field, value in (("effort", 5), ("effort", ["high"]), ("effort", {"level": "high"}), ("effort", True),
                             ("model", 5), ("model", ["gpt"]), ("model", {"id": "gpt"})):
            with self.subTest(field=field, value=value):
                shutil.copytree(FIXTURES / "codex/sessions", self.sessions, dirs_exist_ok=True)
                path = self.sessions / CHILD_A_REL
                records = read_records(path)
                for record in records:
                    if record["type"] == "turn_context":
                        record["payload"][field] = value
                write_records(path, records)
                self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 4,
                                 "mixed_or_unknown_settings")
        for key, value in (("reasoning_effort", ["high"]), ("model", {"id": "m"}), ("reasoning_effort", 7)):
            with self.subTest(settings=key, value=value):
                shutil.copytree(FIXTURES / "codex/sessions", self.sessions, dirs_exist_ok=True)
                path = self.sessions / CHILD_A_REL
                records = read_records(path)
                for record in records:
                    if record.get("payload", {}).get("type") == "thread_settings_applied":
                        record["payload"]["thread_settings"][key] = value
                write_records(path, records)
                self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 4,
                                 "mixed_or_unknown_settings")

    def test_running_child_is_incomplete(self):
        # Derived: the real child before its task_complete event was written.
        path = self.sessions / CHILD_A_REL
        records = [r for r in read_records(path) if r.get("payload", {}).get("type") != "task_complete"]
        write_records(path, records)
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 5, "incomplete")

    def test_second_turn_is_refused_as_resumed(self):
        # Derived: the same real turn repeated, as a follow-up input to the child writes.
        path = self.sessions / CHILD_A_REL
        records = read_records(path)
        turn = [r for r in records if r["type"] != "session_meta"]
        write_records(path, records + turn)
        err = self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 3, "resumed")
        self.assertIn("inherited its parent's history", err["message"])  # a fork child repeats the parent's turns too
        self.assertIn('fork_turns "none"', err["message"])

    def test_local_date_fixture_is_guarded_on_windows(self):
        with patch.object(_hostcase, "is_windows", return_value=True):
            with self.assertRaises(unittest.SkipTest):
                self.test_local_date_folder_is_scanned_when_utc_date_differs()

    @_hostcase.posix_only("the Windows CRT does not support IANA TZ names")
    def test_local_date_folder_is_scanned_when_utc_date_differs(self):
        # The child's rollout lives in the writer's local-date folder 2026/12/03 while
        # its UTC start is 2026-12-02T16:53Z. At 17:00Z Sydney is already on 12-03.
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.tmp / "home"), "TZ": "Australia/Sydney"}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            env["SYSTEMROOT"] = systemroot
        local_date = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c",
             "from datetime import datetime, timezone; print(datetime(2026, 12, 2, 17, tzinfo=timezone.utc).astimezone().date())"],
            cwd=self.work, env=env, text=True, timeout=60).strip()
        self.assertEqual(local_date, "2026-12-03", "the child must honour the fixture timezone")
        code, out, err = self.codex(PARENT_A, "--now", "2026-12-02T17:00:00Z", tz="Australia/Sydney")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], CHILD_A)
        # Default window is today and yesterday only: a week later it is not scanned.
        self.assertError(self.codex(PARENT_A, "--now", "2026-12-09T17:00:00Z", tz="Australia/Sydney"), 2, "not_found")

    def test_since_bounds_the_scan_and_filters_older_children(self):
        code, _, err = self.codex(PARENT_A, "--since", "2026-12-02T16:00:00Z", "--now", "2026-12-09T00:00:00Z", tz="UTC")
        self.assertEqual(code, 0, err)
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T17:00:00Z", "--now", "2026-12-09T00:00:00Z", tz="UTC"),
                         2, "not_found")

    def test_fractional_cutoffs_and_rollout_times_are_compared_at_microsecond_precision(self):
        path = self.sessions / CHILD_A_REL
        records = read_records(path)
        records[0]["payload"]["timestamp"] = "2026-12-02T16:53:08.1234Z"
        write_records(path, records)
        for cutoff in ("2026-12-02T16:53:08.1Z", "2026-12-02T17:53:08,123400001+01:00"):
            with self.subTest(cutoff=cutoff):
                code, out, err = self.codex(PARENT_A, "--since", cutoff, tz="UTC")
                self.assertEqual(code, 0, err)
                self.assertEqual(out["execution_id"], CHILD_A)
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T16:53:08.12341Z", tz="UTC"), 2, "not_found")

    def test_unrelated_or_foreign_files_do_not_break_search(self):
        folder = self.sessions / "2026/12/03"
        (folder / "rollout-2026-12-03T00-00-00-junk.jsonl").write_text("not json\n")
        (folder / "rollout-2026-12-03T00-00-01-other.jsonl").write_text('{"type": "something_else"}\n')
        # Foreign session_meta shapes that name no parent of ours: a string subagent source (a review run),
        # an object subagent without thread_spawn, and a parent id that is a list rather than text.
        foreign = [{"source": {"subagent": "review"}}, {"source": {"subagent": {"other": "x"}}},
                   {"parent_thread_id": ["x"]}]
        for index, extra in enumerate(foreign, 2):
            meta = dict(id=f"01a2b3c4-0000-7000-8000-00000000000{index}", timestamp="2026-12-02T16:53:08.124Z", **extra)
            (folder / f"rollout-2026-12-03T00-00-0{index}-foreign.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": meta}) + "\n")
        # A first record nested too deep to parse is not ours either.
        (folder / "rollout-2026-12-03T00-00-06-deep.jsonl").write_text(
            '{"type": "session_meta", "payload": {"x": ' + "[" * 100000 + "]" * 100000 + "}}\n")
        code, out, err = self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], CHILD_A)

    def test_child_whose_first_line_is_still_being_written_is_incomplete_not_missing(self):
        # P1-R1-04: the host has created the child's rollout but its first record (session_meta) is cut mid-line, so the
        # parent cannot be read from it yet. That is a run still being written (5 incomplete), never "no child" (2).
        path = self.sessions / CHILD_A_REL
        whole = path.read_text(encoding="utf-8")
        first = whole.splitlines()[0]
        for name, partial in (("cut line", first[:len(first) // 2]), ("empty file", "")):
            with self.subTest(case=name):
                path.write_text(partial, encoding="utf-8")
                self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 5, "incomplete")
        path.write_text(whole, encoding="utf-8")  # the finished file is found again
        self.assertEqual(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")[0], 0)

    def test_first_line_cut_inside_a_multibyte_character_is_incomplete_not_missing(self):
        # P1-C2R1-01: the host can stop writing in the middle of a UTF-8 character; that is still a run being written
        # (5 incomplete), exactly like a cut inside ASCII text, never "no child" (2).
        path = self.sessions / CHILD_A_REL
        whole = path.read_text(encoding="utf-8")
        lines = whole.splitlines()
        first = json.loads(lines[0])
        first["payload"]["instructions"] = "\u00e9" * 300
        raw = (json.dumps(first, ensure_ascii=False) + "\n").encode("utf-8")
        at = raw.index("\u00e9".encode("utf-8"))
        for name, cut in (("inside the first accented letter", at + 1), ("inside a later one", at + 201),
                          ("on a character edge", at + 2)):
            with self.subTest(case=name):
                path.write_bytes(raw[:cut])
                self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 5, "incomplete")
        path.write_bytes(b"\xc3\xa9" * 3 + b"\xc3")  # a cut non-JSON first line is still treated as in progress
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 5, "incomplete")
        path.write_bytes(raw[:at + 1] + b"\n")  # a finished line that cannot be read is another file
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 2, "not_found")
        path.write_text(whole, encoding="utf-8")
        self.assertEqual(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")[0], 0)

    def test_complete_foreign_first_lines_still_mean_not_found(self):
        # A first line that ends its line but is not a rollout record is another file: it never makes a run incomplete.
        path = self.sessions / CHILD_A_REL
        path.write_text("not json\n", encoding="utf-8")
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 2, "not_found")

    def test_candidate_with_unrecognised_body_is_refused(self):
        path = self.sessions / CHILD_A_REL
        lines = path.read_text().splitlines()
        cases = {
            "not json": lines[:2] + ["{oops"] + lines[2:],
            "no turn context": [l for l in lines if '"turn_context"' not in l],
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                path.write_text("\n".join(body) + "\n")
                self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 6, "unrecognised_format")

    def nested_child(self, child, agent_path, stamp):
        """Another child of NESTED_LEAD, written from the nested fixture with a new id and path."""
        text = (self.sessions / NESTED_REL).read_text(encoding="utf-8")
        text = text.replace(NESTED_CHILD, child).replace(NESTED_PATH, agent_path)
        path = self.sessions / "2026/12/03" / f"rollout-{stamp}-{child}.jsonl"
        path.write_text(text, encoding="utf-8")
        return path

    def test_nested_task_name_matches_the_child_by_its_leaf_under_the_parent(self):
        # Synthetic: the lead's helper runs at /root/<lead>/<child>, but the lead asked for
        # /root/<child>, which no child's path equals. Its leaf names exactly one child.
        code, out, err = self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00")
        self.assertEqual(code, 0, err)
        self.assertEqual((out["execution_id"], Path(out["source_path"])), (NESTED_CHILD, self.sessions / NESTED_REL))
        code, out, err = self.codex(NESTED_LEAD, "--task-name", "ox_46fae34dbc00")
        self.assertEqual((code, out["execution_id"]), (0, NESTED_CHILD), err)

    def test_nested_leaf_match_is_ambiguous_when_two_children_share_it(self):
        twin = "01a2a203-4444-7000-8000-000000000004"
        self.nested_child(twin, "/root/ox_dba1ac15d80a/ox_46fae34dbc00", "2026-12-03T04-21-00")
        err = self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00"), 3, "ambiguous")
        self.assertEqual({c["execution_id"] for c in err["candidates"]}, {NESTED_CHILD, twin})

    def test_nested_name_without_a_leaf_match_lists_the_real_agent_paths(self):
        err = self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_000000000000"), 2, "not_found")
        self.assertEqual([c["agent_path"] for c in err["candidates"]], [NESTED_PATH])

    def test_exact_agent_path_is_preferred_over_a_leaf_match(self):
        top = "01a2a204-5555-7000-8000-000000000005"
        self.nested_child(top, "/root/ox_46fae34dbc00", "2026-12-03T04-22-00")
        code, out, err = self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00")
        self.assertEqual((code, out["execution_id"]), (0, top), err)

    def relabel_nested_child(self, agent_path):
        """Give the nested fixture child another agent path (the way a spawn named it ox_<12hex>_<label>)."""
        path = self.sessions / NESTED_REL
        current = getattr(self, "_nested_path", NESTED_PATH)
        path.write_text(path.read_text(encoding="utf-8").replace(current, agent_path), encoding="utf-8")
        self._nested_path = agent_path

    def test_a_task_name_without_its_label_matches_the_labelled_task(self):
        # PX-C3R1-03: the printed receipt command names `--task-name /root/ox_<12hex>` (no label, a bracket would break in
        # bash); the 12 hex identify the run, so the task matches with or without its label.
        for agent_path in ("/root/ox_46fae34dbc00_build", "/root/ox_00801b2a8cc1/ox_46fae34dbc00_build"):
            self.relabel_nested_child(agent_path)
            for name in ("/root/ox_46fae34dbc00", "ox_46fae34dbc00", "/root/ox_46fae34dbc00_build"):
                with self.subTest(path=agent_path, name=name):
                    code, out, err = self.codex(NESTED_LEAD, "--task-name", name)
                    self.assertEqual((code, out and out["execution_id"]), (0, NESTED_CHILD), err)
        self.relabel_nested_child("/root/ox_46fae34dbc00")  # a labelled name is exact: it never matches a bare task
        self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00_build"), 2, "not_found")

    def test_a_labelless_task_name_that_two_tasks_share_is_ambiguous(self):
        twin = "01a2a203-4444-7000-8000-000000000004"
        self.nested_child(twin, "/root/ox_46fae34dbc00_review", "2026-12-03T04-21-00")
        self.relabel_nested_child("/root/ox_46fae34dbc00_build")
        err = self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00"), 3, "ambiguous")
        self.assertEqual({c["execution_id"] for c in err["candidates"]}, {NESTED_CHILD, twin})
        for name, child in (("/root/ox_46fae34dbc00_build", NESTED_CHILD), ("ox_46fae34dbc00_review", twin)):
            with self.subTest(name=name):
                code, out, err = self.codex(NESTED_LEAD, "--task-name", name)
                self.assertEqual((code, out and out["execution_id"]), (0, child), err)

    def test_a_labelless_task_name_is_not_a_prefix_of_a_longer_name(self):
        for agent_path in ("/root/ox_46fae34dbc00x", "/root/ox_46fae34dbc00abc", "/root/ox_46fae34dbc001_build"):
            self.relabel_nested_child(agent_path)
            with self.subTest(path=agent_path):
                self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00"), 2, "not_found")
        self.relabel_nested_child("/root/ox_46fae34dbc00_build")
        # fewer than 12 hex is no run name: the prefix rule does not apply
        self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34d"), 2, "not_found")
        # the bracket form never ran in bash and is still refused as an argument
        self.assertError(self.codex(NESTED_LEAD, "--task-name", "/root/ox_46fae34dbc00[_<label>]"), 1, "invalid_argument")

    def test_invalid_arguments_are_rejected(self):
        self.assertError(self.codex("../../etc"), 1, "invalid_argument")
        self.assertError(self.codex(PARENT_A, "--since", "yesterday"), 1, "invalid_argument")
        self.assertError(self.run_script("gemini"), 1, "invalid_argument")


class PiPreflightTests(ReceiptTestCase):
    """pi-preflight: can Pi send the requested effort for this models.json entry?"""

    def models_json(self):
        return self.pi / "models.json"

    def check(self, model, thinking, *extra, provider="omniroute"):
        args = ["--models-json", str(self.models_json()), "--model", model, *extra]
        if thinking is not None:
            args += ["--thinking", thinking]
        if provider:
            args = ["--provider", provider, *args]
        return self.preflight(*args)

    def test_model_override_true_with_mapped_level_is_ok(self):
        code, out, err = self.check("claude/claude-opus-5-5", "xhigh")
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["check"], "pi-preflight")
        self.assertEqual(out["status"], "ok")
        self.assertEqual((out["provider"], out["model_id"]), ("omniroute", "claude/claude-opus-5-5"))
        self.assertEqual((out["thinking"], out["sent_effort"]), ("xhigh", "xhigh"))
        self.assertEqual((out["supports_reasoning_effort"], out["supports_source"]), (True, "model"))
        self.assertEqual(out["warnings"], [])
        self.assertEqual(Path(out["models_json"]), self.models_json())

    def test_models_json_with_a_utf8_bom_is_read(self):
        bom = self.pi / "models-bom.json"
        bom.write_bytes(b"\xef\xbb\xbf" + self.models_json().read_bytes())
        plain = self.check("claude/claude-opus-5-5", "xhigh")
        code, out, err = self.preflight("--provider", "omniroute", "--models-json", str(bom),
                                        "--model", "claude/claude-opus-5-5", "--thinking", "xhigh")
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["status"], plain[1]["status"])

    def assertRefused(self, result, reason):
        err = self.assertError(result, 7, "effort_not_sendable")
        self.assertEqual(err["reason"], reason, err)
        return err

    def test_provider_false_without_override_is_refused(self):
        err = self.assertRefused(self.check("claude/claude-opus-5-xhigh", "xhigh"), "effort_not_sent")
        self.assertEqual((err["provider"], err["model_id"], err["thinking"]),
                         ("omniroute", "claude/claude-opus-5-xhigh", "xhigh"))
        self.assertIn("supportsReasoningEffort", err["message"])
        self.assertIn("claude/claude-opus-5-xhigh", err["message"])
        self.assertIn("claude/claude-opus-5-5", err["alternatives"])
        self.assertNotIn("claude/claude-opus-5-xhigh", err["alternatives"])
        self.assertLessEqual(len(err["alternatives"]), 10)

    def test_null_mapped_level_is_refused(self):
        err = self.assertRefused(self.check("codex/gpt-6.2-sol", "max"), "level_hidden")
        self.assertIn("thinkingLevelMap.max is null", err["message"])
        self.assertIn("codex/gpt-6.2-sol", err["message"])
        self.assertNotIn("codex/gpt-6.2-sol", err["alternatives"])
        self.assertIn("claude/claude-opus-5-5", err["alternatives"])

    def test_xhigh_without_map_string_is_refused(self):
        # Pi offers xhigh and max only when thinkingLevelMap gives a string for them.
        for model, level in (("claude/claude-sonnet-5-5", "xhigh"), ("claude/claude-sonnet-5-5", "max"),
                             ("opencode-go/kimi-k3-max", "xhigh")):
            with self.subTest(model=model, level=level):
                err = self.assertRefused(self.check(model, level), "level_not_opted_in")
                self.assertIn(f"thinkingLevelMap.{level} is a string", err["message"])
                self.assertIn(model, err["message"])
        # A string for the level opts in: opus-5-5 maps xhigh and max.
        self.assertEqual(self.check("claude/claude-opus-5-5", "max")[0], 0)

    def test_non_reasoning_model_is_refused(self):
        err = self.assertRefused(self.check("opencode-go/plain-chat", "high"), "model_not_reasoning")
        self.assertIn("opencode-go/plain-chat", err["message"])
        self.assertIn("reasoning", err["message"])
        self.assertNotIn("opencode-go/plain-chat", err["alternatives"])
        self.assertIn("claude/claude-opus-5-5", err["alternatives"])

    def test_thinking_off_is_ok_even_when_effort_unsupported(self):
        for model in ("claude/claude-opus-5-xhigh", "opencode-go/plain-chat", "claude/claude-opus-5-5"):
            with self.subTest(model=model):
                code, out, err = self.check(model, "off")
                self.assertEqual((code, err), (0, None))
                self.assertEqual((out["status"], out["thinking"]), ("ok", "off"))
                self.assertIsNone(out["sent_effort"])
                self.assertEqual(out["warnings"], [])

    def test_effort_suffix_is_a_warning_not_a_refusal(self):
        # kimi-k3-max is a real model name that merely ends in an effort word.
        code, out, err = self.check("opencode-go/kimi-k3-max", "high")
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["status"], "warn")
        self.assertEqual([w["code"] for w in out["warnings"]], ["effort_suffix_alias"])
        self.assertIn('ends in "-max"', out["warnings"][0]["message"])
        self.assertIn("only --thinking does", out["warnings"][0]["message"])
        # No suffix, no warning.
        self.assertEqual(self.check("claude/claude-opus-5-5", "high")[1]["warnings"], [])

    def test_unset_support_is_a_warning(self):
        code, out, err = self.check("plain-reasoner", "high", provider="bare")
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["status"], "warn")
        self.assertEqual([w["code"] for w in out["warnings"]], ["effort_support_unknown"])
        self.assertIn("supportsReasoningEffort", out["warnings"][0]["message"])
        self.assertEqual((out["supports_reasoning_effort"], out["supports_source"]), (None, "unset"))

    def test_remapped_level_is_a_warning(self):
        code, out, err = self.check("claude/claude-remap-5", "xhigh")
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["status"], out["sent_effort"]), ("warn", "max"))
        self.assertEqual([w["code"] for w in out["warnings"]], ["level_remapped"])
        self.assertIn("xhigh", out["warnings"][0]["message"])
        self.assertIn("max", out["warnings"][0]["message"])
        # A map string that differs only in case or padding is the same level.
        code, out, err = self.check("claude/claude-remap-5", "high")
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["status"], out["warnings"]), ("ok", []))

    def test_model_thinking_suffix_and_conflict(self):
        code, out, err = self.check("claude/claude-opus-5-5:xhigh", None)
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["model_id"], out["thinking"], out["sent_effort"]), ("claude/claude-opus-5-5", "xhigh", "xhigh"))
        # Both given and equal is fine; both given and different is an argument error.
        self.assertEqual(self.check("claude/claude-opus-5-5:xhigh", "xhigh")[0], 0)
        self.assertError(self.check("claude/claude-opus-5-5:xhigh", "high"), 1, "invalid_argument")
        # Neither is an argument error. A colon suffix that is not a level stays part of the id (ids may
        # contain colons), so it is simply an unknown id.
        self.assertError(self.check("claude/claude-opus-5-5", None), 1, "invalid_argument")
        self.assertError(self.check("claude/claude-opus-5-5:turbo", None), 1, "invalid_argument")
        self.assertError(self.check("claude/claude-opus-5-5:turbo", "high"), 2, "not_found")

    def test_unknown_model_is_not_found_and_lists_ids(self):
        err = self.assertError(self.check("claude/claude-opus-9", "high"), 2, "not_found")
        self.assertIn("claude/claude-opus-5-5", err["model_ids"])
        self.assertEqual(err["provider"], "omniroute")
        self.assertIn("exact", err["message"])
        # Unknown provider, and no --provider with an unknown id, are not found as well.
        self.assertError(self.check("claude/claude-opus-5-5", "high", provider="nope"), 2, "not_found")
        self.assertError(self.check("claude/claude-opus-9", "high", provider=None), 2, "not_found")
        # A missing models.json is not found, not a crash.
        self.assertError(self.preflight("--models-json", str(self.pi / "absent.json"), "--model", "x", "--thinking", "high"),
                         2, "not_found")

    def test_same_id_in_two_providers_is_ambiguous(self):
        err = self.assertError(self.check("claude/claude-opus-5-5", "xhigh", provider=None), 3, "ambiguous")
        self.assertEqual(sorted(err["providers"]), ["bare", "omniroute"])
        # --provider narrows it, and a provider prefix on the id resolves it too.
        self.assertEqual(self.check("claude/claude-opus-5-5", "xhigh", provider="bare")[1]["provider"], "bare")
        code, out, err = self.check("omniroute/claude/claude-opus-5-5", "xhigh", provider=None)
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["provider"], out["model_id"]), ("omniroute", "claude/claude-opus-5-5"))
        # A unique id needs no --provider.
        self.assertEqual(self.check("plain-reasoner", "high", provider=None)[1]["provider"], "bare")

    def test_invalid_level_and_malformed_file(self):
        for level in ("turbo", "HIGH", "", "x high"):
            with self.subTest(level=level):
                self.assertError(self.check("claude/claude-opus-5-5", level), 1, "invalid_argument")
        broken = {"not json": "{oops", "no providers": "{}", "providers not an object": '{"providers": []}',
                  "top level list": "[]"}
        for name, text in broken.items():
            with self.subTest(file=name):
                self.models_json().write_text(text, encoding="utf-8")
                self.assertError(self.check("claude/claude-opus-5-5", "high"), 6, "unrecognised_format")

    SECRETS = ("FIXTURE-NOT-A-KEY", "FIXTURE-HEADER-SECRET", "apiKey", "headers")

    def test_output_never_contains_the_api_key(self):
        cases = [("claude/claude-opus-5-5", "xhigh"), ("claude/claude-opus-5-xhigh", "xhigh"),
                 ("codex/gpt-6.2-sol", "max"), ("claude/claude-sonnet-5-5", "xhigh"),
                 ("opencode-go/plain-chat", "high"), ("claude/claude-opus-5-xhigh", "off"),
                 ("opencode-go/kimi-k3-max", "high"), ("claude/claude-remap-5", "xhigh"),
                 ("claude/claude-opus-9", "high"), ("claude/claude-opus-5-5", "turbo")]
        for model, level in cases:
            with self.subTest(model=model, level=level):
                self.check(model, level)
                for secret in self.SECRETS:
                    self.assertNotIn(secret, self.raw_output)
        for kwargs in ({"provider": "bare"}, {"provider": None}):
            with self.subTest(kwargs=kwargs):
                self.check("claude/claude-opus-5-5", "xhigh", **kwargs)
                self.check("plain-reasoner", "high", **kwargs)
                for secret in self.SECRETS:
                    self.assertNotIn(secret, self.raw_output)
        # A broken file must not be echoed back either.
        self.models_json().write_text('{"providers": {"omniroute": {"apiKey": "FIXTURE-NOT-A-KEY", ', encoding="utf-8")
        self.check("claude/claude-opus-5-5", "high")
        self.assertNotIn("FIXTURE-NOT-A-KEY", self.raw_output)


class PiReceiptTests(ReceiptTestCase):
    """pi: a gateway-attested request report from a saved Pi session and the gateway's request log."""

    def session_path(self, rel=PI_OPUS_REL):
        return self.pi / rel

    def log_path(self):
        return self.pi / "app.log"

    def receipt(self, rel=PI_OPUS_REL, *extra):
        return self.pi_receipt("--session-file", str(self.session_path(rel)), "--gateway-log", str(self.log_path()), *extra)

    def test_matching_effort_yields_gateway_attested_request(self):
        code, out, err = self.receipt()
        self.assertEqual((code, err), (0, None))
        self.assertEqual(set(out), PI_RECEIPT_KEYS)
        self.assertFalse(any(key.startswith("effective_") for key in out), "never an effective receipt")
        self.assertEqual((out["level"], out["verified"], out["host"], out["gateway"]),
                         ("gateway-attested-request", False, "pi", "omniroute"))
        self.assertEqual((out["attested_model_id"], out["attested_effort"], out["client_thinking_level"]),
                         ("claude/claude-opus-5-5", "xhigh", "xhigh"))
        self.assertIsNone(out["upstream_model_id"])
        self.assertEqual((out["execution_id"], out["record_count"], out["gateway_request_count"]),
                         (f"pi-{PI_OPUS_ID}", 1, 1))
        self.assertEqual(Path(out["source_path"]), self.session_path())
        self.assertEqual([Path(p) for p in out["gateway_paths"]], [self.log_path()])
        self.assertIn("not an effective receipt", out["note"])

    def test_non_text_provider_model_or_level_is_mixed_or_unknown_settings(self):
        # Derived: an assistant record whose provider, model or thinkingLevel is not text (a list would be unhashable).
        for key, value in (("provider", ["claude"]), ("model", {"id": "x"}), ("thinkingLevel", 5), ("thinkingLevel", ["high"])):
            with self.subTest(key=key, value=value):
                shutil.copy(FIXTURES / "pi" / PI_OPUS_REL, self.session_path())
                records = read_records(self.session_path())
                for record in records:
                    if record.get("type") == "message" and record["message"].get("role") == "assistant":
                        record["message"][key] = value
                write_records(self.session_path(), records)
                self.assertError(self.receipt(), 4, "mixed_or_unknown_settings")

    def test_requests_without_effort_are_refused(self):
        # The issue's failure: Pi recorded thinkingLevel high on an effort-suffixed alias, and the
        # gateway's request lines for it carry no effort= at all.
        err = self.assertError(self.receipt(PI_ALIAS_REL), 4, "mixed_or_unknown_settings")
        self.assertEqual((err["gateway_request_count"], err["requests_without_effort"]), (3, 3))
        self.assertEqual(err["model_id"], "claude/claude-opus-5-xhigh")
        self.assertIn("3 of 3 gateway requests for claude/claude-opus-5-xhigh in the window carried no effort", err["message"])
        self.assertIn("not sent or cannot be attributed", err["message"])
        # One request with an effort among lines without one is refused too.
        text = self.log_path().read_text(encoding="utf-8")
        marker = "claude/claude-opus-5-xhigh | 5 msgs | 4 tools"
        self.assertIn(marker, text)
        self.log_path().write_text(text.replace(marker, marker + " | effort=xhigh"), encoding="utf-8")
        err = self.assertError(self.receipt(PI_ALIAS_REL), 4, "mixed_or_unknown_settings")
        self.assertEqual((err["gateway_request_count"], err["requests_without_effort"]), (3, 2))

    def test_mixed_efforts_in_window_are_refused(self):
        # Another request for the same model inside the window with a different effort: the claim
        # "this session ran at xhigh" can no longer be made without a join key.
        text = self.log_path().read_text(encoding="utf-8")
        extra = ('{"level":30,"time":"2026-12-04T08:04:02.000Z","service":"omniroute","module":"sse","tag":"HTTP",'
                 '"msg":"\\ud83d\\udce5 POST /v1/chat/completions | claude/claude-opus-5-5 | 2 msgs | effort=high"}\n')
        self.log_path().write_text(text + extra, encoding="utf-8")
        err = self.assertError(self.receipt(), 4, "mixed_or_unknown_settings")
        self.assertEqual(sorted(err["efforts"]), ["high", "xhigh"])
        self.assertEqual(err["gateway_request_count"], 2)
        self.assertIn("more than one effort", err["message"])

    def test_no_gateway_lines_in_window_is_not_found(self):
        # A log that holds nothing for this model in the session's window (here: only the other session's lines).
        other = self.tmp / "other.log"
        other.write_text("".join(line + "\n" for line in self.log_path().read_text(encoding="utf-8").splitlines()
                                 if "claude-opus-5-5" not in line), encoding="utf-8")
        err = self.assertError(self.pi_receipt("--session-file", str(self.session_path()), "--gateway-log", str(other)),
                               2, "not_found")
        self.assertEqual(err["reason"], "gateway_requests_missing")
        self.assertEqual((err["gateway_request_count"], err["record_count"]), (0, 1))
        # Fewer gateway requests than assistant turns is not found as well: the alias session has three turns.
        lines = self.log_path().read_text(encoding="utf-8").splitlines()
        short = self.tmp / "short.log"
        short.write_text("\n".join(l for l in lines if "5 msgs" not in l) + "\n", encoding="utf-8")
        err = self.assertError(self.pi_receipt("--session-file", str(self.session_path(PI_ALIAS_REL)),
                                               "--gateway-log", str(short)), 2, "not_found")
        self.assertEqual((err["gateway_request_count"], err["record_count"]), (2, 3))
        # A gateway log that does not exist is not found too.
        err = self.assertError(self.pi_receipt("--session-file", str(self.session_path()),
                                               "--gateway-log", str(self.tmp / "absent.log")), 2, "not_found")
        self.assertIn("absent.log", err["message"])

    def http_line(self, when, model, tail):
        return json.dumps({"level": 30, "time": when, "service": "omniroute", "module": "sse", "tag": "HTTP",
                           "msg": f"\U0001f4e5 POST /v1/chat/completions | {model} | {tail}"}) + "\n"

    def test_other_models_in_window_are_ignored(self):
        # The fixture log already holds a claude-sonnet-5-5 request (effort=low) in the window. Add
        # near-miss ids that contain the session's model id as a prefix, and a ROUTING-only mention.
        extra = (self.http_line("2026-12-04T08:04:01.000Z", "claude/claude-opus-5-5-max", "2 msgs | effort=max")
                 + self.http_line("2026-12-04T08:04:01.500Z", "x/claude/claude-opus-5-5", "2 msgs | effort=low"))
        self.log_path().write_text(self.log_path().read_text(encoding="utf-8") + extra, encoding="utf-8")
        code, out, err = self.receipt()
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["attested_effort"], out["gateway_request_count"]), ("xhigh", 1))

    def routing_line(self, when, text):
        return json.dumps({"level": 30, "time": when, "service": "omniroute", "module": "sse", "tag": "ROUTING",
                           "msg": text}, ensure_ascii=False) + "\n"

    def test_routing_line_gives_upstream_model(self):
        log = self.log_path()
        base = log.read_text(encoding="utf-8")
        log.write_text(base + self.routing_line("2026-12-04T08:04:00.350Z", "claude/claude-opus-5-5 → claude/claude-opus-5-5")
                       + self.routing_line("2026-12-04T08:04:00.360Z", "claude/claude-sonnet-5-5 → claude/claude-sonnet-5"),
                       encoding="utf-8")
        code, out, err = self.receipt()
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["upstream_model_id"], "claude/claude-opus-5-5")
        # Two different upstreams for the model in the window: not attributable, so null.
        log.write_text(base + self.routing_line("2026-12-04T08:04:00.350Z", "claude/claude-opus-5-5 → claude/claude-opus-5-5")
                       + self.routing_line("2026-12-04T08:04:02.350Z", "claude/claude-opus-5-5 → claude/claude-opus-5"),
                       encoding="utf-8")
        self.assertIsNone(self.receipt()[1]["upstream_model_id"])
        # A routing line outside the window is ignored.
        log.write_text(base + self.routing_line("2026-12-04T09:00:00.000Z", "claude/claude-opus-5-5 → claude/claude-opus-5"),
                       encoding="utf-8")
        self.assertIsNone(self.receipt()[1]["upstream_model_id"])

    def test_non_text_gateway_msg_is_refused_and_a_missing_one_is_ignored(self):
        # A line for the session's model in its window whose msg is not text cannot be read as a request or a route.
        base = self.log_path().read_text(encoding="utf-8")

        def gateway_line(tag, **fields):
            record = {"level": 30, "time": "2026-12-04T08:04:00.400Z", "service": "omniroute", "module": "sse",
                      "tag": tag, "model": "claude/claude-opus-5-5", **fields}
            return json.dumps(record, ensure_ascii=False) + "\n"

        cases = {
            "request msg is a list": gateway_line("HTTP", msg=["POST /v1/chat/completions | claude/claude-opus-5-5 | effort=xhigh"]),
            "request msg is a number": gateway_line("HTTP", msg=42),
            "routing msg is a list": gateway_line("ROUTING", msg=["claude/claude-opus-5-5 → claude/claude-opus-5-5"]),
        }
        for label, line in cases.items():
            with self.subTest(case=label):
                self.log_path().write_text(base + line, encoding="utf-8")
                err = self.assertError(self.receipt(), 6, "unrecognised_format")
                self.assertIn(str(self.log_path()), err["message"])
        # A line with no msg, or a null one, has no request or route in it and is ignored.
        for label, line in {"no msg": gateway_line("HTTP"), "null msg": gateway_line("HTTP", msg=None)}.items():
            with self.subTest(case=label):
                self.log_path().write_text(base + line, encoding="utf-8")
                code, out, err = self.receipt()
                self.assertEqual((code, err), (0, None))
                self.assertEqual((out["attested_effort"], out["gateway_request_count"]), ("xhigh", 1))

    def test_response_model_keepalive_is_never_used(self):
        before = self.receipt()
        self.assertEqual(before[0], 0, before)
        records = read_records(self.session_path())
        for record in records:
            message = record.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                self.assertEqual(message["responseModel"], "keepalive")
                message["responseModel"] = "some-other-upstream-model"
                message["responseId"] = "chatcmpl-123"
        write_records(self.session_path(), records)
        self.assertEqual(self.receipt(), before)
        # Dropping both fields changes nothing either.
        for record in records:
            message = record.get("message")
            if isinstance(message, dict):
                message.pop("responseModel", None)
                message.pop("responseId", None)
        write_records(self.session_path(), records)
        self.assertEqual(self.receipt(), before)

    def assertSettingsRefused(self, mutate, label):
        records = read_records(self.session_path())
        mutate(records)
        write_records(self.session_path(), records)
        err = self.assertError(self.receipt(), 4, "mixed_or_unknown_settings")
        self.assertTrue(err["message"].startswith("the session"), (label, err))
        shutil.copy(FIXTURES / "pi" / PI_OPUS_REL, self.session_path())

    def test_mixed_thinking_levels_in_session_are_refused(self):
        def second_turn(**changes):
            def mutate(records):
                last = [r for r in records if (r.get("message") or {}).get("role") == "assistant"][-1]
                copy = json.loads(json.dumps(last))
                copy["id"] = "a0000002"
                copy["message"].update(changes)
                records.append(copy)
            return mutate

        def edit(kind, **changes):
            def mutate(records):
                for record in records:
                    if record["type"] == kind:
                        record.update(changes)
            return mutate

        def drop_level(records):
            for record in records:
                (record.get("message") or {}).pop("thinkingLevel", None)

        cases = {
            "second turn at another level": second_turn(thinkingLevel="high"),
            "second turn on another model": second_turn(model="claude/claude-sonnet-5-5"),
            "second turn on another provider": second_turn(provider="other"),
            "level change record disagrees": edit("thinking_level_change", thinkingLevel="high"),
            "model change record disagrees": edit("model_change", modelId="claude/claude-sonnet-5-5"),
            "provider change record disagrees": edit("model_change", provider="other"),
            "no thinking level recorded": drop_level,
        }
        for label, mutate in cases.items():
            with self.subTest(case=label):
                self.assertSettingsRefused(mutate, label)

    def test_second_user_prompt_is_resumed(self):
        # Derived: a fresh prompt and reply appended to the finished run, as resuming the session writes.
        records = read_records(self.session_path())
        prompt = json.loads(json.dumps([r for r in records if (r.get("message") or {}).get("role") == "user"][-1]))
        reply = json.loads(json.dumps([r for r in records if (r.get("message") or {}).get("role") == "assistant"][-1]))
        prompt["id"], reply["id"] = "u0000002", "a0000002"
        write_records(self.session_path(), records + [prompt, reply])
        err = self.assertError(self.receipt(), 3, "resumed")
        self.assertEqual(err["prompts"], 2)
        self.assertEqual(Path(err["source_path"]), self.session_path())

    def test_unfinished_session_is_incomplete(self):
        def last_assistant(records):
            return [r for r in records if (r.get("message") or {}).get("role") == "assistant"][-1]

        # The last assistant turn stopped for a tool call: the run was still going.
        records = read_records(self.session_path())
        last_assistant(records)["message"]["stopReason"] = "toolUse"
        write_records(self.session_path(), records)
        err = self.assertError(self.receipt(), 5, "incomplete")
        self.assertEqual(Path(err["source_path"]), self.session_path())
        # Other stop reasons (error, aborted, length) are not a finished answer either.
        for reason in ("error", "aborted", "length", None):
            with self.subTest(stop=reason):
                records = read_records(self.session_path())
                message = last_assistant(records)["message"]
                message.pop("stopReason", None)
                if reason:
                    message["stopReason"] = reason
                write_records(self.session_path(), records)
                self.assertError(self.receipt(), 5, "incomplete")
        # A session with a prompt but no assistant turn yet is incomplete.
        records = [r for r in read_records(FIXTURES / "pi" / PI_OPUS_REL) if (r.get("message") or {}).get("role") != "assistant"]
        write_records(self.session_path(), records)
        self.assertError(self.receipt(), 5, "incomplete")
        # A transcript cut mid-record is still being written.
        text = (FIXTURES / "pi" / PI_OPUS_REL).read_text(encoding="utf-8")
        self.session_path().write_text(text[:-40], encoding="utf-8")
        self.assertError(self.receipt(), 5, "incomplete")

    def test_empty_or_partly_written_session_is_incomplete(self):
        # The session file exists, but its first record is not written yet or is cut short.
        self.session_path().write_bytes(b"")
        self.assertError(self.receipt(), 5, "incomplete")
        first = (FIXTURES / "pi" / PI_OPUS_REL).read_text(encoding="utf-8").split("\n")[0]
        self.session_path().write_text(first[:40], encoding="utf-8")
        self.assertError(self.receipt(), 5, "incomplete")

    def test_unrecognised_session_is_refused(self):
        original = read_records(FIXTURES / "pi" / PI_OPUS_REL)

        def assistant(records):
            return [r for r in records if (r.get("message") or {}).get("role") == "assistant"][0]

        def drop_first(records):
            del records[0]

        def no_id(records):
            records[0].pop("id")

        def odd_id(records):
            records[0]["id"] = "../escape"

        def no_prompt(records):
            records[:] = [r for r in records if (r.get("message") or {}).get("role") != "user"]

        def bad_time(records):
            assistant(records)["timestamp"] = "yesterday"

        def no_duration(records):
            assistant(records)["message"].pop("durationMs")

        cases = {"no session record first": drop_first, "session without id": no_id, "session id not an id": odd_id,
                 "no user prompt": no_prompt, "assistant timestamp not ISO": bad_time, "no durationMs": no_duration}
        for label, mutate in cases.items():
            with self.subTest(case=label):
                records = json.loads(json.dumps(original))
                mutate(records)
                write_records(self.session_path(), records)
                self.assertError(self.receipt(), 6, "unrecognised_format")
        # A record that is not JSON in the middle of the file, and a file that is not a transcript.
        lines = (FIXTURES / "pi" / PI_OPUS_REL).read_text(encoding="utf-8").splitlines()
        self.session_path().write_text("\n".join(lines[:3] + ["{oops"] + lines[3:]) + "\n", encoding="utf-8")
        self.assertError(self.receipt(), 6, "unrecognised_format")
        self.session_path().write_text('{"hello": "world"}\n', encoding="utf-8")
        self.assertError(self.receipt(), 6, "unrecognised_format")
        # A session file that does not exist is not found.
        self.assertError(self.pi_receipt("--session-file", str(self.pi / "nope.jsonl"),
                                         "--gateway-log", str(self.log_path())), 2, "not_found")

    def lookup(self, session_id, *extra, **kwargs):
        return self.pi_receipt("--session-id", session_id, "--gateway-log", str(self.log_path()), *extra, **kwargs)

    def test_session_id_lookup_and_ambiguity(self):
        sessions = self.pi / "sessions"  # its directories start with "--", as Pi names them
        code, out, err = self.lookup(PI_OPUS_ID, "--sessions-dir", str(sessions))
        self.assertEqual((code, err), (0, None))
        self.assertEqual(Path(out["source_path"]), self.session_path())
        self.assertEqual(out["execution_id"], f"pi-{PI_OPUS_ID}")
        self.assertError(self.lookup("0b1c2d3e-0000-4000-8000-0000000000ff", "--sessions-dir", str(sessions)), 2, "not_found")
        self.assertError(self.lookup(PI_OPUS_ID, "--sessions-dir", str(self.tmp / "no-such-dir")), 2, "not_found")
        # The same id saved under a second working directory is ambiguous, and names both files.
        other = sessions / "--other-cwd--"
        other.mkdir()
        shutil.copy(self.session_path(), other / self.session_path().name)
        err = self.assertError(self.lookup(PI_OPUS_ID, "--sessions-dir", str(sessions)), 3, "ambiguous")
        self.assertEqual(len(err["candidates"]), 2)
        # An explicit --session-file still picks one.
        self.assertEqual(self.receipt()[0], 0)
        # Unsafe ids never reach the glob, and exactly one of --session-file / --session-id is required.
        for bad in ("../x", "*", "a b", ""):
            with self.subTest(session_id=bad):
                self.assertError(self.lookup(bad, "--sessions-dir", str(sessions)), 1, "invalid_argument")
        self.assertError(self.pi_receipt("--gateway-log", str(self.log_path())), 1, "invalid_argument")
        self.assertError(self.pi_receipt("--session-id", PI_OPUS_ID, "--session-file", str(self.session_path())),
                         1, "invalid_argument")

    def test_default_locations_follow_the_environment(self):
        home = self.tmp / "home"
        log = home / ".omniroute/logs/application/app.log"
        log.parent.mkdir(parents=True)
        shutil.copy(self.log_path(), log)
        agent = home / ".pi/agent"
        (agent / "sessions").mkdir(parents=True)
        shutil.copytree(self.pi / "sessions/--fixture-cwd--", agent / "sessions/--fixture-cwd--")
        # No flags beyond the id: sessions under ~/.pi/agent/sessions, log under ~/.omniroute.
        code, out, err = self.pi_receipt("--session-id", PI_OPUS_ID)
        self.assertEqual((code, err), (0, None))
        self.assertEqual(Path(out["source_path"]).parent.parent, agent / "sessions")
        self.assertEqual([Path(p) for p in out["gateway_paths"]], [log])
        # PI_CODING_AGENT_DIR moves the agent directory; PI_CODING_AGENT_SESSION_DIR moves only the sessions.
        moved = self.tmp / "moved-agent"
        shutil.move(str(agent), str(moved))
        self.assertError(self.pi_receipt("--session-id", PI_OPUS_ID), 2, "not_found")
        code, out, err = self.pi_receipt("--session-id", PI_OPUS_ID, extra_env={"PI_CODING_AGENT_DIR": str(moved)})
        self.assertEqual((code, err), (0, None))
        only = self.tmp / "only-sessions"
        shutil.copytree(moved / "sessions", only)
        code, out, err = self.pi_receipt("--session-id", PI_OPUS_ID, extra_env={"PI_CODING_AGENT_SESSION_DIR": str(only)})
        self.assertEqual((code, err), (0, None))
        self.assertEqual(Path(out["source_path"]).parent.parent, only)
        # models.json for pi-preflight follows PI_CODING_AGENT_DIR the same way.
        shutil.copy(self.pi / "models.json", moved / "models.json")
        code, out, err = self.preflight("--provider", "omniroute", "--model", "claude/claude-opus-5-5", "--thinking", "xhigh",
                                        extra_env={"PI_CODING_AGENT_DIR": str(moved)})
        self.assertEqual((code, err), (0, None))
        self.assertEqual(Path(out["models_json"]), moved / "models.json")
        self.assertError(self.preflight("--provider", "omniroute", "--model", "claude/claude-opus-5-5", "--thinking", "xhigh"),
                         2, "not_found")

    def test_gateway_log_is_streamed_never_read_whole(self):
        # The real log is tens of MB: the scan must iterate it line by line. Run main() in-process with
        # the log opened through a proxy that refuses read()/readlines() and with Path reads blocked.
        spec = importlib.util.spec_from_file_location("receipt_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        log = str(self.log_path())
        real_open = open
        opened = []

        class Streamed:
            def __init__(self, stream):
                self._stream = stream

            def __enter__(self):
                self._stream.__enter__()
                return self

            def __exit__(self, *exc):
                return self._stream.__exit__(*exc)

            def __iter__(self):
                return iter(self._stream)

            def read(self, *args):
                raise AssertionError("the gateway log must not be read whole")

            readlines = readline = read

        def guarded_open(path, *args, **kwargs):
            stream = real_open(path, *args, **kwargs)
            if str(path) != log:
                return stream
            opened.append(str(path))
            return Streamed(stream)

        def refuse(self, *args, **kwargs):
            if str(self) == log:
                raise AssertionError("the gateway log must not be read whole")
            return real_read(self, *args, **kwargs)

        real_read = module.Path.read_text
        module.open = guarded_open
        out = io.StringIO()
        try:
            module.Path.read_text = refuse
            with contextlib.redirect_stdout(out):
                code = module.main(["pi", "--session-file", str(self.session_path()), "--gateway-log", log])
        finally:
            module.Path.read_text = real_read
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["attested_effort"], "xhigh")
        self.assertEqual(opened, [log])

    def test_window_is_the_session_span_with_five_seconds_of_slack(self):
        # The fixture turn ends at 08:04:03.4 after 3.0 s of work: the window is 08:03:55.4 to 08:04:08.4.
        base = self.log_path().read_text(encoding="utf-8")
        inside = self.http_line("2026-12-04T08:03:56.000Z", "claude/claude-opus-5-5", "2 msgs | effort=high")
        outside = self.http_line("2026-12-04T08:03:55.000Z", "claude/claude-opus-5-5", "2 msgs | effort=high")
        self.log_path().write_text(base + outside, encoding="utf-8")
        self.assertEqual(self.receipt()[0], 0)
        self.log_path().write_text(base + inside, encoding="utf-8")
        err = self.assertError(self.receipt(), 4, "mixed_or_unknown_settings")
        self.assertEqual(sorted(err["efforts"]), ["high", "xhigh"])
        late = self.http_line("2026-12-04T08:04:08.000Z", "claude/claude-opus-5-5", "2 msgs | effort=high")
        self.log_path().write_text(base + late, encoding="utf-8")
        self.assertError(self.receipt(), 4, "mixed_or_unknown_settings")
        too_late = self.http_line("2026-12-04T08:04:09.000Z", "claude/claude-opus-5-5", "2 msgs | effort=high")
        self.log_path().write_text(base + too_late, encoding="utf-8")
        self.assertEqual(self.receipt()[0], 0)

    def test_timestamps_with_offsets_and_short_fractions_are_read_as_instants(self):
        records = read_records(self.session_path())
        for record in records:
            if (record.get("message") or {}).get("role") == "assistant":
                record["timestamp"] = "2026-12-04T18:04:03.4+10:00"  # the same instant as 08:04:03.400Z
        write_records(self.session_path(), records)
        code, out, err = self.receipt()
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["gateway_request_count"], 1)

    def test_attested_effort_may_differ_from_the_client_level_and_is_reported_as_the_gateways(self):
        records = read_records(self.session_path())
        for record in records:
            if record["type"] == "thinking_level_change":
                record["thinkingLevel"] = "high"
            if (record.get("message") or {}).get("role") == "assistant":
                record["message"]["thinkingLevel"] = "high"
        write_records(self.session_path(), records)
        code, out, err = self.receipt()
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["client_thinking_level"], out["attested_effort"]), ("high", "xhigh"))

    def test_efforts_compare_case_insensitively_and_rotated_logs_are_all_read(self):
        lines = self.log_path().read_text(encoding="utf-8").splitlines()
        first, second = self.tmp / "app.log.1", self.tmp / "app.log"
        first.write_text("\n".join(l for l in lines if "08:04:00.300Z" not in l) + "\n", encoding="utf-8")
        second.write_text("\n".join(l for l in lines if "08:04:00.300Z" in l).replace("effort=xhigh", "effort=XHIGH") + "\n",
                          encoding="utf-8")
        code, out, err = self.pi_receipt("--session-file", str(self.session_path()), "--gateway-log", str(first),
                                         "--gateway-log", str(second))
        self.assertEqual((code, err), (0, None))
        self.assertEqual((out["attested_effort"], out["gateway_request_count"]), ("xhigh", 1))
        self.assertEqual([Path(p) for p in out["gateway_paths"]], [first, second])


class ReadOnlyTests(ReceiptTestCase):
    def test_script_never_writes(self):
        scripts_before = tree_state(SCRIPT.parent)
        before = tree_state(self.tmp)
        self.claude(LIVE_AGENT)
        self.claude(SYNTHETIC_AGENT)
        self.claude("affffffffffffffff")
        self.claude("../x")
        self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
        self.codex(PARENT_B, "--since", "2026-12-02T00:00:00Z")
        self.codex(MIXED_PARENT, "--since", "2026-11-30T00:00:00Z")
        # The Pi subcommands read models.json, saved sessions and the gateway log, and write nothing.
        for model, level in (("claude/claude-opus-5-5", "xhigh"), ("claude/claude-opus-5-xhigh", "xhigh"),
                             ("claude/claude-opus-9", "high"), ("opencode-go/kimi-k3-max", "high")):
            self.preflight("--provider", "omniroute", "--models-json", str(self.pi / "models.json"),
                           "--model", model, "--thinking", level)
        log = str(self.pi / "app.log")
        self.pi_receipt("--session-file", str(self.pi / PI_OPUS_REL), "--gateway-log", log)
        self.pi_receipt("--session-file", str(self.pi / PI_ALIAS_REL), "--gateway-log", log)
        self.pi_receipt("--session-id", PI_OPUS_ID, "--sessions-dir", str(self.pi / "sessions"), "--gateway-log", log)
        self.pi_receipt("--session-id", "missing", "--sessions-dir", str(self.pi / "sessions"), "--gateway-log", log)
        self.assertEqual(tree_state(self.tmp), before)
        self.assertEqual(tree_state(SCRIPT.parent), scripts_before)

    def test_stdlib_check_catches_indented_and_comma_imports(self):
        synthetic = "import os, requests\ndef f():\n    import urllib3\n    from collections import deque\n"
        self.assertEqual(imported_top_level_names(synthetic), {"os", "requests", "urllib3", "collections"})
        dotted_and_relative = "import urllib.request\nfrom .run_identity import RUN_ID\nfrom run_identity import RUN_ID\n"
        self.assertEqual(imported_top_level_names(dotted_and_relative), {"urllib", "run_identity"})

    def test_script_is_stdlib_only_and_opens_nothing_for_writing(self):
        source = SCRIPT.read_text(encoding="utf-8")
        imports = imported_top_level_names(source)
        # stdlib plus the shipped sibling scripts receipt.py imports (run_identity,
        # dispatch_guard), whether at column 0 or indented as fallbacks.
        self.assertLessEqual(imports, {"argparse", "datetime", "json", "os", "pathlib", "re", "stat", "sys"}
                             | {"run_identity", "dispatch_guard"})
        for forbidden in ("write_text", "write_bytes", "mkdir", "unlink", "rename", "replace(", "remove(",
                          "rmtree", "'w'", '"w"', "'a'", '"a"', "subprocess"):
            self.assertNotIn(forbidden, source)


class TildeOverrideReceiptTests(ReceiptTestCase):
    """PXa-5: a literal ~/... CODEX_HOME / CLAUDE_CONFIG_DIR names the same records as its absolute spelling."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        shutil.copytree(self.projects, self.home / ".claude-alt" / "projects")
        shutil.copytree(self.sessions, self.home / ".codex-alt" / "sessions")
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}

    def test_env_names_the_fixture_home_on_windows(self):
        self.assertEqual(self.env.get("USERPROFILE"), str(self.home))
        self.assertEqual(self.env.get("HOME"), str(self.home))

    def test_find_claude_finds_the_transcript_through_a_tilde_claude_config_dir(self):
        absolute = self.run_script("claude", "--agent-id", LIVE_AGENT, "--session-id", LIVE_SESSION,
                                   extra_env=dict(self.env, CLAUDE_CONFIG_DIR=str(self.home / ".claude-alt")))
        tilde = self.run_script("claude", "--agent-id", LIVE_AGENT, "--session-id", LIVE_SESSION,
                                extra_env=dict(self.env, CLAUDE_CONFIG_DIR="~/.claude-alt"))
        self.assertEqual(absolute[0], 0, absolute)
        self.assertEqual(tilde[0], 0, tilde)
        self.assertEqual(tilde[1]["effective_model_id"], absolute[1]["effective_model_id"])
        self.assertEqual(tilde[1]["effective_effort"], absolute[1]["effective_effort"])
        self.assertEqual(Path(tilde[1]["source_path"]), Path(absolute[1]["source_path"]))

    def test_find_codex_finds_the_child_through_a_tilde_codex_home(self):
        absolute = self.run_script("codex", "--parent-thread", PARENT_A, "--now", FIXTURE_NOW,
                                   extra_env=dict(self.env, CODEX_HOME=str(self.home / ".codex-alt")))
        tilde = self.run_script("codex", "--parent-thread", PARENT_A, "--now", FIXTURE_NOW,
                                extra_env=dict(self.env, CODEX_HOME="~/.codex-alt"))
        self.assertEqual(absolute[0], 0, absolute)
        self.assertEqual(tilde[0], 0, tilde)
        self.assertEqual(tilde[1]["effective_model_id"], absolute[1]["effective_model_id"])
        self.assertEqual(tilde[1]["effective_effort"], absolute[1]["effective_effort"])
        self.assertEqual(Path(tilde[1]["source_path"]), Path(absolute[1]["source_path"]))




class PiGatewayLogIdentityTests(ReceiptTestCase):
    @_hostcase.needs_symlinks
    def test_duplicate_gateway_files_do_not_satisfy_assistant_turn_count(self):
        session = self.pi / PI_OPUS_REL
        records = read_records(session)
        records.append(next(record for record in records if record.get("type") == "message"
                            and record["message"].get("role") == "assistant"))
        write_records(session, records)
        log = self.pi / "app.log"
        alias = self.pi / "alias.log"
        alias.symlink_to(log)
        rotated = self.pi / "rotated.log"
        shutil.copyfile(log, rotated)
        args = ("--session-file", str(session), "--gateway-log", str(log))
        for duplicate in (log, alias):
            with self.subTest(duplicate=duplicate):
                error = self.assertError(self.pi_receipt(*args, "--gateway-log", str(duplicate)), 2, "not_found")
                self.assertEqual((error["reason"], error["gateway_request_count"]), ("gateway_requests_missing", 1))
        code, out, err = self.pi_receipt(*args, "--gateway-log", str(rotated))
        self.assertEqual((code, err), (0, None))
        self.assertEqual(out["gateway_request_count"], 2)


if __name__ == "__main__":
    unittest.main()
