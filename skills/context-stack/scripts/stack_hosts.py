"""Host planners and the atomic applier for Claude Code and Codex.

``plan_*`` functions are pure: they read host files and return :class:`Change`
objects (path, description, before text, after text) without writing anything.
:func:`apply` is the only writer.  It backs every touched file up under
``~/.optimax/stack/backups/<timestamp>/``, writes atomically, re-validates the
written file (JSON parse / ``tomllib``) and restores the backup on any failure.
Nothing is written when ``CI`` is ``true``/``1`` or ``OPTIMAX_STACK_SKIP_HOST=1``.

Ownership rules enforced here:

* MCP entries are written only when absent or still equal to a previously
  recorded Optimax projection (``receipts.json``); anything else is reported as
  ``drift`` unless ``adopt=True``.
* Since 0.7.0 ``stack.py`` never wires RTK (the ``ensure_rtk`` planners remain as library code): it wires only the
  active tools' MCP entries and unwires the retired tools with ``plan_retire_*``, which remove just their hook
  entries and MCP registrations.  Hook identity is the command's *program*, never its position.
* Only the built-in lean-ctx hook removal lists are ever removed; every other
  hook is left untouched.  Codex ``hooks.json`` is append-only for RTK.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shlex
import stat
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

try:
    import stack_probe
    import stack_redact
    import stack_runtime as rt
    import stack_toml
except ImportError:  # imported as part of a package
    from . import stack_probe  # type: ignore
    from . import stack_redact  # type: ignore
    from . import stack_runtime as rt  # type: ignore
    from . import stack_toml  # type: ignore

CM_PLUGIN = "context-mode@context-mode"
LEANCTX_PLUGIN_PREFIX = "lean-ctx@"
LEGACY_LEANCTX = "lean-ctx"
# Duplicate MCP keys folded into the canonical key (their env and options are carried over).
ALIASES = {"lean-ctx": "leanctx", "lean-ctx-standalone": "leanctx", "user-context-mode": "context-mode"}

# Built-in removal lists: (program, leading args).  Nothing else is ever removed.
CLAUDE_REMOVE = (("lean-ctx", ("hook", "rewrite")), ("lean-ctx", ("hook", "observe")))
# Context Mode 1.x's Claude SessionStart "cache heal" hook is obsolete once the shared MCP entry is used.
CM_CACHE_HEAL = ("*", ("context-mode-cache-heal.mjs",))
CLAUDE_REMOVE_ALL = CLAUDE_REMOVE + (CM_CACHE_HEAL,)
CODEX_REMOVE = (("lean-ctx", ("hook", "codex-pretooluse")), ("lean-ctx", ("hook", "codex-session-start")),
                ("lean-ctx", ("hook", "observe")))
RTK_CLAUDE_ARGS = ("hook", "claude")
RTK_CODEX_ARGS = ("hook", "codex")
# Hooks `retire` removes (nothing else): RTK's rewrite hook per host, and Context Mode's hooks. `context-mode setup`
# registers `node <pkg>/context-mode/hook.mjs --agent codex` on six Codex events; its Claude cache-heal hook is obsolete.
CM_HOOK_MJS = ("*", ("context-mode/hook.mjs",))
RETIRE_CLAUDE_HOOKS = {"rtk": (("rtk", RTK_CLAUDE_ARGS),), "context_mode": (CM_HOOK_MJS, CM_CACHE_HEAL)}
RETIRE_CODEX_HOOKS = {"rtk": (("rtk", RTK_CODEX_ARGS),), "context_mode": (CM_HOOK_MJS,)}
RETRUST_NOTE = ("Codex must re-trust changed hooks: open Codex and run /hooks to review and trust the "
                "updated ~/.codex/hooks.json")


# ---------------------------------------------------------------- data types

@dataclass
class Change:
    """One planned (or reported) modification.

    ``kind`` is ``write`` (``after`` replaces ``before`` on disk), ``drift`` (an entry
    differs from Optimax's projection; report only), ``blocked`` (cannot be planned
    safely; ``description`` says why), ``info`` (a note for the user) or ``command``
    (``argv`` is a command plan that this module never executes).  ``receipts`` is a
    list of ``(host, name, entry-or-None)`` projections recorded after a successful write.
    """
    path: Any
    description: str
    before: Optional[str]
    after: Optional[str]
    kind: str = "write"
    host: Optional[str] = None
    argv: Optional[List[str]] = None
    receipts: List[Tuple[str, str, Optional[Dict[str, Any]]]] = field(default_factory=list)
    name: Optional[str] = None  # for ``drift``: the MCP entry that was left unchanged

    @property
    def changes_file(self) -> bool:
        return self.kind == "write" and self.after is not None and self.after != self.before

    def to_dict(self) -> Dict[str, Any]:
        return {"path": str(self.path), "kind": self.kind, "host": self.host, "description": self.description,
                "changes_file": self.changes_file, "argv": self.argv}


@dataclass
class ApplyResult:
    applied: List[str] = field(default_factory=list)
    backups: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    skipped: bool = False
    reason: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


# ---------------------------------------------------------------- locations and env

def ci_active(env: Optional[Mapping[str, str]] = None) -> bool:
    environ = os.environ if env is None else env
    ci = str(environ.get("CI", "")).strip().lower()
    return ci in ("true", "1") or str(environ.get("OPTIMAX_STACK_SKIP_HOST", "")).strip() == "1"


def _home(home: Optional[Any]) -> Path:
    return Path(home).expanduser() if home is not None else Path.home()


def _override_dir(env: Optional[Mapping[str, str]], name: str) -> Optional[Path]:
    value = str((env or {}).get(name, "")).strip()
    return Path(value).expanduser() if value else None


def claude_dir(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    """Claude Code's configuration directory: ``$CLAUDE_CONFIG_DIR`` when set, else ``~/.claude``."""
    return _override_dir(env, "CLAUDE_CONFIG_DIR") or _home(home) / ".claude"


