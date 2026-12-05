"""Pin table for the context-stack tools Optimax may auto-install.

This is the single source of truth for the exact versions and install argv lists. Pure data plus
small pure helpers: importing has no side effects, and nothing here touches the network, the
filesystem or a subprocess. Argv lists are never run through a shell; `{prefix}` is the only
placeholder and is substituted by `channel_argv`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

ALLOWED_TOOLS = ("graphify", "agentmemory", "leanctx")
PREFIX_PLACEHOLDER = "{prefix}"
DENIED_PROGRAMS = frozenset({"sh", "bash", "zsh", "dash", "fish", "curl", "wget"})
CHANNEL_PROGRAMS = frozenset({"uv", "pipx", "npm", "cargo"})  # the only installers a channel may run
_VERSION_RE = re.compile(r"[0-9]+(\.[0-9]+)*")  # used with fullmatch: no trailing newline

PINS = {
    "graphify": {
        "version": "0.9.126",
        "binaries": ("graphify", "graphify-mcp"),  # graphify-mcp: the MCP launcher the mcp surface records
        "verify": ["graphify", "--help"],
        "channels": [
            {"channel": "uv", "program": "uv",
             "argv": ["uv", "tool", "install", "graphifyy==0.9.126"]},
            {"channel": "pipx", "program": "pipx",
             "argv": ["pipx", "install", "graphifyy==0.9.126"]},
        ],
    },
    "agentmemory": {
        "version": "0.9.34",
        "binaries": ("agentmemory",),
        "verify": ["agentmemory", "--help"],
        "channels": [
            {"channel": "npm", "program": "npm",
             "argv": ["npm", "install", "--prefix", "{prefix}", "@agentmemory/agentmemory@0.9.34"]},
        ],
    },
    "leanctx": {
        "version": "3.12.12",
        "binaries": ("lean-ctx",),
        "verify": ["lean-ctx", "--version"],
        "channels": [
            {"channel": "npm-bin", "program": "npm",
             "argv": ["npm", "install", "--prefix", "{prefix}", "lean-ctx-bin@3.12.12"]},
            {"channel": "cargo", "program": "cargo",
             "argv": ["cargo", "install", "--locked", "--root", "{prefix}", "lean-ctx",
                      "--version", "3.12.12"]},
        ],
    },
}


def pins_hash():
    """SHA-256 of the canonical JSON of PINS, so consent can bind to the exact table."""
    canonical = json.dumps(PINS, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def channel_argv(tool, channel, prefix):
    """Return a fresh argv list for one tool channel with `{prefix}` substituted."""
    if tool not in ALLOWED_TOOLS or tool not in PINS:
        raise ValueError("tool not allowed: %r" % (tool,))
    if not isinstance(prefix, str) or not prefix or not os.path.isabs(prefix):
        raise ValueError("prefix must be an absolute path: %r" % (prefix,))
    for entry in PINS[tool]["channels"]:
        if entry["channel"] == channel:
            return [part.replace(PREFIX_PLACEHOLDER, prefix) for part in entry["argv"]]
    raise ValueError("unknown channel %r for tool %r" % (channel, tool))


def validate():
    """Raise ValueError if the pin table breaks the install rules."""
    extra = set(PINS) - set(ALLOWED_TOOLS)
    if extra:
        raise ValueError("tool outside allowlist: %r" % (sorted(extra),))
    if set(PINS) != set(ALLOWED_TOOLS):
        raise ValueError("PINS must cover every allowed tool")
    for tool in ALLOWED_TOOLS:
        entry = PINS[tool]
        version = entry.get("version")
        if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
            raise ValueError("version not exact digits and dots for %r" % (tool,))
        _check_argv(tool, "verify", entry["verify"])
        if entry["verify"][0] not in entry["binaries"]:
            raise ValueError("verify must run the tool's own binary: %s" % tool)
        for channel in entry["channels"]:
            label = "channel " + channel["channel"]
            argv = channel["argv"]
            _check_argv(tool, label, argv)
            if channel.get("program") not in CHANNEL_PROGRAMS or os.path.basename(argv[0]) != channel["program"]:
                raise ValueError("channel program must be one of %s and match argv[0]: %s %s"
                                 % (sorted(CHANNEL_PROGRAMS), tool, label))
            if not any(_pins_version(part, version) for part in argv[1:]):
                raise ValueError("channel argv does not carry the pinned version %s: %s %s" % (version, tool, label))


def _pins_version(part, version):
    """True when one argv part names exactly `version`: the bare version, or a pkg@version / pkg==version spec."""
    return part == version or part.endswith("@" + version) or part.endswith("==" + version)


def _check_argv(tool, label, argv):
    where = "%s %s" % (tool, label)
    if not argv or not all(isinstance(part, str) for part in argv):
        raise ValueError("argv must be a non-empty list of strings: %s" % where)
    if os.path.basename(argv[0]) in DENIED_PROGRAMS:
        raise ValueError("shell or fetch program refused: %s" % where)
    for part in argv:
        if "latest" in part.lower():
            raise ValueError("latest is never allowed: %s" % where)
        bare = part.replace(PREFIX_PLACEHOLDER, "")
        if "{" in bare or "}" in bare:
            raise ValueError("unknown placeholder: %s" % where)
