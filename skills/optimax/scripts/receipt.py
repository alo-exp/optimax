"""Find one helper run's effective model and effort in local host records.

Read-only and stdlib only. Run as ``python3 -I -B receipt.py HOST ...``:

  claude --agent-id ID [--session-id SID] [--projects-dir DIR]
  claude --run-id RUN --session-id SID [--projects-dir DIR]
      Reads DIR/*/<SID or *>/subagents/agent-<ID>.jsonl (DIR defaults to
      $CLAUDE_CONFIG_DIR/projects, else ~/.claude/projects). ID is the agentId the
      Agent tool returned; SID is the parent session id ($CLAUDE_CODE_SESSION_ID
      where the host sets it). A session id or thread id is 1 to 128 characters of
      letters, digits, "_", "-", "." and ":" (the dispatch guard's grammar plus "_"),
      and is never only dots.
  codex --parent-thread ID [--task-name NAME] [--since ISO] [--sessions-dir DIR] [--now ISO]
      Scans DIR/YYYY/MM/DD/rollout-*.jsonl (DIR defaults to $CODEX_HOME/sessions,
      else ~/.codex/sessions) for direct children of thread ID ($CODEX_THREAD_ID in
      the parent; the same grammar as SID). Without --since it scans today and yesterday
      in both UTC and local time; --now fixes "today" for reproducible scans.
      --task-name `ox_<12 hex>` (or /root/ox_<12 hex>), the run's own prefix, also matches that run's task when it
      was spawned with a label (`ox_<12 hex>_<label>`); two tasks that share the prefix are ambiguous (exit 3). A
      name with a label matches that task exactly.

  pi-preflight --model ID --thinking LEVEL [--provider NAME] [--models-json PATH]
      Reads Pi's models.json ($PI_CODING_AGENT_DIR/models.json, else ~/.pi/agent/models.json)
      and checks that Pi can send LEVEL (off minimal low medium high xhigh max) for the exact
      model id. ID:LEVEL is accepted in place of --thinking. Prints {check, status ok|warn,
      provider, model_id, thinking, sent_effort, supports_reasoning_effort, supports_source,
      warnings, models_json}; it never prints apiKey, headers or any other provider field.
      When the effort cannot be sent (the model is not a reasoning model, compat
      supportsReasoningEffort resolves to false, the level is hidden or not opted in) it exits 7
      with a JSON refusal and the ids in the same provider that can send it. Do not dispatch
      that lane.
  pi (--session-file PATH | --session-id ID [--sessions-dir DIR]) [--gateway-log FILE]...
      Reports what a saved Pi session asked a gateway for. Reads the session (DIR defaults to
      $PI_CODING_AGENT_SESSION_DIR, else $PI_CODING_AGENT_DIR/sessions, else
      ~/.pi/agent/sessions; DIR/*/*_ID.jsonl) and streams the OmniRoute app log
      (--gateway-log, repeatable; default ~/.omniroute/logs/application/app.log). Every inbound
      gateway request for the session's model in the session's time window (plus 5 s either
      side) must carry the same effort= value. Prints {level "gateway-attested-request",
      verified false, host, gateway, attested_model_id, attested_effort, client_thinking_level,
      upstream_model_id, execution_id "pi-<id>", record_count, gateway_request_count,
      source_path, gateway_paths, note}. It has no effective_* keys: it shows what Pi sent and
      the gateway received, not what the provider applied, and is never an effective receipt.
      Pi's responseModel and responseId (keepalive behind OmniRoute) are never read.

On success prints one JSON object on stdout and exits 0:
  {effective_model_id, effective_effort, execution_id, source_path, host, record_count}
(claude and codex), or the objects above (pi-preflight, pi). Otherwise prints one JSON object
{error, message, ...} on stderr and exits:
  1 invalid_argument, 2 not_found, 3 ambiguous (or resumed), 4 mixed_or_unknown_settings,
  5 incomplete, 6 unrecognised_format, 7 effort_not_sendable (pi-preflight only).
A model, effort or provider that the host wrote as something other than text (a number, list or object) is an
unknown setting: exit 4, never 6. A session or thread id that starts with "-" is passed as --session-id=ID or
--parent-thread=ID (the dispatch guard prints that form).

This reports what the local host recorded. It is local host evidence, not provider
authentication, and it does not check the result against a reservation: a receipt
whose effective settings differ from the requested rung is still the honest receipt.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import stat
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

try:
    from .run_identity import AGENT_ID as ID_PATTERN, RUN_ID, TASK_NAME as TASK_PATTERN, valid_agent_id
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from run_identity import AGENT_ID as ID_PATTERN, RUN_ID, TASK_NAME as TASK_PATTERN, valid_agent_id
# A session or parent-thread id: dispatch_guard._SESSION_ID (its receipt command prints the session as it is), plus "_".
SESSION_PATTERN = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
SYNTHETIC_MODEL = "<synthetic>"
HANDBACK_TOOLS = {"SubagentHandback"}
EXIT_CODES = {
    "invalid_argument": 1, "not_found": 2, "ambiguous": 3, "resumed": 3,
    "mixed_or_unknown_settings": 4, "incomplete": 5, "unrecognised_format": 6,
    "effort_not_sendable": 7,
}


class ReceiptError(Exception):
    def __init__(self, error, message, **details):
        super().__init__(message)
        self.error = error
        self.details = dict(error=error, message=message, **details)


def _fail(error, message, **details):
    raise ReceiptError(error, message, **details)


def _check_id(value, label):
    if not valid_agent_id(value):
        _fail("invalid_argument", f"{label} must match {ID_PATTERN.pattern}")
    return value


def _check_session(value, label):
    # "." and ".." are path parts, not ids: a session folder glob would read them as the current or parent folder.
    if not isinstance(value, str) or not SESSION_PATTERN.fullmatch(value) or set(value) == {"."}:
        _fail("invalid_argument", f"{label} must match {SESSION_PATTERN.pattern} and hold a character other than '.'")
    return value


def _read_jsonl(path):
    """Return (records, truncated). A final line the host has not finished writing is reported as truncated."""
    try:
        data = Path(path).read_bytes()
        if data.startswith(b"\xef\xbb\xbf"):
            data = data[3:]
    except OSError as exc:
        _fail("unrecognised_format", f"cannot read {path}: {exc}")
    # Only "\n" ends a JSONL record; splitlines() would also break on U+2028 etc.
    lines = []
    for number, raw in enumerate(data.split(b"\n"), 1):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            lines.append((number, None))  # a line cut inside a character is not blank
        else:
            if text.strip():
                lines.append((number, text))
    records, truncated = [], False
    for index, (number, text) in enumerate(lines):
        try:
            if text is None:
                raise ValueError("not UTF-8")
            record = json.loads(text)
        except ValueError:
            if index == len(lines) - 1:
                truncated = True
                break
            _fail("unrecognised_format", f"{path}:{number} is not a JSON record")
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            _fail("unrecognised_format", f"{path}:{number} has no record type")
        records.append(record)
    return records, truncated


def _setting(value):
    """A host-written model, effort or provider as a hashable value: text and null as they are, any other shape
    (a number, list or object) as a marker that is not text, so it reads as an unknown setting (exit 4), never a crash."""
    return value if value is None or isinstance(value, str) else ("not text", json.dumps(value, sort_keys=True))


_FORK_HINT = (" (a child that inherited its parent's history repeats the parent's turns and is always refused: "
              'launch the helper with fork_turns "none")')


def _single_pair(pairs, where, hint=""):
    if any(not isinstance(m, str) or not m or not isinstance(e, str) or not e for m, e in pairs):
        _fail("mixed_or_unknown_settings", f"{where} has a record with unknown model or effort",
              pairs=sorted([str(m), str(e)] for m, e in pairs))
    if len(pairs) != 1:
        _fail("mixed_or_unknown_settings", f"{where} ran with more than one model/effort pair" + hint,
              pairs=sorted([m, e] for m, e in pairs))
    return next(iter(pairs))


# --- Claude Code -----------------------------------------------------------------

def _claude_is_prompt(record):
    """A user record that starts a prompt segment (not a tool result or host note)."""
    if record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary"):
        return False
    message = record.get("message")
    if not isinstance(message, dict):
        return False
    content = message.get("content")
    if isinstance(content, list):
        return any(not (isinstance(item, dict) and item.get("type") == "tool_result") for item in content)
    return True


def _claude_real_assistant(record):
    if record.get("type") != "assistant" or record.get("isApiErrorMessage"):
        return False
    return (record.get("message") or {}).get("model") != SYNTHETIC_MODEL


def _claude_is_coordinator(record):
    """A user record the coordinator wrote into a run: a steer, or a follow-up to a finished one."""
    origin = record.get("origin")
    return record.get("type") == "user" and isinstance(origin, dict) and origin.get("kind") == "coordinator"


def _claude_opens_segment(records, index, prompts):
    """Whether records[index] starts a prompt segment: a new run, or a resumed one.

    A coordinator message is a steer while the run is live, so it counts only when it
    arrives after the transcript finished. Before the first prompt it is judged like any
    other record.
    """
    record = records[index]
    if not prompts or not _claude_is_coordinator(record):
        return _claude_is_prompt(record)
    return _claude_transcript_finished(records[:index])


def _claude_content_items(record):
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []


def _claude_handback_results(records):
    """Results of SubagentHandback calls whose tool result ended the turn (toolEndsTurn)."""
    calls = {item.get("id") for record in records if record.get("type") == "assistant"
             for item in _claude_content_items(record)
             if item.get("type") == "tool_use" and item.get("id") and item.get("name") in HANDBACK_TOOLS}
    return [item.get("tool_use_id") for record in records
            if record.get("type") == "user" and record.get("toolEndsTurn") is True
            for item in _claude_content_items(record)
            if item.get("type") == "tool_result" and item.get("tool_use_id") in calls]


def _claude_transcript_finished(records):
    conversation = [r for r in records if (r.get("type") == "user" and not r.get("isMeta"))
                    or _claude_real_assistant(r)]
    if not conversation:
        return False
    last = conversation[-1]
    message = last.get("message") or {}
    if last.get("type") == "assistant":
        return message.get("stop_reason") == "end_turn"
    # A run that ends by handing back its report: the last real assistant called the
    # handback tool and the final record is that call's result.
    results = [item.get("tool_use_id") for item in message.get("content") or []
               if isinstance(item, dict) and item.get("type") == "tool_result"]
    previous = [r for r in conversation if r.get("type") == "assistant"]
    if not results or not previous:
        return False
    calls = {item.get("id") for item in (previous[-1].get("message") or {}).get("content") or []
             if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") in HANDBACK_TOOLS}
    return bool(calls) and set(results) <= calls


def _claude_completion(path, records, truncated):
    meta_path = Path(str(path)[:-len(".jsonl")] + ".meta.json")
    meta = None
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        except (UnicodeError, ValueError):
            # The host writes this file as the run ends: text that is not yet a whole JSON object is still being written.
            return "the run's meta file is still being written"
        except OSError as exc:
            _fail("unrecognised_format", f"cannot read {meta_path}: {exc}")
        if not isinstance(meta, dict):
            _fail("unrecognised_format", f"{meta_path} is not an object")
    if meta is not None and meta.get("finished") is True and not truncated:
        return None
    if meta is not None and meta.get("stoppedByUser") is True:
        return "the run was stopped by the user before it finished"
    if truncated:
        return "the transcript ends mid-record; the run is still being written"
    if _claude_transcript_finished(records):
        return None
    return "no finished marker or final reply yet; the run may still be running"


def _claude_projects(projects_dir):
    if projects_dir is not None:
        return Path(projects_dir)
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base).expanduser() if base else Path.home() / ".claude") / "projects"


def _claude_subagents(project, session):
    return project / session / "subagents"


def _claude_lookup_time(expired):
    if expired is not None and expired():
        _fail("incomplete", "Claude transcript lookup deadline reached")


def _claude_initial_prompt(path, agent_id, limit=2 * 1024 * 1024, *, expired=None):
    """Read only complete records within the bounded start of an ordinary transcript."""
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    if path.is_symlink():
        return None
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return None
        while limit:
            _claude_lookup_time(expired)
            line = stream.readline(limit + 1)
            _claude_lookup_time(expired)
            if not line or len(line) > limit:
                return None
            limit -= len(line)
            record = json.loads(line)
            if not isinstance(record, dict) or record.get("agentId") not in (None, agent_id):
                return None
            if _claude_is_prompt(record):
                content = record["message"].get("content")
                if isinstance(content, str):
                    return content
                return "\n".join(item["text"] for item in _claude_content_items(record)
                                 if item.get("type") == "text" and isinstance(item.get("text"), str))
    return None


def _claude_transcripts_for_run(run_id, session_id, projects_dir=None, *, explicit_id=None, expired=None):
    """Find (agent ID, path) pairs by the exact dispatch marker in their initial prompt, not by recency."""
    _check_session(session_id, "--session-id")
    try:
        from .dispatch_guard import _markers
    except ImportError:
        from dispatch_guard import _markers

    _claude_lookup_time(expired)
    root = _claude_projects(projects_dir)
    if root.is_symlink() or not root.is_dir():
        return []
    remaining, matches = 4096, []
    with os.scandir(root) as projects:
        for project in projects:
            _claude_lookup_time(expired)
            remaining -= 1
            if remaining < 0:
                _fail("incomplete", "Claude transcript lookup limit reached")
            if not stat.S_ISDIR(os.lstat(project.path).st_mode):
                continue
            directory = _claude_subagents(Path(project.path), session_id)
            if directory.parent.is_symlink() or directory.is_symlink() or not directory.is_dir():
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    _claude_lookup_time(expired)
                    remaining -= 1
                    if remaining < 0:
                        _fail("incomplete", "Claude transcript lookup limit reached")
                    if not (entry.name.startswith("agent-") and entry.name.endswith(".jsonl")
                            and stat.S_ISREG(os.lstat(entry.path).st_mode)):
                        continue
                    agent_id = entry.name[len("agent-"):-len(".jsonl")]
                    if not valid_agent_id(agent_id):
                        continue
                    try:
                        prompt = _claude_initial_prompt(Path(entry.path), agent_id, expired=expired)
                    except (ValueError, RecursionError):
                        continue  # malformed or partial transcript is not evidence for an ID
                    markers = set(_markers({"prompt": prompt})) if prompt else set()
                    if markers == {run_id}:
                        matches.append((agent_id, Path(entry.path)))
                    elif agent_id == explicit_id and markers:
                        _fail("conflict", "--agent-id conflicts with the Claude subagent transcript for this run")
    _claude_lookup_time(expired)
    return matches


def claude_agents_for_run(run_id, session_id, projects_dir=None, *, explicit_id=None, expired=None):
    return [agent for agent, _ in _claude_transcripts_for_run(run_id, session_id, projects_dir,
                                                            explicit_id=explicit_id, expired=expired)]


def find_claude_run(run_id, session_id, projects_dir=None):
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        _fail("invalid_argument", f"--run-id must match {RUN_ID.pattern}")
    matches = _claude_transcripts_for_run(run_id, session_id, projects_dir)
    if not matches:
        _fail("not_found", "no initial Claude subagent prompt in this session has the exact run marker")
    if len(matches) > 1:
        _fail("ambiguous", "more than one Claude transcript has the exact run marker; pass --agent-id")
    return _claude_receipt(*matches[0])


def find_claude(agent_id, session_id=None, projects_dir=None):
    _check_id(agent_id, "--agent-id")
    if session_id is not None:
        _check_session(session_id, "--session-id")
    root = _claude_projects(projects_dir)
    if not root.is_dir():
        _fail("not_found", f"projects directory does not exist: {root}")
    pattern = str(_claude_subagents(Path("*"), session_id or "*") / f"agent-{agent_id}.jsonl")
    matches = sorted(p for p in root.glob(pattern) if p.is_file())
    if not matches:
        _fail("not_found", f"no subagent transcript matches {root / pattern}")
    if len(matches) > 1:
        _fail("ambiguous", "agent id appears in more than one session; pass --session-id",
              candidates=[str(p) for p in matches])
    return _claude_receipt(agent_id, matches[0])


def _claude_receipt(agent_id, path):
    records, truncated = _read_jsonl(path)

    prompts, assistants = [], []
    for index, record in enumerate(records):
        if record.get("agentId") not in (None, agent_id):
            _fail("unrecognised_format", f"{path} contains records of another agent")
        # Record sessionId can name an earlier session (resumed or forked parent); the
        # session directory that holds the transcript is authoritative.
        if _claude_opens_segment(records, index, prompts):
            prompts.append(record)
        if _claude_real_assistant(record):
            message = record.get("message")
            if not isinstance(message, dict) or message.get("model") is None:
                _fail("unrecognised_format", f"{path} has an assistant record without message.model")
            assistants.append(record)
    if not prompts:
        if truncated or not records:
            # Nothing complete is written yet: the host has made the transcript but not finished its first record.
            _fail("incomplete", "the transcript holds no complete record yet; the run is still being written",
                  source_path=str(path))
        _fail("unrecognised_format", f"{path} has no initial prompt record")

    pairs = set()
    for record in assistants:
        model, effort = _setting(record["message"]["model"]), _setting(record.get("effort"))
        turn = _setting(record.get("perTurnEffort"))
        if turn is not None and turn != effort:
            pairs.add((model, turn))
        pairs.add((model, effort))
    if assistants:
        model, effort = _single_pair(pairs, str(path))
    if len(prompts) > 1:
        _fail("resumed", "the transcript holds more than one prompt segment (resumed or re-prompted run)",
              segments=len(prompts), source_path=str(path))
    handbacks = _claude_handback_results(records)
    if len(handbacks) > 1:
        _fail("resumed", "the run handed back its report more than once (resumed after a finished report)",
              handbacks=len(handbacks), source_path=str(path))
    incomplete = _claude_completion(path, records, truncated)
    if incomplete:
        _fail("incomplete", incomplete, source_path=str(path))
    if not assistants:
        _fail("unrecognised_format", f"{path} has no model-written assistant record")
    return dict(effective_model_id=model, effective_effort=effort, execution_id=agent_id,
                source_path=str(path), host="claude", record_count=len(assistants))


# --- Codex -------------------------------------------------------------------------

def _parse_time(value, label):
    try:
        text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
        # Python 3.9's fromisoformat accepts only three or six fractional-second digits.
        text = re.sub(r"^(\d{4}-\d{2}-\d{2}.\d{2}:\d{2}:\d{2})[.,]([0-9]+)",
                      lambda match: match[1] + "." + match[2][:6].ljust(6, "0"), text)
        parsed = datetime.datetime.fromisoformat(text)
    except (AttributeError, TypeError, ValueError):
        _fail("invalid_argument", f"{label} must be an ISO 8601 timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(datetime.timezone.utc)


def _scan_dates(now, since):
    local_now = now.astimezone()
    if since is None:
        dates = {now.date(), local_now.date()}
        return sorted(dates | {d - datetime.timedelta(days=1) for d in dates})
    start = min(since.date(), since.astimezone().date())
    end = max(now.date(), local_now.date())
    if end < start:
        return []
    return [start + datetime.timedelta(days=n) for n in range((end - start).days + 1)]


_PARTIAL = object()  # a first line the host has not finished writing yet (no line end, not whole JSON)


def _first_record(path):
    """The session_meta payload, None for a file that is not a readable rollout, _PARTIAL for a first line still in progress."""
    try:
        with open(path, "rb") as stream:
            raw = stream.readline()
    except OSError:
        return None  # not a rollout we can read: another file in the folder, so it is skipped
    # Read as bytes: a first line the host stopped writing inside a multi-byte UTF-8 character is still in progress.
    try:
        record = json.loads(raw.decode("utf-8-sig"))
    except RecursionError:
        return None
    except ValueError:  # includes UnicodeDecodeError
        return None if raw.endswith(b"\n") else _PARTIAL  # a finished line that is not JSON is another file
    if isinstance(record, dict) and record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
        return record["payload"]
    return None


def _texts(*values):
    """The non-empty text among host-written values; any other shape in a foreign record is ignored."""
    return {value for value in values if isinstance(value, str) and value}


def _codex_spawn(meta):
    source = meta.get("source")
    subagent = source.get("subagent") if isinstance(source, dict) else None
    spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
    spawn = spawn if isinstance(spawn, dict) else {}
    parents = _texts(meta.get("parent_thread_id"), spawn.get("parent_thread_id"))
    paths = _texts(meta.get("agent_path"), spawn.get("agent_path"))
    return parents, paths


_RUN_TASK = re.compile(r"ox_[0-9a-f]{12}")


def _same_task(name, path):
    """True when `path` is `name` itself or, for a run name `ox_<12hex>` given without a label, that name plus `_<label>`.

    The 12 hex identify the run, so the printed command can name the task without its label (a `[_<label>]` suffix
    does not run in bash). A name with a label is exact.
    """
    if path == name:
        return True
    return bool(_RUN_TASK.fullmatch(name.rsplit("/", 1)[-1])) and bool(
        re.fullmatch(re.escape(name) + r"_[A-Za-z0-9_-]{1,64}", path))


def _task_matches(task_name, paths):
    for path in paths:
        if _same_task(task_name, path) or ("/" not in task_name and _same_task(task_name, path.rsplit("/", 1)[-1])):
            return True
    return False


def _leaf_matches(task_name, paths):
    """A nested name that no child path equals: match the child's own leaf instead."""
    leaf = task_name.rsplit("/", 1)[-1]
    return bool(leaf) and any(_same_task(leaf, path.rsplit("/", 1)[-1]) for path in paths)


