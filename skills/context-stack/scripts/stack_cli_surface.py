"""Context CLI surface for the SessionStart routing line.

Graphify, LeanCTX and agentmemory are reached as plain CLIs rather than MCP servers. This module finds their
executables without trusting the working tree, builds the one routing line that names only the tools present,
and recalls memories over loopback only. Stdlib only, no import-time side effects, and nothing here runs a tool.
"""
import http.client
import json
import os
import re
import shlex
import stat
import time
import urllib.error
import urllib.parse
import urllib.request

LINE_CAP = 400
LINE_PREFIX = "Optimax context CLIs:"
RULE = "exact host Read before any edit"
TOOL_ORDER = ("graphify", "leanctx", "agentmemory")
DEFAULT_AGENTMEMORY_URL = "http://127.0.0.1:3111"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
RECALL_BODY_CAP = 1024 * 1024  # a recall reply larger than 1 MiB is refused, not buffered
_CHUNK = 64 * 1024
# Standard per-user executable directories, relative to home. They hold tools the user installed, never a repository.
USER_BIN_DIRS = ((".local", "bin"), (".cargo", "bin"), ("bin",), (".bun", "bin"), (".deno", "bin"),
                 ("go", "bin"), (".npm-global", "bin"), (".volta", "bin"), (".optimax", "stack", "bin"))
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


# --------------------------------------------------------------------------- tool resolution

def resolve_tool(binary, env, project_root=None, extra_dirs=()):
    """Absolute real path of an executable named ``binary``, or None.

    Search order: ``extra_dirs`` (known install locations), then the entries of ``env["PATH"]``. Relative and empty
    entries are skipped. A PATH candidate is refused when its real path, or the PATH directory it was found in
    (normalised, or resolved), lies inside ``project_root`` (a binary, or a symlink to one, planted by the
    repository); ``extra_dirs`` are trusted install locations and never refused by that rule, and a
    ``project_root`` that is the user's home or a directory above it (by real path) is not treated as a project
    root. A PATH candidate is also refused when its real path or its PATH directory lies inside the working
    directory, unless the working directory is itself one of ``extra_dirs``. That working-directory rule is
    waived when the working directory is the user's home (``env["HOME"]``, else the platform home), which is not a project, and for the
    standard per-user bin directories under home (``~/.local/bin``, ``~/.cargo/bin``, ...), so tools installed
    there stay reachable. Only regular executable files qualify. Nothing is run.
    """
    if not binary or os.sep in binary or (os.altsep and os.altsep in binary) or binary in (os.curdir, os.pardir):
        return None
    known = _absolute_dirs(extra_dirs)
    known_real = {os.path.realpath(directory) for directory in known}
    path_dirs = _absolute_dirs(((env or {}).get("PATH") or "").split(os.pathsep))
    home = _home_dir(env)
    root = os.path.realpath(os.fspath(project_root)) if project_root else None
    if root is not None and home is not None and _within(home, root):
        root = None  # home (or a directory above it, such as / or /Users) is not a project: refusing it would
        #              refuse every per-user install
    roots = {root, os.path.normpath(os.path.abspath(os.fspath(project_root)))} if root is not None else set()
    cwd = _working_dir()
    cwd_is_known = cwd is not None and cwd in known_real
    cwd_is_home = cwd is not None and home is not None and cwd == home
    user_bins = {os.path.join(home, *parts) for parts in USER_BIN_DIRS} if home else set()
    searches = [(directory, True) for directory in known] + [(directory, False) for directory in path_dirs]
    for directory, trusted in searches:
        real = _regular_executable(os.path.join(directory, binary))
        if real is None:
            continue
        if trusted:
            return real
        # the candidate itself and the PATH entry it was found through (as written, normalised, and resolved):
        # a symlink planted in a project directory is refused even when it points at an executable outside
        places = (real, os.path.normpath(directory), os.path.realpath(directory))
        if any(_within(place, base) for place in places for base in roots):
            continue
        if (cwd is not None and not cwd_is_known and not cwd_is_home and any(_within(p, cwd) for p in places)
                and os.path.realpath(directory) not in user_bins):
            continue
        return real
    return None


def _absolute_dirs(entries):
    found = []
    for entry in entries:
        try:
            text = os.fspath(entry)
        except TypeError:
            continue
        if text and "\x00" not in text and os.path.isabs(text):
            found.append(text)
    return found


def _home_dir(env):
    """Real path of the user's home directory, or None when it cannot be determined."""
    candidates = [(env or {}).get("HOME"), os.path.expanduser("~")]
    for value in candidates:
        if isinstance(value, str) and value and "\x00" not in value and os.path.isabs(value):
            return os.path.realpath(value)
    return None


def _working_dir():
    try:
        return os.path.realpath(os.getcwd())
    except OSError:
        return None


def _regular_executable(candidate):
    try:
        real = os.path.realpath(candidate)
        mode = os.stat(real).st_mode
    except (OSError, ValueError):
        return None
    return real if stat.S_ISREG(mode) and os.access(real, os.X_OK) else None


def _within(path, base):
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


# --------------------------------------------------------------------------- routing line

def routing_line(paths, stack_py=None):
    """The one SessionStart line naming the context CLIs that are present, or None when none is.

    ``paths`` maps "graphify", "leanctx" and "agentmemory" to absolute executable paths, None when absent.
    agentmemory is routed through ``stack_py`` (its recall runs via stack.py), so it is omitted without that path.
    Tools appear in the fixed order graphify, leanctx, agentmemory. When the full line would exceed LINE_CAP the
    command examples are dropped first; then each tool, in that priority order, is kept when the compact line still
    fits with it. A tool whose path is too long to fit is skipped, and a later, shorter one may still appear: a
    partial route beats none, and the line never reorders tools. Paths are shell-quoted in the commands.
    """
    return routing_plan(paths, stack_py)[0]


