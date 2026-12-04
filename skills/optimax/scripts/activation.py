"""Optimax standing-default activation preferences and the read-only SessionStart hook.

A preference file holds only consent metadata (who set a default, on or off, at which
scope, under which activation policy version). It never holds scores, transitions or
session state and is not a learning store. Defaults are written only by
`performance.py on|off --scope project|user`; the `hook` command never writes anything,
never reads the ledger (it only checks that the `model-perf/` directory exists) and never enables a
session: it only emits fixed-template context that tells the model to run the normal
explicit `on` flow. Standard library only; this module imports no sibling scripts.

Precedence of defaults (an explicit session on/off, checked by the model through
`performance.py status`, outranks all of these): kill switch (`OPTIMAX_AUTOACTIVATE=0`)
> project preference > `OPTIMAX_DEFAULT` > user preference > unset. The first layer
that is set wins, except that a project preference that exists but is invalid (corrupt, foreign,
older policy, user mismatch) blocks the layers below it. Project records are bound to their
checkout by `root`, and preference files must be owned by the current uid. A team file
never enables activation: it only ever yields `suggest: true`.

Ledger git sync (0.6.0) is enabled per project only: a `PROJECTROOT/.optimax/team.json` with
`"sync": "on"` that is committed unchanged in git HEAD. Precedence: kill switch, then
`OPTIMAX_SYNC=0` (a personal opt-out), then that team setting; otherwise sync is disabled.
`OPTIMAX_SYNC=1` and the retired personal sync consent files never enable it. This module
never runs git: the caller (performance.py) supplies `team_check`, which verifies the commit
with read-only git; without it a team "sync": "on" reports `team_unverified` and stays off.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import time
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

ACTIVATION_POLICY_VERSION = "activation-v1"

PROJECT_PREFS = "activation.local.json"
USER_PREFS = "activation.json"
TEAM_FILE = "team.json"
GITIGNORE_LINE = "activation*.json"
TEAM_PATH = ".optimax/team.json"  # relative to the git toplevel, for the caller's HEAD check
_TEAM_SETTINGS = ("suggest", "sync")
_TEAM_VALUES = ("on", "off")
# Personal sync consent files written by 0.4.0-0.5.0 (`on --scope X --sync`). Since 0.6.0
# they are ignored and reported (`sync_consent_ignored`), never deleted automatically;
# `off --scope` and `clear-default` still remove them.
PROJECT_SYNC = "sync.local.json"
USER_SYNC = "sync.json"
_SYNC_ON_VALUES = ("1", "true", "yes", "on")
_SYNC_OFF_VALUES = ("0", "false", "no", "off")

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")  # same rule as performance.py user IDs
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SET_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
_PATH_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,300}")  # control characters and very long paths get a placeholder
_RECORD_KEYS = frozenset(("schema", "user_id", "default", "scope", "policy_version", "set_at", "set_by"))
_PROJECT_KEYS = _RECORD_KEYS | {"root"}  # plus "root_id" outside a real .git directory
_SCOPES = ("project", "user")
_SOURCES = {"project": "auto:project", "env": "auto:env", "user": "auto:user"}
_KILL_VALUES = ("0", "false", "no", "off")
_PREF_LIMIT = 16384
_STDIN_LIMIT = 65536
_STDIN_DEADLINE = 3.5  # seconds for one hook payload in total; partial JSON at the deadline fails open
_WINDOWS = os.name == "nt"

# Context stack (Optimax context-stack skill). The manifest is $OPTIMAX_STACK_HOME/manifest.json (default
# ~/.optimax/stack) and activates three tools: Graphify, agentmemory and LeanCTX. The hook only reads a few small
# files to decide whether to add one routing-reminder line; it never imports the skill's scripts, spawns, or touches
# the network.
_STACK_SCHEMA = "optimax-context-stack/v1"
_STACK_MANIFEST_LIMIT = 262144
_STACK_CONSENT_LIMIT = 131072
_STACK_TOOLS = {"graphify": ("graphify-mcp", "stdio"), "agentmemory": ("agentmemory", "stdio"),
                "leanctx": ("lean-ctx", "stdio")}
_STACK_ALIASES = {"agentmemory": ("cli",)}
_STACK_SUFFIXES = (".exe", ".cmd", ".ps1", ".bat", ".mjs")
_STACK_HOST_PARTS = (".claude", ".codex", ".pi")
_STACK_HOSTS = ("claude", "codex", "opencode", "pi")
_STACK_ACTIVE = ("graphify", "agentmemory", "leanctx")  # wire consent for a retired tool (rtk, context_mode) is ignored
_STACK_LINE = (
    "Optimax context stack is wired here; route by job: orient with Graphify first (graph), agentmemory for "
    "memory, LeanCTX for reads, AST, sandbox execution, search and web fetch (ctx_url_read, never curl or wget a "
    "large page), and the plain host shell for shell commands (no compressor). A compressed view is never source "
    "for an edit: re-read the exact bytes first and never write compression markers. Details: the "
    "context-stack skill (`/optimax:context-stack`, Codex `$context-stack`).")

_TEAM_SYNC_LINE = (
    "Optimax: this project's .optimax/team.json turns on model-perf ledger sync. When that file is committed "
    "unchanged in HEAD and Optimax is on, `performance.py sync` commits this user's ledger (user id, session and "
    "run ids, model ids, efforts, scores) to git and `sync --push` pushes it. The first sync returns a "
    "publication_notice: show it to the user. A user can opt out with OPTIMAX_SYNC=0; `status` shows "
    "activation.sync and sync_reasons.")

# SessionStart wording shared by the startup and resume or compact texts (addendum 0.7.6 items 1 and 5).
_CASUAL_LINE = "Casual wording (quick, no setup, just do it) does not waive this; only off does."
_CONTRACT_LINE = (
    "If session_state is on, re-apply the enabled-session execution contract: substantive work goes to bounded "
    "Executors, Advisor consultation is not execution, and give a visible checkpoint before each substantive phase. ")

# ---------------------------------------------------------------- small helpers

def _safe_id(value):
    return isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None


def _read_small(path, limit, owned=False, nofollow=False):
    """Return (status, bytes): status is "ok", "missing", "bad" or (owned only) "foreign".

    Never blocks on a FIFO. With `owned`, a file owned by another POSIX user is "foreign";
    the check is skipped where `os.getuid` does not exist. With `nofollow`, a symbolic link
    is "bad" where `O_NOFOLLOW` exists.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
    if nofollow:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return "missing", b""
    except (OSError, ValueError):
        return "bad", b""
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            return "bad", b""
        getuid = getattr(os, "getuid", None)
        if owned and callable(getuid) and info.st_uid != getuid():
            return "foreign", b""
        chunks, total = [], 0
        while total <= limit:
            chunk = os.read(descriptor, limit + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > limit:
            return "bad", b""
        return "ok", b"".join(chunks)
    except OSError:
        return "bad", b""
    finally:
        os.close(descriptor)


def _read_json(path, limit=_PREF_LIMIT, owned=False):
    """Return (status, value): "ok", "missing", "bad" or "foreign"."""
    status, payload = _read_small(path, limit, owned)
    if status != "ok":
        return status, None
    try:
        return "ok", json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError):
        return "bad", None


