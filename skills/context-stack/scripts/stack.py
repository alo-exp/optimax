#!/usr/bin/env python3
"""Optimax context stack CLI: status, plan, install, update, wire, verify, doctor, repair, retire, migrate, ensure, recall.

Two tools are active (agentmemory, LeanCTX). Graphify left the agent stack in 0.7.7: agents get no Graphify MCP server,
skill or routing, `retire --tools graphify` removes what earlier versions wired, and `knowledge` writes a CI workflow
that builds the Graphify report and HTML for people instead. RTK and Context Mode are retired since 0.7.0: a legacy
manifest's entries for them are kept under ``retired``, ``retire`` unwires them and no other command installs, wires
or verifies them. ``migrate`` writes the Optimax-owned context-stack manifest from a manifest left by Optimax 0.5 to
0.7.2 (never modifying the old file); read-only commands report ``manifest.source`` and ``migration_pending``.

Composes the stack_* modules (manifest runtime, host planners, probes, installer). Pure standard library,
Python >= 3.9. Nothing is installed, wired or started without recorded consent: mutating commands show the
plan first and then need ``--yes`` (or an interactive yes on a TTY). Without a TTY and without ``--yes`` they
print the plan and exit 2. Exit codes: 0 success, 1 the action (or verification) failed, 2 refused or bad usage.

    python3 stack.py [--home H] [--platform claude|codex|both] <command> [--tools LIST|all] [--yes]
        [--dry-run] [--opt-in a,b] [--adopt] [--json]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:  # `python3 -I` does not put the script directory on sys.path
    sys.path.insert(0, HERE)

import stack_cli_surface  # noqa: E402
import stack_ensure  # noqa: E402
import stack_hosts as hosts_mod  # noqa: E402
import stack_install as si  # noqa: E402
import stack_knowledge as kn  # noqa: E402
import stack_probe  # noqa: E402
import stack_redact  # noqa: E402
import stack_runtime as rt  # noqa: E402
import stack_toml  # noqa: E402
from stack_redact import REDACTED, mask_args  # noqa: E402,F401

VERSION = "0.7.7"
EXIT_OK, EXIT_FAIL, EXIT_REFUSED = 0, 1, 2
COMMANDS = ("status", "plan", "install", "update", "wire", "verify", "doctor", "repair", "retire", "migrate",
            "ensure", "recall", "knowledge")
RETIRE_TOOLS_ARG = "rtk,context_mode"
ALL_TOOLS = tuple(rt.ACTIVE_TOOLS) + tuple(rt.RETIRED_TOOLS)  # every tool a command may name (retired ones are refused)
COMMANDS_ON_ACTIVE_TOOLS = ("plan", "install", "update", "wire", "verify", "doctor", "repair", "migrate")
MCP_TOOLS = rt.MCP_TOOLS
CLI_BINARIES = {"leanctx": "lean-ctx", "agentmemory": "agentmemory"}  # the CLIs the cli surface routes to
STACK_PY = os.path.abspath(__file__)
RECALL_LIMIT_MAX = 50
GATES = ("disable_cm_plugin", "remove_conflicting_hooks", "repair_tool_config", "service", "project_files")
LEAN_LIST_KEYS = ("excluded_commands", "disabled_tools", "execute_allowed_languages")
# `ctx_execute` runs python/javascript only after a LeanCTX MCP approval prompt that neither Claude Code nor Codex can
# show; this key (opt-in `leanctx_execute_languages`) is LeanCTX's own switch to allow a language for good.
LEANCTX_EXECUTE_KEY = "execute_allowed_languages"
LEANCTX_EXECUTE_LANGUAGES = ("python", "javascript")
LEANCTX_EXECUTE_GATE = "leanctx_execute_languages"
LEANCTX_TELEMETRY_NOTE = ("LeanCTX sends pseudonymous product telemetry by default (an install id, version, OS and "
                          "per-tool call counts; no code, prompts or file names); `--opt-in telemetry_off` runs "
                          "`lean-ctx telemetry off`")


class UsageError(Exception):
    pass


class TomlRequired(UsageError):
    """The command needs a TOML reader that this Python lacks; nothing was changed. ``extra`` joins the result body."""

    def __init__(self, message, extra):
        super().__init__(message)
        self.extra = extra


TOML_PYTHONS = ("python3.13", "python3.12", "python3.11")


def _is_windows():
    return os.name == "nt"


def toml_python(c):
    """The first of python3.13, 3.12, 3.11 found on PATH, or None."""
    path = (c.env or {}).get("PATH", "")
    return next((p for p in (rt.find_on_path(name, path) for name in TOML_PYTHONS) if p), None)


def toml_rerun_command(c):
    """The same command line under the first of python3.13, 3.12, 3.11 found on PATH (shell-quoted, with -I);
    python3.11 when none is found (that Python then still has to be installed)."""
    argv = [toml_python(c) or TOML_PYTHONS[-1], "-I", os.path.abspath(__file__)] + list(c.argv)
    if _is_windows():  # cmd.exe does not know POSIX single quotes
        return subprocess.list2cmdline(argv)
    return " ".join(shlex.quote(part) for part in argv)


def require_toml(c, reasons):
    """Refuse, before any side effect, a command whose steps need TOML on a Python without ``tomllib``."""
    if not reasons or stack_toml.available():
        return
    rerun, found = toml_rerun_command(c), toml_python(c)
    advice = ("Re-run it with a newer Python (python3.13, 3.12 or 3.11 on PATH is best): %s" % rerun if found else
              "No Python 3.11 or newer was found on PATH. Install Python 3.11 or newer first, then re-run it: %s" % rerun)
    raise TomlRequired(
        "%s needs Python 3.11+ for %s, and this is Python %s, which has no TOML reader. Nothing was changed or "
        "recorded. %s" % (c.args.command, " and ".join(reasons), ".".join(str(n) for n in sys.version_info[:3]), advice),
        {"requires": "python>=3.11", "rerun": rerun})


def toml_reasons(c, view, command):
    """Why this command needs TOML (empty: it does not), judged before anything is written or run."""
    reasons = []
    if command in ("wire", "repair"):
        tools = list(c.tools)
    elif command in ("install", "update"):
        # an installer or updater re-wires every tool that holds wire consent afterwards
        tools = [t for t in rt.ACTIVE_TOOLS if si.granted(t, "wire", c.home, c.env)]
    else:
        tools = []
    if command in ("wire", "repair", "install", "update") and tools:
        cli = wire_surface(c) == "cli"
        if "codex" in c.hosts and (not cli or getattr(c.args, "remove_mcp", False)):
            reasons.append("%s the Codex MCP entries in %s" % ("removing" if cli else "writing",
                                                               hosts_mod.codex_config_path(c.home, c.env)))
        if "leanctx" in tools and (view.opt("repair_tool_config") or view.opt(LEANCTX_EXECUTE_GATE)):
            reasons.append("reading and editing lean-ctx's %s" % hosts_mod.leanctx_config_path(c.home, c.env))
    if command == "retire" and "context_mode" in c.tools and "codex" in c.hosts:
        text = read_text(hosts_mod.codex_config_path(c.home, c.env))
        if text is None and hosts_mod.codex_config_path(c.home, c.env).exists() or (text or "").strip():
            reasons.append("removing Context Mode's tables from %s" % hosts_mod.codex_config_path(c.home, c.env))
    return reasons


# =========================================================================== helpers

def resolve_cmd(value, env):
    """Absolute path of an executable given a path or a bare name; None when unresolvable."""
    if not value or not isinstance(value, str):
        return None
    return rt.resolve_executable(value, env)


def read_text(path):
    try:
        return Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def read_json(path):
    text = read_text(path)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


_SECRET_NAME = stack_redact.SECRET_NAME
_SECRET_ENV_LINE = re.compile(r"^([+-]\s*(?:export\s+)?[\w.-]*%s[\w.-]*\s*=\s*).*$" % _SECRET_NAME, re.I)
_SECRET_JSON_VALUE = re.compile(r'("[^"\n]*%s[^"\n]*"\s*:\s*)("(?:[^"\\\n]|\\.)*"|[^,\s}\]]+)' % _SECRET_NAME, re.I)


def mask_secrets(line):
    """A diff line with the value of a secret-looking setting (``*_TOKEN=...``, ``"api_key": "..."``) replaced."""
    if line.startswith(("+++", "---")):
        return line
    line = _SECRET_ENV_LINE.sub(lambda m: m.group(1) + "***", line)
    return _SECRET_JSON_VALUE.sub(lambda m: m.group(1) + '"***"', line)


def _redact_servers(servers):
    for entry in servers.values():
        if isinstance(entry, dict):
            for table in stack_redact.VALUE_TABLES:  # env values and HTTP servers' request headers (may carry a token)
                if isinstance(entry.get(table), dict):
                    entry[table] = {key: REDACTED for key in entry[table]}
            if isinstance(entry.get("args"), list):
                entry["args"] = mask_args(entry["args"])
            if isinstance(entry.get("url"), str):
                entry["url"] = stack_redact.mask_url(entry["url"])


def _redact_json(node, manifest):
    """``node`` with every server entry (``mcpServers``; a manifest's ``tools`` and ``retired`` groups) redacted in place."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, dict) and (key == "mcpServers" or (manifest and key in ("tools", "retired"))):
                _redact_servers(value)
            _redact_json(value, manifest)
    elif isinstance(node, list):
        for item in node:
            _redact_json(item, manifest)
    return node


def _json_view(text):
    data = json.loads(text)
    manifest = isinstance(data, dict) and data.get("schema") in (rt.MANIFEST_SCHEMA, rt.LEGACY_MANIFEST_SCHEMA)
    return hosts_mod._dump_json(_redact_json(data, manifest), text)  # keeps the file's own layout


def _redactable(key, value):
    """Whether one key of a Codex server table can be shown after redaction: env must be a table, and every other value
    a scalar or an array of scalars (the editor cannot rewrite any other table, nor an array of tables)."""
    if key == "env":
        return isinstance(value, dict)
    if isinstance(value, list):
        return all(not isinstance(item, (dict, list)) for item in value)
    return not isinstance(value, dict)


def _toml_view(text):
    """Codex config text with each server's env values and secret-looking options redacted through the TOML editor.
    A server with a value that cannot be redacted (an inline env table, http_headers, an array of tables) raises, and
    its diff is withheld."""
    for name in stack_toml.list_servers(text):
        config = stack_toml.get_server(text, name) or {}
        if not all(_redactable(key, value) for key, value in config.items()):
            raise stack_toml.TomlEditError("MCP server %s has a value that cannot be redacted" % name)
        env = config.get("env")
        if isinstance(env, dict) and env:
            text = stack_toml.set_server(text, name, {"env": {key: REDACTED for key in env}})
        args = config.get("args")
        if isinstance(args, list) and mask_args(args) != args:
            text = stack_toml.set_server(text, name, {"args": mask_args(args)})
        url = config.get("url")
        if isinstance(url, str) and stack_redact.mask_url(url) != url:
            text = stack_toml.set_server(text, name, {"url": stack_redact.mask_url(url)})
    return text


def _display_text(text, path):
    """The text a diff is made from: MCP server env values and secret-looking options redacted."""
    if not text:
        return text
    name = str(path)
    if name.endswith(".json") and ('"mcpServers"' in text or '"tools"' in text):
        return _json_view(text)
    if name.endswith(".toml") and "mcp_servers" in text:
        return _toml_view(text)
    return text


HIDDEN_CHANGE_MARK = "  (value changed)"


def _lines_align(raw, shown):
    """Redaction normally keeps the line count; a file whose layout it changes (an inline object) cannot be paired."""
    return len(raw) == len(shown)


def _mark_hidden_changes(raw_a, raw_b, shown_a, shown_b):
    """``shown_b`` with a mark on each line whose real text differs from the old text but whose redacted text equals an
    old line's (an env, header or option value that changed and is hidden), so the diff still lists the key. A pair
    that does not line up is returned unmarked (``_unmarked_hidden_changes`` then lists the changes by name)."""
    if not (_lines_align(raw_a, shown_a) and _lines_align(raw_b, shown_b)):
        return shown_b
    marked = list(shown_b)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, raw_a, raw_b, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        old = set(shown_a[i1:i2])
        for j in range(j1, j2):
            if shown_b[j] in old:
                marked[j] = shown_b[j].rstrip("\r\n") + HIDDEN_CHANGE_MARK + "\n"
    return marked


def _json_servers(node, manifest, trail=""):
    """``{path: entry}`` for every MCP server entry in a parsed host or manifest file."""
    found = {}
    if isinstance(node, dict):
        for key, value in node.items():
            here = "%s/%s" % (trail, key)
            if isinstance(value, dict) and (key == "mcpServers" or (manifest and key in ("tools", "retired"))):
                for name, entry in value.items():
                    if isinstance(entry, dict):
                        found["%s/%s" % (here, name)] = entry
            found.update(_json_servers(value, manifest, here))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found.update(_json_servers(item, manifest, "%s[%d]" % (trail, index)))
    return found


def _servers_of(text, path):
    """``{path: entry}`` of the MCP server entries in a host file's text (nothing for text that does not parse)."""
    if not text:
        return {}
    try:
        if str(path).endswith(".toml"):
            return {"/mcp_servers/" + name: stack_toml.get_server(text, name) or {} for name in stack_toml.list_servers(text)}
        data = json.loads(text)
        manifest = isinstance(data, dict) and data.get("schema") in (rt.MANIFEST_SCHEMA, rt.LEGACY_MANIFEST_SCHEMA)
        return _json_servers(data, manifest)
    except (ValueError, TypeError, stack_toml.TomlEditError):
        return {}


def _hidden_changes(raw_before, raw_after, path):
    """``(server name, what)`` for each hidden setting (env or header value, secret argument, secret part of a URL)
    whose real value changed in a server entry present before and after; never the values."""
    old, new = _servers_of(raw_before, path), _servers_of(raw_after, path)
    found = []
    for key in new:
        if key in old:
            for what in hosts_mod._hidden_differences(old[key], new[key]):
                found.append((key.rsplit("/", 1)[-1], what))
    return found


def _unmarked_hidden_changes(raw_before, raw_after, path, diff_lines):
    """One ``+`` line per hidden change the in-place marks did not cover (names kept, values hidden), whatever the
    file's layout."""
    changes = _hidden_changes(raw_before, raw_after, path)
    marked = sum(1 for line in diff_lines if line.startswith("+") and HIDDEN_CHANGE_MARK in line)
    if marked >= len(changes):
        return []
    return ["+ %s: %s = %s%s\n" % (name, what, REDACTED, HIDDEN_CHANGE_MARK) for name, what in changes]


def unified(before, after, path):
    """A diff of just the changed lines (no neighbouring lines: they may hold secrets), secret values masked. Server
    env values show as <redacted>; a host file that cannot be redacted safely withholds its diff instead."""
    raw_before, raw_after = before or "", after or ""
    try:
        before, after = _display_text(before, path), _display_text(after, path)
    except (ValueError, TypeError, stack_toml.TomlEditError):
        note = "(diff withheld for %s: MCP server settings could not be redacted safely; review the file by hand)\n"
        return note % str(path)
    a = (before or "").splitlines(keepends=True)
    b = (after or "").splitlines(keepends=True)
    b = _mark_hidden_changes(raw_before.splitlines(keepends=True), raw_after.splitlines(keepends=True), a, b)
    label = str(path).lstrip("/\\")
    diff = list(difflib.unified_diff(a, b, "a/" + label, "b/" + label, n=0))
    extra = _unmarked_hidden_changes(raw_before, raw_after, path, diff)
    if extra and not diff:
        diff = ["--- a/%s\n" % label, "+++ b/%s\n" % label]
    return "".join(mask_secrets(line if line.endswith("\n") else line + "\n") for line in diff + extra)


def _hidden_env_values(rows):
    """The agentmemory .env differences with the key names kept and each value shown as <redacted>."""
    return [dict(row, existing=None if row.get("existing") is None else REDACTED,
                 desired=None if row.get("desired") is None else REDACTED) for row in rows]


def encode_manifest(payload):
    persisted = {k: v for k, v in payload.items() if not str(k).startswith("_")}
    return json.dumps(persisted, indent=2, ensure_ascii=False) + "\n"


def split_csv(values):
    out = []
    for value in values or []:
        out.extend(part.strip() for part in str(value).split(",") if part.strip())
    return out


def retired_refusal(named):
    """Why a retired tool cannot be installed, wired, updated or verified, and the `retire` command that unwires it."""
    old = [t for t in named if t in ("rtk", "context_mode")]
    parts, args = [], []
    if old:
        parts.append("%s %s retired in Optimax 0.7.0" % (", ".join(old), "is" if len(old) == 1 else "are"))
        args.append(RETIRE_TOOLS_ARG)
    if "graphify" in named:
        parts.append("graphify left the agent stack in Optimax 0.7.7 (it is opt-in team knowledge now: "
                     "`stack.py knowledge` writes a CI workflow that builds the Graphify report and HTML)")
        args.append("graphify")
    plural = len(named) > 1
    return ("%s; %s no longer installed, wired, updated or verified; use `stack.py retire --tools %s --yes` to unwire %s"
            % ("; ".join(parts), "they are" if plural else "it is", ",".join(args), "them" if plural else "it"))


def parse_tools(value, command=None):
    """``all`` is the three active tools (the two retired ones for ``retire``); any known tool may be named."""
    if value is None:
        return None
    names = split_csv([value])
    if not names:
        raise UsageError("--tools needs at least one tool name (%s) or 'all'; an empty list is not 'all'" % ", ".join(ALL_TOOLS))
    for name in names:
        if name != "all" and name not in ALL_TOOLS:
            raise UsageError("--tools: unknown tool %r (expected one of %s or 'all')" % (name, ", ".join(ALL_TOOLS)))
    if "all" in names:
        if len(names) > 1:
            raise UsageError("--tools 'all' stands alone; do not combine it with other names (got %s)" % ", ".join(names))
        return list(rt.RETIRED_TOOLS if command == "retire" else rt.ACTIVE_TOOLS)
    return [t for t in ALL_TOOLS if t in names]


def parse_handshake_timeout(value, default=20.0):
    """Seconds to wait for an MCP handshake: ``default`` when unset or empty, else a finite number above zero."""
    if value is None or not str(value).strip():
        return default
    try:
        seconds = float(str(value).strip())
    except ValueError:
        seconds = None
    if seconds is None or not math.isfinite(seconds) or seconds <= 0:
        raise UsageError("OPTIMAX_STACK_HANDSHAKE_TIMEOUT must be a number of seconds above zero (got %r); unset it "
                         "to use %d" % (value, default))
    return seconds


def parse_opt_ins(values):
    names = split_csv(values)
    for name in names:
        if name not in si.OPT_INS:
            raise UsageError("unknown opt-in %r (expected one of %s)" % (name, ", ".join(si.OPT_INS)))
    return names


def parse_licenses(values):
    out = []
    for spec in values or []:
        name, sep, value = str(spec).partition("=")
        name, value = name.strip(), value.strip()
        if not sep or name not in si.KNOWN_LICENSES or not value:
            raise UsageError("licence must look like name=ID with name in %s" % ", ".join(si.KNOWN_LICENSES))
        required = si.REQUIRED_LICENSES.get(name)
        if required and value != required:
            raise UsageError("%s is licensed %s; accept it as %s=%s" % (name, required, name, required))
        out.append(spec.strip())
    return out


def rebase_env(env, home):
    """Return a copy of env whose state/config overrides never point outside --home."""
    out = dict(env)
    out["HOME"] = str(home)
    # FIVE_TOOL_STACK_HOME and the XDG variables only locate the legacy manifest (Optimax 0.5 to 0.7.2; remove in 1.0)
    for name in ("XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "FIVE_TOOL_STACK_HOME", "OPTIMAX_STACK_HOME",
                 "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        value = out.get(name)
        if value:
            # the runtime strips and expands OPTIMAX_STACK_HOME; judge the directory it will really use
            where = rt.state_dir({name: value}, home) if name == "OPTIMAX_STACK_HOME" else value
            # expand "~" (the host code does, against the real HOME) and follow symlinks before judging containment
            try:
                target = os.path.realpath(os.path.expanduser(str(where)))
                inside = os.path.commonpath([target, os.path.realpath(str(home))]) == os.path.realpath(str(home))
            except ValueError:
                inside = False
            if not inside:
                del out[name]
    return out


# =========================================================================== controller

class Controller:
    def __init__(self, args, env, out, err, tty, input_fn, overrides):
        self.args = args
        self.out, self.err, self.tty, self.input_fn = out, err, tty, input_fn
        self.overrides = dict(overrides or {})
        base = dict(os.environ if env is None else env)
        if args.home:
            self.home = Path(os.path.abspath(os.path.expanduser(args.home)))
            self.env = rebase_env(base, self.home)
        else:
            self.home = Path(base["HOME"]) if base.get("HOME") else Path.home()
            self.env = base
        self.json = bool(args.json)
        self.argv = []  # the command line as given (main sets it); the TOML refusal prints it back
        self.plan_shown = False
        self.opt_ins = parse_opt_ins(args.opt_in)
        self.opt_outs = parse_opt_ins(args.opt_out)
        if self.opt_outs and args.command not in ("wire", "repair"):
            raise UsageError("--opt-out applies to wire and repair only")
        if set(self.opt_ins) & set(self.opt_outs):
            raise UsageError("--opt-in and --opt-out both name %s" % ", ".join(sorted(set(self.opt_ins) & set(self.opt_outs))))
        self.licenses = parse_licenses(args.accept_license)
        self.tools_explicit = args.tools is not None
        # `ensure` hands its --tools text to stack_ensure, which answers an unknown name with a summary (exit 0)
        self.tools = (parse_tools(args.tools, args.command) if args.command != "ensure" else None) or list(rt.ACTIVE_TOOLS)
        self.hosts = self._hosts()
        self.project = Path(os.path.abspath(args.project)) if getattr(args, "project", None) else None
        passthrough = {k: v for k, v in self.overrides.items()
                       if k in ("fetch", "opener", "spawn", "sleep", "clock", "uid", "pid_alive", "platform", "machine")}
        self.ctx = si.Context(home=self.home, env=self.env, runner=self._runner, **passthrough)
        self.handshake_timeout = parse_handshake_timeout(self.env.get("OPTIMAX_STACK_HANDSHAKE_TIMEOUT"))

    # -- environment -------------------------------------------------------------
    def _runner(self, argv, env=None, timeout=None, cwd=None):
        merged = dict(self.env)
        merged.update(env or {})
        merged["PYTHONDONTWRITEBYTECODE"] = "1"  # a Python child never writes .pyc files (Apple's 3.9 writes them under HOME)
        return stack_probe._default_runner(argv, env=merged, timeout=timeout, cwd=cwd)

    def child_env(self, extra=None, scratch=None):
        """The environment of a tool started only to be asked what it offers. With ``scratch`` (an empty temporary
        directory) the tool's HOME and config directories point there, so whatever it writes on start-up (lean-ctx
        writes skill and rules files) never lands in the user's home before any consent."""
        merged = dict(self.env)
        merged.update(extra or {})
        merged["PYTHONDONTWRITEBYTECODE"] = "1"
        if scratch is not None:
            scratch = str(scratch)
            merged.update(HOME=scratch, USERPROFILE=scratch, APPDATA=os.path.join(scratch, "AppData", "Roaming"),
                          LOCALAPPDATA=os.path.join(scratch, "AppData", "Local"),
                          XDG_CONFIG_HOME=os.path.join(scratch, ".config"), XDG_DATA_HOME=os.path.join(scratch, ".local", "share"),
                          XDG_CACHE_HOME=os.path.join(scratch, ".cache"), XDG_STATE_HOME=os.path.join(scratch, ".local", "state"),
                          CODEX_HOME=os.path.join(scratch, ".codex"))
            for name in ("HOMEDRIVE", "HOMEPATH"):
                merged.pop(name, None)
        return merged

    def _hosts(self):
        choice = self.args.platform
        if choice in ("claude", "codex"):
            return [choice]
        if choice == "both":
            return ["claude", "codex"]
        return self.detected_hosts()

    def detected_hosts(self):
        found = []
        if hosts_mod.claude_dir(self.home, self.env).exists() or hosts_mod.claude_json_path(self.home, self.env).exists():
            found.append("claude")
        if hosts_mod.codex_dir(self.home, self.env).exists():
            found.append("codex")
        return found

    def manifest_env(self):
        """env for planning the shared manifest: discovered executables become command overrides."""
        env = dict(self.env)
        for tool in rt.ACTIVE_TOOLS:
            if rt.command_override(tool, env):  # OPTIMAX_<TOOL>_COMMAND, or its legacy name
                continue
            found = self.exe_path(tool)
            if found:
                env[rt.command_override_name(tool)] = found
        return env

    def exe_path(self, tool):
        """The binary the manifest records for a tool (graphify-mcp for Graphify)."""
        exe = rt.TOOL_DEFINITIONS[tool]["executable"]
        if tool == "context_mode":
            wrapper = self.home / ".local" / "share" / "optimax" / "bin" / "context-mode"
            if wrapper.is_file() and os.access(str(wrapper), os.X_OK):
                return str(wrapper)
        return self.ctx.which(exe)

    def cli_path(self, tool, manifest=None):
        """The tool's own CLI (used for versions and installed-ness)."""
        if manifest and tool != "graphify":
            found = resolve_cmd(recorded_entry(manifest, tool).get("command"), self.env)
            if found:
                return found
        if tool == "graphify":
            return self.ctx.which("graphify")
        return self.exe_path(tool)

    def manifest_file(self):
        return rt.manifest_path(self.env, self.home)

    def manifest(self):
        """The manifest to read: the current one, else a legacy one (read-only); ``{}`` when neither exists."""
        return rt.load_with_source(self.env, self.home)[0]

    def manifest_source(self):
        return rt.load_with_source(self.env, self.home)[1]

    def refuse_retired(self):
        """Retired tools (RTK, Context Mode, Graphify): only `retire` (and read-only `status`) may name them."""
        named = [t for t in self.tools if t in rt.RETIRED_TOOLS]
        if named:
            raise UsageError(retired_refusal(named))

    def versions(self, tools, manifest=None):
        commands = {t: self.cli_path(t, manifest) for t in tools}
        commands = {t: p for t, p in commands.items() if p}
        return stack_probe.tool_versions(commands=commands, env=self.env, runner=self.ctx.runner, tools=list(tools))

    def project_dir(self):
        return self.project or Path(os.getcwd())

    # -- consent view ------------------------------------------------------------
    def view(self, caps=(), tools=None, with_opts=True):
        return View(self, set(caps), list(tools if tools is not None else self.tools), with_opts)

    def say(self, text=""):
        self.out.write(text + "\n")


def wire_surface(c):
    """The surface this command wires: ``wire --surface`` names it; a bare ``wire`` and every other command that
    re-wires (repair, the update re-wire) keep the recorded one (a fresh install records mcp)."""
    explicit = getattr(c.args, "surface", None) if c.args.command == "wire" else None
    return explicit or rt.surface_of(c.manifest())


def cli_paths(c, tools=None):
    """Absolute path of each context CLI that resolves for this user (None when it does not): the resolution the
    SessionStart routing line uses, which refuses binaries planted in the repository or the working directory."""
    root = c.project_dir()
    extra = [str(c.ctx.stack_home / sub) for sub in ("bin", os.path.join("node_modules", ".bin"))]
    return {tool: stack_cli_surface.resolve_tool(binary, c.env, project_root=root, extra_dirs=extra)
            for tool, binary in CLI_BINARIES.items() if tools is None or tool in tools}


def cli_routing_for(c, tools):
    """The one routing line for the tools in ``tools`` that resolve, or None when none does."""
    return cli_routing_plan(c, tools)[0]


def cli_routing_plan(c, tools):
    """``(line, routed)``: the routing line and the tools it names (the 400-character cap may drop some)."""
    return stack_cli_surface.routing_plan(cli_paths(c, tools), STACK_PY)


def recorded_cli_tools(manifest):
    """Read the tool labels in the recorded line, even if a CLI or the plugin path has since moved."""
    routing = manifest.get("cli_routing")
    prefix = stack_cli_surface.LINE_PREFIX + " "
    if not isinstance(routing, str) or not routing.startswith(prefix):
        return []
    labels = re.sub(r"`[^`]*`", "", routing[len(prefix):])  # a quoted path can itself contain a label
    return [t for t in rt.ACTIVE_TOOLS if any(part.startswith(t + ": ") for part in labels.split("; "))]


def stale_routing_warning(c, manifest):
    """A warning when the recorded cli_routing line differs from a fresh one (for instance it still names the
    stack.py of an older plugin version, or a CLI that moved); None when it is current or no line is recorded."""
    recorded = (manifest or {}).get("cli_routing")
    if rt.surface_of(manifest) != "cli" or not recorded:
        return None
    covered = [t for t in rt.ACTIVE_TOOLS if si.granted(t, "wire", c.home, c.env)]
    if cli_routing_for(c, covered) == recorded:
        return None
    return ("the recorded cli_routing line is out of date (a plugin update moves stack.py, or a CLI moved); run "
            "`stack.py wire --yes` (a bare wire keeps the cli surface) to rewrite it")


def registered_mcp(c, names, hosts=None):
    """{host: [names]} of the given MCP entry names still registered in the user-level host configs."""
    found = {}
    hosts = c.hosts if hosts is None else hosts
    if "claude" in hosts:
        servers = (read_json(hosts_mod.claude_json_path(c.home, c.env)) or {}).get("mcpServers")
        present = [n for n in names if isinstance(servers, dict) and n in servers]
        if present:
            found["claude"] = present
    if "codex" in hosts:
        text = read_text(hosts_mod.codex_config_path(c.home, c.env)) or ""
        try:
            tables = stack_toml.list_servers(text)
        except stack_toml.TomlEditError:
            tables = stack_probe._codex_names(text)
        present = [n for n in names if n in tables]
        if present:
            found["codex"] = present
    return found


def project_refusal(c, root):
    """Why project files must not be written in ``root`` (None when they may be): not a directory, the home
    directory, or not the root of a git repository."""
    real = os.path.realpath(str(root))
    if not os.path.isdir(real):
        return "%s is not a directory" % root
    if real == os.path.realpath(str(c.home)):
        return "%s is your home directory, not a project" % root
    if not os.path.exists(os.path.join(real, ".git")):
        return ("%s is not a git repository root (no .git there); run it from the repository root or pass --project" % root)
    return None


def project_roots(c):
    """The repository roots the stored ``project_files`` opt-in was given for (empty: it applies nowhere)."""
    return si.project_roots(c.home, c.env)


def grant_project_root(c, root, source):
    """Add ``root`` to the repositories the ``project_files`` opt-in covers (the opt-in itself is recorded separately)."""
    si.grant_project_root(root, source, c.home, c.env)


class View:
    """Stored consent plus what the current command would record (for plans and dry runs)."""

    def __init__(self, c, caps, tools, with_opts):
        self.c = c
        self.p_tools = {t: set(caps) for t in tools} if caps else {}
        self.p_opts = set(c.opt_ins) if with_opts else set()
        self.project_refused = None
        if "project_files" in self.p_opts:  # the opt-in is for this project root: a refused root cannot take it
            self.project_refused = project_refusal(c, c.project_dir())
            if self.project_refused:
                self.p_opts.discard("project_files")
        self.p_lic = {spec.partition("=")[0] for spec in c.licenses}

    def tool(self, tool, cap):
        return si.granted(tool, cap, self.c.home, self.c.env) or cap in self.p_tools.get(tool, ())

    def opt(self, name):
        if name in self.c.opt_outs:  # withdrawn by this command: nothing it gates runs
            return False
        return si.opted_in(name, self.c.home, self.c.env) or name in self.p_opts

    def project(self, root):
        """True when the project_files opt-in covers ``root``: given with this command, or recorded for it earlier."""
        if "project_files" in self.c.opt_outs:
            return False
        if "project_files" in self.p_opts:
            return True
        return si.opted_in_for(root, self.c.home, self.c.env)

    def lic(self, name):
        return si.license_accepted(name, self.c.home, self.c.env) or name in self.p_lic

    def unmet(self, requires):
        missing = []
        for tool, caps in sorted((requires.get("tools") or {}).items()):
            for cap in caps:
                if not self.tool(tool, cap):
                    missing.append("consent: %s %s" % (tool, cap))
        for name in requires.get("opt_ins") or []:
            if not self.opt(name):
                missing.append("opt-in: %s" % name)
        for spec in requires.get("licenses") or []:
            if not self.lic(spec.partition("=")[0]):
                missing.append("licence: %s" % spec)
        return missing

    def needed(self):
        """What a --yes would record that the store does not yet hold."""
        out = []
        for tool in sorted(self.p_tools, key=ALL_TOOLS.index):
            for cap in sorted(self.p_tools[tool]):
                if not si.granted(tool, cap, self.c.home, self.c.env):
                    out.append("consent: %s %s" % (tool, cap))
        for name in sorted(self.p_opts):
            if not si.opted_in(name, self.c.home, self.c.env):
                out.append("opt-in: %s" % name)
        for spec in self.c.licenses:
            if not si.license_accepted(spec.partition("=")[0], self.c.home, self.c.env):
                out.append("licence: %s" % spec)
        return out


def opt_out(c, names, source):
    """Withdraw stored opt-ins (the log keeps the grant and the withdrawal). Changes nothing else on disk."""
    return si.opt_out(names, source, c.home, c.env)


def forget_failed_opt_ins(c, result, failed, source):
    """An opt-in recorded by this very command is withdrawn again when the change it gates did not happen."""
    fresh = {line.split(": ", 1)[1] for line in result.get("consent_recorded", []) if line.startswith("opt-in: ")}
    gone = opt_out(c, [n for n in failed if n in fresh], source)
    if gone:
        result["opt_ins_not_kept"] = gone
        result["notes"].append("opt-in %s was not kept because the change it gates failed; fix the cause and run it "
                               "again with --opt-in" % ", ".join(gone))


def record_consent(c, view, source):
    """Record only what the store does not already hold (re-running a command must not churn the log)."""
    for tool, caps in view.p_tools.items():
        fresh = sorted(cap for cap in caps if not si.granted(tool, cap, c.home, c.env))
        if fresh:
            si.grant([tool], fresh, source, c.home, c.env)
    fresh_opts = sorted(n for n in view.p_opts if not si.opted_in(n, c.home, c.env))
    if fresh_opts:
        si.opt_in(fresh_opts, source, c.home, c.env)
    if "project_files" in view.p_opts:
        grant_project_root(c, c.project_dir(), source)
    for spec in c.licenses:
        if not si.license_accepted(spec.partition("=")[0], c.home, c.env):
            si.accept_license(spec, source, c.home, c.env)


# =========================================================================== MCP probing

def recorded_entry(payload, tool):
    """A tool's recorded entry: ``tools`` first, then ``retired`` (a migrated or legacy manifest keeps Context Mode
    and RTK there); ``{}`` when the manifest knows nothing about it."""
    for key in ("tools", "retired"):
        group = (payload or {}).get(key)
        entry = group.get(tool) if isinstance(group, dict) else None
        if isinstance(entry, dict):
            return entry
    return {}


def major_of(version):
    match = re.match(r"\s*v?(\d+)", str(version or ""))
    return int(match.group(1)) if match else None


def probe_mcp(c, payload, tools, cm_major=None):
    """Handshake the given MCP tools in parallel. Returns {tool: {ok, tools, error, server}}."""
    results = {}
    jobs = {}
    projected = rt.mcp_entries(payload, host="claude", cm_major=cm_major)
    for tool in tools:
        try:
            spec = rt.launch_spec(payload, tool)
            if tool == "context_mode":  # Context Mode 2.x needs `server --agent <id>` to speak MCP
                spec["args"] = list(projected[rt.MCP_NAMES[tool]]["args"])
        except KeyError:
            results[tool] = {"ok": False, "tools": [], "error": "tool missing from manifest", "server": None}
            continue
        command = resolve_cmd(spec["command"], c.env)
        if not command:
            results[tool] = {"ok": False, "tools": [], "error": "%s is not installed (command %s not found)"
                             % (tool, spec["command"]), "server": None}
            continue
        jobs[tool] = ([command] + list(spec["args"]), spec["env"])
    if jobs:
        scratch = tempfile.mkdtemp(prefix="optimax-probe-")
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                futures = {tool: pool.submit(stack_probe.mcp_handshake, argv, c.child_env(extra, scratch),
                                             c.handshake_timeout)
                           for tool, (argv, extra) in jobs.items()}
                for tool, future in futures.items():
                    got = future.result()
                    results[tool] = {"ok": got["ok"], "tools": list(got["tools"]), "error": got["error"],
                                     "server": got["server_info"]}
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    return results


def handshake_summary(handshakes):
    return {tool: {"ok": h["ok"], "tools": len(h["tools"]), "error": h["error"]} for tool, h in handshakes.items()}


# =========================================================================== lean-ctx config helpers

def lean_literal(key, value):
    if key in LEAN_LIST_KEYS:
        return "[" + ", ".join(json.dumps(v) for v in value.split(",") if v) + "]"
    if value in ("true", "false"):
        return value
    if re.fullmatch(r"-?\d+", value):
        return value
    return json.dumps(value)


_HEADER = re.compile(r"^\s*\[(?!\[)(.+?)\]\s*(#.*)?$")
_KEY_PART = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([A-Za-z0-9_-]+))\s*(?:\.|$)""")


def _key_parts(dotted):
    """The names in a TOML dotted key; a quoted name equals the same bare name (``["setup"]`` is ``[setup]``)."""
    parts, pos = [], 0
    while pos < len(dotted):
        match = _KEY_PART.match(dotted, pos)
        if not match:
            return [dotted.strip()]
        parts.append(next(g for g in match.groups() if g is not None))
        pos = match.end()
    return parts


def _continuation_lines(lines):
    """For each ``[body, eol]`` line: True when it starts inside a multi-line string or an unfinished array or inline
    table, so a ``[`` or ``key =`` there is part of a value, not a table header or a key."""
    flags, delimiter, depth = [], None, 0
    for body, _ in lines:
        flags.append(delimiter is not None or depth > 0)
        if delimiter is None and depth == 0 and re.match(r"^\s*\[", body):
            continue  # a table header holds only keys
        pos = 0
        while pos < len(body):
            if delimiter is not None:
                end = body.find(delimiter, pos)
                while end > 0 and delimiter == '"""' and body[:end].endswith("\\") and not body[:end].endswith("\\\\"):
                    end = body.find(delimiter, end + 1)
                if end < 0:
                    break
                delimiter, pos = None, end + 3
                continue
            ch = body[pos]
            if ch == "#":
                break
            if ch in "\"'":
                if body.startswith(ch * 3, pos):
                    delimiter, pos = ch * 3, pos + 3
                    continue
                pos += 1
                while pos < len(body) and body[pos] != ch:
                    pos += 2 if ch == '"' and body[pos] == "\\" else 1
                pos += 1
                continue
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth = max(0, depth - 1)
            pos += 1
    return flags


def _split_lines(text):
    """[[body, eol], ...] with each line's own terminator ('' for an unterminated last line)."""
    out = []
    for raw in re.findall(r"[^\n]*\n|[^\n]+", text):
        body = raw.rstrip("\r\n")
        out.append([body, raw[len(body):]])
    return out


def _set_toml_key(lines, table, key, literal, eol):
    """Set ``key`` in ``table`` (None: the top level) on ``lines`` ([body, eol] pairs). An existing value is replaced
    in place (its indentation, spacing, inline comment and line ending stay); a new key goes after the table's last
    key. Raises ValueError for a multi-line value."""
    inside = _continuation_lines(lines)
    headers = [i for i, (body, _) in enumerate(lines) if re.match(r"^\s*\[", body) and not inside[i]]

    def terminate_last():
        if lines and not lines[-1][1]:
            lines[-1][1] = eol

    if table is None:
        start, end = 0, (headers[0] if headers else len(lines))
        anchor = -1
    else:
        found = [i for i in headers if _HEADER.match(lines[i][0]) and
                 _key_parts(_HEADER.match(lines[i][0]).group(1)) == _key_parts(table)]
        if not found:
            terminate_last()
            if lines and lines[-1][0].strip():
                lines.append(["", eol])
            lines.extend([["[%s]" % table, eol], ["%s = %s" % (key, literal), eol]])
            return
        anchor = found[0]
        start = anchor + 1
        nxt = [i for i in headers if i > anchor]
        end = nxt[0] if nxt else len(lines)
    pattern = re.compile(r"^(\s*(?:%s|\"%s\"|'%s')\s*=\s*)(.*)$" % ((re.escape(key),) * 3))
    last = anchor
    for i in range(start, end):
        match = None if inside[i] else pattern.match(lines[i][0])
        if match:
            rest = match.group(2).strip()
            if rest.startswith('"""') or rest.startswith("'''") or (rest.startswith("[") and "]" not in rest):
                raise ValueError("%s is a multi-line value; cannot edit it structurally" % key)
            body, vstart = lines[i][0], match.start(2)
            try:
                vend = stack_toml._scan_value(body, vstart)
            except stack_toml._ScanError:
                raise ValueError("%s has a value that cannot be edited structurally" % key)
            lines[i][0] = body[:vstart] + literal + body[vend:]
            return
        if lines[i][0].strip():
            last = i
    if last + 1 >= len(lines):
        terminate_last()
    lines.insert(last + 1, ["%s = %s" % (key, literal), eol])


def edit_leanctx_text(text, settings):
    """``text`` with each ``(dotted key, value)`` of ``settings`` set; only those value spans (or new lines) change."""
    text = text or ""
    eol = "\r\n" if "\r\n" in text else "\n"
    lines = _split_lines(text)
    for key, value in settings:
        table, _, name = key.rpartition(".")
        _set_toml_key(lines, table or None, name, lean_literal(name, value), eol)
    out = "".join(body + end for body, end in lines)
    if text and not text.endswith("\n"):  # the file had no final newline: it keeps none
        return out[:-len(eol)] if out.endswith(eol) else out
    return out if out.endswith("\n") else out + eol


def leanctx_settings(changes):
    out = []
    for change in changes:
        if change.kind == "command" and change.argv and len(change.argv) >= 5:
            out.append((change.argv[3], change.argv[4]))
    return out


class ConfigProblem(str):
    """Why a config file could not be used. ``unreadable`` is True when it was not read at all (no ``tomllib``, or
    not UTF-8), False when it was read and is not valid TOML."""
    unreadable = False


def _unreadable(reason):
    problem = ConfigProblem(reason)
    problem.unreadable = True
    return problem


def leanctx_state(c):
    """(text, parsed dict, error) of lean-ctx's config.toml; ``error`` is a :class:`ConfigProblem`."""
    path = hosts_mod.leanctx_config_path(c.home, c.env)
    text = read_text(path)
    if text is None and Path(path).exists():
        return None, None, _unreadable("%s exists but cannot be read as UTF-8 text" % path)
    if text is None or not text.strip():
        return text, {}, None
    if not stack_toml.available():
        return text, None, _unreadable("tomllib is unavailable on this Python (3.11+ needed to read lean-ctx config)")
    try:
        return text, stack_toml.loads(text), None
    except stack_toml.TomlEditError as exc:
        return text, None, ConfigProblem(str(exc).replace("config.toml is not valid TOML: ", ""))


def _dict(value):
    """``value`` when it is a mapping, else an empty one: state files may hold any shape."""
    return value if isinstance(value, dict) else {}


def as_list(value):
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    return [str(v) for v in value] if isinstance(value, list) else []


def plan_leanctx_execute_languages(c):
    """The write that adds python and javascript to lean-ctx's ``execute_allowed_languages`` (a union: languages the
    user already listed stay, in order). None when both are already allowed; a ``blocked`` Change when the config
    cannot be edited safely. Pure: writes nothing."""
    path = hosts_mod.leanctx_config_path(c.home, c.env)
    text, data, err = leanctx_state(c)
    if err is not None:
        why = "cannot be read" if getattr(err, "unreadable", False) else "is not valid TOML"
        return hosts_mod.Change(path, "blocked: lean-ctx config %s (%s); refusing to edit it" % (why, err),
                                text, text, kind="blocked", host="leanctx")
    current = as_list((data or {}).get(LEANCTX_EXECUTE_KEY))
    have = {name.lower() for name in current}
    missing = [name for name in LEANCTX_EXECUTE_LANGUAGES if name not in have]
    if not missing:
        return None
    try:
        after = edit_leanctx_text(text, [(LEANCTX_EXECUTE_KEY, ",".join(current + missing))])
    except ValueError as exc:
        return hosts_mod.Change(path, "blocked: lean-ctx config: %s" % exc, text, text, kind="blocked", host="leanctx")
    return hosts_mod.Change(path, "let LeanCTX ctx_execute run %s without an approval prompt (%s = [...])" % (
        " and ".join(missing), LEANCTX_EXECUTE_KEY), text, after, host="leanctx")


# =========================================================================== lean-ctx telemetry

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def leanctx_telemetry(c, command):
    """``on``, ``off`` or None (unknown): the environment opt-outs first, then ``lean-ctx telemetry status``."""
    if _truthy(c.env.get("DO_NOT_TRACK")) or str(c.env.get("LEAN_CTX_TELEMETRY", "")).strip().lower() in ("off", "0", "false"):
        return "off"
    if not command:
        return None
    rc, out, _err = c.ctx.runner([command, "telemetry", "status"], env=None, timeout=15)
    if rc != 0:
        return None
    match = re.search(r"preference:\s*(\w+)", ANSI.sub("", out), re.I)
    if not match:
        return None
    return "on" if match.group(1).lower() in ("enabled", "on") else "off"


# =========================================================================== install / update

def install_entries(c, view, action):
    manifest = c.manifest()
    entries = []
    for tool in c.tools:
        installed = c.cli_path(tool, manifest)
        entry = {"tool": tool, "installed": bool(installed), "path": installed}
        if action == "install" and installed:
            entry.update(status="skipped", message="already installed (use `update` to upgrade)", plan=None, steps=[])
            entries.append(entry)
            continue
        c.ctx.commands = dict(c.ctx.commands)
        plan = si.plan_install(tool, c.ctx, action=action)
        dry = si.run_plan(plan, dry_run=True, ctx=c.ctx)
        missing = view.unmet(plan.requires)
        entry.update(plan=plan, status="blocked" if plan.blocked else "planned", blocked=plan.blocked,
                     missing=missing, notes=list(plan.notes), steps=[
                         {"desc": s["desc"], "argv": s["argv"], "status": s["status"], "message": s["message"]}
                         for s in dry["steps"]])
        entries.append(entry)
    return entries


def public_entry(entry):
    return {k: v for k, v in entry.items() if k != "plan"}


def disclosures_for(c, tools=None):
    tools = tools or c.tools
    out = []
    if "leanctx" in tools:
        out.append(LEANCTX_TELEMETRY_NOTE)
    return out


def resolve_tools_for_mutation(c, cap):
    """Mutating commands must name tools; without --tools they act on tools that already hold consent."""
    if c.tools_explicit:
        return
    c.tools = [t for t in rt.ACTIVE_TOOLS if si.granted(t, cap, c.home, c.env)]
    if not c.tools:
        raise UsageError("pass --tools LIST|all: no tool holds %s consent yet" % cap)


def approve(c, view, plan_result, source_label):
    """Return None when approved, or an (result, code) refusal. Prompts on a TTY without --yes."""
    if c.args.yes:
        return None
    if c.tty and not c.json:
        show_plan(c, plan_result)
        c.plan_shown = True
        answer = str(c.input_fn("Proceed with this plan and record the consent listed above? [y/N] ")).strip().lower()
        if answer in ("y", "yes"):
            return None
        return dict(plan_result, ok=False, error="aborted: no consent was recorded and nothing was changed"), EXIT_REFUSED
    return dict(plan_result, ok=False,
                error="refusing to %s without --yes (no TTY to confirm): the plan above was not executed. "
                      "Review it, then re-run with --yes." % source_label), EXIT_REFUSED


def instruction_files(c):
    return [hosts_mod.claude_dir(c.home, c.env) / "CLAUDE.md", hosts_mod.codex_dir(c.home, c.env) / "AGENTS.md"]


def leanctx_instruction_targets(c):
    """(host, path) of the agent instruction files that lean-ctx writes its rules block into, for the selected hosts."""
    pairs = zip(("claude", "codex"), instruction_files(c))
    return [(host, path) for host, path in pairs if host in c.hosts]


def instruction_block_verdict(c):
    """(status, message) for lean-ctx's rules block in the selected hosts' instruction files: WARN while one remains."""
    blocks = {"balanced": [], "unbalanced": []}
    for _host, path in leanctx_instruction_targets(c):
        state = hosts_mod.leanctx_block_state(read_text(path))
        if state in blocks:
            blocks[state].append(str(path))
    if not (blocks["balanced"] or blocks["unbalanced"]):
        return "pass", "no lean-ctx rules block in the agent instruction files"
    parts = []
    if blocks["balanced"]:
        parts.append("lean-ctx rules block in %s (repair with --opt-in repair_tool_config removes it)"
                     % ", ".join(blocks["balanced"]))
    if blocks["unbalanced"]:
        parts.append("unbalanced lean-ctx markers in %s (left alone)" % ", ".join(blocks["unbalanced"]))
    return "warn", "; ".join(parts)


def host_config_files(c):
    return [hosts_mod.claude_json_path(c.home, c.env), hosts_mod.claude_settings_path(c.home, c.env),
            hosts_mod.codex_config_path(c.home, c.env), hosts_mod.codex_hooks_path(c.home, c.env)]


def snapshot_files(c):
    snap = {}
    for path in instruction_files(c) + host_config_files(c):
        try:
            snap[str(path)] = Path(path).read_bytes()
        except OSError:
            snap[str(path)] = None
    stamp = si.utc_now().replace(":", "").replace("-", "")
    root = rt.backups_dir(c.env, c.home) / (stamp + "-pre-install")
    for key, data in snap.items():
        if data is not None:
            target = root / hosts_mod._backup_name(Path(key))
            si.atomic_write(target, data.decode("utf-8", "surrogateescape"), mode=0o600, private_dir=True)
    rt.prune_backups(c.env, c.home)  # this copy is written after the consent save pruned; keep the bound
    return snap


def snapshot_instruction_files(c):
    snap = {}
    for path in instruction_files(c):
        try:
            snap[str(path)] = Path(path).read_bytes()
        except OSError:
            snap[str(path)] = None
    return snap


def restore_instruction_files(c, snap):
    """Updaters (lean-ctx update, brew upgrade) rewrite CLAUDE.md and AGENTS.md; put them back byte for byte."""
    restored = []
    for path in instruction_files(c):
        before = snap.get(str(path))
        try:
            now = path.read_bytes()
        except OSError:
            now = None
        if now == before:
            continue
        if before is None:
            path.unlink()
        else:
            si.atomic_write(path, before.decode("utf-8", "surrogateescape"), mode=path.stat().st_mode & 0o777
                             if path.exists() else 0o644)
        restored.append(str(path))
    return restored


def rewire_after_tool_change(c):
    """Re-converge host wiring (under the consent already recorded) after an installer or updater ran."""
    wired = [t for t in rt.ACTIVE_TOOLS if si.granted(t, "wire", c.home, c.env)]
    if not wired or not c.hosts:
        return None
    saved = c.tools
    c.tools = wired
    try:
        view = c.view(())
        w = build_wire(c, view, post_install=False)
        outcome = execute_wire(c, view, w, post_install=False)
    finally:
        c.tools = saved
    outcome["ok"] = not outcome["errors"] and not outcome["drift"]
    return outcome


def cmd_install(c, action):
    resolve_tools_for_mutation(c, "install")
    view = c.view(("install",))
    if not c.args.dry_run:
        require_toml(c, toml_reasons(c, view, action))
    entries = install_entries(c, view, action)
    result = {"command": action, "ok": True, "hosts": c.hosts, "tools": c.tools, "notes": [],
              "consent_needed": view.needed(),
              "disclosures": disclosures_for(c), "results": [public_entry(e) for e in entries]}
    if c.args.dry_run:
        result["dry_run"] = True
        result["ok"] = not any(e["status"] == "blocked" for e in entries)
        return result, EXIT_OK if result["ok"] else EXIT_FAIL
    refusal = approve(c, view, result, action)
    if refusal:
        return refusal
    record_consent(c, view, "stack.py %s %s" % (action, "--yes" if c.args.yes else "(interactive)"))
    result["consent_recorded"], result["consent_needed"] = result["consent_needed"], []
    ok = True
    snapshot = snapshot_files(c)
    ran = False
    try:
        for entry, shown in zip(entries, result["results"]):
            if entry["status"] == "skipped":
                continue
            ran = True
            plan = entry["plan"]
            res = si.run_plan(plan, dry_run=False, ctx=c.ctx)
            si.record_install(res, c.ctx)
            shown["steps"] = [{"desc": s["desc"], "argv": s["argv"], "status": s["status"], "message": s["message"],
                               "hint": s["hint"]} for s in res["steps"]]
            shown["version"], shown["path"] = res["version"], res["path"]
            if res["ok"]:
                shown["status"] = "installed"
            else:
                ok = False
                shown["status"] = "blocked" if plan.blocked else "failed"
                shown["error"] = res["error"]
    finally:
        restored = restore_instruction_files(c, snapshot) if ran else []
    if ran:
        result["instruction_files_restored"] = restored
        result["host_files_changed_by_installer"] = [
            key for key in map(str, host_config_files(c))
            if (Path(key).read_bytes() if Path(key).is_file() else None) != snapshot.get(key)]
        if result["instruction_files_restored"]:
            result["notes"] = ["an installer rewrote %s; restored byte for byte" % ", ".join(result["instruction_files_restored"])]
        if ok:
            rewired = rewire_after_tool_change(c)
            if rewired is not None:
                result["rewire"] = {k: rewired.get(k) for k in ("ok", "applied", "errors", "drift", "notes", "skipped")}
                ok = ok and bool(rewired["ok"])
    result["ok"] = ok
    if ok:
        migrate_as_side_effect(c, result)
    if ok and not result.get("rewire"):
        result["next"] = "run `stack.py wire --tools ... --yes` to wire the installed tools"
    return result, EXIT_OK if ok else EXIT_FAIL


# =========================================================================== wire

class Wire:
    """Everything `plan`, `wire`, `doctor` and `repair` need to know about wiring."""

    def __init__(self):
        self.failed_gates = set()  # opt-ins whose gated change cannot happen (decided while planning)
        self.wire_tools = []
        self.blocked = None
        self.skipped = {}
        self.env2 = {}
        self.payload = None
        self.changed = False
        self.before_text = None
        self.after_text = None
        self.token = None
        self.handshakes = {}
        self.disabled = None
        self.unknown = []
        self.items = []
        self.notes = []
        self.drift = []
        self.errors = []
        self.entries = {}
        self.eff_changes = []
        self.leanctx_cmd = None
        self.leanctx_cfg = []     # command Changes (effective, gated)
        self.leanctx_blocked = None
        self.instruction_plans = []  # lean-ctx rules block removals in CLAUDE.md / AGENTS.md (opt-in)
        self.post_plans = []
        self.env_plan = None
        self.service_plan = None
        self.gitignore_plan = None
        self.index_plan = None
        self.pending_gates = []
        self.with_rtk = False
        self.host_entries = {}
        self.cm_major = None
        self.telemetry = None
        self.cm_registered = False  # Context Mode still registered with some host, or unknown (its overlap rules stay live)
        self.cm_state = "absent"    # registered | absent | unknown
        self.base_url = si.AGENTMEMORY_BASE_URL
        self.surface = "mcp"
        self.switching = []       # routes to switch from CLI to the MCP surface
        self.fallback = []        # MCP names to restore before dropping their CLI routes
        self.routing = None
        self.routed = []          # the tools the routing line names
        self.remove_mcp = []      # MCP names whose Optimax-owned entries the cli surface removes


def _finals(changes):
    out = {}
    for change in changes:
        if change.kind == "write" and change.after is not None:
            key = str(change.path)
            out.setdefault(key, [change.before, change.after])[1] = change.after
    return out


def _file_item(change, gate=None, granted=True, before=None):
    after = change.after
    return {"id": "file:%s" % change.path, "kind": "file", "gate": gate, "granted": granted,
            "path": str(change.path), "host": change.host, "description": change.description,
            "diff": unified(before if before is not None else change.before, after, change.path)}


def _command_item(argv, description, gate=None, granted=True, ident=None, path=None):
    return {"id": ident or "cmd:%s" % " ".join(argv), "kind": "command", "gate": gate, "granted": granted,
            "path": path, "description": description, "argv": list(argv), "diff": ""}


def plan_hosts(c, view, w, flags):
    return hosts_mod.plan_all(
        w.entries, c.home, c.env, hosts=c.hosts, host_entries=w.host_entries, adopt=bool(c.args.adopt),
        disable_cm_plugin=flags.get("disable_cm_plugin", False), with_rtk=w.with_rtk,
        remove_conflicting_hooks=flags.get("remove_conflicting_hooks", False),
        leanctx_disabled_tools=None, leanctx_config=False, remove_mcp=w.remove_mcp)


def refuse_mcp_switch(tools, reason):
    return "cannot switch routed tools (%s) to MCP: %s. CLI routing is unchanged" % (", ".join(tools), reason)


def refuse_route_loss(w, reason):
    if w.switching:
        return refuse_mcp_switch(w.switching, reason)
    return "cannot restore MCP fallback for %s: %s. CLI routing is unchanged" % (", ".join(w.fallback), reason)


def plan_cli_fallback(c, view, w, previous):
    dropped = {rt.MCP_NAMES[t]: t for t in previous if t not in w.routed}
    if not dropped:
        return
    # The manifest is shared. Restore missing routes on each host without replacing an existing entry.
    hosts = list(dict.fromkeys(c.hosts + c.detected_hosts()))
    present = registered_mcp(c, dropped, hosts)
    missing = {h: [n for n in dropped if n not in present.get(h, ())] for h in hosts}
    w.fallback = [n for n in dropped if any(n in missing[h] for h in hosts)]
    omitted = [h for h in hosts if h not in c.hosts and missing[h]]
    unconsented = [n for n in w.fallback if not view.tool(dropped[n], "wire")]
    if unconsented:
        w.blocked = refuse_route_loss(w, "wire consent is missing for %s" % ", ".join(unconsented))
    elif omitted:
        w.blocked = refuse_route_loss(w, "include the hosts missing the MCP entries: %s" % ", ".join(omitted))
    elif w.fallback and hosts_mod.ci_active(c.env):
        w.blocked = refuse_route_loss(w, "CI or OPTIMAX_STACK_SKIP_HOST disables host writes")
    elif w.fallback:
        for name in w.fallback:
            tool = dropped[name]
            if not resolve_cmd(rt.launch_spec(w.payload, tool)["command"], c.env):
                w.blocked = refuse_route_loss(w, "the MCP launcher for %s does not resolve; "
                                              "install it or shorten the CLI paths" % tool)
                return
        w.host_entries = {h: {n: e for n, e in rt.mcp_entries(w.payload, host=h).items() if n in missing[h]}
                          for h in c.hosts}


def build_wire(c, view, post_install=True):
    w = Wire()
    w.surface = wire_surface(c)  # the early return below reports the surface that was asked for
    for tool in c.tools:
        if not view.tool(tool, "wire"):
            w.skipped[tool] = "no wire consent"
    manifest0 = c.manifest()
    candidates = [t for t in c.tools if t not in w.skipped]
    w.env2 = c.manifest_env()
    for tool in candidates:
        if not c.cli_path(tool, manifest0) or (w.surface == "mcp" and
                not resolve_cmd(rt.command_override(tool, w.env2), c.env)):
            w.skipped[tool] = "not installed"
    w.wire_tools = [t for t in candidates if t not in w.skipped]
    if w.surface == "mcp" and rt.surface_of(manifest0) == "cli":
        w.switching = recorded_cli_tools(manifest0)
        missing = [t for t in w.switching if t not in w.wire_tools]
        omitted_hosts = [h for h in c.detected_hosts() if h not in c.hosts]
        if missing:
            w.blocked = refuse_mcp_switch(missing, "include them in --tools and ensure their MCP launchers resolve")
        elif w.switching and omitted_hosts:
            w.blocked = refuse_mcp_switch(w.switching, "include every detected host (missing: %s); "
                                          "use --platform both" % ", ".join(omitted_hosts))
        elif w.switching and hosts_mod.ci_active(c.env):
            w.blocked = refuse_mcp_switch(w.switching, "CI or OPTIMAX_STACK_SKIP_HOST disables host writes")
        if w.blocked:
            return w
    if not w.wire_tools:
        w.notes.append("nothing to wire: no selected tool has both wire consent and an installed binary")
        return w
    versions = {t: v["version"] for t, v in c.versions(rt.ACTIVE_TOOLS, manifest0).items() if v["ok"]}
    token = rt.manifest_hash(c.env, c.home)
    surface_args = {}
    if w.surface == "cli":
        covered = [t for t in rt.ACTIVE_TOOLS if t in w.wire_tools or si.granted(t, "wire", c.home, c.env)]
        w.routing, w.routed = cli_routing_plan(c, covered)
        surface_args = {"surface": "cli", "cli_routing": w.routing}
    elif c.args.command == "wire":
        surface_args = {"surface": "mcp"}  # an mcp wire (--surface mcp, or a recorded mcp surface) drops the cli keys
    w.payload, w.changed = rt.plan_manifest(w.env2, c.home, versions=versions, **surface_args)
    # A resolvable override may be rejected by the manifest planner (e.g. graphify instead of graphify-mcp).
    missing = [t for t in w.switching if not resolve_cmd(rt.launch_spec(w.payload, t)["command"], c.env)]
    if missing:
        w.blocked = refuse_mcp_switch(missing, "the planned MCP launchers do not resolve")
        return w
    w.token = token
    path = rt.manifest_path(w.env2, c.home)
    w.before_text, w.after_text = read_text(path), encode_manifest(w.payload)
    if w.changed:
        w.items.append({"id": "manifest", "kind": "file", "gate": None, "granted": True, "path": str(path),
                        "description": "%s the Optimax context-stack manifest (optimax-context-stack/v1)" %
                                       ("update" if w.before_text else "create"),
                        "diff": unified(w.before_text, w.after_text, path)})
    # Only the MCP surface runs handshakes to compute lean-ctx disabled tools.
    probe = [t for t in MCP_TOOLS if t in w.wire_tools] if w.surface == "mcp" else []
    w.cm_state = hosts_mod.context_mode_state(c.home, c.env)
    # unknown (a config that could hold Context Mode cannot be read) is treated as still registered: never shrink
    w.cm_registered = w.cm_state != "absent"
    if "leanctx" in w.wire_tools and w.surface == "mcp":
        # Context Mode's tool list matters only while it is still registered (not yet retired): then LeanCTX must not
        # expose the names it serves
        wanted = ("context_mode", "agentmemory") if w.cm_registered else ("agentmemory",)
        probe += [t for t in wanted if t not in probe and
                  resolve_cmd(rt.launch_spec(w.payload, t)["command"], c.env)]
    w.cm_major = major_of(versions.get("context_mode") or recorded_entry(manifest0, "context_mode").get("version"))
    w.handshakes = probe_mcp(c, w.payload, probe, w.cm_major) if probe else {}
    lean = w.handshakes.get("leanctx")
    if w.surface == "cli":
        pass
    elif lean and lean["ok"]:
        got = stack_probe.leanctx_disabled_tools(lean["tools"], (w.handshakes.get("context_mode") or {}).get("tools", []),
                                                 (w.handshakes.get("agentmemory") or {}).get("tools", []),
                                                 cm_active=w.cm_registered)
        w.disabled, w.unknown = list(got), list(got.unknown)
        for other in ("context_mode", "agentmemory"):
            if other in probe and not w.handshakes[other]["ok"]:
                w.notes.append("disabled_tools computed without %s's tool list: %s" % (other, w.handshakes[other]["error"]))
        if w.unknown:
            w.notes.append("lean-ctx tools left enabled that are not known to be safe (review): " + ", ".join(w.unknown))
    elif "leanctx" in w.wire_tools:
        w.notes.append("lean-ctx MCP handshake failed (%s): disabled_tools cannot be computed" % (lean or {}).get("error"))
    # host planning
    wired_names = {rt.MCP_NAMES[t] for t in MCP_TOOLS if t in w.wire_tools}
    if w.surface == "cli":
        wired_names = set()
        previous = recorded_cli_tools(manifest0)
        plan_cli_fallback(c, view, w, previous)
        if w.blocked:
            w.items = []
            return w
        names = [rt.MCP_NAMES[t] for t in rt.ACTIVE_TOOLS if t in w.wire_tools]
        if getattr(c.args, "remove_mcp", False):
            # an MCP entry goes only when the recorded routing line names its tool, so no tool is left without a
            # route: a CLI that does not resolve, or one the 400-character cap dropped, keeps its MCP entry
            active = [t for t in rt.ACTIVE_TOOLS if t in w.wire_tools]
            paths = cli_paths(c, active)
            removable = [t for t in active if t in w.routed]
            if w.fallback:
                # These entries cannot go until the manifest actually advertises their replacement routes.
                deferred = [rt.MCP_NAMES[t] for t in removable if t not in previous]
                removable = [t for t in removable if t in previous]
                if deferred:
                    w.notes.append("--remove-mcp kept newly routed entries (%s) during MCP fallback; rerun to remove them"
                                   % ", ".join(deferred))
            w.remove_mcp = [rt.MCP_NAMES[t] for t in removable]
            kept = [rt.MCP_NAMES[t] for t in active if not paths.get(t)]
            dropped = [rt.MCP_NAMES[t] for t in active if paths.get(t) and t not in w.routed]
            if kept:
                w.notes.append("--remove-mcp kept the MCP entries of tools whose CLI does not resolve (%s); install "
                               "the CLI and re-run to remove them" % ", ".join(kept))
            if dropped:
                w.notes.append("--remove-mcp kept the MCP entries of tools the routing line left out to stay within "
                               "400 characters (%s); a shorter install path lets the line name them"
                               % ", ".join(dropped))
        else:
            left = registered_mcp(c, names)
            if left:
                w.notes.append("MCP entries stay registered (%s) and keep costing tool-schema tokens; re-run with "
                               "--remove-mcp to remove the ones Optimax wrote" %
                               "; ".join("%s: %s" % (h, ", ".join(n)) for h, n in sorted(left.items())))
    w.entries = {n: e for n, e in rt.mcp_entries(w.payload).items() if n in wired_names}
    if w.surface == "mcp":
        w.host_entries = {h: {n: e for n, e in rt.mcp_entries(w.payload, host=h, cm_major=w.cm_major).items()
                              if n in wired_names} for h in ("claude", "codex")}
    w.with_rtk = False  # RTK is retired: wire never adds its hook
    base = plan_hosts(c, view, w, {})
    gate_flags = {g: view.opt(g) for g in ("disable_cm_plugin", "remove_conflicting_hooks")}
    effective = plan_hosts(c, view, w, gate_flags) if any(gate_flags.values()) else base
    w.eff_changes = effective
    if w.switching or w.fallback:
        problem = next((ch.description for ch in effective if ch.kind in ("blocked", "drift")), None)
        if problem:
            w.blocked = refuse_route_loss(w, problem)
            w.items = []
            return w
        if w.fallback:
            w.notes.append("routing line dropped %s; wire will restore the missing Optimax MCP entries" %
                           ", ".join(w.fallback))
    base_finals = _finals(base)
    for change in base:
        if change.kind == "write" and change.changes_file:
            key = str(change.path)
            earlier = [i for i in w.items if i["kind"] == "file" and i["path"] == key and i["gate"] is None]
            if change.path and not earlier:
                w.items.append(_file_item(change))
            elif earlier:  # one item per file: a later write to it is merged in (first before, last after)
                item = earlier[0]
                before, after = base_finals[key]
                item["diff"] = unified(before, after, key)
                if change.description not in item["description"].split("; "):
                    item["description"] += "; " + change.description
        elif change.kind == "drift":
            w.drift.append(change.description)
            w.items.append({"id": "drift:%s" % change.description[:60], "kind": "drift", "gate": None, "granted": True,
                            "path": str(change.path), "description": change.description, "diff": ""})
        elif change.kind == "blocked":
            w.errors.append(change.description)
            w.items.append({"id": "blocked:%s" % change.path, "kind": "blocked", "gate": None, "granted": True,
                            "path": str(change.path), "description": change.description, "diff": ""})
        elif change.kind == "info":
            w.notes.append(change.description)
    for gate in ("disable_cm_plugin", "remove_conflicting_hooks"):
        with_gate = plan_hosts(c, view, w, {gate: True})
        gate_finals = _finals(with_gate)
        for path_key, (before, after) in gate_finals.items():
            prior = base_finals.get(path_key, [before, before])[1]
            if after != prior:
                desc = {"disable_cm_plugin": "disable the Context Mode Claude plugin (the shared MCP entry replaces it)",
                        "remove_conflicting_hooks": "remove conflicting lean-ctx hooks (rewrite/observe on Claude; "
                                                    "codex-pretooluse/session-start/observe on Codex)"}[gate]
                w.items.append({"id": "gate:%s:%s" % (gate, path_key), "kind": "file", "gate": gate,
                                "granted": view.opt(gate), "path": path_key, "description": desc,
                                "diff": unified(prior, after, path_key)})
                if not view.opt(gate) and gate not in w.pending_gates:
                    w.pending_gates.append(gate)
    # lean-ctx config (opt-in repair_tool_config)
    if "leanctx" in w.wire_tools:
        w.leanctx_cmd = w.payload["tools"]["leanctx"]["command"]
        cfg = hosts_mod.plan_leanctx_config(c.home, c.env, w.disabled, command=w.leanctx_cmd,
                                            shrink_cm_overlap=not w.cm_registered)
        granted = view.opt("repair_tool_config")
        for change in cfg:
            if change.kind == "command":
                w.leanctx_cfg.append(change)
                w.items.append(_command_item(change.argv, change.description, "repair_tool_config", granted))
            elif change.kind == "blocked":
                w.leanctx_blocked = change.description
                w.items.append({"id": "blocked:leanctx-config", "kind": "blocked", "gate": "repair_tool_config",
                                "granted": granted, "path": str(change.path), "description": change.description,
                                "diff": ""})
        if cfg and not granted and "repair_tool_config" not in w.pending_gates:
            w.pending_gates.append("repair_tool_config")
        if w.leanctx_cfg and not granted:
            w.notes.append("lean-ctx config commands run `lean-ctx config set ...` and need --opt-in repair_tool_config")
        # lean-ctx's marked rules block in CLAUDE.md / AGENTS.md: same opt-in, only the balanced block is removed
        w.instruction_plans = hosts_mod.plan_leanctx_instruction_blocks(leanctx_instruction_targets(c))
        for change in w.instruction_plans:
            if change.kind == "blocked":
                w.notes.append(change.description)
            elif change.changes_file:
                w.items.append(_file_item(change, gate="repair_tool_config", granted=granted))
        removing = any(ch.changes_file for ch in w.instruction_plans)
        if removing and not granted and "repair_tool_config" not in w.pending_gates:
            w.pending_gates.append("repair_tool_config")
    # lean-ctx telemetry (opt-in telemetry_off)
    if "leanctx" in w.wire_tools:
        w.telemetry = leanctx_telemetry(c, c.cli_path("leanctx", manifest0))
        if w.telemetry == "on":
            granted = view.opt("telemetry_off")
            w.items.append(_command_item([w.leanctx_cmd, "telemetry", "off"],
                                         "turn LeanCTX's pseudonymous product telemetry off", "telemetry_off", granted))
            if not granted and "telemetry_off" not in w.pending_gates:
                w.pending_gates.append("telemetry_off")
    # lean-ctx ctx_execute languages (opt-in leanctx_execute_languages; shown only once requested or consented: it
    # relaxes a security control, so it is never offered as a pending gate)
    if "leanctx" in w.wire_tools and view.opt(LEANCTX_EXECUTE_GATE):
        change = plan_leanctx_execute_languages(c)
        if change is not None and change.kind == "blocked":
            w.errors.append(change.description)
            w.items.append({"id": "blocked:leanctx-execute-languages", "kind": "blocked", "gate": LEANCTX_EXECUTE_GATE,
                            "granted": True, "path": str(change.path), "description": change.description, "diff": ""})
        elif change is not None:
            w.items.append(_file_item(change, gate=LEANCTX_EXECUTE_GATE, granted=True))
    # post-install host commands (wire only)
    cmds = {t: c.cli_path(t, manifest0) for t in ("agentmemory",)}
    c.ctx.commands = {t: p for t, p in cmds.items() if p}
    if post_install:
        done = load_post_install(c)
        for tool in ("agentmemory",):
            if tool == "agentmemory" and w.surface == "cli":
                continue  # `agentmemory connect` registers an MCP server; the cli surface reaches it by recall instead
            if tool in w.wire_tools:
                plan = si.post_install_plan(tool, c.hosts, c.ctx)
                steps = [s for s in plan.steps if " ".join(s.argv) not in done]
                if steps:
                    plan.steps = steps
                    w.post_plans.append(plan)
                    for step in steps:
                        w.items.append(_command_item(step.argv, step.describe()))
    # agentmemory .env block
    if "agentmemory" in w.wire_tools:
        env_plan = si.plan_agentmemory_env(c.ctx)
        w.env_plan = env_plan
        if env_plan["action"] == "skip-existing":
            if env_plan["differing"]:
                w.notes.append("an existing managed block from another tool sets these keys; it was left untouched; "
                               "differing values: " + json.dumps(_hidden_env_values(env_plan["differing"])))
        elif env_plan["action"] not in ("unchanged",) and env_plan["text"] is not None:
            before = read_text(env_plan["path"])
            w.items.append({"id": "file:%s" % env_plan["path"], "kind": "file", "gate": None, "granted": True,
                            "path": env_plan["path"], "description": "write the agentmemory .env managed block "
                            "(restart the agentmemory server afterwards)", "diff": unified(before, env_plan["text"], env_plan["path"])})
    # service (opt-in)
    if "agentmemory" in w.wire_tools:
        am_env = _dict(_dict(w.payload["tools"]["agentmemory"]).get("env")).get("AGENTMEMORY_URL") or "http://localhost:3111"
        w.base_url = am_env.rstrip("/")
        plan = si.plan_service(c.ctx, base_url=w.base_url)
        w.service_plan = plan
        granted = view.opt("service")
        if plan.blocked:
            if granted:
                w.errors.append("agentmemory service: %s" % plan.blocked)
                w.failed_gates.add("service")
        else:
            for step in plan.steps:
                if step.kind == "command":
                    w.items.append(_command_item(step.argv, step.describe(), "service", granted))
                else:
                    w.items.append({"id": "action:%s:%s" % (step.action, step.params.get("path", "")), "kind": "action",
                                    "gate": "service", "granted": granted, "path": step.params.get("path"),
                                    "description": step.describe(), "diff": ""})
            if not granted and "service" not in w.pending_gates:
                w.pending_gates.append("service")
    # project files (opt-in, for one repository root)
    project = c.project_dir()
    if view.project_refused:  # the opt-in was given with this command for a root that cannot take it: a failure
        w.errors.append("project files not changed and the project_files opt-in not recorded: %s" % view.project_refused)
        w.failed_gates.add("project_files")
    elif c.project is not None or view.project(project):
        refusal = project_refusal(c, project)
        granted = view.project(project)
        if refusal and granted:  # granted earlier for this root, which no longer qualifies: report it, keep the grant
            w.errors.append("project files not changed: %s" % refusal)
            w.failed_gates.add("project_files")
        elif refusal:
            w.notes.append("project files not changed: %s" % refusal)
        if "agentmemory" in w.wire_tools and not refusal:
            plan = si.plan_gitignore_block(project)
            w.gitignore_plan = plan
            if plan["action"] == "refused":
                if granted:  # the opt-in is for a change that cannot happen: a failure, not a note
                    w.errors.append("project .gitignore not changed: %s" % plan["reason"])
                    w.failed_gates.add("project_files")
                else:
                    w.notes.append("project .gitignore not changed: %s" % plan["reason"])
            elif plan["action"] != "unchanged":
                before = read_text(plan["path"])
                w.items.append({"id": "file:%s" % plan["path"], "kind": "file", "gate": "project_files", "granted": granted,
                                "path": plan["path"], "description": "add the agentmemory managed block to .gitignore",
                                "diff": unified(before, plan["text"], plan["path"])})
                if not granted and "project_files" not in w.pending_gates:
                    w.pending_gates.append("project_files")
    return w


def post_install_path(c):
    return c.ctx.stack_home / "post_install.json"


def load_post_install(c):
    data = read_json(post_install_path(c))
    return set(data.get("done", [])) if data and isinstance(data.get("done"), list) else set()


def save_post_install(c, done):
    si.atomic_write(post_install_path(c), json.dumps({"schema": 1, "done": sorted(done)}, indent=2) + "\n",
                     mode=0o600, private_dir=True)


def wire_view_result(c, w):
    return {"surface": w.surface, "cli_routing": w.routing, "items": w.items, "blocked": w.blocked,
            "skipped_tools": w.skipped,
            "handshakes": handshake_summary(w.handshakes), "disabled_tools": w.disabled, "notes": w.notes,
            "errors": list(w.errors), "drift": list(w.drift), "pending_opt_ins": sorted(w.pending_gates)}


def run_leanctx_config(c, w, result):
    """Apply lean-ctx config: `lean-ctx config set` first; structural edit of config.toml when the CLI
    lacks the verb or did not persist the change."""
    if hosts_mod.ci_active(c.env):
        result["host_writes_skipped"] = True
        result["notes"].append("lean-ctx config not changed (CI or OPTIMAX_STACK_SKIP_HOST is set): re-run outside CI "
                               "to apply the repair_tool_config changes")
        return
    plan = si.Plan(tool="leanctx", action="config", capability="repair_tool_config",
                   requires={"opt_ins": ["repair_tool_config"]})
    for change in w.leanctx_cfg:
        plan.steps.append(si.Step(kind="command", argv=list(change.argv), desc=" ".join(change.argv), timeout=60))
    res = si.run_plan(plan, dry_run=False, ctx=c.ctx)
    if not res["ok"]:
        result["notes"].append("`lean-ctx config set` did not succeed (%s); editing config.toml structurally" %
                               (res.get("error") or "unknown error"))
    remaining = [ch for ch in hosts_mod.plan_leanctx_config(c.home, c.env, w.disabled, command=w.leanctx_cmd,
                                                            shrink_cm_overlap=not w.cm_registered)
                 if ch.kind == "command"]
    if remaining:
        path = hosts_mod.leanctx_config_path(c.home, c.env)
        before = read_text(path)
        try:
            after = edit_leanctx_text(before, leanctx_settings(remaining))
        except ValueError as exc:
            result["errors"].append("lean-ctx config: %s" % exc)
            return
        change = hosts_mod.Change(path, "update lean-ctx config.toml structurally", before, after, host="leanctx")
        applied = hosts_mod.apply([change], c.env, c.home)
        result["errors"].extend(applied.errors)
        result["applied"].extend(applied.applied)
        result["backups"].extend(applied.backups)
    recheck = hosts_mod.plan_leanctx_config(c.home, c.env, w.disabled, command=w.leanctx_cmd,
                                            shrink_cm_overlap=not w.cm_registered)
    left = [ch for ch in recheck if ch.kind == "command"]
    unverified = [ch for ch in recheck if ch.kind == "blocked"]
    if unverified:  # the post-check could not run: never report success on a config that was not re-read
        result["errors"].append("lean-ctx config could not be checked after the update, so the change is not "
                                "reported as done: %s" % unverified[0].description)
    if left:
        result["errors"].append("lean-ctx config still lacks: " + "; ".join(" ".join(ch.argv[3:]) for ch in left))


def apply_wire_manifest(c, w, result):
    if w.changed:
        try:
            rt.write_manifest(w.payload, w.token, w.env2, c.home)
            result["applied"].append(result["manifest"]["path"])
            result["manifest"]["changed"] = True
        except (rt.ManifestConflict, rt.ForbiddenPath, ValueError, OSError) as exc:
            result["errors"].append("manifest not written: %s" % exc)
            return False
    return True


def execute_wire(c, view, w, post_install=True):
    result = {"applied": [], "backups": [], "errors": list(w.errors), "notes": list(w.notes), "drift": list(w.drift),
              "host_writes_skipped": False}
    failed = set()  # opt-ins whose gated step failed: an opt-in is not kept for a change that did not happen
    ci = hosts_mod.ci_active(c.env)
    # 1. shared manifest, except when dropping CLI routes that need MCP registration first
    result["manifest"] = {"path": str(rt.manifest_path(w.env2, c.home)), "changed": False}
    if w.blocked:
        result["errors"].append(w.blocked)
        return result
    if not (w.switching or w.fallback) and not apply_wire_manifest(c, w, result):
        result["failed_opt_ins"] = sorted(si.OPT_INS)  # nothing after the manifest ran: no opt-in is kept for it
        return result
    # 2. each tool's own host commands (first wiring only)
    if post_install and w.post_plans:
        if ci:
            result["host_writes_skipped"] = True
            result["notes"].append("CI/OPTIMAX_STACK_SKIP_HOST set: host commands (graphify install, agentmemory connect) skipped")
        else:
            # Tool commands such as `graphify install` may rewrite CLAUDE.md / AGENTS.md; whatever happens
            # (failure or exception), put the instruction files back byte for byte before going on.
            snap = snapshot_instruction_files(c)
            done = load_post_install(c)
            try:
                for plan in w.post_plans:
                    res = si.run_plan(plan, dry_run=False, ctx=c.ctx)
                    for step, shown in zip(plan.steps, res["steps"]):
                        if shown["status"] == "ok":
                            done.add(" ".join(step.argv))
                    if not res["ok"]:
                        result["errors"].append("%s host command failed: %s" % (plan.tool, res["error"]))
            finally:
                save_post_install(c, done)
                restored = restore_instruction_files(c, snap)
                if restored:
                    result["instruction_files_restored"] = restored
                    result["notes"].append("a tool command rewrote %s; restored byte for byte" % ", ".join(restored))
    # 3. agentmemory .env
    if w.env_plan and w.env_plan["action"] not in ("unchanged", "skip-existing"):
        if ci:
            result["host_writes_skipped"] = True
            result["notes"].append("CI/OPTIMAX_STACK_SKIP_HOST set: the agentmemory .env block was not written")
        else:
            env_res = si.apply_agentmemory_env(c.ctx)
            if env_res["written"]:
                result["applied"].append(env_res["path"])
                result["notes"].append(env_res.get("note", ""))
    # 4. host files, planned fresh after the host commands above
    gate_flags = {g: view.opt(g) for g in ("disable_cm_plugin", "remove_conflicting_hooks")}
    if w.entries or w.fallback or w.remove_mcp or w.with_rtk or gate_flags["remove_conflicting_hooks"]:
        changes = plan_hosts(c, view, w, gate_flags)
        for change in changes:
            if change.kind == "drift" and change.description not in result["drift"]:
                result["drift"].append(change.description)
            elif change.kind == "blocked":
                result["errors"].append(change.description)
        applied = hosts_mod.apply(changes, c.env, c.home)
        if applied.skipped:
            result["host_writes_skipped"] = True
            result["notes"].append(applied.reason)
        result["applied"].extend(applied.applied)
        result["backups"].extend(applied.backups)
        result["errors"].extend(applied.errors)
        result["notes"].extend(n for n in applied.notes if n not in result["notes"])
        if applied.errors or any(ch.kind == "blocked" for ch in changes):
            failed.update(g for g, on in gate_flags.items() if on)
    if w.switching or w.fallback:
        registered = not (result["errors"] or result["drift"] or result["host_writes_skipped"])
        if not registered or not apply_wire_manifest(c, w, result):
            reason = "host registration did not complete" if not registered else "the manifest could not be written"
            note = refuse_route_loss(w, reason)
            result["notes"].append(note)
            result["errors"].append(note)
            host_gates = {g for g, on in gate_flags.items() if on}
            result["failed_opt_ins"] = sorted((set(si.OPT_INS) - host_gates) | failed)
            return result
    # 5. lean-ctx config (opt-in)
    if view.opt("repair_tool_config") and "leanctx" in w.wire_tools:
        errors_before = len(result["errors"])
        if w.leanctx_blocked:
            result["errors"].append(w.leanctx_blocked)
        elif w.leanctx_cfg:
            run_leanctx_config(c, w, result)
        if len(result["errors"]) > errors_before:
            failed.add("repair_tool_config")
    # 5b. lean-ctx rules block in CLAUDE.md / AGENTS.md (opt-in; balanced markers only, backed up)
    writes = [ch for ch in w.instruction_plans if ch.changes_file]
    if view.opt("repair_tool_config") and writes:
        errors_before = len(result["errors"])
        applied = hosts_mod.apply(writes, c.env, c.home)
        if applied.skipped:
            result["host_writes_skipped"] = True
            result["notes"].append(applied.reason)
        result["applied"].extend(applied.applied)
        result["backups"].extend(applied.backups)
        result["errors"].extend(applied.errors)
        if applied.errors:
            failed.add("repair_tool_config")
    # 5c. lean-ctx telemetry off (opt-in)
    if view.opt("telemetry_off") and w.telemetry == "on":
        if ci:
            result["notes"].append("lean-ctx telemetry not changed (CI)")
        else:
            rc, _out, err = c.ctx.runner([w.leanctx_cmd, "telemetry", "off"], env=None, timeout=30)
            if rc != 0:
                failed.add("telemetry_off")
                result["errors"].append("`lean-ctx telemetry off` failed (rc=%s): %s" % (rc, err.strip()[:200]))
            else:
                result["notes"].append("lean-ctx telemetry is off")
    # 5d. lean-ctx ctx_execute languages (opt-in; planned fresh because step 5 may have rewritten the config)
    if view.opt(LEANCTX_EXECUTE_GATE) and "leanctx" in w.wire_tools:
        change = plan_leanctx_execute_languages(c)
        if change is not None and change.kind == "blocked":
            failed.add(LEANCTX_EXECUTE_GATE)
            result["errors"].append(change.description)
        elif change is not None:
            applied = hosts_mod.apply([change], c.env, c.home)
            if applied.skipped:
                result["host_writes_skipped"] = True
                result["notes"].append(applied.reason)
            result["applied"].extend(applied.applied)
            result["backups"].extend(applied.backups)
            result["errors"].extend(applied.errors)
            if applied.errors:
                failed.add(LEANCTX_EXECUTE_GATE)
    # 6. agentmemory service (opt-in)
    if view.opt("service") and w.service_plan is not None and not w.service_plan.blocked:
        if ci:
            result["notes"].append("service not started (CI)")
        else:
            res = si.run_plan(w.service_plan, dry_run=False, ctx=c.ctx)
            if not res["ok"]:
                failed.add("service")
                result["errors"].append("agentmemory service: %s" % res["error"])
            else:
                result["notes"].append(w.service_plan.notes[-1] if any("not restarted" in n for n in w.service_plan.notes)
                                       else "agentmemory service started")
    # 7. project files (opt-in, for this repository root only)
    if view.project(c.project_dir()) and not project_refusal(c, c.project_dir()) and ci and (
            w.gitignore_plan is not None or w.index_plan is not None):
        result["host_writes_skipped"] = True
        result["notes"].append("CI/OPTIMAX_STACK_SKIP_HOST set: project files (.gitignore block, Graphify index) were "
                               "not written or run")
    elif view.project(c.project_dir()) and not project_refusal(c, c.project_dir()):
        if w.gitignore_plan is not None and w.gitignore_plan["action"] not in ("unchanged", "refused"):
            try:
                g = si.apply_project_gitignore(c.project_dir(), c.ctx)
            except OSError as exc:
                g = None
                failed.add("project_files")
                result["errors"].append("project .gitignore not written: %s" % (getattr(exc, "strerror", None) or exc))
            if g is not None and g["action"] == "refused":  # the file changed since the plan was made
                failed.add("project_files")
                result["errors"].append("project .gitignore not changed: %s" % g["reason"])
            elif g is not None and g["written"]:
                result["applied"].append(g["path"])
        if w.index_plan is not None and not w.index_plan.blocked:
            res = si.run_plan(w.index_plan, dry_run=False, ctx=c.ctx)
            result["notes"].extend(w.index_plan.disclosures)
            if not res["ok"]:
                failed.add("project_files")
                result["errors"].append("graphify index: %s" % res["error"])
    result["failed_opt_ins"] = sorted(failed | w.failed_gates)
    result["errors"] = list(dict.fromkeys(result["errors"]))  # a problem seen at planning and again at apply is one problem
    return result


def cmd_wire(c, repair=False):
    if getattr(c.args, "remove_mcp", False) and wire_surface(c) != "cli":
        raise UsageError("--remove-mcp removes MCP entries for the cli surface: use it with `wire --surface cli`")
    if not c.hosts:
        raise UsageError("no Claude Code or Codex configuration directory found under %s; pass --platform "
                         "claude|codex|both" % c.home)
    resolve_tools_for_mutation(c, "wire")
    caps = ("wire", "install") if repair and c.tools_explicit else ("wire",)
    view = c.view(caps)
    require_toml(c, toml_reasons(c, view, "repair" if repair else "wire"))
    w = build_wire(c, view, post_install=not repair)
    if w.fallback and w.host_entries.get("codex"):
        require_toml(c, ["restoring the Codex MCP entries in %s" % hosts_mod.codex_config_path(c.home, c.env)])
    result = {"command": "repair" if repair else "wire", "ok": True, "hosts": c.hosts, "tools": c.tools,
              "consent_needed": view.needed(), "disclosures": disclosures_for(c), **wire_view_result(c, w)}
    if w.blocked:
        result["ok"] = False
        result["notes"].append(w.blocked)
        if c.args.dry_run:
            result["dry_run"] = True
        return result, EXIT_FAIL
    if c.args.dry_run:
        result["dry_run"] = True
        result["ok"] = not w.errors and not w.drift  # the same test as the real run
        if w.drift:
            result["notes"].append("drifting entries would be left unchanged; re-run with --adopt to overwrite them")
        return result, EXIT_OK if result["ok"] else EXIT_FAIL
    refusal = approve(c, view, result, "repair" if repair else "wire")
    if refusal:
        return refusal
    source = "stack.py %s %s" % (result["command"], "--yes" if c.args.yes else "(interactive)")
    record_consent(c, view, source)
    result["consent_recorded"], result["consent_needed"] = result["consent_needed"], []
    withdrawn = opt_out(c, c.opt_outs, source)
    if withdrawn:
        result["opt_ins_withdrawn"] = withdrawn
        result["notes"].append("withdrew opt-in %s: it no longer applies to wire or repair; files already changed "
                               "stay as they are" % ", ".join(withdrawn))
    pre = {"installs": []}
    if repair:
        missing = [t for t in c.tools if not c.cli_path(t, c.manifest()) and view.tool(t, "install")]
        for tool in missing:
            entries = [e for e in install_entries(c, view, "install") if e["tool"] == tool]
            for entry in entries:
                if entry["status"] == "planned":
                    res = si.run_plan(entry["plan"], dry_run=False, ctx=c.ctx)
                    si.record_install(res, c.ctx)
                    pre["installs"].append({"tool": tool, "ok": res["ok"], "error": res["error"]})
        if missing:
            w = build_wire(c, view, post_install=False)
    outcome = execute_wire(c, view, w, post_install=not repair)
    result.update(outcome)
    forget_failed_opt_ins(c, result, outcome.get("failed_opt_ins", ()), "stack.py %s: the gated change failed"
                          % result["command"])
    result["handshakes"] = handshake_summary(w.handshakes)
    result["disabled_tools"] = w.disabled
    result["installs"] = pre["installs"]
    for item in pre["installs"]:
        if not item["ok"]:
            result["errors"].append("install of %s failed: %s" % (item["tool"], item["error"]))
    result["ok"] = not result["errors"] and not result["drift"]
    if result["drift"]:
        result["notes"].append("left drifting entries unchanged; re-run with --adopt to overwrite them")
    if not result["ok"] and not result.get("error"):
        result["error"] = "; ".join(result["errors"] + result["drift"])
    return result, EXIT_OK if result["ok"] else EXIT_FAIL


# =========================================================================== verify

def _hook_events(data):
    if not isinstance(data, dict):
        return {}
    return data["hooks"] if isinstance(data.get("hooks"), dict) else {k: v for k, v in data.items() if isinstance(v, list)}


# lean-ctx hooks that stay wired on Claude by design: hosts_mod.CLAUDE_REMOVE never removes them.
CLAUDE_KEPT_HOOKS = (("lean-ctx", ("hook", "redirect")), ("lean-ctx", ("hook", "read-dedup")))


def _find_hooks(events, specs):
    found = []
    for event, groups in events.items():
        for group in groups if isinstance(groups, list) else []:
            for hook in hosts_mod._group_hooks(group):
                if hosts_mod._hook_in(hook, specs):
                    found.append("%s: %s" % (event, hook.get("command")))
    return found


# agentmemory's log markers for a failed worker download (its state/http workers come from api.workers.iii.dev).
AGENTMEMORY_REGISTRY_MARKERS = ("Worker registry unavailable", "REGISTRY_UNREACHABLE")
AGENTMEMORY_WORKER_HINT = ("agentmemory could not download its state/http workers from api.workers.iii.dev: allow that "
                           "host (firewall or network policy), or build them and set AGENTMEMORY_WORKER_BIN_DIR to a "
                           "directory containing executable `state` and `http` binaries")


# lean-ctx environment switches that hide one of the tools Context Mode used to supply (any truthy value hides it)
LEANCTX_HIDING_FLAGS = {"LEANCTX_DISABLE_SANDBOX_MCP": "ctx_execute", "LEANCTX_DISABLE_FETCH_MCP": "ctx_url_read",
                        "LEANCTX_DISABLE_FTS": "ctx_search"}


def _truthy(value):
    return value is not None and str(value).strip().lower() not in ("", "0", "false", "no", "off")


def _overlap_in(values):
    """The execute/search/fetch/index family names among a host's tool lists (``mcp__leanctx__`` prefix ignored)."""
    names = [str(v).rsplit("__", 1)[-1] for v in as_list(values)]
    return stack_probe.leanctx_cm_overlap_names(names)


def _env_hides(env, where):
    out = []
    for name, tool in LEANCTX_HIDING_FLAGS.items():
        if name in env and _truthy(env[name]):
            out.append("%s=%s in %s hides %s" % (name, REDACTED, where, tool))  # the flag's value is an env value
    if str(env.get("LEANCTX_PRIMARY_FTS", "")).strip().lower() == "context_mode":
        out.append("LEANCTX_PRIMARY_FTS=context_mode in %s hands search to Context Mode" % where)
    hidden = _overlap_in(env.get("LEAN_CTX_DISABLED_TOOLS"))
    if hidden:
        out.append("LEAN_CTX_DISABLED_TOOLS in %s hides %s" % (where, ", ".join(hidden)))
    return out


def leanctx_hidden_by_host(c, lean_cfg, lean_cfg_err=None):
    """(found, unknown): host-level settings that still hide LeanCTX's execute, search, fetch or index tools (Context
    Mode is retired), and the config files that could not be read, so what they hide is unknown."""
    found, unknown = [], []
    if lean_cfg_err is not None:
        unknown.append("lean-ctx config.toml: %s" % lean_cfg_err)
    hidden = _overlap_in((lean_cfg or {}).get("disabled_tools"))
    if hidden:
        found.append("lean-ctx config.toml disabled_tools hides %s (wire/repair with --opt-in repair_tool_config "
                     "removes them)" % ", ".join(hidden))
    found += _env_hides(c.env, "the environment")

    def from_servers(servers, host, where):
        for name, entry in (servers.items() if isinstance(servers, dict) else []):
            if stack_probe._canonical_tool(name) != "leanctx" or not isinstance(entry, dict):
                continue
            found.extend(_env_hides(entry.get("env") if isinstance(entry.get("env"), dict) else {},
                                    "%s %s entry '%s'" % (host, where, name)))
            for key in ("disabledTools", "disabled_tools"):
                names = _overlap_in(entry.get(key))
                if names:
                    found.append("%s %s entry '%s' %s hides %s" % (host, where, name, key, ", ".join(names)))

    if "claude" in c.hosts:
        claude_json = read_json(hosts_mod.claude_json_path(c.home, c.env)) or {}
        settings = read_json(hosts_mod.claude_settings_path(c.home, c.env)) or {}
        from_servers(claude_json.get("mcpServers"), "claude", "~/.claude.json")
        from_servers(settings.get("mcpServers"), "claude", "settings.json")
        names = _overlap_in(settings.get("disabledTools"))
        if names:
            found.append("claude settings.json disabledTools hides %s" % ", ".join(names))
    if "codex" in c.hosts:
        text = read_text(hosts_mod.codex_config_path(c.home, c.env)) or ""
        if text:
            try:
                from_servers(stack_toml.loads(text).get(stack_toml.ROOT), "codex", "config.toml")
            except stack_toml.TomlEditError as exc:
                unknown.append("codex config.toml: %s" % exc)
    return found, unknown


def run_verify(c):
    tools = c.tools
    checks, notes = [], []

    def add(ident, status, message, **detail):
        checks.append({"id": ident, "status": status, "message": message, "detail": detail})

    manifest, source = rt.load_with_source(c.env, c.home)
    path = c.manifest_file()
    if source == "legacy":
        add("manifest", "warn", "only the legacy %s manifest exists (%s); run `stack.py migrate` to write %s"
            % (rt.LEGACY_MANIFEST_SCHEMA, rt.legacy_manifest_path(c.env, c.home), path))
        payload, _ = rt.plan_manifest(c.manifest_env(), c.home)
    elif not manifest:
        add("manifest", "fail", "no valid manifest at %s; run `stack.py wire --tools all --yes`" % path)
        payload, _ = rt.plan_manifest(c.manifest_env(), c.home)
    else:
        # only the active tools' commands must resolve: a retired tool's binary may be uninstalled
        verdict = rt.validate(manifest, require_commands=True, env=c.env, required_tools=rt.ACTIVE_TOOLS)
        # the warnings (e.g. an OPTIMAX_<TOOL>_COMMAND override that is not used) are reported whatever the verdict
        shown = [w for w in verdict["warnings"] if not w.split(" ", 1)[0] in rt.RETIRED_TOOLS]
        if not verdict["valid"]:
            message = "manifest at %s is invalid: %s" % (path, "; ".join(verdict["errors"]))
            if shown:
                message += "; warnings: " + "; ".join(shown)
            add("manifest", "fail", message, errors=verdict["errors"], warnings=shown)
        elif shown:
            add("manifest", "warn", "manifest valid with warnings: %s" % "; ".join(shown), warnings=shown)
        else:
            add("manifest", "pass", "manifest valid (%s)" % path)
        payload = manifest
    surface = rt.surface_of(payload if manifest else None)
    cli = surface == "cli"
    add("surface", "pass", "context surface: %s%s" % (
        surface, " (the stack is reached through its CLIs; no MCP handshake is run)" if cli else " (MCP servers)"))
    # binaries and versions
    versions = c.versions(tools, manifest or None)
    for tool in tools:
        info = versions[tool]
        if info["ok"]:
            add("tool:%s" % tool, "pass", "%s %s (%s)" % (tool, info["version"], info["path"]))
        else:
            add("tool:%s" % tool, "fail", "%s: %s" % (tool, info["error"]))
    if cli:
        paths = cli_paths(c, tools)
        for tool in tools:
            path = paths.get(tool)
            add("cli:%s" % tool, "pass" if path else "fail",
                "%s CLI resolves to %s" % (CLI_BINARIES[tool], path) if path else
                "the %s CLI does not resolve on PATH or in ~/.optimax/stack/bin (the session reaches %s through it)"
                % (CLI_BINARIES[tool], tool), path=path)
        if not (manifest or {}).get("cli_routing"):
            add("cli-routing", "warn", "the manifest records no cli_routing line, so SessionStart cannot name the CLIs; "
                "re-run `stack.py wire --surface cli --yes`")
        else:
            stale = stale_routing_warning(c, manifest)
            add("cli-routing", "warn" if stale else "pass", stale or "the recorded cli_routing line is current")
    # MCP handshakes (none under the cli surface)
    mcp_tools = [t for t in MCP_TOOLS if t in tools] if not cli else []
    lean_cfg_text, lean_cfg, lean_cfg_err = leanctx_state(c) if "leanctx" in tools else (None, {}, None)
    disabled_cfg = set(as_list((lean_cfg or {}).get("disabled_tools"))) | set(
        as_list(c.env.get("LEAN_CTX_DISABLED_TOOLS")))
    cm_version = (versions.get("context_mode") or {}).get("version") if "context_mode" in versions else None
    cm_major = major_of(cm_version or recorded_entry(payload, "context_mode").get("version"))
    probes = probe_mcp(c, payload, mcp_tools, cm_major) if mcp_tools else {}
    exposed = {}
    for tool in mcp_tools:
        got = probes[tool]
        name = rt.MCP_NAMES[tool]
        if not got["ok"]:
            add("mcp:%s" % name, "fail", "%s MCP handshake failed: %s" % (name, got["error"]))
            continue
        names = list(got["tools"])
        if tool == "leanctx":
            names = [t for t in names if t not in disabled_cfg]
        exposed[tool] = names
        server = got["server"] or {}
        add("mcp:%s" % name, "pass", "%s: %d tools%s" % (name, len(names), " (%s %s)" % (
            server.get("name"), server.get("version")) if server.get("name") else ""), tools=names)
    guarded = [t for t in ("leanctx", "context_mode", "agentmemory") if t in exposed]
    if len(guarded) >= 2:
        overlap = {}
        for i, a in enumerate(guarded):
            for b in guarded[i + 1:]:
                for name in sorted(set(exposed[a]) & set(exposed[b])):
                    overlap.setdefault(name, []).extend([rt.MCP_NAMES[a], rt.MCP_NAMES[b]])
        if overlap:
            add("mcp-overlap", "fail", "tool names exposed by more than one server: " + ", ".join(
                "%s (%s)" % (n, "/".join(sorted(set(o)))) for n, o in sorted(overlap.items())))
        else:
            add("mcp-overlap", "pass", "no overlapping tool names across %s" % ", ".join(rt.MCP_NAMES[t] for t in guarded))
    cm_state = hosts_mod.context_mode_state(c.home, c.env)
    cm_registered = cm_state != "absent"  # unknown keeps the overlap tools hidden, as when it is registered
    if "leanctx" in exposed:
        shell = [t for t in exposed["leanctx"] if "shell" in str(t).lower()]
        add("leanctx-no-shell", "fail" if shell else "pass",
            ("lean-ctx still exposes shell tools (%s): the shell is the plain host shell, so LeanCTX's compressing shell "
             "must stay disabled (run wire/repair with --opt-in repair_tool_config)" % ", ".join(shell)) if shell else
            "lean-ctx exposes no shell tool", tools=shell)
        still = stack_probe.leanctx_disabled_tools(exposed["leanctx"], [], exposed.get("agentmemory", []),
                                                   cm_active=cm_registered)
        rest = [t for t in still if t not in shell]
        if rest:
            add("leanctx-disabled-tools", "fail", "lean-ctx still exposes tools that another tool owns (memory, graph, "
                "sessions) or that collide with agentmemory (disabled_tools incomplete): " + ", ".join(rest),
                tools=rest)
        else:
            add("leanctx-disabled-tools", "pass", "lean-ctx exposes only the tools it owns")
        if still.unknown:
            notes.append("lean-ctx tools not known to be safe (review): " + ", ".join(still.unknown))
        if cm_state == "absent":
            hidden, unknown = leanctx_hidden_by_host(c, lean_cfg, lean_cfg_err)
            if hidden:
                add("leanctx-hidden-tools", "warn", "settings still hide LeanCTX's execute, search or fetch tools, "
                    "which replace Context Mode's: " + "; ".join(hidden), findings=hidden, unknown=unknown)
            elif unknown:
                add("leanctx-hidden-tools", "warn", "cannot tell whether settings hide LeanCTX's execute, search or "
                    "fetch tools: " + "; ".join(unknown), findings=[], unknown=unknown)
            else:
                add("leanctx-hidden-tools", "pass", "nothing hides LeanCTX's execute, search or fetch tools",
                    findings=[])
        elif cm_state == "unknown":
            add("leanctx-hidden-tools", "warn", "cannot tell whether Context Mode is still registered (a host config.toml "
                "cannot be read, needs Python 3.11+), so its overlap tools stay hidden until it can be read", findings=[])
        else:
            add("leanctx-hidden-tools", "pass", "Context Mode is still registered, so its overlap tools stay hidden "
                "on purpose (retire it to hand them to LeanCTX)", findings=[])
    # duplicate registrations
    claude_json = read_json(hosts_mod.claude_json_path(c.home, c.env)) if "claude" in c.hosts else None
    settings = read_json(hosts_mod.claude_settings_path(c.home, c.env)) if "claude" in c.hosts else None
    project_mcp = read_json(c.project_dir() / ".mcp.json") if "claude" in c.hosts else None
    codex_text = (read_text(hosts_mod.codex_config_path(c.home, c.env)) or "") if "codex" in c.hosts else ""
    dups = stack_probe.duplicate_registrations(claude_json, settings, project_mcp, codex_text)
    if not c.hosts:
        add("duplicates", "skip", "no host selected")
    elif not dups:
        add("duplicates", "pass", "no duplicate registrations")
    else:
        text = "; ".join("%s:%s on %s (%s)" % (d["kind"], d["tool"], d["host"], ", ".join(d["names"])) for d in dups)
        hard = any(d["kind"] in ("alias", "plugin") for d in dups)
        add("duplicates", "fail" if hard else "warn", text, findings=dups)
    # Claude
    if "claude" in c.hosts:
        servers = (claude_json or {}).get("mcpServers") if isinstance((claude_json or {}).get("mcpServers"), dict) else {}
        want = rt.mcp_entries(payload, host="claude", cm_major=cm_major)
        left = registered_mcp(c, [rt.MCP_NAMES[t] for t in tools if t in MCP_TOOLS]) if cli else {}
        missing = [rt.MCP_NAMES[t] for t in mcp_tools if rt.MCP_NAMES[t] not in servers]
        differ = [rt.MCP_NAMES[t] for t in mcp_tools if rt.MCP_NAMES[t] in servers and
                  not hosts_mod.native_connect_entry(rt.MCP_NAMES[t], servers[rt.MCP_NAMES[t]]) and
                  hosts_mod._view(servers[rt.MCP_NAMES[t]], ("command", "args", "env")) !=
                  hosts_mod._view(want[rt.MCP_NAMES[t]], ("command", "args", "env"))]
        if cli:
            add("claude-mcp", "warn" if "claude" in left else "pass",
                ("~/.claude.json still registers MCP servers (%s) that cost tool-schema tokens under the cli surface; "
                 "run `stack.py wire --surface cli --remove-mcp --yes`" % ", ".join(left["claude"]))
                if "claude" in left else "no Optimax MCP server is registered in ~/.claude.json (cli surface)")
        elif missing:
            add("claude-mcp", "fail", "~/.claude.json mcpServers is missing: " + ", ".join(missing))
        elif differ:
            add("claude-mcp", "warn", "~/.claude.json entries differ from the manifest: " + ", ".join(differ))
        else:
            add("claude-mcp", "pass", "all selected MCP servers are registered in ~/.claude.json")
        events = _hook_events(settings or {})
        bad = _find_hooks(events, hosts_mod.CLAUDE_REMOVE)
        kept = _find_hooks(events, CLAUDE_KEPT_HOOKS)
        verdict = ("no conflicting lean-ctx hooks (rewrite/observe absent; redirect/read-dedup kept by design)"
                   + ("; kept hooks present: " + "; ".join(kept) if kept else ""))
        add("claude-leanctx-hooks", "fail" if bad else "pass",
            "lean-ctx rewrite/observe hooks present: " + "; ".join(bad) if bad else verdict)
        heal = _find_hooks(events, (hosts_mod.CM_CACHE_HEAL,))
        if heal:
            add("claude-cm-cache-heal", "warn", "obsolete Context Mode 1.x cache-heal hook present (remove_conflicting_hooks "
                "removes it): " + "; ".join(heal))
    # Codex
    if "codex" in c.hosts:
        names = stack_probe._codex_names(codex_text)
        missing = [rt.MCP_NAMES[t] for t in mcp_tools if rt.MCP_NAMES[t] not in names]
        if cli:
            left_codex = registered_mcp(c, [rt.MCP_NAMES[t] for t in tools if t in MCP_TOOLS]).get("codex")
            add("codex-mcp", "warn" if left_codex else "pass",
                ("~/.codex/config.toml still registers MCP servers (%s) that cost tool-schema tokens under the cli "
                 "surface; run `stack.py wire --surface cli --remove-mcp --yes`" % ", ".join(left_codex)) if left_codex
                else "no Optimax MCP server is registered in ~/.codex/config.toml (cli surface)")
        else:
            add("codex-mcp", "fail" if missing else "pass", ("~/.codex/config.toml is missing: " + ", ".join(missing))
                if missing else "all selected MCP servers are registered in ~/.codex/config.toml")
        hooks = read_json(hosts_mod.codex_hooks_path(c.home, c.env))
        events = _hook_events(hooks or {})
        bad = _find_hooks(events, hosts_mod.CODEX_REMOVE)
        add("codex-leanctx-hooks", "fail" if bad else "pass",
            "lean-ctx Codex hooks present: " + "; ".join(bad) if bad else "no lean-ctx Codex hooks")
        notes.append("Codex trusts hooks by content hash and this check cannot see trust state. At Codex's startup "
                     "\"Hooks need review\" prompt, trust all six Optimax hooks (the SessionStart hook, the SubagentStart "
                     "hook, the PreToolUse dispatch guard, the PostToolUse review capture, the UserPromptSubmit hook "
                     "and the Stop hook; keys "
                     "optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:subagent_start:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:post_tool_use:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0 and "
                     "optimax@alo-labs-codex:hooks/hooks.json:stop:0:0, or optimax@<marketplace>:... for another "
                     "marketplace), and trust ~/.codex/hooks.json after any change (/hooks lists them); then start a new "
                     "session, because /hooks can show a hook as Trusted while a running session still refuses it. "
                     "Re-trust them after every Optimax upgrade; until then Optimax does not auto-activate, helper "
                     "dispatches are not checked, and codex exec gives no warning")
    # retired tools (RTK, Context Mode, Graphify) must not stay wired
    unreadable = []
    findings = hosts_mod.retired_wiring(c.home, c.hosts, c.project_dir(), unreadable=unreadable, env=c.env) if c.hosts else []
    user_scope = [f for f in findings if f["scope"] == "user"]
    project_scope = [f for f in findings if f["scope"] == "project"]
    cannot_tell = ("; cannot tell whether Context Mode is also wired where Optimax could not read: " + "; ".join(
        "%s: %s" % (u["path"], u["reason"]) for u in unreadable)) if unreadable else ""
    if user_scope:
        left = [t for t in ("rtk", "context_mode", "graphify") if any(f["tool"] == t for f in user_scope)]
        by_file = {}
        for f in user_scope:
            by_file.setdefault((f["path"], f["tool"], f["host"]), []).append("%s %s" % (f["kind"], f["detail"]))
        text = "retired tools are still wired: " + "; ".join(
            "%s on %s in %s: %s" % (tool, host, path, ", ".join(details)) for (path, tool, host), details in by_file.items())
        add("retired-wiring", "fail", "%s; run `stack.py retire --tools %s --yes`%s" % (text, ",".join(left), cannot_tell),
            findings=findings, unreadable=unreadable)
    elif project_scope:
        add("retired-wiring", "warn", "retired tools are registered in project scope (Optimax does not edit these): "
            + "; ".join("%s (%s: %s)" % (f["tool"], f["path"], f["detail"]) for f in project_scope) + cannot_tell,
            findings=findings, unreadable=unreadable)
    elif unreadable:
        add("retired-wiring", "warn", "cannot tell whether Context Mode is still wired: " + "; ".join(
            "%s: %s" % (u["path"], u["reason"]) for u in unreadable), findings=findings, unreadable=unreadable)
    else:
        add("retired-wiring", "pass", "no RTK, Context Mode or Graphify agent wiring left on %s" % (", ".join(c.hosts) or "any host"),
            findings=[])
    # agentmemory
    if "agentmemory" in tools:
        base = _dict(_dict(_dict(payload.get("tools")).get("agentmemory")).get("env")).get("AGENTMEMORY_URL")
        if not isinstance(base, str) or not base.strip():
            base = "http://localhost:3111"
        health = stack_probe.agentmemory_health(base, timeout=3, opener=c.ctx.opener)
        if health["ok"]:
            add("agentmemory-health", "pass", "agentmemory server healthy at %s (via /agentmemory/%s)" % (
                base, health["endpoint"]), endpoint=health["endpoint"])
        else:
            log = c.home / ".agentmemory" / "server.log"
            tail = log_tail(log)
            # matched on the whole tail window: log_tail's display limit could cut a marker off
            registry = any(marker in line for line in log_tail_lines(log) for marker in AGENTMEMORY_REGISTRY_MARKERS)
            hint = AGENTMEMORY_WORKER_HINT if registry else None
            add("agentmemory-health", "fail", "agentmemory server not healthy at %s: %s%s%s" % (
                base, health["error"], "; server.log tail: " + tail if tail else
                "; no ~/.agentmemory/server.log (the first start downloads an `iii` engine and can take a while)",
                "; hint: " + hint if hint else ""), hint=hint)
        bridge = (c.home / ".agentmemory" / "bridge.py").is_file() or \
            (c.home / "Library" / "LaunchAgents" / "com.agentmemory.bridge.plist").is_file()
        if bridge:
            python = rt.find_on_path("python3", c.env.get("PATH", "")) or sys.executable
            # -B and the variable keep an interpreter that writes bytecode caches (Apple's 3.9 does, under HOME) from doing so
            rc, _, err = c.ctx.runner([python, "-B", "-c", "import watchdog"], env={"PYTHONDONTWRITEBYTECODE": "1"},
                                      timeout=15)
            add("agentmemory-bridge", "pass" if rc == 0 else "warn",
                "agentmemory bridge present and Python `watchdog` imports" if rc == 0 else
                "agentmemory bridge is installed but Python module `watchdog` is missing, so it will crash "
                "(`pip install watchdog`); Optimax does not manage the bridge")
    # lean-ctx config
    if "leanctx" in tools:
        state = leanctx_telemetry(c, c.cli_path("leanctx", manifest or None))
        if state == "on":
            add("leanctx-telemetry", "warn", "LeanCTX product telemetry is on (pseudonymous install id and per-tool call "
                "counts); turn it off with `lean-ctx telemetry off`, or `stack.py wire --tools leanctx --yes --opt-in "
                "telemetry_off`")
        elif state == "off":
            add("leanctx-telemetry", "pass", "LeanCTX product telemetry is off")
        else:
            add("leanctx-telemetry", "skip", "could not read `lean-ctx telemetry status`")
        if lean_cfg_err is not None and getattr(lean_cfg_err, "unreadable", False):
            add("leanctx-config", "warn", "cannot read lean-ctx config.toml, so its hooks, rules-injection and execute "
                "language checks were skipped: %s" % lean_cfg_err)
        elif lean_cfg_err is not None:
            add("leanctx-config", "fail", "lean-ctx config is not valid TOML: %s" % lean_cfg_err)
        else:
            add("leanctx-config", "pass", "lean-ctx config.toml parses")
            setup = (lean_cfg or {}).get("setup")
            managed = isinstance(setup, dict) and setup.get("manage_hooks") is False
            add("leanctx-manage-hooks", "pass" if managed else "warn",
                "lean-ctx setup.manage_hooks is false" if managed else
                "lean-ctx setup.manage_hooks is not false: lean-ctx may re-write host hooks")
            rules_off = (lean_cfg or {}).get("rules_injection") == "off"
            auto_off = isinstance(setup, dict) and setup.get("auto_inject_rules") is False
            missing = [name for ok, name in ((rules_off, 'rules_injection = "off"'),
                                             (auto_off, "setup.auto_inject_rules = false")) if not ok]
            add("leanctx-rules-injection", "fail" if missing else "pass",
                ("lean-ctx config lacks %s, so lean-ctx keeps writing its routing rules into CLAUDE.md and AGENTS.md"
                 % ", ".join(missing)) if missing else "lean-ctx rules injection is off")
            allowed = [name.lower() for name in as_list((lean_cfg or {}).get(LEANCTX_EXECUTE_KEY))]
            absent = [name for name in LEANCTX_EXECUTE_LANGUAGES if name not in allowed]
            if not absent:
                add("leanctx-execute-languages", "pass",
                    "lean-ctx ctx_execute runs %s without an approval prompt (%s); that code runs as you, outside the "
                    "host's permission prompt" % (", ".join(allowed), LEANCTX_EXECUTE_KEY), allowed=allowed)
            else:
                lead = ("lean-ctx ctx_execute allows %s without an approval prompt; " % ", ".join(allowed) if allowed else
                        "lean-ctx ctx_execute has no language that runs without an approval prompt. ")
                add("leanctx-execute-languages", "warn",
                    "%s%s LeanCTX's approval, which "
                    "neither Claude Code nor Codex can show, so ctx_execute returns [BLOCKED]: use language=shell, or "
                    "opt in with `stack.py wire --tools leanctx --yes --opt-in %s` (python and javascript then run as "
                    "you, outside the host's permission prompt)" % (
                        lead, " and ".join(absent) + (" needs" if len(absent) == 1 else " need"), LEANCTX_EXECUTE_GATE),
                    allowed=allowed, missing=absent)
        status, message = instruction_block_verdict(c)
        add("instruction-leanctx-block", status, message)
    summary = {s: sum(1 for ch in checks if ch["status"] == s) for s in ("pass", "warn", "fail", "skip")}
    return {"command": "verify", "ok": summary["fail"] == 0, "hosts": c.hosts, "tools": tools, "summary": summary,
            "checks": checks, "notes": notes}


def log_tail_lines(path, lines=6):
    """The last non-blank lines of a server log (none when the log is absent or unreadable)."""
    text = read_text(path) or ""
    return [line.strip() for line in text.strip().splitlines()[-lines:] if line.strip()]


def log_tail(path, lines=6, limit=500):
    return " | ".join(log_tail_lines(path, lines))[-limit:]


def cmd_verify(c):
    result = run_verify(c)
    return result, EXIT_OK if result["ok"] else EXIT_FAIL


def repair_plan(c):
    view = c.view(("wire", "install"), with_opts=False)
    manifest = c.manifest()
    plan = {"items": [], "install": [], "notes": [], "blocked": None}
    missing = [t for t in c.tools if not c.cli_path(t, manifest)]
    if missing:
        saved = c.tools
        c.tools = missing
        plan["install"] = [public_entry(e) for e in install_entries(c, view, "install")]
        c.tools = saved
    if not c.hosts:
        plan["notes"].append("no host configuration directory found; pass --platform to plan host repairs")
        return plan, view
    w = build_wire(c, view, post_install=False)
    plan["items"] = w.items
    plan["notes"] = w.notes
    plan["skipped_tools"] = w.skipped
    plan["pending_opt_ins"] = sorted(w.pending_gates)
    plan["consent_needed"] = view.needed()
    return plan, view


def cmd_doctor(c):
    result = run_verify(c)
    result["command"] = "doctor"
    plan, _ = repair_plan(c)
    result["repair_plan"] = plan
    return result, EXIT_OK if result["ok"] else EXIT_FAIL


def cmd_repair(c):
    result, code = cmd_wire(c, repair=True)
    if c.args.dry_run or code == EXIT_REFUSED:
        return result, code
    verdict = run_verify(c)
    result["verify"] = {"ok": verdict["ok"], "summary": verdict["summary"],
                        "failing": [ch["id"] + ": " + ch["message"] for ch in verdict["checks"] if ch["status"] == "fail"],
                        "notes": verdict["notes"]}
    if not verdict["ok"]:
        result["ok"] = False
        result.setdefault("error", "verification still fails after repair: " + "; ".join(result["verify"]["failing"]))
        return result, EXIT_FAIL
    return result, code


# =========================================================================== retire

RETIRE_DATA_DIRS = {"context_mode": (".context-mode",), "rtk": (".local/share/rtk", ".config/rtk", ".cache/rtk")}
GRAPHIFY_KEEP_NOTE = ("the Graphify CLI is kept: it is still what `stack.py knowledge` CI runs, and `graphify update .` "
                      "works locally; agents just no longer load it")


def retire_uninstall_hints(c, tool, manifest):
    """How the user can remove a retired tool's binary themselves; Optimax never uninstalls anything."""
    path = c.cli_path(tool, manifest)
    if not path:
        return []
    hints = ["%s binary kept at %s" % (tool, path)]
    low = path.replace("\\", "/").lower()
    if tool == "graphify":
        hints.append(GRAPHIFY_KEEP_NOTE)
        hints.append("remove it only if you want to: uv tool uninstall graphifyy (or pipx uninstall graphifyy)")
    elif tool == "rtk":
        if "/cellar/" in low or "/homebrew/" in low or "/linuxbrew/" in low:
            hints.append("remove it with: brew uninstall rtk")
        elif "/.cargo/bin/" in low:
            hints.append("remove it with: cargo uninstall rtk")
        else:
            hints.append("remove it by deleting %s (it was not installed by brew or cargo)" % path)
    else:
        hints.append("remove it with: npm uninstall -g context-mode")
        wrapper = c.home / ".local" / "share" / "optimax" / "bin" / "context-mode"
        if wrapper.is_file():
            hints.append("Optimax's own wrapper %s and the Node it provisioned under %s can be deleted too"
                         % (wrapper, c.home / ".local" / "share" / "optimax"))
    return hints


def retire_data_dirs(c, tool):
    return [str(c.home / rel) for rel in RETIRE_DATA_DIRS.get(tool, ()) if (c.home / rel).exists()]


def retire_notes(c, tools, infos):
    """Things retire reports but never edits: project-scope registrations, plugin state, RTK's own instruction file."""
    notes = []
    for change in infos:
        notes.append(change.description.replace("info: ", "", 1))
    for finding in hosts_mod.retired_wiring(c.home, c.hosts, c.project_dir(), env=c.env):
        if finding["scope"] == "project" and finding["tool"] in tools:
            notes.append("%s is also registered in project scope (%s: %s, not edited by Optimax); remove it there "
                         "if you do not want it" % (finding["tool"], finding["path"], finding["detail"]))
    settings = read_json(hosts_mod.claude_settings_path(c.home, c.env)) if "claude" in c.hosts else None
    plugins = (settings or {}).get("enabledPlugins")
    if "context_mode" in tools and isinstance(plugins, dict) and plugins.get(hosts_mod.CM_PLUGIN) is False:
        notes.append("Claude plugin %s is disabled and stays disabled" % hosts_mod.CM_PLUGIN)
    if "rtk" in tools:
        for path in (hosts_mod.claude_dir(c.home, c.env) / "RTK.md", hosts_mod.codex_dir(c.home, c.env) / "RTK.md"):
            if path.is_file():
                notes.append("%s was written by `rtk init`, not by Optimax; it is left alone (delete it, and any "
                             "@RTK.md line in CLAUDE.md or AGENTS.md, if you no longer use RTK)" % path)
    return notes


def cmd_retire(c):
    if not c.tools_explicit:
        raise UsageError("pass --tools rtk,context_mode, --tools graphify (or all): name the retired tools to unwire")
    not_retired = [t for t in c.tools if t not in rt.RETIRED_TOOLS]
    if not_retired:
        raise UsageError("%s %s not retired; `retire` takes only %s" % (
            ", ".join(not_retired), "is" if len(not_retired) == 1 else "are", ", ".join(("rtk", "context_mode", "graphify"))))
    tools = list(c.tools)
    require_toml(c, toml_reasons(c, c.view((), tools=[]), "retire"))
    manifest = c.manifest()
    result = {"command": "retire", "ok": True, "hosts": c.hosts, "tools": tools, "items": [], "notes": [],
              "consent_changes": [], "consent_revoked": [], "pending_opt_ins": [], "applied": [], "backups": [],
              "errors": [], "host_writes_skipped": False,
              "uninstall_hints": {t: retire_uninstall_hints(c, t, manifest) for t in tools},
              "data_dirs": {t: retire_data_dirs(c, t) for t in tools}, "disclosures": []}
    view = c.view((), tools=[])
    gate = view.opt("disable_cm_plugin")
    base = hosts_mod.plan_retire_all(c.home, c.env, tools, c.hosts, False)
    effective = hosts_mod.plan_retire_all(c.home, c.env, tools, c.hosts, gate)
    gated = hosts_mod.plan_retire_all(c.home, c.env, tools, c.hosts, True)
    base_finals, gated_finals = _finals(base), _finals(gated)
    described = {}
    for change in base:
        if change.kind == "write" and change.changes_file:
            described.setdefault(str(change.path), []).append(change.description)
        elif change.kind == "delete":
            result["items"].append({"id": "delete:%s" % change.path, "kind": "file", "gate": None, "granted": True,
                                    "path": str(change.path), "description": change.description,
                                    "diff": unified(change.before, "", str(change.path))})
        elif change.kind == "blocked":
            result["errors"].append(change.description)
            result["items"].append({"id": "blocked:%s" % change.path, "kind": "blocked", "gate": None, "granted": True,
                                    "path": str(change.path), "description": change.description, "diff": ""})
    for path_key, (first, final) in base_finals.items():
        if final != first:
            result["items"].append({"id": "file:%s" % path_key, "kind": "file", "gate": None, "granted": True,
                                    "path": path_key, "description": "; ".join(described.get(path_key, ["retire"])),
                                    "diff": unified(first, final, path_key)})
    for path_key, (first, after) in gated_finals.items():
        prior = base_finals.get(path_key, [first, first])[1]
        if after != prior:
            result["items"].append({"id": "gate:disable_cm_plugin:%s" % path_key, "kind": "file",
                                    "gate": "disable_cm_plugin", "granted": gate, "path": path_key,
                                    "description": "disable the enabled Context Mode Claude plugin",
                                    "diff": unified(prior, after, path_key)})
            if not gate and "disable_cm_plugin" not in result["pending_opt_ins"]:
                result["pending_opt_ins"].append("disable_cm_plugin")
    infos = [ch for ch in effective if ch.kind == "info" and "/hooks" not in ch.description]
    result["notes"] = retire_notes(c, tools, infos)
    for tool in tools:
        for cap in si.CAPABILITIES:
            if si.granted(tool, cap, c.home, c.env):
                result["consent_changes"].append("revoke %s %s consent" % (tool, cap))
    if not result["items"] and not result["consent_changes"]:
        result["message"] = "nothing to retire: no %s wiring found in the %s configuration, and no consent recorded for it" % (
            " or ".join(tools[::-1]), " or ".join(c.hosts))
    if c.args.dry_run:
        result["dry_run"] = True
        result["ok"] = not result["errors"]
        return result, EXIT_OK if result["ok"] else EXIT_FAIL
    refusal = approve(c, view, result, "retire")
    if refusal:
        return refusal
    applied = hosts_mod.apply(effective, c.env, c.home)
    if applied.skipped:
        result["host_writes_skipped"] = True
        result["notes"].append(applied.reason)
    result["applied"].extend(applied.applied)
    result["backups"].extend(applied.backups)
    result["errors"].extend(applied.errors)
    result["notes"].extend(n.replace("info: ", "", 1) for n in applied.notes
                           if n.replace("info: ", "", 1) not in result["notes"])
    source = "stack.py retire %s" % ("--yes" if c.args.yes else "(interactive)")
    if applied.skipped:  # nothing was unwired, so nothing is withdrawn either
        result["notes"].append("consent was not revoked because no host file was changed")
    elif result["errors"]:  # a retire that did not finish revokes nothing: running it again completes the job
        result["notes"].append("consent was not revoked and no opt-in was recorded because a change failed; fix the "
                               "cause and run retire again")
    else:
        for tool in tools:
            for cap in si.CAPABILITIES:
                if si.granted(tool, cap, c.home, c.env):
                    si.revoke([tool], [cap], source, c.home, c.env)
                    result["consent_revoked"].append("%s:%s" % (tool, cap))
        if view.opt("disable_cm_plugin") and not si.opted_in("disable_cm_plugin", c.home, c.env):
            si.opt_in(["disable_cm_plugin"], source, c.home, c.env)
    result["ok"] = not result["errors"]
    if result["ok"] and not applied.skipped:
        migrate_as_side_effect(c, result)
    if not result["ok"]:
        result["error"] = "; ".join(result["errors"])
    elif result["applied"]:
        result["next"] = "start a new Claude Code or Codex session for this to take effect; run `stack.py verify`"
    return result, EXIT_OK if result["ok"] else EXIT_FAIL


# =========================================================================== knowledge

def cmd_knowledge(c):
    """Write the CI workflow that builds the Graphify knowledge map for the team (agents never load it)."""
    root = c.project_dir()
    if not root.is_dir():
        raise UsageError("--project %s is not a directory" % root)
    store = c.args.store
    branch = c.args.branch or kn.default_branch(root)
    if not all(ch.isalnum() or ch in "-_./" for ch in branch):
        raise UsageError("--branch %r is not a plain branch name" % branch)
    planned = kn.plan(root, branch, store, c.args.pointer)
    result = {"command": "knowledge", "ok": True, "project": str(root), "store": store, "branch": branch,
              "items": [{"id": "file:%s" % ch["path"], "kind": "file", "gate": None, "granted": True,
                         "path": ch["path"], "description": ch["description"],
                         "diff": unified(ch["before"], ch["after"], ch["path"])} for ch in planned["changes"]],
              "notes": list(planned["notes"]), "applied": [], "errors": list(planned["conflicts"])}
    if planned["conflicts"]:
        result["ok"] = False
        result["error"] = "; ".join(planned["conflicts"])
        return result, EXIT_FAIL
    if not planned["changes"]:
        result["message"] = "the knowledge workflow is already set up in %s; nothing to change" % root
        return result, EXIT_OK
    if c.args.dry_run:
        result["dry_run"] = True
        return result, EXIT_OK
    if not c.args.yes:
        if not c.tty or c.input("Write these %d file(s) in %s? [y/N] " % (len(planned["changes"]), root)).strip().lower() \
                not in ("y", "yes"):
            result["ok"] = False
            result["message"] = "nothing written; re-run with --yes to write the files shown"
            return result, EXIT_REFUSED
    if hosts_mod.ci_active(c.env):
        result["notes"].append("CI/OPTIMAX_STACK_SKIP_HOST set: project files are planned but never written")
        return result, EXIT_OK
    for ch in planned["changes"]:
        path = Path(ch["path"])
        try:
            if read_text(path) != ch["before"]:
                raise OSError("it changed since it was planned; re-run knowledge")
            path.parent.mkdir(parents=True, exist_ok=True)
            hosts_mod._atomic_write(path, ch["after"], default_mode=0o644)
        except OSError as exc:
            result["errors"].append("could not write %s: %s" % (path, exc))
            continue
        result["applied"].append(str(path))
    result["ok"] = not result["errors"]
    if not result["ok"]:
        result["error"] = "; ".join(result["errors"])
        return result, EXIT_FAIL
    result["next"] = ("commit and push %s; the map is built on the next push to %s"
                      % (", ".join(os.path.relpath(p, root) for p in result["applied"]), branch))
    return result, EXIT_OK


# =========================================================================== migrate / status / plan

def report_manifest_source(c, result):
    """Add ``manifest.source`` ("current" | "legacy" | "none") and ``migration_pending`` to a command result."""
    source = c.manifest_source()
    manifest = result.get("manifest")
    if isinstance(manifest, dict):
        manifest.setdefault("source", source)
    elif manifest is None:
        result["manifest"] = {"source": source}
    result.setdefault("migration_pending", source == "legacy")


def carry_over_legacy_manifest(c, write=True):
    """Write the current manifest from a legacy one (the legacy file is never touched); (payload, changed)."""
    token = rt.manifest_hash(c.env, c.home)
    payload, changed = rt.plan_manifest(c.manifest_env(), c.home)
    if changed and write:
        rt.write_manifest(payload, token, c.manifest_env(), c.home)
    return payload, changed


def migrate_as_side_effect(c, result):
    """`install` and `retire` do not otherwise write the manifest: carry a legacy one over, as the docs promise."""
    if c.manifest_source() != "legacy":
        return
    try:
        carry_over_legacy_manifest(c)
    except (rt.ManifestConflict, rt.ForbiddenPath, ValueError, OSError) as exc:
        result.setdefault("notes", []).append("the legacy manifest was not carried over: %s" % exc)
        return
    result["manifest"] = {"path": str(c.manifest_file()), "changed": True}
    result.setdefault("notes", []).append("carried the legacy manifest over to %s" % c.manifest_file())


def cmd_migrate(c):
    """Write the new manifest from a legacy one (Optimax 0.5 to 0.7.2). The legacy file is never touched."""
    _, source = rt.load_with_source(c.env, c.home)
    path = c.manifest_file()
    result = {"command": "migrate", "ok": True, "source": source, "path": str(path), "changed": False,
              "legacy_path": str(rt.legacy_manifest_path(c.env, c.home))}
    if c.args.dry_run:
        result["dry_run"] = True
    if source != "legacy":
        result["message"] = ("nothing to migrate: the context-stack manifest already exists at %s" % path
                             if source == "current" else "nothing to migrate: no manifest found")
        return result, EXIT_OK
    payload, changed = carry_over_legacy_manifest(c, write=not c.args.dry_run)
    result["changed"] = changed
    result["tools"] = list(payload["tools"])
    result["retired"] = sorted(payload.get("retired", {}))
    result["message"] = "%s %s from %s" % ("would write" if c.args.dry_run else "wrote", path, result["legacy_path"])
    return result, EXIT_OK


def cmd_status(c):
    manifest = c.manifest()
    path = c.manifest_file()
    verdict = rt.validate(manifest, env=c.env) if manifest else None
    store = si.load_consent(c.home, c.env)
    installs = read_json(c.ctx.stack_home / "installs.json") or {}
    result = {
        "command": "status", "ok": True, "home": str(c.home), "hosts": c.hosts, "ci": hosts_mod.ci_active(c.env),
        "manifest": {"path": str(path), "exists": path.is_file(), "valid": bool(verdict and verdict["valid"]),
                     "errors": verdict["errors"] if verdict else [], "warnings": verdict["warnings"] if verdict else [],
                     "commands": {t: v.get("command") for t, v in manifest["tools"].items() if isinstance(v, dict)}
                     if manifest and isinstance(manifest.get("tools"), dict) else {}},
        "consent": {"path": str(si.consent_path(c.home, c.env)),
                    "tools": {t: {cap: si.granted(t, cap, c.home, c.env) for cap in si.CAPABILITIES} for t in ALL_TOOLS},
                    "opt_ins": {n: si.opted_in(n, c.home, c.env) for n in si.OPT_INS},
                    "licenses": {n: si.license_accepted(n, c.home, c.env) for n in store["licenses"]}},
        "surface": rt.surface_of(manifest), "cli_routing": (manifest or {}).get("cli_routing"),
        "cli_routing_warning": stale_routing_warning(c, manifest),
        "active_tools": list(rt.ACTIVE_TOOLS), "retired_tools": list(rt.RETIRED_TOOLS),
        "versions": c.versions(c.tools if c.tools_explicit else list(ALL_TOOLS), manifest or None),
        "installs": installs.get("tools", {}),
    }
    return result, EXIT_OK


# =========================================================================== ensure and recall

def cmd_ensure(c):
    """Install the missing, consented context tools (the 0.7.7 auto-install), or start that detached.

    A thin delegation to stack_ensure: it installs nothing without recorded consent or OPTIMAX_STACK_AUTO_INSTALL=1,
    and every runtime outcome exits 0 with a summary (a problem is a reason in the summary, never a failure of this
    command); argparse still rejects bad arguments with exit 2."""
    ov = c.overrides
    if c.args.tools is not None and not split_csv([c.args.tools]):
        raise UsageError("--tools needs at least one tool name (%s) or 'all'; an empty list is not 'all'"
                         % ", ".join(stack_ensure.stack_pins.ALLOWED_TOOLS))
    try:
        if getattr(c.args, "background", False):
            grant = stack_ensure.consent(c.env, c.home)
            if not grant["ok"]:
                result = {"ok": False, "reason": "no_consent", "notice": grant["notice"], "spawned": False}
            else:
                spawned = stack_ensure.spawn_background(
                    c.env, home=c.home, spawner=ov.get("ensure_spawner"), which=ov.get("ensure_which"),
                    now=ov.get("ensure_now"), pid_alive=ov.get("ensure_pid_alive"))
                result = {"ok": True, "reason": "spawned" if spawned else "nothing_to_spawn", "spawned": bool(spawned)}
        else:
            result = stack_ensure.ensure(
                c.args.tools or "all", env=c.env, home=c.home, runner=ov.get("ensure_runner"),
                which=ov.get("ensure_which"), now=ov.get("ensure_now"), pid_alive=ov.get("ensure_pid_alive"))
    except Exception as exc:  # never a traceback and never a failing exit
        result = {"ok": False, "reason": "error", "message": "%s: %s" % (type(exc).__name__, exc)}
    result = dict(result)
    result["command"] = "ensure"
    return result, EXIT_OK


def recall_lines(results, limit):
    """At most ``limit`` one-line hits from an agentmemory search body (its exact shape is not assumed)."""
    items = results
    if isinstance(results, dict):
        items = next((results[k] for k in ("results", "memories", "items", "hits", "data") if isinstance(results.get(k), list)),
                     [results])
    if not isinstance(items, list):
        items = [items]
    lines = []
    for item in items[:limit]:
        text = None
        if isinstance(item, dict):
            parts = [str(item[k]) for k in ("title", "summary", "content", "text", "observation") if item.get(k)]
            text = ": ".join(parts) if parts else json.dumps(item, sort_keys=True, default=str)
        elif item is not None:
            text = str(item)
        if text:
            lines.append(" ".join(text.split())[:400])
    return lines


def cmd_recall(c):
    """Search agentmemory over loopback only; a hit list, or one `unavailable` line. Every runtime outcome exits 0
    (argparse still rejects bad arguments with exit 2)."""
    query = " ".join(getattr(c.args, "query", None) or []).strip()
    limit = max(1, min(RECALL_LIMIT_MAX, getattr(c.args, "limit", None) or 5))
    if not query:
        return {"command": "recall", "ok": False, "reason": "empty_query", "limit": limit}, EXIT_OK
    env = dict(c.env)
    if not env.get("AGENTMEMORY_URL"):  # the URL the manifest records for agentmemory, as the MCP server would use
        recorded = _dict(_dict(_dict(c.manifest().get("tools")).get("agentmemory")).get("env")).get("AGENTMEMORY_URL")
        if isinstance(recorded, str) and recorded.strip():
            env["AGENTMEMORY_URL"] = recorded.strip()
    try:
        got = stack_cli_surface.recall(query, env, limit=limit, opener=c.overrides.get("recall_opener"))
    except Exception as exc:  # never a traceback
        got = {"ok": False, "reason": "error", "detail": "%s: %s" % (type(exc).__name__, exc)}
    got = dict(got)
    got.update(command="recall", limit=limit)
    return got, EXIT_OK


def cmd_plan(c):
    view = c.view(("install", "wire"))
    manifest = c.manifest()
    install = []
    for tool in c.tools:
        action = "update" if c.cli_path(tool, manifest) else "install"
        install.extend(public_entry(e) for e in install_entries(c, view, action) if e["tool"] == tool)
        install[-1]["action"] = action
    w = build_wire(c, view, post_install=True)
    leftovers = hosts_mod.retired_wiring(c.home, c.hosts, c.project_dir(), env=c.env) if c.hosts else []
    left = [t for t in ("rtk", "context_mode") if any(f["tool"] == t and f["scope"] == "user" for f in leftovers)]
    result = {"command": "plan", "ok": True, "hosts": c.hosts, "tools": c.tools, "install": install,
              "wire": wire_view_result(c, w), "consent_needed": view.needed(), "disclosures": disclosures_for(c),
              "retired": {"findings": leftovers,
                          "next": ("retired tools are still wired; show `stack.py retire --tools %s --dry-run`, then "
                                   "run it with --yes" % ",".join(left)) if left else None}}
    if not c.hosts:
        result["wire"]["notes"].append("no Claude Code or Codex configuration directory found; pass --platform "
                                       "claude|codex|both to plan host wiring")
    return result, EXIT_OK


# =========================================================================== rendering

def show_plan(c, result):
    """Human plan text for install/wire style results (items, commands, consent, disclosures)."""
    c.say("Plan:")
    for entry in result.get("results", []):
        c.say("  [%s] %s: %s" % (entry["status"], entry["tool"], entry.get("message") or entry.get("blocked") or ""))
        for step in entry.get("steps", []):
            c.say("      $ %s" % (" ".join(step["argv"]) if step.get("argv") else step["desc"]))
    render_items(c, result.get("items", []))
    for line in result.get("consent_changes", []):
        c.say("  consent: " + line)
    for key in ("consent_needed",):
        if result.get(key):
            c.say("Consent to be recorded by --yes:")
            for line in result[key]:
                c.say("  - " + line)
    for line in result.get("disclosures", []):
        c.say("Note: " + line)


def render_items(c, items):
    for item in items:
        gate = ""
        if item.get("gate"):
            gate = "  [opt-in %s: %s]" % (item["gate"], "granted" if item.get("granted") else "NOT granted")
        if item["kind"] == "command":
            c.say("  $ %s%s" % (" ".join(item["argv"]), gate))
        else:
            c.say("  [%s] %s: %s%s" % (item["kind"], item.get("path") or "", item["description"], gate))
        for line in (item.get("diff") or "").splitlines()[:60]:
            c.say("      " + line)


def render(c, result, code):
    if c.json:
        c.out.write(json.dumps(result, indent=2, sort_keys=False, default=str) + "\n")
        return
    name = result["command"]
    if result.get("error") and (name not in ("verify", "doctor") or "checks" not in result):
        c.err.write("error: %s\n" % result["error"])
        if result.get("usage_error") or result.get("internal_error"):
            return
    if name == "status":
        c.say("home: %s   hosts: %s" % (result["home"], ", ".join(result["hosts"]) or "none detected"))
        m = result["manifest"]
        c.say("manifest: %s (%s)" % (m["path"], "valid" if m["valid"] else "present but invalid" if m["exists"] else "absent"))
        c.say("surface: %s" % result["surface"] + (" - %s" % result["cli_routing"] if result.get("cli_routing") else ""))
        for warning in (m.get("warnings") or []) + ([result["cli_routing_warning"]]
                                                     if result.get("cli_routing_warning") else []):
            c.say("  warning: " + warning)
        for tool, info in result["versions"].items():
            consent = result["consent"]["tools"][tool]
            c.say("  %-12s %-10s install:%-3s wire:%-3s %s" % (
                tool, info["version"] or "-", "yes" if consent["install"] else "no", "yes" if consent["wire"] else "no",
                info["path"] or info["error"] or ""))
        opts = [n for n, v in result["consent"]["opt_ins"].items() if v]
        c.say("opt-ins granted: %s" % (", ".join(opts) or "none"))
        if result.get("migration_pending"):
            c.say("migration pending: run `stack.py migrate` to write the context-stack manifest")
    elif name == "migrate":
        c.say(result["message"])
    elif name == "knowledge":
        for item in result.get("items", []):
            c.say("%s %s: %s" % ("wrote" if item["path"] in result.get("applied", []) else "would write",
                                 item["path"], item["description"]))
            if item["path"] not in result.get("applied", []) and item.get("diff"):
                c.say(item["diff"].rstrip("\n"))
        for note in result.get("notes", []):
            c.say("note: " + note)
        for key in ("message", "next"):
            if result.get(key):
                c.say(result[key])
    elif name == "ensure":
        c.say(stack_ensure.format_summary(result) if "spawned" not in result else
              "optimax stack ensure: %s" % result["reason"])
    elif name == "recall":
        if not result.get("ok"):
            c.say("agentmemory recall unavailable: %s" % result.get("reason"))
        else:
            lines = recall_lines(result.get("results"), result["limit"])
            for line in lines:
                c.say("- " + line)
            if not lines:
                c.say("agentmemory recall: no matching memories")
    elif name == "plan":
        for entry in result["install"]:
            c.say("[%s %s] %s" % (entry.get("action", ""), entry["status"], entry["tool"]))
            for step in entry.get("steps", []):
                c.say("    $ %s" % (" ".join(step["argv"]) if step.get("argv") else step["desc"]))
            if entry.get("blocked"):
                c.say("    blocked: %s" % entry["blocked"])
        if result["retired"]["next"]:
            c.say("note: " + result["retired"]["next"])
        wire = result["wire"]
        render_items(c, wire["items"])
        for note in wire["notes"]:
            c.say("note: " + note)
        show_tail(c, result)
    elif name in ("install", "update"):
        if not c.plan_shown:
            for entry in result["results"]:
                c.say("[%s] %s%s" % (entry["status"], entry["tool"], ": " + (entry.get("error") or entry.get("message") or "")
                                    if entry.get("error") or entry.get("message") else ""))
                for step in entry.get("steps", []):
                    c.say("    $ %s  -> %s" % (" ".join(step["argv"]) if step.get("argv") else step["desc"], step["status"]))
            show_tail(c, result)
        else:
            for entry in result["results"]:
                c.say("[%s] %s%s" % (entry["status"], entry["tool"], ": " + entry["error"] if entry.get("error") else ""))
        for note in result.get("notes", []):
            c.say("note: " + note)
        for path in result.get("host_files_changed_by_installer", []):
            c.say("note: an installer changed %s" % path)
        rewire = result.get("rewire")
        if rewire:
            c.say("re-wire after tool change: %s" % ("ok" if rewire.get("ok") else "FAILED: " + "; ".join(rewire.get("errors") or [])))
        if result.get("next"):
            c.say(result["next"])
    elif name == "retire":
        if result.get("message"):
            c.say(result["message"])
        if not c.plan_shown:
            render_items(c, result.get("items", []))
            for line in result.get("consent_changes", []):
                c.say("  consent: " + line)
        for path in result.get("applied", []):
            c.say("wrote %s" % path)
        for backup in result.get("backups", []):
            c.say("backup %s" % backup)
        for line in result.get("consent_revoked", []):
            c.say("revoked consent %s" % line)
        for note in result.get("notes", []):
            c.say("note: " + note)
        for tool, hints in result.get("uninstall_hints", {}).items():
            for hint in hints:
                c.say("note: " + hint)
        for tool, dirs in result.get("data_dirs", {}).items():
            for path in dirs:
                c.say("note: %s data is kept at %s" % (tool, path))
        for err in result.get("errors", []):
            c.say("ERROR: " + err)
        if result.get("pending_opt_ins"):
            c.say("not done (needs opt-in): " + ", ".join(result["pending_opt_ins"]))
        if result.get("next"):
            c.say(result["next"])
    elif name in ("wire", "repair"):
        if not c.plan_shown:
            render_items(c, result.get("items", []))
            show_tail(c, result)
        for path in result.get("applied", []):
            c.say("wrote %s" % path)
        for tool, reason in result.get("skipped_tools", {}).items():
            c.say("skipped %s: %s" % (tool, reason))
        for note in result.get("notes", []):
            if note:
                c.say("note: " + note)
        for err in result.get("errors", []):
            c.say("ERROR: " + err)
        for line in result.get("drift", []):
            c.say("DRIFT: " + line)
        if result.get("pending_opt_ins"):
            c.say("not done (needs opt-in): " + ", ".join(result["pending_opt_ins"]))
        if name == "repair" and result.get("verify"):
            c.say("verify after repair: %s" % ("ok" if result["verify"]["ok"] else "FAILING: " + "; ".join(result["verify"]["failing"])))
    else:
        for check in result["checks"]:
            c.say("[%s] %s: %s" % (check["status"].upper(), check["id"], check["message"]))
        s = result["summary"]
        c.say("%d passed, %d warnings, %d failed, %d skipped -> %s" % (s["pass"], s["warn"], s["fail"], s["skip"],
                                                                         "OK" if result["ok"] else "FAIL"))
        for note in result.get("notes", []):
            c.say("note: " + note)
        if name == "doctor":
            plan = result["repair_plan"]
            c.say("Repair plan:")
            for entry in plan.get("install", []):
                c.say("  install %s: %s" % (entry["tool"], entry["status"]))
            render_items(c, plan["items"])
            if plan.get("pending_opt_ins"):
                c.say("  gated by opt-ins: " + ", ".join(plan["pending_opt_ins"]))
            if not plan["items"] and not plan.get("install"):
                c.say("  nothing to repair")


def show_tail(c, result):
    if result.get("consent_needed"):
        c.say("Consent a --yes would record: " + "; ".join(result["consent_needed"]))
    for line in result.get("disclosures", []):
        c.say("note: " + line)


# =========================================================================== entry point

def build_parser():
    parser = argparse.ArgumentParser(prog="stack.py", description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="Commands: " + ", ".join(COMMANDS) + ". Mutating commands (install, update, "
                                            "wire, repair) need --yes when there is no TTY.")

    def common(p, top):
        d = (lambda value: value) if top else (lambda value: argparse.SUPPRESS)
        p.add_argument("--home", default=d(None), help="treat this directory as HOME (tests, containers)")
        p.add_argument("--platform", choices=("claude", "codex", "both"), default=d(None),
                       help="host(s) to act on (default: every host whose config dir exists)")
        p.add_argument("--tools", default=d(None), help="comma list of agentmemory,leanctx, or all "
                       "(retire takes rtk,context_mode,graphify)")
        p.add_argument("--yes", action="store_true", default=d(False), help="consent to the shown plan and record it")
        p.add_argument("--dry-run", action="store_true", default=d(False), help="show the plan only")
        p.add_argument("--accept-license", action="append", default=d([]), metavar="NAME=ID",
                       help="accept a licence (none of the active tools needs one)")
        p.add_argument("--opt-in", action="append", default=d([]), metavar="LIST",
                       help="comma list of: " + ", ".join(si.OPT_INS))
        p.add_argument("--opt-out", action="append", default=d([]), metavar="LIST",
                       help="wire/repair: withdraw these stored opt-ins (changes no file; they stop applying)")
        p.add_argument("--force", action="store_true", default=d(False), help=argparse.SUPPRESS)  # inert; accepted for one release
        p.add_argument("--adopt", action="store_true", default=d(False), help="overwrite MCP entries that drifted")
        p.add_argument("--project", default=d(None), help="project root for project_files opt-in (default: cwd)")
        p.add_argument("--json", action="store_true", default=d(False), help="machine-readable output")

    common(parser, True)
    sub = parser.add_subparsers(dest="command", required=True, metavar="{%s}" % ",".join(COMMANDS))
    helps = {"status": "manifest, consent, versions", "plan": "dry-run of install/update/wire",
             "install": "install missing tools", "update": "upgrade tools to latest",
             "wire": "write manifest, host configs and hooks", "verify": "check the stack end to end",
             "doctor": "verify plus the repair plan", "repair": "re-converge under existing consent",
             "retire": "unwire the retired tools (rtk, context_mode, graphify) and revoke their consent",
             "migrate": "write the context-stack manifest from a legacy manifest (--dry-run to preview)",
             "knowledge": "write the CI workflow that builds the Graphify knowledge map for the team (not for agents)"}
    helps.update(ensure="install the missing context tools (consent or OPTIMAX_STACK_AUTO_INSTALL=1; every runtime "
                        "outcome exits 0)",
                 recall="search agentmemory over loopback and print the hits (every runtime outcome exits 0)")
    for name in COMMANDS:
        sp = sub.add_parser(name, help=helps[name])
        common(sp, False)
        if name == "wire":
            sp.add_argument("--surface", choices=rt.SURFACES, default=None,
                            help="how the session reaches the tools: cli (plain CLIs through Bash, no MCP schemas) or "
                                 "mcp (MCP servers; the default until a surface is recorded)")
            sp.add_argument("--remove-mcp", action="store_true", default=False,
                            help="with --surface cli, also remove the MCP entries Optimax itself wrote (never yours)")
        elif name == "ensure":
            sp.add_argument("--background", action="store_true", default=False,
                            help="start the install detached (it covers every consented tool; --tools is not used)")
        elif name == "knowledge":
            sp.add_argument("--store", choices=kn.STORES, default="branch",
                            help="branch: one commit on the %s branch, replaced each run (default); main: commit to "
                                 "%s/ on the default branch" % (kn.BRANCH, kn.MAIN_DIR))
            sp.add_argument("--branch", default=None, help="the default branch that triggers a build (default: "
                            "origin's HEAD, else main)")
            sp.add_argument("--pointer", action="store_true", default=False,
                            help="add one pointer line to an existing CLAUDE.md or AGENTS.md")
        elif name == "recall":
            sp.add_argument("query", nargs="*", help="what to search the memory for")
            sp.add_argument("--limit", type=int, default=5, help="at most this many hits (1 to %d)" % RECALL_LIMIT_MAX)
    return parser


def main(argv=None, env=None, stdout=None, stderr=None, stdin_isatty=None, input_fn=None, overrides=None):
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_REFUSED
    tty = stdin_isatty if stdin_isatty is not None else bool(getattr(sys.stdin, "isatty", lambda: False)())
    c = None
    try:
        c = Controller(args, env, out, err, tty, input_fn or input, overrides)
        c.argv = list(sys.argv[1:] if argv is None else argv)
        handlers = {"status": cmd_status, "plan": cmd_plan, "verify": cmd_verify, "doctor": cmd_doctor,
                    "repair": cmd_repair, "wire": cmd_wire, "retire": cmd_retire, "migrate": cmd_migrate,
                    "ensure": cmd_ensure, "recall": cmd_recall, "knowledge": cmd_knowledge,
                    "install": lambda ctl: cmd_install(ctl, "install"), "update": lambda ctl: cmd_install(ctl, "update")}
        if args.command in COMMANDS_ON_ACTIVE_TOOLS:
            c.refuse_retired()
        result, code = handlers[args.command](c)
        report_manifest_source(c, result)
    except UsageError as exc:
        result, code = {"command": args.command, "ok": False, "error": str(exc), "usage_error": True}, EXIT_REFUSED
        result.update(getattr(exc, "extra", {}))
        if c is None:
            err.write("error: %s\n" % exc)
            if args.json:
                out.write(json.dumps(result) + "\n")
            return code
    except Exception as exc:  # the CLI reports, never tracebacks at the user
        result, code = {"command": args.command, "ok": False, "error": "%s: %s" % (type(exc).__name__, exc),
                        "internal_error": True}, EXIT_FAIL
        if c is None:
            err.write("error: %s\n" % result["error"])
            if args.json:
                out.write(json.dumps(result) + "\n")
            return code
    try:
        render(c, result, code)
    except Exception as exc:  # a result shape the renderer did not expect must not end in a traceback
        err.write("error: could not display the %s result (%s: %s)\n" % (args.command, type(exc).__name__, exc))
    return code


if __name__ == "__main__":
    sys.exit(main())
