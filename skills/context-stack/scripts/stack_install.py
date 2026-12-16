"""Consent store, built-in install plans, service and project helpers for the context stack (three active tools; RTK and Context Mode installers remain in the built-in table but
``stack.py`` no longer uses them).

Pure stdlib, Python >= 3.9. Nothing here talks to the network or the real HOME unless the caller
passes the default Context: runners, fetchers, spawners and clocks are all injectable. Plans are
data (argv lists); `run_plan` is the only executor and it refuses to run without consent.
"""
from __future__ import annotations

import contextlib
import copy
import datetime
import errno
import functools
import hashlib
import inspect
import io
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import warnings
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

try:  # works as a package member and as a top-level script module
    from . import stack_probe, stack_redact
    from . import stack_runtime as rt
    from . import stack_toml
except ImportError:  # pragma: no cover - exercised when scripts/ is on sys.path
    import stack_probe
    import stack_redact
    import stack_runtime as rt
    import stack_toml

TOOLS = ("graphify", "agentmemory", "context_mode", "leanctx", "rtk")
CAPABILITIES = ("install", "wire")
OPT_INS = ("service", "disable_cm_plugin", "remove_conflicting_hooks", "repair_tool_config", "project_files",
           "telemetry_off", "leanctx_execute_languages")
REQUIRED_LICENSES = {"context-mode": "Elastic-2.0"}
KNOWN_LICENSES = ("context-mode", "rtk")
CONSENT_SCHEMA = 1
CONSENT_LOG_LIMIT = 200

MIN_NODE = {"agentmemory": (20, 0, 0), "context_mode": (24, 15, 0)}
NODE_INDEX_URL = "https://nodejs.org/dist/index.json"
NODE_DIST_URL = "https://nodejs.org/dist/%s/"
RTK_REPO = "https://github.com/rtk-ai/rtk"
RTK_FALLBACK_TAG = "v1.3.0"
AGENTMEMORY_BASE_URL = "http://localhost:3111"
AGENTMEMORY_WORKER_ENV = "AGENTMEMORY_WORKER_BIN_DIR"
SERVICE_LABEL = "com.agentmemory.server"
DENIED_PROGRAMS = frozenset({"curl", "wget", "sh", "bash", "zsh", "dash", "fish"})
FORBIDDEN_LEANCTX_VERBS = frozenset({"init", "setup", "wrap", "onboard"})


class StackInstallError(Exception):
    pass


class ConsentError(StackInstallError):
    pass


# =========================================================================== paths and files

def _home(home=None):
    return Path(home) if home is not None else Path.home()


def stack_home(home=None, env=None):
    """Optimax-private state dir: $OPTIMAX_STACK_HOME or ~/.optimax/stack (one resolver, shared with stack_runtime)."""
    return rt.state_dir(env if env is not None else os.environ, home)


def consent_path(home=None, env=None):
    return stack_home(home, env) / "consent.json"


def utc_now(now=None):
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


atomic_write = _atomic_write = rt.atomic_write


_utc_now = utc_now  # the short names stay for this module's own callers


# =========================================================================== consent store

def _empty_consent():
    return {"schema": CONSENT_SCHEMA, "tools": {}, "opt_ins": {}, "licenses": {}, "log": []}


def load_consent(home=None, env=None):
    """Return the store contents; a missing or corrupt store reads as empty (fail closed)."""
    try:
        data = json.loads(stack_toml.read_utf8(consent_path(home, env)))
    except (OSError, ValueError):
        return _empty_consent()
    if not isinstance(data, dict) or data.get("schema") != CONSENT_SCHEMA:
        return _empty_consent()
    base = _empty_consent()
    for key in ("tools", "opt_ins", "licenses"):
        if isinstance(data.get(key), dict):
            base[key] = data[key]
    # a wrongly shaped nested value reads as "not granted": drop what is not an object where one is expected
    base["tools"] = {tool: {cap: rec for cap, rec in caps.items() if isinstance(rec, dict)}
                     for tool, caps in base["tools"].items() if isinstance(caps, dict)}
    for key in ("opt_ins", "licenses"):
        base[key] = {name: rec for name, rec in base[key].items() if isinstance(rec, dict)}
    if isinstance(data.get("log"), list):
        base["log"] = data["log"]
    return base


def _corrupt_copy_name(path):
    """A ``consent.json.corrupt-<time>`` name that no earlier copy already uses (two in one second must both stay)."""
    stamp = time.strftime("%Y%m%d%H%M%S")
    for attempt in range(1000):
        name = path.with_name("consent.json.corrupt-%s%s" % (stamp, "" if attempt == 0 else "-%d" % attempt))
        if not name.exists():
            return name
    return path.with_name("consent.json.corrupt-%s-%d" % (stamp, os.getpid()))


def _drops_entries(data, loaded):
    """True when ``load_consent`` left out something the file holds (a wrongly shaped entry)."""
    for key in ("tools", "opt_ins", "licenses"):
        if data.get(key, {}) != loaded[key]:
            return True
    return data.get("log", []) != loaded["log"]


try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # not Windows
    msvcrt = None


@contextlib.contextmanager
def _consent_lock(home, env):
    """Exclusive lock for one read-modify-write of the consent store, so a concurrent writer cannot restore what
    another just changed.  On POSIX the state folder itself is locked (no extra file appears in it); on Windows a
    ``consent.json.lock`` file is; a Windows lock failure refuses the update. The POSIX and unsupported-platform
    fallback is unchanged."""
    root = rt.state_write_root(env, home)
    folder = rt.contained_path(consent_path(home, env).parent, root)
    fd = None
    windows_lock = fcntl is None and msvcrt is not None
    lock_name = "consent.json.lock"
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if fcntl is not None:
            fd = os.open(str(folder), os.O_RDONLY)
            fcntl.flock(fd, fcntl.LOCK_EX)
        elif windows_lock:
            lock_name = str(rt.contained_path(folder / lock_name, root))
            fd = os.open(lock_name, os.O_RDWR | os.O_CREAT, 0o600)
            os.lseek(fd, 0, os.SEEK_SET)
            for attempt in range(10):
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    # The CRT reports a byte-range lock conflict as EACCES.
                    if exc.errno != errno.EACCES or attempt == 9:
                        raise
                    time.sleep(0.1)
    except OSError as exc:
        if fd is not None:
            os.close(fd)
        if windows_lock:
            raise ConsentError("cannot lock %s: %s; consent was not changed" % (lock_name, exc)) from exc
        fd = None
    try:
        yield
    finally:
        if fd is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:  # pragma: no cover - Windows only
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            os.close(fd)