def _home(home):
    if home is not None:
        return Path(home)
    try:
        return Path.home()
    except (RuntimeError, KeyError, OSError):
        return None


def _valid_set_at(value):
    if not isinstance(value, str) or _SET_AT.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def _timestamp(now):
    if now is None:
        now = datetime.now(timezone.utc)
    if isinstance(now, str):
        if not _valid_set_at(now):
            raise ValueError("now must be a UTC ISO 8601 timestamp")
        return now
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_scope(scope):
    if scope not in _SCOPES:
        raise ValueError("scope must be project or user")


# ---------------------------------------------------------------- repository root

def _worktree_primary(git_file, directory):
    """Primary checkout for a linked worktree `.git` file, or None. Pure parsing, no git."""
    status, payload = _read_small(git_file, 4096)
    if status != "ok":
        return None
    try:
        lines = payload.decode("utf-8").splitlines()
    except UnicodeError:
        return None
    if not lines or not lines[0].startswith("gitdir:"):
        return None
    value = lines[0][len("gitdir:"):].strip()
    if not value or "\x00" in value:
        return None
    try:
        gitdir = (directory / value).resolve()
        if not gitdir.is_dir():
            return None
        common = None
        status, payload = _read_small(gitdir / "commondir", 4096)
        if status == "ok":
            text = payload.decode("utf-8").strip()
            if text and "\x00" not in text:
                common = (gitdir / text).resolve()
        elif status == "missing" and gitdir.parent.name == "worktrees":
            common = gitdir.parent.parent.resolve()
        if common is not None and common.name == ".git" and common.is_dir():
            return common.parent
    except (OSError, ValueError, RuntimeError, UnicodeError):
        pass
    return None


def primary_root(path):
    """Canonical primary checkout for `path`; the resolved path when it is not in a repository.

    Walks up from `path` (never above the home directory) looking for `.git`: a directory
    marks a normal checkout, a `gitdir:` file marks a linked worktree whose commondir
    names the primary checkout. Pure parsing; no git subprocess.
    """
    try:
        start = Path(path).resolve()
    except (OSError, ValueError, RuntimeError):
        return Path(path)
    try:
        home = Path.home().resolve()
    except (RuntimeError, KeyError, OSError):
        home = None
    directory = start
    for _ in range(64):
        if directory == home:
            break
        marker = directory / ".git"
        try:
            if marker.is_dir():
                return directory
            if marker.is_file():
                return _worktree_primary(marker, directory) or directory
        except OSError:
            break
        if directory.parent == directory:
            break
        directory = directory.parent
    return start


def _team_dir(root):
    """Directory of the committed `team.json` (always `PROJECTROOT/.optimax`)."""
    return primary_root(root) / ".optimax"


def _root_id(directory):
    try:
        info = os.stat(directory)
    except OSError:
        return ""
    return "%d:%d" % (info.st_dev, info.st_ino)


def _project_layout(root):
    """Return (pref_dir, binding) for the project preference of `root`.

    A primary checkout with a real `.git` directory keeps its preference inside it
    (`.git/optimax/`), which git never transmits, so a committed or cloned file cannot
    supply one. Any other project root uses `PROJECTROOT/.optimax/` and additionally binds
    the root directory's device and inode. `binding` holds the expected `root` and, outside
    git, `root_id`.
    """
    primary = primary_root(root)
    git = primary / ".git"
    if os.path.isdir(git) and not os.path.islink(git):
        return git / "optimax", {"root": str(primary), "root_id": None}
    return primary / ".optimax", {"root": str(primary), "root_id": _root_id(primary)}


# ---------------------------------------------------------------- preference files

def _user_path(env, home):
    """Return (path|None, reason|None) for the user-scope preference file."""
    override = env.get("OPTIMAX_PREFS_PATH")
    if override:
        if not isinstance(override, str) or "\x00" in override or not os.path.isabs(override):
            return None, "unsafe_prefs_path"
        return Path(override), None
    base = _home(home)
    if base is None:
        return None, None
    return base / ".optimax" / USER_PREFS, None


