"""Qualification for the idempotent, consent-gated context-stack auto-installer."""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import sys
import tempfile
import unittest
import warnings
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_ensure as se
import stack_pins as sp

DENIED_PROGRAMS = {"sh", "bash", "zsh", "dash", "fish", "curl", "wget"}
UTC = datetime.timezone.utc
NOW = datetime.datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
SECRET_PROXY = "http://user:s3cretpw@proxy.internal:3128"
BIN_FOR_PACKAGE = {"@agentmemory/agentmemory": "agentmemory", "lean-ctx-bin": "lean-ctx"}


# A tool installed through the venv channels (uv, pipx). Graphify was the only shipped one until 0.7.7, when it left
# the agent stack; the installer still supports venv channels, so these tests keep its last pin as a fixture.
VENV_PIN = {
    "version": "0.9.126",
    "binaries": ("graphify", "graphify-mcp"),
    "verify": ["graphify", "--help"],
    "channels": [
        {"channel": "uv", "program": "uv", "argv": ["uv", "tool", "install", "graphifyy==0.9.126"]},
        {"channel": "pipx", "program": "pipx", "argv": ["pipx", "install", "graphifyy==0.9.126"]},
    ],
}


class Base(unittest.TestCase):
    def setUp(self):
        pins = {"graphify": VENV_PIN}
        pins.update(sp.PINS)
        for name, value in (("PINS", pins), ("ALLOWED_TOOLS", ("graphify",) + tuple(sp.ALLOWED_TOOLS))):
            patcher = mock.patch.object(sp, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.sh = self.home / ".optimax" / "stack"
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "OPTIMAX_STACK_AUTO_INSTALL": "1"}

    def read_log(self):
        path = self.sh / "install-log.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class FakeRunner:
    """Pretends to be uv/pipx/npm/cargo: creates the staged files a real install would."""

    def __init__(self, overrides=None, verify_rc=0):
        self.calls = []
        self.overrides = overrides or {}      # program basename -> (rc, out, err); creates no files
        self.verify_rc = verify_rc
        self.lock_seen = None

    def __call__(self, argv, env=None, timeout=None, cwd=None):
        self.calls.append({"argv": list(argv), "env": dict(env or {}), "timeout": timeout, "cwd": cwd})
        program = os.path.basename(argv[0])
        if program in ("uv", "pipx", "npm", "cargo"):
            if program in self.overrides:
                return self.overrides[program]
            self._install(program, argv, env or {})
            return 0, "ok", ""
        return self.verify_rc, "ver 1.0", ""

    def _install(self, program, argv, env):
        if program == "npm":
            prefix = Path(argv[argv.index("--prefix") + 1])
            package = argv[-1].rsplit("@", 1)[0]
            self._exe(prefix / "node_modules" / ".bin" / BIN_FOR_PACKAGE[package])
        elif program == "cargo":
            self._exe(Path(argv[argv.index("--root") + 1]) / "bin" / "lean-ctx")
        elif program in ("uv", "pipx"):  # the graphifyy package installs both entry points
            for name in ("graphify", "graphify-mcp"):
                self._exe(Path(env["UV_TOOL_BIN_DIR" if program == "uv" else "PIPX_BIN_DIR"]) / name)

    @staticmethod
    def _exe(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)

    def installs(self):
        return [c for c in self.calls if os.path.basename(c["argv"][0]) in ("uv", "pipx", "npm", "cargo")]

    def verifies(self):
        return [c for c in self.calls if c not in self.installs()]


INSTALLERS = ("uv", "pipx", "npm", "cargo")


def all_programs(name):
    """Installer programs exist; none of the three tools is on PATH."""
    return "/fake/bin/" + name if name in INSTALLERS else None


def programs_except(*missing):
    return lambda name: "/fake/bin/" + name if name in INSTALLERS and name not in missing else None


def everything_on_path(name):
    return "/fake/bin/" + name


def nothing_on_path(name):
    return None


class ConsentTests(Base):
    def test_env_on_values_grant_source_env(self):
        for value in ("1", "true", "yes", "on", "TRUE"):
            env = {"OPTIMAX_STACK_AUTO_INSTALL": value}
            result = se.consent(env, home=self.home)
            self.assertTrue(result["ok"], value)
            self.assertEqual(result["source"], "env")

    def test_no_env_no_record_is_not_consent(self):
        result = se.consent({}, home=self.home)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["source"])

    def test_env_off_overrides_a_valid_record(self):
        se.record_consent("cli", home=self.home, env={})
        self.assertTrue(se.consent({}, home=self.home)["ok"])
        for value in ("0", "false", "no", "off"):
            result = se.consent({"OPTIMAX_STACK_AUTO_INSTALL": value}, home=self.home)
            self.assertFalse(result["ok"], value)

    def test_kill_switch_beats_env_on_and_record(self):
        se.record_consent("cli", home=self.home, env={})
        env = {"OPTIMAX_STACK_AUTO_INSTALL": "1", "OPTIMAX_AUTOACTIVATE": "0"}
        self.assertFalse(se.consent(env, home=self.home)["ok"])

    def test_record_grants_with_its_source(self):
        se.record_consent("setup_script", home=self.home, env={})
        result = se.consent({}, home=self.home)
        self.assertTrue(result["ok"])
        self.assertEqual(result["source"], "setup_script")

    def test_pins_hash_mismatch_is_not_consent(self):
        se.record_consent("cli", home=self.home, env={})
        path = self.sh / "auto_install.json"
        data = json.loads(path.read_text())
        data["pins_hash"] = "0" * 64
        path.write_text(json.dumps(data))
        result = se.consent({}, home=self.home)
        self.assertFalse(result["ok"])
        self.assertEqual(result["notice"], "pins_changed")

    def test_pins_change_in_code_invalidates_record(self):
        se.record_consent("cli", home=self.home, env={})
        with mock.patch.object(sp, "pins_hash", return_value="f" * 64):
            result = se.consent({}, home=self.home)
        self.assertEqual((result["ok"], result["notice"]), (False, "pins_changed"))

    def test_corrupt_record_is_not_consent(self):
        self.sh.mkdir(parents=True)
        (self.sh / "auto_install.json").write_text("{not json")
        self.assertFalse(se.consent({}, home=self.home)["ok"])

    def test_mistyped_tools_in_record_is_not_consent(self):
        self.sh.mkdir(parents=True)
        for tools in ([["x"]], [{"a": 1}], [1], "graphify"):
            with self.subTest(tools=tools):
                (self.sh / "auto_install.json").write_text(json.dumps(
                    {"schema": 1, "tools": tools, "pins_hash": sp.pins_hash(), "source": "cli"}))
                self.assertFalse(se.consent({}, home=self.home)["ok"])

    def test_record_file_shape_and_mode(self):
        se.record_consent("cli", tools=["graphify"], home=self.home, env={}, now=NOW)
        path = self.sh / "auto_install.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(json.loads(path.read_text()), {
            "schema": 1, "tools": ["graphify"], "pins_hash": sp.pins_hash(),
            "source": "cli", "ts": "2030-01-01T12:00:00Z"})

    def test_record_rejects_tools_outside_allowlist(self):
        with self.assertRaises(ValueError):
            se.record_consent("cli", tools=["graphify", "rtk"], home=self.home, env={})
        self.assertFalse((self.sh / "auto_install.json").exists())

    def test_revoke_deletes_record(self):
        se.record_consent("cli", home=self.home, env={})
        self.assertTrue(se.revoke_consent(home=self.home, env={}))
        self.assertFalse((self.sh / "auto_install.json").exists())
        self.assertFalse(se.revoke_consent(home=self.home, env={}))
        self.assertFalse(se.consent({}, home=self.home)["ok"])

    def test_project_files_never_grant_consent(self):
        project = Path(self.tmp.name) / "project"
        (project / ".optimax").mkdir(parents=True)
        (project / ".optimax" / "team.json").write_text(json.dumps({"auto_install": True}))
        (project / "auto_install.json").write_text(json.dumps({"schema": 1}))
        old = os.getcwd()
        os.chdir(str(project))
        self.addCleanup(os.chdir, old)
        self.assertFalse(se.consent({}, home=self.home)["ok"])

    def test_stack_home_env_override_used(self):
        override = Path(self.tmp.name) / "elsewhere"
        env = {"OPTIMAX_STACK_HOME": str(override)}
        se.record_consent("cli", home=self.home, env=env)
        self.assertTrue((override / "auto_install.json").is_file())
        self.assertTrue(se.consent(env, home=self.home)["ok"])


class MissingToolsTests(Base):
    def test_everything_missing_on_empty_system(self):
        self.assertEqual(se.missing_tools(self.env, home=self.home, which=nothing_on_path),
                         ["graphify", "agentmemory", "leanctx"])

    def test_path_hit_counts_as_present(self):
        which = lambda name: "/usr/bin/graphify" if name == "graphify" else None
        self.assertEqual(se.missing_tools(self.env, home=self.home, which=which), ["agentmemory", "leanctx"])

    def test_prefix_bin_and_node_modules_bin_count(self):
        FakeRunner._exe(self.sh / "bin" / "graphify")
        FakeRunner._exe(self.sh / "node_modules" / ".bin" / "agentmemory")
        self.assertEqual(se.missing_tools(self.env, home=self.home, which=nothing_on_path), ["leanctx"])

    def test_leanctx_binary_is_lean_ctx(self):
        FakeRunner._exe(self.sh / "bin" / "leanctx")
        self.assertIn("leanctx", se.missing_tools(self.env, home=self.home, which=nothing_on_path))
        FakeRunner._exe(self.sh / "bin" / "lean-ctx")
        self.assertNotIn("leanctx", se.missing_tools(self.env, home=self.home, which=nothing_on_path))

    def test_default_which_ignores_relative_path_entries(self):
        work = Path(self.tmp.name) / "work"
        FakeRunner._exe(work / "graphify")
        old = os.getcwd()
        os.chdir(str(work))
        self.addCleanup(os.chdir, old)
        env = {"PATH": ".:bin"}
        self.assertIn("graphify", se.missing_tools(env, home=self.home))
        env = {"PATH": str(work)}
        self.assertNotIn("graphify", se.missing_tools(env, home=self.home))


