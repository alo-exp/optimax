#!/bin/bash
# pirun: the one Pi launcher. Every harness launcher sets up its model, profile and sandbox, then hands the run to pirun.
#
# usage: pirun --out PREFIX --timeout SECS --sandbox PROFILE --cwd DIR --agent-dir DIR --model SPEC --thinking LEVEL
#              --prompt TEXT [--report EXTRACT.py] [--retry-on ERE [--tries N] [--backoff SECS]] [--pi BIN]
#              [--hold-on ERE [--hold SECS] [--hold-pad SECS] [--max-hold SECS]] [-- EXTRA PI FLAGS...]
#
# It takes a Pi slot, then runs, from DIR, with stdin /dev/null:
#   timeout -k 30 SECS sandbox-exec -f PROFILE BIN -p EXTRA... --mode json --agent-dir DIR --no-session
#           --model SPEC --thinking LEVEL TEXT
# and writes:
#   PREFIX.events.jsonl  pi's stdout          PREFIX.stderr     pi's stderr
#   PREFIX.model         one "slot ..." line per try is appended (the launcher writes the header line first)
#   PREFIX.report.md     python3 EXTRACT.py PREFIX.events.jsonl, when --report is given (also after a kill)
#   PREFIX.stop          JSON: state running|ended, pid, started, ended, exit, reason, signal, tries,
#                        holds, held_secs, last_event, last_stop_reason, final_error
#   PREFIX.exit          the exit code, written last, so its presence means everything else is in place
# Reasons: finished, cut-off-length, cut-off-aborted, model-error, error, timeout, launch-failed, killed,
# quota-exhausted (exit 75), capacity-exhausted (exit 75).
# .exit and .stop are written on every ending: TERM, INT and HUP are trapped (pi is stopped, then killed after 10 s),
# and a detached watcher writes them (exit 137, killed, KILL) and stops pi if pirun itself is killed with SIGKILL.
#
# --retry-on ERE: when the events of a try match ERE (e.g. '"finalError":"503') and tries are left, the try's events
# are kept as PREFIX.try<k>.events.jsonl and pirun retries after a backoff (default 4 tries, 120 s, doubling).
#
# --hold-on ERE: when the events of a try match ERE, the try is a hold, not a retry, and does not use up --tries.
# Holds are bounded by --max-hold SECS (default 1800) total holding time for this run. If the try's final_error
# says "resets at <ISO-8601 UTC>", hold until then plus --hold-pad SECS (default 15); if that is beyond the hold
# budget left, end at once with exit 75, reason quota-exhausted. With no reset time, hold --hold SECS (default
# 300) capped by the budget left; if the budget is used up, end with exit 75, reason capacity-exhausted.
# --hold-on wins over --retry-on when both match. The Pi slot is free while holding.
# Holds are shared by every run on the same --model: PIHOLDS (default ~/.local/state/pirun/holds) holds one file
# per model (non [A-Za-z0-9._-] become "_") with the epoch the hold ends; writers only move it later, atomically
# (temp file + mv). Before every try a run waits out its pool's hold, counting it against --max-hold.
# A hold, and a wait for the pool's hold, are logged to PREFIX.model as
#   "try K ended on <code>; hold until <ISO> (quota|capacity) <now>"   (<code> is the leading 3 digits of the try's
#                                                                      final_error, or "a hold" if it has none)
#   "pool hold until <ISO>; waiting <now>"
# A hold or pool wait that would pass --max-hold ends the run with exit 75 (quota-exhausted when the try's reset time
# is too far away, else capacity-exhausted). SIGTERM/INT/HUP during a hold end it at once (128+n, killed).
# .stop gains holds (count) and held_secs (total time held).
#
# CPU-aware admission (before a slot is taken, so a run already holding a slot is never stopped by it):
#   PINCPU is the core count (default: the real count via sysctl/getconf; tests inject it).
#   PICAP defaults to clamp(floor(PINCPU/2),2,6) when unset; an explicit PICAP wins, but PICAP > PINCPU
#   logs "warning: PICAP=<n> exceeds PINCPU=<n> <time>" in PREFIX.model.
#   PILOADCMD, when set, is run to print "load1 idle_cores" (tests inject a fake); otherwise load1 and
#   idle cores come from the real OS. While load1 > PILOADMAX (default PINCPU) or idle_cores <
#   PIFREECORES (default 2) the run waits before taking a slot, re-checking every PIWAIT (default 20) s,
#   logging "load hold load=<load1> max=<PILOADMAX> idle=<idle> <time>" once in PREFIX.model; the wait
#   does not use a try. A run already holding a slot is never stopped by this gate.
#   PIHEAVY is the heavy-command semaphore size (default clamp(floor(PINCPU/4),1,3)), enforced by the
#   piheavy.sh shim in this repo: "piheavy.sh python3 -m unittest ..." (also pytest, npm test, go test,
#   cargo test, or PIHEAVYCMDS) takes a slot from PIHEAVYDIR (default ~/.local/state/pirun/heavy) before
#   running the real command, returns its exact exit code and forwards SIGTERM/SIGINT/SIGHUP to it.
#   Put the shim's directory first on PATH inside the sandbox so agents' test/build commands queue
#   while thinking/editing continues in parallel; non-heavy commands run at once.
#
# Slots: at most PICAP (default PICAP=clamp(floor(PINCPU/2),2,6), see above) pirun runs at once per PISLOTS dir (default ~/.local/state/pirun/slots), polled
# every PIWAIT (default 20) seconds. Lock dirs PISLOTS/s<n> hold the owner's pid, as pislot.sh does, so both share a dir.
# PIBIN is the default for --pi (else "pi" on PATH). Exits with the run's exit code; 2 on a usage error.

