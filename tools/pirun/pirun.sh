#!/bin/bash
# pirun: the one Pi launcher. Every harness launcher sets up its model, profile and sandbox, then hands the run to pirun.
#
# usage: pirun --out PREFIX --timeout SECS --sandbox PROFILE --cwd DIR --agent-dir DIR --model SPEC --thinking LEVEL
#              --prompt TEXT [--report EXTRACT.py] [--retry-on ERE [--tries N] [--backoff SECS]] [--pi BIN]
#              [-- EXTRA PI FLAGS...]
#
# It takes a Pi slot, then runs, from DIR, with stdin /dev/null:
#   timeout -k 30 SECS sandbox-exec -f PROFILE BIN -p EXTRA... --mode json --agent-dir DIR --no-session
#           --model SPEC --thinking LEVEL TEXT
# and writes:
#   PREFIX.events.jsonl  pi's stdout          PREFIX.stderr     pi's stderr
#   PREFIX.model         one "slot ..." line per try is appended (the launcher writes the header line first)
#   PREFIX.report.md     python3 EXTRACT.py PREFIX.events.jsonl, when --report is given (also after a kill)
#   PREFIX.stop          JSON: state running|ended, pid, started, ended, exit, reason, signal, tries,
#                        last_event, last_stop_reason, final_error
#   PREFIX.exit          the exit code, written last, so its presence means everything else is in place
# Reasons: finished, cut-off-length, cut-off-aborted, model-error, error, timeout, launch-failed, killed.
# .exit and .stop are written on every ending: TERM, INT and HUP are trapped (pi is stopped, then killed after 10 s),
# and a detached watcher writes them (exit 137, killed, KILL) and stops pi if pirun itself is killed with SIGKILL.
#
# --retry-on ERE: when the events of a try match ERE (e.g. '"finalError":"503') and tries are left, the try's events
# are kept as PREFIX.try<k>.events.jsonl and pirun retries after a backoff (default 4 tries, 120 s, doubling).
#
# Slots: at most PICAP (default 4) pirun runs at once per PISLOTS dir (default ~/.local/state/pirun/slots), polled
# every PIWAIT (default 20) seconds. Lock dirs PISLOTS/s<n> hold the owner's pid, as pislot.sh does, so both share a dir.
# PIBIN is the default for --pi (else "pi" on PATH). Exits with the run's exit code; 2 on a usage error.

