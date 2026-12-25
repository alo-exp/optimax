#!/bin/bash
# pirun: the one Pi launcher. Every harness launcher sets up its model, profile and sandbox, then hands the run to pirun.
#
# usage: pirun --out PREFIX --timeout SECS (>= 1) --sandbox PROFILE --cwd DIR --agent-dir DIR --model SPEC --thinking LEVEL
#              --prompt TEXT [--report EXTRACT.py] [--retry-on ERE [--tries N] [--backoff SECS]] [--pi BIN]
#              [--hold-on ERE [--hold SECS (>= 1)] [--hold-pad SECS] [--max-hold SECS]] [-- EXTRA PI FLAGS...]  # PISLOTGRACE (default 5): a slot with no pid is reclaimed only once older than that.
#
# It takes a Pi slot, then runs, from DIR; the prompt is sent on pi's stdin:
#   timeout -k 30 SECS sandbox-exec -f PROFILE BIN -p EXTRA... --mode json --agent-dir DIR --session-dir DIR
#           --model SPEC --thinking LEVEL   (prompt on stdin, from "$P")
# and writes:
#   PREFIX.events.jsonl  pi's stdout          PREFIX.stderr     pi's stderr
#   PREFIX.model         one "slot ..." line per try is appended (the launcher writes the header line first)
#   PREFIX.report.md     python3 EXTRACT.py PREFIX.events.jsonl, when --report is given (also after a kill;
#                        no report.md when the run failed before pi started (usage or launch failure);
#                        .exit and .stop are still written)
#   PREFIX.stop          JSON: state running|ending|ended, pid, started, ended, exit, reason, signal, tries,
#                        holds, held_secs, last_event, last_stop_reason, final_error, report_error
#   PREFIX.exit          the exit code, written last, so its presence means everything else is in place;
#                        ending can last up to the report bound; .exit, written last, is the signal that the record is final
#   PREFIX.paths       absolute PISLOTS/PISTATE/PIHOLDS for this run, left in place after the run
# Reasons: finished, cut-off-length, cut-off-aborted, model-error, error, timeout, launch-failed, killed,
# quota-exhausted (exit 75), capacity-exhausted (exit 75).
# The timeout verdict uses elapsed time in milliseconds: a try is a timeout iff its exit is 124 or 137 and its elapsed time
# in milliseconds is at least the timeout in milliseconds. The t0 stamp is taken just before the spawn and the t1 stamp only
# after wait returns 124 or 137. Residual window: timeout(1)'s clock starts a little after the t0 stamp (the spawn of the
# wrapper, timeout and sandbox-exec), so a 124 that pi itself returns within about 0.1 s before the bound can still be
# called a timeout.
# .exit and .stop are written on every ending: HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2 are trapped (pi is stopped, then killed after 10 s). INT and QUIT are handled even when pirun started with them ignored (bash ignores them for jobs started with &): pirun re-execs once with INT and QUIT reset to default, and PIPE and XFSZ are reset to default in the same re-exec. Any other signal that was ignored when pirun started stays ignored (for example HUP under nohup, or TERM). The fault signals ILL TRAP EMT FPE BUS SEGV SYS are not trapped: they take the default action, and the watcher records a pirun killed by one as 137, killed, KILL, and stops pi. The stop signals TSTP TTIN TTOU and the discard signals URG CONT CHLD IO WINCH INFO also take the default action: the run stops or carries on and is not ended. A detached watcher also writes them (exit 137, killed, KILL) and stops pi (TERM, then kill after 10 seconds) if pirun itself is killed with SIGKILL or a fault signal; such a pirun has no exit code of its own and the watcher writes 137. The spawned wrapper writes PREFIX.child before pi starts (atomically, tmp file plus move) and the wrapper refuses to start pi if pirun is gone (it exits without starting anything when its parent pirun pid is dead), so a kill just after the spawn never leaves pi running. The watcher stops the child by its process group, and falls back to signalling the pid itself before that group exists (until timeout has made the child a group leader), with the same TERM, wait up to 10 s, KILL sequence; the signal handler does the same.
# The watcher clears the old record before the run starts (the shell waits for the watcher parent to clear and fork), ownership is lock pid first, .stop second, and the finalizer marks ending with its pid and the watcher waits for it, so .exit and .stop always agree. The watcher parent runs in its own process group until it has cleared and forked; if it fails, the run ends 125 launch-failed. A .exit counts as this run's commit only when .stop is this run's ended record with the same exit. The lock and the watcher are taken before the re-exec, so the old record is cleared before the re-exec and a signal during the re-exec (the python step) is recorded by the watcher as 137, killed, KILL instead of leaving the previous run's .exit/.stop in place. Pass 2 of the re-exec takes no second lock and starts no second watcher: it checks the lock pid is still its own. Residual window: a signal before pirun's first line (before the startup trap is installed, and before the lock is taken) kills pirun with the default action and leaves the previous run's records in place; the old records then still belong to the run that wrote them.
# One Python releaser (finalize) releases everything a run owns: every slot and lock dir whose pid file names the run,
# every *.tmp.<pid> file, and PREFIX.child, then the report and .stop, then .exit and PREFIX.lock last. .exit is the commit point: a signal after it does not
# change the exit code, and a second pass only releases. The watcher runs the
# same release, under a .reap.<name> guard per dir, when pirun is killed. Three windows remain. A lock dir made before
# its pid file is written is pidless and is taken over by the next run after it ages out. .reap.* guard dirs are not
# released by the releaser and expire by age: a .reap.* guard dir that is left behind expires once it is older than PISLOTGRACE. A SIGKILL before the lock is taken leaves no records.
#
# --retry-on ERE: when the events of a try match ERE (e.g. '"finalError":"503') and tries are left, the try's events
# are kept as PREFIX.try<k>.events.jsonl and pirun retries after a backoff (default 4 tries, 120 s, doubling).
#
# --hold-on ERE: when the events of a try match ERE, the try is a hold, not a retry, and does not use up --tries.
# Holds are bounded by --max-hold SECS (default 7200) total holding time for this run. If the try's final_error
# says "resets at <ISO-8601 UTC>", hold until then plus --hold-pad SECS (default 15); if that is beyond the hold
# budget left, end at once with exit 75, reason quota-exhausted. With no reset time, hold --hold SECS (default
# 300, at least 1) capped by the budget left; if the budget is used up, end with exit 75, reason capacity-exhausted.
# --hold-on wins over --retry-on when both match. The Pi slot is free while holding.
# Holds are shared by every run in the same pool: PIHOLDS (default ~/.local/state/pirun/holds) holds one file
# per pool (see Admission) with the epoch the hold ends; writers only move it later, atomically
# (temp file + mv). The hold write runs under the pool lock. Before every try a run waits out its pool's hold, counting it against --max-hold. The hold and every admission gate are re-checked when the slot is taken, so a hold or gate that appears during the waits before the slot is taken is not missed.
# A hold, and a wait for the pool's hold, are logged to PREFIX.model as
#   "try K ended on <code>; hold until <ISO> (quota|capacity) <now>"   (<code> is the leading 3 digits of the try's
#                                                                      final_error, or "a hold" if it has none)
#   "pool hold until <ISO>; waiting <now>"
# A hold or pool wait that would pass --max-hold ends the run with exit 75 (quota-exhausted when the try's reset time
# is too far away, else capacity-exhausted). SIGTERM/INT/HUP during a hold end it at once (128+n, killed).
# .stop gains holds (count) and held_secs (total time held).
# While a hold is open the running record also carries hold_start (epoch seconds) and hold_cap (seconds);
# when no hold is open they are null, and the ended record has neither. If pirun is killed during a hold,
# the watcher credits the open hold up to its cap: held_secs is held_secs plus the time since hold_start,
# capped at hold_cap (the same cap rule as held_add).
#
# Admission (live rule, owner 2026-12-16: no core-count cap; sustained CPU use and the model pool decide):
#   PICAP is ignored (logged once in PREFIX.model). PIHARDCAP, if set, is a hard cap on all live slots in PISLOTS, checked under one Mac-wide lock. That lock is taken only by runs that set PIHARDCAP, so the cap holds only among capped runs.
#   Pools: the model's quota pool is pool_of(MODEL): "omniroute/" is dropped, the Ember aliases (ember-1.1-free,
#   *muse-ember*, and any muse-code/ model whose name contains ember) share pool "ember", PIPOOLS (a file of
#   "GLOB POOL" lines) can add more; else the model
#   with non [A-Za-z0-9._-] as "_". Holds (PIHOLDS/<pool>) and limits are per pool.
#   Per-pool AIMD-t (state PISTATE/pools/<pool>: "cap last_increase last_error last_seen"): a pool starts at
#   PIPOOLSTART (default 3) runs at once, gains 1 per PIPOOLSTEP (default 300) s while it has a running lane and no
#   error, up to PIPOOLMAX (default 12); a --retry-on error halves it (min 1); a hold freezes growth; a pool unused
#   for PIPOOLIDLE (default 3600) s starts again at PIPOOLSTART. A run waiting for room logs "pool wait <pool> cap=<n>".
#   CPU gate (Mac-wide, PISTATE default ~/.local/state/pirun): busy % of all cores is sampled every PICPUSTEP
#   (default 15) s (top on macOS, /proc/stat on Linux, or PICPUCMD for tests) into PISTATE/cpu.samples and averaged
#   over PICPUWIN (default 180) s. PISTATE/cpu.samples and PISTATE/starts are kept for one env-independent
#   retention of 86400 s by every run, whatever its own PICPUWIN/PICPUSTEP. New runs wait while the gate is closed: it closes at an average >= PICPUHI
#   (default 80) and reopens below PICPULO (default 70). At most PISTARTS (default 2) runs start per PICPUSTEP s, so a
#   burst ramps up while the samples catch up. Waits use no try. The CPU gate update runs under cpu.lock. Every blocking reason logs one line to PREFIX.model
#   once per change of reason (cpu, pool, hardcap, starts): "cpu hold busy=<avg>% hi=<PICPUHI> lo=<PICPULO> <now>",
#   "pool wait <pool> cap=<n> running=<n> <now>", "hardcap wait cap=<PIHARDCAP> running=<tot> <now>" and
#   "starts wait max=<PISTARTS> per=<PICPUSTEP>s <now>"; a steady wait logs once. A running lane
#   is never stopped by any gate.
#   Holds by default: with no --hold-on, PIHOLDDEFAULT (default 1) holds on a 429 with "resets at" and a 503 "all
#   targets were skipped"; --max-hold defaults to 7200 s (owner, 2026-12-16). Only how a failed try ended is matched
#   (finalError, or an assistant message_end with stopReason error), never tool output or a retry that later
#   succeeded. A quota hold probes every --hold s even when the stated reset is later; a success clears the pool hold. A reset time already past holds 1 s.
#   Lean launch (PILEAN default 1): --no-skills --offline --no-context-files are added unless already passed, and
#   --freehand is passed to pi as PI_FREEHAND=1 (pi-freehand reads it) instead of on argv.
#   PIHEAVY is the heavy-command semaphore size (default clamp(floor(PINCPU/4),1,3)), enforced by the
#   piheavy.sh shim (see piheavy.sh): pirun puts its shim/ dir (python3, pytest, npm, go, cargo links to piheavy.sh)
#   first on the lane's PATH unless PIHEAVYPATH=0, so test and build steps queue while thinking goes on in parallel.
# Resume (PIRESUME default 1): each try runs with --session-dir AGENT_DIR/pirun-sessions/<name>-<cksum of PREFIX>
#   (PISESSROOT overrides the root; the agent dir is writable in every lane sandbox, the run dir often is not). A try that failed (not a timeout)
#   after an assistant turn is continued with --continue and a short "you were interrupted" prompt only when the try is
#   retried (--retry-on) or held (--hold-on), at most
#   PIMAXRESUME (default 2) times; otherwise, or if the git worktree in --cwd changed since the try ended, the brief
#   is rerun fresh (the old session kept as <session dir>.try<k>). A resumed try that fails with a 4xx (not 429)
#   is logged resume-rejected and rerun fresh without using a try. PIRESUME=0 restores --no-session.
#   One pirun per --out: a second one exits 125 at once (PREFIX.lock), touching none of the first one's files.
#
# Slots: lock dirs PISLOTS/s<n> (default ~/.local/state/pirun/slots) hold the owner's pid and pool, polled every
# PIWAIT (default 20) s; a slot whose owner is gone is reclaimed.
# PIBIN is the default for --pi (else "pi" on PATH). Exits with the run's exit code; 2 on a usage error.
# PIREPORTTO (default 300) is the most seconds the --report extract may run; past it the extract and its
# process group are killed and .stop gets report_error.
# Numeric env vars (PIWAIT, the pool and CPU vars, PIHARDCAP, PIREPORTTO, PISLOTGRACE, PIMAXRESUME) must
# be a whole number of at most 9 digits after removing leading zeros ("08" is 8, "0" is 0); unset or empty
# still means the default. Bad values: refuse-group vars (PIWAIT, PIPOOLSTART, PIPOOLMAX, PIPOOLSTEP,
# PIPOOLIDLE, PICPUHI, PICPULO, PICPUWIN, PICPUSTEP, PISTARTS, PIHARDCAP) are a usage error with exit 2
# before any slot is taken (PICPUWIN/PICPUSTEP above 86400 are refused the same way, 86400 is the accepted maximum);
# default-group vars (PIREPORTTO, PISLOTGRACE, PIMAXRESUME) use the default and
# write one note line to PREFIX.model (or to stderr when there is no --out). Below-1 handling is unchanged per var (see README Environment).

