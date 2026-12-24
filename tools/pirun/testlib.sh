#!/bin/bash
# testlib.sh: shared harness for pirun tests. Sourced by test files; see test-fixes.sh.
# Every case gets a fresh dir under /private/tmp (or /tmp). Nothing here may touch
# real slots or state: guard aborts (exit 99) unless PISLOTS, PISTATE, PIHOLDS and
# PIHEAVYDIR are all set, under the case dir, and not under $HOME/.local/state.
# bash 3.2 compatible.

_libdir=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd -P)
PIRUN=${PIRUN:-"$_libdir/pirun.sh"}
C=
pass=0; fail=0

_is_under() { case "$1/" in "$2/"*) true;; *) false;; esac; }

_resolve_dir() {
  # print the physical path of $1, following symlinks of its existing parent
  local p=$1 parent base phys_old
  case $p in /*) :;; *) p=$PWD/$p;; esac
  parent=$(dirname "$p"); base=$(basename "$p")
  while [ ! -d "$parent" ] && [ "$parent" != "/" ]; do
    base=$(basename "$parent")/$base
    parent=$(dirname "$parent")
  done
  phys_old=$(cd "$parent" 2>/dev/null && pwd -P) || return 1
  printf '%s/%s' "$phys_old" "$base"
}

guard() {
  local v val res real_home
  for v in PISLOTS PISTATE PIHOLDS PIHEAVYDIR; do
    val=$(eval "printf '%s' \"\${$v:-}\"")
    if [ -z "$val" ]; then echo "isolation guard: $v is empty" >&2; exit 99; fi
    res=$(_resolve_dir "$val") || res=$val
    real_home=$HOME
    if [ -n "$HOME" ] && [ -d "$HOME" ]; then real_home=$(cd "$HOME" 2>/dev/null && pwd -P); fi
    if [ -n "$real_home" ] && _is_under "$res" "$real_home/.local/state"; then
      echo "isolation guard: $v is under \$HOME/.local/state" >&2; exit 99
    fi
    if [ -z "$C" ] || ! _is_under "$res" "$C"; then
      echo "isolation guard: $v is not under the case dir" >&2; exit 99
    fi
  done
  return 0
}

check() {
  # check NAME CONDITION-COMMAND PREFIX  (test-pirun.sh style; PREFIX optional)
  # Also accepts check NAME PREFIX CONDITION... when $2 looks like a path (new style).
  local name=$1 pfx="" cond=""
  shift
  if [ $# -eq 1 ]; then
    cond=$1
  elif [ $# -eq 2 ]; then
    # could be (cond, prefix) or (prefix, cond): decide by shape
    case $2 in
      /*|.*) pfx=$2; cond=$1;;
      *) case $1 in /*|.*[!0-9]*) pfx=$1; cond=$2;; *) cond=$1; pfx=$2;; esac;;
    esac
  elif [ $# -ge 3 ]; then
    cond=$1; pfx=$2
  fi
  if eval "$cond"; then pass=$((pass+1)); echo "ok   $name"; else fail=$((fail+1)); echo "FAIL $name :: $cond"; if [ -n "$pfx" ]; then echo "     exit=$(cat $pfx.exit 2>/dev/null) stop=$(cat $pfx.stop 2>/dev/null)"; fi; fi
}

field() { python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else v)' "$1.stop" "$2" 2>/dev/null; }

bg_record() { # bg_record PID: record a pid this case started in $C/pids (the only pids cleanup may kill)
  local _p=${1:-}
  case $_p in ''|*[!0-9]*) return 0;; esac
  [ -n "$C" ] && [ -d "$C" ] || return 0
  printf '%s\n' "$_p" >> "$C/pids"
}

_pids_children() { # _pids_children PID...: print descendant pids (BFS, children first), pgrep only, never ps
  local _seen="" _frontier="" _next="" _q="" _c="" _pc=""
  for _q in "$@"; do case $_q in ''|*[!0-9]*) continue;; esac; case " $_seen " in *" $_q "*) continue;; esac; _seen="$_seen $_q"; _frontier="$_frontier $_q"; done
  while [ -n "$_frontier" ]; do
    _next=""
    for _q in $_frontier; do
      for _c in $(/usr/bin/pgrep -P "$_q" 2>/dev/null); do
        case $_c in ''|*[!0-9]*) continue;; esac
        case " $_seen " in *" $_c "*) continue;; esac
        _seen="$_seen $_c"; _next="$_next $_c"; printf '%s\n' "$_c"
      done
    done
    _frontier=$_next
  done
}

_kill_recorded() { # _kill_recorded SIG PID...: kill only these pids (callers pass recorded pids and their descendants)
  local _sig=$1; shift
  local _p=""
  for _p in "$@"; do case $_p in ''|*[!0-9]*) continue;; esac; kill -"$_sig" "$_p" 2>/dev/null; done
}

cleanup() {
  local p roots="" desc="" all="" a="" i=0
  if [ -n "$C" ] && [ -f "$C/pids" ]; then
    while read -r p; do case $p in ''|*[!0-9]*) continue;; esac; case " $roots " in *" $p "*) continue;; esac; roots="$roots $p"; done < "$C/pids"
  fi
  desc=$(_pids_children $roots)
  for a in $roots $desc; do case " $all " in *" $a "*) continue;; esac; all="$all $a"; done
  # also: pids named by this case's own run records (re-exec'd pirun pid and
  # its detached watcher), tied to $C by the record paths themselves.
  for _sf in "$C"/*.stop; do
    [ -f "$_sf" ] || continue
    _sp=$(python3 -I -B -c 'import json,sys
try:
    d=json.load(open(sys.argv[1])); v=d.get("pid"); print("" if v is None else v)
except Exception: print("")' "$_sf" 2>/dev/null)
    case $_sp in ''|0|*[!0-9]*) continue;; esac
    kill -0 "$_sp" 2>/dev/null || continue
    # a live pid is this case's only if its argv names this case dir (a pirun's --out does);
    # a pid reused after the run ended does not, so it is never killed
    /usr/bin/pgrep -f "$C/" 2>/dev/null | grep -qx "$_sp" || continue
    case " $roots " in *" $_sp "*) :;; *) roots="$roots $_sp";; esac
    _pfx=${_sf%.stop}
    for _wp in $(/usr/bin/pgrep -f "(^| )watch ${_pfx} ${_sp} [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z( |\$)" 2>/dev/null); do
      case $_wp in ''|*[!0-9]*) continue;; esac
      case " $roots " in *" $_wp "*) :;; *) roots="$roots $_wp";; esac
    done
  done
  desc=$(_pids_children $roots)
  for a in $roots $desc; do case " $all " in *" $a "*) continue;; esac; all="$all $a"; done
  if [ -n "$all" ]; then
    _kill_recorded TERM $all
    i=0
    while [ $i -lt 25 ]; do
      desc=$(_pids_children $roots)
      for a in $desc; do case " $all " in *" $a "*) continue;; esac; all="$all $a"; _kill_recorded TERM $a; done
      a=; for p in $all; do kill -0 "$p" 2>/dev/null && a="$a $p"; done
      [ -z "$a" ] && break
      sleep 0.2; i=$((i+1))
    done
    desc=$(_pids_children $roots)
    for a in $desc; do case " $all " in *" $a "*) continue;; esac; all="$all $a"; done
    _kill_recorded KILL $all
    i=0
    while [ $i -lt 25 ]; do
      desc=$(_pids_children $roots)
      for a in $desc; do case " $all " in *" $a "*) continue;; esac; all="$all $a"; _kill_recorded KILL $a; done
      a=; for p in $all; do kill -0 "$p" 2>/dev/null && a="$a $p"; done
      [ -z "$a" ] && break
      sleep 0.2; i=$((i+1))
    done
  fi
  if [ -n "$C" ] && [ -d "$C" ]; then
    if [ $fail -gt 0 ] && [ -n "${PIRUN_KEEP:-}" ]; then
      mkdir -p "$PIRUN_KEEP" 2>/dev/null && cp -R "$C" "$PIRUN_KEEP/$(basename "$C")" 2>/dev/null
    fi
    rm -rf "$C"
  fi
  C=
}

_sandbox_ok() {
  # probe once: real sandbox-exec must actually be able to apply the profile
  command -v sandbox-exec >/dev/null 2>&1 || return 1
  sandbox-exec -f "$C/all.sb" /usr/bin/true >/dev/null 2>&1
}

newcase() {
  local tb=/private/tmp; [ -d $tb ] || tb=/tmp
  C=$(mktemp -d $tb/pirun-case.XXXXXX) || { echo "isolation guard: no temp dir" >&2; exit 99; }
  C=$(cd "$C" && pwd -P) || { echo "isolation guard: no case dir" >&2; exit 99; }
  mkdir -p "$C/wd" "$C/agent" "$C/slots" "$C/state" "$C/holds" "$C/heavy"
  printf '(version 1)\n(allow default)\n' > "$C/all.sb"
  printf '10\n' > "$C/cpu"
  : > "$C/pids"
  export PISLOTS=$C/slots PISTATE=$C/state PIHOLDS=$C/holds PIHEAVYDIR=$C/heavy
  export PICPUCMD="cat $C/cpu" PIWAIT=1 PICPUSTEP=1 PICPUWIN=2 PINCPU=10 PISTARTS=50 PIPOOLSTART=8
  export FAKECOUNT=$C/count FAKELOG=$C/argv
  unset PIPOOLS PICAP PIRESUME PISESSROOT PI_FREEHAND QUEUED PIHARDCAP PICPUHI PICPULO \
    PIHOLDDEFAULT PILEAN PIMAXRESUME PIHEAVY PIHEAVYCMDS PIHEAVYPATH PIHEAVYREAL \
    PIHEAVYWAIT PIHEAVY_HELD PIREPORTTO PISLOTGRACE PIPOOLMAX PIPOOLSTEP PIPOOLIDLE \
    PIBIN PIRUN_REEXEC
  cat > "$C/fakepi.sh" <<'FAKEEOF'
#!/bin/bash
# fakepi.sh <pi args...> <mode>: the prompt (stdin when non-empty, else the last
# argument) picks the behaviour; its last whitespace-separated word is the mode.
# Writes its pid to $C/pids (passed via env FAKEPIDS or baked path).
pids_file=${FAKEPIDS:-}
if [ -n "$pids_file" ]; then echo $$ >> "$pids_file"; fi
_fake_stdin_tmp=
if [ -n "${FAKELOG:-}" ]; then
  _fake_stdin_file="$FAKELOG.stdin.$$"
else
  _fake_stdin_file=$(mktemp /private/tmp/fakepi-stdin.XXXXXX 2>/dev/null) || _fake_stdin_file=$(mktemp /tmp/fakepi-stdin.XXXXXX)
  _fake_stdin_tmp=$_fake_stdin_file
fi
cat > "$_fake_stdin_file"
_fake_from_stdin=0
if [ -s "$_fake_stdin_file" ]; then _fake_from_stdin=1; p=$(cat "$_fake_stdin_file"; printf x); p=${p%x}; p=${p%$'\n'}; else p=; for a; do p=$a; done; fi
if [ -n "${FAKELOG:-}" ]; then
  cat "$_fake_stdin_file" >> "$FAKELOG.stdin.all"; echo --end-- >> "$FAKELOG.stdin.all"; mv -f "$_fake_stdin_file" "$FAKELOG.stdin"
  printf '%s\n' "$@" > "$FAKELOG.args.$$"; mv -f "$FAKELOG.args.$$" "$FAKELOG.args"
  printf '%s\n' "$@" >> "$FAKELOG.args.all"; echo --end-- >> "$FAKELOG.args.all"
fi
if [ -n "$_fake_stdin_tmp" ]; then rm -f "$_fake_stdin_tmp"; fi
if [ -n "${FAKELOG:-}" ]; then printf '%s\n' "$*" > "$FAKELOG"; printf '%s\n' "$*" >> "$FAKELOG.all"; printf '%s\n' "$PATH" > "$FAKELOG.path"; pwd > "$FAKELOG.cwd"; env | grep '^PI_FREEHAND=' > "$FAKELOG.env" 2>/dev/null; env | grep '^PIRUN_REEXEC=' > "$FAKELOG.reexec" 2>/dev/null; fi
la=; for a; do la=$a; done
if [ "$_fake_from_stdin" = 0 ]; then
  case $la in
    @*) echo "file not found: $la" >&2; exit 1;;
    -*) echo "Unknown option: $la" >&2; exit 1;;
  esac
fi
n=1
if [ -n "${FAKECOUNT:-}" ]; then n=$(($(cat $FAKECOUNT 2>/dev/null || echo 0)+1)); echo $n > $FAKECOUNT; fi
case "$p" in "You were interrupted"*) m=$(cat $FAKECOUNT.mode 2>/dev/null);; *) m=${p##*[[:space:]]}; [ -n "${FAKECOUNT:-}" ] && echo "$m" > $FAKECOUNT.mode;; esac
case $m in
  finish) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  length) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}';;
  fail) echo boom >&2; exit 3;;
  slow) trap '[ -n "${FAKECOUNT:-}" ] && echo term >> $FAKECOUNT.sig; exit 143' TERM; echo '{"type":"tool_execution_start"}'; for i in $(seq 1 300); do sleep 0.2; done;;
  slowterm) _st_n=0; trap '_st_n=$((_st_n+1)); [ -n "${FAKECOUNT:-}" ] && echo term$_st_n >> $FAKECOUNT.sig; [ $_st_n -lt 2 ] && return 0; exit 143' TERM; echo '{"type":"tool_execution_start"}'; for i in $(seq 1 300); do sleep 0.2; done;;
  slowfinish) echo '{"type":"tool_execution_start"}'; sleep 3; echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  orphan) (sleep 1234) </dev/null >/dev/null 2>&1 & [ -n "${FAKECOUNT:-}" ] && echo $! > "$FAKECOUNT.orphan"; echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  slowpid) trap '[ -n "${FAKECOUNT:-}" ] && echo term >> $FAKECOUNT.sig; exit 143' TERM; [ -n "${FAKECOUNT:-}" ] && echo $$ > "$FAKECOUNT.pid"; echo '{"type":"tool_execution_start"}'; for i in $(seq 1 300); do sleep 0.2; done;;
  flaky) if [ $n = 1 ]; then echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  quota) if [ $n = 1 ]; then epoch=$(($(date +%s)+${FAKEOFFSET:-3})); [ -n "${FAKECOUNT:-}" ] && echo $epoch > ${FAKECOUNT}.reset; iso=$(python3 -I -c 'import datetime,sys; print(datetime.datetime.fromtimestamp(int(sys.argv[1]),datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$epoch"); echo "{\"type\":\"auto_retry_end\",\"success\":false,\"finalError\":\"429: [429]: Subscription quota exhausted. Your usage window resets at ${iso}.\"}"; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  cap) if [ $n -le 1 ]; then echo '{"type":"auto_retry_end","success":false,"finalError":"503: {\"message\":\"Service temporarily unavailable: all targets were skipped by pre-dispatch filters\",\"type\":\"service_unavailable\",\"code\":\"ALL_TARGETS_SKIPPED\"}"}'; exit 1; fi
       echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  slowcap) sleep 3; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
  down) echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
  resumeflaky) if [ $n = 1 ]; then echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  rejectresume) case " $* " in *" --continue "*) echo '{"type":"auto_retry_end","success":false,"finalError":"400: invalid_request_error: tool_use ids were found without tool_result blocks"}'; exit 1;; esac
         if [ $n = 1 ]; then echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  rejectresumecpu) case " $* " in *" --continue "*) [ -n "${FAKECPUFILE:-}" ] && (printf '100\n' > "$FAKECPUFILE") 2>/dev/null; sleep 2; echo '{"type":"auto_retry_end","success":false,"finalError":"400: invalid_request_error: tool_use ids were found without tool_result blocks"}'; exit 1;; esac
         if [ $n = 1 ]; then echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  alwaysmid) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
  exit65ev) echo '{"type":"agent_start"}'; exit 65;;
  exit124) exit 124;;
  exit124mark) [ -n "${FAKEMARK:-}" ] && : > "${FAKEMARK:?}"; exit 124;;
  exit126) exit 126;;
  exit126ev) echo '{"type":"agent_start"}'; exit 126;;
  exit127ev) echo '{"type":"agent_start"}'; exit 127;;
  exit200) echo '{"type":"agent_start"}'; exit 200;;
  exit255) echo '{"type":"agent_start"}'; exit 255;;
  segv) echo '{"type":"agent_start"}'; kill -SEGV $$;;
  usr1) echo '{"type":"agent_start"}'; kill -USR1 $$;;
  usr2) echo '{"type":"agent_start"}'; kill -USR2 $$;;
  aborted) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"aborted"}}';;
  modelerror) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"error"}}';;
  termignore) trap '' TERM INT HUP; echo '{"type":"agent_start"}'; for _ti in $(seq 1 120); do sleep 1; done;;
  writewd) if : > "$PWD/deny-probe" 2>/dev/null; then echo '{"type":"agent_start","writewd":"ok"}'; else echo '{"type":"agent_start","writewd":"denied"}'; fi;;
  noise) echo '{"type":"auto_retry_start","attempt":1,"errorMessage":"503 ALL_TARGETS_SKIPPED 429 resets at 2099-01-01T00:00:00Z"}'
         echo '{"type":"tool_execution_end","result":{"content":[{"type":"text","text":"grep 503 ALL_TARGETS_SKIPPED finalError 429"}]}}'
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
esac
FAKEEOF
  # bake the case pids path in as a fallback (pirun runs the fake under sandbox-exec; env is inherited there too)
  chmod +x "$C/fakepi.sh"
  export FAKEPIDS=$C/pids
  trap cleanup EXIT
  guard
}

runp() {
  guard
  local has_out=0 has_to=0 has_sb=0 has_cwd=0 has_pi=0 has_ad=0 has_model=0 has_th=0 a
  for a in "$@"; do case $a in --out) has_out=1;; --timeout) has_to=1;; --sandbox) has_sb=1;; --cwd) has_cwd=1;; --pi) has_pi=1;; --agent-dir) has_ad=1;; --model) has_model=1;; --thinking) has_th=1;; esac; done
  local args=()
  [ $has_out = 0 ] && args+=(--out "$C/out")
  [ $has_to = 0 ] && args+=(--timeout 30)
  [ $has_sb = 0 ] && args+=(--sandbox "$C/all.sb")
  [ $has_cwd = 0 ] && args+=(--cwd "$C/wd")
  [ $has_pi = 0 ] && args+=(--pi "$C/fakepi.sh")
  [ $has_ad = 0 ] && args+=(--agent-dir "$C/agent")
  [ $has_model = 0 ] && args+=(--model omniroute/codex/m1)
  [ $has_th = 0 ] && args+=(--thinking high)
  if _sandbox_ok; then
    "$PIRUN" "${args[@]}" "$@"
  else
    case $PATH in "$C/parkbin:"*) PATH="$_libdir/testbin:${PATH}" "$PIRUN" "${args[@]}" "$@";;
      *) PATH="$_libdir/testbin:$PATH" "$PIRUN" "${args[@]}" "$@";; esac
  fi
}

# assert_clean PFX [EXIT]: clean-state checker (H2). One check per item, each
# named "clean: <item>". Paths found in pirun.sh: $PFX.lock (mkdir+pid),
# $PFX.exit/.stop/.child, $PISTATE/cpu.lock|starts.lock|hardcap.lock and
# $PISTATE/pools/<pool>.lock and $PISLOTS/s<n> (mkdir dirs with pid files),
# tmp files $PFX*.tmp.*, $PISTATE/*.tmp.* , $PIHOLDS/*.tmp.*, and hold files
# $PIHOLDS/<pool> (pool_write writes the hold-END epoch there, meant to outlive
# a run; no pid field). Item 7 "clean: holds" is well-formed iff every regular
# hold file (not *.tmp.*, which is item 2) holds exactly one non-negative
# integer line; a missing $PIHOLDS dir or no hold files passes.
_clean_tmp_bad() { # _clean_tmp_bad FILE...: true when any *.tmp.* has a dead pid suffix
  local f suf
  for f in "$@"; do
    [ -e "$f" ] || continue
    suf=${f##*.tmp.}
    case $suf in ''|*[!0-9]*) return 0;; esac
    kill -0 "$suf" 2>/dev/null || return 0
  done
  return 1
}
_clean_owns_bad() { # _clean_owns_bad PIDFILE...: true when a pid file names a dead pid
  local f v
  for f in "$@"; do
    [ -f "$f" ] || continue
    v=$(cat "$f" 2>/dev/null)
    case $v in ''|*[!0-9]*) continue;; esac
    kill -0 "$v" 2>/dev/null || return 0
  done
  return 1
}
_clean_stop_ok() { # _clean_stop_ok PFX: .stop parses, state != running, exit == .exit
  local pfx=$1 ev=
  [ -f "$pfx.exit" ] || return 0
  ev=$(tr -d ' \t\r\n' < "$pfx.exit" 2>/dev/null)
  python3 -I -B -c 'import json,sys
try:
    d=json.load(open(sys.argv[1]))
except Exception: sys.exit(1)
if not isinstance(d,dict): sys.exit(1)
if d.get("state")=="running": sys.exit(1)
if str(d.get("exit")) != sys.argv[2]: sys.exit(1)
' "$pfx.stop" "$ev" 2>/dev/null
}
_clean_child_ok() { # _clean_child_ok PFX: .child absent/empty, or its last field is a dead/absent pid
  local pfx=$1 v last
  [ -f "$pfx.child" ] || return 0
  v=$(tr -s ' \t\r\n' ' ' < "$pfx.child" 2>/dev/null)
  v=${v# }; v=${v% }
  [ -n "$v" ] || return 0
  last=${v##* }
  case $last in ''|*[!0-9]*) return 1;; esac
  ! kill -0 "$last" 2>/dev/null
}
_clean_holds_bad() { # _clean_holds_bad: true when any $PIHOLDS/<pool> is not exactly one non-negative integer line
  local f v n
  [ -n "${PIHOLDS:-}" ] && [ -d "$PIHOLDS" ] || return 1
  for f in "$PIHOLDS"/*; do
    [ -f "$f" ] || continue
    case $f in *.tmp.*) continue;; esac
    n=$(awk 'END { print NR+0 }' "$f" 2>/dev/null)
    [ "$n" = 1 ] || return 0
    v=$(cat "$f" 2>/dev/null)
    case $v in ''|*[!0-9]*) return 0;; esac
  done
  return 1
}
_generic_pidword_bad() { # _generic_pidword_bad PFX PID: true when any regular file under $C (except $C/pids, test logs, the run record and PREFIX.paths) names PID as a whole word
  local _pfx=$1 _pid=$2 _f _hit=0 _v
  case $_pid in ''|*[!0-9]*) return 1;; esac
  [ -n "$C" ] && [ -d "$C" ] || return 1
  while IFS= read -r _f; do
    [ -n "$_f" ] || continue
    case $_f in "$C/pids"|"$C/park/"*|"$C"/*.paths|"$_pfx.stop"|"${_pfx}.paths"|"$C"/*.log|"$C/cap.txt"|"$C/gcap.txt"|"$C"/d*/out.stop|"$C"/*.stop) continue;; esac
    case $_f in */pid|*.lock/pid) continue;; esac
    _v=$(python3 -I -B -c 'import re,sys
try:
    t=open(sys.argv[1],errors="ignore").read()
except OSError: sys.exit(0)
sys.exit(0 if re.search(r"(?<![0-9])" + sys.argv[2] + r"(?![0-9])", t) else 1)' "${_f:?}" "$_pid" 2>/dev/null)
    if [ $? = 0 ]; then _hit=1; break; fi
  done <<EOF_GENERIC
$(find "$C" -type f 2>/dev/null)
EOF_GENERIC
  [ $_hit = 1 ]
}
_generic_locks_bad() { # true when any *.lock dir or *.tmp.<deadpid> / *.<deadpid>.tmp file remains under $C (except $C/park; live-pid tmps belong to other runs)
  local _f _suf
  [ -n "$C" ] && [ -d "$C" ] || return 1
  while IFS= read -r _f; do
    [ -n "$_f" ] || continue
    case $_f in "$C/park/"*) continue;; esac
    _suf=
    case $_f in
      *.tmp.*) _suf=${_f##*.tmp.};;
      *.tmp) _suf=${_f%.tmp}; _suf=${_suf##*.};;
    esac
    case $_suf in ''|*[!0-9]*) : ;;
      *) kill -0 "$_suf" 2>/dev/null && continue ;;
    esac
    return 0
  done <<EOF_GENERIC_LOCKS
