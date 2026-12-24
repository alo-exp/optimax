#!/bin/bash
# test-pirun.sh: checks pirun.sh, the shared Pi launcher, against a fake pi and a private slot dir (never real lanes or slots).
# macOS, or Linux with the fake sandbox-exec: PATH=$PWD/testbin:$PATH ./test-pirun.sh
R=$(cd "$(dirname "$0")" && pwd)/pirun.sh; TB=/private/tmp; [ -d $TB ] || TB=/tmp; T=$(mktemp -d $TB/pirun-test.XXXX) && T=$(cd "$T" && pwd -P) || { echo "no temp dir"; exit 1; }
unset PIRESUME PISESSROOT PI_FREEHAND QUEUED PIPOOLS PICAP PICPUHI PICPULO PIHOLDDEFAULT PILEAN \
  PIMAXRESUME PIHEAVY PIHEAVYCMDS PIHEAVYPATH PIHEAVYREAL PIHEAVYWAIT PIHEAVY_HELD \
  PIREPORTTO PISLOTGRACE PIPOOLMAX PIPOOLSTEP PIPOOLIDLE PIBIN PIRUN_REEXEC
export PISLOTS=$T/slots PIHARDCAP=2 PIPOOLSTART=8 PISTATE=$T/state PIWAIT=1 FAKECOUNT=$T/count FAKELOG=$T/argv PIHOLDS=$T/holds FAKEOFFSET=3
mkdir -p $T/wd; printf '(version 1)\n(allow default)\n' > $T/all.sb
printf '0 999\n' > $T/loadvals
export PINCPU=10
printf '10\n' > $T/cpu; export PICPUCMD="cat $T/cpu" PICPUSTEP=1 PICPUWIN=2 PISTARTS=50
printf 'import sys\nprint("report of", sum(1 for _ in open(sys.argv[1])), "events")\n' > $T/extract.py
cat > $T/fakepi.sh <<'F'
#!/bin/bash
# fakepi.sh <pi args...> <mode>: the prompt (stdin when non-empty, else the last
# argument) picks the behaviour; its last whitespace-separated word is the mode.
_fake_stdin_file="$FAKELOG.stdin.$$"
cat > "$_fake_stdin_file"
_fake_from_stdin=0
if [ -s "$_fake_stdin_file" ]; then _fake_from_stdin=1; p=$(cat "$_fake_stdin_file"; printf x); p=${p%x}; p=${p%$'\n'}; else p=; for a; do p=$a; done; fi
cat "$_fake_stdin_file" >> "$FAKELOG.stdin.all"; echo --end-- >> "$FAKELOG.stdin.all"; mv -f "$_fake_stdin_file" "$FAKELOG.stdin"
printf '%s\n' "$@" > "$FAKELOG.args.$$"; mv -f "$FAKELOG.args.$$" "$FAKELOG.args"
printf '%s\n' "$@" >> "$FAKELOG.args.all"; echo --end-- >> "$FAKELOG.args.all"
printf '%s\n' "$*" > $FAKELOG; printf '%s\n' "$*" >> $FAKELOG.all; printf "%s\n" "$PATH" > $FAKELOG.path; pwd > $FAKELOG.cwd; env | grep '^PI_FREEHAND=' > $FAKELOG.env
la=; for a; do la=$a; done
if [ "$_fake_from_stdin" = 0 ]; then
  case $la in
    @*) echo "file not found: $la" >&2; exit 1;;
    -*) echo "Unknown option: $la" >&2; exit 1;;
  esac
