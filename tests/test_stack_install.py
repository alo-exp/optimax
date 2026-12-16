"""Qualification for the context-stack consent store, install plans, services and project files."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import stat
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_install as si

DENIED_PROGRAMS = {"curl", "wget", "sh", "bash", "zsh"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        self.env = {"PATH": str(self.bin)}

    def exe(self, name, body="exit 0", directory=None):
        _hostcase.require_posix_shell(self, "the fake tool is a POSIX shell script")
        path = (directory or self.bin) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n%s\n" % body)
        path.chmod(0o755)
        return path

    def ctx(self, **kw):
        kw.setdefault("home", self.home)
        kw.setdefault("env", dict(self.env))
        kw.setdefault("platform", "linux")
        kw.setdefault("machine", "x86_64")
        return si.Context(**kw)


class ConsentTests(Base):
    @_hostcase.needs_symlinks
    def test_consent_refuses_state_directory_escape(self):
        outside = self.home.with_name("outside")
        outside.mkdir()
        (self.home / ".optimax").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(OSError, "outside"):
            si.grant(["rtk"], ["wire"], "test", home=self.home, env={})
        self.assertEqual(list(outside.iterdir()), [])

    def test_grant_then_granted_only_for_that_tool_and_capability(self):
        si.grant(["graphify", "rtk"], ["install"], "test", home=self.home, env={})
        self.assertTrue(si.granted("graphify", "install", home=self.home, env={}))
        self.assertTrue(si.granted("rtk", "install", home=self.home, env={}))
        self.assertFalse(si.granted("graphify", "wire", home=self.home, env={}))
        self.assertFalse(si.granted("leanctx", "install", home=self.home, env={}))

    @_hostcase.posix_only('POSIX permission bits')
    def test_store_is_private_atomic_json_under_home(self):
        si.grant(["rtk"], ["install", "wire"], "cli", home=self.home, env={})
        path = self.home / ".optimax/stack/consent.json"
        self.assertTrue(path.is_file())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        data = json.loads(path.read_text())
        self.assertEqual(data["schema"], 1)
        self.assertEqual(data["tools"]["rtk"]["wire"]["decision"], "granted")
        self.assertEqual(data["tools"]["rtk"]["wire"]["source"], "cli")
        self.assertEqual(os.listdir(path.parent), ["consent.json"])

    def test_windows_consent_lock_refuses_permanent_errors_and_closes_the_fd(self):
        path = si.consent_path(self.home, self.env)
        for failure in (errno.EINVAL, errno.EACCES):
            with self.subTest(errno=failure), mock.patch.object(si, "fcntl", None), \
                    mock.patch.object(si, "msvcrt") as msvcrt, \
                    mock.patch.object(si.time, "sleep") as sleep, \
                    mock.patch.object(si.os, "close", wraps=os.close) as close:
                attempts = 0

                def locking(fd, mode, size):
                    nonlocal attempts
                    attempts += 1
                    if attempts <= 10:
                        raise OSError(failure, "lock refused")

                msvcrt.locking.side_effect = locking
                with self.assertRaisesRegex(si.ConsentError, "cannot lock.*consent.json.lock"):
                    si.grant(["graphify"], ["wire"], "test", home=self.home, env=self.env)
                close.assert_called_once_with(msvcrt.locking.call_args.args[0])
                self.assertFalse(path.exists())
                if failure == errno.EINVAL:
                    self.assertEqual(attempts, 1)
                    sleep.assert_not_called()
                else:
                    self.assertGreater(attempts, 1)
                    self.assertLessEqual(attempts, 10)

    def test_windows_consent_lock_retries_contention_then_mutates_under_lock(self):
        with mock.patch.object(si, "fcntl", None), mock.patch.object(si, "msvcrt") as msvcrt, \
                mock.patch.object(si.time, "sleep") as sleep:
            msvcrt.locking.side_effect = [OSError(errno.EACCES, "lock held"), None, None]
            si.grant(["graphify"], ["wire"], "test", home=self.home, env=self.env)
            self.assertTrue(si.granted("graphify", "wire", self.home, self.env))
            sleep.assert_called_once()
            self.assertEqual([call.args[1] for call in msvcrt.locking.call_args_list],
                             [msvcrt.LK_NBLCK, msvcrt.LK_NBLCK, msvcrt.LK_UNLCK])

    def test_stack_home_env_override(self):
        override = Path(self.tmp.name) / "elsewhere"
        env = {"OPTIMAX_STACK_HOME": str(override)}
        si.grant(["rtk"], ["install"], "x", home=self.home, env=env)
        self.assertTrue((override / "consent.json").is_file())
        self.assertFalse((self.home / ".optimax").exists())

    def test_all_expands_and_validation_rejects_unknowns(self):
        si.grant("all", ["install"], "x", home=self.home, env={})
        for tool in si.TOOLS:
            self.assertTrue(si.granted(tool, "install", home=self.home, env={}))
        with self.assertRaises(si.ConsentError):
            si.grant(["nonsense"], ["install"], "x", home=self.home, env={})
        with self.assertRaises(si.ConsentError):
            si.grant(["rtk"], ["enforce"], "x", home=self.home, env={})

    def test_revoke_and_granted_never_true_without_a_record(self):
        si.grant(["rtk"], ["install"], "x", home=self.home, env={})
        si.revoke(["rtk"], ["install"], "x", home=self.home, env={})
        self.assertFalse(si.granted("rtk", "install", home=self.home, env={}))

    def test_corrupt_store_fails_closed_and_is_preserved_on_next_grant(self):
        path = self.home / ".optimax/stack/consent.json"
        path.parent.mkdir(parents=True)
        path.write_text("{not json")
        self.assertFalse(si.granted("rtk", "install", home=self.home, env={}))
        si.grant(["rtk"], ["install"], "x", home=self.home, env={})
        self.assertTrue(si.granted("rtk", "install", home=self.home, env={}))
        self.assertTrue(any(n.startswith("consent.json.corrupt") for n in os.listdir(path.parent)))

    def test_global_opt_ins_and_licences(self):
        self.assertFalse(si.opted_in("service", home=self.home, env={}))
        si.opt_in(["service", "project_files"], "cli", home=self.home, env={})
        self.assertTrue(si.opted_in("service", home=self.home, env={}))
        self.assertFalse(si.opted_in("disable_cm_plugin", home=self.home, env={}))
        with self.assertRaises(si.ConsentError):
            si.opt_in(["rm_rf"], "cli", home=self.home, env={})
        with self.assertRaises(si.ConsentError):
            si.accept_license("context-mode=MIT", "cli", home=self.home, env={})
        self.assertFalse(si.license_accepted("context-mode", home=self.home, env={}))
        si.accept_license("context-mode=Elastic-2.0", "cli", home=self.home, env={})
        self.assertTrue(si.license_accepted("context-mode", home=self.home, env={}))
        si.accept_license("rtk=note", "cli", home=self.home, env={})
        self.assertTrue(si.license_accepted("rtk", home=self.home, env={}))


class FakeRunner:
    def __init__(self, table=None, default=(0, "", "")):
        self.table = table or {}
        self.default = default
        self.calls = []

    def __call__(self, argv, env=None, timeout=None, cwd=None):
        self.calls.append({"argv": list(argv), "env": env, "timeout": timeout, "cwd": cwd})
        for key, value in self.table.items():
            if tuple(argv[:len(key)]) == key:
                if callable(value):
                    return value(argv)
                return value
        return self.default

    @property
    def argvs(self):
        return [c["argv"] for c in self.calls]


class PlanTableTests(Base):
    def test_windows_installer_block_explains_alternative(self):
        for tool in ("graphify", "agentmemory", "leanctx"):
            for action in ("install", "update"):
                with self.subTest(tool=tool, action=action):
                    blocked = si.plan_install(tool, self.ctx(platform="win32"), action=action).blocked
                    self.assertIn("macOS and Linux only", blocked)
                    self.assertIn("vendor instructions", blocked)
                    self.assertIn("doctor", blocked)
                    self.assertIn("wire", blocked)

    def fake_node(self, version):
        runner = FakeRunner({("node", "--version"): (0, version + "\n", ""),
                             (str(self.bin / "node"), "--version"): (0, version + "\n", "")})
        return runner

    def commands(self, plan):
        return [s.argv for s in plan.steps if s.kind == "command"]

    def test_graphify_prefers_uv_with_pipx_fallback(self):
        self.exe("uv"); self.exe("pipx")
        plan = si.plan_install("graphify", self.ctx())
        self.assertIsNone(plan.blocked)
        argvs = self.commands(plan)
        self.assertEqual(argvs[0], [str(self.bin / "uv"), "tool", "install", "--upgrade", "graphifyy[mcp]"])
        self.assertIn([str(self.bin / "pipx"), "upgrade", "graphifyy"], argvs)
        self.assertIn([str(self.bin / "pipx"), "install", "graphifyy[mcp]"], argvs)
        self.assertEqual(plan.requires["tools"], {"graphify": ["install"]})

    def test_graphify_without_uv_or_pipx_is_blocked_with_reason(self):
        plan = si.plan_install("graphify", self.ctx())
        self.assertIn("uv", plan.blocked)

    def test_agentmemory_requires_node_20(self):
        self.exe("npm"); self.exe("node")
        ok = si.plan_install("agentmemory", self.ctx(runner=self.fake_node("v20.11.0")))
        self.assertIsNone(ok.blocked)
        self.assertEqual(self.commands(ok)[0], [str(self.bin / "npm"), "install", "-g", "@agentmemory/agentmemory@latest"])
        old = si.plan_install("agentmemory", self.ctx(runner=self.fake_node("v18.19.0")))
        self.assertIn("Node", old.blocked)

    def test_context_mode_with_new_enough_node_uses_plain_npm(self):
        self.exe("npm"); self.exe("node")
        plan = si.plan_install("context_mode", self.ctx(runner=self.fake_node("v24.15.0")))
        self.assertIsNone(plan.blocked)
        self.assertEqual(self.commands(plan)[0], [str(self.bin / "npm"), "install", "-g", "context-mode@latest"])
        self.assertEqual([s.action for s in plan.steps if s.kind == "action"], ["verify_tool"])
        self.assertEqual(plan.requires["licenses"], ["context-mode=Elastic-2.0"])
        self.assertEqual(plan.requires["tools"], {"context_mode": ["install"]})

    def test_context_mode_with_old_node_provisions_lts_and_wrapper(self):
        self.exe("npm"); self.exe("node")
        index = [{"version": "v26.0.0", "lts": False, "files": ["linux-x64"]},
                 {"version": "v24.16.1", "lts": "Krypton", "files": ["linux-x64", "osx-arm64-tar"]},
                 {"version": "v24.14.0", "lts": "Krypton", "files": ["linux-x64"]}]
        fetched = []

        def fetch(url, timeout=60):
            fetched.append(url)
            return json.dumps(index).encode()

        plan = si.plan_install("context_mode", self.ctx(runner=self.fake_node("v22.1.0"), fetch=fetch))
        self.assertIsNone(plan.blocked, plan.blocked)
        self.assertEqual(fetched, ["https://nodejs.org/dist/index.json"])
        node_dir = self.home / ".local/share/optimax/node/v24.16.1"
        actions = [s.action for s in plan.steps if s.kind == "action"]
        self.assertEqual(actions, ["provision_node", "write_wrapper", "verify_tool"])
        npm = [s for s in plan.steps if s.kind == "command"][0]
        self.assertEqual(npm.argv, [str(node_dir / "bin/npm"), "install", "-g", "context-mode@latest",
                                    "--prefix", str(node_dir)])
        self.assertEqual(npm.path_prepend, [str(node_dir / "bin")])
        wrapper = [s for s in plan.steps if s.action == "write_wrapper"][0]
        self.assertEqual(wrapper.params["wrapper"], str(self.home / ".local/share/optimax/bin/context-mode"))
        self.assertEqual(wrapper.params["node"], str(node_dir / "bin/node"))
        pkg = node_dir / "lib/node_modules/context-mode"
        self.assertEqual(wrapper.params["package_dir"], str(pkg))
        self.assertEqual(wrapper.params["entry"], str(pkg / "cli.mjs"))  # 2.x ships cli.mjs, not cli.bundle.mjs
        self.assertEqual(plan.resolved["node"], "v24.16.1")

    def test_context_mode_blocked_when_node_index_unreachable(self):
        self.exe("npm"); self.exe("node")

        def fetch(url, timeout=60):
            raise OSError("proxy says no")

        plan = si.plan_install("context_mode", self.ctx(runner=self.fake_node("v22.1.0"), fetch=fetch))
        self.assertIn("nodejs.org", plan.blocked)

    def test_leanctx_per_platform(self):
        self.exe("brew"); self.exe("cargo")
        darwin = si.plan_install("leanctx", self.ctx(platform="darwin"))
        self.assertEqual(self.commands(darwin), [[str(self.bin / "brew"), "upgrade", "lean-ctx"],
                                                 [str(self.bin / "brew"), "install", "yvgude/lean-ctx/lean-ctx"]])
        self.assertEqual([s.alt for s in darwin.steps if s.kind == "command"], ["upgrade", "install"])
        linux = si.plan_install("leanctx", self.ctx(platform="linux"))
        self.assertEqual(self.commands(linux)[0], [str(self.bin / "cargo"), "install", "--locked", "lean-ctx"])
        self.assertGreaterEqual(linux.steps[0].timeout, 1800)

    def test_leanctx_darwin_without_brew_uses_cargo_and_linux_falls_back_to_npm_bin(self):
        self.exe("cargo")
        self.assertEqual(self.commands(si.plan_install("leanctx", self.ctx(platform="darwin")))[0][:2],
                         [str(self.bin / "cargo"), "install"])
        (self.bin / "cargo").unlink()
        self.exe("npm")
        linux = si.plan_install("leanctx", self.ctx(platform="linux"))
        self.assertEqual(self.commands(linux)[0], [str(self.bin / "npm"), "install", "-g", "lean-ctx-bin@latest"])
        self.assertTrue(any("GitHub" in n for n in linux.notes))
        (self.bin / "npm").unlink()
        self.assertIn("cargo", si.plan_install("leanctx", self.ctx(platform="linux")).blocked)

    def test_rtk_darwin_brew_chain(self):
        self.exe("brew")
        plan = si.plan_install("rtk", self.ctx(platform="darwin"))
        self.assertEqual(self.commands(plan), [[str(self.bin / "brew"), "upgrade", "rtk"], [str(self.bin / "brew"), "tap", "rtk-ai/rtk"],
                                               [str(self.bin / "brew"), "install", "rtk"]])
        self.assertEqual([s.alt for s in plan.steps if s.kind == "command"], ["upgrade", "tap", "tap"])

    def test_rtk_linux_cargo_names_the_rtk_package_and_newest_release_tag(self):
        self.exe("cargo"); self.exe("git")
        refs = ("a1\trefs/tags/v1.2.9\nb2\trefs/tags/v1.3.0\nc3\trefs/tags/v1.10.0-rc1\n"
                "d4\trefs/tags/v1.3.0-beta\ne5\trefs/tags/nightly\nf6\trefs/tags/v1.9.0\n")
        runner = FakeRunner({(str(self.bin / "git"), "ls-remote"): (0, refs, "")})
        plan = si.plan_install("rtk", self.ctx(runner=runner))
        self.assertEqual(runner.argvs, [[str(self.bin / "git"), "ls-remote", "--tags", "--refs", "https://github.com/rtk-ai/rtk"]])
        self.assertEqual(self.commands(plan)[0],
                         [str(self.bin / "cargo"), "install", "--locked", "--git", "https://github.com/rtk-ai/rtk",
                          "--tag", "v1.9.0", "rtk"])
        self.assertEqual(plan.resolved["tag"], "v1.9.0")

    def test_rtk_falls_back_to_builtin_tag_when_lookup_fails(self):
        self.exe("cargo"); self.exe("git")
        runner = FakeRunner({(str(self.bin / "git"), "ls-remote"): (128, "", "fatal: unable to access")})
        plan = si.plan_install("rtk", self.ctx(runner=runner))
        self.assertEqual(self.commands(plan)[0][-2:], ["v1.3.0", "rtk"])
        self.assertTrue(any("fallback" in n for n in plan.notes))

    def test_resolve_rtk_tag_helper(self):
        runner = FakeRunner({("git", "ls-remote"): (0, "a\trefs/tags/v0.9.0\nb\trefs/tags/v1.0.0\n", "")})
        self.assertEqual(si.resolve_rtk_tag(runner), "v1.0.0")
        self.assertIsNone(si.resolve_rtk_tag(FakeRunner(default=(1, "", "x"))))

    def test_every_plan_is_free_of_pipe_to_shell_and_repo_supplied_commands(self):
        for name in ("brew", "cargo", "npm", "uv", "pipx", "git", "node"):
            self.exe(name)
        runner = FakeRunner({("node", "--version"): (0, "v24.16.0", ""), (str(self.bin / "git"), "ls-remote"): (1, "", "")})
        for platform in ("darwin", "linux"):
            for tool in si.TOOLS:
                plan = si.plan_install(tool, self.ctx(platform=platform, runner=runner))
                for step in plan.steps:
                    if step.kind == "command":
                        self.assertNotIn(os.path.basename(step.argv[0]), DENIED_PROGRAMS)
                        self.assertNotIn("|", " ".join(step.argv))

    def test_update_plan_matches_install_commands(self):
        self.exe("uv")
        install = si.plan_install("graphify", self.ctx())
        update = si.plan_update("graphify", self.ctx())
        self.assertEqual(update.action, "update")
        self.assertEqual(self.commands(update), self.commands(install))

    def test_unknown_tool_raises(self):
        with self.assertRaises(si.StackInstallError):
            si.plan_install("nonsense", self.ctx())


def make_tarball(top, files, extra=None):
    """files: {relative path: (content, mode)} under a single top directory."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, (content, mode) in files.items():
            data = content.encode()
            info = tarfile.TarInfo("%s/%s" % (top, rel))
            info.size = len(data)
            info.mode = mode
            tar.addfile(info, io.BytesIO(data))
        for name, content in (extra or {}).items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class RunPlanTests(Base):
    def plan(self, steps, requires=None, **kw):
        return si.Plan(tool=kw.pop("tool", "rtk"), action="install", capability="install",
                       requires=requires if requires is not None else {"tools": {"rtk": ["install"]}},
                       steps=steps, **kw)

    def grant(self, *tools, caps=("install",)):
        si.grant(list(tools), list(caps), "t", home=self.home, env={})

    def test_dry_run_never_calls_the_runner(self):
        runner = FakeRunner()
        plan = self.plan([si._cmd(["brew", "install", "rtk"])])
        result = si.run_plan(plan, dry_run=True, ctx=self.ctx(runner=runner))
        self.assertEqual(runner.calls, [])
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["steps"][0]["status"], "planned")
        self.assertEqual(result["missing"], ["consent: rtk install"])
        self.assertFalse(result["runnable"])

    def test_nothing_runs_without_consent_even_when_not_dry_run(self):
        runner = FakeRunner()
        result = si.run_plan(self.plan([si._cmd(["brew", "install", "rtk"])]), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertEqual(runner.calls, [])
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps"][0]["status"], "skipped")

    def test_step_report_hides_both_command_streams(self):
        self.grant("rtk")
        for rc in (0, 3):
            with self.subTest(rc=rc):
                runner = FakeRunner({("brew",): (rc, "stdout-token-secret-xyz", "stderr-token-secret-xyz")})
                plan = self.plan([si._cmd(["brew", "install", "rtk"])])
                step = si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["steps"][0]
                self.assertEqual(step["rc"], rc)
                self.assertNotIn("stdout-token-secret-xyz", step["stdout"])
                self.assertNotIn("stderr-token-secret-xyz", step["stderr"])

    def test_runs_with_consent_and_records_redacted_output(self):
        self.grant("rtk")
        runner = FakeRunner({("brew",): (0, "done\n", "warn\n")})
        result = si.run_plan(self.plan([si._cmd(["brew", "install", "rtk"], timeout=77)]), dry_run=False,
                             ctx=self.ctx(runner=runner))
        self.assertTrue(result["ok"], result)
        self.assertEqual(runner.calls[0]["argv"], ["brew", "install", "rtk"])
        self.assertEqual(runner.calls[0]["timeout"], 77)
        self.assertEqual(result["steps"][0]["stdout"], "<redacted>")
        self.assertEqual(result["steps"][0]["stderr"], "<redacted>")

    def test_secret_option_names_include_pass_pwd_passphrase_creds(self):
        S = "SENTINEL-P3-7-91c2"
        for args in (["--pass", S], ["--db-pass", S], ["--pwd", S],
                     ["--passphrase", S], ["--creds", S], ["-e", "DB_PASS=" + S]):
            self.assertNotIn(S, json.dumps(si.stack_redact.mask_args(args)), args)
        for args in (["--passthrough", "b"], ["--compass", "b"], ["--patch", "d"]):
            self.assertEqual(si.stack_redact.mask_args(args), args)

    def test_context_mode_needs_licence_acceptance_as_well_as_install_consent(self):
        self.grant("context_mode")
        runner = FakeRunner()
        plan = self.plan([si._cmd(["npm", "install", "-g", "context-mode@latest"])],
                         requires={"tools": {"context_mode": ["install"]}, "licenses": ["context-mode=Elastic-2.0"]},
                         tool="context_mode")
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))
        self.assertEqual(runner.calls, [])
        self.assertIn("licence: context-mode=Elastic-2.0", result["missing"])
        si.accept_license("context-mode=Elastic-2.0", "t", home=self.home, env={})
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))
        self.assertTrue(result["ok"])
        self.assertEqual(len(runner.calls), 1)

    def test_alternatives_run_in_order_until_one_group_succeeds(self):
        self.grant("rtk")
        runner = FakeRunner({("brew", "upgrade"): (1, "", "not installed"), ("brew", "tap"): (0, "", ""),
                             ("brew", "install"): (0, "", "")})
        steps = [si._cmd(["brew", "upgrade", "rtk"], group="g", alt="upgrade"),
                 si._cmd(["brew", "tap", "rtk-ai/rtk"], group="g", alt="tap"),
                 si._cmd(["brew", "install", "rtk"], group="g", alt="tap")]
        result = si.run_plan(self.plan(steps), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertTrue(result["ok"], result)
        self.assertEqual(runner.argvs, [["brew", "upgrade", "rtk"], ["brew", "tap", "rtk-ai/rtk"], ["brew", "install", "rtk"]])

    def test_first_successful_alternative_skips_the_rest(self):
        self.grant("rtk")
        runner = FakeRunner()
        steps = [si._cmd(["a"], group="g", alt="1"), si._cmd(["b"], group="g", alt="2")]
        result = si.run_plan(self.plan(steps), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertEqual(runner.argvs, [["a"]])
        self.assertEqual([s["status"] for s in result["steps"]], ["ok", "skipped"])

    def test_all_alternatives_failing_fails_the_plan_and_stops(self):
        self.grant("rtk")
        runner = FakeRunner(default=(1, "", "boom"))
        steps = [si._cmd(["a"], group="g", alt="1"), si._cmd(["b"], group="g", alt="2"), si._cmd(["after"])]
        result = si.run_plan(self.plan(steps), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertFalse(result["ok"])
        self.assertEqual(runner.argvs, [["a"], ["b"]])
        self.assertEqual(result["steps"][-1]["status"], "skipped")

    def test_timeout_and_network_hints(self):
        self.grant("rtk")
        runner = FakeRunner({("cargo",): (124, "", "timed out after 5s")})
        result = si.run_plan(self.plan([si._cmd(["cargo", "install", "x"])]), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertIn("timed out", result["steps"][0]["hint"])
        runner = FakeRunner({("cargo",): (101, "", "fatal: unable to access 'https://github.com/rtk-ai/rtk/': CONNECT tunnel failed, response 403")})
        result = si.run_plan(self.plan([si._cmd(["cargo", "install", "x"])]), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertIn("blocked", result["steps"][0]["hint"])
        runner = FakeRunner({("npm",): (243, "", "npm error code EACCES")})
        result = si.run_plan(self.plan([si._cmd(["npm", "i", "-g", "x"])]), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertIn("prefix", result["steps"][0]["hint"])

    def test_leanctx_setup_style_verbs_are_refused_even_with_consent(self):
        self.grant("rtk", "leanctx", caps=("install", "wire"))
        for argv in (["lean-ctx", "init", "--agent", "claude"], ["lean-ctx", "setup"], ["lean-ctx", "wrap", "claude"],
                     ["/x/lean-ctx", "onboard"], ["lean-ctx", "doctor", "--fix"]):
            runner = FakeRunner()
            result = si.run_plan(self.plan([si._cmd(argv)]), dry_run=False, ctx=self.ctx(runner=runner))
            self.assertEqual(runner.calls, [], argv)
            self.assertFalse(result["ok"])
            self.assertEqual(result["steps"][0]["status"], "refused")
        for argv in (["lean-ctx", "--version"], ["lean-ctx", "config", "set", "excluded_commands", "rtk"]):
            self.assertTrue(si.run_plan(self.plan([si._cmd(argv)]), dry_run=True, ctx=self.ctx())["ok"])

    def test_pipe_to_shell_programs_are_refused(self):
        self.grant("rtk")
        for argv in (["curl", "-fsSL", "https://x/install.sh"], ["sh", "-c", "echo hi"], ["/bin/bash", "x.sh"]):
            runner = FakeRunner()
            result = si.run_plan(self.plan([si._cmd(argv)]), dry_run=False, ctx=self.ctx(runner=runner))
            self.assertEqual(runner.calls, [])
            self.assertEqual(result["steps"][0]["status"], "refused")

    def test_blocked_plans_do_not_run(self):
        runner = FakeRunner()
        plan = self.plan([si._cmd(["x"])], blocked="needs cargo")
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))
        self.assertFalse(result["ok"])
        self.assertEqual(result["blocked"], "needs cargo")
        self.assertEqual(runner.calls, [])

    def test_path_prepend_and_cwd_reach_the_runner(self):
        self.grant("rtk")
        runner = FakeRunner()
        step = si._cmd(["npm", "i"], path_prepend=["/opt/n/bin"], cwd="/work")
        si.run_plan(self.plan([step]), dry_run=False, ctx=self.ctx(runner=runner))
        self.assertTrue(runner.calls[0]["env"]["PATH"].startswith("/opt/n/bin" + os.pathsep))
        self.assertEqual(runner.calls[0]["cwd"], "/work")

    @_hostcase.needs_posix_shell
    def test_real_subprocess_runner_executes_a_fake_binary(self):
        self.grant("rtk")
        self.exe("faketool", 'printf "hello %s" "$1" > "$2"; echo "hello $1"')
        proof = self.home / "ran.txt"
        plan = self.plan([si._cmd(["faketool", "world", str(proof)])])
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx())
        self.assertTrue(result["ok"], result)
        self.assertEqual(proof.read_text(), "hello world")
        self.assertEqual(result["steps"][0]["stdout"], "<redacted>")

    @_hostcase.needs_posix_shell
    def test_real_runner_timeout_path(self):
        self.grant("rtk")
        import shutil
        self.exe("slowtool", "exec %s 30" % shutil.which("sleep"))
        result = si.run_plan(self.plan([si._cmd(["slowtool"], timeout=1)]), dry_run=False, ctx=self.ctx())
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps"][0]["rc"], 124)


class NodeProvisionTests(Base):
    TOP = "node-v24.16.1-linux-x64"
    FILES = {"bin/node": ("#!/bin/sh\necho v24.16.1\n", 0o755), "bin/npm": ("#!/bin/sh\nexit 0\n", 0o755),
             "lib/node_modules/npm/package.json": ("{}", 0o644)}

    def release(self):
        return {"version": "v24.16.1", "filename": self.TOP + ".tar.gz",
                "url": "https://nodejs.org/dist/v24.16.1/%s.tar.gz" % self.TOP,
                "sums_url": "https://nodejs.org/dist/v24.16.1/SHASUMS256.txt"}

    def fetcher(self, tarball, sha=None, log=None):
        sha = sha or hashlib.sha256(tarball).hexdigest()
        release = self.release()
        table = {release["url"]: tarball,
                 release["sums_url"]: ("%s  %s.tar.gz\n%s  other.tar.xz\n" % (sha, self.TOP, "0" * 64)).encode()}

        def fetch(url, timeout=60):
            if log is not None:
                log.append(url)
            return table[url]
        return fetch

    def test_downloads_verifies_and_extracts(self):
        dest = self.home / "node/v24.16.1"
        ctx = self.ctx(fetch=self.fetcher(make_tarball(self.TOP, self.FILES)))
        result = si.provision_node({"release": self.release(), "dest": str(dest)}, ctx)
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.access(str(dest / "bin/node"), os.X_OK))
        self.assertTrue((dest / "lib/node_modules/npm/package.json").is_file())
        self.assertEqual([p for p in os.listdir(dest.parent)], ["v24.16.1"])

    def test_checksum_mismatch_extracts_nothing(self):
        dest = self.home / "node/v24.16.1"
        ctx = self.ctx(fetch=self.fetcher(make_tarball(self.TOP, self.FILES), sha="f" * 64))
        result = si.provision_node({"release": self.release(), "dest": str(dest)}, ctx)
        self.assertFalse(result["ok"])
        self.assertIn("SHA256", result["message"])
        self.assertFalse(dest.exists())
        self.assertEqual(os.listdir(dest.parent) if dest.parent.exists() else [], [])

    def test_unsafe_tar_member_is_rejected(self):
        dest = self.home / "node/v24.16.1"
        bad = make_tarball(self.TOP, self.FILES, extra={"../escape.txt": "x"})
        ctx = self.ctx(fetch=self.fetcher(bad))
        result = si.provision_node({"release": self.release(), "dest": str(dest)}, ctx)
        self.assertFalse(result["ok"])
        self.assertFalse(dest.exists())
        self.assertFalse((self.home / "node/escape.txt").exists())

    def test_already_provisioned_is_a_no_op(self):
        dest = self.home / "node/v24.16.1"
        (dest / "bin").mkdir(parents=True)
        (dest / "bin/node").write_text("x")
        log = []
        ctx = self.ctx(fetch=self.fetcher(b"", log=log))
        result = si.provision_node({"release": self.release(), "dest": str(dest)}, ctx)
        self.assertTrue(result["ok"])
        self.assertEqual(log, [])

    def test_choose_release_filters_lts_minimum_and_platform(self):
        index = [{"version": "v26.1.0", "lts": False, "files": ["linux-x64"]},
                 {"version": "v26.0.0", "lts": "Next", "files": ["linux-x64", "osx-arm64-tar"]},
                 {"version": "v24.16.1", "lts": "Krypton", "files": ["linux-x64", "osx-arm64-tar"]},
                 {"version": "v24.15.0", "lts": "Krypton", "files": ["linux-x64", "linux-arm64"]},
                 {"version": "v22.20.0", "lts": "Jod", "files": ["linux-x64"]}]
        linux = si.choose_node_release(index, "linux", "x86_64")
        self.assertEqual(linux["version"], "v24.16.1")
        self.assertEqual(linux["filename"], "node-v24.16.1-linux-x64.tar.gz")
        self.assertEqual(linux["sums_url"], "https://nodejs.org/dist/v24.16.1/SHASUMS256.txt")
        self.assertEqual(si.choose_node_release(index, "linux", "aarch64")["version"], "v24.15.0")
        self.assertEqual(si.choose_node_release(index, "darwin", "arm64")["filename"], "node-v24.16.1-darwin-arm64.tar.gz")
        with self.assertRaises(si.StackInstallError):
            si.choose_node_release(index, "darwin", "x86_64")

    @_hostcase.needs_posix_shell
    def test_wrapper_execs_provisioned_node_on_the_bundle(self):
        entry = self.home / "pkg/cli.bundle.mjs"
        entry.parent.mkdir(parents=True)
        entry.write_text("")
        node = self.bin / "fakenode"
        node.write_text('#!/bin/sh\necho "NODE $@"\n')
        node.chmod(0o755)
        wrapper = self.home / ".local/share/optimax/bin/context-mode"
        result = si.write_wrapper({"wrapper": str(wrapper), "node": str(node), "entry": str(entry)}, self.ctx())
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.access(str(wrapper), os.X_OK))
        import subprocess
        out = subprocess.run([str(wrapper), "--version", "a b"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, "NODE %s --version a b" % entry)
        self.assertIn("optimax-wrapper entry=%s" % entry, wrapper.read_text())

    def make_package(self, bin_field, files):
        pkg = self.home / "pkg2"
        pkg.mkdir(parents=True)
        manifest = {"name": "context-mode", "version": "2.2.4"}
        if bin_field is not None:
            manifest["bin"] = bin_field
        (pkg / "package.json").write_text(json.dumps(manifest))
        for name in files:
            (pkg / name).write_text("")
        return pkg

    def wrap(self, pkg):
        node = self.bin / "fakenode"
        node.write_text('#!/bin/sh\necho "NODE $@"\n')
        node.chmod(0o755)
        wrapper = self.home / ".local/share/optimax/bin/context-mode"
        result = si.write_wrapper({"wrapper": str(wrapper), "node": str(node), "entry": str(pkg / "cli.bundle.mjs"),
                                   "package_dir": str(pkg)}, self.ctx())
        return result, wrapper

    def test_wrapper_follows_the_package_bin_field(self):
        for bin_field, files, expected in (({"context-mode": "cli.mjs"}, ["cli.mjs"], "cli.mjs"),
                                           ("./start.mjs", ["start.mjs", "cli.mjs"], "start.mjs"),
                                           ({"other": "x.mjs", "context-mode": "bin/cm.mjs"}, ["cli.mjs"], None)):
            with self.subTest(bin=bin_field):
                import shutil
                shutil.rmtree(str(self.home / "pkg2"), ignore_errors=True)
                pkg = self.make_package(bin_field, files)
                if expected is None:
                    (pkg / "bin").mkdir()
                    (pkg / "bin" / "cm.mjs").write_text("")
                    expected = "bin/cm.mjs"
                result, wrapper = self.wrap(pkg)
                self.assertTrue(result["ok"], result)
                self.assertIn("optimax-wrapper entry=%s" % (pkg / expected), wrapper.read_text())

    def test_wrapper_falls_back_to_cli_mjs_then_bundle(self):
        import shutil
        for files, expected in ((["cli.mjs"], "cli.mjs"), (["cli.bundle.mjs"], "cli.bundle.mjs")):
            shutil.rmtree(str(self.home / "pkg2"), ignore_errors=True)
            pkg = self.make_package(None, files)
            result, wrapper = self.wrap(pkg)
            self.assertTrue(result["ok"], result)
            self.assertIn("entry=%s" % (pkg / expected), wrapper.read_text())
        shutil.rmtree(str(self.home / "pkg2"), ignore_errors=True)
        pkg = self.make_package(None, [])
        self.assertFalse(self.wrap(pkg)[0]["ok"])

    def test_wrapper_refuses_when_bundle_missing(self):
        result = si.write_wrapper({"wrapper": str(self.home / "w"), "node": "/n", "entry": str(self.home / "missing.mjs")}, self.ctx())
        self.assertFalse(result["ok"])
        self.assertIn("missing.mjs", result["message"])
        self.assertFalse((self.home / "w").exists())


class VerifyToolTests(Base):
    def test_records_version_and_path(self):
        exe = self.exe("graphify", 'echo "graphify 0.9.123"')
        self.exe("graphify-mcp")
        result = si.verify_tool({"tool": "graphify", "also": ["graphify-mcp"]}, self.ctx())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["version"], "0.9.123")
        self.assertEqual(result["path"], str(exe))

    def test_missing_companion_executable_fails(self):
        self.exe("graphify", 'echo "graphify 0.9.123"')
        result = si.verify_tool({"tool": "graphify", "also": ["graphify-mcp"]}, self.ctx())
        self.assertFalse(result["ok"])
        self.assertIn("graphify-mcp", result["message"])

    def test_rtk_must_be_rtk_ai(self):
        self.exe("rtk", 'if [ "$1" = gain ]; then exit 2; fi; echo "rtk 0.4.2"')
        result = si.verify_tool({"tool": "rtk"}, self.ctx())
        self.assertFalse(result["ok"])
        self.assertIn("rtk-ai", result["message"])
        self.exe("rtk", 'echo "rtk 1.3.0"')
        self.assertEqual(si.verify_tool({"tool": "rtk"}, self.ctx())["version"], "1.3.0")

    def test_found_in_user_bin_dir_off_path(self):
        cargo_bin = self.home / ".cargo/bin"
        self.exe("lean-ctx", 'echo "lean-ctx 3.12.9"', directory=cargo_bin)
        result = si.verify_tool({"tool": "leanctx"}, self.ctx())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["version"], "3.12.9")

    @_hostcase.needs_posix_shell
    def test_explicit_command_for_context_mode_wrapper(self):
        pkg = self.home / "node/lib/node_modules/context-mode"
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": "context-mode", "version": "2.2.4"}))
        (pkg / "cli.bundle.mjs").write_text("")
        wrapper = self.home / "bin/context-mode"
        wrapper.parent.mkdir()
        wrapper.write_text("#!/bin/sh\n# optimax-wrapper entry=%s\nexit 0\n" % (pkg / "cli.bundle.mjs"))
        wrapper.chmod(0o755)
        result = si.verify_tool({"tool": "context_mode", "command": str(wrapper)}, self.ctx())
        self.assertEqual(result["version"], "2.2.4")

    @_hostcase.posix_only('POSIX permission bits')
    def test_run_plan_surfaces_version_and_record_install_persists_it(self):
        self.exe("rtk", 'echo "rtk 1.3.0"')
        si.grant(["rtk"], ["install"], "t", home=self.home, env={})
        plan = si.Plan(tool="rtk", action="install", capability="install", requires={"tools": {"rtk": ["install"]}},
                       steps=[si._verify("rtk")], resolved={"tag": "v1.3.0"})
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx())
        self.assertEqual(result["version"], "1.3.0")
        si.record_install(result, self.ctx())
        data = json.loads((self.home / ".optimax/stack/installs.json").read_text())
        self.assertEqual(data["tools"]["rtk"]["version"], "1.3.0")
        self.assertEqual(data["tools"]["rtk"]["resolved"], {"tag": "v1.3.0"})
        self.assertEqual(stat.S_IMODE((self.home / ".optimax/stack/installs.json").stat().st_mode), 0o600)


