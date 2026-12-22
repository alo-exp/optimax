"""Optimax standing-default activation preferences and the read-only SessionStart hook.

A preference file holds only consent metadata (who set a default, on or off, at which
scope, under which activation policy version). It never holds scores, transitions or
session state and is not a learning store. Defaults are written only by
`performance.py on|off --scope project|user`; the `hook` command never writes anything and never enables a session.
When a standing default is on or a resume/compact needs a status reminder, it can make a read-only scan
for session-control events in up to 256 candidate ledgers, with bounded reads. On startup or clear
with a ledger but no standing default, it prints a status hint without opening a ledger or resolving the user ID.
It never keeps what it reads. Standard library only; this module imports one sibling, `identity`
(the GitHub, GitLab and git configuration reader), lazily inside `resolve_user`.

User id (0.7.6): `resolve_user` answers "which user id?" for the controller, the hook and the guard in one order: the
`--user` flag, `OPTIMAX_USER`, the ledger already holding the session, the project pin (`identity.json` beside the
project preference, written only by `performance.py on`), a project or user record, then the id of this machine's
GitHub CLI login, `git config --global github.user` or GitLab CLI login, else ask. A git timeout rules out the
GitLab CLI fallback. It never uses the operating-system user name, `user.email` or `user.name`, never uses the
network, and never adopts a ledger merely because it is the only one in `model-perf/`. `resolve()` (the standing
default) is unchanged.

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
`OPTIMAX_SYNC=1` and the retired personal sync consent files never enable it. The team check
never runs git here: the caller (performance.py) supplies `team_check`, which verifies the commit
with read-only git; without it a team "sync": "on" reports `team_unverified` and stays off. The only
other git use is the id lookup in `resolve_user` (one `git config --global --includes --get github.user`
with a scrubbed environment and a 5-second timeout by default, 0.5 seconds in SessionStart), which the guard
switches off (`allow_git=False`).
"""
from contextlib import contextmanager
import csv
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
# Windows opens a ledger as a device only when the id has a dot and the part before it is one of these
# (aux.smith, com1.5): a bare device word names aux-model-perf.csv, which is not a device, so the
# controller accepts it and so does _safe_id.
_DEVICE_NAMES = frozenset(("con", "prn", "aux", "nul") + tuple("com%d" % n for n in range(10))
                          + tuple("lpt%d" % n for n in range(10)))
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SET_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
_WINDOWS_UNSAFE = re.compile(r'["%$`!]')  # still expanded inside double quotes by cmd.exe, Git Bash or PowerShell
_PATH_TEXT = re.compile(r"[^\x00-\x1f\x7f]{1,300}")  # control characters and very long paths get a placeholder
_RECORD_KEYS = frozenset(("schema", "user_id", "default", "scope", "policy_version", "set_at", "set_by"))
_PROJECT_KEYS = _RECORD_KEYS | {"root"}  # plus "root_id" outside a real .git directory
_SCOPES = ("project", "user")
_SOURCES = {"project": "auto:project", "env": "auto:env", "user": "auto:user"}
_KILL_VALUES = ("0", "false", "no", "off")
_PREF_LIMIT = 16384
_STDIN_LIMIT = 65536
HOOK_CONTEXT_LIMIT = 3000  # characters of additionalContext; see hook_output for what happens above it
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
_CASUAL_LINE = ("Casual wording such as \"quick\", \"no setup\", \"skip the bookkeeping\" or \"just do it\" "
                "never waives activation; only the user asking to turn Optimax off does.")
# Codex runs the hook with an environment its agent shell may not share: these id sources are read from it.
_HOOK_ENV_ID_SOURCES = ("env", "gh", "git_github_user", "glab")
_SELF_TEST_LINE = (
    "On Codex, right after `on`, run the guard self-test: spawn one helper named `ox_guard_selftest`; the guard must "
    "deny it with `Optimax guard active`. That denial confirms only this PreToolUse call. If the helper starts, "
    "check OPTIMAX_GUARD, OPTIMAX_AUTOACTIVATE, the enabled session and project root, and hook delivery before "
    "diagnosing trust. If approval is needed, ask the user to approve in a new Codex session. ")
_CODEX_ENV_DEFAULT_NOTE = (
    "The default comes from OPTIMAX_DEFAULT in the hook's environment, which the Codex shell may not see: run the `on` "
    "command exactly as printed, without --source. ")
_CODEX_ENV_DEFAULT_SHORT = (
    "The default comes from OPTIMAX_DEFAULT in the hook's environment, which the Codex shell may not see: run the `on` "
    "command without --source.")
_CONTRACT_LINE = (
    "If session_state is on, re-apply the enabled-session execution contract: substantive work goes to bounded "
    "Executors, Advisor consultation is not execution, and give a visible checkpoint before each substantive phase. ")

# ---------------------------------------------------------------- small helpers

def _safe_id(value):
    # The controller's rule (performance.py Engine): refuse a device stem only in a dotted id.
    return (isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None
            and ("." not in value or value.partition(".")[0].lower() not in _DEVICE_NAMES))


def _is_auto(value):
    """`auto`, in any letter case, asks for resolution; it is never a user id."""
    return isinstance(value, str) and value.strip().lower() == "auto"


def _eligible_ledger_id(value):
    return _safe_id(value) and not _is_auto(value)


def _read_small(path, limit, owned=False, nofollow=False):
    """Return (status, bytes): status is "ok", "missing", "bad" or (owned only) "foreign".

    Never blocks on a FIFO. With `owned`, a file owned by another POSIX user is "foreign";
    the check is skipped where `os.getuid` does not exist. With `nofollow`, a symbolic link
    is "bad"; without `O_NOFOLLOW`, file identity must also be verifiable.
    """
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_BINARY", 0))  # Windows: never translate line ends or stop at a Ctrl-Z byte
    nofollow_flag = getattr(os, "O_NOFOLLOW", 0) if nofollow else 0
    fallback = nofollow and not nofollow_flag
    flags |= nofollow_flag
    try:
        if fallback:
            before = os.lstat(path)
            if not stat.S_ISREG(before.st_mode) or not before.st_ino:
                return "bad", b""
        descriptor = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return "missing", b""
    except (OSError, ValueError):
        return "bad", b""
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            return "bad", b""
        if fallback:
            after = os.lstat(path)
            identity = (before.st_dev, before.st_ino)
            if (not stat.S_ISREG(after.st_mode) or not info.st_ino or not after.st_ino
                    or identity != (info.st_dev, info.st_ino)
                    or identity != (after.st_dev, after.st_ino)):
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
        return "ok", json.loads(payload.decode("utf-8-sig"))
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
        if not _same_root(data["root"], binding["root"]) or (binding["root_id"] is not None
                                                              and data["root_id"] != binding["root_id"]):
            return None, "foreign_pref"
    if _is_auto(data["user_id"]):
        return None, "reconfirm_required"
    return data, None


def same_path(first, second):
    """True when two paths name the same project directory or file. The one rule every project-path comparison uses.

    Equal text is the same path. When both exist the answer is file identity (`os.path.samefile`), so a case-respelled
    path on a case-insensitive volume (macOS, Windows) is the same project, while `/x/Proj` and `/x/proj` on a
    case-sensitive volume, being two directories, are two projects. When either does not exist there is no identity
    to ask, so the paths are compared after `os.path.normpath` and `os.path.normcase` (folded on Windows, exact on
    POSIX). Never raises.
    """
    try:
        first, second = os.fspath(first), os.fspath(second)
    except TypeError:
        return False
    if first == second:
        return True
    try:
        return os.path.samefile(first, second)
    except (OSError, ValueError):
        pass
    try:
        if os.path.lexists(first) and os.path.lexists(second):
            return False  # both exist and are different files
        return os.path.normcase(os.path.normpath(first)) == os.path.normcase(os.path.normpath(second))
    except (OSError, ValueError, TypeError):
        return False