fi
n=$(($(cat $FAKECOUNT 2>/dev/null || echo 0)+1)); echo $n > $FAKECOUNT
case "$p" in "You were interrupted"*) m=$(cat $FAKECOUNT.mode 2>/dev/null);; *) m=${p##*[[:space:]]}; echo "$m" > $FAKECOUNT.mode;; esac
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
  resumeflaky) if [ $n = 1 ]; then echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  rejectresume) case " $* " in *" --continue "*) echo '{"type":"auto_retry_end","success":false,"finalError":"400: invalid_request_error: tool_use ids were found without tool_result blocks"}'; exit 1;; esac
         if [ $n = 1 ]; then echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1; fi
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
  alwaysmid) echo '{"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}}'; echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
  noise) echo '{"type":"auto_retry_start","attempt":1,"errorMessage":"503 ALL_TARGETS_SKIPPED 429 resets at 2099-01-01T00:00:00Z"}'
         echo '{"type":"tool_execution_end","result":{"content":[{"type":"text","text":"grep 503 ALL_TARGETS_SKIPPED finalError 429"}]}}'
         echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}';;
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
sessdir() { printf '%s/pirun-sessions/%s-%s' "$T/agent" "$(basename "$T/$1")" "$(printf '%s' "$T/$1" | cksum | cut -d" " -f1)"; }
gone() { for i in 1 2 3 4 5 6 7 8 9 10; do pgrep -f "$T/fakepi.sh" >/dev/null || return 0; sleep 0.5; done; return 1; }
free() { [ -z "$(ls $PISLOTS 2>/dev/null)" ]; }
rec() { awk -v n="$2" 'BEGIN { r=1 } /^--end--$/ { r++; next } r==n' "$1"; }

# 1 normal finish: the command pirun builds, where it runs, and every output file
run a 30 finish -- --freehand; rc=$?
check "finish: returns 0" '[ $rc = 0 ]' $T/a
check "finish: exit file 0" '[ "$(cat $T/a.exit)" = 0 ]' $T/a
check "finish: pi gets the lean flags, extras, model, thinking and prompt; --freehand is not on argv" \
  '[ "$(cat $FAKELOG)" = "-p --no-skills --offline --no-context-files --mode json --agent-dir $T/agent --session-dir $(sessdir a) --model omniroute/codex/m1 --thinking high" ] && [ "$(cat $FAKELOG.stdin)" = finish ]' $T/a