class PostInstallTests(Base):
    def argvs(self, plan):
        return [s.argv for s in plan.steps if s.kind == "command"]

    def test_graphify_agentmemory_commands_per_platform(self):
        self.exe("graphify"); self.exe("agentmemory")
        g = si.post_install_plan("graphify", ("claude", "codex"), self.ctx())
        self.assertEqual(self.argvs(g), [[str(self.bin / "graphify"), "install"],
                                         [str(self.bin / "graphify"), "install", "--platform", "codex"]])
        self.assertEqual(g.requires["tools"], {"graphify": ["wire"]})
        a = si.post_install_plan("agentmemory", ("claude", "codex"), self.ctx())
        self.assertEqual(self.argvs(a), [[str(self.bin / "agentmemory"), "connect", "claude-code"],
                                         [str(self.bin / "agentmemory"), "connect", "codex", "--with-hooks"]])
        only_claude = si.post_install_plan("agentmemory", ("claude",), self.ctx())
        self.assertEqual(len(self.argvs(only_claude)), 1)

    def test_rtk_init_is_optional_and_leanctx_context_mode_have_none(self):
        self.assertEqual(self.argvs(si.post_install_plan("rtk", ("claude", "codex"), self.ctx())), [])
        plan = si.post_install_plan("rtk", ("claude", "codex"), self.ctx(), rtk_init=True)
        # `rtk init -g --codex` also writes RTK.md and an AGENTS.md reference: Optimax never runs it
        self.assertEqual([a[1:] for a in self.argvs(plan)], [["init", "-g", "--auto-patch"]])
        self.assertTrue(any("AGENTS.md" in n for n in plan.notes))
        self.assertEqual(self.argvs(si.post_install_plan("leanctx", ("claude", "codex"), self.ctx())), [])

    def test_context_mode_codex_setup_command_only_for_codex(self):
        self.exe("context-mode")
        both = si.post_install_plan("context_mode", ("claude", "codex"), self.ctx(commands={"context_mode": str(self.bin / "context-mode")}))
        self.assertEqual([a[1:] for a in self.argvs(both)], [["setup", "--agents", "codex", "--yes", "--no-input"]])
        self.assertEqual(both.requires["tools"], {"context_mode": ["wire"]})
        self.assertEqual(self.argvs(si.post_install_plan("context_mode", ("claude",), self.ctx())), [])

    def test_rtk_init_codex_is_refused_even_when_planned_by_hand(self):
        plan = si.Plan(tool="rtk", action="wire", capability="wire", requires={})
        plan.steps.append(si.Step(kind="command", argv=["rtk", "init", "-g", "--codex"]))
        runner = FakeRunner()
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))
        self.assertFalse(result["ok"])
        self.assertEqual(runner.calls, [])
        self.assertIn("AGENTS.md", json.dumps(result["steps"]))

    def test_wire_consent_gates_execution(self):
        self.exe("graphify")
        plan = si.post_install_plan("graphify", ("claude",), self.ctx())
        runner = FakeRunner()
        self.assertFalse(si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["runnable"])
        self.assertEqual(runner.calls, [])
        si.grant(["graphify"], ["install"], "t", home=self.home, env={})  # install consent is not wire consent
        self.assertEqual(si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["ok"], False)
        si.grant(["graphify"], ["wire"], "t", home=self.home, env={})
        self.assertTrue(si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["ok"])
        self.assertEqual(len(runner.calls), 1)