def path_key(directory):
    """A hashable key for dedupe: two paths with the same key are `same_path`. Directory identity when it exists,
    else the normalised text (see same_path)."""
    try:
        info = os.stat(directory)
        return ("id", info.st_dev, info.st_ino)
    except (OSError, ValueError, TypeError):
        try:
            return ("text", os.path.normcase(os.path.normpath(os.fspath(directory))))
        except (TypeError, ValueError):
            return ("raw", repr(directory))


_same_root = same_path  # the stored project root names the current checkout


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
            data = json.loads(payload.decode("utf-8-sig"))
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
    found = path.parent / USER_SYNC
    # OPTIMAX_PREFS_PATH may itself name a file called sync.json: that is the preference file, never a retired consent file.
    return None if same_path(found, path) else found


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
    if env_user in (None, "") or _is_auto(env_user):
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

def _writer_runtime():
    # Load from the installed plugin, not an ambient module search path. Keep
    # read-only hooks independent of the context stack's write implementation.
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "context-stack" / "scripts" / "stack_write.py"
    spec = importlib.util.spec_from_file_location("_optimax_stack_writer", path)
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    return runtime


def _atomic_write(path, text, *, root, mode, check_target=None):
    _writer_runtime().atomic_write(path, text, root=root, mode=mode,
                                   follow_leaf=False, check_target=check_target, sync_directory=True)


def _ensure_gitignore(directory, line=GITIGNORE_LINE, *, root):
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
    _atomic_write(path, existing + separator + line + "\n", root=root, mode=mode)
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


def _check_not_ledger(path, root):
    """Preferences may not be published inside the project's own ledger directory, even through an alias."""
    try:
        targets = (path, path.resolve(), path.parent.resolve() / path.name)
        bases = (Path(root).absolute().parts, Path(root).resolve().parts, primary_root(root).resolve().parts)
    except (OSError, RuntimeError) as error:
        raise ValueError("cannot resolve preference path: %s" % error) from None
    if any(len(target.parts) > len(base)
           and tuple(part.casefold() for part in target.parts[:len(base)]) == tuple(part.casefold() for part in base)
           and target.parts[len(base)].casefold() == "model-perf" for target in targets for base in bases):
        raise ValueError("preference path must not be in the ledger directory (model-perf)")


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
    _check_not_ledger(path, root)
    _writer_runtime().contained_path(path, _preference_write_root(path, root, scope, env, home), follow_leaf=False)
    if path.is_dir():
        raise ValueError("preference path is a directory")
    if path.parent.exists() and not path.parent.is_dir():
        raise ValueError("preference path parent is not a directory")
    return path


def _preference_write_root(path, root, scope, env, home):
    if scope == "project":
        return primary_root(root)
    return path.parent if env.get("OPTIMAX_PREFS_PATH") else _home(home)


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
    if not _eligible_ledger_id(user_id):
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
            warning = _ensure_gitignore(path.parent, root=Path(binding["root"]))
            if warning:
                warnings["gitignore_warning"] = warning
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
    def check_publication(destination):
        _check_not_ledger(path, root)
        _check_not_ledger(destination, root)

    _atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n", mode=0o600,
                  root=_preference_write_root(path, root, scope, env, home), check_target=check_publication)
    applied = resolve(root, env=env, home=home)
    if applied["default"] != record["default"] or applied["source"] != _SOURCES[scope]:
        warnings["default_not_applied_warning"] = (
            "the saved %s default is not the one that applies (reasons: %s)"
            % (scope, ", ".join(applied["reasons"]) or "none; another layer takes precedence"))
    return dict(record, **warnings) if warnings else record


def _sync_target(root, scope, env, home):
    if scope == "project":
        return _project_target(root).parent / PROJECT_SYNC
    prefs, reason = _user_path(env, home)
    if prefs is None or reason:
        raise ValueError("OPTIMAX_PREFS_PATH must be an absolute path or a home directory must exist")
    return _user_sync_path(env, home)  # None when the preference file itself is named sync.json


def clear_sync(root, scope, env=None, home=None):
    """Remove the retired sync consent file for `scope`. Returns whether a file was removed."""
    env = os.environ if env is None else env
    _check_scope(scope)
    target = _sync_target(root, scope, env, home)
    if target is None:
        return False
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("ambiguous sync consent file preserved")
    status, payload = _read_small(target, _PREF_LIMIT, owned=True, nofollow=True)
    try:
        data = json.loads(payload.decode("utf-8-sig")) if status == "ok" else None
    except (ValueError, RecursionError):
        data = None
    required = {"schema", "user_id", "sync", "scope", "set_at", "set_by"}
    if not (isinstance(data, dict) and required <= set(data) <= required | {"root", "root_id"}
            and type(data["schema"]) is int and data["schema"] == 1
            and _safe_id(data["user_id"]) and data["sync"] is True and data["scope"] == scope
            and data["set_by"] == "explicit" and _valid_set_at(data["set_at"])):
        raise ValueError("ambiguous sync consent file preserved")
    current = os.lstat(target)
    if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino) or not stat.S_ISREG(current.st_mode):
        raise ValueError("ambiguous sync consent file preserved")
    os.unlink(target)
    return True


def clear_default(root, scope, env=None, home=None):
    """Remove the preference file for `scope`. Returns whether a file was removed."""
    env = os.environ if env is None else env
    _check_scope(scope)
    path = _target(root, scope, env, home)
    _check_not_ledger(path, root)
    try:
        os.unlink(path)
    except FileNotFoundError:
        return False
    return True


# ---------------------------------------------------------------- user id (0.7.6)

PROJECT_PIN = "identity.json"
_PIN_KEYS = frozenset(("schema", "user_id", "root", "set_at"))  # plus "root_id" outside a real .git directory
_LEDGER_SUFFIX = "-model-perf.csv"
_LEDGER_LISTING_LIMIT = 4096
_OTHERS_SHOWN = 5
_HOLDER_FILES = 256  # the controller's bounds (performance._HOLDER_FILES, _HOLDER_BUDGET); the two must agree
_HOLDER_BUDGET = 2.5  # seconds
_HOLDER_BYTES = 64 << 20
_SESSION_HEADER = ("schema_version", "sequence", "timestamp", "event_type", "user_id",
                   "platform", "role", "tier", "run_id", "epoch", "data")
_LEGACY_SESSION_HEADER = tuple(field for field in _SESSION_HEADER if field != "tier")


def _identity():
    """The sibling `identity` module (package import first; a script directory import otherwise)."""
    try:
        from . import identity
        return identity
    except ImportError:
        pass
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import identity
    return identity


def _pin_path(root):
    """(path of the project pin, binding), or (None, None) when the preference directory cannot be trusted."""
    pref_dir, binding = _project_layout(root)
    try:
        if os.path.islink(pref_dir):
            return None, None
    except (OSError, ValueError):
        return None, None
    return pref_dir / PROJECT_PIN, binding


