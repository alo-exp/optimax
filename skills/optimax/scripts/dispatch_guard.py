"""Optimax read-only PreToolUse dispatch guard and Stop hook (Claude Code and Codex).

In a session that is `on` in the project's ledger, a helper dispatch (Claude `Agent`/`Task`, Codex
`spawn_agent`) is denied unless it names a reservation from `performance.py prepare` for this session, this
platform and its current generation that is not assessed yet, or carries an explicit non-implementation escape.

Claude (`Agent`/`Task`): the brief carries a line that is exactly `optimax-run: <run_id>`. After stripping at
most three leading spaces, trailing whitespace and one optional pair of wrapping backticks, nothing else may
be on the line: no list, quote, bold, numbering, heading or trailing text. Only top-level string fields of the
tool input are read (not `description`), plus `items[].text`, and lines inside ``` or ~~~ fences are ignored.
Only the first 2 MiB of the brief is read: the marker (and, in a review, the stack line) must be in that part. A longer
brief with a valid marker there is judged as usual; in an `on` session one with no marker in it is denied with "the
optimax-run line must be near the top" (outside an `on` session any doubt allows).
The stdin payload is capped at 25 MiB (12 bytes per brief character at worst-case JSON escaping, plus 1 MiB); a payload
above that cap is denied (fail closed; it cannot be parsed, so only OPTIMAX_GUARD=0 allows it) in the shape of its event
(read from the bytes already read: a PreToolUse deny, or `decision: block` for UserPromptSubmit and Stop; both shapes
when the event is unclear), while one that cannot
be read in time is allowed (fail open).
More than one distinct marker line denies. The escape is `optimax-run: unscored (review)`;
`unscored (research)` and `unscored (native)` are allowed only when `subagent_type` is a read-only type
(Explore, Plan, claude-code-guide, web-fetch), so an edit-capable helper cannot be labeled as research.
`review` is allowed for any type on purpose: a reviewer must run the tests and is dispatched as a model-pinned
custom agent type, which is never read-only (Codex has no agent type to check at all). `unscored (controller-error)`
is no longer an escape (0.7.6): it is denied with one hint line that names the `off` and `doctor` commands (a helper
is told to report it to its lead instead, because a helper never offers `off`).

Codex (exactly the tool names `spawn_agent` and `collaborationspawn_agent`; any other name, such as an `mcp__`
tool, is not a Codex spawn): the host encrypts `tool_input.message`, so the brief is invisible and every
`optimax-run:` line in any readable field is ignored. Only `task_name` and a few small fields are readable. The
last `/`-segment of `task_name` must be a full match of `ox_<12 lowercase hex>` plus an optional `_label`
(prepare's `task_name_marker`), the unique prefix of a pending Codex run of this session and generation; or
`ox_unscored_(review|research)` plus an optional `_label` for a non-implementation helper (`research` is refused
for `agent_type` worker; there is no `controller_error` name, because `off` is the way out of a broken
controller); or `ox_guard_selftest`, which is always denied in an `on` session with a recognisable message (the
guard self-test). There is no model or effort fallback: every live Codex spawn payload carries a `task_name` key,
so a spawn without a usable name is denied and the text names the task name to use for up to four pending
runs, says how many more, and `status` lists the rest. The deny
text never names the escape on Codex. A reservation of the other platform never satisfies a spawn, and a copied
token says whose run it names: `prepared for claude, not codex`, or `belongs to another session` for a Codex run of
another session (`unknown` is only for a token in no ledger). On Codex a `tool_input` that is not
an object is unreadable and allowed. On Claude it has no readable brief and is denied like a brief without a marker. Role and tier are not in a Claude payload and cannot be bound at
dispatch. A Claude call that carries its own `model` (an alias or a full id) naming another family than the marker run's
model, or an `effort` that differs from the run's, is denied with the model and effort to pass instead; an absent or
unrecognised value allows. After a Codex token matches, readable `tool_input.model` and `reasoning_effort` must
match the reservation. The parent model does not count. The receipt check at `assess` is the backstop.

Ledgers: the guard looks at every ledger under `model-perf/` that holds the session (named users first, then
the newest files, at most 256 files and 1.5 seconds; the stdin wait is a separate 2.0 seconds, both inside the 5 s hook timeout), and at the project root named by `CLAUDE_PROJECT_DIR`
then the payload `cwd` (primary checkout of each); on Codex only the payload `cwd` is used while it is
a usable directory, because a Codex started from a Claude terminal inherits another project's `CLAUDE_PROJECT_DIR`. The session is guarded if the latest session row of ANY
holder says on, a marker is valid if ANY such holder validates it, and `OPTIMAX_USER` or the project's saved id
(`identity.json` beside the project preference) naming a ledger that holds the session selects it alone. The named-first
order also uses an id from the project or user record or from the GitHub or GitLab CLI files (read, never a process). A bad row never hides the session: it is skipped, the last parseable state
stands (a session known only from bad rows counts as on), and the deny text switches to a recovery variant
that names `doctor` and `off`.

Nested helpers are guarded like the root. A nested helper (a non-empty string `agent_id`, `subagent_id`,
`parent_session_id`, `parent_thread_id` or `agent_path` at the top level) carries the root's `session_id`; a Codex
lead also ran `on` and `prepare` under its own thread id, which is the payload `agent_id`. The dispatch is guarded
when either session is on, and a reservation of either session is accepted. The deny text is addressed to a helper
(it never offers `off`).

A session id that is only dots (`.`, `..`) is refused like receipt.py refuses it: such an event is never judged. A
session id that starts with `-` is printed in the `--session=<id>` / `--session-id=<id>` / `--parent-thread=<id>`
form (performance.py and receipt.py use argparse, which reads `--session -id` as another option). The ledger is read
with the controller's strict CSV rules, so a file cut inside its last quoted field is damage (recovery text). A
near-miss marker deny for a session that already holds a prepared, unassessed Claude run is a short hint (put the
`optimax-run: <run_id>` line alone, above any code fence) without the prepare block.

Follow-ups (Claude `SendMessage`; Codex `followup_task` and `send_message`, also host-prefixed): from the root only,
a message to an already assessed or identified abandoned helper is denied: new or fix work is a new prepared dispatch
(a continued helper cannot be scored). Claude: `to` or `recipient` must exactly match the assessment's execution ID
or the agent ID in `abandoned-<run_id>:<agent_id>`, for a Claude launch in this session. An old or `--no-helper-id`
Claude abandon row has no agent ID to block. Codex: the last `/`-segment of `target` fully matches `ox_<12 hex>`
(plus an optional `_label`) and uniquely names a closed run of this session, even for an old abandon row. The matcher names exactly
`followup_task` and `send_message`: a live check on Codex CLI 0.173.0 lists the root's collaboration tools as
spawn_agent, followup_task, send_message, wait_agent, interrupt_agent and list_agents, with no `send_input`, and only
`followup_task` resumes a finished child. Anything else (a running or
unknown helper, a teammate, `/root`, a message from a nested helper to its parent) is allowed. There is no escape.
A follow-up to a finished but still unassessed helper is allowed on purpose: the payload carries no status and an
unassessed run has none in the ledger, so a finished helper looks exactly like a running one, and denying it would
block steering of a live helper.

Stop hook: the same script, dispatched on `hook_event_name` "Stop". In an `on` session it blocks once per Stop chain
with `{"decision": "block", "reason": ...}` while this session and generation still hold prepared runs that are neither
assessed nor abandoned. Up to four are listed with receipt and abandon commands and a status command for the one-line
assess template. On Codex, whose Stop payload has no running-helper key, the last line tells the lead to wait for a
running helper to finish before scoring. It never blocks
when `stop_hook_active` is set, for a nested sender, or while `background_tasks` lists a subagent that is still
running; a damaged ledger allows. Every ledger problem allows.

Review stack line (0.7.6): a Claude brief with the escape `optimax-run: unscored (review)` must also carry one distinct line
`optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off` (same line rules as the marker; an identical repeat counts once).
The context-stack manifest and wire consent ($OPTIMAX_STACK_HOME or ~/.optimax/stack) decide what is required:
Graphify needs a path to an existing regular file named graph.json that is not a link, LeanCTX needs `exact`,
and `agentmemory=off` is required whenever the line is present. Absent or unconsented tools may say `unavailable`. A missing or unusable manifest
requires nothing but `agentmemory=off` when a line is given, and `unavailable` is allowed. A bad line is denied with the
line to add and `GRAPHIFY_OUT=graphify-out graphify update <copy> --no-cluster`; the guard builds and writes nothing. Codex hides the brief, so
nothing is checked at a Codex spawn. The guard checks the brief, not each tool call.

Review sessions: a `UserPromptSubmit` event (block shape `{"decision":"block","reason":...}`) whose prompt carries the
review marker (the line `optimax-run: unscored (review)`, or the Codex task name `ox_unscored_review[_label]` alone on a
line, optionally as a `- ` or `* ` list item; a mention inside a sentence is not a name) needs the same stack line. The
review marker is the scope for all of these checks: the session's ledger state and the
project's standing default do not matter (OPTIMAX_GUARD=0 switches them off). A
`PreToolUse` of an `mcp__` tool of agentmemory, or of LeanCTX with a `mode` of map or signatures, is denied inside a
review session or review subagent, which is found by the marker in the first prompt of its transcript (a bounded read of
the first 2 MiB of the file the payload names; a Claude subagent's own file is
`<transcript minus .jsonl>/subagents/agent-<agent_id>.jsonl`). Any doubt allows. Both hosts' payload shapes are
confirmed live (Claude Code 2.1.336, Codex CLI 0.173.0). On Codex, the root's prompt is the user message tagged
`user.text` (the AGENTS.md message is not it), and a spawned child's own log starts with its `session_meta`, whose
`agent_path` names the task: `ox_unscored_review[_label]` makes a review, and any other child follows the review
status of the parent prompt its log copies (lines flagged `inherited_user_message`) or a parent found by a bounded
lookup of the local rollout. The first line of a child's log
is read up to 1 MiB (the Codex `session_meta` line; a longer or unreadable one allows), while a Claude first prompt is
read up to the 2 MiB text limit. A `UserPromptSubmit` whose transcript is the log of a
`ox_unscored_review[_label]` child would need the stack line in that prompt too, but Codex never fires
`UserPromptSubmit` for a spawned child's task (confirmed live): a Codex review child's stack line is not checked at all
(the brief is hidden at dispatch and no prompt event arrives), while the tool-call denials above still apply. That
child check is kept for a Codex that does fire the event.

Standing default: a session that no ledger holds, in a project whose standing default is ON with a recorded user id
and no kill switch, was never activated. A ledger the guard could not read (unreadable, linked, oversize, a header that
is not the controller's, a scan that ran out of files or time) counts as having seen the session, so that case allows.
On Codex only the payload `cwd` is a project for this check (an inherited `CLAUDE_PROJECT_DIR` is never used while
`cwd` is usable, and never for this check). A spawn is denied, and the Stop hook blocks once, with the `on --source
... --platform ...` and `off` commands (on Codex a default that comes from OPTIMAX_DEFAULT prints `on` without `--source`,
because the agent's shell cannot back that source). A session that is explicitly off, and a nested helper, are never affected.

The guard is stateless, read-only and fails open: it takes no lock, writes nothing (not even `__pycache__`;
run it with `-B`), runs no subprocess and never validates the ledger. It reads each ledger once, without
following symlinks. Any doubt (unreadable or oversize file, no valid header, unexpected exception, unknown
session, scan budget spent) allows the dispatch. Limits: it cannot see whether one run id is reused by two
spawns, and it does nothing on a host that has not trusted the hook. Opt out with OPTIMAX_GUARD=0 (every check) or
OPTIMAX_AUTOACTIVATE=0 (the dispatch rules, follow-ups and Stop, not the review checks). Standard library only; Python 3.9 or newer.
"""
import csv
import datetime
import io
import json
import os
import re
import shlex
import shutil
import stat
import sys
import time
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

try:
    from .ladder import POLICY_VERSION, accept, executor_template, family_history
    from .run_identity import RUN_ID as _RUN_ID, TASK_TOKEN as _TASK_TOKEN, abandoned_target, model_key, normalize_effort
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ladder import POLICY_VERSION, accept, executor_template, family_history
    from run_identity import RUN_ID as _RUN_ID, TASK_TOKEN as _TASK_TOKEN, abandoned_target, model_key, normalize_effort

_VERSION = "0.7.6"
_STDIN_DEADLINE = 2.0  # stdin wait + scan budget stay well under the 5 s hook timeout (a timeout is a fail-open too)
_LEDGER_LIMIT = 16 * 1024 * 1024
_SCAN_FILES = 256
_SCAN_SECONDS = 1.5
_LISTING_LIMIT = 4096
# The ledger header the controller (performance.py FIELDS / LEGACY_FIELDS) writes and accepts; the guard mirrors it
# without importing the controller. Any other header is damage, as it is for the controller.
_FIELDS = ("schema_version", "sequence", "timestamp", "event_type", "user_id", "platform", "role", "tier", "run_id",
           "epoch", "data")
_LEGACY_FIELDS = tuple(field for field in _FIELDS if field != "tier")
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_DEVICES = frozenset(("con", "prn", "aux", "nul") + tuple("com%d" % n for n in range(10))
                     + tuple("lpt%d" % n for n in range(10)))  # Windows device names (com0 and lpt0 count)
_WINDOWS_UNSAFE = re.compile(r'["%$`!]')  # still expanded inside double quotes by cmd.exe, Git Bash or PowerShell
_PATH_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,300}")  # control characters and very long paths get a placeholder
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")  # a printed graph path with one of these gets the placeholder instead
_MARKER_LINE = re.compile(r"optimax-run:[ \t]*(.*)")
_STACK_LINE = re.compile(r"optimax-stack:[ \t]*(.*)")
_STACK_KEYS = ("graphify", "leanctx", "agentmemory")
# A Codex review is marked by its task name; in a prompt it stands alone on a line, optionally as a list item (`- ` or
# `* `) and optionally after `task name:`.
_REVIEW_NAME_LINE = re.compile(r"(?:[-*][ \t]+)?(?:(?i:task[ _-]?name)[ \t]*[:=][ \t]*)?`?(?:/root/)?ox_unscored_review"
                               r"(?:_[A-Za-z0-9_-]{1,64})?`?")
_AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_HEAD_BYTES = 2 * 1024 * 1024  # how much of a transcript is read to find its first prompt (the text limit)
_HEAD_LINES = 200
_META_BYTES = 1024 * 1024  # a Codex child's first line (its session_meta) carries the base instructions inline
_ROLLOUT_DAYS = 32
_REVIEW_ANCESTORS = 8
_ROLLOUT_SECONDS = 0.5  # additional lookup; leave room for stdin and ledger deadlines in the 5 s hook
_SESSION_META = re.compile(rb'"type"\s*:\s*"session_meta"')
_CONTEXT_BLOCK = re.compile(r"\s*(?:<(?:environment_context|user_instructions|permissions|collaboration_mode|app-context|"
                            r"skills_instructions|INSTRUCTIONS)\b|# AGENTS\.md)")
_COMPRESSED_MODES = frozenset(("map", "signatures"))
_PROMPT_FIRST_LINE = "Optimax review guard: expected policy stop, not a crash. Do this, then resend the prompt:"
_NEAR_MISS = re.compile(r"optimax[-_ ]?run", re.IGNORECASE)
_FENCE_OPEN = re.compile(r"(?P<indent> {0,3})(?P<item>(?:[-+*]|[0-9]{1,9}[.)]) {1,4})?"
                         r"(?P<fence>`{3,}|~{3,})(?P<info>.*)")
_UNSCORED = re.compile(r"unscored[ \t]*\((review|research|native|controller-error)\)")
_READ_ONLY_TYPES = frozenset(("explore", "plan", "claude-code-guide", "web-fetch"))
_CLAUDE_FAMILIES = ("haiku", "sonnet", "opus", "fable")
_SHOWN_CHARS = 80
_READ_ONLY_TEXT = "Explore, Plan, claude-code-guide, web-fetch"
_TASK_UNSCORED = re.compile(r"ox_unscored_(review|research)(?:_[A-Za-z0-9_-]{1,64})?")
_CODEX_TOOLS = frozenset(("spawn_agent", "collaborationspawn_agent"))
_SELFTEST_NAME = "ox_guard_selftest"
_OFF_VALUES = ("0", "false", "no", "off")
_SUBAGENT_KEYS = ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path")
_TEXT_LIMIT = 2 * 1024 * 1024
# Stdin byte cap: json.dumps (ensure_ascii) writes a BMP character as 6 bytes and a non-BMP one as a 12-byte surrogate
# pair, so a brief of _TEXT_LIMIT characters can need 12 * _TEXT_LIMIT bytes; 1 MiB more covers the rest of the payload.
# Any payload whose brief is within _TEXT_LIMIT therefore always reaches the decision.
_STDIN_LIMIT = 12 * _TEXT_LIMIT + 1024 * 1024
_TERMINAL_STATUS = frozenset(("completed", "complete", "done", "failed", "error", "killed", "cancelled", "canceled",
                              "stopped", "finished", "exited"))
_FIRST_LINE = "Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:"
_PLACEHOLDER_STEPS = "<ladder step indices available>"
_PENDING_SHOWN = 4
_STOP_LIMIT = 3000  # characters of Stop reason; the Stop tests assert this budget (see _stop_commands)
_STOP_FIRST_LINE = "Optimax Stop hook: expected policy stop, not a crash."
_UNSET_LINE = ("A standing default is ON but this session was never activated. Run this (then prepare the helper), or "
               "opt this session out:")


class _Allow(Exception):
    """Raised anywhere to allow the dispatch silently."""


class _Overflow(Exception):
    """The stdin payload passed _STDIN_LIMIT: main() denies it unless OPTIMAX_GUARD turns the guard off.

    `head` is the bytes read so far; the event is taken from it, as the payload cannot be parsed."""

    def __init__(self, head=b""):
        Exception.__init__(self)
        self.head = head


class _Skipped(_Allow):
    """A ledger (or its directory) exists but could not be read: unreadable, linked, special, oversize or corrupt."""


def _complete_json(chunks):
    """The payload when the bytes so far are one whole JSON document, else None (a `}` inside a larger one is not enough)."""
    if not chunks or chunks[-1].rstrip()[-1:] != b"}":
        return None
    try:
        return json.loads(b"".join(chunks))
    except ValueError:
        return None


def _windows_chunks(descriptor, end):
    """Yield stdin chunks until EOF or `end` (a time.monotonic() value): a reader thread, because a pipe cannot be polled.

    A host that keeps stdin open must not hold the guard past its deadline: the thread is a daemon and is left blocked.
    """
    import queue
    import threading
    chunks = queue.Queue()

    def pump():
        try:
            while True:
                chunk = os.read(descriptor, 65536)
                chunks.put(chunk)
                if not chunk:
                    return
        except OSError:
            chunks.put(b"")

    threading.Thread(target=pump, daemon=True).start()
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        try:
            chunk = chunks.get(timeout=remaining)
        except queue.Empty:
            return
        if not chunk:
            return
        yield chunk


def _posix_chunks(descriptor, end):
    import select
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0 or not select.select([descriptor], [], [], remaining)[0]:
            return
        chunk = os.read(descriptor, 65536)
        if not chunk:
            return
        yield chunk


def _read_stdin(limit=_STDIN_LIMIT, deadline=_STDIN_DEADLINE):
    """Read the hook payload: return as soon as the buffer is one complete JSON object, else at EOF or the deadline.

    A host that leaves stdin open costs no waiting; a slow writer gets `deadline` seconds in all (on Windows too, through
    a reader thread). Partial JSON at the deadline raises (the caller fails open). A payload past `limit` raises
    _Overflow (the caller denies it, as it cannot be judged, unless OPTIMAX_GUARD=0).
    """
    chunks, total = [], 0
    source = _windows_chunks if os.name == "nt" else _posix_chunks
    for chunk in source(sys.stdin.fileno(), time.monotonic() + deadline):
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise _Overflow(b"".join(chunks))
        payload = _complete_json(chunks)
        if payload is not None:
            return payload
    return json.loads(b"".join(chunks))


def _safe_user(value):
    """A ledger id, not a dotted Windows device name or the reserved resolution request `auto`.

    A bare device word (`aux`) is safe: its ledger `aux-model-perf.csv` is not a device, as the
    controller accepts it. Only an id with a dot whose part before the first dot is a device name
    (`aux.smith`) names a device and is refused, matching performance.py.
    """
    return (isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None and value.lower() != "auto"
            and ("." not in value or value.partition(".")[0].lower() not in _DEVICES))


def _session_ok(value):
    """A session or thread id the guard judges: its grammar, and not only dots (receipt.py refuses `.` and `..`)."""
    return isinstance(value, str) and bool(_SESSION_ID.fullmatch(value)) and set(value) != {"."}


def _is_dispatch(name):
    return isinstance(name, str) and (name in ("Agent", "Task") or name in _CODEX_TOOLS)


def _is_followup(name):
    """Claude `SendMessage`, or a Codex `followup_task` / `send_message` (host-prefixed too), never an MCP tool.

    Those two are the only Codex tools that message a helper in a way that matters: a live check on Codex CLI 0.173.0
    lists the root's collaboration tools as spawn_agent, followup_task, send_message, wait_agent, interrupt_agent and
    list_agents. There is no `send_input`, and `followup_task` resumes a finished child while `send_message` does not,
    so no other name is matched.
    """
    return isinstance(name, str) and (name == "SendMessage" or (
        not name.startswith("mcp__") and name.endswith(("followup_task", "send_message"))))


def _is_nested(payload):
    return any(isinstance(payload.get(key), str) and payload[key].strip() for key in _SUBAGENT_KEYS)


def _is_codex(name):
    """A Codex spawn tool: exactly `spawn_agent` or `collaborationspawn_agent` (any other name is not a Codex spawn)."""
    return name in _CODEX_TOOLS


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


def _raw_brief_texts(tool_input):
    """Every string a marker may live in: top-level string fields except `description`, and `items[].text`."""
    texts = []
    if isinstance(tool_input, dict):
        for key, value in tool_input.items():
            if isinstance(value, str) and key != "description":
                texts.append(value)
            elif key == "items" and isinstance(value, list):
                texts.extend(item["text"] for item in value
                             if isinstance(item, dict) and isinstance(item.get("text"), str))
    return texts


def _brief_oversize(tool_input):
    """True when the brief's strings together are over the 2 MiB text limit (only the first 2 MiB is read)."""
    return sum(len(text) for text in _raw_brief_texts(tool_input)) > _TEXT_LIMIT


def _brief_texts(tool_input):
    """The strings a marker may live in (see _raw_brief_texts), bounded at the text limit: the first 2 MiB of an oversize
    brief, cut back to a whole line, is read and the rest is not."""
    texts, left = [], _TEXT_LIMIT
    for text in _raw_brief_texts(tool_input):
        if len(text) <= left:
            texts.append(text)
            left -= len(text)
            continue
        piece = text[:left]
        texts.append(piece[:max(piece.rfind("\n"), piece.rfind("\r")) + 1])
        break
    return texts


def _bare_line(line):
    """The line without at most three leading spaces, trailing whitespace and one pair of wrapping backticks; None
    for an indented code line."""
    if line[:4] == "    " or line[:1] == "\t":
        return None
    text = line.strip(" ").rstrip()
    if len(text) > 1 and text[0] == "`" and text[-1] == "`":
        text = text[1:-1]
    return text


def _marker_value(line):
    """The value after `optimax-run:` when `line` is a marker line, else None.

    After stripping at most three leading spaces, trailing whitespace and one optional pair of wrapping
    backticks, the line must be exactly `optimax-run: <value>`: no list, quote, bold, number or heading.
    """
    text = _bare_line(line)
    match = _MARKER_LINE.fullmatch(text) if text is not None else None
    return match.group(1).strip() if match else None


def _stack_value(line):
    """The value after `optimax-stack:` when `line` is a stack line (same line rules as a marker line), else None."""
    text = _bare_line(line)
    match = _STACK_LINE.fullmatch(text) if text is not None else None
    return match.group(1).strip() if match else None


def _scan_lines(tool_input, needle, probe):
    """The values `probe` returns for the lines of the brief's strings, in order; lines inside code fences are ignored.

    `needle` is a cheap substring test on a whole text before it is split (an unclosed fence runs to the end of its
    text).
    """
    found = []
    for text in _brief_texts(tool_input):
        if needle not in text:
            continue
        fence = None
        for line in re.split(r"\r\n|\r|\n", text):
            if fence is not None:
                closing = line.strip(" ").rstrip()
                indent = len(line) - len(line.lstrip(" "))
                if (indent <= close_indent and closing and set(closing) == {fence[0]}
                        and len(closing) >= len(fence)):
                    fence = None
                continue
            opening = _FENCE_OPEN.fullmatch(line)
            if opening and not (opening["fence"][0] == "`" and "`" in opening["info"]):
                fence = opening["fence"]
                close_indent = 3 + len(opening["indent"] + opening["item"]) if opening["item"] else 3
                continue
            value = probe(line)
            if value is not None:
                found.append(value)
    return found


def _markers(tool_input):
    """Return the marker values (text after `optimax-run:`) of the brief's marker lines, in order."""
    return _scan_lines(tool_input, "optimax-run:", _marker_value)


def _mentions_marker(tool_input):
    """True when any string anywhere in the tool input mentions an optimax-run marker (for the near-miss hint)."""
    texts = []
    try:
        _strings(tool_input, texts, [_TEXT_LIMIT])
    except _Allow:
        texts = _brief_texts(tool_input)  # an oversize input: look in the part that is read
    return any(_NEAR_MISS.search(text) for text in texts)


# ---------------------------------------------------------------- review stack line (S7)

def _consent_grants(activation, manifest_path):
    """The adjacent consent's tools map; only an absent file permits legacy fallback (None)."""
    status, consent = activation._read_json(str(manifest_path.with_name("consent.json")), activation._STACK_CONSENT_LIMIT,
                                            owned=True)
    if status == "missing":
        return None
    if status == "ok" and isinstance(consent, dict) and consent.get("schema") == 1:
        tools = consent.get("tools")
        if isinstance(tools, dict):
            return tools
    return {}


def _wire_granted(grants, tool):
    """True when there is no consent map, or the map records wire.decision == "granted" for `tool`."""
    if grants is None:
        return True
    record = grants.get(tool)
    wire = record.get("wire") if isinstance(record, dict) else None
    return isinstance(wire, dict) and wire.get("decision") == "granted"


def _stack_command_installed(command, env):
    if os.path.isabs(command):
        return os.path.isfile(command) and os.access(command, os.X_OK)
    if "/" in command or "\\" in command:
        return False
    for directory in env.get("PATH", "").split(os.pathsep):
        directory = directory.strip().strip('"')
        if not os.path.isabs(directory):
            continue
        if os.name != "nt":
            if shutil.which(command, path=directory):
                return True
        else:
            # Unlike shutil.which on older Windows Pythons, never search the current directory.
            extensions = [ext for ext in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if ext]
            names = [command] if any(command.lower().endswith(ext.lower()) for ext in extensions) else []
            names += [command + ext for ext in extensions]
            if any(os.path.isfile(os.path.join(directory, name)) and os.access(os.path.join(directory, name), os.X_OK)
                   for name in names):
                return True
    return False


