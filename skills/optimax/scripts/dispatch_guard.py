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
More than one distinct marker line denies. The escape is `optimax-run: unscored (review)`;
`unscored (research)` and `unscored (native)` are allowed only when `subagent_type` is a read-only type
(Explore, Plan, claude-code-guide, web-fetch, and the Optimax reviewer, reviewer-haiku and advisor agents, bare or
`optimax:`-prefixed), so an edit-capable helper cannot be labeled as research. Any unscored call on an Optimax role
agent must carry `model` and `effort`, with the Haiku pairing (the advisor is exempt), or it would inherit the parent's
settings (0.7.7 F1-4).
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
so a spawn without a usable name is denied and the text names the task name to use for each pending run. The deny
text never names the escape on Codex. A reservation of the other platform never satisfies a spawn, and a copied
token says whose run it names: `prepared for claude, not codex`, or `belongs to another session` for a Codex run of
another session (`unknown` is only for a token in no ledger). On Codex a `tool_input` that is not
an object is unreadable and allowed. On Claude it has no readable brief and is denied like a brief without a marker. Role and tier are not in a Claude payload and cannot be bound at
dispatch. A Claude call that carries its own `model` (an alias or a full id) naming another family than the marker run's
model, or an `effort` that differs from the run's, is denied with the model and effort to pass instead; an absent or
unrecognised value allows. The receipt check at `assess` is the backstop.

Role agents (0.7.7): a prepared Claude dispatch (a valid marker of this session) whose `subagent_type` is an Optimax role
agent (`optimax-executor`, `optimax-executor-haiku`, `optimax-reviewer`, `optimax-reviewer-haiku`, `optimax-advisor`, with or
without the `optimax:` prefix) is denied when the call omits `model` or `effort` or they differ from the launch row (the
text prints the row's model and effort), when the agent belongs to another role than the launch row's `role` (an advisor
run on `optimax-executor`, an executor run on `optimax-reviewer` or `optimax-advisor`; the text names the right agent),
when a Haiku launch runs on a standard role agent, and when a non-Haiku launch runs on a `-haiku` agent. The advisor has
no `-haiku` variant, so a Haiku advisor row (never prepared: every Claude Advisor ladder is Opus or Fable) is allowed on
`optimax-advisor`. A prepared dispatch with `subagent_type` `general-purpose`, `claude` or none is denied with the
matching agent named (the launch row's `role` picks executor, reviewer or advisor; a Haiku launch gets the `-haiku`
variant), but only when `<plugin root>/agents/<name>.md` exists (the root is four levels above this file), so a skill-only
install keeps the 0.7.6 behaviour. Other types, an unreadable `subagent_type`, a launch row without a Claude family, an
effort or a known role, and any internal error allow. The deny names the agent to use on its first line.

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
a message to an already assessed (or abandoned) helper is denied, because new or fix work is a new prepared dispatch (a continued
helper cannot be scored). Claude: `to` or `recipient` equals the `request.execution_id` of an assessment row (a row
is parsed only when the target occurs in it). Codex: the last `/`-segment of `target` fully matches `ox_<12 hex>`
(plus an optional `_label`) and that prefix names an assessed run of this session. The matcher names exactly
`followup_task` and `send_message`: a live check on Codex CLI 0.173.0 lists the root's collaboration tools as
spawn_agent, followup_task, send_message, wait_agent, interrupt_agent and list_agents, with no `send_input`, and only
`followup_task` resumes a finished child. Anything else (a running or
unknown helper, a teammate, `/root`, a message from a nested helper to its parent) is allowed. There is no escape.
A follow-up to a finished but still unassessed helper is allowed on purpose: the payload carries no status and an
unassessed run has none in the ledger, so a finished helper looks exactly like a running one, and denying it would
block steering of a live helper.

Stop hook: the same script, dispatched on `hook_event_name` "Stop". In an `on` session it blocks once with
`{"decision": "block", "reason": ...}` while this session and generation still hold prepared runs that are neither
assessed nor abandoned (up to four are listed with the exact receipt command of each run's host, and the assess and
abandon commands; on Codex, whose Stop payload has no running-helper key, the last line tells a still running helper's
lead to wait for it, then get its receipt and assess). It never blocks
when `stop_hook_active` is set, for a nested sender, or while `background_tasks` lists a subagent that is still
running; a damaged ledger allows. Every ledger problem allows.

Review stack line (0.7.6): a Claude brief with the escape `optimax-run: unscored (review)` must also carry one distinct line
`optimax-stack: leanctx=exact; agentmemory=off` (same line rules as the marker; an identical repeat counts once).
The context-stack manifest ($OPTIMAX_STACK_HOME or ~/.optimax/stack, read as activation.py reads it) decides what is
required: a listed LeanCTX needs `exact`, and `agentmemory=off` is required whenever the line is present. A missing or
unusable manifest requires nothing but `agentmemory=off` when a line is given, and `unavailable` is allowed. Since 0.7.7
Graphify is never listed (it left the agent stack), so no graph is required; a `graphify=` field is still accepted, and a
path it names must be a regular graph.json that is not a link. A bad line is denied with the line to add; the guard
builds and writes nothing. Codex hides the brief, so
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
status of the parent prompt its log copies (lines flagged `inherited_user_message`). The first line of a child's log
is read up to 1 MiB (the Codex `session_meta` line; a longer or unreadable one allows), while a Claude first prompt is
read up to the 2 MiB text limit. A `UserPromptSubmit` whose transcript is the log of a
`ox_unscored_review[_label]` child would need the stack line in that prompt too, but Codex never fires
`UserPromptSubmit` for a spawned child's task (confirmed live): a Codex review child's stack line is not checked at all
(the brief is hidden at dispatch and no prompt event arrives), while the tool-call denials above still apply. That
child check is kept for a Codex that does fire the event.

Context-size nudge (0.7.7): a `UserPromptSubmit` that is not blocked, in a session that is on in a ledger, gets one
`additionalContext` line (`{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ...}}`,
never a block) when the session's context (input + cache read + cache write of the latest main-thread assistant record)
crossed OPTIMAX_CONTEXT_NUDGE (default 200000; 0 turns it off) since the turn before, or when the latest record is over
an hour old with more than 100000 tokens of context. Only the last 256 KiB of the transcript are read, and the ledgers
only when the line would fire. Codex transcripts carry no such records, so it stays quiet there.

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
import stat
import sys
import time
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

_VERSION = "0.7.7"
_STDIN_LIMIT = 4 * 1024 * 1024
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
_WINDOWS_UNSAFE = re.compile(r'["%$`]')  # still expanded inside double quotes by cmd.exe, Git Bash or PowerShell
_PATH_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,300}")  # control characters and very long paths get a placeholder
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")  # a printed graph path with one of these gets the placeholder instead
_RUN_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MARKER_LINE = re.compile(r"optimax-run:[ \t]*(.*)")
_STACK_LINE = re.compile(r"optimax-stack:[ \t]*(.*)")
_STACK_KEYS = ("graphify", "leanctx", "agentmemory")
# A Codex review is marked by its task name; in a prompt it stands alone on a line, optionally as a list item (`- ` or
# `* `) and optionally after `task name:`.
_REVIEW_NAME_LINE = re.compile(r"(?:[-*][ \t]+)?(?:(?i:task[ _-]?name)[ \t]*[:=][ \t]*)?`?(?:/root/)?ox_unscored_review"
                               r"(?:_[a-z0-9_]{1,48})?`?")
_AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_HEAD_BYTES = 2 * 1024 * 1024  # how much of a transcript is read to find its first prompt (the text limit)
_HEAD_LINES = 200
_META_BYTES = 1024 * 1024  # a Codex child's first line (its session_meta) carries the base instructions inline
_SESSION_META = re.compile(rb'"type"\s*:\s*"session_meta"')
_CONTEXT_BLOCK = re.compile(r"\s*(?:<(?:environment_context|user_instructions|permissions|collaboration_mode|app-context|"
                            r"skills_instructions|INSTRUCTIONS)\b|# AGENTS\.md)")
_COMPRESSED_MODES = frozenset(("map", "signatures"))
_PROMPT_FIRST_LINE = "Optimax review guard: expected policy stop, not a crash. Do this, then resend the prompt:"
_NEAR_MISS = re.compile(r"optimax[-_ ]?run", re.IGNORECASE)
_FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_UNSCORED = re.compile(r"unscored[ \t]*\((review|research|native|controller-error)\)")
_READ_ONLY_ROLE_AGENTS = ("optimax-reviewer", "optimax-reviewer-haiku", "optimax-advisor")  # no Edit or Write tool
_READ_ONLY_TYPES = frozenset(("explore", "plan", "claude-code-guide", "web-fetch") + _READ_ONLY_ROLE_AGENTS
                             + tuple("optimax:" + name for name in _READ_ONLY_ROLE_AGENTS))
_CLAUDE_FAMILIES = ("haiku", "sonnet", "opus", "fable")
_SHOWN_CHARS = 80
_AGENT_PREFIX = "optimax:"
_ROLE_AGENTS = frozenset(("optimax-executor", "optimax-executor-haiku", "optimax-reviewer", "optimax-reviewer-haiku",
                          "optimax-advisor"))
# The role agent each launch-row role runs on. `prepare` writes only executor and advisor rows; the reviewer entry is
# kept on purpose (not reachable from prepare) so a hand-written or future reviewer row maps the same way in the named
# and the generic branch of `_agent_problem` instead of failing open in one and not the other.
_LAUNCH_ROLE_AGENTS = {"executor": "optimax-executor", "reviewer": "optimax-reviewer", "advisor": "optimax-advisor"}
_GENERIC_TYPES = frozenset(("general-purpose", "claude"))
_READ_ONLY_TEXT = ("Explore, Plan, claude-code-guide, web-fetch, optimax:optimax-reviewer, "
                   "optimax:optimax-reviewer-haiku, optimax:optimax-advisor")
_TASK_TOKEN = re.compile(r"ox_([0-9a-f]{12})(?:_[A-Za-z0-9_-]{1,64})?")
_TASK_UNSCORED = re.compile(r"ox_unscored_(review|research)(?:_[a-z0-9_]{1,48})?")
_CODEX_TOOLS = frozenset(("spawn_agent", "collaborationspawn_agent"))
_SELFTEST_NAME = "ox_guard_selftest"
_OFF_VALUES = ("0", "false", "no", "off")
_SUBAGENT_KEYS = ("agent_id", "subagent_id", "parent_session_id", "parent_thread_id", "agent_path")
_TEXT_LIMIT = 2 * 1024 * 1024
_TERMINAL_STATUS = frozenset(("completed", "complete", "done", "failed", "error", "killed", "cancelled", "canceled",
                              "stopped", "finished", "exited"))
# The assess request the Stop text shows, in the controller's own shape: placeholders for the numeric and boolean
# fields are unquoted and `verified` is never prefilled (the model reports it after checking the work).
_ASSESS_TEMPLATE = ('{{"run_id":{run},"score":<integer 0-5>,"effective_model_id":"<from the receipt>",'
                    '"effective_effort":"<from the receipt>","execution_id":"<from the receipt>",'
                    '"verified":<true|false>}}')
_FIRST_LINE = "Optimax dispatch guard: expected policy stop, not a crash. Do this, then retry:"
_PLACEHOLDER_STEPS = "<ladder step indices available>"
_PENDING_SHOWN = 4
_STOP_FIRST_LINE = "Optimax Stop hook: expected policy stop, not a crash."
_UNSET_LINE = ("A standing default is ON but this session was never activated. Run this (then prepare the helper), or "
               "opt this session out:")


# Context-size nudge (0.7.7 W6) on UserPromptSubmit: one additionalContext line, never a block.
_NUDGE_TAIL = 256 * 1024  # bytes read from the end of the transcript, whatever its size
_NUDGE_DEFAULT = 200000  # total context (input + cache read + cache write) that triggers the line on crossing
_NUDGE_IDLE_SECONDS = 3600
_NUDGE_IDLE_CONTEXT = 100000
_NUDGE_LINE = ("Optimax: this session's context is ~{}k tokens. Compact now (/compact) or hand off to a fresh session "
               "with a short handoff note; long contexts multiply cost per turn.")
_NUDGE_STAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})?")
_USAGE_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class _Allow(Exception):
    """Raised anywhere to allow the dispatch silently."""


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
    a reader thread). Partial JSON at the deadline raises (the caller fails open).
    """
    chunks, total = [], 0
    source = _windows_chunks if os.name == "nt" else _posix_chunks
    for chunk in source(sys.stdin.fileno(), time.monotonic() + deadline):
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise _Allow
        payload = _complete_json(chunks)
        if payload is not None:
            return payload
    return json.loads(b"".join(chunks))


def _safe_user(value):
    """A user id the guard names a ledger file after: the id grammar, and no Windows device name before its first dot."""
    return (isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None
            and value.partition(".")[0].lower() not in _DEVICES)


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
                if (line[:4] != "    " and closing and set(closing) == {fence[0]}
                        and len(closing) >= len(fence)):
                    fence = None
                continue
            opening = _FENCE_OPEN.fullmatch(line)
            if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
                fence = opening.group(1)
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

def _stack_listed(env, activation):
    """The review tools (only `leanctx` since 0.7.7) the context-stack manifest lists, read as activation.py reads it.

    The manifest is $OPTIMAX_STACK_HOME/manifest.json (default ~/.optimax/stack), schema optimax-context-stack/v1; the
    0.5 to 0.7.2 manifest is the read-only fallback while the current file is absent. A manifest is checked tool by
    tool: a tool counts when its own entry is well formed, so a manifest that lists only one of them still names that
    one. A missing, unreadable or malformed manifest lists nothing (the same as no manifest).
    """
    try:
        base = activation._home(None)
        if base is None:
            return frozenset()
        status, payload = activation._read_json(str(activation._stack_manifest_path(env, base)),
                                                activation._STACK_MANIFEST_LIMIT)
        if status == "missing":
            status, payload = activation._read_json(str(activation._legacy_stack_manifest_path(env, base)),
                                                    activation._STACK_MANIFEST_LIMIT)
            if status == "ok" and activation._legacy_stack_manifest_ok(payload):
                return frozenset(("leanctx",))
            return frozenset()
        if (status != "ok" or not isinstance(payload, dict) or payload.get("schema") != activation._STACK_SCHEMA
                or payload.get("scope") != "user-global" or not activation._stack_hosts_ok(payload)
                or not isinstance(payload.get("coordination"), dict)
                or payload["coordination"].get("one_global_instance_per_tool") is not True
                or not isinstance(payload.get("tools"), dict)):
            return frozenset()
        listed = set()
        for tool in ("leanctx",):  # Graphify is not an agent tool since 0.7.7, even where a manifest still lists it
            if tool in payload["tools"] and activation._stack_tools_ok(
                    {tool: payload["tools"][tool]}, {tool: activation._STACK_TOOLS[tool]}, activation._STACK_ALIASES):
                listed.add(tool)
        return frozenset(listed)
    except Exception:
        return frozenset()


def _review_name(line):
    """True (else None) when `line` is a Codex review task name standing alone, as in a prompt that names its task.

    The line rules are the marker's (_bare_line): an indented code line never counts."""
    text = _bare_line(line)
    return True if text and _REVIEW_NAME_LINE.fullmatch(text) else None


