"""Qualification for the context-stack probes: MCP handshake, health, identity, versions, duplicates."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import json
import os
import shlex
from pathlib import Path
import stat
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack_probe
import stack_hosts
import stack_toml

FAKE_SERVER = textwrap.dedent('''
    import json, os, subprocess, sys, time
    MODE = sys.argv[1]
    PAGES = [["alpha", "beta"], ["gamma"]]
    def send(obj):
        sys.stdout.write(json.dumps(obj) + "\\n"); sys.stdout.flush()
    if MODE == "hang":
        time.sleep(600)
    if MODE == "child":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        open(os.environ["CHILD_PID_FILE"], "w").write(str(child.pid))
    if MODE == "detach":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"], start_new_session=True)
        open(os.environ["CHILD_PID_FILE"], "w").write(str(child.pid))
    if MODE == "noisy":
        sys.stderr.write("stderr noise " * 2000 + "\\n"); sys.stderr.flush()
        sys.stdout.write("starting up...\\n"); sys.stdout.flush()
    if MODE == "exit":
        sys.stderr.write("fatal: boom\\n"); sys.exit(3)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        method, mid = msg.get("method"), msg.get("id")
        if MODE == "noisy":
            sys.stdout.write("[log] handling " + str(method) + "\\n"); sys.stdout.flush()
            sys.stdout.write("{not json\\n"); sys.stdout.flush()
        if method == "initialize":
            if MODE == "initerror":
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": "nope"}})
                continue
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": msg["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-" + MODE, "version": "9.9.9"}}})
        elif method == "tools/list":
            cursor = (msg.get("params") or {}).get("cursor")
            page = 1 if cursor == "p2" else 0
            result = {"tools": [{"name": n} for n in PAGES[page]]}
            if page == 0:
                result["nextCursor"] = "p2"
            send({"jsonrpc": "2.0", "id": mid, "result": result})
''')


def _process_alive(pid):
    if os.name == "nt":
        raise unittest.SkipTest("process-group liveness probe requires POSIX signal zero")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        state = Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except OSError:
        return True  # /proc may be unavailable; kill(0) remains authoritative


class McpHandshakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = Path(self.tmp.name) / "fake_server.py"
        self.server.write_text(FAKE_SERVER)

    def argv(self, mode):
        return [sys.executable, str(self.server), mode]

    def test_lists_tools_across_pages(self):
        result = stack_probe.mcp_handshake(self.argv("plain"), {}, timeout=10)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tools"], ["alpha", "beta", "gamma"])
        self.assertEqual(result["server_info"]["name"], "fake-plain")
        self.assertIsNone(result["error"])

    def test_survives_non_json_stdout_and_stderr_noise(self):
        result = stack_probe.mcp_handshake(self.argv("noisy"), {}, timeout=10)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tools"], ["alpha", "beta", "gamma"])

    def test_hanging_server_times_out_and_is_killed(self):
        started = time.monotonic()
        result = stack_probe.mcp_handshake(self.argv("hang"), {}, timeout=1.5)
        self.assertLess(time.monotonic() - started, 8)
        self.assertFalse(result["ok"])
        self.assertIn("timed out", result["error"])
        self.assertEqual(result["tools"], [])

    def test_early_exit_never_exposes_server_stderr(self):
        self.server.write_text('import sys\nsys.stderr.write("token-secret-xyz\\n")\nsys.exit(3)\n')
        result = stack_probe.mcp_handshake([sys.executable, str(self.server)], {}, timeout=5)
        self.assertFalse(result['ok'])
        self.assertIn('exited', result['error'])
        self.assertNotIn('token-secret-xyz', json.dumps(result))

    def test_early_exit_reports_redacted_stderr(self):
        result = stack_probe.mcp_handshake(self.argv("exit"), {}, timeout=10)
        self.assertFalse(result["ok"])
        self.assertIn("exited", result["error"])
        self.assertIn("<redacted>", result["error"])
        self.assertNotIn("boom", result["error"])

    def test_jsonrpc_error_does_not_expose_server_output(self):
        self.server.write_text('import json,sys\nmsg=json.loads(sys.stdin.readline())\nprint(json.dumps({"id":msg["id"],"error":{"message":"token-secret-xyz"}}),flush=True)\n')
        result = stack_probe.mcp_handshake([sys.executable, str(self.server)], {}, timeout=5)
        self.assertFalse(result['ok'])
        self.assertIn('initialize failed', result['error'])
        self.assertNotIn('token-secret-xyz', json.dumps(result))

    def test_rtk_failure_does_not_expose_subprocess_output(self):
        def runner(argv, **kwargs):
            return 1, 'token-secret-xyz', 'token-secret-xyz'
        result = stack_probe.rtk_identity('rtk', runner=runner, env={})
        self.assertFalse(result['ok'])
        self.assertIn('failed', result['error'])
        self.assertNotIn('token-secret-xyz', json.dumps(result))

    def test_jsonrpc_error_response_is_reported(self):
        result = stack_probe.mcp_handshake(self.argv("initerror"), {}, timeout=10)
        self.assertFalse(result["ok"])
        self.assertIn("<redacted>", result["error"])
        self.assertNotIn("nope", result["error"])

    def test_missing_executable_is_an_error_not_an_exception(self):
        result = stack_probe.mcp_handshake([str(Path(self.tmp.name) / "absent-binary")], {}, timeout=5)
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])

    def test_process_probe_never_sends_signal_zero_on_windows(self):
        with mock.patch.object(os, "name", "nt"), mock.patch.object(os, "kill") as kill:
            with self.assertRaises(unittest.SkipTest):
                _process_alive(12345)
            kill.assert_not_called()

    def test_surviving_grandchild_without_proc_fails_teardown_check(self):
        pid_file = Path(self.tmp.name) / "child.pid"
        pid_file.write_text(str(os.getpid()))
        case = McpHandshakeTests("test_whole_process_group_is_terminated")
        case.tmp = self.tmp
        case.server = self.server
        original = Path.read_text

        def read_text(path, *args, **kwargs):
            if str(path).startswith("/proc/"):
                raise OSError("proc unavailable")
            return original(path, *args, **kwargs)

        with mock.patch.object(stack_probe, "mcp_handshake", return_value={"ok": True}), \
             mock.patch.object(os, "kill"), \
             mock.patch.object(Path, "read_text", read_text), \
             mock.patch.object(time, "monotonic", side_effect=[0, 1, 2, 6]), \
             mock.patch.object(time, "sleep"):
            with self.assertRaisesRegex(AssertionError, "grandchild survived handshake teardown"):
                case.test_whole_process_group_is_terminated()

    def test_whole_process_group_is_terminated(self):
        pid_file = Path(self.tmp.name) / "child.pid"
        result = stack_probe.mcp_handshake(self.argv("child"), {"CHILD_PID_FILE": str(pid_file)}, timeout=10)
        self.assertTrue(result["ok"], result)
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 5
        alive = True
        while time.monotonic() < deadline:
            # A zombie in an init-less container still answers kill(0).
            alive = _process_alive(pid)
            if not alive:
                break
            time.sleep(0.1)
        self.assertFalse(alive, "grandchild survived handshake teardown")


def _kill_pid_file(path):
    try:
        os.kill(int(Path(path).read_text()), 9)
    except (OSError, ValueError):
        pass


def _call_with_deadline(function, limit):
    """Run function in a thread; (finished, value) so a hang is a test failure, not a stuck suite."""
    box = []
    thread = threading.Thread(target=lambda: box.append(function()), daemon=True)
    thread.start()
    thread.join(limit)
    return (not thread.is_alive()), (box[0] if box else None)


SENTINEL_ENV = "OPTIMAX_TEST_SENTINEL_XDG"
PRINT_ENV = "import os,sys; sys.stdout.write(repr(os.environ.get('XDG_CONFIG_HOME')))"

def _minimal_child_env():
    env = {"PATH": "/usr/bin"}
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return env


class DetachedDescendantTests(unittest.TestCase):
    """P4-10: a detached descendant holding the pipes neither defeats timeouts nor turns success into 124."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pid_file = Path(self.tmp.name) / "detached.pid"
        self.addCleanup(_kill_pid_file, self.pid_file)
        self.server = Path(self.tmp.name) / "fake_server.py"
        self.server.write_text(FAKE_SERVER)
        self.script = Path(self.tmp.name) / "detach.py"
        self.script.write_text(textwrap.dedent('''
            import subprocess, sys, time
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"], start_new_session=True)
            open(sys.argv[1], "w").write(str(child.pid))
            sys.stdout.write("out-before-exit\\n"); sys.stdout.flush()
            sys.stderr.write("err-before-exit\\n"); sys.stderr.flush()
            if sys.argv[2] == "hang":
                time.sleep(60)
            sys.exit(int(sys.argv[2]))
        '''))

    def run_detached(self, mode, timeout):
        started = time.monotonic()
        finished, value = _call_with_deadline(
            lambda: stack_probe._default_runner([sys.executable, str(self.script), str(self.pid_file), mode],
                                                timeout=timeout), timeout + 20)
        return finished, value, time.monotonic() - started

    def test_runner_reports_success_not_124_when_a_detached_child_holds_the_pipes(self):
        finished, value, elapsed = self.run_detached("0", timeout=3)
        self.assertTrue(finished, "runner hung on a detached descendant")
        rc, out, err = value
        self.assertEqual(rc, 0, value)
        self.assertIn("out-before-exit", out)
        self.assertIn("err-before-exit", err)
        self.assertLess(elapsed, 3)

    def test_runner_returns_the_main_exit_code_not_the_descendants(self):
        finished, value, _ = self.run_detached("7", timeout=3)
        self.assertTrue(finished)
        self.assertEqual(value[0], 7)

    def test_runner_timeout_is_prompt_with_a_detached_child_holding_the_pipes(self):
        finished, value, elapsed = self.run_detached("hang", timeout=1)
        self.assertTrue(finished, "runner hung on a detached descendant")
        self.assertEqual(value[0], 124)
        self.assertIn("timed out", value[2])
        self.assertIn("out-before-exit", value[1])
        self.assertLess(elapsed, 4)

    def test_handshake_with_a_detached_child_holding_the_pipes_still_finishes(self):
        finished, result = _call_with_deadline(
            lambda: stack_probe.mcp_handshake([sys.executable, str(self.server), "detach"],
                                              dict(os.environ, CHILD_PID_FILE=str(self.pid_file)), timeout=10), 15)
        self.assertTrue(finished, "handshake hung on a detached descendant")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tools"], ["alpha", "beta", "gamma"])


