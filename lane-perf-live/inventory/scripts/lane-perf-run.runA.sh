#!/bin/bash
# runA.sh <label> <cwd> <timeout-sec>: lane-perf Advisor launcher. Claude Advisor ladder rung 1:
# Opus High (claude/claude-opus-5-5), Pi --freehand (above Sonnet), thinking high. Read-only advice. Brief: run/<label>.md.
L=$1; W=$2; TO=$3; R=~/projects/optimax/lane-perf/run; A=$R/agent-advisor
echo "model=claude-opus-5-5(Opus High) effort=high ladder=claude-advisor rung=1 $(date -u +%FT%TZ)" > $R/$L.model
sed -e "s#@WT@#$W#g" -e "s#@A@#$A#g" $R/rw.tmpl.sb > $R/$L.sb
while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-4}   # pigate; 0.7.6 first
exec ~/.local/bin/pirun --out $R/$L --timeout $TO --sandbox $R/$L.sb --cwd $W --pi /opt/homebrew/bin/pi \
  --agent-dir $A --model omniroute/claude/claude-opus-5-5 --thinking high --report ~/projects/optimax/live-test-076/c4run/ladder/extract.py \
  --retry-on '"finalError":"(503|502|429)' --tries 3 --backoff 120 --prompt "$(cat $R/$L.md)" -- --freehand