class ServiceTests(Base):
    def setUp(self):
        super().setUp()
        _hostcase.require_symlinks(self)
        self.prefix = Path(self.tmp.name) / "opt/homebrew"
        cellar = self.prefix / "Cellar/node/22.1.0/bin"
        cellar.mkdir(parents=True)
        self.exe("node", "exit 0", directory=cellar)
        (self.prefix / "bin").mkdir()
        (self.prefix / "bin/node").symlink_to(cellar / "node")
        self.cellar_bin = cellar
        lib = self.prefix / "lib/node_modules/@agentmemory/agentmemory/dist"
        lib.mkdir(parents=True)
        (lib / "cli.mjs").write_text("#!/usr/bin/env node\n")
        (lib / "cli.mjs").chmod(0o755)
        (self.prefix / "bin/agentmemory").symlink_to(lib / "cli.mjs")
        self.exe("launchctl")
        self.env = {"PATH": os.pathsep.join([str(cellar), str(self.prefix / "bin"), str(self.bin)])}

    def steps(self, plan, action=None):
        return [s for s in plan.steps if (action is None or s.action == action)]

    def test_launchd_plist_uses_stable_non_cellar_node(self):
        plan = si.plan_service(self.ctx(platform="darwin", uid=501))
        self.assertIsNone(plan.blocked, plan.blocked)
        self.assertEqual(plan.requires["opt_ins"], ["service"])
        write = self.steps(plan, "write_file")[0]
        self.assertEqual(write.params["path"], str(self.home / "Library/LaunchAgents/com.agentmemory.server.plist"))
        self.assertNotIn("Cellar", write.params["content"])
        data = plistlib.loads(write.params["content"].encode())
        self.assertEqual(data["Label"], "com.agentmemory.server")
        self.assertEqual(data["ProgramArguments"][0], str(self.prefix / "bin/node"))
        self.assertTrue(data["ProgramArguments"][1].endswith("agentmemory/dist/cli.mjs"))
        self.assertTrue(data["RunAtLoad"] and data["KeepAlive"])
        self.assertEqual(data["StandardOutPath"], str(self.home / ".agentmemory/server.log"))
        argvs = [s.argv for s in plan.steps if s.kind == "command"]
        plist = write.params["path"]
        launchctl = str(self.bin / "launchctl")
        self.assertIn([launchctl, "bootstrap", "gui/501", plist], argvs)
        self.assertIn([launchctl, "load", "-w", plist], argvs)
        self.assertIn([launchctl, "kickstart", "-k", "gui/501/com.agentmemory.server"], argvs)
        self.assertEqual(plan.steps[-1].action, "wait_health")

    def test_windows_service_unwraps_cmd_shim_to_its_js_entry(self):
        # On Windows npm puts agentmemory .cmd/.ps1 shims in the bin dir; node cannot parse a batch
        # shim, so plan_service must resolve the shim to the package JS entry (package.json bin -> dist/cli.mjs).
        win_bin = Path(self.tmp.name) / "winbin"
        win_bin.mkdir()
        for name in ("node.EXE", "agentmemory.CMD", "agentmemory.PS1"):
            path = win_bin / name
            path.write_text("fake windows launcher\n")
            path.chmod(0o755)
        pkg = win_bin / "node_modules" / "@agentmemory" / "agentmemory"
        (pkg / "dist").mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"bin": {"agentmemory": "dist/cli.mjs"}}))
        (pkg / "dist" / "cli.mjs").write_text("// agentmemory js entry\n")
        (pkg / "dist" / "cli.mjs").chmod(0o755)
        env = {"PATH": str(win_bin), "PATHEXT": ".EXE;.CMD;.PS1"}
        with mock.patch.object(si.rt, "_windows_host", return_value=True), \
                mock.patch.dict(os.environ, {"PATHEXT": ".EXE;.CMD;.PS1"}):
            plan = si.plan_service(self.ctx(platform="win32", env=env))
        self.assertIsNone(plan.blocked, plan.blocked)
        spawn = self.steps(plan, "spawn_background")[0]
        self.assertTrue(spawn.params["argv"][1].lower().endswith("cli.mjs"), spawn.params["argv"])

    def test_windows_service_blocks_when_cmd_shim_cannot_be_resolved(self):
        win_bin = Path(self.tmp.name) / "winbin-unresolved"
        win_bin.mkdir()
        for name in ("node.EXE", "agentmemory.CMD"):
            path = win_bin / name
            path.write_text("fake windows launcher without a package\n")
            path.chmod(0o755)
        env = {"PATH": str(win_bin), "PATHEXT": ".EXE;.CMD"}
        with mock.patch.object(si.rt, "_windows_host", return_value=True), \
                mock.patch.dict(os.environ, {"PATHEXT": ".EXE;.CMD"}):
            plan = si.plan_service(self.ctx(platform="win32", env=env))
        self.assertIsNotNone(plan.blocked, plan.blocked)
        self.assertIn("agentmemory", plan.blocked)
        self.assertEqual(self.steps(plan, "spawn_background"), [])

    def test_launchd_service_is_not_restarted_when_plist_unchanged_and_healthy(self):
        first = si.plan_service(self.ctx(platform="darwin", uid=501))
        write = self.steps(first, "write_file")[0]
        Path(write.params["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(write.params["path"]).write_text(write.params["content"])
        healthy = self.ctx(platform="darwin", uid=501, opener=lambda u, t: (200, '{"status":"ok"}'))
        plan = si.plan_service(healthy)
        self.assertEqual([s.action for s in plan.steps], ["wait_health"])
        self.assertTrue(any("not restarted" in n for n in plan.notes))
        down = si.plan_service(self.ctx(platform="darwin", uid=501, opener=lambda u, t: (503, "{}")))
        self.assertIn([str(self.bin / "launchctl"), "kickstart", "-k", "gui/501/com.agentmemory.server"],
                      [s.argv for s in down.steps if s.kind == "command"])

    def test_launchd_steps_use_absolute_launchctl_and_block_without_one(self):
        plan = si.plan_service(self.ctx(platform="darwin", uid=501))
        self.assertIsNone(plan.blocked, plan.blocked)
        argvs = [s.argv for s in plan.steps if s.kind == "command"]
        self.assertTrue(argvs)
        for argv in argvs:
            self.assertEqual(argv[0], str(self.bin / "launchctl"))
        no_launchctl = {"PATH": os.pathsep.join([str(self.cellar_bin), str(self.prefix / "bin")])}
        blocked = si.plan_service(self.ctx(platform="darwin", uid=501, env=no_launchctl))
        self.assertIn("launchctl", blocked.blocked or "")

    def test_launchd_service_restarts_when_plist_changes_even_if_healthy(self):
        first = si.plan_service(self.ctx(platform="darwin", uid=501))
        path = Path(self.steps(first, "write_file")[0].params["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<plist>old</plist>")
        plan = si.plan_service(self.ctx(platform="darwin", uid=501, opener=lambda u, t: (200, '{"status":"ok"}')))
        self.assertTrue(self.steps(plan, "write_file"))
        self.assertIn("launchd", [s.group for s in plan.steps if s.kind == "command"])
        self.assert_rejected_service_replacement_restores_backup()

    def test_systemd_service_is_not_restarted_when_unit_unchanged_and_healthy(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        first = si.plan_service(self.ctx(platform="linux", runner=runner))
        write = self.steps(first, "write_file")[0]
        Path(write.params["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(write.params["path"]).write_text(write.params["content"])
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, opener=lambda u, t: (200, "{}")))
        self.assertEqual([s.action for s in plan.steps], ["wait_health"])

    def test_cl034_systemd_changed_unit_is_restarted_even_when_the_server_is_healthy(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        unit = self.home / ".config/systemd/user/agentmemory.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("[Service]\nExecStart=/old/node /old/agentmemory\n")
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, opener=lambda u, t: (200, "{}")))
        argvs = [s.argv for s in plan.steps if s.kind == "command"]
        self.assertIn([str(self.bin / "systemctl"), "--user", "restart", "agentmemory.service"], argvs)
        self.assertLess(argvs.index([str(self.bin / "systemctl"), "--user", "daemon-reload"]),
                        argvs.index([str(self.bin / "systemctl"), "--user", "restart", "agentmemory.service"]))

    def test_cl034_systemd_unchanged_unit_with_an_unhealthy_server_is_restarted(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        first = si.plan_service(self.ctx(platform="linux", runner=runner))
        write = self.steps(first, "write_file")[0]
        Path(write.params["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(write.params["path"]).write_text(write.params["content"])
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, opener=lambda u, t: (503, "{}")))
        argvs = [s.argv for s in plan.steps if s.kind == "command"]
        self.assertIn([str(self.bin / "systemctl"), "--user", "restart", "agentmemory.service"], argvs)

    def test_cl034_systemd_unchanged_healthy_unit_is_left_running(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        first = si.plan_service(self.ctx(platform="linux", runner=runner))
        write = self.steps(first, "write_file")[0]
        Path(write.params["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(write.params["path"]).write_text(write.params["content"])
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, opener=lambda u, t: (200, "{}")))
        self.assertEqual([s for s in plan.steps if s.kind == "command"], [])

    def test_systemd_user_unit_when_available(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        plan = si.plan_service(self.ctx(platform="linux", runner=runner))
        write = self.steps(plan, "write_file")[0]
        self.assertEqual(write.params["path"], str(self.home / ".config/systemd/user/agentmemory.service"))
        self.assertIn("ExecStart=%s " % (self.prefix / "bin/node"), write.params["content"])
        self.assertIn("Restart=on-failure", write.params["content"])
        argvs = [s.argv for s in plan.steps if s.kind == "command"]
        self.assertEqual(argvs, [[str(self.bin / "systemctl"), "--user", "daemon-reload"],
                                 [str(self.bin / "systemctl"), "--user", "enable", "--now", "agentmemory.service"],
                                 [str(self.bin / "systemctl"), "--user", "restart", "agentmemory.service"]])

    def test_nohup_fallback_with_pidfile_and_log(self):
        runner = FakeRunner(default=(1, "", "no systemd"))
        plan = si.plan_service(self.ctx(platform="linux", runner=runner))
        spawn = self.steps(plan, "spawn_background")[0]
        self.assertEqual(spawn.params["pidfile"], str(self.home / ".optimax/stack/agentmemory.pid"))
        self.assertEqual(spawn.params["log"], str(self.home / ".agentmemory/server.log"))
        self.assertEqual(spawn.params["argv"][0], str(self.prefix / "bin/node"))

    def test_failed_reload_of_an_unchanged_service_file_still_attempts_recovery(self):
        self.exe("systemctl")
        si.opt_in(["service"], "fixture", home=self.home, env=self.env)
        for platform in ("darwin", "linux"):
            with self.subTest(platform=platform):
                first = si.plan_service(self.ctx(platform=platform, uid=501, runner=FakeRunner()))
                write = self.steps(first, "write_file")[0]
                path = Path(write.params["path"])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(write.params["content"])  # identical content: write_file is a no-op
                seen = []
                failing = ("bootstrap", "load", "restart")

                def runner(argv, **kwargs):
                    action = argv[1] if platform == "darwin" else argv[2]
                    seen.append(action)
                    return (1, "", "rejected") if action in failing else (0, "", "")

                ctx = self.ctx(platform=platform, uid=501, runner=runner, opener=lambda u, t: (503, "{}"))
                result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
                self.assertFalse(result["ok"], result)
                first_fail = min(i for i, a in enumerate(seen) if a in failing)
                tail = seen[first_fail + 1:]  # recovery is itself a reload attempt, so it may fail too
                self.assertTrue(any(a in ("bootout", "daemon-reload") for a in tail),
                                "no recovery attempt after the failure: %s" % seen)
                self.assertTrue(path.exists())

    def test_pid_alive_never_signals_the_process_on_windows(self):
        with mock.patch.object(si.sys, "platform", "win32"), \
                mock.patch.object(si.os, "kill", side_effect=AssertionError("os.kill would terminate on Windows")), \
                mock.patch.object(si, "_windows_pid_alive", return_value=True, create=True):
            self.assertTrue(si._pid_alive(4242))

    def assert_rejected_service_replacement_restores_backup(self):
        self.exe("systemctl")
        si.opt_in(["service"], "fixture", home=self.home, env=self.env)
        for platform in ("darwin", "linux"):
            with self.subTest(platform=platform):
                path = self.home / ("Library/LaunchAgents/com.agentmemory.server.plist" if platform == "darwin"
                                    else ".config/systemd/user/agentmemory.service")
                path.parent.mkdir(parents=True, exist_ok=True)
                original = (plistlib.dumps({"Label": si.SERVICE_LABEL, "ProgramArguments": ["/old/agentmemory"]})
                            .replace(b"\n", b"\r\n") if platform == "darwin" else
                            b"# customized\r\n[Service]\r\nExecStart=/old/node /old/agentmemory\r\n")
                path.write_bytes(original)
                attempted, recovered = [], []

                def runner(argv, **kwargs):
                    if argv[1:3] == ["--user", "daemon-reload"] and path.read_bytes() == original:
                        recovered.append("daemon-reload")
                    action = argv[1] if platform == "darwin" else argv[2]
                    if action in ("bootstrap", "load", "restart"):
                        if path.read_bytes() == original:
                            recovered.append(action)
                        else:
                            attempted.append(action)
                            return 1, "", "manager rejected replacement"
                    return 0, "", ""

                ctx = self.ctx(platform=platform, uid=501, runner=runner, opener=lambda u, t: (200, "{}"))
                result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
                self.assertFalse(result["ok"], result)
                self.assertTrue(attempted)
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(recovered, ["bootstrap"] if platform == "darwin" else ["daemon-reload", "restart"])
                backups = ctx.stack_home / "backups"
                self.assertTrue(any(p.read_bytes() == original for p in backups.rglob(path.name)))

    def test_service_requires_opt_in_and_starts_with_health_check(self):
        spawned = []
        health = iter([(503, "{}"), (503, "{}"), (200, '{"status":"ok"}')])
        sleeps = []
        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "")),
                       spawn=lambda argv, env, log, cwd=None: spawned.append((argv, log)) or 4242,
                       opener=lambda url, timeout: next(health) if url.endswith("/agentmemory/livez") else (503, "{}"),
                       sleep=sleeps.append)
        plan = si.plan_service(ctx)
        denied = si.run_plan(plan, dry_run=False, ctx=ctx)
        self.assertFalse(denied["runnable"])
        self.assertEqual(spawned, [])
        si.opt_in(["service"], "t", home=self.home, env={})
        result = si.run_plan(plan, dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(spawned), 1)
        self.assertEqual((self.home / ".optimax/stack/agentmemory.pid").read_text().strip(), "4242")
        self.assertEqual(len(sleeps), 2)

    def test_running_pid_is_not_spawned_twice(self):
        si.opt_in(["service"], "t", home=self.home, env={})
        pidfile = self.home / ".optimax/stack/agentmemory.pid"
        pidfile.parent.mkdir(parents=True, exist_ok=True)
        pidfile.write_text("777\n")
        spawned = []
        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "")), pid_alive=lambda pid: True,
                       spawn=lambda *a, **k: spawned.append(a) or 1, opener=lambda u, t: (200, "{}"))
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)
        self.assertEqual(spawned, [])

    def test_health_never_ok_fails_after_deadline(self):
        si.opt_in(["service"], "t", home=self.home, env={})
        now = [0.0]
        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "")), spawn=lambda *a, **k: 5,
                       opener=lambda u, t: (503, "{}"), sleep=lambda s: now.__setitem__(0, now[0] + s),
                       clock=lambda: now[0])
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertFalse(result["ok"])
        self.assertIn("health", result["steps"][-1]["message"])

    def test_service_wait_is_satisfied_by_livez_when_health_wants_a_secret(self):
        si.opt_in(["service"], "t", home=self.home, env={})
        now = [0.0]

        def opener(url, timeout):
            if url.endswith("/agentmemory/livez"):
                return 200, '{"status":"ok"}'
            return 401, '{"error":"unauthorized"}'

        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "")), spawn=lambda *a, **k: 5,
                       opener=opener, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)

    def test_launchd_job_gets_a_configured_worker_bin_dir(self):
        env = {"PATH": self.env["PATH"], "AGENTMEMORY_WORKER_BIN_DIR": "/opt/am/workers"}
        plan = si.plan_service(self.ctx(platform="darwin", uid=501, env=env))
        data = plistlib.loads(self.steps(plan, "write_file")[0].params["content"].encode())
        self.assertEqual(data["EnvironmentVariables"]["AGENTMEMORY_WORKER_BIN_DIR"], "/opt/am/workers")
        self.assertIn("PATH", data["EnvironmentVariables"])

    def test_systemd_unit_gets_a_configured_worker_bin_dir(self):
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        env = {"PATH": self.env["PATH"], "AGENTMEMORY_WORKER_BIN_DIR": "/opt/am/workers"}
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, env=env))
        content = self.steps(plan, "write_file")[0].params["content"]
        self.assertIn('Environment="AGENTMEMORY_WORKER_BIN_DIR=/opt/am/workers"', content)

    def test_systemd_unit_quotes_and_escapes_the_path_environment(self):
        spaced = Path(self.tmp.name) / "node 100%" / "bin"
        self.exe("node", directory=spaced)
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        env = {"PATH": os.pathsep.join([str(spaced), str(self.prefix / "bin"), str(self.bin)])}
        plan = si.plan_service(self.ctx(platform="linux", runner=runner, env=env))
        content = self.steps(plan, "write_file")[0].params["content"]
        lines = [ln for ln in content.splitlines() if ln.startswith("Environment=")]
        self.assertEqual(len(lines), 1, content)
        self.assertTrue(lines[0].startswith('Environment="PATH='), lines[0])
        self.assertTrue(lines[0].endswith('"'), lines[0])
        self.assertIn("node 100%%", lines[0])
        self.assertNotIn("100% ", content.replace("100%%", ""))
        exec_line = next(ln for ln in content.splitlines() if ln.startswith("ExecStart="))
        self.assertIn('"%s/node"' % str(spaced).replace("%", "%%"), exec_line)

    def test_nohup_start_passes_a_configured_worker_bin_dir_to_the_process(self):
        si.opt_in(["service"], "t", home=self.home, env={})
        configured = dict(self.env, AGENTMEMORY_WORKER_BIN_DIR="/opt/am/workers")
        spawned = []
        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "no systemd")), env=configured,
                       spawn=lambda argv, env, log, cwd=None: spawned.append(env) or 4242,
                       opener=lambda url, timeout: (200, '{"status":"ok"}'))
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)
        self.assertEqual(spawned[0]["AGENTMEMORY_WORKER_BIN_DIR"], "/opt/am/workers")

    def test_nohup_start_passes_the_auto_detected_workers_dir_to_the_process(self):
        workers = self.home / ".agentmemory" / "workers"
        self.exe("state", directory=workers)
        self.exe("http", directory=workers)
        si.opt_in(["service"], "t", home=self.home, env={})
        spawned = []
        ctx = self.ctx(platform="linux", runner=FakeRunner(default=(1, "", "no systemd")),
                       spawn=lambda argv, env, log, cwd=None: spawned.append(env) or 4242,
                       opener=lambda url, timeout: (200, '{"status":"ok"}'))
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)
        self.assertEqual(spawned[0]["AGENTMEMORY_WORKER_BIN_DIR"], str(workers))

    def test_a_workers_dir_without_both_binaries_is_not_passed_through(self):
        self.exe("state", directory=self.home / ".agentmemory" / "workers")
        plan = si.plan_service(self.ctx(platform="darwin", uid=501))
        data = plistlib.loads(self.steps(plan, "write_file")[0].params["content"].encode())
        self.assertNotIn("AGENTMEMORY_WORKER_BIN_DIR", data["EnvironmentVariables"])

    def test_write_file_action_creates_unit_file(self):
        si.opt_in(["service"], "t", home=self.home, env={})
        self.exe("systemctl")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "", "")})
        ctx = self.ctx(platform="linux", runner=runner, opener=lambda u, t: (200, "{}"))
        result = si.run_plan(si.plan_service(ctx), dry_run=False, ctx=ctx)
        self.assertTrue(result["ok"], result)
        unit = self.home / ".config/systemd/user/agentmemory.service"
        self.assertIn("[Service]", unit.read_text())
        self.assertIn([str(self.bin / "systemctl"), "--user", "enable", "--now", "agentmemory.service"], runner.argvs)

    def test_blocked_without_node_or_agentmemory(self):
        ctx = self.ctx(env={"PATH": str(self.bin)})
        self.assertIn("agentmemory", si.plan_service(ctx).blocked)


