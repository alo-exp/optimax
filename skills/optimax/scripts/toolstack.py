#!/usr/bin/env python3
"""Optimax five-tool stack: context and memory management for Claude Code and Codex.

Optimax owns one routed stack of five open-source tools (adapted from Silver Bullet's
generic five-tool runtime):

* RTK            - shell output (the single shell-rewrite owner)
* LeanCTX        - reading, orienting in and editing code
* Context Mode   - search, data analysis and web content
* Graphify       - repository structure and relationships
* agentmemory    - durable cross-session memory

Each tool keeps its own installer and its own wiring. Optimax records one manifest of
stable launchers, renders the MCP entries for Claude and Codex from it, and enforces the
cross-tool invariants that no single vendor owns (one compressor per output, no duplicate
MCP registrations, no second shell rewriter). Tool updaters re-render their own hooks and
sometimes rewrite instruction files, so ``update`` snapshots the user's instruction files,
restores them afterwards, and re-applies the invariants.

Standard library only. ``doctor`` and ``hook`` never write; ``apply`` and ``update`` back up
every file they change and refuse files they cannot parse.
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

MANIFEST_SCHEMA = "optimax-toolstack/v1"
MANIFEST_FILENAME = "manifest.json"
AGENT_PLACEHOLDER = "{agent}"
HOST_AGENT = {"claude": "claude-code", "codex": "codex"}
HOSTS = ("claude", "codex")

# LeanCTX tools that overlap RTK (shell), Context Mode (search, execution, web) and
# agentmemory (memory). lean-ctx >= 3.11 honours only this env var and `disabled_tools`.
LEANCTX_OVERLAP_TOOLS = (
    "ctx_shell", "shell", "ctx_execute", "ctx_search", "ctx_index", "ctx_url_read",
    "ctx_knowledge", "ctx_memory",
)

TOOLS: Dict[str, Dict[str, Any]] = {
    "graphify": {
        "label": "Graphify", "package": "graphifyy", "executable": "graphify-mcp",
        "cli": "graphify", "args": ["--transport", "stdio"], "env": {}, "transport": "stdio",
        "mcp": "graphify", "route": "repository structure and relationships",
    },
    "agentmemory": {
        "label": "agentmemory", "package": "@agentmemory/agentmemory", "executable": "agentmemory",
        "cli": "agentmemory", "args": ["mcp"], "env": {"AGENTMEMORY_URL": "http://localhost:3111"},
        "transport": "stdio", "mcp": "agentmemory", "route": "durable cross-session memory",
    },
    "context_mode": {
        "label": "Context Mode", "package": "context-mode", "executable": "context-mode",
        "cli": "context-mode", "args": ["server", "--agent", AGENT_PLACEHOLDER], "env": {},
        "transport": "stdio", "mcp": "context-mode", "route": "search, analysis and web content",
    },
    "leanctx": {
        "label": "LeanCTX", "package": "lean-ctx", "executable": "lean-ctx", "cli": "lean-ctx",
        "args": ["mcp"], "env": {"LEAN_CTX_DISABLED_TOOLS": ",".join(LEANCTX_OVERLAP_TOOLS)},
        "transport": "stdio", "mcp": "leanctx", "route": "reading, orienting in and editing code",
    },
    "rtk": {
        "label": "RTK", "package": "rtk", "executable": "rtk", "cli": "rtk", "args": [], "env": {},
        "transport": "shell-rewrite", "mcp": None, "route": "shell commands and their output",
    },
}

# Package-internal entry points that a launcher may resolve to. They are accepted for
# validation only; the manifest always records the launcher on PATH.
ENTRYPOINT_ALIASES = {"agentmemory": {"cli"}, "context_mode": {"cli", "cli.bundle"}}

# Alternate MCP keys that would start a second process for the same tool.
MCP_ALIASES = {
    "leanctx": ("lean-ctx", "lean-ctx-standalone", "lctx"),
    "context_mode": ("user-context-mode", "context_mode"),
    "graphify": ("graphify-mcp",),
    "agentmemory": ("agent-memory",),
}

COORDINATION = {
    "one_instance_per_tool": True,
    "shell_rewrite_owner": "rtk",
    "context_mode_claude_plugin": "disabled (MCP only; its hooks would double-own Bash and reads)",
    "leanctx_overlap_tools_disabled": list(LEANCTX_OVERLAP_TOOLS),
    "leanctx_excluded_commands": ["rtk"],
}

# Hooks that add a second shell rewriter or override routing. Claude: lean-ctx rewrites Bash
# and its observer injects ctx_shell policy. Codex: lean-ctx's hooks deny native Bash, so RTK
# never runs.
CLAUDE_FORBIDDEN_HOOKS = (
    re.compile(r"\blean-?ctx\b.*\bhook\s+(rewrite|observe)\b"),
    # Context Mode 1.x plugin-cache healer; 2.x flags it as obsolete and Optimax runs CM as MCP only.
    re.compile(r"context-mode-cache-heal\.mjs"),
)
CODEX_FORBIDDEN_HOOKS = (
    re.compile(r"\blean-?ctx\b.*\bhook\s+(codex-pretooluse|codex-session-start|observe|rewrite)\b"),
)
RTK_CLAUDE_HOOK = "rtk hook claude"
VENDOR_PLUGIN_REASON = {
    "context-mode@context-mode": "its hooks would double-own Bash and reads; Optimax wires its MCP server instead",
    "lean-ctx@lean-ctx": "it reshapes native Bash output, a second compressor on top of RTK",
}
VENDOR_PLUGINS_OFF = tuple(VENDOR_PLUGIN_REASON)

_HOST_SCOPED_PARTS = {".claude", ".codex", ".pi"}
_LAUNCHER_SUFFIXES = (".exe", ".cmd", ".ps1", ".bat", ".mjs", ".js", ".py")
_KILL_VALUES = {"0", "off", "false", "no"}
_STDIN_LIMIT = 65536


# --------------------------------------------------------------------------- paths

def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def _home(env: Mapping[str, str], home: Optional[Path]) -> Path:
    if home is not None:
        return Path(home).expanduser()
    value = env.get("HOME")
    return Path(value).expanduser() if value else Path.home()


def toolstack_home(env=None, home=None) -> Path:
    environ = _env(env)
    override = (environ.get("OPTIMAX_TOOLSTACK_HOME") or "").strip()
    if override:
        return Path(override).expanduser()
    base = (environ.get("XDG_STATE_HOME") or "").strip()
    root = Path(base).expanduser() if base else _home(environ, home) / ".local" / "state"
    return root / "optimax" / "toolstack"


def manifest_path(env=None, home=None) -> Path:
    return toolstack_home(env, home) / MANIFEST_FILENAME


def host_paths(env=None, home=None) -> Dict[str, Path]:
    environ = _env(env)
    home_path = _home(environ, home)
    claude_dir = Path(environ["CLAUDE_CONFIG_DIR"]).expanduser() if environ.get("CLAUDE_CONFIG_DIR") \
        else home_path / ".claude"
    claude_json = claude_dir / ".claude.json" if environ.get("CLAUDE_CONFIG_DIR") \
        else home_path / ".claude.json"
    codex = Path(environ["CODEX_HOME"]).expanduser() if environ.get("CODEX_HOME") else home_path / ".codex"
    xdg = environ.get("XDG_CONFIG_HOME")
    config_root = Path(xdg).expanduser() if xdg else home_path / ".config"
    return {
        "claude_dir": claude_dir,
        "claude_settings": claude_dir / "settings.json",
        "claude_json": claude_json,
        "claude_plugins": claude_dir / "plugins" / "installed_plugins.json",
        "claude_md": claude_dir / "CLAUDE.md",
        "codex_dir": codex,
        "codex_config": codex / "config.toml",
        "codex_hooks": codex / "hooks.json",
        "agents_md": codex / "AGENTS.md",
        "leanctx_config": config_root / "lean-ctx" / "config.toml",
        "launch_agents": home_path / "Library" / "LaunchAgents",
    }


# --------------------------------------------------------------------------- manifest

def _which(name: str, env: Mapping[str, str]) -> Optional[str]:
    return shutil.which(name, path=env.get("PATH", os.defpath))


def _host_scoped(value: str) -> bool:
    normalized = value.replace("\\", "/").lower()
    parts = set(Path(normalized).parts)
    return bool(parts & _HOST_SCOPED_PARTS) or "/.config/opencode" in normalized


def _stem(value: str) -> str:
    name = Path(value.replace("\\", "/")).name.lower()
    for suffix in _LAUNCHER_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _valid_entrypoint(tool: str, value: str) -> bool:
    if not value or _host_scoped(value):
        return False
    expected = TOOLS[tool]["executable"]
    aliases = ENTRYPOINT_ALIASES.get(tool, set())
    if _stem(value) == expected or _stem(value) in aliases:
        try:
            real = os.path.realpath(value)
        except OSError:
            real = value
        return not _host_scoped(real)
    return False


def _runnable(value: str) -> bool:
    return bool(value) and os.path.isfile(value) and os.access(value, os.X_OK)


def _select_command(tool: str, prior: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """Prefer the launcher on PATH: package-internal files move between releases."""
    override = (env.get("FIVE_TOOL_{}_COMMAND".format(tool.upper())) or "").strip()
    previous = prior.get("command") if isinstance(prior.get("command"), str) else ""
    candidates = [override, _which(TOOLS[tool]["executable"], env) or "", previous]
    for candidate in candidates:
        if candidate and _runnable(candidate) and _valid_entrypoint(tool, candidate):
            return str(Path(candidate).absolute()) if os.path.isabs(candidate) else candidate
    return TOOLS[tool]["executable"]


def _read_json_file(path: Path) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def load_manifest(path: Path) -> Dict[str, Any]:
    value = _read_json_file(path)
    return value if isinstance(value, dict) else {}


def _build_manifest(existing: Mapping[str, Any], env: Mapping[str, str]) -> Dict[str, Any]:
    tools = existing.get("tools") if isinstance(existing.get("tools"), dict) else {}
    built: Dict[str, Any] = {}
    for tool, spec in TOOLS.items():
        prior = tools.get(tool) if isinstance(tools.get(tool), dict) else {}
        built[tool] = {
            "package": spec["package"],
            "executable": spec["executable"],
            "command": _select_command(tool, prior, env),
            "args": list(spec["args"]),
            "env": dict(spec["env"]),
            "transport": spec["transport"],
            "mcp": spec["mcp"],
        }
    return {
        "schema": MANIFEST_SCHEMA,
        "scope": "user-global",
        "hosts": {host: {"agent": agent} for host, agent in HOST_AGENT.items()},
        "tools": built,
        "coordination": dict(COORDINATION),
    }


def validate_manifest(manifest: Mapping[str, Any], require_commands: bool = False) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    if manifest.get("schema") != MANIFEST_SCHEMA:
        errors.append("schema must be {}".format(MANIFEST_SCHEMA))
    tools = manifest.get("tools")
    if not isinstance(tools, dict):
        return {"valid": False, "errors": errors + ["tools must be an object"], "warnings": warnings}
    for tool in TOOLS:
        value = tools.get(tool)
        if not isinstance(value, dict):
            errors.append("missing tool: {}".format(tool))
            continue
        command = value.get("command")
        if not isinstance(command, str) or not command:
            errors.append("{} command is missing".format(tool))
        elif not _valid_entrypoint(tool, command):
            errors.append("{} command is not a global launcher: {}".format(tool, command))
        elif not _runnable(command):
            (errors if require_commands else warnings).append("{} is not installed: {}".format(tool, command))
        if not isinstance(value.get("args"), list) or not isinstance(value.get("env"), dict):
            errors.append("{} args/env are malformed".format(tool))
    coordination = manifest.get("coordination")
    if not isinstance(coordination, dict) or coordination.get("shell_rewrite_owner") != "rtk":
        errors.append("coordination rules are missing")
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def _atomic_write(path: Path, data: bytes, mode: Optional[int] = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError:
            mode = 0o600
    handle, temporary = tempfile.mkstemp(prefix=".optimax-", dir=str(path.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _dump_json(value: Any) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def ensure_manifest(env=None, home=None, legacy_manifest_path: Optional[Path] = None,
                    dry_run: bool = False) -> Dict[str, Any]:
    """Write (or reconcile) the manifest atomically; idempotent."""
    environ = _env(env)
    path = manifest_path(environ, home)
    existing = load_manifest(path)
    if not existing and legacy_manifest_path:
        existing = load_manifest(Path(legacy_manifest_path))
    payload = _build_manifest(existing, environ)
    current = load_manifest(path)
    changed = current != payload
    if changed and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.parent.chmod(stat.S_IRWXU)
        except OSError:
            pass
        _atomic_write(path, _dump_json(payload), 0o600)
    result = dict(payload)
    result["_result"] = {"path": str(path), "changed": changed, "validation": validate_manifest(payload)}
    return result


def mcp_server_entries(manifest: Mapping[str, Any], host: str) -> Dict[str, Dict[str, Any]]:
    """MCP entries for one host: only command, args and env (hosts reject unknown keys)."""
    agent = HOST_AGENT[host]
    entries: Dict[str, Dict[str, Any]] = {}
    for tool, value in (manifest.get("tools") or {}).items():
        if tool not in TOOLS or not TOOLS[tool]["mcp"] or not isinstance(value, dict):
            continue
        entry: Dict[str, Any] = {
            "command": value["command"],
            "args": [agent if arg == AGENT_PLACEHOLDER else arg for arg in value.get("args", [])],
        }
        if value.get("env"):
            entry["env"] = dict(value["env"])
        entries[TOOLS[tool]["mcp"]] = entry
    return entries


# --------------------------------------------------------------------------- TOML text editing

_HEADER = re.compile(r"^\s*(\[\[?)\s*(.+?)\s*\]\]?\s*(#.*)?$")


def _split_dotted(key: str) -> Tuple[str, ...]:
    parts, current, quote = [], "", None
    for char in key:
        if quote:
            if char == quote:
                quote = None
            else:
                current += char
        elif char in "\"'":
            quote = char
        elif char == ".":
            parts.append(current.strip())
            current = ""
        else:
            current += char
    parts.append(current.strip())
    return tuple(parts)


def _sections(text: str) -> List[Tuple[Optional[Tuple[str, ...]], List[str]]]:
    """Split TOML text into (table key or None for the preamble, lines) chunks."""
    chunks: List[Tuple[Optional[Tuple[str, ...]], List[str]]] = [(None, [])]
    depth = 0
    for line in text.splitlines(keepends=True):
        match = _HEADER.match(line) if depth == 0 else None
        if match:
            chunks.append((_split_dotted(match.group(2)), [line]))
            continue
        chunks[-1][1].append(line)
        depth = max(0, depth + _bracket_delta(line))
    return chunks


def _bracket_delta(line: str) -> int:
    """Net open brackets in a value line, ignoring strings and comments."""
    delta, quote, escaped = 0, None, False
    stripped = line.split("=", 1)[1] if "=" in line and not line.lstrip().startswith(("[", "\"", "'")) else line
    for char in stripped:
        if quote:
            if escaped:
                escaped = False
            elif char == "\\" and quote == '"':
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#":
            break
        elif char in "[{":
            delta += 1
        elif char in "]}":
            delta -= 1
    return delta


def _toml_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join("{} = {}".format(_toml_key(k), _toml_value(v)) for k, v in value.items()) + " }"
    raise ValueError("unsupported TOML value: {!r}".format(value))


def _join(chunks) -> str:
    return "".join("".join(lines) for _, lines in chunks)


def _key_span(lines: List[str], key: str) -> Optional[Tuple[int, int]]:
    pattern = re.compile(r"^\s*(?:{}|\"{}\")\s*=".format(re.escape(key), re.escape(key)))
    for index, line in enumerate(lines):
        if pattern.match(line):
            end, depth = index, _bracket_delta(line)
            while depth > 0 and end + 1 < len(lines):
                end += 1
                depth += _bracket_delta(lines[end])
            return index, end
    return None


def toml_set(text: str, table: Tuple[str, ...], key: str, value: Any) -> str:
    """Set one key in a table (``()`` for top level), keeping all other text."""
    rendered = "{} = {}\n".format(_toml_key(key), _toml_value(value))
    chunks = _sections(text)
    for index, (name, lines) in enumerate(chunks):
        if (name is None and table == ()) or name == table:
            span = _key_span(lines, key)
            if span:
                lines[span[0]:span[1] + 1] = [rendered]
            else:
                insert = 1 if name is not None else 0
                if name is None:
                    # Top-level keys go before any blank tail so they stay above the first table.
                    insert = len(lines)
                    while insert > 0 and not lines[insert - 1].strip():
                        insert -= 1
                lines.insert(insert, rendered)
            chunks[index] = (name, lines)
            return _join(chunks)
    suffix = "" if not text or text.endswith("\n") else "\n"
    header = "[{}]\n".format(".".join(_toml_key(part) for part in table))
    return text + suffix + "\n" + header + rendered


def toml_drop_tables(text: str, prefix: Tuple[str, ...]) -> str:
    chunks = [(name, lines) for name, lines in _sections(text)
              if not (name and name[:len(prefix)] == prefix)]
    return _join(chunks)


def toml_replace_table(text: str, table: Tuple[str, ...], body: Dict[str, Any],
                       subtables: Dict[str, Dict[str, Any]]) -> str:
    """Replace a table and its sub-tables with rendered content, in place or appended."""
    header = "[{}]\n".format(".".join(_toml_key(part) for part in table))
    lines = [header] + ["{} = {}\n".format(_toml_key(k), _toml_value(v)) for k, v in body.items()]
    for name, values in subtables.items():
        lines.append("\n[{}]\n".format(".".join(_toml_key(part) for part in table + (name,))))
        lines.extend("{} = {}\n".format(_toml_key(k), _toml_value(v)) for k, v in values.items())
    lines.append("\n")
    chunks = _sections(text)
    out, placed = [], False
    for name, chunk in chunks:
        if name and name[:len(table)] == table:
            if not placed:
                out.append((name, lines))
                placed = True
            continue
        out.append((name, chunk))
    if not placed:
        # Keep sibling tables together: insert after the last table under the same parent.
        anchor = max((i for i, (name, _) in enumerate(out) if name and name[:1] == table[:1]), default=None)
        if anchor is None:
            tail = _join(out)
            if tail and not tail.endswith("\n"):
                tail += "\n"
            if tail and not tail.endswith("\n\n"):
                tail += "\n"
            return tail + "".join(lines)
        while anchor + 1 < len(out) and out[anchor + 1][0] and out[anchor + 1][0][:2] == out[anchor][0][:2]:
            anchor += 1
        previous = out[anchor][1]
        if previous and not previous[-1].endswith("\n"):
            previous[-1] += "\n"
        if previous and previous[-1].strip():
            previous.append("\n")
        out.insert(anchor + 1, (table, lines))
    return _join(out)


# --------------------------------------------------------------------------- reconcilers

class Refused(Exception):
    """A config file exists but cannot be parsed; it is never overwritten."""


def _read_text(path: Path) -> Optional[str]:
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _load_json_config(path: Path) -> Tuple[Optional[str], Any]:
    text = _read_text(path)
    if text is None:
        return None, None
    try:
        return text, json.loads(text)
    except ValueError as error:
        raise Refused("{} is not valid JSON ({}); fix it by hand".format(path, error))


def _load_toml_config(path: Path) -> Tuple[Optional[str], Dict[str, Any]]:
    text = _read_text(path)
    if text is None:
        return None, {}
    try:
        return text, tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise Refused("{} is not valid TOML ({}); fix it by hand".format(path, error))


def _command_text(hook: Any) -> str:
    return str(hook.get("command", "")) if isinstance(hook, dict) else ""


def _strip_hooks(hooks: Dict[str, Any], forbidden: Sequence[re.Pattern]) -> Tuple[Dict[str, Any], List[str]]:
    removed: List[str] = []
    cleaned: Dict[str, Any] = {}
    for event, entries in hooks.items():
        if not isinstance(entries, list):
            cleaned[event] = entries
            continue
        kept_entries = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                kept_entries.append(entry)
                continue
            kept = []
            for hook in entry["hooks"]:
                if any(pattern.search(_command_text(hook)) for pattern in forbidden):
                    removed.append("{}: {}".format(event, _command_text(hook)))
                else:
                    kept.append(hook)
            if kept:
                kept_entries.append(dict(entry, hooks=kept))
        if kept_entries:
            cleaned[event] = kept_entries
    return cleaned, removed


def _matches_bash(entry: Any) -> bool:
    matcher = entry.get("matcher", "") if isinstance(entry, dict) else ""
    return isinstance(matcher, str) and any(part.strip() in ("Bash", "bash") for part in matcher.split("|"))


def _is_rtk_entry(entry: Any) -> bool:
    return isinstance(entry, dict) and [_command_text(h) for h in entry.get("hooks", [])] == [RTK_CLAUDE_HOOK]


def _shell_owner_ok(hooks: Mapping[str, Any]) -> bool:
    bash = [entry for entry in hooks.get("PreToolUse", []) if _matches_bash(entry)]
    return bool(bash) and _is_rtk_entry(bash[0])


def _ensure_rtk_first(hooks: Dict[str, Any]) -> None:
    pre = [entry for entry in hooks.get("PreToolUse", []) if not _is_rtk_entry(entry)]
    first_bash = next((index for index, entry in enumerate(pre) if _matches_bash(entry)), 0)
    pre.insert(first_bash, {"matcher": "Bash", "hooks": [{"type": "command", "command": RTK_CLAUDE_HOOK}]})
    hooks["PreToolUse"] = pre


def _installed_claude_plugins(paths) -> set:
    data = _read_json_file(paths["claude_plugins"])
    plugins = data.get("plugins") if isinstance(data, dict) else None
    return set(plugins) if isinstance(plugins, dict) else set()


def reconcile_claude_settings(text: Optional[str], data: Any, paths, rtk_installed: bool):
    """Return (new_text or None, notes)."""
    if text is None:
        return None, []
    if not isinstance(data, dict):
        raise Refused("{} must hold a JSON object".format(paths["claude_settings"]))
    updated = json.loads(json.dumps(data))
    notes: List[str] = []
    hooks = updated.get("hooks") if isinstance(updated.get("hooks"), dict) else {}
    hooks, removed = _strip_hooks(hooks, CLAUDE_FORBIDDEN_HOOKS)
    notes.extend("removed Claude hook {}".format(item) for item in removed)
    if rtk_installed and not _shell_owner_ok(hooks):
        _ensure_rtk_first(hooks)
        notes.append("made `rtk hook claude` the first Bash PreToolUse hook")
    if hooks or "hooks" in updated:
        updated["hooks"] = hooks
    plugins = updated.get("enabledPlugins") if isinstance(updated.get("enabledPlugins"), dict) else None
    installed = _installed_claude_plugins(paths)
    for plugin in VENDOR_PLUGINS_OFF:
        if (plugins is not None and plugin in plugins) or plugin in installed:
            plugins = {} if plugins is None else plugins
            if plugins.get(plugin) is not False:
                plugins[plugin] = False
                notes.append("disabled Claude plugin {} ({})".format(plugin, VENDOR_PLUGIN_REASON[plugin]))
    if plugins is not None:
        updated["enabledPlugins"] = plugins
    if updated == data:
        return None, notes
    return json.dumps(updated, indent=2, ensure_ascii=False) + "\n", notes


# Keys an older runtime wrote into host MCP entries; hosts do not define them.
_STALE_ENTRY_KEYS = {"transport", "identity", "capabilities", "version"}


def _merged_entry(rendered: Dict[str, Any], *previous: Any, keep_options: bool = False) -> Dict[str, Any]:
    """Manifest command/args/env win; env and (optionally) host options carry over."""
    env: Dict[str, str] = {}
    options: Dict[str, Any] = {}
    for entry in previous:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("env"), dict):
            env.update({str(k): str(v) for k, v in entry["env"].items()})
        for key, value in entry.items():
            if key not in ("command", "args", "env") and key not in _STALE_ENTRY_KEYS:
                options.setdefault(key, value)
    env.update(rendered.get("env", {}))
    result = {"command": rendered["command"], "args": list(rendered["args"])}
    if env:
        result["env"] = env
    if keep_options:
        result.update(options)
    return result


def vendor_owned(name: str, entry: Any, host: str) -> bool:
    """True for a Context Mode entry written by `context-mode setup` itself (node + its server.mjs).

    Context Mode 2.x treats every other form as stale, and its setup keeps Codex hook trust
    hashes current, so Optimax accepts its own wiring rather than fighting it.
    """
    if name != "context-mode" or not isinstance(entry, dict):
        return False
    args = entry.get("args")
    if not isinstance(args, list) or len(args) != 3 or args[1:] != ["--agent", HOST_AGENT[host]]:
        return False
    server = str(args[0]).replace("\\", "/")
    return (server.endswith("/context-mode/server.mjs") and os.path.isfile(args[0])
            and _runnable(str(entry.get("command", ""))))


def _entry_matches(name: str, entry: Any, rendered: Mapping[str, Any], host: str) -> bool:
    if vendor_owned(name, entry, host):
        return True
    return isinstance(entry, dict) and entry.get("command") == rendered["command"] and \
        entry.get("args") == rendered["args"] and all(
            (entry.get("env") or {}).get(k) == v for k, v in rendered.get("env", {}).items())


def _alias_names(tool_mcp: str) -> Tuple[str, ...]:
    for tool, spec in TOOLS.items():
        if spec["mcp"] == tool_mcp:
            return MCP_ALIASES.get(tool, ())
    return ()


def reconcile_claude_json(text: Optional[str], data: Any, manifest, paths):
    if text is None:
        return None, []
    if not isinstance(data, dict):
        raise Refused("{} must hold a JSON object".format(paths["claude_json"]))
    servers = dict(data.get("mcpServers") or {})
    notes: List[str] = []
    for name, rendered in mcp_server_entries(manifest, "claude").items():
        previous = [servers.pop(alias) for alias in _alias_names(name) if alias in servers]
        notes.extend("removed duplicate Claude MCP key for {}".format(name) for _ in previous)
        if vendor_owned(name, servers.get(name), "claude"):
            continue
        entry = _merged_entry(rendered, servers.get(name), *previous, keep_options=True)
        if servers.get(name) != entry:
            servers[name] = entry
    if servers == data.get("mcpServers"):
        return None, notes
    updated = dict(data)
    updated["mcpServers"] = servers
    return json.dumps(updated, indent=2, ensure_ascii=False) + "\n", notes


def reconcile_codex_config(text: Optional[str], parsed: Dict[str, Any], manifest):
    if text is None:
        return None, []
    notes: List[str] = []
    servers = parsed.get("mcp_servers") if isinstance(parsed.get("mcp_servers"), dict) else {}
    new = text
    for name, rendered in mcp_server_entries(manifest, "codex").items():
        previous = []
        for alias in _alias_names(name):
            if alias in servers:
                previous.append(servers[alias])
                new = toml_drop_tables(new, ("mcp_servers", alias))
                notes.append("removed duplicate Codex MCP table mcp_servers.{}".format(alias))
        current = servers.get(name) if isinstance(servers.get(name), dict) else {}
        if vendor_owned(name, current, "codex"):
            continue
        entry = _merged_entry(rendered, current, *previous)
        extras = {k: v for k, v in current.items() if k not in ("command", "args", "env") and not isinstance(v, dict)}
        for alias_entry in previous:
            for key, value in alias_entry.items():
                if key not in ("command", "args", "env") and not isinstance(value, dict):
                    extras.setdefault(key, value)
        subtables = {k: v for k, v in current.items() if isinstance(v, dict) and k != "env"}
        wanted = dict({"command": entry["command"], "args": entry["args"]}, **extras)
        want_sub = dict(subtables)
        if entry.get("env"):
            want_sub["env"] = entry["env"]
        have = {k: v for k, v in current.items()}
        target = dict(wanted)
        target.update(want_sub)
        if have != target or previous:
            new = toml_replace_table(new, ("mcp_servers", name), wanted, want_sub)
    if new == text:
        return None, notes
    tomllib.loads(new)  # never write a file we could not read back
    return new, notes


def reconcile_codex_hooks(text: Optional[str], data: Any, paths):
    if text is None:
        return None, []
    if not isinstance(data, dict):
        raise Refused("{} must hold a JSON object".format(paths["codex_hooks"]))
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    cleaned, removed = _strip_hooks(hooks, CODEX_FORBIDDEN_HOOKS)
    if not removed:
        return None, []
    updated = dict(data)
    updated["hooks"] = cleaned
    notes = ["removed Codex hook {}".format(item) for item in removed]
    notes.append("Codex: hooks.json changed; open Codex and trust the remaining hooks with /hooks "
                 "(Codex silently skips hooks whose trust hash no longer matches)")
    return json.dumps(updated, indent=2, ensure_ascii=False) + "\n", notes


def reconcile_leanctx(text: Optional[str], parsed: Dict[str, Any]):
    if text is None:
        return None, []
    new, notes = text, []
    disabled = parsed.get("disabled_tools") if isinstance(parsed.get("disabled_tools"), list) else []
    missing = [tool for tool in LEANCTX_OVERLAP_TOOLS if tool not in disabled]
    if missing:
        new = toml_set(new, (), "disabled_tools", list(disabled) + missing)
        notes.append("lean-ctx: disabled overlapping tools {}".format(", ".join(missing)))
    excluded = parsed.get("excluded_commands") if isinstance(parsed.get("excluded_commands"), list) else []
    if "rtk" not in excluded:
        new = toml_set(new, (), "excluded_commands", list(excluded) + ["rtk"])
        notes.append("lean-ctx: excluded rtk from shell wrapping")
    setup = parsed.get("setup") if isinstance(parsed.get("setup"), dict) else {}
    if setup.get("manage_hooks") is not False:
        new = toml_set(new, ("setup",), "manage_hooks", False)
        notes.append("lean-ctx: setup.manage_hooks = false (stops hook re-rendering on start and update)")
    if new == text:
        return None, notes
    tomllib.loads(new)
    return new, notes


# --------------------------------------------------------------------------- services

def _launchd_target(label: str) -> str:
    return "gui/{}/{}".format(os.getuid(), label)


def agentmemory_service(env=None, home=None, dry_run=False, runner=None) -> Dict[str, Any]:
    """Load the agentmemory server LaunchAgent when its plist exists but is not loaded."""
    environ = _env(env)
    runner = runner or _run
    result: Dict[str, Any] = {"action": "none"}
    if sys.platform != "darwin" or environ.get("CI"):
        result["action"] = "skipped"
        return result
    plist = host_paths(environ, home)["launch_agents"] / "com.agentmemory.server.plist"
    if not plist.is_file():
        result["action"] = "no_plist"
        return result
    loaded = runner(["launchctl", "print", _launchd_target("com.agentmemory.server")]).returncode == 0
    if loaded:
        result["action"] = "already_loaded"
        return result
    if dry_run:
        result["action"] = "would_bootstrap"
        return result
    done = runner(["launchctl", "bootstrap", "gui/{}".format(os.getuid()), str(plist)])
    result.update(action="bootstrapped" if done.returncode == 0 else "bootstrap_failed",
                  detail=(done.stderr or "").strip()[-300:])
    return result


def agentmemory_health(env=None, manifest=None, timeout=2.0) -> Tuple[bool, str]:
    environ = _env(env)
    base = environ.get("AGENTMEMORY_URL")
    if not base and manifest:
        base = ((manifest.get("tools") or {}).get("agentmemory") or {}).get("env", {}).get("AGENTMEMORY_URL")
    url = (base or "http://localhost:3111").rstrip("/") + "/agentmemory/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - local health probe
            return 200 <= response.status < 300, "{} -> HTTP {}".format(url, response.status)
    except (urllib.error.URLError, OSError, ValueError) as error:
        return False, "{} unreachable ({})".format(url, getattr(error, "reason", error))


# --------------------------------------------------------------------------- apply

def _run(argv: Sequence[str], **kwargs) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(list(argv), capture_output=True, text=True, timeout=kwargs.get("timeout", 900),
                              env=kwargs.get("env"))
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(list(argv), 127, "", str(error))


def _plan_changes(environ, home, manifest) -> Tuple[List[Tuple[Path, str]], List[str], List[str]]:
    paths = host_paths(environ, home)
    changes: List[Tuple[Path, str]] = []
    notes: List[str] = []
    errors: List[str] = []
    rtk_installed = _runnable(manifest["tools"]["rtk"]["command"])

    def attempt(label, function):
        try:
            new, found = function()
            notes.extend(found)
            return new
        except Refused as error:
            errors.append(str(error))
        except (tomllib.TOMLDecodeError, ValueError) as error:
            errors.append("{}: {}".format(label, error))
        return None

    def claude_settings():
        text, data = _load_json_config(paths["claude_settings"])
        return reconcile_claude_settings(text, data, paths, rtk_installed)

    def claude_json():
        text, data = _load_json_config(paths["claude_json"])
        return reconcile_claude_json(text, data, manifest, paths)

    def codex_config():
        text, parsed = _load_toml_config(paths["codex_config"])
        return reconcile_codex_config(text, parsed, manifest)

    def codex_hooks():
        text, data = _load_json_config(paths["codex_hooks"])
        return reconcile_codex_hooks(text, data, paths)

    def leanctx():
        text, parsed = _load_toml_config(paths["leanctx_config"])
        return reconcile_leanctx(text, parsed)

    for key, function in (("claude_settings", claude_settings), ("claude_json", claude_json),
                          ("codex_config", codex_config), ("codex_hooks", codex_hooks),
                          ("leanctx_config", leanctx)):
        new = attempt(key, function)
        if new is not None:
            changes.append((paths[key], new))
    return changes, notes, errors


def _backup(files: Iterable[Path], root: Path, home: Path) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%S")
    target = root / "backups" / stamp
    suffix = 0
    while target.exists():
        suffix += 1
        target = root / "backups" / "{}-{}".format(stamp, suffix)
    for path in files:
        try:
            relative = Path(path).resolve().relative_to(home.resolve())
        except ValueError:
            relative = Path(str(path).lstrip("/"))
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    os.chmod(target, 0o700)
    return target


def apply_stack(env=None, home=None, dry_run: bool = False, services: bool = True,
                runner=None) -> Dict[str, Any]:
    environ = _env(env)
    home_path = _home(environ, home)
    manifest = ensure_manifest(environ, home, dry_run=dry_run)
    changes, notes, errors = _plan_changes(environ, home, manifest)
    report: Dict[str, Any] = {
        "ok": not errors, "dry_run": dry_run, "manifest": manifest["_result"],
        "files": [str(path) for path, _ in changes], "notes": notes, "errors": errors,
        "backup_dir": None, "restart_required": [], "service": None,
    }
    report["changed"] = bool(changes) or manifest["_result"]["changed"]
    paths = host_paths(environ, home)
    restart = set()
    for path, _ in changes:
        if path in (paths["claude_settings"], paths["claude_json"]):
            restart.add("claude")
        elif path in (paths["codex_config"], paths["codex_hooks"]):
            restart.add("codex")
        elif path == paths["leanctx_config"]:
            restart.update(("claude", "codex"))
    report["restart_required"] = sorted(restart)
    if errors or dry_run:
        if services and not errors:
            report["service"] = agentmemory_service(environ, home, dry_run=True, runner=runner)
        return report
    if changes:
        report["backup_dir"] = str(_backup((p for p, _ in changes), toolstack_home(environ, home), home_path))
        for path, text in changes:
            _atomic_write(path, text.encode("utf-8"))
    if services:
        report["service"] = agentmemory_service(environ, home, runner=runner)
    return report


# --------------------------------------------------------------------------- update

def _package_from_node_modules(real: str) -> Optional[str]:
    parts = Path(real).parts
    if "node_modules" not in parts:
        return None
    index = len(parts) - 1 - parts[::-1].index("node_modules")
    rest = parts[index + 1:]
    if not rest:
        return None
    return "/".join(rest[:2]) if rest[0].startswith("@") and len(rest) > 1 else rest[0]


def update_plan(env=None, home=None) -> List[Dict[str, Any]]:
    """Each tool is updated with the package manager that installed it."""
    environ = _env(env)
    plan = []
    for tool, spec in TOOLS.items():
        launcher = _which(spec["executable"], environ)
        step: Dict[str, Any] = {"tool": tool, "argv": None, "note": ""}
        if not launcher:
            step["note"] = "not installed"
            plan.append(step)
            continue
        real = os.path.realpath(launcher)
        parts = Path(real).parts
        package = _package_from_node_modules(real)
        if tool == "leanctx":
            step["argv"] = ["lean-ctx", "update", "--skip-rules"]
        elif package:
            step["argv"] = ["npm", "install", "-g", "{}@latest".format(package)]
        elif "tools" in parts and "uv" in parts:
            step["argv"] = ["uv", "tool", "upgrade", parts[parts.index("tools") + 1]]
        elif "venvs" in parts and "pipx" in parts:
            step["argv"] = ["pipx", "upgrade", parts[parts.index("venvs") + 1]]
        elif "Cellar" in parts:
            step["argv"] = ["brew", "upgrade", parts[parts.index("Cellar") + 1]]
        else:
            step["note"] = "unknown installer for {}; update it by hand".format(real)
        plan.append(step)
    return plan


def update_stack(env=None, home=None, runner=None, dry_run: bool = False, services: bool = True) -> Dict[str, Any]:
    environ = _env(env)
    runner = runner or _run
    paths = host_paths(environ, home)
    guarded = [paths["claude_md"], paths["agents_md"]]
    snapshot = {path: (path.read_bytes() if path.is_file() else None) for path in guarded}
    plan = update_plan(environ, home)
    steps = []
    for step in plan:
        if not step["argv"]:
            steps.append(dict(step, returncode=None, skipped=True))
            continue
        if dry_run:
            steps.append(dict(step, returncode=None, skipped=False))
            continue
        done = runner(step["argv"], env=dict(environ))
        steps.append(dict(step, returncode=done.returncode, skipped=False,
                          stderr=(done.stderr or "")[-400:] if done.returncode else ""))
    restored = []
    for path, original in snapshot.items():
        if original is None:
            continue
        current = path.read_bytes() if path.is_file() else None
        if current != original:
            _atomic_write(path, original)
            restored.append(str(path))
    applied = apply_stack(environ, home, dry_run=dry_run, services=services, runner=runner)
    failed = [s for s in steps if s.get("returncode") not in (None, 0)]
    return {"ok": not failed and applied["ok"], "dry_run": dry_run, "steps": steps,
            "restored": restored, "apply": applied}


# --------------------------------------------------------------------------- doctor

def _check(checks, code, status, detail):
    checks.append({"code": code, "status": status, "detail": detail})


def _version(command: str, probe) -> Optional[str]:
    out = probe([command, "--version"]) if command else None
    return out.strip().splitlines()[0][:80] if out and out.strip() else None


def _probe(argv: Sequence[str], timeout: float = 15.0) -> Optional[str]:
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout or done.stderr


def doctor(env=None, home=None, probe: Optional[Callable] = None, health: bool = False) -> Dict[str, Any]:
    """Read-only diagnosis of the stack and every cross-tool invariant."""
    environ = _env(env)
    probe = probe or _probe
    paths = host_paths(environ, home)
    checks: List[Dict[str, str]] = []
    stored = load_manifest(manifest_path(environ, home))
    if not stored:
        _check(checks, "manifest_missing", "fail", "run `toolstack.py apply` to create {}".format(
            manifest_path(environ, home)))
    else:
        validation = validate_manifest(stored)
        _check(checks, "manifest", "pass" if validation["valid"] else "fail",
               "; ".join(validation["errors"] + validation["warnings"]) or "valid")
    expected = _build_manifest(stored, environ)
    for tool, spec in TOOLS.items():
        command = expected["tools"][tool]["command"]
        if not _runnable(command):
            _check(checks, "tool_" + tool, "fail", "{} not installed".format(spec["label"]))
            continue
        version = _version(command if tool != "graphify" else (_which("graphify", environ) or command), probe)
        _check(checks, "tool_" + tool, "pass", "{} {}".format(command, version or "(version not probed)"))
        if stored and ((stored.get("tools") or {}).get(tool) or {}).get("command") != command:
            _check(checks, "manifest_drift", "fail", "{} launcher moved to {}; run apply".format(tool, command))

    rtk_installed = _runnable(expected["tools"]["rtk"]["command"])
    try:
        text, settings = _load_json_config(paths["claude_settings"])
        if text is not None and isinstance(settings, dict):
            hooks = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
            if rtk_installed and not _shell_owner_ok(hooks):
                _check(checks, "claude_shell_owner", "fail", "first Bash PreToolUse hook is not `rtk hook claude`")
            blob = json.dumps(hooks)
            if re.search(r"lean-?ctx[^\"]*hook rewrite", blob):
                _check(checks, "claude_leanctx_rewrite_hook", "fail", "lean-ctx Bash rewrite hook double-owns the shell")
            if re.search(r"lean-?ctx[^\"]*hook observe", blob):
                _check(checks, "claude_leanctx_observe_hook", "fail", "lean-ctx observe hook injects ctx_shell policy")
            plugins = settings.get("enabledPlugins") if isinstance(settings.get("enabledPlugins"), dict) else {}
            if plugins.get("context-mode@context-mode") is True:
                _check(checks, "claude_context_mode_plugin_enabled", "fail",
                       "Context Mode plugin hooks double-own Bash/Read with RTK and LeanCTX; use its MCP only")
            if plugins.get("lean-ctx@lean-ctx") is True:
                _check(checks, "claude_leanctx_plugin_enabled", "fail", "lean-ctx plugin reshapes native Bash output")
            if "agentmemory" not in blob:
                _check(checks, "claude_agentmemory_hooks", "warn",
                       "agentmemory capture hooks absent; run `agentmemory connect claude-code`")
    except Refused as error:
        _check(checks, "claude_settings_unreadable", "fail", str(error))
    try:
        text, claude = _load_json_config(paths["claude_json"])
        if text is not None and isinstance(claude, dict):
            servers = claude.get("mcpServers") or {}
            for name, rendered in mcp_server_entries(expected, "claude").items():
                for alias in _alias_names(name):
                    if alias in servers:
                        _check(checks, "claude_duplicate_mcp", "fail", "{} and {} both registered".format(alias, name))
                if not _entry_matches(name, servers.get(name), rendered, "claude"):
                    _check(checks, "claude_mcp_drift", "fail", "mcpServers.{} differs from the manifest".format(name))
    except Refused as error:
        _check(checks, "claude_json_unreadable", "fail", str(error))
    try:
        text, parsed = _load_toml_config(paths["codex_config"])
        if text is not None:
            servers = parsed.get("mcp_servers") or {}
            for name, rendered in mcp_server_entries(expected, "codex").items():
                for alias in _alias_names(name):
                    if alias in servers:
                        _check(checks, "codex_duplicate_mcp", "fail", "mcp_servers.{} duplicates {}".format(alias, name))
                if not _entry_matches(name, servers.get(name), rendered, "codex"):
                    _check(checks, "codex_mcp_drift", "fail", "mcp_servers.{} differs from the manifest".format(name))
    except Refused as error:
        _check(checks, "codex_config_unreadable", "fail", str(error))
    try:
        text, data = _load_json_config(paths["codex_hooks"])
        if text is not None and isinstance(data, dict):
            blob = json.dumps(data.get("hooks") or {})
            if any(pattern.search(blob) for pattern in CODEX_FORBIDDEN_HOOKS):
                _check(checks, "codex_leanctx_bash_hooks", "fail",
                       "lean-ctx Codex hooks deny native Bash, so RTK never runs")
    except Refused as error:
        _check(checks, "codex_hooks_unreadable", "fail", str(error))
    try:
        text, parsed = _load_toml_config(paths["leanctx_config"])
        if text is not None or _runnable(expected["tools"]["leanctx"]["command"]):
            disabled = parsed.get("disabled_tools") or []
            missing = [t for t in LEANCTX_OVERLAP_TOOLS if t not in disabled]
            if missing:
                _check(checks, "leanctx_overlap_enabled", "fail",
                       "lean-ctx tools overlap other owners: {}".format(", ".join(missing)))
            if (parsed.get("setup") or {}).get("manage_hooks") is not False:
                _check(checks, "leanctx_manage_hooks", "fail", "lean-ctx re-renders its hooks on every start/update")
            if "rtk" not in (parsed.get("excluded_commands") or []):
                _check(checks, "leanctx_shell_wraps_rtk", "fail", "lean-ctx may compress RTK output a second time")
    except Refused as error:
        _check(checks, "leanctx_config_unreadable", "fail", str(error))
    if health:
        healthy, detail = agentmemory_health(environ, expected)
        _check(checks, "agentmemory_health", "pass" if healthy else "fail", detail)
        bridge = paths["launch_agents"] / "com.agentmemory.bridge.plist"
        if bridge.is_file():
            try:
                program = plistlib.loads(bridge.read_bytes()).get("ProgramArguments", [])
            except (OSError, plistlib.InvalidFileException, ValueError):
                program = []
            if program and program[0].endswith(("python3", "python")):
                ok = probe([program[0], "-c", "import watchdog; print('ok')"])
                if not ok or "ok" not in ok:
                    _check(checks, "agentmemory_bridge", "warn",
                           "{} lacks the `watchdog` module, so the export bridge cannot run".format(program[0]))
    return {"ok": not any(item["status"] == "fail" for item in checks), "checks": checks,
            "manifest_path": str(manifest_path(environ, home))}


# --------------------------------------------------------------------------- routing and hook

ROUTING = """Optimax five-tool stack is installed. Route work through it:
- Shell commands and their output: RTK. On Claude the RTK hook rewrites Bash; on Codex write `rtk <command>` yourself.
- Reading, orienting in and editing code: LeanCTX (`ctx_read` with map or signatures; `full` only before an edit; `ctx_patch` to edit).
- Search, data analysis and web content: Context Mode (`ctx_search`, `ctx_execute`, `ctx_batch_execute`, `ctx_fetch_and_index`).
- Repository structure and relationships: Graphify (`graphify query|path|explain` when `graphify-out/graph.json` exists).
- Prior decisions and cross-session memory: agentmemory (`memory_recall` at the start of substantive work, `memory_save` for durable decisions; not LeanCTX memory).
Rules: One compressor per output; never stack a second one. LeanCTX's shell, execute, search, index, URL-read and memory tools are disabled, so those names mean Context Mode's tools. If a route's tool is missing or fails, say so in one line, run `toolstack.py doctor`, and use the next tool in that route instead of silently falling back."""


