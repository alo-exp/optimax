"""Read-only probes for the context stack (stdlib only, Python >= 3.9).

Every probe takes injectable runners/openers so tests never touch the network or the real HOME.
"""
from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import tempfile
import urllib.error
import urllib.request

try:  # works as a package member and as a top-level script module
    from . import stack_runtime
except ImportError:  # pragma: no cover - exercised when scripts/ is on sys.path
    import stack_runtime

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "optimax", "version": "0.7.7"}
MAX_PAGES = 50
TOOL_KEYS = ("graphify", "agentmemory", "context_mode", "leanctx", "rtk")
VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-+]+)?")


# --------------------------------------------------------------------- MCP handshake

def _terminate_group(proc, grace=2.0):
    """Terminate the server and every process in its group; escalate to SIGKILL."""
    if proc.poll() is None or _group_alive(proc):
        _signal_group(proc, getattr(signal, "SIGTERM", signal.SIGINT))
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            if proc.poll() is not None and not _group_alive(proc):
                break
            time.sleep(0.05)
        _signal_group(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
    try:
        proc.wait(timeout=3)
    except Exception:
        pass


def _signal_group(proc, sig):
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, sig)
        elif sig == getattr(signal, "SIGKILL", None):
            proc.kill()
        else:
            proc.terminate()
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _group_alive(proc):
    if not hasattr(os, "killpg"):
        return proc.poll() is None
    try:
        os.killpg(proc.pid, 0)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def _pump(stream, sink, tail=None):
    try:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace")
            if tail is not None:
                tail.append(line)
                del tail[:-40]
            if sink is not None:
                sink.put(line)
    except (ValueError, OSError):
        pass
    finally:
        if sink is not None:
            sink.put(None)
        try:  # only this thread reads the stream, so only it may close it (a blocked read would deadlock a closer)
            stream.close()
        except Exception:
            pass


class _Session:
    def __init__(self, proc, deadline):
        self.proc = proc
        self.deadline = deadline
        self.lines = queue.Queue()
        self.stderr_tail = []
        self.eof = False
        threading.Thread(target=_pump, args=(proc.stdout, self.lines), daemon=True).start()
        threading.Thread(target=_pump, args=(proc.stderr, None, self.stderr_tail), daemon=True).start()

    def send(self, message):
        data = (json.dumps(message) + "\n").encode("utf-8")
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass  # surfaced by the reader as an early exit

    def stderr_text(self):
        return "".join(self.stderr_tail).strip()[-600:]

    def response(self, request_id):
        """Return the JSON-RPC response for request_id, skipping logs, notifications and requests."""
        while True:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise _Failure("timed out waiting for response to id %s" % request_id)
            try:
                line = self.lines.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                continue
            if line is None:
                rc = self.proc.poll()
                if rc is None:
                    try:
                        rc = self.proc.wait(timeout=1)
                    except Exception:
                        rc = "?"
                detail = self.stderr_text()
                raise _Failure("server exited (rc=%s) before answering id %s%s"
                               % (rc, request_id, ": " + detail if detail else ""))
            text = line.strip()
            if not text.startswith("{"):
                continue
            try:
                message = json.loads(text)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id and "method" not in message:
                return message
            if isinstance(message, dict) and "method" in message and "id" in message:
                # server-initiated request (e.g. ping): answer politely with an empty result
                self.send({"jsonrpc": "2.0", "id": message["id"], "result": {}})


class _Failure(Exception):
    pass