def _check_record(data, scope, binding):
    """Return (record|None, reason|None). Project records must match the checkout binding."""
    if not isinstance(data, dict):
        return None, "corrupt_pref"
    schema = data.get("schema")
    if type(schema) is not int or schema != 1:
        return None, "corrupt_pref"
    policy = data.get("policy_version")
    if not isinstance(policy, str):
        return None, "corrupt_pref"
    if policy != ACTIVATION_POLICY_VERSION:
        return None, "reconfirm_required"
    keys = _RECORD_KEYS
    if scope == "project":
        keys = _PROJECT_KEYS | ({"root_id"} if binding["root_id"] is not None else set())
    if set(data) != keys:
        return None, "corrupt_pref"
    if not _safe_id(data["user_id"]):
        return None, "unsafe_user_id"
    if (not isinstance(data["default"], str) or data["default"] not in ("on", "off")
            or data["scope"] != scope or data["set_by"] != "explicit" or not _valid_set_at(data["set_at"])):
        return None, "corrupt_pref"
    if scope == "project":
        if not isinstance(data["root"], str) or (binding["root_id"] is not None
                                                  and not isinstance(data["root_id"], str)):
            return None, "corrupt_pref"
        if data["root"] != binding["root"] or (binding["root_id"] is not None
                                                and data["root_id"] != binding["root_id"]):
            return None, "foreign_pref"
    return data, None


def _load_layer(path, scope, env_user, reasons, binding=None):
    """Evaluate one preference layer.

    `default` is None when the layer is unset or invalid; `invalid` marks a layer whose
    file exists but cannot be trusted (it blocks the layers below it).
    """
    layer = dict(default=None, user_id=None, set_at=None, reconfirm=False, invalid=False, reason=None)
    if path is None:
        return layer
    # Only the project file is owner-checked: user prefs may live on mounts (FUSE) owned by another uid.
    status, data = _read_json(path, owned=(scope == "project"))
    if status == "missing":
        return layer
    layer["invalid"] = True
    if status in ("bad", "foreign"):
        layer["reason"] = "corrupt_pref" if status == "bad" else "foreign_pref"
        reasons.append(layer["reason"])
        return layer
    record, reason = _check_record(data, scope, binding)
    if reason:
        reasons.append(reason)
        layer["reason"] = reason
        layer["reconfirm"] = reason == "reconfirm_required"
        return layer
    if env_user is not None and record["user_id"] != env_user:
        reasons.append("user_mismatch")
        layer["reason"] = "user_mismatch"
        return layer
    layer["invalid"] = False
    layer.update(default=record["default"], user_id=record["user_id"], set_at=record["set_at"])
    return layer


def _read_team(project_dir):
    """Parse the working `team.json`. Never raises.

    Returns dict(present, suggest, sync, payload, reason): `suggest` and `sync` are "on",
    "off" or None, `payload` is the exact bytes read, and `reason` is `team_symlink` (the
    file or `.optimax` is a symbolic link) or `corrupt_team` (anything but `schema` 1 plus
    at least one of `suggest`/`sync`, each "on" or "off"); an invalid file has no effect.
    """
    team = dict(present=False, suggest=None, sync=None, payload=None, reason=None)
    path = project_dir / TEAM_FILE
    try:
        if os.path.islink(project_dir):
            team.update(present=os.path.lexists(path), reason="team_symlink")
            return team
        if not os.path.lexists(path):
            return team
        team["present"] = True
        if os.path.islink(path):
            team["reason"] = "team_symlink"
            return team
    except (OSError, ValueError):
        team.update(present=True, reason="corrupt_team")
        return team
    status, payload = _read_small(path, _PREF_LIMIT, nofollow=True)
    if status == "missing":
        team["present"] = False
        return team
    data = None
    if status == "ok":
        try:
            data = json.loads(payload.decode("utf-8"))
        except (ValueError, RecursionError):
            data = None
    valid = (isinstance(data, dict) and "schema" in data and type(data["schema"]) is int and data["schema"] == 1
             and len(data) > 1 and set(data) <= {"schema", *_TEAM_SETTINGS}
             and all(isinstance(data[key], str) and data[key] in _TEAM_VALUES for key in data if key != "schema"))
    if not valid:
        team["reason"] = "corrupt_team"
        return team
    team.update(suggest=data.get("suggest"), sync=data.get("sync"), payload=payload)
    return team


def _user_sync_path(env, home):
    """`sync.json` beside `$OPTIMAX_PREFS_PATH`, else `~/.optimax/sync.json`; None if unusable."""
    path, reason = _user_path(env, home)
    if path is None or reason:
        return None
    return path.parent / USER_SYNC


def _consent_files(pref_dir, env, home):
    """True when a retired personal sync consent file exists for this project or user."""
    for path in (pref_dir / PROJECT_SYNC, _user_sync_path(env, home)):
        try:
            if path is not None and os.path.lexists(path):
                return True
        except (OSError, ValueError):
            continue
    return False


def _sync_root(root):
    """The checkout the ledger sync gate verifies: `root` itself, never its primary checkout.

    Sync commits in the checkout it is given, so a linked worktree or a subdirectory is
    judged by its own `.optimax/team.json` and its own HEAD (activation and `suggest` still
    use the primary checkout).
    """
    try:
        return Path(root).resolve()
    except (OSError, ValueError, RuntimeError):
        return Path(root)