def _stack_listed(env, activation):
    """The review tools (`graphify`, `leanctx`) the context-stack manifest lists, read as activation.py reads it.

    Both manifests honour a consent.json beside the current manifest: a tool whose wire.decision is not "granted" is
    not listed. Without a consent file, a legacy manifest lists every tool whose command is installed.

    The manifest is $OPTIMAX_STACK_HOME/manifest.json (default ~/.optimax/stack), schema optimax-context-stack/v1; the
    0.5 to 0.7.2 manifest is the read-only fallback while the current file is absent; it lists a tool only when its
    launch command is installed. A launch definition is not
    proof of an installation or wire consent. Older manifests without version or consent data retain the structural
    check. A missing, unreadable or malformed manifest lists nothing.
    """
    try:
        base = activation._home(None)
        if base is None:
            return frozenset()
        path = activation._stack_manifest_path(env, base)
        status, payload = activation._read_json(str(path), activation._STACK_MANIFEST_LIMIT)
        if status == "missing":
            status, payload = activation._read_json(str(activation._legacy_stack_manifest_path(env, base)),
                                                    activation._STACK_MANIFEST_LIMIT)
            if status == "ok" and activation._legacy_stack_manifest_ok(payload):
                tools = payload["tools"]
                grants = _consent_grants(activation, path)
                return frozenset(tool for tool in ("graphify", "leanctx")
                                 if _wire_granted(grants, tool)
                                 and _stack_command_installed(tools[tool]["command"], env))
            return frozenset()
        if (status != "ok" or not isinstance(payload, dict) or payload.get("schema") != activation._STACK_SCHEMA
                or payload.get("scope") != "user-global" or not activation._stack_hosts_ok(payload)
                or not isinstance(payload.get("coordination"), dict)
                or payload["coordination"].get("one_global_instance_per_tool") is not True
                or not isinstance(payload.get("tools"), dict)):
            return frozenset()
        grants = _consent_grants(activation, path)
        listed = set()
        for tool in ("graphify", "leanctx"):
            entry = payload["tools"].get(tool)
            if not activation._stack_tools_ok({tool: entry}, {tool: activation._STACK_TOOLS[tool]},
                                              activation._STACK_ALIASES):
                continue
            if not _wire_granted(grants, tool):
                continue
            # Check the current launch command, not the historical version value. Older manifests without version
            # or consent data did not distinguish an installation from a launch definition.
            if ("version" in entry or isinstance(grants, dict)) and not _stack_command_installed(entry["command"], env):
                continue
            listed.add(tool)
        return frozenset(listed)
    except Exception:
        return frozenset()


def _review_name(line):
    """True (else None) when `line` is a Codex review task name standing alone, as in a prompt that names its task.

    The line rules are the marker's (_bare_line): an indented code line never counts."""
    text = _bare_line(line)
    return True if text and _REVIEW_NAME_LINE.fullmatch(text) else None


def _is_review_prompt(prompt, host):
    """True when a prompt carries the review marker line, or the Codex review task name alone on a line."""
    texts = {"prompt": prompt}
    return (any(_is_review_value(value) for value in _scan_lines(texts, "optimax-run:", _marker_value))
            or (host == "codex" and bool(_scan_lines(texts, "ox_unscored_review", _review_name))))


def _is_review_value(value):
    """True for the marker value `unscored (review)` (the grammar of _UNSCORED)."""
    match = _UNSCORED.fullmatch(value)
    return bool(match) and match.group(1) == "review"


def _parse_stack(value):
    """The key/value fields of a stack line value, or None when it is not `key=value; key=value` of the known keys."""
    fields = {}
    parts = [part.strip() for part in value.split(";")]
    if parts and parts[-1] == "":
        parts.pop()  # one trailing `;` is harmless
    for part in parts:
        key, sep, text = part.partition("=")
        key, text = key.strip(), text.strip()
        if not sep or key not in _STACK_KEYS or key in fields:
            return None
        fields[key] = text
    return fields or None


def _split_path(value):
    """True when a stack line value looks like a graph path cut at a `;` of its own: a piece with no `=` that holds a path
    separator or names graph.json."""
    for part in value.split(";"):
        part = part.strip()
        if part and "=" not in part and ("/" in part or "\\" in part or part.endswith("graph.json")):
            return True
    return False


def _graph_problem(path):
    """Why `path` is not the graph of a frozen copy (an absolute path to an existing regular file named graph.json
    that is not a symbolic link), else None."""
    if not path or "\x00" in path or not os.path.isabs(path):
        return "is not an absolute path"
    if os.path.basename(path) != "graph.json":
        return "is not named graph.json"
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "does not exist"
    except (OSError, ValueError):
        return "cannot be read"
    if stat.S_ISLNK(info.st_mode):
        return "is a symbolic link"
    if not stat.S_ISREG(info.st_mode):
        return "is not a regular file"
    return None


def _stack_problems(values, listed):
    """The problems of a review brief's stack lines against the tools the manifest lists (empty: the brief is fine)."""
    values = list(dict.fromkeys(values))
    if len(values) > 1:
        return ["the brief has more than one distinct optimax-stack line; keep one (an identical repeat counts once)"]
    if not values:
        return ["the brief has no optimax-stack line"] if listed else []
    fields = _parse_stack(values[0])
    if fields is None:
        problem = ("the optimax-stack line is not `key=value` pairs of graphify, leanctx and agentmemory, each once, "
                   "separated by `;`")
        if _split_path(values[0]):
            problem += (" (the graph path contains `;`, which separates the fields: freeze the copy at a path without "
                        "`;`)")
        return [problem]
    problems = []
    if fields.get("agentmemory") != "off":
        problems.append("agentmemory must be off in a review (it is never used, so passes stay independent)")
    graph = fields.get("graphify")
    if graph is None or graph == "unavailable":
        if "graphify" in listed:
            problems.append("graphify must name the graph.json of the frozen copy")
    else:
        why = _graph_problem(graph)
        if why:
            # The bad path is the actionable value, so it is shown whole up to the text limit (MAC-C2-F1).
            shown = graph if len(graph) <= _TEXT_LIMIT and not _CONTROL_CHARS.search(graph) else "<path>"
            problems.append("graphify=%s %s" % (shown, why))
    exact = fields.get("leanctx")
    if exact is None:
        if "leanctx" in listed:
            problems.append("leanctx must be exact")
    elif exact != "exact" and (exact != "unavailable" or "leanctx" in listed):
        problems.append("leanctx must be exact" if "leanctx" in listed else
                        "leanctx must be exact or unavailable")
    return problems


def _stack_reason(problems, listed, first=None):
    """The deny text for a review brief or prompt with a bad stack line: the problems, the graph command, the line."""
    parts = []
    if "graphify" in listed:
        parts.append("graphify=<absolute path to graph.json>")
    elif "leanctx" not in listed:
        parts.append("graphify=unavailable")
    if "leanctx" in listed:
        parts.append("leanctx=exact")
    elif "graphify" not in listed:
        parts.append("leanctx=unavailable")
    parts.append("agentmemory=off")
    lines = [first or _FIRST_LINE, "A review brief needs one context stack line: " + "; ".join(problems) + "."]
    if "graphify" in listed:
        lines += ["Build the graph on a frozen copy of the candidate, never on the candidate itself (no API key; code "
                  "only):", "GRAPHIFY_OUT=graphify-out graphify update <copy> --no-cluster",
                  "The graph is <copy>/graphify-out/graph.json. Put this line alone in the brief, above any code "
                  "fence:"]
    else:
        lines.append("Put this line alone in the brief, above any code fence:")
    lines.append("optimax-stack: " + "; ".join(parts))
    return "\n".join(lines)


def _review_stack_denial(tool_input, env, activation, first=None):
    """The deny text when a review brief's stack line is missing or wrong, else None."""
    listed = _stack_listed(env, activation)
    problems = _stack_problems(_scan_lines(tool_input, "optimax-stack:", _stack_value), listed)
    return _stack_reason(problems, listed, first) if problems else None


def _read_ledger(path):
    """Return the ledger text. A missing file raises _Allow; a linked, special, unreadable or oversize one _Skipped."""
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
             | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise _Skipped  # a host without O_NOFOLLOW (Windows) would follow the link
    except FileNotFoundError:
        raise _Allow from None
    except OSError:
        raise _Skipped from None
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise _Allow from None
    except OSError:
        raise _Skipped from None  # a symlink (O_NOFOLLOW), a permission error, ...
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LEDGER_LIMIT:
            raise _Skipped
        chunks, total = [], 0
        while total <= _LEDGER_LIMIT:
            chunk = os.read(descriptor, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > _LEDGER_LIMIT:
            raise _Skipped
    finally:
        os.close(descriptor)
    return b"".join(chunks).decode("utf-8", "replace")


class _Scan(object):
    """What one pass over a ledger found."""

    __slots__ = ("current", "launches", "launched", "assessed", "abandoned", "damaged", "bad_line", "mentioned", "bound",
                 "executions", "owner", "tracks", "histories", "payloads")

    def __init__(self):
        self.current = None       # the last parseable session row of this session
        self.launches = {}        # run id -> launch data (this session's, plus the wanted marker run ids)
        self.launched = {}        # run id -> the launch row's timestamp text (what the Codex receipt window starts from)
        self.assessed = set()     # every assessed run id (an abandoned run is closed by an assessment row too)
        self.abandoned = set()    # follow-up candidates identified by an exact abandon sentinel
        self.damaged = False      # a row the controller would refuse was seen
        self.bad_line = None      # line number of the first such row, when known
        self.mentioned = False    # a bad row mentions this session
        self.bound = None         # the project root the ledger's metadata row is bound to
        self.executions = {}      # execution id -> run id, for the assessment rows that name a follow-up target
        self.owner = None         # row 1's user_id: the spelling the controller accepts for this ledger
        self.tracks = {}          # (platform, tier) -> last transition/launch step across all sessions,
                                  # current policy only; the rung view `_example` proves tiers against
        self.histories = {}       # (platform, tier) -> (current ids, {family: [ids]}), the revert view _example proves tiers against
        self.payloads = {}        # (platform, tier) -> parsed transition/launch payloads, oldest first: the rows `histories` derives from

    def flag(self, line, mentions):
        self.damaged = True
        if self.bad_line is None and line:
            self.bad_line = line
        if mentions:
            self.mentioned = True


def _record_row(result, platform, tier, data):
    """Record one Executor launch/transition row's ids in the scan's revert view.

    Appends the row payload itself (text order = oldest first), so the view
    feeds `ladder.family_history` -- the one history `prepare` reads (via
    `performance._family_model_ids`) -- over exactly the parsed rows, instead
    of a second hand-rolled copy of its models-map/`model_id` rule. The
    derived `(current ids, history)` entries are built once at the end of
    `_scan` (see `_history_view`), not per row, so the scan stays linear."""
    result.payloads.setdefault((platform, tier), []).append(data)


def _history_view(platform, tier, payloads):
    """`(current ids, history)` for one track over its scanned payloads, or None.

    The history is `ladder.family_history` over exactly those payloads, for
    every family any of them stored; the current id is the track family's
    `model_id` of the last row carrying one (the stored spelling), else the
    family's last stored id -- the same view `prepare` builds for its check."""
    if not payloads:
        return None
    families = set()
    for data in payloads:
        if not isinstance(data, dict):
            continue
        stored = data.get("models")
        if isinstance(stored, dict):
            families.update(stored)
        if isinstance(data.get("family"), str):
            families.add(data["family"])
    current_ids, history = {}, {}
    key = (platform, "executor", tier)
    for family in families:
        ids = family_history(payloads, key, family)
        if not ids:
            continue
        history[family] = ids
        current = None
        for data in reversed(payloads):
            if not isinstance(data, dict):
                continue
            if (data.get("platform"), data.get("role"), data.get("tier")) != key:
                continue
            if data.get("family") == family and isinstance(data.get("model_id"), str):
                current = data["model_id"]
                break
        current_ids[family] = current if current is not None else ids[-1]
    return current_ids, history


def _scan(text, session, wanted, targets=(), prefixes=()):
    """One pass over a ledger. A bad row is skipped and flagged, never fatal; a bad header raises _Allow.

    `targets` are Claude follow-up target strings. `prefixes` are
    the 12-character run id prefixes of a Codex task name: a launch row of any session starting with one is kept, so a
    copied name of another session's run can be told from one that is in no ledger.
    """
    csv.field_size_limit(_LEDGER_LIMIT)
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream, strict=True)  # as the controller reads it: a cut quote is damage
    try:
        header = next(reader, None)
    except csv.Error:
        raise _Allow from None
    mine = re.compile(r"(?<![A-Za-z0-9._:-])" + re.escape(session) + r"(?![A-Za-z0-9._:-])")
    result = _Scan()
    if not header:
        raise _Allow
    if tuple(header) not in (_FIELDS, _LEGACY_FIELDS):
        # Not the controller's header (a BOM, an extra, renamed or reordered column): the controller refuses the
        # ledger, so this is damage, never a ledger the guard judges by position.
        result.flag(1, bool(mine.search(text)))
        return result
    kind, ident, data_at = header.index("event_type"), header.index("run_id"), header.index("data")
    user_at = header.index("user_id")
    stamp_at = header.index("timestamp")
    role_at = header.index("role") if "role" in header else None
    tier_at = header.index("tier") if "tier" in header else None
    sequence_at = header.index("sequence") if "sequence" in header else None
    if "�" in text:
        result.flag(None, False)
    generations = {}
    index, errors = 0, 0
    while True:
        start = stream.tell()
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error:
            errors += 1
            # The strict reader may have consumed several physical lines without returning any fields.
            result.flag(reader.line_num, bool(mine.search(text, start, stream.tell())))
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
        if index == 1 and result.owner is None:
            owner = row[user_at]
            result.owner = owner if _safe_user(owner) else None
        if not (raw[:1] == "{" and raw[-1:] == "}"):
            result.flag(reader.line_num, bool(mine.search(raw)))
            continue
        if event == "session":
            try:
                data = json.loads(raw)
            except ValueError:
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            if (not isinstance(data, dict) or type(data.get("enabled")) is not bool
                    or not isinstance(data.get("generation"), str)):  # as the controller: no generation, no row
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            row_session = data.get("session")
            if isinstance(row_session, str):
                seen = generations.setdefault(row_session, set())
                if data["generation"] in seen:
                    result.flag(reader.line_num, row_session == session)
                    continue
                seen.add(data["generation"])
            if row_session == session:
                result.current = data
        elif event == "transition":
            # The rung view across all sessions (r6exh/F-P1-1): filtered on the
            # projection columns before any parse, so only this host's ordinary
            # Executor transitions cost a `json.loads`. Older-policy rows never
            # set the step (a tier with only older rows stays unprovable), but
            # they still enter the history below: `prepare` reads the tier from
            # each payload and counts every row regardless of policy
            # (r7el/F-C1b-1). A legacy header has no tier column to filter on,
            # so there the payload itself is parsed and judged (a damaged
            # payload flags the scan, as a bad launch does); only an ordinary
            # Executor row of a known platform is recorded.
            if role_at is None or row[role_at] != "executor":
                continue
            tier = row[tier_at] if tier_at is not None else None
            if tier_at is not None and tier not in ("low", "medium", "high", "design"):
                continue
            platform = row[header.index("platform")] if "platform" in header else None
            if platform not in ("claude", "codex"):
                continue
            try:
                data = json.loads(raw)
            except ValueError:
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            if not isinstance(data, dict):
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            if tier_at is None:
                if data.get("role") != "executor" or data.get("tier") not in ("low", "medium", "high", "design") \
                        or data.get("platform") not in ("claude", "codex"):
                    continue
                tier, platform = data["tier"], data["platform"]
            elif data.get("platform") != platform or data.get("role") != "executor" \
                    or data.get("tier") != tier:
                result.flag(reader.line_num, bool(mine.search(raw)))
                continue
            _record_row(result, platform, tier, data)
            if data.get("policy_version", POLICY_VERSION) != POLICY_VERSION:
                result.tracks.setdefault((platform, tier), None)  # older-policy only: unprovable as printed
                continue
            step = data.get("step")
            if type(step) is int:
                result.tracks[(platform, tier)] = step
        elif event == "launch":
            # The rung/revert view across all sessions (r7e0/F-C1b-1): a launch
            # whose projection columns name this host's ordinary Executor track
            # is parsed and recorded even when its session is another session's
            # (and even at an older policy -- the step stays current-only),
            # filtered on the columns before any parse like a transition, so
            # only those rows cost a `json.loads`. `prepare` counts every
            # launch of the track, so another session's launch-only model move
            # must enter the history the example proves tiers against.
            # `launches`/`launched` keep their gated meaning (this session,
            # wanted, prefixed): they authorize markers, pending runs and
            # follow-ups, so they are stored only under the old gate below.
            # A legacy header has no tier column: there a launch is parsed for
            # the track view whenever its role projection is Executor (the
            # payload then proves platform and tier), so older-policy rows of
            # a legacy ledger enter the history `prepare` counts (r7el/F-C1b-1).
            keep = row[ident] in wanted or (prefixes and row[ident].startswith(prefixes)) or mine.search(raw)
            track_launch = (role_at is not None and row[role_at] == "executor"
                            and "platform" in header and row[header.index("platform")] in ("claude", "codex")
                            and (tier_at is None or row[tier_at] in ("low", "medium", "high", "design")))
            if keep or track_launch:
                try:
                    data = json.loads(raw)
                except ValueError:
                    if keep:
                        result.flag(reader.line_num, True)
                    continue
                if not isinstance(data, dict):
                    if keep:
                        result.flag(reader.line_num, True)
                    continue
                if keep:
                    result.launches[row[ident]] = data
                    result.launched[row[ident]] = row[stamp_at]
                if track_launch and data.get("role") == "executor" \
                        and data.get("tier") in ("low", "medium", "high", "design") \
                        and data.get("platform") in ("claude", "codex"):
                    platform, tier = data["platform"], data["tier"]
                    _record_row(result, platform, tier, data)
                    if data.get("policy_version", POLICY_VERSION) == POLICY_VERSION \
                            and type(data.get("step")) is int:
                        result.tracks[(platform, tier)] = data["step"]
                    elif data.get("policy_version", POLICY_VERSION) != POLICY_VERSION:
                        result.tracks.setdefault((platform, tier), None)  # older-policy only: unprovable as printed
        elif event == "assessment":
            run_id = row[ident]
            result.assessed.add(run_id)
            launch = result.launches.get(run_id)
            if launch and ((targets and launch.get("platform") == "claude" and launch.get("session") == session)
                           or (prefixes and run_id.startswith(prefixes))):
                try:
                    execution = json.loads(raw)["request"]["execution_id"]
                except (ValueError, KeyError, TypeError):
                    result.flag(reader.line_num, True)
                    continue
                platform = launch.get("platform")
                helper = abandoned_target(execution, run_id, platform)
                if helper is not None:
                    result.abandoned.add(run_id)
                target = execution if helper is None else helper
                if target in targets:
                    result.executions.setdefault(target, run_id)
        elif event == "metadata" and result.bound is None:
            try:
                metadata = json.loads(raw)
                bound = metadata.get("root")
            except (ValueError, AttributeError):
                continue
            if result.owner is None and _safe_user(metadata.get("user_id")):
                result.owner = metadata["user_id"]
            result.bound = bound if isinstance(bound, str) and os.path.isabs(bound) else None
    for (platform, tier), payloads in result.payloads.items():
        view = _history_view(platform, tier, payloads)
        if view is not None:
            result.histories[(platform, tier)] = view
    return result


