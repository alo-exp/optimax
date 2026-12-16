#!/bin/bash
# replay084.sh OLD_PIRUN NEW_PIRUN: replays the 2026-12-16 Muse quota outage, 1 real minute = 1 second here.
# Measured from OmniRoute call_logs and the lane .model files:
#   lanes lane-081 and lane-084 start 10:43; OmniRoute answers every Ember call with the ALL_TARGETS_SKIPPED 503 from
#   10:45 to 12:11 (first 200 again at 12:11:23Z); the quota 429 said "resets at 12:50:39Z".
#   Live pirun: --retry-on 503 --tries 4 --backoff 120. Both lanes ended model-error at 11:05; lane-081 was rerun
#   by hand at 12:20 (finished in 2 min).
# Fake pi (exits 0 after its final error, as Pi does): while the outage is on, fail at once with the real 503 (a call made in the outage); otherwise work WORK
# seconds, failing at the moment the outage starts if it starts mid-work. No model or OmniRoute is called.
OLD=$1; NEW=$2; T=$(mktemp -d /private/tmp/replay084.XXXX); T=$(cd "$T" && pwd -P)
TB=${TB:-$(cd "$(dirname "$0")/../pirun-next/testbin" && pwd)}
export PATH=$TB:$PATH PICAP=4 PIWAIT=1 PIHOLDS=$T/holds
printf '(version 1)\n(allow default)\n' > $T/all.sb; printf 'print("r")\n' > $T/x.py
cat > $T/fakepi.sh <<'F'
#!/bin/bash
M='503: {\"message\":\"Service temporarily unavailable: all targets were skipped by pre-dispatch filters\",\"type\":\"service_unavailable\",\"code\":\"ALL_TARGETS_SKIPPED\"}'
E='{"type":"message_end","message":{"role":"assistant","stopReason":"error","errorMessage":"'$M'"}}
{"type":"agent_end"}
{"type":"auto_retry_end","success":false,"finalError":"'$M'"}
{"type":"agent_settled"}'   # the real lane-084 try ends with exactly these event types
on() { n=$(date +%s); [ $n -ge $OUT_START ] && [ $n -lt $OUT_END ]; }
if on; then sleep 0.2; echo "$E"; exit 0; fi
end=$(($(date +%s)+WORK))
while [ $(date +%s) -lt $end ]; do sleep 0.2; if on; then echo "$E"; exit 0; fi; done
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}'
F
chmod +x $T/fakepi.sh
# run <label> <pirun> <extra options...>: two lanes (081, 084) at once, as on the day
run() { lab=$1; pr=$2; shift 2; export PISLOTS=$T/slots-$lab; rm -rf $PIHOLDS
  t0=$(date +%s); export OUT_START=$((t0+2)) OUT_END=$((t0+88)) WORK=${WORK:-9}
  for l in 081 084; do
    "$pr" --out $T/$lab-$l --timeout 400 --sandbox $T/all.sb --cwd $T --pi $T/fakepi.sh --agent-dir $T \
      --model omniroute/ember-1.1-free --thinking max --report $T/x.py --prompt go \
      --retry-on '"finalError":"(503|502|429)' --tries 4 --backoff 2 "$@" > /dev/null 2>&1 &
  done; wait
  for l in 081 084; do python3 -I -c '
import json,sys; d=json.load(open(sys.argv[1]+".stop")); t0=int(sys.argv[2])
import calendar,time; e=calendar.timegm(time.strptime(d["ended"],"%Y-%m-%dT%H:%M:%SZ"))
m=10*60+43+(e-t0); print("%-4s lane-%s  reason=%-18s tries=%s holds=%s held=%s  ended %02d:%02d (replay %ds)"%(sys.argv[3],sys.argv[4],d["reason"],d.get("tries"),d.get("holds","-"),d.get("held_secs","-"),m//60,m%60,e-t0))' $T/$lab-$l $t0 $lab $l
  done; }
run old "$OLD"
run new "$NEW" --hold-on 'ALL_TARGETS_SKIPPED|Subscription quota exhausted' --hold 5 --max-hold 120 --hold-pad 0
echo "replay dir: $T"