def _codex_candidates(children, task_name, since_time, matches):
    candidates = {}
    for path, meta, paths in children:
        if task_name is not None and not matches(task_name, paths):
            continue
        if since_time is not None and _codex_started_before(path, meta, since_time):
            continue
        if not isinstance(meta.get("id"), str) or not meta["id"]:
            _fail("unrecognised_format", f"{path} session_meta has no id")
        candidates.setdefault(meta["id"], (path, paths))
    return candidates


def _codex_started_before(path, meta, since_time):
    if not isinstance(meta.get("timestamp"), str):
        return False
    try:
        started = _parse_time(meta["timestamp"], "session_meta.timestamp")
    except ReceiptError:
        _fail("unrecognised_format", f"{path} has an unparseable session_meta.timestamp")
    return started < since_time


def _codex_listing(children):
    return [dict(execution_id=meta.get("id"), agent_path=(paths[0] if paths else None), source_path=str(path))
            for path, meta, paths in children]


def find_codex(parent_thread, task_name=None, since=None, sessions_dir=None, now=None):
    _check_session(parent_thread, "--parent-thread")
    if task_name is not None and (not TASK_PATTERN.fullmatch(task_name) or len(task_name) > 256):
        _fail("invalid_argument", f"--task-name must match {TASK_PATTERN.pattern}")
    since_time = _parse_time(since, "--since") if since is not None else None
    now_time = _parse_time(now, "--now") if now is not None else datetime.datetime.now(datetime.timezone.utc)
    if sessions_dir is None:
        base = os.environ.get("CODEX_HOME")
        sessions_dir = Path(base).expanduser() / "sessions" if base else Path.home() / ".codex" / "sessions"
    root = Path(sessions_dir)
    if not root.is_dir():
        _fail("not_found", f"sessions directory does not exist: {root}")

    folders = [root / f"{d.year:04d}" / f"{d.month:02d}" / f"{d.day:02d}" for d in _scan_dates(now_time, since_time)]
    children, partial = [], []
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("rollout-*.jsonl")):
            if not path.is_file():
                continue
            meta = _first_record(path)
            if meta is _PARTIAL:
                partial.append(path)
                continue
            if meta is None:
                continue
            parents, paths = _codex_spawn(meta)
            if parent_thread not in parents:
                continue
            if len(parents) > 1:
                _fail("unrecognised_format", f"{path} names two different parent threads")
            children.append((path, meta, sorted(paths)))
    candidates = _codex_candidates(children, task_name, since_time, _task_matches)
    if not candidates and task_name is not None and "/" in task_name:
        # The lead may name a helper by the path it expects (/root/<child>) while the child's
        # real path is nested under the lead (/root/<lead>/<child>): accept one leaf match.
        candidates = _codex_candidates(children, task_name, since_time, _leaf_matches)
    if not candidates and partial:
        # A rollout whose first record is cut cannot name its parent yet: it may be the child still being created.
        _fail("incomplete", "a rollout in the scanned folders has no complete first record yet; the child is still "
                            "being written, try again", source_path=str(partial[0]))
    if not candidates:
        _fail("not_found", "no child rollout of that parent thread in the scanned folders",
              scanned=[str(f) for f in folders], candidates=_codex_listing(children))
    if len(candidates) > 1:
        message = ("more than one child of that parent thread; pass --task-name" if task_name is None
                   else "more than one child of that parent thread matches --task-name; pass its agent_path")
        _fail("ambiguous", message,
              candidates=[dict(execution_id=k, agent_path=(v[1][0] if v[1] else None), source_path=str(v[0]))
                          for k, v in sorted(candidates.items())])
    execution_id, (path, _) = next(iter(candidates.items()))
    records, truncated = _read_jsonl(path)

    # Fork provenance, a later session_meta, or a host-marked inherited message
    # means the rollout can contain parent evidence. Refuse before interpreting it.
    if (records and records[0].get("payload", {}).get("forked_from_id")
            or any(record["type"] == "session_meta"
                   or (isinstance(record.get("metadata"), dict)
                       and record["metadata"].get("inherited_user_message") is True)
                   for record in records[1:])):
        _fail("mixed_or_unknown_settings", f"{path} contains inherited session history" + _FORK_HINT,
              source_path=str(path))

    pairs, applied, events = set(), set(), []
    contexts = 0
    for record in records[1:]:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            _fail("unrecognised_format", f"{path} has a record without an object payload")
        if record["type"] == "turn_context":
            contexts += 1
            pairs.add((_setting(payload.get("model")), _setting(payload.get("effort"))))
        elif record["type"] == "event_msg":
            kind = payload.get("type")
            if kind in ("task_started", "task_complete", "turn_aborted"):
                events.append(kind)
            elif kind == "thread_settings_applied":
                settings = payload.get("thread_settings")
                if isinstance(settings, dict) and ("model" in settings or "reasoning_effort" in settings):
                    applied.add((_setting(settings.get("model")), _setting(settings.get("reasoning_effort"))))
    if contexts:
        model, effort = _single_pair(pairs, str(path), _FORK_HINT)
        if applied and applied != {(model, effort)}:
            _fail("mixed_or_unknown_settings", f"{path} thread settings disagree with its turn context",
                  pairs=sorted([str(m), str(e)] for m, e in pairs | applied))
    if events.count("task_started") > 1:
        _fail("resumed", "the child ran more than one turn (follow-up input or resume)" + _FORK_HINT,
              turns=events.count("task_started"), source_path=str(path))
    if truncated or not events or events[-1] != "task_complete":
        _fail("incomplete", "the child has not completed its turn", source_path=str(path))
    if not contexts:
        _fail("unrecognised_format", f"{path} has no turn_context record")
    return dict(effective_model_id=model, effective_effort=effort, execution_id=execution_id,
                source_path=str(path), host="codex", record_count=contexts)