def mcp_handshake(argv, env=None, timeout=20):
    """initialize -> notifications/initialized -> tools/list (paged) over newline-delimited stdio JSON-RPC.

    ``env`` is the server's complete environment; None means this process's own. Returns
    {ok, server_info, tools, error}; never raises.
    """
    result = {"ok": False, "server_info": None, "tools": [], "error": None}
    full_env = _complete_env(env)
    kwargs = {}
    if hasattr(os, "setsid"):
        kwargs["start_new_session"] = True
    elif hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        proc = subprocess.Popen(list(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=full_env, **kwargs)
    except (OSError, ValueError) as exc:
        result["error"] = "cannot start %s: %s" % (argv[0] if argv else "?", exc)
        return result
    session = _Session(proc, time.monotonic() + float(timeout))
    try:
        session.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO}})
        reply = session.response(1)
        if "error" in reply:
            raise _Failure("initialize failed: %s" % _error_text(reply["error"]))
        result["server_info"] = (reply.get("result") or {}).get("serverInfo")
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        names, cursor, request_id, seen = [], None, 1, set()
        for _ in range(MAX_PAGES):
            request_id += 1
            params = {"cursor": cursor} if cursor else {}
            session.send({"jsonrpc": "2.0", "id": request_id, "method": "tools/list", "params": params})
            reply = session.response(request_id)
            if "error" in reply:
                raise _Failure("tools/list failed: %s" % _error_text(reply["error"]))
            page = reply.get("result") or {}
            for tool in page.get("tools") or []:
                if isinstance(tool, dict) and isinstance(tool.get("name"), str):
                    names.append(tool["name"])
            cursor = page.get("nextCursor")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
        result["tools"] = names
        result["ok"] = True
    except _Failure as failure:
        result["error"] = str(failure)
        result["tools"] = []
    finally:
        _terminate_group(proc)
        try:  # stdout and stderr are closed by their reader threads: a detached descendant may still hold them
            proc.stdin.close()
        except Exception:
            pass
    return result


def _error_text(error):
    if isinstance(error, dict):
        return str(error.get("message") or error)
    return str(error)


# --------------------------------------------------------------------- agentmemory health

def _default_opener(url, timeout):
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(65536).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body


def _agentmemory_base(url):
    """The server's base URL, given either as a base URL or as a full /agentmemory/health or /agentmemory/livez URL."""
    base = str(url).rstrip("/")
    for path in ("/agentmemory/health", "/agentmemory/livez"):
        if base.endswith(path):
            return base[:-len(path)]
    return base


def _agentmemory_get(url, timeout, opener):
    """One GET as (status, body text, error); status is None when no HTTP answer came back. Never raises."""
    try:
        status, text = (opener or _default_opener)(url, timeout)
        return int(status), text, None
    except Exception as exc:  # URLError, timeout, refused, bad URL
        return None, None, "%s: %s" % (type(exc).__name__, getattr(exc, "reason", exc))


def agentmemory_health(base_url="http://localhost:3111", timeout=3, opener=None):
    """Probe a running agentmemory server. ``/agentmemory/livez`` answering 200 with ``status: "ok"`` is healthy on
    its own. agentmemory 0.9.x answers ``/agentmemory/health`` with 401 unless a secret is configured, so that endpoint
    is only the fallback, where any 2xx is healthy. Returns {ok, endpoint, status, body, error}; never raises."""
    base = _agentmemory_base(base_url)
    problems, status, body = [], None, None
    for endpoint in ("livez", "health"):
        status, text, error = _agentmemory_get(base + "/agentmemory/" + endpoint, timeout, opener)
        if error is not None:
            problems.append("%s: %s" % (endpoint, error))
            continue
        try:
            body = json.loads(text) if text else None
        except ValueError:
            body = text[:200]
        if endpoint == "livez" and status == 200 and isinstance(body, dict) and body.get("status") == "ok":
            return {"ok": True, "endpoint": endpoint, "status": status, "body": body, "error": None}
        if endpoint == "health" and 200 <= status < 300:
            return {"ok": True, "endpoint": endpoint, "status": status, "body": body, "error": None}
        note = ' without "status": "ok"' if endpoint == "livez" and status == 200 else ""
        problems.append("%s answered HTTP %s%s" % (endpoint, status, note))
    return {"ok": False, "endpoint": None, "status": status, "body": body, "error": "; ".join(problems)}


# --------------------------------------------------------------------- command probes

def _complete_env(env):
    """The environment a child gets: ``env`` as given (complete), or this process's own when None."""
    if env is None:
        return dict(os.environ)
    return {str(k): str(v) for k, v in env.items()}


def _read_back(handle):
    handle.seek(0)
    return handle.read().decode("utf-8", "replace")


