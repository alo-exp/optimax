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

cleanup() {
  local p
  if [ -n "$C" ] && [ -f "$C/pids" ]; then
    while read -r p; do case $p in ''|*[!0-9]*) continue;; esac; kill "$p" 2>/dev/null; done < "$C/pids"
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
    PATH="$_libdir/testbin:$PATH" "$PIRUN" "${args[@]}" "$@"
  fi
}

# assert_clean PFX [EXIT]: clean-state checker (H2). STUB for RED-1: item 3 only.
assert_clean() {
  local pfx=$1 want=${2:-} v=
  [ -f "$pfx.exit" ] && v=$(cat "$pfx.exit" 2>/dev/null)
  check "clean: exit file" '[ -n "$v" ] && case $v in ""|*[!0-9-]*) false;; *) [ -z "$want" ] || [ "$v" = "$want" ];; esac' "$pfx"
}