def hook_output(stdin_obj: Any, env=None, home=None) -> Optional[Dict[str, Any]]:
    """SessionStart context. Never raises, never writes."""
    try:
        environ = _env(env)
        if str(environ.get("OPTIMAX_TOOLSTACK_CONTEXT", "")).strip().lower() in _KILL_VALUES:
            return None
        manifest = load_manifest(manifest_path(environ, home))
        if not manifest or not validate_manifest(manifest)["valid"]:
            return None
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": ROUTING}}
    except Exception:  # noqa: BLE001 - a hook must never break session start
        return None


def _read_stdin() -> Any:
    try:
        raw = sys.stdin.read(_STDIN_LIMIT)
        return json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError):
        return {}


# --------------------------------------------------------------------------- CLI

def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Optimax five-tool stack (context and memory management)")
    parser.add_argument("--home", type=Path, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    doctor_p = sub.add_parser("doctor", help="read-only check of tools, wiring and conflicts")
    doctor_p.add_argument("--no-health", action="store_true", help="skip the agentmemory health probe")
    apply_p = sub.add_parser("apply", help="write the manifest and enforce the cross-tool invariants")
    apply_p.add_argument("--dry-run", action="store_true")
    apply_p.add_argument("--no-services", action="store_true", help="do not load the agentmemory LaunchAgent")
    update_p = sub.add_parser("update", help="update every tool, restore instruction files, then apply")
    update_p.add_argument("--dry-run", action="store_true")
    update_p.add_argument("--no-services", action="store_true")
    sub.add_parser("manifest", help="print the manifest path and contents")
    sub.add_parser("routing", help="print the agent routing contract")
    sub.add_parser("hook", help="SessionStart hook (read-only)")
    args = parser.parse_args(argv)
    home = args.home
    if args.command == "hook":
        output = hook_output(_read_stdin(), home=home)
        if output:
            print(json.dumps(output))
        return 0
    if args.command == "routing":
        print(ROUTING)
        return 0
    if args.command == "manifest":
        path = manifest_path(home=home)
        _print({"path": str(path), "manifest": load_manifest(path)})
        return 0
    if args.command == "doctor":
        report = doctor(home=home, health=not args.no_health)
        _print(report)
        return 0 if report["ok"] else 1
    if args.command == "apply":
        report = apply_stack(home=home, dry_run=args.dry_run, services=not args.no_services)
        _print(report)
        return 0 if report["ok"] else 1
    report = update_stack(home=home, dry_run=args.dry_run, services=not args.no_services)
    _print(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
