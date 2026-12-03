"""Optimax read-only PreToolUse dispatch guard (Claude Code and Codex).

In a session that is `on` in the project's ledger, a helper dispatch (Claude `Agent`/`Task`, Codex
`spawn_agent`) is denied unless it names a reservation from `performance.py prepare` for this session and
its current generation that is not assessed yet, or carries an explicit non-implementation escape.

Claude (`Agent`/`Task`): the brief carries a line `optimax-run: <run_id>`. The escape is
`optimax-run: unscored (review|controller-error)`; `unscored (research)` and `unscored (native)` are
allowed only when `subagent_type` is a read-only type (Explore, Plan, claude-code-guide, web-fetch), so an
edit-capable helper cannot be labeled as research.

Codex (`spawn_agent`): the host encrypts `tool_input.message`, so the brief is invisible; only `task_name`,
`model` and `reasoning_effort` are readable. A readable `optimax-run:` marker anywhere in `tool_input` still
wins, with the Claude rules. Otherwise Rule 1: a task name containing `ox_<12 lowercase hex>` (prepare's
`task_name_marker`) must be the unique prefix of a pending run of this session and generation. Escape: a
task name containing `ox_unscored_(review|research|controller_error)`. Rule 2, with no `ox_` token: allow
when any pending Codex run of this session matches the spawn's model and normalized reasoning effort (or
any pending Codex run, if either field is missing). A Claude-platform reservation never satisfies a Codex
spawn, and a Rule 1 match is not denied for a model or effort mismatch.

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
import stat
import sys

_STDIN_LIMIT = 4 * 1024 * 1024
_LEDGER_LIMIT = 16 * 1024 * 1024
_SCAN_FILES = 32
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MARKER_LINE = re.compile(r"^[ \t>*+-]*optimax-run:[ \t]*(.*?)[ \t`]*$", re.MULTILINE)
_UNSCORED = re.compile(r"unscored[ \t]*\((review|research|native|controller-error)\)")
_READ_ONLY_TYPES = frozenset(("explore", "plan", "claude-code-guide", "web-fetch"))
_TASK_TOKEN = re.compile(r"ox_([0-9a-f]{12})")
_TASK_UNSCORED = re.compile(r"ox_unscored_(?:review|research|controller_error)")
_OFF_VALUES = ("0", "false", "no", "off")
_SUBAGENT_KEYS = ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path")
_TEXT_LIMIT = 2 * 1024 * 1024


class _Allow(Exception):
    """Raised anywhere to allow the dispatch silently."""


def _read_stdin(limit=_STDIN_LIMIT, idle=1.0):
    chunks, total = [], 0
    descriptor = sys.stdin.fileno()
    if os.name == "nt":
        data = sys.stdin.buffer.read(limit + 1)
        chunks, total = [data], len(data)
    else:
        import select
        while total <= limit:
            if not select.select([descriptor], [], [], idle)[0]:
                break
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    if total > limit:
        raise _Allow
    return json.loads(b"".join(chunks))


def _is_dispatch(name):
    return isinstance(name, str) and (name in ("Agent", "Task") or name.endswith("spawn_agent"))


def _is_codex(name):
    return name.endswith("spawn_agent") and name not in ("Agent", "Task")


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
    base = env.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    if not isinstance(base, str) or not base or "\x00" in base or not os.path.isdir(base):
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
    codex = _is_codex(payload["tool_name"])
    markers = _markers(tool_input) if tool_input is not None else []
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
            if codex or match.group(1) in ("review", "controller-error") or read_only:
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
        problem = _codex_decide(fields, mine, assessed, generation) or problem
    return _deny_reason(root, _user_of(path), session, here, host, problem, mine)


def _codex_decide(fields, mine, assessed, generation):
    """Apply the task-name rules of a Codex spawn: raise _Allow, or return a problem (or None) for the denial."""
    pending = [data for run_id, data in mine
               if data.get("session_generation") == generation and run_id not in assessed]
    name = fields.get("task_name")
    name = name if isinstance(name, str) else ""
    if _TASK_UNSCORED.search(name):
        raise _Allow
    token = _TASK_TOKEN.search(name)
    if token:
        prefix = token.group(1)
        matches = [run_id for run_id, _ in mine if run_id.startswith(prefix)]
        if len(matches) > 1:
            return ("ambiguous", prefix)
        if not matches:
            return ("unknown", prefix)
        data = dict(mine)[matches[0]]
        if data.get("session_generation") != generation:
            return ("stale", prefix)
        if matches[0] in assessed:
            return ("assessed", prefix)
        raise _Allow
    pending = [data for data in pending if data.get("platform") == "codex"]
    if not pending:
        return None
    model, effort = fields.get("model"), fields.get("reasoning_effort")
    if not isinstance(model, str) or not isinstance(effort, str) or not model.strip() or not effort.strip():
        raise _Allow
    model, effort = model.strip().casefold(), _normalize_effort(effort)
    for data in pending:
        launched_model, launched_effort = data.get("model_id"), data.get("effort")
        if (isinstance(launched_model, str) and isinstance(launched_effort, str)
                and launched_model.strip().casefold() == model and _normalize_effort(launched_effort) == effort):
            raise _Allow
    return ("mismatch", None)


def _example(host, mine):
    """One-line request.json for the prepare command, from this session's latest launch on this host."""
    latest = next((data for _, data in reversed(mine) if data.get("platform") == host), None)
    request = {"platform": host, "role": "<executor|advisor>", "tier": "<low|medium|high|design>"}
    if latest is not None and isinstance(latest.get("models"), dict) and isinstance(latest.get("available_steps"), list):
        request.update(models=latest["models"], available_steps=latest["available_steps"])
    else:
        request.update(models={"<family>": "<model id>"}, available_steps="<ladder step indices available>")
    return json.dumps(request, separators=(",", ":"))


