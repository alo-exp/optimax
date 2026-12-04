"""Find one helper run's effective model and effort in local host records.

Read-only and stdlib only. Run as ``python3 -I -B receipt.py HOST ...``:

  claude --agent-id ID [--session-id SID] [--projects-dir DIR]
      Reads DIR/*/<SID or *>/subagents/agent-<ID>.jsonl (DIR defaults to
      $CLAUDE_CONFIG_DIR/projects, else ~/.claude/projects). ID is the agentId the
      Agent tool returned; SID is the parent session id ($CLAUDE_CODE_SESSION_ID
      where the host sets it).
  codex --parent-thread ID [--task-name NAME] [--since ISO] [--sessions-dir DIR] [--now ISO]
      Scans DIR/YYYY/MM/DD/rollout-*.jsonl (DIR defaults to $CODEX_HOME/sessions,
      else ~/.codex/sessions) for direct children of thread ID ($CODEX_THREAD_ID in
      the parent). Without --since it scans today and yesterday in both UTC and
      local time; --now fixes "today" for reproducible scans.

On success prints one JSON object on stdout and exits 0:
  {effective_model_id, effective_effort, execution_id, source_path, host, record_count}
Otherwise prints one JSON object {error, message, ...} on stderr and exits:
  1 invalid_argument, 2 not_found, 3 ambiguous (or resumed), 4 mixed_or_unknown_settings,
  5 incomplete, 6 unrecognised_format.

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
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
TASK_PATTERN = re.compile(r"^[A-Za-z0-9_./-]+$")
SYNTHETIC_MODEL = "<synthetic>"
HANDBACK_TOOLS = {"SubagentHandback"}
EXIT_CODES = {
    "invalid_argument": 1, "not_found": 2, "ambiguous": 3, "resumed": 3,
    "mixed_or_unknown_settings": 4, "incomplete": 5, "unrecognised_format": 6,
}


class ReceiptError(Exception):
    def __init__(self, error, message, **details):
        super().__init__(message)
        self.error = error
        self.details = dict(error=error, message=message, **details)


def _fail(error, message, **details):
    raise ReceiptError(error, message, **details)


def _check_id(value, label):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value) or len(value) > 128:
        _fail("invalid_argument", f"{label} must match {ID_PATTERN.pattern}")
    return value


def _read_jsonl(path):
    """Return parsed records; a truncated final line is reported separately."""
    try:
        # Only "\n" ends a JSONL record; splitlines() would also break on U+2028 etc.
        lines = Path(path).read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeError) as exc:
        _fail("unrecognised_format", f"cannot read {path}: {exc}")
    records, truncated = [], False
    content = [(n, line) for n, line in enumerate(lines, 1) if line.strip()]
    for index, (number, line) in enumerate(content):
        try:
            record = json.loads(line)
        except ValueError:
            if index == len(content) - 1:
                truncated = True
                break
            _fail("unrecognised_format", f"{path}:{number} is not a JSON record")
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            _fail("unrecognised_format", f"{path}:{number} has no record type")
        records.append(record)
    return records, truncated


def _single_pair(pairs, where):
    if any(not isinstance(m, str) or not m or not isinstance(e, str) or not e for m, e in pairs):
        _fail("mixed_or_unknown_settings", f"{where} has a record with unknown model or effort",
              pairs=sorted([str(m), str(e)] for m, e in pairs))
    if len(pairs) != 1:
        _fail("mixed_or_unknown_settings", f"{where} ran with more than one model/effort pair",
              pairs=sorted([m, e] for m, e in pairs))
    return next(iter(pairs))


# --- Claude Code -----------------------------------------------------------------

def _claude_is_prompt(record):
    """A user record that starts a prompt segment (not a tool result or host note)."""
    if record.get("type") != "user" or record.get("isMeta") or record.get("isCompactSummary"):
        return False
    content = (record.get("message") or {}).get("content")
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
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            _fail("unrecognised_format", f"cannot parse {meta_path}")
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


def find_claude(agent_id, session_id=None, projects_dir=None):
    _check_id(agent_id, "--agent-id")
    if session_id is not None:
        _check_id(session_id, "--session-id")
    if projects_dir is None:
        base = os.environ.get("CLAUDE_CONFIG_DIR")
        projects_dir = Path(base) / "projects" if base else Path.home() / ".claude" / "projects"
    root = Path(projects_dir)
    if not root.is_dir():
        _fail("not_found", f"projects directory does not exist: {root}")
    pattern = f"*/{session_id or '*'}/subagents/agent-{agent_id}.jsonl"
    matches = sorted(p for p in root.glob(pattern) if p.is_file())
    if not matches:
        _fail("not_found", f"no subagent transcript matches {root / pattern}")
    if len(matches) > 1:
        _fail("ambiguous", "agent id appears in more than one session; pass --session-id",
              candidates=[str(p) for p in matches])
    path = matches[0]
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
            if not isinstance(message, dict) or not isinstance(message.get("model"), str):
                _fail("unrecognised_format", f"{path} has an assistant record without message.model")
            assistants.append(record)
    if not prompts:
        _fail("unrecognised_format", f"{path} has no initial prompt record")

    pairs = set()
    for record in assistants:
        effort = record.get("effort")
        turn = record.get("perTurnEffort")
        if turn is not None and turn != effort:
            pairs.add((record["message"]["model"], turn))
        pairs.add((record["message"]["model"], effort))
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


def _first_record(path):
    try:
        with open(path, encoding="utf-8") as stream:
            record = json.loads(stream.readline())
    except (OSError, UnicodeError, ValueError):
        return None
    if isinstance(record, dict) and record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
        return record["payload"]
    return None


def _codex_spawn(meta):
    source = meta.get("source")
    spawn = source.get("subagent", {}).get("thread_spawn") if isinstance(source, dict) else None
    spawn = spawn if isinstance(spawn, dict) else {}
    parents = {v for v in (meta.get("parent_thread_id"), spawn.get("parent_thread_id")) if v}
    paths = {v for v in (meta.get("agent_path"), spawn.get("agent_path")) if v}
    return parents, paths


def _task_matches(task_name, paths):
    for path in paths:
        if path == task_name or ("/" not in task_name and path.rsplit("/", 1)[-1] == task_name):
            return True
    return False


def _leaf_matches(task_name, paths):
    """A nested name that no child path equals: match the child's own leaf instead."""
    leaf = task_name.rsplit("/", 1)[-1]
    return bool(leaf) and any(path.rsplit("/", 1)[-1] == leaf for path in paths)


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
    _check_id(parent_thread, "--parent-thread")
    if task_name is not None and (not TASK_PATTERN.fullmatch(task_name) or len(task_name) > 256):
        _fail("invalid_argument", f"--task-name must match {TASK_PATTERN.pattern}")
    since_time = _parse_time(since, "--since") if since is not None else None
    now_time = _parse_time(now, "--now") if now is not None else datetime.datetime.now(datetime.timezone.utc)
    if sessions_dir is None:
        base = os.environ.get("CODEX_HOME")
        sessions_dir = Path(base) / "sessions" if base else Path.home() / ".codex" / "sessions"
    root = Path(sessions_dir)
    if not root.is_dir():
        _fail("not_found", f"sessions directory does not exist: {root}")

    folders = [root / f"{d.year:04d}" / f"{d.month:02d}" / f"{d.day:02d}" for d in _scan_dates(now_time, since_time)]
    children = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("rollout-*.jsonl")):
            if not path.is_file():
                continue
            meta = _first_record(path)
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

    pairs, applied, events = set(), set(), []
    contexts = 0
    for record in records[1:]:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            _fail("unrecognised_format", f"{path} has a record without an object payload")
        # A fork child repeats its parent's session_meta as inherited history; only the
        # first record identifies this rollout.
        if record["type"] == "turn_context":
            contexts += 1
            pairs.add((payload.get("model"), payload.get("effort")))
        elif record["type"] == "event_msg":
            kind = payload.get("type")
            if kind in ("task_started", "task_complete", "turn_aborted"):
                events.append(kind)
            elif kind == "thread_settings_applied":
                settings = payload.get("thread_settings")
                if isinstance(settings, dict) and ("model" in settings or "reasoning_effort" in settings):
                    applied.add((settings.get("model"), settings.get("reasoning_effort")))
    if contexts:
        model, effort = _single_pair(pairs, str(path))
        if applied and applied != {(model, effort)}:
            _fail("mixed_or_unknown_settings", f"{path} thread settings disagree with its turn context",
                  pairs=sorted([str(m), str(e)] for m, e in pairs | applied))
    if events.count("task_started") > 1:
        _fail("resumed", "the child ran more than one turn (follow-up input or resume)",
              turns=events.count("task_started"), source_path=str(path))
    if truncated or not events or events[-1] != "task_complete":
        _fail("incomplete", "the child has not completed its turn", source_path=str(path))
    if not contexts:
        _fail("unrecognised_format", f"{path} has no turn_context record")
    return dict(effective_model_id=model, effective_effort=effort, execution_id=execution_id,
                source_path=str(path), host="codex", record_count=contexts)


# --- CLI ---------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        _fail("invalid_argument", message)


def _parser():
    parser = _Parser(prog="receipt.py", description="Find a helper run's effective-model receipt in local host records.")
    hosts = parser.add_subparsers(dest="host", parser_class=_Parser)
    claude = hosts.add_parser("claude", help="Claude Code subagent transcript")
    claude.add_argument("--agent-id", required=True)
    claude.add_argument("--session-id")
    claude.add_argument("--projects-dir")
    codex = hosts.add_parser("codex", help="Codex child rollout")
    codex.add_argument("--parent-thread", required=True)
    codex.add_argument("--task-name")
    codex.add_argument("--since")
    codex.add_argument("--sessions-dir")
    codex.add_argument("--now")
    return parser


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        args = _parser().parse_args(argv)
        if args.host == "claude":
            receipt = find_claude(args.agent_id, args.session_id, args.projects_dir)
        elif args.host == "codex":
            receipt = find_codex(args.parent_thread, args.task_name, args.since, args.sessions_dir, args.now)
        else:
            _fail("invalid_argument", "host must be claude or codex")
    except ReceiptError as exc:
        print(json.dumps(exc.details, sort_keys=True), file=sys.stderr)
        return EXIT_CODES[exc.error]
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