class _Holder(object):
    """A ledger that holds the session, with the state its latest row gives."""

    __slots__ = ("path", "scan", "on", "generation", "session")

    def __init__(self, path, scan, session=None):
        self.path, self.scan, self.session = path, scan, session
        current = scan.current
        if current is not None:
            self.on = current.get("enabled") is True and isinstance(current.get("generation"), str)
            self.generation = current["generation"] if self.on else None
        else:
            self.on, self.generation = True, None  # known only from a bad row: treat as on


def _ledger_paths(root, users, unreadable=None):
    """Candidate ledgers as (path, named): the named users first, then the newest files up to the cap.

    `unreadable`, when given, gets a note for every candidate (or the listing itself) the guard could not look at.
    """
    note = unreadable.append if unreadable is not None else (lambda _: None)
    directory = os.path.join(root, "model-perf")
    named = []
    for user in users:
        if _safe_user(user):
            path = os.path.join(directory, user + "-model-perf.csv")
            if path not in named:
                named.append(path)
    out = [(path, True) for path in named]
    try:
        names = sorted(name for name in os.listdir(directory)
                       if name.endswith("-model-perf.csv") and _safe_user(_user_of(name)))
    except OSError:
        note(directory)
        return out
    if len(names) > _LISTING_LIMIT:
        note(directory)  # names past the listing limit are never looked at
        names = names[:_LISTING_LIMIT]
    dated = []
    for name in names:
        path = os.path.join(directory, name)
        if path in named:
            continue
        try:
            dated.append((-os.lstat(path).st_mtime, name, path))
        except FileNotFoundError:
            continue
        except OSError:
            note(path)
    dated.sort()
    if len(dated) > _SCAN_FILES:
        note(directory)  # older ledgers beyond the file cap are never looked at
    out.extend((path, False) for _, _, path in dated[:_SCAN_FILES])
    return out


def _user_of(path):
    return os.path.basename(path)[:-len("-model-perf.csv")]


def _ledger_user(holder):
    """The --user a printed command must carry for this ledger: row 1's owner, else the file name's user.

    On a case-insensitive volume the holder's path may spell the user in another case (built from
    OPTIMAX_USER) while opening a ledger whose row 1 holds a different spelling; the controller
    refuses the path spelling, so the row-1 owner wins whenever the scan read one.
    """
    owner = getattr(holder.scan, "owner", None)
    return owner if _safe_user(owner) else _user_of(holder.path)


def _header_ok(text):
    """True when the first row of the ledger text is exactly the controller's header (current or legacy)."""
    try:
        return tuple(next(csv.reader(io.StringIO(text, newline="")), ())) in (_FIELDS, _LEGACY_FIELDS)
    except csv.Error:
        return False


def _holders(root, env, sessions, wanted, targets, activation, deadline, prefixes=(), unreadable=None,
             token_launches=None):
    """Every ledger of `root` that holds one of `sessions`; OPTIMAX_USER or the project pin naming one that does selects
    it alone.

    `unreadable`, when given, gets a note for each ledger, listing or directory that exists but that the guard could
    not read or reach in time: the session may be in it, so the caller must not call the session never activated."""
    note = unreadable.append if unreadable is not None else (lambda _: None)
    directory = os.path.join(root, "model-perf")
    try:
        if stat.S_ISLNK(os.lstat(directory).st_mode):
            note(directory)
            return []
        if not os.path.isdir(directory):
            return []
    except FileNotFoundError:
        return []
    except OSError:
        note(directory)
        return []
    env_user = env.get("OPTIMAX_USER")
    env_user = env_user if _safe_user(env_user) else None
    selected = env_user  # a user the environment or the project pin names selects its ledger alone when it holds the session
    if env_user:
        users = [env_user]
    else:
        # Files only (the project pin, the records, the gh and glab configuration): the guard never starts a process.
        try:
            hint = activation.resolve_user(root, env=env, allow_git=False)
            users = [hint["user_id"]]
            if hint["source"] == "pin":
                selected = hint["user_id"]
        except Exception:
            users = []
    found, exclusive = [], None
    for path, named in _ledger_paths(root, users, unreadable):
        if not named and time.monotonic() >= deadline:
            note(path)
            break  # scan budget spent: fail open on whatever was not reached
        try:
            text = _read_ledger(path)
        except _Skipped:
            note(path)
            continue  # an unreadable, oversize, linked or corrupt candidate never blocks a dispatch
        except (_Allow, ValueError, UnicodeError, csv.Error):
            continue  # not there
        here = []
        search_token = token_launches is not None and any(prefix in text for prefix in prefixes)
        for session in (sessions[:1] if exclusive is not None else sessions):
            holds_session = exclusive is None and session in text
            if not holds_session and not search_token:
                continue
            try:
                scan = _scan(text, session, wanted, targets, prefixes)
            except (_Allow, ValueError, UnicodeError, csv.Error):
                continue
            if search_token:
                # Diagnostic evidence only; never use another ledger's launches to authorize dispatch.
                if not scan.damaged:
                    for run_id, data in scan.launches.items():
                        if run_id.startswith(prefixes):
                            token_launches[path, run_id] = data
                search_token = False
            if holds_session and (scan.current is not None or scan.mentioned):
                here.append(_Holder(path, scan, session))
        if not here and not _header_ok(text):
            note(path)  # not a ledger the controller reads: it may still be where the session lives
        found.extend(here)
        if here and named and selected and _user_of(path) == selected:
            if token_launches is None or not any(holder.on for holder in here):
                return here
            exclusive = here
    return found if exclusive is None else exclusive


def _quote(text, placeholder, windows=None):
    """Shell-safe form of a path or word: shlex.quote on POSIX, double quotes on Windows (placeholder if unsafe)."""
    if windows is None:
        windows = os.name == "nt"
    text = str(text)
    if not windows:
        return shlex.quote(text)
    # Same rule as activation._shell_path: nothing cmd.exe, Git Bash or PowerShell would still expand inside double quotes.
    if (not _PATH_TEXT.fullmatch(text) or _WINDOWS_UNSAFE.search(text) or "\\\\" in text or text.endswith("\\")):
        return placeholder
    return '"%s"' % text


class _Request(object):
    """What every event needs: the sessions to look for, the project roots to look in and the controller scripts."""

    __slots__ = ("session", "sessions", "nested", "bases", "inherited", "activation", "here")


def _guard_off(env):
    """The kill switch every check honours (OPTIMAX_GUARD=0); the review checks honour no other."""
    if str(env.get("OPTIMAX_GUARD", "")).strip().lower() in _OFF_VALUES:
        raise _Allow


def _switched_off(env):
    """The scored dispatch rules, follow-ups and Stop also honour OPTIMAX_AUTOACTIVATE=0."""
    _guard_off(env)
    if str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _OFF_VALUES:
        raise _Allow


def _usable_dir(candidate):
    return isinstance(candidate, str) and bool(candidate) and "\x00" not in candidate and os.path.isdir(candidate)


def _request(payload, env):
    """Validate the payload's session and project; import `activation` (after the cheap checks). Raises _Allow."""
    session = payload.get("session_id")
    if not _session_ok(session):
        raise _Allow
    request = _Request()
    request.session, request.sessions = session, [session]
    request.nested = _is_nested(payload)
    agent = payload.get("agent_id")  # a Codex lead ran `on` and `prepare` under its own thread id
    if agent != session and _session_ok(agent):
        request.sessions.append(agent)
    request.bases = []
    name = payload.get("tool_name")
    codex = (_is_codex(name) if _is_dispatch(name) else
             name != "SendMessage" if _is_followup(name) else _stop_host(payload, env) == "codex")
    cwd, inherited = payload.get("cwd"), env.get("CLAUDE_PROJECT_DIR")
    # A Codex started from a Claude terminal inherits CLAUDE_PROJECT_DIR for another project: the hook only knows its
    # own cwd, so the inherited directory is used only when cwd is unusable, and never to judge an unset session.
    candidates = (cwd,) if codex and _usable_dir(cwd) else (inherited, cwd) if not codex else (inherited,)
    request.inherited = codex and not _usable_dir(cwd)
    for candidate in candidates:
        if _usable_dir(candidate):
            request.bases.append(candidate)
    if not request.bases:
        raise _Allow
    request.here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, request.here)
    import activation  # standard library only
    request.activation = activation
    return request


