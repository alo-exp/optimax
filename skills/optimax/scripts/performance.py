"""Stdlib controller for one canonical project and explicit user.

All durable state is one versioned CSV. flock on the project directory (POSIX)
or msvcrt locking on a per-project file in the user profile cache (Windows)
serializes cooperating controllers; fsync and atomic rename publish updates
without lock or state sidecars in the project. Requires a local filesystem;
Windows controllers must share the same resolved profile with a writable cache.
Network filesystems are unsupported. The trusted host resolves exact model IDs, discovers supported
rungs, dispatches natively, and independently reviews actual execution receipts.
This engine never launches agents or changes native/global model settings.

adopt_policy() or the first successful prepare appends ordered v1-to-v2-to-v3-to-v4-to-v5-to-v6-to-v7
policy events (one row per step; skipping a version is invalid). A ledger created by 0.7.6 starts on
v7 even before any adoption row. Historical rows
retain their original ordinal semantics. V2 retires old Executor tracks; v3
preserves compatible Executor epochs/windows and retires old Advisor tracks. V4
preserves Executor and Codex Advisor tracks and retires Claude Advisor tracks. V5
preserves every Codex track, epoch and window and retires all Claude Executor and
Claude Advisor tracks (the two Claude ladders changed). At adoption the replay
remembers each retired Claude track by (platform, role, tier); the next prepare for
such a key starts a fresh epoch with reason policy_migrated at the mapped v5 rung
(ladder.V4_TO_V5_STEPS), raised to the tier or consultation floor and moved up to
the next supported rung if unavailable, never down. policy_migrated is not a
performance promotion: its window is empty and previous_epoch is the retired
epoch. Only the first track created after retirement is policy_migrated; a tier
with no retired track starts initial. Replay strictly re-derives it. A v4 Claude
run assessed after adoption is excluded as policy_changed; Codex runs stay
eligible. Optimax versions before 0.7.1 cannot read a ledger containing the v4-to-v5 adoption row.
V6 keeps the v5 ladders and lineages, so every track, epoch and window survives except
business_doc, which merged into design. At the v5-to-v6 adoption each platform's
business_doc source (the live business_doc track, else a pending retired one) is removed
and, unless a live design track already exists for that platform (which wins), remembered
as the retired source of its design track. Pending v4-to-v5 retirements survive the
adoption, so a ledger adopting v4 through v6 in one prepare still migrates Claude tracks.
The next prepare for design starts a fresh policy_migrated epoch, not a promotion, whose
step maps from the source (a Claude v4 source through V4_TO_V5_STEPS, every other source
unchanged); a business_doc source at its own old floor starts at the design floor, so
Codex drops from Sol XHigh to Sol High while Codex above the floor keeps its rung. A
business_doc run assessed after adoption is excluded as policy_changed, and prepare
rejects business_doc under v6. Optimax versions before 0.7.4 cannot read a ledger
containing the v5-to-v6 adoption row.
New Advisors carry per-consultation advice levels, not complexity tiers.
Assessments apply each prepared run's context floor.
Status never adopts. Explicit on returns unapplied orchestrator suggestions.

0.7.6 changes input handling, refusals and output only; it adds no stored ledger key and changes no stored
meaning, so on a ledger that has not adopted v7 and does not start on v7 and whose recorded roots
are in the reading host's own path syntax, 0.7.4 and 0.7.5 controllers replay its ledgers
identically; versions before 0.7.6 cannot read a ledger that has adopted v7 or starts on v7. The
controller works on the primary checkout (like the guard), so --root at a subdirectory or
linked worktree is normalized and reported as root_normalized_from (sync and reconcile keep following
the checkout they are given; --exact-root uses --root verbatim, refused for on and prepare away from the
primary). Lock waits give up after
OPTIMAX_LOCK_TIMEOUT seconds (default 15, 1-120). Model ids and efforts are matched to the stored spelling
(case and vendor prefix, not snapshot dates) before storage. A damaged ledger is reported with its file, row, line
and reason and a read-only `doctor` command; `doctor --repair` keeps the longest valid prefix after saving a
copy. `off` works whenever the ledger's header line is intact: on a healthy ledger it only appends one well-formed
row; on a damaged one the file is first cut before the first row that does not validate (or after the last parseable
row when CSV cannot parse the tail), the longer file saved as <ledger>.corrupt-<time>, so `doctor --repair` cannot
drop the off row again (a damaged first row has nothing to cut back to: the row is appended); a header-only ledger
also gets its metadata row; the row takes the user spelling the ledger already holds; a byte order mark is dropped
even when the session is already off. With a damaged
header it says to run `doctor --repair` and then `off` again. A ledger recorded at a Windows or POSIX root of the other
system is read as a moved project (`relocate`), not as damage. A session another user's ledger already holds is
not recorded under a second user without --allow-second-user.
`abandon <run_id> [--reason TEXT]` closes a run that will never be assessed with an ordinary assessment row (score 0,
verified false, the run's own model and effort, execution id `abandoned-<run_id>:<target>`, or the old
`abandoned-<run_id>` with `--no-helper-id`), so replay excludes it as `unverified`.
prepare/assess/import-history/relocate read their JSON from a file, from stdin (`-`) or from
`--json`; a file inside model-perf/ is refused. status/on report `pending_runs` (this session and generation, no
assessment yet) and, for an on session, ready-to-fill `prepare_template`, `prepare_advisor_template` and
`assess_template` commands in the stdin form. `--user` is optional (default `auto`): Optimax uses OPTIMAX_USER, the
ledger already holding the session, the project's saved id (`identity.json`, written by `on`; `on --pin-user` replaces
it), a project or user activation record, then the user id of the machine's GitHub or GitLab login, and asks the
user once only when none exists or when an existing un-synced ledger belongs to another id (never from a ledger just
because it is the only one in model-perf/). Every result carries `user`, `user_source` and, when relevant, `user_note`
(output only, never stored). prepare on Codex adds `guard_trust_notice` unless the hook entry exists.

A ledger tracked by git in this repository is bound to its repository, not its
path. The `sync` command, enabled per project by a committed `.optimax/team.json` with
`"sync": "on"`, commits (and with --push, reconciles against the remote default branch and
pushes) only the exact ledger path; hooks never sync.
"""
import argparse
from contextlib import contextmanager, ExitStack, nullcontext
import csv
import ctypes
from datetime import datetime, timedelta, timezone
import errno
try:
    import fcntl
except ImportError:  # Windows: lock a per-project file in the profile cache
    fcntl = None
    import msvcrt
import fnmatch
import hashlib
from html import unescape
import inspect
import io
import json
import ntpath
import os
from pathlib import Path
import posixpath
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
from time import monotonic as _monotonic
import uuid
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

# Match a ceiling supported by both older C-long and newer Py_ssize_t codecs.
_CSV_FIELD_LIMIT = min(sys.maxsize, (1 << (ctypes.sizeof(ctypes.c_long) * 8 - 1)) - 1)
_CSV_READER_CODE = """
import csv
import io
import json
import sys
csv.field_size_limit(int(sys.argv[1]))
lenient = len(sys.argv) > 2
stream = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", newline="",
                          errors="surrogateescape" if lenient else "strict")
reader = csv.DictReader(stream, strict=True)
header, rows, lines, first, failure = [], [], [], 1, None
try:
    header = reader.fieldnames or []
    first = reader.line_num
    # A JSON object key cannot preserve the None key DictReader uses for extra columns.
    # For lenient parsing, encode rows as pairs instead.
    for row in reader:
        rows.append(list(row.items()) if lenient else row)
        lines.append(reader.line_num)
except (csv.Error, UnicodeError) as error:
    failure = (len(rows) + 1 if header else None, reader.line_num + 1,
               "invalid CSV: " + " ".join(str(error).splitlines()))
result = [header, rows, lines, first]
if lenient or failure is not None:
    result.append(failure)
print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
"""

try:
    from .ladder import (_FLOORS, _LADDERS, _TRACK_FIELDS, _validate_fields, ADVICE_FLOORS, CONTEXTUAL_ADVISOR_POLICIES,
                         FIFTH_POLICY_VERSION, SIXTH_POLICY_VERSION, FOURTH_POLICY_VERSION, NEXT_POLICY, POLICY_VERSION, V4_TO_V5_STEPS, _migrated_step, accept, advisor_template, executor_template, family_history, model_revert, model_values_ok, track_ladder,
                         parse_timestamp, policy, policy_lineage, recommend)
    from .session_policy import advisor_context, execution_contract, orchestrator_recommendation
    from .instruction_audit import audit_instructions
    from . import activation, receipt
    from . import ladder as _ladder_module
    from .run_identity import RUN_ID, abandoned_target, model_key as _model_key, normalize_effort as _normalize_effort, valid_task_name
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ladder import (_FLOORS, _LADDERS, _TRACK_FIELDS, _validate_fields, ADVICE_FLOORS, CONTEXTUAL_ADVISOR_POLICIES,
                        FIFTH_POLICY_VERSION, SIXTH_POLICY_VERSION, FOURTH_POLICY_VERSION, NEXT_POLICY, POLICY_VERSION, V4_TO_V5_STEPS, _migrated_step, accept, advisor_template, executor_template, family_history, model_revert, model_values_ok, track_ladder,
                        parse_timestamp, policy, policy_lineage, recommend)
    from session_policy import advisor_context, execution_contract, orchestrator_recommendation
    from instruction_audit import audit_instructions
    import activation
    import ladder as _ladder_module
    import receipt
    from run_identity import RUN_ID, abandoned_target, model_key as _model_key, normalize_effort as _normalize_effort, valid_task_name

SCHEMA_VERSION = "2"
_REPLACE_ATTEMPTS, _REPLACE_PAUSE = 8, 0.05  # about 1.4 s of waiting in all
_OWNER_REASON = "ledger holds user %s, not %s (the same id in another letter case)"
_OWNER_REMEDY = "Nothing is wrong with the file: rerun with --user %s"
_BOM = b"\xef\xbb\xbf"
_BOM_REASON = "a byte order mark (EF BB BF) precedes the ledger header"
_BOM_HINT = ("this version does not read a byte order mark in front of the header: `off` drops it (a copy is "
             "saved), and doctor --repair strips it and keeps every row (a copy is saved)")
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")  # same rule as activation.py and dispatch_guard.py
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")  # same rule as dispatch_guard.py and activation.py
_DEVICE_NAMES = frozenset(("con", "prn", "aux", "nul") + tuple("com%d" % n for n in range(10))
                          + tuple("lpt%d" % n for n in range(10)))  # Windows opens these instead of a file
PROJECTIONS = ("platform", "role", "tier", "run_id", "epoch")
FIELDS = ("schema_version", "sequence", "timestamp", "event_type", "user_id", *PROJECTIONS, "data")
LEGACY_FIELDS = tuple(field for field in FIELDS if field != "tier")
SESSION_SOURCES = ("explicit", "auto:project", "auto:env", "auto:user")
SCOPES = ("project", "user")
EVENT_TYPES = {"metadata", "session", "transition", "launch", "assessment", "legacy_import", "policy_adoption", "advisor_context", "relocation"}


def _string(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        raise ValueError(label + " must be a nonempty string of at most 4096 characters")

def _shell_word(value):
    """One path as a single shell word for a printed command: the same rule as the hook's commands
    (activation._shell_path), so a Windows path with $ or a backtick gets the placeholder, not a broken line."""
    return activation._shell_path(value, "<path>", windows=sys.platform == "win32")


def _discards_session_rows(session, discarded, retained_rows):
    """Whether a damaged-ledger cut discards a row that touches `session`.

    A discarded session or launch row touches the session when its data names
    the session, or when its data cannot be parsed (a session or launch row
    whose data cannot be parsed may be this session's). A discarded assessment
    row touches it when its run_id column belongs to a run of this session,
    whether that launch is in the discarded tail or in the retained rows. The
    run_id is read from the row's run_id column (the launch projection of an
    assessment row), so it needs no data parsing.
    """
    session_runs = set()
    for rows in (discarded, retained_rows):
        for row in rows:
            if row.get("event_type") != "launch":
                continue
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError, RecursionError):
                continue
            if isinstance(data, dict) and data.get("session") == session and isinstance(data.get("run_id"), str):
                session_runs.add(data["run_id"])
    for row in discarded:
        event_type = row.get("event_type")
        if event_type in ("session", "launch"):
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError, RecursionError):
                return True
            if isinstance(data, dict) and data.get("session") == session:
                return True
            if not isinstance(data, dict):
                return True
        elif event_type == "assessment":
            if row.get("run_id") in session_runs:
                return True
    return False


def _dispatch_compatible(session):
    """Whether `session` passes the session-id grammar `prepare`, the guard and `receipt.py` accept."""
    return isinstance(session, str) and _SESSION_ID.fullmatch(session) is not None and set(session) != {"."}


def _session_id(value):
    """A session id the dispatch guard and the receipt command also accept; anything else would be switched on
    here and never guarded there."""
    _string(value, "session")
    if not _dispatch_compatible(value):
        raise ValueError("session must be 1 to 128 characters: letters, digits and . _ : - (not only dots)")

def _validate_mode(platform, mode):
    if mode not in ("direct", "codex-ultra", "claude-ultracode"):
        raise ValueError("invalid mode")
    if mode != "direct" and not mode.startswith(platform + "-"):
        raise ValueError("mode must match platform")


def _validate_model_values(models):
    """Every value of a prepare request's `models` is a model id string, also those of families no rung uses."""
    if isinstance(models, dict) and not model_values_ok(models):
        for family, value in models.items():
            _string(value, "models[%s]" % family)


def _validate_capabilities(validation, models):
    selection = recommend(validation)
    if not isinstance(models, dict):
        raise ValueError("models must map logical family to resolved exact model ID")
    track = validation["track"]
    ladders, _ = policy(validation.get("policy_version", POLICY_VERSION))
    ladder = track_ladder(validation.get("policy_version", POLICY_VERSION), track["platform"], track["role"], track["tier"])
    families = list(dict.fromkeys(ladder[step][0] for step in validation["available_steps"]))
    missing = [family for family in families if family not in models]
    if missing:
        raise ValueError("models must resolve every available family; missing: " + ", ".join(missing))
    for family in families:
        _string(models[family], "exact model ID")
    return selection



_MISSING = object()


def _assessment_problems(request):
    """What is wrong with the score and verified values that were given (a missing one is a gap, not a problem)."""
    problems = []
    if request["score"] is not _MISSING and (type(request["score"]) is not int or not 0 <= request["score"] <= 5):
        problems.append("score must be an integer from 0 to 5")
    if request["verified"] is not _MISSING and type(request["verified"]) is not bool:
        problems.append("verified must be a boolean")
    return problems


def _validate_assessment_request(request):
    for field in ("run_id", "effective_model_id", "effective_effort", "execution_id"):
        _string(request[field], field)
    problems = _assessment_problems(request)
    if problems:
        raise ValueError("; ".join(problems))


_UNVERIFIED_NOTICE = ("This run was recorded with verified false, so it does not count toward model choice. Tell the "
                      "user the run could not be verified. Get the helper's receipt with the receipt_command of "
                      "`status` before assessing the next run.")
_ASSESS_FIELDS = ("run_id", "score", "effective_model_id", "effective_effort", "execution_id", "verified")
_RECEIPT_FIELDS = ("effective_model_id", "effective_effort", "execution_id")


