"""Optimax read-only PreToolUse dispatch guard (Claude Code and Codex).

In a session that is `on` in the project's ledger, a helper dispatch (Claude `Agent`/`Task`, Codex
`spawn_agent`) is denied unless it names a reservation from `performance.py prepare` for this session, this
platform and its current generation that is not assessed yet, or carries an explicit non-implementation escape.

Claude (`Agent`/`Task`): the brief carries a line that is exactly `optimax-run: <run_id>`. After stripping at
most three leading spaces, trailing whitespace and one optional pair of wrapping backticks, nothing else may
be on the line: no list, quote, bold, numbering, heading or trailing text. Only top-level string fields of the
tool input are read (not `description`), plus `items[].text`, and lines inside ``` or ~~~ fences are ignored.
More than one distinct marker line denies. The escape is `optimax-run: unscored (review|controller-error)`;
`unscored (research)` and `unscored (native)` are allowed only when `subagent_type` is a read-only type
(Explore, Plan, claude-code-guide, web-fetch), so an edit-capable helper cannot be labeled as research.

Codex (`spawn_agent`, also `collaborationspawn_agent`; never an `mcp__` tool, which gets the Claude rules): the
host encrypts `tool_input.message`, so the brief is invisible; only `task_name` and a few small fields are
readable. The last `/`-segment of `task_name` must be a full match of `ox_<12 lowercase hex>` plus an optional
`_label` (prepare's `task_name_marker`), the unique prefix of a pending Codex run of this session and
generation; or `ox_unscored_(review|research|controller_error)` plus an optional `_label` for a
non-implementation helper (`research` is refused for `agent_type` worker); or `ox_guard_selftest`, which is
always denied in an `on` session with a recognisable message (the guard self-test). A readable `optimax-run:`
run marker in a top-level field still counts; a plaintext `unscored (...)` marker is ignored on Codex. There is
no model or effort fallback: a spawn without such a name is denied and the text names the task name to use for
each pending run. A reservation of the other platform never satisfies a spawn. Role, tier and model are not in
a Claude payload and cannot be bound at dispatch; the receipt check at `assess` is the backstop.

Ledgers: the guard looks at every ledger under `model-perf/` that holds the session (named users first, then
the newest files, at most 256 files and 2.5 seconds), and at the project root named by `CLAUDE_PROJECT_DIR`
then the payload `cwd` (primary checkout of each). The session is guarded if the latest session row of ANY
holder says on, a marker is valid if ANY such holder validates it, and `OPTIMAX_USER` naming a ledger that holds
the session selects it alone. A bad row never hides the session: it is skipped, the last parseable state
stands (a session known only from bad rows counts as on), and the deny text switches to a recovery variant
that names `doctor` and `off`. A nested helper (a non-empty string `agent_id`, `subagent_id`,
`parent_session_id`, `parent_thread_id` or `agent_path` at the top level) is allowed: it cannot run prepare.

The guard is stateless, read-only and fails open: it takes no lock, writes nothing (not even `__pycache__`;
run it with `-B`), runs no subprocess and never validates the ledger. It reads each ledger once, without
following symlinks. Any doubt (unreadable or oversize file, no valid header, unexpected exception, nested
helper, unknown session, scan budget spent) allows the dispatch. Limits: it cannot see whether one run id is
reused by two spawns, and it does nothing on a host that has not trusted the hook. Opt out with
OPTIMAX_GUARD=0 or OPTIMAX_AUTOACTIVATE=0. Standard library only; Python 3.9 or newer.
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

_VERSION = "0.7.6"
_STDIN_LIMIT = 4 * 1024 * 1024
_STDIN_DEADLINE = 3.5
_LEDGER_LIMIT = 16 * 1024 * 1024
_SCAN_FILES = 256
_SCAN_SECONDS = 2.5
_LISTING_LIMIT = 4096
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MARKER_LINE = re.compile(r"optimax-run:[ \t]*(.*)")
_NEAR_MISS = re.compile(r"optimax[-_ ]?run", re.IGNORECASE)
_FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_UNSCORED = re.compile(r"unscored[ \t]*\((review|research|native|controller-error)\)")
_READ_ONLY_TYPES = frozenset(("explore", "plan", "claude-code-guide", "web-fetch"))
_READ_ONLY_TEXT = "Explore, Plan, claude-code-guide, web-fetch"
_TASK_TOKEN = re.compile(r"ox_([0-9a-f]{12})(?:_[A-Za-z0-9_-]{0,64})?")
_TASK_UNSCORED = re.compile(r"ox_unscored_(review|research|controller_error)(?:_[a-z0-9_]{1,48})?")
_SELFTEST_NAME = "ox_guard_selftest"
_OFF_VALUES = ("0", "false", "no", "off")
_SUBAGENT_KEYS = ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path")
_TEXT_LIMIT = 2 * 1024 * 1024
_REQUEST_PATH = "/tmp/optimax-request.json"
_FIRST_LINE = "Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:"
_PLACEHOLDER_STEPS = "<ladder step indices available>"
_PENDING_SHOWN = 4


class _Allow(Exception):
    """Raised anywhere to allow the dispatch silently."""


def _read_stdin(limit=_STDIN_LIMIT, deadline=_STDIN_DEADLINE):
    """Read the hook payload: return as soon as the buffer is one complete JSON object, else at EOF or the deadline.

    A host that leaves stdin open costs no waiting; a slow writer gets `deadline` seconds in all. Partial JSON
    at the deadline raises (the caller fails open).
    """
    chunks, total = [], 0
    descriptor = sys.stdin.fileno()
    if os.name == "nt":
        data = sys.stdin.buffer.read(limit + 1)
        chunks, total = [data], len(data)
    else:
        import select
        end = time.monotonic() + deadline
        while total <= limit:
            remaining = end - time.monotonic()
            if remaining <= 0 or not select.select([descriptor], [], [], remaining)[0]:
                break
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if chunk.rstrip()[-1:] == b"}":
                try:
                    return json.loads(b"".join(chunks))
                except ValueError:
                    pass  # a `}` inside a larger, still incomplete document
    if total > limit:
        raise _Allow
    return json.loads(b"".join(chunks))


def _is_dispatch(name):
    return isinstance(name, str) and (name in ("Agent", "Task") or name.endswith("spawn_agent"))


def _is_codex(name):
    """A Codex spawn tool: `spawn_agent`, or a host-prefixed one such as `collaborationspawn_agent`, never an MCP tool."""
    return name.endswith("spawn_agent") and not name.startswith("mcp__")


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


def _brief_texts(tool_input):
    """The strings a marker may live in: top-level string fields except `description`, and `items[].text`."""
    texts = []
    if isinstance(tool_input, dict):
        for key, value in tool_input.items():
            if isinstance(value, str) and key != "description":
                texts.append(value)
            elif key == "items" and isinstance(value, list):
                texts.extend(item["text"] for item in value
                             if isinstance(item, dict) and isinstance(item.get("text"), str))
    if sum(len(text) for text in texts) > _TEXT_LIMIT:
        raise _Allow
    return texts


def _marker_value(line):
    """The value after `optimax-run:` when `line` is a marker line, else None.

    After stripping at most three leading spaces, trailing whitespace and one optional pair of wrapping
    backticks, the line must be exactly `optimax-run: <value>`: no list, quote, bold, number or heading.
    """
    if line[:4] == "    " or line[:1] == "\t":
        return None
    text = line.strip(" ").rstrip()
    if len(text) > 1 and text[0] == "`" and text[-1] == "`":
        text = text[1:-1]
    match = _MARKER_LINE.fullmatch(text)
    return match.group(1).strip() if match else None


def _markers(tool_input):
    """Return the marker values (text after `optimax-run:`) of the brief's marker lines, in order.

    Lines inside ``` or ~~~ fences are ignored (an unclosed fence runs to the end of its text).
    """
    found = []
    for text in _brief_texts(tool_input):
        if "optimax-run:" not in text:
            continue
        fence = None
        for line in re.split(r"\r\n|\r|\n", text):
            if fence is not None:
                closing = line.strip(" ").rstrip()
                if (line[:4] != "    " and closing and set(closing) == {fence[0]}
                        and len(closing) >= len(fence)):
                    fence = None
                continue
            opening = _FENCE_OPEN.fullmatch(line)
            if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
                fence = opening.group(1)
                continue
            value = _marker_value(line)
            if value is not None:
                found.append(value)
    return found


def _mentions_marker(tool_input):
    """True when any string anywhere in the tool input mentions an optimax-run marker (for the near-miss hint)."""
    texts = []
    _strings(tool_input, texts, [_TEXT_LIMIT])
    return any(_NEAR_MISS.search(text) for text in texts)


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
    return b"".join(chunks).decode("utf-8", "replace")


class _Scan(object):
    """What one pass over a ledger found."""

    __slots__ = ("current", "launches", "assessed", "damaged", "bad_line", "mentioned", "bound")

    def __init__(self):
        self.current = None       # the last parseable session row of this session
        self.launches = {}        # run id -> launch data (this session's, plus the wanted marker run ids)
        self.assessed = set()     # every assessed run id
        self.damaged = False      # a row the controller would refuse was seen
        self.bad_line = None      # line number of the first such row, when known
        self.mentioned = False    # a bad row mentions this session
        self.bound = None         # the project root the ledger's metadata row is bound to

    def flag(self, line, mentions):
        self.damaged = True
        if self.bad_line is None and line:
            self.bad_line = line
        if mentions:
            self.mentioned = True


def _scan(text, session, wanted):
    """One pass over a ledger. A bad row is skipped and flagged, never fatal; a bad header raises _Allow."""
    csv.field_size_limit(_LEDGER_LIMIT)
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader, None)
    except csv.Error:
        raise _Allow from None
    if not header or "event_type" not in header or "data" not in header or "run_id" not in header:
        raise _Allow
    kind, ident, data_at = header.index("event_type"), header.index("run_id"), header.index("data")
    sequence_at = header.index("sequence") if "sequence" in header else None
    mine = re.compile(r"(?<![A-Za-z0-9._:-])" + re.escape(session) + r"(?![A-Za-z0-9._:-])")
    result = _Scan()
    if "�" in text:
        result.flag(None, False)
    index, errors = 0, 0
    while True:
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error:
            errors += 1
            result.flag(reader.line_num, False)
            if errors > 100:
                break
            continue
        if not row:
            continue  # a blank line is not a row
        index += 1
        if len(row) != len(header):
            result.flag(reader.line_num, bool(mine.search(",".join(row))))
            continue
        if sequence_at is not None and row[sequence_at] != str(index):
            result.flag(reader.line_num, False)
        event, raw = row[kind], row[data_at]
        if not (raw[:1] == "{" and raw[-1:] == "}"):
            result.flag(reader.line_num, bool(mine.search(raw)))
            continue
        if event == "session":
            try:
                data = json.loads(raw)
            except ValueError:
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            if data.get("session") == session:
                result.current = data
        elif event == "launch":
            if row[ident] in wanted or mine.search(raw):
                try:
                    data = json.loads(raw)
                except ValueError:
                    result.flag(reader.line_num, True)
                    continue
                if not isinstance(data, dict):
                    result.flag(reader.line_num, True)
                    continue
                result.launches[row[ident]] = data
        elif event == "assessment":
            result.assessed.add(row[ident])
        elif event == "metadata" and result.bound is None:
            try:
                bound = json.loads(raw).get("root")
            except (ValueError, AttributeError):
                continue
            result.bound = bound if isinstance(bound, str) and os.path.isabs(bound) else None
    return result


class _Holder(object):
    """A ledger that holds the session, with the state its latest row gives."""

    __slots__ = ("path", "scan", "on", "generation")

    def __init__(self, path, scan):
        self.path, self.scan = path, scan
        current = scan.current
        if current is not None:
            self.on = current.get("enabled") is True and isinstance(current.get("generation"), str)
            self.generation = current["generation"] if self.on else None
        else:
            self.on, self.generation = True, None  # known only from a bad row: treat as on


def _ledger_paths(root, users):
    """Candidate ledgers as (path, named): the named users first, then the newest files up to the cap."""
    directory = os.path.join(root, "model-perf")
    named = []
    for user in users:
        if user and _SAFE_ID.fullmatch(user):
            path = os.path.join(directory, user + "-model-perf.csv")
            if path not in named:
                named.append(path)
    out = [(path, True) for path in named]
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith("-model-perf.csv"))[:_LISTING_LIMIT]
    except OSError:
        return out
    dated = []
    for name in names:
        path = os.path.join(directory, name)
        if path in named:
            continue
        try:
            dated.append((-os.lstat(path).st_mtime, name, path))
        except OSError:
            continue
    dated.sort()
    out.extend((path, False) for _, _, path in dated[:_SCAN_FILES])
    return out


def _user_of(path):
    return os.path.basename(path)[:-len("-model-perf.csv")]


def _holders(root, env, session, wanted, activation, deadline):
    """Every ledger of `root` that holds the session; OPTIMAX_USER naming one that does selects it alone."""
    directory = os.path.join(root, "model-perf")
    try:
        if stat.S_ISLNK(os.lstat(directory).st_mode) or not os.path.isdir(directory):
            return []
    except OSError:
        return []
    env_user = env.get("OPTIMAX_USER")
    env_user = env_user if isinstance(env_user, str) and _SAFE_ID.fullmatch(env_user) else None
    if env_user:
        users = [env_user]
    else:
        try:
            users = [activation.resolve(root, env=env).get("user_id")]
        except Exception:
            users = []
    found = []
    for path, named in _ledger_paths(root, users):
        if not named and time.monotonic() >= deadline:
            break  # scan budget spent: fail open on whatever was not reached
        try:
            text = _read_ledger(path)
            if session not in text:
                continue
            scan = _scan(text, session, wanted)
        except (_Allow, ValueError, UnicodeError, csv.Error):
            continue  # an unreadable, oversize, linked or corrupt candidate never blocks a dispatch
        if scan.current is None and not scan.mentioned:
            continue
        found.append(_Holder(path, scan))
        if named and env_user and _user_of(path) == env_user:
            return found[-1:]
    return found


def _quote(text, placeholder, windows=None):
    """Shell-safe form of a path or word: shlex.quote on POSIX, double quotes on Windows (placeholder if unsafe)."""
    if windows is None:
        windows = os.name == "nt"
    text = str(text)
    if not windows:
        return shlex.quote(text)
    return placeholder if '"' in text or "%" in text else '"%s"' % text


def _decide(payload, env):
    if str(env.get("OPTIMAX_GUARD", "")).strip().lower() in _OFF_VALUES:
        raise _Allow
    if str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _OFF_VALUES:
        raise _Allow
    if not isinstance(payload, dict) or not _is_dispatch(payload.get("tool_name")):
        raise _Allow
    if any(isinstance(payload.get(key), str) and payload[key].strip() for key in _SUBAGENT_KEYS):
        raise _Allow  # a nested helper (a non-empty id string on both hosts) cannot run prepare
    session = payload.get("session_id")
    if not isinstance(session, str) or not _SESSION_ID.fullmatch(session):
        raise _Allow
    bases = []
    for candidate in (env.get("CLAUDE_PROJECT_DIR"), payload.get("cwd")):
        if isinstance(candidate, str) and candidate and "\x00" not in candidate and os.path.isdir(candidate):
            bases.append(candidate)
    if not bases:
        raise _Allow
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import activation  # standard library only; imported after the cheap checks above
    tool_input = payload.get("tool_input")
    host = "codex" if _is_codex(payload["tool_name"]) else "claude"
    markers = _markers(tool_input) if tool_input is not None else []
    near_miss = not markers and tool_input is not None and _mentions_marker(tool_input)
    markers = list(dict.fromkeys(markers))
    wanted = {value for value in markers if _RUN_ID.fullmatch(value) and not value.startswith("unscored")}
    deadline = time.monotonic() + _SCAN_SECONDS
    seen, root, on = set(), None, []
    for base in bases:
        candidate = str(activation.primary_root(base))
        if candidate in seen:
            continue
        seen.add(candidate)
        on = [holder for holder in _holders(candidate, env, session, wanted, activation, deadline) if holder.on]
        if on:
            root = candidate
            break
    if not on:
        raise _Allow
    fields = tool_input if isinstance(tool_input, dict) else {}
    name = fields.get("task_name")
    name = name if isinstance(name, str) else ""
    if name.rsplit("/", 1)[-1] == _SELFTEST_NAME:
        return ("Optimax guard active ({}): this denial is the expected result of the guard self-test, not an "
                "error. No helper was started and nothing needs fixing; tell the user the guard works, then "
                "carry on.".format(_VERSION))
    judged = [_judge(holder, session, markers, near_miss, host, fields) for holder in on]  # raises _Allow if any allows
    return _deny_reason(root, session, here, host, on, judged)


def _judge(holder, session, markers, near_miss, host, fields):
    """Judge the dispatch against one holder: raise _Allow, or return (problem, this session's launches, pending)."""
    scan, generation = holder.scan, holder.generation
    launches, assessed = scan.launches, scan.assessed
    mine = [(run_id, data) for run_id, data in launches.items() if data.get("session") == session]
    pending = [(run_id, data) for run_id, data in mine
               if data.get("platform") == "codex" and run_id not in assessed
               and (generation is None or data.get("session_generation") == generation)]
    problem = None
    if near_miss:
        problem = ("near",)
    elif len(markers) > 1:
        problem = ("multiple",)
    elif markers:
        problem = _marker_problem(markers[0], launches, assessed, generation, session, host, fields)
    if host == "codex":
        named = _codex_problem(fields, mine, assessed, generation)  # raises _Allow for a valid task name
        problem = problem or named
    return problem, mine, pending


def _marker_problem(value, launches, assessed, generation, session, host, fields):
    """Raise _Allow for a valid marker, else return the problem with it (or None for an ignored one)."""
    match = _UNSCORED.fullmatch(value)
    if match:
        if host == "codex":
            return None  # plaintext `unscored (...)` is no escape on Codex
        subagent = fields.get("subagent_type")
        read_only = isinstance(subagent, str) and subagent.strip().casefold() in _READ_ONLY_TYPES
        if match.group(1) in ("review", "controller-error") or read_only:
            raise _Allow
        return ("edit",)
    if value.startswith("unscored"):
        return ("bare",)
    if not _RUN_ID.fullmatch(value):
        return ("invalid",)
    launch = launches.get(value)
    if launch is None:
        return ("unknown", value)
    if launch.get("session") != session:
        return ("other", value)
    prepared = launch.get("platform")
    if prepared in ("claude", "codex") and prepared != host:
        return ("platform", value, prepared, host)
    if generation is not None and launch.get("session_generation") != generation:
        return ("stale", value)
    if value in assessed:
        return ("assessed", value)
    raise _Allow


def _codex_problem(fields, mine, assessed, generation):
    """Apply the task-name rules of a Codex spawn: raise _Allow, or return a problem (None: no usable name)."""
    name = fields.get("task_name")
    last = name.rsplit("/", 1)[-1] if isinstance(name, str) else ""
    escape = _TASK_UNSCORED.fullmatch(last)
    if escape:
        agent_type = fields.get("agent_type")
        if (escape.group(1) == "research" and isinstance(agent_type, str)
                and agent_type.strip().casefold() == "worker"):
            return ("worker",)
        raise _Allow
    token = _TASK_TOKEN.fullmatch(last)
    if not token:
        return None
    prefix = token.group(1)
    matches = [run_id for run_id, _ in mine if run_id.startswith(prefix)]
    if len(matches) > 1:
        return ("ambiguous", prefix)
    if not matches:
        return ("unknown", prefix)
    data = dict(mine)[matches[0]]
    prepared = data.get("platform")
    if prepared in ("claude", "codex") and prepared != "codex":
        return ("platform", prefix, prepared, "codex")
    if generation is not None and data.get("session_generation") != generation:
        return ("stale", prefix)
    if matches[0] in assessed:
        return ("assessed", prefix)
    raise _Allow


def _example(host, mine):
    """The request.json for the prepare command, from this session's latest Executor launch on this host."""
    latest = next((data for _, data in reversed(mine)
                   if data.get("platform") == host and data.get("role") == "executor"), None)
    request = {"platform": host, "role": "executor", "tier": "<low|medium|high|design>"}
    if latest is not None and isinstance(latest.get("models"), dict) and isinstance(latest.get("available_steps"), list):
        request.update(models=latest["models"], available_steps=latest["available_steps"])
    else:
        request.update(models={"<family>": "<model id>"}, available_steps=_PLACEHOLDER_STEPS)
    return json.dumps(request, separators=(",", ":"))


def _describe(data):
    """`executor low, model effort`: what a pending reservation holds."""
    head = " ".join(str(data[key]) for key in ("role", "tier") if isinstance(data.get(key), str) and data[key])
    tail = " ".join(str(data[key]) for key in ("model_id", "effort") if isinstance(data.get(key), str) and data[key])
    return ", ".join(part for part in (head, tail) if part)


_PROBLEMS = {
    "bare": "`optimax-run: unscored` needs a category: review, research or controller-error.",
    "invalid": "The optimax-run value is not a run id or `unscored (<category>)`; the line must be exactly: "
               "optimax-run: <run_id>",
    "near": "No marker line found; the line must be exactly: optimax-run: <run_id> (alone on its line, outside code "
            "fences).",
    "multiple": "Found more than one optimax-run marker: keep exactly one optimax-run line.",
    "worker": "ox_unscored_research is refused for agent_type worker, which can edit files: prepare it, or use a "
              "read-only agent type.",
}
_STATE_TEXT = {
    "unknown": "Marker run {run} is unknown in model-perf/{ledger}; copy the run_id from the prepare output exactly.",
    "other": "Marker run {run} belongs to another session.",
    "stale": "Marker run {run} is stale: it was prepared before this session was last re-enabled.",
    "assessed": "Marker run {run} is already assessed; prepare a new run.",
    "ambiguous": "Marker run {run} is ambiguous: more than one run of this session starts with it.",
    "platform": "Marker run {run} was prepared for {prepared}, not {host}.",
}


def _problem_line(problem, host, ledger):
    if problem is None:
        return None
    if problem[0] == "edit":
        return "This agent type can edit files: prepare it, or use a read-only agent type (%s)." % _READ_ONLY_TEXT
    if problem[0] in _PROBLEMS:
        return _PROBLEMS[problem[0]]
    prepared = problem[2] if problem[0] == "platform" else ""
    return _STATE_TEXT[problem[0]].format(run=problem[1], ledger=ledger, prepared=prepared, host=host)


def _deny_reason(root, session, here, host, on, judged, windows=None):
    windows = os.name == "nt" if windows is None else windows
    primary, (problem, mine, pending) = on[0], judged[0]
    ledger = os.path.basename(primary.path)
    bound = primary.scan.bound
    try:
        shown = bound if bound and os.path.samefile(bound, root) else root  # e.g. a case-variant spelling
    except OSError:
        shown = root
    base = "python3 -I -B {} --root {} --user {} --session {}".format(
        _quote(os.path.join(here, "performance.py"), "<skill scripts dir>/performance.py", windows),
        _quote(shown, "<project-root>", windows), _quote(_user_of(primary.path), "<user>", windows),
        _quote(session, "<session>", windows))
    off = "Stop the guard for this session: {} off".format(base)
    lines = [_FIRST_LINE]
    if primary.scan.damaged:
        where = " (first bad line: %d)" % primary.scan.bad_line if primary.scan.bad_line else ""
        lines += ["The ledger model-perf/{} has a damaged row{}, so the Optimax controller commands fail.".format(
                      ledger, where),
                  "{} doctor".format(base), "{} off".format(base),
                  "`doctor` is read-only and shows the first bad row and the fix; `off` always works and stops the "
                  "guard for this session. Tell the user the ledger needs repair."]
        return "\n".join(lines + _other_ledgers(on))
    problem_line = _problem_line(problem, host, ledger)
    escape = ("Only for a non-implementation helper: name it `ox_unscored_review`, `ox_unscored_research` or "
              "`ox_unscored_controller_error`." if host == "codex" else
              "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
              "claude-code-guide or web-fetch), use instead: optimax-run: unscored (review|research|controller-error)")
    if host == "codex" and pending:
        for index, (run_id, data) in enumerate(pending[:_PENDING_SHOWN]):
            lines.append("{} ox_{}_<label> (pending: {}){}".format(
                "Name this task" if index == 0 else "Or", run_id[:12], _describe(data),
                "; Codex hides the brief from hooks, so the task name is the marker." if index == 0 else ""))
        if problem_line:
            lines.append(problem_line)
        lines += [escape, "For another run, prepare it first: {} prepare <request.json>".format(base)]
        return "\n".join(lines + _other_ledgers(on) + [off])
    if windows:
        lines += ["Save this request as request.json:", _example(host, mine), "{} prepare request.json".format(base)]
    else:
        lines += ["cat > {} <<'EOF'".format(_REQUEST_PATH), _example(host, mine), "EOF",
                  "{} prepare {}".format(base, _REQUEST_PATH)]
    if host == "codex":
        lines.append("Then name the task `ox_<first 12 of run_id>_<label>` (task_name_marker in the prepare output); "
                     "Codex hides the brief from hooks.")
    else:
        lines += ["Then put the run_id from its output on its own line in the brief, exactly:", "optimax-run: <run_id>"]
    lines.append('For an advisor run use "role":"advisor" and omit "tier".')
    if problem_line:
        lines.append(problem_line)
    lines.append(escape)
    return "\n".join(lines + _other_ledgers(on) + [off])


def _other_ledgers(on):
    if len(on) < 2:
        return []
    others = ", ".join(os.path.basename(holder.path) for holder in on[1:])
    return ["Session also recorded in {}; this stop is from {}.".format(others, os.path.basename(on[0].path))]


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
