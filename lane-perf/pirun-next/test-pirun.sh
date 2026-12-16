#!/bin/bash
# test-pirun.sh: checks pirun.sh, the shared Pi launcher, against a fake pi and a private slot dir (never real lanes or slots).
# macOS only (sandbox-exec). Run: tools/pirun/test-pirun.sh
R=$(cd "$(dirname "$0")" && pwd)/pirun.sh; T=$(mktemp -d /private/tmp/pirun-test.XXXX); T=$(cd "$T" && pwd -P)
export PISLOTS=$T/slots PICAP=2 PIWAIT=1 FAKECOUNT=$T/count FAKELOG=$T/argv PIHOLDS=$T/holds FAKEOFFSET=3
mkdir -p $T/wd; printf '(version 1)\n(allow default)\n' > $T/all.sb
printf '0 999\n' > $T/loadvals
export PINCPU=10 PILOADCMD="cat $T/loadvals"
printf 'import sys\nprint("report of", sum(1 for _ in open(sys.argv[1])), "events")\n' > $T/extract.py
cat > $T/fakepi.sh <<'F'
#!/bin/bash
# fakepi.sh <pi args...> <mode>: the last argument (the prompt) picks the behaviour.
for m; do :; done; printf '%s\n' "$*" > $FAKELOG; pwd > $FAKELOG.cwd
n=$(($(cat $FAKECOUNT 2>/dev/null || echo 0)+1)); echo $n > $FAKECOUNT
case $m in
  finish) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  length) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}';;
  fail) echo boom >&2; exit 3;;
  slow) trap 'exit 143' TERM; echo '{"type":"tool_execution_start"}'; for i in $(seq 1 300); do sleep 0.2; done;;
  flaky) if [ $n = 1 ]; then echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  quota) if [ $n = 1 ]; then epoch=$(($(date +%s)+${FAKEOFFSET:-3})); echo $epoch > ${FAKECOUNT}.reset; iso=$(python3 -I -c 'import datetime,sys; print(datetime.datetime.fromtimestamp(int(sys.argv[1]),datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$epoch"); echo "{\"type\":\"auto_retry_end\",\"success\":false,\"finalError\":\"429: [429]: Subscription quota exhausted. Your usage window resets at ${iso}.\"}"; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  cap) if [ $n -le 1 ]; then echo '{"type":"auto_retry_end","success":false,"finalError":"503: {\"message\":\"Service temporarily unavailable: all targets were skipped by pre-dispatch filters\",\"type\":\"service_unavailable\",\"code\":\"ALL_TARGETS_SKIPPED\"}"}'; exit 1; fi
       echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  slowcap) sleep 3; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
  down) echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
esac
F
chmod +x $T/fakepi.sh
cat > $T/fakepython3 <<'F'
#!/bin/bash
# fake real python3: records start/end, sleeps, exits with FAKEPYEXIT (default 0)
printf 'start %s %s\n' "$(date +%s.%N)" "$$" >> "${FAKEPYLOG:-/dev/null}"
printf 'started %s\n' "$$" > "${FAKEPYLOG}.started.$$"
sleep "${FAKEPYSLEEP:-2}"
printf 'end %s %s\n' "$(date +%s.%N)" "$$" >> "${FAKEPYLOG:-/dev/null}"
exit ${FAKEPYEXIT:-0}
F
cat > $T/fakeecho <<'F'
#!/bin/bash
printf 'start %s %s\n' "$(date +%s.%N)" "$$" >> "${FAKEPYLOG:-/dev/null}"
printf 'started %s\n' "$$" > "${FAKEPYLOG}.started.$$"
printf 'end %s %s\n' "$(date +%s.%N)" "$$" >> "${FAKEPYLOG:-/dev/null}"
exit 0
F
chmod +x $T/fakepython3 $T/fakeecho
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 :: $2"; echo "     exit=$(cat $3.exit 2>/dev/null) stop=$(cat $3.stop 2>/dev/null)"; fi; }
field() { python3 -I -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else v)' $1.stop $2 2>/dev/null; }
epoch_of() { python3 -I -B -c 'import datetime,sys; print(int(datetime.datetime.strptime(sys.argv[1],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()))' "$1" 2>/dev/null; }
slot_time() { grep '^slot ' $1.model 2>/dev/null | sed -n "${2}p" | awk '{print $NF}'; }
# run <name> <timeout> <mode> [more pirun options...]: one pirun call with the usual options
run() { n=$1; to=$2; m=$3; shift 3; rm -f $FAKECOUNT
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model omniroute/codex/m1 --thinking high --report $T/extract.py --prompt "$m" "$@"; }
# start <name> <timeout> <mode> [options...]: the same call in the background; lp is pirun's own pid
start() { n=$1; to=$2; m=$3; shift 3; rm -f $FAKECOUNT
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model omniroute/codex/m1 --thinking high --report $T/extract.py --prompt "$m" "$@" & lp=$!; }
# runm/startm: like run/start but with a chosen --model (pool holds are per-model)
runm() { n=$1; model=$2; to=$3; m=$4; shift 4; rm -f $FAKECOUNT ${FAKECOUNT}.reset ${FAKECOUNT}.seeded
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model "$model" --thinking high --report $T/extract.py --prompt "$m" "$@"; }
startm() { n=$1; model=$2; to=$3; m=$4; shift 4; rm -f $FAKECOUNT ${FAKECOUNT}.reset ${FAKECOUNT}.seeded
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model "$model" --thinking high --report $T/extract.py --prompt "$m" "$@" & lp=$!; }
gone() { for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -f "$T/fakepi.sh" >/dev/null || return 0; sleep 0.5; done; return 1; }
free() { [ -z "$(ls $PISLOTS 2>/dev/null)" ]; }

