"""Idempotent, consent-gated installer for the context-stack CLIs (agentmemory, LeanCTX).

It runs only when a person or a script runs it: `stack.py ensure` or `stack_ensure.py ensure` in the
foreground; `stack.py ensure --background`, which starts one detached `stack_ensure.py ensure --background`
run through `spawn_background` (that run honours the back-offs); and a cloud environment setup script
(`stack_ensure.py setup-script`). No hook spawns it: the SessionStart hook only prints the
command to run. It only
installs the exact pins from `stack_pins`, only with explicit consent (env var or a record under the
Optimax state dir, never a project file), only through argv lists (no shell), and each tool is
installed into a private staging directory, verified, then moved into place atomically.

Stdlib only, Python >= 3.9, POSIX. Runners, `which`, spawners, clocks and pid checks are injectable.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
sys.dont_write_bytecode = True  # a plugin edit untrusts Codex hooks: never leave __pycache__ in the plugin dir

try:  # package member
    from . import stack_install, stack_pins
except ImportError:  # top-level script (python -I does not put this directory on sys.path)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stack_install
    import stack_pins

CONSENT_FILE = "auto_install.json"
STATE_FILE = "ensure-state.json"
LOCK_FILE = "ensure.lock"
LOG_FILE = "install-log.jsonl"
OUT_FILE = "ensure.out"

ENV_ON = ("1", "true", "yes", "on")
ENV_OFF = ("0", "false", "no", "off")
LOCK_MAX_AGE = 6 * 3600  # above the worst-case run (every channel of every tool timing out: ~2.5h)
BACKOFF = datetime.timedelta(hours=24)
INSTALL_TIMEOUT = 900
CARGO_TIMEOUT = 3600
VERIFY_TIMEOUT = 120
UNPARSEABLE_LOCK_GRACE = 60  # an unreadable lock older than this is a crash leftover, not a lock being written
LOG_MAX_BYTES = 256 * 1024  # install-log.jsonl and ensure.out rotate to <name>.1 above this
# Explicit list, no wildcards: proxy, CA, registry/mirror and toolchain-home settings the installers need on
# mirror-only or TLS-intercepting networks. Anything else (tokens, cloud keys) never reaches the child.
PASS_THROUGH_ENV = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
                    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE",
                    "CARGO_HTTP_CAINFO",
                    "npm_config_registry", "NPM_CONFIG_REGISTRY", "npm_config_cafile", "NPM_CONFIG_CAFILE",
                    "npm_config_https_proxy", "NPM_CONFIG_HTTPS_PROXY", "npm_config_proxy", "NPM_CONFIG_PROXY",
                    "UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_INDEX", "UV_NATIVE_TLS",
                    "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_CERT",
                    "CARGO_HOME", "RUSTUP_HOME", "CARGO_REGISTRIES_CRATES_IO_PROTOCOL", "CARGO_HTTP_PROXY",
                    "XDG_CONFIG_HOME")  # uv, pipx and npm read their user config (index, proxy, CA) from it
VENV_CHANNELS = ("uv", "pipx")  # virtualenvs embed their install path, so they install in place
BIN_SUBDIRS = ("bin", os.path.join("node_modules", ".bin"))

KNOWN_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
               "leanctx.com", "api.workers.iii.dev", "registry.npmjs.org", "crates.io",
               "static.crates.io", "pypi.org", "files.pythonhosted.org")
_REFUSAL_RE = re.compile(
    # a bare 407 also counts packages ("added 407 packages"): only a 407 in proxy or HTTP-status context is a refusal
    r"403 forbidden|(?<![\d.])407 proxy|(?:status|code|http(?:/[\d.]+)?)[ :=]*407(?![\d.])|\be407\b"
    r"|proxy authentication required|err_proxy_tunnel"
    r"|connect tunnel failed|tunnel connection failed|could not resolve host|enotfound"
    r"|temporary failure in name resolution|certificate verify failed|unable to get local issuer certificate",
    re.IGNORECASE)
# Default hosts each installer program reaches (a mirror setting avoids them, and then never records a block).
PROGRAM_HOSTS = {"uv": ("pypi.org", "files.pythonhosted.org"), "pipx": ("pypi.org", "files.pythonhosted.org"),
                 "npm": ("registry.npmjs.org",), "cargo": ("crates.io", "static.crates.io")}
_HOST_RES = [(host, re.compile(r"(?<![A-Za-z0-9.-])" + re.escape(host) + r"(?![A-Za-z0-9-]|\.[A-Za-z0-9])",
                               re.IGNORECASE)) for host in KNOWN_HOSTS]


def _is_windows():
    return os.name == "nt" or sys.platform.startswith("win")


# =========================================================================== small helpers

def _now(now=None):
    moment = now or datetime.datetime.now(datetime.timezone.utc)
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def _iso(moment):
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(text):
    try:
        parsed = datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=datetime.timezone.utc)


def _env(env):
    return os.environ if env is None else env


def _sh(home, env):
    """The state dir. A relative OPTIMAX_STACK_HOME is ignored (it would depend on the working directory), as in
    activation.py: ~/.optimax/stack is used instead."""
    path = stack_install.stack_home(home, _env(env))
    if not path.is_absolute():
        path = stack_install._home(home) / ".optimax" / "stack"
    return Path(os.path.abspath(str(path)))


def _read_json(path):
    try:
        with open(str(path), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _abs_path_entries(env):
    return [p for p in (env.get("PATH") or "").split(os.pathsep) if p and os.path.isabs(p)]


def _default_which(env):
    path = os.pathsep.join(_abs_path_entries(env))

    def which(name):
        return shutil.which(name, path=path) if path else None
    return which


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False
    return True


def _default_runner(argv, env=None, timeout=None, cwd=None):
    """Run argv with exactly `env` (no inheritance); returns (returncode, stdout, stderr)."""
    try:
        proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=dict(env or {}), cwd=cwd, start_new_session=True)
    except OSError as exc:
        return 127, "", str(exc)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        try:
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = b"", b""
        return 124, out.decode("utf-8", "replace"), "timed out after %ss" % timeout
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def _rotate_if_large(path):
    """Keep an append-only file bounded: above LOG_MAX_BYTES it becomes <name>.1 (replacing the old one)."""
    try:
        if os.stat(str(path)).st_size > LOG_MAX_BYTES:
            os.replace(str(path), str(path) + ".1")
    except OSError:
        pass


def _default_spawner(argv, env=None, out_path=None):
    Path(out_path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _rotate_if_large(out_path)
    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=fd, stderr=fd, env=dict(env or {}),
                         start_new_session=True, close_fds=True)
    finally:
        os.close(fd)
    return True


# =========================================================================== consent

def consent(env, home=None):
    """Is auto-install allowed? Env wins, then the record under the Optimax state dir; never a project file."""
    env = _env(env)
    if (env.get("OPTIMAX_AUTOACTIVATE") or "").strip().lower() in ENV_OFF:
        return {"ok": False, "source": None, "notice": "kill_switch"}
    flag = (env.get("OPTIMAX_STACK_AUTO_INSTALL") or "").strip().lower()
    if flag in ENV_OFF:
        return {"ok": False, "source": None, "notice": "disabled_by_env"}
    if flag in ENV_ON:
        return {"ok": True, "source": "env", "notice": None, "tools": list(stack_pins.ALLOWED_TOOLS)}
    record = _read_json(_sh(home, env) / CONSENT_FILE)
    if not record or record.get("schema") != 1:
        return {"ok": False, "source": None, "notice": None}
    tools = record.get("tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools) \
            or not set(tools) <= set(stack_pins.ALLOWED_TOOLS):
        return {"ok": False, "source": None, "notice": None}
    if record.get("pins_hash") != stack_pins.pins_hash():
        return {"ok": False, "source": None, "notice": "pins_changed"}
    return {"ok": True, "source": str(record.get("source") or "record"), "notice": None, "tools": list(tools)}


def record_consent(source, tools=None, home=None, env=None, now=None):
    tools = list(stack_pins.ALLOWED_TOOLS if tools is None else tools)
    if not tools or not set(tools) <= set(stack_pins.ALLOWED_TOOLS):
        raise ValueError("tools must be a non-empty subset of %r" % (stack_pins.ALLOWED_TOOLS,))
    if not isinstance(source, str) or not source:
        raise ValueError("source must be a non-empty string")
    record = {"schema": 1, "tools": tools, "pins_hash": stack_pins.pins_hash(), "source": source,
              "ts": _iso(_now(now))}
    path = _sh(home, env) / CONSENT_FILE
    stack_install._atomic_write(path, json.dumps(record, indent=2, sort_keys=True) + "\n",
                                mode=0o600, private_dir=True)
    return record


def revoke_consent(home=None, env=None):
    try:
        os.unlink(str(_sh(home, env) / CONSENT_FILE))
    except FileNotFoundError:
        return False
    return True


# =========================================================================== what is missing

def _binary_present(sh, name, which):
    for sub in BIN_SUBDIRS:
        candidate = sh / sub / name
        if candidate.is_file() and os.access(str(candidate), os.X_OK):
            return True
    return bool(which(name))


def missing_tools(env, home=None, which=None):
    env = _env(env)
    sh = _sh(home, env)
    which = which or _default_which(env)
    return [tool for tool in stack_pins.ALLOWED_TOOLS
            if not any(_binary_present(sh, name, which) for name in stack_pins.PINS[tool]["binaries"])]


# =========================================================================== lock and state

def _lock_state(path, now_ts, pid_alive):
    """'free', 'busy' or 'stale' for the lock file at `path`.

    Stale means the owner pid is dead, or the lock is older than LOCK_MAX_AGE (which exceeds the
    worst-case run, so age alone only catches a reused pid). A live owner within that age is busy.
    """
    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        return "free"
    data = _read_json(path)
    if data is None:  # being written (create and JSON write are two steps), or a crash leftover
        return "stale" if now_ts - mtime > UNPARSEABLE_LOCK_GRACE else "busy"
    try:
        start = float(data.get("start"))
        pid = int(data.get("pid"))
    except (TypeError, ValueError, OverflowError):  # OverflowError: a pid of Infinity
        return "stale"
    if start != start or start in (float("inf"), float("-inf")):  # NaN or infinite: never a real start time
        return "stale"
    if now_ts - start > LOCK_MAX_AGE or not pid_alive(pid):
        return "stale"
    return "busy"


def _take_over_stale(sh, now_ts, pid_alive):
    """Atomically retire a stale lock. Returns 'retry' (lock path now free), 'busy' or 'gone'.

    The stale lock is renamed to a unique tombstone, so of several processes that judged it stale only
    one rename succeeds. The tombstone is then judged again: if it is a live lock (another process won
    the takeover and wrote its own lock between our judgement and our rename), it is put back with
    os.link, which never overwrites, and we report busy.
    """
    path = sh / LOCK_FILE
    tomb = sh / (".%s.stale-%s" % (LOCK_FILE, secrets.token_hex(6)))
    try:
        os.rename(str(path), str(tomb))
    except FileNotFoundError:
        return "gone"
    except OSError:
        return "busy"
    if _lock_state(tomb, now_ts, pid_alive) == "busy":
        try:
            os.link(str(tomb), str(path))
        except OSError:
            return "busy"  # the tombstone is the only copy of a live lock: never delete it
        try:
            os.unlink(str(tomb))
        except OSError:
            pass
        return "busy"
    try:
        os.unlink(str(tomb))
    except OSError:
        pass
    return "retry"


def _acquire_lock(sh, now_ts, pid_alive):
    """Create the lock exclusively; returns the owner token, or None when another run holds it."""
    sh.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = sh / LOCK_FILE
    retried = False
    for _ in range(3):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if retried or _lock_state(path, now_ts, pid_alive) == "busy":
                return None
            outcome = _take_over_stale(sh, now_ts, pid_alive)
            if outcome == "busy":
                return None
            retried = outcome == "gone"  # another process retired it first: one plain retry, then give up
            continue
        token = secrets.token_hex(8)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "start": now_ts, "token": token}, handle)
        return token
    return None


def _sweep_tombstones(sh, now_ts):
    """Remove lock tombstones older than LOCK_MAX_AGE (left by a crash or a failed put-back)."""
    for tomb in sh.glob(".%s.stale-*" % LOCK_FILE):
        try:
            if now_ts - tomb.lstat().st_mtime > LOCK_MAX_AGE:
                tomb.unlink()
        except OSError:
            pass


def _release_lock(sh, token):
    """Remove the lock only while it is still ours."""
    path = sh / LOCK_FILE
    data = _read_json(path)
    if not data or data.get("token") != token:
        return
    try:
        os.unlink(str(path))
    except OSError:
        pass


def _read_backoff(sh, moment):
    """Active back-offs as ({host: retry_after}, {tool: {pins_hash, retry_after}}); malformed parts count as none.

    Hosts come from "hosts" ({host: iso}) or, for a state written before per-host back-off, from
    "blocked" plus one "retry_after". Tool failures only count while their pins_hash is the current one,
    so a new pin table retries at once.
    """
    state = _read_json(sh / STATE_FILE) or {}
    hosts = {}
    raw = state.get("hosts")
    if isinstance(raw, dict):
        for host, until in raw.items():
            when = _parse_iso(until) if isinstance(until, str) else None
            if host in KNOWN_HOSTS and when and when > moment:
                hosts[host] = until
    elif isinstance(state.get("blocked"), list) and isinstance(state.get("retry_after"), str):
        when = _parse_iso(state["retry_after"])
        if when and when > moment:
            hosts = {h: state["retry_after"] for h in state["blocked"] if isinstance(h, str) and h in KNOWN_HOSTS}
    failed = {}
    raw = state.get("failed")
    if isinstance(raw, dict):
        current = stack_pins.pins_hash()
        for tool, entry in raw.items():
            if tool not in stack_pins.ALLOWED_TOOLS or not isinstance(entry, dict):
                continue
            until = entry.get("retry_after")
            when = _parse_iso(until) if isinstance(until, str) else None
            if entry.get("pins_hash") == current and when and when > moment:
                failed[tool] = {"pins_hash": current, "retry_after": until}
    return hosts, failed


def _backed_off(tool, hosts, failed):
    """True while `tool` failed recently, or every one of its channels needs a blocked host."""
    if tool in failed:
        return True
    return all(set(PROGRAM_HOSTS.get(entry["program"], ())) & set(hosts)
               for entry in stack_pins.PINS[tool]["channels"])


def _write_state(sh, hosts, failed, moment):
    """Persist the back-offs, or remove the state file when there are none."""
    if not hosts and not failed:
        try:
            os.unlink(str(sh / STATE_FILE))
        except OSError:
            pass
        return
    blocked = [h for h in KNOWN_HOSTS if h in hosts]
    state = {"blocked": blocked, "hosts": {h: hosts[h] for h in blocked}, "failed": failed,
             "retry_after": max(hosts.values()) if hosts else None, "ts": _iso(moment)}
    stack_install._atomic_write(sh / STATE_FILE, json.dumps(state, indent=2, sort_keys=True) + "\n",
                                mode=0o600, private_dir=True)


# =========================================================================== failure classification

def classify_failure(text):
    """Known allowlist hosts named in proxy/DNS/TLS refusal output; empty when it is not a refusal."""
    text = text or ""
    if not _REFUSAL_RE.search(text):
        return []
    return [host for host, pattern in _HOST_RES if pattern.search(text)]


# =========================================================================== install

def _log(sh, moment, tool, channel, argv, outcome, started, source, rc=None, hosts=None, reason=None):
    entry = {"ts": _iso(moment), "tool": tool, "channel": channel,
             "version": stack_pins.PINS[tool]["version"], "argv": list(argv), "outcome": outcome,
             "duration_s": round(time.monotonic() - started, 3), "consent": source}
    if rc is not None:
        entry["rc"] = rc
    if hosts:
        entry["hosts"] = hosts
    if reason:
        entry["reason"] = reason
    try:
        sh.mkdir(parents=True, exist_ok=True, mode=0o700)
        _rotate_if_large(sh / LOG_FILE)
        fd = os.open(str(sh / LOG_FILE), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError:
        pass


def _child_env(env, channel, staging):
    child = {}
    path = os.pathsep.join(_abs_path_entries(env))
    if path:
        child["PATH"] = path
    if env.get("HOME"):
        child["HOME"] = env["HOME"]
    for key in PASS_THROUGH_ENV:
        if env.get(key):
            child[key] = env[key]
    if channel == "uv":
        child["UV_TOOL_DIR"] = os.path.join(staging, "uv-tools")
        child["UV_TOOL_BIN_DIR"] = os.path.join(staging, "bin")
    elif channel == "pipx":
        child["PIPX_HOME"] = os.path.join(staging, "pipx")
        child["PIPX_BIN_DIR"] = os.path.join(staging, "bin")
    return child


def _find_staged(staging, binaries):
    """Map each pinned binary to its path relative to staging, or None if any is missing."""
    found = {}
    for name in binaries:
        for sub in BIN_SUBDIRS:
            candidate = os.path.join(staging, sub, name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                found[name] = os.path.join(sub, name)
                break
        else:
            return None
    return found


def _move_aside(sh, tool):
    """Move any existing tools/<tool> to a sibling backup; returns the backup path or None."""
    tools_dir = sh / "tools"
    final = tools_dir / tool
    tools_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not (final.exists() or final.is_symlink()):
        return None
    backup = tools_dir / (".%s.old-%s" % (tool, secrets.token_hex(4)))
    os.replace(str(final), str(backup))
    return backup


def _restore_tree(sh, tool, backup):
    """Drop whatever sits at tools/<tool> and put the backup (if any) back."""
    final = sh / "tools" / tool
    if final.is_symlink() or final.is_file():
        try:
            final.unlink()
        except OSError:
            pass
    else:
        shutil.rmtree(str(final), ignore_errors=True)
    if backup is not None:
        try:
            os.replace(str(backup), str(final))
        except OSError:
            pass


def _link_bins(sh, tool, staged):
    """Point bin/<name> at tools/<tool>/<rel>; returns {name: previous link target or None} for rollback."""
    final = sh / "tools" / tool
    bin_dir = sh / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    targets = {}
    for name in staged:
        try:
            targets[name] = os.readlink(str(bin_dir / name))
        except FileNotFoundError:
            targets[name] = None
        # Any other error (including a non-symlink destination) stops before any bin is replaced.
    previous = {}
    for name, rel in staged.items():
        link = bin_dir / name
        temp = bin_dir / (".%s.%s" % (name, secrets.token_hex(4)))
        try:
            os.symlink(str(final / rel), str(temp))
            os.replace(str(temp), str(link))
            previous[name] = targets[name]
        except OSError:
            if os.path.lexists(str(temp)):
                try:
                    os.unlink(str(temp))
                except OSError:
                    pass
            _restore_links(sh, previous)  # put back every link this call already replaced
            raise
    return previous


def _restore_links(sh, previous):
    bin_dir = sh / "bin"
    for name, target in previous.items():
        link = bin_dir / name
        try:
            if target is None:
                if os.path.lexists(str(link)):
                    link.unlink()
            else:
                temp = bin_dir / (".%s.%s" % (name, secrets.token_hex(4)))
                os.symlink(target, str(temp))
                os.replace(str(temp), str(link))
        except OSError:
            pass


def _try_channel(sh, tool, entry, workdir, env, runner, argv):
    """Run one channel; returns (outcome, rc, hosts, reason).

    Venv channels (uv, pipx) install straight into tools/<tool>/ because their virtualenvs are not
    relocatable; other channels install into `workdir` (staging) and the tree is moved afterwards.
    Either way the tool is re-verified through bin/<binary> after promotion and rolled back on failure.
    """
    pin = stack_pins.PINS[tool]
    final = sh / "tools" / tool
    in_place = entry["channel"] in VENV_CHANNELS
    run_dir = str(final) if in_place else workdir
    run_env = _child_env(env, entry["channel"], run_dir)
    timeout = CARGO_TIMEOUT if entry["program"] == "cargo" else INSTALL_TIMEOUT
    backup = None
    links = None
    moved = False
    done = False
    try:
        try:
            if in_place:
                backup = _move_aside(sh, tool)
                moved = True
            os.makedirs(run_dir, mode=0o700)
        except OSError:
            return "failed", None, [], None
        rc, out, err = runner(argv, env=run_env, timeout=timeout, cwd=run_dir)
        if rc != 0:
            hosts = classify_failure("%s\n%s" % (out, err))
            return ("blocked" if hosts else "failed"), rc, hosts, None
        staged = _find_staged(run_dir, pin["binaries"])
        if staged is None:
            return "failed", rc, [], None
        verify_name = pin["verify"][0]
        verify_rel = staged.get(verify_name) or next(iter(staged.values()))
        verify_args = list(pin["verify"][1:])
        vrc, _, _ = runner([os.path.join(run_dir, verify_rel)] + verify_args, env=run_env,
                           timeout=VERIFY_TIMEOUT, cwd=run_dir)
        if vrc != 0:
            return "failed", vrc, [], None
        try:
            if not in_place:
                backup = _move_aside(sh, tool)
                moved = True
                os.replace(workdir, str(final))
            links = _link_bins(sh, tool, staged)
        except OSError:
            return "failed", rc, [], None
        final_bin = str(sh / "bin" / verify_name)
        vrc, _, _ = runner([final_bin] + verify_args, env=run_env, timeout=VERIFY_TIMEOUT, cwd=str(final))
        if vrc != 0:
            return "failed", vrc, [], "post_move_verify"
        done = True
        return "installed", rc, [], None
    finally:
        if done:
            if backup is not None:
                shutil.rmtree(str(backup), ignore_errors=True)
        else:
            if links is not None:
                _restore_links(sh, links)
            if moved:
                _restore_tree(sh, tool, backup)
            shutil.rmtree(workdir, ignore_errors=True)


def _install_tool(sh, tool, env, runner, which, moment, source):
    """Try each pinned channel in order. Returns ('installed'|'failed'|'blocked', hosts)."""
    all_hosts = []
    for entry in stack_pins.PINS[tool]["channels"]:
        started = time.monotonic()
        staging = os.path.join(str(sh), "staging", "%s-%s" % (tool, secrets.token_hex(6)))
        prefix = str(sh / "tools" / tool) if entry["channel"] in VENV_CHANNELS else staging
        argv = stack_pins.channel_argv(tool, entry["channel"], prefix=prefix)
        found = which(entry["program"])
        if not found:
            _log(sh, moment, tool, entry["channel"], argv, "skipped", started, source)
            continue
        argv[0] = found
        outcome, rc, hosts, reason = _try_channel(sh, tool, entry, staging, env, runner, argv)
        _log(sh, moment, tool, entry["channel"], argv, outcome, started, source, rc=rc, hosts=hosts,
             reason=reason)
        if outcome == "installed":
            return "installed", []
        for host in hosts:
            if host not in all_hosts:
                all_hosts.append(host)
    if all_hosts:
        return "blocked", [h for h in KNOWN_HOSTS if h in all_hosts]
    return "failed", []


def _tree_verifies(sh, tool, env, runner):
    """True when tools/<tool> holds every pinned binary and its verify command exits 0."""
    pin = stack_pins.PINS[tool]
    final = sh / "tools" / tool
    if not final.is_dir() or final.is_symlink():
        return False
    found = _find_staged(str(final), pin["binaries"])
    if found is None:
        return False
    rel = found.get(pin["verify"][0]) or next(iter(found.values()))
    rc, _, _ = runner([str(final / rel)] + list(pin["verify"][1:]), env=_child_env(env, None, str(final)),
                      timeout=VERIFY_TIMEOUT, cwd=str(final))
    return rc == 0


def _recover_interrupted(sh, env, runner, moment, source):
    """Repair what a killed install left behind; call only while holding the lock.

    _try_channel moves tools/<tool> aside to tools/.<tool>.old-* before an in-place (uv, pipx) install
    and restores it on failure; a kill skips that. A live tree that verifies keeps priority and the
    backups are dropped; otherwise the newest backup is put back.
    """
    tools_dir = sh / "tools"
    if not tools_dir.is_dir():
        return
    for tool in stack_pins.ALLOWED_TOOLS:
        backups = sorted(tools_dir.glob(".%s.old-*" % tool), key=lambda p: p.lstat().st_mtime, reverse=True)
        if not backups:
            continue
        started = time.monotonic()
        final = tools_dir / tool
        if _tree_verifies(sh, tool, env, runner):
            outcome, reason, stale = "backup_removed", None, backups
        else:
            reason = "live_failed_verify" if (final.exists() or final.is_symlink()) else "live_missing"
            _restore_tree(sh, tool, backups[0])
            outcome, stale = "restored", backups[1:]
            if not final.exists():
                outcome = "restore_failed"
        for backup in stale:
            if backup.is_symlink() or not backup.is_dir():
                try:
                    backup.unlink()
                except OSError:
                    pass
            else:
                shutil.rmtree(str(backup), ignore_errors=True)
        _log(sh, moment, tool, "recovery", [], outcome, started, source, reason=reason)


def _parse_tools(tools):
    if isinstance(tools, str):
        tools = list(stack_pins.ALLOWED_TOOLS) if tools.strip() in ("", "all") else \
            [t.strip() for t in tools.split(",") if t.strip()]
    else:
        tools = list(tools)
    if "all" in tools:
        tools = list(stack_pins.ALLOWED_TOOLS)
    unknown = [t for t in tools if t not in stack_pins.ALLOWED_TOOLS]
    if unknown:
        raise ValueError("tool outside allowlist: %s" % ", ".join(unknown))
    return list(dict.fromkeys(tools))


def _blocked_message(tools, hosts, moment):
    return ("Optimax could not install %s: network access to %s is blocked; allow these hosts and retry "
            "(automatic retry after %s)." % (", ".join(tools), ", ".join(hosts), _iso(moment + BACKOFF)))


def ensure(tools="all", env=None, home=None, runner=None, which=None, now=None, foreground=True, pid_alive=None):
    """Install every missing, consented tool. Never raises for install problems; returns a summary dict."""
    env = _env(env)
    if _is_windows():
        return {"ok": False, "reason": "windows_unsupported"}
    try:
        stack_pins.validate()
    except ValueError as exc:
        return {"ok": False, "reason": "invalid_pins", "message": str(exc)}
    try:
        wanted = _parse_tools(tools)
    except ValueError as exc:
        return {"ok": False, "reason": "unknown_tool", "message": str(exc)}
    grant = consent(env, home)
    if not grant["ok"]:
        return {"ok": False, "reason": "no_consent", "notice": grant["notice"]}
    moment = _now(now)
    sh = _sh(home, env)
    which = which or _default_which(env)
    if not foreground:  # the background run honours per-host and per-tool back-offs; a person's run does not
        hosts, failed = _read_backoff(sh, moment)
        candidates = [t for t in wanted if t in grant["tools"] and t in missing_tools(env, home=home, which=which)]
        skipped = [t for t in candidates if _backed_off(t, hosts, failed)]
        if skipped and len(skipped) == len(candidates):
            return {"ok": True, "reason": "backoff", "backoff": skipped,
                    "blocked": [h for h in KNOWN_HOSTS if h in hosts]}
    pid_alive = pid_alive or _pid_alive
    token = _acquire_lock(sh, moment.timestamp(), pid_alive)
    if token is None:
        return {"ok": True, "reason": "busy"}
    try:
        _sweep_tombstones(sh, moment.timestamp())
        shutil.rmtree(str(sh / "staging"), ignore_errors=True)  # leftovers of a crashed run; we hold the lock
        runner = runner or _default_runner
        _recover_interrupted(sh, env, runner, moment, grant["source"])
        return _ensure_locked(sh, wanted, grant, env, home, runner, which, moment, foreground)
    finally:
        shutil.rmtree(str(sh / "staging"), ignore_errors=True)
        _release_lock(sh, token)


def _ensure_locked(sh, wanted, grant, env, home, runner, which, moment, foreground=True):
    missing = missing_tools(env, home=home, which=which)
    old_hosts, old_failed = _read_backoff(sh, moment)
    result = {"ok": True, "reason": "nothing_to_do", "installed": [], "failed": [], "present": [],
              "not_consented": [], "blocked": [], "backoff": []}
    for tool in wanted:
        if tool not in grant["tools"]:
            result["not_consented"].append(tool)
        elif tool not in missing:
            result["present"].append(tool)
        elif not foreground and _backed_off(tool, old_hosts, old_failed):
            result["backoff"].append(tool)
        else:
            outcome, hosts = _install_tool(sh, tool, env, runner, which, moment, grant["source"])
            if outcome == "installed":
                result["installed"].append(tool)
            else:
                result["failed"].append(tool)
                for host in hosts:
                    if host not in result["blocked"]:
                        result["blocked"].append(host)
    result["blocked"] = [h for h in KNOWN_HOSTS if h in result["blocked"]]
    # A foreground run tried every wanted tool regardless of back-off, so it clears the host back-offs of the hosts
    # those tools' channels reach (only its own blocks stand there) and keeps the rest; a background run keeps the
    # host back-offs it honoured. Tool failures are replaced for tools seen now.
    retry = _iso(moment + BACKOFF)
    tried = set(result["installed"]) | set(result["failed"])
    reached = {h for t in tried for entry in stack_pins.PINS[t]["channels"]
               for h in PROGRAM_HOSTS.get(entry["program"], ())}
    hosts = {h: v for h, v in old_hosts.items() if not (foreground and h in reached)}
    hosts.update((h, retry) for h in result["blocked"])
    seen = set(result["installed"]) | set(result["failed"]) | set(result["present"])
    failed = {t: e for t, e in old_failed.items() if t not in seen}
    failed.update((t, {"pins_hash": stack_pins.pins_hash(), "retry_after": retry}) for t in result["failed"])
    _write_state(sh, hosts, failed, moment)
    if result["blocked"]:
        result.update(ok=False, reason="blocked",
                      message=_blocked_message(result["failed"], result["blocked"], moment))
    else:
        if result["failed"]:
            result.update(ok=False, reason="failed")
        elif result["installed"]:
            result["reason"] = "installed"
    return result


# =========================================================================== background spawn

def spawn_background(env, home=None, spawner=None, which=None, now=None, pid_alive=None):
    """Start a detached `ensure --background` when it could do something. No network; returns fast."""
    env = _env(env)
    grant = consent(env, home)
    if _is_windows() or not grant["ok"]:
        return False
    sh = _sh(home, env)
    moment = _now(now)
    missing = missing_tools(env, home=home, which=which)
    if not any(t in grant["tools"] for t in missing):
        return False
    if _lock_state(sh / LOCK_FILE, moment.timestamp(), pid_alive or _pid_alive) == "busy":
        return False
    hosts, failed = _read_backoff(sh, moment)
    if all(_backed_off(t, hosts, failed) for t in missing if t in grant["tools"]):
        return False
    argv = [sys.executable, "-I", "-B", os.path.abspath(__file__), "ensure", "--tools", "all", "--background"]
    try:
        (spawner or _default_spawner)(argv, env=dict(env), out_path=sh / OUT_FILE)
    except OSError:
        return False
    return True


# =========================================================================== CLI

def format_summary(result):
    parts = ["optimax stack ensure: %s" % result.get("reason")]
    for key in ("installed", "failed", "present", "blocked", "backoff"):
        if result.get(key):
            parts.append("%s: %s" % (key, ",".join(result[key])))
    line = " (" + "; ".join(parts[1:]) + ")" if len(parts) > 1 else ""
    text = parts[0] + line
    if result.get("message"):
        text += "\n" + result["message"]
    return text


def _build_parser():
    parser = argparse.ArgumentParser(prog="stack_ensure.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ens = sub.add_parser("ensure", help="install missing context-stack tools (needs consent)")
    ens.add_argument("--tools", default="all")
    ens.add_argument("--background", action="store_true", help="honour the 24h back-off; quiet")
    ens.add_argument("--json", action="store_true")
    con = sub.add_parser("consent", help="record, revoke or show auto-install consent")
    group = con.add_mutually_exclusive_group(required=True)
    group.add_argument("--record", metavar="SOURCE")
    group.add_argument("--revoke", action="store_true")
    group.add_argument("--show", action="store_true")
    sub.add_parser("setup-script", help="cloud environment setup: consent from env, install, always exit 0")
    return parser


def main(argv=None, env=None, home=None, runner=None, which=None, out=None, now=None):
    args = _build_parser().parse_args(argv)
    env = dict(os.environ) if env is None else env
    out = out or sys.stdout
    if args.command == "consent":
        if args.record is not None:
            if not args.record.strip():
                print("consent --record needs a non-empty SOURCE", file=sys.stderr)
                return 2
            record = record_consent(args.record, home=home, env=env, now=now)
            print(json.dumps(record, sort_keys=True), file=out)
        elif args.revoke:
            print(json.dumps({"revoked": revoke_consent(home=home, env=env)}), file=out)
        else:
            print(json.dumps(consent(env, home), sort_keys=True), file=out)
        return 0
    if args.command == "setup-script":
        return _setup_script(env, home, runner, which, out, now)
    try:
        result = ensure(args.tools, env=env, home=home, runner=runner, which=which, now=now,
                        foreground=not args.background)
    except Exception as exc:  # never a traceback for the operator
        result = {"ok": False, "reason": "error", "message": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(result, sort_keys=True) if args.json else format_summary(result), file=out)
    return 0 if result.get("ok") else 1


def _setup_script(env, home, runner, which, out, now):
    try:
        flag = (env.get("OPTIMAX_STACK_AUTO_INSTALL") or "").strip().lower()
        killed = (env.get("OPTIMAX_AUTOACTIVATE") or "").strip().lower() in ENV_OFF
        if flag in ENV_ON and not killed:
            record_consent("setup_script", home=home, env=env, now=now)
        result = ensure("all", env=env, home=home, runner=runner, which=which, now=now, foreground=True)
    except Exception as exc:
        result = {"ok": False, "reason": "error", "message": "%s: %s" % (type(exc).__name__, exc)}
    print(format_summary(result), file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