def _locked_update(function):
    """Run a consent-store update (load, change, save) under :func:`_consent_lock`."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        with _consent_lock(bound.arguments.get("home"), bound.arguments.get("env")):
            return function(*args, **kwargs)
    return wrapper


def _load_for_update(home, env):
    path = consent_path(home, env)
    root = rt.state_write_root(env, home)
    rt.contained_path(path, root)
    if path.exists():
        try:
            data = json.loads(stack_toml.read_utf8(path))
            if isinstance(data, dict) and data.get("schema") == CONSENT_SCHEMA:
                loaded = load_consent(home, env)
                if _drops_entries(data, loaded):  # the save below would silently lose them: keep a copy first
                    try:
                        _atomic_write(_corrupt_copy_name(path), path.read_bytes(), root=root, follow_leaf=False)
                    except OSError:
                        pass
                return loaded
        except (OSError, ValueError):
            pass
        try:
            rt.replace_contained(path, _corrupt_copy_name(path), root=root)
        except OSError:
            pass
    return _empty_consent()


def _save(data, home, env):
    data["log"] = data["log"][-CONSENT_LOG_LIMIT:]
    _atomic_write(consent_path(home, env), json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                  root=rt.state_write_root(env, home), private_dir=True)
    rt.prune_backups(env, home)  # every consented change passes here, so old backups never pile up


def _expand_tools(tools):
    if tools == "all" or tools == ["all"] or tools == ("all",):
        return list(TOOLS)
    names = [tools] if isinstance(tools, str) else list(tools)
    for name in names:
        if name not in TOOLS:
            raise ConsentError("unknown tool %r (expected one of %s)" % (name, ", ".join(TOOLS)))
    return names


def _check_caps(caps):
    names = [caps] if isinstance(caps, str) else list(caps)
    for cap in names:
        if cap not in CAPABILITIES:
            raise ConsentError("unknown capability %r (expected one of %s)" % (cap, ", ".join(CAPABILITIES)))
    return names


def _record(data, bucket, key, decision, source, action, now):
    stamp = _utc_now(now)
    bucket[key] = {"decision": decision, "at": stamp, "source": source}
    data["log"].append({"at": stamp, "action": action, "target": key, "source": source})


@_locked_update
def grant(tools, caps, source, home=None, env=None, now=None):
    """Record `install`/`wire` consent for tools (list or "all"). Returns the stored tool records."""
    names, cap_names = _expand_tools(tools), _check_caps(caps)
    data = _load_for_update(home, env)
    for tool in names:
        per_tool = data["tools"].setdefault(tool, {})
        for cap in cap_names:
            _record(data, per_tool, cap, "granted", source, "grant", now)
            data["log"][-1]["target"] = "%s:%s" % (tool, cap)
    _save(data, home, env)
    return {tool: copy.deepcopy(data["tools"][tool]) for tool in names}


@_locked_update
def revoke(tools, caps, source, home=None, env=None, now=None):
    names, cap_names = _expand_tools(tools), _check_caps(caps)
    data = _load_for_update(home, env)
    for tool in names:
        per_tool = data["tools"].setdefault(tool, {})
        for cap in cap_names:
            _record(data, per_tool, cap, "revoked", source, "revoke", now)
            data["log"][-1]["target"] = "%s:%s" % (tool, cap)
    _save(data, home, env)


def granted(tool, cap, home=None, env=None):
    record = load_consent(home, env)["tools"].get(tool, {}).get(cap)
    return isinstance(record, dict) and record.get("decision") == "granted"


@_locked_update
def opt_in(names, source, home=None, env=None, now=None):
    items = [names] if isinstance(names, str) else list(names)
    for name in items:
        if name not in OPT_INS:
            raise ConsentError("unknown opt-in %r (expected one of %s)" % (name, ", ".join(OPT_INS)))
    data = _load_for_update(home, env)
    for name in items:
        _record(data, data["opt_ins"], name, "granted", source, "opt_in", now)
    _save(data, home, env)


def opted_in(name, home=None, env=None):
    record = load_consent(home, env)["opt_ins"].get(name)
    return isinstance(record, dict) and record.get("decision") == "granted"


@_locked_update
def opt_out(names, source, home=None, env=None, now=None):
    """Withdraw stored opt-ins (the log keeps the grant and the withdrawal); returns the names withdrawn."""
    items = [names] if isinstance(names, str) else list(names)
    for name in items:
        if name not in OPT_INS:
            raise ConsentError("unknown opt-in %r (expected one of %s)" % (name, ", ".join(OPT_INS)))
    items = [name for name in items if opted_in(name, home, env)]
    if not items:
        return []
    data = _load_for_update(home, env)
    for name in items:
        _record(data, data["opt_ins"], name, "revoked", source, "opt_out", now)
    _save(data, home, env)
    return items


def project_roots(home=None, env=None):
    """The repository roots the stored ``project_files`` opt-in was given for (empty: it applies nowhere)."""
    record = load_consent(home, env)["opt_ins"].get("project_files")
    roots = record.get("roots") if isinstance(record, dict) and record.get("decision") == "granted" else None
    return [r for r in roots if isinstance(r, str)] if isinstance(roots, list) else []


def _root_listed(root, roots):
    """True when ``root`` is one of ``roots`` by the shared same-path rule (a case-respelled root is the same root)."""
    real = os.path.realpath(str(root))
    return any(rt.same_path(real, item) for item in roots)


def opted_in_for(root, home=None, env=None):
    """True when the ``project_files`` opt-in is granted and was given for the repository at ``root``."""
    return opted_in("project_files", home, env) and _root_listed(root, project_roots(home, env))


@_locked_update
def grant_project_root(root, source, home=None, env=None, now=None):
    """Record the ``project_files`` opt-in (when not yet granted) and add ``root`` to the repositories it covers."""
    real = os.path.realpath(str(root))
    if _root_listed(real, project_roots(home, env)):
        return False
    data = _load_for_update(home, env)
    record = data["opt_ins"].get("project_files")
    if not (isinstance(record, dict) and record.get("decision") == "granted"):
        _record(data, data["opt_ins"], "project_files", "granted", source, "opt_in", now)
        record = data["opt_ins"]["project_files"]
    roots = [r for r in record.get("roots", []) if isinstance(r, str)] if isinstance(record.get("roots"), list) else []
    record["roots"] = sorted(set(roots) | {real})  # the same-path check above already ruled out a respelling of ``real``
    data["log"].append({"at": _utc_now(now), "action": "opt_in_project", "target": real, "source": source})
    _save(data, home, env)
    return True


@_locked_update
def withdraw_project_root(root, source, home=None, env=None, revoke_empty=False):
    """Withdraw just the root granted by the failed command, keeping all other roots."""
    roots = project_roots(home, env)
    if not _root_listed(root, roots):
        return False
    roots = [item for item in roots if not rt.same_path(item, root)]
    data = _load_for_update(home, env)
    data["log"].append({"at": _utc_now(), "action": "opt_out_project", "target": root, "source": source})
    if not roots and revoke_empty:
        _record(data, data["opt_ins"], "project_files", "revoked", source, "opt_out", None)
    else:
        data["opt_ins"]["project_files"]["roots"] = roots
    _save(data, home, env)
    return True


@_locked_update
def accept_license(spec, source, home=None, env=None, now=None):
    """Accept a licence given as `name=ID`, e.g. `context-mode=Elastic-2.0` or `rtk=<note>`."""
    name, sep, value = str(spec).partition("=")
    name, value = name.strip(), value.strip()
    if not sep or name not in KNOWN_LICENSES or not value:
        raise ConsentError("licence must look like name=ID with name in %s" % ", ".join(KNOWN_LICENSES))
    required = REQUIRED_LICENSES.get(name)
    if required and value != required:
        raise ConsentError("%s is licensed %s; accept it as %s=%s" % (name, required, name, required))
    data = _load_for_update(home, env)
    stamp = _utc_now(now)
    data["licenses"][name] = {"license": value, "at": stamp, "source": source}
    data["log"].append({"at": stamp, "action": "accept_license", "target": name, "source": source})
    _save(data, home, env)


def license_accepted(name, home=None, env=None):
    record = load_consent(home, env)["licenses"].get(name)
    if not isinstance(record, dict):
        return False
    required = REQUIRED_LICENSES.get(name)
    return not required or record.get("license") == required


def check_requires(requires, home=None, env=None):
    """Return human-readable list of unmet consent requirements (empty means satisfied)."""
    missing = []
    for tool, caps in sorted((requires.get("tools") or {}).items()):
        for cap in caps:
            if not granted(tool, cap, home, env):
                missing.append("consent: %s %s" % (tool, cap))
    for name in requires.get("opt_ins") or []:
        if not opted_in(name, home, env):
            missing.append("opt-in: %s" % name)
    for spec in requires.get("licenses") or []:
        name = spec.partition("=")[0]
        if not license_accepted(name, home, env):
            missing.append("licence: %s" % spec)
    return missing


# =========================================================================== execution context

def _default_runner(argv, env=None, timeout=None, cwd=None):
    return stack_probe._default_runner(argv, env=env, timeout=timeout, cwd=cwd)


def _default_fetch(url, timeout=60):
    if not url.startswith("https://"):
        raise OSError("refusing non-https URL %s" % url)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


class Context:
    """Everything environment-dependent, injectable for tests."""

    def __init__(self, home=None, env=None, platform=None, machine=None, runner=None, fetch=None,
                 opener=None, spawn=None, sleep=None, clock=None, uid=None, commands=None,
                 actions=None, pid_alive=None):
        self.home = _home(home)
        self.env = dict(env) if env is not None else dict(os.environ)
        raw = platform or sys.platform
        self.platform = "darwin" if raw.startswith("darwin") else "linux" if raw.startswith("linux") else raw
        self.machine = (machine or _machine()).lower()
        self.runner = runner or self._run_in_env
        self.fetch = fetch or _default_fetch
        self.opener = opener
        self.spawn = spawn or self._spawn_in_env
        self.sleep = sleep or time.sleep
        self.clock = clock or time.monotonic
        self.uid = uid if uid is not None else (os.getuid() if hasattr(os, "getuid") else 0)
        self.commands = dict(commands or {})
        self.pid_alive = pid_alive or _pid_alive
        self.actions = dict(ACTIONS)
        self.actions.update(actions or {})

    @property
    def stack_home(self):
        return stack_home(self.home, self.env)

    def _child_env(self, extra=None):
        """This context's environment (never the real process environment) plus ``extra``, as a complete env."""
        merged = dict(self.env)
        merged.update(extra or {})
        return merged

    def _run_in_env(self, argv, env=None, timeout=None, cwd=None):
        return _default_runner(argv, env=self._child_env(env), timeout=timeout, cwd=cwd)

    def _spawn_in_env(self, argv, env, log_path, cwd=None):
        return _default_spawn(argv, self._child_env(env), log_path, root=self.home, cwd=cwd)

    def extra_bin_dirs(self):
        return [self.home / ".cargo" / "bin", self.home / ".local" / "bin",
                self.home / ".local" / "share" / "optimax" / "bin"]

    def which(self, name):
        """Absolute path of an executable on PATH or in the usual user bin dirs; else None."""
        found = rt.find_on_path(name, self.env.get("PATH", ""))
        if found:
            return found
        for directory in self.extra_bin_dirs():
            candidate = directory / name
            if candidate.is_file() and os.access(str(candidate), os.X_OK):
                return str(candidate)
        return None

    def program(self, name):
        """Bind argv[0] to the absolute executable that passed lookup."""
        return self.which(name)

    def node_version(self, program=None):
        exe = program or self.program("node")
        if not exe:
            return None
        rc, out, _ = stack_probe.ask(self.runner, self.env, [exe, "--version"], timeout=10)
        match = re.search(r"v?(\d+)\.(\d+)\.(\d+)", out or "") if rc == 0 else None
        return tuple(int(x) for x in match.groups()) if match else None

    def command_for(self, tool):
        return self.commands.get(tool) or self.which(stack_probe.TOOL_EXECUTABLES[tool]) \
            or stack_probe.TOOL_EXECUTABLES[tool]