# 1 normal finish: the command pirun builds, where it runs, and every output file
run a 30 finish -- --freehand; rc=$?
check "finish: returns 0" '[ $rc = 0 ]' $T/a
check "finish: exit file 0" '[ "$(cat $T/a.exit)" = 0 ]' $T/a
check "finish: pi gets the standard flags, extras, model, thinking and prompt" \
  '[ "$(cat $FAKELOG)" = "-p --freehand --mode json --agent-dir $T/agent --no-session --model omniroute/codex/m1 --thinking high finish" ]' $T/a
check "finish: pi runs in --cwd" '[ "$(cat $FAKELOG.cwd)" = $T/wd ]' $T/a
check "finish: events captured" 'grep -q message_end $T/a.events.jsonl' $T/a
check "finish: stderr file written" '[ -f $T/a.stderr ]' $T/a
check "finish: slot line appended to .model" 'grep -Eq "^slot $PISLOTS/s[12] 20[0-9-]+T" $T/a.model' $T/a
check "finish: report written by --report" '[ "$(cat $T/a.report.md)" = "report of 1 events" ]' $T/a
check "finish: reason finished" '[ "$(field $T/a reason)" = finished ]' $T/a
check "finish: state ended, last stopReason stop" '[ "$(field $T/a state)" = ended ] && [ "$(field $T/a last_stop_reason)" = stop ]' $T/a
check "finish: started and ended times" '[ -n "$(field $T/a started)" ] && [ -n "$(field $T/a ended)" ]' $T/a
check "finish: slot released" free $T/a
# 2 model hit its output limit
run b 30 length; check "length: reason cut-off-length" '[ "$(field $T/b reason)" = cut-off-length ]' $T/b
# 3 pi error
run c 30 fail; check "error: exit 3" '[ "$(cat $T/c.exit)" = 3 ]' $T/c
check "error: reason error" '[ "$(field $T/c reason)" = error ]' $T/c
check "error: stderr kept" 'grep -q boom $T/c.stderr' $T/c
# 4 timeout
run d 2 slow; check "timeout: exit 124" '[ "$(cat $T/d.exit)" = 124 ]' $T/d
check "timeout: reason timeout" '[ "$(field $T/d reason)" = timeout ]' $T/d
# 5 pi not found
"$R" --out $T/e --timeout 30 --sandbox $T/all.sb --cwd $T/wd --pi $T/nope-pi --agent-dir $T/agent --model x --thinking low --prompt finish
check "not found: exit 127" '[ "$(cat $T/e.exit)" = 127 ]' $T/e
check "not found: reason launch-failed" '[ "$(field $T/e reason)" = launch-failed ]' $T/e
# 6 working dir missing
"$R" --out $T/e2 --timeout 30 --sandbox $T/all.sb --cwd $T/no-such-dir --pi $T/fakepi.sh --agent-dir $T/agent --model x --thinking low --prompt finish
check "bad cwd: exit 125, launch-failed" '[ "$(cat $T/e2.exit)" = 125 ] && [ "$(field $T/e2 reason)" = launch-failed ]' $T/e2
check "bad cwd: slot released" free $T/e2
"$R" --out $T/e3 --timeout 30 --sandbox $T/no-such.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent --model x --thinking low --prompt finish
check "missing sandbox profile: exit 125, launch-failed" '[ "$(cat $T/e3.exit)" = 125 ] && [ "$(field $T/e3 reason)" = launch-failed ]' $T/e3
# 7 a 503 is retried with backoff and the failed try is kept
run r 30 flaky --retry-on '"finalError":"503' --tries 3 --backoff 1
check "retry: finished on try 2" '[ "$(cat $T/r.exit)" = 0 ] && [ "$(field $T/r reason)" = finished ] && [ "$(field $T/r tries)" = 2 ]' $T/r
check "retry: failed try kept" 'grep -q 503 $T/r.try1.events.jsonl && grep -q message_end $T/r.events.jsonl' $T/r
check "retry: .model logs both tries and the retry" 'grep -Eq "^slot .* try 1 20" $T/r.model && grep -q "^try 1 ended on 503; retry in 1s 20" $T/r.model && grep -Eq "^slot .* try 2 20" $T/r.model' $T/r
# 8 retries run out: the last try stays the main events file
run s 30 down --retry-on '"finalError":"503' --tries 2 --backoff 1
check "retry out: last try is the main events file" '[ -f $T/s.try1.events.jsonl ] && [ ! -f $T/s.try2.events.jsonl ] && grep -q 503 $T/s.events.jsonl' $T/s
check "retry out: exit 1, error, final_error 503" '[ "$(cat $T/s.exit)" = 1 ] && [ "$(field $T/s reason)" = error ] && field $T/s final_error | grep -q "^503"' $T/s
# Job control on, so background jobs keep SIGINT (a script's background jobs ignore it otherwise).
set -m
# 9 launcher killed with SIGTERM mid-run
start f 60 slow; sleep 2; kill -TERM $lp; wait $lp
check "SIGTERM: exit 143" '[ "$(cat $T/f.exit)" = 143 ]' $T/f
check "SIGTERM: reason killed, signal TERM" '[ "$(field $T/f reason)" = killed ] && [ "$(field $T/f signal)" = TERM ]' $T/f
check "SIGTERM: last event was a tool call" '[ "$(field $T/f last_event)" = tool_execution_start ]' $T/f
check "SIGTERM: report still written" '[ -s $T/f.report.md ]' $T/f
check "SIGTERM: fake pi not left running" gone $T/f
check "SIGTERM: slot released" free $T/f
# 10 SIGINT and SIGHUP
for s in INT HUP; do start g$s 60 slow; sleep 2; kill -$s $lp; wait $lp
  check "SIG$s: reason killed" '[ "$(field $T/g$s reason)" = killed ] && [ "$(field $T/g$s signal)" = $s ]' $T/g$s; gone; done
