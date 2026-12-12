#!/bin/bash
# test-pirun.sh: checks pirun.sh, the shared Pi launcher, against a fake pi and a private slot dir (never real lanes or slots).
# macOS only (sandbox-exec). Run: tools/pirun/test-pirun.sh
R=$(cd "$(dirname "$0")" && pwd)/pirun.sh; T=$(mktemp -d /private/tmp/pirun-test.XXXX); T=$(cd "$T" && pwd -P)
export PISLOTS=$T/slots PICAP=2 PIWAIT=1 FAKECOUNT=$T/count FAKELOG=$T/argv
mkdir -p $T/wd; printf '(version 1)\n(allow default)\n' > $T/all.sb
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
  down) echo '{"type":"auto_retry_end","success":false,"finalError":"503: overloaded"}'; exit 1;;
esac
F
chmod +x $T/fakepi.sh
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 :: $2"; echo "     exit=$(cat $3.exit 2>/dev/null) stop=$(cat $3.stop 2>/dev/null)"; fi; }
field() { python3 -I -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else v)' $1.stop $2 2>/dev/null; }
# run <name> <timeout> <mode> [more pirun options...]: one pirun call with the usual options
run() { n=$1; to=$2; m=$3; shift 3; rm -f $FAKECOUNT
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model omniroute/codex/m1 --thinking high --report $T/extract.py --prompt "$m" "$@"; }
# start <name> <timeout> <mode> [options...]: the same call in the background; lp is pirun's own pid
start() { n=$1; to=$2; m=$3; shift 3; rm -f $FAKECOUNT
  "$R" --out $T/$n --timeout $to --sandbox $T/all.sb --cwd $T/wd --pi $T/fakepi.sh --agent-dir $T/agent \
       --model omniroute/codex/m1 --thinking high --report $T/extract.py --prompt "$m" "$@" & lp=$!; }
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
pkill -f "$T/fakepi.sh"
echo "pass=$pass fail=$fail"; rm -rf $T; [ $fail = 0 ]
