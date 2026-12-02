"""Qualification for the five-tool stack CLI (stack.py): temp HOMEs, fake binaries, fake MCP servers."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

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
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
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


class StackCase(unittest.TestCase):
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
        self.manifest = self.home / ".local" / "state" / "five-tool-stack" / "manifest.json"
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

    def mf_env(self):
        env = dict(self.env)
        for tool in rt.TOOLS:
            exe = rt.TOOL_DEFINITIONS[tool]["executable"]
            env["FIVE_TOOL_%s_COMMAND" % tool.upper()] = str(self.bin / exe)
        return env


# ===================================================================== status
class StatusTests(StackCase):
    def test_empty_home(self):
        code, result = self.js("status")
        self.assertEqual(code, 0)
        self.assertEqual(result["command"], "status")
        self.assertFalse(result["manifest"]["exists"])
        self.assertEqual(result["hosts"], [])
        self.assertFalse(result["silver_bullet"]["owns_wiring"])
        self.assertEqual(result["consent"]["tools"]["rtk"], {"install": False, "wire": False})
        self.assertFalse(self.consent.exists())

    def test_hosts_detected_and_platform_override(self):
        self.hosts(claude=True, codex=False)
        self.assertEqual(self.js("status")[1]["hosts"], ["claude"])
        self.assertEqual(self.js("status", "--platform", "codex")[1]["hosts"], ["codex"])
        self.assertEqual(self.js("status", "--platform", "both")[1]["hosts"], ["claude", "codex"])

    def test_reports_versions_manifest_and_silver_bullet(self):
        self.fake_tools()
        self.hosts()
        self.put(self.settings, {"enabledPlugins": {"silver-bullet@alo-labs": True}})
        result = self.js("status")[1]
        self.assertEqual(result["versions"]["leanctx"]["version"], "3.12.9")
        self.assertEqual(result["versions"]["context_mode"]["version"], "2.2.4")
        self.assertTrue(result["silver_bullet"]["owns_wiring"])
        self.assertTrue(result["silver_bullet"]["evidence"])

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
        self.assertEqual(gated, {"remove_conflicting_hooks", "repair_tool_config"})
        for item in result["wire"]["items"]:
            if item.get("gate"):
                self.assertFalse(item["granted"])
        commands = [i["argv"] for i in result["wire"]["items"] if i.get("gate") == "repair_tool_config"]
        flat = [" ".join(a) for a in commands]
        self.assertTrue(any("excluded_commands" in c and "rtk" in c for c in flat))
        self.assertTrue(any(c.endswith("config set rules_injection off") for c in flat), flat)
        self.assertTrue(any(c.endswith("config set setup.auto_inject_rules false") for c in flat), flat)
        disabled = [c for c in flat if "disabled_tools" in c][0]
        self.assertIn("ctx_shell", disabled)
        self.assertIn("ctx_execute", disabled)
        self.assertNotIn("ctx_read", disabled)
        self.assertEqual(result["wire"]["handshakes"]["leanctx"]["tools"], 7)

    def test_requested_opt_ins_show_as_granted_in_plan(self):
        self.full_stack()
        result = self.js("plan", "--tools", "all", "--opt-in", self.OPT_INS)[1]
        gated = [i for i in result["wire"]["items"] if i.get("gate")]
        self.assertTrue(gated and all(i["granted"] for i in gated))
        self.assertIn("opt-in: repair_tool_config", result["consent_needed"])
        self.assertFalse(self.consent.exists())

    def test_plan_blocked_when_silver_bullet_owns_wiring(self):
        self.full_stack()
        self.put(self.settings, {"enabledPlugins": {"silver-bullet@alo-labs": True}})
        result = self.js("plan", "--tools", "all")[1]
        self.assertIn("Silver Bullet", result["wire"]["blocked"])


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

    def test_wires_manifest_mcp_hooks_and_records_consent_without_opt_ins(self):
        self.full_stack()
        code, result = self.wire_all(opt_ins=False)
        self.assertEqual(code, 0, result)
        manifest = self.jread(self.manifest)
        self.assertTrue(rt.validate(manifest, require_commands=True, env=self.env)["valid"])
        self.assertEqual(manifest["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"], self.health_url)
        # the shared manifest keeps all five entries (Silver Bullet shares it) even though only three are wired
        self.assertEqual(manifest["tools"]["context_mode"]["command"], str(self.bin / "context-mode"))
        self.assertEqual(manifest["tools"]["rtk"]["command"], str(self.bin / "rtk"))
        self.assertEqual(list(manifest["tools"]), list(rt.MANIFEST_TOOLS))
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
        self.assertEqual(sorted(result["pending_opt_ins"]), ["remove_conflicting_hooks", "repair_tool_config"])
        # post-install host commands ran under wire consent
        self.assertTrue((self.home / ".graphify-installed-claude").exists())
        self.assertTrue((self.home / ".graphify-installed-codex").exists())
        self.assertTrue((self.home / ".agentmemory-connected-claude-code").exists())
        # agentmemory env block
        self.assertIn("optimax five-tool managed block", (self.home / ".agentmemory" / ".env").read_text())
        self.assertFalse((self.home / ".cm-setup-args").exists())  # Context Mode is retired: no setup command
        self.assertFalse((self.home / ".rtk-init-called").exists())

    @needs_toml
    def test_opt_ins_enable_cm_plugin_disable_hook_removal_and_leanctx_config(self):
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
        self.assertIn("rtk", config["excluded_commands"])
        self.assertIs(config["setup"]["manage_hooks"], False)
        self.assertEqual(set(config["disabled_tools"]), {"ctx_shell", "ctx_search", "ctx_execute", "ctx_graph"})
        self.assertEqual(config.get("rules_injection"), "off")
        self.assertIs(config.get("setup", {}).get("auto_inject_rules"), False)
        self.assertIn("ctx_shell", result["disabled_tools"])
        verdict = self.js("verify", "--tools", "all")
        self.assertEqual(verdict[0], 0, [c for c in verdict[1]["checks"] if c["status"] == "fail"])

    def test_is_idempotent(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        first = self.snapshot()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["applied"], [])
        self.assertEqual(self.snapshot(), first)

    def test_refuses_when_silver_bullet_owns_wiring_unless_forced(self):
        self.full_stack()
        settings = self.jread(self.settings)
        settings.setdefault("enabledPlugins", {})["silver-bullet@alo-labs"] = True
        self.put(self.settings, settings)
        before = self.snapshot()
        code, result = self.wire_all()
        self.assertEqual(code, 2)
        self.assertIn("Silver Bullet", result["error"])
        self.assertEqual(self.snapshot(), before)
        code, result = self.wire_all(extra=("--force",))
        self.assertEqual(code, 0, result)
        self.assertIn("mcpServers", self.jread(self.claude_json))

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

    def test_uninstalled_tool_is_not_projected(self):
        self.full_stack()
        (self.bin / "graphify-mcp").unlink()
        (self.bin / "graphify").unlink()
        code, result = self.wire_all(opt_ins=False)
        self.assertNotIn("graphify", self.jread(self.claude_json)["mcpServers"])
        self.assertIn("graphify", result["skipped_tools"])
        self.assertEqual(code, 0, result)

    def test_only_consented_tools_are_wired(self):
        self.full_stack()
        code, result = self.js("wire", "--tools", "agentmemory", "--yes")
        self.assertEqual(code, 0, result)
        self.assertEqual(set(self.jread(self.claude_json)["mcpServers"]), {"agentmemory"})
        consent = self.jread(self.consent)
        self.assertEqual(list(consent["tools"]), ["agentmemory"])
        self.assertFalse((self.home / ".graphify-installed-claude").exists())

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
        self.assertEqual(config["excluded_commands"], ["git", "rtk"])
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

    def test_project_files_and_service_opt_ins(self):
        self.full_stack()
        write_exe(self.bin / "node", NODE)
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

    def test_existing_synergy_env_block_is_respected(self):
        self.full_stack()
        env_file = self.home / ".agentmemory" / ".env"
        block = ("# === SB synergy_max managed block ===\nAGENTMEMORY_INJECT_CONTEXT=true\n"
                 "# === end SB synergy_max managed block ===\n")
        self.put(env_file, block)
        self.wire_all(opt_ins=False)
        self.assertEqual(env_file.read_text(), block)

    def test_no_host_found_is_an_error(self):
        self.fake_tools()
        code, result = self.js("wire", "--tools", "graphify", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("--platform", result["error"])

    def test_dry_run_writes_nothing(self):
        self.full_stack()
        before = self.snapshot()
        code, result = self.js("wire", "--tools", "all", "--yes", "--dry-run", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0)
        self.assertEqual(self.snapshot(), before)


# ===================================================================== verify
class VerifyTests(StackCase):
    def wired(self):
        self.full_stack()
        code, result = self.wire_all()
        self.assertEqual(code, 0, result)

    def test_passes_on_a_fully_wired_stack(self):
        self.wired()
        code, result = self.js("verify")
        failing = [c for c in result["checks"] if c["status"] == "fail"]
        self.assertEqual((code, failing), (0, []))
        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"]["fail"], 0)
        self.assertIn("3 tools", self.check(result, "mcp:leanctx")["message"])
        self.assertEqual(self.check(result, "mcp-overlap")["status"], "pass")
        self.assertTrue(any("/hooks" in n for n in result["notes"]))
        self.assertEqual(self.check(result, "agentmemory-health")["status"], "pass")
        self.assertEqual(result["tools"], ["graphify", "agentmemory", "leanctx"])
        ids = {c["id"] for c in result["checks"]}
        self.assertFalse({"rtk-identity", "claude-rtk-first", "codex-rtk-hook", "mcp:context-mode",
                          "tool:rtk", "tool:context_mode"} & ids, ids)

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

    def test_a_missing_rtk_binary_or_namesake_no_longer_matters(self):
        self.wired()
        (self.bin / "rtk").unlink()
        (self.bin / "context-mode").unlink()
        code, result = self.js("verify", env={"FAKE_RTK_NAMESAKE": "1"})
        self.assertEqual(code, 0, [c for c in result["checks"] if c["status"] == "fail"])
        self.assertEqual(self.check(result, "manifest")["status"], "pass")  # no warning about retired binaries either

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

    def test_platform_scope(self):
        self.wired()
        self.put(self.codex_hooks, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "lean-ctx hook codex-pretooluse"}]}]}})
        code, result = self.js("verify", "--platform", "claude")
        self.assertEqual(code, 0, [c for c in result["checks"] if c["status"] == "fail"])
        self.assertNotIn("codex-leanctx-hooks", {c["id"] for c in result["checks"]})

    def test_agentmemory_health_failure(self):
        self.wired()
        data = self.jread(self.manifest)
        data["tools"]["agentmemory"]["env"]["AGENTMEMORY_URL"] = "http://127.0.0.1:1"
        self.put(self.manifest, data)
        code, result = self.js("verify")
        self.assertEqual(code, 1)
        self.assertEqual(self.check(result, "agentmemory-health")["status"], "fail")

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
        self.leanctx_toml.write_text('excluded_commands = ["git"]\n[setup]\nmanage_hooks = false\n'
                                     'disabled_tools = ["ctx_shell", "ctx_search", "ctx_execute", "ctx_graph"]\n')
        result = self.js("verify")[1]
        self.assertEqual(self.check(result, "leanctx-excluded-rtk")["status"], "fail")
        self.leanctx_toml.write_text('a = 1\na = 2\n')
        result = self.js("verify")[1]
        check = self.check(result, "leanctx-excluded-rtk")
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

    def test_missing_host_mcp_entry_fails(self):
        self.wired()
        claude = self.jread(self.claude_json)
        del claude["mcpServers"]["graphify"]
        self.put(self.claude_json, claude)
        result = self.js("verify")[1]
        self.assertEqual(self.check(result, "claude-mcp")["status"], "fail")
        self.assertIn("graphify", self.check(result, "claude-mcp")["message"])

    def test_tools_scope(self):
        self.wired()
        result = self.js("verify", "--tools", "agentmemory")[1]
        ids = {c["id"] for c in result["checks"]}
        self.assertIn("mcp:agentmemory", ids)
        self.assertNotIn("mcp:leanctx", ids)

    def test_retired_tools_cannot_be_verified_by_name(self):
        self.wired()
        code, result = self.js("verify", "--tools", "rtk")
        self.assertEqual(code, 2)
        self.assertIn("retire", result["error"])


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

    def test_doctor_on_healthy_stack_has_empty_repair_plan(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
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

    def test_platform_scope_limits_the_removal_to_that_hosts_file(self):
        self.seed()
        code, result = self.js("wire", "--tools", "all", "--yes", "--platform", "claude", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD_CLEANED)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD)

    def test_wiring_other_tools_leaves_the_lean_ctx_block_alone(self):
        self.seed()
        code, result = self.js("wire", "--tools", "graphify", "--yes", "--opt-in", self.OPT_INS)
        self.assertEqual(code, 0, result)
        self.assertEqual(self.claude_md.read_text(), self.CLAUDE_MD)
        self.assertEqual(self.agents_md.read_text(), self.AGENTS_MD)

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

    def test_all_means_the_three_active_tools_everywhere(self):
        self.full_stack()
        self.assertEqual(self.js("plan", "--tools", "all")[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.wire_all()[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.js("verify", "--tools", "all")[1]["tools"], ["graphify", "agentmemory", "leanctx"])
        self.assertEqual(self.js("repair", "--yes")[1]["tools"], ["graphify", "agentmemory", "leanctx"])

    def test_naming_a_retired_tool_is_refused_by_every_command_but_retire_and_status(self):
        self.full_stack()
        before = self.snapshot()
        for command in ("plan", "install", "update", "wire", "repair", "verify", "doctor"):
            for tools in ("rtk", "context_mode", "graphify,context_mode"):
                code, result = self.js(command, "--tools", tools, "--yes")
                self.assertEqual(code, 2, (command, tools, result))
                self.assertIn("retire", result["error"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.js("status", "--tools", "rtk")[0], 0)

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
        self.assertEqual(set(result["versions"]), set(rt.MANIFEST_TOOLS))
        self.assertEqual(result["consent"]["tools"]["rtk"], {"install": False, "wire": False})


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

    def test_wire_restores_instruction_files_a_tool_command_rewrote(self):
        self.full_stack()
        claude_md = self.put(self.home / ".claude" / "CLAUDE.md", "# my rules\n\n## routing\nkeep me\n")
        before = claude_md.read_bytes()
        code, result = self.wire_all(opt_ins=False, env={"FAKE_GRAPHIFY_TRUNCATE": "1"})
        self.assertEqual(code, 0, result)
        self.assertEqual(claude_md.read_bytes(), before)
        self.assertEqual(result["instruction_files_restored"], [str(claude_md)])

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

    def test_verify_still_warns_about_other_agentmemory_launchers(self):
        self.full_stack()
        self.assertEqual(self.wire_all()[0], 0)
        claude = self.jread(self.claude_json)
        claude["mcpServers"]["agentmemory"] = {"command": "npx", "args": ["-y", "@agentmemory/other"]}
        self.put(self.claude_json, claude)
        self.assertEqual(self.check(self.js("verify")[1], "claude-mcp")["status"], "warn")


# ===================================================================== command line
class CommandLineTests(StackCase):
    def run_script(self, *args, flags=("-I",)):
        env = {"PATH": str(self.bin), "HOME": str(self.home), "FAKE_STASH": str(self.stash)}
        return subprocess.run([sys.executable, *flags, str(SCRIPTS / "stack.py"), *args], capture_output=True,
                              text=True, env=env, timeout=120)

    def test_help_and_status_under_isolated_mode(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in ("status", "plan", "install", "update", "wire", "verify", "doctor", "repair"):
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


if __name__ == "__main__":
    unittest.main()