$(find "$C" \( -path "$C/park" -prune \) -o \( -name '*.lock' -o -name '*.tmp.*' -o -name '*.[0-9]*.tmp' \) -print 2>/dev/null)
EOF_GENERIC_LOCKS
  return 1
}
_generic_procs_bad() { # true when a process command line naming $C is visible: /proc on Linux, else a test-owned sleeper recorded in $C/pids naming $C in its marker file
  local _own="" _p _line _pid _cmd
  [ -n "$C" ] && [ -d "$C" ] || return 1
  if [ -d /proc ] && [ -n "$(ls /proc 2>/dev/null | head -1)" ]; then
    while IFS= read -r _line; do
      [ -n "$_line" ] || continue
      _pid=$(printf '%s' "$_line" | cut -d' ' -f1)
      _cmd=$(printf '%s' "$_line" | cut -d' ' -f2-)
      case $_pid in ''|*[!0-9]*) continue;; esac
      [ "$_pid" = "$$" ] && continue
      case $_cmd in *"_generic_procs_bad"*) continue;; esac
      case $_cmd in *"$C"*) return 0;; esac
    done <<EOF_GENERIC_PROCS
$(python3 -I -B -c 'import glob,os
for f in glob.glob("/proc/[0-9]*/cmdline"):
    try: c=open(f,"rb").read().replace(b"\x00",b" ").decode(errors="ignore").strip()
    except OSError: continue
    if c: print(f.split("/")[2] + " " + c)' 2>/dev/null)
EOF_GENERIC_PROCS
    return 1
  fi
  # macOS in this sandbox: ps is denied for other pids, so fall back to the
  # test-owned processes recorded in $C/pids whose marker names $C and live.
  if [ -f "$C/pids" ]; then
    while read -r _p; do
      case $_p in ''|*[!0-9]*) continue;; esac
      kill -0 "$_p" 2>/dev/null || continue
      [ -e "$C/procalive.$_p" ] && return 0
    done < "$C/pids"
  fi
  return 1
}
assert_clean_generic() { # assert_clean_generic PFX PID: generic clean checks against dead pirun PID
  local pfx=$1 deadpid=${2:-}
  check "clean: generic pid word" '! _generic_pidword_bad "$pfx" "$deadpid"' "$pfx"
  check "clean: generic locks and tmps" '! _generic_locks_bad' "$pfx"
  check "clean: generic case processes" '! _generic_procs_bad' "$pfx"
}
assert_clean() { # assert_clean PFX [EXIT]
  local pfx=$1 want=${2:-} slots="" plocks="" f d v tmps="" owners=""
  check "clean: out lock absent" '[ ! -e "$pfx.lock" ]' "$pfx"
  tmps=""
  for f in "$pfx"*.tmp.* "$PISTATE"/*.tmp.* "$PISTATE"/pools/*.tmp.* "$PIHOLDS"/*.tmp.*; do [ -e "$f" ] && tmps="$tmps $f"; done
  check "clean: tmp files" '! _clean_tmp_bad $tmps' "$pfx"
  v=
  [ -f "$pfx.exit" ] && v=$(tr -d ' \t\r\n' < "$pfx.exit" 2>/dev/null)
  check "clean: exit file" '[ -n "$v" ] && case $v in ""|*[!0-9-]*) false;; *) [ -z "$want" ] || [ "$v" = "$want" ];; esac' "$pfx"
  check "clean: stop record" '_clean_stop_ok "$pfx"' "$pfx"
  check "clean: child pid" '_clean_child_ok "$pfx"' "$pfx"
  slots=""; [ -n "${PISLOTS:-}" ] && [ -d "$PISLOTS" ] && for d in "$PISLOTS"/s*; do [ -d "$d" ] && slots="$slots $d/pid"; done
  plocks=""; [ -n "${PISTATE:-}" ] && [ -d "$PISTATE/pools" ] && for f in "$PISTATE"/pools/*.lock; do [ -d "$f" ] && plocks="$plocks $f/pid"; done
  owners="${slots} ${PISTATE:-/nonexistent}/cpu.lock/pid ${PISTATE:-/nonexistent}/starts.lock/pid ${PISTATE:-/nonexistent}/hardcap.lock/pid ${plocks}"
  check "clean: slot and lock owners" '! _clean_owns_bad $owners' "$pfx"
  check "clean: holds" '! _clean_holds_bad' "$pfx"
  local _deadpid=""
  [ -f "$pfx.stop" ] && _deadpid=$(field "$pfx" pid)
  case $_deadpid in ''|*[!0-9]*) :;; *) assert_clean_generic "$pfx" "$_deadpid";; esac
}



real_tool() { # real_tool NAME [SKIPDIR...]: print the absolute path of the first
  # executable NAME on the harness PATH, skipping any PATH entry listed in
  # SKIPDIR... (the caller's own shim dirs, e.g. $C/toshim, so a case shim is
  # never chosen as the "real" tool). Empty PATH entries are skipped, never
  # treated as the cwd. Prints nothing and returns 1 when NAME is not found.
  # Portable bash 3.2: iterate over PATH split on ':' (no type -P).
  local _name=${1:-} _d="" _rest="" _cand=""
  [ -n "$_name" ] || return 1
  case $_name in */*) [ -x "$_name" ] && { printf '%s\n' "$_name"; return 0; }; return 1;; esac
  shift 2>/dev/null || :
  _rest=${PATH:-}
  while [ -n "$_rest" ]; do
    case $_rest in
      *:*)
        _d=${_rest%%:*}
        _rest=${_rest#*:}
        ;;
      *)
        _d=$_rest
        _rest=
        ;;
    esac
    [ -n "$_d" ] || continue
    case $_d in /*) :;; *) continue;; esac
    local _hit=0 _s=""
    for _s in "$@"; do [ -n "$_s" ] && [ "$_d" = "$_s" ] && _hit=1; done
    [ $_hit = 0 ] || continue
    _cand="$_d/$_name"
    if [ -x "$_cand" ]; then printf '%s\n' "$_cand"; return 0; fi
  done
  return 1
}

# park helper (H1): park a command at an exact point so a later batch can
# SIGKILL pirun there. No change to pirun.sh: the shim is only on the test's
# PATH. park NAME CMD GLOB makes $C/parkbin/CMD (once per CMD; several parks
# on one CMD, in creation order, checked first match wins, each NAME once).
# The real CMD and the shim's helpers (ps, tr, sleep) are resolved to absolute
# paths at park time by real_tool, on a PATH without $C/parkbin, and baked in as
# literals. The shim reads its config with read and never resolves a name through
# PATH. On a GLOB match of "$*" the shim records its pid,
# touches NAME.hit, then polls (0.05s) for NAME.go (exec the real CMD) or for
# its starting parent dying (exit 1 without running the real CMD, so a shim
# completing a mkdir after pirun was killed cannot fake a leak). Non-matching
# calls exec the real CMD at once. park_path prints "$C/parkbin:$PATH"; runp
# only prepends testbin when sandbox-exec is unusable, so parkbin stays first
# for pirun itself, and inside pirun's children parkbin precedes the rest.
park() {
  local name=$1 cmd=$2 glob=$3 pb=$C/parkbin pd=$C/park real= _pb _base _ps_abs _tr_abs _sl_abs
  case $cmd in /*) _base=$(basename "$cmd");; *) _base=$cmd;; esac
  [ -n "$C" ] || { echo "park: no case dir" >&2; return 1; }
  _pb=$C/parkbin
  real=$(real_tool "$cmd" "$pb" 2>/dev/null); case $real in /*) :;; *) real=;; esac
  [ -n "$real" ] || { echo "park: cannot find real $cmd" >&2; return 1; }
  mkdir -p "$pb" "$pd" || return 1
  if [ ! -e "$pb/$_base.parkconf" ]; then
    _ps_abs=$(real_tool ps "$pb" 2>/dev/null) && _tr_abs=$(real_tool tr "$pb" 2>/dev/null) && _sl_abs=$(real_tool sleep "$pb" 2>/dev/null) || { echo "park: cannot find ps, tr or sleep" >&2; return 1; }
    printf '%s\n' "$real" > "$pb/$_base.parkconf"
    {
      printf '#!/bin/bash\n'
      printf '_case=%s\n' "$C"
      printf '_pb=%s\n' "$_pb"
      printf '_cmd=%s\n' "$_base"
      printf '_parent=$PPID\n'
      printf '_ps_bin=%s\n' "$_ps_abs"
      printf '_tr_bin=%s\n' "$_tr_abs"
      printf '_sl_bin=%s\n' "$_sl_abs"
      cat <<'PARKNOW'
_gparent=$("$_ps_bin" -o ppid= -p "$_parent" 2>/dev/null | "$_tr_bin" -d ' '); _psrc=$?
case $_gparent in ''|*[!0-9]*) _gparent=;; esac
[ "$_psrc" = 0 ] && [ -n "$_gparent" ] && [ "$_gparent" != 1 ] || _gparent=
_real=
[ -r "$_pb/$_cmd.parkconf" ] && IFS= read -r _real < "$_pb/$_cmd.parkconf"
case $_real in
  "$_pb"/*|"$0") echo "park: shim would run itself: $_cmd -> $_real" >&2; exit 126;;
esac
_dv=PARKDEPTH_$_cmd
_dn=$(( ${!_dv:-0} + 1 ))
if [ "$_dn" -gt 3 ]; then echo "park: shim depth limit: $_cmd" >&2; exit 126; fi
export "$_dv=$_dn"
_args="$*"
_parked=
while read -r _pn _pg; do
  [ -n "$_pn" ] || continue
  case $_args in $_pg)
    if [ ! -e "$_case/park/$_pn.hit" ]; then
      echo $$ > "$_case/park/$_pn.pid"
      : > "$_case/park/$_pn.hit"
      _parked=$_pn
    fi
    break;;
  esac
done < "$_pb/$_cmd.parks"
if [ -n "$_parked" ]; then
  while [ ! -e "$_case/park/$_parked.go" ]; do
    kill -0 "$_parent" 2>/dev/null || exit 1
    [ -n "$_gparent" ] && { kill -0 "$_gparent" 2>/dev/null || exit 1; }
    "$_sl_bin" 0.05
  done
fi
exec "$_real" "$@"
PARKNOW
    } > "$pb/$_base"
    chmod +x "$pb/$_base"
    : > "$pb/$_base.parks"
  fi
  printf '%s %s\n' "$name" "$glob" >> "$pb/$_base.parks"
}
park_path() { printf '%s' "$C/parkbin:$PATH"; }
park_capped() { # park_capped SECS MAXPROCS CMD...: run CMD in its own process group with an alarm of SECS and a process cap of base+MAXPROCS for this uid (base counted just before the run; ps first, pgrep when ps cannot run). On the alarm the handler SIGKILLs the whole group, so a blocked waitpid cannot delay it. Exit 124 on the alarm, 125 when the count or cap cannot be set, 128+N when CMD dies of signal N, else CMD's status. Absolute paths only; prints nothing extra.
  local secs=$1 maxp=$2 uidn out base lim
  shift 2
  case $secs in ''|*[!0-9]*) echo "park_capped: bad SECS" >&2; return 125;; esac
  case $maxp in ''|*[!0-9]*) echo "park_capped: bad MAXPROCS" >&2; return 125;; esac
  uidn=$(/usr/bin/id -u 2>/dev/null) || uidn=
  case $uidn in ''|*[!0-9]*) echo "park_capped: no uid" >&2; return 125;; esac
  out=$(/bin/ps -U "$uidn" 2>/dev/null) || out=
  [ -n "$out" ] || out=$(/usr/bin/pgrep -u "$uidn" 2>/dev/null)
  [ -n "$out" ] || { echo "park_capped: cannot count processes" >&2; return 125; }
  base=$(printf '%s\n' "$out" | /usr/bin/wc -l)
  base=${base//[[:space:]]/}
  case $base in ''|*[!0-9]*) echo "park_capped: cannot count processes" >&2; return 125;; esac
  lim=$((base + maxp))
  /usr/bin/perl -e 'use strict; use warnings; use Errno qw(EINTR);
my ($secs, $lim, @cmd) = @ARGV;
my $timed = 0;
my $pid = fork();
die "park_capped: fork: $!\n" unless defined $pid;
if ($pid == 0) {
  setpgrp(0, 0) or exit 125;
  exec "/bin/bash", "-c", q{ulimit -u "$1" || exit 125; shift; exec "$@"}, "capped", $lim, @cmd;
  exit 127;
}
setpgrp($pid, $pid);
$SIG{ALRM} = sub { $timed = 1; kill "KILL", -$pid; };
alarm $secs;
my $st = 0;
while (1) {
  my $r = waitpid($pid, 0);
  if ($r == $pid) { $st = $?; last; }
  next if $r == -1 && $! == EINTR;
  last;
}
alarm 0;
kill "KILL", -$pid;
exit 124 if $timed;
exit(128 + ($st & 127)) if $st & 127;
exit($st >> 8);
' "$secs" "$lim" "$@"
}
park_wait() { # park_wait NAME [SECS=10]: 0 when NAME.hit exists, 1 on timeout
  local n=$1 s=${2:-10} i=0 max
  max=$((s*20))
  while [ $i -lt "$max" ]; do [ -e "$C/park/$n.hit" ] && return 0; sleep 0.05; i=$((i+1)); done
  [ -e "$C/park/$n.hit" ]
}
park_go() { mkdir -p "$C/park"; : > "$C/park/$1.go"; }
park_pid() { cat "$C/park/$1.pid" 2>/dev/null; }
