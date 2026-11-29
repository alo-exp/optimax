"""Optimax standing-default activation preferences and the read-only SessionStart hook.

A preference file holds only consent metadata (who set a default, on or off, at which
scope, under which activation policy version). It never holds scores, transitions or
session state and is not a learning store. Defaults are written only by
`performance.py on|off --scope project|user`; the `hook` command never writes anything,
never reads the ledger (it may check that a ledger file exists) and never enables a
session: it only emits fixed-template context that tells the model to run the normal
explicit `on` flow. Standard library only; this module imports no sibling scripts.

Precedence of defaults (an explicit session on/off, checked by the model through
`performance.py status`, outranks all of these): kill switch (`OPTIMAX_AUTOACTIVATE=0`)
> project preference > `OPTIMAX_DEFAULT` > user preference > unset. The first layer
that is set wins. A team file only ever yields `suggest: true`.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys

ACTIVATION_POLICY_VERSION = "activation-v1"

PROJECT_PREFS = "activation.local.json"
USER_PREFS = "activation.json"
TEAM_FILE = "team.json"
GITIGNORE_LINE = "activation*.json"

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")  # same rule as performance.py user IDs
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SET_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")
_SAFE_PATH = re.compile(r'[^\x00-\x1f\x7f"`$]{1,300}')
_RECORD_KEYS = frozenset(("schema", "user_id", "default", "scope", "policy_version", "set_at", "set_by"))
_SCOPES = ("project", "user")
_SOURCES = {"project": "auto:project", "env": "auto:env", "user": "auto:user"}
_MATCHERS = ("startup", "clear", "resume", "compact")
_KILL_VALUES = ("0", "false", "no", "off")
_PREF_LIMIT = 16384
_STDIN_LIMIT = 65536


# ---------------------------------------------------------------- small helpers

def _safe_id(value):
    return isinstance(value, str) and _SAFE_ID.fullmatch(value) is not None


def _read_small(path, limit):
    """Return (status, bytes): status is "ok", "missing" or "bad". Never blocks on a FIFO."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return "missing", b""
    except (OSError, ValueError):
        return "bad", b""
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return "bad", b""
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


def _read_json(path, limit=_PREF_LIMIT):
    """Return (status, value): "ok", "missing" or "bad"."""
    status, payload = _read_small(path, limit)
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


def _project_dir(root):
    return primary_root(root) / ".optimax"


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


def _check_record(data, scope):
    """Return (record|None, reason|None)."""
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
    if set(data) != _RECORD_KEYS:
        return None, "corrupt_pref"
    if not _safe_id(data["user_id"]):
        return None, "unsafe_user_id"
    if (not isinstance(data["default"], str) or data["default"] not in ("on", "off")
            or data["scope"] != scope or data["set_by"] != "explicit" or not _valid_set_at(data["set_at"])):
        return None, "corrupt_pref"
    return data, None


def _load_layer(path, scope, env_user, reasons):
    """Evaluate one preference layer; `default` is None when the layer is unset or ignored."""
    layer = dict(default=None, user_id=None, set_at=None, reconfirm=False)
    if path is None:
        return layer
    status, data = _read_json(path)
    if status == "missing":
        return layer
    if status == "bad":
        reasons.append("corrupt_pref")
        return layer
    record, reason = _check_record(data, scope)
    if reason:
        reasons.append(reason)
        layer["reconfirm"] = reason == "reconfirm_required"
        return layer
    if env_user is not None and record["user_id"] != env_user:
        reasons.append("user_mismatch")
        return layer
    layer.update(default=record["default"], user_id=record["user_id"], set_at=record["set_at"])
    return layer


def _team_suggest(project_dir, reasons):
    status, data = _read_json(project_dir / TEAM_FILE)
    if status == "missing":
        return False
    valid = (status == "ok" and isinstance(data, dict) and set(data) == {"schema", "suggest"}
             and type(data["schema"]) is int and data["schema"] == 1 and isinstance(data["suggest"], str)
             and data["suggest"] in ("on", "off"))
    if not valid:
        reasons.append("corrupt_team")
        return False
    return data["suggest"] == "on"


def resolve(root, env=None, home=None):
    """Resolve the standing default for `root`. Never raises for bad or missing state.

    Besides the contract keys, the result carries `set_at` (date of the winning saved
    default, else None) and `reconfirm_scopes` (scopes whose saved default is from an
    older activation policy).
    """
    env = os.environ if env is None else env
    reasons = []
    project_dir = _project_dir(root)

    kill = str(env.get("OPTIMAX_AUTOACTIVATE", "")).strip().lower() in _KILL_VALUES
    if kill:
        reasons.append("kill_switch")

    env_user = env.get("OPTIMAX_USER")
    if env_user in (None, ""):
        env_user = None
    elif not _safe_id(env_user):
        reasons.append("unsafe_user_id")
        env_user = None

    project = _load_layer(project_dir / PROJECT_PREFS, "project", env_user, reasons)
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

    default, source, set_at = "unset", None, None
    if not kill:
        if project["default"]:
            default, source, set_at = project["default"], _SOURCES["project"], project["set_at"]
        elif env_default:
            default, source = env_default, _SOURCES["env"]
        elif user["default"]:
            default, source, set_at = user["default"], _SOURCES["user"], user["set_at"]

    scopes = [name for name, layer in (("project", project), ("user", user)) if layer["reconfirm"]]
    unique = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)
    return dict(default=default, source=source,
                user_id=env_user or project["user_id"] or user["user_id"],
                policy_version=ACTIVATION_POLICY_VERSION,
                suggest=_team_suggest(project_dir, unique), reasons=unique,
                set_at=set_at, reconfirm_scopes=scopes)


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


