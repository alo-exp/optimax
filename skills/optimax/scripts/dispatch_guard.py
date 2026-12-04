"""Optimax read-only PreToolUse dispatch guard (Claude Code and Codex).

In a session that is `on` in the project's ledger, a helper dispatch (Claude `Agent`/`Task`, Codex
`spawn_agent`) is denied unless it names a reservation from `performance.py prepare` for this session and
its current generation that is not assessed yet, or carries an explicit non-implementation escape.

Claude (`Agent`/`Task`): the brief carries a line `optimax-run: <run_id>` that names a Claude-platform
reservation. A marker counts only when the whole line is `optimax-run: ...` (surrounding whitespace allowed): a
list item, a quotation or inline prose does not count. The escape is `optimax-run: unscored (<category>)`;
`review`, `research` and `native` are allowed only when `subagent_type` is a read-only type (Explore, Plan,
claude-code-guide, web-fetch), so an edit-capable helper cannot be labeled as a reviewer or researcher;
`controller-error` is allowed for any type.

Codex (`spawn_agent`, reported as `spawn_agent` or `collaborationspawn_agent`; any other tool name that merely
ends in `spawn_agent`, such as a Claude MCP tool, is not a Codex spawn and is allowed): the host encrypts
`tool_input.message`, so the brief and every `optimax-run:` marker in it are ignored. Only `task_name`, `model`
and `reasoning_effort` are readable. When the payload has a `task_name` key, it must contain `ox_<12 lowercase
hex>` (prepare's `task_name_marker`) that is the unique prefix of a pending Codex run of this session and
generation, or be exactly `ox_unscored_review` or `ox_unscored_research`, each optionally followed by `_<digits>`.
Only when the payload has no `task_name` key at all, the spawn is allowed when its model and normalized reasoning
effort (both required) match a pending Codex run of this session. A run marker or token satisfies a dispatch only
when the launch row's platform is the host's, and a token match is not denied for a model or effort mismatch.

The guard is stateless, read-only and fails open: it takes no lock, writes nothing (not even
`__pycache__`; run it with `-B`), runs no subprocess and never validates the ledger. It reads the ledger
once, without following symlinks, and looks only at the session rows, this session's launch rows, the
launch rows of marker run ids and the assessment run ids. Any doubt (unreadable or oversize file, parse
error, unexpected exception, nested helper, unknown session) allows the dispatch. Limits: it cannot see
whether one run id is reused by two spawns, and it does nothing on a host that has not trusted the hook.
Opt out with OPTIMAX_GUARD=0 or OPTIMAX_AUTOACTIVATE=0. Standard library only.
"""
import csv
import io
import json
import os
import re
import shlex
import stat
import sys
import time

_STDIN_LIMIT = 4 * 1024 * 1024
_STDIN_SECONDS = 10.0
_LEDGER_LIMIT = 16 * 1024 * 1024
_SCAN_FILES = 32
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MARKER_LINE = re.compile(r"^[ \t]*optimax-run:[ \t]*(.*?)[ \t]*$", re.MULTILINE)
_UNSCORED = re.compile(r"unscored[ \t]*\((review|research|native|controller-error)\)")
_READ_ONLY_TYPES = frozenset(("explore", "plan", "claude-code-guide", "web-fetch"))
_TASK_TOKEN = re.compile(r"ox_([0-9a-f]{12})")
_TASK_UNSCORED = re.compile(r"ox_unscored_(?:review|research)(?:_[0-9]+)?")
_CODEX_TOOLS = frozenset(("spawn_agent", "collaborationspawn_agent"))
_OFF_VALUES = ("0", "false", "no", "off")
_SUBAGENT_KEYS = ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path")
_TEXT_LIMIT = 2 * 1024 * 1024


class _Allow(Exception):
    """Raised anywhere to allow the dispatch silently."""


def _read_stdin(limit=_STDIN_LIMIT, seconds=_STDIN_SECONDS):
    """Read the hook payload to EOF (or to a complete JSON document), never stopping at an idle gap."""
    chunks, total = [], 0
    descriptor = sys.stdin.fileno()
    if os.name == "nt":
        data = sys.stdin.buffer.read(limit + 1)
        chunks, total = [data], len(data)
    else:
        import select
        deadline = time.monotonic() + seconds
        while total <= limit:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([descriptor], [], [], remaining)[0]:
                break
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if chunk.rstrip().endswith(b"}"):  # a host that keeps stdin open: stop once the document is complete
                try:
                    return json.loads(b"".join(chunks))
                except ValueError:
                    pass
    if total > limit:
        raise _Allow
    return json.loads(b"".join(chunks))