def _sync_state(root, env, home, team, pref_dir, team_check=None):
    """Ledger sync gate: dict(enabled, source, reason, details). Never raises.

    `reason` is `team` when enabled, else `kill_switch`, `sync_off` or `sync_disabled`;
    `details` adds `sync_consent_ignored`, `team_sync_required` (OPTIMAX_SYNC=1 without a
    committed team setting), `team_sync_off`, `invalid_env_sync` and team file problems.
    `team` is read from `_sync_root(root)`, and `team_check(sync_root, payload)` returns None
    when those exact bytes are committed in that checkout's HEAD and `sync_root` is its git
    toplevel, else a reason code; without it the team setting is `team_unverified`.
    """
    details = []
    if _consent_files(pref_dir, env, home):
        details.append("sync_consent_ignored")
    if str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _KILL_VALUES:
        return dict(enabled=False, source=None, reason="kill_switch", details=details)
    raw = str(env.get("OPTIMAX_SYNC", "")).strip().lower()
    if raw in _SYNC_OFF_VALUES:
        return dict(enabled=False, source=None, reason="sync_off", details=details)
    if raw and raw not in _SYNC_ON_VALUES:
        details.append("invalid_env_sync")
    if team["reason"]:
        details.append(team["reason"])
    elif team["sync"] == "off":
        details.append("team_sync_off")
    elif team["sync"] == "on":
        problem = "team_unverified"
        if team_check is not None:
            try:
                problem = team_check(_sync_root(root), team["payload"])
            except Exception:
                problem = "team_unverified"
        if problem is None:
            return dict(enabled=True, source="team", reason="team", details=details)
        details.append(problem)
    if raw in _SYNC_ON_VALUES:
        details.append("team_sync_required")
    return dict(enabled=False, source=None, reason="sync_disabled", details=details)


def sync_state(root, env=None, home=None, team_check=None):
    """Ledger sync gate for `root` (see `_sync_state`)."""
    env = os.environ if env is None else env
    pref_dir, _ = _project_layout(root)
    return _sync_state(root, env, home, _read_team(_sync_root(root) / ".optimax"), pref_dir, team_check)


def resolve(root, env=None, home=None, team_check=None):
    """Resolve the standing default for `root`. Never raises for bad or missing state.

    Besides the contract keys, the result carries `set_at` (date of the winning saved
    default, else None) and `reconfirm_scopes` (scopes whose saved default is from an
    older activation policy), `project_issue` (why an existing project preference was
    rejected, else None), `team_sync` (the working team.json's valid "sync" value, else
    None) and the ledger sync gate: `sync` (bool), `sync_source` ("team" or None) and
    `sync_reasons` (the gate reason first, then details). The sync gate never affects
    activation, and team.json never enables activation. Without `team_check` (as in the
    hook and this module's CLI) a team "sync": "on" stays off with `team_unverified`.
    """
    env = os.environ if env is None else env
    reasons = []
    team_dir = _team_dir(root)
    pref_dir, binding = _project_layout(root)

    kill = str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _KILL_VALUES
    if kill:
        reasons.append("kill_switch")

    env_user = env.get("OPTIMAX_USER")
    if env_user in (None, ""):
        env_user = None
    elif not _safe_id(env_user):
        reasons.append("unsafe_user_id")
        env_user = None

    project = _load_layer(pref_dir / PROJECT_PREFS, "project", env_user, reasons, binding)
    user_path, path_reason = _user_path(env, home)
    if path_reason:
        reasons.append(path_reason)
    user = _load_layer(user_path, "user", env_user, reasons)

    env_default = None
    raw = str(env.get("OPTIMAX_DEFAULT", "")).strip().lower()
    if raw in ("on", "off"):
        env_default = raw
    elif raw:
        reasons.append("invalid_env_default")

    # The identity belongs to the winning layer only; an invalid project layer blocks the layers below.
    default, source, set_at, user_id = "unset", None, None, env_user
    if not kill and not project["invalid"]:
        if project["default"]:
            default, source, set_at, user_id = (project["default"], _SOURCES["project"], project["set_at"],
                                                project["user_id"])
        elif env_default:
            default, source = env_default, _SOURCES["env"]
        elif user["default"]:
            default, source, set_at, user_id = user["default"], _SOURCES["user"], user["set_at"], user["user_id"]

    team = _read_team(team_dir)
    if team["reason"]:
        reasons.append(team["reason"])
    sync_dir = _sync_root(root) / ".optimax"
    sync_team = team if sync_dir == team_dir else _read_team(sync_dir)
    sync = _sync_state(root, env, home, sync_team, pref_dir, team_check)

    scopes = [name for name, layer in (("project", project), ("user", user)) if layer["reconfirm"]]
    unique = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)
    return dict(default=default, source=source,
                user_id=user_id,
                policy_version=ACTIVATION_POLICY_VERSION,
                suggest=team["suggest"] == "on", reasons=unique,
                set_at=set_at, reconfirm_scopes=scopes, project_issue=project["reason"],
                team_sync=sync_team["sync"], sync=sync["enabled"], sync_source=sync["source"],
                sync_reasons=[sync["reason"]] + sync["details"])


# ---------------------------------------------------------------- writes

def _atomic_write(path, text, mode=None):
    import tempfile
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if mode is not None and os.name != "nt":
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    if os.name != "nt":
        try:
            directory = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass


def _ensure_gitignore(directory, line=GITIGNORE_LINE):
    """Make `.optimax/.gitignore` ignore the preference files; return a warning string or None."""
    path = directory / ".gitignore"
    if os.path.islink(path):
        return "could not update .optimax/.gitignore (symlink); add %s to it manually" % line
    status, payload = _read_small(path, 65536)
    if status == "bad":
        return "could not update .optimax/.gitignore (not a small regular file); add %s to it manually" % line
    try:
        existing = payload.decode("utf-8")
    except UnicodeError:
        return "could not update .optimax/.gitignore (not UTF-8); add %s to it manually" % line
    if any(item.strip() == line for item in existing.splitlines()):
        return None
    mode = 0o644
    if status == "ok":
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError:
            pass
    separator = "" if not existing or existing.endswith("\n") else "\n"
    _atomic_write(path, existing + separator + line + "\n", mode=mode)
    return None