usage() { [ -n "$1" ] && echo "pirun: $1" >&2; sed -n '4,6p' "$0" | sed 's/^# //' >&2; if [ "${QUEUED:-}" = 1 ] && [ -n "$1" ]; then usage_failed "$1"; fi; exit 2; }
now() { date -u +%FT%TZ; }
abs() { case $1 in /*|'') printf '%s' "$1";; *) printf '%s' "$PWD/$1";; esac; }
abs_v() { case $2 in /*|'') printf -v "$1" '%s' "$2";; *) printf -v "$1" '%s' "$PWD/$2";; esac; }
# Deferred-signal trap for the startup band: installed before arg parsing,
# the env parses and the --out lock/watch sequence, so a signal there is
# recorded (SIGP) and replayed instead of killing the shell inside a command
# substitution. The handler body reads sig_num with no fork at install time;
# sig_num itself forks only when a trapped signal actually arrives. A signal
# before this line (before pirun first line) keeps the default action.
SIGTAB_TERM="HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2"
sig_num() { kill -l "$1" 2>/dev/null; }
SIGP=
# Pass 1 only: a shell started with INT and QUIT ignored (a background
# job without job control ignores them at startup) ignores a later trap
# for them, and `trap -` cannot undo an inherited SIG_IGN either -- only
# an exec with SIG_DFL can. So pass 1 re-execs itself once here, before
# anything else, resetting INT/QUIT (and PIPE/XFSZ, matching the pass-2
# stub below) to SIG_DFL; the fresh shell then installs the deferred trap
# below and takes the lock with INT/QUIT actually trappable. The guard
# env var is stripped again right after this block (before _REEXEC_PASS
# is read) so pi never sees it and pass 2 never re-execs here. A signal
# before this line keeps the disposition pirun was started with.
if [ "${PIRUN_REEXEC:-}" != 1 ] && [ -z "${PIRUN_INTQUITTED:-}" ]; then
  PIRUN_INTQUITTED=1 exec python3 -I -B -c 'import os,signal,sys
for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGPIPE, getattr(signal, "SIGXFSZ", None)):
    if s is not None: signal.signal(s, signal.SIG_DFL)
os.execv(sys.argv[1], sys.argv[1:])' "$BASH" "$0" "$@"
fi
unset PIRUN_INTQUITTED
for _s in $SIGTAB_TERM; do trap "[ -n \"\$SIGP\" ] || SIGP=\"$_s \$(sig_num $_s)\"" "$_s"; done
# Pass 1 (PIRUN_REEXEC unset or not 1) takes the lock and starts the watcher
# before the re-exec below, so a death during the python step is recorded
# by the watcher (137, killed, KILL) and the old record is already cleared.
# Pass 2 (PIRUN_REEXEC=1) only checks the lock pid is still its own $$
# and carries STARTED (and a deferred signal, if any) across the exec.
_REEXEC_PASS=2; [ "${PIRUN_REEXEC:-}" = 1 ] || _REEXEC_PASS=1
_CARRIED_STARTED=${PIRUN_STARTED:-}
_CARRIED_SIG=${PIRUN_REEXEC_SIG:-}
unset PIRUN_REEXEC PIRUN_STARTED PIRUN_REEXEC_SIG
_CARRIED_ENVNOTES=${PIRUN_ENVNOTES:-}
unset PIRUN_ENVNOTES
# env_num NAME DEFAULT POLICY: validate NAME as a whole number of at most 9
# digits (leading zeros are base 10; after stripping them "0" is 0, and a
# value with more than 9 significant digits is bad). The value is read by
# indirection and the canonical number (no leading zeros) is stored back in
# NAME. POLICY refuse: a bad value is a usage error, exit 2. POLICY default:
# a bad value uses DEFAULT and NAME plus a note line is appended to
# _ENV_NOTES (for pass 1, _CARRIED_ENVNOTES carries it across the re-exec;
# it is written to PREFIX.model (or to stderr when there is no --out) only
# after the watcher has cleared the old record,
# and the carried var is unset again in pass 2, so pi never sees it).
# An unset or empty NAME still means DEFAULT and never notes. What a value
# of 0 does is the caller's business, applied right after this call as today.
env_num_good() { # env_num_good VALUE: true when VALUE is 1-9 digits after removing leading zeros ("0"/"000" are 0)
  local _v=$1 _s
  case $_v in ''|*[!0-9]*) return 1;; esac
  _s=${_v#"${_v%%[!0]*}"}; [ -n "$_s" ] || _s=0
  [ "${#_s}" -le 9 ]
}
PIRETAIN=86400; readonly PIRETAIN  # env-independent retention (s) for the Mac-wide cpu.samples/starts files
env_num() { # env_num NAME DEFAULT POLICY
  local _name=$1 _def=$2 _pol=$3 _raw _s _q
  _raw=${!_name:-}
  if [ -z "$_raw" ]; then eval "$_name=\$_def"; return 0; fi
  if ! env_num_good "$_raw"; then
    if [ "$_pol" = refuse ]; then usage "$_name must be a whole number of at most 9 digits"; fi
    eval "$_name=\$_def"
    printf -v _q '%q' "$_raw"
    _ENV_NOTES="${_ENV_NOTES:+$_ENV_NOTES
}$_name=$_q is not a whole number of at most 9 digits: using $_def $(now)"
    return 0
  fi
  _s=${_raw#"${_raw%%[!0]*}"}; [ -n "$_s" ] || _s=0
  eval "$_name=\$_s"
}
_ENV_NOTES=
[ -n "$_CARRIED_ENVNOTES" ] && _ENV_NOTES=$_CARRIED_ENVNOTES

OUT= TO= SB= WD= AD= MODEL= TH= PROMPT= HAVEPROMPT= REPORT= RETRY= HOLDON= TRIES=4 WAIT=120 HOLD=300 HOLDPAD=15 MAXHOLD=7200 PIBIN=${PIBIN:-pi}
ORIGARGS=("$@")
QUEUED= PARSEERR=
while [ $# -gt 0 ]; do
  case $1 in --) shift; break;; -h|--help) usage;; esac
  if [ $# -lt 2 ]; then [ -z "$PARSEERR" ] && PARSEERR="$1 needs a value"; break; fi
  case $1 in
    --out) OUT=$2;; --timeout) TO=$2;; --sandbox) SB=$2;; --cwd) WD=$2;; --agent-dir) AD=$2;;
    --model) MODEL=$2;; --thinking) TH=$2;; --prompt) PROMPT=$2; HAVEPROMPT=1;; --report) REPORT=$2;;
    --retry-on) RETRY=$2;; --tries) TRIES=$2;; --backoff) WAIT=$2;; --pi) PIBIN=$2;;
    --hold-on) HOLDON=$2;; --hold) HOLD=$2;; --hold-pad) HOLDPAD=$2;; --max-hold) MAXHOLD=$2;;
    *) [ -z "$PARSEERR" ] && PARSEERR="unknown option $1"; shift; continue;;
  esac
  shift 2
done
# The stop record, the report and the SIGKILL watcher, in one small Python program.
PY='
import datetime, json, os, shutil, signal, subprocess, sys, time
def now(): return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def put(path, text):
    try:
        with open(path + ".tmp", "w") as f: f.write(text)
        os.replace(path + ".tmp", path)
    except OSError:
        try: os.remove(path + ".tmp")
        except OSError: pass
def _ascii_digits(s):
    return len(s) > 0 and all("0" <= c <= "9" for c in s)
def _own_names(p):
    # Exact listdir matcher for the own try-events and report-tmp
    # files: one listing of dirname(p), kept only when the name is exactly
    # basename(p)+".try"+<ASCII digits>+".events.jsonl" or exactly
    # basename(p)+".report.md."+<ASCII digits>+".tmp". No globbing on a user
    # path, so hostile prefixes cannot match other paths and sibling
    # prefixes (o.try1.x, o.report.md) never match. Returns (tries, tmps):
    # lists of (k, path) for tries and paths for report tmps.
    d = os.path.dirname(p) or "."
    b = os.path.basename(p)
    tries = []; tmps = []
    try:
        names = os.listdir(d)
    except OSError:
        return tries, tmps
    _tb = b + ".try"; _te = ".events.jsonl"
    _rb = b + ".report.md."; _re = ".tmp"
    for name in names:
        if name.startswith(_tb) and name.endswith(_te):
            mid = name[len(_tb):-len(_te)]
            if _ascii_digits(mid):
                try: tries.append((int(mid), os.path.join(d, name)))
                except ValueError: pass
        elif name.startswith(_rb) and name.endswith(_re):
            mid = name[len(_rb):-len(_re)]
            if _ascii_digits(mid):
                tmps.append(os.path.join(d, name))
    return tries, tmps
def events_file(p):
    main = p + ".events.jsonl"
    if os.path.exists(main): return main
    best = None; bestk = -1
    for k, path in _own_names(p)[0]:
        if k > bestk: bestk = k; best = path
    return best if best is not None else main
def scan(p):
    last_event = last_stop = final_error = None
    try:
        with open(events_file(p), errors="replace") as f:
            for line in f:
                try: e = json.loads(line)
                except ValueError: continue
                if not isinstance(e, dict): continue
                last_event = e.get("type", last_event)
                m = e.get("message")
                if e.get("type") == "message_end" and isinstance(m, dict) and m.get("role") == "assistant":
                    last_stop = m.get("stopReason")
                if e.get("finalError"): final_error = str(e["finalError"])[:300]
    except OSError: pass
    return last_event, last_stop, final_error
def report(p, extract, pid=None):
    if not extract: return None
    ev = events_file(p)
    if not os.path.exists(ev): return None
    try:
        limit = int(os.environ.get("PIREPORTTO", "300"))
        if limit < 1: limit = 300
    except (ValueError, TypeError): limit = 300
    target = p + ".report.md"
    tmp = target + "." + str(os.getpid()) + ".tmp"
    err = None
    try:
        try:
            with open(tmp, "w") as out:
                def _reset_sigs():
                    for _n in os.environ.get("PIRUN_SIGTAB_ALL", "").split():
                        try: signal.signal(getattr(signal, "SIG" + _n), signal.SIG_DFL)
                        except (AttributeError, OSError, ValueError): pass
                proc = subprocess.Popen([sys.executable, "-I", "-B", extract, ev], stdout=out, start_new_session=True, preexec_fn=_reset_sigs)
                try:
                    rc = proc.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    try: os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except OSError: pass
                    try: proc.wait(timeout=5)
                    except Exception: pass
                    err = "extract timed out after %ds" % limit
                else:
                    if rc != 0: err = "extract exit %s" % rc
        except OSError as e:
            err = ("%s: %s" % (type(e).__name__, e))[:300]
        # Publish by rename, then re-check ownership; undo only our own inode
        # (captured from the temp file before the rename, so a file a rerun
        # wrote after our rename has a different inode and is never unlinked).
        try: _ino = os.stat(tmp).st_ino
        except OSError: _ino = None
        if pid is not None and (not _still_owner(p, pid) or _must_stand_down(p, pid)):
            pass
        else:
            try: os.replace(tmp, target)
            except OSError as e:
                if err is None: err = ("%s: %s" % (type(e).__name__, e))[:300]
            else:
                tmp = None
                if pid is not None and (not _still_owner(p, pid) or _must_stand_down(p, pid)):
                    try:
                        if _ino is not None and os.stat(target).st_ino == _ino: os.unlink(target)
                    except OSError: pass
    finally:
        if tmp is not None:
            try: os.remove(tmp)
            except OSError: pass
    return err
def _still_owner(p, pid):
    # Ownership is lock pid first, .stop second: PREFIX.lock/pid is written
    # under the lock before any record, so it decides first; an absent or
    # unreadable lock pid falls back to .stop naming pid or nobody. A late
    # writer must not overwrite records of a rerun. Re-read before each write.
    try:
        with open(p + ".lock/pid") as _f: _lp = _f.read().strip()
        if _lp.isdigit(): return int(_lp) == int(pid)
    except OSError: pass
    try:
        with open(p + ".stop") as f: r = json.load(f)
    except (OSError, ValueError):
        r = {}
    _rp = r.get("pid") if isinstance(r, dict) else None
    if _rp is not None:
        try: return int(_rp) == int(pid)
        except (TypeError, ValueError): return False
    return True
def _lock_pid(p):
    try:
        with open(p + ".lock/pid") as _f: _lp = _f.read().strip()
        if _lp.isdigit(): return int(_lp)
    except OSError: pass
    return None
_MARK = [True]
def _mark_ending(p, pid, started, tries=None, holds=None, held=None):
    # The finalizer marks itself ending with its own pid (plus pirun pid as
    # pid) before it runs the report or writes anything else, so the watcher
    # can wait for this exact process and never race its records. The mark
    # carries the final counts under the running keys try/holds/held_secs
    # so a watcher takeover keeps them; no hold_start:
    # onsig has already folded any open hold into held.
    if not _MARK[0]: return
    _lp = _lock_pid(p)
    if _lp is not None:
        try:
            if int(_lp) != int(pid) and alive(int(_lp), 1): return
        except (TypeError, ValueError): pass
    _rec = {"state": "ending", "pid": int(pid), "finpid": os.getpid(), "started": started}
    if tries is not None:
        try: _rec["try"] = int(tries)
        except (TypeError, ValueError): pass
    if holds is not None:
        try: _rec["holds"] = int(holds)
        except (TypeError, ValueError): pass
    if held is not None:
        try: _rec["held_secs"] = int(held)
        except (TypeError, ValueError): pass
    put(p + ".stop", json.dumps(_rec) + "\n")
def _must_stand_down(p, pid):
    # True when this writer must not publish: the lock names another live
    # pid, or the records are a bare ending mark for the pirun pid that is
    # already gone (an orphaned finalizer whose pirun was SIGKILLed while
    # it ran the report). The watcher, which owns the takeover, clears this
    # by publishing its own ended record; until then the orphan stands down
    # instead of racing the watcher record.
    _lp = _lock_pid(p)
    if _lp is not None:
        try:
            if int(_lp) != int(pid) and alive(int(_lp), 1): return True
        except (TypeError, ValueError): pass
    try:
        with open(p + ".stop") as f: r = json.load(f)
    except (OSError, ValueError):
        return False
    if isinstance(r, dict) and r.get("state") == "ending" and r.get("pid") is not None:
        if not _MARK[0]: return False
        try: return not alive(int(r.get("pid")), 10)
        except (TypeError, ValueError): return False
    return False
def _fin_alive(finpid):
    try: os.kill(int(finpid), 0)
    except (ProcessLookupError, TypeError, ValueError): return False
    except PermissionError: return True
    except OSError: return False
    return True
def ended(p, pid, started, rc, reason, sig, tries, holds=0, held=0, report_error=None):
    _mark_ending(p, pid, started, tries, holds, held)
    le, ls, fe = (None, None, None) if reason == "launch-failed" else scan(p)
    if reason == "launch-failed" and not fe:
        try:
            with open(p + ".stderr") as _f: _t = _f.read().strip()
            fe = _t[7:] if _t.startswith("pirun: ") else _t
            fe = fe[:300] or fe
        except OSError: fe = None
    if reason == "auto":
        reason = {"length": "cut-off-length", "aborted": "cut-off-aborted", "error": "model-error"}.get(ls, "finished" if int(rc) == 0 else "error")
    recd = dict(state="ended", pid=int(pid), started=started, ended=now(), exit=int(rc),
        reason=reason, signal=sig or None, tries=int(tries), holds=int(holds or 0), held_secs=int(held or 0),
        last_event=le, last_stop_reason=ls, final_error=fe)
    if report_error is not None: recd["report_error"] = str(report_error)[:300]
    if _must_stand_down(p, pid): return
    put(p + ".stop", json.dumps(recd) + "\n")
def _clear_run(p):
    # Remove the per-run records of the previous run. The watcher does this before
    # it forks (the shell waits for its exit), so a SIGKILL to pirun after
    # taking the lock can never leave a stale .exit/.stop behind: either the
    # clear has happened and the watcher is live, or the shell has not taken
    # the lock yet and the old records still belong to the old run.
    _tries, _tmps = _own_names(p)
    for _path in [p + ".exit", p + ".stop", p + ".report.md", p + ".events.jsonl", p + ".stderr", p + ".child"] + _tmps + [_p for _k, _p in _tries]:
        try: os.remove(_path)
        except OSError: pass
def _read_pid(path):
    try:
        with open(path) as f: return f.read().strip()
    except OSError: return ""
def _guard_dir(d):
    return os.path.join(os.path.dirname(d), ".reap." + os.path.basename(d))
def _take_guard(d):
    # Watcher side only (live-pirun calls pass guarded=0). A held guard is
    # honoured while it is fresh; one older than PISLOTGRACE is a leftover of a
    # killed reaper and is removed (mkdir arbitrates between expirers). Gives
    # up after PISLOTGRACE+1 s.
    g = _guard_dir(d)
    try: grace = int(os.environ.get("PISLOTGRACE", "5"))
    except ValueError: grace = 5
    deadline = time.time() + grace + 1
    while True:
        try:
            os.mkdir(g); return g
        except FileExistsError: pass
        except OSError: return None
        if time.time() >= deadline: return None
        time.sleep(0.2)
        try:
            if time.time() - os.stat(g).st_mtime > grace: os.rmdir(g)
        except OSError: pass
def _release_dir(d, pid, guarded):
    g = None
    if guarded:
        g = _take_guard(d)
        if g is None: return
    try:
        if _read_pid(os.path.join(d, "pid")) == str(pid): shutil.rmtree(d, ignore_errors=True)
    finally:
        if g is not None:
            try: os.rmdir(g)
            except OSError: pass
def release_scan(p, pid, guarded):
    # Remove every slot/lock dir owned by pid, every *.tmp.<pid> beside the run
    # and in the state dirs, and empty PREFIX.child. Paths come from PREFIX.paths.
    paths = {}
    try:
        with open(p + ".paths") as f:
            for line in f:
                parts = line.rstrip("\n").split("=", 1)
                if len(parts) == 2: paths[parts[0]] = parts[1]
    except OSError: pass
    slots = paths.get("PISLOTS", "")
    state = paths.get("PISTATE", "")
    holds = paths.get("PIHOLDS", "")
    try:
        if slots and os.path.isdir(slots):
            for name in os.listdir(slots):
                if name.startswith("s") and name[1:].isdigit(): _release_dir(os.path.join(slots, name), pid, guarded)
    except OSError: pass
    for base in (state, os.path.join(state, "pools") if state else ""):
        if not base or not os.path.isdir(base): continue
        try: names = os.listdir(base)
        except OSError: continue
        for name in names:
            d = os.path.join(base, name)
            if name.endswith(".lock") and os.path.isdir(d): _release_dir(d, pid, guarded)
    # Also remove the dead finalizer tmp files this run left behind: the
    # ending mark names its pid, and its report/exit tmps (<name>.<finpid>.tmp,
    # <name>.tmp.<finpid>) belong to this run once that pid is gone.
    _sufs = [".tmp." + str(pid)]
    try:
        with open(p + ".stop") as _f: _rec = json.load(_f)
        _fp = _rec.get("finpid") if isinstance(_rec, dict) else None
        if _fp is not None and str(_fp) != str(pid):
            _sufs.append(".tmp." + str(_fp))
            _sufs.append("." + str(_fp) + ".tmp")
    except (OSError, ValueError):
        pass
    for base in (state, os.path.join(state, "pools") if state else "", holds, os.path.dirname(p) or "."):
        if not base or not os.path.isdir(base): continue
        try: names = os.listdir(base)
        except OSError: continue
        for name in names:
            for suf in _sufs:
                if name.endswith(suf):
                    try: os.remove(os.path.join(base, name))
                    except OSError: pass
    try:
        with open(p + ".child", "w") as f: pass
    except OSError: pass
def _write_exit(p, pid, rc):
    # Write PREFIX.exit (tmp + replace), undoing only our own inode on rerun.
    etmp = p + ".exit." + str(os.getpid()) + ".tmp"
    eino = None
    try:
        with open(etmp, "w") as ef: ef.write("%s\n" % rc)
        try: eino = os.stat(etmp).st_ino
        except OSError: eino = None
        if _still_owner(p, pid) and not _must_stand_down(p, pid):
            os.replace(etmp, p + ".exit"); etmp = None
            if not _still_owner(p, pid) or _must_stand_down(p, pid):
                try:
                    if eino is not None and os.stat(p + ".exit").st_ino == eino: os.unlink(p + ".exit")
                except OSError: pass
    finally:
        if etmp is not None:
            try: os.remove(etmp)
            except OSError: pass
def _ign():
    for _n in os.environ.get("PIRUN_IGNORE_SIGS", "").split():
        try: signal.signal(getattr(signal, "SIG" + _n), signal.SIG_IGN)
        except (AttributeError, OSError, ValueError): pass
def _committed(p, pid, started=None):
    # The own commit only: the lock pid is still this run, .stop is
    # the own ended record (same pid and started), and its exit equals
    # the content of .exit. A surviving .exit of a previous run (stale
    # .stop pid/started, or a mismatched exit) never counts, so the ending
    # and commit passes below overwrite it instead of only releasing.
    if not os.path.exists(p + ".exit"): return False
    if not _still_owner(p, pid): return False
    try:
        with open(p + ".stop") as f: r = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(r, dict) or r.get("state") != "ended": return False
    try:
        if int(r.get("pid")) != int(pid): return False
    except (TypeError, ValueError):
        return False
    if started is not None and r.get("started") != started: return False
    return str(r.get("exit")) == _read_pid(p + ".exit")
def _prior_report_error(p, pid):
    # The own ended record of this run before this pass overwrites .stop: only a
    # record naming this pid and carrying report_error carries anything,
    # so a record of another pid or an error-free earlier record carries none.
    try:
        with open(p + ".stop") as f: r = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(r, dict) or r.get("state") != "ended": return None
    try:
        if int(r.get("pid")) != int(pid): return None
    except (TypeError, ValueError):
        return None
    _e = r.get("report_error")
    return _e if isinstance(_e, str) and _e else None
def _ending(p, pid, started, rc, reason, sig, tries, holds, held, extract, guarded, mark=True):
    # Ending: mark ending with our own pid first (the watcher waits for that
    # pid), then release admission resources, then the report (when the path
    # has one) and the ended .stop. PREFIX.exit is not touched: it is the commit.
    # The watcher takeover passes mark=False: it already waited for the
    # finalizer pid, and re-marking would make its own ended() stand down.
    # When this pass has no extract (the second finish after a TERM trapped
    # between the ending and commit stages), carry report_error from this
    # own earlier ended record into ended(), before _mark_ending
    # overwrites .stop; a pass with an extract uses its own result.
    if _committed(p, pid, started):
        release_scan(p, pid, guarded)
        _release_dir(p + ".lock", pid, guarded)
        return
    _carry = None if (extract and reason != "launch-failed") else _prior_report_error(p, pid)
    if mark: _mark_ending(p, pid, started, tries, holds, held)
    release_scan(p, pid, guarded)
    _rerr = None
    if extract and reason != "launch-failed":
        if _still_owner(p, pid):
            _rerr = report(p, extract, pid)
    elif _carry is not None:
        _rerr = _carry
    if _still_owner(p, pid):
        ended(p, pid, started, rc, reason, sig, tries, holds, held, _rerr)
def _commit(p, pid, rc, guarded, started=None):
    # Commit: write PREFIX.exit (the commit mark), then remove PREFIX.lock last.
    if _committed(p, pid, started):
        release_scan(p, pid, guarded)
    elif _still_owner(p, pid) and not _must_stand_down(p, pid):
        _write_exit(p, pid, rc)
    if _still_owner(p, pid) or _read_pid(p + ".lock/pid") == str(pid):
        _release_dir(p + ".lock", pid, guarded)
def finalize(p, pid, started, rc, reason, sig, tries, holds, held, extract, guarded):
    # The whole release in one process (the watcher): ending, then commit.
    # The watcher does not mark ending: it waited for the finalizer pid (or
    # there was none), and its own writes are the single publisher.
    _MARK[0] = False
    _ending(p, pid, started, rc, reason, sig, tries, holds, held, extract, guarded, False)
    _commit(p, pid, rc, guarded, started)
def alive(pid, n):
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: return True
    if n % 10: return True   # every 10 s, also treat an unreaped (zombie) pirun as gone
    try: return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=2).stdout
    except subprocess.TimeoutExpired: return True   # slow ps: alive for now, rechecked next poll
    except OSError: return True
cmd, p = sys.argv[1], sys.argv[2]
if cmd == "running":   # running PREFIX PID STARTED TRY CHILD SLOT HOLDS HELD [HOLD_START [HOLD_CAP]]
    pid, started, k, child, slot = sys.argv[3:8]
    holds = sys.argv[8] if len(sys.argv) > 8 else 0
    held = sys.argv[9] if len(sys.argv) > 9 else 0
    _hs = sys.argv[10] if len(sys.argv) > 10 else ""
    _hc = sys.argv[11] if len(sys.argv) > 11 else ""
    put(p + ".stop", json.dumps({"state": "running", "pid": int(pid), "started": started, "try": int(k),
        "child": int(child) if child else None, "slot": slot or None,
        "holds": int(holds or 0), "held_secs": int(held or 0),
        "hold_start": int(_hs) if _hs else None, "hold_cap": int(_hc) if _hc else None}) + "\n")
elif cmd == "ending":   # ending PREFIX PID STARTED RC REASON SIGNAL TRIES HOLDS HELD EXTRACT GUARDED: release, report, .stop
    _ign()
    pid, started, rc, reason, sig, tries, holds, held, extract, guarded = sys.argv[3:13]
    _ending(p, pid, started, rc, reason, sig, tries, holds, held, extract, guarded == "1")
elif cmd == "finalize":   # finalize PREFIX PID STARTED RC REASON SIGNAL TRIES HOLDS HELD EXTRACT GUARDED: the commit (.exit, then PREFIX.lock)
    _ign()
    pid, started, rc, reason, sig, tries, holds, held, extract, guarded = sys.argv[3:13]
    _commit(p, pid, rc, guarded == "1", started)
elif cmd == "watch":   # watch PREFIX PID STARTED EXTRACT: clear the old record, detach, wait for pirun to go, finish its records if it was killed
    pid, started, extract = int(sys.argv[3]), sys.argv[4], sys.argv[5]
    _clear_run(p)
    if os.fork(): os._exit(0)
    os.setsid()
    for _nm in os.environ.get("PIRUN_SIGTAB_ALL", "").split():
        try: signal.signal(getattr(signal, "SIG" + _nm), signal.SIG_DFL)
        except (AttributeError, OSError, ValueError): pass
    n = 1
    while alive(pid, n): time.sleep(1); n += 1
    try:
        with open(p + ".stop") as f: rec = json.load(f)
    except (OSError, ValueError): rec = {}
    _lpid0 = _lock_pid(p)
    if _lpid0 is not None and _lpid0 != pid and alive(_lpid0, 1):
        # A live other run holds the lock (lock pid first, .stop second):
        # stand down and never touch its records. A dead lock pid is a stale
        # lock of our own killed run and falls through to the takeover below.
        sys.exit()
    if rec.get("state") == "ending" and rec.get("pid") == pid and rec.get("finpid") and rec.get("finpid") != os.getpid():
        # A finalizer marked ending with its own pid: wait for that pid to
        # exit (bounded by the report timeout plus a margin), then stand
        # down if it finished, else take over with one consistent record.
        # At no point do two writers both publish .exit/.stop.
        try: _wait = int(os.environ.get("PIREPORTTO", "300"))
        except (ValueError, TypeError): _wait = 300
        if _wait < 1: _wait = 300
        _dl = time.time() + _wait + 10
        while _fin_alive(rec.get("finpid")) and time.time() < _dl: time.sleep(0.2)
        try:
            with open(p + ".stop") as f: rec2 = json.load(f)
        except (OSError, ValueError): rec2 = {}
        _lpid1 = _lock_pid(p)
        if _lpid1 is not None and _lpid1 != pid and alive(_lpid1, 1): sys.exit()
        if rec2.get("state") == "ended" and rec2.get("pid") == pid and os.path.exists(p + ".exit") and str(rec2.get("exit")) == _read_pid(p + ".exit"):
            # The finalizer finished and its records agree: stand down.
            # The lock is already gone (the finalizer removed it last); run
            # the idempotent release as in the ended branch, without rewriting.
            release_scan(p, pid, True)
            _release_dir(p + ".lock", pid, True)
            sys.exit()
        if rec2.get("state") == "ending" and rec2.get("pid") == pid and _fin_alive(rec2.get("finpid")):
            # Still finishing past the bound: keep waiting rather than race it.
            _dl = time.time() + _wait + 10
            while _fin_alive(rec2.get("finpid")) and time.time() < _dl: time.sleep(0.2)
            try:
                with open(p + ".stop") as f: rec = json.load(f)
            except (OSError, ValueError): rec = {}
            if rec.get("state") == "ended" and rec.get("pid") == pid and os.path.exists(p + ".exit") and str(rec.get("exit")) == _read_pid(p + ".exit"):
                release_scan(p, pid, True)
                _release_dir(p + ".lock", pid, True)
                sys.exit()
        else:
            try:
                with open(p + ".stop") as f: rec = json.load(f)
            except (OSError, ValueError): rec = {}
        # The finalizer died without finishing (or its records disagree):
        # fall through and take over below. Its orphaned writes now stand
        # down on the lock-pid/stop checks in _still_owner.
    if rec.get("state") == "ended" and rec.get("pid") == pid and os.path.exists(p + ".exit") and str(rec.get("exit")) == _read_pid(p + ".exit"):
        # pirun finished its own records (the own ended record and .exit
        # agree) but may have been killed before removing PREFIX.lock etc.:
        # run the idempotent release without rewriting them. A foreign or
        # stale ended record never takes this branch.
        if not os.path.exists(p + ".exit"): put(p + ".exit", "%s\n" % rec.get("exit"))
        release_scan(p, pid, True)
        _release_dir(p + ".lock", pid, True)
        sys.exit()
    _rp = rec.get("pid")
    if _rp is not None and int(_rp) != pid: sys.exit()
    if _rp is None or _lock_pid(p) is None:
        try:
            with open(p + ".lock/pid") as _f: _lp = _f.read().strip()
            if _lp.isdigit() and int(_lp) != pid and alive(int(_lp), 1): sys.exit()
        except OSError: pass
    _child = rec.get("child")
    if not _child:
        try:
            with open(p + ".child") as _f: _cp = _f.read().split()
            if len(_cp) == 2 and _cp[0] == str(pid) and _cp[1].isdigit(): _child = int(_cp[1])
        except (OSError, ValueError): pass
    if _child:
        # Stop by process group; before timeout has made the child a group
        # leader the group does not exist yet (ESRCH): signal the pid itself.
        def _stop(sig):
            try: os.killpg(_child, sig)
            except ProcessLookupError:
                try: os.kill(_child, sig)
                except OSError: pass
            except OSError: pass
        _stop(signal.SIGTERM)
        _dl = time.time() + 10
        while time.time() < _dl:
            try: os.kill(_child, 0)
            except OSError: break
            time.sleep(0.2)
        _stop(signal.SIGKILL)
    _mis = [k for k in ("try", "holds", "held_secs") if k not in rec] if rec.get("state") == "ending" else []
    _held = rec.get("held_secs")
    if _held is None: _held = 0
    _hs = rec.get("hold_start")
    if _hs is not None:
        try:
            _el = int(time.time()) - int(_hs)
            _cap = rec.get("hold_cap")
            if _cap is not None: _el = min(_el, int(_cap))
            _held = int(_held) + max(_el, 0)
        except (TypeError, ValueError): pass
    if _mis:
        try:
            with open(p + ".model", "a") as _mf:
                _mf.write("watcher: ending mark missing %s; defaulted in .stop\n" % ",".join(_mis))
        except OSError: pass
    finalize(p, pid, started, 137, "killed", "KILL", rec.get("try") if "try" in rec else 1, rec.get("holds") if "holds" in rec else 0, _held, extract, True)
'
SIGTAB_TERM="HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2"
SIGTAB_FAULT="ILL TRAP EMT FPE BUS SEGV SYS"
SIGTAB_STOP="TSTP TTIN TTOU"
SIGTAB_DISCARD="URG CONT CHLD IO WINCH INFO"
SIGTAB_ALL="$SIGTAB_TERM $SIGTAB_FAULT $SIGTAB_STOP $SIGTAB_DISCARD KILL STOP"
export PIRUN_SIGTAB_ALL="$SIGTAB_ALL"
sig_num() { kill -l "$1" 2>/dev/null; }
STARTED=${_CARRIED_STARTED:-}; CHILD= INGAP= SPAWNPREV= BG= SLOT= SIGQ= DONE= DONEFLAG= ONRUN= FINRC= REPORTRIED= k=1 USED=0 HOLDS=0 HELD=0 HSTART= HCAP=0
if [ -z "$STARTED" ]; then STARTED=$(date -u +%Y-%m-%dT%H:%M:%SZ); fi
# The deferred startup trap was installed above, before arg parsing.
rec() { PIRUN_IGNORE_SIGS="$SIGTAB_TERM" python3 -I -B -c "$PY" "$1" "$OUT" $$ "$STARTED" "${@:2}"; }
fin_ending() { PIRUN_IGNORE_SIGS="$SIGTAB_TERM" python3 -I -B -c "$PY" ending "$OUT" $$ "$STARTED" "$1" "$2" "$3" "$k" "$HOLDS" "$HELD" "${4-}" 0; }
fin_commit() { PIRUN_IGNORE_SIGS="$SIGTAB_TERM" python3 -I -B -c "$PY" finalize "$OUT" $$ "$STARTED" "$1" "$2" "$3" "$k" "$HOLDS" "$HELD" "${4-}" 0; }
fin() {  # fin RC REASON SIGNAL REPORT: FINSTAGE=ending or FINSTAGE=commit runs one stage; unset runs both
  case ${FINSTAGE:-} in
    ending) fin_ending "$@";;
    commit) fin_commit "$@";;
    *) fin_ending "$@"; fin_commit "$@";;
  esac
}
usage_failed() { echo "pirun: $1" > "$OUT.stderr"; DONE=1; DONEFLAG=1; fin 2 launch-failed "" "$REPORT"; trap - EXIT; exit 2; }
# Stale-dir decisions (pid_gone/dir_old/reap) sit above the --out lock:
# the lock takeover goes through reap, and reap reads the parsed
# PISLOTGRACE, so the default-group parses come before the lock too.
env_num PIREPORTTO 300 default; [ "$PIREPORTTO" -ge 1 ] || PIREPORTTO=300; export PIREPORTTO
env_num PISLOTGRACE 5 default; export PISLOTGRACE
env_num PIMAXRESUME 2 default; export PIMAXRESUME
pid_gone() { # pid_gone PID: true only on ESRCH ("No such process"); EPERM etc means alive
  local _m; case $1 in ''|*[!0-9]*) return 0;; esac
  _m=$(LC_ALL=C kill -0 "$1" 2>&1) && return 1
  case $_m in *"No such process"*) return 0;; *) return 1;; esac
}
dir_old() { # dir_old DIR SECS: true when DIR mtime is older than SECS (Linux stat -c %Y, macOS stat -f %m)
  local _mt _now; _mt=$(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null); _now=$(date +%s)
  case $_mt in ''|*[!0-9-]*) return 1;; esac; [ $((_now-_mt)) -gt "$2" ]
}
reap() { # reap DIR: decide maybe-stale from DIR/pid, then under guard DIR/.reap.<name> re-read and remove only if still stale
  local _d=$1 _g _p
  [ -d "$_d" ] || return 0
  _p=$(cat "$_d/pid" 2>/dev/null)
  case $_p in
    ''|*[!0-9]*) dir_old "$_d" "$PISLOTGRACE" || return 0 ;;
    *) pid_gone "$_p" || return 0 ;;
  esac
  _g="$(dirname "$_d")/.reap.$(basename "$_d")"
  if ! mkdir "$_g" 2>/dev/null; then
    dir_old "$_g" "$PISLOTGRACE" && rmdir "$_g" 2>/dev/null
    return 0
  fi
  _p=$(cat "$_d/pid" 2>/dev/null)
  case $_p in
    ''|*[!0-9]*) dir_old "$_d" "$PISLOTGRACE" && rm -rf "$_d" ;;
    *) pid_gone "$_p" && rm -rf "$_d" ;;
  esac
  rmdir "$_g" 2>/dev/null
  return 0
}
# Reused --out (D5): make OUT absolute, check its directory, take the lock, clear the earlier run's per-run
# outputs, and only then validate. A validation failure with the lock held writes .stderr/.stop/.exit 2 and
# removes the lock; a usage failure with no --out stays on stderr only, and --help writes nothing.
QUEUED=
if [ -n "$OUT" ]; then
  abs_v OUT "$OUT"
  QUEUED=1
  if [ "$_REEXEC_PASS" = 2 ]; then
    # Pass 2: the lock and the watcher were taken in pass 1 before the
    # re-exec. Take neither again and clear nothing: only check the lock
    # pid file still names this pid (os.execv kept it). Touch nothing and
    # exit 125 when it does not.
    _lp=; read -r _lp < "$OUT.lock/pid" 2>/dev/null || _lp=
    [ "$_lp" = "$$" ] || { echo "pirun: lock pid is not this pirun (pass 2)" >&2; QUEUED=; DONEFLAG=1; trap - EXIT; exit 125; }
  elif [ -d "${OUT%/*}" ] || [ -z "${OUT%/*}" ]; then
    : # pass 1 dir check and lock below
  else
    echo "pirun: --out directory does not exist: ${OUT%/*}" >&2; QUEUED=; DONEFLAG=1; trap - EXIT; exit 125
  fi
  if [ "$_REEXEC_PASS" = 1 ] && ! mkdir "$OUT.lock" 2>/dev/null; then
    reap "$OUT.lock"
    if ! mkdir "$OUT.lock" 2>/dev/null; then
      _p=; read -r _p < "$OUT.lock/pid" 2>/dev/null || _p=
      case $_p in ''|*[!0-9]*) echo "pirun: cannot lock $OUT.lock" >&2;; *) echo "pirun: another pirun (pid $_p) is using --out $OUT" >&2;; esac
      QUEUED=; DONEFLAG=1; trap - EXIT; exit 125
    fi
  fi
  abs_v REPORT "$REPORT"
  if [ "$_REEXEC_PASS" = 1 ]; then
  echo $$ > "$OUT.lock/pid"
  # SIGKILL watcher: started right after writing the lock pid, before anything
  # else. The watcher parent clears the previous run's records and only then
  # forks the detached watcher; this shell call waits for that parent to exit,
  # which is the handshake that the clear is done and the watcher is live, so
  # a SIGKILL from the fork on is always covered. The wait comes first and the
  # loop repeats only while the parent lives (a trapped signal interrupts wait
  # with a status above 128), so a parent already gone and reaped still yields
  # its real status (a failed or killed parent is 125 launch-failed). Once the
  # parent is gone one more wait reads its saved status: the wait that ended
  # the loop may have been cut short by a trapped signal whose handler ran
  # while the parent exited, and that 128+n is not the parent's status. A SIGKILL before the fork
  # (while the parent is still starting or clearing) can still leave the
  # previous run's .exit/.stop in place; the _committed fence then stops
  # them counting as this run's commit, and the detached watcher (default
  # dispositions restored) still finishes the killed run once clear. The
  # parent runs in its own process group until it has cleared and forked, so
  # a group signal in that window misses it and reaches pirun alone
  # (deferred above) and is replayed after the clear; no fork between the
  # trap install and this call can empty a value here. The
  # PIREPORTTO/PISLOTGRACE/PIMAXRESUME parse above moved before the lock so
  # the watcher inherits the parsed values. It stands down when pirun ends
  # normally (.stop already ended).
  # No --out: no watcher.
  set -m; ( exec python3 -I -B -c "$PY" watch "$OUT" $$ "$STARTED" "$REPORT" ) </dev/null >/dev/null 2>&1 & _w=$!; set +m
  _wrc=0; while :; do wait "$_w" 2>/dev/null; _wrc=$?; kill -0 "$_w" 2>/dev/null || break; done; wait "$_w" 2>/dev/null; _wrc=$?
  if [ "$_wrc" -ne 0 ]; then echo "pirun: watcher failed to start for $OUT" > "$OUT.stderr"; rm -f "$OUT.report.md" "$OUT.events.jsonl" 2>/dev/null; DONEFLAG=1; fin 125 launch-failed "" "$REPORT"; trap - EXIT; exit 125; fi
  _paths_slots=$(abs "${PISLOTS:-$HOME/.local/state/pirun/slots}"); _paths_state=$(abs "${PISTATE:-$HOME/.local/state/pirun}"); _paths_holds=$(abs "${PIHOLDS:-$HOME/.local/state/pirun/holds}")
  { echo "PISLOTS=$_paths_slots"; echo "PISTATE=$_paths_state"; echo "PIHOLDS=$_paths_holds"; } > "$OUT.paths" 2>/dev/null || true
  unset _paths_slots _paths_state _paths_holds
  fi
fi
# The python re-exec comes after the lock and the watcher (pass 1) and
# before validation, so a signal during the python step is recorded by the
# watcher as 137, killed, KILL. STARTED and any deferred signal caught by
# pass 1's trap are carried in the environment and unset again in pass 2
# (above), so pi never sees them. With no --out, pass 1 needs no lock or
# watcher and re-execs here as before. Pass 2 skips this block.
if [ "$_REEXEC_PASS" = 1 ]; then
  if [ -n "$SIGP" ]; then _CARRIED_SIG=$SIGP; fi
  PIRUN_REEXEC=1 PIRUN_STARTED="$STARTED" PIRUN_REEXEC_SIG="$_CARRIED_SIG" PIRUN_ENVNOTES="$_ENV_NOTES" exec python3 -I -B -c 'import os,signal,sys
for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGPIPE, getattr(signal, "SIGXFSZ", None)):
    if s is not None: signal.signal(s, signal.SIG_DFL)
os.execv(sys.argv[1], sys.argv[1:])' "$BASH" "$0" "${ORIGARGS[@]}"
fi
unset _REEXEC_PASS _CARRIED_STARTED _CARRIED_ENVNOTES
if [ -n "$_ENV_NOTES" ]; then if [ -n "$OUT" ]; then printf '%s\n' "$_ENV_NOTES" >> "$OUT.model"; else printf '%s\n' "$_ENV_NOTES" >&2; fi; _ENV_NOTES=; fi
[ -n "$_CARRIED_SIG" ] && SIGP=$_CARRIED_SIG; unset _CARRIED_SIG
if [ -n "$PARSEERR" ]; then usage "$PARSEERR"; fi
for v in OUT TO SB WD AD MODEL TH; do [ -n "${!v}" ] || usage "missing a required option ($v)"; done
[ -n "$HAVEPROMPT" ] || usage "missing --prompt"
for v in TO TRIES WAIT HOLD HOLDPAD MAXHOLD; do case ${!v} in ''|*[!0-9]*) usage "$v must be a whole number";; esac; done
for v in TO TRIES WAIT HOLD HOLDPAD MAXHOLD; do eval "$v=\$((10#\$$v))"; done
[ "$TO" -ge 1 ] || usage "--timeout must be at least 1"
[ "$HOLD" -ge 1 ] || usage "--hold must be at least 1"
[ "$TRIES" -ge 1 ] || usage "--tries must be at least 1"
SB=$(abs "$SB"); WD=$(abs "$WD"); AD=$(abs "$AD"); case $PIBIN in */*) PIBIN=$(abs "$PIBIN");; esac
EXTRA=("$@")
HOLDX=$HOLDON   # an explicit --hold-on (the .model "try K" format depends on it)
[ -z "$HOLDON" ] && [ "${PIHOLDDEFAULT:-1}" != 0 ] && HOLDON='"finalError":"(429.*resets at|503.*all targets were skipped)'
FH= PIARGS=() LEAN=()
for a in "${EXTRA[@]}"; do if [ "$a" = --freehand ]; then FH=1; else PIARGS+=("$a"); fi; done
if [ "${PILEAN:-1}" != 0 ]; then
  for f in --no-skills --offline --no-context-files; do
    have=0; for a in "${PIARGS[@]}"; do [ "$a" = "$f" ] && have=1; done; [ $have = 0 ] && LEAN+=("$f")
  done