def _activation():
    """The activation module (standard library only), imported after the cheap checks."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import activation
    return activation


def _survey(request, env, wanted=frozenset(), targets=(), prefixes=(), token_launches=None):
    """Look in each project root for the ledgers that hold the session.

    Returns (root, on, roots, seen): the first root with an `on` holder and its on holders, every root looked at, and
    whether the session may be known: a ledger held it (a session that is off is known; an unset one is not) or a ledger
    could not be read or reached (it may hold the session, so any doubt counts as known).
    """
    deadline = time.monotonic() + _SCAN_SECONDS
    roots, seen = [], False
    for base in request.bases:
        candidate = str(request.activation.primary_root(base))
        if any(request.activation.same_path(candidate, known) for known in roots):
            continue
        roots.append(candidate)
        unreadable = []
        if token_launches is not None:
            token_launches.clear()
        holders = _holders(candidate, env, request.sessions, wanted, targets, request.activation, deadline, prefixes,
                           unreadable, token_launches)
        seen = seen or bool(holders) or bool(unreadable)
        on = [holder for holder in holders if holder.on]
        if on:
            return candidate, on, roots, True
    return None, [], roots, seen


def _unset_default(roots, env, activation):
    """(root, state) when the first project with a standing default has it ON with a user id and no kill switch."""
    for root in roots:
        try:
            state = activation.resolve(root, env=env)
        except Exception:
            raise _Allow from None
        if state.get("default") in ("on", "off"):
            user = state.get("user_id")
            if (state["default"] == "on" and _safe_user(user)
                    and "kill_switch" not in state.get("reasons", ()) and state.get("source") in
                    ("auto:project", "auto:env", "auto:user")):
                return root, state
            raise _Allow
    raise _Allow


def _decide(payload, env):
    """The deny reason for a PreToolUse payload; raises _Allow to allow.

    The review checks (the stack line of a review brief, agentmemory and LeanCTX denials in a review) honour only
    OPTIMAX_GUARD=0; follow-ups and the scored dispatch rules also honour OPTIMAX_AUTOACTIVATE=0."""
    _guard_off(env)
    if not isinstance(payload, dict):
        raise _Allow
    name = payload.get("tool_name")
    if _is_followup(name):
        _switched_off(env)
        return _decide_followup(payload, env, name)
    kind = _stack_tool(payload)
    if kind:
        return _decide_stack_tool(payload, env, kind)
    if not _is_dispatch(name):
        raise _Allow
    if not _is_codex(name):
        # A report-only review needs its context stack line when the stack manifest lists tools, whatever the session's
        # ledger state: the review marker is the scope. Codex hides the brief, so nothing can be checked there.
        denial = _review_dispatch_check(payload.get("tool_input"), env)
        if denial:
            return denial
    _switched_off(env)
    request = _request(payload, env)
    session = request.session
    tool_input = payload.get("tool_input")
    host = "codex" if _is_codex(name) else "claude"
    if host == "codex" and not isinstance(tool_input, dict):
        raise _Allow  # unreadable shape: any doubt allows
    # Codex encrypts the brief: a plaintext marker there is never evidence of a prepared run.
    markers = [] if host == "codex" or tool_input is None else _markers(tool_input)
    near_miss = host == "claude" and not markers and tool_input is not None and _mentions_marker(tool_input)
    markers = list(dict.fromkeys(markers))
    wanted = {value for value in markers if _RUN_ID.fullmatch(value) and not value.startswith("unscored")}
    prefixes = _task_prefixes(host, tool_input)
    token_launches = {} if prefixes else None
    root, on, roots, seen = _survey(request, env, wanted, prefixes=prefixes, token_launches=token_launches)
    if not on:
        if seen or request.nested or request.inherited:
            raise _Allow
        root, state = _unset_default(roots, env, request.activation)
        return _unset_reason(root, state, session, request.here, host)
    fields = tool_input if isinstance(tool_input, dict) else {}
    task = fields.get("task_name")
    task = task if isinstance(task, str) else ""
    if task.rsplit("/", 1)[-1] == _SELFTEST_NAME:
        path = os.path.abspath(__file__)
        shown = "".join(char if char.isprintable() else ascii(char)[1:-1] for char in path)
        return ("Optimax guard active ({}): expected guard self-test denial for this PreToolUse call. "
                "No helper was started. Running script: {}".format(_VERSION, shown))
    # Each holder judges against its own session; _judge raises _Allow when any holder accepts the dispatch.
    oversize = host == "claude" and not markers and tool_input is not None and _brief_oversize(tool_input)
    judged = [_judge(holder, holder.session, markers, near_miss, host, fields, oversize) for holder in on]
    if token_launches:
        for i, (problem, mine, pending) in enumerate(judged):
            if problem and problem[0] == "unknown":
                foreign = [data for (path, _), data in token_launches.items() if path != on[i].path]
                if len(foreign) == 1:
                    judged[i] = (_foreign_codex_problem(problem[1], foreign[0]), mine, pending)
    return _deny_reason(root, session, request.here, host, on, judged, nested=request.nested)


def _review_dispatch_check(tool_input, env):
    """Deny conflicting markers or an invalid stack line in a Claude review brief, regardless of activation."""
    if tool_input is None:
        return None
    markers = dict.fromkeys(_markers(tool_input))
    if any(_is_review_value(value) for value in markers):
        if len(markers) > 1:
            return _FIRST_LINE + "\n" + _PROBLEMS["multiple"]
        return _review_stack_denial(tool_input, env, _activation())
    return None


def _task_prefixes(host, tool_input):
    """The run id prefix a Codex spawn's task name carries (a one-item tuple), else ()."""
    if host != "codex" or not isinstance(tool_input, dict) or not isinstance(tool_input.get("task_name"), str):
        return ()
    token = _TASK_TOKEN.fullmatch(tool_input["task_name"].rsplit("/", 1)[-1])
    return (token.group(1),) if token else ()


def _decide_followup(payload, env, name):
    """Deny a message to a helper whose run is already assessed (root senders only); raises _Allow otherwise."""
    if _is_nested(payload):
        raise _Allow  # a helper talking to its parent or lead
    fields = payload.get("tool_input")
    if not isinstance(fields, dict):
        raise _Allow
    host = "claude" if name == "SendMessage" else "codex"
    if host == "claude":
        targets = tuple(dict.fromkeys(value for value in (fields.get("to"), fields.get("recipient"))
                                      if isinstance(value, str) and _SESSION_ID.fullmatch(value)))
        prefix = None
    else:
        target = fields.get("target")
        token = _TASK_TOKEN.fullmatch(target.rsplit("/", 1)[-1]) if isinstance(target, str) else None
        targets, prefix = (), (token.group(1) if token else None)
        if prefix is None:
            raise _Allow
    if host == "claude" and not targets:
        raise _Allow
    request = _request(payload, env)
    root, on, _, _ = _survey(request, env, targets=targets, prefixes=(prefix,) if prefix else ())
    for holder in on:
        if holder.scan.damaged:
            continue  # the controller commands would fail: never block on a damaged ledger
        scan = holder.scan
        if host == "claude":
            hit = next(((target, scan.executions[target]) for target in targets if target in scan.executions), None)
        else:
            matches = [run_id for run_id, data in scan.launches.items()
                       if data.get("session") == holder.session and data.get("platform") == "codex"
                       and run_id.startswith(prefix)]
            hit = ((target.rsplit("/", 1)[-1], matches[0])
                   if len(matches) == 1 and matches[0] in scan.assessed else None)
        if hit:
            mine = [(run_id, data) for run_id, data in scan.launches.items() if data.get("session") == holder.session]
            return _followup_reason(root, request.session, request.here, host, holder, mine, hit,
                                    abandoned=hit[1] in scan.abandoned)
    raise _Allow


def _judge(holder, session, markers, near_miss, host, fields, oversize=False):
    """Judge the dispatch against one holder: raise _Allow, or return (problem, this session's launches, pending).

    `oversize` is a Claude brief over 2 MiB with no marker line in its first 2 MiB."""
    scan, generation = holder.scan, holder.generation
    launches, assessed = scan.launches, scan.assessed
    mine = [(run_id, data) for run_id, data in launches.items() if data.get("session") == session]
    pending = [(run_id, data) for run_id, data in mine
               if data.get("platform") == "codex" and run_id not in assessed
               and (generation is None or data.get("session_generation") == generation)]
    problem = None
    if oversize:
        problem = ("oversize",)
    elif near_miss:
        problem = ("near",)
    elif len(markers) > 1:
        problem = ("multiple", markers)
    elif markers:
        problem = _marker_problem(markers[0], launches, assessed, generation, session, host, fields)
    if host == "codex":
        named = _codex_problem(fields, mine, assessed, generation, launches)  # raises _Allow for a valid task name
        problem = problem or named
    return problem, mine, pending


def _unscored_problem(category, fields):
    """Raise _Allow for an escape this agent type may use, else the problem. controller-error is no escape (0.7.6)."""
    if category == "controller-error":
        return ("controller",)  # `off` and `doctor` are the way out of a broken controller
    subagent = fields.get("subagent_type")
    read_only = isinstance(subagent, str) and subagent.strip().casefold() in _READ_ONLY_TYPES
    if category == "review" or read_only:
        raise _Allow
    return ("edit",)


def _marker_problem(value, launches, assessed, generation, session, host, fields):
    """Raise _Allow for a valid marker, else return the problem tuple with it (it always returns one)."""
    match = _UNSCORED.fullmatch(value)
    if match:
        return _unscored_problem(match.group(1), fields)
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
    if host == "claude":
        asked = _asked_mismatch(value, launch, fields)
        if asked:
            return ("asked", asked, value)
    raise _Allow


def _claude_family(text):
    """The Claude family an alias or a full model id names (`sonnet`, `claude-sonnet-5-5`), else None."""
    folded = text.casefold()
    for family in _CLAUDE_FAMILIES:
        if re.search(r"(?<![a-z])%s(?![a-z])" % family, folded):
            return family
    return None


def _effort_key(value):
    """Case and punctuation ignored, extrahigh is xhigh, med is medium (the spelling rules of performance.py)."""
    text = re.sub(r"[^a-z0-9]", "", value.casefold())
    return {"extrahigh": "xhigh", "med": "medium"}.get(text, text)


def _shown(text):
    return text if len(text) <= _SHOWN_CHARS else text[:_SHOWN_CHARS - 3] + "..."


def _asked_mismatch(run_id, launch, fields):
    """The deny line when a Claude call's own `model` or `effort` differs from its marker's reservation, else None.

    Only a readable `model` that names a known family other than the run's, and only a readable `effort` that
    differs after spelling is normalised, count: an absent, unreadable or unknown value is no evidence (any doubt
    allows, and the receipt check at assess is the backstop)."""
    model_id, effort = launch.get("model_id"), launch.get("effort")
    family = launch.get("family") if isinstance(launch.get("family"), str) else None
    family = (family or (_claude_family(model_id) if isinstance(model_id, str) else None) or "").casefold()
    model, level = fields.get("model"), fields.get("effort")
    wrong_model = (isinstance(model, str) and bool(family) and _claude_family(model) not in (None, family))
    wrong_effort = (isinstance(level, str) and bool(level.strip()) and isinstance(effort, str) and bool(effort)
                    and _effort_key(level) != _effort_key(effort))
    if not (wrong_model or wrong_effort):
        return None
    asks = _shown(model.strip()) if wrong_model else "effort " + _shown(level.strip())
    fix = "model: %s" % family if wrong_model else "effort: %s" % effort
    if wrong_model and isinstance(effort, str) and effort:
        fix += " (and effort: %s)" % effort
    elif wrong_effort and family:
        fix += " (and model: %s)" % family
    prepared = " ".join(str(item) for item in (model_id, effort) if isinstance(item, str) and item)
    return "Marker run %s was prepared for %s, but this Agent call asks for %s. Pass %s." % (
        run_id, prepared or "another model", asks, fix)


def _foreign_codex_problem(prefix, data):
    if data.get("platform") == "claude":
        return ("platform", prefix, "claude", "codex")
    return ("other", prefix)


def _codex_problem(fields, mine, assessed, generation, launches=None):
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
        if last.startswith("ox_unscored_"):
            return ("label_unscored",)  # a recognisable escape name with a label outside its grammar
        if re.match(r"ox_[0-9a-f]{12}(?![0-9a-f])", last):
            return ("label_run", last[3:15])  # a run prefix followed by something that is not `_<label>`
        return None
    prefix = token.group(1)
    matches = [run_id for run_id, _ in mine if run_id.startswith(prefix)]
    if len(matches) > 1:
        return ("ambiguous", prefix)
    if not matches:
        foreign = [data for run_id, data in (launches or {}).items() if run_id.startswith(prefix)]
        if len(foreign) == 1:  # a copied name of a run of another session (or platform) says why it does not count
            return _foreign_codex_problem(prefix, foreign[0])
        return ("unknown", prefix)
    data = dict(mine)[matches[0]]
    prepared = data.get("platform")
    if prepared in ("claude", "codex") and prepared != "codex":
        return ("platform", prefix, prepared, "codex")
    if generation is not None and data.get("session_generation") != generation:
        return ("stale", prefix)
    if matches[0] in assessed:
        return ("assessed", prefix)
    wrong, expected = [], []
    for field, stored, key in (("model", "model_id", model_key),
                               ("reasoning_effort", "effort", normalize_effort)):
        asked, reserved = fields.get(field), data.get(stored)
        if isinstance(reserved, str) and reserved.strip():
            expected.append("%s: %s" % (field, _shown(reserved.strip())))
            if (isinstance(asked, str) and asked.strip().isprintable()
                    and key(asked) and key(asked) != key(reserved)):
                wrong.append("%s %s" % (field, _shown(asked.strip())))
    if wrong:
        return ("asked", "This Codex spawn asks for %s, which differs from its reservation. Pass %s with task_name: %s."
                % (", ".join(wrong), ", ".join(expected), name), matches[0])
    raise _Allow

def _example_track_views(host, runs, scan):
    """The rung + revert views `_example` proves tiers against, or (None, None).

    `runs` are this session's Executor launches on `host` (the same list
    `executor_template` sees). When `scan` is None or damaged, no view is
    built (the fail-open example). Otherwise each tier the template can
    offer -- the ordinary tiers and `design` (QA09-A3-case2-design) --
    maps to the last transition/launch step `_scan` kept for that tier on
    this host across all sessions (current policy only; `design` keeps
    its step for the history view but is never offered in case 1), or
    None when the scan kept none, and to `(step, current_ids, history)`
    from the same rows, so a tier whose printed model id would revert
    its own track is left out. Views are built in case 2 as well as
    case 1: with no current ordinary run to print steps from, the
    template judges only the printed models against these views (never
    the rung for placeholder steps), exactly as status does. A tier
    whose only scanned rows are older-policy is unknown (its step is
    None, never fresh), because the guard cannot see retirement."""
    if scan is None or getattr(scan, "damaged", False):
        return None, None
    if host not in ("claude", "codex"):
        return None, None
    tracks = getattr(scan, "tracks", None) or {}
    histories = getattr(scan, "histories", None) or {}
    payloads_by_track = getattr(scan, "payloads", None) or {}
    if not isinstance(payloads_by_track, dict):
        payloads_by_track = {}
    if not isinstance(tracks, dict):
        tracks = {}
    if not isinstance(histories, dict):
        histories = {}
    steps_view = {}
    views = {}
    for tier in ("low", "medium", "high", "design"):
        payloads = payloads_by_track.get((host, tier)) or []
        if (host, tier) not in tracks:
            if isinstance(payloads, tuple) and len(payloads) == 2:
                # A hand-built scan carrying a (current ids, history) pair
                # where the payloads belong: the tier is unknown (no step was
                # kept for it), so leave it out rather than offer it fresh.
                steps_view[tier] = None
                views[tier] = None
                continue
            if not (payloads and isinstance(payloads[0], dict)):
                continue  # fresh tier: no row of this track was scanned
            # The scan kept this tier's rows (any policy -- its history is
            # `prepare`'s history) but no current-policy step for it: the
            # tier is unknown, so it is left out below, never offered as
            # fresh. The guard cannot see retirement.
            steps_view[tier] = None
            current_ids, history = _history_view(host, tier, payloads) or ({}, {})
            views[tier] = (None, current_ids, history)
            continue
        steps_view[tier] = tracks[(host, tier)]
        got = histories.get((host, tier)) if isinstance(histories, dict) else None
        if got is None:
            # A scan built by hand (or before payloads were kept): derive the
            # same view from its payloads when it carries them, else no view.
            if payloads and isinstance(payloads[0], dict):
                got = _history_view(host, tier, payloads)
            elif payloads and isinstance(payloads, tuple) and len(payloads) == 2:
                got = payloads
        views[tier] = (tracks[(host, tier)], {}, {}) if got is None else (tracks[(host, tier)], got[0], got[1])
    return steps_view, views


