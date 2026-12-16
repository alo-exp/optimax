"""Tests for autoupgrade.py: daily OmniRoute + Pi + pi-freehand upgrades with backup, verify and rollback.

Run: python3 -m unittest -v test_autoupgrade   (from this folder)
Every external effect (npm, launchctl, sqlite3, cp, HTTP health, notifications) goes through a fake Env.
"""
import json
import os
import tempfile
import unittest

import autoupgrade as au


class FakeEnv:
    """Records every command. `rules` maps a command prefix (tuple) to a list of (rc, out) results, used in turn;
    the last result repeats. Unmatched commands succeed with empty output."""

    def __init__(self, rules=None, health=None, states=None):
        self.rules = {tuple(k): list(v) for k, v in (rules or {}).items()}
        self.cmds = []
        self.health_codes = list(health or [200])
        self.states = list(states or [])
        self.notes = []
        self.logs = []
        self.slept = 0

    def run(self, cmd, cwd=None, timeout=None):
        self.cmds.append((tuple(cmd), cwd))
        best = None
        for k in self.rules:
            if tuple(cmd[: len(k)]) == k and (best is None or len(k) > len(best)):
                best = k
        if best is None:
            return 0, ""
        seq = self.rules[best]
        return seq.pop(0) if len(seq) > 1 else seq[0]

    def health(self):
        return self.health_codes.pop(0) if len(self.health_codes) > 1 else self.health_codes[0]

    def sleep(self, s):
        self.slept += s

    def state(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def notify(self, msg):
        self.notes.append(msg)

    def log(self, msg):
        self.logs.append(msg)

    # helpers
    def ran(self, *prefix):
        return [c for c, _ in self.cmds if c[: len(prefix)] == prefix]

    def index(self, *prefix):
        for i, (c, _) in enumerate(self.cmds):
            if c[: len(prefix)] == prefix:
                return i
        return -1


def ls_json(pkg, ver):
    return json.dumps({"dependencies": {pkg: {"version": ver}}})


STATE = {
    "settings/_settingsRevision": "10",
    "settings/codex_catalog_revalidated_version": '"build:a"',
    "settings/comboStrategy": '"round-robin"',
    "combos": {"ember-1.1-free": "{}"},
    "migrations": ["001", "002"],
    "reasoning_rules": 3,
}


def with_(**kw):
    s = json.loads(json.dumps(STATE))
    s.update(kw)
    return s


def omni_rules(extra=None, installed="3.8.55", latest="3.8.56"):
    r = {
        ("npm", "view", "omniroute", "version"): [(0, latest + "\n")],
        ("npm", "ls", "-g", "omniroute"): [(0, ls_json("omniroute", installed))],
    }
    r.update(extra or {})
    return r


def cfg(tmp):
    return au.Config(home=tmp, backup_root=os.path.join(tmp, "backups"))


class StateDiffTests(unittest.TestCase):
    def test_identical_is_ok(self):
        self.assertEqual(au.state_diff(STATE, STATE), [])

    def test_revision_and_version_keys_may_change(self):
        after = with_(**{"settings/_settingsRevision": "11", "settings/codex_catalog_revalidated_version": '"build:b"'})
        self.assertEqual(au.state_diff(STATE, after), [])

    def test_new_migrations_and_new_keys_are_ok(self):
        after = with_(migrations=["001", "002", "003"], **{"settings/newDefault": "1"})
        self.assertEqual(au.state_diff(STATE, after), [])

    def test_changed_setting_value_is_reported(self):
        after = with_(**{"settings/comboStrategy": '"fill-first"'})
        self.assertEqual(len(au.state_diff(STATE, after)), 1)

    def test_removed_setting_is_reported(self):
        after = with_()
        del after["settings/comboStrategy"]
        self.assertEqual(len(au.state_diff(STATE, after)), 1)

    def test_changed_combos_are_reported(self):
        self.assertEqual(len(au.state_diff(STATE, with_(combos={}))), 1)

    def test_lost_migration_is_reported(self):
        self.assertEqual(len(au.state_diff(STATE, with_(migrations=["001"]))), 1)

    def test_lost_reasoning_rules_are_reported(self):
        self.assertEqual(len(au.state_diff(STATE, with_(reasoning_rules=0))), 1)


class OmniRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = cfg(self.tmp)

    def test_already_current_does_nothing(self):
        env = FakeEnv(omni_rules(installed="3.8.56", latest="3.8.56"), states=[STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "current")
        self.assertEqual(env.ran("npm", "i", "-g"), [])
        self.assertEqual(env.ran("launchctl"), [])

    def test_success_backs_up_before_install_then_restarts_and_verifies(self):
        env = FakeEnv(omni_rules(), states=[STATE, with_(migrations=["001", "002", "003"])])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "upgraded", res)
        self.assertEqual((res["from"], res["to"]), ("3.8.55", "3.8.56"))
        vac = env.index("sqlite3")
        inst = env.index("npm", "i", "-g", "omniroute@3.8.56")
        kick = env.index("launchctl", "kickstart", "-k")
        self.assertTrue(0 <= vac < inst < kick, env.cmds)
        self.assertIn("VACUUM INTO", env.cmds[vac][0][-1])
        self.assertEqual(env.ran("npm", "i", "-g", "omniroute@3.8.55"), [])  # no rollback
        self.assertEqual(env.ran("launchctl", "bootout"), [])

    def test_backup_failure_stops_before_install(self):
        env = FakeEnv(omni_rules({("sqlite3",): [(1, "disk I/O error")]}), states=[STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertFalse(res["rolled_back"])
        self.assertEqual(env.ran("npm", "i", "-g"), [])
        self.assertEqual(env.ran("launchctl"), [])

    def test_health_never_ok_rolls_back_db_and_version(self):
        env = FakeEnv(omni_rules(), health=[0, 0, 0, 0, 0, 0, 200],
                      states=[STATE, STATE])
        cfg_ = au.Config(home=self.tmp, backup_root=os.path.join(self.tmp, "backups"), health_timeout=30, health_poll=5)
        res = au.upgrade_omniroute(env, cfg_)
        self.assertEqual(res["result"], "failed", res)
        self.assertTrue(res["rolled_back"])
        boot = env.index("launchctl", "bootout")
        restore = next(i for i, (c, _) in enumerate(env.cmds) if c[0] == "cp" and c[-1] == cfg_.db)
        reinst = env.index("npm", "i", "-g", "omniroute@3.8.55")
        start = env.index("launchctl", "bootstrap")
        self.assertTrue(0 <= boot < restore < start, env.cmds)
        self.assertTrue(boot < reinst < start, env.cmds)
        self.assertTrue(env.cmds[restore][0][-2].startswith(cfg_.backup_root))
        self.assertTrue(any("-wal" in " ".join(c) for c, _ in env.cmds if c[0] == "rm"))

    def test_npm_install_failure_rolls_back(self):
        env = FakeEnv(omni_rules({("npm", "i", "-g", "omniroute@3.8.56"): [(1, "ERR")]}), states=[STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertTrue(res["rolled_back"])
        self.assertTrue(env.ran("npm", "i", "-g", "omniroute@3.8.55"))

    def test_changed_settings_after_upgrade_roll_back(self):
        env = FakeEnv(omni_rules(), states=[STATE, with_(combos={}), STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertTrue(res["rolled_back"])
        self.assertIn("combos", " ".join(res["problems"]))

    def test_dropped_concurrency_env_name_rolls_back(self):
        env = FakeEnv(omni_rules({("grep", "-rlq", "--exclude-dir=node_modules", "--exclude=.env*",
                                     "--exclude=*.md", "COMBO_CONCURRENCY_PER_MODEL"): [(1, "")]}),
                      states=[STATE, STATE, STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertTrue(res["rolled_back"])
        self.assertIn("COMBO_CONCURRENCY_PER_MODEL", " ".join(res["problems"]))

    def test_failed_rollback_is_reported(self):
        env = FakeEnv(omni_rules({("npm", "i", "-g", "omniroute@3.8.56"): [(1, "ERR")],
                                    ("npm", "i", "-g", "omniroute@3.8.55"): [(1, "ERR")]}),
                      health=[0], states=[STATE])
        cfg_ = au.Config(home=self.tmp, backup_root=os.path.join(self.tmp, "backups"), health_timeout=10, health_poll=5)
        res = au.upgrade_omniroute(env, cfg_)
        self.assertEqual(res["result"], "failed")
        self.assertFalse(res["rolled_back"])
        self.assertIn("rollback", " ".join(res["problems"]))

    def test_check_only_reports_available_and_changes_nothing(self):
        env = FakeEnv(omni_rules(), states=[STATE])
        c = au.Config(home=self.tmp, backup_root=os.path.join(self.tmp, "backups"), check_only=True)
        res = au.upgrade_omniroute(env, c)
        self.assertEqual(res["result"], "available")
        self.assertEqual([c for c, _ in env.cmds if c[0] in ("sqlite3", "launchctl", "cp")], [])
        self.assertEqual(env.ran("npm", "i"), [])

    def test_prerelease_latest_is_not_an_upgrade(self):
        env = FakeEnv(omni_rules(latest="3.9.0-beta.1"), states=[STATE])
        self.assertEqual(au.upgrade_omniroute(env, self.cfg)["result"], "current")

    def test_version_check_failure_is_check_failed_not_upgrade(self):
        env = FakeEnv({("npm", "view", "omniroute", "version"): [(1, "ETIMEDOUT")]}, states=[STATE])
        res = au.upgrade_omniroute(env, self.cfg)
        self.assertEqual(res["result"], "check-failed")
        self.assertEqual(env.ran("npm", "i"), [])


PI = "@earendil-works/pi-coding-agent"
FH = "@seandavi/pi-freehand"


class PiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = cfg(self.tmp)

    def pi_rules(self, versions):
        return {
            ("npm", "view", PI, "version"): [(0, "1.10.0\n")],
            ("npm", "ls", "-g", PI): [(0, ls_json(PI, "1.9.0"))],
            ("pi", "--version"): [(0, v + "\n") for v in versions],
        }

    def test_pi_success(self):
        env = FakeEnv(self.pi_rules(["1.10.0"]))
        res = au.upgrade_pi(env, self.cfg)
        self.assertEqual(res["result"], "upgraded", res)
        self.assertTrue(env.ran("npm", "i", "-g", PI + "@1.10.0"))
        self.assertEqual(env.ran("npm", "i", "-g", PI + "@1.9.0"), [])

    def test_pi_wrong_version_after_install_rolls_back(self):
        env = FakeEnv(self.pi_rules(["1.9.0", "1.9.0"]))
        res = au.upgrade_pi(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertTrue(res["rolled_back"])
        self.assertTrue(env.ran("npm", "i", "-g", PI + "@1.9.0"))

    def test_freehand_success_installs_in_pi_npm_dir(self):
        env = FakeEnv({
            ("npm", "view", FH, "version"): [(0, "0.3.0\n")],
            ("npm", "ls", FH): [(0, ls_json(FH, "0.2.0")), (0, ls_json(FH, "0.3.0"))],
        })
        res = au.upgrade_freehand(env, self.cfg)
        self.assertEqual(res["result"], "upgraded", res)
        inst = [(c, cwd) for c, cwd in env.cmds if c[:3] == ("npm", "i", FH + "@0.3.0")]
        self.assertEqual(len(inst), 1)
        self.assertEqual(inst[0][1], self.cfg.freehand_dir)

    def test_freehand_pi_list_failure_rolls_back(self):
        env = FakeEnv({
            ("npm", "view", FH, "version"): [(0, "0.3.0\n")],
            ("npm", "ls", FH): [(0, ls_json(FH, "0.2.0")), (0, ls_json(FH, "0.3.0")), (0, ls_json(FH, "0.2.0"))],
            ("pi", "list"): [(1, "Error loading extension"), (0, "")],
        })
        res = au.upgrade_freehand(env, self.cfg)
        self.assertEqual(res["result"], "failed")
        self.assertTrue(res["rolled_back"])
        self.assertTrue([c for c, _ in env.cmds if c[:3] == ("npm", "i", FH + "@0.2.0")])


class RunAllTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = cfg(self.tmp)

    def fake_steps(self, results):
        return [(name, (lambda r: (lambda env, cfg: dict(r)))(r)) for name, r in results]

    def test_all_good_writes_status_and_does_not_notify(self):
        env = FakeEnv()
        st = au.run_all(env, self.cfg, steps=self.fake_steps([("omniroute", {"result": "current"}),
                                                              ("pi", {"result": "upgraded"})]))
        self.assertTrue(st["ok"])
        self.assertEqual(env.notes, [])
        with open(self.cfg.status_file) as f:
            self.assertTrue(json.load(f)["ok"])
        self.assertFalse(os.path.exists(self.cfg.failed_marker))

    def test_failure_notifies_once_and_writes_marker(self):
        env = FakeEnv()
        st = au.run_all(env, self.cfg, steps=self.fake_steps([("omniroute", {"result": "failed", "problems": ["x"]}),
                                                              ("pi", {"result": "failed", "problems": ["y"]})]))
        self.assertFalse(st["ok"])
        self.assertEqual(len(env.notes), 1)
        self.assertIn("omniroute", env.notes[0])
        self.assertTrue(os.path.exists(self.cfg.failed_marker))

    def test_later_success_clears_failed_marker(self):
        env = FakeEnv()
        au.run_all(env, self.cfg, steps=self.fake_steps([("pi", {"result": "failed"})]))
        self.assertTrue(os.path.exists(self.cfg.failed_marker))
        au.run_all(env, self.cfg, steps=self.fake_steps([("pi", {"result": "current"})]))
        self.assertFalse(os.path.exists(self.cfg.failed_marker))

    def test_single_check_failure_is_quiet_third_in_a_row_alerts(self):
        env = FakeEnv()
        steps = self.fake_steps([("omniroute", {"result": "check-failed"})])
        au.run_all(env, self.cfg, steps=steps)
        au.run_all(env, self.cfg, steps=steps)
        self.assertEqual(env.notes, [])
        st = au.run_all(env, self.cfg, steps=steps)
        self.assertFalse(st["ok"])
        self.assertEqual(len(env.notes), 1)

    def test_crashing_step_counts_as_failure_and_others_still_run(self):
        def boom(env, cfg):
            raise RuntimeError("bad")
        ran = []
        env = FakeEnv()
        st = au.run_all(env, self.cfg, steps=[("omniroute", boom), ("pi", lambda e, c: ran.append(1) or {"result": "current"})])
        self.assertFalse(st["ok"])
        self.assertEqual(ran, [1])
        self.assertEqual(len(env.notes), 1)


class PruneTests(unittest.TestCase):
    def test_keeps_newest_autoupgrade_backups_and_ignores_others(self):
        root = tempfile.mkdtemp()
        names = ["autoupgrade-3.8.5%d-to-3.8.5%d-2026121%dT000000Z" % (i, i + 1, i) for i in range(5)]
        for i, n in enumerate(names + ["upgrade-3855-manual"]):
            os.makedirs(os.path.join(root, n))
            os.utime(os.path.join(root, n), (1000 + i, 1000 + i))
        au.prune_backups(root, keep=3)
        self.assertEqual(sorted(os.listdir(root)), sorted(names[2:] + ["upgrade-3855-manual"]))


class LockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lock = os.path.join(self.tmp, "lock")

    def test_second_holder_is_refused_while_first_lives(self):
        self.assertTrue(au.acquire_lock(self.lock, pid=os.getpid()))
        self.assertFalse(au.acquire_lock(self.lock, pid=os.getpid() + 1))

    def test_stale_lock_from_dead_pid_is_taken(self):
        os.makedirs(self.lock)
        with open(os.path.join(self.lock, "pid"), "w") as f:
            f.write("999999")
        self.assertTrue(au.acquire_lock(self.lock, pid=os.getpid()))



class LaneDeferralTests(unittest.TestCase):
    """Pi lanes must never have Pi, pi-freehand or OmniRoute swapped under them (16 Dec: Pi upgraded mid-lanes)."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = cfg(self.tmp)
        self.cfg.defer_poll = 600
        self.cfg.defer_max = 4 * 3600

    def steps(self, ran):
        return [(n, (lambda n: (lambda env, cfg: ran.append(n) or {"result": "current"}))(n)) for n in ("omniroute", "pi", "pi-freehand")]

    def test_lanes_busy_reads_pgrep_for_pi_and_pirun(self):
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(1, "")], ("pgrep", "-f"): [(0, "4242\n")]})
        self.assertTrue(au.lanes_busy(env))
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(1, "")], ("pgrep", "-f"): [(1, "")]})
        self.assertFalse(au.lanes_busy(env))
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(0, "17\n")], ("pgrep", "-f"): [(1, "")]})
        self.assertTrue(au.lanes_busy(env))

    def test_waits_while_lanes_run_then_upgrades(self):
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(0, "1\n"), (0, "1\n"), (1, "")], ("pgrep", "-f"): [(1, "")]})
        ran = []
        st = au.run_all(env, self.cfg, steps=self.steps(ran))
        self.assertEqual(ran, ["omniroute", "pi", "pi-freehand"])
        self.assertEqual(env.slept, 2 * 600)
        self.assertTrue(st["ok"])

    def test_still_busy_after_defer_max_skips_every_step_without_alert(self):
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(0, "1\n")], ("pgrep", "-f"): [(1, "")]})
        ran = []
        st = au.run_all(env, self.cfg, steps=self.steps(ran))
        self.assertEqual(ran, [])
        self.assertTrue(st["ok"])
        self.assertEqual({r["result"] for r in st["results"].values()}, {"deferred"})
        self.assertEqual(env.notes, [])
        self.assertFalse(os.path.exists(self.cfg.failed_marker))
        self.assertGreaterEqual(env.slept, self.cfg.defer_max)
        self.assertTrue(any("deferred" in m for m in env.logs))

    def test_check_only_does_not_wait_for_lanes(self):
        self.cfg.check_only = True
        env = FakeEnv(rules={("pgrep", "-x", "pi"): [(0, "1\n")], ("pgrep", "-f"): [(1, "")]})
        ran = []
        au.run_all(env, self.cfg, steps=self.steps(ran))
        self.assertEqual(ran, ["omniroute", "pi", "pi-freehand"])
        self.assertEqual(env.slept, 0)

    def test_deferral_defaults(self):
        c = au.Config(home=self.tmp)
        self.assertEqual((c.defer_poll, c.defer_max), (600, 4 * 3600))

if __name__ == "__main__":
    unittest.main()
