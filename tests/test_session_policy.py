"""Observable recommendation contracts; no platform settings are changed."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from skills.optimax.scripts import ladder, session_policy as policy


class SessionPolicyTests(unittest.TestCase):
    def test_orchestrator_mapping(self):
        for platform, family, low_effort in (("claude", "haiku", "xhigh"), ("codex", "terra", "medium")):
            for complexity in ("low", "medium", "high", "super_high", None):
                with self.subTest(platform=platform, complexity=complexity):
                    result = policy.orchestrator_recommendation(platform, complexity)
                    self.assertEqual(result["family"], family if complexity == "low" else ("sonnet" if platform == "claude" else "terra"))
                    self.assertEqual(result["effort"], low_effort if complexity == "low" else "high")
                    self.assertTrue(result["reason"])
                    self.assertIs(result.get("applied"), False)
                    self.assertEqual(bool(result.get("assumption")), complexity is None)

    def test_native_context_retains_current_and_exposes_baseline(self):
        for platform, mode, model, effort in (("codex", "codex-ultra", "current-codex", "ultra"),
                                               ("claude", "claude-ultracode", "current-claude", "high")):
            for active in (True, None):
                with self.subTest(platform=platform, active=active):
                    result = policy.orchestrator_recommendation(platform, "high", dict(
                        mode=mode, active=active, model_id=model, effort=effort))
                    self.assertEqual((result["model_id"], result["effort"]), (model, effort))
                    self.assertEqual(result["native_context"]["active"], active)
                    self.assertEqual(result["baseline"]["effort"], "high")
                    self.assertFalse(result["applied"])
        off = policy.orchestrator_recommendation("codex", "low", dict(mode="codex-ultra", active=False))
        self.assertEqual((off["family"], off["effort"]), ("terra", "medium"))

    def test_native_context_validation(self):
        invalid = [True, {}, {"mode": "claude-ultracode", "active": False},
                   {"mode": "codex-ultra", "active": 1},
                   {"mode": "codex-ultra", "active": True},
                   {"mode": "codex-ultra", "active": None, "model_id": " ", "effort": "high"},
                   {"mode": "codex-ultra", "active": True, "model_id": "x", "effort": False},
                   {"mode": "codex-ultra", "active": False, "model_id": "x"},
                   {"mode": "codex-ultra", "active": False, "extra": 1}]
        for context in invalid:
            with self.subTest(context=context), self.assertRaises(ValueError):
                policy.orchestrator_recommendation("codex", "high", context)

    def test_advisor_mapping_and_consultation(self):
        ladders = {"claude": [("opus", "high"), ("fable", "medium"), ("opus", "xhigh")],
                   "codex": [("sol", "high"), ("sol", "max"), ("astra", "xhigh")]}
        for platform, ladder in ladders.items():
            for complexity, step in (("low", 0), ("medium", 0), ("high", 1), ("super_high", 2), (None, 0)):
                for purpose in ("planning", "design", "execution"):
                    for needed in (False, True):
                        with self.subTest(platform=platform, complexity=complexity, purpose=purpose, needed=needed):
                            result = policy.advisor_context(platform, complexity, purpose, needed)
                            required = purpose in ("planning", "design")
                            allowed = required or complexity != "low"
                            self.assertEqual(result["required"], required)
                            self.assertEqual(result["allowed"], allowed)
                            self.assertEqual(result["consult"], required or (allowed and needed))
                            self.assertEqual(result["starting_step"], step)
                            self.assertEqual((result["family"], result["effort"]), ladder[step])
                            self.assertEqual(result["advice_level"], "medium" if complexity in ("low", None) else complexity)
                            self.assertEqual(bool(result.get("assumption")), complexity is None)

    def test_invalid_inputs(self):
        for platform in ("", "Claude", "other", None, 1, [], {}):
            with self.subTest(platform=platform):
                with self.assertRaises(ValueError):
                    policy.orchestrator_recommendation(platform, "low")
                with self.assertRaises(ValueError):
                    policy.advisor_context(platform, "low", "planning")
        for complexity in ("", "super-high", 0, True, [], {}):
            with self.subTest(complexity=complexity):
                with self.assertRaises(ValueError):
                    policy.orchestrator_recommendation("codex", complexity)
                with self.assertRaises(ValueError):
                    policy.advisor_context("codex", complexity, "planning")
        for purpose in ("", "review", None, [], 1):
            with self.assertRaises(ValueError):
                policy.advisor_context("codex", "medium", purpose)
        for needed in (0, 1, None, "true", [], {}):
            with self.assertRaises(ValueError):
                policy.advisor_context("codex", "medium", "execution", needed)

    def test_fresh_return_values(self):
        first = policy.orchestrator_recommendation("codex")
        first["family"] = "changed"
        self.assertEqual(policy.orchestrator_recommendation("codex")["family"], "terra")
        first = policy.advisor_context("claude", None, "planning")
        first["family"] = "changed"
        self.assertEqual(policy.advisor_context("claude", None, "planning")["family"], "opus")

    def test_advisor_context_equals_the_ladder_slice_for_every_contextual_version_and_platform(self):
        for version in (*sorted(ladder.CONTEXTUAL_ADVISOR_POLICIES), None):
            ladders, _ = ladder.policy(version or ladder.POLICY_VERSION)
            for platform in ("claude", "codex"):
                rungs = ladders[(platform, "advisor")][:3]
                for step, complexity in enumerate(("medium", "high", "super_high")):
                    with self.subTest(version=version, platform=platform, complexity=complexity):
                        result = policy.advisor_context(platform, complexity, "planning", policy_version=version)
                        self.assertEqual((result["family"], result["effort"]), rungs[step])
                        self.assertEqual(result["starting_step"], step)

    def test_advisor_context_defaults_to_v7_and_frozen_v6_floors_remain_resolvable(self):
        expected = [("opus", "high"), ("fable", "medium"), ("opus", "xhigh")]
        v6 = {"claude": [("opus", "medium"), *expected[1:]],
              "codex": [("sol", "xhigh"), ("sol", "max"), ("astra", "max")]}
        for step, complexity in enumerate(("medium", "high", "super_high")):
            result = policy.advisor_context("claude", complexity, "planning")
            self.assertEqual((result["family"], result["effort"]), expected[step])
            self.assertEqual(result, policy.advisor_context("claude", complexity, "planning",
                                                            policy_version=ladder.POLICY_VERSION))
            for host, pairs in v6.items():
                old = policy.advisor_context(host, complexity, "planning", policy_version=ladder.SIXTH_POLICY_VERSION)
                self.assertEqual((old["family"], old["effort"]), pairs[step])
        old = policy.advisor_context("claude", "high", "planning", policy_version=ladder.FOURTH_POLICY_VERSION)
        self.assertEqual((old["family"], old["effort"]), ("opus", "high"))
        self.assertEqual(policy.advisor_context("codex", "high", "planning")["family"], "sol")

    def test_advisor_context_rejects_unknown_or_non_contextual_policy(self):
        for version in ("unknown", 4, {}, "optimal-ultra-ladder-v1", "optimal-ultra-ladder-v2"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                policy.advisor_context("claude", "high", "planning", policy_version=version)

    def test_executor_tier_routing(self):
        for complexity in ("low", "medium", "high"):
            self.assertEqual(policy.executor_tier(complexity), complexity)
            self.assertEqual(policy.executor_tier(complexity, "general"), complexity)
            self.assertEqual(policy.executor_tier(complexity, "visual_design"), "design")
            self.assertEqual(policy.executor_tier(complexity, "business_doc"), "design")
        self.assertEqual(policy.executor_tier(None), "medium")
        self.assertEqual(policy.executor_tier(None, "visual_design"), "design")
        self.assertEqual(policy.executor_tier(None, "business_doc"), "design")

    def test_executor_tier_rejects_invalid_input(self):
        for complexity in ("", "super_high", "Low", 0, True, [], {}):
            with self.subTest(complexity=complexity), self.assertRaises(ValueError):
                policy.executor_tier(complexity)
        for work_kind in ("", "design", "visual", None, 1, [], {}):
            with self.subTest(work_kind=work_kind), self.assertRaises(ValueError):
                policy.executor_tier("low", work_kind)
        self.assertEqual(policy.WORK_KINDS, ("general", "visual_design", "business_doc"))


class ImportBytecodeTests(unittest.TestCase):
    """A plugin edit untrusts Codex hooks, so importing these modules without -B must not write bytecode for their siblings beside them.

    Python writes a module's own bytecode before its body runs, so the importer sets the flag for that one file;
    session_policy sets it before its sibling imports, so the sibling ladder is never written.
    """

    def run_import(self, temp, code):
        scripts = Path(__file__).resolve().parents[1] / "skills/optimax/scripts"
        copy = Path(temp) / "scripts"
        shutil.copytree(scripts, copy, ignore=shutil.ignore_patterns("__pycache__"))
        completed = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); %s" % (str(copy), code)],
                                   cwd=temp, capture_output=True, text=True, timeout=120)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return sorted(str(path.relative_to(temp)) for path in Path(temp).rglob("*.pyc"))

    def test_the_sibling_ladder_is_not_cached_when_session_policy_is_imported_without_dash_b(self):
        with tempfile.TemporaryDirectory() as temp:
            written = self.run_import(temp, "import session_policy")
        self.assertEqual([name for name in written if "ladder" in name], [], written)

    def test_import_bytecode_claim_is_scoped_to_script_runs(self):
        root = Path(__file__).resolve().parents[1]
        phrase = "only when run as a script; importing a helper needs `-b`"
        docs = {}
        for name in ("skills/optimax/references/calculator.md", "skills/optimax/references/platforms.md"):
            text = re.sub(r"\s+", " ", (root / name).read_text(encoding="utf-8")).lower()
            docs[name] = text
            with self.subTest(doc=name):
                self.assertIn(phrase, text)
                self.assertIn("sys.dont_write_bytecode", text)
        self.assertNotIn("even without `-b`", docs["skills/optimax/references/calculator.md"])

    def test_a_flagged_importer_writes_no_bytecode_for_the_policy_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            written = self.run_import(temp, "sys.dont_write_bytecode = True; import session_policy, ladder, work_breakdown")
            self.assertEqual(written, [])
            self.assertEqual(sorted(str(path.relative_to(temp)) for path in Path(temp).rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