def _is_dispatch(name):
    return isinstance(name, str) and (name in ("Agent", "Task") or name in _CODEX_TOOLS)


def _is_codex(name):
    return name in _CODEX_TOOLS


def _normalize_effort(value):
    text = re.sub(r"[^a-z0-9]", "", value.lower())
    return {"extrahigh": "xhigh", "med": "medium"}.get(text, text)


def _strings(value, out, budget):
    """Collect string values of a JSON structure (bounded depth and size)."""
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, str):
            budget[0] -= len(item)
            if budget[0] < 0:
                raise _Allow
            out.append(item)
        elif depth < 12 and isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif depth < 12 and isinstance(item, (list, tuple)):
            stack.extend((child, depth + 1) for child in item)


def _markers(tool_input):
    """Return the marker values (text after `optimax-run:`) found on their own lines, in order."""
    texts = []
    _strings(tool_input, texts, [_TEXT_LIMIT])
    found = []
    for text in texts:
        if "optimax-run:" in text:
            found.extend(match.group(1).strip() for match in _MARKER_LINE.finditer(text.replace("\r", "\n")))
    return found


def _read_ledger(path):
    """Return the ledger text, or raise _Allow for a missing, linked, special or oversize file."""
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
             | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        descriptor = os.open(path, flags)
    except OSError:
        raise _Allow from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LEDGER_LIMIT:
            raise _Allow
        chunks, total = [], 0
        while total <= _LEDGER_LIMIT:
            chunk = os.read(descriptor, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > _LEDGER_LIMIT:
            raise _Allow
    finally:
        os.close(descriptor)
    return b"".join(chunks).decode("utf-8")


def _scan(text, session, wanted):
    """One pass over a ledger. Returns (session_data or None, launches, assessed).

    `launches` maps run id to launch data, in ledger order, for every launch of this session plus the
    launches of the `wanted` marker run ids; `assessed` holds every assessed run id.
    """
    csv.field_size_limit(_LEDGER_LIMIT)
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if not header or "event_type" not in header or "data" not in header or "run_id" not in header:
        raise _Allow
    kind, ident, data_at = header.index("event_type"), header.index("run_id"), header.index("data")
    width = max(kind, ident, data_at) + 1
    current, launches, assessed = None, {}, set()
    for row in reader:
        if len(row) < width:
            continue
        event = row[kind]
        if event == "session":
            if session in row[data_at]:
                data = json.loads(row[data_at])
                if isinstance(data, dict) and data.get("session") == session:
                    current = data
        elif event == "launch":
            if row[ident] in wanted or session in row[data_at]:
                data = json.loads(row[data_at])
                if isinstance(data, dict):
                    launches[row[ident]] = data
        elif event == "assessment":
            assessed.add(row[ident])
    return current, launches, assessed


def _ledger_paths(root, users):
    """Candidate ledgers: the named users first, then a bounded scan of model-perf."""
    directory = os.path.join(root, "model-perf")
    seen = []
    for user in users:
        if user and _SAFE_ID.fullmatch(user):
            path = os.path.join(directory, user + "-model-perf.csv")
            if path not in seen:
                seen.append(path)
    yield from seen
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith("-model-perf.csv"))
    except OSError:
        return
    for name in names[:_SCAN_FILES]:
        path = os.path.join(directory, name)
        if path not in seen:
            yield path


def _user_of(path):
    return os.path.basename(path)[:-len("-model-perf.csv")]