# --- Pi (preflight and gateway-attested request) -----------------------------------

THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
EFFORT_WORDS = THINKING_LEVELS[1:]


def _models_json_path(models_json):
    if models_json is not None:
        return Path(models_json)
    base = os.environ.get("PI_CODING_AGENT_DIR")
    return (Path(base) if base else Path.home() / ".pi" / "agent") / "models.json"


def _load_models(path):
    if not Path(path).is_file():
        _fail("not_found", f"Pi models file does not exist: {path}")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        _fail("unrecognised_format", f"cannot read {path} as JSON")
    providers = data.get("providers") if isinstance(data, dict) else None
    if not isinstance(providers, dict):
        _fail("unrecognised_format", f"{path} has no providers object")
    return providers


def _model_entries(provider_cfg):
    models = provider_cfg.get("models") if isinstance(provider_cfg, dict) else None
    return [m for m in models if isinstance(m, dict) and isinstance(m.get("id"), str)] if isinstance(models, list) else []


def _resolve_pi_model(providers, model, provider):
    """(provider name, provider config, model entry) for an exact id; an id may be prefixed by its provider."""
    ids = sorted({m["id"] for cfg in providers.values() for m in _model_entries(cfg)})
    note = "only exact model ids from models.json are checked"
    if provider is not None:
        if provider not in providers:
            _fail("not_found", f"provider {provider} is not in models.json", providers=sorted(providers))
        ids = [m["id"] for m in _model_entries(providers[provider])]
        found = [m for m in _model_entries(providers[provider]) if m["id"] == model]
        if not found:
            _fail("not_found", f"{model} is not a model id of provider {provider}; {note}",
                  provider=provider, model_ids=ids[:50])
        return provider, providers[provider], found[0]
    found = [(name, m) for name, cfg in providers.items() for m in _model_entries(cfg) if m["id"] == model]
    if not found and "/" in model:
        name, rest = model.split("/", 1)
        found = [(name, m) for m in _model_entries(providers.get(name)) if m["id"] == rest]
    if not found:
        _fail("not_found", f"{model} is not a model id in models.json; {note}", model_ids=ids[:50])
    if len(found) > 1:
        _fail("ambiguous", f"{model} is a model id of more than one provider; pass --provider",
              providers=sorted(name for name, _ in found))
    name, entry = found[0]
    return name, providers[name], entry