class AgentmemoryEnvTests(Base):
    BLOCK = ("# === optimax context-stack managed block ===\nAGENTMEMORY_INJECT_CONTEXT=true\n"
             "AGENTMEMORY_AUTO_COMPRESS=false\nCONSOLIDATION_ENABLED=false\n"
             "# === end optimax context-stack managed block ===\n")
    OLD_BLOCK = ("# === optimax five-tool managed block ===\nAGENTMEMORY_INJECT_CONTEXT=true\n"
                 "AGENTMEMORY_AUTO_COMPRESS=false\nCONSOLIDATION_ENABLED=false\n"
                 "# === end optimax five-tool managed block ===\n")

    def env_file(self):
        return self.home / ".agentmemory/.env"

    def write_env(self, text):
        self.env_file().parent.mkdir(parents=True, exist_ok=True)
        self.env_file().write_text(text)

    @_hostcase.posix_only('POSIX permission bits')
    def test_creates_block_private_file(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual(result["action"], "create")
        self.assertEqual(self.env_file().read_text(), self.BLOCK)
        self.assertEqual(stat.S_IMODE(self.env_file().stat().st_mode), 0o600)
        self.assertNotIn("EXPORT_ROOT", self.env_file().read_text())

    def test_stray_begin_line_keeps_user_keys_over_two_runs(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.write_env("# === optimax context-stack managed block ===\n"
                       "AGENTMEMORY_AUTO_COMPRESS=true\nAGENTMEMORY_LLM_PROVIDER=openai\n")
        for _ in range(2):
            si.apply_agentmemory_env(self.ctx())
            text = self.env_file().read_text()
            self.assertIn("AGENTMEMORY_AUTO_COMPRESS=true", text)
            self.assertIn("AGENTMEMORY_LLM_PROVIDER=openai", text)

    def test_wire_consent_required(self):
        result = si.apply_agentmemory_env(self.ctx())
        self.assertFalse(result["written"])
        self.assertEqual(result["missing"], ["consent: agentmemory wire"])
        self.assertFalse(self.env_file().exists())

    def test_appends_preserving_user_lines_with_backup(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.write_env("OPENAI_API_KEY=abc\nFOO=bar")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "append")
        text = self.env_file().read_text()
        self.assertTrue(text.startswith("OPENAI_API_KEY=abc\nFOO=bar\n"))
        self.assertTrue(text.endswith(self.BLOCK))
        self.assertEqual((self.home / ".agentmemory/.env.bak").read_text(), "OPENAI_API_KEY=abc\nFOO=bar")

    def test_idempotent_and_replaces_own_block_in_place(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.write_env("A=1\n" + self.BLOCK.replace("AUTO_COMPRESS=false", "AUTO_COMPRESS=true") + "B=2\n")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "replace")
        self.assertEqual(self.env_file().read_text(), "A=1\n" + self.BLOCK + "B=2\n")
        self.assertEqual(si.apply_agentmemory_env(self.ctx())["action"], "unchanged")

    def test_new_marker_is_written_on_create_and_append(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "create")
        self.assertIn("# === optimax context-stack managed block ===", self.env_file().read_text())
        self.env_file().unlink()
        self.write_env("FOO=bar\n")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "append")
        self.assertIn("# === optimax context-stack managed block ===", self.env_file().read_text())

    def test_old_marker_block_is_rewritten_in_place_then_unchanged(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.write_env("A=1\n" + self.OLD_BLOCK + "B=2\n")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual(result["action"], "replace")
        self.assertEqual(self.env_file().read_text(), "A=1\n" + self.BLOCK + "B=2\n")
        again = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(again["action"], "unchanged")
        self.assertFalse(again["written"])

    def test_foreign_block_setting_desired_keys_is_never_touched_and_differences_reported(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        for marker in ("other-tool", "another-tool"):
            text = ("X=1\n# === %s managed block ===\nAGENTMEMORY_INJECT_CONTEXT=true\n"
                    "AGENTMEMORY_AUTO_COMPRESS=true\nOBSIDIAN_AUTO_EXPORT=true\n# === end %s managed block ===\n"
                    % (marker, marker))
            self.write_env(text)
            result = si.apply_agentmemory_env(self.ctx())
            self.assertFalse(result["written"])
            self.assertEqual(result["action"], "skip-existing")
            self.assertEqual(self.env_file().read_text(), text)
            keys = {d["key"]: d for d in result["differing"]}
            self.assertEqual(keys["AGENTMEMORY_AUTO_COMPRESS"], {"key": "AGENTMEMORY_AUTO_COMPRESS", "existing": "true", "desired": "false"})
            self.assertEqual(keys["CONSOLIDATION_ENABLED"]["existing"], None)
            self.assertNotIn("AGENTMEMORY_INJECT_CONTEXT", keys)

    def test_foreign_block_not_setting_desired_keys_is_ignored(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        foreign = ("# === other-tool managed block ===\nOBSIDIAN_AUTO_EXPORT=true\n"
                   "# === end other-tool managed block ===\n")
        self.write_env(foreign)
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual(result["action"], "append")
        self.assertEqual(result["differing"], [])
        self.assertEqual(self.env_file().read_text(), foreign + self.BLOCK)

    def test_user_values_outside_a_block_win_and_are_reported(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.write_env("AGENTMEMORY_AUTO_COMPRESS=true\n")
        result = si.apply_agentmemory_env(self.ctx())
        text = self.env_file().read_text()
        self.assertEqual(text.count("AGENTMEMORY_AUTO_COMPRESS"), 1)
        self.assertEqual(result["kept_user_values"], ["AGENTMEMORY_AUTO_COMPRESS"])

    def test_dry_run_plans_without_writing(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        result = si.apply_agentmemory_env(self.ctx(), dry_run=True)
        self.assertFalse(result["written"])
        self.assertEqual(result["action"], "create")
        self.assertFalse(self.env_file().exists())


GITIGNORE_BLOCK = (
    "# === agentmemory managed block ===\n# Most contents are gitignored, specific files committed\n"
    ".agentmemory/*\n!.agentmemory/memory/\n!.agentmemory/memory/**\n!.agentmemory/snapshots/\n"
    "!.agentmemory/snapshots/**\n!.agentmemory/profile.md\n# === end agentmemory managed block ===\n")


class BatchThreeInstallTests(Base):
    def test_symlink_backup_mode_checks_accept_windows_chmod_semantics(self):
        actual_windows = _hostcase.is_windows()
        with mock.patch.object(_hostcase, "is_windows", return_value=True), \
                mock.patch.object(stat, "S_IMODE", return_value=0o666):
            result = unittest.TestResult()
            self.__class__("test_cl024_a_symlinked_env_backup_is_replaced_not_followed").run(result)
            self.assertEqual(result.errors, [])
            self.assertEqual(result.failures, [])
            if not actual_windows:
                self.assertEqual(result.skipped, [])

    """P4b-R1-06, -09 and -12 (ladder rung 1 pass 1)."""
    BLOCK = AgentmemoryEnvTests.BLOCK
    OLD_BLOCK = AgentmemoryEnvTests.OLD_BLOCK

    def env_file(self):
        return self.home / ".agentmemory/.env"

    def put_bytes(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_p4b_r1_06_two_managed_blocks_are_collapsed_into_one(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        stale = self.BLOCK.replace("AUTO_COMPRESS=false", "AUTO_COMPRESS=true")
        self.put_bytes(self.env_file(), ("A=1\n" + stale + "B=2\n" + self.OLD_BLOCK.replace("false", "true") + "C=3\n").encode())
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual(self.env_file().read_text(), "A=1\n" + self.BLOCK + "B=2\nC=3\n")
        self.assertEqual(si.apply_agentmemory_env(self.ctx())["action"], "unchanged")

    def test_p4b_r1_06_a_second_identical_block_is_removed_too(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.put_bytes(self.env_file(), (self.BLOCK + "B=2\n" + self.BLOCK).encode())
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "replace")
        self.assertEqual(self.env_file().read_text(), self.BLOCK + "B=2\n")

    def test_p4b_r1_09_a_crlf_env_file_stays_crlf_when_the_block_is_replaced(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        old = ("A=1\n" + self.OLD_BLOCK + "B=2\n").replace("\n", "\r\n")
        self.put_bytes(self.env_file(), old.encode())
        si.apply_agentmemory_env(self.ctx())
        data = self.env_file().read_bytes()
        self.assertEqual(data, ("A=1\n" + self.BLOCK + "B=2\n").replace("\n", "\r\n").encode())

    def test_bom_first_legacy_env_block_is_replaced_in_place_and_idempotent(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        old = "\r\n".join((self.OLD_BLOCK.splitlines()[0], "AGENTMEMORY_INJECT_CONTEXT=false",
                           self.OLD_BLOCK.splitlines()[-1], "USER_VALUE=mine", ""))
        self.put_bytes(self.env_file(), ("\ufeff" + old).encode("utf-8"))
        expected = "\ufeff" + (self.BLOCK + "USER_VALUE=mine\n").replace("\n", "\r\n")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertEqual(result["action"], "replace")
        self.assertEqual(self.env_file().read_bytes(), expected.encode("utf-8"))
        self.assertEqual(si.plan_agentmemory_env(self.ctx())["action"], "unchanged")

    def test_p4b_r1_09_a_crlf_env_file_stays_crlf_when_the_block_is_appended(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.put_bytes(self.env_file(), b"A=1\r\nB=2")
        si.apply_agentmemory_env(self.ctx())
        data = self.env_file().read_bytes()
        self.assertEqual(data, ("A=1\nB=2\n" + self.BLOCK).replace("\n", "\r\n").encode())

    def test_p4b_r1_09_a_crlf_gitignore_stays_crlf(self):
        project = Path(self.tmp.name) / "project"
        project.mkdir()
        si.grant_project_root(project, "t", home=self.home, env={})
        crlf = GITIGNORE_BLOCK.replace("\n", "\r\n")
        old = GITIGNORE_BLOCK.replace("!.agentmemory/memory/**\n", "").replace("\n", "\r\n")
        (project / ".gitignore").write_bytes(("a\n".replace("\n", "\r\n")).encode() + old.encode() + b"z\r\n")
        si.apply_project_gitignore(project, self.ctx())
        self.assertEqual((project / ".gitignore").read_bytes(), b"a\r\n" + crlf.encode() + b"z\r\n")
        (project / ".gitignore").write_bytes(b"node_modules/\r\n*.log")
        # a fresh append in a CRLF file
        (project / ".gitignore").unlink()
        (project / ".gitignore").write_bytes(b"node_modules/\r\n*.log\r\n")
        si.apply_project_gitignore(project, self.ctx())
        self.assertEqual((project / ".gitignore").read_bytes(), b"node_modules/\r\n*.log\r\n\r\n" + crlf.encode())

    @_hostcase.needs_symlinks
    def test_cl024_a_symlinked_env_backup_is_replaced_not_followed(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        victim = Path(self.tmp.name) / "victim.txt"
        victim.write_text("precious")
        victim.chmod(0o644)
        self.put_bytes(self.env_file(), b"A=1\n")
        os.symlink(str(victim), str(self.env_file()) + ".bak")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual(victim.read_text(), "precious")
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(victim.stat().st_mode), 0o644)
        backup = Path(str(self.env_file()) + ".bak")
        self.assertFalse(backup.is_symlink())
        self.assertEqual(backup.read_text(), "A=1\n")
        if not _hostcase.is_windows():
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)

    def test_cl026_a_bom_led_env_file_keeps_its_first_key_and_its_bom(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        self.put_bytes(self.env_file(), "\ufeffAGENTMEMORY_INJECT_CONTEXT=false\nX=1\n".encode("utf-8"))
        result = si.apply_agentmemory_env(self.ctx())
        self.assertIn("AGENTMEMORY_INJECT_CONTEXT", result["kept_user_values"])
        data = self.env_file().read_bytes()
        self.assertTrue(data.startswith("\ufeffAGENTMEMORY_INJECT_CONTEXT=false\nX=1\n".encode("utf-8")))
        self.assertEqual(data.decode("utf-8").count("AGENTMEMORY_INJECT_CONTEXT"), 1)

    def test_cl039_two_writers_at_once_do_not_lose_each_others_updates(self):
        import threading
        original = si._load_for_update

        def slow(home, env):
            data = original(home, env)
            time.sleep(0.3)  # widen the read-modify-write window
            return data

        errors = []

        def work(fn):
            try:
                fn()
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        with mock.patch.object(si, "_load_for_update", slow):
            first = threading.Thread(target=work, args=(lambda: si.grant(["rtk"], ["install"], "a", home=self.home, env={}),))
            second = threading.Thread(target=work, args=(lambda: si.opt_in(["service"], "b", home=self.home, env={}),))
            first.start()
            time.sleep(0.05)
            second.start()
            first.join()
            second.join()
        self.assertEqual(errors, [])
        self.assertTrue(si.granted("rtk", "install", home=self.home, env={}))
        self.assertTrue(si.opted_in("service", home=self.home, env={}))

    def test_cl039_a_withdrawn_opt_in_is_not_restored_by_a_slower_writer(self):
        import threading
        si.opt_in(["service"], "t", home=self.home, env={})
        original = si._load_for_update

        def slow(home, env):
            data = original(home, env)
            time.sleep(0.3)
            return data

        with mock.patch.object(si, "_load_for_update", slow):
            first = threading.Thread(target=lambda: si.grant(["rtk"], ["install"], "a", home=self.home, env={}))
            second = threading.Thread(target=lambda: si.opt_out(["service"], "b", home=self.home, env={}))
            first.start()
            time.sleep(0.05)
            second.start()
            first.join()
            second.join()
        self.assertFalse(si.opted_in("service", home=self.home, env={}))
        self.assertTrue(si.granted("rtk", "install", home=self.home, env={}))

    def corrupt_names(self):
        return sorted(n for n in os.listdir(self.home / ".optimax/stack") if n.startswith("consent.json.corrupt-"))

    def test_p4b_r1_12_two_corrupt_stores_in_one_second_keep_both_copies(self):
        path = self.home / ".optimax/stack/consent.json"
        path.parent.mkdir(parents=True)
        with mock.patch.object(si.time, "strftime", return_value="20260101000000"):
            path.write_text("{first")
            si.grant(["rtk"], ["install"], "x", home=self.home, env={})
            path.write_text("{second")
            si.grant(["rtk"], ["install"], "x", home=self.home, env={})
        names = self.corrupt_names()
        self.assertEqual(len(names), 2, names)
        self.assertEqual(sorted((path.parent / n).read_text() for n in names), ["{first", "{second"])

    def test_p4b_r1_12_malformed_entries_are_kept_in_a_copy_before_the_save_drops_them(self):
        path = self.home / ".optimax/stack/consent.json"
        path.parent.mkdir(parents=True)
        original = json.dumps({"schema": 1, "tools": {"graphify": {"wire": 5}, "rtk": []}, "opt_ins": {"service": "yes"}})
        path.write_text(original)
        si.grant(["rtk"], ["install"], "x", home=self.home, env={})
        names = self.corrupt_names()
        self.assertEqual(len(names), 1, names)
        self.assertEqual((path.parent / names[0]).read_text(), original)
        self.assertTrue(si.granted("rtk", "install", home=self.home, env={}))

    def test_p4b_r1_12_a_healthy_store_makes_no_copy(self):
        si.grant(["rtk"], ["install"], "x", home=self.home, env={})
        si.grant(["graphify"], ["install"], "x", home=self.home, env={})
        self.assertEqual(self.corrupt_names(), [])


class NestedShapeTests(Base):
    """R9a: wrongly shaped nested values in consent.json read as 'not granted', never as an exception."""

    def put_store(self, data):
        path = self.home / ".optimax/stack/consent.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def test_nested_non_dict_tool_entries_are_not_granted(self):
        for tools in ({"graphify": []}, {"graphify": "x"}, {"graphify": 5, "rtk": None},
                      {"graphify": {"wire": 5, "install": []}}, []):
            self.put_store({"schema": 1, "tools": tools})
            for cap in ("install", "wire"):
                self.assertFalse(si.granted("graphify", cap, home=self.home, env={}), tools)
            self.assertEqual(si.load_consent(self.home, {})["tools"].get("graphify", {}).get("wire"), None)

    def test_a_grant_over_a_wrongly_shaped_entry_replaces_it(self):
        self.put_store({"schema": 1, "tools": {"graphify": []}})
        si.grant(["graphify"], ["wire"], "t", home=self.home, env={})
        self.assertTrue(si.granted("graphify", "wire", home=self.home, env={}))

    def test_wrongly_shaped_opt_ins_and_licences_are_not_granted(self):
        self.put_store({"schema": 1, "opt_ins": {"service": [], "project_files": 5}, "licenses": {"rtk": 5, "x": []}})
        self.assertFalse(si.opted_in("service", home=self.home, env={}))
        self.assertFalse(si.opted_in("project_files", home=self.home, env={}))
        self.assertFalse(si.license_accepted("rtk", home=self.home, env={}))
        self.assertFalse(si.license_accepted("context-mode", home=self.home, env={}))


class PublicOptApiTests(Base):
    """R9a: stack.py needs no private helper: opt_out, opted_in_for and the project roots are public."""

    def test_opt_out_withdraws_an_opt_in_and_the_log_keeps_both(self):
        si.opt_in(["service", "project_files"], "cli", home=self.home, env={})
        si.opt_out(["service"], "cli-out", home=self.home, env={})
        self.assertFalse(si.opted_in("service", home=self.home, env={}))
        self.assertTrue(si.opted_in("project_files", home=self.home, env={}))
        actions = [(e["action"], e["target"]) for e in si.load_consent(self.home, {})["log"]]
        self.assertIn(("opt_in", "service"), actions)
        self.assertIn(("opt_out", "service"), actions)
        with self.assertRaises(si.ConsentError):
            si.opt_out(["rm_rf"], "cli", home=self.home, env={})

    def test_opted_in_for_needs_the_opt_in_and_the_recorded_root(self):
        one, two = Path(self.tmp.name) / "one", Path(self.tmp.name) / "two"
        one.mkdir()
        two.mkdir()
        self.assertFalse(si.opted_in_for(one, home=self.home, env={}))
        si.opt_in(["project_files"], "cli", home=self.home, env={})
        self.assertFalse(si.opted_in_for(one, home=self.home, env={}))  # opted in, but for no repository yet
        si.grant_project_root(one, "cli", home=self.home, env={})
        self.assertTrue(si.opted_in_for(one, home=self.home, env={}))
        self.assertTrue(si.opted_in_for(str(one) + os.sep + ".", home=self.home, env={}))
        self.assertFalse(si.opted_in_for(two, home=self.home, env={}))
        self.assertEqual(si.project_roots(home=self.home, env={}), [os.path.realpath(str(one))])
        si.opt_out(["project_files"], "cli", home=self.home, env={})
        self.assertFalse(si.opted_in_for(one, home=self.home, env={}))

    def test_a_second_root_is_added_and_the_first_is_kept(self):
        one, two = Path(self.tmp.name) / "one", Path(self.tmp.name) / "two"
        one.mkdir()
        two.mkdir()
        si.grant_project_root(one, "cli", home=self.home, env={})
        si.grant_project_root(two, "cli", home=self.home, env={})
        self.assertEqual(si.project_roots(home=self.home, env={}),
                         sorted([os.path.realpath(str(one)), os.path.realpath(str(two))]))
        self.assertTrue(si.opted_in("project_files", home=self.home, env={}))

    def test_public_clock_and_atomic_write_exist(self):
        self.assertRegex(si.utc_now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        target = self.home / "sub" / "f.txt"
        si.atomic_write(target, "x", root=self.home, mode=0o600, private_dir=True)
        self.assertEqual(target.read_text(), "x")


class ProjectFilesTests(Base):
    def setUp(self):
        super().setUp()
        self.project = Path(self.tmp.name) / "project"
        self.project.mkdir()

    def optin(self):
        si.grant_project_root(self.project, "t", home=self.home, env={})

    def test_requires_project_files_opt_in(self):
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertFalse(result["written"])
        self.assertEqual(result["missing"], ["opt-in: project_files"])
        self.assertFalse((self.project / ".gitignore").exists())

    def test_p4b_c3r1_09_a_global_opt_in_without_this_root_does_not_write_the_gitignore(self):
        si.opt_in(["project_files"], "t", home=self.home, env={})  # granted, but for no repository root
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertFalse(result["written"])
        self.assertTrue(result["missing"], result)
        self.assertFalse((self.project / ".gitignore").exists())
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        si.grant_project_root(other, "t", home=self.home, env={})
        self.assertFalse(si.apply_project_gitignore(self.project, self.ctx())["written"])
        si.grant_project_root(self.project, "t", home=self.home, env={})
        self.assertTrue(si.apply_project_gitignore(self.project, self.ctx())["written"])

    def test_creates_exact_block(self):
        self.optin()
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertTrue(result["written"], result)
        self.assertEqual((self.project / ".gitignore").read_text(), GITIGNORE_BLOCK)

    def test_appends_after_existing_content_and_is_idempotent(self):
        self.optin()
        (self.project / ".gitignore").write_text("node_modules/\n*.log")
        si.apply_project_gitignore(self.project, self.ctx())
        self.assertEqual((self.project / ".gitignore").read_text(), "node_modules/\n*.log\n\n" + GITIGNORE_BLOCK)
        again = si.apply_project_gitignore(self.project, self.ctx())
        self.assertEqual(again["action"], "unchanged")
        self.assertFalse(again["written"])

    def test_ambiguous_gitignore_markers_preserve_user_rules(self):
        self.optin()
        path = self.project / ".gitignore"
        original = (si.GITIGNORE_LINES[0] + "\nprivate-user-rule/\n" + GITIGNORE_BLOCK).encode()
        path.write_bytes(original)
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertEqual(result["action"], "refused")
        self.assertFalse(result["written"])
        self.assertEqual(path.read_bytes(), original)

    def test_repairs_block_missing_recursive_negation(self):
        self.optin()
        old = GITIGNORE_BLOCK.replace("!.agentmemory/memory/**\n", "").replace("!.agentmemory/snapshots/**\n", "")
        (self.project / ".gitignore").write_text("a\n" + old + "z\n")
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertEqual(result["action"], "repair")
        self.assertEqual((self.project / ".gitignore").read_text(), "a\n" + GITIGNORE_BLOCK + "z\n")

    def test_bom_prefixed_gitignore_block_unchanged_and_repaired(self):
        path = self.project / ".gitignore"
        for block, action in ((GITIGNORE_BLOCK, "unchanged"),
                              (GITIGNORE_BLOCK.replace("!.agentmemory/memory/**\n", ""), "repair")):
            with self.subTest(action=action):
                path.write_bytes(("\ufeff" + block).encode("utf-8"))
                result = si.plan_gitignore_block(self.project)
                self.assertEqual(result["action"], action)
                self.assertEqual(result["text"].encode("utf-8"), ("\ufeff" + GITIGNORE_BLOCK).encode("utf-8"))
                self.assertEqual(result["text"].count(si.GITIGNORE_LINES[0]), 1)

    @_hostcase.needs_symlinks
    def test_refuses_symlink_and_non_regular_gitignore(self):
        self.optin()
        target = Path(self.tmp.name) / "elsewhere"
        target.write_text("keep\n")
        (self.project / ".gitignore").symlink_to(target)
        result = si.apply_project_gitignore(self.project, self.ctx())
        self.assertEqual(result["action"], "refused")
        self.assertFalse(result["written"])
        self.assertEqual(target.read_text(), "keep\n")
        (self.project / ".gitignore").unlink()
        (self.project / ".gitignore").mkdir()
        self.assertEqual(si.apply_project_gitignore(self.project, self.ctx())["action"], "refused")

    def test_dry_run_does_not_write(self):
        self.optin()
        result = si.apply_project_gitignore(self.project, self.ctx(), dry_run=True)
        self.assertEqual(result["action"], "create")
        self.assertFalse((self.project / ".gitignore").exists())

    def test_graphify_index_plan_is_code_only_and_discloses_llm_use(self):
        self.exe("graphify")
        plan = si.plan_graphify_index(self.project, self.ctx())
        self.assertEqual(plan.requires["opt_ins"], ["project_files"])
        step = plan.steps[0]
        self.assertEqual(step.argv, [str(self.bin / "graphify"), "update", ".", "--no-cluster"])
        self.assertEqual(step.cwd, str(self.project))
        self.assertTrue(any("LLM" in d for d in plan.disclosures))
        runner = FakeRunner()
        self.assertFalse(si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["runnable"])
        self.assertEqual(runner.calls, [])
        self.optin()
        self.assertTrue(si.run_plan(plan, dry_run=False, ctx=self.ctx(runner=runner))["ok"])
        self.assertEqual(runner.calls[0]["cwd"], str(self.project))

    def test_graphify_index_blocked_without_graphify(self):
        self.assertIn("graphify", si.plan_graphify_index(self.project, self.ctx()).blocked)


class ContainedWriterTests(Base):
    @_hostcase.needs_symlinks
    def test_install_actions_refuse_external_destinations(self):
        ctx = self.ctx()
        outside = self.home.with_name("outside")
        outside.write_bytes(b"original")
        link = self.home / "link"
        link.symlink_to(outside)
        for action, params in (
            (si.write_file, {"path": link, "content": "new"}),
            (si.write_wrapper, {"wrapper": link, "entry": str(outside), "node": "node"}),
            (si.spawn_background, {"pidfile": link, "argv": ["node"], "log": self.home / "log"}),
        ):
            with self.subTest(action=action.__name__):
                ctx.spawn = mock.Mock(return_value=42)
                try:
                    action(params, ctx)
                except OSError as exc:
                    self.assertIn("outside", str(exc))
                self.assertEqual(outside.read_bytes(), b"original")
                ctx.spawn.assert_not_called()

    @_hostcase.needs_symlinks
    def test_default_spawn_refuses_external_log(self):
        outside = self.home.with_name("outside")
        outside.write_bytes(b"original")
        link = self.home / "log"
        link.symlink_to(outside)
        with mock.patch.object(si.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(OSError, "outside"):
                self.ctx().spawn(["unused"], {}, link)
        popen.assert_not_called()
        self.assertEqual(outside.read_bytes(), b"original")

    def test_entry_operations_refuse_parent_traversal(self):
        # Non-following operations may replace a symlink directory entry, but
        # '..' is traversal, not the name of a replaceable entry.
        with self.assertRaisesRegex(OSError, "outside"):
            si.rt.contained_path(self.home / "..", self.home, follow_leaf=False)

    def test_normal_write(self):
        path = self.home / "config"
        si.atomic_write(path, b"fresh\n", root=self.home)
        self.assertEqual(path.read_bytes(), b"fresh\n")

    @_hostcase.needs_symlinks
    def test_inside_symlink_is_preserved(self):
        real = self.home / "real"
        link = self.home / "config"
        link.symlink_to(real)
        si.atomic_write(link, b"fresh\n", root=self.home)
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_bytes(), b"fresh\n")

    @_hostcase.needs_symlinks
    def test_outside_symlink_is_refused(self):
        real = self.home.with_name("outside")
        real.write_bytes(b"original\n")
        link = self.home / "config"
        link.symlink_to(real)
        with self.assertRaisesRegex(OSError, "outside"):
            si.atomic_write(link, b"fresh\n", root=self.home)
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_bytes(), b"original\n")


class SymlinkedTargetTests(Base):
    """P4-02: writes and restores go through the link; a symlinked file stays a symlink."""

    def link(self, name="CLAUDE.md", content=b"original\n"):
        real = Path(self.tmp.name) / "dotfiles" / name
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_bytes(content)
        link = self.home / name
        link.symlink_to(real)
        return link, real

    @_hostcase.needs_symlinks
    def test_atomic_write_keeps_the_symlink_and_updates_the_target(self):
        link, real = self.link()
        si._atomic_write(link, "restored\n", root=Path(self.tmp.name), mode=0o644)
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(str(link)), str(real))
        self.assertEqual(real.read_bytes(), b"restored\n")

    @_hostcase.needs_symlinks
    def test_atomic_write_through_a_dangling_symlink_creates_the_target(self):
        link, real = self.link()
        real.unlink()
        si._atomic_write(link, "fresh\n", root=Path(self.tmp.name), mode=0o644)
        self.assertTrue(link.is_symlink())
        self.assertEqual(real.read_bytes(), b"fresh\n")

    @_hostcase.needs_symlinks
    def test_agentmemory_env_refuses_external_symlink(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        folder = self.home / ".agentmemory"
        folder.mkdir()
        sentinel = Path(self.tmp.name) / "outside-env"
        sentinel.write_bytes(b"sentinel\n")
        (folder / ".env").symlink_to(sentinel)
        result = si.apply_agentmemory_env(self.ctx())
        self.assertFalse(result["written"], result)
        self.assertIn("outside", result.get("error", "").lower())
        self.assertEqual(sentinel.read_bytes(), b"sentinel\n")
        self.assertFalse((folder / ".env.bak").exists())

    @_hostcase.needs_symlinks
    def test_agentmemory_env_symlink_is_kept(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        (self.home / ".agentmemory").mkdir()
        real = self.home / "dotfiles" / "env"
        real.parent.mkdir()
        real.write_text("KEEP=1\n")
        (self.home / ".agentmemory" / ".env").symlink_to(real)
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        self.assertTrue((self.home / ".agentmemory" / ".env").is_symlink())
        self.assertIn("AGENTMEMORY_INJECT_CONTEXT=true", real.read_text())
        self.assertIn("KEEP=1", real.read_text())


class NonUtf8BytesTests(Base):
    """P4-03: bytes survive a write/restore round trip; no crash after side effects."""

    RAW = b"# notes caf\xe9 \xff\xfe\nline two\n"

    def test_atomic_write_restores_non_utf8_bytes_exactly(self):
        path = self.home / "CLAUDE.md"
        si._atomic_write(path, self.RAW.decode("utf-8", "surrogateescape"), root=self.home, mode=0o644)
        self.assertEqual(path.read_bytes(), self.RAW)

    def test_atomic_write_accepts_bytes(self):
        path = self.home / "AGENTS.md"
        si._atomic_write(path, self.RAW, root=self.home, mode=0o644)
        self.assertEqual(path.read_bytes(), self.RAW)

    def test_agentmemory_env_with_latin1_content_is_preserved(self):
        si.grant(["agentmemory"], ["wire"], "t", home=self.home, env={})
        env_file = self.home / ".agentmemory" / ".env"
        env_file.parent.mkdir()
        env_file.write_bytes(b"NAME=caf\xe9\n")
        result = si.apply_agentmemory_env(self.ctx())
        self.assertTrue(result["written"], result)
        data = env_file.read_bytes()
        self.assertTrue(data.startswith(b"NAME=caf\xe9\n"))
        self.assertIn(b"AGENTMEMORY_INJECT_CONTEXT=true", data)
        self.assertEqual((self.home / ".agentmemory" / ".env.bak").read_bytes(), b"NAME=caf\xe9\n")

    def test_gitignore_with_latin1_content_is_preserved(self):
        project = Path(self.tmp.name) / "proj"
        project.mkdir()
        (project / ".gitignore").write_bytes(b"caf\xe9/\n")
        si.grant_project_root(project, "t", home=self.home, env={})
        result = si.apply_project_gitignore(project, self.ctx())
        self.assertTrue(result["written"], result)
        self.assertTrue((project / ".gitignore").read_bytes().startswith(b"caf\xe9/\n"))

    def test_write_file_action_tolerates_a_non_utf8_existing_file(self):
        path = self.home / "unit.service"
        path.write_bytes(b"old \xff\n")
        result = si.write_file({"path": str(path), "content": "new\n"}, self.ctx())
        self.assertTrue(result["ok"], result)
        self.assertEqual(path.read_bytes(), b"new\n")


class AskOnlyCallsRunInScratchHomeTests(Base):
    """A tool started only to be asked (version, ls-remote, systemctl show-environment) never sees the user's HOME."""

    KEYS = ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA")

    def setUp(self):
        super().setUp()
        self.env = {"PATH": str(self.bin), "HOME": str(self.home)}

    def assert_scratch(self, runner):
        self.assertTrue(runner.calls)
        for call in runner.calls:
            env = call["env"] or {}
            self.assertIn("HOME", env, call)
            self.assertNotEqual(env["HOME"], str(self.home), call)
            for key in self.KEYS[1:]:
                self.assertTrue(env.get(key, "").startswith(env["HOME"]), (key, call))

    def test_node_version_probe(self):
        self.exe("node")
        runner = FakeRunner({(str(self.bin / "node"), "--version"): (0, "v20.1.0\n", "")})
        self.assertEqual(self.ctx(runner=runner).node_version(), (20, 1, 0))
        self.assert_scratch(runner)

    def test_rtk_tag_lookup(self):
        runner = FakeRunner({("git", "ls-remote"): (0, "a\trefs/tags/v1.0.0\n", "")})
        self.assertEqual(si.resolve_rtk_tag(runner, env=self.env), "v1.0.0")
        self.assert_scratch(runner)

    def test_systemd_user_session_probe(self):
        self.exe("systemctl")
        self.exe("node")
        self.exe("agentmemory")
        runner = FakeRunner({(str(self.bin / "systemctl"), "--user", "show-environment"): (0, "X=1", "")})
        si.plan_service(self.ctx(platform="linux", runner=runner))
        probes = [c for c in runner.calls if c["argv"][-1] == "show-environment"]
        self.assertEqual(len(probes), 1)
        runner.calls = probes
        self.assert_scratch(runner)

    def test_tool_version_and_rtk_identity_probes(self):
        import stack_probe
        runner = FakeRunner({("/x/rtk", "--version"): (0, "rtk 1.2.3", ""), ("/x/rtk", "gain"): (0, "", "")})
        stack_probe.tool_versions(commands={"rtk": "/x/rtk"}, env=self.env, runner=runner, tools=["rtk"])
        self.assert_scratch(runner)
        runner = FakeRunner({("/x/rtk", "--version"): (0, "rtk 1.2.3", ""), ("/x/rtk", "gain"): (0, "", "")})
        self.assertTrue(stack_probe.rtk_identity("/x/rtk", runner=runner, env=self.env)["ok"])
        self.assertEqual(len(runner.calls), 2)
        self.assert_scratch(runner)

    @unittest.skipIf(os.name == "nt", "the fake tool is a POSIX shell script")
    def test_real_default_runner_starts_the_tool_in_the_scratch_home(self):
        record = Path(self.tmp.name) / "seen"
        sentinel = Path(self.tmp.name) / "sentinel"
        sentinel.mkdir()
        self.exe("tool", 'printf "%%s\\n" "$HOME" "$XDG_STATE_HOME" > %s\nmkdir -p "$HOME/.local/state" && : > "$HOME/.local/state/x.json"\necho "tool 1.0.0"' % record)
        ctx = self.ctx(env={"PATH": str(self.bin), "HOME": str(sentinel)})
        import stack_probe
        info = stack_probe.tool_versions(commands={"rtk": str(self.bin / "tool")}, env=ctx.env, runner=ctx.runner, tools=["rtk"])
        self.assertTrue(info["rtk"]["ok"], info)
        home, state = record.read_text().splitlines()
        self.assertNotEqual(home, str(sentinel))
        self.assertTrue(state.startswith(home))
        self.assertEqual(list(sentinel.rglob("*")), [])


class ChildEnvironmentTests(Base):
    """P4-09: the default runner and spawner give the child the Context env, never the real process env."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/real/xdg/sentinel", "CODEX_HOME": "/real/codex"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_runner_runs_children_in_the_context_environment(self):
        ctx = self.ctx(env={"PATH": str(self.bin), "HOME": str(self.home)})
        code = "import os,sys; sys.stdout.write(repr((os.environ.get('XDG_CONFIG_HOME'), os.environ.get('HOME'), os.environ.get('X'))))"
        rc, out, err = ctx.runner([sys.executable, "-c", code], env={"X": "1"}, timeout=20)
        self.assertEqual((rc, out), (0, repr((None, str(self.home), "1"))), err)

    def test_run_plan_commands_do_not_see_the_real_environment(self):
        si.grant(["graphify"], ["install"], "t", home=self.home, env={})
        code = "import os; open(%r, 'w').write(repr(os.environ.get('XDG_CONFIG_HOME')))" % str(self.home / "seen")
        plan = si.Plan(tool="graphify", action="install", capability="install", requires={})
        plan.steps.append(si.Step(kind="command", argv=[sys.executable, "-c", code], timeout=20))
        result = si.run_plan(plan, dry_run=False, ctx=self.ctx(env={"PATH": str(self.bin), "HOME": str(self.home)}))
        self.assertTrue(result["ok"], result)
        self.assertEqual((self.home / "seen").read_text(), "None")

    def test_default_spawn_uses_the_context_environment(self):
        ctx = self.ctx(env={"PATH": str(self.bin), "HOME": str(self.home)})
        log = self.home / "spawn.log"
        code = "import os,sys; sys.stdout.write(repr(os.environ.get('XDG_CONFIG_HOME')))"
        ctx.spawn([sys.executable, "-c", code], {"X": "1"}, log)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not (log.exists() and log.read_text()):
            time.sleep(0.05)
        self.assertEqual(log.read_text(), "None")


class DetachedSpawnWarningTests(Base):
    def test_p5_c3r1_a_detached_server_start_does_not_leave_a_resource_warning(self):
        import gc
        import warnings
        ctx = self.ctx(env={"PATH": str(self.bin), "HOME": str(self.home)})
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            pid = ctx.spawn([sys.executable, "-c", "import time; time.sleep(2)"], {"X": "1"}, self.home / "spawn.log")
            gc.collect()

        def reap():
            try:
                os.waitpid(pid, 0)
            except (OSError, AttributeError):
                pass
        self.addCleanup(reap)
        self.assertEqual([str(w.message) for w in caught if issubclass(w.category, ResourceWarning)], [])


class CwdLookupTests(Base):
    """P4-01: Context.which / program resolve bare names through PATH only."""

    def test_which_never_returns_a_current_directory_file(self):
        work = Path(self.tmp.name) / "work"
        self.exe("agentmemory", directory=work)
        self.exe("lean-ctx", directory=work)
        cwd = os.getcwd()
        os.chdir(str(work))
        self.addCleanup(os.chdir, cwd)
        for path in ("", os.pathsep, os.curdir, os.curdir + os.pathsep + str(self.bin)):
            ctx = self.ctx(env={"PATH": path})
            self.assertIsNone(ctx.which("agentmemory"), path)
            self.assertIsNone(ctx.program("lean-ctx"), path)
        self.assertEqual(self.ctx(env={"PATH": os.curdir + os.pathsep + str(self.bin)}).command_for("agentmemory"),
                         "agentmemory")


class ProjectRootIdentityTests(Base):
    """A project root respelled in another case on a case-insensitive volume is the same root (one rule: rt.same_path)."""

    def setUp(self):
        super().setUp()
        self.real, self.other = _hostcase.respelled_dir(self, self.tmp.name)
        self.real = Path(os.path.realpath(str(self.real)))
        self.other = Path(str(self.other))

    def test_the_opt_in_for_a_root_holds_under_a_respelled_path(self):
        si.grant_project_root(self.real, "t", home=self.home, env={})
        self.assertTrue(si.opted_in_for(self.other, home=self.home, env={}))

    def test_granting_a_respelled_root_does_not_add_a_second_root(self):
        self.assertTrue(si.grant_project_root(self.real, "t", home=self.home, env={}))
        self.assertFalse(si.grant_project_root(self.other, "t", home=self.home, env={}))
        self.assertEqual(len(si.project_roots(home=self.home, env={})), 1)

    def test_withdrawing_a_respelled_root_withdraws_it(self):
        si.grant_project_root(self.real, "t", home=self.home, env={})
        self.assertTrue(si.withdraw_project_root(str(self.other), "t", home=self.home, env={}, revoke_empty=True))
        self.assertEqual(si.project_roots(home=self.home, env={}), [])


class WindowsPidAliveTests(unittest.TestCase):
    """_windows_pid_alive reads the error through a kernel32 loaded with use_last_error=True (a fake ctypes stands in)."""

    def fake_ctypes(self, handle=0, error=0, exit_code=259, exit_ok=True):
        import ctypes
        import types
        calls = []

        class Fn:
            def __init__(self, name, impl):
                self.name, self.impl, self.argtypes, self.restype = name, impl, None, None

            def __call__(self, *args):
                calls.append(self.name)
                return self.impl(*args)

        def exit_impl(h, ref):
            ref._obj.value = exit_code
            return 1 if exit_ok else 0

        kernel32 = types.SimpleNamespace(OpenProcess=Fn("OpenProcess", lambda *a: handle),
                                         GetExitCodeProcess=Fn("GetExitCodeProcess", exit_impl),
                                         CloseHandle=Fn("CloseHandle", lambda h: 1))
        loaded = []

        def win_dll(name, use_last_error=False):
            loaded.append((name, use_last_error))
            return kernel32

        fake = types.SimpleNamespace(WinDLL=win_dll, get_last_error=lambda: error, c_void_p=ctypes.c_void_p,
                                     c_ulong=ctypes.c_ulong, c_int=ctypes.c_int, c_bool=ctypes.c_bool,
                                     c_uint32=ctypes.c_uint32, byref=ctypes.byref, POINTER=ctypes.POINTER)
        return fake, kernel32, calls, loaded

    def alive(self, **kw):
        fake, kernel32, calls, loaded = self.fake_ctypes(**kw)
        with mock.patch.dict(sys.modules, {"ctypes": fake}):
            result = si._windows_pid_alive(4242)
        return result, kernel32, calls, loaded

    def test_kernel32_is_loaded_with_use_last_error_and_typed(self):
        result, kernel32, calls, loaded = self.alive(handle=0, error=5)
        self.assertEqual(loaded, [("kernel32", True)])
        for name in ("OpenProcess", "GetExitCodeProcess", "CloseHandle"):
            fn = getattr(kernel32, name)
            self.assertIsNotNone(fn.argtypes, name)
            self.assertIsNotNone(fn.restype, name)

    def test_access_denied_means_the_process_exists(self):
        self.assertTrue(self.alive(handle=0, error=5)[0])

    def test_any_other_open_error_means_it_is_gone(self):
        self.assertFalse(self.alive(handle=0, error=87)[0])

    def test_a_running_process_has_exit_code_259(self):
        result, _, calls, _ = self.alive(handle=77, exit_code=259)
        self.assertTrue(result)
        self.assertIn("CloseHandle", calls)

    def test_an_exited_process_is_not_alive_and_the_handle_is_closed(self):
        result, _, calls, _ = self.alive(handle=77, exit_code=0)
        self.assertFalse(result)
        self.assertIn("CloseHandle", calls)

    def test_the_handle_is_closed_when_the_exit_code_cannot_be_read(self):
        result, _, calls, _ = self.alive(handle=77, exit_ok=False)
        self.assertFalse(result)
        self.assertIn("CloseHandle", calls)


class BackupPruneTests(Base):
    @_hostcase.needs_symlinks
    def test_pruning_leaves_escaped_backup_directory_alone(self):
        outside = self.home.with_name("outside-backups")
        outside.mkdir()
        sentinel = outside / "20260101T010101Z"
        sentinel.mkdir()
        root = si.rt.backups_dir({}, self.home)
        root.parent.mkdir(parents=True)
        root.symlink_to(outside, target_is_directory=True)
        self.assertEqual(si.rt.prune_backups({}, self.home, keep=0), [])
        self.assertTrue(sentinel.is_dir())

    """P4-23: backup directories and corrupt-consent copies stay bounded."""

    def test_saving_consent_prunes_old_backups_to_a_bounded_number(self):
        backups = self.home / ".optimax" / "stack" / "backups"
        for index in range(40):
            for suffix in ("", "-pre-install"):
                folder = backups / ("20260101T0000%02dZ%s" % (index, suffix))
                folder.mkdir(parents=True)
                (folder / "file").write_text("x")
        (backups / "keep-me-not-a-stamp").mkdir()
        si.grant(["graphify"], ["install"], "t", home=self.home, env={})
        names = sorted(p.name for p in backups.iterdir())
        plain = [n for n in names if n.startswith("2026") and not n.endswith("-pre-install")]
        pre = [n for n in names if n.endswith("-pre-install")]
        self.assertEqual(len(plain), si.rt.BACKUPS_KEEP)
        self.assertEqual(len(pre), si.rt.BACKUPS_KEEP)
        self.assertIn("20260101T000039Z", plain)
        self.assertNotIn("20260101T000000Z", plain)
        self.assertIn("20260101T000039Z-pre-install", pre)
        self.assertIn("keep-me-not-a-stamp", names)

    def test_corrupt_consent_copies_are_bounded(self):
        stack = self.home / ".optimax" / "stack"
        stack.mkdir(parents=True)
        for index in range(15):
            (stack / ("consent.json.corrupt-202601010000%02d" % index)).write_text("{")
        si.grant(["graphify"], ["install"], "t", home=self.home, env={})
        left = sorted(p.name for p in stack.iterdir() if ".corrupt-" in p.name)
        self.assertEqual(len(left), si.rt.CORRUPT_KEEP)
        self.assertIn("consent.json.corrupt-20260101000014", left)


if __name__ == "__main__":
    unittest.main()