def _project_target(root):
    directory, _ = _project_layout(root)
    if os.path.islink(directory):
        raise ValueError("%s must not be a symbolic link" % directory.name)
    if os.path.lexists(directory) and not directory.is_dir():
        raise ValueError("%s exists and is not a directory" % directory.name)
    return directory / PROJECT_PREFS


def _target(root, scope, env, home):
    if scope == "project":
        return _project_target(root)
    path, reason = _user_path(env, home)
    if path is None:
        raise ValueError("OPTIMAX_PREFS_PATH must be an absolute path" if reason
                         else "no home directory for user scope")
    return path


def check_target(root, scope, env=None, home=None):
    """Validate, without writing anything, that a standing default can be saved for `scope`.

    Returns the preference file path or raises ValueError. `performance.py on|off --scope`
    calls this before touching the ledger so a bad target fails with no state change.
    """
    env = os.environ if env is None else env
    _check_scope(scope)
    if scope == "project" and not primary_root(root).is_dir():
        raise ValueError("root must be an existing project directory")
    path = _target(root, scope, env, home)
    if path.is_dir():
        raise ValueError("preference path is a directory")
    if path.parent.exists() and not path.parent.is_dir():
        raise ValueError("preference path parent is not a directory")
    return path


def write_default(root, scope, user_id, enabled, env=None, home=None, now=None):
    """Atomically write a standing default and return the record.

    Project scope writes `activation.local.json` inside the primary checkout's `.git/optimax/`
    when it has a real `.git` directory, else under `PROJECTROOT/.optimax/` (with a
    `.gitignore` for `activation*.json`); the record is bound to the checkout by `root`
    (and, outside git, `root_id`). The returned dict also carries `gitignore_warning` when
    that line cannot be ensured and `default_not_applied_warning` when re-resolving shows
    the record just written is not the one that applies.
    """
    env = os.environ if env is None else env
    _check_scope(scope)
    if not _safe_id(user_id):
        raise ValueError("user must be an explicit safe user ID (letters, digits, _, ., -)")
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    path = check_target(root, scope, env, home)
    record = {"schema": 1, "user_id": user_id, "default": "on" if enabled else "off", "scope": scope,
              "policy_version": ACTIVATION_POLICY_VERSION, "set_at": _timestamp(now), "set_by": "explicit"}
    warnings = {}
    if scope == "project":
        _, binding = _project_layout(root)
        record["root"] = binding["root"]
        if binding["root_id"] is not None:
            record["root_id"] = binding["root_id"]
            path.parent.mkdir(parents=True, exist_ok=True)
            warning = _ensure_gitignore(path.parent)
            if warning:
                warnings["gitignore_warning"] = warning
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n", mode=0o600)
    applied = resolve(root, env=env, home=home)
    if applied["default"] != record["default"] or applied["source"] != _SOURCES[scope]:
        warnings["default_not_applied_warning"] = (
            "the saved %s default is not the one that applies (reasons: %s)"
            % (scope, ", ".join(applied["reasons"]) or "none; another layer takes precedence"))
    return dict(record, **warnings) if warnings else record


def _sync_target(root, scope, env, home):
    if scope == "project":
        return _project_target(root).parent / PROJECT_SYNC
    path = _user_sync_path(env, home)
    if path is None:
        raise ValueError("OPTIMAX_PREFS_PATH must be an absolute path or a home directory must exist")
    return path


def clear_sync(root, scope, env=None, home=None):
    """Remove the retired sync consent file for `scope`. Returns whether a file was removed."""
    env = os.environ if env is None else env
    _check_scope(scope)
    try:
        os.unlink(_sync_target(root, scope, env, home))
    except FileNotFoundError:
        return False
    return True


def clear_default(root, scope, env=None, home=None):
    """Remove the preference file for `scope`. Returns whether a file was removed."""
    env = os.environ if env is None else env
    _check_scope(scope)
    try:
        os.unlink(_target(root, scope, env, home))
    except FileNotFoundError:
        return False
    return True


# ---------------------------------------------------------------- hook

def _env_text(env, name):
    try:
        value = env.get(name)
    except AttributeError:
        value = None
    return value.strip() if isinstance(value, str) else ""


def _stack_state_dir(env, base):
    override = _env_text(env, "OPTIMAX_STACK_HOME")
    return Path(override).expanduser() if override else base / ".optimax" / "stack"


def _stack_manifest_path(env, base):
    return _stack_state_dir(env, base) / "manifest.json"


def _stack_global_entrypoint(command, expected, aliases=()):
    if not isinstance(command, str) or not command:
        return False
    normal = command.replace("\\", "/")
    if {part.lower() for part in Path(normal).parts} & set(_STACK_HOST_PARTS) or "/.config/opencode" in normal.lower():
        return False
    name = Path(normal).name.lower()
    for suffix in _STACK_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name == expected or name in aliases


def _stack_tools_ok(tools, table, aliases):
    if not isinstance(tools, dict):
        return False
    for tool, (expected, transport) in table.items():
        value = tools.get(tool)
        if not isinstance(value, dict) or not _stack_global_entrypoint(value.get("command"), expected,
                                                                       aliases.get(tool, ())):
            return False
        identity = value.get("identity")
        if (value.get("transport") != transport or not isinstance(value.get("args"), list)
                or not isinstance(value.get("env"), dict) or not isinstance(value.get("capabilities"), list)
                or not isinstance(identity, dict) or identity.get("name") != tool or not identity.get("package")):
            return False
    return True