def _compat_support(provider_cfg, entry):
    """(value, source) of compat.supportsReasoningEffort: the model entry wins over its provider."""
    for source, holder in (("model", entry), ("provider", provider_cfg)):
        compat = holder.get("compat")
        if isinstance(compat, dict) and isinstance(compat.get("supportsReasoningEffort"), bool):
            return compat["supportsReasoningEffort"], source
    return None, "unset"


def _pi_blocker(provider_cfg, entry, level):
    """The first reason Pi cannot send `level` for this entry, else None. Level off sends nothing."""
    if level == "off":
        return None
    if entry.get("reasoning") is not True:
        return "model_not_reasoning", ("%s is not a reasoning model in models.json (reasoning is not true), so Pi "
                                       "sends no thinking level for it." % entry["id"])
    support, source = _compat_support(provider_cfg, entry)
    if support is False:
        where = "no model override" if source == "provider" else "the model entry sets it"
        return "effort_not_sent", ("Pi will not send a reasoning effort for %s: compat.supportsReasoningEffort is false "
                                   "(%s). The lane would run at the gateway's default effort. Use a model entry that "
                                   "supports it and pass --thinking." % (entry["id"], where))
    levels = entry.get("thinkingLevelMap")
    levels = levels if isinstance(levels, dict) else {}
    if level in levels and levels[level] is None:
        return "level_hidden", ("Pi hides thinking level %s for %s (thinkingLevelMap.%s is null); it cannot be sent."
                                % (level, entry["id"], level))
    if level in ("xhigh", "max") and not isinstance(levels.get(level), str):
        return "level_not_opted_in", ("Pi sends %s only when thinkingLevelMap.%s is a string; %s has none, so Pi falls "
                                      "back to a lower level." % (level, level, entry["id"]))
    return None