def routing_plan(paths, stack_py=None):
    """``(line, tools)``: the routing_line and the tools it names, in order (``(None, [])`` when none fits)."""
    stack = _usable_path(stack_py)
    items = []
    for tool in TOOL_ORDER:
        path = _usable_path((paths or {}).get(tool))
        if path is None or (tool == "agentmemory" and stack is None):
            continue
        items.append((tool, path))
    if not items:
        return None, []
    full = _render(items, stack, True)
    if len(full) <= LINE_CAP:
        return full, [tool for tool, _ in items]
    kept = []  # examples are gone; keep tools in priority order while the compact line still fits
    for item in items:
        if len(_render(kept + [item], stack, False)) <= LINE_CAP:
            kept.append(item)
    return (_render(kept, stack, False), [tool for tool, _ in kept]) if kept else (None, [])


def _render(items, stack, examples):
    parts = [_item(tool, path, stack, examples) for tool, path in items]
    return LINE_PREFIX + " " + "; ".join(parts) + "."


def _item(tool, path, stack, examples):
    path = shlex.quote(path)
    stack = shlex.quote(stack) if stack is not None else None
    if tool == "graphify":
        if examples:
            return 'graphify: `%s query "<q>" --graph graphify-out/graph.json` (also affected/explain)' % path
        return "graphify: `%s` (query, affected, explain)" % path
    if tool == "leanctx":
        if examples:
            return "leanctx: `%s read <file> -m map` for orientation, `%s grep <pat>`, %s" % (path, path, RULE)
        return "leanctx: `%s` (read, grep), %s" % (path, RULE)
    if examples:
        return 'agentmemory: `python3 %s recall "<q>"`' % stack
    return "agentmemory: `python3 %s recall`" % stack


def _usable_path(value):
    """The value as an absolute, single-line path string without backticks (it is shown inside a backtick span);
    None for anything else."""
    if value is None:
        return None
    try:
        text = os.fspath(value)
    except TypeError:
        return None
    if not isinstance(text, str) or not text or not os.path.isabs(text) or _CONTROL.search(text) or "`" in text:
        return None
    return text


# --------------------------------------------------------------------------- agentmemory recall

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A loopback call never follows a redirect: a 3xx surfaces as an HTTPError instead of a request elsewhere."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _loopback_opener():
    """Opener that ignores environment proxies (loopback is never routed through one) and does not follow redirects."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _default_opener(request, timeout):
    return _loopback_opener().open(request, timeout=timeout)


class _BodyTooLarge(ValueError):
    pass


def _read_body(response, deadline, cap=RECALL_BODY_CAP):
    """Read the body in chunks; past ``deadline`` (time.monotonic) raise TimeoutError, past ``cap`` bytes refuse it."""
    chunks, size = [], 0
    try:
        # HTTPResponse.read waits to fill the buffer; read1 returns available bytes so a drip cannot hide the deadline.
        read = getattr(response, "read1", None) or response.read
        while time.monotonic() <= deadline:
            chunk = read(_CHUNK)
            if not chunk:
                if time.monotonic() <= deadline:
                    return b"".join(chunks)
                break
            size += len(chunk)
            if size > cap:
                raise _BodyTooLarge("recall reply exceeds %d bytes" % cap)
            chunks.append(chunk)
        raise TimeoutError("recall exceeded its total deadline")
    finally:
        closer = getattr(response, "close", None)
        if callable(closer):
            closer()


def recall(query, env, timeout=1.0, limit=5, opener=None):
    """POST a memory search to the local agentmemory server.

    Returns {"ok": True, "results": <parsed JSON>} on success, or {"ok": False, "reason": ...} with reason
    "non_loopback" (the base URL is not http(s) to 127.0.0.1, localhost or ::1; nothing is sent), "memory_offline"
    (refused, timed out or unreachable), "http_error" (with "status") or "bad_response" (body is not JSON, or is
    larger than RECALL_BODY_CAP). ``timeout`` bounds each socket operation and, from the start of the call, the
    whole exchange: the body is read in chunks and abandoned once that total deadline passes (one blocked read can
    overrun it by at most ``timeout``).
    ``opener(request, timeout)`` replaces the network call in tests.
    """
    base = ((env or {}).get("AGENTMEMORY_URL") or DEFAULT_AGENTMEMORY_URL).rstrip("/")
    try:
        parts = urllib.parse.urlsplit(base)
        host = parts.hostname
    except ValueError:
        return {"ok": False, "reason": "non_loopback"}
    if parts.scheme not in ("http", "https") or host not in LOOPBACK_HOSTS:
        return {"ok": False, "reason": "non_loopback"}
    body = json.dumps({"query": query, "limit": limit}).encode("utf-8")
    request = urllib.request.Request(
        base + "/agentmemory/smart-search", data=body, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        deadline = time.monotonic() + timeout
        text = _read_body((opener or _default_opener)(request, timeout), deadline)
    except _BodyTooLarge:
        return {"ok": False, "reason": "bad_response"}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": "http_error", "status": exc.code}
    except (OSError, http.client.HTTPException):
        return {"ok": False, "reason": "memory_offline"}
    try:
        results = json.loads(text)
    except ValueError:
        return {"ok": False, "reason": "bad_response"}
    return {"ok": True, "results": results}