def _is_review_prompt(prompt):
    """True when a prompt carries the review marker line, or the Codex review task name alone on a line."""
    texts = {"prompt": prompt}
    return (any(_is_review_value(value) for value in _scan_lines(texts, "optimax-run:", _marker_value))
            or bool(_scan_lines(texts, "ox_unscored_review", _review_name)))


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
                  "only):", "graphify update <copy> --no-cluster",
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
                 "executions")

    def __init__(self):
        self.current = None       # the last parseable session row of this session
        self.launches = {}        # run id -> launch data (this session's, plus the wanted marker run ids)
        self.launched = {}        # run id -> the launch row's timestamp text (what the Codex receipt window starts from)
        self.assessed = set()     # every assessed run id (an abandoned run is closed by an assessment row too)
        self.abandoned = set()    # the run ids among them that `abandon` closed (execution id `abandoned-<run_id>`)
        self.damaged = False      # a row the controller would refuse was seen
        self.bad_line = None      # line number of the first such row, when known
        self.mentioned = False    # a bad row mentions this session
        self.bound = None         # the project root the ledger's metadata row is bound to
        self.executions = {}      # execution id -> run id, for the assessment rows that name a follow-up target

    def flag(self, line, mentions):
        self.damaged = True
        if self.bad_line is None and line:
            self.bad_line = line
        if mentions:
            self.mentioned = True


def _scan(text, session, wanted, targets=(), prefixes=()):
    """One pass over a ledger. A bad row is skipped and flagged, never fatal; a bad header raises _Allow.

    `targets` are follow-up target strings: an assessment row is parsed only when one occurs in it. `prefixes` are
    the 12-character run id prefixes of a Codex task name: a launch row of any session starting with one is kept, so a
    copied name of another session's run can be told from one that is in no ledger.
    """
    csv.field_size_limit(_LEDGER_LIMIT)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)  # as the controller reads it: a cut quote is damage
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
    stamp_at = header.index("timestamp")
    sequence_at = header.index("sequence") if "sequence" in header else None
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
            if row[ident] in wanted or (prefixes and row[ident].startswith(prefixes)) or mine.search(raw):
                try:
                    data = json.loads(raw)
                except ValueError:
                    result.flag(reader.line_num, True)
                    continue
                if not isinstance(data, dict):
                    result.flag(reader.line_num, True)
                    continue
                result.launches[row[ident]] = data
                result.launched[row[ident]] = row[stamp_at]
        elif event == "assessment":
            result.assessed.add(row[ident])
            if "abandoned-" + row[ident] in raw:
                result.abandoned.add(row[ident])
            if targets and any(target in raw for target in targets):
                try:
                    execution = json.loads(raw)["request"]["execution_id"]
                except (ValueError, KeyError, TypeError):
                    continue
                if isinstance(execution, str) and execution in targets:
                    result.executions.setdefault(execution, row[ident])
        elif event == "metadata" and result.bound is None:
            try:
                bound = json.loads(raw).get("root")
            except (ValueError, AttributeError):
                continue
            result.bound = bound if isinstance(bound, str) and os.path.isabs(bound) else None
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
        names = sorted(name for name in os.listdir(directory) if name.endswith("-model-perf.csv"))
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


def _header_ok(text):
    """True when the first row of the ledger text is exactly the controller's header (current or legacy)."""
    try:
        return tuple(next(csv.reader(io.StringIO(text, newline="")), ())) in (_FIELDS, _LEGACY_FIELDS)
    except csv.Error:
        return False


def _holders(root, env, sessions, wanted, targets, activation, deadline, prefixes=(), unreadable=None):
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
    found = []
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
        for session in sessions:
            if session not in text:
                continue
            try:
                scan = _scan(text, session, wanted, targets, prefixes)
            except (_Allow, ValueError, UnicodeError, csv.Error):
                continue
            if scan.current is None and not scan.mentioned:
                continue
            here.append(_Holder(path, scan, session))
        if not here and not _header_ok(text):
            note(path)  # not a ledger the controller reads: it may still be where the session lives
        found.extend(here)
        if here and named and selected and _user_of(path) == selected:
            return here
    return found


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


def _survey(request, env, wanted=frozenset(), targets=(), prefixes=()):
    """Look in each project root for the ledgers that hold the session.

    Returns (root, on, roots, seen): the first root with an `on` holder and its on holders, every root looked at, and
    whether the session may be known: a ledger held it (a session that is off is known; an unset one is not) or a ledger
    could not be read or reached (it may hold the session, so any doubt counts as known).
    """
    deadline = time.monotonic() + _SCAN_SECONDS
    roots, seen = [], False
    for base in request.bases:
        candidate = str(request.activation.primary_root(base))
        if candidate in roots:
            continue
        roots.append(candidate)
        unreadable = []
        holders = _holders(candidate, env, request.sessions, wanted, targets, request.activation, deadline, prefixes,
                           unreadable)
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
    root, on, roots, seen = _survey(request, env, wanted, prefixes=_task_prefixes(host, tool_input))
    if not on:
        if seen or request.nested or request.inherited:
            raise _Allow
        root, state = _unset_default(roots, env, request.activation)
        return _unset_reason(root, state, session, request.here, host)
    fields = tool_input if isinstance(tool_input, dict) else {}
    task = fields.get("task_name")
    task = task if isinstance(task, str) else ""
    if task.rsplit("/", 1)[-1] == _SELFTEST_NAME:
        return ("Optimax guard active ({}): this denial is the expected result of the guard self-test, not an "
                "error. No helper was started and nothing needs fixing; tell the user the guard works, then "
                "carry on.".format(_VERSION))
    # Each holder judges against its own session; _judge raises _Allow when any holder accepts the dispatch.
    oversize = host == "claude" and not markers and tool_input is not None and _brief_oversize(tool_input)
    judged = [_judge(holder, holder.session, markers, near_miss, host, fields, oversize) for holder in on]
    return _deny_reason(root, session, request.here, host, on, judged, nested=request.nested)


