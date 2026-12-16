#!/bin/bash
# go-r1e.sh: round 1 after the hm cut-off (2026-12-16). Same rung loop as go-r1c.sh, plus a completeness gate
# (test-driver-complete.sh): a rung counts only when its reviewer, and its verifier if it found anything, ended "finished"
# with END-OF-REPORT in the report. An incomplete try (and any earlier try of a rung about to run) is kept aside in cutoff/ and the rung re-runs once; a second
# incomplete try stops the ladder. EVAL="TAG MODEL EFFORT T0" first judges a rung already run (or still running under WAITPID).
W=~/projects/optimax/ladder-pr65; cd $W; log() { echo "$(date -u +%FT%TZ) $*" >> $W/ladder-r1.log; }; . $W/served.sh
D=~/projects/optimax/live-test-076/c4run/ladder6; export FROZEN=$W/r1-frozen GRAPH=$W/r1-graph/graphify-out/graph.json SHA=$(cat $W/r1.sha)
RUNGS=${RUNGS-"hm:claude-haiku-5-5:max om:claude-opus-5-5:medium oh:claude-opus-5-5:high fm:claude-fable-5-2:medium ox:claude-opus-5-5:xhigh fh:claude-fable-5-2:high"}
reason() { python3 -I -c "import json,sys
try: print(json.load(open(sys.argv[1])).get('reason'))
except Exception: print('none')" "$1"; }
whole() { [ "$(reason $W/$1.stop)" = finished ] && grep -q 'END-OF-REPORT' $W/$1.report.md 2>/dev/null; }
complete() { local L=PR65-r1-$1; whole $L || { echo "reviewer $(reason $W/$L.stop)"; return 1; }
  if grep -q '^### F-' $W/$L.report.md; then whole V-$L || { echo "verifier $(reason $W/V-$L.stop)"; return 1; }; fi; return 0; }
aside() { mkdir -p $W/cutoff; for f in PR65-r1-$1 V-PR65-r1-$1; do for x in report.md exit stop model brief.md; do
  [ -f $W/$f.$x ] && mv $W/$f.$x $W/cutoff/$f.$x.$2; [ -f $D/$f.$x ] && mv $D/$f.$x $W/cutoff/$f.$x.$2.lane
  done; done; rm -f $W/PR65-r1-$1.done; }
judge() { TAG=$1; M=$2; E=$3; T0=$4; n=1
  while ! why=$(complete $TAG); do
    log "rung $TAG try $n incomplete: $why"
    [ $n -ge 2 ] && { log "stop: rung $TAG incomplete after $n tries"; exit 1; }
    aside $TAG $n; n=$((n+1)); log "rung $TAG retry $n $M $E"; ./rung.sh 1 $TAG claude $M $E > rung-r1-$TAG.log 2>&1
  done
  log "rung $TAG done: exit $(cat PR65-r1-$TAG.exit 2>/dev/null) $(grep -c '^### F-' PR65-r1-$TAG.report.md 2>/dev/null) findings"
  S=$(served_ok $M $T0); ok=$?; log "served for claude/$M: $S"; [ $ok = 0 ] || { log "stop: claude/$M not proven served by itself"; exit 1; }
  if grep -q '^### F-' PR65-r1-$TAG.report.md 2>/dev/null; then
    ./triage.sh 1 $TAG > triage-r1-$TAG.log 2>&1; log "triage $TAG: $(tail -1 triage-r1-$TAG.log)"
    grep -q missing triage-r1-$TAG.log && { log "stop: untriaged findings"; exit 1; }
  fi; }
[ -n "$WAITPID" ] && while kill -0 "$WAITPID" 2>/dev/null; do sleep 30; done
if [ -n "$EVAL" ]; then read TAG M E T0 <<< "$EVAL"; judge $TAG $M $E $T0; fi
for x in $RUNGS; do
  IFS=: read TAG M E <<< "$x"; T0=$(date -u +%FT%T)
  [ -f $W/PR65-r1-$TAG.stop ] && aside $TAG 0
  log "rung $TAG start $M $E"; ./rung.sh 1 $TAG claude $M $E > rung-r1-$TAG.log 2>&1
  judge $TAG $M $E $T0
done
log "round 1 complete"; touch $W/r1.complete
