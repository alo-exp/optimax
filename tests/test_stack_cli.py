"""Qualification for the context-stack CLI (stack.py): temp HOMEs, fake binaries, fake MCP servers."""
import _bootstrap  # noqa: F401  sets the no-bytecode flags before any skill script loads
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer

from _docs import full_text

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/context-stack/scripts"
sys.path.insert(0, str(SCRIPTS))
import stack
import stack_runtime as rt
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
    serve("graphify", ["query", "path", "explain"])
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
    state = os.path.join(home, ".fake-leanctx-telemetry")
    if args[1:2] == ["off"]:
        open(state, "w").write("disabled")
        print("telemetry disabled")
    elif args[1:2] in ([], ["status"]):
        on = not os.path.exists(state) or open(state).read().strip() != "disabled"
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


def write_exe(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!%s\n%s" % (sys.executable, body), encoding="utf-8")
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
    TEMP_PARENT = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=self.TEMP_PARENT)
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
        self.fake_tools()
        self.hosts()
        self.put(self.settings, {"enabledPlugins": {"some-plugin@market": True}})
        result = self.js("status")[1]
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
    def test_codex_trust_note_says_to_trust_all_six_hooks_at_the_startup_prompt_then_start_a_new_session(self):
        self.wired()
        notes = " ".join(self.js("verify")[1]["notes"])
        for needle in ("Hooks need review", "all six Optimax hooks", "SessionStart", "PreToolUse", "UserPromptSubmit", "Stop",
                       "PostToolUse", "optimax@alo-labs-codex:hooks/hooks.json:post_tool_use:0:0",
                       "SubagentStart", "optimax@alo-labs-codex:hooks/hooks.json:subagent_start:0:0",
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

    @needs_toml
    def test_retired_tools_cannot_be_verified_by_name(self):
        self.wired()
        code, result = self.js("verify", "--tools", "rtk")
        self.assertEqual(code, 2)
        self.assertIn("retire", result["error"])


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

    def test_the_old_context_mode_overlap_names_are_removed_and_user_names_kept(self):
        self.full_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        before = self.js("verify", env=self.EXTRA)[1]
        self.assertEqual(self.check(before, "leanctx-hidden-tools")["status"], "warn")
        code, result = self.wire_all(env=self.EXTRA)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.config()["disabled_tools"],
                         ["ctx_graph", "ctx_knowledge", "ctx_memory", "ctx_session", "ctx_shell", "mine"])
        after = self.js("verify", env=self.EXTRA)[1]
        self.assertEqual(self.check(after, "leanctx-hidden-tools")["status"], "pass")

    def test_the_shrink_is_gated_by_repair_tool_config_and_shown_in_the_plan(self):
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

    def test_retiring_context_mode_lets_the_next_repair_shrink_the_list(self):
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

    def test_hidden_tools_are_expected_and_not_reported_while_context_mode_is_still_registered(self):
        self.legacy_stack()
        self.put(self.leanctx_toml, self.OLD_POLICY)
        check = self.check(self.js("verify", "--platform", "both")[1], "leanctx-hidden-tools")
        self.assertEqual(check["status"], "pass")


class LeanctxTelemetryCliTests(StackCase):
    """LeanCTX ships pseudonymous product telemetry on by default: verify warns, `telemetry_off` is its own opt-in."""

    def telemetry_state(self):
        marker = self.home / ".fake-leanctx-telemetry"
        return marker.read_text() if marker.exists() else "enabled"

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
        (self.home / ".fake-leanctx-telemetry").write_text("disabled")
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

    @needs_toml
    def test_ci_skips_the_command(self):
        self.full_stack()
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", "telemetry_off",
                               env={"CI": "true"})
        self.assertEqual(code, 0, result)
        self.assertEqual(self.telemetry_state(), "enabled")

    def test_plans_disclose_the_telemetry_default(self):
        self.full_stack()
        result = self.js("plan", "--tools", "all")[1]
        self.assertTrue(any("telemetry" in d.lower() and "telemetry_off" in d for d in result["disclosures"]),
                        result["disclosures"])