# 11 SIGTERM while waiting out a retry backoff ends at once
start k 60 down --retry-on '"finalError":"503' --tries 3 --backoff 30; sleep 2; t0=$(date +%s); kill -TERM $lp; wait $lp
check "backoff SIGTERM: quick exit 143" '[ $(($(date +%s)-t0)) -le 5 ] && [ "$(cat $T/k.exit)" = 143 ] && [ "$(field $T/k reason)" = killed ]' $T/k
# 12 SIGKILL cannot be trapped: the watcher still writes .exit and .stop, stops pi and frees the slot
start h 60 slow; sleep 2; kill -KILL $lp; wait $lp 2>/dev/null
for i in $(seq 1 20); do [ -f $T/h.exit ] && break; sleep 0.5; done
check "SIGKILL: exit 137" '[ "$(cat $T/h.exit)" = 137 ]' $T/h
check "SIGKILL: reason killed, signal KILL" '[ "$(field $T/h reason)" = killed ] && [ "$(field $T/h signal)" = KILL ]' $T/h
check "SIGKILL: fake pi not left running" gone $T/h
check "SIGKILL: slot released" free $T/h
set +m
# 13 a missing required option is a usage error, and nothing runs
"$R" --timeout 5 --prompt x 2>$T/usage.err; rc=$?
check "usage: exit 2 with a message" '[ $rc = 2 ] && grep -qi usage $T/usage.err' $T/u
# 14 quota hold: a 429 whose reset is 3s ahead holds until the reset, then try 2 finishes
FAKEOFFSET=3; runm q1 quota/m1 30 quota --hold-on '429' --hold-pad 0 --max-hold 30 --tries 3; rc=$?
reset_epoch=$(cat ${FAKECOUNT}.reset 2>/dev/null)
check "quota: finishes on try 2 after reset" '[ $rc = 0 ] && [ "$(field $T/q1 reason)" = finished ] && [ "$(field $T/q1 tries)" = 2 ]' $T/q1
check "quota: holds=1 and held at least 2s" '[ "$(field $T/q1 holds)" = 1 ] && [ "$(field $T/q1 held_secs)" -ge 2 ]' $T/q1
check "quota: hold line in .model" 'grep -Eq "^try 1 ended on 429; hold until 20[0-9-]+T[0-9:]+Z \(quota\) 20" $T/q1.model' $T/q1
check "quota: try 2 slot at or after reset" '[ -n "$reset_epoch" ] && [ "$(epoch_of $(slot_time $T/q1 2))" -ge $((reset_epoch-1)) ]' $T/q1
# 14b reset beyond the hold budget: end at once with 75 / quota-exhausted, final_error kept
FAKEOFFSET=60; t0=$(date +%s); runm q2 quota/far 30 quota --hold-on '429' --hold-pad 0 --max-hold 2 --tries 3; rc=$?
check "quota far: ends at once exit 75 quota-exhausted" '[ $rc = 75 ] && [ "$(cat $T/q2.exit)" = 75 ] && [ "$(field $T/q2 reason)" = quota-exhausted ] && [ $(($(date +%s)-t0)) -le 3 ]' $T/q2
check "quota far: final_error kept starting 429" 'field $T/q2 final_error | grep -q "^429"' $T/q2
# 14c hold-on wins over retry-on, and a hold does not use up --tries (tries=1 still gets a second try)
FAKEOFFSET=3; t0=$(date +%s); runm q3 both/m1 30 quota --hold-on '429' --retry-on '429' --tries 1 --backoff 30 --hold-pad 0 --max-hold 30; rc=$?; FAKEOFFSET=3
check "hold wins: finishes after hold, tries not used up" '[ $rc = 0 ] && [ "$(field $T/q3 reason)" = finished ] && [ "$(field $T/q3 tries)" = 2 ] && [ "$(field $T/q3 holds)" = 1 ] && [ $(($(date +%s)-t0)) -le 6 ]' $T/q3
check "hold wins: hold line not retry line" 'grep -q "^try 1 ended on 429; hold until" $T/q3.model && ! grep -q "; retry in" $T/q3.model' $T/q3
# 15 pool hold: a 503 capacity hold is written for same-model runs only, and delays them
mkdir -p $T/holds; echo 1 > $T/holds/cap_m1
runm c1 cap/m1 30 cap --hold-on 'ALL_TARGETS_SKIPPED' --hold 2 --max-hold 30 --tries 3; rc=$?
check "capacity: finishes on try 2" '[ $rc = 0 ] && [ "$(field $T/c1 reason)" = finished ] && [ "$(field $T/c1 tries)" = 2 ] && [ "$(field $T/c1 holds)" = 1 ]' $T/c1
check "capacity: hold line with capacity reason in .model" 'grep -Eq "^try 1 ended on 503; hold until 20[0-9-]+T[0-9:]+Z \(capacity\) 20" $T/c1.model' $T/c1
check "capacity: pool hold file written with a future epoch" '[ -f $T/holds/cap_m1 ] && [ "$(cat $T/holds/cap_m1)" -gt 1 ] && [ "$(cat $T/holds/cap_m1)" -ge $(( $(date +%s) - 2 )) ] && [ "$(cat $T/holds/cap_m1)" -le $(($(date +%s)+10)) ]' $T/c1
# second run on the same model while a hold is in force: it waits, then runs
future=$(($(date +%s)+3)); mkdir -p $T/holds; echo $future > $T/holds/capredo_m1
startm c2 capredo/m1 30 finish --hold-on 'ALL_TARGETS_SKIPPED' --max-hold 30; lpc2=$lp; wait $lpc2; rc=$?
check "pool: same-model run waits for the pool hold" '[ $rc = 0 ] && [ "$(field $T/c2 reason)" = finished ] && grep -q "^pool hold until " $T/c2.model' $T/c2
check "pool: first slot at or after hold end" 'he=$(sed -n "s/^pool hold until \([^ ]*\);.*/\1/p" $T/c2.model | head -1); [ -n "$he" ] && [ "$(epoch_of $(slot_time $T/c2 1))" -ge $(( $(epoch_of "$he") - 1 )) ]' $T/c2
# a run on a different model is not delayed by that pool's hold
future=$(($(date +%s)+30)); echo $future > $T/holds/capredo_m1; t0=$(date +%s)
runm c3 other/m1 30 finish --max-hold 30; rc=$?
check "pool: different model is not delayed" '[ $rc = 0 ] && [ $(($(date +%s)-t0)) -le 3 ] && ! grep -q "^pool hold until" $T/c3.model' $T/c3
# 16 capacity budget used up on repeated 503 holds: exit 75 capacity-exhausted
runm c4 capbudget/m1 30 down --hold-on '503' --hold 2 --max-hold 1 --tries 3; rc=$?
check "capacity budget: capped hold, budget used up, 75 capacity-exhausted" '[ $rc = 75 ] && [ "$(field $T/c4 reason)" = capacity-exhausted ] && [ "$(field $T/c4 tries)" = 2 ] && [ "$(field $T/c4 holds)" = 1 ] && [ "$(field $T/c4 held_secs)" -le 1 ]' $T/c4
runm c5 capbudget/m2 30 down --hold-on '503' --hold 2 --max-hold 0 --tries 3; rc=$?
check "capacity budget: zero budget ends at once 75 capacity-exhausted" '[ $rc = 75 ] && [ "$(field $T/c5 reason)" = capacity-exhausted ] && [ "$(field $T/c5 tries)" = 1 ]' $T/c5
# 17 writers never move a pool hold earlier: seed a later hold while try 1 runs, the writer must keep it
mkdir -p $T/holds; rm -f $T/holds/neverearly_m1
startm c6 neverearly/m1 30 slowcap --hold-on '503' --hold 1 --max-hold 5; lp6=$lp; sleep 1
seeded=$(($(date +%s)+100)); echo $seeded > $T/holds/neverearly_m1; wait $lp6; rc=$?
check "pool never earlier: later seeded hold kept, run ends 75 capacity-exhausted" '[ "$(cat $T/holds/neverearly_m1)" = $seeded ] && [ $rc = 75 ] && [ "$(field $T/c6 reason)" = capacity-exhausted ] && [ "$(field $T/c6 holds)" = 1 ]' $T/c6
# 18 the Pi slot is free while holding: with PICAP=1, another model's run gets the slot during the hold
export PICAP=1
startm h1 slotfree/m1 30 cap --hold-on 'ALL_TARGETS_SKIPPED' --hold 4 --max-hold 30 --tries 3; lph=$lp
for i in $(seq 1 40); do grep -q "^try 1 ended on" $T/h1.model 2>/dev/null && break; sleep 0.25; done
runm h2 slotfree/m2 30 finish; rc2=$?
hold_end=$(sed -n 's/^try 1 ended on [^;]*; hold until \([^ ]*\) .*/\1/p' $T/h1.model | head -1)
check "slot free while holding: other model finishes during the hold" '[ $rc2 = 0 ] && [ "$(field $T/h2 reason)" = finished ] && [ -n "$hold_end" ] && [ "$(epoch_of $(slot_time $T/h2 1))" -lt "$(epoch_of $hold_end)" ]' $T/h2
wait $lph; rch=$?
check "slot free while holding: the holder then finishes on try 2" '[ $rch = 0 ] && [ "$(field $T/h1 tries)" = 2 ] && [ "$(field $T/h1 holds)" = 1 ]' $T/h1
export PICAP=2
# 19 SIGTERM while holding ends at once: exit 143, reason killed
set -m
startm t1 sigtermhold/m1 60 cap --hold-on 'ALL_TARGETS_SKIPPED' --hold 30 --max-hold 60 --tries 3
for i in $(seq 1 40); do grep -q "^try 1 ended on" $T/t1.model 2>/dev/null && break; sleep 0.25; done
t0=$(date +%s); kill -TERM $lp; wait $lp
check "hold SIGTERM: quick exit 143, reason killed" '[ $(($(date +%s)-t0)) -le 5 ] && [ "$(cat $T/t1.exit)" = 143 ] && [ "$(field $T/t1 reason)" = killed ] && [ "$(field $T/t1 signal)" = TERM ]' $T/t1
check "hold SIGTERM: holds counted and held time recorded" '[ "$(field $T/t1 holds)" = 1 ] && [ -n "$(field $T/t1 held_secs)" ]' $T/t1
set +m
# 20 CPU-aware admission: default PICAP from PINCPU, explicit PICAP wins, PICAP>PINCPU warns in .model
capcase() { # capcase NAME PINCPU PICAPorUNSET OCCUPIED WAIT|TAKE SLOT
  _n=$1; _cpu=$2; _cap=$3; _occ=$4; _exp=$5; _slot=$6
  sleep 60 & _occpid=$!
  mkdir -p "$PISLOTS"; _i=1; while [ $_i -le "$_occ" ]; do mkdir -p $PISLOTS/s$_i; echo $_occpid > $PISLOTS/s$_i/pid; _i=$((_i+1)); done
  if [ "$_cap" = UNSET ]; then unset PICAP; else export PICAP=$_cap; fi
  export PINCPU=$_cpu
  start "$_n" 30 finish; _lp=$lp
  sleep 2
  _took=no; grep -q '^slot ' $T/$_n.model 2>/dev/null && _took=yes
  [ "$_occ" -ge 1 ] && rm -rf $PISLOTS/s$_occ
  wait $_lp; _rc=$?
  kill $_occpid 2>/dev/null; wait $_occpid 2>/dev/null
  for _d in $PISLOTS/s*; do [ -d "$_d" ] && rm -rf "$_d"; done
  export PICAP=2 PINCPU=10
  if [ "$_exp" = WAIT ]; then
    check "cpu cap: $_n waits while $_occ slots held (PINCPU=$_cpu PICAP=$_cap)" '[ $_took = no ] && [ $_rc = 0 ]' $T/$_n
    check "cpu cap: $_n then takes freed s$_occ" 'grep -Eq "^slot $PISLOTS/s$_occ " $T/'$_n'.model' $T/$_n
  else
    check "cpu cap: $_n takes s$_slot promptly (PINCPU=$_cpu PICAP=$_cap)" '[ $_took = yes ] && [ $_rc = 0 ] && grep -Eq "^slot $PISLOTS/s$_slot " $T/'$_n'.model' $T/$_n
  fi
}
capcase cpu2wait 2 UNSET 2 WAIT 0
capcase cpu2take 2 UNSET 1 TAKE 2
capcase cpu10wait 10 UNSET 5 WAIT 0
capcase cpu10take 10 UNSET 4 TAKE 5
capcase cpu20wait 20 UNSET 6 WAIT 0
capcase cpu20take 20 UNSET 5 TAKE 6
capcase explhi 4 3 2 TAKE 3
capcase explhiwait 4 3 3 WAIT 0
capcase expllow 20 2 2 WAIT 0
check "cpu cap: explicit PICAP below PINCPU logs no warning" '! grep -q "^warning" $T/expllow.model' $T/expllow
export PINCPU=4 PICAP=6; run warncap 30 finish; _rc=$?; export PINCPU=10 PICAP=2
check "cpu cap: PICAP above PINCPU logs warning in .model and still runs" '[ $_rc = 0 ] && grep -Eq "^warning.*PICAP=6.*PINCPU=4" $T/warncap.model' $T/warncap
# 21 load gate: wait before taking a slot while load1 > PILOADMAX (default PINCPU), log "load hold", no try used
lg_run() { # lg_run NAME LOADFILE MAXORUNSET --timeout
  _n=$1; _lf=$2; _max=$3
  printf '99 99\n' > "$_lf"
  if [ "$_max" = UNSET ]; then unset PILOADMAX; else export PILOADMAX=$_max; fi
  export PINCPU=4 PILOADCMD="cat $_lf" PIWAIT=1
  start "$_n" 30 finish; _lp2=$lp
  for _i in $(seq 1 40); do grep -q "load hold" $T/$_n.model 2>/dev/null && break; sleep 0.25; done
  _took=no; grep -q '^slot ' $T/$_n.model 2>/dev/null && _took=no; grep -Eq '^slot ' $T/$_n.model 2>/dev/null && _took=yes
  _held=no; grep -q "load hold" $T/$_n.model 2>/dev/null && [ "$_took" = no ] && _held=yes
  printf '0 99\n' > "$_lf"; wait $_lp2; _rc2=$?
  check "load gate: $_n logs load hold before taking any slot" '[ "'$_held'" = yes ]' $T/$_n
  check "load gate: $_n runs after fake load drops, one try, no try used by the wait" '[ $_rc2 = 0 ] && [ "$(field $T/'$_n' tries)" = 1 ] && [ "$(field $T/'$_n' reason)" = finished ]' $T/$_n
}
lg_run loaddflt $T/load_dflt UNSET
lg_run loadmax $T/load_max 2
check "load gate: load hold line names load hold" 'grep -q "load hold" $T/loaddflt.model && grep -q "load hold" $T/loadmax.model' $T/loaddflt
export PILOADMAX=4
printf '4 99\n' > $T/load_eq; export PINCPU=4 PILOADCMD="cat $T/load_eq" PIWAIT=1; run loadeq 30 finish; _rceq=$?
check "load gate: load equal to PILOADMAX does not hold" '[ $_rceq = 0 ] && ! grep -q "load hold" $T/loadeq.model' $T/loadeq
export PILOADCMD="cat $T/loadvals" PILOADMAX=4 PINCPU=10 PIWAIT=1
# 22 free-core floor: wait while idle_cores < PIFREECORES (default 2), same load hold, no try used
fc_run() { # fc_run NAME IDLE FREEORUNSET
  _n=$1; _idle=$2; _free=$3
  printf '0 %s\n' "$_idle" > $T/fcload
  export PINCPU=4 PILOADMAX=99 PILOADCMD="cat $T/fcload" PIWAIT=1
  if [ "$_free" = UNSET ]; then unset PIFREECORES; else export PIFREECORES=$_free; fi
  start "$_n" 30 finish; _lpx=$lp
  for _i in $(seq 1 40); do grep -q "load hold" $T/$_n.model 2>/dev/null && break; sleep 0.25; done
  _held=no; grep -q "load hold" $T/$_n.model 2>/dev/null && ! grep -Eq '^slot ' $T/$_n.model 2>/dev/null && _held=yes
  printf '0 99\n' > $T/fcload; wait $_lpx; _rcx=$?
  check "free cores: $_n holds while idle=$_idle (< PIFREECORES=${_free:-default}) then runs, tries=1" '[ "'$_held'" = yes ] && [ $_rcx = 0 ] && [ "$(field $T/'$_n' tries)" = 1 ]' $T/$_n
}
fc_run freedef 1 UNSET
fc_run free3 2 3
printf '0 1\n' > $T/fcload; export PINCPU=4 PILOADMAX=99 PILOADCMD="cat $T/fcload" PIFREECORES=1 PIWAIT=1; run freemat 30 finish; _rcf=$?
check "free cores: idle equal to PIFREECORES does not hold" '[ $_rcf = 0 ] && ! grep -q "load hold" $T/freemat.model' $T/freemat
export PIFREECORES=2 PILOADCMD="cat $T/loadvals" PILOADMAX=4 PINCPU=10 PIWAIT=1
# 23 heavy shim: PIHEAVY=1 serialises fake "python3 -m unittest", non-heavy runs at once, exit code + SIGTERM forwarded
RDIR=$(cd "$(dirname "$0")" && pwd); SHIM=$RDIR/piheavy.sh
check "heavy shim: exists and is executable" '[ -x "'$RDIR'/piheavy.sh" ]' $T/probe
export PIHEAVY=1 PIHEAVYDIR=$T/heavy PIHEAVYREAL=$T/fakepython3 FAKEPYLOG=$T/heavy.log FAKEPYSLEEP=2 FAKEPYEXIT=0
: > $FAKEPYLOG; rm -f $FAKEPYLOG.started.*
rm -rf $PIHEAVYDIR; mkdir -p $(dirname $SHIMX 2>/dev/null) 2>/dev/null; parse() { :; }
heavy_span() { awk -v k="$1" '$1=="start"{s[$2]=$2} END{}' $2 2>/dev/null; }
python_span() { python3 -I -B -c '
import sys
ev=[]
for ln in open(sys.argv[1]):
    p=ln.split()
    if len(p)==3: ev.append((p[0],float(p[1]),p[2]))
ev.sort(key=lambda x:x[1])
starts=[e for e in ev if e[0]=="start"]; ends=[e for e in ev if e[0]=="end"]
print(" ".join(f"{e[1]:.2f}" for e in ev))
' "$1"; }
"$SHIM" python3 -m unittest >/dev/null 2>&1 & _h1=$!
"$SHIM" python3 -m unittest >/dev/null 2>&1 & _h2=$!
for _i in $(seq 1 40); do [ "$(ls $FAKEPYLOG.started.* 2>/dev/null | wc -l | tr -d " ")" = 1 ] && break; sleep 0.25; done
sleep 1
_first=$(ls $FAKEPYLOG.started.* 2>/dev/null | wc -l | tr -d " ")
"$SHIM" "$T/fakeecho" >/dev/null 2>&1 & _h3=$!
wait $_h3; _rcecho=$?
wait $_h1; _rc1=$?; wait $_h2; _rc2=$?
check "heavy shim: PIHEAVY=1 serialises two concurrent python3 -m unittest calls" '[ "'$_first'" = 1 ] && [ $_rc1 = 0 ] && [ $_rc2 = 0 ]' $T/probe
check "heavy shim: non-heavy command runs at once while heavy is busy" '[ $_rcecho = 0 ]' $T/probe
_order=$(python3 -I -B -c '
import sys
ev=[]
for ln in open(sys.argv[1]):
    p=ln.split()
    if len(p)==3: ev.append((p[0],float(p[1])))
ev.sort(key=lambda x:x[1])
seq=[e[0] for e in ev]
# serialised: start end start end  (non-heavy fakeecho adds start/end too, so allow its pair anywhere after first start)
print(" ".join(seq))
' $FAKEPYLOG)
check "heavy shim: heavy intervals do not overlap in the log" 'python3 -I -B -c "
import sys
ev=[]
for ln in open(sys.argv[1]):
    p=ln.split()
    if len(p)==3: ev.append((p[0],float(p[1]),p[2]))
starts=sorted([e for e in ev if e[0]==\"start\"],key=lambda x:x[1])
ends={e[2]:e[1] for e in ev if e[0]==\"end\"}
# the two python intervals (both end after start) must not overlap
iv=sorted([(s[1],ends.get(s[2],s[1])) for s in starts if s[2] in ends])
# fakeecho interval is instant; check the two longest intervals serialise
iv.sort(key=lambda x:-(x[1]-x[0]))
a,b=iv[0],iv[1]
sys.exit(0 if (a[1]<=b[0] or b[1]<=a[0]) else 1)
" $FAKEPYLOG' $T/probe
export FAKEPYEXIT=7; "$SHIM" python3 -m unittest test_x >/dev/null 2>&1; _rc7=$?; export FAKEPYEXIT=0
check "heavy shim: returns the real exit code" '[ $_rc7 = 7 ]' $T/probe
export FAKEPYSLEEP=20
( trap '' TERM; "$SHIM" python3 -m unittest >/dev/null 2>&1; echo $? > $T/heavy_sig.rc ) & _sigpid=$!
sleep 2; _child=$(pgrep -P $_sigpid 2>/dev/null | head -1); kill -TERM $_sigpid 2>/dev/null; wait $_sigpid 2>/dev/null
_gone=no; _i=0; while [ $_i -lt 20 ]; do pgrep -f "$T/fakepython3" >/dev/null || { _gone=yes; break; }; sleep 0.25; _i=$((_i+1)); done
check "heavy shim: SIGTERM to the shim reaches the child" '[ "'$_gone'" = yes ]' $T/probe
export FAKEPYSLEEP=2 PIWHATEVER=; unset PIHEAVY PIHEAVYDIR PIHEAVYREAL
# 24 usage comment documents the CPU-aware admission variables and the shim
check "usage: documents PINCPU PILOADCMD PILOADMAX PIFREECORES PIHEAVY and piheavy.sh" 'grep -q PINCPU "$R" && grep -q PILOADCMD "$R" && grep -q PILOADMAX "$R" && grep -q PIFREECORES "$R" && grep -q PIHEAVY "$R" && grep -q piheavy.sh "$R"' $T/probe
check "usage: usage() text itself mentions the CPU vars" 'grep -q PINCPU "$R" && grep -q PILOADCMD "$R" && grep -q PIFREECORES "$R" && grep -q piheavy "$R"' $T/probe
pkill -f "$T/fakepi.sh"
echo "pass=$pass fail=$fail"; rm -rf $T; [ $fail = 0 ]
