"""Stdlib controller for one canonical project and explicit user.

All durable state is one versioned CSV. flock on the project directory (POSIX)
or msvcrt locking on a per-project file in the user profile cache (Windows)
serializes cooperating controllers; fsync and atomic rename publish updates
without lock or state sidecars in the project. Requires a local filesystem;
Windows controllers must share the same resolved profile with a writable cache.
Network filesystems are unsupported. The trusted host resolves exact model IDs, discovers supported
rungs, dispatches natively, and independently reviews actual execution receipts.
This engine never launches agents or changes native/global model settings.

adopt_policy() or the first successful prepare appends ordered v1-to-v2-to-v3-to-v4-to-v5-to-v6
policy events (one row per step; skipping a version is invalid). Historical rows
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

A ledger tracked by git in this repository is bound to its repository, not its
path. The `sync` command, enabled per project by a committed `.optimax/team.json` with
`"sync": "on"`, commits (and with --push, reconciles against the remote default branch and
pushes) only the exact ledger path; hooks never sync.
"""
import argparse
from contextlib import contextmanager, ExitStack, nullcontext
import csv
import ctypes
from datetime import datetime, timezone
import errno
try:
    import fcntl
except ImportError:  # Windows: lock a per-project file in the profile cache
    fcntl = None
    import msvcrt
import fnmatch
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid

# Match a ceiling supported by both older C-long and newer Py_ssize_t codecs.
_CSV_FIELD_LIMIT = min(sys.maxsize, (1 << (ctypes.sizeof(ctypes.c_long) * 8 - 1)) - 1)
_CSV_READER_CODE = """
import csv
import io
import json
import sys
csv.field_size_limit(int(sys.argv[1]))
try:
    stream = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", newline="")
    reader = csv.DictReader(stream, strict=True)
    header = reader.fieldnames or []
    rows = list(reader)
except (csv.Error, UnicodeError):
    print("invalid ledger CSV", file=sys.stderr)
    raise SystemExit(1)
print(json.dumps([header, rows], ensure_ascii=True, separators=(",", ":")))
"""

try:
    from .ladder import (_FLOORS, _LADDERS, _TRACK_FIELDS, _validate_fields, ADVICE_FLOORS, CONTEXTUAL_ADVISOR_POLICIES,
                         FIFTH_POLICY_VERSION, FOURTH_POLICY_VERSION, NEXT_POLICY, POLICY_VERSION, V4_TO_V5_STEPS,
                         policy, policy_lineage, recommend)
    from .session_policy import advisor_context, execution_contract, orchestrator_recommendation
    from .instruction_audit import audit_instructions
    from . import activation
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ladder import (_FLOORS, _LADDERS, _TRACK_FIELDS, _validate_fields, ADVICE_FLOORS, CONTEXTUAL_ADVISOR_POLICIES,
                        FIFTH_POLICY_VERSION, FOURTH_POLICY_VERSION, NEXT_POLICY, POLICY_VERSION, V4_TO_V5_STEPS,
                        policy, policy_lineage, recommend)
    from session_policy import advisor_context, execution_contract, orchestrator_recommendation
    from instruction_audit import audit_instructions
    import activation

SCHEMA_VERSION = "2"
PROJECTIONS = ("platform", "role", "tier", "run_id", "epoch")
FIELDS = ("schema_version", "sequence", "timestamp", "event_type", "user_id", *PROJECTIONS, "data")
LEGACY_FIELDS = tuple(field for field in FIELDS if field != "tier")
SESSION_SOURCES = ("explicit", "auto:project", "auto:env", "auto:user")
SCOPES = ("project", "user")
EVENT_TYPES = {"metadata", "session", "transition", "launch", "assessment", "legacy_import", "policy_adoption", "advisor_context", "relocation"}


