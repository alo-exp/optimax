"""Qualification for the context-stack CLI (stack.py): temp HOMEs, fake binaries, fake MCP servers."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import _hostcase
import hashlib
import io
import json
import os
import plistlib
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack
import stack_runtime as rt
import stack_probe
import stack_toml

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

needs_toml = unittest.skipIf(tomllib is None, "tomllib requires Python 3.11+")

MCP_SERVER = '''
import json, sys
def out(obj):
    sys.stdout.write(json.dumps(obj) + "\\n"); sys.stdout.flush()
def serve(name, tools):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        method, mid = msg.get("method"), msg.get("id")
        if method == "initialize":
            out({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-06-18",
                 "capabilities": {"tools": {}}, "serverInfo": {"name": name, "version": "1.0.0"}}})
        elif method == "tools/list":
            out({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{"name": t} for t in tools]}})
'''

GRAPHIFY = MCP_SERVER + '''
import os
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("graphify 0.9.123")
elif args[:1] == ["install"]:
    open(os.path.join(os.environ["HOME"], ".graphify-installed-" + (args[2] if len(args) > 2 else "claude")), "w").write("x")
    if os.environ.get("FAKE_GRAPHIFY_TRUNCATE"):  # what a buggy `graphify install` did to CLAUDE.md
        open(os.path.join(os.environ["HOME"], ".claude", "CLAUDE.md"), "w").write("## graphify\\n")
    if os.environ.get("FAKE_GRAPHIFY_FAIL"):
        sys.exit(3)
elif args[:1] == ["update"]:
    if os.environ.get("FAKE_GRAPHIFY_UPDATE_FAIL"):
        sys.exit(4)
    open("graphify-index-built", "w").write(" ".join(args))
else:
    tools = ["query", "path", "explain"]
    if os.environ.get("FAKE_GRAPHIFY_EXTRA_TOOL"):
        tools.append(os.environ["FAKE_GRAPHIFY_EXTRA_TOOL"])
    serve("graphify", tools)
'''

AGENTMEMORY = MCP_SERVER + '''
import os
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("agentmemory 0.9.34")
elif args[:1] == ["connect"]:
    open(os.path.join(os.environ["HOME"], ".agentmemory-connected-" + args[1]), "w").write("x")
    if os.environ.get("FAKE_AGENTMEMORY_EDITS_CODEX_TOML") and args[1] == "codex":  # what the real connect may do
        cfg = os.path.join(os.environ["HOME"], ".codex", "config.toml")
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        open(cfg, "a").write('\\n[mcp_servers.agentmemory]\\ncommand = "npx"\\nargs = ["-y", "@agentmemory/mcp"]\\n')
else:
    serve("agentmemory", ["memory_save", "memory_recall"])
'''

CONTEXT_MODE = MCP_SERVER + '''
import os
args = sys.argv[1:]
version = json.load(open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "package.json")))["version"]
tools = ["ctx_execute", "ctx_search", "ctx_fetch_and_index", "ctx_batch_execute"]
if args[:1] == ["setup"]:
    open(os.path.join(os.environ["HOME"], ".cm-setup-args"), "w").write(" ".join(args))
    if os.environ.get("FAKE_CM_SETUP_FAIL"):
        sys.stderr.write("setup failed\\n"); sys.exit(1)
    cfg = os.path.join(os.environ["HOME"], ".codex", "config.toml")
    os.makedirs(os.path.dirname(cfg), exist_ok=True)
    with open(cfg, "a") as handle:
        handle.write('[mcp_servers.context-mode]\\ncommand = "/usr/local/bin/node"\\nargs = ["/opt/lib/node_modules/context-mode/server.mjs", "--agent", "codex"]\\n'
                     'omit_tools_from = ["deferred"]\\ndefault_tools_approval_mode = "approve"\\n')
elif version.startswith("1."):
    if args:
        sys.stderr.write("1.x takes no arguments\\n"); sys.exit(2)
    serve("context-mode", tools)
elif args[:2] == ["server", "--agent"] and args[2:3] and args[2] in ("claude-code", "codex"):
    serve("context-mode", tools)
else:
    sys.stderr.write("usage: context-mode server --agent <id>\\n"); sys.exit(2)
'''

LEANCTX = MCP_SERVER + '''
import os
try:
    import tomllib
except ImportError:
    tomllib = None
args = sys.argv[1:]
home = os.environ["HOME"]
cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "lean-ctx", "config.toml")
def load():
    try:
        with open(cfg, "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        return {}
    if tomllib is not None:
        return tomllib.loads(raw.decode("utf-8"))
    data, table = {}, None  # no tomllib (Python < 3.11): read the flat `key = <json>` / `[table]` shape this fake writes
    for line in raw.decode("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            table = data.setdefault(line.strip("[] "), {})
            continue
        key, _, value = line.partition("=")
        (data if table is None else table)[key.strip()] = json.loads(value.strip())
    return data
def dump(data):
    lines = []
    for key, value in data.items():
        if not isinstance(value, dict):
            lines.append("%s = %s" % (key, json.dumps(value)))
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append("")
            lines.append("[%s]" % key)
            for sub, subvalue in value.items():
                lines.append("%s = %s" % (sub, json.dumps(subvalue)))
    os.makedirs(os.path.dirname(cfg), exist_ok=True)
    open(cfg, "w").write("\\n".join(lines) + "\\n")
    if os.environ.get("FAKE_LEANCTX_CORRUPT"):  # a lean-ctx that leaves a config it cannot parse behind
        open(cfg, "a").write("[[[\\n")
if args[:1] == ["--version"]:
    print("lean-ctx 3.12.9")
elif args[:1] == ["config"]:
    if os.environ.get("FAKE_LEANCTX_NO_CONFIG"):
        sys.stderr.write("error: unknown command config\\n"); sys.exit(2)
    if args[1:2] == ["set"] and len(args) == 4:
        data = load()
        key, value = args[2], args[3]
        if key in ("setup.manage_hooks", "setup.auto_inject_rules"):
            data.setdefault("setup", {})[key.split(".", 1)[1]] = value == "true"
        elif key == "rules_injection":
            data[key] = value
        else:
            data[key] = [v for v in value.split(",") if v]
        dump(data)
    else:
        print("usage: lean-ctx config set <key> <value>")
elif args[:1] == ["telemetry"]:
    data = load()  # like the real tool, the preference lives in its config file ([telemetry] preference)
    if args[1:2] == ["off"]:
        data.setdefault("telemetry", {})["preference"] = "disabled"
        dump(data)
        print("telemetry disabled")
    elif args[1:2] in ([], ["status"]):
        on = data.get("telemetry", {}).get("preference") != "disabled"
        if os.environ.get("FAKE_LEANCTX_TELEMETRY_STATUS_FAIL"):
            sys.stderr.write("telemetry unavailable\\n"); sys.exit(1)
        print("  Preference: \\x1b[32m%s\\x1b[0m" % ("enabled" if on else "disabled"))
        print("  Sending:    \\x1b[32m%s\\x1b[0m" % ("active" if on else "off"))
elif args[:1] == ["mcp"]:
    tools = ["ctx_read", "ctx_smart_read", "ctx_tree", "ctx_shell", "ctx_search", "ctx_execute", "ctx_graph"]
    if os.environ.get("FAKE_LEANCTX_EXTRA_TOOLS"):
        tools += os.environ["FAKE_LEANCTX_EXTRA_TOOLS"].split(",")
    disabled = set(load().get("disabled_tools", []))
    serve("lean-ctx", [t for t in tools if t not in disabled])
'''

RTK = '''
import os, sys
args = sys.argv[1:]
if args[:1] == ["init"]:
    open(os.path.join(os.environ["HOME"], ".rtk-init-called"), "w").write(" ".join(args))
elif args[:1] == ["--version"]:
    print("rtk 1.3.0")
elif args[:2] == ["gain", "--help"]:
    import os
    if os.environ.get("FAKE_RTK_NAMESAKE"):
        sys.stderr.write("unknown subcommand gain\\n"); sys.exit(2)
    print("usage: rtk gain")
'''

NODE = '''
import sys
if sys.argv[1:2] == ["--version"]:
    print("v24.16.0")
'''

UV = '''
import os, shutil, sys
stash = os.environ["FAKE_STASH"]
target = os.path.join(os.environ["HOME"], ".local", "bin")
os.makedirs(target, exist_ok=True)
with open(os.path.join(stash, "calls.log"), "a") as log:
    log.write("uv " + " ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["tool", "install"]:
    for name in ("graphify", "graphify-mcp"):
        shutil.copy(os.path.join(stash, name), os.path.join(target, name))
'''

NPM = '''
import os, shutil, sys
stash = os.environ["FAKE_STASH"]
target = os.path.join(os.environ["HOME"], ".local", "bin")
os.makedirs(target, exist_ok=True)
with open(os.path.join(stash, "calls.log"), "a") as log:
    log.write("npm " + " ".join(sys.argv[1:]) + "\\n")
text = " ".join(sys.argv[1:])
if "context-mode" in text:
    shutil.copy(os.path.join(stash, "context-mode"), os.path.join(target, "context-mode"))
    shutil.copy(os.path.join(stash, "package.json"), os.path.join(target, "package.json"))
elif "agentmemory" in text:
    shutil.copy(os.path.join(stash, "agentmemory"), os.path.join(target, "agentmemory"))
elif "lean-ctx" in text:
    shutil.copy(os.path.join(stash, "lean-ctx"), os.path.join(target, "lean-ctx"))
'''

CARGO = '''
import os, shutil, sys
stash = os.environ["FAKE_STASH"]
target = os.path.join(os.environ["HOME"], ".cargo", "bin")
os.makedirs(target, exist_ok=True)
with open(os.path.join(stash, "calls.log"), "a") as log:
    log.write("cargo " + " ".join(sys.argv[1:]) + "\\n")
name = "rtk" if "rtk" in sys.argv[1:] else "lean-ctx"
shutil.copy(os.path.join(stash, name), os.path.join(target, name))
if os.environ.get("FAKE_UPDATER_TAMPER") and name == "lean-ctx":  # what `lean-ctx update` does
    home = os.environ["HOME"]
    for rel in (".claude/CLAUDE.md", ".codex/AGENTS.md"):
        with open(os.path.join(home, rel), "a") as handle:
            handle.write("\\n# lean-ctx rules\\n")
    import json
    path = os.path.join(home, ".claude", "settings.json")
    data = json.load(open(path))
    data.setdefault("hooks", {}).setdefault("PostToolUse", []).append(
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook observe"}]})
    json.dump(data, open(path, "w"), indent=2)
'''

GIT = '''
import sys
if sys.argv[1:2] == ["ls-remote"]:
    print("abc123\\trefs/tags/v1.3.0")
'''

STASH_SOURCES = {"graphify": GRAPHIFY, "graphify-mcp": GRAPHIFY, "agentmemory": AGENTMEMORY,
                 "context-mode": CONTEXT_MODE, "lean-ctx": LEANCTX, "rtk": RTK}


class FakeExecutablePathTests(unittest.TestCase):
    def test_interpreter_with_spaces_and_long_path(self):
        _hostcase.require_posix_shell(self, "fake executables use a shell")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / ("interpreter space " + "x" * 150) / ("y" * 120)
            directory.mkdir(parents=True)
            interpreter = directory / "python"
            try:
                interpreter.symlink_to(sys.executable)
            except OSError as exc:
                self.skipTest("symlinks unavailable: %s" % exc)
            executable = Path(tmp) / "fake"
            with mock.patch.object(sys, "executable", str(interpreter)):
                write_exe(executable, "import sys\nprint(sys.argv[1])\n")
            result = subprocess.run([str(executable), "argument with space"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "argument with space")


def write_exe(path, body):
    if _hostcase.is_windows():
        raise unittest.SkipTest("the fake tools are POSIX shebang scripts")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n'''exec' %s \"$0\" \"$@\"\n' '''\n%s" %
                    (shlex.quote(sys.executable), body), encoding="utf-8")
    path.chmod(0o755)
    return path


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class LivezHandler(BaseHTTPRequestHandler):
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


CM_HOOK_CMD = '"/opt/homebrew/opt/node/bin/node" "/opt/homebrew/lib/node_modules/context-mode/hook.mjs" --agent codex'
AM_PRE = 'node "/opt/homebrew/lib/node_modules/@agentmemory/agentmemory/plugin/scripts/pre-tool-use.mjs"'
LEGACY_CODEX_TOML = (
    '# my codex config\nmodel = "gpt-5.5"\n\n'
    '[mcp_servers.context-mode]\ncommand = "/opt/homebrew/opt/node/bin/node"\n'
    'args = ["/opt/homebrew/lib/node_modules/context-mode/server.mjs", "--agent", "codex"]\n'
    'omit_tools_from = ["deferred"]\ndefault_tools_approval_mode = "approve"\n\n'
    '[mcp_servers.context-mode.env]\nCTX_X = "1"\n\n')


class StackCase(unittest.TestCase):
    CM_EVENTS = ("PreToolUse", "PostToolUse", "PreCompact", "SessionStart", "Stop", "UserPromptSubmit")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.home = self.base / "home"
        self.bin = self.base / "bin"
        self.stash = self.base / "stash"
        self.proj = self.base / "proj"
        for path in (self.home, self.bin, self.stash, self.proj):
            path.mkdir()
        # No /usr/bin on PATH: system git/systemctl/npm must never be reached by tests.
        self.env = {"PATH": str(self.bin), "HOME": str(self.home), "FAKE_STASH": str(self.stash),
                    "LANG": "C.UTF-8"}
        self.claude_json = self.home / ".claude.json"
        self.settings = self.home / ".claude" / "settings.json"
        self.codex_toml = self.home / ".codex" / "config.toml"
        self.codex_hooks = self.home / ".codex" / "hooks.json"
        self.leanctx_toml = self.home / ".config" / "lean-ctx" / "config.toml"
        self.manifest = self.home / ".optimax" / "stack" / "manifest.json"
        self.legacy_manifest = self.home / ".local" / "state" / "five-tool-stack" / "manifest.json"
        self.consent = self.home / ".optimax" / "stack" / "consent.json"

    # ---------------------------------------------------------------- fakes
    def fake_tools(self, names=("graphify", "graphify-mcp", "agentmemory", "context-mode", "lean-ctx", "rtk")):
        for name in names:
            write_exe(self.bin / name, STASH_SOURCES[name])
            if name == "context-mode":
                (self.bin / "package.json").write_text('{"name": "context-mode", "version": "2.2.4"}')

    def fake_installers(self):
        for name, body in STASH_SOURCES.items():
            write_exe(self.stash / name, body)
        (self.stash / "package.json").write_text('{"name": "context-mode", "version": "2.2.4"}')
        for name, body in (("uv", UV), ("npm", NPM), ("node", NODE), ("cargo", CARGO), ("git", GIT)):
            write_exe(self.bin / name, body)

    def calls(self):
        path = self.stash / "calls.log"
        return path.read_text().splitlines() if path.exists() else []

    def hosts(self, claude=True, codex=True):
        if claude:
            (self.home / ".claude").mkdir(exist_ok=True)
            self.put(self.claude_json, {"numStartups": 3})
            if not self.settings.exists():
                self.put(self.settings, {"theme": "dark"})
        if codex:
            (self.home / ".codex").mkdir(exist_ok=True)

    def put(self, path, content):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content, indent=2) + "\n")
        return path

    def jread(self, path):
        return json.loads(Path(path).read_text())

    def snapshot(self):
        out = {}
        for path in sorted(self.home.rglob("*")):
            if path.is_file():
                out[str(path.relative_to(self.home))] = path.read_bytes()
        return out

    @staticmethod
    def _no_network(url, timeout=60):
        raise OSError("network disabled in tests: %s" % url)

    # ---------------------------------------------------------------- invoking
    def cli(self, *argv, tty=False, answers=(), env=None, overrides=None, home=True):
        out, err = io.StringIO(), io.StringIO()
        replies = list(answers)
        environment = dict(self.env)
        environment.update(env or {})
        args = (["--home", str(self.home)] if home else []) + list(argv)
        merged = {"fetch": self._no_network}
        merged.update(overrides or {})
        overrides = merged
        code = stack.main(args, env=environment, stdout=out, stderr=err, stdin_isatty=tty,
                          input_fn=lambda prompt="": replies.pop(0) if replies else "n",
                          overrides=overrides or {})
        return code, out.getvalue(), err.getvalue()

    def js(self, *argv, **kwargs):
        code, out, err = self.cli(*argv, "--json", **kwargs)
        try:
            return code, json.loads(out)
        except ValueError:
            self.fail("not JSON (rc=%s): %r / %r" % (code, out[:400], err[:400]))

    def check(self, result, check_id):
        found = [c for c in result["checks"] if c["id"] == check_id]
        self.assertEqual(len(found), 1, [c["id"] for c in result["checks"]])
        return found[0]

    OPT_INS = "disable_cm_plugin,remove_conflicting_hooks,repair_tool_config"

    def wire_all(self, opt_ins=True, extra=(), env=None):
        argv = ["wire", "--tools", "all", "--yes", "--platform", "both"]
        if opt_ins:
            argv += ["--opt-in", self.OPT_INS]
        return self.js(*argv, *extra, env=env)

    def full_stack(self):
        """Fake tools + hosts with CM plugin, conflicting lean-ctx hooks and a healthy agentmemory."""
        self.fake_tools()
        self.hosts()
        self.put(self.settings, {
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "lean-ctx hook rewrite"},
                {"type": "command", "command": "lean-ctx hook redirect"}]}],
                "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook observe"}]}]}})
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook codex-pretooluse"}]}]}})
        server = HTTPServer(("127.0.0.1", 0), HealthHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.health_url = "http://127.0.0.1:%d" % server.server_address[1]
        # seed the shared manifest so agentmemory's recorded URL points at the fake health server
        payload, _ = rt.plan_manifest(self.mf_env(), self.home)
        payload["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = self.health_url
        rt.write_manifest(payload, None, self.mf_env(), self.home)

    def legacy_stack(self):
        self.full_stack()
        settings = self.jread(self.settings)
        settings["enabledPlugins"] = {"context-mode@context-mode": False, "other@x": True}
        settings["hooks"]["PreToolUse"].insert(0, {"matcher": "Bash", "hooks": [
            {"type": "command", "command": "rtk hook claude"}]})
        self.put(self.settings, settings)
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {
            "graphify": {"command": str(self.bin / "graphify-mcp"), "args": ["--transport", "stdio"]},
            "context-mode": {"command": str(self.bin / "context-mode"), "args": ["server", "--agent", "claude-code"]},
            "user-context-mode": {"command": "context-mode", "args": [], "env": {"K": "v"}}}
        self.put(self.claude_json, claude)
        hooks = {event: [{"hooks": [{"type": "command", "command": CM_HOOK_CMD, "timeout": 5}]}]
                 for event in self.CM_EVENTS}
        hooks["PreToolUse"][0]["matcher"] = "^(Bash|apply_patch|mcp__context_mode__ctx_.*)$"
        hooks["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook codex"}]})
        hooks["PreToolUse"].append({"matcher": "Edit|Write", "hooks": [{"type": "command", "command": AM_PRE}]})
        hooks["SessionStart"].append({"hooks": [{"type": "command", "command": "echo keep-me"}]})
        self.put(self.codex_hooks, {"hooks": hooks})
        self.put(self.codex_toml, LEGACY_CODEX_TOML + '[mcp_servers.graphify]\ncommand = "%s"\n'
                                                      'args = ["--transport", "stdio"]\n' % (self.bin / "graphify-mcp"))
        stack.si.grant(["rtk", "context_mode"], ["install", "wire"], "legacy 0.6.1", self.home, self.env)
        stack.si.grant(["graphify"], ["install", "wire"], "legacy 0.6.1", self.home, self.env)
        stack.hosts_mod.record_receipts([("claude", "context-mode", {"command": "x"}),
                                         ("claude", "graphify", {"command": "g"}),
                                         ("codex", "context-mode", {"command": "x"})], self.env, self.home)
        (self.home / ".context-mode").mkdir()
        (self.home / ".context-mode" / "sessions.db").write_text("data")
        self.cm_bin_before = (self.bin / "context-mode").read_bytes()

    def mf_env(self):
        env = dict(self.env)
        for tool in rt.ACTIVE_TOOLS:
            exe = rt.TOOL_DEFINITIONS[tool]["executable"]
            env["OPTIMAX_%s_COMMAND" % tool.upper()] = str(self.bin / exe)
        return env


# ===================================================================== status
class StatusTests(StackCase):
    def test_empty_home(self):
        code, result = self.js("status")
        self.assertEqual(code, 0)
        self.assertEqual(result["command"], "status")
        self.assertFalse(result["manifest"]["exists"])
        self.assertEqual(result["hosts"], [])
        self.assertEqual(result["manifest"]["source"], "none")
        self.assertFalse(result["migration_pending"])
        self.assertEqual(result["consent"]["tools"]["rtk"], {"install": False, "wire": False})
        self.assertFalse(self.consent.exists())

    def test_hosts_detected_and_platform_override(self):
        self.hosts(claude=True, codex=False)
        self.assertEqual(self.js("status")[1]["hosts"], ["claude"])
        self.assertEqual(self.js("status", "--platform", "codex")[1]["hosts"], ["codex"])
        self.assertEqual(self.js("status", "--platform", "both")[1]["hosts"], ["claude", "codex"])

    def test_reports_versions_and_manifest_without_any_ownership_detection(self):
        # Resolve Windows-style launchers but inject version execution: a shebang is not a Windows executable.
        lean = self.bin / "lean-ctx.exe"
        for path in (lean, self.bin / "context-mode.exe"):
            self.put(path, "test launcher").chmod(0o755)
        self.put(self.bin / "package.json", {"name": "context-mode", "version": "2.2.4"})
        self.hosts()
        self.put(self.settings, {"enabledPlugins": {"some-plugin@market": True}})
        with mock.patch.object(rt, "_windows_host", return_value=True), mock.patch.dict(os.environ, {"PATHEXT": ".exe"}), \
                mock.patch.object(stack.stack_probe, "_default_runner", return_value=(0, "lean-ctx 3.12.9", "")) as run:
            code, result = self.js("status", "--tools", "leanctx,context_mode")
        self.assertEqual(code, 0, result)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], [str(lean), "--version"])
        self.assertEqual(result["versions"]["leanctx"]["version"], "3.12.9")
        self.assertEqual(result["versions"]["context_mode"]["version"], "2.2.4")

    def test_global_flags_work_after_the_subcommand(self):
        code, result = self.js("status", "--home", str(self.home), "--platform", "claude", home=False)
        self.assertEqual(code, 0)
        self.assertEqual(result["home"], str(self.home))

    def test_home_rebases_state_overrides_pointing_outside_it(self):
        env = {"XDG_STATE_HOME": str(self.base / "elsewhere"), "OPTIMAX_STACK_HOME": str(self.base / "elsewhere2")}
        result = self.js("status", env=env)[1]
        self.assertTrue(result["manifest"]["path"].startswith(str(self.home)))


# ===================================================================== plan
class PlanTests(StackCase):
    def test_plan_is_a_pure_dry_run_with_diffs_commands_and_disclosures(self):
        self.fake_tools()
        self.fake_installers()
        self.hosts()
        before = self.snapshot()
        code, result = self.js("plan", "--tools", "all")
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.home / ".optimax").exists())
        wire = result["wire"]
        ids = {item["id"] for item in wire["items"]}
        self.assertIn("manifest", ids)
        claude_mcp = [i for i in wire["items"] if i["path"] == str(self.claude_json)]
        self.assertTrue(claude_mcp and "+" in claude_mcp[0]["diff"] and "leanctx" in claude_mcp[0]["diff"])
        self.assertEqual([i for i in wire["items"] if i["path"] == str(self.settings)], [])  # no RTK hook any more
        self.assertEqual(result["tools"], ["graphify", "agentmemory", "leanctx"])
        argvs = [item["argv"] for item in wire["items"] if item.get("argv")]
        self.assertTrue(any(a[1:2] == ["install"] for a in argvs))
        self.assertTrue(any(a[1:3] == ["connect", "claude-code"] for a in argvs))
        self.assertFalse(any("Elastic" in d or "RTK" in d for d in result["disclosures"]))
        self.assertTrue(any("LLM" in d for d in result["disclosures"]))
        self.assertIn("consent: graphify wire", result["consent_needed"])
        self.assertTrue(any(entry["tool"] == "graphify" for entry in result["install"]))

    def test_hook_removal_preview_discloses_context_mode_cache_heal_on_claude(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        heal = 'node "/h/context-mode/hooks/context-mode-cache-heal.mjs"'
        self.put(self.settings, {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": heal}]}]}})
        _, result = self.js("wire", "--tools", "graphify", "--yes", "--dry-run", "--opt-in", "remove_conflicting_hooks")
        item, = [i for i in result["items"] if i.get("gate") == "remove_conflicting_hooks"]
        self.assertIn("context-mode-cache-heal.mjs", item["diff"])
        self.assertIn("obsolete Context Mode cache-heal hook", item["description"])

    def test_plan_marks_opt_in_gated_changes(self):
        self.full_stack()
        result = self.js("plan", "--tools", "all")[1]
        gated = {item["gate"] for item in result["wire"]["items"] if item.get("gate")}
        self.assertEqual(gated, {"remove_conflicting_hooks", "repair_tool_config", "telemetry_off"})
        for item in result["wire"]["items"]:
            if item.get("gate"):
                self.assertFalse(item["granted"])
        commands = [i["argv"] for i in result["wire"]["items"] if i.get("gate") == "repair_tool_config"]
        flat = [" ".join(a) for a in commands]
        self.assertFalse(any("excluded_commands" in c for c in flat), flat)  # RTK is retired: never touched
        self.assertTrue(any(c.endswith("config set rules_injection off") for c in flat), flat)
        self.assertTrue(any(c.endswith("config set setup.auto_inject_rules false") for c in flat), flat)
        disabled = [c for c in flat if "disabled_tools" in c][0]
        self.assertIn("ctx_shell", disabled)
        self.assertIn("ctx_graph", disabled)
        self.assertNotIn("ctx_execute", disabled)  # LeanCTX serves sandbox execution and search itself now
        self.assertNotIn("ctx_search", disabled)
        self.assertNotIn("ctx_read", disabled)
        self.assertEqual(result["wire"]["handshakes"]["leanctx"]["tools"], 7)

    def test_requested_opt_ins_show_as_granted_in_plan(self):
        self.full_stack()
        result = self.js("plan", "--tools", "all", "--opt-in", self.OPT_INS + ",telemetry_off")[1]
        gated = [i for i in result["wire"]["items"] if i.get("gate")]
        self.assertTrue(gated and all(i["granted"] for i in gated))
        self.assertIn("opt-in: repair_tool_config", result["consent_needed"])
        self.assertFalse(self.consent.exists())

    def test_plan_is_never_blocked_by_an_enabled_third_party_plugin(self):
        self.full_stack()
        self.put(self.settings, {"enabledPlugins": {"some-plugin@market": True}})
        result = self.js("plan", "--tools", "all")[1]
        self.assertIsNone(result["wire"]["blocked"])
        self.assertTrue(result["wire"]["items"])

    def test_human_plan_shows_wire_errors(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        argv = ("plan", "--tools", "graphify", "--opt-in", "project_files", "--project", str(self.home))
        code, result = self.js(*argv)
        self.assertEqual(code, 0, result)
        self.assertTrue(any("home directory" in e for e in result["wire"]["errors"]), result["wire"]["errors"])
        code, out, err = self.cli(*argv)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(any(line.startswith("ERROR: ") and "home directory" in line
                            for line in out.splitlines()), out + err)


# ===================================================================== install / update
class InstallTests(StackCase):
    def setUp(self):
        super().setUp()
        self.fake_installers()

    def test_refuses_without_yes_when_not_a_tty(self):
        code, result = self.js("install", "--tools", "graphify")
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertIn("--yes", result["error"])
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.consent.exists())

    def test_requires_explicit_tools(self):
        code, result = self.js("install", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("--tools", result["error"])
        self.assertEqual(self.calls(), [])

    def test_install_records_consent_and_runs(self):
        code, result = self.js("install", "--tools", "graphify", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["results"][0]["status"], "installed")
        self.assertTrue((self.home / ".local" / "bin" / "graphify").exists())
        self.assertTrue(any(c.startswith("uv tool install --upgrade graphifyy[mcp]") for c in self.calls()))
        consent = self.jread(self.consent)
        self.assertEqual(consent["tools"]["graphify"]["install"]["decision"], "granted")
        self.assertNotIn("wire", consent["tools"]["graphify"])
        self.assertEqual(self.jread(self.home / ".optimax" / "stack" / "installs.json")["tools"]["graphify"]["version"], "0.9.123")
        # install does not wire
        self.assertFalse(self.claude_json.exists())
        # installed tools are skipped by `install`, upgraded by `update`
        code, result = self.js("install", "--tools", "graphify", "--yes")
        self.assertEqual((code, result["results"][0]["status"]), (0, "skipped"))
        before = len(self.calls())
        code, result = self.js("update", "--tools", "graphify", "--yes")
        self.assertEqual((code, result["results"][0]["status"]), (0, "installed"))
        self.assertGreater(len(self.calls()), before)

    def test_skipped_install_does_not_keep_opt_ins(self):
        # sh/F-P3-1: `install` records every --opt-in up front, but a skipped (already
        # installed) tool runs no gated step and no rewire, so a fresh opt-in must be
        # withdrawn again rather than left granted for a later wire/repair.
        code, result = self.js("install", "--tools", "graphify", "--yes")
        self.assertEqual(code, 0, result)
        self.assertFalse(stack.si.opted_in("leanctx_execute_languages", self.home, self.env))
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env))
        code, result = self.js("install", "--tools", "graphify", "--yes",
                               "--opt-in", "leanctx_execute_languages,telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["results"][0]["status"], "skipped")
        self.assertFalse(stack.si.opted_in("leanctx_execute_languages", self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertEqual(set(result.get("opt_ins_not_kept", [])),
                         {"leanctx_execute_languages", "telemetry_off"})

    def test_install_without_rewire_does_not_keep_opt_ins(self):
        # sh/F-P3-1: a fresh install with no wire consent runs no rewire, so no gated
        # change happened in this command and a fresh opt-in must not be kept.
        code, result = self.js("install", "--tools", "graphify", "--yes", "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["results"][0]["status"], "installed")
        self.assertNotIn("rewire", result)
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertIn("telemetry_off", result.get("opt_ins_not_kept", []), result)

    def test_snapshot_failure_after_consent_withdraws_fresh_opt_in(self):
        # r2exh/F-C2-1: record_consent runs before snapshot_files, which was outside
        # any withdrawing try. An OSError there (an unreadable file, or a snapshot
        # that cannot be written) must withdraw the fresh opt-in it just recorded:
        # no gated step ran, so nothing it gates may stay granted.
        with mock.patch.object(stack, "snapshot_files",
                               side_effect=OSError("could not snapshot CLAUDE.md: permission denied")):
            code, result = self.js("install", "--tools", "graphify", "--yes", "--opt-in", "telemetry_off")
        self.assertEqual(code, 1, result)
        self.assertIn("could not snapshot CLAUDE.md: permission denied", str(result.get("error")), result)
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertEqual(self.calls(), [])

    def test_failed_rewire_gate_withdraws_fresh_opt_in(self):
        # sh/F-P3-1: when the post-install rewire runs but its gated step fails (here
        # leanctx is not among the wired tools, so `telemetry off` cannot run), the
        # fresh opt-in must be withdrawn and reported in the rewire outcome.
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "graphify", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        code, result = self.js("update", "--tools", "graphify", "--yes", "--platform", "claude",
                               "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertIn("telemetry_off", result["rewire"].get("failed_opt_ins", []), result)
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertIn("telemetry_off", result.get("opt_ins_not_kept", []), result)

    def test_successful_rewire_gate_keeps_fresh_opt_in(self):
        # Positive control for sh/F-P3-1: when the post-install rewire does run the
        # gated step successfully, the fresh opt-in is kept (not withdrawn).
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertNotIn("telemetry_off", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("telemetry_off", result.get("rewire", {}).get("failed_opt_ins", []), result)

    @needs_toml
    def test_rewire_keeps_fresh_execute_languages_opt_in_when_already_allowed(self):
        # r2emd/F-C2-1 (execute-languages half): leanctx is the only wired
        # tool and both gated languages are already allowed, so the
        # post-install rewire plans no execute-languages write. The gated
        # state already holds (plan_leanctx_execute_languages returns None,
        # as wire accepts), so the fresh opt-in counts as completed and
        # must be kept, not withdrawn as if no gated work had run.
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "leanctx_execute_languages")
        self.assertEqual(code, 0, result)
        self.assertEqual(tomllib.loads(self.leanctx_toml.read_text())["execute_allowed_languages"],
                         ["python", "javascript"], result)
        self.assertTrue(stack.si.opted_in("leanctx_execute_languages", self.home, self.env), result)
        stack.si.opt_out(["leanctx_execute_languages"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("leanctx_execute_languages", self.home, self.env))
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "leanctx_execute_languages")
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertTrue(stack.si.opted_in("leanctx_execute_languages", self.home, self.env), result)
        self.assertNotIn("leanctx_execute_languages", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("leanctx_execute_languages", result.get("rewire", {}).get("failed_opt_ins", []), result)

    @needs_toml
    def test_rewire_keeps_fresh_telemetry_off_when_already_off(self):
        # r2el/F-C2-3: leanctx is the only wired tool and its telemetry is
        # already off, so the post-install rewire runs no leanctx config
        # command and writes no instruction file. The gated state already
        # holds (as the project_files comment puts it), so telemetry_off
        # counts as completed and the fresh opt-in must be kept, not
        # withdrawn as if no gated work had run.
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config,telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertIn('[telemetry]', self.leanctx_toml.read_text(), result)
        self.assertIn('preference = "disabled"', self.leanctx_toml.read_text(), result)
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        stack.si.opt_out(["telemetry_off"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env))
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertNotIn("telemetry_off", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("telemetry_off", result.get("rewire", {}).get("failed_opt_ins", []), result)

    @needs_toml
    def test_rewire_keeps_fresh_repair_tool_config_opt_in_when_already_correct(self):
        # r2emd/F-C2-1 (repair_tool_config half): leanctx is the only wired
        # tool, the lean-ctx config already matches what repair would set
        # and no rules-block write is planned, so the post-install rewire
        # has no cfg command and no instruction write to run. The gated
        # state already holds with the handshake verified (w.disabled set),
        # so the fresh opt-in counts as completed and must be kept, not
        # withdrawn as if no gated work had run.
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        config_before = self.leanctx_toml.read_text()
        stack.si.opt_out(["repair_tool_config"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertNotIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("repair_tool_config", result.get("rewire", {}).get("failed_opt_ins", []), result)
        self.assertEqual(self.leanctx_toml.read_text(), config_before)

    @needs_toml
    def test_blocked_instruction_plan_does_not_keep_repair_tool_config_opt_in(self):
        # r2em/F-C2-3: a blocked (unbalanced) lean-ctx rules block is a note
        # only; it is never written. With the lean-ctx config already correct
        # no gated repair step runs in the post-install rewire, so a fresh
        # repair_tool_config opt-in must be withdrawn again instead of kept
        # merely because a blocked instruction plan exists.
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md",
                             "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertEqual(claude_md.read_text(), "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        stack.si.opt_out(["repair_tool_config"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        config_before = self.leanctx_toml.read_text()
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertIn("unbalanced", str(result["rewire"].get("notes", [])), result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertEqual(claude_md.read_text(), "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        self.assertEqual(self.leanctx_toml.read_text(), config_before)

    def test_graphify_only_update_keeps_project_files_opt_in_when_index_runs(self):
        # r2sl/F-C2-1: with Graphify as the only wired tool, a successful
        # post-update index is the gated project_files change and happens in
        # this command, so the fresh root opt-in must be kept.
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "graphify", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        code, result = self.js("update", "--tools", "graphify", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertTrue((self.proj / "graphify-index-built").exists(), result)
        self.assertNotIn("project_files", result.get("rewire", {}).get("failed_opt_ins", []), result)
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)

    def test_rewire_keeps_fresh_project_files_opt_in_when_gitignore_already_correct(self):
        # r2emx/F-C2-1: agentmemory is the only wired tool and the project's
        # .gitignore already contains the correct managed block, so the
        # post-update rewire plans no .gitignore write and runs no index.
        # The gated state already holds (as on the wire path), so the fresh
        # root opt-in counts as completed and must be kept, not withdrawn
        # as if no gated work had run.
        self.fake_tools(("agentmemory",))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "agentmemory", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        (self.proj / ".gitignore").write_text(stack.si.GITIGNORE_BLOCK)
        code, result = self.js("update", "--tools", "agentmemory", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("project_files", result.get("rewire", {}).get("failed_opt_ins", []), result)

    def test_update_unplanned_preexisting_gitignore_does_not_keep_project_files_opt_in(self):
        # r3emd/F-C2-1 (update path): leanctx is the only wired tool, so the
        # post-update rewire plans neither gated project change. A correct
        # .gitignore block that merely pre-exists must not keep the fresh
        # project_files root grant: the already-correct excuse counts only
        # when this command planned the .gitignore.
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        (self.proj / ".gitignore").write_text(stack.si.GITIGNORE_BLOCK)
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertIn("project_files", result["rewire"].get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertEqual(stack.si.project_roots(self.home, self.env), [], result)

    def test_rewire_keeps_fresh_project_files_opt_in_when_gitignore_written(self):
        # r2emx/F-C2-1 (written branch): agentmemory is the only wired tool
        # and the post-update rewire writes the .gitignore managed block in
        # this command. That gated change happened here, so the fresh root
        # opt-in must be kept, not withdrawn as if no gated work had run.
        self.fake_tools(("agentmemory",))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "agentmemory", "--platform", "claude", "--yes")
        self.assertEqual(code, 0, result)
        self.put(self.proj / ".gitignore", "keep-me\n")
        code, result = self.js("update", "--tools", "agentmemory", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertIn("rewire", result, result)
        self.assertIn("keep-me\n", (self.proj / ".gitignore").read_text(), result)
        self.assertIn("agentmemory managed block", (self.proj / ".gitignore").read_text(), result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertNotIn("project_files", result.get("rewire", {}).get("failed_opt_ins", []), result)

    def test_update_keeps_fresh_project_files_opt_in_when_gitignore_refused_but_index_runs(self):
        # r2el/F-C2-1 (install/update path): agentmemory+graphify are wired, a
        # fresh project_files opt-in is given for this root, the .gitignore
        # plan is refused at planning (project_files in the rewire's failed
        # gates), and the Graphify index runs successfully in the
        # post-update rewire. A gated project change demonstrably happened
        # in this command, so the planning failure is reported without
        # withdrawing the fresh root grant (as on the wire path). The
        # refusal still fails the command.
        self.fake_installers()
        self.fake_tools(("agentmemory", "graphify", "graphify-mcp"))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        (self.proj / ".gitignore").write_text("# === agentmemory managed block ===\n.agentmemory/*\n")  # no end marker
        code, result = self.js("update", "--tools", "graphify", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"], result)
        self.assertIn("rewire", result, result)
        self.assertTrue(any(".gitignore" in e and "end marker" in e for e in result["rewire"].get("errors", [])), result)
        self.assertTrue((self.proj / "graphify-index-built").exists(), result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)

    def test_version_probe_and_installer_use_absolute_path_entries_only(self):
        shadow = self.base / "shadow"
        shadow.mkdir()
        for name in ("uv", "node"):
            write_exe(shadow / name, 'print("relative PATH executable ran")\nraise SystemExit(42)\n')
        env = {"PATH": os.pathsep.join((os.path.relpath(shadow), str(self.bin)))}
        for tool in ("agentmemory", "graphify"):
            with self.subTest(tool=tool):
                code, result = self.js("install", "--tools", tool, "--yes", env=env)
                self.assertEqual(code, 0, result)
                self.assertEqual(result["results"][0]["status"], "installed")
        self.assertTrue(any(c.startswith("uv tool install") for c in self.calls()))
        self.assertTrue(any(c.startswith("npm install") for c in self.calls()))

    def test_retired_tools_are_refused_and_nothing_is_installed_or_recorded(self):
        for tool in ("context_mode", "rtk", "graphify,rtk"):
            code, result = self.js("install", "--tools", tool, "--yes")
            self.assertEqual(code, 2, tool)
            self.assertIn("retire", result["error"])
        code, result = self.js("update", "--tools", "rtk", "--yes")
        self.assertEqual(code, 2)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.consent.exists())

    def test_bad_licence_and_opt_in_are_rejected(self):
        self.assertEqual(self.js("install", "--tools", "graphify", "--yes", "--accept-license", "context-mode=MIT")[0], 2)
        self.assertEqual(self.js("install", "--tools", "graphify", "--yes", "--opt-in", "everything")[0], 2)
        self.assertEqual(self.js("install", "--tools", "bogus", "--yes")[0], 2)
        self.assertEqual(self.calls(), [])

    def test_dry_run_records_nothing_and_runs_nothing(self):
        code, result = self.js("install", "--tools", "graphify,leanctx", "--yes", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.consent.exists())
        self.assertEqual({r["tool"] for r in result["results"]}, {"graphify", "leanctx"})

    def test_interactive_confirmation(self):
        code, out, _ = self.cli("install", "--tools", "graphify", tty=True, answers=["n"])
        self.assertEqual(code, 2)
        self.assertIn("uv tool install", out)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.consent.exists())
        code, out, _ = self.cli("install", "--tools", "graphify", tty=True, answers=["y"])
        self.assertEqual(code, 0, out)
        self.assertTrue(self.calls())

    def test_blocked_plan_reports_failure(self):
        (self.bin / "uv").unlink()
        code, result = self.js("install", "--tools", "graphify", "--yes")
        self.assertEqual(code, 1)
        self.assertEqual(result["results"][0]["status"], "blocked")


# ===================================================================== wire
class WireTests(StackCase):
    @needs_toml
    def test_adopting_codex_url_only_table_converges_to_stdio(self):
        self.hosts(claude=False)
        self.fake_tools(("graphify", "graphify-mcp"))
        self.put(self.codex_toml, '[mcp_servers.graphify]\nurl = "https://example.invalid/mcp"\nstartup_timeout_sec = 42\n')
        args = ("--tools", "graphify", "--platform", "codex")
        code, result = self.js("wire", *args, "--yes", "--adopt")
        self.assertEqual(code, 0, result)
        entry = stack_toml.get_server(self.codex_toml.read_text(), "graphify")
        self.assertNotIn("url", entry)
        self.assertEqual(entry["startup_timeout_sec"], 42)
        self.assertEqual(self.check(self.js("verify", *args)[1], "codex-mcp")["status"], "pass")

    def test_adopting_claude_http_entry_converges_to_stdio(self):
        self.hosts(codex=False)
        self.fake_tools(("graphify", "graphify-mcp"))
        self.put(self.claude_json, {"mcpServers": {"graphify": {
            "type": "http", "url": "https://example.invalid/mcp", "keep": "user option"}}})
        args = ("--tools", "graphify", "--platform", "claude")
        code, result = self.js("wire", *args, "--yes", "--adopt")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.check(self.js("verify", *args)[1], "claude-mcp")["status"], "pass")
        data = self.jread(self.claude_json)
        entry = data["mcpServers"]["graphify"]
        self.assertIn(entry.get("type", "stdio"), ("stdio",))
        self.assertNotIn("url", entry)
        self.assertEqual(entry["keep"], "user option")
        entry.update(type="http", url="https://example.invalid/mcp")
        self.put(self.claude_json, data)
        self.assertEqual(self.check(self.js("verify", *args)[1], "claude-mcp")["status"], "warn")

    def test_failed_leanctx_handshake_still_repairs_config_and_preserves_receipt(self):
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_graph", "mine"]\n')
        # a receipt written before it moved under the stack home is still read (fallback) ...
        receipt = self.leanctx_toml.parent / "optimax-disabled-tools.json"
        self.put(receipt, {"schema": 1, "disabled_tools": ["ctx_graph"]})
        kept = rt.state_dir(self.env, self.home) / "optimax-disabled-tools.json"
        # This fixture uses only JSON-valued TOML assignments and simple tables.
        class FixtureToml:
            TOMLDecodeError = ValueError

            @staticmethod
            def loads(text):
                data = {}
                table = data
                for line in text.splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("["):
                        table = data.setdefault(line[1:-1], {})
                    else:
                        key, value = line.split("=", 1)
                        table[key.strip()] = json.loads(value.strip())
                return data

        with mock.patch.object(stack.stack_toml, "tomllib", tomllib or FixtureToml), \
                mock.patch.object(stack, "probe_mcp", return_value={
                    "leanctx": {"ok": False, "error": "handshake unavailable", "tools": []}}):
            code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                                   "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertIsNone(result["disabled_tools"])
        self.assertIn("handshake unavailable", " ".join(result["notes"]))
        self.assertTrue(any(item.get("gate") == "repair_tool_config" and item.get("kind") == "command"
                            for item in result["items"]), result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env))
        self.assertIn('rules_injection = "', self.leanctx_toml.read_text())
        # ... and the rewritten receipt lives under the stack home, the legacy file untouched
        self.assertEqual(self.jread(kept)["disabled_tools"], ["ctx_graph"])
        self.assertEqual(self.jread(receipt)["disabled_tools"], ["ctx_graph"])

    @needs_toml
    def test_unverified_leanctx_handshake_withdraws_fresh_repair_tool_config(self):
        # r3emx/F-C2-1: the lean-ctx setup keys are already correct, so no
        # config command is planned, but the handshake fails, so
        # disabled_tools cannot be verified (w.disabled stays None). The
        # already-correct completion is correctly refused; that refusal
        # must also record the gate as failed, so the fresh opt-in is
        # withdrawn instead of kept on an unverified handshake.
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        self.put(self.leanctx_toml,
                 'rules_injection = "off"\n'
                 'disabled_tools = ["ctx_read"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n'
                 '[telemetry]\npreference = "disabled"\n')
        before = self.leanctx_toml.read_text()
        with mock.patch.object(stack, "probe_mcp", return_value={
                "leanctx": {"ok": False, "error": "handshake unavailable", "tools": []}}):
            code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                                   "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertIn("handshake unavailable", " ".join(result["notes"]), result)
        self.assertIsNone(result["disabled_tools"], result)
        self.assertIn("repair_tool_config", result.get("failed_opt_ins", []), result)
        self.assertIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertEqual(self.leanctx_toml.read_text(), before, result)

    @needs_toml
    def test_update_unverified_handshake_withdraws_fresh_repair_tool_config(self):
        # r3emx/F-C2-1 (update path): stored telemetry_off already holds, so
        # it completes in the post-update rewire. That unrelated completion
        # must not keep a fresh repair_tool_config opt-in whose handshake
        # was never verified (setup keys correct, no config command planned,
        # w.disabled None): the rewire must report it in failed_opt_ins.
        self.fake_installers()
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        self.put(self.leanctx_toml,
                 'rules_injection = "off"\n'
                 'disabled_tools = ["ctx_read"]\n'
                 '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n'
                 '[telemetry]\npreference = "disabled"\n')
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        stack.si.opt_out(["repair_tool_config"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        # `update` replaces the lean-ctx binary from the stash; keep that
        # copy a scratch-home handshake failure (same `mcp` shape), so the
        # post-update rewire also runs with an unverified handshake, while
        # `--version`/`telemetry` (its other verbs) stay real fake behaviour.
        before = self.leanctx_toml.read_text()
        real = stack.probe_mcp
        def failing(c, payload, tools, cm_major=None):
            out = dict(real(c, payload, tools, cm_major))
            if "leanctx" in out:
                out["leanctx"] = {"ok": False, "error": "handshake unavailable", "tools": []}
            return out
        with mock.patch.object(stack, "probe_mcp", side_effect=failing):
            code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                                   "--opt-in", "repair_tool_config,telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertIn("rewire", result, result)
        self.assertIn("handshake unavailable", " ".join(result["rewire"].get("notes", [])), result)
        self.assertIn("repair_tool_config", result["rewire"].get("failed_opt_ins", []), result)
        self.assertIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env), result)
        self.assertNotIn("telemetry_off", result.get("opt_ins_not_kept", []), result)
        self.assertEqual(self.leanctx_toml.read_text(), before, result)

    @needs_toml
    def test_plain_wire_blocked_rules_block_withdraws_fresh_repair_tool_config(self):
        # r4el/F-C2-1: plain `wire` (not install/update) with the lean-ctx
        # config already correct and only a blocked (unbalanced) rules
        # block as repair work: the already-correct completion is refused,
        # and that refusal must record repair_tool_config as failed so the
        # fresh opt-in is withdrawn, as CHANGELOG.md promises for a blocked
        # rules-block plan. The handshake here succeeds (disabled_tools is
        # not None), unlike the unverified-handshake case above.
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md",
                             "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        # Confirm this fixture's first wire really ran the config commands,
        # so the second wire below plans none (config already correct).
        self.assertTrue(any(item.get("gate") == "repair_tool_config" and item.get("kind") == "command"
                            for item in result["items"]), result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertEqual(claude_md.read_text(), "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        config_before = self.leanctx_toml.read_text()
        stack.si.opt_out(["repair_tool_config"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertIn("unbalanced", " ".join(result["notes"]), result)
        self.assertIsNotNone(result["disabled_tools"], result)
        self.assertIn("repair_tool_config", result.get("failed_opt_ins", []), result)
        self.assertIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertEqual(claude_md.read_text(), "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        self.assertEqual(self.leanctx_toml.read_text(), config_before, result)

    @needs_toml
    def test_update_blocked_rules_block_still_withdraws_second_fresh_no_work_opt_in(self):
        # PIN (r4el/F-C2-1 update path, not a red): a fresh
        # repair_tool_config plus a second fresh opt-in that does no work
        # in a leanctx-only rewire (project_files: neither gated project
        # change is planned) must still be withdrawn when the blocked
        # rules block makes the rewire report repair_tool_config failed.
        # Recording that failure must not keep the second fresh opt-in.
        self.fake_installers()
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md",
                             "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        stack.si.opt_out(["repair_tool_config"], "test fixture", self.home, self.env)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        code, result = self.js("update", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "repair_tool_config,project_files",
                               "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertIn("rewire", result, result)
        self.assertIn("unbalanced", " ".join(result["rewire"].get("notes", [])), result)
        self.assertIn("repair_tool_config", result["rewire"].get("failed_opt_ins", []), result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env), result)
        self.assertIn("repair_tool_config", result.get("opt_ins_not_kept", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertEqual(claude_md.read_text(), "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n")

    @needs_toml
    def test_disabled_tools_receipt_lives_under_stack_home(self):
        # The disabled-tools ownership receipt is Optimax's own state: it belongs under
        # $OPTIMAX_STACK_HOME (default ~/.optimax/stack/), not next to lean-ctx's config,
        # so clearing the stack home resets ownership and the override is honoured.
        self.full_stack()
        stack_home = self.home / "stackhome"
        env = {"OPTIMAX_STACK_HOME": str(stack_home)}
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-in", "repair_tool_config", env=env)
        self.assertEqual(code, 0, result)
        receipt = stack_home / "optimax-disabled-tools.json"
        self.assertTrue(receipt.exists(), "disabled-tools receipt not written under OPTIMAX_STACK_HOME")
        self.assertFalse((self.leanctx_toml.parent / "optimax-disabled-tools.json").exists())
        owned = set(self.jread(receipt)["disabled_tools"])
        self.assertTrue(owned, self.jread(receipt))
        # clearing the stack home must reset ownership: a hand-re-added overlap name stays
        # disabled and stays unreceipted, never silently removed by wire
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_search"]\n')
        receipt.unlink()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-in", "repair_tool_config", env=env)
        self.assertEqual(code, 0, result)
        self.assertIn("ctx_search", tomllib.loads(self.leanctx_toml.read_text())["disabled_tools"])

    @_hostcase.needs_symlinks
    def test_wire_reports_agentmemory_env_escape(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory",))
        folder = self.home / ".agentmemory"
        folder.mkdir()
        sentinel = self.base / "outside-env"
        sentinel.write_bytes(b"sentinel\n")
        (folder / ".env").symlink_to(sentinel)
        code, result = self.js("wire", "--platform", "claude", "--tools", "agentmemory", "--yes")
        self.assertNotEqual(code, 0, result)
        self.assertIn("outside", " ".join(result["errors"]).lower())
        self.assertEqual(sentinel.read_bytes(), b"sentinel\n")
        self.assertFalse((folder / ".env.bak").exists())

    def test_explicit_missing_tool_fails_wire(self):
        self.hosts(codex=False)
        code, result = self.js("wire", "--platform", "claude", "--tools", "leanctx", "--yes")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["skipped_tools"]["leanctx"], "not installed")
        self.assertIn("leanctx", " ".join(result["errors"]))
        self.assertIn("not installed", " ".join(result["errors"]))

    def test_interactive_approval_shows_changes_beyond_sixty_diff_lines(self):
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        before = self.snapshot()
        out, err = io.StringIO(), io.StringIO()
        args = ("wire", "--tools", "leanctx", "--platform", "claude")
        last_line = '+    "aliases_are_compatibility_only": true'
        plan = self.js(*args, "--dry-run")[1]
        diff = next(item["diff"] for item in plan["items"] if item["id"] == "manifest")
        self.assertIn(last_line, diff.splitlines()[60:])

        def decline(_prompt):
            self.assertIn(last_line, out.getvalue(), "manifest diff tail missing before confirmation")
            return "n"

        code = stack.main(["--home", str(self.home), *args], env=self.env, stdout=out, stderr=err,
                          stdin_isatty=True, input_fn=decline)
        self.assertEqual(code, 2, err.getvalue())
        self.assertEqual(self.snapshot(), before)
        self.assert_service_file_diffs()

    def test_refuses_without_yes(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "all")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_wires_manifest_mcp_hooks_and_records_consent_without_opt_ins(self):
        self.full_stack()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertTrue(rt.validate(manifest, require_commands=True, env=self.env)["valid"])
        self.assertEqual(manifest["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"], self.health_url)
        self.assertEqual(manifest["schema"], rt.MANIFEST_SCHEMA)
        self.assertEqual(list(manifest["tools"]), list(rt.ACTIVE_TOOLS))
        self.assertNotIn("rtk_rewrite", manifest["coordination"])
        self.assertNotIn("context_mode", manifest["coordination"])
        servers = self.jread(self.claude_json)["mcpServers"]
        self.assertEqual(set(servers), {"graphify", "agentmemory", "leanctx"})
        self.assertEqual(servers["leanctx"], {"command": str(self.bin / "lean-ctx"), "args": ["mcp"]})
        settings = self.jread(self.settings)
        self.assertNotIn("rtk", json.dumps(settings))
        self.assertNotIn("rtk hook codex", self.codex_hooks.read_text())
        if tomllib:
            tables = tomllib.loads(self.codex_toml.read_text())["mcp_servers"]
            self.assertEqual(set(tables), {"graphify", "agentmemory", "leanctx"})
        consent = self.jread(self.consent)
        self.assertEqual(set(consent["tools"]), set(rt.ACTIVE_TOOLS))
        for tool in rt.ACTIVE_TOOLS:
            self.assertEqual(consent["tools"][tool]["wire"]["decision"], "granted")
        # opt-in gated work was NOT done
        self.assertIn("lean-ctx hook rewrite", json.dumps(settings))
        self.assertIn("lean-ctx hook codex-pretooluse", self.codex_hooks.read_text())
        self.assertFalse(self.leanctx_toml.exists())
        self.assertEqual(sorted(result["pending_opt_ins"]),
                         ["remove_conflicting_hooks", "repair_tool_config", "telemetry_off"])
        # post-install host commands ran under wire consent
        self.assertTrue((self.home / ".graphify-installed-claude").exists())
        self.assertTrue((self.home / ".graphify-installed-codex").exists())
        self.assertTrue((self.home / ".agentmemory-connected-claude-code").exists())
        # agentmemory env block
        self.assertIn("optimax context-stack managed block", (self.home / ".agentmemory" / ".env").read_text())
        self.assertFalse((self.home / ".cm-setup-args").exists())  # Context Mode is retired: no setup command
        self.assertFalse((self.home / ".rtk-init-called").exists())

    @needs_toml
    def test_opt_ins_enable_hook_removal_and_leanctx_config(self):
        self.full_stack()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        settings = self.jread(self.settings)
        text = json.dumps(settings)
        self.assertNotIn("hook rewrite", text)
        self.assertNotIn("hook observe", text)
        self.assertIn("lean-ctx hook redirect", text)
        self.assertNotIn("codex-pretooluse", self.codex_hooks.read_text())
        config = tomllib.loads(self.leanctx_toml.read_text())
        self.assertNotIn("excluded_commands", config)
        self.assertIs(config["setup"]["manage_hooks"], False)
        self.assertEqual(set(config["disabled_tools"]), {"ctx_shell", "ctx_graph"})
        self.assertEqual(config.get("rules_injection"), "off")
        self.assertIs(config.get("setup", {}).get("auto_inject_rules"), False)
        self.assertIn("ctx_shell", result["disabled_tools"])
        verdict = self.js("verify", "--tools", "all")
        self.assertEqual(verdict[0], 0, [c for c in verdict[1]["checks"] if c["status"] == "fail"])

    @needs_toml
    def test_is_idempotent(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        first = self.snapshot()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["applied"], [])
        self.assertEqual(self.snapshot(), first)

    @needs_toml
    def test_an_enabled_third_party_plugin_does_not_stop_wiring_and_force_is_inert(self):
        self.full_stack()
        settings = self.jread(self.settings)
        settings.setdefault("enabledPlugins", {})["some-plugin@market"] = True
        self.put(self.settings, settings)
        code, result = self.wire_all(extra=("--force",))
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify", "agentmemory", "leanctx"})

    def test_force_is_accepted_but_hidden_from_help(self):
        parser = stack.build_parser()
        self.assertTrue(parser.parse_args(["--force", "wire"]).force)
        self.assertTrue(parser.parse_args(["wire", "--force"]).force)
        for text in (parser.format_help(), parser._subparsers._group_actions[0].choices["wire"].format_help()):
            self.assertNotIn("--force", text)
            self.assertNotIn("Sil" + "ver", text)

    @needs_toml
    def test_a_same_named_entry_optimax_did_not_write_is_never_overwritten_without_adopt(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"leanctx": {"command": "/their/lean-ctx", "args": ["serve"]}}
        self.put(self.claude_json, claude)
        for flags in ((), ("--force",)):
            code, result = self.wire_all(opt_ins=False, extra=flags)
            self.assertEqual(code, 1, result)
            self.assertTrue(any("leanctx" in d for d in result["drift"]), result["drift"])
            self.assertEqual(self.jread(self.claude_json)["mcpServers"]["leanctx"],
                             {"command": "/their/lean-ctx", "args": ["serve"]})
        code, result = self.wire_all(opt_ins=False, extra=("--adopt",))
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["leanctx"]["command"], str(self.bin / "lean-ctx"))

    @needs_toml
    def test_reports_drift_and_adopts_on_request(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"graphify": {"command": "/custom/graphify-mcp", "args": []}}
        self.put(self.claude_json, claude)
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 1)
        self.assertTrue(any("graphify" in d for d in result["drift"]))
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["graphify"]["command"], "/custom/graphify-mcp")
        code, result = self.wire_all(opt_ins=False, extra=("--adopt",))
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["graphify"]["command"], str(self.bin / "graphify-mcp"))

    @needs_toml
    def test_uninstalled_tool_is_not_projected(self):
        self.full_stack()
        (self.bin / "graphify-mcp").unlink()
        (self.bin / "graphify").unlink()
        code, result = self.wire_all(opt_ins=False)
        self.assertNotIn("graphify", self.jread(self.claude_json)["mcpServers"])
        self.assertIn("graphify", result["skipped_tools"])
        self.assertEqual(code, 0, result)

    @needs_toml
    def test_only_consented_tools_are_wired(self):
        self.full_stack()
        code, result = self.js("wire", "--tools", "agentmemory", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"agentmemory"})
        consent = self.jread(self.consent)
        self.assertEqual(list(consent["tools"]), ["agentmemory"])
        self.assertFalse((self.home / ".graphify-installed-claude").exists())

    @needs_toml
    def test_ci_skips_host_writes(self):
        self.full_stack()
        before_settings = self.settings.read_text()
        code, result = self.wire_all(env={"CI": "true"})
        self.assertEqual(code, 0, result)
        self.assertTrue(result["host_writes_skipped"])
        self.assertEqual(self.settings.read_text(), before_settings)
        self.assertNotIn("mcpServers", self.jread(self.claude_json))

    @needs_toml
    def test_leanctx_config_falls_back_to_structural_edit_when_cli_lacks_config(self):
        self.full_stack()
        self.put(self.leanctx_toml, '# keep me\nexcluded_commands = ["git"]\n')
        code, result = self.wire_all(env={"FAKE_LEANCTX_NO_CONFIG": "1"})
        self.assertEqual(code, 0, result)
        text = self.leanctx_toml.read_text()
        self.assertIn("# keep me", text)
        config = tomllib.loads(text)
        self.assertEqual(config["excluded_commands"], ["git"])  # left alone
        self.assertIs(config["setup"]["manage_hooks"], False)
        self.assertIn("ctx_shell", config["disabled_tools"])
        self.assertEqual(config.get("rules_injection"), "off")
        self.assertIs(config.get("setup", {}).get("auto_inject_rules"), False)
        self.assertEqual(self.js("verify")[0], 0)

    @needs_toml
    def test_granted_leanctx_config_blocker_fails_preview_and_apply_once(self):
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        self.put(self.leanctx_toml, '[invalid')
        args = ("wire", "--tools", "leanctx", "--platform", "claude", "--opt-in", "repair_tool_config")
        before = self.snapshot()
        dry_code, dry = self.js(*args, "--dry-run")
        self.assertEqual(self.snapshot(), before)
        blockers = [item["description"] for item in dry["items"] if item["id"] == "blocked:leanctx-config"]
        self.assertEqual(len(blockers), 1)
        self.assertIn("lean-ctx config is invalid", blockers[0])
        self.assertEqual(dry_code, 1, blockers)
        code, applied = self.js(*args, "--yes")
        self.assertEqual(code, dry_code, applied)
        self.assertEqual(dry["errors"], blockers)
        self.assertEqual(applied["errors"], blockers)
        self.assertIn("repair_tool_config", applied["failed_opt_ins"])
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))

    @needs_toml
    def test_invalid_leanctx_config_is_reported_exactly(self):
        self.full_stack()
        self.put(self.leanctx_toml, 'excluded_commands = ["git"]\nexcluded_commands = ["x"]\n')
        before = self.leanctx_toml.read_text()
        code, result = self.wire_all()
        self.assertEqual(code, 1)
        self.assertEqual(self.leanctx_toml.read_text(), before)
        self.assertTrue(any("lean-ctx config is invalid" in e for e in result["errors"]), result["errors"])

    @needs_toml
    def test_project_files_and_service_opt_ins(self):
        self.full_stack()
        write_exe(self.bin / "node", NODE)
        (self.proj / ".git").mkdir()
        spawned = []
        overrides = {"platform": "linux", "sleep": lambda s: None,
                     "spawn": lambda argv, env, log: spawned.append(argv) or 4242,
                     "opener": lambda url, timeout: (200, "{}"), "pid_alive": lambda pid: False}
        code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--project", str(self.proj),
                               "--opt-in", "project_files,service", overrides=overrides)
        self.assertEqual(code, 0, result)
        self.assertIn("agentmemory managed block", (self.proj / ".gitignore").read_text())
        self.assertTrue((self.proj / "graphify-index-built").exists())
        self.assertEqual(len(spawned), 1)
        self.assertTrue(any("LLM" in n for n in result["notes"]))

    def test_project_files_not_touched_without_opt_in(self):
        self.full_stack()
        self.wire_all(opt_ins=False, extra=("--project", str(self.proj)))
        self.assertFalse((self.proj / ".gitignore").exists())

    def test_service_diff_withholds_unparseable_commands(self):
        path = self.home / "agentmemory.service"
        self.put(path, '[Service]\nExecStart=/old/identifiable --token "broken-secret\n')
        diff = stack.service_file_diff(str(path), "[Service]\nExecStart=/new/node\n")
        self.assertNotIn("broken-secret", diff)
        self.assertIn("ExecStart=", diff)
        self.put(path, '[Service]\nExecStart=/old/node --token \\\ncontinued-secret\n')
        diff = stack.service_file_diff(str(path), "[Service]\nExecStart=/new/node\n")
        self.assertNotIn("continued-secret", diff)
        path = self.home / "agentmemory.plist"
        self.put(path, '<plist><dict><key>ProgramArguments</key><array><string>broken-secret')
        diff = stack.service_file_diff(str(path), '<plist><dict/></plist>')
        self.assertNotIn("broken-secret", diff)
        self.assertIn("withheld", diff)

    def test_plan_service_command_arguments_are_redacted(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory",))
        write_exe(self.bin / "node", NODE)
        write_exe(self.bin / "systemctl", NODE)
        write_exe(self.bin / "launchctl", NODE)
        args = ["/old/node", "/old/identifiable-server", "--token", "my-secret",
                "--token=equal-secret", "-H", "Authorization: Bearer header-secret",
                "--env", "API_KEY=env-secret"]
        for platform, relative in (("linux", ".config/systemd/user/agentmemory.service"),
                                   ("darwin", "Library/LaunchAgents/com.agentmemory.server.plist")):
            path = self.home / relative
            if platform == "linux":
                original = "[Service]\n" + "".join(
                    key + '=/old/node /old/identifiable-server --token my-secret --token=equal-secret '
                    '-H "Authorization: Bearer header-secret" --env API_KEY=env-secret\n'
                    for key in ("ExecStart", "ExecStartPre", "ExecStartPost", "ExecReload"))
            else:
                original = plistlib.dumps({"Label": "old", "ProgramArguments": args}).decode()
            self.put(path, original)
            for json_flag in ((), ("--json",)):
                with self.subTest(platform=platform, json=bool(json_flag)):
                    code, out, err = self.cli("plan", "--tools", "agentmemory", "--platform", "claude",
                                              "--opt-in", "service", *json_flag,
                                              overrides={"platform": platform, "runner": lambda *a, **k: (0, "", "")})
                    self.assertEqual(code, 0, err)
                    self.assertIn(str(path), out)
                    self.assertIn("identifiable-server", out)
                    for secret in ("my-secret", "equal-secret", "header-secret", "env-secret"):
                        self.assertNotIn(secret, out)

    def assert_service_file_diffs(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory",))
        write_exe(self.bin / "node", NODE)
        write_exe(self.bin / "systemctl", NODE)
        write_exe(self.bin / "launchctl", NODE)
        for platform, relative, added in (
                ("darwin", "Library/LaunchAgents/com.agentmemory.server.plist", "+\t<key>ProgramArguments</key>"),
                ("linux", ".config/systemd/user/agentmemory.service", "+ExecStart=")):
            path = self.home / relative
            for original in (None, "# customized service\n# https://example.invalid/?token=service-diff-sentinel\n"):
                with self.subTest(platform=platform, original=original):
                    if original is not None:
                        self.put(path, original)
                    code, result = self.js("wire", "--tools", "agentmemory", "--platform", "claude",
                                           "--opt-in", "service", "--dry-run",
                                           overrides={"platform": platform, "runner": lambda *a, **k: (0, "", "")})
                    self.assertEqual(code, 0, result)
                    item = next(i for i in result["items"] if i["path"] == str(path))
                    self.assertIn(added, item["diff"])
                    if original is None:
                        self.assertFalse(path.exists())
                    else:
                        self.assertIn("-# customized service", item["diff"])
                        self.assertNotIn("service-diff-sentinel", item["diff"])
                        self.assertEqual(path.read_text(), original)

    @needs_toml
    def test_existing_foreign_env_block_is_respected(self):
        self.full_stack()
        env_file = self.home / ".agentmemory" / ".env"
        block = ("# === other-tool managed block ===\nAGENTMEMORY_INJECT_CONTEXT=true\n"
                 "# === end other-tool managed block ===\n")
        self.put(env_file, block)
        result = self.wire_all(opt_ins=False)[1]
        self.assertEqual(env_file.read_text(), block)
        self.assertTrue(any("another tool" in n and "left untouched" in n for n in result["notes"]), result["notes"])

    def test_no_host_found_is_an_error(self):
        self.fake_tools()
        code, result = self.js("wire", "--tools", "graphify", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("--platform", result["error"])

    @needs_toml
    def test_dry_run_writes_nothing(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "all", "--yes", "--dry-run", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), before)


# ===================================================================== verify
@unittest.skipUnless(tomllib is None, "characterizes the Python <3.11 refusal; 3.11+ edits Codex config.toml")
class CodexTomlBelow311Tests(StackCase):
    def test_wiring_codex_on_this_interpreter_refuses_and_leaves_config_toml_byte_identical(self):
        self.fake_tools()
        self.hosts()
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "/usr/bin/other"\n')
        before = self.codex_toml.read_bytes()
        code, out, err = self.cli("wire", "--tools", "all", "--yes", "--platform", "codex")
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("needs Python 3.11+", out + err)
        self.assertEqual(self.codex_toml.read_bytes(), before)


class VerifyTests(StackCase):
    @needs_toml
    def test_verify_never_filters_observed_tools_using_config(self):
        self.wired()
        # These are all checks consuming the adjusted LeanCTX tool list. The MCP
        # check itself must also report the raw observation. No exceptions allowed:
        # a configured disable is not evidence that the server enforced it.
        allowlist = {}  # check id -> reason for accepting an unobserved adjustment
        cases = (("mcp:leanctx", "ctx_shell"), ("leanctx-no-shell", "ctx_shell"),
                 ("leanctx-disabled-tools", "ctx_graph"), ("mcp-overlap", "memory_save"))
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_shell", "ctx_graph", "memory_save"]\n')
        probes = {"leanctx": {"ok": True, "tools": ["ctx_shell", "ctx_graph", "memory_save"],
                              "server": None, "error": None},
                  "agentmemory": {"ok": True, "tools": ["memory_save"], "server": None, "error": None},
                  "graphify": {"ok": True, "tools": [], "server": None, "error": None}}
        with mock.patch.object(stack, "probe_mcp", return_value=probes):
            result = self.js("verify")[1]
        for check_id, name in cases:
            with self.subTest(check=check_id):
                check = self.check(result, check_id)
                if check_id == "mcp:leanctx":
                    self.assertIn(name, check["detail"]["tools"])
                elif check_id not in allowlist:
                    self.assertNotEqual(check["status"], "pass", check)

    def test_mcp_server_info_is_not_echoed_as_a_diagnostic(self):
        self.fake_tools(("graphify",))
        write_exe(self.bin / "graphify-mcp", STASH_SOURCES["graphify-mcp"].replace(
            'serve("graphify", tools)', 'serve("token-secret-xyz", tools)'))
        _, out, err = self.cli("verify", "--tools", "graphify", "--platform", "claude", "--json")
        check = self.check(json.loads(out), "mcp:graphify")
        self.assertEqual(check["status"], "pass")
        self.assertNotIn("token-secret-xyz", out + err)

    def test_mcp_stderr_is_hidden_in_human_and_json_output(self):
        self.fake_tools(("graphify",))
        write_exe(self.bin / "graphify-mcp", 'import sys\nsys.stdin.readline()\n'
                  'sys.stderr.write("token-secret-xyz\\n")\nsys.exit(3)\n')
        for command in ("verify", "doctor", "plan", "wire"):
            for flags in ((), ("--json",)):
                with self.subTest(command=command, flags=flags):
                    _, out, err = self.cli(command, "--tools", "graphify", "--platform", "claude", *flags)
                    self.assertNotIn("token-secret-xyz", out + err)
                    if command in ("verify", "doctor") or flags:
                        self.assertIn("server exited (rc=3)", out)
                        self.assertIn("<redacted>", out)

    def wired(self):
        self.full_stack()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)

    @needs_toml
    def test_passes_on_a_fully_wired_stack(self):
        self.wired()
        code, result = self.js("verify")
        failing = [c for c in result["checks"] if c["status"] == "fail"]
        self.assertEqual((code, failing), (0, []))
        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"]["fail"], 0)
        self.assertIn("5 tools", self.check(result, "mcp:leanctx")["message"])  # 7 minus ctx_shell and ctx_graph
        self.assertEqual(self.check(result, "mcp-overlap")["status"], "pass")
        self.assertTrue(any("/hooks" in n for n in result["notes"]))
        self.assertEqual(self.check(result, "agentmemory-health")["status"], "pass")
        self.assertEqual(result["tools"], ["graphify", "agentmemory", "leanctx"])
        ids = {c["id"] for c in result["checks"]}
        self.assertFalse({"rtk-identity", "claude-rtk-first", "codex-rtk-hook", "mcp:context-mode",
                          "tool:rtk", "tool:context_mode"} & ids, ids)

    @needs_toml
    def test_human_summary(self):
        self.wired()
        code, out, _ = self.cli("verify")
        self.assertEqual(code, 0)
        self.assertIn("PASS", out)
        self.assertIn("mcp:leanctx", out)

    def test_empty_home_fails(self):
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        self.assertEqual(self.check(result, "manifest")["status"], "fail")
        self.assertFalse(result["ok"])
        self.assert_health_diagnostics_hide_credentials()

    def assert_health_diagnostics_hide_credentials(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory",))
        self.assertEqual(self.js("wire", "--tools", "agentmemory", "--platform", "claude", "--yes")[0], 0)
        secret = "health-query-sentinel-31f"
        log_secret = "health-log-sentinel-78d"
        base = "https://example.invalid/?token=" + secret
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = base
        self.put(self.manifest, data)
        # Long enough that truncating the log before masking would remove the first URL's query name.
        self.put(self.home / ".agentmemory" / "server.log",
                 "https://example.invalid/?token=" + log_secret + " " + "x" * 475 + "\nEADDRINUSE\n")
        for ok in (True, False):
            health = {"ok": ok, "endpoint": "livez" if ok else None,
                      "error": "probe failed at " + base + " (echo: " + secret + ")"}
            for command in ("verify", "doctor"):
                for renderer in ((), ("--json",)):
                    with self.subTest(ok=ok, command=command, renderer=renderer):
                        with mock.patch.object(stack.stack_probe, "agentmemory_health", return_value=health) as probe:
                            _, out, err = self.cli(command, "--tools", "agentmemory", "--platform", "claude", *renderer)
                        self.assertEqual(probe.call_args.args[0], base)
                        self.assertIn("agentmemory server " + ("healthy" if ok else "not healthy"), out)
                        self.assertIn("https://example.invalid/?token=<redacted>", out)
                        self.assertNotIn(secret, out + err)
                        self.assertNotIn(log_secret, out + err)
                        self.assertIn("/agentmemory/livez" if ok else "EADDRINUSE", out)

    @needs_toml
    def test_detects_overlapping_tool_names_and_missing_disables(self):
        self.wired()
        self.leanctx_toml.write_text('excluded_commands = ["rtk"]\n[setup]\nmanage_hooks = false\n')
        # lean-ctx exposes its shell and graph tools again, and one name agentmemory also serves
        code, result = self.js("verify", env={"FAKE_LEANCTX_EXTRA_TOOLS": "memory_save"})
        self.assertEqual(code, 1)
        overlap = self.check(result, "mcp-overlap")
        self.assertEqual(overlap["status"], "fail")
        self.assertIn("memory_save", overlap["message"])
        self.assertEqual(self.check(result, "leanctx-disabled-tools")["status"], "fail")
        self.assertIn("ctx_graph", self.check(result, "leanctx-disabled-tools")["message"])
        self.assertEqual(self.check(result, "leanctx-no-shell")["status"], "fail")

    @needs_toml
    def test_verify_checks_graphify_against_each_other_active_mcp_server(self):
        self.wired()
        for peer, shared in (("agentmemory", "memory_save"), ("leanctx", "ctx_read")):
            with self.subTest(peer=peer):
                code, result = self.js("verify", "--tools", "graphify," + peer,
                                       env={"FAKE_GRAPHIFY_EXTRA_TOOL": shared})
                overlap = self.check(result, "mcp-overlap")
                self.assertEqual(overlap["status"], "fail", overlap)
                self.assertIn(shared + " (", overlap["message"])
                for tool in ("graphify", peer):
                    self.assertIn(stack.rt.MCP_NAMES[tool], overlap["message"])
                self.assertEqual(code, 1)

    @needs_toml
    def test_a_missing_rtk_binary_or_namesake_no_longer_matters(self):
        self.wired()
        (self.bin / "rtk").unlink()
        (self.bin / "context-mode").unlink()
        code, result = self.js("verify", env={"FAKE_RTK_NAMESAKE": "1"})
        self.assertEqual(code, 0, [c for c in result["checks"] if c["status"] == "fail"])
        self.assertEqual(self.check(result, "manifest")["status"], "pass")  # no warning about retired binaries either

    @needs_toml
    def test_detects_leanctx_hooks_on_claude_and_codex(self):
        self.wired()
        settings = self.jread(self.settings)
        settings["hooks"]["PostToolUse"] = [{"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook observe"}]}]
        self.put(self.settings, settings)
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "lean-ctx hook codex-pretooluse"}]}]}})
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        self.assertEqual(self.check(result, "claude-leanctx-hooks")["status"], "fail")
        self.assertIn("observe", self.check(result, "claude-leanctx-hooks")["message"])
        self.assertEqual(self.check(result, "codex-leanctx-hooks")["status"], "fail")

    @needs_toml
    def test_claude_hook_pass_names_the_kept_leanctx_hooks(self):
        # redirect and read-dedup are kept by design (CLAUDE_REMOVE never touches them); the pass says so and lists them.
        self.wired()
        settings = self.jread(self.settings)
        settings["hooks"]["PostToolUse"] = [{"matcher": "Grep", "hooks": [
            {"type": "command", "command": "lean-ctx hook read-dedup"}]}]
        self.put(self.settings, settings)
        code, result = self.js("verify")
        check = self.check(result, "claude-leanctx-hooks")
        self.assertEqual(check["status"], "pass")
        self.assertIn("no conflicting lean-ctx hooks", check["message"])
        self.assertIn("rewrite/observe absent", check["message"])
        self.assertIn("redirect/read-dedup kept by design", check["message"])
        self.assertIn("kept hooks present: ", check["message"])
        self.assertIn("PreToolUse: lean-ctx hook redirect", check["message"])
        self.assertIn("PostToolUse: lean-ctx hook read-dedup", check["message"])

    @needs_toml
    def test_claude_hook_pass_without_kept_hooks_omits_the_kept_list(self):
        self.wired()
        settings = self.jread(self.settings)
        settings["hooks"] = {}
        self.put(self.settings, settings)
        code, result = self.js("verify")
        self.assertEqual(self.check(result, "claude-leanctx-hooks")["message"],
                         "no conflicting lean-ctx hooks (rewrite/observe absent; redirect/read-dedup kept by design)")

    @needs_toml
    def test_codex_trust_note_says_to_trust_all_four_hooks_at_the_startup_prompt_then_start_a_new_session(self):
        self.wired()
        notes = " ".join(self.js("verify")[1]["notes"])
        for needle in ("Hooks need review", "all four Optimax hooks", "SessionStart", "PreToolUse", "UserPromptSubmit", "Stop",
                       "optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0",
                       "optimax@alo-labs-codex:hooks/hooks.json:stop:0:0",
                       "optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0", "start a new session"):
            self.assertIn(needle, notes)

    @needs_toml
    def test_codex_trust_note_names_the_optimax_sessionstart_key(self):
        self.wired()
        code, result = self.js("verify")
        notes = " ".join(result["notes"])
        self.assertIn("optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0", notes)
        self.assertIn("after every Optimax upgrade", notes)

    @needs_toml
    def test_platform_scope(self):
        self.wired()
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "lean-ctx hook codex-pretooluse"}]}]}})
        code, result = self.js("verify", "--platform", "claude")
        self.assertEqual(code, 0, [c for c in result["checks"] if c["status"] == "fail"])
        self.assertNotIn("codex-leanctx-hooks", {c["id"] for c in result["checks"]})

    @needs_toml
    def test_agentmemory_health_failure(self):
        self.wired()
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = "http://127.0.0.1:1"
        self.put(self.manifest, data)
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        self.assertEqual(self.check(result, "agentmemory-health")["status"], "fail")

    @needs_toml
    def test_detects_duplicate_registrations(self):
        self.wired()
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["lean-ctx"] = dict(claude["mcpServers"]["leanctx"])
        self.put(self.claude_json, claude)
        settings = self.jread(self.settings)
        settings["enabledPlugins"] = {"lean-ctx@lean-ctx": True}
        self.put(self.settings, settings)
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        dup = self.check(result, "duplicates")
        self.assertEqual(dup["status"], "fail")
        self.assertIn("alias", dup["message"])
        self.assertIn("plugin", dup["message"])

    @needs_toml
    def test_leanctx_config_checks(self):
        self.wired()
        self.leanctx_toml.write_text('excluded_commands = ["git"]\nrules_injection = "off"\n[setup]\nmanage_hooks = false\n'
                                     'auto_inject_rules = false\ndisabled_tools = ["ctx_shell", "ctx_graph"]\n')
        result = self.js("verify")[1]
        self.assertNotIn("leanctx-excluded-rtk", {c["id"] for c in result["checks"]})  # excluding rtk is not required
        self.assertEqual(self.check(result, "leanctx-config")["status"], "pass")
        self.leanctx_toml.write_text('a = 1\na = 2\n')
        result = self.js("verify")[1]
        check = self.check(result, "leanctx-config")
        self.assertEqual(check["status"], "fail")
        self.assertIn("not valid TOML", check["message"])

    @needs_toml
    def test_leanctx_rules_injection_fails_until_both_settings_stop_it(self):
        self.wired()
        base = 'excluded_commands = ["rtk"]\ndisabled_tools = ["ctx_shell", "ctx_search", "ctx_execute", "ctx_graph"]\n'
        manage = "[setup]\nmanage_hooks = false\n"
        self.leanctx_toml.write_text(base + manage)
        check = self.check(self.js("verify")[1], "leanctx-rules-injection")
        self.assertEqual(check["status"], "fail")
        self.assertIn('rules_injection = "off"', check["message"])
        self.assertIn("setup.auto_inject_rules = false", check["message"])
        self.leanctx_toml.write_text('rules_injection = "off"\n' + base + manage)
        check = self.check(self.js("verify")[1], "leanctx-rules-injection")
        self.assertEqual(check["status"], "fail")
        self.assertIn("setup.auto_inject_rules = false", check["message"])
        self.assertNotIn('rules_injection = "off"', check["message"])
        self.leanctx_toml.write_text(base + manage + "auto_inject_rules = false\n")
        check = self.check(self.js("verify")[1], "leanctx-rules-injection")
        self.assertEqual(check["status"], "fail")
        self.assertIn('rules_injection = "off"', check["message"])
        self.leanctx_toml.write_text('rules_injection = "off"\n' + base + manage + "auto_inject_rules = false\n")
        self.assertEqual(self.check(self.js("verify")[1], "leanctx-rules-injection")["status"], "pass")

    @needs_toml
    def test_instruction_block_is_a_warning_that_names_the_files_holding_one(self):
        self.wired()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", "# mine\n\n<!-- lean-ctx -->\n## LeanCTX\n"
                                                                 "<!-- /lean-ctx -->\n")
        agents_md = self.put(self.home / ".codex" / "AGENTS.md", "# agents\n")
        code, result = self.js("verify")
        check = self.check(result, "instruction-leanctx-block")
        self.assertEqual(check["status"], "warn")
        self.assertIn(str(claude_md), check["message"])
        self.assertNotIn(str(agents_md), check["message"])
        self.assertEqual(code, 0)
        self.put(claude_md, "# mine\n")
        self.assertEqual(self.check(self.js("verify")[1], "instruction-leanctx-block")["status"], "pass")

    @needs_toml
    def test_missing_host_mcp_entry_fails(self):
        self.wired()
        claude = self.jread(self.claude_json)
        del claude["mcpServers"]["graphify"]
        self.put(self.claude_json, claude)
        result = self.js("verify")[1]
        self.assertEqual(self.check(result, "claude-mcp")["status"], "fail")
        self.assertIn("graphify", self.check(result, "claude-mcp")["message"])

    @needs_toml
    def test_tools_scope(self):
        self.wired()
        result = self.js("verify", "--tools", "agentmemory")[1]
        ids = {c["id"] for c in result["checks"]}
        self.assertIn("mcp:agentmemory", ids)
        self.assertNotIn("mcp:leanctx", ids)

    def test_verify_warns_for_unselected_missing_binaries_but_fails_when_selected(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        payload, _ = rt.plan_manifest(self.mf_env(), self.home)
        rt.write_manifest(payload, None, self.mf_env(), self.home)
        code, result = self.js("verify", "--tools", "graphify")
        manifest = self.check(result, "manifest")
        self.assertEqual(manifest["status"], "warn", manifest)
        for tool in ("agentmemory", "leanctx"):
            self.assertTrue(any(w.startswith(tool + " ") for w in manifest["detail"]["warnings"]), manifest)
        self.assertEqual(code, 0, result)
        code, result = self.js("verify", "--tools", "graphify,agentmemory")
        self.assertEqual(self.check(result, "manifest")["status"], "fail", result)
        self.assertEqual(self.check(result, "tool:agentmemory")["status"], "fail", result)
        self.assertEqual(code, 1, result)

    @needs_toml
    def test_retired_tools_cannot_be_verified_by_name(self):
        self.wired()
        code, result = self.js("verify", "--tools", "rtk")
        self.assertEqual(code, 2)
        self.assertIn("retire", result["error"])


class CodexRegistrationVerifyTests(StackCase):
    def setUp(self):
        super().setUp()
        self.fake_tools()
        self.hosts(claude=False)
        rt.write_manifest(rt.plan_manifest(self.mf_env(), self.home)[0], None, self.mf_env(), self.home)

    def verify_config(self, config):
        self.put(self.codex_toml, config)
        return self.js("verify", "--tools", "graphify", "--platform", "codex")

    @needs_toml
    def test_verify_recognizes_quoted_and_escaped_codex_registrations_and_duplicates(self):
        for root in ('"mcp_servers"', r'"mcp_\u0073ervers"'):
            with self.subTest(root=root):
                code, result = self.verify_config(
                    '[%s.graphify]\ncommand = "graphify-mcp"\n' % root)
                self.assertEqual(self.check(result, "codex-mcp")["status"], "pass", result)
                self.assertEqual(code, 0, result)
        code, result = self.verify_config('[mcp_servers.graphify]\ncommand = "graphify-mcp"\n'
            '[mcp_servers.leanctx]\ncommand = "lean-ctx"\n'
            r'["mcp_\u0073ervers".lean-ctx]' + '\ncommand = "lean-ctx"\n')
        duplicate = self.check(result, "duplicates")
        self.assertEqual(duplicate["status"], "fail", duplicate)
        self.assertEqual(duplicate["detail"]["findings"][0]["names"], ["lean-ctx", "leanctx"])
        self.assertEqual(code, 1, result)

    @needs_toml
    def test_verify_distinguishes_missing_disabled_and_invalid_codex_registrations(self):
        server = '[mcp_servers.graphify]\ncommand = "graphify-mcp"\n'
        for config, expected, message in (("", "fail", "missing"), (server + "enabled = false\n", "fail", "disabled"),
                                          (server + "[\n", "warn", "unknown")):
            with self.subTest(message=message):
                _, result = self.verify_config(config)
                check = self.check(result, "codex-mcp")
                self.assertEqual(check["status"], expected, check)
                self.assertIn(message, check["message"], check)
                if message == "unknown":
                    self.assertEqual(self.check(result, "duplicates")["status"], "warn", result)

    @needs_toml
    def test_verify_rejects_a_codex_registration_for_the_wrong_program(self):
        code, result = self.verify_config('[mcp_servers.graphify]\ncommand = "not-the-graphify-server"\n')
        self.assertEqual(self.check(result, "mcp:graphify")["status"], "pass", result)
        check = self.check(result, "codex-mcp")
        self.assertEqual(check["status"], "fail", check)
        self.assertIn("graphify", check["message"])
        self.assertEqual(code, 1, result)

    @needs_toml
    def test_verify_rejects_wrong_codex_mcp_arguments(self):
        code, result = self.verify_config('[mcp_servers.graphify]\ncommand = "graphify-mcp"\n'
                                          'args = ["--not-the-server-mode"]\n')
        self.assertEqual(self.check(result, "codex-mcp")["status"], "fail", result)
        self.assertEqual(code, 1, result)

    def test_verify_without_tomllib_reports_codex_registration_and_duplicates_unknown(self):
        with mock.patch.object(stack.stack_toml, "tomllib", None):
            _, result = self.verify_config('[mcp_servers.graphify]\ncommand = "graphify-mcp"\n')
        for check_id in ("codex-mcp", "duplicates"):
            with self.subTest(check=check_id):
                check = self.check(result, check_id)
                self.assertEqual(check["status"], "warn", check)
                self.assertIn("unknown", check["message"], check)
                self.assertIn("tomllib", check["message"], check)


@needs_toml
class LeanctxBackupCliTests(StackCase):
    @_hostcase.needs_symlinks
    def test_approved_config_repair_refuses_out_of_home_leaf(self):
        self.full_stack()
        outside = self.put(self.base / "outside.toml", 'disabled_tools = ["mine"]\n')
        original = outside.read_bytes()
        self.leanctx_toml.parent.mkdir(parents=True)
        self.leanctx_toml.symlink_to(outside)
        with mock.patch.object(stack, "run_plan_preserving_instructions", return_value={"ok": False}) as vendor:
            code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                                   "--opt-in", "repair_tool_config")
        self.assertNotEqual(code, 0, result)
        vendor.assert_not_called()
        self.assertEqual(outside.read_bytes(), original)
        self.assertFalse(any(Path(backup).read_bytes() == original for backup in result["backups"]))

    @needs_toml
    def test_failed_vendor_config_repair_restores_prior_state(self):
        self.full_stack()
        original = b'# exact original\r\ndisabled_tools = ["mine"]\r\n'
        receipt = rt.state_dir(self.env, self.home) / "optimax-disabled-tools.json"
        legacy_receipt = self.leanctx_toml.parent / "optimax-disabled-tools.json"
        self.leanctx_toml.parent.mkdir(parents=True)

        def damage_config(*args):
            self.leanctx_toml.write_bytes(b"[")
            return {"ok": False, "error": "vendor failed"}

        for before in (original, None):
            with self.subTest(before=before):
                if before is not None:
                    self.leanctx_toml.write_bytes(before)
                else:
                    self.leanctx_toml.unlink(missing_ok=True)
                with mock.patch.object(stack, "run_plan_preserving_instructions", side_effect=damage_config) as vendor:
                    code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                                           "--opt-in", "repair_tool_config")
                vendor.assert_called_once()
                self.assertNotEqual(code, 0, result)
                self.assertIn("could not be checked after the update", "\n".join(result["errors"]))
                self.assertFalse(receipt.exists())
                self.assertFalse(legacy_receipt.exists())
                self.assertEqual(self.leanctx_toml.read_bytes() if self.leanctx_toml.exists() else None, before)

    def test_successful_config_command_backs_up_original_bytes(self):
        self.full_stack()
        original = b'# distinctive original\r\ndisabled_tools = ["mine"]\r\n'
        self.leanctx_toml.parent.mkdir(parents=True, exist_ok=True)
        self.leanctx_toml.write_bytes(original)
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertNotEqual(self.leanctx_toml.read_bytes(), original)
        backups = list(rt.backups_dir(self.env, self.home).rglob('*'))
        self.assertTrue(any(p.is_file() and p.read_bytes() == original for p in backups), backups)

    def test_backup_failure_aborts_before_config_command(self):
        self.full_stack()
        original = b'# distinctive original\ndisabled_tools = ["mine"]\n'
        write_exe(self.bin / 'lean-ctx', LEANCTX.replace(
            '        data = load()\n        key, value = args[2], args[3]',
            '        open(os.path.join(home, "config-set-ran"), "w").write("yes")\n        data = load()\n        key, value = args[2], args[3]'))
        self.leanctx_toml.parent.mkdir(parents=True, exist_ok=True)
        self.leanctx_toml.write_bytes(original)
        with mock.patch.object(rt, 'backup_file', side_effect=OSError('backup denied')):
            code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-in", "repair_tool_config")
        self.assertNotEqual(code, 0, result)
        self.assertIn('back', str(result).lower())
        self.assertEqual(self.leanctx_toml.read_bytes(), original)
        self.assertFalse((self.home / 'config-set-ran').exists())


@needs_toml
class LeanctxPolicyCliTests(StackCase):
    """With Context Mode retired LeanCTX serves execution, search, fetch and index itself; shell, memory, graph and
    session tools stay hidden (plain host shell; agentmemory; Graphify)."""
    EXTRA = {"FAKE_LEANCTX_EXTRA_TOOLS": "ctx_url_read,ctx_session,ctx_memory,ctx_knowledge,ctx_index"}
    OLD_POLICY = ('disabled_tools = ["ctx_shell", "ctx_search", "ctx_execute", "ctx_graph", "ctx_url_read", '
                  '"ctx_index", "mine"]\n')

    def config(self):
        return tomllib.loads(self.leanctx_toml.read_text())

    def test_only_shell_memory_knowledge_graph_and_session_tools_are_disabled(self):
        self.full_stack()
        code, result = self.wire_all(env=self.EXTRA)
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.config()["disabled_tools"]),
                         {"ctx_shell", "ctx_graph", "ctx_session", "ctx_memory", "ctx_knowledge"})
        verdict = self.js("verify", env=self.EXTRA)[1]
        exposed = self.check(verdict, "mcp:leanctx")["detail"]["tools"]
        for name in ("ctx_read", "ctx_execute", "ctx_search", "ctx_url_read", "ctx_index"):
            self.assertIn(name, exposed)
        for name in ("ctx_shell", "ctx_graph", "ctx_session", "ctx_memory", "ctx_knowledge"):
            self.assertNotIn(name, exposed)
        self.assertEqual(self.check(verdict, "leanctx-no-shell")["status"], "pass")
        self.assertEqual(self.check(verdict, "leanctx-disabled-tools")["status"], "pass")
        self.assertEqual(self.check(verdict, "leanctx-hidden-tools")["status"], "pass")

    def test_verify_unreceipted_overlap_requires_manual_review_after_repair(self):
        self.full_stack()
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_search"]\n')
        code, result = self.js("repair", "--tools", "leanctx", "--yes", "--opt-in",
                               "repair_tool_config,remove_conflicting_hooks,telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertIn("ctx_search", self.config()["disabled_tools"])
        check = self.check(self.js("verify")[1], "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        self.assertIn("unreceipted", check["message"])
        self.assertIn("manual review", check["message"])
        self.assertIn("config.toml disabled_tools", check["message"])

    def test_repair_preserves_user_disabled_overlap_name(self):
        self.full_stack()
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_search"]\n')
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertIn("ctx_search", self.config()["disabled_tools"])

    def test_repair_removes_overlap_added_by_wiring(self):
        self.legacy_stack()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "both",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertIn("ctx_search", self.config()["disabled_tools"])
        self.assertEqual(self.js("retire", "--tools", "all", "--yes", "--platform", "both")[0], 0)
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "both",
                               "--opt-in", "repair_tool_config")
        self.assertEqual(code, 0, result)
        self.assertNotIn("ctx_search", self.config()["disabled_tools"])

    def receipt_old_overlap(self):
        self.put(rt.state_dir(self.env, self.home) / 'optimax-disabled-tools.json',
                 {'schema': 1, 'disabled_tools': ['ctx_search', 'ctx_execute', 'ctx_url_read', 'ctx_index']})

    def test_the_old_context_mode_overlap_names_are_removed_and_user_names_kept(self):
        self.receipt_old_overlap()
        self.full_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        before = self.js("verify", env=self.EXTRA)[1]
        check = self.check(before, "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        self.assertIn("receipted names: ctx_execute, ctx_index, ctx_search, ctx_url_read", check["message"])
        self.assertIn("unreceipted names: none", check["message"])
        code, result = self.wire_all(env=self.EXTRA)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.config()["disabled_tools"],
                         ["ctx_graph", "ctx_knowledge", "ctx_memory", "ctx_session", "ctx_shell", "mine"])
        after = self.js("verify", env=self.EXTRA)[1]
        self.assertEqual(self.check(after, "leanctx-hidden-tools")["status"], "pass")

    def test_the_shrink_is_gated_by_repair_tool_config_and_shown_in_the_plan(self):
        self.receipt_old_overlap()
        self.full_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        before = self.leanctx_toml.read_text()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.leanctx_toml.read_text(), before)
        self.assertIn("repair_tool_config", result["pending_opt_ins"])
        plan = self.js("plan", "--tools", "all")[1]
        command = [i for i in plan["wire"]["items"] if i.get("argv") and "disabled_tools" in i["argv"]][0]
        for name in ("ctx_search", "ctx_execute", "ctx_url_read", "ctx_index"):
            self.assertIn(name, command["description"])
        self.assertEqual(command["argv"][-1], "ctx_graph,ctx_shell,mine")

    def test_the_collision_rule_stays_live_while_context_mode_is_registered(self):
        self.legacy_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        disabled = set(self.config()["disabled_tools"])
        self.assertTrue({"ctx_shell", "ctx_graph", "ctx_search", "ctx_execute", "ctx_url_read", "ctx_index", "mine"}
                        <= disabled, disabled)

    def test_project_only_context_mode_preserves_the_overlap_until_it_is_removed(self):
        self.receipt_old_overlap()
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        self.put(self.leanctx_toml, self.OLD_POLICY)
        self.put(self.claude_json, {"projects": {str(self.proj): {
            "mcpServers": {"context-mode": {"command": "context-mode"}}}}})

        def disabled_plan():
            _, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                "--project", str(self.proj), "--opt-in", "repair_tool_config", "--dry-run")
            return [i["argv"][-1].split(",") for i in result["items"] if "disabled_tools" in i.get("argv", [])]

        for planned in disabled_plan():
            self.assertIn("ctx_execute", planned)
        self.put(self.claude_json, {})
        mcp = self.put(self.proj / ".mcp.json", {"mcpServers": {"context-mode": {"command": "context-mode"}}})
        for planned in disabled_plan():
            self.assertIn("ctx_execute", planned)
        mcp.unlink()
        planned, = disabled_plan()
        self.assertNotIn("ctx_execute", planned)

    def test_retiring_context_mode_lets_the_next_repair_shrink_the_list(self):
        self.receipt_old_overlap()
        self.legacy_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        self.assertEqual(self.js("retire", "--tools", "all", "--yes", "--platform", "both")[0], 0)
        self.assertEqual(self.leanctx_toml.read_text(), self.OLD_POLICY)  # retire itself never edits LeanCTX config
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)
        self.assertEqual(self.config()["disabled_tools"], ["ctx_graph", "ctx_shell", "mine"], result)

    def test_excluded_commands_is_left_alone(self):
        self.full_stack()
        self.put(self.leanctx_toml, 'excluded_commands = ["git", "rtk"]\n')
        self.assertEqual(self.wire_all()[0], 0)
        self.assertEqual(self.config()["excluded_commands"], ["git", "rtk"])
        self.put(self.leanctx_toml, self.leanctx_toml.read_text().replace('"rtk"', '"npm"'))
        self.assertNotIn("leanctx-excluded-rtk", {c["id"] for c in self.js("verify")[1]["checks"]})

    def test_verify_fails_while_a_shell_tool_is_exposed(self):
        self.full_stack()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        check = self.check(self.js("verify", env={"FAKE_LEANCTX_EXTRA_TOOLS": "shell"})[1], "leanctx-no-shell")
        self.assertEqual(check["status"], "fail")
        self.assertIn("ctx_shell", check["message"])
        self.assertIn("shell", check["detail"]["tools"])
        self.assertEqual(self.js("verify", env={"FAKE_LEANCTX_EXTRA_TOOLS": "shell"})[0], 1)

    def test_host_level_settings_that_hide_execute_search_or_fetch_warn(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        base = self.js("verify")[1]
        self.assertEqual(self.check(base, "leanctx-hidden-tools")["status"], "pass")
        cases = [("process env", {"env": {"LEAN_CTX_DISABLED_TOOLS": "ctx_search"}}, "LEAN_CTX_DISABLED_TOOLS"),
                 ("process flag", {"env": {"LEANCTX_DISABLE_SANDBOX_MCP": "1"}}, "LEANCTX_DISABLE_SANDBOX_MCP"),
                 ("process fts", {"env": {"LEANCTX_PRIMARY_FTS": "context_mode"}}, "LEANCTX_PRIMARY_FTS")]
        for label, kw, needle in cases:
            check = self.check(self.js("verify", **kw)[1], "leanctx-hidden-tools")
            self.assertEqual(check["status"], "warn", label)
            self.assertIn(needle, check["message"])
        self.assertEqual(self.check(self.js("verify", env={"LEANCTX_DISABLE_FETCH_MCP": "0"})[1],
                                    "leanctx-hidden-tools")["status"], "pass")  # a falsy flag hides nothing
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["leanctx"]["env"] = {"LEANCTX_DISABLE_FETCH_MCP": "1", "LEANCTX_DISABLE_FTS": "true"}
        claude["mcpServers"]["leanctx"]["disabledTools"] = ["mcp__leanctx__ctx_execute", "ctx_read"]
        self.put(self.claude_json, claude)
        check = self.check(self.js("verify")[1], "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        for needle in ("LEANCTX_DISABLE_FETCH_MCP", "LEANCTX_DISABLE_FTS", "disabledTools", "ctx_execute"):
            self.assertIn(needle, check["message"])
        self.assertNotIn("ctx_read", check["message"].split("disabledTools")[1])  # not an overlap-family tool
        self.put(self.claude_json, dict(claude, mcpServers=dict(claude["mcpServers"], leanctx={
            "command": str(self.bin / "lean-ctx"), "args": ["mcp"]})))
        text = self.codex_toml.read_text()
        self.codex_toml.write_text(stack_toml.set_server(text, "leanctx", {"disabled_tools": ["ctx_search"],
                                                                           "env": {"LEANCTX_PRIMARY_FTS": "context_mode"}}))
        check = self.check(self.js("verify")[1], "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        self.assertIn("disabled_tools", check["message"])
        self.assertIn("codex", check["message"])

    def test_registered_context_mode_does_not_prove_tools_hidden(self):
        self.legacy_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        check = self.check(self.js("verify", "--platform", "both")[1], "leanctx-hidden-tools")
        self.assertNotEqual(check["status"], "pass", check)

    def test_hidden_tools_are_expected_and_not_reported_while_context_mode_is_still_registered(self):
        self.legacy_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        check = self.check(self.js("verify", "--platform", "both")[1], "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")


class RepairHintSweepTests(unittest.TestCase):
    def test_verify_doctor_repair_hints_respect_receipts(self):
        import ast
        tree = ast.parse((SCRIPTS / "stack.py").read_text())
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                     and node.name in ("leanctx_hidden_by_host", "run_verify", "instruction_block_verdict")]
        hints = [node.value for fn in functions for node in ast.walk(fn)
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and "repair_tool_config" in node.value]
        self.assertEqual(len(hints), 3)
        overlap = [hint for hint in hints if "disabled_tools hides" in hint]
        self.assertEqual(len(overlap), 1)
        self.assertIn("receipted", overlap[0])
        self.assertIn("unreceipted", overlap[0])
        self.assertIn("manual review", overlap[0])
        for hint in hints:
            if hint not in overlap:
                self.assertNotIn("removes them", hint)


class LeanctxTelemetryCliTests(StackCase):
    """LeanCTX ships pseudonymous product telemetry on by default: verify warns, `telemetry_off` is its own opt-in."""

    def telemetry_state(self):
        text = self.leanctx_toml.read_text() if self.leanctx_toml.exists() else ""
        return "disabled" if 'preference = "disabled"' in text else "enabled"

    @needs_toml
    def test_verify_warns_while_telemetry_is_on_without_failing(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        code, result = self.js("verify")
        check = self.check(result, "leanctx-telemetry")
        self.assertEqual((code, check["status"]), (0, "warn"))
        self.assertIn("telemetry_off", check["message"])
        self.assertIn("lean-ctx telemetry off", check["message"])

    @needs_toml
    def test_it_passes_once_telemetry_is_off_by_command_or_environment(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        for env in ({"DO_NOT_TRACK": "1"}, {"LEAN_CTX_TELEMETRY": "off"}):
            self.assertEqual(self.check(self.js("verify", env=env)[1], "leanctx-telemetry")["status"], "pass", env)
        self.put(self.leanctx_toml, self.leanctx_toml.read_text() + '\n[telemetry]\npreference = "disabled"\n')
        self.assertEqual(self.check(self.js("verify")[1], "leanctx-telemetry")["status"], "pass")

    @needs_toml
    def test_an_unreadable_status_is_skipped_not_guessed(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        check = self.check(self.js("verify", env={"FAKE_LEANCTX_TELEMETRY_STATUS_FAIL": "1"})[1], "leanctx-telemetry")
        self.assertEqual(check["status"], "skip")

    @needs_toml
    def test_wire_never_turns_telemetry_off_without_its_own_opt_in(self):
        self.full_stack()
        code, result = self.wire_all(opt_ins=True)  # every other opt-in
        self.assertEqual(code, 0, result)
        self.assertEqual(self.telemetry_state(), "enabled")
        self.assertIn("telemetry_off", result["pending_opt_ins"])
        plan = self.js("plan", "--tools", "all")[1]
        item = [i for i in plan["wire"]["items"] if i.get("argv", [])[-2:] == ["telemetry", "off"]]
        self.assertEqual(len(item), 1)
        self.assertEqual((item[0]["gate"], item[0]["granted"]), ("telemetry_off", False))

    @needs_toml
    def test_the_opt_in_runs_lean_ctx_telemetry_off_once(self):
        self.full_stack()
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", "telemetry_off")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.telemetry_state(), "disabled")
        self.assertTrue(stack.si.opted_in("telemetry_off", self.home, self.env))
        self.assertEqual(self.check(self.js("verify")[1], "leanctx-telemetry")["status"], "pass")
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")
        self.assertEqual((code, result["applied"]), (0, []))
        plan = self.js("plan", "--tools", "all")[1]
        self.assertFalse([i for i in plan["wire"]["items"] if i.get("argv", [])[-2:] == ["telemetry", "off"]])

    def test_missing_or_unselected_leanctx_does_not_keep_telemetry_off(self):
        # embermax/F-P3-1: telemetry_off gates `lean-ctx telemetry off`; when leanctx is not
        # wired (not selected, or named but not installed) that change cannot happen in this
        # command, so a fresh opt-in must be withdrawn like the execute-languages twin.
        cases = (("unselected", ("graphify", "graphify-mcp")), ("not installed", ()))
        for label, fakes in cases:
            with self.subTest(case=label):
                if self.consent.exists():
                    self.consent.unlink()
                if fakes:
                    self.fake_tools(fakes)
                    self.hosts(codex=False)
                    tools = "graphify"
                    expected_code = 0
                else:
                    self.hosts(codex=False)
                    tools = "leanctx"
                    expected_code = 1
                code, result = self.js("wire", "--tools", tools, "--platform", "claude", "--yes",
                                       "--opt-in", "telemetry_off")
                self.assertEqual(code, expected_code, result)
                if expected_code != 0:
                    self.assertIn("leanctx is not installed", str(result.get("errors")), result)
                self.assertIn("telemetry_off", result.get("failed_opt_ins", []), result)
                self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env), result)

    def test_unselected_or_missing_agentmemory_does_not_keep_service_opt_in(self):
        # embermax/F-P3-1 (service twin): no agentmemory in wire_tools -> no service plan,
        # so the service change cannot happen in this command and must not be kept.
        cases = (("unselected", ("graphify", "graphify-mcp"), "graphify", 0),
                 ("not installed", (), "agentmemory", 1))
        for label, fakes, tools, expected_code in cases:
            with self.subTest(case=label):
                if self.consent.exists():
                    self.consent.unlink()
                self.hosts(codex=False)
                if fakes:
                    self.fake_tools(fakes)
                code, result = self.js("wire", "--tools", tools, "--platform", "claude", "--yes",
                                       "--opt-in", "service")
                self.assertEqual(code, expected_code, result)
                if expected_code != 0:
                    self.assertIn("agentmemory is not installed", str(result.get("errors")), result)
                self.assertIn("service", result.get("failed_opt_ins", []), result)
                self.assertFalse(stack.si.opted_in("service", self.home, self.env), result)

    @needs_toml
    def test_ci_skips_the_command(self):
        self.full_stack()
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", "telemetry_off",
                               env={"CI": "true"})
        self.assertEqual(code, 0, result)
        self.assertEqual(self.telemetry_state(), "enabled")

    def test_unknown_telemetry_status_runs_opted_in_command_and_rolls_back_failure(self):
        self.full_stack()
        real_runner = stack.stack_probe._default_runner
        for status in ((1, "", "unavailable"), (0, "unexpected output", "")):
            for off_fails in (False, True):
                with self.subTest(status=status, off_fails=off_fails):
                    if self.consent.exists():
                        self.consent.unlink()
                    calls = []
                    def runner(argv, **kwargs):
                        if argv[-2:] == ["telemetry", "status"]:
                            return status
                        if argv[-2:] == ["telemetry", "off"]:
                            calls.append(argv)
                            return (3, "", "failed") if off_fails else (0, "", "")
                        return real_runner(argv, **kwargs)
                    with mock.patch.object(stack.stack_probe, "_default_runner", side_effect=runner):
                        args = ("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                "--opt-in", "telemetry_off")
                        _, plan = self.js(*args, "--dry-run")
                        items = [i for i in plan["items"] if i.get("argv", [])[-2:] == ["telemetry", "off"]]
                        self.assertEqual(len(items), 1)
                        self.assertTrue(items[0]["granted"])
                        code, result = self.js(*args)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(code != 0, off_fails, result)
                    self.assertEqual(stack.si.opted_in("telemetry_off", self.home, self.env), not off_fails)
                    if off_fails:
                        self.assertIn("telemetry_off", result["failed_opt_ins"])
                        self.assertIn("telemetry off` failed", str(result["errors"]))
                    else:
                        self.assertIn("lean-ctx telemetry is off", result["notes"])

    def test_unknown_probe_gate_sweep(self):
        # Allowlist: Context Mode registration unknown is treated as registered, preserving overlap protections;
        # no destructive shrink is permitted. None from execute-language planning means already satisfied, not unknown.
        cases = (("telemetry_off", "leanctx_telemetry"),
                 ("leanctx_execute_languages", "leanctx_state"))
        self.full_stack()
        for gate, probe in cases:
            with self.subTest(gate=gate):
                if self.consent.exists():
                    self.consent.unlink()
                value = None if gate == "telemetry_off" else (None, None, stack._unreadable("unknown"))
                with mock.patch.object(stack, probe, return_value=value):
                    code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                           "--opt-in", gate, "--dry-run")
                if gate == "telemetry_off":
                    self.assertTrue(any(i.get("argv", [])[-2:] == ["telemetry", "off"] for i in result["items"]))
                else:
                    self.assertNotEqual(code, 0, result)
                    self.assertTrue(result.get("errors") or result.get("error"), result)

    def test_telemetry_failure_hides_command_output(self):
        self.full_stack()
        real_runner = stack.stack_probe._default_runner

        def runner(argv, **kwargs):
            if argv[-2:] == ["telemetry", "off"]:
                return 3, "", "token-secret-xyz"
            return real_runner(argv, **kwargs)

        with mock.patch.object(stack.stack_probe, "_default_runner", side_effect=runner):
            code, out, err = self.cli("wire", "--tools", "all", "--yes", "--platform", "claude",
                                      "--opt-in", "telemetry_off", "--json")
        self.assertNotEqual(code, 0)
        self.assertIn("telemetry off` failed (rc=3)", out)
        self.assertNotIn("token-secret-xyz", out + err)

    def test_plans_disclose_the_telemetry_default(self):
        self.full_stack()
        result = self.js("plan", "--tools", "all")[1]
        self.assertTrue(any("telemetry" in d.lower() and "telemetry_off" in d for d in result["disclosures"]),
                        result["disclosures"])


class LeanctxExecuteLanguagesCliTests(StackCase):
    def test_not_selected_leanctx_does_not_keep_execute_languages_opt_in(self):
        # fh/F-P3-6: only the named gate is at issue here; an unselected leanctx is
        # "not installed" for this command (its change cannot happen in a graphify wire).
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "graphify", "--platform", "claude", "--yes",
                               "--opt-in", "leanctx_execute_languages")
        self.assertEqual(code, 0, result)
        self.assertFalse(stack.si.opted_in("leanctx_execute_languages", self.home, self.env), result)
        self.assertIn("leanctx_execute_languages", result.get("failed_opt_ins", []), result)

    def test_missing_leanctx_does_not_keep_fresh_language_opt_in(self):
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "leanctx_execute_languages")
        if stack_toml.tomllib is None:
            self.assertEqual(code, 2, result)
            self.assertEqual(result["requires"], "python>=3.11")
        else:
            self.assertEqual(code, 1, result)
            self.assertEqual(result["skipped_tools"], {"leanctx": "not installed"})
        self.assertFalse(stack.si.opted_in("leanctx_execute_languages", self.home, self.env))

    """`ctx_execute` runs python/javascript only after an approval neither host can show, unless the global lean-ctx
    config lists the language in `execute_allowed_languages`: an opt-in gate sets it, verify reports it."""

    GATE = "leanctx_execute_languages"
    KEY = "execute_allowed_languages"
    USER_CONFIG = ('# my lean-ctx config\ntool_profile = "power"\nrules_injection = "off"\n\n'
                   '[telemetry]\nenabled = false  # keep off\n')

    def config_with(self, line):
        """USER_CONFIG with a top-level line added (before its first table)."""
        return self.USER_CONFIG.replace("\n[telemetry]", line + "\n\n[telemetry]", 1).replace("\n\n\n", "\n\n")

    def edit_wired_config(self, line=None):
        """The config the full wire left behind, without any execute_allowed_languages line, plus ``line`` on top."""
        kept = [ln for ln in self.leanctx_toml.read_text().splitlines() if not ln.startswith(self.KEY)]
        self.put(self.leanctx_toml, "\n".join(([line] if line else []) + kept) + "\n")

    def wire_gate(self, *extra, env=None):
        return self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.GATE, *extra, env=env)

    def allowed(self):
        return tomllib.loads(self.leanctx_toml.read_text()).get(self.KEY)

    def leanctx_backups(self):
        root = self.home / ".optimax" / "stack" / "backups"
        return [p for p in root.rglob("*") if p.is_file() and p.name.endswith("lean-ctx__config.toml")]

    @needs_toml
    def test_a_quoted_key_in_the_config_is_updated_in_place_and_the_write_succeeds(self):
        """P4a-R1-07: the quoted spelling is the same key; a second line would be a duplicate key and be rolled back."""
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config('"%s" = ["python"]' % self.KEY)
        code, result = self.wire_gate()
        self.assertEqual(code, 0, result)
        self.assertEqual(self.leanctx_toml.read_text().count(self.KEY), 1, self.leanctx_toml.read_text())
        self.assertIn("javascript", self.allowed())

    @needs_toml
    def test_language_plan_preserves_escaped_keys_and_existing_array_entries(self):
        ctx = mock.Mock(home=self.home, env=self.env)
        for key, language in ((r'"execute_allowed_\u006canguages"', "shell"),
                              (self.KEY, "shell😀"), (self.KEY, "shell,custom")):
            with self.subTest(key=key, language=language):
                prefix = '# before\r\n  %s  =  ' % key
                suffix = '   # keep this\r\n\r\n[telemetry]\r\nenabled = false'
                before = prefix + json.dumps([language], ensure_ascii=False) + suffix
                self.leanctx_toml.parent.mkdir(parents=True, exist_ok=True)
                self.leanctx_toml.write_bytes(before.encode("utf-8"))
                change = stack.plan_leanctx_execute_languages(ctx)
                self.assertEqual(change.kind, "write", change.description)
                self.assertEqual(tomllib.loads(change.after)[self.KEY], [language, "python", "javascript"])
                self.assertTrue(change.after.startswith(prefix), change.after)
                self.assertTrue(change.after.endswith(suffix), change.after)
                self.assertEqual(self.leanctx_toml.read_bytes(), before.encode("utf-8"))

    @needs_toml
    def test_language_plan_refuses_invalid_rendered_toml(self):
        before = self.config_with('%s = ["shell"]' % self.KEY)
        self.put(self.leanctx_toml, before)
        ctx = mock.Mock(home=self.home, env=self.env)
        with mock.patch.object(stack, "edit_leanctx_text", return_value='[invalid'):
            change = stack.plan_leanctx_execute_languages(ctx)
        self.assertEqual(change.kind, "blocked", change.description)
        self.assertEqual(change.after, before)
        self.assertIn("not valid TOML", change.description)

    @needs_toml
    def test_verify_warns_and_names_the_way_out_while_the_languages_are_not_allowed(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config()
        code, result = self.js("verify", "--platform", "both")
        check = self.check(result, "leanctx-execute-languages")
        self.assertEqual(check["status"], "warn")
        for needle in ("[BLOCKED]", "language=shell", self.GATE, "python", "javascript"):
            self.assertIn(needle, check["message"])
        self.assertEqual(code, 0)  # a warning never fails verify

    @needs_toml
    def test_verify_passes_and_lists_the_allowed_languages(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config('%s = ["python", "javascript"]' % self.KEY)
        check = self.check(self.js("verify", "--platform", "both")[1], "leanctx-execute-languages")
        self.assertEqual(check["status"], "pass")
        self.assertIn("python", check["message"])
        self.assertIn("javascript", check["message"])

    @needs_toml
    def test_verify_message_agrees_in_number_when_both_languages_are_missing(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config()
        message = self.check(self.js("verify", "--platform", "both")[1], "leanctx-execute-languages")["message"]
        self.assertIn("python and javascript need LeanCTX's approval", message)
        self.edit_wired_config('%s = ["python"]' % self.KEY)
        message = self.check(self.js("verify", "--platform", "both")[1], "leanctx-execute-languages")["message"]
        self.assertIn("javascript needs LeanCTX's approval", message)

    @needs_toml
    def test_verify_empty_language_list_message_does_not_contradict_itself(self):
        # P4a-C2R1-07: "allows no interpreted language without an approval prompt; python ... need LeanCTX's approval"
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config()
        message = self.check(self.js("verify", "--platform", "both")[1], "leanctx-execute-languages")["message"]
        self.assertNotIn("allows no interpreted language", message)
        self.assertIn("no language that runs without an approval prompt. python and javascript need LeanCTX's approval", message)
        for needle in ("[BLOCKED]", "language=shell", self.GATE):
            self.assertIn(needle, message)

    @needs_toml
    def test_verify_warns_for_the_missing_one_when_only_python_is_allowed(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.edit_wired_config('%s = ["python"]' % self.KEY)
        check = self.check(self.js("verify", "--platform", "both")[1], "leanctx-execute-languages")
        self.assertEqual(check["status"], "warn")
        self.assertIn("javascript", check["message"])
        self.assertIn("python", check["message"])

    @needs_toml
    def test_wire_never_allows_languages_without_its_own_opt_in(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.USER_CONFIG)
        code, result = self.wire_all()  # every other opt-in
        self.assertEqual(code, 0, result)
        self.assertNotIn(self.KEY, tomllib.loads(self.leanctx_toml.read_text()))
        self.assertNotIn(self.GATE, result["pending_opt_ins"])
        self.assertFalse(stack.si.opted_in(self.GATE, self.home, self.env))

    @needs_toml
    def test_the_opt_in_sets_both_languages_and_changes_nothing_else(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.USER_CONFIG)
        code, result = self.wire_gate()
        self.assertEqual(code, 0, result)
        self.assertEqual(self.allowed(), ["python", "javascript"])
        before_lines = self.USER_CONFIG.splitlines()
        after_lines = self.leanctx_toml.read_text().splitlines()
        self.assertEqual([ln for ln in after_lines if ln not in before_lines],
                         ['%s = ["python", "javascript"]' % self.KEY])
        self.assertEqual([ln for ln in after_lines if ln in before_lines], before_lines)  # comments and order kept
        self.assertTrue(stack.si.opted_in(self.GATE, self.home, self.env))
        self.assertIn(str(self.leanctx_toml), result["applied"])
        # the pre-image is backed up like every other host-file edit
        self.assertEqual([p.read_text() for p in self.leanctx_backups()], [self.USER_CONFIG])
        self.assertEqual(self.check(self.js("verify", "--platform", "both")[1],
                                    "leanctx-execute-languages")["status"], "pass")

    @needs_toml
    def test_it_creates_the_config_when_there_is_none(self):
        self.full_stack()
        self.assertFalse(self.leanctx_toml.exists())
        self.assertEqual(self.wire_gate()[0], 0)
        self.assertEqual(self.allowed(), ["python", "javascript"])

    @needs_toml
    def test_it_is_idempotent(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.USER_CONFIG)
        self.assertEqual(self.wire_gate()[0], 0)
        first = self.leanctx_toml.read_bytes()
        backups = len(self.leanctx_backups())
        code, result = self.wire_gate()
        self.assertEqual(code, 0, result)
        self.assertEqual(self.leanctx_toml.read_bytes(), first)
        self.assertNotIn(str(self.leanctx_toml), result["applied"])
        self.assertEqual(len(self.leanctx_backups()), backups)

    @needs_toml
    def test_it_keeps_languages_the_user_already_listed(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.config_with('%s = ["ruby", "python"]' % self.KEY))
        self.assertEqual(self.wire_gate()[0], 0)
        self.assertEqual(self.allowed(), ["ruby", "python", "javascript"])
        self.assertEqual(self.leanctx_toml.read_text().count(self.KEY), 1)

    @needs_toml
    def test_it_leaves_a_complete_list_untouched(self):
        self.full_stack()
        text = self.config_with('%s = ["javascript", "typescript", "python"]  # mine' % self.KEY)
        self.put(self.leanctx_toml, text)
        code, result = self.wire_gate()
        self.assertEqual(code, 0, result)
        self.assertEqual(self.leanctx_toml.read_text(), text)

    @needs_toml
    def test_a_plan_shows_the_gated_edit_and_writes_nothing(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.USER_CONFIG)
        before = self.snapshot()
        plan = self.js("plan", "--tools", "all", "--platform", "both", "--opt-in", self.GATE)[1]
        items = [i for i in plan["wire"]["items"] if i.get("gate") == self.GATE]
        self.assertEqual(len(items), 1, plan["wire"]["items"])
        self.assertEqual(items[0]["path"], str(self.leanctx_toml))
        self.assertTrue(items[0]["granted"])
        self.assertIn('+%s = ["python", "javascript"]' % self.KEY, items[0]["diff"])
        self.assertEqual(self.snapshot(), before)
        plain = self.js("plan", "--tools", "all", "--platform", "both")[1]
        self.assertFalse([i for i in plain["wire"]["items"] if i.get("gate") == self.GATE])

    @needs_toml
    def test_dry_run_and_ci_write_nothing(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.USER_CONFIG)
        self.assertEqual(self.wire_gate("--dry-run")[0], 0)
        self.assertEqual(self.leanctx_toml.read_text(), self.USER_CONFIG)
        self.assertEqual(self.wire_gate(env={"CI": "true"})[0], 0)
        self.assertEqual(self.leanctx_toml.read_text(), self.USER_CONFIG)

    @needs_toml
    def test_a_stored_consent_lets_repair_restore_the_key_after_lean_ctx_drops_it(self):
        self.full_stack()
        self.assertEqual(self.wire_all(extra=("--opt-in", self.GATE))[0], 0)
        self.assertEqual(self.allowed(), ["python", "javascript"])
        self.edit_wired_config()  # an upgrade rewrote the config and dropped the key
        self.assertIsNone(self.allowed())
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "both")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.allowed(), ["python", "javascript"])

    @needs_toml
    def test_a_multi_line_value_is_reported_and_left_alone(self):
        self.full_stack()
        text = self.USER_CONFIG.replace("[telemetry]", '%s = [\n  "ruby",\n]\n\n[telemetry]' % self.KEY)
        self.put(self.leanctx_toml, text)
        code, result = self.wire_gate()
        self.assertNotEqual(code, 0)
        self.assertTrue(any(self.KEY in e for e in result["errors"]), result["errors"])
        self.assertEqual(self.leanctx_toml.read_text(), text)

    def test_an_invalid_config_is_never_rewritten(self):
        self.full_stack()
        text = 'tool_profile = "power\n[oops\n'
        self.put(self.leanctx_toml, text)
        code, result = self.wire_gate()
        self.assertNotEqual(code, 0)
        self.assertEqual(self.leanctx_toml.read_text(), text)


class RetiredWiringVerifyTests(StackCase):
    """verify fails while a retired tool's wiring is still in place at user scope (project scope only warns)."""

    @needs_toml
    def test_a_clean_stack_passes_the_check(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        check = self.check(self.js("verify")[1], "retired-wiring")
        self.assertEqual(check["status"], "pass")

    def test_leftover_rtk_and_context_mode_wiring_fails_verify_and_says_where(self):
        self.legacy_stack()
        code, result = self.js("verify", "--platform", "both")
        check = self.check(result, "retired-wiring")
        self.assertEqual((code, check["status"]), (1, "fail"))
        for needle in ("rtk hook claude", "rtk hook codex", "context-mode", "hook.mjs", "retire --tools rtk,context_mode"):
            self.assertIn(needle, check["message"])
        tools = {f["tool"] for f in check["detail"]["findings"]}
        self.assertEqual(tools, {"rtk", "context_mode"})

    @needs_toml
    def test_it_passes_again_after_retire(self):
        self.legacy_stack()
        self.assertEqual(self.js("retire", "--tools", "all", "--yes", "--platform", "both")[0], 0)
        self.assertEqual(self.check(self.js("verify", "--platform", "both")[1], "retired-wiring")["status"], "pass")

    @needs_toml
    def test_an_enabled_context_mode_plugin_counts_as_wiring(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        settings = self.jread(self.settings)
        settings["enabledPlugins"] = {"context-mode@context-mode": True}
        self.put(self.settings, settings)
        check = self.check(self.js("verify")[1], "retired-wiring")
        self.assertEqual(check["status"], "fail")
        self.assertIn("plugin", check["message"])

    def test_an_unrelated_enabled_plugin_does_not_soften_the_failure(self):
        self.legacy_stack()
        settings = self.jread(self.settings)
        settings["enabledPlugins"]["some-plugin@market"] = True
        self.put(self.settings, settings)
        check = self.check(self.js("verify", "--platform", "both")[1], "retired-wiring")
        self.assertEqual(check["status"], "fail")
        self.assertNotIn("owns", check["message"])

    @needs_toml
    def test_project_scope_registrations_only_warn(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        self.put(self.proj / ".mcp.json", {"mcpServers": {"context-mode": {"command": "context-mode"}}})
        check = self.check(self.js("verify", "--project", str(self.proj))[1], "retired-wiring")
        self.assertEqual(check["status"], "warn")
        self.assertIn(".mcp.json", check["message"])

    def test_platform_scopes_the_search(self):
        self.legacy_stack()
        self.assertEqual(self.js("retire", "--tools", "all", "--yes", "--platform", "claude")[0], 0)
        self.assertEqual(self.check(self.js("verify", "--platform", "claude")[1], "retired-wiring")["status"], "pass")
        self.assertEqual(self.check(self.js("verify", "--platform", "codex")[1], "retired-wiring")["status"], "fail")


# ===================================================================== doctor / repair
class DoctorRepairTests(StackCase):
    def test_doctor_reports_and_plans_without_writing(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("doctor")
        self.assertEqual(code, 1)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result["command"], "doctor")
        self.assertTrue(result["checks"])
        paths = {i.get("path") for i in result["repair_plan"]["items"]}
        self.assertIn(str(self.claude_json), paths)
        self.assertIn(str(self.settings), paths)

    @needs_toml
    def test_doctor_on_healthy_stack_has_empty_repair_plan(self):
        self.full_stack()
        self.assertEqual(self.wire_all(extra=("--opt-in", "telemetry_off"))[0], 0)
        code, result = self.js("doctor")
        self.assertEqual(code, 0)
        self.assertEqual(result["repair_plan"]["items"], [])

    def assert_repair_shows_missing_installer(self):
        self.hosts(codex=False)
        self.fake_installers()
        stack.si.grant(["graphify"], ["install"], "fixture", self.home, self.env)
        command = ("repair", "--tools", "graphify", "--platform", "claude")
        code, result = self.js(*command, "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertIn("install", result)
        argv = result["install"][0]["steps"][0]["argv"]
        self.assertEqual(argv, [str(self.bin / "uv"), "tool", "install", "--upgrade", "graphifyy[mcp]"])
        self.assertIn("consent: graphify install", result["consent_existing"])
        self.assertEqual(result["consent_needed"], ["consent: graphify wire"])

        out, err = io.StringIO(), io.StringIO()

        def decline(_prompt):
            preview = out.getvalue()
            self.assertIn(" ".join(argv), preview)
            self.assertIn("Existing consent", preview)
            self.assertIn("Consent to be recorded", preview)
            return "n"

        before = self.snapshot()
        code = stack.main(["--home", str(self.home), *command], env=self.env, stdout=out,
                          stderr=err, stdin_isatty=True, input_fn=decline)
        self.assertEqual(code, 2, err.getvalue())
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.snapshot(), before)

    def test_repair_needs_yes_and_consent(self):
        self.assert_repair_shows_missing_installer()
        self.full_stack()
        code, result = self.js("repair")
        self.assertEqual(code, 2)
        code, result = self.js("repair", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("--tools", result["error"])

    @needs_toml
    def test_repair_converges_a_broken_stack(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        # break it: drop host entries, re-add conflicting hooks, reset lean-ctx config
        claude = self.jread(self.claude_json)
        claude["mcpServers"].pop("leanctx")
        claude["mcpServers"]["lean-ctx"] = {"command": "lean-ctx", "args": ["mcp"]}
        self.put(self.claude_json, claude)
        settings = self.jread(self.settings)
        settings["hooks"]["PostToolUse"] = [{"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook observe"}]}]
        self.put(self.settings, settings)
        self.leanctx_toml.write_text('excluded_commands = ["git"]\n')
        self.assertEqual(self.js("verify")[0], 1)
        code, result = self.js("repair", "--tools", "all", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.js("verify")[0], 0)
        self.assertTrue(result["verify"]["ok"])

    @needs_toml
    def test_repair_without_standing_opt_ins_leaves_gated_problems(self):
        self.full_stack()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        code, result = self.js("repair", "--tools", "all", "--yes")
        self.assertEqual(code, 1)  # verify still fails: gated fixes not consented
        self.assertIn("hook rewrite", self.settings.read_text())


class LeanctxInstructionBlockCliTests(StackCase):
    """lean-ctx's marked rules block in CLAUDE.md / AGENTS.md: removed only under repair_tool_config."""
    CLAUDE_MD = ("# my rules\n\n<!-- lean-ctx -->\n<!-- lean-ctx-claude-v13 -->\n## LeanCTX\nUse ctx_shell.\n"
                 "<!-- /lean-ctx -->\n\n## Mine\nkeep this\n")
    CLAUDE_MD_CLEANED = "# my rules\n\n## Mine\nkeep this\n"
    AGENTS_MD = "# agents\n\n<!-- lean-ctx -->\nrules\n<!-- /lean-ctx -->\n"
    AGENTS_MD_CLEANED = "# agents\n"

    def seed(self):
        self.full_stack()
        self.claude_md = self.put(self.home / ".claude" / "CLAUDE.md", self.CLAUDE_MD)
        self.agents_md = self.put(self.home / ".codex" / "AGENTS.md", self.AGENTS_MD)

    @needs_toml
    def test_without_the_opt_in_the_block_stays_and_the_plan_shows_the_removal(self):
        self.seed()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD)
        plan = self.js("plan", "--tools", "all")[1]
        items = [i for i in plan["wire"]["items"] if i.get("path") == str(self.claude_md)]
        self.assertEqual(len(items), 1, [i.get("path") for i in plan["wire"]["items"]])
        self.assertEqual((items[0]["gate"], items[0]["granted"]), ("repair_tool_config", False))
        self.assertIn("-<!-- lean-ctx -->", items[0]["diff"])
        self.assertIn("repair_tool_config", plan["wire"]["pending_opt_ins"])

    @needs_toml
    def test_repair_under_the_opt_in_removes_exactly_the_lean_ctx_blocks(self):
        self.seed()
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD_CLEANED)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD_CLEANED)
        backed_up = [p.read_text() for p in (self.home / ".optimax" / "stack" / "backups").rglob("*") if p.is_file()]
        self.assertIn(self.CLAUDE_MD, backed_up)
        self.assertIn(self.AGENTS_MD, backed_up)
        self.assertEqual(self.check(self.js("verify")[1], "instruction-leanctx-block")["status"], "pass")

    @needs_toml
    def test_platform_scope_limits_the_removal_to_that_hosts_file(self):
        self.seed()
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "claude", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD_CLEANED)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD)

    @needs_toml
    def test_wiring_other_tools_leaves_the_lean_ctx_block_alone(self):
        self.seed()
        code, result = self.js("wire", "--tools", "graphify", "--yes", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD)

    @needs_toml
    def test_unbalanced_markers_are_reported_and_that_file_is_left_alone(self):
        self.seed()
        broken = "# my rules\n\n<!-- lean-ctx -->\n## LeanCTX\n"
        self.claude_md.write_text(broken)
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), broken)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD_CLEANED)
        notes = [n for n in result["notes"] if "unbalanced" in n]
        self.assertTrue(any(str(self.claude_md) in n for n in notes), result["notes"])
        check = self.check(self.js("verify")[1], "instruction-leanctx-block")
        self.assertEqual(check["status"], "warn")
        self.assertIn("unbalanced", check["message"])


# ===================================================================== retired tools are never wired, aliases, updaters
LEGACY_CM_CLAUDE = {"command": "/opt/cm/bin/context-mode", "args": ["server", "--agent", "claude-code"]}
LEGACY_CM_CODEX = ('[mcp_servers.context-mode]\ncommand = "/usr/local/bin/node"\n'
                   'args = ["/opt/lib/node_modules/context-mode/server.mjs", "--agent", "codex"]\n'
                   'omit_tools_from = ["deferred"]\n')


class ActiveToolScopeTests(StackCase):
    """0.7.0: Graphify, agentmemory and LeanCTX are the active tools; RTK and Context Mode are retired."""

    def grant_legacy_consent(self):
        stack.si.grant(["rtk", "context_mode"], ["install", "wire"], "test (0.6.1 consent)", self.home, self.env)

    @needs_toml
    def test_all_means_the_three_active_tools_everywhere(self):
        self.full_stack()
        self.assertEqual(self.js("plan", "--tools", "all")[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.wire_all()[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.js("verify", "--tools", "all")[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.js("repair", "--tools", "all", "--yes")[1]["tools"], ["graphify", "agentmemory", "leanctx"])

    def test_tool_mutations_require_explicit_selection_even_with_stored_consent(self):
        self.hosts(codex=False)
        self.fake_tools(("graphify", "graphify-mcp", "agentmemory"))
        self.fake_installers()
        stack.si.grant(["graphify", "agentmemory"], ["install", "wire"], "fixture", self.home, self.env)
        before = self.snapshot()
        for command in ("install", "update", "wire", "repair"):
            with self.subTest(command=command):
                code, result = self.js(command, "--yes", "--platform", "claude")
                self.assertEqual(code, 2, {key: result.get(key) for key in ("tools", "error")})
                self.assertIn("--tools", result["error"])
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.calls(), [])

    def test_naming_a_retired_tool_is_refused_by_every_command_but_retire_and_status(self):
        self.full_stack()
        before = self.snapshot()
        for command in ("plan", "install", "update", "wire", "repair", "verify", "doctor", "migrate"):
            for tools in ("rtk", "context_mode", "graphify,context_mode"):
                code, result = self.js(command, "--tools", tools, "--yes")
                self.assertEqual(code, 2, (command, tools, result))
                self.assertIn("retire", result["error"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.js("status", "--tools", "rtk")[0], 0)

    @needs_toml
    def test_retired_consent_does_not_bring_the_tools_back(self):
        self.full_stack()
        self.fake_installers()
        self.assertEqual(self.wire_all()[0], 0)
        stack.si.grant(list(rt.ACTIVE_TOOLS), ["install"], "test", self.home, self.env)
        self.grant_legacy_consent()
        self.assertTrue(stack.si.granted("rtk", "wire", self.home, self.env))
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")
        self.assertEqual((code, result["tools"]), (0, ["graphify", "agentmemory", "leanctx"]), result)
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        self.assertNotIn("context-mode", self.jread(self.claude_json)["mcpServers"])
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "both")
        self.assertEqual((code, result["tools"]), (0, ["graphify", "agentmemory", "leanctx"]), result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify", "agentmemory", "leanctx"})
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        code, result = self.js("update", "--tools", "all", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual({r["tool"] for r in result["results"]}, {"graphify", "agentmemory", "leanctx"})
        self.assertFalse(any("rtk" in c or "context-mode" in c for c in self.calls()))
        self.assertFalse((self.home / ".rtk-init-called").exists())
        self.assertFalse((self.home / ".cm-setup-args").exists())

    @needs_toml
    def test_the_update_re_wire_ignores_retired_consent(self):
        self.full_stack()
        self.fake_installers()
        self.assertEqual(self.wire_all()[0], 0)
        self.grant_legacy_consent()
        code, result = self.js("update", "--tools", "leanctx", "--yes")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["rewire"]["ok"])
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        self.assertNotIn("context-mode", self.jread(self.claude_json)["mcpServers"])

    @needs_toml
    def test_wire_leaves_a_context_mode_registration_alone_instead_of_folding_its_alias(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"user-context-mode": {"command": "context-mode", "args": [], "env": {"CM_X": "2"}},
                                "context-mode": LEGACY_CM_CLAUDE}
        self.put(self.claude_json, claude)
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        servers = self.jread(self.claude_json)["mcpServers"]
        self.assertEqual(servers["user-context-mode"]["env"], {"CM_X": "2"})
        self.assertEqual(servers["context-mode"], LEGACY_CM_CLAUDE)

    def test_status_names_the_active_and_retired_tools_and_still_reports_all_five_versions(self):
        self.fake_tools()
        self.hosts()
        result = self.js("status")[1]
        self.assertEqual(result["active_tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(result["retired_tools"], ["context_mode", "rtk"])
        self.assertEqual(set(result["versions"]), set(rt.ACTIVE_TOOLS) | set(rt.RETIRED_TOOLS))
        self.assertEqual(result["consent"]["tools"]["rtk"], {"install": False, "wire": False})


# ===================================================================== manifest migration
class MigrationTests(StackCase):
    """A manifest from Optimax 0.5 to 0.7.2 (five-tool-stack/v1) is read, never modified, and migrated on demand."""

    def put_legacy(self):
        self.fake_tools()
        payload, _ = rt.plan_manifest(self.mf_env(), self.home)
        legacy = {"schema": rt.LEGACY_MANIFEST_SCHEMA, "scope": "user-global", "profile": "five_tool_stack",
                  "tools": dict(payload["tools"]), "hosts": payload["hosts"],
                  "coordination": dict(payload["coordination"], rtk_rewrite="shell-rewrite-only")}
        for tool in rt.RETIRED_TOOLS:
            definition = rt.TOOL_DEFINITIONS[tool]
            legacy["tools"][tool] = {"identity": {"name": tool, "package": definition["package"],
                                                  "executable": definition["executable"]},
                                     "command": str(self.bin / definition["executable"]), "args": definition["args"],
                                     "env": {}, "transport": definition["transport"], "version": "2.2.4",
                                     "capabilities": definition["capabilities"]}
        self.put(self.legacy_manifest, legacy)
        return hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest()

    def test_read_only_commands_report_the_legacy_source_and_write_nothing(self):
        self.put_legacy()
        self.hosts()
        before = self.snapshot()
        for argv in (("status",), ("plan", "--tools", "all"), ("migrate", "--dry-run")):
            code, result = self.js(*argv)
            self.assertEqual(code, 0, (argv, result))
            self.assertEqual(result["manifest"]["source"], "legacy", argv)
            self.assertTrue(result["migration_pending"], argv)
            self.assertEqual(self.snapshot(), before, argv)
        self.assertFalse((self.home / ".optimax").exists())

    def test_verify_reports_the_pending_migration_and_writes_nothing(self):
        self.put_legacy()
        before = self.snapshot()
        code, result = self.js("verify", "--tools", "all")
        manifest = self.check(result, "manifest")
        self.assertEqual(manifest["status"], "warn")
        self.assertIn("migrate", manifest["message"])
        self.assertEqual(result["manifest"]["source"], "legacy")
        self.assertTrue(result["migration_pending"])
        self.assertEqual(self.snapshot(), before)

    def test_status_with_no_manifest_has_nothing_pending(self):
        result = self.js("status")[1]
        self.assertEqual(result["manifest"]["source"], "none")
        self.assertFalse(result["migration_pending"])

    def test_migrate_writes_the_new_manifest_and_never_touches_the_legacy_file(self):
        digest = self.put_legacy()
        code, result = self.js("migrate")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["changed"])
        self.assertEqual(result["source"], "legacy")
        self.assertEqual(result["path"], str(self.manifest))
        manifest = self.jread(self.manifest)
        self.assertEqual(manifest["schema"], rt.MANIFEST_SCHEMA)
        self.assertEqual(list(manifest["tools"]), list(rt.ACTIVE_TOOLS))
        self.assertEqual(set(manifest["retired"]), set(rt.RETIRED_TOOLS))
        self.assertEqual(manifest["migration"], {"from_schema": rt.LEGACY_MANIFEST_SCHEMA,
                                                 "from_path": str(self.legacy_manifest), "completed": True})
        self.assertNotIn("rtk_rewrite", manifest["coordination"])
        self.assertEqual(hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest(), digest)
        after = self.js("status")[1]
        self.assertEqual(after["manifest"]["source"], "current")
        self.assertFalse(after["migration_pending"])

    def test_migrate_is_idempotent(self):
        digest = self.put_legacy()
        self.assertTrue(self.js("migrate")[1]["changed"])
        first = self.snapshot()
        code, result = self.js("migrate")
        self.assertEqual(code, 0, result)
        self.assertFalse(result["changed"])
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest(), digest)

    def test_migrate_with_no_manifest_at_all_reports_nothing_to_migrate(self):
        before = self.snapshot()
        code, result = self.js("migrate")
        self.assertEqual(code, 0, result)
        self.assertFalse(result["changed"])
        self.assertEqual(result["source"], "none")
        self.assertIn("nothing to migrate", result["message"])
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_a_mutating_command_migrates_as_a_side_effect(self):
        self.full_stack()
        self.manifest.unlink()
        digest = self.put_legacy()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.manifest)["migration"]["from_schema"], rt.LEGACY_MANIFEST_SCHEMA)
        self.assertEqual(hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest(), digest)

    def test_retire_carries_a_legacy_manifest_over(self):
        """CL-037: the docs say the next retire migrates; the old file stays as it is."""
        digest = self.put_legacy()
        self.hosts()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "both")
        self.assertEqual(code, 0, result)
        status = self.js("status")[1]
        self.assertEqual(status["manifest"]["source"], "current")
        self.assertFalse(status["migration_pending"])
        self.assertEqual(self.jread(self.manifest)["migration"]["from_schema"], rt.LEGACY_MANIFEST_SCHEMA)
        self.assertEqual(hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest(), digest)

    def test_install_with_everything_installed_carries_a_legacy_manifest_over(self):
        digest = self.put_legacy()
        self.hosts()
        code, result = self.js("install", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.js("status")[1]["manifest"]["source"], "current")
        self.assertFalse(self.js("status")[1]["migration_pending"])
        self.assertEqual(hashlib.sha256(self.legacy_manifest.read_bytes()).hexdigest(), digest)

    def test_dry_runs_leave_the_legacy_manifest_pending_and_write_nothing(self):
        self.put_legacy()
        self.hosts()
        before = self.snapshot()
        self.assertEqual(self.js("retire", "--tools", "rtk,context_mode", "--yes", "--dry-run", "--platform", "both")[0], 0)
        self.assertEqual(self.js("install", "--tools", "graphify", "--yes", "--dry-run", "--platform", "claude")[0], 0)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.js("status")[1]["migration_pending"])

    def test_the_current_manifest_wins_over_a_legacy_one(self):
        self.put_legacy()
        self.js("migrate")
        self.legacy_manifest.write_text("{}")
        result = self.js("status")[1]
        self.assertEqual(result["manifest"]["source"], "current")

    def test_the_per_tool_command_override_has_a_new_name_and_keeps_the_old_one_as_a_fallback(self):
        alt = self.base / "alt"
        alt.mkdir()
        write_exe(alt / "lean-ctx", STASH_SOURCES["lean-ctx"])
        for name in ("OPTIMAX_LEANCTX_COMMAND", "FIVE_TOOL_LEANCTX_COMMAND"):
            with self.subTest(name=name):
                self.put_legacy()
                legacy = self.jread(self.legacy_manifest)
                legacy["tools"]["leanctx"]["command"] = str(self.base / "gone" / "lean-ctx")  # no longer resolvable
                self.put(self.legacy_manifest, legacy)
                if self.manifest.exists():
                    self.manifest.unlink()
                code, result = self.js("migrate", env={name: str(alt / "lean-ctx")})
                self.assertEqual(code, 0, result)
                self.assertEqual(self.jread(self.manifest)["tools"]["leanctx"]["command"], str(alt / "lean-ctx"))


# ===================================================================== retire
class RetireCliTests(StackCase):
    """A real-shaped 0.6.1 wiring of all five tools (StackCase.legacy_stack), then `retire`."""

    def retire(self, *extra, tools="rtk,context_mode", **kwargs):
        return self.js("retire", "--tools", tools, "--yes", "--platform", "both", *extra, **kwargs)

    def test_needs_explicit_retired_tools(self):
        self.legacy_stack()
        before = self.snapshot()
        for argv in (("retire", "--yes"), ("retire", "--tools", "graphify", "--yes"),
                     ("retire", "--tools", "rtk,leanctx", "--yes")):
            code, result = self.js(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("rtk", result["error"])
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_plan_lists_leftover_retired_wiring_and_the_command_to_remove_it(self):
        self.legacy_stack()
        result = self.js("plan", "--tools", "all", "--platform", "both")[1]
        self.assertEqual({f["tool"] for f in result["retired"]["findings"]}, {"rtk", "context_mode"})
        self.assertIn("retire --tools rtk,context_mode", result["retired"]["next"])
        self.assertEqual(self.retire()[0], 0)
        result = self.js("plan", "--tools", "all", "--platform", "both")[1]
        self.assertEqual(result["retired"], {"findings": [], "next": None})
        code, out, _ = self.cli("plan", "--tools", "all", "--platform", "both")
        self.assertNotIn("retire --tools", out)

    def test_the_refusal_message_names_the_retire_command_with_rtk_first(self):
        self.legacy_stack()
        error = self.js("wire", "--tools", "rtk", "--yes")[1]["error"]
        self.assertIn("stack.py retire --tools rtk,context_mode --yes", error)

    @needs_toml
    def test_all_means_both_retired_tools(self):
        self.legacy_stack()
        code, result = self.retire(tools="all")
        self.assertEqual((code, result["tools"]), (0, ["context_mode", "rtk"]), result)

    @needs_toml
    def test_without_yes_it_prints_the_plan_with_diffs_and_changes_nothing(self):
        self.legacy_stack()
        before = self.snapshot()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--platform", "both")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)
        paths = {i["path"] for i in result["items"] if i["kind"] == "file"}
        self.assertEqual(paths, {str(self.claude_json), str(self.settings), str(self.codex_hooks), str(self.codex_toml)})
        removed = [line for i in result["items"] for line in i["diff"].splitlines() if line.startswith("-")]
        self.assertTrue(any('"command": "rtk hook claude"' in line for line in removed))
        self.assertTrue(any("context-mode/hook.mjs" in line for line in removed))
        self.assertIn("revoke", " ".join(result["consent_changes"]))

    def test_p5_c3r1_dry_run_with_nothing_to_retire_says_so(self):
        self.hosts()  # hosts exist, but nothing is wired and no consent is recorded
        for extra in (("--dry-run",), ("--yes",)):
            code, out, err = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "both", *extra)
            self.assertEqual(code, 0, (extra, out, err))
            self.assertIn("nothing to retire", out + err, extra)
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--platform", "both", "--dry-run")
        self.assertIn("nothing to retire", result["message"])

    def test_retire_preview_points_out_compound_rtk_hooks_on_codex(self):
        self.hosts(claude=False)
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "rtk hook codex && echo audit"}]}]}})
        code, result = self.js("retire", "--tools", "rtk", "--platform", "codex", "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["items"], [])
        self.assertTrue(any("hooks.json" in n and "manual review" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_p5_c3r1_retire_with_something_to_unwire_does_not_say_nothing_to_retire(self):
        self.legacy_stack()
        code, out, err = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "both", "--dry-run")
        self.assertNotIn("nothing to retire", out + err)

    @needs_toml
    def test_dry_run_writes_nothing_and_records_nothing(self):
        self.legacy_stack()
        before = self.snapshot()
        code, result = self.retire("--dry-run")
        self.assertEqual(code, 0)
        self.assertTrue(result["dry_run"])
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_unwires_every_shape_and_keeps_every_sibling(self):
        self.legacy_stack()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        settings = self.jread(self.settings)
        self.assertNotIn("rtk hook", json.dumps(settings))
        self.assertIn("lean-ctx hook rewrite", json.dumps(settings))  # unrelated lean-ctx hooks are not retire's business
        self.assertEqual(settings["enabledPlugins"], {"context-mode@context-mode": False, "other@x": True})
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify"})
        hooks = self.jread(self.codex_hooks)["hooks"]
        text = json.dumps(hooks)
        self.assertNotIn("context-mode", text)
        self.assertNotIn("rtk hook", text)
        self.assertEqual([h["hooks"][0]["command"] for h in hooks["PreToolUse"]], [AM_PRE])
        self.assertEqual(hooks["SessionStart"][0]["hooks"][0]["command"], "echo keep-me")
        self.assertEqual(list(tomllib.loads(self.codex_toml.read_text())["mcp_servers"]), ["graphify"])
        self.assertIn("# my codex config", self.codex_toml.read_text())
        self.assertTrue(any("/hooks" in n for n in result["notes"]))  # Codex must re-trust the changed hooks

    @needs_toml
    def test_backs_up_every_touched_file_and_records_the_change(self):
        self.legacy_stack()
        originals = {str(p): p.read_bytes() for p in (self.claude_json, self.settings, self.codex_hooks, self.codex_toml)}
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertEqual(len(result["backups"]), 4)
        backed = {Path(b).read_bytes() for b in result["backups"]}
        self.assertEqual(backed, set(originals.values()))
        self.assertTrue(all(str(self.home / ".optimax" / "stack" / "backups") in b for b in result["backups"]))
        self.assertEqual(sorted(result["applied"]), sorted(originals))

    @needs_toml
    def test_revokes_install_and_wire_consent_for_the_retired_tools_only(self):
        self.legacy_stack()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        for tool in ("rtk", "context_mode"):
            for cap in ("install", "wire"):
                self.assertFalse(stack.si.granted(tool, cap, self.home, self.env), (tool, cap))
        self.assertTrue(stack.si.granted("graphify", "wire", self.home, self.env))
        log = self.jread(self.consent)["log"]
        self.assertEqual(len([e for e in log if e["action"] == "revoke"]), 4)
        self.assertEqual(sorted(result["consent_revoked"]), ["context_mode:install", "context_mode:wire",
                                                              "rtk:install", "rtk:wire"])

    @needs_toml
    def test_forgets_the_recorded_context_mode_projections(self):
        self.legacy_stack()
        self.assertEqual(self.retire()[0], 0)
        projections = stack.hosts_mod.load_receipts(self.env, self.home)["projections"]
        self.assertNotIn("context-mode", projections["claude"])
        self.assertNotIn("context-mode", projections["codex"])
        self.assertIn("graphify", projections["claude"])

    @needs_toml
    def test_is_idempotent(self):
        self.legacy_stack()
        self.assertEqual(self.retire()[0], 0)
        first, consent = self.snapshot(), self.consent.read_bytes()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["applied"], [])
        self.assertEqual(result["consent_revoked"], [])
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(self.consent.read_bytes(), consent)

    @needs_toml
    def test_keeps_binaries_and_data_and_reports_how_to_remove_them(self):
        self.legacy_stack()
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertTrue((self.bin / "rtk").is_file())
        self.assertEqual((self.bin / "context-mode").read_bytes(), self.cm_bin_before)
        self.assertTrue((self.home / ".context-mode" / "sessions.db").is_file())
        self.assertIn(str(self.home / ".context-mode"), result["data_dirs"]["context_mode"])
        self.assertTrue(any("npm uninstall -g context-mode" in h for h in result["uninstall_hints"]["context_mode"]))
        self.assertTrue(result["uninstall_hints"]["rtk"])
        self.assertTrue(any(str(self.bin / "rtk") in h for h in result["uninstall_hints"]["rtk"]))

    @needs_toml
    def test_after_retire_nothing_wires_them_back(self):
        self.legacy_stack()
        self.assertEqual(self.retire()[0], 0)
        stack.si.grant(["rtk", "context_mode"], ["install", "wire"], "stale", self.home, self.env)  # even stale consent
        self.assertEqual(self.js("wire", "--tools", "all", "--yes", "--platform", "both")[0], 0)
        # Verify may fail on the half-wired fixture; repair must not re-wire retired tools.
        self.js("repair", "--tools", "all", "--yes", "--platform", "both")
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        self.assertNotIn("context-mode", json.dumps(self.jread(self.claude_json)["mcpServers"]))
        self.assertNotIn("context-mode", self.codex_toml.read_text())

    def test_tools_argument_retires_only_what_is_named(self):
        self.legacy_stack()
        code, result = self.retire(tools="rtk")
        self.assertEqual(code, 0, result)
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        self.assertIn("context-mode", self.codex_hooks.read_text())
        self.assertIn("context-mode", self.jread(self.claude_json)["mcpServers"])
        self.assertFalse(stack.si.granted("rtk", "wire", self.home, self.env))
        self.assertTrue(stack.si.granted("context_mode", "wire", self.home, self.env))

    def test_platform_limits_the_hosts_touched(self):
        self.legacy_stack()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        self.assertNotIn("rtk hook", self.settings.read_text())
        self.assertIn("rtk hook codex", self.codex_hooks.read_text())
        self.assertIn("context-mode", self.codex_toml.read_text())

    @needs_toml
    def test_an_unrelated_enabled_plugin_never_refuses_retire_and_force_is_inert(self):
        self.legacy_stack()
        settings = self.jread(self.settings)
        settings["enabledPlugins"]["some-plugin@market"] = True
        self.put(self.settings, settings)
        code, result = self.retire("--force")
        self.assertEqual(code, 0, result)
        self.assertNotIn("rtk hook", self.settings.read_text())
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["some-plugin@market"], True)

    @needs_toml
    def test_an_enabled_plugin_needs_its_own_opt_in(self):
        self.legacy_stack()
        settings = self.jread(self.settings)
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["context-mode@context-mode"], True)
        self.assertIn("disable_cm_plugin", result["pending_opt_ins"])
        self.assertTrue(any("plugin" in n and "context-mode@context-mode" in n for n in result["notes"]))
        code, result = self.retire("--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 0, result)
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["context-mode@context-mode"], False)

    @needs_toml
    def test_a_failed_host_write_keeps_consent_and_does_not_record_the_plugin_opt_in(self):
        """P4a-R1-06: a retire that did not finish revokes nothing and stores no opt-in; running it again completes it."""
        self.legacy_stack()
        settings = self.jread(self.settings)
        settings["enabledPlugins"]["context-mode@context-mode"] = True
        self.put(self.settings, settings)
        real = stack.hosts_mod._validate_written

        def fail_for_hooks(path, text):
            if Path(path).name == "hooks.json":
                raise ValueError("simulated post-write validation failure")
            return real(path, text)

        with mock.patch.object(stack.hosts_mod, "_validate_written", side_effect=fail_for_hooks):
            code, result = self.retire("--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 1, result)
        self.assertEqual(result["consent_revoked"], [])
        self.assertTrue(stack.si.granted("context_mode", "wire", self.home, self.env))
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env))
        self.assertFalse(any("no host file was changed" in n for n in result["notes"]), result["notes"])
        self.assertTrue(any("not revoked" in n for n in result["notes"]), result["notes"])
        code, result = self.retire("--opt-in", "disable_cm_plugin")  # the failure is gone: the retry finishes the job
        self.assertEqual(code, 0, result)
        self.assertFalse(stack.si.granted("context_mode", "wire", self.home, self.env))
        # The first run already disabled the plugin in settings.json; the retry only removes hooks.json,
        # so no gated change is applied and the opt-in stays unrecorded (fh/F-P3-5).
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env))

    def test_retire_with_nothing_to_retire_does_not_record_disable_cm_plugin(self):
        self.hosts(claude=True, codex=False)
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}})
        code, result = self.js("retire", "--tools", "rtk", "--yes", "--platform", "claude",
                               "--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["items"], [], result)
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env), result)
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["lean-ctx@lean-ctx"], True)

    @needs_toml
    def test_a_disabled_plugin_is_reported_as_staying_disabled(self):
        self.legacy_stack()
        code, result = self.retire()
        self.assertTrue(any("disabled" in n and "context-mode@context-mode" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_project_scope_registrations_are_reported_and_left_alone(self):
        self.legacy_stack()
        claude = self.jread(self.claude_json)
        claude["projects"] = {"/work/app": {"mcpServers": {"context-mode": {"command": "context-mode"}}}}
        self.put(self.claude_json, claude)
        code, result = self.retire()
        self.assertEqual(code, 0, result)
        self.assertIn("context-mode", self.jread(self.claude_json)["projects"]["/work/app"]["mcpServers"])
        self.assertTrue(any("/work/app" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_a_malformed_host_file_is_reported_and_left_untouched(self):
        self.legacy_stack()
        self.codex_hooks.write_text("{broken")
        code, result = self.retire()
        self.assertEqual(code, 1)
        self.assertEqual(self.codex_hooks.read_text(), "{broken")
        self.assertTrue(any("not valid JSON" in e for e in result["errors"]), result["errors"])

    @needs_toml
    def test_ci_skips_host_writes(self):
        self.legacy_stack()
        before = {p: p.read_bytes() for p in (self.claude_json, self.settings, self.codex_hooks, self.codex_toml)}
        code, result = self.retire(env={"CI": "true"})
        self.assertEqual(code, 0, result)
        self.assertTrue(result["host_writes_skipped"])
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    @needs_toml
    def test_interactive_confirmation(self):
        self.legacy_stack()
        code, out, _ = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "both", tty=True, answers=["n"])
        self.assertEqual(code, 2)
        self.assertIn("rtk hook claude", out)
        self.assertTrue(stack.si.granted("rtk", "wire", self.home, self.env))
        code, out, _ = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "both", tty=True, answers=["y"])
        self.assertEqual(code, 0, out)
        self.assertFalse(stack.si.granted("rtk", "wire", self.home, self.env))

    def test_works_without_any_host_directory(self):
        stack.si.grant(["rtk"], ["install", "wire"], "legacy", self.home, self.env)
        code, result = self.js("retire", "--tools", "rtk", "--yes")
        self.assertEqual(code, 0, result)
        self.assertFalse(stack.si.granted("rtk", "wire", self.home, self.env))


@needs_toml
class AliasFoldingAndPluginTests(StackCase):
    def test_wire_folds_duplicate_keys_and_disables_the_leanctx_plugin(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {
            "lean-ctx-standalone": {"command": "lean-ctx", "args": ["mcp"], "env": {"LEAN_CTX_X": "1"}},
            "user-context-mode": {"command": "context-mode", "args": [], "env": {"CM_X": "2"}}}
        self.put(self.claude_json, claude)
        settings = self.jread(self.settings)
        settings.setdefault("enabledPlugins", {})["lean-ctx@lean-ctx"] = True
        self.put(self.settings, settings)
        before = self.js("verify")[1]
        self.assertEqual(self.check(before, "duplicates")["status"], "fail")
        code, result = self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})
        self.assertEqual(code, 0, result)
        servers = self.jread(self.claude_json)["mcpServers"]
        self.assertEqual(set(servers), {"graphify", "agentmemory", "user-context-mode", "leanctx"})
        self.assertEqual(servers["leanctx"]["env"], {"LEAN_CTX_X": "1"})
        plugins = self.jread(self.settings)["enabledPlugins"]
        self.assertIs(plugins["lean-ctx@lean-ctx"], False)
        again = self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})
        self.assertEqual((again[0], again[1]["applied"]), (0, []))


class PluginReplacementSafetyTests(StackCase):
    def test_wire_only_disables_plugins_with_a_selected_leanctx_replacement(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts(codex=False)
        plugins = {"lean-ctx@fixture": True, "context-mode@context-mode": True}
        self.put(self.settings, {"enabledPlugins": plugins})
        self.put(self.claude_json, {"mcpServers": {"leanctx": {"command": "unrelated"},
                                                  "context-mode": {"command": "context-mode"}}})

        def wire(tool, *args):
            return self.js("wire", "--tools", tool, "--yes", "--platform", "claude",
                           "--opt-in", "disable_cm_plugin", *args)

        for tool in ("graphify", "leanctx"):
            with self.subTest(tool=tool):
                _, preview = wire(tool, "--dry-run")
                self.assertFalse([i for i in preview["items"] if i.get("gate") == "disable_cm_plugin"])
        self.assertEqual(self.jread(self.settings)["enabledPlugins"], plugins)
        _, preview = wire("leanctx", "--adopt", "--dry-run")
        item, = [i for i in preview["items"] if i.get("gate") == "disable_cm_plugin"]
        self.assertIn("lean-ctx@fixture", item["description"])
        self.assertNotIn("context-mode@context-mode", item["diff"])
        code, result = wire("leanctx", "--adopt")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["leanctx"]["command"], str(self.bin / "lean-ctx"))
        self.assertEqual(self.jread(self.settings)["enabledPlugins"], {**plugins, "lean-ctx@fixture": False})

    def test_wire_does_not_replace_the_plugin_with_a_non_stdio_registration(self):
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@fixture": True}})
        self.put(self.claude_json, {"mcpServers": {"leanctx": {"command": str(self.bin / "lean-ctx"), "args": ["mcp"],
                                                              "type": "http", "url": "http://127.0.0.1:1"}}})
        code, preview = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                "--opt-in", "disable_cm_plugin", "--dry-run")
        self.assertEqual(code, 1, preview)
        self.assertTrue(any("--adopt" in drift for drift in preview["drift"]))
        self.assertNotIn("disable_cm_plugin", [i.get("gate") for i in preview["items"]])

    def test_wire_keeps_plugin_enabled_if_shared_registration_write_fails(self):
        self.fake_tools(("lean-ctx",))
        self.hosts(codex=False)
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}, "hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "lean-ctx hook rewrite"}]}]}})
        write = stack.hosts_mod._atomic_write

        def deny_replacement(path, *args, **kwargs):
            if path == self.claude_json:
                raise PermissionError("replacement write refused")
            return write(path, *args, **kwargs)

        with mock.patch.object(stack.hosts_mod, "_atomic_write", side_effect=deny_replacement):
            code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                   "--opt-in", "disable_cm_plugin,remove_conflicting_hooks")
        self.assertNotEqual(code, 0, result)
        self.assertTrue(any("replacement write refused" in error for error in result["errors"]), result)
        settings = self.jread(self.settings)
        self.assertIs(settings["enabledPlugins"]["lean-ctx@lean-ctx"], True)
        self.assertNotIn("lean-ctx hook rewrite", json.dumps(settings))


class UpdaterGuardTests(StackCase):
    def test_repair_preserves_instruction_bytes_on_installer_outcomes(self):
        self.hosts()
        self.fake_installers()
        paths = [self.home / '.claude' / 'CLAUDE.md', self.home / '.codex' / 'AGENTS.md']
        originals = [b'claude\xff\r\n', b'codex\xfe\n']
        for path, data in zip(paths, originals):
            path.write_bytes(data)
        for outcome in ('success', 'failure', 'exception'):
            with self.subTest(outcome=outcome):
                calls = []
                def installer(plan, dry_run=True, ctx=None):
                    if dry_run:
                        return real(plan, dry_run=dry_run, ctx=ctx)
                    calls.append(plan.tool)
                    for path in paths:
                        path.write_bytes(b'rewritten')
                    if outcome == 'exception':
                        raise RuntimeError('installer failed')
                    return {'ok': outcome == 'success', 'error': 'installer failed', 'steps': [],
                            'tool': plan.tool, 'version': None, 'path': None}
                real = stack.si.run_plan
                with mock.patch.object(stack.si, 'run_plan', side_effect=installer), \
                     mock.patch.object(stack.si, 'record_install'):
                    try:
                        self.js('repair', '--tools', 'leanctx', '--yes', '--platform', 'claude')
                    except RuntimeError:
                        self.assertEqual(outcome, 'exception')
                self.assertEqual(calls, ['leanctx'])
                self.assertEqual([path.read_bytes() for path in paths], originals)

    def assert_unreadable_update_snapshot_aborts(self):
        self.hosts(codex=False)
        self.fake_tools(("lean-ctx",))
        self.fake_installers()
        rules = self.put(self.home / ".claude" / "CLAUDE.md", "# keep these rules\n")
        read_bytes = Path.read_bytes
        failed = False

        def fail_once(path):
            nonlocal failed
            if path == rules and not failed:
                failed = True
                raise PermissionError("snapshot denied")
            return read_bytes(path)

        with mock.patch.object(Path, "read_bytes", fail_once):
            code, result = self.js("update", "--platform", "claude", "--tools", "leanctx", "--yes")
        self.assertEqual(code, 1, result)
        self.assertIn(str(rules), result["error"])
        self.assertEqual(rules.read_bytes(), b"# keep these rules\n")
        self.assertEqual(self.calls(), [])

    @needs_toml
    def test_update_restores_instruction_files_and_rewires(self):
        self.full_stack()
        self.fake_installers()
        self.assertEqual(self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})[0], 0)
        claude_md, agents_md = self.home / ".claude" / "CLAUDE.md", self.home / ".codex" / "AGENTS.md"
        self.put(claude_md, "# my rules\n")
        self.put(agents_md, "# my agents\r\nline\n")
        before = (claude_md.read_bytes(), agents_md.read_bytes())
        code, result = self.js("update", "--tools", "leanctx", "--yes", env={"FAKE_UPDATER_TAMPER": "1",
                                                                              "FAKE_CM_SETUP_FAIL": "1"})
        self.assertEqual(code, 0, result)
        self.assertEqual((claude_md.read_bytes(), agents_md.read_bytes()), before)
        self.assertEqual(sorted(result["instruction_files_restored"]), sorted([str(claude_md), str(agents_md)]))
        self.assertTrue(any(str(self.settings) == p for p in result["host_files_changed_by_installer"]))
        # the updater re-added lean-ctx's observe hook; the re-wire (stored opt-in) removed it again
        self.assertNotIn("hook observe", self.settings.read_text())
        self.assertTrue(result["rewire"]["ok"])
        self.assertTrue(list((self.home / ".optimax" / "stack" / "backups").glob("*pre-install")))

    @needs_toml
    def test_update_removes_instruction_files_an_updater_created(self):
        self.full_stack()
        self.fake_installers()
        self.assertEqual(self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})[0], 0)
        (self.home / ".codex").mkdir(exist_ok=True)
        (self.home / ".claude" / "CLAUDE.md").write_text("x")
        (self.home / ".codex" / "AGENTS.md").write_text("y")
        # simulate creation by the updater: the files are absent in the snapshot
        (self.home / ".claude" / "CLAUDE.md").unlink()
        (self.home / ".codex" / "AGENTS.md").unlink()
        code, result = self.js("update", "--tools", "leanctx", "--yes", env={"FAKE_UPDATER_TAMPER": "1"})
        self.assertEqual(code, 0, result)  # the fake updater creates both files; the guard removes them again
        self.assertFalse((self.home / ".claude" / "CLAUDE.md").exists())
        self.assertFalse((self.home / ".codex" / "AGENTS.md").exists())
        self.assertEqual(len(result["instruction_files_restored"]), 2)

    @needs_toml
    def test_wire_restores_instruction_files_a_tool_command_rewrote(self):
        self.full_stack()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", "# my rules\n\n## routing\nkeep me\n")
        before = claude_md.read_bytes()
        code, result = self.wire_all(opt_ins=False, env={"FAKE_GRAPHIFY_TRUNCATE": "1"})
        self.assertEqual(code, 0, result)
        self.assertEqual(claude_md.read_bytes(), before)
        self.assertEqual(result["instruction_files_restored"], [str(claude_md)])

    @needs_toml
    def test_wire_restores_instruction_files_even_when_the_tool_command_fails(self):
        self.full_stack()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", "# my rules\n")
        before = claude_md.read_bytes()
        code, result = self.wire_all(opt_ins=False, env={"FAKE_GRAPHIFY_TRUNCATE": "1", "FAKE_GRAPHIFY_FAIL": "1"})
        self.assertNotEqual(code, 0)
        self.assertEqual(claude_md.read_bytes(), before)
        self.assertIn(str(claude_md), result["instruction_files_restored"])

    def test_wire_restores_instruction_files_when_a_tool_command_raises(self):
        self.full_stack()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", "# my rules\n")
        before = claude_md.read_bytes()
        real = stack.si.run_plan

        def exploding(plan, dry_run=False, ctx=None):
            if plan.tool == "graphify":
                claude_md.write_text("")
                raise RuntimeError("boom")
            return real(plan, dry_run=dry_run, ctx=ctx)

        stack.si.run_plan = exploding
        self.addCleanup(setattr, stack.si, "run_plan", real)
        try:
            code = self.cli("wire", "--tools", "all", "--yes", "--platform", "both", "--json")[0]
        except RuntimeError:
            code = None
        self.assertNotEqual(code, 0)
        self.assertEqual(claude_md.read_bytes(), before)

    def test_wire_restores_both_instruction_files_when_receipt_save_fails(self):
        paths, before, backups = self.wire_with_receipt_failure()
        self.assertEqual([path.read_bytes() for path in paths], before)
        self.assertTrue(all(data in backups for data in before))

    def test_wire_reports_restore_and_receipt_failures_separately(self):
        paths, before, backups = self.wire_with_receipt_failure(fail_restore=True)
        self.assertEqual(paths[1].read_bytes(), before[1])
        self.assertIn(before[0], backups)

    def wire_with_receipt_failure(self, fail_restore=False):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts()
        paths = [self.put(self.home / ".claude" / "CLAUDE.md", ""), self.put(self.home / ".codex" / "AGENTS.md", "")]
        before = [b"claude\xff\r\n", b"codex\xfe\r\n"]
        for path, data in zip(paths, before):
            path.write_bytes(data)
        backups = []
        atomic_write = stack.si.atomic_write

        def run(plan, dry_run=False, ctx=None):
            backups.extend(p.read_bytes() for p in (self.consent.parent / "backups").rglob("*") if p.is_file())
            for path in paths:
                path.write_bytes(b"")
            return {"ok": True, "steps": [{"status": "ok"} for _ in plan.steps]}

        def write(path, *args, **kwargs):
            if fail_restore and path == paths[0]:
                raise PermissionError("instruction destination refused")
            return atomic_write(path, *args, **kwargs)

        with mock.patch.object(stack.si, "run_plan", side_effect=run), \
             mock.patch.object(stack.si, "atomic_write", side_effect=write), \
             mock.patch.object(stack, "save_post_install", side_effect=OSError("receipt destination full")):
            code, result = self.js("wire", "--tools", "graphify", "--platform", "claude", "--yes")
        self.assertNotEqual(code, 0, result)
        errors = result.get("errors", [])
        self.assertTrue(any("receipt" in error and "destination full" in error for error in errors), result)
        if fail_restore:
            self.assertTrue(any("restor" in error and str(paths[0]) in error and "destination refused" in error
                                for error in errors), result)
        return paths, before, backups

    def test_no_rewire_without_wire_consent(self):
        self.assert_unreadable_update_snapshot_aborts()
        self.fake_installers()
        code, result = self.js("install", "--tools", "graphify", "--yes")
        self.assertEqual(code, 0)
        self.assertNotIn("rewire", result)


@needs_toml
class VerifyExtrasTests(StackCase):
    def wired(self):
        self.full_stack()
        self.assertEqual(self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})[0], 0)

    def test_bridge_without_watchdog_is_a_warning(self):
        self.wired()
        self.put(self.home / ".agentmemory" / "bridge.py", "# bridge")
        code, result = self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})
        self.assertEqual(code, 0)
        self.assertEqual(self.check(result, "agentmemory-bridge")["status"], "warn")
        self.assertIn("watchdog", self.check(result, "agentmemory-bridge")["message"])
        write_exe(self.bin / "python3", "import sys\nsys.exit(0)\n")
        result = self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1]
        self.assertEqual(self.check(result, "agentmemory-bridge")["status"], "pass")

    def test_no_bridge_check_without_a_bridge(self):
        self.wired()
        result = self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1]
        self.assertNotIn("agentmemory-bridge", {c["id"] for c in result["checks"]})

    def test_health_failure_reports_the_server_log_tail(self):
        self.wired()
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = "http://127.0.0.1:1"
        self.put(self.manifest, data)
        self.put(self.home / ".agentmemory" / "server.log", "starting\ndownloading iii engine\nEADDRINUSE :3111\n")
        check = self.check(self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1], "agentmemory-health")
        self.assertEqual(check["status"], "fail")
        self.assertIn("EADDRINUSE", check["message"])

    def test_doctor_never_exposes_server_log_secrets(self):
        self.unhealthy_agentmemory("Authorization: Bearer secret-value-123\n")
        for args in (("doctor",), ("doctor", "--json")):
            with self.subTest(args=args):
                code, out, err = self.cli(*args, env={"FAKE_CM_SETUP_FAIL": "1"})
                self.assertIn("agentmemory", out)
                self.assertNotIn("secret-value-123", out + err)

    HINT = ("agentmemory could not download its state/http workers from api.workers.iii.dev: allow that host "
            "(firewall or network policy), or build them and set AGENTMEMORY_WORKER_BIN_DIR to a directory "
            "containing executable `state` and `http` binaries")

    def unhealthy_agentmemory(self, log):
        self.wired()
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = "http://127.0.0.1:1"
        self.put(self.manifest, data)
        self.put(self.home / ".agentmemory" / "server.log", log)
        return self.check(self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1], "agentmemory-health")

    def test_worker_registry_failure_in_the_log_gets_the_download_hint(self):
        check = self.unhealthy_agentmemory("booting\nWorker registry unavailable\n")
        self.assertEqual(check["status"], "fail")
        self.assertIn(self.HINT, check["message"])
        self.assertEqual(check["detail"]["hint"], self.HINT)

    def test_registry_marker_is_found_even_when_the_displayed_tail_is_truncated(self):
        check = self.unhealthy_agentmemory("REGISTRY_UNREACHABLE\n" + ("x" * 300 + "\n") * 5)
        self.assertIn(self.HINT, check["message"])

    def test_unrelated_log_failures_get_no_download_hint(self):
        check = self.unhealthy_agentmemory("starting\nEADDRINUSE :3111\n")
        self.assertEqual(check["status"], "fail")
        self.assertNotIn("AGENTMEMORY_WORKER_BIN_DIR", check["message"])
        self.assertIsNone(check["detail"].get("hint"))

    def test_health_401_with_a_live_livez_is_healthy_and_names_the_endpoint(self):
        self.wired()
        server = HTTPServer(("127.0.0.1", 0), LivezHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = "http://127.0.0.1:%d" % server.server_address[1]
        self.put(self.manifest, data)
        check = self.check(self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1], "agentmemory-health")
        self.assertEqual(check["status"], "pass", check["message"])
        self.assertEqual(check["detail"]["endpoint"], "livez")

    def test_obsolete_cache_heal_hook_is_a_warning_and_removable(self):
        self.wired()
        settings = self.jread(self.settings)
        settings["hooks"]["SessionStart"] = [{"matcher": "startup", "hooks": [{
            "type": "command", "command": 'node "/h/.claude/plugins/cache/context-mode/context-mode/1.0.9/hooks/context-mode-cache-heal.mjs"'}]}]
        self.put(self.settings, settings)
        result = self.js("verify", env={"FAKE_CM_SETUP_FAIL": "1"})[1]
        self.assertEqual(self.check(result, "claude-cm-cache-heal")["status"], "warn")
        self.wire_all(env={"FAKE_CM_SETUP_FAIL": "1"})
        self.assertNotIn("cache-heal", self.settings.read_text())


# ===================================================================== agentmemory connect entries (CLI)
class AgentmemoryConnectEntryCliTests(StackCase):
    CLAUDE_CONNECT = {"command": "npx", "args": ["-y", "@agentmemory/mcp"],
                      "env": {"AGENTMEMORY_SECRET": "${AGENTMEMORY_SECRET:-}", "AGENTMEMORY_TOOLS": "${AGENTMEMORY_TOOLS:-all}",
                              "AGENTMEMORY_URL": "${AGENTMEMORY_URL:-http://localhost:3111}"}}
    @needs_toml
    def test_verify_rejects_missing_absolute_native_npx_on_both_hosts(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        npx = str(self.bin / "npx")
        entry = dict(self.CLAUDE_CONNECT, command=npx)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"] = entry
        self.put(self.claude_json, claude)
        self.codex_toml.write_text(stack_toml.set_server(self.codex_toml.read_text(), "agentmemory", entry))
        verdict = self.js("verify")[1]
        self.assertEqual(self.check(verdict, "codex-mcp")["status"], "fail")
        self.assertEqual(self.check(verdict, "claude-mcp")["status"], "warn")
        write_exe(self.bin / "npx", "pass\n")
        verdict = self.js("verify")[1]
        self.assertEqual(self.check(verdict, "codex-mcp")["status"], "pass")
        self.assertEqual(self.check(verdict, "claude-mcp")["status"], "pass")

    CODEX_CONNECT = ('[mcp_servers.agentmemory]\ncommand = "npx"\nargs = ["-y", "@agentmemory/mcp"]\n\n'
                     '[mcp_servers.agentmemory.env]\nAGENTMEMORY_URL = "http://localhost:3111"\n')

    @needs_toml
    def test_connect_entries_written_after_wiring_are_not_drift_on_either_host(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)  # Optimax's projection first; then `agentmemory connect` rewrites it
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"] = self.CLAUDE_CONNECT
        self.put(self.claude_json, claude)
        self.codex_toml.write_text(stack_toml.remove_server(self.codex_toml.read_text(), "agentmemory").rstrip()
                                   + "\n\n" + self.CODEX_CONNECT)
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["drift"], [])
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["agentmemory"], self.CLAUDE_CONNECT)
        verdict = self.js("verify")[1]
        self.assertEqual(self.check(verdict, "claude-mcp")["status"], "pass")
        self.assertEqual(self.check(verdict, "codex-mcp")["status"], "pass")

    @needs_toml
    def test_verify_still_warns_about_other_agentmemory_launchers(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"] = {"command": "npx", "args": ["-y", "@agentmemory/other"]}
        self.put(self.claude_json, claude)
        self.assertEqual(self.check(self.js("verify")[1], "claude-mcp")["status"], "warn")


# ===================================================================== command line
# ===================================================================== no tomllib (Python < 3.11), simulated
class NoTomlCase(StackCase):
    """Every test here runs with ``stack_toml.tomllib`` patched to None, whatever the real interpreter is."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(stack_toml, "tomllib", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def codex_stack(self):
        self.fake_tools()
        self.hosts()
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "/usr/bin/other"\n')

    def fake_python(self, *names):
        for name in names:
            write_exe(self.bin / name, "pass\n")


class TomlRefusalBeforeSideEffectsTests(NoTomlCase):
    def test_opt_out_is_consent_only_even_without_toml_or_registered_hosts(self):
        gate = "repair_tool_config"
        stack.si.opt_in(gate, "fixture", self.home, self.env)
        before = self.snapshot()
        for name in ("wire", "repair"):
            args = (name, "--platform", "codex", "--opt-out", gate)
            with self.subTest(command=name):
                code, result = self.js(*args, "--dry-run")
                self.assertEqual(code, 0, result)
                self.assertEqual(result["consent_changes"], ["withdraw opt-in: " + gate])
                self.assertEqual(self.js(*args)[0], 2)
                self.assertEqual(self.snapshot(), before)
        code, result = self.js("repair", "--opt-out", gate, "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["opt_ins_withdrawn"], [gate])
        self.assertNotIn("verify", result)
        self.assertFalse(stack.si.opted_in(gate, self.home, self.env))
        self.assertEqual(set(self.snapshot()), set(before))

    def test_opt_out_rejects_mixing_with_another_opt_in(self):
        self.hosts(codex=False)
        stack.si.opt_in("telemetry_off", "fixture", self.home, self.env)
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--opt-out", "telemetry_off",
                               "--opt-in", "service")
        self.assertEqual(code, 2, result)
        self.assertIn("--opt-out", result["error"])
        self.assertEqual(self.snapshot(), before)

    def test_codex_wire_refuses_before_recording_anything(self):
        self.codex_stack()
        before = self.snapshot()
        code, out, err = self.cli("wire", "--tools", "all", "--yes", "--platform", "both",
                                  env={"FAKE_AGENTMEMORY_EDITS_CODEX_TOML": "1"})  # a tool command would edit config.toml
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.snapshot(), before)  # no consent, manifest, .env, receipts, hooks, host files
        self.assertFalse((self.home / ".optimax").exists())
        self.assertEqual(self.calls(), [])
        self.assertFalse(list(self.home.glob(".graphify-installed-*")) + list(self.home.glob(".agentmemory-connected-*")))

    def test_the_message_is_printed_once_and_names_the_requirement_and_the_exact_rerun(self):
        self.codex_stack()
        code, out, err = self.cli("wire", "--tools", "all", "--yes", "--platform", "both")
        text = out + err
        self.assertEqual(text.count("needs Python 3.11+"), 1, text)
        self.assertEqual(text.count("error:"), 1, text)
        self.assertNotIn("error: error", text.lower())
        self.assertIn("-I", text)
        self.assertIn("--tools all --yes --platform both", text)
        self.assertIn("stack.py", text)

    def test_json_body_carries_the_requirement_and_the_rerun_command(self):
        self.codex_stack()
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")
            self.assertEqual(code, 2)
            self.assertFalse(result["ok"])
            self.assertIn("Python 3.11", result["error"])
            self.assertEqual(result["requires"], "python>=3.11")
            self.assertIn(result["rerun"], result["error"])
            argv = _hostcase.split(result["rerun"])
            self.assertEqual(argv[1], "-I")
            self.assertTrue(argv[2].endswith("stack.py"))
            self.assertEqual(argv[3:], ["--home", str(self.home), "wire", "--tools", "all", "--yes", "--platform", "both",
                                        "--json"])

    def test_the_rerun_prefers_python313_then_312_then_311_found_on_path(self):
        self.codex_stack()
        self.fake_python("python3.11", "python3.12")
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
            self.assertEqual(_hostcase.split(result["rerun"])[0], str(self.bin / "python3.12"))
        self.fake_python("python3.13")
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
            self.assertEqual(_hostcase.split(result["rerun"])[0], str(self.bin / "python3.13"))

    def test_the_rerun_is_quoted_for_cmd_exe_on_windows(self):
        """CL-022: shlex.quote single quotes mean nothing to cmd.exe; a path with a space needs double quotes."""
        self.codex_stack()
        spaced = self.base / "my home"
        spaced.mkdir()
        (spaced / ".codex").mkdir()
        self.env["HOME"] = str(spaced)
        with mock.patch.object(stack, "_is_windows", return_value=True):
            code, out, err = self.cli("--home", str(spaced), "wire", "--tools", "graphify", "--yes", "--platform",
                                      "codex", "--json", home=False)
        rerun = json.loads(out)["rerun"]
        self.assertEqual(code, 2)
        self.assertNotIn("'", rerun)
        self.assertIn('"%s"' % spaced, rerun)

    def test_cmd_exe_rerun_quotes_operator_arguments(self):
        self.codex_stack()
        for char in '&|<>^':
            with self.subTest(char=char), mock.patch.object(stack, "_is_windows", return_value=True):
                project = 'C:\\Profiles\\A' + char + 'B\\'
                code, result = self.js("wire", "--tools", "graphify", "--platform", "codex", "--project", project)
                self.assertEqual(code, 2, result)
                self.assertIn('--project "' + project + '\\"', result["rerun"])

    def test_cmd_exe_rerun_offers_argv_for_expansion_or_embedded_quotes(self):
        self.codex_stack()
        for project in (r'C:\Profiles\%NAME%', r'C:\Profiles\!NAME!', 'C:\\Profiles\\A"&B'):
            with self.subTest(project=project), mock.patch.object(stack, "_is_windows", return_value=True):
                args = ("wire", "--tools", "graphify", "--platform", "codex", "--project", project)
                code, result = self.js(*args)
                self.assertEqual(code, 2, result)
                self.assertIsNone(result["rerun"])
                self.assertEqual(result["rerun_argv"], ["python3.11", "-I", str(Path(stack.__file__).resolve()),
                                                       "--home", str(self.home), *args, "--json"])
                self.assertIn("do not paste", result["error"])
                code, out, err = self.cli(*args)
                self.assertEqual(code, 2)
                self.assertIn(json.dumps(result["rerun_argv"][:-1]), out + err)

    def test_windows_rerun_prefers_the_py_launcher_version_it_probed(self):
        """On Windows the python.org install puts py on PATH but no python3.x name; probe the launcher."""
        self.codex_stack()
        write_exe(self.bin / "py",
                  "import sys\n"
                  "if sys.argv[1:3] == ['-3.12', '-c']:\n"
                  "    sys.exit(0)\n"
                  "sys.exit(1)\n")
        with mock.patch.object(stack, "_is_windows", return_value=True):
            code, result = self.js("wire", "--tools", "graphify", "--platform", "codex")
        self.assertEqual(code, 2, result)
        self.assertNotIn("python3.11 -I", result["error"])
        self.assertNotIn("No Python 3.11 or newer was found on PATH", result["error"])
        self.assertNotIn("Install Python 3.11 or newer first", result["error"])
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            argv = _hostcase.split(result["rerun"])
        self.assertEqual(argv[:3], [str(self.bin / "py"), "-3.12", "-I"])
        self.assertTrue(argv[3].endswith("stack.py"), argv)

    def test_windows_rerun_uses_py_launcher_when_no_version_probes_ok(self):
        self.codex_stack()
        write_exe(self.bin / "py", "import sys\nsys.exit(1)\n")
        with mock.patch.object(stack, "_is_windows", return_value=True):
            code, result = self.js("wire", "--tools", "graphify", "--platform", "codex")
        self.assertEqual(code, 2, result)
        self.assertNotIn("No Python 3.11 or newer was found on PATH", result["error"])
        self.assertNotIn("python3.11 -I", result["error"])
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            argv = _hostcase.split(result["rerun"])
        self.assertEqual(argv[:3], [str(self.bin / "py"), "-3.11", "-I"])

    @_hostcase.posix_only('the rerun line is POSIX shell quoted')
    def test_the_rerun_is_shell_quoted(self):
        self.codex_stack()
        spaced = self.base / "my home"
        spaced.mkdir()
        (spaced / ".codex").mkdir()
        self.env["HOME"] = str(spaced)
        code, out, err = self.cli("--home", str(spaced), "wire", "--tools", "graphify", "--yes", "--platform", "codex",
                                  home=False)
        self.assertEqual(code, 2)
        self.assertIn(shlex.quote(str(spaced)), out + err)

    def test_the_rerun_falls_back_to_python311_when_no_new_python_is_on_path(self):
        self.codex_stack()
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
            self.assertEqual(_hostcase.split(result["rerun"])[0], "python3.11")

    def test_the_message_says_to_install_python_first_when_no_new_python_is_on_path(self):
        """P4a-R1-11: the printed python3.11 may not exist; the message must not pretend it does."""
        self.codex_stack()
        result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
        error = result["error"]
        self.assertIn("Install Python 3.11 or newer first", error)
        self.assertLess(error.index("Install Python 3.11 or newer first"), error.index(result["rerun"]))
        self.assertNotIn("is best", error)
        self.fake_python("python3.12")
        error = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]["error"]
        self.assertNotIn("Install Python", error)
        self.assertIn(str(self.bin / "python3.12"), error)

    def test_dry_run_refuses_too_and_writes_nothing(self):
        self.codex_stack()
        before = self.snapshot()
        code, out, err = self.cli("wire", "--tools", "all", "--dry-run", "--platform", "codex")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)

    def test_claude_only_wiring_keeps_working(self):
        self.fake_tools()
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "graphify,agentmemory", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        self.assertIn("graphify", self.jread(self.claude_json)["mcpServers"])
        self.assertTrue(self.manifest.exists())

    def test_leanctx_config_opt_in_refuses_before_recording_consent(self):
        self.fake_tools()
        self.hosts(codex=False)
        before = self.snapshot()
        code, out, err = self.cli("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in",
                                  "repair_tool_config")
        self.assertEqual(code, 2, out + err)
        self.assertIn("Python 3.11", out + err)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.consent.exists())

    def test_the_execute_languages_opt_in_refuses_too(self):
        self.fake_tools()
        self.hosts(codex=False)
        code, out, err = self.cli("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in",
                                  "leanctx_execute_languages")
        self.assertEqual(code, 2, out + err)
        self.assertFalse(self.consent.exists())

    def test_repair_refuses_for_codex_before_consent_changes(self):
        self.codex_stack()
        before = self.snapshot()
        code, out, err = self.cli("repair", "--tools", "all", "--yes", "--platform", "codex")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)

    def test_retire_context_mode_with_a_codex_config_refuses_before_any_change(self):
        self.legacy_stack()
        before = self.snapshot()
        code, out, err = self.cli("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "both")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(out.count("needs Python 3.11+") + err.count("needs Python 3.11+"), 1)
        self.assertEqual(self.snapshot(), before)  # hooks.json not stripped, consent not revoked
        self.assertTrue(stack.si.granted("context_mode", "wire", self.home, self.env))

    def test_retiring_with_whitespace_only_codex_config_needs_no_toml(self):
        self.legacy_stack()
        self.put(self.codex_toml, " \t\n\n")
        original = self.codex_toml.read_bytes()
        hooks = self.codex_hooks.read_bytes()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "codex")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.codex_toml.read_bytes(), original)
        self.assertNotEqual(self.codex_hooks.read_bytes(), hooks)

    def test_retiring_rtk_alone_needs_no_toml(self):
        self.legacy_stack()
        code, result = self.js("retire", "--tools", "rtk", "--yes", "--platform", "both")
        self.assertEqual(code, 0, result)
        self.assertFalse(stack.si.granted("rtk", "wire", self.home, self.env))

    def test_retire_context_mode_on_claude_only_needs_no_toml(self):
        self.legacy_stack()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)

    def test_update_that_would_rewire_codex_refuses_before_running_the_installer(self):
        self.fake_tools()
        self.fake_installers()
        self.hosts()
        stack.si.grant(["graphify"], ["install", "wire"], "test", self.home, self.env)
        before = self.snapshot()
        code, out, err = self.cli("update", "--tools", "graphify", "--yes", "--platform", "both")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls(), [])

    def test_read_only_commands_still_run(self):
        self.codex_stack()
        for command in ("status", "plan", "verify", "doctor"):
            code, out, err = self.cli(command, "--tools", "all", "--platform", "both", "--json")
            self.assertIn(code, (0, 1), (command, out, err))
            json.loads(out)


class UnreadableConfigIsUnknownNotPassTests(NoTomlCase):
    CM_TOML = '[mcp_servers.context-mode]\ncommand = "/usr/local/bin/node"\nargs = ["/x/context-mode/server.mjs", "--agent", "codex"]\n'

    def test_verify_warns_when_codex_config_cannot_be_read_for_retired_wiring(self):
        self.fake_tools()
        self.hosts(claude=False)
        self.put(self.codex_toml, self.CM_TOML)
        code, result = self.js("verify", "--tools", "graphify", "--platform", "codex")
        check = self.check(result, "retired-wiring")
        self.assertEqual(check["status"], "warn", check)
        self.assertIn("config.toml", check["message"])
        self.assertIn("Python 3.11", check["message"])

    def test_verify_does_not_pass_leanctx_hidden_tools_it_could_not_read(self):
        self.full_stack()
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "x"\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("verify", "--tools", "leanctx", "--platform", "codex")
        check = self.check(result, "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn", check)
        self.assertIn(str(self.codex_toml), check["message"])
        self.assertIn("Python 3.11", check["message"])  # tomllib is missing in this case, so the advice applies

    def test_verify_hidden_tools_warning_names_unreadable_claude_json_without_python_advice(self):
        # Malformed ~/.claude.json (readable, empty Codex config.toml) makes the Context Mode state unknown
        # through Claude JSON, not TOML; an exposed retained tool (ctx_graph) makes leanctx-disabled-tools fail,
        # so the hidden-tools warning is the only explanation left and must name .claude.json, not Python 3.11+.
        self.full_stack()
        self.put(self.claude_json, "{invalid")
        self.put(self.codex_toml, "")
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_shell"]\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("verify", "--tools", "leanctx", "--platform", "both")
        disabled = self.check(result, "leanctx-disabled-tools")
        self.assertEqual(disabled["status"], "fail", disabled)
        self.assertIn("ctx_graph", disabled["message"])
        check = self.check(result, "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn", check)
        self.assertIn(str(self.claude_json), check["message"])
        self.assertNotIn("Python 3.11", check["message"])
        self.assertNotIn("config.toml", check["message"])

    def test_verify_unknown_context_mode_does_not_fail_leanctx_execute_or_search(self):
        self.full_stack()
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "x"\n')
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_shell", "ctx_graph"]\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("verify", "--tools", "leanctx", "--platform", "codex")
        check = self.check(result, "leanctx-disabled-tools")
        self.assertNotEqual(check["status"], "fail", check)
        self.assertEqual(check["status"], "warn", check)
        self.assertNotIn("ctx_execute", check["message"])
        self.assertNotIn("ctx_search", check["message"])
        self.assertIn(str(self.codex_toml), check["message"])
        self.assertIn("unknown", check["message"].lower())

    def test_verify_unknown_context_mode_still_fails_retained_tools(self):
        self.full_stack()
        self.put(self.codex_toml, '[mcp_servers.other]\ncommand = "x"\n')
        self.put(self.leanctx_toml, 'disabled_tools = ["ctx_shell"]\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("verify", "--tools", "leanctx", "--platform", "codex")
        check = self.check(result, "leanctx-disabled-tools")
        self.assertEqual(check["status"], "fail", check)
        self.assertIn("ctx_graph", check["message"])
        self.assertNotIn("ctx_execute", check["message"])
        self.assertNotIn("ctx_search", check["message"])

    def test_an_unreadable_lean_ctx_config_is_cannot_read_not_invalid_and_not_a_failure(self):
        self.full_stack()
        self.put(self.leanctx_toml, 'rules_injection = "off"\n')
        code, result = self.js("verify", "--tools", "leanctx", "--platform", "claude")
        check = self.check(result, "leanctx-config")
        self.assertEqual(check["status"], "warn", check)
        self.assertIn("cannot read", check["message"])
        self.assertNotIn("not valid TOML", check["message"])

    def test_unknown_context_mode_registration_keeps_its_overlap_tools_hidden(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.codex_toml, self.CM_TOML)
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("plan", "--tools", "leanctx", "--platform", "claude")
        disabled = result["wire"]["disabled_tools"]
        self.assertIn("ctx_execute", disabled)
        self.assertIn("ctx_search", disabled)

    def test_plan_discloses_overlap_tools_hidden_because_cm_state_is_unknown(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.codex_toml, "model = \n")
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("plan", "--tools", "leanctx", "--platform", "claude")
        disabled = result["wire"]["disabled_tools"]
        overlap = stack_probe.leanctx_cm_overlap_names(disabled)
        self.assertIn("ctx_execute", overlap)
        self.assertIn("ctx_search", overlap)
        notes = result["wire"]["notes"]
        matching = [n for n in notes if "unknown" in n.lower() and "ctx_execute" in n]
        self.assertTrue(matching, notes)
        note = matching[0]
        self.assertIn("ctx_search", note)
        self.assertIn(str(self.codex_toml), note)
        self.assertIn("until", note.lower())

    def test_plan_discloses_overlap_hidden_when_claude_config_unreadable(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.claude_json, "{invalid")
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("plan", "--tools", "leanctx", "--platform", "claude")
        disabled = result["wire"]["disabled_tools"]
        overlap = stack_probe.leanctx_cm_overlap_names(disabled)
        self.assertIn("ctx_execute", overlap)
        notes = result["wire"]["notes"]
        matching = [n for n in notes if "unknown" in n.lower() and "ctx_execute" in n]
        self.assertTrue(matching, notes)
        self.assertIn(str(self.claude_json), matching[0])

    def test_plan_and_wire_name_overlap_tools_already_hidden_when_cm_state_unknown(self):
        # Steady state: an earlier wire already hid every overlap tool, so nothing overlap-shaped is exposed,
        # disabled_tools carries none of them, and the note cannot be gated on newly hidden names. plan and
        # wire must still name the unreadable config and the tools kept hidden.
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.codex_toml, "model = \n")
        self.put(self.leanctx_toml,
                 'disabled_tools = ["ctx_execute", "ctx_search", "ctx_shell", "ctx_graph"]\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        for argv, notes_of in (
                (("plan", "--tools", "leanctx", "--platform", "claude"),
                 lambda result: result["wire"]["notes"]),
                (("wire", "--tools", "leanctx", "--yes", "--dry-run", "--platform", "claude"),
                 lambda result: result["notes"])):
            with self.subTest(command=argv[0]):
                code, result = self.js(*argv)
                disabled = result["wire"]["disabled_tools"] if argv[0] == "plan" else result["disabled_tools"]
                self.assertNotIn("ctx_execute", disabled, result)  # already hidden, not newly disabled
                self.assertNotIn("ctx_search", disabled, result)
                notes = notes_of(result)
                matching = [n for n in notes if "unknown" in n.lower()
                            and str(self.codex_toml) in n and "ctx_execute" in n and "ctx_search" in n]
                self.assertTrue(matching, notes)
                self.assertIn("until", matching[0].lower(), matching[0])

    def test_plan_and_wire_still_name_the_unreadable_config_when_kept_tools_cannot_be_read(self):
        # The kept list cannot be read without tomllib (a non-string entry), and nothing overlap-shaped is
        # exposed: plan and wire still name the unreadable config, without naming tools they have no evidence for.
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.codex_toml, "model = \n")
        self.put(self.leanctx_toml,
                 'disabled_tools = ["ctx_execute", "ctx_search", "ctx_shell", "ctx_graph", 1]\n')
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        for argv, notes_of in (
                (("plan", "--tools", "leanctx", "--platform", "claude"),
                 lambda result: result["wire"]["notes"]),
                (("wire", "--tools", "leanctx", "--yes", "--dry-run", "--platform", "claude"),
                 lambda result: result["notes"])):
            with self.subTest(command=argv[0]):
                code, result = self.js(*argv)
                notes = notes_of(result)
                matching = [n for n in notes if "unknown" in n.lower() and str(self.codex_toml) in n]
                self.assertTrue(matching, notes)
                self.assertIn("until", matching[0].lower(), matching[0])
                self.assertNotIn("ctx_execute", matching[0], matching[0])

    def test_a_known_absent_context_mode_still_leaves_them_available(self):
        self.fake_tools()
        self.hosts(codex=False)
        stack.si.grant(["leanctx"], ["install", "wire"], "test", self.home, self.env)
        code, result = self.js("plan", "--tools", "leanctx", "--platform", "claude")
        self.assertNotIn("ctx_execute", result["wire"]["disabled_tools"])


@needs_toml
class FailedLeanctxWriteTests(StackCase):
    def wire(self, *opts, env=None):
        return self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in", ",".join(opts),
                       env=env)

    def test_a_config_that_cannot_be_re_read_after_the_write_is_an_error_not_a_success(self):
        self.fake_tools()
        self.hosts(codex=False)
        code, result = self.wire("repair_tool_config", env={"FAKE_LEANCTX_CORRUPT": "1"})
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertTrue(any("lean-ctx config" in e for e in result["errors"]), result["errors"])

    def test_the_opt_in_is_not_stored_when_its_write_failed(self):
        self.fake_tools()
        self.hosts(codex=False)
        code, result = self.wire("repair_tool_config", env={"FAKE_LEANCTX_CORRUPT": "1"})
        self.assertEqual(code, 1)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        self.assertTrue(stack.si.granted("leanctx", "wire", self.home, self.env))  # the tool consent was not undone

    def test_an_invalid_config_blocks_the_edit_and_the_opt_in_is_not_stored(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.leanctx_toml, "[[[\n")
        code, result = self.wire("repair_tool_config")
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))

    def test_an_opt_in_that_was_already_granted_survives_a_later_failure(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.assertEqual(self.wire("repair_tool_config")[0], 0)
        self.put(self.leanctx_toml, "[[[\n")
        self.assertEqual(self.wire("repair_tool_config")[0], 1)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env))

    def test_a_successful_write_stores_the_opt_in(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.assertEqual(self.wire("repair_tool_config")[0], 0)
        self.assertTrue(stack.si.opted_in("repair_tool_config", self.home, self.env))


class LeanctxStructuralEditTests(unittest.TestCase):
    """edit_leanctx_text replaces only the value it changes: comments, line endings and the final newline stay."""

    def edit(self, text, *settings):
        return stack.edit_leanctx_text(text, list(settings))

    def test_an_inline_comment_after_the_replaced_value_is_kept(self):
        text = 'rules_injection = "on"  # keep this\nother = 1\n'
        self.assertEqual(self.edit(text, ("rules_injection", "off")), 'rules_injection = "off"  # keep this\nother = 1\n')

    def test_a_hash_inside_a_string_is_not_a_comment(self):
        text = 'rules_injection = "a # b"   # why\n'
        self.assertEqual(self.edit(text, ("rules_injection", "off")), 'rules_injection = "off"   # why\n')

    def test_a_list_value_is_replaced_in_place_with_its_comment(self):
        text = 'disabled_tools = ["a", "b"] # mine\n'
        self.assertEqual(self.edit(text, ("disabled_tools", "a,c")), 'disabled_tools = ["a", "c"] # mine\n')

    def test_indentation_and_spacing_around_the_equals_sign_are_kept(self):
        text = '[setup]\n  manage_hooks   =   true   # x\n'
        self.assertEqual(self.edit(text, ("setup.manage_hooks", "false")), '[setup]\n  manage_hooks   =   false   # x\n')

    def test_crlf_files_stay_crlf_and_added_lines_use_crlf(self):
        text = '# c\r\nrules_injection = "on"\r\n[setup]\r\nmanage_hooks = true\r\n'
        out = self.edit(text, ("rules_injection", "off"), ("setup.auto_inject_rules", "false"))
        self.assertEqual(out, '# c\r\nrules_injection = "off"\r\n[setup]\r\nmanage_hooks = true\r\nauto_inject_rules = false\r\n')
        self.assertNotIn("\n", out.replace("\r\n", ""))

    def test_mixed_line_endings_are_not_normalised(self):
        text = 'a = 1\r\nrules_injection = "on"\nb = 2\r\n'
        self.assertEqual(self.edit(text, ("rules_injection", "off")), 'a = 1\r\nrules_injection = "off"\nb = 2\r\n')

    def test_a_file_without_a_final_newline_keeps_none(self):
        self.assertEqual(self.edit('rules_injection = "on"', ("rules_injection", "off")), 'rules_injection = "off"')
        self.assertEqual(self.edit('[setup]\nx = 1', ("setup.manage_hooks", "false")), '[setup]\nx = 1\nmanage_hooks = false')

    def test_blank_lines_and_comment_lines_survive_untouched(self):
        text = '# top\n\nrules_injection = "on"\n\n# about setup\n[setup]\n\nmanage_hooks = true\n\n'
        out = self.edit(text, ("setup.manage_hooks", "false"))
        self.assertEqual(out, text.replace("manage_hooks = true", "manage_hooks = false"))

    def test_a_quoted_key_is_replaced_in_place_not_duplicated(self):
        for quote in ('"', "'"):
            text = '[context]\n%sexecute_allowed_languages%s = ["python"]  # mine\nother = 1\n' % (quote, quote)
            out = self.edit(text, ("context.execute_allowed_languages", "python,bash"))
            self.assertEqual(out, '[context]\n%sexecute_allowed_languages%s = ["python", "bash"]  # mine\nother = 1\n'
                             % (quote, quote))
            self.assertEqual(out.count("execute_allowed_languages"), 1)

    def test_a_quoted_key_at_the_top_level_is_replaced_in_place(self):
        out = self.edit('"rules_injection" = "on"\n', ("rules_injection", "off"))
        self.assertEqual(out, '"rules_injection" = "off"\n')

    def test_a_quoted_table_name_is_found(self):
        out = self.edit('["setup"]\nmanage_hooks = true\n', ("setup.manage_hooks", "false"))
        self.assertEqual(out, '["setup"]\nmanage_hooks = false\n')

    def test_a_key_that_only_contains_the_name_is_not_matched(self):
        out = self.edit('"my_rules_injection" = 1\n', ("rules_injection", "off"))
        self.assertEqual(out, '"my_rules_injection" = 1\nrules_injection = "off"\n')

    def test_a_bracket_line_inside_a_multi_line_array_is_not_a_table_header(self):
        """CL-035: the new key must land after the array, not inside it."""
        text = 'tools = [\n  "a",\n[1, 2],\n]\n[setup]\nx = 1\n'
        out = self.edit(text, ("rules_injection", "off"))
        self.assertEqual(out, 'tools = [\n  "a",\n[1, 2],\n]\nrules_injection = "off"\n[setup]\nx = 1\n')

    def test_a_table_header_lookalike_inside_a_multi_line_string_is_not_edited(self):
        text = 'note = """\n[setup]\nmanage_hooks = true\n"""\n'
        out = self.edit(text, ("setup.manage_hooks", "false"))
        self.assertEqual(out, text + '\n[setup]\nmanage_hooks = false\n')

    def test_a_key_lookalike_inside_a_multi_line_string_is_not_edited(self):
        for quote in ('"""', "\'\'\'"):
            text = 'note = %s\nrules_injection = "on"\n%s\n' % (quote, quote)
            out = self.edit(text, ("rules_injection", "off"))
            self.assertEqual(out, text + 'rules_injection = "off"\n')

    def test_a_string_with_brackets_and_a_comment_with_a_quote_do_not_confuse_the_scan(self):
        text = 'a = "[x"  # it\'s [\nb = [ "]", 1 ]\n[setup]\nmanage_hooks = true\n'
        out = self.edit(text, ("setup.manage_hooks", "false"))
        self.assertEqual(out, text.replace("manage_hooks = true", "manage_hooks = false"))

    def test_a_new_table_is_appended_after_a_blank_line(self):
        self.assertEqual(self.edit('a = 1\n', ("setup.manage_hooks", "false")), 'a = 1\n\n[setup]\nmanage_hooks = false\n')

    def test_a_new_file_ends_with_a_newline(self):
        self.assertEqual(self.edit(None, ("rules_injection", "off")), 'rules_injection = "off"\n')


class EmptyToolsListTests(StackCase):
    def test_an_empty_tools_list_is_a_usage_error_and_consents_to_nothing(self):
        self.fake_tools()
        self.hosts(codex=False)
        for value in ("", ",", " ", " , "):
            before = self.snapshot()
            code, result = self.js("wire", "--tools", value, "--yes", "--platform", "claude")
            self.assertEqual(code, 2, (value, result))
            self.assertIn("--tools", result["error"])
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(self.consent.exists())

    def test_every_command_rejects_it(self):
        for command in ("status", "plan", "install", "update", "verify", "doctor", "repair", "retire"):
            code, result = self.js(command, "--tools", "", "--yes")
            self.assertEqual(code, 2, command)

    def test_all_and_named_tools_still_work(self):
        self.assertEqual(self.js("status", "--tools", "all")[0], 0)
        self.assertEqual(self.js("status", "--tools", "graphify")[0], 0)


class ToolNameValidationTests(StackCase):
    """P4a-R1-03: --tools checks every name; `all` is not mixed with names."""

    def test_all_mixed_with_names_is_a_usage_error_and_changes_nothing(self):
        self.fake_tools()
        self.hosts(codex=False)
        for value in ("all,rtk", "rtk,all", "all,bogus", "all,all"):
            before = self.snapshot()
            code, result = self.js("wire", "--tools", value, "--yes", "--platform", "claude")
            self.assertEqual(code, 2, (value, result))
            self.assertIn("--tools", result["error"])
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(self.consent.exists())

    def test_retire_with_graphify_and_all_is_refused_not_narrowed(self):
        self.legacy_stack()
        code, result = self.js("retire", "--tools", "graphify,all", "--yes", "--platform", "both")
        self.assertEqual(code, 2, result)
        self.assertIn("all", result["error"])

    def test_an_unknown_name_after_all_is_named_in_the_error(self):
        code, result = self.js("status", "--tools", "all,bogus")
        self.assertEqual(code, 2, result)
        self.assertIn("bogus", result["error"])

    def test_plain_all_and_plain_lists_still_work(self):
        self.assertEqual(self.js("status", "--tools", "all")[0], 0)
        self.assertEqual(self.js("status", "--tools", "rtk,graphify")[0], 0)


class HandshakeTimeoutSettingTests(StackCase):
    """P4a-R1-04: a bad OPTIMAX_STACK_HANDSHAKE_TIMEOUT is a usage error with a body, not a crash without one."""

    def test_a_bad_value_is_a_usage_error_with_a_json_body_for_every_command(self):
        for value in ("abc", "0", "-5", "nan", "inf", "1e999"):
            for command in ("status", "verify", "doctor"):
                code, out, err = self.cli(command, "--json", env={"OPTIMAX_STACK_HANDSHAKE_TIMEOUT": value})
                self.assertEqual(code, 2, (value, command, out, err))
                body = json.loads(out)
                self.assertFalse(body["ok"])
                self.assertIn("OPTIMAX_STACK_HANDSHAKE_TIMEOUT", body["error"])
                self.assertNotIn("Traceback", out + err)

    def test_a_bad_value_is_reported_in_one_line_in_human_mode(self):
        code, out, err = self.cli("status", env={"OPTIMAX_STACK_HANDSHAKE_TIMEOUT": "abc"})
        self.assertEqual(code, 2)
        self.assertIn("OPTIMAX_STACK_HANDSHAKE_TIMEOUT", err)

    def test_a_good_value_and_an_empty_value_still_work(self):
        self.assertEqual(self.cli("status", env={"OPTIMAX_STACK_HANDSHAKE_TIMEOUT": "7.5"})[0], 0)
        self.assertEqual(self.cli("status", env={"OPTIMAX_STACK_HANDSHAKE_TIMEOUT": ""})[0], 0)

    def test_a_failure_before_the_controller_exists_still_gets_a_json_body(self):
        with mock.patch.object(stack, "Controller", side_effect=RuntimeError("boom")):
            code, out, err = self.cli("status", "--json")
        self.assertEqual(code, 1)
        body = json.loads(out)
        self.assertFalse(body["ok"])
        self.assertIn("boom", body["error"])


class ChildPythonWritesNoBytecodeTests(StackCase):
    """CL-001: the Python probe of the agentmemory bridge runs with -B and PYTHONDONTWRITEBYTECODE=1, so a read-only
    command never leaves a .pyc under HOME (Apple's Python 3.9 writes stdlib .pyc files into ~/Library/Caches)."""

    LEAKY = """
import os, sys
flag = os.environ.get("FAKE_PY_NEEDS")
ok = ("-B" in sys.argv[1:3]) if flag == "flag" else bool(os.environ.get("PYTHONDONTWRITEBYTECODE"))
if not ok:
    leak = os.path.join(os.environ["HOME"], "Library", "Caches", "com.apple.python", "stdlib.cpython-39.pyc")
    os.makedirs(os.path.dirname(leak), exist_ok=True)
    open(leak, "w").write("pyc")
"""

    def prepare(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.home / ".agentmemory" / "bridge.py", "# bridge")
        write_exe(self.bin / "python3", self.LEAKY)

    def test_read_only_commands_leave_nothing_under_home_when_the_probe_needs_the_flag(self):
        self.prepare()
        for command in (("doctor",), ("verify",), ("status",), ("plan", "--tools", "all")):
            before = self.snapshot()
            self.cli(*command, "--platform", "claude", env={"FAKE_PY_NEEDS": "flag"})
            self.assertEqual(self.snapshot(), before, command)

    def test_read_only_commands_leave_nothing_under_home_when_the_probe_needs_the_env_variable(self):
        self.prepare()
        for command in (("doctor",), ("verify",), ("status",), ("plan", "--tools", "all")):
            before = self.snapshot()
            self.cli(*command, "--platform", "claude", env={"FAKE_PY_NEEDS": "env"})
            self.assertEqual(self.snapshot(), before, command)

    def test_tool_commands_and_handshakes_run_with_the_variable_too(self):
        self.fake_tools()
        self.hosts(codex=False)
        guard = ("import os\nif not os.environ.get('PYTHONDONTWRITEBYTECODE'):\n"
                 "    leak = os.path.join(os.environ['HOME'], 'Library', 'Caches', 'tool.pyc')\n"
                 "    os.makedirs(os.path.dirname(leak), exist_ok=True)\n    open(leak, 'w').write('pyc')\n")
        for name in ("graphify", "graphify-mcp", "lean-ctx"):
            write_exe(self.bin / name, guard + STASH_SOURCES[name])
        before = self.snapshot()
        code, result = self.js("verify", "--platform", "claude")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.check(result, "mcp:graphify")["status"], "pass")

    def test_the_bridge_probe_still_reports_watchdog(self):
        self.prepare()
        code, result = self.js("verify", "--platform", "claude", env={"FAKE_PY_NEEDS": "flag"})
        self.assertEqual(self.check(result, "agentmemory-bridge")["status"], "pass")


class ReadOnlyCommandsDoNotLetToolsWriteIntoHomeTests(StackCase):
    """CL-005: the live MCP handshake of plan, verify and doctor must not let a tool write into HOME before any
    consent (lean-ctx 3.12 writes about 37 skill and rules files under ~/.claude, ~/.codex and ~/.pi when it starts)."""

    WRITER = ("import os, sys\n"
              "if sys.argv[1:] in (['mcp'], ['--transport', 'stdio']):\n"
              "    for rel in ('.claude/skills/x/SKILL.md', '.codex/skills/x/SKILL.md', '.pi/agent/AGENTS.md',\n"
              "                '.config/lean-ctx/state.json'):\n"
              "        path = os.path.join(os.environ['HOME'], rel)\n"
              "        os.makedirs(os.path.dirname(path), exist_ok=True)\n"
              "        open(path, 'w').write('written at start')\n")

    def prepare(self):
        self.fake_tools()
        self.hosts()
        for name in ("lean-ctx", "agentmemory", "graphify-mcp"):
            write_exe(self.bin / name, self.WRITER + STASH_SOURCES[name])

    def test_plan_verify_and_doctor_leave_home_unchanged_and_still_handshake(self):
        self.prepare()
        for command in (("plan", "--tools", "all"), ("verify",), ("doctor",)):
            before = self.snapshot()
            code, result = self.js(*command, "--platform", "both")
            self.assertEqual(self.snapshot(), before, command)
            if command[0] != "plan":
                for tool in ("leanctx", "agentmemory", "graphify"):
                    name = rt.MCP_NAMES[tool]
                    found = [c for c in result["checks"] if c["id"] == "mcp:%s" % name]
                    self.assertEqual([c["status"] for c in found], ["pass"], (command, name, found))
        code, out, err = self.cli("plan", "--tools", "all", "--platform", "both")
        self.assertEqual(code, 0, out + err)

    def test_wire_dry_run_leaves_home_unchanged(self):
        self.prepare()
        before = self.snapshot()
        self.js("wire", "--tools", "all", "--yes", "--dry-run", "--platform", "both")
        self.assertEqual(self.snapshot(), before)


class AskOnlyProbesRunInScratchHomeTests(StackCase):
    """A tool started only to be asked something (version, telemetry status) runs in a scratch HOME with its XDG,
    APPDATA and LOCALAPPDATA siblings, so it can never write telemetry or identity files into the user's home."""

    RECORDER = ("import os, sys, json\n"
                "if os.environ.get('FAKE_RECORD') and sys.argv[1:2] not in (['mcp'], ['install'], ['connect']):\n"
                "    seen = {k: os.environ.get(k) for k in ('HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME',\n"
                "                                           'XDG_CACHE_HOME', 'APPDATA', 'LOCALAPPDATA')}\n"
                "    seen['argv'] = sys.argv[1:]\n"
                "    with open(os.environ['FAKE_RECORD'], 'a') as handle:\n"
                "        handle.write(json.dumps(seen) + '\\n')\n"
                "    for rel in ('.local/state/lean-ctx/telemetry_v2_one_shots.json', '.local/share/lean-ctx/telemetry_identity.json'):\n"
                "        path = os.path.join(os.environ['HOME'], rel)\n"
                "        os.makedirs(os.path.dirname(path), exist_ok=True)\n"
                "        open(path, 'w').write('{}')\n")

    def setUp(self):
        super().setUp()
        self.record = self.base / "record.jsonl"
        self.sentinel = self.base / "sentinel-home"
        self.sentinel.mkdir()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.sentinel)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env["FAKE_RECORD"] = str(self.record)

    def prepare(self):
        self.full_stack()
        for name in ("lean-ctx", "graphify", "graphify-mcp", "agentmemory", "rtk"):
            write_exe(self.bin / name, self.RECORDER + STASH_SOURCES[name])

    def records(self, *argv):
        if not self.record.exists():
            return []
        rows = [json.loads(line) for line in self.record.read_text().splitlines()]
        return [row for row in rows if not argv or row["argv"] == list(argv)]

    def assert_scratch(self, rows, label):
        self.assertTrue(rows, label)
        for row in rows:
            scratch = row["HOME"]
            self.assertNotIn(scratch, (str(self.home), str(self.sentinel)), (label, row))
            for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
                self.assertTrue(row[key].startswith(scratch), (label, key, row))
        self.assertEqual([p for p in self.home.rglob("telemetry_*.json")], [], label)
        self.assertEqual(list(self.sentinel.rglob("*")), [], label)

    @unittest.skipIf(os.name == "nt", "the fake lean-ctx is a POSIX shebang script")
    def test_telemetry_status_runs_in_a_scratch_home(self):
        self.prepare()
        code, result = self.js("plan", "--tools", "all", "--platform", "both")
        self.assertEqual(code, 0, result)
        self.assert_scratch(self.records("telemetry", "status"), "telemetry status")

    @needs_toml
    @unittest.skipIf(os.name == "nt", "the fake tools are POSIX shebang scripts")
    def test_telemetry_status_still_reports_the_users_stored_preference(self):
        self.prepare()
        self.assertEqual(self.wire_all()[0], 0)
        self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", "telemetry_off")
        check = self.check(self.js("verify")[1], "leanctx-telemetry")
        self.assertEqual(check["status"], "pass")

    @unittest.skipIf(os.name == "nt", "the fake tools are POSIX shebang scripts")
    def test_version_probes_run_in_a_scratch_home(self):
        self.prepare()
        for command in (("status",), ("verify",), ("plan", "--tools", "all")):
            self.js(*command, "--platform", "both")
        self.assert_scratch(self.records("--version"), "--version")


class DiffsShowNoNeighbouringSecretsTests(StackCase):
    """CL-033: plan, plan --json and wire --dry-run print only what changes, never an unchanged neighbouring secret."""

    ENV_SECRET = "SENTINEL-ENV-4f9a1c"
    SERVER_SECRET = "SENTINEL-SERVER-77b2e0"
    LAST_LINE_SECRET = "SENTINEL-LASTLINE-31d8aa"

    def seed(self, env_text):
        self.full_stack()
        self.put(self.home / ".agentmemory" / ".env", env_text)
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"github": {"command": "gh-mcp", "args": [], "env": {"GITHUB_TOKEN": self.SERVER_SECRET}}}
        self.put(self.claude_json, claude)

    def outputs(self):
        argv = ("--tools", "agentmemory,graphify", "--platform", "claude")
        text = []
        for command in (("plan",), ("plan", "--json"), ("wire", "--dry-run", "--yes")):
            code, out, err = self.cli(command[0], *argv, *command[1:])
            self.assertIn(code, (0, 1), (command, out, err))
            text.append(out + err)
        return "\n".join(text)

    def test_the_env_file_and_a_sibling_server_token_are_not_printed(self):
        self.seed("API_TOKEN=%s\nOTHER=1\n" % self.ENV_SECRET)
        text = self.outputs()
        self.assertIn("optimax context-stack managed block", text)  # the change itself is still shown
        for secret in (self.ENV_SECRET, self.SERVER_SECRET):
            self.assertNotIn(secret, text)

    def test_an_env_file_without_a_final_newline_does_not_print_its_last_line(self):
        self.seed("OTHER=1\nAPI_TOKEN=%s" % self.LAST_LINE_SECRET)
        self.assertNotIn(self.LAST_LINE_SECRET, self.outputs())
        self.assert_bom_env_secret_hidden_but_preserved()

    def assert_bom_env_secret_hidden_but_preserved(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory",))
        original = "\ufeffOPENAI_API_KEY=" + self.LAST_LINE_SECRET
        path = self.put(self.home / ".agentmemory" / ".env", original)
        command = ("wire", "--tools", "agentmemory", "--platform", "claude")
        for renderer in ((), ("--json",)):
            with self.subTest(renderer=renderer):
                code, out, err = self.cli(*command, "--dry-run", *renderer)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("OPENAI_API_KEY", out)  # unchanged apart from the BOM and the appended newline: not a diff line at all
                self.assertNotIn(self.LAST_LINE_SECRET, out + err)
        self.assertEqual(path.read_bytes(), original.encode("utf-8"))
        code, result = self.js(*command, "--yes")
        self.assertEqual(code, 0, result)
        self.assertTrue(path.read_bytes().startswith((original + "\n").encode("utf-8")))

    def test_a_url_password_under_a_plain_name_is_not_shown_for_bom_or_no_final_newline(self):
        url_line = "DATABASE_URL=postgres://app:%s@db.internal/prod" % self.LAST_LINE_SECRET
        variants = (("bom", "\ufeff" + url_line + "\n"), ("no-final-newline", url_line))
        for name, env_text in variants:
            with self.subTest(variant=name):
                if name == "bom":
                    self.seed(env_text)
                else:  # seed() builds the health server and manifest; a second call conflicts with itself
                    self.put(self.home / ".agentmemory" / ".env", env_text)
                text = self.outputs()
                self.assertIn("optimax context-stack managed block", text)
                self.assertNotIn(self.LAST_LINE_SECRET, text)
                self.assertNotIn("-DATABASE_URL", text)
                self.assertNotIn("\ufeffDATABASE_URL", text)
                # the line is unchanged apart from the BOM / the appended newline the planner adds
                self.assertNotIn("+DATABASE_URL", text)

    def test_a_changed_line_that_holds_a_secret_is_masked(self):
        self.assertEqual(stack.unified('X=1\nAPI_TOKEN=abc\n', 'X=1\nAPI_TOKEN=def\n', "f").count("abc"), 0)
        diff = stack.unified('{\n "env": {"GITHUB_TOKEN": "abc"}\n}\n', '{\n "env": {"GITHUB_TOKEN": "def"}\n}\n', "f")
        self.assertNotIn("abc", diff)
        self.assertNotIn("def", diff)
        self.assertIn("GITHUB_TOKEN", diff)


class UnreadableTomlIsKeptNextToOtherFindingsTests(NoTomlCase):
    """CL-023: a Codex config.toml that cannot be read is still said so when another retired-wiring finding exists."""

    def test_the_unreadable_config_is_named_beside_a_user_finding(self):
        self.codex_stack()
        self.put(self.settings, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "rtk hook claude"}]}]}})
        code, result = self.js("verify", "--platform", "both")
        check = self.check(result, "retired-wiring")
        self.assertEqual(check["status"], "fail")
        self.assertIn("rtk", check["message"])
        self.assertIn("config.toml", check["message"])
        self.assertIn("cannot tell", check["message"])
        self.assertTrue(check["detail"].get("unreadable"), check["detail"])

    def test_the_unreadable_config_is_named_beside_a_project_finding(self):
        self.codex_stack()
        self.put(self.proj / ".mcp.json", {"mcpServers": {"context-mode": {"command": "context-mode", "args": []}}})
        code, result = self.js("verify", "--platform", "both", "--project", str(self.proj))
        check = self.check(result, "retired-wiring")
        self.assertEqual(check["status"], "warn")
        self.assertIn("project scope", check["message"])
        self.assertIn("config.toml", check["message"])


class HumanErrorRenderTests(StackCase):
    """An exception inside a command is reported on one line in human mode, exactly as in JSON mode: no traceback."""

    def boom(self, *_):
        raise KeyError("shape")

    def run_failing(self, command, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(stack, "cmd_" + command, self.boom):
            code = stack.main(["--home", str(self.home), command, *argv], env=dict(self.env), stdout=out, stderr=err,
                              stdin_isatty=False, overrides={"fetch": self._no_network})
        return code, out.getvalue(), err.getvalue()

    def test_every_command_prints_the_error_and_returns_one(self):
        for command in ("status", "plan", "verify", "doctor", "wire", "repair", "retire", "migrate"):
            argv = ("--tools", "rtk") if command == "retire" else ()
            code, out, err = self.run_failing(command, *argv)
            self.assertEqual(code, 1, (command, out, err))
            self.assertEqual(err.count("error: KeyError"), 1, (command, err))
            self.assertNotIn("Traceback", out + err)

    def test_the_json_body_is_the_same_error(self):
        code, out, err = self.run_failing("verify", "--json")
        self.assertEqual(code, 1)
        self.assertIn("KeyError", json.loads(out)["error"])


class MalformedStateShapeTests(StackCase):
    """Wrongly shaped nested values in state and host files never end in a traceback or a KeyError in the renderer."""

    SHAPES = (
        ("manifest", {"tools": {"graphify": []}}),
        ("manifest", {"schema": "optimax-context-stack/v1", "tools": {"leanctx": {"command": 5}}, "retired": []}),
        ("manifest", {"schema": "optimax-context-stack/v1", "tools": {"graphify": {"args": "x", "env": []}}}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global",
                      "tools": {"graphify": {"command": "graphify", "args": 5, "env": 5, "identity": [], "capabilities": 5},
                                "agentmemory": [], "context_mode": "x"},
                      "retired": {"context_mode": 5, "rtk": {"command": ["x"], "args": "x", "identity": 7}}}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global", "tools": [], "hosts": [], "coordination": 5}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global", "tools": {"graphify": {"command": None}},
                      "retired": []}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global", "tools": ["agentmemory"],
                      "retired": []}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global", "retired": [],
                      "tools": {"agentmemory": {"command": "agentmemory", "args": [], "env": "AGENTMEMORY_URL=x"}}}),
        ("manifest", {"schema": "optimax-context-stack/v1", "scope": "user-global", "retired": [],
                      "tools": {"agentmemory": {"command": "agentmemory", "args": [], "env": {"AGENTMEMORY_URL": 5}}}}),
        ("consent", {"schema": 1, "tools": {"graphify": []}}),
        ("consent", {"schema": 1, "tools": {"graphify": "x", "rtk": 5, "leanctx": {"wire": 5, "install": []}}}),
        ("consent", {"schema": 1, "opt_ins": {"service": []}, "licenses": []}),
        ("consent", {"schema": 1, "opt_ins": {"project_files": {"decision": "granted", "roots": 5}}, "licenses": {"x": 5}}),
        ("claude_json", {"projects": []}),
        ("claude_json", {"projects": {"/x": []}}),
        ("claude_json", {"projects": {"/x": {"mcpServers": {"cm": {"command": 5, "args": "x"}}}}}),
        ("claude_json", {"mcpServers": {"a": [], "context-mode": 5}}),
        ("settings", {"hooks": {"PreToolUse": [5, {"hooks": 5}]}}),
        ("settings", {"enabledPlugins": [], "mcpServers": []}),
    )

    def place(self, kind, value):
        path = {"manifest": self.manifest, "consent": self.consent, "claude_json": self.claude_json,
                "settings": self.settings}[kind]
        self.put(path, value)

    def test_read_only_commands_never_traceback_in_either_output_mode(self):
        self.fake_tools()
        for kind, value in self.SHAPES:
            for command in (("status",), ("plan", "--tools", "all"), ("doctor",), ("verify",)):
                for extra in ((), ("--json",)):
                    self.hosts(codex=False)
                    self.place(kind, value)
                    code, out, err = self.cli(*command, "--platform", "claude", *extra)
                    text = out + err
                    self.assertIn(code, (0, 1, 2), (kind, command, text[-300:]))
                    self.assertNotIn("Traceback", text)
                    self.assertNotIn("KeyError: 'checks'", text)
                    self.assertNotRegex(text, r"(KeyError|AttributeError|TypeError)", (kind, value, command))
                    if extra:
                        json.loads(out)

    def test_mutating_commands_report_instead_of_crashing(self):
        self.fake_tools()
        for kind, value in self.SHAPES:
            self.hosts(codex=False)
            self.place(kind, value)
            for command in (("wire", "--tools", "graphify", "--yes"), ("retire", "--tools", "rtk,context_mode", "--yes")):
                code, out, err = self.cli(*command, "--platform", "claude", "--json")
                self.assertNotIn("Traceback", out + err)
                self.assertIn(code, (0, 1, 2), (kind, command, (out + err)[-300:]))
                result = json.loads(out)  # a report, not a crash: the JSON parses and is not an internal error
                self.assertNotIn("internal_error", result, (kind, command, out[-300:]))


class ProjectFilesScopeTests(StackCase):
    """The project_files opt-in belongs to the repository it was given for, never to every directory."""

    def repo(self, name):
        path = self.base / name
        (path / ".git").mkdir(parents=True)
        return path

    def wire(self, project, *opts, **kwargs):
        argv = ["wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude", "--project", str(project)]
        if opts:
            argv += ["--opt-in", ",".join(opts)]
        return self.js(*argv, **kwargs)

    def test_the_opt_in_for_one_repository_does_not_reach_another(self):
        self.full_stack()
        one, two = self.repo("one"), self.repo("two")
        self.assertEqual(self.wire(one, "project_files")[0], 0)
        self.assertIn("agentmemory managed block", (one / ".gitignore").read_text())
        code, result = self.wire(two)
        self.assertEqual(code, 0, result)
        self.assertFalse((two / ".gitignore").exists())
        self.assertFalse((two / "graphify-index-built").exists())
        self.assertIn("project_files", result["pending_opt_ins"])

    def test_the_repository_it_was_given_for_keeps_working_without_repeating_the_opt_in(self):
        self.full_stack()
        one = self.repo("one")
        self.assertEqual(self.wire(one, "project_files")[0], 0)
        (one / ".gitignore").unlink()
        self.assertEqual(self.wire(one)[0], 0)
        self.assertTrue((one / ".gitignore").exists())

    def test_a_directory_without_git_is_refused_and_the_opt_in_is_not_recorded(self):
        self.full_stack()
        plain = self.base / "plain"
        plain.mkdir()
        code, result = self.wire(plain, "project_files")
        self.assertEqual(code, 1, result)  # P4a-C3R1-03: the opt-in was given for a root that cannot take it: an error
        self.assertFalse((plain / ".gitignore").exists())
        self.assertFalse((plain / "graphify-index-built").exists())
        self.assertTrue(any("not a git repository" in e for e in result["errors"]), result["errors"])
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))

    def test_home_is_refused_even_when_it_is_a_repository(self):
        self.full_stack()
        (self.home / ".git").mkdir()
        code, result = self.wire(self.home, "project_files")
        self.assertEqual(code, 1, result)  # P4a-C3R1-03: an error, not a note
        self.assertFalse((self.home / ".gitignore").exists())
        self.assertFalse((self.home / "graphify-index-built").exists())
        self.assertTrue(any("home directory" in e for e in result["errors"]), result["errors"])

    def test_the_default_project_is_the_working_directory_and_is_scoped_the_same_way(self):
        self.full_stack()
        one, two = self.repo("one"), self.repo("two")
        self.assertEqual(self.wire(one, "project_files")[0], 0)
        with mock.patch.object(stack.os, "getcwd", return_value=str(two)):
            code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        self.assertFalse((two / ".gitignore").exists())

    def test_a_legacy_opt_in_without_a_recorded_repository_applies_nowhere(self):
        self.full_stack()
        one = self.repo("one")
        stack.si.opt_in(["project_files"], "legacy", self.home, self.env)
        self.assertEqual(self.wire(one)[0], 0)
        self.assertFalse((one / ".gitignore").exists())

    def test_a_new_project_root_is_listed_in_consent_needed_and_recorded(self):
        self.full_stack()
        one = self.repo("one")
        stack.si.opt_in(["project_files"], "legacy", self.home, self.env)  # a 0.7.5 grant: no recorded root
        line = "opt-in: project_files (%s)" % os.path.realpath(str(one))
        args = ("wire", "--tools", "graphify", "--platform", "claude", "--project", str(one),
                "--opt-in", "project_files")
        code, result = self.js(*args, "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertIn(line, result["consent_needed"])
        code, result = self.js(*args, "--yes")
        self.assertEqual(code, 0, result)
        self.assertIn(line, result["consent_recorded"])
        self.assertTrue(stack.si.opted_in_for(one, self.home, self.env))
        self.assertEqual(stack.si.project_roots(self.home, self.env), [os.path.realpath(str(one))])

    def test_a_project_root_granted_for_another_repository_is_listed_for_this_one(self):
        self.full_stack()
        one, two = self.repo("one"), self.repo("two")
        stack.si.grant_project_root(two, "fixture", self.home, self.env)
        line = "opt-in: project_files (%s)" % os.path.realpath(str(one))
        args = ("wire", "--tools", "graphify", "--platform", "claude", "--project", str(one),
                "--opt-in", "project_files")
        code, result = self.js(*args, "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertIn(line, result["consent_needed"])
        code, result = self.js(*args, "--yes")
        self.assertEqual(code, 0, result)
        self.assertIn(line, result["consent_recorded"])
        self.assertTrue(stack.si.opted_in_for(one, self.home, self.env))
        self.assertTrue(stack.si.opted_in_for(two, self.home, self.env))

    def test_a_project_root_already_granted_is_not_listed_again(self):
        self.full_stack()
        one = self.repo("one")
        stack.si.grant_project_root(one, "fixture", self.home, self.env)
        args = ("wire", "--tools", "graphify", "--platform", "claude", "--project", str(one),
                "--opt-in", "project_files")
        code, result = self.js(*args, "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertFalse(any(l.startswith("opt-in: project_files") for l in result["consent_needed"]), result)
        code, result = self.js(*args, "--yes")
        self.assertEqual(code, 0, result)
        self.assertFalse(any(l.startswith("opt-in: project_files") for l in result["consent_recorded"]), result)

    def test_a_failed_new_root_grant_from_a_legacy_opt_in_is_withdrawn(self):
        self.full_stack()
        one = self.repo("one")
        stack.si.opt_in(["project_files"], "legacy", self.home, self.env)
        (one / ".gitignore").write_text("# === agentmemory managed block ===\n.agentmemory/*\n")  # no end marker
        code, result = self.js("wire", "--tools", "agentmemory", "--yes", "--platform", "claude",
                               "--project", str(one), "--opt-in", "project_files")
        self.assertEqual(code, 1, result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []))
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertEqual(stack.si.project_roots(self.home, self.env), [])


@needs_toml
class HostDirectoryOverrideTests(StackCase):
    """CODEX_HOME and CLAUDE_CONFIG_DIR move the host files, exactly as they move them for Codex and Claude Code."""

    def setUp(self):
        super().setUp()
        self.codex_dir = self.home / "alt" / "codex"
        self.claude_dir = self.home / "alt" / "claude"
        self.alt = {"CODEX_HOME": str(self.codex_dir), "CLAUDE_CONFIG_DIR": str(self.claude_dir)}

    def test_hosts_are_detected_from_the_overridden_directories(self):
        self.assertEqual(self.js("status", env=self.alt)[1]["hosts"], [])
        self.codex_dir.mkdir(parents=True)
        self.claude_dir.mkdir(parents=True)
        self.assertEqual(self.js("status", env=self.alt)[1]["hosts"], ["claude", "codex"])

    def test_wire_writes_the_overridden_files_and_leaves_the_default_locations_alone(self):
        self.fake_tools()
        self.codex_dir.mkdir(parents=True)
        self.claude_dir.mkdir(parents=True)
        (self.home / ".claude").mkdir()
        (self.home / ".codex").mkdir()
        code, result = self.js("wire", "--tools", "graphify,agentmemory", "--yes", "--platform", "both", env=self.alt)
        self.assertEqual(code, 0, result)
        self.assertIn("graphify", self.jread(self.claude_dir / ".claude.json")["mcpServers"])
        self.assertIn("graphify", tomllib.loads((self.codex_dir / "config.toml").read_text())["mcp_servers"])
        self.assertFalse(self.claude_json.exists())
        self.assertFalse(self.codex_toml.exists())
        self.assertFalse((self.home / ".claude" / "settings.json").exists())

    def test_verify_and_retire_use_the_overridden_files(self):
        self.fake_tools()
        self.codex_dir.mkdir(parents=True)
        self.put(self.codex_dir / "config.toml", LEGACY_CODEX_TOML)
        self.put(self.codex_dir / "hooks.json", {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook codex"}]}]}})
        verdict = self.js("verify", "--tools", "graphify", "--platform", "codex", env=self.alt)[1]
        self.assertEqual(self.check(verdict, "retired-wiring")["status"], "fail")
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "codex", env=self.alt)
        self.assertEqual(code, 0, result)
        self.assertNotIn("context-mode", (self.codex_dir / "config.toml").read_text())
        self.assertNotIn("rtk hook", (self.codex_dir / "hooks.json").read_text())

    def test_instruction_files_follow_the_overridden_directories(self):
        self.fake_tools()
        self.fake_installers()
        self.codex_dir.mkdir(parents=True)
        self.claude_dir.mkdir(parents=True)
        self.put(self.claude_dir / "CLAUDE.md", "mine\n")
        code, result = self.js("install", "--tools", "graphify", "--yes", "--platform", "both", env=self.alt)
        self.assertEqual(code, 0, result)
        self.assertEqual((self.claude_dir / "CLAUDE.md").read_text(), "mine\n")
        self.assertIn(str(self.claude_dir / "CLAUDE.md"), [str(p) for p in stack.instruction_files(
            type("C", (), {"home": self.home, "env": self.alt})())])

    def test_padded_host_overrides_are_checked_on_the_paths_used_for_writes(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts()
        with mock.patch("os.getcwd", return_value=str(self.home)):
            for alternate, dirs in ((False, (self.base / "outside-claude", self.base / "outside-codex")),
                                    (True, (self.claude_dir, self.codex_dir))):
                with self.subTest(alternate=alternate):
                    env = {key: " %s " % path for key, path in zip(("CLAUDE_CONFIG_DIR", "CODEX_HOME"), dirs)}
                    code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "both", env=env)
                    self.assertEqual(code, 0, result)
                    targets = (dirs[0] / ".claude.json", dirs[1] / "config.toml")
                    if not alternate:
                        self.assertTrue(all(not path.exists() for path in targets), result)
                        targets = (self.claude_json, self.codex_toml)
                    self.assertTrue(all("graphify" in path.read_text() for path in targets), result)

    def test_an_override_outside_home_is_ignored_when_home_is_given(self):
        outside = self.base / "outside"
        (outside / "codex").mkdir(parents=True)
        self.hosts(claude=False)
        verdict = self.js("status", env={"CODEX_HOME": str(outside / "codex")})[1]
        self.assertEqual(verdict["hosts"], ["codex"])  # found through ~/.codex under --home, not the outside dir
        self.put(self.codex_toml, "")
        self.fake_tools()
        code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "codex",
                               env={"CODEX_HOME": str(outside / "codex")})
        self.assertEqual(code, 0, result)
        self.assertTrue(self.codex_toml.read_text().strip())
        self.assertFalse((outside / "codex" / "config.toml").exists())


class CiGuardCoverageTests(StackCase):
    def repo(self):
        (self.proj / ".git").mkdir(exist_ok=True)
        return self.proj

    def wire(self, env, *extra):
        return self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude", "--project",
                       str(self.repo()), "--opt-in", "project_files", *extra, env=env)

    def test_ci_writes_no_env_file_gitignore_or_graphify_index(self):
        self.full_stack()
        for env in ({"CI": "true"}, {"OPTIMAX_STACK_SKIP_HOST": "1"}):
            code, result = self.wire(env)
            self.assertEqual(code, 0, result)
            self.assertFalse((self.home / ".agentmemory" / ".env").exists(), env)
            self.assertFalse((self.proj / ".gitignore").exists(), env)
            self.assertFalse((self.proj / "graphify-index-built").exists(), env)
            self.assertTrue(result["host_writes_skipped"])
            self.assertTrue(any("CI" in n and ".env" in n for n in result["notes"]), result["notes"])
            self.assertTrue(any("CI" in n and "project" in n for n in result["notes"]), result["notes"])

    def test_without_ci_the_same_command_writes_them(self):
        self.full_stack()
        code, result = self.wire({})
        self.assertEqual(code, 0, result)
        self.assertTrue((self.home / ".agentmemory" / ".env").exists())
        self.assertTrue((self.proj / ".gitignore").exists())
        self.assertTrue((self.proj / "graphify-index-built").exists())

    @needs_toml
    def test_ci_says_the_leanctx_config_was_not_changed_and_leaves_the_file_alone(self):
        """P4a-R1-08: a requested lean-ctx config change that CI skips is named, not silent."""
        self.full_stack()
        self.put(self.leanctx_toml, '# mine\nrules_injection = "on"\n')
        for env in ({"CI": "true"}, {"OPTIMAX_STACK_SKIP_HOST": "1"}):
            code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in",
                                   "repair_tool_config", env=env)
            self.assertEqual(code, 0, result)  # a CI skip is a reported skip everywhere in wire, never a failure
            self.assertEqual(self.leanctx_toml.read_text(), '# mine\nrules_injection = "on"\n')
            self.assertTrue(result["host_writes_skipped"])
            self.assertTrue(any("lean-ctx config" in n and "not changed" in n and "CI" in n for n in result["notes"]),
                            result["notes"])

    @needs_toml
    def test_ci_retire_neither_writes_files_nor_revokes_consent(self):
        self.legacy_stack()
        code, result = self.js("retire", "--tools", "rtk,context_mode", "--yes", "--platform", "both",
                               env={"CI": "true"})
        self.assertEqual(code, 0, result)
        self.assertEqual(result["consent_revoked"], [])
        self.assertTrue(stack.si.granted("rtk", "wire", self.home, self.env))
        self.assertTrue(stack.si.granted("context_mode", "install", self.home, self.env))
        self.assertTrue(any("consent" in n and "not revoked" in n for n in result["notes"]), result["notes"])


@needs_toml
class OptOutTests(StackCase):
    GATE = "leanctx_execute_languages"

    def wired_with_gate(self):
        self.fake_tools()
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in",
                               "repair_tool_config," + self.GATE)
        self.assertEqual(code, 0, result)
        self.assertEqual(tomllib.loads(self.leanctx_toml.read_text())["execute_allowed_languages"],
                         ["python", "javascript"])

    def tighten(self):
        text = self.leanctx_toml.read_text().replace('"python", "javascript"', '"shell"')
        self.leanctx_toml.write_text(text)

    def allowed(self):
        return tomllib.loads(self.leanctx_toml.read_text()).get("execute_allowed_languages")

    def test_stored_consent_still_restores_the_languages_on_repair(self):
        self.wired_with_gate()
        self.tighten()
        self.assertEqual(self.js("repair", "--tools", "leanctx", "--yes", "--platform", "claude")[0], 0)
        self.assertEqual(self.allowed(), ["shell", "python", "javascript"])

    def test_after_an_opt_out_a_hand_tightened_list_is_not_opened_again(self):
        self.wired_with_gate()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-out", self.GATE)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["opt_ins_withdrawn"], [self.GATE])
        self.assertFalse(stack.si.opted_in(self.GATE, self.home, self.env))
        self.tighten()
        self.assertEqual(self.js("repair", "--tools", "leanctx", "--yes", "--platform", "claude")[0], 0)
        self.assertEqual(self.allowed(), ["shell"])
        check = self.check(self.js("verify", "--platform", "claude")[1], "leanctx-execute-languages")
        self.assertEqual(check["status"], "warn")

    def test_the_opt_out_changes_no_file_but_the_consent_store_and_says_so(self):
        self.wired_with_gate()
        self.claude_json.unlink()  # normal wire would recreate this and the missing manifest
        self.manifest.unlink()
        before = self.snapshot()
        before.pop(str(self.consent.relative_to(self.home)))
        code, out, _ = self.cli("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-out", self.GATE)
        self.assertEqual(code, 0, out)
        after = self.snapshot()
        after.pop(str(self.consent.relative_to(self.home)))
        self.assertEqual(after, before)
        self.assertIn("withdrew opt-in %s" % self.GATE, out)
        log = self.jread(self.consent)["log"]
        self.assertTrue(any(e["action"] == "opt_out" and e["target"] == self.GATE for e in log))

    def test_it_can_be_opted_in_again_later(self):
        self.wired_with_gate()
        self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-out", self.GATE)
        self.tighten()
        self.assertEqual(self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-in", self.GATE)[0], 0)
        self.assertEqual(self.allowed(), ["shell", "python", "javascript"])

    def test_bad_uses_are_usage_errors(self):
        self.fake_tools()
        self.hosts(codex=False)
        for argv in (("wire", "--tools", "leanctx", "--yes", "--opt-out", "nonsense"),
                     ("wire", "--tools", "leanctx", "--yes", "--opt-in", self.GATE, "--opt-out", self.GATE),
                     ("verify", "--opt-out", self.GATE), ("status", "--opt-out", self.GATE)):
            code, result = self.js(*argv)
            self.assertEqual(code, 2, argv)
            self.assertFalse(self.consent.exists())

    def test_opting_out_is_documented_in_help_skill_and_site_as_consent_only(self):
        root = SCRIPTS.parents[2]
        docs = {"CLI help": stack.build_parser().format_help(),
                "SKILL": (SCRIPTS.parent / "SKILL.md").read_text()}
        for section in ("docs", "help"):
            docs[section] = (root / "site" / "content" / section / "context-stack.md").read_text()
        for name, text in docs.items():
            with self.subTest(name=name):
                normalized = " ".join(text.split())
                self.assertIn("--opt-out", normalized)
                self.assertIn("withdrawal-only", normalized)
                self.assertIn("consent.json", normalized)
                self.assertNotIn("changes no file", normalized)


@needs_toml
class SingleErrorMessageTests(StackCase):
    def test_a_blocked_host_file_is_reported_once_not_once_per_stage(self):
        self.fake_tools()
        self.hosts()
        self.put(self.codex_toml, "[[[\n")
        code, out, err = self.cli("wire", "--tools", "graphify", "--yes", "--platform", "codex")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("ERROR: "), 1, out)
        error_line = [line for line in err.splitlines() if line.startswith("error: ")]
        self.assertEqual(len(error_line), 1)
        self.assertEqual(error_line[0].count(str(self.codex_toml)), 1, error_line)
        self.assertNotIn("blocked: blocked", out + err)

    def test_the_json_error_lists_each_problem_once(self):
        self.fake_tools()
        self.hosts()
        self.put(self.codex_toml, "[[[\n")
        code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "codex")
        self.assertEqual(len(result["errors"]), len(set(result["errors"])))
        self.assertEqual(result["error"].count(str(self.codex_toml)), 1)


class ClaudeOnlyWithoutTomlTests(NoTomlCase):
    """Claude-only users on a Python without tomllib: rewiring is not blocked by a config they cannot read."""

    FULL_CONFIG = ('rules_injection = "off"\ndisabled_tools = ["ctx_graph", "ctx_shell"]\n'
                   '[setup]\nmanage_hooks = false\nauto_inject_rules = false\n')

    def test_a_second_wire_over_an_existing_lean_ctx_config_succeeds_and_changes_nothing(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.FULL_CONFIG)
        first = self.js("wire", "--tools", "all", "--yes", "--platform", "claude")
        self.assertEqual(first[0], 0, first[1].get("errors"))
        code, again = self.js("wire", "--tools", "all", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, again.get("errors"))
        self.assertEqual(again["applied"], [])
        self.assertEqual(again["errors"], [])

    def test_verify_reports_the_unreadable_lean_ctx_config_as_a_warning_not_a_permanent_failure(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.FULL_CONFIG)
        self.js("wire", "--tools", "all", "--yes", "--platform", "claude", "--opt-in", "remove_conflicting_hooks")
        code, result = self.js("verify", "--platform", "claude")
        by_id = {c["id"]: c["status"] for c in result["checks"]}
        self.assertEqual(by_id["leanctx-config"], "warn")
        for skipped in ("leanctx-manage-hooks", "leanctx-rules-injection", "leanctx-execute-languages"):
            self.assertNotIn(skipped, by_id)  # not judged on a file that could not be read
        self.assertEqual(by_id["mcp:leanctx"], "pass")
        self.assertEqual(by_id["claude-mcp"], "pass")

    def test_repair_without_a_config_opt_in_runs_and_leaves_the_config_alone(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.FULL_CONFIG)
        self.js("wire", "--tools", "all", "--yes", "--platform", "claude")
        before = self.leanctx_toml.read_bytes()
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "claude")
        self.assertEqual(self.leanctx_toml.read_bytes(), before)
        self.assertNotIn("not valid TOML", json.dumps(result))

    def test_the_plan_names_the_config_opt_in_as_unavailable_here_not_as_an_invalid_file(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.FULL_CONFIG)
        code, result = self.js("plan", "--tools", "leanctx", "--platform", "claude")
        text = json.dumps(result["wire"])
        self.assertIn("cannot be read", text)
        self.assertNotIn("is invalid", text)


class CommandLineTests(StackCase):
    def run_script(self, *args, flags=("-I",)):
        env = {"PATH": str(self.bin), "HOME": str(self.home), "FAKE_STASH": str(self.stash)}
        systemroot = os.environ.get("SYSTEMROOT")
        if systemroot:
            env["SYSTEMROOT"] = systemroot
        return subprocess.run([sys.executable, *flags, str(SCRIPTS / "stack.py"), *args], capture_output=True,
                              text=True, env=env, timeout=120)

    def test_help_and_status_under_isolated_mode(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in ("status", "plan", "install", "update", "wire", "verify", "doctor", "repair", "retire"):
            self.assertIn(word, result.stdout)
        result = self.run_script("--home", str(self.home), "status", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["command"], "status")

    def test_non_tty_install_without_yes_exits_two(self):
        result = self.run_script("--home", str(self.home), "install", "--tools", "rtk")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.consent.exists())

    def test_verify_exit_code_nonzero_on_failure(self):
        result = self.run_script("--home", str(self.home), "verify")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL", result.stdout)

    def test_no_subcommand_is_a_usage_error(self):
        self.assertEqual(self.run_script().returncode, 2)


class RelativePathAndStateDirTests(StackCase):
    """R9a: stack.py resolves commands and state through the shared runtime helpers (no cwd, no relative PATH)."""

    def in_dir(self, directory):
        previous = os.getcwd()
        os.chdir(str(directory))
        self.addCleanup(os.chdir, previous)

    def test_resolve_cmd_never_resolves_through_the_current_directory(self):
        work = self.base / "work"
        work.mkdir()
        write_exe(work / "graphify", "import sys\n")
        self.in_dir(work)
        self.assertIsNone(stack.resolve_cmd("./graphify", {"PATH": str(self.bin)}))
        self.assertIsNone(stack.resolve_cmd("graphify", {"PATH": "." + os.pathsep + str(self.bin)}))
        self.assertIsNone(stack.resolve_cmd("graphify", {"PATH": ""}))
        self.assertEqual(stack.resolve_cmd(str(work / "graphify"), {"PATH": ""}), str(work / "graphify"))
        write_exe(self.bin / "graphify", "import sys\n")
        self.assertEqual(stack.resolve_cmd("graphify", {"PATH": "." + os.pathsep + str(self.bin)}),
                         str(self.bin / "graphify"))

    def assert_trimmed_xdg_config_path(self):
        outside = self.base / "outside-config"
        inside = self.home / "inside-config"
        self.in_dir(self.home)
        for root, expected in ((outside, self.home / ".config"), (inside, inside)):
            with self.subTest(root=root):
                override = {"XDG_CONFIG_HOME": " %s " % root}
                env = stack.rebase_env(dict(self.env, **override), self.home)
                self.assertEqual(env.get("XDG_CONFIG_HOME"), str(inside) if root == inside else None)
                path = expected / "lean-ctx" / "config.toml"
                self.assertEqual(stack.hosts_mod.leanctx_config_path(self.home, env), path)
                if tomllib is None:
                    continue  # the CLI refuses the TOML opt-in on 3.9; containment above still runs
                self.hosts(codex=False)
                self.fake_tools(("lean-ctx",))
                self.put(path, 'execute_allowed_languages = ["shell"]\n')
                args = ("wire", "--tools", "leanctx", "--platform", "claude", "--opt-in", "leanctx_execute_languages")
                code, preview = self.js(*args, "--dry-run", env=override)
                self.assertEqual(code, 0, preview)
                self.assertTrue(any(i["path"] == str(path) for i in preview["items"]))
                code, result = self.js(*args, "--yes", env=override)
                self.assertEqual(code, 0, result)
                self.assertIn(str(path), result["applied"])
                self.assertFalse(outside.exists())

    def test_rebase_env_judges_the_state_dir_the_way_the_runtime_resolves_it(self):
        outside = self.base / "outside"
        outside.mkdir()
        # a "~" value would be expanded against the real HOME by the runtime, whatever the current directory is
        self.in_dir(self.home)
        with mock.patch.dict(os.environ, {"HOME": str(outside)}):
            rebased = stack.rebase_env({"HOME": str(outside), "OPTIMAX_STACK_HOME": "~/stk"}, self.home)
            state = rt.state_dir(rebased, self.home)
        self.assertEqual(os.path.commonpath([os.path.abspath(str(state)), str(self.home)]), str(self.home), state)
        # padded values are stripped by the runtime, so a padded in-home value is kept as the same directory
        inside = self.home / "mystate"
        rebased = stack.rebase_env({"HOME": str(outside), "OPTIMAX_STACK_HOME": "  %s  " % inside}, self.home)
        self.assertEqual(rt.state_dir(rebased, self.home), inside)

    @_hostcase.needs_symlinks
    def test_rebase_env_expands_and_resolves_every_override_before_judging_it(self):
        """CL-038: a literal ~/.codex is the real home's, even when the current directory is inside --home; a
        symlink inside --home that leads out of it is outside."""
        outside = self.base / "outside"
        (outside / "target").mkdir(parents=True)
        (self.home / "link").symlink_to(outside / "target")
        self.in_dir(self.home)
        with mock.patch.dict(os.environ, {"HOME": str(outside)}):
            rebased = stack.rebase_env({"CODEX_HOME": "~/.codex", "CLAUDE_CONFIG_DIR": "~/c", "XDG_CONFIG_HOME": "~",
                                        "XDG_DATA_HOME": str(self.home / "link"),
                                        "XDG_STATE_HOME": str(self.home / "state")}, self.home)
        for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            self.assertNotIn(name, rebased, name)
        self.assertEqual(rebased["XDG_STATE_HOME"], str(self.home / "state"))
        self.assert_trimmed_xdg_config_path()

    def test_a_literal_tilde_codex_home_never_reaches_the_real_codex_directory(self):
        real = self.base / "realhome"
        real.mkdir()
        self.fake_tools()
        self.hosts(codex=False)
        (self.home / ".codex").mkdir(exist_ok=True)
        self.in_dir(self.home)
        with mock.patch.dict(os.environ, {"HOME": str(real)}):
            code, out, err = self.cli("wire", "--tools", "graphify", "--yes", "--platform", "codex", "--json",
                                      env={"CODEX_HOME": "~/.codex"})
        self.assertEqual(list(real.rglob("*")), [], out + err)

    def test_the_toml_rerun_command_ignores_a_relative_path_entry(self):
        work = self.base / "work"
        work.mkdir()
        write_exe(work / "python3.13", "import sys\n")
        self.in_dir(work)
        c = type("C", (), {"env": {"PATH": "." + os.pathsep + str(self.bin)}, "argv": ["wire"]})()
        with mock.patch.object(_hostcase, "is_windows", return_value=True):
            self.assertEqual(_hostcase.split(stack.toml_rerun_command(c))[0], "python3.11")

    def test_the_bridge_check_ignores_a_relative_path_entry_when_picking_python3(self):
        self.fake_tools()
        self.hosts(codex=False)
        self.put(self.home / ".agentmemory" / "bridge.py", "# bridge")
        work = self.base / "work"
        work.mkdir()
        write_exe(work / "python3", "import sys\n")
        self.in_dir(work)
        seen = []
        real = stack.stack_probe._default_runner

        def spy(argv, env=None, timeout=None, cwd=None):
            if argv[-2:] == ["-c", "import watchdog"]:  # after the interpreter flags
                seen.append(argv[0])
                return 0, "", ""
            return real(argv, env=env, timeout=timeout, cwd=cwd)

        with mock.patch.object(stack.stack_probe, "_default_runner", spy):
            self.cli("verify", "--platform", "claude", env={"PATH": "." + os.pathsep + str(self.bin)})
        self.assertEqual(seen, [sys.executable])


class ProjectPathIdentityTests(StackCase):
    """A path respelled in another case on a case-insensitive volume is the same home or project directory."""

    def test_the_home_directory_is_refused_as_a_project_under_a_respelled_path(self):
        real, other = _hostcase.respelled_dir(self, self.base, "Hm")
        c = mock.Mock(home=real)
        self.assertIn("home directory", stack.project_refusal(c, other))

    def test_a_state_override_inside_a_respelled_home_is_kept(self):
        real, other = _hostcase.respelled_dir(self, self.base, "Hm")
        inside = other / "state"
        env = stack.rebase_env({"XDG_STATE_HOME": str(inside)}, real)
        self.assertEqual(env.get("XDG_STATE_HOME"), str(inside))


class SourceHygieneTests(unittest.TestCase):
    def test_this_file_and_stack_py_carry_no_fragment_of_the_forbidden_product_name(self):
        """P5-R1-01: the check also catches the lone first word; it is built from pieces so this file passes it."""
        fragment = "sil" + "ver"
        for path in (Path(__file__), SCRIPTS / "stack.py"):
            lines = path.read_text(encoding="utf-8").lower().splitlines()
            self.assertEqual([n for n, line in enumerate(lines, 1) if fragment in line], [], path.name)

    def test_stack_py_uses_only_the_public_install_api(self):
        import re
        source = (SCRIPTS / "stack.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\bsi\._\w+", source), [])


class ByteExactAndHomeIsolationTests(StackCase):
    """R9a (P4-03, P4-09): CLI-level locks for the snapshot/restore round trip and for --home."""

    @needs_toml
    @_hostcase.needs_symlinks
    def test_a_non_utf8_symlinked_claude_md_is_restored_byte_for_byte(self):
        self.full_stack()
        real = self.home / "dotfiles" / "CLAUDE.md"
        real.parent.mkdir()
        before = b"# r\xe9gles \xff\xfe\n\n## routing\nkeep me\r\n"
        real.write_bytes(before)
        link = self.home / ".claude" / "CLAUDE.md"
        link.symlink_to(real)
        code, result = self.wire_all(opt_ins=False, env={"FAKE_GRAPHIFY_TRUNCATE": "1"})
        self.assertEqual(code, 0, result)
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.path.realpath(str(link)), str(real))
        self.assertEqual(real.read_bytes(), before)
        self.assertEqual(result["instruction_files_restored"], [str(link)])

    @_hostcase.needs_symlinks
    def test_instruction_restore_refuses_external_target(self):
        from types import SimpleNamespace
        outside = self.base / "outside-instructions"
        outside.write_bytes(b"current")
        path = self.home / ".claude" / "CLAUDE.md"
        path.parent.mkdir(exist_ok=True)
        path.symlink_to(outside)
        errors = []
        c = SimpleNamespace(home=self.home, env={})
        restored = stack.restore_instruction_files(c, {str(path): b"previous"}, errors)
        self.assertEqual(restored, [])
        self.assertIn("outside", " ".join(errors))
        self.assertEqual(outside.read_bytes(), b"current")

    def test_install_keeps_a_byte_exact_pre_install_copy_of_a_non_utf8_instruction_file(self):
        self.fake_tools()
        self.fake_installers()
        self.hosts(codex=False)
        before = b"caf\xe9 \xff\n"
        claude_md = self.home / ".claude" / "CLAUDE.md"
        claude_md.write_bytes(before)
        code, result = self.js("install", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        copies = [p for p in (self.home / ".optimax" / "stack" / "backups").glob("*-pre-install/*CLAUDE.md")]
        self.assertEqual([p.read_bytes() for p in copies], [before])
        self.assertEqual(claude_md.read_bytes(), before)

    @needs_toml
    def test_home_ignores_an_exported_xdg_config_home_and_codex_home(self):
        outside = self.base / "outside"
        (outside / "codex").mkdir(parents=True)
        (outside / "xdg" / "lean-ctx").mkdir(parents=True)
        sentinel = outside / "xdg" / "lean-ctx" / "config.toml"
        sentinel.write_text("# mine\n")
        self.full_stack()
        env = {"XDG_CONFIG_HOME": str(outside / "xdg"), "CODEX_HOME": str(outside / "codex")}
        code, result = self.wire_all(env=env)
        self.assertEqual(code, 0, result)
        self.assertEqual(sentinel.read_text(), "# mine\n")
        self.assertEqual(sorted(p.name for p in (outside / "codex").iterdir()), [])
        self.assertEqual(sorted(p.name for p in (outside / "xdg" / "lean-ctx").iterdir()), ["config.toml"])
        self.assertTrue(self.leanctx_toml.is_file())
        self.assertTrue(self.codex_toml.is_file())


class BackupBoundTests(StackCase):
    """R9a: backup folders written by wire and install stay bounded too, not only those before a consent save."""

    def seed(self, suffix):
        backups = self.home / ".optimax" / "stack" / "backups"
        for index in range(rt.BACKUPS_KEEP):
            folder = backups / ("20260101T0000%02dZ%s" % (index, suffix))
            folder.mkdir(parents=True)
            (folder / "file").write_text("x")
        return backups

    def stamps(self, backups, suffix):
        return sorted(p.name for p in backups.iterdir()
                      if p.name.endswith("-pre-install") == bool(suffix) and p.name[:2] == "20")

    @needs_toml
    def test_a_wire_that_backs_up_host_files_leaves_at_most_the_bound(self):
        self.fake_tools()
        self.hosts(codex=False)
        backups = self.seed("")
        code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        names = self.stamps(backups, "")
        self.assertEqual(len(names), rt.BACKUPS_KEEP, names)
        self.assertNotIn("20260101T000000Z", names)

    def test_an_install_snapshot_leaves_at_most_the_bound(self):
        self.fake_tools()
        self.fake_installers()
        self.hosts(codex=False)
        backups = self.seed("-pre-install")
        code, result = self.js("install", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(code, 0, result)
        names = self.stamps(backups, "-pre-install")
        self.assertEqual(len(names), rt.BACKUPS_KEEP, names)
        self.assertNotIn("20260101T000000Z-pre-install", names)


class FailedGateWithdrawsOptInTests(StackCase):
    """P4a-R1-01: an opt-in recorded by this command is withdrawn again whenever the change it gates failed."""

    def wire(self, opt_in, *extra, env=None, overrides=None):
        return self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                       "--opt-in", opt_in, *extra, env=env, overrides=overrides)

    def service_overrides(self, healthy):
        ticks = iter(range(0, 10 ** 6, 100))
        return {"platform": "linux", "sleep": lambda s: None, "clock": lambda: next(ticks),
                "spawn": lambda argv, env, log: 4242, "pid_alive": lambda pid: False,
                "opener": (lambda url, timeout: (200, "{}")) if healthy else (lambda url, timeout: (503, "down"))}

    def test_a_blocked_service_does_not_keep_the_service_opt_in(self):
        self.fake_tools()
        self.hosts(codex=False)  # no node on PATH: the service is blocked
        code, result = self.wire("service")
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("service", self.home, self.env))
        self.assertIn("service", result.get("opt_ins_not_kept", []))
        self.assert_env_backup_failure_withdraws_fresh_service_grant()

    def test_a_service_that_does_not_come_up_does_not_keep_the_service_opt_in(self):
        self.full_stack()
        write_exe(self.bin / "node", NODE)
        code, result = self.wire("service", overrides=self.service_overrides(healthy=False))
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("service", self.home, self.env))

    def assert_env_backup_failure_withdraws_fresh_service_grant(self):
        self.hosts(codex=False)
        self.fake_tools(("agentmemory", "graphify", "graphify-mcp"))
        write_exe(self.bin / "node", NODE)
        path = self.put(self.home / ".agentmemory" / ".env", "KEEP=1\n")
        backup_file = rt.backup_file

        def refuse_backup(source, destination, *args, **kwargs):
            if Path(source) == path:
                raise PermissionError("fixture .env backup denied")
            return backup_file(source, destination, *args, **kwargs)

        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    stack.si.opt_in(["service"], "fixture", self.home, self.env)
                    self.assertTrue(stack.si.opted_in("service", self.home, self.env))
                spawn = mock.Mock(return_value=4242)
                overrides = dict(self.service_overrides(healthy=True), spawn=spawn)
                with mock.patch.object(rt, "backup_file", side_effect=refuse_backup):
                    code, result = self.wire("service", overrides=overrides)
                self.assertEqual(code, 1, result)
                self.assertIn("fixture .env backup denied", result["error"])
                spawn.assert_not_called()
                self.assertEqual(stack.si.opted_in("service", self.home, self.env), existing)

    def test_a_service_that_comes_up_keeps_the_service_opt_in(self):
        self.full_stack()
        write_exe(self.bin / "node", NODE)
        code, result = self.wire("service", overrides=self.service_overrides(healthy=True))
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("service", self.home, self.env))

    @needs_toml
    def test_a_failed_host_file_change_does_not_keep_the_host_gate_opt_ins(self):
        self.full_stack()
        self.put(self.settings, "{ not json")
        code, result = self.wire("disable_cm_plugin,remove_conflicting_hooks")
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env))
        self.assertFalse(stack.si.opted_in("remove_conflicting_hooks", self.home, self.env))

    @needs_toml
    def test_only_the_failing_host_gate_is_withdrawn_when_the_other_gate_applies(self):
        # r2ehi/F-C2-1: step 4 must judge each host gate on its own paths.
        # The Claude plugin-disable write succeeds while the Codex hooks
        # file is blocked (invalid JSON), so only remove_conflicting_hooks
        # is withdrawn; disable_cm_plugin is completed and kept.
        self.full_stack()
        # Claude: valid shared leanctx wiring + enabled plugin + removable hooks.
        self.put(self.claude_json, {"numStartups": 3})
        settings = {
            "enabledPlugins": {"lean-ctx@lean-ctx": True},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "lean-ctx hook rewrite"}]}],
                      "PostToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "lean-ctx hook observe"}]}]},
        }
        self.put(self.settings, settings)
        # Codex: hooks file is invalid JSON -> blocked change for that gate only.
        self.put(self.codex_hooks, "{ not json")
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "both",
                               "--opt-in", "disable_cm_plugin,remove_conflicting_hooks")
        self.assertEqual(code, 1, result)
        # The plugin gate's own file actually applied.
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["lean-ctx@lean-ctx"], False, result)
        self.assertTrue(stack.si.opted_in("disable_cm_plugin", self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("remove_conflicting_hooks", self.home, self.env), result)
        self.assertNotIn("disable_cm_plugin", result.get("failed_opt_ins", []), result)
        self.assertNotIn("disable_cm_plugin", result.get("opt_ins_not_kept", []), result)
        self.assertIn("remove_conflicting_hooks", result.get("failed_opt_ins", []), result)
        self.assertIn("remove_conflicting_hooks", result.get("opt_ins_not_kept", []), result)
        # And the Claude conflicting hooks were removed by this command.
        self.assertNotIn("lean-ctx hook rewrite", json.dumps(self.jread(self.settings)), result)

    def test_a_failed_project_index_does_not_keep_the_project_files_opt_in(self):
        self.full_stack()
        (self.proj / ".git").mkdir()
        code, result = self.wire("project_files", "--project", str(self.proj), env={"FAKE_GRAPHIFY_UPDATE_FAIL": "1"})
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))

    def refused_gitignore(self):
        self.full_stack()
        (self.proj / ".git").mkdir()
        (self.proj / ".gitignore").write_text("# === agentmemory managed block ===\n.agentmemory/*\n")  # no end marker

    def test_a_refused_gitignore_with_a_failed_index_does_not_keep_the_project_files_opt_in(self):
        # r2em/F-C2-1: the .gitignore plan is refused (planning failure) and the
        # planned Graphify index then fails at execute. No gated project change
        # happened, so the fresh root grant must be withdrawn.
        self.refused_gitignore()
        code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj),
                               env={"FAKE_GRAPHIFY_UPDATE_FAIL": "1"})
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"], result)
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertFalse((self.proj / "graphify-index-built").exists(), result)

    def test_a_refused_gitignore_with_a_successful_index_keeps_the_project_files_opt_in(self):
        # r2em/F-C2-1 (green companion): the .gitignore plan is refused but the
        # planned Graphify index runs and succeeds, so a gated project change
        # demonstrably happened and the fresh root grant is kept (only the
        # planning failure is reported).
        self.refused_gitignore()
        code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertTrue(any(".gitignore" in e and "end marker" in e for e in result["errors"]), result["errors"])
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertTrue((self.proj / "graphify-index-built").exists(), result)

    def test_a_refused_gitignore_with_a_ci_skipped_index_does_not_keep_the_project_files_opt_in(self):
        # r2e0b/F-C2-1 (S6, option a; flips the K301 CI companion): the
        # .gitignore plan is refused at planning (a failure path), and the
        # planned Graphify index is skipped under CI, so neither gated
        # project change ran (.gitignore not written, index not run). A
        # planned-but-never-run index cannot excuse the planning failure:
        # the fresh root grant is withdrawn and project_files is in
        # opt_ins_not_kept, as on every failure path. Under CI only an
        # unchanged .gitignore excuses a failed project_files gate.
        self.refused_gitignore()
        code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj), env={"CI": "true"})
        self.assertEqual(code, 1, result)  # the refused .gitignore is still a planning error
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertFalse((self.proj / "graphify-index-built").exists(), result)

    def test_a_refused_gitignore_with_an_index_that_never_ran_does_not_keep_the_project_files_opt_in(self):
        # r2em/F-C2-1 (never-ran path): execute_wire returns on a manifest-write
        # failure before step 7, so the planned index never runs. With the
        # .gitignore plan refused, no gated project change happened and the
        # fresh root grant must be withdrawn.
        self.refused_gitignore()
        with mock.patch.object(stack.rt, "write_manifest", side_effect=OSError("disk full")):
            code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                                   "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertTrue(any("manifest not written" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse((self.proj / "graphify-index-built").exists(), result)

    def test_a_refused_gitignore_plan_fails_the_wire_and_does_not_keep_the_project_files_opt_in(self):
        # P4a-C2R1-03: the refusal was only a note; the command reported success and kept the opt-in
        self.refused_gitignore()
        code, result = self.js("wire", "--tools", "agentmemory", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertTrue(any(".gitignore" in e and "end marker" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result["failed_opt_ins"])
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))
        self.assertIn("project_files", result.get("opt_ins_not_kept", []))

    def test_failed_second_project_grant_preserves_only_the_first_root(self):
        self.refused_gitignore()
        first = self.base / "repo-a"
        (first / ".git").mkdir(parents=True)
        stack.si.grant_project_root(first, "fixture", self.home, self.env)
        args = ("wire", "--tools", "agentmemory", "--yes", "--platform", "claude", "--project", str(self.proj))
        code, result = self.js(*args, "--opt-in", "project_files")
        self.assertEqual(code, 1, result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []))
        self.assertEqual(stack.si.project_roots(self.home, self.env), [str(first)])
        ignore = self.put(self.proj / ".gitignore", "keep-me\n")
        code, result = self.js(*args)
        self.assertEqual(code, 0, result)
        self.assertEqual(ignore.read_text(), "keep-me\n")

    def test_repair_gitignore_read_failure_after_install_withdraws_fresh_grant(self):
        self.fake_installers()
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        ignore = self.put(self.proj / ".gitignore", "keep-me\n")
        read = stack.si._read_lossless

        def fail_gitignore_read(path):
            if path == ignore:
                raise PermissionError("fixture read refused")
            return read(path)

        args = ("--tools", "agentmemory", "--yes", "--platform", "claude", "--project", str(self.proj))
        with mock.patch.object(stack.si, "_read_lossless", side_effect=fail_gitignore_read):
            code, result = self.js("repair", *args, "--opt-in", "project_files")
        self.assertEqual(code, 1, result)
        self.assertEqual([item["ok"] for item in result.get("installs", [])], [True], result)
        self.assertTrue(any(str(ignore) in error and "fixture read refused" in error for error in result["errors"]), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))
        code, result = self.js("wire", *args)
        self.assertEqual(code, 0, result)
        self.assertEqual(ignore.read_text(), "keep-me\n")

    def test_a_refused_gitignore_plan_is_a_note_only_while_project_files_is_not_granted(self):
        self.refused_gitignore()
        code, result = self.js("wire", "--tools", "agentmemory", "--platform", "claude", "--project", str(self.proj),
                               "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertTrue(any(".gitignore" in n and "end marker" in n for n in result["notes"]), result["notes"])

    def test_a_gitignore_write_that_raises_an_os_error_fails_the_wire_and_withdraws_the_opt_in(self):
        self.full_stack()
        (self.proj / ".git").mkdir()
        with mock.patch.object(stack.si, "apply_project_gitignore", side_effect=OSError("read-only file system")):
            code, result = self.js("wire", "--tools", "agentmemory", "--yes", "--platform", "claude",
                                   "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertNotIn("internal_error", json.dumps(result))
        self.assertTrue(any(".gitignore" in e and "read-only file system" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result["failed_opt_ins"])
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))

    @needs_toml
    def test_missing_leanctx_does_not_keep_repair_or_disable_opt_ins(self):
        # ox/F-P3-2: repair_tool_config and disable_cm_plugin gate lean-ctx config /
        # plugin changes that cannot happen when leanctx is not wired, so a fresh
        # opt-in for either must be withdrawn, like the execute-languages gate.
        self.hosts(codex=False)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "repair_tool_config,disable_cm_plugin")
        self.assertEqual(code, 1, result)
        self.assertIn("leanctx is not installed", str(result.get("errors")), result)
        for gate in ("repair_tool_config", "disable_cm_plugin"):
            self.assertFalse(stack.si.opted_in(gate, self.home, self.env), result)
            self.assertIn(gate, result.get("failed_opt_ins", []), result)

    def test_a_drifting_leanctx_entry_does_not_keep_disable_cm_plugin_opt_in(self):
        # fh/F-P3-7: a drifting shared 'leanctx' entry leaves the LeanCTX plugin
        # enabled (an "info" not-disabling change, not a blocked or error one), so
        # a fresh disable_cm_plugin opt-in must be withdrawn like any failed gate.
        self.full_stack()
        self.put(self.claude_json, {"numStartups": 3, "mcpServers": {
            "leanctx": {"command": "/opt/other/lean-ctx", "args": ["serve"]}}})
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": True}})
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env), result)
        self.assertIn("disable_cm_plugin", result.get("failed_opt_ins", []), result)
        self.assertIn("disable_cm_plugin", result.get("opt_ins_not_kept", []), result)
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["lean-ctx@lean-ctx"], True)
        self.assertEqual(self.jread(self.claude_json)["mcpServers"]["leanctx"]["command"], "/opt/other/lean-ctx")

    @needs_toml
    def test_codex_only_wire_does_not_keep_disable_cm_plugin_opt_in(self):
        # r6ehi/F-P3-2: disable_cm_plugin acts only on Claude, so a Codex-only
        # wire never plans the plugin change; a fresh opt-in must be withdrawn
        # (listed in failed_opt_ins/opt_ins_not_kept), not kept on an empty
        # gate path set. The wire itself succeeds silently, as for other
        # gates whose change cannot happen in this command.
        self.fake_tools(("lean-ctx",))
        self.hosts(claude=False, codex=True)
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "codex", "--yes",
                               "--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertFalse(stack.si.opted_in("disable_cm_plugin", self.home, self.env), result)
        self.assertIn("disable_cm_plugin", result.get("failed_opt_ins", []), result)
        self.assertIn("disable_cm_plugin", result.get("opt_ins_not_kept", []), result)

    def test_claude_wire_with_plugin_already_disabled_keeps_disable_cm_plugin_opt_in(self):
        # Pin for r6ehi/F-P3-2: a selected Claude host with an empty gate path
        # set because the plugin is already disabled counts as completed (the
        # gated state already holds), so the fresh opt-in is kept.
        self.fake_tools(("lean-ctx",))
        self.hosts(claude=True, codex=False)
        self.put(self.settings, {"enabledPlugins": {"lean-ctx@lean-ctx": False}})
        code, result = self.js("wire", "--tools", "leanctx", "--platform", "claude", "--yes",
                               "--opt-in", "disable_cm_plugin")
        self.assertEqual(code, 0, result)
        self.assertTrue(stack.si.opted_in("disable_cm_plugin", self.home, self.env), result)
        self.assertNotIn("disable_cm_plugin", result.get("failed_opt_ins", []), result)
        self.assertNotIn("disable_cm_plugin", result.get("opt_ins_not_kept", []), result)
        self.assertIs(self.jread(self.settings)["enabledPlugins"]["lean-ctx@lean-ctx"], False)

    def test_wire_without_project_tools_does_not_keep_project_files_opt_in(self):
        # om/F-P3-4: project_files gates the .gitignore block (agentmemory) and the
        # Graphify index (graphify); a leanctx-only wire plans neither, so a fresh
        # opt-in for this root must be withdrawn (CHANGELOG: "on every failure path").
        self.full_stack()
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        # Withdrawing a fresh opt-in whose gated change could not happen is silent
        # (as for the lean-ctx gates): the wire itself succeeds, but the opt-in is
        # listed as failed and not kept, and no root grant survives.
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["errors"], [], result["errors"])
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertEqual(stack.si.project_roots(self.home, self.env), [], result)
        self.assertFalse((self.proj / ".gitignore").exists())

    def test_preexisting_correct_gitignore_does_not_keep_unplanned_project_files_opt_in(self):
        # r3emd/F-C2-1: a leanctx-only wire plans neither gated project change
        # (no agentmemory .gitignore, no Graphify index), so a fresh
        # project_files opt-in must be withdrawn even when the project
        # .gitignore already happens to hold the correct block. The excuse
        # for an already-correct .gitignore only counts when this command
        # planned that .gitignore; pre-existing correctness alone does not
        # keep the root grant the CHANGELOG promises is withdrawn.
        for ci in (False, True):
            with self.subTest(ci=ci):
                self.setUp()
                self.full_stack()
                (self.proj / ".git").mkdir()
                (self.proj / ".gitignore").write_text(stack.si.GITIGNORE_BLOCK)
                env = {"CI": "true"} if ci else None
                code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                                       "--opt-in", "project_files", "--project", str(self.proj), env=env)
                self.assertEqual(code, 0, result)
                self.assertTrue(result["ok"], result)
                self.assertIn("project_files", result.get("failed_opt_ins", []), result)
                self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
                self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
                self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
                self.assertEqual(stack.si.project_roots(self.home, self.env), [], result)

    def test_no_wire_tools_does_not_keep_project_files_opt_in(self):
        # om/F-P3-4 (early return): build_wire returns before the project section when
        # no selected tool has wire consent and an installed binary, so no gated
        # project change can happen in this command either.
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertTrue(any("leanctx is not installed" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)

    def test_blocked_graphify_index_does_not_keep_project_files_opt_in(self):
        # om/F-P3-4: the index plan is blocked (graphify CLI unavailable to
        # plan_graphify_index, e.g. graphify-mcp wired but the CLI gone); with no
        # agentmemory wire there is no other project work, so the fresh opt-in
        # must be withdrawn - and the block is an error, like a refused .gitignore.
        self.fake_tools(("graphify-mcp", "graphify"))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        blocked = stack.si.Plan(tool="graphify", action="index", capability="project_files",
                                requires={"opt_ins": ["project_files"]}, blocked="graphify is not installed")
        with mock.patch.object(stack.si, "plan_graphify_index", return_value=blocked):
            code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "claude",
                                   "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("graphify is not installed" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)
        self.assertFalse((self.proj / ".gitignore").exists())

    def test_already_satisfied_gitignore_keeps_project_files_opt_in(self):
        # The .gitignore block is already present and correct: the gated state
        # already holds, so the (fresh) opt-in is kept, like telemetry already off.
        self.full_stack()
        (self.proj / ".git").mkdir()
        (self.proj / ".gitignore").write_text(stack.si.GITIGNORE_BLOCK)
        code, result = self.js("wire", "--tools", "agentmemory", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 0, result)
        self.assertNotIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertIn("agentmemory managed block", (self.proj / ".gitignore").read_text())

    def test_blocked_index_with_gitignore_work_keeps_project_files_opt_in(self):
        # om/F-P3-4 (advisor 4c, as scoped to "with grant"): a blocked index is
        # reported as an error and the gate marked failed, but the .gitignore
        # write still happens here, so the fresh opt-in is NOT withdrawn: the
        # failure is already visible in errors and the gate is only "not kept"
        # when no project change happened at all. (Compare the refused .gitignore
        # with a graphify index: there a change does happen too.)
        self.fake_tools(("graphify-mcp", "graphify", "agentmemory"))
        self.hosts(codex=False)
        (self.proj / ".git").mkdir()
        blocked = stack.si.Plan(tool="graphify", action="index", capability="project_files",
                                requires={"opt_ins": ["project_files"]}, blocked="graphify is not installed")
        with mock.patch.object(stack.si, "plan_graphify_index", return_value=blocked):
            code, result = self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                                   "--opt-in", "project_files", "--project", str(self.proj))
        self.assertEqual(code, 1, result)
        self.assertTrue(any("graphify is not installed" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("agentmemory managed block", (self.proj / ".gitignore").read_text())
        self.assertTrue(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertNotIn("project_files", result.get("opt_ins_not_kept", []), result)

    def test_ci_skip_without_project_work_does_not_keep_project_files_opt_in(self):
        # A CI skip is a reported skip, not a failure, but only when there was
        # project work to skip: a leanctx-only wire under CI plans nothing, so
        # keeping the fresh opt-in would promise project changes that never ran.
        self.full_stack()
        (self.proj / ".git").mkdir()
        code, result = self.js("wire", "--tools", "leanctx", "--yes", "--platform", "claude",
                               "--opt-in", "project_files", "--project", str(self.proj), env={"CI": "true"})
        # No project work was planned, so there was nothing for CI to skip: the
        # fresh opt-in is withdrawn (silently, like the leanctx-only cases above).
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"], result)
        self.assertIn("project_files", result.get("failed_opt_ins", []), result)
        self.assertIn("project_files", result.get("opt_ins_not_kept", []), result)
        self.assertFalse(stack.si.opted_in_for(self.proj, self.home, self.env), result)
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env), result)

    def test_a_manifest_that_cannot_be_written_does_not_keep_any_new_opt_in(self):
        self.full_stack()
        (self.home / ".optimax" / "stack" / "manifest.json").unlink()
        with mock.patch.object(stack.rt, "write_manifest", side_effect=OSError("disk full")):
            code, result = self.wire("repair_tool_config,telemetry_off")
        self.assertEqual(code, 1, result)
        self.assertTrue(any("manifest not written" in e for e in result["errors"]), result["errors"])
        self.assertFalse(stack.si.opted_in("repair_tool_config", self.home, self.env))
        self.assertFalse(stack.si.opted_in("telemetry_off", self.home, self.env))


class OverrideWarningReportTests(StackCase):
    """P4b-R1-03: an OPTIMAX_<TOOL>_COMMAND override that Optimax does not use is reported, not silently dropped."""

    WARNING = "OPTIMAX_LEANCTX_COMMAND is set to"

    def odd_override(self):
        odd = self.base / "odd"
        odd.mkdir()
        write_exe(odd / "my-leanctx-wrapper", STASH_SOURCES["lean-ctx"])
        return str(odd / "my-leanctx-wrapper")

    def test_status_human_output_prints_the_override_warning(self):
        self.full_stack()
        code, out, err = self.cli("status", env={"OPTIMAX_LEANCTX_COMMAND": self.odd_override()})
        self.assertEqual(code, 0, (out, err))
        self.assertIn(self.WARNING, out)

    def test_status_json_lists_the_override_warning(self):
        self.full_stack()
        code, result = self.js("status", env={"OPTIMAX_LEANCTX_COMMAND": self.odd_override()})
        self.assertEqual(code, 0, result)
        self.assertTrue(any(self.WARNING in w for w in result["manifest"]["warnings"]), result["manifest"])

    @needs_toml
    def test_verify_and_doctor_show_the_override_warning_for_a_valid_manifest(self):
        self.full_stack()
        env = {"OPTIMAX_LEANCTX_COMMAND": self.odd_override()}
        code, result = self.js("verify", env=env)
        self.assertIn(self.WARNING, self.check(result, "manifest")["message"])
        code, out, err = self.cli("verify", env=env)
        self.assertIn(self.WARNING, out)
        code, out, err = self.cli("doctor", env=env)
        self.assertIn(self.WARNING, out)

    @needs_toml
    def test_verify_keeps_the_override_warning_when_the_manifest_is_invalid(self):
        self.full_stack()
        payload = self.jread(self.manifest)
        del payload["tools"]["agentmemory"]["identity"]
        self.put(self.manifest, payload)
        env = {"OPTIMAX_LEANCTX_COMMAND": self.odd_override()}
        code, result = self.js("verify", env=env)
        check = self.check(result, "manifest")
        self.assertEqual(check["status"], "fail")
        self.assertIn("agentmemory identity is missing", check["message"])
        self.assertIn(self.WARNING, check["message"])
        self.assertTrue(any(self.WARNING in w for w in check["detail"]["warnings"]), check)
        code, out, err = self.cli("verify", env=env)
        self.assertIn(self.WARNING, out)


class DriftGuidanceTests(StackCase):
    def test_leanctx_drift_note_recommends_cli_option(self):
        self.fake_tools()
        self.hosts(claude=True, codex=False)
        self.put(self.claude_json, {"mcpServers": {"leanctx": {"command": "custom-command"}}})
        code, out, err = self.cli("wire", "--tools", "leanctx", "--platform", "claude", "--yes")
        text = out + err
        notes = [line for line in text.splitlines() if "left unchanged" in line]
        self.assertTrue(notes, text)
        self.assertIn("--adopt", notes[0])
        self.assertNotIn("adopt=True", text)


class McpEntryOutputRedactionTests(StackCase):
    """F-S4-7 class: no output path prints an MCP entry's env value or a secret-looking argument. Key names stay and each
    env value shows as <redacted>. Each path is checked with a sentinel: a folded Claude entry, a folded Codex table, the
    manifest, the agentmemory .env note, a retired entry, and a drifted entry."""

    SENTINEL = "SENTINEL-VENDOR-5c1e2d"
    ARG_SECRET = "SENTINEL-ARG-9e8f10"
    ARG_SECRET_2 = "SENTINEL-ARG-4b7a63"

    def outputs(self, platform):
        text = []
        for command in (("plan",), ("plan", "--json"), ("wire", "--dry-run", "--yes")):
            code, out, err = self.cli(command[0], "--tools", "all", "--platform", platform, *command[1:])
            self.assertIn(code, (0, 1), (command, out, err))
            text.append(out + err)
        return "\n".join(text)

    @needs_toml
    def test_claude_json_update_hides_the_env_value_of_a_line_that_changes(self):
        self.full_stack()
        self.wire_all()
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"]["env"]["VENDOR_ORG"] = self.SENTINEL
        self.put(self.claude_json, claude)
        payload = self.jread(self.manifest)
        payload["tools"]["agentmemory"]["env"]["AGENTMEMORY_INJECT"] = "true"
        self.put(self.manifest, payload)
        text = self.outputs("claude")
        self.assertIn("update mcpServers.agentmemory", text)  # the entry is rewritten and its VENDOR_ORG line changes
        self.assertIn("VENDOR_ORG", text)
        self.assertIn("<redacted>", text)
        self.assertNotIn(self.SENTINEL, text)

    def test_claude_json_fold_hides_the_secret_options_of_the_folded_alias(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"lean-ctx-standalone": {
            "command": "lean-ctx", "args": ["mcp", "--api-key", self.ARG_SECRET], "env": {"LEAN_CTX_ORG": "1"}}}
        self.put(self.claude_json, claude)
        text = self.outputs("claude")
        self.assertIn("fold duplicate mcpServers.lean-ctx-standalone", text)
        self.assertIn("--api-key", text)
        self.assertNotIn(self.ARG_SECRET, text)

    @needs_toml
    def test_codex_toml_retired_table_hides_its_env_values_and_secret_options(self):
        self.legacy_stack()
        self.put(self.codex_toml, '[mcp_servers.context-mode]\ncommand = "/usr/local/bin/node"\n'
                                  'args = ["server", "--token", "%s", "--api-key=%s"]\n\n'
                                  '[mcp_servers.context-mode.env]\nCM_ORG = "%s"\n'
                 % (self.ARG_SECRET, self.ARG_SECRET_2, self.SENTINEL))
        code, out, err = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "codex", "--dry-run")
        text = out + err
        self.assertIn("CM_ORG", text)
        self.assertIn("<redacted>", text)
        for secret in (self.SENTINEL, self.ARG_SECRET, self.ARG_SECRET_2):
            self.assertNotIn(secret, text)

    def test_the_retired_group_of_a_migrated_legacy_manifest_is_redacted_in_wire_and_plan_json(self):
        # P4a-C2R1-01: the legacy manifest's retired context_mode env and --token args reach the manifest diff
        MigrationTests.put_legacy(self)
        legacy = self.jread(self.legacy_manifest)
        legacy["tools"]["context_mode"]["env"] = {"CM_ORG": self.SENTINEL}
        legacy["tools"]["context_mode"]["args"] = ["server", "--token", self.ARG_SECRET, "--api-key=" + self.ARG_SECRET_2]
        self.put(self.legacy_manifest, legacy)
        for argv in (("wire", "--tools", "graphify", "--platform", "claude", "--dry-run", "--json"),
                     ("plan", "--tools", "graphify", "--platform", "claude", "--json"),
                     ("wire", "--tools", "graphify", "--platform", "claude", "--dry-run", "--yes")):
            code, out, err = self.cli(*argv)
            if "--json" in argv:
                self.assertIn("CM_ORG", out + err, argv)  # the retired entry is shown, with its key names kept
            for secret in (self.SENTINEL, self.ARG_SECRET, self.ARG_SECRET_2):
                self.assertNotIn(secret, out + err, argv)

    @needs_toml
    def test_an_env_only_change_of_a_managed_entry_is_listed_by_key_under_adopt_and_in_the_drift_text(self):
        # P4a-C2R1-02: the redacted before and after were identical, so the diff was empty and --yes --adopt applied it unseen
        self.full_stack()
        self.wire_all()
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = self.SENTINEL
        self.put(self.claude_json, claude)
        code, result = self.js("wire", "--tools", "all", "--platform", "claude", "--adopt", "--dry-run")
        item = [i for i in result["items"] if i["path"] == str(self.claude_json)][0]
        self.assertIn("AGENTMEMORY_URL", item["diff"], item)
        self.assertIn("changed", item["diff"])
        self.assertIn("<redacted>", item["diff"])
        self.assertNotIn(self.SENTINEL, json.dumps(result))
        code, result = self.js("wire", "--tools", "all", "--platform", "claude", "--dry-run")
        drift = [i["description"] for i in result["items"] if i["kind"] == "drift"]
        self.assertTrue(any("AGENTMEMORY_URL" in d and "hidden values differ" in d for d in drift), drift)
        self.assertNotIn(self.SENTINEL, json.dumps(result))

    def test_manifest_diff_redacts_the_tool_env_values(self):
        self.full_stack()
        payload = self.jread(self.manifest)
        payload["tools"]["agentmemory"]["env"] = {"VENDOR_ORG": self.SENTINEL}
        self.put(self.manifest, payload)
        text = self.outputs("claude")
        self.assertIn("Optimax context-stack manifest", text)
        self.assertNotIn(self.SENTINEL, text)

    def test_env_file_note_shows_the_key_names_not_the_values(self):
        self.full_stack()
        self.put(self.home / ".agentmemory" / ".env",
                 "# === other tool managed block ===\nAGENTMEMORY_INJECT_CONTEXT=%s\n"
                 "# === end other tool managed block ===\n" % self.SENTINEL)
        text = self.outputs("claude")
        self.assertIn("differing values", text)
        self.assertIn("AGENTMEMORY_INJECT_CONTEXT", text)
        self.assertNotIn(self.SENTINEL, text)

    @needs_toml
    def test_retired_entry_diff_redacts_env_values_and_secret_options(self):
        self.legacy_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["user-context-mode"] = {
            "command": "context-mode", "args": ["server", "--token", self.ARG_SECRET, "--api-key=" + self.ARG_SECRET_2],
            "env": {"CM_ORG": self.SENTINEL}}
        self.put(self.claude_json, claude)
        code, out, err = self.cli("retire", "--tools", "rtk,context_mode", "--platform", "claude", "--dry-run")
        text = out + err
        self.assertIn("CM_ORG", text)
        self.assertIn("<redacted>", text)
        for secret in (self.SENTINEL, self.ARG_SECRET, self.ARG_SECRET_2):
            self.assertNotIn(secret, text)

    def assert_escaped_retire_preview(self, platform, path, config):
        self.hosts()
        self.put(path, config % self.SENTINEL)
        for renderer in ((), ("--json",)):
            with self.subTest(renderer=renderer):
                code, out, err = self.cli("retire", "--tools", "context_mode", "--platform", platform,
                                          "--dry-run", *renderer)
                self.assertEqual(code, 0, out + err)
                self.assertIn("context-mode", out)
                self.assertNotIn(self.SENTINEL, out + err)
                self.assertTrue("diff withheld" in out or ("ORG" in out and "<redacted>" in out), out)

    def assert_retire_masks_encoded_query_names(self):
        self.hosts(codex=False)
        name = "%74%6f%6b%65%6e"
        url = "https://example.invalid/mcp?" + name + "="
        self.put(self.claude_json, {"mcpServers": {
            "context-mode": {"type": "http", "url": url + self.SENTINEL + "&mode=visible"},
            "command-context-mode": {"command": "context-mode", "args": ["--endpoint=" + url + self.ARG_SECRET]},
        }})
        for renderer in ((), ("--json",)):
            with self.subTest(renderer=renderer):
                code, out, err = self.cli("retire", "--tools", "context_mode", "--platform", "claude",
                                          "--dry-run", *renderer)
                self.assertEqual(code, 0, out + err)
                self.assertIn(url + "<redacted>&mode=visible", out)
                self.assertIn("--endpoint=" + url + "<redacted>", out)
                self.assertNotIn(self.SENTINEL, out + err)
                self.assertNotIn(self.ARG_SECRET, out + err)

    def test_escaped_claude_mcp_key_hides_env_in_retire_preview(self):
        self.assert_escaped_retire_preview("claude", self.claude_json,
            r'{"mcp\u0053ervers":{"context-mode":{"command":"context-mode","env":{"ORG":"%s"}}},'
            r'"theme":"visible-control"}')
        self.assert_retire_masks_encoded_query_names()

    @needs_toml
    def test_escaped_codex_mcp_key_hides_env_in_retire_preview(self):
        self.assert_escaped_retire_preview("codex", self.codex_toml,
            r'["mcp_\u0073ervers".context-mode.env]' + '\nORG = "%s"\n')

    def test_non_mcp_settings_remain_visible_in_diffs(self):
        diff = stack.unified('{"theme": "before"}', '{"theme": "visible-control"}', self.settings)
        self.assertIn("visible-control", diff)

    def test_pair_options_mask_url_credentials_in_preview_and_drift(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        url = "https://user:FAKE_PASSWORD@example.invalid/?token=FAKE_QUERY&mode=visible-control"
        for args in (["--env", "BASE_URL=" + url], ["--env=BASE_URL=" + url]):
            self.put(self.claude_json, {"mcpServers": {"graphify": {"command": "graphify-mcp", "args": args}}})
            for adopt in ((), ("--adopt",)):
                for renderer in ((), ("--json",)):
                    with self.subTest(inline=len(args) == 1, diff=bool(adopt), renderer=renderer):
                        _, out, err = self.cli("wire", "--tools", "graphify", "--platform", "claude", "--dry-run",
                                               *adopt, *renderer)
                        self.assertIn("BASE_URL=", out)
                        self.assertIn("mode=visible-control", out)
                        self.assertNotIn("FAKE_PASSWORD", out + err)
                        self.assertNotIn("FAKE_QUERY", out + err)

    def test_drifted_entry_is_reported_with_its_env_values_redacted(self):
        self.full_stack()
        claude = self.jread(self.claude_json)
        claude["mcpServers"] = {"agentmemory": {"command": "agentmemory", "args": ["mcp"],
                                                "env": {"VENDOR_ORG": self.SENTINEL}}}
        self.put(self.claude_json, claude)
        text = self.outputs("claude")
        self.assertIn("drift: claude MCP entry 'agentmemory'", text)
        self.assertNotIn(self.SENTINEL, text)

    @needs_toml
    def test_a_hiding_flag_value_in_a_claude_mcp_entry_shows_as_redacted(self):
        # the lean-ctx check names the hiding flag (its name stays), but the flag's value is an env value and is not printed
        self.full_stack()
        self.wire_all()
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["leanctx"]["env"] = {"LEANCTX_DISABLE_FTS": self.SENTINEL}
        self.put(self.claude_json, claude)
        code, result = self.js("verify")
        check = self.check(result, "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        self.assertIn("LEANCTX_DISABLE_FTS=<redacted>", check["message"])
        self.assertNotIn(self.SENTINEL, json.dumps(result))
        code, out, err = self.cli("verify")
        self.assertIn("LEANCTX_DISABLE_FTS=<redacted>", out)
        self.assertNotIn(self.SENTINEL, out + err)

    @needs_toml
    def test_a_hiding_flag_value_in_a_codex_server_shows_as_redacted(self):
        self.full_stack()
        self.wire_all()
        text = self.codex_toml.read_text()
        self.codex_toml.write_text(stack_toml.set_server(text, "leanctx", {"env": {"LEANCTX_DISABLE_FTS": self.SENTINEL}}))
        code, result = self.js("verify")
        check = self.check(result, "leanctx-hidden-tools")
        self.assertEqual(check["status"], "warn")
        self.assertIn("LEANCTX_DISABLE_FTS=<redacted>", check["message"])
        self.assertNotIn(self.SENTINEL, json.dumps(result))
        code, out, err = self.cli("verify")
        self.assertIn("LEANCTX_DISABLE_FTS=<redacted>", out)
        self.assertNotIn(self.SENTINEL, out + err)


@needs_toml
class BatchFiveWireTests(StackCase):
    """P4a-C3R1-02 (dry-run result matches the real run), P4a-C3R1-03 (a refused project is an error when the opt-in
    was given or granted)."""

    def drift_graphify(self):
        self.full_stack()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["graphify"] = {"command": "/custom/graphify-mcp", "args": []}
        self.put(self.claude_json, claude)

    def test_p4a_c3r1_02_a_dry_run_with_a_drifted_entry_fails_like_the_real_run(self):
        self.drift_graphify()
        before = self.snapshot()
        code, dry = self.js("wire", "--tools", "all", "--platform", "claude", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(code, 1, dry)
        self.assertFalse(dry["ok"])
        self.assertTrue(any("graphify" in d for d in dry["drift"]), dry.get("drift"))
        code, real = self.js("wire", "--tools", "all", "--platform", "claude", "--yes")
        self.assertEqual(code, 1, real)
        self.assertEqual(dry["ok"], real["ok"])
        self.assertEqual(dry["drift"], real["drift"])

    def test_p4a_c3r1_02_a_dry_run_repair_with_a_drifted_entry_fails_like_the_real_run(self):
        self.drift_graphify()
        code, dry = self.js("repair", "--tools", "all", "--platform", "claude", "--dry-run")
        self.assertEqual(code, 1, dry)
        self.assertFalse(dry["ok"])
        self.assertTrue(any("graphify" in d for d in dry["drift"]), dry.get("drift"))

    def test_p4a_c3r1_02_a_dry_run_with_adopt_has_no_drift_and_succeeds(self):
        self.drift_graphify()
        code, dry = self.js("wire", "--tools", "all", "--platform", "claude", "--adopt", "--dry-run")
        self.assertEqual(code, 0, dry)
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["drift"], [])

    def test_p4a_c3r1_04_two_base_writes_to_one_file_are_shown_as_one_merged_item(self):
        self.full_stack()
        original = stack.plan_hosts
        target = str(self.claude_json)

        def doubled(c, view, w, flags):
            changes = list(original(c, view, w, flags))
            first = [ch for ch in changes if ch.kind == "write" and str(ch.path) == target and ch.changes_file][0]
            changes.append(stack.hosts_mod.Change(first.path, "second edit of the same file", first.after,
                                                  first.after.replace('"numStartups": 3', '"numStartups": 4'),
                                                  host="claude"))
            return changes

        with mock.patch.object(stack, "plan_hosts", doubled):
            code, result = self.js("wire", "--tools", "graphify", "--platform", "claude", "--dry-run")
        items = [i for i in result["items"] if i["kind"] == "file" and i["path"] == target]
        self.assertEqual(len(items), 1, items)
        self.assertIn('"numStartups": 4', items[0]["diff"])  # the later write is not dropped
        self.assertIn("graphify", items[0]["diff"])
        self.assertIn("second edit of the same file", items[0]["description"])

    def repo(self, name, git=True):
        path = self.base / name
        path.mkdir(parents=True)
        if git:
            (path / ".git").mkdir()
        return path

    def wire_project(self, project, *extra):
        return self.js("wire", "--tools", "agentmemory,graphify", "--yes", "--platform", "claude",
                       "--project", str(project), *extra)

    def test_invalid_project_opt_in_fails_even_when_no_tool_is_installed(self):
        for project, reason in ((self.home, "home directory"),
                                (self.repo("plain", git=False), "not a git repository")):
            with self.subTest(project=project):
                args = ("wire", "--tools", "agentmemory", "--platform", "claude",
                        "--project", str(project), "--opt-in", "project_files")
                for approval in ("--dry-run", "--yes"):
                    code, result = self.js(*args, approval)
                    self.assertEqual(code, 1, result)
                    self.assertTrue(any(reason in error for error in result["errors"]), result)
                    self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))

    def test_p4a_c3r1_03_a_fresh_opt_in_for_a_directory_without_git_is_an_error(self):
        self.full_stack()
        plain = self.repo("plain", git=False)
        code, result = self.wire_project(plain, "--opt-in", "project_files")
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertTrue(any("not a git repository" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result["failed_opt_ins"])
        self.assertFalse(stack.si.opted_in("project_files", self.home, self.env))
        self.assertFalse((plain / ".gitignore").exists())

    def test_p4a_c3r1_03_a_fresh_opt_in_for_the_home_directory_is_an_error(self):
        self.full_stack()
        (self.home / ".git").mkdir()
        code, result = self.wire_project(self.home, "--opt-in", "project_files")
        self.assertEqual(code, 1, result)
        self.assertTrue(any("home directory" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result["failed_opt_ins"])

    def test_p4a_c3r1_03_an_earlier_grant_whose_root_lost_its_git_directory_fails_and_is_reported(self):
        self.full_stack()
        one = self.repo("one")
        self.assertEqual(self.wire_project(one, "--opt-in", "project_files")[0], 0)
        (one / ".git").rmdir()
        code, result = self.wire_project(one)
        self.assertEqual(code, 1, result)
        self.assertFalse(result["ok"])
        self.assertTrue(any("not a git repository" in e for e in result["errors"]), result["errors"])
        self.assertIn("project_files", result["failed_opt_ins"])
        # the earlier grant is not withdrawn by this run (it was not recorded by it); fixing the root makes it work again
        self.assertTrue(stack.si.opted_in_for(one, self.home, self.env))
        (one / ".git").mkdir()
        code, result = self.wire_project(one)
        self.assertEqual(code, 0, result)

    def test_p4a_c3r1_03_a_project_that_is_not_granted_or_given_is_still_only_a_note(self):
        self.full_stack()
        plain = self.repo("plain", git=False)
        code, result = self.wire_project(plain)
        self.assertEqual(code, 0, result)
        self.assertTrue(any("not a git repository" in n for n in result["notes"]), result["notes"])
        self.assertNotIn("project_files", result["failed_opt_ins"])


class DiffRedactionUnitTests(unittest.TestCase):
    SENTINEL = "SENTINEL-UNIT-3d7a"

    def test_systemd_stop_commands_hide_tokens_on_both_sides_and_continuations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.service"
            for directive in ("ExecStop", "ExecStopPost"):
                for continuation in (False, True):
                    old = "%s=/bin/old --token %s\n" % (directive, self.SENTINEL)
                    new = "%s=/bin/new --token %s-new\n" % (directive, self.SENTINEL)
                    if continuation:
                        old = old.replace("--token ", "--token \\\n  ")
                    path.write_text(old, encoding="utf-8")
                    diff = stack.service_file_diff(str(path), new)
                    self.assertNotIn(self.SENTINEL, diff)

    def test_json_env_values_are_hidden_and_key_names_kept(self):
        before = json.dumps({"mcpServers": {"a": {"command": "x", "env": {"ORG": self.SENTINEL}}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"a": {"command": "y", "env": {"ORG": self.SENTINEL, "NEW": "1"}}}},
                           indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn('"ORG": "<redacted>"', diff)
        self.assertIn('"NEW": "<redacted>"', diff)

    def test_json_secret_looking_options_keep_the_option_and_hide_the_value(self):
        before = json.dumps({"mcpServers": {"a": {"command": "x", "args": ["mcp"]}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"a": {"command": "x", "args": ["mcp", "--token", self.SENTINEL,
                                                                          "--api-key=" + self.SENTINEL]}}},
                           indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("--token", diff)
        self.assertIn("--api-key=<redacted>", diff)

    def test_json_header_env_and_url_query_secrets_in_args_are_hidden(self):
        # P4b-C2R1-01: secrets that are not shaped like "--option value"
        before = json.dumps({"mcpServers": {"a": {"command": "x", "args": ["mcp"]}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"a": {"command": "x", "args": [
            "mcp", "--header", "Authorization: Bearer " + self.SENTINEL, "-H", "X-Api-Key: " + self.SENTINEL,
            "-e", "API_KEY=" + self.SENTINEL, "https://h.example/mcp?token=" + self.SENTINEL + "&mode=ro"]}}}, indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        for kept in ("--header", "Authorization", "API_KEY", "mode=ro", "<redacted>"):
            self.assertIn(kept, diff)

    def test_json_http_headers_tables_are_hidden_too(self):
        # P4a-C2R1-08: the JSON redaction uses the same table list as the drift text (env, headers, http_headers)
        before = json.dumps({"mcpServers": {"h": {"url": "https://x.example/mcp", "http_headers": {"X-Vendor": self.SENTINEL}}}},
                            indent=2) + "\n"
        after = before.replace(self.SENTINEL, self.SENTINEL + "-NEW")
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn('"X-Vendor": "<redacted>"', diff)

    def test_p4b_c3r1_01_json_url_password_and_query_secrets_are_hidden(self):
        before = json.dumps({"mcpServers": {"h": {"type": "http", "url": "https://h.example/mcp"}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"h": {"type": "http", "url": "https://u:%s@h.example/mcp?token=%s&mode=ro" % (
            self.SENTINEL, self.SENTINEL)}}}, indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        for kept in ("h.example", "mode=ro", "<redacted>"):
            self.assertIn(kept, diff)

    @needs_toml
    def test_p4b_c3r1_01_toml_url_secrets_are_hidden(self):
        before = '[mcp_servers.h]\nurl = "https://h.example/mcp"\n'
        after = '[mcp_servers.h]\nurl = "https://u:%s@h.example/mcp?token=%s&mode=ro"\n' % (self.SENTINEL, self.SENTINEL)
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("mode=ro", diff)

    def test_p4b_c3r1_02_cookie_bearer_pat_jwt_sig_in_args_are_hidden(self):
        before = json.dumps({"mcpServers": {"a": {"command": "x", "args": ["mcp"]}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"a": {"command": "x", "args": [
            "mcp", "--header", "Cookie: sid=" + self.SENTINEL, "--cookie", self.SENTINEL, "--bearer", self.SENTINEL,
            "--pat", self.SENTINEL, "--jwt", self.SENTINEL, "https://h.example/mcp?sig=" + self.SENTINEL]}}}, indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)

    def test_p4a_c3r1_01_an_inline_env_object_still_lists_the_changed_key(self):
        # the host file keeps an inline object, so the redacted view is laid out differently and lines cannot be paired
        before = '{\n  "mcpServers": {\n    "a": {"command": "x", "env": {"K": "%s", "J": "1"}}\n  }\n}\n' % self.SENTINEL
        after = before.replace(self.SENTINEL, self.SENTINEL + "-NEW")
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertNotEqual(diff.strip(), "")
        self.assertIn("env K", diff)
        self.assertIn("(value changed)", diff)
        self.assertNotIn("env J", diff)
        self.assertEqual(diff.count("(value changed)"), 1)

    def test_p4a_c3r1_01_inline_headers_and_args_and_url_changes_are_listed_too(self):
        before = ('{\n  "mcpServers": {\n    "h": {"url": "https://h.example/mcp?token=%s", "headers": {"X-Org": "%s"}},\n'
                  '    "s": {"command": "x", "args": ["mcp", "--token", "%s"]}\n  }\n}\n'
                  % (self.SENTINEL, self.SENTINEL, self.SENTINEL))
        after = before.replace(self.SENTINEL, self.SENTINEL + "-NEW")
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        for what in ("h: url", "h: headers X-Org", "s: args"):
            self.assertIn(what, diff)
        self.assertEqual(diff.count("(value changed)"), 3)

    def test_p4a_c3r1_01_the_normal_layout_is_still_marked_in_place_once(self):
        before = json.dumps({"mcpServers": {"a": {"command": "x", "env": {"K": self.SENTINEL}}}}, indent=2) + "\n"
        after = before.replace(self.SENTINEL, self.SENTINEL + "-NEW")
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertIn('"K": "<redacted>"  (value changed)', diff)
        self.assertEqual(diff.count("(value changed)"), 1)

    def test_manifest_tool_args_are_masked_too(self):
        before = json.dumps({"schema": rt.MANIFEST_SCHEMA, "tools": {}}, indent=2) + "\n"
        after = json.dumps({"schema": rt.MANIFEST_SCHEMA, "tools": {"leanctx": {
            "args": ["mcp", "--token", self.SENTINEL]}}}, indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.optimax/stack/manifest.json"))
        self.assertNotIn(self.SENTINEL, diff)

    @needs_toml
    def test_toml_env_values_are_hidden(self):
        before = '[mcp_servers.a]\ncommand = "x"\n\n[mcp_servers.a.env]\nORG = "%s"\n' % self.SENTINEL
        after = '[mcp_servers.a]\ncommand = "y"\n\n[mcp_servers.a.env]\nORG = "%s"\nNEW = "1"\n' % self.SENTINEL
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn('NEW = "<redacted>"', diff)

    @needs_toml
    def test_an_inline_env_table_that_cannot_be_redacted_withholds_the_diff(self):
        before = '[mcp_servers.a]\ncommand = "x"\nenv = { ORG = "%s" }\n' % self.SENTINEL
        after = '[mcp_servers.a]\ncommand = "x"\nenv = { ORG = "%s", NEW = "1" }\n' % self.SENTINEL
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("withheld", diff)

    def test_an_unparseable_json_host_file_withholds_the_diff(self):
        before = '{"mcpServers": {"a": {"env": {"ORG": "%s"}}' % self.SENTINEL
        after = before.replace('"ORG"', '"ORG2"')
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("withheld", diff)

    def test_json_http_headers_are_hidden_like_env_values(self):
        # the header name is not secret-looking, so only the redaction of header values can hide the sentinel
        before = json.dumps({"mcpServers": {"h": {"type": "http", "url": "https://x.example/mcp",
                                                  "headers": {"X-Vendor": self.SENTINEL}}}}, indent=2) + "\n"
        after = json.dumps({"mcpServers": {"h": {"type": "http", "url": "https://x.example/mcp",
                                                 "headers": {"X-Vendor": self.SENTINEL, "X-Team": "ops"}}}},
                           indent=2) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn('"X-Vendor": "<redacted>"', diff)
        self.assertIn('"X-Team": "<redacted>"', diff)

    @needs_toml
    def test_a_codex_server_table_other_than_env_withholds_the_diff(self):
        # the TOML editor cannot redact http_headers (or any other server table), so the diff is withheld
        before = ('[mcp_servers.h]\nurl = "https://x.example/mcp"\n\n'
                  '[mcp_servers.h.http_headers]\nX-Vendor = "%s"\n' % self.SENTINEL)
        after = before.replace("https://x.example/mcp", "https://y.example/mcp").replace(self.SENTINEL, "ROTATED-7731")
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("withheld", diff)

    @needs_toml
    def test_a_codex_server_array_of_tables_withholds_the_diff(self):
        before = '[mcp_servers.h]\ncommand = "x"\n\n[[mcp_servers.h.extra]]\nname = "one"\n'
        after = before.replace('command = "x"', 'command = "y"') + 'value = "%s"\n' % self.SENTINEL
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("withheld", diff)

    @needs_toml
    def test_a_codex_server_env_that_is_not_a_table_withholds_the_diff(self):
        before = '[mcp_servers.a]\ncommand = "x"\nenv = ["ORG=%s"]\n' % self.SENTINEL
        after = '[mcp_servers.a]\ncommand = "x"\nenv = ["ORG=%s", "NEW=1"]\n' % self.SENTINEL
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn("withheld", diff)

    def test_a_hidden_value_that_changes_is_listed_by_key_and_marked_changed_with_other_changes_present(self):
        def doc(command, org, token):
            return json.dumps({"mcpServers": {"a": {"command": command, "args": ["--token", token],
                                                    "env": {"ORG": org, "SAME": "s"}}}}, indent=2) + "\n"
        diff = stack.unified(doc("x", self.SENTINEL, "T1"), doc("y", self.SENTINEL + "2", "T2"), Path("/home/u/.claude.json"))
        for secret in (self.SENTINEL, "T1", "T2"):
            self.assertNotIn(secret, diff)
        self.assertIn('+        "ORG": "<redacted>",  (value changed)', diff)
        self.assertIn('+        "<redacted>"  (value changed)', diff)  # the --token value
        self.assertNotIn("SAME", diff)  # an unchanged neighbour is not shown
        self.assertIn('+      "command": "y",', diff)

    @needs_toml
    def test_a_hidden_toml_env_value_that_changes_is_listed_by_key(self):
        before = '[mcp_servers.a]\ncommand = "x"\n\n[mcp_servers.a.env]\nORG = "%s"\nSAME = "s"\n' % self.SENTINEL
        after = before.replace(self.SENTINEL, self.SENTINEL + "2")
        diff = stack.unified(before, after, Path("/home/u/.codex/config.toml"))
        self.assertNotIn(self.SENTINEL, diff)
        self.assertIn('+ORG = "<redacted>"  (value changed)', diff)
        self.assertNotIn("SAME", diff)

    def test_diff_fixture_with_windows_path_spelling(self):
        from pathlib import PureWindowsPath
        case = DiffRedactionUnitTests('test_a_file_without_server_entries_is_diffed_as_before')
        result = unittest.TestResult()
        with mock.patch.dict(case.test_a_file_without_server_entries_is_diffed_as_before.__globals__, {'Path': PureWindowsPath}):
            case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)

    def test_a_compact_json_change_after_a_secret_query_value_is_shown(self):
        # r2em/F-C2-2: masking the whole compact one-line diff line must stop the secret
        # query value at the end of its JSON string, so a later change stays visible.
        secret = "oldsecret-token-value"
        before = json.dumps({"mcpServers": {"s": {"url": "https://h/x?token=" + secret,
                                                   "command": "oldcmd"}}}, separators=(",", ":")) + "\n"
        after = before.replace('"command":"oldcmd"', '"command":"newcmd"')
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(secret, diff)
        self.assertIn('"command":"oldcmd"', diff)
        self.assertIn('"command":"newcmd"', diff)
        self.assertIn("token=<redacted>", diff)

    def test_a_secret_query_value_with_an_apostrophe_stays_hidden_in_full(self):
        # An apostrophe is legal unencoded in a URL query, so it must not end the hidden
        # value: only the JSON/TOML double quote that closes the string may.
        tail = "cdS3cretTail"
        before = json.dumps({"mcpServers": {"s": {"url": "https://h/x?token=ab'" + tail + "&m=1"}}},
                            separators=(",", ":")) + "\n"
        after = before.replace("&m=1", "&m=2")
        diff = stack.unified(before, after, Path("/home/u/.claude.json"))
        self.assertNotIn(tail, diff)
        self.assertIn("token=<redacted>", diff)

    def test_a_compact_one_line_json_diff_hides_url_passwords(self):
        db_password = "Sup3rS3cret"
        proxy_password = "Pr0xyPw"
        base = {"env": {"DATABASE_URL": "postgres://app:%s@db.internal/prod" % db_password,
                        "HTTPS_PROXY": "http://bob:%s@proxy:8080" % proxy_password}}
        before_obj = dict(base)
        before_obj["hooks"] = {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "lean-ctx hook rewrite"}]}]}
        before = json.dumps(before_obj, separators=(",", ":")) + "\n"
        after = json.dumps(base, separators=(",", ":")) + "\n"
        diff = stack.unified(before, after, Path("/home/u/.claude/settings.json"))
        self.assertNotIn(db_password, diff)
        self.assertNotIn(proxy_password, diff)
        self.assertIn("<redacted>", diff)
        self.assertIn("db.internal", diff)
        self.assertIn("proxy:8080", diff)

    def test_content_lines_that_look_like_diff_headers_have_their_secrets_masked(self):
        # r2sl/F-C2-3: a removed line whose text starts with "--" shows in a diff as "--- ...", and an
        # added line whose text starts with "++" as "+++ ..."; neither is a file header, so a URL
        # password (or a secret assignment) on it must be masked while the host stays visible.
        secret = "synthetic"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            env_file = home / ".agentmemory" / ".env"
            env_file.parent.mkdir(parents=True)
            before = ("# === optimax context-stack managed block ===\n"
                      "-- https://u:%s@host/x\n"
                      "# === end optimax context-stack managed block ===\n" % secret)
            env_file.write_text(before)
            ctx = stack.si.Context(home=home, env={}, platform="linux", machine="x86_64")
            plan = stack.si.plan_agentmemory_env(ctx)
            self.assertEqual(plan["action"], "replace", plan)
            removed_diff = stack.unified(before, plan["text"], plan["path"])
        self.assertNotIn(secret, removed_diff)
        self.assertIn("https://u:<redacted>@host/x", removed_diff)
        header_lines = removed_diff.splitlines()[:2]
        self.assertTrue(header_lines[0].startswith("--- a/"), removed_diff)
        self.assertTrue(header_lines[1].startswith("+++ b/"), removed_diff)

        added_diff = stack.unified("A=1\n", "A=1\n++ https://u:%s@host/x\n" % secret,
                                   Path("/home/u/.agentmemory/.env"))
        self.assertNotIn(secret, added_diff)
        self.assertIn("https://u:<redacted>@host/x", added_diff)

        assignment_diff = stack.unified("--TOKEN=%s\n" % secret, "B=2\n",
                                        Path("/home/u/.agentmemory/.env"))
        self.assertNotIn(secret, assignment_diff)
        self.assertIn("TOKEN=***", assignment_diff)

    def test_a_file_without_server_entries_is_diffed_as_before(self):
        path = Path("/home/u/.agentmemory/.env")
        label = str(path).lstrip("/\\")
        self.assertEqual(stack.unified('X=1\n', 'X=2\n', path),
                         "--- a/%s\n+++ b/%s\n@@ -1 +1 @@\n-X=1\n+X=2\n" % (label, label))

    def test_env_managed_block_with_non_utf8_line_encodes_as_strict_utf8_in_diff(self):
        # r2el/F-C2-2: a non-UTF-8 byte inside the .env managed block is read
        # losslessly (surrogateescape); the replaced line must not carry a lone
        # surrogate into the human or --json diff.
        bad = "\udcff"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            env_file = home / ".agentmemory" / ".env"
            env_file.parent.mkdir(parents=True)
            env_file.write_bytes(b"# === optimax context-stack managed block ===\nBAD=\xff\n# === end optimax context-stack managed block ===\n")
            ctx = stack.si.Context(home=home, env={}, platform="linux", machine="x86_64")
            plan = stack.si.plan_agentmemory_env(ctx)
            self.assertEqual(plan["action"], "replace", plan)
            before = stack._read_text_lossless(env_file)
            self.assertIn(bad, before)
            diff = stack.unified(before, plan["text"], plan["path"])
        self.assertNotIn(bad, diff)
        self.assertIn("\\udcff", diff)
        diff.encode("utf-8")
        json.dumps({"diff": diff}, ensure_ascii=False).encode("utf-8")
        json.dumps({"diff": diff}).encode("utf-8")

    def test_gitignore_managed_block_with_non_utf8_line_encodes_as_strict_utf8_in_diff(self):
        # r2exh/F-C2-2: same root via plan_gitignore_block's lossless "before".
        bad = "\udcff"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            project.mkdir()
            (project / ".gitignore").write_bytes(
                b"# === agentmemory managed block ===\nBAD=\xff\n# === end agentmemory managed block ===\n")
            plan = stack.si.plan_gitignore_block(project)
            self.assertEqual(plan["action"], "repair", plan)
            self.assertIn(bad, plan["before"])
            diff = stack.unified(plan["before"], plan["text"], plan["path"])
        self.assertNotIn(bad, diff)
        self.assertIn("\\udcff", diff)
        diff.encode("utf-8")
        json.dumps({"diff": diff}, ensure_ascii=False).encode("utf-8")
        json.dumps({"diff": diff}).encode("utf-8")

    def test_unified_diff_escapes_non_surrogateescape_lone_surrogates_too(self):
        # Advisor S1: every lone surrogate U+D800-U+DFFF, not only \\udc80-\\udcff.
        diff = stack.unified("A=\ud800\n", "A=1\n", Path("/home/u/.agentmemory/.env"))
        self.assertNotIn("\ud800", diff)
        self.assertIn("\\ud800", diff)
        diff.encode("utf-8")


class ChildEnvScratchTests(unittest.TestCase):
    def _controller(self, env):
        ctl = stack.Controller.__new__(stack.Controller)
        ctl.env = env
        return ctl

    def test_scratch_redirects_a_set_claude_config_dir_into_the_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, "real-claude")
            scratch = os.path.join(tmp, "scratch")
            out = self._controller({"CLAUDE_CONFIG_DIR": real}).child_env(scratch=scratch)
            self.assertEqual(out["CLAUDE_CONFIG_DIR"], os.path.join(scratch, ".claude"))

    def test_scratch_sets_claude_config_dir_when_the_parent_has_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            scratch = os.path.join(tmp, "scratch")
            out = self._controller({}).child_env(scratch=scratch)
            self.assertEqual(out["CLAUDE_CONFIG_DIR"], os.path.join(scratch, ".claude"))

    def test_without_scratch_claude_config_dir_is_unchanged(self):
        out = self._controller({"CLAUDE_CONFIG_DIR": "/real"}).child_env()
        self.assertEqual(out["CLAUDE_CONFIG_DIR"], "/real")
        self.assertNotIn("CLAUDE_CONFIG_DIR", self._controller({}).child_env())


class Utf8BomReadTests(unittest.TestCase):
    def test_read_json_and_read_text_ignore_a_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_bytes(b"\xef\xbb\xbf" + b'{"a": 1}\n')
            self.assertEqual(stack.read_json(path), {"a": 1})
            self.assertEqual(stack.read_text(path), '{"a": 1}\n')


if __name__ == "__main__":
    unittest.main()