def _stack_hosts_ok(payload):
    hosts = payload.get("hosts")
    return isinstance(hosts, dict) and all(isinstance(hosts.get(h), dict) for h in _STACK_HOSTS)


def _stack_manifest_ok(payload):
    """Structural check mirroring the shared runtime's validate() for optimax-context-stack/v1; True only when usable."""
    if not isinstance(payload, dict) or payload.get("schema") != _STACK_SCHEMA or payload.get("scope") != "user-global":
        return False
    if not _stack_tools_ok(payload.get("tools"), _STACK_TOOLS, _STACK_ALIASES) or not _stack_hosts_ok(payload):
        return False
    rules = payload.get("coordination")
    return isinstance(rules, dict) and rules.get("one_global_instance_per_tool") is True


def _stack_wire_consented(env, base):
    path = _stack_state_dir(env, base) / "consent.json"
    status, data = _read_json(str(path), _STACK_CONSENT_LIMIT, owned=True)
    if status != "ok" or not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("tools"), dict):
        return False
    for tool in _STACK_ACTIVE:
        record = data["tools"].get(tool)
        wire = record.get("wire") if isinstance(record, dict) else None
        if isinstance(wire, dict) and wire.get("decision") == "granted":
            return True
    return False


# ---- Optimax 0.5 to 0.7.2 manifest; read-only fallback; remove in 1.0
_LEGACY_STACK_SCHEMA = "five-tool-stack/v1"
_LEGACY_STACK_TOOLS = {"graphify": ("graphify-mcp", "stdio"), "agentmemory": ("agentmemory", "stdio"),
                       "context_mode": ("context-mode", "stdio"), "leanctx": ("lean-ctx", "stdio"),
                       "rtk": ("rtk", "shell-rewrite")}
_LEGACY_STACK_ALIASES = {"agentmemory": ("cli",), "context_mode": ("cli.bundle",)}


def _legacy_stack_manifest_path(env, base):
    override = _env_text(env, "FIVE_TOOL_STACK_HOME")
    if override:
        return Path(override).expanduser() / "manifest.json"
    if sys.platform.lower().startswith(("win", "msys", "cygwin")):
        root = _env_text(env, "LOCALAPPDATA") or _env_text(env, "APPDATA") or str(base / "AppData" / "Local")
        return Path(root) / "five-tool-stack" / "manifest.json"
    for variable in ("XDG_STATE_HOME", "XDG_DATA_HOME"):
        root = _env_text(env, variable)
        if root:
            return Path(root).expanduser() / "five-tool-stack" / "manifest.json"
    return base / ".local" / "state" / "five-tool-stack" / "manifest.json"


def _legacy_stack_manifest_ok(payload):
    """Old five-tool-stack/v1 structural check: all five tools, the rtk rewrite rule and the context_mode rule."""
    if not isinstance(payload, dict) or payload.get("schema") != _LEGACY_STACK_SCHEMA \
            or payload.get("scope") != "user-global":
        return False
    if not _stack_tools_ok(payload.get("tools"), _LEGACY_STACK_TOOLS, _LEGACY_STACK_ALIASES) \
            or not _stack_hosts_ok(payload):
        return False
    rules = payload.get("coordination")
    if not isinstance(rules, dict) or rules.get("one_global_instance_per_tool") is not True \
            or rules.get("rtk_rewrite") != "single":
        return False
    cm = rules.get("context_mode")
    return isinstance(cm, dict) and cm.get("native_plugin_mutually_exclusive_with_mcp") is True
# ---- end Optimax 0.5 to 0.7.2 manifest


def _stack_line(env, home):
    """The routing reminder, only for a usable manifest plus recorded wire consent for an active tool; else None.

    The current manifest decides whenever its file exists, valid or not. Only an absent current file falls back to the
    legacy manifest, read-only.
    """
    try:
        base = _home(home)
        if base is None:
            return None
        status, payload = _read_json(str(_stack_manifest_path(env, base)), _STACK_MANIFEST_LIMIT)
        if status == "missing":
            status, payload = _read_json(str(_legacy_stack_manifest_path(env, base)), _STACK_MANIFEST_LIMIT)
            usable = status == "ok" and _legacy_stack_manifest_ok(payload)
        else:
            usable = status == "ok" and _stack_manifest_ok(payload)
        return _STACK_LINE if usable and _stack_wire_consented(env, base) else None
    except Exception:
        return None