def _machine():
    import platform as _platform
    return _platform.machine()


def _windows_pid_alive(pid):
    """Liveness without signalling: os.kill(pid, 0) is TerminateProcess on Windows."""
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.GetExitCodeProcess.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # access denied: it exists
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive(pid):
    if sys.platform == "win32":
        try:
            return _windows_pid_alive(int(pid))
        except (ValueError, OSError, AttributeError):
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:
        return True


def _default_spawn(argv, env, log_path, *, root, cwd=None):
    """Start argv detached; ``env`` is its complete environment (None: this process's own)."""
    log = rt.open_append(log_path, root=root)
    full = dict(os.environ) if env is None else {str(k): str(v) for k, v in env.items()}
    kwargs = {"start_new_session": True} if hasattr(os, "setsid") else {}
    try:
        proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env=full, cwd=cwd, **kwargs)
    finally:
        log.close()
    pid = proc.pid
    with warnings.catch_warnings():  # the server is detached on purpose and is not waited for
        warnings.simplefilter("ignore", ResourceWarning)
        del proc
    return pid


# =========================================================================== plans

@dataclass
class Step:
    kind: str = "command"           # command | action
    argv: list = field(default_factory=list)
    action: str = ""
    params: dict = field(default_factory=dict)
    desc: str = ""
    timeout: int = 900
    group: str = ""                 # steps sharing a group are alternatives, tried by `alt` in order
    alt: str = ""
    path_prepend: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    cwd: str = ""
    ignore_failure: bool = False

    def describe(self):
        if self.desc:
            return self.desc
        return " ".join(shlex.quote(a) for a in self.argv) if self.kind == "command" else self.action


@dataclass
class Plan:
    tool: str
    action: str
    capability: str
    requires: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    disclosures: list = field(default_factory=list)
    resolved: dict = field(default_factory=dict)
    blocked: object = None

    def to_dict(self):
        return {"tool": self.tool, "action": self.action, "capability": self.capability,
                "requires": self.requires, "notes": self.notes, "disclosures": self.disclosures,
                "resolved": self.resolved, "blocked": self.blocked,
                "steps": [{"kind": s.kind, "argv": s.argv, "action": s.action, "params": s.params,
                           "desc": s.describe(), "group": s.group, "alt": s.alt, "timeout": s.timeout,
                           "cwd": s.cwd, "path_prepend": s.path_prepend} for s in self.steps]}


def _cmd(argv, desc="", timeout=900, group="", alt="", **kw):
    return Step(kind="command", argv=list(argv), desc=desc, timeout=timeout, group=group, alt=alt, **kw)


def _act(action, params, desc="", **kw):
    return Step(kind="action", action=action, params=params, desc=desc, **kw)


def _verify(tool, **extra):
    params = {"tool": tool}
    params.update(extra)
    return _act("verify_tool", params, desc="verify %s and record its resolved version" % tool)


def resolve_rtk_tag(runner, env=None, git="git"):
    """Newest strict vX.Y.Z tag of rtk-ai/rtk via `git ls-remote`, or None when unreachable."""
    rc, out, _ = stack_probe.ask(runner, stack_probe._base_env(env), [git, "ls-remote", "--tags", "--refs", RTK_REPO], timeout=30)
    if rc != 0:
        return None
    best = None
    for line in (out or "").splitlines():
        match = re.search(r"refs/tags/(v(\d+)\.(\d+)\.(\d+))\s*$", line)
        if match:
            key = tuple(int(match.group(i)) for i in (2, 3, 4))
            if best is None or key > best[0]:
                best = (key, match.group(1))
    return best[1] if best else None


def _node_key(version):
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def choose_node_release(index, platform, machine, minimum=MIN_NODE["context_mode"]):
    """Newest release of the lowest LTS line >= minimum that has a tarball for this platform (nodejs.org index.json)."""
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(machine.lower())
    if arch is None or platform not in ("linux", "darwin"):
        raise StackInstallError("no Node.js build for %s/%s" % (platform, machine))
    file_key = "linux-%s" % arch if platform == "linux" else "osx-%s-tar" % arch
    os_name = "linux" if platform == "linux" else "darwin"
    candidates = [e for e in index if isinstance(e, dict) and e.get("lts") and
                  isinstance(e.get("version"), str) and _node_key(e["version"]) >= tuple(minimum) and
                  file_key in (e.get("files") or [])]
    if not candidates:
        raise StackInstallError("nodejs.org lists no LTS release >= %s for %s"
                                % (".".join(map(str, minimum)), file_key))
    # lowest qualifying LTS line (Context Mode is tested on it), newest release within that line
    lowest = min(_node_key(e["version"])[0] for e in candidates)
    version = max((e for e in candidates if _node_key(e["version"])[0] == lowest),
                  key=lambda e: _node_key(e["version"]))["version"]
    filename = "node-%s-%s-%s.tar.gz" % (version, os_name, arch)
    base = NODE_DIST_URL % version
    return {"version": version, "filename": filename, "url": base + filename,
            "sums_url": base + "SHASUMS256.txt"}


def _block(plan, reason):
    plan.blocked = reason
    return plan


def _plan_graphify(plan, ctx):
    uv, pipx = ctx.program("uv"), ctx.program("pipx")
    if not (uv or pipx):
        return _block(plan, "graphify needs uv or pipx to install graphifyy[mcp]; install uv first")
    if uv:
        plan.steps.append(_cmd([uv, "tool", "install", "--upgrade", "graphifyy[mcp]"], group="graphify", alt="uv"))
    if pipx:
        plan.steps.append(_cmd([pipx, "upgrade", "graphifyy"], group="graphify", alt="pipx-upgrade"))
        plan.steps.append(_cmd([pipx, "install", "graphifyy[mcp]"], group="graphify", alt="pipx-install"))
    plan.steps.append(_verify("graphify", also=["graphify-mcp"]))
    return plan


def _plan_agentmemory(plan, ctx):
    npm, node = ctx.program("npm"), ctx.program("node")
    if not npm or not node:
        return _block(plan, "agentmemory needs Node >= 20 and npm on PATH")
    version = ctx.node_version(node)
    if version is None or version < MIN_NODE["agentmemory"]:
        return _block(plan, "agentmemory needs Node >= 20 (found %s)" % (".".join(map(str, version)) if version else "none"))
    plan.steps.append(_cmd([npm, "install", "-g", "@agentmemory/agentmemory@latest"]))
    plan.steps.append(_verify("agentmemory"))
    return plan