def _decide(payload, env):
    if str(env.get("OPTIMAX_GUARD", "")).strip().lower() in _OFF_VALUES:
        raise _Allow
    if str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _OFF_VALUES:
        raise _Allow
    if not isinstance(payload, dict) or not _is_dispatch(payload.get("tool_name")):
        raise _Allow
    if any(payload.get(key) for key in _SUBAGENT_KEYS):
        raise _Allow  # a nested helper cannot run prepare
    session = payload.get("session_id")
    if not isinstance(session, str) or not _SESSION_ID.fullmatch(session):
        raise _Allow
    codex = _is_codex(payload["tool_name"])
    # A Codex session launched from a Claude terminal inherits CLAUDE_PROJECT_DIR, so Codex trusts its own cwd first.
    candidates = (payload.get("cwd"), env.get("CLAUDE_PROJECT_DIR")) if codex else (env.get("CLAUDE_PROJECT_DIR"), payload.get("cwd"))
    base = next((item for item in candidates if isinstance(item, str) and item and "\x00" not in item
                 and os.path.isdir(item)), None)
    if base is None:
        raise _Allow
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import activation  # standard library only; imported after the cheap checks above
    root = str(activation.primary_root(base))
    directory = os.path.join(root, "model-perf")
    try:
        if stat.S_ISLNK(os.lstat(directory).st_mode) or not os.path.isdir(directory):
            raise _Allow
    except OSError:
        raise _Allow from None
    users = [env.get("OPTIMAX_USER")]
    if not users[0]:
        try:
            users = [activation.resolve(root, env=env).get("user_id")]
        except Exception:
            users = []
    tool_input = payload.get("tool_input")
    if codex and not isinstance(tool_input, dict):
        raise _Allow
    # Codex encrypts the brief, so a readable marker there is never evidence of a prepared run.
    markers = [] if codex or tool_input is None else _markers(tool_input)
    wanted = {value for value in markers if _RUN_ID.fullmatch(value) and not value.startswith("unscored")}
    found = None
    for path in _ledger_paths(root, users):
        try:
            text = _read_ledger(path)
            if session not in text:
                continue
            current, launches, assessed = _scan(text, session, wanted)
        except (_Allow, ValueError, UnicodeError, csv.Error):
            continue  # an unreadable, oversize, linked or corrupt candidate never blocks a dispatch
        if current is not None:
            found = (path, current, launches, assessed)
            break
    if found is None:
        raise _Allow
    path, current, launches, assessed = found
    if current.get("enabled") is not True or not isinstance(current.get("generation"), str):
        raise _Allow
    generation = current["generation"]
    fields = tool_input if isinstance(tool_input, dict) else {}
    subagent = fields.get("subagent_type")
    read_only = isinstance(subagent, str) and subagent.strip().casefold() in _READ_ONLY_TYPES
    problem = None
    for value in markers:
        match = _UNSCORED.fullmatch(value)
        if match:
            if match.group(1) == "controller-error" or read_only:
                raise _Allow
            problem = problem or "edit"
        elif value == "unscored" or value.startswith("unscored"):
            problem = problem or "bare"
        elif not _RUN_ID.fullmatch(value):
            problem = problem or "invalid"
        else:
            launch = launches.get(value)
            if launch is None:
                state = "unknown"
            elif launch.get("session") != session:
                state = "other"
            elif launch.get("platform") != "claude":
                state = "platform"
            elif launch.get("session_generation") != generation:
                state = "stale"
            elif value in assessed:
                state = "assessed"
            else:
                raise _Allow
            problem = problem or (state, value)
    mine = [(run_id, data) for run_id, data in launches.items() if data.get("session") == session]
    host = "codex" if codex else "claude"
    if codex:
        problem = _codex_decide(fields, mine, assessed, generation)
    return _deny_reason(root, _user_of(path), session, here, host, problem, mine)


def _codex_decide(fields, mine, assessed, generation):
    """Apply the task-name rules of a Codex spawn: raise _Allow, or return a problem (or None) for the denial."""
    mine = [(run_id, data) for run_id, data in mine if isinstance(data, dict)]
    if "task_name" in fields:
        name = fields["task_name"]
        name = name if isinstance(name, str) else ""
        if _TASK_UNSCORED.fullmatch(name):
            raise _Allow
        token = _TASK_TOKEN.search(name)
        if not token:
            return None
        prefix = token.group(1)
        matches = [(run_id, data) for run_id, data in mine if run_id.startswith(prefix)]
        codex_matches = [(run_id, data) for run_id, data in matches if data.get("platform") == "codex"]
        if len(codex_matches) > 1:
            return ("ambiguous", prefix)
        if not codex_matches:
            return ("platform" if matches else "unknown", prefix)
        run_id, data = codex_matches[0]
        if data.get("session_generation") != generation:
            return ("stale", prefix)
        if run_id in assessed:
            return ("assessed", prefix)
        raise _Allow
    pending = [data for run_id, data in mine
               if data.get("session_generation") == generation and run_id not in assessed
               and data.get("platform") == "codex"]
    if not pending:
        return None
    model, effort = fields.get("model"), fields.get("reasoning_effort")
    if not isinstance(model, str) or not isinstance(effort, str) or not model.strip() or not effort.strip():
        return ("incomplete", None)
    model, effort = model.strip().casefold(), _normalize_effort(effort)
    for data in pending:
        launched_model, launched_effort = data.get("model_id"), data.get("effort")
        if (isinstance(launched_model, str) and isinstance(launched_effort, str)
                and launched_model.strip().casefold() == model and _normalize_effort(launched_effort) == effort):
            raise _Allow
    return ("mismatch", None)