def _ensure_gitignore(directory):
    path = directory / ".gitignore"
    if os.path.islink(path):
        return
    status, payload = _read_small(path, 65536)
    if status == "bad":
        return
    try:
        existing = payload.decode("utf-8")
    except UnicodeError:
        return
    if any(line.strip() == GITIGNORE_LINE for line in existing.splitlines()):
        return
    separator = "" if not existing or existing.endswith("\n") else "\n"
    _atomic_write(path, existing + separator + GITIGNORE_LINE + "\n", mode=0o644)


def _target(root, scope, env, home):
    if scope == "project":
        return _project_dir(root) / PROJECT_PREFS
    path, reason = _user_path(env, home)
    if path is None:
        raise ValueError("OPTIMAX_PREFS_PATH must be an absolute path" if reason
                         else "no home directory for user scope")
    return path


def write_default(root, scope, user_id, enabled, env=None, home=None, now=None):
    """Atomically write a standing default and return the record.

    Project scope writes under the primary checkout (`.optimax/activation.local.json`)
    and keeps `.optimax/.gitignore` ignoring `activation*.json`.
    """
    env = os.environ if env is None else env
    _check_scope(scope)
    if not _safe_id(user_id):
        raise ValueError("user must be an explicit safe user ID (letters, digits, _, ., -)")
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    if scope == "project" and not primary_root(root).is_dir():
        raise ValueError("root must be an existing project directory")
    path = _target(root, scope, env, home)
    record = {"schema": 1, "user_id": user_id, "default": "on" if enabled else "off", "scope": scope,
              "policy_version": ACTIVATION_POLICY_VERSION, "set_at": _timestamp(now), "set_by": "explicit"}
    if scope == "project":
        path.parent.mkdir(parents=True, exist_ok=True)
        _ensure_gitignore(path.parent)
    _atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n", mode=0o600)
    return record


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

def _usable_dir(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value or not os.path.isabs(value):
        return None
    try:
        path = Path(value)
        return path if path.is_dir() else None
    except (OSError, ValueError):
        return None


def _display(value, placeholder):
    text = str(value)
    return text if _SAFE_PATH.fullmatch(text) else placeholder


def _hook_text(data, env, home):
    matcher = data.get("source")
    startup = matcher in ("startup", "clear")
    base = _usable_dir(env.get("CLAUDE_PROJECT_DIR")) or _usable_dir(data.get("cwd"))
    if base is None:
        return None
    root = primary_root(base)
    state = resolve(root, env=env, home=home)
    user = state["user_id"]
    session = data.get("session_id")
    session = session if isinstance(session, str) and _SESSION_ID.fullmatch(session) else "<session>"
    scripts = _display(Path(__file__).resolve().parent / "performance.py", "<skill scripts dir>/performance.py")
    status = 'python3 -I "{}" --root "{}" --user {} --session {} status'.format(
        scripts, _display(root, "<project-root>"), user or "<user>", session)
    ledger = bool(user) and os.path.isfile(os.path.join(str(root), "model-perf", user + "-model-perf.csv"))
    default_on = state["default"] == "on"
    lead = "" if user else ("First establish the actual stable user id per Optimax policy (do not guess it or "
                            "scan model-perf/) and use it for --user. ")
    parts = []
    if startup:
        if default_on:
            origin = state["source"] + (", set " + state["set_at"][:10] if state["set_at"] else "")
            parts.append(
                "Optimax: a standing default is ON ({}). It is saved user consent, not an active session. {}"
                "Load the Optimax skill instructions first (Claude: the `optimax:optimax` skill; Codex: `$optimax`). "
                "Check the session with `{}`. If session_state is unset, run the explicit activation flow: do the fresh "
                "instruction audit and Orchestrator recommendation, tell the user this activation comes from the {} "
                "default, then run that same command with `status` replaced by `on --source {}`. If session_state "
                "is off, do nothing. The user can stop the default with `off --scope project` or `off --scope user`."
                .format(origin, lead, status, state["source"], state["source"]))
        if state["reconfirm_scopes"]:
            parts.append(
                "Optimax: a saved default is from an older activation policy and no longer applies. Do not activate "
                "Optimax. To use a standing default the user must run {} again.".format(
                    " or ".join("`/optimax:optimax on --scope {}`".format(scope)
                                for scope in state["reconfirm_scopes"])))
        if not parts and state["suggest"] and state["default"] == "unset" and "kill_switch" not in state["reasons"]:
            parts.append("Optimax: this project suggests a standing default. Optimax stays off unless the user "
                         "chooses; they may run `/optimax:optimax on --scope project`.")
    elif default_on or ledger:
        parts.append(
            "Optimax context check after {}: {}run `{}`. If session_state is on, re-apply the enabled-session "
            "execution contract: substantive work goes to bounded Executors, Advisor consultation is not "
            "execution, and give a visible checkpoint before each substantive phase. If session_state is off or "
            "unset, do nothing and do not activate. This is a reminder, not enforcement.".format(
                matcher if matcher in _MATCHERS else "resume or compact", lead, status))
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


def _read_stdin(limit=_STDIN_LIMIT, idle=0.5):
    """Bounded, non-hanging read of the hook payload. Returns parsed JSON or None."""
    try:
        descriptor = sys.stdin.fileno()
    except (AttributeError, ValueError, OSError):
        return None
    chunks, total = [], 0
    try:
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
    except (OSError, ValueError, ImportError):
        return None
    if total > limit:
        return None
    try:
        return json.loads(b"".join(chunks))
    except (ValueError, RecursionError):
        return None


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
    except (OSError, ValueError) as error:
        print("error: " + " ".join(str(error).splitlines()), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