class EnsureGateTests(Base):
    def test_no_consent_does_nothing(self):
        runner = FakeRunner()
        result = se.ensure("all", env={"PATH": "/usr/bin"}, home=self.home, runner=runner,
                           which=nothing_on_path, now=NOW)
        self.assertEqual((result["ok"], result["reason"]), (False, "no_consent"))
        self.assertEqual(runner.calls, [])
        self.assertFalse((self.sh / "ensure.lock").exists())
        self.assertFalse((self.sh / "install-log.jsonl").exists())
        self.assertFalse((self.sh / "staging").exists())

    def test_kill_switch_does_nothing(self):
        runner = FakeRunner()
        env = dict(self.env, OPTIMAX_AUTOACTIVATE="0")
        result = se.ensure("all", env=env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertEqual((result["ok"], result["reason"]), (False, "no_consent"))
        self.assertEqual(runner.calls, [])

    def test_windows_unsupported(self):
        runner = FakeRunner()
        with mock.patch.object(se, "_is_windows", return_value=True):
            result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertEqual(result, {"ok": False, "reason": "windows_unsupported"})
        self.assertEqual(runner.calls, [])

    def test_invalid_pin_table_stops_everything(self):
        runner = FakeRunner()
        with mock.patch.object(sp, "validate", side_effect=ValueError("bad pins")):
            result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "invalid_pins")
        self.assertEqual(runner.calls, [])

    def test_unknown_tool_refused(self):
        runner = FakeRunner()
        result = se.ensure("graphify,rtk", env=self.env, home=self.home, runner=runner,
                           which=all_programs, now=NOW)
        self.assertEqual((result["ok"], result["reason"]), (False, "unknown_tool"))
        self.assertEqual(runner.calls, [])

    def test_record_consent_limits_tools(self):
        se.record_consent("cli", tools=["graphify"], home=self.home, env={})
        env = {"PATH": "/usr/bin", "HOME": str(self.home)}
        runner = FakeRunner()
        result = se.ensure("all", env=env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertEqual(result["installed"], ["graphify"])
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv"])


class LockTests(Base):
    def write_lock(self, pid, start):
        self.sh.mkdir(parents=True, exist_ok=True)
        (self.sh / "ensure.lock").write_text(json.dumps({"pid": pid, "start": start}))

    def test_live_lock_means_busy_and_silent(self):
        self.write_lock(4242, NOW.timestamp() - 60)
        runner = FakeRunner()
        result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=nothing_on_path,
                           now=NOW, pid_alive=lambda pid: True)
        self.assertEqual((result["ok"], result["reason"]), (True, "busy"))
        self.assertEqual(runner.calls, [])
        self.assertEqual(json.loads((self.sh / "ensure.lock").read_text())["pid"], 4242)
        self.assertEqual(self.read_log(), [])

    def test_dead_pid_lock_is_taken_over(self):
        self.write_lock(4242, NOW.timestamp() - 60)
        runner = FakeRunner()
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner,
                           which=all_programs, now=NOW, pid_alive=lambda pid: False)
        self.assertEqual(result["installed"], ["agentmemory"])
        self.assertFalse((self.sh / "ensure.lock").exists())

    def test_live_pid_lock_within_worst_case_install_time_stays_busy(self):
        # all channels of all tools time out: 9000 s; a live 2h05 install must not be judged stale
        self.write_lock(4242, NOW.timestamp() - 2 * 3600 - 5)
        runner = FakeRunner()
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner,
                           which=all_programs, now=NOW, pid_alive=lambda pid: True)
        self.assertEqual((result["ok"], result["reason"]), (True, "busy"))
        self.assertEqual(runner.calls, [])

    def test_lock_max_age_exceeds_worst_case_total_timeout(self):
        worst = 0
        for tool in sp.ALLOWED_TOOLS:
            for entry in sp.PINS[tool]["channels"]:
                install = se.CARGO_TIMEOUT if entry["program"] == "cargo" else se.INSTALL_TIMEOUT
                worst += install + 2 * se.VERIFY_TIMEOUT + se.VERIFY_TIMEOUT  # + recovery verify
        self.assertGreater(se.LOCK_MAX_AGE, worst)

    def test_lock_older_than_max_age_is_taken_over_even_if_pid_alive(self):
        # covers pid reuse: the recorded owner died and its pid now names an unrelated live process
        self.write_lock(4242, NOW.timestamp() - se.LOCK_MAX_AGE - 5)
        runner = FakeRunner()
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner,
                           which=all_programs, now=NOW, pid_alive=lambda pid: True)
        self.assertEqual(result["installed"], ["agentmemory"])

    def tombstones(self):
        return [p.name for p in self.sh.iterdir() if p.name != "ensure.lock" and "lock" in p.name]

    def test_stale_takeover_race_loser_does_not_steal_the_winners_fresh_lock(self):
        # We judge 4242's lock stale; before we act, another process takes it over and writes its own lock.
        self.write_lock(4242, NOW.timestamp() - 60)
        lock = self.sh / "ensure.lock"

        def pid_alive(pid):
            if pid == 4242 and json.loads(lock.read_text())["pid"] == 4242:
                os.unlink(str(lock))  # the other process wins the takeover ...
                lock.write_text(json.dumps({"pid": 5151, "start": NOW.timestamp()}))  # ... and holds it
                return False
            return pid == 5151
        runner = FakeRunner()
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner,
                           which=all_programs, now=NOW, pid_alive=pid_alive)
        self.assertEqual((result["ok"], result["reason"]), (True, "busy"))
        self.assertEqual(runner.calls, [])
        self.assertEqual(json.loads(lock.read_text())["pid"], 5151)
        self.assertEqual(self.tombstones(), [])

    def test_failed_put_back_never_deletes_the_live_lock(self):
        # Same race, but os.link fails while putting the winner's lock back: the tombstone is all that is
        # left of a live lock, so it must survive and we must report busy.
        self.write_lock(4242, NOW.timestamp() - 60)
        lock = self.sh / "ensure.lock"

        def pid_alive(pid):
            if pid == 4242 and lock.exists() and json.loads(lock.read_text())["pid"] == 4242:
                os.unlink(str(lock))
                lock.write_text(json.dumps({"pid": 5151, "start": NOW.timestamp()}))
                return False
            return pid == 5151
        runner = FakeRunner()
        with mock.patch.object(se.os, "link", side_effect=OSError("EPERM")):
            result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner,
                               which=all_programs, now=NOW, pid_alive=pid_alive)
        self.assertEqual((result["ok"], result["reason"]), (True, "busy"))
        self.assertEqual(runner.calls, [])
        owners = [json.loads(p.read_text())["pid"] for p in self.sh.iterdir() if "lock" in p.name]
        self.assertIn(5151, owners)

    def garbage_lock(self, age):
        self.sh.mkdir(parents=True, exist_ok=True)
        lock = self.sh / "ensure.lock"
        lock.write_text("")
        os.utime(str(lock), (NOW.timestamp() - age, NOW.timestamp() - age))
        return lock

    def test_unparseable_lock_older_than_a_minute_is_stale(self):
        self.garbage_lock(120)
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(),
                           which=all_programs, now=NOW, pid_alive=lambda pid: True)
        self.assertEqual(result["installed"], ["agentmemory"])

    def test_fresh_unparseable_lock_is_busy(self):
        self.garbage_lock(5)  # another process may be between O_EXCL create and its JSON write
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(),
                           which=all_programs, now=NOW, pid_alive=lambda pid: True)
        self.assertEqual((result["ok"], result["reason"]), (True, "busy"))

    def test_old_tombstones_are_swept_and_young_ones_kept(self):
        self.sh.mkdir(parents=True, exist_ok=True)
        old = self.sh / ".ensure.lock.stale-aaaaaaaaaaaa"
        young = self.sh / ".ensure.lock.stale-bbbbbbbbbbbb"
        for path, age in ((old, se.LOCK_MAX_AGE + 60), (young, 60)):
            path.write_text(json.dumps({"pid": 4242, "start": NOW.timestamp() - age}))
            os.utime(str(path), (NOW.timestamp() - age, NOW.timestamp() - age))
        se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs, now=NOW)
        self.assertFalse(old.exists())
        self.assertTrue(young.exists())

    def test_stale_lock_vanishing_before_rename_retries_normal_acquire_once(self):
        self.write_lock(4242, NOW.timestamp() - 60)
        lock = self.sh / "ensure.lock"

        def pid_alive(pid):
            if lock.exists():
                os.unlink(str(lock))  # another process renamed it away and has not created its own yet
            return False
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(),
                           which=all_programs, now=NOW, pid_alive=pid_alive)
        self.assertEqual(result["installed"], ["agentmemory"])
        self.assertFalse(lock.exists())
        self.assertEqual(self.tombstones(), [])

    def test_stale_takeover_leaves_no_tombstone(self):
        self.write_lock(4242, NOW.timestamp() - 60)
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(),
                           which=all_programs, now=NOW, pid_alive=lambda pid: False)
        self.assertEqual(result["installed"], ["agentmemory"])
        self.assertEqual(self.tombstones(), [])

    def test_release_never_deletes_a_lock_another_process_now_holds(self):
        lock = self.sh / "ensure.lock"

        class Thief(FakeRunner):
            def __call__(inner, argv, env=None, timeout=None, cwd=None):
                lock.write_text(json.dumps({"pid": 5151, "start": NOW.timestamp()}))
                return super().__call__(argv, env=env, timeout=timeout, cwd=cwd)
        se.ensure("agentmemory", env=self.env, home=self.home, runner=Thief(), which=all_programs, now=NOW)
        self.assertEqual(json.loads(lock.read_text())["pid"], 5151)

    def test_lock_is_exclusive_file_with_pid_and_start_while_running(self):
        seen = {}

        class Spy(FakeRunner):
            def __call__(inner, argv, env=None, timeout=None, cwd=None):
                if "lock" not in seen:
                    seen["lock"] = json.loads((self.sh / "ensure.lock").read_text())
                return super().__call__(argv, env=env, timeout=timeout, cwd=cwd)

        se.ensure("agentmemory", env=self.env, home=self.home, runner=Spy(), which=all_programs, now=NOW)
        self.assertEqual(seen["lock"]["pid"], os.getpid())
        self.assertEqual(seen["lock"]["start"], NOW.timestamp())
        self.assertFalse((self.sh / "ensure.lock").exists())

    def test_lock_released_when_runner_raises(self):
        def boom(argv, env=None, timeout=None, cwd=None):
            raise RuntimeError("boom")
        with self.assertRaises(RuntimeError):
            se.ensure("agentmemory", env=self.env, home=self.home, runner=boom, which=all_programs, now=NOW)
        self.assertFalse((self.sh / "ensure.lock").exists())
        self.assertEqual(list((self.sh / "staging").glob("*")), [])

    def test_leftover_staging_from_crashed_run_is_swept(self):
        leftover = self.sh / "staging" / "graphify-dead"
        leftover.mkdir(parents=True)
        (leftover / "junk").write_text("x")
        se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs, now=NOW)
        self.assertFalse(leftover.exists())


