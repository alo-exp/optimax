"""Observable preparation, fail-closed capability, and receipt contracts."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from _deepjson import run_unlimited_depth
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'skills/optimax'
SPEC = importlib.util.spec_from_file_location("native_dispatch", ROOT / "scripts/native_dispatch.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)
# A run ID as performance.py makes it (uuid4().hex); the markers prepare returns are derived from it.
RUN_ID = "d4fb667b0f8c461880fc1dd93a56941d"


def reservation(platform="codex"):
    """The fields `prepare` returns that this adapter reads, including the markers it returns for the run."""
    result = dict(run_id=RUN_ID, epoch="epoch-7", platform=platform, role="executor",
                  family="codex" if platform == "codex" else "opus",
                  model_id="codex-exact-v1" if platform == "codex" else "claude-opus-exact-v1",
                  effort="xhigh" if platform == "codex" else "high", mode="direct",
                  brief_marker="optimax-run: " + RUN_ID)
    if platform == "codex":
        result["task_name_marker"] = "ox_" + RUN_ID[:12]
    return result


CLAUDE_MODELS = {"haiku": "haiku-test", "sonnet": "sonnet-test", "opus": "opus-test", "fable": "fable-test"}
CODEX_MODELS = {"terra": "terra-test", "sol": "sol-test"}


def claude_live_capabilities():
    """The Agent tool as a host reports it: model and effort are requested fields, and the alias map names the family."""
    return dict(schema_verified=True, tool="claude.agent", allowed_arguments=["model", "effort", "prompt"],
                required_arguments=["model", "effort", "prompt"],
                argument_map=dict(model="model", effort="effort", prompt="prompt"),
                supported_models=["haiku", "sonnet", "opus", "fable"],
                model_aliases={"haiku-test": "haiku", "sonnet-test": "sonnet", "opus-test": "opus", "fable-test": "fable"},
                supported_efforts=["high", "xhigh", "max", "medium"])


def claude_agent_capabilities():
    """The live Agent tool schema with its `subagent_type` field, which names the Optimax role agent (F1-5)."""
    result = claude_live_capabilities()
    result["allowed_arguments"] = result["allowed_arguments"] + ["subagent_type", "description"]
    return result


def codex_live_capabilities():
    return dict(schema_verified=True, tool="collaboration.spawn_agent",
                allowed_arguments=["model", "reasoning_effort", "message", "fork_turns", "task_name"],
                required_arguments=["model", "reasoning_effort", "message", "fork_turns", "task_name"],
                argument_map=dict(model="model", effort="reasoning_effort", prompt="message", fork="fork_turns"),
                supported_models=["terra-test", "sol-test"], supported_efforts=["low", "medium", "high", "xhigh", "max"])


def capabilities(platform="codex"):
    codex = platform == "codex"
    return dict(schema_verified=True, effective_settings_verified=True,
                effective_model_id="codex-exact-v1" if codex else "claude-opus-exact-v1",
                effective_effort="xhigh" if codex else "high",
                tool="collaboration.spawn_agent" if codex else "claude.agent",
                allowed_arguments=["model", "reasoning_effort", "message", "fork_turns", "task_name"] if codex
                else ["model", "effort", "prompt"],
                required_arguments=["model", "reasoning_effort", "message", "fork_turns", "task_name"] if codex
                else ["model", "effort", "prompt"],
                argument_map=dict(model="model", effort="reasoning_effort", prompt="message",
                                  fork="fork_turns") if codex else
                dict(model="model", effort="effort", prompt="prompt"),
                supported_models=["codex-exact-v1"] if codex else ["opus"],
                model_aliases={} if codex else {"claude-opus-exact-v1": "opus"},
                supported_efforts=["xhigh"] if codex else ["high"])


class DispatchTests(unittest.TestCase):
    def test_claude_advisor_max_requires_verified_support_and_exact_receipt(self):
        r = reservation("claude") | {"role": "advisor", "effort": "max"}
        c = capabilities("claude") | {"effective_effort": "max", "supported_efforts": ["high", "max"]}
        result = adapter.prepare_dispatch(r, "Review.", "claude-agent", c)
        self.assertEqual(result["arguments"]["effort"], "max")
        self.assertEqual(result["arguments"]["model"], "opus")
        receipt = dict(run_id=r["run_id"], epoch=r["epoch"], requested_model_id=r["model_id"],
                       requested_effort="max", effective_model_id=r["model_id"],
                       effective_effort="max", execution_id="native-max")
        self.assertEqual(adapter.validate_receipt(r, receipt), receipt)
        with self.assertRaises(ValueError):
            adapter.validate_receipt(r, receipt | {"effective_effort": "xhigh"})
        with self.assertRaisesRegex(ValueError, "effort"):
            adapter.prepare_dispatch(r, "Review.", "claude-agent", c | {"supported_efforts": ["high"]})

    def test_codex_exact_overrides_and_selfcontained_provenance(self):
        result = adapter.prepare_dispatch(reservation(), "Fix the exact brief.\nKeep tests.", "codex-spawn", capabilities())
        self.assertEqual(result["tool"], "collaboration.spawn_agent")
        self.assertEqual(set(result["arguments"]), {"model", "reasoning_effort", "message", "fork_turns", "task_name"})
        self.assertEqual(result["arguments"]["model"], "codex-exact-v1")
        self.assertEqual(result["arguments"]["reasoning_effort"], "xhigh")
        self.assertEqual(result["arguments"]["fork_turns"], "none")
        for text in (RUN_ID, "epoch-7", "executor", "Fix the exact brief.\nKeep tests."):
            self.assertIn(text, result["arguments"]["message"])
        self.assertEqual(result["provenance"]["requested_model_id"], "codex-exact-v1")

    def test_reservation_budget_line_fills_only_missing_brief_budget(self):
        budget_line = ("Turn budget: 40 turns (~1.5M tokens). At about 80% of it, "
                       "stop and write a handoff report (done, not done, next step).")
        brief = "Do the assigned work."
        budgeted_brief = brief + "\n" + budget_line
        prose = brief + '\nDo not copy the "Turn budget:" label into the report.'
        different_budget = brief + "\nTurn budget: 20 turns."
        quoted_budget = brief + '\nExample: "' + budget_line + '"'
        for platform, route, field in (("codex", "codex-spawn", "message"),
                                       ("claude", "claude-agent", "prompt")):
            for case, extra, original, expected in (
                ("append", {"brief_budget_line": budget_line}, brief, budgeted_brief),
                ("label in prose", {"brief_budget_line": budget_line}, prose, prose + "\n" + budget_line),
                ("different line", {"brief_budget_line": budget_line}, different_budget,
                 different_budget + "\n" + budget_line),
                ("quote in prose", {"brief_budget_line": budget_line}, quoted_budget, quoted_budget + "\n" + budget_line),
                ("exact line", {"brief_budget_line": budget_line}, budgeted_brief, budgeted_brief),
                ("no reservation budget", {}, brief, brief),
            ):
                with self.subTest(route=route, case=case):
                    result = adapter.prepare_dispatch(reservation(platform) | extra, original, route,
                                                      capabilities(platform))
                    prompt = result["arguments"][field]
                    self.assertEqual(prompt.partition("\n\nTask brief:\n")[2], expected)

    def test_supported_requested_controls_allow_dispatch_without_effective_evidence(self):
        for platform, route in (("codex", "codex-spawn"), ("claude", "claude-agent")):
            for evidence in ({}, {"effective_settings_verified": False},
                             {"effective_settings_verified": False,
                              "effective_model_id": None, "effective_effort": None}):
                c = capabilities(platform)
                for key in ("effective_settings_verified", "effective_model_id", "effective_effort"):
                    c.pop(key)
                c.update(evidence)
                with self.subTest(platform=platform, evidence=evidence):
                    try:
                        result = adapter.prepare_dispatch(reservation(platform), "Do the assigned work.", route, c)
                    except ValueError as exc:
                        self.fail("Supported requested controls must permit dispatch without effective evidence: " + str(exc))
                    self.assertEqual(result["arguments"]["model"], "codex-exact-v1" if platform == "codex" else "opus")
                    self.assertEqual(result["arguments"]["reasoning_effort" if platform == "codex" else "effort"],
                                     reservation(platform)["effort"])
                    if platform == "codex":
                        self.assertEqual(result["arguments"]["fork_turns"], "none")
                    self.assertIs(result["provenance"]["effective_settings_verified"], False)
                    for key in ("effective_model_id", "effective_effort", "execution_id"):
                        self.assertNotIn(key, result["provenance"])
                    with self.assertRaises(ValueError):
                        adapter.validate_receipt(reservation(platform), result["provenance"])

    def test_known_effective_override_blocks_even_without_verification_flag(self):
        for platform, route in (("codex", "codex-spawn"), ("claude", "claude-agent")):
            for key in ("effective_model_id", "effective_effort"):
                c = capabilities(platform)
                c.pop("effective_settings_verified")
                c[key] = "known-conflicting-override"
                with self.subTest(platform=platform, key=key), self.assertRaisesRegex(ValueError, key + ".*conflicts"):
                    adapter.prepare_dispatch(reservation(platform), "Work.", route, c)

    def test_requested_only_dispatch_preserves_schema_and_static_argument_fences(self):
        cases = (
            ({"schema_verified": False}, "verified actual tool schema"),
            ({"supported_models": []}, "requested model"),
            ({"supported_efforts": []}, "requested effort"),
            ({"static_arguments": {"model": "other"}}, "cannot override"),
            ({"static_arguments": {"fork_turns": "all"}}, "cannot override"),
            ({"static_arguments": {"unknown": "value"}}, "unsupported fields"),
        )
        for change, message in cases:
            c = capabilities()
            for key in ("effective_settings_verified", "effective_model_id", "effective_effort"):
                c.pop(key)
            c.update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_claude_explicit_supported_alias_and_actual_argument_mapping(self):
        c = capabilities("claude")
        c["argument_map"] = dict(model="model_name", effort="thinking_effort", prompt="task")
        c["allowed_arguments"] = ["model_name", "thinking_effort", "task"]
        c["required_arguments"] = list(c["allowed_arguments"])
        result = adapter.prepare_dispatch(reservation("claude"), "Research this.", "claude-agent", c)
        self.assertEqual(set(result["arguments"]), set(c["allowed_arguments"]))
        self.assertEqual(result["arguments"]["model_name"], "opus")
        self.assertEqual(result["arguments"]["thinking_effort"], "high")

    def test_flat_workflow_is_always_rejected_with_truthful_fallback(self):
        c = capabilities("claude")
        c["tool"] = "claude.workflow.stage"
        with self.assertRaisesRegex(ValueError, "WorkflowInput.*script.*scriptPath.*resumeFromRunId.*direct-agent"):
            adapter.prepare_dispatch(reservation("claude"), "Work.", "claude-workflow", c)

    def test_effective_settings_claims_never_attest_execution(self):
        for platform, route in (("codex", "codex-spawn"), ("claude", "claude-agent")):
            for verified in (True, False):
                c = capabilities(platform) | {"effective_settings_verified": verified}
                with self.subTest(platform=platform, verified=verified):
                    result = adapter.prepare_dispatch(reservation(platform), "Work.", route, c)
                    self.assertIs(result["provenance"]["effective_settings_verified"], False)
            c = capabilities(platform) | {"effective_settings_verified": 1}
            with self.subTest(platform=platform, malformed=True), self.assertRaisesRegex(ValueError, "effective"):
                adapter.prepare_dispatch(reservation(platform), "Work.", route, c)

    def test_role_specific_leaf_fence_in_every_brief(self):
        for platform, route in (("codex", "codex-spawn"), ("claude", "claude-agent")):
            for role in ("executor", "advisor"):
                r = reservation(platform)
                r["role"] = role
                result = adapter.prepare_dispatch(r, "Do the task.", route, capabilities(platform))
                prompt = result["arguments"]["message" if platform == "codex" else "prompt"]
                for term in ("root owns", "enable/off", "Advisor consultation", "WBS expansion", "dispatch", "runtime ledger", "inherited skills", "scheduler"):
                    with self.subTest(platform=platform, role=role, term=term):
                        self.assertIn(term, prompt)
                if role == "executor":
                    # SKILL.md: "Helpers can start helpers on both hosts", so the fence must not forbid nested dispatch.
                    for term in ("Helpers can start helpers on both hosts", "no Advisor", "request scope or replan from root"):
                        self.assertIn(term, prompt)
                    self.assertNotIn("no recursive delegation", prompt)
                else:
                    for term in ("read-only advice", "no implementation", "no mutations", "no recursive Advisor"):
                        self.assertIn(term, prompt)

    def test_effort_must_be_expressible_and_declared_supported(self):
        for route in ("claude-agent",):
            for change in ("mapping", "allowed", "supported"):
                c = capabilities("claude")
                if change == "mapping":
                    c["argument_map"].pop("effort")
                elif change == "allowed":
                    c["allowed_arguments"].remove("effort")
                else:
                    c["supported_efforts"] = ["low"]
                with self.subTest(route=route, change=change), self.assertRaisesRegex(ValueError, "effort"):
                    adapter.prepare_dispatch(reservation("claude"), "Work.", route, c)

    def test_codex_overrides_cannot_be_renamed_or_aliased(self):
        for change in ("renamed", "alias", "fork"):
            c = capabilities()
            if change == "renamed":
                c["argument_map"]["effort"] = "effort"
                c["allowed_arguments"].append("effort")
            elif change == "alias":
                c["model_aliases"] = {"codex-exact-v1": "codex"}
                c["supported_models"] = ["codex"]
            else:
                c["argument_map"].pop("fork")
            with self.subTest(change=change), self.assertRaises(ValueError):
                adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_rejects_unsupported_routes_platforms_models_and_bad_input(self):
        cases = [
            (reservation(), "Work.", "unknown", capabilities()),
            (reservation("claude"), "Work.", "codex-spawn", capabilities()),
            (reservation(), "", "codex-spawn", capabilities()),
            (None, "Work.", "codex-spawn", capabilities()),
            (reservation(), "Work.", "codex-spawn", {}),
        ]
        c = capabilities()
        c["supported_models"] = []
        cases.append((reservation(), "Work.", "codex-spawn", c))
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                adapter.prepare_dispatch(*args)

    def test_rejects_missing_identity_and_duplicate_mapping(self):
        for key in ("run_id", "epoch", "role", "model_id", "effort", "family"):
            r = reservation()
            r.pop(key)
            with self.subTest(key=key), self.assertRaises(ValueError):
                adapter.prepare_dispatch(r, "Work.", "codex-spawn", capabilities())
        c = capabilities("claude")
        c["argument_map"]["effort"] = "model"
        with self.assertRaisesRegex(ValueError, "distinct"):
            adapter.prepare_dispatch(reservation("claude"), "Work.", "claude-agent", c)

    def test_does_not_mutate_any_input_and_is_repeatable(self):
        args = [reservation(), "Work.", "codex-spawn", capabilities()]
        original = copy.deepcopy(args)
        self.assertEqual(adapter.prepare_dispatch(*args), adapter.prepare_dispatch(*args))
        self.assertEqual(args, original)

    def test_receipt_exact_consistency_does_not_attest_authenticity(self):
        r = reservation()
        receipt = dict(run_id=r["run_id"], epoch=r["epoch"], requested_model_id=r["model_id"],
                       requested_effort=r["effort"], effective_model_id=r["model_id"],
                       effective_effort=r["effort"], execution_id="native-123")
        self.assertEqual(adapter.validate_receipt(r, receipt), receipt)
        for key in receipt:
            bad = dict(receipt)
            bad[key] = "" if key == "execution_id" else "mismatch"
            with self.subTest(key=key), self.assertRaises(ValueError):
                adapter.validate_receipt(r, bad)
        missing = dict(receipt)
        missing.pop("effective_effort")
        with self.assertRaises(ValueError):
            adapter.validate_receipt(r, missing)

    def test_actual_tool_required_arguments_and_static_fields_are_checked(self):
        # task_name is derived from the reservation (see the task name tests), so the generic rule is exercised with another field.
        c = capabilities()
        c["allowed_arguments"].append("workspace")
        c["required_arguments"].append("workspace")
        with self.assertRaisesRegex(ValueError, "required"):
            adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)
        c["static_arguments"] = {"workspace": "project"}
        self.assertEqual(adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)["arguments"]["workspace"], "project")
        for static in ({"model": "different"}, {"unknown": "value"}):
            c["static_arguments"] = static
            with self.subTest(static=static), self.assertRaises(ValueError):
                adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_invalid_modes_and_schema_shapes_block_with_fallback(self):
        r = reservation()
        r["mode"] = "unsupported-wrapper"
        with self.assertRaisesRegex(ValueError, "direct-agent"):
            adapter.prepare_dispatch(r, "Work.", "codex-spawn", capabilities())
        for key, value in (("schema_verified", 1), ("required_arguments", None),
                           ("allowed_arguments", "model"), ("supported_models", [None]),
                           ("model_aliases", []), ("static_arguments", [])):
            c = capabilities()
            c[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_claude_prompt_starts_with_the_reservation_marker_line(self):
        result = adapter.prepare_dispatch(reservation("claude"), "Do the assigned work.", "claude-agent", capabilities("claude"))
        self.assertEqual(result["arguments"]["prompt"].split("\n", 1)[0], "optimax-run: " + RUN_ID)

    def test_reservation_brief_marker_must_be_its_own_run_marker(self):
        for marker in (None, "", "optimax-run: other-run", "optimax-run: " + RUN_ID + "\nextra", "- optimax-run: " + RUN_ID):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "brief_marker"):
                adapter.prepare_dispatch(reservation("claude") | {"brief_marker": marker}, "Work.", "claude-agent",
                                         capabilities("claude"))

    def test_codex_task_name_is_the_marker_with_an_optional_label(self):
        marker = "ox_" + RUN_ID[:12]
        result = adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", capabilities())
        self.assertEqual(result["arguments"]["task_name"], marker)
        labelled = capabilities() | {"static_arguments": {"task_name": marker + "_tests"}}
        self.assertEqual(adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", labelled)["arguments"]["task_name"],
                         marker + "_tests")

    def test_codex_static_task_name_must_be_the_marker_with_a_label(self):
        marker = "ox_" + RUN_ID[:12]
        for name in ("worker", "run-42", "ox_000000000000", marker + "_", marker + "x", marker + "/tests", "/root/" + marker):
            c = capabilities() | {"static_arguments": {"task_name": name}}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "task_name"):
                adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_codex_reservation_without_its_own_task_name_marker_is_rejected(self):
        for marker in (None, "ox_" + "0" * 12, "ox_" + RUN_ID[:11], "ox_" + RUN_ID[:12].upper()):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "task_name_marker"):
                adapter.prepare_dispatch(reservation() | {"task_name_marker": marker}, "Work.", "codex-spawn", capabilities())

    def test_codex_route_needs_a_task_name_argument_in_the_actual_schema(self):
        c = capabilities()
        c["allowed_arguments"].remove("task_name")
        c["required_arguments"].remove("task_name")
        with self.assertRaisesRegex(ValueError, "task_name"):
            adapter.prepare_dispatch(reservation(), "Work.", "codex-spawn", c)

    def test_p3_r1_04_a_run_id_outside_the_guard_grammar_is_refused(self):
        # dispatch_guard.py reads run ids as [A-Za-z0-9_.-]{1,64}: a marker built from anything else could not be read.
        for bad in ("abc\ndef", "a b", "a/b", "x" * 65, "a:b", "run\u00e9", "ab\n", "a;b"):
            for platform in ("claude", "codex"):
                with self.subTest(run_id=bad, platform=platform), self.assertRaisesRegex(ValueError, "run_id"):
                    r = reservation(platform) | {"run_id": bad, "brief_marker": "optimax-run: " + bad}
                    if platform == "codex":
                        r["task_name_marker"] = "ox_" + bad[:12]
                    adapter.prepare_dispatch(r, "Work.", "codex-spawn" if platform == "codex" else "claude-agent",
                                             capabilities(platform))

    def test_p3_r1_04_a_receipt_check_refuses_the_same_run_ids(self):
        bad = "a b"
        with self.assertRaisesRegex(ValueError, "run_id must be 1 to 64"):
            adapter.validate_receipt(reservation() | {"run_id": bad}, {})

    def test_p3_r1_04_ids_the_guard_reads_are_accepted(self):
        for good in (RUN_ID, "run-42", "A.b_c-9", "x" * 64):
            with self.subTest(run_id=good):
                r = reservation("claude") | {"run_id": good, "brief_marker": "optimax-run: " + good}
                prepared = adapter.prepare_dispatch(r, "Work.", "claude-agent", capabilities("claude"))
                self.assertTrue(prepared["arguments"]["prompt"].startswith("optimax-run: " + good + "\n"))

    def test_cli_deeply_nested_request_fails_with_one_error_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deep.json"
            path.write_text('{"reservation": ' + "[" * 100000 + "]" * 100000 + "}", encoding="utf-8")
            done = subprocess.run([sys.executable, str(ROOT / "scripts/native_dispatch.py"), str(path)],
                                  capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertEqual(done.stdout, "")
            self.assertEqual(len(done.stderr.strip().splitlines()), 1)
            self.assertNotIn("Traceback", done.stderr)

    def test_cl_003_cli_deep_nesting_fails_with_one_error_line_when_the_parser_has_no_depth_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "deep.json"
            path.write_text('{"reservation": ' + "[" * 100000 + "]" * 100000 + "}", encoding="utf-8")
            done = run_unlimited_depth(ROOT / "scripts/native_dispatch.py", [path])
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertEqual(done.stdout, "")
            self.assertEqual(len(done.stderr.strip().splitlines()), 1)
            self.assertTrue(done.stderr.startswith("error: "), done.stderr)
            self.assertNotIn("Traceback", done.stderr)

    def test_cli_prepares_json_without_touching_input_or_creating_outputs(self):
        req = dict(reservation=reservation(), brief="Work.", route="codex-spawn", capabilities=capabilities())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.json"
            content = json.dumps(req)
            path.write_text(content)
            done = subprocess.run([sys.executable, str(ROOT / "scripts/native_dispatch.py"), str(path)],
                                  capture_output=True, text=True, check=False, cwd=directory)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["arguments"]["fork_turns"], "none")
            self.assertEqual(path.read_text(), content)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_cli_invalid_request_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text("{}")
            done = subprocess.run([sys.executable, str(ROOT / "scripts/native_dispatch.py"), str(path)],
                                  capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 2)
            self.assertIn("error:", done.stderr)
            self.assertNotIn("Traceback", done.stderr)


class RoleAgentArgumentTests(unittest.TestCase):
    """F1-5 (0.7.7 final review): on a plugin install that ships agents/*.md, the claude-agent route names the role
    agent, so the guard allows the adapter's output unmodified."""

    def prepare(self, role="executor", family="opus", capabilities=None, **static):
        run = dict(reservation("claude"), role=role, family=family, model_id=family + "-test")
        c = capabilities or claude_agent_capabilities()
        if static:
            c["static_arguments"] = static
        return adapter.prepare_dispatch(run, "Do it.", "claude-agent", c)["arguments"]

    def test_the_role_and_family_name_the_role_agent(self):
        for role, family, agent in (("executor", "opus", "optimax:optimax-executor"),
                                    ("executor", "sonnet", "optimax:optimax-executor"),
                                    ("executor", "haiku", "optimax:optimax-executor-haiku"),
                                    ("advisor", "opus", "optimax:optimax-advisor"),
                                    ("advisor", "haiku", "optimax:optimax-advisor")):
            with self.subTest(role=role, family=family):
                self.assertEqual(self.prepare(role, family)["subagent_type"], agent)

    def test_conflicting_static_subagent_type_is_refused_with_the_matching_agent(self):
        for role, family, expected, conflicts in (
            ("executor", "opus", "optimax:optimax-executor",
             ("general-purpose", "claude", "", "  ", None, "optimax:optimax-executor-haiku")),
            ("executor", "haiku", "optimax:optimax-executor-haiku",
             ("optimax:optimax-advisor", "optimax-executor")),
            ("advisor", "opus", "optimax:optimax-advisor",
             ("optimax:optimax-executor", "optimax-reviewer", " Optimax:Optimax-Reviewer-Haiku ")),
        ):
            for agent in conflicts:
                with self.subTest(role=role, family=family, agent=agent), self.assertRaisesRegex(ValueError, expected):
                    self.prepare(role, family, subagent_type=agent)

    def test_a_matching_static_subagent_type_is_kept(self):
        for role, family, agent in (("executor", "opus", "optimax:optimax-executor"),
                                    ("executor", "haiku", "optimax-executor-haiku"),
                                    ("advisor", "opus", "optimax:optimax-advisor")):
            with self.subTest(role=role, family=family):
                self.assertEqual(self.prepare(role, family, subagent_type=agent)["subagent_type"], agent)

    def test_an_unrelated_static_subagent_type_is_kept(self):
        self.assertEqual(self.prepare(subagent_type="custom-review")["subagent_type"], "custom-review")

    def test_static_subagent_type_is_kept_without_the_matching_agent_file(self):
        with mock.patch.object(adapter, "_plugin_has", return_value=False):
            for agent in ("general-purpose", "optimax:optimax-advisor"):
                with self.subTest(agent=agent):
                    self.assertEqual(self.prepare(subagent_type=agent)["subagent_type"], agent)

    def test_no_subagent_type_without_the_agent_file_or_the_schema_field(self):
        with mock.patch.object(adapter, "_plugin_has", return_value=False):
            self.assertNotIn("subagent_type", self.prepare())
        self.assertNotIn("subagent_type", self.prepare(capabilities=claude_live_capabilities()))

    def test_the_plugin_check_finds_the_shipped_agents(self):
        self.assertTrue(adapter._plugin_has("optimax-executor-haiku"))
        self.assertFalse(adapter._plugin_has("optimax-missing"))

    def test_codex_arguments_carry_no_subagent_type(self):
        result = adapter.prepare_dispatch(reservation(), "Do it.", "codex-spawn", capabilities())
        self.assertNotIn("subagent_type", result["arguments"])


class ReservationThroughGuardTests(unittest.TestCase):
    """Real `prepare` reservations go through the adapter, then unchanged through the real dispatch guard."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "project"
        self.root.mkdir()
        (base / "home").mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(("OPTIMAX_", "CLAUDE_", "CODEX_"))}
        for name in ("GH_CONFIG_DIR", "GH_HOST", "GLAB_CONFIG_DIR", "GITLAB_HOST", "XDG_CONFIG_HOME"):
            self.env.pop(name, None)  # the guard and the controller read these for the user id: never the developer's
        self.env.update(HOME=str(base / "home"), OPTIMAX_USER="alice", OPTIMAX_PREFS_PATH=str(base / "prefs.json"),
                        CLAUDE_PROJECT_DIR=str(self.root))
        environment = mock.patch.dict(os.environ, self.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        scripts = str(ROOT / "scripts")
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        from performance import Engine
        self.Engine = Engine

    def guard(self, tool, session, tool_input, scripts=ROOT / "scripts"):
        payload = {"session_id": session, "cwd": str(self.root), "hook_event_name": "PreToolUse",
                   "tool_name": tool, "tool_input": tool_input}
        return subprocess.run([sys.executable, "-I", "-B", str(scripts / "dispatch_guard.py")],
                              input=json.dumps(payload), text=True, capture_output=True, env=self.env, timeout=60)

    def test_claude_prepared_dispatch_is_allowed_and_the_same_brief_without_its_marker_is_denied(self):
        engine = self.Engine(self.root, "alice")
        engine.set_enabled("claude-session", True, platform="claude")
        run = engine.prepare("claude-session", "claude", "executor", tier="low", models=CLAUDE_MODELS,
                             available_steps=list(range(8)))
        prepared = adapter.prepare_dispatch(run, "Do the assigned work.", "claude-agent", claude_agent_capabilities())
        tool_input = prepared["arguments"]  # F1-5: the adapter's output, unmodified
        self.assertEqual(tool_input["subagent_type"], "optimax:optimax-executor-haiku")
        allowed = self.guard("Agent", "claude-session", tool_input)
        self.assertEqual((allowed.returncode, allowed.stdout.strip(), allowed.stderr), (0, "", ""))
        # Control: without its marker line the same dispatch is denied, so the allowance above is not vacuous.
        unmarked = dict(tool_input, prompt=tool_input["prompt"].replace(run["brief_marker"] + "\n", "", 1))
        denied = self.guard("Agent", "claude-session", unmarked)
        self.assertEqual(denied.returncode, 0, denied.stderr)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_claude_cli_uses_the_same_local_role_agent_as_the_guard(self):
        plugin = self.root.with_name("skill-only")
        scripts = plugin / "skills" / "optimax" / "scripts"
        scripts.parent.mkdir(parents=True)
        scripts.symlink_to(ROOT / "scripts", target_is_directory=True)
        session = "claude-session"
        engine = self.Engine(self.root, "alice")
        engine.set_enabled(session, True, platform="claude")
        run = engine.prepare(session, "claude", "executor", tier="low", models=CLAUDE_MODELS,
                             available_steps=list(range(8)))
        request = dict(reservation=run, brief="Do the assigned work.", route="claude-agent",
                       capabilities=claude_agent_capabilities())
        path = plugin / "request.json"

        def prepare(**static):
            request["capabilities"]["static_arguments"] = static
            path.write_text(json.dumps(request), encoding="utf-8")
            return subprocess.run([sys.executable, "-I", "-B", str(scripts / "native_dispatch.py"), str(path)],
                                  text=True, capture_output=True, env=self.env, timeout=60)

        def assert_allowed(result, expected_type):
            self.assertEqual(result.returncode, 0, result.stderr)
            tool_input = json.loads(result.stdout)["arguments"]
            if expected_type is None:
                self.assertNotIn("subagent_type", tool_input)
            else:
                self.assertEqual(tool_input["subagent_type"], expected_type)
            allowed = self.guard("Agent", session, tool_input, scripts=scripts)
            self.assertEqual((allowed.returncode, allowed.stdout.strip(), allowed.stderr), (0, "", ""))

        with self.subTest(static_type=None):
            assert_allowed(prepare(), None)
        with self.subTest(static_type="general-purpose"):
            assert_allowed(prepare(subagent_type="general-purpose"), "general-purpose")

        name = "optimax-executor-haiku"
        agent = plugin / "agents" / (name + ".md")
        agent.parent.mkdir()
        agent.write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
        assert_allowed(prepare(), "optimax:" + name)
        rejected = prepare(subagent_type="general-purpose")
        self.assertEqual(rejected.returncode, 2, rejected.stderr)
        self.assertIn("static subagent_type conflicts with the prepared role; use optimax:" + name, rejected.stderr)

    def test_codex_prepared_spawn_is_allowed_under_its_task_name_and_another_name_is_denied(self):
        engine = self.Engine(self.root, "alice")
        engine.set_enabled("codex-session", True, platform="codex")
        run = engine.prepare("codex-session", "codex", "executor", "low", CODEX_MODELS, list(range(7)))
        prepared = adapter.prepare_dispatch(run, "Do the assigned work.", "codex-spawn", codex_live_capabilities())
        allowed = self.guard("spawn_agent", "codex-session", prepared["arguments"])
        self.assertEqual((allowed.returncode, allowed.stdout.strip(), allowed.stderr), (0, "", ""))
        denied = self.guard("spawn_agent", "codex-session", dict(prepared["arguments"], task_name="worker"))
        self.assertEqual(denied.returncode, 0, denied.stderr)
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