def _example(host, mine, scan=None):
    """The request.json for the prepare command, from this session's Executor launches on this host."""
    # One rule with the controller's status template (ladder.executor_template): prepare always adopts to
    # the current policy, so its Executor example cannot use models or indices from a Design run or an
    # older policy. The newest current ordinary run wins, offering only the tiers its printed models
    # and steps can prepare; otherwise the latest run's models are offered only for the tiers whose
    # full ladder they cover, so no ordinary tier is paired with design models. Case 1 additionally
    # proves each offered tier against its own track's current rung (r6exh/F-P1-1) and model
    # history (r6exh/F-C1a-1): when a scan is given, a tier whose last current-policy step is
    # unknown, older-policy only, or damaged is left out, as is a tier whose printed model id the
    # track already left, because `prepare` recomputes from -- and refuses a revert on -- that track.
    # Case 2 (no qualifying current ordinary run) proves the printed models the same way
    # (QA09-A3-case2-design), `design` included: the views are built either way and judged
    # through `ladder.accept`, never the rung for placeholder steps.
    runs = [data for _, data in mine if data.get("platform") == host and data.get("role") == "executor"]
    steps_view, views = _example_track_views(host, runs, scan)
    models, steps, tiers = executor_template(runs, host, POLICY_VERSION, steps_view, views)
    request = {"platform": host, "role": "executor", "tier": tiers, "models": models,
               "available_steps": steps if steps is not None else _PLACEHOLDER_STEPS}
    return json.dumps(request, separators=(",", ":"))


def _describe(data):
    """`executor low, model effort`: what a pending reservation holds."""
    head = " ".join(str(data[key]) for key in ("role", "tier") if isinstance(data.get(key), str) and data[key])
    tail = " ".join(str(data[key]) for key in ("model_id", "effort") if isinstance(data.get(key), str) and data[key])
    return ", ".join(part for part in (head, tail) if part)


_CONTROLLER_LINE = ("controller-error is no longer an escape: if the controller fails, run `{off}` for this session "
                    "or `{doctor}`")
_CONTROLLER_HELPER_LINE = ("controller-error is no longer an escape: if the controller fails, stop and report it to "
                           "your lead, who can run `{doctor}`")