class LeanctxExecuteLanguagesCliTests(StackCase):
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

    def test_repair_needs_yes_and_consent(self):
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
        code, result = self.js("repair", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.js("verify")[0], 0)
        self.assertTrue(result["verify"]["ok"])

    @needs_toml
    def test_repair_without_standing_opt_ins_leaves_gated_problems(self):
        self.full_stack()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        code, result = self.js("repair", "--yes")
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
        self.assertEqual(self.js("repair", "--yes")[1]["tools"], ["graphify", "agentmemory", "leanctx"])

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
        code, result = self.js("wire", "--yes", "--platform", "both")  # no --tools: act on consented tools
        self.assertEqual((code, result["tools"]), (0, ["graphify", "agentmemory", "leanctx"]), result)
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        self.assertNotIn("context-mode", self.jread(self.claude_json)["mcpServers"])
        code, result = self.js("repair", "--yes", "--platform", "both")
        self.assertEqual((code, result["tools"]), (0, ["graphify", "agentmemory", "leanctx"]), result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify", "agentmemory", "leanctx"})
        self.assertNotIn("rtk hook", self.settings.read_text() + self.codex_hooks.read_text())
        code, result = self.js("update", "--yes")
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
        self.js("repair", "--yes", "--platform", "both")  # its verify may fail on the half-wired fixture; it must not re-wire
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
        self.assertTrue(stack.si.opted_in("disable_cm_plugin", self.home, self.env))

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


class UpdaterGuardTests(StackCase):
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

    def test_no_rewire_without_wire_consent(self):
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
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertIn("Python 3.11", result["error"])
        self.assertEqual(result["requires"], "python>=3.11")
        self.assertIn(result["rerun"], result["error"])
        argv = shlex.split(result["rerun"])
        self.assertEqual(argv[1], "-I")
        self.assertTrue(argv[2].endswith("stack.py"))
        self.assertEqual(argv[3:], ["--home", str(self.home), "wire", "--tools", "all", "--yes", "--platform", "both",
                                    "--json"])

    def test_the_rerun_prefers_python313_then_312_then_311_found_on_path(self):
        self.codex_stack()
        self.fake_python("python3.11", "python3.12")
        result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
        self.assertEqual(shlex.split(result["rerun"])[0], str(self.bin / "python3.12"))
        self.fake_python("python3.13")
        result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
        self.assertEqual(shlex.split(result["rerun"])[0], str(self.bin / "python3.13"))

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
        result = self.js("wire", "--tools", "all", "--yes", "--platform", "both")[1]
        self.assertEqual(shlex.split(result["rerun"])[0], "python3.11")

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
        before = self.leanctx_toml.read_bytes()
        code, out, _ = self.cli("wire", "--tools", "leanctx", "--yes", "--platform", "claude", "--opt-out", self.GATE)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.leanctx_toml.read_bytes(), before)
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

    def test_opting_out_is_documented_in_the_help_and_the_skill(self):
        self.assertIn("--opt-out", stack.build_parser().format_help())
        skill = full_text(SCRIPTS.parent / "SKILL.md")
        self.assertIn("--opt-out", skill)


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
        self.assertEqual(shlex.split(stack.toml_rerun_command(c))[0], "python3.11")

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
    def test_a_non_utf8_symlinked_claude_md_is_restored_byte_for_byte(self):
        self.full_stack()
        real = self.base / "dotfiles" / "CLAUDE.md"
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

    def test_a_service_that_does_not_come_up_does_not_keep_the_service_opt_in(self):
        self.full_stack()
        write_exe(self.bin / "node", NODE)
        code, result = self.wire("service", overrides=self.service_overrides(healthy=False))
        self.assertEqual(code, 1, result)
        self.assertFalse(stack.si.opted_in("service", self.home, self.env))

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

    def test_a_file_without_server_entries_is_diffed_as_before(self):
        self.assertEqual(stack.unified('X=1\n', 'X=2\n', Path("/home/u/.agentmemory/.env")),
                         "--- a/home/u/.agentmemory/.env\n+++ b/home/u/.agentmemory/.env\n@@ -1 +1 @@\n-X=1\n+X=2\n")


