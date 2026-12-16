"""Tests for fix_compaction.py: give every model in a Pi agent dir a compaction override (Ember had none).
Run: python3 -m unittest -v test_fix_compaction   (from this folder)"""
import json, os, stat, tempfile, unittest
import fix_compaction as fc


def agent_dir(settings, models):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "settings.json"), "w") as f: json.dump(settings, f)
    with open(os.path.join(d, "models.json"), "w") as f: json.dump(models, f)
    os.chmod(os.path.join(d, "models.json"), 0o600)
    return d


MODELS = {"providers": {"omniroute": {"apiKey": "sk-secret", "baseUrl": "http://x", "models": [
    {"id": "ember-1.1-free", "contextWindow": 872000, "maxTokens": 128000},
    {"id": "muse-code/muse-ember-1.1", "contextWindow": 872000, "maxTokens": 128000},
    {"id": "codex/gpt-6.2-sol", "contextWindow": 272000, "maxTokens": 128000},
    {"id": "claude/claude-opus-5-5", "contextWindow": 1000000, "maxTokens": 128000}]}}}


class FixCompaction(unittest.TestCase):
    def test_adds_missing_overrides_sized_by_window_and_keeps_existing(self):
        d = agent_dir({"compaction": {"modelOverrides": {"omniroute/claude/claude-opus-5-5": {"reserveTokens": 99}}},
                       "quietStartup": True}, MODELS)
        added = fc.fix(d)
        s = json.load(open(os.path.join(d, "settings.json")))
        o = s["compaction"]["modelOverrides"]
        self.assertEqual(o["omniroute/ember-1.1-free"], {"reserveTokens": 131072, "keepRecentTokens": 20000})
        self.assertEqual(o["omniroute/muse-code/muse-ember-1.1"]["reserveTokens"], 131072)
        self.assertEqual(o["omniroute/codex/gpt-6.2-sol"]["reserveTokens"], 32768)
        self.assertEqual(o["omniroute/claude/claude-opus-5-5"], {"reserveTokens": 99})
        self.assertTrue(s["quietStartup"])
        self.assertEqual(sorted(added), ["omniroute/codex/gpt-6.2-sol", "omniroute/ember-1.1-free", "omniroute/muse-code/muse-ember-1.1"])

    def test_idempotent_and_backs_up_once(self):
        d = agent_dir({}, MODELS)
        fc.fix(d)
        before = open(os.path.join(d, "settings.json")).read()
        self.assertEqual(fc.fix(d), [])
        self.assertEqual(open(os.path.join(d, "settings.json")).read(), before)
        self.assertEqual(len([n for n in os.listdir(d) if n.startswith("settings.json.bak-")]), 1)

    def test_never_writes_models_json_or_prints_secrets(self):
        d = agent_dir({}, MODELS)
        mj = os.path.join(d, "models.json"); m0 = open(mj).read()
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): fc.main([d])
        self.assertEqual(open(mj).read(), m0)
        self.assertNotIn("sk-secret", buf.getvalue())
        self.assertNotIn("sk-secret", open(os.path.join(d, "settings.json")).read())

    def test_dry_run_changes_nothing(self):
        d = agent_dir({}, MODELS)
        before = open(os.path.join(d, "settings.json")).read()
        fc.main(["--dry-run", d])
        self.assertEqual(open(os.path.join(d, "settings.json")).read(), before)

    def test_dir_without_models_json_is_skipped(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "settings.json"), "w") as f: json.dump({}, f)
        self.assertEqual(fc.fix(d), [])

    def test_extra_model_key_gets_an_override_even_without_a_models_entry(self):
        d = agent_dir({}, {"providers": {}})
        added = fc.fix(d, extra={"omniroute/ember-1.1-free": 872000})
        o = json.load(open(os.path.join(d, "settings.json")))["compaction"]["modelOverrides"]
        self.assertEqual(o["omniroute/ember-1.1-free"]["reserveTokens"], 131072)
        self.assertEqual(added, ["omniroute/ember-1.1-free"])

    def test_ensure_freehand_adds_the_package_once_and_keeps_others(self):
        d = agent_dir({"packages": ["npm:pi-lean-ctx@3.12.12"]}, MODELS)
        fh = "/x/npm/node_modules/@seandavi/pi-freehand"
        self.assertTrue(fc.ensure_freehand(d, fh))
        self.assertFalse(fc.ensure_freehand(d, fh))
        self.assertEqual(json.load(open(os.path.join(d, "settings.json")))["packages"], ["npm:pi-lean-ctx@3.12.12", fh])

    def test_ensure_freehand_leaves_a_dir_that_already_loads_it(self):
        d = agent_dir({"packages": ["npm:@seandavi/pi-freehand"]}, MODELS)
        self.assertFalse(fc.ensure_freehand(d, "/x/pi-freehand"))

    def test_main_options(self):
        d = agent_dir({}, {"providers": {}})
        fc.main(["--model", "omniroute/ember-1.1-free=872000", "--ensure-freehand", "/x/pi-freehand", d])
        s = json.load(open(os.path.join(d, "settings.json")))
        self.assertIn("omniroute/ember-1.1-free", s["compaction"]["modelOverrides"])
        self.assertEqual(s["packages"], ["/x/pi-freehand"])


if __name__ == "__main__":
    unittest.main()