def _sent_effort(entry, level):
    """What Pi puts on the wire for `level`: the thinkingLevelMap string, else the level itself."""
    if level == "off":
        return None
    levels = entry.get("thinkingLevelMap")
    mapped = levels.get(level) if isinstance(levels, dict) else None
    return mapped if isinstance(mapped, str) else level


def _pi_warnings(provider_cfg, entry, level):
    warnings = []
    if level == "off":
        return warnings
    sent = _sent_effort(entry, level)
    if sent.strip().lower() != level:
        warnings.append(dict(code="level_remapped", message=(
            "Pi sends %s instead of %s for %s (thinkingLevelMap.%s); the gateway receives the mapped value."
            % (sent, level, entry["id"], level))))
    support, _ = _compat_support(provider_cfg, entry)
    if support is None:
        warnings.append(dict(code="effort_support_unknown", message=(
            "compat.supportsReasoningEffort is not set for %s or its provider, so it is unknown whether Pi sends "
            "the effort; check the gateway's request log." % entry["id"])))
    suffix = entry["id"].rsplit("-", 1)[-1] if "-" in entry["id"] else ""
    if suffix in EFFORT_WORDS:
        warnings.append(dict(code="effort_suffix_alias", message=(
            '%s ends in "-%s". A suffix does not set the effort; only --thinking does, and a gateway may route the '
            "alias to a generic model." % (entry["id"], suffix))))
    return warnings