class ChildEnvironmentTests(unittest.TestCase):
    def test_ask_refuses_a_seed_outside_scratch_home(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source"
            source.write_bytes(b"fixture")
            destination = Path(folder) / "outside"
            with self.assertRaisesRegex(OSError, "outside"):
                stack_probe.ask(lambda *a, **kw: self.fail("runner called"), {}, ["unused"],
                                seed={str(destination): source})
            self.assertFalse(destination.exists())

    """P4-09: children get the controller's environment as their complete environment."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/real/xdg/sentinel", "CODEX_HOME": "/real/codex"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_runner_does_not_inherit_the_real_environment_when_given_one(self):
        rc, out, err = stack_probe._default_runner([sys.executable, "-c", PRINT_ENV], env=_minimal_child_env())
        self.assertEqual((rc, out), (0, "None"), err)

    def test_runner_env_carries_systemroot_when_present(self):
        with mock.patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}):
            rc, out, err = stack_probe._default_runner(
                [sys.executable, "-c",
                 "import os,sys;sys.stdout.write(repr(os.environ.get('SYSTEMROOT')))"],
                env=_minimal_child_env())
        self.assertEqual((rc, out), (0, repr("C:\\Windows")), err)

    def test_runner_without_an_environment_uses_the_process_environment(self):
        rc, out, err = stack_probe._default_runner([sys.executable, "-c", PRINT_ENV])
        self.assertEqual((rc, out), (0, repr("/real/xdg/sentinel")), err)

    def test_handshake_does_not_inherit_the_real_environment_when_given_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = Path(tmp) / "s.py"
            server.write_text(FAKE_SERVER)
            record = Path(tmp) / "env.json"
            wrapper = Path(tmp) / "w.py"
            wrapper.write_text("import json, os, sys, runpy\n"
                               "json.dump({'x': os.environ.get('XDG_CONFIG_HOME'), 'c': os.environ.get('CODEX_HOME')},"
                               " open(%r, 'w'))\nsys.argv = [%r, 'plain']\nrunpy.run_path(%r, run_name='__main__')\n"
                               % (str(record), str(server), str(server)))
            result = stack_probe.mcp_handshake([sys.executable, str(wrapper)], _minimal_child_env(), timeout=10)
            self.assertTrue(result["ok"], result)
            self.assertEqual(json.loads(record.read_text()), {"x": None, "c": None})


class CwdLookupTests(unittest.TestCase):
    """P4-01: tool lookup goes through PATH only, never the current directory."""

    def setUp(self):
        _hostcase.require_posix_shell(self, "the fake tools are POSIX shell scripts")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name) / "work"
        self.work.mkdir()
        for name in ("graphify", "agentmemory", "lean-ctx"):
            (self.work / name).write_text('#!/bin/sh\necho "9.9.9"\n')
            (self.work / name).chmod(0o755)
        cwd = os.getcwd()
        os.chdir(str(self.work))
        self.addCleanup(os.chdir, cwd)

    def test_relative_and_empty_path_entries_never_find_a_cwd_file(self):
        for path in ("", os.pathsep, os.curdir, os.curdir + os.pathsep + "relative/bin"):
            versions = stack_probe.tool_versions(env={"PATH": path}, tools=["graphify", "agentmemory", "leanctx"])
            for tool, entry in versions.items():
                self.assertIsNone(entry["path"], (path, tool))
                self.assertFalse(entry["ok"], (path, tool))


class _Health(BaseHTTPRequestHandler):
    body = b'{"status":"ok","version":"0.9.34"}'
    code = 200

    def do_GET(self):
        self.send_response(self.code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


class _Live(BaseHTTPRequestHandler):
    """agentmemory 0.9.34 as seen live: /agentmemory/livez is ok while /agentmemory/health wants a secret (401)."""

    def do_GET(self):
        if self.path.endswith("/agentmemory/livez"):
            code, body = 200, b'{"service":"agentmemory","status":"ok"}'
        else:
            code, body = 401, b'{"error":"unauthorized"}'
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ScriptedOpener:
    """Fake opener: answers by URL suffix (an exception instance is raised instead) and records each URL."""

    def __init__(self, answers):
        self.answers, self.urls = answers, []

    def __call__(self, url, timeout):
        self.urls.append(url)
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise OSError("no scripted answer for %s" % url)


class AgentmemoryHealthTests(unittest.TestCase):
    def serve(self, code=200, body=b'{"status":"ok"}'):
        handler = type("H", (_Health,), {"code": code, "body": body})
        server = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/agentmemory/health" % server.server_address[1]

    def test_healthy_server(self):
        result = stack_probe.agentmemory_health(self.serve(), timeout=3)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["body"]["status"], "ok")

    def test_server_error_is_not_ok(self):
        result = stack_probe.agentmemory_health(self.serve(code=503, body=b"down"), timeout=3)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 503)

    def test_connection_refused_is_reported(self):
        server = HTTPServer(("127.0.0.1", 0), _Health)
        port = server.server_address[1]
        server.server_close()
        result = stack_probe.agentmemory_health("http://127.0.0.1:%d/agentmemory/health" % port, timeout=1)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["status"])
        self.assertTrue(result["error"])

    def test_injected_opener(self):
        result = stack_probe.agentmemory_health(opener=lambda url, timeout: (200, '{"status":"ok"}'))
        self.assertTrue(result["ok"])

    def test_livez_ok_is_healthy_even_when_health_wants_a_secret(self):
        opener = ScriptedOpener({"/agentmemory/livez": (200, '{"service":"agentmemory","status":"ok"}'),
                                 "/agentmemory/health": (401, '{"error":"unauthorized"}')})
        result = stack_probe.agentmemory_health("http://h:3111", timeout=3, opener=opener)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["endpoint"], "livez")
        self.assertEqual(result["status"], 200)

    def test_health_200_is_the_fallback_when_livez_is_missing(self):
        opener = ScriptedOpener({"/agentmemory/livez": (404, "{}"), "/agentmemory/health": (200, '{"status":"ok"}')})
        result = stack_probe.agentmemory_health("http://h:3111", timeout=3, opener=opener)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["endpoint"], "health")

    def test_livez_must_say_ok_and_a_401_health_stays_unhealthy(self):
        opener = ScriptedOpener({"/agentmemory/livez": (200, '{"status":"starting"}'),
                                 "/agentmemory/health": (401, '{"error":"unauthorized"}')})
        result = stack_probe.agentmemory_health("http://h:3111", timeout=3, opener=opener)
        self.assertFalse(result["ok"])
        self.assertIn("livez", result["error"])
        self.assertIn("401", result["error"])

    def test_base_url_is_probed_at_livez_and_a_full_health_url_is_accepted(self):
        for given in ("http://127.0.0.1:9", "http://127.0.0.1:9/", "http://127.0.0.1:9/agentmemory/health"):
            with self.subTest(given=given):
                opener = ScriptedOpener({"/agentmemory/livez": (200, '{"status":"ok"}')})
                result = stack_probe.agentmemory_health(given, timeout=3, opener=opener)
                self.assertTrue(result["ok"], result)
                self.assertEqual(opener.urls, ["http://127.0.0.1:9/agentmemory/livez"])

    def test_unreachable_server_is_unhealthy_with_no_status(self):
        opener = ScriptedOpener({"/agentmemory/livez": OSError("refused"), "/agentmemory/health": OSError("refused")})
        result = stack_probe.agentmemory_health("http://h:3111", timeout=3, opener=opener)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["status"])
        self.assertTrue(result["error"])

    def test_real_http_401_on_health_is_read_and_livez_decides(self):
        server = HTTPServer(("127.0.0.1", 0), _Live)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        result = stack_probe.agentmemory_health("http://127.0.0.1:%d" % server.server_address[1], timeout=3)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["endpoint"], "livez")


class FakeRunner:
    """Scripted command runner: maps tuple(argv) -> (rc, out, err)."""

    def __init__(self, table):
        self.table = table
        self.calls = []

    def __call__(self, argv, env=None, timeout=None, cwd=None):
        self.calls.append(tuple(argv))
        return self.table.get(tuple(argv), (127, "", "not found"))


class RtkIdentityTests(unittest.TestCase):
    def test_real_rtk_ai_binary(self):
        runner = FakeRunner({("rtk", "--version"): (0, "rtk 1.3.0\n", ""),
                             ("rtk", "gain", "--help"): (0, "Usage: rtk gain", "")})
        result = stack_probe.rtk_identity("rtk", runner=runner)
        self.assertEqual(result, {"ok": True, "version": "1.3.0", "is_rtk_ai": True, "error": None})

    def test_namesake_binary_without_gain_is_rejected(self):
        runner = FakeRunner({("rtk", "--version"): (0, "rtk 0.4.2\n", ""),
                             ("rtk", "gain", "--help"): (2, "", "unrecognized subcommand 'gain'")})
        result = stack_probe.rtk_identity("rtk", runner=runner)
        self.assertFalse(result["ok"])
        self.assertFalse(result["is_rtk_ai"])
        self.assertEqual(result["version"], "0.4.2")
        self.assertIn("gain", result["error"])

    def test_missing_binary(self):
        result = stack_probe.rtk_identity("/nonexistent/rtk", runner=FakeRunner({}))
        self.assertFalse(result["ok"])
        self.assertIsNone(result["version"])

    @_hostcase.needs_posix_shell
    def test_uses_real_subprocess_with_fake_executable_on_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "rtk"
            exe.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "rtk 1.3.0"; exit 0; fi\n'
                           'if [ "$1" = "gain" ]; then exit 0; fi\nexit 1\n')
            exe.chmod(0o755)
            result = stack_probe.rtk_identity(str(exe))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["version"], "1.3.0")


class ToolVersionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()

    def exe(self, name, output):
        _hostcase.require_posix_shell(self, "the fake tool is a POSIX shell script")
        path = self.bin / name
        path.write_text('#!/bin/sh\necho "%s"\n' % output)
        path.chmod(0o755)
        return path

    @_hostcase.needs_symlinks
    def test_collects_each_tool_version_from_path(self):
        self.exe("graphify", "graphify 0.9.123")
        self.exe("agentmemory", "0.9.34")
        self.exe("lean-ctx", "lean-ctx 3.12.9")
        self.exe("rtk", "rtk 1.3.0")
        pkg = Path(self.tmp.name) / "lib/node_modules/context-mode"
        (pkg / "build").mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": "context-mode", "version": "2.2.4"}))
        (pkg / "build/cli.js").write_text("")
        (pkg / "build/cli.js").chmod(0o755)
        (self.bin / "context-mode").symlink_to(pkg / "build/cli.js")
        versions = stack_probe.tool_versions(env={"PATH": str(self.bin)})
        self.assertEqual({k: v["version"] for k, v in versions.items()},
                         {"graphify": "0.9.123", "agentmemory": "0.9.34", "context_mode": "2.2.4",
                          "leanctx": "3.12.9", "rtk": "1.3.0"})
        self.assertTrue(all(v["ok"] for v in versions.values()))
        self.assertEqual(versions["rtk"]["path"], str(self.bin / "rtk"))

    def test_missing_tool_is_reported_not_raised(self):
        versions = stack_probe.tool_versions(env={"PATH": str(self.bin)})
        self.assertEqual(set(versions), set(stack_probe.TOOL_KEYS))
        self.assertFalse(versions["graphify"]["ok"])
        self.assertIsNone(versions["graphify"]["version"])
        self.assertIsNone(versions["graphify"]["path"])

    def test_failed_version_probe_hides_command_output(self):
        for out, err in (("token-secret-xyz", ""), ("", "token-secret-xyz")):
            with self.subTest(out=out, err=err):
                runner = FakeRunner({("/opt/x/lean-ctx", "--version"): (3, out, err)})
                entry = stack_probe.tool_versions(commands={"leanctx": "/opt/x/lean-ctx"}, env={},
                                                  runner=runner, tools=("leanctx",))["leanctx"]
                self.assertFalse(entry["ok"])
                self.assertIn("failed (rc=3)", entry["error"])
                self.assertNotIn("token-secret-xyz", entry["error"])

    def test_explicit_commands_override_path(self):
        runner = FakeRunner({("/opt/x/lean-ctx", "--version"): (0, "lean-ctx 3.12.9", "")})
        versions = stack_probe.tool_versions(commands={"leanctx": "/opt/x/lean-ctx"}, env={"PATH": ""}, runner=runner)
        self.assertEqual(versions["leanctx"]["version"], "3.12.9")

    @_hostcase.needs_posix_shell
    def test_context_mode_wrapper_version_is_read_from_package_next_to_entry(self):
        pkg = Path(self.tmp.name) / "node/lib/node_modules/context-mode"
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": "context-mode", "version": "2.2.4"}))
        (pkg / "cli.bundle.mjs").write_text("")
        wrapper = self.bin / "context-mode"
        wrapper.write_text('#!/bin/sh\n# optimax-wrapper entry=%s\nexec node %s "$@"\n' % (pkg / "cli.bundle.mjs", shlex.quote(str(pkg / "cli.bundle.mjs"))))
        wrapper.chmod(0o755)
        versions = stack_probe.tool_versions(env={"PATH": str(self.bin)})
        self.assertEqual(versions["context_mode"]["version"], "2.2.4")


class DuplicateRegistrationTests(unittest.TestCase):
    def kinds(self, found):
        return sorted((d["tool"], d["kind"]) for d in found)

    def test_no_duplicates_for_clean_setup(self):
        claude = {"mcpServers": {"graphify": {"command": "g"}, "leanctx": {"command": "l"}}}
        self.assertEqual(stack_probe.duplicate_registrations(claude, {}, {}, {}), [])

    def test_legacy_lean_ctx_alias_alongside_leanctx(self):
        claude = {"mcpServers": {"leanctx": {"command": "l"}, "lean-ctx": {"command": "l"}}}
        found = stack_probe.duplicate_registrations(claude, None, None, None)
        self.assertEqual(self.kinds(found), [("leanctx", "alias")])
        self.assertEqual(sorted(found[0]["names"]), ["lean-ctx", "leanctx"])

    def test_standalone_and_user_prefixed_aliases(self):
        claude = {"mcpServers": {"leanctx": {"command": "l"}, "lean-ctx-standalone": {"command": "l"},
                                 "context-mode": {"command": "c"}, "user-context-mode": {"command": "c"}}}
        found = stack_probe.duplicate_registrations(claude, None, None, None)
        self.assertEqual(self.kinds(found), [("context_mode", "alias"), ("leanctx", "alias")])
        servers = {"lean-ctx-standalone": {"command": "l"}, "leanctx": {"command": "l"}}
        self.assertEqual(self.kinds(stack_probe.duplicate_registrations({}, None, None, servers)), [("leanctx", "alias")])

    def test_leanctx_claude_plugin_and_mcp_entry(self):
        claude = {"mcpServers": {"leanctx": {"command": "l"}}}
        found = stack_probe.duplicate_registrations(claude, {"enabledPlugins": {"lean-ctx@lean-ctx": True}}, {}, {})
        self.assertEqual(self.kinds(found), [("leanctx", "plugin")])
        self.assertEqual(stack_probe.duplicate_registrations(
            claude, {"enabledPlugins": {"lean-ctx@lean-ctx": False}}, {}, {}), [])

    def test_same_server_in_user_and_project_scopes(self):
        claude = {"mcpServers": {"agentmemory": {}},
                  "projects": {"/work/a": {"mcpServers": {"agentmemory": {}}}}}
        project = {"mcpServers": {"agentmemory": {}}}
        found = stack_probe.duplicate_registrations(claude, {}, project, {})
        self.assertEqual(self.kinds(found), [("agentmemory", "scope")])
        self.assertEqual(len(found[0]["locations"]), 3)

    def test_context_mode_plugin_and_mcp_entry(self):
        claude = {"mcpServers": {"context-mode": {"command": "c"}}}
        settings = {"enabledPlugins": {"context-mode@context-mode": True}}
        found = stack_probe.duplicate_registrations(claude, settings, {}, {})
        self.assertEqual(self.kinds(found), [("context_mode", "plugin")])

    def test_disabled_plugin_is_not_a_duplicate(self):
        claude = {"mcpServers": {"context-mode": {"command": "c"}}}
        settings = {"enabledPlugins": {"context-mode@context-mode": False}}
        self.assertEqual(stack_probe.duplicate_registrations(claude, settings, {}, {}), [])

    def test_codex_tables_are_a_separate_host(self):
        claude = {"mcpServers": {"graphify": {}}}
        servers = {"graphify": {"command": "g"}, "lean-ctx": {"command": "l"}, "leanctx": {"env": {"A": "1"}}}
        found = stack_probe.duplicate_registrations(claude, {}, {}, servers)
        self.assertEqual(self.kinds(found), [("leanctx", "alias")])
        self.assertEqual(found[0]["host"], "codex")


class LeanctxCmOverlapNamesTests(unittest.TestCase):
    def test_only_names_the_old_policy_disabled_purely_for_context_mode_overlap(self):
        names = ["ctx_execute", "ctx_search", "ctx_url_read", "ctx_index", "ctx_fetch", "ctx_exec_file", "ctx_shell",
                 "ctx_memory", "ctx_memory_search", "ctx_graph", "ctx_graph_index", "ctx_session", "ctx_read", "mine"]
        self.assertEqual(stack_probe.leanctx_cm_overlap_names(names),
                         ["ctx_exec_file", "ctx_execute", "ctx_fetch", "ctx_index", "ctx_search", "ctx_url_read"])

    def test_empty_and_none(self):
        self.assertEqual(stack_probe.leanctx_cm_overlap_names([]), [])
        self.assertEqual(stack_probe.leanctx_cm_overlap_names(None), [])


class LeanctxDisabledToolsTests(unittest.TestCase):
    def test_collisions_and_category_words(self):
        leanctx = ["ctx_read", "ctx_shell", "ctx_execute", "ctx_search", "ctx_tree", "ctx_graph",
                   "ctx_url_read", "ctx_memory", "ctx_overview", "ctx_dedup", "ctx_session"]
        cm = ["ctx_execute", "ctx_batch_execute", "ctx_fetch_and_index"]
        am = ["memory_save", "ctx_session"]
        disabled = stack_probe.leanctx_disabled_tools(leanctx, cm, am)
        self.assertEqual(list(disabled), sorted(["ctx_shell", "ctx_execute", "ctx_search", "ctx_graph",
                                                 "ctx_url_read", "ctx_memory", "ctx_session"]))
        self.assertEqual(disabled.reasons["ctx_session"], "collision:agentmemory")
        self.assertEqual(disabled.reasons["ctx_execute"], "collision:context-mode")
        self.assertEqual(disabled.reasons["ctx_shell"], "category:shell")

    def test_session_tools_are_a_retained_category(self):
        disabled = stack_probe.leanctx_disabled_tools(["ctx_session", "ctx_read"], [], [])
        self.assertEqual(list(disabled), ["ctx_session"])
        self.assertEqual(disabled.reasons["ctx_session"], "category:session")

    def test_without_context_mode_only_shell_memory_graph_and_session_stay_disabled(self):
        leanctx = ["ctx_read", "ctx_shell", "shell", "ctx_execute", "ctx_search", "ctx_url_read", "ctx_index",
                   "ctx_fetch", "ctx_graph", "ctx_memory", "ctx_knowledge", "ctx_remember", "ctx_session", "ctx_tree"]
        cm = ["ctx_execute", "ctx_search", "ctx_batch_execute"]  # ignored: Context Mode is not registered
        disabled = stack_probe.leanctx_disabled_tools(leanctx, cm, ["memory_save"], cm_active=False)
        self.assertEqual(list(disabled), sorted(["ctx_shell", "shell", "ctx_graph", "ctx_memory", "ctx_knowledge",
                                                 "ctx_remember", "ctx_session"]))
        self.assertEqual(disabled.unknown, [])  # the kept overlap-family tools are intended, not unknown

    def test_without_context_mode_a_name_with_a_retained_word_stays_disabled(self):
        disabled = stack_probe.leanctx_disabled_tools(["ctx_memory_search", "ctx_graph_index", "ctx_shell_exec"], [], [],
                                                      cm_active=False)
        self.assertEqual(list(disabled), ["ctx_graph_index", "ctx_memory_search", "ctx_shell_exec"])

    def test_without_context_mode_new_unclassified_tools_are_still_reported_unknown(self):
        disabled = stack_probe.leanctx_disabled_tools(["ctx_read", "ctx_frobnicate"], [], [], cm_active=False)
        self.assertEqual((list(disabled), disabled.unknown), ([], ["ctx_frobnicate"]))

    def test_new_unclassified_tools_are_reported_unknown(self):
        disabled = stack_probe.leanctx_disabled_tools(["ctx_read", "ctx_tree", "ctx_frobnicate"], [], [])
        self.assertEqual(list(disabled), [])
        self.assertEqual(disabled.unknown, ["ctx_frobnicate"])

    def test_result_is_a_sorted_list_and_json_serialisable(self):
        disabled = stack_probe.leanctx_disabled_tools(["b_exec", "a_index"], [], [])
        self.assertEqual(json.loads(json.dumps(disabled)), ["a_index", "b_exec"])
        self.assertIsInstance(disabled, list)


class ReleaseVersionTests(unittest.TestCase):
    """The stack controller and its MCP handshake identify as the release they ship in."""

    def test_handshake_client_version_is_the_release(self):
        self.assertEqual(stack_probe.CLIENT_INFO, {"name": "optimax", "version": "0.7.6"})

    def test_stack_cli_version_is_the_release(self):
        sys.path.insert(0, str(SCRIPTS))
        import stack
        self.assertEqual(stack.VERSION, "0.7.6")


class BatchThreeProbeTests(unittest.TestCase):
    """P4b-R1-07 and P4b-R1-10 (ladder rung 1 pass 1)."""

    def test_p4b_r1_07_a_projects_list_in_claude_json_is_tolerated(self):
        for projects in ([], ["a", "b"], [{"mcpServers": {"leanctx": {}}}], "x", 3):
            claude = {"mcpServers": {"leanctx": {"command": "l"}}, "projects": projects}
            self.assertEqual(stack_probe.duplicate_registrations(claude, None, None, {}), [], projects)

    def test_p4b_r1_07_a_project_body_that_is_not_an_object_is_skipped(self):
        claude = {"projects": {"/p": ["not", "an", "object"], "/q": {"mcpServers": ["x"]}}}
        self.assertEqual(stack_probe.duplicate_registrations(claude, None, None, {}), [])

    def test_p4b_r1_07_other_shapes_of_the_json_documents_are_tolerated(self):
        self.assertEqual(stack_probe.duplicate_registrations([], [], [], {}), [])
        self.assertEqual(stack_probe.duplicate_registrations({"enabledPlugins": []}, {"enabledPlugins": ["x"]}, None, {}), [])

    def read_codex_servers(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(text)
            return stack_hosts.read_codex_servers(path)

    def parsed_codex_servers(self, text, names):
        servers, error = self.read_codex_servers(text)
        if stack_toml.available():
            self.assertIsNone(error, text)
            self.assertEqual(list(servers), names, text)
        else:
            self.assertIn("tomllib is unavailable", error)
            self.assertEqual(servers, {})
        return servers

    def test_cl041_a_header_line_inside_a_multi_line_toml_string_is_not_a_registration(self):
        toml = ('[mcp_servers.leanctx]\ncommand = "l"\n\n[notes]\ntext = """\n[mcp_servers.lean-ctx]\n"""\n'
                "other = \'\'\'\n[mcp_servers.lean-ctx-standalone]\n\'\'\'\n")
        servers = self.parsed_codex_servers(toml, ["leanctx"])
        self.assertEqual(stack_probe.duplicate_registrations({}, None, None, servers), [])

    def test_cl041_real_headers_around_a_multi_line_string_still_count(self):
        toml = ('[mcp_servers.leanctx]\ncommand = "l"\n\n[notes]\ntext = """\n[x]\n"""\n\n'
                '[mcp_servers.lean-ctx]\ncommand = "l"\n')
        servers = self.parsed_codex_servers(toml, ["leanctx", "lean-ctx"])
        found = stack_probe.duplicate_registrations({}, None, None, servers)
        self.assertEqual([(d["tool"], d["kind"]) for d in found], [("leanctx", "alias")] if stack_toml.available() else [])

    def test_p4b_c2r1_02_a_multi_line_string_may_end_with_up_to_two_extra_quotes(self):
        for body in ('k = """a""""\n', 'k = """a"""""\n', "k = '''a''''\n", "k = '''a'''''\n"):
            self.parsed_codex_servers(body + "[mcp_servers.x]\ncommand = \"c\"\n", ["x"])

    def test_an_unterminated_one_line_string_invalidates_codex_registration_evidence(self):
        for body in ('k = "abc\n', "k = 'abc\n", 'k = "abc\\\n'):
            servers, error = self.read_codex_servers(body + "[mcp_servers.x]\ncommand = \"c\"\n")
            self.assertEqual(servers, {}, body)
            self.assertIn("not valid TOML" if stack_toml.available() else "tomllib is unavailable", error)

    def test_p4b_c2r1_02_a_header_inside_a_string_that_ends_with_extra_quotes_is_still_text(self):
        toml = 'k = """\n[mcp_servers.y]\na""""\n[mcp_servers.x]\n'
        self.parsed_codex_servers(toml, ["x"])

    @_hostcase.needs_posix_shell
    def test_p4b_r1_10_a_wrapper_entry_path_with_a_space_resolves_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "my node" / "context-mode"
            pkg.mkdir(parents=True)
            entry = pkg / "cli.bundle.mjs"
            entry.write_text("")
            wrapper = Path(tmp) / "context-mode"
            wrapper.write_text('#!/bin/sh\n# optimax-wrapper entry=%s\nexec node %s "$@"\n' % (entry, shlex.quote(str(entry))))
            self.assertEqual(stack_probe._resolve_entry(str(wrapper)), os.path.realpath(str(entry)))


if __name__ == "__main__":
    unittest.main()
