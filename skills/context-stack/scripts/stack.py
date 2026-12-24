#!/usr/bin/env python3
"""Optimax context stack CLI: status, plan, install, update, wire, verify, doctor, repair, retire, migrate.

Three tools are active (Graphify, agentmemory, LeanCTX). RTK and Context Mode are retired since 0.7.0: a legacy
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
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from xml.parsers.expat import ExpatError
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:  # `python3 -I` does not put the script directory on sys.path
    sys.path.insert(0, HERE)

import stack_hosts as hosts_mod  # noqa: E402
import stack_install as si  # noqa: E402
import stack_probe  # noqa: E402
import stack_redact  # noqa: E402
import stack_runtime as rt  # noqa: E402
import stack_toml  # noqa: E402
from stack_redact import REDACTED, mask_args  # noqa: E402,F401

VERSION = "0.7.6"
EXIT_OK, EXIT_FAIL, EXIT_REFUSED = 0, 1, 2
COMMANDS = ("status", "plan", "install", "update", "wire", "verify", "doctor", "repair", "retire", "migrate")
RETIRE_TOOLS_ARG = "rtk,context_mode"
ALL_TOOLS = tuple(rt.ACTIVE_TOOLS) + tuple(rt.RETIRED_TOOLS)  # every tool a command may name (retired ones are refused)
COMMANDS_ON_ACTIVE_TOOLS = ("plan", "install", "update", "wire", "verify", "doctor", "repair", "migrate")
MCP_TOOLS = rt.MCP_TOOLS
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
GRAPHIFY_NOTE = ("Graphify may call an LLM API when it indexes documentation or other non-code files; "
                 "`graphify update . --no-cluster` builds a code-only AST index without clustering")


class UsageError(Exception):
    pass


class TomlRequired(UsageError):
    """The command needs a TOML reader that this Python lacks; nothing was changed. ``extra`` joins the result body."""

    def __init__(self, message, extra):
        super().__init__(message)
        self.extra = extra


TOML_PYTHONS = ("python3.13", "python3.12", "python3.11")
TOML_PY_FLAGS = tuple("-" + name[len("python"):] for name in TOML_PYTHONS)
TOML_PROBE = "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"


def _is_windows():
    return os.name == "nt"


def _toml_probe_ok(py, flag, c):
    """True when ``py FLAG`` runs a Python 3.11 or newer; output is never shown."""
    runner = getattr(c, "_runner", None)
    if runner is None:
        ctx = getattr(c, "ctx", None)
        runner = getattr(ctx, "runner", None) if ctx is not None else None
    runner = runner or stack_probe._default_runner
    env = dict(c.env) if getattr(c, "env", None) else None
    try:
        rc, _out, _err = runner([py, flag, "-c", TOML_PROBE], env=env, timeout=5)
    except Exception:
        return False
    return rc == 0


def toml_python_argv(c):
    """The argv prefix of a Python 3.11+ interpreter, and whether it was verified.

    The first of python3.13, 3.12, 3.11 found on PATH (verified by name). On Windows the python.org
    install provides ``py`` but no ``python3.12`` name, so probe ``py -3.13``, ``py -3.12`` and
    ``py -3.11`` instead; a found ``py`` whose probes all fail still prefixes the rerun (unverified),
    so the advice never claims nothing is installed. Returns ``(None, False)`` when nothing is found.
    """
    path = (c.env or {}).get("PATH", "")
    found = next((p for p in (rt.find_on_path(name, path) for name in TOML_PYTHONS) if p), None)
    if found:
        return [found], True
    if _is_windows():
        py = rt.find_on_path("py", path)
        if py:
            for flag in TOML_PY_FLAGS:
                if _toml_probe_ok(py, flag, c):
                    return [py, flag], True
            return [py, TOML_PY_FLAGS[-1]], False
    return None, False


def toml_python(c):
    """The binary of a Python 3.11+ found for the TOML rerun, or None."""
    prefix, _verified = toml_python_argv(c)
    return prefix[0] if prefix else None


def _format_toml_rerun(argv):
    """The shell command, or exact argv if a safe cmd.exe line cannot be supplied."""
    if not _is_windows():
        return " ".join(shlex.quote(part) for part in argv)
    # cmd.exe can expand % and ! even inside quotes; CRT escapes for embedded quotes don't protect shell operators.
    if any(re.search(r'[%!"\x00-\x08\x0a-\x1f]', part) for part in argv):
        return argv
    quoted = []
    for part in argv:
        crt = subprocess.list2cmdline([part])
        if not crt.startswith('"') and any(ch in part for ch in "&|<>^()"):
            # Force cmd.exe quotes, doubling trailing backslashes so the CRT sees the closing quote.
            crt = '"' + part + "\\" * (len(part) - len(part.rstrip("\\"))) + '"'
        quoted.append(crt)
    line = " ".join(quoted)
    return line if len(line.encode("utf-16-le")) // 2 <= 8191 else argv


def toml_rerun_command(c):
    """The shell command, or exact argv if a safe cmd.exe line cannot be supplied."""
    prefix, _verified = toml_python_argv(c)
    argv = list(prefix or [TOML_PYTHONS[-1]]) + ["-I", os.path.abspath(__file__)] + list(c.argv)
    return _format_toml_rerun(argv)


def require_toml(c, reasons):
    """Refuse, before any side effect, a command whose steps need TOML on a Python without ``tomllib``."""
    if not reasons or stack_toml.available():
        return
    prefix, verified = toml_python_argv(c)
    rerun = _format_toml_rerun(list(prefix or [TOML_PYTHONS[-1]]) + ["-I", os.path.abspath(__file__)] + list(c.argv))
    extra = {"requires": "python>=3.11", "rerun": rerun}
    if verified and prefix[1:2] and prefix[1].startswith("-3"):
        advice = ("Re-run it with a newer Python found through the `py` launcher "
                  "(py -3.13, py -3.12 or py -3.11 on PATH is best)")
    elif verified:
        advice = "Re-run it with a newer Python (python3.13, 3.12 or 3.11 on PATH is best)"
    elif prefix:
        advice = ("Re-run it with the `py` launcher (no py -3.13, py -3.12 or py -3.11 probe passed; "
                  "install Python 3.11 or newer if the launcher has none)")
    else:
        advice = ("No Python 3.11 or newer was found on PATH. Install Python 3.11 or newer first, "
                  "then re-run it")
    if isinstance(rerun, list):
        extra.update(rerun=None, rerun_argv=rerun)
        advice += " using this argv array (pass it to a launcher without a shell; do not paste it into cmd.exe): "
        advice += json.dumps(rerun)
    else:
        advice += ": " + rerun
    raise TomlRequired(
        "%s needs Python 3.11+ for %s, and this is Python %s, which has no TOML reader. Nothing was changed or "
        "recorded. %s" % (c.args.command, " and ".join(reasons), ".".join(str(n) for n in sys.version_info[:3]), advice),
        extra)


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
        if "codex" in c.hosts:
            reasons.append("writing the Codex MCP entries in %s" % hosts_mod.codex_config_path(c.home, c.env))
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
        return stack_toml.read_utf8(Path(path))  # a leading BOM is not content
    except (OSError, UnicodeDecodeError):
        return None


def _read_text_lossless(path):
    """Text of ``path`` with line endings untouched, bad bytes preserved and any BOM kept."""
    with open(str(path), encoding="utf-8", errors="surrogateescape", newline="") as handle:
        return handle.read()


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
_SECRET_ENV_LINE = re.compile(r"^([+-]\ufeff?\s*(?:export\s+)?[\w.-]*%s[\w.-]*\s*=\s*).*$" % _SECRET_NAME, re.I)
_SECRET_JSON_VALUE = re.compile(r'("[^"\n]*%s[^"\n]*"\s*:\s*)("(?:[^"\\\n]|\\.)*"|[^,\s}\]]+)' % _SECRET_NAME, re.I)


def mask_secrets(line):
    """A diff line with the value of a secret-looking setting (``*_TOKEN=...``, ``"api_key": "..."``) replaced.
    A content line whose own text starts with ``--`` or ``++`` shows as ``--- ...`` or ``+++ ...``, so no line
    is exempted by prefix here; ``unified`` exempts only the leading file-header lines, by position."""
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
    if name.endswith(".json"):
        return _json_view(text)
    if name.endswith(".toml"):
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
    def _shown(line, is_header=False):
        shown = line if line.endswith("\n") else line + "\n"
        if is_header:
            return shown
        if shown.startswith(("+", "-")):
            shown = stack_redact.mask_url(shown)
        shown = mask_secrets(shown)
        # A line read losslessly (surrogateescape) may carry a lone surrogate; it cannot be
        # encoded as UTF-8 by a human or --json consumer. Show it as its visible escape,
        # as stack_hosts._dump_json does.
        return re.sub("[\ud800-\udfff]", lambda m: "\\u{:04x}".format(ord(m.group())), shown)
    # Only the first two lines difflib emits are the ``--- a/...`` / ``+++ b/...`` file headers; every later
    # ``+``/``-`` line is content, even when the changed line itself starts with ``++`` or ``--``.
    return "".join(_shown(line, index < 2) for index, line in enumerate(diff + extra))


def service_file_diff(path, content):
    # Existing units and plists can carry credentials. Mask service settings before selecting changed lines.
    def mask(text):
        if text is None:
            return None
        if path.endswith(".plist"):
            try:
                plist = plistlib.loads(text.encode("utf-8"))
                args = plist.get("ProgramArguments")
                if args is not None:
                    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
                        raise ValueError("invalid ProgramArguments")
                    plist["ProgramArguments"] = stack_redact.mask_args(args)
                text = plistlib.dumps(plist, sort_keys=False).decode("utf-8")
            except (ValueError, TypeError, AttributeError, OverflowError, ExpatError):
                # A comment-only placeholder has no arguments. Preserve only a generic service label.
                if all(not line.strip() or line.lstrip().startswith("#") for line in text.splitlines()):
                    return "\n".join("# customized service" if line.strip() == "# customized service"
                                     else "# <redacted>" for line in text.splitlines()) + "\n"
                return "(service diff withheld: plist could not be redacted safely)\n"
            text = re.sub(r"(<key>[^<]*%s[^<]*</key>\s*<string>)[^<]*" % _SECRET_NAME,
                          lambda m: m[1] + "***", text, flags=re.I)
        else:
            # A continued command cannot be safely redacted one line at a time.
            if re.search(r'(?im)^\s*Exec[A-Za-z]*\s*=.*\\\s*$', text):
                return "(service diff withheld: continued command)\n"
            def command(match):
                try:
                    args = shlex.split(match[2], comments=False, posix=True)
                    return match[1] + " ".join(shlex.quote(arg) for arg in stack_redact.mask_args(args))
                except ValueError:
                    return match[1] + REDACTED
            text = re.sub(r'(?im)^(\s*Exec[A-Za-z]*\s*=)([^\r\n]*)', command, text)
            text = re.sub(r'(?im)^(\s*Environment\s*=.*?\b[\w.-]*%s[\w.-]*=).*$' % _SECRET_NAME,
                          lambda m: m[1] + "***", text)
        # launchd plists may encode query separators as XML entities.
        if path.endswith(".plist"):
            text = text.replace("&amp;", "&")
        return stack_redact.mask_url(text)

    return unified(mask(read_text(path)), mask(content), path)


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


def _is_within(target, root):
    """True when ``target`` is ``root`` or below it, judging each ancestor of ``target`` by the shared same-path rule."""
    current = target
    while True:
        if rt.same_path(current, root):
            return True
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current = parent


def rebase_env(env, home):
    """Return a copy of env whose state/config overrides never point outside --home."""
    out = dict(env)
    out["HOME"] = str(home)
    # FIVE_TOOL_STACK_HOME and the XDG variables only locate the legacy manifest (Optimax 0.5 to 0.7.2; remove in 1.0)
    for name in ("XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "FIVE_TOOL_STACK_HOME", "OPTIMAX_STACK_HOME",
                 "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        value = out.get(name)
        if value:
            try:
                if name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
                    override = hosts_mod._override_dir(out, name)
                    if override is None:
                        del out[name]
                        continue
                    where = override
                elif name == "XDG_CONFIG_HOME":
                    where = str(value).strip()
                    if not where:
                        del out[name]
                        continue
                else:
                    where = rt.state_dir({name: value}, home) if name == "OPTIMAX_STACK_HOME" else value
                target = os.path.realpath(os.path.expanduser(str(where)))
                root = os.path.realpath(str(home))
                inside = _is_within(target, root)
                if inside and name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME"):
                    # Pass the checked directory, not the original relative or padded spelling.
                    out[name] = target if target == target.strip() else target + os.sep + "."
            except (ValueError, RuntimeError):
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
        if self.opt_outs and (self.opt_ins or args.accept_license or args.adopt):
            raise UsageError("--opt-out is withdrawal-only; do not combine it with --opt-in, --accept-license or --adopt")
        self.licenses = parse_licenses(args.accept_license)
        self.tools_explicit = args.tools is not None
        self.tools = parse_tools(args.tools, args.command) or list(rt.ACTIVE_TOOLS)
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
                          CODEX_HOME=os.path.join(scratch, ".codex"),
                          CLAUDE_CONFIG_DIR=os.path.join(scratch, ".claude"))
            for name in ("HOMEDRIVE", "HOMEPATH"):
                merged.pop(name, None)
        return merged

    def _hosts(self):
        choice = self.args.platform
        if choice in ("claude", "codex"):
            return [choice]
        if choice == "both":
            return ["claude", "codex"]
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
        """RTK and Context Mode are retired: only `retire` (and read-only `status`) may name them."""
        named = [t for t in self.tools if t in rt.RETIRED_TOOLS]
        if named:
            raise UsageError("%s %s retired in Optimax 0.7.0 and %s no longer installed, wired, updated or verified; "
                             "use `stack.py retire --tools %s --yes` to unwire %s"
                             % (", ".join(named), "is" if len(named) == 1 else "are", "is" if len(named) == 1 else "are",
                                RETIRE_TOOLS_ARG, "it" if len(named) == 1 else "them"))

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


def project_refusal(c, root):
    """Why project files must not be written in ``root`` (None when they may be): not a directory, the home
    directory, or not the root of a git repository."""
    real = os.path.realpath(str(root))
    if not os.path.isdir(real):
        return "%s is not a directory" % root
    if rt.same_path(real, os.path.realpath(str(c.home))):
        return "%s is your home directory, not a project" % root
    if not os.path.exists(os.path.join(real, ".git")):
        return ("%s is not a git repository root (no .git there); run it from the repository root or pass --project" % root)
    return None


def project_roots(c):
    """The repository roots the stored ``project_files`` opt-in was given for (empty: it applies nowhere)."""
    return si.project_roots(c.home, c.env)


class View:
    """Stored consent plus what the current command would record (for plans and dry runs)."""

    def __init__(self, c, caps, tools, with_opts):
        self.c = c
        self.p_tools = {t: set(caps) for t in tools} if caps else {}
        self.p_opts = set(c.opt_ins) if with_opts else set()
        self.project_refused = None
        self.new_project_root = None
        if "project_files" in self.p_opts:  # the opt-in is for this project root: a refused root cannot take it
            self.project_refused = project_refusal(c, c.project_dir())
            if self.project_refused:
                self.p_opts.discard("project_files")
        self.p_lic = {spec.partition("=")[0] for spec in c.licenses}

    def tool(self, tool, cap):
        return si.granted(tool, cap, self.c.home, self.c.env) or cap in self.p_tools.get(tool, ())

    def opt(self, name):
        return si.opted_in(name, self.c.home, self.c.env) or name in self.p_opts

    def project(self, root):
        """True when the project_files opt-in covers ``root``: given with this command, or recorded for it earlier."""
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
            if name == "project_files":
                root = os.path.realpath(str(self.c.project_dir()))
                if not si.opted_in_for(root, self.c.home, self.c.env):
                    out.append("opt-in: project_files (%s)" % root)
            elif not si.opted_in(name, self.c.home, self.c.env):
                out.append("opt-in: %s" % name)
        for spec in self.c.licenses:
            if not si.license_accepted(spec.partition("=")[0], self.c.home, self.c.env):
                out.append("licence: %s" % spec)
        return out


def opt_out(c, names, source):
    """Withdraw stored opt-ins (the log keeps the grant and the withdrawal). Changes nothing else on disk."""
    return si.opt_out(names, source, c.home, c.env)


def _project_change_happened(c, view, w, failed):
    """True when a gated project change demonstrably happened in this command
    despite a planning-time project_files failure (a blocked index, or a refused
    .gitignore), so that failure is reported without withdrawing the fresh root
    grant: something the opt-in gates did change. Only a planning mark is
    excused this way - a failure execute_wire itself recorded (a failed index
    run, a .gitignore that could not be written) is in `failed` but not in
    w.failed_gates, and it always withdraws, as before. Judged from what
    execute_wire actually did: a .gitignore this command planned whose block
    is now present and correct (written by this command, or already correct
    under that plan) counts, as does an
    index plan that ran successfully in this command. A CI skip of planned
    project work does not count here: under CI neither gated change runs, so
    a planned-but-not-run index cannot excuse a planning failure; only an
    unchanged .gitignore does. An index that failed at execute, or never
    ran because execute_wire returned before step 7, does not."""
    if "project_files" not in w.failed_gates:
        return False
    if getattr(w, "index_ran_ok", False):
        return True
    # r3emd/F-C2-1: an already-correct .gitignore excuses the failure only
    # when this command planned that .gitignore (agentmemory was wired):
    # evidence this command did not produce -- a block that merely pre-exists
    # while no project change was planned -- must not keep the fresh grant.
    planned = getattr(w, "gitignore_plan", None)
    if planned is None or planned.get("action") == "refused":
        return False
    root = view.new_project_root or str(c.project_dir())
    try:
        plan = si.plan_gitignore_block(root)
    except OSError:
        return False
    return plan["action"] == "unchanged"


def forget_failed_opt_ins(c, view, result, failed, source, w=None):
    """Withdraw only consent added by this command for changes that failed."""
    fresh = {line.split(": ", 1)[1].split(" (", 1)[0] for line in result.get("consent_recorded", [])
             if line.startswith("opt-in: ")}
    gone = opt_out(c, [n for n in failed if n in fresh and n != "project_files"], source)
    if ("project_files" in failed and view.new_project_root
            and not (w is not None and _project_change_happened(c, view, w, failed))):
        if si.withdraw_project_root(view.new_project_root, source, c.home, c.env,
                                    revoke_empty="project_files" in fresh):
            gone.append("project_files")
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
    fresh_opts = sorted(n for n in view.p_opts - {"project_files"} if not si.opted_in(n, c.home, c.env))
    if fresh_opts:
        si.opt_in(fresh_opts, source, c.home, c.env)
    if "project_files" in view.p_opts:
        root = os.path.realpath(str(c.project_dir()))
        if si.grant_project_root(root, source, c.home, c.env):
            view.new_project_root = root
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
            lean_config_copied = False
            if "leanctx" in jobs:
                source = hosts_mod.leanctx_config_path(c.home, c.env)
                try:
                    if source.exists():
                        stack_probe.ask(lambda *args, **kwargs: None, {}, [], scratch=scratch,
                                        seed={".config/lean-ctx/config.toml": source}, strict_seed=True)
                    lean_config_copied = True
                except OSError:
                    pass  # A scratch probe without the config cannot verify effective exposure.
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                futures = {tool: pool.submit(stack_probe.mcp_handshake, argv, c.child_env(extra, scratch),
                                             c.handshake_timeout)
                           for tool, (argv, extra) in jobs.items()}
                for tool, future in futures.items():
                    got = future.result()
                    results[tool] = {"ok": got["ok"], "tools": list(got["tools"]), "error": got["error"],
                                     "server": got["server_info"],
                                     "effective_config": tool != "leanctx" or lean_config_copied}
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    return results


def handshake_summary(handshakes):
    return {tool: {"ok": h["ok"], "tools": len(h["tools"]), "error": h["error"]} for tool, h in handshakes.items()}


# =========================================================================== lean-ctx config helpers

def lean_literal(key, value):
    if key in LEAN_LIST_KEYS:
        values = [v for v in value.split(",") if v] if isinstance(value, str) else value
        return stack_toml.render_value(values)
    if value in ("true", "false"):
        return value
    if re.fullmatch(r"-?\d+", value):
        return value
    return json.dumps(value)


_HEADER = re.compile(r"^\s*\[(?!\[)(.+?)\]\s*(#.*)?$")


def _key_parts(dotted):
    """Compare decoded TOML table names, including escaped quoted names."""
    try:
        parts, end = stack_toml._parse_key(dotted, 0)
    except stack_toml._ScanError:
        return None
    return parts if end == len(dotted) else None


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
    last = anchor
    for i in range(start, end):
        body = lines[i][0]
        parts, end_key = (), 0
        if not inside[i]:
            try:
                parts, end_key = stack_toml._parse_key(body, 0)
            except stack_toml._ScanError:
                pass
        if parts == (key,) and body[end_key:end_key + 1] == "=":
            vstart = stack_toml._skip_ws(body, end_key + 1)
            rest = body[vstart:]
            if rest.startswith('"""') or rest.startswith("'''") or (rest.startswith("[") and "]" not in rest):
                raise ValueError("%s is a multi-line value; cannot edit it structurally" % key)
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