usage() { [ -n "$1" ] && echo "pirun: $1" >&2; sed -n '4,6p' "$0" | sed 's/^# //' >&2; exit 2; }
now() { date -u +%FT%TZ; }
abs() { case $1 in /*|'') printf '%s' "$1";; *) printf '%s' "$PWD/$1";; esac; }

OUT= TO= SB= WD= AD= MODEL= TH= PROMPT= HAVEPROMPT= REPORT= RETRY= HOLDON= TRIES=4 WAIT=120 HOLD=300 HOLDPAD=15 MAXHOLD=1800 PIBIN=${PIBIN:-pi}
while [ $# -gt 0 ]; do
  case $1 in --) shift; break;; -h|--help) usage;; esac
  [ $# -ge 2 ] || usage "$1 needs a value"
  case $1 in
    --out) OUT=$2;; --timeout) TO=$2;; --sandbox) SB=$2;; --cwd) WD=$2;; --agent-dir) AD=$2;;
    --model) MODEL=$2;; --thinking) TH=$2;; --prompt) PROMPT=$2; HAVEPROMPT=1;; --report) REPORT=$2;;
    --retry-on) RETRY=$2;; --tries) TRIES=$2;; --backoff) WAIT=$2;; --pi) PIBIN=$2;;
    --hold-on) HOLDON=$2;; --hold) HOLD=$2;; --hold-pad) HOLDPAD=$2;; --max-hold) MAXHOLD=$2;;
    *) usage "unknown option $1";;
  esac
  shift 2
done
for v in OUT TO SB WD AD MODEL TH; do [ -n "${!v}" ] || usage "missing a required option ($v)"; done
[ -n "$HAVEPROMPT" ] || usage "missing --prompt"
for v in TO TRIES WAIT HOLD HOLDPAD MAXHOLD; do case ${!v} in ''|*[!0-9]*) usage "$v must be a whole number";; esac; done
[ "$TRIES" -ge 1 ] || usage "--tries must be at least 1"
OUT=$(abs "$OUT"); SB=$(abs "$SB"); AD=$(abs "$AD"); REPORT=$(abs "$REPORT"); case $PIBIN in */*) PIBIN=$(abs "$PIBIN");; esac
EXTRA=("$@")

# The stop record, the report and the SIGKILL watcher, in one small Python program.
PY='
import datetime, json, os, shutil, signal, subprocess, sys, time
def now(): return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def put(path, text):
    with open(path + ".tmp", "w") as f: f.write(text)
    os.replace(path + ".tmp", path)
def scan(p):
    last_event = last_stop = final_error = None
    try:
        with open(p + ".events.jsonl", errors="replace") as f:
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
def report(p, extract):
    if extract and os.path.exists(p + ".events.jsonl"):
        with open(p + ".report.md", "w") as out:
            subprocess.run([sys.executable, "-I", "-B", extract, p + ".events.jsonl"], stdout=out)
