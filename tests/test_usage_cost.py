"""usage_cost: list-price token cost from Claude transcripts and the observation sidecar.

All fixtures are small synthetic JSONL files written into temporary directories.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/optimax/scripts"))

import usage_cost  # noqa: E402

M = 1_000_000


def prompt(text="do it"):
    return {"type": "user", "message": {"role": "user", "content": text}}


def tool_result():
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}


def assistant(msg_id, model="claude-opus-5-5", inp=0, out=0, cw=None, cr=0, cc=None, **extra):
    usage = {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr}
    if cw is not None:
        usage["cache_creation_input_tokens"] = cw
    if cc is not None:
        usage["cache_creation"] = cc
    record = {"type": "assistant", "message": {"id": msg_id, "model": model, "role": "assistant",
                                               "content": [], "usage": usage}}
    record.update(extra)
    return record


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, records, name="t.jsonl", raw_tail=""):
        path = self.dir / name
        path.write_text("".join(json.dumps(r) + "\n" for r in records) + raw_tail, encoding="utf-8")
        return path


class PriceTableTest(unittest.TestCase):
    def test_version_and_rates(self):
        self.assertEqual(usage_cost.PRICE_TABLE_VERSION, "anthropic-2026-12-04")
        table = usage_cost.PRICES
        self.assertEqual(table["claude-opus-5-5"][0][1],
                         {"input": 4.0, "cw5m": 5.0, "cw1h": 8.0, "cr": 0.20, "out": 20.0})
        self.assertEqual(table["claude-sonnet-5-5"][0][1],
                         {"input": 2.0, "cw5m": 2.50, "cw1h": 4.0, "cr": 0.10, "out": 10.0})
        self.assertEqual(table["claude-fable-5-2"][0][1],
                         {"input": 8.0, "cw5m": 10.0, "cw1h": 16.0, "cr": 0.20, "out": 40.0})
        self.assertEqual([limit for limit, _ in table["claude-haiku-5-5"]], [100000, None])


class PriceKeyTest(unittest.TestCase):
    def test_the_price_key_is_an_exact_family_match_after_normalising(self):
        for name in ("claude-opus-5-5", "claude-opus-5-5[1m]", "claude-opus-5-5-20261201", " claude-opus-5-5 "):
            with self.subTest(model=name):
                self.assertEqual(usage_cost.price_key(usage_cost.normalize_model(name)), "claude-opus-5-5")
        for name in ("claude-opus-5-50", "claude-opus-5-5-1", "claude-sonnet-5-55", "claude-haiku-5-5x"):
            with self.subTest(model=name):
                self.assertIsNone(usage_cost.price_key(usage_cost.normalize_model(name)))
                self.assertIsNone(usage_cost.estimate_cost(name, 1000))


class SummaryTest(FixtureCase):
    def test_single_opus_request_cost(self):
        path = self.write([prompt(), assistant("m1", inp=1000, out=500, cw=2000, cr=3000)])
        s = usage_cost.summarize_claude_transcript(path)
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["requests"], 1)
        self.assertEqual(s["tokens"], {"input": 1000, "cache_write_5m": 2000, "cache_write_1h": 0,
                                       "cache_read": 3000, "output": 500})
        expected = (1000 * 4 + 2000 * 5 + 3000 * 0.20 + 500 * 20) / M
        self.assertAlmostEqual(s["cost_usd"], expected, places=9)
        self.assertEqual(s["price_table"], "anthropic-2026-12-04")
        self.assertEqual(list(s["models"]), ["claude-opus-5-5"])
        self.assertAlmostEqual(s["models"]["claude-opus-5-5"]["cost_usd"], expected, places=9)

    def test_haiku_tier_boundary_is_per_request(self):
        low = assistant("a", model="claude-haiku-5-5", inp=100_000, out=1000)       # exactly 100k
        high = assistant("b", model="claude-haiku-5-5", inp=100_001, out=1000)      # 100,001
        s_low = usage_cost.summarize_claude_transcript(self.write([prompt(), low], "low.jsonl"))
        s_high = usage_cost.summarize_claude_transcript(self.write([prompt(), high], "high.jsonl"))
        self.assertAlmostEqual(s_low["cost_usd"], (100_000 * 0.10 + 1000 * 0.50) / M, places=9)
        self.assertAlmostEqual(s_high["cost_usd"], (100_001 * 0.50 + 1000 * 2.50) / M, places=9)

    def test_haiku_prompt_counts_cache_tokens(self):
        # input + cache write + cache read decide the tier: 60k + 30k + 10k + 1 = 100,001
        rec = assistant("a", model="claude-haiku-5-5", inp=60_000, cw=30_000, cr=10_001, out=0)
        s = usage_cost.summarize_claude_transcript(self.write([prompt(), rec]))
        expected = (60_000 * 0.50 + 30_000 * 0.625 + 10_001 * 0.05) / M
        self.assertAlmostEqual(s["cost_usd"], expected, places=9)

    def test_haiku_tier_is_decided_per_request_not_per_total(self):
        a = assistant("a", model="claude-haiku-5-5", inp=60_000, out=0)
        b = assistant("b", model="claude-haiku-5-5", inp=60_000, out=0)   # total 120k, each low tier
        s = usage_cost.summarize_claude_transcript(self.write([prompt(), a, b]))
        self.assertAlmostEqual(s["cost_usd"], (120_000 * 0.10) / M, places=9)

    def test_mixed_models_break_down_per_model(self):
        recs = [prompt(),
                assistant("a", model="claude-opus-5-5", inp=1000, out=100),
                assistant("b", model="claude-sonnet-5-5-20261201", inp=2000, out=200),
                assistant("c", model="claude-sonnet-5-5[1m]", inp=500, out=50)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["requests"], 3)
        self.assertEqual(sorted(s["models"]), ["claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertEqual(s["models"]["claude-sonnet-5-5"]["requests"], 2)
        self.assertEqual(s["tokens"]["input"], 3500)
        opus = (1000 * 4 + 100 * 20) / M
        sonnet = (2500 * 2 + 250 * 10) / M
        self.assertAlmostEqual(s["cost_usd"], opus + sonnet, places=9)

    def test_dedupe_by_message_id(self):
        recs = [prompt(),
                assistant("m1", inp=100, out=10),
                assistant("m1", inp=100, out=10),   # same message split over lines
                assistant("m2", inp=200, out=20)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["requests"], 2)
        self.assertEqual(s["tokens"]["input"], 300)
        self.assertEqual(s["tokens"]["output"], 30)

    def test_cache_write_split_from_cache_creation(self):
        rec = assistant("m1", cw=1500, cc={"ephemeral_5m_input_tokens": 500, "ephemeral_1h_input_tokens": 1000})
        s = usage_cost.summarize_claude_transcript(self.write([prompt(), rec]))
        self.assertEqual(s["tokens"]["cache_write_5m"], 500)
        self.assertEqual(s["tokens"]["cache_write_1h"], 1000)
        self.assertAlmostEqual(s["cost_usd"], (500 * 5 + 1000 * 8) / M, places=9)

    def test_cache_write_without_split_is_5m(self):
        rec = assistant("m1", cw=1500)
        s = usage_cost.summarize_claude_transcript(self.write([prompt(), rec]))
        self.assertEqual(s["tokens"]["cache_write_5m"], 1500)
        self.assertEqual(s["tokens"]["cache_write_1h"], 0)

    def test_cache_write_split_missing_only_in_object_uses_total(self):
        rec = assistant("m1", cw=1500, cc={})
        s = usage_cost.summarize_claude_transcript(self.write([prompt(), rec]))
        self.assertEqual(s["tokens"]["cache_write_5m"], 1500)
        self.assertEqual(s["tokens"]["cache_write_1h"], 0)

    def test_tool_result_records_do_not_count_as_resume(self):
        recs = [prompt(), assistant("a", inp=1), tool_result(), assistant("b", inp=1)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["requests"], 2)

    def test_resumed_transcript_is_unknown(self):
        recs = [prompt("first"), assistant("a", inp=1000, out=10), prompt("again"), assistant("b", inp=1000, out=10)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])
        self.assertIn("resumed", s["reason"])

    def test_meta_and_compact_summary_users_are_not_prompts(self):
        meta = {"type": "user", "isMeta": True, "message": {"role": "user", "content": "note"}}
        compact = {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "sum"}}
        recs = [prompt(), assistant("a", inp=1), meta, compact, assistant("b", inp=1)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "ok")

    def test_missing_file_is_unknown_not_zero(self):
        s = usage_cost.summarize_claude_transcript(self.dir / "absent.jsonl")
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])
        self.assertEqual(s["requests"], 0)
        self.assertEqual(s["price_table"], "anthropic-2026-12-04")

    def test_directory_path_is_unknown(self):
        s = usage_cost.summarize_claude_transcript(self.dir)
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])

    def test_no_usage_records_is_unknown(self):
        recs = [prompt(), {"type": "assistant", "message": {"id": "x", "model": "claude-opus-5-5", "content": []}}]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])

    def test_usage_without_input_or_output_tokens_is_unknown(self):
        for usage in ({}, {"cache_read_input_tokens": 1000}):
            with self.subTest(usage=usage):
                record = assistant("a")
                record["message"]["usage"] = usage
                result = usage_cost.summarize_claude_transcript(self.write([prompt(), record]))
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["cost_usd"])

    def test_synthetic_and_api_error_records_are_ignored(self):
        recs = [prompt(),
                assistant("s", model="<synthetic>", inp=999),
                assistant("e", inp=999, isApiErrorMessage=True),
                assistant("a", inp=10)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["requests"], 1)
        self.assertEqual(s["tokens"]["input"], 10)

    def test_unknown_model_counts_tokens_but_not_cost(self):
        recs = [prompt(), assistant("a", model="claude-opus-5-5", inp=1000),
                assistant("b", model="mystery-model-9", inp=2000, out=5)]
        s = usage_cost.summarize_claude_transcript(self.write(recs))
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])
        self.assertEqual(s["tokens"]["input"], 3000)
        self.assertEqual(s["requests"], 2)
        self.assertIsNone(s["models"]["mystery-model-9"]["cost_usd"])
        self.assertAlmostEqual(s["models"]["claude-opus-5-5"]["cost_usd"], 1000 * 4 / M, places=9)

    def test_truncated_final_line_is_tolerated(self):
        path = self.write([prompt(), assistant("a", inp=10)], raw_tail='{"type": "assistant", "mess')
        s = usage_cost.summarize_claude_transcript(path)
        self.assertEqual(s["status"], "ok")
        self.assertEqual(s["requests"], 1)

    def test_a_user_record_whose_message_is_not_an_object_is_unknown(self):
        for odd in ("go", ["go"], 5, True):
            with self.subTest(message=odd):
                path = self.write([prompt(), {"type": "user", "message": odd}, assistant("m1", inp=10)])
                result = usage_cost.summarize_claude_transcript(path)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["cost_usd"])

    def test_a_non_finite_usage_value_is_unknown(self):
        for raw in ("Infinity", "-Infinity", "NaN"):
            with self.subTest(value=raw):
                line = json.dumps(assistant("m1", inp=10, out=5)).replace('"output_tokens": 5', '"output_tokens": ' + raw)
                path = self.write([prompt()], raw_tail=line + "\n")
                result = usage_cost.summarize_claude_transcript(path)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["cost_usd"])
        self.assertEqual(usage_cost._int(float("inf")), 0)

    def test_an_invalid_token_count_is_unknown(self):
        for field in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                      "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"):
            for value in (None, -0.5, True, "5"):
                with self.subTest(field=field, value=value):
                    record = assistant("m1", inp=10, out=5)
                    usage = record["message"]["usage"]
                    counts = usage.setdefault("cache_creation", {}) if field.startswith("ephemeral_") else usage
                    counts[field] = value
                    result = usage_cost.summarize_claude_transcript(self.write([prompt(), record]))
                    self.assertEqual(result["status"], "unknown")
                    self.assertIsNone(result["cost_usd"])

    def test_oversize_file_is_unknown(self):
        path = self.write([prompt(), assistant("a", inp=10)])
        s = usage_cost.summarize_claude_transcript(path, max_bytes=10)
        self.assertEqual(s["status"], "unknown")
        self.assertIsNone(s["cost_usd"])

    def test_non_utf8_bytes_do_not_crash(self):
        path = self.dir / "bin.jsonl"
        path.write_bytes(b"\xff\xfe\x00garbage\n")
        s = usage_cost.summarize_claude_transcript(path)
        self.assertEqual(s["status"], "unknown")


class SidecarTest(FixtureCase):
    def test_observation_record_fields(self):
        path = self.write([prompt(), assistant("a", inp=10, out=2)])
        summary = usage_cost.summarize_claude_transcript(path)
        record = usage_cost.observation_record("run-1", summary)
        self.assertEqual(record, {
            "schema": "observation-1", "run_id": "run-1", "tokens": summary["tokens"],
            "requests": 1, "cost_usd": summary["cost_usd"],
            "price_table": "anthropic-2026-12-04", "status": "ok"})

    def test_observation_record_of_unknown_keeps_null_cost(self):
        summary = usage_cost.summarize_claude_transcript(self.dir / "absent.jsonl")
        record = usage_cost.observation_record("run-2", summary)
        self.assertEqual(record["status"], "unknown")
        self.assertIsNone(record["cost_usd"])

    def test_round_trip_with_corrupt_trailing_line(self):
        sidecar = self.dir / "sub" / "observations.jsonl"
        usage_cost.append_sidecar(sidecar, {"schema": "observation-1", "run_id": "a"})
        usage_cost.append_sidecar(sidecar, {"schema": "observation-1", "run_id": "b"})
        with open(sidecar, "a", encoding="utf-8") as fh:
            fh.write('{"schema": "observation-1", "run_i')   # crash mid-write
        records = usage_cost.read_sidecar(sidecar)
        self.assertEqual([r["run_id"] for r in records], ["a", "b"])

    def test_append_after_truncated_line_starts_a_fresh_line(self):
        sidecar = self.dir / "observations.jsonl"
        usage_cost.append_sidecar(sidecar, {"run_id": "a"})
        with open(sidecar, "a", encoding="utf-8") as fh:
            fh.write('{"run_i')
        usage_cost.append_sidecar(sidecar, {"run_id": "c"})
        self.assertEqual([r["run_id"] for r in usage_cost.read_sidecar(sidecar)], ["a", "c"])

    def test_read_sidecar_uses_only_the_last_observation_per_run(self):
        path = self.write([{"run_id": "a", "status": "ok"}, {"run_id": "b"},
                           {"run_id": "a", "status": "unknown"}], name="observations.jsonl")
        self.assertEqual(usage_cost.read_sidecar(path), [{"run_id": "b"}, {"run_id": "a", "status": "unknown"}])

    def test_a_new_sidecar_is_private_to_its_owner(self):
        path = self.dir / "sub" / "usage.local.jsonl"
        usage_cost.append_sidecar(path, {"schema": usage_cost.SCHEMA, "run_id": "r"})
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_append_refuses_a_symlinked_sidecar(self):
        target = self.dir / "target.txt"
        target.write_text("keep\n", encoding="utf-8")
        link = self.dir / "usage.local.jsonl"
        os.symlink(target, link)
        with self.assertRaises(OSError):
            usage_cost.append_sidecar(link, {"schema": usage_cost.SCHEMA, "run_id": "r"})
        self.assertEqual(target.read_text(encoding="utf-8"), "keep\n")

    def test_read_missing_sidecar_is_empty(self):
        self.assertEqual(usage_cost.read_sidecar(self.dir / "none.jsonl"), [])

    def test_each_append_is_one_line(self):
        sidecar = self.dir / "o.jsonl"
        usage_cost.append_sidecar(sidecar, {"run_id": "a", "note": "line\nbreak"})
        usage_cost.append_sidecar(sidecar, {"run_id": "b"})
        self.assertEqual(len(sidecar.read_text(encoding="utf-8").splitlines()), 2)


PI_FIXTURE = ROOT / "tests/fixtures/receipt/pi/sessions/--fixture-cwd--"


def pi_session(turns, prompts=1, usage=None):
    records = [{"type": "session", "version": 3, "id": "pi-1", "timestamp": "2026-12-04T08:00:00.000Z"}]
    for n in range(prompts):
        records.append({"type": "message", "message": {"role": "user", "content": "go %d" % n}})
    for n in range(turns):
        records.append({"type": "message", "message": {
            "role": "assistant", "model": "claude/claude-opus-5-5", "provider": "omniroute",
            "usage": usage if usage is not None else {"input": 10, "output": 5, "cacheRead": 100,
                                                      "cacheWrite": 20},
            "stopReason": "stop" if n == turns - 1 else "toolUse"}})
    return records


class ObservationContextTest(FixtureCase):
    def test_observation_record_merges_context_and_reason(self):
        summary = usage_cost.summarize_claude_transcript(self.dir / "absent.jsonl")
        record = usage_cost.observation_record("run-3", summary, platform="claude", tier="high")
        self.assertEqual(record["platform"], "claude")
        self.assertEqual(record["tier"], "high")
        self.assertEqual(record["reason"], summary["reason"])
        self.assertEqual(record["schema"], "observation-1")

    def test_context_cannot_override_measured_fields(self):
        path = self.write([prompt(), assistant("a", inp=10, out=2)])
        summary = usage_cost.summarize_claude_transcript(path)
        with self.assertRaises(ValueError):
            usage_cost.observation_record("run-4", summary, cost_usd=0)


class PiAndCodexTest(FixtureCase):
    def test_pi_session_counts_per_turn_tokens_without_a_price(self):
        path = self.write(pi_session(3))
        summary = usage_cost.summarize_pi_session(path)
        self.assertEqual(summary["status"], "unknown")
        self.assertIsNone(summary["cost_usd"])
        self.assertEqual(summary["requests"], 3)
        self.assertEqual(summary["tokens"], {"input": 30, "cache_write_5m": 60, "cache_write_1h": 0,
                                             "cache_read": 300, "output": 15})
        self.assertIn("pi", summary["reason"])

    def test_pi_fixture_from_receipt_tests_carries_usage(self):
        path = sorted(PI_FIXTURE.glob("*_0b1c2d3e-0000-4000-8000-0000000000a2.jsonl"))[0]
        summary = usage_cost.summarize_pi_session(path)
        self.assertEqual(summary["requests"], 3)
        self.assertEqual(summary["tokens"]["input"], 30)
        self.assertEqual(summary["tokens"]["output"], 15)

    def test_resumed_pi_session_is_unknown_with_no_tokens(self):
        summary = usage_cost.summarize_pi_session(self.write(pi_session(2, prompts=2)))
        self.assertEqual(summary["status"], "unknown")
        self.assertEqual(summary["requests"], 0)
        self.assertIn("resumed", summary["reason"])

    def test_pi_session_without_usage_is_unknown(self):
        summary = usage_cost.summarize_pi_session(self.write(pi_session(2, usage={})))
        self.assertEqual(summary["requests"], 0)
        self.assertIn("no usage", summary["reason"])

    def test_usage_file_detects_a_pi_session(self):
        summary = usage_cost.summarize_usage_file(self.write(pi_session(1)), "claude")
        self.assertEqual(summary["source"], "pi")
        self.assertEqual(summary["requests"], 1)

    def test_usage_file_of_a_claude_transcript(self):
        path = self.write([prompt(), assistant("a", inp=10, out=2)])
        summary = usage_cost.summarize_usage_file(path, "claude")
        self.assertEqual((summary["source"], summary["status"]), ("claude", "ok"))

    def test_codex_usage_is_unknown_and_never_priced(self):
        path = self.write([{"type": "session_meta", "payload": {"id": "x"}}])
        summary = usage_cost.summarize_usage_file(path, "codex")
        self.assertEqual((summary["source"], summary["status"]), ("codex", "unknown"))
        self.assertIsNone(summary["cost_usd"])
        self.assertIn("codex", summary["reason"])

    def test_missing_usage_file_is_unknown(self):
        summary = usage_cost.summarize_usage_file(self.dir / "gone.jsonl", "claude")
        self.assertEqual(summary["status"], "unknown")
        self.assertIsNone(summary["cost_usd"])


class EstimateTest(unittest.TestCase):
    def test_estimate_prices_a_token_budget_with_the_documented_mix(self):
        mix = usage_cost.ESTIMATE_MIX
        self.assertAlmostEqual(sum(mix.values()), 1.0)
        rates = usage_cost.PRICES["claude-opus-5-5"][-1][1]
        expected = sum(M * share * rates[usage_cost._RATE_KEY[name]] for name, share in mix.items()) / M
        self.assertAlmostEqual(usage_cost.estimate_cost("claude-opus-5-5", M), expected)

    def test_estimate_uses_the_top_haiku_tier(self):
        top = usage_cost.estimate_cost("claude-haiku-5-5-20261201", M)
        rates = usage_cost.PRICES["claude-haiku-5-5"][-1][1]
        self.assertAlmostEqual(top, sum(M * s * rates[usage_cost._RATE_KEY[n]]
                                        for n, s in usage_cost.ESTIMATE_MIX.items()) / M)

    def test_estimate_of_an_unpriced_model_is_none(self):
        self.assertIsNone(usage_cost.estimate_cost("terra-v1", M))


if __name__ == "__main__":
    unittest.main()