def _default_runner(argv, env=None, timeout=None, cwd=None):
    """Run argv; ``env`` is the child's complete environment (None: this process's own).

    Output goes to temporary files, not pipes, so a detached descendant that keeps the pipes open can neither
    delay the return nor turn a finished command into a timeout: the result is always the main process's."""
    full_env = _complete_env(env)
    kwargs = {"start_new_session": True} if hasattr(os, "setsid") else {}
    with tempfile.TemporaryFile() as out_file, tempfile.TemporaryFile() as err_file:
        try:
            proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=out_file, stderr=err_file,
                                    env=full_env, cwd=cwd, **kwargs)
        except OSError as exc:
            return 127, "", str(exc)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _signal_group(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return 124, _read_back(out_file), "timed out after %ss" % timeout
        return proc.returncode, _read_back(out_file), _read_back(err_file)


def _parse_version(text):
    match = VERSION_RE.search(text or "")
    return match.group(0) if match else None


def rtk_identity(cmd, runner=None, env=None):
    """Confirm the binary is rtk-ai/rtk: `--version` and `gain --help` must both succeed."""
    run = runner or _default_runner
    base = list(cmd) if isinstance(cmd, (list, tuple)) else [cmd]
    result = {"ok": False, "version": None, "is_rtk_ai": False, "error": None}
    rc, out, err = run(base + ["--version"], env=env, timeout=10)
    if rc != 0:
        result["error"] = "`%s --version` failed (rc=%s): %s" % (" ".join(base), rc, (err or out).strip()[:200])
        return result
    result["version"] = _parse_version(out + " " + err)
    rc, out, err = run(base + ["gain", "--help"], env=env, timeout=10)
    if rc != 0:
        result["error"] = ("`rtk gain --help` failed (rc=%s): not rtk-ai/rtk (a namesake binary?): %s"
                           % (rc, (err or out).strip()[:200]))
        return result
    result["is_rtk_ai"] = True
    result["ok"] = True
    return result


TOOL_EXECUTABLES = {"graphify": "graphify", "agentmemory": "agentmemory", "context_mode": "context-mode",
                    "leanctx": "lean-ctx", "rtk": "rtk"}


def _resolve_entry(path):
    """Entry file behind an executable: follow symlinks and Optimax wrapper scripts."""
    real = os.path.realpath(path)
    try:
        with open(real, "rb") as handle:
            head = handle.read(2048).decode("utf-8", "replace")
    except OSError:
        return real
    match = re.search(r"^#\s*optimax-wrapper entry=(.+?)\s*$", head, re.M)  # the path may hold spaces
    if match:
        return os.path.realpath(match.group(1))
    return real


def _package_version_near(entry, package="context-mode"):
    directory = os.path.dirname(entry)
    for _ in range(5):
        candidate = os.path.join(directory, "package.json")
        if os.path.isfile(candidate):
            try:
                with open(candidate, encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, ValueError):
                data = {}
            if data.get("name") == package and isinstance(data.get("version"), str):
                return data["version"]
        parent = os.path.dirname(directory)
        if parent == directory:
            break
        directory = parent
    return None


def tool_versions(commands=None, env=None, runner=None, tools=None):
    """Version of every tool. ``commands`` maps tool key -> explicit path; else resolved on env PATH.

    ``tools`` limits the probe to a subset. Returns {tool: {ok, version, path, error}}. context-mode reads package.json beside its entrypoint.
    """
    run = runner or _default_runner
    search_path = (os.environ if env is None else env).get("PATH", "")
    out = {}
    for tool in (tools or TOOL_KEYS):
        path = (commands or {}).get(tool) or stack_runtime.find_on_path(TOOL_EXECUTABLES[tool], search_path)
        entry = {"ok": False, "version": None, "path": path, "error": None}
        out[tool] = entry
        if not path:
            entry["error"] = "%s not found on PATH" % TOOL_EXECUTABLES[tool]
            continue
        if tool == "context_mode":
            version = _package_version_near(_resolve_entry(path))
            if version:
                entry.update(ok=True, version=version)
                continue
            entry["error"] = "no context-mode package.json beside %s" % path
            continue
        rc, text, err = run([path, "--version"], env=env, timeout=10)
        version = _parse_version(text + " " + err) if rc == 0 else None
        if version:
            entry.update(ok=True, version=version)
        else:
            entry["error"] = "`--version` failed (rc=%s): %s" % (rc, (err or text).strip()[:200])
    return out


# --------------------------------------------------------------------- duplicate registrations

def _canonical_tool(name):
    key = re.sub(r"[^a-z0-9]", "", str(name).lower())
    return {"graphify": "graphify", "agentmemory": "agentmemory", "contextmode": "context_mode",
            "leanctx": "leanctx", "leanctxstandalone": "leanctx", "usercontextmode": "context_mode"}.get(key)


def _servers(doc):
    servers = (doc or {}).get("mcpServers") if isinstance(doc, dict) else None
    return servers if isinstance(servers, dict) else {}


_TOML_HEADER = re.compile(r'^\s*\[\s*mcp_servers\s*\.\s*(?:"([^"]+)"|\'([^\']+)\'|([A-Za-z0-9_\-]+))\s*(?:\.[^\]]*)?\]\s*(?:#.*)?$')


def _lines_outside_strings(text):
    """The lines of a TOML text that begin outside any multi-line string (a ``[table]`` look-alike inside
    ``\"\"\"...\"\"\"`` or ``'''...'''`` is text, not a table)."""
    lines, open_quote, i, n = [], None, 0, len(text)
    start = 0
    begins_outside = True
    while i <= n:
        at_end = i == n
        ch = "" if at_end else text[i]
        if open_quote:
            if ch == "\\" and open_quote == '"""':
                i += 2
                continue
            if not at_end and text.startswith(open_quote, i):
                run = 3
                while run < 5 and text.startswith(open_quote[0], i + run):
                    run += 1  # up to two more quotes before the closing three belong to the string
                open_quote = None
                i += run
                continue
        elif ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif ch in "\"'" and not at_end:
            if text.startswith(ch * 3, i):
                open_quote = ch * 3
                i += 3
                continue
            j = i + 1  # a one-line string: skip to its closing quote, or stop at the newline (which ends the line)
            while j < n and text[j] != "\n" and text[j] != ch:
                j += 2 if (ch == '"' and text[j] == "\\" and text[j + 1:j + 2] != "\n") else 1
            i = j + 1 if j < n and text[j] == ch else min(j, n)
            continue
        if at_end or ch == "\n":
            if begins_outside and (not at_end or start < n):
                lines.append(text[start:i])
            start = i + 1
            begins_outside = open_quote is None
        i += 1
    return lines


def _codex_names(toml_text):
    names = []
    for line in _lines_outside_strings(toml_text or ""):
        match = _TOML_HEADER.match(line)
        if match:
            name = match.group(1) or match.group(2) or match.group(3)
            if name not in names:
                names.append(name)
    return names


def duplicate_registrations(claude_json, settings_json, project_mcp_json, codex_toml_text):
    """Find tools registered more than once on one host.

    Inputs are parsed JSON dicts (or None) and Codex config.toml text. Returns a list of
    {tool, kind, host, names, locations} where kind is `alias` (lean-ctx + leanctx),
    `scope` (user/project/.mcp.json copies) or `plugin` (Context Mode plugin + MCP entry).
    """
    found = []
    claude_hits = {}  # tool -> list of (location, name)

    def note(tool_hits, location, name):
        tool = _canonical_tool(name)
        if tool:
            tool_hits.setdefault(tool, []).append((location, name))

    for name in _servers(claude_json):
        note(claude_hits, "~/.claude.json mcpServers", name)
    projects = (claude_json or {}).get("projects") if isinstance(claude_json, dict) else None
    for root, body in sorted(projects.items()) if isinstance(projects, dict) else []:
        for name in _servers(body):
            note(claude_hits, "~/.claude.json projects[%s]" % root, name)
    for name in _servers(settings_json):
        note(claude_hits, "~/.claude/settings.json mcpServers", name)
    for name in _servers(project_mcp_json):
        note(claude_hits, ".mcp.json", name)
    plugins = (settings_json or {}).get("enabledPlugins") if isinstance(settings_json, dict) else None
    plugin_on = bool(isinstance(plugins, dict) and plugins.get("context-mode@context-mode") is True)
    lean_plugin_on = bool(isinstance(plugins, dict) and any(
        str(k).startswith("lean-ctx@") and v is True for k, v in plugins.items()))

    def emit(host, hits, plugin=False, lean_plugin=False):
        for tool, entries in sorted(hits.items()):
            locations = [loc for loc, _ in entries]
            names = sorted(set(n for _, n in entries))
            per_location = {}
            for loc, name in entries:
                per_location.setdefault(loc, set()).add(name)
            if any(len(found_names) > 1 for found_names in per_location.values()):
                found.append({"tool": tool, "kind": "alias", "host": host, "names": names,
                              "locations": sorted(loc for loc, n in per_location.items() if len(n) > 1)})
            if len(per_location) > 1:
                found.append({"tool": tool, "kind": "scope", "host": host, "names": names,
                              "locations": locations})
            if plugin and tool == "context_mode":
                found.append({"tool": tool, "kind": "plugin", "host": host, "names": names,
                              "locations": locations + [
                                  "~/.claude/settings.json enabledPlugins[context-mode@context-mode]"]})
            if lean_plugin and tool == "leanctx":
                found.append({"tool": tool, "kind": "plugin", "host": host, "names": names,
                              "locations": locations + ["~/.claude/settings.json enabledPlugins[lean-ctx@*]"]})

    emit("claude", claude_hits, plugin=plugin_on, lean_plugin=lean_plugin_on)

    codex_hits = {}
    for name in _codex_names(codex_toml_text):
        note(codex_hits, "~/.codex/config.toml", name)
    emit("codex", codex_hits)
    return found


# --------------------------------------------------------------------- lean-ctx tool routing

# Name fragments that classify a lean-ctx tool. They are ordered: the first match names the category in reports.
# Since 0.7.0 Context Mode is retired, so two groups exist: names LeanCTX now serves itself (sandbox execution, fused
# search, web fetch, index) and names another tool owns (shell: plain host shell; memory and sessions: agentmemory;
# graph: Graphify). The first group was disabled only to avoid colliding with Context Mode.
CM_OVERLAP_WORDS = ("execute", "exec", "fetch", "url_read", "index", "search")
RETAINED_WORDS = ("shell", "memory", "knowledge", "remember", "graph", "session")
CATEGORY_WORDS = ("shell", "execute", "exec", "fetch", "url_read", "index", "search",
                  "memory", "knowledge", "remember", "graph", "session")
# lean-ctx tools that stay enabled alongside Context Mode / agentmemory / Graphify (3.12.x names)
KNOWN_KEPT_LEANCTX = frozenset({
    "ctx_read", "ctx_multi_read", "ctx_smart_read", "ctx_read_ast", "lctx_read_ast", "ctx_tree",
    "ctx_overview", "ctx_dedup", "ctx_delta", "ctx_compress", "ctx_metrics", "ctx_outline",
    "ctx_preload", "ctx_cache", "ctx_discover", "ctx_wrapped", "ctx_benchmark", "ctx_analyze",
})


class DisabledTools(list):
    """Sorted list of tool names to disable; ``unknown`` and ``reasons`` carry reporting detail."""

    def __init__(self, names=(), unknown=(), reasons=None):
        super().__init__(names)
        self.unknown = list(unknown)
        self.reasons = dict(reasons or {})


def leanctx_cm_overlap_names(names):
    """Of ``names``, those the pre-0.7.0 policy disabled purely because Context Mode overlapped them (a name that
    also carries a retained word, such as ``ctx_memory_search``, stays disabled). Sorted."""
    out = []
    for name in set(names or ()):
        low = str(name).lower()
        if any(w in low for w in CM_OVERLAP_WORDS) and not any(w in low for w in RETAINED_WORDS):
            out.append(name)
    return sorted(out)


def leanctx_disabled_tools(leanctx_tools, cm_tools, am_tools, cm_active=True):
    """Tools lean-ctx must not expose: name collisions plus overlapping categories.

    With ``cm_active`` (Context Mode still registered) the old policy applies: collisions with Context Mode and its
    overlap families are disabled too. Without it (Context Mode retired) only the retained categories are disabled and
    the overlap families (execute, search, fetch, index) stay available. Returns a sorted list (``.reasons`` says
    why each was chosen). ``.unknown`` lists kept tools that are neither known-safe nor classified, so new lean-ctx
    releases get reviewed.
    """
    cm = {str(t).lower() for t in cm_tools or ()} if cm_active else set()
    am = {str(t).lower() for t in am_tools or ()}
    reasons, unknown = {}, []
    for tool in sorted(set(leanctx_tools or ())):
        low = str(tool).lower()
        if low in cm:
            reasons[tool] = "collision:context-mode"
            continue
        if low in am:
            reasons[tool] = "collision:agentmemory"
            continue
        word = next((w for w in CATEGORY_WORDS if w in low and (cm_active or w in RETAINED_WORDS)), None)
        if word:
            reasons[tool] = "category:" + word
        elif low not in KNOWN_KEPT_LEANCTX and not (not cm_active and any(w in low for w in CM_OVERLAP_WORDS)):
            unknown.append(tool)
    return DisabledTools(sorted(reasons), unknown, reasons)