def _plan_context_mode(plan, ctx):
    plan.requires["licenses"] = ["context-mode=Elastic-2.0"]
    plan.notes.append("Context Mode is licensed Elastic-2.0: accept it with --accept-license context-mode=Elastic-2.0")
    npm, node = ctx.program("npm"), ctx.program("node")
    version = ctx.node_version(node) if node else None
    if npm and version and version >= MIN_NODE["context_mode"]:
        plan.steps.append(_cmd([npm, "install", "-g", "context-mode@latest"]))
        plan.steps.append(_verify("context_mode"))
        return plan
    # default node missing or too old: provision an LTS build privately
    try:
        index = json.loads(ctx.fetch(NODE_INDEX_URL, timeout=30).decode("utf-8"))
        release = choose_node_release(index, ctx.platform, ctx.machine)
    except (OSError, ValueError, StackInstallError) as exc:
        return _block(plan, "Context Mode needs Node >= 24.15 and the default node is %s; "
                      "could not resolve a Node LTS from nodejs.org (%s)"
                      % ("missing" if version is None else "too old", exc))
    root = ctx.home / ".local" / "share" / "optimax"
    node_dir = root / "node" / release["version"]
    wrapper = root / "bin" / "context-mode"
    package_dir = node_dir / "lib" / "node_modules" / "context-mode"
    entry = package_dir / "cli.mjs"  # Context Mode 2.x; write_wrapper re-resolves it from package.json
    plan.resolved["node"] = release["version"]
    plan.notes.append("default node is %s; provisioning Node %s (SHA256-verified) into %s"
                      % (".".join(map(str, version)) if version else "missing", release["version"], node_dir))
    plan.steps.append(_act("provision_node", {"release": release, "dest": str(node_dir)},
                           desc="download Node %s from nodejs.org and verify SHA256" % release["version"]))
    plan.steps.append(_cmd([str(node_dir / "bin" / "npm"), "install", "-g", "context-mode@latest",
                            "--prefix", str(node_dir)], path_prepend=[str(node_dir / "bin")]))
    plan.steps.append(_act("write_wrapper", {"wrapper": str(wrapper), "node": str(node_dir / "bin" / "node"),
                                             "entry": str(entry), "package_dir": str(package_dir)},
                           desc="write context-mode wrapper"))
    plan.steps.append(_verify("context_mode", command=str(wrapper)))
    return plan


def _plan_leanctx(plan, ctx):
    brew, cargo, npm = ctx.program("brew"), ctx.program("cargo"), ctx.program("npm")
    if ctx.platform == "darwin" and brew:
        plan.steps.append(_cmd([brew, "upgrade", "lean-ctx"], group="leanctx", alt="upgrade"))
        plan.steps.append(_cmd([brew, "install", "yvgude/lean-ctx/lean-ctx"], group="leanctx", alt="install"))
    elif cargo:
        plan.steps.append(_cmd([cargo, "install", "--locked", "lean-ctx"], timeout=3600, group="leanctx", alt="cargo"))
    elif npm:
        plan.steps.append(_cmd([npm, "install", "-g", "lean-ctx-bin@latest"], group="leanctx", alt="npm"))
        plan.notes.append("lean-ctx-bin downloads its binary from GitHub releases; this fails where GitHub is blocked")
    else:
        return _block(plan, "lean-ctx needs cargo (rustup) or, on macOS, Homebrew; npm lean-ctx-bin is the last resort")
    if ctx.platform != "darwin" and cargo and npm:
        plan.steps.append(_cmd([npm, "install", "-g", "lean-ctx-bin@latest"], group="leanctx", alt="npm"))
        plan.notes.append("lean-ctx-bin fallback downloads its binary from GitHub releases")
    plan.steps.append(_verify("leanctx"))
    return plan


def _plan_rtk(plan, ctx):
    brew, cargo, git = ctx.program("brew"), ctx.program("cargo"), ctx.program("git")
    if ctx.platform == "darwin" and brew:
        plan.steps.append(_cmd([brew, "upgrade", "rtk"], group="rtk", alt="upgrade"))
        plan.steps.append(_cmd([brew, "tap", "rtk-ai/rtk"], group="rtk", alt="tap"))
        plan.steps.append(_cmd([brew, "install", "rtk"], group="rtk", alt="tap"))
    elif cargo and git:
        tag = resolve_rtk_tag(ctx.runner, git=git)
        if tag is None:
            tag = RTK_FALLBACK_TAG
            plan.notes.append("could not list rtk tags (git ls-remote failed); using built-in fallback %s" % tag)
        plan.resolved["tag"] = tag
        plan.steps.append(_cmd([cargo, "install", "--locked", "--git", RTK_REPO, "--tag", tag, "rtk"],
                               timeout=3600))
        plan.notes.append("the crates.io crate named `rtk` is a different project: install only from rtk-ai/rtk")
    else:
        return _block(plan, "rtk needs Homebrew (macOS) or cargo plus git; the crates.io `rtk` crate is a different project")
    plan.steps.append(_verify("rtk"))
    return plan


_PLANNERS = {"graphify": _plan_graphify, "agentmemory": _plan_agentmemory, "context_mode": _plan_context_mode,
             "leanctx": _plan_leanctx, "rtk": _plan_rtk}


def plan_install(tool, ctx=None, action="install"):
    """Built-in install/update plan for one tool. Always resolves to the latest release."""
    if tool not in TOOLS:
        raise StackInstallError("unknown tool %r" % tool)
    ctx = ctx or Context()
    plan = Plan(tool=tool, action=action, capability="install", requires={"tools": {tool: ["install"]}})
    if ctx.platform not in ("darwin", "linux"):
        return _block(plan, "unsupported platform %s: tool installation and update are macOS and Linux only; "
                      "install the tool using its vendor instructions, then run doctor and wire" % ctx.platform)
    return _PLANNERS[tool](plan, ctx)


def plan_update(tool, ctx=None):
    return plan_install(tool, ctx, action="update")


# =========================================================================== post-install wiring commands

def post_install_plan(tool, platforms=("claude", "codex"), ctx=None, rtk_init=False):
    """Host-tool commands that wire a tool into Claude/Codex. Executed only with `wire` consent.

    lean-ctx and Context Mode have none (stack_hosts writes their config). `rtk init` is optional
    because Optimax writes the RTK hooks itself. lean-ctx init/setup/wrap/onboard never appear here.
    """
    if tool not in TOOLS:
        raise StackInstallError("unknown tool %r" % tool)
    ctx = ctx or Context()
    plan = Plan(tool=tool, action="wire", capability="wire", requires={"tools": {tool: ["wire"]}})
    cmd = ctx.command_for(tool)
    wanted = set(platforms)
    if tool == "graphify":
        if "claude" in wanted:
            plan.steps.append(_cmd([cmd, "install"], desc="install the Graphify skill for Claude Code"))
        if "codex" in wanted:
            plan.steps.append(_cmd([cmd, "install", "--platform", "codex"], desc="install the Graphify skill for Codex"))
    elif tool == "agentmemory":
        if "claude" in wanted:
            plan.steps.append(_cmd([cmd, "connect", "claude-code"], desc="connect agentmemory to Claude Code"))
        if "codex" in wanted:
            plan.steps.append(_cmd([cmd, "connect", "codex", "--with-hooks"], desc="connect agentmemory to Codex"))
    elif tool == "context_mode":
        if "codex" in wanted:
            plan.steps.append(_cmd([cmd, "setup", "--agents", "codex", "--yes", "--no-input"],
                                   desc="context-mode setup for Codex (writes its MCP table and hooks)"))
        plan.notes.append("Claude Code gets a plain MCP entry from stack_hosts; the context-mode Claude plugin stays disabled")
    elif tool == "rtk" and rtk_init:
        if "claude" in wanted:
            plan.steps.append(_cmd([cmd, "init", "-g", "--auto-patch"], desc="rtk init for Claude Code"))
        plan.notes.append("`rtk init -g --codex` is never run: it writes RTK.md and an AGENTS.md reference; "
                          "Optimax writes the Codex `rtk hook codex` group itself")
    else:
        plan.notes.append("no host-tool command: config is written by stack_hosts" +
                          (" (rtk init is optional; pass rtk_init=True)" if tool == "rtk" else ""))
    return plan


# =========================================================================== executing plans

def _refusal(step):
    if step.kind == "action":
        return None
    if not step.argv:
        return "empty command"
    program = os.path.basename(str(step.argv[0])).lower()
    if program.endswith(".exe"):
        program = program[:-4]
    if program in DENIED_PROGRAMS:
        return "refused: %s is never run by the installer (no pipe-to-shell, no downloaders)" % program
    if program == "rtk" and len(step.argv) > 1 and step.argv[1] == "init" and "--codex" in step.argv:
        return "refused: `rtk init --codex` writes RTK.md and an AGENTS.md reference; Optimax never lets it touch AGENTS.md"
    if program in ("lean-ctx", "leanctx") and len(step.argv) > 1:
        verb = str(step.argv[1])
        if verb in FORBIDDEN_LEANCTX_VERBS:
            return "refused: `lean-ctx %s` rewrites host files and is never run" % verb
        if verb == "doctor" and "--fix" in step.argv:
            return "refused: `lean-ctx doctor --fix` rewrites host files and is never run"
    return None