def _deny_reason(root, user, session, here, host, problem, mine):
    command = 'python3 -I -B "{}" --root "{}" --user {} --session {} prepare <request.json>'.format(
        os.path.join(here, "performance.py"), root, user, session)
    lines = ["Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:", command,
             _example(host, mine)]
    if host == "codex":
        lines.append("Then name the task `ox_<first 12 of run_id>_<label>` (task_name_marker in the prepare output); "
                     "Codex hides the brief from hooks.")
    else:
        lines.append("Then put `optimax-run: <run_id>` on its own line in the brief.")
    if problem == "bare":
        lines.append("`optimax-run: unscored` needs a category: review, research or controller-error.")
    elif problem == "invalid":
        lines.append("The optimax-run marker is not a run id or `unscored (<category>)`.")
    elif problem == "edit":
        lines.append("This agent type can edit files: prepare it, or use a read-only agent type (Explore, Plan)")
    elif problem and problem[0] == "mismatch":
        lines.append("No pending prepared Codex run of this session matches this spawn's model and reasoning effort.")
    elif problem:
        state, run_id = problem
        lines.append({
            "unknown": "Marker run {} is unknown in this ledger.",
            "other": "Marker run {} belongs to another session.",
            "stale": "Marker run {} is stale: it was prepared before this session was last re-enabled.",
            "assessed": "Marker run {} is already assessed; prepare a new run.",
            "ambiguous": "Marker run {} is ambiguous: more than one run of this session starts with it.",
        }[state].format(run_id))
    if host == "codex":
        lines.append("Only for a non-implementation helper: name it `ox_unscored_review`, `ox_unscored_research` "
                     "or `ox_unscored_controller_error`.")
    else:
        lines.append("Only for a non-implementation helper (reviewer, or read-only research with Explore/Plan): "
                     "`optimax-run: unscored (review|research|controller-error)`.")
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