class InstallTests(Base):
    def run_ensure(self, tools="all", runner=None, which=all_programs, env=None, **kw):
        runner = runner or FakeRunner()
        kw.setdefault("now", NOW)
        result = se.ensure(tools, env=env or self.env, home=self.home, runner=runner, which=which, **kw)
        return result, runner

    def test_staged_install_promotes_tree_and_links_binary(self):
        result, runner = self.run_ensure("agentmemory")
        self.assertTrue(result["ok"])
        self.assertEqual(result["installed"], ["agentmemory"])
        final = self.sh / "tools" / "agentmemory" / "node_modules" / ".bin" / "agentmemory"
        self.assertTrue(final.is_file())
        link = self.sh / "bin" / "agentmemory"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.path.realpath(str(link)), os.path.realpath(str(final)))
        self.assertEqual(list((self.sh / "staging").glob("*")), [])

    def test_install_argv_uses_staging_prefix_never_final_dir(self):
        _, runner = self.run_ensure("agentmemory")
        argv = runner.installs()[0]["argv"]
        prefix = argv[argv.index("--prefix") + 1]
        self.assertTrue(prefix.startswith(str(self.sh / "staging") + os.sep))
        self.assertEqual(runner.installs()[0]["cwd"], prefix)

    def test_verify_runs_staged_binary_absolute_path_with_pinned_args(self):
        _, runner = self.run_ensure("agentmemory")
        verify = runner.verifies()[0]["argv"]
        staged_prefix = runner.installs()[0]["argv"][3]
        self.assertEqual(verify, [staged_prefix + "/node_modules/.bin/agentmemory", "--help"])

    def test_leanctx_verify_uses_version_flag(self):
        _, runner = self.run_ensure("leanctx")
        self.assertEqual(runner.verifies()[0]["argv"][1:], ["--version"])
        self.assertEqual(os.path.basename(runner.verifies()[0]["argv"][0]), "lean-ctx")

    def test_second_run_is_idempotent(self):
        self.run_ensure("agentmemory")
        which = lambda name: None
        result, runner = self.run_ensure("agentmemory", which=which)
        self.assertEqual(runner.calls, [])
        self.assertEqual((result["ok"], result["reason"]), (True, "nothing_to_do"))
        self.assertEqual(result["present"], ["agentmemory"])

    def test_present_on_path_is_not_reinstalled(self):
        which = lambda name: "/usr/bin/graphify" if name == "graphify" else all_programs(name)
        result, runner = self.run_ensure("graphify", which=which)
        self.assertEqual(runner.calls, [])
        self.assertEqual(result["present"], ["graphify"])

    def test_replaces_existing_tool_tree_atomically(self):
        old = self.sh / "tools" / "agentmemory"
        old.mkdir(parents=True)
        (old / "stale-file").write_text("old")
        with mock.patch.object(se, "missing_tools", return_value=["agentmemory"]):
            result, _ = self.run_ensure("agentmemory")
        self.assertEqual(result["installed"], ["agentmemory"])
        self.assertFalse((old / "stale-file").exists())
        self.assertTrue((old / "node_modules" / ".bin" / "agentmemory").is_file())
        self.assertEqual([p.name for p in (self.sh / "tools").iterdir()], ["agentmemory"])

    def test_symlink_is_refreshed_not_duplicated(self):
        (self.sh / "bin").mkdir(parents=True)
        os.symlink("/nonexistent/old", str(self.sh / "bin" / "agentmemory"))
        self.run_ensure("agentmemory")
        link = self.sh / "bin" / "agentmemory"
        self.assertTrue(link.exists())
        self.assertIn("tools", os.readlink(str(link)))

    def test_channel_fallback_order_uv_then_pipx(self):
        runner = FakeRunner(overrides={"uv": (1, "", "error: no matching distribution")})
        result, _ = self.run_ensure("graphify", runner=runner)
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv", "pipx"])
        self.assertEqual(result["installed"], ["graphify"])
        self.assertTrue((self.sh / "bin" / "graphify").is_symlink())

    def test_graphify_links_graphify_mcp_too_for_the_mcp_surface(self):
        result, _ = self.run_ensure("graphify")
        self.assertEqual(result["installed"], ["graphify"])
        for name in ("graphify", "graphify-mcp"):
            link = self.sh / "bin" / name
            self.assertTrue(link.is_symlink(), name)
            self.assertTrue(os.path.isfile(str(link)), name)

    def test_uv_success_stops_before_pipx(self):
        _, runner = self.run_ensure("graphify")
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv"])

    def test_missing_program_channel_is_skipped_and_logged(self):
        _, runner = self.run_ensure("graphify", which=programs_except("uv"))
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["pipx"])
        outcomes = [(e["channel"], e["outcome"]) for e in self.read_log()]
        self.assertEqual(outcomes, [("uv", "skipped"), ("pipx", "installed")])

    def test_all_programs_missing_reports_failure_without_running_anything(self):
        result, runner = self.run_ensure("graphify", which=nothing_on_path)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["graphify"])
        self.assertEqual(runner.calls, [])

    def test_leanctx_falls_back_from_npm_to_cargo(self):
        runner = FakeRunner(overrides={"npm": (1, "", "npm ERR! code E404")})
        result, _ = self.run_ensure("leanctx", runner=runner)
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["npm", "cargo"])
        self.assertEqual(result["installed"], ["leanctx"])
        link = self.sh / "bin" / "lean-ctx"
        self.assertTrue(link.is_symlink())

    def test_timeouts_cargo_3600_others_900(self):
        runner = FakeRunner(overrides={"npm": (1, "", "boom")})
        self.run_ensure("leanctx", runner=runner)
        by_program = {os.path.basename(c["argv"][0]): c["timeout"] for c in runner.installs()}
        self.assertEqual(by_program, {"npm": 900, "cargo": 3600})
        runner = FakeRunner()
        self.run_ensure("graphify", runner=runner)
        self.assertEqual(runner.installs()[0]["timeout"], 900)

    def test_failed_install_cleans_staging_and_leaves_no_tool(self):
        runner = FakeRunner(overrides={"npm": (1, "", "npm ERR! boom")})
        result, _ = self.run_ensure("agentmemory", runner=runner)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["agentmemory"])
        self.assertEqual(list((self.sh / "staging").glob("*")), [])
        self.assertFalse((self.sh / "tools" / "agentmemory").exists())
        self.assertFalse((self.sh / "bin" / "agentmemory").exists())

    def test_failed_verify_cleans_staging_and_tries_next_channel(self):
        runner = FakeRunner(verify_rc=1)
        result, _ = self.run_ensure("graphify", runner=runner)
        self.assertFalse(result["ok"])
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv", "pipx"])
        self.assertEqual(list((self.sh / "staging").glob("*")), [])
        self.assertFalse((self.sh / "tools").exists() and any((self.sh / "tools").iterdir()))
        self.assertEqual([(e["channel"], e["outcome"]) for e in self.read_log()],
                         [("uv", "failed"), ("pipx", "failed")])

    def test_exit_zero_without_the_binary_is_a_failure(self):
        class Lying(FakeRunner):
            def _install(self, program, argv, env):
                pass
        result, _ = self.run_ensure("agentmemory", runner=Lying())
        self.assertFalse(result["ok"])
        self.assertEqual(list((self.sh / "staging").glob("*")), [])

    def test_failed_promote_keeps_previous_tree(self):
        old = self.sh / "tools" / "agentmemory"
        old.mkdir(parents=True)
        (old / "keep").write_text("old")
        real_replace = os.replace

        def flaky(src, dst):
            if os.path.basename(str(src)).startswith("agentmemory-") and str(dst) == str(old):
                raise OSError("disk says no")
            return real_replace(src, dst)

        with mock.patch.object(se, "missing_tools", return_value=["agentmemory"]), \
                mock.patch.object(se.os, "replace", side_effect=flaky):
            result, _ = self.run_ensure("agentmemory")
        self.assertFalse(result["ok"])
        self.assertEqual((old / "keep").read_text(), "old")
        self.assertEqual(list((self.sh / "staging").glob("*")), [])

    def test_runner_env_is_limited_to_path_home_and_proxy_ca_vars(self):
        env = dict(self.env, HTTPS_PROXY=SECRET_PROXY, NO_PROXY="localhost", SSL_CERT_FILE="/ca.pem",
                   NODE_EXTRA_CA_CERTS="/ca.pem", REQUESTS_CA_BUNDLE="/ca.pem", CARGO_HTTP_CAINFO="/ca.pem",
                   HTTP_PROXY="http://p:1", AWS_SECRET_ACCESS_KEY="topsecret", GITHUB_TOKEN="ghp_x",
                   OPTIMAX_STACK_AUTO_INSTALL="1")
        _, runner = self.run_ensure("agentmemory", env=env)
        for call in runner.calls:
            self.assertEqual(set(call["env"]), {"PATH", "HOME", "HTTPS_PROXY", "NO_PROXY", "SSL_CERT_FILE",
                                                "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE",
                                                "CARGO_HTTP_CAINFO", "HTTP_PROXY"})
        self.assertEqual(runner.calls[0]["env"]["HTTPS_PROXY"], SECRET_PROXY)

    def test_registry_mirror_and_tls_settings_reach_the_child(self):
        mirrors = {"npm_config_registry": "https://npm.mirror.internal/", "NPM_CONFIG_REGISTRY": "https://npm.m/",
                   "npm_config_cafile": "/ca.pem", "NPM_CONFIG_CAFILE": "/ca.pem",
                   "UV_INDEX_URL": "https://pypi.mirror.internal/simple", "UV_DEFAULT_INDEX": "https://d/simple",
                   "UV_EXTRA_INDEX_URL": "https://e/simple", "PIP_INDEX_URL": "https://pypi.mirror.internal/simple",
                   "PIP_EXTRA_INDEX_URL": "https://e/simple", "CARGO_HOME": "/opt/cargo",
                   "RUSTUP_HOME": "/opt/rustup", "CARGO_REGISTRIES_CRATES_IO_PROTOCOL": "sparse"}
        env = dict(self.env, AWS_SECRET_ACCESS_KEY="topsecret", **mirrors)
        _, runner = self.run_ensure("all", env=env)
        self.assertTrue(runner.calls)
        for call in runner.calls:
            for key, value in mirrors.items():
                self.assertEqual(call["env"].get(key), value, key)
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", call["env"])

    def test_pass_through_env_is_an_explicit_list(self):
        for key in se.PASS_THROUGH_ENV:
            self.assertRegex(key, r"^[A-Za-z_][A-Za-z0-9_]*$")

    def test_uv_gets_tool_dirs_inside_final_tree(self):
        _, runner = self.run_ensure("graphify")
        env = runner.installs()[0]["env"]
        final = str(self.sh / "tools" / "graphify")
        self.assertEqual(runner.installs()[0]["cwd"], final)
        self.assertEqual(env["UV_TOOL_DIR"], final + "/uv-tools")
        self.assertEqual(env["UV_TOOL_BIN_DIR"], final + "/bin")

    def test_pipx_gets_home_and_bin_dir_inside_final_tree(self):
        runner = FakeRunner(overrides={"uv": (1, "", "x")})
        self.run_ensure("graphify", runner=runner)
        call = runner.installs()[1]
        final = str(self.sh / "tools" / "graphify")
        self.assertEqual(call["cwd"], final)
        self.assertEqual(call["env"]["PIPX_BIN_DIR"], final + "/bin")
        self.assertEqual(call["env"]["PIPX_HOME"], final + "/pipx")

    def test_relative_path_entries_are_dropped_from_child_path(self):
        env = dict(self.env, PATH="/usr/bin:.:bin:/opt/x")
        _, runner = self.run_ensure("agentmemory", env=env)
        self.assertEqual(runner.calls[0]["env"]["PATH"], "/usr/bin:/opt/x")

    def test_argv_never_latest_never_a_shell_always_a_list(self):
        runner = FakeRunner(overrides={"uv": (1, "", "x"), "npm": (1, "", "x")})
        self.run_ensure("all", runner=runner)
        self.assertTrue(runner.calls)
        for call in runner.calls:
            self.assertIsInstance(call["argv"], list)
            self.assertNotIn(os.path.basename(call["argv"][0]), DENIED_PROGRAMS)
            for part in call["argv"]:
                self.assertNotIn("latest", part.lower())
        for entry in self.read_log():
            for part in entry["argv"]:
                self.assertNotIn("latest", part.lower())

    def test_only_allowed_tools_ever_installed(self):
        _, runner = self.run_ensure("all")
        installed_args = [" ".join(c["argv"]) for c in runner.installs()]
        self.assertEqual(len(installed_args), 3)
        for tool in sp.ALLOWED_TOOLS:
            self.assertTrue((self.sh / "tools" / tool).is_dir())
        self.assertEqual(sorted(p.name for p in (self.sh / "tools").iterdir()), sorted(sp.ALLOWED_TOOLS))