def _names(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _assessment_gaps(request):
    """The assess fields that are missing, or that are not usable strings, in declaration order."""
    gaps = []
    for field in _ASSESS_FIELDS:
        value = request[field]
        if value is _MISSING:
            gaps.append(field)
        elif field in ("run_id", *_RECEIPT_FIELDS):
            try:
                _string(value, field)
            except ValueError:
                gaps.append(field)
    return gaps


_SINCE_PLACEHOLDER = "<launch timestamp minus one day, ISO 8601 UTC with Z>"


def _since_text(launched):
    """`--since` value for a Codex receipt: one day before the launch row's timestamp, ISO 8601 UTC with Z. The
    receipt looks only at today and yesterday unless told where to start. A launch time that cannot be read, or
    none, gives the placeholder naming the form."""
    try:
        start = _parse_timestamp(launched) - timedelta(days=1)
    except (TypeError, ValueError, OverflowError):
        return _SINCE_PLACEHOLDER
    return start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _receipt_commands(platforms, session, run_id, windows=None, launched=None):
    """The receipt.py command of each platform, as the Stop, prepare and template texts spell it (the dispatch
    guard prints the same forms). An id that starts with a dash goes in the `--flag=value` form, so it is never
    read as another option. The Codex command ends with `--since` one day before `launched` (the run's launch
    row timestamp), or with the placeholder naming that form when the launch is not known. A session
    `receipt.py` refuses (a legacy id) is never printed: Claude takes `--agent-id` alone, which globs
    every session, and Codex leaves `--parent-thread` for the parent's thread id."""
    windows = sys.platform == "win32" if windows is None else windows
    script = activation._shell_path(Path(__file__).resolve().with_name("receipt.py"),
                                    "<skill scripts dir>/receipt.py", windows=windows)
    legacy = isinstance(session, str) and bool(session) and not _dispatch_compatible(session)
    session = (activation._shell_path(session, "<session>", windows=windows)
               if isinstance(session, str) and session else "<session>")
    marker = run_id[:12] if isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{12,}", run_id) else "<run_id first 12>"
    joint = "=" if session.startswith("-") or session.startswith('"-') else " "
    if legacy:
        claude = "--agent-id <agentId>"
        codex_session, codex_joint = "<parent thread id>", " "
    else:
        claude = "--agent-id <agentId> --session-id%s%s" % (joint, session)
        if isinstance(run_id, str) and RUN_ID.fullmatch(run_id):
            run_flag = "--run-id=" if run_id.startswith("-") else "--run-id "
            claude = "--session-id%s%s %s%s" % (joint, session, run_flag, run_id)
        codex_session, codex_joint = session, joint
    commands = {"claude": "python3 -I -B %s claude %s" % (script, claude),
                "codex": "python3 -I -B %s codex --parent-thread%s%s --task-name /root/ox_%s --since %s"
                         % (script, codex_joint, codex_session, marker, _since_text(launched))}
    return [commands[platform] for platform in platforms]


def _session_argument(session, windows=None):
    """`--session <id>` as one shell-safe argument text; `--session=<id>` when the id starts with a dash, because the
    controller's parser would otherwise read the id as another option."""
    if not isinstance(session, str) or not session:
        return "--session <session>"
    word = activation._shell_path(session, "<session>", windows=windows)
    return ("--session=%s" if session.startswith("-") else "--session %s") % word


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _windows_argument(text):
    """`text` as one command-line argument for a Windows program (CommandLineToArgvW quoting)."""
    quoted, backslashes = ['"'], 0
    for character in text:
        if character == "\\":
            backslashes += 1
            continue
        quoted.append("\\" * (backslashes * 2 + 1) + '"' if character == '"' else "\\" * backslashes + character)
        backslashes = 0
    quoted.append("\\" * (backslashes * 2) + '"')
    return "".join(quoted)


def _parse_timestamp(text):
    """Timezone-aware datetime of a stored timestamp, in the offset it was written in. It is the ladder's grammar
    (ladder.parse_timestamp), so the controller and the ladder accept exactly the same forms on Python 3.9 to 3.15;
    anything else is a ValueError, including forms only newer Pythons read (compact dates, week dates, a naive time)."""
    return parse_timestamp(text)


def _absolute_root(path):
    """True for a normalized absolute path in either system's syntax: a recorded Windows root is not damage on
    POSIX and the reverse. Judged by text only; whether it is this project is decided by git or the directory."""
    if not isinstance(path, str) or not path or "\0" in path:
        return False
    if posixpath.isabs(path):
        return posixpath.normpath(path) == path
    drive = re.match(r"[A-Za-z]:\\", path) or re.match(r"\\\\[^\\]+\\[^\\]+", path)
    return drive is not None and ntpath.normpath(path) == path


class LedgerError(ValueError):
    """A ledger the controller cannot accept. `reason` is the bare cause; `sequence` the offending
    row (1 = metadata; None when the whole file, such as its header, is at fault)."""

    def __init__(self, message, sequence=None, reason=None, owner=None, owner_also=None):
        super().__init__(message)
        self.sequence = sequence
        self.reason = message if reason is None else reason
        self.owner = owner  # the user spelling the ledger holds, when only the letter case differs from --user
        self.owner_also = owner_also  # the same spelling, when the ledger is damaged beyond it


def _csv_damage(message, line=None):
    """The ValueError of a ledger that is not parseable CSV (a torn tail, a stray quote). It stays a plain
    ValueError (callers match its type); `csv_damage` marks it for `off` and `line` is where the bad row starts."""
    error = ValueError(message)
    error.csv_damage, error.line = True, line
    return error


class _Rows(list):
    """Parsed ledger rows. `lines[i]` is the CSV reader's line_num after row i (None when unknown);
    `origin` is "working" for the project ledger, so only its errors name the file."""
    lines = None
    origin = None
    first = 1  # the CSV reader's line_num after the header


def _start_line(ends, first, sequence):
    """The line row `sequence` (1 = metadata) starts on, given the end line of each row and of the header: a row of
    several lines (a quoted field with a line break) is named where it starts, like an unparseable one."""
    return (ends[sequence - 2] if sequence >= 2 else first) + 1


def _read_ledger_csv(stream=None, *, lenient_bytes=None):
    if lenient_bytes is None:
        try:
            return _read_native_csv(stream)
        except csv.Error as error:
            line = error.ledger_line
            stream.seek(0)  # Reuse the guarded descriptor, never its path.
        fed = None
        try:
            stream.fileno()
        except (OSError, ValueError, AttributeError):
            stream.buffer.seek(0)
            fed = stream.buffer.read()
    else:
        fed = lenient_bytes
    args = [sys.executable, "-I", "-c", _CSV_READER_CODE, str(_CSV_FIELD_LIMIT)]
    if lenient_bytes is not None:
        args.append("lenient")
    with subprocess.Popen(args, stdin=stream if fed is None else subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          shell=False, close_fds=True) as process:
        try:
            output, _ = process.communicate(fed)
        except BaseException:
            process.kill()
            process.wait()
            raise
        if process.returncode:
            if lenient_bytes is not None:
                raise ValueError("invalid isolated ledger CSV response")
            raise _csv_damage("invalid ledger CSV near line %d" % line, line)
    if lenient_bytes is not None:
        return json.loads(output)
    return _decode_isolated_csv(output)


def _read_native_csv(stream):
    try:
        reader = csv.DictReader(stream, strict=True)
        header = tuple(reader.fieldnames or ())
        rows = _Rows()
        rows.lines = []
        rows.first = reader.line_num
        for row in reader:
            rows.append(row)
            rows.lines.append(reader.line_num)
        return header, rows
    except csv.Error as error:
        error.ledger_line = reader.line_num + 1  # The bad row starts after the last good one.
        raise


def _decode_isolated_csv(output):
    try:
        payload = json.loads(output.decode("utf-8"))
    except (UnicodeError, ValueError, AttributeError):
        raise ValueError("invalid isolated ledger CSV response") from None
    if isinstance(payload, list) and len(payload) == 5:
        failure = payload[4]
        if (isinstance(failure, list) and len(failure) == 3
                and (failure[0] is None or type(failure[0]) is int)
                and type(failure[1]) is int and isinstance(failure[2], str)):
            sequence, line, reason = failure
            location = "line %d" % line if sequence is None else "sequence %d, line %d" % (sequence, line)
            raise _csv_damage("%s (%s)" % (reason, location), line)
    if (not isinstance(payload, list) or len(payload) != 4
            or not isinstance(payload[0], list)
            or any(not isinstance(field, str) for field in payload[0])
            or not isinstance(payload[1], list)
            or any(not isinstance(row, dict)
                   or any(value is not None and not isinstance(value, str)
                          and not (field == "null" and isinstance(value, list)
                                   and all(isinstance(item, str) for item in value))
                          for field, value in row.items())
                   for row in payload[1])
            or not isinstance(payload[2], list) or len(payload[2]) != len(payload[1])
            or any(type(number) is not int for number in payload[2]) or type(payload[3]) is not int):
        raise ValueError("invalid isolated ledger CSV response")
    rows = _Rows(payload[1])
    for row in rows:
        if isinstance(row.get("null"), list):
            row[None] = row.pop("null")  # JSON's spelling of the DictReader extra-column key
    rows.lines, rows.first = payload[2], payload[3]
    return tuple(payload[0]), rows


def _write_ledger_csv(stream, rows, *, write_header=True):
    # The parser counts decoded characters, excluding CSV quoting and encoding.
    field_limit = _CSV_FIELD_LIMIT
    for field in FIELDS:
        if len(field) > field_limit:
            raise ValueError(f"CSV header field {field} exceeds parser field limit {field_limit}")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    if write_header:
        writer.writeheader()
    for row in rows:
        serialized = dict(row, data=_json(row["data"]))
        for field in FIELDS:
            value = serialized[field]
            if len("" if value is None else str(value)) > field_limit:
                raise ValueError(f"CSV event field {field} exceeds parser field limit {field_limit}")
        writer.writerow(serialized)

def _legacy_payload(rows):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("legacy rows must be a list of objects")
    pending, seen = [rows], set()
    while pending:
        value = pending.pop()
        if isinstance(value, (dict, list, tuple)) and id(value) not in seen:
            seen.add(id(value))
            if isinstance(value, dict):
                if any(not isinstance(key, str) for key in value):
                    raise ValueError("legacy JSON object keys must be strings")
                pending.extend(value.values())
            else:
                pending.extend(value)
    try:
        payload = _json(rows)
    except RecursionError:
        raise ValueError("legacy rows are nested too deeply") from None
    return payload, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _validate_consultation(platform, consultation, advice_level, policy_version=None):
    """Re-derive a consultation with the ladder of the policy that recorded it (default current)."""
    if not isinstance(consultation, dict):
        raise ValueError("invalid stored consultation")
    purpose, complexity, needed = (consultation[field] for field in ("purpose", "complexity", "needed"))
    expected = dict(advisor_context(platform, complexity, purpose, needed, policy_version),
                    purpose=purpose, complexity=complexity, needed=needed)
    actual = {field: consultation[field] for field in expected}
    if (_json(actual) != _json(expected) or not expected["consult"]
            or ADVICE_FLOORS[advice_level] < expected["starting_step"]):
        raise ValueError("invalid stored consultation")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _key(track):
    return (track["platform"], track["role"], track["tier"])


def _family_model_ids(rows, track, family):
    """The ids this track (platform, role, tier) stored for one model family, oldest first, one per transition or
    launch. Both store the whole `models` map (a launch can change a family the track is not running), so a
    family the track no longer runs keeps its history. The one history in
    `ladder.family_history` over the rows' payloads, so `prepare`, status
    and the guard all read the same ids."""
    return family_history((row["data"] for row in rows
                           if row["event_type"] in ("transition", "launch")), _key(track), family)


_CODEX_HOOK_EVENTS = ("session_start", "pre_tool_use", "stop", "user_prompt_submit")
_CODEX_HOOK_KEY = re.compile(
    r'^[ \t]*\[?[ \t]*hooks\.state\.[ \t]*"optimax@([^":\n]+):hooks/hooks\.json:(session_start|pre_tool_use|stop|user_prompt_submit):[^"\n]*"',
    re.MULTILINE)
_CODEX_CONFIG_LIMIT = 2 << 20
GUARD_SELF_TEST_TASK = "ox_guard_selftest"
GUARD_SELF_TEST_EXPECT = "Optimax guard active"
GUARD_TRUST_NOTICE = ("Tell the user now. In-session /hooks may show Trusted while the runtime refuses; start a new "
                      "Codex session and approve in the startup review.")
_SELF_TEST_STEP = (
    "Required next step, the Codex guard self-test: spawn one helper named `%s` and expect it to be denied "
    "with a message containing `%s`. That denial confirms only this PreToolUse call. If the helper starts, "
    "check OPTIMAX_GUARD, OPTIMAX_AUTOACTIVATE, the enabled session and project root, and hook delivery "
    "before diagnosing trust. If approval is needed, ask the user to approve in a new Codex session."
    % (GUARD_SELF_TEST_TASK, GUARD_SELF_TEST_EXPECT))


def _plugin_marketplace(script=None):
    """The marketplace this running plugin was installed from, read from its path
    (`.../plugins/cache/<marketplace>/optimax/<version>/...`), or None when the path does not say."""
    location = Path(__file__ if script is None else script)
    for candidate in (Path(os.path.abspath(location)), location.resolve()):
        parts = candidate.parts
        for index in range(len(parts) - 3):
            if (parts[index:index + 2] == ("plugins", "cache") and parts[index + 3] == "optimax"
                    and re.fullmatch(r'[^\s":/\\]+', parts[index + 2])):
                return parts[index + 2]
    return None


def codex_guard_trust(env=None, script=None):
    """Output-only probe of whether Codex has entries for the Optimax hooks of this install.

    Reads at most 2 MiB of `$CODEX_HOME/config.toml` (default `~/.codex/config.toml`) with one regex for
    `[hooks.state."optimax@<marketplace>:hooks/hooks.json:<event>:..."]` keys of the four hooks (session_start,
    pre_tool_use, stop, user_prompt_submit). Never writes, never recomputes Codex's hash. `guard_trust` is about the dispatch guard
    (the pre_tool_use hook): "untrusted" (no entry for this install, also when the config file does not exist),
    "unverified" (an entry exists; only the self-test can prove the hook runs) or "unknown" (the file cannot be
    read). `hooks_trust` gives the same for each of the four hooks and the text names the ones without an entry.
    Never reports a hook as trusted. When the plugin path names its marketplace (`script`, default this file), only
    entries of that marketplace count; otherwise any marketplace's entry counts as unverified and the text says it
    cannot tell which install it belongs to.
    """
    env = os.environ if env is None else env
    marketplace = _plugin_marketplace(script)
    others, entries = [], {}
    path = None
    try:
        base = Path(env["CODEX_HOME"]).expanduser() if env.get("CODEX_HOME") else Path.home() / ".codex"
        path = base / "config.toml"
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("config is not a regular file")
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("config is not a regular file")
            if info.st_size > _CODEX_CONFIG_LIMIT:
                raise ValueError("larger than %d bytes, not scanned" % _CODEX_CONFIG_LIMIT)
            data = stream.read(_CODEX_CONFIG_LIMIT + 1)
            if len(data) > _CODEX_CONFIG_LIMIT:
                raise ValueError("larger than %d bytes, not scanned" % _CODEX_CONFIG_LIMIT)
            text = data.decode("utf-8", "replace")
        listed = set(_CODEX_HOOK_KEY.findall(text))
        entries = {event: any(name == marketplace or marketplace is None for name, kind in listed if kind == event)
                   for event in _CODEX_HOOK_EVENTS}
        others = sorted({name for name, kind in listed if kind == "pre_tool_use" and name != marketplace})
    except FileNotFoundError:
        # No config file: Codex has trusted nothing, which is an answer, not an unknown.
        entries = {event: False for event in _CODEX_HOOK_EVENTS}
        state, detail = "untrusted", "no Codex config at %s, so no hook is trusted" % path
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        state, detail = "unknown", "could not read the Codex config (%s)" % " ".join(str(error).splitlines())[:200]
    else:
        found = entries["pre_tool_use"]
        state = "unverified" if found else "untrusted"
        if found:
            detail = ("an optimax pre_tool_use hook entry exists in %s, but its trust hash is not verified here"
                      % path)
            if marketplace is None:
                detail += ("; this run cannot tell which Optimax install (marketplace) it belongs to: the entries "
                           "found are for %s, so the install running here may be a different one"
                           % ", ".join(others))
        elif others:
            detail = ("this install comes from marketplace %s, but the only optimax pre_tool_use hook entries in %s "
                      "are for %s" % (marketplace, path, ", ".join(others)))
        else:
            detail = "no optimax@%s:hooks/hooks.json:pre_tool_use entry in %s" % (marketplace or "<marketplace>", path)
    if state == "untrusted":
        lead = ("Codex has not trusted the Optimax PreToolUse hook (%s), so the dispatch guard is not running. "
                % detail)
    elif state == "unverified":
        lead = ("Codex lists an Optimax PreToolUse hook (%s). The guard may still be inactive, for example "
                "after an Optimax upgrade changed the hook. " % detail)
    else:
        lead = "Cannot tell whether Codex trusts the Optimax hook (%s). " % detail
    missing = [event for event in _CODEX_HOOK_EVENTS if entries and not entries[event] and event != "pre_tool_use"]
    if missing and state == "unverified":
        names = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " and " + missing[-1]
        lead += ("There is no entry for the %s hook%s: trust %s too in the startup review (the SessionStart hook "
                 "supplies activation context and reminders but cannot enable a session, the Stop hook reminds about "
                 "unassessed runs, the UserPromptSubmit hook checks "
                 "review prompts). "
                 % (names, "s" if len(missing) > 1 else "", "them" if len(missing) > 1 else "it"))
    advice = ("Ask the user to start a new Codex session, review the \"Hooks need review\" prompt and press `t` "
              "to trust the Optimax hooks. Trusting from /hooks inside a running session can show Trusted while "
              "that session still does not run them: a new Codex session is required. ")
    hooks = {event: ("unknown" if state == "unknown" else "unverified" if entries.get(event) else "untrusted")
             for event in _CODEX_HOOK_EVENTS}
    return dict(guard_trust=state, hooks_trust=hooks,
                guard_trust_instruction=lead + (advice if state != "unverified" or missing else "") + _SELF_TEST_STEP,
                guard_self_test=dict(required=True, task_name=GUARD_SELF_TEST_TASK,
                                     expect_deny_containing=GUARD_SELF_TEST_EXPECT, instruction=_SELF_TEST_STEP))


def _projection(data):
    attribution = data.get("attribution", data)
    return {field: "" if attribution.get(field) is None else attribution[field]
            for field in PROJECTIONS}


# ---------------------------------------------------------------- git sync helpers
# Sync is enabled per project only (0.6.0): a `.optimax/team.json` with "sync": "on" committed
# unchanged in HEAD. OPTIMAX_AUTOACTIVATE=0 and then OPTIMAX_SYNC=0 disable it first;
# OPTIMAX_SYNC=1 and the retired personal consent files never enable it (activation.sync_state).
SYNC_FLAG_RETIRED = (
    "--sync was retired in Optimax 0.6.0: ledger sync is enabled per project by committing "
    ".optimax/team.json with \"sync\": \"on\" (for example {\"schema\":1,\"sync\":\"on\"}); "
    "OPTIMAX_SYNC=0 opts you out")
SYNC_COMMIT_MESSAGE = "optimax: update model-perf ledger"
LINKED_WORKTREE_NOTE = ("%s is a linked worktree. The ledger that records a session (`on` and its prepared runs) lives in "
                        "the primary checkout; sync and reconcile here act on this worktree's own committed copy of it, "
                        "which does not hold that session. To sync it, run the command with --root %s (the primary "
                        "checkout %s).")
_WORKTREE_NOTE_REASONS = ("session_not_on", "nothing_to_commit", "no_ledger")
ROOT_NOT_PRIMARY = ("sync and reconcile act on one git checkout, and the --root given is a subdirectory, not a "
                    "checkout; run them with --root set to %s")
SYNC_PROTECTED = ("main", "master", "trunk", "release/*")
PUBLICATION_NOTICE = (
    "Optimax sync commits this model-perf ledger to git. Its user id, session ids, run ids, model ids, "
    "efforts and scores become part of this repository's history and are visible to everyone who can "
    "read the repository or its pushed branches; removing them later requires rewriting history.")
_PUSH_BACKOFF = (2, 4, 8, 16)
_GIT_QUERY_TIMEOUT = 15
_GIT_INDEX_TIMEOUT = 60
_GIT_COMMIT_TIMEOUT = 600
_GIT_NETWORK_TIMEOUT = 180
# Variables that would point git at a different repository, index or object store, or
# change how a pathspec matches (an inherited GIT_ICASE_PATHSPECS would widen it).
_GIT_REDIRECTS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX",
                  "GIT_GLOB_PATHSPECS", "GIT_ICASE_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_LITERAL_PATHSPECS")
# Environment-supplied configuration keys that could disable hooks; sync never bypasses hooks.
# include.* and includeIf.* entries are dropped too, because an included file could set them.
# Other environment configuration (for example url.*.insteadOf and credential settings that
# cloud hosts inject through GIT_CONFIG_COUNT) is kept, or pushes there would break.
_HOOK_CONFIG_KEYS = ("core.hookspath",)
# Never retry these: rejections, hook refusals and client (4xx) errors.
_NO_RETRY = re.compile(r"failed to push some refs|hook declined|\[rejected\]|\[remote rejected\]"
                       r"|pre-push hook|returned error: 4[0-9][0-9]|http 4[0-9][0-9]", re.IGNORECASE)
# Matched only on git's own `fatal:` / `error:` lines, never on arbitrary hook output.
_NETWORK_FAILURE = re.compile(
    r"could not resolve|temporary failure in name resolution|name or service not known"
    r"|connection (?:timed out|reset|refused|closed)|operation timed out"
    r"|failed to connect|network is unreachable|no route to host"
    r"|early eof|unexpected disconnect|ssl_error|gnutls|tls connection"
    r"|returned error: 5[0-9][0-9]|http 5[0-9][0-9]|broken pipe", re.IGNORECASE)


class _GitResult:
    __slots__ = ("returncode", "stdout", "stderr")

    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr

    def text(self):
        return self.stdout.decode("utf-8", "replace").strip()


def _hook_config_key(key):
    """True for environment config that sets hooksPath directly or pulls in another file."""
    key = key.strip().lower()
    return key in _HOOK_CONFIG_KEYS or key.startswith(("include.", "includeif."))


def _hooks_overridden(root):
    """Reason string when hooks would not run normally under the sync environment, else None.

    After filtering, asks git itself (`config --show-scope --get-all core.hooksPath`). A
    command-scope value (environment or -c), or a global one from an inherited
    GIT_CONFIG_GLOBAL other than the default ~/.gitconfig, means the caller's environment
    redirects hooks; sync refuses instead of committing or pushing with hooks bypassed.
    Repository, system and the user's own global settings are the user's configuration.
    """
    shown = _git(root, "config", "--show-scope", "--get-all", "core.hooksPath")
    if shown.returncode not in (0, 1):
        return "cannot inspect core.hooksPath: " + _git_diagnostic(shown.stderr)
    inherited = os.environ.get("GIT_CONFIG_GLOBAL")
    custom_global = False
    if inherited is not None:
        try:
            default = (Path.home() / ".gitconfig").resolve()
            custom_global = Path(inherited).resolve() != default
        except (OSError, RuntimeError, ValueError):
            custom_global = True
    for line in shown.text().splitlines():
        scope = line.split("\t", 1)[0].strip()
        if scope == "command" or (scope == "global" and custom_global):
            return "core.hooksPath is set by %s-scope configuration from the environment" % scope
    return None