def ended(p, pid, started, rc, reason, sig, tries, holds=0, held=0):
    le, ls, fe = scan(p)
    if reason == "auto":
        reason = {"length": "cut-off-length", "aborted": "cut-off-aborted", "error": "model-error"}.get(ls, "finished")
    put(p + ".stop", json.dumps(dict(state="ended", pid=int(pid), started=started, ended=now(), exit=int(rc),
        reason=reason, signal=sig or None, tries=int(tries), holds=int(holds or 0), held_secs=int(held or 0),
        last_event=le, last_stop_reason=ls, final_error=fe)) + "\n")
def alive(pid, n):
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: return True
    if n % 10: return True   # every 10 s, also treat an unreaped (zombie) pirun as gone
    return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
cmd, p = sys.argv[1], sys.argv[2]
if cmd == "running":   # running PREFIX PID STARTED TRY CHILD SLOT HOLDS HELD
    pid, started, k, child, slot = sys.argv[3:8]
    holds = sys.argv[8] if len(sys.argv) > 8 else 0
    held = sys.argv[9] if len(sys.argv) > 9 else 0
    put(p + ".stop", json.dumps({"state": "running", "pid": int(pid), "started": started, "try": int(k),
        "child": int(child) if child else None, "slot": slot or None,
        "holds": int(holds or 0), "held_secs": int(held or 0)}) + "\n")
elif cmd == "ended":   # ended PREFIX PID STARTED RC REASON SIGNAL TRIES HOLDS HELD EXTRACT
    pid, started, rc, reason, sig, tries, holds, held, extract = sys.argv[3:12]
    report(p, extract); ended(p, pid, started, rc, reason, sig, tries, holds, held)
elif cmd == "watch":   # watch PREFIX PID STARTED EXTRACT: detach, wait for pirun to go, finish its records if it was killed
    pid, started, extract = int(sys.argv[3]), sys.argv[4], sys.argv[5]
    if os.fork(): os._exit(0)
    os.setsid()
    n = 1
    while alive(pid, n): time.sleep(1); n += 1
    try:
        with open(p + ".stop") as f: rec = json.load(f)
    except (OSError, ValueError): rec = {}
    if rec.get("state") == "ended":
        if not os.path.exists(p + ".exit"): put(p + ".exit", "%s\n" % rec.get("exit"))
        sys.exit()
    if rec.get("child"):
        try: os.killpg(rec["child"], signal.SIGKILL)
        except OSError: pass
    if rec.get("slot"):
        try:
            with open(os.path.join(rec["slot"], "pid")) as f: owner = f.read().strip()
            if owner == str(pid): shutil.rmtree(rec["slot"], ignore_errors=True)
        except OSError: pass
    report(p, extract); ended(p, pid, started, 137, "killed", "KILL", rec.get("try") or 1, rec.get("holds") or 0, rec.get("held_secs") or 0)
    put(p + ".exit", "137\n")
'
STARTED=$(now); CHILD= BG= SLOT= DONE= k=1 USED=0 HOLDS=0 HELD=0 HSTART=
rec() { python3 -I -B -c "$PY" "$1" "$OUT" $$ "$STARTED" "${@:2}"; }

