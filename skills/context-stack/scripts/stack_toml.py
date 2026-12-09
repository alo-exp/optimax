"""Minimal, text-preserving editor for Codex ``config.toml`` MCP server tables.

Only ``[mcp_servers.<name>]`` tables (and their ``[mcp_servers.<name>.env]``
sub-tables) can be read, set or removed.  Everything else in the file -- comments,
ordering, whitespace, line endings, unrelated tables -- is left byte-identical:
edits are computed as character-range replacements against a small line scanner,
never by re-serialising the document.

Safety net: the text is parsed with ``tomllib`` before and after every edit, and
the parsed data outside the edited server must be unchanged and the edited server
must equal the expected result.  Anything the scanner cannot rewrite safely
(dotted-key or inline definitions of ``mcp_servers``, array-of-tables, duplicate
tables, an inline/dotted ``env`` that must be modified, unparsable input) raises
:class:`TomlEditError`.  Pure standard library; needs Python 3.11+ (``tomllib``)
and fails closed with a clear message on older interpreters.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None  # type: ignore

TOMLLIB_AVAILABLE = tomllib is not None
ROOT = "mcp_servers"
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


class TomlEditError(Exception):
    """The file cannot be read or edited safely; nothing was changed."""


class TomlUnavailable(TomlEditError):
    """This interpreter has no TOML reader (Python < 3.11), so the file could not be read at all (not: it is invalid)."""


def available() -> bool:
    """True when ``tomllib`` can be used (evaluated on every call so tests can patch ``tomllib``)."""
    return tomllib is not None


# ---------------------------------------------------------------- parsing helpers

def read_utf8(path):
    """Read UTF-8 parser input, accepting an optional leading byte-order mark."""
    return path.read_bytes().decode("utf-8-sig")


def _require_tomllib() -> None:
    if tomllib is None:
        raise TomlUnavailable("reading or editing a config.toml needs Python 3.11+ (tomllib is unavailable on this "
                              "interpreter); refusing to guess")


def loads(text: str) -> Dict[str, Any]:
    _require_tomllib()
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise TomlEditError("config.toml is not valid TOML: {}".format(exc))


def check(text: str) -> Optional[str]:
    """Return the exact parse problem (with line/column) or ``None`` when valid."""
    _require_tomllib()
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return str(exc)
    return None


def list_servers(text: str) -> List[str]:
    servers = loads(text).get(ROOT)
    return list(servers) if isinstance(servers, dict) else []


def get_server(text: str, name: str) -> Optional[Dict[str, Any]]:
    servers = loads(text).get(ROOT)
    value = servers.get(name) if isinstance(servers, dict) else None
    return copy.deepcopy(value) if isinstance(value, dict) else None


# ---------------------------------------------------------------- value rendering

def _quote(value: str) -> str:
    out = ['"']
    for ch in value:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif code < 0x20 or code == 0x7F:
            out.append("\\u{:04x}".format(code))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def render_key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _quote(key)


def render_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise TomlEditError("cannot render non-finite float")
        return repr(value)
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(render_value(item) for item in value) + "]"
    raise TomlEditError("unsupported TOML value type: {}".format(type(value).__name__))


# ---------------------------------------------------------------- line scanner

class _ScanError(Exception):
    pass


class _Entry(object):
    __slots__ = ("kind", "start", "end", "table", "key", "vstart", "vend")

    def __init__(self, kind, start, end, table, key=(), vstart=0, vend=0):
        self.kind = kind          # "header" | "aheader" | "kv"
        self.start = start        # offset of the first character of the line
        self.end = end            # offset just after the (last) line terminator
        self.table = table        # header path, or the table a kv belongs to
        self.key = key            # kv key parts (relative to table)
        self.vstart = vstart
        self.vend = vend


def _skip_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n and text[i] in " \t":
        i += 1
    return i


def _line_end(text: str, i: int) -> int:
    """After optional spaces and a comment, consume the line terminator; return the next line start."""
    n = len(text)
    i = _skip_ws(text, i)
    if i < n and text[i] == "#":
        while i < n and text[i] != "\n":
            i += 1
    if i >= n:
        return n
    if text[i] == "\n":
        return i + 1
    if text[i] == "\r" and text.startswith("\r\n", i):
        return i + 2
    raise _ScanError("unexpected content at offset {}".format(i))


def _skip_string(text: str, i: int) -> int:
    """``text[i]`` is a quote: return the offset after the whole string literal."""
    n = len(text)
    quote = text[i]
    if text.startswith(quote * 3, i):
        j = i + 3
        while j < n:
            if quote == '"' and text[j] == "\\":
                j += 2
                continue
            if text.startswith(quote * 3, j):
                j += 3
                extra = 0
                while extra < 2 and j < n and text[j] == quote:
                    j += 1
                    extra += 1
                return j
            j += 1
        raise _ScanError("unterminated multi-line string")
    j = i + 1
    while j < n:
        ch = text[j]
        if ch == "\n":
            break
        if quote == '"' and ch == "\\":
            j += 2
            continue
        if ch == quote:
            return j + 1
        j += 1
    raise _ScanError("unterminated string")


_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", "e": "\x1b", '"': '"', "\\": "\\"}


def _unescape_basic(body: str) -> str:
    """The characters a TOML basic string spells (``\\n``, ``\\uXXXX`` and ``\\UXXXXXXXX`` included)."""
    out = []  # type: List[str]
    i, n = 0, len(body)
    while i < n:
        ch = body[i]
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        code = body[i + 1]
        width = {"x": 2, "u": 4, "U": 8}.get(code)
        if width is not None and re.fullmatch(r"[0-9A-Fa-f]{%d}" % width, body[i + 2:i + 2 + width] or "-"):
            try:
                out.append(chr(int(body[i + 2:i + 2 + width], 16)))
            except (ValueError, OverflowError):
                out.append(body[i:i + 2 + width])
            i += 2 + width
        elif code in _ESCAPES:
            out.append(_ESCAPES[code])
            i += 2
        else:
            out.append(body[i:i + 2])
            i += 2
    return "".join(out)


def _parse_key(text: str, i: int) -> Tuple[Tuple[str, ...], int]:
    parts = []  # type: List[str]
    n = len(text)
    while True:
        i = _skip_ws(text, i)
        if i >= n:
            raise _ScanError("key expected")
        ch = text[i]
        if ch in "\"'":
            end = _skip_string(text, i)
            raw = text[i:end]
            if ch == '"':
                parts.append(_unescape_basic(raw[1:-1]))
            else:
                parts.append(raw[1:-1])
            i = end
        else:
            m = re.compile(r"[A-Za-z0-9_-]+").match(text, i)
            if not m:
                raise _ScanError("bad key at offset {}".format(i))
            parts.append(m.group(0))
            i = m.end()
        i = _skip_ws(text, i)
        if i < n and text[i] == ".":
            i += 1
            continue
        return tuple(parts), i


def _scan_value(text: str, i: int) -> int:
    """Return the offset just after the value starting at ``i`` (may span lines)."""
    n = len(text)
    if i >= n:
        raise _ScanError("value expected")
    ch = text[i]
    if ch in "\"'":
        return _skip_string(text, i)
    if ch in "[{":
        depth = 0
        j = i
        while j < n:
            c = text[j]
            if c in "\"'":
                j = _skip_string(text, j)
                continue
            if c == "#":
                while j < n and text[j] != "\n":
                    j += 1
                continue
            if c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        raise _ScanError("unterminated array or inline table")
    j = i
    while j < n and text[j] not in "#\r\n":
        j += 1
    while j > i and text[j - 1] in " \t":
        j -= 1
    if j == i:
        raise _ScanError("value expected")
    return j


def _scan(text: str) -> List[_Entry]:
    entries = []  # type: List[_Entry]
    n = len(text)
    i = 0
    table = ()  # type: Tuple[str, ...]
    while i < n:
        start = i
        j = _skip_ws(text, i)
        if j >= n:
            break
        ch = text[j]
        if ch == "\n":
            i = j + 1
            continue
        if ch == "\r" and text.startswith("\r\n", j):
            i = j + 2
            continue
        if ch == "#":
            i = _line_end(text, j)
            continue
        if ch == "[":
            array = text.startswith("[[", j)
            parts, k = _parse_key(text, j + (2 if array else 1))
            closer = "]]" if array else "]"
            if not text.startswith(closer, k):
                raise _ScanError("table header not closed")
            i = _line_end(text, k + len(closer))
            table = parts
            entries.append(_Entry("aheader" if array else "header", start, i, parts))
            continue
        parts, k = _parse_key(text, j)
        k = _skip_ws(text, k)
        if k >= n or text[k] != "=":
            raise _ScanError("'=' expected at offset {}".format(k))
        vstart = _skip_ws(text, k + 1)
        vend = _scan_value(text, vstart)
        i = _line_end(text, vend)
        entries.append(_Entry("kv", start, i, table, parts, vstart, vend))
    return entries


def _entries(text: str) -> List[_Entry]:
    try:
        return _scan(text)
    except _ScanError as exc:
        raise TomlEditError("cannot safely edit config.toml: {}".format(exc))


def _check_editable(entries: List[_Entry]) -> None:
    seen = set()
    for e in entries:
        if e.kind == "aheader" and e.table[:1] == (ROOT,):
            raise TomlEditError("refusing to edit: [[{}]] array of tables".format(".".join(e.table)))
        if e.kind == "aheader":  # a new array element starts afresh: its sub-tables are new tables
            seen = {t for t in seen if t[:len(e.table)] != e.table or len(t) <= len(e.table)}
        if e.kind == "header":
            if e.table in seen:
                raise TomlEditError("refusing to edit: duplicate table [{}]".format(".".join(e.table)))
            seen.add(e.table)
        if e.kind == "kv":
            if e.table == () and e.key[0] == ROOT:
                raise TomlEditError("refusing to edit: '{}' is defined with dotted or inline keys; "
                                    "convert it to [{}.<name>] tables first".format(ROOT, ROOT))
            if e.table == (ROOT,):
                raise TomlEditError("refusing to edit: [{}] defines a server with a dotted key or inline "
                                    "table ({})".format(ROOT, ".".join(e.key)))


# ---------------------------------------------------------------- edit machinery

def _detect_eol(text: str) -> str:
    pos = text.find("\n")
    return "\r\n" if pos > 0 and text[pos - 1] == "\r" else "\n"


class _Edits(object):
    def __init__(self, text: str):
        self.text = text
        self.items = []  # type: List[Tuple[int, int, str]]

    def replace(self, start: int, end: int, new: str) -> None:
        self.items.append((start, end, new))

    def insert_line(self, offset: int, body: str, eol: str) -> None:
        """Insert whole line(s) at ``offset``; supply a line break first when the file lacks one."""
        prefix = eol if offset == len(self.text) and offset > 0 and self.text[-1] != "\n" else ""
        self.items.append((offset, offset, prefix + body))

    def apply(self) -> str:
        out = self.text
        indexed = sorted(enumerate(self.items), key=lambda p: (p[1][0], p[0]), reverse=True)
        for _, (start, end, new) in indexed:
            out = out[:start] + new + out[end:]
        return out


def _find_header(entries: List[_Entry], path: Tuple[str, ...]) -> Optional[_Entry]:
    for e in entries:
        if e.kind == "header" and e.table == path:
            return e
    return None


def _body(entries: List[_Entry], path: Tuple[str, ...]) -> List[_Entry]:
    return [e for e in entries if e.kind == "kv" and e.table == path]


def _insertion_offset(entries: List[_Entry], header: _Entry, path: Tuple[str, ...]) -> int:
    body = _body(entries, path)
    return body[-1].end if body else header.end


def _edit_table(edits: _Edits, entries: List[_Entry], path: Tuple[str, ...], header: _Entry,
                values: Mapping[str, Any], current: Mapping[str, Any], remove: Iterable[str],
                eol: str, text: str) -> None:
    body = _body(entries, path)
    new_lines = []  # type: List[str]
    for key, value in values.items():
        rendered = render_value(value)
        match = [e for e in body if e.key == (key,)]
        dotted = [e for e in body if len(e.key) > 1 and e.key[0] == key]
        if dotted:
            raise TomlEditError("refusing to edit: '{}' is defined with a dotted key in [{}]".format(
                key, ".".join(path)))
        if match:
            if key in current and current[key] == value and type(current[key]) is type(value):
                continue
            edits.replace(match[0].vstart, match[0].vend, rendered)
        else:
            new_lines.append("{} = {}{}".format(render_key(key), rendered, eol))
    for key in remove:
        for e in body:
            if e.key == (key,):
                edits.replace(e.start, e.end, "")
    if new_lines:
        edits.insert_line(_insertion_offset(entries, header, path), "".join(new_lines), eol)


def _block(path: Tuple[str, ...], values: Mapping[str, Any], eol: str) -> str:
    header = "[" + ".".join(render_key(part) for part in path) + "]" + eol
    return header + "".join("{} = {}{}".format(render_key(k), render_value(v), eol) for k, v in values.items())


def _verify(before: Dict[str, Any], after_text: str, name: str, expected: Optional[Dict[str, Any]]) -> None:
    after = loads(after_text)
    a = copy.deepcopy(before)
    b = copy.deepcopy(after)
    for d in (a, b):
        servers = d.get(ROOT)
        if isinstance(servers, dict):
            servers.pop(name, None)
            if not servers:
                d.pop(ROOT, None)
    got = (after.get(ROOT) or {}).get(name) if isinstance(after.get(ROOT), dict) else None
    if a != b or got != expected:
        raise TomlEditError("post-edit validation failed for [{}.{}]; no change was made".format(ROOT, name))


def set_server(text: str, name: str, config: Mapping[str, Any], remove_keys: Iterable[str] = (),
               remove_env_keys: Iterable[str] = ()) -> str:
    """Upsert ``[mcp_servers.<name>]``.

    ``config`` holds scalar/array values plus an optional ``env`` mapping.  Keys already
    in the table but absent from ``config`` are kept, as are other env entries.
    ``remove_keys`` / ``remove_env_keys`` delete named keys.  Returns the new text.
    """
    before = loads(text)
    entries = _entries(text)
    _check_editable(entries)
    eol = _detect_eol(text)
    scalars = {k: v for k, v in config.items() if k != "env"}
    env = config.get("env")
    if env is not None and not isinstance(env, Mapping):
        raise TomlEditError("env must be a mapping")
    remove_keys = [k for k in remove_keys if k != "env"]
    remove_env_keys = list(remove_env_keys)
    main_path = (ROOT, name)
    env_path = (ROOT, name, "env")
    current = ((before.get(ROOT) or {}).get(name)) if isinstance(before.get(ROOT), dict) else None
    current = current if isinstance(current, dict) else {}
    current_env = current.get("env") if isinstance(current.get("env"), dict) else {}
    main = _find_header(entries, main_path)
    env_header = _find_header(entries, env_path)
    edits = _Edits(text)
    tail = ""  # text appended at end of file
    wants_env = bool(env) or bool(remove_env_keys)

    if wants_env and env_header is None:
        inline = [e for e in _body(entries, main_path) if e.key[0] == "env"]
        if inline:
            raise TomlEditError("refusing to edit env of [{}.{}]: it is defined as an inline table or dotted "
                                "keys; convert it to a [{}.{}.env] table first".format(ROOT, name, ROOT, name))

    if main is not None:
        _edit_table(edits, entries, main_path, main, scalars, current, remove_keys, eol, text)
    elif scalars:
        tail += eol + _block(main_path, scalars, eol)
    if env and wants_env:
        if env_header is not None:
            _edit_table(edits, entries, env_path, env_header, dict(env), current_env, remove_env_keys, eol, text)
        elif main is not None:
            at = _insertion_offset(entries, main, main_path)
            edits.insert_line(at, eol + _block(env_path, dict(env), eol), eol)
        else:
            tail += eol + _block(env_path, dict(env), eol)
    elif remove_env_keys and env_header is not None:
        _edit_table(edits, entries, env_path, env_header, {}, current_env, remove_env_keys, eol, text)
    if not scalars and not wants_env and main is None and not remove_keys:
        tail += eol + _block(main_path, {}, eol)
    out = edits.apply()
    if tail:
        if out and out[-1] != "\n":
            out += eol
        out += tail if out else tail[len(eol):]

    expected = copy.deepcopy(current)
    for key, value in scalars.items():
        expected[key] = copy.deepcopy(list(value) if isinstance(value, tuple) else value)
    for key in remove_keys:
        expected.pop(key, None)
    if wants_env:
        merged_env = dict(current_env)
        merged_env.update(env or {})
        for key in remove_env_keys:
            merged_env.pop(key, None)
        if merged_env or "env" in current or env_header is not None:
            expected["env"] = merged_env
    if out == text:
        return text
    try:
        expected = json.loads(json.dumps(expected))
    except TypeError:  # a TOML date/time value in the edited server has no JSON form to compare against
        raise TomlEditError("refusing to edit [{}.{}]: it holds a TOML date or time value".format(ROOT, name))
    _verify(before, out, name, expected)
    return out


def remove_server(text: str, name: str) -> str:
    """Delete ``[mcp_servers.<name>]`` and all of its sub-tables; no-op when absent."""
    before = loads(text)
    entries = _entries(text)
    _check_editable(entries)
    headers = [e for e in entries if e.kind == "header"]
    doomed = [h for h in headers if h.table[:2] == (ROOT, name)]
    if not doomed:
        return text
    spans = []  # type: List[List[int]]
    for h in doomed:
        later = [x.start for x in entries if x.kind in ("header", "aheader") and x.start > h.start]
        limit = min(later) if later else len(text)
        # the table ends with its last key/value line; a comment line right after it (no blank line between)
        # belongs to it, unless that run of comments sits directly above the next table
        pos = max([x.end for x in entries if h.start <= x.start < limit], default=h.end)
        run = pos
        while run < limit and text[run:limit].lstrip(" \t").startswith("#"):
            nl = text.find("\n", run, limit)
            run = limit if nl < 0 else nl + 1
        if not (later and run == limit):
            pos = run
        # blank lines after the table go with it; comments separated from it by a blank line are not its own
        while pos < limit:
            nl = text.find("\n", pos, limit)
            line_end = limit if nl < 0 else nl + 1
            if text[pos:line_end].strip():
                break
            pos = line_end
        spans.append([h.start, pos])
    spans.sort()
    merged = []  # type: List[List[int]]
    for span in spans:
        if merged and span[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], span[1])
        else:
            merged.append(span)
    out = text
    for start, end in reversed(merged):
        if end == len(text):  # drop the single blank separator an appended table brings with it
            eol = _detect_eol(text)
            head = out[:start]
            if head.endswith(eol + eol) or (head == eol):
                start -= len(eol)
        out = out[:start] + out[end:]
    _verify(before, out, name, None)
    return out
