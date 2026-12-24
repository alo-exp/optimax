"""Hiding secrets in MCP server entries, shared by stack.py and stack_hosts.py (stack.py imports stack_hosts, so the
helpers live here, in a module with no sibling imports). Standard library only."""
from __future__ import annotations

import re
from urllib.parse import unquote_plus

REDACTED = "<redacted>"  # what a secret value shows as in any output; its key or option name stays
# A name that looks secret. ``pat`` (personal access token), ``sig``, ``pass``, ``pwd``, ``passphrase`` and
# ``creds`` only count as whole words, so ``--path``, ``--design``, ``--sigint``, ``--passthrough``, ``--compass``
# and ``--patch`` stay readable.
SECRET_NAME = (r"(?:token|secret|passw(?:or)?d|key|credential|auth|cookie|bearer|jwt|signature"
               r"|(?<![a-z0-9])(?:pat|sig|pass(?:phrase)?|pwd|creds)(?![a-z0-9]))")
_SECRET_OPTION = re.compile(r"^--?[\w.-]*%s[\w.-]*(?:=|$)" % SECRET_NAME, re.I)
# Tables of an MCP entry whose values are all hidden: env values, and HTTP servers' request headers (Claude `headers`,
# Codex `http_headers`), which may carry a token.
VALUE_TABLES = ("env", "headers", "http_headers")


# Options whose value is itself a "NAME: value" header or a "NAME=value" setting (the next argument, or after =).
_PAIR_OPTIONS = ("--header", "--headers", "-H", "--env", "-e")
_SECRET_PAIR = re.compile(r"^(\s*[\w.-]*%s[\w.-]*\s*[:=]\s*)(.*)$" % SECRET_NAME, re.I | re.S)
_QUERY_PARAM = re.compile(r"[?&;]([^=?&;#\s]*)=")
# A secret query value stops at a double quote as well as at "&", ";", "#" or whitespace: when this runs
# over a whole diff line, the double quote ends the JSON/TOML string holding the URL, so the rest of a
# compact one-line line (a later key) stays visible. An apostrophe does not stop it: it is legal unencoded
# in a URL query, so stopping there would show the rest of the secret (a TOML literal string keeps its
# old, safe over-redaction instead).
_QUERY_VALUE = re.compile(r"[^&;#\s\"]*")
_SECRET_QUERY_NAME = re.compile(SECRET_NAME, re.I)
# The user info runs to the LAST "@" before the path, query or fragment (as urllib.parse.urlsplit reads it), so an
# unencoded "@" inside a password stays hidden.
_USERINFO = re.compile(r"(://)([^/?#\s]*)@")


def _mask_pair(value, found):
    """``Authorization: Bearer x`` or ``API_KEY=x`` with the value hidden when the name looks secret; else unchanged.
    The hidden text is appended to ``found``."""
    if not isinstance(value, str):
        return value
    match = _SECRET_PAIR.match(value)
    if not match:
        return _mask_url_text(value, found)
    found.append(match.group(2))
    return match.group(1) + REDACTED


def _mask_url_text(text, found):
    """``text`` with the password of a URL's user info (or the whole user info when it has no password) and every
    secret-looking query value hidden; the hidden text is appended to ``found``."""
    def userinfo(match):
        user, colon, password = match.group(2).partition(":")
        if colon:
            found.append(password)
            return match.group(1) + user + ":" + REDACTED + "@"
        found.append(user)
        return match.group(1) + REDACTED + "@"

    if "://" in text:
        text = _USERINFO.sub(userinfo, text)
    if "?" not in text:
        return text
    parts, end = [], 0
    for name in _QUERY_PARAM.finditer(text):
        if name.start() < end or not _SECRET_QUERY_NAME.search(unquote_plus(name.group(1))):
            continue
        value = _QUERY_VALUE.match(text, name.end())
        found.append(value.group())
        parts.extend((text[end:name.end()], REDACTED))
        end = value.end()
    return "".join(parts) + text[end:]


def safe_diagnostic(value):
    """Retain only a fixed diagnostic from untrusted process or server output."""
    return "EADDRINUSE" if "EADDRINUSE" in str(value) else REDACTED

def mask_log_line(value):
    """Compatibility alias for untrusted log text."""
    return safe_diagnostic(value)

def mask_url(value):
    """A server ``url`` with the user-info password and secret-looking query values hidden (host, path and the other
    query values stay); anything that is not a string is returned unchanged."""
    return _mask_url_text(value, []) if isinstance(value, str) else value


def url_secrets(value):
    """The hidden texts of a server ``url`` (what ``mask_url`` replaces), in order; ``[]`` for a non-string."""
    found = []
    if isinstance(value, str):
        _mask_url_text(value, found)
    return found


def split_args(args):
    """``(shown, hidden)``: the server arguments with secrets hidden, and the list of the hidden texts in order. Hidden:
    the value of a secret-looking option (``--token x``, ``--api-key=x``), a secret-looking header or setting given to
    ``--header``/``-H``/``-e``/``--env`` (``Authorization: Bearer x``, ``API_KEY=x``), a secret-looking query value in
    a URL (``?token=x``) and the password in a URL's user info. Names and options stay."""
    out, found, hide_next, pair_next = [], [], False, False
    for arg in args:
        if hide_next:
            found.append(arg)
            out.append(REDACTED)
            hide_next = False
        elif pair_next:
            out.append(_mask_pair(arg, found))
            pair_next = False
        elif isinstance(arg, str) and arg in _PAIR_OPTIONS:
            out.append(arg)
            pair_next = True
        elif isinstance(arg, str) and arg.split("=", 1)[0] in _PAIR_OPTIONS and "=" in arg:
            option, value = arg.split("=", 1)
            out.append(option + "=" + _mask_pair(value, found))
        elif isinstance(arg, str) and _SECRET_OPTION.match(arg):
            if "=" in arg:
                found.append(arg.split("=", 1)[1])
                out.append(arg.split("=", 1)[0] + "=" + REDACTED)
            else:
                out.append(arg)
                hide_next = True
        elif isinstance(arg, str):
            out.append(_mask_url_text(arg, found))
        else:
            out.append(arg)
    return out, found


def mask_args(args):
    """The server arguments with secrets hidden (see ``split_args``)."""
    return split_args(args)[0]