PROXY_403 = "npm ERR! request to https://registry.npmjs.org/lean-ctx-bin failed, reason: 403 Forbidden"
CARGO_403 = "error: failed to download from `https://static.crates.io/crates/lean-ctx`\nCONNECT tunnel failed, response 403"


def blocked_runner():
    return FakeRunner(overrides={"npm": (1, "", PROXY_403), "cargo": (101, CARGO_403, "")})


class VenvRunner(FakeRunner):
    """uv/pipx stand-in whose venv is NOT relocatable: the entry script invokes the venv python by
    absolute install path and bin/<name> is an absolute symlink to the script, like real uv/pipx. Verify
    calls are really executed, so a moved tree genuinely fails."""

    def __init__(self, overrides=None, verify_rc=0, fail_post_move=False):
        super().__init__(overrides=overrides, verify_rc=verify_rc)
        self.fail_post_move = fail_post_move
        self.sh_bin = None

    def __call__(self, argv, env=None, timeout=None, cwd=None):
        program = os.path.basename(argv[0])
        if program in ("uv", "pipx", "npm", "cargo"):
            return super().__call__(argv, env=env, timeout=timeout, cwd=cwd)
        self.calls.append({"argv": list(argv), "env": dict(env or {}), "timeout": timeout, "cwd": cwd})
        if self.fail_post_move and self.sh_bin and argv[0].startswith(self.sh_bin + os.sep):
            return 1, "", "post move failure"
        if self.verify_rc:
            return self.verify_rc, "", ""
        import subprocess
        proc = subprocess.run(list(argv), capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def _install(self, program, argv, env):
        if program in ("uv", "pipx"):
            home = Path(env["UV_TOOL_DIR"] if program == "uv" else env["PIPX_HOME"])
            bindir = Path(env["UV_TOOL_BIN_DIR"] if program == "uv" else env["PIPX_BIN_DIR"])
            venv_bin = home / "graphifyy" / "bin"
            venv_bin.mkdir(parents=True, exist_ok=True)
            python = venv_bin / "python"
            python.symlink_to(sys.executable)
            # Use the installers' shell trampoline so spaces or long paths don't break the shebang.
            script = "#!/bin/sh\n'''exec' %s \"$0\" \"$@\"\n' '''\nprint('graphify')\n" % shlex.quote(str(python))
            bindir.mkdir(parents=True, exist_ok=True)
            for name in ("graphify", "graphify-mcp"):
                self._exe(venv_bin / name, script)
                os.symlink(str(venv_bin / name), str(bindir / name))
        else:
            super()._install(program, argv, env)

    @staticmethod
    def _exe(path, text="#!/bin/sh\nexit 0\n"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)


class RelocationTests(Base):
    def run_ensure(self, tools, runner, which=all_programs):
        runner.sh_bin = str(self.sh / "bin")
        result = se.ensure(tools, env=self.env, home=self.home, runner=runner, which=which, now=NOW)
        return result, runner

    def final(self, tool):
        return self.sh / "tools" / tool

    def seed_old(self, tool, binary):
        old = self.final(tool)
        old.mkdir(parents=True)
        (old / "keep").write_text("old")
        (self.sh / "bin").mkdir(parents=True, exist_ok=True)
        os.symlink(str(old / "keep"), str(self.sh / "bin" / binary))
        return old

    def assert_no_leftovers(self):
        self.assertEqual(list((self.sh / "staging").glob("*")), [])
        tools = self.sh / "tools"
        if tools.exists():
            self.assertEqual([p.name for p in tools.iterdir() if p.name.startswith(".")], [])

    def test_uv_installs_directly_at_final_path_not_staging(self):
        result, runner = self.run_ensure("graphify", VenvRunner())
        self.assertEqual(result["installed"], ["graphify"])
        call = runner.installs()[0]
        self.assertEqual(call["cwd"], str(self.final("graphify")))
        self.assertEqual(call["env"]["UV_TOOL_DIR"], str(self.final("graphify") / "uv-tools"))
        self.assertEqual(call["env"]["UV_TOOL_BIN_DIR"], str(self.final("graphify") / "bin"))
        for value in call["env"].values():
            self.assertNotIn("staging", value)

    def test_pipx_installs_directly_at_final_path_not_staging(self):
        runner = VenvRunner(overrides={"uv": (1, "", "x")})
        result, runner = self.run_ensure("graphify", runner)
        self.assertEqual(result["installed"], ["graphify"])
        call = runner.installs()[1]
        self.assertEqual(call["env"]["PIPX_HOME"], str(self.final("graphify") / "pipx"))
        self.assertEqual(call["env"]["PIPX_BIN_DIR"], str(self.final("graphify") / "bin"))
        self.assertNotIn("staging", call["cwd"])

    def test_installed_venv_tool_actually_runs_through_stack_bin(self):
        import subprocess
        self.run_ensure("graphify", VenvRunner())
        link = self.sh / "bin" / "graphify"
        self.assertEqual(subprocess.run([str(link), "--help"]).returncode, 0)
        self.assertTrue(os.readlink(str(link)).startswith(str(self.final("graphify")) + os.sep))

    def test_npm_and_cargo_still_use_staged_move(self):
        for tool in ("agentmemory", "leanctx"):
            result, runner = self.run_ensure(tool, VenvRunner())
            self.assertEqual(result["installed"], [tool])
            self.assertTrue(runner.installs()[0]["cwd"].startswith(str(self.sh / "staging") + os.sep))

    def test_post_move_reverify_runs_final_symlink_for_every_channel(self):
        for tool, binary, extra in (("graphify", "graphify", ["--help"]), ("agentmemory", "agentmemory", ["--help"]),
                                    ("leanctx", "lean-ctx", ["--version"])):
            _, runner = self.run_ensure(tool, VenvRunner())
            self.assertEqual(runner.calls[-1]["argv"], [str(self.sh / "bin" / binary)] + extra, tool)
            self.assertEqual(len(runner.verifies()), 2, tool)

    def test_backup_removed_after_success_and_old_tree_gone(self):
        old = self.seed_old("graphify", "graphify")
        with mock.patch.object(se, "missing_tools", return_value=["graphify"]):
            result, _ = self.run_ensure("graphify", VenvRunner())
        self.assertEqual(result["installed"], ["graphify"])
        self.assertFalse((old / "keep").exists())
        self.assertEqual([p.name for p in (self.sh / "tools").iterdir()], ["graphify"])

    def test_failed_install_restores_backup_and_removes_partial_tree(self):
        old = self.seed_old("graphify", "graphify")

        class Partial(VenvRunner):
            def _install(self, program, argv, env):
                super()._install(program, argv, env)
        runner = Partial(overrides={"uv": (1, "", "boom"), "pipx": (1, "", "boom")})
        with mock.patch.object(se, "missing_tools", return_value=["graphify"]):
            result, _ = self.run_ensure("graphify", runner)
        self.assertFalse(result["ok"])
        self.assertEqual((old / "keep").read_text(), "old")
        self.assertEqual(sorted(p.name for p in old.iterdir()), ["keep"])
        self.assertEqual(os.readlink(str(self.sh / "bin" / "graphify")), str(old / "keep"))
        self.assert_no_leftovers()

    def test_failed_first_verify_restores_backup_and_removes_partial_tree(self):
        old = self.seed_old("graphify", "graphify")
        with mock.patch.object(se, "missing_tools", return_value=["graphify"]):
            result, _ = self.run_ensure("graphify", VenvRunner(verify_rc=1))
        self.assertFalse(result["ok"])
        self.assertEqual(sorted(p.name for p in old.iterdir()), ["keep"])
        self.assert_no_leftovers()

    def test_failed_install_without_previous_tree_leaves_nothing(self):
        runner = VenvRunner(overrides={"uv": (1, "", "boom"), "pipx": (1, "", "boom")})
        result, _ = self.run_ensure("graphify", runner)
        self.assertFalse(result["ok"])
        self.assertFalse(self.final("graphify").exists())
        self.assertFalse((self.sh / "bin" / "graphify").exists())
        self.assert_no_leftovers()

    def test_post_move_verify_failure_rolls_back_venv_to_previous_tree(self):
        old = self.seed_old("graphify", "graphify")
        runner = VenvRunner(fail_post_move=True)
        with mock.patch.object(se, "missing_tools", return_value=["graphify"]):
            result, runner = self.run_ensure("graphify", runner)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["graphify"])
        self.assertEqual(sorted(p.name for p in old.iterdir()), ["keep"])
        self.assertEqual(os.readlink(str(self.sh / "bin" / "graphify")), str(old / "keep"))
        self.assert_no_leftovers()
        entries = self.read_log()
        self.assertEqual({e["outcome"] for e in entries}, {"failed"})
        self.assertEqual({e["reason"] for e in entries}, {"post_move_verify"})
        self.assertEqual([e["channel"] for e in entries], ["uv", "pipx"])

    def test_post_move_verify_failure_rolls_back_staged_channel_to_previous_tree(self):
        old = self.seed_old("agentmemory", "agentmemory")
        runner = VenvRunner(fail_post_move=True)
        with mock.patch.object(se, "missing_tools", return_value=["agentmemory"]):
            result, _ = self.run_ensure("agentmemory", runner)
        self.assertFalse(result["ok"])
        self.assertEqual(sorted(p.name for p in old.iterdir()), ["keep"])
        self.assertEqual(os.readlink(str(self.sh / "bin" / "agentmemory")), str(old / "keep"))
        self.assert_no_leftovers()
        self.assertEqual([(e["outcome"], e["reason"]) for e in self.read_log()], [("failed", "post_move_verify")])

    def test_post_move_verify_failure_without_previous_tree_leaves_nothing(self):
        for tool, binary in (("graphify", "graphify"), ("agentmemory", "agentmemory")):
            result, _ = self.run_ensure(tool, VenvRunner(fail_post_move=True))
            self.assertFalse(result["ok"], tool)
            self.assertFalse(self.final(tool).exists(), tool)
            self.assertFalse(os.path.lexists(str(self.sh / "bin" / binary)), tool)
            self.assert_no_leftovers()