def _review_dispatch_check(tool_input, env):
    """The deny text when a Claude brief with the review marker (alone) has a missing or wrong stack line, else None."""
    if tool_input is None:
        return None
    markers = list(dict.fromkeys(_markers(tool_input)))
    if len(markers) == 1 and _is_review_value(markers[0]):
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
    root, on, _, _ = _survey(request, env, frozenset(), targets)
    for holder in on:
        if holder.scan.damaged:
            continue  # the controller commands would fail: never block on a damaged ledger
        scan = holder.scan
        if host == "claude":
            hit = next(((target, scan.executions[target]) for target in targets if target in scan.executions), None)
        else:
            matches = [run_id for run_id, data in scan.launches.items()
                       if data.get("session") == holder.session and run_id.startswith(prefix)]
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
        problem = ("multiple",)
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
    agent = _unscored_agent_problem(fields)
    if agent:
        return ("agent", agent)
    subagent = fields.get("subagent_type")
    read_only = isinstance(subagent, str) and subagent.strip().casefold() in _READ_ONLY_TYPES
    if category == "review" or read_only:
        raise _Allow
    return ("edit",)


def _unscored_agent_problem(fields):
    """The deny line when an unscored call on an Optimax role agent lacks `model` or `effort` or breaks the Haiku pairing
    (F1-4: without them it inherits the parent's settings), else None. The advisor has no -haiku variant and is exempt
    from the pairing. Any unexpected error allows."""
    try:
        named = _role_agent(fields)
        if named is None:
            return None
        base = named[:-len("-haiku")] if named.endswith("-haiku") else named
        model, level = fields.get("model"), fields.get("effort")
        model = model.strip() if isinstance(model, str) else ""
        level = level.strip() if isinstance(level, str) else ""
        family = _claude_family(model) if model else None
        paired = base != "optimax-advisor"
        if paired and named.endswith("-haiku"):
            wanted_model, hint = "haiku", ""
        elif paired:
            wanted_model, hint = "<sonnet|opus|fable>", " (a Haiku model uses %s%s-haiku)" % (_AGENT_PREFIX, base)
        else:
            wanted_model, hint = "<family>", ""
        shown_level = _shown(level) if level else "<level>"
        if not model or not level:
            missing = " and ".join(name for name, value in (("model", model), ("effort", level)) if not value)
            return "This unscored Agent call to %s%s omits %s, so it would inherit the parent's settings. Pass model: " \
                   "%s and effort: %s%s." % (_AGENT_PREFIX, named, missing, _shown(model) if model else wanted_model,
                                            shown_level, "" if model else hint)
        if family is None:
            return "This unscored Agent call to %s%s asks for model %s, which names no Claude family. Pass model: %s " \
                   "and effort: %s%s." % (_AGENT_PREFIX, named, _shown(model), wanted_model, shown_level, hint)
        haiku = family == "haiku"
        if not paired or haiku == named.endswith("-haiku"):
            return None
        wanted = base + "-haiku" if haiku else base
        why = ("%s%s compacts at 150k and Haiku costs 5x above 100k" % (_AGENT_PREFIX, named) if haiku else
               "%s%s is the Haiku variant" % (_AGENT_PREFIX, named))
        return "This unscored Agent call asks for model %s, but %s. Use subagent_type: %s%s with model: %s and " \
               "effort: %s." % (_shown(model), why, _AGENT_PREFIX, wanted, family, shown_level)
    except Exception:
        return None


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
        agent = _agent_problem(value, launch, fields)
        if agent:
            return ("agent", agent)
        asked = _asked_mismatch(value, launch, fields)
        if asked:
            return ("asked", asked)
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


def _role_agent(fields):
    """The Optimax role agent name (no `optimax:` prefix) a call's `subagent_type` names, else None."""
    subagent = fields.get("subagent_type")
    if not isinstance(subagent, str):
        return None
    name = subagent.strip().casefold()
    name = name[len(_AGENT_PREFIX):] if name.startswith(_AGENT_PREFIX) else name
    return name if name in _ROLE_AGENTS else None


def _generic_type(fields):
    """How a call names no role agent: `subagent_type X` for general-purpose or claude, `no subagent_type` for none."""
    if "subagent_type" not in fields or fields["subagent_type"] is None:
        return "no subagent_type"
    subagent = fields["subagent_type"]
    if not isinstance(subagent, str):
        return None  # unreadable: any doubt allows
    if not subagent.strip():
        return "no subagent_type"
    return "subagent_type " + _shown(subagent.strip()) if subagent.strip().casefold() in _GENERIC_TYPES else None


