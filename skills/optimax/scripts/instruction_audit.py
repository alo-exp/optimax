"""Bounded, read-only discovery of potential instruction conflicts.

Discovery is not a host instruction loader or an authority determination.
"""
import argparse
import errno
import json
import os
from pathlib import Path
import re
import stat
import sys
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

try:
    from .activation import same_path as _same_path, path_key as _path_key
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from activation import same_path as _same_path, path_key as _path_key

MAX_FILE = 65536
MAX_TOTAL = 524288
MAX_FINDINGS = 100
MAX_ANCESTORS = 64
MAX_SCAN_LINE = 4096  # characters of one line that are pattern-scanned; the rest is reported as a coverage gap
# Every family the helper and Advisor ladders use (ladder.py), as a word, before or after a helper word.
_FAMILIES = r"\b(?:haiku|sonnet|opus|fable|sol|terra|luna|astra)\b"
# Helper words start at a word boundary, and any suffix is bounded: an unbounded stem backtracked quadratically.
_HELPERS = r"\b(?:sub.?agents?|delegat\w{0,20}|helpers?|advisors?)"
PATTERNS = {
    "fixed_helper_model_effort": re.compile(r"(?i)" + _HELPERS + r".{0,100}(model|effort|" + _FAMILIES + r")|(model|effort).{0,100}"
                                            + _HELPERS + r"|" + _FAMILIES + r".{0,100}" + _HELPERS),
    "delegation_advisor_restrictions": re.compile(r"(?i)(no|never|do not|must not|prohibit|restrict|only).{0,80}(\bdelegat\w{0,20}|\bsub.?agents?|\badvisors?)|(\bdelegat\w{0,20}|\bsub.?agents?|\badvisors?).{0,80}(prohibit|restrict|only|must not)"),
    "assessment_storage_performance_policy": re.compile(r"(?i)(assessment|performance|scores?|ledger|csv).{0,80}(must|only|never|prohibit|store|retain|record|disable)|(must|only|never|prohibit).{0,80}(assessment|performance|scores?|ledger|csv)"),
}


def validate_context(context):
    if context is None:
        return {}
    if not isinstance(context, dict) or set(context) - {"cwd", "host_confirmed_loaded", "codex_fallback_names", "codex_max_bytes"}:
        raise ValueError("invalid instruction_context keys or type")
    if "cwd" in context:
        cwd = context["cwd"]
        if not isinstance(cwd, str) or not os.path.isabs(cwd) or not _same_path(Path(cwd).resolve(), Path.cwd().resolve()):
            raise ValueError("instruction_context cwd must match the actual working directory")
    for key in ("host_confirmed_loaded", "codex_fallback_names"):
        if key in context and (not isinstance(context[key], list) or len(context[key]) > 32 or any(not isinstance(x, str) or not x or len(x) > 4096 for x in context[key])):
            raise ValueError("invalid instruction_context " + key)
    for name in context.get("codex_fallback_names", []):
        if name in (".", "..") or Path(name).name != name or "/" in name or "\\" in name or "\x00" in name:
            raise ValueError("fallback names must be file names")
    if "codex_max_bytes" in context and (type(context["codex_max_bytes"]) is not int or not 1 <= context["codex_max_bytes"] <= MAX_TOTAL):
        raise ValueError("invalid codex_max_bytes")
    return context


_SAFE_DIRFD = os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks


class _Disappeared(OSError):
    pass


def _safe_open(path):
    """Open a canonical absolute path without following any path component."""
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if not (_SAFE_DIRFD and nofollow and directory and path.is_absolute() and path.anchor == "/"):
        raise NotImplementedError("safe no-follow directory traversal unavailable")
    dirfd = os.open("/", os.O_RDONLY | directory | nofollow)
    try:
        for part in path.parts[1:-1]:
            try:
                nextfd = os.open(part, os.O_RDONLY | directory | nofollow, dir_fd=dirfd)
            except OSError as error:
                if error.errno != errno.ENOTDIR:
                    raise
                # Linux reports a symlinked directory as ENOTDIR too: only a real symlink is a symlink.
                try:
                    kind = os.stat(part, dir_fd=dirfd, follow_symlinks=False)
                except FileNotFoundError as vanished:
                    raise _Disappeared("candidate directory disappeared before open") from vanished
                except OSError:
                    raise error
                if stat.S_ISLNK(kind.st_mode):
                    raise OSError(errno.ELOOP, "symlink directory component") from error
                raise
            os.close(dirfd)
            dirfd = nextfd
        metadata = os.stat(path.name, dir_fd=dirfd, follow_symlinks=False)
        if stat.S_ISLNK(metadata.st_mode):
            raise OSError(errno.ELOOP, "symlink candidate")
        try:
            return os.open(path.name, os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0), dir_fd=dirfd)
        except FileNotFoundError as error:
            raise _Disappeared("candidate disappeared before open") from error
    finally:
        os.close(dirfd)