_FIRST_EXAMPLES = {
    "claude": {"models": {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
                          "fable": "claude-fable-5-2"}, "available_steps": list(range(8))},
    "codex": {"models": {"terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol"}, "available_steps": list(range(7))},
}


def _example(host, mine):
    """One-line request.json for the prepare command.

    With no earlier launch of this session on this host: the host's model map with a concrete role and tier.
    Otherwise the models and steps of the latest launch, with the role and tier left to choose.
    """
    latest = next((data for _, data in reversed(mine) if isinstance(data, dict) and data.get("platform") == host), None)
    if latest is not None and isinstance(latest.get("models"), dict) and isinstance(latest.get("available_steps"), list):
        request = {"platform": host, "role": "<executor|advisor>", "tier": "<low|medium|high|design>",
                   "models": latest["models"], "available_steps": latest["available_steps"]}
    else:
        request = dict({"platform": host, "role": "executor", "tier": "low"}, **_FIRST_EXAMPLES[host])
    return json.dumps(request, separators=(",", ":"))


_PROBLEM_LINES = {
    "unknown": "Marker run {} is unknown in this ledger.",
    "other": "Marker run {} belongs to another session.",
    "platform": "Marker run {} was reserved for another platform than this host.",
    "stale": "Marker run {} is stale: it was prepared before this session was last re-enabled.",
    "assessed": "Marker run {} is already assessed; prepare a new run.",
    "ambiguous": "Marker run {} is ambiguous: more than one run of this session starts with it.",
}


def _deny_reason(root, user, session, here, host, problem, mine):
    command = "python3 -I -B {} --root {} --user {} --session {} prepare <request.json>".format(
        shlex.quote(os.path.join(here, "performance.py")), shlex.quote(root), shlex.quote(user), shlex.quote(session))
    lines = ["Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:", command,
             _example(host, mine)]
    if host == "codex":
        lines.append("Then name the task `ox_<first 12 of run_id>_<label>` (task_name_marker in the prepare output); "
                     "Codex hides the brief from hooks.")
    else:
        lines.append("Then put `optimax-run: <run_id>` on its own line in the brief.")
    if problem == "bare":
        lines.append("`optimax-run: unscored` needs a category: review, research, native or controller-error.")
    elif problem == "invalid":
        lines.append("The optimax-run marker is not a run id or `unscored (<category>)`.")
    elif problem == "edit":
        lines.append("This agent type can edit files: prepare it, or use a read-only agent type (Explore, Plan)")
    elif problem and problem[0] == "mismatch":
        lines.append("No pending prepared Codex run of this session matches this spawn's model and reasoning effort.")
    elif problem and problem[0] == "incomplete":
        lines.append("Without a task name, a spawn must set both model and reasoning effort to match a prepared run.")
    elif problem:
        state, run_id = problem
        lines.append(_PROBLEM_LINES[state].format(run_id))
    if host == "codex":
        lines.append("Read-only review and research helpers are documented in the optimax skill")
    else:
        lines.append("Only for a non-implementation helper: `optimax-run: unscored (review|research|native|controller-error)`; "
                     "review, research and native need a read-only agent type (Explore, Plan, claude-code-guide, web-fetch).")
    return "\n".join(lines)


def main():
    try:
        payload = _read_stdin()
        reason = _decide(payload, os.environ)
    except BaseException:  # fail open on every doubt, including _Allow
        return 0
    try:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}) + "\n")
        sys.stdout.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