# ===================================================================== CLI surface (0.7.7)
class CliSurfaceTests(StackCase):
    TEMP_PARENT = "/tmp"  # Keep the starting routes short before the cap test lengthens two of them.

    def wire_cli(self, *extra, platform="both", env=None):
        return self.js("wire", "--tools", "all", "--yes", "--platform", platform, "--surface", "cli",
                       "--opt-in", self.OPT_INS, *extra, env=env)

    def lean_cli_binaries(self):
        """The plain CLIs the cli surface routes to (the fake graphify-mcp is the MCP launcher, not the CLI)."""
        for name in ("graphify", "lean-ctx", "agentmemory"):
            self.assertTrue((self.bin / name).exists(), name)

    def mcp_names(self):
        servers = self.jread(self.claude_json).get("mcpServers", {}) if self.claude_json.exists() else {}
        found = {"claude": set(servers)}
        if self.codex_toml.exists() and tomllib:
            found["codex"] = set(tomllib.loads(self.codex_toml.read_text()).get("mcp_servers", {}))
        return found

    # ---- wire --surface
    @needs_toml
    def test_the_default_wire_records_no_surface_keys(self):
        self.full_stack()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertNotIn("surface", manifest)
        self.assertNotIn("cli_routing", manifest)
        self.assertEqual(rt.surface_of(manifest), "mcp")

    @needs_toml
    def test_wire_surface_cli_records_the_surface_and_routing_and_adds_no_mcp_entries(self):
        self.full_stack()
        self.lean_cli_binaries()
        code, result = self.wire_cli()
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertEqual(manifest["surface"], "cli")
        routing = manifest["cli_routing"]
        self.assertTrue(routing.startswith("Optimax context CLIs:"))
        self.assertLessEqual(len(routing), 400)
        self.assertIn(str(self.bin / "graphify"), routing)
        self.assertIn(str(self.bin / "lean-ctx"), routing)
        self.assertIn(str(Path(stack.__file__).resolve()), routing)  # agentmemory recall runs through stack.py
        self.assertEqual(rt.validate(manifest, require_commands=True, env=self.env)["errors"], [])
        self.assertEqual(manifest["schema"], rt.MANIFEST_SCHEMA)
        self.assertEqual(self.mcp_names().get("claude"), set())
        self.assertEqual(self.mcp_names().get("codex", set()), set())
        self.assertFalse((self.home / ".agentmemory-connected-claude-code").exists())  # `connect` registers an MCP server
        self.assertEqual(self.jread(self.claude_json)["numStartups"], 3)
        consent = self.jread(self.consent)
        for tool in rt.ACTIVE_TOOLS:
            self.assertEqual(consent["tools"][tool]["wire"]["decision"], "granted")

    def test_tl1_5_graphify_cli_wires_without_its_mcp_launcher(self):
        self.fake_tools(("graphify",))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify", "--yes", "--platform", "claude")
        code, result = self.js(*args, "--surface", "mcp")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["skipped_tools"], {"graphify": "not installed"})
        self.assertEqual(self.mcp_names()["claude"], set())
        code, result = self.js(*args, "--surface", "cli")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["skipped_tools"], {})
        self.assertIn(str(self.bin / "graphify"), self.jread(self.manifest)["cli_routing"])
        self.assertEqual(self.mcp_names()["claude"], set())

    @needs_toml
    def test_wire_surface_cli_does_not_start_an_mcp_handshake(self):
        self.full_stack()
        self.lean_cli_binaries()
        with mock.patch.object(stack, "probe_mcp", side_effect=AssertionError("no MCP handshake under cli")):
            code, result = self.wire_cli()
        self.assertEqual(code, 0, result)

    @needs_toml
    def test_wire_surface_cli_needs_consent_like_any_wire(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "all", "--platform", "both", "--surface", "cli")
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.manifest.read_text().find('"surface"') >= 0)

    @needs_toml
    def test_wire_surface_cli_dry_run_changes_nothing(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "all", "--platform", "both", "--surface", "cli", "--dry-run")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_wire_surface_mcp_restores_mcp_and_drops_the_routing(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli()[0], 0)
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--surface", "mcp")
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertNotIn("surface", manifest)
        self.assertNotIn("cli_routing", manifest)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify", "agentmemory", "leanctx"})

    @needs_toml
    def test_tl1_4_subset_cannot_drop_other_cli_routes(self):
        self.full_stack()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        self.assertEqual(self.mcp_names(), {"claude": set(), "codex": set()})
        before = self.snapshot()
        for flags in (("--dry-run",), ()):
            with self.subTest(flags=flags):
                code, result = self.js("wire", "--tools", "graphify", "--yes", "--platform", "both",
                                       "--surface", "mcp", *flags)
                self.assertEqual(code, 1, result)
                self.assertTrue(any("agentmemory" in note and "leanctx" in note for note in result["notes"]),
                                result["notes"])
                self.assertEqual(self.snapshot(), before)

    def test_tl1_4_missing_launcher_cannot_drop_a_cli_route(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify,leanctx", "--yes", "--platform", "claude")
        self.assertEqual(self.js(*args, "--surface", "cli", "--remove-mcp")[0], 0)
        (self.bin / "graphify-mcp").unlink()
        before = self.snapshot()
        for env in ({}, {"OPTIMAX_GRAPHIFY_COMMAND": str(self.bin / "graphify")}):
            with self.subTest(env=env):
                code, result = self.js(*args, "--surface", "mcp", env=env)
                self.assertEqual(code, 1, result)
                self.assertTrue(any("graphify" in note for note in result["notes"]), result["notes"])
                self.assertEqual(self.snapshot(), before)

    def test_tl1_4_blocked_host_cannot_drop_cli_routing(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(self.js(*args, "--surface", "cli")[0], 0)
        self.claude_json.write_text("not JSON")
        before = self.snapshot()
        code, result = self.js(*args, "--surface", "mcp")
        self.assertEqual(code, 1, result)
        self.assertTrue(any("graphify" in note for note in result["notes"]), result["notes"])
        self.assertEqual(self.snapshot(), before)

    def test_tl1_4_skipped_host_writes_cannot_drop_cli_routing(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(self.js(*args, "--surface", "cli")[0], 0)
        before = self.snapshot()
        code, result = self.js(*args, "--surface", "mcp", env={"OPTIMAX_STACK_SKIP_HOST": "1"})
        self.assertEqual(code, 1, result)
        self.assertTrue(any("graphify" in note for note in result["notes"]), result["notes"])
        self.assertEqual(self.snapshot(), before)

    def test_tl1_4_failed_host_write_keeps_cli_routing(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify", "--yes", "--platform", "claude")
        self.assertEqual(self.js(*args, "--surface", "cli")[0], 0)
        before = self.manifest.read_bytes()
        applied = stack.hosts_mod.ApplyResult()
        applied.errors.append("fake host write failure")
        with mock.patch.object(stack.hosts_mod, "apply", return_value=applied):
            code, result = self.js(*args, "--surface", "mcp")
        self.assertEqual(code, 1, result)
        self.assertEqual(self.manifest.read_bytes(), before)

    @needs_toml
    def test_tl1_4_unselected_host_cannot_lose_cli_routing(self):
        self.fake_tools(("graphify", "graphify-mcp"))
        self.hosts()
        args = ("wire", "--tools", "graphify", "--yes")
        self.assertEqual(self.js(*args, "--platform", "both", "--surface", "cli")[0], 0)
        before = self.snapshot()
        code, result = self.js(*args, "--platform", "claude", "--surface", "mcp")
        self.assertEqual(code, 1, result)
        self.assertTrue(any("graphify" in note and "codex" in note for note in result["notes"]), result["notes"])
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_bare_wire_keeps_the_recorded_cli_surface(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli()[0], 0)
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertEqual(manifest["surface"], "cli")
        self.assertTrue(manifest["cli_routing"].startswith("Optimax context CLIs:"))
        self.assertEqual(self.mcp_names().get("claude", set()), set())

    @needs_toml
    def test_bare_wire_remove_mcp_is_allowed_on_a_recorded_cli_surface(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli()[0], 0)
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS,
                               "--remove-mcp")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.manifest)["surface"], "cli")

    @needs_toml
    def test_remove_mcp_removes_only_the_entries_optimax_wrote_on_both_hosts(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["mine"] = {"command": "/mine/server"}
        self.put(self.claude_json, claude)
        self.put(self.codex_toml, self.codex_toml.read_text() + '\n[mcp_servers.mine]\ncommand = "/mine/server"\n')
        code, result = self.wire_cli("--remove-mcp")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.mcp_names(), {"claude": {"mine"}, "codex": {"mine"}})
        self.assertEqual(self.jread(self.claude_json)["numStartups"], 3)
        receipts = stack.hosts_mod.load_receipts(self.env, self.home)["projections"]
        self.assertEqual(receipts, {"claude": {}, "codex": {}})
        self.assertTrue(result["backups"])  # the atomic applier backed the host files up first

    @needs_toml
    def test_remove_mcp_leaves_an_entry_the_user_edited(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["graphify"]["args"] = ["--mine"]
        self.put(self.claude_json, claude)
        code, result = self.wire_cli("--remove-mcp", "--platform", "claude")
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify"})
        self.assertTrue(any("graphify" in n and "left" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_p4_3_remove_mcp_keeps_an_entry_whose_cli_does_not_resolve(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        with mock.patch.object(stack, "cli_paths", lambda c, tools=None: {
                t: (None if t == "leanctx" else str(self.bin / stack.CLI_BINARIES[t]))
                for t in stack.CLI_BINARIES if tools is None or t in tools}):
            code, result = self.wire_cli("--remove-mcp")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.mcp_names(), {"claude": {"leanctx"}, "codex": {"leanctx"}})
        self.assertTrue(any("leanctx" in n and "--remove-mcp" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_f2_2_remove_mcp_keeps_the_entry_of_a_tool_the_routing_line_dropped(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        deep = self.base.joinpath("Library", "Application Support", "Some Vendor Toolchain Manager",
                                  "installations", "x86_64-unknown-linux-gnu-toolchain-2026.11.30", "packages",
                                  "context-stack-command-line-interfaces", "bin")
        for name in ("graphify", "lean-ctx"):
            write_exe(deep / name, STASH_SOURCES[name])
        self.assertGreater(len(str(deep)), 170)
        code, result = self.wire_cli("--remove-mcp", env={"PATH": "%s%s%s" % (deep, os.pathsep, self.bin)})
        self.assertEqual(code, 0, result)
        routing = self.jread(self.manifest)["cli_routing"]
        self.assertIn("graphify:", routing)
        self.assertNotIn("leanctx:", routing)  # the 400-character cap dropped it
        self.assertIn("agentmemory:", routing)
        self.assertEqual(self.mcp_names(), {"claude": {"leanctx"}, "codex": {"leanctx"}})
        self.assertTrue(any("leanctx" in n and "routing line" in n for n in result["notes"]), result["notes"])

    @needs_toml
    def test_tl2_2_rewire_restores_mcp_for_a_dropped_cli_route(self):
        self.fake_tools()
        self.hosts()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        deep = self.base / ("a" * 200) / ("b" * 200)
        # Neither the checkout location nor macOS' default temp path should consume the routing budget.
        with mock.patch.object(stack, "STACK_PY", "/opt/stack.py"):
            self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
            initial = self.jread(self.manifest)["cli_routing"]
            for tool in ("graphify", "leanctx", "agentmemory"):
                self.assertIn(tool + ":", initial)
            self.assertEqual(self.mcp_names(), {"claude": set(), "codex": set()})
            write_exe(deep / "lean-ctx", STASH_SOURCES["lean-ctx"])
            (self.bin / "lean-ctx").unlink()
            code, result = self.wire_cli(env={"PATH": str(deep) + os.pathsep + str(self.bin)})
        self.assertEqual(code, 0, result)
        routing = self.jread(self.manifest)["cli_routing"]
        self.assertNotIn("leanctx:", routing)
        self.assertIn("graphify:", routing)
        self.assertIn("agentmemory:", routing)
        self.assertEqual(self.mcp_names(), {"claude": {"leanctx"}, "codex": {"leanctx"}})
        receipts = stack.hosts_mod.load_receipts(self.env, self.home)["projections"]
        self.assertEqual({host: set(entries) for host, entries in receipts.items()}, self.mcp_names())
        self.assertTrue(any("leanctx" in note and "MCP" in note for note in result["notes"]), result["notes"])

    def test_tl2_2_restores_mcp_when_a_previously_routed_cli_no_longer_resolves(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify,leanctx", "--yes", "--platform", "claude", "--surface", "cli")
        self.assertEqual(self.js(*args, "--remove-mcp")[0], 0)
        (self.bin / "graphify").unlink()
        code, result = self.js(*args, "--remove-mcp")
        self.assertEqual(code, 0, result)
        self.assertNotIn("graphify:", self.jread(self.manifest)["cli_routing"])
        self.assertEqual(self.mcp_names(), {"claude": {"graphify"}})

    @needs_toml
    def test_tl3_1_missing_mcp_launcher_refuses_cli_rewire(self):
        self.fake_tools(("graphify", "lean-ctx"))
        self.hosts()
        self.put(self.codex_toml, "# keep this config\n")
        args = ("wire", "--tools", "graphify,leanctx", "--yes", "--platform", "both", "--surface", "cli")
        self.assertEqual(self.js(*args, "--remove-mcp")[0], 0)
        self.assertIn("graphify:", self.jread(self.manifest)["cli_routing"])
        self.assertEqual(self.mcp_names(), {"claude": set(), "codex": set()})
        (self.bin / "graphify").unlink()
        before = self.snapshot()
        code, result = self.js(*args)
        self.assertEqual(code, 1, result)
        self.assertTrue(any("the MCP launcher for graphify does not resolve" in note and
                            "install it or shorten the CLI paths" in note for note in result["notes"]), result)
        self.assertEqual(self.snapshot(), before)

    def test_tl2_2_does_not_restore_mcp_without_wire_consent(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts(codex=False)
        args = ("wire", "--yes", "--platform", "claude", "--surface", "cli")
        self.assertEqual(self.js(*args, "--tools", "graphify,leanctx", "--remove-mcp")[0], 0)
        stack.si.revoke(["graphify"], ["wire"], "test", self.home, self.env)
        before = self.snapshot()
        code, result = self.js(*args, "--tools", "leanctx")
        self.assertEqual(code, 1, result)
        self.assertTrue(any("graphify" in note and "consent" in note for note in result["notes"]), result)
        self.assertEqual(self.snapshot(), before)

    def test_tl2_2_mcp_write_failure_keeps_the_previous_cli_routing(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts(codex=False)
        args = ("wire", "--tools", "graphify,leanctx", "--yes", "--platform", "claude", "--surface", "cli")
        self.assertEqual(self.js(*args, "--remove-mcp")[0], 0)
        previous = self.manifest.read_bytes()
        (self.bin / "graphify").unlink()
        applied = stack.hosts_mod.ApplyResult()
        applied.errors.append("fake host write failure")
        with mock.patch.object(stack.hosts_mod, "apply", return_value=applied):
            code, result = self.js(*args)
        self.assertEqual(self.manifest.read_bytes(), previous)
        self.assertEqual(code, 1, result)

    @needs_toml
    def test_tl2_2_codex_fallback_refuses_before_writes_without_tomllib(self):
        self.fake_tools(("graphify", "graphify-mcp", "lean-ctx"))
        self.hosts()
        args = ("wire", "--tools", "graphify,leanctx", "--yes", "--platform", "both", "--surface", "cli")
        self.assertEqual(self.js(*args, "--remove-mcp")[0], 0)
        (self.bin / "graphify").unlink()
        before = self.snapshot()
        with mock.patch.object(stack_toml, "tomllib", None):
            code, result = self.js(*args)
        self.assertEqual(code, 2, result)
        self.assertIn("Python 3.11+", result["error"])
        self.assertEqual(self.snapshot(), before)

    @needs_toml
    def test_without_remove_mcp_existing_entries_stay_and_are_reported(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        code, result = self.wire_cli()
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"graphify", "agentmemory", "leanctx"})
        self.assertTrue(any("--remove-mcp" in n for n in result["notes"]), result["notes"])

    def test_remove_mcp_needs_the_cli_surface(self):
        self.full_stack()
        for argv in (("wire", "--tools", "all", "--yes", "--remove-mcp"),
                     ("wire", "--tools", "all", "--yes", "--surface", "mcp", "--remove-mcp")):
            code, result = self.js(*argv)
            self.assertEqual(code, 2, result)
            self.assertIn("--remove-mcp", result["error"])

    def test_the_surface_flags_belong_to_wire_only(self):
        code, _out, err = self.cli("status", "--surface", "cli")
        self.assertEqual(code, 2)

    @needs_toml
    def test_repair_keeps_the_recorded_surface(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        code, result = self.js("repair", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.jread(self.manifest)["surface"], "cli")
        self.assertEqual(self.mcp_names().get("claude"), set())

    # ---- status and verify
    @needs_toml
    def test_status_reports_the_surface(self):
        self.assertEqual(self.js("status")[1]["surface"], "mcp")
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli()[0], 0)
        result = self.js("status")[1]
        self.assertEqual(result["surface"], "cli")
        self.assertTrue(result["cli_routing"].startswith("Optimax context CLIs:"))
        code, out, _ = self.cli("status")
        self.assertIn("surface: cli", out)

    @needs_toml
    def test_verify_under_cli_checks_cli_resolution_not_mcp_handshakes(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        with mock.patch.object(stack, "probe_mcp", side_effect=AssertionError("no MCP handshake under cli")):
            code, result = self.js("verify")
        failing = [c for c in result["checks"] if c["status"] == "fail"]
        self.assertEqual((code, failing), (0, []), failing)
        ids = {c["id"] for c in result["checks"]}
        self.assertEqual(self.check(result, "surface")["status"], "pass")
        self.assertIn("cli", self.check(result, "surface")["message"])
        for tool in rt.ACTIVE_TOOLS:
            self.assertEqual(self.check(result, "cli:%s" % tool)["status"], "pass")
        self.assertFalse({"mcp:graphify", "mcp:agentmemory", "mcp:leanctx", "mcp-overlap"} & ids, ids)
        self.assertEqual(self.check(result, "claude-mcp")["status"], "pass")

    @needs_toml
    def test_verify_under_cli_fails_when_a_cli_does_not_resolve(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        (self.bin / "lean-ctx").unlink()
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        self.assertEqual(self.check(result, "cli:leanctx")["status"], "fail")
        self.assertEqual(self.check(result, "cli:graphify")["status"], "pass")

    @needs_toml
    def test_verify_under_cli_warns_about_mcp_entries_that_remain(self):
        self.full_stack()
        self.lean_cli_binaries()
        self.assertEqual(self.wire_all(opt_ins=False)[0], 0)
        self.assertEqual(self.wire_cli()[0], 0)
        code, result = self.js("verify")
        self.assertEqual(self.check(result, "claude-mcp")["status"], "warn")
        self.assertIn("--remove-mcp", self.check(result, "claude-mcp")["message"])
        self.assertEqual(self.check(result, "codex-mcp")["status"], "warn")

    def stale_routing(self):
        """Record a routing line that names the stack.py of an older plugin version, as after a plugin update."""
        manifest = self.jread(self.manifest)
        here = str(Path(stack.__file__).resolve())
        self.assertIn(here, manifest["cli_routing"])
        manifest["cli_routing"] = manifest["cli_routing"].replace(here, "/old/plugins/optimax/0.7.6/stack.py")
        self.put(self.manifest, manifest)

    @needs_toml
    def test_f2_4_verify_and_status_warn_about_a_stale_routing_line(self):
        self.full_stack()
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        code, result = self.js("verify")
        self.assertEqual(self.check(result, "cli-routing")["status"], "pass")
        self.stale_routing()
        code, result = self.js("verify")
        check = self.check(result, "cli-routing")
        self.assertEqual(check["status"], "warn")
        self.assertIn("stack.py wire --yes", check["message"])
        status = self.js("status")[1]
        self.assertIn("stack.py wire --yes", status["cli_routing_warning"])
        self.assertIn("stack.py wire --yes", self.cli("status")[1])

    @needs_toml
    def test_f2_4_a_bare_wire_and_repair_rewrite_a_stale_routing_line(self):
        self.full_stack()
        self.assertEqual(self.wire_cli("--remove-mcp")[0], 0)
        fresh = self.jread(self.manifest)["cli_routing"]
        for argv in (("wire", "--tools", "all", "--yes", "--platform", "both"),
                     ("repair", "--tools", "all", "--yes", "--platform", "both", "--opt-in", self.OPT_INS)):
            self.stale_routing()
            code, result = self.js(*argv)
            self.assertEqual(code, 0, result)
            self.assertEqual(self.jread(self.manifest)["cli_routing"], fresh, argv)
            self.assertIsNone(self.js("status")[1]["cli_routing_warning"])

    def test_verify_without_a_surface_key_still_runs_the_mcp_checks(self):
        self.full_stack()
        code, result = self.js("verify")
        ids = {c["id"] for c in result["checks"]}
        self.assertIn("mcp:graphify", ids)
        self.assertNotIn("cli:graphify", ids)


class EnsureLayoutWireTests(StackCase):
    """F2-1: tools that `ensure` linked into <stack_home>/bin (off PATH) are visible to wire, verify and status."""

    TEMP_PARENT = "/tmp"  # Give all three routes room under the cap, regardless of TMPDIR.

    def ensure_layout(self, stack_home=None):
        bin_dir = (stack_home or self.home / ".optimax" / "stack") / "bin"
        for name in ("graphify", "graphify-mcp", "lean-ctx", "agentmemory"):
            write_exe(bin_dir / name, STASH_SOURCES[name])
        self.hosts()
        return bin_dir

    def wire_cli(self, env=None):
        return self.js("wire", "--tools", "all", "--yes", "--platform", "both", "--surface", "cli",
                       "--opt-in", self.OPT_INS, env=env)

    @needs_toml
    def test_wire_cli_records_every_tool_installed_only_in_the_stack_bin(self):
        bin_dir = self.ensure_layout()
        code, result = self.wire_cli()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["skipped_tools"], {}, result)
        routing = self.jread(self.manifest)["cli_routing"]
        self.assertIn(str(bin_dir / "graphify"), routing)
        self.assertIn(str(bin_dir / "lean-ctx"), routing)
        self.assertIn("agentmemory:", routing)

    @needs_toml
    def test_verify_passes_tool_and_cli_checks_for_the_ensure_layout(self):
        self.ensure_layout()
        self.assertEqual(self.wire_cli()[0], 0)
        code, result = self.js("verify")
        for tool in rt.ACTIVE_TOOLS:
            self.assertEqual(self.check(result, "tool:%s" % tool)["status"], "pass", tool)
            self.assertEqual(self.check(result, "cli:%s" % tool)["status"], "pass", tool)

    @needs_toml
    def test_an_optimax_stack_home_override_is_searched_too(self):
        other = self.home / "elsewhere"
        bin_dir = self.ensure_layout(other)
        env = {"OPTIMAX_STACK_HOME": str(other)}
        code, result = self.wire_cli(env=env)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["skipped_tools"], {}, result)
        self.assertIn(str(bin_dir / "lean-ctx"), result["cli_routing"])

    def test_status_sees_the_ensure_layout(self):
        self.ensure_layout()
        result = self.js("status")[1]
        self.assertTrue(all(result["versions"][t]["ok"] for t in rt.ACTIVE_TOOLS), result["versions"])

    def test_the_early_return_reports_the_requested_surface(self):
        self.hosts()
        code, result = self.wire_cli()
        self.assertEqual(result["surface"], "cli", result)


class EnsureCommandTests(StackCase):
    def runner(self):
        calls = []

        def run(argv, env=None, timeout=None, cwd=None):
            calls.append(list(argv))
            return 1, "", "boom"
        return calls, run

    def test_without_consent_nothing_is_installed_and_the_exit_is_zero(self):
        calls, run = self.runner()
        code, result = self.js("ensure", overrides={"ensure_runner": run})
        self.assertEqual(code, 0)
        self.assertEqual(result["reason"], "no_consent")
        self.assertFalse(result["ok"])
        self.assertEqual(calls, [])

    def test_human_summary_names_the_reason(self):
        code, out, err = self.cli("ensure")
        self.assertEqual(code, 0)
        self.assertIn("optimax stack ensure: no_consent", out)

    def test_the_env_flag_is_consent_and_installs_run_through_the_runner(self):
        calls, run = self.runner()
        code, result = self.js("ensure", "--tools", "leanctx", env={"OPTIMAX_STACK_AUTO_INSTALL": "1"},
                               overrides={"ensure_runner": run})
        self.assertEqual(code, 0)
        self.assertNotEqual(result["reason"], "no_consent")
        self.assertEqual(result["command"], "ensure")

    def test_a_recorded_consent_is_honoured_and_present_tools_are_left_alone(self):
        self.fake_tools()
        stack.stack_ensure.record_consent("test", home=self.home, env=self.env)
        calls, run = self.runner()
        code, result = self.js("ensure", overrides={"ensure_runner": run})
        self.assertEqual(code, 0)
        self.assertEqual(result["reason"], "nothing_to_do")
        self.assertEqual(sorted(result["present"]), ["agentmemory", "graphify", "leanctx"])
        self.assertEqual(calls, [])

    def test_an_empty_tools_list_is_a_usage_error(self):
        calls, run = self.runner()
        for value in ("", " , "):
            code, out, err = self.cli("ensure", "--tools", value, env={"OPTIMAX_STACK_AUTO_INSTALL": "1"},
                                      overrides={"ensure_runner": run})
            self.assertEqual(code, 2, (value, out, err))
            self.assertIn("--tools", err)
        self.assertEqual(calls, [])

    def test_an_unknown_tool_is_a_summary_not_an_error(self):
        code, result = self.js("ensure", "--tools", "nonsense")
        self.assertEqual(code, 0)
        self.assertEqual(result["reason"], "unknown_tool")

    def test_background_without_consent_spawns_nothing(self):
        spawned = []
        code, result = self.js("ensure", "--background", overrides={"ensure_spawner": lambda *a, **k: spawned.append(a)})
        self.assertEqual(code, 0)
        self.assertEqual(result["reason"], "no_consent")
        self.assertFalse(result["spawned"])
        self.assertEqual(spawned, [])

    def test_background_with_consent_but_no_eligible_tools_has_nothing_to_spawn(self):
        self.fake_tools()
        se = stack.stack_ensure
        se.record_consent("test", home=self.home, env=self.env)
        self.put(self.manifest.parent / se.STATE_FILE, {
            "failed": {tool: {"pins_hash": se.stack_pins.pins_hash(), "retry_after": "2099-01-01T00:00:00Z"}
                       for tool in rt.ACTIVE_TOOLS}})
        spawned = []
        for present in (True, False):
            with self.subTest(present=present):
                if not present:
                    for binary in ("graphify", "agentmemory", "lean-ctx"):
                        (self.bin / binary).unlink()
                code, result = self.js("ensure", "--background", overrides={
                    "ensure_spawner": lambda *a, **k: spawned.append(a)})
                self.assertEqual(code, 0)
                self.assertEqual(result["reason"], "nothing_to_spawn")
                self.assertFalse(result["spawned"])
                self.assertEqual(spawned, [])

    def test_background_with_consent_and_missing_tools_spawns_one_detached_ensure(self):
        stack.stack_ensure.record_consent("test", home=self.home, env=self.env)
        spawned = []
        code, result = self.js("ensure", "--background", overrides={
            "ensure_spawner": lambda argv, env=None, out_path=None: spawned.append(list(argv))})
        self.assertEqual(code, 0)
        self.assertTrue(result["spawned"])
        self.assertEqual(len(spawned), 1)
        self.assertIn("ensure", spawned[0])
        self.assertIn("--background", spawned[0])

    def test_an_internal_error_is_still_exit_zero(self):
        stack.stack_ensure.record_consent("test", home=self.home, env=self.env)

        def boom(*a, **k):
            raise RuntimeError("kaboom")
        with mock.patch.object(stack.stack_ensure, "ensure", side_effect=boom):
            code, result = self.js("ensure")
        self.assertEqual(code, 0)
        self.assertEqual(result["reason"], "error")


class RecallCommandTests(StackCase):
    class Response:
        def __init__(self, payload):
            self.payload = payload

        def read(self, amt=-1):
            body = self.payload if isinstance(self.payload, bytes) else json.dumps(self.payload).encode()
            self.payload = b"" if amt is None or amt < 0 else body[amt:]
            return body if amt is None or amt < 0 else body[:amt]

        def close(self):
            pass

    def opener(self, payload, seen=None):
        def open_(request, timeout):
            if seen is not None:
                seen.append((request.full_url, json.loads(request.data), timeout))
            return self.Response(payload)
        return open_

    def test_prints_the_hits_from_the_loopback_server(self):
        seen = []
        payload = {"results": [{"title": "Deploy notes", "content": "use blue-green"}, {"content": "second hit"}]}
        code, out, err = self.cli("recall", "how", "do", "we", "deploy", "--limit", "2",
                                  overrides={"recall_opener": self.opener(payload, seen)})
        self.assertEqual(code, 0)
        self.assertIn("Deploy notes", out)
        self.assertIn("second hit", out)
        url, body, _timeout = seen[0]
        self.assertTrue(url.startswith("http://localhost:3111/") or url.startswith("http://127.0.0.1:3111/"), url)
        self.assertEqual(body, {"query": "how do we deploy", "limit": 2})

    def test_json_output_carries_the_results(self):
        payload = {"results": [{"content": "x"}]}
        code, result = self.js("recall", "q", overrides={"recall_opener": self.opener(payload)})
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["results"], payload)
        self.assertEqual(result["command"], "recall")

    def test_an_offline_server_is_one_unavailable_line_and_exit_zero(self):
        def refuse(request, timeout):
            raise ConnectionRefusedError("down")
        code, out, err = self.cli("recall", "q", overrides={"recall_opener": refuse})
        self.assertEqual(code, 0)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("unavailable", out)
        self.assertIn("memory_offline", out)

    def test_a_non_loopback_url_is_refused_without_a_request(self):
        seen = []
        code, result = self.js("recall", "q", env={"AGENTMEMORY_URL": "http://example.com:3111"},
                               overrides={"recall_opener": self.opener({}, seen)})
        self.assertEqual(code, 0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "non_loopback")
        self.assertEqual(seen, [])

    def test_the_url_recorded_in_the_manifest_is_used_when_the_environment_has_none(self):
        self.full_stack()
        seen = []
        code, out, _ = self.cli("recall", "q", overrides={"recall_opener": self.opener({"results": []}, seen)})
        self.assertEqual(code, 0)
        self.assertTrue(seen[0][0].startswith(self.health_url), seen)

    def test_an_empty_query_is_unavailable_not_a_traceback(self):
        code, out, _ = self.cli("recall")
        self.assertEqual(code, 0)
        self.assertIn("unavailable", out)

    def test_the_limit_is_clamped(self):
        seen = []
        self.cli("recall", "q", "--limit", "9999", overrides={"recall_opener": self.opener({}, seen)})
        self.assertLessEqual(seen[0][1]["limit"], 50)
        seen.clear()
        self.cli("recall", "q", "--limit", "0", overrides={"recall_opener": self.opener({}, seen)})
        self.assertGreaterEqual(seen[0][1]["limit"], 1)

    def test_a_bad_body_is_unavailable(self):
        code, out, _ = self.cli("recall", "q", overrides={"recall_opener": self.opener(b"<html>")})
        self.assertEqual(code, 0)
        self.assertIn("bad_response", out)


class CliSurfaceDocsTests(unittest.TestCase):
    """The skill documents the cli surface, its flags and the review rule (a contract the docs cannot silently lose)."""
    ROOT = Path(__file__).resolve().parents[1] / "skills" / "context-stack"

    def text(self, name):
        return full_text(self.ROOT / name)  # a split document reads as its core plus its topic files

    def test_skill_documents_the_surface_flags_and_new_commands(self):
        skill = self.text("SKILL.md")
        for needle in ("--surface cli", "--surface mcp", "--remove-mcp", "stack.py ensure", "stack.py recall",
                       "OPTIMAX_STACK_AUTO_INSTALL", "optimax-context-stack/v1", "cli_routing"):
            self.assertIn(needle, skill)

    def test_routing_gives_the_cli_route_for_each_job(self):
        routing = self.text("references/routing.md")
        for needle in ("graphify query", "affected", "explain", "lean-ctx read", "-m map", "stack.py recall",
                       "--surface cli"):
            self.assertIn(needle, routing)

    def test_tl1_surfaces_document_launcher_and_switch_requirements(self):
        for name in ("SKILL.md", "references/routing.md"):
            with self.subTest(name=name):
                text = self.text(name)
                self.assertRegex(text, r"`graphify-mcp`[^.\n]*only[^.\n]*MCP")
                self.assertRegex(text, r"`--surface mcp`[^.\n]*every tool in the recorded routing line")
                self.assertIn("keeps CLI routing unchanged", text)

    def test_tl2_2_documents_the_mcp_fallback_on_cli_rewire(self):
        for name in ("SKILL.md", "references/routing.md"):
            with self.subTest(name=name):
                self.assertIn("a later CLI wire drops a previously routed tool", self.text(name))
                self.assertIn("restores its missing MCP entry", self.text(name))

    def test_x1_2_documents_the_background_no_spawn_reasons(self):
        skill = self.text("SKILL.md")
        self.assertIn("Without effective consent, `--background` reports `no_consent`", skill)
        self.assertIn("if no consented tool is missing or all are backed off, it reports `nothing_to_spawn`", skill)

    def test_the_review_rule_is_stated_in_both_documents(self):
        for name in ("SKILL.md", "references/routing.md"):
            text = self.text(name)
            self.assertIn("review-ladder", text, name)
            marker = text.index("review-ladder")
            window = text[max(0, marker - 600): marker + 900]
            for needle in ("map", "signatures", "agentmemory", "exact"):
                self.assertIn(needle, window, (name, needle))

    def test_p4_5_the_exit_0_promise_of_ensure_and_recall_covers_runtime_outcomes_only(self):
        helps = [a.help for a in stack.build_parser()._subparsers._group_actions[0]._choices_actions
                 if a.dest in ("ensure", "recall")]
        self.assertEqual(len(helps), 2)
        for text in [self.text("SKILL.md")] + helps:
            self.assertNotIn("always exits 0", text.lower())
        self.assertIn("bad arguments are a usage error (exit 2)", self.text("SKILL.md"))

    def test_p5b_5_routing_gives_a_staleness_step_agents_can_perform(self):
        routing = self.text("references/routing.md")
        self.assertNotIn(".head", routing)  # graphify writes no HEAD sidecar
        self.assertIn("graphify update .", routing)
        self.assertFalse(hasattr(stack.stack_cli_surface, "graph_stale"))  # no check without a production caller

    def test_x1_skill_states_the_upgrade_order_the_auto_install_command_and_the_consent_sources(self):
        skill = self.text("SKILL.md")
        self.assertIn("performance.py --root <project-root> --session <session> on --user <user> "
                      "--platform claude|codex --auto-install", skill)
        self.assertNotIn("`performance.py on --auto-install`", skill)
        self.assertIn("Upgrade Optimax on every host (Claude and Codex) before `wire --surface cli`", skill)
        self.assertIn("`stack_ensure.py consent --record <source>`", skill)
        self.assertIn("the SessionStart install line reads only the environment variable and the "
                      "`on --auto-install` preference", skill)

    def test_the_documented_wire_flags_exist_in_the_parser(self):
        parser = stack.build_parser()
        args = parser.parse_args(["wire", "--surface", "cli", "--remove-mcp", "--tools", "all"])
        self.assertEqual((args.surface, args.remove_mcp), ("cli", True))
        self.assertEqual(parser.parse_args(["recall", "a", "b", "--limit", "3"]).query, ["a", "b"])
        self.assertTrue(parser.parse_args(["ensure", "--background"]).background)


if __name__ == "__main__":
    unittest.main()