class RecoveryTests(Base):
    """A kill during an in-place uv/pipx install leaves tools/.<tool>.old-* and a missing or partial tree."""

    def tools(self):
        return self.sh / "tools"

    def make_tree(self, path, marker, binary="graphify"):
        FakeRunner._exe(path / "bin" / binary)
        if binary == "graphify":  # the graphifyy package's second entry point
            FakeRunner._exe(path / "bin" / "graphify-mcp")
        (path / "marker").write_text(marker)

    def link(self, tool, binary):
        (self.sh / "bin").mkdir(parents=True, exist_ok=True)
        os.symlink(str(self.tools() / tool / "bin" / binary), str(self.sh / "bin" / binary))

    def run_ensure(self, tools, runner):
        return se.ensure(tools, env=self.env, home=self.home, runner=runner, which=all_programs, now=NOW)

    def hidden(self):
        return sorted(p.name for p in self.tools().iterdir() if p.name.startswith("."))

    def recovery_log(self):
        return [(e["tool"], e["outcome"], e.get("reason")) for e in self.read_log() if e["channel"] == "recovery"]

    def test_backup_restored_when_live_tree_missing(self):
        self.make_tree(self.tools() / ".graphify.old-deadbeef", "old")
        self.link("graphify", "graphify")
        runner = FakeRunner()
        result = self.run_ensure("graphify", runner)
        self.assertEqual((self.tools() / "graphify" / "marker").read_text(), "old")
        self.assertEqual(self.hidden(), [])
        self.assertEqual(result["present"], ["graphify"])
        self.assertEqual(runner.installs(), [])
        self.assertEqual(self.recovery_log(), [("graphify", "restored", "live_missing")])

    def test_backup_restored_over_partial_live_tree(self):
        self.make_tree(self.tools() / ".graphify.old-deadbeef", "old")
        partial = self.tools() / "graphify" / "uv-tools"
        partial.mkdir(parents=True)  # killed mid-install: no bin/graphify yet
        self.link("graphify", "graphify")
        self.run_ensure("graphify", FakeRunner())
        self.assertEqual((self.tools() / "graphify" / "marker").read_text(), "old")
        self.assertFalse(partial.exists())
        self.assertEqual(self.hidden(), [])
        self.assertEqual(self.recovery_log(), [("graphify", "restored", "live_failed_verify")])

    def test_stale_backup_removed_when_live_tree_verifies(self):
        self.make_tree(self.tools() / ".graphify.old-deadbeef", "old")
        self.make_tree(self.tools() / "graphify", "new")
        self.link("graphify", "graphify")
        runner = FakeRunner()
        self.run_ensure("graphify", runner)
        self.assertEqual((self.tools() / "graphify" / "marker").read_text(), "new")
        self.assertEqual(self.hidden(), [])
        self.assertEqual(runner.verifies()[0]["argv"],
                         [str(self.tools() / "graphify" / "bin" / "graphify"), "--help"])
        self.assertEqual(self.recovery_log(), [("graphify", "backup_removed", None)])

    def test_live_tree_failing_its_verify_command_is_replaced_by_backup(self):
        self.make_tree(self.tools() / ".graphify.old-deadbeef", "old")
        self.make_tree(self.tools() / "graphify", "broken")
        self.link("graphify", "graphify")
        self.run_ensure("graphify", FakeRunner(verify_rc=1))
        self.assertEqual((self.tools() / "graphify" / "marker").read_text(), "old")
        self.assertEqual(self.recovery_log(), [("graphify", "restored", "live_failed_verify")])

    def test_no_backup_means_no_recovery_work(self):
        runner = FakeRunner()
        self.run_ensure("agentmemory", runner)
        self.assertEqual(self.recovery_log(), [])
        self.assertEqual(len(runner.verifies()), 2)  # only the install's own two verifies