def _split_thinking(model, thinking):
    """Apply a ``:<level>`` suffix of --model; a suffix that is not a level stays part of the id."""
    head, _, tail = model.rpartition(":")
    if head and tail in THINKING_LEVELS:
        if thinking is not None and thinking != tail:
            _fail("invalid_argument", f"--model ends in :{tail} but --thinking is {thinking}; give one level")
        model, thinking = head, tail
    if thinking is None:
        _fail("invalid_argument", "give --thinking (or a :<level> suffix on --model)")
    if thinking not in THINKING_LEVELS:
        _fail("invalid_argument", "--thinking must be one of " + " ".join(THINKING_LEVELS))
    return model, thinking


def preflight_pi(model, thinking, provider=None, models_json=None):
    model, thinking = _split_thinking(model, thinking)
    path = _models_json_path(models_json)
    providers = _load_models(path)
    provider, provider_cfg, entry = _resolve_pi_model(providers, model, provider)
    blocked = _pi_blocker(provider_cfg, entry, thinking)
    if blocked:
        alternatives = [m["id"] for m in _model_entries(provider_cfg)
                        if m is not entry and _pi_blocker(provider_cfg, m, thinking) is None][:10]
        _fail("effort_not_sendable", blocked[1], reason=blocked[0], provider=provider, model_id=entry["id"],
              thinking=thinking, alternatives=alternatives)
    support, source = _compat_support(provider_cfg, entry)
    warnings = _pi_warnings(provider_cfg, entry, thinking)
    return dict(check="pi-preflight", status="warn" if warnings else "ok", provider=provider,
                model_id=entry["id"], thinking=thinking, sent_effort=_sent_effort(entry, thinking),
                supports_reasoning_effort=support, supports_source=source, warnings=warnings,
                models_json=str(path))