def leanctx_current_disabled_tools(c):
    """The overlap tools lean-ctx's own config already hides, read without tomllib when it is missing.

    The probe hands lean-ctx that config, so later handshakes report effective exposure; the full
    config cannot be parsed when tomllib is unavailable, so only the top-level disabled_tools array is
    lifted from the text for display. None says the config could not be read: callers must not claim
    a name is kept hidden without evidence.
    """
    _, data, err = leanctx_state(c)
    if err is None:
        return stack_probe.leanctx_cm_overlap_names(as_list((data or {}).get("disabled_tools")))
    if not getattr(err, "unreadable", False):
        return None  # invalid TOML: its parsed contents are not trustworthy for a kept name
    text = read_text(hosts_mod.leanctx_config_path(c.home, c.env))
    if text is None:
        return None
    try:
        entries = stack_toml._scan(text)
    except Exception:
        return None
    for entry in entries:
        if entry.kind != "kv" or entry.table or entry.key != ("disabled_tools",):
            continue
        raw = text[entry.vstart:entry.vend].strip()
        if not raw.startswith("["):
            return None  # a non-array cannot name kept tools
        names = []
        pos = 1
        while True:
            while pos < len(raw) and raw[pos] in " \t\r\n":
                pos += 1
            if pos >= len(raw) or raw[pos] == "]":
                break
            if raw[pos] == ",":
                pos += 1
                continue
            if raw[pos] == "#":
                while pos < len(raw) and raw[pos] != "\n":
                    pos += 1
                continue
            if raw[pos] not in "\"'":
                return None  # a non-string entry cannot be named reliably
            try:
                end = stack_toml._skip_string(raw, pos)
            except Exception:
                return None
            body = raw[pos + 1:end - 1]
            names.append(stack_toml._unescape_basic(body) if raw[pos] == '"' else body)
            pos = end
        return stack_probe.leanctx_cm_overlap_names(names)
    return []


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
        after = edit_leanctx_text(text, [(LEANCTX_EXECUTE_KEY, current + missing)])
        stack_toml.loads(after)  # refuse invalid output before it can reach the writer
    except (ValueError, stack_toml.TomlEditError) as exc:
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
    # asked in a scratch HOME (lean-ctx writes telemetry identity and one-shot files when it starts); the user's own
    # config is copied in read-only so the answer is still the stored preference
    seed = {os.path.join(".config", "lean-ctx", "config.toml"): hosts_mod.leanctx_config_path(c.home, c.env)}
    rc, out, _err = stack_probe.ask(c.ctx.runner, c.env, [command, "telemetry", "status"], timeout=15, seed=seed)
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
        dry = run_plan_preserving_instructions(c, plan, dry_run=True)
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
    if "graphify" in tools:
        out.append(GRAPHIFY_NOTE)
    if "leanctx" in tools:
        out.append(LEANCTX_TELEMETRY_NOTE)
    return out