PISLOTS=${PISLOTS:-$HOME/.local/state/pirun/slots}
PINCPU=${PINCPU:-$(sysctl -n hw.ncpu 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}
case $PINCPU in ''|*[!0-9]*|[0]|0) PINCPU=4;; esac
[ "$PINCPU" -ge 1 ] || PINCPU=4
if [ -z "${PICAP:-}" ]; then PICAP=$((PINCPU/2)); [ "$PICAP" -lt 2 ] && PICAP=2; [ "$PICAP" -gt 6 ] && PICAP=6; fi
case $PICAP in ''|*[!0-9]*) PICAP=4;; esac
[ "$PICAP" -ge 1 ] || PICAP=1
PILOADMAX=${PILOADMAX:-$PINCPU}; PIFREECORES=${PIFREECORES:-2}
case $PIFREECORES in ''|*[!0-9-]*) PIFREECORES=2;; esac
PILoadCmd=${PILOADCMD:-}
load_vals() {  # load_vals: prints "load1 idle_cores" from PILOADCMD or the real source
  if [ -n "$PILoadCmd" ]; then eval "$PILoadCmd" 2>/dev/null; return; fi
  python3 -I -B -c '
import os
try: ld = os.getloadavg()[0]
except OSError: ld = 0
try: nc = len(os.sched_getaffinity(0))
except Exception: nc = os.cpu_count() or 4
print("%g %d" % (ld, max(0, nc - int(ld + 0.999999))))
' 2>/dev/null || echo "0 999"
}
load_gate() {  # load_gate: wait before taking a slot while load1 > PILOADMAX (does not use a try)
  local vals ld lc logged=0
  while :; do
    vals=$(load_vals)
    ld=$(printf '%s' "$vals" | awk '{print $1}'); lc=$(printf '%s' "$vals" | awk '{print $2}')
    case $ld in ''|*[!0-9.]*) ld=0;; esac; case $lc in ''|*[!0-9]*) lc=999;; esac
    OVER=$(awk -v a="$ld" -v b="$PILOADMAX" -v i="$lc" -v f="$PIFREECORES" 'BEGIN{print (a>b || i<f)?1:0}')
    [ "$OVER" = 1 ] || break
    if [ $logged = 0 ]; then echo "load hold load=$ld max=$PILOADMAX idle=$lc $(now)" >> "$OUT.model"; logged=1; fi
    sleep "${PIWAIT:-20}" & BG=$!; wait $BG; BG=
  done
}
slot_take() {
  mkdir -p "$PISLOTS"
  while :; do
    local i=1 d p
    while [ $i -le "$PICAP" ]; do
      d=$PISLOTS/s$i
      if mkdir "$d" 2>/dev/null; then echo $$ > "$d/pid"; SLOT=$d; return 0; fi
      p=$(cat "$d/pid" 2>/dev/null); if [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null; then rm -rf "$d"; fi
      i=$((i+1))
    done
    sleep "${PIWAIT:-20}" & BG=$!; wait $BG; BG=
  done
}
slot_free() { [ -n "$SLOT" ] && [ "$(cat "$SLOT/pid" 2>/dev/null)" = $$ ] && rm -rf "$SLOT"; SLOT=; }
iso_of_epoch() { python3 -I -B -c 'import datetime,sys; print(datetime.datetime.fromtimestamp(int(sys.argv[1]),datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }
hold_sleep() {  # hold_sleep SECS [TARGET_EPOCH]: sleep while holding, counting the time in HELD (a signal ends via onsig)
  [ "$1" -gt 0 ] || return 0
  HSTART=$(date +%s); local target=${2:-$((HSTART+$1))} left
  sleep "$1" & BG=$!; wait $BG; BG=
  left=$((target-$(date +%s)))
  [ $left -gt 0 ] && { sleep $left & BG=$!; wait $BG; BG=; }
  HELD=$((HELD+$(date +%s)-HSTART)); HSTART=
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
PIHOLDS=${PIHOLDS:-$HOME/.local/state/pirun/holds}
POOLFILE=$PIHOLDS/$(printf '%s' "$MODEL" | tr -c 'A-Za-z0-9._-' '_')
pool_write() {  # pool_write EPOCH: move the pool hold to EPOCH if later, atomically; never earlier
  [ -n "$HOLDON" ] || return 0
  mkdir -p "$PIHOLDS" 2>/dev/null || return 0
  local cur=0 tmp
  [ -f "$POOLFILE" ] && cur=$(cat "$POOLFILE" 2>/dev/null)
  case $cur in ''|*[!0-9-]*) cur=0;; esac
  [ "$1" -gt "$cur" ] || return 0
  tmp=$POOLFILE.tmp.$$
  { printf '%s\n' "$1" > "$tmp" && mv -f "$tmp" "$POOLFILE"; } 2>/dev/null || rm -f "$tmp" 2>/dev/null
  return 0
}
pool_wait() {  # pool_wait: before a try, wait out the pool hold if one is in force (counts against --max-hold)
  local end_e now_e wait_e
  [ -n "$HOLDON" ] || return 0
  [ -f "$POOLFILE" ] || return 0
  end_e=$(cat "$POOLFILE" 2>/dev/null)
  case $end_e in ''|*[!0-9-]*) return 0;; esac
  now_e=$(date +%s); wait_e=$((end_e-now_e))
  [ $wait_e -gt 0 ] || return 0
  if [ $wait_e -gt $((MAXHOLD-HELD)) ]; then finish 75 capacity-exhausted ""; exit 75; fi
  echo "pool hold until $(iso_of_epoch $end_e); waiting $(now)" >> "$OUT.model"
  rec running $k "" "" "$HOLDS" "$HELD"
  hold_sleep $wait_e $end_e
  return 0
}

finish() {  # finish RC REASON SIGNAL: free the slot, then report, .stop and .exit, in that order
  [ -n "$DONE" ] && return; DONE=1
  slot_free; rec ended "$1" "$2" "$3" "$k" "$HOLDS" "$HELD" "$REPORT"; echo "$1" > "$OUT.exit"
}
onsig() {  # onsig NAME NUMBER: stop pi (its whole process group), wait up to 10 s, then kill it
  trap '' TERM INT HUP
  [ -n "$HSTART" ] && HELD=$((HELD+$(date +%s)-HSTART))
  [ -n "$BG" ] && kill $BG 2>/dev/null
  if [ -n "$CHILD" ]; then
    kill -"$1" -- -"$CHILD" 2>/dev/null
    local i=0; while kill -0 "$CHILD" 2>/dev/null && [ $i -lt 20 ]; do sleep 0.5; i=$((i+1)); done
    kill -KILL -- -"$CHILD" 2>/dev/null; wait "$CHILD" 2>/dev/null
  fi
  finish $((128+$2)) killed "$1"; exit $((128+$2))
}
trap 'onsig TERM 15' TERM; trap 'onsig INT 2' INT; trap 'onsig HUP 1' HUP
trap 'rc=$?; [ -z "$DONE" ] && finish $rc error ""' EXIT

rm -f "$OUT.exit"; rec running 1 "" "" "$HOLDS" "$HELD"
[ "$PICAP" -gt "$PINCPU" ] && echo "warning: PICAP=$PICAP exceeds PINCPU=$PINCPU $(now)" >> "$OUT.model"
python3 -I -B -c "$PY" watch "$OUT" $$ "$STARTED" "$REPORT" < /dev/null > /dev/null 2>&1
launch_failed() { echo "pirun: $2" > "$OUT.stderr"; finish $1 launch-failed ""; exit $1; }
[ -r "$SB" ] || launch_failed 125 "cannot read sandbox profile $SB"
command -v "$PIBIN" > /dev/null 2>&1 && [ -x "$(command -v "$PIBIN")" ] || launch_failed 127 "pi not found: $PIBIN"
cd "$WD" 2>/dev/null || launch_failed 125 "cannot cd to $WD"
while :; do
  pool_wait
  load_gate
  slot_take
  if [ -n "$RETRY" ] || [ -n "$HOLDON" ]; then echo "slot $SLOT try $k $(now)" >> "$OUT.model"; else echo "slot $SLOT $(now)" >> "$OUT.model"; fi
  t0=$(date +%s)
  timeout -k 30 "$TO" sandbox-exec -f "$SB" "$PIBIN" -p "${EXTRA[@]}" --mode json --agent-dir "$AD" --no-session \
    --model "$MODEL" --thinking "$TH" "$PROMPT" < /dev/null > "$OUT.events.jsonl" 2> "$OUT.stderr" &
  CHILD=$!; rec running $k $CHILD "$SLOT" "$HOLDS" "$HELD"
  wait $CHILD; rc=$?; CHILD=
  slot_free
  if [ -n "$HOLDON" ] && grep -Eq -e "$HOLDON" "$OUT.events.jsonl"; then
    reset_e=$(reset_epoch "$OUT.events.jsonl")
    if [ -n "$reset_e" ]; then
      now_e=$(date +%s); end_e=$((reset_e+HOLDPAD)); wait_e=$((end_e-now_e)); [ $wait_e -lt 0 ] && wait_e=0
      if [ $wait_e -gt $((MAXHOLD-HELD)) ]; then finish 75 quota-exhausted ""; exit 75; fi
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
  if [ -n "$RETRY" ] && [ $USED -lt "$TRIES" ] && m=$(grep -Eo -m1 -e "$RETRY" "$OUT.events.jsonl" | head -1) && [ -n "$m" ]; then
    code=$(printf '%s' "$m" | grep -Eo '[0-9]{3}' | head -1)
    mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
    echo "try $k ended on ${code:-a retryable error}; retry in ${WAIT}s $(now)" >> "$OUT.model"
    rec running $k "" "" "$HOLDS" "$HELD"
    sleep "$WAIT" & BG=$!; wait $BG; BG=
    WAIT=$((WAIT*2)); k=$((k+1)); continue
  fi
  break
done
case $rc in
  0) finish 0 auto "";;
  124) finish 124 timeout "";;
  125|126|127) finish $rc launch-failed "";;
  137) if [ $(($(date +%s)-t0)) -ge "$TO" ]; then finish 137 timeout ""; else finish 137 killed KILL; fi;;
  *) if [ $rc -gt 128 ]; then finish $rc killed "$(kill -l $((rc-128)) 2>/dev/null)"; else finish $rc error ""; fi;;
esac
exit $rc