class BlockedHostTests(Base):
    PROXY_403 = PROXY_403

    def blocked_runner(self):
        return blocked_runner()

    def test_blocked_hosts_recorded_with_24h_backoff(self):
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                           which=all_programs, now=NOW)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "blocked")
        self.assertEqual(result["blocked"], ["registry.npmjs.org", "static.crates.io"])
        self.assertIn("registry.npmjs.org", result["message"])
        self.assertIn("static.crates.io", result["message"])
        self.assertNotIn("\n", result["message"])
        state = json.loads((self.sh / "ensure-state.json").read_text())
        self.assertEqual(state["blocked"], ["registry.npmjs.org", "static.crates.io"])
        self.assertEqual(state["retry_after"], "2030-01-02T12:00:00Z")

    def test_blocked_outcome_logged(self):
        se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                  which=all_programs, now=NOW)
        self.assertEqual([(e["channel"], e["outcome"]) for e in self.read_log()],
                         [("npm-bin", "blocked"), ("cargo", "blocked")])

    def test_background_skips_while_backoff_active(self):
        se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                  which=all_programs, now=NOW)
        runner = FakeRunner()
        later = NOW + datetime.timedelta(hours=23)
        graphify_present = lambda name: "/fake/bin/" + name if name in INSTALLERS + ("graphify",) else None
        result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=graphify_present,
                           now=later, foreground=False)
        self.assertEqual((result["ok"], result["reason"]), (True, "backoff"))
        self.assertEqual(result["blocked"], ["registry.npmjs.org", "static.crates.io"])
        self.assertEqual(runner.calls, [])

    def test_background_backoff_is_per_host(self):
        # npm and crates hosts are blocked; graphify installs through uv (pypi), which is not blocked
        se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                  which=all_programs, now=NOW)
        runner = FakeRunner()
        result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=23), foreground=False)
        self.assertEqual(result.get("installed"), ["graphify"])
        self.assertEqual(result.get("backoff"), ["agentmemory", "leanctx"])
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv"])
        state = json.loads((self.sh / "ensure-state.json").read_text())
        self.assertEqual(state["blocked"], ["registry.npmjs.org", "static.crates.io"])

    def test_mistyped_state_means_no_backoff(self):
        self.sh.mkdir(parents=True)
        for state in ({"blocked": 5, "retry_after": "2030-01-02T00:00:00Z"},
                      {"blocked": [["x"]], "retry_after": "2030-01-02T00:00:00Z"},
                      {"hosts": ["pypi.org"], "failed": 7},
                      {"failed": {"graphify": "x"}, "hosts": {"pypi.org": 5}}):
            with self.subTest(state=state):
                (self.sh / "ensure-state.json").write_text(json.dumps(state))
                runner = FakeRunner()
                graphify_only = lambda name: "/fake/bin/" + name if name in INSTALLERS + ("agentmemory", "lean-ctx") else None
                result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=graphify_only,
                                   now=NOW, foreground=False)
                self.assertEqual(result.get("installed"), ["graphify"])
                shutil.rmtree(str(self.sh / "tools"))
                shutil.rmtree(str(self.sh / "bin"))

    def test_generic_failure_backs_off_that_tool_in_background(self):
        failing = FakeRunner(overrides={"npm": (1, "", "npm ERR! 404 Not Found"), "cargo": (101, "", "linker error")})
        se.ensure("leanctx", env=self.env, home=self.home, runner=failing, which=all_programs, now=NOW)
        runner = FakeRunner()
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=23), foreground=False)
        self.assertEqual((result["ok"], result["reason"]), (True, "backoff"))
        self.assertEqual(runner.calls, [])
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=25), foreground=False)
        self.assertEqual(result["installed"], ["leanctx"])
        self.assertFalse((self.sh / "ensure-state.json").exists())

    def test_failure_backoff_lapses_at_once_when_the_pin_table_changes(self):
        failing = FakeRunner(overrides={"npm": (1, "", "npm ERR! 404 Not Found")})
        se.ensure("agentmemory", env=self.env, home=self.home, runner=failing, which=all_programs, now=NOW)
        runner = FakeRunner()
        with mock.patch.object(sp, "pins_hash", return_value="0" * 64):
            result = se.ensure("agentmemory", env=self.env, home=self.home, runner=runner, which=all_programs,
                               now=NOW + datetime.timedelta(hours=1), foreground=False)
        self.assertEqual(result["installed"], ["agentmemory"])

    def test_failure_backoff_only_holds_back_the_failed_tool(self):
        failing = FakeRunner(overrides={"npm": (1, "", "npm ERR! 404 Not Found")})
        se.ensure("agentmemory", env=self.env, home=self.home, runner=failing, which=all_programs, now=NOW)
        runner = FakeRunner()
        result = se.ensure("all", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=1), foreground=False)
        self.assertEqual(result["installed"], ["graphify", "leanctx"])
        self.assertEqual(result["backoff"], ["agentmemory"])

    def test_foreground_ignores_backoff(self):
        se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                  which=all_programs, now=NOW)
        runner = FakeRunner()
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=1), foreground=True)
        self.assertEqual(result["installed"], ["leanctx"])

    def test_background_runs_again_after_backoff_expires_and_clears_state(self):
        se.ensure("leanctx", env=self.env, home=self.home, runner=self.blocked_runner(),
                  which=all_programs, now=NOW)
        runner = FakeRunner()
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs,
                           now=NOW + datetime.timedelta(hours=25), foreground=False)
        self.assertEqual(result["installed"], ["leanctx"])
        self.assertFalse((self.sh / "ensure-state.json").exists())

    def test_known_host_detection_across_markers(self):
        cases = [
            ("407 Proxy Authentication Required while fetching https://github.com/x", ["github.com"]),
            ("ERR_PROXY_TUNNEL objects.githubusercontent.com", ["objects.githubusercontent.com"]),
            ("getaddrinfo ENOTFOUND pypi.org", ["pypi.org"]),
            ("Could not resolve host: files.pythonhosted.org", ["files.pythonhosted.org"]),
            ("certificate verify failed for release-assets.githubusercontent.com", ["release-assets.githubusercontent.com"]),
            ("403 Forbidden https://leanctx.com/ and https://api.workers.iii.dev/v1", ["leanctx.com", "api.workers.iii.dev"]),
            ("403 Forbidden https://crates.io/api and https://index.crates.io/x", ["crates.io"]),
        ]
        for text, hosts in cases:
            self.assertEqual(se.classify_failure(text), hosts, text)

    def test_no_refusal_marker_or_no_known_host_is_not_blocked(self):
        self.assertEqual(se.classify_failure("npm ERR! 404 Not Found registry.npmjs.org"), [])
        self.assertEqual(se.classify_failure("403 Forbidden https://example.com/x"), [])
        self.assertEqual(se.classify_failure(""), [])

    def test_generic_failure_is_failed_not_blocked(self):
        runner = FakeRunner(overrides={"npm": (1, "", "npm ERR! compile error"), "cargo": (101, "", "linker error")})
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertEqual((result["ok"], result["reason"]), (False, "failed"))
        self.assertEqual(result["blocked"], [])
        state = json.loads((self.sh / "ensure-state.json").read_text())
        self.assertEqual(state["blocked"], [])
        self.assertEqual(state["failed"]["leanctx"]["pins_hash"], sp.pins_hash())
        self.assertEqual(state["failed"]["leanctx"]["retry_after"], "2030-01-02T12:00:00Z")

    def test_one_channel_blocked_other_succeeds_is_not_blocked(self):
        runner = FakeRunner(overrides={"npm": (1, "", self.PROXY_403)})
        result = se.ensure("leanctx", env=self.env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertTrue(result["ok"])
        self.assertFalse((self.sh / "ensure-state.json").exists())


class LogTests(Base):
    def test_jsonl_fields_and_no_env_values(self):
        env = dict(self.env, HTTPS_PROXY=SECRET_PROXY, AWS_SECRET_ACCESS_KEY="topsecret", SSL_CERT_FILE="/ca/secretname.pem")
        runner = FakeRunner(overrides={"uv": (1, "", "proxy %s refused 403 Forbidden github.com" % SECRET_PROXY)})
        se.ensure("graphify", env=env, home=self.home, runner=runner, which=all_programs, now=NOW)
        raw = (self.sh / "install-log.jsonl").read_text()
        entries = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(entries), 2)
        for entry in entries:
            for key in ("ts", "tool", "channel", "version", "argv", "outcome", "duration_s", "consent"):
                self.assertIn(key, entry)
            self.assertEqual(entry["tool"], "graphify")
            self.assertEqual(entry["version"], "0.9.126")
            self.assertEqual(entry["consent"], "env")
            self.assertIsInstance(entry["duration_s"], (int, float))
            self.assertEqual(entry["ts"], "2030-01-01T12:00:00Z")
        self.assertEqual(entries[0]["outcome"], "blocked")
        self.assertEqual(entries[1]["outcome"], "installed")
        self.assertEqual(entries[0]["argv"][1:3], ["tool", "install"])
        for secret in ("s3cretpw", "topsecret", "secretname", "proxy.internal"):
            self.assertNotIn(secret, raw)

    def test_install_log_is_rotated_when_over_the_size_cap(self):
        self.sh.mkdir(parents=True)
        log = self.sh / "install-log.jsonl"
        log.write_text(("x" * 1023 + "\n") * 300)
        se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs, now=NOW)
        self.assertLess(log.stat().st_size, se.LOG_MAX_BYTES)
        self.assertEqual(len(self.read_log()), 1)
        self.assertTrue((self.sh / "install-log.jsonl.1").exists())

    def test_each_line_is_one_json_object(self):
        se.ensure("all", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs, now=NOW)
        lines = (self.sh / "install-log.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertIsInstance(json.loads(line), dict)


class SpawnTests(Base):
    def setUp(self):
        super().setUp()
        self.spawned = []

    def spawner(self, argv, env=None, out_path=None):
        self.spawned.append({"argv": list(argv), "env": env, "out": out_path})
        return True

    def test_spawns_detached_ensure_when_consent_and_missing(self):
        started = se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                      which=nothing_on_path, now=NOW)
        self.assertTrue(started)
        self.assertEqual(len(self.spawned), 1)
        argv = self.spawned[0]["argv"]
        self.assertEqual(argv[:3], [sys.executable, "-I", "-B"])
        self.assertEqual(os.path.basename(argv[3]), "stack_ensure.py")
        self.assertEqual(argv[4:], ["ensure", "--tools", "all", "--background"])
        self.assertEqual(str(self.spawned[0]["out"]), str(self.sh / "ensure.out"))

    def test_no_consent_no_spawn(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home)}
        self.assertFalse(se.spawn_background(env, home=self.home, spawner=self.spawner, which=nothing_on_path))
        self.assertEqual(self.spawned, [])

    def test_nothing_missing_no_spawn(self):
        self.assertFalse(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                             which=everything_on_path))
        self.assertEqual(self.spawned, [])

    def test_held_lock_no_spawn(self):
        self.sh.mkdir(parents=True)
        (self.sh / "ensure.lock").write_text(json.dumps({"pid": 4242, "start": NOW.timestamp()}))
        started = se.spawn_background(self.env, home=self.home, spawner=self.spawner, which=nothing_on_path,
                                      now=NOW, pid_alive=lambda pid: True)
        self.assertFalse(started)
        self.assertEqual(self.spawned, [])

    def test_stale_lock_does_not_block_spawn(self):
        self.sh.mkdir(parents=True)
        (self.sh / "ensure.lock").write_text(json.dumps({"pid": 4242, "start": NOW.timestamp()}))
        started = se.spawn_background(self.env, home=self.home, spawner=self.spawner, which=nothing_on_path,
                                      now=NOW, pid_alive=lambda pid: False)
        self.assertTrue(started)

    def test_active_backoff_no_spawn(self):
        self.sh.mkdir(parents=True)
        (self.sh / "ensure-state.json").write_text(json.dumps(
            {"blocked": ["pypi.org", "registry.npmjs.org", "crates.io"], "retry_after": "2030-01-02T00:00:00Z"}))
        self.assertFalse(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                             which=nothing_on_path, now=NOW))

    def test_blocked_host_for_one_tool_still_spawns_for_another(self):
        self.sh.mkdir(parents=True)
        (self.sh / "ensure-state.json").write_text(json.dumps(
            {"blocked": ["registry.npmjs.org"], "retry_after": "2030-01-02T00:00:00Z"}))
        self.assertTrue(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                            which=nothing_on_path, now=NOW))

    def test_failure_backoff_on_every_missing_tool_no_spawn(self):
        failing = FakeRunner(overrides={"npm": (1, "", "npm ERR! 404 Not Found"), "cargo": (101, "", "e")})
        se.ensure("leanctx", env=self.env, home=self.home, runner=failing, which=all_programs, now=NOW)
        only_leanctx_missing = lambda name: None if name == "lean-ctx" else "/fake/bin/" + name
        self.assertFalse(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                             which=only_leanctx_missing, now=NOW + datetime.timedelta(hours=1)))
        self.assertTrue(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                            which=only_leanctx_missing, now=NOW + datetime.timedelta(hours=25)))

    def test_spawner_failure_returns_false(self):
        def bad(argv, env=None, out_path=None):
            raise OSError("no fork")
        self.assertFalse(se.spawn_background(self.env, home=self.home, spawner=bad, which=nothing_on_path, now=NOW))

    def test_windows_never_spawns(self):
        with mock.patch.object(se, "_is_windows", return_value=True):
            self.assertFalse(se.spawn_background(self.env, home=self.home, spawner=self.spawner,
                                                 which=nothing_on_path))

    def test_does_not_run_installers_or_touch_staging(self):
        se.spawn_background(self.env, home=self.home, spawner=self.spawner, which=nothing_on_path, now=NOW)
        self.assertFalse((self.sh / "staging").exists())
        self.assertFalse((self.sh / "install-log.jsonl").exists())