def _hint(rc, text):
    low = (text or "").lower()
    if rc == 124 or "timed out" in low:
        return "timed out: re-run with a longer timeout or check connectivity"
    if "eacces" in low or "permission denied" in low:
        return "permission denied: set a user-writable npm prefix (`npm config set prefix ~/.local`) instead of using sudo"
    if any(word in low for word in ("connect tunnel failed", "could not resolve host", "unable to access",
                                    "403 forbidden", "econnrefused", "enotfound", "getaddrinfo")):
        return "network blocked: the host (github.com, leanctx.com, crates.io, npm...) is unreachable from here"
    return ""


def run_plan(plan, dry_run=True, ctx=None):
    """Execute a plan, or describe it when dry_run. Never runs without the consent it declares.

    Returns {ok, dry_run, tool, action, blocked, missing, runnable, steps, version, path, error, resolved}.
    In dry-run `ok` means "the plan is well-formed and not blocked"; `runnable` also needs consent.
    """
    ctx = ctx or Context()
    missing = check_requires(plan.requires, ctx.home, ctx.env)
    refusals = {i: _refusal(step) for i, step in enumerate(plan.steps) if _refusal(step)}
    runnable = not plan.blocked and not missing and not refusals
    result = {"ok": False, "dry_run": bool(dry_run), "tool": plan.tool, "action": plan.action,
              "blocked": plan.blocked, "missing": missing, "runnable": runnable, "version": None,
              "path": None, "error": None, "resolved": dict(plan.resolved), "notes": list(plan.notes),
              "disclosures": list(plan.disclosures),
              "steps": [{"desc": step.describe(), "argv": list(step.argv), "action": step.action,
                         "status": "refused" if i in refusals else "planned", "rc": None, "stdout": "",
                         "stderr": "", "message": refusals.get(i, ""), "hint": ""}
                        for i, step in enumerate(plan.steps)]}
    if dry_run:
        result["ok"] = not plan.blocked and not refusals
        return result
    if not runnable:
        for entry in result["steps"]:
            if entry["status"] == "planned":
                entry["status"] = "skipped"
        result["error"] = (plan.blocked or (refusals and next(iter(refusals.values()))) or
                           "missing consent: " + "; ".join(missing))
        return result

    # Service manager commands validate the newly written definition. Keep its pre-image until the plan succeeds.
    if plan.action == "service" and plan.steps and plan.steps[0].action == "write_file":
        return _run_service_file_plan(plan, ctx, result)
    return _run_steps(plan, ctx, result)


def _run_steps(plan, ctx, result):
    def run_one(index):
        step, entry = plan.steps[index], result["steps"][index]
        if step.kind == "action":
            handler = ctx.actions.get(step.action)
            if handler is None:
                outcome = {"ok": False, "message": "unknown action %s" % step.action}
            else:
                try:
                    outcome = handler(step.params, ctx)
                except Exception as exc:  # an action must never take the executor down
                    outcome = {"ok": False, "message": "%s: %s" % (type(exc).__name__, exc)}
            entry["status"] = "ok" if outcome.get("ok") else "failed"
            entry["message"] = outcome.get("message", "")
            if outcome.get("ok") and outcome.get("version"):
                result["version"], result["path"] = outcome["version"], outcome.get("path")
            return bool(outcome.get("ok")) or step.ignore_failure
        path = ctx.env.get("PATH", os.environ.get("PATH", ""))
        env = dict(step.env)
        if step.path_prepend:
            path = os.pathsep.join(list(step.path_prepend) + [path]) if path else os.pathsep.join(step.path_prepend)
        env["PATH"] = path
        rc, out, err = ctx.runner(step.argv, env=env, timeout=step.timeout, cwd=step.cwd or None)
        entry.update(rc=rc, stdout=stack_redact.safe_diagnostic(out) if out else "",
                     stderr=stack_redact.safe_diagnostic(err) if err else "")
        if rc == 0:
            entry["status"] = "ok"
            return True
        entry["status"] = "failed"
        entry["hint"] = _hint(rc, err or out)
        return step.ignore_failure

    failed = False
    index, total = 0, len(plan.steps)
    while index < total and not failed:
        step = plan.steps[index]
        if not step.group:
            if not run_one(index):
                failed = True
            index += 1
            continue
        end = index
        while end < total and plan.steps[end].group == step.group:
            end += 1
        alts = []
        for position in range(index, end):
            if plan.steps[position].alt not in alts:
                alts.append(plan.steps[position].alt)
        group_ok = False
        for alt in alts:
            members = [p for p in range(index, end) if plan.steps[p].alt == alt]
            if group_ok:
                for p in members:
                    result["steps"][p]["status"] = "skipped"
                continue
            alt_ok = True
            for p in members:
                if not alt_ok:
                    result["steps"][p]["status"] = "skipped"
                elif not run_one(p):
                    alt_ok = False
            group_ok = alt_ok
        if not group_ok:
            failed = True
        index = end
    for entry in result["steps"]:
        if entry["status"] == "planned":
            entry["status"] = "skipped"
    result["ok"] = not failed
    if failed:
        bad = [e for e in result["steps"] if e["status"] == "failed"]
        last = bad[-1] if bad else {}
        result["error"] = "step failed: %s%s" % (last.get("desc", "?"), " (%s)" % last["hint"] if last.get("hint") else "")
    return result


def _run_service_file_plan(plan, ctx, result):
    params = plan.steps[0].params
    path = Path(params["path"])
    before = backup = mode = None
    try:
        rt.contained_path(path, ctx.home)
        if ctx.platform == "darwin":
            plistlib.loads(params["content"].encode("utf-8"))
        try:
            with path.open("rb") as stream:
                before = stream.read()
                mode = os.fstat(stream.fileno()).st_mode & 0o777
        except FileNotFoundError:
            pass
        if before is not None and before != params["content"].encode("utf-8"):
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = rt.backups_dir(ctx.env, ctx.home) / stamp / path.name
            _atomic_write(backup, before, root=rt.state_write_root(ctx.env, ctx.home), private_dir=True)
            result["backups"] = [str(backup)]
            rt.prune_backups(ctx.env, ctx.home)
    except Exception as exc:
        message = "could not validate or back up service file %s: %s" % (path, exc)
        result["steps"][0].update(status="failed", message=message)
        for step in result["steps"][1:]:
            step["status"] = "skipped"
        result["error"] = message
        return result

    try:
        return _run_steps(plan, ctx, result)
    except Exception as exc:
        result["ok"] = False
        result["error"] = "service plan failed: %s" % exc
        return result
    finally:
        if not result["ok"] and result["steps"][0]["status"] == "ok":
            try:
                if backup:
                    _atomic_write(path, before, root=ctx.home, mode=mode)
                elif before is None:
                    rt.contained_path(path, ctx.home, follow_leaf=False).unlink()
                # else: the write was a no-op (identical content); the file is already the pre-image,
                # but the bootout/reload steps may have unloaded the job, so registration is recovered.
                _recover_service_registration(plan, ctx, result, restore=before is not None)
            except Exception as exc:
                result["error"] += "; could not recover service file %s or its registration: %s" % (path, exc)


def _recover_service_registration(plan, ctx, result, restore):
    def run(step):
        return ctx.runner(step.argv, env=None, timeout=step.timeout, cwd=step.cwd or None)[0] == 0

    if ctx.platform == "darwin":
        bootout, bootstrap, load = plan.steps[1:4]
        run(bootout)
        if restore and not (run(bootstrap) or run(load)):
            raise StackInstallError("launchd could not load the restored plist")
    else:
        reload, enable, restart = plan.steps[1:4]
        if not run(reload):
            raise StackInstallError("systemd could not reload the service definitions")
        # A reload alone does not replace a running process; only restart if activation was attempted.
        if result["steps"][2]["status"] != "skipped":
            if restore:
                ok = run(restart)
            else:
                ok = ctx.runner(enable.argv[:2] + ["disable", "--now", enable.argv[-1]], env=None,
                                timeout=enable.timeout)[0] == 0
            if not ok:
                raise StackInstallError("systemd could not recover the service registration")


# =========================================================================== actions