def require_explicit_tools(c):
    if not c.tools_explicit:
        raise UsageError("pass --tools LIST|all: name the tools to change, even with stored consent")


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
        except FileNotFoundError:
            snap[str(path)] = None
        except OSError as exc:
            raise OSError("could not snapshot %s: %s" % (path, exc)) from exc
    save_tool_snapshot(c, snap)
    return snap


def save_tool_snapshot(c, snap):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    root = rt.backups_dir(c.env, c.home) / (stamp + "-pre-install")
    for key, data in snap.items():
        if data is not None:
            target = root / hosts_mod._backup_name(Path(key))
            try:
                si.atomic_write(target, data, root=rt.state_write_root(c.env, c.home), private_dir=True)
            except OSError as exc:
                raise OSError("could not save snapshot of %s to %s: %s" % (key, target, exc)) from exc
    rt.prune_backups(c.env, c.home)  # this copy is written after the consent save pruned; keep the bound
    return root


def snapshot_instruction_files(c):
    snap = {}
    for path in instruction_files(c):
        try:
            snap[str(path)] = path.read_bytes()
        except FileNotFoundError:
            snap[str(path)] = None
    return snap


def restore_instruction_files(c, snap, errors=None):
    """Updaters (lean-ctx update, brew upgrade) rewrite CLAUDE.md and AGENTS.md; put them back byte for byte."""
    restored = []
    for path, override in zip(instruction_files(c), ("CLAUDE_CONFIG_DIR", "CODEX_HOME")):
        root = hosts_mod._override_dir(c.env, override) or c.home
        before = snap.get(str(path))
        try:
            try:
                now = path.read_bytes()
            except FileNotFoundError:
                now = None
            if now == before:
                continue
            if before is None:
                rt.contained_path(path, root, follow_leaf=False).unlink()
            else:
                si.atomic_write(path, before, root=root, mode=0o644, preserve_mode=True)
            restored.append(str(path))
        except OSError as exc:
            if errors is None:
                raise
            errors.append("could not restore instruction file %s: %s" % (path, exc))
    return restored


def run_plan_preserving_instructions(c, plan, dry_run=False, restored=None, errors=None):
    if dry_run:
        return si.run_plan(plan, dry_run=True, ctx=c.ctx)
    snapshot = snapshot_instruction_files(c)
    try:
        return si.run_plan(plan, dry_run=False, ctx=c.ctx)
    finally:
        changed = restore_instruction_files(c, snapshot, errors=errors)
        if restored is not None:
            restored.extend(path for path in changed if path not in restored)


def rewire_after_tool_change(c):
    """Re-converge host wiring (under the consent already recorded) after an installer or updater ran."""
    wired = [t for t in rt.ACTIVE_TOOLS if si.granted(t, "wire", c.home, c.env)]
    if not wired or not c.hosts:
        return None
    saved = c.tools
    c.tools = wired
    w = None
    try:
        view = c.view(())
        w = build_wire(c, view, post_install=False)
        outcome = execute_wire(c, view, w, post_install=False)
    except Exception as exc:
        # cmd_install withdraws fresh opt-ins on this path (as cmd_wire does for
        # execute_wire), but only for gates that have not completed yet, so
        # surface the gates the rewire reached before it raised, and the wire
        # state itself: a planning-time project_files failure is excused when
        # a gated project change demonstrably happened before the raise
        # (r2el/F-C2-1), judged by _project_change_happened on that state.
        try:
            exc.completed_gates = set(w.completed_gates) if w is not None else set()
            exc.failed_gates = set(w.failed_gates) if w is not None else set()
            exc.wire_state = w
        except Exception:
            pass
        raise
    finally:
        c.tools = saved
    outcome["ok"] = not outcome["errors"] and not outcome["drift"]
    # r2em/F-C2-3 + r2sl/F-C2-1: finished work is what actually completed --
    # a completed gate, an instruction write that changes a file, or a
    # successful Graphify index (K301's index_ran_ok). A blocked instruction
    # plan alone completed nothing, and a Graphify-only rewire that indexed
    # successfully did finish gated work even with no completed gate.
    outcome["finished_work"] = bool(w.completed_gates or w.index_ran_ok
                                    or any(ch.changes_file for ch in w.instruction_plans))
    # r2el/F-C2-1: surface the rewire's wire state so cmd_install can judge a
    # planning-time project_files failure from what its execute_wire actually
    # did (completed gates and the index evidence), as the wire path does.
    outcome["wire_state"] = w
    return outcome


def cmd_install(c, action):
    require_explicit_tools(c)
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
    rewired = None
    try:
        # r2exh/F-C2-1: record_consent has already run, so anything that raises
        # from here (the snapshot, the restore in the finally below, or the
        # rewire) must withdraw the fresh opt-ins before propagating, mirroring
        # cmd_wire. The snapshot stays after record_consent: save_tool_snapshot
        # must run after the consent save prunes old backups.
        snapshot = snapshot_files(c)
        ran = False
        restored = []
        try:
            for entry, shown in zip(entries, result["results"]):
                if entry["status"] == "skipped":
                    continue
                ran = True
                plan = entry["plan"]
                res = run_plan_preserving_instructions(c, plan, restored=restored)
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
            if ran:
                restored.extend(path for path in restore_instruction_files(c, snapshot) if path not in restored)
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
                    result["rewire"] = {k: rewired.get(k) for k in ("ok", "applied", "errors", "drift", "notes", "skipped",
                                                                    "failed_opt_ins")}
                    ok = ok and bool(rewired["ok"])
    except Exception as exc:
        forget_failed_opt_ins(c, view, result,
                              (set(si.OPT_INS) - set(getattr(exc, "completed_gates", ()) or ()))
                              | set(getattr(exc, "failed_gates", ()) or ()),
                              "stack.py %s: the gated change failed" % action,
                              getattr(exc, "wire_state", None))
        raise
    # sh/F-P3-1: `install`/`update` record every --opt-in up front, but an opt-in is
    # kept only when the gated change happened in this command. A skipped (already
    # installed) tool, a failed installer, and a run with no rewire ran no gated
    # step, so their fresh opt-ins are withdrawn here (CHANGELOG: withdrawn "on
    # every failure path"). When a rewire ran, withdraw exactly the gates it
    # reports as failed -- unless it finished no gated work at all and reported
    # none (a silent skip: no completed gate, no instruction write and no
    # successful index, r2em/F-C2-3 + r2sl/F-C2-1), in which
    # case no gated step ran either and the fresh set is withdrawn.
    if rewired is not None:
        if rewired.get("finished_work") or result.get("rewire", {}).get("failed_opt_ins"):
            failed_opt_ins = rewired.get("failed_opt_ins", ())
        else:
            failed_opt_ins = si.OPT_INS
    else:
        failed_opt_ins = si.OPT_INS
    # r2el/F-C2-1: pass the rewire's wire state so _project_change_happened
    # can excuse a planning-time project_files failure (a refused .gitignore)
    # when the rewire's Graphify index ran. The helper already refuses to
    # excuse a failure execute_wire itself recorded (not in failed_gates),
    # so an execute failure still withdraws; and S2P's completed_gates mark
    # means a refusing rewire that completed no project work reports the
    # gate in failed_opt_ins via failed|failed_gates, not via the excuse.
    rewire_w = rewired.get("wire_state") if rewired is not None else None
    forget_failed_opt_ins(c, view, result, failed_opt_ins,
                          "stack.py %s: the gated change failed" % action, rewire_w)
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
        self.completed_gates = set()  # gated changes completed before any execution exception
        self.wire_tools = []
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
        self.leanctx_cfg_blocked = False  # a blocked lean-ctx config change was planned (repair cannot apply)
        self.instruction_plans = []  # lean-ctx rules block removals in CLAUDE.md / AGENTS.md (opt-in)
        self.post_plans = []
        self.env_plan = None
        self.service_plan = None
        self.gitignore_plan = None
        self.index_plan = None
        self.index_ran_ok = False  # execute_wire step 7: the index actually ran and succeeded
        self.pending_gates = []
        self.with_rtk = False
        self.host_entries = {}
        self.cm_major = None
        self.telemetry = None
        self.cm_registered = False  # Context Mode still registered with some host, or unknown (its overlap rules stay live)
        self.cm_state = "absent"    # registered | absent | unknown
        self.cm_unreadable = []     # host configs that could not be read while cm_state is unknown
        self.base_url = si.AGENTMEMORY_BASE_URL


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
        leanctx_disabled_tools=None, leanctx_config=False)