def read_pin(root):
    """The user id pinned for this project, or None. Never raises, never writes.

    The pin is `identity.json` beside the project preference (`.git/optimax/` for a real .git directory, else
    `.optimax/`). It is trusted only when it is a small regular file owned by the current uid (not a symbolic link),
    holds exactly the expected keys, and is bound to this checkout by `root` (and `root_id` outside git); anything
    else reads as no pin.
    """
    try:
        path, binding = _pin_path(root)
        if path is None:
            return None
        status, payload = _read_small(str(path), _PREF_LIMIT, owned=True, nofollow=True)
        if status != "ok":
            return None
        data = json.loads(payload.decode("utf-8"))
        keys = _PIN_KEYS | ({"root_id"} if binding["root_id"] is not None else set())
        if not isinstance(data, dict) or set(data) != keys:
            return None
        if type(data["schema"]) is not int or data["schema"] != 1 or not _safe_id(data["user_id"]):
            return None
        if not _valid_set_at(data["set_at"]) or not _same_root(data["root"], binding["root"]):
            return None
        if binding["root_id"] is not None and data["root_id"] != binding["root_id"]:
            return None
        return data["user_id"]
    except Exception:
        return None


def write_pin(root, user_id, now=None):
    """Atomically write the project pin; True when written. Raises ValueError or OSError when it cannot.

    Written by `performance.py on` only (hooks and the guard never write). Outside a real .git directory the
    `.optimax/.gitignore` must ignore the file first, or nothing is written, because the pin names this checkout's
    path and the user's id and is never committed.
    """
    if not _safe_id(user_id):
        raise ValueError("user must be an explicit safe user ID (letters, digits, _, ., -)")
    if not primary_root(root).is_dir():
        raise ValueError("root must be an existing project directory")
    directory, binding = _project_layout(root)
    if os.path.islink(directory):
        raise ValueError("%s must not be a symbolic link" % directory.name)
    if os.path.lexists(directory) and not directory.is_dir():
        raise ValueError("%s exists and is not a directory" % directory.name)
    record = {"schema": 1, "user_id": user_id, "root": binding["root"], "set_at": _timestamp(now)}
    directory.mkdir(parents=True, exist_ok=True)
    if binding["root_id"] is not None:
        record["root_id"] = binding["root_id"]
        warning = _ensure_gitignore(directory, PROJECT_PIN, root=Path(binding["root"]))
        if warning:
            raise ValueError(warning)
    _atomic_write(directory / PROJECT_PIN, json.dumps(record, indent=2, sort_keys=True) + "\n",
                  root=Path(binding["root"]), mode=0o600)
    return True


def _continuity_policy():
    """THE switch point for owner decision A: an existing un-synced ledger under another id and no saved choice.

    "ask" (0.7.6): ask the user once; the pin written by `on` remembers the answer. "adopt_detected": use the
    detected id, with a note naming the other ledgers. Nothing else in the module depends on the choice.
    """
    return "ask"


def _record_user(root, env, home):
    """The id of a valid project record, else of a valid user record, whatever their on/off value."""
    pref_dir, binding = _project_layout(root)
    scratch = []
    project = _load_layer(pref_dir / PROJECT_PREFS, "project", None, scratch, binding)
    if project["user_id"] and not _is_auto(project["user_id"]):
        return project["user_id"], "project_record"
    user_path, _reason = _user_path(env, home)
    found = _load_layer(user_path, "user", None, scratch)["user_id"]
    return (found, "user_record") if found and not _is_auto(found) else (None, None)


def _bounded_ledger_names(directory, dir_fd, deadline):
    """(names, incomplete): eligible names listed before any cut, counting all entries against the
    enumeration cap. `incomplete` when the cap, the deadline or another enumeration error stopped the
    listing short; the names already listed are kept."""
    names = []
    try:
        with os.scandir(directory if dir_fd is None else dir_fd) as entries:
            for index, entry in enumerate(entries):
                if index >= _LEDGER_LISTING_LIMIT or time.monotonic() >= deadline:
                    return names, True
                name = entry.name
                if name.endswith(_LEDGER_SUFFIX) and _eligible_ledger_id(name[:-len(_LEDGER_SUFFIX)]):
                    names.append(name)
    except OSError:
        return names, True
    if time.monotonic() >= deadline:
        return names, True
    return names, False


def _ledger_ids_detail(root):
    """(ids, incomplete): ids as in `_ledger_ids`; `incomplete` when the listing was cut short by the entry cap,
    the deadline, or another enumeration error. An absent or non-directory `model-perf/` is not incomplete: it
    provably holds no ledger, as in `_scan_session`."""
    directory = os.path.join(str(primary_root(root)), "model-perf")
    deadline = time.monotonic() + _HOLDER_BUDGET
    try:
        with _ledger_directory(directory) as dir_fd:
            names, incomplete = _bounded_ledger_names(directory, dir_fd, deadline)
            return sorted(name[:-len(_LEDGER_SUFFIX)] for name in names), incomplete
    except (FileNotFoundError, NotADirectoryError):
        return [], False
    except (OSError, ValueError):
        return [], True


def _ledger_ids(root):
    """Ids of the `*-model-perf.csv` files in `model-perf/`, as spelled, sorted. Names only: no file is opened."""
    ids, _incomplete = _ledger_ids_detail(root)
    return ids


@contextmanager
def _ledger_directory(directory):
    """Use a directory fd where available so a replaced directory can't redirect a holder scan."""
    if not stat.S_ISDIR(os.lstat(directory).st_mode):
        raise NotADirectoryError(directory)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow and os.scandir in os.supports_fd and os.open in os.supports_dir_fd:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | nofollow)
        try:
            yield fd
        finally:
            os.close(fd)
    else:
        yield None


