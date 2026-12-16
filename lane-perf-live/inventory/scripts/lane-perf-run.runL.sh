#!/bin/bash
# runL.sh <label> <worktree> <timeout-sec>: lane-perf Executor launcher. Claude medium ladder rung 1:
# Ember 1.1 Max via the ember-1.1-free combo, Pi --freehand, thinking max. Brief: run/<label>.md. Hands off to pirun.
L=$1; W=$2; TO=$3; R=~/projects/optimax/lane-perf/run; A=$R/agent
echo "model=ember-1.1-free(Ember 1.1 Max) effort=max ladder=claude-medium rung=1 $(date -u +%FT%TZ)" > $R/$L.model
sed -e "s#@WT@#$W#g" -e "s#@A@#$A#g" $R/rw.tmpl.sb > $R/$L.sb
while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-12}   # pigate
exec ~/.local/bin/pirun --out $R/$L --timeout $TO --sandbox $R/$L.sb --cwd $W --pi /opt/homebrew/bin/pi \
  --agent-dir $A --model omniroute/ember-1.1-free --thinking max --report ~/projects/optimax/live-test-076/c4run/ladder/extract.py \
  --retry-on '"finalError":"(503|502|429)' --tries 3 --backoff 120 --prompt "$(cat $R/$L.md)" -- --freehand