def _plugin_has(name):
    """True when this plugin ships agents/<name>.md (the plugin root is found from the guard's own location)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    try:
        return stat.S_ISREG(os.stat(os.path.join(root, "agents", name + ".md")).st_mode)
    except OSError:
        return False


def _agent_problem(run_id, launch, fields):
    """The deny line when a prepared Claude dispatch is not on the matching Optimax role agent with the launch row's
    model and effort, else None. Any doubt (a launch row without a readable family or effort or role, an unreadable
    `subagent_type`, an unexpected error) allows: the `_asked_mismatch` check and the receipt check at assess follow.
    Each line ends `or prepare a new run only if the role or tier is wrong`, so a fixable call is not re-prepared."""
    again = "or prepare a new run only if the role or tier is wrong."
    try:
        model_id, effort, family = launch.get("model_id"), launch.get("effort"), launch.get("family")
        family = family if isinstance(family, str) and family else (
            _claude_family(model_id) if isinstance(model_id, str) else None)
        family = family.casefold() if family else None
        if not (family in _CLAUDE_FAMILIES and isinstance(effort, str) and effort.strip()):
            return None
        prepared = "Marker run %s was prepared for %s" % (
            run_id, " ".join(str(item) for item in (model_id, effort) if isinstance(item, str) and item))
        haiku = family == "haiku"
        named = _role_agent(fields)
        role = launch.get("role") if isinstance(launch.get("role"), str) else ""
        role_base = _LAUNCH_ROLE_AGENTS.get(role)
        wanted = None if role_base is None else (
            role_base + "-haiku" if haiku and role_base != "optimax-advisor" else role_base)
        if named is None:
            generic = _generic_type(fields)
            if generic is None or wanted is None:
                return None
            if not _plugin_has(wanted):
                return None  # a skill-only install: keep the 0.7.6 behaviour
            return "%s, but this Agent call uses %s. Use subagent_type: %s%s with model: %s and effort: %s, %s" % (
                prepared, generic, _AGENT_PREFIX, wanted, family, effort, again)
        base = named[:-len("-haiku")] if named.endswith("-haiku") else named
        if role_base is not None and base != role_base:
            return "%s for the %s role, but this Agent call uses %s. Use subagent_type: %s%s with model: %s and effort: " \
                   "%s, %s" % (prepared, role, _shown(fields["subagent_type"].strip()), _AGENT_PREFIX, wanted, family,
                               effort, again)
        if base != "optimax-advisor" and haiku != named.endswith("-haiku"):
            wanted = base + "-haiku" if haiku else base
            why = ("%s%s compacts at 150k and Haiku costs 5x above 100k" % (_AGENT_PREFIX, named) if haiku else
                   "%s%s is the Haiku variant" % (_AGENT_PREFIX, named))
            return "%s, but %s. Use subagent_type: %s%s, %s" % (prepared, why, _AGENT_PREFIX, wanted, again)
        model, level = fields.get("model"), fields.get("effort")
        asks = []
        if not (isinstance(model, str) and model.strip()):
            asks.append(("omits model", None))
        elif _claude_family(model) != family:
            asks.append(("asks for model " + _shown(model.strip()), "model " + _shown(model.strip())))
        if not (isinstance(level, str) and level.strip()):
            asks.append(("omits effort", None))
        elif _effort_key(level) != _effort_key(effort):
            asks.append(("asks for effort " + _shown(level.strip()), "effort " + _shown(level.strip())))
        if not asks:
            return None
        if len(asks) == 2 and asks[0][1] is None and asks[1][1] is None:
            text = "omits model and effort"
        elif len(asks) == 2 and asks[0][1] and asks[1][1]:
            text = "asks for %s and %s" % (asks[0][1], asks[1][1])
        else:
            text = " and ".join(item[0] for item in asks)
        shown = _shown(str(fields.get("subagent_type")).strip())
        return "%s, but this Agent call to %s %s. Pass model: %s and effort: %s, %s" % (
            prepared, shown, text, family, effort, again)
    except Exception:
        return None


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
    return "Marker run %s was prepared for %s, but this Agent call asks for %s. Pass %s or prepare a new run." % (
        run_id, prepared or "another model", asks, fix)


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
            return ("label_run",)  # a run prefix followed by something that is not `_<label>`
        return None
    prefix = token.group(1)
    matches = [run_id for run_id, _ in mine if run_id.startswith(prefix)]
    if len(matches) > 1:
        return ("ambiguous", prefix)
    if not matches:
        foreign = [data for run_id, data in (launches or {}).items() if run_id.startswith(prefix)]
        if len(foreign) == 1:  # a copied name of a run of another session (or platform) says why it does not count
            prepared = foreign[0].get("platform")
            if prepared in ("claude", "codex") and prepared != "codex":
                return ("platform", prefix, prepared, "codex")
            return ("other", prefix)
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
                      "optional _<label> of lowercase letters, digits or `_`, 1 to 48 characters, may follow.",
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
    if problem[0] in ("asked", "agent"):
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
        return bound if bound and os.path.samefile(bound, root) else root  # e.g. a case-variant spelling
    except OSError:
        return root


def _stdin_lines(base, verb, request, windows):
    """The command lines that hand `request` (one JSON line) to `verb` on stdin: no shared /tmp file."""
    if windows:
        return ["Save this request as request.json:", request, "{} {} request.json".format(base, verb)]
    return ["{} {} - <<'EOF'".format(base, verb), request, "EOF"]


_CODEX_ESCAPE_POINTER = "Read-only review and research helpers are documented in the optimax skill"


def _finish(host, lines):
    """The deny text. On Codex it never ends in a period, which a copied last line would carry into a name."""
    text = "\n".join(lines)
    return text.rstrip(".") if host == "codex" else text


def _deny_reason(root, session, here, host, on, judged, windows=None, nested=False):
    windows = os.name == "nt" if windows is None else windows
    primary, (problem, mine, pending) = on[0], judged[0]
    session = primary.session or session
    ledger = os.path.basename(primary.path)
    base = _base_command(_shown_root(primary, root), session, here, _user_of(primary.path), windows)
    off = "Stop the guard for this session: {} off".format(base)
    lines = [_FIRST_LINE]
    if primary.scan.damaged and nested:
        where = " (first bad line: %d)" % primary.scan.bad_line if primary.scan.bad_line else ""
        lines += ["The ledger model-perf/{} has a damaged row{}, so the Optimax controller commands fail.".format(
                      ledger, where),
                  "You are a helper: do not repair or stop the guard yourself. Stop and report this to your lead (the "
                  "root session), who can run `doctor` and fix the ledger."]
        return _finish(host, lines + _other_ledgers(on))
    if primary.scan.damaged:
        where = " (first bad line: %d)" % primary.scan.bad_line if primary.scan.bad_line else ""
        lines += ["The ledger model-perf/{} has a damaged row{}, so the Optimax controller commands fail.".format(
                      ledger, where),
                  "{} doctor".format(base), "{} off".format(base),
                  "`doctor` is read-only and shows the first bad row and the fix; `off` stops the guard for this "
                  "session. If `off` fails too, run `doctor --repair` (it saves a copy of the ledger first), then "
                  "`off` again. Tell the user the ledger needs repair."]
        return _finish(host, lines + _other_ledgers(on))
    problem_line = _problem_line(problem, host, ledger, base, nested)
    if problem and problem[0] == "agent" and problem_line:
        lines.append(problem_line)  # S4: the line that names the agent to use is read first
        problem_line = None
    prepared = [run_id for run_id, data in _pending(primary) if data.get("platform") != "codex"]
    if problem and problem[0] == "near" and host == "claude" and not nested and prepared:
        # The run is already prepared: only the marker line is wrong, so do not repeat the whole prepare block.
        lines.append("{} A run is already prepared: put this line alone, above any code fence:".format(problem_line))
        lines += ["optimax-run: " + run_id for run_id in prepared[:_PENDING_SHOWN]]
        lines.append("Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
                     "claude-code-guide or web-fetch), use instead: optimax-run: unscored (review|research)")
        return _finish(host, lines + _other_ledgers(on) + [off])
    escape = (_CODEX_ESCAPE_POINTER if host == "codex" else
              "Only for a non-implementation helper (reviewer, or read-only research with Explore, Plan, "
              "claude-code-guide or web-fetch), use instead: optimax-run: unscored (review|research)")
    if nested:
        lines.append("You are a helper inside an Optimax session. Use the `optimax-run:` line (Codex: task name) your "
                     "lead gave you for this sub-helper, or prepare one:")
        lines += _stdin_lines(base, "prepare", _example(host, mine), windows)
        if host == "codex":
            lines.append("Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare output).")
        lines.append("If you cannot run it, stop and report that to your lead.")
        if problem_line:
            lines.append(problem_line)
        lines.append(_CODEX_ESCAPE_POINTER if host == "codex" else
                     "Read-only research: use optimax-run: unscored (review|research) with a "
                     "read-only agent type.")
        return _finish(host, lines + _other_ledgers(on))
    if host == "codex" and pending:
        for index, (run_id, data) in enumerate(pending[:_PENDING_SHOWN]):
            lines.append("{} ox_{}[_<label>] (pending: {}){}".format(
                "Name this task" if index == 0 else "Or", run_id[:12], _describe(data),
                "; Codex hides the brief from hooks, so the task name is the marker." if index == 0 else ""))
        if problem_line:
            lines.append(problem_line)
        lines.append(escape)
        if not windows:
            lines.append("For another run, prepare it first (the request JSON goes on stdin):")
        lines += _stdin_lines(base, "prepare", _example(host, mine), windows)
        return _finish(host, lines + _other_ledgers(on) + [off])
    lines += _stdin_lines(base, "prepare", _example(host, mine), windows)
    if host == "codex":
        lines.append("Then name the task `ox_<first 12 of run_id>[_<label>]` (task_name_marker in the prepare output); "
                     "Codex hides the brief from hooks.")
    else:
        lines += ["Then put the run_id from its output on its own line in the brief, exactly:", "optimax-run: <run_id>"]
    lines.append('For an advisor run use "role":"advisor" and omit "tier".')
    if problem_line:
        lines.append(problem_line)
    lines.append(escape)
    return _finish(host, lines + _other_ledgers(on) + [off])


def _followup_reason(root, session, here, host, holder, mine, hit, windows=None, abandoned=False):
    """Deny text for a message to a finished helper: start a new prepared dispatch instead."""
    windows = os.name == "nt" if windows is None else windows
    helper, run_id = hit
    base = _base_command(_shown_root(holder, root), holder.session or session, here, _user_of(holder.path), windows)
    state = ("Helper {} run {} was abandoned and is closed." if abandoned else
             "Helper {} finished run {} and it is assessed.")
    lines = [_FIRST_LINE, state.format(helper, run_id) + " New or fix work is a new prepared dispatch:"]
    lines += _stdin_lines(base, "prepare", _example(host, mine), windows)
    lines += ["Give the new helper the files and the previous report. If the user asked for the same helper, tell them "
              "Optimax scores each piece of work separately, or stop the guard for this session:",
              "{} off".format(base)]
    return "\n".join(lines)


def _unset_reason(root, state, session, here, host, windows=None):
    """Deny text (and Stop reason body) for a session that was never activated under a standing default that is ON."""
    windows = os.name == "nt" if windows is None else windows
    base = _base_command(root, session, here, state["user_id"], windows)
    # A Codex hook's OPTIMAX_DEFAULT is not in the agent's shell, which refuses `--source auto:env`: omit the source there
    # (the same remedy the SessionStart hook prints).
    source = "" if host == "codex" and state["source"] == "auto:env" else " --source " + str(state["source"])
    return "\n".join([_FIRST_LINE, _UNSET_LINE,
                       "{} on{} --platform {}".format(base, source, host),
                       "{} off".format(base)])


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
        base = os.path.normcase(os.path.normpath(os.path.expanduser(directory)))
        text = os.path.normcase(os.path.normpath(path))
    except (TypeError, ValueError):
        return False
    return bool(directory) and os.path.isabs(base) and text.startswith(base.rstrip("\\/") + os.sep)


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


def _since_flag(stamp):
    """` --since <launch time minus one day>` (ISO 8601 UTC with Z) for the Codex receipt command, "" when the launch row's
    time cannot be read. receipt.py scans only today and yesterday without it, so an older run would not be found."""
    try:
        launched = datetime.datetime.fromisoformat(_iso39(stamp))
        if launched.tzinfo is None:
            return ""
        earlier = launched.astimezone(datetime.timezone.utc) - datetime.timedelta(days=1)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return ""
    return " --since " + earlier.strftime("%Y-%m-%dT%H:%M:%SZ")


def _stop_reason(root, session, here, holder, pending, host, windows=None):
    windows = os.name == "nt" if windows is None else windows
    base = _base_command(_shown_root(holder, root), holder.session or session, here, _user_of(holder.path), windows)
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
    for run_id, data in shown:
        platform = data.get("platform") if data.get("platform") in ("claude", "codex") else host
        if platform == "codex":
            command = "python3 -I -B {} codex {} --task-name /root/ox_{}{}".format(
                receipt_script, _flag("--parent-thread", session_id, windows), run_id[:12],
                _since_flag(holder.scan.launched.get(run_id)))
        else:
            command = "python3 -I -B {} claude --agent-id <agentId> {}".format(
                receipt_script, _flag("--session-id", session_id, windows))
        if command not in commands:
            commands.append(command)
    codex = any(" codex --parent-thread" in command for command in commands)
    lines.append("For a helper that finished, find its receipt:" if len(commands) == 1 else
                 "For helpers that finished, find the receipts:")
    lines += commands
    if any(" claude --agent-id <agentId>" in command for command in commands):
        lines.append("Replace <agentId> with the agent id of that helper (its Agent result names it).")
    lines.append("Then assess it with the receipt's model, effort and execution id and your 0-5 score of its work:")
    # One run: its id is filled in. Several: the id is a placeholder to take from the list above (a template per run
    # would make the text too long), so the first run's id is never taken for the others.
    run = json.dumps(shown[0][0]) if len(shown) == 1 else '"<run_id of the run you are assessing, from the list above>"'
    lines += _stdin_lines(base, "assess", _ASSESS_TEMPLATE.format(run=run), windows)
    lines.append("If no receipt can be found, still assess it, with verified false, and tell the user that the run "
                 "could not be verified.")
    lines.append("For a helper that never ran or failed, abandon its run instead:")
    lines += ["{} abandon {}".format(base, run_id) for run_id, _ in shown]
    # Claude lists its running subagents in the Stop payload, so a stop with one running never gets here; Codex does
    # not, so a Codex helper that is still running is told to wait for itself.
    lines.append("If a helper is still running, wait for it to finish, then get its receipt and assess it." if codex else
                 "If a helper is still running, say so and stop again.")
    return "\n".join(lines)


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


def _subagent_task(line):
    """For the first line of a Codex child's log (a `session_meta` of a spawned subagent), its task name: the last
    segment of `agent_path`, or of the spawn record's own copy; "" when the line names none. None when the line is not
    that of a child (or is not readable JSON)."""
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):
        return None
    payload = entry.get("payload") if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or entry.get("type") != "session_meta" or not isinstance(payload, dict):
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


def _review_transcript(path):
    """True when the transcript at `path` belongs to a review session or subagent; _Allow when it cannot be read.

    A Codex child's log starts with its own `session_meta`: a task name that is a review one makes a review, and any
    other child inherits the review (or not) from the parent prompt its log copies. Anything else is judged by its
    first prompt."""
    data = _read_head(path, _META_BYTES + _HEAD_BYTES)
    first, _, rest = data.partition(b"\n")
    if len(first) > _META_BYTES:
        if _SESSION_META.search(first[:1024]):
            raise _Allow  # a Codex session_meta line is bounded at 1 MiB; a longer one is doubt
        # Anything else is a Claude line, whose first prompt may be up to the 2 MiB text limit.
        return _is_review_prompt(_first_prompt(data[:_HEAD_BYTES]) or "")
    task = _subagent_task(first)
    if task is None:
        return _is_review_prompt(_first_prompt(data[:_HEAD_BYTES]) or "")
    unscored = _TASK_UNSCORED.fullmatch(task)
    if unscored and unscored.group(1) == "review":
        return True
    return _is_review_prompt(_first_prompt(rest[:_HEAD_BYTES], inherited=True) or "")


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
    task = _subagent_task(first)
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


# Bash parity (0.7.7). Only a command that names one of these words can be a stack call; every other command is
# allowed before any file is read (the guard now runs on every Bash command).
_BASH_WORDS = ("lean-ctx", "agentmemory", ":3111", "stack.py")
_BASH_LIMIT = 100000
_BASH_DEPTH = 3
_SHELL_OPERATORS = frozenset((";", "&&", "||", "|", "|&", "&", "(", ")", "{", "}", "\n"))
_PUNCTUATION = frozenset(";&|(){}<>")
_SEPARATORS = frozenset(";&|(){}")
_SHELL_KEYWORDS = frozenset(("do", "then", "else", "elif", "if", "while", "until", "!", "time", "exec", "command", "builtin"))
_WRAPPERS = frozenset(("env", "sudo", "doas", "nohup", "nice", "ionice", "timeout", "stdbuf", "setsid", "xargs"))
_RUNNERS = frozenset(("npx", "bunx", "pnpx", "uvx", "pipx", "pnpm", "yarn", "npm", "bun", "uv"))
_RUNNER_WORDS = frozenset(("dlx", "exec", "x", "run", "tool"))
_SHELLS = frozenset(("bash", "sh", "zsh", "dash", "ksh", "ash"))
_NET_TOOLS = frozenset(("curl", "wget", "http", "https", "xh", "httpie", "node", "nodejs", "deno", "bun", "ruby", "perl", "php",
                        "nc", "ncat", "netcat", "socat", "pwsh", "powershell", "iwr", "irm", "invoke-webrequest",
                        "invoke-restmethod"))
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_PYTHON = re.compile(r"(?:python|pypy)[0-9.]*|py")
_DURATION = re.compile(r"[0-9.]+[smhd]?")
_AGENTMEMORY_URL = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]|0\.0\.0\.0):3111/agentmemory", re.IGNORECASE)
_SHELL_FLAGS = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
_SPLIT_FALLBACK = re.compile(r"[;&|(){}`\n]+")


def _program_name(token):
    """A command word as a bare program name: no directory, no Windows suffix, lower case."""
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return name


def _command_segments(command):
    """The simple commands of a shell command line, each a list of words. A line shlex cannot read is split roughly."""
    text = command.replace("\n", " ; ").replace("`", " ; ")
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        words = list(lexer)
    except ValueError:
        return [part.split() for part in _SPLIT_FALLBACK.split(text) if part.split()]
    segments, current = [], []
    for word in words:
        if word in _SHELL_OPERATORS or (word and set(word) <= _PUNCTUATION):
            if word in _SHELL_OPERATORS or set(word) & _SEPARATORS:
                if current:
                    segments.append(current)
                current = []
            continue  # a bare redirection (> or >>) is not a word of the command
        current.append(word)
    if current:
        segments.append(current)
    return segments


def _program(words):
    """(program, rest) of one simple command: the words after leading assignments, wrappers and shell keywords. A
    package runner (npx, pnpm dlx, uvx ...) yields the package it runs, as a bare name."""
    index = 0
    while index < len(words):
        word = words[index]
        name = _program_name(word)
        if _ASSIGNMENT.match(word) or name in _SHELL_KEYWORDS:
            index += 1
        elif name in _WRAPPERS:
            index += 1
            while index < len(words) and (words[index].startswith("-") or _DURATION.fullmatch(words[index])
                                          or _ASSIGNMENT.match(words[index])):
                index += 1
        else:
            break
    if index >= len(words):
        return "", []
    name = _program_name(words[index])
    if name in _RUNNERS:
        look = index + 1
        while look < len(words) and (words[look].startswith("-") or words[look].lower() in _RUNNER_WORDS):
            look += 1
        if look < len(words) and name in ("npx", "bunx", "pnpx", "uvx", "pipx", "pnpm", "yarn", "npm", "bun", "uv"):
            package = words[look].lower()
            if package.startswith("@") and "/" in package:
                package = package.split("/", 1)[1]
            package = package.split("@", 1)[0]
            if package in ("agentmemory", "lean-ctx"):
                return package, words[look + 1:]
        return name, words[index + 1:]
    return name, words[index + 1:]


def _compressed_flag(words):
    """True when a lean-ctx command line asks for a map or signatures view: -m or --mode with that value (as the next
    word, after `=`, or glued to -m), in any case."""
    for position, word in enumerate(words):
        value = None
        if word in ("-m", "--mode"):
            value = words[position + 1] if position + 1 < len(words) else None
        elif word.startswith("--mode="):
            value = word[len("--mode="):]
        elif word.startswith("-m") and not word.startswith("--") and len(word) > 2:
            value = word[2:].lstrip("=")
        if isinstance(value, str) and value.strip().casefold() in _COMPRESSED_MODES:
            return True
    return False


def _bash_kind(command, depth=0):
    """`agentmemory` or `leanctx` when the command line invokes that tool (the CLI, its loopback HTTP API, stack.py's
    recall, or lean-ctx with a map or signatures mode), else None. Text that only mentions the tool is no call."""
    kind = None
    for words in _command_segments(command):
        program, rest = _program(words)
        if not program:
            continue
        if program == "agentmemory":
            return "agentmemory"
        if program == "lean-ctx":
            kind = kind or ("leanctx" if _compressed_flag(rest) else None)
        elif program in _SHELLS and depth < _BASH_DEPTH:
            for position, word in enumerate(rest[:-1]):
                if _SHELL_FLAGS.fullmatch(word):
                    found = _bash_kind(rest[position + 1], depth + 1)
                    if found == "agentmemory":
                        return found
                    kind = kind or found
                    break
        elif program in _NET_TOOLS or _PYTHON.fullmatch(program):
            if _AGENTMEMORY_URL.search(" ".join(rest)):
                return "agentmemory"
            if _PYTHON.fullmatch(program):
                scripts = [item for item in rest if not item.startswith("-")]
                if scripts and _program_name(scripts[0]) == "stack.py" and "recall" in scripts[1:]:
                    return "agentmemory"  # stack.py recall asks the local agentmemory server
        elif program == "stack.py" and "recall" in rest:
            return "agentmemory"
    return kind


def _bash_stack_tool(payload):
    """The stack tool a Bash command calls, else None. The cheap word test comes first: it reads no file."""
    fields = payload.get("tool_input")
    command = fields.get("command") if isinstance(fields, dict) else None
    if not isinstance(command, str) or not any(word in command for word in _BASH_WORDS):
        return None
    return _bash_kind(command[:_BASH_LIMIT])


def _stack_tool(payload):
    """`agentmemory` for any tool of that MCP server (or a Bash command that calls it), `leanctx` for a LeanCTX call
    whose `mode` is a compressed view (map or signatures; a Bash `lean-ctx -m map` too), else None. MCP tools are named
    mcp__<server>__<tool> on both hosts."""
    name = payload.get("tool_name")
    if name == "Bash":
        return _bash_stack_tool(payload)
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
                   "use LeanCTX exact reads or the host's Read and Grep for source.",
    "leanctx": "A compressed LeanCTX view (mode map or signatures) is not source for a review. Read the exact lines "
               "instead: mode full, or an anchored line range.",
}


def _decide_stack_tool(payload, env, kind):
    """The deny reason for an agentmemory call, or a LeanCTX compressed view, made inside a review; raises _Allow.

    The review is recognised by its marker in the first prompt of the session (or of the subagent): the transcript the
    payload names is read, bounded, and any doubt allows."""
    if not _review_transcript(_prompt_transcript(payload, env)):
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
    if not (_is_review_prompt(prompt) or _review_child(payload, env)):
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
        body = _unset_reason(root, state, request.session, request.here, host).split("\n")
        return "\n".join([_STOP_FIRST_LINE] + body[1:])
    for holder in on:
        if holder.scan.damaged:
            continue
        pending = _pending(holder)
        if pending:
            return _stop_reason(root, request.session, request.here, holder, pending, host)
    raise _Allow


def _nudge_threshold(env):
    """The crossing threshold: OPTIMAX_CONTEXT_NUDGE (an integer; 0 turns the nudge off), else the default."""
    raw = str(env.get("OPTIMAX_CONTEXT_NUDGE", "")).strip()
    if not raw:
        return _NUDGE_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return _NUDGE_DEFAULT
    if value == 0:
        raise _Allow
    return value if value > 0 else _NUDGE_DEFAULT


def _read_tail(path, limit):
    """(the last `limit` bytes of a regular file that is not a symbolic link, whether that is the whole file); _Allow
    on any doubt."""
    if not isinstance(path, str) or not path or "\x00" in path or not os.path.isabs(path):
        raise _Allow
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise _Allow
        descriptor = os.open(path, flags)
    except (OSError, ValueError):
        raise _Allow from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise _Allow
        start = max(0, info.st_size - limit)
        os.lseek(descriptor, start, os.SEEK_SET)
        chunks, total = [], 0
        while total < limit:
            chunk = os.read(descriptor, min(65536, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError:
        raise _Allow from None
    finally:
        os.close(descriptor)
    return b"".join(chunks), start == 0


def _stamp_seconds(value):
    """Epoch seconds of an ISO 8601 timestamp (Z, an offset, or none for UTC), or None."""
    import calendar
    match = _NUDGE_STAMP.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    try:
        seconds = calendar.timegm(time.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None
    offset = match.group(2)
    if offset and offset != "Z":
        sign = 1 if offset[0] == "+" else -1
        seconds -= sign * (int(offset[1:3]) * 3600 + int(offset[4:6]) * 60)
    return seconds


def _usage_total(entry):
    """Total context of a main-thread assistant record (input + cache read + cache write), or None."""
    if entry.get("type") != "assistant" or entry.get("isSidechain") is True:
        return None
    message = entry.get("message")
    usage = message.get("usage") if isinstance(message, dict) else None
    if not isinstance(usage, dict):
        return None
    total = 0
    for key in _USAGE_KEYS:
        value = usage.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        total += value
    return total or None


def _context_records(data, whole):
    """The transcript tail as [("prompt",) | ("usage", total, epoch seconds or None)], in file order."""
    lines = data.split(b"\n")
    if not whole:
        lines = lines[1:]  # the first line is probably cut
    records = []
    for raw in lines:
        if b'"assistant"' not in raw and b'"user"' not in raw:
            continue
        try:
            entry = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict) or entry.get("isSidechain") is True:
            continue
        total = _usage_total(entry)
        if total is not None:
            records.append(("usage", total, _stamp_seconds(entry.get("timestamp"))))
        elif entry.get("type") == "user" and _entry_prompt(entry) is not None:
            records.append(("prompt",))
    return records


def _nudge_total(records, whole, threshold, now):
    """The latest context total when the nudge should fire, else None.

    Crossing: the latest assistant record is at or over the threshold and the last record of the turn before it was
    under (the first turn of a whole transcript counts from 0). When the tail holds only the latest turn, its first
    record stands in for the turn before; when it holds nothing to compare, the nudge stays quiet. Idle: the latest
    record is over an hour old and over the idle context size."""
    latest, previous, earliest, boundary = None, None, None, False
    for record in reversed(records):
        if latest is None:
            if record[0] == "usage":
                latest = record
            continue
        if not boundary:
            if record[0] == "prompt":
                boundary = True
            else:
                earliest = record
            continue
        if record[0] == "usage":
            previous = record[1]
            break
    if latest is None:
        return None
    if previous is None:
        previous = (0 if boundary and whole else earliest[1] if earliest is not None else 0 if whole else None)
    total, seconds = latest[1], latest[2]
    if previous is not None and previous < threshold <= total:
        return total
    if seconds is not None and now - seconds > _NUDGE_IDLE_SECONDS and total > _NUDGE_IDLE_CONTEXT:
        return total
    return None


def _decide_nudge(payload, env):
    """The context-size line for a UserPromptSubmit in an `on` session, or raises _Allow.

    The cheap checks come first (kill switches, the threshold, a bounded tail read of the transcript); the ledgers are
    read only when the line would fire, so a plain prompt never waits for the ledger scan."""
    _switched_off(env)
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "UserPromptSubmit" or _is_nested(payload):
        raise _Allow
    threshold = _nudge_threshold(env)
    data, whole = _read_tail(payload.get("transcript_path"), _NUDGE_TAIL)
    total = _nudge_total(_context_records(data, whole), whole, threshold, time.time())
    if total is None:
        raise _Allow
    request = _request(payload, env)
    _root, on, _roots, _seen = _survey(request, env)
    if not on:
        raise _Allow
    return _NUDGE_LINE.format(int(round(total / 1000.0)))


def _output(payload, env):
    """The hook's JSON output, or raises _Allow: a Stop block, a PreToolUse deny, a UserPromptSubmit block (a review
    prompt without its stack line) or else its context-size line (additionalContext, never a block)."""
    event = payload.get("hook_event_name") if isinstance(payload, dict) else None
    if event == "Stop":
        return {"decision": "block", "reason": _decide_stop(payload, env)}
    if event == "UserPromptSubmit":
        try:
            return {"decision": "block", "reason": _decide_prompt(payload, env)}
        except _Allow:
            pass
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                       "additionalContext": _decide_nudge(payload, env)}}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": _decide(payload, env)}}


def main():
    try:
        output = _output(_read_stdin(), os.environ)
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