def _file_holds(path, needles, chunk=1 << 20, dir_fd=None):
    """True when one of `needles` (bytes) occurs in the regular file at `path`; a symbolic link is never followed."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if not getattr(os, "O_NOFOLLOW", 0) and os.path.islink(path):
        raise ValueError("symbolic link")
    descriptor = os.open(path, flags) if dir_fd is None else os.open(path, flags, dir_fd=dir_fd)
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


def _file_has_session(path, user, session, deadline, dir_fd=None, clock=time.monotonic, *, latest=False):
    """Return (found, truncated); with latest, return the last enabled flag or None if absent."""
    found = None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if not getattr(os, "O_NOFOLLOW", 0) and stat.S_ISLNK(os.lstat(path, dir_fd=dir_fd).st_mode):
        return (None if latest else False), False
    descriptor = os.open(path, flags) if dir_fd is None else os.open(path, flags, dir_fd=dir_fd)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            return (None if latest else False), False
        truncated = info.st_size > _HOLDER_BYTES

        def lines():
            remaining = _HOLDER_BYTES
            while remaining and clock() < deadline:
                line = stream.readline(remaining + 1)
                remaining -= len(line)
                if not line or remaining < 0 or clock() >= deadline:
                    break
                yield line.decode("utf-8")

        previous = csv.field_size_limit(_HOLDER_BYTES)
        try:
            reader = csv.reader(lines(), strict=True)
            header = tuple(next(reader, ()))
            if header not in (_SESSION_HEADER, _LEGACY_SESSION_HEADER):
                return (None if latest else False), truncated
            schema = "2" if header == _SESSION_HEADER else "1"
            for sequence, row in enumerate((row for row in reader if row), 1):
                if clock() >= deadline:
                    break
                if (len(row) != len(header) or row[:2] != [schema, str(sequence)] or row[4] != user
                        or (sequence == 1) != (row[3] == "metadata")):
                    return (found if latest else False), truncated
                if row[3] != "session" or any(row[5:-1]):
                    continue
                event = json.loads(row[-1])
                if (isinstance(event, dict) and event.get("session") == session
                        and type(event.get("enabled")) is bool and isinstance(event.get("generation"), str)
                        and event["generation"].strip() and isinstance(event.get("source", ""), str)):
                    if not latest:
                        return True, False
                    found = event["enabled"]
        except (csv.Error, ValueError, RecursionError):
            pass
        finally:
            csv.field_size_limit(previous)
    return (found if latest else False), truncated


def session_holders(root, session, with_incomplete=False):
    """Ids whose `*-model-perf.csv` in `root`/model-perf already records `session`, sorted by file name.

    Uses the same read-only session event check as the controller, within the file, byte and time limits.
    Never follows symlinks and never raises. With `with_incomplete` it returns `(holders, incomplete)`, where
    `incomplete` is true when a file, byte or time limit cuts the scan short (a partial list).
    """
    holders, incomplete = _scan_session(root, session)
    return (holders, incomplete) if with_incomplete else holders


def _scan_session_detail(root, session, *, latest=False):
    """(holders, incomplete, byte_limited): `incomplete` when a file, byte, time or enumeration cut shortened
    the scan; `byte_limited` only when a ledger file exceeded the byte limit (the case SessionStart must not
    fall back from)."""
    if not (isinstance(session, str) and _SESSION_ID.fullmatch(session)):
        return [], False, False
    holders, incomplete, byte_limited = [], False, False
    try:
        directory = os.path.join(str(root), "model-perf")
        deadline = time.monotonic() + _HOLDER_BUDGET
        with _ledger_directory(directory) as dir_fd:
            listed, listing_incomplete = _bounded_ledger_names(directory, dir_fd, deadline)
            names = sorted(listed)
            if listing_incomplete:
                holders, incomplete, byte_limited = [], True, False
                return holders, incomplete, byte_limited
            incomplete = len(names) > _HOLDER_FILES
            for name in names[:_HOLDER_FILES]:
                if time.monotonic() > deadline:
                    incomplete = True
                    break
                try:
                    path = os.path.join(directory, name) if dir_fd is None else name
                    user = name[:-len(_LEDGER_SUFFIX)]
                    options = {"latest": True} if latest else {}
                    found, truncated = _file_has_session(path, user, session, deadline, dir_fd, **options)
                    incomplete |= truncated
                    byte_limited |= truncated
                    if latest and found is not None:
                        holders.append((user, found))
                    elif not latest and found:
                        holders.append(user)
                except (OSError, ValueError):
                    continue
                if time.monotonic() >= deadline:
                    incomplete = True  # the file may have been cut short by the deadline
    except (FileNotFoundError, NotADirectoryError):
        return [], False, False
    except TimeoutError:
        return [], True, False
    except OSError:
        return [], True, False
    except Exception:
        return [], False, False
    return holders, incomplete, byte_limited


def _scan_session(root, session, *, latest=False):
    holders, incomplete, _byte_limited = _scan_session_detail(root, session, latest=latest)
    return holders, incomplete


def _sync_enabled(root, env, home, team_check):
    try:
        return sync_state(root, env=env, home=home, team_check=team_check)["enabled"]
    except Exception:
        return False


def _others_note(others):
    return ("Other ledgers in model-perf/: %s. They are treated as other people's. If one is yours, run on with "
            "--user <that-id> --pin-user." % ", ".join(others))


def resolve_user(root, env=None, home=None, explicit=None, session_user=None, allow_git=True, git_timeout=5.0,
                 team_check=None):
    """Who is the user for `root`? Never raises, never writes, never uses the network or the OS user name.

    `auto`, in any letter case, as the flag, as OPTIMAX_USER or as the ledger holding the session means "resolve": it is
    never a user id, and a legacy ledger with that name is not evidence of another user's history.

    Order (`source`): the `--user` flag (`flag`), OPTIMAX_USER (`env`), the ledger already holding this session
    (`session_user`, `session_ledger`), the project pin (`pin`), a valid project record then user record
    (`project_record`, `user_record`), then an id detected from the GitHub CLI, `git config --global github.user`
    or the GitLab CLI (`gh`, `git_github_user`, `glab`), else ask (`none`). A ledger is never adopted because it is
    the only file in model-perf/: a detected id continues an existing ledger only when the names match (case
    insensitively, the ledger's spelling wins), and with other un-synced ledgers present and no match the result
    is `ask="continuity"` (see `_continuity_policy`). A team setting counts only if the caller provides a
    `team_check` and the sync gate enables it. If git times out (5 seconds by default), ignore lower-ranked
    candidates before matching ledgers and ask if no GitHub CLI candidate remains. `allow_git=False` (the guard)
    never starts a process.

    Returns dict(user_id, source, note, ask, others, reasons, candidate): `ask` is None, "none" or "continuity",
    `others` the other ledger ids (at most five), `candidate` the detected id behind a continuity question.
    """
    env = os.environ if env is None else env
    reasons = []

    def result(user_id, source, note=None, ask=None, others=None, candidate=None):
        unique = []
        for reason in reasons:
            if reason not in unique:
                unique.append(reason)
        return dict(user_id=user_id, source=source, note=note, ask=ask, others=list(others or []),
                    reasons=unique, candidate=candidate)

    if explicit is not None and not _is_auto(explicit):
        if _safe_id(explicit):
            return result(explicit, "flag")
        reasons.append("unsafe_user_id")
        return result(None, "flag")
    raw = env.get("OPTIMAX_USER") if hasattr(env, "get") else None
    if raw not in (None, "") and not _is_auto(raw):
        if _safe_id(raw):
            return result(raw, "env")
        reasons.append("unsafe_user_id")  # set but unusable: never fall through to a guess
        return result(None, "env")
    if _safe_id(session_user) and not _is_auto(session_user):
        return result(session_user, "session_ledger")
    pinned = read_pin(root)
    if pinned and not _is_auto(pinned):
        return result(pinned, "pin")
    recorded, source = _record_user(root, env, home)
    if recorded:
        return result(recorded, source)
    found = _identity().detect(env, _home(home), allow_git, git_timeout)
    reasons.extend(found["reasons"])
    candidates = found["candidates"]
    if "git_timeout" in reasons:
        # A lower-ranked login cannot win just because git was slow, even if it matches an existing ledger.
        candidates = [(name, origin) for name, origin in candidates if origin == "gh"]
    if not candidates:
        return result(None, "none", ask="none")  # model-perf/ is not even listed: nothing to match against
    ledgers, listing_incomplete = _ledger_ids_detail(root)
    spellings = {}
    for item in ledgers:
        spellings.setdefault(item.lower(), []).append(item)
    matches = [(name, origin) for name, origin in candidates if name in spellings]
    if matches:
        name, origin = matches[0]
        spelled = spellings[name]
        chosen = name if name in spelled else spelled[0]
        note = None
        if len(matches) > 1:
            note = ("Several of your accounts have a ledger here (%s); using %s, the first listed."
                    % (", ".join(item for item, _ in matches), chosen))
        return result(chosen, origin, note=note)
    name, origin = candidates[0]
    if listing_incomplete:
        reasons.append("ledger_listing_incomplete")
        return result(None, origin, ask="continuity", others=[], candidate=name)
    if not ledgers:
        return result(name, origin)
    shown = ledgers[:_OTHERS_SHOWN]
    if _sync_enabled(root, env, home, team_check) or _continuity_policy() == "adopt_detected":
        return result(name, origin, note=_others_note(shown), others=shown)
    return result(None, origin, ask="continuity", others=shown, candidate=name)


def _git_timeout_text(result):
    return ("Optimax could not resolve your user id: git was too slow to read `github.user`. "
            if "git_timeout" in result.get("reasons", ()) else "")


def _missing_user_text(result):
    return _git_timeout_text(result) or "Optimax could not find a GitHub or GitLab user id on this machine. "


def ask_text(result, command):
    """The one-time question for a `resolve_user` result with `ask` set, else None.

    `command(user)` gives the ready `on` command line for a user argument; it is quoted here in backticks.
    """
    kind = result.get("ask")
    if kind == "none":
        return (_missing_user_text(result) + "Ask the user once for the id to use (it names their ledger file, "
                "model-perf/<id>-model-perf.csv), then run: `{}`. Optimax "
                "remembers it for this project. To set it everywhere, export OPTIMAX_USER. Do not take it from the "
                "ledger files in model-perf/; do not run gh api or any other network call; never offer the OS login "
                "name.".format(command("<your-id>")))
    if kind == "continuity":
        others, new = result.get("others") or [], result.get("candidate")
        label = "GitLab" if result.get("source") == "glab" else "GitHub"
        timeout = _git_timeout_text(result)
        if not others:
            return timeout + ("Optimax could not list the ledgers in model-perf/ completely, and your {label} id is {new}. "
                    "Ask the user once which id to use, then run `{keep}`. Optimax remembers the choice for this "
                    "project.").format(label=label, new=new, keep=command("<your-id>"))
        if len(others) == 1:
            return timeout + ("This project has a ledger for {old} and your {label} id is {new}. Ask the user once which to "
                    "use, then run one of: `{keep}` (continue the existing history) or `{fresh}` (start a new "
                    "ledger). Optimax remembers the choice for this project.").format(
                        old=others[0], label=label, new=new, keep=command(others[0]), fresh=command(new))
        return timeout + ("This project has ledgers for {old} and your {label} id is {new}. Ask the user once which ledger "
                "is theirs, or whether to start a new one, then run one of: `{keep}` (continue that history) or "
                "`{fresh}` (start a new ledger). Optimax remembers the choice for this project.").format(
                    old=", ".join(others), label=label, new=new, keep=command("<chosen-id>"), fresh=command(new))
    return None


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


def _session_flag(session):
    """`--session <id>`, or `--session=<id>` for an id that starts with a dash (the controller's parser would
    otherwise read the id as another option). The same holds for the other id flags of receipt.py."""
    return ("--session=%s" if str(session).startswith("-") else "--session %s") % session


def _shell_path(value, placeholder, force_placeholder=False, windows=None):
    """One path as a single shell word for the command text the model copies.

    POSIX: shlex.quote, so spaces, quotes, backticks and $(...) stay literal. Windows: double quotes, which cmd.exe,
    Git Bash and PowerShell all accept, with the placeholder instead when the path holds a character one of them
    would still expand or unescape inside double quotes (a double quote, % or ! for cmd.exe (delayed expansion),
    $ or a backtick for Git Bash and PowerShell, a doubled backslash such as a UNC path for Git Bash) or ends
    in a backslash (it would escape the closing quote). A path with control characters, or longer than 300
    characters, always gets the placeholder, and so does any path when `force_placeholder` is set (the text
    bound). `windows` (default: this system) selects the Windows rules, for callers that print text for another
    system.
    """
    windows = _WINDOWS if windows is None else windows
    text = str(value)
    if force_placeholder or not _PATH_TEXT.fullmatch(text) or (windows and (
            _WINDOWS_UNSAFE.search(text) or "\\\\" in text or text.endswith("\\"))):
        text = placeholder
    if windows:
        return '"' + text + '"'
    return shlex.quote(text)


def _has_ledger(directory):
    """Check for a regular ledger by name and metadata only, without opening any ledger file."""
    deadline = time.monotonic() + _HOLDER_BUDGET
    try:
        with _ledger_directory(directory) as dir_fd:
            listed, _incomplete = _bounded_ledger_names(directory, dir_fd, deadline)
            for name in listed:
                try:
                    path = directory / name if dir_fd is None else name
                    if stat.S_ISREG(os.lstat(path, dir_fd=dir_fd).st_mode):
                        return True
                except OSError:
                    continue
            return False
    except OSError:
        return False


def _hook_project(data, env, home):
    """The project the SessionStart hook describes: the candidates of _hook_bases, deduplicated.

    With competing roots, search for an on session before consulting standing defaults, as the guard does.
    An off session must not be mistaken for an unset one; a scan cut short by the file cap, the time budget
    or enumeration is not proven, so it falls through to the normal selection below, while a ledger over the
    byte limit still stops the hook. Returns (root, state, ledger),
    or None without a usable directory.
    """
    roots = []
    for base in _hook_bases(data, env):
        if base is None:
            continue
        root = primary_root(base)
        if not any(same_path(root, seen) for seen in roots):
            roots.append(root)
    if len(roots) > 1:
        known, uncertain = None, False
        for root in roots:
            holders, _incomplete, byte_limited = _scan_session_detail(root, data.get("session_id"), latest=True)
            uncertain |= byte_limited  # only a byte limit stops the hook; a count/deadline/enumeration cut falls through
            selected = env.get("OPTIMAX_USER")
            if not _eligible_ledger_id(selected):
                selected = read_pin(root)
            if any(user == selected for user, _ in holders):
                holders = [(user, enabled) for user, enabled in holders if user == selected]
            if any(enabled for _, enabled in holders):
                return root, dict(resolve(root, env=env, home=home), default="unset"), True
            if holders and known is None:
                known = root
        if known is not None:
            return known, dict(resolve(known, env=env, home=home), default="unset"), True
        if uncertain:
            root = roots[0]
            return root, dict(resolve(root, env=env, home=home), scan_incomplete=True), True
    fallback = None
    startup = data.get("source") in ("startup", "clear")
    for root in roots:
        state = resolve(root, env=env, home=home)  # no team_check; _hook_user may run one bounded `git config` later
        directory = root / "model-perf"
        try:
            ledger = stat.S_ISDIR(os.lstat(directory).st_mode)
        except OSError:
            ledger = False
        # The startup hint needs a real ledger, not just an empty folder. Check names and metadata, never bytes.
        if startup and ledger and state["default"] == "unset":
            ledger = _has_ledger(directory)
        found = (root, state, ledger)
        if state["default"] in ("on", "off") or ledger:
            return found
        if fallback is None:
            fallback = found
    return fallback


_SOURCE_WORDS = {"gh": "the GitHub CLI login", "git_github_user": "git config github.user",
                 "glab": "the GitLab CLI login", "pin": "this project's saved id",
                 "project_record": "this project's saved id", "user_record": "your preferences",
                 "env": "OPTIMAX_USER", "session_ledger": "the ledger that already holds this session",
                 "flag": "--user"}
_HOOK_GIT_TIMEOUT = 0.5  # seconds the hook allows `git config`; a timeout rules out lower-ranked logins


def _hook_user(root, env, home, session=None):
    """resolve_user for the hook; never raises. A failure reads as no id (the ask text).

    The ledger that already holds `session` counts as the controller counts it: only a single holder from a complete
    scan is the session's id (the controller passes no holder when several ledgers record the session, or when the
    scan was cut short by the file cap, the time budget, or enumeration: a partial list proves nothing, so that step
    is skipped and the next step applies). A ledger over the byte limit is the exception: no fallback id is chosen.
    """
    try:
        holders, incomplete, byte_limited = _scan_session_detail(root, session)
        if len(holders) > 1:  # several holders are proven even by a partial scan
            return dict(user_id=None, session_holders=holders)
        if byte_limited:
            return dict(user_id=None, scan_incomplete=True)
        holder = holders[0] if holders and not incomplete else None
        found = resolve_user(root, env=env, home=home,
                             session_user=holder,
                             git_timeout=_HOOK_GIT_TIMEOUT)
        if holder:
            found = dict(found, session_holder=holder)
        if incomplete:
            note = ("the session-ledger scan was incomplete (more than %d ledgers, or the %s s budget ran out), "
                    "so no id was taken from a ledger; pass --user to be sure." % (_HOLDER_FILES, _HOLDER_BUDGET))
            found = dict(found, note=" ".join(filter(None, (found.get("note"), note))))
        return found
    except Exception:
        return dict(user_id=None, source="none", note=None, ask="none", others=[], reasons=[], candidate=None)


def _default_origin(state):
    """Where the standing default comes from (only meaningful when it is on)."""
    return state["source"] + (", set " + state["set_at"][:10] if state["set_at"] else "")


def _activation_flow(source, command, note="", holder=None):
    """Explicit activation steps for a standing default, shared by the startup and resume or compact texts.

    `command` is the ready `on` command line, or None when the id question in the same text already holds it. With
    `holder` (the id whose ledger already records the session) the activation is explicit, not from the default.
    """
    run = "run `{}` (--platform is your actual host)".format(command) if command else \
        "run the `on` command given above (--platform is your actual host)"
    phrase = ("tell the user this activation is explicit, not from the standing default, because the session is "
              "already recorded under {}".format(holder)) if holder else \
        "tell the user this activation comes from the {} default".format(source)
    return ("If session_state is unset, run the explicit activation flow: do the fresh instruction audit and "
            "Orchestrator recommendation, {0}, then {1}. "
            "Optional flags: --complexity (optional: low|medium|high|super_high); --instruction-context (optional, a "
            "JSON object of host facts, normally omitted). ").format(phrase, run) + note


_HOST_DIRS = {".claude": "claude", ".codex": "codex"}


def _under(path, directory):
    """True when the absolute `path` lies inside the absolute `directory`, compared as written (case folded on Windows), or
    through another spelling of the same existing directory (same_path)."""
    try:
        base = os.path.normcase(os.path.normpath(os.path.expanduser(directory)))
        text = os.path.normcase(os.path.normpath(path))
    except (TypeError, ValueError):
        return False
    if not directory or not os.path.isabs(base):
        return False
    if text.startswith(base.rstrip("\\/") + os.sep):
        return True
    # Another spelling of the directory (letter case on a case-insensitive volume): an ancestor of `path` is the same one.
    for ancestor in Path(text).parents:
        if same_path(ancestor, base):
            return True
    return False


def _codex_shaped(data):
    """A Codex payload without a usable transcript: `transcript_path` is present and null, or it carries a `turn_id`."""
    return ("turn_id" in data) or ("transcript_path" in data and data["transcript_path"] is None)


def _hook_host(data, env=None):
    """The host this payload comes from, or None when it cannot be told.

    The payload is the only per-session signal: CLAUDE_PROJECT_DIR can be inherited from another host's terminal.
    A transcript under $CODEX_HOME is Codex and one under $CLAUDE_CONFIG_DIR is Claude (the deeper directory wins when
    one holds the other); otherwise the transcript path names `.claude` or `.codex`. A null transcript or a `turn_id`
    marks Codex (Claude always sends a transcript path) when the path names no host.
    """
    env = {} if env is None else env
    path = data.get("transcript_path")
    if isinstance(path, str) and os.path.isabs(path) and "\x00" not in path:
        best, host = -1, None
        for name, found in (("CODEX_HOME", "codex"), ("CLAUDE_CONFIG_DIR", "claude")):
            directory = _env_text(env, name)
            expanded = os.path.expanduser(directory) if directory else directory
            if directory and _under(path, directory) and len(expanded) > best:
                best, host = len(expanded), found
        if host:
            return host
        hosts = {_HOST_DIRS[part.lower()] for part in Path(path).parts if part.lower() in _HOST_DIRS}
        if len(hosts) == 1:
            return hosts.pop()
    # No path, or a path that names no host: a null transcript or a turn_id still marks Codex.
    return "codex" if _codex_shaped(data) else None


def _hook_bases(data, env):
    """Candidate project directories for this hook run, in order.

    Codex: the payload cwd only, because a Codex started from a Claude terminal inherits CLAUDE_PROJECT_DIR for
    another project; when the cwd is unusable, the inherited project directory is the only base (the dispatch guard
    does the same). Claude, or a host that cannot be told from the payload: CLAUDE_PROJECT_DIR first, then the payload
    cwd (the dispatch guard looks in the same order), and _hook_project picks the first that has a standing default or
    a ledger.
    """
    cwd = _usable_dir(data.get("cwd"))
    inherited = _usable_dir(env.get("CLAUDE_PROJECT_DIR"))
    if _hook_host(data, env) == "codex":
        return [cwd if cwd is not None else inherited]
    return [inherited, cwd]


_STATUS_ID_WORDS = "in place of <user> in the status command. "


def _ask_for_status(result, placeholder="<user>"):
    """The one-time question when no `on` command may be offered: only the id for `status`."""
    instruction = _STATUS_ID_WORDS.replace("<user>", placeholder)
    if result.get("ask") == "continuity":
        others, new = result.get("others") or [], result.get("candidate")
        label = "GitLab" if result.get("source") == "glab" else "GitHub"
        if not others:
            held = ("Optimax could not list the ledgers in model-perf/ completely, and your {} id is {}. "
                    .format(label, new))
        elif len(others) == 1:
            held = "This project has a ledger for {} and your {} id is {}. ".format(others[0], label, new)
        else:
            held = "This project has ledgers for {} and your {} id is {}. ".format(", ".join(others), label, new)
        return _git_timeout_text(result) + held + "Ask the user once which id is theirs, then use it as --user " + instruction
    override = "To set it everywhere, export OPTIMAX_USER. " if "git_timeout" in result.get("reasons", ()) else ""
    return (_missing_user_text(result) + "Ask the user once for the id to use (it names their ledger file, "
            "model-perf/<id>-model-perf.csv; do not take it from the ledger files in model-perf/; do not run gh api "
            "or any other network call; never offer the OS login name), then use it as --user " + instruction
            + override)


def _unknown_holder_text(stack):
    text = ("Optimax: The session-ledger scan was incomplete, so the session holder is unknown. "
            "Do not apply a standing default or activate until the holder is established. " + _CONTRACT_LINE)
    return text + ("\n" + stack if stack else "")


def _hook_text(data, env, home, shorten=False, lean=False, memo=None, fixed=False):
    """The SessionStart text (see `hook_output` for the options).

    `shorten` replaces every path by its placeholder, `lean` leaves out the context-stack line, `memo` (a dict)
    keeps the resolved user id between calls so a second pass never starts git again, and `fixed` returns the short
    fixed text (with the Codex lines that must survive) instead of the full one.
    """
    matcher = data.get("source")
    startup = matcher in ("startup", "clear")
    stack = "" if lean else _stack_line(env, home)
    memo = {} if memo is None else memo
    if "project" not in memo:
        memo["project"] = _hook_project(data, env, home)
    chosen = memo["project"]
    if chosen is None:
        return stack
    root, state, ledger = chosen
    if state.get("scan_incomplete"):
        return _unknown_holder_text(stack)
    session = data.get("session_id")
    session = session if isinstance(session, str) and _SESSION_ID.fullmatch(session) else "<session>"
    session_flag = _session_flag(session)
    scripts = _shell_path(Path(__file__).resolve().parent / "performance.py", "<path-to-optimax>/performance.py",
                          shorten)
    root_word = _shell_path(root, "<project-root>", shorten)
    default_on = state["default"] == "on"
    host = _hook_host(data, env) or "<claude|codex>"
    if fixed:
        # No id is resolved and no command is printed: the host's skill instructions and `status` give them.
        codex_default = default_on and host == "codex"
        return (_OVERLONG_TEXT
                + (" " + _CODEX_ENV_DEFAULT_SHORT if codex_default and state["source"] == _SOURCES["env"] else "")
                + (" " + _SELF_TEST_LINE.rstrip() if codex_default else ""))
    # The id is needed only where a status or on command is printed; otherwise nothing is resolved (no git, no listing).
    resolved = None
    if default_on or (ledger and not startup):
        memo = {} if memo is None else memo
        if "user" not in memo:
            memo["user"] = _hook_user(root, env, home, data.get("session_id"))
        resolved = memo["user"]
    holders = resolved.get("session_holders") if resolved else None
    if holders:
        shown = ", ".join(holders[:_OTHERS_SHOWN]) + (", and others" if len(holders) > _OTHERS_SHOWN else "")
        status = "python3 -I -B {} --root {} --user <user> {} status".format(scripts, root_word, session_flag)
        text = ("Optimax: This session is already recorded under multiple user ids: {}. "
                "Ask the user to choose an existing holder, then replace <user> in `{}` with that id. "
                "Do not apply a standing default to this session. {}If session_state is off or unset, "
                "do nothing and do not activate.").format(shown, status, _CONTRACT_LINE)
        return text + ("\n" + stack if stack else "")
    if resolved and resolved.get("scan_incomplete"):
        return _unknown_holder_text(stack)
    user = resolved["user_id"] if resolved else None
    # The id the standing default itself belongs to: `on --source` is refused for any other id.
    default_user = state["user_id"] if default_on else None
    # A ledger already holding this session is the id the controller uses (performance.py _resolve_user). When it
    # belongs to another id than the default, the printed status and on commands take no --user, and the on command
    # takes no --source either: an auto:* `on` is refused for an id other than the default's.
    held = resolved is not None and resolved["source"] == "session_ledger"
    held_elsewhere = held and bool(default_user) and user != default_user
    known = default_user or user
    on_user = default_user or user
    # A single complete-scan holder whose spelling differs from the resolved id only in letter case: an env-resolved
    # id wins in resolve_user, but the controller refuses that spelling for the holder's ledger, so the printed
    # commands must name the holder's spelling (the controller's case refusal is the source of truth).
    holder = resolved.get("session_holder") if resolved else None
    holder_mismatch = bool(holder and user and holder != user and holder.casefold() == user.casefold())
    if holder_mismatch:
        on_user = holder

    # Codex hooks run with an environment the agent's shell may not share, so the shell cannot back an env default
    # (`on --source auto:env` is refused there) and may not find the id the hook found: the printed commands then do
    # not depend on either.
    codex_env_default = default_on and host == "codex" and state["source"] == _SOURCES["env"]
    hook_env_id = host == "codex" and bool(known) and (
        codex_env_default or (resolved is not None and resolved["source"] in _HOOK_ENV_ID_SOURCES))

    def ready(user_argument):
        source_flag = " --source " + state["source"] if default_on and state["source"] and not codex_env_default \
            and not holder_mismatch else ""
        return "python3 -I -B {} --root {} {} on --user {}{} --platform {}".format(
            scripts, root_word, session_flag, user_argument, source_flag, host)

    def ready_held():
        """The on command for a session that another ledger holds (held_elsewhere): the controller takes the holder."""
        return "python3 -I -B {} --root {} {} on --platform {}".format(scripts, root_word, session_flag, host)

    # The status command has no --user once an id is known: the controller then looks for the ledger that already
    # holds this session before it falls back to the project's saved id. When no ledger holds the session and the
    # standing default belongs to another id than the project's, that fallback is the wrong ledger, so the default's id
    # is named in status as well.
    default_differs = bool(default_user) and user != default_user and not held and not holder_mismatch
    if held_elsewhere:
        status_user = ""
    elif holder_mismatch:
        status_user = "--user %s " % holder
    else:
        status_user = "" if known and not hook_env_id and not default_differs else "--user %s " % (known or "<user>")
    status = "python3 -I -B {} --root {} {}{} status".format(scripts, root_word, status_user, session_flag)

    def lead_for(with_on):
        """(text before the commands, whether it already holds the `on` command line)."""
        if held_elsewhere:
            text = ("Optimax user id: {0} (from {1}). This session is already recorded under {0}, so the status and "
                    "`on` commands take no --user; do not ask the user for an id. The standing default belongs to {2}, "
                    "and it is not used to activate this session. ").format(user, _SOURCE_WORDS["session_ledger"],
                                                                            default_user)
            return text, False
        if default_differs:
            words = _SOURCE_WORDS["project_record" if state["source"] == _SOURCES["project"] else
                                  "user_record" if state["source"] == _SOURCES["user"] else "env"]
            text = ("Optimax user id: {} (from {}). Use it as --user in the status and `on` commands; do not ask the "
                    "user for an id. ").format(default_user, words)
            if user and user != default_user:
                text += ("This project's saved id is {0}, but the standing default belongs to {1}, and no ledger holds "
                         "this session yet, so the status and `on` commands name {1}. ").format(user, default_user)
            return text, False
        if holder_mismatch:
            if with_on:
                text = ("Optimax user id: {0} (from {1}). This session is already recorded under {2}, so use {2} as "
                        "--user in the status and `on` commands; do not ask the user for an id. ").format(
                            user, _SOURCE_WORDS.get(resolved["source"], "this machine"), holder)
            else:
                text = ("Optimax user id: {0} (from {1}). This session is already recorded under {2}, so use {2} as "
                        "--user in the status command; do not ask the user for an id. ").format(
                            user, _SOURCE_WORDS.get(resolved["source"], "this machine"), holder)
            return text + (resolved["note"] + " " if resolved["note"] else ""), False
        if user:
            text = "Optimax user id: {} (from {}). {} ".format(
                user, _SOURCE_WORDS.get(resolved["source"], "this machine"),
                "Use it as --user; do not ask the user for an id." if with_on else
                "The status command finds it by itself; do not ask the user for an id.")
            return text + (resolved["note"] + " " if resolved["note"] else ""), False
        if resolved is not None and resolved["ask"]:
            if with_on:
                return "{} Use that id for --user in place of <user> in the status command. ".format(
                    ask_text(resolved, ready)), True
            return _ask_for_status(resolved), False
        if resolved is not None:
            if with_on:
                return ("OPTIMAX_USER is set but is not a valid user id (letters, digits, _, ., -), so Optimax will "
                        "not guess one. Ask the user to fix or unset it, or for the id to use, then run `{}`. "
                        .format(ready("<your-id>"))), True
            return ("OPTIMAX_USER is set but is not a valid user id (letters, digits, _, ., -), so Optimax will not "
                    "guess one. Ask the user to fix or unset it, or for the id to use " + _STATUS_ID_WORDS), False
        return "", False

    def flow():
        _text, has_on = lead_for(True)
        if held_elsewhere:
            return _activation_flow(None, None if has_on else ready_held(), holder=user)
        if holder_mismatch:
            return _activation_flow(None, None if has_on else ready(holder), holder=holder)
        source = "OPTIMAX_DEFAULT environment" if codex_env_default else state["source"]
        return _activation_flow(source, None if has_on else ready(on_user or "<your-id>"),
                                _CODEX_ENV_DEFAULT_NOTE if codex_env_default else "")

    def origin():
        return "OPTIMAX_DEFAULT in the hook's environment" if codex_env_default else _default_origin(state)

    selftest = _SELF_TEST_LINE if host == "codex" else ""

    invoke = "$optimax" if host == "codex" else "/optimax:optimax"  # the skill's own name differs by host
    parts = []
    if startup:
        if default_on:
            if state["source"] == _SOURCES["env"]:
                stop = ("The user can stop the default by unsetting OPTIMAX_DEFAULT, setting OPTIMAX_AUTOACTIVATE=0, "
                        "or running `off --scope project` (a project off overrides the env default).")
            elif state["source"] == _SOURCES["project"]:
                stop = "The user can stop the default with `off --scope project`."
            else:
                stop = "The user can stop the default with `off --scope user`."
            parts.append(
                "Optimax: a standing default is ON ({}). It is saved user consent, not an active session. {}"
                "Load the Optimax skill instructions first (Claude: the `optimax:optimax` skill; Codex: `$optimax`). "
                "Check the session with `{}`. {}"
                "Do this check before answering the user's first request; if it is skipped the session stays off. "
                "{} {}If session_state is off, do nothing. {}"
                .format(origin(), lead_for(True)[0], status, flow(), _CASUAL_LINE, selftest, stop))
        elif (state["reconfirm_scopes"] and state["default"] == "unset"
              and "kill_switch" not in state["reasons"]):
            parts.append(
                "Optimax: a saved default is from an older activation policy or has no usable owner and no longer "
                "applies. Do not activate "
                "Optimax. To use a standing default the user must run {} again.".format(
                    " or ".join("`{} on --scope {}`".format(invoke, scope)
                                for scope in state["reconfirm_scopes"])))
        if (not default_on and state["project_issue"] in ("foreign_pref", "corrupt_pref")
                and "kill_switch" not in state["reasons"]):
            parts.append(
                "Optimax: a saved project default does not apply to this checkout (stale, copied or corrupt), so "
                "no standing default is applied and Optimax stays off. The user can run `{} on "
                "--scope project` or `{} off --scope project` to replace it, or `python3 -I -B {} clear-default "
                "--root <project-root> --scope project` to remove it.".format(
                    invoke, invoke, _shell_path(Path(__file__).resolve(), "<path-to-optimax>/activation.py", shorten)))
        if not parts and state["suggest"] and state["default"] == "unset" and "kill_switch" not in state["reasons"]:
            parts.append("Optimax: this project suggests a standing default. Optimax stays off unless the user "
                         "chooses; they may run `{} on --scope project`.".format(invoke))
        if state["default"] == "unset" and ledger:
            parts.append("Optimax: Do not assume Optimax is on. Check this session with `python3 -I -B {} --root {} "
                         "{} status`.".format(scripts, root_word, session_flag))
        if (state["team_sync"] == "on" and (default_on or ledger) and "kill_switch" not in state["reasons"]
                and str(env.get("OPTIMAX_SYNC", "")).strip().lower() not in _SYNC_OFF_VALUES):
            parts.append(_TEAM_SYNC_LINE)
    elif default_on and matcher in ("resume", "compact"):
        # Addendum 0.7.6 item 5: after resume or compact, an unset session with a standing default is activated.
        parts.append(
            "Optimax context check after {}: a standing default is ON ({}). {}Load the Optimax skill instructions "
            "first (Claude: the `optimax:optimax` skill; Codex: `$optimax`). Then run `{}`. {}"
            "Do this before answering the user's next request; if it is skipped the session stays off. {} {}{}"
            "If session_state is off, do nothing. This is a reminder, not enforcement."
            .format(matcher, origin(), lead_for(True)[0], status, flow(),
                    _CASUAL_LINE, selftest, _CONTRACT_LINE))
    elif default_on or ledger:
        lead = lead_for(False)[0]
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


_OVERLONG_TEXT = (
    "Optimax context check: a standing default or a model-perf ledger exists here, but the full instructions were too "
    "long to print. Load the Optimax skill instructions first (Claude: the `optimax:optimax` skill; Codex: "
    "`$optimax`), then run its `performance.py --root <project-root> --session <session> status` command and follow "
    "session_state: if it is unset and a standing default is on, run the explicit activation flow; if it is off, do "
    "nothing.")


def hook_output(stdin_obj, env=None, home=None):
    """Return the SessionStart hook JSON object, or None. Never raises, never writes.

    The text is bounded by HOOK_CONTEXT_LIMIT characters whatever the paths and ids: over the bound, the paths become
    their placeholders, then the context-stack line is left out, and a text that is still too long (five 128-character
    ledger ids and a 128-character user id can do it) is replaced by a short fixed text that sends the model to the
    skill's status check. On Codex with a standing default on, the fixed text keeps the guard self-test line (and, for
    an OPTIMAX_DEFAULT default, the note to run `on` without --source); the ready `on` command is the part it drops.
    """
    try:
        env = os.environ if env is None else env
        data = stdin_obj if isinstance(stdin_obj, dict) else {}
        memo = {}
        text = None
        for options in ({}, {"shorten": True}, {"shorten": True, "lean": True}):
            text = _hook_text(data, env, home, memo=memo, **options)
            if not text or len(text) <= HOOK_CONTEXT_LIMIT:
                break
        else:
            text = _hook_text(data, env, home, memo=memo, shorten=True, lean=True, fixed=True)
            if len(text) > HOOK_CONTEXT_LIMIT:
                text = _OVERLONG_TEXT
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
    object then gives None). Every failure is None, which the hook treats as fail-open. Windows has no select() on a
    pipe, so a helper thread does the blocking reads and the deadline is kept by waiting on a queue.
    """
    try:
        descriptor = sys.stdin.fileno()
    except (AttributeError, ValueError, OSError):
        return None
    try:
        if _WINDOWS:
            try:
                import msvcrt
                msvcrt.setmode(descriptor, os.O_BINARY)  # no line-end translation, no Ctrl-Z end of file
            except (ImportError, AttributeError, OSError, ValueError):
                pass
        return _read_descriptor_payload(descriptor, limit, deadline)
    except (OSError, ValueError, ImportError):
        return None