_PROBLEMS = {
    "bare": "`optimax-run: unscored` needs a category: review or research.",
    "invalid": "The optimax-run value is not a run id or `unscored (<category>)`; the line must be exactly: "
               "optimax-run: <run_id>",
    "near": "No marker line found; the line must be exactly: optimax-run: <run_id> (alone on its line, outside code "
            "fences).",
    "oversize": "The brief is over 2 MiB and only its first 2 MiB is read: put the optimax-run line near the top of the "
                "brief (alone on its line, outside code fences).",
    "multiple": "Found more than one optimax-run marker: keep exactly one optimax-run line.",
    "label_run": "The task name label is wrong: after ox_<12 hex> only an optional _<label> of letters, digits, `_` or "
                 "`-`, up to 64 characters, may follow.",
    "label_unscored": "The task name label is wrong: after ox_unscored_review or ox_unscored_research only an "
                      "optional _<label> of letters, digits, `_` or `-`, 1 to 64 characters, may follow.",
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


def _problem_line(problem, host, ledger, base, nested):
    if problem is None:
        return None
    if problem[0] == "controller":
        doctor = base + " doctor"
        if nested:  # a helper never offers `off`: its lead does
            return _CONTROLLER_HELPER_LINE.format(doctor=doctor)
        return _CONTROLLER_LINE.format(off=base + " off", doctor=doctor)
    if problem[0] == "edit":
        return "This agent type can edit files: prepare it, or use a read-only agent type (%s)." % _READ_ONLY_TEXT
    if problem[0] == "asked":
        return problem[1]
    if problem[0] in _PROBLEMS:
        return _PROBLEMS[problem[0]]
    prepared = problem[2] if problem[0] == "platform" else ""
    return _STATE_TEXT[problem[0]].format(run=problem[1], ledger=ledger, prepared=prepared, host=host)


def _flag(name, value, windows, placeholder="<session>"):
    """`--name value`, or `--name=value` when the value starts with `-` (argparse would read it as another option)."""
    quoted = _quote(value, placeholder, windows)
    return "{}={}".format(name, quoted) if str(value).startswith("-") else "{} {}".format(name, quoted)


def _base_command(root, session, here, user, windows):
    return "python3 -I -B {} --root {} {} {}".format(
        _quote(os.path.join(here, "performance.py"), "<skill scripts dir>/performance.py", windows),
        _quote(root, "<project-root>", windows), _flag("--user", user, windows, "<user>"),
        _flag("--session", session, windows))


def _shown_root(holder, root):
    bound = holder.scan.bound
    try:
        return bound if bound and _activation().same_path(bound, root) else root  # e.g. a case-variant spelling
    except Exception:
        return root


def _stdin_lines(base, verb, request, windows):
    """A one-line JSON template, usable under the headless script permission rule."""
    if windows:
        # Unsafe Windows shell expansions in saved model names require a request file instead.
        # Same set as _quote (_WINDOWS_UNSAFE) except '"': list2cmdline escapes it for the --% line,
        # and every JSON request holds one. '!' (cmd.exe delayed expansion) included (AV6).
        if _WINDOWS_UNSAFE.search("".join(char for char in request if char != '"')):
            return ["Run {} status, fill in its JSON with a request file, or use a request file instead of "
                    "prepare_json_template.".format(base)]
        import subprocess
        argument = subprocess.list2cmdline([request])
        return ["PowerShell only; in other shells use a request file instead.",
                "{} {} --json --% {}".format(base, verb, argument)]
    argument = shlex.quote(request)
    return ["{} {} --json {}".format(base, verb, argument)]


# Path placeholders _quote substitutes on Windows when a path cannot be safely quoted (see _base_command);
# generic template placeholders such as <family> or <run_id> are not in this set.
_PATH_PLACEHOLDER_NOTE = "A path could not be safely quoted for this shell; use the actual paths in your command."
_PATH_PLACEHOLDERS = ("<project-root>", "<skill scripts dir>/performance.py", "<skill scripts dir>/receipt.py",
                      "<user>", "<session>")

_CODEX_ESCAPE_POINTER = "Read-only review and research helpers are documented in the optimax skill"


def _finish(host, lines, windows=None):
    """The deny text. On Codex it never ends in a period, which a copied last line would carry into a name.

    A Windows command carrying a path placeholder (``<project-root>`` and kin, from ``_quote``) stays
    verbatim with one substitution note after the Codex period strip, so the note itself never leaves
    Codex text ending in a period."""
    text = "\n".join(lines)
    if host == "codex":
        text = text.rstrip(".")
    if windows and any(placeholder in text for placeholder in _PATH_PLACEHOLDERS):
        note = _PATH_PLACEHOLDER_NOTE.rstrip(".") if host == "codex" else _PATH_PLACEHOLDER_NOTE
        text = text + "\n" + note if text else note
    return text


def _deny_reason(root, session, here, host, on, judged, windows=None, nested=False):
    windows = os.name == "nt" if windows is None else windows
    primary, (problem, mine, pending) = on[0], judged[0]
    session = primary.session or session
    ledger = os.path.basename(primary.path)
    base = _base_command(_shown_root(primary, root), session, here, _ledger_user(primary), windows)
    off = "Stop the guard for this session: {} off".format(base)
    lines = [_FIRST_LINE]
    if primary.scan.damaged and nested:
        where = " (first bad line: %d)" % primary.scan.bad_line if primary.scan.bad_line else ""
        lines += ["The ledger model-perf/{} has a damaged row{}, so the Optimax controller commands fail.".format(
                      ledger, where),
                  "You are a helper: do not repair or stop the guard yourself. Stop and report this to your lead (the "
                  "root session), who can run `doctor` and fix the ledger."]
        return _finish(host, lines + _other_ledgers(on), windows)
    if primary.scan.damaged:
        where = " (first bad line: %d)" % primary.scan.bad_line if primary.scan.bad_line else ""
        lines += ["The ledger model-perf/{} has a damaged row{}, so the Optimax controller commands fail.".format(
                      ledger, where),
                  "{} doctor".format(base), "{} off".format(base),
                  "`doctor` is read-only and shows the first bad row and the fix; `off` stops the guard for this "
                  "session. If `off` fails too, run `doctor --repair` (it saves a copy of the ledger first), then "
                  "`off` again. Tell the user the ledger needs repair."]
        return _finish(host, lines + _other_ledgers(on), windows)
    problem_line = _problem_line(problem, host, ledger, base, nested)
    kind = problem[0] if problem else None
    if problem_line:
        lines.append(problem_line)
    if kind == "controller":
        return _finish(host, lines + _other_ledgers(on), windows)
    escape = (_CODEX_ESCAPE_POINTER if host == "codex" else
              "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
              "claude-code-guide or web-fetch), use instead: optimax-run: unscored (review|research)")
    tail = _other_ledgers(on) + ([] if nested else [off])
    if kind == "asked":
        if host == "claude":
            lines += ["Keep this marker alone on its line:", "optimax-run: " + problem[2]]
        return _finish(host, lines + tail, windows)
    if host == "claude" and kind in ("near", "oversize", "invalid", "multiple", "unknown"):
        prepared = [run_id for run_id, data in _pending(primary) if data.get("platform") != "codex"]
        if kind == "multiple":
            prepared = [run_id for run_id in prepared if run_id in problem[1]] or prepared
        if prepared:
            lines.append("Use your prepared reservation: put this line alone, above any code fence:")
            lines += ["optimax-run: " + run_id for run_id in prepared[:_PENDING_SHOWN]]
            return _finish(host, lines + [escape] + tail, windows)
    if host == "codex" and kind in (None, "label_run", "unknown"):
        usable = [(run_id, data) for run_id, data in pending
                  if sum(other.startswith(run_id[:12]) for other, _ in mine) == 1]
        if kind == "label_run":
            usable = [item for item in usable if item[0].startswith(problem[1])] or usable
        if usable:
            if not problem_line:
                lines.append("No usable task_name was supplied for this Codex spawn.")
            for index, (run_id, data) in enumerate(usable[:_PENDING_SHOWN]):
                lines.append("{} ox_{} (pending: {}).".format(
                    "Name this task" if index == 0 else "Or", run_id[:12], _describe(data)))
            if len(usable) > _PENDING_SHOWN:
                lines.append("({} more pending; `status` lists every pending run's task_name_marker.)".format(
                    len(usable) - _PENDING_SHOWN))
            return _finish(host, lines + [escape] + tail, windows)
    if nested:
        lines.append("You are a helper inside an Optimax session. Use the `optimax-run:` line (Codex: task name) your "
                     "lead gave you for this sub-helper, or prepare one:")
        lines += _stdin_lines(base, "prepare", _example(host, mine, primary.scan), windows)
        if host == "codex":
            lines.append("Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare output).")
        lines.append("If you cannot run it, stop and report that to your lead.")
        lines.append(_CODEX_ESCAPE_POINTER if host == "codex" else
                     "Read-only research: use optimax-run: unscored (review|research) with a "
                     "read-only agent type.")
        return _finish(host, lines + _other_ledgers(on), windows)
    lines += _stdin_lines(base, "prepare", _example(host, mine, primary.scan), windows)
    if host == "codex":
        lines.append("Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare output); "
                     "Codex hides the brief from hooks.")
    else:
        lines += ["Then put the run_id from its output on its own line in the brief, exactly:", "optimax-run: <run_id>"]
    lines.append('For an advisor run use "role":"advisor" and omit "tier".')
    return _finish(host, lines + [escape] + tail, windows)


def _followup_reason(root, session, here, host, holder, mine, hit, windows=None, abandoned=False):
    """Deny text for a message to a finished helper: start a new prepared dispatch instead."""
    windows = os.name == "nt" if windows is None else windows
    helper, run_id = hit
    base = _base_command(_shown_root(holder, root), holder.session or session, here, _ledger_user(holder), windows)
    state = ("Helper {} run {} was abandoned and is closed." if abandoned else
             "Helper {} finished run {} and it is assessed.")
    lines = [_FIRST_LINE, state.format(helper, run_id) + " New or fix work is a new prepared dispatch:"]
    lines += _stdin_lines(base, "prepare", _example(host, mine, holder.scan), windows)
    lines.append("Give the new helper the files and the previous report. If the user asked for the same helper, tell "
                 "them Optimax scores each piece of work separately.")
    return _finish(host, lines, windows)


def _unset_reason(root, state, session, here, host, windows=None, *, stop=False):
    """Deny text for a session that was never activated under a standing default that is ON."""
    windows = os.name == "nt" if windows is None else windows
    base = _base_command(root, session, here, state["user_id"], windows)
    # A Codex hook's OPTIMAX_DEFAULT is not in the agent's shell, which refuses `--source auto:env`: omit the source there
    # (the same remedy the SessionStart hook prints).
    choices = ("claude", "codex") if stop and host not in ("claude", "codex") else (host,)
    lines = [_STOP_FIRST_LINE if stop else _FIRST_LINE, _UNSET_LINE]
    if len(choices) > 1:
        lines.append("Choose only the activation command for your host.")
    if "codex" in choices and state["source"] == "auto:env":
        lines.append("The Codex hook and agent shell can see different environments, so the Codex on command "
                     "is printed without --source for the environment-only default.")
    for platform in choices:
        source = "" if platform == "codex" and state["source"] == "auto:env" else " --source " + str(state["source"])
        lines.append("{} on{} --platform {}".format(base, source, platform))
    lines.append(base + " off")
    return _stop_commands(lines, windows) if stop else _finish(host, lines, windows)


def _other_ledgers(on):
    if len(on) < 2:
        return []
    others = ", ".join(os.path.basename(holder.path) for holder in on[1:])
    return ["Session also recorded in {}; this stop is from {}.".format(others, os.path.basename(on[0].path))]


def _background_running(tasks):
    """True when the Stop payload lists a background subagent that has not finished (unknown states count as running)."""
    if not isinstance(tasks, list):
        return False
    for task in tasks:
        if (isinstance(task, dict) and isinstance(task.get("type"), str) and task["type"].strip().casefold() == "subagent"):
            status = task.get("status")
            if not isinstance(status, str) or status.strip().casefold() not in _TERMINAL_STATUS:
                return True
    return False


def _under(path, directory):
    """True when the absolute `path` lies inside the absolute `directory`, as activation._under compares them."""
    try:
        return bool(_activation()._under(path, directory))
    except Exception:
        return False


def _stop_host(payload, env=None):
    """claude or codex, by the one rule the SessionStart and prompt hooks use (activation._hook_host): a transcript under
    $CODEX_HOME or $CLAUDE_CONFIG_DIR (the deeper directory wins), else one with a `.codex` or `.claude` directory in its
    path, else a null `transcript_path` or a `turn_id` for Codex. Only a payload that rule cannot place falls back to the
    Claude-only keys `prompt_id` and `scratchpad_dir`, and then to the placeholder `<claude|codex>`."""
    path = payload.get("transcript_path")
    if isinstance(path, str) and not os.path.isabs(path):
        if "/.codex/" in path or "\\.codex\\" in path:  # a Windows-style path read on another system
            return "codex"
        if "/.claude/" in path or "\\.claude\\" in path:
            return "claude"
    try:
        host = _activation()._hook_host(payload, {} if env is None else env)
    except Exception:
        host = None
    if host:
        return host
    if "prompt_id" in payload or "scratchpad_dir" in payload:
        return "claude"
    return "<claude|codex>"


def _pending(holder):
    """This session's prepared runs of the current generation that are not assessed (and have a safe id)."""
    scan, generation = holder.scan, holder.generation
    return [(run_id, data) for run_id, data in scan.launches.items()
            if data.get("session") == holder.session and run_id not in scan.assessed and _RUN_ID.fullmatch(run_id)
            and (generation is None or data.get("session_generation") == generation)]


def _iso39(text):
    """`text` in the shape Python 3.9's datetime.fromisoformat accepts: a trailing Z is +00:00 and a fraction has 6 digits
    (receipt._parse_time and ladder.parse_timestamp read the same stamps on every supported Python)."""
    text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    return re.sub(r"(?<=\d\.)(\d+)", lambda found: found.group(1)[:6].ljust(6, "0"), text, count=1)


def _receipt_since(stamp):
    """Begin a Codex receipt lookup one day before the run's launch, to cover UTC and local date buckets."""
    try:
        launched = datetime.datetime.fromisoformat(_iso39(stamp))
        if launched.tzinfo is not None:
            return launched.astimezone(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(days=1)
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    return None


def _since_flag(stamp):
    since = _receipt_since(stamp)
    return " --since " + since.strftime("%Y-%m-%dT%H:%M:%SZ") if since is not None else ""


def _codex_rollouts(root, dates, deadline):
    """Scan only the supplied date buckets, without following symlink directories. A spent budget leaves no unique match."""
    listed = 0
    for day in dates:
        folder = os.path.join(root, "%04d" % day.year, "%02d" % day.month, "%02d" % day.day)
        if time.monotonic() >= deadline:
            raise _Allow
        if os.path.realpath(folder) != folder:
            continue
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    listed += 1
                    if listed > _LISTING_LIMIT or time.monotonic() >= deadline:
                        raise _Allow
                    if entry.name.startswith("rollout-") and entry.name.endswith(".jsonl"):
                        yield entry.path
        except FileNotFoundError:
            continue
        except OSError:
            raise _Allow from None


def _rollout_meta(line):
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if isinstance(entry, dict) and entry.get("type") == "session_meta" and isinstance(entry.get("payload"), dict):
        return entry["payload"]
    return None


def _read_rollout_meta(path):
    first = _read_head(path, _META_BYTES + 1, first_line=True).partition(b"\n")[0]
    return _rollout_meta(first) if len(first) <= _META_BYTES else None


def _codex_sessions_root(env):
    base = os.path.expanduser(env.get("CODEX_HOME") or "~/.codex")
    return os.path.realpath(os.path.join(base, "sessions"))


def _codex_stop_parents(session, since_by_token, env, deadline):
    """The direct parent for each run token with one matching rollout of this session, within the launch window."""
    if not since_by_token:
        return {}
    from receipt import ReceiptError, _codex_spawn, _codex_started_before

    dates = set()
    for since in since_by_token.values():
        try:
            start = min(since.date(), since.astimezone().date())
        except (ValueError, OverflowError):
            start = since.date()
        dates.update(start + datetime.timedelta(days=offset)
                     for offset in range(min(_ROLLOUT_DAYS, (datetime.date.max - start).days + 1)))
    root = _codex_sessions_root(env)
    matches = {}
    try:
        for path in _codex_rollouts(root, sorted(dates), deadline):
            try:
                meta = _read_rollout_meta(path)
            except _Allow:
                continue
            if not meta:
                continue
            parents, paths = _codex_spawn(meta)
            if session not in parents and meta.get("session_id") != session:
                continue
            if not parents:
                continue
            for name in paths:
                marker = _TASK_TOKEN.fullmatch(name.rsplit("/", 1)[-1])
                token = marker.group(1) if marker else None
                if token not in since_by_token:
                    continue
                parent = next(iter(parents)) if len(parents) == 1 else None
                try:
                    if _codex_started_before(path, meta, since_by_token[token]):
                        continue
                except ReceiptError:
                    parent = None
                if not _session_ok(meta.get("id")) or not _session_ok(parent):
                    parent = None
                matches.setdefault(token, {})[path] = parent
    except _Allow:
        return {}
    if time.monotonic() >= deadline:
        return {}
    return {token: parent for token, found in matches.items() if len(found) == 1
            for parent in found.values() if parent is not None}


def _stop_reason(root, session, here, holder, pending, host, windows=None, env=None):
    windows = os.name == "nt" if windows is None else windows
    base = _base_command(_shown_root(holder, root), holder.session or session, here, _ledger_user(holder), windows)
    receipt_script = _quote(os.path.join(here, "receipt.py"), "<skill scripts dir>/receipt.py", windows)
    shown = pending[:_PENDING_SHOWN]
    count = len(pending)
    lines = [_STOP_FIRST_LINE, "{} helper run{} of this session {} prepared but not assessed:".format(
        count, "" if count == 1 else "s", "is" if count == 1 else "are")]
    for run_id, data in shown:
        lines.append("run {} ({})".format(run_id, _describe(data)))
    if count > len(shown):
        lines.append("({} more not shown.)".format(count - len(shown)))
    session_id = holder.session or session
    commands = []
    platforms = {run_id: data.get("platform") if data.get("platform") in ("claude", "codex") else host
                 for run_id, data in shown}
    stamps = {run_id[:12]: holder.scan.launched.get(run_id) for run_id, platform in platforms.items()
              if platform == "codex"}
    since_by_token = {token: _receipt_since(stamp) for token, stamp in stamps.items()}
    deadline = time.monotonic() + _ROLLOUT_SECONDS

    def expired():
        return time.monotonic() >= deadline

    parents = _codex_stop_parents(session_id, {token: since for token, since in since_by_token.items()
                                             if since is not None}, os.environ if env is None else env, deadline)
    for run_id, platform in platforms.items():
        if platform == "codex":
            token = run_id[:12]
            command = "python3 -I -B {} codex {} --task-name /root/ox_{}{}".format(
                receipt_script, _flag("--parent-thread", parents.get(token, session_id), windows), token,
                _since_flag(stamps[token]))
        else:
            command = "python3 -I -B {} claude {} {}".format(
                receipt_script, _flag("--session-id", session_id, windows), _flag("--run-id", run_id, windows))
        if command not in commands:
            commands.append(command)
    codex = any(" codex --parent-thread" in command for command in commands)
    lines.append("For a finished helper, get its receipt and build one `assess --json` command with run_id, "
                 "score (0-5), verified decision, effective_model_id, effective_effort and execution_id. "
                 "See assess_json_template in status.")
    if stamps.keys() - parents.keys():
        lines.append("Where the direct parent could not be verified, the session ID assumes a direct child. "
                     "For a nested helper, use the direct parent's thread ID as --parent-thread before ruling out a receipt.")
    lines += commands + [base + " status"]
    lines.append("No recoverable receipt for a finished helper? Report requested-only attribution; never invent "
                 "assess fields. For any run that won't be scored, including when the user declines scoring, use "
                 "abandon. It closes bookkeeping and does not cancel a live helper.")
    flags = " or ".join(flag for platform, flag in (("claude", "--agent-id"), ("codex", "--task-name"))
                        if any(" " + platform + " " in command for command in commands))
    lines.append("Pass known ID ({}). --no-helper-id if unknown: Claude has no agent ID to block by; "
                 "a Codex token message can still be denied.".format(flags))
    from receipt import ReceiptError, claude_agents_for_run
    for run_id, _ in shown:
        target = ""
        if platforms[run_id] != "codex":
            try:
                matches = claude_agents_for_run(run_id, session_id, expired=expired) if not expired() else []
            except (ReceiptError, OSError):
                matches = []
            target = (" " + _flag("--agent-id", matches[0], windows) if len(matches) == 1
                      else " --no-helper-id")
        argument = "-- " + run_id if run_id.startswith("-") else run_id
        lines.append("{}{} abandon {}".format(base, target, argument))
    # Claude lists its running subagents in the Stop payload, so a stop with one running never gets here; Codex does
    # not, so a Codex helper that is still running is told to wait for itself.
    lines.append("If a helper is still running, wait for it to finish before scoring." if codex else
                 "If a helper is still running, say so and stop again.")
    return _stop_commands(lines, windows)


def _stop_commands(lines, windows):
    """Stop text within _STOP_LIMIT characters, whole lines only.

    A Windows command carrying a path placeholder (``<project-root>`` and kin, from ``_quote``) stays
    verbatim with one substitution note: dropping it would leave "Run this" or "use abandon" with no
    command to run. Then, while the text is over the limit, drop whole lines and say how many lines were
    left out. The heading, the count line, the assess guidance and the closing line stay: dropping stops at
    the last run's lines backwards (its abandon line, its receipt line and its ``run ...`` line together),
    then other commands backwards, then other prose. A text still over the limit with nothing left to drop
    is left as it is: no line is ever cut."""
    has_placeholder = bool(windows) and any(placeholder in line for line in lines for placeholder in _PATH_PLACEHOLDERS)

    def _note(count):
        return "({} line{} left out to fit the Stop message; run status for the full list.)".format(
            count, "" if count == 1 else "s")

    kept = list(lines)
    omitted = 0

    def _total(candidate, drops):
        # Reserve room for the placeholder substitution note whenever a placeholder can
        # survive, so trimming never leaves a bare placeholder just under the limit.
        reserve = len(_PATH_PLACEHOLDER_NOTE) + 1 if has_placeholder else 0
        return len("\n".join(candidate)) + (len(_note(drops + 1)) + 1 if drops else 0) + reserve

    def _drop(indexes):
        nonlocal omitted
        for index in sorted(indexes, reverse=True):
            del kept[index]
            omitted += 1

    # The heading (index 0), the count line (index 1), the assess guidance and the
    # Claude-vs-Codex distinction stay until every command line is gone; the closing
    # line (last) is never dropped in the command/prose passes below.
    def _protected(line):
        return ("assess_json_template" in line or "Claude has no agent ID to block by" in line
                or "a Codex token message can still be denied" in line or " helper run" in line)

    def _run_groups():
        groups = []
        for index, line in enumerate(kept):
            if " abandon " in line:
                run_id = line.rsplit(" ", 1)[-1]
                if run_id.startswith("--"):
                    run_id = line.rsplit(" ", 2)[-2] if " -- " in line else run_id
                group = [index]
                for other, text in enumerate(kept):
                    if text.startswith("run " + run_id + " ("):
                        group.append(other)
                    elif other < index and text.startswith("python3 ") and run_id in text:
                        group.append(other)
                    elif ("codex" in text and run_id[:12] in text and "--task-name" in text):
                        group.append(other)
                if len(group) > 1:
                    groups.append(sorted(set(group)))
        return groups

    while _total(kept, omitted) > _STOP_LIMIT:
        more = [index for index, line in enumerate(kept)
                if index > 1 and line.startswith("(") and " more not shown." in line]
        if more:
            _drop(more)
            continue
        warning = [index for index, line in enumerate(kept)
                   if index > 1 and line.startswith("Where the direct parent could not be verified")]
        if warning:
            _drop(warning)
            continue
        groups = _run_groups()
        if groups:
            _drop(groups[-1])
            continue
        commands = [index for index, line in enumerate(kept)
                    if index > 1 and index < len(kept) - 1 and line.startswith("python3 ")]
        if commands:
            _drop(commands[-1:])
            continue
        prose = [index for index, line in enumerate(kept)
                 if 1 < index < len(kept) - 1 and not _protected(line)]
        if prose:
            _drop(prose[-1:])
            continue
        break
    if omitted:
        kept.insert(2 if len(kept) > 2 else 1, _note(omitted))
    while len("\n".join(kept)) + len(_PATH_PLACEHOLDER_NOTE) + 1 > _STOP_LIMIT and has_placeholder:
        # The placeholder note is budgeted: if it does not fit, shed a command or prose line (never the
        # heading, the count line or the closing line) so the note itself can stay.
        commands = [index for index, line in enumerate(kept)
                    if index > 0 and index < len(kept) - 1 and line.startswith("python3 ")]
        if commands:
            del kept[commands[-1]]
            omitted += 1
            continue
        prose = [index for index, line in enumerate(kept)
                 if 0 < index < len(kept) - 1 and "left out to fit" not in line]
        if prose:
            del kept[prose[-1]]
            omitted += 1
            continue
        break
    if omitted:
        # _stop_commands sheds lines in two passes; keep the inserted omitted-lines note accurate.
        kept = [_note(omitted) if "left out to fit" in line else line for line in kept]
    text = "\n".join(kept)
    # The note belongs only to a placeholder that survived trimming; if every placeholder
    # line was shed, there is nothing for it to explain.
    survives = bool(windows) and any(placeholder in line for line in kept for placeholder in _PATH_PLACEHOLDERS)
    if survives and len(text) + len(_PATH_PLACEHOLDER_NOTE) + 1 <= _STOP_LIMIT:
        text = text + "\n" + _PATH_PLACEHOLDER_NOTE if text else _PATH_PLACEHOLDER_NOTE
    return text


def _read_head(path, limit, first_line=False):
    """The first `limit` bytes of a regular file that is not a symbolic link (up to the first line end when `first_line`
    is set); _Allow on any doubt."""
    if not isinstance(path, str) or not path or "\x00" in path or not os.path.isabs(path):
        raise _Allow
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise _Allow
        descriptor = os.open(path, flags)
    except (OSError, ValueError):
        raise _Allow from None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise _Allow
        chunks, total = [], 0
        while total < limit:
            chunk = os.read(descriptor, min(65536, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if first_line and b"\n" in chunk:
                break
    except OSError:
        raise _Allow from None
    finally:
        os.close(descriptor)
    return b"".join(chunks)


def _content_text(content):
    """The text of a message `content`: a string, or the text blocks of a list joined by newlines; else None."""
    if isinstance(content, str):
        return content or None
    if isinstance(content, list):
        texts = [item["text"] for item in content
                 if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"]]
        return "\n".join(texts) or None
    return None


def _user_text_message(payload):
    """The text of a Codex user `message` item that holds the user's own prompt, else None. 0.173.0 tags each message
    with `content_item_kinds`: only `user.text` is the prompt (the AGENTS.md and environment message is not). Older
    logs have no kinds, so the leading context blocks are skipped by their shape."""
    text = _content_text(payload.get("content"))
    if text is None:
        return None
    extra = payload.get("internal_chat_message_metadata_passthrough")
    kinds = extra.get("content_item_kinds") if isinstance(extra, dict) else None
    if isinstance(kinds, list):
        return text if "user.text" in kinds else None
    return None if _CONTEXT_BLOCK.match(text) else text


def _entry_prompt(entry, inherited=False):
    """The user text of one transcript line, or None. Claude: a `user` line (not a meta one). Codex rollout: a user
    `message` item, a completed `UserMessage` item or a `user_message` event, never the environment and instruction
    blocks it starts with. A line a Codex child copied from its parent (`inherited_user_message`) counts only when
    `inherited` asks for the parent's prompt."""
    if not isinstance(entry, dict):
        return None
    kind, payload = entry.get("type"), entry.get("payload")
    if not inherited:
        metadata = entry.get("metadata")
        if isinstance(metadata, dict) and metadata.get("inherited_user_message") is True:
            return None
    if kind == "user" and entry.get("isMeta") is not True:
        message = entry.get("message")
        if isinstance(message, dict) and message.get("role", "user") == "user":
            return _content_text(message.get("content"))
    elif kind == "response_item" and isinstance(payload, dict):
        if payload.get("type") == "message" and payload.get("role") == "user":
            return _user_text_message(payload)
    elif kind == "event_msg" and isinstance(payload, dict):
        if payload.get("type") == "user_message":
            return payload["message"] if isinstance(payload.get("message"), str) and payload["message"] else None
        item = payload.get("item")
        if payload.get("type") == "item_completed" and isinstance(item, dict) and item.get("type") == "UserMessage":
            text = _content_text(item.get("content"))
            return None if text is None or _CONTEXT_BLOCK.match(text) else text
    return None


def _first_prompt(head, inherited=False):
    """The first user prompt in the first bytes of a transcript (JSON lines), or None when there is none to be read."""
    lines = head.split(b"\n")
    if len(head) >= _HEAD_BYTES:
        lines.pop()  # the last line is probably cut
    for raw in lines[:_HEAD_LINES]:
        try:
            text = _entry_prompt(json.loads(raw), inherited)
        except (ValueError, RecursionError):
            continue
        if text is not None:
            return text
    return None


def _subagent_task(payload):
    """The leaf task name in a Codex child's session_meta, "" if unnamed, or None if this is not a child."""
    if payload is None:
        return None
    source = payload.get("source")
    subagent = source.get("subagent") if isinstance(source, dict) else None
    if payload.get("thread_source") != "subagent" and subagent is None:
        return None
    spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
    for holder in (payload, spawn):
        path = holder.get("agent_path") if isinstance(holder, dict) else None
        if isinstance(path, str) and path.strip("/"):
            return path.rstrip("/").rsplit("/", 1)[-1]
    return ""


def _relative_to(path, root):
    """`os.path.relpath(path, root)`, where `root` may be another spelling (letter case) of an ancestor of `path`."""
    same = _activation().same_path
    ancestor = path
    while True:
        if same(ancestor, root):
            return os.path.relpath(path, ancestor)
        parent = os.path.dirname(ancestor)
        if parent == ancestor:
            return os.path.relpath(path, root)
        ancestor = parent


def _parent_rollout(path, thread, env, deadline):
    """Find a unique parent by thread ID, not by task name or by a path taken from transcript content."""
    root = _codex_sessions_root(env)
    try:
        relative = _relative_to(os.path.realpath(path), root)
    except ValueError:  # a custom Windows Codex home may live on a different drive
        return None
    match = re.fullmatch(r"(\d{4})/(\d{2})/(\d{2})/rollout-[^/]+\.jsonl", relative.replace(os.sep, "/"))
    if not match:
        return None
    try:
        day = datetime.date(*(int(value) for value in match.groups()))
        dates = [day - datetime.timedelta(days=offset) for offset in range(_ROLLOUT_DAYS)]
    except (ValueError, OverflowError):
        return None
    found = None
    for candidate in _codex_rollouts(root, dates, deadline):
        if not candidate.endswith("-" + thread + ".jsonl"):
            continue
        meta = _read_rollout_meta(candidate)
        if not meta or meta.get("id") != thread:
            continue
        if found is not None:
            return None
        found = candidate
    return found


def _review_transcript(path, env, host):
    """Recognise a review by its prompt or task name, including inherited review status on Codex."""
    visited = set()
    deadline = time.monotonic() + _ROLLOUT_SECONDS
    for depth in range(_REVIEW_ANCESTORS + 1):
        data = _read_head(path, _META_BYTES + _HEAD_BYTES)
        first, _, rest = data.partition(b"\n")
        if len(first) > _META_BYTES and _SESSION_META.search(first[:1024]):
            raise _Allow  # a Codex session_meta line is bounded at 1 MiB; a longer one is doubt
        meta = _rollout_meta(first) if len(first) <= _META_BYTES else None
        task = _subagent_task(meta)
        if task is None or host == "claude":
            return _is_review_prompt(_first_prompt(data[:_HEAD_BYTES]) or "", host)
        unscored = _TASK_UNSCORED.fullmatch(task)
        if unscored and unscored.group(1) == "review":
            return True
        if _is_review_prompt(_first_prompt(rest[:_HEAD_BYTES], inherited=True) or "", "codex"):
            return True
        # A fresh-context child has no copied parent prompt. Follow its direct parent only on local Codex rollouts.
        if depth == _REVIEW_ANCESTORS or time.monotonic() >= deadline:
            break
        from receipt import _codex_spawn

        parents, _ = _codex_spawn(meta)
        parent = next(iter(parents)) if len(parents) == 1 else None
        if not _session_ok(parent) or parent in visited or parent == meta.get("id"):
            break
        visited.add(parent)
        path = _parent_rollout(path, parent, env, deadline)
        if path is None:
            break
    return False


def _review_child(payload, env):
    """True when the payload's transcript is the log of a spawned Codex child whose task name is a review one
    (`ox_unscored_review[_label]`): its own prompt carries no marker, so the task name is the review marker there."""
    if _stop_host(payload, env) == "claude":
        return False
    try:
        first = _read_head(payload.get("transcript_path"), _META_BYTES + 1, first_line=True).partition(b"\n")[0]
    except _Allow:
        return False
    if len(first) > _META_BYTES:
        return False
    task = _subagent_task(_rollout_meta(first))
    unscored = _TASK_UNSCORED.fullmatch(task) if task else None
    return bool(unscored) and unscored.group(1) == "review"


def _prompt_transcript(payload, env=None):
    """The transcript that holds the first prompt of whoever is calling the tool.

    Claude: a subagent's PreToolUse names its parent's transcript, so its own is `<transcript minus .jsonl>/subagents/
    agent-<agent_id>.jsonl`. Codex: the payload's own transcript path. _Allow when it cannot be named."""
    path, agent = payload.get("transcript_path"), payload.get("agent_id")
    if _stop_host(payload, env) != "codex" and isinstance(agent, str) and agent.strip():
        if not _AGENT_ID.fullmatch(agent) or not isinstance(path, str) or not path.endswith(".jsonl"):
            raise _Allow
        return os.path.join(path[:-len(".jsonl")], "subagents", "agent-%s.jsonl" % agent)
    return path


def _stack_tool(payload):
    """`agentmemory` for any tool of that MCP server, `leanctx` for a LeanCTX call whose `mode` is a compressed view
    (map or signatures), else None. MCP tools are named mcp__<server>__<tool> on both hosts."""
    name = payload.get("tool_name")
    if not isinstance(name, str) or not name.startswith("mcp__"):
        return None
    server = re.sub(r"[^a-z0-9]", "", name[len("mcp__"):].partition("__")[0].lower())
    if "agentmemory" in server:
        return "agentmemory"
    if "leanctx" in server:
        fields = payload.get("tool_input")
        mode = fields.get("mode") if isinstance(fields, dict) else None
        if isinstance(mode, str) and mode.strip().casefold() in _COMPRESSED_MODES:
            return "leanctx"
    return None


_STACK_TOOL_TEXT = {
    "agentmemory": "agentmemory is off in a review, so every pass stays independent of remembered state. Do not call it: "
                   "use Graphify (the graph in your optimax-stack line) for callers and seams, and LeanCTX exact reads "
                   "for source.",
    "leanctx": "A compressed LeanCTX view (mode map or signatures) is not source for a review. Read the exact lines "
               "instead: mode full, or an anchored line range.",
}


def _decide_stack_tool(payload, env, kind):
    """The deny reason for an agentmemory call, or a LeanCTX compressed view, made inside a review; raises _Allow.

    The review is recognised by its marker in the first prompt of the session (or of the subagent): the transcript the
    payload names is read, bounded, and any doubt allows."""
    if not _review_transcript(_prompt_transcript(payload, env), env, _stop_host(payload, env)):
        raise _Allow
    return "\n".join((_FIRST_LINE, _STACK_TOOL_TEXT[kind]))


def _decide_prompt(payload, env):
    """The block reason for a UserPromptSubmit that carries the review marker without a valid stack line.

    A reviewer that is a separate session (a headless run, a project thread) gets no Agent dispatch to check, so its own
    first prompt is checked; so is every prompt of a Codex review child (its task name is the marker, as the brief is
    hidden at dispatch). The review marker is the scope: the session's ledger state and the project's standing
    default do not matter. Only OPTIMAX_GUARD=0 turns it off. Raises _Allow."""
    _guard_off(env)
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "UserPromptSubmit":
        raise _Allow
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise _Allow
    if not (_is_review_prompt(prompt, _stop_host(payload, env)) or _review_child(payload, env)):
        raise _Allow
    denial = _review_stack_denial({"prompt": prompt}, env, _activation(), _PROMPT_FIRST_LINE)
    if not denial:
        raise _Allow
    return denial


def _decide_stop(payload, env):
    """The Stop reason for a payload that should be blocked once; raises _Allow to let the stop happen."""
    _switched_off(env)
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "Stop":
        raise _Allow
    if payload.get("stop_hook_active") or _is_nested(payload) or _background_running(payload.get("background_tasks")):
        raise _Allow
    request = _request(payload, env)
    root, on, roots, seen = _survey(request, env)
    host = _stop_host(payload, env)
    if not on:
        if seen or request.inherited:
            raise _Allow
        root, state = _unset_default(roots, env, request.activation)
        return _unset_reason(root, state, request.session, request.here, host, stop=True)
    for holder in on:
        if holder.scan.damaged:
            continue
        pending = _pending(holder)
        if pending:
            return _stop_reason(root, request.session, request.here, holder, pending, host, env=env)
    raise _Allow


def _output(payload, env):
    """The hook's JSON output, or raises _Allow: a Stop block, or a PreToolUse deny."""
    event = payload.get("hook_event_name") if isinstance(payload, dict) else None
    if event == "Stop":
        return {"decision": "block", "reason": _decide_stop(payload, env)}
    if event == "UserPromptSubmit":
        return {"decision": "block", "reason": _decide_prompt(payload, env)}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": _decide(payload, env)}}


_EVENT_KEY = re.compile(rb'"hook_event_name"\s*:\s*"(PreToolUse|UserPromptSubmit|Stop)"')


def _overflow_event(head):
    """The one hook event an over-cap payload names (a bounded scan of the bytes read), or None when it is unclear.

    A key quoted inside a JSON string is escaped there (`\\"`), so it does not match; two different events is unclear."""
    found = set(match.group(1) for match in _EVENT_KEY.finditer(head))
    return next(iter(found)).decode("ascii") if len(found) == 1 else None


def _overflow_output(env, head=b""):
    """The block for a payload over the stdin cap, in the shape of its event, or raises _Allow when OPTIMAX_GUARD is off.

    UserPromptSubmit and Stop block with `decision: block`; PreToolUse denies. When the event is unclear, the output
    carries both shapes: each host reads its own event's fields (calculator.md: the review-prompt and Stop hooks block
    with top-level `decision: block`; the dispatch guard denies through `hookSpecificOutput`)."""
    _guard_off(env)  # only OPTIMAX_GUARD: an unparsed payload cannot be checked for the autoactivate kill switch
    reason = (_FIRST_LINE + "\nThis hook input is over the guard's 25 MiB limit, so it cannot be checked. Shorten it: "
              "point at a file path instead of inlining the content, then retry.")
    event = _overflow_event(head)
    output = {}
    if event != "PreToolUse":
        output.update({"decision": "block", "reason": reason})
    if event in (None, "PreToolUse"):
        output["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": reason}
    return output


def main():
    try:
        try:
            output = _output(_read_stdin(), os.environ)
        except _Overflow as overflow:
            output = _overflow_output(os.environ, overflow.head)
    except BaseException:  # fail open on every doubt, including _Allow
        return 0
    try:
        sys.stdout.write(json.dumps(output) + "\n")
        sys.stdout.flush()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
