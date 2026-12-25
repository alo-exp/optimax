#!/bin/bash
# test-fixes.sh: focused regression cases for pirun.sh, one function per case (t_<id>_<behaviour>).
# Usage: test-fixes.sh [-k GLOB] [-l]
#   -k GLOB   run only cases whose name matches GLOB
#   -l        list case names, run none
# Each case runs in its own subshell with its own newcase (see testlib.sh).
# Prints "pass=N fail=M"; exits non-zero on any failure, or if -k matched nothing.
# Timing cases carry _timing_ in their name. Light only: use a fake pi, never real pi.
HERE=$(cd "$(dirname "$0")" && pwd -P)
. "$HERE/testlib.sh"

t_harness_guard_aborts_on_real_state() {
  local out rc
  PISTATE=$HOME/.local/state/piruntest-$RANDOM
  out=$({ guard; } 2>&1); rc=$?
  check "guard aborts, exit 99" '[ $rc = 99 ]' ""
  check "guard names PISTATE" 'case $out in *"isolation guard: PISTATE"*) true;; *) false;; esac' ""
  check "guard touched nothing under HOME" '[ ! -e "$PISTATE" ]' ""
}

t_harness_guard_passes_case_dir() {
  local rc
  guard; rc=$?
  check "guard passes case dir" '[ $rc = 0 ]' ""
}

t_harness_smoke_finish() {
  local rc
  runp --prompt finish; rc=$?
  check "smoke finish: exit 0" '[ $rc = 0 ]' "$C/out"
  check "smoke finish: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
}

t_harness_fake_stdin_prompt() {
  local rc left f
  printf 'a b finish\n' | "$C/fakepi.sh" -p --mode json > "$C/c1.stdout" 2> "$C/c1.stderr"; rc=$?
  printf 'a b finish\n' > "$C/c1.expected-stdin"
  printf 'a b finish\n--end--\n' > "$C/c1.expected-tail"
  printf '%s\n' -p --mode json > "$C/c1.expected-args"
  if [ -f "$FAKELOG.stdin.all" ]; then tail -2 "$FAKELOG.stdin.all" > "$C/c1.actual-tail" 2>/dev/null; else : > "$C/c1.actual-tail"; fi
  left=
  for f in "$FAKELOG".stdin.[0-9]*; do [ -e "$f" ] && left=$f; done
  check "fake stdin: rc 0" '[ $rc = 0 ]' ""
  check "fake stdin: stopReason stop message_end" 'grep -q "\"type\":\"message_end\"" "$C/c1.stdout" && grep -q "\"stopReason\":\"stop\"" "$C/c1.stdout"' ""
  check "fake stdin: FAKELOG.stdin exact" 'cmp -s "$C/c1.expected-stdin" "$FAKELOG.stdin"' ""
  check "fake stdin: FAKELOG.stdin.all ends with line and --end--" 'cmp -s "$C/c1.expected-tail" "$C/c1.actual-tail"' ""
  check "fake stdin: FAKELOG.args exact" 'cmp -s "$C/c1.expected-args" "$FAKELOG.args"' ""
  check "fake stdin: no per-pid stdin file left" '[ -z "$left" ]' ""
}

t_harness_fake_argv_prompt() {
  local rc
  "$C/fakepi.sh" -p --mode json length < /dev/null > "$C/c2.stdout" 2> "$C/c2.stderr"; rc=$?
  check "fake argv: rc 0" '[ $rc = 0 ]' ""
  check "fake argv: stopReason length" 'grep -q "\"stopReason\":\"length\"" "$C/c2.stdout"' ""
  check "fake argv: FAKELOG.stdin exists empty" '[ -f "$FAKELOG.stdin" ] && [ ! -s "$FAKELOG.stdin" ]' ""
  check "fake argv: FAKELOG.args ends with length" '[ -f "$FAKELOG.args" ] && [ "$(tail -1 "$FAKELOG.args")" = length ]' ""
}

t_harness_fake_parse_at_dash() {
  local rca rcb erra errb outa outb
  "$C/fakepi.sh" -p --mode json @x < /dev/null > "$C/c3a.stdout" 2> "$C/c3a.stderr"; rca=$?
  "$C/fakepi.sh" -p --mode json -x < /dev/null > "$C/c3b.stdout" 2> "$C/c3b.stderr"; rcb=$?
  erra=$(cat "$C/c3a.stderr"); errb=$(cat "$C/c3b.stderr")
  outa=$(cat "$C/c3a.stdout"); outb=$(cat "$C/c3b.stdout")
  check "fake parse: @x rc 1" '[ $rca = 1 ]' ""
  check "fake parse: @x stdout empty" '[ -z "$outa" ]' ""
  check "fake parse: @x stderr file not found" '[ "$erra" = "file not found: @x" ]' ""
  check "fake parse: -x rc 1" '[ $rcb = 1 ]' ""
  check "fake parse: -x stdout empty" '[ -z "$outb" ]' ""
  check "fake parse: -x stderr Unknown option" '[ "$errb" = "Unknown option: -x" ]' ""
}

t_harness_fake_resume_whole_prompt() {
  local rc1 rc2
  printf 'finish\n' > "$FAKECOUNT.mode"
  printf 'You were interrupted. go on length\n' | "$C/fakepi.sh" --continue > "$C/c4a.stdout" 2> "$C/c4a.stderr"; rc1=$?
  printf '* $(touch %s/PWNED) finish\n' "$C" | "$C/fakepi.sh" -p --mode json > "$C/c4b.stdout" 2> "$C/c4b.stderr"; rc2=$?
  check "fake resume: rc 0" '[ $rc1 = 0 ] && [ $rc2 = 0 ]' ""
  check "fake resume: stopReason stop from mode file" 'grep -q "\"stopReason\":\"stop\"" "$C/c4a.stdout"' ""
  check "fake resume: stopReason stop for glob prompt" 'grep -q "\"stopReason\":\"stop\"" "$C/c4b.stdout"' ""
  check "fake resume: glob prompt did not execute" '[ ! -e "$C/PWNED" ]' ""
}



t_harness_real_tool_follows_path() {
  # r5m cycle 2: real_tool must follow the harness PATH (macOS-15 CI puts the
  # real timeout only in gnubin, prepended to PATH; /usr/bin/timeout does not
  # exist there). Skip dirs are passed explicitly as args 2..; the finalize
  # cases pass their own shim dir ($C/toshim, $C/toshim2) so a case shim is
  # never chosen, while $C/gnubin below is a stand-in for the CI gnubin dir
  # and is NOT passed as a skip.
  local_gnubin="$C/gnubin" _shimdir="$C/toshim" got="" rc=0
  mkdir -p "${local_gnubin:?}" "${_shimdir:?}"
  printf '#!/bin/bash\nexit 0\n' > "${local_gnubin:?}/timeout"
  printf '#!/bin/bash\nexit 0\n' > "${_shimdir:?}/timeout"
  chmod +x "${local_gnubin:?}/timeout" "${_shimdir:?}/timeout"
  got=$(export PATH="${local_gnubin:?}:/usr/bin:/bin"; real_tool timeout "${_shimdir:?}")
  check "real_tool follows harness PATH (gnubin timeout)" '[ "$got" = "$local_gnubin/timeout" ]' ""
  echo "     real_tool follows PATH: got=$got want=$local_gnubin/timeout"
  got=$(export PATH="${_shimdir:?}:${local_gnubin:?}:/usr/bin:/bin"; real_tool timeout "${_shimdir:?}")
  check "real_tool skips a listed shim dir first on PATH" '[ "$got" = "$local_gnubin/timeout" ]' ""
  echo "     real_tool skip shim: got=$got want=$local_gnubin/timeout"
  mkdir -p "$C/cwdtest"
  printf '#!/bin/bash\nexit 0\n' > "$C/cwdtest/timeout"
  chmod +x "$C/cwdtest/timeout"
  got=$(cd "$C/cwdtest" && export PATH=":/nonexistent-r5m-dir"; real_tool timeout "$C/no-such-tool-dir")
  check "real_tool empty PATH entry is not cwd" '[ -z "$got" ]' ""
  echo "     real_tool empty entry: got=[$got]"
  got=$(export PATH="/nonexistent-r5m-dir"; real_tool timeout "$C/no-such-tool-dir"); rc=$?
  check "real_tool missing tool prints nothing" '[ -z "$got" ]' ""
  check "real_tool missing tool returns non-zero" '[ $rc -ne 0 ]' ""
}

t_harness_newcase_clears_ambient_settings() {
  # r6-7 cycle 4 RED: PIPOOLS and PICAP are exported ambiently and listed
  # below; dropping them from testlib.sh's newcase unset list
  # (mutant r6-7-testlib-keep-picap.patch) must fail this case.
  local callerroot stillfile innerfile innerdir runlog runrc rc rrc leftdirs d v val innerleft
  callerroot=$C/callerroot
  mkdir -p "$callerroot"
  stillfile=$C/still-set.txt
  innerfile=$C/inner-case.txt
  runlog=$C/inner-run.log
  runrc=$C/inner-run.rc
  (
    export PIRESUME=0 PISESSROOT="$callerroot" PI_FREEHAND=1 QUEUED=1 PIHARDCAP=1 PIPOOLS="$callerroot/pools" PICAP=1
    export PICPUHI=99 PICPULO=1 PIHOLDDEFAULT=0 PILEAN=0 PIMAXRESUME=9
    export PIHEAVY=9 PIHEAVYCMDS=zz-no-match PIHEAVYPATH=1 PIHEAVYREAL=/bin/true PIHEAVYWAIT=9 PIHEAVY_HELD=1
    export PIREPORTTO=9 PISLOTGRACE=9 PIPOOLMAX=9 PIPOOLSTEP=9 PIPOOLIDLE=9 PIBIN=zz-no-pi PIRUN_REEXEC=0
    . "$HERE/testlib.sh"
    newcase
    trap - EXIT
    printf '%s\n' "$C" > "$innerfile"
    : > "$stillfile"
    for v in PIRESUME PISESSROOT PI_FREEHAND QUEUED PIHARDCAP PIPOOLS PICAP PICPUHI PICPULO PIHOLDDEFAULT PILEAN PIMAXRESUME PIHEAVY PIHEAVYCMDS PIHEAVYPATH PIHEAVYREAL PIHEAVYWAIT PIHEAVY_HELD PIREPORTTO PISLOTGRACE PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PIBIN PIRUN_REEXEC; do
      val=
      eval "val=\${$v+set}"
      [ -n "$val" ] && printf '%s\n' "$v" >> "$stillfile"
    done
    runp --prompt finish > "$runlog" 2>&1
    printf '%s\n' "$?" > "$runrc"
  )
  rc=$?
  rrc=$(cat "$runrc" 2>/dev/null)
  innerdir=$(cat "$innerfile" 2>/dev/null)
  leftdirs=
  for d in "$callerroot"/*; do [ -d "$d" ] && leftdirs="$leftdirs ${d##*/}"; done
  if [ -s "$stillfile" ]; then echo "newcase clears: still set: $(tr '\n' ' ' < "$stillfile")"; fi
  if [ -n "$leftdirs" ]; then echo "newcase clears: callerroot gained:$leftdirs"; fi
  check "newcase clears: inner subshell and runp finish ok" '[ $rc = 0 ] && [ "$rrc" = 0 ]' ""
  check "newcase clears: no name in THE LIST still set" '[ ! -s "$stillfile" ]' ""
  check "newcase clears: no dir under caller PISESSROOT" '[ -z "$leftdirs" ]' ""
  if [ -n "$innerdir" ]; then case $innerdir/ in "$C"/*) rm -rf "${innerdir:?}";; esac; fi
  # r6-H4 D (fix): the recorded inner dir is a pirun-case dir of its own, not $C
  case $innerdir in /private/tmp/pirun-case.*) [ "$innerdir" != "$C" ] && rm -rf "${innerdir:?}";; esac
  # r6-H4 D: the inner case dir is a fresh mktemp dir under /private/tmp, not under
  # $C. It must be gone after this case's own removal step above.
  innerleft=0; case $innerdir in /private/tmp/pirun-case.*) [ -d "$innerdir" ] && innerleft=1;; esac
  check "newcase clears: inner case dir is gone after the case's own teardown" '[ -n "$innerdir" ] && [ "$innerleft" = 0 ]' ""
}
t_harness_pirun_top_clears_ambient_settings() {
  # r6-7 cycle 4 RED (see the note at the unset check below): PIPOOLS and
  # PICAP join THE LIST; test-pirun.sh's top unset names neither at HEAD.
  local top before missing=""
  top=$(awk '/^[[:space:]]*cat > \$T\/fakepi\.sh/{exit} {print}' "$HERE/test-pirun.sh")
  before=$(printf '%s\n' "$top" | awk '/^export PISLOTS=/{exit} {print}')
  for v in PIRESUME PISESSROOT PI_FREEHAND QUEUED PIPOOLS PICAP PICPUHI PICPULO PIHOLDDEFAULT PILEAN PIMAXRESUME PIHEAVY PIHEAVYCMDS PIHEAVYPATH PIHEAVYREAL PIHEAVYWAIT PIHEAVY_HELD PIREPORTTO PISLOTGRACE PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PIBIN PIRUN_REEXEC; do
    case " $before " in *" $v "*) :;; *) missing="$missing $v";; esac
  done
  if [ -n "$missing" ]; then echo "pirun top: unset before export PISLOTS names missing:$missing"; fi
  # r6-7 cycle 4 RED: PIPOOLS and PICAP join THE LIST here. test-pirun.sh's
  # top unset (before export PISLOTS) names neither (verified at HEAD), and
  # its later export PICAP=1 / unset PICAP pair is deliberate test setup,
  # not ambient clearing; the "except PIHARDCAP" wording stays because
  # PIHARDCAP is exported =2 on that line by design. If the top unset is
  # later extended with PIPOOLS/PICAP this check passes unchanged.
  check "pirun top: unset names every LIST name except PIHARDCAP" '[ -z "$missing" ]' ""
  check "pirun top: export PISLOTS line present" 'printf "%s\n" "$top" | grep -q "^export PISLOTS="' ""
  check "pirun top: PIHARDCAP=2 still set on export line" 'grep -q "PIHARDCAP=2" "$HERE/test-pirun.sh"' ""
  check "pirun top: unset does not name PIHEAVYDIR PISTATE PISLOTS PIHOLDS" '! printf "%s\n" "$before" | grep "^[[:space:]]*unset" | grep -Eq "(PIHEAVYDIR|PISTATE|PISLOTS|PIHOLDS)"' ""
}

t_harness_slowpid_trap_before_pid() {
  local line before after
  line=$(grep 'slowpid)' "$HERE/testlib.sh" | head -1)
  before=$(printf '%s' "$line" | awk '{ i=index($0,"trap"); print substr($0,1,i-1) }')
  after=$(printf '%s' "$line" | awk '{ i=index($0,"trap"); print substr($0,i) }')
  check "slowpid: trap appears before pid write" '! printf "%s" "$before" | grep -q "FAKECOUNT.pid" && printf "%s" "$after" | grep -q "trap"' ""
  check "slowpid: pid write appears after trap" 'printf "%s" "$after" | grep -q "FAKECOUNT.pid"' ""
}

# rec FILE N: print record N (1-based) of a --end---separated log ($FAKELOG.stdin.all / .args.all)
rec() { awk -v n="$2" 'BEGIN { r=1 } /^--end--$/ { r++; next } r==n' "$1"; }

t_prompt_at_leading_finishes() {
  local rc
  printf '@x finish\n' > "$C/expected-stdin"
  runp --prompt '@x finish'; rc=$?
  check "prompt @: exit 0" '[ $rc = 0 ]' "$C/out"
  check "prompt @: .exit 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "prompt @: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "prompt @: last_stop_reason stop" '[ "$(field $C/out last_stop_reason)" = stop ]' "$C/out"
  check "prompt @: FAKELOG.stdin exact" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/out"
}

t_prompt_dash_leading_finishes() {
  local rc
  printf '%s\n' '- [ ] finish' > "$C/expected-stdin"
  runp --prompt '- [ ] finish'; rc=$?
  check "prompt dash: exit 0" '[ $rc = 0 ]' "$C/out"
  check "prompt dash: .exit 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "prompt dash: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "prompt dash: last_stop_reason stop" '[ "$(field $C/out last_stop_reason)" = stop ]' "$C/out"
  check "prompt dash: FAKELOG.stdin exact" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/out"
  check "prompt dash: no args line is the prompt or starts with dash-space" '[ -f "$FAKELOG.args" ] && ! grep -qxF -- "- [ ] finish" "$FAKELOG.args" && ! grep -qE "^- " "$FAKELOG.args"' "$C/out"
}

t_prompt_empty_no_positional() {
  # retrospective guard (after cycle 1 green): empty prompt -> one newline on stdin, argv ends at --thinking high
  local rc
  printf '\n' > "$C/expected-stdin"
  runp --prompt ''; rc=$?
  check "prompt empty: FAKELOG.stdin exactly one newline" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/out"
  check "prompt empty: FAKELOG.args last line high" '[ -f "$FAKELOG.args" ] && [ "$(tail -1 "$FAKELOG.args")" = high ]' "$C/out"
  check "prompt empty: exit matches pre-green empty-prompt run (0/finished on RED-1 scratch)" '[ $rc = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ] && [ "$(field $C/out reason)" = finished ]' "$C/out"
}

t_doc_prompt_on_stdin() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh prow
  prow=$(grep -F -- '--prompt TEXT' "$readme" 2>/dev/null | sed -n '/^|/p' | head -1)
  check "doc stdin: README prompt row says sent on pi stdin" 'printf "%s" "$prow" | grep -qF "sent on pi'\''s stdin"' ""
  check "doc stdin: README prompt row says pi trims it" 'printf "%s" "$prow" | grep -q "trims"' ""
  check "doc stdin: README no last argument to pi" '! grep -q "last argument to pi" "$readme"' ""
  check "doc stdin: README no --thinking LEVEL TEXT" '! grep -qE -- "--thinking LEVEL TEXT" "$readme"' ""
  check "doc stdin: pirun.sh no --thinking LEVEL TEXT" '! grep -qE -- "--thinking LEVEL TEXT" "$pirun"' ""
  check "doc stdin: README no stdin from /dev/null" '! grep -qF "stdin from \`/dev/null\`" "$readme"' ""
  check "doc stdin: pirun.sh no with stdin /dev/null" '! grep -qF "with stdin /dev/null" "$pirun"' ""
  check "doc stdin: pirun.sh header says sent on pi stdin" 'grep -qF "sent on pi'\''s stdin" "$pirun"' ""
}

t_doc_lock_unmakeable() {
  local readme=$HERE/README.md erow apara
  erow=$(grep -F -- '| 125 |' "$readme" 2>/dev/null | head -1)
  apara=$(grep -F -- 'Each pool has an AIMD-t limit' "$readme" 2>/dev/null | head -1)
  check "doc lock: README 125 row mentions lock" 'printf "%s" "$erow" | grep -qF "lock"' ""
  check "doc lock: README AIMD-t paragraph logs pool state not updated" 'printf "%s" "$apara" | grep -qF "pool state not updated: cannot take lock"' ""
  check "doc lock: README 125 row keeps another pirun uses this --out" 'printf "%s" "$erow" | grep -qF "another \`pirun\` already uses this \`--out\`"' ""
}

t_stdin_timing_prompt_then_eof() {
  local sp bg rc i seen ppid
  printf 'finish\n' > "$C/expected-stdin"
  mkfifo "$C/in"
  sleep 60 > "$C/in" 2>/dev/null & sp=$!; bg_record "$sp"
  if _sandbox_ok; then
    "$PIRUN" --out "$C/out" --timeout 20 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish < "$C/in" > "$C/run.log" 2>&1 & bg=$!
  else
    PATH="$_libdir/testbin:$PATH" "$PIRUN" --out "$C/out" --timeout 20 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish < "$C/in" > "$C/run.log" 2>&1 & bg=$!
  fi
  bg_record "$bg"
  seen=0; i=0
  while [ $i -lt 75 ]; do if [ -e "$C/out.exit" ]; then seen=1; break; fi; sleep 0.2; i=$((i+1)); done
  if [ $seen = 0 ]; then
    ppid=$(field $C/out pid); [ -n "$ppid" ] && bg_record "$ppid"
    [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
    kill -TERM "$bg" 2>/dev/null
    i=0; while [ $i -lt 50 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  fi
  wait "$bg" 2>/dev/null; rc=$?
  kill "$sp" 2>/dev/null; wait "$sp" 2>/dev/null
  check "stdin timing: .exit seen within 15s bound" '[ "$seen" = 1 ]' "$C/out"
  check "stdin timing: exit 0" '[ $rc = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "stdin timing: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "stdin timing: last_stop_reason stop" '[ "$(field $C/out last_stop_reason)" = stop ]' "$C/out"
  check "stdin timing: FAKELOG.stdin exact finish" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/out"
}

t_prompt_metachars_intact() {
  local rc prompt
  prompt=$(printf 'a  b\nc\td $(touch %s/PWNED) `touch %s/PWNED2` * "q" %s back\\slash finish' "$C" "$C" "'s'")
  printf '%s\n' "$prompt" > "$C/expected-stdin"
  runp --prompt "$prompt"; rc=$?
  check "metachars: exit 0" '[ $rc = 0 ]' "$C/out"
  check "metachars: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "metachars: last_stop_reason stop" '[ "$(field $C/out last_stop_reason)" = stop ]' "$C/out"
  check "metachars: FAKELOG.stdin byte-exact" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/out"
  check "metachars: PWNED not created" '[ ! -e "$C/PWNED" ]' "$C/out"
  check "metachars: PWNED2 not created" '[ ! -e "$C/PWNED2" ]' "$C/out"
  check "metachars: no FAKELOG.args line from prompt" '[ -f "$FAKELOG.args" ] && ! grep -qF "PWNED" "$FAKELOG.args" && ! grep -qxF "finish" "$FAKELOG.args"' "$C/out"
}

t_resume_prompt_on_stdin() {
  local rc rec2stdin rec2args rec2args2 l2
  rm -f "$FAKELOG.stdin.all" "$FAKELOG.args.all" "$FAKELOG.all" "$FAKECOUNT" "$FAKECOUNT.mode"
  runp --prompt resumeflaky --retry-on '503' --tries 3 --backoff 1; rc=$?
  check "resume stdin: exit 0" '[ $rc = 0 ]' "$C/out"
  check "resume stdin: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "resume stdin: last_stop_reason stop" '[ "$(field $C/out last_stop_reason)" = stop ]' "$C/out"
  rec2stdin=$(rec "$FAKELOG.stdin.all" 2)
  rec2args=$(rec "$FAKELOG.args.all" 2)
  check "resume stdin: record2 stdin starts You were interrupted" 'printf "%s" "$rec2stdin" | grep -q "^You were interrupted"' "$C/out"
  check "resume stdin: record2 args has --continue" 'printf "%s\n" "$rec2args" | grep -qx -- "--continue"' "$C/out"
  check "resume stdin: record2 args last line high" '[ "$(printf "%s\n" "$rec2args" | tail -1)" = high ]' "$C/out"
  rm -f "$FAKELOG.stdin.all" "$FAKELOG.args.all" "$FAKELOG.all" "$FAKECOUNT" "$FAKECOUNT.mode"
  runp --out "$C/out2" --prompt flaky --retry-on '503' --tries 3 --backoff 1; rc=$?
  check "resume stdin fresh: exit 0" '[ $rc = 0 ]' "$C/out2"
  check "resume stdin fresh: reason finished" '[ "$(field $C/out2 reason)" = finished ]' "$C/out2"
  check "resume stdin fresh: last_stop_reason stop" '[ "$(field $C/out2 last_stop_reason)" = stop ]' "$C/out2"
  l2=$(rec "$FAKELOG.stdin.all" 2)
  rec2args2=$(rec "$FAKELOG.args.all" 2)
  check "resume stdin fresh: record2 stdin exactly flaky" '[ "$l2" = flaky ]' "$C/out2"
  check "resume stdin fresh: record2 args no --continue" '! printf "%s\n" "$rec2args2" | grep -qx -- "--continue"' "$C/out2"
}

t_harness_timing_slow_timeout() {
  local rc s e took pid alive last
  s=$(date +%s)
  runp --timeout 2 --prompt slow; rc=$?
  e=$(date +%s); took=$((e-s))
  check "timing slow: exit 124" '[ $rc = 124 ]' "$C/out"
  check "timing slow: reason timeout" '[ "$(field $C/out reason)" = timeout ]' "$C/out"
  check "timing slow: within 6s" '[ $took -lt 6 ]' "$C/out"
  check "timing slow: fake pi pid recorded" '[ -s "$C/pids" ]' "$C/out"
  last=$(tail -1 "$C/pids" 2>/dev/null); pid=$last; alive=0
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && alive=1
  check "timing slow: fake pi gone" '[ $alive = 0 ]' "$C/out"
}

t_harness_stubborn_pids_child_late() {
  local bgpid fakepid_expected childpid ppid
  bgpid=999990; fakepid_expected=999991
  printf '%s\n%s\n' "$bgpid" "$fakepid_expected" > "$C/pids.stubborn"
  childpid=; ppid=; fakepid=
  _stubborn_child_pids "$C/out" "$bgpid" "$C/pids.stubborn" 2
  check "stubborn pids: fakepid is fake pid line" '[ "$fakepid" = "$fakepid_expected" ]' ""
  check "stubborn pids: childpid is not fake pid" '[ "$childpid" != "$fakepid_expected" ]' ""
}

# --- doc cases: README must match live pirun.sh (lists derived from pirun.sh by grep) ---

_docdir() { printf '%s' "$HERE"; }

t_doc_readme_usage() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh missing="" opt
  [ -f "$readme" ] || { check "readme exists" 'false' ""; return; }
  for opt in $(sed -n '4,6p' "$pirun" | grep -oE '\--[a-z][a-z-]*' | sort -u); do
    grep -q -- "$opt" "$readme" || missing="$missing $opt"
  done
  # every --option the argument parser accepts (case arms in the while loop)
  for opt in $(sed -n '/while \[ $# -gt 0 \]; do/,/^done/p' "$pirun" | grep -oE '\--[a-z][a-z-]*' | sort -u); do
    grep -q -- "$opt" "$readme" || missing="$missing $opt"
  done
  check "readme names every usage and parser option" '[ -z "$missing" ]' ""
  [ -n "$missing" ] && echo "     missing:$missing"
  return 0
}

t_doc_readme_exit_codes() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh missing="" code
  [ -f "$readme" ] || { check "readme exists" 'false' ""; return; }
  for code in 0 2 75 124 125 137; do
    grep -qw -- "$code" "$readme" || missing="$missing $code"
  done
  for code in $(grep -oE '(finish|exit|launch_failed) [0-9]+' "$pirun" | awk '{print $2}' | sort -u); do
    grep -qw -- "$code" "$readme" || missing="$missing $code"
  done
  for code in 126 127; do grep -qw -- "$code" "$readme" || missing="$missing $code"; done
  check "readme names every exit code" '[ -z "$missing" ]' ""
  [ -n "$missing" ] && echo "     missing:$missing"
  return 0
}

t_doc_readme_stop_reasons() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh missing="" extra="" r known
  [ -f "$readme" ] || { check "readme exists" 'false' ""; return; }
  known=$( { grep '^# Reasons:' "$pirun" >/dev/null 2>&1 && { grep '^# Reasons:' "$pirun"; grep -A1 '^# Reasons:' "$pirun" | tail -n 1; } | tr ',' ' ' | grep -oE '[a-z]+(-[a-z]+)+' | sort -u; grep -oE '"(length|aborted|error)": "[a-z-]+"' "$pirun" | sed 's/.*: "//;s/"//' | sort -u; grep -oE 'finish [^ ]+ [a-z][a-z-]*' "$pirun" | awk '{print $3}' | grep -v '^auto$' | grep -v '^records$' | sort -u; printf 'finished\nerror\ntimeout\nlaunch-failed\nkilled\n'; } | sort -u | tr '\n' ' ' )
  for r in $known; do grep -q -- "$r" "$readme" || missing="$missing $r"; done
  # no invented reason: hyphenated backticked words in the Stop reasons section must be known
  sec=$(awk '/^## Stop reasons/{f=1;next} /^## /{f=0} f' "$readme")
  for r in $(printf '%s' "$sec" | grep -oE '`[a-z][a-z-]*`' | tr -d '`' | grep -E '^[a-z]+(-[a-z]+)+$' | sort -u); do
    case " $known " in *" $r "*) :;; *) extra="$extra $r";; esac
  done
  check "readme names every stop reason" '[ -z "$missing" ]' ""
  [ -n "$missing" ] && echo "     missing:$missing"
  check "readme invents no stop reason" '[ -z "$extra" ]' ""
  [ -n "$extra" ] && echo "     extra:$extra"
  return 0
}

t_doc_readme_slots() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "readme exists" 'false' ""; return; }
  check "readme: PICAP is ignored" 'grep -q "\`PICAP\` is ignored" "$readme"' ""
  check "readme: admission per model pool" 'grep -qi "per model pool" "$readme"' ""
  check "readme: CPU gate decides admission" 'grep -q "CPU gate" "$readme"' ""
  check "readme: optional PIHARDCAP" 'grep -q "PIHARDCAP" "$readme"' ""
  check "readme: pislot.sh shares PISLOTS names s1..sN own rule" 'grep -q "pislot.sh" "$readme" && grep -q "s1" "$readme" && grep -qi "own admission" "$readme"' ""
  check "readme: pirun counts pislot-held slot as live" 'grep -qi "counts a pislot-held slot as a live slot" "$readme"' ""
}

t_doc_readme_no_stale() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "readme exists" 'false' ""; return; }
  check "readme: no stale default 4" '! grep -q "default 4" "$readme"' ""
  check "readme: no stale At most PICAP" '! grep -q "At most .PICAP." "$readme"' ""
  return 0
}

t_hold_timing_held_secs_counts_scheduled_hold() {
  # a 1 s capped hold whose sleep overshoots (as on a loaded CI runner) still counts 1 s:
  # held_secs is the hold pirun scheduled, so it never exceeds --max-hold
  local rc
  mkdir -p "$C/slow"
  printf '#!/bin/bash\n/bin/sleep "$@"; /bin/sleep 1.1\n' > "$C/slow/sleep"; chmod +x "$C/slow/sleep"
  PATH="$C/slow:$PATH" runp --model omniroute/capbudget/m1 --hold-on 503 --hold 2 --max-hold 1 --tries 3 --prompt down; rc=$?
  check "held: exit 75 capacity-exhausted" '[ $rc = 75 ] && [ "$(field $C/out reason)" = capacity-exhausted ]' "$C/out"
  check "held: tries 2, holds 1" '[ "$(field $C/out tries)" = 2 ] && [ "$(field $C/out holds)" = 1 ]' "$C/out"
  check "held: held_secs is the scheduled 1 s" '[ "$(field $C/out held_secs)" = 1 ]' "$C/out"
}

t_hold_timing_kill_in_hold_credits_held() {
  # r5g cycle 1: SIGKILL 3 s into a capacity hold; the watcher must credit the
  # open hold (elapsed since hold_start, capped) instead of the stale held_secs 0.
  local o="$C/out" bg="" ppid="" rc=0 i=0 held="" holds=""
  runp --out "$o" --hold-on ALL_TARGETS_SKIPPED --hold 20 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do grep -q "hold until" "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "kill in hold: hold line seen" 'grep -q "hold until" "$o.model" 2>/dev/null' "$o"
  check "kill in hold: pirun pid seen" '[ -n "$ppid" ]' "$o"
  sleep 3
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  _wait_exit "$o.exit" 150
  held=$(field "$o" held_secs); holds=$(field "$o" holds)
  echo "     kill in hold: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) holds=$holds held_secs=$held reason=$(field "$o" reason)"
  check "kill in hold: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "kill in hold: reason killed" '[ "$(field $o reason)" = killed ]' "$o"
  check "kill in hold: holds 1" '[ "$holds" = 1 ]' "$o"
  check "kill in hold: held_secs 2..5" '[ -n "$held" ] && [ "$held" -ge 2 ] && [ "$held" -le 5 ]' "$o"
}

t_hold_timing_kill_in_hold_cap_caps_held() {
  # r5g cycle 2 (cap): kill after the hold has run past its cap; held_secs
  # credited by the watcher must never exceed hold_cap (the held_add rule).
  # Fake sleep overshoots in real time while hold_sleep still waits out the
  # short 3 s hold, so the kill lands well past the cap.
  local o="$C/out" bg="" ppid="" rc=0 i=0 held=""
  mkdir -p "$C/slow"
  printf '#!/bin/bash\n/bin/sleep "$@"; /bin/sleep 4\n' > "$C/slow/sleep"; chmod +x "$C/slow/sleep"
  PATH="$C/slow:$PATH" runp --out "$o" --hold-on ALL_TARGETS_SKIPPED --hold 3 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 150 ]; do grep -q "hold until" "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "kill in hold cap: hold line seen" 'grep -q "hold until" "$o.model" 2>/dev/null' "$o"
  check "kill in hold cap: pirun pid seen" '[ -n "$ppid" ]' "$o"
  sleep 5
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  _wait_exit "$o.exit" 150
  held=$(field "$o" held_secs)
  echo "     kill in hold cap: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) held_secs=$held (cap 3)"
  check "kill in hold cap: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "kill in hold cap: held_secs never exceeds cap 3" '[ -n "$held" ] && [ "$held" -le 3 ]' "$o"
}

t_hold_record_open_hold_fields() {
  # r5g cycle 3 (the record): while a hold is open the running record carries
  # integer hold_start and hold_cap; the running record for the next try has
  # both null; the ended record has neither key.
  local o="$C/out" o2="$C/out2" bg="" ppid="" rc=0 i=0 seen="" _hc="" _st="" _try="" _ch=""
  # part 1: inspect the running record during the open hold, then kill it
  runp --out "$o" --hold-on ALL_TARGETS_SKIPPED --hold 20 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do grep -q "hold until" "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "record: hold line seen during hold" 'grep -q "hold until" "$o.model" 2>/dev/null' "$o"
  # the "hold until" line is logged just before hold_sleep writes the open-hold
  # record; wait (bounded) until that record is visible before inspecting it
  i=0; while [ $i -lt 50 ]; do
    if python3 -I -B -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: sys.exit(1)
sys.exit(0 if isinstance(d.get("hold_start"),int) else 1)' "$o.stop" 2>/dev/null; then break; fi
    sleep 0.1; i=$((i+1))
  done
  seen=$(python3 -I -B -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: sys.exit(0)
hs=d.get("hold_start"); hc=d.get("hold_cap")
ok = isinstance(hs,int) and not isinstance(hs,bool) and isinstance(hc,int) and not isinstance(hc,bool)
print(("1 %s %s" % (hs,hc)) if ok else ("0 %s %s" % (hs,hc)))' "$o.stop" 2>/dev/null)
  _hc=$(printf '%s' "$seen" | awk '{print $3}')
  echo "     record during hold: $seen stop=$(cat "$o.stop" 2>/dev/null)"
  check "record: running has integer hold_start and hold_cap" 'case "$seen" in 1\ *\ *) true;; *) false;; esac' "$o"
  check "record: hold_cap is the scheduled 20" '[ "$_hc" = 20 ]' "$o"
  sleep 1
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  _wait_exit "$o.exit" 150
  check "record: ended has neither hold_start nor hold_cap key" 'python3 -I -B -c '\''import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if ("hold_start" not in d and "hold_cap" not in d) else 1)'\'' "$o.stop"' "$o"
  # part 2: the running record written for the next try has both null. Custom
  # fake pi: call 1 capacity error (holds 1 s), later calls hang like slow.
  cat > "$C/capslow.sh" <<'EOCAP'
#!/bin/bash
n=1
[ -n "${FAKECOUNT:-}" ] && n=$(($(cat $FAKECOUNT 2>/dev/null || echo 0)+1)) && echo $n > $FAKECOUNT
cat > /dev/null 2>/dev/null || true
if [ -n "${FAKECOUNT:-}" ] && [ "$n" -le 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: {\"message\":\"Service temporarily unavailable: all targets were skipped by pre-dispatch filters\",\"type\":\"service_unavailable\",\"code\":\"ALL_TARGETS_SKIPPED\"}"}'
  exit 1
fi
trap 'exit 143' TERM
echo '{"type":"tool_execution_start"}'
for i in $(seq 1 300); do sleep 0.2; done
EOCAP
  chmod +x "$C/capslow.sh"
  printf '0\n' > "$FAKECOUNT"
  runp --out "$o2" --model omniroute/capslow/m1 --pi "$C/capslow.sh" --hold-on ALL_TARGETS_SKIPPED --hold 1 --max-hold 60 --tries 3 --timeout 60 --prompt cap >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 150 ]; do
    _st=$(field "$o2" state); _try=$(field "$o2" try); _ch=$(field "$o2" child)
    [ "$_st" = running ] && [ "$_try" = 2 ] && [ -n "$_ch" ] && [ "$_ch" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$o2" pid)
  bg_record "$ppid"
  echo "     record part2 diag: try=$(field "$o2" try) state=$(field "$o2" state) stop=$(cat "$o2.stop" 2>/dev/null)"
  check "record: second try reached with a child" '[ "$(field $o2 try)" = 2 ] && [ -n "$(field $o2 child)" ] && [ "$(field $o2 child)" != 0 ]' "$o2"
  seen=$(python3 -I -B -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: sys.exit(0)
print("nullnull" if ("hold_start" in d and d.get("hold_start") is None and "hold_cap" in d and d.get("hold_cap") is None) else "other:%s/%s" % (d.get("hold_start"), d.get("hold_cap")))' "$o2.stop" 2>/dev/null)
  echo "     record next try: $seen stop=$(cat "$o2.stop" 2>/dev/null)"
  check "record: next-try running has hold_start and hold_cap null" '[ "$seen" = nullnull ]' "$o2"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  _wait_exit "$o2.exit" 150
}

t_hold_timing_term_in_hold_credits_held_characterization() {
  # r5g characterization (green before and after): TERM during a hold goes
  # through finish/held_add (onsig) and must give exit 143, held_secs 2..5.
  local o="$C/out" bg="" ppid="" rc=0 i=0 held=""
  runp --out "$o" --hold-on ALL_TARGETS_SKIPPED --hold 20 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do grep -q "hold until" "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "term in hold credits: hold line seen" 'grep -q "hold until" "$o.model" 2>/dev/null' "$o"
  sleep 3
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  _wait_exit "$o.exit" 150
  held=$(field "$o" held_secs)
  echo "     term in hold credits: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) held_secs=$held"
  check "term in hold credits: .exit 143" '[ "$(cat $o.exit 2>/dev/null)" = 143 ]' "$o"
  check "term in hold credits: held_secs 2..5" '[ -n "$held" ] && [ "$held" -ge 2 ] && [ "$held" -le 5 ]' "$o"
}

t_doc_hold_kill_credits_open_hold() {
  # r5g cycle 4 (docs), style of t_doc_finalize_residuals: the header
  # (lines 1-110) and README name hold_start and hold_cap and say the
  # watcher credits the open hold up to its cap.
  local hdr readme
  hdr=$(sed -n '1,110p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc hold kill: header names hold_start" 'printf "%s" "$hdr" | grep -q "hold_start"' ""
  check "doc hold kill: header names hold_cap" 'printf "%s" "$hdr" | grep -q "hold_cap"' ""
  check "doc hold kill: header watcher credits open hold up to cap" 'printf "%s" "$hdr" | grep -qiE "watcher[^.]*credit[^.]*open hold|credits the open hold|open hold[^.]*up to its cap|up to (its|the) cap"' ""
  check "doc hold kill: readme names hold_start" 'printf "%s" "$readme" | grep -q "hold_start"' ""
  check "doc hold kill: readme names hold_cap" 'printf "%s" "$readme" | grep -q "hold_cap"' ""
  check "doc hold kill: readme watcher credits open hold up to cap" 'printf "%s" "$readme" | grep -qiE "watcher[^.]*credit[^.]*open hold|credits the open hold|open hold[^.]*up to its cap|up to (its|the) cap"' ""
}

t_validate_timeout_zero_is_usage_error() {
  local rc err
  err=$(runp --timeout 0 --prompt finish 2>&1 >/dev/null); rc=$?
  check "timeout0: rc 2" '[ $rc = 2 ]' "$C/out"
  check "timeout0: stderr names minimum" 'printf "%s" "$err" | grep -q -- "--timeout must be at least 1"' ""
  check "timeout0: no slot dir under PISLOTS" '[ -z "$(ls -A "$PISLOTS" 2>/dev/null)" ]' ""
  check "timeout0: nothing ran" '[ ! -s "$C/pids" ]' ""
}

t_doc_usage_timeout_min() {
  local help rc readme=$HERE/README.md
  help=$( "$PIRUN" --help 2>&1 >/dev/null ); rc=$?
  check "doc timeout: --help exits 2" '[ $rc = 2 ]' ""
  check "doc timeout: help shows timeout >= 1" 'printf "%s" "$help" | grep -qE -- "--timeout SECS \\(>= 1\\)"' ""
  check "doc timeout: README states minimum" 'grep -- "--timeout" "$readme" | grep -qE -- ">= 1|at least 1"' ""
}

t_validate_leading_zero_is_base10() {
  local rc err1 err2
  err1=$(runp --out "$C/out1" --model omniroute/lz/m1 --prompt down --retry-on '"finalError":"503' --tries 2 --backoff 01 --hold-on 'never-matches-xyz' 2>&1 >/dev/null); rc=$?
  check "lz01: rc is down final code (1)" '[ $rc = 1 ]' "$C/out1"
  check "lz01: tries 2" '[ "$(field $C/out1 tries)" = 2 ]' "$C/out1"
  check "lz01: no base error" '! printf "%s" "$err1" | grep -q "value too great for base"' ""
  err2=$(runp --out "$C/out2" --model omniroute/lz/m1 --prompt down --retry-on '"finalError":"503' --tries 02 --backoff 08 --hold-on 'never-matches-xyz' 2>&1 >/dev/null); rc=$?
  check "lz08: rc is down final code (1)" '[ $rc = 1 ]' "$C/out2"
  check "lz08: tries 2" '[ "$(field $C/out2 tries)" = 2 ]' "$C/out2"
  check "lz08: no base error" '! printf "%s" "$err2" | grep -q "value too great for base"' ""
}

t_validate_env_leading_zero_is_base10() {
  local rc err
  err=$(PIPOOLSTART=03 PICPUHI=080 runp --prompt finish 2>&1 >/dev/null); rc=$?
  check "envlz: finish rc 0" '[ $rc = 0 ] && [ "$(field $C/out reason)" = finished ]' "$C/out"
  check "envlz: no base error" '! printf "%s" "$err" | grep -q "value too great for base"' ""
  # arithmetic paths that use these values: retry halves PCAP (initialised from PIPOOLSTART)
  err=$(PIPOOLSTART=08 PICPUHI=080 runp --out "$C/out2" --model omniroute/lz/m2 --prompt down --retry-on '"finalError":"503' --tries 2 --backoff 0 --hold-on 'never-matches-xyz' 2>&1 >/dev/null); rc=$?
  check "envlz retry: rc 1 tries 2" '[ $rc = 1 ] && [ "$(field $C/out2 tries)" = 2 ]' "$C/out2"
  check "envlz retry: no base error" '! printf "%s" "$err" | grep -q "value too great for base"' ""
}

t_paths_cwd_ignores_cdpath() {
  local rc out want
  mkdir -p "$C/wd2" "$C/else/wd2"
  cat > "$C/cwdpi.sh" <<'EOF2'
#!/bin/bash
for m; do :; done
pwd -P > "$CWDLOG"
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
EOF2
  chmod +x "$C/cwdpi.sh"
  want=$(cd "$C/wd2" && pwd -P)
  out=$({ cd "$C" && CWDLOG="$C/pi.cwd" CDPATH="$C/else" runp --cwd wd2 --pi "$C/cwdpi.sh" --prompt finish; } 2>&1); rc=$?
  check "cdpath: rc 0" '[ $rc = 0 ]' "$C/out"
  check "cdpath: pi pwd is C/wd2" '[ "$(cat "$C/pi.cwd" 2>/dev/null)" = "$want" ]' "$C/out"
  check "cdpath: pirun stdout empty" '[ -z "$out" ]' ""
}

t_paths_relative_env_dirs_use_caller_dir() {
  local rc slotline
  { cd "$C" && PISLOTS=relslots PISTATE=relstate PIHOLDS=relholds PIHEAVYDIR=relheavy runp --prompt finish >/dev/null 2>&1; }; rc=$?
  check "reldirs: rc 0" '[ $rc = 0 ]' "$C/out"
  slotline=$(grep '^slot ' "$C/out.model" 2>/dev/null | head -1)
  check "reldirs: slot under C/relslots" 'printf "%s" "$slotline" | grep -q "slot $C/relslots/"' "$C/out"
  check "reldirs: nothing under wd" '[ ! -e "$C/wd/relslots" ] && [ ! -e "$C/wd/relstate" ] && [ ! -e "$C/wd/relholds" ]' "$C/out"
}

t_paths_heavydir_exported_absolute() {
  local rc want
  cat > "$C/heavypi.sh" <<'EOF2'
#!/bin/bash
printf '%s' "$PIHEAVYDIR" > "$HEAVYLOG"
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
EOF2
  chmod +x "$C/heavypi.sh"
  want=$(cd "$C" && pwd -P)/relheavy
  { cd "$C" && HEAVYLOG="$C/pi.heavy" PIHEAVYDIR=relheavy runp --pi "$C/heavypi.sh" --prompt finish >/dev/null 2>&1; }; rc=$?
  check "heavyabs: rc 0" '[ $rc = 0 ]' "$C/out"
  check "heavyabs: PIHEAVYDIR is caller relheavy" '[ "$(cat "$C/pi.heavy" 2>/dev/null)" = "$want" ] || [ "$(cat "$C/pi.heavy" 2>/dev/null)" = "$C/relheavy" ]' "$C/out"
}

t_doc_relative_env_dirs() {
  local readme=$HERE/README.md
  check "doc reldirs: README caller-dir rule" 'grep -qiE "relative.*(PISLOTS|PISTATE)" "$readme" && grep -qi "caller" "$readme"' ""
  check "doc reldirs: names all five vars" 'for v in PISLOTS PISTATE PIHOLDS PISESSROOT PIHEAVYDIR; do grep -q "$v" "$readme" || exit 1; done' ""
  check "doc reldirs: PICPUCMD runs in --cwd" 'grep -q "PICPUCMD" "$readme" && grep -qiE "PICPUCMD.*--cwd|--cwd.*PICPUCMD" "$readme"' ""
}

t_validate_out_dir_missing() {
  local rc err n
  err=$(runp --out "$C/nodir/x" --prompt finish 2>&1 >/dev/null); rc=$?
  n=$(printf '%s\n' "$err" | wc -l | tr -d ' ')
  check "outdir missing: rc 125" '[ $rc = 125 ]' ""
  check "outdir missing: one line" '[ "$n" = 1 ]' ""
  check "outdir missing: message" 'printf "%s" "$err" | grep -qx "pirun: --out directory does not exist: $C/nodir"' ""
  check "outdir missing: no traceback" '! printf "%s" "$err" | grep -q Traceback' ""
  check "outdir missing: no slot" '[ -z "$(ls -A "$PISLOTS" 2>/dev/null)" ]' ""
  : > "$C/afile"
  err=$(runp --out "$C/afile/x" --prompt finish 2>&1 >/dev/null); rc=$?
  n=$(printf '%s\n' "$err" | wc -l | tr -d ' ')
  check "outdir file: rc 125" '[ $rc = 125 ]' ""
  check "outdir file: one line" '[ "$n" = 1 ]' ""
  check "outdir file: message" 'printf "%s" "$err" | grep -qx "pirun: --out directory does not exist: $C/afile"' ""
  check "outdir file: no traceback" '! printf "%s" "$err" | grep -q Traceback' ""
  check "outdir file: no slot" '[ -z "$(ls -A "$PISLOTS" 2>/dev/null)" ]' ""
}

t_reuse_usage_failure_writes_exit_2() {
  local rc
  runp --prompt finish >/dev/null 2>&1; rc=$?
  check "reuse usage: run1 rc 0" '[ $rc = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  runp --tries 0 --prompt finish >/dev/null 2>&1; rc=$?
  check "reuse usage: rc 2" '[ $rc = 2 ]' "$C/out"
  check "reuse usage: exit file 2" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ]' "$C/out"
  check "reuse usage: reason launch-failed" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "reuse usage: final_error names tries" 'field $C/out final_error | grep -q -- "--tries"' "$C/out"
  check "reuse usage: no lock left" '[ ! -e "$C/out.lock" ]' "$C/out"
}

t_reuse_launch_failure_clears_old_outputs() {
  local rc le1 ls1 fe1
  printf 'import sys\nprint("report of", sum(1 for _ in open(sys.argv[1])), "events")\n' > "$C/extract.py"
  runp --report "$C/extract.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "reuse launch: run1 rc 0" '[ $rc = 0 ] && [ -f "$C/out.report.md" ] && [ -f "$C/out.events.jsonl" ]' "$C/out"
  le1=$(field $C/out last_event); ls1=$(field $C/out last_stop_reason)
  runp --report "$C/extract.py" --pi "$C/nope-pi" --prompt finish >/dev/null 2>&1; rc=$?
  check "reuse launch: rc 127" '[ $rc = 127 ]' "$C/out"
  check "reuse launch: last_event not run1" '[ "$(field $C/out last_event)" != "$le1" ]' "$C/out"
  check "reuse launch: last_stop_reason not run1" '[ "$(field $C/out last_stop_reason)" != "$ls1" ]' "$C/out"
  check "reuse launch: final_error not run1 finished" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "reuse launch: report not run1" '[ ! -f "$C/out.report.md" ] || ! grep -q "report of" "$C/out.report.md"' "$C/out"
  check "reuse launch: events not run1" '[ ! -f "$C/out.events.jsonl" ] || ! grep -q message_end "$C/out.events.jsonl"' "$C/out"
}

t_reuse_timing_locked_usage_touches_nothing() {
  local rc pid1 pidstop reason1 i
  runp --prompt slow --timeout 20 >/dev/null 2>&1 &
  pid1=$!
  bg_record "$pid1"
  echo "$pid1" > "$C/bg.pid"
  i=0
  while [ $i -lt 50 ]; do
    [ "$(field $C/out state)" = running ] && break
    sleep 0.2; i=$((i+1))
  done
  check "locked usage: first pirun running" '[ "$(field $C/out state)" = running ]' "$C/out"
  pidstop=$(field $C/out pid); reason1=$(field $C/out state)
  [ -n "$pidstop" ] && echo "$pidstop" >> "$C/bg.pid"
  runp --tries 0 --prompt finish >/dev/null 2>&1; rc=$?
  check "locked usage: second rc 125" '[ $rc = 125 ]' "$C/out"
  check "locked usage: stop pid unchanged" '[ "$(field $C/out pid)" = "$pidstop" ]' "$C/out"
  check "locked usage: stop state unchanged" '[ "$(field $C/out state)" = "$reason1" ]' "$C/out"
  check "locked usage: no exit file" '[ ! -f "$C/out.exit" ]' "$C/out"
  kill -TERM "$pid1" 2>/dev/null; wait "$pid1" 2>/dev/null; rc=$?
  check "locked usage: first pirun terminated" '[ $rc = 143 ]' "$C/out"
}

t_doc_usage_failure_records() {
  local readme=$HERE/README.md
  check "doc reuse: usage failure writes stop launch-failed" 'grep -qiE "usage failure.*launch-failed|launch-failed.*usage" "$readme"' ""
  check "doc reuse: usage failure writes exit 2" 'grep -qiE "usage failure.*exit 2|exit 2.*usage" "$readme"' ""
  check "doc reuse: reused out starts clean" 'grep -qiE "reused --out|reuse.*--out" "$readme" && grep -qiE "no earlier|starts with no|earlier.*\\.exit" "$readme"' ""
}

t_paths_pibin_env_default() {
  local rc
  if _sandbox_ok; then
    PIBIN="$C/fakepi.sh" "$PIRUN" --out "$C/out" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish >/dev/null 2>&1; rc=$?
  else
    PIBIN="$C/fakepi.sh" PATH="$_libdir/testbin:$PATH" "$PIRUN" --out "$C/out" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish >/dev/null 2>&1; rc=$?
  fi
  check "pibin: rc 0 with PIBIN env and no --pi" '[ $rc = 0 ] && [ "$(field $C/out reason)" = finished ]' "$C/out"
}

t_paths_relative_out_sandbox_agent_report_pi() {
  local rc
  { cd "$C" && mkdir -p agent && printf 'import sys\nprint("report of", sum(1 for _ in open(sys.argv[1])), "events")\n' > "$C/extract.py" && runp --out rel --sandbox all.sb --agent-dir agent --report extract.py --pi ./fakepi.sh --cwd wd --prompt finish >/dev/null 2>&1; }; rc=$?
  check "relpaths: rc 0" '[ $rc = 0 ]' "$C/rel"
  check "relpaths: rel.exit 0" '[ "$(cat $C/rel.exit 2>/dev/null)" = 0 ]' "$C/rel"
  check "relpaths: rel.report.md exists" '[ -f "$C/rel.report.md" ]' "$C/rel"
}

t_report_timing_extract_timeout_kills_group() {
  local bg ppid rc i childpid selfpid alive within
  cat > "$C/hang.py" <<PYEOF
import os, subprocess, sys, time
open("$C/rep.started", "w").write("started\n")
open("$C/rep.self", "w").write(str(os.getpid()) + "\n")
child = subprocess.Popen(["sleep", "120"])
open("$C/rep.child", "w").write(str(child.pid) + "\n")
time.sleep(120)
PYEOF
  PIREPORTTO=2 runp --report "$C/hang.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  within=0
  i=0
  while [ $i -lt 100 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  kill -0 "$bg" 2>/dev/null || within=1
  if [ $within = 0 ]; then
    selfpid=$(cat "$C/rep.self" 2>/dev/null)
    [ -n "$selfpid" ] && kill -TERM "$selfpid" 2>/dev/null
    childpid=$(cat "$C/rep.child" 2>/dev/null)
    [ -n "$childpid" ] && kill -TERM "$childpid" 2>/dev/null
    [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
    i=0
    while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    kill -KILL "$bg" 2>/dev/null
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  fi
  wait "$bg" 2>/dev/null; rc=$?
  childpid=$(cat "$C/rep.child" 2>/dev/null)
  alive=0
  i=0
  while [ $i -lt 25 ]; do
    if [ -n "$childpid" ] && kill -0 "$childpid" 2>/dev/null; then alive=1; sleep 0.2; i=$((i+1)); else alive=0; break; fi
  done
  selfpid=$(cat "$C/rep.self" 2>/dev/null)
  [ -n "$selfpid" ] && kill -KILL "$selfpid" 2>/dev/null
  [ -n "$childpid" ] && kill -KILL "$childpid" 2>/dev/null
  bg_record "$bg"
  bg_record "$ppid"
  check "report timeout: pirun exited within 20s" '[ $within = 1 ]' "$C/out"
  check "report timeout: pirun exited 0" '[ $rc = 0 ]' "$C/out"
  check "report timeout: reason finished exit 0" '[ "$(field $C/out reason)" = finished ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
  check "report timeout: .exit holds 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "report timeout: report_error starts with extract timed out" 'field $C/out report_error | grep -q "^extract timed out"' "$C/out"
  check "report timeout: extract child sleep killed" '[ $alive = 0 ] && [ -n "$childpid" ]' "$C/out"
}


t_report_default_limit_300() {
  local rc
  cat > "$C/env.py" <<PYEOF
import os
print(os.environ.get("PIREPORTTO", ""))
PYEOF
  ( unset PIREPORTTO; runp --out "$C/out1" --report "$C/env.py" --prompt finish >/dev/null 2>&1 ); rc=$?
  check "report default unset: rc 0" '[ $rc = 0 ]' "$C/out1"
  check "report default unset: 300" '[ "$(cat $C/out1.report.md 2>/dev/null)" = 300 ]' "$C/out1"
  PIREPORTTO=abc runp --out "$C/out2" --report "$C/env.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "report default abc: rc 0" '[ $rc = 0 ]' "$C/out2"
  check "report default abc: 300" '[ "$(cat $C/out2.report.md 2>/dev/null)" = 300 ]' "$C/out2"
  PIREPORTTO=0 runp --out "$C/out3" --report "$C/env.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "report default 0: rc 0" '[ $rc = 0 ]' "$C/out3"
  check "report default 0: 300" '[ "$(cat $C/out3.report.md 2>/dev/null)" = 300 ]' "$C/out3"
  PIREPORTTO=08 runp --out "$C/out4" --report "$C/env.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "report limit 08: rc 0" '[ $rc = 0 ]' "$C/out4"
  check "report limit 08: 8" '[ "$(cat $C/out4.report.md 2>/dev/null)" = 8 ]' "$C/out4"
}

t_doc_report_timeout() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc report timeout: readme exists" 'false' ""; return; }
  check "doc report timeout: readme names PIREPORTTO" 'grep -q "PIREPORTTO" "$readme"' ""
  check "doc report timeout: PIREPORTTO default 300" 'grep "PIREPORTTO" "$readme" | grep -q "300"' ""
  check "doc report timeout: extract killed with its process group" 'grep -qiE "extract.*killed.*process group|killed with its process group" "$readme"' ""
}

t_report_unwritable_still_records() {
  local rc
  cat > "$C/ok.py" <<PYEOF
print("ok")
PYEOF
  mkdir "$C/out.report.md"
  runp --report "$C/ok.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "unwritable: rc 0" '[ $rc = 0 ]' "$C/out"
  check "unwritable: state ended" '[ "$(field $C/out state)" = ended ]' "$C/out"
  check "unwritable: reason finished exit 0" '[ "$(field $C/out reason)" = finished ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
  check "unwritable: .exit 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "unwritable: report_error not empty" '[ -n "$(field $C/out report_error)" ]' "$C/out"
}

t_report_extract_failure_sets_report_error() {
  local rc
  cat > "$C/bad.py" <<PYEOF
print("half")
import sys; sys.exit(3)
PYEOF
  runp --report "$C/bad.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "extract fail: rc 0" '[ $rc = 0 ]' "$C/out"
  check "extract fail: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "extract fail: report_error is extract exit 3" '[ "$(field $C/out report_error)" = "extract exit 3" ]' "$C/out"
  check "extract fail: report holds half" 'grep -q "^half$" "$C/out.report.md" 2>/dev/null' "$C/out"
  cat > "$C/good.py" <<PYEOF
print("good")
PYEOF
  runp --out "$C/out2" --report "$C/good.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "extract good: rc 0" '[ $rc = 0 ]' "$C/out2"
  check "extract good: report_error empty" '[ -z "$(field $C/out2 report_error)" ]' "$C/out2"
  check "extract good: report holds good" 'grep -q "^good$" "$C/out2.report.md" 2>/dev/null' "$C/out2"
}

t_doc_report_error() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc report_error: readme exists" 'false' ""; return; }
  check "doc report_error: .stop fields list report_error" 'grep -q "report_error" "$readme"' ""
  check "doc report_error: set only on timeout/fail/non-zero" 'grep -qiE "report_error.*(only|when).*timed out|only when the report timed out" "$readme"' ""
  check "doc report_error: stop and exit written either way" 'grep -qiE "report_error.*either way|\\.stop.*and.*\\.exit.*either way|written either way" "$readme"' ""
}

t_signal_timing_term_during_report_matches_exit() {
  local bg ppid rc i
  cat > "$C/slow.py" <<PYEOF
import time
open("$C/rep.started", "w").write("started\n")
time.sleep(6)
print("done")
PYEOF
  runp --report "$C/slow.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rep.started" ]; do sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  bg_record "$bg"
  bg_record "$ppid"
  check "term during report: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term during report: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term during report: reason killed signal TERM exit 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$(field $C/out exit)" = 143 ]' "$C/out"
}

t_signal_timing_group_int_during_report() {
  local bg ppid rc i ex1
  cat > "$C/slow.py" <<PYEOF
import time
open("$C/rep.started", "w").write("started\n")
time.sleep(6)
print("done")
PYEOF
  set -m
  runp --report "$C/slow.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rep.started" ]; do sleep 0.2; i=$((i+1)); done
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  # The harness wraps pirun in a subshell, so pirun is in the subshell's group,
  # not its own: signal that group (pgid recorded by waiting for the .stop pid).
  # (kill -INT -- -$bg would also hit this test shell if it shared our group.)
  [ -n "$ppid" ] && kill -INT -- -"$bg" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  set +m
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  ex1=$(cat "$C/out.exit" 2>/dev/null)
  i=0
  while [ $i -lt 50 ] && { [ "$(field $C/out state)" != ended ] || [ ! -s "$C/out.report.md" ]; }; do sleep 0.2; i=$((i+1)); done
  bg_record "$bg"
  bg_record "$ppid"
  check "group int during report: pirun rc 130" '[ $rc = 130 ]' "$C/out"
  check "group int during report: .exit 130" '[ "$(cat $C/out.exit 2>/dev/null)" = 130 ]' "$C/out"
  check "group int during report: state ended reason killed signal INT exit 130" '[ "$(field $C/out state)" = ended ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = INT ] && [ "$(field $C/out exit)" = 130 ]' "$C/out"
  check "group int during report: report written" 'grep -q "^done$" "$C/out.report.md" 2>/dev/null' "$C/out"
  sleep 3
  check "group int during report: .exit still 130 after 3s (watcher did not rewrite)" '[ "$(cat $C/out.exit 2>/dev/null)" = 130 ] && [ "$ex1" = 130 ]' "$C/out"
}

t_doc_exit_matches_records() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc exit matches: readme exists" 'false' ""; return; }
  check "doc exit matches: .exit, stop exit and pirun exit always agree" 'grep -qiE "\\.exit.*always agree|always agree" "$readme"' ""
  check "doc exit matches: also when a signal arrives while the report is written" 'grep -qiE "signal arrives while the report|while the report is being written" "$readme"' ""
  check "doc exit matches: killed by fault or KILL has no own exit code, watcher writes 137" 'grep -qiE "no exit code of its own" "$readme" && grep -qiE "fault[^.]*137|137[^.]*fault" "$readme"' ""
}

t_report_runs_before_exit_written() {
  local rc
  cat > "$C/seen.py" <<PYEOF
import os, sys
prefix = sys.argv[1][:-len(".events.jsonl")]
open("$C/exit.seen", "w").write("yes\n" if os.path.exists(prefix + ".exit") else "no\n")
print("r")
PYEOF
  runp --report "$C/seen.py" --prompt finish >/dev/null 2>&1; rc=$?
  check "exit order: rc 0" '[ $rc = 0 ]' "$C/out"
  check "exit order: .exit absent while report runs" '[ "$(cat $C/exit.seen 2>/dev/null)" = no ]' "$C/out"
}

t_retry_timing_term_in_backoff_keeps_report() {
  local bg ppid rc i
  cat > "$C/count.py" <<PYEOF
import sys
print(sum(1 for _ in open(sys.argv[1])))
PYEOF
  runp --report "$C/count.py" --retry-on '"finalError":"503' --tries 3 --backoff 30 --prompt flaky >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "retry in" "$C/out.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  ppid=$(field $C/out pid)
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  bg_record "$bg"
  bg_record "$ppid"
  check "term in backoff: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term in backoff: report not empty" '[ -s "$C/out.report.md" ]' "$C/out"
  check "term in backoff: final_error starts with 503" 'field $C/out final_error | grep -q "^503"' "$C/out"
}

t_hold_timing_term_in_hold_keeps_report() {
  local bg ppid rc i
  cat > "$C/count.py" <<PYEOF
import sys
print(sum(1 for _ in open(sys.argv[1])))
PYEOF
  runp --report "$C/count.py" --hold-on ALL_TARGETS_SKIPPED --hold 30 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "hold until" "$C/out.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  ppid=$(field $C/out pid)
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  bg_record "$bg"
  bg_record "$ppid"
  check "term in hold: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term in hold: report not empty" '[ -s "$C/out.report.md" ]' "$C/out"
  check "term in hold: final_error starts with 503" 'field $C/out final_error | grep -q "^503"' "$C/out"
}

t_doc_report_last_try() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc last try: readme exists" 'false' ""; return; }
  check "doc last try: report and final_error from latest try between tries" 'grep -qiE "between tries.*(latest|last) try|latest try.*final_error" "$readme"' ""
  check "doc last try: during backoff or hold" 'grep -qiE "during a backoff or a hold" "$readme"' ""
}

t_retry_timing_sigkill_in_slot_wait_counts_try() {
  local bg ppid rc i dummy
  PIHARDCAP=1 runp --retry-on '"finalError":"503' --tries 3 --backoff 3 --prompt flaky >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "retry in" "$C/out.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  ppid=$(field $C/out pid)
  sleep 600 &
  dummy=$!
  bg_record "$dummy"
  echo "$dummy" > "$C/dummy.pid"
  if [ -e "$PISLOTS/s1" ]; then
    check "sigkill in slot wait: s1 free for dummy" 'false' "$C/out"
    echo "     s1 already exists: $(cat $PISLOTS/s1/pid 2>/dev/null)"; echo "     pirun slot still held"
  else
    mkdir "$PISLOTS/s1"
    printf '%s\n' "$dummy" > "$PISLOTS/s1/pid"
    printf 'ember\n' > "$PISLOTS/s1/pool"
    check "sigkill in slot wait: dummy filled the only slot" '[ -d "$PISLOTS/s1" ]' "$C/out"
  fi
  # backoff 3 s plus margin (bounded poll for aliveness over a 5 s window)
  i=0
  while [ $i -lt 25 ]; do sleep 0.2; i=$((i+1)); done
  alive=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive=1
  check "sigkill in slot wait: pirun still alive waiting for a slot" '[ $alive = 1 ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
  rm -rf "$PISLOTS/s1"
  bg_record "$bg"
  bg_record "$ppid"
  bg_record "$dummy"
  check "sigkill in slot wait: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill in slot wait: reason killed" '[ "$(field $C/out reason)" = killed ]' "$C/out"
  check "sigkill in slot wait: tries is 2" '[ "$(field $C/out tries)" = 2 ]' "$C/out"
}

t_signal_timing_term_after_exit_keeps_code() {
  local bg ppid rc i hit
  # .exit is the commit point. The ending verb writes the report and .stop;
  # the commit verb (finalize) writes .exit and removes PREFIX.lock. Park the
  # commit verb only: its glob needs the verb word followed by the out prefix,
  # which the embedded program text and the ending/running calls never match.
  park fincommit /usr/bin/python3 "* finalize /*/out *"
  PATH=$(park_path) runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  hit=0; i=0
  while [ $i -lt 150 ]; do
    if [ -e "$C/park/fincommit.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  check "term after exit: commit step parked" '[ $hit = 1 ]' "$C/out"
  check "term after exit: stop already ended exit 0 at the park" '[ "$(field $C/out state)" = ended ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
  check "term after exit: .exit absent at the park" '[ ! -e "$C/out.exit" ]' "$C/out"
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  park_go fincommit
  i=0
  while [ $i -lt 100 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  bg_record "$bg"
  bg_record "$ppid"
  check "term after exit: pirun rc 0" '[ $rc = 0 ]' "$C/out"
  check "term after exit: .exit 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "term after exit: stop finished exit 0" '[ "$(field $C/out reason)" = finished ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
}

t_signal_timing_term_in_ending_is_killed() {
  local bg ppid rc i hit nrun
  # TERM while the ending verb is parked (before .stop is ended and before
  # .exit): the term wins. The report runs once.
  cat > "$C/rep.py" <<PYEOF
with open("$C/runs", "a") as f: f.write("run\n")
print("done")
PYEOF
  park finending /usr/bin/python3 "* ending /*/out *"
  PATH=$(park_path) runp --report "$C/rep.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  hit=0; i=0
  while [ $i -lt 150 ]; do
    if [ -e "$C/park/finending.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  check "term in ending: ending step parked" '[ $hit = 1 ]' "$C/out"
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  park_go finending
  i=0
  while [ $i -lt 100 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  bg_record "$bg"
  bg_record "$ppid"
  nrun=0; [ -f "$C/runs" ] && nrun=$(wc -l < "$C/runs" | tr -d ' ')
  check "term in ending: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term in ending: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term in ending: stop killed TERM exit 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$(field $C/out exit)" = 143 ]' "$C/out"
  check "term in ending: report ran once" '[ "$nrun" = 1 ]' "$C/out"
}

t_signal_timing_group_int_report_no_traceback() {
  local bg ppid rc i ex1
  cat > "$C/slow.py" <<PYEOF
import time
open("$C/rep.started", "w").write("started\n")
time.sleep(6)
print("done")
PYEOF
  set -m
  runp --report "$C/slow.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rep.started" ]; do sleep 0.2; i=$((i+1)); done
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -INT -- -"$bg" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  set +m
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  ex1=$(cat "$C/out.exit" 2>/dev/null)
  bg_record "$bg"
  bg_record "$ppid"
  check "group int report no traceback: pirun rc 130" '[ $rc = 130 ]' "$C/out"
  check "group int report no traceback: .exit 130" '[ "$(cat $C/out.exit 2>/dev/null)" = 130 ]' "$C/out"
  check "group int report no traceback: no Traceback in run.log" '! grep -q Traceback "$C/run.log" 2>/dev/null' "$C/out"
  check "group int report no traceback: no KeyboardInterrupt in run.log" '! grep -q KeyboardInterrupt "$C/run.log" 2>/dev/null' "$C/out"
  if grep -q Traceback "$C/run.log" 2>/dev/null; then echo "     run.log traceback lines:"; grep -A3 -B1 Traceback "$C/run.log" 2>/dev/null | head -20; fi
}

t_signal_timing_term_during_report_runs_extract_once() {
  local bg ppid rc i nlines
  cat > "$C/slow.py" <<PYEOF
import time
with open("$C/runs", "a") as f: f.write("run\n")
open("$C/rep.started", "w").write("started\n")
time.sleep(4)
print("done")
PYEOF
  runp --report "$C/slow.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rep.started" ]; do sleep 0.2; i=$((i+1)); done
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  i=0
  while [ $i -lt 100 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  nlines=0; [ -f "$C/runs" ] && nlines=$(wc -l < "$C/runs" | tr -d ' ')
  bg_record "$bg"
  bg_record "$ppid"
  check "term during report once: runs exactly 1 line" '[ "$nlines" = 1 ]' "$C/out"
  check "term during report once: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term during report once: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term during report once: reason killed signal TERM exit 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$(field $C/out exit)" = 143 ]' "$C/out"
  check "term during report once: report holds done" 'grep -q "^done$" "$C/out.report.md" 2>/dev/null' "$C/out"
  check "term during report once: report_error empty on success" '[ -z "$(field $C/out report_error)" ]' "$C/out"
  if [ "$nlines" != 1 ]; then echo "     runs file:"; cat "$C/runs" 2>/dev/null; fi
}

t_hold_timing_sigkill_after_capacity_hold_counts_try() {
  local bg ppid rc i dummy alive
  PIHARDCAP=1 runp --hold-on ALL_TARGETS_SKIPPED --hold 3 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "hold until" "$C/out.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  check "sigkill after capacity hold: hold line seen" 'grep -q "hold until" "$C/out.model" 2>/dev/null' "$C/out"
  ppid=$(field $C/out pid)
  sleep 600 &
  dummy=$!
  bg_record "$dummy"
  echo "$dummy" > "$C/dummy.pid"
  if [ -e "$PISLOTS/s1" ]; then
    check "sigkill after capacity hold: s1 free for dummy" 'false' "$C/out"
    echo "     s1 already exists: $(cat $PISLOTS/s1/pid 2>/dev/null)"
  else
    mkdir "$PISLOTS/s1"
    printf '%s\n' "$dummy" > "$PISLOTS/s1/pid"
    printf 'ember\n' > "$PISLOTS/s1/pool"
    check "sigkill after capacity hold: dummy filled the only slot" '[ -d "$PISLOTS/s1" ]' "$C/out"
  fi
  # hold is 3 s; bounded poll 5 s for aliveness (pirun should be past hold, waiting for slot)
  alive=0
  i=0
  while [ $i -lt 25 ]; do
    alive=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive=1
    [ $alive = 1 ] && break
    sleep 0.2; i=$((i+1))
  done
  # keep waiting a bit so pirun is definitely in slot_wait: total window from hold-line ~5s
  i=0
  while [ $i -lt 15 ] && kill -0 "$ppid" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  alive=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive=1
  check "sigkill after capacity hold: pirun alive waiting for slot" '[ $alive = 1 ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
  rm -rf "$PISLOTS/s1"
  bg_record "$bg"
  bg_record "$ppid"
  bg_record "$dummy"
  check "sigkill after capacity hold: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill after capacity hold: reason killed" '[ "$(field $C/out reason)" = killed ]' "$C/out"
  check "sigkill after capacity hold: tries 2" '[ "$(field $C/out tries)" = 2 ]' "$C/out"
}

t_hold_timing_sigkill_after_quota_hold_counts_try() {
  local bg ppid rc i dummy alive
  export FAKEOFFSET=5 PIHOLDDEFAULT=0
  PIHEAVYPATH=0 PIHARDCAP=1 runp --hold-on 429 --hold-pad 0 --hold 5 --max-hold 30 --tries 3 --prompt quota --model omniroute/quota/m1 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "(quota)" "$C/out.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  check "sigkill after quota hold: quota line seen" 'grep -q "(quota)" "$C/out.model" 2>/dev/null' "$C/out"
  ppid=$(field $C/out pid)
  sleep 600 &
  dummy=$!
  bg_record "$dummy"
  echo "$dummy" > "$C/dummy.pid"
  if [ -e "$PISLOTS/s1" ]; then
    check "sigkill after quota hold: s1 free for dummy" 'false' "$C/out"
    echo "     s1 already exists: $(cat $PISLOTS/s1/pid 2>/dev/null)"
  else
    mkdir "$PISLOTS/s1"
    printf '%s\n' "$dummy" > "$PISLOTS/s1/pid"
    printf 'ember\n' > "$PISLOTS/s1/pool"
    check "sigkill after quota hold: dummy filled the only slot" '[ -d "$PISLOTS/s1" ]' "$C/out"
  fi
  # remove the pool hold file so the loop-top pool_wait returns at once and pirun reaches slot_take;
  # the loop-top running record (try 2) is already written before pool_wait
  rm -f "$PIHOLDS"/quota_m1
  # hold is 5 s: poll aliveness for up to ~8 s in 0.2 s steps, killing only after the hold should be over
  alive=0
  i=0
  while [ $i -lt 40 ]; do
    alive=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive=1
    [ $alive = 1 ] || break
    sleep 0.2; i=$((i+1))
  done
  alive=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive=1
  check "sigkill after quota hold: pirun alive waiting for slot" '[ $alive = 1 ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  [ -e "$C/out.exit" ] || echo "     diag exit-poll-timeout: stop=$(cat $C/out.stop 2>/dev/null) ppid=$( [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && echo alive || echo gone) bg=$(kill -0 "$bg" 2>/dev/null && echo alive || echo gone)"
  kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null
  rm -rf "$PISLOTS/s1"
  bg_record "$bg"
  bg_record "$ppid"
  bg_record "$dummy"
  check "sigkill after quota hold: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill after quota hold: reason killed" '[ "$(field $C/out reason)" = killed ]' "$C/out"
  check "sigkill after quota hold: tries 2" '[ "$(field $C/out tries)" = 2 ]' "$C/out"
}

t_signal_timing_other_signals_recorded() {
  local sig num want bg ppid childpid rc i gone
  set -m
  for sig in QUIT USR1 USR2 ALRM PIPE; do
    num=$(kill -l $sig); want=$((128+num))
    runp --out "$C/o_$sig" --prompt slow >"$C/run_$sig.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    childpid=
    i=0
    while [ $i -lt 100 ]; do
      childpid=$(field "$C/o_$sig" child)
      [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
      sleep 0.2; i=$((i+1))
    done
    ppid=$(field "$C/o_$sig" pid)
    bg_record "$ppid"
    bg_record "$childpid"
    check "other $sig: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/o_$sig"
    [ -n "$ppid" ] && kill -$sig "$ppid" 2>/dev/null
    i=0
    while [ $i -lt 100 ] && [ ! -e "$C/o_$sig.exit" ]; do sleep 0.2; i=$((i+1)); done
    if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
    i=0
    while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    gone=0
    i=0
    while [ $i -lt 75 ]; do
      if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
      sleep 0.2; i=$((i+1))
    done
    check "other $sig: .exit $want" '[ "$(cat $C/o_$sig.exit 2>/dev/null)" = "$want" ]' "$C/o_$sig"
    check "other $sig: pirun rc $want" '[ "$rc" = "$want" ]' "$C/o_$sig"
    check "other $sig: reason killed" '[ "$(field $C/o_$sig reason)" = killed ]' "$C/o_$sig"
    check "other $sig: signal $sig" '[ "$(field $C/o_$sig signal)" = "$sig" ]' "$C/o_$sig"
    check "other $sig: record exit equals .exit" '[ "$(field $C/o_$sig exit)" = "$(cat $C/o_$sig.exit 2>/dev/null)" ] && [ -n "$(field $C/o_$sig exit)" ]' "$C/o_$sig"
    check "other $sig: child gone within 15s" '[ "$gone" = 1 ]' "$C/o_$sig"
  done
  set +m
}

t_doc_signals_trapped() {
  # r6-7 cycle 1 RED: pin the literal trapped set (pirun.sh SIGTAB_TERM)
  # and require the documented sets to EQUAL it, so a doc listing an extra
  # signal the code does not trap fails. The extra-signal mutant is
  # r6-7-sig-doc-extra.patch (README names SIGUSR3 as trapped).
  local readme=$HERE/README.md pirun=$HERE/pirun.sh sig rline hline missing="" term="" want="HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2" rset="" hset="" rextra="" hextra="" rmiss="" hmiss=""
  term=$(sed -n 's/^SIGTAB_TERM="\([^"]*\)".*/\1/p' "$pirun" | head -1)
  [ -n "$term" ] || term="HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2"
  rline=$(grep "are trapped" "$readme" 2>/dev/null | head -1)
  hline=$(grep "are trapped" "$pirun" 2>/dev/null | head -1)
  for sig in $term; do
    printf '%s' "$rline" | grep -qw -- "$sig" || missing="$missing readme:$sig"
    printf '%s' "$hline" | grep -qw -- "$sig" || missing="$missing header:$sig"
  done
  check "doc signals: README paragraph names exactly the trapped group" '[ -n "$rline" ] && ! printf "%s" "$missing" | grep -q "readme:"' ""
  check "doc signals: pirun.sh header names exactly the trapped group" '[ -n "$hline" ] && ! printf "%s" "$missing" | grep -q "header:"' ""
  [ -n "$missing" ] && echo "     missing:$missing"
  # r6-7 cycle 1: equality in both places and for SIGTAB_TERM itself. A
  # documented name is any signal-shaped word on the trapped line; the
  # pinned set has no overlaps (USR1/USR2 are distinct words).
  for sig in HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2 USR3; do
    printf '%s' "$rline" | grep -qw -- "$sig" && rset="$rset $sig"
    printf '%s' "$hline" | grep -qw -- "$sig" && hset="$hset $sig"
  done
  for sig in $rset; do case " $want " in *" $sig "*) :;; *) rextra="$rextra $sig";; esac; done
  for sig in $want; do case " $rset " in *" $sig "*) :;; *) rmiss="$rmiss $sig";; esac; done
  for sig in $hset; do case " $want " in *" $sig "*) :;; *) hextra="$hextra $sig";; esac; done
  for sig in $want; do case " $hset " in *" $sig "*) :;; *) hmiss="$hmiss $sig";; esac; done
  if [ -n "$rextra$rmiss" ]; then echo "     doc signals: README set [$rset] want [$want] extra:$rextra missing:$rmiss"; fi
  if [ -n "$hextra$hmiss" ]; then echo "     doc signals: header set [$hset] want [$want] extra:$hextra missing:$hmiss"; fi
  check "doc signals: README documented set equals the pinned trapped set" '[ -z "$rextra$rmiss" ]' ""
  check "doc signals: header documented set equals the pinned trapped set" '[ -z "$hextra$hmiss" ]' ""
  check "doc signals: SIGTAB_TERM equals the pinned trapped set" '[ "$term" = "$want" ]' ""
  return 0
}

t_signal_timing_int_when_started_ignored() {
  local real bg rc i ppid childpid gone nlarg
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  cat > "$C/ignint.sh" <<EOS3
#!/bin/bash
exec $real -I -B -c 'import os,signal,sys; signal.signal(signal.SIGINT, signal.SIG_IGN); os.execv(sys.argv[1], sys.argv[1:])' "$PIRUN" "\$@"
EOS3
  chmod +x "$C/ignint.sh"
  nlarg=$(printf 'line1\nline2')
  # slowpi sleeps before becoming the fake pi, so pirun records `child` long
  # before any fake-pi log exists (the CI race this guards against).
  cat > "$C/slowpi.sh" <<EOSLOW
#!/bin/bash
sleep 1
exec "$C/fakepi.sh" "\$@"
EOSLOW
  chmod +x "$C/slowpi.sh"
  _sandbox_ok && _sb=() || _sb=()
  if _sandbox_ok; then
    "$C/ignint.sh" --out "$C/out" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "m with spaces" --thinking high --prompt slow >"$C/run.log" 2>&1 &
  else
    PATH="$_libdir/testbin:$PATH" "$C/ignint.sh" --out "$C/out" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "m with spaces" --thinking high --prompt slow >"$C/run.log" 2>&1 &
  fi
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(field $C/out child)
    [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field $C/out pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "ignint: child seen" '[ -n "$childpid" ]' "$C/out"
  check "ignint: .stop pid equals bg pid (exec kept pid)" '[ "$ppid" = "$bg" ]' "$C/out"
  # `child` appears as soon as pirun spawns timeout/sandbox-exec, long before
  # the (slow) pi writes its log; only signal once pi has really started.
  i=0
  while [ $i -lt 75 ]; do
    [ -f "$FAKELOG.all" ] && grep -q "m with spaces" "$FAKELOG.all" 2>/dev/null && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -INT "$ppid" 2>/dev/null
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  if [ ! -e "$C/out.exit" ] && [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
  i=0
  while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  wait "$bg" 2>/dev/null; rc=$?
  gone=0
  i=0
  while [ $i -lt 75 ]; do
    if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "ignint: pirun rc 130" '[ "$rc" = 130 ]' "$C/out"
  check "ignint: .exit 130" '[ "$(cat $C/out.exit 2>/dev/null)" = 130 ]' "$C/out"
  check "ignint: record exit 130 reason killed signal INT" '[ "$(field $C/out exit)" = 130 ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = INT ]' "$C/out"
  check "ignint: child gone within 15s" '[ "$gone" = 1 ]' "$C/out"
  check "ignint: no PIRUN_REEXEC leak to pi" '[ ! -s "$FAKELOG.reexec" ]' "$C/out"
  check "ignint: model arg with spaces intact" 'grep -q -- "--model m with spaces" "$FAKELOG" 2>/dev/null || grep -q "m with spaces" "$FAKELOG.all" 2>/dev/null' "$C/out"
  # extra: argument holding a newline survives re-exec byte for byte
  if _sandbox_ok; then
    "$C/ignint.sh" --out "$C/out2" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$nlarg" --thinking high --prompt slow >"$C/run2.log" 2>&1 &
  else
    PATH="$_libdir/testbin:$PATH" "$C/ignint.sh" --out "$C/out2" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$nlarg" --thinking high --prompt slow >"$C/run2.log" 2>&1 &
  fi
  bg=$!
  bg_record "$bg"
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out2 pid); [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  bg_record "$ppid"
  check "ignint nl: second pirun pid equals bg" '[ -n "$ppid" ] && [ "$ppid" = "$bg" ]' "$C/out2"
  childpid=
  i=0
  while [ $i -lt 100 ]; do childpid=$(field $C/out2 child); [ -n "$childpid" ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$childpid"
  # `child` appears as soon as pirun spawns timeout/sandbox-exec, long before
  # the (slow) pi writes its log; only signal once pi has really started.
  i=0
  while [ $i -lt 75 ]; do
    [ -f "$FAKELOG.all" ] && grep -q "line2" "$FAKELOG.all" 2>/dev/null && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out2.exit" ]; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  check "ignint nl: second run ended 143" '[ "$rc" = 143 ] && [ "$(cat $C/out2.exit 2>/dev/null)" = 143 ]' "$C/out2"
  check "ignint nl: newline arg reached pi intact" '[ -f "$FAKELOG.all" ] && grep -q "line1" "$FAKELOG.all" && grep -q "line2" "$FAKELOG.all"' "$C/out2"
}

t_signal_timing_quit_pipe_when_started_ignored() {
  # Wall-clock waits (child 20 s, marker 15 s, .exit 10 s, child-gone 15 s)
  # instead of sleep counts, so a slow host cannot stretch a mutated run
  # past the 60 s gate alarm: each signal fails fast and prints its checks.
  local real bg rc i ppid childpid gone sig num want marker pfx t0 failed
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  cat > "$C/ignsig.sh" <<'EOSIG'
#!/bin/bash
_ignsig=$1; shift
exec REALPY -I -B -c 'import os,signal,sys; signal.signal(getattr(signal, sys.argv[1]), signal.SIG_IGN); os.execv(sys.argv[2], sys.argv[2:])' "$_ignsig" PIRUNPATH "$@"
EOSIG
  python3 -I -B -c 'import sys; p=sys.argv[1]; r=sys.argv[2]; q=sys.argv[3]; s=open(p).read().replace("REALPY", r).replace("PIRUNPATH", chr(34)+q+chr(34)); open(p, "w").write(s)' "$C/ignsig.sh" "$real" "$PIRUN"
  chmod +x "$C/ignsig.sh"
  cat > "$C/slowpi.sh" <<EOSLOW
#!/bin/bash
sleep 1
exec "$C/fakepi.sh" "\$@"
EOSLOW
  chmod +x "$C/slowpi.sh"
  for spec in "QUIT 3 131 quitmarker1" "PIPE 13 141 pipemarker1" "XFSZ 25 153 xfsnzmarker1"; do
    set -- $spec; sig=$1; num=$2; want=$3; marker=$4
    pfx=$C/out_$sig
    rm -f "${FAKELOG:?}.all" "${FAKELOG:?}"
    if _sandbox_ok; then
      "$C/ignsig.sh" "SIG$sig" --out "$pfx" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$marker" --thinking high --prompt slow >"$C/run_$sig.log" 2>&1 &
    else
      PATH="$_libdir/testbin:$PATH" "$C/ignsig.sh" "SIG$sig" --out "$pfx" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$marker" --thinking high --prompt slow >"$C/run_$sig.log" 2>&1 &
    fi
    bg=$!
    bg_record "$bg"
    childpid=
    t0=$SECONDS
    while :; do
      childpid=$(field "$pfx" child)
      [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
      [ $((SECONDS-t0)) -ge 20 ] && break
      sleep 0.2
    done
    ppid=$(field "$pfx" pid)
    bg_record "$ppid"
    bg_record "$childpid"
    check "ign$sig: child seen" '[ -n "$childpid" ]' "$pfx"
    check "ign$sig: .stop pid equals bg pid (exec kept pid)" '[ "$ppid" = "$bg" ]' "$pfx"
    t0=$SECONDS
    while :; do
      [ -f "$FAKELOG.all" ] && grep -q "$marker" "$FAKELOG.all" 2>/dev/null && break
      [ $((SECONDS-t0)) -ge 15 ] && break
      sleep 0.2
    done
    failed=0
    [ -n "$ppid" ] && kill -$sig "$ppid" 2>/dev/null
    t0=$SECONDS
    while :; do
      [ -e "$pfx.exit" ] && break
      [ $((SECONDS-t0)) -ge 10 ] && break
      sleep 0.2
    done
    if [ ! -e "$pfx.exit" ]; then
      failed=1
      check "ign$sig: pirun rc $want" 'false' "$pfx"
      check "ign$sig: .exit $want" 'false' "$pfx"
      check "ign$sig: record exit $want reason killed signal $sig" 'false' "$pfx"
      check "ign$sig: child gone within 15s" 'false' "$pfx"
      if [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
      if [ -n "$ppid" ]; then kill -TERM "$ppid" 2>/dev/null; fi
      t0=$SECONDS
      while kill -0 "$bg" 2>/dev/null && [ $((SECONDS-t0)) -lt 3 ]; do sleep 0.2; done
      if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
      wait "$bg" 2>/dev/null; rc=$?
      continue
    fi
    i=0
    while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    gone=0
    t0=$SECONDS
    while :; do
      if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
      [ $((SECONDS-t0)) -ge 15 ] && break
      sleep 0.2
    done
    if [ "$gone" = 0 ] && [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
    check "ign$sig: pirun rc $want" '[ "$rc" = "$want" ]' "$pfx"
    check "ign$sig: .exit $want" '[ "$(cat $pfx.exit 2>/dev/null)" = "$want" ]' "$pfx"
    check "ign$sig: record exit $want reason killed signal $sig" '[ "$(field $pfx exit)" = "$want" ] && [ "$(field $pfx reason)" = killed ] && [ "$(field $pfx signal)" = "$sig" ]' "$pfx"
    check "ign$sig: child gone within 15s" '[ "$gone" = 1 ]' "$pfx"
  done
}

t_signal_timing_hup_term_when_started_ignored() {
  local real bg rc i ppid childpid gone sig marker pfx still noexit running
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  cat > "$C/ignsig.sh" <<'EOSIG2'
#!/bin/bash
_ignsig=$1; shift
exec REALPY -I -B -c 'import os,signal,sys; signal.signal(getattr(signal, sys.argv[1]), signal.SIG_IGN); os.execv(sys.argv[2], sys.argv[2:])' "$_ignsig" PIRUNPATH "$@"
EOSIG2
  python3 -I -B -c 'import sys; p=sys.argv[1]; r=sys.argv[2]; q=sys.argv[3]; s=open(p).read().replace("REALPY", r).replace("PIRUNPATH", chr(34)+q+chr(34)); open(p, "w").write(s)' "$C/ignsig.sh" "$real" "$PIRUN"
  chmod +x "$C/ignsig.sh"
  cat > "$C/slowpi.sh" <<EOSLOW2
#!/bin/bash
sleep 1
exec "$C/fakepi.sh" "\$@"
EOSLOW2
  chmod +x "$C/slowpi.sh"
  for spec in "HUP hupmarker1" "TERM termmarker1"; do
    set -- $spec; sig=$1; marker=$2
    pfx=$C/out_$sig
    rm -f "${FAKELOG:?}.all" "${FAKELOG:?}"
    if _sandbox_ok; then
      "$C/ignsig.sh" "SIG$sig" --out "$pfx" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$marker" --thinking high --prompt slow >"$C/run_$sig.log" 2>&1 &
    else
      PATH="$_libdir/testbin:$PATH" "$C/ignsig.sh" "SIG$sig" --out "$pfx" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/slowpi.sh" --agent-dir "$C/agent" --model "$marker" --thinking high --prompt slow >"$C/run_$sig.log" 2>&1 &
    fi
    bg=$!
    bg_record "$bg"
    childpid=
    i=0
    while [ $i -lt 100 ]; do
      childpid=$(field "$pfx" child)
      [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
      sleep 0.2; i=$((i+1))
    done
    ppid=$(field "$pfx" pid)
    bg_record "$ppid"
    bg_record "$childpid"
    check "ign$sig stay: child seen" '[ -n "$childpid" ]' "$pfx"
    check "ign$sig stay: .stop pid equals bg pid (exec kept pid)" '[ "$ppid" = "$bg" ]' "$pfx"
    i=0
    while [ $i -lt 75 ]; do
      [ -f "$FAKELOG.all" ] && grep -q "$marker" "$FAKELOG.all" 2>/dev/null && break
      sleep 0.2; i=$((i+1))
    done
    [ -n "$ppid" ] && kill -$sig "$ppid" 2>/dev/null
    sleep 3
    still=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && still=1
    noexit=0; [ ! -e "$pfx.exit" ] && noexit=1
    running=$(field "$pfx" state)
    check "ign$sig stay: pirun still running after $sig" '[ "$still" = 1 ]' "$pfx"
    check "ign$sig stay: no .exit after $sig" '[ "$noexit" = 1 ]' "$pfx"
    check "ign$sig stay: .stop state still running" '[ "$running" = running ]' "$pfx"
    [ -n "$ppid" ] && kill -INT "$ppid" 2>/dev/null
    i=0
    while [ $i -lt 100 ] && [ ! -e "$pfx.exit" ]; do sleep 0.2; i=$((i+1)); done
    if [ ! -e "$pfx.exit" ] && [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
    i=0
    while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    gone=0
    i=0
    while [ $i -lt 75 ]; do
      if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
      sleep 0.2; i=$((i+1))
    done
    check "ign$sig stay: clean INT end .exit 130" '[ "$(cat $pfx.exit 2>/dev/null)" = 130 ]' "$pfx"
    check "ign$sig stay: clean INT end rc 130" '[ "$rc" = 130 ]' "$pfx"
    check "ign$sig stay: record exit 130 reason killed signal INT" '[ "$(field $pfx exit)" = 130 ] && [ "$(field $pfx reason)" = killed ] && [ "$(field $pfx signal)" = INT ]' "$pfx"
    check "ign$sig stay: child gone within 15s" '[ "$gone" = 1 ]' "$pfx"
  done
}

t_doc_int_when_started_ignored() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc ignint: readme exists" 'false' ""; return; }
  check "doc ignint: README says INT handled when started ignored (from &)" 'grep -qiE "INT.*(ignored|started.*ignored)|started with INT ignored" "$readme" && grep -q "&" "$readme"' ""
  return 0
}

t_signal_timing_sigkill_before_child_record() {
  local real bg rc i ppid childpid gone
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  mkdir -p "$C/shim"
  cat > "$C/shim/python3" <<EOS4
#!/bin/bash
if [ "\$5" = running ] && [ -n "\${10}" ]; then
  : > "$C/rec.started"
  sleep 5
fi
exec "$real" "\$@"
EOS4
  chmod +x "$C/shim/python3"
  set -m
  PATH="$C/shim:$PATH" runp --prompt slow >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rec.started" ]; do sleep 0.2; i=$((i+1)); done
  check "sigkill before child record: shim saw running with child (rec.started)" '[ -e "$C/rec.started" ]' "$C/out"
  ppid=
  i=0
  while [ $i -lt 100 ]; do ppid=$(field $C/out pid); [ -n "$ppid" ] && [ "$ppid" != 0 ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  check "sigkill before child record: loop-top pid seen" '[ -n "$ppid" ] && [ "$ppid" != 0 ]' "$C/out"
  # capture pi pid (fake writes it; entries are bg subshell, pi, then ppid appended above)
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(while read -r _q; do [ -n "$_q" ] || continue; [ "$_q" = "$bg" ] && continue; [ "$_q" = "$ppid" ] && continue; printf '%s' "$_q"; break; done < "$C/pids" 2>/dev/null)
    [ -n "$childpid" ] && break
    sleep 0.2; i=$((i+1))
  done
  bg_record "$childpid"
  check "sigkill before child record: pi pid seen in pids" '[ -n "$childpid" ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  # poll the 20s window: pi gone, .exit 137, and (snapshotted) an ended/killed/KILL record.
  # The orphaned shim writes its delayed running record ~5s in, so sample the record during the window.
  gone=0; saw=0; ex137=0
  i=0
  while [ $i -lt 100 ]; do
    if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; fi
    if [ "$(cat $C/out.exit 2>/dev/null)" = 137 ]; then ex137=1; fi
    if [ "$(field $C/out state)" = ended ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]; then saw=1; fi
    [ "$gone" = 1 ] && [ "$ex137" = 1 ] && [ "$saw" = 1 ] && break
    sleep 0.2; i=$((i+1))
  done
  if [ "$gone" = 0 ] && [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
  if [ "$saw" = 0 ]; then i=0; while [ $i -lt 25 ]; do if [ "$(field $C/out state)" = ended ] && [ "$(field $C/out reason)" = killed ]; then saw=1; break; fi; sleep 0.2; i=$((i+1)); done; fi
  check "sigkill before child record: pi gone within 20s" '[ "$gone" = 1 ]' "$C/out"
  check "sigkill before child record: .exit 137" '[ "$ex137" = 1 ]' "$C/out"
  check "sigkill before child record: reason killed signal KILL (seen in window)" '[ "$saw" = 1 ]' "$C/out"
  # retrospective coverage (added after green per task): during retry backoff .child holds no pid
  echo 0 > "$C/count"; rm -f "$C/count.mode"
  runp --out "$C/o2" --retry-on '"finalError":"503' --tries 2 --backoff 5 --prompt flaky >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && ! grep -q "retry in" "$C/o2.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  check "sigkill before child record retry: backoff seen (.model retry in)" 'grep -q "retry in" "$C/o2.model" 2>/dev/null' "$C/o2"
  check "sigkill before child record retry: .child holds no pid during backoff" '[ ! -s "$C/o2.child" ]' "$C/o2"
  ppid=$(field $C/o2 pid)
  bg_record "$ppid"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  check "sigkill before child record retry: ended 143" '[ "$rc" = 143 ]' "$C/o2"
}

t_doc_readme_child() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh row
  row=$(grep "PREFIX.child" "$readme" 2>/dev/null | head -1)
  check "doc child: README .child row exists" '[ -n "$row" ]' ""
  check "doc child: row says spawned wrapper writes it" 'printf "%s" "$row" | grep -qi "spawned wrapper writes"' ""
  check "doc child: row names pirun pid and pi pid" 'printf "%s" "$row" | grep -qi "pirun" && printf "%s" "$row" | grep -qi "pi"' ""
  check "doc child: row says before pi starts and emptied when it ends" 'printf "%s" "$row" | grep -qi "before pi starts" && printf "%s" "$row" | grep -qi "emptied"' ""
  check "doc child: row no longer says Not a file pirun writes" '! grep -q "Not a file" "$readme"' ""
  check "doc child: pirun.sh spawned wrapper writes .child at spawn" 'grep -q "child.tmp" "$pirun" && grep -q "pirun-child" "$pirun"' ""
  return 0
}

t_signal_timing_sigkill_before_watcher() {
  local real bg rc i ppid
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  mkdir -p "$C/shim"
  cat > "$C/shim/python3" <<EOS5
#!/bin/bash
if [ "\$5" = running ] && [ ! -e "$C/first.mark" ]; then
  : > "$C/first.mark"
  : > "$C/first.started"
  sleep 5
fi
exec "$real" "\$@"
EOS5
  chmod +x "$C/shim/python3"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/first.started" ]; do sleep 0.2; i=$((i+1)); done
  check "sigkill before watcher: first running call seen (first.started)" '[ -e "$C/first.started" ]' "$C/out"
  kill -KILL -- -"$bg" 2>/dev/null
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  ppid=$(field $C/out pid)
  bg_record "$ppid"
  check "sigkill before watcher: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill before watcher: .stop state ended" '[ "$(field $C/out state)" = ended ]' "$C/out"
  check "sigkill before watcher: reason killed signal KILL" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]' "$C/out"
}

t_signal_timing_old_watcher_stands_down() {
  local real bgA bgB rc i pidA pidB watchA childA alive
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  set -m
  runp --prompt slow >"$C/runA.log" 2>&1 &
  bgA=$!
  bg_record "$bgA"
  childA=
  i=0
  while [ $i -lt 100 ]; do childA=$(field $C/out child); [ -n "$childA" ] && [ "$childA" != 0 ] && break; sleep 0.2; i=$((i+1)); done
  pidA=$(field $C/out pid)
  bg_record "$pidA"
  bg_record "$childA"
  check "old watcher: A running with child" '[ -n "$childA" ] && [ -n "$pidA" ]' "$C/out"
  watchA=
  i=0
  while [ $i -lt 50 ]; do watchA=$(pgrep -f "watch $C/out " 2>/dev/null | head -1); [ -n "$watchA" ] && break; sleep 0.2; i=$((i+1)); done
  check "old watcher: A watcher found by pgrep" '[ -n "$watchA" ]' "$C/out"
  echo "     bgA=$bgA pidA=$pidA watchA=$watchA childA=$childA"
  bg_record "$watchA"
  [ -n "$watchA" ] && kill -STOP "$watchA" 2>/dev/null
  kill -KILL -- -"$bgA" 2>/dev/null
  set +m
  i=0
  while [ $i -lt 100 ] && [ -n "$pidA" ] && kill -0 "$pidA" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  alive=0; [ -n "$pidA" ] && kill -0 "$pidA" 2>/dev/null && alive=1
  check "old watcher: A pirun gone" '[ "$alive" = 0 ]' "$C/out"
  wait "$bgA" 2>/dev/null
  mkdir -p "$C/shim"
  cat > "$C/shim/python3" <<EOS6
#!/bin/bash
if [ "\$5" = running ] && [ ! -e "$C/b.mark" ]; then
  : > "$C/b.mark"
  _gi=0
  while [ ! -e "$C/b.go" ] && [ \$_gi -lt 100 ]; do sleep 0.2; _gi=\$((_gi+1)); done
fi
exec "$real" "\$@"
EOS6
  chmod +x "$C/shim/python3"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish >"$C/runB.log" 2>&1 &
  bgB=$!
  bg_record "$bgB"
  pidB=
  i=0
  while [ $i -lt 100 ]; do
    if [ -f "$C/out.lock/pid" ] && [ ! -e "$C/out.stop" ]; then pidB=$(cat "$C/out.lock/pid" 2>/dev/null); [ -n "$pidB" ] && break; fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$pidB"
  check "old watcher: B took lock and cleared .stop" '[ -n "$pidB" ] && [ ! -e "$C/out.stop" ]' "$C/out"
  echo "     bgB=$bgB pidB=$pidB lockpid=$(cat $C/out.lock/pid 2>/dev/null)"
  [ -n "$watchA" ] && kill -CONT "$watchA" 2>/dev/null
  i=0
  while [ $i -lt 15 ]; do sleep 0.2; i=$((i+1)); done
  set +m
  check "old watcher: no .exit written over B after 3s" '[ ! -e "$C/out.exit" ]' "$C/out"
  if [ -e "$C/out.stop" ]; then check "old watcher: .stop absent or B pid" '[ "$(field $C/out pid)" = "$pidB" ]' "$C/out"; else check "old watcher: .stop absent or B pid (absent)" 'true' "$C/out"; fi
  : > "$C/b.go"
  i=0
  while [ $i -lt 100 ] && kill -0 "$bgB" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bgB" 2>/dev/null; rc=$?
  check "old watcher: B finished .exit 0" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "old watcher: B record finished pid B" '[ "$(field $C/out reason)" = finished ] && [ "$(field $C/out pid)" = "$pidB" ]' "$C/out"
  if [ -n "$watchA" ] && kill -0 "$watchA" 2>/dev/null; then kill -KILL "$watchA" 2>/dev/null; echo "     watchA $watchA was still alive; killed"; fi
  bg_record "$watchA"; echo "$bgA $pidA $bgB $pidB" > "$C/oldwatch.pids"
}

t_signal_timing_old_watcher_leaves_rerun_child() {
  # r5r cycle C: kill old-watcher-no-standdown (faithful: only the watcher
  # takeover's record-pid and lock-pid stand-downs removed). Wake the old
  # watcher after run B has published its running record with B's pid and a
  # live slow child. On HEAD the old watcher stands down on the record pid
  # and leaves B's records, lock and child alone. Under the mutant it falls
  # through to the child stop with B's child from the record and TERMs it,
  # which the checks below catch (child sig file, B records, B lock).
  # Staging: the rerun's lock pid file is renamed away before the wake and
  # restored after the 5 s window (B is parked in the python3 shim until
  # then, so B cannot observe it; the old watcher reads the lock first, so
  # with B's lock present its _lpid0 check stands down before the removed
  # record-pid check is reached on HEAD and mutant alike). Without a lock
  # pid the removed record-pid check is the only thing standing the old
  # watcher down on HEAD.
  local real bgA bgB rc i pidA pidB watchA childA childB
  real=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { real=$_cand; break; }; done
  [ -n "$real" ] || real=$(type -P python3)
  set -m
  runp --prompt slow --timeout 60 >"$C/runA.log" 2>&1 </dev/null &
  bgA=$!
  bg_record "$bgA"
  childA=
  i=0
  while [ $i -lt 100 ]; do childA=$(field "$C/out" child); [ -n "$childA" ] && [ "$childA" != 0 ] && break; sleep 0.2; i=$((i+1)); done
  pidA=$(field "$C/out" pid)
  bg_record "$pidA"
  bg_record "$childA"
  check "old watcher child: A running with child" '[ -n "$childA" ] && [ -n "$pidA" ]' "$C/out"
  watchA=
  i=0
  while [ $i -lt 50 ]; do watchA=$(pgrep -f "watch $C/out " 2>/dev/null | head -1); [ -n "$watchA" ] && break; sleep 0.2; i=$((i+1)); done
  check "old watcher child: A watcher found by pgrep" '[ -n "$watchA" ]' "$C/out"
  bg_record "$watchA"
  [ -n "$watchA" ] && kill -STOP "$watchA" 2>/dev/null
  kill -KILL -- -"$bgA" 2>/dev/null
  set +m
  i=0
  while [ $i -lt 100 ] && [ -n "$pidA" ] && kill -0 "$pidA" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bgA" 2>/dev/null
  rm -f "${FAKECOUNT:?}.sig"
  mkdir -p "$C/shim"
  cat > "$C/shim/python3" <<EOS8
#!/bin/bash
if [ "\$5" = running ] && [ ! -e "$C/c.mark" ]; then
  : > "$C/c.mark"
  _gi=0
  while [ ! -e "$C/c.go" ] && [ \$_gi -lt 100 ]; do sleep 0.2; _gi=\$((_gi+1)); done
fi
exec "$real" "\$@"
EOS8
  chmod +x "$C/shim/python3"
  set -m
  PATH="$C/shim:$PATH" runp --prompt slow --timeout 60 >"$C/runB.log" 2>&1 </dev/null &
  bgB=$!
  bg_record "$bgB"
  pidB=
  i=0
  while [ $i -lt 100 ]; do
    if [ -f "$C/out.lock/pid" ] && [ ! -e "$C/out.stop" ]; then pidB=$(cat "$C/out.lock/pid" 2>/dev/null); [ -n "$pidB" ] && break; fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$pidB"
  check "old watcher child: B took lock and cleared .stop" '[ -n "$pidB" ] && [ ! -e "$C/out.stop" ]' "$C/out"
  printf '%s\n' "$pidB" > "$C/plock.pid"
  : > "$C/c.go"
  childB=
  i=0
  while [ $i -lt 100 ]; do
    if [ "$(field "$C/out" pid 2>/dev/null)" = "$pidB" ] && [ "$(field "$C/out" state 2>/dev/null)" = running ]; then childB=$(field "$C/out" child); [ -n "$childB" ] && [ "$childB" != 0 ] && break; fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$childB"
  check "old watcher child: B running record with B child" '[ -n "$childB" ] && [ "$(field $C/out pid)" = "$pidB" ]' "$C/out"
  echo "     bgA=$bgA pidA=$pidA watchA=$watchA bgB=$bgB pidB=$pidB childB=$childB"
  mv "$C/out.lock/pid" "$C/out.lock/pid.held" 2>/dev/null
  [ -n "$watchA" ] && kill -CONT "$watchA" 2>/dev/null
  i=0
  while [ $i -lt 25 ]; do sleep 0.2; i=$((i+1)); done
  set +m
  mv "$C/out.lock/pid.held" "$C/out.lock/pid" 2>/dev/null
  check "old watcher child: B child never TERMed by old watcher" '[ ! -e "${FAKECOUNT:?}.sig" ]' "$C/out"
  check "old watcher child: B running record intact" '[ "$(field $C/out pid)" = "$pidB" ] && [ "$(field $C/out state)" = running ] && [ "$(field $C/out child)" = "$childB" ]' "$C/out"
  check "old watcher child: B lock still names B" '[ "$(cat $C/out.lock/pid 2>/dev/null)" = "$pidB" ]' "$C/out"
  check "old watcher child: no .exit over B" '[ ! -e "$C/out.exit" ]' "$C/out"
  if [ -n "$pidB" ]; then kill -TERM "$pidB" 2>/dev/null; fi
  i=0
  while [ $i -lt 100 ] && kill -0 "$bgB" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  wait "$bgB" 2>/dev/null; rc=$?
  check "old watcher child: B ends 143" '[ "$rc" = 143 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  if [ -n "$watchA" ] && kill -0 "$watchA" 2>/dev/null; then kill -KILL "$watchA" 2>/dev/null; echo "     watchA $watchA was still alive; killed"; fi
}

t_signal_timing_watcher_terms_before_kill() {
  local bg ppid childpid rc i gone
  # slowpi sleeps before becoming the fake pi, so pirun records `child` long
  # before the fake pi installs its TERM trap (the race this case guards).
  cat > "$C/slowpi.sh" <<EOSLOW
#!/bin/bash
sleep 1
exec "$C/fakepi.sh" "\$@"
EOSLOW
  chmod +x "$C/slowpi.sh"
  rm -f "${FAKECOUNT:?}.sig" "${FAKECOUNT:?}.pid"
  runp --pi "$C/slowpi.sh" --prompt slowpid >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do childpid=$(field $C/out child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field $C/out pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "watcher grace: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/out"
  # `child` appears as soon as pirun spawns timeout/sandbox-exec, long
  # before the (slow) pi installs its TERM trap; slowpid writes
  # $FAKECOUNT.pid only after the trap. Wait for it before the SIGKILL,
  # so the watcher (polls every 1 s) TERMs a pi whose trap is in place.
  i=0
  while [ $i -lt 75 ]; do
    [ -s "${FAKECOUNT:?}.pid" ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  gone=0
  i=0
  while [ $i -lt 100 ]; do
    if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "watcher grace: count.sig holds term" 'grep -qx term "$FAKECOUNT.sig" 2>/dev/null' "$C/out"
  check "watcher grace: pi gone" '[ "$gone" = 1 ]' "$C/out"
  check "watcher grace: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  if [ "$gone" = 0 ] && [ -n "$childpid" ]; then kill -KILL -- -"$childpid" 2>/dev/null; fi
}

t_doc_watcher_grace() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rline hline
  rline=$(grep "are trapped" "$readme" 2>/dev/null | head -1)
  hline=$(grep "watcher" "$pirun" 2>/dev/null | head -1)
  check "doc watcher grace: README paragraph says TERM then kill after 10 seconds" 'printf "%s" "$rline" | grep -qi "TERM" && printf "%s" "$rline" | grep -q "10 seconds"' ""
  check "doc watcher grace: pirun.sh header watcher line says TERM/kill after 10 seconds" 'printf "%s" "$hline" | grep -qi "TERM" && printf "%s" "$hline" | grep -q "10 seconds"' ""
  return 0
}

t_doc_watcher_fallback_pid() {
  # r5s cycle B (docs), style of t_doc_timeout_verdict_milliseconds: the
  # header signals paragraph (line 25) and README (line 61) both say the
  # watcher stops the child by its process group and falls back to
  # signalling the pid itself before that group exists (until timeout has
  # made the child a group leader), with the same TERM/wait/KILL sequence.
  local hdr readme
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc watcher fallback: header watcher stops child by process group" 'printf "%s" "$hdr" | grep -qiE "watcher stops the child by its process group"' ""
  check "doc watcher fallback: header falls back to pid before group exists" 'printf "%s" "$hdr" | grep -qiE "falls back to signalling the pid itself before that group exists"' ""
  check "doc watcher fallback: header until timeout made child group leader" 'printf "%s" "$hdr" | grep -qiE "until timeout has made the child a group leader"' ""
  check "doc watcher fallback: header same TERM wait KILL sequence" 'printf "%s" "$hdr" | grep -qiE "same TERM, wait up to 10 s, KILL sequence"' ""
  check "doc watcher fallback: readme watcher stops child by process group" 'printf "%s" "$readme" | grep -qiE "watcher stops the child by its process group"' ""
  check "doc watcher fallback: readme falls back to pid before group exists" 'printf "%s" "$readme" | grep -qiE "falls back to signalling the pid itself before that group exists"' ""
  check "doc watcher fallback: readme until timeout made child group leader" 'printf "%s" "$readme" | grep -qiE "until .timeout. has made the child a group leader"' ""
  check "doc watcher fallback: readme same TERM wait KILL sequence" 'printf "%s" "$readme" | grep -qiE "same .TERM., wait up to 10 seconds, .KILL. sequence"' ""
}

t_resume_timing_sigkill_after_rejected_counts_try() {
  local bg ppid rc i have_hold
  export FAKECPUFILE=$C/cpu PICPUHI=50 PICPULO=40 PICPUWIN=1 PICPUSTEP=1 PIHEAVYPATH=0
  PIHEAVYPATH=0 runp --retry-on '"finalError":"503' --tries 3 --backoff 2 --prompt rejectresumecpu >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  have_hold=0
  i=0
  while [ $i -lt 100 ]; do
    if grep -q "resume-rejected" "$C/out.model" 2>/dev/null && grep -q "cpu hold" "$C/out.model" 2>/dev/null; then have_hold=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "sigkill after rejected resume: resume-rejected then cpu hold seen" '[ "$have_hold" = 1 ]' "$C/out"
  check "sigkill after rejected resume: fake flipped cpu file to 100" '[ "$(cat $C/cpu 2>/dev/null)" = 100 ]' "$C/out"
  ppid=$(field $C/out pid)
  bg_record "$ppid"
  check "sigkill after rejected resume: pirun pid seen" '[ -n "$ppid" ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  check "sigkill after rejected resume: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill after rejected resume: reason killed signal KILL" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]' "$C/out"
  check "sigkill after rejected resume: tries 3" '[ "$(field $C/out tries)" = 3 ]' "$C/out"
}

_backdate() { local old; old=$(python3 -I -B -c 'import datetime,sys; print((datetime.datetime.now()-datetime.timedelta(seconds=int(sys.argv[1]))).strftime("%Y%m%d%H%M.%S"))' "${2:-60}"); touch -t "$old" "$1"; }
_wait_bg() { local bg=$1 n=${2:-100} i=0; while [ $i -lt $n ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done; ! kill -0 "$bg" 2>/dev/null; }
_wait_exit() { local f=$1 n=${2:-100} i=0; while [ $i -lt $n ] && [ ! -f "$f" ]; do sleep 0.2; i=$((i+1)); done; [ -f "$f" ]; }
_dead_pid() { local d; sleep 60 & d=$!; bg_record "$d"; kill "$d" 2>/dev/null; wait "$d" 2>/dev/null; DEADPID=$d; }
_dead_pid_fast() { local d; sleep 60 & d=$!; bg_record "$d"; kill -9 "$d" 2>/dev/null; _wait_bg "$d" 50; wait "$d" 2>/dev/null; DEADPID=$d; }
_no_slots() { local d; for d in "$1"/s*; do [ -e "$d" ] && return 1; done; return 0; }
_stop_bg() { local pfx=$1 bg=$2 pp; pp=$(field "$pfx" pid 2>/dev/null); if [ -n "$pp" ]; then bg_record "$pp"; kill -TERM "$pp" 2>/dev/null; else kill -TERM "$bg" 2>/dev/null; fi; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; }

_lk_signal_in_mkdir() {  # _lk_signal_in_mkdir hardcap|psf: XFSZ while pirun waits on its parked lk mkdir leaves no lock
  local tgt=$1 o="$C/out" pname="" glob="" lockpath="" bg="" ppid="" rc=98 hit=0 i=0
  case $tgt in
    hardcap) pname=lkhc; glob="*/hardcap.lock"; lockpath="$PISTATE/hardcap.lock";;
    *) pname=lkpsf; glob="*/pools/*.lock"; lockpath="$PISTATE/pools/codex_m1.lock";;
  esac
  park "$pname" mkdir "$glob"
  PIHARDCAP=1 PATH=$(park_path) runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if park_wait "$pname" 15; then hit=1; fi
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  bg_record "$ppid"
  echo "     lk signal in mkdir $tgt: hit=$hit ppid=$ppid lockexists=$( [ -e "$lockpath" ] && echo yes || echo no)"
  check "lk signal in mkdir $tgt: parked at the $tgt lk mkdir with pirun pid seen" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -XFSZ "$ppid" 2>/dev/null
  park_go "$pname"
  _wait_exit "$o.exit" 150
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 25 ] && [ -e "$o.lock" ]; do sleep 0.2; i=$((i+1)); done
  echo "     lk signal in mkdir $tgt: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) lock=$lockpath lockexists=$( [ -e "$lockpath" ] && echo yes || echo no) pidfile=$(cat "$lockpath/pid" 2>/dev/null)"
  check "lk signal in mkdir $tgt: .exit 153" '[ "$(cat $o.exit 2>/dev/null)" = 153 ]' "$o"
  check "lk signal in mkdir $tgt: pirun rc 153" '[ "$rc" = 153 ]' "$o"
  check "lk signal in mkdir $tgt: no $tgt lock left behind" '[ ! -e "$lockpath" ]' "$o"
  check "lk signal in mkdir $tgt: no generic lock left behind" '! _generic_locks_bad' "$o"
  assert_clean "$o" 153
}

t_lk_signal_in_mkdir_leaves_no_lock() { _lk_signal_in_mkdir hardcap; }

t_lk_signal_in_mkdir_leaves_no_lock_psf() { _lk_signal_in_mkdir psf; }

t_lk_signal_in_retry_mkdir_leaves_no_lock() {  # XFSZ while pirun waits on its parked RETRY lk mkdir (first mkdir failed on a live foreign lock) leaves no lock
  local o="$C/out" lockpath="$PISTATE/hardcap.lock" bg="" ppid="" rc=98 h1=0 h2=0 holder="" i=0
  mkdir -p "$PISTATE"
  sleep 60 & holder=$!
  bg_record "$holder"
  mkdir "$lockpath" && echo "$holder" > "$lockpath/pid"
  park r1 mkdir "*/hardcap.lock"
  PIHARDCAP=1 PATH=$(park_path) runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if park_wait r1 15; then h1=1; fi
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  bg_record "$ppid"
  # the park shim stops at the first glob match even once that park has fired, so a second park on the same glob never fires: drop r1 and register r2 (case-private parks file) before releasing r1
  : > "$C/parkbin/mkdir.parks"
  park r2 mkdir "*/hardcap.lock"
  park_go r1
  if park_wait r2 15; then h2=1; fi
  # r2 holds the retry mkdir; only now free the lock (removing it earlier could beat r1's own mkdir), so the parked retry mkdir succeeds
  rm -rf "${lockpath:?}"
  kill -KILL "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
  echo "     lk signal in retry mkdir: h1=$h1 h2=$h2 ppid=$ppid"
  check "lk signal in retry mkdir: parked at the first (failing) and the retry mkdir with pirun pid seen" '[ "$h1" = 1 ] && [ "$h2" = 1 ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -XFSZ "$ppid" 2>/dev/null
  park_go r2
  _wait_exit "$o.exit" 150
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 25 ] && [ -e "$o.lock" ]; do sleep 0.2; i=$((i+1)); done
  echo "     lk signal in retry mkdir: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) lockexists=$( [ -e "$lockpath" ] && echo yes || echo no) pidfile=$(cat "$lockpath/pid" 2>/dev/null)"
  check "lk signal in retry mkdir: .exit 153" '[ "$(cat $o.exit 2>/dev/null)" = 153 ]' "$o"
  check "lk signal in retry mkdir: pirun rc 153" '[ "$rc" = 153 ]' "$o"
  check "lk signal in retry mkdir: no hardcap lock left behind" '[ ! -e "$lockpath" ]' "$o"
  check "lk signal in retry mkdir: no generic lock left behind" '! _generic_locks_bad' "$o"
  assert_clean "$o" 153
}

t_slot_timing_pidless_old_slot_reclaimed() {
  # Wall-clock 20 s waiter (the old _wait_bg 100 count claimed 20 s) per
  # row; the run is stopped with _wall_stop_bg on a miss so the second row
  # never starts late and the case returns well under the gate alarm.
  local bg rc ppid _t0 _missed
  mkdir -p "$PISLOTS/s1"; : > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  _backdate "$PISLOTS/s1/pid" 60; _backdate "$PISLOTS/s1" 60
  PIHARDCAP=1 runp --prompt finish >"$C/run1.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=$(field "$C/out" pid 2>/dev/null); bg_record "$ppid"
  _t0=$SECONDS; _missed=0
  while kill -0 "$bg" 2>/dev/null; do
    if [ ! -d "$PISLOTS/s1" ] || [ -e "$FAKELOG" ]; then break; fi
    if [ $((SECONDS-_t0)) -ge 5 ]; then _missed=1; break; fi
    sleep 0.2
  done
  if [ "$_missed" = 1 ]; then _wall_stop_bg "$C/out" "$bg"; rc=$WALL_RC;
  elif _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/out" "$bg"; rc=$WALL_RC; fi
  check "pidless old (empty pid): exit 0" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "pidless old (empty pid): no s* left" '_no_slots "$PISLOTS"' "$C/out"
  mkdir -p "$PISLOTS/s1"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"; _backdate "$PISLOTS/s1" 60
  PIHARDCAP=1 runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=$(field "$C/o2" pid 2>/dev/null); bg_record "$ppid"
  rm -f "$FAKELOG"
  _t0=$SECONDS; _missed=0
  while kill -0 "$bg" 2>/dev/null; do
    if [ ! -d "$PISLOTS/s1" ] || [ -e "$FAKELOG" ]; then break; fi
    if [ $((SECONDS-_t0)) -ge 5 ]; then _missed=1; break; fi
    sleep 0.2
  done
  if [ "$_missed" = 1 ]; then _wall_stop_bg "$C/o2" "$bg"; rc=$WALL_RC;
  elif _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/o2" "$bg"; rc=$WALL_RC; fi
  check "pidless old (no pid file): exit 0" '[ "$rc" = 0 ] && [ "$(cat $C/o2.exit 2>/dev/null)" = 0 ]' "$C/o2"
  check "pidless old (no pid file): no s* left" '_no_slots "$PISLOTS"' "$C/o2"
}

t_slot_timing_pidless_young_slot_kept() {
  local bg rc i kept
  mkdir -p "$PISLOTS/s1"; : > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  rm -f "$FAKELOG" "$FAKELOG.all"
  PISLOTGRACE=30 PIHARDCAP=1 runp --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  kept=1; i=0
  while [ $i -lt 15 ]; do if [ ! -d "$PISLOTS/s1" ] || [ -e "$FAKELOG" ] || ! kill -0 "$bg" 2>/dev/null; then kept=0; break; fi; sleep 0.2; i=$((i+1)); done
  check "pidless young: s1 kept and pi not started after 3s" '[ "$kept" = 1 ] && [ -d "$PISLOTS/s1" ] && [ ! -e "$FAKELOG" ]' "$C/out"
  rm -rf "$PISLOTS/s1"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/out" "$bg"; rc=$?; fi
  check "pidless young: completes exit 0 after s1 removed" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
}

t_heavy_timing_pidless_old_slot_reclaimed() {
  local bg rc shim="$HERE/piheavy.sh"
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"; rm -f "$C/heavy.ran"
  mkdir -p "$PIHEAVYDIR/h1" "$PIHEAVYDIR/h2"; : > "$PIHEAVYDIR/h1/pid"; : > "$PIHEAVYDIR/h2/pid"
  _backdate "$PIHEAVYDIR/h1/pid" 60; _backdate "$PIHEAVYDIR/h1" 60; _backdate "$PIHEAVYDIR/h2/pid" 60; _backdate "$PIHEAVYDIR/h2" 60
  PIHEAVY=2 PIHEAVYWAIT=3 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$C/heavy.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25; wait "$bg" 2>/dev/null; rc=$?; fi
  check "heavy pidless old: wrapped command exits 0 not 75" '[ "$rc" = 0 ]' ""
  check "heavy pidless old: wrapped command ran" '[ -e "$C/heavy.ran" ]' ""
}

t_heavy_timing_piwait_bad_value_still_times_out() {
  local shim="$HERE/piheavy.sh" holder bg rc start elapsed waited_ok label log
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"
  cat > "$C/run-unset.sh" <<EOSH2
#!/bin/bash
if [ -z "\${PIWAIT+x}" ]; then echo unset > "$C/piwait-unset.seen"; else echo "set" > "$C/piwait-unset.seen"; fi
exec $HERE/piheavy.sh python3 -m unittest
EOSH2
  chmod +x "$C/run-unset.sh"
  rm -f "$C/heavy.ran" "$C/piwait-unset.seen"
  sleep 60 &
  holder=$!
  bg_record "$holder"
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
  for label in zero abc unset; do
    log="$C/heavy-$label.log"
    rm -f "$C/heavy.ran"
    start=$(date +%s)
    case $label in
      zero) PIWAIT=0 PIHEAVY=1 PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$log" 2>&1 & ;;
      abc) PIWAIT=abc PIHEAVY=1 PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$log" 2>&1 & ;;
      unset) env -u PIWAIT PIHEAVY=1 PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$C/run-unset.sh" >"$log" 2>&1 & ;;
    esac
    bg=$!
    bg_record "$bg"
    waited_ok=0
    if _wait_bg "$bg" 75; then waited_ok=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
    elapsed=$(( $(date +%s) - start ))
    check "heavy piwait $label: exits 75 within 10s" '[ "$waited_ok" = 1 ] && [ "$rc" = 75 ] && [ "$elapsed" -le 10 ]' ""
    check "heavy piwait $label: heavy queue full on stderr" 'grep -q "heavy queue full" "$log"' ""
    check "heavy piwait $label: fake heavy never ran" '[ ! -e "$C/heavy.ran" ]' ""
    echo "     piwait $label: rc=$rc elapsed=${elapsed}s waited_ok=$waited_ok logtail=$(tail -1 "$log" 2>/dev/null)"
  done
  check "heavy piwait unset: shim really saw no PIWAIT" '[ "$(cat $C/piwait-unset.seen 2>/dev/null)" = unset ]' ""
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
}

t_heavy_timing_dead_pid_slot_reclaimed() {
  # r6-6 cycle 1 characterization (passes on shipped code): a slot h1 whose
  # owner pid is dead (ESRCH) is reclaimed by reap()/pid_gone at once, not
  # after PISLOTGRACE and not after PIHEAVYWAIT. Killed by
  # r6-6-pid-gone-never.patch (pid_gone always returns 1).
  local shim="$HERE/piheavy.sh" bg rc start elapsed
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"; rm -f "$C/heavy.ran"
  _dead_pid_fast
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$DEADPID" > "${PIHEAVYDIR:?}/h1/pid"
  start=$(python3 -I -B -c 'import time; print(time.time())')
  PIHEAVY=1 PIHEAVYWAIT=3 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$C/heavy.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(python3 -I -B -c 'import sys,time; print("%.2f" % (time.time()-float(sys.argv[1])))' "$start")
  echo "     dead-pid reclaim: rc=$rc elapsed=${elapsed}s deadpid=$DEADPID ran=$( [ -e "$C/heavy.ran" ] && echo yes || echo no) h1=$( [ -d "${PIHEAVYDIR:?}/h1" ] && echo yes || echo no)"
  check "dead-pid reclaim: rc 0 in under 2s" '[ "$rc" = 0 ] && awk -v e="$elapsed" "BEGIN{exit !(e<2)}"' ""
  check "dead-pid reclaim: fake ran" '[ -e "$C/heavy.ran" ]' ""
  check "dead-pid reclaim: h1 gone afterwards" '[ ! -d "$PIHEAVYDIR/h1" ]' ""
}

t_heavy_timing_noargs_dash_unusable_exec() {
  # r6-6 cycle 2 (emxa/F-P1-1, S4): piheavy.sh with no args, or a dash-first
  # first arg, must print a usage line on stderr and exit 2 at once, creating
  # no slot. A failed exec of a missing command must exit non-zero at once
  # with no slot taken (never fall through to the slot loop).
  local shim="$HERE/piheavy.sh" holder bg rc start elapsed out
  sleep 60 &
  holder=$!
  bg_record "$holder"
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
  # no args (run in background so a fall-through is bounded by _wait_bg cleanup)
  start=$(python3 -I -B -c 'import time; print(time.time())')
  PIHEAVY=1 PIHEAVYWAIT=3 "$shim" >"$C/noargs.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  out=0; if _wait_bg "$bg" 50; then out=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(python3 -I -B -c 'import sys,time; print("%.2f" % (time.time()-float(sys.argv[1])))' "$start")
  echo "     noargs: rc=$rc elapsed=${elapsed}s log=$(cat "$C/noargs.log" 2>/dev/null | head -2 | tr '\n' '|') h1pid=$(cat "${PIHEAVYDIR:?}/h1/pid" 2>/dev/null)"
  check "noargs: exit 2 in under 1s" '[ "$out" = 1 ] && [ "$rc" = 2 ] && awk -v e="$elapsed" "BEGIN{exit !(e<1)}"' ""
  check "noargs: usage line on stderr" 'grep -q "usage: piheavy.sh" "$C/noargs.log"' ""
  check "noargs: no slot dir created beyond held h1" '[ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h" )" = 1 ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = "$holder" ]' ""
  # dash-first first arg
  start=$(python3 -I -B -c 'import time; print(time.time())')
  PIHEAVY=1 PIHEAVYWAIT=3 "$shim" --help >"$C/dash.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  out=0; if _wait_bg "$bg" 50; then out=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(python3 -I -B -c 'import sys,time; print("%.2f" % (time.time()-float(sys.argv[1])))' "$start")
  echo "     dash --help: rc=$rc elapsed=${elapsed}s log=$(cat "$C/dash.log" 2>/dev/null | head -2 | tr '\n' '|')"
  check "dash-first: exit 2 in under 1s" '[ "$out" = 1 ] && [ "$rc" = 2 ] && awk -v e="$elapsed" "BEGIN{exit !(e<1)}"' ""
  check "dash-first: usage line on stderr" 'grep -q "usage: piheavy.sh" "$C/dash.log"' ""
  check "dash-first: no slot dir created beyond held h1" '[ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h" )" = 1 ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = "$holder" ]' ""
  # failed exec of a missing command: light command (non-heavy) with PIHEAVY=1
  # still execs at once; a bogus argv0 must fail non-zero at once, no slot.
  # Use a heavy-named missing command so the portability row also proves a
  # failed exec after slot acquisition frees only the shim's own slot; here
  # the non-heavy exec path is exercised via an unknown binary name.
  start=$(python3 -I -B -c 'import time; print(time.time())')
  PIHEAVY=1 PIHEAVYWAIT=3 "$shim" "$C/no-such-cmd-r6-6" >"$C/missing.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  out=0; if _wait_bg "$bg" 50; then out=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(python3 -I -B -c 'import sys,time; print("%.2f" % (time.time()-float(sys.argv[1])))' "$start")
  echo "     missing exec: rc=$rc elapsed=${elapsed}s log=$(cat "$C/missing.log" 2>/dev/null | head -2 | tr '\n' '|')"
  check "missing exec: exits non-zero at once" '[ "$out" = 1 ] && [ "$rc" != 0 ] && [ "$rc" != 75 ] && awk -v e="$elapsed" "BEGIN{exit !(e<2)}"' ""
  check "missing exec: no slot taken (h1 still holder only)" '[ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h" )" = 1 ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = "$holder" ]' ""
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  rm -rf "${PIHEAVYDIR:?}/h1"
}

t_heavy_timing_term_during_slot_wait_prompt() {
  # r6-6 cycle 3 (em0a/F-P1-1, S4): TERM during the slot-wait sleep must be
  # handled at once (the wait is `sleep & wait`), rc 143 within 2 s of TERM,
  # no leftover sleep from the shim, and no slot dir left.
  local shim="$HERE/piheavy.sh" holder bg rc start term_at elapsed sleep_gone
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"; rm -f "$C/heavy.ran"
  sleep 60 &
  holder=$!
  bg_record "$holder"
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
  PIHEAVY=1 PIWAIT=6 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$C/heavy.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  sleep 1
  # record the shim's current children (its wait sleep) while it runs; only
  # pids parented to this shim's recorded pid are recorded, never by pattern
  for _sp in $(/usr/bin/pgrep -P "$bg" 2>/dev/null); do case $_sp in ''|*[!0-9]*) continue;; esac; bg_record "$_sp"; echo "     shim child recorded: $_sp"; done
  term_at=$(python3 -I -B -c 'import time; print(time.time())')
  kill -TERM "$bg" 2>/dev/null
  out=0; if _wait_bg "$bg" 75; then out=1; wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(python3 -I -B -c 'import sys,time; print("%.2f" % (time.time()-float(sys.argv[1])))' "$term_at")
  # leftover-sleep probe: descendants of the (now dead) shim recorded by the
  # harness cleanup list; here check via shim pgid children recorded while it
  # ran. We recorded bg only; poll its former children through pgrep -P "$bg"
  # is empty once bg died, so instead check that no `sleep 6` child remains
  # parented to a live piheavy pid in this case dir: list piheavy pids whose
  # argv names this shim path is too broad, so use the recorded sleep child:
  # capture children before TERM would be racy; the strong, recorded check is
  # that any pid recorded in $C/pids other than bg/holder is gone (cleanup
  # records shim children only if the case records them). We therefore also
  # scan pids recorded in $C/pids for a still-live recorded pid.
  sleep_gone=1
  _left=""
  while read -r _p; do case $_p in ''|*[!0-9]*) continue;; esac; [ "$_p" = "$bg" ] && continue; [ "$_p" = "$holder" ] && continue; kill -0 "$_p" 2>/dev/null && _left="$_left $_p"; done < "$C/pids"
  [ -n "$_left" ] && sleep_gone=0
  echo "     term during wait: rc=$rc elapsed_after_term=${elapsed}s out=$out left=${_left:-none} h1=$( [ -d "${PIHEAVYDIR:?}/h1" ] && echo yes || echo no) ran=$( [ -e "$C/heavy.ran" ] && echo yes || echo no)"
  check "term during wait: rc 143 within 2s of TERM" '[ "$out" = 1 ] && [ "$rc" = 143 ] && awk -v e="$elapsed" "BEGIN{exit !(e<2)}"' ""
  check "term during wait: fake heavy never ran" '[ ! -e "$C/heavy.ran" ]' ""
  check "term during wait: no other recorded pid left (no leftover sleep)" '[ "$sleep_gone" = 1 ]' ""
  check "term during wait: held h1 kept, no shim slot left" '[ -d "$PIHEAVYDIR/h1" ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = "$holder" ] && [ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h" )" = 1 ]' ""
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  rm -rf "${PIHEAVYDIR:?}/h1"
}

t_heavy_timing_default_limit_clamp() {
  # r6-6 cycle 4 characterization (passes on shipped code): with PIHEAVY
  # unset the default limit is clamp(floor(PINCPU/4),1,3). PINCPU=40 gives
  # 3 slots (4th waits); PINCPU=4 gives 1 slot. Killed by
  # r6-6-heavy-default-4.patch (clamp max 4 instead of 3).
  local shim="$HERE/piheavy.sh" bg1 bg2 bg3 bg4 rc1 rc2 rc3 rc4 i nslots waited4
  cat > "$C/fakeblock" <<EOSH1
#!/bin/bash
echo \$\$ >> "$C/block.pids"
_n=0; while [ ! -e "$C/release" ] && [ \$_n -lt 150 ]; do sleep 0.2; _n=\$(( _n+1 )); done
exit 0
EOSH1
  chmod +x "$C/fakeblock"
  rm -f "$C/release" "$C/block.pids" "$C/heavy.ran"
  # PINCPU=40 row: exactly 3 hold slots, 4th waits
  env -u PIHEAVY PINCPU=40 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/big1.log" 2>&1 &
  bg1=$!; bg_record "$bg1"
  env -u PIHEAVY PINCPU=40 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/big2.log" 2>&1 &
  bg2=$!; bg_record "$bg2"
  env -u PIHEAVY PINCPU=40 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/big3.log" 2>&1 &
  bg3=$!; bg_record "$bg3"
  env -u PIHEAVY PINCPU=40 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/big4.log" 2>&1 &
  bg4=$!; bg_record "$bg4"
  nslots=0; waited4=0; i=0
  while [ $i -lt 50 ]; do
    nslots=$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c '^h[0-9]' || true)
    waited4=0
    # 4th waits: only 3 block pids started while bg4 still runs and 3 slots held
    if [ -f "$C/block.pids" ]; then npids=$(wc -l < "$C/block.pids" | tr -d ' '); else npids=0; fi
    if [ "$nslots" = 3 ] && [ "$npids" = 3 ] && kill -0 "$bg4" 2>/dev/null; then waited4=1; break; fi
    if [ "$npids" -ge 4 ]; then break; fi
    sleep 0.2; i=$((i+1))
  done
  echo "     default40: slots=$nslots pids=$(cat "$C/block.pids" 2>/dev/null | tr '\n' ',' ) waited4=$waited4 i=$i"
  if [ -f "$C/block.pids" ]; then while read -r _bp; do case $_bp in ''|*[!0-9]*) continue;; esac; bg_record "$_bp"; done < "$C/block.pids"; fi
  check "default PINCPU=40: exactly 3 hold slots and 4th waits" '[ "$nslots" = 3 ] && [ "$waited4" = 1 ]' ""
  : > "$C/release"
  rc1=98; rc2=98; rc3=98; rc4=98
  if _wait_bg "$bg1" 100; then wait "$bg1" 2>/dev/null; rc1=$?; else kill -TERM "$bg1" 2>/dev/null; _wait_bg "$bg1" 25 || kill -KILL "$bg1" 2>/dev/null; wait "$bg1" 2>/dev/null; rc1=$?; fi
  if _wait_bg "$bg2" 100; then wait "$bg2" 2>/dev/null; rc2=$?; else kill -TERM "$bg2" 2>/dev/null; _wait_bg "$bg2" 25 || kill -KILL "$bg2" 2>/dev/null; wait "$bg2" 2>/dev/null; rc2=$?; fi
  if _wait_bg "$bg3" 100; then wait "$bg3" 2>/dev/null; rc3=$?; else kill -TERM "$bg3" 2>/dev/null; _wait_bg "$bg3" 25 || kill -KILL "$bg3" 2>/dev/null; wait "$bg3" 2>/dev/null; rc3=$?; fi
  if _wait_bg "$bg4" 100; then wait "$bg4" 2>/dev/null; rc4=$?; else kill -TERM "$bg4" 2>/dev/null; _wait_bg "$bg4" 25 || kill -KILL "$bg4" 2>/dev/null; wait "$bg4" 2>/dev/null; rc4=$?; fi
  echo "     default40 release: rc1=$rc1 rc2=$rc2 rc3=$rc3 rc4=$rc4 pids=$( [ -f "$C/block.pids" ] && wc -l < "$C/block.pids" | tr -d " " || echo 0)"
  check "default PINCPU=40: all four exit 0 after release" '[ "$rc1" = 0 ] && [ "$rc2" = 0 ] && [ "$rc3" = 0 ] && [ "$rc4" = 0 ]' ""
  check "default PINCPU=40: no slot dir left" '[ -z "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h[0-9]" || true)" ] || [ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h[0-9]")" = 0 ]' ""
  # PINCPU=4 row: 1 slot
  rm -f "$C/release" "$C/block.pids"
  env -u PIHEAVY PINCPU=4 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/small1.log" 2>&1 &
  bg1=$!; bg_record "$bg1"
  env -u PIHEAVY PINCPU=4 PIHEAVYWAIT=30 PIHEAVYREAL="$C/fakeblock" "$shim" python3 -m unittest >"$C/small2.log" 2>&1 &
  bg2=$!; bg_record "$bg2"
  nslots=0; waited4=0; i=0
  while [ $i -lt 50 ]; do
    nslots=$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c '^h[0-9]' || true)
    if [ -f "$C/block.pids" ]; then npids=$(wc -l < "$C/block.pids" | tr -d ' '); else npids=0; fi
    if [ "$nslots" = 1 ] && [ "$npids" = 1 ] && kill -0 "$bg2" 2>/dev/null; then waited4=1; break; fi
    if [ "$npids" -ge 2 ]; then break; fi
    sleep 0.2; i=$((i+1))
  done
  echo "     default4: slots=$nslots waited2=$waited4 i=$i pids=$(cat "$C/block.pids" 2>/dev/null | tr '\n' ',')"
  check "default PINCPU=4: exactly 1 slot holds, second waits" '[ "$nslots" = 1 ] && [ "$waited4" = 1 ]' ""
  : > "$C/release"
  if _wait_bg "$bg1" 100; then wait "$bg1" 2>/dev/null; rc1=$?; else kill -TERM "$bg1" 2>/dev/null; _wait_bg "$bg1" 25 || kill -KILL "$bg1" 2>/dev/null; wait "$bg1" 2>/dev/null; rc1=$?; fi
  if _wait_bg "$bg2" 100; then wait "$bg2" 2>/dev/null; rc2=$?; else kill -TERM "$bg2" 2>/dev/null; _wait_bg "$bg2" 25 || kill -KILL "$bg2" 2>/dev/null; wait "$bg2" 2>/dev/null; rc2=$?; fi
  echo "     default4 release: rc1=$rc1 rc2=$rc2"
  check "default PINCPU=4: both exit 0 after release" '[ "$rc1" = 0 ] && [ "$rc2" = 0 ]' ""
}

t_heavy_timing_heavywait_bad_value_waits() {
  # r6-6 cycle 5 characterization (passes on shipped code): PIHEAVYWAIT=abc
  # falls back to 600, so the shim is still waiting after 3 s; TERM then
  # exits 143 and frees nothing it did not take. Killed by
  # r6-6-heavywait-bad-zero.patch (non-numeric -> 0, exits 75 at once).
  local shim="$HERE/piheavy.sh" holder bg rc i still
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"; rm -f "$C/heavy.ran"
  sleep 60 &
  holder=$!
  bg_record "$holder"
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
  PIHEAVY=1 PIHEAVYWAIT=abc PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$C/heavy.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  still=1; i=0
  while [ $i -lt 15 ]; do if ! kill -0 "$bg" 2>/dev/null; then still=0; break; fi; sleep 0.2; i=$((i+1)); done
  echo "     heavywait abc: still_waiting_after_3s=$still h1pid=$(cat "${PIHEAVYDIR:?}/h1/pid" 2>/dev/null)"
  check "heavywait abc: still waiting after 3s" '[ "$still" = 1 ] && [ ! -e "$C/heavy.ran" ]' ""
  kill -TERM "$bg" 2>/dev/null
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  echo "     heavywait abc after TERM: rc=$rc h1pid=$(cat "${PIHEAVYDIR:?}/h1/pid" 2>/dev/null) ran=$( [ -e "$C/heavy.ran" ] && echo yes || echo no)"
  check "heavywait abc: TERM exits 143" '[ "$rc" = 143 ]' ""
  check "heavywait abc: held h1 kept, nothing freed that shim did not take" '[ -d "$PIHEAVYDIR/h1" ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = "$holder" ] && [ "$(ls "$PIHEAVYDIR" 2>/dev/null | grep -c "^h" )" = 1 ]' ""
  check "heavywait abc: fake heavy never ran" '[ ! -e "$C/heavy.ran" ]' ""
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  rm -rf "${PIHEAVYDIR:?}/h1"
}

t_heavy_timing_two_shim_dirs_find_real_tool() {
  local shim="$HERE/piheavy.sh" bg rc out elapsed waited_ok
  mkdir -p "$C/a/shim" "$C/b/shim"
  cp "${shim:?}" "$C/a/piheavy.sh"; cp "${shim:?}" "$C/b/piheavy.sh"; chmod +x "$C/a/piheavy.sh" "$C/b/piheavy.sh"
  ln -s ../piheavy.sh "$C/a/shim/python3"; ln -s ../piheavy.sh "$C/b/shim/python3"
  PATH="$C/a/shim:$C/b/shim:$PATH" python3 -c 'print(42)' >"$C/two.out" 2>"$C/two.err" &
  bg=$!
  bg_record "$bg"
  waited_ok=0; local _st; _st=$(date +%s)
  if _wait_bg "$bg" 50; then waited_ok=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(( $(date +%s) - _st ))
  out=$(cat "$C/two.out" 2>/dev/null)
  check "two shims (relative link): prints 42 exits 0 within 10s" '[ "$waited_ok" = 1 ] && [ "$rc" = 0 ] && [ "$elapsed" -le 10 ] && [ "$out" = 42 ]' ""
  echo "     two-shim rel: rc=$rc elapsed=${elapsed}s out=$out err=$(cat $C/two.err 2>/dev/null | head -1)"
  # absolute-link variant: a2 links point at b's real file absolutely; b still relative
  mkdir -p "$C/a2/shim" "$C/b2/shim"
  cp "${shim:?}" "$C/b2/piheavy.sh"; chmod +x "$C/b2/piheavy.sh"
  ln -s "$C/b2/piheavy.sh" "$C/a2/shim/python3"; ln -s ../piheavy.sh "$C/b2/shim/python3"
  PATH="$C/a2/shim:$C/b2/shim:$PATH" python3 -c 'print(42)' >"$C/two2.out" 2>"$C/two2.err" &
  bg=$!
  bg_record "$bg"
  waited_ok=0; _st=$(date +%s)
  if _wait_bg "$bg" 50; then waited_ok=1; wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  elapsed=$(( $(date +%s) - _st ))
  out=$(cat "$C/two2.out" 2>/dev/null)
  check "two shims (absolute link): prints 42 exits 0 within 10s" '[ "$waited_ok" = 1 ] && [ "$rc" = 0 ] && [ "$elapsed" -le 10 ] && [ "$out" = 42 ]' ""
  echo "     two-shim abs: rc=$rc elapsed=${elapsed}s out=$out err=$(cat $C/two2.err 2>/dev/null | head -1)"
}

t_heavy_timing_signal_spawn_gap_stops_child() {
  local shim="$HERE/piheavy.sh" sig num want bg rc i seen sigfile childpid gone slotgone elapsed
  set -m
  for sig in TERM INT HUP; do
    num=$(kill -l $sig); want=$((128+num))
    rm -rf "${PIHEAVYDIR:?}/h1" "${C:?}/child.pid" "${C:?}/child.sig" "${C:?}/gap.once-$sig"
    cat > "$C/fakeheavy-$sig" <<EOSH3
#!/bin/bash
trap 'printf %s "$sig" > "$C/child.sig"; exit 0' TERM
trap 'printf %s "$sig" > "$C/child.sig"; exit 0' INT
trap 'printf %s "$sig" > "$C/child.sig"; exit 0' HUP
echo \$\$ > "$C/child.pid"
_i=0; while [ \$_i -lt 150 ]; do sleep 0.2; _i=\$(( _i+1 )); done
EOSH3
    cat > "$C/pysig-$sig.py" <<EOSH5
import os, signal, sys, time
def _h(signum, frame):
    open("$C/child.sig", "w").write("$sig")
    sys.exit(0)
signal.signal(signal.SIGTERM, _h); signal.signal(signal.SIGINT, _h); signal.signal(signal.SIGHUP, _h)
open("$C/child.pid", "w").write(str(os.getpid()))
time.sleep(30)
EOSH5
    chmod +x "$C/fakeheavy-$sig"
    for _sfx in "" "-p"; do
    cat > "$C/gap$_sfx-$sig.hook" <<EOSH4
_gap_sig() {
  case "\$0" in */piheavy.sh) :;; *) return;; esac
  case "\$BASH_COMMAND" in 'CHILD=\$!'*) :;; *) return;; esac
  mkdir "$C/gap.once$_sfx-$sig" 2>/dev/null || return
  _n=0; while [ ! -e "$C/child.pid" ] && [ \$_n -lt 25 ]; do sleep 0.2; _n=\$(( _n+1 )); done
  kill -$sig \$\$
}
trap '_gap_sig' DEBUG
EOSH4
    done
    BASH_ENV="$C/gap-$sig.hook" PIHEAVY=1 PIHEAVYWAIT=3 PIHEAVYREAL="$C/fakeheavy-$sig" "$shim" python3 -m unittest >"$C/gap-$sig.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    if _wait_bg "$bg" 75; then wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
    childpid=$(cat "$C/child.pid" 2>/dev/null)
    bg_record "$childpid"
    seen=0; [ -d "$C/gap.once-$sig" ] && seen=1
    sigfile=$(cat "$C/child.sig" 2>/dev/null)
    # bash child inherits SIGINT as ignored when the shim spawns it without job control (proven probe): its INT trap never fires and it is KILLed after the bounded wait. Accept gone+slot-freed for INT bash; python child must record INT.
    rm -f "$C/child.sig" "$C/child.pid"
    printf '#!/bin/bash\nexec python3 "%s/pysig-%s.py" "$@"\n' "$C" "$sig" > "$C/fakeheavy-py-$sig"; chmod +x "$C/fakeheavy-py-$sig"
    BASH_ENV="$C/gap-p-$sig.hook" PIHEAVY=1 PIHEAVYWAIT=3 PIHEAVYREAL="$C/fakeheavy-py-$sig" "$shim" python3 -m unittest >"$C/gapp-$sig.log" 2>&1 &
    bgp=$!
    bg_record "$bgp"
    if _wait_bg "$bgp" 75; then wait "$bgp" 2>/dev/null; rcp=$?; else kill -TERM "$bgp" 2>/dev/null; _wait_bg "$bgp" 25 || kill -KILL "$bgp" 2>/dev/null; wait "$bgp" 2>/dev/null; rcp=$?; fi
    pypid=$(cat "$C/child.pid" 2>/dev/null); bg_record "$pypid"
    pysig=$(cat "$C/child.sig" 2>/dev/null)
    pygone=0; [ -z "$pypid" ] || ! kill -0 "$pypid" 2>/dev/null && pygone=1
    if [ -n "$pypid" ] && kill -0 "$pypid" 2>/dev/null; then kill -KILL "$pypid" 2>/dev/null; wait "$pypid" 2>/dev/null; :; fi
    rm -rf "${PIHEAVYDIR:?}/h1"
    sigfile=$(cat "$C/child.sig" 2>/dev/null)
    gone=0; i=0
    while [ $i -lt 25 ]; do if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi; sleep 0.2; i=$((i+1)); done
    slotgone=0; [ ! -d "${PIHEAVYDIR:?}/h1" ] && slotgone=1
    check "spawn-gap $sig: hook fired" '[ "$seen" = 1 ]' ""
    check "spawn-gap $sig: shim exit 128+sig" '[ "$rc" = "$want" ]' ""
    check "spawn-gap $sig: child recorded signal" '[ "$sigfile" = "$sig" ]' ""
    check "spawn-gap $sig: child gone within 5s" '[ "$gone" = 1 ] && [ "$pygone" = 1 ]' ""
    check "spawn-gap $sig: python child recorded signal and shim exit" '[ "$pysig" = "$sig" ] && [ "$rcp" = "$want" ] && [ -d "$C/gap.once-p-$sig" ]' ""
    check "spawn-gap $sig: slot h1 gone" '[ "$slotgone" = 1 ]' ""
    echo "     gap $sig: rc=$rc want=$want seen=$seen sigfile=$sigfile childpid=$childpid gone=$gone slotgone=$slotgone"
    if [ -n "$childpid" ] && kill -0 "$childpid" 2>/dev/null; then kill -KILL "$childpid" 2>/dev/null; wait "$childpid" 2>/dev/null; :; fi
    rm -f "$C/child.pid" "$C/child.sig"
    rm -rf "${PIHEAVYDIR:?}/h1"
  done
  set +m
}

t_doc_heavy_piwait_at_least_one() {
  local readme=$HERE/README.md
  check "doc heavy piwait: README shim polls every PIWAIT at least 1" 'grep -qiE "shim polls every.*PIWAIT.*at least 1" "$readme"' ""
}

t_doc_pislotgrace() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh row usage_txt
  row=$(grep "PISLOTGRACE" "$readme" 2>/dev/null | head -1)
  usage_txt=$(sed -n '4,6p' "$pirun" 2>/dev/null)
  check "doc pislotgrace: README names PISLOTGRACE with default 5" '[ -n "$row" ] && printf "%s" "$row" | grep -q "PISLOTGRACE" && printf "%s" "$row" | grep -q "default 5"' ""
  check "doc pislotgrace: README no-pid slot reclaimed only once older than PISLOTGRACE" 'printf "%s" "$row" | grep -qi "no pid" && printf "%s" "$row" | grep -q "older than" && printf "%s" "$row" | grep -q "PISLOTGRACE"' ""
  check "doc pislotgrace: pirun.sh usage text names PISLOTGRACE" 'printf "%s" "$usage_txt" | grep -q "PISLOTGRACE"' ""
  return 0
}


t_slot_timing_reap_honours_guard() {
  local bg rc i kept ppid child slot
  # (1) slots_count site
  _dead_pid
  mkdir -p "$PISLOTS/s1"; printf '%s\n' "$DEADPID" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  _backdate "$PISLOTS/s1/pid" 60; _backdate "$PISLOTS/s1" 60
  mkdir -p "$PISLOTS/.reap.s1"
  rm -f "$FAKELOG"
  PIHARDCAP=1 runp --timeout 30 --prompt finish >"$C/run1.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  kept=1; i=0
  while [ $i -lt 15 ]; do if [ ! -d "$PISLOTS/s1" ] || [ -e "$FAKELOG" ] || ! kill -0 "$bg" 2>/dev/null; then kept=0; break; fi; sleep 0.2; i=$((i+1)); done
  check "guard (1) slots: s1 kept and pi not started while guard held" '[ "$kept" = 1 ] && [ -d "$PISLOTS/s1" ] && [ ! -e "$FAKELOG" ]' "$C/out"
  rmdir "$PISLOTS/.reap.s1" 2>/dev/null || rm -rf "$PISLOTS/.reap.s1"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/out" "$bg"; rc=$?; fi
  check "guard (1) slots: completes exit 0 after guard removed" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  # (2) lk() site: $PISTATE/cpu.lock pre-made dead pid backdated + fresh guard
  _dead_pid
  mkdir -p "$PISTATE/cpu.lock"; printf '%s\n' "$DEADPID" > "$PISTATE/cpu.lock/pid"
  _backdate "$PISTATE/cpu.lock/pid" 60; _backdate "$PISTATE/cpu.lock" 60
  mkdir -p "$PISTATE/.reap.cpu.lock"
  rm -f "$FAKELOG"
  runp --timeout 30 --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  kept=1; i=0
  while [ $i -lt 15 ]; do if [ ! -d "$PISTATE/cpu.lock" ] || [ -e "$FAKELOG" ] || ! kill -0 "$bg" 2>/dev/null; then kept=0; break; fi; sleep 0.2; i=$((i+1)); done
  check "guard (2) lk: cpu.lock kept and pi not started while guard held" '[ "$kept" = 1 ] && [ -d "$PISTATE/cpu.lock" ] && [ ! -e "$FAKELOG" ]' "$C/o2"
  # the run may be stuck on cpu.lock; removing guard lets next lk pass reap it (50 tries ~5s, poll pid file change or exit)
  rmdir "$PISTATE/.reap.cpu.lock" 2>/dev/null || rm -rf "$PISTATE/.reap.cpu.lock"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/o2" "$bg"; rc=$?; fi
  check "guard (2) lk: completes exit 0 after guard removed" '[ "$rc" = 0 ] && [ "$(cat $C/o2.exit 2>/dev/null)" = 0 ]' "$C/o2"
  # (3) watcher site
  runp --timeout 30 --out "$C/o3" --prompt slow >"$C/run3.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  # need set -m? background child pid from .stop; poll field child and slot
  child=; slot=; ppid=
  i=0
  while [ $i -lt 100 ]; do child=$(field "$C/o3" child); slot=$(field "$C/o3" slot); ppid=$(field "$C/o3" pid); [ -n "$child" ] && [ -n "$slot" ] && [ -n "$ppid" ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  bg_record "$child"
  check "guard (3) watcher: child, slot, pirun pid seen" '[ -n "$child" ] && [ -n "$slot" ] && [ -n "$ppid" ]' "$C/o3"
  slotname=$(basename "$slot")
  local guard tp held exitseen
  guard="$(dirname "$slot")/.reap.$slotname"
  mkdir -p "$guard"
  ( while :; do touch "$guard"; sleep 0.5; done ) &
  tp=$!
  bg_record "$tp"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  _wait_bg "$bg" 25; wait "$bg" 2>/dev/null
  held=1; exitseen=0; i=0
  while [ $i -lt 15 ]; do if [ ! -d "$slot" ] || [ -e "$C/o3.exit" ]; then held=0; fi; [ -e "$C/o3.exit" ] && exitseen=1; sleep 0.2; i=$((i+1)); done
  check "guard (3) watcher: slot dir still exists and .exit not yet written while guard held" '[ "$held" = 1 ] && [ "$exitseen" = 0 ] && [ -d "$slot" ] && [ ! -e "$C/o3.exit" ]' "$C/o3"
  kill "$tp" 2>/dev/null; wait "$tp" 2>/dev/null
  rmdir "$guard" 2>/dev/null || rm -rf "$guard"
  _wait_exit "$C/o3.exit" 100
  check "guard (3) watcher: .exit 137" '[ "$(cat $C/o3.exit 2>/dev/null)" = 137 ]' "$C/o3"
  check "guard (3) watcher: slot dir is gone after guard removed" '[ ! -d "$slot" ]' "$C/o3"
  check "guard (3) watcher: no reap guard left" '[ ! -e "$guard" ]' "$C/o3"
}

t_doc_reap_guard() {
  local readme=$HERE/README.md row
  row=$(grep -i "reap" "$readme" 2>/dev/null | head -3)
  check "doc reap guard: README names .reap.<name> guard dir next to removed dir" 'printf "%s" "$row" | grep -q ".reap"' ""
  check "doc reap guard: README says reclaim re-checks owner under guard" 'grep -qi "re-check" "$readme" && grep -qi "guard" "$readme"' ""
  return 0
}


t_slot_timing_stale_guard_cleared() {
  # r5r cycle B: decide inside a short outcome window and print the checks
  # before any long cleanup wait, so under the mutant this FAILs well within
  # the gate's 60 s alarm even on a loaded host (the old _wait_bg 100 +
  # _stop_bg tail before the first check() could stretch past 60 s). Same
  # assertions: exit 0, no .reap.* left, no s* left.
  local bg rc cleared i
  # Guard backdated 20 s (not 60): reap() only clears a guard older than
  # PISLOTGRACE (5 s default), so 20 s is stale at the first read on every
  # path. Backdating 60 s raced reap's first-read decide against the slot
  # pid's own age under load (r5r B): when the slot read as young, reap
  # returned before the guard, and the expired guard then fed unbounded
  # lk()/slot_take polling that could pass the gate alarm with no FAIL line.
  _dead_pid_fast
  mkdir -p "$PISLOTS/s1"; printf '%s\n' "$DEADPID" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  _backdate "$PISLOTS/s1/pid" 60; _backdate "$PISLOTS/s1" 60
  mkdir -p "$PISLOTS/.reap.s1"; _backdate "$PISLOTS/.reap.s1" 20
  rm -f "$FAKELOG"
  # </dev/null keeps the case subshell's capture pipe from being held by
  # the background pirun/watcher if the gate alarm kills this shell first
  # (r5r B: main() reads the subshell through a pipe; a surviving bg job
  # inheriting it stalls the read for its full lifetime). Same redirect
  # shape as every other runp & spawn in this file.
  # 25 polls x 0.2 s ~ 5 s: HEAD clears the stale guard within a couple of
  # PIWAIT=1 slot_take iterations; the mutant never clears it, so the FAILs
  # below print well inside the gate alarm even if polls stretch under load.
  PIHARDCAP=1 runp --prompt finish >"$C/run.log" 2>&1 </dev/null &
  bg=$!
  bg_record "$bg"
  cleared=0; i=0
  while [ $i -lt 25 ]; do
    if [ ! -e "$PISLOTS/.reap.s1" ] && [ ! -d "$PISLOTS/s1" ]; then cleared=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  check "stale guard: stale guard and slot cleared promptly" '[ "$cleared" = 1 ]' "$C/out"
  check "stale guard: no .reap.* left in slots" '[ -z "$(ls -d $PISLOTS/.reap.* 2>/dev/null)" ]' "$C/out"
  if [ "$cleared" = 1 ]; then
    if ! _wait_bg "$bg" 50; then _stop_bg "$C/out" "$bg"; fi
    wait "$bg" 2>/dev/null; rc=$?
  else
    _stop_bg "$C/out" "$bg"; rc=$?
  fi
  check "stale guard: exit 0 within 20s" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "stale guard: no s* left" '_no_slots "$PISLOTS"' "$C/out"
}


t_slot_timing_reap_rechecks_owner() {
  local real bg rc i sleeper kept
  real=$(command -v cat)
  mkdir -p "$C/shim"
  cat > "$C/shim/cat" <<EOSC4
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    */slots/s1/pid)
      if [ ! -e "$C/catgate.done" ]; then
        "\$_real" "\$@"
        : > "$C/catgate.done"
        _n=0
        while [ ! -e "$C/catgate.go" ] && [ \$_n -lt 25 ]; do sleep 0.2; _n=\$((_n+1)); done
        exit 0
      fi
      ;;
  esac
done
exec "\$_real" "\$@"
EOSC4
  chmod +x "$C/shim/cat"
  _dead_pid_fast
  mkdir -p "$PISLOTS/s1"; printf '%s\n' "$DEADPID" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  _backdate "$PISLOTS/s1/pid" 60; _backdate "$PISLOTS/s1" 60
  rm -f "$FAKELOG" "$C/catgate.done" "$C/catgate.go"
  PATH="$C/shim:$PATH" PIHARDCAP=1 runp --timeout 30 --prompt finish >"$C/run.log" 2>&1 </dev/null &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 50 ] && [ ! -e "$C/catgate.done" ]; do sleep 0.2; i=$((i+1)); done
  check "recheck: cat gate hit (first pid read)" '[ -e "$C/catgate.done" ]' "$C/out"
  sleep 600 & sleeper=$!; bg_record "$sleeper"
  rm -rf "$PISLOTS/s1"; mkdir "$PISLOTS/s1"; printf '%s\n' "$sleeper" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  : > "$C/catgate.go"
  # r5r cycle B: the kept/removal decision is due within a couple of
  # slot_take iterations (PIWAIT=1); poll briefly, print the check, and only
  # then do cleanup waits, so the mutant FAIL prints well within 60 s.
  kept=1; i=0
  while [ $i -lt 25 ]; do if [ "$(cat $PISLOTS/s1/pid 2>/dev/null)" != "$sleeper" ] || [ -e "$FAKELOG" ]; then kept=0; break; fi; sleep 0.2; i=$((i+1)); done
  check "recheck: re-made s1 kept (sleeper pid) and pi not started after 3s" '[ "$kept" = 1 ] && [ "$(cat $PISLOTS/s1/pid 2>/dev/null)" = "$sleeper" ] && [ ! -e "$FAKELOG" ]' "$C/out"
  kill "$sleeper" 2>/dev/null; wait "$sleeper" 2>/dev/null
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/out" "$bg"; rc=$?; fi
  check "recheck: completes exit 0 after sleeper killed" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
}


t_slot_timing_eperm_owner_is_alive() {
  local bg rc i kept shim="$HERE/piheavy.sh" hrc
  if kill -0 1 2>/dev/null; then
    check "eperm owner: skip (kill -0 1 succeeds, root)" 'true' ""
    return 0
  fi
  mkdir -p "$PISLOTS/s1"; printf '1\n' > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  _backdate "$PISLOTS/s1/pid" 60; _backdate "$PISLOTS/s1" 60
  rm -f "$FAKELOG"
  PIHARDCAP=1 runp --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  kept=1; i=0
  while [ $i -lt 15 ]; do if [ ! -d "$PISLOTS/s1" ] || [ "$(cat $PISLOTS/s1/pid 2>/dev/null)" != 1 ] || [ -e "$FAKELOG" ]; then kept=0; break; fi; sleep 0.2; i=$((i+1)); done
  check "eperm owner: s1 kept with pid 1 and pi not started after 3s" '[ "$kept" = 1 ] && [ -d "$PISLOTS/s1" ] && [ "$(cat $PISLOTS/s1/pid)" = 1 ] && [ ! -e "$FAKELOG" ]' "$C/out"
  rm -rf "$PISLOTS/s1"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/out" "$bg"; rc=$?; fi
  check "eperm owner: completes exit 0 after s1 removed" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  # piheavy same check
  cat > "$C/fakeheavy" <<EOSE5
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSE5
  chmod +x "$C/fakeheavy"; rm -f "$C/heavy.ran"
  mkdir -p "$PIHEAVYDIR/h1"; printf '1\n' > "$PIHEAVYDIR/h1/pid"; _backdate "$PIHEAVYDIR/h1/pid" 60; _backdate "$PIHEAVYDIR/h1" 60
  PIHEAVY=1 PIHEAVYWAIT=3 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$C/heavy.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; hrc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25; wait "$bg" 2>/dev/null; hrc=$?; fi
  check "eperm owner heavy: exit 75 and slot kept, command not run" '[ "$hrc" = 75 ] && [ -d "$PIHEAVYDIR/h1" ] && [ "$(cat $PIHEAVYDIR/h1/pid 2>/dev/null)" = 1 ] && [ ! -e "$C/heavy.ran" ]' ""
}

t_doc_reap_eperm() {
  local readme=$HERE/README.md
  check "doc reap eperm: README says pid cannot be signalled for lack of permission is treated as live" 'grep -qi "permission" "$readme" && grep -qi "treated as live" "$readme"' ""
  return 0
}


t_signal_timing_term_between_slot_mkdir_and_pid() {
  local real bg rc i ppid
  real=$(command -v mkdir)
  mkdir -p "$C/shim"
  cat > "$C/shim/mkdir" <<EOSM6
#!/bin/bash
_real="$real"
"\$_real" "\$@"; _rc=\$?
for _a in "\$@"; do
  case \$_a in
    */slots/s[0-9]*)
      if [ ! -e "$C/mkgate.done" ]; then
        : > "$C/mkgate.done"
        _n=0
        while [ ! -e "$C/mkgate.go" ] && [ \$_n -lt 100 ]; do sleep 0.2; _n=\$((_n+1)); done
      fi
      ;;
  esac
done
exit \$_rc
EOSM6
  chmod +x "$C/shim/mkdir"
  rm -f "$C/mkgate.done" "$C/mkgate.go"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ] && [ ! -e "$C/mkgate.done" ]; do sleep 0.2; i=$((i+1)); done
  check "term in slot mkdir: mkdir gate hit" '[ -e "$C/mkgate.done" ]' "$C/out"
  ppid=$(field "$C/out" pid)
  [ -z "$ppid" ] && ppid=$bg
  bg_record "$ppid"
  check "term in slot mkdir: pirun pid known" '[ -n "$ppid" ] && [ "$ppid" != 0 ]' "$C/out"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  : > "$C/mkgate.go"
  set +m
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  check "term in slot mkdir: .exit 143 (rc 143)" '[ "$rc" = 143 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term in slot mkdir: no s* left before second run" '_no_slots "$PISLOTS"' "$C/out"
  i=0; while [ $i -lt 10 ]; do sleep 0.2; i=$((i+1)); done
  PISLOTGRACE=1 PIHARDCAP=1 runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/o2" "$bg"; rc=$?; fi
  check "term in slot mkdir: second run exit 0 and no s* left" '[ "$rc" = 0 ] && [ "$(cat $C/o2.exit 2>/dev/null)" = 0 ] && _no_slots "$PISLOTS"' "$C/o2"
}

t_signal_timing_term_in_failed_slot_mkdir_keeps_owner() {
  local real bg rc i ppid holder exited nos2 d
  real=$(command -v mkdir)
  sleep 60 & holder=$!; bg_record "$holder"
  mkdir -p "$PISLOTS/s1"; printf '%s\n' "$holder" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  mkdir -p "$C/shim"
  cat > "$C/shim/mkdir" <<EOSMG
#!/bin/bash
_real="$real"
"\$_real" "\$@"; _rc=\$?
for _a in "\$@"; do
  case \$_a in
    */slots/s[0-9]*)
      if [ ! -e "$C/mkgate.done" ]; then
        : > "$C/mkgate.done"
        _n=0
        while [ ! -e "$C/mkgate.go" ] && [ \$_n -lt 100 ]; do sleep 0.2; _n=\$((_n+1)); done
      fi
      ;;
  esac
done
exit \$_rc
EOSMG
  chmod +x "$C/shim/mkdir"
  rm -f "$C/mkgate.done" "$C/mkgate.go"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ] && [ ! -e "$C/mkgate.done" ]; do sleep 0.2; i=$((i+1)); done
  check "guard failed mkdir: mkdir gate hit" '[ -e "$C/mkgate.done" ]' "$C/out"
  ppid=$(field "$C/out" pid)
  [ -z "$ppid" ] && ppid=$bg
  bg_record "$ppid"
  check "guard failed mkdir: pirun pid known" '[ -n "$ppid" ] && [ "$ppid" != 0 ]' "$C/out"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  : > "$C/mkgate.go"
  set +m
  exited=0
  if _wait_bg "$bg" 75; then exited=1; wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  check "guard failed mkdir: pirun exits 143 within 15s" '[ "$exited" = 1 ] && [ "$rc" = 143 ]' "$C/out"
  check "guard failed mkdir: .exit 143 reason killed signal TERM" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ]' "$C/out"
  check "guard failed mkdir: held s1 kept with live holder pid" '[ -d "$PISLOTS/s1" ] && [ "$(cat "$PISLOTS/s1/pid" 2>/dev/null)" = "$holder" ] && kill -0 "$holder" 2>/dev/null' "$C/out"
  nos2=1; for d in "$PISLOTS"/s[2-9]* "$PISLOTS"/s[0-9][0-9]*; do [ -e "$d" ] && nos2=0; done
  check "guard failed mkdir: no s2 or later dir" '[ "$nos2" = 1 ]' "$C/out"
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
}


t_signal_timing_sigkill_after_slot_take() {
  local real bg rc i ppid
  real=$(command -v date)
  mkdir -p "$C/shim"
  cat > "$C/shim/date" <<EOSD7
#!/bin/bash
_real="$real"
if [ -e "$C/dategate" ]; then
  _has=0
  for _d in "$PISLOTS"/s*; do [ -e "\$_d" ] && _has=1; done
  if [ "\$_has" = 1 ]; then
    : > "$C/dategate.hit"
    _n=0
    while [ -e "$C/dategate" ] && [ \$_n -lt 100 ]; do sleep 0.2; _n=\$((_n+1)); done
  fi
fi
exec "\$_real" "\$@"
EOSD7
  chmod +x "$C/shim/date"
  : > "$C/dategate"; rm -f "$C/dategate.hit"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ] && [ ! -e "$C/dategate.hit" ]; do sleep 0.2; i=$((i+1)); done
  check "sigkill after slot_take: date gate hit (t0 after slot_take, before spawn)" '[ -e "$C/dategate.hit" ]' "$C/out"
  ppid=$(field "$C/out" pid)
  [ -z "$ppid" ] && ppid=$bg
  bg_record "$ppid"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  rm -f "$C/dategate"
  set +m
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  _wait_exit "$C/out.exit" 100
  check "sigkill after slot_take: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "sigkill after slot_take: no s* left in slots" '_no_slots "$PISLOTS"' "$C/out"
}


t_validate_pislots_unusable_fails_fast() {
  local bg rc
  printf 'x' > "$C/file"
  PISLOTS=$C/file/slots runp --out "$C/o1" --prompt finish >"$C/run1.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/o1" "$bg"; rc=$?; fi
  check "unusable PISLOTS: exit 125 and .exit 125" '[ "$rc" = 125 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 125 ]' "$C/o1"
  check "unusable PISLOTS: reason launch-failed" '[ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "unusable PISLOTS: .stderr names the dir" 'grep -q "$C/file/slots" "$C/o1.stderr" 2>/dev/null' "$C/o1"
  PISLOTS=$C/slots2 PISTATE=$C/file/state runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/o2" "$bg"; rc=$?; fi
  check "unusable PISTATE: exit 125 and .exit 125" '[ "$rc" = 125 ] && [ "$(cat $C/o2.exit 2>/dev/null)" = 125 ]' "$C/o2"
  check "unusable PISTATE: reason launch-failed" '[ "$(field $C/o2 reason)" = launch-failed ]' "$C/o2"
  check "unusable PISTATE: .stderr names the dir" 'grep -q "$C/file/state" "$C/o2.stderr" 2>/dev/null' "$C/o2"
}

t_doc_unusable_dirs() {
  local readme=$HERE/README.md row
  row=$(grep "125" "$readme" 2>/dev/null | grep -i "unusable" | head -1)
  check "doc unusable: README 125 row names unusable PISLOTS or PISTATE" '[ -n "$row" ] && { printf "%s" "$row" | grep -q "PISLOTS" || printf "%s" "$row" | grep -q "PISTATE"; }' ""
  return 0
}


t_slot_timing_dead_owner_reclaimed() {
  # Wall-clock 20 s waiter (the old _wait_bg 100 count claimed 20 s) plus
  # early detection: under the no-reclaim mutant the stale s1 (dead owner
  # pid) is never removed and the run never starts, so the run is still
  # parked with s1 present after the grace -- seen early, fail fast (print
  # checks, kill only recorded pids) instead of waiting the count out.
  local bg rc ppid _t0 _missed _dp
  # dead pid maker (bounded): _dead_pid's TERM+wait can park on the shim's
  # trailing sleep under the slow-host shim; KILL the holder's children,
  # KILL the holder, wait at most 3 s wall instead.
  sleep 60 >/dev/null 2>&1 & _dp=$!; bg_record "$_dp"
  for _hc in $(/usr/bin/pgrep -P "$_dp" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done
  kill -KILL "$_dp" 2>/dev/null; _wall_wait_bg "$_dp" 3; wait "$_dp" 2>/dev/null
  DEADPID=$_dp
  mkdir -p "$PISLOTS/s1"; printf '%s\n' "$DEADPID" > "$PISLOTS/s1/pid"; printf 'codex_m1\n' > "$PISLOTS/s1/pool"
  PIPOOLSTART=1 runp --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=$(field "$C/out" pid 2>/dev/null); bg_record "$ppid"
  # Early detection: the dead owner's s1 is reclaimed in ~1 s on HEAD; if
  # it is still there with no pi started after 5 s wall, the mutant never
  # reclaims -- stop now (the 20 s waiter alone would stack two rows to
  # 40 s+). The checks below still FAIL, unchanged.
  _t0=$SECONDS; _missed=0
  while kill -0 "$bg" 2>/dev/null; do
    if [ ! -d "$PISLOTS/s1" ] || [ -e "$FAKELOG" ]; then break; fi
    if [ $((SECONDS-_t0)) -ge 5 ]; then _missed=1; break; fi
    sleep 0.2
  done
  if [ "$_missed" = 1 ]; then _wall_stop_bg "$C/out" "$bg"; rc=$WALL_RC;
  elif _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/out" "$bg"; rc=$WALL_RC; fi
  check "dead owner: exit 0" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
  check "dead owner: no s* left" '_no_slots "$PISLOTS"' "$C/out"
}

t_retry_timing_slot_free_during_backoff() {
  local bg rc i seen
  runp --retry-on 503 --backoff 6 --prompt flaky >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  seen=0; i=0
  while [ $i -lt 100 ]; do grep -q "retry in 6s" "$C/out.model" 2>/dev/null && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  check "slot free during backoff: backoff line seen" '[ "$seen" = 1 ]' "$C/out"
  check "slot free during backoff: no s* dir during backoff" '_no_slots "$PISLOTS"' "$C/out"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else _stop_bg "$C/out" "$bg"; rc=$?; fi
  check "slot free during backoff: completes exit 0" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
}


t_exit_sandbox_codes_launch_failed() {
  local rc code
  mkdir -p "$C/sbshim"
  for code in 65 71; do
    printf '#!/bin/bash\nexit %s\n' "$code" > "$C/sbshim/sandbox-exec"; chmod +x "$C/sbshim/sandbox-exec"
    PATH="$C/sbshim:$PATH" "$PIRUN" --out "$C/o_$code" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish >"$C/run_$code.log" 2>&1; rc=$?
    check "sandbox $code: pirun exit $code" '[ "$rc" = "$code" ]' "$C/o_$code"
    check "sandbox $code: .exit $code" '[ "$(cat $C/o_${code}.exit 2>/dev/null)" = "$code" ]' "$C/o_$code"
    check "sandbox $code: record exit $code" '[ "$(field $C/o_$code exit)" = "$code" ]' "$C/o_$code"
    check "sandbox $code: reason launch-failed" '[ "$(field $C/o_$code reason)" = launch-failed ]' "$C/o_$code"
    check "sandbox $code: signal null or empty" '[ -z "$(field $C/o_$code signal)" ]' "$C/o_$code"
    check "sandbox $code: events missing or empty" '[ ! -s "$C/o_${code}.events.jsonl" ]' "$C/o_$code"
  done
  runp --out "$C/o_ev" --prompt exit65ev; rc=$?
  check "sandbox 65ev guard: .exit 65 reason error" '[ "$rc" = 65 ] && [ "$(cat $C/o_ev.exit 2>/dev/null)" = 65 ] && [ "$(field $C/o_ev reason)" = error ]' "$C/o_ev"
}


t_exit_126_127_after_events_error() {
  local rc
  runp --out "$C/o126ev" --prompt exit126ev; rc=$?
  check "126ev: exit 126 reason error" '[ "$rc" = 126 ] && [ "$(cat $C/o126ev.exit 2>/dev/null)" = 126 ] && [ "$(field $C/o126ev reason)" = error ]' "$C/o126ev"
  runp --out "$C/o127ev" --prompt exit127ev; rc=$?
  check "127ev: exit 127 reason error" '[ "$rc" = 127 ] && [ "$(cat $C/o127ev.exit 2>/dev/null)" = 127 ] && [ "$(field $C/o127ev reason)" = error ]' "$C/o127ev"
  runp --out "$C/o126" --prompt exit126; rc=$?
  check "126 guard no events: launch-failed" '[ "$rc" = 126 ] && [ "$(field $C/o126 reason)" = launch-failed ]' "$C/o126"
}


t_exit_fast_124_error() {
  local rc
  runp --out "$C/o124" --timeout 30 --prompt exit124; rc=$?
  check "fast124: exit 124 reason error signal empty" '[ "$rc" = 124 ] && [ "$(cat $C/o124.exit 2>/dev/null)" = 124 ] && [ "$(field $C/o124 reason)" = error ] && [ -z "$(field $C/o124 signal)" ]' "$C/o124"
}

_make_verdict_date_shim() {
  # r5l: date shim in $C/date-shim, first on PATH only via the caller's PATH.
  # For date +%s only it prints the real /bin/date +%s value, plus 1 once the
  # marker $C/verdict-marker exists; every other date call passes through to
  # /bin/date unchanged. Every call is logged (one "$*" line) to $C/date-shim.log.
  local shimdir=$C/date-shim
  mkdir -p "${shimdir:?}"
  cat > "${shimdir:?}/date" <<'EOSVD'
#!/bin/bash
_real=/bin/date
EOSVD
  cat >> "${shimdir:?}/date" <<EOSVD
printf '%s\n' "\$*" >> "$C/date-shim.log"
if [ "\$#" -eq 1 ] && [ "\$1" = "+%s" ]; then
  _vdv=\$("\$_real" +%s)
  if [ -e "$C/verdict-marker" ]; then _vdv=\$((_vdv+1)); fi
  printf '%s\n' "\$_vdv"
  exit 0
fi
exec "\$_real" "\$@"
EOSVD
  chmod +x "${shimdir:?}/date"
}

t_verdict_immediate_124_across_second_is_error() {
  # r5l cycle 1 (exha/F-P1-7): a try that pi itself ends with 124 a few
  # milliseconds after it started is not a timeout, even when the whole-
  # second t0/t1 stamps straddle a second boundary. The date shim makes
  # the boundary deterministic: t0 (before the spawn, no marker yet) is
  # the real epoch second, and t1 (after wait, marker created by the fake
  # pi just before it exits 124) is real+1, so T1-T0 >= 1 = TO on HEAD.
  # The verdict must come from millisecond elapsed time instead.
  local rc
  _make_verdict_date_shim
  rm -f "${C:?}/verdict-marker" "${C:?}/date-shim.log"
  export FAKEMARK="$C/verdict-marker"
  PATH="$C/date-shim:$PATH" runp --out "$C/out" --timeout 1 --prompt exit124mark; rc=$?
  check "verdict124: rc is 124" '[ "$rc" = 124 ]' "$C/out"
  check "verdict124: .exit is 124" '[ "$(cat $C/out.exit 2>/dev/null)" = 124 ]' "$C/out"
  check "verdict124: .stop reason is error (not timeout)" '[ "$(field $C/out reason)" = error ]' "$C/out"
  check "verdict124: .exit and .stop agree" '[ -n "$(field $C/out exit)" ] && [ "$(cat $C/out.exit 2>/dev/null)" = "$(field $C/out exit)" ]' "$C/out"
  check "verdict124: no lock remains" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "verdict124: date shim called for +%s (shim on pirun path)" '[ -f "$C/date-shim.log" ] && grep -qx -- "+%s" "$C/date-shim.log"' "$C/out"
  check "verdict124: marker created by fake pi before exit 124" '[ -e "$C/verdict-marker" ]' "$C/out"
}

t_verdict_slow_timeout_with_date_shim_is_timeout() {
  # r5l cycle 2 (characterization, green on HEAD and after): a real timeout
  # stays a timeout with the same date shim as cycle 1. The marker is never
  # created, so the shim only passes through (date +%s is the real value);
  # the slow fake pi is ended by timeout(1) at TO=1 with 124 after about 1 s.
  local rc pid alive last
  _make_verdict_date_shim
  rm -f "${C:?}/verdict-marker" "${C:?}/date-shim.log"
  export FAKEMARK="$C/verdict-marker"
  PATH="$C/date-shim:$PATH" runp --out "$C/out" --timeout 1 --prompt slow; rc=$?
  check "verdict slow shim: rc is 124" '[ "$rc" = 124 ]' "$C/out"
  check "verdict slow shim: .exit is 124" '[ "$(cat $C/out.exit 2>/dev/null)" = 124 ]' "$C/out"
  check "verdict slow shim: reason timeout" '[ "$(field $C/out reason)" = timeout ]' "$C/out"
  check "verdict slow shim: .exit and .stop agree" '[ -n "$(field $C/out exit)" ] && [ "$(cat $C/out.exit 2>/dev/null)" = "$(field $C/out exit)" ]' "$C/out"
  check "verdict slow shim: no lock remains" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "verdict slow shim: marker never created" '[ ! -e "$C/verdict-marker" ]' "$C/out"
  last=$(tail -1 "$C/pids" 2>/dev/null); pid=$last; alive=0
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && alive=1
  check "verdict slow shim: fake pi gone" '[ "$alive" = 0 ]' "$C/out"
}


t_exit_big_codes_error() {
  local rc
  runp --out "$C/o200" --prompt exit200; rc=$?
  check "big200: exit 200 reason error signal empty" '[ "$rc" = 200 ] && [ "$(cat $C/o200.exit 2>/dev/null)" = 200 ] && [ "$(field $C/o200 reason)" = error ] && [ -z "$(field $C/o200 signal)" ]' "$C/o200"
  runp --out "$C/o255" --prompt exit255; rc=$?
  check "big255: exit 255 reason error signal empty" '[ "$rc" = 255 ] && [ "$(cat $C/o255.exit 2>/dev/null)" = 255 ] && [ "$(field $C/o255 reason)" = error ] && [ -z "$(field $C/o255 signal)" ]' "$C/o255"
}

t_exit_segv_killed() {
  local rc
  runp --out "$C/osegv" --prompt segv; rc=$?
  check "segv retrospective: exit 139 reason killed signal SEGV" '[ "$rc" = 139 ] && [ "$(cat $C/osegv.exit 2>/dev/null)" = 139 ] && [ "$(field $C/osegv reason)" = killed ] && [ "$(field $C/osegv signal)" = SEGV ]' "$C/osegv"
}

t_exit_usr_signals_killed() {
  local rc
  runp --out "$C/ousr1" --prompt usr1; rc=$?
  check "usr1: exit 158 reason killed signal USR1" '[ "$rc" = 158 ] && [ "$(cat $C/ousr1.exit 2>/dev/null)" = 158 ] && [ "$(field $C/ousr1 reason)" = killed ] && [ "$(field $C/ousr1 signal)" = USR1 ]' "$C/ousr1"
  runp --out "$C/ousr2" --prompt usr2; rc=$?
  check "usr2: exit 159 reason killed signal USR2" '[ "$rc" = 159 ] && [ "$(cat $C/ousr2.exit 2>/dev/null)" = 159 ] && [ "$(field $C/ousr2 reason)" = killed ] && [ "$(field $C/ousr2 signal)" = USR2 ]' "$C/ousr2"
}


t_doc_exit_map() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc exit map: readme exists" 'false' ""; return; }
  check "doc exit map: timeout is 124 or 137 once bound reached" 'grep -qE "timeout.*124 or 137.*bound|124 or 137.*bound.*reached|124.*137.*elapsed.*TO|timeout.*124.*137.*once the bound" "$readme"' ""
  check "doc exit map: launch-failed 65 71 125 126 127 with no events" 'grep -qE "launch-failed.*65.*71.*125.*126.*127.*no events|65, 71, 125, 126 or 127 with no events" "$readme"' ""
  check "doc exit map: killed is 128 plus signal 129 to 159" 'grep -qE "killed.*128 plus.*129 to 159|128 plus the signal number \\(129 to 159\\)" "$readme"' ""
  check "doc exit map: other codes give error" 'grep -qE "other codes.*error|Other.*codes.*error" "$readme"' ""
  check "doc exit map: Other codes pass through stays" 'grep -q "Other codes pass through from pi" "$readme"' ""
}

t_doc_signal_forward_term() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc sigfwd: readme exists" 'false' ""; return; }
  check "doc sigfwd: README says TERM to pi for any trapped signal" 'grep -qE "sends? .?TERM.? to pi.*(any|each|whichever) of these|any of these signals.*TERM.? to pi" "$readme"' ""
  check "doc sigfwd: README still says pi killed after 10 seconds for trapped signals" 'grep -q "killed after 10 seconds" "$readme" && grep -qE "TERM.*process group.*killed after 10 seconds|sends? .?TERM.? to pi" "$readme"' ""
  return 0
}

t_doc_sweep_leftover() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc sweep: readme exists" 'false' ""; return; }
  check "doc sweep: README says pi left in its process group is swept" 'grep -qE "pi left .*process group" "$readme"' ""
  check "doc sweep: README says KILL 2 seconds after TERM" 'grep -qE "KILL.{0,40}2 seconds" "$readme"' ""
  return 0
}

t_slot_mkdir_error_fails_fast() {
  # Wall-clock 10 s deadline ($SECONDS) for the fast exit (the old loops
  # claimed 50x0.2=10 s early + 50x0.2=10 s total): under the loop mutant
  # pirun never exits and never creates a slot, so the deadline misses,
  # the checks print FAIL at once, and only the recorded pids are killed
  # -- well inside the gate alarm instead of a count a slow host stretches.
  local real bg rc exited early noslots lockheld ppid t0
  real=$(command -v mkdir)
  mkdir -p "$C/shim"
  cat > "$C/shim/mkdir" <<EOSM8
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    "$PISLOTS"/s[0-9]*)
      _base=\${_a##*/}
      case \$_base in s[0-9]*)
        case \${_base#s} in ''|*[!0-9]*) :;; *) echo "mkdir: cannot create directory \$_a: Permission denied" >&2; exit 1;; esac;;
      esac
      ;;
  esac
done
exec "\$_real" "\$@"
EOSM8
  chmod +x "$C/shim/mkdir"
  set -m
  PATH="$C/shim:$PATH" runp --out "$C/o1" --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0; early=0; t0=$SECONDS
  while :; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; early=1; break; fi
    [ $((SECONDS-t0)) -ge 10 ] && break
    sleep 0.2
  done
  if [ "$exited" = 0 ]; then
    t0=$SECONDS
    while :; do
      if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
      [ $((SECONDS-t0)) -ge 10 ] && break
      sleep 0.2
    done
  fi
  if kill -0 "$bg" 2>/dev/null; then
    exited=0
    # record the re-exec'd pirun pid before killing bg, so cleanup reaches it
    ppid=$(field "$C/o1" pid 2>/dev/null); bg_record "$ppid"
    if [ -n "$ppid" ]; then kill -KILL "$ppid" 2>/dev/null; fi
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  # ppid from records for lock/cleanup checks (read from own case records only)
  ppid=$(field "$C/o1" pid 2>/dev/null); bg_record "$ppid"
  if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  t0=$SECONDS
  while [ $((SECONDS-t0)) -lt 5 ] && [ -z "$(field "$C/o1" pid 2>/dev/null)" ]; do sleep 0.2; done
  noslots=1; for _d in "$PISLOTS"/s*; do [ -e "$_d" ] && noslots=0; done
  lockheld=0; [ -e "$PISTATE/pools/codex_m1.lock" ] && lockheld=1
  # pool lock name is $PSF.lock = $PISTATE/pools/<pool>.lock ; check that dir absent
  check "slot mkdir error: pirun exited by itself within 10s (not looping at 20s)" '[ "$early" = 1 ]' "$C/o1"
  check "slot mkdir error: exit 125 .exit 125 record 125" '[ "$rc" = 125 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 125 ] && [ "$(field $C/o1 exit)" = 125 ]' "$C/o1"
  check "slot mkdir error: reason launch-failed" '[ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "slot mkdir error: no s* under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
  check "slot mkdir error: pool lock not left held" '[ "$lockheld" = 0 ]' "$C/o1"
  check "slot mkdir error: pi never started (FAKELOG missing)" '[ ! -e "$FAKELOG" ]' "$C/o1"
  check "slot mkdir error: stderr names the dir" 'grep -q "$PISLOTS" "$C/o1.stderr" 2>/dev/null' "$C/o1"
}

t_lock_pool_lock_unmakeable_fails_fast() {
  local real bg rc i exited ppid nolocks noslots d
  real=$(command -v mkdir)
  mkdir -p "$C/shim" "$PISTATE/pools"
  cat > "$C/shim/mkdir" <<EOSL1
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    "$PISTATE/pools/codex_m1.lock") echo "mkdir: \$_a: Permission denied" >&2; exit 1;;
  esac
done
exec "\$_real" "\$@"
EOSL1
  chmod +x "$C/shim/mkdir"
  set -m
  PATH="$C/shim:$PATH" runp --out "$C/o1" --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0; i=0
  while [ $i -lt 75 ]; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/o1" pid 2>/dev/null)
  bg_record "$ppid"
  if kill -0 "$bg" 2>/dev/null; then
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  nolocks=1; for d in "$PISTATE"/*.lock "$PISTATE"/pools/*.lock; do [ -e "$d" ] && nolocks=0; done
  noslots=1; for d in "$PISLOTS"/s*; do [ -e "$d" ] && noslots=0; done
  check "lock pool: exited by itself within 15s" '[ "$exited" = 1 ]' "$C/o1"
  check "lock pool: rc 125 .exit 125 record 125" '[ "$rc" = 125 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 125 ] && [ "$(field $C/o1 exit)" = 125 ]' "$C/o1"
  check "lock pool: state ended reason launch-failed" '[ "$(field $C/o1 state)" = ended ] && [ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "lock pool: stderr cannot take lock" 'grep -q "cannot take lock $PISTATE/pools/codex_m1.lock" "$C/o1.stderr" 2>/dev/null' "$C/o1"
  check "lock pool: no lock dir under PISTATE" '[ "$nolocks" = 1 ]' "$C/o1"
  check "lock pool: no slot dir under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
}

t_lock_cpu_lock_unmakeable_fails_fast() {
  local real bg rc i exited ppid nolocks noslots d
  real=$(command -v mkdir)
  mkdir -p "$C/shim" "$PISTATE"
  cat > "$C/shim/mkdir" <<EOSL2
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    "$PISTATE/cpu.lock") echo "mkdir: \$_a: Permission denied" >&2; exit 1;;
  esac
done
exec "\$_real" "\$@"
EOSL2
  chmod +x "$C/shim/mkdir"
  set -m
  PATH="$C/shim:$PATH" runp --out "$C/o1" --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0; i=0
  while [ $i -lt 75 ]; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/o1" pid 2>/dev/null)
  bg_record "$ppid"
  if kill -0 "$bg" 2>/dev/null; then
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  nolocks=1; for d in "$PISTATE"/*.lock "$PISTATE"/pools/*.lock; do [ -e "$d" ] && nolocks=0; done
  noslots=1; for d in "$PISLOTS"/s*; do [ -e "$d" ] && noslots=0; done
  check "lock cpu: exited by itself within 15s" '[ "$exited" = 1 ]' "$C/o1"
  check "lock cpu: rc 125 .exit 125 record 125" '[ "$rc" = 125 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 125 ] && [ "$(field $C/o1 exit)" = 125 ]' "$C/o1"
  check "lock cpu: state ended reason launch-failed" '[ "$(field $C/o1 state)" = ended ] && [ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "lock cpu: stderr cannot take lock" 'grep -q "cannot take lock $PISTATE/cpu.lock" "$C/o1.stderr" 2>/dev/null' "$C/o1"
  check "lock cpu: no lock dir under PISTATE (PSF.lock also gone)" '[ "$nolocks" = 1 ]' "$C/o1"
  check "lock cpu: no slot dir under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
}

t_lock_starts_lock_unmakeable_fails_fast() {
  local real bg rc i exited ppid nolocks noslots d
  real=$(command -v mkdir)
  mkdir -p "$C/shim" "$PISTATE"
  cat > "$C/shim/mkdir" <<EOSL3
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    "$PISTATE/starts.lock") echo "mkdir: \$_a: Permission denied" >&2; exit 1;;
  esac
done
exec "\$_real" "\$@"
EOSL3
  chmod +x "$C/shim/mkdir"
  set -m
  PATH="$C/shim:$PATH" runp --out "$C/o1" --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0; i=0
  while [ $i -lt 75 ]; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/o1" pid 2>/dev/null)
  bg_record "$ppid"
  if kill -0 "$bg" 2>/dev/null; then
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  nolocks=1; for d in "$PISTATE"/*.lock "$PISTATE"/pools/*.lock; do [ -e "$d" ] && nolocks=0; done
  noslots=1; for d in "$PISLOTS"/s*; do [ -e "$d" ] && noslots=0; done
  check "lock starts: exited by itself within 15s" '[ "$exited" = 1 ]' "$C/o1"
  check "lock starts: rc 125 .exit 125 record 125" '[ "$rc" = 125 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 125 ] && [ "$(field $C/o1 exit)" = 125 ]' "$C/o1"
  check "lock starts: state ended reason launch-failed" '[ "$(field $C/o1 state)" = ended ] && [ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "lock starts: stderr cannot take lock" 'grep -q "cannot take lock $PISTATE/starts.lock" "$C/o1.stderr" 2>/dev/null' "$C/o1"
  check "lock starts: no lock dir under PISTATE (PSF.lock released)" '[ "$nolocks" = 1 ]' "$C/o1"
  check "lock starts: no slot dir under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
}

t_lock_pool_halve_skips_state_and_retries() {
  # Shim fails the pool lock from its 2nd mkdir (1st is slot_take) through the 31st:
  # pool_halve lk exhausts its 20 misses (2..21) and gives up, while the try-2
  # slot_take succeeds at 32 after 10 misses.
  local real bg rc i exited ppid nolocks noslots d
  real=$(command -v mkdir)
  mkdir -p "$C/shim" "$PISTATE/pools"
  printf '0\n' > "$C/poolcount"
  cat > "$C/shim/mkdir" <<EOSL4
#!/bin/bash
_real="$real"
for _a in "\$@"; do
  case \$_a in
    "$PISTATE/pools/codex_m1.lock")
      _n=\$(cat "$C/poolcount" 2>/dev/null || echo 0)
      case \$_n in ''|*[!0-9]*) _n=0;; esac
      _n=\$((_n+1)); printf '%s\n' "\$_n" > "$C/poolcount"
      if [ "\$_n" -ge 2 ] && [ "\$_n" -le 31 ]; then echo "mkdir: \$_a: Permission denied" >&2; exit 1; fi
      ;;
  esac
done
exec "\$_real" "\$@"
EOSL4
  chmod +x "$C/shim/mkdir"
  set -m
  PATH="$C/shim:$PATH" runp --out "$C/o1" --timeout 30 --prompt flaky --retry-on 503 --tries 3 --backoff 1 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0; i=0
  while [ $i -lt 75 ]; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/o1" pid 2>/dev/null)
  bg_record "$ppid"
  if kill -0 "$bg" 2>/dev/null; then
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  nolocks=1; for d in "$PISTATE"/*.lock "$PISTATE"/pools/*.lock; do [ -e "$d" ] && nolocks=0; done
  noslots=1; for d in "$PISLOTS"/s*; do [ -e "$d" ] && noslots=0; done
  check "lock halve: exited by itself within 15s" '[ "$exited" = 1 ]' "$C/o1"
  check "lock halve: rc 0 .exit 0 record 0" '[ "$rc" = 0 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 0 ] && [ "$(field $C/o1 exit)" = 0 ]' "$C/o1"
  check "lock halve: reason finished tries 2 (try 2 ran)" '[ "$(field $C/o1 reason)" = finished ] && [ "$(field $C/o1 tries)" = 2 ]' "$C/o1"
  check "lock halve: model pool state not updated line" 'grep -q "pool state not updated: cannot take lock $PISTATE/pools/codex_m1.lock" "$C/o1.model" 2>/dev/null' "$C/o1"
  check "lock halve: model retry in line" 'grep -q "retry in" "$C/o1.model" 2>/dev/null' "$C/o1"
  check "lock halve: try1 archive has 503" '[ -s "$C/o1.try1.events.jsonl" ] && grep -q "503" "$C/o1.try1.events.jsonl" 2>/dev/null' "$C/o1"
  check "lock halve: final events stop" '[ -s "$C/o1.events.jsonl" ] && grep -q "\"stopReason\":\"stop\"" "$C/o1.events.jsonl" 2>/dev/null' "$C/o1"
  check "lock halve: no lock dir under PISTATE" '[ "$nolocks" = 1 ]' "$C/o1"
  check "lock halve: no slot dir under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
}

t_lock_contention_still_waits() {
  # Guard: a pool lock held by a live pid is contention, not an unmakeable lock.
  local bg rc i exited still ppid holder nolocks noslots d
  sleep 30 & holder=$!; bg_record "$holder"
  mkdir -p "$PISTATE/pools/codex_m1.lock"
  printf '%s\n' "$holder" > "$PISTATE/pools/codex_m1.lock/pid"
  set -m
  runp --out "$C/o1" --timeout 30 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=; i=0
  while [ $i -lt 25 ]; do ppid=$(field "$C/o1" pid 2>/dev/null); [ -n "$ppid" ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  i=0; while [ $i -lt 15 ]; do sleep 0.2; i=$((i+1)); done
  still=0; if kill -0 "$bg" 2>/dev/null && [ ! -e "$C/o1.exit" ]; then still=1; fi
  rm -rf "${PISTATE:?}/pools/codex_m1.lock"
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  exited=0; i=0
  while [ $i -lt 75 ]; do
    if ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  if kill -0 "$bg" 2>/dev/null; then
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
    kill -KILL "$bg" 2>/dev/null
  fi
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  nolocks=1; for d in "$PISTATE"/*.lock "$PISTATE"/pools/*.lock; do [ -e "$d" ] && nolocks=0; done
  noslots=1; for d in "$PISLOTS"/s*; do [ -e "$d" ] && noslots=0; done
  check "lock contention: still waiting after 3s (not exited 125)" '[ "$still" = 1 ]' "$C/o1"
  check "lock contention: finishes rc 0 after release" '[ "$exited" = 1 ] && [ "$rc" = 0 ] && [ "$(cat $C/o1.exit 2>/dev/null)" = 0 ]' "$C/o1"
  check "lock contention: reason finished" '[ "$(field $C/o1 reason)" = finished ]' "$C/o1"
  check "lock contention: no lock dir under PISTATE" '[ "$nolocks" = 1 ]' "$C/o1"
  check "lock contention: no slot dir under PISLOTS" '[ "$noslots" = 1 ]' "$C/o1"
}


t_report_aborted_and_model_error() {
  local rc
  runp --out "$C/oab" --prompt aborted; rc=$?
  check "aborted: reason cut-off-aborted exit 0" '[ "$rc" = 0 ] && [ "$(field $C/oab reason)" = cut-off-aborted ] && [ "$(field $C/oab exit)" = 0 ]' "$C/oab"
  runp --out "$C/oerr" --prompt modelerror; rc=$?
  check "modelerror: reason model-error" '[ "$(field $C/oerr reason)" = model-error ]' "$C/oerr"
}

t_signal_timing_int_hup_exit_gone_free() {
  local sig num want bg ppid childpid rc i gone noslots _glimit _qlimit quick
  set -m
  for sig in INT HUP; do
    num=$(kill -l $sig); want=$((128+num))
    runp --out "$C/o_$sig" --prompt slow >"$C/run_$sig.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    childpid=; i=0
    while [ $i -lt 100 ]; do childpid=$(field "$C/o_$sig" child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; sleep 0.2; i=$((i+1)); done
    ppid=$(field "$C/o_$sig" pid)
    bg_record "$ppid"
    bg_record "$childpid"
    check "inthup $sig: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/o_$sig"
    [ -n "$ppid" ] && kill -$sig "$ppid" 2>/dev/null
    _qlimit=100; [ "$sig" = HUP ] && _qlimit=25; quick=0; i=0
    while [ $i -lt $_qlimit ]; do [ -e "$C/o_$sig.exit" ] && { quick=1; break; }; sleep 0.2; i=$((i+1)); done
    check "inthup $sig: .exit promptly after signal (HUP<5s INT<20s)" '[ "$quick" = 1 ]' "$C/o_$sig"
    i=0; while [ $i -lt 100 ] && [ ! -e "$C/o_$sig.exit" ]; do sleep 0.2; i=$((i+1)); done
    if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
    i=0; while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    gone=0; i=0
    _glimit=75; [ "$sig" = HUP ] && _glimit=25
    while [ $i -lt $_glimit ]; do if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi; sleep 0.2; i=$((i+1)); done
    noslots=0; if _no_slots "$PISLOTS"; then noslots=1; fi
    check "inthup $sig: .exit $want rc $want record exit equal" '[ "$(cat $C/o_${sig}.exit 2>/dev/null)" = "$want" ] && [ "$rc" = "$want" ] && [ "$(field $C/o_$sig exit)" = "$want" ]' "$C/o_$sig"
    check "inthup $sig: reason killed signal $sig" '[ "$(field $C/o_$sig reason)" = killed ] && [ "$(field $C/o_$sig signal)" = "$sig" ]' "$C/o_$sig"
    check "inthup $sig: fake gone within 15s" '[ "$gone" = 1 ]' "$C/o_$sig"
    check "inthup $sig: no slot left within 15s" '[ "$noslots" = 1 ]' "$C/o_$sig"
  done
  set +m
}

t_signal_timing_forward_term() {
  local sig num want bg ppid childpid rc fakepid t0
  set -m
  # slowpi sleeps before becoming the fake pi, so pirun records `child`
  # long before the fake pi installs its TERM trap (the race this case
  # guards). Every wait is a wall-clock deadline ($SECONDS) with the same
  # seconds the old sleep counts claimed (child 20 s, pid 15 s, .exit
  # 20 s, bg 5 s); on a miss the recorded pids are killed and the checks
  # print FAIL at once. Under the no-child-signal mutant the fake never
  # gets TERM, so .exit never appears: the 20 s deadline catches it well
  # inside the gate alarm instead of a count stretched by a slow host.
  cat > "$C/slowpi.sh" <<EOSLOW
#!/bin/bash
sleep 1
exec "$C/fakepi.sh" "\$@"
EOSLOW
  chmod +x "$C/slowpi.sh"
  for sig in INT USR1; do
    num=$(kill -l $sig); want=$((128+num))
    rm -f "${FAKECOUNT:?}.sig" "${FAKECOUNT:?}.pid"
    runp --out "$C/o_$sig" --pi "$C/slowpi.sh" --prompt slowpid >"$C/run_$sig.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    childpid=; t0=$SECONDS
    while :; do childpid=$(field "$C/o_$sig" child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
    ppid=$(field "$C/o_$sig" pid)
    bg_record "$ppid"
    bg_record "$childpid"
    fakepid=$(cat "${FAKECOUNT:?}.pid" 2>/dev/null)
    check "fwdterm $sig: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/o_$sig"
    # `child` appears as soon as pirun spawns timeout/sandbox-exec, long
    # before the (slow) pi installs its TERM trap; slowpid writes
    # $FAKECOUNT.pid only after the trap, so signal once it exists.
    t0=$SECONDS
    while :; do
      [ -s "${FAKECOUNT:?}.pid" ] && break
      [ $((SECONDS-t0)) -ge 15 ] && break
      sleep 0.2
    done
    fakepid=$(cat "${FAKECOUNT:?}.pid" 2>/dev/null)
    bg_record "$fakepid"
    [ -n "$ppid" ] && kill -$sig "$ppid" 2>/dev/null
    t0=$SECONDS
    while :; do [ -e "$C/o_$sig.exit" ] && break; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
    if [ ! -e "$C/o_$sig.exit" ]; then
      if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
      _wall_wait_bg "$bg" 5
      if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
      wait "$bg" 2>/dev/null; rc=$?
      if [ -n "$fakepid" ]; then kill -KILL "$fakepid" 2>/dev/null; fi
      if [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
      check "fwdterm $sig: pi got TERM (sig file has term)" 'grep -qx term "$FAKECOUNT.sig" 2>/dev/null' "$C/o_$sig"
      check "fwdterm $sig: .exit $want rc $want record exit equal" 'false' "$C/o_$sig"
      check "fwdterm $sig: reason killed signal $sig" 'false' "$C/o_$sig"
      continue
    fi
    if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
    _wall_wait_bg "$bg" 5
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    check "fwdterm $sig: pi got TERM (sig file has term)" 'grep -qx term "$FAKECOUNT.sig" 2>/dev/null' "$C/o_$sig"
    check "fwdterm $sig: .exit $want rc $want record exit equal" '[ "$(cat $C/o_${sig}.exit 2>/dev/null)" = "$want" ] && [ "$rc" = "$want" ] && [ "$(field $C/o_$sig exit)" = "$want" ]' "$C/o_$sig"
    check "fwdterm $sig: reason killed signal $sig" '[ "$(field $C/o_$sig reason)" = killed ] && [ "$(field $C/o_$sig signal)" = "$sig" ]' "$C/o_$sig"
  done
  set +m
}

t_sweep_leftover_descendants() {
  local rc orphan i gone noslots
  runp --out "$C/o" --prompt orphan; rc=$?
  orphan=$(cat "$FAKECOUNT.orphan" 2>/dev/null)
  bg_record "$orphan"
  check "sweep: orphan pid recorded" '[ -n "$orphan" ]' "$C/o"
  gone=0; i=0
  while [ $i -lt 10 ]; do if [ -z "$orphan" ] || ! kill -0 "$orphan" 2>/dev/null; then gone=1; break; fi; sleep 0.2; i=$((i+1)); done
  if [ "$gone" = 0 ] && [ -n "$orphan" ]; then kill -KILL "$orphan" 2>/dev/null; fi
  noslots=0; if _no_slots "$PISLOTS"; then noslots=1; fi
  check "sweep: orphan gone within 2s after pirun returned" '[ "$gone" = 1 ]' "$C/o"
  check "sweep: rc .exit and record exit 0 reason finished" '[ "$rc" = 0 ] && [ "$(cat $C/o.exit 2>/dev/null)" = 0 ] && [ "$(field $C/o exit)" = 0 ] && [ "$(field $C/o reason)" = finished ]' "$C/o"
  check "sweep: no slot dirs left" '[ "$noslots" = 1 ]' "$C/o"
}

t_signal_timing_term_in_spawn_gap() {
  local bg rc i fakepid gone noslots sawexit pgid mypgid
  cat > "$C/gap.hook" <<GAPEOF
_gap_h4() {
  case "\$0" in */pirun.sh) :;; *) return;; esac
  case "\$BASH_COMMAND" in 'CHILD=\$!'*) :;; *) return;; esac
  mkdir "$C/gap.once" 2>/dev/null || return
  sleep 1
  kill -TERM \$\$
}
trap '_gap_h4' DEBUG
GAPEOF
  set -m
  export BASH_ENV="$C/gap.hook"
  runp --out "$C/o" --prompt slowpid >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  unset BASH_ENV
  sawexit=0; i=0
  while [ $i -lt 100 ]; do [ -e "$C/o.exit" ] && { sawexit=1; break; }; sleep 0.2; i=$((i+1)); done
  i=0; while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  wait "$bg" 2>/dev/null; rc=$?
  set +m
  fakepid=$(cat "$FAKECOUNT.pid" 2>/dev/null)
  bg_record "$fakepid"
  sleep 3
  gone=0; if [ -n "$fakepid" ] && ! kill -0 "$fakepid" 2>/dev/null; then gone=1; fi
  noslots=0; if _no_slots "$PISLOTS"; then noslots=1; fi
  check "spawn-gap: hook fired (gap.once exists)" '[ -e "$C/gap.once" ]' "$C/o"
  check "spawn-gap: fake pid gone 3s after .exit" '[ "$gone" = 1 ]' "$C/o"
  check "spawn-gap: .exit 143 record exit 143 reason killed signal TERM" '[ "$(cat $C/o.exit 2>/dev/null)" = 143 ] && [ "$(field $C/o exit)" = 143 ] && [ "$(field $C/o reason)" = killed ] && [ "$(field $C/o signal)" = TERM ]' "$C/o"
  check "spawn-gap: no slot dirs left" '[ "$noslots" = 1 ]' "$C/o"
  if [ -n "$fakepid" ] && kill -0 "$fakepid" 2>/dev/null; then
    pgid=$(ps -o pgid= -p "$fakepid" 2>/dev/null | tr -d ' ')
    mypgid=$(ps -o pgid= -p $$ 2>/dev/null | tr -d ' ')
    kill -KILL "$fakepid" 2>/dev/null
    if [ -n "$pgid" ] && [ "$pgid" != "$mypgid" ]; then kill -KILL -- -"$pgid" 2>/dev/null; fi
  fi
}

t_sandbox_deny_profile_applied() {
  local rc
  if ! _sandbox_ok; then
    check "deny profile: skip (no real sandbox-exec)" 'true' ""
    return 0
  fi
  printf '(version 1)\n(allow default)\n(deny file-write* (subpath "%s"))\n' "$C/wd" > "$C/deny.sb"
  runp --out "$C/odeny" --sandbox "$C/deny.sb" --prompt writewd; rc=$?
  check "deny profile: rc 0" '[ "$rc" = 0 ]' "$C/odeny"
  check "deny profile: probe file not created" '[ ! -e "$C/wd/deny-probe" ] && ! grep -q "\"writewd\":\"ok\"" "$C/odeny.events.jsonl" 2>/dev/null' "$C/odeny"
}

t_sandbox_probe_works() {
  local rc
  check "sandbox probe: succeeds with a working sandbox-exec" 'PATH="$_libdir/testbin:$PATH" _sandbox_ok' ""
  if sandbox-exec -p '(version 1)(allow default)' /usr/bin/true >/dev/null 2>&1; then
    runp --out "$C/oprobe" --prompt finish >/dev/null 2>&1; rc=$?
    check "sandbox probe: no shim on PATH when real sandbox works" '! grep -q "/testbin" "$FAKELOG.path" 2>/dev/null' "$C/oprobe"
  else
    check "sandbox probe: skip (real sandbox-exec cannot run here)" 'true' ""
  fi
}

t_signal_timing_sigkill_report_written() {
  local bg ppid rc i childpid gone sawreport
  cat > "$C/count.py" <<PYEOF
import sys
print("events", sum(1 for _ in open(sys.argv[1])))
PYEOF
  set -m
  runp --out "$C/out" --report "$C/count.py" --prompt slow >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=; i=0
  while [ $i -lt 100 ]; do childpid=$(field "$C/out" child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(field "$C/out" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "sigkill report: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  wait "$bg" 2>/dev/null; rc=$?
  gone=0; sawreport=0; i=0
  while [ $i -lt 100 ]; do
    if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; fi
    if [ -s "$C/out.report.md" ]; then sawreport=1; fi
    [ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && [ "$gone" = 1 ] && [ "$sawreport" = 1 ] && break
    sleep 0.2; i=$((i+1))
  done
  if [ "$gone" = 0 ] && [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
  check "sigkill report: .exit 137 after report non-empty" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && [ -s "$C/out.report.md" ]' "$C/out"
  check "sigkill report: fake gone" '[ "$gone" = 1 ]' "$C/out"
  check "sigkill report: reason killed KILL" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]' "$C/out"
}

t_signal_timing_term_stubborn_child() {
  # Wall-clock 20 s deadline after TERM pins the <=10 s grace in onsig: a
  # mutant that never KILLs the stubborn child leaves pirun waiting on it,
  # so the deadline misses, the checks print FAIL at once, and only the
  # pids this case recorded are killed. A sleep-count bound would stretch
  # past the gate alarm on a slow host and mask the mutant as a timeout.
  local bg ppid childpid fakepid rc gone quick t0
  set -m
  runp --out "$C/out" --timeout 60 --prompt termignore >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=; t0=$SECONDS
  while :; do childpid=$(field "$C/out" child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
  ppid=$(field "$C/out" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  fakepid=
  t0=$SECONDS
  while :; do fakepid=$(while read -r _q; do [ -n "$_q" ] || continue; [ "$_q" = "$bg" ] && continue; [ "$_q" = "$ppid" ] && continue; [ "$_q" = "$childpid" ] && continue; printf '%s' "$_q"; break; done < "$C/pids" 2>/dev/null); [ -n "$fakepid" ] && break; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
  bg_record "$fakepid"
  check "term stubborn: child seen" '[ -n "$childpid" ] && [ -n "$fakepid" ]' "$C/out"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  quick=0; t0=$SECONDS
  while :; do if [ -e "$C/out.exit" ]; then quick=1; break; fi; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
  if [ "$quick" != 1 ] || ! kill -0 "$bg" 2>/dev/null; then
    if [ -n "$fakepid" ]; then for _hc in $(/usr/bin/pgrep -P "$fakepid" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$fakepid" 2>/dev/null; fi
    if [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
    if [ -n "$ppid" ]; then kill -TERM "$ppid" 2>/dev/null; fi
    _wall_wait_bg "$bg" 3
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    gone=0; if _wall_wait_bg "$fakepid" 15; then gone=1; fi
    if [ "$gone" = 0 ] && [ -n "$fakepid" ]; then kill -KILL "$fakepid" 2>/dev/null; fi
    check "term stubborn: .exit within 20s of TERM" '[ "$quick" = 1 ]' "$C/out"
    check "term stubborn: .exit 143 within 20s" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
    check "term stubborn: reason killed signal TERM rc 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$rc" = 143 ]' "$C/out"
    check "term stubborn: fake gone" '[ "$gone" = 1 ]' "$C/out"
    set +m
    return 0
  fi
  check "term stubborn: .exit within 20s of TERM" '[ "$quick" = 1 ]' "$C/out"
  t0=$SECONDS
  while :; do [ -e "$C/out.exit" ] && break; [ $((SECONDS-t0)) -ge 20 ] && break; sleep 0.2; done
  if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then kill -TERM "$ppid" 2>/dev/null; fi
  _wall_wait_bg "$bg" 3
  if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  wait "$bg" 2>/dev/null; rc=$?
  set +m
  gone=0; if _wall_wait_bg "$fakepid" 15; then gone=1; fi
  if [ "$gone" = 0 ] && [ -n "$fakepid" ]; then kill -KILL "$fakepid" 2>/dev/null; fi
  check "term stubborn: .exit 143 within 20s" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term stubborn: reason killed signal TERM rc 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$rc" = 143 ]' "$C/out"
  check "term stubborn: fake gone" '[ "$gone" = 1 ]' "$C/out"
}

# _stubborn_child_pids OUTPREFIX BG PIDSFILE LOOPS
# Poll .stop for pirun child/pid and the pids file for the fake pid; set
# globals childpid, ppid, fakepid. BG is the runp background pid.
# The fake pid comes from what the fake wrote to PIDSFILE (skipping BG,
# ppid and childpid); never take the last pids line as the child.
# Wall-clock poll helpers for the slow-host killers (r6-11). A bound expressed
# as a sleep count stretches on a slow host (each iteration forks sleep), so
# the deadline is $SECONDS with the same seconds the count claimed; on a miss
# the caller prints its FAIL checks, kills only the pids it recorded, and
# returns at once instead of waiting the mutated run out. _wall_wait_bg PID
# SECS: 0 when PID is gone within SECS wall seconds. _wall_stop_bg PREFIX BG
# [EXTRA...]: TERM the pirun pid recorded in PREFIX.stop (else BG), wait at
# most 3 s wall, KILL BG, wait; EXTRA pids are KILLed first (recorded pids
# only, e.g. a fake pi the mutant leaves behind); it leaves the waited
# status in WALL_RC. _wall_wait_bg with an empty pid is already gone.
_wall_wait_bg() { # _wall_wait_bg BG SECS
  local _bg=$1 _secs=$2 _t0=$SECONDS
  while kill -0 "$_bg" 2>/dev/null; do
    [ $((SECONDS-_t0)) -ge "$_secs" ] && return 1
    sleep 0.2
  done
  return 0
}
_wall_stop_bg() { # _wall_stop_bg PREFIX BG [EXTRA...]
  # TERM the recorded pirun pid (else BG), wait at most 3 s wall, then KILL
  # the recorded roots (BG, the pirun pid, EXTRA) and their live descendants
  # (pgrep -P only, this case's own tree) and wait. Killing the descendants
  # matters: a leaked gate-wait sleep inherits the case pipe, so the case
  # command substitution would otherwise block on pipe EOF until it exits.
  local _pfx=$1 _bg=$2 _pp="" _x="" _t0 _roots="" _desc="" _q="" _c=""
  shift 2
  for _x in "$@"; do case $_x in ''|*[!0-9]*) continue;; esac; kill -KILL "$_x" 2>/dev/null; _roots="$_roots $_x"; done
  _pp=$(field "$_pfx" pid 2>/dev/null)
  case $_pp in ''|*[!0-9]*) _pp=;; esac
  bg_record "$_pp"
  if [ -n "$_pp" ]; then kill -TERM "$_pp" 2>/dev/null; else kill -TERM "$_bg" 2>/dev/null; fi
  _t0=$SECONDS
  while kill -0 "$_bg" 2>/dev/null && [ $((SECONDS-_t0)) -lt 3 ]; do sleep 0.2; done
  _roots="$_bg $_pp $_roots"
  _desc="$_roots"
  _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt 3 ]; do
    _next=""
    for _q in $_desc; do for _c in $(/usr/bin/pgrep -P "$_q" 2>/dev/null); do case " $_next " in *" $_c "*) continue;; esac; _next="$_next $_c"; done; done
    [ -z "$_next" ] && break
    _desc="$_desc $_next"
  done
  for _x in $_desc; do case $_x in ''|*[!0-9]*) continue;; esac; kill -KILL "$_x" 2>/dev/null; done
  if kill -0 "$_bg" 2>/dev/null; then kill -KILL "$_bg" 2>/dev/null; fi
  wait "$_bg" 2>/dev/null; WALL_RC=$?
  return 0
}

_stubborn_child_pids() {
  local _out=$1 _bg=$2 _pids=$3 _loops=$4 _i _q
  childpid=; _i=0
  while [ $_i -lt "$_loops" ]; do childpid=$(field "$_out" child); [ -n "$childpid" ] && [ "$childpid" != 0 ] && break; sleep 0.2; _i=$((_i+1)); done
  [ -n "$childpid" ] && echo "$childpid" >> "$_pids"
  ppid=$(field "$_out" pid); [ -n "$ppid" ] && echo "$ppid" >> "$_pids"
  fakepid=
  _i=0; while [ $_i -lt 100 ]; do fakepid=$(while read -r _q; do [ -n "$_q" ] || continue; [ "$_q" = "$_bg" ] && continue; [ "$_q" = "$ppid" ] && continue; [ "$_q" = "$childpid" ] && continue; printf '%s' "$_q"; break; done < "$_pids" 2>/dev/null); [ -n "$fakepid" ] && break; sleep 0.2; _i=$((_i+1)); done
  [ -n "$fakepid" ] && echo "$fakepid" >> "$_pids"
}

t_timeout_timing_stubborn_child_killed() {
  # Wall-clock 40 s bound pins the -k 30 grace for TO=2 (2 + 30 + slack):
  # a mutant -k 45 (2 + 45 + slack > 40 s) fails the exited check. The
  # deadline is wall clock, not a sleep count, so a slow host cannot stretch
  # it; on a miss the case prints its FAIL checks at once, kills only the
  # recorded pids, and returns well under the gate alarm.
  local bg rc i childpid fakepid gone ppid exited t0
  runp --out "$C/out" --timeout 2 --prompt termignore >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  _stubborn_child_pids "$C/out" "$bg" "$C/pids" 50
  t0=$SECONDS
  exited=0
  while :; do
    if [ -e "$C/out.exit" ] && ! kill -0 "$bg" 2>/dev/null; then exited=1; break; fi
    if [ $((SECONDS-t0)) -ge 40 ]; then break; fi
    sleep 0.2
  done
  if [ $exited = 0 ]; then
    check "timeout stubborn: fake pid seen" '[ -n "$fakepid" ]' "$C/out"
    check "timeout stubborn: exited within 40s bound" '[ "$exited" = 1 ]' "$C/out"
    check "timeout stubborn: .exit 137 reason timeout" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && [ "$(field $C/out reason)" = timeout ] && [ "$rc" = 137 ]' "$C/out"
    check "timeout stubborn: fake gone" '[ "$gone" = 1 ]' "$C/out"
    # fast failure return: kill only pids this case recorded (bg, ppid,
    # childpid, fakepid), never by name; bounded wall-clock waits only.
    if [ -n "$fakepid" ]; then kill -KILL "$fakepid" 2>/dev/null; fi
    if [ -n "$childpid" ]; then kill -KILL "$childpid" 2>/dev/null; fi
    if [ -n "$ppid" ]; then kill -TERM "$ppid" 2>/dev/null; fi
    t0=$SECONDS
    while kill -0 "$bg" 2>/dev/null && [ $((SECONDS-t0)) -lt 3 ]; do sleep 0.2; done
    if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
    wait "$bg" 2>/dev/null; rc=$?
    return 0
  fi
  wait "$bg" 2>/dev/null; rc=$?
  gone=0; t0=$SECONDS
  while :; do
    if [ -z "$fakepid" ] || ! kill -0 "$fakepid" 2>/dev/null; then gone=1; break; fi
    if [ $((SECONDS-t0)) -ge 10 ]; then break; fi
    sleep 0.2
  done
  if [ "$gone" = 0 ] && [ -n "$fakepid" ]; then kill -KILL "$fakepid" 2>/dev/null; fi
  check "timeout stubborn: fake pid seen" '[ -n "$fakepid" ]' "$C/out"
  check "timeout stubborn: exited within 40s bound" '[ "$exited" = 1 ]' "$C/out"
  check "timeout stubborn: .exit 137 reason timeout" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && [ "$(field $C/out reason)" = timeout ] && [ "$rc" = 137 ]' "$C/out"
  check "timeout stubborn: fake gone" '[ "$gone" = 1 ]' "$C/out"
}

t_model_header_kept() {
  local rc
  printf 'model=x effort=high\n' > "$C/out.model"
  runp --out "$C/out" --prompt finish; rc=$?
  check "model header: first line kept rc 0" '[ "$rc" = 0 ] && [ "$(head -1 $C/out.model 2>/dev/null)" = "model=x effort=high" ]' "$C/out"
  check "model header: exactly one slot line" '[ "$(grep -c "^slot" $C/out.model 2>/dev/null)" = 1 ]' "$C/out"
  printf 'model=x effort=high\n' > "$C/out2.model"
  echo 0 > "$FAKECOUNT"; rm -f "$FAKECOUNT.mode"
  runp --out "$C/out2" --prompt flaky --retry-on '"finalError":"503' --tries 2 --backoff 1; rc=$?
  check "model header retry: first line kept rc 0" '[ "$rc" = 0 ] && [ "$(head -1 $C/out2.model 2>/dev/null)" = "model=x effort=high" ]' "$C/out2"
  check "model header retry: two? slot lines counted" '[ "$(grep -c "^slot" $C/out2.model 2>/dev/null)" -ge 1 ]' "$C/out2"
  # retry run appends one slot line per try; assert header still first and at least 2 slot lines
  check "model header retry: at least two slot lines" '[ "$(grep -c "^slot" $C/out2.model 2>/dev/null)" -ge 2 ]' "$C/out2"
}

t_retry_timing_backoff_doubles() {
  local rc
  runp --out "$C/out" --prompt down --retry-on '"finalError":"503' --tries 3 --backoff 1; rc=$?
  check "backoff doubles: rc 1" '[ "$rc" = 1 ]' "$C/out"
  check "backoff doubles: retry in 1s" 'grep -q "retry in 1s" "$C/out.model" 2>/dev/null' "$C/out"
  check "backoff doubles: retry in 2s" 'grep -q "retry in 2s" "$C/out.model" 2>/dev/null' "$C/out"
}

t_record_pid_exit_fields() {
  local rc bg wrc
  runp --out "$C/out" --prompt finish; rc=$?
  check "record fields fg: exit 0" '[ "$rc" = 0 ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
  check "record fields fg: pid all digits" 'case "$(field $C/out pid)" in ""|*[!0-9]*) false;; *) true;; esac' "$C/out"
  if _sandbox_ok; then
    "$PIRUN" --out "$C/out2" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt fail >"$C/run.log" 2>&1 &
  else
    PATH="$_libdir/testbin:$PATH" "$PIRUN" --out "$C/out2" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt fail >"$C/run.log" 2>&1 &
  fi
  bg=$!; bg_record "$bg"
  wait "$bg" 2>/dev/null; wrc=$?
  check "record fields bg: pid equals bg pid" '[ "$(field $C/out2 pid)" = "$bg" ]' "$C/out2"
  check "record fields bg: exit equals waited status and .exit" '[ "$(field $C/out2 exit)" = "$wrc" ] && [ "$(field $C/out2 exit)" = "$(cat $C/out2.exit 2>/dev/null)" ] && [ -n "$wrc" ]' "$C/out2"
}

t_retry_nonmatching_not_retried() {
  local rc
  runp --out "$C/out" --prompt down --retry-on 'nomatch-ere' --tries 3 --backoff 1; rc=$?
  check "nonmatching: tries 1" '[ "$(field $C/out tries)" = 1 ]' "$C/out"
  check "nonmatching: exit 1" '[ "$rc" = 1 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 1 ]' "$C/out"
  check "nonmatching: no try1 archive" '[ ! -e "$C/out.try1.events.jsonl" ]' "$C/out"
  check "nonmatching: events non-empty" '[ -s "$C/out.events.jsonl" ]' "$C/out"
}

t_contract_lane_style_args() {
  # Characterization case (retrospective coverage, not a red/green cycle):
  # the lane launchers call pirun with the whole argument shape at once
  # (multi-line --prompt "$(cat BRIEF)", --report, --retry-on/--tries/
  # --backoff together and `-- --freehand`). This pins that contract
  # against the fake pi; the behaviour already exists in pirun.sh, so
  # load-bearing proof is by mutant (see tdd/mutants/contract-*.patch),
  # not by a failing run on unmodified pirun.
  local rc
  # Brief: first line starts with -, second with @, contains a double
  # quote, a single quote and a literal $HOME, a blank line before the
  # last line and a trailing blank line at EOF; last word is flaky.
  printf '%s\n' '- lane "brief" with $HOME literal and a single'\''quote' '@second line' 'third body line' '' 'closing word flaky' '' > "$C/brief.md"
  printf 'import sys\nprint("contract-report", sum(1 for _ in open(sys.argv[1])), "events")\n' > "$C/extract.py"
  # Expected stdin, byte for byte: "$(cat brief.md)" strips the trailing
  # blank line (all trailing newlines), pirun's <<< "$P" adds exactly one
  # newline, and the fake stores stdin verbatim in $FAKELOG.stdin (its
  # one-trailing-newline strip applies only to its internal mode word).
  printf '%s' "$(cat "$C/brief.md")" > "$C/expected-stdin"
  printf '\n' >> "$C/expected-stdin"
  grep -v '^$' "$C/brief.md" > "$C/brief-nonblank.txt"
  # unset ambient PI_FREEHAND so the env check proves pirun sets it (lane shells export it)
  ( unset PI_FREEHAND; FAKELOG="$C/argv" FAKECOUNT="$C/count" runp --out "$C/L" --report "$C/extract.py" --retry-on '"finalError":"503' --tries 4 --backoff 1 --prompt "$(cat "$C/brief.md")" -- --freehand >/dev/null 2>&1 ); rc=$?
  check "contract lane: rc 0 .exit 0 record exit 0" '[ $rc = 0 ] && [ "$(cat $C/L.exit 2>/dev/null)" = 0 ] && [ "$(field $C/L exit)" = 0 ]' "$C/L"
  check "contract lane: tries 2 after fake 503" '[ "$(field $C/L tries)" = 2 ]' "$C/L"
  check "contract lane: last try stdin byte-exact brief" 'cmp -s "$C/expected-stdin" "$FAKELOG.stdin"' "$C/L"
  check "contract lane: no --freehand or brief line in argv" '[ -f "$FAKELOG.args" ] && ! grep -qxF -- "--freehand" "$FAKELOG.args" && ! grep -qF -f "$C/brief-nonblank.txt" -- "$FAKELOG.args"' "$C/L"
  check "contract lane: env exactly PI_FREEHAND=1" '[ "$(cat $FAKELOG.env 2>/dev/null)" = PI_FREEHAND=1 ]' "$C/L"
  check "contract lane: report marker in L.report.md" 'grep -Eq "^contract-report [0-9]+ events$" "$C/L.report.md" 2>/dev/null' "$C/L"
  check "contract lane: try1 events archived" '[ -s "$C/L.try1.events.jsonl" ] && grep -q "503" "$C/L.try1.events.jsonl"' "$C/L"
}


t_env_freehand_inherited_unset() {
  local rc envcontent
  PI_FREEHAND=1 runp --prompt finish; rc=$?
  envcontent=$(cat "$FAKELOG.env" 2>/dev/null)
  check "freehand inherited: rc0 without --freehand" '[ $rc = 0 ]' "$C/out"
  check "freehand inherited: no PI_FREEHAND=1 in pi env" '! grep -qx "PI_FREEHAND=1" "$FAKELOG.env" 2>/dev/null && [ "$envcontent" != "PI_FREEHAND=1" ]' "$C/out"
  runp --out "$C/out2" --prompt finish -- --freehand; rc=$?
  envcontent=$(cat "$FAKELOG.env" 2>/dev/null)
  check "freehand inherited: --freehand rc0" '[ $rc = 0 ]' "$C/out2"
  check "freehand inherited: PI_FREEHAND=1 reaches pi with --freehand" '[ "$envcontent" = "PI_FREEHAND=1" ]' "$C/out2"
}

t_path_relative_invocation_keeps_shim() {
  local rc rel pirundir parentdir base shimdir firstpath rerr
  pirundir=$(cd "$(dirname "$PIRUN")" && pwd -P)
  parentdir=$(dirname "$pirundir")
  base=$(basename "$pirundir")
  rel=./$base/pirun.sh
  shimdir=$pirundir/shim
  (
    cd "$parentdir" || exit 99
    unset PIHEAVYPATH
    PIRUN=$rel runp --prompt finish > "$C/run.stdout" 2> "$C/run.err"
    printf '%s\n' "$?" > "$C/run.rc"
  )
  rc=$(cat "$C/run.rc" 2>/dev/null)
  rerr=$(cat "$C/run.err" 2>/dev/null)
  firstpath=$(head -1 "$FAKELOG.path" 2>/dev/null)
  case $firstpath in *:*)
    firstpath=${firstpath%%:*};;
  esac
  check "relative invoked: rc0" '[ "$rc" = 0 ]' "$C/out"
  check "relative invoked: run.err has no No such file" '! printf "%s" "$rerr" | grep -q "No such file"' "$C/out"
  check "relative invoked: first PATH entry is shim dir" '[ "$firstpath" = "$shimdir" ]' "$C/out"
}

t_usage_hold_zero_rejected() {
  local bg rc exited err reason
  runp --hold-on 503 --hold 0 --max-hold 5 --prompt down > "$C/run0.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0
  if _wait_bg "$bg" 100; then exited=1; fi
  if [ "$exited" != 1 ]; then _stop_bg "$C/out" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$exited" = 1 ] || rc=999
  reason=$(field "$C/out" reason)
  err=$(cat "$C/out.stderr" 2>/dev/null)
  check "hold0: exited within 20s bound" '[ "$exited" = 1 ]' "$C/out"
  check "hold0: rc 2" '[ $rc = 2 ]' "$C/out"
  check "hold0: .exit is 2" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ]' "$C/out"
  check "hold0: reason launch-failed" '[ "$reason" = launch-failed ]' "$C/out"
  check "hold0: stderr names --hold" 'printf "%s" "$err" | grep -q -- "--hold"' "$C/out"
  runp --out "$C/out2" --hold-on 503 --hold 1 --max-hold 5 --prompt down > "$C/run1.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0
  if _wait_bg "$bg" 100; then exited=1; fi
  if [ "$exited" != 1 ]; then _stop_bg "$C/out2" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$exited" = 1 ] || rc=999
  check "hold1: exited within 20s bound" '[ "$exited" = 1 ]' "$C/out2"
  check "hold1: rc 75" '[ $rc = 75 ]' "$C/out2"
  check "hold1: reason capacity-exhausted" '[ "$(field $C/out2 reason)" = capacity-exhausted ]' "$C/out2"
}

t_doc_hold_at_least_one() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hline rline
  rline=$(grep -F '| `--hold SECS`' "$readme" 2>/dev/null | head -1)
  hline=$(grep -- "--hold SECS" "$pirun" 2>/dev/null | head -1)
  if [ -z "$hline" ]; then hline=$(grep -i "hold --hold\|--hold SECS\|hold SECS" "$pirun" 2>/dev/null | head -1); fi
  check "doc hold>=1: README --hold row says at least 1" 'printf "%s" "$rline" | grep -qE "at least 1|>= 1"' ""
  check "doc hold>=1: pirun header --hold says at least 1" 'printf "%s" "$hline" | grep -qE "at least 1|>= 1"' ""
  return 0
}

t_hold_timing_past_reset_counts_hold() {
  local bg rc exited started ended_s elapsed reason held holds
  cat > "$C/pastpi.sh" <<'EOPAST'
#!/bin/bash
printf '%s\n' '{"type":"auto_retry_end","success":false,"finalError":"429: quota exhausted. Your usage window resets at 2020-01-01T00:00:00Z."}'
exit 1
EOPAST
  chmod +x "$C/pastpi.sh"
  started=$(date +%s)
  runp --pi "$C/pastpi.sh" --hold-on 429 --hold-pad 0 --hold 1 --max-hold 3 --tries 3 --timeout 60 --prompt x > "$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0
  if _wait_bg "$bg" 100; then exited=1; fi
  if [ "$exited" != 1 ]; then _stop_bg "$C/out" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$exited" = 1 ] || rc=999
  ended_s=$(date +%s); elapsed=$((ended_s-started))
  reason=$(field "$C/out" reason); held=$(field "$C/out" held_secs); holds=$(field "$C/out" holds)
  check "past reset: exited within 20s" '[ "$exited" = 1 ] && [ $elapsed -le 20 ]' "$C/out"
  check "past reset: rc 75" '[ $rc = 75 ]' "$C/out"
  check "past reset: reason quota/capacity-exhausted" '[ "$reason" = quota-exhausted ] || [ "$reason" = capacity-exhausted ]' "$C/out"
  check "past reset: held_secs at least 1" '[ -n "$held" ] && [ "$held" -ge 1 ]' "$C/out"
  check "past reset: holds at most 4" '[ -n "$holds" ] && [ "$holds" -le 4 ]' "$C/out"
}

t_doc_past_reset_holds_one() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh
  check "doc past reset: README says past reset holds 1" 'grep -qiE "reset.*already past|already past.*1 s|past.*holds 1" "$readme" || grep -qi "already past" "$readme"' ""
  check "doc past reset: pirun header says past reset holds 1" 'grep -qiE "reset.*already past|already past.*1 s|past.*holds 1" "$pirun" || grep -qi "already past" "$pirun"' ""
  return 0
}

t_usage_parse_error_inherited_queued() {
  local rc err1 err2
  err1=$(QUEUED=1 runp --bogus x --prompt finish 2>&1 >/dev/null); rc=$?
  local rc1=$rc
  err2=$(QUEUED=1 "$PIRUN" --bogus x 2>&1 >/dev/null); rc=$?
  local rc2=$rc
  check "queued inherited: runp rc 2" '[ $rc1 = 2 ]' ""
  check "queued inherited: runp stderr no command not found" '! printf "%s" "$err1" | grep -q "command not found"' ""
  check "queued inherited: direct rc 2" '[ $rc2 = 2 ]' ""
  check "queued inherited: direct stderr no command not found" '! printf "%s" "$err2" | grep -q "command not found"' ""
}

t_usage_parse_error_reused_out_records_exit() {
  local rc err1 err2
  runp --prompt finish; rc=$?
  check "reused parse: first run rc0" '[ $rc = 0 ]' "$C/out"
  err1=$(runp --timeout --prompt finish 2>&1 >/dev/null); rc=$?
  check "reused parse1: rc 2" '[ $rc = 2 ]' "$C/out"
  check "reused parse1: .exit 2" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ]' "$C/out"
  check "reused parse1: reason launch-failed" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "reused parse1: lock gone" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "reused parse1: .stderr names finish" 'grep -q "finish" "$C/out.stderr" 2>/dev/null' "$C/out"
  check "reused parse1: stderr output names finish or needs a value" 'printf "%s" "$err1" | grep -qE "finish|needs a value"' "$C/out"
  err2=$(runp --bogus x 2>&1 >/dev/null); rc=$?
  check "reused parse2: rc 2" '[ $rc = 2 ]' "$C/out"
  check "reused parse2: .exit 2" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ]' "$C/out"
  check "reused parse2: reason launch-failed" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "reused parse2: lock gone" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "reused parse2: .stderr names --bogus" 'grep -q -- "--bogus" "$C/out.stderr" 2>/dev/null' "$C/out"
}

t_usage_no_out_env_note_stderr_only() {
  # r6-12 cycle 1 RED (ela/F-P1-1): with no --out, a bad default-group env
  # var (PIREPORTTO=abc) on a usage failure must leave the cwd untouched
  # (no .model or other PREFIX file) and put the note on stderr instead.
  # On HEAD the unguarded append to "$OUT.model" creates ./.model.
  # Control: the same bad var with --out still notes in PREFIX.model once.
  local rc=0 before="" after="" scratch="" err=""
  scratch="$C/noout-scratch"
  mkdir -p "${scratch:?}"
  : > "${scratch:?}/seed.txt"
  before=$(cd "${scratch:?}" && ls -A1 | sort)
  ( cd "${scratch:?}" && PIREPORTTO=abc "$PIRUN" >"$C/noout-run.out" 2>"$C/noout-run.err" ); rc=$?
  after=$(cd "${scratch:?}" && ls -A1 | sort)
  err=$(cat "$C/noout-run.err" 2>/dev/null)
  check "no-out envnote: rc 2" '[ $rc = 2 ]' ""
  check "no-out envnote: stderr carries the default-group note" 'printf "%s" "$err" | grep -q "PIREPORTTO=abc is not a whole number of at most 9 digits: using 300 "' ""
  check "no-out envnote: stderr carries the usage message" 'printf "%s" "$err" | grep -q "missing a required option"' ""
  check "no-out envnote: cwd gains no new files (no .model)" '[ "$before" = "$after" ] && [ ! -e "${scratch:?}/.model" ]' ""
  check "no-out envnote: seed file untouched" '[ -f "${scratch:?}/seed.txt" ] && [ ! -s "${scratch:?}/seed.txt" ]' ""
  ( export PIREPORTTO=abc; runp --out "$C/without" --prompt finish >"$C/without.log" 2>&1 ); rc=$?
  check "no-out envnote control: --out rc 0" '[ $rc = 0 ]' "$C/without"
  check "no-out envnote control: note in PREFIX.model exactly once" '[ "$(grep -c "^PIREPORTTO=abc is not a whole number of at most 9 digits: using 300 " "$C/without.model" 2>/dev/null || true)" = 1 ]' "$C/without"
  check "no-out envnote control: no note on stderr" '! grep -q "PIREPORTTO=abc is not a whole" "$C/without.log" 2>/dev/null' "$C/without"
  return 0
}

t_signal_timing_term_before_traps() {
  local bg rc i seen
  mkdir -p "$C/shim"
  cat > "$C/shim/mkdir" <<'EOS7'
#!/bin/bash
if [ $# -eq 2 ] && [ "$1" = "-p" ] && [ "$2" = "${PISTATE:-}" ] && [ ! -e "$FAKECOUNT.mkdone" ]; then
  trap '' TERM
  : > "$FAKECOUNT.mkstarted"
  : > "$FAKECOUNT.mkdone"
  sleep 3
fi
exec /bin/mkdir "$@"
EOS7
  chmod +x "$C/shim/mkdir"
  # shim needs case paths: bake them (PISTATE env passes through runp? pirun resolves abs; env PISTATE absolute already)
  rm -f "$FAKECOUNT.mkstarted" "$FAKECOUNT.mkdone"
  set -m
  PATH="$C/shim:$PATH" runp --prompt finish > "$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; seen=0
  while [ $i -lt 50 ]; do
    if [ -e "$FAKECOUNT.mkstarted" ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "term before traps: mkdir shim seen" '[ "$seen" = 1 ]' "$C/out"
  kill -TERM -- -"$bg" 2>/dev/null
  set +m
  i=0
  while [ $i -lt 50 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  if [ ! -e "$C/out.exit" ] && [ -n "$rc" ]; then rc=$(cat "$C/out.exit" 2>/dev/null); fi
  check "term before traps: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term before traps: reason killed" '[ "$(field $C/out reason)" = killed ]' "$C/out"
  check "term before traps: lock gone" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "term before traps: pirun rc 143" '[ $rc = 143 ]' "$C/out"
}

t_env_zero_pool_wait_clamped() {
  # r6-7 cycle 3 RED: the below-1 clamps for PIPOOLSTART, PIPOOLMAX and
  # PIWAIT (pirun.sh ~:826-828, README env table) have no check. Observable
  # through .model pool-wait lines (cap=<n>) and a start that only happens
  # at the clamped value, never through a bare finish (a clamped-to-0
  # mutant would also finish when the pool is empty). Method (gatewait
  # pool row): seed one live same-pool slot held by a recorded sleeper,
  # seed an idle pool state file (last_seen 7200s ago, past the
  # 3600s PIPOOLIDLE, so the cap resets to PIPOOLSTART each pass: a
  # plain cap=1 seed would mask a PIPOOLSTART=0 clamp mutant), run
  # with the zero var in the
  # background, wait for the "pool wait ... cap=1" line and the absence
  # of exit/slot, then release the holder and require rc 0 finished.
  # For PIPOOLMAX=0 the documented clamp is "below PIPOOLSTART becomes
  # PIPOOLSTART", so PIPOOLSTART=1 gives cap=1 as well; PISCAP never
  # changes because pstate_read replaces a 0 cap with PIPOOLSTART.
  # r6-11: every wait is a wall-clock deadline ($SECONDS) with the same
  # seconds the old sleep counts claimed (75x0.2=15 s seen-wait, _wait_bg
  # 100x0.2=20 s finish-wait), and the seen-wait also breaks on the wrong
  # cap=0 line, a second slot, or an exit: each is the mutant's wrong
  # behaviour seen early, so the case fails fast under the gate alarm
  # instead of waiting the pool out. On a miss the case prints its checks,
  # kills only the pids it recorded, and returns at once.
  local bg="" rc=0 holder="" seen=0 wrong=0 t0=0
  # --- PIPOOLSTART=0 clamps to 1 ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  mkdir -p "${PISTATE:?}/pools" "${PISLOTS:?}"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'codex_m1\n' > "${PISLOTS:?}/s1/pool"
  printf '1 %s 0 %s\n' "$(date +%s)" "$(( $(date +%s) - 7200 ))" > "${PISTATE:?}/pools/codex_m1"
  ( export PIPOOLSTART=0 PIWAIT=1; runp --out "$C/ostart" --prompt finish >"$C/run-start.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  seen=0; wrong=0; t0=$SECONDS
  while :; do
    if grep -q "pool wait codex_m1 cap=1" "$C/ostart.model" 2>/dev/null; then seen=1; break; fi
    if grep -q "pool wait codex_m1 cap=0" "$C/ostart.model" 2>/dev/null; then wrong=1; break; fi
    if [ -d "${PISLOTS:?}/s2" ] || [ -e "$C/ostart.exit" ]; then wrong=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    [ $((SECONDS-t0)) -ge 15 ] && break
    sleep 0.2
  done
  echo "     poolstart0: seen=$seen wrong=$wrong model=$(cat "$C/ostart.model" 2>/dev/null | tr '\n' '|') exit=$(cat "$C/ostart.exit" 2>/dev/null)"
  check "zero pool/wait: PIPOOLSTART=0 waits at cap=1 (clamped to 1)" '[ "$seen" = 1 ]' "$C/ostart"
  check "zero pool/wait: PIPOOLSTART=0 no exit while pool full" '[ ! -e "$C/ostart.exit" ]' "$C/ostart"
  check "zero pool/wait: PIPOOLSTART=0 no second slot while waiting" '[ ! -d "${PISLOTS:?}/s2" ]' "$C/ostart"
  if [ "$seen" != 1 ]; then
    for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
    bg_record "$(field "$C/ostart" pid 2>/dev/null)"
    _wall_stop_bg "$C/ostart" "$bg"
    check "zero pool/wait: PIPOOLSTART=0 finishes rc0 after holder released" 'false' "$C/ostart"
    rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
    return 0
  fi
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
  if _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/ostart" "$bg"; rc=999; fi
  check "zero pool/wait: PIPOOLSTART=0 finishes rc0 after holder released" '[ $rc = 0 ] && [ "$(field $C/ostart reason)" = finished ]' "$C/ostart"
  rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
  # --- PIPOOLMAX=0 clamps to PIPOOLSTART (=1 here) ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  mkdir -p "${PISTATE:?}/pools" "${PISLOTS:?}"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'codex_m1\n' > "${PISLOTS:?}/s1/pool"
  printf '1 %s 0 %s\n' "$(date +%s)" "$(( $(date +%s) - 7200 ))" > "${PISTATE:?}/pools/codex_m1"
  ( export PIPOOLSTART=1 PIPOOLMAX=0 PIWAIT=1; runp --out "$C/omax" --prompt finish >"$C/run-max.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  seen=0; wrong=0; t0=$SECONDS
  while :; do
    if grep -q "pool wait codex_m1 cap=1" "$C/omax.model" 2>/dev/null; then seen=1; break; fi
    if grep -q "pool wait codex_m1 cap=0" "$C/omax.model" 2>/dev/null; then wrong=1; break; fi
    if [ -d "${PISLOTS:?}/s2" ] || [ -e "$C/omax.exit" ]; then wrong=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    [ $((SECONDS-t0)) -ge 15 ] && break
    sleep 0.2
  done
  echo "     poolmax0: seen=$seen wrong=$wrong model=$(cat "$C/omax.model" 2>/dev/null | tr '\n' '|') exit=$(cat "$C/omax.exit" 2>/dev/null)"
  check "zero pool/wait: PIPOOLMAX=0 waits at cap=1 (below start becomes start)" '[ "$seen" = 1 ]' "$C/omax"
  check "zero pool/wait: PIPOOLMAX=0 no exit while pool full" '[ ! -e "$C/omax.exit" ]' "$C/omax"
  check "zero pool/wait: PIPOOLMAX=0 no second slot while waiting" '[ ! -d "${PISLOTS:?}/s2" ]' "$C/omax"
  if [ "$seen" != 1 ]; then
    for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
    bg_record "$(field "$C/omax" pid 2>/dev/null)"
    _wall_stop_bg "$C/omax" "$bg"
    check "zero pool/wait: PIPOOLMAX=0 finishes rc0 after holder released" 'false' "$C/omax"
    rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
    return 0
  fi
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
  if _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/omax" "$bg"; rc=999; fi
  check "zero pool/wait: PIPOOLMAX=0 finishes rc0 after holder released" '[ $rc = 0 ] && [ "$(field $C/omax reason)" = finished ]' "$C/omax"
  rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
  # --- PIWAIT=0 clamps to 1: a plain finish still finishes (the clamp
  # cannot park), and a pool-full wait re-polls every ~1s so the
  # "pool wait cap=1" line appears promptly. A clamped-to-0 mutant
  # (sleep 0 tight loop) or an unclamped park is caught by the bounded
  # wait: the run must finish rc0 within 20s of the holder release. ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  mkdir -p "${PISTATE:?}/pools" "${PISLOTS:?}"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'codex_m1\n' > "${PISLOTS:?}/s1/pool"
  printf '1 %s 0 %s\n' "$(date +%s)" "$(( $(date +%s) - 7200 ))" > "${PISTATE:?}/pools/codex_m1"
  ( export PIPOOLSTART=1 PIWAIT=0; runp --out "$C/owait" --prompt finish >"$C/run-wait.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  seen=0; wrong=0; t0=$SECONDS
  while :; do
    if grep -q "pool wait codex_m1 cap=1" "$C/owait.model" 2>/dev/null; then seen=1; break; fi
    if grep -q "pool wait codex_m1 cap=0" "$C/owait.model" 2>/dev/null; then wrong=1; break; fi
    if [ -d "${PISLOTS:?}/s2" ] || [ -e "$C/owait.exit" ]; then wrong=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    [ $((SECONDS-t0)) -ge 15 ] && break
    sleep 0.2
  done
  echo "     piwait0: seen=$seen wrong=$wrong model=$(cat "$C/owait.model" 2>/dev/null | tr '\n' '|') exit=$(cat "$C/owait.exit" 2>/dev/null)"
  check "zero pool/wait: PIWAIT=0 pool-full wait logs cap=1 promptly" '[ "$seen" = 1 ]' "$C/owait"
  check "zero pool/wait: PIWAIT=0 no exit while pool full" '[ ! -e "$C/owait.exit" ]' "$C/owait"
  if [ "$seen" != 1 ]; then
    for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
    bg_record "$(field "$C/owait" pid 2>/dev/null)"
    _wall_stop_bg "$C/owait" "$bg"
    check "zero pool/wait: PIWAIT=0 finishes rc0 after holder released" 'false' "$C/owait"
    rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
    return 0
  fi
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null; holder=""
  if _wall_wait_bg "$bg" 20; then wait "$bg" 2>/dev/null; rc=$?; else _wall_stop_bg "$C/owait" "$bg"; rc=999; fi
  check "zero pool/wait: PIWAIT=0 finishes rc0 after holder released" '[ $rc = 0 ] && [ "$(field $C/owait reason)" = finished ]' "$C/owait"
  rm -rf "${PISLOTS:?}/s1" "${PISTATE:?}/pools/codex_m1"
  return 0
}

t_env_zero_limits_clamped() {
  local bg rc exited
  PISTARTS=0 runp --prompt finish > "$C/run1.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0
  if _wait_bg "$bg" 50; then exited=1; fi
  if [ "$exited" != 1 ]; then _stop_bg "$C/out" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$exited" = 1 ] || rc=999
  check "zero limits: PISTARTS=0 finishes rc0" '[ "$exited" = 1 ] && [ $rc = 0 ]' "$C/out"
  check "zero limits: PISTARTS=0 reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  PIHARDCAP=0 runp --out "$C/out2" --prompt finish > "$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  exited=0
  if _wait_bg "$bg" 50; then exited=1; fi
  if [ "$exited" != 1 ]; then _stop_bg "$C/out2" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$exited" = 1 ] || rc=999
  check "zero limits: PIHARDCAP=0 finishes rc0" '[ "$exited" = 1 ] && [ $rc = 0 ]' "$C/out2"
  check "zero limits: PIHARDCAP=0 reason finished" '[ "$(field $C/out2 reason)" = finished ]' "$C/out2"
}

# r5n cycle 1 (characterization, then refactor): the refuse-group vars
# other than PIHARDCAP already refuse a non-whole-number value with rc 2
# and a stderr line naming the var, and a leading-zero value runs (rc 0).
# This passes on HEAD and must stay green after the parses move onto one
# validator. Good values carry a leading zero to prove base-10 parsing but
# are harmless per var (see TDD.md): PICPUHI=099 stays above the fake 10%
# CPU, PICPULO=019 stays above it too, PIPOOLMAX=09, PIWAIT/PIPOOLSTEP/
# PIPOOLIDLE/PICPUWIN/PICPUSTEP=08 only set intervals/windows, PISTARTS=08
# still allows 8 starts per PICPUSTEP. Good runs go in the background with
# a bounded wait so a parked run fails fast instead of hanging the case.
t_env_table_refuse_group_today() {
  local rc err var bad good n=0 bg waited
  for var in PIWAIT PIPOOLSTART PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PICPUHI PICPULO PICPUWIN PICPUSTEP PISTARTS; do
    case $var in
      PIWAIT) good=08;; PIPOOLSTART) good=08;; PIPOOLMAX) good=09;;
      PIPOOLSTEP) good=08;; PIPOOLIDLE) good=08;; PICPUHI) good=099;;
      PICPULO) good=019;; PICPUWIN) good=08;; PICPUSTEP) good=08;;
      PISTARTS) good=08;;
    esac
    for bad in abc 1x -1 1.5; do
      n=$((n+1))
      err=$( ( export "${var}=${bad}"; runp --out "$C/out$n" --prompt finish ) 2>&1 >/dev/null ); rc=$?
      check "env today $var=$bad: rc 2" '[ $rc = 2 ]' ""
      check "env today $var=$bad: stderr names var" 'printf "%s" "$err" | grep -q "$var"' ""
    done
    n=$((n+1))
    ( export "${var}=${good}"; runp --out "$C/out$n" --prompt finish > "$C/out$n.log" 2>&1 ) &
    bg=$!
    bg_record "$bg"
    waited=0; if _wait_bg "$bg" 50; then waited=1; fi
    if [ "$waited" != 1 ]; then _stop_bg "$C/out$n" "$bg"; fi
    wait "$bg" 2>/dev/null; rc=$?
    [ "$waited" = 1 ] || rc=999
    check "env today $var=$good: rc 0 finished" '[ "$waited" = 1 ] && [ $rc = 0 ] && [ "$(field $C/out$n reason 2>/dev/null)" = finished ]' "$C/out$n"
  done
}

# r5n cycle 2 (red: PIHARDCAP refuses): a bad PIHARDCAP is a usage error
# (rc 2, usage message naming the var and the 9-digit rule) and leaves no
# slot dir under the case PISLOTS; PIHARDCAP=08 runs (cap 8, base 10).
t_env_hardcap_bad_value_refused() {
  local rc err bad n=0 bg waited
  for bad in abc 1x -1 1.5; do
    n=$((n+1))
    err=$( ( export "PIHARDCAP=${bad}"; runp --out "$C/out$n" --prompt finish ) 2>&1 >/dev/null ); rc=$?
    check "hardcap $bad: rc 2" '[ $rc = 2 ]' ""
    check "hardcap $bad: usage message" 'printf "%s" "$err" | grep -q "PIHARDCAP must be a whole number of at most 9 digits"' ""
    check "hardcap $bad: stderr names var" 'printf "%s" "$err" | grep -q "PIHARDCAP"' ""
    check "hardcap $bad: no slot dir left" '_no_slots "$PISLOTS"' ""
  done
  ( export "PIHARDCAP=08"; runp --out "$C/out9" --prompt finish > "$C/out9.log" 2>&1 ) &
  bg=$!
  bg_record "$bg"
  waited=0; if _wait_bg "$bg" 50; then waited=1; fi
  if [ "$waited" != 1 ]; then _stop_bg "$C/out9" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$waited" = 1 ] || rc=999
  check "hardcap 08: rc 0 finished" '[ "$waited" = 1 ] && [ $rc = 0 ] && [ "$(field $C/out9 reason 2>/dev/null)" = finished ]' "$C/out9"
}

# r5n cycle 3 (red: 20 digits refused in the refuse group): a 20-digit
# value in any refuse-group var is a usage error (rc 2, usage message), not
# a bash-arithmetic overflow. All runs are on usage paths (no pi spawn).
t_env_refuse_group_twenty_digits() {
  local rc err var n=0 bg waited
  for var in PIWAIT PIPOOLSTART PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PICPUHI PICPULO PICPUWIN PICPUSTEP PISTARTS PIHARDCAP; do
    n=$((n+1))
    # Bounded background run (stderr to a file): on the pre-fix code some
    # 20-digit values overflow and can park (e.g. a negative PICPUHI closes
    # the CPU gate), so a foreground run could hang; the bound turns a park
    # into a plain check failure. On the fixed code every run exits 2 at once.
    ( export "${var}=12345678901234567890"; runp --out "$C/out$n" --prompt finish > "$C/out$n.stdout" 2> "$C/out$n.err" ) &
    bg=$!
    bg_record "$bg"
    waited=0; if _wait_bg "$bg" 25; then waited=1; fi
    if [ "$waited" != 1 ]; then _stop_bg "$C/out$n" "$bg"; fi
    wait "$bg" 2>/dev/null; rc=$?
    [ "$waited" = 1 ] || rc=999
    err=$(cat "$C/out$n.err" 2>/dev/null)
    check "env20 $var: rc 2" '[ "$waited" = 1 ] && [ $rc = 2 ]' ""
    check "env20 $var: usage message" 'printf "%s" "$err" | grep -q "$var must be a whole number of at most 9 digits"' ""
  done
}

# r5n cycle 4 (red: the default group writes a note): for PIREPORTTO,
# PISLOTGRACE and PIMAXRESUME, each bad value (abc, 1x, -1, 1.5, 20-digit)
# runs rc 0 with the default in effect and exactly one note line in the
# final PREFIX.model; a good value (08) writes no note. PIREPORTTO's
# default is read back through a --report script; the other two are
# checked through the note's "using <default>".
t_env_default_group_note() {
  local rc var bad n=0 bg waited def q notes
  cat > "$C/env.py" <<'PYEOF'
import os
print(os.environ.get("PIREPORTTO", ""))
PYEOF
  for var in PIREPORTTO PISLOTGRACE PIMAXRESUME; do
    case $var in PIREPORTTO) def=300;; PISLOTGRACE) def=5;; PIMAXRESUME) def=2;; esac
    for bad in abc 1x -1 1.5 12345678901234567890; do
      n=$((n+1))
      ( export "${var}=${bad}"; runp --out "$C/out$n" --report "$C/env.py" --prompt finish > "$C/out$n.log" 2>&1 ) &
      bg=$!
      bg_record "$bg"
      waited=0; if _wait_bg "$bg" 50; then waited=1; fi
      if [ "$waited" != 1 ]; then _stop_bg "$C/out$n" "$bg"; fi
      wait "$bg" 2>/dev/null; rc=$?
      [ "$waited" = 1 ] || rc=999
      printf -v q '%q' "$bad"
      notes=$(grep -c "^${var}=${q} is not a whole number of at most 9 digits: using ${def} " "$C/out$n.model" 2>/dev/null || true)
      check "defnote $var=$bad: rc 0 finished" '[ "$waited" = 1 ] && [ $rc = 0 ] && [ "$(field $C/out$n reason 2>/dev/null)" = finished ]' "$C/out$n"
      check "defnote $var=$bad: exactly one note" '[ "$notes" = 1 ] && [ "$(grep -c "^${var}=" "$C/out$n.model" 2>/dev/null || true)" = 1 ]' "$C/out$n"
      if [ "$var" = PIREPORTTO ]; then
        check "defnote $var=$bad: default 300 in effect" '[ "$(cat $C/out$n.report.md 2>/dev/null)" = 300 ]' "$C/out$n"
      fi
    done
    n=$((n+1))
    ( export "${var}=08"; runp --out "$C/out$n" --report "$C/env.py" --prompt finish > "$C/out$n.log" 2>&1 ) &
    bg=$!
    bg_record "$bg"
    waited=0; if _wait_bg "$bg" 50; then waited=1; fi
    if [ "$waited" != 1 ]; then _stop_bg "$C/out$n" "$bg"; fi
    wait "$bg" 2>/dev/null; rc=$?
    [ "$waited" = 1 ] || rc=999
    notes=$(grep -c "^${var}=" "$C/out$n.model" 2>/dev/null || true)
    check "defnote $var=08: rc 0 finished no note" '[ "$waited" = 1 ] && [ $rc = 0 ] && [ "$(field $C/out$n reason 2>/dev/null)" = finished ] && [ "$notes" = 0 ]' "$C/out$n"
    if [ "$var" = PIREPORTTO ]; then
      check "defnote $var=08: value 8 in effect" '[ "$(cat $C/out$n.report.md 2>/dev/null)" = 8 ]' "$C/out$n"
    fi
  done
}

t_doc_zero_limits_count_as_one() {
  local readme=$HERE/README.md
  check "doc zero limits: README says below 1 counts as 1" 'grep -qiE "below 1 counts as 1|less than 1 counts as 1|value below 1.*1" "$readme"' ""
  return 0
}

t_signal_term_empties_child() {
  local bg rc i seen childcontent
  set -m
  runp --prompt slowpid > "$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; seen=0
  while [ $i -lt 50 ]; do
    if [ -s "$FAKECOUNT.pid" ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "term empties child: fake pid seen" '[ "$seen" = 1 ]' "$C/out"
  kill -TERM -- -"$bg" 2>/dev/null
  set +m
  i=0
  while [ $i -lt 50 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  childcontent=$(cat "$C/out.child" 2>/dev/null)
  check "term empties child: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term empties child: .child empty" '[ ! -s "$C/out.child" ]' "$C/out"
}

t_doc_ignored_signals_stay_ignored() {
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc ignored signals: readme exists" 'false' ""; return; }
  check "doc ignored signals: README says ignored signal stays ignored (HUP/nohup)" 'grep -qiE "signal.*ignored.*stays ignored|ignored when.*started.*stays ignored|HUP under nohup" "$readme"' ""
  return 0
}

t_doc_reexec_signal_rule() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rtext htext fault="" sig
  [ -f "$readme" ] || { check "doc reexec rule: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc reexec rule: pirun.sh exists" 'false' ""; return; }
  fault=$(sed -n 's/^SIGTAB_FAULT="\([^"]*\)".*/\1/p' "$pirun" | head -1)
  [ -n "$fault" ] || fault="ILL TRAP EMT FPE BUS SEGV SYS"
  rtext=$(grep "are written on every ending" "$readme" | head -1)
  htext=$(sed -n '1,30p' "$pirun" | tr '\n' ' ')
  check "doc reexec rule: README says INT and QUIT handled even when ignored at start" 'printf "%s" "$rtext" | grep -qiE "INT[^.]*QUIT[^.]*handled[^.]*ignor"' ""
  check "doc reexec rule: header says INT and QUIT handled even when ignored at start" 'printf "%s" "$htext" | grep -qiE "INT[^.]*QUIT[^.]*handled[^.]*ignor"' ""
  check "doc reexec rule: README says PIPE and XFSZ reset to default" 'printf "%s" "$rtext" | grep -qiE "PIPE[^.]*XFSZ[^.]*reset[^.]*default"' ""
  check "doc reexec rule: header says PIPE and XFSZ reset to default" 'printf "%s" "$htext" | grep -qiE "PIPE[^.]*XFSZ[^.]*reset[^.]*default"' ""
  check "doc reexec rule: README says other ignored signals stay ignored" 'printf "%s" "$rtext" | grep -qiE "other signal[^.]*ignored[^.]*stays ignored"' ""
  check "doc reexec rule: header says other ignored signals stay ignored" 'printf "%s" "$htext" | grep -qiE "other signal[^.]*ignored[^.]*stays ignored"' ""
  for sig in $fault; do
    check "doc reexec rule: README says $sig takes default action" 'printf "%s" "$rtext" | grep -qw -- "$sig"' ""
    check "doc reexec rule: header says $sig takes default action" 'printf "%s" "$htext" | grep -qw -- "$sig"' ""
  done
  check "doc reexec rule: README says fault signals are recorded 137 killed KILL by watcher" 'printf "%s" "$rtext" | grep -qiE "default action[^.]*137[^.]*killed[^.]*KILL|137[^.]*killed[^.]*KILL[^.]*default action"' ""
  check "doc reexec rule: header says fault signals are recorded 137 killed KILL by watcher" 'printf "%s" "$htext" | grep -qiE "default action[^.]*137[^.]*killed[^.]*KILL|137[^.]*killed[^.]*KILL[^.]*default action"' ""
  check "doc reexec rule: README says stop and discard groups take default action" 'printf "%s" "$rtext" | grep -qiE "TSTP[^.]*TTIN[^.]*TTOU[^.]*default action|default action[^.]*TSTP[^.]*TTIN[^.]*TTOU"' ""
  check "doc reexec rule: header says stop and discard groups take default action" 'printf "%s" "$htext" | grep -qiE "TSTP[^.]*TTIN[^.]*TTOU[^.]*default action|default action[^.]*TSTP[^.]*TTIN[^.]*TTOU"' ""
  check "doc reexec rule: README does not say ignore state cannot be learned" '! printf "%s" "$rtext" | grep -qi "cannot be learned"' ""
  check "doc reexec rule: header does not say ignore state cannot be learned" '! printf "%s" "$htext" | grep -qi "cannot be learned"' ""
  check "doc reexec rule: README does not say signal other than INT stays ignored" '! printf "%s" "$rtext" | grep -qi "signal other than INT"' ""
  check "doc reexec rule: header does not say signal other than INT stays ignored" '! printf "%s" "$htext" | grep -qi "signal other than INT"' ""
  return 0
}

t_slots_timing_hardcap_shared_across_pools() {
  # Two runs in different pools both wait on starts.lock inside slot_take; PIHARDCAP=1
  # must still hold across pools (the total check and the slot mkdir atomically).
  local bgA bgB rcA rcB i both holder samples nslots saw2 left
  sleep 60 & holder=$!
  bg_record "$holder"
  mkdir -p "${PISTATE:?}/starts.lock"
  printf '%s\n' "$holder" > "${PISTATE:?}/starts.lock/pid"
  cat > "$C/slowfake.sh" <<'SLOWEOF'
#!/bin/bash
cat > /dev/null
sleep 4
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
SLOWEOF
  chmod +x "$C/slowfake.sh"
  PIHARDCAP=1 runp --out "$C/oa" --model omniroute/poola/m1 --pi "$C/slowfake.sh" --prompt go >"$C/runA.log" 2>&1 &
  bgA=$!
  bg_record "$bgA"
  PIHARDCAP=1 runp --out "$C/ob" --model omniroute/poolb/m1 --pi "$C/slowfake.sh" --prompt go >"$C/runB.log" 2>&1 &
  bgB=$!
  bg_record "$bgB"
  both=0; i=0
  while [ $i -lt 50 ]; do
    if [ -d "$PISTATE/pools/poola_m1.lock" ] && [ -d "$PISTATE/pools/poolb_m1.lock" ]; then both=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  check "hardcap pools: both runs reached slot_take (both pool locks exist)" '[ "$both" = 1 ]' "$C/oa"
  saw2=0; samples=0; left=0
  sleep 0.5
  rm -rf "${PISTATE:?}/starts.lock"
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
  i=0
  while [ $i -lt 100 ]; do
    nslots=0
    for _d in "$PISLOTS"/s*; do [ -d "$_d" ] || continue; nslots=$((nslots+1)); done
    samples=$((samples+1))
    [ $nslots -gt 1 ] && saw2=1
    if [ -e "$C/oa.exit" ] && [ -e "$C/ob.exit" ]; then break; fi
    sleep 0.2; i=$((i+1))
  done
  if _wait_bg "$bgA" 50; then wait "$bgA" 2>/dev/null; rcA=$?; else _stop_bg "$C/oa" "$bgA"; rcA=99; fi
  if _wait_bg "$bgB" 50; then wait "$bgB" 2>/dev/null; rcB=$?; else _stop_bg "$C/ob" "$bgB"; rcB=99; fi
  for _d in "$PISLOTS"/s*; do [ -d "$_d" ] && left=1; done
  check "hardcap pools: no sample showed two live slots" '[ "$saw2" = 0 ]' "$C/oa"
  check "hardcap pools: both runs exit 0" '[ "$rcA" = 0 ] && [ "$rcB" = 0 ]' "$C/oa"
  check "hardcap pools: no slot left" '[ "$left" = 0 ]' "$C/oa"
  echo "     samples=$samples saw2=$saw2 rcA=$rcA rcB=$rcB"
}

t_doc_hardcap_global_lock() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rline hline
  rline=$(grep -i 'PIHARDCAP' "$readme" 2>/dev/null | head -1)
  hline=$(grep -i 'PIHARDCAP' "$pirun" 2>/dev/null | head -1)
  check "doc hardcap lock: README says checked under one Mac-wide lock" 'printf "%s" "$rline" | grep -qi "Mac-wide" && printf "%s" "$rline" | grep -qi "lock"' ""
  check "doc hardcap lock: header comment says checked under one Mac-wide lock" 'printf "%s" "$hline" | grep -qi "Mac-wide" && printf "%s" "$hline" | grep -qi "lock"' ""
  return 0
}


t_pools_last_line_without_newline() {
  # pool_of reads PIPOOLS; a last line without a trailing newline must still count.
  # Pool check: the pool state file $PISTATE/pools/<pool> (and slot pool file) after the run.
  local rcA rcB have_zz1 have_sp1 have_zz2
  printf 'special/m1 zzpool' > "$C/pools"
  PIPOOLS=$C/pools runp --out "$C/o1" --model omniroute/special/m1 --prompt finish; rcA=$?
  have_zz1=0; [ -f "$PISTATE/pools/zzpool" ] && have_zz1=1
  have_sp1=0; [ -f "$PISTATE/pools/special_m1" ] && have_sp1=1
  echo "     after no-newline run: zzpool=$have_zz1 special_m1=$have_sp1 pools=$(ls "$PISTATE/pools" 2>/dev/null | tr '\n' ' ')"
  rm -rf "${PISTATE:?}/pools"
  printf 'special/m1 zzpool\n' > "$C/pools"
  PIPOOLS=$C/pools runp --out "$C/o2" --model omniroute/special/m1 --prompt finish; rcB=$?
  have_zz2=0; [ -f "$PISTATE/pools/zzpool" ] && have_zz2=1
  check "pools last line: rc 0 without newline" '[ "$rcA" = 0 ]' "$C/o1"
  check "pools last line: zzpool without newline" '[ "$have_zz1" = 1 ]' "$C/o1"
  check "pools last line: not special_m1 without newline" '[ "$have_sp1" = 0 ]' "$C/o1"
  check "pools last line: rc 0 with newline" '[ "$rcB" = 0 ]' "$C/o2"
  check "pools last line: zzpool with newline" '[ "$have_zz2" = 1 ]' "$C/o2"
}


t_doc_resume_only_when_retried_or_held() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rpara hpara
  rpara=$(grep -A2 'A try that failed' "$readme" 2>/dev/null | head -3)
  hpara=$(grep -A2 'after an assistant turn' "$pirun" 2>/dev/null | head -3)
  check "doc resume: README says continue only when retried (--retry-on) or held (--hold-on)" 'printf "%s" "$rpara" | grep -qi "only when" && printf "%s" "$rpara" | grep -q -- "--retry-on" && printf "%s" "$rpara" | grep -q -- "--hold-on"' ""
  check "doc resume: header says continue only when retried (--retry-on) or held (--hold-on)" 'printf "%s" "$hpara" | grep -qi "only when" && printf "%s" "$hpara" | grep -q -- "--retry-on" && printf "%s" "$hpara" | grep -q -- "--hold-on"' ""
  return 0
}

t_resume_not_without_retry_or_hold() {
  # Retrospective coverage: pins current code. resumefail.sh now logs its argv
  # to $C/resumefail.argvlog (one line per run, run-prefixed), so the
  # --continue checks below read real argv and can actually fail.
  local rc1 rc2 l1 l2
  cat > "$C/resumefail.sh" <<RFEOF
#!/bin/bash
cat > /dev/null
_n=0
[ -f "$C/resumefail.n" ] && _n=\$(cat "$C/resumefail.n")
_n=\$((_n+1)); echo "\$_n" > "$C/resumefail.n"
printf 'run%s:%s\n' "\$_n" "\$*" >> "$C/resumefail.argvlog"
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'
echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'
exit 1
RFEOF
  chmod +x "$C/resumefail.sh"
  runp --out "$C/r1" --pi "$C/resumefail.sh" --prompt go; rc1=$?
  runp --out "$C/r2" --pi "$C/resumefail.sh" --prompt go --retry-on 503 --tries 2 --backoff 1; rc2=$?
  echo "     rc1=$rc1 rc2=$rc2"
  echo "     resumefail argvlog:"; sed 's/^/       /' "$C/resumefail.argvlog" 2>/dev/null
  l1=$(grep '^run1:' "$C/resumefail.argvlog" 2>/dev/null)
  l2=$(grep '^run3:' "$C/resumefail.argvlog" 2>/dev/null)
  check "resume pin: no-retry rc 1 tries 1" '[ "$rc1" = 1 ] && [ "$(field $C/r1 tries)" = 1 ]' "$C/r1"
  check "resume pin: no-retry first argv no --continue" '[ -n "$l1" ] && ! printf "%s" "$l1" | grep -q -- "--continue"' "$C/r1"
  check "resume pin: no-retry no resumes-session model line" '! grep -q "resumes the session" "$C/r1.model" 2>/dev/null' "$C/r1"
  check "resume pin: retried run resumes (model line + tries 2)" '[ "$(field $C/r2 tries)" = 2 ] && grep -q "resumes the session" "$C/r2.model" 2>/dev/null' "$C/r2"
  check "resume pin: retried run second argv has --continue" '[ -n "$l2" ] && printf "%s" "$l2" | grep -q -- "--continue"' "$C/r2"
}


t_resume_after_hold() {
  # Retrospective: a held try is resumed. The fake answers run 1 with an
  # assistant turn and a hold-matching 503 finalError (the --hold-on 503 /
  # --hold 1 / --max-hold 5 capacity-hold shape the hold cases use, so the
  # hold is 1 s), and run 2 with success. The gate sets NEXT=resume before
  # the hold branch continues, so try 2 must carry --continue and .model must
  # say "resumes the session".
  local rc l2
  cat > "$C/holdfake.sh" <<HOEOF
#!/bin/bash
cat > /dev/null
_n=0
[ -f "$C/holdfake.n" ] && _n=\$(cat "$C/holdfake.n")
_n=\$((_n+1)); echo "\$_n" > "$C/holdfake.n"
printf 'run%s:%s\n' "\$_n" "\$*" >> "$C/holdfake.argvlog"
if [ "\$_n" = 1 ]; then
  echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'
  exit 1
fi
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
HOEOF
  chmod +x "$C/holdfake.sh"
  runp --out "$C/out" --pi "$C/holdfake.sh" --prompt go --hold-on 503 --hold 1 --max-hold 5; rc=$?
  echo "     rc=$rc"
  echo "     holdfake argvlog:"; sed 's/^/       /' "$C/holdfake.argvlog" 2>/dev/null
  echo "     out.model:"; sed 's/^/       /' "$C/out.model" 2>/dev/null
  l2=$(grep '^run2:' "$C/holdfake.argvlog" 2>/dev/null)
  check "resume after hold: exit 0" '[ "$rc" = 0 ]' "$C/out"
  check "resume after hold: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "resume after hold: hold path taken (capacity hold line)" 'grep -q "hold until" "$C/out.model" 2>/dev/null && grep -q "(capacity)" "$C/out.model" 2>/dev/null' "$C/out"
  check "resume after hold: try2 ran" '[ -n "$l2" ]' "$C/out"
  check "resume after hold: try2 argv has --continue" '[ -n "$l2" ] && printf "%s" "$l2" | grep -q -- "--continue"' "$C/out"
  check "resume after hold: model resumes-session line" 'grep -q "resumes the session" "$C/out.model" 2>/dev/null' "$C/out"
}


t_resume_after_quota_hold() {
  # Retrospective: a quota-held try is resumed. The fake answers run 1 with an
  # assistant turn and a 429 finalError naming a reset a few seconds ahead
  # (so the quota branch, not the capacity one, is taken), and run 2 with
  # success. --hold 1 caps the wait to 1 s. The gate sets NEXT=resume before
  # the quota branch continues, so try 2 must carry --continue and .model
  # must say "resumes the session" and "(quota)".
  local rc l2
  cat > "$C/quotaholdfake.sh" <<QUOHOF
#!/bin/bash
cat > /dev/null
_n=0
[ -f "$C/quotaholdfake.n" ] && _n=\$(cat "$C/quotaholdfake.n")
_n=\$((_n+1)); echo "\$_n" > "$C/quotaholdfake.n"
printf 'run%s:%s\n' "\$_n" "\$*" >> "$C/quotaholdfake.argvlog"
if [ "\$_n" = 1 ]; then
  echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'
  _epoch=\$(( \$(date +%s) + 3 ))
  _iso=\$(python3 -I -c 'import datetime,sys; print(datetime.datetime.fromtimestamp(int(sys.argv[1]),datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))' "\$_epoch")
  echo "{\"type\":\"auto_retry_end\",\"success\":false,\"finalError\":\"429: quota exhausted. Your usage window resets at \${_iso}.\"}"
  exit 1
fi
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
QUOHOF
  chmod +x "$C/quotaholdfake.sh"
  runp --out "$C/out" --pi "$C/quotaholdfake.sh" --prompt go --hold-on 429 --hold 1 --hold-pad 0 --max-hold 10; rc=$?
  echo "     rc=$rc"
  echo "     quotaholdfake argvlog:"; sed 's/^/       /' "$C/quotaholdfake.argvlog" 2>/dev/null
  echo "     out.model:"; sed 's/^/       /' "$C/out.model" 2>/dev/null
  l2=$(grep '^run2:' "$C/quotaholdfake.argvlog" 2>/dev/null)
  check "resume after quota hold: exit 0" '[ "$rc" = 0 ]' "$C/out"
  check "resume after quota hold: reason finished" '[ "$(field $C/out reason)" = finished ]' "$C/out"
  check "resume after quota hold: hold path taken (quota hold line)" 'grep -q "hold until" "$C/out.model" 2>/dev/null && grep -q "(quota)" "$C/out.model" 2>/dev/null' "$C/out"
  check "resume after quota hold: try2 ran" '[ -n "$l2" ]' "$C/out"
  check "resume after quota hold: try2 argv has --continue" '[ -n "$l2" ] && printf "%s" "$l2" | grep -q -- "--continue"' "$C/out"
  check "resume after quota hold: model resumes-session line" 'grep -q "resumes the session" "$C/out.model" 2>/dev/null' "$C/out"
}

t_resume_not_after_user_turn_only() {
  # Retrospective: only an assistant turn makes a try resumable. This fake's
  # events carry a message_end with role user (no assistant message_end) plus
  # a 503, so the retry path runs but the gate's assistant grep must not set
  # NEXT=resume: try 2's argv (logged by the fake) must have no --continue.
  local rc l2
  cat > "$C/useronly.sh" <<UOEOF
#!/bin/bash
cat > /dev/null
_n=0
[ -f "$C/useronly.n" ] && _n=\$(cat "$C/useronly.n")
_n=\$((_n+1)); echo "\$_n" > "$C/useronly.n"
printf 'run%s:%s\n' "\$_n" "\$*" >> "$C/useronly.argvlog"
echo '{"type":"message_end","message":{"role":"user","stopReason":"toolUse"}}'
echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'
exit 1
UOEOF
  chmod +x "$C/useronly.sh"
  runp --out "$C/out" --pi "$C/useronly.sh" --prompt go --retry-on 503 --tries 2 --backoff 1; rc=$?
  echo "     rc=$rc"
  echo "     useronly argvlog:"; sed 's/^/       /' "$C/useronly.argvlog" 2>/dev/null
  l2=$(grep '^run2:' "$C/useronly.argvlog" 2>/dev/null)
  check "user-only: rc 1 tries 2" '[ "$rc" = 1 ] && [ "$(field $C/out tries)" = 2 ]' "$C/out"
  check "user-only: retry path taken (try1 503 line)" 'grep -q "try 1 ended on 503" "$C/out.model" 2>/dev/null' "$C/out"
  check "user-only: try2 ran" '[ -n "$l2" ]' "$C/out"
  check "user-only: try2 argv no --continue" '[ -n "$l2" ] && ! printf "%s" "$l2" | grep -q -- "--continue"' "$C/out"
  check "user-only: no resumes-session model line" '! grep -q "resumes the session" "$C/out.model" 2>/dev/null' "$C/out"
}

t_resume_timing_timeout_term_ignored_not_resumed() {
  # A try that ran into --timeout is never resumed, even when pi ignores TERM
  # (so timeout -k 30 KILLs it at TO+30 s and rc is 137, not 124). The fake
  # prints an assistant turn and a 503 finalError (so the retry path and the
  # resume gate both engage), then ignores TERM and sleeps 60. Prints flush
  # via the echo builtin before the sleep, so FL sees the 503 and try 1 is
  # really retried. The sleep subshell inherits the ignored TERM (ignored
  # dispositions survive fork+exec), so timeout's TERM at TO does not end it.
  # Wall time ~2 x (2+30) + backoff 1 + startup ~= 66 s.
  local rc s e took l2
  cat > "$C/timeoutfake.sh" <<TOFEOF
#!/bin/bash
cat > /dev/null
_n=0
[ -f "$C/timeoutfake.n" ] && _n=\$(cat "$C/timeoutfake.n")
_n=\$((_n+1)); echo "\$_n" > "$C/timeoutfake.n"
printf 'run%s:%s\n' "\$_n" "\$*" >> "$C/timeoutfake.argvlog"
echo \$\$ >> "$C/pids"
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'
echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'
trap '' TERM
( exec sleep 60 ) &
echo \$! >> "$C/pids"
wait
TOFEOF
  chmod +x "$C/timeoutfake.sh"
  s=$(date +%s)
  runp --pi "$C/timeoutfake.sh" --timeout 2 --retry-on 503 --tries 2 --backoff 1 --prompt go; rc=$?
  e=$(date +%s); took=$((e-s))
  # kill only pids this fake recorded in $C/pids (they ignore TERM, so KILL)
  while read -r _tp; do case $_tp in ''|*[!0-9]*) continue;; esac; kill -KILL "$_tp" 2>/dev/null; done < "$C/pids"
  echo "     timeout-term-ignored: wall ${took}s rc=$rc"
  echo "     argvlog:"; sed 's/^/       /' "$C/timeoutfake.argvlog" 2>/dev/null
  echo "     out.model:"; sed 's/^/       /' "$C/out.model" 2>/dev/null
  l2=$(grep '^run2:' "$C/timeoutfake.argvlog" 2>/dev/null)
  check "timeout ignored: exit 137" '[ "$rc" = 137 ]' "$C/out"
  check "timeout ignored: reason timeout" '[ "$(field $C/out reason)" = timeout ]' "$C/out"
  check "timeout ignored: tries 2" '[ "$(field $C/out tries)" = 2 ]' "$C/out"
  check "timeout ignored: retry path taken (try1 503 line)" 'grep -q "try 1 ended on 503" "$C/out.model" 2>/dev/null' "$C/out"
  check "timeout ignored: try2 ran" '[ -n "$l2" ]' "$C/out"
  check "timeout ignored: try2 argv no --continue" '[ -n "$l2" ] && ! printf "%s" "$l2" | grep -q -- "--continue"' "$C/out"
  check "timeout ignored: no resumes-session model line" '! grep -q "resumes the session" "$C/out.model" 2>/dev/null' "$C/out"
}

t_watcher_timing_survives_unrunnable_ps() {
  # Link farm with everything pirun needs but no ps: alive() must treat an
  # unrunnable ps as "alive", not die. Kill pirun after poll 10; the watcher
  # must still write .exit 137 killed and free the slot.
  local farm t src bg ppid rc i slotpath childpid alive13 _tbdir
  _tbdir=${HERE:?}
  farm=$C/farm; mkdir -p "${farm:?}"
  for t in bash date tr cat tail cut awk mv mkdir rmdir rm sleep timeout sandbox-exec git cksum stat ls readlink dirname basename sed grep head uname env mktemp seq; do
    src=$(command -v "$t" 2>/dev/null) || continue
    case $src in */shim/*) src=$(python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$src" 2>/dev/null) ;; esac
    case $t in bash) src=/bin/bash;; rm) src=/bin/rm;; esac
    [ -n "$src" ] && [ -x "$src" ] && ln -s "${src:?}" "${farm:?}/$t"
  done
  realpy=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null) ;; esac
  [ -n "$realpy" ] && ln -s "${realpy:?}" "${farm:?}/python3"
  # also expose pirun's own shim dir findable from the farm PATH (LPATH prepends it inside pirun anyway)
  check "watcher ps: farm has no ps" 'PATH="$farm" command -v ps >/dev/null 2>&1; [ $? -ne 0 ]' ""
  check "watcher ps: farm PATH has no ps anywhere" '_wps=0; for _d in ${farm} "$_tbdir/testbin"; do [ -e "$_d/ps" ] && _wps=1; done; [ "$_wps" = 0 ]' ""
  check "watcher ps: farm python3 runs" 'PATH="$farm" python3 -I -B -c "pass" 2>/dev/null' ""
  # cause probe (for RED evidence): alive() with this PATH raises FileNotFoundError
  (
    sleep 30 &
    _sp=$!
    PATH="$farm" "$realpy" -I -B -c 'import subprocess,os,sys
def alive(pid,n):
    try: os.kill(pid,0)
    except ProcessLookupError: return False
    except PermissionError: return True
    if n%10: return True
    return "Z" not in subprocess.run(["ps","-o","stat=","-p",str(pid)],capture_output=True,text=True).stdout
try: print("alive=", alive(int(sys.argv[1]),10))
except OSError as e: print("OSError:", type(e).__name__, e)' "$_sp" > "$C/aliveprobe.log" 2>&1
    kill "$_sp" 2>/dev/null; wait "$_sp" 2>/dev/null
  )
  echo "     alive probe: $(cat $C/aliveprobe.log 2>/dev/null)"
  _tbdir=${HERE:?}
  set -m
  cat > "$C/slowfake.sh" <<'SLOWEOF'
#!/bin/bash
cat > /dev/null
echo '{"type":"tool_execution_start"}'
i=0; while [ $i -lt 300 ]; do sleep 0.2; i=$((i+1)); done
SLOWEOF
  chmod +x "$C/slowfake.sh"
  PATH="$_tbdir/testbin:$farm" runp --out "$C/out" --pi "$C/slowfake.sh" --prompt go --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=; childpid=
  i=0
  while [ $i -lt 50 ]; do ppid=$(field "$C/out" pid 2>/dev/null); childpid=$(field "$C/out" child 2>/dev/null); if [ -n "$ppid" ] && [ -n "$childpid" ] && [ "$childpid" != 0 ]; then break; fi; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  bg_record "$childpid"
  slotpath=$(field "$C/out" slot 2>/dev/null)
  check "watcher ps: run is running with a slot and child" '[ -n "$ppid" ] && [ -n "$childpid" ] && [ -n "$slotpath" ]' "$C/out"
  echo "     diag stop=$(cat $C/out.stop 2>/dev/null) stderr=$(cat $C/out.stderr 2>/dev/null) events=$(cat $C/out.events.jsonl 2>/dev/null) model=$(cat $C/out.model 2>/dev/null) bgAlive=$(kill -0 $bg 2>/dev/null && echo yes || echo no) ppidAlive=$(kill -0 $ppid 2>/dev/null && echo yes || echo no)"
  sleep 13
  alive13=0; [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && alive13=1
  check "watcher ps: pirun still alive after 13s (slow fake running)" '[ "$alive13" = 1 ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  i=0; while [ $i -lt 25 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  set +m
  _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  check "watcher ps: .exit 137" '[ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "watcher ps: reason killed" '[ "$(field $C/out reason)" = killed ]' "$C/out"
  check "watcher ps: slot gone" '[ -z "$slotpath" ] || [ ! -d "$slotpath" ]' "$C/out"
  echo "     run.log tail: $(tail -3 $C/run.log 2>/dev/null | tr '\n' ' ')"
}


t_watcher_timing_late_write_spares_rerun() {
  # Run 1 is SIGKILLed; its watcher runs a slow --report extract. Run 2 on the
  # same --out must not be overwritten by run 1's late ended/137 records.
  local bg1 bg2 ppid1 pid2 rc i bad started_seen stoppid _ch
  cat > "$C/slowreport.py" <<REOF
import time
open("$C/extract.started", "w").close()
time.sleep(8)
print("slow report line")
REOF
  cat > "$C/slowfake.sh" <<'SLOWEOF'
#!/bin/bash
echo '{"type":"tool_execution_start"}'
cat > /dev/null
i=0; while [ $i -lt 200 ]; do sleep 0.2; i=$((i+1)); done
SLOWEOF
  chmod +x "$C/slowfake.sh"
  set -m
  runp --out "$C/out" --pi "$C/slowfake.sh" --prompt go --report "$C/slowreport.py" --timeout 60 >"$C/run1.log" 2>&1 &
  bg1=$!
  bg_record "$bg1"
  ppid1=
  i=0
  while [ $i -lt 50 ]; do
    _ch=$(field "$C/out" child 2>/dev/null)
    if [ -n "$_ch" ] && [ "$_ch" != 0 ] && [ "$(field $C/out state 2>/dev/null)" = running ]; then ppid1=$(field "$C/out" pid 2>/dev/null); [ -n "$ppid1" ] && break; fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$ppid1"
  check "late write: run 1 running seen" '[ -n "$ppid1" ]' "$C/out"
  [ -n "$ppid1" ] && kill -KILL "$ppid1" 2>/dev/null
  i=0; while [ $i -lt 25 ] && kill -0 "$bg1" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  set +m
  started_seen=0; i=0
  while [ $i -lt 50 ]; do [ -e "$C/extract.started" ] && { started_seen=1; break; }; sleep 0.2; i=$((i+1)); done
  check "late write: run 1 watcher in slow extract" '[ "$started_seen" = 1 ]' "$C/out"
  # start run 2 on same --out, no --report, slow fake 15s+
  runp --out "$C/out" --pi "$C/slowfake.sh" --prompt go --timeout 60 >"$C/run2.log" 2>&1 &
  bg2=$!
  bg_record "$bg2"
  echo "     diag after kill: extract.started=$([ -e $C/extract.started ] && echo yes || echo no) events=$(cat $C/out.events.jsonl 2>/dev/null) report=$(cat $C/out.report.md 2>/dev/null) stop=$(cat $C/out.stop 2>/dev/null)"
  pid2=
  i=0
  while [ $i -lt 50 ]; do pid2=$(field "$C/out" pid 2>/dev/null); if [ -n "$pid2" ] && [ "$pid2" != "$ppid1" ]; then break; fi; sleep 0.2; i=$((i+1)); done
  bg_record "$pid2"
  check "late write: run 2 pid seen" '[ -n "$pid2" ] && [ "$pid2" != "$ppid1" ]' "$C/out"
  bad=0; i=0
  while [ $i -lt 28 ]; do
    stoppid=$(field "$C/out" pid 2>/dev/null)
    if [ -n "$stoppid" ] && [ "$stoppid" != "$pid2" ]; then bad=1; echo "     sample $i: stop pid=$stoppid state=$(field $C/out state 2>/dev/null) reason=$(field $C/out reason 2>/dev/null)"; fi
    if [ -e "$C/out.exit" ]; then bad=1; echo "     sample $i: .exit appeared early: $(cat $C/out.exit 2>/dev/null)"; fi
    sleep 0.5; i=$((i+1))
  done
  check "late write: no sample overwrote run 2 (pid or .exit)" '[ "$bad" = 0 ]' "$C/out"
  # cleanup run 2
  if [ -n "$pid2" ] && kill -0 "$pid2" 2>/dev/null; then kill -TERM "$pid2" 2>/dev/null; fi
  _wait_bg "$bg2" 25 || kill -KILL "$bg2" 2>/dev/null; wait "$bg2" 2>/dev/null; rc=$?
  echo "     run2 cleanup rc=$rc ppid1=$ppid1 pid2=$pid2"
}




t_watcher_timing_slow_ps_delays_exit() {
  # Pin: a slow ps cannot delay the SIGKILL watcher's .exit past the 20 s
  # poll bound below. A PATH ps shim stalls 60 s on stat (exec sleep, so the
  # recorded pid is the sleep); the watcher must bound ps, treat a timeout
  # as still alive for now, and still record 137/killed within 100 x 0.2 s.
  local bg ppid rc i childpid slotpath real_ps sawexit tries spid
  real_ps=$(command -v ps)
  mkdir -p "$C/shimbin"
  cat > "$C/shimbin/ps" <<EOS2
#!/bin/bash
case "\$*" in
  *stat*) echo \$\$ >> "$C/pids"; echo \$\$ >> "$C/ps.pids"; : > "$C/ps.stalled"; exec sleep 60;;
  *) exec "$real_ps" "\$@";;
esac
EOS2
  chmod +x "$C/shimbin/ps"
  cat > "$C/slowfake.sh" <<'SLOWEOF'
#!/bin/bash
cat > /dev/null
echo '{"type":"tool_execution_start"}'
i=0; while [ $i -lt 300 ]; do sleep 0.2; i=$((i+1)); done
SLOWEOF
  chmod +x "$C/slowfake.sh"
  rm -f "$C/ps.stalled" "$C/ps.pids"
  PATH="$C/shimbin:$PATH" runp --out "$C/out" --pi "$C/slowfake.sh" --prompt go --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=; childpid=; i=0
  while [ $i -lt 100 ]; do ppid=$(field "$C/out" pid 2>/dev/null); childpid=$(field "$C/out" child 2>/dev/null); if [ -n "$ppid" ] && [ -n "$childpid" ] && [ "$childpid" != 0 ]; then break; fi; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  bg_record "$childpid"
  slotpath=$(field "$C/out" slot 2>/dev/null)
  check "slow ps: run running with slot and child" '[ -n "$ppid" ] && [ -n "$childpid" ] && [ -n "$slotpath" ]' "$C/out"
  sleep 13
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
  sawexit=0; i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  [ -e "$C/out.exit" ] && sawexit=1
  tries=$(field "$C/out" tries 2>/dev/null)
  check "slow ps: ps stall actually hit" '[ -e "$C/ps.stalled" ]' "$C/out"
  check "slow ps: .exit 137 within old 20s poll" '[ "$sawexit" = 1 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "slow ps: reason killed tries recorded" '[ "$(field $C/out reason)" = killed ] && [ -n "$tries" ]' "$C/out"
  echo "     slow-ps: rc=$rc sawexit=$sawexit poll_i=$i stop=$(cat $C/out.stop 2>/dev/null)"
  if [ -f "$C/ps.pids" ]; then while read -r spid; do case $spid in ''|*[!0-9]*) continue;; esac; kill -KILL "$spid" 2>/dev/null; done < "$C/ps.pids"; fi
  if [ -n "$childpid" ] && kill -0 "$childpid" 2>/dev/null; then kill -KILL "$childpid" 2>/dev/null; wait "$childpid" 2>/dev/null; :; fi
}

t_lock_timing_term_releases_held_locks() {
  # TERM while pirun holds $PSF.lock (waiting on starts.lock, hence also
  # hardcap.lock with PIHARDCAP=1) must not leave those locks naming the dead pid.
  local bg ppid rc i seen poolpid_dead hcpid_dead holder wrc
  sleep 60 & holder=$!
  bg_record "$holder"
  mkdir -p "${PISTATE:?}/starts.lock"
  printf '%s\n' "$holder" > "${PISTATE:?}/starts.lock/pid"
  set -m
  PIHARDCAP=1 runp --out "$C/out" --model omniroute/codex/m1 --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  seen=0; i=0
  while [ $i -lt 50 ]; do
    if [ -d "$PISTATE/pools/codex_m1.lock" ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  poolpid_dead=0; hcpid_dead=0
  ppid=$(field "$C/out" pid 2>/dev/null)
  bg_record "$ppid"
  check "term locks: pool lock seen while waiting on starts.lock" '[ "$seen" = 1 ]' "$C/out"
  ( kill -TERM -- -"$bg" 2>/dev/null )
  set +m
  _wait_bg "$bg" 50 || kill -KILL "$bg" 2>/dev/null
  wait "$bg" 2>/dev/null; wrc=$?
  i=0; while [ $i -lt 50 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  rc=$(cat "$C/out.exit" 2>/dev/null)
  if [ -d "$PISTATE/pools/codex_m1.lock" ] && [ "$(cat $PISTATE/pools/codex_m1.lock/pid 2>/dev/null)" = "$ppid" ]; then poolpid_dead=1; fi
  if [ -d "$PISTATE/hardcap.lock" ] && [ "$(cat $PISTATE/hardcap.lock/pid 2>/dev/null)" = "$ppid" ]; then hcpid_dead=1; fi
  echo "     wrc=$wrc rc=$rc ppid=$ppid poolDead=$poolpid_dead hcDead=$hcpid_dead poolLock=$(cat $PISTATE/pools/codex_m1.lock/pid 2>/dev/null) hcLock=$(cat $PISTATE/hardcap.lock/pid 2>/dev/null)"
  check "term locks: .exit 143" '[ "$rc" = 143 ]' "$C/out"
  check "term locks: pool lock not left naming dead pid" '[ "$poolpid_dead" = 0 ]' "$C/out"
  check "term locks: hardcap lock not left naming dead pid" '[ "$hcpid_dead" = 0 ]' "$C/out"
  rm -rf "${PISTATE:?}/starts.lock"
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  return 0
}


t_watcher_timing_late_report_spares_rerun() {
  # Run 1 (with --report) is SIGKILLed; its pi ignores TERM, so the old
  # watcher stays in its 10 s TERM grace after TERMing run 1's child.
  # Deterministic sync, no bare sleeps and no slow extract:
  #  - run 1's fake traps TERM once, logs a marker, then ignores TERM;
  #    polling for that marker proves the old watcher read run 1's
  #    records and is inside the grace window.
  #  - run 2 is started only after that marker, and we assert run 1's
  #    fake is still alive when run 2's pid appears, proving run 2
  #    took the lock inside the grace window.
  #  - the old watcher pid is captured by pgrep while run 1 runs and
  #    recorded in $C/pids; polling for its exit proves the old
  #    watcher is gone before we assert there is no report.
  # The extract is tiny and fast, so the watcher finishes promptly
  # after the grace KILL.
  local bg1 bg2 ppid1 pid2 rc i watcher1 fakepid1 term_seen ready_seen watcher_gone lock_alive bad f _ch
  cat > "$C/extract.py" <<'REOF'
print("late report from run 1")
REOF
  cat > "$C/stubborn.sh" <<SEOF
#!/bin/bash
cat > /dev/null
trap 'printf "term\n" >> "$C/run1.term"; trap "" TERM INT HUP' TERM
echo '{"type":"tool_execution_start"}'
echo \$\$ > "$C/run1.fakepid"
: > "$C/run1.ready"
i=0; while [ \$i -lt 300 ]; do sleep 0.2; i=\$((i+1)); done
SEOF
  chmod +x "$C/stubborn.sh"
  cat > "$C/slowfake.sh" <<'SLOWEOF'
#!/bin/bash
cat > /dev/null
echo '{"type":"tool_execution_start"}'
i=0; while [ $i -lt 300 ]; do sleep 0.2; i=$((i+1)); done
SLOWEOF
  chmod +x "$C/slowfake.sh"
  set -m
  runp --out "$C/out" --pi "$C/stubborn.sh" --prompt go --report "$C/extract.py" --timeout 60 >"$C/run1.log" 2>&1 &
  bg1=$!
  bg_record "$bg1"
  ppid1=; i=0
  while [ $i -lt 50 ]; do
    _ch=$(field "$C/out" child 2>/dev/null)
    if [ -n "$_ch" ] && [ "$_ch" != 0 ] && [ "$(field $C/out state 2>/dev/null)" = running ]; then ppid1=$(field "$C/out" pid 2>/dev/null); [ -n "$ppid1" ] && break; fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$ppid1"
  ready_seen=0; i=0
  while [ $i -lt 50 ]; do [ -e "$C/run1.ready" ] && { ready_seen=1; break; }; sleep 0.2; i=$((i+1)); done
  fakepid1=$(cat "$C/run1.fakepid" 2>/dev/null)
  bg_record "$fakepid1"
  check "late report: run 1 running child ready" '[ -n "$ppid1" ] && [ "$ready_seen" = 1 ] && [ -n "$fakepid1" ]' "$C/out"
  watcher1=; i=0
  while [ $i -lt 50 ]; do watcher1=$(pgrep -f "watch $C/out $ppid1 " 2>/dev/null | head -1); [ -n "$watcher1" ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$watcher1"
  check "late report: run 1 watcher captured" '[ -n "$watcher1" ]' "$C/out"
  [ -n "$ppid1" ] && kill -KILL "$ppid1" 2>/dev/null
  _wait_bg "$bg1" 50 || kill -KILL "$bg1" 2>/dev/null
  wait "$bg1" 2>/dev/null; :
  set +m
  term_seen=0; i=0
  while [ $i -lt 100 ]; do [ -e "$C/run1.term" ] && { term_seen=1; break; }; sleep 0.2; i=$((i+1)); done
  check "late report: old watcher in TERM grace (term marker)" '[ "$term_seen" = 1 ]' "$C/out"
  runp --out "$C/out" --pi "$C/slowfake.sh" --prompt go --timeout 60 >"$C/run2.log" 2>&1 &
  bg2=$!
  bg_record "$bg2"
  pid2=; i=0
  while [ $i -lt 50 ]; do pid2=$(field "$C/out" pid 2>/dev/null); if [ -n "$pid2" ] && [ "$pid2" != "$ppid1" ]; then break; fi; sleep 0.2; i=$((i+1)); done
  bg_record "$pid2"
  lock_alive=0; [ -n "$fakepid1" ] && kill -0 "$fakepid1" 2>/dev/null && lock_alive=1
  check "late report: run 2 locked inside grace (run 1 fake alive)" '[ -n "$pid2" ] && [ "$lock_alive" = 1 ]' "$C/out"
  watcher_gone=0; i=0
  while [ $i -lt 150 ]; do
    if [ -n "$watcher1" ] && ! kill -0 "$watcher1" 2>/dev/null; then watcher_gone=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  echo "     late report: ppid1=$ppid1 watcher1=$watcher1 pid2=$pid2 term_seen=$term_seen watcher_gone=$watcher_gone report=$(cat $C/out.report.md 2>/dev/null)"
  check "late report: old watcher gone" '[ "$watcher_gone" = 1 ]' "$C/out"
  check "late report: no report from run 1" '[ ! -e "$C/out.report.md" ]' "$C/out"
  bad=0; for f in "$C"/out.report.md.*.tmp; do [ -e "$f" ] && bad=1; done
  check "late report: no report temp left" '[ "$bad" = 0 ]' "$C/out"
  check "late report: run 2 stop still its own running" '[ "$(field $C/out pid)" = "$pid2" ] && [ "$(field $C/out state)" = running ] && [ ! -e "$C/out.exit" ]' "$C/out"
  if [ -n "$pid2" ] && kill -0 "$pid2" 2>/dev/null; then kill -TERM "$pid2" 2>/dev/null; fi
  _wait_bg "$bg2" 75 || kill -KILL "$bg2" 2>/dev/null; wait "$bg2" 2>/dev/null; rc=$?
  echo "     late report: run2 rc=$rc stop=$(cat $C/out.stop 2>/dev/null) report=$(cat $C/out.report.md 2>/dev/null)"
  check "late report: run 2 own exit 143" '[ "$rc" = 143 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "late report: run 2 own stop" '[ "$(field $C/out pid)" = "$pid2" ] && [ "$(field $C/out state)" = ended ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ]' "$C/out"
  check "late report: still no report after run 2 ends" '[ ! -e "$C/out.report.md" ]' "$C/out"
  if [ -n "$fakepid1" ] && kill -0 "$fakepid1" 2>/dev/null; then kill -KILL "$fakepid1" 2>/dev/null; fi
  if [ -n "$watcher1" ] && kill -0 "$watcher1" 2>/dev/null; then kill -KILL "$watcher1" 2>/dev/null; fi
}

t_signal_timing_sigkill_before_watch_start() {
  # PATH shim for mkdir: only `mkdir -p <case PISTATE>` (after the --out
  # lock, before the watcher today; still after the fork once the watcher
  # moves early) stalls once. Marker makes it sleep only the first time;
  # every other mkdir execs the real /bin/mkdir. Wait for the marker, then
  # SIGKILL pirun alone (pid from $C/o.lock/pid, not the group: the watcher
  # must survive). Within 20 s the watcher must write .exit 137 and .stop
  # killed/KILL. Fails today: no watcher exists yet, so nothing writes them.
  local bg rc i seen ppid saw real_mkdir cdir back
  real_mkdir=/bin/mkdir
  [ -x "$real_mkdir" ] || real_mkdir=$(command -v mkdir)
  mkdir -p "$C/shimbin"
  cat > "$C/shimbin/mkdir" <<'MEOF'
#!/bin/bash
for a in "$@"; do :; done
if [ "$1" = "-p" ] && [ "$2" = CASEPISTATE ] && [ ! -e CASERDIR/mkdir.mark ]; then
  : > CASERDIR/mkdir.mark
  sleep 4
  exec REALMKDIR "$@"
fi
exec REALMKDIR "$@"
MEOF
  python3 - "$C/shimbin/mkdir" "${PISTATE:?}" "$C" "${real_mkdir:?}" <<'PYEOF'
import sys
path, pistate, cdir, realmkdir = sys.argv[1:5]
assert path.startswith("/private/tmp/"), path
t = open(path).read().replace("CASEPISTATE", pistate).replace("CASERDIR", cdir).replace("REALMKDIR", realmkdir)
open(path, "w").write(t)
PYEOF
  chmod +x "$C/shimbin/mkdir"
  rm -f "$C/mkdir.mark"
  set -m
  PATH="$C/shimbin:$PATH" runp --out "$C/o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  seen=0; i=0
  while [ $i -lt 100 ]; do [ -e "$C/mkdir.mark" ] && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  check "sigkill before watch start: mkdir stall marker seen" '[ "$seen" = 1 ]' "$C/o"
  # the stalled shim (argv names this case dir) is this case's own process: record it so cleanup() kills it
  for _sp in $(/usr/bin/pgrep -f "$C/shimbin/mkdir" 2>/dev/null); do bg_record "$_sp"; done
  ppid=$(cat "$C/o.lock/pid" 2>/dev/null)
  bg_record "$ppid"
  check "sigkill before watch start: lock pid seen" '[ -n "$ppid" ]' "$C/o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  saw=0; i=0
  while [ $i -lt 100 ]; do [ "$(cat $C/o.exit 2>/dev/null)" = 137 ] && { saw=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     sigkill-before-watch-start: rc=$rc ppid=$ppid saw137=$saw exit=$(cat $C/o.exit 2>/dev/null) stop=$(cat $C/o.stop 2>/dev/null)"
  check "sigkill before watch start: .exit 137 within 20s" '[ "$saw" = 1 ] && [ "$(cat $C/o.exit 2>/dev/null)" = 137 ]' "$C/o"
  check "sigkill before watch start: .stop killed KILL" '[ "$(field $C/o reason)" = killed ] && [ "$(field $C/o signal)" = KILL ]' "$C/o"
  check "sigkill before watch start: .stop ended pid" '[ "$(field $C/o state)" = ended ] && [ "$(field $C/o pid)" = "$ppid" ]' "$C/o"
  # r6-H4 E: the stalled mkdir shim is an orphan of the killed pirun (reparented
  # to pid 1, not in $C/pids). It wakes after cleanup() removed $C and its
  # `mkdir -p $C/state` recreates it. After cleanup nothing may be left to do that.
  cdir=$C
  echo "     sigkill-before-watch-start: shim procs before cleanup: [$(/usr/bin/pgrep -f "$cdir/shimbin/mkdir" 2>/dev/null | tr '\n' ' ')]"
  cleanup
  sleep 6
  back=0; [ -e "$cdir" ] && back=1
  check "sigkill before watch start: case dir not recreated after cleanup (no late mkdir)" '[ "$back" = 0 ]' ""
  case $cdir in /private/tmp/pirun-case.??????) if [ -d "$cdir" ]; then rm -rf "${cdir:?}"; fi;; esac
}

t_launch_pi_not_executable_126() {
  local rc
  printf 'not a program\n' > "$C/notexec.sh"
  chmod 644 "$C/notexec.sh"
  mkdir -p "$C/pidir"
  runp --out "$C/o1" --pi "$C/notexec.sh" --prompt finish >/dev/null 2>&1; rc=$?
  check "pi not exec (file 644): rc 126" '[ $rc = 126 ]' "$C/o1"
  check "pi not exec (file 644): .exit 126" '[ "$(cat $C/o1.exit 2>/dev/null)" = 126 ]' "$C/o1"
  check "pi not exec (file 644): reason launch-failed" '[ "$(field $C/o1 reason)" = launch-failed ]' "$C/o1"
  check "pi not exec (file 644): final_error clear" 'field $C/o1 final_error | grep -q "cannot run"' "$C/o1"
  runp --out "$C/o2" --pi "$C/pidir" --prompt finish >/dev/null 2>&1; rc=$?
  check "pi not exec (directory): rc 126" '[ $rc = 126 ]' "$C/o2"
  check "pi not exec (directory): .exit 126" '[ "$(cat $C/o2.exit 2>/dev/null)" = 126 ]' "$C/o2"
  check "pi not exec (directory): reason launch-failed" '[ "$(field $C/o2 reason)" = launch-failed ]' "$C/o2"
  check "pi not exec (directory): final_error clear" 'field $C/o2 final_error | grep -q "cannot run"' "$C/o2"
  runp --out "$C/o3" --pi "$C/no-such-pi" --prompt finish >/dev/null 2>&1; rc=$?
  check "pi missing: rc 127" '[ $rc = 127 ]' "$C/o3"
  check "pi missing: .exit 127" '[ "$(cat $C/o3.exit 2>/dev/null)" = 127 ]' "$C/o3"
  check "pi missing: reason launch-failed" '[ "$(field $C/o3 reason)" = launch-failed ]' "$C/o3"
  check "pi missing: final_error not found" 'field $C/o3 final_error | grep -q "not found"' "$C/o3"
}

t_reuse_clears_old_try_archives() {
  local rc
  printf '%s\n' '{"old_try1_old_marker":true}' > "$C/o.try1.events.jsonl"
  printf '%s\n' '{"old_try2_marker":true}' > "$C/o.try2.events.jsonl"
  runp --out "$C/o" --prompt finish >/dev/null 2>&1; rc=$?
  check "reuse try archives: run rc 0" '[ $rc = 0 ] && [ "$(cat $C/o.exit 2>/dev/null)" = 0 ]' "$C/o"
  check "reuse try archives: old try2 gone" '[ ! -e "$C/o.try2.events.jsonl" ]' "$C/o"
  check "reuse try archives: try1 not old content" '[ ! -e "$C/o.try1.events.jsonl" ] || ! grep -q old_try1_old_marker "$C/o.try1.events.jsonl"' "$C/o"
  check "reuse try archives: try1 absent or this run finish" '[ ! -e "$C/o.try1.events.jsonl" ] || grep -q message_end "$C/o.try1.events.jsonl"' "$C/o"
}

t_signal_timing_term_during_cpu_sample_frees_cpu_lock() {
  # PICPUCMD sleeps then prints a low number, so cpu_avg (in-process since
  # r5w2: it sets CPUAVG, no subshell) holds cpu.lock through a slow sample.
  # Start pirun in its own group (set -m), wait until $PISTATE/cpu.lock
  # exists and names pirun's pid ($$ is written by lk), then TERM the whole
  # group. The group TERM also kills the remaining $(cpu_sample) subshell
  # mid-flight, so only finish/onsig releasing cpu.lock can free it.
  # Uses only this case's PISTATE ($PISTATE from newcase), never the real one.
  local bg rc i ppid seen owner sawexit
  rm -f "$PISTATE/cpu.samples"
  cat > "$C/slowcpu.sh" <<'CEOF'
#!/bin/bash
printf '10\n' > "$C/cpu.out"
sleep 4
printf '5\n'
CEOF
  chmod +x "$C/slowcpu.sh"
  set -m
  PICPUCMD="bash $C/slowcpu.sh" runp --out "$C/o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  ppid=; seen=0; owner=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(cat "$C/o.lock/pid" 2>/dev/null)
    if [ -d "$PISTATE/cpu.lock" ]; then
      owner=$(cat "$PISTATE/cpu.lock/pid" 2>/dev/null)
      if [ -n "$ppid" ] && [ "$owner" = "$ppid" ]; then seen=1; break; fi
    fi
    sleep 0.2; i=$((i+1))
  done
  bg_record "$ppid"
  echo "     cpu-lock: bg=$bg ppid=$ppid owner=$owner seen=$seen poll_i=$i"
  check "term cpu sample: cpu.lock seen naming pirun pid" '[ "$seen" = 1 ]' "$C/o"
  if [ -n "$bg" ] && [ "$seen" = 1 ]; then kill -TERM -- -"$bg" 2>/dev/null; fi
  set +m
  _wait_bg "$bg" 100 || kill -KILL "$bg" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  sawexit=0; i=0
  while [ $i -lt 100 ]; do [ -e "$C/o.exit" ] && { sawexit=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     cpu-lock: rc=$rc sawexit=$sawexit exit=$(cat $C/o.exit 2>/dev/null) lock=$([ -d $PISTATE/cpu.lock ] && echo present || echo gone) owner_after=$(cat $PISTATE/cpu.lock/pid 2>/dev/null) stop=$(cat $C/o.stop 2>/dev/null)"
  check "term cpu sample: .exit 143" '[ "$sawexit" = 1 ] && [ "$(cat $C/o.exit 2>/dev/null)" = 143 ]' "$C/o"
  check "term cpu sample: cpu.lock gone" '[ ! -d "$PISTATE/cpu.lock" ]' "$C/o"
}


_clean_killwait() { # _clean_killwait PID: TERM then bounded kill -0 poll (no bare wait: under exec invocation a depth-2 subshell can run the EXIT trap during wait)
  local _p=$1 _i=0
  kill "$_p" 2>/dev/null
  while kill -0 "$_p" 2>/dev/null && [ $_i -lt 40 ]; do sleep 0.05; _i=$((_i+1)); done
  kill -0 "$_p" 2>/dev/null && kill -KILL "$_p" 2>/dev/null
  return 0
}
_clean_capture() { # _clean_capture PFX: assert_clean in a subshell with its own pass/fail; counts never reach the case
  local _out
  _out=$( trap - EXIT; pass=0; fail=0; assert_clean "$1" 0; printf 'CLEANP\t%s\t%s\n' "$pass" "$fail" )
  printf '%s\n' "$_out" > "$C/cap.txt"
}
_clean_expect() { # _clean_expect LABEL PFX [EXTRA_LABEL...]: exactly n = 1 + extras checks FAIL (all named, none other), 10 - n pass
  local label=$1 p=$2 _cp _cf _nf _n _l _line _named=1 _stray=0 _ok
  shift 2
  _n=$((1 + $#))
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  _nf=$(grep -c '^FAIL clean:' "$C/cap.txt" 2>/dev/null)
  grep -q "^FAIL clean: $label" "$C/cap.txt" || _named=0
  for _l in "$@"; do grep -q "^FAIL clean: $_l" "$C/cap.txt" || _named=0; done
  while IFS= read -r _line; do
    case $_line in "FAIL clean: $label"*) continue;; esac
    _ok=0
    for _l in "$@"; do case $_line in "FAIL clean: $_l"*) _ok=1;; esac; done
    [ $_ok = 1 ] || _stray=1
  done <<EOF_CLEAN_FAILS
$(grep '^FAIL clean:' "$C/cap.txt" 2>/dev/null)
EOF_CLEAN_FAILS
  check "clean catches: $label (n=$_n: $_nf fail lines, $_cf fail, $_cp pass)" '[ "$_nf" = "$_n" ] && [ "$_cf" = "$_n" ] && [ "$_cp" = "$((10 - _n))" ] && [ $_named = 1 ] && [ $_stray = 0 ]' "$p"
}
_clean_fixture() { # _clean_fixture N [noexit]: fresh $C/dN/out copied from the base run; sets _clean_pfx
  local d=$C/d$1
  mkdir -p "$d"; _clean_pfx=$d/out
  cp "$C/base.stop" "$_clean_pfx.stop"; cp "$C/base.child" "$_clean_pfx.child"
  case ${2:-} in noexit) :;; *) cp "$C/base.exit" "$_clean_pfx.exit";; esac
}
_clean_mk() { mkdir -p "$C/d$1"; _clean_pfx=$C/d$1/out; cp "$C/base.stop" "$_clean_pfx.stop"; cp "$C/base.child" "$_clean_pfx.child"; }

t_testlib_clean_ok() {
  local rc
  runp --out "$C/out" --prompt finish >/dev/null 2>&1; rc=$?
  check "clean ok: run rc 0" '[ $rc = 0 ]' "$C/out"
  assert_clean "$C/out" 0
}

t_testlib_clean_catches() {
  local rc dead livepid pfx _cp _cf
  runp --out "$C/base" --prompt finish >/dev/null 2>&1; rc=$?
  check "clean catches: base run rc 0" '[ $rc = 0 ]' "$C/base"
  check "clean catches: base .exit 0" '[ "$(cat $C/base.exit 2>/dev/null)" = 0 ]' "$C/base"
  trap - EXIT
  sleep 30 & livepid=$!; bg_record "$livepid"
  sleep 30 & dead=$!; _clean_killwait "$dead"
  trap cleanup EXIT
  _clean_fixture 1; pfx=$_clean_pfx; mkdir "$pfx.lock"
  _clean_capture "$pfx"; _clean_expect "out lock absent" "$pfx" "generic locks and tmps"
  rm -rf "${pfx:?}.lock"
  _clean_fixture 2; pfx=$_clean_pfx; : > "$pfx.stop.tmp.$dead"
  _clean_capture "$pfx"; _clean_expect "tmp files" "$pfx" "generic locks and tmps"
  rm -f "${pfx:?}".stop.tmp.*
  _clean_fixture 3 noexit; pfx=$_clean_pfx
  _clean_capture "$pfx"; _clean_expect "exit file" "$pfx"
  _clean_fixture 4; pfx=$_clean_pfx
  python3 -I -B -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["state"]="running"; d["exit"]=0; open(p,"w").write(json.dumps(d)+"\n")' "$pfx.stop"
  _clean_capture "$pfx"; _clean_expect "stop record" "$pfx"
  _clean_fixture 5; pfx=$_clean_pfx; printf '%s\n' "$livepid" > "$pfx.child"
  _clean_capture "$pfx"; _clean_expect "child pid" "$pfx"
  trap - EXIT; _clean_killwait "$livepid"; trap cleanup EXIT
  _clean_fixture 6; pfx=$_clean_pfx; mkdir -p "$PISLOTS/s99"; printf '%s\n' "$dead" > "$PISLOTS/s99/pid"; printf 'codex_m1\n' > "$PISLOTS/s99/pool"
  _clean_capture "$pfx"; _clean_expect "slot and lock owners" "$pfx"
  rm -rf "${PISLOTS:?}/s99"
  _clean_fixture 7; pfx=$_clean_pfx; mkdir -p "${PIHOLDS:?}"; printf 'abc\n' > "$PIHOLDS/codex_m1"
  _clean_capture "$pfx"; _clean_expect "holds" "$pfx"
  rm -f "${PIHOLDS:?}/codex_m1"
  _clean_fixture 9; pfx=$_clean_pfx; : > "$pfx.exit.$dead.tmp"
  _clean_capture "$pfx"; _clean_expect "generic locks and tmps" "$pfx"
  rm -f "${pfx:?}".exit.*.tmp
  _clean_fixture 8; pfx=$_clean_pfx
  _clean_capture "$pfx"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  check "clean catches: clean again passes" '[ "$_cp" = 10 ] && [ "$_cf" = 0 ]' "$pfx"
}


t_testlib_park_holds() {
  local rc bg ppid st i gone
  park cpu1 mkdir "*/cpu.lock"
  PATH=$(park_path) runp --out "$C/o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  check "park holds: park_wait sees the hit" 'park_wait cpu1 10' "$C/o"
  ppid=$(cat "$C/o.lock/pid" 2>/dev/null); [ -n "$ppid" ] && bg_record "$ppid"
  check "park holds: no .exit while parked" '[ ! -e "$C/o.exit" ]' "$C/o"
  st=$(python3 -I -B -c 'import json,sys; print(json.load(open(sys.argv[1])).get("state",""))' "$C/o.stop" 2>/dev/null)
  check "park holds: .stop not ended while parked" '[ "$st" != ended ]' "$C/o"
  check "park holds: cpu.lock not yet created" '[ ! -e "$PISTATE/cpu.lock" ]' "$C/o"
  park_go cpu1
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  check "park holds: run rc 0 after go" '[ $rc = 0 ]' "$C/o"
  assert_clean "$C/o" 0
  gone=0; i=0
  while [ $i -lt 15 ]; do [ ! -e "$PISTATE/cpu.lock" ] && { gone=1; break; }; sleep 0.2; i=$((i+1)); done
  check "park holds: cpu.lock released at end" '[ "$gone" = 1 ]' "$C/o"
}

t_testlib_park_parent_dies() {
  local bg ppid spid i gone
  park cpu2 mkdir "*/cpu.lock"
  PATH=$(park_path) runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  check "park parent dies: park_wait sees the hit" 'park_wait cpu2 10' "$C/o2"
  ppid=$(cat "$C/o2.lock/pid" 2>/dev/null)
  check "park parent dies: pirun pid in lock file" '[ -n "$ppid" ]' "$C/o2"
  bg_record "$ppid"
  spid=$(park_pid cpu2)
  check "park parent dies: shim pid recorded" '[ -n "$spid" ] && kill -0 "$spid" 2>/dev/null' "$C/o2"
  bg_record "$spid"
  kill -KILL "$ppid" 2>/dev/null
  gone=0; i=0
  while [ $i -lt 30 ]; do kill -0 "$spid" 2>/dev/null || { gone=1; break; }; sleep 0.1; i=$((i+1)); done
  check "park parent dies: shim gone within 3s" '[ "$gone" = 1 ]' "$C/o2"
  check "park parent dies: cpu.lock NOT created by shim" '[ ! -e "$PISTATE/cpu.lock" ]' "$C/o2"
}

_cpu_chain_info() {  # _cpu_chain_info PIRUNPID SHIMPID: prints "<depth> <root> <psok>": depth = edges PIRUNPID->SHIMPID found via /usr/bin/pgrep -P (0 when not found); root = the child of PIRUNPID on that path (SHIMPID itself at depth 1); psok = 1 only when /bin/ps -o ppid= -p ROOT exits 0 and really prints PIRUNPID (this sandbox refuses /bin/ps with EPERM, then psok=0 and callers skip the ps-only leg). Depth is bounded (4 edges), so a missing pgrep chain prints "0  0", never a vacuous pass at the caller's setup check.
  local _pp=$1 _leaf=$2 _c _d1 _d2 _d3 _depth=0 _root="" _out="" _rc=0 _psok=0
  case $_pp in ''|*[!0-9]*) printf '0  0\n'; return 0;; esac
  case $_leaf in ''|*[!0-9]*) printf '0  0\n'; return 0;; esac
  for _c in $(/usr/bin/pgrep -P "$_pp" 2>/dev/null); do
    if [ "$_c" = "$_leaf" ]; then _depth=1; _root=$_c; break; fi
    for _d1 in $(/usr/bin/pgrep -P "$_c" 2>/dev/null); do
      if [ "$_d1" = "$_leaf" ]; then _depth=2; _root=$_c; break 2; fi
      for _d2 in $(/usr/bin/pgrep -P "$_d1" 2>/dev/null); do
        if [ "$_d2" = "$_leaf" ]; then _depth=3; _root=$_c; break 3; fi
        for _d3 in $(/usr/bin/pgrep -P "$_d2" 2>/dev/null); do
          if [ "$_d3" = "$_leaf" ]; then _depth=4; _root=$_c; break 4; fi
        done
      done
    done
  done
  if [ -n "$_root" ]; then
    _out=$(/bin/ps -o ppid= -p "$_root" 2>/dev/null); _rc=$?
    _out=$(printf '%s' "$_out" | /usr/bin/tr -d ' \t')
    if [ "$_rc" = 0 ] && [ "$_out" = "$_pp" ]; then _psok=1; fi
  fi
  printf '%s %s %s\n' "$_depth" "$_root" "$_psok"
}

t_cpu_avg_no_orphan_after_kill() {  # no cpu_avg work outlives pirun: SIGKILL pirun while its cpu sample (parked cat) runs under cpu.lock; the parked shim must not stay under a live $(cpu_avg) subshell
  local bg="" ppid="" spid="" depth=0 root="" psok=0 gone=0 sawexit=0 i=0 info=""
  park cs cat "*/cpu"
  PATH=$(park_path) runp --out "$C/o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  check "cpu no orphan: park_wait sees the parked cpu sample" 'park_wait cs 15' "$C/o"
  ppid=$(cat "$C/o.lock/pid" 2>/dev/null); [ -n "$ppid" ] && bg_record "$ppid"
  spid=$(park_pid cs); bg_record "$spid"
  info=$(_cpu_chain_info "$ppid" "$spid"); set -- $info; depth=${1:-0}; root=${2:-}; psok=${3:-0}
  case $depth in ''|*[!0-9]*) depth=0;; esac
  case $psok in 1) :;; *) psok=0;; esac
  bg_record "$root"
  echo "     cpu no orphan: ppid=$ppid spid=$spid depth=$depth root=$root psok=$psok"
  check "cpu no orphan: pirun pid, shim pid and chain seen" '[ -n "$ppid" ] && [ -n "$spid" ] && [ "$depth" -ge 1 ]' "$C/o"
  # depth from pirun: pirun -> $(cpu_sample) subshell -> parked cat is 2 (allowed: it touches no shared state, per r5w2 brief); a $(cpu_avg) subshell layer between pirun and the sample makes it 3, and that layer is the orphan that outlives a SIGKILL
  check "cpu no orphan: cat hangs at most under the cpu_sample subshell" '[ "$depth" -le 2 ]' "$C/o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  sawexit=0; i=0
  while [ $i -lt 100 ]; do [ "$(cat "$C/o.exit" 2>/dev/null)" = 137 ] && { sawexit=1; break; }; sleep 0.2; i=$((i+1)); done
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; fi
  check "cpu no orphan: .exit 137 within 20s" '[ "$sawexit" = 1 ] && [ "$(cat "$C/o.exit" 2>/dev/null)" = 137 ]' "$C/o"
  if [ "$psok" = 1 ]; then
    gone=0; i=0
    while [ $i -lt 10 ]; do { [ -z "$spid" ] || ! kill -0 "$spid" 2>/dev/null; } && { gone=1; break; }; sleep 0.2; i=$((i+1)); done
    check "cpu no orphan: shim gone after pirun died" '[ "$gone" = 1 ]' "$C/o"
  else
    echo "skip cpu no orphan: shim gone after pirun died (/bin/ps -o ppid= cannot run here, so the shim cannot see its grandparent pirun die; the pgrep -P depth leg above decides)"
  fi
  # cleanup: kill only pids recorded above (found as children of the pirun this case started), then release the shim
  [ -n "$root" ] && kill -KILL "$root" 2>/dev/null
  park_go cs
  [ -n "$spid" ] && kill -KILL "$spid" 2>/dev/null
  return 0
}

t_cpu_avg_retry_sleep_no_orphan_after_kill() {  # no cpu_avg retry outlives pirun: cpu.lock held by a live foreign holder, pirun SIGKILLed while its cpu_avg lk mkdir is parked; releasing the mkdir must not let an orphan reach lk's retry sleep 0.1 (parked as slp) after pirun is dead
  local bg="" ppid="" spid="" depth=0 root="" psok=0 sawexit=0 i=0 info="" holder="" lockpath="$PISTATE/cpu.lock" slpid=""
  mkdir -p "${PISTATE:?}"
  sleep 60 & holder=$!; bg_record "$holder"
  mkdir "${lockpath:?}" && echo "$holder" > "${lockpath:?}/pid"
  park m1 mkdir "*/cpu.lock"
  park slp sleep '0.1'
  PATH=$(park_path) runp --out "$C/o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  check "cpu retry no orphan: park_wait sees the parked lk mkdir" 'park_wait m1 15' "$C/o"
  ppid=$(cat "$C/o.lock/pid" 2>/dev/null); [ -n "$ppid" ] && bg_record "$ppid"
  spid=$(park_pid m1); bg_record "$spid"
  info=$(_cpu_chain_info "$ppid" "$spid"); set -- $info; depth=${1:-0}; root=${2:-}; psok=${3:-0}
  case $depth in ''|*[!0-9]*) depth=0;; esac
  bg_record "$root"
  echo "     cpu retry no orphan: ppid=$ppid spid=$spid depth=$depth root=$root psok=$psok holder=$holder"
  check "cpu retry no orphan: pirun pid, shim pid and chain seen" '[ -n "$ppid" ] && [ -n "$spid" ] && [ "$depth" -ge 1 ]' "$C/o"
  # depth from pirun: the lk mkdir shim is a direct child of pirun (1) once cpu_avg runs in-process; under a $(cpu_avg) subshell it is 2, and that subshell keeps retrying after pirun is dead
  check "cpu retry no orphan: lk mkdir hangs directly under pirun" '[ "$depth" -le 1 ]' "$C/o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  sawexit=0; i=0
  while [ $i -lt 100 ]; do [ "$(cat "$C/o.exit" 2>/dev/null)" = 137 ] && { sawexit=1; break; }; sleep 0.2; i=$((i+1)); done
  if _wait_bg "$bg" 50; then wait "$bg" 2>/dev/null; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; fi
  check "cpu retry no orphan: .exit 137 within 20s" '[ "$sawexit" = 1 ] && [ "$(cat "$C/o.exit" 2>/dev/null)" = 137 ]' "$C/o"
  # Release the parked mkdir only now that pirun is dead: on HEAD the orphan $(cpu_avg) subshell wakes, its mkdir fails on the foreign lock and it parks at the retry sleep; after the fix the shim's parent pirun is dead, so the shim exits without running mkdir and nothing ever reaches the sleep
  park_go m1
  check "cpu retry no orphan: no retry sleep runs after pirun died" '! park_wait slp 2' "$C/o"
  # cleanup: kill only pids recorded above (foreign holder this case started, chain root found under the pirun this case started, any slp shim that parked), then release the shims
  slpid=$(park_pid slp); bg_record "$slpid"
  [ -n "$root" ] && kill -KILL "$root" 2>/dev/null
  park_go slp
  [ -n "$slpid" ] && kill -KILL "$slpid" 2>/dev/null
  [ -n "$spid" ] && kill -KILL "$spid" 2>/dev/null
  [ -n "$holder" ] && kill -KILL "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
  return 0
}
t_testlib_park_capped_stops() {
  # retrospective coverage (r5y): park_capped is harness written before this case.
  # A fork bomb under a 1 s alarm and a cap of base+50 must return 124 quickly and
  # leave no process in its group. /bin/ps cannot run here, so pgrep -g checks the group.
  local rc t0 el gpid i left
  t0=$SECONDS
  park_capped 1 50 /bin/bash -c 'echo $$ > "$1"; f(){ f & }; f; /bin/sleep 5' x "$C/gpid"; rc=$?
  el=$((SECONDS-t0))
  gpid=$(cat "$C/gpid" 2>/dev/null)
  bg_record "$gpid"
  left=1; i=0
  while [ $i -lt 30 ] && [ "$left" = 1 ]; do
    case $gpid in ''|*[!0-9]*) left=0; break;; esac
    /usr/bin/pgrep -g "$gpid" >/dev/null 2>&1 || left=0
    [ "$left" = 1 ] && sleep 0.1
    i=$((i+1))
  done
  check "park capped: fork bomb returns 124" '[ "$rc" = 124 ]' ""
  check "park capped: returns in under 3 s" '[ "$el" -lt 3 ]' ""
  check "park capped: group leader pid recorded" 'case $gpid in ""|*[!0-9]*) false;; *) true;; esac' ""
  check "park capped: no process left in group" '[ "$left" = 0 ]' ""
}

t_testlib_park_self_cmd() {
  # r5y cycle 1: a shim never runs itself through its own helpers. A park whose
  # glob never matches must still run the real command under park_path. On HEAD
  # the shim calls its own cat (or ps) by bare name, so it recurses to the cap.
  local rc out drc dout
  printf 'known text\n' > "$C/in"
  park sc cat '*/nomatch'
  out=$(park_capped 5 150 env PATH="$(park_path)" cat "$C/in" 2>"$C/sc.err"); rc=$?
  check "park self cat: exits 0 within cap (rc=$rc err=$(head -n 1 "$C/sc.err" | cut -c1-60))" '[ "$rc" = 0 ]' ""
  check "park self cat: prints the file text" '[ "$out" = "known text" ]' ""
  park sp ps '*/nomatch'
  dout=$(park_capped 5 150 /bin/ps -p $$ -o pid= 2>/dev/null); drc=$?
  out=$(park_capped 5 150 env PATH="$(park_path)" ps -p $$ -o pid= 2>"$C/sp.err"); rc=$?
  check "park self ps: exit matches the real ps (rc=$rc real=$drc err=$(head -n 1 "$C/sp.err" | cut -c1-60))" '[ "$rc" = "$drc" ]' ""
  # /bin/ps is not runnable on this Mac (EPERM), so the ps leg only counts when
  # the real ps prints a pid; otherwise it is reported as a skip, not a pass.
  if [ -n "$dout" ]; then
    check "park self ps: output matches the real ps" '[ "$out" = "$dout" ]' ""
  else
    echo "skip park self ps: real /bin/ps prints nothing here (rc=$drc)"
  fi
}

t_testlib_park_refuses_self() {
  # r5y cycle 2: a shim whose resolved real command is itself (or lives under
  # parkbin) must refuse with 126 and a loud message, never exec itself. The
  # config is overwritten with the shim's own path to create the loop.
  local rc err
  park rs cat '*/nomatch'
  printf '%s\n' "$C/parkbin/cat" > "$C/parkbin/cat.parkconf"
  printf 'x\n' > "$C/in"
  park_capped 5 150 env PATH="$(park_path)" cat "$C/in" > "$C/rs.out" 2>"$C/rs.err"; rc=$?
  err=$(head -n 1 "$C/rs.err" 2>/dev/null)
  check "park refuses self: exit 126 within cap (rc=$rc)" '[ "$rc" = 126 ]' "$C/rs"
  check "park refuses self: stderr names the loop (err=$err)" 'case $err in "park: shim would run itself"*) true;; *) false;; esac' "$C/rs"
}

t_testlib_park_depth_limit() {
  # r5y cycle 2b (retrospective red, see TDD.md): the shim refuses with 126 and
  # "park: shim depth limit" once PARKDEPTH_<cmd> passes 3; depth 2 still runs.
  local rc out
  printf 'depth\n' > "$C/in"
  park dp cat '*/nomatch'
  out=$(park_capped 5 150 env PATH="$(park_path)" PARKDEPTH_cat=2 cat "$C/in" 2>"$C/dp2.err"); rc=$?
  check "park depth: depth 2 still runs (rc=$rc)" '[ "$rc" = 0 ] && [ "$out" = depth ]' "$C/dp"
  out=$(park_capped 5 150 env PATH="$(park_path)" PARKDEPTH_cat=3 cat "$C/in" 2>"$C/dp3.err"); rc=$?
  check "park depth: depth 4 refused with 126 (rc=$rc)" '[ "$rc" = 126 ]' "$C/dp"
  check "park depth: stderr says depth limit" 'grep -q "^park: shim depth limit" "$C/dp3.err"' "$C/dp"
}

t_testlib_clean_holds() {
  local rc pfx _cp _cf _nf
  runp --out "$C/base" --prompt finish >/dev/null 2>&1; rc=$?
  check "clean holds: base run rc 0" '[ $rc = 0 ]' "$C/base"
  mkdir -p "${PIHOLDS:?}"
  printf '%s\n' "$(( $(date +%s) + 3600 ))" > "${PIHOLDS:?}/codex_m1"
  _clean_capture "$C/base"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  check "clean holds: live epoch hold passes" '[ "$_cp" = 10 ] && [ "$_cf" = 0 ]' "$C/base"
  rm -f "${PIHOLDS:?}/codex_m1"
  _clean_fixture 71; pfx=$_clean_pfx; printf 'abc\n' > "${PIHOLDS:?}/codex_m1"
  _clean_capture "$pfx"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  _nf=$(grep -c '^FAIL clean:' "$C/cap.txt" 2>/dev/null)
  check "clean holds: abc fails" '[ "$_nf" = 1 ] && [ "$_cp" = 9 ] && [ "$_cf" = 1 ] && grep -q "^FAIL clean: holds" "$C/cap.txt"' "$pfx"
  rm -f "${PIHOLDS:?}/codex_m1"
  _clean_fixture 72; pfx=$_clean_pfx; : > "${PIHOLDS:?}/codex_m1"
  _clean_capture "$pfx"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  _nf=$(grep -c '^FAIL clean:' "$C/cap.txt" 2>/dev/null)
  check "clean holds: empty fails" '[ "$_nf" = 1 ] && [ "$_cp" = 9 ] && [ "$_cf" = 1 ] && grep -q "^FAIL clean: holds" "$C/cap.txt"' "$pfx"
  rm -f "${PIHOLDS:?}/codex_m1"
  _clean_fixture 73; pfx=$_clean_pfx; printf '5\n6\n' > "${PIHOLDS:?}/codex_m1"
  _clean_capture "$pfx"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/cap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/cap.txt" 2>/dev/null)
  _nf=$(grep -c '^FAIL clean:' "$C/cap.txt" 2>/dev/null)
  check "clean holds: two lines fails" '[ "$_nf" = 1 ] && [ "$_cp" = 9 ] && [ "$_cf" = 1 ] && grep -q "^FAIL clean: holds" "$C/cap.txt"' "$pfx"
  rm -f "${PIHOLDS:?}/codex_m1"
}


_generic_capture() { # _generic_capture PFX PID: assert_clean_generic in a subshell with its own pass/fail
  local _out
  _out=$( trap - EXIT; pass=0; fail=0; assert_clean_generic "$1" "$2"; printf 'CLEANP\t%s\t%s\n' "$pass" "$fail" )
  printf '%s\n' "$_out" > "$C/gcap.txt"
}

t_finalize_clean_generic() {
  local rc bg ppid deadpid sleeper i _cp _cf
  runp --out "$C/out" --prompt finish >"$C/run.log" 2>&1; rc=$?
  check "generic clean: ordinary rc 0" '[ $rc = 0 ]' "$C/out"
  ppid=$(field "$C/out" pid)
  assert_clean_generic "$C/out" "$ppid"
  runp --out "$C/o2" --prompt slow >"$C/run2.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do
    [ -n "$(field "$C/o2" child)" ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/o2" pid)
  bg_record "$ppid"
  check "generic clean: term case pirun pid seen" '[ -n "$ppid" ]' "$C/o2"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  check "generic clean: term rc 143" '[ $rc = 143 ] && [ "$(cat $C/o2.exit 2>/dev/null)" = 143 ]' "$C/o2"
  check "generic clean: term reason killed signal TERM" '[ "$(field $C/o2 reason)" = killed ] && [ "$(field $C/o2 signal)" = TERM ]' "$C/o2"
  assert_clean_generic "$C/o2" "$ppid"
  trap - EXIT
  sleep 30 & deadpid=$!; _clean_killwait "$deadpid"
  trap cleanup EXIT
  mkdir -p "${PISTATE:?}/cpu.lock"
  printf '%s\n' "$deadpid" > "${PISTATE:?}/cpu.lock/pid"
  printf '%s\n' "$deadpid" > "$C/dirty.txt"
  _generic_capture "$C/out" "$deadpid"
  check "generic clean: dirty pid word and locks fail" 'grep -q "^FAIL clean: generic pid word" "$C/gcap.txt" && grep -q "^FAIL clean: generic locks and tmps" "$C/gcap.txt"' "$C/out"
  rm -rf "${PISTATE:?}/cpu.lock"
  rm -f "${C:?}/dirty.txt"
  python3 -I -B -c 'import time,sys; time.sleep(30)' -- "$C" >"$C/sleeper.log" 2>&1 &
  sleeper=$!
  : > "$C/procalive.$sleeper"
  bg_record "$sleeper"
  _generic_capture "$C/out" "$deadpid"
  check "generic clean: dirty case process fails" 'grep -q "^FAIL clean: generic case processes" "$C/gcap.txt"' "$C/out"
  _clean_killwait "$sleeper"
  rm -f "${C:?}/procalive.$sleeper"
  _generic_capture "$C/out" "$deadpid"
  _cp=$(awk '$1=="CLEANP"{print $2}' "$C/gcap.txt" 2>/dev/null)
  _cf=$(awk '$1=="CLEANP"{print $3}' "$C/gcap.txt" 2>/dev/null)
  check "generic clean: clean again passes" '[ "$_cp" = 3 ] && [ "$_cf" = 0 ]' "$C/out"
}


_fin_no_slot_mine() { # _fin_no_slot_mine PID: true (0) when no slot dir in $PISLOTS names PID
  local _d
  for _d in "$PISLOTS"/s*; do
    [ -d "$_d" ] || continue
    [ "$(cat "$_d/pid" 2>/dev/null)" = "$1" ] && return 1
  done
  return 0
}

_fin_kill() { # _fin_kill POINT MODE: park at POINT, SIGKILL pirun (pid only or its group), expect 137/killed/KILL + generic clean
  local point=$1 mode=$2 o="$C/out" lbl="$point $mode" pname="" bg="" ppid="" rc=0 hit=0 lockgone=0 i=0
  local -a rargs=(--out "$o" --prompt finish)
  case $point in
    cpugate) pname=fincp; park fincp mkdir "*/cpu.lock";;
    psflock) pname=finps; park finps mv "*pools*";;
    hardcap) pname=finhc; park finhc mv "*pools*"; export PIHARDCAP=1;;
    starts) pname=finst; park finst mkdir "*/starts.lock";;
    slotrec) pname=finsl; park finsl rm "*pools*";;
    betweentry) pname=finbt; park finbt git "*/wd rev-parse --git-dir"; rargs=(--out "$o" --retry-on '"finalError":"503' --tries 3 --backoff 2 --prompt flaky);;
    launchrec) pname=finlr; park finlr /usr/bin/python3 "* ending /*/out *127 launch-failed*"; rargs=(--out "$o" --prompt finish --pi "$C/nopi");;
  esac
  if [ "$mode" = group ]; then set -m; fi
  PATH=$(park_path) runp "${rargs[@]}" >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if park_wait "$pname" 15; then hit=1; fi
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "fin $lbl: park hit" '[ $hit = 1 ] && [ -n "$ppid" ]' "$o"
  if [ "$mode" = group ]; then
    kill -KILL -- -"$bg" 2>/dev/null
    set +m
  else
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  fi
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  # the parked pirun itself (ppid, recorded) may outlive the bg wrapper when
  # the kill went to the wrapper/group only: reap it and its parked child
  _parkpid=$(park_pid "$pname"); bg_record "$_parkpid"
  if [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null; then
    for _dp in $(_pids_children "$ppid"); do bg_record "$_dp"; done
    kill -KILL "$ppid" 2>/dev/null
    i=0; while [ $i -lt 25 ] && kill -0 "$ppid" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  fi
  if [ -n "$_parkpid" ] && kill -0 "$_parkpid" 2>/dev/null; then
    kill -KILL "$_parkpid" 2>/dev/null
    i=0; while [ $i -lt 25 ] && kill -0 "$_parkpid" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  fi
  _wait_exit "$o.exit" 150
  i=0
  while [ $i -lt 25 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     fin $lbl: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) reason=$(field "$o" reason) signal=$(field "$o" signal) stop_exit=$(field "$o" exit) lockgone=$lockgone ppid=$ppid"
  check "fin $lbl: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "fin $lbl: stop exit 137" '[ "$(field $o exit)" = 137 ]' "$o"
  check "fin $lbl: reason killed" '[ "$(field $o reason)" = killed ]' "$o"
  check "fin $lbl: signal KILL" '[ "$(field $o signal)" = KILL ]' "$o"
  check "fin $lbl: out lock gone" '[ $lockgone = 1 ]' "$o"
  check "fin $lbl: child empty" '[ ! -s "$o.child" ]' "$o"
  check "fin $lbl: no slot names dead pid" '_fin_no_slot_mine "$ppid"' "$o"
  assert_clean_generic "$o" "$ppid"
}

for _fin_pt in cpugate psflock hardcap starts slotrec betweentry launchrec; do
  for _fin_md in pid group; do
    eval "t_finalize_kill_${_fin_pt}_${_fin_md}() { _fin_kill ${_fin_pt} ${_fin_md}; }"
  done
done


t_finalize_single_releaser() {
  local src=$HERE/pirun.sh bad="" line lineno fn=""
  while IFS= read -r line; do
    lineno=$((lineno+1))
    case $line in
      *'() {'*'{'*) fn=$(printf '%s' "$line" | sed 's/^[[:space:]]*//' | cut -d'(' -f1 | tr -d ' ') ;;
      *'()'*) case $(printf '%s' "$line" | sed 's/^[[:space:]]*//') in [A-Za-z_]*'()'*|'') fn=$(printf '%s' "$line" | sed 's/^[[:space:]]*//' | cut -d'(' -f1 | tr -d ' ') ;; esac ;;
    esac
    case $line in '#'*) continue;; esac
    case $line in
      *'rm -rf "$OUT.lock"; mkdir "$OUT.lock"'*) : ;;   # stale-lock takeover before taking the lock, not a release
      *'lock_release_mine'*|*'ulk "$PSF.lock"'*|*'ulk "$PISTATE/'*)
        case $fn in
          ulk|reap|lk|pool_halve|pool_err|cpu_avg|cpu_open|start_ok|slot_take|slot_free|pool_write) : ;;
          *) bad="$bad line$lineno[$fn]:$line" ;;
        esac ;;
      *'slot_free'*)
        case $fn in finish|onsig|usage_failed|launch_failed) bad="$bad line$lineno[$fn]:$line" ;; *) : ;; esac ;;
    esac
    case $line in
      *'echo "$1" > "$OUT.exit"'*|*'echo 2 > "$OUT.exit"'*|*'echo 125 > "$OUT.exit"'*)
        bad="$bad line$lineno[$fn]:$line" ;;
    esac
  done < "$src"
  check "finalize single: no release outside finalize" '[ -z "$bad" ]' ""
  [ -n "$bad" ] && echo "     offenders:$bad"
  check "finalize single: finalize command exists" 'grep -q "cmd == \"finalize\"" "$HERE/pirun.sh"' ""
  check "finalize single: finish routes through fin" 'grep -q "fin \"\$1\"" "$HERE/pirun.sh"' ""
}

t_finalize_release_covers_locks() {
  local src=$HERE/pirun.sh bad="" line lineno
  lineno=0
  while IFS= read -r line; do
    lineno=$((lineno+1))
    case $line in '#'*) continue;; esac
    case $line in
      *'lk "$PISTATE/'*|*'lk "$PSF.lock"'*|*'mkdir "$OUT.lock"'*|*'lk "$OUT.lock"'*)
        case $line in *PISTATE*|*PSF.lock*|*OUT.lock*) : ;; *) bad="$bad line$lineno:$line" ;; esac ;;
      *'mkdir "$d"'*|*'mkdir "$PISLOTS/'*)
        : ;;
      *'lk "'*)
        case $line in *PISTATE*|*PSF*) : ;; *) bad="$bad line$lineno:$line" ;; esac ;;
    esac
  done < "$src"
  check "finalize covers: every lk/mkdir lock target under PISTATE/PSF/OUT.lock or PISLOTS" '[ -z "$bad" ]' ""
  [ -n "$bad" ] && echo "     uncovered:$bad"
  check "finalize covers: scan reads PREFIX.paths" 'grep -q "release_scan" "$HERE/pirun.sh" && grep -q ".paths" "$HERE/pirun.sh"' ""
}

t_finalize_usage_failed_after_lock() {
  local rc ppid
  runp --out "$C/out" --prompt finish --timeout notanum >"$C/run.log" 2>&1; rc=$?
  check "usage_failed after lock: rc 2" '[ $rc = 2 ]' "$C/out"
  check "usage_failed after lock: .exit 2 and stop exit 2 agree" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ] && [ "$(field $C/out exit)" = 2 ]' "$C/out"
  check "usage_failed after lock: reason launch-failed" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "usage_failed after lock: lock gone" '[ ! -e "$C/out.lock" ]' "$C/out"
  ppid=$(field "$C/out" pid)
  assert_clean_generic "$C/out" "$ppid"
}

t_finalize_state_dir_failure_after_lock() {
  local rc ppid _saved
  _saved=$PISTATE
  PISTATE="$C/statefile"
  printf 'x\n' > "$C/statefile"
  export PISTATE="$C/statefile"
  runp --out "$C/out" --prompt finish >"$C/run.log" 2>&1; rc=$?
  export PISTATE="$_saved"
  check "state dir failure: rc 125" '[ $rc = 125 ]' "$C/out"
  check "state dir failure: .exit 125 and stop exit 125 agree" '[ "$(cat $C/out.exit 2>/dev/null)" = 125 ] && [ "$(field $C/out exit)" = 125 ]' "$C/out"
  check "state dir failure: reason launch-failed" '[ "$(field $C/out reason)" = launch-failed ]' "$C/out"
  check "state dir failure: lock gone" '[ ! -e "$C/out.lock" ]' "$C/out"
  ppid=$(field "$C/out" pid)
  assert_clean_generic "$C/out" "$ppid"
}


_fin_after_exit() { # _fin_after_exit MODE: interrupt the ending after records, SIGKILL pirun; lock must still go
  # Seam: the commit verb (finalize), after .stop is ended and before .exit and PREFIX.lock.
  local mode=$1 o="$C/out" bg="" ppid="" rc=0 hit=0 lockgone=0 i=0
  park finax /usr/bin/python3 "* finalize /*/out *"
  if [ "$mode" = group ]; then set -m; fi
  PATH=$(park_path) runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 150 ]; do
    if [ -e "$C/park/finax.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "fin after exit $mode: park hit" '[ $hit = 1 ] && [ -n "$ppid" ]' "$o"
  check "fin after exit $mode: lock still present while parked" '[ -e "$o.lock" ]' "$o"
  if [ "$mode" = group ]; then
    kill -KILL -- -"$bg" 2>/dev/null
    set +m
  else
    [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  fi
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 100 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     fin after exit $mode: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) lockgone=$lockgone ppid=$ppid"
  check "fin after exit $mode: lock gone within 20s" '[ $lockgone = 1 ]' "$o"
  assert_clean_generic "$o" "$ppid"
}

for _fin_ax in pid group; do
  eval "t_finalize_kill_after_exit_${_fin_ax}() { _fin_after_exit ${_fin_ax}; }"
done


t_finalize_watcher_keeps_committed_exit() {
  # The commit step is parked after .stop is ended 0; the test writes .exit 0
  # (a commit that landed) and SIGKILLs pirun before PREFIX.lock is removed.
  # The watcher releases only: it must not rewrite .exit or .stop as 137.
  local o="$C/out" bg="" ppid="" rc=0 hit=0 lockgone=0 i=0
  park fincommit /usr/bin/python3 "* finalize /*/out *"
  PATH=$(park_path) runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  if park_wait fincommit 15; then hit=1; fi
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "watcher keeps exit: park hit" '[ $hit = 1 ] && [ -n "$ppid" ]' "$o"
  check "watcher keeps exit: stop already ended 0" '[ "$(field $o state)" = ended ] && [ "$(field $o exit)" = 0 ]' "$o"
  printf '0\n' > "$o.exit"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  while [ $i -lt 100 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  sleep 1
  echo "     watcher keeps exit: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) reason=$(field "$o" reason) lockgone=$lockgone ppid=$ppid"
  check "watcher keeps exit: .exit still 0" '[ "$(cat $o.exit 2>/dev/null)" = 0 ]' "$o"
  check "watcher keeps exit: stop reason still finished" '[ "$(field $o reason)" = finished ] && [ "$(field $o exit)" = 0 ]' "$o"
  check "watcher keeps exit: out lock gone within 20s" '[ $lockgone = 1 ]' "$o"
  assert_clean_generic "$o" "$ppid"
}

_py_text() { # _py_text: print the embedded Python program of pirun.sh
  awk 'BEGIN{on=0} /^PY=.$/{on=1; next} on && /^.$/{exit} on{print}' "$HERE/pirun.sh"
}
t_finalize_refuses_committed_exit() {
  # A second pass over a run whose .exit is committed may only release: both
  # verbs, called with a different code, must leave .exit and .stop alone and
  # still remove PREFIX.lock.
  local o="$C/out" pyt dead v rc1 rc2
  pyt=$(_py_text)
  check "refuse committed: embedded program extracted" '[ -n "$pyt" ]' ""
  sleep 30 & dead=$!; bg_record "$dead"
  trap - EXIT; _clean_killwait "$dead"; trap cleanup EXIT
  for v in ending finalize; do
    rm -rf "${o:?}.lock" "${o:?}.stop" "${o:?}.exit" "${o:?}.paths"
    mkdir "$o.lock"; printf '%s\n' "$dead" > "$o.lock/pid"
    printf '{"state": "ended", "pid": %s, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0}\n' "$dead" > "$o.stop"
    printf '0\n' > "$o.exit"
    python3 -I -B -c "$pyt" "$v" "$o" "$dead" t0 137 killed KILL 1 0 0 "" 1 >/dev/null 2>&1
    check "refuse committed $v: .exit still 0" '[ "$(cat $o.exit 2>/dev/null)" = 0 ]' "$o"
    check "refuse committed $v: stop still finished exit 0" '[ "$(field $o reason)" = finished ] && [ "$(field $o exit)" = 0 ]' "$o"
    check "refuse committed $v: out lock released" '[ ! -e "$o.lock" ]' "$o"
  done
}

t_finalize_watcher_expires_stale_guard() {
  # A guard left by a killed reaper (older than PISLOTGRACE) must not block the
  # watcher for ever: it expires, and the watcher releases PREFIX.lock.
  local o="$C/out" g="$C/.reap.out.lock" bg="" ppid="" rc=0 lockgone=0 gone=0 i=0
  PISLOTGRACE=1 runp --out "$o" --prompt slow --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do ppid=$(cat "$o.lock/pid" 2>/dev/null); [ -n "$ppid" ] && [ "$(field "$o" state)" = running ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  mkdir "$g"; _backdate "$g" 60
  check "stale guard: run is up and guard planted" '[ -n "$ppid" ] && [ -d "$g" ] && [ -d "$o.lock" ]' "$o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 75 ]; do
    [ ! -e "$o.lock" ] && lockgone=1
    [ ! -e "$g" ] && gone=1
    [ $lockgone = 1 ] && [ $gone = 1 ] && break
    sleep 0.2; i=$((i+1))
  done
  _wait_exit "$o.exit" 50
  echo "     stale guard: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) lockgone=$lockgone guardgone=$gone"
  check "stale guard: out lock gone within 15s" '[ $lockgone = 1 ]' "$o"
  check "stale guard: guard gone" '[ $gone = 1 ]' "$o"
  check "stale guard: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
}

t_finalize_watcher_honours_fresh_guard() {
  # A fresh guard (younger than PISLOTGRACE) is honoured: the lock stays while
  # the guard is fresh, and goes once the guard has aged out.
  local o="$C/out" g="$C/.reap.out.lock" bg="" ppid="" rc=0 held=0 lockgone=0 i=0
  PISLOTGRACE=4 runp --out "$o" --prompt slow --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do ppid=$(cat "$o.lock/pid" 2>/dev/null); [ -n "$ppid" ] && [ "$(field "$o" state)" = running ] && break; sleep 0.2; i=$((i+1)); done
  bg_record "$ppid"
  mkdir "$g"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  sleep 1
  [ -d "$o.lock" ] && [ -d "$g" ] && held=1
  check "fresh guard: lock still present while the guard is fresh" '[ $held = 1 ]' "$o"
  i=0
  while [ $i -lt 75 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  check "fresh guard: lock released after the guard expires" '[ $lockgone = 1 ]' "$o"
  check "fresh guard: guard gone" '[ ! -e "$g" ]' "$o"
}

t_doc_finalize_residuals() {
  local hdr readme
  hdr=$(sed -n '1,110p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc residuals: header pidless lock taken over after it ages out" 'printf "%s" "$hdr" | grep -qiE "pidless[^.]*taken over|taken over[^.]*ages out|lock dir made before its pid[^.]*pidless"' ""
  check "doc residuals: header reap guards expire by age" 'printf "%s" "$hdr" | grep -qiE "reap[^.]*expire|guard[^.]*not released"' ""
  check "doc residuals: header sigkill before lock leaves no records" 'printf "%s" "$hdr" | grep -qiE "before the lock is taken[^.]*no records|sigkill before[^.]*no records"' ""
  check "doc residuals: readme pidless lock taken over after it ages out" 'printf "%s" "$readme" | grep -qiE "pidless[^.]*taken over|taken over[^.]*ages out|lock dir made before its pid[^.]*pidless"' ""
  check "doc residuals: readme reap guards expire by age" 'printf "%s" "$readme" | grep -qiE "reap[^.]*expire|guard[^.]*not released"' ""
  check "doc residuals: readme sigkill before lock leaves no records" 'printf "%s" "$readme" | grep -qiE "before the lock is taken[^.]*no records|sigkill before[^.]*no records"' ""
  check "doc residuals: header says .exit is the commit point" 'printf "%s" "$hdr" | grep -qiE "exit.? is the commit point"' ""
  check "doc residuals: header says a signal after it does not change the exit code" 'printf "%s" "$hdr" | grep -qiE "a signal after it does not change the exit code"' ""
  check "doc residuals: readme says .exit is the commit point" 'printf "%s" "$readme" | grep -qiE "exit.? is the commit point"' ""
  check "doc residuals: readme says a signal after it does not change the exit code" 'printf "%s" "$readme" | grep -qiE "a signal after it does not change the exit code"' ""
}

t_doc_exit_backticks() {
  local ok1=0 ok2=0 ok3=0
  python3 -I -B -c 'import sys
sentence = ""
for line in open(sys.argv[1]):
    if "own exit code" in line and "agree" in line:
        sentence = line; break
good_exit = ("`" + ".exit" + "`") in sentence
good_stop = ("`" + ".stop" + "` `" + "exit" + "`") in sentence
good_pirun = ("`" + "pirun" + "`") in sentence
print("%d%d%d" % (good_exit, good_stop, good_pirun))' "$HERE/README.md" > "$C/backticks.txt"
  check "doc backticks: .exit in backticks" 'grep -q "^1" "$C/backticks.txt"' ""
  check "doc backticks: .stop exit field in backticks" 'grep -q "^.1" "$C/backticks.txt"' ""
  check "doc backticks: pirun own exit code in backticks" 'grep -q "^..1" "$C/backticks.txt"' ""
  _bt=$(cat "$C/backticks.txt" 2>/dev/null)
  echo "     doc backticks flags=$_bt (exit/stop/pirun as 1/0 digits)"
}

t_finalize_kill_just_after_spawn_pi_gone() {
  # r5h cycle 1 (F-P1-6, S4): SIGKILL pirun in the spawn gap, after the child
  # is spawned but before pirun's shell records it in PREFIX.child. A test-only
  # timeout shim parks the spawn (records its pid, waits for a go file, then
  # execs the real timeout); a BASH_ENV DEBUG hook parks pirun's shell at the
  # CHILD=$! line, so the kill point is deterministic. The watcher must still
  # stop the spawned chain: neither the shim/timeout pid nor any fake-pi pid
  # may be alive 10 s after .exit.
  local real_to="" bg="" ppid="" shimpid="" fake_pid="" rc=0 i=0 alive="" allgone=0 exitseen=0 _q=""
  real_to=$(real_tool timeout "$C/toshim")
  check "just after spawn: real timeout found" '[ -n "$real_to" ] && [ -x "$real_to" ]' ""
  mkdir -p "$C/toshim"
  cat > "$C/toshim/timeout" <<EOS1
#!/bin/bash
echo \$\$ > "$C/shim.pid"
echo \$\$ >> "$C/pids"
_si=0
while [ ! -e "$C/shim.go" ] && [ \$_si -lt 400 ]; do sleep 0.05; _si=\$(( _si+1 )); done
exec "$real_to" "\$@"
EOS1
  chmod +x "$C/toshim/timeout"
  cat > "$C/spawnpark.hook" <<EOS2
_spawnpark() {
  case "\$BASH_COMMAND" in
    'CHILD=\$!'*)
      mkdir "$C/spawnpark.once" 2>/dev/null || return
      echo \$\$ > "$C/spawnpark.pid"
      : > "$C/spawnpark.hit"
      _spi=0
      while [ ! -e "$C/spawnpark.go" ] && [ \$_spi -lt 400 ]; do sleep 0.05; _spi=\$(( _spi+1 )); done
      ;;
  esac
}
trap _spawnpark DEBUG
EOS2
  export BASH_ENV="$C/spawnpark.hook"
  set -m
  PATH="$C/toshim:$PATH" PIHEAVYPATH=0 runp --out "$C/out" --prompt slowpid --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/spawnpark.hit" ]; do sleep 0.2; i=$((i+1)); done
  check "just after spawn: pirun parked at spawn (spawnpark.hit)" '[ -e "$C/spawnpark.hit" ]' "$C/out"
  ppid=$(cat "$C/spawnpark.pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(cat "$C/out.lock/pid" 2>/dev/null)
  bg_record "$ppid"
  check "just after spawn: pirun pid seen" '[ -n "$ppid" ]' "$C/out"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/shim.pid" ]; do sleep 0.2; i=$((i+1)); done
  shimpid=$(cat "$C/shim.pid" 2>/dev/null)
  bg_record "$shimpid"
  check "just after spawn: timeout shim pid seen" '[ -n "$shimpid" ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/shim.go"
  : > "$C/spawnpark.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  [ -e "$C/out.exit" ] && exitseen=1
  echo "     just after spawn: rc=$rc exit=$(cat "$C/out.exit" 2>/dev/null) ppid=$ppid shim=$shimpid"
  fake_pid=$(cat "$FAKECOUNT.pid" 2>/dev/null)
  bg_record "$fake_pid"
  echo "     just after spawn: fake_pid=$fake_pid"
  allgone=0; alive=""
  i=0
  while [ $i -lt 50 ]; do
    alive=
    if [ -n "$shimpid" ] && kill -0 "$shimpid" 2>/dev/null; then alive="$alive shim:$shimpid"; fi
    if [ -n "$fake_pid" ] && kill -0 "$fake_pid" 2>/dev/null; then alive="$alive fake:$fake_pid"; fi
    [ -z "$alive" ] && { allgone=1; break; }
    sleep 0.2; i=$((i+1))
  done
  echo "     just after spawn: after-exit poll allgone=$allgone alive=$alive"
  check "just after spawn: .exit 137" '[ "$exitseen" = 1 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "just after spawn: reason killed signal KILL" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]' "$C/out"
  check "just after spawn: .child empty" '[ ! -s "$C/out.child" ]' "$C/out"
  check "just after spawn: shim/timeout and fake pi gone within 10s of .exit" '[ "$allgone" = 1 ]' "$C/out"
  unset BASH_ENV
  if [ -n "$shimpid" ] && kill -0 "$shimpid" 2>/dev/null; then kill -KILL "$shimpid" 2>/dev/null; fi
  if [ -n "$fake_pid" ] && kill -0 "$fake_pid" 2>/dev/null; then kill -KILL "$fake_pid" 2>/dev/null; fi
}

t_finalize_spawn_record_from_child() {
  # r5h cycle 2 (characterization until proven red): the record PREFIX.child
  # names the spawned pid at the moment the spawned command starts. A timeout
  # shim (first thing) copies PREFIX.child to $C for assertion: it must be
  # "<pirun pid> <shim pid>". On deba34f6 the parent usually wins this race
  # (it writes .child moments after the spawn), so this may pass before the
  # fix: then it is a characterization, not a red. The shim waits for a go
  # file before exec'ing the real timeout, so the copy is taken while the
  # spawn is parked, before pirun's shell can write its own record.
  local real_to="" bg="" ppid="" shimpid="" copy="" want="" rc=0 i=0
  real_to=$(real_tool timeout "$C/toshim2")
  check "spawn record: real timeout found" '[ -n "$real_to" ] && [ -x "$real_to" ]' ""
  mkdir -p "$C/toshim2"
  cat > "$C/toshim2/timeout" <<EOS3
#!/bin/bash
cat "$C/out.child" > "$C/childcopy.txt" 2>/dev/null || : > "$C/childcopy.txt"
echo \$\$ > "$C/shim2.pid"
echo \$\$ >> "$C/pids"
_si=0
while [ ! -e "$C/shim2.go" ] && [ \$_si -lt 400 ]; do sleep 0.05; _si=\$(( _si+1 )); done
exec "$real_to" "\$@"
EOS3
  chmod +x "$C/toshim2/timeout"
  set -m
  PATH="$C/toshim2:$PATH" PIHEAVYPATH=0 runp --out "$C/out" --prompt finish --timeout 30 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/childcopy.txt" ]; do sleep 0.2; i=$((i+1)); done
  check "spawn record: shim copied .child at start" '[ -e "$C/childcopy.txt" ]' "$C/out"
  copy=$(cat "$C/childcopy.txt" 2>/dev/null)
  shimpid=$(cat "$C/shim2.pid" 2>/dev/null)
  ppid=$(cat "$C/out.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$C/out" pid)
  bg_record "$ppid"
  bg_record "$shimpid"
  want="$ppid $shimpid"
  echo "     spawn record: copy=[$copy] want=[$want] ppid=$ppid shim=$shimpid"
  check "spawn record: copy is <pirun pid> <shim pid>" '[ -n "$ppid" ] && [ -n "$shimpid" ] && [ "$copy" = "$want" ]' "$C/out"
  : > "$C/shim2.go"
  set +m
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  check "spawn record: run finishes 0 after release" '[ "$rc" = 0 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 0 ]' "$C/out"
}

t_finalize_spawn_wrapper_refuses_orphan() {
  # r5h cycle 3: if pirun is gone before the wrapper execs timeout, pi never
  # starts. Deterministic seam: an mv shim first on PATH parks only the
  # wrapper's own mv (its args name .child.tmp) after the wrapper has written
  # its tmp record but before its orphan check; the test SIGKILLs pirun,
  # releases the mv, and the wrapper must refuse: no fake-pi pid is ever
  # recorded. (The timeout shim cannot be used here: the orphan check runs
  # before exec timeout, so parking there is too late.) On deba34f6 there is
  # no wrapper, the shim never parks, pirun runs the fake pi, and this case
  # fails for the behavioural reason. PIHEAVYPATH=0 keeps LPATH=$PATH so the
  # shim wins for the wrapper's mv.
  local real_mv="" bg="" ppid="" rc=0 i=0 mvseen=0 fakepid="" o="$C/out"
  real_mv=/bin/mv
  [ -x "$real_mv" ] || real_mv=$(PATH=/bin:/usr/bin command -v mv 2>/dev/null)
  check "orphan wrapper: real mv found" '[ -n "$real_mv" ] && [ -x "$real_mv" ]' ""
  mkdir -p "$C/mvshim"
  cat > "$C/mvshim/mv" <<EOS5
#!/bin/bash
case "\$*" in
  *".child.tmp."*)
    echo \$\$ > "$C/mvwrap.pid"
    : > "$C/mvwrap.hit"
    _mvi=0
    while [ ! -e "$C/mvwrap.go" ] && [ \$_mvi -lt 400 ]; do sleep 0.05; _mvi=\$(( _mvi+1 )); done
    ;;
esac
exec "$real_mv" "\$@"
EOS5
  chmod +x "$C/mvshim/mv"
  set -m
  PATH="$C/mvshim:$PATH" PIHEAVYPATH=0 runp --out "$o" --prompt slowpid --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/mvwrap.hit" ]; do sleep 0.2; i=$((i+1)); done
  [ -e "$C/mvwrap.hit" ] && mvseen=1
  mwpid=$(cat "$C/mvwrap.pid" 2>/dev/null)
  bg_record "$mwpid"
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid)
  bg_record "$ppid"
  check "orphan wrapper: wrapper mv parked (mvwrap.hit)" '[ "$mvseen" = 1 ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/mvwrap.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ] && [ ! -e "$o.exit" ]; do sleep 0.2; i=$((i+1)); done
  fakepid=$(cat "$FAKECOUNT.pid" 2>/dev/null)
  bg_record "$fakepid"
  echo "     orphan wrapper: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) ppid=$ppid fakepid=$fakepid"
  check "orphan wrapper: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "orphan wrapper: pi never started (no fake-pi pid recorded)" '[ -z "$fakepid" ]' "$o"
  if [ -n "$fakepid" ] && kill -0 "$fakepid" 2>/dev/null; then kill -KILL "$fakepid" 2>/dev/null; fi
}

t_finalize_spawn_wrapper_keeps_argv() {
  # r5i cycle 1 (repair of the r5h spawn wrapper): pi's argv through the spawn
  # wrapper must be exactly deba34f6's argv. r5h left ${LEAN[@]}, ${PIARGS[@]}
  # and ${SARGS[@]} in the single-quoted bash -c text, so the wrapper's own bash
  # expanded them, and those arrays do not exist there: pi lost the lean flags,
  # the caller's extra args and --session-dir. (a) default lean, no session flag given: the full list, in
  # order. (b) caller extra args after --: --no-skills (not repeated), one arg
  # with a space, one with $ and ', one with a * (the file pair in the cwd would
  # match it if it were globbed): each arrives as one unchanged arg, in
  # deba34f6's order. The fake pi logs its argv one arg per line to
  # $FAKELOG.args; each run's copy is compared with a list written by printf.
  local rc1 rc2 o1="$C/la" o2="$C/lb" s1 s2
  : > "$C/wd/glob-a"; : > "$C/wd/glob-b"
  s1=$C/agent/pirun-sessions/la-$(printf '%s' "$o1" | cksum | cut -d" " -f1)
  s2=$C/agent/pirun-sessions/lb-$(printf '%s' "$o2" | cksum | cut -d" " -f1)
  rm -f "${FAKELOG:?}.args"
  runp --out "$o1" --model argv-fixture-model --prompt finish; rc1=$?
  cat "$FAKELOG.args" > "$C/argv-a.actual" 2>/dev/null || : > "$C/argv-a.actual"
  printf '%s\n' -p --no-skills --offline --no-context-files --mode json --agent-dir "$C/agent" --session-dir "$s1" --model argv-fixture-model --thinking high > "$C/argv-a.expected"
  rm -f "${FAKELOG:?}.args"
  runp --out "$o2" --model argv-fixture-model --prompt finish -- --no-skills 'a b' 'c$d'"'"'e' '*'; rc2=$?
  cat "$FAKELOG.args" > "$C/argv-b.actual" 2>/dev/null || : > "$C/argv-b.actual"
  printf '%s\n' -p --offline --no-context-files --no-skills 'a b' 'c$d'"'"'e' '*' --mode json --agent-dir "$C/agent" --session-dir "$s2" --model argv-fixture-model --thinking high > "$C/argv-b.expected"
  echo "     argv a: $(tr '\n' ' ' < "$C/argv-a.actual")"
  echo "     argv b: $(tr '\n' ' ' < "$C/argv-b.actual")"
  check "argv keeps: default lean run finishes 0" '[ "$rc1" = 0 ] && [ "$(field "$o1" reason)" = finished ]' "$o1"
  check "argv keeps: default lean argv is deba34f6's exact list, in order" 'cmp -s "$C/argv-a.expected" "$C/argv-a.actual"' "$o1"
  check "argv keeps: extra-args run finishes 0" '[ "$rc2" = 0 ] && [ "$(field "$o2" reason)" = finished ]' "$o2"
  check "argv keeps: extra args arrive unchanged, in deba34f6's order" 'cmp -s "$C/argv-b.expected" "$C/argv-b.actual"' "$o2"
  check "argv keeps: --no-skills appears once" '[ "$(grep -cxF -- --no-skills "$C/argv-b.actual")" = 1 ]' "$o2"
}

t_doc_spawn_wrapper_child_before_pi() {
  # r5h cycle 4 (docs), style of t_doc_hold_kill_credits_open_hold: the header
  # (lines 1-120) and README say PREFIX.child is written by the spawned
  # wrapper before pi starts, the wrapper refuses to start pi if pirun is
  # gone, and the watcher stops the child by group or by pid.
  local hdr readme
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc spawn wrapper: header says spawned wrapper writes PREFIX.child before pi starts" 'printf "%s" "$hdr" | grep -qiE "spawned (wrapper|command)[^.]*PREFIX\.child|PREFIX\.child[^.]*written by the spawned|wrapper[^.]*writes[^.]*\.child"' ""
  check "doc spawn wrapper: header says wrapper refuses to start pi if pirun is gone" 'printf "%s" "$hdr" | grep -qiE "wrapper[^.]*refuses[^.]*pirun is gone|wrapper[^.]*never starts|refuses to start[^.]*pirun"' ""
  check "doc spawn wrapper: header says watcher stops child by group or by pid" 'printf "%s" "$hdr" | grep -qiE "watcher[^.]*stops the child by|stops[^.]*by (its )?(process )?group[^.]*by pid|by group[^.]*by pid"' ""
  check "doc spawn wrapper: readme says spawned wrapper writes PREFIX.child before pi starts" 'printf "%s" "$readme" | grep -qiE "spawned (wrapper|command)[^.]*PREFIX\.child|PREFIX\.child[^.]*written by the spawned|wrapper[^.]*writes[^.]*\.child"' ""
  check "doc spawn wrapper: readme says wrapper refuses to start pi if pirun is gone" 'printf "%s" "$readme" | grep -qiE "wrapper[^.]*refuses[^.]*pirun is gone|wrapper[^.]*never starts|refuses to start[^.]*pirun"' ""
  check "doc spawn wrapper: readme says watcher stops child by group or by pid" 'printf "%s" "$readme" | grep -qiE "watcher[^.]*stops the child by|stops[^.]*by (its )?(process )?group[^.]*by pid|by group[^.]*by pid"' ""
}


t_finalize_kill_before_clear_no_stale_exit() {
  # r5j cycle 1 (A1): SIGKILL pirun between taking OUT.lock and clearing the
  # previous run's records must not leave the stale .exit in place. Seam: a
  # BASH_ENV DEBUG hook parks pirun's shell at the _paths_slots assignment of
  # the .paths write, which on c5f24855 runs after the lock and before the
  # shell's rm -f clear (and before the watcher starts, so the stale .exit 0
  # survives and no record names the new pid). After the fix the watcher
  # clears the old record before forking and the shell waits for that, with
  # the .paths write after the handshake, so the same park point is after the
  # clear and the watcher records the killed run (137/KILL) and removes the
  # lock. The hook records pirun's pid ($$) in pathspark.pid; only that pid
  # is killed.
  local o="$C/out" bg="" ppid="" rc=0 hit=0 i=0 seen=0 lockgone=0
  printf '0\n' > "$o.exit"
  printf '%s\n' '{"state": "ended", "pid": 424242, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0}' > "$o.stop"
  printf 'old report\n' > "$o.report.md"
  cat > "$C/pathspark.hook" <<EOSH
_pathpark() {
  case "\$BASH_COMMAND" in
    _paths_slots=*)
      mkdir "$C/pathspark.once" 2>/dev/null || return
      echo \$\$ > "$C/pathspark.pid"
      : > "$C/pathspark.hit"
      _ppi=0
      while [ ! -e "$C/pathspark.go" ] && [ \$_ppi -lt 400 ]; do sleep 0.05; _ppi=\$(( _ppi+1 )); done
      ;;
  esac
}
trap _pathpark DEBUG
EOSH
  export BASH_ENV="$C/pathspark.hook"
  set -m
  runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do
    if [ -e "$C/pathspark.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(cat "$C/pathspark.pid" 2>/dev/null)
  bg_record "$ppid"
  echo "     before-clear kill: hit=$hit ppid=$ppid bg=$bg exit_at_park=$(cat $o.exit 2>/dev/null) stop_at_park_pid=$(field $o pid 2>/dev/null)"
  check "before clear: pirun parked at paths write (pathspark.hit)" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  : > "$C/pathspark.go"
  set +m
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 100 ]; do
    if [ "$(cat $o.exit 2>/dev/null)" = 137 ] && [ "$(field $o pid 2>/dev/null)" = "$ppid" ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  i=0
  while [ $i -lt 100 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  unset BASH_ENV
  echo "     before-clear kill: rc=$rc seen=$seen lockgone=$lockgone ppid=$ppid exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null)"
  check "before clear: .exit 137 names the killed new run" '[ "$seen" = 1 ] && [ "$(cat $o.exit 2>/dev/null)" = 137 ] && [ "$(field $o pid)" = "$ppid" ]' "$o"
  check "before clear: .exit and .stop agree 137 killed KILL ended" '[ "$(field $o exit)" = 137 ] && [ "$(field $o state)" = ended ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "before clear: stale .exit 0 gone and old report gone" '[ "$(cat $o.exit 2>/dev/null)" != 0 ] && [ ! -e "$o.report.md" ]' "$o"
  check "before clear: no lock dir remains" '[ "$lockgone" = 1 ] && [ ! -e "$o.lock" ]' "$o"
}

t_finalize_kill_during_report_records_agree() {
  # r5j cycle 2 (A2, emda/F-P1-1): SIGKILL pirun while the finalizer python
  # step is running the --report extract. The orphaned finalizer must not
  # publish its own ended/.exit racing the watcher. The extract writes its
  # pid file and waits for a go file (bounded 20 s); a fake pi finishes 0.
  # The test kills only pirun's pid, then releases the extract, waits for
  # both the extract pid and the finalizer python pid (from the ending
  # record) to exit, and asserts one consistent final record: .exit and
  # .stop agree on exit and reason, no lock dir, no *.tmp.* file.
  local bg="" ppid="" rc=0 i=0 seen=0 finpid="" exgone=0 fingone=0 tmpbad=0 f=""
  cat > "$C/blockrep.py" <<PYEOF
import os, time
open("$C/rep.pid", "w").write(str(os.getpid()) + "\n")
_n = 0
while not os.path.exists("$C/rep.go") and _n < 200:
    time.sleep(0.1); _n += 1
print("report done")
PYEOF
  set -m
  runp --out "$C/out" --report "$C/blockrep.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do [ -s "$C/rep.pid" ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(cat "$C/out.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$C/out" pid 2>/dev/null)
  bg_record "$ppid"
  expid=$(cat "$C/rep.pid" 2>/dev/null)
  bg_record "$expid"
  check "kill during report: extract parked with pid file" '[ -s "$C/rep.pid" ] && [ -n "$ppid" ] && [ -n "$expid" ]' "$C/out"
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/rep.go"
  finpid=$(python3 -I -B -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("finpid") or "")
except Exception: print("")' "$C/out.stop" 2>/dev/null)
  bg_record "$finpid"
  if [ -n "$bg" ]; then
    if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  fi
  i=0
  while [ $i -lt 150 ]; do
    exgone=1; fingone=1
    if [ -n "$expid" ] && kill -0 "$expid" 2>/dev/null; then exgone=0; fi
    if [ -n "$finpid" ] && kill -0 "$finpid" 2>/dev/null; then fingone=0; fi
    [ "$exgone" = 1 ] && [ "$fingone" = 1 ] && break
    sleep 0.2; i=$((i+1))
  done
  i=0
  while [ $i -lt 150 ]; do [ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 50 ]; do [ ! -e "$C/out.lock" ] && break; sleep 0.2; i=$((i+1)); done
  tmpbad=0
  for f in "$C"/out*.tmp.* "$C"/out.report.md.*.tmp; do [ -e "$f" ] && tmpbad=1; done
  echo "     kill during report: rc=$rc ppid=$ppid expid=$expid finpid=${finpid:-none} exgone=$exgone fingone=$fingone exit=$(cat $C/out.exit 2>/dev/null) stop=$(cat $C/out.stop 2>/dev/null)"
  check "kill during report: extract exited" '[ "$exgone" = 1 ]' "$C/out"
  check "kill during report: finalizer exited" '[ "$fingone" = 1 ]' "$C/out"
  check "kill during report: .exit 137" '[ "$seen" = 1 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "kill during report: .exit and .stop agree killed KILL" '[ "$(field $C/out exit)" = 137 ] && [ "$(field $C/out state)" = ended ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ]' "$C/out"
  check "kill during report: no lock dir" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "kill during report: no tmp files" '[ "$tmpbad" = 0 ]' "$C/out"
}


t_finalize_ending_finalizer_dies_watcher_takes_over() {
  # r5j cycle 3 (ending handover): the finalizer marks ending with its own
  # pid, then pirun and the finalizer are SIGKILLed while the extract is
  # parked. The watcher must take over: exactly one consistent record
  # (.exit 137, .stop ended exit 137 killed KILL) and no lock dir. The
  # finalizer pid is read from the ending record; only pids recorded in
  # $C/pids are killed.
  local bg="" ppid="" rc=0 i=0 finpid="" seen=0 tmpbad=0 f=""
  cat > "$C/blockrep3.py" <<PYEOF
import os, time
open("$C/rep3.pid", "w").write(str(os.getpid()) + "\n")
_n = 0
while not os.path.exists("$C/rep3.go") and _n < 200:
    time.sleep(0.1); _n += 1
print("report done")
PYEOF
  set -m
  runp --out "$C/out" --report "$C/blockrep3.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do [ -s "$C/rep3.pid" ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(cat "$C/out.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$C/out" pid 2>/dev/null)
  bg_record "$ppid"
  expid=$(cat "$C/rep3.pid" 2>/dev/null)
  bg_record "$expid"
  finpid=$(python3 -I -B -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("finpid") or "")
except Exception: print("")' "$C/out.stop" 2>/dev/null)
  bg_record "$finpid"
  check "ending dies: extract parked, ending finpid and pirun pid seen" '[ -s "$C/rep3.pid" ] && [ -n "$ppid" ] && [ -n "$finpid" ] && [ "$(field $C/out state)" = ending ]' "$C/out"
  [ -n "$finpid" ] && kill -KILL "$finpid" 2>/dev/null
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/rep3.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ]; do
    if [ "$(cat $C/out.exit 2>/dev/null)" = 137 ] && [ "$(field $C/out exit 2>/dev/null)" = 137 ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  i=0
  while [ $i -lt 50 ]; do [ ! -e "$C/out.lock" ] && break; sleep 0.2; i=$((i+1)); done
  tmpbad=0
  for f in "$C"/out*.tmp.* "$C"/out.report.md.*.tmp; do [ -e "$f" ] && tmpbad=1; done
  echo "     ending dies: rc=$rc ppid=$ppid finpid=${finpid:-none} expid=$expid seen=$seen exit=$(cat $C/out.exit 2>/dev/null) stop=$(cat $C/out.stop 2>/dev/null)"
  check "ending dies: .exit 137" '[ "$seen" = 1 ] && [ "$(cat $C/out.exit 2>/dev/null)" = 137 ]' "$C/out"
  check "ending dies: .stop ended exit 137 killed KILL pid ours" '[ "$(field $C/out state)" = ended ] && [ "$(field $C/out exit)" = 137 ] && [ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = KILL ] && [ "$(field $C/out pid)" = "$ppid" ]' "$C/out"
  check "ending dies: no lock dir" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "ending dies: no tmp files" '[ "$tmpbad" = 0 ]' "$C/out"
}


_doc_count_keys() { # _doc_count_keys FILE OUTVAR ERRVAR VALUEVAR: print "key=val,..." count keys of the .stop record at FILE
  python3 -I -B -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: print("UNREADABLE"); sys.exit(0)
print(",".join("%s=%s" % (k, d.get(k)) for k in ("try","tries","holds","held_secs") if k in d) or "NONE")' "$1" 2>/dev/null
}

_ending_row() { # _ending_row LABEL...: one class-A row: 2-try hold state, kill pirun+finpid in ending, assert counts
  local o="$C/out" lbl="$1" bg="" ppid="" rc=0 i=0 finpid="" seen=0 lockgone=0
  cat > "$C/blockrep.py" <<PYEOF
import os, time
open("$C/rep.pid", "w").write(str(os.getpid()) + "\n")
_n = 0
while not os.path.exists("$C/rep.go") and _n < 200:
    time.sleep(0.1); _n += 1
print("report done")
PYEOF
  set -m
  PIREPORTTO=10 runp --out "$o" --report "$C/blockrep.py" --hold-on 503 --hold 1 --max-hold 60 --retry-on 503 --tries 2 --backoff 1 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 150 ]; do grep -q "hold until" "$o.model" 2>/dev/null && grep -q "slot .* try 2 " "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 150 ]; do [ -s "$C/rep.pid" ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid 2>/dev/null)
  bg_record "$ppid"
  finpid=$(python3 -I -B -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("finpid") or "")
except Exception: print("")' "$o.stop" 2>/dev/null)
  bg_record "$finpid"
  check "$lbl: setup parked in ending" '[ -s "$C/rep.pid" ] && [ -n "$ppid" ] && [ -n "$finpid" ] && [ "$(field $o state)" = ending ]' "$o"
  [ -n "$finpid" ] && kill -KILL "$finpid" 2>/dev/null
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/rep.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ]; do [ "$(cat $o.exit 2>/dev/null)" = 137 ] && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 50 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     $lbl: rc=$rc seen=$seen lockgone=$lockgone exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null)"
  check "$lbl: .exit 137 ended killed KILL" '[ "$seen" = 1 ] && [ "$(field $o state)" = ended ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "$lbl: tries 2 holds 1" '[ "$(field $o tries)" = 2 ] && [ "$(field $o holds)" = 1 ]' "$o"
  check "$lbl: held_secs 1..2" '[ -n "$(field $o held_secs)" ] && [ "$(field $o held_secs)" -ge 1 ] && [ "$(field $o held_secs)" -le 2 ]' "$o"
  check "$lbl: no lock dir" '[ "$lockgone" = 1 ] && [ ! -e "$o.lock" ]' "$o"
}

t_doc_ending_counts_share_keys() {
  # r6-1 RED-3 (class A structural): the running record, the ending mark and
  # the watcher's finalize call use one count-key rule: running/mark use
  # try/holds/held_secs; ended writes tries; the watcher reads try. The mark
  # must carry the counts and no hold_start. Also: a mark missing a count
  # key is flagged in PREFIX.model, never silently defaulted.
  local src=$HERE/pirun.sh runkeys="" markkeys="" readkeys="" endkeys="" missnote=""
  runkeys=$(sed -n '/cmd == "running"/,/elif cmd == "ending"/p' "$src" | grep -o '"try":\|"tries":\|"holds":\|"held_secs":\|"hold_start":' | tr -d '":,' | sort -u | tr '\n' ',')
  markkeys=$(sed -n '/def _mark_ending/,/^def _must_stand_down/p' "$src" | grep -o '"try"\|"tries"\|"holds"\|"held_secs"\|"hold_start"' | tr -d '"' | sort -u | tr '\n' ',')
  readkeys=$(grep -o 'rec\.get("try")\|rec\.get("tries")\|rec\.get("holds")\|rec\.get("held_secs")' "$src" | sed 's/rec\.get("//;s/")//' | sort -u | tr '\n' ',')
  endkeys=$(sed -n '/def ended(/,/^def _clear_run/p' "$src" | grep -o 'tries=\|holds=\|held_secs=' | tr -d '=' | sort -u | tr '\n' ',')
  echo "     doc ending keys: running=$runkeys mark=$markkeys watcher-read=$readkeys ended=$endkeys"
  check "doc ending keys: running writes try holds held_secs" 'case $runkeys in held_secs,hold_start,holds,try,*) true;; *) false;; esac' ""
  check "doc ending keys: mark writes the same count keys incl try" '[ "$markkeys" = "held_secs,holds,try," ]' ""
  check "doc ending keys: mark writes no hold_start (no double count)" 'case $markkeys in *hold_start*) false;; *) true;; esac' ""
  check "doc ending keys: watcher reads try holds held_secs" '[ "$readkeys" = "held_secs,holds,try," ]' ""
  check "doc ending keys: ended writes tries holds held_secs" '[ "$endkeys" = "held_secs,holds,tries," ]' ""
  check "doc ending keys: try-read == try-written rule holds (mark uses try)" 'case $markkeys in *tries*) false;; *) true;; esac' ""
  missnote=$(grep -c "watcher: ending mark missing" "$src" || true)
  check "doc ending keys: missing-count flag text present" '[ "$missnote" -ge 1 ]' ""
  check "doc ending keys: no dead ended verb" '! grep -q "cmd == \"ended\"" "$src"' ""
}

t_ending_missing_count_flagged() {
  # r6-1 RED-3 (E.7): a bare ending mark (finpid dead, no count keys) for a
  # pirun pid the watcher is already waiting on. Drive the watch verb for
  # real (embedded-program style): start watch for a live sleeper we own,
  # wait until the watcher parent has cleared and forked (watch clears
  # .stop/.exit/.model? no: _clear_run removes .stop/.exit/.report/.events/
  # .stderr/.child only), then seed the bare mark and kill the sleeper.
  # The detached watcher reads the mark, takes over, writes 137, and must
  # flag the missing counts in .model (never silently default).
  local o="$C/out" sleeper="" pyt="" bg="" i=0 rc=0
  sleep 30 & sleeper=$!
  bg_record "$sleeper"
  pyt=$(_py_text)
  check "missing flag: embedded program extracted and sleeper live" '[ -n "$pyt" ] && kill -0 "$sleeper" 2>/dev/null' ""
  ( PIRUN_IGNORE_SIGS="" python3 -I -B -c "$pyt" watch "$o" "$sleeper" t0 "" >/dev/null 2>&1 ) &
  bg=$!
  bg_record "$bg"
  # the watch parent clears and forks, then exits; wait for that exit so the
  # seeded mark is not cleared by _clear_run
  i=0; while [ $i -lt 100 ]; do kill -0 "$bg" 2>/dev/null || break; sleep 0.1; i=$((i+1)); done
  wait "$bg" 2>/dev/null; rc=$?
  mkdir "$o.lock" 2>/dev/null || true
  printf '%s\n' "$sleeper" > "$o.lock/pid"
  printf '{"state": "ending", "pid": %s, "finpid": 424242, "started": "t0"}\n' "$sleeper" > "$o.stop"
  check "missing flag: setup bare ending mark seeded for live sleeper" '[ -s "$o.stop" ] && [ "$(field $o state)" = ending ] && kill -0 "$sleeper" 2>/dev/null' "$o"
  trap - EXIT; kill -KILL "$sleeper" 2>/dev/null; wait "$sleeper" 2>/dev/null; trap cleanup EXIT
  i=0
  while [ $i -lt 150 ]; do grep -q "watcher: ending mark missing" "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 100 ]; do [ "$(cat $o.exit 2>/dev/null)" = 137 ] && break; sleep 0.2; i=$((i+1)); done
  echo "     missing flag: watchparent_rc=$rc exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null) model_last=$(tail -1 $o.model 2>/dev/null)"
  check "missing flag: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "missing flag: .stop ended killed KILL" '[ "$(field $o state)" = ended ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "missing flag: model flags missing counts" 'grep -q "watcher: ending mark missing" "$o.model" 2>/dev/null' "$o"
  check "missing flag: counts fall back to 1/0/0 flagged" '[ "$(field $o tries)" = 1 ] && [ "$(field $o holds)" = 0 ] && [ "$(field $o held_secs)" = 0 ]' "$o"
}

t_ending_kill_in_hold_keeps_counts() { _ending_row "ending kill in hold"; }

t_ending_kill_keeps_hold_counts() {
  # r6-1 RED-2 (exha/F-P1-1): one 1 s capacity hold, then a retry to try 2,
  # then SIGKILL pirun+finpid during the blocking report in `ending`.
  # The watcher takeover must keep holds=1 and 1<=held_secs<=2: the mark
  # carries the folded HELD (onsig/held_add already counted the closed
  # hold); carrying hold_start would double count into 2..3.
  local o="$C/out" bg="" ppid="" rc=0 i=0 finpid="" expid="" seen=0 lockgone=0 tries_seen="" holds_seen="" held_seen=""
  cat > "$C/blockrep.py" <<PYEOF
import os, time
open("$C/rep.pid", "w").write(str(os.getpid()) + "\n")
_n = 0
while not os.path.exists("$C/rep.go") and _n < 200:
    time.sleep(0.1); _n += 1
print("report done")
PYEOF
  set -m
  PIREPORTTO=10 runp --out "$o" --report "$C/blockrep.py" --hold-on 503 --hold 1 --max-hold 60 --retry-on 503 --tries 2 --backoff 1 --prompt cap >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 150 ]; do grep -q "hold until" "$o.model" 2>/dev/null && grep -q "slot .* try 2 " "$o.model" 2>/dev/null && break; sleep 0.2; i=$((i+1)); done
  holds_seen=$(field "$o" holds 2>/dev/null); held_seen=$(field "$o" held_secs 2>/dev/null)
  i=0
  while [ $i -lt 150 ]; do [ -s "$C/rep.pid" ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid 2>/dev/null)
  bg_record "$ppid"
  expid=$(cat "$C/rep.pid" 2>/dev/null)
  bg_record "$expid"
  finpid=$(python3 -I -B -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("finpid") or "")
except Exception: print("")' "$o.stop" 2>/dev/null)
  bg_record "$finpid"
  tries_seen=$(cat "$FAKECOUNT" 2>/dev/null)
  check "ending hold counts: setup extract parked after hold and try 2" '[ -s "$C/rep.pid" ] && [ -n "$ppid" ] && [ -n "$finpid" ] && [ "$(field $o state)" = ending ] && [ "$tries_seen" = 2 ] && [ "$holds_seen" = 1 ] && [ "$held_seen" = 1 ]' "$o"
  [ -n "$finpid" ] && kill -KILL "$finpid" 2>/dev/null
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/rep.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ]; do [ "$(cat $o.exit 2>/dev/null)" = 137 ] && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 50 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     ending hold counts: rc=$rc ppid=$ppid finpid=${finpid:-none} expid=$expid seen=$seen lockgone=$lockgone exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null)"
  check "ending hold counts: .exit 137" '[ "$seen" = 1 ] && [ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "ending hold counts: .stop ended killed KILL" '[ "$(field $o state)" = ended ] && [ "$(field $o exit)" = 137 ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "ending hold counts: tries 2 holds 1 kept" '[ "$(field $o tries)" = 2 ] && [ "$(field $o holds)" = 1 ]' "$o"
  check "ending hold counts: held_secs 1..2 no double count" '[ -n "$(field $o held_secs)" ] && [ "$(field $o held_secs)" -ge 1 ] && [ "$(field $o held_secs)" -le 2 ]' "$o"
  check "ending hold counts: no lock dir" '[ "$lockgone" = 1 ] && [ ! -e "$o.lock" ]' "$o"
}

t_ending_kill_keeps_counts() {
  # r6-1 RED-1 (exha/F-P1-1): pirun and its finalizer are SIGKILLed while the
  # finalizer is in `ending` (blocking --report) after a 2-try retry run.
  # The watcher takes over from the ending mark; .stop must keep tries 2.
  # On HEAD _mark_ending writes a bare mark and the watcher falls back to
  # tries 1. Only pids from this case's files are killed.
  local o="$C/out" bg="" ppid="" rc=0 i=0 finpid="" expid="" seen=0 lockgone=0 tries_seen=""
  cat > "$C/blockrep.py" <<PYEOF
import os, time
open("$C/rep.pid", "w").write(str(os.getpid()) + "\n")
_n = 0
while not os.path.exists("$C/rep.go") and _n < 200:
    time.sleep(0.1); _n += 1
print("report done")
PYEOF
  set -m
  PIREPORTTO=10 runp --out "$o" --report "$C/blockrep.py" --retry-on 503 --tries 2 --backoff 1 --prompt flaky >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 150 ]; do [ -s "$C/rep.pid" ] && break; sleep 0.2; i=$((i+1)); done
  ppid=$(cat "$o.lock/pid" 2>/dev/null)
  [ -n "$ppid" ] || ppid=$(field "$o" pid 2>/dev/null)
  bg_record "$ppid"
  expid=$(cat "$C/rep.pid" 2>/dev/null)
  bg_record "$expid"
  finpid=$(python3 -I -B -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("finpid") or "")
except Exception: print("")' "$o.stop" 2>/dev/null)
  bg_record "$finpid"
  tries_seen=$(cat "$FAKECOUNT" 2>/dev/null)
  check "ending counts: setup extract parked in ending after try 2" '[ -s "$C/rep.pid" ] && [ -n "$ppid" ] && [ -n "$finpid" ] && [ "$(field $o state)" = ending ] && [ "$tries_seen" = 2 ]' "$o"
  [ -n "$finpid" ] && kill -KILL "$finpid" 2>/dev/null
  [ -n "$ppid" ] && kill -KILL "$ppid" 2>/dev/null
  set +m
  : > "$C/rep.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ]; do [ "$(cat $o.exit 2>/dev/null)" = 137 ] && { seen=1; break; }; sleep 0.2; i=$((i+1)); done
  i=0
  while [ $i -lt 50 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  echo "     ending counts: rc=$rc ppid=$ppid finpid=${finpid:-none} expid=$expid seen=$seen lockgone=$lockgone exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null)"
  check "ending counts: .exit 137" '[ "$seen" = 1 ] && [ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "ending counts: .stop ended killed KILL" '[ "$(field $o state)" = ended ] && [ "$(field $o exit)" = 137 ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "ending counts: tries 2 kept through watcher takeover" '[ "$(field $o tries)" = 2 ]' "$o"
  check "ending counts: holds 0 held_secs 0" '[ "$(field $o holds)" = 0 ] && [ "$(field $o held_secs)" = 0 ]' "$o"
  check "ending counts: no lock dir" '[ "$lockgone" = 1 ] && [ ! -e "$o.lock" ]' "$o"
}

t_finalize_lock_pid_first_owner() {
  # r5j cycle 4 (lock-first ownership): a .stop naming our pid but a lock/pid
  # naming another live pid: the writer of our pid must not write .exit or
  # .stop. Driven directly on the embedded program: seed ending mark? No:
  # seed .stop pid=ours state=running holds=0, lock/pid=live sleeper pid,
  # then run the ending verb for our pid (the live-pirun finalizer shape)
  # and assert records unchanged. Red on c5f24855 only if .stop wins there.
  local o="$C/out" ours="" other="" pyt="" before_stop="" before_exit=""
  ours=424242
  sleep 30 & other=$!
  bg_record "$other"
  trap - EXIT; kill "$other" 2>/dev/null; wait "$other" 2>/dev/null; trap cleanup EXIT
  sleep 30 & other=$!
  bg_record "$other"
  pyt=$(_py_text)
  check "lock first: embedded program extracted" '[ -n "$pyt" ]' ""
  check "lock first: other pid live" 'kill -0 "$other" 2>/dev/null' ""
  mkdir "$o.lock"
  printf '%s\n' "$other" > "$o.lock/pid"
  printf '%s\n' '{"state": "running", "pid": 424242, "started": "t0", "try": 1, "child": null, "slot": null, "holds": 0, "held_secs": 0, "hold_start": null, "hold_cap": null}' > "$o.stop"
  printf '7\n' > "$o.exit"
  before_stop=$(cat "$o.stop" 2>/dev/null)
  before_exit=$(cat "$o.exit" 2>/dev/null)
  python3 -I -B -c "$pyt" ending "$o" "$ours" t0 0 finished "" 1 0 0 "" 0 >/dev/null 2>&1
  echo "     lock first: other=$other ours=$ours stop=$(cat $o.stop 2>/dev/null) exit=$(cat $o.exit 2>/dev/null)"
  check "lock first: .stop unchanged (still running, our pid)" '[ "$(cat $o.stop 2>/dev/null)" = "$before_stop" ] && [ "$(field $o pid)" = "$ours" ] && [ "$(field $o state)" = running ]' "$o"
  check "lock first: .exit unchanged" '[ "$(cat $o.exit 2>/dev/null)" = "$before_exit" ]' "$o"
  check "lock first: lock dir still present" '[ -d "$o.lock" ] && [ "$(cat $o.lock/pid 2>/dev/null)" = "$other" ]' "$o"
  python3 -I -B -c "$pyt" finalize "$o" "$ours" 9 error "" 1 0 0 "" 0 >/dev/null 2>&1
  check "lock first: finalize verb also writes nothing" '[ "$(cat $o.stop 2>/dev/null)" = "$before_stop" ] && [ "$(cat $o.exit 2>/dev/null)" = "$before_exit" ]' "$o"
  kill "$other" 2>/dev/null; wait "$other" 2>/dev/null; :
}


t_doc_watcher_clears_ending_handover() {
  # r5j cycle 5 (docs), style of t_doc_spawn_wrapper_child_before_pi: the
  # header (lines 1-120) and README say the watcher clears the old record
  # before the run starts, ownership is lock pid first and .stop second,
  # the finalizer marks ending with its pid and the watcher waits for it,
  # and .exit and .stop always agree.
  local hdr readme
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc watcher clear: header says watcher clears the old record before the run" 'printf "%s" "$hdr" | grep -qiE "watcher clears[^.]*before the run|clears the old record before the run[^.]*watcher"' ""
  check "doc watcher clear: header says ownership lock pid first, .stop second" 'printf "%s" "$hdr" | grep -qiE "lock pid first[^.]*\.stop second|ownership[^.]*lock[^.]*first"' ""
  check "doc watcher clear: header says finalizer marks ending with its pid and watcher waits" 'printf "%s" "$hdr" | grep -qiE "finalizer marks[^.]*ending[^.]*watcher waits|marks ending with its[^.]*pid[^.]*watcher[^.]*wait"' ""
  check "doc watcher clear: header says .exit and .stop always agree" 'printf "%s" "$hdr" | grep -qiE "\.exit and \.stop always agree|\.exit[^.]*\.stop[^.]*agree"' ""
  check "doc watcher clear: readme says watcher clears the old record before the run" 'printf "%s" "$readme" | grep -qiE "watcher clears[^.]*before the run|clears the old record before the run[^.]*watcher"' ""
  check "doc watcher clear: readme says ownership lock pid first, .stop second" 'printf "%s" "$readme" | grep -qiE "lock pid first[^.]*\.stop second|ownership[^.]*lock[^.]*first"' ""
  check "doc watcher clear: readme says finalizer marks ending with its pid and watcher waits" 'printf "%s" "$readme" | grep -qiE "finalizer marks[^.]*ending[^.]*watcher waits|marks ending with its[^.]*pid[^.]*watcher[^.]*wait"' ""
  check "doc watcher clear: readme says .exit and .stop always agree" 'printf "%s" "$readme" | grep -qiE "\.exit and \.stop always agree|\.exit[^.]*\.stop[^.]*agree"' ""
}


# --- sigtab (r5c cycle 1): fault signals are not trapped; the watcher records them ---
_sigtab_run() {  # _sigtab_run NAME MODE
  local sig=$1 mode=$2 o=$C/out_$1 bg ppid childpid rc i gone
  set -m
  runp --out "$o" --prompt slow >"$C/run_$sig.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(field "$o" child)
    [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "sigtab $sig: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -"$sig" "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$o.exit" ]; do sleep 0.2; i=$((i+1)); done
  gone=0
  i=0
  while [ $i -lt 75 ]; do
    if [ -z "$childpid" ] || ! kill -0 "$childpid" 2>/dev/null; then gone=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  echo "     sigtab $sig: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) reason=$(field "$o" reason) signal=$(field "$o" signal) stop_exit=$(field "$o" exit) gone=$gone"
  if [ "$mode" = fault ]; then
    check "sigtab $sig: .exit 137" '[ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
    check "sigtab $sig: .stop exit 137" '[ "$(field $o exit)" = 137 ]' "$o"
    check "sigtab $sig: reason killed" '[ "$(field $o reason)" = killed ]' "$o"
    check "sigtab $sig: signal KILL" '[ "$(field $o signal)" = KILL ]' "$o"
  else
    num=$(kill -l "$sig"); want=$((128+num))
    check "sigtab $sig: .exit $want" '[ "$(cat $o.exit 2>/dev/null)" = "$want" ]' "$o"
    check "sigtab $sig: pirun rc $want" '[ "$rc" = "$want" ]' "$o"
    check "sigtab $sig: .stop exit equals .exit" '[ "$(field $o exit)" = "$(cat $o.exit 2>/dev/null)" ]' "$o"
    check "sigtab $sig: reason killed" '[ "$(field $o reason)" = killed ]' "$o"
    check "sigtab $sig: signal $sig" '[ "$(field $o signal)" = "$sig" ]' "$o"
  fi
  check "sigtab $sig: child gone within 15s" '[ "$gone" = 1 ]' "$o"
  set +m
}

t_sigtab_no_trap_ignore() {
  local bad=""
  bad=$(grep -v '^[[:space:]]*#' "$HERE/pirun.sh" | grep -F "trap ''" || true)
  bad="$bad$(grep -v '^[[:space:]]*#' "$HERE/pirun.sh" | grep -F 'trap ""' || true)"
  check "sigtab no_trap_ignore: no trap-ignore in pirun.sh code" '[ -z "$bad" ]' ""
  [ -n "$bad" ] && echo "     found: $bad"
  return 0
}

t_sigtab_report_child_dispositions() {
  local bg ppid childpid rc i bad="" sig
  cat > "$C/extract.py" <<EOSEOF
import subprocess, sys
out = subprocess.run(["bash", "-c", "trap -p"], capture_output=True, text=True)
open("$C/trapdump.txt", "w").write(out.stdout + out.stderr)
print("report-done")
EOSEOF
  set -m
  runp --out "$C/orep" --report "$C/extract.py" --prompt slow >"$C/runrep.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(field "$C/orep" child)
    [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/orep" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "sigtab report child: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/orep"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ]; do
    [ -e "$C/orep.exit" ] && [ -e "$C/trapdump.txt" ] && break
    i=$((i+1)); sleep 0.2
  done
  i=0
  while [ $i -lt 50 ] && [ ! -e "$C/trapdump.txt" ]; do sleep 0.2; i=$((i+1)); done
  echo "     sigtab report child: trapdump=$(cat "$C/trapdump.txt" 2>/dev/null | tr '\n' ';')"
  for sig in HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2 ILL TRAP EMT FPE BUS SEGV SYS TSTP TTIN TTOU URG CONT CHLD IO WINCH INFO KILL STOP; do
    if printf '%s' "$(cat "$C/trapdump.txt" 2>/dev/null)" | grep -q "trap -- '' SIG$sig"; then bad="$bad $sig"; fi
    if printf '%s' "$(cat "$C/trapdump.txt" 2>/dev/null)" | grep -q "trap -- '' $sig"; then bad="$bad $sig"; fi
  done
  check "sigtab report child: no table signal ignored in report child" '[ -z "$bad" ]' "$C/orep"
  [ -n "$bad" ] && echo "     ignored:$bad"
  check "sigtab report child: .exit 143" '[ "$(cat $C/orep.exit 2>/dev/null)" = 143 ]' "$C/orep"
  set +m
}

t_sigtab_watcher_dispositions() {
  # r9-5 cycle 1: the detached watcher (after setsid) must reset every
  # SIGTAB_TERM signal to SIG_DFL, so nothing it starts inherits SIG_IGN
  # (or a leftover handler) from the launch. A python3 shim wraps
  # time.sleep in the watch program: the detached child's first sleep is
  # after the reset loop, so it dumps getsignal for the whole TERM table.
  local rc realpy="" _pc_path=$PATH ppid="" cpid="" sig
  mkdir -p "${C:?}/shimbin"
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(/usr/bin/python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null);; esac
  cat > "${C:?}/shimbin/python3" <<EOSHIM
#!${realpy:?}
import os, signal, sys, time
_args = sys.argv[1:]
_watch = []
_ci = -1
if "-c" in _args:
    _ci = _args.index("-c")
    if _ci + 2 < len(_args): _watch = _args[_ci + 2:]
if _watch and _watch[0] == "watch":
    try: open("$C/watchparent.pid", "w").write(str(os.getpid()) + "\n")
    except OSError: pass
    _orig_sleep = time.sleep
    _dumped = []
    def _sleep(secs):
        if not _dumped:
            _dumped.append(1)
            _lines = []
            for _nm in "HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2".split():
                try:
                    _ds = signal.getsignal(getattr(signal, "SIG" + _nm))
                    _st = "default" if _ds == signal.SIG_DFL else ("ignored" if _ds == signal.SIG_IGN else "handler")
                except Exception:
                    _st = "unknown"
                _lines.append(_nm + "=" + _st)
            try: open("$C/watchdisp.txt", "w").write("\n".join(_lines) + "\n")
            except OSError: pass
            try: open("$C/watchdisp.pid", "w").write(str(os.getpid()) + "\n")
            except OSError: pass
        return _orig_sleep(secs)
    time.sleep = _sleep
    sys.argv = ["-c"] + _watch
    exec(compile(_args[_ci + 1], "<watch>", "exec"), {"__name__": "__main__"})
    sys.exit(0)
os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
EOSHIM
  chmod +x "${C:?}/shimbin/python3"
  _pc_path="$C/shimbin:$PATH"
  _sandbox_ok || _pc_path="$_libdir/testbin:$_pc_path"
  PATH="$_pc_path" runp --out "$C/owdisp" --prompt slowfinish >"$C/run.log" 2>&1; rc=$?
  cpid=$(cat "$C/watchdisp.pid" 2>/dev/null); bg_record "$cpid"
  ppid=$(cat "$C/watchparent.pid" 2>/dev/null); bg_record "$ppid"
  echo "     watcher disp: rc=$rc parent=$ppid detached=$cpid dump=[$(tr '\n' ';' < "$C/watchdisp.txt" 2>/dev/null)]"
  check "watcher disp: run finished 0" '[ "$rc" = 0 ] && [ "$(field $C/owdisp reason)" = finished ]' "$C/owdisp"
  check "watcher disp: detached watcher dumped dispositions" '[ -s "$C/watchdisp.txt" ]' "$C/owdisp"
  for sig in HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2; do
    check "watcher disp: detached $sig is default" '[ "$(grep -c "^'${sig}'=default$" "$C/watchdisp.txt" 2>/dev/null)" = 1 ]' "$C/owdisp"
  done
  return 0
}

t_sigtab_second_term_during_shutdown() {
  local bg ppid childpid rc i
  set -m
  runp --out "$C/osecond" --prompt slowterm >"$C/runsecond.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(field "$C/osecond" child)
    [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$C/osecond" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "sigtab second term: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$C/osecond"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  sleep 1
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/osecond.exit" ]; do sleep 0.2; i=$((i+1)); done
  echo "     sigtab second term: rc=$rc exit=$(cat "$C/osecond.exit" 2>/dev/null) reason=$(field "$C/osecond" reason) signal=$(field "$C/osecond" signal)"
  check "sigtab second term: .exit 143 once" '[ "$(cat $C/osecond.exit 2>/dev/null)" = 143 ]' "$C/osecond"
  check "sigtab second term: pirun rc 143" '[ "$rc" = 143 ]' "$C/osecond"
  check "sigtab second term: reason killed signal TERM" '[ "$(field $C/osecond reason)" = killed ] && [ "$(field $C/osecond signal)" = TERM ]' "$C/osecond"
  set +m
}

_sigtab_passive() {  # _sigtab_passive NAME GROUP(stop|discard): signal during pi; run completes 0/finished
  local sig=$1 grp=$2 o=$C/out_$1 bg ppid childpid rc i st seenT
  set -m
  runp --out "$o" --prompt slowfinish >"$C/run_$sig.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  childpid=
  i=0
  while [ $i -lt 100 ]; do
    childpid=$(field "$o" child)
    [ -n "$childpid" ] && [ "$childpid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(field "$o" pid)
  bg_record "$ppid"
  bg_record "$childpid"
  check "sigtab $sig: child and pirun pid seen" '[ -n "$childpid" ] && [ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -"$sig" "$ppid" 2>/dev/null
  if [ "$grp" = stop ]; then
    i=0; st=
    while [ $i -lt 15 ]; do
      st=$(ps -o stat= -p "$ppid" 2>/dev/null | tr -d ' ')
      sleep 0.2; i=$((i+1))
    done
    echo "     sigtab $sig: stat=$st (informational; job control may mask T)"
    kill -CONT "$ppid" 2>/dev/null
  fi
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$o.exit" ]; do sleep 0.2; i=$((i+1)); done
  echo "     sigtab $sig: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) reason=$(field "$o" reason)"
  check "sigtab $sig: .exit 0" '[ "$(cat $o.exit 2>/dev/null)" = 0 ]' "$o"
  check "sigtab $sig: pirun rc 0" '[ "$rc" = 0 ]' "$o"
  check "sigtab $sig: reason finished" '[ "$(field $o reason)" = finished ]' "$o"
  set +m
}

_sigtab_phase() {  # _sigtab_phase NAME PHASE(slotwait|hold|report)
  local sig=$1 phase=$2 num want o=$C/out_${sig}_$2 bg ppid rc i dummy
  num=$(kill -l "$sig"); want=$((128+num))
  set -m
  if [ "$phase" = slotwait ]; then
    PIHARDCAP=1 runp --out "$o" --retry-on '"finalError":"503' --tries 3 --backoff 3 --prompt flaky >"$C/run.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    i=0
    while [ $i -lt 100 ] && ! grep -q "retry in" "$o.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    ppid=$(field "$o" pid)
    bg_record "$ppid"
    sleep 600 &
    dummy=$!
    bg_record "$dummy"
    if [ ! -e "$PISLOTS/s1" ]; then
      mkdir "$PISLOTS/s1" 2>/dev/null
      printf '%s\n' "$dummy" > "$PISLOTS/s1/pid"
      printf 'ember\n' > "$PISLOTS/s1/pool"
    fi
    i=0
    while [ $i -lt 25 ]; do sleep 0.2; i=$((i+1)); done
  elif [ "$phase" = hold ]; then
    PIHARDCAP=1 runp --out "$o" --hold-on ALL_TARGETS_SKIPPED --hold 3 --max-hold 60 --tries 3 --prompt cap >"$C/run.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    i=0
    while [ $i -lt 100 ] && ! grep -q "hold until" "$o.model" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
    ppid=$(field "$o" pid)
    bg_record "$ppid"
    sleep 600 &
    dummy=$!
    bg_record "$dummy"
    if [ ! -e "$PISLOTS/s1" ]; then
      mkdir "$PISLOTS/s1" 2>/dev/null
      printf '%s\n' "$dummy" > "$PISLOTS/s1/pid"
      printf 'ember\n' > "$PISLOTS/s1/pool"
    fi
    i=0
    while [ $i -lt 15 ] && kill -0 "$ppid" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  else
    cat > "$C/slow_${sig}.py" <<PYEOF2
import time
open("$C/rep_${sig}.started", "w").write("started\n")
time.sleep(6)
print("done")
PYEOF2
    runp --out "$o" --report "$C/slow_${sig}.py" --prompt finish >"$C/run.log" 2>&1 &
    bg=$!
    bg_record "$bg"
    i=0
    while [ $i -lt 100 ] && [ ! -e "$C/rep_${sig}.started" ]; do sleep 0.2; i=$((i+1)); done
    ppid=$(field "$o" pid)
    bg_record "$ppid"
  fi
  check "sigtab $sig $phase: pirun pid seen" '[ -n "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -"$sig" "$ppid" 2>/dev/null
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$o.exit" ]; do sleep 0.2; i=$((i+1)); done
  echo "     sigtab $sig $phase: rc=$rc exit=$(cat "$o.exit" 2>/dev/null) reason=$(field "$o" reason) signal=$(field "$o" signal)"
  check "sigtab $sig $phase: .exit $want" '[ "$(cat $o.exit 2>/dev/null)" = "$want" ]' "$o"
  check "sigtab $sig $phase: pirun rc $want" '[ "$rc" = "$want" ]' "$o"
  check "sigtab $sig $phase: .stop exit equals .exit" '[ "$(field $o exit)" = "$(cat $o.exit 2>/dev/null)" ]' "$o"
  check "sigtab $sig $phase: reason killed signal $sig" '[ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = "$sig" ]' "$o"
  if [ -n "$dummy" ]; then kill "$dummy" 2>/dev/null; wait "$dummy" 2>/dev/null; rm -rf "$PISLOTS/s1"; fi
  assert_clean "$o" "$want"
  set +m
}

for _sigtab_name in ILL TRAP EMT FPE BUS SEGV SYS; do
  eval "t_sigtab_${_sigtab_name}() { _sigtab_run ${_sigtab_name} fault; }"
done
for _sigtab_name in HUP INT QUIT ABRT PIPE ALRM TERM XCPU XFSZ VTALRM PROF USR1 USR2; do
  eval "t_sigtab_${_sigtab_name}() { _sigtab_run ${_sigtab_name} term; }"
done
for _sigtab_name in TSTP TTIN TTOU; do
  eval "t_sigtab_${_sigtab_name}() { _sigtab_passive ${_sigtab_name} stop; }"
done
for _sigtab_name in URG CONT CHLD IO WINCH INFO; do
  eval "t_sigtab_${_sigtab_name}() { _sigtab_passive ${_sigtab_name} discard; }"
done
for _sigtab_name in TERM XFSZ USR2; do
  for _sigtab_phase_name in slotwait hold report; do
    eval "t_sigtab_${_sigtab_name}_${_sigtab_phase_name}() { _sigtab_phase ${_sigtab_name} ${_sigtab_phase_name}; }"
  done
done
unset _sigtab_name _sigtab_phase_name

t_signal_term_in_reexec_records_killed() {
  # r5k cycle 1 (exha/F-P1-4): TERM during the python re-exec step must be
  # recorded by a watcher started before the re-exec: .exit 137, .stop
  # ended/killed/KILL naming the pirun pid, previous .exit 0 gone, no lock.
  # A python3 shim parks only on the re-exec call (its -c text has execv);
  # every other python3 call passes through to the real python3. The shim
  # is exec'd by pirun, so its pid is the pirun pid; it clears any TERM
  # trap and the test checks none is installed, then sends TERM to that
  # recorded pid only and releases the park.
  local o="$C/out" bg="" ppid="" rc=98 hit=0 seen=0 lockgone=0 i=0 realpy=""
  realpy=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(/usr/bin/python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null);; esac
  printf '0\n' > "$o.exit"
  printf '%s\n' '{"state": "ended", "pid": 424242, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0}' > "$o.stop"
  mkdir -p "$C/reexecbin"
  cat > "$C/reexecbin/python3" <<EOSHIM
#!/bin/bash
set -u
# Park only the pass-2 re-exec stub (PIRUN_REEXEC=1 in its environment,
# --out as its last pirun option): the r9-4 early pass-1 INT/QUIT reset
# re-exec uses the same execv text but runs before the lock, with no
# PIRUN_REEXEC and --out elsewhere in argv, and must pass through.
case "\${PIRUN_REEXEC:-} \$*" in
  "1 "*execv*" --out "*)
    trap - TERM 2>/dev/null
    trap -p TERM > "$C/reexec.trap" 2>/dev/null
    echo \$\$ > "$C/reexec.pid"
    : > "$C/reexec.hit"
    _ri=0
    while [ ! -e "$C/reexec.go" ] && [ \$_ri -lt 600 ]; do sleep 0.05; _ri=\$(( _ri+1 )); done
    ;;
esac
exec "$realpy" "\$@"
EOSHIM
  chmod +x "$C/reexecbin/python3"
  set -m
  PATH="$C/reexecbin:$PATH" runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do
    if [ -e "$C/reexec.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(cat "$C/reexec.pid" 2>/dev/null)
  bg_record "$ppid"
  echo "     reexec term: hit=$hit ppid=$ppid bg=$bg exit_at_park=$(cat $o.exit 2>/dev/null)"
  check "reexec term: python re-exec step parked with pirun pid" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  check "reexec term: shim has no TERM trap (default action)" '[ -e "$C/reexec.trap" ] && [ ! -s "$C/reexec.trap" ]' "$o"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  : > "$C/reexec.go"
  if _wait_bg "$bg" 100; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 150 ] && [ -n "$ppid" ]; do
    if [ "$(cat $o.exit 2>/dev/null)" = 137 ] && [ "$(field $o pid 2>/dev/null)" = "$ppid" ]; then seen=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  i=0
  while [ $i -lt 100 ]; do [ ! -e "$o.lock" ] && { lockgone=1; break; }; sleep 0.2; i=$((i+1)); done
  set +m
  echo "     reexec term: rc=$rc seen=$seen lockgone=$lockgone ppid=$ppid exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null)"
  check "reexec term: pirun died by TERM (rc 143)" '[ "$rc" = 143 ]' "$o"
  check "reexec term: .exit 137 (watcher record, old 0 gone)" '[ "$seen" = 1 ] && [ "$(cat $o.exit 2>/dev/null)" = 137 ]' "$o"
  check "reexec term: .stop ended pid is pirun pid exit 137 killed KILL" '[ "$(field $o state)" = ended ] && [ "$(field $o pid)" = "$ppid" ] && [ "$(field $o exit)" = 137 ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = KILL ]' "$o"
  check "reexec term: .exit and .stop agree" '[ "$(cat $o.exit 2>/dev/null)" = "$(field $o exit)" ] && [ -n "$(field $o exit)" ]' "$o"
  check "reexec term: no lock dir remains" '[ "$lockgone" = 1 ] && [ ! -e "$o.lock" ]' "$o"
}

t_reexec_single_lock_single_watcher() {
  # r5k cycle 2: pass 2 must not take the lock again, must not start a
  # second watcher and must not clear again. A python3 shim logs each
  # `watch` verb call (with its STARTED argument) and passes through to
  # the real python3. A normal fake-pi run must show exactly one watch
  # call, end 0 with .exit/.stop agreeing, no lock left, and the .stop
  # started value equal to the value the watcher was given (STARTED
  # carried across the re-exec). Characterization on HEAD: a single
  # watch call and agreeing records already hold there, so the watcher
  # count alone is not red; STARTED equality is what the carry fixes.
  local rc=0 i=0 nwatch=0 wstarted="" dstarted="" realpy=""
  realpy=
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(/usr/bin/python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null);; esac
  mkdir -p "$C/watchbin"
  cat > "$C/watchbin/python3" <<EOSHIM
#!/bin/bash
set -u
case "\${5:-}" in
  watch)
    printf '%s\n' "\${8:-}" >> "$C/watchcalls.log"
    _rp=; [ -n "\${PIRUN_REEXEC:-}" ] && _rp=1; printf 'REEXEC=%s VERB=%s OUT=%s\n' "$_rp" "\${5:-}" "\${6:-}" >> "$C/watchargv.log"
    ;;
esac
exec "$realpy" "\$@"
EOSHIM
  chmod +x "$C/watchbin/python3"
  PIREPORTTO=zz-notanum PATH="$C/watchbin:$PATH" runp --prompt finish >"$C/run.log" 2>&1; rc=$?
  nwatch=0; [ -f "$C/watchcalls.log" ] && nwatch=$(wc -l < "$C/watchcalls.log" | tr -d ' ')
  wstarted=""; [ -f "$C/watchcalls.log" ] && wstarted=$(head -1 "$C/watchcalls.log")
  dstarted=$(field "$C/out" started 2>/dev/null)
  i=0
  while [ $i -lt 50 ] && [ -e "$C/out.lock" ]; do sleep 0.2; i=$((i+1)); done
  echo "     reexec single: rc=$rc nwatch=$nwatch wstarted=$wstarted dstarted=$dstarted exit=$(cat $C/out.exit 2>/dev/null) stop=$(cat $C/out.stop 2>/dev/null)"
  check "reexec single: run ends 0 finished" '[ "$rc" = 0 ] && [ "$(field $C/out reason)" = finished ]' "$C/out"
  check "reexec single: exactly one watcher started" '[ "$nwatch" = 1 ]' "$C/out"
  check "reexec single: .stop started equals watcher STARTED (carried across re-exec)" '[ -n "$wstarted" ] && [ "$wstarted" = "$dstarted" ]' "$C/out"
  check "reexec single: .stop started is a real timestamp, not the epoch fallback" 'case "$dstarted" in 1970-01-01T00:00:00Z) false;; *) [ -n "$dstarted" ];; esac' "$C/out"
  check "reexec single: watcher started from pass 1 (no PIRUN_REEXEC)" 'grep -q "^REEXEC= VERB=watch " "$C/watchargv.log" 2>/dev/null && [ "$(grep -c "^REEXEC=" "$C/watchargv.log")" = 1 ]' "$C/out"
  check "reexec single: pass 1 env note is not written twice" '[ "$(grep -c "is not a whole number" "$C/out.model" 2>/dev/null)" = 1 ]' "$C/out"
  check "reexec single: .exit and .stop agree 0" '[ "$(cat $C/out.exit 2>/dev/null)" = 0 ] && [ "$(field $C/out exit)" = 0 ]' "$C/out"
  check "reexec single: no lock left" '[ ! -e "$C/out.lock" ]' "$C/out"
  check "reexec single: no PIRUN_STARTED leak to pi" '[ ! -s "$FAKELOG.reexec" ] || ! grep -q PIRUN_STARTED "$FAKELOG.reexec" 2>/dev/null' "$C/out"
}

t_reexec_signal_before_exec_not_lost() {
  # r5k cycle 3: a TERM caught by pass 1's deferred trap between the
  # watcher call and the exec must not be lost by the exec. Deterministic
  # park: a BASH_ENV DEBUG hook parks the shell at the `unset
  # _paths_slots...` command, which runs after the lock pid write, the
  # synchronous watcher call and the .paths write, and before the
  # re-exec. The hook is installed only for pass 1 (PIRUN_REEXEC unset);
  # pass 2 has PIRUN_REEXEC=1 and does not park. The carried signal is
  # replayed in pass 2 (sig_replay), so the run ends 143 killed TERM
  # through fin, .exit/.stop agree, pi never starts, no lock left.
  # New-path coverage: on HEAD the park command does not exist (the
  # re-exec precedes it), so the hook never fires there.
  local o="$C/out" bg="" ppid="" rc=98 hit=0 i=0
  rm -f "$FAKELOG" "$FAKELOG.all"
  cat > "$C/beforeexec.hook" <<EOSH
_bepark() {
  [ "\${PIRUN_REEXEC:-}" = 1 ] && return
  case "\$BASH_COMMAND" in
    "unset _paths_slots _paths_state _paths_holds"*)
      mkdir "$C/beforeexec.once" 2>/dev/null || return
      echo \$\$ > "$C/beforeexec.pid"
      : > "$C/beforeexec.hit"
      _bi=0
      while [ ! -e "$C/beforeexec.go" ] && [ \$_bi -lt 600 ]; do sleep 0.05; _bi=\$(( _bi+1 )); done
      ;;
  esac
}
trap _bepark DEBUG
EOSH
  export BASH_ENV="$C/beforeexec.hook"
  set -m
  runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ]; do
    if [ -e "$C/beforeexec.hit" ]; then hit=1; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  ppid=$(cat "$C/beforeexec.pid" 2>/dev/null)
  bg_record "$ppid"
  echo "     before exec: hit=$hit ppid=$ppid bg=$bg lockpid=$(cat $o.lock/pid 2>/dev/null)"
  check "before exec: pass 1 parked after watcher, before re-exec" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  check "before exec: lock pid is the parked pirun pid" '[ "$(cat $o.lock/pid 2>/dev/null)" = "$ppid" ]' "$o"
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  : > "$C/beforeexec.go"
  if _wait_bg "$bg" 150; then wait "$bg" 2>/dev/null; rc=$?; else kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=99; fi
  i=0
  while [ $i -lt 100 ]; do [ ! -e "$o.lock" ] && break; sleep 0.2; i=$((i+1)); done
  set +m
  unset BASH_ENV
  echo "     before exec: rc=$rc exit=$(cat $o.exit 2>/dev/null) stop=$(cat $o.stop 2>/dev/null) fakelog=$([ -f "$FAKELOG.all" ] && echo yes || echo no)"
  check "before exec: run ends 143 (carried TERM replayed)" '[ "$rc" = 143 ]' "$o"
  check "before exec: .exit 143" '[ "$(cat $o.exit 2>/dev/null)" = 143 ]' "$o"
  check "before exec: .stop ended exit 143 killed TERM pid is pirun pid" '[ "$(field $o state)" = ended ] && [ "$(field $o exit)" = 143 ] && [ "$(field $o reason)" = killed ] && [ "$(field $o signal)" = TERM ] && [ "$(field $o pid)" = "$ppid" ]' "$o"
  check "before exec: .exit and .stop agree" '[ "$(cat $o.exit 2>/dev/null)" = "$(field $o exit)" ] && [ -n "$(field $o exit)" ]' "$o"
  check "before exec: pi never started (no fake pi log)" '[ ! -e "$FAKELOG.all" ] && [ ! -e "$FAKELOG" ]' "$o"
  check "before exec: no lock left" '[ ! -e "$o.lock" ]' "$o"
}

t_doc_timeout_verdict_milliseconds() {
  # r5l cycle 3 (docs): the header (lines 1-120) and README both say the
  # timeout verdict uses elapsed time in milliseconds, and both state the
  # residual (a 124 from pi itself within about 0.1 s before the bound may
  # be called a timeout, because timeout(1)'s clock starts a little after
  # the t0 stamp).
  local hdr readme
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  check "doc verdict ms: header verdict uses elapsed milliseconds" 'printf "%s" "$hdr" | grep -qiE "timeout verdict[^.]*milliseconds|elapsed[^.]*milliseconds|milliseconds[^.]*timeout|verdict[^.]*ms[^.]*elapsed|elapsed time in milliseconds"' ""
  check "doc verdict ms: header states residual 0.1s before bound" 'printf "%s" "$hdr" | grep -qiE "0\.1 s[^.]*before the bound|within about 0\.1[^.]*before[^.]*bound|may be called a timeout|before the bound[^.]*called[^.]*timeout"' ""
  check "doc verdict ms: header timeout row/para mentions residual clock starts after t0" 'printf "%s" "$hdr" | grep -qiE "clock starts[^.]*after[^.]*t0|after the t0 stamp|spawn of the wrapper[^.]*timeout"' ""
  check "doc verdict ms: readme verdict uses elapsed milliseconds" 'printf "%s" "$readme" | grep -qiE "timeout verdict[^.]*milliseconds|elapsed[^.]*milliseconds|milliseconds[^.]*timeout|verdict[^.]*ms[^.]*elapsed|elapsed time in milliseconds"' ""
  check "doc verdict ms: readme states residual 0.1s before bound" 'printf "%s" "$readme" | grep -qiE "0\.1 s[^.]*before the bound|within about 0\.1[^.]*before[^.]*bound|may be called a timeout|before the bound[^.]*called[^.]*timeout"' ""
  check "doc verdict ms: readme timeout row no longer whole-seconds only" '! printf "%s" "$readme" | grep -qE "once the bound is reached \(elapsed at least the timeout\)"' ""
}

t_doc_reexec_after_lock_watcher() {
  # r5k cycle 4 (docs), style of t_doc_reexec_signal_rule: the header
  # (lines 1-120) and README say the lock and the watcher are taken
  # before the re-exec, so a signal during the re-exec is recorded as
  # 137 killed KILL and the old record is cleared.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hdr rtext
  [ -f "$readme" ] || { check "doc reexec order: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc reexec order: pirun.sh exists" 'false' ""; return; }
  hdr=$(sed -n '1,120p' "$pirun" | sed 's/^# //' | tr '\n' ' ')
  rtext=$(cat "$readme")
  check "doc reexec order: header says lock before re-exec" 'printf "%s" "$hdr" | grep -qiE "lock[^.]*before[^.]*re-exec|before the re-exec[^.]*lock"' ""
  check "doc reexec order: header says watcher before re-exec" 'printf "%s" "$hdr" | grep -qiE "watcher[^.]*before[^.]*re-exec|before the re-exec[^.]*watcher"' ""
  check "doc reexec order: header says signal during re-exec recorded 137 killed KILL" 'printf "%s" "$hdr" | grep -qiE "during the re-exec[^.]*137[^.]*killed[^.]*KILL|during the python[^.]*137[^.]*killed[^.]*KILL"' ""
  check "doc reexec order: header says old record cleared before re-exec" 'printf "%s" "$hdr" | grep -qiE "old record[^.]*cleared[^.]*re-exec|clears?[^.]*old[^.]*before[^.]*re-exec"' ""
  check "doc reexec order: README says lock before re-exec" 'printf "%s" "$rtext" | grep -qiE "lock[^.]*before[^.]*re-exec|before the re-exec[^.]*lock"' ""
  check "doc reexec order: README says watcher before re-exec" 'printf "%s" "$rtext" | grep -qiE "watcher[^.]*before[^.]*re-exec|before the re-exec[^.]*watcher"' ""
  check "doc reexec order: README says signal during re-exec recorded 137 killed KILL" 'printf "%s" "$rtext" | grep -qiE "during the re-exec[^.]*137[^.]*killed[^.]*KILL|during the python[^.]*137[^.]*killed[^.]*KILL"' ""
  check "doc reexec order: README says old record cleared before re-exec" 'printf "%s" "$rtext" | grep -qiE "old record[^.]*cleared[^.]*re-exec|clears?[^.]*old[^.]*before[^.]*re-exec"' ""
  return 0
}


# r5n cycle 5 (doc, red first): README has an "## Environment" section
# before "## Install and test" (one table: variable, default, policy,
# below-1 behaviour, 9-digit rule; every env var named in the design)
# and the pirun.sh header carries one short paragraph saying the same.
t_doc_outputs_paths_and_report_exception() {
  # r6-7 cycles 5+6 RED (docs): (5) PREFIX.paths is written (pirun.sh
  # ~:773, absolute PISLOTS/PISTATE/PIHOLDS, never removed) and must be
  # named in both outputs lists with what it holds and that it is left in
  # place; (6) with --report a usage or launch failure writes no
  # PREFIX.report.md (report() returns None without an events file) yet
  # .exit/.stop are still written - both places must state that exception.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hdr="" rsec=""
  hdr=$(sed -n '1,110p' "$pirun" | sed 's/^# //' | tr '\n' ' ')
  rsec=$(awk '/^## What it writes/,/^## Stop reasons/' "$readme")
  [ -n "$rsec" ] || rsec=$(cat "$readme")
  check "doc outputs: README names PREFIX.paths" 'printf "%s" "$rsec" | grep -q "PREFIX.paths"' ""
  check "doc outputs: README paths row says what it holds" 'printf "%s" "$rsec" | grep -q "PISLOTS" && printf "%s" "$rsec" | grep -q "PISTATE" && printf "%s" "$rsec" | grep -q "PIHOLDS"' ""
  check "doc outputs: README says paths left in place after the run" 'printf "%s" "$rsec" | grep -qiE "left in place|not (removed|deleted)|kept after the run"' ""
  check "doc outputs: header names PREFIX.paths" 'printf "%s" "$hdr" | grep -q "PREFIX.paths"' ""
  check "doc outputs: header paths line says what it holds" 'printf "%s" "$hdr" | grep -q "PISLOTS" && printf "%s" "$hdr" | grep -q "PISTATE" && printf "%s" "$hdr" | grep -q "PIHOLDS"' ""
  check "doc outputs: header says paths left in place after the run" 'printf "%s" "$hdr" | grep -qiE "left in place|not (removed|deleted)|kept after the run"' ""
  check "doc report exception: README row states no report on usage/launch failure" 'printf "%s" "$rsec" | grep -qiE "no [^.]*(report\.md|report)[^.]*usage|usage[^.]*no [^.]*(report\.md|report)|launch[^.]*no [^.]*(report\.md|report)|failed before pi started[^.]*report|before pi started[^.]*no [^.]*(report\.md|report)"' ""
  check "doc report exception: README states .exit and .stop still written" 'printf "%s" "$rsec" | grep -qiE "\.exit[^.]*\.stop[^.]*still|\.stop[^.]*\.exit[^.]*still"' ""
  check "doc report exception: header states no report on usage/launch failure" 'printf "%s" "$hdr" | grep -qiE "no [^.]*(report\.md|report)[^.]*usage|usage[^.]*no [^.]*(report\.md|report)|launch[^.]*no [^.]*(report\.md|report)|failed before pi started[^.]*report|before pi started[^.]*no [^.]*(report\.md|report)"' ""
  check "doc report exception: header states .exit and .stop still written" 'printf "%s" "$hdr" | grep -qiE "\.exit[^.]*\.stop[^.]*still|\.stop[^.]*\.exit[^.]*still"' ""
  return 0
}

t_report_usage_failure_no_reportmd() {
  # r6-7 cycle 6 (characterization): a usage failure with --report gives
  # exit 2, .exit and .stop present, and no .report.md (report() returns
  # None without an events file). Pins current behaviour; passes on HEAD.
  local rc=0
  printf 'import sys\nprint("report of", sum(1 for _ in open(sys.argv[1])), "events")\n' > "$C/extract.py"
  runp --report "$C/extract.py" --tries 0 --prompt finish >"$C/run.log" 2>&1; rc=$?
  check "report usage: rc 2" '[ $rc = 2 ]' "$C/out"
  check "report usage: .exit 2 present" '[ "$(cat $C/out.exit 2>/dev/null)" = 2 ]' "$C/out"
  check "report usage: .stop present exit 2" '[ -f "$C/out.stop" ] && [ "$(field $C/out exit)" = 2 ]' "$C/out"
  check "report usage: no .report.md" '[ ! -e "$C/out.report.md" ]' "$C/out"
  return 0
}


t_doc_env_table() {
  local hdr readme envsec var rowvars missing=""
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  readme=$(cat "$HERE/README.md")
  envsec=$(awk '/^## Environment/,/^## Install and test/' "$HERE/README.md")
  check "doc env: section exists before Install" '[ -n "$envsec" ] && printf "%s" "$envsec" | grep -q "^## Environment"' ""
  check "doc env: 9-digit rule in section" 'printf "%s" "$envsec" | grep -q "at most 9 digits"' ""
  check "doc env: refuse policy wording" 'printf "%s" "$envsec" | grep -qi "refuse" && printf "%s" "$envsec" | grep -q "exit 2"' ""
  check "doc env: default-with-note policy wording" 'printf "%s" "$envsec" | grep -qi "default with a note" && printf "%s" "$envsec" | grep -q "PREFIX.model"' ""
  check "doc env: flag policy wording" 'printf "%s" "$envsec" | grep -qi "flag"' ""
  for var in PIWAIT PIPOOLSTART PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PICPUHI PICPULO PICPUWIN PICPUSTEP PISTARTS PIHARDCAP PIREPORTTO PISLOTGRACE PIMAXRESUME PIHOLDDEFAULT PIRESUME PILEAN; do
    rowvars=$(printf "%s" "$envsec" | grep "$var" || true)
    if [ -z "$rowvars" ]; then missing="$missing $var"
    elif [ "$var" = PIHOLDDEFAULT ] || [ "$var" = PIRESUME ] || [ "$var" = PILEAN ]; then
      printf "%s" "$rowvars" | grep -qi "flag" || missing="$missing $var"
    elif [ "$var" = PIREPORTTO ] || [ "$var" = PISLOTGRACE ] || [ "$var" = PIMAXRESUME ]; then
      printf "%s" "$rowvars" | grep -qi "default" || missing="$missing $var"
    else
      printf "%s" "$rowvars" | grep -qi "refuse" || missing="$missing $var"
    fi
  done
  check "doc env: a row for every variable with its policy word" '[ -z "$missing" ]' ""
  check "doc env: header paragraph names the rule" 'printf "%s" "$hdr" | grep -q "at most 9 digits"' ""
  check "doc env: header paragraph refuse exit 2" 'printf "%s" "$hdr" | grep -qi "refuse-group vars" && printf "%s" "$hdr" | grep -q "exit 2 before any slot is taken"' ""
  check "doc env: header paragraph default note" 'printf "%s" "$hdr" | grep -qi "default-group vars" && printf "%s" "$hdr" | grep -q "one note line to PREFIX.model"' ""
  # r6-7 cycle 2 RED: per row, pin the Default cell and the below-1 cell
  # against the values the code uses. Pinned literals (comment points at
  # the env_num calls / clamps in pirun.sh):
  #   PIWAIT env_num 20 (~:823), clamp to 1 (~:828);
  #   PIPOOLSTART env_num 3 (~:819), clamp to 1 (~:826);
  #   PIPOOLMAX env_num 12 (~:819), below start becomes start (~:826);
  #   PIPOOLSTEP env_num 300, PICPUHI 80, PICPULO 70, PICPUWIN 180,
  #   PICPUSTEP 15, PISTARTS 2 (clamp 1), PIHARDCAP (none, clamp 1);
  #   PIPOOLIDLE env_num 3600; PIREPORTTO env_num 300 + clamp to 300
  #   (~:699); PISLOTGRACE env_num 5; PIMAXRESUME env_num 2 (~:700-701);
  #   flags PIHOLDDEFAULT/PIRESUME/PILEAN default 1 in code.
  # Row text may wrap only within the single table line; matching is
  # per-variable on that variable's own table line.
  local wantdef="" wantlow=""
  for var in PIWAIT PIPOOLSTART PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PICPUHI PICPULO PICPUWIN PICPUSTEP PISTARTS PIHARDCAP PIREPORTTO PISLOTGRACE PIMAXRESUME PIHOLDDEFAULT PIRESUME PILEAN; do
    case $var in
      PIWAIT) wantdef="20"; wantlow="counts as 1";;
      PIPOOLSTART) wantdef="3"; wantlow="counts as 1";;
      PIPOOLMAX) wantdef="12"; wantlow="below";;
      PIPOOLSTEP) wantdef="300"; wantlow="used as given (0)";;
      PIPOOLIDLE) wantdef="3600"; wantlow="used as given (0)";;
      PICPUHI) wantdef="80"; wantlow="used as given (0)";;
      PICPULO) wantdef="70"; wantlow="used as given (0)";;
      PICPUWIN) wantdef="180"; wantlow="used as given (0)";;
      PICPUSTEP) wantdef="15"; wantlow="used as given (0)";;
      PISTARTS) wantdef="2"; wantlow="counts as 1";;
      PIHARDCAP) wantdef="(none)"; wantlow="counts as 1";;
      PIREPORTTO) wantdef="300"; wantlow="300";;
      PISLOTGRACE) wantdef="5"; wantlow="stays 0";;
      PIMAXRESUME) wantdef="2"; wantlow="stays 0";;
      PIHOLDDEFAULT) wantdef="1"; wantlow="turns it off";;
      PIRESUME) wantdef="1"; wantlow="turns it off";;
      PILEAN) wantdef="1"; wantlow="turns it off";;
    esac
    rowvars=$(printf "%s" "$envsec" | grep -F "| \`$var\`" | head -1)
    if [ -z "$rowvars" ]; then rowvars=$(printf "%s" "$envsec" | grep "$var" | head -1); fi
    check "doc env cell $var: Default cell" 'printf "%s" "$rowvars" | grep -qF "| $wantdef |"' ""
    check "doc env cell $var: below-1 cell" 'printf "%s" "$rowvars" | grep -qF "$wantlow"' ""
  done
}


t_doc_usage_shows_session_dir() {
  # r5p cycle 2 (docs): the usage command in the pirun.sh header and in
  # README shows the default (--session-dir), not --no-session; both say
  # PIRESUME=0 gives --no-session. --help prints header lines 4-6, so also
  # check its output carries no --no-session command item.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hline rline help rc
  hline=$(sed -n '9p' "$pirun")
  rline=$(grep -F -- 'sandbox-exec -f PROFILE BIN' "$readme" | head -1)
  help=$("$PIRUN" --help 2>&1 >/dev/null); rc=$?
  check "doc usage session: header command shows --session-dir" 'printf "%s" "$hline" | grep -q -- "--session-dir"' ""
  check "doc usage session: header command does not show --no-session" '! printf "%s" "$hline" | grep -q -- "--no-session"' ""
  check "doc usage session: README command shows --session-dir" 'printf "%s" "$rline" | grep -q -- "--session-dir"' ""
  check "doc usage session: README command does not show --no-session" '! printf "%s" "$rline" | grep -q -- "--no-session"' ""
  check "doc usage session: header says PIRESUME=0 gives --no-session" 'grep -q "PIRESUME=0" "$pirun" && grep -q -- "--no-session" "$pirun"' ""
  check "doc usage session: README says PIRESUME=0 gives --no-session" 'grep -q "PIRESUME=0" "$readme" && grep -q -- "--no-session" "$readme"' ""
  check "doc usage session: --help exits 2" '[ "$rc" = 2 ]' ""
  check "doc usage session: --help output has no --no-session" '! printf "%s" "$help" | grep -q -- "--no-session"' ""
}


t_doc_piheavy_usage() {
  # r6-6 cycle 6 (docs): piheavy.sh header and README PATH-shim section both
  # state (a) no args or a dash-first first arg exits 2 with a usage line,
  # and (b) a signal during the slot wait is handled at once.
  local readme=$HERE/README.md heavy=$HERE/piheavy.sh hdr sec
  hdr=$(sed -n '1,30p' "$heavy" | sed 's/^# //' | tr '\n' ' ')
  sec=$(awk '/^## PATH shim and `piheavy\.sh`/{f=1} /^## Environment/{f=0} f' "$readme")
  check "doc piheavy usage: header says no args exits 2 with usage" 'printf "%s" "$hdr" | grep -qiE "no args|no command" && printf "%s" "$hdr" | grep -qiE "exit 2|exits 2"' ""
  check "doc piheavy usage: header says dash-first exits 2 with usage" 'printf "%s" "$hdr" | grep -qiE "dash-first|leading dash|option-like" && printf "%s" "$hdr" | grep -qiE "exit 2|exits 2"' ""
  check "doc piheavy usage: header says usage line" 'printf "%s" "$hdr" | grep -qiE "usage line|usage: piheavy"' ""
  check "doc piheavy usage: header says signal during wait handled at once" 'printf "%s" "$hdr" | grep -qiE "during the (slot )?wait[^.]*at once|slot wait[^.]*immediate|wait interrupted[^.]*at once|handled at once[^.]*wait"' ""
  check "doc piheavy usage: README says no args exits 2 with usage" 'printf "%s" "$sec" | grep -qiE "no args|no command" && printf "%s" "$sec" | grep -qiE "exit 2|exits 2"' ""
  check "doc piheavy usage: README says dash-first exits 2 with usage" 'printf "%s" "$sec" | grep -qiE "dash-first|leading dash|option-like" && printf "%s" "$sec" | grep -qiE "exit 2|exits 2"' ""
  check "doc piheavy usage: README says usage line" 'printf "%s" "$sec" | grep -qiE "usage line|usage: piheavy"' ""
  check "doc piheavy usage: README says signal during wait handled at once" 'printf "%s" "$sec" | grep -qiE "during the (slot )?wait[^.]*at once|slot wait[^.]*immediate|wait interrupted[^.]*at once|handled at once[^.]*wait"' ""
}

t_doc_piheavy_signals_and_reclaim() {
  # r5p cycle 3 (docs): piheavy.sh header and README PATH-shim section both
  # state (a) only TERM/INT/HUP are forwarded; any other signal takes its
  # default action, the shim dies and the child is not signalled; and
  # (b) a slot dir h<n> whose owner died is reclaimed by reap() (pid_gone
  # on the pid file, under the .reap.<name> guard, PISLOTGRACE for pidless).
  local readme=$HERE/README.md heavy=$HERE/piheavy.sh hdr sec
  hdr=$(sed -n '1,20p' "$heavy" | sed 's/^# //' | tr '\n' ' ')
  sec=$(awk '/^## PATH shim and `piheavy\.sh`/{f=1} /^## Environment/{f=0} f' "$readme")
  check "doc piheavy: header says any other signal dies unsignalling child" 'printf "%s" "$hdr" | grep -qiE "any other signal[^.]*default action|other signals[^.]*not (forwarded|trapped)|untrapped signal[^.]*dies|die[^.]*child is not signalled"' ""
  check "doc piheavy: header says child not signalled on untrapped signal" 'printf "%s" "$hdr" | grep -qiE "child is not signalled|not signalled|does not forward|no forwarding"' ""
  check "doc piheavy: header names reap reclaim of dead-owner slot" 'printf "%s" "$hdr" | grep -qiE "reap\(\)[^.]*reclaim|reclaim[^.]*reap|dead owner[^.]*reap|owner.*gone.*reap"' ""
  check "doc piheavy: README section says any other signal dies unsignalling child" 'printf "%s" "$sec" | grep -qiE "any other signal[^.]*default action|other signals[^.]*not (forwarded|trapped)|untrapped signal[^.]*dies|die[^.]*child is not signalled"' ""
  check "doc piheavy: README section says child not signalled on untrapped signal" 'printf "%s" "$sec" | grep -qiE "child is not signalled|not signalled|does not forward|no forwarding"' ""
  check "doc piheavy: README section names reap reclaim of dead-owner slot" 'printf "%s" "$sec" | grep -qiE "reap\(\)[^.]*reclaim|reclaim[^.]*reap|dead owner[^.]*reap|owner.*gone.*reap"' ""
  check "doc piheavy: header still forwards TERM/INT/HUP" 'printf "%s" "$hdr" | grep -q "SIGTERM/SIGINT/SIGHUP"' ""
}


_out_lock_case() { # _out_lock_case MODE: seed $C/o.lock per MODE, run pirun --out $C/o with PISLOTGRACE=30; sets OL_RC (OL_SKIP=1 when the eperm row cannot run here)
  local mode=$1
  OL_RC=98; OL_SKIP=
  rm -rf "${C:?}/o.lock"
  rm -f "${C:?}/o.exit" "${C:?}/o.stop" "${C:?}/o.model" "${C:?}/o.stderr" "${C:?}/o.events.jsonl" "${C:?}/o.paths" "${C:?}/o.child"
  mkdir -p "${C:?}/o.lock"
  case $mode in
    fresh) : ;;
    old) python3 -I -B -c 'import os,sys,time; t=time.time()-60; os.utime(sys.argv[1], (t, t))' "${C:?}/o.lock" ;;
    eperm) printf '1\n' > "${C:?}/o.lock/pid" ;;
  esac
  check "outlock $mode setup: lock seeded under case dir" '[ -d "$C/o.lock" ]' "$C/o"
  case $mode in
    fresh) check "outlock fresh setup: pidless" '[ ! -e "$C/o.lock/pid" ]' "$C/o" ;;
    eperm)
      if kill -0 1 2>/dev/null; then
        check "outlock eperm setup: skip (kill -0 1 succeeds here)" 'true' "$C/o"
        OL_SKIP=1; return 0
      fi
      check "outlock eperm setup: pid 1 is EPERM here" '! kill -0 1 2>/dev/null' "$C/o"
      check "outlock eperm setup: pid file is 1" '[ "$(cat $C/o.lock/pid)" = 1 ]' "$C/o"
      ;;
  esac
  ( export PISLOTGRACE=30; runp --out "$C/o" --prompt finish ) > "$C/run.$mode.log" 2>&1
  OL_RC=$?
}

t_out_lock_fresh_pidless_kept() {
  # r6-2 RED-1: a fresh pidless --out lock (owner between mkdir and pid write)
  # is kept: rc 125, lock still pidless, no .exit, cannot-lock message.
  _out_lock_case fresh
  check "outlock fresh: rc 125" '[ "$OL_RC" = 125 ]' "$C/o"
  check "outlock fresh: lock kept pidless" '[ -d "$C/o.lock" ] && [ ! -e "$C/o.lock/pid" ]' "$C/o"
  check "outlock fresh: no .exit" '[ ! -e "$C/o.exit" ]' "$C/o"
  check "outlock fresh: cannot lock message" 'grep -qF "pirun: cannot lock $C/o.lock" "$C/run.fresh.log"' "$C/o"
  check "outlock fresh: no another-pirun message" '! grep -q "another pirun" "$C/run.fresh.log"' "$C/o"
}


t_out_lock_old_pidless_taken() {
  # r6-2 RED-2 (row of _out_lock_case): the same pidless lock backdated 60 s
  # with PISLOTGRACE=30 is taken over: rc 0, .exit 0, lock released at end.
  # May already pass on HEAD (retrospective coverage; HEAD takes any pidless lock).
  local rc
  _out_lock_case old
  rc=$OL_RC
  check "outlock old: rc 0" '[ "$rc" = 0 ]' "$C/o"
  check "outlock old: .exit 0" '[ "$(cat $C/o.exit 2>/dev/null)" = 0 ]' "$C/o"
  check "outlock old: reason finished" '[ "$(field $C/o reason)" = finished ]' "$C/o"
  check "outlock old: lock released at end" '[ ! -e "$C/o.lock" ]' "$C/o"
}

t_out_lock_eperm_pid_kept() {
  # r6-2 RED-3 (row of _out_lock_case): lock pid 1 (live, EPERM on kill -0 here)
  # gives 125 with the another-pirun message and the lock kept. On HEAD the
  # kill -0 failure is treated as dead, the lock is taken and rc is 0.
  local rc
  _out_lock_case eperm
  rc=$OL_RC
  if [ -n "$OL_SKIP" ]; then
    check "outlock eperm: skip (pid 1 signalable here)" 'true' "$C/o"
    return 0
  fi
  check "outlock eperm: rc 125" '[ "$rc" = 125 ]' "$C/o"
  check "outlock eperm: lock kept with pid 1" '[ -d "$C/o.lock" ] && [ "$(cat $C/o.lock/pid 2>/dev/null)" = 1 ]' "$C/o"
  check "outlock eperm: no .exit" '[ ! -e "$C/o.exit" ]' "$C/o"
  check "outlock eperm: another-pirun message" 'grep -qF "another pirun (pid 1) is using --out $C/o" "$C/run.eperm.log"' "$C/o"
  check "outlock eperm: no cannot-lock message" '! grep -q "cannot lock" "$C/run.eperm.log"' "$C/o"
}

t_doc_out_lock_takeover_via_reap() {
  # r6-2 RED-4 (structural, class A stale-dir closure): no rm -rf of a lock dir
  # in pirun.sh outside reap/ulk/Python _release_dir; pid_gone, dir_old and reap
  # are defined before the first mkdir "$OUT.lock"; the default-group parses
  # (PISLOTGRACE, PIREPORTTO, PIMAXRESUME) appear before that mkdir.
  local pirun=$HERE/pirun.sh first_mkdir pidgone dirold reapdef graceparse reportparse maxparse bad structpy lockrm reapcall
  lockrm='rm -rf "$OUT.lock"'
  reapcall='reap "$OUT.lock"'
  first_mkdir=$(grep -n 'mkdir "$OUT.lock"' "${pirun:?}" | head -1 | cut -d: -f1)
  pidgone=$(grep -n '^pid_gone() {' "${pirun:?}" | head -1 | cut -d: -f1)
  dirold=$(grep -n '^dir_old() {' "${pirun:?}" | head -1 | cut -d: -f1)
  reapdef=$(grep -n '^reap() {' "${pirun:?}" | head -1 | cut -d: -f1)
  graceparse=$(grep -n 'env_num PISLOTGRACE' "${pirun:?}" | head -1 | cut -d: -f1)
  reportparse=$(grep -n 'env_num PIREPORTTO' "${pirun:?}" | head -1 | cut -d: -f1)
  maxparse=$(grep -n 'env_num PIMAXRESUME' "${pirun:?}" | head -1 | cut -d: -f1)
  structpy="$C/struct.py"
  cat > "${structpy:?}" <<'PYEOF'
import sys
lines = open(sys.argv[1]).read().splitlines()
def span(start_pred, end_pred):
    s = None
    for i, l in enumerate(lines):
        if s is None and start_pred(l):
            s = i
        elif s is not None and end_pred(l):
            return (s, i)
    return (s, None)
reaps = span(lambda l: l.startswith("reap()"), lambda l: l == "}")
rels = span(lambda l: l.startswith("def _release_dir"), lambda l: l.startswith("def "))
bad = []
for i, l in enumerate(lines):
    if ("rm -rf" in l or "shutil.rmtree" in l) and (".lock" in l or "OUT.lock" in l):
        inreap = reaps[0] is not None and reaps[1] is not None and reaps[0] <= i <= reaps[1]
        inrel = rels[0] is not None and rels[1] is not None and rels[0] <= i < rels[1]
        inulk = l.startswith("ulk()")
        if not (inreap or inrel or inulk):
            bad.append("%d:%s" % (i + 1, l.strip()))
for b in bad:
    print("BAD " + b)
print("DONE")
PYEOF
  python3 -I -B "${structpy:?}" "${pirun:?}" > "$C/struct.txt" 2>&1
  bad=$(grep -c '^BAD ' "$C/struct.txt" 2>/dev/null || true)
  [ "$bad" = 0 ] || cat "$C/struct.txt"
  check "struct lock: python scan completed" '[ -f "$C/struct.txt" ] && grep -q "^DONE" "$C/struct.txt"' ""
  check "struct lock: no rm -rf of a lock dir outside reap/ulk/_release_dir" '[ "$bad" = 0 ]' ""
  check "struct lock: no rm -rf of the out lock anywhere" '! grep -qF "$lockrm" "$pirun"' ""
  check "struct lock: out lock takeover goes through reap" 'grep -qF "$reapcall" "$pirun"' ""
  check "struct lock: pid_gone defined before first out-lock mkdir" '[ -n "$pidgone" ] && [ -n "$first_mkdir" ] && [ "$pidgone" -lt "$first_mkdir" ]' ""
  check "struct lock: dir_old defined before first out-lock mkdir" '[ -n "$dirold" ] && [ -n "$first_mkdir" ] && [ "$dirold" -lt "$first_mkdir" ]' ""
  check "struct lock: reap defined before first out-lock mkdir" '[ -n "$reapdef" ] && [ -n "$first_mkdir" ] && [ "$reapdef" -lt "$first_mkdir" ]' ""
  check "struct lock: env_num PISLOTGRACE before first out-lock mkdir" '[ -n "$graceparse" ] && [ -n "$first_mkdir" ] && [ "$graceparse" -lt "$first_mkdir" ]' ""
  check "struct lock: env_num PIREPORTTO before first out-lock mkdir" '[ -n "$reportparse" ] && [ -n "$first_mkdir" ] && [ "$reportparse" -lt "$first_mkdir" ]' ""
  check "struct lock: env_num PIMAXRESUME before first out-lock mkdir" '[ -n "$maxparse" ] && [ -n "$first_mkdir" ] && [ "$maxparse" -lt "$first_mkdir" ]' ""
  return 0
}

t_env_pimaxresume_note_launch_failed() {
  # r6-2 RED-5 (ehia/F-P1-3): PIMAXRESUME=abc with a launch check failing after
  # the lock (pi not found, rc 127) still leaves the PIMAXRESUME default-group
  # note in .model, exactly once. On HEAD the parse runs after the launch
  # checks, so the note never reaches .model on this path.
  local rc notes
  ( export PIMAXRESUME=abc; runp --out "$C/o" --pi "$C/no-such-pi" --prompt finish ) > "$C/run.log" 2>&1
  rc=$?
  notes=$(grep -c '^PIMAXRESUME=abc is not a whole number of at most 9 digits: using 2 ' "$C/o.model" 2>/dev/null || true)
  check "pimaxresume launchfail setup: no-such-pi really absent" '[ ! -e "$C/no-such-pi" ]' "$C/o"
  check "pimaxresume launchfail: rc 127" '[ "$rc" = 127 ]' "$C/o"
  check "pimaxresume launchfail: .exit 127" '[ "$(cat $C/o.exit 2>/dev/null)" = 127 ]' "$C/o"
  check "pimaxresume launchfail: reason launch-failed" '[ "$(field $C/o reason)" = launch-failed ]' "$C/o"
  check "pimaxresume launchfail: pi not found in .stderr" 'grep -q "pi not found" "$C/o.stderr"' "$C/o"
  check "pimaxresume launchfail: PIMAXRESUME default note in .model" '[ "$notes" = 1 ]' "$C/o"
  check "pimaxresume launchfail: exactly one PIMAXRESUME note line" '[ "$(grep -c "^PIMAXRESUME=" $C/o.model 2>/dev/null || true)" = 1 ]' "$C/o"
}

t_harness_cleanup_kills_background_leftover() {
  # r6-H RED-1: a bg process a case started (and recorded) but left alive at
  # cleanup must be gone after cleanup(), with any process it forked, and a
  # bg pirun started the same way must be gone too. Only pids this case
  # started and recorded (or captured from its own run records) are checked.
  local stubbg="" stubchild="" bg="" ppid="" childraw="" childpid="" i=0 as_leak=0 ac_leak=0 ab_leak=0 ap_leak=0 ach_leak=0 p=""
  cat > "$C/stubborn-bg.sh" <<'EOSB'
#!/bin/bash
trap '' TERM
(sleep 60) &
printf '%s\n' "$!" > "${1:?}"
wait
EOSB
  chmod +x "$C/stubborn-bg.sh"
  "$C/stubborn-bg.sh" "$C/stubborn-child.pid" >"$C/stubborn.log" 2>&1 &
  stubbg=$!; bg_record "$stubbg"
  runp --out "$C/o1" --prompt slow --timeout 60 >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0; while [ $i -lt 100 ] && [ ! -s "$C/stubborn-child.pid" ]; do sleep 0.2; i=$((i+1)); done
  stubchild=$(cat "$C/stubborn-child.pid" 2>/dev/null)
  i=0; while [ $i -lt 100 ]; do ppid=$(field "$C/o1" pid 2>/dev/null); case $ppid in ''|0|*[!0-9]*) :;; *) break;; esac; sleep 0.2; i=$((i+1)); done
  i=0; while [ $i -lt 100 ]; do childraw=$(field "$C/o1" child 2>/dev/null); childpid=${childraw##* }; case $childpid in ''|0|*[!0-9]*) childpid="";; *) break;; esac; sleep 0.2; i=$((i+1)); done
  case $stubchild in ''|*[!0-9]*) stubchild="";; esac
  check "cleanup leftover setup: stubborn child, pirun pid and child seen" '[ -n "$stubchild" ] && [ -n "$ppid" ] && [ -n "$childpid" ]' "$C/o1"
  check "cleanup leftover setup: stubborn bg recorded in pids" 'grep -qx "$stubbg" "$C/pids" 2>/dev/null' ""
  cleanup
  [ -n "$stubbg" ] && kill -0 "$stubbg" 2>/dev/null && as_leak=1
  [ -n "$stubchild" ] && kill -0 "$stubchild" 2>/dev/null && ac_leak=1
  [ -n "$bg" ] && kill -0 "$bg" 2>/dev/null && ab_leak=1
  [ -n "$ppid" ] && kill -0 "$ppid" 2>/dev/null && ap_leak=1
  [ -n "$childpid" ] && kill -0 "$childpid" 2>/dev/null && ach_leak=1
  echo "     cleanup leftover: stubbg=$stubbg stubchild=$stubchild bg=$bg ppid=$ppid childpid=$childpid"
  for p in "$stubbg" "$stubchild" "$bg" "$ppid" "$childpid"; do case $p in ''|*[!0-9]*) continue;; esac; kill -KILL "$p" 2>/dev/null; done
  wait "$stubbg" 2>/dev/null; wait "$bg" 2>/dev/null
  check "cleanup leftover: stubborn bg gone after cleanup" '[ "$as_leak" = 0 ]' ""
  check "cleanup leftover: forked child gone after cleanup" '[ "$ac_leak" = 0 ]' ""
  check "cleanup leftover: background pirun gone after cleanup" '[ "$ab_leak" = 0 ] && [ "$ap_leak" = 0 ] && [ "$ach_leak" = 0 ]' ""
}


t_harness_cleanup_skips_reused_stop_pid() {
  # r6-H3 F2 RED: a .stop pid that is alive but whose argv does not name this
  # case dir is a reused pid, not this case's pirun, so cleanup must not kill it.
  # The sleeper is started by this case without $C in its argv and not recorded
  # in $C/pids. It is killed by this test itself after the assertion.
  local sl="" i=0 alive=0
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "unrelated-sleeper-r6h3" </dev/null >/dev/null 2>&1 &
  sl=$!
  i=0; while [ "$i" -lt 50 ] && ! /usr/bin/pgrep -f '^unrelated-sleeper-r6h3 60$' 2>/dev/null | grep -qx "$sl"; do sleep 0.1; i=$((i+1)); done
  printf '{"state": "running", "pid": %s, "started": "t0", "try": 1, "child": null, "slot": null, "holds": 0, "held_secs": 0, "hold_start": null, "hold_cap": null}\n' "$sl" > "$C/out.stop"
  check "cleanup reused pid: sleeper alive before cleanup" 'kill -0 "$sl" 2>/dev/null' ""
  cleanup
  kill -0 "$sl" 2>/dev/null && alive=1
  check "cleanup reused pid: sleeper not named by this case is still alive after cleanup" '[ "$alive" = 1 ]' ""
  kill -KILL "$sl" 2>/dev/null; wait "$sl" 2>/dev/null
  echo "     cleanup reused pid: killed own sleeper $sl after the assertion"
}

t_harness_cleanup_own_pgroup_watcher() {
  # r9-5 fix 3: cleanup() must still find the watch parent now that it runs
  # in its own process group (option 3). The parent is found through the
  # argv regex in testlib.sh cleanup (watch PREFIX PID STARTED), which is
  # group-independent, and _pids_children then reaches its descendants
  # even though the detached watcher re-parents to pid 1 after setsid.
  # The watch parent here is a real own-pgroup watch invocation (set -m
  # bg + wait loop, exactly pirun's launch shape) whose forked child is
  # this case's own parked sleeper; cleanup must kill parent and child.
  local wp="" wc="" i=0 alive=0 calive=0
  cat > "$C/ownpg-watch.py" <<'PYEOF'
import os, sys, time
prefix, pirunpid, started = sys.argv[1:4]
wd = os.path.dirname(prefix)
open(prefix + ".stop", "w").write('{"state": "running", "pid": %s, "started": "%s"}\n' % (pirunpid, started))
if os.fork() == 0:
    open(wd + "/ownpg-child.pid", "w").write(str(os.getpid()) + "\n")
    open(wd + "/ownpg-child.hit", "w").close()
    while not os.path.exists(wd + "/ownpg-child.go"):
        time.sleep(0.05)
    os._exit(0)
open(wd + "/ownpg-parent.pid", "w").write(str(os.getpid()) + "\n")
open(wd + "/ownpg-parent.hit", "w").close()
while not os.path.exists(wd + "/ownpg-parent.go"):
    time.sleep(0.05)
PYEOF
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "$C/fake-pirun" </dev/null >/dev/null 2>&1 &
  wp=$!
  i=0; while [ "$i" -lt 50 ] && ! /usr/bin/pgrep -f "^$C/fake-pirun 60\$" 2>/dev/null | grep -qx "$wp"; do sleep 0.1; i=$((i+1)); done
  ( set -m; ( exec python3 -I -B "$C/ownpg-watch.py" "$C/out" "$wp" "2026-12-23T00:00:00Z" ) </dev/null >/dev/null 2>&1 & _w=$!; set +m; _wrc=0; while kill -0 "$_w" 2>/dev/null; do wait "$_w" 2>/dev/null; _wrc=$?; done ) &
  local launcher=$!
  bg_record "$launcher"
  i=0; while [ "$i" -lt 100 ]; do [ -e "$C/ownpg-parent.hit" ] && [ -e "$C/ownpg-child.hit" ] && break; sleep 0.1; i=$((i+1)); done
  local parentpid="" childpid=""
  parentpid=$(cat "$C/ownpg-parent.pid" 2>/dev/null); childpid=$(cat "$C/ownpg-child.pid" 2>/dev/null)
  case $parentpid in ''|*[!0-9]*) parentpid="";; esac
  case $childpid in ''|*[!0-9]*) childpid="";; esac
  local wpg="" ppg=""
  [ -n "$parentpid" ] && wpg=$(python3 -I -B -c 'import os,sys; print(os.getpgid(int(sys.argv[1])))' "$parentpid" 2>/dev/null)
  [ -n "$wp" ] && ppg=$(python3 -I -B -c 'import os,sys; print(os.getpgid(int(sys.argv[1])))' "$wp" 2>/dev/null)
  echo "     ownpg watcher: launcher=$launcher parent=$parentpid child=$childpid wpgid=$wpg fake_pgid=$ppg"
  check "ownpg watcher setup: parent and child seen, own pgroup" '[ -n "$parentpid" ] && [ -n "$childpid" ] && [ -n "$wpg" ] && [ -n "$ppg" ] && [ "$wpg" != "$ppg" ]' ""
  check "ownpg watcher setup: both alive before cleanup" '[ -n "$parentpid" ] && kill -0 "$parentpid" 2>/dev/null && kill -0 "$childpid" 2>/dev/null' ""
  cleanup
  [ -n "$parentpid" ] && kill -0 "$parentpid" 2>/dev/null && alive=1
  [ -n "$childpid" ] && kill -0 "$childpid" 2>/dev/null && calive=1
  [ -n "$parentpid" ] && kill -KILL "$parentpid" 2>/dev/null
  [ -n "$childpid" ] && kill -KILL "$childpid" 2>/dev/null
  [ -n "$launcher" ] && kill -KILL "$launcher" 2>/dev/null
  [ -n "$wp" ] && kill -KILL "$wp" 2>/dev/null
  wait "$launcher" 2>/dev/null; wait "$wp" 2>/dev/null
  check "ownpg watcher: own-pgroup watch parent killed by cleanup" '[ "$alive" = 0 ]' ""
  check "ownpg watcher: its forked child killed by cleanup" '[ "$calive" = 0 ]' ""
  echo "     ownpg watcher: killed own parent=$parentpid child=$childpid after the assertions"
}

t_harness_cleanup_watch_needs_real_started() {
  # r6-H4 A RED: cleanup kills a watcher only when its argv has the real shape
  # "watch PREFIX PID STARTED ..." with STARTED a UTC timestamp. D has the pid
  # and digits in the STARTED slot but not a timestamp: it must survive. W has
  # the real shape (pirun's python helper) and must die. Neither is in $C/pids.
  # A is the .stop pid (argv names $C). This case kills D and A by recorded pid.
  local a="" d="" w="" i=0 dal=0 wal=0 aal=0
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "$C/fake-pirun" </dev/null >/dev/null 2>&1 &
  a=$!
  i=0; while [ "$i" -lt 50 ] && ! /usr/bin/pgrep -f "^$C/fake-pirun 60\$" 2>/dev/null | grep -qx "$a"; do sleep 0.1; i=$((i+1)); done
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "watch $C/out $a 1700000000" </dev/null >/dev/null 2>&1 &
  d=$!
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "python3 -I -B -c PYSRC watch $C/out $a 2026-12-23T00:00:00Z $C/out.report" </dev/null >/dev/null 2>&1 &
  w=$!
  i=0; while [ "$i" -lt 50 ] && ! { /usr/bin/pgrep -f "^watch $C/out $a 1700000000 60\$" 2>/dev/null | grep -qx "$d" && /usr/bin/pgrep -f "^python3 -I -B -c PYSRC watch $C/out $a 2026-12-23T00:00:00Z $C/out.report 60\$" 2>/dev/null | grep -qx "$w"; }; do sleep 0.1; i=$((i+1)); done
  printf '{"state": "running", "pid": %s, "started": "t0", "try": 1, "child": null, "slot": null, "holds": 0, "held_secs": 0, "hold_start": null, "hold_cap": null}\n' "$a" > "$C/out.stop"
  check "cleanup watch started: A, D and W alive before cleanup" 'kill -0 "$a" 2>/dev/null && kill -0 "$d" 2>/dev/null && kill -0 "$w" 2>/dev/null' ""
  cleanup
  kill -0 "$d" 2>/dev/null && dal=1
  kill -0 "$w" 2>/dev/null && wal=1
  kill -0 "$a" 2>/dev/null && aal=1
  kill -KILL "$d" "$w" "$a" 2>/dev/null; wait "$d" "$w" "$a" 2>/dev/null
  check "cleanup watch started: decoy with digits but no timestamp in STARTED survives cleanup" '[ "$dal" = 1 ]' ""
  check "cleanup watch started: real-shaped watcher of the .stop pid is killed" '[ "$wal" = 0 ]' ""
  check "cleanup watch started: the .stop pid itself (argv names this case) is killed" '[ "$aal" = 0 ]' ""
  echo "     cleanup watch started: killed own A=$a D=$d W=$w after the assertions"
}


t_out_clear_hostile_prefix() {
  # r6-3 cycle 1 RED: _clear_run must remove this prefix's own stale try and
  # report-tmp files even when the prefix path contains glob metacharacters,
  # and must never remove a file that a raw glob built from that prefix would
  # also match in some other directory.
  local rc d="" out=""
  d="$C/[abc] dir"; out="$d/o"
  mkdir -p "${d:?}" "${C:?}/a dir"
  : > "${d:?}/o.try9.events.jsonl"
  : > "${d:?}/o.report.md.123.tmp"
  : > "${C:?}/a dir/o.try3.events.jsonl"
  check "clear hostile [abc] setup: own stale try seeded" '[ -f "$d/o.try9.events.jsonl" ]' ""
  check "clear hostile [abc] setup: own stale report tmp seeded" '[ -f "$d/o.report.md.123.tmp" ]' ""
  check "clear hostile [abc] setup: victim in a dir seeded" '[ -f "$C/a dir/o.try3.events.jsonl" ]' ""
  ( runp --out "$out" --prompt finish ) > "$C/clear-abc.log" 2>&1; rc=$?
  check "clear hostile [abc]: rc 0" '[ "$rc" = 0 ]' ""
  check "clear hostile [abc]: reason finished" '[ "$(field "$out" reason)" = finished ]' ""
  check "clear hostile [abc]: own stale o.try9.events.jsonl gone" '[ ! -e "$out.try9.events.jsonl" ]' ""
  check "clear hostile [abc]: own stale o.report.md.123.tmp gone" '[ ! -e "$out.report.md.123.tmp" ]' ""
  check "clear hostile [abc]: glob victim in a dir kept" '[ -e "$C/a dir/o.try3.events.jsonl" ]' ""
  d="$C/star*dir"; out="$d/o"
  mkdir -p "${d:?}" "${C:?}/starXYZdir"
  : > "${d:?}/o.try4.events.jsonl"
  : > "${C:?}/starXYZdir/o.try5.events.jsonl"
  check "clear hostile star setup: own stale try seeded" '[ -f "$d/o.try4.events.jsonl" ]' ""
  check "clear hostile star setup: decoy in starXYZdir seeded" '[ -f "$C/starXYZdir/o.try5.events.jsonl" ]' ""
  ( runp --out "$out" --prompt finish ) > "$C/clear-star.log" 2>&1; rc=$?
  check "clear hostile star: rc 0" '[ "$rc" = 0 ]' ""
  check "clear hostile star: reason finished" '[ "$(field "$out" reason)" = finished ]' ""
  check "clear hostile star: own stale o.try4.events.jsonl gone" '[ ! -e "$out.try4.events.jsonl" ]' ""
  check "clear hostile star: decoy in starXYZdir kept" '[ -e "$C/starXYZdir/o.try5.events.jsonl" ]' ""
  d="$C/q?dir"; out="$d/o"
  mkdir -p "${d:?}" "${C:?}/qXdir"
  : > "${d:?}/o.try4.events.jsonl"
  : > "${C:?}/qXdir/o.try5.events.jsonl"
  check "clear hostile q setup: own stale try seeded" '[ -f "$d/o.try4.events.jsonl" ]' ""
  check "clear hostile q setup: decoy in qXdir seeded" '[ -f "$C/qXdir/o.try5.events.jsonl" ]' ""
  ( runp --out "$out" --prompt finish ) > "$C/clear-q.log" 2>&1; rc=$?
  check "clear hostile q: rc 0" '[ "$rc" = 0 ]' ""
  check "clear hostile q: reason finished" '[ "$(field "$out" reason)" = finished ]' ""
  check "clear hostile q: own stale o.try4.events.jsonl gone" '[ ! -e "$out.try4.events.jsonl" ]' ""
  check "clear hostile q: decoy in qXdir kept" '[ -e "$C/qXdir/o.try5.events.jsonl" ]' ""
  d="$C/sp ace"; out="$d/o"
  mkdir -p "${d:?}"
  : > "${d:?}/o.try4.events.jsonl"
  : > "${d:?}/o.try1.x.events.jsonl"
  check "clear hostile space setup: own stale try seeded" '[ -f "$d/o.try4.events.jsonl" ]' ""
  check "clear hostile space setup: sibling decoy seeded" '[ -f "$d/o.try1.x.events.jsonl" ]' ""
  ( runp --out "$out" --prompt finish ) > "$C/clear-space.log" 2>&1; rc=$?
  check "clear hostile space: rc 0" '[ "$rc" = 0 ]' ""
  check "clear hostile space: reason finished" '[ "$(field "$out" reason)" = finished ]' ""
  check "clear hostile space: own stale o.try4.events.jsonl gone" '[ ! -e "$out.try4.events.jsonl" ]' ""
  check "clear hostile space: sibling decoy o.try1.x.events.jsonl kept" '[ -e "$d/o.try1.x.events.jsonl" ]' ""
}


t_out_clear_sibling_prefix() {
  # r6-3 cycle 2 RED: in a plain dir, only this prefix's own
  # o.try<digits>.events.jsonl and o.report.md.<digits>.tmp are removed.
  # Sibling-prefix files (o.try1.x main events, o.report.md.x tmp, a .keep
  # suffix, a non-digit try suffix) are kept. An escape-only fix
  # (glob.escape(p) with the old patterns) still deletes the siblings.
  local rc o="$C/s/o"
  mkdir -p "$C/s"
  : > "$o.try1.x.events.jsonl"
  : > "$o.report.md.x.tmp"
  : > "$o.report.md.9.tmp.keep"
  : > "$o.tryA.events.jsonl"
  : > "$o.try2.events.jsonl"
  check "clear sibling setup: o.try1.x sibling seeded" '[ -f "$o.try1.x.events.jsonl" ]' ""
  check "clear sibling setup: o.report.md.x tmp seeded" '[ -f "$o.report.md.x.tmp" ]' ""
  check "clear sibling setup: tmp.keep seeded" '[ -f "$o.report.md.9.tmp.keep" ]' ""
  check "clear sibling setup: o.tryA seeded" '[ -f "$o.tryA.events.jsonl" ]' ""
  check "clear sibling setup: own o.try2 seeded" '[ -f "$o.try2.events.jsonl" ]' ""
  ( runp --out "$o" --prompt finish ) > "$C/clear-sibling.log" 2>&1; rc=$?
  check "clear sibling: rc 0" '[ "$rc" = 0 ]' ""
  check "clear sibling: reason finished" '[ "$(field "$o" reason)" = finished ]' ""
  check "clear sibling: own o.try2.events.jsonl gone" '[ ! -e "$o.try2.events.jsonl" ]' ""
  check "clear sibling: sibling o.try1.x.events.jsonl kept" '[ -e "$o.try1.x.events.jsonl" ]' ""
  check "clear sibling: o.report.md.x.tmp kept" '[ -e "$o.report.md.x.tmp" ]' ""
  check "clear sibling: o.report.md.9.tmp.keep kept" '[ -e "$o.report.md.9.tmp.keep" ]' ""
  check "clear sibling: o.tryA.events.jsonl kept" '[ -e "$o.tryA.events.jsonl" ]' ""
}

t_out_events_file_picks_highest_real_try() {
  # r6-3 cycle 3 (agreement, retrospective coverage if it already passes on
  # HEAD, whose events_file already used listdir+isdigit): events_file
  # ignores o.try1.x.events.jsonl and o.try0x.events.jsonl and picks the
  # highest real o.try<k>. A custom fake archives try1 (503), then try2
  # (assistant stop plus a 503 finalError, also archived by the retry loop);
  # decoys with distinct finalErrors/length sit beside them. Pirun is
  # SIGKILLed during the backoff after try2 is archived, when the main
  # events file is absent, so the watcher finalizes through scan() ->
  # events_file(). Highest real try (2) must win: last_stop_reason stop and
  # final_error "503: overloaded", never the decoys.
  local bg="" rc="" ppid="" i=0
  mkdir -p "$C/ev"
  cat > "$C/ev/fake2.sh" <<'FAKE2EOF'
#!/bin/bash
set -u
_n=0
if [ -f "${EVCOUNT:?}" ]; then _n=$(cat "${EVCOUNT:?}"); fi
_n=$((_n+1)); printf '%s\n' "$_n" > "${EVCOUNT:?}"
cat > /dev/null
if [ "$_n" = 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1
fi
if [ "$_n" = 2 ]; then
  echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1
fi
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
FAKE2EOF
  chmod +x "$C/ev/fake2.sh"
  ( export EVCOUNT="$C/ev/count"; runp --out "$C/ev/o" --pi "$C/ev/fake2.sh" --prompt flaky --retry-on 503 --tries 3 --backoff 1 ) > "$C/ev/run.log" 2>&1 &
  bg=$!; bg_record "$bg"
  i=0; while [ "$i" -lt 150 ] && [ ! -f "$C/ev/o.try2.events.jsonl" ]; do sleep 0.2; i=$((i+1)); done
  ppid=$(field "$C/ev/o" pid 2>/dev/null)
  check "events try setup: retry archived o.try1.events.jsonl" '[ -f "$C/ev/o.try1.events.jsonl" ]' ""
  check "events try setup: retry archived o.try2.events.jsonl" '[ -f "$C/ev/o.try2.events.jsonl" ]' ""
  check "events try setup: pirun pid seen" 'case $ppid in ""|0|*[!0-9]*) false;; *) true;; esac' ""
  : > "$C/ev/o.try1.x.events.jsonl"; printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}' '{"type":"auto_retry_end","success":false,"finalError":"999: decoy-x"}' > "$C/ev/o.try1.x.events.jsonl"
  : > "$C/ev/o.try0x.events.jsonl"; printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}' '{"type":"auto_retry_end","success":false,"finalError":"888: decoy-0x"}' > "$C/ev/o.try0x.events.jsonl"
  check "events try setup: decoys seeded late (after archives, before kill)" '[ -f "$C/ev/o.try1.x.events.jsonl" ] && [ -f "$C/ev/o.try0x.events.jsonl" ]' ""
  case $ppid in ''|0|*[!0-9]*) :;; *) kill -KILL "$ppid" 2>/dev/null;; esac
  wait "$bg" 2>/dev/null; rc=$?
  i=0; while [ "$i" -lt 150 ]; do case $(field "$C/ev/o" state 2>/dev/null) in ended) break;; *) :;; esac; sleep 0.2; i=$((i+1)); done
  echo "     events try: bg rc=$rc pid=$ppid stop=$(cat "$C/ev/o.stop" 2>/dev/null)"
  check "events try: watcher wrote ended record" '[ "$(field "$C/ev/o" state)" = ended ]' ""
  check "events try: reason killed by watcher takeover" '[ "$(field "$C/ev/o" reason)" = killed ]' ""
  check "events try: last_stop_reason stop (highest real try wins, decoys ignored)" '[ "$(field "$C/ev/o" last_stop_reason)" = stop ]' ""
  check "events try: final_error is the real try2 503, not a decoy" '[ "$(field "$C/ev/o" final_error)" = "503: overloaded" ]' ""
  check "events try: real o.try1 events file still present" '[ -f "$C/ev/o.try1.events.jsonl" ]' ""
  check "events try: decoy o.try1.x still present untouched" '[ -f "$C/ev/o.try1.x.events.jsonl" ]' ""
  check "events try: decoy o.try0x still present untouched" '[ -f "$C/ev/o.try0x.events.jsonl" ]' ""
}


_r645_count() { # _r645_count PATTERN FILE: print grep -c count (0 when file/pattern absent)
  local _n=""
  _n=$(grep -c "$1" "$2" 2>/dev/null || true)
  case $_n in ''|*[!0-9]*) _n=0;; esac
  printf '%s' "$_n"
}

_r645_stop() { # _r645_stop PREFIX BG: end a still-running recorded-bg run via its recorded pirun pid; no-op when already exited
  local _pfx=$1 _bg=$2
  case $_bg in ''|*[!0-9]*) return 0;; esac
  if kill -0 "$_bg" 2>/dev/null; then
    _stop_bg "$_pfx" "$_bg"
  else
    wait "$_bg" 2>/dev/null
  fi
  return 0
}

t_cpu_retain_samples_window_5000() {
  # r6-4 cycle 1 RED: PISTATE/cpu.samples is Mac-wide; every run must retain
  # it for one env-independent period (86400 s), not prune to its own window.
  # Seed samples at now-700 with value 100 (inside a 5000 s window, outside
  # the old 600 s prune). PICPUCMD prints 0 (the $C/cpu file).
  # Row 1: a PICPUWIN=PICPUSTEP=5000 run must wait on the cpu hold.
  # Row 2: a default-window (180/15) run on the same PISTATE runs first and
  # finishes; it must not prune the seeded samples either, so the following
  # 5000-window run still waits. This separates a constant retention from
  # max(600, own WIN, STEP). Ten seeds outweigh the default run's one fresh
  # 0 sample in the 5000 average.
  local bg="" rc=0 i=0 waited=0 exited=0 now="" n=0
  printf '0\n' > "$C/cpu"
  mkdir -p "${PISTATE:?}"
  now=$(date +%s)
  : > "${PISTATE:?}/cpu.samples"
  n=0; while [ $n -lt 3 ]; do printf '%s 100\n' "$((now-700))" >> "${PISTATE:?}/cpu.samples"; n=$((n+1)); done
  rm -f "${PISTATE:?}/cpu.gate"
  check "retain samples row1 setup: seeded now-700 samples" '[ "$(wc -l < "$PISTATE/cpu.samples" | tr -d " ")" = 3 ]' ""
  ( export PICPUWIN=5000 PICPUSTEP=5000 PIWAIT=1; runp --out "$C/o1" --prompt finish >"$C/run1.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  i=0
  while [ $i -lt 50 ]; do
    if grep -q "cpu hold busy=100%" "$C/o1.model" 2>/dev/null; then waited=1; break; fi
    if [ -e "$C/o1.exit" ]; then exited=1; break; fi
    kill -0 "$bg" 2>/dev/null || { exited=1; break; }
    sleep 0.2; i=$((i+1))
  done
  echo "     retain samples row1: waited=$waited exited=$exited i=$i model=$(cat "$C/o1.model" 2>/dev/null | tr '\n' '|')"
  check "retain samples row1: 5000-window run waits cpu hold busy=100%" '[ "$waited" = 1 ]' "$C/o1"
  check "retain samples row1: no exit while cpu gate closed" '[ ! -e "$C/o1.exit" ]' "$C/o1"
  check "retain samples row1: no slot taken while cpu gate closed" '_no_slots "$PISLOTS"' "$C/o1"
  _r645_stop "$C/o1" "$bg"
  now=$(date +%s)
  : > "${PISTATE:?}/cpu.samples"
  n=0; while [ $n -lt 10 ]; do printf '%s 100\n' "$((now-700))" >> "${PISTATE:?}/cpu.samples"; n=$((n+1)); done
  rm -f "${PISTATE:?}/cpu.gate"
  ( export PICPUWIN=180 PICPUSTEP=15 PIWAIT=1 PISTARTS=50; runp --out "$C/o2d" --prompt finish >"$C/run2d.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  i=0; while [ $i -lt 75 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  if kill -0 "$bg" 2>/dev/null; then _r645_stop "$C/o2d" "$bg"; rc=99; else wait "$bg" 2>/dev/null; rc=$?; fi
  check "retain samples row2 setup: default-window run finishes" '[ "$rc" = 0 ] && [ "$(field "$C/o2d" reason)" = finished ]' "$C/o2d"
  waited=0; exited=0
  ( export PICPUWIN=5000 PICPUSTEP=5000 PIWAIT=1; runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  i=0
  while [ $i -lt 50 ]; do
    if grep -q "cpu hold busy=" "$C/o2.model" 2>/dev/null; then waited=1; break; fi
    if [ -e "$C/o2.exit" ]; then exited=1; break; fi
    kill -0 "$bg" 2>/dev/null || { exited=1; break; }
    sleep 0.2; i=$((i+1))
  done
  echo "     retain samples row2: waited=$waited exited=$exited i=$i model=$(cat "$C/o2.model" 2>/dev/null | tr '\n' '|')"
  check "retain samples row2: seeded samples survive default-window run, 5000-window run waits" '[ "$waited" = 1 ]' "$C/o2"
  check "retain samples row2: no exit while cpu gate closed" '[ ! -e "$C/o2.exit" ]' "$C/o2"
  check "retain samples row2: no slot taken while cpu gate closed" '_no_slots "$PISLOTS"' "$C/o2"
  _r645_stop "$C/o2" "$bg"
  return 0
}


t_cpu_retain_starts_window_5000() {
  # r6-4 cycle 2 RED (starts half, Advisor E5): PISTATE/starts is Mac-wide;
  # pruning it to 600 s deletes start stamps still inside a caller's
  # 5000 s PICPUSTEP window, by that run or any other default-env run.
  # Seed PISTATE/starts with 2 stamps at now-700, PISTARTS=2, PICPUSTEP=5000,
  # CPU open (PICPUCMD prints 0). Row 1: the run must not start (no slot,
  # no exit). Row 2: a default-env run first (PICPUSTEP=15 PISTARTS=50,
  # finishes) on the same PISTATE, then the 5000-step run still must not
  # start. Two stamps (not one) so the default run in row 2, whose own fresh
  # stamp legitimately counts on both codes, cannot mask the seed prune:
  # 600-code leaves only its own stamp (1<2, starts); retention keeps both
  # seeds plus its stamp (3>=2, blocked). While blocked the run may log "starts wait" (cycle 4); this case
  # asserts only the block (no exit, no slot), never the log text.
  local bg="" rc=0 i=0 blocked=0 now="" n=0
  printf '0\n' > "$C/cpu"
  mkdir -p "${PISTATE:?}"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  now=$(date +%s); printf '%s\n%s\n' "$((now-700))" "$((now-700))" > "${PISTATE:?}/starts"
  check "retain starts row1 setup: seeded now-700 stamps" '[ "$(wc -l < "$PISTATE/starts" | tr -d " ")" = 2 ]' ""
  ( export PICPUSTEP=5000 PICPUWIN=5000 PISTARTS=2 PIWAIT=1; runp --out "$C/o1" --prompt finish >"$C/run1.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  blocked=0; i=0
  while [ $i -lt 75 ]; do
    if [ -e "$C/o1.exit" ]; then blocked=0; break; fi
    kill -0 "$bg" 2>/dev/null || break
    if [ "$(field "$C/o1" state 2>/dev/null)" = running ] && [ ! -e "$FAKELOG" ]; then blocked=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  # settle: a wrongly-started run writes FAKELOG/exit within ~1 s; re-check there
  echo "     retain starts row1: blocked=$blocked i=$i model=$(cat "$C/o1.model" 2>/dev/null | tr '\n' '|') exit=$(cat "$C/o1.exit" 2>/dev/null)"
  i=0
  while [ $i -lt 50 ]; do
    if [ -e "$FAKELOG" ] || [ -e "$C/o1.exit" ]; then blocked=0; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  check "retain starts row1: still blocked after ~5s, no slot taken" '[ "$blocked" = 1 ] && [ ! -e "$C/o1.exit" ]' "$C/o1"
  check "retain starts row1: no slot dir under PISLOTS" '_no_slots "$PISLOTS"' "$C/o1"
  _r645_stop "$C/o1" "$bg"
  i=0; while [ $i -lt 50 ] && { [ ! -e "$C/o1.exit" ] || ! _no_slots "$PISLOTS"; }; do sleep 0.2; i=$((i+1)); done
  now=$(date +%s); printf '%s\n%s\n' "$((now-700))" "$((now-700))" > "${PISTATE:?}/starts"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  ( export PICPUSTEP=15 PICPUWIN=180 PISTARTS=50 PIWAIT=1; runp --out "$C/o2d" --prompt finish >"$C/run2d.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  i=0; while [ $i -lt 75 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  if kill -0 "$bg" 2>/dev/null; then _r645_stop "$C/o2d" "$bg"; rc=99; else wait "$bg" 2>/dev/null; rc=$?; fi
  check "retain starts row2 setup: default-env run finishes" '[ "$rc" = 0 ] && [ "$(field "$C/o2d" reason)" = finished ]' "$C/o2d"
  rm -f "$FAKELOG" "$FAKELOG.all"
  blocked=0
  ( export PICPUSTEP=5000 PICPUWIN=5000 PISTARTS=2 PIWAIT=1; runp --out "$C/o2" --prompt finish >"$C/run2.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  i=0
  while [ $i -lt 75 ]; do
    if [ -e "$C/o2.exit" ]; then blocked=0; break; fi
    kill -0 "$bg" 2>/dev/null || break
    if [ "$(field "$C/o2" state 2>/dev/null)" = running ] && [ ! -e "$FAKELOG" ]; then blocked=1; break; fi
    sleep 0.2; i=$((i+1))
  done
  i=0
  while [ $i -lt 50 ]; do
    if [ -e "$FAKELOG" ] || [ -e "$C/o2.exit" ]; then blocked=0; break; fi
    kill -0 "$bg" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  echo "     retain starts row2: blocked=$blocked i=$i model=$(cat "$C/o2.model" 2>/dev/null | tr '\n' '|') exit=$(cat "$C/o2.exit" 2>/dev/null)"
  check "retain starts row2: seeded stamp survives default run, 5000-step run still blocked" '[ "$blocked" = 1 ] && [ ! -e "$C/o2.exit" ]' "$C/o2"
  check "retain starts row2: no slot dir under PISLOTS" '_no_slots "$PISLOTS"' "$C/o2"
  _r645_stop "$C/o2" "$bg"
  return 0
}


t_env_cpu_window_range_refused() {
  # r6-4 cycle 3 RED: PICPUWIN/PICPUSTEP above the env-independent retention
  # (86400 s) are a usage error, exit 2, no slot taken; 86400 is accepted
  # (fake finishes rc 0). Each over-range run goes in the background with a
  # bounded wait so a wrongly-accepted value that parks fails fast.
  local rc=0 err="" bg="" waited=0
  err=$( ( export PICPUWIN=86401; runp --out "$C/out1" --prompt finish ) 2>&1 >/dev/null ); rc=$?
  check "winrange WIN=86401: rc 2" '[ "$rc" = 2 ]' ""
  check "winrange WIN=86401: usage names PICPUWIN and 86400" 'printf "%s" "$err" | grep -q "PICPUWIN" && printf "%s" "$err" | grep -q "86400"' ""
  check "winrange WIN=86401: no slot dir left" '_no_slots "$PISLOTS"' ""
  err=$( ( export PICPUSTEP=86401; runp --out "$C/out2" --prompt finish ) 2>&1 >/dev/null ); rc=$?
  check "winrange STEP=86401: rc 2" '[ "$rc" = 2 ]' ""
  check "winrange STEP=86401: usage names PICPUSTEP and 86400" 'printf "%s" "$err" | grep -q "PICPUSTEP" && printf "%s" "$err" | grep -q "86400"' ""
  check "winrange STEP=86401: no slot dir left" '_no_slots "$PISLOTS"' ""
  ( export PICPUWIN=86400 PICPUSTEP=86400; runp --out "$C/out3" --prompt finish >"$C/out3.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  waited=0; if _wait_bg "$bg" 75; then waited=1; fi
  if [ "$waited" != 1 ]; then _r645_stop "$C/out3" "$bg"; fi
  wait "$bg" 2>/dev/null; rc=$?
  [ "$waited" = 1 ] || rc=999
  check "winrange 86400 accepted: run finishes rc 0" '[ "$waited" = 1 ] && [ "$rc" = 0 ] && [ "$(field "$C/out3" reason)" = finished ]' "$C/out3"
  return 0
}


_r645_start_parked() { # _r645_start_parked OUTPREFIX: start one parked runp in bg (env already exported by caller); sets _r645_bg
  park w sleep "2"
  PATH=$(park_path) runp --out "$1" --timeout 30 --prompt finish >"$C/r645-run.log" 2>&1 &
  _r645_bg=$!
  bg_record "$_r645_bg"
  return 0
}
_r645_expect_parked() { # _r645_expect_parked PREFIX: 0 when park w hit and no exit yet
  # Wall-clock 15 s (park_wait's count claim): on a slow host the parks
  # file hit lands late but the deadline does not stretch with it.
  local _t0=$SECONDS
  while [ ! -e "$C/park/w.hit" ]; do
    [ $((SECONDS-_t0)) -ge 15 ] && return 1
    sleep 0.2
  done
  [ ! -e "$1.exit" ]
}
_r645_release_parked() { # _r645_release_parked PREFIX: release park w and let pass 2 elapse (PIWAIT=2 sleep + logic); the run stays blocked by design, caller TERMs it after the pass-2 checks
  park_go w
  sleep 3
  return 0
}
_r645_wait_exit_or_timeout() { # _r645_wait_exit_or_timeout PREFIX SECS: wall-clock poll (same claim as the old 50x0.2 counts) until .exit exists and no slot remains, or SECS elapse
  local _pfx=$1 _secs=$2 _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    if [ -e "$_pfx.exit" ] && _no_slots "$PISLOTS"; then return 0; fi
    sleep 0.2
  done
  [ -e "$_pfx.exit" ] && _no_slots "$PISLOTS"
}
_r645_clear_park() { # _r645_clear_park: drop w hit/go so the next row parks fresh
  rm -f "${C:?}/park/w.hit" "${C:?}/park/w.go"
  : > "$C/parkbin/sleep.parks"
  return 0
}

t_gate_wait_lines_once_per_reason() {
  # r6-5 cycle 4 RED: slot_take logs exactly one line per blocking reason:
  # "cpu hold busy=.." (existing), "pool wait .." (existing), new
  # "hardcap wait .." and "starts wait ..". Steady reason logs once across
  # two wait passes: count lines at the pass-1 park, release, let one more
  # PIWAIT pass elapse unparked, then count again before TERMing the run.
  # Method (Advisor C): PIWAIT=2, park w sleep "2" parks the slot-wait
  # sleep. Every run below is bounded by poll timeouts and recorded pids.
  # r6-11: every poll is a wall-clock deadline ($SECONDS) with the same
  # seconds the old sleep counts claimed (parked 15 s, post-stop 10 s,
  # change pass-2 15 s), holders sleep off the case pipe and are KILLed
  # with their children, and a row whose pass-1 line is already wrong
  # (missing or duplicated) fails fast without the pass-2 wait.
  local rc=0 i=0 parked=0 holder="" now="" n=0 t0=0
  _r645_bg=""
  # --- row cpu ---
  printf '100\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  export PIWAIT=2 PICPUWIN=2 PICPUSTEP=1 PISTARTS=50; _r645_start_parked "$C/ocpu"
  parked=0; if _r645_expect_parked "$C/ocpu"; then parked=1; fi
  echo "     gatewait cpu pass1: parked=$parked model=$(cat "$C/ocpu.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait cpu: parked in slot wait (pass 1)" '[ "$parked" = 1 ]' "$C/ocpu"
  check "gatewait cpu: one cpu hold line at pass 1" '[ "$(_r645_count "cpu hold busy=" "$C/ocpu.model")" = 1 ]' "$C/ocpu"
  if [ "$parked" != 1 ] || [ "$(_r645_count "cpu hold busy=" "$C/ocpu.model")" != 1 ]; then
    _r645_stop "$C/ocpu" "$_r645_bg"
    _r645_wait_exit_or_timeout "$C/ocpu" 10
    _r645_clear_park
    check "gatewait cpu: still exactly one cpu hold line after pass 2" 'false' "$C/ocpu"
    check "gatewait cpu: no other wait lines" 'false' "$C/ocpu"
    return 0
  fi
  _r645_release_parked "$C/ocpu"
  echo "     gatewait cpu pass2: count=$(_r645_count "cpu hold busy=" "$C/ocpu.model") model=$(cat "$C/ocpu.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait cpu: still exactly one cpu hold line after pass 2" '[ "$(_r645_count "cpu hold busy=" "$C/ocpu.model")" = 1 ]' "$C/ocpu"
  check "gatewait cpu: no other wait lines" '[ "$(_r645_count "pool wait" "$C/ocpu.model")" = 0 ] && [ "$(_r645_count "hardcap wait" "$C/ocpu.model")" = 0 ] && [ "$(_r645_count "starts wait" "$C/ocpu.model")" = 0 ]' "$C/ocpu"
  _r645_stop "$C/ocpu" "$_r645_bg"
  _r645_wait_exit_or_timeout "$C/ocpu" 10
  _r645_clear_park
  # --- row pool: PIPOOLSTART=1, one live slot in this pool ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  mkdir -p "${PISTATE:?}/pools" "${PISLOTS:?}"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'codex_m1\n' > "${PISLOTS:?}/s1/pool"
  printf '1 %s 0 %s\n' "$(date +%s)" "$(date +%s)" > "${PISTATE:?}/pools/codex_m1"
  export PIWAIT=2 PICPUWIN=2 PICPUSTEP=1 PISTARTS=50 PIPOOLSTART=1 PIPOOLMAX=1; _r645_start_parked "$C/opool"
  parked=0; if _r645_expect_parked "$C/opool"; then parked=1; fi
  echo "     gatewait pool: parked=$parked model=$(cat "$C/opool.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait pool: parked in slot wait" '[ "$parked" = 1 ]' "$C/opool"
  check "gatewait pool: one pool wait line" '[ "$(_r645_count "pool wait codex_m1" "$C/opool.model")" = 1 ]' "$C/opool"
  if [ "$parked" != 1 ] || [ "$(_r645_count "pool wait codex_m1" "$C/opool.model")" != 1 ]; then
    _r645_stop "$C/opool" "$_r645_bg"
    t0=$SECONDS; while [ $((SECONDS-t0)) -lt 10 ] && { [ ! -e "$C/opool.exit" ] || [ -d "${PISLOTS:?}/s2" ]; }; do sleep 0.2; done
    rm -rf "${PISLOTS:?}/s1"
    for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null
    _r645_clear_park
    rm -f "${PISTATE:?}/pools/codex_m1"
    check "gatewait pool: still exactly one pool wait line after pass 2" 'false' "$C/opool"
    check "gatewait pool: no other wait lines" 'false' "$C/opool"
    return 0
  fi
  _r645_release_parked "$C/opool"
  check "gatewait pool: still exactly one pool wait line after pass 2" '[ "$(_r645_count "pool wait" "$C/opool.model")" = 1 ]' "$C/opool"
  check "gatewait pool: no other wait lines" '[ "$(_r645_count "cpu hold" "$C/opool.model")" = 0 ] && [ "$(_r645_count "hardcap wait" "$C/opool.model")" = 0 ] && [ "$(_r645_count "starts wait" "$C/opool.model")" = 0 ]' "$C/opool"
  _r645_stop "$C/opool" "$_r645_bg"
  t0=$SECONDS; while [ $((SECONDS-t0)) -lt 10 ] && { [ ! -e "$C/opool.exit" ] || [ -d "${PISLOTS:?}/s2" ]; }; do sleep 0.2; done
  rm -rf "${PISLOTS:?}/s1"
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null
  _r645_clear_park
  rm -f "${PISTATE:?}/pools/codex_m1"
  # --- row hardcap: PIHARDCAP=1, s1 held from another pool, pool room free ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  mkdir -p "${PISLOTS:?}"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'otherpool\n' > "${PISLOTS:?}/s1/pool"
  export PIWAIT=2 PICPUWIN=2 PICPUSTEP=1 PISTARTS=50 PIHARDCAP=1; _r645_start_parked "$C/ohard"
  parked=0; if _r645_expect_parked "$C/ohard"; then parked=1; fi
  echo "     gatewait hardcap: parked=$parked model=$(cat "$C/ohard.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait hardcap: parked in slot wait" '[ "$parked" = 1 ]' "$C/ohard"
  check "gatewait hardcap: one hardcap wait line naming cap and running" '[ "$(_r645_count "hardcap wait cap=1 running=1" "$C/ohard.model")" = 1 ]' "$C/ohard"
  if [ "$parked" != 1 ] || [ "$(_r645_count "hardcap wait cap=1 running=1" "$C/ohard.model")" != 1 ]; then
    _r645_stop "$C/ohard" "$_r645_bg"
    t0=$SECONDS; while [ $((SECONDS-t0)) -lt 10 ] && { [ ! -e "$C/ohard.exit" ] || [ -d "${PISLOTS:?}/s2" ]; }; do sleep 0.2; done
    rm -rf "${PISLOTS:?}/s1"
    for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null
    unset PIHARDCAP
    _r645_clear_park
    check "gatewait hardcap: still exactly one hardcap wait line after pass 2" 'false' "$C/ohard"
    check "gatewait hardcap: no other wait lines" 'false' "$C/ohard"
    return 0
  fi
  _r645_release_parked "$C/ohard"
  check "gatewait hardcap: still exactly one hardcap wait line after pass 2" '[ "$(_r645_count "hardcap wait" "$C/ohard.model")" = 1 ]' "$C/ohard"
  check "gatewait hardcap: no other wait lines" '[ "$(_r645_count "cpu hold" "$C/ohard.model")" = 0 ] && [ "$(_r645_count "pool wait" "$C/ohard.model")" = 0 ] && [ "$(_r645_count "starts wait" "$C/ohard.model")" = 0 ]' "$C/ohard"
  _r645_stop "$C/ohard" "$_r645_bg"
  t0=$SECONDS; while [ $((SECONDS-t0)) -lt 10 ] && { [ ! -e "$C/ohard.exit" ] || [ -d "${PISLOTS:?}/s2" ]; }; do sleep 0.2; done
  rm -rf "${PISLOTS:?}/s1"
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null
  unset PIHARDCAP
  _r645_clear_park
  # --- row starts: fresh stamps fill PISTARTS, cpu open, pool room free ---
  printf '0\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  now=$(date +%s); printf '%s\n%s\n' "$now" "$now" > "${PISTATE:?}/starts"
  export PIWAIT=2 PICPUWIN=2 PICPUSTEP=60 PISTARTS=2; _r645_start_parked "$C/ostarts"
  parked=0; if _r645_expect_parked "$C/ostarts"; then parked=1; fi
  echo "     gatewait starts: parked=$parked model=$(cat "$C/ostarts.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait starts: parked in slot wait" '[ "$parked" = 1 ]' "$C/ostarts"
  check "gatewait starts: one starts wait line naming max and per" '[ "$(_r645_count "starts wait max=2 per=60s" "$C/ostarts.model")" = 1 ]' "$C/ostarts"
  if [ "$parked" != 1 ] || [ "$(_r645_count "starts wait max=2 per=60s" "$C/ostarts.model")" != 1 ]; then
    _r645_stop "$C/ostarts" "$_r645_bg"
    _r645_wait_exit_or_timeout "$C/ostarts" 10
    _r645_clear_park
    check "gatewait starts: still exactly one starts wait line after pass 2" 'false' "$C/ostarts"
    check "gatewait starts: no other wait lines" 'false' "$C/ostarts"
    return 0
  fi
  _r645_release_parked "$C/ostarts"
  check "gatewait starts: still exactly one starts wait line after pass 2" '[ "$(_r645_count "starts wait" "$C/ostarts.model")" = 1 ]' "$C/ostarts"
  check "gatewait starts: no other wait lines" '[ "$(_r645_count "cpu hold" "$C/ostarts.model")" = 0 ] && [ "$(_r645_count "pool wait" "$C/ostarts.model")" = 0 ] && [ "$(_r645_count "hardcap wait" "$C/ostarts.model")" = 0 ]' "$C/ostarts"
  _r645_stop "$C/ostarts" "$_r645_bg"
  _r645_wait_exit_or_timeout "$C/ostarts" 10
  _r645_clear_park
  # --- row change: cpu gate closed (pass 1), then cpu file flips to 0 and
  # starts stamps appear, so the reason changes cpu -> starts ---
  printf '100\n' > "$C/cpu"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts"
  export PIWAIT=2 PICPUWIN=2 PICPUSTEP=60 PISTARTS=2; _r645_start_parked "$C/ochange"
  parked=0; if _r645_expect_parked "$C/ochange"; then parked=1; fi
  echo "     gatewait change pass1: parked=$parked model=$(cat "$C/ochange.model" 2>/dev/null | tr '\n' '|')"
  check "gatewait change: parked cpu-blocked at pass 1" '[ "$parked" = 1 ] && [ "$(_r645_count "cpu hold busy=" "$C/ochange.model")" = 1 ] && [ "$(_r645_count "starts wait" "$C/ochange.model")" = 0 ]' "$C/ochange"
  if [ "$parked" != 1 ] || [ "$(_r645_count "cpu hold busy=" "$C/ochange.model")" != 1 ] || [ "$(_r645_count "starts wait" "$C/ochange.model")" != 0 ]; then
    _r645_stop "$C/ochange" "$_r645_bg"
    _r645_wait_exit_or_timeout "$C/ochange" 10
    _r645_clear_park
    check "gatewait change: cpu line once and starts line once after reason change" 'false' "$C/ochange"
    return 0
  fi
  printf '0\n' > "$C/cpu"
  now=$(date +%s); printf '%s\n%s\n' "$now" "$now" > "${PISTATE:?}/starts"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  park_go w
  t0=$SECONDS; i=0
  while :; do
    if [ "$(_r645_count "starts wait" "$C/ochange.model")" -ge 1 ]; then i=1; break; fi
    kill -0 "$_r645_bg" 2>/dev/null || break
    [ $((SECONDS-t0)) -ge 15 ] && break
    sleep 0.2
  done
  echo "     gatewait change pass2: model=$(cat "$C/ochange.model" 2>/dev/null | tr '\n' '|') i=$i"
  check "gatewait change: cpu line once and starts line once after reason change" '[ "$(_r645_count "cpu hold busy=" "$C/ochange.model")" = 1 ] && [ "$(_r645_count "starts wait" "$C/ochange.model")" = 1 ]' "$C/ochange"
  _r645_stop "$C/ochange" "$_r645_bg"
  _r645_wait_exit_or_timeout "$C/ochange" 10
  _r645_clear_park
  return 0
}


t_doc_env_notes_no_out_stderr() {
  # r6-12 cycle 2 RED (docs): dropped note goes to PREFIX.model with --out
  # and to stderr with no --out. Pinned where: pirun.sh env_num comment
  # (~:131-133), pirun.sh header default-group sentence, and the README
  # Environment section (default-group rows, the "Default with a note"
  # sentence, and the What-it-writes PREFIX.model row).
  local readme=$HERE/README.md pirun=$HERE/pirun.sh
  local hdr="" envsec="" wrsec="" envnum=""
  hdr=$(sed -n '1,120p' "${pirun:?}" | sed 's/^# //' | tr '\n' ' ')
  envnum=$(sed -n '/^env_num_good()/,+2p' "${pirun:?}" | head -n 1)
  envsec=$(awk '/^## Environment/,/^## Install and test/' "${readme:?}")
  [ -n "${envsec:-}" ] || envsec=$(cat "${readme:?}")
  wrsec=$(awk '/^## What it writes/,/^## Stop reasons/' "${readme:?}")
  [ -n "${wrsec:-}" ] || wrsec=$(cat "${readme:?}")
  check "doc envnotes no-out: header names stderr with no --out" 'printf "%s" "$hdr" | grep -qiE "stderr[^.]*no[^.]*--out|no[^.]*--out[^.]*stderr"' ""
  check "doc envnotes no-out: header names PREFIX.model for the note" 'printf "%s" "$hdr" | grep -q "PREFIX.model"' ""
  check "doc envnotes no-out: README Environment names stderr with no --out" 'printf "%s" "$envsec" | grep -qiE "stderr[^.]*no[^.]*--out|no[^.]*--out[^.]*stderr"' ""
  check "doc envnotes no-out: README default-group rows name stderr with no --out" 'printf "%s" "$envsec" | grep -F "PIREPORTTO" | grep -qiE "stderr[^.]*no[^.]*--out|no[^.]*--out[^.]*stderr"' ""
  check "doc envnotes no-out: README What-it-writes model row names stderr with no --out" 'printf "%s" "$wrsec" | grep "PREFIX.model" | grep -qiE "stderr[^.]*no[^.]*--out|no[^.]*--out[^.]*stderr"' ""
  check "doc envnotes no-out: env_num comment names stderr with no --out" 'grep -qiE "stderr[^.]*no[^.]*--out|no[^.]*--out[^.]*stderr" "${pirun:?}"' ""
  return 0
}

t_doc_gate_wait_lines() {
  # r6-5 cycle 5 RED (docs): header and README name all four slot-wait lines
  # (cpu hold busy=.., pool wait .., hardcap wait .., starts wait ..) and the
  # once-per-change-of-reason rule.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hdr="" rtext=""
  hdr=$(sed -n '1,110p' "$pirun" | sed 's/^# //' | tr '\n' ' ')
  rtext=$(awk '/^### CPU gate/,/^## Holds/' "$readme")
  [ -n "$rtext" ] || rtext=$(cat "$readme")
  check "doc gatewait: header names cpu hold line" 'printf "%s" "$hdr" | grep -q "cpu hold busy="' ""
  check "doc gatewait: header names pool wait line" 'printf "%s" "$hdr" | grep -q "pool wait <pool> cap="' ""
  check "doc gatewait: header names hardcap wait line" 'printf "%s" "$hdr" | grep -q "hardcap wait cap=" ' ""
  check "doc gatewait: header names starts wait line" 'printf "%s" "$hdr" | grep -q "starts wait max=" ' ""
  check "doc gatewait: header states once per change of reason" 'printf "%s" "$hdr" | grep -qiE "once per (change|new) (of )?reason|each change of reason|only when the reason changes|logs once.*reason"' ""
  check "doc gatewait: header names 86400 retention for cpu.samples and starts" 'printf "%s" "$hdr" | grep -q "86400" && printf "%s" "$hdr" | grep -q "cpu.samples" && printf "%s" "$hdr" | grep -q "starts"' ""
  check "doc gatewait: README names cpu hold line" 'printf "%s" "$rtext" | grep -q "cpu hold busy="' ""
  check "doc gatewait: README names pool wait line" 'printf "%s" "$rtext" | grep -q "pool wait <pool> cap="' ""
  check "doc gatewait: README names hardcap wait line" 'printf "%s" "$rtext" | grep -q "hardcap wait cap=<PIHARDCAP> running=<tot>"' ""
  check "doc gatewait: README names starts wait line" 'printf "%s" "$rtext" | grep -q "starts wait max=<PISTARTS> per=<PICPUSTEP>s"' ""
  check "doc gatewait: README states once per change of reason" 'printf "%s" "$rtext" | grep -qiE "once per (change|new) (of )?reason|each change of reason|only when the reason changes|logs once.*reason"' ""
  check "doc gatewait: README names 86400 retention" 'printf "%s" "$rtext" | grep -q "86400" && printf "%s" "$rtext" | grep -q "cpu.samples"' ""
  return 0
}


t_heavy_cmds_list() {
  # r6-13 cycle 1+2 (ehia/F-P1-2, accepted S3): PIHEAVYCMDS is a list of
  # phrases separated by commas or newlines; spaces inside a phrase are
  # part of it. The old unquoted loop split a phrase into words, so
  # PIHEAVYCMDS='python3 -m unittest' also made the light command
  # `python3 -c pass` heavy (it queued on the held slot and exited 75).
  # Killed by r6-13-heavycmds-split.patch (restores word splitting) and
  # r6-13-heavycmds-glob.patch (re-enables pathname expansion; that patch
  # also restores word splitting). The one-word list keeps working.
  # c2glob pins only that a '*' phrase is literal in a cwd holding files;
  # by itself it does not detect pathname expansion (known gap, not fixed
  # in r6-13b).
  # r6-13b hermetic: every shim call has $C/fakebin first on PATH (fake npm
  # and go, each recording "ran <name>" in $C/heavy.ran), so a light command
  # that is not python3 execs a fake and never the real binary (the r6-13
  # review found c2light running the real npm). python3 keeps PIHEAVYREAL.
  local shim="$HERE/piheavy.sh" holder bg rc label log _fk
  cat > "$C/fakeheavy" <<EOSH1
#!/bin/bash
echo ran >> "$C/heavy.ran"
exit 0
EOSH1
  chmod +x "$C/fakeheavy"
  mkdir -p "${C:?}/fakebin"
  for _fk in npm go; do
    cat > "${C:?}/fakebin/$_fk" <<EOSH2
#!/bin/bash
echo ran $_fk >> "$C/heavy.ran"
exit 0
EOSH2
    chmod +x "${C:?}/fakebin/$_fk"
  done
  # the light command needs a real binary: PIHEAVYREAL is used for python3
  # when light (and for the heavy command's slot run below)
  sleep 60 &
  holder=$!
  bg_record "$holder"
  mkdir -p "${PIHEAVYDIR:?}/h1"
  printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
  for label in c1light c1heavy c2npmtest c2gotest c2light c2glob c2oneword c2empty; do
    log="$C/heavy-$label.log"
    rm -f "$C/heavy.ran"
    mkdir -p "${PIHEAVYDIR:?}/h1"
    printf '%s\n' "$holder" > "${PIHEAVYDIR:?}/h1/pid"
    case $label in
      c1light)  PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='python3 -m unittest' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -c pass >"$log" 2>&1 & ;;
      c1heavy)  PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='python3 -m unittest' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest x >"$log" 2>&1 & ;;
      c2npmtest) PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='npm test, go test' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" npm test >"$log" 2>&1 & ;;
      c2gotest) PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='npm test, go test' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" go test ./... >"$log" 2>&1 & ;;
      c2light)  PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='npm test, go test' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" npm install >"$log" 2>&1 & ;;
      c2glob)   ( cd "$C" && PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='*' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -c pass >"$log" 2>&1 ) & ;;
      c2oneword) PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS='pytest' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m pytest -q >"$log" 2>&1 & ;;
      c2empty)  PATH="$C/fakebin:$PATH" PIHEAVY=1 PIHEAVYCMDS=' , , ' PIHEAVYWAIT=2 PIHEAVYREAL="$C/fakeheavy" "$shim" python3 -m unittest >"$log" 2>&1 & ;;
    esac
    bg=$!
    bg_record "$bg"
    if _wait_bg "$bg" 75; then wait "$bg" 2>/dev/null; rc=$?; else kill -TERM "$bg" 2>/dev/null; _wait_bg "$bg" 25 || kill -KILL "$bg" 2>/dev/null; wait "$bg" 2>/dev/null; rc=$?; fi
    echo "     heavycmds $label: rc=$rc ran=$( [ -e "$C/heavy.ran" ] && echo yes || echo no) logtail=$(tail -1 "$log" 2>/dev/null)"
    case $label in
      c1light)
        check "heavycmds phrase: python3 -c pass is light under 'python3 -m unittest' (rc 0, not 75)" '[ "$rc" = 0 ]' ""
        check "heavycmds phrase: light command ran the fake" '[ -e "$C/heavy.ran" ]' ""
        ;;
      c1heavy)
        check "heavycmds phrase: python3 -m unittest x still heavy (exit 75 under held slot)" '[ "$rc" = 75 ]' ""
        check "heavycmds phrase: heavy command did not run while queued" '[ ! -e "$C/heavy.ran" ]' ""
        ;;
      c2npmtest)
        check "heavycmds comma: 'npm test,' phrase is heavy (exit 75)" '[ "$rc" = 75 ]' ""
        check "heavycmds comma: npm test did not run while queued" '[ ! -e "$C/heavy.ran" ]' ""
        ;;
      c2gotest)
        check "heavycmds comma: ' go test' phrase is heavy after trim (exit 75)" '[ "$rc" = 75 ]' ""
        check "heavycmds comma: go test did not run while queued" '[ ! -e "$C/heavy.ran" ]' ""
        ;;
      c2light)
        check "heavycmds comma: npm install is light (rc 0)" '[ "$rc" = 0 ]' ""
        check "heavycmds comma: npm install ran the fake npm" 'grep -qx "ran npm" "$C/heavy.ran" 2>/dev/null' ""
        ;;
      c2glob)
        check "heavycmds glob: '*' pattern does not expand to cwd names (light rc 0, not 75)" '[ "$rc" = 0 ]' ""
        check "heavycmds glob: light command ran the fake" '[ -e "$C/heavy.ran" ]' ""
        ;;
      c2oneword)
        check "heavycmds one-word: PIHEAVYCMDS=pytest still heavy (exit 75)" '[ "$rc" = 75 ]' ""
        check "heavycmds one-word: python3 -m pytest did not run while queued" '[ ! -e "$C/heavy.ran" ]' ""
        ;;
      c2empty)
        check "heavycmds empty-list: only-empty phrases match nothing, not the defaults (rc 0)" '[ "$rc" = 0 ]' ""
        check "heavycmds empty-list: command ran the fake" '[ -e "$C/heavy.ran" ]' ""
        ;;
    esac
  done
  kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; :
  rm -rf "${PIHEAVYDIR:?}/h1"
}

t_doc_heavycmds_phrases() {
  # r6-13 cycle 3 (docs): piheavy.sh header and README say PIHEAVYCMDS is
  # phrases separated by commas or newlines, spaces stay inside a phrase,
  # and a list of only empty phrases matches nothing (no default fallback).
  # Killed by r6-13-heavycmds-doc.patch (drops the separator sentence
  # from README).
  local readme=$HERE/README.md heavy=$HERE/piheavy.sh hdr sec
  hdr=$(sed -n '1,30p' "${heavy:?}" | sed 's/^# //' | tr '\n' ' ')
  sec=$(awk '/^## PATH shim and `piheavy\.sh`/{f=1} /^## Environment/{f=0} f' "${readme:?}")
  check "doc heavycmds: header names commas or newlines as separators" 'printf "%s" "$hdr" | grep -qiE "separat(ed)? by (commas|newlines)|commas or newlines|comma or newline"' ""
  check "doc heavycmds: header says spaces stay inside a phrase" 'printf "%s" "$hdr" | grep -qiE "spaces (stay|inside)|spaces inside a phrase|space.{0,20}part of the phrase"' ""
  check "doc heavycmds: header states empty-list rule (matches nothing, no defaults)" 'printf "%s" "$hdr" | grep -qiE "empty phrases?[^.]*matches nothing|only empty[^.]*nothing|matches nothing[^.]*default|no default[^.]*empty"' ""
  check "doc heavycmds: README names commas or newlines as separators" 'printf "%s" "$sec" | grep -qiE "separat(ed)? by (commas|newlines)|commas or newlines|comma or newline"' ""
  check "doc heavycmds: README says spaces stay inside a phrase" 'printf "%s" "$sec" | grep -qiE "spaces (stay|inside)|spaces inside a phrase|space.{0,20}part of the phrase"' ""
  check "doc heavycmds: README states empty-list rule (matches nothing, no defaults)" 'printf "%s" "$sec" | grep -qiE "empty phrases?[^.]*matches nothing|only empty[^.]*nothing|matches nothing[^.]*default|no default[^.]*empty"' ""
  return 0
}

t_reason_stop_map_nonzero_exit() {
  # r8-2 cycle 1 (emxa/F-P1-1): pi's last stop reason maps on any non-signal
  # exit, with pi's own exit code kept as exit. Rows: length/7 ->
  # cut-off-length, aborted/2 -> cut-off-aborted, error/3 -> model-error,
  # stop/1 and toolUse/1 -> error (unmapped stop reasons), length/0 ->
  # cut-off-length (regression row, already green today).
  # Fake pi writes one message_end with stopReason/FRC from the env, no
  # signals, no sleeps. PIRESUME=0 keeps a single try (rc != 0 with an
  # assistant turn would otherwise resume).
  local rc fstop frc want_reason out tries
  cat > "$C/stopfake.sh" <<'EOFSTOP'
#!/bin/bash
cat > /dev/null
printf '{"type":"message_end","message":{"role":"assistant","stopReason":"%s"}}\n' "${FSTOP:?}"
exit "${FRC:?}"
EOFSTOP
  chmod +x "$C/stopfake.sh"
  for row in "length 7 cut-off-length" "aborted 2 cut-off-aborted" "error 3 model-error" "stop 1 error" "toolUse 1 error" "length 0 cut-off-length"; do
    fstop=${row%% *}
    _rest=${row#* }
    frc=${_rest%% *}
    want_reason=${_rest#* }
    out="$C/o_${fstop}_${frc}"
    ( export PIRESUME=0 FSTOP="$fstop" FRC="$frc"; runp --out "$out" --timeout 30 --pi "$C/stopfake.sh" --prompt go ); rc=$?
    tries=$(field "$out" tries 2>/dev/null)
    echo "     stopmap $fstop/$frc: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) stop_exit=$(field "$out" exit 2>/dev/null) last_stop=$(field "$out" last_stop_reason 2>/dev/null) tries=$tries"
    check "stopmap $fstop/$frc: pirun rc $frc" '[ "$rc" = "$frc" ]' "$out"
    check "stopmap $fstop/$frc: .exit $frc" '[ "$(cat "$out.exit" 2>/dev/null)" = "$frc" ]' "$out"
    check "stopmap $fstop/$frc: .stop exit $frc" '[ "$(field "$out" exit)" = "$frc" ]' "$out"
    check "stopmap $fstop/$frc: reason $want_reason" '[ "$(field "$out" reason)" = "$want_reason" ]' "$out"
    check "stopmap $fstop/$frc: single try" '[ "$tries" = 1 ]' "$out"
  done
  return 0
}

t_reason_stop_map_off_bound_124_and_65() {
  # r8-2 cycle 2 (retrospective coverage): the cycle-1 fix already covers
  # these rows, so they pin the precedence off the timeout bound. A fake
  # that exits at once under a long timeout is off-bound (TIMEDOUT=0):
  # 124 after stopReason=length -> cut-off-length, 124 after stopReason=stop
  # -> error; 65 after events with stopReason=error -> model-error (the
  # launch codes with events go through the stop-reason map, not error).
  local rc fstop frc want_reason out tries sig
  cat > "$C/stopfake2.sh" <<'EOFSTOP2'
#!/bin/bash
cat > /dev/null
printf '{"type":"message_end","message":{"role":"assistant","stopReason":"%s"}}\n' "${FSTOP:?}"
exit "${FRC:?}"
EOFSTOP2
  chmod +x "$C/stopfake2.sh"
  for row in "length 124 cut-off-length" "stop 124 error" "error 65 model-error"; do
    fstop=${row%% *}
    _rest=${row#* }
    frc=${_rest%% *}
    want_reason=${_rest#* }
    out="$C/o_${fstop}_${frc}"
    ( export PIRESUME=0 FSTOP="$fstop" FRC="$frc"; runp --out "$out" --timeout 30 --pi "$C/stopfake2.sh" --prompt go ); rc=$?
    tries=$(field "$out" tries 2>/dev/null); sig=$(field "$out" signal 2>/dev/null)
    echo "     stopmap124 $fstop/$frc: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) stop_exit=$(field "$out" exit 2>/dev/null) sig=$sig tries=$tries"
    check "stopmap124 $fstop/$frc: pirun rc $frc" '[ "$rc" = "$frc" ]' "$out"
    check "stopmap124 $fstop/$frc: .exit $frc" '[ "$(cat "$out.exit" 2>/dev/null)" = "$frc" ]' "$out"
    check "stopmap124 $fstop/$frc: .stop exit $frc" '[ "$(field "$out" exit)" = "$frc" ]' "$out"
    check "stopmap124 $fstop/$frc: reason $want_reason" '[ "$(field "$out" reason)" = "$want_reason" ]' "$out"
    check "stopmap124 $fstop/$frc: single try, signal empty" '[ "$tries" = 1 ] && [ -z "$sig" ]' "$out"
  done
  return 0
}

t_reason_signal_killed_beats_stop_map() {
  # r8-2 cycle 3 (retrospective coverage): a named signal beats the
  # stop-reason map. The fake writes stopReason=length, then kills itself
  # with TERM (rc 143): expected 143 killed TERM, not cut-off-length.
  # Written after the cycle-1 fix, which keeps the killed branch ahead of
  # auto, so this pins precedence and passes on first run.
  local rc out tries
  cat > "$C/sigfake.sh" <<'EOFSIG'
#!/bin/bash
cat > /dev/null
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}'
kill -TERM $$
EOFSIG
  chmod +x "$C/sigfake.sh"
  ( export PIRESUME=0; runp --out "$C/out" --timeout 30 --pi "$C/sigfake.sh" --prompt go ); rc=$?
  out="$C/out"; tries=$(field "$out" tries 2>/dev/null)
  echo "     sigstop length+TERM: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) signal=$(field "$out" signal 2>/dev/null) stop_exit=$(field "$out" exit 2>/dev/null) last_stop=$(field "$out" last_stop_reason 2>/dev/null) tries=$tries"
  check "sigstop: pirun rc 143" '[ "$rc" = 143 ]' "$out"
  check "sigstop: .exit 143" '[ "$(cat "$out.exit" 2>/dev/null)" = 143 ]' "$out"
  check "sigstop: .stop exit 143 reason killed signal TERM" '[ "$(field "$out" exit)" = 143 ] && [ "$(field "$out" reason)" = killed ] && [ "$(field "$out" signal)" = TERM ]' "$out"
  check "sigstop: last_stop_reason length recorded" '[ "$(field "$out" last_stop_reason)" = length ]' "$out"
  check "sigstop: single try" '[ "$tries" = 1 ]' "$out"
  return 0
}

t_doc_stop_reason_other_codes_map() {
  # r8-2 cycle 4 (doc pin, must fail before the doc change): README's killed
  # row no longer says other codes simply give error; it states other codes
  # are treated like any other pi exit (stop-reason map, else error). The
  # launch-failed row's "after pi wrote events are error" is also reworded
  # to the map. The error row keeps "no model stop reason above".
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc stopmap: readme exists" 'false' ""; return; }
  check "doc stopmap: other codes treated like any other pi exit" 'grep -qE "Other codes are treated like any other pi exit" "$readme"' ""
  check "doc stopmap: stop-reason map named for other codes" 'grep -qE "stop-reason map" "$readme"' ""
  check "doc stopmap: no bare Other codes give error" '! grep -qE "Other codes give .error." "$readme"' ""
  check "doc stopmap: launch codes after events use the map" 'grep -qE "after pi wrote events[^|]*stop-reason map" "$readme"' ""
  check "doc stopmap: error row keeps no model stop reason above" 'grep -qE "Pi failed with no model stop reason above" "$readme"' ""
  return 0
}

t_launch_failed_last_try_after_retry() {
  # r8-1 cycle 1 RED (exha/F-P1-1): try 1 prints a finalError 503 and is
  # archived by --retry-on; try 2 exits 65 at once, writes an empty main
  # events file and "bad profile" to stderr. The record describes the
  # LAST try: exit 65, reason launch-failed, tries 2, last_event and
  # last_stop_reason null, final_error from try 2 stderr (not the try 1
  # 503), no report.md and the extract never runs.
  local rc le_raw ls_raw fe_raw out
  out="$C/lf1/o"
  mkdir -p "${C:?}/lf1"
  cat > "${C:?}/lf1/fake.sh" <<'LFFAKE1'
#!/bin/bash
set -u
_n=0
if [ -f "${EVCOUNT:?}" ]; then _n=$(cat "${EVCOUNT:?}"); fi
_n=$((_n+1)); printf '%s\n' "$_n" > "${EVCOUNT:?}"
cat > /dev/null
if [ "$_n" = 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1
fi
echo "bad profile" >&2
exit 65
LFFAKE1
  chmod +x "${C:?}/lf1/fake.sh"
  cat > "${C:?}/lf1/x.py" <<PYEOF1
import sys
with open("$C/lf1/extract.ran", "w") as _f:
    _f.write("ran\n")
print("extract ran")
PYEOF1
  ( export EVCOUNT="$C/lf1/count"; runp --out "$out" --pi "$C/lf1/fake.sh" --prompt go --retry-on 503 --tries 3 --backoff 1 --report "$C/lf1/x.py" ) > "${C:?}/lf1/run.log" 2>&1; rc=$?
  le_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_event"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  ls_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_stop_reason"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  fe_raw=$(field "$out" final_error 2>/dev/null)
  echo "     launch retry: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) tries=$(field "$out" tries 2>/dev/null) le=$le_raw ls=$ls_raw fe=$fe_raw report=$([ -e "$out.report.md" ] && echo yes || echo no) marker=$([ -e "$C/lf1/extract.ran" ] && echo yes || echo no) stderr=$(cat "$out.stderr" 2>/dev/null)"
  check "launch retry: pirun rc 65" '[ "$rc" = 65 ]' "$out"
  check "launch retry: .exit 65" '[ "$(cat "$out.exit" 2>/dev/null)" = 65 ]' "$out"
  check "launch retry: .stop exit 65 reason launch-failed tries 2" '[ "$(field "$out" exit)" = 65 ] && [ "$(field "$out" reason)" = launch-failed ] && [ "$(field "$out" tries)" = 2 ]' "$out"
  check "launch retry: final_error has bad profile" 'printf "%s" "$fe_raw" | grep -q "bad profile"' "$out"
  check "launch retry: final_error not try1 503" '! printf "%s" "$fe_raw" | grep -q "503"' "$out"
  check "launch retry: last_event null" '[ "$le_raw" = null ]' "$out"
  check "launch retry: last_stop_reason null" '[ "$ls_raw" = null ]' "$out"
  check "launch retry: no report.md" '[ ! -e "$out.report.md" ]' "$out"
  check "launch retry: extract never ran" '[ ! -e "$C/lf1/extract.ran" ]' "$out"
  return 0
}

t_launch_failed_single_try_no_report() {
  # r8-1 cycle 2 (folded r6 emda/F-P1-1, retrospective coverage): written
  # after the cycle 1 fix, which already skips the report for
  # launch-failed, so this pins the single-try row and passes on first
  # run. One try exits 65 with --report, nothing on stdout -> launch-
  # failed, no report.md, extract never ran, scan fields null.
  local rc le_raw ls_raw fe_raw out
  out="$C/lf2/o"
  mkdir -p "${C:?}/lf2"
  cat > "${C:?}/lf2/fake.sh" <<'LFFAKE2'
#!/bin/bash
set -u
cat > /dev/null
echo "bad profile" >&2
exit 65
LFFAKE2
  chmod +x "${C:?}/lf2/fake.sh"
  cat > "${C:?}/lf2/x.py" <<PYEOF2
import sys
with open("$C/lf2/extract.ran", "w") as _f:
    _f.write("ran\n")
print("extract ran")
PYEOF2
  ( export PIRESUME=0; runp --out "$out" --pi "$C/lf2/fake.sh" --prompt go --report "$C/lf2/x.py" ) > "${C:?}/lf2/run.log" 2>&1; rc=$?
  le_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_event"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  ls_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_stop_reason"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  fe_raw=$(field "$out" final_error 2>/dev/null)
  echo "     launch single: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) tries=$(field "$out" tries 2>/dev/null) le=$le_raw ls=$ls_raw fe=$fe_raw report=$([ -e "$out.report.md" ] && echo yes || echo no) marker=$([ -e "$C/lf2/extract.ran" ] && echo yes || echo no)"
  check "launch single: pirun rc 65" '[ "$rc" = 65 ]' "$out"
  check "launch single: .exit 65" '[ "$(cat "$out.exit" 2>/dev/null)" = 65 ]' "$out"
  check "launch single: .stop exit 65 reason launch-failed tries 1" '[ "$(field "$out" exit)" = 65 ] && [ "$(field "$out" reason)" = launch-failed ] && [ "$(field "$out" tries)" = 1 ]' "$out"
  check "launch single: final_error has bad profile" 'printf "%s" "$fe_raw" | grep -q "bad profile"' "$out"
  check "launch single: last_event null" '[ "$le_raw" = null ]' "$out"
  check "launch single: last_stop_reason null" '[ "$ls_raw" = null ]' "$out"
  check "launch single: no report.md" '[ ! -e "$out.report.md" ]' "$out"
  check "launch single: extract never ran" '[ ! -e "$C/lf2/extract.ran" ]' "$out"
  return 0
}

t_launch_failed_slot_take_try2_no_try1_report() {
  # r8-1 cycle 3 (retrospective coverage for its assertions, RED by
  # construction for the trigger): try 1 archives a 503 finalError; on
  # try 2 slot_take fails (125 launch-failed) before pi starts. The main
  # events file is absent then (archived by the between-tries mv), so
  # without the ended() nulling the archived-try fallback would fill
  # last_event/final_error from try 1 and _ending would write its
  # report. Deterministic in-test trigger, suggested by the advisor:
  # the fake on call 1 replaces the case's own PISLOTS dir with a
  # regular file, so mkdir -p "$PISLOTS" in slot_take fails on try 2.
  # Only paths runp gave this case are touched ($PISLOTS, under $C).
  # Expected: exit 125, reason launch-failed, tries 2, scan fields
  # null, final_error from the pirun stderr line (cannot create slot
  # dir), no report.md, extract never ran.
  local rc le_raw ls_raw fe_raw out slots_real
  out="$C/lf3/o"
  mkdir -p "${C:?}/lf3"
  slots_real=$PISLOTS
  cat > "${C:?}/lf3/fake.sh" <<'LFFAKE3'
#!/bin/bash
set -u
_n=0
if [ -f "${EVCOUNT:?}" ]; then _n=$(cat "${EVCOUNT:?}"); fi
_n=$((_n+1)); printf '%s\n' "$_n" > "${EVCOUNT:?}"
cat > /dev/null
if [ "$_n" = 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'
  _slots="${LF3SLOTS:?}"
  case $_slots in "${LF3C:?}"/*) rm -rf "${_slots:?}"; printf 'blocked\n' > "${_slots:?}";; esac
  exit 1
fi
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
LFFAKE3
  chmod +x "${C:?}/lf3/fake.sh"
  cat > "${C:?}/lf3/x.py" <<PYEOF3
import sys
with open("$C/lf3/extract.ran", "w") as _f:
    _f.write("ran\n")
print("extract ran")
PYEOF3
  ( export EVCOUNT="$C/lf3/count" LF3C="$C" LF3SLOTS="$slots_real"; runp --out "$out" --pi "$C/lf3/fake.sh" --prompt go --retry-on 503 --tries 3 --backoff 1 --report "$C/lf3/x.py" ) > "${C:?}/lf3/run.log" 2>&1; rc=$?
  le_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_event"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  ls_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_stop_reason"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  fe_raw=$(field "$out" final_error 2>/dev/null)
  echo "     launch try2 slot: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) tries=$(field "$out" tries 2>/dev/null) le=$le_raw ls=$ls_raw fe=$fe_raw report=$([ -e "$out.report.md" ] && echo yes || echo no) marker=$([ -e "$C/lf3/extract.ran" ] && echo yes || echo no) stderr=$(cat "$out.stderr" 2>/dev/null) slots_file=$([ -f "$PISLOTS" ] && echo yes || echo no)"
  check "launch try2 slot: trigger blocked PISLOTS (regular file)" '[ -f "$PISLOTS" ]' ""
  check "launch try2 slot: pirun rc 125" '[ "$rc" = 125 ]' "$out"
  check "launch try2 slot: .exit 125" '[ "$(cat "$out.exit" 2>/dev/null)" = 125 ]' "$out"
  check "launch try2 slot: .stop exit 125 reason launch-failed tries 2" '[ "$(field "$out" exit)" = 125 ] && [ "$(field "$out" reason)" = launch-failed ] && [ "$(field "$out" tries)" = 2 ]' "$out"
  check "launch try2 slot: final_error from pirun stderr line" 'printf "%s" "$fe_raw" | grep -q "cannot create slot dir"' "$out"
  check "launch try2 slot: final_error not try1 503" '! printf "%s" "$fe_raw" | grep -q "503"' "$out"
  check "launch try2 slot: last_event null" '[ "$le_raw" = null ]' "$out"
  check "launch try2 slot: last_stop_reason null" '[ "$ls_raw" = null ]' "$out"
  check "launch try2 slot: no report.md" '[ ! -e "$out.report.md" ]' "$out"
  check "launch try2 slot: extract never ran" '[ ! -e "$C/lf3/extract.ran" ]' "$out"
  return 0
}

t_doc_launch_failed_last_try_only() {
  # r8-1 cycle 4 RED (docs): README's launch-failed row (or the .stop
  # field text) states launch-failed and the scan fields
  # (last_event, last_stop_reason, final_error) come from the last try
  # only, and no report is written for launch-failed.
  local readme=$HERE/README.md row fields
  [ -f "$readme" ] || { check "doc launch last try: readme exists" 'false' ""; return; }
  row=$(grep "launch-failed" "${readme:?}" | head -n 1)
  fields=$(sed -n '/The `.stop` record is JSON/,/^## Stop reasons/p' "${readme:?}")
  [ -n "${row:-}" ] || row=""
  [ -n "${fields:-}" ] || fields=$(cat "${readme:?}")
  check "doc launch last try: launch-failed row names last try only" 'printf "%s" "$row" | grep -qiE "last try only|last try[^.]*only"' ""
  check "doc launch last try: launch-failed row names scan fields" 'printf "%s" "$row" | grep -q "last_stop_reason" && printf "%s" "$row" | grep -q "final_error" && printf "%s" "$row" | grep -q "last_event"' ""
  check "doc launch last try: launch-failed row states no report" 'printf "%s" "$row" | grep -qiE "no report"' ""
  check "doc launch last try: row or fields state last-try-only scan fields" '{ printf "%s" "$row" | grep -qiE "last try only" && printf "%s" "$row" | grep -q "last_stop_reason"; } || { printf "%s" "$fields" | grep -qiE "last try only" && printf "%s" "$fields" | grep -q "last_stop_reason"; }' ""
  return 0
}

t_launch_empty_main_events_not_archived_try() {
  # r8-1 cycle 1b (mutant coverage for events_file): a present-but-empty
  # main events file is the last try's events even on a non-launch-
  # failed ending. Try 1 archives a 503 finalError; try 2 exits 1 with
  # an empty main file (no retry match on empty lines, so the run
  # ends). Expected: reason error (auto map, no stop reason), scan
  # fields null/empty, final_error empty (not the try 1 503), and the
  # report extract runs on the empty main file (marker present, one
  # line counted or empty output), never on the archived try.
  # t_launch_failed_* covers the launch-failed half; this case kills
  # r8-1-getsize.patch, which ended()-nulling would otherwise mask.
  local rc le_raw ls_raw fe_raw out
  out="$C/lf1b/o"
  mkdir -p "${C:?}/lf1b"
  cat > "${C:?}/lf1b/fake.sh" <<'LFFAKE1B'
#!/bin/bash
set -u
_n=0
if [ -f "${EVCOUNT:?}" ]; then _n=$(cat "${EVCOUNT:?}"); fi
_n=$((_n+1)); printf '%s\n' "$_n" > "${EVCOUNT:?}"
cat > /dev/null
if [ "$_n" = 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1
fi
exit 1
LFFAKE1B
  chmod +x "${C:?}/lf1b/fake.sh"
  cat > "${C:?}/lf1b/x.py" <<PYEOF1B
import sys
with open("$C/lf1b/extract.ran", "w") as _f:
    _f.write("ran\n")
print("extract ran", sum(1 for _ in open(sys.argv[1])))
PYEOF1B
  ( export EVCOUNT="$C/lf1b/count" PIRESUME=0; runp --out "$out" --pi "$C/lf1b/fake.sh" --prompt go --retry-on 503 --tries 3 --backoff 1 --report "$C/lf1b/x.py" ) > "${C:?}/lf1b/run.log" 2>&1; rc=$?
  le_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_event"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  ls_raw=$(python3 -I -B -c 'import json,sys; v=json.load(open(sys.argv[1])).get("last_stop_reason"); print("null" if v is None else v)' "$out.stop" 2>/dev/null)
  fe_raw=$(field "$out" final_error 2>/dev/null)
  echo "     empty main: rc=$rc exit=$(cat "$out.exit" 2>/dev/null) reason=$(field "$out" reason 2>/dev/null) tries=$(field "$out" tries 2>/dev/null) le=$le_raw ls=$ls_raw fe=[$fe_raw] report=$(cat "$out.report.md" 2>/dev/null) main_size=$(wc -c < "$out.events.jsonl" 2>/dev/null)"
  check "empty main: pirun rc 1" '[ "$rc" = 1 ]' "$out"
  check "empty main: .exit 1" '[ "$(cat "$out.exit" 2>/dev/null)" = 1 ]' "$out"
  check "empty main: .stop exit 1 reason error tries 2" '[ "$(field "$out" exit)" = 1 ] && [ "$(field "$out" reason)" = error ] && [ "$(field "$out" tries)" = 2 ]' "$out"
  check "empty main: last_event null" '[ "$le_raw" = null ]' "$out"
  check "empty main: last_stop_reason null" '[ "$ls_raw" = null ]' "$out"
  check "empty main: final_error empty not try1 503" '[ -z "$fe_raw" ] && ! printf "%s" "$fe_raw" | grep -q "503"' "$out"
  check "empty main: main events file present and empty" '[ -e "$out.events.jsonl" ] && [ ! -s "$out.events.jsonl" ]' "$out"
  check "empty main: archived try1 kept" '[ -f "$out.try1.events.jsonl" ] && grep -q "503: overloaded" "$out.try1.events.jsonl"' "$out"
  check "empty main: extract ran on empty main (report 0 events)" '[ -e "$C/lf1b/extract.ran" ] && grep -q "extract ran 0" "$out.report.md" 2>/dev/null' "$out"
  return 0
}

t_signal_timing_term_after_report_timeout_keeps_report_error() {
  local bg ppid rc i nlines repcontent
  # r8-3 cycle 1 (emxa/F-P1-2): TERM during a --report extract that
  # outlives PIREPORTTO. The first ending pass times the extract out,
  # keeps the partial report and writes ended with report_error; TERM
  # is trapped after that pass returns but before DONE=1, so onsig
  # runs finish() again with no extract. The final record must keep
  # report_error (reason killed, TERM, 143) and the partial
  # report.md; today the second pass rewrites .stop without it.
  cat > "$C/slow.py" <<PYEOF
import os, sys, time
with open("$C/runs", "a") as f: f.write("run\n")
sys.stdout.write("partial\n")
sys.stdout.flush()
open("$C/rep.started", "w").write("started\n")
_n = 0
while not os.path.exists("$C/termsent") and _n < 600:
    time.sleep(0.05); _n += 1
time.sleep(60)
PYEOF
  PIREPORTTO=5 runp --report "$C/slow.py" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!
  bg_record "$bg"
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/rep.started" ]; do sleep 0.2; i=$((i+1)); done
  ppid=
  i=0
  while [ $i -lt 100 ]; do
    ppid=$(field $C/out pid)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    ppid=$(cat "$C/out.lock/pid" 2>/dev/null)
    [ -n "$ppid" ] && [ "$ppid" != 0 ] && break
    sleep 0.2; i=$((i+1))
  done
  [ -n "$ppid" ] && kill -TERM "$ppid" 2>/dev/null
  : > "$C/termsent"
  i=0
  while [ $i -lt 150 ] && kill -0 "$bg" 2>/dev/null; do sleep 0.2; i=$((i+1)); done
  if kill -0 "$bg" 2>/dev/null; then kill -KILL "$bg" 2>/dev/null; fi
  wait "$bg" 2>/dev/null; rc=$?
  i=0
  while [ $i -lt 100 ] && [ ! -e "$C/out.exit" ]; do sleep 0.2; i=$((i+1)); done
  nlines=0; [ -f "$C/runs" ] && nlines=$(wc -l < "$C/runs" | tr -d ' ')
  repcontent=$(cat "$C/out.report.md" 2>/dev/null)
  echo "     term after report timeout: rc=$rc ppid=$ppid exit=$(cat $C/out.exit 2>/dev/null) stop=$(cat $C/out.stop 2>/dev/null) report=[$repcontent] runs=$nlines"
  bg_record "$bg"
  bg_record "$ppid"
  check "term after report timeout: pirun rc 143" '[ $rc = 143 ]' "$C/out"
  check "term after report timeout: .exit 143" '[ "$(cat $C/out.exit 2>/dev/null)" = 143 ]' "$C/out"
  check "term after report timeout: reason killed signal TERM exit 143" '[ "$(field $C/out reason)" = killed ] && [ "$(field $C/out signal)" = TERM ] && [ "$(field $C/out exit)" = 143 ]' "$C/out"
  check "term after report timeout: report_error starts with extract timed out" 'field $C/out report_error | grep -q "^extract timed out"' "$C/out"
  check "term after report timeout: report holds exactly partial" '[ "$repcontent" = "partial" ]' "$C/out"
  check "term after report timeout: extract ran exactly once" '[ "$nlines" = 1 ]' "$C/out"
  return 0
}

t_report_error_carry_no_extract_only() {
  local o="$C/out" ours="" other="" dead="" pyt="" ex="$C/good.py" rerr=""
  # r8-3 cycle 2 (counter-row): the carry fires only when this pass has
  # no extract. Rows on the embedded program: (a) no extract + own ended
  # record with report_error -> carried; (b) no extract + own ended
  # record with no report_error -> none; (c) no extract + other-pid
  # record with report_error -> none; (d) with extract -> the extract
  # result wins (good extract clears nothing into the record).
  # Rows (b)-(d) kill an unconditional carry.
  mkdir -p "${C:?}"
  cat > "$ex" <<PYEOF
print("good")
PYEOF
  pyt=$(_py_text)
  check "carry rows: embedded program extracted" '[ -n "$pyt" ]' ""
  # r9-flk: the stand-in pirun pid must look alive to ended() for every
  # row: _must_stand_down stands ended() down on its own ending mark
  # when alive(pid, 10) calls pid dead or zombie (a pirun orphaned by
  # SIGKILL must not publish over the watcher's takeover). A spawned
  # sleeper here was termed mid-case in CI run 51687338549 (bash:
  # "76502 Terminated: 15 sleep 30"), leaving every row at the ending
  # mark and losing the carried report_error. $$ (the harness shell)
  # is alive and non-zombie for the whole case by construction, unlike
  # a sleeper that can be termed, exit, or be reaped between rows.
  # It is never recorded or killed: the case must not kill its shell.
  ours=$$
  check "carry rows: stand-in pid alive" '[ -n "$ours" ] && kill -0 "$ours" 2>/dev/null' ""
  sleep 30 & other=$!
  bg_record "$other"
  sleep 30 & dead=$!
  bg_record "$dead"
  trap - EXIT; kill "$dead" 2>/dev/null; wait "$dead" 2>/dev/null; trap cleanup EXIT
  printf '{"state": "ended", "pid": %s, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0, "report_error": "extract timed out after 5s"}\n' "$ours" > "$C/seed.json"
  printf '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}\n' > "$C/out.events.jsonl"
  _carry_row() {
    local _label=$1 _seed=$2 _x=$3 _want=$4
    rm -rf "${o:?}.lock"; mkdir "${o:?}.lock"; printf '%s\n' "$ours" > "${o:?}.lock/pid"
    printf '%s\n' "$_seed" > "${o:?}.stop"
    rm -f "${o:?}.exit" "${o:?}.report.md"
    python3 -I -B -c "$pyt" ending "$o" "$ours" t0 143 killed TERM 1 0 0 "$_x" 0 >/dev/null 2>&1
    rerr=$(field "$o" report_error 2>/dev/null)
    echo "     carry row $_label: report_error=[$rerr] stop=$(cat ${o:?}.stop 2>/dev/null)"
    check "carry row $_label: report_error is [$_want]" '[ "$rerr" = "$_want" ]' "$o"
  }
  _seed_own_err=$(cat "$C/seed.json")
  _seed_own_clean=$(printf '{"state": "ended", "pid": %s, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0}\n' "$ours")
  _seed_other_err=$(printf '{"state": "ended", "pid": %s, "started": "t0", "ended": "t1", "exit": 0, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0, "report_error": "extract timed out after 5s"}\n' "$other")
  _carry_row "own-err-noextract" "$_seed_own_err" "" "extract timed out after 5s"
  _carry_row "own-clean-noextract" "$_seed_own_clean" "" ""
  _carry_row "other-err-noextract" "$_seed_other_err" "" ""
  _carry_row "own-err-withextract" "$_seed_own_err" "$ex" ""
  kill "$other" 2>/dev/null; wait "$other" 2>/dev/null; :
  return 0
}

t_doc_report_error_partial_report() {
  # r8-3 cycle 3 (doc pin, must fail before the doc change): with
  # report_error, report.md holds what the extract printed before it
  # stopped. Pinned on the report_error field text near the fields list.
  local readme=$HERE/README.md
  [ -f "$readme" ] || { check "doc report_error partial: readme exists" 'false' ""; return; }
  check "doc report_error partial: with report_error report.md holds what the extract printed" 'grep -qE "With .report_error., .report\\.md. holds what the extract printed" "$readme"' ""
  check "doc report_error partial: before it stopped wording" 'grep -qE "before it stopped" "$readme"' ""
  return 0
}

t_reason_every_ending_path_table() {
  # r8-4 retrospective coverage (round 7 class closure): ONE table with
  # one row per ending path. Each row uses in-test fakes only, runs
  # pirun through runp, and asserts pirun rc, PREFIX.exit, and the
  # .stop exit/reason/signal fields. Rows already pinned elsewhere are
  # re-pinned here so a drift in any one ending path fails here:
  #   stop/0 finished, stop/1 error, length/7 cut-off-length,
  #   aborted/2 cut-off-aborted, error/3 model-error, no-event 99 error
  #   (passthrough), timeout firing timeout/124, off-bound 124 with
  #   stopReason length cut-off-length/124, 65 no events launch-failed,
  #   65 after events through the map, launch failure at try 2
  #   launch-failed, TERM to pirun killed/TERM/143, pi killed by KILL
  #   without the timeout firing killed/KILL/137, quota-exhausted/75,
  #   capacity-exhausted/75.
  # Deterministic markers only: the slow fake writes its pid before
  # sleeping; the TERM/KILL rows wait for that marker/child record.
  # Kept out (already pinned deterministically elsewhere): watcher
  # 137/KILL after SIGKILL to pirun (t_signal_timing_*), usage failure
  # launch-failed/2 (t_usage_*, t_report_usage_failure_no_reportmd),
  # pool_wait capacity-exhausted (needs a seeded pool hold; the direct
  # hold-budget paths below pin the same reason/exit/signal), and the
  # 137 timeout-at-bound row (needs a TERM-ignoring pi: t_resume_timing_
  # timeout_term_ignored_not_resumed shape, ~66 s).
  # The reason words produced here are pinned against the README
  # "Stop reasons" table by t_reason_bash_passes_only_known_reasons
  # companion case t_reason_readme_table_matches_table_rows.
  local rc out sig le_raw
  cat > "$C/rtfake.sh" <<'EOFRT'
#!/bin/bash
set -u
cat > /dev/null
case ${RFMODE:?} in
  plain)
    if [ -n "${FSTOP:-}" ]; then printf '{"type":"message_end","message":{"role":"assistant","stopReason":"%s"}}\n' "${FSTOP:?}"; fi
    exit "${FRC:?}" ;;
  ev65)
    printf '{"type":"message_end","message":{"role":"assistant","stopReason":"%s"}}\n' "${FSTOP:?}"
    exit "${FRC:?}" ;;
  slowmark)
    trap 'exit 143' TERM
    if [ -n "${RFMARK:-}" ]; then printf '%s\n' "$$" > "${RFMARK:?}"; fi
    printf '{"type":"tool_execution_start"}\n'
    _i=0; while [ $_i -lt 300 ]; do sleep 0.2; _i=$((_i+1)); done ;;
  killself)
    printf '{"type":"agent_start"}\n'
    kill -KILL $$ ;;
esac
EOFRT
  chmod +x "$C/rtfake.sh"
  _rt_row() {
    local _label=$1 _want_rc=$2 _want_reason=$3 _want_sig=$4 _out=$5
    sig=$(field "$_out" signal 2>/dev/null)
    le_raw=$(field "$_out" last_stop_reason 2>/dev/null)
    echo "     rtrow $_label: rc=$rc exit=$(cat "$_out.exit" 2>/dev/null) reason=$(field "$_out" reason 2>/dev/null) signal=$sig stop_exit=$(field "$_out" exit 2>/dev/null) last_stop=$le_raw"
    check "rtrow $_label: pirun rc $_want_rc" '[ "$rc" = "$_want_rc" ]' "$_out"
    check "rtrow $_label: .exit $_want_rc" '[ "$(cat "$_out.exit" 2>/dev/null)" = "$_want_rc" ]' "$_out"
    check "rtrow $_label: .stop exit $_want_rc reason $_want_reason signal $_want_sig" '[ "$(field "$_out" exit)" = "$_want_rc" ] && [ "$(field "$_out" reason)" = "$_want_reason" ] && [ "$sig" = "$_want_sig" ]' "$_out"
  }
  # -- auto map rows (finish ... auto -> ended()) --------------------
  for row in "stop0 stop 0 0 finished" "stop1 stop 1 1 error" "len7 length 7 7 cut-off-length" "abort2 aborted 2 2 cut-off-aborted" "err3 error 3 3 model-error" "noev99 NONE 99 99 error"; do
    set -- $row
    _label=$1; _fs=$2; _frc=$3; _wrc=$4; _wr=$5
    out="$C/rt_$_label"
    if [ "$_fs" = NONE ]; then
      ( export PIRESUME=0 RFMODE=plain FRC="$_frc"; unset FSTOP; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
    else
      ( export PIRESUME=0 RFMODE=plain FSTOP="$_fs" FRC="$_frc"; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
    fi
    _rt_row "$_label" "$_wrc" "$_wr" "" "$out"
  done
  # -- timeout firing (bound 1 s, slow fake) -------------------------
  out="$C/rt_timeoutfire"
  ( export PIRESUME=0 RFMODE=slowmark; runp --out "$out" --timeout 1 --pi "$C/rtfake.sh" --prompt go ); rc=$?
  _rt_row "timeoutfire" 124 timeout "" "$out"
  # -- 124 without the timeout firing, stopReason length -------------
  out="$C/rt_124len"
  ( export PIRESUME=0 RFMODE=plain FSTOP=length FRC=124; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
  _rt_row "124len" 124 cut-off-length "" "$out"
  # -- 65 no events -> launch-failed; 65 after events -> map ----------
  out="$C/rt_65noev"
  ( export PIRESUME=0 RFMODE=plain FRC=65; unset FSTOP; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
  _rt_row "65noev" 65 launch-failed "" "$out"
  out="$C/rt_65ev"
  ( export PIRESUME=0 RFMODE=ev65 FSTOP=error FRC=65; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
  _rt_row "65ev" 65 model-error "" "$out"
  # -- launch failure at try 2 (r8-1 shape, mini) ---------------------
  cat > "$C/rtlf2.sh" <<'EOFLF2'
#!/bin/bash
set -u
_n=0
if [ -f "${EVCOUNT:?}" ]; then _n=$(cat "${EVCOUNT:?}"); fi
_n=$((_n+1)); printf '%s\n' "$_n" > "${EVCOUNT:?}"
cat > /dev/null
if [ "$_n" = 1 ]; then
  echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1
fi
echo "bad profile" >&2
exit 65
EOFLF2
  chmod +x "$C/rtlf2.sh"
  out="$C/rt_lf2"
  ( export EVCOUNT="$C/rtlf2.count" PIRESUME=0; runp --out "$out" --pi "$C/rtlf2.sh" --prompt go --retry-on 503 --tries 3 --backoff 1 ) > "$C/rt_lf2.log" 2>&1; rc=$?
  _rt_row "lf2" 65 launch-failed "" "$out"
  check "rtrow lf2: tries 2" '[ "$(field "$out" tries)" = 2 ]' "$out"
  # -- pi killed by KILL without the timeout firing -------------------
  out="$C/rt_killself"
  ( export PIRESUME=0 RFMODE=killself; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ); rc=$?
  _rt_row "killself" 137 killed KILL "$out"
  # -- TERM to pirun -> killed/TERM/143 -------------------------------
  out="$C/rt_term"
  rm -f "$C/rt_term.mark"
  ( export PIRESUME=0 RFMODE=slowmark RFMARK="$C/rt_term.mark"; runp --out "$out" --timeout 30 --pi "$C/rtfake.sh" --prompt go ) > "$C/rt_term.log" 2>&1 &
  local _bg=$! _i=0 _ppid=""
  bg_record "$_bg"
  while [ $_i -lt 100 ] && [ ! -e "$C/rt_term.mark" ]; do sleep 0.2; _i=$((_i+1)); done
  check "rtrow term: slow fake marker seen" '[ -e "$C/rt_term.mark" ]' "$out"
  _i=0
  while [ $_i -lt 100 ]; do
    _ppid=$(field "$out" pid 2>/dev/null)
    [ -n "$_ppid" ] && [ "$_ppid" != 0 ] && break
    _ppid=$(cat "$out.lock/pid" 2>/dev/null)
    [ -n "$_ppid" ] && break
    sleep 0.2; _i=$((_i+1))
  done
  bg_record "$_ppid"
  [ -n "$_ppid" ] && kill -TERM "$_ppid" 2>/dev/null
  _i=0; while [ $_i -lt 150 ] && kill -0 "$_bg" 2>/dev/null; do sleep 0.2; _i=$((_i+1)); done
  if kill -0 "$_bg" 2>/dev/null; then kill -KILL "$_bg" 2>/dev/null; fi
  wait "$_bg" 2>/dev/null; rc=$?
  _i=0; while [ $_i -lt 100 ] && [ ! -e "$out.exit" ]; do sleep 0.2; _i=$((_i+1)); done
  _rt_row "term" 143 killed TERM "$out"
  # -- quota-exhausted/75 (reset far beyond a tiny budget) ------------
  cat > "$C/rtquota.sh" <<'EOFQT'
#!/bin/bash
set -u
cat > /dev/null
echo '{"type":"auto_retry_end","success":false,"finalError":"429: quota exhausted. Your usage window resets at 2099-01-01T00:00:00Z."}'
exit 1
EOFQT
  chmod +x "$C/rtquota.sh"
  out="$C/rt_quota"
  ( export PIRESUME=0; runp --out "$out" --pi "$C/rtquota.sh" --prompt go --hold-on 429 --hold 1 --hold-pad 0 --max-hold 1 --timeout 30 ) > "$C/rt_quota.log" 2>&1; rc=$?
  _rt_row "quota" 75 quota-exhausted "" "$out"
  # -- capacity-exhausted/75 (hold budget used up) --------------------
  # Modelled on t_hold_timing_held_secs_counts_scheduled_hold: --hold 2
  # with --max-hold 1 holds 1 s, then the next try's 503 finds no budget.
  out="$C/rt_cap"
  ( export PIRESUME=0; runp --out "$out" --model omniroute/capbudget/m1 --hold-on 503 --hold 2 --max-hold 1 --tries 3 --prompt down --timeout 30 ) > "$C/rt_cap.log" 2>&1; rc=$?
  _rt_row "capacity" 75 capacity-exhausted "" "$out"
  return 0
}


t_reason_readme_table_matches_table_rows() {
  # r8-4 (r6 emxb/F-P1-3): every reason word in the README "Stop reasons"
  # table is produced by at least one row of
  # t_reason_every_ending_path_table, and every reason a row produces
  # is in that README table. The produced set is the _rt_row expected
  # reasons in that case plus the reason produced by the existing
  # cases named in the table case header (watcher 137/KILL and usage
  # launch-failed both produce words already in the table rows, so
  # the table is still the producer for every word). A README row with
  # no producer, or a produced reason with no README row, fails here.
  # Exhaustive reason universe (pirun.sh header + README table):
  # finished cut-off-length cut-off-aborted model-error error timeout
  # launch-failed killed quota-exhausted capacity-exhausted.
  local readme=$HERE/README.md table_case=$HERE/test-fixes.sh
  [ -f "$readme" ] || { check "readme reasons: readme exists" 'false' ""; return; }
  local _rows _produced _readme_reasons _r _w _missing="" _extra=""
  _rows=$(awk '/^t_reason_every_ending_path_table\(\)/,/^t_reason_readme_table_matches_table_rows\(\)/' "$table_case" 2>/dev/null)
  check "readme reasons: table case found" '[ -n "$_rows" ]' ""
  _produced=$(printf '%s\n' "$_rows" | grep -oE '_rt_row "[^"]*" [0-9]+ [a-z][a-z-]*' | awk '{print $4}' | sort -u)
  # rows whose reason comes from the loop variable _wr (auto map rows):
  # expand the loop list literally.
  _produced=$( { printf '%s\n' "$_produced"; printf '%s\n' "stop0 stop 0 0 finished" "stop1 stop 1 1 error" "len7 length 7 7 cut-off-length" "abort2 aborted 2 2 cut-off-aborted" "err3 error 3 3 model-error" "noev99 NONE 99 99 error" | awk '{print $5}'; } | sort -u)
  _readme_reasons=$(awk '/^## Stop reasons/,/^## Exit codes/' "$readme" 2>/dev/null | grep -oE '^\| `[^`]+`' | sed 's/| `//; s/`$//' | sort -u)
  echo "     readme reasons: produced=[$(printf '%s' "$_produced" | tr '\n' ' ')] readme=[$(printf '%s' "$_readme_reasons" | tr '\n' ' ')]"
  _produced=$(printf '%s\n' "$_produced" | tr '\n' ' ')
  _readme_reasons=$(printf '%s\n' "$_readme_reasons" | tr '\n' ' ')
  check "readme reasons: README table has rows" '[ -n "$_readme_reasons" ]' ""
  check "readme reasons: table rows produce reasons" '[ -n "$_produced" ]' ""
  for _r in $_readme_reasons; do
    case " $_produced " in *" $_r "*) :;; *) _missing="$_missing $_r";; esac
  done
  for _w in $_produced; do
    case " $_readme_reasons " in *" $_w "*) :;; *) _extra="$_extra $_w";; esac
  done
  if [ -n "$_missing" ]; then echo "     readme reasons: README rows with no table producer:$_missing"; fi
  if [ -n "$_extra" ]; then echo "     readme reasons: produced reasons with no README row:$_extra"; fi
  check "readme reasons: every README reason is produced by a table row" '[ -z "$_missing" ]' ""
  check "readme reasons: every produced reason is in the README table" '[ -z "$_extra" ]' ""
  check "readme reasons: produced set equals README set" '[ "$_produced" = "$_readme_reasons" ]' ""
  return 0
}


t_reason_bash_passes_only_known_reasons() {
  # r8-4 structural guard: the bash side of pirun.sh may only pass the
  # known unmapped reasons to finish(). The model stop-reason map
  # (finished/error/model-error/cut-off-*) lives only in ended() in the
  # PY block; a bash call passing one of those words would bypass it.
  # Finds every bash finish call site (outside the PY block, outside
  # comments, excluding the finish() definition) and fails unless the
  # second word is one of auto, timeout, killed, launch-failed,
  # quota-exhausted, capacity-exhausted. Also fails if no call sites
  # are found and if any known reason disappears, so the guard cannot
  # pass vacuously.
  local pirun=$HERE/pirun.sh
  [ -f "$pirun" ] || { check "bash reasons: pirun.sh exists" 'false' ""; return; }
  local _calls="" _reasons="" _n=0 _bad="" _r=""
  _calls=$(python3 -I -B -c '
import re, sys
lines = open(sys.argv[1]).read().splitlines()
on = False
for ln in lines:
    if not on and ln == "PY=" + chr(39):
        on = True; continue
    if on and ln == chr(39):
        on = False; continue
    if on: continue
    s = ln.strip()
    if s.startswith("#"): continue
    s = s.split("#", 1)[0]
    for m in re.finditer(r"(?:^|[;|\s(])finish\s+(\S+)\s+(\S+)", s):
        print(m.group(1) + " " + m.group(2))
' "$pirun" 2>/dev/null)
  _reasons=$(printf '%s\n' "$_calls" | awk 'NF{print $2}' | sort -u)
  _reasons=$(printf '%s\n' "$_reasons" | tr '\n' ' ')
  _n=$(printf '%s\n' "$_calls" | grep -c . 2>/dev/null); _n=$(printf '%s' "$_n" | tr -d ' ')
  echo "     bash reasons: found $_n bash finish call site(s):"
  printf '%s\n' "$_calls" | sed 's/^/       /'
  echo "     bash reasons: distinct reasons: $(printf '%s' "$_reasons" | tr '\n' ' ')"
  check "bash reasons: at least one finish call site found (non-vacuous)" '[ "$_n" -ge 1 ]' ""
  local _cov=1 _kr=""
  for _kr in auto timeout killed launch-failed quota-exhausted capacity-exhausted; do
    case " $_reasons " in *" $_kr "*) :;; *) _cov=0;; esac
  done
  check "bash reasons: call sites cover the known reasons" '[ "$_cov" = 1 ]' ""
  for _r in $_reasons; do
    case "$_r" in
      auto|timeout|killed|launch-failed|quota-exhausted|capacity-exhausted) :;;
      *) _bad="$_bad $_r" ;;
    esac
  done
  if [ -n "$_bad" ]; then echo "     bash reasons: bad reason word(s):$_bad"; fi
  check "bash reasons: every bash finish reason is a known unmapped reason" '[ -z "$_bad" ]' ""
  return 0
}


t_doc_pool_alias_ember_rule() {
  # r8-5 D1 (r7 exha/F-P1-2): pool_of() maps *ember-1.1-free*, *muse-ember*
  # and muse-code/*ember* to pool ember, so both docs must state the real
  # rule: also any muse-code/ model whose name contains ember. Pinned on
  # the Pools sentence (README) and the Ember-aliases lines (pirun.sh
  # usage block), not a word anywhere in the file.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rrow urows want gone ugone
  [ -f "$readme" ] || { check "doc pool alias: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc pool alias: pirun.sh exists" 'false' ""; return; }
  rrow=$(grep 'share pool `ember`' "${readme:?}" | head -n 1)
  urows=$(sed -n '1,110p' "${pirun:?}" | grep -A1 'Ember aliases' | tr '\n' ' ')
  [ -n "${rrow:-}" ] || rrow=""
  [ -n "${urows:-}" ] || urows=""
  want='any `muse-code/` model whose name contains `ember`'
  gone='(`ember-1.1-free`, `muse-code/muse-ember*`)'
  ugone='(ember-1.1-free, muse-code/muse-ember*)'
  echo "     doc pool alias: readme=[$rrow]"
  echo "     doc pool alias: usage=[$urows]"
  check "doc pool alias: README Pools line states any muse-code/ model whose name contains ember" 'printf "%s" "$rrow" | grep -qF "$want"' ""
  check "doc pool alias: README Pools line drops the closed two-item list" '! printf "%s" "$rrow" | grep -qF "$gone"' ""
  check "doc pool alias: usage Ember lines state any muse-code/ model whose name contains ember" 'printf "%s" "$urows" | grep -qF "any muse-code/ model whose name contains ember"' ""
  check "doc pool alias: usage Ember lines drop the closed two-item list" '! printf "%s" "$urows" | grep -qF "$ugone"' ""
  return 0
}


t_doc_ending_state_in_field_lists() {
  # r8-5 D2 (r6 exha/F-P1-4): the finalizer writes state ending (with pid
  # and finpid) while it releases the slot and writes the report; the
  # field lists in README and the pirun.sh usage block said only
  # running|ended. Pin the ending sentence in the .stop paragraph
  # (README) and in the usage field lines (pirun.sh): what ending means,
  # that it can last up to the report bound, and that .exit written last
  # is the signal the record is final. Also pin the old closed lists gone.
  # Fixed strings live in variables: check() evals its condition, so a
  # literal backtick inside the condition would run as a command.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh para urows bt
  bt='`'
  [ -f "$readme" ] || { check "doc ending state: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc ending state: pirun.sh exists" 'false' ""; return; }
  para=$(sed -n '/^The `.stop` record is JSON/,/^## Stop reasons/p' "${readme:?}" | tr '\n' ' ')
  urows=$(sed -n '1,30p' "${pirun:?}" | grep -A4 'PREFIX.stop' | tr '\n' ' ')
  [ -n "${para:-}" ] || para=""
  [ -n "${urows:-}" ] || urows=""
  local want1 want2 want3 want4 gone1
  want1="${bt}running${bt}, ${bt}ending${bt} or ${bt}ended${bt}"
  want2="While ${bt}ending${bt}, the finalizer releases the slot and writes the report"
  want3="it can last up to the report bound"
  want4="${bt}.exit${bt}, written last, is the signal that the record is final"
  gone1="${bt}running${bt} or ${bt}ended${bt}"
  echo "     doc ending state: usage=[$urows]"
  check "doc ending state: README field list names ending" 'printf "%s" "$para" | grep -qF "$want1"' ""
  check "doc ending state: README explains ending while releasing and report" 'printf "%s" "$para" | grep -qF "$want2"' ""
  check "doc ending state: README says ending can last up to the report bound" 'printf "%s" "$para" | grep -qF "$want3"' ""
  check "doc ending state: README says .exit last is the final signal" 'printf "%s" "$para" | grep -qF "$want4"' ""
  check "doc ending state: README drops closed running-or-ended list" '! printf "%s" "$para" | grep -qF "$gone1"' ""
  check "doc ending state: usage field lines name ending" 'sed -n "1,110p" "$pirun" | grep -qF "state running|ending|ended"' ""
  check "doc ending state: usage drops closed running|ended list" '! sed -n "1,110p" "$pirun" | grep -qF "state running|ended,"' ""
  check "doc ending state: usage explains ending duration and .exit final signal" 'sed -n "1,110p" "$pirun" | grep -qF "ending can last up to the report bound" && sed -n "1,110p" "$pirun" | grep -qF "written last, is the signal that the record is final"' ""
  return 0
}


t_doc_usage_block_report_error() {
  # r8-5 D3 (r7 emxa/F-P1-3): the pirun.sh usage-block .stop field list
  # ended at final_error and omitted report_error, which README lists
  # and ended() emits. Pin report_error on the usage field lines
  # themselves (t_doc_report_error greps README anywhere only).
  local pirun=$HERE/pirun.sh urows
  [ -f "$pirun" ] || { check "doc usage report_error: pirun.sh exists" 'false' ""; return; }
  urows=$(sed -n '1,110p' "${pirun:?}" | grep -A2 'PREFIX.stop' | grep 'final_error' | head -n 1)
  [ -n "${urows:-}" ] || urows=""
  echo "     doc usage report_error: field line=[$urows]"
  check "doc usage report_error: usage field line lists report_error after final_error" 'printf "%s" "$urows" | grep -qF "final_error, report_error"' ""
  check "doc usage report_error: usage block state field line unchanged in shape" 'sed -n "1,110p" "$pirun" | grep -qF "last_stop_reason, final_error, report_error"' ""
  return 0
}


t_doc_exit99_row_never_made_by_pirun() {
  # r8-5 D4 (r6 emxa/F-P1-1): README exit table said 99 is never reported
  # by pirun, but a pi that itself exits 99 passes through (rc 99, .exit
  # 99, reason error, or the stop-reason map when pi wrote a stop
  # reason; pinned behaviourally by the noev99 row of
  # t_reason_every_ending_path_table). Pin the exit-99 row itself:
  # pirun never makes 99 itself, the wrapper own 99 is recorded as 137
  # by the watcher, and a pi exit 99 passes through. Old sentence gone
  # from the row and from the file.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh row bt
  bt='`'
  [ -f "$readme" ] || { check "doc exit99: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc exit99: pirun.sh exists" 'false' ""; return; }
  row=$(grep '^| 99 |' "${readme:?}" | head -n 1)
  [ -n "${row:-}" ] || row=""
  local w1 w2 w3 gone
  w1="Never made by ${bt}pirun${bt} itself"
  w2="wrapper exits 99 without starting pi when its parent ${bt}pirun${bt} is already gone; the watcher then writes 137"
  w3="A pi exit 99 passes through like any other code"
  gone="Never reported by ${bt}pirun${bt}"
  echo "     doc exit99: row=[$row]"
  check "doc exit99: row says never made by pirun itself" 'printf "%s" "$row" | grep -qF "$w1"' ""
  check "doc exit99: row says wrapper 99 recorded as 137 by watcher" 'printf "%s" "$row" | grep -qF "$w2"' ""
  check "doc exit99: row says pi exit 99 passes through" 'printf "%s" "$row" | grep -qF "$w3"' ""
  check "doc exit99: row drops never-reported claim" '! printf "%s" "$row" | grep -qF "$gone"' ""
  check "doc exit99: README drops never-reported claim everywhere" '! grep -qF "$gone" "$readme"' ""
  check "doc exit99: usage block has no never-reported exit list" '! sed -n "1,110p" "$pirun" | grep -qF "$gone"' ""
  return 0
}


t_doc_last_try_decides_reason() {
  # r8-5 D5 (Advisor E.3, README :79 vs :55 precedence): the .stop
  # paragraph must say plainly that the reason and the last_*/
  # final_error fields are decided by the LAST try (an empty last try
  # after an earlier try wrote events ends as a launch failure, no
  # report; the Stop-reasons row names the reason),
  # distinct from the ends-between-tries rule in the same paragraph.
  # Behaviour pinned by t_launch_failed_last_try_after_retry and
  # t_launch_empty_main_events_not_archived_try; the launch-failed row
  # pin (t_doc_launch_failed_last_try_only) covers the row only. This
  # pin requires the general sentence in the .stop paragraph itself.
  local readme=$HERE/README.md pirun=$HERE/pirun.sh para bt s1 s2 s3
  bt='`'
  [ -f "$readme" ] || { check "doc last try decides: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc last try decides: pirun.sh exists" 'false' ""; return; }
  para=$(sed -n '/^The `.stop` record is JSON/,/^## Stop reasons/p' "${readme:?}" | tr '\n' ' ')
  [ -n "${para:-}" ] || para=""
  s1="the reason and the ${bt}last_*${bt}/${bt}final_error${bt} fields are decided by the LAST try"
  s2="an empty last try after an earlier try wrote events ends as a launch failure, no report"
  s3="distinct from the ends-between-tries rule"
  echo "     doc last try decides: para has s1=$({ printf "%s" "$para" | grep -qF "$s1" && echo yes || echo no; })"
  check "doc last try decides: .stop para says reason and last fields decided by LAST try" 'printf "%s" "$para" | grep -qF "$s1"' ""
  check "doc last try decides: .stop para gives empty-last-try launch-failed example" 'printf "%s" "$para" | grep -qF "$s2"' ""
  check "doc last try decides: .stop para marks it distinct from between-tries rule" 'printf "%s" "$para" | grep -qF "$s3"' ""
  check "doc last try decides: between-tries sentence still present" 'printf "%s" "$para" | grep -qF "When a run ends between tries"' ""
  return 0
}

# --- r9-1 admission re-validation (ehia/F-P1-1 class) ---
# One shared helper plus thin t_admission_recheck_rN rows, so each mutant
# names only its own row inside the mutant gate alarm (60 s). Holds are
# seeded at now+600 with --hold 1; the positive event waited for is the
# "pool hold until" line in PREFIX.model; then the POOLFILE is removed
# and the run must finish rc 0. No clock races.
_adm_wait_bg() { # _adm_wait_bg PID SECS: wall-clock wait, 0 when exited
  local _bg=$1 _secs=${2:-15} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    kill -0 "$_bg" 2>/dev/null || return 0
    sleep 0.2
  done
  ! kill -0 "$_bg" 2>/dev/null
}
_adm_wait_line() { # _adm_wait_line FILE PATTERN SECS: 0 when PATTERN lands; stops early if the fake pi spawned or the run exited
  local _f=$1 _pat=$2 _secs=${3:-15} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    grep -q "$_pat" "$_f" 2>/dev/null && return 0
    [ -e "${FAKELOG:-}" ] && return 1
    [ -e "${_f%.model}.exit" ] && return 1
    sleep 0.2
  done
  grep -q "$_pat" "$_f" 2>/dev/null
}
_adm_stop() { # _adm_stop PFX BG: TERM the recorded pirun pid and the bg pid, bounded
  local _pfx=$1 _bg=$2 _pp
  _pp=$(field "$_pfx" pid 2>/dev/null)
  case $_pp in ''|*[!0-9]*) :;; *) bg_record "$_pp"; kill -TERM "$_pp" 2>/dev/null;; esac
  kill -TERM "$_bg" 2>/dev/null
  _adm_wait_bg "$_bg" 10 || kill -KILL "$_bg" 2>/dev/null
  wait "$_bg" 2>/dev/null
  return 0
}
_adm_finish() { # _adm_finish BG SECS: wait for bg, capture rc into _adm_rc (999 on timeout; caller stops it)
  local _bg=$1 _secs=${2:-15}
  if _adm_wait_bg "$_bg" "$_secs"; then wait "$_bg" 2>/dev/null; _adm_rc=$?; else _adm_rc=999; fi
  return 0
}
_adm_seed_hold() { # _adm_seed_hold OFFSET: pool hold file for codex_m1 ending now+OFFSET
  printf '%s\n' "$(( $(date +%s) + $1 ))" > "${PIHOLDS:?}/codex_m1"
}
_adm_reset() { # _adm_reset: per-row clean slate (fake-pi log, shared state files, poolfile)
  rm -f "${FAKELOG:?}" "${FAKELOG:?}.all" "${FAKELOG:?}.stdin" "${FAKELOG:?}.stdin.all" "${FAKELOG:?}.args" "${FAKELOG:?}.args.all" "${FAKELOG:?}.path" "${FAKELOG:?}.cwd" "${FAKELOG:?}.env" "${FAKELOG:?}.reexec"
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate" "${PISTATE:?}/starts" "${PIHOLDS:?}/codex_m1"
  printf '0\n' > "$C/cpu"
  return 0
}
_adm_poolhold_tail() { # _adm_poolhold_tail O BG LABEL: after park_go, wait for the pool hold line, assert shut, drop the r7 hold unless _adm_seeded (R7 passes its own hold in _adm_pool_seeded), expect rc 0 finished
  local o=$1 bg=$2 lbl=$3 logged=0 faked=0 slotted=0 exited=0
  if _adm_wait_line "$o.model" "pool hold until" 15; then logged=1; fi
  [ -e "$FAKELOG" ] && faked=1
  _no_slots "$PISLOTS" || slotted=1
  [ -e "$o.exit" ] && exited=1
  echo "     admission $lbl: logged=$logged faked=$faked slotted=$slotted exited=$exited model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission $lbl: pool hold line logged while shut" '[ "$logged" = 1 ]' "$o"
  check "admission $lbl: no fake pi spawn while hold in future" '[ "$faked" = 0 ]' "$o"
  check "admission $lbl: no slot taken while hold in future" '[ "$slotted" = 0 ]' "$o"
  check "admission $lbl: no .exit while hold in future" '[ "$exited" = 0 ]' "$o"
  if [ -z "${_adm_seeded:-}" ]; then rm -f "${PIHOLDS:?}/codex_m1"; fi; _adm_seeded=
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission $lbl: rc 0 after hold removed" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission $lbl: reason finished after hold removed" '[ "$(field "$o" reason)" = finished ]' "$o"
}

t_admission_recheck_r1() { # pool hold seeded during the CPU wait: no spawn, no slot, no .exit while shut
  local o="$C/o-r1" bg="" hit=0
  _adm_reset
  printf '100\n' > "$C/cpu"
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/sleep.parks"; rm -f "${C:?}/park/w.hit" "${C:?}/park/w.go"
  park w sleep "1"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r1.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait w 15; then hit=1; fi
  check "admission r1: parked in CPU wait sleep" '[ "$hit" = 1 ]' "$o"
  _adm_seed_hold 600
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  printf '0\n' > "$C/cpu"
  park_go w
  _adm_poolhold_tail "$o" "$bg" r1
  assert_clean "$o" 0
}

t_admission_recheck_r1b() { # pool hold seeded while parked on the PSF.lock take
  local o="$C/o-r1b" bg="" hit=0
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/lkpsf.hit" "${C:?}/park/lkpsf.go"
  park lkpsf mkdir "*/pools/*.lock"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r1b.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait lkpsf 15; then hit=1; fi
  check "admission r1b: parked on PSF.lock mkdir" '[ "$hit" = 1 ]' "$o"
  _adm_seed_hold 600
  park_go lkpsf
  _adm_poolhold_tail "$o" "$bg" r1b
  assert_clean "$o" 0
}

t_admission_recheck_r1c() { # pool hold seeded while parked on the starts.lock take (the last wait before the stamp)
  local o="$C/o-r1c" bg="" hit=0
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/st1.hit" "${C:?}/park/st1.go"
  park st1 mkdir "*/starts.lock"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r1c.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait st1 15; then hit=1; fi
  check "admission r1c: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  _adm_seed_hold 600
  park_go st1
  _adm_poolhold_tail "$o" "$bg" r1c
  assert_clean "$o" 0
}

_adm_cpu_tail() { # _adm_cpu_tail O BG LABEL: wait for the cpu hold line, assert shut, open the gate (cpu file 0, drop samples+gate), expect rc 0 finished
  local o=$1 bg=$2 lbl=$3 logged=0 faked=0 slotted=0 exited=0
  if _adm_wait_line "$o.model" "cpu hold busy=" 15; then logged=1; fi
  [ -e "$FAKELOG" ] && faked=1
  _no_slots "$PISLOTS" || slotted=1
  [ -e "$o.exit" ] && exited=1
  echo "     admission $lbl: logged=$logged faked=$faked slotted=$slotted exited=$exited model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission $lbl: cpu hold line logged while gate closed" '[ "$logged" = 1 ]' "$o"
  check "admission $lbl: no fake pi spawn while cpu gate closed" '[ "$faked" = 0 ]' "$o"
  check "admission $lbl: no slot taken while cpu gate closed" '[ "$slotted" = 0 ]' "$o"
  check "admission $lbl: no .exit while cpu gate closed" '[ "$exited" = 0 ]' "$o"
  printf '0\n' > "$C/cpu"; rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission $lbl: rc 0 after cpu gate opens" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission $lbl: reason finished after cpu gate opens" '[ "$(field "$o" reason)" = finished ]' "$o"
}

t_admission_recheck_r2() { # CPU gate goes closed while parked on the starts.lock take; staged as a peer leaves it (cpu.gate=closed, high samples, cpu file 100)
  local o="$C/o-r2" bg="" hit=0
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/st2.hit" "${C:?}/park/st2.go"
  park st2 mkdir "*/starts.lock"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r2.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait st2 15; then hit=1; fi
  check "admission r2: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  printf 'closed\n' > "${PISTATE:?}/cpu.gate"
  printf '%s 100\n' "$(date +%s)" > "${PISTATE:?}/cpu.samples"
  printf '100\n' > "$C/cpu"
  park_go st2
  _adm_cpu_tail "$o" "$bg" r2
  assert_clean "$o" 0
}

t_admission_recheck_r2b() { # re-check must not resample: cpu.lock is held by a live foreign holder and the gate closes during the starts.lock park; a resampling re-check hangs on cpu.lock while parked, a read-only one logs cpu and waits
  local o="$C/o-r2b" bg="" hit=0 holder="" logged=0 faked=0 slotted=0
  _adm_reset
  printf '0\n' > "$C/cpu"
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/pst.hit" "${C:?}/park/pst.go"
  park pst mkdir "*/starts.lock"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r2b.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait pst 15; then hit=1; fi
  check "admission r2b: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  if [ "$hit" != 1 ]; then _adm_stop "$o" "$bg"; return 0; fi
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISTATE:?}"; mkdir "${PISTATE:?}/cpu.lock" && printf '%s\n' "$holder" > "${PISTATE:?}/cpu.lock/pid"
  printf 'closed\n' > "${PISTATE:?}/cpu.gate"
  printf '%s 100\n' "$(date +%s)" > "${PISTATE:?}/cpu.samples"
  printf '100\n' > "$C/cpu"
  park_go pst
  if _adm_wait_line "$o.model" "cpu hold busy=" 15; then logged=1; fi
  [ -e "$FAKELOG" ] && faked=1
  _no_slots "$PISLOTS" || slotted=1
  echo "     admission r2b: logged=$logged faked=$faked slotted=$slotted model=$(cat "$o.model" 2>/dev/null | tr '\n' '|') stderr=$(head -c 200 "$o.stderr" 2>/dev/null)"
  check "admission r2b: cpu hold line logged while cpu.lock held (re-check did not hang)" '[ "$logged" = 1 ]' "$o"
  check "admission r2b: no fake pi spawn while cpu.lock held" '[ "$faked" = 0 ]' "$o"
  check "admission r2b: no slot taken while cpu.lock held" '[ "$slotted" = 0 ]' "$o"
  rm -rf "${PISTATE:?}/cpu.lock"
  kill -KILL "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
  printf '0\n' > "$C/cpu"; rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission r2b: rc 0 after gate opens (re-check read cpu.gate, never sampled)" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission r2b: reason finished after gate opens" '[ "$(field "$o" reason)" = finished ]' "$o"
  assert_clean "$o" 0
}

t_admission_recheck_r7() { # the starts-check re-validation (step 4): a stamp appears while parked on starts.lock, PISTARTS=1; no spawn, no new stamp, starts wait logged
  local o="$C/o-r7" bg="" hit=0 logged=0 faked=0 before="" after=""
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/st7.hit" "${C:?}/park/st7.go"
  park st7 mkdir "*/starts.lock"
  PISTARTS=1 PICPUSTEP=3600 PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r7.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait st7 15; then hit=1; fi
  check "admission r7: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  if [ "$hit" != 1 ]; then _adm_stop "$o" "$bg"; return 0; fi
  printf '%s\n' "$(date +%s)" > "${PISTATE:?}/starts"
  before=$(awk 'END{print NR+0}' "${PISTATE:?}/starts" 2>/dev/null); case $before in ''|*[!0-9]*) before=0;; esac
  park_go st7
  if _adm_wait_line "$o.model" "starts wait max=1 per=3600s" 15; then logged=1; fi
  [ -e "$FAKELOG" ] && faked=1
  after=$(awk 'END{print NR+0}' "${PISTATE:?}/starts" 2>/dev/null); case $after in ''|*[!0-9]*) after=0;; esac
  echo "     admission r7: logged=$logged faked=$faked starts_before=$before starts_after=$after model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission r7: starts wait line logged (starts-check re-validation held it)" '[ "$logged" = 1 ]' "$o"
  check "admission r7: no fake pi spawn while starts budget spent" '[ "$faked" = 0 ]' "$o"
  check "admission r7: no new starts stamp from the held pass" '[ "$after" = "$before" ]' "$o"
  check "admission r7: no slot taken while starts budget spent" '_no_slots "$PISLOTS"' "$o"
  printf '0\n' > "$C/cpu"; rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  rm -f "${PISTATE:?}/starts"
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission r7: rc 0 after starts file cleared" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission r7: reason finished after starts file cleared" '[ "$(field "$o" reason)" = finished ]' "$o"
  unset PISTARTS; export PISTARTS=50
  assert_clean "$o" 0
}
t_admission_recheck_r4() { # PIHARDCAP=1: a pislot-style slot appears while parked on the starts.lock take; no spawn while it exists, rc 0 after it goes
  local o="$C/o-r4" bg="" hit=0 holder="" logged=0 faked=0 existed=0 other=0
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/st4.hit" "${C:?}/park/st4.go"
  park st4 mkdir "*/starts.lock"
  PIHARDCAP=1 PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r4.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait st4 15; then hit=1; fi
  check "admission r4: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  sleep 60 >/dev/null 2>&1 & holder=$!; bg_record "$holder"
  mkdir -p "${PISLOTS:?}/s1"; printf '%s\n' "$holder" > "${PISLOTS:?}/s1/pid"; printf 'otherpool\n' > "${PISLOTS:?}/s1/pool"
  : > "$C/procalive.$holder"
  park_go st4
  if _adm_wait_line "$o.model" "hardcap wait cap=1 running=1" 15; then logged=1; fi
  [ -e "$FAKELOG" ] && faked=1
  [ -d "${PISLOTS:?}/s1" ] && existed=1
  [ -d "${PISLOTS:?}/s2" ] && other=1
  echo "     admission r4: logged=$logged faked=$faked existed=$existed other=$other model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission r4: hardcap wait line logged while slot exists" '[ "$logged" = 1 ]' "$o"
  check "admission r4: no fake pi spawn while hardcap slot exists" '[ "$faked" = 0 ]' "$o"
  check "admission r4: seeded slot still there while shut" '[ "$existed" = 1 ]' "$o"
  check "admission r4: no second slot taken while hardcap full" '[ "$other" = 0 ]' "$o"
  rm -rf "${PISLOTS:?}/s1"
  for _hc in $(/usr/bin/pgrep -P "$holder" 2>/dev/null); do kill -KILL "$_hc" 2>/dev/null; done; kill -KILL "$holder" 2>/dev/null; _wall_wait_bg "$holder" 3; wait "$holder" 2>/dev/null
  rm -f "$C/procalive.$holder"
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission r4: rc 0 after seeded slot goes" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission r4: reason finished after seeded slot goes" '[ "$(field "$o" reason)" = finished ]' "$o"
  unset PIHARDCAP
  assert_clean "$o" 0
}

t_admission_recheck_r5() { # a hold beyond --max-hold seeded during the CPU wait gives exit 75 capacity-exhausted promptly, held_secs <= --max-hold
  local o="$C/o-r5" bg="" hit=0 hs="" el=0 t0=0
  _adm_reset
  printf '100\n' > "$C/cpu"
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/sleep.parks"; rm -f "${C:?}/park/w.hit" "${C:?}/park/w.go"
  park w sleep "1"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 60 >"$C/run-r5.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait w 15; then hit=1; fi
  check "admission r5: parked in CPU wait sleep" '[ "$hit" = 1 ]' "$o"
  t0=$SECONDS
  _adm_seed_hold 600
  rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  printf '0\n' > "$C/cpu"
  park_go w
  _adm_finish "$bg" 15
  el=$((SECONDS-t0))
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  hs=$(field "$o" held_secs)
  echo "     admission r5: rc=$_adm_rc elapsed=${el}s held_secs=$hs model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission r5: exit 75 capacity-exhausted" '[ "$_adm_rc" = 75 ] && [ "$(field "$o" reason)" = capacity-exhausted ]' "$o"
  check "admission r5: prompt (under 15 s)" '[ "$el" -lt 15 ]' "$o"
  check "admission r5: held_secs within --max-hold 60" 'case $hs in ""|*[!0-9-]*) false;; *) [ "$hs" -le 60 ];; esac' "$o"
  check "admission r5: no fake pi spawned" '[ ! -e "$FAKELOG" ]' "$o"
  check "admission r5: no slot left" '_no_slots "$PISLOTS"' "$o"
  rm -f "${PIHOLDS:?}/codex_m1"
  assert_clean "$o" 75
}

t_admission_recheck_r6() { # a failed re-check (cpu closed) leaves no new line in PISTATE/starts
  local o="$C/o-r6" bg="" hit=0 before="" after="" logged=0
  _adm_reset
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mkdir.parks"; rm -f "${C:?}/park/st6.hit" "${C:?}/park/st6.go"
  park st6 mkdir "*/starts.lock"
  PATH=$(park_path) runp --out "$o" --prompt finish --hold-on nowhere --hold 1 --max-hold 3600 >"$C/run-r6.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait st6 15; then hit=1; fi
  check "admission r6: parked on starts.lock mkdir" '[ "$hit" = 1 ]' "$o"
  if [ "$hit" != 1 ]; then _adm_stop "$o" "$bg"; return 0; fi
  printf 'closed\n' > "${PISTATE:?}/cpu.gate"
  printf '%s 100\n' "$(date +%s)" > "${PISTATE:?}/cpu.samples"
  printf '100\n' > "$C/cpu"
  before=$(awk 'END{print NR+0}' "${PISTATE:?}/starts" 2>/dev/null); case $before in ''|*[!0-9]*) before=0;; esac
  park_go st6
  if _adm_wait_line "$o.model" "cpu hold busy=" 15; then logged=1; fi
  after=$(awk 'END{print NR+0}' "${PISTATE:?}/starts" 2>/dev/null); case $after in ''|*[!0-9]*) after=0;; esac
  echo "     admission r6: logged=$logged starts_before=$before starts_after=$after model=$(cat "$o.model" 2>/dev/null | tr '\n' '|')"
  check "admission r6: cpu hold line logged (failed re-check happened)" '[ "$logged" = 1 ]' "$o"
  check "admission r6: no new starts stamp after failed re-check" '[ "$after" = "$before" ]' "$o"
  printf '0\n' > "$C/cpu"; rm -f "${PISTATE:?}/cpu.samples" "${PISTATE:?}/cpu.gate"
  _adm_finish "$bg" 15
  if [ "$_adm_rc" = 999 ]; then _adm_stop "$o" "$bg"; fi
  check "admission r6: rc 0 after gate opens" '[ "$_adm_rc" = 0 ]' "$o"
  check "admission r6: reason finished after gate opens" '[ "$(field "$o" reason)" = finished ]' "$o"
  assert_clean "$o" 0
}

t_doc_admission_recheck() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh hline rline
  [ -f "$readme" ] || { check "doc recheck: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc recheck: pirun.sh exists" 'false' ""; return; }
  hline=$(grep -F 'Before every try a run waits out its pool' "$pirun" 2>/dev/null | head -n 1); [ -n "${hline:-}" ] || hline=""
  rline=$(grep -F 'Before every try a run waits out its pool' "$readme" 2>/dev/null | head -n 1); [ -n "${rline:-}" ] || rline=""
  echo "     doc recheck: header line=[$hline]"
  echo "     doc recheck: readme line=[$rline]"
  check "doc recheck: header says hold and gates re-checked when slot taken" 'printf "%s" "$hline" | grep -qF "re-checked when the slot is taken"' ""
  check "doc recheck: README says hold and gates re-checked when slot taken" 'printf "%s" "$rline" | grep -qF "re-checked when the slot is taken"' ""
  check "doc recheck: header keeps before-every-try waits out hold" 'printf "%s" "$hline" | grep -qF "Before every try a run waits out its pool'"'"'s hold"' ""
  check "doc recheck: README keeps before-every-try waits out hold" 'printf "%s" "$rline" | grep -qF "Before every try a run waits out its pool'"'"'s hold"' ""
  return 0
}

t_doc_hardcap_capped_only() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh rpara hline rline bt
  bt='`'
  [ -f "$readme" ] || { check "doc hardcap capped: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc hardcap capped: pirun.sh exists" 'false' ""; return; }
  hline=$(sed -n '1,110p' "$pirun" | grep -F 'PIHARDCAP, if set, is a hard cap on all live slots in PISLOTS, checked under one Mac-wide lock.' | head -n 1); [ -n "${hline:-}" ] || hline=""
  rpara=$(grep -F '`pislot.sh` interop:' "$readme" 2>/dev/null | head -n 1); [ -n "${rpara:-}" ] || rpara=""
  rline=$(grep -F 'it limits all live slots in' "$readme" 2>/dev/null | head -n 1); [ -n "${rline:-}" ] || rline=""
  echo "     doc hardcap capped: header line=[$hline]"
  echo "     doc hardcap capped: pislot para=[$rpara]"
  echo "     doc hardcap capped: readme line=[$rline]"
  check "doc hardcap capped: header says lock only by PIHARDCAP runs, cap holds only among capped runs" 'printf "%s" "$hline" | grep -qF "taken only by runs that set PIHARDCAP, so the cap holds only among capped runs"' ""
  check "doc hardcap capped: README pislot para says pislot.sh ignores the cap and its lock" 'printf "%s" "$rpara" | grep -qF "ignores the cap and its lock"' ""
  check "doc hardcap capped: README says lock only by PIHARDCAP runs, cap holds only among capped runs" 'printf "%s" "$rline" | grep -qF "taken only by runs that set PIHARDCAP, so the cap holds only among capped runs"' ""
  return 0
}

# --- r9-1b locked hold/gate updates (pool_write, success clear, cpu.gate) ---
_r9_wait_line() { # _r9_wait_line FILE PATTERN SECS: 0 when PATTERN lands within SECS
  local _f=$1 _pat=$2 _secs=${3:-15} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    grep -q "$_pat" "$_f" 2>/dev/null && return 0
    sleep 0.2
  done
  grep -q "$_pat" "$_f" 2>/dev/null
}
_r9_wait_line_or_exit() { # _r9_wait_line_or_exit FILE PATTERN EXITFILE SECS: 0 when PATTERN lands; 1 on timeout or EXITFILE first
  local _f=$1 _pat=$2 _xf=$3 _secs=${4:-15} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    grep -q "$_pat" "$_f" 2>/dev/null && return 0
    [ -e "$_xf" ] && return 1
    sleep 0.2
  done
  grep -q "$_pat" "$_f" 2>/dev/null
}
_r9_wait_bg() { # _r9_wait_bg BG SECS: 0 when BG exited
  local _bg=$1 _secs=${2:-20} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_secs" ]; do
    kill -0 "$_bg" 2>/dev/null || return 0
    sleep 0.2
  done
  ! kill -0 "$_bg" 2>/dev/null
}
_r9_finish() { # _r9_finish BG SECS: sets _r9_rc (999 on timeout)
  local _bg=$1 _secs=${2:-20}
  if _r9_wait_bg "$_bg" "$_secs"; then wait "$_bg" 2>/dev/null; _r9_rc=$?; else _r9_rc=999; fi
  return 0
}
_r9_stop() { # _r9_stop PFX BG: TERM the recorded pirun pid and BG, bounded
  local _pfx=$1 _bg=$2 _pp=""
  _pp=$(field "$_pfx" pid 2>/dev/null); bg_record "$_pp"
  case $_pp in ''|*[!0-9]*) :;; *) kill -TERM "$_pp" 2>/dev/null;; esac
  kill -TERM "$_bg" 2>/dev/null
  _r9_wait_bg "$_bg" 10 || kill -KILL "$_bg" 2>/dev/null
  wait "$_bg" 2>/dev/null
  return 0
}
_r9_lock_pid_is() { # _r9_lock_pid_is LOCKDIR PID: lock dir exists and its pid file holds PID
  [ -d "$1" ] && [ -f "$1/pid" ] && [ "$(cat "$1/pid" 2>/dev/null)" = "$2" ]
}
t_lock_pool_write_held_at_mv() { # pool_write holds PSF.lock across the holds mv; a second writer waits and the later epoch wins
  local o="$C/o1" o2="$C/o2" bg="" bg2="" hit=0 ppid="" lockok=0 notwritten=1 e1="" final="" l1=1 l2=1 rc1=999 rc2=999 _t0=0 _tf=""
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mv.parks"; rm -f "${C:?}/park/pw.hit" "${C:?}/park/pw.go"
  park pw mv '*/holds/*.tmp.*'
  FAKECOUNT="$C/count1" FAKELOG="$C/argv1" PATH=$(park_path) runp --out "$o" --prompt cap --hold-on ALL_TARGETS_SKIPPED --hold 3 --max-hold 60 >"$C/run1.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait pw 15; then hit=1; fi
  ppid=$(field "$o" pid 2>/dev/null); bg_record "$ppid"
  check "pool write lock: parked at holds mv with pirun pid seen" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  if [ "$hit" != 1 ]; then park_go pw; _r9_stop "$o" "$bg"; return 0; fi
  if _r9_lock_pid_is "${PISTATE:?}/pools/codex_m1.lock" "$ppid"; then lockok=1; fi
  for _tf in "${PIHOLDS:?}"/codex_m1.tmp.*; do [ -f "$_tf" ] && e1=$(cat "$_tf" 2>/dev/null); done
  case $e1 in ''|*[!0-9-]*) e1=0;; esac
  echo "     pool write lock: lockok=$lockok ppid=$ppid e1=$e1 lockpid=$(cat "${PISTATE:?}/pools/codex_m1.lock/pid" 2>/dev/null)"
  check "pool write lock: PSF.lock held by parked pirun at holds mv" '[ "$lockok" = 1 ]' "$o"
  check "pool write lock: parked tmp epoch read" '[ "$e1" != 0 ]' "$o"
  FAKECOUNT="$C/count2" FAKELOG="$C/argv2" PATH=$(park_path) runp --out "$o2" --prompt cap --hold-on ALL_TARGETS_SKIPPED --hold 6 --max-hold 60 >"$C/run2.log" 2>&1 &
  bg2=$!; bg_record "$bg2"
  _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt 6 ]; do
    [ -s "${PIHOLDS:?}/codex_m1" ] && { notwritten=0; break; }
    kill -0 "$bg2" 2>/dev/null || break
    sleep 0.2
  done
  echo "     pool write lock: second writer notwritten=$notwritten poolfile=$(cat "${PIHOLDS:?}/codex_m1" 2>/dev/null)"
  check "pool write lock: second writer has not written while first parked" '[ "$notwritten" = 1 ]' "$o"
  park_go pw
  if _r9_wait_line "$o.model" "hold until" 10; then l1=0; fi
  if _r9_wait_line "$o2.model" "hold until" 8; then l2=0; fi
  final=$(cat "${PIHOLDS:?}/codex_m1" 2>/dev/null); case $final in ''|*[!0-9-]*) final=0;; esac
  echo "     pool write lock: l1=$l1 l2=$l2 e1=$e1 final=$final"
  check "pool write lock: both writers logged their hold" '[ "$l1" = 0 ] && [ "$l2" = 0 ]' "$o"
  check "pool write lock: final hold is the later epoch (never earlier)" '[ "$final" -gt "$e1" ]' "$o"
  if [ "$l1" != 0 ] || [ "$l2" != 0 ]; then _r9_stop "$o2" "$bg2"; _r9_stop "$o" "$bg"; return 0; fi
  _r9_finish "$bg" 20; rc1=$_r9_rc; if [ "$rc1" = 999 ]; then _r9_stop "$o" "$bg"; fi
  _r9_finish "$bg2" 20; rc2=$_r9_rc; if [ "$rc2" = 999 ]; then _r9_stop "$o2" "$bg2"; fi
  check "pool write lock: both runs rc 0 finished" '[ "$rc1" = 0 ] && [ "$rc2" = 0 ] && [ "$(field "$o" reason)" = finished ] && [ "$(field "$o2" reason)" = finished ]' "$o"
  assert_clean "$o" 0
  assert_clean "$o2" 0
}
t_lock_pool_write_fallback_without_lock() { # PSF.lock unmakeable at pool_write: hold still written, fallback logged, no launch-failed
  local o="$C/o1" bg="" rc=999 snap="" heldline=1 t0=0
  t0=$(date +%s)
  cat > "$C/fakepi9.sh" <<'FAKE9EOF'
#!/bin/bash
cat > /dev/null
_n=$(($(cat "${FAKECOUNT:?}" 2>/dev/null || echo 0)+1)); printf '%s\n' "$_n" > "${FAKECOUNT:?}"
if [ "$_n" = 1 ]; then
  rm -rf "${PISTATE:?}/pools"; : > "${PISTATE:?}/pools"
  printf '%s\n' '{"type":"auto_retry_end","success":false,"finalError":"503: {\"message\":\"Service temporarily unavailable: all targets were skipped by pre-dispatch filters\",\"type\":\"service_unavailable\",\"code\":\"ALL_TARGETS_SKIPPED\"}"}'
  exit 1
fi
printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
FAKE9EOF
  chmod +x "$C/fakepi9.sh"
  runp --out "$o" --pi "$C/fakepi9.sh" --prompt cap --hold-on ALL_TARGETS_SKIPPED --hold 4 --max-hold 60 >"$C/run.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if _r9_wait_line_or_exit "$o.model" "hold until" "$o.exit" 20; then heldline=0; fi
  snap=$(cat "${PIHOLDS:?}/codex_m1" 2>/dev/null); case $snap in ''|*[!0-9-]*) snap=0;; esac
  rm -f "${PISTATE:?}/pools"; mkdir -p "${PISTATE:?}/pools"
  echo "     pool write fallback: heldline=$heldline snap=$snap t0=$t0 model=$(tr '\n' '|' < "$o.model" 2>/dev/null)"
  check "pool write fallback: hold line logged" '[ "$heldline" = 0 ]' "$o"
  check "pool write fallback: without-lock line logged" 'grep -q "pool hold write without lock" "$o.model" 2>/dev/null' "$o"
  check "pool write fallback: hold still written without lock" '[ "$snap" -gt "$t0" ]' "$o"
  _r9_finish "$bg" 15; rc=$_r9_rc; if [ "$rc" = 999 ]; then _r9_stop "$o" "$bg"; fi
  check "pool write fallback: rc 0 finished, not launch-failed" '[ "$rc" = 0 ] && [ "$(field "$o" reason)" = finished ]' "$o"
  assert_clean "$o" 0
}

_r9_clear_pi() { # _r9_clear_pi: fake pi that seeds a fresh hold on try 1 (so the success clear has something to remove), then succeeds
  cat > "$C/fakepi9.sh" <<'FAKE9EOF'
#!/bin/bash
cat > /dev/null
_n=$(($(cat "${FAKECOUNT:?}" 2>/dev/null || echo 0)+1)); printf '%s\n' "$_n" > "${FAKECOUNT:?}"
if [ "$_n" = 1 ]; then
  printf '%s\n' "$(( $(date +%s) + 600 ))" > "${PIHOLDS:?}/codex_m1"
  printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
  exit 0
fi
printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
FAKE9EOF
  chmod +x "$C/fakepi9.sh"
}
t_lock_pool_clear_held_at_rm() { # success clear takes PSF.lock and holds it across the rm
  local o="$C/o1" bg="" rc=999 hit=0 ppid="" lockok=0 cleared=0 fl="" i=0
  _r9_clear_pi
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/rm.parks"; rm -f "${C:?}/park/clr.hit" "${C:?}/park/clr.go"
  park clr rm '*/holds/codex_m1'
  PATH=$(park_path) runp --out "$o" --pi "$C/fakepi9.sh" --prompt finish --hold-on nowhere >"$C/run.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait clr 15; then hit=1; fi
  ppid=$(field "$o" pid 2>/dev/null); bg_record "$ppid"
  check "pool clear lock: parked at clear rm with pirun pid seen" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  if [ "$hit" != 1 ]; then park_go clr; _r9_stop "$o" "$bg"; return 0; fi
  if _r9_lock_pid_is "${PISTATE:?}/pools/codex_m1.lock" "$ppid"; then lockok=1; fi
  [ -e "${PIHOLDS:?}/codex_m1" ] && cleared=1
  if [ "$lockok" != 1 ]; then echo "     pool clear lock: BAD lockpid=$(cat "${PISTATE:?}/pools/codex_m1.lock/pid" 2>/dev/null) holdpresent=$cleared"; fi
  check "pool clear lock: PSF.lock held by owning pirun while clear rm parked" '[ "$lockok" = 1 ]' "$o"
  check "pool clear lock: hold still present at parked rm" '[ "$cleared" = 1 ]' "$o"
  park_go clr
  _r9_finish "$bg" 15; rc=$_r9_rc; if [ "$rc" = 999 ]; then _r9_stop "$o" "$bg"; fi
  fl=$(cat "$o.stderr" 2>/dev/null)
  check "pool clear lock: rc 0 finished and hold cleared" '[ "$rc" = 0 ] && [ "$(field "$o" reason)" = finished ] && [ ! -e "${PIHOLDS:?}/codex_m1" ]' "$o"
  check "pool clear lock: no pool hold clear without lock line" '! grep -q "pool hold clear without lock" "$o.model" 2>/dev/null' "$o"
  assert_clean "$o" 0
}
t_lock_pool_clear_fallback_without_lock() { # PSF.lock unmakeable at the clear: rm anyway, fallback logged, rc 0
  local o="$C/o1" bg="" rc=999 i=0 done=0
  _r9_clear_pi
  cat > "$C/fakepi9b.sh" <<'FAKE9BEOF'
#!/bin/bash
cat > /dev/null
_n=$(($(cat "${FAKECOUNT:?}" 2>/dev/null || echo 0)+1)); printf '%s\n' "$_n" > "${FAKECOUNT:?}"
rm -rf "${PISTATE:?}/pools"; : > "${PISTATE:?}/pools"
printf '%s\n' '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
FAKE9BEOF
  chmod +x "$C/fakepi9b.sh"
  runp --out "$o" --pi "$C/fakepi9b.sh" --prompt finish --hold-on nowhere >"$C/run.log" 2>&1 &
  bg=$!; bg_record "$bg"
  i=0; while [ $i -lt 100 ]; do [ -e "$o.exit" ] && { done=1; break; }; kill -0 "$bg" 2>/dev/null || break; sleep 0.2; i=$((i+1)); done
  _r9_finish "$bg" 5; rc=$_r9_rc; if [ "$rc" = 999 ]; then _r9_stop "$o" "$bg"; fi
  rm -f "${PISTATE:?}/pools"; mkdir -p "${PISTATE:?}/pools"
  check "pool clear fallback: run exited (bounded wait)" '[ "$done" = 1 ] || [ "$rc" != 999 ]' "$o"
  check "pool clear fallback: without-lock line logged" 'grep -q "pool hold clear without lock" "$o.model" 2>/dev/null' "$o"
  check "pool clear fallback: hold removed anyway" '[ ! -e "${PIHOLDS:?}/codex_m1" ]' "$o"
  check "pool clear fallback: rc 0 finished, not launch-failed" '[ "$rc" = 0 ] && [ "$(field "$o" reason)" = finished ]' "$o"
  assert_clean "$o" 0
}

t_lock_cpu_gate_held_at_mv() { # cpu.gate read/decide/mv run under cpu.lock (ulk moved from cpu_avg into cpu_open)
  local o="$C/o1" bg="" rc=999 hit=0 ppid="" lockpid="" anypid_ok=0 psf_absent=1
  mkdir -p "${C:?}/parkbin"; : > "${C:?}/parkbin/mv.parks"; rm -f "${C:?}/park/cg.hit" "${C:?}/park/cg.go"
  park cg mv '*/cpu.gate.tmp.*'
  PATH=$(park_path) runp --out "$o" --prompt finish >"$C/run.log" 2>&1 &
  bg=$!; bg_record "$bg"
  if park_wait cg 15; then hit=1; fi
  ppid=$(field "$o" pid 2>/dev/null); bg_record "$ppid"
  check "cpu gate lock: parked at cpu.gate mv with pirun pid seen" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
  if [ "$hit" != 1 ]; then park_go cg; _r9_stop "$o" "$bg"; return 0; fi
  lockpid=$(cat "${PISTATE:?}/cpu.lock/pid" 2>/dev/null)
  if [ -d "${PISTATE:?}/cpu.lock" ] && [ -n "$lockpid" ] && [ "$lockpid" = "$ppid" ]; then anypid_ok=1; fi
  [ -e "${PISTATE:?}/pools/codex_m1.lock" ] && psf_absent=0
  echo "     cpu gate lock: lockok=$anypid_ok ppid=$ppid lockpid=$lockpid psf_absent=$psf_absent gate=$(cat "${PISTATE:?}/cpu.gate" 2>/dev/null)"
  check "cpu gate lock: cpu.lock held by parked pirun at gate mv" '[ "$anypid_ok" = 1 ]' "$o"
  check "cpu gate lock: PSF.lock not held while cpu.lock held (lock order)" '[ "$psf_absent" = 1 ]' "$o"
  park_go cg
  _r9_finish "$bg" 15; rc=$_r9_rc; if [ "$rc" = 999 ]; then _r9_stop "$o" "$bg"; fi
  check "cpu gate lock: rc 0 finished" '[ "$rc" = 0 ] && [ "$(field "$o" reason)" = finished ]' "$o"
  assert_clean "$o" 0
}

t_lock_cpu_unreadable_samples_releases() { # cpu.samples unreadable (mode 000): cpu_avg still returns 0 once it holds cpu.lock (CPUAVG 0), so cpu_open releases it and the run starts
  local o="$C/o1" bg="" rc=999 nolock=1 d="" staged=0 spawned=0
  printf '0\n' > "$C/cpu"
  mkdir -p "${PISTATE:?}"
  printf '%s 50\n' "$(date +%s)" > "${PISTATE:?}/cpu.samples"
  chmod 000 "${PISTATE:?}/cpu.samples"
  if ! cat "${PISTATE:?}/cpu.samples" >/dev/null 2>&1; then staged=1; fi
  rm -f "${PISTATE:?}/cpu.gate"
  check "cpu unreadable: staged cpu.samples unreadable" '[ "$staged" = 1 ]' ""
  ( export PIWAIT=1; runp --out "$o" --prompt finish >"$C/run.log" 2>&1 ) &
  bg=$!; bg_record "$bg"
  _r9_finish "$bg" 20; rc=$_r9_rc; if [ "$rc" = 999 ]; then _r9_stop "$o" "$bg"; fi
  chmod 644 "${PISTATE:?}/cpu.samples" 2>/dev/null
  for d in "${PISTATE:?}"/cpu.lock; do [ -e "$d" ] && nolock=0; done
  [ "$(cat "$C/count" 2>/dev/null)" = 1 ] && spawned=1
  echo "     cpu unreadable: rc=$rc nolock=$nolock reason=$(field "$o" reason 2>/dev/null) stderr=$(cat "$o.stderr" 2>/dev/null)"
  check "cpu unreadable: no cpu.lock left after the run" '[ "$nolock" = 1 ]' "$o"
  check "cpu unreadable: run is not a launch failure (rc 0 finished)" '[ "$rc" = 0 ] && [ "$(field "$o" reason)" = finished ]' "$o"
  check "cpu unreadable: fake pi spawned once" '[ "$spawned" = 1 ]' "$o"
  check "cpu unreadable: no cannot-take-lock stderr" '! grep -q "cannot take lock" "$o.stderr" 2>/dev/null' "$o"
  assert_clean "$o" 0
}

t_doc_locked_hold_gate() {
  local readme=$HERE/README.md pirun=$HERE/pirun.sh
  [ -f "$readme" ] || { check "doc locked hold gate: readme exists" 'false' ""; return; }
  [ -f "$pirun" ] || { check "doc locked hold gate: pirun.sh exists" 'false' ""; return; }
  echo "     doc locked: header-hold=$(grep -c 'pool lock' "$pirun") readme-hold=$(grep -c 'pool lock' "$readme") header-cpu=$(grep -c 'cpu.lock' "$pirun") readme-cpu=$(grep -c 'cpu.lock' "$readme")"
  check "doc locked: header says hold write under the pool lock" 'grep -q "hold write runs under the pool lock" "$pirun"' ""
  check "doc locked: header says CPU gate update under cpu.lock" 'grep -q "CPU gate update runs under cpu.lock" "$pirun"' ""
  check "doc locked: README says hold write under the pool lock" 'grep -q "hold write runs under the pool lock" "$readme"' ""
  check "doc locked: README says CPU gate update under cpu.lock" 'grep -q "CPU gate update runs under cpu.lock" "$readme"' ""
  return 0
}

# --- r9-4 startup-signal fence (emxa/F-P1-1): a reused PREFIX must never keep
# the previous run's .exit/.stop/report once this run holds the lock. One
# shared helper (_startup_sig_row) stages each row under park_capped with a
# seeded old record (.exit 7, .stop pid 424242, OLDREPORT); the thin t_startup_sig_rN
# cases name the row and the mutant each kills (see tdd/mutants/r9-4-*.patch).
_startup_sig_seed() { # _startup_sig_seed OUT: seed the previous run's record
  printf '7\n' > "$1.exit"
  printf '%s\n' '{"state": "ended", "pid": 424242, "started": "2000-01-01T00:00:00Z", "ended": "2000-01-01T00:00:01Z", "exit": 7, "reason": "finished", "signal": null, "tries": 1, "holds": 0, "held_secs": 0}' > "$1.stop"
  printf 'OLDREPORT\n' > "$1.report.md"
  printf 'old events\n' > "$1.events.jsonl"
  printf 'old stderr\n' > "$1.stderr"
}
_startup_sig_waitexit() { # _startup_sig_waitexit EXITFILE SECONDS
  local _f=$1 _s=${2:-15} _t0=$SECONDS
  while [ $((SECONDS-_t0)) -lt "$_s" ]; do [ -s "$_f" ] && return 0; sleep 0.2; done
  [ -s "$_f" ]
}
_startup_sig_row() { # _startup_sig_row MODE: sets _ss_rc _ss_exit _ss_reason _ss_signal _ss_pid _ss_lock _ss_old _ss_bg
  local _mode=$1 o="$C/out" realpy="" _pc_path=$PATH ppid="" hit=0 i=0 _disp=""
  _ss_rc=98; _ss_exit=; _ss_reason=; _ss_signal=; _ss_pid=; _ss_lock=missing; _ss_old=0; _ss_bg=
  mkdir -p "${C:?}/shimbin"
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(/usr/bin/python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null);; esac
  _startup_sig_seed "$o"
  if [ "$_mode" = TERM ] || [ "$_mode" = INT ]; then
    cat > "${C:?}/shimbin/python3" <<EOSHIM
#!${realpy:?}
import os, signal, sys, time
if len(sys.argv) > 5 and sys.argv[5] == "watch":
    for _nm, _sg in (("term", signal.SIGTERM), ("int", signal.SIGINT)):
        try: _st = "ignored" if signal.getsignal(_sg) == signal.SIG_IGN else "other"
        except Exception: _st = "other"
import os, signal, sys, time
if len(sys.argv) > 5 and sys.argv[5] == "watch":
    for _nm, _sg in (("term", signal.SIGTERM), ("int", signal.SIGINT), ("hup", signal.SIGHUP)):
        try: _st = "ignored" if signal.getsignal(_sg) == signal.SIG_IGN else "default"
        except Exception: _st = "other"
        open("$C/watchpark." + _nm, "w").write(_st + "\n")
    try: open("$C/watchpark.pgid", "w").write(str(os.getpgid(0)) + "\n")
    except OSError: pass
    try: open("$C/watchpark.ppgid", "w").write(str(os.getpgid(int(sys.argv[3]))) + "\n")
    except Exception: pass
    try: open("$C/watchpark.ppgid2", "w").write(str(os.getpgid(os.getppid())) + "\n")
    except Exception: pass
    open("$C/watchpark.pid", "w").write(str(os.getpid()) + "\n")
    open("$C/watchpark.hit", "w").close()
    _n = 0
    while not os.path.exists("$C/watchpark.go") and _n < 600:
        time.sleep(0.05); _n += 1
    os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
EOSHIM
    chmod +x "${C:?}/shimbin/python3"
    _pc_path="$C/shimbin:$PATH"
  elif [ "$_mode" = WATCHFAIL ]; then
    cat > "${C:?}/shimbin/python3" <<EOSHIM
#!${realpy:?}
import os, sys, time
if len(sys.argv) > 5 and sys.argv[5] == "watch":
    open("$C/watchfail.pid", "w").write(str(os.getpid()) + "\n")
    open("$C/watchfail.hit", "w").close()
    _n = 0
    while not os.path.exists("$C/watchfail.go") and _n < 600:
        time.sleep(0.05); _n += 1
    sys.exit(1)
os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
EOSHIM
    chmod +x "${C:?}/shimbin/python3"
    _pc_path="$C/shimbin:$PATH"
  elif [ "$_mode" = CATPARK ]; then
    park catpark cat '*out.lock/pid*'
    _pc_path=$(park_path)
  fi
  _sandbox_ok || _pc_path="$_libdir/testbin:$_pc_path"
  PATH="$_pc_path" park_capped 60 200 "$PIRUN" --out "$o" --timeout 30 --sandbox "$C/all.sb" --cwd "$C/wd" --pi "$C/fakepi.sh" --agent-dir "$C/agent" --model omniroute/codex/m1 --thinking high --prompt finish >"$C/run.log" 2>&1 &
  _ss_bg=$!
  bg_record "$_ss_bg"
  if [ "$_mode" = CATPARK ]; then
    i=0
    while [ $i -lt 100 ]; do
      [ -e "$C/park/catpark.hit" ] && { hit=1; break; }
      kill -0 "$_ss_bg" 2>/dev/null || break
      sleep 0.2; i=$((i+1))
    done
    ppid=$(cat "$o.lock/pid" 2>/dev/null)
    bg_record "$ppid"
    echo "     startup CATPARK: hit=$hit ppid=$ppid"
    if [ "$hit" = 1 ]; then
      [ -n "$ppid" ] && kill -TERM -- -"$ppid" 2>/dev/null
      park_go catpark
    else
      echo "     startup CATPARK: no cat park (lock pid read without cat); run must agree with itself"
    fi
  elif [ "$_mode" = WATCHFAIL ]; then
    i=0
    while [ $i -lt 100 ]; do
      [ -e "$C/watchfail.hit" ] && { hit=1; break; }
      kill -0 "$_ss_bg" 2>/dev/null || break
      sleep 0.2; i=$((i+1))
    done
    _disp=$(cat "$C/watchfail.pid" 2>/dev/null); bg_record "$_disp"
    echo "     startup WATCHFAIL: hit=$hit shim=$_disp lockpid=$(cat $o.lock/pid 2>/dev/null)"
    check "startup watchfail: parked at the watch call" '[ "$hit" = 1 ]' "$o"
    : > "$C/watchfail.go"
  else
    i=0
    while [ $i -lt 100 ]; do
      [ -e "$C/watchpark.hit" ] && { hit=1; break; }
      kill -0 "$_ss_bg" 2>/dev/null || break
      sleep 0.2; i=$((i+1))
    done
    ppid=$(cat "$o.lock/pid" 2>/dev/null)
    bg_record "$ppid"
    _disp=$(cat "$C/watchpark.term" 2>/dev/null)
    _wpgid=$(cat "$C/watchpark.pgid" 2>/dev/null); bg_record "$_wpgid"
    _ppgid=$(cat "$C/watchpark.ppgid" 2>/dev/null); [ -n "$_ppgid" ] || _ppgid=$(cat "$C/watchpark.ppgid2" 2>/dev/null)
    case $_ppgid in ''|*[!0-9]*) _ppgid=$(ps -o pgid= -p "$ppid" 2>/dev/null | tr -d ' \t\n');; esac
    echo "     startup $_mode: hit=$hit ppid=$ppid termdisp=$_disp intdisp=$(cat $C/watchpark.int 2>/dev/null) hupdisp=$(cat $C/watchpark.hup 2>/dev/null) wpgid=$_wpgid ppgid=$_ppgid"
    check "startup $_mode: parked at the watch call with the lock pid" '[ "$hit" = 1 ] && [ -n "$ppid" ]' "$o"
    check "startup $_mode: watch parent TERM disposition is default" '[ "$(cat $C/watchpark.term 2>/dev/null)" = default ]' "$o"
    check "startup $_mode: watch parent INT disposition is default" '[ "$(cat $C/watchpark.int 2>/dev/null)" = default ]' "$o"
    check "startup $_mode: watch parent HUP disposition is default" '[ "$(cat $C/watchpark.hup 2>/dev/null)" = default ]' "$o"
    check "startup $_mode: watch parent is not in pirun process group" '[ -n "$_wpgid" ] && [ -n "$_ppgid" ] && [ "$_wpgid" != "$_ppgid" ]' "$o"
    [ -n "$ppid" ] && kill -"$_mode" -- -"$ppid" 2>/dev/null
    : > "$C/watchpark.go"
  fi
  if _wait_bg "$_ss_bg" 150; then wait "$_ss_bg" 2>/dev/null; _ss_rc=$?; else kill -KILL "$_ss_bg" 2>/dev/null; wait "$_ss_bg" 2>/dev/null; _ss_rc=99; fi
  _startup_sig_waitexit "$o.exit" 15 || true
  i=0
  while [ $i -lt 75 ]; do [ ! -e "$o.lock" ] && break; sleep 0.2; i=$((i+1)); done
  _ss_exit=$(cat "$o.exit" 2>/dev/null)
  _ss_reason=$(field "$o" reason 2>/dev/null); _ss_signal=$(field "$o" signal 2>/dev/null)
  _ss_pid=$(field "$o" pid 2>/dev/null)
  [ -e "$o.lock" ] && _ss_lock=present || _ss_lock=gone
  grep -qx OLDREPORT "$o.report.md" 2>/dev/null && _ss_old=1
  echo "     startup $_mode: rc=$_ss_rc exit=$_ss_exit reason=$_ss_reason signal=$_ss_signal pid=$_ss_pid lock=$_ss_lock old=$_ss_old stop=$(cat $o.stop 2>/dev/null)"
  return 0
}
_pty_unavailable_verdict() {
  # Verdict of the pty gate when no pty can be opened: status 1 under CI
  # (GITHUB_ACTIONS=true or CI=true: the gate must run for real there, never
  # pass vacuously), status 0 with an "unrun" note elsewhere. Prints the note.
  if [ "${GITHUB_ACTIONS:-}" = true ] || [ "${CI:-}" = true ]; then
    echo "FAIL: no pty can be opened under CI (CI/GITHUB_ACTIONS is true); the pty gate must run for real here"
    return 1
  fi
  echo "unrun: no pty can be opened here (not under CI); the Orchestrator or CI must run the pty gate"
  return 0
}
t_startup_watch_pgroup_tty() {
  # r9-5 GATE (permanent pin): pirun under a pty, with the watch parent
  # started in its own process group (set -m, no trap-ignore): pirun's own
  # pgid and the tty foreground pgrp must not move, pirun must never stop
  # (no SIGTTOU/SIGTTIN), no job-control notices may reach stderr, and the
  # run must finish 0. Pins advisor option 3 against the pty hazards a
  # non-tty replay cannot see. The inner probe (ptyinner.py, run by
  # script(1) as the session leader's child) samples pgid/fg/stat while
  # pirun runs and records everything to $C/opty.rec; park_capped bounds
  # it (alarm + group KILL) and only its own recorded pids are touched.
  # Where a pty cannot be opened at all (a sandbox: "openpty: Operation
  # not permitted"), _pty_unavailable_verdict decides: under CI it FAILS
  # (no vacuous pass where the gate must run); elsewhere it records
  # "unrun" and passes. The probe runs /bin/sh (/bin/true is absent on macOS).
  local rc=0 scriptok=0 realpy="" _pc_path=$PATH _ppid="" _rec="" i=0
  mkdir -p "${C:?}/shimbin"
  for _cand in /opt/homebrew/bin/python3 /usr/bin/python3; do [ -x "$_cand" ] && { realpy=$_cand; break; }; done
  [ -n "$realpy" ] || realpy=$(type -P python3 2>/dev/null)
  case $realpy in */shim/*) realpy=$(/usr/bin/python3 -I -B -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$realpy" 2>/dev/null);; esac
  cat > "${C:?}/shimbin/python3" <<EOSHIM
#!${realpy:?}
import os, sys, time
_args = sys.argv[1:]
_watch = []
_ci = -1
if "-c" in _args:
    _ci = _args.index("-c")
    if _ci + 2 < len(_args): _watch = _args[_ci + 2:]
if _watch and _watch[0] == "watch":
    try: open("$C/watchtty.pgid", "w").write(str(os.getpgid(0)) + "\n")
    except OSError: pass
    try: open("$C/watchtty.pid", "w").write(str(os.getpid()) + "\n")
    except OSError: pass
    _orig_sleep = time.sleep
    _parked = []
    def _sleep(secs):
        if not _parked:
            _parked.append(1)
            open("$C/watchtty.hit", "w").close()
            _n = 0
            while not os.path.exists("$C/watchtty.go") and _n < 600:
                _orig_sleep(0.05); _n += 1
        return _orig_sleep(secs)
    time.sleep = _sleep
    sys.argv = ["-c"] + _watch
    exec(compile(_args[_ci + 1], "<watch>", "exec"), {"__name__": "__main__"})
    sys.exit(0)
os.execv("${realpy:?}", ["${realpy:?}"] + sys.argv[1:])
EOSHIM
  chmod +x "${C:?}/shimbin/python3"
  _pc_path="$C/shimbin:$PATH"
  _sandbox_ok || _pc_path="$_libdir/testbin:$_pc_path"
  cat > "${C:?}/ptyinner.py" <<'PYEOF'
import os, subprocess, sys, time
pirun, outp, casesub, harnesspath = sys.argv[1:5]
recp = outp + ".rec"
def rec(**kw):
    try:
        with open(recp, "a") as f:
            for k, v in sorted(kw.items()): f.write("%s=%s\n" % (k, v))
    except OSError: pass
def fg():
    try: return os.tcgetpgrp(0)
    except OSError: return -1
def pg(pid):
    try: return os.getpgid(pid)
    except OSError: return -1
try:
    os.tcgetpgrp(0)
    rec(ttyok=1)
except OSError:
    rec(ttyok=0); rec(done=1); sys.exit(0)
env = dict(os.environ); env["PATH"] = harnesspath
before_pgid = pg(0); before_fg = fg()
rec(before_pgid=before_pgid, before_fg=before_fg, inner_pid=os.getpid())
so = open(outp + ".stdout", "w"); se = open(outp + ".stderr", "w")
p = subprocess.Popen([pirun, "--out", outp, "--timeout", "30", "--sandbox", casesub + "/all.sb", "--cwd", casesub + "/wd", "--pi", casesub + "/fakepi.sh", "--agent-dir", casesub + "/agent", "--model", "omniroute/codex/m1", "--thinking", "high", "--prompt", "finish"], stdin=subprocess.DEVNULL, stdout=so, stderr=se, env=env, close_fds=True)
rec(pirun_pid=p.pid, pirun_pgid0=pg(p.pid))
pgids = set(); fgs = set(); stopped = 0; sampled_watch = 0
t0 = time.time()
while time.time() - t0 < 100:
    pp = pg(p.pid); ff = fg()
    if pp >= 0: pgids.add(pp)
    fgs.add(ff)
    if pp >= 0:
        try:
            st = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(p.pid)], capture_output=True, text=True, timeout=5).stdout
        except Exception:
            st = ""
        if "T" in st: stopped += 1
    hitp = casesub + "/watchtty.pgid"
    if not sampled_watch and os.path.exists(casesub + "/watchtty.hit") and os.path.exists(hitp):
        rec(watch_pgid=open(hitp).read().strip(), pid_pgid_now=pp, fg_now=ff)
        sampled_watch = 1
        try: open(casesub + "/watchtty.go", "w").close()
        except OSError: pass
    if p.poll() is not None: break
    time.sleep(0.1)
try: open(casesub + "/watchtty.go", "w").close()
except OSError: pass
try: rc = p.wait(timeout=30)
except Exception:
    try: p.kill()
    except OSError: pass
    rc = -9
for f in (so, se):
    try: f.close()
    except OSError: pass
def slurp(path):
    try: return open(path).read()
    except OSError: return ""
errtxt = slurp(outp + ".stderr"); outtxt = slurp(outp + ".stdout")
notices = 0
for w in ("[1]", "Done", "Hangup", "Stopped", "Continued", "job control", "cannot set terminal"):
    if w in errtxt or w in outtxt: notices += 1
rec(rc=rc, pgids=",".join(str(x) for x in sorted(pgids)), fgs=",".join(str(x) for x in sorted(fgs)), after_pgid=pg(0), after_fg=fg(), stopped=stopped, notices=notices, stderr_len=len(errtxt), stdout_len=len(outtxt), done=1)
sys.exit(0)
PYEOF
  if command -v script >/dev/null 2>&1; then
    script -q /dev/null /bin/sh -c : </dev/null >/dev/null 2>&1 && scriptok=1 #PTYPROBE
  fi
  if [ "$scriptok" = 0 ]; then
    echo "     pty gate: script present=$(command -v script 2>/dev/null) but no pty can be opened here"
    _pv_out=$(_pty_unavailable_verdict); _pv=$? #PTYVERDICT
    echo "     pty gate: $_pv_out"
    check "pty gate: no pty is a failure under CI, unrun (flagged) elsewhere" '[ "$_pv" = 0 ]' ""
    return 0
  fi
  ( PATH="$_pc_path" park_capped 120 200 script -q /dev/null "$realpy" -I -B "$C/ptyinner.py" "$PIRUN" "$C/opty" "$C" "$_pc_path" >"$C/pty.log" 2>&1 ) &
  _ppid=$!
  bg_record "$_ppid"
  i=0
  while [ $i -lt 600 ]; do
    grep -q '^done=1' "$C/opty.rec" 2>/dev/null && break
    kill -0 "$_ppid" 2>/dev/null || break
    sleep 0.2; i=$((i+1))
  done
  _wait_bg "$_ppid" 50; wait "$_ppid" 2>/dev/null; rc=$?
  [ -s "$C/opty.exit" ] && : > "$C/watchtty.go" 2>/dev/null
  bg_record "$(cat $C/watchtty.pid 2>/dev/null)"
  bg_record "$(cat "$C/opty.lock/pid" 2>/dev/null)"
  _rec=$(cat "$C/opty.rec" 2>/dev/null | tr '\n' ';')
  echo "     pty gate: rc=$rc rec=[${_rec}] exit=$(cat $C/opty.exit 2>/dev/null) reason=$(field $C/opty reason 2>/dev/null) stderr=[$(cat $C/opty.stderr 2>/dev/null | tr '\n' ';' | head -c 300)]"
  check "pty gate: inner probe finished inside its cap" '[ "$rc" = 0 ] && grep -q "^done=1" "$C/opty.rec" 2>/dev/null' ""
  check "pty gate: tty present for the inner probe" '[ "$(grep "^ttyok=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = 1 ]' ""
  check "pty gate: pirun finished 0 under the pty" '[ "$(cat $C/opty.exit 2>/dev/null)" = 0 ] && [ "$(field $C/opty reason)" = finished ]' "$C/opty"
  check "pty gate: pirun pgid never moved" '[ "$(grep "^pgids=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = "$(grep "^before_pgid=" $C/opty.rec 2>/dev/null | cut -d= -f2)" ]' "$C/opty"
  check "pty gate: tty foreground pgrp never moved" '[ "$(grep "^fgs=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = "$(grep "^before_fg=" $C/opty.rec 2>/dev/null | cut -d= -f2)" ] && [ "$(grep "^after_fg=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = "$(grep "^before_fg=" $C/opty.rec 2>/dev/null | cut -d= -f2)" ]' "$C/opty"
  check "pty gate: pirun never stopped (no SIGTTOU/SIGTTIN)" '[ "$(grep "^stopped=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = 0 ]' "$C/opty"
  check "pty gate: no job-control notices on stderr/stdout" '[ "$(grep "^notices=" $C/opty.rec 2>/dev/null | cut -d= -f2)" = 0 ] && [ ! -s "$C/opty.stderr" ]' "$C/opty"
  check "pty gate: watch parent ran in its own pgroup, not pirun" '[ -n "$(grep "^watch_pgid=" $C/opty.rec 2>/dev/null | cut -d= -f2)" ] && [ "$(grep "^watch_pgid=" $C/opty.rec 2>/dev/null | cut -d= -f2)" != "$(grep "^pirun_pgid0=" $C/opty.rec 2>/dev/null | cut -d= -f2)" ]' "$C/opty"
  return 0
}

t_startup_watch_wait_status() {
  # r9-5b defect 1: the watch parent's status must come from wait, also when
  # the parent is already gone (and reaped by bash) before the loop looks.
  # The launch lines are extracted from pirun.sh by marker, so this follows
  # the real code. Deterministic: the harness sources the launch line, then
  # polls until kill -0 says the child is gone (bash has reaped it, so the
  # "already exited" state is certain, not a race), and only then sources the
  # loop lines. A failing or signal-killed parent must leave _wrc non-zero;
  # a live parent that outlives a trapped signal (wait returns >128) must
  # still be waited for to its real status.
  # r9-5c defect 3: a trapped signal interrupts wait (128+n) and its handler
  # runs before the loop looks again; when the parent exits while that
  # handler runs (a slow handler or a scheduler delay), the status must still
  # be the parent's own (0 is success, 3 is a failure), never 128+n. The
  # slowtrap rows make that window certain: the stand-in parent stays alive
  # until the USR1 handler creates its go file, and the handler then polls
  # kill -0 (deadline 10 s) until the parent has exited and been reaped. A
  # row whose USR1 arrived before the loop started (hloop not 1) is re-run,
  # at most 3 tries, so the window is the one inside the wait loop.
  local launch="$C/wlaunch.sh" loop="$C/wloop.sh" mode rc
  mkdir -p "${C:?}/wbin"
  awk '/\( exec python3 -I -B -c "\$PY" watch "\$OUT"/ {print; exit}' "$HERE/pirun.sh" > "$launch"
  awk '/\( exec python3 -I -B -c "\$PY" watch "\$OUT"/ {on=1; next} /^  if \[ "\$_wrc" -ne 0 \]/ {on=0} on {print}' "$HERE/pirun.sh" > "$loop"
  check "watch wait: launch line and wait lines extracted from pirun.sh" '[ -s "$launch" ] && [ -s "$loop" ] && grep -q "_wrc" "$loop" && grep -q "wait" "$loop"' ""
  cat > "${C:?}/wbin/python3" <<'EOSHIM'
#!/bin/bash
case ${WMODE:-} in
  exit3) exit 3;;
  killed) kill -KILL $$; sleep 5;;
  slow) sleep 1; exit 4;;
  slowtrap0|slowtrap3) _i=0; while [ ! -e "$WGO" ] && [ $_i -lt 200 ]; do sleep 0.05; _i=$((_i+1)); done; exit ${WMODE#slowtrap};;
esac
exit 0
EOSHIM
  chmod +x "${C:?}/wbin/python3"
  cat > "${C:?}/wharness.sh" <<'EOHARN'
set -u
PY=x; OUT=$2; STARTED=x; REPORT=x
PATH=$1/wbin:$PATH; export PATH
WMODE=$3; export WMODE
WGO=$1/wgo.$3; rm -f "${WGO:?}"; export WGO
. "$1/wlaunch.sh"
_inloop=0; _hloop=; _hlive=
case $WMODE in
  slow|slowtrap*)
    if [ "$WMODE" = slow ]; then
      trap ':' USR1
    else
      trap '_hloop=$_inloop; kill -0 "$_w" 2>/dev/null && _hlive=1; : > "$WGO"; _j=0; while kill -0 "$_w" 2>/dev/null && [ $_j -lt 100 ]; do sleep 0.1; _j=$((_j+1)); done' USR1
    fi
    ( sleep 0.3; kill -USR1 $$ ) </dev/null >/dev/null 2>&1 &
    _sender=$!;;
  *)
    _i=0; while kill -0 "$_w" 2>/dev/null && [ $_i -lt 100 ]; do sleep 0.1; _i=$((_i+1)); done
    if kill -0 "$_w" 2>/dev/null; then echo "child-still-alive"; fi;;
esac
_inloop=1
. "$1/wloop.sh"
echo "wrc=$_wrc"
[ -n "$_hloop" ] && echo "hloop=$_hloop"
[ -n "$_hlive" ] && echo "hlive=$_hlive"
[ -n "${_sender:-}" ] && wait "$_sender" 2>/dev/null
exit 0
EOHARN
  for mode in exit3 killed slow slowtrap0 slowtrap3; do
    _try=0
    while [ $_try -lt 3 ]; do
      _try=$((_try+1))
      park_capped 30 100 /bin/bash "$C/wharness.sh" "$C" "$C/wout" "$mode" </dev/null >"$C/wh.$mode" 2>&1; rc=$?
      case $mode in slowtrap*) grep -qx "hloop=1" "$C/wh.$mode" || continue;; esac
      break
    done
    echo "     watch wait $mode: rc=$rc try=$_try $(tr '\n' ' ' < "$C/wh.$mode")"
  done
  check "watch wait: parent that failed before the loop is a failure (exit 3)" 'grep -qx "wrc=3" "$C/wh.exit3"' ""
  check "watch wait: parent killed by a signal before the loop is a failure" 'grep -qE "^wrc=(137|9)$" "$C/wh.killed"' ""
  check "watch wait: live parent is waited for through a trapped signal (exit 4)" 'grep -qx "wrc=4" "$C/wh.slow"' ""
  check "watch wait: slow USR1 handler ran inside the wait loop with the parent live (rows exit 0, exit 3)" 'grep -qx "hloop=1" "$C/wh.slowtrap0" && grep -qx "hlive=1" "$C/wh.slowtrap0" && grep -qx "hloop=1" "$C/wh.slowtrap3" && grep -qx "hlive=1" "$C/wh.slowtrap3"' ""
  check "watch wait: parent exits 0 while a slow trap handler runs is success (wrc=0, not 128+USR1)" 'grep -qx "wrc=0" "$C/wh.slowtrap0"' ""
  check "watch wait: parent exits 3 while a slow trap handler runs keeps its own status (wrc=3)" 'grep -qx "wrc=3" "$C/wh.slowtrap3"' ""
  return 0
}

t_startup_watch_pgroup_tty_probe() {
  # r9-5b defect 2a: the pty gate's availability probe must name a program
  # that exists on this host (macOS has no /bin/true, so the old probe always
  # reported "no pty" and the gate never ran). The case's own probe line is
  # extracted by its #PTYPROBE marker, so the pin follows the real code. It
  # must be a script(1) call whose program is /bin/sh or /usr/bin/true (both
  # exist on macOS and Linux) and that program must be executable here.
  local line prog
  line=$(grep -E ' #PTYPROBE$' "$HERE/test-fixes.sh" 2>/dev/null | head -1)
  prog=$(printf '%s\n' "$line" | sed -n 's|.*script -q /dev/null \(/[^ ]*\).*|\1|p')
  echo "     pty probe line: [$(printf '%s' "$line" | sed 's/^ *//')] prog=[$prog]"
  check "pty probe: one marked probe line using script -q /dev/null PROG" '[ -n "$line" ] && [ -n "$prog" ]' ""
  check "pty probe: program exists and is executable on this host" '[ -n "$prog" ] && [ -x "$prog" ]' ""
  check "pty probe: program is one that exists on macOS and Linux" 'case $prog in /bin/sh|/usr/bin/true) true;; *) false;; esac' ""
  return 0
}

t_startup_watch_pgroup_tty_verdict() {
  # r9-5b defect 2b: when the pty gate cannot open a pty, the verdict comes
  # from _pty_unavailable_verdict (defined before the gate): under CI
  # (GITHUB_ACTIONS=true or CI=true) it must FAIL, so the gate cannot pass
  # vacuously where it is meant to run; outside CI it may record "unrun" and
  # pass. The function is called here with CI set and unset, no pty needed;
  # the gate's unavailable branch must use it (marker #PTYVERDICT).
  local o1 o2 o3 o4 r1 r2 r3 r4 fn
  fn=$(sed -n '/^_pty_unavailable_verdict() {/,/^}/p' "$HERE/test-fixes.sh")
  check "pty verdict: _pty_unavailable_verdict is defined in test-fixes.sh" '[ -n "$fn" ]' ""
  o1=$(env -u CI GITHUB_ACTIONS=true bash -c "$fn"$'\n'"_pty_unavailable_verdict" 2>&1); r1=$?
  o2=$(env -u GITHUB_ACTIONS CI=true bash -c "$fn"$'\n'"_pty_unavailable_verdict" 2>&1); r2=$?
  o3=$(env -u GITHUB_ACTIONS -u CI bash -c "$fn"$'\n'"_pty_unavailable_verdict" 2>&1); r3=$?
  o4=$(env CI=false GITHUB_ACTIONS=false bash -c "$fn"$'\n'"_pty_unavailable_verdict" 2>&1); r4=$?
  echo "     verdict: gha=$r1 ci=$r2 none=$r3 false=$r4 [$o1|$o2|$o3]"
  check "pty verdict: GITHUB_ACTIONS=true and no pty fails (status 1)" '[ "$r1" = 1 ]' ""
  check "pty verdict: CI=true and no pty fails (status 1)" '[ "$r2" = 1 ]' ""
  check "pty verdict: outside CI records unrun and passes" '[ "$r3" = 0 ] && printf "%s" "$o3" | grep -qi unrun' ""
  check "pty verdict: CI=false and GITHUB_ACTIONS=false are not CI" '[ "$r4" = 0 ]' ""
  check "pty verdict: failure message names the missing pty and CI" '[ "$r1" = 1 ] && printf "%s" "$o1" | grep -qi "no pty" && printf "%s" "$o1" | grep -q "CI"' ""
  check "pty verdict: the gate unavailable branch calls the verdict" 'grep -Eq "_pty_unavailable_verdict.* #PTYVERDICT$" "$HERE/test-fixes.sh"' ""
  return 0
}

t_startup_sig_r1_grp_term() { # grp TERM at the parked watch parent: rc/.exit/.stop agree 143 killed TERM, old record gone, lock pid is the run pid
  _startup_sig_row TERM
  check "startup r1: rc 143" '[ "$_ss_rc" = 143 ]' "$C/out"
  check "startup r1: .exit 143 equals .stop exit" '[ "$_ss_exit" = 143 ] && [ "$_ss_exit" = "$(field $C/out exit)" ]' "$C/out"
  check "startup r1: killed TERM with the lock pid" '[ "$_ss_reason" = killed ] && [ "$_ss_signal" = TERM ] && [ -n "$_ss_pid" ] && [ "$_ss_pid" != 424242 ]' "$C/out"
  check "startup r1: seeded .exit 7 and OLDREPORT gone" '[ "$_ss_exit" != 7 ] && [ "$_ss_old" = 0 ]' "$C/out"
  check "startup r1: no lock left" '[ "$_ss_lock" = gone ]' "$C/out"
}
t_startup_sig_r2_grp_int() { # grp INT at the parked watch parent: same agreement at 130
  _startup_sig_row INT
  check "startup r2: rc 130" '[ "$_ss_rc" = 130 ]' "$C/out"
  check "startup r2: .exit 130 equals .stop exit" '[ "$_ss_exit" = 130 ] && [ "$_ss_exit" = "$(field $C/out exit)" ]' "$C/out"
  check "startup r2: killed INT, old record gone, no lock" '[ "$_ss_reason" = killed ] && [ "$_ss_signal" = INT ] && [ "$_ss_old" = 0 ] && [ "$_ss_lock" = gone ]' "$C/out"
}
t_startup_sig_r3_watch_parent_fails() { # watch parent exits 1: run ends 125 launch-failed, old record gone (no retry)
  _startup_sig_row WATCHFAIL
  check "startup r3: rc 125" '[ "$_ss_rc" = 125 ]' "$C/out"
  check "startup r3: .exit 125 equals .stop exit" '[ "$_ss_exit" = 125 ] && [ "$_ss_exit" = "$(field $C/out exit)" ]' "$C/out"
  check "startup r3: launch-failed, old record gone, no lock" '[ "$_ss_reason" = launch-failed ] && [ "$_ss_exit" != 7 ] && [ "$_ss_old" = 0 ] && [ "$_ss_lock" = gone ]' "$C/out"
  check "startup r3: .stop names this run, not pid 424242" '[ -n "$_ss_pid" ] && [ "$_ss_pid" != 424242 ]' "$C/out"
}
t_startup_sig_r4_pass2_lock_read() { # pass-2 lock pid read: TERM there ends 143 with agreeing records (on the fixed code the read is a builtin, so the cat park never hits and the untouched run must finish agreeing)
  _startup_sig_row CATPARK
  check "startup r4: .exit equals rc and .stop exit (records agree)" '[ -n "$_ss_exit" ] && [ "$_ss_exit" = "$_ss_rc" ] && [ "$_ss_exit" = "$(field $C/out exit)" ]' "$C/out"
  check "startup r4: seeded .exit 7 gone and no lock left" '[ "$_ss_exit" != 7 ] && [ "$_ss_lock" = gone ]' "$C/out"
  check "startup r4: no OLDREPORT left" '[ "$_ss_old" = 0 ]' "$C/out"
  case "$_ss_rc" in
    143) check "startup r4: interrupted read ends 143 killed TERM" '[ "$_ss_reason" = killed ] && [ "$_ss_signal" = TERM ]' "$C/out";;
    0) check "startup r4: untouched run finishes 0 finished" '[ "$_ss_reason" = finished ]' "$C/out";;
    *) check "startup r4: rc is 143 (interrupted) or 0 (untouched)" 'false' "$C/out";;
  esac
}
t_startup_sig_r5_no_fork_band() { # static: no command substitution on executed lines from the trap install to the watch call; the trap is installed before arg parsing and the env parses
  local band="$C/band.out"
  python3 -I -B - "$HERE/pirun.sh" > "$band" 2>&1 <<'PYEOF'
import re, sys
lines = open(sys.argv[1]).read().splitlines()
def find(pred):
    for i, l in enumerate(lines):
        if pred(l): return i
    return -1
trap_i = find(lambda l: "for _s in $SIGTAB_TERM; do trap" in l and "-n" in l)
watch_i = find(lambda l: 'watch "$OUT"' in l)
parse_i = find(lambda l: l.startswith("while [ $# -gt 0 ]"))
env_i = find(lambda l: "env_num PIREPORTTO" in l)
print("trap=%d watch=%d parse=%d env=%d" % (trap_i + 1, watch_i + 1, parse_i + 1, env_i + 1))
bad = []
i = trap_i + 1; inpy = False; infn = False
while 0 <= i < watch_i:
    l = lines[i]
    if l == "PY='": inpy = True; i += 1; continue
    if inpy:
        if l == "'": inpy = False
        i += 1; continue
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\(\) \{", l):
        if not l.rstrip().endswith("}"): infn = True
        i += 1; continue
    if infn:
        if l == "}": infn = False
        i += 1; continue
    if re.search(r"\$\([^()]", l) and "date -u +%Y-%m-%dT%H:%M:%SZ" not in l: bad.append("%d:%s" % (i + 1, l.strip()))
    i += 1
for b in bad: print("BAD " + b)
print("order_ok %s" % (trap_i >= 0 and parse_i >= 0 and env_i >= 0 and trap_i < parse_i and trap_i < env_i))
PYEOF
  echo "     startup r5 band: $(cat $band 2>/dev/null | tr '\n' '|')"
  check "startup r5: trap installed before arg parsing and env parses" 'grep -q "^order_ok True$" "$band"' ""
  check "startup r5: no command substitution from trap install to watch call" '! grep -q "^BAD " "$band"' ""
  check "startup r5: lock pid read without cat substitution" '! sed -n "/for _s in .SIGTAB_TERM; do trap/,/watch \"\$OUT\"/p" "$HERE/pirun.sh" | grep -q "cat \"\$OUT.lock/pid\""' ""
}
t_startup_started_utc() { # behaviour: .stop "started" is the real UTC start time (not a self-consistent but wrong calendar)
  local rc t0 t1 started
  t0=$(python3 -I -B -c 'import time; print(int(time.time()))')
  runp --out "$C/out" --prompt finish >"$C/run.log" 2>&1; rc=$?
  t1=$(python3 -I -B -c 'import time; print(int(time.time()))')
  started=$(field "$C/out" started)
  check "started utc: run finished 0" '[ $rc = 0 ]' "$C/out"
  check "started utc: .stop started is a UTC stamp" 'printf "%s" "$started" | grep -qE "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"' "$C/out"
  python3 -I -B - "$started" "$t0" "$t1" > "$C/started.out" 2>&1 <<'PYEOF'
import sys, datetime
s, t0, t1 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
try:
    e = int(datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp())
except ValueError as x:
    print("PARSE %s" % x); sys.exit(1)
print("started=%s epoch=%d before=%d after=%d delta_before=%d" % (s, e, t0, t1, e - t0))
sys.exit(0 if t0 <= e <= t1 else 1)
PYEOF
  rc=$?
  echo "     started utc: $(cat "$C/started.out" 2>/dev/null | tr '\n' '|')"
  check "started utc: .stop started lies between the clock before and after the run" '[ $rc = 0 ]' "$C/out"
}
t_doc_startup_sig_fence() { # docs: watcher-parent immunity, parent failure 125, the .exit commit fence, the pre-first-line residual; the false always-covered comment is gone
  local hdr rtext
  hdr=$(sed -n '1,120p' "$HERE/pirun.sh" | sed 's/^# //' | tr '\n' ' ')
  rtext=$(cat "$HERE/README.md")
  check "doc startup fence: header watcher parent runs in own process group until cleared and forked" 'printf "%s" "$hdr" | grep -qiE "watcher parent[^.]*own process group[^.]*cleared and forked|runs in its own process group until it has cleared and forked"' ""
  check "doc startup fence: header watcher parent failure ends 125 launch-failed" 'printf "%s" "$hdr" | grep -qiE "if it fails[^.]*125 launch-failed|watch[^.]*fails[^.]*125|parent fails[^.]*launch-failed"' ""
  check "doc startup fence: header .exit commit fence" 'printf "%s" "$hdr" | grep -qiE "\.exit counts[^.]*only when[^.]*ended|counts as this run.s commit only when"' ""
  check "doc startup fence: header .stop ended record with the same exit" 'printf "%s" "$hdr" | grep -qiE "ended record with the same exit|same exit[^.]*\.stop|\.stop[^.]*same exit"' ""
  check "doc startup fence: header residual before pirun first line" 'printf "%s" "$hdr" | grep -qiE "before pirun.s first line|before the startup trap|before the trap is installed"' ""
  check "doc startup fence: README watcher parent runs in own process group until cleared and forked" 'printf "%s" "$rtext" | grep -qiE "watcher parent[^.]*own process group[^.]*cleared and forked|runs in its own process group until it has cleared and forked"' ""
  check "doc startup fence: README watcher parent failure ends 125 launch-failed" 'printf "%s" "$rtext" | grep -qiE "if it fails[^.]*125 launch-failed|watch[^.]*fails[^.]*125|parent fails[^.]*launch-failed"' ""
  check "doc startup fence: README .exit commit fence" 'printf "%s" "$rtext" | grep -qiE "\.exit counts[^.]*only when[^.]*ended|counts as this run.s commit only when"' ""
  check "doc startup fence: README .stop ended record with the same exit" 'printf "%s" "$rtext" | grep -qiE "ended record with the same exit|same exit[^.]*\.stop|\.stop[^.]*same exit"' ""
  check "doc startup fence: README residual before pirun first line" 'printf "%s" "$rtext" | grep -qiE "before pirun.s first line|before the startup trap|before the trap is installed"' ""
  check "doc startup fence: false always-covered comment gone" '! grep -q "always covered and never leaves a stale" "$HERE/pirun.sh"' ""
  check "doc startup fence: watch comment states pre-clear SIGKILL residue" 'grep -q "can still leave" "$HERE/pirun.sh"' ""
  return 0
}


main() {
  local filter= list_only= t names="" matched=0 out line cp cf rc
  while [ $# -gt 0 ]; do
    case $1 in
      -k) if [ $# -lt 2 ]; then echo "test-fixes.sh: -k needs a glob" >&2; exit 2; fi; filter=$2; shift 2;;
      -l) list_only=1; shift;;
      *) echo "test-fixes.sh: unknown arg $1" >&2; exit 2;;
    esac
  done
  names=$(declare -F | awk '{print $3}' | grep '^t_' | sort)
  if [ -n "$list_only" ]; then printf '%s\n' "$names"; return 0; fi
  pass=0; fail=0
  for t in $names; do
    if [ -n "$filter" ]; then case $t in $filter) :;; *) continue;; esac; fi
    matched=$((matched+1))
    out=$( ( trap - EXIT; pass=0; fail=0; newcase; "$t"; rc=$?; if [ $rc -ne 0 ]; then fail=$((fail+1)); echo "FAIL $t :: case exited $rc"; fi; printf 'CASE\t%s\t%s\t%s\n' "$t" "$pass" "$fail" ) 2>&1 )
    printf '%s\n' "$out"
    line=$(printf '%s\n' "$out" | grep '^CASE' | tail -1)
    if [ -n "$line" ]; then
      cp=$(printf '%s' "$line" | cut -f3); cf=$(printf '%s' "$line" | cut -f4)
      pass=$((pass+${cp:-0})); fail=$((fail+${cf:-0}))
    else
      fail=$((fail+1)); echo "FAIL $t :: no result (crashed?)"
    fi
  done
  if [ -n "$filter" ] && [ $matched = 0 ]; then echo "FAIL -k $filter matched nothing"; fail=$((fail+1)); fi
  echo "pass=$pass fail=$fail"
  [ $fail = 0 ]
}

pass=0; fail=0
main "$@"