check "finish: freehand goes to pi as PI_FREEHAND=1" 'grep -q "^PI_FREEHAND=1$" $FAKELOG.env' $T/a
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
check "capacity: the pool hold was written, and the success on try 2 cleared it" 'grep -q "(capacity)" $T/c1.model && [ ! -f $T/holds/cap_m1 ]' $T/c1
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
export PIHARDCAP=1
startm h1 slotfree/m1 30 cap --hold-on 'ALL_TARGETS_SKIPPED' --hold 4 --max-hold 30 --tries 3; lph=$lp
for i in $(seq 1 40); do grep -q "^try 1 ended on" $T/h1.model 2>/dev/null && break; sleep 0.25; done
runm h2 slotfree/m2 30 finish; rc2=$?
hold_end=$(sed -n 's/^try 1 ended on [^;]*; hold until \([^ ]*\) .*/\1/p' $T/h1.model | head -1)
check "slot free while holding: other model finishes during the hold" '[ $rc2 = 0 ] && [ "$(field $T/h2 reason)" = finished ] && [ -n "$hold_end" ] && [ "$(epoch_of $(slot_time $T/h2 1))" -lt "$(epoch_of $hold_end)" ]' $T/h2
wait $lph; rch=$?
check "slot free while holding: the holder then finishes on try 2" '[ $rch = 0 ] && [ "$(field $T/h1 tries)" = 2 ] && [ "$(field $T/h1 holds)" = 1 ]' $T/h1
export PIHARDCAP=2
# 19 SIGTERM while holding ends at once: exit 143, reason killed
set -m
startm t1 sigtermhold/m1 60 cap --hold-on 'ALL_TARGETS_SKIPPED' --hold 30 --max-hold 60 --tries 3
for i in $(seq 1 40); do grep -q "^try 1 ended on" $T/t1.model 2>/dev/null && break; sleep 0.25; done
t0=$(date +%s); kill -TERM $lp; wait $lp
check "hold SIGTERM: quick exit 143, reason killed" '[ $(($(date +%s)-t0)) -le 5 ] && [ "$(cat $T/t1.exit)" = 143 ] && [ "$(field $T/t1 reason)" = killed ] && [ "$(field $T/t1 signal)" = TERM ]' $T/t1
check "hold SIGTERM: holds counted and held time recorded" '[ "$(field $T/t1 holds)" = 1 ] && [ -n "$(field $T/t1 held_secs)" ]' $T/t1
set +m
# 20 live admission (owner rule 2026-12-16): no core-count cap. PICAP is ignored; a run starts when its model pool has
# room (per-pool AIMD-t) and the CPU gate is open (3-min average busy % below PICPUHI, reopening below PICPULO).
unset PIHARDCAP
waitslot() { for i in $(seq 1 ${2:-40}); do grep -q '^slot ' $T/$1.model 2>/dev/null && return 0; sleep 0.25; done; return 1; }
# 20a PICAP is ignored and says so
export PICAP=1 PIPOOLSTART=8
startm ig1 ignore/m1 30 slow; lpi1=$lp; waitslot ig1
startm ig2 ignore/m1 30 finish; lpi2=$lp; waitslot ig2 20 && took=yes || took=no
kill -TERM $lpi1 2>/dev/null; wait $lpi1 $lpi2 2>/dev/null
check "picap: PICAP=1 does not cap: a second same-pool run starts at once" '[ $took = yes ]' $T/ig2
check "picap: .model says PICAP is ignored" 'grep -q "PICAP=1 ignored" $T/ig2.model' $T/ig2
unset PICAP
# 20b per-pool limit: PIPOOLSTART=1, a second run of the same pool waits, another pool does not
export PIPOOLSTART=1 PIPOOLSTEP=300
startm pl1 omniroute/poolA 30 slow; lpa=$lp; waitslot pl1
startm pl2 omniroute/poolA 30 finish; lpb=$lp; sleep 2; grep -q '^slot ' $T/pl2.model 2>/dev/null && w=no || w=yes
runm pl3 omniroute/poolB 30 finish; rcb=$?
check "pool limit: same pool waits at cap 1" '[ $w = yes ] && grep -q "^pool wait poolA cap=1" $T/pl2.model' $T/pl2
check "pool limit: another pool runs at once" '[ $rcb = 0 ] && ! grep -q "^pool wait" $T/pl3.model' $T/pl3
kill -TERM $lpa; wait $lpa 2>/dev/null; wait $lpb; rcw=$?
check "pool limit: the waiter runs once the slot frees" '[ $rcw = 0 ] && [ "$(field $T/pl2 reason)" = finished ]' $T/pl2
# 20c AIMD-t growth: with PIPOOLSTEP=2 a busy, error-free pool grows from 1 to 2
export PIPOOLSTART=1 PIPOOLSTEP=2
startm gr1 omniroute/poolC 30 slow; lpc=$lp; waitslot gr1
startm gr2 omniroute/poolC 30 finish; lpd=$lp; waitslot gr2 40 && grew=yes || grew=no
kill -TERM $lpc 2>/dev/null; wait $lpc $lpd 2>/dev/null
check "aimd: busy pool grows by one after PIPOOLSTEP" '[ $grew = yes ] && [ "$(cut -d" " -f1 $PISTATE/pools/poolC)" -ge 2 ]' $T/gr2
# 20d AIMD-t: no growth while idle, reset after an hour idle, halve on a retry-class error, max PIPOOLMAX
mkdir -p $PISTATE/pools; now_e=$(date +%s)
echo "3 $((now_e-1000)) 0 $((now_e-10))" > $PISTATE/pools/poolD
runm id1 omniroute/poolD 30 finish
check "aimd: an idle pool does not grow" '[ "$(cut -d" " -f1 $PISTATE/pools/poolD)" = 3 ]' $T/id1
echo "9 $((now_e-1000)) 0 $((now_e-4000))" > $PISTATE/pools/poolE; export PIPOOLSTART=3
runm id2 omniroute/poolE 30 finish
check "aimd: a pool idle over an hour resets to PIPOOLSTART" '[ "$(cut -d" " -f1 $PISTATE/pools/poolE)" = 3 ]' $T/id2
echo "4 $now_e 0 $now_e" > $PISTATE/pools/poolF
runm hv1 omniroute/poolF 30 flaky --retry-on '"finalError":"503' --tries 3 --backoff 1
check "aimd: a retry-class error halves the pool cap" '[ "$(cut -d" " -f1 $PISTATE/pools/poolF)" = 2 ]' $T/hv1
echo "12 $((now_e-1000)) 0 $now_e" > $PISTATE/pools/poolG; export PIPOOLSTEP=1 PIPOOLMAX=12
startm mx1 omniroute/poolG 30 slow; lpm=$lp; waitslot mx1; sleep 2; runm mx2 omniroute/poolG 30 finish
kill -TERM $lpm 2>/dev/null; wait $lpm 2>/dev/null
check "aimd: cap never passes PIPOOLMAX" '[ "$(cut -d" " -f1 $PISTATE/pools/poolG)" = 12 ]' $T/mx2
export PIPOOLSTART=8 PIPOOLSTEP=300
# 20e pools: ember aliases share one pool, holds are keyed by pool
mkdir -p $T/holds; echo $(($(date +%s)+3)) > $T/holds/ember
runm em1 omniroute/muse-code/muse-ember-1.1 30 finish --max-hold 30
check "pool keys: muse-ember waits on the ember pool hold" 'grep -q "^pool hold until " $T/em1.model && [ "$(field $T/em1 reason)" = finished ]' $T/em1
rm -f $T/holds/ember
# 20f a success clears the pool hold
echo $(($(date +%s)+100)) > $T/holds/clr_m1
runm cl1 clr/m1 30 finish --hold-on 'ALL_TARGETS_SKIPPED' --max-hold 200 --hold 1 &
lpcl=$!; sleep 1; echo $(($(date +%s)+1)) > $T/holds/clr_m1; wait $lpcl
check "pool clear: a finished run removes its pool hold" '[ "$(field $T/cl1 reason)" = finished ] && [ ! -f $T/holds/clr_m1 ]' $T/cl1
# 20g CPU gate: closed at >= PICPUHI (80) average, stays closed in the band, reopens below PICPULO (70)
echo 95 > $T/cpu; rm -f $PISTATE/cpu.samples $PISTATE/cpu.gate
startm cg1 cpu/m1 30 finish; lpg=$lp; sleep 2.5; grep -q '^slot ' $T/cg1.model 2>/dev/null && s1=yes || s1=no
echo 75 > $T/cpu; sleep 3; grep -q '^slot ' $T/cg1.model 2>/dev/null && s2=yes || s2=no
echo 50 > $T/cpu; wait $lpg; rcg=$?
check "cpu gate: holds at 95% busy, logs cpu hold" '[ $s1 = no ] && grep -q "^cpu hold busy=" $T/cg1.model' $T/cg1
check "cpu gate: stays closed at 75% (hysteresis)" '[ $s2 = no ]' $T/cg1
check "cpu gate: reopens below 70% and the run finishes, one try" '[ $rcg = 0 ] && [ "$(field $T/cg1 tries)" = 1 ]' $T/cg1
echo 10 > $T/cpu
check "cpu gate: closed state survives in PISTATE/cpu.gate" '[ "$(cat $PISTATE/cpu.gate)" = open ]' $T/cg1
# 20h start rate: at most PISTARTS new runs per PICPUSTEP seconds
export PISTARTS=1 PICPUSTEP=2
for x in 1 2 3; do startm sr$x rate/m$x 30 finish; eval lpr$x=\$lp; done; wait $lpr1 $lpr2 $lpr3
st=$(for x in 1 2 3; do epoch_of $(slot_time $T/sr$x 1); done | sort -n | awk 'NR==1{a=$1} END{print $1-a}')
check "start rate: three starts spread over at least 3 s at 1 per 2 s" '[ -n "$st" ] && [ "$st" -ge 3 ]' $T/sr3
export PISTARTS=50 PICPUSTEP=1
# 20i a hold or retry pattern in tool output or a retry that later succeeded is not a failed try (A1)
runm a1 a1/m1 30 noise --hold-on 'ALL_TARGETS_SKIPPED|429' --retry-on '503' --tries 3 --backoff 1; rc=$?
check "A1: a finished run whose events mention the patterns is not held or retried" '[ $rc = 0 ] && [ "$(field $T/a1 tries)" = 1 ] && [ "$(field $T/a1 holds)" = 0 ] && [ ! -f $T/a1.try1.events.jsonl ]' $T/a1
# 20j default hold patterns when --hold-on is not given: capacity 503 and 429 with a reset time are holds
runm dh1 dflt/m1 30 cap --hold 1 --max-hold 30 --tries 3; rc=$?
check "default hold: 503 all targets skipped is held without --hold-on" '[ $rc = 0 ] && [ "$(field $T/dh1 holds)" = 1 ] && grep -q "(capacity)" $T/dh1.model' $T/dh1
FAKEOFFSET=2; runm dh2 dflt/m2 30 quota --hold-pad 0 --tries 1; rc=$?
check "default hold: 429 with a reset time is held without --hold-on" '[ $rc = 0 ] && [ "$(field $T/dh2 holds)" = 1 ] && grep -q "(quota)" $T/dh2.model' $T/dh2
check "default hold: --max-hold defaults to 7200 s" 'grep -q "MAXHOLD=7200" "$R"' $T/dh2
PIHOLDDEFAULT=0 runm dh3 dflt/m3 30 cap --tries 1; rc=$?
check "default hold: PIHOLDDEFAULT=0 turns the default patterns off" '[ "$(field $T/dh3 holds)" = 0 ] && [ $rc != 0 ]' $T/dh3
# 20k lean flags and freehand by environment
run ln1 30 finish; check "lean: no --freehand, PI_FREEHAND not set" '! grep -q PI_FREEHAND=1 $FAKELOG.env' $T/ln1
PILEAN=0 run ln2 30 finish -- --freehand
check "lean: PILEAN=0 drops the lean flags but freehand still goes by env" '[ "$(cat $FAKELOG)" = "-p --mode json --agent-dir $T/agent --session-dir $(sessdir ln2) --model omniroute/codex/m1 --thinking high" ] && [ "$(cat $FAKELOG.stdin)" = finish ] && grep -q PI_FREEHAND=1 $FAKELOG.env' $T/ln2
run ln3 30 finish -- --no-skills --no-extensions
check "lean: a flag the caller already passes is not repeated, others are kept" '[ "$(cat $FAKELOG)" = "-p --offline --no-context-files --no-skills --no-extensions --mode json --agent-dir $T/agent --session-dir $(sessdir ln3) --model omniroute/codex/m1 --thinking high" ] && [ "$(cat $FAKELOG.stdin)" = finish ]' $T/ln3
# 20l a fresh state dir is left with no temp files
PISTATE=$T/state-fresh runm fs1 fresh/m1 30 finish
check "state: no *.tmp.* files left in a fresh PISTATE" '[ -z "$(find $T/state-fresh -name "*.tmp*" 2>/dev/null)" ]' $T/fs1
check "resume: the session dir is under the agent dir (lane sandboxes can write there)" '[ -d "$(sessdir a)" ]' $T/a
# 20m resume (V6): a try that failed after an assistant turn continues its session; else a fresh rerun
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all; runm rs1 rs/m1 30 resumeflaky --retry-on '503' --tries 3 --backoff 1; rc=$?
check "resume: try 2 continues the same session with the continue prompt" '[ $rc = 0 ] && [ "$(field $T/rs1 tries)" = 2 ] && sed -n 2p $FAKELOG.all | grep -q -- "--session-dir $(sessdir rs1) --continue" && rec $FAKELOG.stdin.all 2 | grep -q "^You were interrupted"' $T/rs1
check "resume: .model says the try resumes" 'grep -q "^try 2 resumes the session" $T/rs1.model' $T/rs1
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all; runm rs2 rs/m2 30 flaky --retry-on '503' --tries 3 --backoff 1; rc=$?
check "resume: a try that failed before any assistant turn reruns the brief fresh" '[ $rc = 0 ] && ! sed -n 2p $FAKELOG.all | grep -q -- "--continue" && [ "$(rec $FAKELOG.stdin.all 2)" = flaky ] && [ -d "$(sessdir rs2).try1" ]' $T/rs2
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all; runm rs3 rs/m3 30 rejectresume --retry-on '503' --tries 3 --backoff 1; rc=$?
check "resume: a rejected resume (4xx) falls back to a fresh rerun, not a used try" '[ $rc = 0 ] && [ "$(field $T/rs3 tries)" = 3 ] && grep -q "resume-rejected" $T/rs3.model && ! sed -n 3p $FAKELOG.all | grep -q -- "--continue"' $T/rs3
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all; runm rs4 rs/m4 30 alwaysmid --retry-on '503' --tries 5 --backoff 1; rc=$?
check "resume: at most PIMAXRESUME (2) resumes, then fresh" '[ "$(grep -c "resumes the session" $T/rs4.model)" = 2 ] && [ "$(grep -c -- "--continue" $FAKELOG.all)" = 2 ]' $T/rs4
mkdir -p $T/gitwd && git -C $T/gitwd init -q && echo a > $T/gitwd/f && git -C $T/gitwd add f && git -C $T/gitwd -c user.email=t@t -c user.name=t commit -qm i
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all $FAKECOUNT
"$R" --out $T/rs5 --timeout 30 --sandbox $T/all.sb --cwd $T/gitwd --pi $T/fakepi.sh --agent-dir $T/agent --model rs/m5 --thinking high --report $T/extract.py --prompt resumeflaky --retry-on 503 --tries 3 --backoff 3 & lp5=$!
for i in $(seq 1 40); do grep -q "retry in" $T/rs5.model 2>/dev/null && break; sleep 0.25; done; echo b >> $T/gitwd/f; wait $lp5; rc=$?
check "resume: a worktree changed between tries means a fresh rerun" '[ $rc = 0 ] && grep -q "worktree changed" $T/rs5.model && ! sed -n 2p $FAKELOG.all | grep -q -- "--continue"' $T/rs5
rm -f $FAKELOG.all $FAKELOG.stdin.all $FAKELOG.args.all; PIRESUME=0 runm rs6 rs/m6 30 resumeflaky --retry-on '503' --tries 3 --backoff 1
check "resume: PIRESUME=0 keeps --no-session" 'grep -q -- "--no-session" $FAKELOG && ! grep -q -- "--continue" $FAKELOG.all' $T/rs6
mkdir $T/rs7.lock; echo 1 > $T/rs7.lock/pid; sleep 2 & lpl=$!; echo $lpl > $T/rs7.lock/pid
runm rs7 rs/m7 30 finish; rc=$?; kill $lpl 2>/dev/null; wait $lpl 2>/dev/null
check "resume: a second pirun on the same --out is refused while the first lives, touching none of its files" '[ $rc = 125 ] && [ ! -f $T/rs7.stop ] && [ ! -f $T/rs7.exit ]' $T/rs7
export PIHARDCAP=2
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
# 23b the shim as a real PATH shim (A19, A20): dispatch on its own name, find the real binary past its dir,
# re-entry guard, bounded wait, an unwritable slot dir runs the command at once, and pirun puts it first on PATH
mkdir -p $T/fakebin; cp $T/fakepython3 $T/fakebin/python3; chmod +x $T/fakebin/python3
check "path shim: shim dir ships python3/pytest/npm/go/cargo links to piheavy.sh" '( for b in python3 pytest npm go cargo; do [ -L "$RDIR/shim/$b" ] && [ "$(basename "$(readlink "$RDIR/shim/$b")")" = piheavy.sh ] || exit 1; done )' $T/probe
export PIHEAVY=1 PIHEAVYDIR=$T/heavy2 FAKEPYLOG=$T/heavy2.log FAKEPYSLEEP=1; : > $FAKEPYLOG
PATH="$RDIR/shim:$T/fakebin:$PATH" timeout 20 python3 -m unittest test_y >/dev/null 2>&1; _rcp=$?
check "path shim: python3 through the shim runs the real python3 on PATH (no recursion)" '[ $_rcp = 0 ] && grep -q "^start" $FAKEPYLOG' $T/probe
mkdir -p $PIHEAVYDIR/h1; sleep 30 & _holder=$!; echo $_holder > $PIHEAVYDIR/h1/pid
PIHEAVY_HELD=1 PATH="$RDIR/shim:$T/fakebin:$PATH" timeout 20 python3 -m unittest test_n >/dev/null 2>&1; _rcn=$?
check "path shim: a nested heavy command (PIHEAVY_HELD=1) runs inside its parent's slot" '[ $_rcn = 0 ]' $T/probe
t0=$(date +%s); PIHEAVYWAIT=2 PATH="$RDIR/shim:$T/fakebin:$PATH" timeout 20 python3 -m unittest test_w >$T/heavy2.wait 2>&1; _rcw=$?
check "path shim: the wait is bounded: exit 75 and says to push for CI" '[ $_rcw = 75 ] && grep -q "push the branch for CI" $T/heavy2.wait && [ $(($(date +%s)-t0)) -le 8 ]' $T/probe
kill $_holder 2>/dev/null; wait $_holder 2>/dev/null
touch $T/notadir; PIHEAVYDIR=$T/notadir/x PATH="$RDIR/shim:$T/fakebin:$PATH" timeout 20 python3 -m unittest test_u >/dev/null 2>&1; _rcu=$?
check "path shim: an unwritable slot dir runs the command at once" '[ $_rcu = 0 ]' $T/probe
unset PIHEAVY PIHEAVYDIR; export FAKEPYSLEEP=2
run sp1 30 finish; check "path shim: pirun puts its shim dir first on the lane PATH" '[ "$(cat $FAKELOG.path | cut -d: -f1)" = "$RDIR/shim" ]' $T/sp1
PIHEAVYPATH=0 run sp2 30 finish; check "path shim: PIHEAVYPATH=0 leaves PATH alone" '[ "$(cat $FAKELOG.path | cut -d: -f1)" != "$RDIR/shim" ]' $T/sp2
# 24 usage comment documents the live admission variables and the shim
check "usage: documents PIPOOLSTART PIPOOLMAX PIPOOLSTEP PICPUHI PICPULO PICPUCMD PISTARTS PIHARDCAP PILEAN PIHOLDDEFAULT piheavy.sh" '( for v in PIPOOLSTART PIPOOLMAX PIPOOLSTEP PICPUHI PICPULO PICPUCMD PISTARTS PIHARDCAP PILEAN PIHOLDDEFAULT piheavy.sh; do grep -q $v "$R" || exit 1; done )' $T/probe
pkill -f "$T/fakepi.sh"
echo "pass=$pass fail=$fail"; rm -rf $T; [ $fail = 0 ]