fi


PISLOTS=$(abs "${PISLOTS:-$HOME/.local/state/pirun/slots}")
PISTATE=$(abs "${PISTATE:-$HOME/.local/state/pirun}")
mkdir -p "$PISTATE" 2>/dev/null || { echo "pirun: cannot create state dir $PISTATE" > "$OUT.stderr"; DONEFLAG=1; fin 125 launch-failed "" "$REPORT"; trap - EXIT; exit 125; }
for v in PIPOOLSTART PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PICPUHI PICPULO PICPUWIN PICPUSTEP PISTARTS PIWAIT; do
  case $v in
    PIPOOLSTART) env_num "$v" 3 refuse;; PIPOOLMAX) env_num "$v" 12 refuse;;
    PIPOOLSTEP) env_num "$v" 300 refuse;; PIPOOLIDLE) env_num "$v" 3600 refuse;;
    PICPUHI) env_num "$v" 80 refuse;; PICPULO) env_num "$v" 70 refuse;;
    PICPUWIN) env_num "$v" 180 refuse;; PICPUSTEP) env_num "$v" 15 refuse;;
    PISTARTS) env_num "$v" 2 refuse;; PIWAIT) env_num "$v" 20 refuse;;
  esac
done
[ "$PIPOOLSTART" -ge 1 ] || PIPOOLSTART=1; [ "$PIPOOLMAX" -ge "$PIPOOLSTART" ] || PIPOOLMAX=$PIPOOLSTART
[ "$PISTARTS" -ge 1 ] || PISTARTS=1
[ "$PIWAIT" -ge 1 ] || PIWAIT=1
[ "$PICPUWIN" -gt "$PIRETAIN" ] && usage "PICPUWIN must be at most 86400"
[ "$PICPUSTEP" -gt "$PIRETAIN" ] && usage "PICPUSTEP must be at most 86400"
if [ -n "${PIHARDCAP:-}" ]; then env_num PIHARDCAP 0 refuse; [ "$PIHARDCAP" -ge 1 ] || PIHARDCAP=1; fi
pool_of() {  # pool_of MODEL: the quota pool a model belongs to (PIPOOLS file "GLOB POOL" lines first)
  local m=${1#omniroute/} pat pool
  if [ -n "${PIPOOLS:-}" ] && [ -r "$PIPOOLS" ]; then
    while read -r pat pool || [ -n "$pat" ]; do case $pat in ''|\#*) continue;; esac; case $m in $pat) printf '%s' "$pool"; return;; esac; done < "$PIPOOLS"
  fi
  case $m in *ember-1.1-free*|*muse-ember*|muse-code/*ember*) printf ember; return;; esac
  printf '%s' "$m" | tr -c 'A-Za-z0-9._-' '_'
}
POOL=$(pool_of "$MODEL")
lk() {  # lk DIR: mkdir lock + pid write are one deferred-signal section; taken over via reap once owner gone; 1 when DIR cannot be made on 20 tries with DIR absent
  local i=0 miss=0 _own=0 _ok=1
  [ -n "$SIGQ" ] || { _own=1; SIGQ=1; }
  while ! mkdir "$1" 2>/dev/null; do
    [ $_own = 1 ] && sig_replay
    if [ -d "$1" ]; then miss=0; else miss=$((miss+1)); [ $miss -ge 20 ] && { [ $_own = 1 ] || SIGQ=1; _ok=0; break; }; fi
    i=$((i+1))
    if [ $i -ge 50 ]; then reap "$1"; i=0; fi
    sleep 0.1
    [ $_own = 1 ] && SIGQ=1
  done
  if [ $_ok = 1 ]; then echo $$ > "$1/pid"; fi
  if [ $_own = 1 ]; then sig_replay; else SIGQ=1; fi
  [ $_ok = 1 ]
}
ulk() { rm -rf "$1"; }
PSF=$PISTATE/pools/$POOL
pstate_read() {  # sets PCAP PINC PERR PSEEN from the pool's AIMD-t state ("cap last_increase last_error last_seen")
  local t; t=$(date +%s); PCAP=$PIPOOLSTART PINC=$t PERR=0 PSEEN=$t
  [ -f "$PSF" ] && read -r PCAP PINC PERR PSEEN < "$PSF" 2>/dev/null
  for v in PCAP PINC PERR PSEEN; do case ${!v} in ''|*[!0-9]*) eval $v=$t;; esac; done
  case $PCAP in ''|*[!0-9]*|0) PCAP=$PIPOOLSTART;; esac
}
pstate_write() { printf '%s %s %s %s\n' "$PCAP" "$PINC" "$PERR" "$PSEEN" > "$PSF.tmp.$$" && mv -f "$PSF.tmp.$$" "$PSF"; }
pool_halve() {  # a retry-class error (overload): halve the pool's limit, and no growth for PIPOOLSTEP
  mkdir -p "$PISTATE/pools"
  if ! lk "$PSF.lock"; then echo "pool state not updated: cannot take lock $PSF.lock $(now)" >> "$OUT.model"; return 0; fi
  pstate_read
  PCAP=$((PCAP/2)); [ "$PCAP" -ge 1 ] || PCAP=1; PERR=$(date +%s); pstate_write; ulk "$PSF.lock"
}
pool_err() {  # a quota or capacity hold: no growth for PIPOOLSTEP (holds, not the limit, handle quota)
  mkdir -p "$PISTATE/pools"
  if ! lk "$PSF.lock"; then echo "pool state not updated: cannot take lock $PSF.lock $(now)" >> "$OUT.model"; return 0; fi
  pstate_read; PERR=$(date +%s); pstate_write; ulk "$PSF.lock"
}
slots_count() {  # prints "in_pool total" live slots in PISLOTS (a slot whose owner is gone is reclaimed)
  local d n=0 t=0
  for d in "$PISLOTS"/s*; do
    [ -d "$d" ] || continue
    reap "$d"
    [ -d "$d" ] || continue
    t=$((t+1)); [ "$(cat "$d/pool" 2>/dev/null)" = "$POOL" ] && n=$((n+1))
  done
  echo "$n $t"
}
cpu_sample() {  # cpu_sample: busy % of all cores now (PICPUCMD for tests; top on macOS; /proc/stat on Linux)
  if [ -n "${PICPUCMD:-}" ]; then eval "$PICPUCMD" 2>/dev/null; return; fi
  case $(uname -s) in
    Darwin) top -l 2 -n 0 -s 1 2>/dev/null | awk '/CPU usage/{for(i=2;i<=NF;i++) if($i ~ /^idle/) v=$(i-1)} END{gsub("%","",v); if(v=="") print 0; else printf "%.1f\n", 100-v}';;
    *) python3 -I -B -c '
import time
def r():
    with open("/proc/stat") as f: v = [int(x) for x in f.readline().split()[1:]]
    return sum(v), v[3] + (v[4] if len(v) > 4 else 0)
a, ai = r(); time.sleep(1); b, bi = r()
print("%.1f" % (100.0 * (1 - (bi - ai) / max(1, b - a))))' 2>/dev/null || echo 0;;
  esac
}
cpu_avg() {  # cpu_avg: refresh the shared samples when the newest is PICPUSTEP old, set CPUAVG to the PICPUWIN average (0 when the samples cannot be read; runs in-process, no output); 1 only when cpu.lock cannot be taken (nothing held), else 0 with cpu.lock held for cpu_open to release
  local f=$PISTATE/cpu.samples t last v
  mkdir -p "$PISTATE"; lk "$PISTATE/cpu.lock" || return 1; t=$(date +%s)
  last=$(tail -1 "$f" 2>/dev/null | cut -d' ' -f1); case $last in ''|*[!0-9]*) last=0;; esac
  if [ $((t-last)) -ge "$PICPUSTEP" ]; then v=$(cpu_sample); case $v in ''|*[!0-9.]*) v=0;; esac; echo "$t $v" >> "$f"; fi
  [ -f "$f" ] && { awk -v t="$t" -v r="$PIRETAIN" '$1 > t-r' "$f" > "$f.tmp.$$" 2>/dev/null && mv -f "$f.tmp.$$" "$f" || rm -f "$f.tmp.$$"; }
  CPUAVG=$(awk -v t="$t" -v w="$PICPUWIN" '$1 > t-w {s+=$2; n++} END{if(n) printf "%.0f\n", s/n; else print 0}' "$f" 2>/dev/null)
  case $CPUAVG in ''|*[!0-9]*) CPUAVG=0;; esac
  return 0
}
cpu_open() {  # cpu_open: 0 when new runs may start; closes at >= PICPUHI, reopens below PICPULO (state in PISTATE/cpu.gate); 2 when cpu.lock cannot be taken; the gate read/decide/mv runs under cpu.lock (released just after the mv)
  local g
  cpu_avg || return 2
  g=$(cat "$PISTATE/cpu.gate" 2>/dev/null); [ -n "$g" ] || g=open
  if [ "$CPUAVG" -ge "$PICPUHI" ]; then g=closed; elif [ "$CPUAVG" -lt "$PICPULO" ]; then g=open; fi
  echo $g > "$PISTATE/cpu.gate.tmp.$$" && mv -f "$PISTATE/cpu.gate.tmp.$$" "$PISTATE/cpu.gate"
  ulk "$PISTATE/cpu.lock"
  [ $g = open ]
}
start_ok() {  # start_ok: at most PISTARTS new runs per PICPUSTEP seconds Mac-wide; records this start; 2 when starts.lock cannot be taken (PSF.lock released); 3 when a pool hold appeared during the waits (admission re-validation, before the stamp)
  local f=$PISTATE/starts t n _pe _rn _rtot _sn
  if ! lk "$PISTATE/starts.lock"; then ulk "$PSF.lock"; return 2; fi
  if [ -n "$HOLDON" ] && [ -f "$POOLFILE" ]; then
    _pe=$(cat "$POOLFILE" 2>/dev/null); case $_pe in ''|*[!0-9-]*) _pe=;; esac
    if [ -n "$_pe" ] && [ "$_pe" -gt "$(date +%s)" ]; then ulk "$PISTATE/starts.lock"; return 3; fi
  fi
  [ "$(cat "$PISTATE/cpu.gate" 2>/dev/null)" = closed ] && { ulk "$PISTATE/starts.lock"; return 4; }
  _rc=$(slots_count); _rn=${_rc% *}; _rtot=${_rc#* }
  if [ "$_rn" -ge "$PCAP" ]; then ulk "$PISTATE/starts.lock"; REASON_N=$_rn; REASON_TOT=$_rtot; return 5; fi
  if [ -n "${PIHARDCAP:-}" ] && [ "$_rtot" -ge "$PIHARDCAP" ]; then ulk "$PISTATE/starts.lock"; REASON_N=$_rn; REASON_TOT=$_rtot; return 6; fi
  t=$(date +%s); _sn=$(awk -v t="$t" -v s="$PICPUSTEP" '$1 > t-s {n++} END{print n+0}' "$f" 2>/dev/null); case $_sn in ''|*[!0-9]*) _sn=0;; esac
  if [ "$_sn" -ge "$PISTARTS" ]; then ulk "$PISTATE/starts.lock"; return 7; fi
  [ -f "$f" ] && { awk -v t="$t" -v r="$PIRETAIN" '$1 > t-r' "$f" > "$f.tmp.$$" 2>/dev/null && mv -f "$f.tmp.$$" "$f" || rm -f "$f.tmp.$$"; }
  n=$(awk -v t="$t" -v s="$PICPUSTEP" '$1 > t-s {n++} END{print n+0}' "$f" 2>/dev/null); case $n in ''|*[!0-9]*) n=0;; esac
  if [ "$n" -lt "$PISTARTS" ]; then echo "$t" >> "$f"; ulk "$PISTATE/starts.lock"; return 0; fi
  ulk "$PISTATE/starts.lock"; return 1
}
launch_failed() { echo "pirun: $2" > "$OUT.stderr"; finish $1 launch-failed ""; exit $1; }
slot_take() {  # wait for the CPU gate and room in the pool (AIMD-t), then take a slot
  local gate_reason= gate_lastlog= t c n tot i d ok _held_before
  mkdir -p "$PISLOTS" 2>/dev/null || launch_failed 125 "cannot create slot dir $PISLOTS"
  mkdir -p "$PISTATE/pools" 2>/dev/null || launch_failed 125 "cannot create state dir $PISTATE/pools"
  while :; do
    _held_before=$HELD; pool_wait; [ "$HELD" != "$_held_before" ] && gate_lastlog=
    _gaterc=0; cpu_open; _gaterc=$?
    if [ $_gaterc = 2 ]; then launch_failed 125 "cannot take lock $PISTATE/cpu.lock"; fi
    if [ $_gaterc != 0 ]; then
      gate_reason=cpu
      if [ "$gate_reason" != "$gate_lastlog" ]; then echo "cpu hold busy=${CPUAVG}% hi=$PICPUHI lo=$PICPULO $(now)" >> "$OUT.model"; gate_lastlog=$gate_reason; fi
      sleep "$PIWAIT" & BG=$!; wait $BG; BG=; continue
    fi
    ok=0; _hclock=0
    lk "$PSF.lock" || launch_failed 125 "cannot take lock $PSF.lock"
    if [ -n "${PIHARDCAP:-}" ]; then lk "$PISTATE/hardcap.lock" || { ulk "$PSF.lock"; launch_failed 125 "cannot take lock $PISTATE/hardcap.lock"; }; _hclock=1; fi
    pstate_read; t=$(date +%s)
    [ $((t-PSEEN)) -gt "$PIPOOLIDLE" ] && { PCAP=$PIPOOLSTART; PINC=$t; }
    c=$(slots_count); n=${c% *}; tot=${c#* }
    if [ "$n" -gt 0 ] && [ $((t-PINC)) -ge "$PIPOOLSTEP" ] && [ $((t-PERR)) -ge "$PIPOOLSTEP" ] && [ "$PCAP" -lt "$PIPOOLMAX" ]; then
      PCAP=$((PCAP+1)); PINC=$t
    fi
    [ "$PCAP" -gt "$PIPOOLMAX" ] && PCAP=$PIPOOLMAX
    PSEEN=$t; pstate_write
    gate_reason=
    if [ "$n" -lt "$PCAP" ] && { [ -z "${PIHARDCAP:-}" ] || [ "$tot" -lt "$PIHARDCAP" ]; }; then
      start_ok; _startrc=$?
      if [ $_startrc = 2 ]; then [ $_hclock = 1 ] && ulk "$PISTATE/hardcap.lock"; launch_failed 125 "cannot take lock $PISTATE/starts.lock"; fi
      if [ $_startrc = 3 ]; then [ $_hclock = 1 ] && ulk "$PISTATE/hardcap.lock"; ulk "$PSF.lock"; continue; fi
      if [ $_startrc = 4 ]; then gate_reason=cpu; fi
      if [ $_startrc = 5 ]; then gate_reason=pool; n=$REASON_N; tot=$REASON_TOT; fi
      if [ $_startrc = 6 ]; then gate_reason=hardcap; n=$REASON_N; tot=$REASON_TOT; fi
      if [ $_startrc = 0 ]; then
        i=1; while :; do d=$PISLOTS/s$i; SIGQ=1; if mkdir "$d" 2>/dev/null; then SLOT=$d; echo $$ > "$d/pid"; sig_replay; echo "$POOL" > "$d/pool"; break; fi; if [ ! -e "$d" ]; then sig_replay; [ $_hclock = 1 ] && ulk "$PISTATE/hardcap.lock"; ulk "$PSF.lock"; launch_failed 125 "cannot create slot dir $d"; fi; sig_replay; i=$((i+1)); done
        ok=1
      elif [ $_startrc != 4 ] && [ $_startrc != 5 ] && [ $_startrc != 6 ] && [ $_startrc != 7 ]; then
        gate_reason=starts
      fi
      if [ $_startrc = 7 ]; then gate_reason=starts; fi
    elif [ "$n" -ge "$PCAP" ]; then
      gate_reason=pool
    else
      gate_reason=hardcap
    fi
    [ $_hclock = 1 ] && ulk "$PISTATE/hardcap.lock"
    ulk "$PSF.lock"
    [ $ok = 1 ] && return 0
    if [ -n "$gate_reason" ] && [ "$gate_reason" != "$gate_lastlog" ]; then
      case $gate_reason in
        pool) echo "pool wait $POOL cap=$PCAP running=$n $(now)" >> "$OUT.model";;
        hardcap) echo "hardcap wait cap=$PIHARDCAP running=$tot $(now)" >> "$OUT.model";;
        starts) echo "starts wait max=$PISTARTS per=${PICPUSTEP}s $(now)" >> "$OUT.model";;
        cpu) echo "cpu hold busy=${CPUAVG}% hi=$PICPUHI lo=$PICPULO $(now)" >> "$OUT.model";;
      esac
      gate_lastlog=$gate_reason
    fi
    sleep "$PIWAIT" & BG=$!; wait $BG; BG=
  done
}
slot_free() { [ -n "$SLOT" ] && [ "$(cat "$SLOT/pid" 2>/dev/null)" = $$ ] && rm -rf "$SLOT"; SLOT=; }
iso_of_epoch() { python3 -I -B -c 'import datetime,sys; print(datetime.datetime.fromtimestamp(int(sys.argv[1]),datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }
held_add() {  # add the time held since HSTART to HELD, never more than the hold scheduled (HCAP): an overshooting sleep on a loaded host is not held time
  local el=$(($(date +%s)-HSTART)); [ $el -gt $HCAP ] && el=$HCAP; [ $el -lt 0 ] && el=0
  HELD=$((HELD+el)); HSTART=
}
hold_sleep() {  # hold_sleep SECS [TARGET_EPOCH]: sleep while holding, counting the scheduled time in HELD (a signal ends via onsig)
  [ "$1" -gt 0 ] || return 0
  HSTART=$(date +%s); local target=${2:-$((HSTART+$1))} left
  HCAP=$1; [ $((target-HSTART)) -gt $HCAP ] && HCAP=$((target-HSTART))
  rec running $k "" "" "$HOLDS" "$HELD" "$HSTART" "$HCAP"
  sleep "$1" & BG=$!; wait $BG; BG=
  left=$((target-$(date +%s)))
  [ $left -gt 0 ] && { sleep $left & BG=$!; wait $BG; BG=; }
  held_add
}
reset_epoch() {  # reset_epoch FILE: epoch of "resets at <ISO>" in a finalError in FILE, empty if none
  python3 -I -B -c '
import json, re, sys, datetime
pat = re.compile(r"resets at ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z)")
try:
    with open(sys.argv[1], errors="replace") as f:
        for line in f:
            try: e = json.loads(line)
            except ValueError: continue
            if isinstance(e, dict) and e.get("finalError"):
                m = pat.search(str(e["finalError"]))
                if m:
                    print(int(datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()))
                    sys.exit(0)
except OSError: pass
' "$1" 2>/dev/null
}
final_code() {  # final_code FILE: the leading three digits of the last finalError in FILE, empty if none
  python3 -I -B -c '
import json, re, sys
code = ""
try:
    with open(sys.argv[1], errors="replace") as f:
        for line in f:
            try: e = json.loads(line)
            except ValueError: continue
            if isinstance(e, dict) and e.get("finalError"):
                m = re.match(r"\s*([0-9]{3})", str(e["finalError"]))
                code = m.group(1) if m else ""
except OSError: pass
print(code)
' "$1" 2>/dev/null
}
PIHOLDS=$(abs "${PIHOLDS:-$HOME/.local/state/pirun/holds}")
[ -n "${PIHEAVYDIR:-}" ] && { PIHEAVYDIR=$(abs "$PIHEAVYDIR"); export PIHEAVYDIR; }
POOLFILE=$PIHOLDS/$POOL
pool_write() {  # pool_write EPOCH|clear: move the pool hold to EPOCH if later, atomically; never earlier; clear removes the pool hold; the read/compare/mv (and the clear rm) run under PSF.lock (lk failure: write/clear anyway and log, never launch_failed)
  [ -n "$HOLDON" ] || return 0
  if [ "$1" = clear ]; then  # success clear, exactly the old main-flow clear: under PSF.lock rm the hold; lk failure logs and rms anyway
    mkdir -p "$PISTATE/pools" 2>/dev/null
    if lk "$PSF.lock"; then rm -f "$POOLFILE" 2>/dev/null; ulk "$PSF.lock"; else echo "pool hold clear without lock $(now)" >> "$OUT.model"; rm -f "$POOLFILE" 2>/dev/null; fi
    return 0
  fi
  mkdir -p "$PIHOLDS" 2>/dev/null || return 0
  mkdir -p "$PISTATE/pools" 2>/dev/null
  local locked=1 cur=0 tmp
  if lk "$PSF.lock"; then locked=1; else locked=0; echo "pool hold write without lock $(now)" >> "$OUT.model"; fi
  [ -f "$POOLFILE" ] && cur=$(cat "$POOLFILE" 2>/dev/null)
  case $cur in ''|*[!0-9-]*) cur=0;; esac
  if [ "$1" -gt "$cur" ]; then
    tmp=$POOLFILE.tmp.$$
    { printf '%s\n' "$1" > "$tmp" && mv -f "$tmp" "$POOLFILE"; } 2>/dev/null || rm -f "$tmp" 2>/dev/null
  fi
  [ $locked = 1 ] && ulk "$PSF.lock"
  return 0
}
pool_wait() {  # pool_wait: before a try, wait out the pool hold, re-reading it every --hold s (a success clears it)
  local end_e now_e wait_e logged=0
  [ -n "$HOLDON" ] || return 0
  while :; do
    [ -f "$POOLFILE" ] || return 0
    end_e=$(cat "$POOLFILE" 2>/dev/null)
    case $end_e in ''|*[!0-9-]*) return 0;; esac
    now_e=$(date +%s); wait_e=$((end_e-now_e))
    [ $wait_e -gt 0 ] || return 0
    if [ $wait_e -gt $((MAXHOLD-HELD)) ]; then finish 75 capacity-exhausted ""; exit 75; fi
    [ $logged = 0 ] && { echo "pool hold until $(iso_of_epoch $end_e); waiting $(now)" >> "$OUT.model"; logged=1; }
    rec running $k "" "" "$HOLDS" "$HELD"
    [ $wait_e -gt "$HOLD" ] && [ "$HOLD" -gt 0 ] && wait_e=$HOLD
    hold_sleep $wait_e
  done
}
final_lines() {  # final_lines FILE: only the event lines that report how a failed try ended (A1: never tool output or a retry that later succeeded)
  python3 -I -B -c '
import json, sys
try:
    with open(sys.argv[1], errors="replace") as f: lines = f.read().splitlines()
except OSError: sys.exit()
stop = None
for line in lines:
    try: e = json.loads(line)
    except ValueError: continue
    if isinstance(e, dict) and e.get("type") == "message_end" and isinstance(e.get("message"), dict) and e["message"].get("role") == "assistant":
        stop = e["message"].get("stopReason")
if stop == "stop" and sys.argv[2] == "0": sys.exit()
for line in lines:
    try: e = json.loads(line)
    except ValueError: continue
    if not isinstance(e, dict): continue
    m = e.get("message")
    if e.get("finalError") or (e.get("type") == "message_end" and isinstance(m, dict) and m.get("stopReason") == "error"):
        print(line)
' "$1" "$2" 2>/dev/null
}

now_ms() { python3 -I -B -c 'import time; print(int(time.time()*1000))'; }
is_timed_out() {  # is_timed_out RC T1_MS T0_MS: TIMEDOUT=1 iff RC is 124/137 and (T1_MS-T0_MS) >= TO*1000 (elapsed milliseconds); else 0
  TIMEDOUT=0
  if [ "$1" = 124 ] || [ "$1" = 137 ]; then
    if [ $(($2-$3)) -ge $((TO*1000)) ]; then TIMEDOUT=1; fi
  fi
}
finish() {  # finish RC REASON SIGNAL: ending (release, report, .stop), then DONE, then the commit (.exit, PREFIX.lock)
  [ -n "$DONE" ] && return
  local _rep=$REPORT; [ -n "$REPORTRIED" ] && _rep=; REPORTRIED=1
  FINSTAGE=ending fin "$1" "$2" "$3" "$_rep"; FINRC=$1; DONE=1; SLOT=
  FINSTAGE=commit fin "$1" "$2" "$3" "$_rep"
}
sig_replay() { SIGQ=; if [ -n "$SIGP" ]; then set -- $SIGP; SIGP=; onsig "$1" "$2"; fi; }
onsig() {  # onsig NAME NUMBER: stop pi (its whole process group), wait up to 10 s, then kill it
  if [ -n "$SIGQ" ]; then [ -n "$SIGP" ] || SIGP="$1 $2"; return 0; fi
  [ -n "$ONRUN" ] && return 0; ONRUN=1
  [ -n "$HSTART" ] && held_add
  [ -n "$BG" ] && kill $BG 2>/dev/null
  if [ -z "$CHILD" ] && [ -n "$INGAP" ] && [ "$!" != "$SPAWNPREV" ]; then CHILD=$!; fi
  if [ -n "$CHILD" ]; then
    kill -TERM -- -"$CHILD" 2>/dev/null || kill -TERM "$CHILD" 2>/dev/null
    local i=0; while kill -0 "$CHILD" 2>/dev/null && [ $i -lt 20 ]; do sleep 0.5; i=$((i+1)); done
    kill -KILL -- -"$CHILD" 2>/dev/null || kill -KILL "$CHILD" 2>/dev/null; wait "$CHILD" 2>/dev/null
  fi
  finish $((128+$2)) killed "$1"; exit ${FINRC:-$((128+$2))}
}
for _s in $SIGTAB_TERM; do trap "onsig $_s $(sig_num $_s)" "$_s"; done
sig_replay

rec running 1 "" "" "$HOLDS" "$HELD"
[ -n "${PICAP:-}" ] && echo "PICAP=$PICAP ignored: admission is per model pool and by CPU use (PIHARDCAP sets a hard cap) $(now)" >> "$OUT.model"
[ -r "$SB" ] || launch_failed 125 "cannot read sandbox profile $SB"
case $PIBIN in */*) _piexists=; [ -e "$PIBIN" ] && _piexists=1;; *) _piexists=; command -v "$PIBIN" > /dev/null 2>&1 && _piexists=1;; esac
if [ -z "$_piexists" ]; then launch_failed 127 "pi not found: $PIBIN"; fi
case $PIBIN in */*) [ -f "$PIBIN" ] && [ -x "$PIBIN" ] || launch_failed 126 "pi exists but cannot run: $PIBIN";; *) _pit=$(command -v "$PIBIN"); [ -n "$_pit" ] && [ -f "$_pit" ] && [ -x "$_pit" ] || launch_failed 126 "pi exists but cannot run: $PIBIN";; esac
[ -n "${PISESSROOT:-}" ] && PISESSROOT=$(abs "$PISESSROOT")
SELF=$0; while [ -L "$SELF" ]; do _l=$(readlink "$SELF"); case $_l in /*) SELF=$_l;; *) SELF=$(dirname "$SELF")/$_l;; esac; done
RDIR=$(cd "$(dirname "$SELF")" && pwd)
cd "$WD" 2>/dev/null || launch_failed 125 "cannot cd to $WD"
LPATH=$PATH
[ "${PIHEAVYPATH:-1}" != 0 ] && [ -d "$RDIR/shim" ] && LPATH=$RDIR/shim:$PATH   # heavy commands in lanes queue (piheavy.sh)
fp() { if git -C "$WD" rev-parse --git-dir > /dev/null 2>&1; then { git -C "$WD" rev-parse HEAD; git -C "$WD" status --porcelain; } 2>/dev/null | cksum; else echo none; fi; }
SESS=${PISESSROOT:-$AD/pirun-sessions}/$(basename "$OUT")-$(printf '%s' "$OUT" | cksum | cut -d" " -f1)   # under the agent dir: lane sandboxes can write there
mkdir -p "$(dirname "$SESS")" 2>/dev/null
RESUMES=0 NEXT=fresh FPEND=
CONT="You were interrupted by a provider error and this session is being continued. First run git status and git diff (if this is a git worktree) and check what is already done, then continue the original task from where you stopped. Do not redo finished steps."
while :; do
  rec running $k "" "" "$HOLDS" "$HELD"
  pool_wait
  slot_take
  rec running $k "" "$SLOT" "$HOLDS" "$HELD"
  if [ -n "$RETRY" ] || [ -n "$HOLDX" ]; then echo "slot $SLOT try $k $(now)" >> "$OUT.model"; else echo "slot $SLOT $(now)" >> "$OUT.model"; fi
  if [ "${PIRESUME:-1}" != 0 ]; then
    if [ $NEXT = resume ] && [ "$(fp)" != "$FPEND" ]; then echo "worktree changed since try $((k-1)); fresh rerun of the brief $(now)" >> "$OUT.model"; NEXT=fresh; fi
    if [ $NEXT = resume ]; then
      RESUMES=$((RESUMES+1)); SARGS=(--session-dir "$SESS" --continue); P=$CONT
      echo "try $k resumes the session (resume $RESUMES of $PIMAXRESUME) $(now)" >> "$OUT.model"
    else
      [ -d "$SESS" ] && [ -n "$(ls -A "$SESS" 2>/dev/null)" -o $k -gt 1 ] && mv "$SESS" "$SESS.try$((k-1))" 2>/dev/null
      mkdir -p "$SESS"; SARGS=(--session-dir "$SESS"); P=$PROMPT
    fi
  else
    SARGS=(--no-session); P=$PROMPT
  fi
  WASRESUME=; [ $NEXT = resume ] && WASRESUME=1
  t0_ms=$(now_ms)
  if [ -n "$FH" ]; then export PI_FREEHAND=1; else unset PI_FREEHAND; fi
  SPAWNPREV=$!; INGAP=1
  # pi's full argv is built here, once. The wrapper gets it as positional args after its own five (pirun pid, OUT, TO, SB, PIBIN), so no value or array is ever put into the script text.
  PICMD=(-p "${LEAN[@]}" "${PIARGS[@]}" --mode json --agent-dir "$AD" "${SARGS[@]}" --model "$MODEL" --thinking "$TH")
  PATH=$LPATH BASH_ENV= /bin/bash -c ':; set -u; _wp=$1; _wo=$2; _wt=$3; _ws=$4; _wb=$5; shift 5; _wctmp="${_wo:?}.child.tmp.$$"; printf "%s %s\n" "$_wp" "$$" > "${_wctmp:?}" 2>/dev/null && mv -f "${_wctmp:?}" "${_wo:?}.child" 2>/dev/null; kill -0 "$_wp" 2>/dev/null || exit 99; exec timeout -k 30 "$_wt" sandbox-exec -f "$_ws" "$_wb" "$@"' pirun-child "$$" "$OUT" "$TO" "$SB" "$PIBIN" "${PICMD[@]}" <<< "$P" > "$OUT.events.jsonl" 2> "$OUT.stderr" &
  CHILD=$!; INGAP=; echo "$$ $!" > "$OUT.child"; rec running $k $CHILD "$SLOT" "$HOLDS" "$HELD"
  wait $CHILD; rc=$?; t1_ms=; if [ "$rc" = 124 ] || [ "$rc" = 137 ]; then t1_ms=$(now_ms); fi; TIMEDOUT=0; is_timed_out "$rc" "${t1_ms:-0}" "$t0_ms"; : > "$OUT.child"
  if kill -0 -- -"$CHILD" 2>/dev/null; then
    kill -TERM -- -"$CHILD" 2>/dev/null
    SWP=0; while kill -0 -- -"$CHILD" 2>/dev/null && [ $SWP -lt 10 ]; do sleep 0.2; SWP=$((SWP+1)); done
    kill -KILL -- -"$CHILD" 2>/dev/null
  fi
  CHILD=
  slot_free
  FL=$(final_lines "$OUT.events.jsonl" $rc)
  FPEND=$(fp)
  if [ -n "$WASRESUME" ] && [ $rc != 0 ] && printf '%s\n' "$FL" | grep -Eq '"finalError":"4(0[0-9]|1[0-9]|2[0-8]|[3-9][0-9])'; then
    mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
    echo "try $k: resume-rejected ($(final_code "$OUT.try$k.events.jsonl")); fresh rerun of the brief $(now)" >> "$OUT.model"
    NEXT=fresh; k=$((k+1)); continue
  fi
  NEXT=fresh
  if [ "${PIRESUME:-1}" != 0 ] && [ $rc != 0 ] && [ "$TIMEDOUT" != 1 ] && [ "$RESUMES" -lt "$PIMAXRESUME" ] && \
     grep '"type":"message_end"' "$OUT.events.jsonl" 2>/dev/null | grep -q '"role":"assistant"'; then NEXT=resume; fi
  if [ -n "$HOLDON" ] && [ -n "$FL" ] && printf '%s\n' "$FL" | grep -Eq -e "$HOLDON"; then
    pool_err
    reset_e=$(reset_epoch "$OUT.events.jsonl")
    if [ -n "$reset_e" ]; then
      now_e=$(date +%s); end_e=$((reset_e+HOLDPAD)); wait_e=$((end_e-now_e)); [ $wait_e -lt 1 ] && { wait_e=1; end_e=$((now_e+1)); }
      if [ $wait_e -gt $((MAXHOLD-HELD)) ]; then finish 75 quota-exhausted ""; exit 75; fi
      # the stated reset is an upper bound (16 Dec: said 12:50, recovered about 12:15): probe every --hold s
      [ $wait_e -gt "$HOLD" ] && [ "$HOLD" -gt 0 ] && { wait_e=$HOLD; end_e=$((now_e+HOLD)); }
      code=$(final_code "$OUT.events.jsonl")
      mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
      pool_write $end_e
      HOLDS=$((HOLDS+1))
      echo "try $k ended on ${code:-a hold}; hold until $(iso_of_epoch $end_e) (quota) $(now)" >> "$OUT.model"
      rec running $k "" "" "$HOLDS" "$HELD"
      hold_sleep $wait_e $end_e
      k=$((k+1)); continue
    fi
    now_e=$(date +%s); left=$((MAXHOLD-HELD))
    if [ $left -le 0 ]; then finish 75 capacity-exhausted ""; exit 75; fi
    wait_e=$HOLD; [ $wait_e -gt $left ] && wait_e=$left
    end_e=$((now_e+wait_e))
    code=$(final_code "$OUT.events.jsonl")
    mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
    pool_write $end_e
    HOLDS=$((HOLDS+1))
    echo "try $k ended on ${code:-a hold}; hold until $(iso_of_epoch $end_e) (capacity) $(now)" >> "$OUT.model"
    rec running $k "" "" "$HOLDS" "$HELD"
    hold_sleep $wait_e $end_e
    k=$((k+1)); continue
  fi
  USED=$((USED+1))
  if [ -n "$RETRY" ] && [ $USED -lt "$TRIES" ] && [ -n "$FL" ] && m=$(printf '%s\n' "$FL" | grep -Eo -m1 -e "$RETRY" | head -1) && [ -n "$m" ]; then
    pool_halve
    code=$(printf '%s' "$m" | grep -Eo '[0-9]{3}' | head -1)
    mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
    echo "try $k ended on ${code:-a retryable error}; retry in ${WAIT}s $(now)" >> "$OUT.model"
    rec running $k "" "" "$HOLDS" "$HELD"
    sleep "$WAIT" & BG=$!; wait $BG; BG=
    WAIT=$((WAIT*2)); k=$((k+1)); continue
  fi
  break
done
if [ $rc = 0 ] && [ -z "$FL" ] && [ -n "$HOLDON" ]; then  # a success clears the pool hold (the locked clear itself is in pool_write)
  pool_write clear
fi
case $rc in
  0) finish 0 auto "";;
  124) if [ "$TIMEDOUT" = 1 ]; then finish 124 timeout ""; else finish 124 auto ""; fi;;
  65|71|125|126|127) if [ ! -s "$OUT.events.jsonl" ]; then finish $rc launch-failed ""; else finish $rc auto ""; fi;;
  137) if [ "$TIMEDOUT" = 1 ]; then finish 137 timeout ""; else finish 137 killed KILL; fi;;
  *) _sig=""; if [ $rc -ge 129 ] && [ $rc -le 159 ]; then _sig=$(kill -l $((rc-128)) 2>/dev/null); fi; case $_sig in ''|*[!A-Z0-9]*) finish $rc auto "";; *) finish $rc killed "$_sig";; esac;;
esac
exit $rc
