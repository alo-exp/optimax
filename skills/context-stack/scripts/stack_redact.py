"""Hiding secrets in MCP server entries, shared by stack.py and stack_hosts.py (stack.py imports stack_hosts, so the
helpers live here, in a module with no sibling imports). Standard library only."""
from __future__ import annotations

import re

REDACTED = "<redacted>"  # what a secret value shows as in any output; its key or option name stays
SECRET_NAME = r"(?:token|secret|passw(?:or)?d|key|credential|auth)"
_SECRET_OPTION = re.compile(r"^--?[\w.-]*%s[\w.-]*(?:=|$)" % SECRET_NAME, re.I)
# Tables of an MCP entry whose values are all hidden: env values, and HTTP servers' request headers (Claude `headers`,
# Codex `http_headers`), which may carry a token.
VALUE_TABLES = ("env", "headers", "http_headers")


# Options whose value is itself a "NAME: value" header or a "NAME=value" setting (the next argument, or after =).
_PAIR_OPTIONS = ("--header", "--headers", "-H", "--env", "-e")
_SECRET_PAIR = re.compile(r"^(\s*[\w.-]*%s[\w.-]*\s*[:=]\s*).*$" % SECRET_NAME, re.I | re.S)
_SECRET_QUERY = re.compile(r"([?&;][^=&;#\s]*%s[^=&;#\s]*=)[^&;#\s]*" % SECRET_NAME, re.I)


def _mask_pair(value):
    """``Authorization: Bearer x`` or ``API_KEY=x`` with the value hidden when the name looks secret; else unchanged."""
    if not isinstance(value, str):
        return value
    return _SECRET_PAIR.sub(lambda m: m.group(1) + REDACTED, value)


def mask_args(args):
    """Server arguments with secrets hidden: the value of a secret-looking option (``--token x``, ``--api-key=x``), a
    secret-looking header or setting given to ``--header``/``-H``/``-e``/``--env`` (``Authorization: Bearer x``,
    ``API_KEY=x``), and a secret-looking query value in a URL (``?token=x``). Names and options stay."""
    out, hide_next, pair_next = [], False, False
    for arg in args:
        if hide_next:
            out.append(REDACTED)
            hide_next = False
        elif pair_next:
            out.append(_mask_pair(arg))
            pair_next = False
        elif isinstance(arg, str) and arg in _PAIR_OPTIONS:
            out.append(arg)
            pair_next = True
        elif isinstance(arg, str) and arg.split("=", 1)[0] in _PAIR_OPTIONS and "=" in arg:
            option, value = arg.split("=", 1)
            out.append(option + "=" + _mask_pair(value))
        elif isinstance(arg, str) and _SECRET_OPTION.match(arg):
            if "=" in arg:
                out.append(arg.split("=", 1)[0] + "=" + REDACTED)
            else:
                out.append(arg)
                hide_next = True
        elif isinstance(arg, str) and "?" in arg:
            out.append(_SECRET_QUERY.sub(lambda m: m.group(1) + REDACTED, arg))
        else:
            out.append(arg)
    return out