INSTANT_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})?$")
GATEWAY_WINDOW_SLACK = datetime.timedelta(seconds=5)
GATEWAY_REQUEST = re.compile(r"^\W*POST /v1/chat/completions \| ([^|]+?) \|(.*)$")
GATEWAY_ROUTE = " \u2192 "
GATEWAY_EFFORT = re.compile(r"\| effort=(\S+)")


def _parse_instant(value):
    """A UTC datetime from an ISO timestamp with any fraction length; None when it is not one."""
    match = INSTANT_PATTERN.match(value) if isinstance(value, str) else None
    if not match:
        return None
    stamp, fraction, zone = match.groups()
    text = f"{stamp}.{(fraction or '0')[:6].ljust(6, '0')}" + ("+00:00" if zone in (None, "Z") else zone)
    try:
        return datetime.datetime.fromisoformat(text).astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _pi_session(path):
    records, truncated = _read_jsonl(path)
    if not records:
        # Nothing complete is written yet: the host has made the session file but not finished its first record.
        _fail("incomplete", "the session file holds no complete record yet; the session is still being written",
              source_path=str(path))
    session = records[0]
    if session.get("type") != "session" or not isinstance(session.get("id"), str) \
            or not ID_PATTERN.fullmatch(session["id"]) or len(session["id"]) > 128:
        _fail("unrecognised_format", f"{path} does not start with a Pi session record that has an id")
    messages = [r["message"] for r in records if r.get("type") == "message" and isinstance(r.get("message"), dict)]
    assistants = [r for r in records if r.get("type") == "message"
                  and isinstance(r.get("message"), dict) and r["message"].get("role") == "assistant"]
    triples = {tuple(_setting(r["message"].get(key)) for key in ("provider", "model", "thinkingLevel"))
               for r in assistants}
    if any(not isinstance(v, str) or not v for triple in triples for v in triple):
        _fail("mixed_or_unknown_settings", "the session has an assistant record with an unknown provider, model or "
              "thinking level", source_path=str(path))
    changes = {(_setting(r.get("provider")), _setting(r.get("modelId")))
               for r in records if r.get("type") == "model_change"}
    levels = {_setting(r.get("thinkingLevel")) for r in records if r.get("type") == "thinking_level_change"}
    provider, model, level = next(iter(triples)) if len(triples) == 1 else (None, None, None)
    if assistants and (len(triples) != 1 or not changes <= {(provider, model)} or not levels <= {level}):
        _fail("mixed_or_unknown_settings", "the session ran with more than one provider, model or thinking level",
              source_path=str(path), triples=sorted([list(t) for t in triples]))
    prompts = sum(1 for m in messages if m.get("role") == "user")
    if not prompts:
        _fail("unrecognised_format", f"{path} has no user prompt record")
    if prompts > 1:
        _fail("resumed", "the session holds more than one user prompt (resumed or re-prompted run)",
              prompts=prompts, source_path=str(path))
    if truncated or not assistants or assistants[-1]["message"].get("stopReason") != "stop":
        _fail("incomplete", "the session has not finished: no final assistant reply with stopReason stop yet",
              source_path=str(path))
    return dict(id=session["id"], model=model, level=level, assistants=assistants)


def _gateway_scan(paths, model, start, end):
    """Requests for `model` between start and end, and the upstream ids routed for it. Streams each physical log once."""
    requests, upstreams, seen = [], set(), set()
    for path in paths:
        try:
            info = path.stat()
            identity = (info.st_dev, info.st_ino) if info.st_ino else os.path.normcase(os.path.realpath(path))
            if identity in seen:
                continue
            seen.add(identity)
            with open(path, encoding="utf-8", errors="replace") as stream:
                for number, line in enumerate(stream, 1):
                    if model not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    when = _parse_instant(record.get("time")) if isinstance(record, dict) else None
                    if when is None or not start <= when <= end:
                        continue
                    tag = record.get("tag")
                    if tag not in ("ROUTING", "HTTP"):
                        continue
                    msg = record.get("msg")
                    if msg is None:
                        continue  # no text, so no request and no route
                    if not isinstance(msg, str):
                        # Its request or route cannot be read, so the attested effort cannot be trusted either.
                        _fail("unrecognised_format", f"{path}:{number} is a gateway record ({tag}) for {model} in the "
                              "session window whose msg is not text")
                    if tag == "ROUTING":
                        left, arrow, right = msg.partition(GATEWAY_ROUTE)
                        if arrow and left.strip() == model and right.strip():
                            upstreams.add(right.strip())
                        continue
                    match = GATEWAY_REQUEST.match(msg)
                    if match and match.group(1) == model:
                        effort = GATEWAY_EFFORT.search(match.group(2))
                        requests.append(effort.group(1) if effort else None)
        except OSError as exc:
            _fail("not_found", f"cannot read gateway log {path}: {exc.strerror or exc}")
    return requests, upstreams


def _pi_window(path, assistants):
    """From the first turn's start (its record time less its duration) to the last turn's end, with slack."""
    first, last = assistants[0], assistants[-1]
    began, ended = _parse_instant(first.get("timestamp")), _parse_instant(last.get("timestamp"))
    duration = first["message"].get("durationMs")
    if began is None or ended is None or isinstance(duration, bool) or not isinstance(duration, (int, float)) \
            or duration < 0:
        _fail("unrecognised_format", f"{path} has assistant turns without a usable timestamp and durationMs")
    return began - datetime.timedelta(milliseconds=duration) - GATEWAY_WINDOW_SLACK, ended + GATEWAY_WINDOW_SLACK