usage() { [ -n "$1" ] && echo "pirun: $1" >&2; sed -n '4,6p' "$0" | sed 's/^# //' >&2; exit 2; }
now() { date -u +%FT%TZ; }
abs() { case $1 in /*|'') printf '%s' "$1";; *) printf '%s' "$PWD/$1";; esac; }

OUT= TO= SB= WD= AD= MODEL= TH= PROMPT= HAVEPROMPT= REPORT= RETRY= TRIES=4 WAIT=120 PIBIN=${PIBIN:-pi}
while [ $# -gt 0 ]; do
  case $1 in --) shift; break;; -h|--help) usage;; esac
  [ $# -ge 2 ] || usage "$1 needs a value"
  case $1 in
    --out) OUT=$2;; --timeout) TO=$2;; --sandbox) SB=$2;; --cwd) WD=$2;; --agent-dir) AD=$2;;
    --model) MODEL=$2;; --thinking) TH=$2;; --prompt) PROMPT=$2; HAVEPROMPT=1;; --report) REPORT=$2;;
    --retry-on) RETRY=$2;; --tries) TRIES=$2;; --backoff) WAIT=$2;; --pi) PIBIN=$2;;
    *) usage "unknown option $1";;
  esac
  shift 2
done
for v in OUT TO SB WD AD MODEL TH; do [ -n "${!v}" ] || usage "missing a required option ($v)"; done
[ -n "$HAVEPROMPT" ] || usage "missing --prompt"
for v in TO TRIES WAIT; do case ${!v} in ''|*[!0-9]*) usage "$v must be a whole number";; esac; done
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
def ended(p, pid, started, rc, reason, sig, tries):
    le, ls, fe = scan(p)
    if reason == "auto":
        reason = {"length": "cut-off-length", "aborted": "cut-off-aborted", "error": "model-error"}.get(ls, "finished")
    put(p + ".stop", json.dumps(dict(state="ended", pid=int(pid), started=started, ended=now(), exit=int(rc),
        reason=reason, signal=sig or None, tries=int(tries), last_event=le, last_stop_reason=ls, final_error=fe)) + "\n")
def alive(pid, n):
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: return True
    if n % 10: return True   # every 10 s, also treat an unreaped (zombie) pirun as gone
    return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
cmd, p = sys.argv[1], sys.argv[2]
if cmd == "running":   # running PREFIX PID STARTED TRY CHILD SLOT
    pid, started, k, child, slot = sys.argv[3:8]
    put(p + ".stop", json.dumps({"state": "running", "pid": int(pid), "started": started, "try": int(k),
        "child": int(child) if child else None, "slot": slot or None}) + "\n")
elif cmd == "ended":   # ended PREFIX PID STARTED RC REASON SIGNAL TRIES EXTRACT
    pid, started, rc, reason, sig, tries, extract = sys.argv[3:10]
    report(p, extract); ended(p, pid, started, rc, reason, sig, tries)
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
    report(p, extract); ended(p, pid, started, 137, "killed", "KILL", rec.get("try") or 1)
    put(p + ".exit", "137\n")
'
STARTED=$(now); CHILD= BG= SLOT= DONE= k=1
rec() { python3 -I -B -c "$PY" "$1" "$OUT" $$ "$STARTED" "${@:2}"; }

PISLOTS=${PISLOTS:-$HOME/.local/state/pirun/slots}; PICAP=${PICAP:-4}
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

finish() {  # finish RC REASON SIGNAL: free the slot, then report, .stop and .exit, in that order
  [ -n "$DONE" ] && return; DONE=1
  slot_free; rec ended "$1" "$2" "$3" "$k" "$REPORT"; echo "$1" > "$OUT.exit"
}
onsig() {  # onsig NAME NUMBER: stop pi (its whole process group), wait up to 10 s, then kill it
  trap '' TERM INT HUP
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

rm -f "$OUT.exit"; rec running 1 "" ""
python3 -I -B -c "$PY" watch "$OUT" $$ "$STARTED" "$REPORT" < /dev/null > /dev/null 2>&1
launch_failed() { echo "pirun: $2" > "$OUT.stderr"; finish $1 launch-failed ""; exit $1; }
[ -r "$SB" ] || launch_failed 125 "cannot read sandbox profile $SB"
command -v "$PIBIN" > /dev/null 2>&1 && [ -x "$(command -v "$PIBIN")" ] || launch_failed 127 "pi not found: $PIBIN"
cd "$WD" 2>/dev/null || launch_failed 125 "cannot cd to $WD"
while :; do
  slot_take
  if [ -n "$RETRY" ]; then echo "slot $SLOT try $k $(now)" >> "$OUT.model"; else echo "slot $SLOT $(now)" >> "$OUT.model"; fi
  t0=$(date +%s)
  timeout -k 30 "$TO" sandbox-exec -f "$SB" "$PIBIN" -p "${EXTRA[@]}" --mode json --agent-dir "$AD" --no-session \
    --model "$MODEL" --thinking "$TH" "$PROMPT" < /dev/null > "$OUT.events.jsonl" 2> "$OUT.stderr" &
  CHILD=$!; rec running $k $CHILD "$SLOT"
  wait $CHILD; rc=$?; CHILD=
  slot_free
  if [ -n "$RETRY" ] && [ $k -lt "$TRIES" ] && m=$(grep -Eo -m1 -e "$RETRY" "$OUT.events.jsonl" | head -1) && [ -n "$m" ]; then
    code=$(printf '%s' "$m" | grep -Eo '[0-9]{3}' | head -1)
    mv "$OUT.events.jsonl" "$OUT.try$k.events.jsonl"
    echo "try $k ended on ${code:-a retryable error}; retry in ${WAIT}s $(now)" >> "$OUT.model"
    rec running $k "" ""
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