def build_wire(c, view, post_install=True):
    w = Wire()
    if view.project_refused:  # the opt-in was given for a root that cannot take it
        w.errors.append("project files not changed and the project_files opt-in not recorded: %s" % view.project_refused)
        w.failed_gates.add("project_files")
    for tool in c.tools:
        if not view.tool(tool, "wire"):
            w.skipped[tool] = "no wire consent"
    manifest0 = c.manifest()
    candidates = [t for t in c.tools if t not in w.skipped]
    w.env2 = c.manifest_env()
    for tool in candidates:
        if not c.cli_path(tool, manifest0) or not resolve_cmd(rt.command_override(tool, w.env2), c.env):
            w.skipped[tool] = "not installed"
    w.wire_tools = [t for t in candidates if t not in w.skipped]
    if not w.wire_tools:
        w.notes.append("nothing to wire: no selected tool has both wire consent and an installed binary")
        # om/F-P3-4: no tool is wired, so no gated project change (the .gitignore
        # block or the Graphify index) can happen in this command; a fresh
        # project_files opt-in for this root must not be kept. (project_refused
        # already marked the gate above when the root cannot take it.)
        if not view.project_refused and "project_files" in view.p_opts:
            w.failed_gates.add("project_files")
        return w
    versions = {t: v["version"] for t, v in c.versions(rt.ACTIVE_TOOLS, manifest0).items() if v["ok"]}
    token = rt.manifest_hash(c.env, c.home)
    w.payload, w.changed = rt.plan_manifest(w.env2, c.home, versions=versions)
    w.token = token
    path = rt.manifest_path(w.env2, c.home)
    w.before_text, w.after_text = read_text(path), encode_manifest(w.payload)
    if w.changed:
        w.items.append({"id": "manifest", "kind": "file", "gate": None, "granted": True, "path": str(path),
                        "description": "%s the Optimax context-stack manifest (optimax-context-stack/v1)" %
                                       ("update" if w.before_text else "create"),
                        "diff": unified(w.before_text, w.after_text, path)})
    # MCP handshakes (needed to compute lean-ctx disabled tools)
    probe = [t for t in MCP_TOOLS if t in w.wire_tools]
    w.cm_unreadable = []
    w.cm_state = hosts_mod.context_mode_state(c.home, c.env, project=c.project_dir(), unreadable=w.cm_unreadable)
    # unknown (a config that could hold Context Mode cannot be read) is treated as still registered: never shrink
    w.cm_registered = w.cm_state != "absent"
    if "leanctx" in w.wire_tools:
        # Context Mode's tool list matters only while it is still registered (not yet retired): then LeanCTX must not
        # expose the names it serves
        wanted = ("context_mode", "agentmemory") if w.cm_registered else ("agentmemory",)
        probe += [t for t in wanted if t not in probe and
                  resolve_cmd(rt.launch_spec(w.payload, t)["command"], c.env)]
    w.cm_major = major_of(versions.get("context_mode") or recorded_entry(manifest0, "context_mode").get("version"))
    w.handshakes = probe_mcp(c, w.payload, probe, w.cm_major)
    lean = w.handshakes.get("leanctx")
    if lean and lean["ok"]:
        got = stack_probe.leanctx_disabled_tools(lean["tools"], (w.handshakes.get("context_mode") or {}).get("tools", []),
                                                 (w.handshakes.get("agentmemory") or {}).get("tools", []),
                                                 cm_active=w.cm_registered)
        w.disabled, w.unknown = list(got), list(got.unknown)
        for other in ("context_mode", "agentmemory"):
            if other in probe and not w.handshakes[other]["ok"]:
                w.notes.append("disabled_tools computed without %s's tool list: %s" % (other, w.handshakes[other]["error"]))
        if w.unknown:
            w.notes.append("lean-ctx tools left enabled that are not known to be safe (review): " + ", ".join(w.unknown))
        if w.cm_state == "unknown":
            # Newly hidden names are only half the kept list: an earlier wire already hid the rest, so
            # they are absent from the exposed handshake and from w.disabled. Name every kept tool.
            kept = leanctx_current_disabled_tools(c)
            overlap = sorted(set(stack_probe.leanctx_cm_overlap_names(w.disabled)) |
                             set(kept or ()))
            where = ", ".join(sorted({str(u.get("path", "")) for u in w.cm_unreadable if u.get("path")})) or "a host config"
            if overlap:
                w.notes.append(
                    "Context Mode state is unknown because %s cannot be read: lean-ctx overlap tools stay hidden "
                    "until the config can be read; this never shrinks the list: %s" % (where, ", ".join(overlap)))
            else:
                w.notes.append(
                    "Context Mode state is unknown because %s cannot be read, so its overlap tools stay hidden "
                    "until the config can be read; this never shrinks the list" % where)
    elif "leanctx" in w.wire_tools:
        w.notes.append("lean-ctx MCP handshake failed (%s): disabled_tools cannot be computed" % (lean or {}).get("error"))
    # host planning
    wired_names = {rt.MCP_NAMES[t] for t in MCP_TOOLS if t in w.wire_tools}
    w.entries = {n: e for n, e in rt.mcp_entries(w.payload).items() if n in wired_names}
    w.host_entries = {h: {n: e for n, e in rt.mcp_entries(w.payload, host=h, cm_major=w.cm_major).items()
                          if n in wired_names} for h in ("claude", "codex")}
    w.with_rtk = False  # RTK is retired: wire never adds its hook
    base = plan_hosts(c, view, w, {})
    gate_flags = {g: view.opt(g) for g in ("disable_cm_plugin", "remove_conflicting_hooks")}
    effective = plan_hosts(c, view, w, gate_flags) if any(gate_flags.values()) else base
    w.eff_changes = effective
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
                if gate == "disable_cm_plugin":
                    desc = "; ".join(ch.description for ch in with_gate
                                     if str(ch.path) == path_key and ch.plugin_replacements)
                elif path_key == str(hosts_mod.claude_settings_path(c.home, c.env)):
                    desc = "remove LeanCTX rewrite/observe hooks and the obsolete Context Mode cache-heal hook on Claude"
                else:
                    desc = "remove LeanCTX codex-pretooluse/session-start/observe hooks on Codex"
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
                w.leanctx_cfg_blocked = True
                if granted:
                    w.errors.append(change.description)
                    w.failed_gates.add("repair_tool_config")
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
        if w.telemetry != "off":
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
    cmds = {t: c.cli_path(t, manifest0) for t in ("graphify", "agentmemory")}
    c.ctx.commands = {t: p for t, p in cmds.items() if p}
    if post_install:
        done = load_post_install(c)
        for tool in ("graphify", "agentmemory"):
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
            try:
                before = _read_text_lossless(env_plan["path"])  # the planner's own read: BOM and line endings kept
            except OSError:
                before = read_text(env_plan["path"])
            if before and not before.endswith("\n"):
                # the planner only appended the missing final newline before its block; that is not a change
                newline = "\r\n" if "\r\n" in env_plan["text"] else "\n"
                if env_plan["text"].startswith(before + newline):
                    before += newline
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
                    path = step.params.get("path")
                    diff = ""
                    if step.action == "write_file":
                        diff = service_file_diff(path, step.params["content"])
                    w.items.append({"id": "action:%s:%s" % (step.action, path or ""),
                                    "kind": "file" if step.action == "write_file" else "action",
                                    "gate": "service", "granted": granted, "path": path,
                                    "description": step.describe(), "diff": diff})
            if not granted and "service" not in w.pending_gates:
                w.pending_gates.append("service")
    # project files (opt-in, for one repository root)
    project = c.project_dir()
    if not view.project_refused and (c.project is not None or view.project(project)):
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
                before = plan.get("before")
                w.items.append({"id": "file:%s" % plan["path"], "kind": "file", "gate": "project_files", "granted": granted,
                                "path": plan["path"], "description": "add the agentmemory managed block to .gitignore",
                                "diff": unified(before, plan["text"], plan["path"])})
                if not granted and "project_files" not in w.pending_gates:
                    w.pending_gates.append("project_files")
        if "graphify" in w.wire_tools and not refusal:
            plan = si.plan_graphify_index(project, c.ctx)
            w.index_plan = plan
            if plan.blocked:
                if granted:  # the opt-in is for a change that cannot happen: a failure, not silence
                    w.errors.append("graphify index not planned: %s" % plan.blocked)
                    # Mark the gate failed here; forget_failed_opt_ins withdraws
                    # it only when no project change happened at all, so a
                    # .gitignore written by this same command keeps the opt-in,
                    # as with a refused .gitignore alongside a successful index.
                    w.failed_gates.add("project_files")
            else:
                for step in plan.steps:
                    w.items.append(_command_item(step.argv, step.describe(), "project_files", granted))
                w.notes.extend(plan.disclosures)
                if not granted and "project_files" not in w.pending_gates:
                    w.pending_gates.append("project_files")
        # om/F-P3-4: when the opt-in was given with this command for this root but
        # neither gated project change was planned or already holds, the fresh
        # root grant must be withdrawn (CHANGELOG: withdrawn "on every failure
        # path"). An already-correct .gitignore block satisfies the gate (as
        # telemetry already off does), and a blocked or refused plan has already
        # marked the gate above; a CI skip of planned work is a reported skip,
        # not a failure, so it keeps the grant (execute_wire notes it). A grant made
        # earlier (not by this command) is never withdrawn here: the mark only
        # withdraws consent this command recorded (forget_failed_opt_ins).
        if granted and "project_files" in view.p_opts and not refusal:
            gitignore_planned = w.gitignore_plan is not None and w.gitignore_plan["action"] not in ("refused",)
            index_planned = w.index_plan is not None and not w.index_plan.blocked
            index_blocked = w.index_plan is not None and bool(w.index_plan.blocked)
            if not gitignore_planned and not index_planned:
                # No gated project change happened or is already satisfied. When
                # the index was blocked that was already marked a failure above;
                # when neither tool planned any work the gate is marked failed
                # now - unless CI skipped planned work (a reported skip, decided
                # in execute_wire), which the planned-work branches above cover.
                if (hosts_mod.ci_active(c.env) and not index_blocked
                        and not (w.gitignore_plan is None and w.index_plan is None)):
                    pass  # CI skipped planned project work: keep the opt-in (execute_wire notes it)
                else:
                    w.failed_gates.add("project_files")
    return w


def post_install_path(c):
    return c.ctx.stack_home / "post_install.json"


def load_post_install(c):
    data = read_json(post_install_path(c))
    return set(data.get("done", [])) if data and isinstance(data.get("done"), list) else set()


