"""Host-aware helpers so a test never assumes a POSIX host.

Every check reads `is_windows()` when it is called, so tests/test_platform_guards.py can simulate a Windows host by patching it.
"""
import functools
import os
import re
import shlex
import tempfile
from pathlib import Path


def is_windows():
    return os.name == "nt"


def child_is_windows():
    """Whether a product child prints the Windows command form: `sys.platform == "win32"`, as performance.py reads it.

    Never `is_windows()`: the host simulation patches that, but a child it starts still prints its own host's form."""
    import sys
    return sys.platform == "win32"


def child_split(line):
    """The words of a command line a product child printed, parsed in the child's dialect (`child_is_windows()`).

    Unlike `split`, it does not follow a patched `is_windows`."""
    return _split_words(line, child_is_windows())


def quote(text):
    """One path as the printed command text spells it on this host: double quotes on Windows, shlex.quote elsewhere.

    This mirrors the product's printed form; it is not in general a round-tripping builder on Windows (a word holding a
    quote or a trailing backslash is not represented). Use `join` to build a line that `split` undoes."""
    text = str(text)
    return '"' + text + '"' if is_windows() else shlex.quote(text)


def join(words):
    """Join words into one command line that `split` undoes: `split(join(words)) == words` for every word.

    Windows uses `subprocess.list2cmdline` (the stdlib inverse of the C-runtime rules `split` implements); POSIX
    uses `shlex.quote` per word."""
    import subprocess
    words = [str(word) for word in words]
    if is_windows():
        return subprocess.list2cmdline(words)
    return " ".join(shlex.quote(word) for word in words)


def expected_root(root):
    """The guard's platform-aware root word, before shell quoting."""
    import dispatch_guard
    return split(dispatch_guard._quote(str(root), "<project-root>", windows=is_windows()))[0]


def split(line):
    """The words of a printed command line (Windows keeps backslashes, drops the double quotes; `join` is its inverse)."""
    return _split_words(line, is_windows())


def _split_words(line, windows):
    """`split` for the given dialect: shlex rules, or the Windows C-runtime rules when `windows` is true."""
    if not windows:
        return shlex.split(line)
    # Windows C runtime rules: backslashes only escape quotes when immediately
    # before one; an even run toggles quoting, an odd run yields a literal quote.
    words = []
    i = 0
    while i < len(line):
        while i < len(line) and line[i] in " \t":
            i += 1
        if i == len(line):
            break
        word = []
        quoted = False
        while i < len(line) and (quoted or line[i] not in " \t"):
            start = i
            while i < len(line) and line[i] == "\\":
                i += 1
            slashes = i - start
            if i < len(line) and line[i] == '"':
                word.append("\\" * (slashes // 2))
                if slashes % 2:
                    word.append('"')
                else:
                    quoted = not quoted
                i += 1
            else:
                word.append("\\" * slashes)
                if i < len(line) and (quoted or line[i] not in " \t"):
                    word.append(line[i])
                    i += 1
        words.append("".join(word))
    return words


def printed_commands(text):
    """One argv list per printed command in `text`, parsed with `split` (never matched by characters).

    A printed command is a backtick span beginning `python3 ` (the form activation prints); spans that do not
    parse on this host are skipped, as are spans that are not commands at all."""
    commands = []
    for span in re.findall(r"`([^`]+)`", text or ""):
        if not span.startswith("python3 "):
            continue
        try:
            commands.append(split(span))
        except ValueError:
            continue
    return commands


def require_posix_shell(testcase, what="the fake git is a POSIX shell script"):
    """Skip on a host that cannot run an extensionless `#!/bin/sh` file (Windows)."""
    if is_windows():
        testcase.skipTest(what)


def require_symlinks(testcase):
    """Skip when this host cannot create a symbolic link (Windows without the privilege, some file systems)."""
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "target"
        target.write_text("x", encoding="utf-8")
        try:
            os.symlink(str(target), str(Path(directory) / "link"))
        except (OSError, NotImplementedError):
            testcase.skipTest("symlinks unavailable")


def needs_symlinks(function):
    """Decorator: skip the test when this host cannot make a symbolic link."""
    @functools.wraps(function)
    def wrapper(self, *args, **kwargs):
        require_symlinks(self)
        return function(self, *args, **kwargs)
    return wrapper


def needs_posix_shell(function):
    """Decorator: skip the test on a host that cannot run a `#!/bin/sh` file or `bash` (Windows)."""
    @functools.wraps(function)
    def wrapper(self, *args, **kwargs):
        require_posix_shell(self, "the test runs a POSIX shell")
        return function(self, *args, **kwargs)
    return wrapper


def posix_only(reason):
    """Decorator: skip the test on Windows (a name, a permission bit or a quoting rule Windows does not have)."""
    def decorate(function):
        @functools.wraps(function)
        def wrapper(self, *args, **kwargs):
            if is_windows():
                self.skipTest(reason)
            return function(self, *args, **kwargs)
        return wrapper
    return decorate


def respelled_dir(testcase, parent, name="Proj"):
    """Make `parent/name` and return (it, the same directory spelled in another case). Skips where the volume is case-sensitive."""
    real = Path(parent) / name
    real.mkdir(parents=True, exist_ok=True)
    other = Path(parent) / name.swapcase()
    try:
        same = other.exists() and os.path.samefile(str(real), str(other))
    except OSError:
        same = False
    if not same:
        testcase.skipTest("the volume is case-sensitive: %s and %s are different directories" % (name, name.swapcase()))
    return real, other