def _usable_dir(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value or not os.path.isabs(value):
        return None
    try:
        path = Path(value)
        return path if path.is_dir() else None
    except (OSError, ValueError):
        return None


def _shell_path(value, placeholder):
    """One path as a single shell word for the command text the model copies.

    POSIX: shlex.quote, so spaces, quotes, backticks and $(...) stay literal. Windows: double quotes, with the
    placeholder instead when the path holds a double quote or a percent sign (cmd.exe expands %VAR%). A path with
    control characters, or longer than 300 characters, always gets the placeholder.
    """
    text = str(value)
    if not _PATH_TEXT.fullmatch(text) or (_WINDOWS and ('"' in text or "%" in text)):
        text = placeholder
    if _WINDOWS:
        return '"' + text + '"'
    return shlex.quote(text)


def _hook_project(data, env, home):
    """The project the SessionStart hook describes: the candidates of _hook_bases, deduplicated.

    The first candidate whose project has a standing default (on or off) or a model-perf ledger wins, the same order
    the dispatch guard uses. When none has one, the first candidate stands, so the notices (suggest, stale preference)
    still come from the primary project. Returns (root, state, ledger), or None without a usable directory.
    """
    roots = []
    for base in _hook_bases(data, env):
        if base is None:
            continue
        root = primary_root(base)
        if root not in roots:
            roots.append(root)
    fallback = None
    for root in roots:
        state = resolve(root, env=env, home=home)  # no team_check: the hook never runs git
        # Existence check only: the directory is never listed, scanned or read.
        ledger = os.path.isdir(os.path.join(str(root), "model-perf"))
        found = (root, state, ledger)
        if state["default"] in ("on", "off") or ledger:
            return found
        if fallback is None:
            fallback = found
    return fallback


def _record_user_id(root, env, home):
    """User id for printed commands when resolve() has none: OPTIMAX_USER, else a valid project record, else a valid
    user record, whatever its on/off value. Reads the two preference files only, never model-perf/."""
    env_user = env.get("OPTIMAX_USER")
    if _safe_id(env_user):
        return env_user
    pref_dir, binding = _project_layout(root)
    scratch = []
    project = _load_layer(pref_dir / PROJECT_PREFS, "project", None, scratch, binding)
    if project["user_id"]:
        return project["user_id"]
    user_path, _reason = _user_path(env, home)
    return _load_layer(user_path, "user", None, scratch)["user_id"]


def _default_origin(state):
    """Where the standing default comes from (only meaningful when it is on)."""
    return state["source"] + (", set " + state["set_at"][:10] if state["set_at"] else "")


def _activation_flow(source):
    """Explicit activation steps for a standing default, shared by the startup and resume or compact texts."""
    return ("If session_state is unset, run the explicit activation flow: do the fresh instruction audit and "
            "Orchestrator recommendation, tell the user this activation comes from the {0} default, then run that "
            "same command with `status` replaced by `on --source {0} --platform <claude|codex>` (your actual host). "
            "Optional flags: --complexity (optional: low|medium|high|super_high); --instruction-context (optional, a "
            "JSON object of host facts, normally omitted). ").format(source)


_HOST_DIRS = {".claude": "claude", ".codex": "codex"}


def _hook_host(data):
    """The host named by the payload's transcript_path, which lives under ~/.claude or ~/.codex; else None.

    The payload is the only per-session signal: CLAUDE_PROJECT_DIR can be inherited from another host's terminal.
    """
    path = data.get("transcript_path")
    if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
        return None
    hosts = {_HOST_DIRS[part.lower()] for part in Path(path).parts if part.lower() in _HOST_DIRS}
    return hosts.pop() if len(hosts) == 1 else None


def _hook_bases(data, env):
    """Candidate project directories for this hook run, in order.

    Codex: only the payload cwd, because a Codex started from a Claude terminal inherits CLAUDE_PROJECT_DIR for
    another project. Claude, or a host that cannot be told from the payload: CLAUDE_PROJECT_DIR first, then the
    payload cwd (the dispatch guard looks in the same order), and _hook_project picks the first that has a standing
    default or a ledger.
    """
    if _hook_host(data) == "codex":
        return [_usable_dir(data.get("cwd"))]
    return [_usable_dir(env.get("CLAUDE_PROJECT_DIR")), _usable_dir(data.get("cwd"))]


def _hook_text(data, env, home):
    matcher = data.get("source")
    startup = matcher in ("startup", "clear")
    stack = _stack_line(env, home)
    chosen = _hook_project(data, env, home)
    if chosen is None:
        return stack
    root, state, ledger = chosen
    user = state["user_id"] or _record_user_id(root, env, home)
    session = data.get("session_id")
    session = session if isinstance(session, str) and _SESSION_ID.fullmatch(session) else "<session>"
    scripts = _shell_path(Path(__file__).resolve().parent / "performance.py", "<path-to-optimax>/performance.py")
    status = "python3 -I -B {} --root {} --user {} --session {} status".format(
        scripts, _shell_path(root, "<project-root>"), user or "<user>", session)
    default_on = state["default"] == "on"
    lead = ""
    if not user:
        host = _hook_host(data) or "<claude|codex>"
        ready = "python3 -I -B {} --root {} --session {} on --user <your-id>{} --platform {}".format(
            scripts, _shell_path(root, "<project-root>"), session,
            " --source " + state["source"] if default_on and state["source"] else "", host)
        lead = ("No user id is on record here. Ask the user for their actual stable user id: it is the name used for "
                "their ledger file (model-perf/<your-id>-model-perf.csv); do not guess it or take it from "
                "model-perf/. Then run `{}` and use that id for --user in place of <user>. ").format(ready)
    parts = []
    if startup:
        if default_on:
            origin = _default_origin(state)
            if state["source"] == _SOURCES["env"]:
                stop = ("The user can stop the default by unsetting OPTIMAX_DEFAULT, setting OPTIMAX_AUTOACTIVATE=0, "
                        "or running `off --scope project` (a project off overrides the env default).")
            else:
                stop = "The user can stop the default with `off --scope project` or `off --scope user`."
            parts.append(
                "Optimax: a standing default is ON ({}). It is saved user consent, not an active session. {}"
                "Load the Optimax skill instructions first (Claude: the `optimax:optimax` skill; Codex: `$optimax`). "
                "Check the session with `{}`. {}"
                "Do this check before answering the user's first request; if it is skipped the session stays off. "
                "{} If session_state is off, do nothing. {}"
                .format(origin, lead, status, _activation_flow(state["source"]), _CASUAL_LINE, stop))
        elif (state["reconfirm_scopes"] and state["default"] == "unset"
              and "kill_switch" not in state["reasons"]):
            parts.append(
                "Optimax: a saved default is from an older activation policy and no longer applies. Do not activate "
                "Optimax. To use a standing default the user must run {} again.".format(
                    " or ".join("`/optimax:optimax on --scope {}`".format(scope)
                                for scope in state["reconfirm_scopes"])))
        if (not default_on and state["project_issue"] in ("foreign_pref", "corrupt_pref")
                and "kill_switch" not in state["reasons"]):
            parts.append(
                "Optimax: a saved project default does not apply to this checkout (stale, copied or corrupt), so "
                "no standing default is applied and Optimax stays off. The user can run `/optimax:optimax on "
                "--scope project` or `off --scope project` to replace it, or `activation.py clear-default "
                "--root <project-root> --scope project` to remove it.")
        if not parts and state["suggest"] and state["default"] == "unset" and "kill_switch" not in state["reasons"]:
            parts.append("Optimax: this project suggests a standing default. Optimax stays off unless the user "
                         "chooses; they may run `/optimax:optimax on --scope project`.")
        if (state["team_sync"] == "on" and (default_on or ledger) and "kill_switch" not in state["reasons"]
                and str(env.get("OPTIMAX_SYNC", "")).strip().lower() not in _SYNC_OFF_VALUES):
            parts.append(_TEAM_SYNC_LINE)
    elif default_on and matcher in ("resume", "compact"):
        # Addendum 0.7.6 item 5: after resume or compact, an unset session with a standing default is activated.
        parts.append(
            "Optimax context check after {}: a standing default is ON ({}). {}Load the Optimax skill instructions "
            "first (Claude: the `optimax:optimax` skill; Codex: `$optimax`). Then run `{}`. {}"
            "Do this before answering the user's next request; if it is skipped the session stays off. {} {}"
            "If session_state is off, do nothing. This is a reminder, not enforcement."
            .format(matcher, _default_origin(state), lead, status, _activation_flow(state["source"]),
                    _CASUAL_LINE, _CONTRACT_LINE))
    elif default_on or ledger:
        if matcher in ("resume", "compact"):
            check = "Optimax context check after {}: {}Run `{}`.".format(matcher, lead, status)
        else:  # a missing or unknown source is never called a resume: the status check is conditional
            check = ("Optimax context check (the hook did not report how this session started). {}If this session "
                     "was resumed or compacted, run `{}` first.").format(lead, status)
        parts.append("{} {}If session_state is off or unset, do nothing and do not activate. This is a reminder, "
                     "not enforcement.".format(check, _CONTRACT_LINE))
    if stack:
        parts.append(stack)
    return "\n".join(parts) or None


def hook_output(stdin_obj, env=None, home=None):
    """Return the SessionStart hook JSON object, or None. Never raises, never writes."""
    try:
        env = os.environ if env is None else env
        text = _hook_text(stdin_obj if isinstance(stdin_obj, dict) else {}, env, home)
        if not text:
            return None
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    except Exception:
        return None


def _payload_object(raw):
    """The payload as a dict when `raw` is one complete JSON object, else None. Never raises."""
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _read_stdin(limit=_STDIN_LIMIT, deadline=_STDIN_DEADLINE):
    """Bounded, non-hanging read of one hook payload. Returns the parsed object or None.

    Returns as soon as the bytes read so far are one complete JSON object, so a pipe that stays open after the
    payload costs nothing. Otherwise it reads until EOF, the size limit, or `deadline` seconds in total (a partial
    object then gives None). Every failure is None, which the hook treats as fail-open.
    """
    try:
        descriptor = sys.stdin.fileno()
    except (AttributeError, ValueError, OSError):
        return None
    try:
        if os.name == "nt":
            data = sys.stdin.buffer.read(limit + 1)
            return _payload_object(data) if len(data) <= limit else None
        return _read_descriptor_payload(descriptor, limit, deadline)
    except (OSError, ValueError, ImportError):
        return None


def _read_descriptor_payload(descriptor, limit, deadline):
    """POSIX reader behind _read_stdin: select() with the time left until the total deadline, one chunk at a time."""
    import select
    end = time.monotonic() + deadline
    buffer = b""
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0 or not select.select([descriptor], [], [], remaining)[0]:
            return None
        chunk = os.read(descriptor, 65536)
        if not chunk:
            return None
        buffer += chunk
        if len(buffer) > limit:
            return None
        value = _payload_object(buffer)
        if value is not None:
            return value


def _run_hook():
    try:
        output = hook_output(_read_stdin())
        if output is not None:
            sys.stdout.write(json.dumps(output) + "\n")
            sys.stdout.flush()
    except BaseException:
        pass
    return 0


# ---------------------------------------------------------------- command line

def _parser():
    import argparse
    parser = argparse.ArgumentParser(prog="activation.py", description=(
        "Resolve or clear Optimax standing defaults, or run the read-only SessionStart hook. "
        "Defaults are written only by performance.py on|off --scope."))
    commands = parser.add_subparsers(dest="command", required=True)
    resolve_parser = commands.add_parser("resolve", help="print the resolved default for a project root as JSON")
    resolve_parser.add_argument("--root", required=True)
    clear_parser = commands.add_parser("clear-default", help="remove a saved default")
    clear_parser.add_argument("--root", required=True)
    clear_parser.add_argument("--scope", choices=_SCOPES, required=True)
    commands.add_parser("hook", help="SessionStart hook: reads hook JSON on stdin, always exits 0, writes nothing")
    return parser


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments[:1] == ["hook"] and not {"-h", "--help"} & set(arguments):
        return _run_hook()
    parsed = _parser().parse_args(arguments)
    if parsed.command == "hook":
        return _run_hook()
    try:
        if not Path(parsed.root).is_dir():
            raise ValueError("root must be an existing project directory")
        if parsed.command == "resolve":
            result = resolve(parsed.root)
        else:
            result = {"scope": parsed.scope, "cleared": clear_default(parsed.root, parsed.scope)}
            if clear_sync(parsed.root, parsed.scope):
                result["sync_cleared"] = True
    except (OSError, ValueError) as error:
        print("error: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
