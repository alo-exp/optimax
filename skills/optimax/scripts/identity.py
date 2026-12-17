"""Resolver helpers that detect the version-control identity this machine is signed in with.

gh_config_dir and gh_accounts read the GitHub CLI's hosts.yml; glab_config_dir and glab_account read the GitLab
CLI's config.yml; git_github_user runs `git config --global github.user` with a scrubbed environment. detect() asks
them in that order and returns the safe ledger ids (normalize() lowercases and checks each one). A small block-YAML
reader handles only the keys these files need. It never returns a token, never runs gh or glab, and never uses the
network.
"""
import os
import re
import stat
import sys
sys.dont_write_bytecode = True

SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_DEVICES = frozenset(("con", "prn", "aux", "nul") + tuple("com%d" % n for n in range(10))
                     + tuple("lpt%d" % n for n in range(10)))  # Windows device names (com0 and lpt0 count)
_RESERVED = frozenset(("auto",))


def normalize(value):
    """A detected id (stripped, lowercased) when it is safe to name a ledger file, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    # Windows opens `<id>-model-perf.csv` as a device only for a dotted id whose part before the first dot is a
    # device name (aux.smith): a bare device word names aux-model-perf.csv, which is not a device, so it is kept.
    if (SAFE_ID.fullmatch(text) is None or text in _RESERVED
            or ("." in text and text.partition(".")[0] in _DEVICES)
            or text.endswith(".") or text.endswith("-model-perf")):
        return None
    return text


def _env_dir(env, *names):
    """First of `names` that holds an absolute path without NUL, else None."""
    for name in names:
        try:
            value = env.get(name)
        except AttributeError:
            return None
        if isinstance(value, str) and value.strip() and "\x00" not in value and os.path.isabs(value.strip()):
            return value.strip()
    return None


def gh_config_dir(env, home, platform=None):
    """The GitHub CLI configuration directory, in the order gh itself uses, or None. Relative values are ignored."""
    platform = sys.platform if platform is None else platform
    explicit = _env_dir(env, "GH_CONFIG_DIR")
    if explicit:
        return explicit
    xdg = _env_dir(env, "XDG_CONFIG_HOME")
    if xdg:
        return os.path.join(xdg, "gh")
    if platform.startswith("win"):
        app_data = _env_dir(env, "APPDATA", "AppData")
        if app_data:
            return os.path.join(app_data, "GitHub CLI")
    if home is None:
        return None
    return os.path.join(str(home), ".config", "gh")


# ---------------------------------------------------------------- a small reader for gh and glab YAML

_FILE_LIMIT = 65536
_KEY_LINE = re.compile(r"(?P<key>.*?):(?:[ ]+(?P<value>.*))?")


def _read_config(path):
    """Return (status, text): "ok", "missing" or "bad" (not a regular file, over 64 KiB, unreadable, not UTF-8).

    A symbolic link is followed (dotfile managers use them); a FIFO is never opened for blocking.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return "missing", ""
    except (OSError, ValueError):
        return "bad", ""
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return "bad", ""
        chunks, total = [], 0
        while total <= _FILE_LIMIT:
            chunk = os.read(descriptor, _FILE_LIMIT + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > _FILE_LIMIT:
            return "bad", ""
        return "ok", b"".join(chunks).decode("utf-8")
    except (OSError, UnicodeError):
        return "bad", ""
    finally:
        os.close(descriptor)


def _scalar(raw):
    """The value of a `key: value` line: unquoted, without a trailing comment; None when empty."""
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    first = raw[0]
    if first in "\"'":
        end = raw.find(first, 1)
        if end == -1:
            raise ValueError("unterminated quote")
        rest = raw[end + 1:].strip()
        if rest and not rest.startswith("#"):
            raise ValueError("text after a quoted value")
        return raw[1:end] or None
    if first in "{[&*!|>":
        raise ValueError("flow collections, anchors, tags and block scalars are not supported")
    cut = raw.find(" #")
    if cut != -1:
        raw = raw[:cut].rstrip()
    return raw or None


_UNREADABLE = object()  # the value of a line _scalar cannot read exactly (a tag, anchor, flow collection, ...)


def _consumed(children, key):
    """The (value, children) entry under `key`, or (None, {}) when absent. ValueError when that entry is unreadable."""
    entry = children.get(key, (None, {}))
    if entry[0] is _UNREADABLE:
        raise ValueError("%s is not readable" % key)
    return entry


def _tree(text):
    """Parse the block-mapping subset gh and glab write into {key: (value, children)}.

    A value this reader cannot read exactly (a tag, an anchor, an alias, a flow collection, a block scalar, a broken
    quote) is stored as _UNREADABLE and does not stop the parse: callers fail only when a key they consume is one.
    Raises ValueError for what breaks the structure: a tab in the indentation. Blank lines, comments and document
    markers are skipped, and so is any line that is not `key: value`. A list item written `- key: value` is not
    skipped: it is read as a key named `- key` (nothing consumes such a key).
    """
    root = {}
    stack = [(-1, root)]
    for line in text.lstrip("\ufeff").splitlines():
        body = line.lstrip(" \t")
        if not body.strip() or body.lstrip().startswith("#") or body.strip() in ("---", "..."):
            continue
        lead = line[:len(line) - len(body)]
        if "\t" in lead:
            raise ValueError("tab in indentation")
        match = _KEY_LINE.fullmatch(body.rstrip())
        if match is None:
            continue
        key = match.group("key").strip()
        if len(key) > 1 and key[0] == key[-1] and key[0] in "\"'":
            key = key[1:-1]
        try:
            value = _scalar(match.group("value") or "")
        except ValueError:
            value = _UNREADABLE
        indent = len(lead)
        while stack[-1][0] >= indent:
            stack.pop()
        children = {}
        stack[-1][1][key] = (value, children)
        stack.append((indent, children))
    return root


def _host_map(tree):
    """{host: {"user": active login or None, "users": [logins under `users:`]}} for hosts at one level.

    Every key at this level is a host, so an unreadable host entry raises ValueError.
    """
    hosts = {}
    for host, (value, children) in tree.items():
        if value is _UNREADABLE:
            raise ValueError("host entry is not readable")
        if value is not None:
            continue
        user = _consumed(children, "user")[0]
        accounts = list(_consumed(children, "users")[1])
        hosts[host] = {"user": user, "users": accounts}
    return hosts


def parse_hosts(text):
    """The accounts of a gh `hosts.yml`: {host: {"user": str|None, "users": [str]}}. Raises ValueError.

    Only `user:` directly under the host is the active login; keys under `users:` are other accounts, so a
    login that is literally called `user` is never misread. Token values are parsed over but never returned.
    An unreadable `user` or `users` value (or host entry) raises; an unreadable value on any other key is skipped.
    """
    return _host_map(_tree(text))


def _pick_host(hosts, wanted, default):
    """The host to read: `wanted` when it has an entry, else `default`, else the only host, else None."""
    if isinstance(wanted, str) and wanted.strip() in hosts:
        return wanted.strip()
    if default in hosts:
        return default
    if len(hosts) == 1:
        return next(iter(hosts))
    return None


def _env_text(env, name):
    try:
        value = env.get(name)
    except AttributeError:
        return None
    return value if isinstance(value, str) and value.strip() else None


def gh_accounts(env, home):
    """(active login|None, [other logins of that host], reason|None) from the GitHub CLI's `hosts.yml`.

    Reads one small file; never runs gh, never touches the network, never returns a token.
    Reasons: `gh_config_unreadable`, `gh_config_unparsed`. A missing file or no `user:` is silent.
    """
    directory = gh_config_dir(env, home)
    if directory is None:
        return None, [], None
    status, text = _read_config(os.path.join(directory, "hosts.yml"))
    if status == "missing":
        return None, [], None
    if status != "ok":
        return None, [], "gh_config_unreadable"
    try:
        hosts = parse_hosts(text)
    except (ValueError, RecursionError):
        return None, [], "gh_config_unparsed"
    host = _pick_host(hosts, _env_text(env, "GH_HOST"), "github.com")
    if host is None:
        return None, [], None
    active = hosts[host]["user"]
    others = [name for name in hosts[host]["users"] if name != active]
    return active, others, None


def glab_config_dir(env, home):
    """The GitLab CLI configuration directory (GLAB_CONFIG_DIR, XDG_CONFIG_HOME/glab-cli, ~/.config/glab-cli)."""
    explicit = _env_dir(env, "GLAB_CONFIG_DIR")
    if explicit:
        return explicit
    xdg = _env_dir(env, "XDG_CONFIG_HOME")
    if xdg:
        return os.path.join(xdg, "glab-cli")
    if home is None:
        return None
    return os.path.join(str(home), ".config", "glab-cli")


def glab_account(env, home):
    """(login|None, reason|None) from the GitLab CLI's `config.yml`: `user:` under `hosts:` and the host.

    The layout (a top-level `hosts:` map whose host entry holds `user:`) is the documented one but is not
    verified against an installed glab in this release; anything else reads as no id. Never returns a token.
    """
    directory = glab_config_dir(env, home)
    if directory is None:
        return None, None
    status, text = _read_config(os.path.join(directory, "config.yml"))
    if status == "missing":
        return None, None
    if status != "ok":
        return None, "glab_config_unreadable"
    try:
        section = _consumed(_tree(text), "hosts")
        hosts = _host_map(section[1]) if section[0] is None else {}
    except (ValueError, RecursionError):
        return None, "glab_config_unparsed"
    host = _pick_host(hosts, _env_text(env, "GITLAB_HOST"), "gitlab.com")
    if host is None:
        return None, None
    return hosts[host]["user"], None


# ---------------------------------------------------------------- git config github.user

_GIT_ARGS = ("config", "--global", "--includes", "--get", "github.user")
_GIT_PASSTHROUGH = ("PATH", "SYSTEMROOT", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL")


def _git_environment(env, home):
    """The child's whole environment: PATH, HOME and the few variables that locate the global git config.

    Nothing else is passed on, so no token or Optimax variable ever reaches the child.
    """
    try:
        path = env.get("PATH")
    except AttributeError:
        path = None
    child = {"HOME": str(home), "USERPROFILE": str(home), "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
             "GIT_CONFIG_NOSYSTEM": "1", "GIT_ASKPASS": "", "GCM_INTERACTIVE": "never"}
    for name in _GIT_PASSTHROUGH:
        try:
            value = env.get(name)
        except AttributeError:
            value = None
        if isinstance(value, str) and value and "\x00" not in value:
            child[name] = value
    if "PATH" not in child:
        child["PATH"] = path if isinstance(path, str) and path else os.defpath
    return child


def git_github_user(env, home, timeout=5.0):
    """(value|None, reason|None) of `git config --global --includes --get github.user`, run from the home directory.

    `--global` on purpose: a repository's own config is untrusted input and could name a teammate. The working
    directory is the home directory, so `includeIf gitdir:` cannot change the answer per project. One short-lived
    process, stdin closed, no prompt, killed with its children at `timeout` (5 seconds by default).
    user.email and user.name are never read.
    Reasons: `no_home`, `git_unavailable`, `git_timeout`, `git_failed` (exit 1 means the key is not set: silent).
    """
    if home is None or not os.path.isdir(str(home)):
        return None, "no_home"
    import subprocess
    options = dict(cwd=str(home), env=_git_environment(env, home), stdin=subprocess.DEVNULL,
                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if os.name != "nt":
        options["start_new_session"] = True  # so a timeout can stop git's helpers too
    try:
        process = subprocess.Popen(["git"] + list(_GIT_ARGS), **options)
    except (OSError, ValueError):
        return None, "git_unavailable"
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(process)
        return None, "git_timeout"
    except (OSError, ValueError):
        _stop(process)
        return None, "git_failed"
    if process.returncode == 1:
        return None, None
    if process.returncode != 0:
        return None, "git_failed"
    try:
        text = output.decode("utf-8").strip()
    except UnicodeError:
        return None, "git_failed"
    return (text[:256] or None), None


def _stop(process):
    """Kill the process (and, on POSIX, its whole session) and reap it; never raises."""
    try:
        if os.name != "nt":
            import signal
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except (OSError, ValueError):
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.communicate(timeout=2)
    except Exception:
        pass


# ---------------------------------------------------------------- detection

def _home_dir(home):
    if home is not None:
        return str(home)
    try:
        from pathlib import Path
        return str(Path.home())
    except (RuntimeError, KeyError, OSError, ImportError):
        return None


def detect(env=None, home=None, allow_git=True, git_timeout=5.0):
    """The ids this machine's own version-control tooling names, in order: {"candidates": [(id, source)], "reasons": []}.

    Order: the GitHub CLI's active login, its other accounts, `git config --global github.user`, the GitLab CLI login.
    Git has 5 seconds by default. On `git_timeout`, detection still lists the available candidates; the resolver
    must not use a lower-ranked source. Ids are lowercased and must be safe ledger names (unsafe ones are skipped
    with `unsafe_detected_id`); the same id from two sources is listed once. `allow_git=False` never starts a process
    (the dispatch guard). Never raises, never uses the network, never reads user.email, user.name or the OS user name.
    """
    env = os.environ if env is None else env
    home = _home_dir(home)
    candidates, reasons = [], []

    def add(value, source):
        if value is None:
            return
        found = normalize(value)
        if found is None:
            reasons.append("unsafe_detected_id")
        elif found not in [name for name, _ in candidates]:
            candidates.append((found, source))

    def note(reason):
        if reason and reason not in reasons:
            reasons.append(reason)

    try:
        active, others, reason = gh_accounts(env, home)
        note(reason)
        for value in [active] + list(others):
            add(value, "gh")
    except Exception:
        note("gh_error")
    if allow_git:
        try:
            value, reason = git_github_user(env, home, git_timeout)
            note(reason)
            add(value, "git_github_user")
        except Exception:
            note("git_error")
    try:
        value, reason = glab_account(env, home)
        note(reason)
        add(value, "glab")
    except Exception:
        note("glab_error")
    unique = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)
    return {"candidates": candidates, "reasons": unique}
