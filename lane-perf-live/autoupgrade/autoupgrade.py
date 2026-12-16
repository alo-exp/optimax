#!/usr/bin/env python3
"""Daily upgrade of OmniRoute, Pi and pi-freehand, with backup, verification and rollback.

Run daily by launchd (com.omniroute.autoupgrade). Alerts only on failure: a macOS notification plus the marker
~/.local/state/omni-autoupgrade/FAILED. Log: ~/.local/state/omni-autoupgrade/autoupgrade.log; status.json beside it.

OmniRoute: snapshot masked state, back up the DB (VACUUM INTO; .backup hangs on this busy DB), ~/.omniroute/.env and the
plist (cp only, never read); npm install the new version; restart the launchd service; wait for /api/health 200;
compare settings/combos/migrations/rules with the snapshot; check the concurrency env names are still read by the new
code. Any failure rolls back: stop the service, restore the DB (if the new version ran), reinstall the previous version,
start the service. Restoring the DB loses the few minutes of logs/usage written since the backup.
Secrets: state snapshots mask secret-like keys and are never logged; .env files are copied, never opened.
Lanes: before upgrading, waits (re-checking every 10 min, up to 4 h) while any Pi process or pirun launcher runs, so
nothing is swapped under running lanes; still busy at 4 h means no upgrade today (logged, no alert).
Usage: autoupgrade.py [--check-only]
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field

PI_PKG = "@earendil-works/pi-coding-agent"
FH_PKG = "@seandavi/pi-freehand"
OMNI_PKG = "omniroute"
CONCURRENCY_ENV_NAMES = [
    "OMNIROUTE_CHAT_MAX_HEAVY_IN_FLIGHT",
    "OMNIROUTE_CHAT_ADMISSION_MAX_QUEUED_BYTES",
    "COMBO_CONCURRENCY_PER_MODEL",
    "OMNIROUTE_MEMORY_MB",
]
MASK = re.compile(r"pass|secret|token|key$|jwt", re.I)
VOLATILE_KEY = re.compile(r"revision|version", re.I)


@dataclass
class Config:
    home: str = os.path.expanduser("~")
    backup_root: str = ""
    health_timeout: int = 240
    health_poll: int = 5
    pkg_dir: str = "/opt/homebrew/lib/node_modules/omniroute"
    label: str = "com.omniroute.server"
    uid: int = field(default_factory=os.getuid)
    pi_bin: str = "pi"
    keep_backups: int = 3
    check_only: bool = False
    defer_poll: int = 600          # while Pi lanes run, re-check every 10 min
    defer_max: int = 4 * 3600      # and give up for today after 4 h (no alert)

    def __post_init__(self):
        if not self.backup_root:
            self.backup_root = os.path.join(self.home, ".omniroute/backups")

    @property
    def db(self):
        return os.path.join(self.home, ".omniroute/storage.sqlite")

    @property
    def plist(self):
        return os.path.join(self.home, "Library/LaunchAgents", self.label + ".plist")

    @property
    def files_to_back_up(self):
        return [(os.path.join(self.home, ".omniroute/.env"), "omniroute.env"),
                (os.path.join(self.pkg_dir, ".env"), "pkg.env"),
                (self.plist, os.path.basename(self.plist))]

    @property
    def freehand_dir(self):
        return os.path.join(self.home, ".pi/agent/npm")

    @property
    def state_dir(self):
        return os.path.join(self.home, ".local/state/omni-autoupgrade")

    @property
    def status_file(self):
        return os.path.join(self.state_dir, "status.json")

    @property
    def failed_marker(self):
        return os.path.join(self.state_dir, "FAILED")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "autoupgrade.log")

    @property
    def lock_dir(self):
        return os.path.join(self.state_dir, "lock")


# ---------- pure helpers ----------

def newer(a, b):
    """True if release version a is newer than b. Prereleases (anything but digits and dots) never count."""
    if not re.fullmatch(r"\d+(\.\d+)*", a or "") or not re.fullmatch(r"\d+(\.\d+)*", b or ""):
        return False
    return tuple(map(int, a.split("."))) > tuple(map(int, b.split(".")))


def state_diff(before, after):
    """Problems between two masked state snapshots. Allowed: revision/version keys change, new keys and new
    migrations appear. Any other change, or anything that vanished, is a problem."""
    problems = []
    for k, v in before.items():
        if k == "migrations":
            if list(after.get(k, []))[: len(v)] != list(v):
                problems.append("migrations: applied migrations changed or were lost")
        elif k not in after:
            problems.append(f"{k}: missing after upgrade")
        elif after[k] != v and not VOLATILE_KEY.search(k):
            problems.append(f"{k}: changed after upgrade")
    return problems


def npm_ls_version(out, pkg):
    try:
        return json.loads(out)["dependencies"][pkg]["version"]
    except (ValueError, KeyError, TypeError):
        return None


def acquire_lock(path, pid):
    pidfile = os.path.join(path, "pid")
    try:
        os.makedirs(path)
    except FileExistsError:
        try:
            with open(pidfile) as f:
                os.kill(int(f.read().strip()), 0)
            return False  # holder is alive
        except (OSError, ValueError):
            pass  # stale or unreadable lock: take it over
    with open(pidfile, "w") as f:
        f.write(str(pid))
    return True


def prune_backups(root, keep=3):
    try:
        dirs = [os.path.join(root, d) for d in os.listdir(root) if d.startswith("autoupgrade-")]
    except FileNotFoundError:
        return
    dirs = sorted((d for d in dirs if os.path.isdir(d)), key=os.path.getmtime, reverse=True)
    for d in dirs[keep:]:
        shutil.rmtree(d, ignore_errors=True)


# ---------- upgrade steps ----------

def _versions(env, pkg, ls_cmd, cwd=None):
    rc, out = env.run(["npm", "view", pkg, "version"], cwd=cwd, timeout=120)
    latest = out.strip().splitlines()[-1].strip() if rc == 0 and out.strip() else None
    if not latest:
        return None, None, f"npm view {pkg} failed: {out.strip()[:200]}"
    rc, out = env.run(ls_cmd, cwd=cwd, timeout=120)
    installed = npm_ls_version(out, pkg)
    if not installed:
        return None, None, f"could not read the installed {pkg} version"
    return installed, latest, None


def _wait_health(env, cfg):
    waited = 0
    while waited < cfg.health_timeout:
        if env.health() == 200:
            return True
        env.sleep(cfg.health_poll)
        waited += cfg.health_poll
    return False


def upgrade_omniroute(env, cfg):
    installed, latest, err = _versions(env, OMNI_PKG, ["npm", "ls", "-g", OMNI_PKG, "--json", "--depth=0"])
    if err:
        return {"result": "check-failed", "problems": [err]}
    if not newer(latest, installed):
        return {"result": "current", "version": installed}
    res = {"result": "failed", "rolled_back": False, "problems": [], "from": installed, "to": latest}
    if cfg.check_only:
        res.update(result="available", problems=[])
        return res

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bdir = os.path.join(cfg.backup_root, f"autoupgrade-{installed}-to-{latest}-{stamp}")
    os.makedirs(bdir, exist_ok=True)
    env.log(f"omniroute {installed} -> {latest}; backup in {bdir}")
    before = env.state()
    with open(os.path.join(bdir, "state-before.json"), "w") as f:
        json.dump(before, f, indent=1, sort_keys=True)
    db_copy = os.path.join(bdir, "storage.sqlite")
    rc, out = env.run(["sqlite3", cfg.db, f"VACUUM INTO '{db_copy}'"], timeout=900)
    if rc != 0:
        res["problems"].append(f"DB backup failed: {out.strip()[:200]}")
        return res
    for src, name in cfg.files_to_back_up:
        if os.path.exists(src):
            rc, _ = env.run(["cp", "-p", src, os.path.join(bdir, name)], timeout=60)
            if rc != 0:
                res["problems"].append(f"backup of {name} failed")
                return res

    restarted = False
    rc, out = env.run(["npm", "i", "-g", f"{OMNI_PKG}@{latest}"], timeout=1800)
    if rc != 0:
        res["problems"].append(f"npm install {latest} failed: {out.strip()[-300:]}")
    else:
        env.run(["launchctl", "kickstart", "-k", f"gui/{cfg.uid}/{cfg.label}"], timeout=120)
        restarted = True
        if not _wait_health(env, cfg):
            res["problems"].append(f"health did not return 200 within {cfg.health_timeout}s")
        else:
            after = env.state()
            with open(os.path.join(bdir, "state-after.json"), "w") as f:
                json.dump(after, f, indent=1, sort_keys=True)
            res["problems"] += state_diff(before, after)
            for name in CONCURRENCY_ENV_NAMES:
                rc, _ = env.run(["grep", "-rlq", "--exclude-dir=node_modules", "--exclude=.env*", "--exclude=*.md",
                                 name, cfg.pkg_dir], timeout=300)
                if rc != 0:
                    res["problems"].append(f"{name} is no longer read by the new version")
    if not res["problems"]:
        res["result"] = "upgraded"
        return res

    env.log("omniroute verify failed, rolling back: " + "; ".join(res["problems"]))
    ok = True
    env.run(["launchctl", "bootout", f"gui/{cfg.uid}/{cfg.label}"], timeout=120)
    if restarted:  # the new version may have migrated the DB: restore the pre-upgrade copy
        env.run(["rm", "-f", cfg.db + "-wal", cfg.db + "-shm"], timeout=60)
        rc, _ = env.run(["cp", "-p", db_copy, cfg.db], timeout=900)
        ok = ok and rc == 0
    rc, _ = env.run(["npm", "i", "-g", f"{OMNI_PKG}@{installed}"], timeout=1800)
    ok = ok and rc == 0
    env.run(["launchctl", "bootstrap", f"gui/{cfg.uid}", cfg.plist], timeout=120)
    ok = _wait_health(env, cfg) and ok
    res["rolled_back"] = ok
    if not ok:
        res["problems"].append(f"rollback to {installed} failed: OmniRoute may be down")
    return res


def upgrade_pi(env, cfg):
    installed, latest, err = _versions(env, PI_PKG, ["npm", "ls", "-g", PI_PKG, "--json", "--depth=0"])
    if err:
        return {"result": "check-failed", "problems": [err]}
    if not newer(latest, installed):
        return {"result": "current", "version": installed}
    res = {"result": "failed", "rolled_back": False, "problems": [], "from": installed, "to": latest}
    if cfg.check_only:
        res.update(result="available", problems=[])
        return res
    env.log(f"pi {installed} -> {latest}")

    def verify(want):
        rc, out = env.run([cfg.pi_bin, "--version"], timeout=60)
        got = out.strip().splitlines()[-1].strip() if out.strip() else ""
        return None if rc == 0 and got == want else f"pi --version gave {got[:40]!r}, expected {want}"

    rc, out = env.run(["npm", "i", "-g", f"{PI_PKG}@{latest}"], timeout=1200)
    problem = f"npm install failed: {out.strip()[-300:]}" if rc != 0 else verify(latest)
    if not problem:
        res["result"] = "upgraded"
        return res
    res["problems"].append(problem)
    rc, _ = env.run(["npm", "i", "-g", f"{PI_PKG}@{installed}"], timeout=1200)
    res["rolled_back"] = rc == 0 and verify(installed) is None
    if not res["rolled_back"]:
        res["problems"].append(f"rollback to {installed} failed")
    return res


def upgrade_freehand(env, cfg):
    d = cfg.freehand_dir
    ls = ["npm", "ls", FH_PKG, "--json", "--depth=0"]
    installed, latest, err = _versions(env, FH_PKG, ls, cwd=d)
    if err:
        return {"result": "check-failed", "problems": [err]}
    if not newer(latest, installed):
        return {"result": "current", "version": installed}
    res = {"result": "failed", "rolled_back": False, "problems": [], "from": installed, "to": latest}
    if cfg.check_only:
        res.update(result="available", problems=[])
        return res
    env.log(f"pi-freehand {installed} -> {latest}")

    def verify(want):
        rc, out = env.run(ls, cwd=d, timeout=120)
        got = npm_ls_version(out, FH_PKG)
        if got != want:
            return f"installed version is {got}, expected {want}"
        rc, out = env.run([cfg.pi_bin, "list"], timeout=120)
        return None if rc == 0 else f"pi list failed: {out.strip()[:200]}"

    rc, out = env.run(["npm", "i", f"{FH_PKG}@{latest}"], cwd=d, timeout=900)
    problem = f"npm install failed: {out.strip()[-300:]}" if rc != 0 else verify(latest)
    if not problem:
        res["result"] = "upgraded"
        return res
    res["problems"].append(problem)
    rc, _ = env.run(["npm", "i", f"{FH_PKG}@{installed}"], cwd=d, timeout=900)
    res["rolled_back"] = rc == 0 and verify(installed) is None
    if not res["rolled_back"]:
        res["problems"].append(f"rollback to {installed} failed")
    return res


DEFAULT_STEPS = [("omniroute", upgrade_omniroute), ("pi", upgrade_pi), ("pi-freehand", upgrade_freehand)]


def lanes_busy(env):
    """True while any Pi process or pirun launcher (running, waiting or holding) is alive."""
    for cmd in (["pgrep", "-x", "pi"], ["pgrep", "-f", "pirun(\\.sh)?( |$)"]):
        rc, out = env.run(cmd, timeout=30)
        if rc == 0 and out.strip():
            return True
    return False


def wait_for_idle_lanes(env, cfg):
    """Wait while Pi lanes run (never swap Pi, pi-freehand or OmniRoute under them). False if still busy at defer_max."""
    waited = 0
    while lanes_busy(env):
        if waited >= cfg.defer_max:
            return False
        env.sleep(cfg.defer_poll)
        waited += cfg.defer_poll
    if waited:
        env.log(f"lanes idle after waiting {waited} s")
    return True


def run_all(env, cfg, steps=None):
    steps = steps or DEFAULT_STEPS
    os.makedirs(cfg.state_dir, exist_ok=True)
    if not cfg.check_only and not wait_for_idle_lanes(env, cfg):
        results = {name: {"result": "deferred", "problems": [], "reason": "Pi lanes still running"} for name, _ in steps}
        env.log(f"deferred: Pi lanes still running after {cfg.defer_max} s; no upgrade today")
        status = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ok": True, "results": results,
                  "deferred": True}
        try:
            with open(cfg.status_file) as f:
                status["consecutive_check_failures"] = json.load(f).get("consecutive_check_failures", 0)
        except (OSError, ValueError):
            status["consecutive_check_failures"] = 0
        with open(cfg.status_file, "w") as f:
            json.dump(status, f, indent=1, sort_keys=True)
        return status
    try:
        with open(cfg.status_file) as f:
            prev = json.load(f)
    except (OSError, ValueError):
        prev = {}
    results = {}
    for name, fn in steps:
        try:
            results[name] = fn(env, cfg)
        except Exception as e:  # one crashing step must not stop the others
            results[name] = {"result": "failed", "problems": [f"crash: {e!r}"]}
        env.log(f"{name}: {json.dumps(results[name], sort_keys=True)}")
    failed = [n for n, r in results.items() if r.get("result") == "failed"]
    check_failed = [n for n, r in results.items() if r.get("result") == "check-failed"]
    streak = prev.get("consecutive_check_failures", 0) + 1 if check_failed else 0
    alert = bool(failed) or streak >= 3
    status = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ok": not alert,
              "results": results, "consecutive_check_failures": streak}
    with open(cfg.status_file, "w") as f:
        json.dump(status, f, indent=1, sort_keys=True)
    if alert:
        parts = [f"{n} upgrade failed ({'rolled back' if results[n].get('rolled_back') else 'NOT rolled back'}): "
                 + "; ".join(results[n].get("problems", [])[:3]) for n in failed]
        if streak >= 3:
            parts.append(f"update check failed {streak} runs in a row for {', '.join(check_failed)}")
        summary = " | ".join(parts)
        with open(cfg.failed_marker, "w") as f:
            f.write(status["time"] + " " + summary + "\n")
        env.notify(summary)
    elif os.path.exists(cfg.failed_marker):
        os.remove(cfg.failed_marker)
    return status


# ---------- real environment ----------

class RealEnv:
    def __init__(self, cfg):
        self.cfg = cfg
        os.makedirs(cfg.state_dir, exist_ok=True)
        self.env = dict(os.environ)
        self.env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + self.env.get("PATH", "")
        self.env.setdefault("HOME", cfg.home)

    def log(self, msg):
        with open(self.cfg.log_file, "a") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + msg + "\n")

    def run(self, cmd, cwd=None, timeout=None):
        try:
            p = subprocess.run(cmd, cwd=cwd, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=timeout)
            rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
        except subprocess.TimeoutExpired:
            rc, out = 124, "timeout"
        except OSError as e:
            rc, out = 127, str(e)
        self.log(f"rc={rc} $ {' '.join(cmd)}" + (f"  (in {cwd})" if cwd else ""))
        return rc, out

    def health(self):
        try:
            with urllib.request.urlopen("http://127.0.0.1:20128/api/health", timeout=5) as r:
                return r.status
        except Exception:
            return 0

    def sleep(self, s):
        time.sleep(s)

    def state(self):
        db = sqlite3.connect(f"file:{self.cfg.db}?mode=ro", uri=True, timeout=30)
        try:
            out = {}
            for ns, k, v in db.execute("select namespace,key,value from key_value where namespace in "
                                       "('settings','databaseSettings','compression') order by 1,2"):
                out[f"{ns}/{k}"] = "***" if MASK.search(k) else v
            out["combos"] = {n: d for n, d in db.execute("select name,data from combos")}
            out["migrations"] = [r[0] for r in db.execute("select * from _omniroute_migrations order by 1")]
            out["reasoning_rules"] = db.execute("select count(*) from reasoning_routing_rules").fetchone()[0]
            return out
        finally:
            db.close()

    def notify(self, msg):
        self.log("ALERT " + msg)
        script = ('display notification (system attribute "MSG") with title "OmniRoute/Pi auto-upgrade failed" '
                  'sound name "Basso"')
        subprocess.run(["osascript", "-e", script], env={**self.env, "MSG": msg[:240]}, capture_output=True)


def main(argv):
    cfg = Config(check_only="--check-only" in argv)
    env = RealEnv(cfg)
    if not acquire_lock(cfg.lock_dir, os.getpid()):
        env.log("another run holds the lock; exiting")
        return 0
    try:
        env.log("run start" + (" (check only)" if cfg.check_only else ""))
        status = run_all(env, cfg)
        if not cfg.check_only:
            prune_backups(cfg.backup_root, keep=cfg.keep_backups)
        env.log(f"run end ok={status['ok']}")
        print(json.dumps(status, indent=1, sort_keys=True))
        return 0 if status["ok"] else 1
    finally:
        shutil.rmtree(cfg.lock_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
