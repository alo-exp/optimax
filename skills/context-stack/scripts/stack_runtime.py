"""Optimax-owned manifest runtime for the context stack.

Pure standard library (Python >= 3.9).  The manifest is a user-global JSON file,
``$OPTIMAX_STACK_HOME/manifest.json`` (default ``~/.optimax/stack/manifest.json`` on every OS), that records
one resolved executable per active tool (``ACTIVE_TOOLS``: Graphify, agentmemory, LeanCTX).  Its schema is
``optimax-context-stack/v1``.  Consent, receipts and backups live beside it in the same directory.

Context Mode and RTK (``RETIRED_TOOLS``) are no longer managed.  When a manifest from Optimax 0.5 to 0.7.2
(``five-tool-stack/v1``) is found, it is read, never modified, and its active entries are carried into the
new manifest; its Context Mode and RTK entries are kept under the informational ``retired`` key.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

try:
    from .stack_write import atomic_write, backup_file, contained_path, open_append, replace_contained
except ImportError:  # scripts/ is on sys.path
    from stack_write import atomic_write, backup_file, contained_path, open_append, replace_contained

try:  # POSIX advisory locking; Windows uses msvcrt below
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore
try:
    import msvcrt
except ImportError:  # pragma: no cover
    msvcrt = None  # type: ignore

MANIFEST_SCHEMA = "optimax-context-stack/v1"
LEGACY_MANIFEST_SCHEMA = "five-tool-stack/v1"
MANIFEST_FILENAME = "manifest.json"

# The tools Optimax installs, wires, updates, verifies and records in the manifest.
ACTIVE_TOOLS = ("graphify", "agentmemory", "leanctx")
MANIFEST_TOOLS = ACTIVE_TOOLS
TOOLS = ACTIVE_TOOLS  # historical name: the manifest's tools
# No longer managed: `stack.py retire` unwires them; a legacy manifest's entries survive under `retired`.
RETIRED_TOOLS = ("context_mode", "rtk")
MCP_TOOLS = ("graphify", "agentmemory", "context_mode", "leanctx")
MCP_NAMES = {"graphify": "graphify", "agentmemory": "agentmemory", "context_mode": "context-mode",
             "leanctx": "leanctx"}

TOOL_DEFINITIONS = {
    "graphify": {"package": "graphify", "executable": "graphify-mcp", "args": ["--transport", "stdio"],
                 "env": {}, "transport": "stdio", "capabilities": ["structural-context", "mcp"]},
    "agentmemory": {"package": "agentmemory", "executable": "agentmemory", "args": ["mcp"],
                    "env": {"AGENTMEMORY_URL": "http://localhost:3111"}, "transport": "stdio",
                    "capabilities": ["durable-memory", "mcp"]},
    "context_mode": {"package": "context-mode", "executable": "context-mode", "args": [], "env": {},
                     "transport": "stdio", "capabilities": ["context-routing", "compression", "mcp"]},
    "leanctx": {"package": "lean-ctx", "executable": "lean-ctx", "args": ["mcp"], "env": {},
                "transport": "stdio", "capabilities": ["context-routing", "compression", "mcp"]},
    "rtk": {"package": "rtk", "executable": "rtk", "args": [], "env": {}, "transport": "shell-rewrite",
            "capabilities": ["shell-rewrite"]},
}  # type: Dict[str, Dict[str, Any]]

HOST_PROJECTIONS = {
    "claude": {"kind": "mcp", "config": "user", "native_context_mode": False},
    "codex": {"kind": "mcp", "config": "user", "native_context_mode": False},
    "opencode": {"kind": "mcp-or-plugin", "config": "user", "native_context_mode": True},
    "pi": {"kind": "extension", "config": "agent", "native_context_mode": True},
}  # type: Dict[str, Dict[str, Any]]

COORDINATION_RULES = {
    "one_global_instance_per_tool": True,
    "aliases_are_compatibility_only": True,
}  # type: Dict[str, Any]

# Package entrypoints that legitimately differ from the bare executable name.
_ENTRYPOINT_ALIASES = {"agentmemory": {"cli"}, "context_mode": {"cli.bundle"}}
_LAUNCHER_SUFFIXES = (".exe", ".cmd", ".ps1", ".bat", ".mjs")
_HOST_SCOPED_PARTS = {".claude", ".codex", ".pi"}
# Never written: the abandoned prototype manifest directory (read-only migration input); the legacy manifest
# directory is added dynamically in _check_not_forbidden.
_FORBIDDEN_DIRS = ((".local", "state", "optimax", "toolstack"),)

# Context Mode 2.x serves MCP through `context-mode server --agent <id>`; 1.x took no arguments.
CONTEXT_MODE_AGENT_IDS = {"claude": "claude-code", "codex": "codex"}


class ManifestConflict(RuntimeError):
    """The manifest changed on disk after it was read (compare-and-swap failed)."""


class ForbiddenPath(RuntimeError):
    """A write was aimed at a location Optimax must never modify."""


# ---------------------------------------------------------------- helpers

def _environ(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def same_path(first: Any, second: Any) -> bool:
    """True when two paths name the same directory or file (same rule as ``same_path`` in the Optimax activation script).

    Equal text is the same path. When both exist the answer is file identity, so a case-respelled path on a
    case-insensitive volume is the same path while two directories on a case-sensitive volume are two. When either is
    missing the paths are compared after ``normpath`` and ``normcase``. Never raises. (A copy: these scripts do not
    import the Optimax skill's scripts.)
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
            return False
        return os.path.normcase(os.path.normpath(first)) == os.path.normcase(os.path.normpath(second))
    except (OSError, ValueError, TypeError):
        return False


def path_key(directory: Any) -> Tuple[Any, ...]:
    """A hashable dedupe key: two paths with the same key are ``same_path``."""
    try:
        info = os.stat(directory)
        return ("id", info.st_dev, info.st_ino)
    except (OSError, ValueError, TypeError):
        try:
            return ("text", os.path.normcase(os.path.normpath(os.fspath(directory))))
        except (TypeError, ValueError):
            return ("raw", repr(directory))


def _under(parts: Tuple[str, ...], prefix: Tuple[str, ...], base_len: int) -> bool:
    """True when ``parts`` starts with ``prefix``; the first ``base_len`` parts (a real directory) compare by identity."""
    if len(parts) < len(prefix):
        return False
    if base_len and not same_path(os.path.join(*parts[:base_len]), os.path.join(*prefix[:base_len])):
        return False
    return [os.path.normcase(p) for p in parts[base_len:len(prefix)]] == [os.path.normcase(p) for p in prefix[base_len:]]


def _home(home: Optional[Any]) -> Path:
    return Path(home).expanduser() if home is not None else Path.home()


def _value(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    return value.strip() if isinstance(value, str) else ""


def _is_windows(platform_name: Optional[str]) -> bool:
    return (platform_name or sys.platform).lower().startswith(("win", "msys", "cygwin"))


# ---------------------------------------------------------------- paths

def state_dir(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Path:
    """The one resolver for ``$OPTIMAX_STACK_HOME`` (stripped, ``~`` expanded); every module goes through it."""
    override = _value(_environ(env), "OPTIMAX_STACK_HOME")
    return Path(override).expanduser() if override else _home(home) / ".optimax" / "stack"


def manifest_dir(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                 platform_name: Optional[str] = None) -> Path:
    """The manifest directory is the state directory on every OS (``platform_name`` is accepted and ignored)."""
    return state_dir(env, home)


def manifest_path(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                  platform_name: Optional[str] = None) -> Path:
    return manifest_dir(env, home, platform_name) / MANIFEST_FILENAME


# --- Optimax 0.5 to 0.7.2 manifest; read-only migration input; remove in 1.0 -----------------------------------
def legacy_manifest_dir(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                        platform_name: Optional[str] = None) -> Path:
    environ = _environ(env)
    override = _value(environ, "FIVE_TOOL_STACK_HOME")
    if override:
        return Path(override).expanduser()
    base = _home(home)
    if _is_windows(platform_name):
        root = _value(environ, "LOCALAPPDATA") or _value(environ, "APPDATA") or str(base / "AppData" / "Local")
        return Path(root) / "five-tool-stack"
    for variable in ("XDG_STATE_HOME", "XDG_DATA_HOME"):
        root = _value(environ, variable)
        if root:
            return Path(root).expanduser() / "five-tool-stack"
    return base / ".local" / "state" / "five-tool-stack"


def legacy_manifest_path(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                         platform_name: Optional[str] = None) -> Path:
    return legacy_manifest_dir(env, home, platform_name) / MANIFEST_FILENAME
# --- end legacy block ------------------------------------------------------------------------------------------


def prototype_manifest_path(home: Optional[Any] = None) -> Path:
    """Manifest written by an abandoned Optimax prototype: read-only migration input, never written."""
    return _home(home) / ".local" / "state" / "optimax" / "toolstack" / "manifest.json"


def consent_path(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Path:
    return state_dir(env, home) / "consent.json"


def receipts_path(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Path:
    return state_dir(env, home) / "receipts.json"


def backups_dir(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Path:
    return state_dir(env, home) / "backups"


BACKUPS_KEEP = 20   # newest backup folders kept per kind (host-file backups; -pre-install snapshots)
CORRUPT_KEEP = 5    # newest consent.json.corrupt-* and receipts.json.corrupt-* copies kept (each)
_BACKUP_STAMP = re.compile(r"^\d{8}T\d{6}(?:\d{6})?Z(?:-pre-install)?$")


def _remove(path: Path) -> None:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        else:
            shutil.rmtree(str(path), ignore_errors=True)
    except OSError:
        pass


def prune_backups(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                  keep: int = BACKUPS_KEEP, keep_corrupt: int = CORRUPT_KEEP) -> List[str]:
    """Delete the oldest backup folders and corrupt consent and receipts copies beyond the bounds; returns what was removed.

    Only folders named like Optimax's own stamps are touched, host-file backups and ``-pre-install`` snapshots
    each keep their newest ``keep``.  Never raises."""
    removed = []  # type: List[str]
    try:
        boundary = state_write_root(env, home)
        root = contained_path(backups_dir(env, home), boundary)
        entries = sorted(p for p in root.iterdir() if _BACKUP_STAMP.match(p.name)) if root.is_dir() else []
        groups = ([p for p in entries if not p.name.endswith("-pre-install")],
                  [p for p in entries if p.name.endswith("-pre-install")])
        stale = [p for group in groups for p in group[:max(len(group) - keep, 0)]]
        state = contained_path(state_dir(env, home), boundary)
        for prefix in ("consent.json.corrupt-", "receipts.json.corrupt-"):
            copies = sorted(p for p in state.iterdir() if p.name.startswith(prefix)) if state.is_dir() else []
            stale += copies[:max(len(copies) - keep_corrupt, 0)]
    except OSError:
        return removed
    for path in stale:
        try:
            _remove(contained_path(path, boundary, follow_leaf=False))
        except OSError:
            continue
        removed.append(str(path))
    return removed


def _check_not_forbidden(path: Path, home: Optional[Any], env: Optional[Mapping[str, str]]) -> None:
    candidates = [os.path.abspath(str(path)), os.path.realpath(str(path))]
    root = _home(home)
    legacy_dir = legacy_manifest_dir(env, home)
    for target in candidates:
        parts = Path(target).parts
        for base in (Path(os.path.abspath(str(root))).parts, Path(os.path.realpath(str(root))).parts):
            for tail in _FORBIDDEN_DIRS:
                prefix = base + tail
                if _under(parts, prefix, len(base)):
                    raise ForbiddenPath("refusing to write under {}".format(os.sep.join(tail)))
        for forbidden in (Path(os.path.abspath(str(legacy_dir))), Path(os.path.realpath(str(legacy_dir)))):
            if _under(parts, forbidden.parts, len(forbidden.parts)):
                raise ForbiddenPath("refusing to write under the legacy manifest directory {}".format(forbidden))


# ---------------------------------------------------------------- reading

def _read_json(path: Path) -> Dict[str, Any]:
    try:
        try:
            from . import stack_toml
        except ImportError:
            import stack_toml
        value = json.loads(stack_toml.read_utf8(Path(path)))
    except (OSError, ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def load(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
         path: Optional[Any] = None) -> Dict[str, Any]:
    """Return the current manifest, or ``{}`` when absent or malformed."""
    return _read_json(Path(path) if path else manifest_path(env, home))


def load_with_source(env: Optional[Mapping[str, str]] = None,
                     home: Optional[Any] = None) -> Tuple[Dict[str, Any], str]:
    """Read-only: ``(payload, source)`` with source ``"current"``, ``"legacy"`` or ``"none"``.

    The current manifest wins when it exists and parses; otherwise a legacy ``five-tool-stack/v1`` manifest
    is returned unchanged; otherwise ``({}, "none")``.  Nothing is written."""
    current = _read_json(manifest_path(env, home))
    if current:
        return current, "current"
    legacy = _read_json(legacy_manifest_path(env, home))
    if legacy.get("schema") == LEGACY_MANIFEST_SCHEMA:
        return legacy, "legacy"
    return {}, "none"


def manifest_hash(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                  path: Optional[Any] = None) -> Optional[str]:
    """SHA-256 of the manifest bytes (the compare-and-swap token); None when absent."""
    target = Path(path) if path else manifest_path(env, home)
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError:
        return None


# ---------------------------------------------------------------- command selection

def _host_scoped(value: str) -> bool:
    normalized = value.replace("\\", "/").lower()
    if {part.lower() for part in Path(normalized).parts} & _HOST_SCOPED_PARTS:
        return True
    return "/.config/opencode" in normalized


def _entrypoint_name(value: str) -> str:
    name = Path(value.replace("\\", "/")).name.lower()
    for suffix in _LAUNCHER_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _is_global_entrypoint(tool: str, value: str) -> bool:
    definition = TOOL_DEFINITIONS.get(tool)
    if not definition or not value or _host_scoped(value):
        return False
    name = _entrypoint_name(value)
    return name == definition["executable"].lower() or name in _ENTRYPOINT_ALIASES.get(tool, set())


def _has_separator(value: str) -> bool:
    return os.sep in value or bool(os.altsep and os.altsep in value)


def _windows_host() -> bool:
    return os.name == "nt"


def _find_in_directory(name: str, directory: str) -> Optional[str]:
    """``name`` inside ``directory`` only.  On Windows ``shutil.which`` also searches the current directory first and
    then returns a relative path, so the lookup there walks ``PATHEXT`` itself and never looks at the cwd."""
    if not _windows_host():
        return shutil.which(name, path=directory)
    extensions = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    names = [name] if any(name.lower().endswith(e.lower()) for e in extensions) else []
    names += [name + e for e in extensions]
    names += [name + e.lower() for e in extensions if e.lower() != e]  # file systems that compare case
    for candidate in names:
        full = os.path.join(directory, candidate)
        if os.path.isfile(full) and os.access(full, os.X_OK):
            return full
    return None


def find_on_path(name: str, path: Optional[str]) -> Optional[str]:
    """Absolute path of the bare executable ``name`` found through the ``PATH`` string ``path``; else None.

    Only absolute ``PATH`` entries count: an empty or relative entry (``:``, ``.``) would mean the current
    directory, which never supplies a tool.  ``name`` must be a bare name."""
    if not name or _has_separator(name) or not path:
        return None
    for directory in path.split(os.pathsep):
        directory = directory.strip().strip('"')
        if not directory or not os.path.isabs(directory):
            continue
        found = _find_in_directory(name, directory)
        if found and os.path.isabs(found):
            return found
    return None


def _which(name: str, env: Optional[Mapping[str, str]]) -> Optional[str]:
    return find_on_path(name, (os.environ if env is None else env).get("PATH", ""))


def is_launchable(value: Any) -> bool:
    """A command Optimax may record or launch: a bare name (found through ``PATH``) or an absolute path."""
    return (isinstance(value, str) and bool(value) and
            (not _has_separator(value) or os.path.isabs(value)))


def resolve_executable(value: Optional[str], env: Optional[Mapping[str, str]]) -> Optional[str]:
    """Absolute path of an executable given an absolute path or a bare name; None when unresolvable.

    A bare name resolves through ``PATH`` only (never the current directory); a relative path with a separator
    never resolves."""
    if not value:
        return None
    if not _has_separator(value) and not value.startswith("~"):
        return _which(value, env)
    candidate = Path(value).expanduser()
    if candidate.is_absolute() and candidate.is_file() and os.access(str(candidate), os.X_OK):
        return str(candidate)
    return None


def _stable_path(path: Path, env: Optional[Mapping[str, str]]) -> str:
    """Absolute path that survives upgrades: resolve symlinks, but keep a stable
    ``bin`` link instead of a versioned Homebrew keg."""
    real = path.resolve()
    if "Cellar" not in real.parts:
        return str(real)
    if "Cellar" not in path.absolute().parts:
        return str(path.absolute())
    linked = _which(real.name, env)
    if linked and Path(linked).resolve() == real:
        return linked
    return str(real)


def _resolve(value: str, env: Optional[Mapping[str, str]]) -> Optional[str]:
    found = resolve_executable(value, env)
    return _stable_path(Path(found), env) if found else None


def _prior_entry(existing: Mapping[str, Any], tool: str) -> Dict[str, Any]:
    tools = existing.get("tools")
    value = tools.get(tool) if isinstance(tools, dict) else None
    return dict(value) if isinstance(value, dict) else {}


# --- Optimax 0.5 to 0.7.2 command override name; remove in 1.0 ---------------------------------------------------
def _legacy_command_override(tool: str, env: Optional[Mapping[str, str]]) -> str:
    return _value(_environ(env), "FIVE_TOOL_{}_COMMAND".format(tool.upper()))
# --- end legacy block ---------------------------------------------------------------------------------------------


def command_override_name(tool: str) -> str:
    return "OPTIMAX_{}_COMMAND".format(tool.upper())


def command_override(tool: str, env: Optional[Mapping[str, str]]) -> str:
    """Per-tool command override: ``OPTIMAX_<TOOL>_COMMAND``, then the legacy name as a fallback."""
    return _value(_environ(env), command_override_name(tool)) or _legacy_command_override(tool, env)


def override_problem(tool: str, command: Any, env: Optional[Mapping[str, str]]) -> str:
    """Why the command override for ``tool`` was not used (empty when none is set or it is in use).

    ``command`` is the command the manifest records for the tool."""
    override = command_override(tool, env)
    if not override:
        return ""
    resolved = _resolve(override, env)
    if command in (override, resolved):
        return ""
    name = command_override_name(tool)
    if not _value(_environ(env), name):
        name = "FIVE_TOOL_{}_COMMAND".format(tool.upper())
    executable = TOOL_DEFINITIONS[tool]["executable"]
    if not resolved:
        return "{} is set to {} but that program cannot be found, so it was ignored".format(name, override)
    if not _is_global_entrypoint(tool, resolved):
        return ("{} is set to {} but its file name is not {} (a global entry point), so it was ignored"
                .format(name, override, executable))
    return "{} is set to {} but the manifest records {}; run a stack command that writes the manifest to apply it" \
        .format(name, override, command)


def _select_command(tool: str, prior: Mapping[str, Any], env: Optional[Mapping[str, str]],
                    reselect: bool) -> str:
    executable = TOOL_DEFINITIONS[tool]["executable"]
    recorded = prior.get("command") if isinstance(prior.get("command"), str) else ""
    override = command_override(tool, env)
    # An explicit override always comes first; otherwise an existing, still-resolvable global entrypoint wins
    # unless the caller asks to reselect.
    order = [override, executable, recorded] if reselect else [override, recorded, executable]
    for candidate in order:
        resolved = _resolve(candidate, env)
        if resolved and _is_global_entrypoint(tool, resolved):
            return resolved
    for candidate in (override, recorded):  # not installed yet: keep a plausible recorded name
        if candidate and is_launchable(candidate) and _is_global_entrypoint(tool, candidate):
            return candidate
    return executable


def _normalise_tool(tool: str, existing: Mapping[str, Any], env: Optional[Mapping[str, str]],
                    versions: Mapping[str, Any], reselect: bool) -> Dict[str, Any]:
    definition = TOOL_DEFINITIONS[tool]
    prior = _prior_entry(existing, tool)
    identity_prior = prior.get("identity")
    package = identity_prior.get("package") if isinstance(identity_prior, dict) else None
    item = {
        "identity": {"name": tool, "package": str(package if package else definition["package"]),
                     "executable": definition["executable"]},
        "command": _select_command(tool, prior, env, reselect),
        "args": list(definition["args"]),
        "env": dict(definition["env"]),
        "transport": definition["transport"],
        "version": versions.get(tool, prior.get("version")),
        "capabilities": list(definition["capabilities"]),
    }  # type: Dict[str, Any]
    if isinstance(prior.get("env"), dict):  # union; recorded values win
        item["env"].update({str(k): str(v) for k, v in prior["env"].items()})
    return item


def _migration_source(env: Optional[Mapping[str, str]], home: Optional[Any],
                      platform_name: Optional[str]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """First usable migration input: the legacy manifest, then the abandoned prototype manifest."""
    legacy_path = legacy_manifest_path(env, home, platform_name)
    legacy = _read_json(legacy_path)
    if legacy.get("schema") == LEGACY_MANIFEST_SCHEMA and isinstance(legacy.get("tools"), dict):
        return legacy, {"from_schema": LEGACY_MANIFEST_SCHEMA, "from_path": str(legacy_path), "completed": True}
    proto_path = prototype_manifest_path(home)
    proto = _read_json(proto_path)
    if isinstance(proto.get("tools"), dict):
        return proto, {"from_schema": str(proto.get("schema") or "optimax-toolstack-prototype"),
                       "from_path": str(proto_path), "completed": True}
    return {}, None


def plan_manifest(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                  reselect: bool = False, versions: Optional[Mapping[str, Any]] = None,
                  platform_name: Optional[str] = None) -> Tuple[Dict[str, Any], bool]:
    """Compute the canonical manifest without writing.  Returns ``(payload, changed)``.

    With no current manifest, the plan is seeded in memory from a legacy (then prototype) manifest: active tool
    entries are carried over, Context Mode and RTK entries go under ``retired`` and a ``migration`` marker is
    set.  A current manifest always wins; an unusable legacy one is ignored."""
    path = manifest_path(env, home, platform_name)
    existing = _read_json(path)
    migration = None  # type: Optional[Dict[str, Any]]
    retired = {}  # type: Dict[str, Any]
    if existing:
        if isinstance(existing.get("retired"), dict):
            retired = dict(existing["retired"])
        if isinstance(existing.get("migration"), dict):
            migration = dict(existing["migration"])
    else:
        existing, migration = _migration_source(env, home, platform_name)
        old_tools = existing.get("tools") if isinstance(existing.get("tools"), dict) else {}
        retired = {tool: json.loads(json.dumps(old_tools[tool])) for tool in RETIRED_TOOLS
                   if isinstance(old_tools.get(tool), dict)}
    versions = versions or {}
    payload = {
        "schema": MANIFEST_SCHEMA,
        "scope": "user-global",
        "profile": "context_stack",
        "tools": {tool: _normalise_tool(tool, existing, env, versions, reselect) for tool in ACTIVE_TOOLS},
        "hosts": {host: dict(spec) for host, spec in HOST_PROJECTIONS.items()},
        "coordination": json.loads(json.dumps(COORDINATION_RULES)),
    }  # type: Dict[str, Any]
    if retired:
        payload["retired"] = retired
    if migration:
        payload["migration"] = migration
    return payload, (existing != payload or not path.is_file())


# ---------------------------------------------------------------- validation

def validate(payload: Mapping[str, Any], require_commands: bool = False,
             env: Optional[Mapping[str, str]] = None,
             platform_name: Optional[str] = None,
             required_tools: Optional[Any] = None) -> Dict[str, Any]:
    """Structured diagnostics: ``{valid, errors, warnings}`` (plus platform/tools counts).

    ``required_tools`` limits which tools' commands must resolve when ``require_commands`` is set; an unresolvable
    command of any other tool is only a warning.  ``retired`` entries are never validated."""
    errors = []  # type: List[str]
    warnings = []  # type: List[str]
    if not isinstance(payload, dict):
        return {"valid": False, "errors": ["manifest must be an object"], "warnings": warnings,
                "platform": platform_name or sys.platform, "tools": 0}
    if payload.get("schema") != MANIFEST_SCHEMA:
        errors.append("schema must be {}".format(MANIFEST_SCHEMA))
    if payload.get("scope") != "user-global":
        errors.append("scope must be user-global")
    tools = payload.get("tools")
    if not isinstance(tools, dict):
        errors.append("tools must be an object")
        tools = {}
    for tool in ACTIVE_TOOLS:
        definition = TOOL_DEFINITIONS[tool]
        value = tools.get(tool)
        if not isinstance(value, dict):
            errors.append("missing tool: {}".format(tool))
            continue
        command = value.get("command")
        if not isinstance(command, str) or not command:
            errors.append("{} command is missing".format(tool))
        elif not is_launchable(command):
            errors.append("{} command must be a bare name or an absolute path: {}".format(tool, command))
        elif not _is_global_entrypoint(tool, command):
            errors.append("{} command is not a global entrypoint: {}".format(tool, command))
        elif not _resolve(command, env):
            needed = require_commands and (required_tools is None or tool in required_tools)
            (errors if needed else warnings).append("{} command is unavailable: {}".format(tool, command))
        if isinstance(command, str) and command:
            problem = override_problem(tool, command, env)
            if problem:
                warnings.append(problem)
        if value.get("transport") != definition["transport"]:
            errors.append("{} transport is incorrect".format(tool))
        if not isinstance(value.get("args"), list):
            errors.append("{} args are missing".format(tool))
        if not isinstance(value.get("env"), dict):
            errors.append("{} env is missing".format(tool))
        identity = value.get("identity")
        if not isinstance(identity, dict):
            errors.append("{} identity is missing".format(tool))
        elif identity.get("name") != tool or not identity.get("package"):
            errors.append("{} identity is malformed".format(tool))
        if not isinstance(value.get("capabilities"), list):
            errors.append("{} capabilities are missing".format(tool))
    hosts = payload.get("hosts")
    if not isinstance(hosts, dict):
        errors.append("hosts are missing")
    else:
        for host in HOST_PROJECTIONS:
            if not isinstance(hosts.get(host), dict):
                errors.append("missing host projection: {}".format(host))
    rules = payload.get("coordination")
    if not isinstance(rules, dict):
        errors.append("coordination rules are missing")
    else:
        if rules.get("one_global_instance_per_tool") is not True:
            errors.append("one-global-instance rule is missing")
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "platform": platform_name or sys.platform, "tools": len(tools)}


# ---------------------------------------------------------------- writing

def state_write_root(env=None, home=None):
    """An explicit state directory is authorized; the default must stay in HOME."""
    return state_dir(env, home) if _value(_environ(env), "OPTIMAX_STACK_HOME") else _home(home)


def _encode(payload: Mapping[str, Any]) -> str:
    persisted = {key: value for key, value in payload.items() if not str(key).startswith("_")}
    return json.dumps(persisted, indent=2, ensure_ascii=False) + "\n"


def write_manifest(payload: Mapping[str, Any], expected_hash: Optional[str],
                   env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                   path: Optional[Any] = None) -> Path:
    """Atomically write ``payload`` if the file still hashes to ``expected_hash``.

    ``expected_hash`` is what :func:`manifest_hash` returned when the manifest was
    read (``None`` for "must not exist").  Raises :class:`ManifestConflict` on a
    mismatch, :class:`ForbiddenPath` for the legacy and prototype locations and ``ValueError``
    for an invalid payload.  File mode 0600, directory mode 0700.
    """
    target = Path(path) if path else manifest_path(env, home)
    _check_not_forbidden(target, home, env)
    verdict = validate({k: v for k, v in payload.items() if not str(k).startswith("_")})
    if not verdict["valid"]:
        raise ValueError("invalid manifest: " + "; ".join(verdict["errors"]))
    root = target.parent if path else state_write_root(env, home)
    resolved = contained_path(target, root)
    lock_handle = None
    windows_locked = False
    try:
        if fcntl is None and msvcrt is None:
            raise OSError("manifest locking is unavailable")
        lock_path = contained_path(target.parent / ".manifest.lock", root)
        lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_handle = open_append(lock_path, root=root)
        if fcntl is not None:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
        else:
            lock_handle.seek(0)
            msvcrt.locking(lock_handle.fileno(), msvcrt.LK_LOCK, 1)
            windows_locked = True
        if manifest_hash(path=target) != expected_hash:
            raise ManifestConflict("manifest changed since it was read: {}".format(target))
        atomic_write(resolved, _encode(payload), root=root, private_dir=True,
                     check_target=lambda destination: _check_not_forbidden(destination, home, env))
    finally:
        if lock_handle is not None:
            try:
                if windows_locked:
                    lock_handle.seek(0)
                    msvcrt.locking(lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                lock_handle.close()
    return target


def ensure_manifest(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
                    reselect: bool = False, versions: Optional[Mapping[str, Any]] = None,
                    dry_run: bool = False) -> Dict[str, Any]:
    """Plan, then write when changed (compare-and-swap on the hash read first)."""
    token = manifest_hash(env, home)
    payload, changed = plan_manifest(env, home, reselect, versions)
    if changed and not dry_run:
        write_manifest(payload, token, env, home)
    return {"payload": payload, "changed": changed, "path": str(manifest_path(env, home)),
            "validation": validate(payload, env=env)}


# ---------------------------------------------------------------- projection

def _tool_entry(payload: Mapping[str, Any], tool: str) -> Optional[Dict[str, Any]]:
    """The recorded entry for ``tool``: ``tools``, then ``retired``; None when neither has a usable one."""
    for key in ("tools", "retired"):
        group = payload.get(key)
        value = group.get(tool) if isinstance(group, dict) else None
        if isinstance(value, dict) and is_launchable(value.get("command")):
            return value
    return None


def launch_spec(payload: Mapping[str, Any], tool: str) -> Dict[str, Any]:
    """Launch data for ``tool``.  A tool absent from ``tools`` falls back to ``retired``, then to the built-in
    definition (bare executable name); only a tool Optimax does not know raises ``KeyError``."""
    value = _tool_entry(payload, tool)
    if value is None:
        definition = TOOL_DEFINITIONS.get(tool)
        if definition is None:
            raise KeyError("unknown tool: {}".format(tool))
        value = {"command": definition["executable"], "args": definition["args"], "env": definition["env"],
                 "transport": definition["transport"],
                 "identity": {"name": tool, "package": definition["package"],
                              "executable": definition["executable"]},
                 "capabilities": definition["capabilities"]}
    definition = TOOL_DEFINITIONS.get(tool) or {}
    args, env, identity, capabilities = (value.get("args", []), value.get("env"), value.get("identity", {}),
                                         value.get("capabilities", []))
    # a wrongly typed part never raises: it falls back to the built-in definition (or to nothing for an unknown tool)
    if not (isinstance(args, list) and all(isinstance(item, str) for item in args)):
        args = definition.get("args", [])
    if env is not None and not (isinstance(env, dict)
                                and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
        env = definition.get("env", {})
    if not isinstance(identity, dict):
        identity = {"name": tool, "package": definition["package"], "executable": definition["executable"]} \
            if definition else {}
    if not isinstance(capabilities, list):
        capabilities = definition.get("capabilities", [])
    return {"command": value["command"], "args": list(args),
            "env": dict(env) if isinstance(env, dict) else {}, "transport": value.get("transport"),
            "identity": dict(identity), "capabilities": list(capabilities)}


def mcp_entries(payload: Mapping[str, Any], host: Optional[str] = None,
                cm_major: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
    """MCP server map: ``{name: {command, args, env?}}``.

    Active tools are always projected (missing ones fall back to the built-in definition).  Context Mode is
    projected only when the manifest still records it under ``retired``; with ``host`` set, Context Mode 2.x
    (``cm_major`` None or >= 2) is projected as ``context-mode server --agent <host id>`` and 1.x takes no
    arguments.
    """
    entries = {}  # type: Dict[str, Dict[str, Any]]
    for tool in MCP_TOOLS:
        if tool not in ACTIVE_TOOLS and _tool_entry(payload, tool) is None:
            continue
        spec = launch_spec(payload, tool)
        args = list(spec["args"])
        if tool == "context_mode" and host in CONTEXT_MODE_AGENT_IDS and (cm_major is None or cm_major >= 2):
            args = ["server", "--agent", CONTEXT_MODE_AGENT_IDS[host]]
        entry = {"command": spec["command"], "args": args}  # type: Dict[str, Any]
        if spec["env"]:
            entry["env"] = dict(spec["env"])
        entries[MCP_NAMES[tool]] = entry
    return entries