class LinkBinsTests(Base):
    def test_regular_bin_is_preserved_even_if_a_later_link_would_fail(self):
        bin_dir = self.sh / "bin"
        bin_dir.mkdir(parents=True)
        graphify = bin_dir / "graphify"
        graphify.write_bytes(b"user file")
        original_inode = graphify.stat().st_ino
        real_replace = os.replace

        def flaky(src, dst):
            if Path(dst) == bin_dir / "graphify-mcp":
                raise OSError("disk full")
            return real_replace(src, dst)

        with mock.patch.object(se.os, "replace", side_effect=flaky) as replace:
            with self.assertRaises(OSError):
                se._link_bins(self.sh, "graphify", {"graphify": "bin/graphify", "graphify-mcp": "bin/graphify-mcp"})
        self.assertTrue(graphify.is_file())
        self.assertFalse(graphify.is_symlink())
        self.assertEqual(graphify.read_bytes(), b"user file")
        self.assertEqual(graphify.stat().st_ino, original_inode)
        replace.assert_not_called()
        self.assertEqual(list(bin_dir.iterdir()), [graphify])

    def test_partial_link_failure_restores_links_already_replaced(self):
        bin_dir = self.sh / "bin"
        bin_dir.mkdir(parents=True)
        os.symlink("/old/a", str(bin_dir / "a"))
        real_replace = os.replace

        def flaky(src, dst):
            if str(dst) == str(bin_dir / "b"):
                raise OSError("disk full")
            return real_replace(src, dst)
        with mock.patch.object(se.os, "replace", side_effect=flaky):
            with self.assertRaises(OSError):
                se._link_bins(self.sh, "tool", {"a": "bin/a", "b": "bin/b"})
        self.assertEqual(os.readlink(str(bin_dir / "a")), "/old/a")
        self.assertFalse(os.path.lexists(str(bin_dir / "b")))
        self.assertEqual(sorted(p.name for p in bin_dir.iterdir()), ["a"])


class DefaultRunnerTests(Base):
    def test_env_is_exactly_what_was_passed(self):
        os.environ["OPTIMAX_TEST_LEAK"] = "leaked"
        self.addCleanup(os.environ.pop, "OPTIMAX_TEST_LEAK", None)
        code = "import os,sys; sys.stdout.write(','.join(sorted(k for k in os.environ if k.startswith(('OPTIMAX_TEST','KEEP')))))"
        rc, out, err = se._default_runner([sys.executable, "-I", "-c", code], env={"KEEP": "1"}, timeout=30)
        self.assertEqual((rc, out), (0, "KEEP"))

    def test_timeout_kills_and_reports_124(self):
        rc, out, err = se._default_runner([sys.executable, "-I", "-c", "import time; time.sleep(30)"],
                                          env={}, timeout=1)
        self.assertEqual(rc, 124)

    def test_missing_program_reports_127(self):
        rc, out, err = se._default_runner(["/nonexistent/program"], env={}, timeout=5)
        self.assertEqual(rc, 127)

    def test_default_spawner_detaches_and_writes_output_file(self):
        target = self.sh / "ensure.out"
        warnings.simplefilter("ignore", ResourceWarning)
        se._default_spawner([sys.executable, "-I", "-c", "print('hello-out')"], env={}, out_path=target)
        for _ in range(100):
            if target.exists() and "hello-out" in target.read_text():
                break
            import time
            time.sleep(0.1)
        self.assertIn("hello-out", target.read_text())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_default_spawner_creates_private_dir(self):
        target = self.sh / "fresh" / "ensure.out"
        warnings.simplefilter("ignore", ResourceWarning)
        se._default_spawner([sys.executable, "-I", "-c", "pass"], env={}, out_path=target)
        self.assertEqual(stat.S_IMODE(target.parent.stat().st_mode), 0o700)

    def test_default_spawner_rotates_output_over_the_size_cap(self):
        target = self.sh / "ensure.out"
        self.sh.mkdir(parents=True)
        target.write_text("y" * (se.LOG_MAX_BYTES + 10))
        warnings.simplefilter("ignore", ResourceWarning)
        se._default_spawner([sys.executable, "-I", "-c", "print('hello-out')"], env={}, out_path=target)
        self.assertLess(target.stat().st_size, se.LOG_MAX_BYTES)
        self.assertTrue((self.sh / "ensure.out.1").exists())

    def test_script_runs_under_isolated_interpreter(self):
        rc, out, err = se._default_runner(
            [sys.executable, "-I", "-B", str(SCRIPTS / "stack_ensure.py"), "consent", "--show"],
            env={"OPTIMAX_STACK_HOME": str(self.sh), "PATH": os.environ.get("PATH", "")}, timeout=30)
        self.assertEqual(rc, 0, err)
        self.assertFalse(json.loads(out)["ok"])