def claude_json_path(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    """Claude Code's global config: ``.claude.json`` inside ``$CLAUDE_CONFIG_DIR`` when set, else ``~/.claude.json``."""
    override = _override_dir(env, "CLAUDE_CONFIG_DIR")
    return override / ".claude.json" if override else _home(home) / ".claude.json"


def claude_settings_path(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    return claude_dir(home, env) / "settings.json"


def codex_dir(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    """Codex's home: ``$CODEX_HOME`` when set, else ``~/.codex``."""
    return _override_dir(env, "CODEX_HOME") or _home(home) / ".codex"


def codex_config_path(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    return codex_dir(home, env) / "config.toml"


def codex_hooks_path(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    return codex_dir(home, env) / "hooks.json"


def leanctx_config_path(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> Path:
    base = str((env or {}).get("XDG_CONFIG_HOME", "")).strip()
    return (Path(base).expanduser() if base else _home(home) / ".config") / "lean-ctx" / "config.toml"


# ---------------------------------------------------------------- file helpers

def _read_text(path: Path, pending: Optional[Mapping[str, str]] = None) -> Optional[str]:
    if pending is not None and str(path) in pending:
        return pending[str(path)]
    try:
        return Path(path).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("cannot read {}: {}".format(path, exc))


def _has_nonfinite(data: Any) -> bool:
    """True when a parsed document holds a float that JSON text cannot carry (``1e400`` parses to infinity)."""
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, float) and (item != item or item in (float("inf"), float("-inf"))):
            return True
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def _parse_json(text: Optional[str]) -> Tuple[Any, Optional[str]]:
    if text is None:
        return {}, None
    try:
        data = json.loads(text)
    except ValueError as exc:
        return None, str(exc)
    if _has_nonfinite(data):
        return None, "it holds a number JSON cannot write back (such as 1e400 or Infinity)"
    return data, None


def _dump_json(data: Any, original: Optional[str]) -> str:
    """Serialise keeping the original file's indent, line endings and trailing newline."""
    indent = 2  # type: Any
    separators = None
    trailing = True
    crlf = False
    if original:
        m = re.match(r"\s*[\{\[]\s*\r?\n([ \t]+)\S", original)
        if m:
            indent = "\t" if "\t" in m.group(1) else len(m.group(1))
        elif "\n" not in original.strip():
            indent = None
            separators = (", ", ": ") if ": " in original else (",", ":")
        trailing = original.endswith("\n")
        crlf = "\r\n" in original
    out = json.dumps(data, indent=indent, ensure_ascii=False, separators=separators, allow_nan=False)
    # a lone surrogate (from a \\ud800 escape) cannot be written as UTF-8: keep it as the escape it came from
    out = re.sub("[\ud800-\udfff]", lambda m: "\\u{:04x}".format(ord(m.group())), out)
    if crlf:
        out = out.replace("\n", "\r\n")
    if trailing:
        out += "\r\n" if crlf else "\n"
    return out


def _blocked(path: Path, host: str, why: str, text: Optional[str]) -> Change:
    return Change(path, "blocked: {}".format(why), text, text, kind="blocked", host=host)


def _json_object(path: Path, host: str, pending) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[Change]]:
    try:
        text = _read_text(path, pending)
    except ValueError as exc:
        return None, None, _blocked(path, host, str(exc), None)
    data, err = _parse_json(text)
    if err is not None:
        return None, text, _blocked(path, host, "{} is not valid JSON ({}); refusing to rewrite it".format(path, err), text)
    if not isinstance(data, dict):
        return None, text, _blocked(path, host, "{} does not contain a JSON object".format(path), text)
    return data, text, None


# ---------------------------------------------------------------- receipts

def load_receipts(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Dict[str, Any]:
    """``receipts.json`` as a dict; ``projections.<host>.<name>`` holds the last entry Optimax wrote."""
    path = rt.receipts_path(env, home)
    data = {}  # type: Dict[str, Any]
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        pass
    projections = data.get("projections")
    if not isinstance(projections, dict):
        projections = {}
    for host in ("claude", "codex"):
        if not isinstance(projections.get(host), dict):
            projections[host] = {}
        # an entry that is not an object (null counts as none) is no receipt: it cannot describe a projection
        projections[host] = {name: entry for name, entry in projections[host].items() if isinstance(entry, dict)}
    data["projections"] = projections
    data.setdefault("schema", 1)
    return data


def _receipt_shape_ok(data: Dict[str, Any]) -> bool:
    """Whether ``projections`` (when present) is an object, so is each host bucket in it, and each entry in a bucket is an
    object or null (a missing key is fine)."""
    projections = data.get("projections")
    if projections is None:
        return "projections" not in data
    if not isinstance(projections, dict):
        return False
    buckets = [projections[host] for host in ("claude", "codex") if host in projections]
    return all(isinstance(bucket, dict) and all(entry is None or isinstance(entry, dict) for entry in bucket.values())
               for bucket in buckets)


def backup_corrupt_receipts(env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Optional[Path]:
    """Move an unreadable or wrongly shaped ``receipts.json`` aside (``receipts.json.corrupt-<time>``) so the next
    write does not destroy it; returns the backup path, or None when the file is absent or fine."""
    path = rt.receipts_path(env, home)
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        loaded = json.loads(raw.decode("utf-8"))
        if isinstance(loaded, dict) and _receipt_shape_ok(loaded):
            return None
    except (ValueError, UnicodeDecodeError):
        pass
    stamp = time.strftime("%Y%m%d%H%M%S")
    for attempt in range(1000):
        backup = path.with_name("receipts.json.corrupt-{}{}".format(stamp, "" if attempt == 0 else "-{}".format(attempt)))
        if not backup.exists():
            break
    try:
        os.replace(str(path), str(backup))
    except OSError:
        return None
    return backup


def record_receipts(receipts: Iterable[Tuple[str, str, Optional[Dict[str, Any]]]],
                    env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None) -> Path:
    backup_corrupt_receipts(env, home)
    data = load_receipts(env, home)
    for host, name, entry in receipts:
        bucket = data["projections"].setdefault(host, {})
        if entry is None:
            bucket.pop(name, None)
        else:
            bucket[name] = copy.deepcopy(entry)
    path = rt.receipts_path(env, home)
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", default_mode=0o600)
    return path


# ---------------------------------------------------------------- MCP projection decisions

def _managed_keys(desired: Mapping[str, Any], recorded: Optional[Mapping[str, Any]]) -> set:
    keys = {"command", "args", "env"} | set(desired)
    if recorded:
        keys |= set(recorded)
    return keys


def _view(entry: Optional[Mapping[str, Any]], keys: Iterable[str]) -> Dict[str, Any]:
    out = {}  # type: Dict[str, Any]
    if not isinstance(entry, Mapping):
        return out
    for key in keys:
        if key in entry and not (key == "env" and not entry[key]):
            out[key] = json.loads(json.dumps(entry[key], default=str))  # a TOML date or time compares as text
    return out


def _decide(current: Any, desired: Mapping[str, Any], recorded: Optional[Mapping[str, Any]], adopt: bool) -> str:
    """add | same | record | update | adopt | drift  (``same`` = identical and already recorded)."""
    if current is None:
        return "add"
    if not isinstance(current, Mapping):
        return "adopt" if adopt else "drift"
    keys = _managed_keys(desired, recorded)
    cur, want = _view(current, keys), _view(desired, keys)
    # extra env variables on an entry (user-added, or carried over from a folded alias) are not drift
    if isinstance(cur.get("env"), dict):
        wanted_env = want.get("env") if isinstance(want.get("env"), dict) else {}
        trimmed = {k: v for k, v in cur["env"].items() if k in wanted_env}
        if trimmed:
            cur["env"] = trimmed
        else:
            del cur["env"]
    if cur == want:
        return "same" if recorded == dict(desired) else "record"
    if recorded is not None and cur == _view(recorded, keys):
        return "update"
    return "adopt" if adopt else "drift"


def _merged_entry(current: Mapping[str, Any], desired: Mapping[str, Any], recorded: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    out = dict(current)
    for key in _managed_keys(desired, recorded):
        if key == "env" and isinstance(current.get("env"), dict):
            merged = dict(current["env"])
            merged.update(desired.get("env") or {})
            out["env"] = merged
        elif key in desired:
            out[key] = copy.deepcopy(desired[key])
        else:
            out.pop(key, None)
    return out


def _redacted(entry: Any) -> Any:
    """``entry`` with its env values, header values and secret-looking args hidden (variable, header and option names
    stay), so a secret never reaches plan or doctor output."""
    if not isinstance(entry, Mapping):
        return entry
    out = dict(entry)
    for table in stack_redact.VALUE_TABLES:
        if isinstance(entry.get(table), Mapping):
            out[table] = {key: stack_redact.REDACTED for key in entry[table]}
    if isinstance(entry.get("args"), (list, tuple)):
        out["args"] = stack_redact.mask_args(entry["args"])
    if isinstance(entry.get("url"), str):
        out["url"] = stack_redact.mask_url(entry["url"])
    return out


def _hidden_differences(current: Any, desired: Any) -> List[str]:
    """Names (never values) of the hidden settings that differ between two entries: ``env KEY`` and ``headers NAME`` for
    a value in both that differs, ``args`` when a hidden argument value differs and ``url`` when a hidden part of the
    URL differs (only the hidden parts are compared: a host-only change shows in the redacted views). The redacted
    views alone show them equal."""
    if not isinstance(current, Mapping) or not isinstance(desired, Mapping):
        return []
    found = []  # type: List[str]
    for table in stack_redact.VALUE_TABLES:
        now, want = current.get(table), desired.get(table)
        if isinstance(now, Mapping) and isinstance(want, Mapping):
            found.extend("{} {}".format(table, key) for key in now if key in want and now[key] != want[key])
    now, want = current.get("args"), desired.get("args")
    if isinstance(now, (list, tuple)) and isinstance(want, (list, tuple)):
        if stack_redact.split_args(now)[1] != stack_redact.split_args(want)[1]:
            found.append("args")
    now, want = current.get("url"), desired.get("url")
    if isinstance(now, str) and isinstance(want, str):
        if stack_redact.url_secrets(now) != stack_redact.url_secrets(want):
            found.append("url")
    return found


def _drift(path: Path, host: str, name: str, current: Any, desired: Mapping[str, Any], text: Optional[str]) -> Change:
    differing = _hidden_differences(current, desired)
    return Change(path, "drift: {} MCP entry '{}' differs from the Optimax projection (current {}; wanted {}{}); "
                        "left unchanged - pass adopt=True to overwrite it".format(
                            host, name, json.dumps(_redacted(current), sort_keys=True, default=str),
                            json.dumps(_redacted(desired), sort_keys=True, default=str),
                            "; hidden values differ: " + ", ".join(differing) if differing else ""),
                  text, text, kind="drift", host=host, name=name)


# ---------------------------------------------------------------- Claude MCP

def native_connect_entry(name: str, current: Any) -> bool:
    """True when ``current`` is the registration that the tool's own ``connect`` command writes and that launches the
    same server as the Optimax projection, so both hosts accept it as-is (never drift, never overwritten). agentmemory
    writes ``npx [-y] @agentmemory/mcp`` (Claude adds ``${VAR:-default}`` env placeholders; its env is not compared,
    as for Context Mode). Context Mode's own Codex entry is accepted separately (``_cm_native_codex_entry``)."""
    if name != "agentmemory" or not isinstance(current, Mapping):
        return False
    command, args = current.get("command"), current.get("args")
    if not isinstance(command, str) or command.replace("\\", "/").rsplit("/", 1)[-1] != "npx":
        return False
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return False
    return (args[1:] if args[:1] == ["-y"] else args) == ["@agentmemory/mcp"]


_LEANCTX_NAMES = ("lean-ctx", "lean-ctx-standalone", "lean-ctx-bin")
_LEANCTX_VERSIONED = ("lean-ctx@", "lean-ctx-bin@")


def _alias_is_tool(canon: str, alias: str, entry: Any) -> bool:
    """True when an alias-named entry really launches the tool it is an alias of (never fold an unrelated server)."""
    if not isinstance(entry, Mapping):
        return False
    if canon == "context-mode":
        return _is_cm_server(alias, entry)
    program = _program_name(entry.get("command"))
    args = [a for a in entry.get("args", []) if isinstance(a, str)] if isinstance(entry.get("args"), list) else []
    if canon == "leanctx":
        # exactly: the lean-ctx or lean-ctx-standalone binary, lean-ctx@<version>, or the lean-ctx-bin npm package (any
        # version, what the installer's npm fallback installs); no scoped package and no other lean-ctx-* name
        first = [a for a in args if not a.startswith("-")][:1]  # a scoped package (@acme/...) is someone else's
        names = [program] + [os.path.basename(a.replace("\\", "/")).lower() for a in first if not a.startswith("@")]
        return any(n in _LEANCTX_NAMES or n.startswith(_LEANCTX_VERSIONED) for n in names if n)
    return True


def _fold_entry(canonical: Mapping[str, Any], alias: Mapping[str, Any]) -> Dict[str, Any]:
    """Carry an alias entry's env and options into the canonical entry; canonical values win."""
    out = copy.deepcopy(dict(canonical))
    for key, value in alias.items():
        if key in ("command", "args"):
            continue
        if key == "env" and isinstance(value, dict):
            env = dict(value)
            env.update(out.get("env") if isinstance(out.get("env"), dict) else {})
            out["env"] = env
        elif key not in out:
            out[key] = copy.deepcopy(value)
    return out


def plan_claude_mcp(entries: Mapping[str, Mapping[str, Any]], home: Optional[Any] = None,
                    env: Optional[Mapping[str, str]] = None, adopt: bool = False,
                    pending: Optional[Mapping[str, str]] = None) -> List[Change]:
    path = claude_json_path(home, env)
    data, text, blocked = _json_object(path, "claude", pending)
    if blocked is not None:
        return [blocked]
    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        return [_blocked(path, "claude", "mcpServers in {} is not an object".format(path), text)]
    recorded = load_receipts(env, home)["projections"]["claude"]
    new_servers = copy.deepcopy(servers)
    notes, receipts, drifts = [], [], []  # type: List[str], list, List[Change]
    drifting = set()  # canonical entries that are left unchanged: nothing may be folded into them
    for name, desired in entries.items():
        if native_connect_entry(name, servers.get(name)):
            continue  # agentmemory's own `connect` entry: accepted as is (no drift, no overwrite, no receipt)
        action = _decide(servers.get(name), desired, recorded.get(name), adopt)
        if action == "drift":
            drifting.add(name)
            drifts.append(_drift(path, "claude", name, servers.get(name), desired, text))
        elif action == "add":
            new_servers[name] = copy.deepcopy(dict(desired))
            notes.append("add mcpServers.{}".format(name))
        elif action in ("update", "adopt"):
            new_servers[name] = _merged_entry(servers[name], desired, recorded.get(name)) \
                if isinstance(servers.get(name), dict) else copy.deepcopy(dict(desired))
            notes.append("{} mcpServers.{}".format("adopt" if action == "adopt" else "update", name))
        if action in ("add", "update", "adopt", "record"):
            receipts.append(("claude", name, copy.deepcopy(dict(desired))))
    for alias, canon in ALIASES.items():
        if canon not in entries or canon in drifting:
            continue  # only registrations being projected are folded; a retired tool's entries are left alone
        if alias in new_servers and canon in new_servers and isinstance(new_servers[alias], dict) \
                and isinstance(new_servers[canon], dict) and _alias_is_tool(canon, alias, new_servers[alias]):
            new_servers[canon] = _fold_entry(new_servers[canon], new_servers[alias])
            del new_servers[alias]
            notes.append("fold duplicate mcpServers.{} into {} (env and options carried over)".format(alias, canon))
    changes = []  # type: List[Change]
    if new_servers != servers or receipts:
        new = copy.deepcopy(data)
        new["mcpServers"] = new_servers
        after = _dump_json(new, text) if (new != data or text is None) else text
        changes.append(Change(path, "; ".join(notes) or "record existing MCP projections", text, after,
                              host="claude", receipts=receipts))
    return changes + drifts


# ---------------------------------------------------------------- hook identity

def _command_identity(command: Any) -> Tuple[Optional[str], List[str]]:
    """(program basename, args) of a hook command; env-var prefixes are ignored."""
    if not isinstance(command, str) or not command.strip():
        return None, []
    try:
        tokens = shlex.split(command, posix=not re.search(r"(^|\s|\")[A-Za-z]:\\", command))
    except ValueError:
        tokens = command.split()
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens.pop(0)
    if not tokens:
        return None, []
    program = os.path.basename(tokens[0].strip("\"'").replace("\\", "/")).lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        if program.endswith(suffix):
            program = program[: -len(suffix)]
    return program, tokens[1:]


def _hook_is(hook: Any, program: str, lead: Sequence[str]) -> bool:
    if not isinstance(hook, dict):
        return False
    if program == "*":  # a script-named hook: some word of the command ends with the script path, exactly
        command = hook.get("command")
        if not isinstance(command, str):
            return False
        command = command.replace("\\", "/")
        try:
            words = shlex.split(command)
        except ValueError:
            words = command.split()
        words = [w.strip("\"'") for w in words]
        return all(any(w == token or w.endswith("/" + token) for w in words) for token in lead)
    prog, args = _command_identity(hook.get("command"))
    return prog == program and tuple(args[:len(lead)]) == tuple(lead)


def _hook_in(hook: Any, specs: Sequence[Tuple[str, Sequence[str]]]) -> bool:
    return any(_hook_is(hook, program, lead) for program, lead in specs)


def _matches_bash(matcher: Any) -> bool:
    if matcher is None or matcher in ("", "*"):
        return True
    if not isinstance(matcher, str):
        return False
    try:
        return re.fullmatch(matcher, "Bash") is not None
    except re.error:
        return False


def _group_hooks(group: Any) -> List[Any]:
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return hooks if isinstance(hooks, list) else []


def _strip_hooks(events: Dict[str, Any], specs: Sequence[Tuple[str, Sequence[str]]]) -> List[str]:
    """Remove hooks matching ``specs`` from every event; drop groups/events emptied by that."""
    removed = []  # type: List[str]
    for event in list(events):
        groups = events[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        touched = False
        for group in groups:
            hooks = _group_hooks(group)
            keep = [h for h in hooks if not _hook_in(h, specs)]
            if len(keep) != len(hooks):
                touched = True
                removed.extend(str(h.get("command")) for h in hooks if _hook_in(h, specs))
                if not keep:
                    continue
                group = dict(group)
                group["hooks"] = keep
            kept_groups.append(group)
        if touched:
            if kept_groups:
                events[event] = kept_groups
            else:
                del events[event]
    return removed


# ---------------------------------------------------------------- Claude hooks

def plan_claude_hooks(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                      pending: Optional[Mapping[str, str]] = None, ensure_rtk: bool = True,
                      remove_leanctx: bool = True) -> List[Change]:
    path = claude_settings_path(home, env)
    data, text, blocked = _json_object(path, "claude", pending)
    if blocked is not None:
        return [blocked]
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        return [_blocked(path, "claude", "hooks in {} is not an object".format(path), text)]
    if isinstance(hooks, dict) and hooks.get("PreToolUse") is not None and not isinstance(hooks["PreToolUse"], list):
        return [_blocked(path, "claude", "hooks.PreToolUse in {} is not a list".format(path), text)]
    new = copy.deepcopy(data)
    if new.get("hooks") is None and (hooks is not None or ensure_rtk):
        new["hooks"] = {}  # an absent key and an explicit null both mean "no hooks yet"
    events = new["hooks"] if new.get("hooks") is not None else {}
    notes = []  # type: List[str]
    if remove_leanctx and events:
        for command in _strip_hooks(events, CLAUDE_REMOVE_ALL):
            notes.append("remove conflicting hook '{}'".format(command))
    if ensure_rtk:
        if events.get("PreToolUse") is None:
            events["PreToolUse"] = []  # an explicit null means "no PreToolUse hooks yet"
        pre = events["PreToolUse"]
        is_rtk = lambda h: _hook_is(h, "rtk", RTK_CLAUDE_ARGS)

        def bash_groups() -> List[int]:
            return [i for i, g in enumerate(pre) if isinstance(g, dict) and _matches_bash(g.get("matcher"))]

        first = bash_groups()[0] if bash_groups() else None
        if first is None or not any(is_rtk(h) for h in _group_hooks(pre[first])):
            moved = None  # reuse an existing RTK hook object (keeps its timeout etc.) when one is misplaced
            for i in reversed(bash_groups()):
                group_hooks = _group_hooks(pre[i])
                found = [h for h in group_hooks if is_rtk(h)]
                if found:
                    moved = found[0]
                    rest = [h for h in group_hooks if not is_rtk(h)]
                    if rest:
                        pre[i] = dict(pre[i], hooks=rest)
                    else:
                        del pre[i]
            hook = moved if moved is not None else {"type": "command", "command": "rtk hook claude"}
            slots = bash_groups()
            pre.insert(slots[0] if slots else 0, {"matcher": "Bash", "hooks": [hook]})
            notes.append("{} 'rtk hook claude' as the first Bash PreToolUse group".format(
                "move" if moved is not None else "add"))
    if not notes:
        return []
    return [Change(path, "; ".join(notes), text, _dump_json(new, text), host="claude")]


# ---------------------------------------------------------------- Claude plugin

def plan_claude_plugin(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                       disable_cm_plugin: bool = False, mcp_present: Optional[bool] = None,
                       pending: Optional[Mapping[str, str]] = None,
                       drifting: Iterable[str] = ()) -> List[Change]:
    """Disable the Context Mode Claude plugin (opt-in) once the shared MCP entry is in use, and any
    enabled ``lean-ctx@*`` Claude plugin (lean-ctx's updater can re-enable it).

    ``drifting`` names the shared MCP entries (``leanctx``, ``context-mode``) that this run leaves unchanged because
    they differ from the Optimax projection: a plugin is not disabled in favour of an entry that stays as it is."""
    if not disable_cm_plugin:
        return []
    path = claude_settings_path(home, env)
    data, text, blocked = _json_object(path, "claude", pending)
    if blocked is not None:
        return [blocked]
    plugins = data.get("enabledPlugins")
    if not isinstance(plugins, dict):
        return []
    targets = [k for k, v in plugins.items() if str(k).startswith(LEANCTX_PLUGIN_PREFIX) and v is True]
    infos = []  # type: List[Change]
    cj, _, bad = _json_object(claude_json_path(home, env), "claude", pending)
    servers = cj.get("mcpServers") if cj and not bad else None
    servers = servers if isinstance(servers, dict) else {}
    drifting = set(drifting)
    if targets and "leanctx" in drifting:
        infos.append(Change(path, "info: not disabling {} because the 'leanctx' MCP entry in ~/.claude.json differs from "
                                  "the Optimax projection and is left unchanged (adopt it to let the plugin be disabled)"
                                  .format(", ".join(targets)), text, text, kind="info", host="claude"))
        targets = []
    elif targets and "leanctx" not in servers:
        # the plugin is what serves lean-ctx until the shared 'leanctx' entry exists: disabling it first would leave none
        infos.append(Change(path, "info: not disabling {} because the shared 'leanctx' MCP entry is not present in "
                                  "~/.claude.json".format(", ".join(targets)), text, text, kind="info", host="claude"))
        targets = []
    if plugins.get(CM_PLUGIN) is True:
        if mcp_present is None:
            mcp_present = "context-mode" in servers
        if mcp_present and "context-mode" in drifting:
            infos.append(Change(path, "info: not disabling {} because the 'context-mode' MCP entry in ~/.claude.json "
                                      "differs from the Optimax projection and is left unchanged (adopt it to let the "
                                      "plugin be disabled)".format(CM_PLUGIN), text, text, kind="info", host="claude"))
        elif mcp_present:
            targets.insert(0, CM_PLUGIN)
        else:
            infos.append(Change(path, "info: not disabling {} because the shared 'context-mode' MCP entry is not "
                                      "present in ~/.claude.json".format(CM_PLUGIN), text, text, kind="info", host="claude"))
    if not targets:
        return infos
    new = copy.deepcopy(data)
    for key in targets:
        new["enabledPlugins"][key] = False
    return [Change(path, "disable Claude plugin{} {} (the shared MCP entries replace {})".format(
        "s" if len(targets) > 1 else "", ", ".join(targets), "them" if len(targets) > 1 else "it"),
        text, _dump_json(new, text), host="claude")] + infos


# ---------------------------------------------------------------- Codex MCP

def _cm_native_codex_entry(current: Any, desired: Mapping[str, Any]) -> bool:
    """True for the entry ``context-mode setup --agents codex`` writes itself: ``node <pkg>/server.mjs
    --agent codex`` from a context-mode package. It is a valid Context Mode registration, not drift."""
    if not isinstance(current, Mapping) or not isinstance(desired.get("args"), list) \
            or desired["args"][-2:] != ["--agent", "codex"]:
        return False
    args = current.get("args")
    if not isinstance(args, list) or len(args) < 3 or not all(isinstance(a, str) for a in args):
        return False
    script = args[0].replace("\\", "/")
    return (script.endswith("/server.mjs") and "context-mode" in script.split("/")[:-1]
            and args[1:3] == ["--agent", "codex"] and isinstance(current.get("command"), str))


def plan_codex_mcp(entries: Mapping[str, Mapping[str, Any]], home: Optional[Any] = None,
                   env: Optional[Mapping[str, str]] = None, adopt: bool = False,
                   pending: Optional[Mapping[str, str]] = None) -> List[Change]:
    path = codex_config_path(home, env)
    try:
        original = _read_text(path, pending)
    except ValueError as exc:
        return [_blocked(path, "codex", str(exc), None)]
    text = original or ""
    recorded = load_receipts(env, home)["projections"]["codex"]
    notes, receipts, drifts = [], [], []  # type: List[str], list, List[Change]
    drifting = set()  # canonical tables that are left unchanged: nothing may be folded into them
    try:
        for name, desired in entries.items():
            current = stack_toml.get_server(text, name)
            if name == "context-mode" and _cm_native_codex_entry(current, desired):
                continue
            if native_connect_entry(name, current):
                continue  # agentmemory's own `connect` entry: accepted as is, as on Claude
            action = _decide(current, desired, recorded.get(name), adopt)
            if action == "drift":
                drifting.add(name)
                drifts.append(_drift(path, "codex", name, current, desired, original))
            elif action in ("add", "update", "adopt"):
                keys = _managed_keys(desired, recorded.get(name))
                cur = current or {}
                stale = [k for k in keys if k in cur and k not in desired and k != "env"]
                text = stack_toml.set_server(text, name, dict(desired), remove_keys=stale)
                notes.append("{} [mcp_servers.{}]".format({"add": "add", "update": "update", "adopt": "adopt"}[action], name))
            if action in ("add", "update", "adopt", "record"):
                receipts.append(("codex", name, copy.deepcopy(dict(desired))))
        for alias, canon in ALIASES.items():
            if canon not in entries or canon in drifting:
                continue
            alias_cfg = stack_toml.get_server(text, alias)
            canon_cfg = stack_toml.get_server(text, canon)
            if alias_cfg is not None and canon_cfg is not None and _alias_is_tool(canon, alias, alias_cfg):
                carry = {k: v for k, v in alias_cfg.items()
                         if k not in ("command", "args", "env") and k not in canon_cfg and not isinstance(v, dict)}
                alias_env = alias_cfg.get("env") if isinstance(alias_cfg.get("env"), dict) else {}
                canon_env = canon_cfg.get("env") if isinstance(canon_cfg.get("env"), dict) else {}
                extra_env = {k: v for k, v in alias_env.items() if k not in canon_env}
                if extra_env:
                    carry["env"] = extra_env
                if carry:
                    text = stack_toml.set_server(text, canon, carry)
                text = stack_toml.remove_server(text, alias)
                notes.append("fold duplicate [mcp_servers.{}] into {} (env and options carried over)".format(alias, canon))
    except stack_toml.TomlEditError as exc:
        return [_blocked(path, "codex", "{}: {}".format(path, exc), original)]
    changes = []  # type: List[Change]
    if text != (original or "") or receipts:
        changes.append(Change(path, "; ".join(notes) or "record existing MCP projections", original,
                              text if text != (original or "") else original, host="codex", receipts=receipts))
    return changes + drifts


# ---------------------------------------------------------------- Codex hooks

def plan_codex_hooks(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                     pending: Optional[Mapping[str, str]] = None, ensure_rtk: bool = True,
                     remove_leanctx: bool = True) -> List[Change]:
    path = codex_hooks_path(home, env)
    data, text, blocked = _json_object(path, "codex", pending)
    if blocked is not None:
        return [blocked]
    if data.get("hooks") is not None and not isinstance(data["hooks"], dict):
        return [_blocked(path, "codex", "hooks in {} is not an object".format(path), text)]
    new = copy.deepcopy(data)
    wrapped = isinstance(new.get("hooks"), dict) or not any(isinstance(v, list) for v in new.values())
    if wrapped and not isinstance(new.get("hooks"), dict):
        new["hooks"] = {}
    events = new["hooks"] if wrapped else new
    notes = []  # type: List[str]
    if remove_leanctx:
        for command in _strip_hooks(events, CODEX_REMOVE):
            notes.append("remove conflicting hook '{}'".format(command))
    if ensure_rtk:
        if events.get("PreToolUse") is None:
            events["PreToolUse"] = []  # an explicit null means "no PreToolUse hooks yet"
        pre = events["PreToolUse"]
        if not isinstance(pre, list):
            return [_blocked(path, "codex", "PreToolUse in {} is not a list".format(path), text)]
        if not any(_hook_is(h, "rtk", RTK_CODEX_ARGS) for g in pre for h in _group_hooks(g)):
            pre.append({"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook codex"}]})
            notes.append("append 'rtk hook codex' PreToolUse group for Bash")
    if not notes:
        return []
    change = Change(path, "; ".join(notes), text, _dump_json(new, text), host="codex")
    return [change, Change(path, "info: " + RETRUST_NOTE, text, text, kind="info", host="codex")]


# ---------------------------------------------------------------- retiring RTK and Context Mode

def _is_cm_name(name: Any) -> bool:
    """``context-mode``, ``context_mode`` and the ``user-context-mode`` alias: every key that means Context Mode."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower()) in ("contextmode", "usercontextmode")


_PROGRAM_SUFFIXES = (".exe", ".cmd", ".bat", ".ps1")
_PACKAGE_RUNNERS = ("npx", "bunx", "pnpx")
_SCRIPT_RUNNERS = ("node", "nodejs", "bun", "deno")


def _program_name(command: Any) -> str:
    """Lower-cased basename of an executable path, without a Windows launcher suffix."""
    if not isinstance(command, str) or not command.strip():
        return ""
    program = os.path.basename(command.strip().strip("\"'").replace("\\", "/")).lower()
    for suffix in _PROGRAM_SUFFIXES:
        if program.endswith(suffix):
            return program[: -len(suffix)]
    return program


def _is_cm_server(name: Any, entry: Any) -> bool:
    """A server registration that launches Context Mode, whatever its key: its PROGRAM is ``context-mode``, a package
    runner (``npx -y context-mode``) starts that package, or Node runs its ``context-mode/server.mjs``.  An argument
    that merely ends in the name (``python3 /srv/tools/context-mode``) does not make a server Context Mode."""
    if _is_cm_name(name):
        return True
    if not isinstance(entry, Mapping):
        return False
    program = _program_name(entry.get("command"))
    args = [a for a in entry.get("args", []) if isinstance(a, str)] if isinstance(entry.get("args"), list) else []
    if program == "context-mode":
        return True
    if program in _PACKAGE_RUNNERS:
        package = next((a for a in args if not a.startswith("-")), "")
        return package == "context-mode" or package.startswith("context-mode@")
    if program in _SCRIPT_RUNNERS:
        return any(a.replace("\\", "/").endswith("/context-mode/server.mjs") for a in args)
    return False


GRAPHIFY_REGISTRATION_HEADING = "# graphify"
GRAPHIFY_REGISTRATION_BULLET = "- **graphify** (`"  # the bullet `graphify install` writes under the heading
GRAPHIFY_VERSION_STAMP = ".graphify_version"  # `graphify install` stamps every skill copy it writes


def _is_graphify_server(name: Any, entry: Any) -> bool:
    """A server registration that launches Graphify's MCP server: the key ``graphify`` or a ``graphify-mcp`` program."""
    if str(name).strip().lower() == "graphify":
        return True
    return isinstance(entry, Mapping) and _program_name(entry.get("command")) in ("graphify-mcp", "graphify")


def _retired_server(name: Any, entry: Any, tools: Iterable[str] = rt.RETIRED_TOOLS) -> Optional[str]:
    """The retired tool an MCP registration launches (``context_mode`` or ``graphify``), else None."""
    tools = tuple(tools)
    if "context_mode" in tools and _is_cm_server(name, entry):
        return "context_mode"
    if "graphify" in tools and _is_graphify_server(name, entry):
        return "graphify"
    return None


def _graphify_sections(text: str) -> List[Tuple[int, int]]:
    """Line spans ``[start, end)`` of each exact ``# graphify`` H1 section (it runs to the next H1)."""
    lines = text.split("\n")
    spans = []  # type: List[Tuple[int, int]]
    for start, line in enumerate(lines):
        if line.strip() == GRAPHIFY_REGISTRATION_HEADING:
            end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("# ")), len(lines))
            spans.append((start, end))
    return spans


def strip_graphify_registration(text: Optional[str]) -> Optional[str]:
    """``text`` without the skill registration `graphify install` wrote into a CLAUDE.md, or None when there is none
    to remove.  Only a ``# graphify`` section that carries graphify's own bullet goes; a file that also holds a
    hand-written ``# graphify`` section is left as it is (None), as `graphify uninstall` does."""
    if not text or GRAPHIFY_REGISTRATION_HEADING not in text:
        return None
    lines = text.split("\n")
    spans = _graphify_sections(text)
    written = [any(l.startswith(GRAPHIFY_REGISTRATION_BULLET) for l in lines[a + 1:b]) for a, b in spans]
    if not spans or not all(written):
        return None
    for start, end in reversed(spans):
        del lines[start:end]
    out = "\n".join(lines)
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    return out.strip("\n") + "\n" if out.strip() else ""


def graphify_skill_files(host_dir: Path) -> List[Path]:
    """The files of the Graphify skill copy `graphify install` wrote under ``<host_dir>/skills/graphify`` (it stamps
    each copy with ``.graphify_version``); empty when there is none or the folder is not graphify's own."""
    root = Path(host_dir) / "skills" / "graphify"
    try:
        if root.is_symlink() or not root.is_dir() or not (root / GRAPHIFY_VERSION_STAMP).is_file():
            return []
        return sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink())
    except OSError:
        return []


def _plan_graphify_files(host: str, host_dir: Path, pending: Optional[Mapping[str, str]]) -> List[Change]:
    """Delete the Graphify skill copy in ``host_dir`` and (Claude) its CLAUDE.md registration."""
    changes = []  # type: List[Change]
    for path in graphify_skill_files(host_dir):
        try:
            before = _read_text(path, pending)
        except ValueError as exc:
            changes.append(_blocked(path, host, str(exc), None))
            continue
        changes.append(Change(path, "delete the Graphify skill file {}".format(path), before, None, kind="delete",
                              host=host))
    if host == "claude":
        md = Path(host_dir) / "CLAUDE.md"
        try:
            text = _read_text(md, pending)
        except ValueError as exc:
            return changes + [_blocked(md, host, str(exc), None)]
        cleaned = strip_graphify_registration(text)
        if cleaned is not None:
            changes.append(Change(md, "remove the Graphify skill registration (`# graphify` section) from {}".format(md),
                                  text, cleaned, host=host))
    return changes


def _retire_hook_specs(table: Mapping[str, Any], tools: Iterable[str]) -> List[Tuple[str, Sequence[str]]]:
    specs = []  # type: List[Tuple[str, Sequence[str]]]
    for tool in tools:
        specs.extend(table.get(tool, ()))
    return specs


def plan_retire_claude(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                       tools: Sequence[str] = rt.RETIRED_TOOLS, disable_cm_plugin: bool = False,
                       pending: Optional[Mapping[str, str]] = None) -> List[Change]:
    """Unwire the retired tools from Claude Code: their hook entries (siblings stay), the Context Mode MCP
    registrations in ``~/.claude.json`` and ``settings.json``, and (opt-in) an enabled Context Mode plugin."""
    changes = []  # type: List[Change]
    tools = tuple(tools)
    cj_path = claude_json_path(home, env)
    if "context_mode" in tools or "graphify" in tools:
        data, text, blocked = _json_object(cj_path, "claude", pending)
        if blocked is not None:
            if text is not None or cj_path.exists():
                changes.append(blocked)
        else:
            servers = data.get("mcpServers")
            found = [(n, _retired_server(n, e, tools)) for n, e in servers.items()] if isinstance(servers, dict) else []
            doomed = [(n, t) for n, t in found if t]
            if doomed:
                new = copy.deepcopy(data)
                for name, _ in doomed:
                    del new["mcpServers"][name]
                labels = sorted({"Context Mode" if t == "context_mode" else "Graphify" for _, t in doomed})
                receipts = [("claude", rt.MCP_NAMES[t], None) for t in sorted({t for _, t in doomed})]
                changes.append(Change(cj_path, "remove {} MCP server{} {} from ~/.claude.json".format(
                    " and ".join(labels), "s" if len(doomed) > 1 else "", ", ".join(n for n, _ in doomed)), text,
                    _dump_json(new, text), host="claude", receipts=receipts))
    if "graphify" in tools:
        changes.extend(_plan_graphify_files("claude", claude_dir(home, env), pending))
    path = claude_settings_path(home, env)
    data, text, blocked = _json_object(path, "claude", pending)
    if blocked is not None:
        if text is not None or path.exists():
            changes.append(blocked)
        return changes
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        return changes + [_blocked(path, "claude", "hooks in {} is not an object".format(path), text)]
    new = copy.deepcopy(data)
    notes = []  # type: List[str]
    if isinstance(new.get("hooks"), dict):
        for command in _strip_hooks(new["hooks"], _retire_hook_specs(RETIRE_CLAUDE_HOOKS, tools)):
            notes.append("remove retired hook '{}'".format(command))
    infos = []  # type: List[Change]
    servers = new.get("mcpServers")
    doomed = [(n, _retired_server(n, e, tools)) for n, e in servers.items()] if isinstance(servers, dict) else []
    for name, tool in doomed:
        if tool:
            del servers[name]
            notes.append("remove {} MCP server '{}' from settings.json".format(
                "Context Mode" if tool == "context_mode" else "Graphify", name))
    if "context_mode" in tools:
        plugins = new.get("enabledPlugins")
        if isinstance(plugins, dict) and plugins.get(CM_PLUGIN) is True:
            if disable_cm_plugin:
                plugins[CM_PLUGIN] = False
                notes.append("disable Claude plugin {}".format(CM_PLUGIN))
            else:
                infos.append(Change(path, "info: the Claude plugin {} is enabled and would keep Context Mode running; "
                                          "re-run with --opt-in disable_cm_plugin to disable it".format(CM_PLUGIN),
                                    text, text, kind="info", host="claude"))
    if notes:
        changes.append(Change(path, "; ".join(notes), text, _dump_json(new, text), host="claude"))
    return changes + infos


def plan_retire_codex(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                      tools: Sequence[str] = rt.RETIRED_TOOLS,
                      pending: Optional[Mapping[str, str]] = None) -> List[Change]:
    """Unwire the retired tools from Codex: ``rtk hook codex``, Context Mode's six ``hook.mjs`` hooks in
    ``hooks.json`` (siblings stay) and its ``[mcp_servers.*]`` tables in ``config.toml``."""
    changes = []  # type: List[Change]
    tools = tuple(tools)
    path = codex_hooks_path(home, env)
    data, text, blocked = _json_object(path, "codex", pending)
    if blocked is not None:
        if text is not None or path.exists():
            changes.append(blocked)
    elif data:
        new = copy.deepcopy(data)
        wrapped = isinstance(new.get("hooks"), dict)
        events = new["hooks"] if wrapped else new
        removed = _strip_hooks(events, _retire_hook_specs(RETIRE_CODEX_HOOKS, tools))
        if removed:
            changes.append(Change(path, "; ".join("remove retired hook '{}'".format(c) for c in removed), text,
                                  _dump_json(new, text), host="codex"))
            changes.append(Change(path, "info: " + RETRUST_NOTE, text, text, kind="info", host="codex"))
    if "graphify" in tools:
        changes.extend(_plan_graphify_files("codex", codex_dir(home, env), pending))
    if "context_mode" in tools or "graphify" in tools:
        cfg = codex_config_path(home, env)
        try:
            original = _read_text(cfg, pending)
        except ValueError as exc:
            return changes + [_blocked(cfg, "codex", str(exc), None)]
        if original:
            try:
                tables = stack_toml.loads(original).get(stack_toml.ROOT)
                found = [(n, _retired_server(n, e, tools)) for n, e in tables.items()] if isinstance(tables, dict) else []
                doomed = [(n, t) for n, t in found if t]
                text2 = original
                for name, _ in doomed:
                    text2 = stack_toml.remove_server(text2, name)
            except stack_toml.TomlEditError as exc:
                return changes + [_blocked(cfg, "codex", "{}: {}".format(cfg, exc), original)]
            if doomed:
                labels = sorted({"Context Mode" if t == "context_mode" else "Graphify" for _, t in doomed})
                receipts = [("codex", rt.MCP_NAMES[t], None) for t in sorted({t for _, t in doomed})]
                changes.append(Change(cfg, "remove {} MCP table{} {} from config.toml".format(
                    " and ".join(labels), "s" if len(doomed) > 1 else "",
                    ", ".join("[mcp_servers.%s]" % n for n, _ in doomed)), original, text2, host="codex",
                    receipts=receipts))
    return changes


def plan_retire_all(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                    tools: Sequence[str] = rt.RETIRED_TOOLS, hosts: Sequence[str] = ("claude", "codex"),
                    disable_cm_plugin: bool = False) -> List[Change]:
    """Every host change that unwires ``tools`` (chained: later plans see earlier results)."""
    pending = {}  # type: Dict[str, str]
    changes = []  # type: List[Change]

    def collect(items: List[Change]) -> None:
        for item in items:
            if item.kind == "write" and item.after is not None:
                pending[str(item.path)] = item.after
        changes.extend(items)

    if "claude" in hosts:
        collect(plan_retire_claude(home, env, tools, disable_cm_plugin, pending))
    if "codex" in hosts:
        collect(plan_retire_codex(home, env, tools, pending))
    return changes


def _finding(tool: str, host: str, kind: str, path: Any, detail: str, scope: str = "user") -> Dict[str, Any]:
    return {"tool": tool, "host": host, "kind": kind, "path": str(path), "detail": detail, "scope": scope}


def _hook_findings(events: Mapping[str, Any], table: Mapping[str, Any], host: str, path: Any) -> List[Dict[str, Any]]:
    out = []  # type: List[Dict[str, Any]]
    for tool in rt.RETIRED_TOOLS:
        specs = table.get(tool, ())
        for event, groups in events.items():
            for grp in groups if isinstance(groups, list) else []:
                for hook in _group_hooks(grp):
                    if _hook_in(hook, specs):
                        out.append(_finding(tool, host, "hook", path, "{}: {}".format(event, hook.get("command"))))
    return out


def retired_wiring(home: Optional[Any] = None, hosts: Sequence[str] = ("claude", "codex"),
                   project: Optional[Any] = None, unreadable: Optional[List[Dict[str, str]]] = None,
                   env: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """Everything that still wires RTK, Context Mode or (since 0.7.7) Graphify on the selected hosts (read only).

    ``scope`` is ``user`` for what Optimax's wiring writes and ``retire`` removes, and ``project`` for registrations
    inside a project (``~/.claude.json`` projects, ``.mcp.json``) that are reported but never edited.  A config
    file that exists but cannot be read (no ``tomllib`` on Python < 3.11, invalid TOML, not UTF-8) is appended to
    ``unreadable`` as ``{"path", "reason"}`` when a list is passed: its wiring is then unknown, not absent.  This
    covers the Claude JSON files and the Codex hooks file as well as ``config.toml``."""
    found = []  # type: List[Dict[str, Any]]

    def load(path: Path, report: bool = True) -> Dict[str, Any]:
        try:
            data = json.loads(Path(path).read_bytes().decode("utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            if report and unreadable is not None:
                unreadable.append({"path": str(path), "reason": "cannot read it: {}".format(exc)})
            return {}
        if not isinstance(data, dict):
            if report and unreadable is not None:
                unreadable.append({"path": str(path), "reason": "it does not contain a JSON object"})
            return {}
        return data

    if "claude" in hosts:
        cj_path, settings_path = claude_json_path(home, env), claude_settings_path(home, env)
        cj, settings = load(cj_path), load(settings_path)
        for source, label in ((cj, cj_path), (settings, settings_path)):
            servers = source.get("mcpServers")
            for name, entry in (servers.items() if isinstance(servers, dict) else []):
                tool = _retired_server(name, entry)
                if tool:
                    found.append(_finding(tool, "claude", "mcp", label, "mcpServers.{}".format(name)))
        projects = cj.get("projects")
        for root, body in sorted(projects.items()) if isinstance(projects, dict) else []:
            servers = body.get("mcpServers") if isinstance(body, dict) else None
            for name, entry in (servers.items() if isinstance(servers, dict) else []):
                tool = _retired_server(name, entry)
                if tool:
                    found.append(_finding(tool, "claude", "mcp", cj_path,
                                          "projects[{}].mcpServers.{}".format(root, name), "project"))
        if project is not None:
            mcp = load(Path(project) / ".mcp.json", report=False)  # project scope: never decides the user-level state
            for name, entry in (mcp.get("mcpServers") or {}).items() if isinstance(mcp.get("mcpServers"), dict) else []:
                tool = _retired_server(name, entry)
                if tool:
                    found.append(_finding(tool, "claude", "mcp", Path(project) / ".mcp.json",
                                          "mcpServers.{}".format(name), "project"))
        found += _graphify_file_findings("claude", claude_dir(home, env))
        plugins = settings.get("enabledPlugins")
        if isinstance(plugins, dict) and plugins.get(CM_PLUGIN) is True:
            found.append(_finding("context_mode", "claude", "plugin", settings_path, "enabledPlugins.{}".format(CM_PLUGIN)))
        found += _hook_findings(_hooks_of(settings), RETIRE_CLAUDE_HOOKS, "claude", settings_path)
    if "codex" in hosts:
        hooks_path, cfg_path = codex_hooks_path(home, env), codex_config_path(home, env)
        found += _hook_findings(_hooks_of(load(hooks_path)), RETIRE_CODEX_HOOKS, "codex", hooks_path)
        found += _graphify_file_findings("codex", codex_dir(home, env))
        try:
            text = cfg_path.read_bytes().decode("utf-8")
        except FileNotFoundError:
            text = ""
        except (OSError, UnicodeDecodeError) as exc:
            text = ""
            if unreadable is not None:
                unreadable.append({"path": str(cfg_path), "reason": "cannot read it: {}".format(exc)})
        if text:
            try:
                tables = stack_toml.loads(text).get(stack_toml.ROOT)
            except stack_toml.TomlEditError as exc:
                tables = None
                if unreadable is not None:
                    unreadable.append({"path": str(cfg_path), "reason": str(exc)})
            for name, entry in (tables.items() if isinstance(tables, dict) else []):
                tool = _retired_server(name, entry)
                if tool:
                    found.append(_finding(tool, "codex", "mcp", cfg_path, "mcp_servers.{}".format(name)))
    return found


def _graphify_file_findings(host: str, host_dir: Path) -> List[Dict[str, Any]]:
    """The Graphify skill copy and (Claude) CLAUDE.md registration that `graphify install` left in ``host_dir``."""
    out = []  # type: List[Dict[str, Any]]
    if graphify_skill_files(host_dir):
        out.append(_finding("graphify", host, "skill", Path(host_dir) / "skills" / "graphify", "skill copy"))
    if host == "claude":
        md = Path(host_dir) / "CLAUDE.md"
        try:
            text = md.read_bytes().decode("utf-8") if md.is_file() else None
        except (OSError, UnicodeDecodeError):
            text = None
        if strip_graphify_registration(text) is not None:
            out.append(_finding("graphify", host, "instructions", md, "`# graphify` skill registration"))
    return out


def _hooks_of(data: Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(data.get("hooks"), dict):
        return data["hooks"]
    return {k: v for k, v in data.items() if isinstance(v, list)}


def context_mode_state(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """``registered`` (Context Mode is wired with some host at user scope, plugin included), ``absent`` or ``unknown``
    (a config file that could hold it cannot be read, and no registration was seen elsewhere)."""
    unreadable = []  # type: List[Dict[str, str]]
    found = retired_wiring(home, ("claude", "codex"), unreadable=unreadable, env=env)
    if any(f["tool"] == "context_mode" and f["scope"] == "user" for f in found):
        return "registered"
    return "unknown" if unreadable else "absent"


def context_mode_registered(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None) -> bool:
    """True when Context Mode is still registered with any host (user scope, either host, plugin included).

    LeanCTX's config is shared by every host, so its overlap rules depend on this answer, not on one host.  An
    unreadable config is not an answer: use :func:`context_mode_state` to tell ``unknown`` from ``absent``."""
    return context_mode_state(home, env) == "registered"


# ---------------------------------------------------------------- lean-ctx config

def plan_leanctx_config(home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                        disabled_tools: Optional[Iterable[str]] = None, command: str = "lean-ctx",
                        shrink_cm_overlap: bool = False) -> List[Change]:
    """Command plans (never executed here) that bring ``lean-ctx`` config in line with the stack.

    ``excluded_commands`` is never touched (RTK is retired).  With ``shrink_cm_overlap`` (Context Mode is not
    registered anywhere) ``disabled_tools`` also loses the names the pre-0.7.0 policy added only because Context Mode
    overlapped them; shell, memory, knowledge, graph and session tools stay disabled and user-added names are kept."""
    path = leanctx_config_path(home, env)
    try:
        text = _read_text(path)
    except ValueError as exc:
        return [_blocked(path, "leanctx", str(exc), None)]
    data = {}  # type: Dict[str, Any]
    if text:
        try:
            data = stack_toml.loads(text)
        except stack_toml.TomlUnavailable as exc:
            return [Change(path, "blocked: lean-ctx config {} cannot be read: {}".format(path, exc), text, text,
                           kind="blocked", host="leanctx")]
        except stack_toml.TomlEditError as exc:
            return [Change(path, "blocked: lean-ctx config is invalid and cannot be planned against: {}. Fix or "
                                 "remove the offending line, then re-run.".format(str(exc).replace(
                                     "config.toml is not valid TOML: ", "")), text, text,
                           kind="blocked", host="leanctx")]
    plans = []  # type: List[Tuple[str, List[str]]]

    def as_list(value: Any) -> List[str]:
        if isinstance(value, str):
            return [p.strip() for p in value.split(",") if p.strip()]
        return [str(v) for v in value] if isinstance(value, list) else []

    setup = data.get("setup")
    if not (isinstance(setup, dict) and setup.get("manage_hooks") is False):
        plans.append(("lean-ctx setup.manage_hooks must be false so it stops re-writing host hooks",
                      ["setup.manage_hooks", "false"]))
    if data.get("rules_injection") != "off":
        plans.append(('lean-ctx rules_injection must be "off" so it stops writing ctx_shell/ctx_search rules into '
                      'CLAUDE.md and AGENTS.md', ["rules_injection", "off"]))
    if not (isinstance(setup, dict) and setup.get("auto_inject_rules") is False):
        plans.append(("lean-ctx setup.auto_inject_rules must be false so it stops writing those rules into "
                      "CLAUDE.md and AGENTS.md", ["setup.auto_inject_rules", "false"]))
    current = as_list(data.get("disabled_tools"))
    removable = stack_probe.leanctx_cm_overlap_names(current) if shrink_cm_overlap else []
    missing = sorted(set(disabled_tools or ()) - set(current))
    if missing or removable:
        target = sorted((set(current) - set(removable)) | set(disabled_tools or ()))
        reasons = []
        if missing:
            reasons.append("hide tools Optimax does not route to (they overlap agentmemory or the host shell): " + ", ".join(missing))
        if removable:
            reasons.append("stop hiding tools LeanCTX now serves itself because Context Mode is retired: "
                           + ", ".join(removable))
        plans.append(("lean-ctx disabled_tools must " + "; ".join(reasons), ["disabled_tools", ",".join(target)]))
    return [Change(path, why, None, None, kind="command", host="leanctx", argv=[command, "config", "set"] + kv)
            for why, kv in plans]


# ---------------------------------------------------------------- lean-ctx rules block

# lean-ctx writes this marked block into ~/.claude/CLAUDE.md and ~/.codex/AGENTS.md to route agents to its own tools.
LEANCTX_BLOCK_OPEN = "<!-- lean-ctx -->"
LEANCTX_BLOCK_CLOSE = "<!-- /lean-ctx -->"


def _leanctx_spans(text: str) -> Tuple[List[Tuple[int, int]], bool]:
    """Line indexes (open, close) of each marked block, and whether every opening marker closes."""
    spans = []  # type: List[Tuple[int, int]]
    opened = None  # type: Optional[int]
    balanced = True
    for index, line in enumerate(text.splitlines(keepends=True)):
        marker = line.strip()
        if marker == LEANCTX_BLOCK_OPEN:
            if opened is not None:
                balanced = False
            opened = index
        elif marker == LEANCTX_BLOCK_CLOSE:
            if opened is None:
                balanced = False
            else:
                spans.append((opened, index))
                opened = None
    if opened is not None:
        balanced = False
    return spans, balanced


def leanctx_block_state(text: Optional[str]) -> str:
    """``none`` (no marker line), ``balanced`` (at least one whole block) or ``unbalanced``."""
    if not text:
        return "none"
    spans, balanced = _leanctx_spans(text)
    if not balanced:
        return "unbalanced"
    return "balanced" if spans else "none"


def strip_leanctx_block(text: str) -> Optional[str]:
    """``text`` without its lean-ctx blocks (marker lines included), or None when the markers do not pair up.

    A block takes one adjacent blank line only when its removal would otherwise leave two blank lines together,
    or a blank line at the start or end of the file.  Every other line is kept exactly as it was."""
    spans, balanced = _leanctx_spans(text)
    if not balanced:
        return None
    lines = text.splitlines(keepends=True)
    for start, end in reversed(spans):
        blank_before = start > 0 and lines[start - 1].strip() == ""
        blank_after = end + 1 < len(lines) and lines[end + 1].strip() == ""
        del lines[start:end + 1]
        if blank_before and blank_after:
            del lines[start]
        elif start == 0 and blank_after:
            del lines[0]
        elif blank_before and start == len(lines):
            del lines[start - 1]
    return "".join(lines)


def plan_leanctx_instruction_blocks(targets: Iterable[Tuple[str, Any]]) -> List[Change]:
    """Remove lean-ctx's rules block from each ``(host, path)`` target that has one.  Pure: writes nothing.

    A file whose markers do not pair up is reported as ``blocked`` and is never rewritten."""
    changes = []  # type: List[Change]
    for host, raw in targets:
        path = Path(raw)
        try:
            text = _read_text(path)
        except ValueError as exc:
            changes.append(Change(path, str(exc), None, None, kind="blocked", host=host))
            continue
        if leanctx_block_state(text) == "none":
            continue
        stripped = strip_leanctx_block(text)
        if stripped is None:
            changes.append(Change(path, "lean-ctx rules block in {} has unbalanced markers ({} / {}); left "
                                        "unchanged".format(path, LEANCTX_BLOCK_OPEN, LEANCTX_BLOCK_CLOSE),
                                  text, text, kind="blocked", host=host))
        elif stripped != text:
            changes.append(Change(path, "remove lean-ctx's rules block (markers included) from {}".format(path),
                                  text, stripped, host=host))
    return changes


# ---------------------------------------------------------------- orchestration

# ---------------------------------------------------------------- removing Optimax-owned MCP entries

def _owned_entry(current: Any, recorded: Any) -> bool:
    """True only when ``current`` is exactly the projection Optimax last wrote (its receipt): nothing edited since.
    The comparison covers the keys of both sides, so a key the user added (a timeout, say) makes the entry theirs."""
    if not isinstance(current, Mapping) or not isinstance(recorded, Mapping):
        return False
    keys = _managed_keys(current, recorded)
    return _view(current, keys) == _view(recorded, keys)


def _not_removed(path: Any, host: str, label: str, name: str, why: str, text: Optional[str]) -> Change:
    return Change(path, "info: left {}.{} in place: {}".format(label, name, why), text, text, kind="info", host=host)


def plan_remove_mcp(names: Iterable[str], home: Optional[Any] = None, env: Optional[Mapping[str, str]] = None,
                    hosts: Sequence[str] = ("claude", "codex"), pending: Optional[Mapping[str, str]] = None) -> List[Change]:
    """Remove the MCP entries Optimax itself projected for ``names`` (graphify, agentmemory, leanctx) from the host
    configs, and their receipts. An entry is Optimax-owned only when its receipt exists and the entry still equals
    it; anything else (user-written, edited since, or the tool's own ``connect`` entry) is left and reported."""
    names = list(names)
    changes = []  # type: List[Change]
    if "claude" in hosts:
        path = claude_json_path(home, env)
        data, text, blocked = _json_object(path, "claude", pending)
        if blocked is not None:
            if text is not None or path.exists():
                changes.append(blocked)
        else:
            recorded = load_receipts(env, home)["projections"]["claude"]
            servers = data.get("mcpServers")
            if servers is not None and not isinstance(servers, dict):
                changes.append(_blocked(path, "claude", "mcpServers in {} is not an object".format(path), text))
            else:
                servers = servers or {}
                new_servers = copy.deepcopy(servers)
                notes, receipts, infos = [], [], []  # type: List[str], list, List[Change]
                for name in names:
                    if name not in servers:
                        if name in recorded:
                            receipts.append(("claude", name, None))  # the entry is already gone: drop its receipt
                    elif _owned_entry(servers[name], recorded.get(name)):
                        del new_servers[name]
                        notes.append("remove mcpServers.{}".format(name))
                        receipts.append(("claude", name, None))
                    else:
                        infos.append(_not_removed(path, "claude", "mcpServers", name, "Optimax did not write it as it is "
                                                  "now (user-owned or edited since)", text))
                if notes or receipts:
                    new = copy.deepcopy(data)
                    new["mcpServers"] = new_servers
                    after = _dump_json(new, text) if notes else text
                    changes.append(Change(path, "; ".join(notes) or "drop stale MCP receipts", text, after,
                                          host="claude", receipts=receipts))
                changes.extend(infos)
    if "codex" in hosts:
        path = codex_config_path(home, env)
        try:
            original = _read_text(path, pending)
        except ValueError as exc:
            return changes + [_blocked(path, "codex", str(exc), None)]
        recorded = load_receipts(env, home)["projections"]["codex"]
        if original or recorded:  # a missing config still drops the receipts of the entries it no longer holds
            text2 = original or ""
            notes, receipts, infos = [], [], []
            try:
                for name in names:
                    current = stack_toml.get_server(text2, name)
                    if current is None:
                        if name in recorded:
                            receipts.append(("codex", name, None))
                    elif _owned_entry(current, recorded.get(name)):
                        text2 = stack_toml.remove_server(text2, name)
                        notes.append("remove [mcp_servers.{}]".format(name))
                        receipts.append(("codex", name, None))
                    else:
                        infos.append(_not_removed(path, "codex", "[mcp_servers", name + "]", "Optimax did not write it "
                                                  "as it is now (user-owned or edited since)", original))
            except stack_toml.TomlEditError as exc:
                return changes + [_blocked(path, "codex", "{}: {}".format(path, exc), original)]
            if notes or receipts:
                changes.append(Change(path, "; ".join(notes) or "drop stale MCP receipts", original,
                                      text2 if notes else original, host="codex", receipts=receipts))
            changes.extend(infos)
    return changes


def plan_all(entries: Mapping[str, Mapping[str, Any]], home: Optional[Any] = None,
             env: Optional[Mapping[str, str]] = None, hosts: Sequence[str] = ("claude", "codex"),
             adopt: bool = False, disable_cm_plugin: bool = False,
             with_rtk: bool = True, remove_conflicting_hooks: bool = True,
             leanctx_disabled_tools: Optional[Iterable[str]] = None,
             leanctx_config: bool = False,
             host_entries: Optional[Mapping[str, Mapping[str, Mapping[str, Any]]]] = None,
             remove_mcp: Optional[Iterable[str]] = None) -> List[Change]:
    """Plan every host change in dependency order. ``remove_mcp`` names the tools whose Optimax-owned MCP entries
    are removed (the CLI surface), planned after the projections so the chain stays consistent."""
    pending = {}  # type: Dict[str, str]
    changes = []  # type: List[Change]

    def collect(items: List[Change]) -> None:
        for item in items:
            if item.kind == "write" and item.after is not None:
                pending[str(item.path)] = item.after
        changes.extend(items)

    if "claude" in hosts:
        mcp_changes = plan_claude_mcp((host_entries or {}).get("claude", entries), home, env, adopt, pending)
        collect(mcp_changes)
        if remove_mcp:
            collect(plan_remove_mcp(remove_mcp, home, env, ("claude",), pending))
        collect(plan_claude_hooks(home, env, pending, ensure_rtk=with_rtk, remove_leanctx=remove_conflicting_hooks))
        collect(plan_claude_plugin(home, env, disable_cm_plugin, None, pending,
                                   drifting=[c.name for c in mcp_changes if c.kind == "drift" and c.name]))
    if "codex" in hosts:
        collect(plan_codex_mcp((host_entries or {}).get("codex", entries), home, env, adopt, pending))
        if remove_mcp:
            collect(plan_remove_mcp(remove_mcp, home, env, ("codex",), pending))
        collect(plan_codex_hooks(home, env, pending, ensure_rtk=with_rtk, remove_leanctx=remove_conflicting_hooks))
    if leanctx_config:
        collect(plan_leanctx_config(home, env, leanctx_disabled_tools))
    return changes


# ---------------------------------------------------------------- applier

def _atomic_write(path: Path, text: str, default_mode: int = 0o600) -> None:
    target = Path(os.path.realpath(str(path)))
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except OSError:
        mode = default_mode
    handle, name = tempfile.mkstemp(dir=str(target.parent), prefix=".{}.".format(target.name), suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(text.encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, mode)
        os.replace(name, str(target))
        name = ""
    finally:
        if name:
            try:
                os.unlink(name)
            except OSError:
                pass


def _validate_written(path: Path, expected: str) -> None:
    raw = Path(path).read_bytes().decode("utf-8")
    if raw != expected:
        raise ValueError("written content differs from the plan")
    suffix = Path(path).suffix.lower()
    if suffix == ".json":
        json.loads(raw)
    elif suffix == ".toml":
        problem = stack_toml.check(raw)
        if problem:
            raise ValueError(problem)


def _backup_name(path: Path) -> str:
    return re.sub(r"[:\\/]+", "__", str(path)).strip("_")


def _prune_empty_skill_dirs(path: Path) -> None:
    """After deleting a skill file, remove the folders it leaves empty, up to and including ``skills/graphify``."""
    parent = path.parent
    while parent.name and parent.parent.name:
        try:
            parent.rmdir()
        except OSError:
            return
        if parent.name == "graphify" and parent.parent.name == "skills":
            return
        parent = parent.parent


def apply(changes: Iterable[Change], env: Optional[Mapping[str, str]] = None, home: Optional[Any] = None,
          dry_run: bool = False) -> ApplyResult:
    """Write every ``write`` change atomically, with backup and post-write validation."""
    result = ApplyResult()
    if ci_active(env):
        result.skipped = True
        result.reason = "CI or OPTIMAX_STACK_SKIP_HOST is set: host files are planned but never written"
        return result
    ordered = []  # type: List[Tuple[str, List[Change]]]
    index = {}  # type: Dict[str, int]
    pending_receipts = []  # type: list
    changes = list(changes)
    for change in changes:
        if change.kind == "write" and change.before is None and change.after is None and change.receipts:
            # a receipts-only change for a config that does not exist (stale receipts): nothing to write
            if not dry_run and not Path(str(change.path)).exists():
                pending_receipts.extend(change.receipts)
            continue
        if change.kind != "write" or change.after is None:
            continue
        key = str(change.path)
        if key not in index:
            index[key] = len(ordered)
            ordered.append((key, []))
        ordered[index[key]][1].append(change)
    backup_root = None  # type: Optional[Path]
    for key, chain in ordered:
        path = Path(key)
        try:
            current = _read_text(path)
        except ValueError as exc:
            result.errors.append(str(exc))
            continue
        expected = current
        stale = False
        for change in chain:
            if change.before != expected:
                stale = True
                break
            expected = change.after
        if stale:
            result.errors.append("{} changed since it was planned; refusing to overwrite (re-run plan)".format(path))
            continue
        final = chain[-1].after
        needs_write = final != current
        if needs_write and dry_run:
            result.applied.append(key)
        elif needs_write:
            backup = None  # type: Optional[Path]
            if current is not None:
                if backup_root is None:
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                    backup_root = rt.backups_dir(env, home) / stamp
                backup = backup_root / _backup_name(path)
                backup.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.chmod(str(backup.parent), 0o700)
                except OSError:
                    pass
                _atomic_write(backup, current, default_mode=0o600)
                result.backups.append(str(backup))
            try:
                _atomic_write(path, final)
                _validate_written(path, final)
            except Exception as exc:  # restore the pre-image no matter what went wrong
                try:
                    if backup is not None and current is not None:
                        _atomic_write(path, current)
                        restored = "restored {} from backup".format(path)
                    else:
                        os.unlink(os.path.realpath(str(path)))
                        restored = "removed the new file {}".format(path)
                except OSError as inner:
                    restored = "COULD NOT restore {} ({}); backup is {}".format(path, inner, backup)
                result.errors.append("post-write validation failed for {} ({}); {}".format(path, exc, restored))
                continue
            result.applied.append(key)
        for change in chain:
            pending_receipts.extend(change.receipts)
    for change in changes:
        if change.kind != "delete":
            continue
        path = Path(str(change.path))
        try:
            current = _read_text(path)
        except ValueError as exc:
            result.errors.append(str(exc))
            continue
        if current is None:  # already gone
            continue
        if current != change.before:
            result.errors.append("{} changed since it was planned; refusing to delete it (re-run plan)".format(path))
            continue
        if dry_run:
            result.applied.append(str(path))
            continue
        if backup_root is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup_root = rt.backups_dir(env, home) / stamp
        backup = backup_root / _backup_name(path)
        try:
            backup.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(str(backup.parent), 0o700)
            except OSError:
                pass
            _atomic_write(backup, current, default_mode=0o600)
            result.backups.append(str(backup))
            path.unlink()
        except OSError as exc:
            result.errors.append("could not delete {}: {}".format(path, exc))
            continue
        result.applied.append(str(path))
        _prune_empty_skill_dirs(path)
    if backup_root is not None:
        rt.prune_backups(env, home)  # the backups just written must not pile up past the bound
    if pending_receipts and not dry_run:
        try:
            saved = backup_corrupt_receipts(env, home)
            if saved is not None:
                result.notes.append("receipts.json was corrupt; it was kept as {} and a new one was written".format(saved))
            record_receipts(pending_receipts, env, home)
        except OSError as exc:
            result.errors.append("could not record receipts: {}".format(exc))
    for change in changes:
        if change.kind == "info":
            result.notes.append(change.description)
    return result