def verify_tool(params, ctx):
    """Confirm a tool is installed and resolve its version (rtk must be rtk-ai/rtk)."""
    tool = params["tool"]
    command = params.get("command") or ctx.commands.get(tool) or ctx.which(stack_probe.TOOL_EXECUTABLES[tool])
    if not command:
        return {"ok": False, "message": "%s not found after install (PATH or ~/.cargo/bin, ~/.local/bin)"
                % stack_probe.TOOL_EXECUTABLES[tool]}
    for companion in params.get("also") or []:
        if not ctx.which(companion):
            return {"ok": False, "message": "%s installed but its companion `%s` is missing" % (tool, companion)}
    if tool == "rtk":
        identity = stack_probe.rtk_identity(command, runner=ctx.runner)
        if not identity["ok"]:
            return {"ok": False, "message": "binary at %s is not rtk-ai/rtk: %s" % (command, identity["error"])}
        return {"ok": True, "message": "rtk-ai/rtk %s" % identity["version"], "version": identity["version"], "path": command}
    info = stack_probe.tool_versions(commands={tool: command}, env=ctx.env, runner=ctx.runner, tools=[tool])[tool]
    if not info["ok"]:
        return {"ok": False, "message": "%s at %s: %s" % (tool, command, info["error"])}
    return {"ok": True, "message": "%s %s" % (tool, info["version"]), "version": info["version"], "path": command}


def _safe_members(tar, top):
    members = tar.getmembers()
    for member in members:
        parts = Path(member.name).parts
        if member.name.startswith("/") or ".." in parts or not parts or parts[0] != top:
            raise StackInstallError("unsafe path in archive: %s" % member.name)
        if member.isdev() or member.isfifo():
            raise StackInstallError("special file in archive: %s" % member.name)
        if member.issym() or member.islnk():
            base = "" if member.islnk() else os.path.dirname(member.name)
            target = os.path.normpath(os.path.join(base, member.linkname))
            if os.path.isabs(member.linkname) or target.startswith("..") or Path(target).parts[:1] != (top,):
                raise StackInstallError("link escapes archive: %s -> %s" % (member.name, member.linkname))
    return members


def provision_node(params, ctx):
    """Download a Node tarball, verify its SHA256 against SHASUMS256.txt, extract into dest."""
    release = params["release"]
    try:
        dest = rt.contained_path(params["dest"], ctx.home)
    except OSError as exc:
        return {"ok": False, "message": str(exc)}
    if (dest / "bin" / "node").exists():
        return {"ok": True, "message": "Node %s already provisioned at %s" % (release["version"], dest)}
    try:
        sums = ctx.fetch(release["sums_url"], timeout=60).decode("utf-8", "replace")
        expected = None
        for line in sums.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1].lstrip("*") == release["filename"]:
                expected = fields[0].lower()
        if not expected or not re.fullmatch(r"[0-9a-f]{64}", expected):
            return {"ok": False, "message": "SHA256 for %s not found in %s" % (release["filename"], release["sums_url"])}
        blob = ctx.fetch(release["url"], timeout=600)
    except (OSError, KeyError, ValueError) as exc:
        return {"ok": False, "message": "cannot download Node from nodejs.org: %s" % exc}
    actual = hashlib.sha256(blob).hexdigest()
    if actual != expected:
        return {"ok": False, "message": "SHA256 mismatch for %s: expected %s, got %s" % (release["filename"], expected, actual)}
    top = release["filename"][:-len(".tar.gz")]
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".node-", dir=str(dest.parent)))
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            members = _safe_members(tar, top)
            if hasattr(tarfile, "data_filter"):
                tar.extractall(str(work), members=members, filter="data")
            else:
                tar.extractall(str(work), members=members)
        extracted = work / top
        if not (extracted / "bin" / "node").exists():
            return {"ok": False, "message": "archive has no %s/bin/node" % top}
        if dest.exists():
            shutil.rmtree(str(dest))
        rt.replace_contained(extracted, dest, root=ctx.home)
    except (tarfile.TarError, StackInstallError, OSError) as exc:
        return {"ok": False, "message": "cannot unpack Node archive: %s" % exc}
    finally:
        shutil.rmtree(str(work), ignore_errors=True)
    return {"ok": True, "message": "Node %s (SHA256 verified) installed at %s" % (release["version"], dest)}


def _package_entry(package_dir, fallback=None):
    """The executable entry of an npm package: package.json `bin`, else cli.mjs, else cli.bundle.mjs."""
    pkg = Path(package_dir)
    try:
        manifest = json.loads(stack_toml.read_utf8(pkg / "package.json"))
    except (OSError, ValueError):
        manifest = {}
    declared = manifest.get("bin") if isinstance(manifest, dict) else None
    if isinstance(declared, dict):
        declared = declared.get("context-mode") or next((v for v in declared.values() if isinstance(v, str)), None)
    candidates = [declared] if isinstance(declared, str) and declared else []
    candidates += ["cli.mjs", "cli.bundle.mjs"]
    for name in candidates:
        path = (pkg / name)
        if path.is_file():
            return path
    return Path(fallback) if fallback else None


def write_wrapper(params, ctx):
    """Write the `context-mode` wrapper that runs the package entry with a specific node."""
    wrapper, node = Path(params["wrapper"]), params["node"]
    entry = params["entry"]
    if params.get("package_dir"):
        resolved = _package_entry(params["package_dir"], params.get("entry"))
        entry = str(resolved) if resolved is not None else entry
    if not Path(entry).is_file():
        return {"ok": False, "message": "context-mode entry not found at %s (npm install may have failed)" % entry}
    text = ("#!/bin/sh\n# optimax-wrapper entry=%s\nexec %s %s \"$@\"\n"
            % (entry, shlex.quote(node), shlex.quote(str(entry))))
    _atomic_write(wrapper, text, root=ctx.home, mode=0o755)
    return {"ok": True, "message": "wrote %s" % wrapper, "path": str(wrapper)}


def write_file(params, ctx):
    path, content = rt.contained_path(params["path"], ctx.home), params["content"]
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            return {"ok": True, "message": "%s unchanged" % path}
    except (OSError, UnicodeDecodeError):
        pass
    _atomic_write(path, content, root=ctx.home, mode=int(params.get("mode", 0o644)))
    return {"ok": True, "message": "wrote %s" % path}


def spawn_background(params, ctx):
    root = rt.state_write_root(ctx.env, ctx.home)
    pidfile = rt.contained_path(params["pidfile"], root)
    rt.contained_path(params["log"], ctx.home)
    try:
        pid = int(pidfile.read_text().strip())
        if ctx.pid_alive(pid):
            return {"ok": True, "message": "already running (pid %d)" % pid}
    except (OSError, ValueError):
        pass
    pid = ctx.spawn(params["argv"], params.get("env") or {}, params["log"])
    _atomic_write(pidfile, "%s\n" % pid, root=root, private_dir=True)
    return {"ok": True, "message": "started pid %s, log %s" % (pid, params["log"])}


def wait_health(params, ctx):
    url = params.get("url", AGENTMEMORY_BASE_URL)
    limit, interval = float(params.get("wait", 30)), float(params.get("interval", 1.0))
    start = ctx.clock()
    while True:
        probe = stack_probe.agentmemory_health(url, timeout=3, opener=ctx.opener)
        if probe["ok"]:
            return {"ok": True, "message": "agentmemory healthy at %s" % url}
        if ctx.clock() - start >= limit:
            return {"ok": False, "message": "agentmemory health check failed at %s after %ss: %s"
                    % (url, int(limit), probe["error"])}
        ctx.sleep(interval)


ACTIONS = {"verify_tool": verify_tool, "provision_node": provision_node, "write_wrapper": write_wrapper,
           "write_file": write_file, "spawn_background": spawn_background, "wait_health": wait_health}


def record_install(result, ctx=None):
    """Persist the resolved version of a successful install in ~/.optimax/stack/installs.json."""
    ctx = ctx or Context()
    if not result.get("ok") or result.get("dry_run") or not result.get("version"):
        return None
    path = ctx.stack_home / "installs.json"
    try:
        data = json.loads(stack_toml.read_utf8(path))
        if not isinstance(data, dict) or not isinstance(data.get("tools"), dict):
            raise ValueError
    except (OSError, ValueError):
        data = {"schema": 1, "tools": {}}
    data["tools"][result["tool"]] = {"version": result["version"], "path": result.get("path"),
                                     "action": result.get("action"), "resolved": result.get("resolved") or {},
                                     "at": _utc_now()}
    _atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                  root=rt.state_write_root(ctx.env, ctx.home), private_dir=True)
    return str(path)


# =========================================================================== agentmemory service

def stable_node_path(node):
    """Prefer the stable Homebrew prefix symlink over a versioned Cellar path that breaks on upgrade."""
    marker = os.sep + "Cellar" + os.sep
    if marker in node:
        candidate = os.path.join(node.split(marker)[0], "bin", "node")
        if os.path.exists(candidate):
            return candidate
    return node


def _sd_escape(value):
    """systemd expands ``%`` specifiers (and ``$`` in ExecStart) and honours backslash and quote escapes."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")


def _sd_env(value):
    """A value inside a double-quoted ``Environment="NAME=value"`` assignment: no ``$`` expansion there."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def _sd_path(value):
    return str(value).replace("%", "%%")


