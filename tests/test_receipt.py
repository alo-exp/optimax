"""Receipt finder contracts against sanitised copies of real host records.

Fixtures under tests/fixtures/receipt were produced by sanitize.py from real
Claude Code subagent transcripts and Codex child rollouts (prompts, tool payloads,
paths and account ids stripped). Variants that no real record exhibits (mixed
model, missing effort, a fresh resume prompt, truncation) are derived from those
copies inside the tests and say so. The S10 coordinator copy keeps toolEndsTurn, which
sanitize.py does not list. The nested Codex child is synthetic: a real child's record shapes
with its ids and agent paths replaced.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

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
RECEIPT_KEYS = {"effective_model_id", "effective_effort", "execution_id", "source_path", "host", "record_count"}


def tree_state(root):
    state = {}
    for path in sorted(Path(root).rglob("*")):
        info = path.lstat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        state[str(path.relative_to(root))] = (info.st_mode, info.st_size, info.st_mtime_ns, digest)
    return state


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
        self.work = self.tmp / "cwd"
        self.work.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *args, tz=None):
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.tmp / "home")}
        if tz:
            env["TZ"] = tz
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], cwd=self.work,
                                capture_output=True, text=True, env=env, timeout=60)
        out = json.loads(result.stdout) if result.stdout.strip() else None
        err = json.loads(result.stderr) if result.stderr.strip() else None
        return result.returncode, out, err

    def claude(self, agent, *extra):
        return self.run_script("claude", "--agent-id", agent, "--projects-dir", str(self.projects), *extra)

    def codex(self, parent, *extra, tz=None):
        # Pin "today" to the fixture day so the scan never depends on the machine clock.
        now = () if "--now" in extra else ("--now", FIXTURE_NOW)
        return self.run_script("codex", "--parent-thread", parent, "--sessions-dir", str(self.sessions), *now, *extra, tz=tz)

    def assertError(self, result, code, error):
        returncode, out, err = result
        self.assertEqual(returncode, code, (out, err))
        self.assertIsNone(out, "errors must not print a receipt on stdout")
        self.assertIsNotNone(err, "errors must print a JSON object on stderr")
        self.assertEqual(err["error"], error, err)
        self.assertTrue(err.get("message"))
        return err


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

    def test_session_id_narrows_and_wrong_session_is_not_found(self):
        code, out, err = self.claude(LIVE_AGENT, "--session-id", LIVE_SESSION)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], LIVE_AGENT)
        self.assertError(self.claude(LIVE_AGENT, "--session-id", "209add1c-7ade-410b-9e4c-363a69c145d0"), 2, "not_found")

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

    def test_wrong_parent_thread_finds_nothing(self):
        # A child's own id, the root of the root, and an unrelated thread have no children here.
        for parent in (CHILD_A, CHILD_B2, "01a237ff-0000-7000-8000-000000000000"):
            with self.subTest(parent=parent):
                self.assertError(self.codex(parent, "--since", "2026-12-01T00:00:00Z"), 2, "not_found")

    def test_mixed_turn_settings_are_refused(self):
        # Real: a child whose turns ran on two different model/effort pairs.
        self.assertError(self.codex(MIXED_PARENT, "--since", "2026-11-30T00:00:00Z"), 4, "mixed_or_unknown_settings")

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
        self.assertError(self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z"), 3, "resumed")

    def test_local_date_folder_is_scanned_when_utc_date_differs(self):
        # The child's rollout lives in the writer's local-date folder 2026/12/03 while
        # its UTC start is 2026-12-02T16:53Z. At 17:00Z Sydney is already on 12-03.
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

    def test_unrelated_or_foreign_files_do_not_break_search(self):
        folder = self.sessions / "2026/12/03"
        (folder / "rollout-2026-12-03T00-00-00-junk.jsonl").write_text("not json\n")
        (folder / "rollout-2026-12-03T00-00-01-other.jsonl").write_text('{"type": "something_else"}\n')
        code, out, err = self.codex(PARENT_A, "--since", "2026-12-02T00:00:00Z")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["execution_id"], CHILD_A)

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

    def test_invalid_arguments_are_rejected(self):
        self.assertError(self.codex("../../etc"), 1, "invalid_argument")
        self.assertError(self.codex(PARENT_A, "--since", "yesterday"), 1, "invalid_argument")
        self.assertError(self.run_script("gemini"), 1, "invalid_argument")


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
        self.assertEqual(tree_state(self.tmp), before)
        self.assertEqual(tree_state(SCRIPT.parent), scripts_before)

    def test_script_is_stdlib_only_and_opens_nothing_for_writing(self):
        source = SCRIPT.read_text(encoding="utf-8")
        imports = set(re.findall(r"^(?:from|import) ([a-z_]+)", source, re.MULTILINE))
        self.assertLessEqual(imports, {"argparse", "datetime", "json", "os", "pathlib", "re", "sys"})
        for forbidden in ("write_text", "write_bytes", "mkdir", "unlink", "rename", "replace(", "remove(",
                          "rmtree", "'w'", '"w"', "'a'", '"a"', "subprocess"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