def _git_environment(literal):
    source = os.environ
    env = {key: value for key, value in source.items()
           if key not in _GIT_REDIRECTS and key not in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")
           and not key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    try:
        count = int(source.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        count = 0
    kept = 0
    for index in range(max(0, min(count, 4096))):
        key, value = source.get("GIT_CONFIG_KEY_%d" % index), source.get("GIT_CONFIG_VALUE_%d" % index)
        if key is None or value is None or _hook_config_key(key):
            continue
        env["GIT_CONFIG_KEY_%d" % kept], env["GIT_CONFIG_VALUE_%d" % kept] = key, value
        kept += 1
    if kept:
        env["GIT_CONFIG_COUNT"] = str(kept)
    parameters = source.get("GIT_CONFIG_PARAMETERS")
    if parameters and not any(marker in parameters.lower() for marker in (*_HOOK_CONFIG_KEYS, "include")):
        env["GIT_CONFIG_PARAMETERS"] = parameters  # dropped whole when it could disable hooks
    env["GIT_TERMINAL_PROMPT"] = "0"
    if literal:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


def _git(root, *args, timeout=_GIT_QUERY_TIMEOUT, network=False, literal=True, stdin=None):
    """Run git in `root` without a shell; never raises for git failures or a missing git.

    `literal` treats every pathspec literally via GIT_LITERAL_PATHSPECS. Commands that run
    hooks (commit, push) pass literal=False so hooks see ordinary pathspec semantics, and
    then name the ledger with `:(literal)` magic instead.
    """
    env = _git_environment(literal)
    if network:
        env["LC_ALL"] = "C"  # stable messages for network-failure classification
    try:
        done = subprocess.run(["git", "-C", str(root), *args],
                              input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                              timeout=timeout, shell=False, close_fds=True)
    except FileNotFoundError:
        return _GitResult(None, b"", "git executable not found")
    except subprocess.TimeoutExpired:
        return _GitResult(None, b"", "git timed out after %d seconds" % timeout)
    except OSError as error:
        return _GitResult(None, b"", str(error))
    return _GitResult(done.returncode, done.stdout, done.stderr.decode("utf-8", "replace"))


def _network_failure(result, push=False):
    """True only for a failure that looks like the network, judged from git's own lines."""
    if result.returncode is None:
        # A timed-out push may be a hung pre-push hook; never repeat it.
        return not push and "timed out" in result.stderr
    if _NO_RETRY.search(result.stderr):
        return False
    return any(line.lower().startswith(("fatal:", "error:")) and _NETWORK_FAILURE.search(line)
               for line in (item.strip() for item in result.stderr.splitlines()))


def _detail(text, limit=600):
    return " ".join(str(text).split())[-limit:]


def _git_diagnostic(text):
    if not text:
        return ""
    # Use the installed plugin's shared sanitiser, not an ambient module on sys.path.
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "context-stack" / "scripts" / "stack_redact.py"
    spec = importlib.util.spec_from_file_location("_optimax_stack_redact", path)
    redactor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(redactor)
    return redactor.safe_diagnostic(text)


def team_committed(primary, payload):
    """None when `.optimax/team.json` is committed in HEAD with exactly `payload`, else a reason.

    `primary` is the checkout being synced (a linked worktree is checked in its own HEAD).
    `team_unverified`: git is unavailable or that directory is not its git toplevel;
    `team_not_committed`: HEAD has no regular file at that path (an index entry alone never
    counts); `team_symlink`: HEAD records it as a symbolic link; `team_modified`: the working
    file differs from the committed blob. Read-only git queries with timeouts.
    """
    top = _git(primary, "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return "team_unverified"
    try:
        if not activation.same_path(Path(top.stdout.decode("utf-8").strip()).resolve(strict=True),
                                    Path(primary).resolve(strict=True)):
            return "team_unverified"
    except (OSError, UnicodeError, ValueError, RuntimeError):
        return "team_unverified"
    listed = _git(primary, "-c", "core.fsmonitor=false", "ls-tree", "-z", "HEAD", "--", activation.TEAM_PATH)
    if listed.returncode is None:
        return "team_unverified"
    entries = [entry for entry in listed.stdout.split(b"\0") if entry]
    if listed.returncode != 0 or len(entries) != 1:
        return "team_not_committed"
    meta, _, name = entries[0].partition(b"\t")
    fields = meta.split()
    if name != activation.TEAM_PATH.encode("ascii") or len(fields) != 3 or fields[1] != b"blob":
        return "team_not_committed"
    if fields[0] == b"120000":
        return "team_symlink"
    if fields[0] not in (b"100644", b"100755"):
        return "team_not_committed"
    blob = _git(primary, "cat-file", "blob", fields[2].decode("ascii", "replace"))
    if blob.returncode != 0:
        return "team_unverified"
    return None if blob.stdout == payload else "team_modified"


def sync_gate(root, env=None, home=None):
    """Return (enabled, reason, details) for ledger git sync.

    `reason` is `team` when enabled, else `kill_switch`, `sync_off` or `sync_disabled`;
    `details` lists further reason codes (see `activation.sync_state`).
    """
    state = activation.sync_state(root, env=env, home=home, team_check=team_committed)
    return state["enabled"], state["reason"], list(state["details"])


def _protected_reason(branch, default, env):
    if default is not None and branch == default:
        return "default_branch"
    extra = [item.strip() for item in str(env.get("OPTIMAX_SYNC_PROTECTED", "")).split(",") if item.strip()]
    if any(fnmatch.fnmatchcase(branch, pattern) for pattern in (*SYNC_PROTECTED, *extra)):
        return "protected_branch"
    return None


_DAMAGED_LEDGER_LIMIT = 64 << 20
_SURROGATE = re.compile("[\udc80-\udcff]")
_HOLDER_FILES = 256
_HOLDER_BUDGET = 2.5
_LOCK_DEFAULT_TIMEOUT = 15
_LOCK_POLL = 0.05
_LOCK_NOTICE_AFTER = 2.0


def _lock_timeout(env=None):
    """Seconds to wait for the project lock: OPTIMAX_LOCK_TIMEOUT clamped to 1-120, default 15."""
    raw = (os.environ if env is None else env).get("OPTIMAX_LOCK_TIMEOUT")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _LOCK_DEFAULT_TIMEOUT
    if value != value or value in (float("inf"), float("-inf")):
        return _LOCK_DEFAULT_TIMEOUT
    value = min(120, max(1, value))
    return int(value) if value == int(value) else value


def _open_without_following(path, flags, dir_fd=None):
    """os.open that never follows a symlink: O_NOFOLLOW where the system has it, else an explicit lstat first (a
    missing file still raises FileNotFoundError, as open would)."""
    if not getattr(os, "O_NOFOLLOW", 0):
        if stat.S_ISLNK(os.lstat(path, dir_fd=dir_fd).st_mode):
            raise ValueError("ledger paths must not be symlinks")
    if dir_fd is None:
        return os.open(path, flags)
    return os.open(path, flags, dir_fd=dir_fd)


def _file_contains(path, needles, chunk=1 << 20, dir_fd=None):
    """True when any of `needles` (bytes) occurs in the regular file at `path`; never follows a symlink."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = _open_without_following(path, flags, dir_fd=dir_fd)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return False
        keep, tail = max(len(item) for item in needles) - 1, b""
        while True:
            block = stream.read(chunk)
            if not block:
                return False
            window = tail + block
            if any(item in window for item in needles):
                return True
            tail = window[-keep:] if keep else b""


class _Access:
    """Directory bindings owned by one locked transaction."""

    def __init__(self, root_fd, guards):
        self.root_fd = root_fd
        self.guards = guards
        self.directory_present = False
        self.ledger_present = False
        self.directory_fd = None
        self.directory_identity = None
        self.namespace_confirmed = False


class _Chain:
    """Ledger rows together with the replayed state of exactly those rows (see Engine._try_append)."""

    def __init__(self, engine, rows):
        self.rows = rows
        self.state = engine._state(rows)

    def checkpoint(self):
        return list(self.rows), self.state

    def rollback(self, checkpoint):
        self.rows[:], self.state = checkpoint[0], checkpoint[1]


class Engine:
    """Reserve settings and record independently reviewed execution receipts."""

    def __init__(self, root, user):
        if not isinstance(user, str) or not _SAFE_ID.fullmatch(user) or \
                ("." in user and user.split(".")[0].casefold() in _DEVICE_NAMES):
            raise ValueError("user must be an explicit safe user ID (letters, digits, _, ., -; for a dotted id the "
                             "part before the first dot is not a Windows device name such as con, aux, nul, com1 "
                             "or lpt1)")
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("root must be an existing project directory")
        self.user = user
        self.directory = self.root / "model-perf"
        self.path = self.directory / (user + "-model-perf.csv")
        self._root_identity = self.root.stat()

    @contextmanager
    def _locked(self, create=True):
        """Hold the project lock. `create=False` (a read-only command) never creates the Windows lock file."""
        if fcntl is None:
            with self._locked_windows(create):
                with self._transaction(None) as access:
                    yield access
            return
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            self._poll_lock(lambda: fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB),
                            lambda error: isinstance(error, BlockingIOError)
                            or error.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK),
                            time.sleep)
            self._check_root_identity(descriptor)
            self._safe_paths()
            self._check_root_identity(descriptor)
            with self._transaction(descriptor) as access:
                yield access
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _poll_lock(self, attempt, busy, pause):
        """Retry a non-blocking lock attempt every 50 ms while `busy(error)`.

        Prints `waiting for the project lock...` to stderr once after 2 s and gives up after
        OPTIMAX_LOCK_TIMEOUT seconds (default 15) so a stuck controller cannot hang every command.
        """
        timeout = _lock_timeout()
        started, noticed = _monotonic(), False
        while True:
            try:
                return attempt()
            except OSError as error:
                if not busy(error):
                    raise
            elapsed = _monotonic() - started
            if elapsed >= timeout:
                raise ValueError("project lock busy for %gs: another Optimax controller command is running "
                                 "for %s. Retry; if it persists: ps aux | grep performance.py"
                                 % (timeout, self.root))
            if not noticed and elapsed >= _LOCK_NOTICE_AFTER:
                noticed = True
                print("waiting for the project lock...", file=sys.stderr, flush=True)
            pause(_LOCK_POLL)

    @contextmanager
    def _locked_windows(self, create=True):
        # Directories cannot be opened or locked on Windows, and a sidecar in the
        # project would alter the ledger directory, so lock outside the project.
        digest = hashlib.sha256(str(self.root).lower().encode("utf-8")).hexdigest()[:32]
        # Keep one namespace across processes with different temp environments.
        # Retain lock files: unlinking can split active locks across file objects.
        lock_directory = Path.home() / ".optimax" / "locks"
        lock_path = lock_directory / (digest + ".lock")
        if not create and not lock_path.exists():
            # A reader creates nothing: with no lock file no writer has run here, and ledger writes are atomic.
            with self._windows_directory_guard(self.root):
                self._check_root_identity()
                self._safe_paths()
                yield
            return
        with activation._writer_runtime().open_append(lock_path, root=Path.home()) as stream:
            def attempt():
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            # errno.EACCES is CRT lock contention; time is looked up per call (tests replace it).
            self._poll_lock(attempt, lambda error: error.errno == errno.EACCES,
                            lambda interval: time.sleep(interval))
            try:
                with self._windows_directory_guard(self.root):
                    self._check_root_identity()
                    self._safe_paths()
                    yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)

    def _safe_paths(self):
        for path in (self.directory, self.path):
            if path.is_symlink():
                raise ValueError("ledger paths must not be symlinks")
        if self.directory.exists() and not self.directory.is_dir():
            raise ValueError("model-perf must be a directory")
        if self.path.exists() and not stat.S_ISREG(self.path.stat().st_mode):
            raise ValueError("ledger must be a regular file")

    def _check_root_identity(self, root_fd=None):
        if isinstance(root_fd, _Access):
            root_fd = root_fd.root_fd
        current = os.lstat(self.root)
        if (not stat.S_ISDIR(current.st_mode)
                or not os.path.samestat(current, self._root_identity)
                or (root_fd is not None and not os.path.samestat(current, os.fstat(root_fd)))):
            raise ValueError("project root changed during transaction")

    @contextmanager
    def _transaction(self, root_fd):
        with ExitStack() as guards:
            access = _Access(root_fd, guards)
            self._check_root_identity(root_fd)
            if sys.platform != "win32" or self.directory.exists():
                try:
                    self._bind_directory(access)
                except FileNotFoundError:
                    self._check_root_identity(root_fd)
            yield access

    def _bind_directory(self, access):
        access.directory_fd = access.guards.enter_context(self._directory_guard(access.root_fd))
        access.directory_identity = (os.fstat(access.directory_fd) if access.directory_fd is not None
                                     else os.lstat(self.directory))
        access.directory_present = True

    def _check_access(self, access):
        self._check_root_identity(access.root_fd)
        if access.directory_present:
            directory = self.directory.name if access.root_fd is not None else self.directory
            current = os.stat(directory, dir_fd=access.root_fd, follow_symlinks=False)
            if (not stat.S_ISDIR(current.st_mode)
                    or not os.path.samestat(current, access.directory_identity)):
                raise ValueError("ledger directory changed during transaction")

    @contextmanager
    def _directory_guard(self, root_fd=None):
        self._check_root_identity(root_fd)
        if sys.platform != "win32":
            directory = self.directory.name if root_fd is not None else self.directory
            descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=root_fd)
            try:
                yield descriptor
            finally:
                os.close(descriptor)
            return
        with self._windows_directory_guard(self.directory):
            yield None

    @contextmanager
    def _windows_directory_guard(self, directory):
        # A no-delete-sharing handle pins the directory's name on Windows.
        if sys.platform != "win32":
            yield None
            return
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                       wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.GetFileInformationByHandleEx.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL

        class AttributeTagInfo(ctypes.Structure):
            _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]

        handle = kernel.CreateFileW(str(directory), 0x80, 0x3, None, 3, 0x02200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise OSError("cannot guard ledger directory")
        try:
            info = AttributeTagInfo()
            if not kernel.GetFileInformationByHandleEx(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError("cannot inspect ledger directory")
            if info.FileAttributes & 0x400 or not info.FileAttributes & 0x10:
                raise ValueError("ledger directory must be a directory without reparse points")
            yield None
        finally:
            kernel.CloseHandle(handle)

    def _check_directory_identity(self, descriptor, root_fd=None):
        self._check_root_identity(root_fd)
        directory = self.directory.name if root_fd is not None else self.directory
        current = os.stat(directory, dir_fd=root_fd, follow_symlinks=False)
        if not stat.S_ISDIR(current.st_mode) or not os.path.samestat(current, os.fstat(descriptor)):
            raise ValueError("ledger directory changed during mutation")

    def _load(self, root_fd=None, expected_root=None):
        if not isinstance(root_fd, _Access):
            with self._transaction(root_fd) as access:
                return self._load(access, expected_root)
        access = root_fd
        self._check_access(access)
        if not access.directory_present:
            return []
        with nullcontext(access.directory_fd) as directory_fd:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            try:
                if directory_fd is None:
                    descriptor = _open_without_following(self.path, flags)
                else:
                    descriptor = _open_without_following(self.path.name, flags, directory_fd)
            except FileNotFoundError:
                self._check_root_identity(root_fd)
                return []
            with os.fdopen(descriptor, "r", newline="", encoding="utf-8") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("ledger must be a regular file")
                access.ledger_present = True
                try:
                    header, rows = _read_ledger_csv(stream)
                except UnicodeDecodeError as error:
                    # Keep the exception type; the message gains the file, the line and the remedy.
                    raise self._undecodable(descriptor, error) from None
                except ValueError as error:
                    # An unparseable CSV is diagnosed by doctor, never repaired in place (`off` can still be
                    # recorded after the longest parseable prefix, see _lenient_off).
                    raise _csv_damage("%s (ledger %s). %s" % (error, self.path, self._remedy()),
                                      getattr(error, "line", None)) from None
        rows.origin = "working"
        rows, bound = self._validate_rows(header, rows)
        self._check_project_binding(rows, bound, expected_root)
        return rows

    def _check_project_binding(self, rows, bound, expected_root=None):
        if not activation.same_path(bound, str(self.root) if expected_root is None else expected_root):
            # A git-tracked ledger is bound to its repository, not its path. Never
            # applied to an explicit relocation origin, and never written as a row.
            if expected_root is not None or not (self._same_directory(bound) or self._git_bound(rows)):
                if expected_root is not None:
                    raise ValueError("ledger project binding mismatch: the given from_root %s does not match "
                                     "the ledger's bound root %s" % (expected_root, bound))
                raise ValueError("ledger project binding mismatch: ledger is bound to project root %s, not %s; "
                                 "if this project moved, verify it and run: %s" % (bound, self.root, self._relocate_command(bound)))

    def _same_directory(self, bound):
        """True when the recorded root names this very directory (another spelling, such as a
        different letter case on a case-insensitive volume, is not a move). Read-only."""
        return activation.same_path(bound, self.root)

    def _validate_rows(self, header, rows):
        """Validate parsed CSV rows; return (normalized rows, bound root after relocations)."""
        try:
            return self._validate_rows_raw(header, rows)
        except LedgerError as error:
            raise self._damage(error, rows) from None

    def _validate_rows_raw(self, header, rows):
        header = tuple(header)
        if header not in (FIELDS, LEGACY_FIELDS):
            raise LedgerError("unsupported or corrupt ledger header")
        version = SCHEMA_VERSION if header == FIELDS else "1"
        projections = tuple(field for field in PROJECTIONS if field in header)
        if not rows:
            raise LedgerError("ledger metadata is missing", 1)
        # Only row 1 names the ledger's owner. A later row in another spelling is plain damage (and the twin below,
        # which holds row 1's own spelling, never expands again: a mixed-spelling ledger used to recurse).
        for index, row in enumerate(rows[:1], 1):  # before any row is normalized below
            owner = row.get("user_id")
            if (isinstance(owner, str) and owner != self.user and owner.casefold() == self.user.casefold()
                    and set(row) == set(header)):
                # Only the letter case of the user differs. Keep checking under the spelling the ledger holds, so
                # damage further down is named too and the file is not called healthy.
                try:
                    twin = Engine(self.root, owner)
                except ValueError:
                    twin = None
                found = None if twin is None else twin._first_damage(header, rows)
                if found is None:
                    raise LedgerError(_OWNER_REASON % (owner, self.user), index, owner=owner)
                raise LedgerError(found[1], found[0], owner_also=owner)
        for index, row in enumerate(rows, 1):
            if (set(row) != set(header) or row["schema_version"] != version
                    or row["sequence"] != str(index) or row["user_id"] != self.user
                    or row["event_type"] not in EVENT_TYPES):
                raise LedgerError("unsupported or corrupt ledger event", index)
            try:
                _parse_timestamp(row["timestamp"])
                data = json.loads(row["data"])
                if not isinstance(data, dict):
                    raise ValueError()
                projected = _projection(data)
                if any(projected[field] != row[field] for field in projections):
                    raise ValueError()
                # Normalize only in memory; the next successful mutation commits
                # schema 2 atomically without rewriting historical event data.
                row.update(schema_version=SCHEMA_VERSION, **projected, data=data)
            except (TypeError, ValueError, AttributeError, RecursionError):
                raise LedgerError("corrupt ledger timestamp, projections or event data", index) from None
        metadata_policy = rows[0]["data"].get("policy_version")
        try:
            policy(metadata_policy)
        except ValueError as error:
            raise LedgerError(str(error), 1) from None
        metadata = rows[0]["data"]
        bound = metadata.get("root")
        if (rows[0]["event_type"] != "metadata" or not _absolute_root(bound)
                or metadata != {"root": bound, "user_id": self.user, "policy_version": metadata_policy}):
            raise LedgerError("ledger project, user or policy binding mismatch", 1)
        for index, row in enumerate(rows[1:], 2):
            if row["event_type"] == "metadata":
                raise LedgerError("duplicate ledger metadata", index)
            if row["event_type"] == "relocation":
                data = row["data"]
                target = data.get("to_root")
                if (set(data) != {"from_root", "to_root"} or data["from_root"] != bound
                        or not _absolute_root(target) or target == bound):
                    raise LedgerError("invalid ledger relocation", index)
                bound = target
        return rows, bound

    def _script_command(self, *flags, user=None):
        """The doctor command line to print: quoted so a copy and paste keeps spaces and metacharacters."""
        return "python3 -I -B %s --root %s --user %s %s" % (_shell_word(Path(__file__).resolve()),
                                                           _shell_word(self.root),
                                                           self.user if user is None else user, " ".join(flags))

    def _restore_command(self):
        """Restore from HEAD (not the index), anchored at the project root."""
        return "git -C %s restore --source=HEAD --worktree -- %s" % (
            _shell_word(self.root), self._relative_ledger())

    def _relocate_command(self, bound):
        """The complete relocate command for a ledger recorded at `bound`: one line, quoted for this system.

        On Windows the inline JSON form cannot survive cmd.exe, Git Bash and PowerShell alike (the
        backslash-doubled JSON that CommandLineToArgvW quoting produces is collapsed by Git Bash to
        invalid JSON, and PowerShell does not treat a backslash-quote as an escape), so always print the
        request-file form there: `relocate <request.json>` with the file holding
        `{"from_root": "<bound>"}` (bound itself stays in the binding-mismatch message above). POSIX
        keeps the runnable inline form."""
        if sys.platform == "win32":
            return self._script_command("--session", "optimax-relocate", "relocate", "<request.json>")
        return self._script_command("--session", "optimax-relocate", "relocate", "--json",
                                     shlex.quote(json.dumps({"from_root": bound})))

    def doctor_command(self, repair=False, user=None):
        return self._script_command(*(("--repair",) if repair else ()), "doctor", user=user)

    def _damage(self, error, rows):
        """The error to raise for a damaged ledger: for the project ledger it names the file, the row
        (sequence and the CSV reader's line) and the reason, and ends with the read-only doctor command."""
        if getattr(rows, "origin", None) != "working":
            return error
        place = ["ledger " + str(self.path)]
        lines = getattr(rows, "lines", None)
        if error.sequence is not None:
            place.append("sequence %d" % error.sequence)
            if lines and 0 < error.sequence <= len(lines):
                place.append("line %d" % _start_line(lines, rows.first, error.sequence))
        remedy = self._remedy(error.owner_also) if error.owner is None else _OWNER_REMEDY % error.owner
        if error.owner_also is not None:
            remedy = "The ledger also holds user %s, not %s (rerun with --user %s). %s" % (
                error.owner_also, self.user, error.owner_also, remedy)
        return LedgerError("%s (%s). %s" % (error.reason, ", ".join(place), remedy),
                           error.sequence, error.reason, error.owner, error.owner_also)

    def _remedy(self, owner=None):
        """What to do about a damaged ledger; it ends with the read-only doctor command."""
        return ("Restore the file from git history or a backup, or diagnose it, read-only: %s"
                % (self.doctor_command(user=owner) if owner is not None else self.doctor_command()))

    def _undecodable(self, descriptor, error):
        """UnicodeDecodeError for a ledger that is not UTF-8: same type, now naming the file, line and remedy.

        The line of the first bad byte comes from re-reading the already opened descriptor (never the path).
        """
        line = None
        try:
            os.lseek(descriptor, 0, os.SEEK_SET)
            payload = os.read(descriptor, _DAMAGED_LEDGER_LIMIT)
            payload.decode("utf-8")
        except UnicodeDecodeError as found:
            line = payload.count(b"\n", 0, found.start) + 1
        except OSError:
            pass
        place = "ledger %s" % self.path + ("" if line is None else ", line %d" % line)
        return UnicodeDecodeError(error.encoding, error.object, error.start, error.end,
                                  "%s (%s). %s" % (error.reason, place, self._remedy()))

    def _relative_ledger(self):
        return "model-perf/" + self.path.name

    def _git_bound(self, rows):
        """True when a committed copy of this ledger vouches for `rows` in this repository.

        PROJECTROOT must be the git toplevel, and the exact ledger path must be committed in
        HEAD (or, during a merge, in MERGE_HEAD; an index entry alone never counts). That
        committed ledger must validate for this user, share the working metadata row, and
        its rows must be a prefix of the working rows, so a copied or forged file at a
        tracked path is refused. Read-only subprocesses with timeouts; any failure keeps the
        path binding.
        """
        top = _git(self.root, "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            return False
        try:
            toplevel = Path(top.stdout.decode("utf-8").strip()).resolve(strict=True)
        except (OSError, UnicodeError, ValueError, RuntimeError):
            return False
        if not activation.same_path(toplevel, self.root):
            return False
        relative = self._relative_ledger()
        for revision in ("HEAD", "MERGE_HEAD"):
            if _git(self.root, "rev-parse", "-q", "--verify", revision + "^{commit}").returncode != 0:
                continue
            listed = _git(self.root, "-c", "core.fsmonitor=false", "ls-tree", revision, "--", relative)
            if listed.returncode != 0 or not listed.text():
                continue
            blob = _git(self.root, "cat-file", "blob", revision + ":" + relative, timeout=_GIT_INDEX_TIMEOUT)
            if blob.returncode != 0:
                continue
            try:
                committed, _ = self._parse_ledger_bytes(blob.stdout)
            except ValueError:
                continue
            if len(committed) <= len(rows) and all(
                    self._row_key(old) == self._row_key(new) for old, new in zip(committed, rows)):
                return True
        return False

    def _parse_ledger_bytes(self, payload):
        """Validate ledger bytes obtained from git (another revision or merge stage)."""
        stream = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8", newline="")  # in memory: no temp dir needed
        try:
            header, rows = _read_ledger_csv(stream)
        finally:
            stream.detach()
        rows, bound = self._validate_rows(header, rows)
        self._state(rows)
        return rows, bound

    def _append(self, rows, event_type, data, timestamp=None):
        rows.append(dict(schema_version=SCHEMA_VERSION, sequence=str(len(rows) + 1),
                         timestamp=timestamp or _now(), event_type=event_type, user_id=self.user,
                         **_projection(data), data=data))

    def _initialize(self, rows):
        if not rows:
            self._append(rows, "metadata", {"root": str(self.root), "user_id": self.user,
                                            "policy_version": POLICY_VERSION})

    def _commit(self, rows, root_fd=None):
        if not isinstance(root_fd, _Access):
            with self._transaction(root_fd) as access:
                return self._commit(rows, access)
        access = root_fd
        self._safe_paths()
        self._check_access(access)
        if not access.directory_present:
            directory = self.directory.name if access.root_fd is not None else self.directory
            try:
                os.mkdir(directory, mode=0o700, dir_fd=access.root_fd)
            except FileExistsError:
                raise ValueError("ledger directory appeared during transaction") from None
            self._bind_directory(access)
            try:
                ledger = self.path.name if access.directory_fd is not None else self.path
                os.stat(ledger, dir_fd=access.directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("ledger appeared before initial directory binding")
        self._check_access(access)
        if not access.ledger_present and access.root_fd is not None:
            # Sync the ledger directory's parent before first publication, also
            # when retrying after an earlier attempt left an empty directory.
            os.fsync(access.root_fd)
        with nullcontext(access.directory_fd) as directory_fd:
            if directory_fd is None:
                descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=self.directory)
            else:
                temporary = ".pending-" + uuid.uuid4().hex
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                     0o600, dir_fd=directory_fd)
            try:
                with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as stream:
                    _write_ledger_csv(stream, rows)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._check_access(access)
                if not access.ledger_present:
                    # Publish a complete first ledger without replacing any entry
                    # that appeared after the missing read, including a symlink.
                    if directory_fd is not None:
                        os.link(temporary, self.path.name, src_dir_fd=directory_fd,
                                dst_dir_fd=directory_fd, follow_symlinks=False)
                    elif sys.platform == "win32":
                        # Windows rename fails if the destination already exists.
                        os.rename(temporary, self.path)
                    else:
                        raise OSError("atomic no-replace ledger publication unavailable")
                else:
                    self._replace_file(temporary, directory_fd)
                if directory_fd is not None:
                    os.fsync(directory_fd)
                    access.namespace_confirmed = True
            finally:
                try:
                    if directory_fd is None:
                        os.unlink(temporary)
                    else:
                        os.unlink(temporary, dir_fd=directory_fd)
                except FileNotFoundError:
                    pass
        self._check_access(access)

    def _confirm_mutation_namespace(self, access):
        """Confirm a no-op retry's namespace before acknowledging success."""
        if not access.namespace_confirmed and access.directory_fd is not None:
            self._check_access(access)
            os.fsync(access.directory_fd)
            access.namespace_confirmed = True
        self._check_access(access)

    def _state(self, rows, state=None, first=1):
        try:
            return self._state_raw(rows, state, first)
        except LedgerError as error:
            raise self._damage(error, rows) from None

    @staticmethod
    def _copy_state(state):
        """A copy of a replayed state that the replay can mutate without touching the original: every container
        the replay changes in place is copied (rows and their data are shared; they are never changed)."""
        copy = dict(state)
        for key in ("sessions", "runs", "assessments", "lineage_totals", "retired", "launched"):
            copy[key] = dict(state[key])
        copy["tracks"] = {key: dict(track) for key, track in state["tracks"].items()}
        for key in ("executions", "imports"):
            copy[key] = set(state[key])
        copy["windows"] = {key: dict(window, records=list(window["records"])) for key, window in state["windows"].items()}
        for key in ("epochs", "session_generations"):
            copy[key] = {name: set(items) for name, items in state[key].items()}
        return copy

    def _state_raw(self, rows, state=None, first=1):
        """Replay rows[first:] onto `state` (a fresh state when None, which needs first == 1; otherwise the state
        of rows[:first], which this call changes)."""
        active = rows[0]["data"]["policy_version"] if rows else POLICY_VERSION
        position = None
        if state is None:
            state = dict(sessions={}, tracks={}, runs={}, assessments={}, executions=set(),
                         imports=set(), policy_version=active, windows={}, lineage_totals={}, epochs={},
                         session_generations={}, retired={}, launched={})
        try:
            for index in range(first, len(rows)):
                row = rows[index]
                position = index + 1
                data, event = row["data"], row["event_type"]
                if event == "session":
                    _string(data["session"], "stored session")
                    if type(data["enabled"]) is not bool:
                        raise ValueError("invalid enabled state")
                    _string(data["generation"], "stored generation")
                    # Replay is forward-compatible: any string source (or none) is accepted so a
                    # future source value never makes this version refuse the whole ledger. Only the
                    # write path validates against SESSION_SOURCES; status reports unrecognized
                    # strings as "unknown". A non-string source is corrupt.
                    if "source" in data and type(data["source"]) is not str:
                        raise ValueError("invalid stored session source")
                    previous = state["sessions"].get(data["session"])
                    generations = state["session_generations"].setdefault(data["session"], set())
                    if ((previous is not None and previous["enabled"] == data["enabled"])
                            or data["generation"] in generations):
                        raise ValueError("invalid stored session transition")
                    generations.add(data["generation"])
                    state["sessions"][data["session"]] = data
                elif event == "policy_adoption":
                    target = NEXT_POLICY.get(state["policy_version"])
                    if data != {"from_policy_version": state["policy_version"], "to_policy_version": target} or target is None:
                        raise ValueError("invalid policy adoption")
                    previous = state["policy_version"]
                    state["policy_version"] = target
                    kept = {key: track for key, track in state["tracks"].items()
                            if policy_lineage(previous, track["role"], track["platform"]) ==
                               policy_lineage(target, track["role"], track["platform"])}
                    # Only v4-to-v5 retirements (and what v5-to-v6 carries forward) are migrated;
                    # earlier retirements start fresh.
                    if previous in (FOURTH_POLICY_VERSION, SIXTH_POLICY_VERSION):
                        state["retired"].update({key: track for key, track in state["tracks"].items()
                                             if key not in kept})
                    elif previous != FIFTH_POLICY_VERSION:
                        state["retired"] = {}
                    state["tracks"] = kept
                    if target == SIXTH_POLICY_VERSION:
                        self._merge_business_doc(state)
                elif event == "transition":
                    version = data.get("policy_version", state["policy_version"])
                    if version != state["policy_version"]:
                        raise ValueError("transition policy differs from active policy")
                    ladders, _ = policy(version)
                    recommend({"track": data, "available_steps": data["available_steps"],
                               "assessments": [], "policy_version": version,
                               "advice_level": data.get("advice_level", "medium")})
                    if data["role"] == "advisor" and version in CONTEXTUAL_ADVISOR_POLICIES:
                        if type(data["context_floor"]) is not int or data["context_floor"] != ADVICE_FLOORS[data["advice_level"]] or data["step"] < data["context_floor"]:
                            raise ValueError("invalid stored Advisor context floor")
                    if track_ladder(version, data["platform"], data["role"], data["tier"])[data["step"]] != (data["family"], data["effort"]):
                        raise ValueError("invalid stored transition rung")
                    self._validate_transition(rows, index, data, state, version, ladders)
                    state["tracks"][_key(data)] = dict(data, policy_version=version)
                    state["retired"].pop(_key(data), None)
                elif event == "advisor_context":
                    track = state["tracks"][_key(data)]
                    if (state["policy_version"] not in CONTEXTUAL_ADVISOR_POLICIES
                            or track["role"] != "advisor" or track["epoch"] != data["epoch"]
                            or track.get("advice_level") == data["advice_level"]
                            or type(data["context_floor"]) is not int
                            or data["context_floor"] != ADVICE_FLOORS[data["advice_level"]]
                            or track["step"] < data["context_floor"]):
                        raise ValueError("invalid Advisor context update")
                    track.update(advice_level=data["advice_level"], context_floor=data["context_floor"])
                elif event == "launch":
                    run_id = data["run_id"]
                    if run_id in state["runs"]:
                        raise ValueError("duplicate stored run")
                    track = state["tracks"][_key(data)]
                    if track["epoch"] != data["epoch"]:
                        raise ValueError("launch without current epoch")
                    if type(data["step"]) is not int or any(data[field] != track[field] for field in ("step", "family", "effort", "model_id", "reason", "previous_epoch")):
                        raise ValueError("launch settings differ from epoch")
                    run_policy = data.get("policy_version", track["policy_version"])
                    if policy_lineage(run_policy, data["role"], data["platform"]) != policy_lineage(track["policy_version"], track["role"], track["platform"]):
                        raise ValueError("launch policy differs from epoch")
                    if data["role"] == "advisor" and run_policy in CONTEXTUAL_ADVISOR_POLICIES:
                        if (type(data["context_floor"]) is not int or data["context_floor"] != ADVICE_FLOORS[data["advice_level"]]
                                or data["context_floor"] != track["context_floor"]
                                or data["advice_level"] != track["advice_level"]):
                            raise ValueError("launch Advisor context differs from prepared context")
                    self._validate_launch(data, state, run_policy)
                    state["runs"][run_id] = dict(data, policy_version=run_policy)
                    state["launched"][run_id] = row["timestamp"]
                    track.update(models=data["models"], available_steps=data["available_steps"])
                elif event == "assessment":
                    request = data["request"]
                    _validate_assessment_request(request)
                    run_id = request["run_id"]
                    if run_id not in state["runs"] or run_id in state["assessments"]:
                        raise ValueError("invalid stored assessment run")
                    run = state["runs"][run_id]
                    _validate_fields(data["attribution"], run["policy_version"])
                    if type(data["result"]["eligible"]) is not bool:
                        raise ValueError("invalid stored assessment eligibility")
                    expected = {field: run[field] for field in
                                ("platform", "role", "tier", "step", "model_id", "epoch")}
                    expected.update(run_id=run_id, score=request["score"],
                                    timestamp=data["attribution"]["timestamp"],
                                    verified=not self._exclusions(run, request, state))
                    if "policy_version" in data["attribution"]:
                        expected["policy_version"] = run["policy_version"]
                    if expected != data["attribution"]:
                        raise ValueError("corrupt stored assessment attribution")
                    if (data["result"]["eligible"] != expected["verified"]
                            or data["result"]["exclusions"] != self._exclusions(run, request, state)
                            or data["result"]["run_id"] != run_id):
                        raise ValueError("corrupt stored assessment result")
                    self._ingest_assessment(state, dict(
                        data, attribution=dict(expected, policy_version=run["policy_version"])))
                    self._validate_assessment_transition(rows, index, data, run, state, expected["verified"])
                    state["executions"].add((run["platform"], request["execution_id"]))
                elif event == "legacy_import":
                    _, digest = _legacy_payload(data["rows"])
                    if digest != data["digest"] or digest in state["imports"]:
                        raise ValueError("invalid legacy import digest")
                    state["imports"].add(digest)
        except LedgerError:
            raise
        except (KeyError, TypeError, IndexError, RecursionError):
            raise LedgerError("corrupt ledger event structure", position) from None
        except ValueError as error:
            raise LedgerError(str(error), position) from None
        return state

    @staticmethod
    def _merge_business_doc(state):
        """v5-to-v6: business_doc merged into design. Per platform the business_doc source (the
        live track, else a pending retired one) is removed and becomes the retired source of the
        design track, unless a live design track exists (it wins and the source is dropped)."""
        for platform in ("claude", "codex"):
            business, design = (platform, "executor", "business_doc"), (platform, "executor", "design")
            live, pending = state["tracks"].pop(business, None), state["retired"].pop(business, None)
            source = live if live is not None else pending
            if source is None or design in state["tracks"]:
                continue
            if design in state["retired"]:
                raise ValueError("invalid policy adoption")
            state["retired"][design] = source

    def _validate_launch(self, data, state, run_policy):
        for field in ("run_id", "session", "user_id", "session_generation"):
            _string(data[field], "stored " + field)
        session = state["sessions"].get(data["session"], {})
        if (data["user_id"] != self.user or not session.get("enabled", False)
                or data["session_generation"] != session.get("generation")):
            raise ValueError("invalid stored launch provenance")
        _validate_mode(data["platform"], data["mode"])
        validation = dict(track=data, available_steps=data["available_steps"],
                          assessments=[], policy_version=run_policy,
                          advice_level=data.get("advice_level", "medium"))
        _validate_capabilities(validation, data["models"])
        if (data["step"] not in data["available_steps"]
                or data["models"][data["family"]] != data["model_id"]):
            raise ValueError("stored launch does not match capabilities")
        if "consultation" in data:
            if data["role"] != "advisor" or run_policy not in CONTEXTUAL_ADVISOR_POLICIES:
                raise ValueError("consultation context is Advisor-only")
            _validate_consultation(data["platform"], data["consultation"], data["advice_level"], run_policy)

    def _validate_transition(self, rows, index, data, state, version, ladders):
        key = _key(data)
        previous = state["tracks"].get(key)
        epoch = data["epoch"]
        _string(epoch, "stored transition epoch")
        epochs = state["epochs"].setdefault(key, set())
        retired = state["retired"].get(key)
        if epoch in epochs or (version == POLICY_VERSION and retired is not None and epoch == retired["epoch"]):
            raise ValueError("transition epoch is not fresh")
        epochs.add(epoch)

        models, available = data["models"], data["available_steps"]
        if not isinstance(models, dict):
            raise ValueError("invalid stored models")
        for step in available:
            family = track_ladder(version, data["platform"], data["role"], data["tier"])[step][0]
            _string(models[family], "stored exact model ID")
        if data["model_id"] != models[data["family"]]:
            raise ValueError("stored model does not match resolved family")

        # Assessment transitions were checked against the immediately preceding
        # assessment, including its run-specific Advisor floor.
        prior = rows[index - 1] if index else None
        if prior and prior["event_type"] == "assessment" and prior["data"]["result"]["transition"] is not None:
            return

        role, platform, tier = data["role"], data["platform"], data["tier"]
        advice_level = data.get("advice_level", "medium")
        _, floors = policy(version)
        floor = (ADVICE_FLOORS[advice_level] if role == "advisor" else floors[platform][tier])
        provisional = dict(platform=platform, role=role, tier=tier, step=floor,
                           model_id="validation", epoch="validation")
        validation = dict(track=provisional, available_steps=available, assessments=[],
                          policy_version=version, advice_level=advice_level)
        if previous is None and key in state["retired"]:
            # The first track after retirement is derived from the retired track, never `initial`.
            previous = state["retired"][key]
            step, reason = _migrated_step(previous, tier, floor, available, version, advice_level), "policy_migrated"
        elif previous is None:
            selection = recommend(validation)
            step, reason = selection["selected_step"], "initial"
        elif role == "advisor" and previous["step"] < floor:
            selection = recommend(dict(validation, track=previous))
            step, reason = selection["selected_step"], "context_floor_raised"
        elif previous["step"] in available and models[previous["family"]] != previous["model_id"]:
            step, reason = previous["step"], "model_version_changed"
        else:
            selection = self._recommend(previous, state, available, advice_level)
            if not selection["reset_required"]:
                raise ValueError("unexpected standalone transition")
            step, reason = selection["selected_step"], selection["reason"]
        expected = self._transition_payload(platform, role, tier, step, models, available,
                                            reason, previous, version, advice_level, epoch)
        if "policy_version" not in data:
            del expected["policy_version"]
        if _json(data) != _json(expected):
            raise ValueError("corrupt standalone transition payload")

    def _validate_assessment_transition(self, rows, index, data, run, state, eligible):
        track = state["tracks"].get(_key(run))
        selection = None
        if eligible and track is not None and track["epoch"] == run["epoch"]:
            selection = self._recommend(track, state, advice_level=run.get("advice_level"))
        stored = data["result"]["transition"]
        if not selection or not selection["reset_required"]:
            if stored is not None:
                raise ValueError("unexpected assessment transition")
            return
        following = rows[index + 1] if index + 1 < len(rows) else None
        if (not isinstance(stored, dict) or following is None
                or following["event_type"] != "transition" or _json(stored) != _json(following["data"])):
            raise ValueError("corrupt assessment transition event")
        epoch = stored["epoch"]
        _string(epoch, "stored transition epoch")
        if epoch == track["epoch"]:
            raise ValueError("assessment transition epoch is not fresh")
        expected = self._transition_payload(
            run["platform"], run["role"], run["tier"], selection["selected_step"],
            track["models"], track["available_steps"], selection["reason"], track,
            state["policy_version"], run.get("advice_level", "medium"), epoch)
        if "policy_version" not in stored:
            del expected["policy_version"]
        if _json(stored) != _json(expected):
            raise ValueError("corrupt assessment transition payload")

    def _ingest_assessment(self, state, data):
        record = data["attribution"]
        version = record["policy_version"]
        timestamp = _validate_fields(record, version)
        lineage = policy_lineage(version, record["role"], record["platform"])
        sequence = len(state["assessments"])
        state["assessments"][record["run_id"]] = data
        totals = state["lineage_totals"]
        totals[lineage] = totals.get(lineage, 0) + 1
        if record["verified"]:
            key = (lineage, *(record[field] for field in _TRACK_FIELDS))
            window = state["windows"].setdefault(key, {"count": 0, "records": []})
            window["count"] += 1
            window["records"].append((timestamp, sequence, record))
            window["records"].sort(key=lambda item: (item[0], item[1]))
            del window["records"][:-5]

    def _recommend(self, track, state, available=None, advice_level=None):
        version = track["policy_version"]
        lineage = policy_lineage(version, track["role"], track["platform"])
        key = (lineage, *(track[field] for field in _TRACK_FIELDS))
        window = state["windows"].get(key, {"count": 0, "records": []})
        result = recommend({"track": track, "policy_version": version,
                            "advice_level": advice_level or track.get("advice_level", "medium"),
                            "available_steps": track["available_steps"] if available is None else available,
                            "assessments": [item[2] for item in window["records"]]}, ledger_replay=True)
        result["eligible_count"] = window["count"]
        result["excluded_count"] = state["lineage_totals"].get(lineage, 0) - window["count"]
        return result

    @staticmethod
    def _reported_source(event):
        if event is None or event.get("source") is None:
            return None
        return event["source"] if event["source"] in SESSION_SOURCES else "unknown"

    @staticmethod
    def _unassessed_runs(session, state, latest):
        """This session's runs with no assessment whose session generation is no longer the current one,
        so assessing them can only record `session_disabled_or_changed`."""
        return [dict(run=run_id, role=run["role"], tier=run["tier"], model=run["model_id"])
                for run_id, run in state["runs"].items()
                if run["session"] == session and run_id not in state["assessments"]
                and latest is not None and run["session_generation"] != latest["generation"]]

    @staticmethod
    def _unverified_runs(session, state):
        """This session's runs that were assessed with verified false (output only). A run closed by `abandon`
        is not one of them: it was deliberately closed without a receipt."""
        return [dict(run_id=run_id, role=run["role"], tier=run["tier"], score=data["request"]["score"])
                for run_id, run in state["runs"].items()
                if run["session"] == session and run_id in state["assessments"]
                and (data := state["assessments"][run_id])["request"]["verified"] is False
                and abandoned_target(data["request"]["execution_id"], run_id, run["platform"]) is None]

    @staticmethod
    def _pending_runs(session, state, latest):
        """This session's runs of the current generation that no assessment covers yet (output only).

        Derived from launch and assessment rows only, so no event type or key is added. `age_seconds` is the time since
        the launch row's timestamp.
        """
        if latest is None or not latest["enabled"]:
            return []
        now = _parse_timestamp(_now())
        pending = []
        for run_id, run in state["runs"].items():
            if (run["session"] != session or run_id in state["assessments"]
                    or run["session_generation"] != latest["generation"]):
                continue
            launched = _parse_timestamp(state["launched"][run_id])
            item = dict(run_id=run_id, role=run["role"], tier=run["tier"], family=run["family"],
                        model_id=run["model_id"], effort=run["effort"],
                        age_seconds=max(0, int((now - launched).total_seconds())))
            if run["platform"] == "codex":
                item["task_name_marker"] = "ox_" + run_id[:12]
            pending.append(item)
        return pending

    def _templates(self, session, state, platform=None, windows=None, rows=None):
        """Ready-to-fill prepare and assess commands (output only): the request goes on stdin, so no file is
        written and nothing shared is read. Known models and rungs of the latest run on `platform` are filled
        in; every other value is a `<placeholder>`."""
        windows = sys.platform == "win32" if windows is None else windows
        # QA06-A2-unadopted: `prepare` adopts first, so judge the post-adoption
        # tracks and retired on a copy of the rows (`list(rows)`), adopting
        # first and reading those post-adoption views; nothing is written, so
        # an unadopted ledger is judged exactly as `prepare` will see it. The
        # runs/models printed are unchanged (the adoption rows appended to the
        # copy replay as retirements only, which does not change `runs`).
        if rows is not None and state.get("policy_version") != POLICY_VERSION:
            judged_rows = list(rows)
            try:
                if self._adopt_policy(judged_rows, state):
                    state = self._state(judged_rows)
                    rows = judged_rows
            except (ValueError, KeyError, TypeError, IndexError):
                # A copy that cannot be adopted/replayed cannot be judged
                # post-adoption (e.g. an invalid adoption sequence): keep the
                # stored state, exactly as before this fix. (`LedgerError`
                # is a `ValueError` subclass, so a corrupt copy also lands
                # here rather than failing `status`.)
                pass
        runs = list(state["runs"].values())
        if platform is None:
            platform = next((run["platform"] for run in reversed(runs) if run["session"] == session), None)

        def quote(text, placeholder):
            return activation._shell_path(text, placeholder, windows=windows)

        unknown_steps = "[<supported rung indices>]"

        def known_advisor():
            # Runs are oldest first, as stored; the shared ladder helper applies the one
            # Advisor-template rule (newest current Advisor run, else the latest run's
            # models only when they cover the full Advisor ladder, else placeholders),
            # so an older run's models are never prefilled for a level they cannot fill.
            # The Advisor track view cases 1 and 2 judge against (QA10-A4-advisor,
            # r7exh/F-C1a-1): (step, current ids, history over every family any row
            # of the track ever stored) for a live track, ("retired", source) for a
            # retired-only track (no revert check, exactly as `prepare`), or None
            # when it cannot be proved -- so a printed model id the track already
            # left leaves its level out, in case 2 as in case 1. Without `rows` no
            # view is built (state-only callers keep the historical checks alone).
            # `state`/`rows` here are the post-adoption copy `_templates` built when
            # the ledger was unadopted, so a v6 track shows as retired, exactly as
            # `prepare` sees it after adopting.
            advisor_runs = [run for run in runs if run["platform"] == platform and run["role"] == "advisor"]
            view = "absent"
            if rows is not None and platform in ("claude", "codex"):
                key = (platform, "advisor", None)
                source = state.get("tracks", {}).get(key)
                if source is not None:
                    stored = source.get("models") if isinstance(source.get("models"), dict) else {}
                    families = set(stored)
                    if isinstance(source.get("family"), str):
                        families.add(source["family"])
                    for _row in rows:
                        if _row["event_type"] not in ("transition", "launch"):
                            continue
                        _data = _row["data"]
                        if (_data.get("platform"), _data.get("role"), _data.get("tier")) != (platform, "advisor", None):
                            continue
                        _stored = _data.get("models")
                        if isinstance(_stored, dict):
                            families.update(_stored)
                        if isinstance(_data.get("family"), str):
                            families.add(_data["family"])
                    current_ids, history = {}, {}
                    for family in families:
                        ids = _family_model_ids(rows, source, family)
                        if not ids:
                            continue
                        history[family] = ids
                        current_ids[family] = (source.get("model_id") if family == source.get("family")
                                               and isinstance(source.get("model_id"), str) else ids[-1])
                    view = (source.get("step"), current_ids, history)
                elif state.get("retired", {}).get(key) is not None:
                    view = ("retired", state["retired"][key])
                else:
                    view = "absent"
            models, steps, levels, complexities = advisor_template(advisor_runs, platform, POLICY_VERSION, view)
            return (_json(models), (_json(steps) if steps is not None else unknown_steps),
                    levels, complexities)

        def track_views(executor_runs):
            # The track views cases 1 and 2 judge against: the printed steps of
            # the newest current ordinary run when there is one (case 1's rung
            # check), else every supported rung (case 2 judges only the printed
            # models, never the rung for placeholder steps). Each offered tier
            # (`low`, `medium`, `high`, `design`) maps to (current step, current
            # ids per family, history per family) for a live track on this
            # ledger, or ("retired", source) for a tier with only a retired
            # track, or None when the tier cannot be proved (its revert check
            # then leaves it out; in case 1 its rung check does too). A live
            # track contributes its step, its stored models and the
            # `_family_model_ids` history of every family any row of the track
            # ever stored; a tier with only a retired track contributes the
            # step `_migrated_step` lands on with the printed steps (judged by
            # the rung check) and a retired view, so no revert check fires on
            # it, exactly as `prepare` exempts a retired track (None when that
            # migration raises, as `prepare` then refuses the tier as printed).
            # A fresh tier is absent, offered as `prepare` accepts it. Without
            # `rows` no view is built (state-only callers keep the historical
            # checks alone). `state`/`rows` here are the post-adoption copy
            # `_templates` built when the ledger was unadopted (see above), so
            # a v6 track shows as retired with no revert check, exactly as
            # `prepare` sees it after adopting.
            if rows is None or platform not in ("claude", "codex"):
                return None, None
            printed = None
            for run in reversed(executor_runs):
                if run.get("policy_version") == POLICY_VERSION and run.get("tier") != "design":
                    printed = run.get("available_steps")
                    break
            steps_view, views = {}, {}
            for tier in ("low", "medium", "high", "design"):
                key = (platform, "executor", tier)
                track = state.get("tracks", {}).get(key)
                source = track
                if source is None:
                    source = state.get("retired", {}).get(key)
                    if source is None:
                        continue  # fresh tier: absent from the view, offered as `prepare` accepts it
                    try:
                        floor = _FLOORS[platform][tier]
                        step = _migrated_step(source, tier, floor,
                                              printed if printed is not None
                                              else list(range(len(track_ladder(
                                                  POLICY_VERSION, platform, "executor", tier)))),
                                              POLICY_VERSION, "medium")
                    except (ValueError, KeyError, TypeError, IndexError):
                        steps_view[tier] = None
                        views[tier] = None
                        continue
                else:
                    step = source.get("step")
                steps_view[tier] = step
                if track is None:
                    # Only a retired track: build its view as retired, through
                    # `accept`'s form, so the template applies no revert check
                    # to it (the migrated step above still judges the rung).
                    views[tier] = ("retired", source)
                    continue
                stored = source.get("models") if isinstance(source.get("models"), dict) else {}
                current_ids, history = {}, {}
                # Every family any row of this track ever stored, not only the
                # stored map's: `prepare` judges every requested family against
                # all rows, so a family dropped from the map still reverts (r7el/F-C1a-1).
                families = set(stored)
                if isinstance(source.get("family"), str):
                    families.add(source["family"])
                for _row in rows:
                    if _row["event_type"] not in ("transition", "launch"):
                        continue
                    _data = _row["data"]
                    if (_data.get("platform"), _data.get("role"), _data.get("tier")) != (platform, "executor", tier):
                        continue
                    _stored = _data.get("models")
                    if isinstance(_stored, dict):
                        families.update(_stored)
                    if isinstance(_data.get("family"), str):
                        families.add(_data["family"])
                for family in families:
                    ids = _family_model_ids(rows, source, family)
                    if not ids:
                        continue
                    history[family] = ids
                    current_ids[family] = (source.get("model_id") if family == source.get("family")
                                           and isinstance(source.get("model_id"), str) else ids[-1])
                views[tier] = (step, current_ids, history)
            return steps_view, views

        def known_executor():
            # Runs are oldest first, as stored; the shared ladder helper applies the one
            # Executor-template rule (newest current ordinary run, else the latest run's
            # models for exactly the tiers they can fill, else placeholders), so a design
            # or older-policy run's models are never paired with an ordinary tier.
            executor_runs = [run for run in runs if run["platform"] == platform and run["role"] == "executor"]
            steps_view, views = track_views(executor_runs)
            models, steps, tiers = executor_template(executor_runs, platform, POLICY_VERSION,
                                                     steps_view, views)
            return _json(models), (_json(steps) if steps is not None else unknown_steps), tiers

        def prefix(name):
            return "python3 -I -B %s --root %s --user %s %s %s" % (
                quote(str(Path(__file__).resolve()), "<path>"), quote(str(self.root), "<project-root>"),
                quote(self.user, "<user>"), _session_argument(session, windows), name)

        def body_of(fields):
            return "{" + ",".join('"%s":%s' % pair for pair in fields) + "}"

        def command(name, fields):
            body, base = body_of(fields), prefix(name) + " -"
            if windows:
                return "@'\n%s\n'@ | %s" % (body, base)
            return "%s <<'EOF'\n%s\nEOF" % (base, body)

        def one_line(name, fields):
            """The headless form: one command, the request inline, no heredoc and no `;`."""
            body = body_of(fields)
            if windows:
                if "%" in body:
                    return "%s <request.json>" % prefix(name)
                return "%s --json --%% %s" % (prefix(name), _windows_argument(body))
            return "%s --json %s" % (prefix(name), shlex.quote(body))

        label = json.dumps(platform) if platform else '"<claude|codex>"'
        models, steps, tiers = known_executor()
        executor_fields = [("platform", label), ("role", '"executor"'), ("tier", json.dumps(tiers)),
                           ("models", models), ("available_steps", steps)]
        models, steps, levels, complexities = known_advisor()
        advisor_fields = [("platform", label), ("role", '"advisor"'), ("advice_level", json.dumps(levels)),
                          ("purpose", '"<planning|design|execution>"'),
                          ("complexity", json.dumps(complexities)), ("needed", "<true|false>"),
                          ("models", models), ("available_steps", steps)]
        assess_fields = [("run_id", '"<run_id>"'), ("score", "<integer 0-5>"),
                         ("effective_model_id", '"<model id from the receipt>"'),
                         ("effective_effort", '"<effort from the receipt>"'),
                         ("execution_id", '"<agent or thread id>"'), ("verified", "<true|false>")]
        # A recorded legacy id that is not dispatch-compatible would be refused by `prepare`, the
        # guard and `receipt.py`, so status prints no prepare or receipt template for it; `assess`
        # only labels the session, so its templates stay.
        if not _dispatch_compatible(session):
            return dict(assess_template=command("assess", assess_fields), assess_json_template=one_line("assess", assess_fields))
        platforms = [platform] if platform in ("claude", "codex") else ["claude", "codex"]
        receipt = " or ".join(_receipt_commands(platforms, session, None, windows))
        return dict(
            prepare_template=command("prepare", executor_fields),
            prepare_advisor_template=command("prepare", advisor_fields),
            assess_template=command("assess", assess_fields),
            prepare_json_template=one_line("prepare", executor_fields),
            prepare_advisor_json_template=one_line("prepare", advisor_fields),
            assess_json_template=one_line("assess", assess_fields),
            receipt_command=receipt,
            assess_instruction=(
                "Before `assess`, get the helper's receipt with receipt_command (fill in the helper's agent id or "
                "task name) and copy effective_model_id, effective_effort and execution_id from its output. "
                "Set verified only after independently checking the work. "
                "For a finished helper without a recoverable receipt, tell the user: requested-only attribution. "
                "Use abandon; do not invent assess fields. Pass the known helper ID (--agent-id on Claude or "
                "--task-name on Codex). Use --no-helper-id only if no helper can be identified; on Claude Code it "
                "records no agent ID to match, so it cannot block follow-ups by helper ID, but on Codex a root "
                "message carrying the reservation token can still be denied even when abandon stored no target. "
                "In a headless or one-command-per-call shell use the *_json_template commands: one "
                "command, no heredoc, no `;`." + (" Windows one-line templates are for PowerShell only; "
                "if the filled JSON contains %, or in another shell, use a request file instead. "
                "Windows stdin templates are PowerShell here-strings; in Git Bash use "
                "`prepare - <<'EOF'` or `assess - <<'EOF'` with the JSON in the heredoc, or a request file instead."
                if windows else "")))

    def _status(self, session, state, platform=None, rows=None):
        tracks = []
        for _, track in sorted(state["tracks"].items()):
            result = self._recommend(track, state)
            tracks.append(dict(track, eligible_count=result["eligible_count"],
                               window_run_ids=result["window_run_ids"], average=result["average"]))
        latest = state["sessions"].get(session)
        notices = {}
        unassessed = self._unassessed_runs(session, state, latest)
        if unassessed and not latest["enabled"]:
            notices["pending_runs_now_ineligible"] = unassessed
            notices["pending_runs_hint"] = (
                "these runs were prepared before the session was turned off; assess now records them as "
                "ineligible (session_disabled_or_changed). Assess pending runs before turning the session off.")
        elif unassessed:
            notices["stale_runs"] = unassessed
            notices["stale_runs_hint"] = (
                "these runs were prepared before the session was last turned off and on again; assess now "
                "records them as ineligible (session_disabled_or_changed).")
        unverified = self._unverified_runs(session, state)
        if unverified:
            notices["unverified_runs"] = unverified
            notices["unverified_runs_count"] = len(unverified)
            notices["unverified_runs_hint"] = (
                "these runs of this session were assessed with verified false (no receipt or no confirmed settings), "
                "so they do not count toward model choice. Tell the user which runs they are. For the next runs, get "
                "the helper's receipt with receipt_command before `assess`.")
        if platform == "codex":
            notices.update(codex_guard_trust())
        enabled = state["sessions"].get(session, {}).get("enabled", False)
        if enabled:
            notices.update(self._templates(session, state, platform, rows=rows))
        notices["pending_runs"] = self._pending_runs(session, state, latest)
        return dict(notices, enabled=enabled,
                    session_state="unset" if latest is None else ("on" if latest["enabled"] else "off"),
                    source=self._reported_source(latest),
                    activation=activation.resolve(self.root, team_check=team_committed),
                    session=session, user_id=self.user, root=str(self.root), ledger=str(self.path),
                    policy_version=state["policy_version"], tracks=tracks,
                    pending_migrations=[dict(platform=key[0], role=key[1], tier=key[2],
                                             from_epoch=track["epoch"], from_step=track["step"])
                                        for key, track in sorted(state["retired"].items(),
                                                                 key=lambda item: tuple(map(str, item[0])))],
                    execution_contract=execution_contract(state["sessions"].get(session, {}).get("enabled", False)))

    def relocate(self, from_root):
        """Record an explicitly verified project move without rewriting history."""
        if not _absolute_root(from_root) or activation.same_path(from_root, self.root):
            raise ValueError("from_root must be a different absolute normalized path")
        with self._locked() as root_fd:
            rows = self._load(root_fd, from_root)
            if not rows:
                raise ValueError("ledger metadata is missing")
            self._state(rows)
            self._append(rows, "relocation", {"from_root": self._bound_root(rows), "to_root": str(self.root)})
            self._commit(rows, root_fd)
        return {"from_root": from_root, "to_root": str(self.root)}

    def status(self, session, platform=None):
        _string(session, "session")
        with self._locked(create=False) as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            if session not in state["sessions"]:
                _session_id(session)
            return self._status(session, state, platform, rows)

    # ------------------------------------------------------------ damaged ledgers (doctor, lenient off)
    def _read_ledger_bytes(self, access):
        """Read a damaged ledger for a bounded rewrite."""
        return self._ledger_bytes(access, bounded=True)

    def _ledger_bytes(self, access, bounded=False, existence_only=False):
        """Read exact bytes, or check existence, without following a symlink."""
        if not access.directory_present:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        try:
            if access.directory_fd is None:
                descriptor = _open_without_following(self.path, flags)
            else:
                descriptor = _open_without_following(self.path.name, flags, access.directory_fd)
        except FileNotFoundError:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("ledger must be a regular file")
            access.ledger_present = True
            if existence_only:
                return True
            payload = stream.read(_DAMAGED_LEDGER_LIMIT + 1 if bounded else -1)
        if bounded and len(payload) > _DAMAGED_LEDGER_LIMIT:
            raise ValueError("ledger is larger than %d bytes; inspect it by hand" % _DAMAGED_LEDGER_LIMIT)
        return payload

    def _replace_file(self, temporary, directory_fd):
        """Move the finished temporary file over the ledger. A PermissionError (on Windows, a reader that has the
        ledger open without share-delete) is retried for about a second, then reported in plain words; the old
        ledger stays as it was."""
        for attempt in range(_REPLACE_ATTEMPTS):
            try:
                if directory_fd is None:
                    os.replace(temporary, self.path)
                else:
                    os.replace(temporary, self.path.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
                return
            except PermissionError as error:
                if attempt == _REPLACE_ATTEMPTS - 1:
                    raise PermissionError(error.errno, "could not replace the ledger %s (%s): another program may "
                                          "have it open. Nothing was changed; close that program and try again"
                                          % (self.path, error.strerror or error)) from None
                time.sleep(_REPLACE_PAUSE * (attempt + 1))

    def _replace_ledger_bytes(self, access, payload):
        """Atomically replace the existing ledger with `payload` (temporary file, fsync, rename, fsync)."""
        self._safe_paths()
        self._check_access(access)
        directory_fd = access.directory_fd
        if directory_fd is None:
            descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=self.directory)
        else:
            temporary = ".pending-" + uuid.uuid4().hex
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            self._check_access(access)
            self._replace_file(temporary, directory_fd)
            if directory_fd is not None:
                os.fsync(directory_fd)
        finally:
            try:
                if directory_fd is None:
                    os.unlink(temporary)
                else:
                    os.unlink(temporary, dir_fd=directory_fd)
            except FileNotFoundError:
                pass
        self._check_access(access)

    def _write_backup(self, access, payload):
        """Save `payload` beside the ledger as <ledger>.corrupt-<UTC timestamp> (never overwrites)."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for attempt in range(100):
            name = "%s.corrupt-%s%s" % (self.path.name, stamp, "" if attempt == 0 else "-%d" % attempt)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            try:
                if access.directory_fd is None:
                    descriptor = os.open(self.directory / name, flags, 0o600)
                else:
                    descriptor = os.open(name, flags, 0o600, dir_fd=access.directory_fd)
            except FileExistsError:
                continue
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if access.directory_fd is not None:
                os.fsync(access.directory_fd)
            return self.directory / name
        raise ValueError("cannot choose a name for the ledger backup copy")

    def _parse_leniently(self, payload):
        """Parse ledger bytes without validating them: header, rows, the end line of each row, and where
        the CSV itself stops parsing (sequence, line, reason) if it does."""
        lines = list(io.StringIO(payload.decode("utf-8", "surrogateescape"), newline=""))
        try:
            header, rows, ends, first, failure = _read_ledger_csv(lenient_bytes=payload)
            return dict(lines=lines, header=tuple(header), rows=[dict(row) for row in rows],
                        ends=ends, failure=None if failure is None else tuple(failure), first=first)
        except (TypeError, ValueError):
            raise ValueError("invalid isolated ledger CSV response") from None

    def _first_damage(self, header, rows):
        """(sequence, reason) of the first row this controller cannot accept, else None. Copies the rows."""
        sequence = reason = None
        checker = self  # judges the rows before the damage: under the owner's spelling when only the case differs
        try:
            self._validate_rows_raw(header, [dict(row) for row in rows])
        except LedgerError as error:
            sequence, reason = error.sequence, error.reason
            if error.owner_also is not None:
                checker = Engine(self.root, error.owner_also)
        prefix = rows if sequence is None and reason is None else rows[:(sequence or 1) - 1]
        if prefix:
            try:
                checked, _ = checker._validate_rows_raw(header, [dict(row) for row in prefix])
                checker._state_raw(checked)
            except LedgerError as error:
                return error.sequence, error.reason
        if reason is not None:
            return sequence, reason
        return None

    def _inspect(self, payload, parsed=None):
        """Read-only diagnosis of ledger bytes: row counts, the first bad row and the valid prefix."""
        if parsed is None:
            parsed = self._parse_leniently(payload)
        header, rows, ends = parsed["header"], parsed["rows"], parsed["ends"]
        found = []  # (sequence or 0, line, reason)
        usable = rows
        if parsed["failure"] is not None:
            sequence, line, reason = parsed["failure"]
            found.append((sequence or 0, line, reason))
        if header not in (FIELDS, LEGACY_FIELDS):
            if not any(item[0] == 0 for item in found):
                found.append((0, 1, "unsupported or corrupt ledger header"))
        else:
            for index, row in enumerate(rows, 1):
                if any(_SURROGATE.search(value) for value in
                       [*row.keys(), *row.values()] if isinstance(value, str)):
                    found.append((index, _start_line(ends, parsed["first"], index), "invalid UTF-8 bytes"))
                    usable = rows[:index - 1]
                    break
            # A case variant is an identity hint, not an earlier bad row masking physical damage.
            owner = rows[0].get("user_id") if rows else None
            checker = self
            if found and isinstance(owner, str) and owner != self.user and owner.casefold() == self.user.casefold():
                try:
                    checker = Engine(self.root, owner)
                except ValueError:
                    pass
            damage = checker._first_damage(header, usable)
            if damage is not None:
                sequence, reason = damage
                found.append((sequence or 0, _start_line(ends, parsed["first"], sequence)
                              if sequence and sequence <= len(ends) else 1, reason))
        report = dict(rows=len(rows), first_bad=None, valid_rows=len(rows), rows_after=0, keep_bytes=None)
        if found:
            sequence, line, reason = min(found, key=lambda item: item[0])
            report.update(first_bad=dict(sequence=sequence or None, line=line, reason=reason),
                          valid_rows=max(0, sequence - 1) if sequence else 0,
                          rows_after=max(0, len(rows) - sequence) if sequence else 0)
        valid = report["valid_rows"]
        if found and valid and rows[valid - 1]["event_type"] == "assessment":
            # A transition can fail replay even after its payload matched the assessment.
            # Keep neither half of a pair when the transition is outside the prefix.
            assessment = json.loads(rows[valid - 1]["data"])
            if assessment["result"]["transition"] is not None:
                valid -= 1
                report["valid_rows"] = valid
        if valid >= 1:
            report["keep_bytes"] = "".join(parsed["lines"][:ends[valid - 1]]).encode("utf-8", "surrogateescape")
        return report

    def _head_copy(self):
        """(tracked in git HEAD, committed copy validates) for this ledger; (False, None) outside git."""
        relative = self._relative_ledger()
        if _git(self.root, "rev-parse", "-q", "--verify", "HEAD^{commit}").returncode != 0:
            return False, None
        listed = _git(self.root, "-c", "core.fsmonitor=false", "ls-tree", "HEAD", "--", relative)
        if listed.returncode != 0 or not listed.text():
            return False, None
        blob = _git(self.root, "cat-file", "blob", "HEAD:./" + relative, timeout=_GIT_INDEX_TIMEOUT)
        if blob.returncode != 0:
            return True, False
        try:
            self._parse_ledger_bytes(blob.stdout)
        except ValueError:
            return True, False
        return True, True

    def doctor(self, repair=False):
        """Diagnose this user's ledger. Read-only (no lock, nothing written) unless `repair`, which keeps
        the longest valid prefix after saving a copy and refuses a git-tracked ledger whose committed
        copy is valid (restore that instead)."""
        self._safe_paths()  # a symlinked model-perf or ledger is named as such, not left to an open() errno
        if repair:
            with self._locked() as access:
                return self._doctor(access, True)
        with self._transaction(None) as access:
            return self._doctor(access, False)

    def _doctor(self, access, repair):
        payload = self._read_ledger_bytes(access) if repair else self._ledger_bytes(access)
        report = dict(command="doctor", user_id=self.user, ledger=str(self.path),
                      relative=self._relative_ledger(), exists=payload is not None)
        if payload is None:
            return dict(report, healthy=True, rows=0, first_bad=None, repaired=False if repair else None,
                        hint="there is no ledger for this user in this project")
        bom = payload.startswith(_BOM)
        if bom:
            payload = payload[len(_BOM):]  # judged and repaired without the mark; the original is what gets saved
        found = self._inspect(payload)
        if bom and found["first_bad"] is None:
            found = dict(found, first_bad=dict(sequence=None, line=1, reason=_BOM_REASON),
                         valid_rows=found["rows"], rows_after=0)
        owner = self._spelling_owner(payload) if found["first_bad"] is not None else None
        binding_error = None
        prefix = found["keep_bytes"]
        if prefix is not None:
            checker = self if owner is None else Engine(self.root, owner)
            rows, bound = checker._parse_ledger_bytes(prefix)
            try:
                checker._check_project_binding(rows, bound)
            except ValueError as error:
                binding_error = str(error)
        structurally_valid = found["first_bad"] is None
        report.update(healthy=structurally_valid and binding_error is None, rows=found["rows"],
                      first_bad=found["first_bad"], valid_prefix_rows=found["valid_rows"],
                      rows_after_first_bad=found["rows_after"])
        if structurally_valid:
            if binding_error is not None:
                if repair:
                    raise ValueError(binding_error)
                return dict(report, binding_error=binding_error, hint=binding_error)
            if repair:
                report.update(repaired=False, note="the ledger is healthy; nothing was changed")
            return report
        tracked, head_valid = self._head_copy()
        report.update(git_tracked=tracked, head_copy_valid=head_valid)
        restore = self._restore_command()
        if head_valid:
            report["restore_command"] = restore
        keep, drop = found["valid_rows"], found["rows"] - found["valid_rows"]
        available = keep >= 1 and not head_valid and binding_error is None
        report["repair"] = dict(
            available=available, truncates=True, keep_rows=keep, drop_rows=drop,
            command=self.doctor_command(repair=True, user=owner) if owner is not None else self.doctor_command(repair=True),
            note=("--repair keeps the first %d rows and discards the other %d (a copy is saved as %s.corrupt-<time>); "
                  "rows written after the damage, including an `off`, are lost, so run `off` again afterwards if "
                  "needed. If this ledger came from a newer Optimax, upgrade instead: --repair removes rows this "
                  "version cannot read" % (keep, drop, self.path.name)))
        report["hint"] = ("restore the committed copy with: " + restore) if head_valid else (
            "no row of this ledger can be kept: move the file aside, or restore it from git or a backup"
            if keep < 1 else report["repair"]["note"])
        if binding_error is not None:
            report.update(binding_error=binding_error, hint=report["hint"] + ". " + binding_error)
        if owner is not None:
            only = found["first_bad"] is not None and found["first_bad"]["reason"] == _OWNER_REASON % (owner, self.user)
            report.update(ledger_user=owner, hint=(_OWNER_REMEDY % owner + " (the ledger holds user %s)" % owner) if only
                          else "%s. The ledger holds user %s, not %s: rerun with --user %s" % (
                              report["hint"], owner, self.user, owner))
        if bom:
            report["byte_order_mark"] = True
            if keep >= 1 and drop == 0:
                # the mark is the only fault: repair keeps every row, so the generic "discards" text does not apply
                report["repair"]["note"] = _BOM_HINT
                if not head_valid:
                    report["hint"] = _BOM_HINT
            if report["hint"] != _BOM_HINT:
                report["hint"] = (_BOM_HINT + " " + report["hint"]) if keep >= 1 and not head_valid else (
                    _BOM_REASON + ". " + report["hint"])
        if not repair:
            return report
        if binding_error is not None:
            raise ValueError(binding_error)
        if head_valid:
            raise ValueError("ledger %s is tracked in git and its committed copy is valid; restore it instead: %s"
                             % (self._relative_ledger(), restore))
        if keep < 1:
            raise ValueError("ledger %s has no valid rows to keep (its header or first row is damaged); nothing was "
                             "changed: move the file aside, or restore it from git or a backup"
                             % self._relative_ledger())
        checker = self if owner is None else Engine(self.root, owner)
        checker._parse_ledger_bytes(prefix)  # the kept rows must load under their ledger's own user spelling
        backup_access = checker._backup_access(access, self.path.name)
        backup = checker._write_backup(backup_access, _BOM + payload if bom else payload)
        checker._replace_ledger_bytes(backup_access, prefix)
        return dict(report, repaired=True, backup=str(backup), kept_rows=keep, dropped_rows=drop,
                    note=report["repair"]["note"])

    def _backup_access(self, access, ledger_name):
        """A fresh binding to this engine's ledger file for a case-variant repair: the shared access
        recorded the requested spelling's name, so its file flag must not be carried into the owner's."""
        if self.path.name == ledger_name and access.ledger_present:
            return access
        fresh = access.__class__(access.root_fd, access.guards)
        fresh.directory_present = access.directory_present
        fresh.directory_fd = access.directory_fd
        fresh.directory_identity = access.directory_identity
        return fresh

    def _spelling_owner(self, payload):
        """The user spelling of a ledger whose rows differ from --user only in letter case, else None."""
        if payload.startswith(_BOM):
            payload = payload[len(_BOM):]
        try:
            rows = self._parse_leniently(payload)["rows"]
        except (UnicodeError, csv.Error, ValueError):
            return None
        owner = rows[0].get("user_id") if rows else None
        if isinstance(owner, str) and owner != self.user and owner.casefold() == self.user.casefold():
            return owner
        return None

    def _off_impossible(self, error, stored=None):
        """Explain how to recover a ledger without a supported header before retrying `off`.

        `stored` is the ledger bytes the caller already read (None when there are none).
        """
        _, valid = self._head_copy()
        owner = None
        if stored is not None:
            payload = stored[len(_BOM):] if stored.startswith(_BOM) else stored
            owner = self._spelling_owner(payload)
        repair_command = self.doctor_command(repair=True, user=owner) if owner is not None else self.doctor_command(repair=True)
        doctor_command = self.doctor_command(user=owner) if owner is not None else self.doctor_command()
        way = ("the committed copy is valid: restore it with `%s` and run `off` again"
               % self._restore_command()) if valid else (
            "run `doctor --repair` (%s) and then `off` again if repair succeeds; if --repair finds no valid rows to keep, "
            "move the file aside or restore it from git history or a backup first" % repair_command)
        return LedgerError(
            "unsupported or corrupt ledger header (ledger %s). `off` cannot be recorded in this ledger: %s. Or "
            "diagnose it, read-only: %s" % (self.path, way, doctor_command))

    def _event_bytes(self, sequence, user, event_type, data, header=FIELDS):
        """One CSV row for `user`, also usable for the append-only damaged-first-row exception."""
        event = dict(schema_version=SCHEMA_VERSION if header == FIELDS else "1", sequence=str(sequence),
                     timestamp=_now(), event_type=event_type, user_id=user, **_projection(data), data=_json(data))
        buffer = io.StringIO(newline="")
        csv.DictWriter(buffer, fieldnames=header, extrasaction="ignore").writerow(event)
        return buffer.getvalue().encode("utf-8")

    def _lenient_off(self, access, session, error, allow_second_user):
        """Back up and repair recoverable damage, then record `off` only if the retained state needs it."""
        original = self._read_ledger_bytes(access)
        if original is None:
            raise self._off_impossible(error, original)
        bom = original.startswith(_BOM)
        payload = original[len(_BOM):] if bom else original
        header_line = ",".join(FIELDS).encode("ascii")
        stripped = payload.strip()
        fresh = not stripped or (len(stripped) < len(header_line) and header_line.startswith(stripped))
        if fresh:
            payload = header_line + b"\r\n"
        parsed = self._parse_leniently(payload)
        header, rows = parsed["header"], parsed["rows"]
        if header not in (FIELDS, LEGACY_FIELDS):
            raise self._off_impossible(error, original)
        owner = self.user
        if rows and isinstance(rows[0].get("user_id"), str):
            owner = rows[0]["user_id"]
            if owner.casefold() != self.user.casefold():
                raise LedgerError("ledger %s holds rows recorded for user %s, not %s; nothing was written: rerun "
                                  "with --user %s" % (self.path, owner, self.user, owner))
        checker = self if owner == self.user else Engine(self.root, owner)
        found = checker._inspect(payload, parsed)
        bad = found["first_bad"]
        cut = bad is not None and found["valid_rows"] > 0
        kept = payload
        recorded_rows = rows
        if cut:
            rows = rows[:found["valid_rows"]]
            kept = found["keep_bytes"]
        elif parsed["failure"] is not None:
            # With no valid prefix, keep parseable records as-is. An unterminated CSV record
            # must still be removed or it can swallow the appended off event.
            end = parsed["ends"][-1] if rows else parsed["first"]
            kept = "".join(parsed["lines"][:end]).encode("utf-8", "surrogateescape")
            fresh = not rows
        latest = None
        latest_event = None
        # A legacy id counts as recorded for this user when any parseable row recorded before the cut
        # names it (the owner check above already made those rows this user's), even when its own row
        # is the first bad row or beyond a valid prefix of none. `latest` below stays over the retained
        # rows only, so a cut-away session still gets its off row appended.
        holds_session = False
        for row in recorded_rows:
            if row.get("event_type") != "session":
                continue
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError, RecursionError):
                continue
            if isinstance(data, dict) and data.get("session") == session and type(data.get("enabled")) is bool:
                holds_session = True
                break
        for index, row in enumerate(rows):
            # Without a recoverable prefix, keep the first row as-is and recognize later off rows
            # (including an earlier lenient append) so repeat off is still idempotent.
            if (not cut and bad and index + 1 == bad["sequence"]) or row.get("event_type") != "session":
                continue
            try:
                data = json.loads(row["data"])
            except (TypeError, ValueError, RecursionError):
                continue
            if isinstance(data, dict) and data.get("session") == session and type(data.get("enabled")) is bool:
                latest = data["enabled"]
                latest_event = data
        if not holds_session:
            self._check_unrecorded_off(session, allow_second_user)
        changed = latest is not False
        repair = cut or bom or fresh or kept != payload
        backup = None
        written = original
        if found["keep_bytes"] is not None:
            checked, bound = checker._parse_ledger_bytes(found["keep_bytes"])
            checker._check_project_binding(checked, bound)
        if changed or repair:
            data = dict(session=session, enabled=False, generation=uuid.uuid4().hex, source="explicit")
            if header == LEGACY_FIELDS and (not rows or cut or bad is None):
                # Upgrade only on a write and in the same atomic replacement, not by first writing an off to v1.
                normalized = checker._validate_rows_raw(header, [dict(row) for row in rows])[0] if rows else []
                checker._initialize(normalized)
                if changed:
                    checker._append(normalized, "session", data)
                buffer = io.StringIO(newline="")
                _write_ledger_csv(buffer, normalized)
                written = buffer.getvalue().encode("utf-8")
            else:
                written = kept
                if changed:
                    if not written.endswith((b"\n", b"\r")):
                        written += b"\r\n"
                    numbers = [int(row["sequence"]) for row in rows if isinstance(row.get("sequence"), str)
                               and re.fullmatch(r"[0-9]{1,18}", row["sequence"])]
                    sequence = max(numbers + [len(rows)])
                    if not rows:
                        sequence += 1
                        written += self._event_bytes(sequence, owner, "metadata", {
                            "root": str(self.root), "user_id": owner, "policy_version": POLICY_VERSION}, header)
                    written += self._event_bytes(sequence + 1, owner, "session", data, header)
            if bad is None or cut or not rows:
                checked, bound = checker._parse_ledger_bytes(written)
                checker._check_project_binding(checked, bound)
            if repair and original:
                backup = self._write_backup(access, original)
            self._replace_ledger_bytes(access, written)
        healthy = checker._inspect(written)["first_bad"] is None
        # The pending runs this off ends, replayed from the retained rows. With no replayable
        # prefix (first row bad), when the cut discards rows touching this session, or when
        # _state raises on the kept prefix, report null (None), never []: [] would claim
        # nothing was excluded when off cannot know (F2c, r5e0/F-C1a-2). The discarded-rows
        # check comes before the latest-is-False shortcut below, because a discarded tail
        # can hold a later "on" and its launches, so a repeat off is not known either.
        no_replayable_prefix = found["keep_bytes"] is None and bad is not None
        cut_discards_session = cut and _discards_session_rows(
            session, recorded_rows[found["valid_rows"]:], rows)
        unknown_excluded = no_replayable_prefix or cut_discards_session
        excluded = None if unknown_excluded else ([] if latest is False else None)
        if latest is not False and not unknown_excluded:
            if found["keep_bytes"] is not None:
                try:
                    kept_rows, _bound = checker._parse_ledger_bytes(found["keep_bytes"])
                    excluded_state = checker._state(kept_rows)
                except ValueError:
                    excluded = None
                else:
                    excluded = self._pending_runs(session, excluded_state, excluded_state["sessions"].get(session))
            elif bad is None and rows:
                try:
                    full_rows, _bound = checker._validate_rows_raw(header, [dict(row) for row in rows])
                    excluded_state = checker._state(full_rows)
                except ValueError:
                    excluded = None
                else:
                    excluded = self._pending_runs(session, excluded_state, excluded_state["sessions"].get(session))
        result = dict(enabled=False, session_state="off", session=session, user_id=self.user, root=str(self.root),
                      ledger=str(self.path), changed=changed, ledger_damaged=not healthy, ledger_repaired=repair,
                      pending_runs_excluded_by_off=excluded,
                      source="explicit" if changed else self._reported_source(latest_event),
                      activation=activation.resolve(self.root, team_check=team_committed),
                      execution_contract=execution_contract(False),
                      ledger_error=str(error), hint="the session is off, but this ledger is damaged and other commands "
                      "still fail: see the doctor command at the end of ledger_error")
        if healthy:
            if cut:
                what = "Row %d of the ledger did not validate, so the damaged tail was cut" % bad["sequence"]
            elif fresh or not rows:
                what = "The ledger had no usable records, so it was started over"
            elif bom:
                what = "A byte order mark in front of the header was dropped"
            else:
                what = "The ledger is now readable"
            result["hint"] = "the session is off. %s%s. Run status to see that the ledger loads" % (
                what, " and an off row was recorded" if changed else "")
        if backup is not None:
            result.update(ledger_backup=str(backup), hint=result["hint"] + "; the original is saved as " + backup.name)
        return result

    def _other_holders(self, session):
        """Users whose ledger in this project already records `session` (best effort, read-only)."""
        return _ledger_holders(self.directory, session, exclude=self.path.name)

    def _second_user_holders(self, session):
        """(holders, incomplete): whose ledgers here record `session`, and whether the scan finished."""
        return _ledger_scan(self.directory, session, exclude=self.path.name)

    def _refuse_second_user(self, session):
        holders, incomplete = self._second_user_holders(session)
        if not holders and incomplete:
            raise ValueError("session %s is not in this user's ledger and the second-user check could not finish "
                             "(more than %d ledgers here, a byte limit, or the %s s scan budget ran out); rerun with "
                             "--allow-second-user to record it anyway" % (session, _HOLDER_FILES, _HOLDER_BUDGET))
        if holders:
            raise ValueError("session %s is recorded under %s %s here; rerun with --user %s "
                             "(or --allow-second-user)"
                             % (session, "user" if len(holders) == 1 else "users",
                                ", ".join(holders), holders[0]))

    def _check_unrecorded_off(self, session, allow_second_user):
        """Gate `off` for a session this user's ledger does not record.

        Another user's holder is named first (``calculator.md``'s second-user rule is unconditional),
        the id grammar next -- so an unrecorded legacy or otherwise unsafe id is still refused even
        with ``--allow-second-user`` -- and the incomplete-scan refusal last, so an id that would be
        refused anyway never gets the ``--allow-second-user`` advice. `on` keeps the grammar first.
        """
        holders, incomplete = ([], False)
        if not allow_second_user:
            holders, incomplete = self._second_user_holders(session)
            if holders:
                raise ValueError("session %s is recorded under %s %s here; rerun with --user %s "
                                 "(or --allow-second-user)"
                                 % (session, "user" if len(holders) == 1 else "users",
                                    ", ".join(holders), holders[0]))
        _session_id(session)
        if not allow_second_user and incomplete:
            raise ValueError("session %s is not in this user's ledger and the second-user check could not finish "
                             "(more than %d ledgers here, a byte limit, or the %s s scan budget ran out); rerun with "
                             "--allow-second-user to record it anyway" % (session, _HOLDER_FILES, _HOLDER_BUDGET))

    def _require_backed_source(self, source, session):
        """Refuse an auto:* activation unless a standing default of exactly that source applies."""
        resolved = activation.resolve(self.root)
        if source.removeprefix("auto:") in resolved["reconfirm_scopes"]:
            raise ValueError("source %s requires the user to reconfirm the saved default with an explicit user id"
                             % source)
        if resolved["default"] != "on" or resolved["source"] != source:
            raise ValueError(
                "source %s is not backed by an applicable standing default in this shell (%s); rerun `on` without "
                "--source to activate the session explicitly" % (source, {
                    "auto:env": "OPTIMAX_DEFAULT is not set to on here; a Codex hook can see environment variables "
                                "that the agent's shell does not",
                    "auto:project": "no applicable project default is saved for this checkout",
                    "auto:user": "no applicable user default is saved"}.get(source, "no such default applies")))
        if resolved["user_id"] is not None and resolved["user_id"] != self.user:
            owner, session_argument = resolved["user_id"], _session_argument(session)
            prefix = "python3 -I -B %s --root %s %s on" % (
                activation._shell_path(Path(__file__).resolve(), "<path-to-optimax>/performance.py"),
                activation._shell_path(self.root, "<project-root>"), session_argument)
            # auto:env is only backed where OPTIMAX_DEFAULT is set, so its command leaves --source out
            owner_source = "" if source == "auto:env" else " --source " + source
            raise ValueError(
                "standing default belongs to a different user than --user: the default belongs to %s, the resolved "
                "user is %s. To use the default, run: %s --user %s%s. To activate this session for %s instead, "
                "run: %s --user %s" % (owner, self.user, prefix, owner, owner_source, self.user, prefix, self.user))

    def set_enabled(self, session, enabled, platform=None, complexity=None, native_context=None,
                    instruction_context=None, source="explicit", scope=None, sync=False,
                    allow_second_user=False):
        """Turn Optimax on or off for a session.

        `source` records how the session was enabled ("explicit" or a backed "auto:*" default).
        `scope` ("project" or "user") additionally saves a standing default after the ledger
        write. A repeated state change is idempotent: no new ledger row is written, and the
        reported `source` stays that of the existing session event. `sync=True` (the retired
        `--sync` flag) is refused before any write: sync is enabled per project by team.json.
        """
        if enabled is False:
            _string(session, "session")
        else:
            _session_id(session)
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if source not in SESSION_SOURCES:
            raise ValueError("source must be one of: " + ", ".join(SESSION_SOURCES))
        if source != "explicit" and not enabled:
            raise ValueError("source is only valid for on")
        if scope is not None and scope not in SCOPES:
            raise ValueError("scope must be project or user")
        if sync is not False:
            raise ValueError(SYNC_FLAG_RETIRED)
        if scope is not None:
            activation.check_target(self.root, scope)  # fail before any ledger write
        if source != "explicit":
            self._require_backed_source(source, session)
        if native_context is not None and (not enabled or platform is None):
            raise ValueError("native_context requires on and an explicit platform")
        if instruction_context is not None and not enabled:
            raise ValueError("instruction_context requires on")
        suggestions = None
        if enabled:
            platforms = ("claude", "codex") if platform is None else (platform,)
            suggestions = dict(applied=False, recommendations=[dict(
                platform=item, **orchestrator_recommendation(item, complexity, native_context)) for item in platforms])
            try:
                instruction_audit = audit_instructions(platform, instruction_context)
            except (RuntimeError, OSError) as error:
                # No home directory, no working directory: the audit is a coverage gap, not a failed `on`.
                instruction_audit = dict(candidates=[], findings=[], host_confirmed_loaded=[], coverage=dict(
                    complete=False, gaps=["The instruction audit could not run (%s); review the host's instruction "
                                          "files by hand." % (" ".join(str(error).splitlines())[:200] or
                                                              type(error).__name__)]))
        with self._locked() as root_fd:
            damage = None
            try:
                rows = self._load(root_fd)
                state = self._state(rows)
            except ValueError as error:
                # Damage is a LedgerError, an undecodable file or CSV that does not parse. Anything else (a
                # binding mismatch, a symlinked ledger) keeps its own message.
                if enabled or not (isinstance(error, (LedgerError, UnicodeDecodeError))
                                   or getattr(error, "csv_damage", False)):
                    raise
                damage = error  # off must work on a damaged ledger: a stuck guard has to be stoppable
            if damage is not None:
                result = self._lenient_off(root_fd, session, damage, allow_second_user)
            else:
                if source != "explicit" and session in state["sessions"]:
                    raise ValueError("session %s already has an explicit state; an auto:* activation is refused "
                                     "(check session_state with status)" % session)
                if session not in state["sessions"]:
                    if enabled:
                        _session_id(session)
                        if not allow_second_user:
                            self._refuse_second_user(session)
                    else:
                        self._check_unrecorded_off(session, allow_second_user)
                ending = []
                if state["sessions"].get(session, {}).get("enabled") != enabled:
                    # Off ends the generation, so its unassessed reservations become ineligible (output only).
                    ending = [] if enabled else self._pending_runs(session, state, state["sessions"].get(session))
                    self._initialize(rows)
                    self._append(rows, "session", dict(session=session, enabled=enabled,
                                                       generation=uuid.uuid4().hex, source=source))
                    self._commit(rows, root_fd)
                    state = self._state(rows)
                result = self._status(session, state, platform, rows)
                if not enabled:
                    result["pending_runs_excluded_by_off"] = ending
                if suggestions is not None:
                    result["orchestrator_suggestion"] = suggestions
                    result["instruction_audit"] = instruction_audit
                if enabled and platform == "codex":
                    result["required_next_step"] = "Right after `on`: " + _SELF_TEST_STEP
                self._confirm_mutation_namespace(root_fd)
            if scope == "project":
                # Keep the project default in the same serialized order as the session event.
                self._save_scoped_default(result, scope, enabled)
        if scope == "user":
            self._save_scoped_default(result, scope, enabled)
        return result

    def _save_scoped_default(self, result, scope, enabled):
        try:
            saved = activation.write_default(self.root, scope, self.user, enabled)
        except (OSError, ValueError) as error:
            result["activation_default_error"] = " ".join(str(error).splitlines())[:300]
        else:
            result["activation_default"] = saved
            for key in ("gitignore_warning", "default_not_applied_warning"):
                if key in saved:
                    result[key] = saved[key]
            # A retired 0.4.0-0.5.0 sync consent file is ignored; an explicit off --scope removes it.
            try:
                if not enabled and activation.clear_sync(self.root, scope):
                    result["sync_consent_cleared"] = True
            except (OSError, ValueError) as error:
                result["sync_consent_error"] = " ".join(str(error).splitlines())[:300]
        result["activation"] = activation.resolve(self.root, team_check=team_committed)

    def _transition_payload(self, platform, role, tier, step, models, available, reason, previous,
                            policy_version, advice_level, epoch):
        ladders, _ = policy(policy_version)
        family, effort = track_ladder(policy_version, platform, role, tier)[step]
        track = dict(platform=platform, role=role, tier=tier, step=step, family=family,
                     effort=effort, model_id=models[family], epoch=epoch,
                     models=models, available_steps=available, reason=reason,
                     previous_epoch=previous["epoch"] if previous else None, policy_version=policy_version)
        if role == "advisor" and policy_version in CONTEXTUAL_ADVISOR_POLICIES:
            track.update(advice_level=advice_level, context_floor=ADVICE_FLOORS[advice_level])
        return track

    def _transition(self, rows, platform, role, tier, step, models, available, reason, previous=None,
                    policy_version=POLICY_VERSION, advice_level="medium", replayed=None):
        """Append a transition; `replayed` (stored payload, row timestamp) is reused if identical."""
        if replayed is not None:
            stored, timestamp = replayed
            track = self._transition_payload(platform, role, tier, step, models, available, reason,
                                             previous, policy_version, advice_level, stored.get("epoch"))
            if "policy_version" not in stored:
                track.pop("policy_version")
            if _json(track) == _json(stored):
                self._append(rows, "transition", stored, timestamp)
                return stored
        track = self._transition_payload(platform, role, tier, step, models, available, reason,
                                         previous, policy_version, advice_level, uuid.uuid4().hex)
        self._append(rows, "transition", track)
        return track

    def _adopt_policy(self, rows, state):
        current = state["policy_version"]
        changed = current != POLICY_VERSION
        while current != POLICY_VERSION:
            target = NEXT_POLICY[current]
            self._append(rows, "policy_adoption", {
                "from_policy_version": current, "to_policy_version": target})
            current = target
        return changed

    def adopt_policy(self):
        """Atomically adopt the current policy without inventing model IDs/runs."""
        with self._locked() as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            changed = not rows or self._adopt_policy(rows, state)
            self._initialize(rows)
            if changed:
                self._commit(rows, root_fd)
            self._confirm_mutation_namespace(root_fd)
            return dict(changed=changed, policy_version=POLICY_VERSION)

    def prepare(self, session, platform, role, tier=None, models=None, available_steps=None,
                mode="direct", advice_level=None, purpose=None, complexity=None, needed=_MISSING,
                allow_model_revert=False):
        """Reserve settings; purpose/complexity optionally enforce consultation policy."""
        _session_id(session)
        if type(allow_model_revert) is not bool:
            raise ValueError("allow_model_revert must be a boolean")
        if platform not in ("codex", "claude") or role not in ("executor", "advisor"):
            raise ValueError("invalid platform or role")
        if needed is _MISSING:
            needed = False
        elif type(needed) is not bool:
            raise ValueError("needed must be a boolean")
        elif role != "advisor":
            raise ValueError("needed is only valid for an Advisor")
        consultation = None
        if role == "advisor":
            if tier is not None:
                raise ValueError("advisor has no complexity tier; omit it or use null")
            if purpose is None and (complexity is not None or needed):
                raise ValueError("purpose is required when supplying Advisor task context")
            if advice_level is not None and (not isinstance(advice_level, str) or advice_level not in ADVICE_FLOORS):
                raise ValueError("advice_level must be medium, high, or super_high")
            if purpose is not None:
                consultation = advisor_context(platform, complexity, purpose, needed)
                if not consultation["consult"]:
                    raise ValueError("Advisor consultation is not allowed or requested for this context")
                if advice_level is not None and (advice_level not in ADVICE_FLOORS
                        or ADVICE_FLOORS[advice_level] < consultation["starting_step"]):
                    raise ValueError("advice_level cannot lower the required consultation floor")
                advice_level = advice_level or consultation["advice_level"]
                consultation = dict(consultation, purpose=purpose, complexity=complexity, needed=needed)
            advice_level = "medium" if advice_level is None else advice_level
            if not isinstance(advice_level, str) or advice_level not in ADVICE_FLOORS:
                raise ValueError("advice_level must be medium, high, or super_high")
            if consultation is not None:
                _validate_consultation(platform, consultation, advice_level)
        else:
            if tier not in ("low", "medium", "high", "business_doc", "design"):
                raise ValueError("invalid executor tier")
            if tier == "business_doc":
                raise ValueError("business_doc merged into design in policy v6; use tier design "
                                 "(session_policy.executor_tier routes business documents)")
            if advice_level is not None or purpose is not None or complexity is not None:
                raise ValueError("consultation context is Advisor-only")
        _validate_mode(platform, mode)
        ladder = track_ladder(POLICY_VERSION, platform, role, tier)
        floor = ADVICE_FLOORS[advice_level] if role == "advisor" else _FLOORS[platform][tier]
        provisional = dict(platform=platform, role=role, tier=tier, step=floor,
                           model_id="validation", epoch="validation")
        validation = dict(track=provisional, available_steps=available_steps, assessments=[])
        if role == "advisor":
            validation["advice_level"] = advice_level
        _validate_model_values(models)
        _validate_capabilities(validation, models)
        models = json.loads(_json(models))
        available_steps = list(available_steps)
        with self._locked() as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            session_state = state["sessions"].get(session, {})
            if not session_state.get("enabled", False):
                raise ValueError("session is disabled; enable it before preparing runs")
            self._initialize(rows)
            if self._adopt_policy(rows, state):
                state = self._state(rows)
            track = state["tracks"].get((platform, role, tier))
            retired = state["retired"].get((platform, role, tier))
            reported = {}
            if track is not None:
                models, reported = self._known_model_ids(models, track)
            # The one acceptance rule (ladder.accept), inside the lock before
            # any transition: a live track's revert (refused first) and rung,
            # a retired track's migrated rung with no revert check, or a
            # fresh track's recommendation. A refusal here has appended
            # nothing (the adoption rows above stay in memory only until
            # commit), so a refused prepare writes nothing.
            if track is not None:
                _view_ids, _view_history = {}, {}
                for _family in models:
                    _ids = _family_model_ids(rows, track, _family)
                    if not _ids:
                        continue
                    _view_history[_family] = _ids
                    _view_ids[_family] = track["model_id"] if _family == track["family"] else _ids[-1]
                _ladder_module.accept((track["step"], _view_ids, _view_history), role, platform, tier,
                       models, available_steps, floor=floor, advice_level=advice_level,
                       allow_model_revert=allow_model_revert,
                       version=state["policy_version"],
                       assessments=[item[2] for item in state["windows"].get(
                           (policy_lineage(state["policy_version"], role, platform),
                            *(track[field] for field in _TRACK_FIELDS)), {"records": []})["records"]])
            elif retired is not None:
                _ladder_module.accept(("retired", retired), role, platform, tier, models, available_steps,
                       floor=floor, advice_level=advice_level,
                       version=state["policy_version"])
            else:
                _ladder_module.accept(None, role, platform, tier, models, available_steps,
                       floor=floor, advice_level=advice_level,
                       version=state["policy_version"])
            if track is None and retired is not None:
                # First track after a retirement: fresh epoch at the mapped rung.
                step = _migrated_step(retired, tier, floor, available_steps, POLICY_VERSION, advice_level)
                track = self._transition(rows, platform, role, tier, step, models, available_steps,
                                         "policy_migrated", retired, advice_level=advice_level)
            elif track is None:
                selection = recommend(validation)
                track = self._transition(rows, platform, role, tier, selection["selected_step"],
                                         models, available_steps, "initial", advice_level=advice_level)
            elif role == "advisor" and track["step"] < floor:
                # A context increase starts clean before any old-rung window acts.
                selection = recommend(dict(validation, track=track))
                track = self._transition(rows, platform, role, tier, selection["selected_step"], models,
                                         available_steps, "context_floor_raised", track, advice_level=advice_level)
            elif (track["step"] in available_steps and models[track["family"]] != track["model_id"]):
                track = self._transition(rows, platform, role, tier, track["step"], models,
                                         available_steps, "model_version_changed", track, advice_level=advice_level)
            else:
                selection = self._recommend(track, state, available_steps, advice_level)
                if selection["reset_required"]:
                    track = self._transition(rows, platform, role, tier, selection["selected_step"],
                                             models, available_steps, selection["reason"], track,
                                             advice_level=advice_level)
            if role == "advisor" and track["advice_level"] != advice_level:
                context = dict(platform=platform, role=role, tier=None, epoch=track["epoch"],
                               advice_level=advice_level, context_floor=floor)
                self._append(rows, "advisor_context", context)
                track = dict(track, advice_level=advice_level, context_floor=floor)
            family, effort = ladder[track["step"]]
            run = dict(track, run_id=uuid.uuid4().hex, session=session, user_id=self.user,
                       session_generation=session_state["generation"], mode=mode, family=family,
                       effort=effort, models=models, available_steps=available_steps,
                       policy_version=state["policy_version"])
            if consultation is not None:
                run["consultation"] = consultation
            self._append(rows, "launch", run)
            self._commit(rows, root_fd)
            # Not stored in the ledger: what the PreToolUse dispatch guard reads. Codex hides the brief from hooks,
            # so there the task name (`ox_<first 12 of run_id>` plus an optional `_<label>`) carries the marker.
            extra = {"task_name_marker": "ox_" + run["run_id"][:12]} if platform == "codex" else {}
            if reported:
                extra["reported_model_ids"] = reported  # output only: what the host said, not what is stored
            written = self._state(rows)
            pending = self._pending_runs(session, written, session_state)
            extra["receipt_command"] = _receipt_commands([platform], session, run["run_id"],
                                                         launched=written["launched"][run["run_id"]])[0]
            return dict(run, brief_marker="optimax-run: " + run["run_id"], pending_runs=pending, **extra)

    @staticmethod
    def _refuse_model_revert(rows, track, models):
        """A flip back to an id the track already left is a revert: refuse it, unless the host says so. Judged per
        model family, for every family the request can write: the requested id differs from the family's latest
        stored id and equals an earlier one. Checked before any transition (a new model, a raised Advisor floor,
        a capability fallback), so none of them can write the reverted id. The comparison is
        `ladder.model_revert` through the one acceptance check `ladder.accept`, shared with the templates
        that must not offer such a tier."""
        current_ids, history = {}, {}
        for family in models:
            ids = _family_model_ids(rows, track, family)
            if not ids:
                continue
            history[family] = ids
            current_ids[family] = track["model_id"] if family == track["family"] else ids[-1]
        _ladder_module.accept((track["step"], current_ids, history), track["role"], track["platform"],
               track["tier"], models, track["available_steps"], floor=track["step"],
               advice_level=track.get("advice_level", "medium"),
               version=track.get("policy_version", POLICY_VERSION))

    @staticmethod
    def _known_model_ids(models, track):
        """Replace each requested id by the id this track already stores when both name the same model
        (case, vendor prefix and whitespace aside), so spelling changes neither start epochs nor
        trip the revert guard. Returns (models to use, {family: id as reported} for what changed)."""
        stored = track.get("models") or {}
        result, reported = dict(models), {}
        for family, requested in models.items():
            for known in ((track["model_id"],) if family == track["family"] else ()) + (stored.get(family),):
                if isinstance(known, str) and _model_key(known) == _model_key(requested):
                    if known != requested:
                        result[family], reported[family] = known, requested
                    break
        return result, reported

    @staticmethod
    def _known_receipt(run, request):
        """Spell the receipt's model and effort as the run stores them when they name the same thing."""
        request, reported = dict(request), {}
        if (request["effective_model_id"] != run["model_id"]
                and _model_key(request["effective_model_id"]) == _model_key(run["model_id"])):
            reported["reported_model_id"] = request["effective_model_id"]
            request["effective_model_id"] = run["model_id"]
        if (request["effective_effort"] != run["effort"]
                and _normalize_effort(request["effective_effort"]) == run["effort"]):
            reported["reported_effort"] = request["effective_effort"]
            request["effective_effort"] = run["effort"]
        return request, reported

    def _exclusions(self, run, request, state):
        session = state["sessions"].get(run["session"], {})
        exclusions = []
        if not request["verified"]:
            exclusions.append("unverified")
        changed = (policy_lineage(run["policy_version"], run["role"], run["platform"])
                   != policy_lineage(state["policy_version"], run["role"], run["platform"]))
        # A tier the active policy no longer defines (business_doc after v6) cannot feed a window.
        if run["role"] == "executor" and run["tier"] not in policy(state["policy_version"])[1][run["platform"]]:
            changed = True
        if changed:
            exclusions.append("policy_changed")
        if (request["effective_model_id"] != run["model_id"]
                or request["effective_effort"] != run["effort"]):
            exclusions.append("receipt_mismatch")
        if (run["platform"], request["execution_id"]) in state["executions"]:
            exclusions.append("duplicate_execution")
        if not session.get("enabled") or session.get("generation") != run["session_generation"]:
            exclusions.append("session_disabled_or_changed")
        return exclusions

    def assess(self, run_id=_MISSING, score=_MISSING, effective_model_id=_MISSING, effective_effort=_MISSING,
               execution_id=_MISSING, verified=_MISSING, session=None, platform_hint=None):
        """Record the trusted host's review and actual execution receipt.

        verified=True attests independent review provenance, which this engine
        cannot inspect. Substituted, unverified, disabled or cached executions
        remain historical outcomes and never enter performance windows.

        The receipt's model id and effort are matched to the run's stored spelling (case, vendor
        prefix, whitespace, effort wording) before anything is stored; the host's own wording is
        echoed in the output only (`reported_model_id`, `reported_effort`). `session` is optional and
        only labels the output (`run_session`, `cross_session`, and `assessed_from_other_session` when it differs):
        a run may be assessed from any session, for example after /clear.

        A run that is already assessed is reported first, whatever else is wrong with the request (an identical
        request is idempotent). Missing or unusable fields, and a score or verified that is not usable, are one
        ValueError naming each of them and the receipt.py command of the run's platform (`platform_hint` when the
        run is unknown); nothing is recorded.
        """
        request = dict(run_id=run_id, score=score, effective_model_id=effective_model_id,
                       effective_effort=effective_effort, execution_id=execution_id, verified=verified)
        gaps = _assessment_gaps(request)
        invalid = None
        if not gaps:
            try:
                _validate_assessment_request(request)
            except ValueError as error:
                invalid = error
        elif _assessment_problems(request):
            invalid = ValueError("; ".join(_assessment_problems(request)))
        with self._locked() as root_fd:
            try:
                rows = self._load(root_fd)
                state = self._state(rows)
            except ValueError:
                if not (gaps or invalid):
                    raise
                # a damaged ledger is not this request's problem to report first: the fields are fixable now
                raise self._assessment_refusal(run_id, gaps, invalid, None, None, session, platform_hint) from None
            run = state["runs"].get(run_id) if isinstance(run_id, str) else None
            previous = state["assessments"].get(run_id) if isinstance(run_id, str) else None
            if previous is None:
                placeholders = [field for field in ("run_id", *_RECEIPT_FIELDS)
                                if isinstance(request[field], str)
                                and re.fullmatch(r"<[^<>]+>", unescape(request[field]).strip())]
                if placeholders:
                    detail = "%s must use actual values, not a placeholder" % _names(placeholders)
                    invalid = ValueError("%s; %s" % (detail, invalid) if invalid else detail)
            if gaps or invalid:
                raise self._assessment_refusal(run_id, gaps, invalid, run, previous, session, platform_hint, state)
            if run is None:
                raise ValueError("unknown run_id")
            # An exact retry of a historical receipt takes precedence over today's alias rules.
            if previous and previous["request"] == request:
                notes = {}
            else:
                request, notes = self._known_receipt(run, request)
            if session is not None:
                notes.update(run_session=run["session"], cross_session=run["session"] != session)
                if run["session"] != session:
                    notes["assessed_from_other_session"] = True
            if request["verified"] is False:
                notes["unverified_notice"] = _UNVERIFIED_NOTICE
            if previous:
                if previous["request"] != request:
                    raise ValueError("run is already assessed with a different outcome: %s; nothing recorded"
                                     % self._assessed_summary(run_id, previous))
                self._confirm_mutation_namespace(root_fd)
                return dict(previous["result"], **notes)
            if re.match(r"abandoned-[0-9a-f]{32}(?::|\Z)", request["execution_id"].strip()):
                raise ValueError("execution_id is reserved for abandon; pass the actual receipt ID to assess")
            result = self._append_assessment(rows, state, request)
            self._commit(rows, root_fd)
            return dict(result, **notes)

    @staticmethod
    def _assessed_summary(run_id, previous):
        return "run %s has score %s, verified %s, assessed %s" % (
            run_id, previous["request"]["score"], "true" if previous["request"]["verified"] else "false",
            previous["attribution"]["timestamp"])

    def _assessment_refusal(self, run_id, gaps, invalid, run, previous, session, platform_hint, state=None):
        """The one-line ValueError of an assess request that cannot be recorded; never a Python TypeError text."""
        if previous:
            return ValueError("run %s is already assessed (score %s, verified %s, %s); nothing recorded" % (
                run_id, previous["request"]["score"], "true" if previous["request"]["verified"] else "false",
                previous["attribution"]["timestamp"]))
        if invalid and not gaps:
            return invalid
        if invalid:
            # a missing field and a bad value: one message naming both, the problems first
            return ValueError("%s; %s" % (invalid, self._assessment_refusal(
                run_id, gaps, None, run, None, session, platform_hint, state)))
        needed = gaps
        receipt = [field for field in needed if field in _RECEIPT_FIELDS]
        platform = run["platform"] if run else platform_hint
        if platform is None and state is not None and isinstance(session, str):
            platform = next((item["platform"] for item in reversed(list(state["runs"].values()))
                             if item["session"] == session), None)
        platforms = [platform] if platform in ("claude", "codex") else ["claude", "codex"]
        if not receipt:
            if state is not None and state["sessions"].get(session, {}).get("enabled"):
                return ValueError("assess needs %s in its JSON request (see assess_template or assess_json_template in `status`)" % _names(needed))
            return ValueError("assess needs %s in its JSON request: run_id, score, effective_model_id, effective_effort, execution_id and verified, on stdin (`assess -`) or inline (`assess --json '<request>'`)" % _names(needed))
        launched = state["launched"].get(run_id) if run and state is not None else None
        parent = run["session"] if run else session
        commands = " or ".join(_receipt_commands(platforms, parent, run_id if run else None, launched=launched))
        fallback = ("; if no receipt can be found, report requested-only attribution and use `abandon`"
                    if isinstance(parent, str) and parent and not _dispatch_compatible(parent) else "")
        if len(receipt) == len(needed):
            return ValueError("assess needs %s from the helper's receipt: %s%s" % (_names(needed), commands, fallback))
        return ValueError("assess needs %s; %s come%s from the helper's receipt: %s%s" % (
            _names(needed), _names(receipt), "s" if len(receipt) == 1 else "", commands, fallback))

    @staticmethod
    def _abandon_target(run, agent_id, task_name, no_helper_id):
        if no_helper_id:
            if agent_id is not None or task_name is not None:
                raise ValueError("--no-helper-id is not allowed with --agent-id or --task-name")
            return None
        run_id = run["run_id"]
        if run["platform"] == "codex":
            if agent_id is not None:
                raise ValueError("--agent-id is only valid for a Claude run")
            if task_name is None:
                return "ox_" + run_id[:12]
            if not valid_task_name(task_name, run_id):
                raise ValueError("--task-name must end with this run's reservation token ox_%s, optionally with a label"
                                 % run_id[:12])
            return task_name
        if task_name is not None:
            raise ValueError("--task-name is only valid for a Codex run")
        if agent_id is not None:
            try:
                receipt._check_id(agent_id, "--agent-id")
            except receipt.ReceiptError as error:
                raise ValueError(str(error)) from None
        hint = "; pass --agent-id from the Agent result or use --no-helper-id to close without a target"
        try:
            matches = receipt.claude_agents_for_run(run_id, run["session"], explicit_id=agent_id)
        except (receipt.ReceiptError, OSError) as error:
            if isinstance(error, receipt.ReceiptError) and error.error == "conflict":
                raise ValueError(str(error)) from None
            if agent_id is not None:
                return agent_id  # the Agent result is sufficient when transcripts are unavailable
            raise ValueError("could not scan Claude subagent transcripts for this run" + hint) from None
        if agent_id is not None:
            if matches and agent_id not in matches:
                raise ValueError("--agent-id conflicts with the Claude subagent transcript for this run")
            return agent_id
        if not matches:
            raise ValueError("no subagent transcript has this run's marker in its initial prompt" + hint)
        if len(matches) != 1:
            raise ValueError("more than one subagent transcript has this run's marker in its initial prompt" + hint)
        return matches[0]

    def abandon(self, run_id, reason=None, session=None, *, agent_id=None, task_name=None, no_helper_id=False):
        """Close a prepared run that will never be assessed (the helper never started, was skipped or died).

        Appends the ordinary assessment row: score 0, verified false, the run's own model and effort and the
        execution id `abandoned-<run_id>:<target>` (`abandoned-<run_id>` with `no_helper_id`). Replay therefore
        excludes it as `unverified`: it never enters a window, and earlier controllers read it as an assessment.
        `reason` is echoed in the output only.
        """
        _string(run_id, "run_id")
        if reason is not None:
            _string(reason, "reason")
        if session is not None:
            _session_id(session)
        with self._locked() as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            run = state["runs"].get(run_id)
            if run is None:
                owners, incomplete = (_ledger_scan(self.directory, run_id, exclude=self.path.name, needle=run_id)
                                      if re.fullmatch(r"[0-9a-f]{32}", run_id) else ([], False))
                if owners:
                    raise ValueError("run %s is not in this ledger (model-perf/%s, user %s): it was prepared by "
                                     "another user, %s. Abandon it with --user %s."
                                     % (run_id, self.path.name, self.user, " or ".join(owners), owners[0]))
                if incomplete:
                    raise ValueError("run %s is not in this ledger (model-perf/%s, user %s): the owner check could "
                                     "not finish (more than %d ledgers here, a byte limit, or the %s s scan budget "
                                     "ran out); rerun with that run's --user and --root."
                                     % (run_id, self.path.name, self.user, _HOLDER_FILES, _HOLDER_BUDGET))
                raise ValueError("run %s is not in this ledger (model-perf/%s, user %s): it belongs to another "
                                 "project, or the id is mistyped. Copy the run_id from its prepare output, with "
                                 "that run's --user and --root." % (run_id, self.path.name, self.user))
            if run_id in state["assessments"]:
                raise ValueError("run %s is already assessed; abandon only closes a run with no assessment"
                                 % run_id)
            target = self._abandon_target(run, agent_id, task_name, no_helper_id)
            execution_id = "abandoned-" + run_id + (":" + target if target is not None else "")
            request = dict(run_id=run_id, score=0, effective_model_id=run["model_id"],
                           effective_effort=run["effort"], execution_id=execution_id, verified=False)
            _validate_assessment_request(request)
            result = self._append_assessment(rows, state, request)
            self._commit(rows, root_fd)
        notes = {}
        if session is not None and run["session"] != session:
            notes["abandoned_from_other_session"] = True
        if reason is not None:
            notes["reason"] = " ".join(reason.split())
        return dict(result, abandoned=True, score=0, verified=False, execution_id=request["execution_id"], **notes)

    def _append_assessment(self, rows, state, request, replayed=None):
        """Record one assessment and any resulting transition (shared by assess and replay).

        `replayed` is (assessment row timestamp, attribution timestamp, stored transition
        payload or None, transition row timestamp) when replaying a stored assessment.
        """
        run_id = request["run_id"]
        run = state["runs"][run_id]
        exclusions = self._exclusions(run, request, state)
        eligible = not exclusions
        row_time, assessed_at, stored_transition, transition_time = replayed or (None, None, None, None)
        attribution = {key: run[key] for key in ("platform", "role", "tier", "step", "model_id", "epoch")}
        attribution.update(run_id=run_id, timestamp=assessed_at or _now(), score=request["score"],
                           verified=eligible, policy_version=run["policy_version"])
        result = dict(run_id=run_id, eligible=eligible, exclusions=exclusions, transition=None)
        data = dict(request=request, result=result, attribution=attribution)
        self._append(rows, "assessment", data, row_time)
        self._ingest_assessment(state, data)
        track = state["tracks"].get(_key(run))
        if eligible and track is not None and track["epoch"] == run["epoch"]:
            selection = self._recommend(track, state, advice_level=run.get("advice_level"))
            if selection["reset_required"]:
                result["transition"] = self._transition(
                    rows, run["platform"], run["role"], run["tier"], selection["selected_step"],
                    track["models"], track["available_steps"], selection["reason"], track,
                    policy_version=state["policy_version"],
                    advice_level=run.get("advice_level", "medium"),
                    replayed=None if stored_transition is None else (stored_transition, transition_time))
        return result

    def import_history(self, rows):
        """Preserve legacy rows losslessly without inventing live attribution."""
        payload, digest = _legacy_payload(rows)
        with self._locked() as root_fd:
            events = self._load(root_fd)
            state = self._state(events)
            duplicate = digest in state["imports"]
            if not duplicate:
                self._initialize(events)
                self._append(events, "legacy_import", dict(digest=digest, rows=json.loads(payload)))
                self._commit(events, root_fd)
            self._confirm_mutation_namespace(root_fd)
            return dict(imported_count=0 if duplicate else len(rows), duplicate=duplicate, eligible=False)

    # ------------------------------------------------------------ ledger git sync

    @staticmethod
    def _row_key(row):
        return tuple(_json(row[field]) if field == "data" else row[field] for field in FIELDS)

    def _try_append(self, merged, rows):
        """Append rows (re-sequenced) to the chain only if what follows still replays through validation.

        `merged` is a _Chain: its rows and the replayed state of exactly those rows. Only the new rows are
        replayed, on a copy of the state, so a ledger of n rows takes n steps to extend, not n replays."""
        count = len(merged.rows)
        added = [dict(row, sequence=str(count + offset + 1)) for offset, row in enumerate(rows)]
        trial = self._copy_state(merged.state)
        merged.rows.extend(added)
        try:
            self._state(merged.rows, trial, count)
        except ValueError:
            del merged.rows[count:]
            return False
        merged.state = trial
        return True

    @staticmethod
    def _with_data(row, data):
        return dict(row, **_projection(data), data=data)

    def _reanchor(self, merged, row, prelude):
        """Re-anchor a launch to main's current epoch when only the epoch differs.

        Accepted only when main's current track for the same platform, role and tier is at
        the same rung (step, family, effort), with the same exact model and model map, the
        controller would launch there now (no reset pending), Advisor context matches, our
        epoch is unknown to main for that track, and both epochs share a previous epoch.
        Returns True if the re-anchored launch (and its re-anchored Advisor context) replayed.
        """
        data = row["data"]
        state = merged.state
        track = state["tracks"].get(_key(data))
        if track is None or track["epoch"] == data["epoch"]:
            return False
        # One visit to one rung: our epoch must be new to main for this track, and must have
        # been entered from the same predecessor epoch. An E1 run never joins a later visit.
        if data["epoch"] in state["epochs"].get(_key(data), set()):
            return False
        if data.get("previous_epoch") != track.get("previous_epoch"):
            return False
        if any(track.get(field) != data.get(field) for field in ("step", "family", "effort", "model_id")):
            return False
        if _json(track["models"]) != _json(data["models"]):
            return False
        try:
            selection = self._recommend(track, state, data["available_steps"], data.get("advice_level"))
        except ValueError:
            return False
        if selection["reset_required"] or selection["selected_step"] != data["step"]:
            return False
        checkpoint = merged.checkpoint()
        for item in prelude:
            if item["event_type"] == "advisor_context" and _key(item["data"]) == _key(data):
                context = dict(item["data"], epoch=track["epoch"])
                if not self._try_append(merged, [self._with_data(item, context)]):
                    merged.rollback(checkpoint)
                    return False
        anchored = dict(data, epoch=track["epoch"], reason=track["reason"],
                        previous_epoch=track["previous_epoch"])
        if not self._try_append(merged, [self._with_data(row, anchored)]):
            merged.rollback(checkpoint)
            return False
        return True

    def _replay_onto(self, base, ours, session):
        """Main wins: return (base plus our replayable suffix, report), or (None, report) if base is contained.

        The suffix is everything after the longest common row prefix (same sequence and
        content). Rows are appended only through the controller's own replay validation;
        assessments are re-recorded through the normal assessment path, so eligibility,
        exclusions and transitions are recomputed against the merged history.
        """
        prefix, limit = 0, min(len(base), len(ours))
        while prefix < limit and self._row_key(base[prefix]) == self._row_key(ours[prefix]):
            prefix += 1
        report = dict(common_prefix=prefix, base_rows=len(base), our_rows=len(ours), replayed=0, excluded=0,
                      newly_excluded=0, reanchored=0, dropped=0, kept_pending=0, replaced=0, dropped_rows={})
        if prefix == len(base):
            return None, report

        def drop(kind):
            report["dropped_rows"][kind] = report["dropped_rows"].get(kind, 0) + 1

        merged = _Chain(self, [dict(row, data=json.loads(_json(row["data"]))) for row in base])
        suffix = ours[prefix:]
        if prefix == 0:
            suffix = suffix[1:]  # main's metadata is the base; ours is dropped
            drop("metadata")
        assessed = {row["data"]["request"]["run_id"] for row in suffix if row["event_type"] == "assessment"}
        consumed = {index + 1 for index, row in enumerate(suffix)
                    if row["event_type"] == "assessment" and row["data"]["result"]["transition"] is not None
                    and index + 1 < len(suffix) and suffix[index + 1]["event_type"] == "transition"}
        prelude = []  # policy adoption, transition and Advisor context rows written by one prepare

        def flush():
            for item in prelude:
                if not self._try_append(merged, [item]):
                    drop(item["event_type"])
            prelude.clear()

        for index, row in enumerate(suffix):
            if index in consumed:
                continue  # re-derived by its assessment below
            event, data = row["event_type"], row["data"]
            if event in ("policy_adoption", "transition", "advisor_context"):
                prelude.append(row)
                continue
            if event == "launch":
                pending = data["run_id"] not in assessed
                allowed = not pending or data.get("session") == session
                saved, kept = merged.checkpoint(), []
                for item in prelude:
                    if self._try_append(merged, [item]):
                        kept.append(item)
                    else:
                        drop(item["event_type"])
                if allowed and self._try_append(merged, [row]):
                    if pending:
                        report["kept_pending"] += 1
                elif allowed and self._reanchor(merged, row, [item for item in prelude if item not in kept]):
                    report["reanchored"] += 1
                    if pending:
                        report["kept_pending"] += 1
                else:
                    # Keep only standalone policy adoptions; the epoch rows served this launch alone.
                    merged.rollback(saved)
                    for item in kept:
                        if not (item["event_type"] == "policy_adoption" and self._try_append(merged, [item])):
                            drop(item["event_type"])
                    if pending:
                        drop("pending_launch")
                    else:
                        report["dropped"] += 1
                        drop("mismatched_launch")
                prelude.clear()
                continue
            flush()
            if event in ("metadata", "relocation"):
                drop(event)
            elif event == "session":
                # Session ids are unique per session, so every session's on/off rows that still
                # validate are kept; launches and assessments of earlier sessions depend on them.
                if not self._try_append(merged, [row]):
                    drop("session")
            elif event == "legacy_import":
                if not self._try_append(merged, [row]):
                    drop("legacy_import")
            elif event == "assessment":
                request = data["request"]
                state = merged.state
                if request["run_id"] not in state["runs"]:
                    continue  # its launch no longer matches; counted as a dropped pair above
                if request["run_id"] in state["assessments"]:
                    drop("assessment")
                    continue
                stored = data["result"]["transition"]
                following = suffix[index + 1] if index + 1 in consumed else None
                count, trial = len(merged.rows), self._copy_state(state)
                result = self._append_assessment(merged.rows, self._copy_state(state), request, replayed=(
                    row["timestamp"], data["attribution"]["timestamp"], stored,
                    None if following is None else following["timestamp"]))
                try:
                    self._state(merged.rows, trial, count)  # only the rows just added
                except ValueError:
                    del merged.rows[count:]
                    report["dropped"] += 1
                    continue
                merged.state = trial
                if stored is not None and result["transition"] is None:
                    drop("transition")  # our recorded move does not follow from the merged window
                elif stored is not None and result["transition"].get("epoch") != stored.get("epoch"):
                    report["replaced"] += 1  # the move still follows, now appended under the merged epoch
                if result["eligible"]:
                    report["replayed"] += 1
                else:
                    report["excluded"] += 1
                    if data["result"]["eligible"]:
                        report["newly_excluded"] += 1
        flush()
        return merged.rows, report

    @staticmethod
    def _bound_root(rows):
        bound = rows[0]["data"]["root"]
        for row in rows[1:]:
            if row["event_type"] == "relocation":
                bound = row["data"]["to_root"]
        return bound

    def _reconcile_locked(self, access, ours, base, session, write_ours=False, check_binding=True, base_bytes=None):
        """Rewrite the ledger as base + replayed suffix, atomically, under the held lock.

        With check_binding, refuse (without writing) a result that would not load before it
        is committed: its recorded root is another checkout's and no committed ledger in
        HEAD or MERGE_HEAD is a prefix of it. `sync` commits at once instead and restores the
        previous ledger if that commit fails.
        """
        merged, report = self._replay_onto(base, ours, session)
        report["changed"] = merged is not None
        if merged is None:
            if not write_ours:
                return report
            merged = ours
        before = self._state(ours)["sessions"].get(session)
        after = self._state(merged)["sessions"].get(session)
        if before is not None and (after is None or after["enabled"] != before["enabled"]
                                   or after["generation"] != before["generation"]):
            raise ValueError("reconcile would not preserve the current session's state")
        if (check_binding and not activation.same_path(self._bound_root(merged), self.root)
                and not self._git_bound(merged)):
            raise ValueError("the reconciled ledger is bound to another checkout and would not load until it "
                             "is committed; run sync, which commits it, instead of reconcile")
        header = re.split(br"[\r\n]", base_bytes, maxsplit=1)[0] if base_bytes is not None else b""
        if report["changed"] and access.ledger_present and tuple(next(csv.reader([header.decode("utf-8")]))) == FIELDS:
            # Keep the validated same-schema blob intact, including its JSON spelling and line endings.
            suffix = io.StringIO(newline="")
            _write_ledger_csv(suffix, merged[len(base):], write_header=False)
            extra = suffix.getvalue().encode("utf-8")
            separator = b"\r\n" if extra and not base_bytes.endswith((b"\n", b"\r")) else b""
            self._replace_ledger_bytes(access, base_bytes + separator + extra)
        else:
            self._commit(merged, access)  # schema 1 must be upgraded as a whole on a write
        report["rows"] = len(merged)
        return report

    def _repository(self):
        """Return local checkout facts (or a refusal), without contacting the remote."""
        top = _git(self.root, "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            return None, "not_git_repository", _git_diagnostic(top.stderr)
        try:
            toplevel = Path(top.text()).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            return None, "not_git_repository", "unreadable git toplevel"
        if not activation.same_path(toplevel, self.root):
            return None, "root_not_git_toplevel", "git toplevel differs from the selected project root"
        # Never --short: with a tag of the same name it yields "heads/<name>".
        branch = _git(self.root, "symbolic-ref", "-q", "HEAD")
        branch_name = branch.text()[len("refs/heads/"):] if (
            branch.returncode == 0 and branch.text().startswith("refs/heads/")) else None
        local = _git(self.root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
        prefix = "refs/remotes/origin/"
        local_default = local.text()[len(prefix):] if (local.returncode == 0
                                                       and local.text().startswith(prefix)) else None
        merging = _git(self.root, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0
        return dict(branch=branch_name or None, local_default=local_default or None, merging=merging), None, None

    def _remote_default(self, sleep):
        # The local origin/HEAD can be stale. Only ask the remote after the session gate.
        remote, _ = self._network(sleep, "ls-remote", "--symref", "origin", "HEAD")
        for line in remote.text().splitlines() if remote.returncode == 0 else ():
            match = re.fullmatch(r"ref: refs/heads/(\S+)\s+HEAD", line.strip())
            if match:
                return match.group(1), None
        return None, _git_diagnostic(remote.stderr) or "the remote did not report its default branch"

    def _ref_ledger(self, ref):
        """Ledger bytes at `ref`, or None when that revision has no ledger at this path."""
        if _git(self.root, "rev-parse", "-q", "--verify", ref + "^{commit}").returncode != 0:
            raise ValueError("default branch ref %s is missing; fetch it first" % ref)
        spec = ref + ":" + self._relative_ledger()
        if _git(self.root, "cat-file", "-e", spec).returncode != 0:
            return None
        blob = _git(self.root, "cat-file", "blob", spec, timeout=_GIT_INDEX_TIMEOUT)
        if blob.returncode != 0:
            raise ValueError("cannot read " + spec)
        return blob.stdout

    def _network(self, sleep, *args, push=False):
        """Run a network git command, retrying only network-looking failures (2, 4, 8, 16 s)."""
        attempts = 0
        for delay in (*_PUSH_BACKOFF, None):
            attempts += 1
            done = _git(self.root, *args, timeout=_GIT_NETWORK_TIMEOUT, network=True, literal=not push)
            if done.returncode == 0 or delay is None or not _network_failure(done, push=push):
                return done, attempts
            sleep(delay)

    def _index_entry(self, merging=False):
        """Capture mode, object ID and stage for this path, or refuse if Git reports other flags."""
        relative = self._relative_ledger().encode("utf-8")
        listed = _git(self.root, "-c", "core.fsmonitor=false", "ls-files", "--stage", "--debug", "-z", "--",
                      self._relative_ledger())
        if listed.returncode != 0:
            raise ValueError("cannot inspect the ledger's index entry: " + _git_diagnostic(listed.stderr))
        entry, pending = b"", listed.stdout
        while pending:
            row, _, debug = pending.partition(b"\0")
            fields = re.fullmatch(rb"[0-7]{6} ([0-9a-f]{40}|[0-9a-f]{64}) ([0-3])\t" + re.escape(relative), row)
            flags = re.match(rb"(?:  [^\n]+\n){4}  size: [0-9]+\tflags: ([0-9a-fA-F]+)\n", debug)
            if fields is None or flags is None:
                raise ValueError("cannot read the ledger's index entry and flags")
            stage = int(fields[2])
            if int(flags[1], 16) != stage << 12 or bool(stage) != merging:
                raise ValueError("the ledger has an index state sync cannot restore; review it and retry")
            entry += row + b"\0"
            pending = debug[flags.end():]
        return entry

    def _restore_index(self, entry):
        """Restore only the ledger's mode, blob and stages; never replace the whole index."""
        relative = self._relative_ledger()
        if not entry:
            return _git(self.root, "update-index", "--force-remove", "--", relative,
                        timeout=_GIT_INDEX_TIMEOUT).returncode == 0
        # Remove the current entry before reinstalling its saved stage(s).
        oid = entry.split(b" ", 2)[1]
        remove = b"0 " + b"0" * len(oid) + b"\t" + relative.encode("utf-8") + b"\0"
        return _git(self.root, "update-index", "-z", "--index-info", stdin=remove + entry,
                    timeout=_GIT_INDEX_TIMEOUT).returncode == 0

    def _session_on(self, rows, session):
        """True when `session`'s latest on/off event in `rows` is on (sync only runs for an on session)."""
        return self._state(rows)["sessions"].get(session, {}).get("enabled") is True

    def reconcile(self, session, env=None, requested_root=None):
        """Main wins, replay ours: rebuild the working ledger on the fetched default branch's ledger.

        Uses `refs/remotes/origin/<default>` from the local origin/HEAD, as already fetched
        (no network). Only the ledger file changes; git's index and history are untouched.
        Refused with `session_not_on` unless `session` is on in the ledger. `requested_root` is set when the CLI
        moved a plain subdirectory to its primary checkout: the subdirectory is then refused
        (`root_not_primary_checkout`).
        """
        _string(session, "session")
        env = os.environ if env is None else env
        result = dict(status="disabled", changed=False, reasons=[])
        enabled, reason, details = sync_gate(self.root, env)
        if not enabled:
            result["reasons"].extend([reason] + details)
            return result
        result["sync_source"] = reason
        if details:
            result["sync_notes"] = details
        result["status"] = "refused"
        if requested_root is not None:
            return dict(result, reasons=["root_not_primary_checkout"], detail=ROOT_NOT_PRIMARY % self.root)
        repo, why, detail = self._repository()
        if repo is None:
            return dict(result, reasons=[why], detail=detail)
        with self._locked() as access:
            try:
                ours = self._load(access)
                self._state(ours)
            except ValueError as error:
                return dict(result, reasons=["ledger_invalid"], detail=_detail(error))
            if not ours:
                return dict(result, status="no_ledger", reasons=["no_ledger"])
            if not self._session_on(ours, session):
                return dict(result, reasons=["session_not_on"])
            if repo["local_default"] is None:
                return dict(result, reasons=["default_branch_unknown"], detail="run `git remote set-head origin --auto`")
            ref = "refs/remotes/origin/" + repo["local_default"]
            result["ref"] = ref
            try:
                blob = self._ref_ledger(ref)
                if blob is None:
                    return dict(result, status="ours_stands", reasons=["no_default_ledger"])
                base, _ = self._parse_ledger_bytes(blob)
                report = self._reconcile_locked(access, ours, base, session, base_bytes=blob)
                if report["changed"]:
                    self._load(access)
            except ValueError as error:
                return dict(result, reasons=["reconcile_failed"], detail=_detail(error))
        return dict(result, status="reconciled" if report["changed"] else "up_to_date",
                    changed=report["changed"], reconcile=report)

    def sync(self, session, push=False, env=None, sleep=None, requested_root=None):
        """Commit the exact ledger path to the current branch; with push, reconcile and push it.

        Enabled per project by a committed team.json (see `sync_gate`). Never force-pushes, never bypasses hooks, never stages
        another path. Refuses on a detached HEAD, the remote default branch (the local
        origin/HEAD and, with push, the remote's own answer), main, master, trunk,
        release/* and OPTIMAX_SYNC_PROTECTED globs, and with `session_not_on` unless `session`
        is on in the ledger (during a merge, in stage 2). A local staging or commit failure rolls back
        the original working bytes and any changes to this ledger's index entry only. After a successful commit,
        a failed push leaves the local commit in place. `requested_root` is set when
        the CLI moved a plain subdirectory to its primary checkout: sync commits the checkout it runs in, so it
        refuses (`root_not_primary_checkout`) rather than act on the primary's branch.
        """
        _string(session, "session")
        if type(push) is not bool:
            raise ValueError("push must be a boolean")
        env = os.environ if env is None else env
        sleep = time.sleep if sleep is None else sleep
        result = dict(status="disabled", committed=False, pushed=False, branch=None, reasons=[])
        enabled, reason, details = sync_gate(self.root, env)
        if not enabled:
            result["reasons"].extend([reason] + details)
            return result
        result["sync_source"] = reason
        if details:
            result["sync_notes"] = details
        relative = self._relative_ledger()

        def refuse(why, detail=None, status="refused"):
            result.update(status=status)
            result["reasons"].append(why)
            if detail:
                result["detail"] = _detail(detail)
            return result

        if requested_root is not None:
            return refuse("root_not_primary_checkout", ROOT_NOT_PRIMARY % self.root)
        repo, why, detail = self._repository()
        if repo is None:
            return refuse(why, detail)
        result["branch"] = repo["branch"]
        if not repo["merging"]:
            with self._locked(create=False) as access:
                if self._ledger_bytes(access, existence_only=True) is None:
                    return refuse("no_ledger", status="nothing_to_commit")
        if repo["branch"] is None:
            return refuse("detached_head")
        protected = _protected_reason(repo["branch"], repo["local_default"], env)
        if protected:
            return refuse(protected)
        overridden = _hooks_overridden(self.root)
        if overridden:
            return refuse("hooks_overridden", overridden)

        def resolve_default():
            if push:
                default, detail = self._remote_default(sleep)
                if default is None:
                    return None, refuse("default_branch_unknown", detail)
                protected = _protected_reason(repo["branch"], default, env)
                if protected:
                    return None, refuse(protected)
            else:
                default = repo["local_default"]
                if default is None:
                    return None, refuse("default_branch_unknown", "origin/HEAD is unset; run `git remote set-head origin --auto`")
            result["default_branch"] = default
            if _git(self.root, "cat-file", "-e", "HEAD:" + relative).returncode != 0:
                result["publication_notice"] = PUBLICATION_NOTICE
            return default, None

        if repo["merging"]:
            return self._sync_merge(result, session, refuse, resolve_default)
        # Keep the session gate and fetch/reconcile/stage sequence under the same ledger lock.
        with self._locked() as access:
            try:
                rows = self._load(access)
                on = self._session_on(rows, session)
            except ValueError as error:
                return refuse("ledger_invalid", error)
            if not rows:
                return refuse("no_ledger", status="nothing_to_commit")
            if not on:
                return refuse("session_not_on")
            try:
                entry = self._index_entry()
            except ValueError as error:
                return refuse("index_not_restorable", error)
            default, refusal = resolve_default()
            if refusal is not None:
                return refusal
            fetched = False
            if push:
                fetch, attempts = self._network(sleep, "fetch", "origin",
                                                "+refs/heads/%s:refs/remotes/origin/%s" % (default, default))
                result["fetch_attempts"] = attempts
                fetched = fetch.returncode == 0
                if not fetched:
                    result["reasons"].append("fetch_failed")
                    result["detail"] = _git_diagnostic(fetch.stderr)
            original = None
            rewritten = False

            def fail(why, detail):
                # Restore exactly what this call changed: the working ledger and its index entry.
                if rewritten:
                    self._replace_ledger_bytes(access, original)
                result["restored"] = self._restore_index(entry)
                return refuse(why, detail, status="commit_failed")

            if fetched:
                try:
                    blob = self._ref_ledger("refs/remotes/origin/" + default)
                    if blob is None:
                        result["reconcile"] = dict(changed=False, base_rows=0)
                    else:
                        base, _ = self._parse_ledger_bytes(blob)
                        original = self._ledger_bytes(access)
                        if original is None:
                            raise ValueError("ledger disappeared before reconciliation")
                        result["reconcile"] = self._reconcile_locked(access, rows, base, session,
                                                                     check_binding=False, base_bytes=blob)
                        rewritten = result["reconcile"]["changed"]
                except ValueError as error:
                    return refuse("reconcile_failed", error)
            add = _git(self.root, "add", "-f", "--", relative, timeout=_GIT_INDEX_TIMEOUT)
            if add.returncode != 0:
                return fail("add_failed", _git_diagnostic(add.stderr))
            staged = _git(self.root, "diff", "--cached", "--quiet", "--", relative)
            if staged.returncode == 0:
                result["reasons"].append("nothing_to_commit")
            elif staged.returncode == 1:
                commit = _git(self.root, "commit", "--only", "-m", SYNC_COMMIT_MESSAGE, "--",
                              ":(literal)" + relative, timeout=_GIT_COMMIT_TIMEOUT, literal=False)
                if commit.returncode != 0:
                    # A rejecting hook (or any other commit failure) is reported, never bypassed.
                    return fail("commit_failed", _git_diagnostic(commit.stderr or commit.stdout))
                result["committed"] = True
                head = _git(self.root, "rev-parse", "HEAD")
                oid = head.text() if head.returncode == 0 else ""
                result["commit"] = oid if re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid) else None
            else:
                return fail("diff_failed", _git_diagnostic(staged.stderr))
            try:
                self._load(access)
            except ValueError as error:
                return refuse("ledger_invalid_after_commit", error, status="commit_failed")
        if push:
            if not fetched:
                result["status"] = "push_failed"
                return result
            pushed, attempts = self._network(sleep, "push", "origin", "HEAD:refs/heads/" + repo["branch"],
                                             push=True)
            result["push_attempts"] = attempts
            if pushed.returncode != 0:
                result["reasons"].append("push_failed" if _network_failure(pushed, push=True) else "push_rejected")
                result.update(status="push_failed", detail=_git_diagnostic(pushed.stderr))
                return result
            result["pushed"] = True
        result["status"] = ("pushed" if result["pushed"] else "committed" if result["committed"]
                            else "nothing_to_commit")
        return result

    def _sync_merge(self, result, session, refuse, resolve_default):
        """During a merge of the default branch, resolve a conflicted ledger (main wins, replay ours)."""
        relative = self._relative_ledger()
        if not _git(self.root, "ls-files", "-u", "--", relative).text():
            return refuse("merge_in_progress", "finish the merge with git commit, then run sync again")
        with self._locked() as access:
            ours_blob = _git(self.root, "cat-file", "blob", ":2:" + relative, timeout=_GIT_INDEX_TIMEOUT)
            theirs_blob = _git(self.root, "cat-file", "blob", ":3:" + relative, timeout=_GIT_INDEX_TIMEOUT)
            if ours_blob.returncode != 0 or theirs_blob.returncode != 0:
                return refuse("merge_ledger_deleted", "the ledger was deleted on one side of the merge")
            try:
                ours, _ = self._parse_ledger_bytes(ours_blob.stdout)
                on = self._session_on(ours, session)
                base, _ = self._parse_ledger_bytes(theirs_blob.stdout)
            except ValueError as error:
                return refuse("ledger_invalid", error)
            # Conflict markers are not authoritative: only stage 2 can allow sync for this session.
            if not on:
                return refuse("session_not_on")
            try:
                entry = self._index_entry(merging=True)
            except ValueError as error:
                return refuse("index_not_restorable", error)
            default, refusal = resolve_default()
            if refusal is not None:
                return refusal
            merge_head = _git(self.root, "rev-parse", "-q", "--verify", "MERGE_HEAD^{commit}")
            default_head = _git(self.root, "rev-parse", "-q", "--verify",
                                "refs/remotes/origin/%s^{commit}" % default)
            if merge_head.returncode != 0 or merge_head.text() != default_head.text():
                return refuse("merge_not_default_branch", "only a merge of origin/%s is resolved automatically" % default)
            try:
                conflicted = self._read_ledger_bytes(access)
                if conflicted is None:
                    raise ValueError("working ledger is missing; restore the conflicted file before syncing")
                result["reconcile"] = self._reconcile_locked(access, ours, base, session, write_ours=True,
                                                              base_bytes=theirs_blob.stdout)
            except ValueError as error:
                return refuse("reconcile_failed", error)
            add = _git(self.root, "add", "-f", "--", relative, timeout=_GIT_INDEX_TIMEOUT)
            if add.returncode != 0:
                # Restore exactly what this call changed: the conflicted working ledger and its index entry.
                self._replace_ledger_bytes(access, conflicted)
                result["restored"] = self._restore_index(entry)
                return refuse("add_failed", _git_diagnostic(add.stderr), status="commit_failed")
            self._load(access)
        result.update(status="merge_resolved", next_step=(
            "The ledger conflict is resolved and staged. Conclude the merge you started with "
            "`git commit --no-edit`, then run `sync --push` again."))
        result["reasons"].append("merge_in_progress")
        return result


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _json_object(text, flag):
    """Parse an optional JSON-object flag value; anything else is one clear error."""
    if text is None:
        return None
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise ValueError(flag + " must be a JSON object")
    return value


def _ledger_holders(directory, session, exclude=None, needle=None):
    """The holders only; `_ledger_scan` also says whether the scan finished."""
    return _ledger_scan(directory, session, exclude, needle)[0]


def _ledger_scan(directory, session, exclude=None, needle=None):
    """(holders, incomplete): true when a file, byte or time limit cuts the scan short.

    Users whose `*-model-perf.csv` in `directory` already records `session` (best effort, read-only).

    Use the hook's bounded event scan for session ownership. With `needle`, use the text search for run-id hints.
    """
    needles = None if needle is None else (needle.encode("utf-8"), needle.replace('"', '""').encode("utf-8"))
    suffix = "-model-perf.csv"
    try:
        with activation._ledger_directory(directory) as dir_fd:
            names = sorted(name for name in os.listdir(directory if dir_fd is None else dir_fd)
                           if name.endswith(suffix) and name != exclude
                           and activation._eligible_ledger_id(name[:-len(suffix)]))
            deadline, holders = _monotonic() + _HOLDER_BUDGET, []
            incomplete = len(names) > _HOLDER_FILES
            for name in names[:_HOLDER_FILES]:
                if _monotonic() > deadline:
                    incomplete = True
                    break
                try:
                    path = Path(directory) / name if dir_fd is None else name
                    user = name[:-len(suffix)]
                    if needles is None:
                        matches, truncated = activation._file_has_session(path, user, session, deadline, dir_fd, _monotonic)
                        incomplete |= truncated
                    else:
                        matches = _file_contains(path, needles, dir_fd=dir_fd)
                    if matches:
                        holders.append(user)
                except (OSError, ValueError):
                    continue
                if _monotonic() >= deadline:
                    incomplete = True  # the file may have been cut short by the deadline
            return holders, incomplete
    except OSError:
        return [], False


def _stray_ledger(directory, user, primary=None):
    """Describe a ledger left at a root that main() no longer uses (never migrates or writes).

    A copy that is only a prefix of the primary checkout's ledger (a linked worktree carrying the committed ledger)
    holds nothing the primary lacks, so it is not stray."""
    path = Path(directory) / "model-perf" / (user + "-model-perf.csv")
    try:
        if path.is_symlink() or not path.is_file():
            return None
    except OSError:
        return None
    try:
        engine = Engine(directory, user)
        rows = engine._load()
        state = engine._state(rows)
        pending = len([run for run in state["runs"] if run not in state["assessments"]])
    except (OSError, ValueError, TypeError):
        pending = None
    else:
        try:
            ours = Engine(primary, user)._load() if primary is not None else None
        except (OSError, ValueError, TypeError):
            ours = None
        if ours is not None and len(rows) <= len(ours) and all(
                Engine._row_key(old) == Engine._row_key(new) for old, new in zip(rows, ours)):
            return None
    return dict(path=str(path), pending_runs=pending,
                hint="not migrated; to assess runs recorded there rerun with --exact-root --root %s" % directory)


def _unknown_run_text(root, given, user, verb="assess", run_id=None, base=None):
    """`unknown run_id` for an assess given a subdirectory root: it looked in the primary checkout's ledger, where an
    older version's run (recorded under the subdirectory) is not. Names the stray ledger and --exact-root.

    `base` keeps the caller's own refusal text (the incomplete owner scan) and only appends the stray-ledger
    hint, as CHANGELOG.md promises both texts for a run left in a subdirectory ledger."""
    stray = _stray_ledger(given, user, root)
    text = base if base is not None else (
        "run %s is not in this ledger: unknown run_id in the ledger at the project root %s "
        "(--root %s was normalized to it)" % (run_id, root, given) if run_id is not None else
        "unknown run_id in the ledger at the project root %s (--root %s was normalized to it)" % (root, given))
    if stray is not None:
        pending = "?" if stray["pending_runs"] is None else stray["pending_runs"]
        return ("%s; a ledger left at %s holds %s pending run(s): to %s runs recorded there rerun with "
                "--exact-root --root %s" % (text, stray["path"], pending, verb, given))
    return "%s; if the run was recorded under %s, rerun with --exact-root --root %s" % (text, given, given)


def _command_root(argument, command, exact):
    """(root the engine uses, root as given). The controller works on the primary checkout, like the guard."""
    given = Path(argument).resolve(strict=True)
    if not given.is_dir():
        raise ValueError("root must be an existing project directory")
    primary = activation.primary_root(given)
    if command in ("sync", "reconcile"):
        # sync follows the checkout it is given (a linked worktree has its own branch and its own copy of the
        # ledger), but a plain subdirectory is no checkout: it is refused with the primary named.
        if given != primary and not exact and not (given / ".git").exists():
            return primary, given
        return given, given
    if exact:
        if command in ("on", "prepare") and given != primary:
            raise ValueError("--exact-root cannot be used with %s here: the project root is the primary "
                             "checkout %s; rerun with --root %s" % (command, primary, primary))
        return given, given
    return primary, given


_REQUEST_COMMANDS = ("prepare", "assess", "import-history", "relocate")
_REQUEST_LIMIT = 4 << 20
_AUTO_USER = "auto"


def _ready_command(root, session, platform):
    """`command(user_argument)` -> the ready `on` command line for the ask texts."""
    script = Path(__file__).resolve()

    def command(user_argument):
        # The same single-word rule as the hook's commands (activation._shell_path): a path or session with a
        # character the shell would still expand is replaced by its placeholder.
        return "python3 -I -B %s --root %s %s on --user %s --platform %s" % (
            activation._shell_path(script, "<path-to-optimax>/performance.py"),
            activation._shell_path(root, "<project-root>"),
            _session_argument(session), user_argument, platform or "<claude|codex>")
    return command


def _resolve_user(value, root, session=None, platform=None, command=None):
    """(user id, {"source", "note"}) for `--user`: a given id is used as is; absent or `auto` uses
    activation.resolve_user. If it needs human input, offer a read-only status check unless the user asked for `on`."""
    if value is not None and not (isinstance(value, str) and value.lower() == _AUTO_USER):
        return value, {"source": "flag", "note": None}
    holders, incomplete = _ledger_scan(Path(root) / "model-perf", session) if session else ([], False)
    # A partial holder list proves nothing: with an incomplete scan the session ledger step is skipped.
    found = activation.resolve_user(root, env=os.environ,
                                    session_user=holders[0] if len(holders) == 1 and not incomplete else None,
                                    team_check=team_committed)
    if incomplete:
        found = dict(found, note=" ".join(filter(None, (found.get("note"),
                     "the session-ledger scan was incomplete (more than %d ledgers, a byte limit, or the %s s budget ran out), "
                     "so no id was taken from a ledger; pass --user to be sure." % (_HOLDER_FILES, _HOLDER_BUDGET)))))
    if found["ask"]:
        prefix = "--user auto " + ("needs a choice: " if found["ask"] == "continuity" else "found no user id: ")
        if command == "on":
            raise ValueError(prefix + activation.ask_text(found, _ready_command(root, session, platform)))
        placeholder = "<chosen-id>" if found["ask"] == "continuity" else "<your-id>"
        status = "python3 -I -B %s --root %s %s status --user %s" % (
            activation._shell_path(Path(__file__).resolve(), "<path-to-optimax>/performance.py"),
            activation._shell_path(root, "<project-root>"), _session_argument(session), placeholder)
        raise ValueError(prefix + activation._ask_for_status(found, placeholder).rstrip() + " Run `" + status + "`.")
    if not found["user_id"]:
        raise ValueError("OPTIMAX_USER is set but is not a valid user id (letters, digits, _, ., -); fix or unset it, "
                         "or pass --user <id>")
    return found["user_id"], {"source": found["source"], "note": found["note"]}


def _user_fields(result, root, user, info, command, pin_user):
    """Output-only fields `user`, `user_source` and `user_note`; `on` also saves the project pin (never a ledger key)."""
    notes = [info["note"]] if info["note"] else []
    if command == "on":
        pinned = activation.read_pin(root)
        if pinned is None or (pin_user and pinned != user):
            try:
                activation.write_pin(root, user)
            except (OSError, ValueError) as error:
                notes.append("pin_not_written: this project's user id could not be saved (%s); it is resolved again "
                             "next time." % " ".join(str(error).splitlines())[:200])
        elif pinned != user:
            notes.append("this project's saved user id is %s; this command used %s. Add --pin-user to make %s the "
                         "project's id." % (pinned, user, user))
    result = dict(result, user=user, user_source=info["source"])
    if notes:
        result["user_note"] = " ".join(notes)
    return result


def _read_stdin_text():
    stream = getattr(sys.stdin, "buffer", None)
    raw = stream.read(_REQUEST_LIMIT + 1) if stream is not None else sys.stdin.read(_REQUEST_LIMIT + 1)
    if len(raw) > _REQUEST_LIMIT:
        raise ValueError("request on stdin is larger than %d bytes" % _REQUEST_LIMIT)
    return raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw


def _read_request_file(path):
    """A request file, bounded like stdin: at most _REQUEST_LIMIT bytes."""
    with open(path, "rb") as stream:
        raw = stream.read(_REQUEST_LIMIT + 1)
    if len(raw) > _REQUEST_LIMIT:
        raise ValueError("request file is larger than %d bytes" % _REQUEST_LIMIT)
    return raw.decode("utf-8-sig")


def _inside_model_perf(path):
    for candidate in dict.fromkeys((os.path.abspath(path), os.path.realpath(path))):
        for directory in Path(candidate).parents:
            if directory.name == "model-perf":
                return True
            if not directory.name:
                continue
            try:
                if directory.samefile(directory.with_name("model-perf")):
                    return True
            except OSError:
                pass  # No accessible directory with the canonical name at this level.
    return False


def _call_with_request(name, function, request, reserved=(), **given):
    """function(**request, **given), but a wrong field set is a one-line ValueError, never Python's TypeError text.

    `reserved` are the parameters the controller supplies itself (the session): a request may not set them."""
    parameters = inspect.signature(function).parameters
    fields = [field for field in parameters if field not in reserved and field not in given]
    unknown = sorted(key for key in request if key not in fields)
    if unknown:
        raise ValueError("%s does not accept %s; its fields are %s" % (name, _names(unknown), ", ".join(fields)))
    missing = [field for field in fields
               if parameters[field].default is inspect.Parameter.empty and field not in request]
    if missing:
        raise ValueError("%s needs %s in its JSON request" % (name, _names(missing)))
    return function(**request, **given)


def _request_object(arguments):
    """The JSON request of prepare, assess, import-history or relocate: stdin (`-`), --json or a file."""
    given = [item for item in (arguments.request, arguments.inline_json) if item is not None]
    if not given:
        raise ValueError("this command requires a JSON request: pass it on stdin (`%s -` with a heredoc), as "
                         "--json '<json>' or as a request file path" % arguments.command)
    if len(given) > 1:
        raise ValueError("pass the request in exactly one of: a file path, - (stdin) or --json")
    if arguments.inline_json is not None:
        text = arguments.inline_json
    elif arguments.request == "-":
        text = _read_stdin_text()
        if not text.strip():
            raise ValueError("the request on stdin is empty: send the JSON object with a heredoc "
                             "(`%s - <<'EOF'` ... `EOF`)" % arguments.command)
    else:
        if _inside_model_perf(arguments.request):
            raise ValueError("a request file must not be inside model-perf/ (that directory holds the ledgers): "
                             "send the JSON on stdin instead (`%s - <<'EOF'` ... `EOF`)" % arguments.command)
        text = _read_request_file(arguments.request)
    try:
        request = json.loads(text)
    except RecursionError:
        raise ValueError("request is nested too deeply")
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    return request


def main(argv=None):
    parser = _Parser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--user", default=None,
                        help="the ledger's user id; omit it or pass `auto` to use OPTIMAX_USER, the session's ledger, "
                             "a saved id, or a local GitHub or GitLab login. Optimax may ask if no id is found or a "
                             "detected id conflicts with an unsynced ledger; if git times out, GitLab is skipped and "
                             "any question says 'git was too slow'.")
    parser.add_argument("--session")  # required by every command except doctor (checked below)
    parser.add_argument("--platform", choices=("claude", "codex"))
    parser.add_argument("--complexity", choices=("low", "medium", "high", "super_high"))
    parser.add_argument("--native-context", help="JSON object describing current native mode and settings")
    parser.add_argument("--instruction-context", help="JSON object describing host instruction context")
    parser.add_argument("--scope", choices=SCOPES, help="with on/off: also save a standing default for this scope")
    parser.add_argument("--source", choices=SESSION_SOURCES,
                        help="with on: how the session was enabled (auto:* requires a matching standing default)")
    parser.add_argument("--sync", action="store_true",
                        help="retired in 0.6.0 and refused: commit .optimax/team.json with \"sync\": \"on\" instead")
    parser.add_argument("--push", action="store_true",
                        help="with sync: fetch the default branch, reconcile, then push the current branch")
    parser.add_argument("--exact-root", action="store_true",
                        help="use --root verbatim instead of its primary checkout (to assess runs left in a "
                             "ledger at a subdirectory or linked worktree; refused for on and prepare there)")
    parser.add_argument("--pin-user", action="store_true",
                        help="with on: save the resolved user id as this project's id (replacing a different saved one)")
    parser.add_argument("--allow-second-user", action="store_true",
                        help="with on/off: record the session under --user although another user's ledger "
                             "here already holds it")
    parser.add_argument("--repair", action="store_true",
                        help="with doctor: keep the longest valid prefix of a damaged ledger after saving a copy")
    parser.add_argument("--json", dest="inline_json", metavar="JSON",
                        help="the request of prepare/assess as inline JSON instead of a file path or `-` (stdin)")
    parser.add_argument("--reason", help="with abandon: why the run was abandoned (echoed, never stored)")
    helper = parser.add_mutually_exclusive_group()
    helper.add_argument("--agent-id", help="with abandon: the Claude Agent result's ID")
    helper.add_argument("--task-name", help="with abandon: the Codex task name (defaults to the reservation token)")
    helper.add_argument("--no-helper-id", action="store_true",
                        help="with abandon: close without a target; on Claude Code it "
                             "records no agent ID to match and cannot block by ID, on Codex a root token "
                             "message can still be denied")
    parser.add_argument("command", choices=("status", "on", "off", "prepare", "assess", "abandon", "import-history",
                                            "adopt-policy", "relocate", "sync", "reconcile", "doctor"))
    parser.add_argument("request", nargs="?",
                        help="prepare/assess: a request file path or `-` for stdin; abandon: the run_id")
    arguments = None
    try:
        arguments = parser.parse_args(argv)
        command = arguments.command
        if arguments.session is None and command != "doctor":
            raise ValueError("the following arguments are required: --session")
        root, given = _command_root(arguments.root, command, arguments.exact_root)
        if arguments.pin_user and command != "on":
            raise ValueError("--pin-user is only valid for on")
        user, user_info = _resolve_user(arguments.user, root, arguments.session, arguments.platform, arguments.command)
        engine = Engine(root, user)
        if arguments.native_context is not None and command != "on":
            raise ValueError("--native-context is only valid for on")
        if arguments.scope is not None and command not in ("on", "off"):
            raise ValueError("--scope is only valid for on and off")
        if arguments.source is not None and command != "on":
            raise ValueError("--source is only valid for on")
        if arguments.allow_second_user and command not in ("on", "off"):
            raise ValueError("--allow-second-user is only valid for on and off")
        if arguments.repair and command != "doctor":
            raise ValueError("--repair is only valid for doctor")
        if arguments.reason is not None and command != "abandon":
            raise ValueError("--reason is only valid for abandon")
        if command != "abandon":
            for flag, present in (("--agent-id", arguments.agent_id is not None),
                                  ("--task-name", arguments.task_name is not None),
                                  ("--no-helper-id", arguments.no_helper_id)):
                if present:
                    raise ValueError(flag + " is only valid for abandon")
        if arguments.inline_json is not None and command not in _REQUEST_COMMANDS:
            raise ValueError("this command does not accept --json")
        if arguments.sync:
            raise ValueError(SYNC_FLAG_RETIRED)
        if arguments.push and command != "sync":
            raise ValueError("--push is only valid for sync")
        native_context = _json_object(arguments.native_context, "--native-context")
        if arguments.instruction_context is not None and command != "on":
            raise ValueError("--instruction-context is only valid for on")
        instruction_context = _json_object(arguments.instruction_context, "--instruction-context")
        code = 0
        if command == "doctor":
            if arguments.request is not None:
                raise ValueError("doctor does not accept a request file")
            result = engine.doctor(repair=arguments.repair)
        elif command == "adopt-policy":
            if arguments.request is not None:
                raise ValueError("adopt-policy does not accept a request file")
            result = engine.adopt_policy()
        elif command in ("sync", "reconcile"):
            if arguments.request is not None:
                raise ValueError("this command does not accept a request file")
            requested = str(given) if root != given else None
            result = (engine.sync(arguments.session, push=arguments.push, requested_root=requested)
                      if command == "sync" else engine.reconcile(arguments.session, requested_root=requested))
            code = 1 if result["status"] in ("refused", "commit_failed", "push_failed") else 0
            primary = activation.primary_root(given)
            if given != primary and not (set(result.get("reasons", ())).isdisjoint(_WORKTREE_NOTE_REASONS)):
                result["linked_worktree_note"] = LINKED_WORKTREE_NOTE % (given, primary, primary)
        elif command in ("status", "on", "off"):
            if arguments.request is not None:
                raise ValueError("this command does not accept a request file")
            result = (engine.status(arguments.session, platform=arguments.platform) if command == "status"
                      else engine.set_enabled(arguments.session, command == "on",
                                              platform=arguments.platform, complexity=arguments.complexity,
                                              native_context=native_context, instruction_context=instruction_context,
                                              source=arguments.source or "explicit", scope=arguments.scope,
                                              sync=arguments.sync, allow_second_user=arguments.allow_second_user))
        elif command == "abandon":
            if arguments.request is None:
                raise ValueError("abandon requires a run_id: abandon <run_id> [--reason TEXT]")
            try:
                result = engine.abandon(arguments.request, reason=arguments.reason, session=arguments.session,
                                        agent_id=arguments.agent_id, task_name=arguments.task_name,
                                        no_helper_id=arguments.no_helper_id)
            except ValueError as error:
                message = str(error)
                if root == given or ("belongs to another project" not in message
                                     and "the owner check could not finish" not in message):
                    raise
                if "belongs to another project" in message:
                    raise ValueError(_unknown_run_text(root, given, user, "abandon", arguments.request)) from None
                raise ValueError(_unknown_run_text(root, given, user, "abandon", arguments.request, base=message)) from None
        else:
            request = _request_object(arguments)
            if command == "relocate":
                result = _call_with_request(command, engine.relocate, request)
            elif command == "prepare":
                result = _call_with_request(command, engine.prepare, request, session=arguments.session)
                if result.get("platform") == "codex":
                    result.update(codex_guard_trust())
                    if result["guard_trust"] != "unverified":
                        result["guard_trust_notice"] = GUARD_TRUST_NOTICE
            elif command == "assess":
                try:
                    result = _call_with_request(command, engine.assess, request, session=arguments.session,
                                                platform_hint=arguments.platform)
                except ValueError as error:
                    if str(error) != "unknown run_id" or root == given:
                        raise
                    raise ValueError(_unknown_run_text(root, given, user)) from None
            else:
                result = _call_with_request(command, engine.import_history, request)
        result = dict(result, root=str(root))
        result = _user_fields(result, root, user, user_info, command, arguments.pin_user)
        if root != given:
            result["root_normalized_from"] = str(given)
            stray = _stray_ledger(given, user, root)
            if stray is not None:
                result["stray_ledger"] = stray
    except (OSError, UnicodeError, ValueError, NotImplementedError, RuntimeError, csv.Error) as error:
        # RuntimeError includes RecursionError (a deeply nested ledger row or request) and the "could not
        # determine home directory" lookup failure.
        print("error: " + " ".join((str(error) or type(error).__name__).splitlines()), file=sys.stderr)
        return 1
    except TypeError:
        # Python's own text ("... missing 3 required positional arguments ...") means nothing to the user.
        print("error: the request of %s has a value of the wrong JSON type or shape; fix the request and retry"
              % (arguments.command if arguments is not None else "this command"), file=sys.stderr)
        return 1
    print(_json(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