def _chunk_source(descriptor):
    """`next_chunk(seconds)` -> bytes (b"" at end of file) or None when nothing arrived in time."""
    if not _WINDOWS:
        import select

        def from_select(seconds):
            if not select.select([descriptor], [], [], seconds)[0]:
                return None
            return os.read(descriptor, 65536)
        return from_select
    import queue
    import threading
    chunks = queue.Queue()

    def reader():
        while True:
            try:
                chunk = os.read(descriptor, 65536)
            except (OSError, ValueError):
                chunk = b""
            chunks.put(chunk)
            if not chunk:
                return

    threading.Thread(target=reader, daemon=True).start()

    def from_queue(seconds):
        try:
            return chunks.get(timeout=seconds)
        except queue.Empty:
            return None
    return from_queue


def _read_descriptor_payload(descriptor, limit, deadline):
    """Reader behind _read_stdin: one chunk at a time, each waiting at most the time left until the total deadline."""
    end = time.monotonic() + deadline
    next_chunk = _chunk_source(descriptor)
    buffer = b""
    while True:
        remaining = end - time.monotonic()
        if remaining <= 0:
            return None
        chunk = next_chunk(remaining)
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
    user_parser = commands.add_parser("user", help="print how the user id resolves for a project root, as JSON")
    user_parser.add_argument("--root", required=True)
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
        elif parsed.command == "user":
            result = resolve_user(parsed.root, allow_git=False)
        else:
            result = {"scope": parsed.scope, "cleared": clear_default(parsed.root, parsed.scope)}
            try:
                if clear_sync(parsed.root, parsed.scope):
                    result["sync_cleared"] = True
            except (OSError, ValueError) as error:
                result["sync_error"] = " ".join(str(error).splitlines())[:300]
    except (OSError, ValueError) as error:
        print("error: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