def _sd_quote(value):
    escaped = _sd_escape(value)
    return '"%s"' % escaped if re.search(r"[\s\\\"']", str(value)) else escaped


def worker_env(ctx):
    """Environment that lets agentmemory find its state/http workers: AGENTMEMORY_WORKER_BIN_DIR when the environment
    sets it, else ~/.agentmemory/workers when that holds executable `state` and `http` files. Empty when neither."""
    configured = (ctx.env.get(AGENTMEMORY_WORKER_ENV) or "").strip()
    if configured:
        return {AGENTMEMORY_WORKER_ENV: os.path.abspath(os.path.expanduser(configured))}
    workers = ctx.home / ".agentmemory" / "workers"
    if all((workers / name).is_file() and os.access(str(workers / name), os.X_OK) for name in ("state", "http")):
        return {AGENTMEMORY_WORKER_ENV: str(workers)}
    return {}


def _service_current(ctx, path, content, base_url):
    """True when the service file already has exactly this content and the server answers its health probe."""
    try:
        if Path(path).read_text(encoding="utf-8") != content:
            return False
    except (OSError, UnicodeDecodeError):
        return False
    return bool(stack_probe.agentmemory_health(base_url, timeout=3, opener=ctx.opener)["ok"])


def _windows_shim_entry(*shims):
    """The JavaScript entry behind a Windows npm shim (.cmd/.bat/.ps1), or None.

    npm global installs leave a batch/PowerShell shim in the bin directory and the package under
    ``node_modules/@agentmemory/agentmemory`` beside it (``<prefix>/node_modules/...``) or in the POSIX-style
    ``<prefix>/lib/node_modules/...`` tree. Node cannot parse a batch shim, so the service must launch the
    package entry (its ``package.json`` ``bin``, else ``dist/cli.mjs``) with node instead.
    """
    roots = []
    for shim in shims:
        if shim and Path(shim).parent not in roots:
            roots.append(Path(shim).parent)
    for root in roots:
        for package_dir in (root / "node_modules" / "@agentmemory" / "agentmemory",
                            root.parent / "lib" / "node_modules" / "@agentmemory" / "agentmemory"):
            resolved = _package_entry(package_dir)
            if resolved is not None and Path(resolved).is_file():
                return str(resolved)
            for fallback in ("dist/cli.mjs", "dist/cli.bundle.mjs"):
                candidate = package_dir / fallback
                if candidate.is_file():
                    return str(candidate)
    return None


def plan_service(ctx=None, base_url=AGENTMEMORY_BASE_URL, wait=30):
    """Plan to run the agentmemory server as a service (launchd, systemd --user, or nohup)."""
    ctx = ctx or Context()
    plan = Plan(tool="agentmemory", action="service", capability="service", requires={"opt_ins": ["service"]})
    node, entry_link = ctx.which("node"), ctx.which("agentmemory")
    if not node or not entry_link:
        return _block(plan, "agentmemory service needs node and agentmemory on PATH; install agentmemory first")
    node = stable_node_path(node)
    entry = os.path.realpath(entry_link)
    if os.sep + "Cellar" + os.sep in entry:
        entry = entry_link
    if entry.lower().endswith((".cmd", ".bat", ".ps1")):
        resolved = _windows_shim_entry(entry_link, entry)
        if resolved is None:
            return _block(plan, "agentmemory service cannot resolve the Windows shim %s to its JavaScript entry "
                                "under node_modules/@agentmemory/agentmemory; reinstall agentmemory first" % entry_link)
        entry = resolved
    log = str(ctx.home / ".agentmemory" / "server.log")
    path_env = os.pathsep.join([os.path.dirname(node), "/usr/local/bin", "/usr/bin", "/bin"])
    service_env = worker_env(ctx)
    health = _act("wait_health", {"url": base_url, "wait": wait}, desc="wait for agentmemory health")
    if ctx.platform == "darwin":
        plist_path = str(ctx.home / "Library" / "LaunchAgents" / (SERVICE_LABEL + ".plist"))
        content = plistlib_dumps({"Label": SERVICE_LABEL, "ProgramArguments": [node, entry], "RunAtLoad": True,
                                  "KeepAlive": True, "StandardOutPath": log, "StandardErrorPath": log,
                                  "EnvironmentVariables": {"PATH": path_env, **service_env}})
        domain = "gui/%d" % ctx.uid
        if _service_current(ctx, plist_path, content, base_url):
            plan.notes.append("agentmemory service already running with this launchd plist; not restarted")
            plan.steps.append(health)
            return plan
        launchctl = ctx.program("launchctl")
        if not launchctl:
            return _block(plan, "agentmemory service needs launchctl on PATH; install it first")
        plan.steps += [
            _act("write_file", {"path": plist_path, "content": content}, desc="write launchd plist"),
            _cmd([launchctl, "bootout", "%s/%s" % (domain, SERVICE_LABEL)], ignore_failure=True,
                 desc="unload any previous agentmemory service"),
            _cmd([launchctl, "bootstrap", domain, plist_path], group="launchd", alt="bootstrap"),
            _cmd([launchctl, "load", "-w", plist_path], group="launchd", alt="load"),
            _cmd([launchctl, "kickstart", "-k", "%s/%s" % (domain, SERVICE_LABEL)], ignore_failure=True),
            health]
        return plan
    systemctl = ctx.program("systemctl")
    if systemctl and stack_probe.ask(ctx.runner, ctx.env, [systemctl, "--user", "show-environment"], timeout=10)[0] == 0:
        extra = "".join('Environment="%s=%s"\n' % tuple(_sd_env(x) for x in item) for item in service_env.items())
        unit = ("[Unit]\nDescription=agentmemory server\nAfter=network.target\n\n[Service]\n"
                "ExecStart=%s %s\nRestart=on-failure\nEnvironment=\"PATH=%s\"\n%sStandardOutput=append:%s\n"
                "StandardError=append:%s\n\n[Install]\nWantedBy=default.target\n"
                % (_sd_quote(node), _sd_quote(entry), _sd_env(path_env), extra, _sd_path(log), _sd_path(log)))
        unit_path = str(ctx.home / ".config" / "systemd" / "user" / "agentmemory.service")
        if _service_current(ctx, unit_path, unit, base_url):
            plan.notes.append("agentmemory service already running with this systemd unit; not restarted")
            plan.steps.append(health)
            return plan
        plan.steps += [
            _act("write_file", {"path": unit_path, "content": unit}, desc="write systemd --user unit"),
            _cmd([systemctl, "--user", "daemon-reload"]),
            _cmd([systemctl, "--user", "enable", "--now", "agentmemory.service"]),
            # `enable --now` does nothing to a unit that is already active; this plan only runs when the unit changed
            # or the server is unhealthy, so the service is restarted to pick that up
            _cmd([systemctl, "--user", "restart", "agentmemory.service"], desc="restart the agentmemory service"),
            health]
        return plan
    plan.notes.append("no systemd --user session: starting with nohup semantics (detached process, pidfile)")
    plan.steps += [
        _act("spawn_background", {"argv": [node, entry], "log": log, "env": {"PATH": path_env, **service_env},
                                  "pidfile": str(ctx.stack_home / "agentmemory.pid")},
             desc="start agentmemory detached"),
        health]
    return plan


def plistlib_dumps(data):
    return plistlib.dumps(data).decode("utf-8")


# =========================================================================== agentmemory .env

ENV_BEGIN = "# === optimax context-stack managed block ==="
ENV_END = "# === end optimax context-stack managed block ==="
# Block names this module owns: the current name and the name written by Optimax 0.5 to 0.7.2 (rewritten in place).
OWN_ENV_BLOCK_NAMES = ("optimax context-stack", "optimax five-tool")
ENV_DESIRED = (("AGENTMEMORY_INJECT_CONTEXT", "true"), ("AGENTMEMORY_AUTO_COMPRESS", "false"),
               ("CONSOLIDATION_ENABLED", "false"))
_MARK_BEGIN = re.compile(r"^#\s*===\s*(?!end\b)(.+?)\s+managed block\s*===\s*$")
_MARK_END = re.compile(r"^#\s*===\s*end\s+(.+?)\s+managed block\s*===\s*$")


def _read_lossless(path):
    """Text of ``path`` with its line endings untouched (CRLF stays CRLF) and bad bytes preserved."""
    with open(str(path), encoding="utf-8", errors="surrogateescape", newline="") as handle:
        return handle.read()