def _open_candidate(path):
    """Return (stream, stat) for a regular candidate, or (None, stat) for any other file type, never leaking a descriptor."""
    fd = _safe_open(path)
    try:
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        raise
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        return None, info
    return os.fdopen(fd, "rb"), info


def _resolved(text):
    try:
        return Path(text).expanduser().resolve()
    except (RuntimeError, OSError):
        return None


def _failure_reason(error):
    """Plain words for why a candidate could not be read: never a Python exception name."""
    if isinstance(error, UnicodeError):
        return "the file is not valid UTF-8"
    return error.strerror or "unknown error"


def _codex_ancestors(cwd, gaps):
    for directory in (cwd, *cwd.parents):
        try:
            marker = (directory / ".git").lstat()
        except FileNotFoundError:
            continue
        except OSError:
            gaps.append("Could not inspect Git root marker; using working directory only.")
            return [cwd]
        if stat.S_ISDIR(marker.st_mode) or stat.S_ISREG(marker.st_mode):
            return list(reversed([cwd, *list(cwd.parents)[:len(cwd.relative_to(directory).parts)]]))
    gaps.append("Git project root unknown; Codex local candidates limited to working directory.")
    return [cwd]

def audit_instructions(platform=None, context=None):
    if platform not in (None, "codex", "claude"):
        raise ValueError("invalid platform")
    context = validate_context(context)
    cwd = Path.cwd().resolve()
    try:
        home = Path.home().resolve()
    except (RuntimeError, OSError):
        home = None  # no home directory: global candidates are skipped and reported, never an error
    configured = os.environ.get("CODEX_HOME", "")
    if configured.strip():
        codex_home = _resolved(configured)
    else:  # a symlinked ~/.codex (dotfiles) is followed, as the working directory is
        codex_home = None if home is None else _resolved(str(home / ".codex"))
    platforms = {platform} if platform else {"codex", "claude"}
    gaps = ["Discovered files are current bytes, not proof of instructions loaded in this session; host must review applicability, priority and conversation.",
            "Host instruction inventory, settings, imports and managed instructions may be incomplete; pattern matches are potential conflicts only."]
    if platform is None:
        gaps.append("Host platform was not specified; both conventions are candidates.")
    if "codex" in platforms and ("codex_fallback_names" not in context or "codex_max_bytes" not in context):
        gaps.append("Codex fallback names or instruction size settings are unknown.")
    if "claude" in platforms:
        gaps.append("Claude active files, rules, imports and managed settings are host-dependent and not resolved.")
    ancestors = list(reversed((cwd, *cwd.parents)))
    if len(ancestors) > MAX_ANCESTORS:
        ancestors = ancestors[-MAX_ANCESTORS:]
        gaps.append("Ancestor depth exceeded audit limit.")
    candidates = []
    seen = set()
    def add(path, scope, root):
        # A symlink candidate is refused later; keying it by its target would hide the real file it points to.
        key = (("link", os.path.normcase(os.path.abspath(path))) if os.path.islink(path) else _path_key(path),
               scope.split("_", 1)[0])
        if key not in seen:
            seen.add(key)
            candidates.append((path, scope, root))
    if "codex" in platforms:
        if codex_home is None:
            gaps.append("Codex home directory could not be determined; Codex global candidates were skipped.")
        else:
            for name in ("AGENTS.override.md", "AGENTS.md", *context.get("codex_fallback_names", [])):
                add(codex_home / name, "codex_global", codex_home)
        codex_ancestors = _codex_ancestors(cwd, gaps)
        if len(codex_ancestors) > MAX_ANCESTORS:
            codex_ancestors = codex_ancestors[-MAX_ANCESTORS:]
            gaps.append("Codex project ancestor depth exceeded audit limit.")
        for directory in codex_ancestors:
            for name in ("AGENTS.override.md", "AGENTS.md", *context.get("codex_fallback_names", [])):
                add(directory / name, "codex_ancestor", directory)
    if "claude" in platforms:
        configured = os.environ.get("CLAUDE_CONFIG_DIR", "")
        # Follow a symlinked config directory, as the host does, but not the candidate file itself.
        claude_home = (_resolved(configured) if configured.strip()
                       else None if home is None else _resolved(str(home / ".claude")))
        if claude_home is None:
            if configured.strip():
                gaps.append("Could not resolve configured Claude global candidate: " + str(Path(configured) / "CLAUDE.md"))
            else:
                gaps.append("Home directory could not be determined; the global Claude candidate was skipped.")
        else:
            add(claude_home / "CLAUDE.md", "claude_global", claude_home)
        for directory in ancestors:
            for name in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"):
                add(directory / name, "claude_ancestor", directory)
    results, findings = [], []
    remaining = MAX_TOTAL
    for path, scope, root in candidates:
        record = {"path": str(path), "scope": scope, "read_status": "missing"}
        results.append(record)
        try:
            stream, file_info = _open_candidate(path)
            if stream is None:
                record["read_status"] = "not_regular"
                gaps.append("Skipped non-regular candidate: " + str(path))
                continue
            with stream:
                # For Codex candidates the host's codex_max_bytes (validated up to MAX_TOTAL) is the limit; the other
                # candidates and a Codex file with no host value use MAX_FILE. The total budget bounds every read.
                host_limit = context.get("codex_max_bytes", MAX_FILE) if scope.startswith("codex_") else MAX_FILE
                cap = min(host_limit, remaining)
                host_bound = "codex_max_bytes" in context and scope.startswith("codex_") and cap == host_limit
                data = stream.read(min(cap + 1, remaining))
            remaining -= len(data)
            if cap == 0 or len(data) > cap or file_info.st_size > len(data):
                record["read_status"] = "size_limit"
                if host_bound:
                    gaps.append("Candidate exceeded the codex_max_bytes limit of %d bytes: %s" % (host_limit, path))
                else:
                    gaps.append("Candidate exceeded audit byte limit: " + str(path))
                continue
            # Lines are what grep and editors count: split on \n only (str.splitlines also splits on \x0c, \x85, \u2028).
            lines = data.decode("utf-8", errors="strict").split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            lines = [line[:-1] if line.endswith("\r") else line for line in lines]
            record["read_status"] = "read"
            if any(len(line) > MAX_SCAN_LINE for line in lines):
                gaps.append("Lines longer than %d characters were scanned only to that length: %s" % (MAX_SCAN_LINE, path))
            for number, line in enumerate(lines, 1):
                scanned = line[:MAX_SCAN_LINE]
                for category, pattern in PATTERNS.items():
                    if pattern.search(scanned):
                        if len(findings) < MAX_FINDINGS:
                            findings.append(dict(path=str(path), scope=scope, category=category, line=number, excerpt=line[:240]))
                        elif "Finding limit reached." not in gaps:
                            gaps.append("Finding limit reached.")
        except (FileNotFoundError, _Disappeared):
            pass  # the status stays "missing": the file was never there or went away before it could be read
        except NotImplementedError:
            record["read_status"] = "unreviewed"
            if "Safe no-follow directory traversal unavailable; candidates unreviewed." not in gaps:
                gaps.append("Safe no-follow directory traversal unavailable; candidates unreviewed.")
        except (OSError, UnicodeError) as error:
            if isinstance(error, OSError) and error.errno == errno.ELOOP:
                record["read_status"] = "unsafe_symlink"
                gaps.append("symbolic link refused: " + str(path))
            elif isinstance(error, OSError) and error.errno == errno.ENOTDIR:
                record["read_status"] = "not_directory"
                gaps.append("Could not read candidate " + str(path) + ": a path part is not a directory")
            else:
                record["read_status"] = "error"
                gaps.append("Could not read candidate " + str(path) + ": " + _failure_reason(error))
    return dict(candidates=results, findings=findings, host_confirmed_loaded=list(context.get("host_confirmed_loaded", [])),
                coverage=dict(complete=False, gaps=gaps))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("codex", "claude"))
    parser.add_argument("--instruction-context", help="JSON host assertions and settings claims")
    args = parser.parse_args(argv)
    try:
        context = json.loads(args.instruction_context) if args.instruction_context is not None else None
        print(json.dumps(audit_instructions(args.platform, context), ensure_ascii=True))
    except RecursionError:
        print("error: instruction context is nested too deeply", file=sys.stderr)
        return 1
    except (ValueError, TypeError, OSError) as error:
        print("error: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