def _pi_session_path(session_file, session_id, sessions_dir):
    if session_file is not None:
        return Path(session_file)
    _check_id(session_id, "--session-id")
    if sessions_dir is None:
        sessions_dir = os.environ.get("PI_CODING_AGENT_SESSION_DIR")
    if sessions_dir is None:
        base = os.environ.get("PI_CODING_AGENT_DIR")
        sessions_dir = Path(base) / "sessions" if base else Path.home() / ".pi" / "agent" / "sessions"
    root = Path(sessions_dir)
    if not root.is_dir():
        _fail("not_found", f"Pi sessions directory does not exist: {root}")
    matches = sorted(p for p in root.glob(f"*/*_{session_id}.jsonl") if p.is_file())
    if not matches:
        _fail("not_found", f"no saved Pi session matches {root / '*' / ('*_' + session_id + '.jsonl')}")
    if len(matches) > 1:
        _fail("ambiguous", "that session id is saved more than once; pass --session-file",
              candidates=[str(p) for p in matches])
    return matches[0]


def find_pi(session_file=None, session_id=None, sessions_dir=None, gateway_logs=None):
    path = _pi_session_path(session_file, session_id, sessions_dir)
    if not gateway_logs:
        gateway_logs = [Path.home() / ".omniroute" / "logs" / "application" / "app.log"]
    if not path.is_file():
        _fail("not_found", f"Pi session file does not exist: {path}")
    session = _pi_session(path)
    start, end = _pi_window(path, session["assistants"])
    requests, upstreams = _gateway_scan([Path(p) for p in gateway_logs], session["model"], start, end)
    if len(requests) < len(session["assistants"]):
        _fail("not_found", f"{len(requests)} gateway requests for {session['model']} in the window, fewer than the "
              f"{len(session['assistants'])} assistant turns of the session",
              reason="gateway_requests_missing", model_id=session["model"], gateway_request_count=len(requests),
              record_count=len(session["assistants"]), source_path=str(path))
    missing = sum(1 for effort in requests if effort is None)
    if missing:
        _fail("mixed_or_unknown_settings",
              f"{missing} of {len(requests)} gateway requests for {session['model']} in the window carried no effort; "
              "the requested effort was not sent or cannot be attributed to this session.",
              model_id=session["model"], gateway_request_count=len(requests), requests_without_effort=missing,
              source_path=str(path))
    efforts = sorted({effort.lower() for effort in requests})
    if len(efforts) > 1:
        _fail("mixed_or_unknown_settings",
              f"the gateway requests for {session['model']} in the window carried more than one effort: "
              + ", ".join(efforts), model_id=session["model"], efforts=efforts,
              gateway_request_count=len(requests), source_path=str(path))
    return dict(level="gateway-attested-request", verified=False, host="pi", gateway="omniroute",
                attested_model_id=session["model"], attested_effort=efforts[0],
                client_thinking_level=session["level"],
                upstream_model_id=next(iter(upstreams)) if len(upstreams) == 1 else None,
                execution_id=f"pi-{session['id']}", record_count=len(session["assistants"]),
                gateway_request_count=len(requests), source_path=str(path),
                gateway_paths=[str(p) for p in gateway_logs],
                note="Shows what Pi sent and the gateway received, not what the provider applied. "
                     "This is not an effective receipt.")


# --- CLI ---------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        _fail("invalid_argument", message)


def _parser():
    parser = _Parser(prog="receipt.py", description="Find a helper run's effective-model receipt in local host records.")
    hosts = parser.add_subparsers(dest="host", parser_class=_Parser)
    claude = hosts.add_parser("claude", help="Claude Code subagent transcript")
    which_claude = claude.add_mutually_exclusive_group(required=True)
    which_claude.add_argument("--agent-id")
    which_claude.add_argument("--run-id")
    claude.add_argument("--session-id")
    claude.add_argument("--projects-dir")
    codex = hosts.add_parser("codex", help="Codex child rollout")
    codex.add_argument("--parent-thread", required=True)
    codex.add_argument("--task-name")
    codex.add_argument("--since")
    codex.add_argument("--sessions-dir")
    codex.add_argument("--now")
    pi = hosts.add_parser("pi", help="Gateway-attested request report for a saved Pi session")
    which = pi.add_mutually_exclusive_group(required=True)
    which.add_argument("--session-file")
    which.add_argument("--session-id")
    pi.add_argument("--sessions-dir")
    pi.add_argument("--gateway-log", action="append")
    preflight = hosts.add_parser("pi-preflight", help="Can Pi send the requested effort for a models.json entry?")
    preflight.add_argument("--model", required=True)
    preflight.add_argument("--thinking")
    preflight.add_argument("--provider")
    preflight.add_argument("--models-json")
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        args = _parser().parse_args(argv)
        if args.host == "claude":
            if args.run_id is not None:
                receipt = find_claude_run(args.run_id, args.session_id, args.projects_dir)
            else:
                receipt = find_claude(args.agent_id, args.session_id, args.projects_dir)
        elif args.host == "codex":
            receipt = find_codex(args.parent_thread, args.task_name, args.since, args.sessions_dir, args.now)
        elif args.host == "pi":
            receipt = find_pi(args.session_file, args.session_id, args.sessions_dir, args.gateway_log)
        elif args.host == "pi-preflight":
            receipt = preflight_pi(args.model, args.thinking, args.provider, args.models_json)
        else:
            _fail("invalid_argument", "host must be claude, codex, pi or pi-preflight")
    except ReceiptError as exc:
        print(json.dumps(exc.details, sort_keys=True), file=sys.stderr)
        return EXIT_CODES[exc.error]
    except Exception as exc:  # a shape no reader above anticipated: a JSON error with its exit code, never a traceback
        details = dict(error="unrecognised_format", message=(
            "the host record has a shape this finder does not read (%s)" % type(exc).__name__))
        print(json.dumps(details, sort_keys=True), file=sys.stderr)
        return EXIT_CODES["unrecognised_format"]
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