def _find_blocks(lines):
    blocks, open_name, start = [], None, None
    for index, line in enumerate(lines):
        text = line.rstrip("\r\n")
        if index == 0:
            text = text.removeprefix("\ufeff")
        begin, end = _MARK_BEGIN.match(text), _MARK_END.match(text)
        if end and open_name is not None and end.group(1) == open_name:
            blocks.append((open_name, start, index))
            open_name = None
        elif begin:  # a later begin restarts the block: an unmatched earlier begin line is plain user text
            open_name, start = begin.group(1), index
    return blocks


def _env_values(lines):
    values = {}
    for line in lines:
        line = line.lstrip("\ufeff")  # a byte order mark in front of the first key is not part of it
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line.rstrip("\r\n"))
        if match:
            values[match.group(1)] = match.group(2).strip("\"'")
    return values


def plan_agentmemory_env(ctx=None):
    """Decide what to do with ~/.agentmemory/.env without writing. Returns a result dict."""
    ctx = ctx or Context()
    path = ctx.home / ".agentmemory" / ".env"
    result = {"path": str(path), "action": "create", "written": False, "differing": [], "kept_user_values": [],
              "missing": [], "text": None, "existed": path.exists()}
    try:
        original = _read_lossless(path)
    except OSError:
        original = ""
    newline = "\r\n" if "\r\n" in original else "\n"
    lines = original.splitlines(keepends=True)
    blocks = _find_blocks(lines)
    # A block that is not ours but sets one of the managed keys is foreign: leave it alone and report differences.
    # Foreign blocks that set none of the managed keys are ignored.
    foreign = []
    for block_name, start, end in blocks:
        if block_name in OWN_ENV_BLOCK_NAMES:
            continue
        block_values = _env_values(lines[start + 1:end])
        if any(key in block_values for key, _ in ENV_DESIRED):
            foreign.append((block_name, start, end))
    if foreign:
        existing = {}
        for _, start, end in foreign:
            existing.update(_env_values(lines[start + 1:end]))
        result["action"] = "skip-existing"
        for key, desired in ENV_DESIRED:
            if existing.get(key) != desired:
                result["differing"].append({"key": key, "existing": existing.get(key), "desired": desired})
        return result
    ours = [b for b in blocks if b[0] in OWN_ENV_BLOCK_NAMES]
    inside = set()
    for _, start, end in blocks:
        inside.update(range(start, end + 1))
    outside_keys = _env_values([ln for i, ln in enumerate(lines) if i not in inside])
    wanted = [(k, v) for k, v in ENV_DESIRED if k not in outside_keys]
    result["kept_user_values"] = [k for k, _ in ENV_DESIRED if k in outside_keys]
    block = [ENV_BEGIN + newline] + ["%s=%s%s" % (k, v, newline) for k, v in wanted] + [ENV_END + newline]
    if ours:
        # every block of ours is rewritten: the first is replaced, any further one is dropped
        _, first_start, _ = ours[0]
        new_lines, index = [], 0
        for _, start, end in ours:
            new_lines += lines[index:start]
            if start == first_start:
                if start == 0 and original.startswith("\ufeff"):
                    new_lines.append("\ufeff")
                new_lines += block if wanted else []
            index = end + 1
        new_lines += lines[index:]
        result["action"] = "replace"
        new_text = "".join(new_lines)
        if new_text == original:
            result["action"] = "unchanged"
    elif not wanted:
        result["action"] = "unchanged"
        new_text = original
    else:
        prefix = original
        if prefix and not prefix.endswith("\n"):
            prefix += newline
        new_text = prefix + "".join(block)
        result["action"] = "append" if original else "create"
    result["text"] = new_text
    return result


def apply_agentmemory_env(ctx=None, dry_run=False):
    """Write the managed block when agentmemory `wire` consent exists; a foreign block that sets a managed key wins."""
    ctx = ctx or Context()
    result = plan_agentmemory_env(ctx)
    result["missing"] = check_requires({"tools": {"agentmemory": ["wire"]}}, ctx.home, ctx.env)
    if dry_run or result["missing"] or result["action"] in ("unchanged", "skip-existing"):
        return result
    path = Path(result["path"])
    try:
        rt.contained_path(path, ctx.home)
    except PermissionError as exc:
        result["error"] = str(exc)
        return result
    if result["existed"]:
        rt.backup_file(path, path.with_name(path.name + ".bak"), root=ctx.home)
    _atomic_write(path, result["text"], root=ctx.home)
    result["written"] = True
    result["note"] = "restart the agentmemory server for .env changes to take effect"
    return result


# =========================================================================== project files

GITIGNORE_LINES = ("# === agentmemory managed block ===",
                   "# Most contents are gitignored, specific files committed",
                   ".agentmemory/*", "!.agentmemory/memory/", "!.agentmemory/memory/**",
                   "!.agentmemory/snapshots/", "!.agentmemory/snapshots/**", "!.agentmemory/profile.md",
                   "# === end agentmemory managed block ===")
GITIGNORE_BLOCK = "\n".join(GITIGNORE_LINES) + "\n"


def plan_gitignore_block(project_root):
    root = Path(project_root)
    path = root / ".gitignore"
    result = {"path": str(path), "action": "create", "written": False, "missing": [], "text": None, "reason": ""}
    if not root.is_dir():
        result.update(action="refused", reason="project root %s is not a directory" % root)
        return result
    if os.path.islink(str(path)) or (os.path.lexists(str(path)) and not path.is_file()):
        result.update(action="refused", reason=".gitignore is a symlink or not a regular file")
        return result
    if not path.exists():
        result["text"] = GITIGNORE_BLOCK
        return result
    try:
        original = _read_lossless(path)
    except OSError as exc:
        result.update(action="refused", reason="could not read %s: %s" % (path, exc))
        return result
    result["before"] = original
    eol = "\r\n" if "\r\n" in original else "\n"
    block_text = GITIGNORE_BLOCK.replace("\n", eol)
    bom = "\ufeff" if original.startswith("\ufeff") else ""
    lines = original.removeprefix("\ufeff").splitlines(keepends=True)
    markers = [ln.strip() for ln in lines if ln.strip() in (GITIGNORE_LINES[0], GITIGNORE_LINES[-1])]
    if markers not in ([], [GITIGNORE_LINES[0]], [GITIGNORE_LINES[0], GITIGNORE_LINES[-1]]):
        result.update(action="refused", reason="ambiguous agentmemory block markers")
        return result
    begin = next((i for i, ln in enumerate(lines) if ln.strip() == GITIGNORE_LINES[0]), None)
    if begin is not None:
        end = next((i for i in range(begin, len(lines)) if lines[i].strip() == GITIGNORE_LINES[-1]), None)
        if end is None:
            result.update(action="refused", reason="agentmemory block has no end marker")
            return result
        current = "".join(lines[begin:end + 1])
        if current.replace("\r\n", "\n") == GITIGNORE_BLOCK:
            result.update(action="unchanged", text=original)
            return result
        result.update(action="repair", text=bom + "".join(lines[:begin]) + block_text + "".join(lines[end + 1:]))
        return result
    prefix = original
    if prefix and not prefix.endswith("\n"):
        prefix += eol
    result.update(action="append" if prefix else "create",
                  text=(prefix + eol if prefix else "") + block_text)
    return result


def apply_project_gitignore(project_root, ctx=None, dry_run=False):
    ctx = ctx or Context()
    result = plan_gitignore_block(project_root)
    result["missing"] = check_requires({"opt_ins": ["project_files"]}, ctx.home, ctx.env)
    if not result["missing"] and not opted_in_for(project_root, ctx.home, ctx.env):
        # defence in depth: the opt-in is per repository, so a grant for other roots (or none) does not cover this one
        result["missing"] = ["opt-in: project_files for %s" % project_root]
    if dry_run or result["missing"] or result["action"] in ("refused", "unchanged"):
        return result
    path = Path(result["path"])
    mode = 0o644
    if path.exists():
        mode = path.stat().st_mode & 0o777
    _atomic_write(path, result["text"], root=project_root, mode=mode)
    result["written"] = True
    return result


def plan_graphify_index(project_root, ctx=None):
    """Plan `graphify update . --no-cluster` (code-only AST index) for a project; opt-in `project_files`."""
    ctx = ctx or Context()
    plan = Plan(tool="graphify", action="index", capability="project_files", requires={"opt_ins": ["project_files"]})
    graphify = ctx.which("graphify")
    if not graphify:
        return _block(plan, "graphify is not installed; install it before building the index")
    plan.disclosures.append("Graphify can call an LLM API when it analyses documentation and other non-code files; "
                            "`--no-cluster` builds a code-only AST index without clustering")
    plan.steps.append(_cmd([graphify, "update", ".", "--no-cluster"], timeout=1800, cwd=str(project_root),
                           desc="build the Graphify code index in %s" % project_root))
    return plan
