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


def mask_args(args):
    """Server arguments with the value of a secret-looking option hidden: ``--token x`` and ``--api-key=x`` keep the
    option and show <redacted> for the value."""
    out, hide_next = [], False
    for arg in args:
        if hide_next:
            out.append(REDACTED)
            hide_next = False
        elif isinstance(arg, str) and _SECRET_OPTION.match(arg):
            if "=" in arg:
                out.append(arg.split("=", 1)[0] + "=" + REDACTED)
            else:
                out.append(arg)
                hide_next = True
        else:
            out.append(arg)
    return out