def save_post_install(c, done):
    si.atomic_write(post_install_path(c), json.dumps({"schema": 1, "done": sorted(done)}, indent=2) + "\n",
                     root=rt.state_write_root(c.env, c.home), private_dir=True)


def wire_view_result(c, w):
    return {"items": w.items, "blocked": None, "skipped_tools": w.skipped,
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
    _, before_config, before_error = leanctx_state(c)
    if before_error:
        result["errors"].append("lean-ctx config could not be read before update: %s" % before_error)
        return
    before_disabled = set(as_list((before_config or {}).get("disabled_tools")))
    owned_before = set(hosts_mod.leanctx_owned_disabled(c.home, c.env)) & before_disabled
    plan = si.Plan(tool="leanctx", action="config", capability="repair_tool_config",
                   requires={"opt_ins": ["repair_tool_config"]})
    for change in w.leanctx_cfg:
        plan.steps.append(si.Step(kind="command", argv=list(change.argv), desc=" ".join(change.argv), timeout=60))
    path = hosts_mod.leanctx_config_path(c.home, c.env)
    try:
        config_root = (hosts_mod._override_dir(c.env, "XDG_CONFIG_HOME") or c.home).resolve()
        target = rt.contained_path(path, config_root)
        try:
            original_mode = target.stat().st_mode & 0o7777
        except FileNotFoundError:
            original_mode = None
        original = None
        if original_mode is not None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = rt.backups_dir(c.env, c.home) / stamp / hosts_mod._backup_name(path)
            rt.backup_file(target, backup, root=rt.state_write_root(c.env, c.home), source_root=config_root)
            original = backup.read_bytes()
            result["backups"].append(str(backup))
        if rt.contained_path(path, config_root) != target:
            raise OSError("lean-ctx config destination changed before update")
    except (OSError, RuntimeError, ValueError) as exc:
        result["errors"].append("could not back up lean-ctx config before update (%s); left it unchanged" % exc)
        return
    def check_destination():
        if rt.contained_path(path, config_root) != target:
            raise OSError("lean-ctx config destination changed during update")

    def rollback():
        try:
            check_destination()
            if original is None:
                rt.contained_path(target, config_root, follow_leaf=False).unlink(missing_ok=True)
            else:
                si.atomic_write(target, original, root=config_root, mode=original_mode, follow_leaf=False)
        except OSError as exc:
            result["errors"].append("lean-ctx config rollback failed: %s" % exc)

    try:
        res = run_plan_preserving_instructions(c, plan)
        check_destination()
    except (OSError, RuntimeError, ValueError) as exc:
        result["errors"].append("lean-ctx config update failed: %s" % exc)
        rollback()
        return
    if not res["ok"]:
        result["notes"].append("`lean-ctx config set` did not succeed (%s); editing config.toml structurally" %
                               (res.get("error") or "unknown error"))
    remaining = [ch for ch in hosts_mod.plan_leanctx_config(c.home, c.env, w.disabled, command=w.leanctx_cmd,
                                                            shrink_cm_overlap=not w.cm_registered)
                 if ch.kind == "command"]
    pending_applied = []
    if remaining:
        try:
            before = read_text(path)
            after = edit_leanctx_text(before, leanctx_settings(remaining))
        except (ValueError, OSError) as exc:
            result["errors"].append("lean-ctx config: %s" % exc)
            rollback()
            return
        change = hosts_mod.Change(path, "update lean-ctx config.toml structurally", before, after, host="leanctx")
        applied = hosts_mod.apply([change], c.env, c.home)
        result["backups"].extend(applied.backups)
        if applied.errors:
            result["errors"].extend(applied.errors)
            rollback()
            return
        pending_applied = applied.applied
    recheck = hosts_mod.plan_leanctx_config(c.home, c.env, w.disabled, command=w.leanctx_cmd,
                                            shrink_cm_overlap=not w.cm_registered)
    left = [ch for ch in recheck if ch.kind == "command"]
    unverified = [ch for ch in recheck if ch.kind == "blocked"]
    if unverified:  # the post-check could not run: never report success on a config that was not re-read
        result["errors"].append("lean-ctx config could not be checked after the update, so the change is not "
                                "reported as done: %s" % unverified[0].description)
    if left:
        result["errors"].append("lean-ctx config still lacks: " + "; ".join(" ".join(ch.argv[3:]) for ch in left))
    if left or unverified:
        rollback()
        return
    _, after_config, error = leanctx_state(c)
    if error:
        result["errors"].append("lean-ctx config could not be read for receipt: %s" % error)
        rollback()
        return
    result["applied"].extend(pending_applied)
    after_disabled = set(as_list((after_config or {}).get("disabled_tools")))
    owned = (owned_before | ((after_disabled - before_disabled) & set(w.disabled or ()))) & after_disabled
    receipt = hosts_mod.leanctx_owned_receipt_path(c.home, c.env)
    try:
        si.atomic_write(receipt, json.dumps({"schema": 1, "disabled_tools": sorted(owned)}, indent=2) + "\n",
                        root=rt.state_write_root(c.env, c.home), private_dir=True)
    except OSError as exc:
        result["errors"].append("lean-ctx disabled-tools receipt not written: %s" % exc)


def execute_wire(c, view, w, post_install=True):
    result = {"applied": [], "backups": [], "errors": list(w.errors), "notes": list(w.notes), "drift": list(w.drift),
              "host_writes_skipped": False}
    failed = set()  # opt-ins whose gated step failed: an opt-in is not kept for a change that did not happen
    ci = hosts_mod.ci_active(c.env)
    # 1. shared manifest
    result["manifest"] = {"path": str(rt.manifest_path(w.env2, c.home)), "changed": w.changed}
    if w.changed:
        try:
            rt.write_manifest(w.payload, w.token, w.env2, c.home)
            result["applied"].append(result["manifest"]["path"])
        except (rt.ManifestConflict, rt.ForbiddenPath, ValueError, OSError) as exc:
            result["errors"].append("manifest not written: %s" % exc)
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
            try:
                snap = snapshot_instruction_files(c)
                recovery = save_tool_snapshot(c, snap)
            except OSError as exc:
                result["errors"].append("instruction snapshot failed; host commands not run: %s" % exc)
                result["failed_opt_ins"] = sorted(si.OPT_INS)
                return result
            done = load_post_install(c)
            restored, restore_errors = [], []
            try:
                for plan in w.post_plans:
                    res = run_plan_preserving_instructions(c, plan, restored=restored, errors=restore_errors)
                    for step, shown in zip(plan.steps, res["steps"]):
                        if shown["status"] == "ok":
                            done.add(" ".join(step.argv))
                    if not res["ok"]:
                        result["errors"].append("%s host command failed: %s" % (plan.tool, res["error"]))
            except (OSError, RuntimeError) as exc:
                result["errors"].append("host command failed: %s" % exc)
            finally:
                restored.extend(path for path in restore_instruction_files(c, snap, errors=restore_errors)
                                if path not in restored)
                if restored:
                    result["instruction_files_restored"] = restored
                    result["notes"].append("a tool command rewrote %s; restored byte for byte" % ", ".join(restored))
                result["errors"].extend("%s (snapshot: %s)" % (error, recovery) for error in restore_errors)
                try:
                    save_post_install(c, done)
                except OSError as exc:
                    result["errors"].append("could not save host command receipt %s: %s" % (post_install_path(c), exc))
            if restore_errors:
                result["failed_opt_ins"] = sorted(si.OPT_INS)
                return result
    # 3. agentmemory .env
    if w.env_plan and w.env_plan["action"] not in ("unchanged", "skip-existing"):
        if ci:
            result["host_writes_skipped"] = True
            result["notes"].append("CI/OPTIMAX_STACK_SKIP_HOST set: the agentmemory .env block was not written")
        else:
            env_res = si.apply_agentmemory_env(c.ctx)
            if env_res.get("error"):
                result["errors"].append("agentmemory .env: " + env_res["error"])
            if env_res["written"]:
                result["applied"].append(env_res["path"])
                result["notes"].append(env_res.get("note", ""))
    # 4. host files, planned fresh after the host commands above
    if w.entries or w.with_rtk or view.opt("remove_conflicting_hooks"):
        gate_flags = {g: view.opt(g) for g in ("disable_cm_plugin", "remove_conflicting_hooks")}
        changes = plan_hosts(c, view, w, gate_flags)
        for change in changes:
            if change.kind == "drift" and change.description not in result["drift"]:
                result["drift"].append(change.description)
            elif change.kind == "blocked":
                result["errors"].append(change.description)
        blocked_paths = {str(change.path) for change in changes if change.kind == "blocked"}
        # r2ehi/F-C2-1: judge each host gate on its own paths, mapped the way
        # build_wire maps them (the finals enabling that gate alone change
        # over the ungated plan), plus the gate's own files when they are
        # blocked outright (no write is planned for them to diff). A gate
        # whose file applied is completed even if a sibling gate's file
        # failed; a skipped (CI) apply completes and fails no gate.
        gate_paths = {}
        if any(gate_flags.values()):
            settings_key = str(hosts_mod.claude_settings_path(c.home, c.env))
            static_owned = {
                "disable_cm_plugin": {settings_key},
                "remove_conflicting_hooks": {settings_key,
                                             str(hosts_mod.codex_hooks_path(c.home, c.env))},
            }
            base_finals = _finals(plan_hosts(c, view, w, {}))
            for gate, on in gate_flags.items():
                if not on:
                    continue
                gate_finals = _finals(plan_hosts(c, view, w, {gate: True}))
                gate_paths[gate] = {path for path, (before, after) in gate_finals.items()
                                    if after != base_finals.get(path, [before, before])[1]}
                gate_paths[gate] |= blocked_paths & static_owned.get(gate, set())
        applied = hosts_mod.apply(changes, c.env, c.home)
        if applied.skipped:
            result["host_writes_skipped"] = True
            result["notes"].append(applied.reason)
        result["applied"].extend(applied.applied)
        result["backups"].extend(applied.backups)
        result["errors"].extend(applied.errors)
        result["notes"].extend(n for n in applied.notes if n not in result["notes"])
        if not applied.skipped:
            failed_paths = set(getattr(applied, "failed_paths", ()) or ())
            # An error with no path (recording receipts) cannot be assigned
            # to a gate, so it fails every opted-in host gate as before.
            unpathable = bool(applied.errors) and not failed_paths
            # r6ehi/F-P3-2: judge a host gate on the hosts it acts on as well as
            # its own paths. disable_cm_plugin acts only on Claude, so a
            # Codex-only wire never plans its change and its path set is empty;
            # it must fail (and withdraw) rather than complete on that empty
            # set. A selected host with an empty path set (the gated state
            # already holds, or nothing needs changing) still completes.
            gate_hosts = {
                "disable_cm_plugin": {"claude"},
                "remove_conflicting_hooks": {"claude", "codex"},
            }
            for gate, on in gate_flags.items():
                if not on:
                    continue
                if unpathable or gate_paths.get(gate, set()) & (failed_paths | blocked_paths) \
                        or not (gate_hosts.get(gate, set()) & set(c.hosts)):
                    failed.add(gate)
                else:
                    w.completed_gates.add(gate)
            # fh/F-P3-7: a drifting shared 'leanctx' entry yields an "info" not-disabling change,
            # neither an error nor blocked, yet the plugin stays enabled: the gated change did not
            # happen, so a fresh disable_cm_plugin opt-in must not be kept. A CI skip is above:
            # applied.skipped keeps the grant, as at 4b.
            if gate_flags.get("disable_cm_plugin") and "disable_cm_plugin" not in failed and any(
                    ch.kind == "info" and "not disabling" in ch.description for ch in changes):
                failed.add("disable_cm_plugin")
                w.completed_gates.discard("disable_cm_plugin")
    # 4b. lean-ctx dependent opt-ins when leanctx is not wired (not selected, or named but not installed):
    # their gated changes cannot happen in this command, so a fresh opt-in must not be kept (ox/F-P3-2).
    # repair_tool_config's instruction-block writes are planned only for a wired leanctx, and
    # disable_cm_plugin's plugin change needs a wired leanctx replacement entry, so neither can be
    # completed here. A CI skip is a reported skip, not a failure, so it never withdraws (as at 5, 5b).
    # When leanctx is wired the existing steps below / at step 4 decide completion and failure.
    if "leanctx" not in w.wire_tools and not ci:
        if view.opt("repair_tool_config"):
            failed.add("repair_tool_config")
            w.completed_gates.discard("repair_tool_config")
        if view.opt("disable_cm_plugin"):
            failed.add("disable_cm_plugin")
            w.completed_gates.discard("disable_cm_plugin")  # step 4 needs a wired leanctx entry to disable a plugin
    # 5. lean-ctx config (opt-in)
    if view.opt("repair_tool_config") and w.leanctx_cfg and "repair_tool_config" not in w.failed_gates:
        errors_before = len(result["errors"])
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
    if not ci and view.opt("repair_tool_config") and (w.leanctx_cfg or writes) and "repair_tool_config" not in failed:
        w.completed_gates.add("repair_tool_config")
    if not ci and view.opt("repair_tool_config") and "leanctx" in w.wire_tools \
            and "repair_tool_config" not in w.failed_gates and "repair_tool_config" not in failed \
            and not w.leanctx_cfg and not getattr(w, "leanctx_cfg_blocked", False) \
            and w.disabled is not None \
            and not any(ch.kind == "blocked" or ch.changes_file for ch in w.instruction_plans):
        # r2emd/F-C2-1 (repair_tool_config half): the config already matches
        # what repair would set and no rules-block write is planned, and the
        # disabled-tools handshake succeeded (w.disabled set, so the config
        # plan verified disabled_tools rather than skipping the check). No
        # command or write need run, so the gated state already holds (as
        # wire accepts) and a leanctx-only rewire with no other work keeps
        # the fresh opt-in instead of withdrawing it as if nothing ran.
        # A blocked config change, a blocked or pending instruction plan, an
        # unverified handshake, or CI never counts. This also covers a
        # Wire that predates leanctx_cfg_blocked.
        w.completed_gates.add("repair_tool_config")
    if not ci and view.opt("repair_tool_config") and "leanctx" in w.wire_tools \
            and "repair_tool_config" not in w.completed_gates | failed | w.failed_gates:
        # r3emx/F-C2-1 + r4el/F-C2-1: neither completion above landed -- the
        # config commands and rules-block writes either ran (and so already
        # completed or failed the gate), were blocked at planning (already
        # in failed_gates), or nothing ran because the handshake was
        # unverified (w.disabled is None) or a rules-block plan is blocked.
        # Record the failure so the fresh opt-in is withdrawn, as
        # CHANGELOG.md promises, instead of being kept merely because
        # nothing failed outright.
        failed.add("repair_tool_config")
    # 5c. lean-ctx telemetry off (opt-in)
    if view.opt("telemetry_off") and "leanctx" not in w.wire_tools and not ci:
        # leanctx is not wired in this command (not selected, or named but not installed), so the
        # gated `telemetry off` cannot happen here: do not keep a fresh opt-in for it (F-P3-1).
        # A CI skip below is a reported skip, not a failure, so it never withdraws; and when
        # leanctx is wired and telemetry is already "off" the gated state already holds.
        failed.add("telemetry_off")
    if view.opt("telemetry_off") and "leanctx" in w.wire_tools and w.telemetry == "off" and not ci \
            and "telemetry_off" not in failed:
        # r2el/F-C2-3: telemetry is already off, so the gated state already
        # holds (as the project_files comment puts it) and no command need run.
        # Record completion so a leanctx-only rewire with no other work keeps
        # the fresh opt-in instead of withdrawing it as if nothing ran.
        # None (an unknown status) never counts, and never under CI.
        w.completed_gates.add("telemetry_off")
    if view.opt("telemetry_off") and "leanctx" in w.wire_tools and w.telemetry != "off":
        if ci:
            result["notes"].append("lean-ctx telemetry not changed (CI)")
        else:
            rc, _out, err = c.ctx.runner([w.leanctx_cmd, "telemetry", "off"], env=None, timeout=30)
            if rc != 0:
                failed.add("telemetry_off")
                result["errors"].append("`lean-ctx telemetry off` failed (rc=%s): %s" % (rc, stack_redact.safe_diagnostic(err)))
            else:
                result["notes"].append("lean-ctx telemetry is off")
                w.completed_gates.add("telemetry_off")
    # 5d. lean-ctx ctx_execute languages (opt-in; planned fresh because step 5 may have rewritten the config)
    if view.opt(LEANCTX_EXECUTE_GATE) and "leanctx" not in w.wire_tools:
        failed.add(LEANCTX_EXECUTE_GATE)
    if view.opt(LEANCTX_EXECUTE_GATE) and "leanctx" in w.wire_tools:
        change = plan_leanctx_execute_languages(c)
        if change is None and not ci and LEANCTX_EXECUTE_GATE not in failed:
            # r2emd/F-C2-1: both languages are already allowed, so the gated
            # state already holds (plan returns None only when the config
            # parsed and both languages are present) and no write need run.
            # Record completion so a leanctx-only rewire with no other work
            # keeps the fresh opt-in instead of withdrawing it as if nothing
            # ran. Never under CI.
            w.completed_gates.add(LEANCTX_EXECUTE_GATE)
        elif change is not None and change.kind == "blocked":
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
            elif not applied.skipped:
                w.completed_gates.add(LEANCTX_EXECUTE_GATE)
    # 6. agentmemory service (opt-in)
    if view.opt("service") and w.service_plan is None and not ci:
        # agentmemory is not wired in this command, so there is no service plan and the gated
        # service cannot start here: do not keep a fresh opt-in for it (F-P3-1). A blocked plan
        # is already a failed gate (build_wire) and a CI skip below is a reported skip, not a
        # failure, so neither is affected by this mark.
        failed.add("service")
    if view.opt("service") and w.service_plan is not None and not w.service_plan.blocked:
        if ci:
            result["notes"].append("service not started (CI)")
        else:
            res = run_plan_preserving_instructions(c, w.service_plan)
            result["backups"].extend(res.get("backups", []))
            for path in res.get("backups", []):
                result["notes"].append("service file backup: %s" % path)
            if not res["ok"]:
                failed.add("service")
                result["errors"].append("agentmemory service: %s" % res["error"])
            else:
                w.completed_gates.add("service")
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
                w.completed_gates.add("project_files")
        if w.index_plan is not None and not w.index_plan.blocked:
            res = run_plan_preserving_instructions(c, w.index_plan)
            result["notes"].extend(w.index_plan.disclosures)
            if not res["ok"]:
                failed.add("project_files")
                result["errors"].append("graphify index: %s" % res["error"])
            else:
                w.index_ran_ok = True
        if not ci and "project_files" not in failed:
            # r2emx/F-C2-1: record completion for the gated project change
            # step 7 actually reached, so a post-install rewire whose only
            # gated work is project_files (a .gitignore written here, one
            # that was already correct, or a successful index) keeps a
            # fresh root opt-in instead of withdrawing it as if nothing
            # ran. An index that failed at execute stays in `failed` and
            # still withdraws (K301). Never under CI: this is the non-CI
            # branch, and a CI skip is a reported skip, not a completion.
            if "project_files" in w.completed_gates or w.index_ran_ok:
                w.completed_gates.add("project_files")
            else:
                try:
                    fresh = si.plan_gitignore_block(c.project_dir())
                except OSError:
                    fresh = None
                if fresh is not None and fresh.get("action") == "unchanged":
                    w.completed_gates.add("project_files")
    result["failed_opt_ins"] = sorted(failed | w.failed_gates)
    result["errors"] = list(dict.fromkeys(result["errors"]))  # a problem seen at planning and again at apply is one problem
    return result


def cmd_withdraw(c):
    command = c.args.command
    changes = ["withdraw opt-in: " + name for name in c.opt_outs if si.opted_in(name, c.home, c.env)]
    result = {"command": command, "ok": True, "withdrawal_only": True, "consent_changes": changes,
              "notes": ["Withdrawal only updates consent.json; earlier configuration changes are not undone."]}
    if c.args.dry_run:
        return dict(result, dry_run=True), EXIT_OK
    refusal = approve(c, None, result, "withdraw opt-ins")
    if refusal:
        return refusal
    source = "stack.py %s %s" % (command, "--yes" if c.args.yes else "(interactive)")
    withdrawn = opt_out(c, c.opt_outs, source)
    result["opt_ins_withdrawn"] = withdrawn
    result["notes"].append("withdrew opt-in %s: it no longer applies to wire or repair" % ", ".join(withdrawn)
                           if withdrawn else "none of the named opt-ins was granted")
    return result, EXIT_OK


def cmd_wire(c, repair=False):
    if c.opt_outs:
        return cmd_withdraw(c)
    if not c.hosts:
        raise UsageError("no Claude Code or Codex configuration directory found under %s; pass --platform "
                         "claude|codex|both" % c.home)
    require_explicit_tools(c)
    caps = ("wire", "install") if repair else ("wire",)
    view = c.view(caps)
    require_toml(c, toml_reasons(c, view, "repair" if repair else "wire"))
    w = build_wire(c, view, post_install=not repair)
    if not repair and c.args.tools.strip().lower() != "all":
        w.errors.extend("%s is not installed; cannot wire it" % tool
                        for tool, reason in w.skipped.items() if reason == "not installed")
    result = {"command": "repair" if repair else "wire", "ok": True, "hosts": c.hosts, "tools": c.tools,
              "consent_needed": view.needed(), "disclosures": disclosures_for(c), **wire_view_result(c, w)}
    installs = []
    if repair:
        installs = [e for e in install_entries(c, view, "install") if not e["installed"]]
        result["install"] = [public_entry(e) for e in installs]
        result["consent_existing"] = ["consent: %s %s" % (tool, cap) for tool in c.tools for cap in sorted(caps)
                                      if si.granted(tool, cap, c.home, c.env)]
        if any(e["status"] == "planned" for e in installs):
            result["notes"].append("wiring for newly installed tools is planned after installation")
    if c.args.dry_run:
        result["dry_run"] = True
        result["ok"] = not w.errors and not w.drift and not any(e["status"] == "blocked" for e in installs)
        if w.drift:
            result["notes"].append("drifting entries would be left unchanged; re-run with --adopt to overwrite them")
        return result, EXIT_OK if result["ok"] else EXIT_FAIL
    refusal = approve(c, view, result, "repair" if repair else "wire")
    if refusal:
        return refusal
    source = "stack.py %s %s" % (result["command"], "--yes" if c.args.yes else "(interactive)")
    record_consent(c, view, source)
    result["consent_recorded"], result["consent_needed"] = result["consent_needed"], []
    pre = {"installs": []}
    rollback_source = "stack.py %s: the gated change failed" % result["command"]
    try:
        for entry in installs:
            if entry["status"] == "blocked":
                pre["installs"].append({"tool": entry["tool"], "ok": False, "error": entry["blocked"]})
                continue
            res = run_plan_preserving_instructions(c, entry["plan"])
            si.record_install(res, c.ctx)
            pre["installs"].append({"tool": entry["tool"], "ok": res["ok"], "error": res["error"]})
        if installs:
            w = build_wire(c, view, post_install=False)
    except Exception:
        # Repair has not run any gated writes yet; don't retain their new grants.
        forget_failed_opt_ins(c, view, result, si.OPT_INS, rollback_source)
        raise
    try:
        outcome = execute_wire(c, view, w, post_install=not repair)
    except Exception:
        forget_failed_opt_ins(c, view, result, (set(si.OPT_INS) - w.completed_gates) | w.failed_gates,
                               rollback_source)
        raise
    result.update(outcome)
    forget_failed_opt_ins(c, view, result, outcome.get("failed_opt_ins", ()), rollback_source, w)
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


def leanctx_hidden_by_host(c, lean_cfg, lean_cfg_err, codex_config):
    """(found, unknown): host-level settings that still hide LeanCTX's execute, search, fetch or index tools (Context
    Mode is retired), and the config files that could not be read, so what they hide is unknown."""
    found, unknown = [], []
    if lean_cfg_err is not None:
        unknown.append("lean-ctx config.toml: %s" % lean_cfg_err)
    hidden = _overlap_in((lean_cfg or {}).get("disabled_tools"))
    if hidden:
        owned = set(hosts_mod.leanctx_owned_disabled(c.home, c.env))
        receipted = [name for name in hidden if name in owned]
        unreceipted = [name for name in hidden if name not in owned]
        found.append("lean-ctx config.toml disabled_tools hides %s (wire/repair with --opt-in repair_tool_config "
                     "removes receipted names: %s; unreceipted names: %s require manual review: edit lean-ctx "
                     "config.toml disabled_tools)" % (", ".join(hidden), ", ".join(receipted) or "none",
                                                      ", ".join(unreceipted) or "none"))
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
        servers, problem = codex_config
        if problem:
            unknown.append("codex config.toml: %s" % problem)
        else:
            from_servers(servers, "codex", "config.toml")
    return found, unknown


def codex_launch_matches(name, current, wanted, env):
    if "url" in current:
        return False  # the selected tools use stdio, not an HTTP registration
    if hosts_mod.native_connect_entry(name, current):
        return True
    command = current.get("command")
    if not rt.is_launchable(command):
        return False
    if command != wanted["command"]:
        actual, expected = resolve_cmd(command, env), resolve_cmd(wanted["command"], env)
        if not actual or not expected:
            return False
        if os.path.normcase(os.path.realpath(actual)) != os.path.normcase(os.path.realpath(expected)):
            return False
    args = current.get("args", [])
    # Graphify is also registered without an explicit stdio switch.
    return args == wanted["args"] or (name == "graphify" and args == [] and wanted["args"] == ["--transport", "stdio"])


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
        # Validate the whole manifest but require command availability only for selected tools.
        verdict = rt.validate(manifest, require_commands=True, env=c.env, required_tools=tools)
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
    # binaries and versions
    versions = c.versions(tools, manifest or None)
    for tool in tools:
        info = versions[tool]
        if info["ok"]:
            add("tool:%s" % tool, "pass", "%s %s (%s)" % (tool, info["version"], info["path"]))
        else:
            add("tool:%s" % tool, "fail", "%s: %s" % (tool, info["error"]))
    # MCP handshakes
    mcp_tools = [t for t in MCP_TOOLS if t in tools]
    lean_cfg_text, lean_cfg, lean_cfg_err = leanctx_state(c) if "leanctx" in tools else (None, {}, None)
    cm_version = (versions.get("context_mode") or {}).get("version") if "context_mode" in versions else None
    cm_major = major_of(cm_version or recorded_entry(payload, "context_mode").get("version"))
    probes = probe_mcp(c, payload, mcp_tools, cm_major)
    exposed = {}
    for tool in mcp_tools:
        got = probes[tool]
        name = rt.MCP_NAMES[tool]
        if not got["ok"]:
            add("mcp:%s" % name, "fail", "%s MCP handshake failed: %s" % (name, got["error"]))
            continue
        names = list(got["tools"])
        exposed[tool] = names
        server = got["server"]
        add("mcp:%s" % name, "pass", "%s: %d tools%s" % (
            name, len(names), " (%s)" % stack_redact.safe_diagnostic(server) if server else ""), tools=names)
    guarded = list(exposed)  # every selected MCP server whose handshake succeeded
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
            uncertain = "leanctx" in guarded and not probes["leanctx"].get("effective_config", False)
            add("mcp-overlap", "warn" if uncertain else "pass",
                "LeanCTX effective config was unavailable to the probe; overlap is unverified" if uncertain else
                "no overlapping tool names across %s" % ", ".join(rt.MCP_NAMES[t] for t in guarded))
    cfg_path = hosts_mod.codex_config_path(c.home, c.env)
    codex_config = hosts_mod.read_codex_servers(cfg_path)
    codex_servers, codex_problem = codex_config
    codex_unknown = "Codex registrations unknown in %s: %s" % (cfg_path, codex_problem) if codex_problem else ""
    cm_unreadable = []
    cm_state = hosts_mod.context_mode_state(c.home, c.env, codex_config=codex_config, project=c.project_dir(),
                                            unreadable=cm_unreadable)
    # verify only: an unknown state is not registered, so LeanCTX's own execute/search/fetch/index tools are not a
    # failure; retained categories (shell/memory/graph/sessions) still fail. Wire keeps the never-shrink treatment.
    cm_registered = cm_state == "registered"
    if "leanctx" in exposed:
        shell = [t for t in exposed["leanctx"] if "shell" in str(t).lower()]
        effective = probes["leanctx"].get("effective_config", False)
        add("leanctx-no-shell", "fail" if shell else ("pass" if effective else "warn"),
            ("lean-ctx still exposes shell tools (%s): the shell is the plain host shell, so LeanCTX's compressing shell "
             "must stay disabled (run wire/repair with --opt-in repair_tool_config)" % ", ".join(shell)) if shell else
            ("lean-ctx exposes no shell tool" if effective else
             "LeanCTX effective config was unavailable to the probe; shell exposure is unverified"), tools=shell)
        still = stack_probe.leanctx_disabled_tools(exposed["leanctx"], [], exposed.get("agentmemory", []),
                                                   cm_active=cm_registered)
        rest = [t for t in still if t not in shell]
        if rest:
            add("leanctx-disabled-tools", "fail", "lean-ctx still exposes tools that another tool owns (memory, graph, "
                "sessions) or that collide with agentmemory (disabled_tools incomplete): " + ", ".join(rest),
                tools=rest)
        elif cm_state == "unknown":
            where = ", ".join(sorted({str(u.get("path", "")) for u in cm_unreadable if u.get("path")})) or "a host config"
            add("leanctx-disabled-tools", "warn", "Context Mode state is unknown: %s cannot be read, so whether "
                "lean-ctx overlap tools should stay hidden is unverified until the config can be read" % where, tools=[])
        else:
            add("leanctx-disabled-tools", "pass" if effective else "warn",
                "lean-ctx exposes only the tools it owns" if effective else
                "LeanCTX effective config was unavailable to the probe; tool ownership is unverified")
        if still.unknown:
            notes.append("lean-ctx tools not known to be safe (review): " + ", ".join(still.unknown))
        if cm_state == "absent":
            hidden, unknown = leanctx_hidden_by_host(c, lean_cfg, lean_cfg_err, codex_config)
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
            where = ", ".join(sorted({str(u.get("path", "")) for u in cm_unreadable if u.get("path")})) or "a host config"
            # Python 3.11+ advice applies only when a TOML config could not be read for lack of tomllib;
            # a malformed Claude JSON config (or an invalid TOML on 3.11+) needs the file fixed, not an upgrade.
            needs_py311 = (not stack_toml.available()) and any(
                str(u.get("path", "")).endswith(".toml") for u in cm_unreadable) or (
                not cm_unreadable and not stack_toml.available())
            py_note = ", needs Python 3.11+" if needs_py311 else ""
            add("leanctx-hidden-tools", "warn", "cannot tell whether Context Mode is still registered (%s "
                "cannot be read%s), so its overlap tools stay hidden until it can be read" % (where, py_note),
                findings=[], unreadable=cm_unreadable)
        else:
            add("leanctx-hidden-tools", "warn", "Context Mode is still registered; its overlap tools should stay hidden "
                "(retire it to hand them to LeanCTX)", findings=[])
    # duplicate registrations
    claude_json = read_json(hosts_mod.claude_json_path(c.home, c.env)) if "claude" in c.hosts else None
    settings = read_json(hosts_mod.claude_settings_path(c.home, c.env)) if "claude" in c.hosts else None
    project_mcp = read_json(c.project_dir() / ".mcp.json") if "claude" in c.hosts else None
    dups = stack_probe.duplicate_registrations(claude_json, settings, project_mcp,
                                              codex_servers if "codex" in c.hosts else {})
    duplicate_unknown = codex_unknown if "codex" in c.hosts else ""
    if not c.hosts:
        add("duplicates", "skip", "no host selected")
    elif not dups:
        add("duplicates", "warn" if duplicate_unknown else "pass", duplicate_unknown or "no duplicate registrations")
    else:
        text = "; ".join("%s:%s on %s (%s)" % (d["kind"], d["tool"], d["host"], ", ".join(d["names"])) for d in dups)
        hard = any(d["kind"] in ("alias", "plugin") for d in dups)
        add("duplicates", "fail" if hard else "warn", text + ("; " + duplicate_unknown if duplicate_unknown else ""),
            findings=dups)
    # Claude
    if "claude" in c.hosts:
        servers = (claude_json or {}).get("mcpServers") if isinstance((claude_json or {}).get("mcpServers"), dict) else {}
        want = rt.mcp_entries(payload, host="claude", cm_major=cm_major)
        missing = [rt.MCP_NAMES[t] for t in mcp_tools if rt.MCP_NAMES[t] not in servers]
        differ = [rt.MCP_NAMES[t] for t in mcp_tools if rt.MCP_NAMES[t] in servers and
                  (hosts_mod.claude_stdio_conflict(servers[rt.MCP_NAMES[t]]) or
                   (not hosts_mod.native_connect_entry(rt.MCP_NAMES[t], servers[rt.MCP_NAMES[t]]) and
                    hosts_mod._view(servers[rt.MCP_NAMES[t]], ("command", "args", "env")) !=
                    hosts_mod._view(want[rt.MCP_NAMES[t]], ("command", "args", "env"))))]
        if missing:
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
        if codex_unknown:
            add("codex-mcp", "warn", codex_unknown)
        else:
            wanted = [rt.MCP_NAMES[t] for t in mcp_tools]
            missing = [name for name in wanted if not isinstance(codex_servers.get(name), dict)]
            disabled = [name for name in wanted if _dict(codex_servers.get(name)).get("enabled") is False]
            projected = rt.mcp_entries(payload, host="codex", cm_major=cm_major)
            mismatched = [name for name in wanted if name not in missing and name not in disabled and
                          not codex_launch_matches(name, codex_servers[name], projected[name], c.env)]
            problems = [label + ": " + ", ".join(names) for label, names in
                        (("missing", missing), ("disabled", disabled), ("launch differs from manifest", mismatched)) if names]
            add("codex-mcp", "fail" if problems else "pass", "%s: %s" % (cfg_path, "; ".join(problems))
                if problems else "all selected MCP servers are registered and enabled in %s" % cfg_path,
                missing=missing, disabled=disabled, mismatched=mismatched)
        hooks = read_json(hosts_mod.codex_hooks_path(c.home, c.env))
        events = _hook_events(hooks or {})
        bad = _find_hooks(events, hosts_mod.CODEX_REMOVE)
        add("codex-leanctx-hooks", "fail" if bad else "pass",
            "lean-ctx Codex hooks present: " + "; ".join(bad) if bad else "no lean-ctx Codex hooks")
        notes.append("Codex trusts hooks by content hash and this check cannot see trust state. At Codex's startup "
                     "\"Hooks need review\" prompt, trust all four Optimax hooks (the SessionStart hook, the PreToolUse "
                     "dispatch guard, the UserPromptSubmit hook and the Stop hook; keys "
                     "optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0, "
                     "optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0 and "
                     "optimax@alo-labs-codex:hooks/hooks.json:stop:0:0, or optimax@<marketplace>:... for another "
                     "marketplace), and trust ~/.codex/hooks.json after any change (/hooks lists them); then start a new "
                     "session, because /hooks can show a hook as Trusted while a running session still refuses it. "
                     "Re-trust them after every Optimax upgrade; until then Optimax does not auto-activate, helper "
                     "dispatches are not checked, and codex exec gives no warning")
    # retired tools (RTK, Context Mode) must not stay wired
    unreadable = []
    findings = hosts_mod.retired_wiring(c.home, c.hosts, c.project_dir(), unreadable=unreadable, env=c.env,
                                       codex_config=codex_config) if c.hosts else []
    user_scope = [f for f in findings if f["scope"] == "user"]
    project_scope = [f for f in findings if f["scope"] == "project"]
    cannot_tell = ("; cannot tell whether Context Mode is also wired where Optimax could not read: " + "; ".join(
        "%s: %s" % (u["path"], u["reason"]) for u in unreadable)) if unreadable else ""
    if user_scope:
        left = [t for t in ("rtk", "context_mode") if any(f["tool"] == t for f in user_scope)]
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
        add("retired-wiring", "pass", "no RTK or Context Mode wiring left on %s" % (", ".join(c.hosts) or "any host"),
            findings=[])
    # agentmemory
    if "agentmemory" in tools:
        base = _dict(_dict(_dict(payload.get("tools")).get("agentmemory")).get("env")).get("AGENTMEMORY_URL")
        if not isinstance(base, str) or not base.strip():
            base = "http://localhost:3111"
        health = stack_probe.agentmemory_health(base, timeout=3, opener=c.ctx.opener)
        shown_base = stack_redact.mask_url(base)
        if health["ok"]:
            add("agentmemory-health", "pass", "agentmemory server healthy at %s (via /agentmemory/%s)" % (
                shown_base, health["endpoint"]), endpoint=health["endpoint"])
        else:
            secrets = sorted(set(stack_redact.url_secrets(base)) - {""}, key=len, reverse=True)

            def scrub(text):
                text = stack_redact.mask_url(text)
                for secret in secrets:
                    text = text.replace(secret, REDACTED)
                return text

            lines = log_tail_lines(c.home / ".agentmemory" / "server.log")
            # Unstructured log lines can contain arbitrary credentials; expose only safe diagnostics.
            tail = " | ".join(stack_redact.mask_log_line(line) for line in lines)[-500:]
            registry = any(marker in line for line in lines for marker in AGENTMEMORY_REGISTRY_MARKERS)
            hint = AGENTMEMORY_WORKER_HINT if registry else None
            add("agentmemory-health", "fail", "agentmemory server not healthy at %s: %s%s%s" % (
                shown_base, scrub(health["error"]), "; server.log tail: " + tail if tail else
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
    if c.args.dry_run or code == EXIT_REFUSED or result.get("withdrawal_only"):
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


def retire_uninstall_hints(c, tool, manifest):
    """How the user can remove a retired tool's binary themselves; Optimax never uninstalls anything."""
    path = c.cli_path(tool, manifest)
    if not path:
        return []
    hints = ["%s binary kept at %s" % (tool, path)]
    low = path.replace("\\", "/").lower()
    if tool == "rtk":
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
        raise UsageError("pass --tools rtk,context_mode (or all): name the retired tools to unwire")
    not_retired = [t for t in c.tools if t not in rt.RETIRED_TOOLS]
    if not_retired:
        raise UsageError("%s %s not retired; `retire` takes only %s" % (
            ", ".join(not_retired), "is" if len(not_retired) == 1 else "are", " and ".join(rt.RETIRED_TOOLS[::-1])))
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
    infos = [ch for ch in effective if ch.kind == "info" and ch.description != "info: " + hosts_mod.RETRUST_NOTE]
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
        gated_items = [item for item in result["items"] if item.get("gate") == "disable_cm_plugin"]
        if (view.opt("disable_cm_plugin") and gated_items
                and any(item["path"] in result["applied"] for item in gated_items)
                and not si.opted_in("disable_cm_plugin", c.home, c.env)):
            si.opt_in(["disable_cm_plugin"], source, c.home, c.env)
    result["ok"] = not result["errors"]
    if result["ok"] and not applied.skipped:
        migrate_as_side_effect(c, result)
    if not result["ok"]:
        result["error"] = "; ".join(result["errors"])
    elif result["applied"]:
        result["next"] = "start a new Claude Code or Codex session for this to take effect; run `stack.py verify`"
    return result, EXIT_OK if result["ok"] else EXIT_FAIL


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
        "active_tools": list(rt.ACTIVE_TOOLS), "retired_tools": list(rt.RETIRED_TOOLS),
        "versions": c.versions(c.tools if c.tools_explicit else list(ALL_TOOLS), manifest or None),
        "installs": installs.get("tools", {}),
    }
    return result, EXIT_OK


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

def show_install_entries(c, entries):
    for entry in entries:
        c.say("  [%s] %s: %s" % (entry["status"], entry["tool"], entry.get("message") or entry.get("blocked") or ""))
        for step in entry.get("steps", []):
            c.say("      $ %s" % (" ".join(step["argv"]) if step.get("argv") else step["desc"]))


def show_plan(c, result):
    """Human plan text for install/wire style results (items, commands, consent, disclosures)."""
    c.say("Plan:")
    show_install_entries(c, result.get("install", result.get("results", [])))
    render_items(c, result.get("items", []))
    if result.get("consent_existing"):
        c.say("Existing consent: " + "; ".join(result["consent_existing"]))
    if any(e["status"] == "planned" for e in result.get("install", [])):
        c.say("Note: wiring for newly installed tools is planned after installation")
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
        for line in (item.get("diff") or "").splitlines():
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
        for warning in m.get("warnings") or []:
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
        for err in wire.get("errors", []):
            c.say("ERROR: " + err)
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
            if result.get("withdrawal_only") and "opt_ins_withdrawn" not in result:
                show_plan(c, result)
            else:
                show_install_entries(c, result.get("install", []))
                if result.get("consent_existing"):
                    c.say("Existing consent: " + "; ".join(result["consent_existing"]))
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
                                            "wire, repair) need --yes when there is no TTY. "
                                            "Wire skips missing tools with --tools all; explicitly named missing tools fail.")

    def common(p, top):
        d = (lambda value: value) if top else (lambda value: argparse.SUPPRESS)
        p.add_argument("--home", default=d(None), help="treat this directory as HOME (tests, containers)")
        p.add_argument("--platform", choices=("claude", "codex", "both"), default=d(None),
                       help="host(s) to act on (default: every host whose config dir exists)")
        p.add_argument("--tools", default=d(None), help="comma list of graphify,agentmemory,leanctx, or all "
                       "(retire takes rtk,context_mode); required for install, update, wire, repair and retire "
                       "except for withdrawal-only --opt-out")
        p.add_argument("--yes", action="store_true", default=d(False), help="consent to the shown plan and record it")
        p.add_argument("--dry-run", action="store_true", default=d(False), help="show the plan only")
        p.add_argument("--accept-license", action="append", default=d([]), metavar="NAME=ID",
                       help="accept a licence (none of the active tools needs one)")
        p.add_argument("--opt-in", action="append", default=d([]), metavar="LIST",
                       help="comma list of: " + ", ".join(si.OPT_INS))
        p.add_argument("--opt-out", action="append", default=d([]), metavar="LIST",
                       help="wire/repair: withdrawal-only (no --tools needed); update consent.json without wiring or "
                            "undoing prior changes; use separately from --opt-in, --accept-license and --adopt")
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
             "retire": "unwire the retired tools (rtk, context_mode) and revoke their consent",
             "migrate": "write the context-stack manifest from a legacy manifest (--dry-run to preview)"}
    limitation = ("Tool installation and update (including repair of missing tools) are macOS and Linux only. "
                  "On Windows, install or update tools using vendor instructions, then run doctor and wire.")
    for name in COMMANDS:
        common(sub.add_parser(name, help=helps[name],
                              description=limitation if name in ("install", "update", "repair") else None), False)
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