class CliTests(Base):
    def run_main(self, argv, env=None, **kw):
        out = io.StringIO()
        code = se.main(argv, env=env if env is not None else self.env, home=self.home, out=out,
                       now=NOW, **kw)
        return code, out.getvalue()

    def test_consent_record_show_revoke(self):
        env = {"PATH": "/usr/bin"}
        code, _ = self.run_main(["consent", "--record", "cli"], env=env)
        self.assertEqual(code, 0)
        self.assertTrue(se.consent(env, home=self.home)["ok"])
        code, text = self.run_main(["consent", "--show"], env=env)
        self.assertEqual(code, 0)
        shown = json.loads(text)
        self.assertTrue(shown["ok"])
        self.assertEqual(shown["source"], "cli")
        code, _ = self.run_main(["consent", "--revoke"], env=env)
        self.assertEqual(code, 0)
        self.assertFalse(se.consent(env, home=self.home)["ok"])

    def test_consent_record_empty_source_is_an_error(self):
        for source in ("", "  "):
            with self.subTest(source=source):
                code, _ = self.run_main(["consent", "--record", source], env={"PATH": "/usr/bin"})
                self.assertNotEqual(code, 0)
                self.assertFalse((self.sh / "auto_install.json").exists())

    def test_ensure_json_output(self):
        code, text = self.run_main(["ensure", "--tools", "agentmemory", "--json"],
                                   runner=FakeRunner(), which=all_programs)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["installed"], ["agentmemory"])

    def test_ensure_exit_nonzero_on_failure(self):
        runner = FakeRunner(overrides={"npm": (1, "", "boom")})
        code, _ = self.run_main(["ensure", "--tools", "agentmemory"], runner=runner, which=all_programs)
        self.assertEqual(code, 1)

    def test_ensure_background_is_not_foreground(self):
        se.ensure("leanctx", env=self.env, home=self.home, runner=blocked_runner(),
                  which=all_programs, now=NOW)
        runner = FakeRunner()
        code, _ = self.run_main(["ensure", "--background"], runner=runner, which=all_programs)
        self.assertEqual([os.path.basename(c["argv"][0]) for c in runner.installs()], ["uv"])  # pypi not blocked
        self.assertEqual(code, 0)

    def test_ensure_bad_tool_argument(self):
        code, _ = self.run_main(["ensure", "--tools", "rtk"], runner=FakeRunner(), which=all_programs)
        self.assertEqual(code, 1)

    def test_setup_script_records_consent_installs_and_exits_zero(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home), "OPTIMAX_STACK_AUTO_INSTALL": "yes"}
        runner = FakeRunner()
        code, text = self.run_main(["setup-script"], env=env, runner=runner, which=all_programs)
        self.assertEqual(code, 0)
        record = json.loads((self.sh / "auto_install.json").read_text())
        self.assertEqual(record["source"], "setup_script")
        self.assertEqual(len(runner.installs()), 3)
        self.assertIn("installed", text)

    def test_setup_script_exit_zero_even_when_everything_fails(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home), "OPTIMAX_STACK_AUTO_INSTALL": "1"}
        runner = FakeRunner(overrides={"uv": (1, "", "x"), "pipx": (1, "", "x"), "npm": (1, "", "x"),
                                       "cargo": (1, "", "x")})
        code, text = self.run_main(["setup-script"], env=env, runner=runner, which=all_programs)
        self.assertEqual(code, 0)
        self.assertIn("failed", text)

    def test_setup_script_exit_zero_even_when_runner_raises(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home), "OPTIMAX_STACK_AUTO_INSTALL": "1"}

        def boom(argv, env=None, timeout=None, cwd=None):
            raise RuntimeError("kaboom")
        code, text = self.run_main(["setup-script"], env=env, runner=boom, which=all_programs)
        self.assertEqual(code, 0)
        self.assertIn("kaboom", text)

    def test_setup_script_without_env_consent_records_nothing_and_exits_zero(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home)}
        runner = FakeRunner()
        code, text = self.run_main(["setup-script"], env=env, runner=runner, which=all_programs)
        self.assertEqual(code, 0)
        self.assertFalse((self.sh / "auto_install.json").exists())
        self.assertEqual(runner.calls, [])
        self.assertIn("no_consent", text)

    def test_setup_script_kill_switch_records_nothing(self):
        env = {"PATH": "/usr/bin", "HOME": str(self.home), "OPTIMAX_STACK_AUTO_INSTALL": "1",
               "OPTIMAX_AUTOACTIVATE": "0"}
        code, _ = self.run_main(["setup-script"], env=env, runner=FakeRunner(), which=all_programs)
        self.assertEqual(code, 0)
        self.assertFalse((self.sh / "auto_install.json").exists())



class FinalReviewS4Tests(Base):
    def test_a_lock_with_an_infinite_pid_is_stale_not_a_crash(self):
        self.sh.mkdir(parents=True)
        lock = self.sh / "ensure.lock"
        for body in ('{"pid": Infinity, "start": %f}', '{"pid": 1, "start": Infinity}', '{"pid": -Infinity, "start": %f}'):
            lock.write_text(body.replace("%f", str(NOW.timestamp())))
            self.assertEqual(se._lock_state(lock, NOW.timestamp(), lambda pid: True), "stale", body)

    def test_the_407_marker_needs_proxy_context(self):
        self.assertEqual(se.classify_failure("added 407 packages from registry.npmjs.org in 12s"), [])
        self.assertEqual(se.classify_failure("audited 407 packages, registry.npmjs.org"), [])
        for text in ("407 Proxy Authentication registry.npmjs.org", "npm ERR! status 407 registry.npmjs.org",
                     "Received HTTP code 407 from proxy after CONNECT registry.npmjs.org",
                     "HTTP/1.1 407 registry.npmjs.org"):
            self.assertEqual(se.classify_failure(text), ["registry.npmjs.org"], text)

    def test_xdg_config_home_reaches_the_installers(self):
        env = dict(self.env, XDG_CONFIG_HOME=str(self.home / "cfg"))
        runner = FakeRunner()
        se.ensure("agentmemory", env=env, home=self.home, runner=runner, which=all_programs, now=NOW)
        self.assertEqual(runner.installs()[0]["env"].get("XDG_CONFIG_HOME"), str(self.home / "cfg"))

    def test_a_foreground_run_keeps_the_host_backoffs_of_tools_it_did_not_try(self):
        refusal = "error: 403 Forbidden https://pypi.org/simple/graphifyy/"
        se.ensure("graphify", env=self.env, home=self.home, runner=FakeRunner(overrides={
            "uv": (1, "", refusal), "pipx": (1, "", refusal)}), which=all_programs, now=NOW)
        state = json.loads((self.sh / "ensure-state.json").read_text())
        self.assertIn("pypi.org", state["hosts"])
        result = se.ensure("agentmemory", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs,
                           now=NOW + datetime.timedelta(hours=1), foreground=True)
        self.assertEqual(result["installed"], ["agentmemory"])
        state = json.loads((self.sh / "ensure-state.json").read_text())
        self.assertIn("pypi.org", state["hosts"])
        self.assertIn("graphify", state["failed"])
        # a foreground run that tries graphify again clears its back-offs
        se.ensure("graphify", env=self.env, home=self.home, runner=FakeRunner(), which=all_programs,
                  now=NOW + datetime.timedelta(hours=2), foreground=True)
        self.assertFalse((self.sh / "ensure-state.json").exists())

    def test_a_relative_stack_home_is_ignored(self):
        env = dict(self.env, OPTIMAX_STACK_HOME="rel/stack")
        self.assertEqual(se._sh(self.home, env), self.home / ".optimax" / "stack")
        env = dict(self.env, OPTIMAX_STACK_HOME=str(self.home / "abs"))
        self.assertEqual(se._sh(self.home, env), self.home / "abs")

    def test_the_docstring_does_not_claim_a_sessionstart_spawn_or_a_performance_caller(self):
        doc = se.__doc__
        self.assertNotIn("detached SessionStart hook", doc)
        self.assertNotIn("performance.py on --auto-install", doc)


if __name__ == "__main__":
    unittest.main()