def _string(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 4096:
        raise ValueError(label + " must be a nonempty string of at most 4096 characters")

def _validate_mode(platform, mode):
    if mode not in ("direct", "codex-ultra", "claude-ultracode"):
        raise ValueError("invalid mode")
    if mode != "direct" and not mode.startswith(platform + "-"):
        raise ValueError("mode must match platform")


def _validate_capabilities(validation, models):
    selection = recommend(validation)
    if not isinstance(models, dict):
        raise ValueError("models must map logical family to resolved exact model ID")
    track = validation["track"]
    ladders, _ = policy(validation.get("policy_version", POLICY_VERSION))
    ladder = ladders[(track["platform"], track["role"])]
    for step in validation["available_steps"]:
        family = ladder[step][0]
        if family not in models:
            raise ValueError("models must resolve every available family")
        _string(models[family], "exact model ID")
    return selection



def _validate_assessment_request(request):
    for field in ("run_id", "effective_model_id", "effective_effort", "execution_id"):
        _string(request[field], field)
    if type(request["score"]) is not int or not 0 <= request["score"] <= 5:
        raise ValueError("score must be an integer from 0 to 5")
    if type(request["verified"]) is not bool:
        raise ValueError("verified must be a boolean")


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


_LOCK_TIMEOUT_DEFAULT = 60


def _lock_timeout():
    """Seconds to wait for another controller's ledger lock; OPTIMAX_LOCK_TIMEOUT overrides the default."""
    raw = os.environ.get("OPTIMAX_LOCK_TIMEOUT", "").strip()
    if not raw:
        return _LOCK_TIMEOUT_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not math.isfinite(value) or value < 0:
        raise ValueError("OPTIMAX_LOCK_TIMEOUT must be a non-negative number of seconds")
    return value


def _acquire(try_lock):
    """Retry `try_lock` (True when acquired, False on contention) until the lock timeout passes.

    An unbounded wait would let one stalled controller (for example a commit hook under the
    lock) hang every other controller, so a busy lock fails with a clear, bounded error. The
    budget counts the time slept between attempts, so the bound needs no clock of its own.
    """
    budget = _lock_timeout()
    waited = 0.0
    delay = 0.01
    while not try_lock():
        if waited >= budget:
            raise ValueError("ledger busy: another Optimax controller holds the lock (waited %g seconds; "
                             "retry, or raise OPTIMAX_LOCK_TIMEOUT)" % budget)
        pause = min(delay, budget - waited)
        time.sleep(pause)
        waited += pause
        delay = min(delay * 2, 0.25)


def _read_ledger_csv(stream):
    try:
        reader = csv.DictReader(stream, strict=True)
        return tuple(reader.fieldnames or ()), list(reader)
    except csv.Error:
        # Discard the failed parse and reuse the guarded descriptor, never its path.
        stream.seek(0)
    with subprocess.Popen(
            [sys.executable, "-I", "-c", _CSV_READER_CODE, str(_CSV_FIELD_LIMIT)],
            stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            shell=False, close_fds=True) as process:
        try:
            output, _ = process.communicate()
        except BaseException:
            process.kill()
            process.wait()
            raise
        if process.returncode:
            raise ValueError("isolated ledger CSV reader failed")
    try:
        payload = json.loads(output.decode("utf-8"))
    except (UnicodeError, ValueError, AttributeError):
        raise ValueError("invalid isolated ledger CSV response") from None
    if (not isinstance(payload, list) or len(payload) != 2
            or not isinstance(payload[0], list)
            or any(not isinstance(field, str) for field in payload[0])
            or not isinstance(payload[1], list)
            or any(not isinstance(row, dict)
                   or any(not isinstance(field, str) or (value is not None and not isinstance(value, str))
                          for field, value in row.items())
                   for row in payload[1])):
        raise ValueError("invalid isolated ledger CSV response")
    return tuple(payload[0]), payload[1]

def _write_ledger_csv(stream, rows):
    # The parser counts decoded characters, excluding CSV quoting and encoding.
    field_limit = _CSV_FIELD_LIMIT
    for field in FIELDS:
        if len(field) > field_limit:
            raise ValueError(f"CSV header field {field} exceeds parser field limit {field_limit}")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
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
    payload = _json(rows)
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


def _migrated_step(source, tier, floor, available, version, advice_level):
    """Step for the first track of `tier` after the retired `source` track.

    The source step maps through V4_TO_V5_STEPS when it is a Claude track recorded under v4;
    every other source (Codex at any version, Claude at v5) keeps its index because the ladders
    did not change. A source of another tier (business_doc merging into design) that sits at
    its own policy version's tier floor starts at the target floor instead. The result is
    never below the target floor and moves up to the next supported rung when unavailable
    (ValueError if none)."""
    platform, role = source["platform"], source["role"]
    if platform == "claude" and source["policy_version"] == FOURTH_POLICY_VERSION:
        mapped = V4_TO_V5_STEPS[(platform, role)][source["step"]]
    else:
        mapped = source["step"]
    if role == "executor" and source["tier"] != tier:
        if source["step"] <= policy(source["policy_version"])[1][platform][source["tier"]]:
            mapped = floor
    provisional = dict(platform=platform, role=role, tier=tier,
                       step=max(mapped, floor), model_id="validation", epoch="validation")
    return recommend(dict(track=provisional, available_steps=available, assessments=[],
                          policy_version=version, advice_level=advice_level))["selected_step"]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _key(track):
    return (track["platform"], track["role"], track["tier"])


def _earlier_model_ids(rows, track):
    """Exact model IDs this track (platform, role, tier) held in epochs before its current one."""
    key = _key(track)
    return {row["data"]["model_id"] for row in rows
            if row["event_type"] == "transition" and _key(row["data"]) == key
            and row["data"]["epoch"] != track["epoch"]}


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
ROOT_NOT_PRIMARY = ("sync and reconcile act on one git checkout, and the --root given is not the project's "
                    "primary checkout; run them with --root set to %s")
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
        return "cannot inspect core.hooksPath: " + _detail(shown.stderr)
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
        if Path(top.stdout.decode("utf-8").strip()).resolve(strict=True) != Path(primary).resolve(strict=True):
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


class Engine:
    """Reserve settings and record independently reviewed execution receipts."""

    def __init__(self, root, user):
        if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", user):
            raise ValueError("user must be an explicit safe user ID (letters, digits, _, ., -)")
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("root must be an existing project directory")
        self.user = user
        self.directory = self.root / "model-perf"
        self.path = self.directory / (user + "-model-perf.csv")
        self._root_identity = self.root.stat()

    @contextmanager
    def _locked(self):
        if fcntl is None:
            with self._locked_windows():
                with self._transaction(None) as access:
                    yield access
            return
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            def try_flock():
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as error:
                    if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                        return False
                    raise
                return True

            _acquire(try_flock)
            self._check_root_identity(descriptor)
            self._safe_paths()
            self._check_root_identity(descriptor)
            with self._transaction(descriptor) as access:
                yield access
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    @contextmanager
    def _locked_windows(self):
        # Directories cannot be opened or locked on Windows, and a sidecar in the
        # project would alter the ledger directory, so lock outside the project.
        digest = hashlib.sha256(str(self.root).lower().encode("utf-8")).hexdigest()[:32]
        # Keep one namespace across processes with different temp environments.
        # Retain lock files: unlinking can split active locks across file objects.
        lock_directory = Path.home() / ".optimax" / "locks"
        lock_directory.mkdir(parents=True, exist_ok=True)
        lock_path = lock_directory / (digest + ".lock")
        with open(lock_path, "a+b") as stream:
            def try_lock():
                stream.seek(0)
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    if error.errno != errno.EACCES:  # CRT lock contention
                        raise
                    return False
                return True

            _acquire(try_lock)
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
        current = self.root.stat(follow_symlinks=False)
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
                                     else self.directory.stat(follow_symlinks=False))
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
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            try:
                if directory_fd is None:
                    descriptor = os.open(self.path, flags)
                else:
                    descriptor = os.open(self.path.name, flags, dir_fd=directory_fd)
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
                    raise self._undecodable(descriptor, error) from None
                except UnicodeError:
                    raise  # other decoding errors keep their own type
                except ValueError as error:
                    raise self._damaged(None, "not readable as CSV: " + str(error)) from None
        rows, bound = self._validate_rows(header, rows)
        if bound != (str(self.root) if expected_root is None else expected_root):
            # A git-tracked ledger is bound to its repository, not its path. Never
            # applied to an explicit relocation origin, and never written as a row.
            if expected_root is not None or not self._git_bound(rows):
                if expected_root is not None:
                    raise ValueError("ledger project binding mismatch: the given from_root %s does not match "
                                     "the ledger's bound root %s" % (expected_root, bound))
                raise ValueError("ledger project binding mismatch: ledger is bound to project root %s, not %s; "
                                 "if this project moved, verify it and run: performance.py --root %s --user %s "
                                 "--session <session> relocate <request.json> with {\"from_root\": \"%s\"}"
                                 % (bound, self.root, self.root, self.user, bound))
        return rows

    def _damaged(self, line, detail):
        """ValueError for a ledger that failed validation: names the file, physical line and remedy.

        Rows are never skipped or repaired, so every command that reads a damaged ledger fails
        with this message. `line` is the physical line (the header is line 1), or None.
        """
        where = "ledger %s" % self.path if line is None else "ledger %s line %d" % (self.path, line)
        return ValueError("%s failed validation (%s). The controller never skips or repairs rows, and nothing "
                          "was changed. Remedy: restore the file from git history or a backup, then retry; if a "
                          "newer Optimax wrote it, upgrade Optimax instead. Do not delete or hand-edit it."
                          % (where, detail))

    def _undecodable(self, descriptor, error):
        """UnicodeDecodeError for a ledger that is not UTF-8: same type, now naming the file, line and remedy.

        The whole file is re-read from the already-opened descriptor (never by path) so the line
        of the first bad byte can be counted; the error type is kept for existing callers.
        """
        os.lseek(descriptor, 0, os.SEEK_SET)
        payload = b"".join(iter(lambda: os.read(descriptor, 1 << 16), b""))
        try:
            payload.decode("utf-8")
        except UnicodeDecodeError as found:
            line = payload.count(b"\n", 0, found.start) + 1
            return UnicodeDecodeError(found.encoding, found.object, found.start, found.end,
                                      str(self._damaged(line, "not valid UTF-8 text")))
        return error

    def _validate_rows(self, header, rows):
        """Validate parsed CSV rows; return (normalized rows, bound root after relocations)."""
        header = tuple(header)
        if header not in (FIELDS, LEGACY_FIELDS):
            raise self._damaged(1, "unsupported or corrupt ledger header")
        version = SCHEMA_VERSION if header == FIELDS else "1"
        projections = tuple(field for field in PROJECTIONS if field in header)
        if not rows:
            raise self._damaged(None, "ledger metadata is missing")
        for index, row in enumerate(rows, 1):
            if (set(row) != set(header) or row["schema_version"] != version
                    or row["sequence"] != str(index) or row["user_id"] != self.user
                    or row["event_type"] not in EVENT_TYPES):
                raise self._damaged(index + 1, "unsupported or corrupt ledger event")
            try:
                parsed = datetime.fromisoformat(row["timestamp"])
                if parsed.tzinfo is None:
                    raise ValueError()
                data = json.loads(row["data"])
                if not isinstance(data, dict):
                    raise ValueError()
                projected = _projection(data)
                if any(projected[field] != row[field] for field in projections):
                    raise ValueError()
                # Normalize only in memory; the next successful mutation commits
                # schema 2 atomically without rewriting historical event data.
                row.update(schema_version=SCHEMA_VERSION, **projected, data=data)
            except (TypeError, ValueError, AttributeError):
                raise self._damaged(index + 1, "corrupt ledger timestamp, projections or event data") from None
        metadata_policy = rows[0]["data"].get("policy_version")
        try:
            policy(metadata_policy)
        except ValueError as error:
            raise self._damaged(2, str(error)) from None
        metadata = rows[0]["data"]
        bound = metadata.get("root")
        if (rows[0]["event_type"] != "metadata" or not isinstance(bound, str)
                or not os.path.isabs(bound) or os.path.normpath(bound) != bound
                or metadata != {"root": bound, "user_id": self.user, "policy_version": metadata_policy}):
            raise self._damaged(2, "ledger project, user or policy binding mismatch")
        for index, row in enumerate(rows[1:], 1):
            if row["event_type"] == "metadata":
                raise self._damaged(index + 2, "duplicate ledger metadata")
            if row["event_type"] == "relocation":
                data = row["data"]
                target = data.get("to_root")
                if (set(data) != {"from_root", "to_root"} or data["from_root"] != bound
                        or not isinstance(target, str) or not os.path.isabs(target)
                        or os.path.normpath(target) != target or target == bound):
                    raise self._damaged(index + 2, "invalid ledger relocation")
                bound = target
        return rows, bound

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
        if toplevel != self.root:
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
        with tempfile.TemporaryFile() as raw:
            raw.write(payload)
            raw.seek(0)
            stream = io.TextIOWrapper(raw, encoding="utf-8", newline="")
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
                elif directory_fd is None:
                    os.replace(temporary, self.path)
                else:
                    os.replace(temporary, self.path.name,
                               src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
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

    def _state(self, rows):
        active = rows[0]["data"]["policy_version"] if rows else POLICY_VERSION
        state = dict(sessions={}, tracks={}, runs={}, assessments={}, executions=set(),
                     imports=set(), policy_version=active, windows={}, lineage_totals={}, epochs={},
                     session_generations={}, retired={}, launched={})
        position = 0
        try:
            for index, row in enumerate(rows[1:], 1):
                position = index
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
                    if previous == FOURTH_POLICY_VERSION:
                        state["retired"] = {key: track for key, track in state["tracks"].items()
                                            if key not in kept}
                    elif previous != FIFTH_POLICY_VERSION:
                        state["retired"] = {}
                    state["tracks"] = kept
                    if target == POLICY_VERSION:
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
                    if ladders[(data["platform"], data["role"])][data["step"]] != (data["family"], data["effort"]):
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
                    _validate_fields(data["attribution"], *policy(run["policy_version"]))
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
        except (KeyError, TypeError, IndexError):
            raise self._damaged(position + 2, "corrupt ledger event structure") from None
        except ValueError as error:
            raise self._damaged(position + 2, str(error)) from None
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
        if epoch in epochs:
            raise ValueError("transition epoch is not fresh")
        epochs.add(epoch)

        models, available = data["models"], data["available_steps"]
        if not isinstance(models, dict):
            raise ValueError("invalid stored models")
        for step in available:
            family = ladders[(data["platform"], data["role"])][step][0]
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
        timestamp = _validate_fields(record, *policy(version))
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
                            "assessments": [item[2] for item in window["records"]]})
        result["eligible_count"] = window["count"]
        result["excluded_count"] = state["lineage_totals"].get(lineage, 0) - window["count"]
        return result

    @staticmethod
    def _reported_source(event):
        if event is None or event.get("source") is None:
            return None
        return event["source"] if event["source"] in SESSION_SOURCES else "unknown"

    def _status(self, session, state):
        tracks = []
        for _, track in sorted(state["tracks"].items()):
            result = self._recommend(track, state)
            tracks.append(dict(track, eligible_count=result["eligible_count"],
                               window_run_ids=result["window_run_ids"], average=result["average"]))
        latest = state["sessions"].get(session)
        return dict(enabled=state["sessions"].get(session, {}).get("enabled", False),
                    session_state="unset" if latest is None else ("on" if latest["enabled"] else "off"),
                    source=self._reported_source(latest),
                    activation=activation.resolve(self.root, team_check=team_committed),
                    session=session, user_id=self.user, root=str(self.root), ledger=str(self.path),
                    policy_version=state["policy_version"], tracks=tracks,
                    pending_migrations=[dict(platform=key[0], role=key[1], tier=key[2],
                                             from_epoch=track["epoch"], from_step=track["step"])
                                        for key, track in sorted(state["retired"].items(),
                                                                 key=lambda item: tuple(map(str, item[0])))],
                    execution_contract=execution_contract(state["sessions"].get(session, {}).get("enabled", False)),
                    pending_runs=self._pending_runs(state, session))

    @staticmethod
    def _pending_runs(state, session):
        """This session's reservations in its current generation that have no assessment yet.

        Derived from existing launch and assessment rows only, so no event type is added and an
        older controller reads the same ledger. Age is measured from each launch row's timestamp.
        """
        current = state["sessions"].get(session)
        if current is None:
            return []
        now = datetime.fromisoformat(_now())
        pending = []
        for run_id, run in state["runs"].items():
            if (run["session"] != session or run["session_generation"] != current["generation"]
                    or run_id in state["assessments"]):
                continue
            launched = datetime.fromisoformat(state["launched"][run_id])
            pending.append(dict(run_id=run_id, role=run["role"], tier=run["tier"], family=run["family"],
                                model_id=run["model_id"], effort=run["effort"],
                                age_seconds=max(0, int((now - launched).total_seconds()))))
        return pending

    def relocate(self, from_root):
        """Record an explicitly verified project move without rewriting history."""
        if (not isinstance(from_root, str) or not os.path.isabs(from_root)
                or os.path.normpath(from_root) != from_root or from_root == str(self.root)):
            raise ValueError("from_root must be a different absolute normalized path")
        with self._locked() as root_fd:
            rows = self._load(root_fd, from_root)
            if not rows:
                raise ValueError("ledger metadata is missing")
            self._state(rows)
            self._append(rows, "relocation", {"from_root": from_root, "to_root": str(self.root)})
            self._commit(rows, root_fd)
        return {"from_root": from_root, "to_root": str(self.root)}

    def status(self, session):
        _string(session, "session")
        with self._locked() as root_fd:
            return self._status(session, self._state(self._load(root_fd)))

    def _require_backed_source(self, source):
        """Refuse an auto:* activation unless a standing default of exactly that source applies."""
        resolved = activation.resolve(self.root)
        if resolved["default"] != "on" or resolved["source"] != source:
            raise ValueError("source %s is not backed by an applicable standing default" % source)
        if resolved["user_id"] is not None and resolved["user_id"] != self.user:
            raise ValueError("standing default belongs to a different user than --user")

    def set_enabled(self, session, enabled, platform=None, complexity=None, native_context=None,
                    instruction_context=None, source="explicit", scope=None, sync=False):
        """Turn Optimax on or off for a session.

        `source` records how the session was enabled ("explicit" or a backed "auto:*" default).
        `scope` ("project" or "user") additionally saves a standing default after the ledger
        write. A repeated state change is idempotent: no new ledger row is written, and the
        reported `source` stays that of the existing session event. `sync=True` (the retired
        `--sync` flag) is refused before any write: sync is enabled per project by team.json.
        """
        _string(session, "session")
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
            self._require_backed_source(source)
        if native_context is not None and (not enabled or platform is None):
            raise ValueError("native_context requires on and an explicit platform")
        if instruction_context is not None and not enabled:
            raise ValueError("instruction_context requires on")
        suggestions = None
        if enabled:
            platforms = ("claude", "codex") if platform is None else (platform,)
            suggestions = dict(applied=False, recommendations=[dict(
                platform=item, **orchestrator_recommendation(item, complexity, native_context)) for item in platforms])
            instruction_audit = audit_instructions(platform, instruction_context)
        with self._locked() as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            if source != "explicit" and session in state["sessions"]:
                raise ValueError("session %s already has an explicit state; an auto:* activation is refused "
                                 "(check session_state with status)" % session)
            ending = []
            if state["sessions"].get(session, {}).get("enabled") != enabled:
                # Off ends the generation, so its unassessed reservations become ineligible.
                ending = [] if enabled else self._pending_runs(state, session)
                self._initialize(rows)
                self._append(rows, "session", dict(session=session, enabled=enabled, generation=uuid.uuid4().hex,
                                                   source=source))
                self._commit(rows, root_fd)
                state = self._state(rows)
            result = self._status(session, state)
            if not enabled:
                result["pending_runs_excluded_by_off"] = ending
            if suggestions is not None:
                result["orchestrator_suggestion"] = suggestions
                result["instruction_audit"] = instruction_audit
            self._confirm_mutation_namespace(root_fd)
        if scope is not None:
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
        return result

    def _transition_payload(self, platform, role, tier, step, models, available, reason, previous,
                            policy_version, advice_level, epoch):
        ladders, _ = policy(policy_version)
        family, effort = ladders[(platform, role)][step]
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
                mode="direct", advice_level=None, purpose=None, complexity=None, needed=False,
                allow_model_revert=False):
        """Reserve settings; purpose/complexity optionally enforce consultation policy."""
        _string(session, "session")
        if type(allow_model_revert) is not bool:
            raise ValueError("allow_model_revert must be a boolean")
        if platform not in ("codex", "claude") or role not in ("executor", "advisor"):
            raise ValueError("invalid platform or role")
        consultation = None
        if role == "advisor":
            if tier is not None:
                raise ValueError("advisor has no complexity tier; omit it or use null")
            if type(needed) is not bool:
                raise ValueError("needed must be a boolean")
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
            if advice_level is not None or purpose is not None or complexity is not None or needed:
                raise ValueError("consultation context is Advisor-only")
        _validate_mode(platform, mode)
        ladder = _LADDERS[(platform, role)]
        floor = ADVICE_FLOORS[advice_level] if role == "advisor" else _FLOORS[platform][tier]
        provisional = dict(platform=platform, role=role, tier=tier, step=floor,
                           model_id="validation", epoch="validation")
        validation = dict(track=provisional, available_steps=available_steps, assessments=[])
        if role == "advisor":
            validation["advice_level"] = advice_level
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
                requested = models[track["family"]]
                # A flip back to an id this track already left is a revert: refuse it, unless the host says so.
                if not allow_model_revert and requested in _earlier_model_ids(rows, track):
                    raise ValueError("model revert refused: this track already moved from %s to %s; pass the current "
                                     "id from `status` (%s), or set \"allow_model_revert\": true in the prepare "
                                     "request if the host really rolled back"
                                     % (requested, track["model_id"], track["model_id"]))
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
            pending = self._pending_runs(self._state(rows), session)
            # Not stored in the ledger: what the PreToolUse dispatch guard reads. Codex hides the brief from hooks,
            # so there the task name (`ox_<first 12 of run_id>_<label>`) carries the marker.
            extra = {"task_name_marker": "ox_" + run["run_id"][:12]} if platform == "codex" else {}
            return dict(run, brief_marker="optimax-run: " + run["run_id"], pending_runs=pending, **extra)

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

    def assess(self, run_id, score, effective_model_id, effective_effort, execution_id, verified, session=None):
        """Record the trusted host's review and actual execution receipt.

        verified=True attests independent review provenance, which this engine
        cannot inspect. Substituted, unverified, disabled or cached executions
        remain historical outcomes and never enter performance windows.

        `session` is the caller's session (for example after /clear). Assessment is legitimate
        from any session, so it never changes eligibility; the result instead reports
        `run_session` and `cross_session` when a session is named.
        """
        request = dict(run_id=run_id, score=score, effective_model_id=effective_model_id,
                       effective_effort=effective_effort, execution_id=execution_id, verified=verified)
        _validate_assessment_request(request)
        if session is not None:
            _string(session, "session")
        with self._locked() as root_fd:
            rows = self._load(root_fd)
            state = self._state(rows)
            if run_id not in state["runs"]:
                raise ValueError("unknown run_id")
            previous = state["assessments"].get(run_id)
            run_session = state["runs"][run_id]["session"]
            if previous:
                if previous["request"] != request:
                    raise ValueError("run is already assessed with a different outcome")
                self._confirm_mutation_namespace(root_fd)
                result = previous["result"]
            else:
                result = self._append_assessment(rows, state, request)
                self._commit(rows, root_fd)
        if session is None:
            return result
        return dict(result, run_session=run_session, cross_session=session != run_session)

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
        """Append rows (re-sequenced) only if the whole ledger still replays through validation."""
        candidate = merged + [dict(row, sequence=str(len(merged) + offset + 1))
                              for offset, row in enumerate(rows)]
        try:
            self._state(candidate)
        except ValueError:
            return False
        merged[:] = candidate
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
        state = self._state(merged)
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
        candidate = list(merged)
        for item in prelude:
            if item["event_type"] == "advisor_context" and _key(item["data"]) == _key(data):
                context = dict(item["data"], epoch=track["epoch"])
                if not self._try_append(candidate, [self._with_data(item, context)]):
                    return False
        anchored = dict(data, epoch=track["epoch"], reason=track["reason"],
                        previous_epoch=track["previous_epoch"])
        if not self._try_append(candidate, [self._with_data(row, anchored)]):
            return False
        merged[:] = candidate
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
                      newly_excluded=0, reanchored=0, dropped=0, kept_pending=0, dropped_rows={})
        if prefix == len(base):
            return None, report

        def drop(kind):
            report["dropped_rows"][kind] = report["dropped_rows"].get(kind, 0) + 1

        merged = [dict(row, data=json.loads(_json(row["data"]))) for row in base]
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
                saved, kept = list(merged), []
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
                    merged[:] = saved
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
                state = self._state(merged)
                if request["run_id"] not in state["runs"]:
                    continue  # its launch no longer matches; counted as a dropped pair above
                if request["run_id"] in state["assessments"]:
                    drop("assessment")
                    continue
                stored = data["result"]["transition"]
                following = suffix[index + 1] if index + 1 in consumed else None
                candidate = list(merged)
                result = self._append_assessment(candidate, state, request, replayed=(
                    row["timestamp"], data["attribution"]["timestamp"], stored,
                    None if following is None else following["timestamp"]))
                try:
                    self._state(candidate)
                except ValueError:
                    report["dropped"] += 1
                    continue
                merged[:] = candidate
                if stored is not None and (result["transition"] is None
                                           or result["transition"].get("epoch") != stored.get("epoch")):
                    drop("transition")  # our recorded move does not follow from the merged window
                if result["eligible"]:
                    report["replayed"] += 1
                else:
                    report["excluded"] += 1
                    if data["result"]["eligible"]:
                        report["newly_excluded"] += 1
        flush()
        return merged, report

    @staticmethod
    def _bound_root(rows):
        bound = rows[0]["data"]["root"]
        for row in rows[1:]:
            if row["event_type"] == "relocation":
                bound = row["data"]["to_root"]
        return bound

    def _reconcile_locked(self, access, ours, base, session, write_ours=False, check_binding=True):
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
        if check_binding and self._bound_root(merged) != str(self.root) and not self._git_bound(merged):
            raise ValueError("the reconciled ledger is bound to another checkout and would not load until it "
                             "is committed; run sync, which commits it, instead of reconcile")
        self._commit(merged, access)
        report["rows"] = len(merged)
        return report

    def _repository(self, network=False, sleep=None):
        """Return (facts, refusal reason, detail) for the git checkout at PROJECTROOT.

        `local_default` comes from refs/remotes/origin/HEAD; with `network`, the remote is
        always asked as well (`remote_default`, from `git ls-remote --symref origin HEAD`),
        because a local origin/HEAD can be stale.
        """
        top = _git(self.root, "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            return None, "not_git_repository", _detail(top.stderr)
        try:
            toplevel = Path(top.text()).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            return None, "not_git_repository", "unreadable git toplevel"
        if toplevel != self.root:
            return None, "root_not_git_toplevel", "git toplevel is " + str(toplevel)
        # Never --short: with a tag of the same name it yields "heads/<name>".
        branch = _git(self.root, "symbolic-ref", "-q", "HEAD")
        branch_name = branch.text()[len("refs/heads/"):] if (
            branch.returncode == 0 and branch.text().startswith("refs/heads/")) else None
        local = _git(self.root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
        prefix = "refs/remotes/origin/"
        local_default = local.text()[len(prefix):] if (local.returncode == 0
                                                       and local.text().startswith(prefix)) else None
        remote_default, remote_detail = None, None
        if network:
            remote, _ = self._network(sleep or time.sleep, "ls-remote", "--symref", "origin", "HEAD")
            for line in remote.text().splitlines() if remote.returncode == 0 else ():
                match = re.fullmatch(r"ref: refs/heads/(\S+)\s+HEAD", line.strip())
                if match:
                    remote_default = match.group(1)
                    break
            if remote_default is None:
                remote_detail = _detail(remote.stderr) or "the remote did not report its default branch"
        merging = _git(self.root, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0
        return dict(branch=branch_name or None,
                    local_default=local_default or None, remote_default=remote_default,
                    remote_detail=remote_detail, merging=merging), None, None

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

    def _index_entry(self):
        """The ledger's current index entry (`git ls-files -s` bytes), to restore it on failure."""
        listed = _git(self.root, "ls-files", "-s", "--", self._relative_ledger())
        return listed.stdout if listed.returncode == 0 else None

    def _restore_index(self, entry):
        """Put the ledger's index entry back exactly as it was; touches no other path."""
        relative = self._relative_ledger()
        if entry is None:
            return False
        if entry.strip():
            return _git(self.root, "update-index", "--index-info", stdin=entry,
                        timeout=_GIT_INDEX_TIMEOUT).returncode == 0
        return _git(self.root, "update-index", "--force-remove", "--", relative,
                    timeout=_GIT_INDEX_TIMEOUT).returncode == 0

    def _session_on(self, rows, session):
        """True when `session`'s latest on/off event in `rows` is on (sync only runs for an on session)."""
        return self._state(rows)["sessions"].get(session, {}).get("enabled") is True

    def reconcile(self, session, env=None, requested_root=None):
        """Main wins, replay ours: rebuild the working ledger on the fetched default branch's ledger.

        Uses `refs/remotes/origin/<default>` from the local origin/HEAD, as already fetched
        (no network). Only the ledger file changes; git's index and history are untouched.
        Refused with `session_not_on` unless `session` is on in the ledger. `requested_root`
        is set when the CLI moved a subdirectory or linked worktree to its primary checkout;
        the checkout the caller named is then refused (`root_not_primary_checkout`).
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
        if repo["local_default"] is None:
            return dict(result, reasons=["default_branch_unknown"],
                        detail="run `git remote set-head origin --auto`")
        ref = "refs/remotes/origin/" + repo["local_default"]
        result["ref"] = ref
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
            try:
                blob = self._ref_ledger(ref)
                if blob is None:
                    return dict(result, status="ours_stands", reasons=["no_default_ledger"])
                base, _ = self._parse_ledger_bytes(blob)
                report = self._reconcile_locked(access, ours, base, session)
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
        is on in the ledger (during a merge, in our side of the conflicted ledger). On any
        failure after it changed the ledger or its index entry, both are restored.
        `requested_root` is set when the CLI moved a subdirectory or linked worktree to its
        primary checkout: sync commits and pushes the checkout it runs in, so it refuses
        (`root_not_primary_checkout`) rather than acting on the primary's branch.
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
        repo, why, detail = self._repository(network=push, sleep=sleep)
        if repo is None:
            return refuse(why, detail)
        result["branch"] = repo["branch"]
        if repo["branch"] is None:
            return refuse("detached_head")
        for default in (repo["local_default"], repo["remote_default"]):
            protected = _protected_reason(repo["branch"], default, env)
            if protected:
                return refuse(protected)
        overridden = _hooks_overridden(self.root)
        if overridden:
            return refuse("hooks_overridden", overridden)
        if push and repo["remote_default"] is None:
            return refuse("default_branch_unknown", repo["remote_detail"])
        if not push and repo["local_default"] is None:
            return refuse("default_branch_unknown", "origin/HEAD is unset; run `git remote set-head origin --auto`")
        default = repo["remote_default"] if push else repo["local_default"]
        result["default_branch"] = default
        if _git(self.root, "cat-file", "-e", "HEAD:" + relative).returncode != 0:
            result["publication_notice"] = PUBLICATION_NOTICE
        if repo["merging"]:
            return self._sync_merge(result, default, session, refuse)
        # Only an on session syncs. Checked before any fetch, and again under the commit lock.
        with self._locked() as access:
            try:
                current = self._load(access)
                self._state(current)
            except ValueError as error:
                return refuse("ledger_invalid", error)
            if current and not self._session_on(current, session):
                return refuse("session_not_on")
        fetched = False
        if push:
            fetch, attempts = self._network(sleep, "fetch", "origin",
                                            "+refs/heads/%s:refs/remotes/origin/%s" % (default, default))
            result["fetch_attempts"] = attempts
            if fetch.returncode == 0:
                fetched = True
            else:
                result["reasons"].append("fetch_failed")
                result["detail"] = _detail(fetch.stderr)
        with self._locked() as access:
            try:
                rows = self._load(access)
                self._state(rows)
            except ValueError as error:
                return refuse("ledger_invalid", error)
            if not rows:
                result["status"] = "nothing_to_commit"
                result["reasons"].append("no_ledger")
                return result
            if not self._session_on(rows, session):
                return refuse("session_not_on")
            entry = self._index_entry()
            rewritten = False

            def fail(why, detail, status="commit_failed"):
                # Restore exactly what this call changed: the working ledger and its index entry.
                if rewritten:
                    self._commit(rows, access)
                result["restored"] = self._restore_index(entry)
                return refuse(why, detail, status=status)

            if fetched:
                try:
                    blob = self._ref_ledger("refs/remotes/origin/" + default)
                    if blob is None:
                        result["reconcile"] = dict(changed=False, base_rows=0)
                    else:
                        base, _ = self._parse_ledger_bytes(blob)
                        result["reconcile"] = self._reconcile_locked(access, rows, base, session,
                                                                     check_binding=False)
                        rewritten = result["reconcile"]["changed"]
                except ValueError as error:
                    return fail("reconcile_failed", error, status="refused")
            add = _git(self.root, "add", "-f", "--", relative, timeout=_GIT_INDEX_TIMEOUT)
            if add.returncode != 0:
                return fail("add_failed", add.stderr)
            staged = _git(self.root, "diff", "--cached", "--quiet", "--", relative)
            if staged.returncode == 0:
                result["reasons"].append("nothing_to_commit")
            elif staged.returncode == 1:
                commit = _git(self.root, "commit", "--only", "-m", SYNC_COMMIT_MESSAGE, "--",
                              ":(literal)" + relative, timeout=_GIT_COMMIT_TIMEOUT, literal=False)
                if commit.returncode != 0:
                    # A rejecting hook (or any other commit failure) is reported, never bypassed.
                    return fail("commit_failed", commit.stderr + " " + commit.stdout.decode("utf-8", "replace"))
                result["committed"] = True
                result["commit"] = _git(self.root, "rev-parse", "HEAD").text()
            else:
                return fail("diff_failed", staged.stderr)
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
                result.update(status="push_failed", detail=_detail(pushed.stderr))
                return result
            result["pushed"] = True
        result["status"] = ("pushed" if result["pushed"] else "committed" if result["committed"]
                            else "nothing_to_commit")
        return result

    def _sync_merge(self, result, default, session, refuse):
        """During a merge of the default branch, resolve a conflicted ledger (main wins, replay ours)."""
        relative = self._relative_ledger()
        if not _git(self.root, "ls-files", "-u", "--", relative).text():
            return refuse("merge_in_progress", "finish the merge with git commit, then run sync again")
        merge_head = _git(self.root, "rev-parse", "-q", "--verify", "MERGE_HEAD^{commit}")
        default_head = _git(self.root, "rev-parse", "-q", "--verify",
                            "refs/remotes/origin/%s^{commit}" % default)
        if merge_head.returncode != 0 or merge_head.text() != default_head.text():
            return refuse("merge_not_default_branch",
                          "only a merge of origin/%s is resolved automatically" % default)
        ours_blob = _git(self.root, "cat-file", "blob", ":2:" + relative, timeout=_GIT_INDEX_TIMEOUT)
        theirs_blob = _git(self.root, "cat-file", "blob", ":3:" + relative, timeout=_GIT_INDEX_TIMEOUT)
        if ours_blob.returncode != 0 or theirs_blob.returncode != 0:
            return refuse("merge_ledger_deleted", "the ledger was deleted on one side of the merge")
        with self._locked() as access:
            try:
                ours, _ = self._parse_ledger_bytes(ours_blob.stdout)
                base, _ = self._parse_ledger_bytes(theirs_blob.stdout)
            except ValueError as error:
                return refuse("ledger_invalid", error)
            # The working ledger holds conflict markers, so the session is read from our side.
            if not self._session_on(ours, session):
                return refuse("session_not_on")
            if access.directory_present:
                directory = access.directory_fd
                try:
                    os.stat(self.path.name if directory is not None else self.path,
                            dir_fd=directory, follow_symlinks=False)
                    access.ledger_present = True
                except FileNotFoundError:
                    pass
            try:
                result["reconcile"] = self._reconcile_locked(access, ours, base, session, write_ours=True)
            except ValueError as error:
                return refuse("reconcile_failed", error)
            add = _git(self.root, "add", "-f", "--", relative, timeout=_GIT_INDEX_TIMEOUT)
            if add.returncode != 0:
                return refuse("add_failed", add.stderr, status="commit_failed")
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


def main(argv=None):
    parser = _Parser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--session", required=True)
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
    parser.add_argument("command", choices=("status", "on", "off", "prepare", "assess", "import-history", "adopt-policy",
                                            "relocate", "sync", "reconcile"))
    parser.add_argument("request", nargs="?")
    try:
        arguments = parser.parse_args(argv)
        # The guard and SessionStart hook resolve the ledger at the primary checkout, so a
        # subdirectory or linked worktree --root must address the same ledger.
        requested = Path(arguments.root).resolve()
        ledger_root = activation.primary_root(requested) if requested.is_dir() else requested
        normalized_from = str(requested) if ledger_root != requested else None
        engine = Engine(ledger_root, arguments.user)
        command = arguments.command
        if arguments.native_context is not None and command != "on":
            raise ValueError("--native-context is only valid for on")
        if arguments.scope is not None and command not in ("on", "off"):
            raise ValueError("--scope is only valid for on and off")
        if arguments.source is not None and command != "on":
            raise ValueError("--source is only valid for on")
        if arguments.sync:
            raise ValueError(SYNC_FLAG_RETIRED)
        if arguments.push and command != "sync":
            raise ValueError("--push is only valid for sync")
        native_context = _json_object(arguments.native_context, "--native-context")
        if arguments.instruction_context is not None and command != "on":
            raise ValueError("--instruction-context is only valid for on")
        instruction_context = _json_object(arguments.instruction_context, "--instruction-context")
        if command == "adopt-policy":
            if arguments.request is not None:
                raise ValueError("adopt-policy does not accept a request file")
            result = engine.adopt_policy()
        elif command in ("sync", "reconcile"):
            if arguments.request is not None:
                raise ValueError("this command does not accept a request file")
            result = (engine.sync(arguments.session, push=arguments.push, requested_root=normalized_from)
                      if command == "sync"
                      else engine.reconcile(arguments.session, requested_root=normalized_from))
            if normalized_from is not None:
                result = dict(result, root_normalized_from=normalized_from)
            print(_json(result))
            return 1 if result["status"] in ("refused", "commit_failed", "push_failed") else 0
        elif command in ("status", "on", "off"):
            if arguments.request is not None:
                raise ValueError("this command does not accept a request file")
            result = (engine.status(arguments.session) if command == "status"
                      else engine.set_enabled(arguments.session, command == "on",
                                              platform=arguments.platform, complexity=arguments.complexity,
                                              native_context=native_context, instruction_context=instruction_context,
                                              source=arguments.source or "explicit", scope=arguments.scope,
                                              sync=arguments.sync))
        else:
            if arguments.request is None:
                raise ValueError("this command requires a JSON request file")
            request = json.loads(Path(arguments.request).read_text(encoding="utf-8"))
            if not isinstance(request, dict):
                raise ValueError("request must be an object")
            if command == "relocate":
                result = engine.relocate(**request)
            elif command == "prepare":
                result = engine.prepare(session=arguments.session, **request)
            elif command == "assess":
                result = engine.assess(session=arguments.session, **request)
            else:
                result = engine.import_history(**request)
    except (OSError, UnicodeError, ValueError, TypeError, NotImplementedError, RecursionError, csv.Error) as error:
        print("error: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 1
    if normalized_from is not None:
        result = dict(result, root_normalized_from=normalized_from)
    print(_json(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
