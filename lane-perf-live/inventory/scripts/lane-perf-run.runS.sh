#!/bin/bash
# runS.sh <label> <worktree> <timeout-sec>: lane-perf Executor launcher. Claude medium ladder rung 3:
# Sonnet High (claude/claude-sonnet-5-5), plain Pi (no --freehand at or below Sonnet), thinking high. Brief: run/<label>.md. Hands off to pirun.
L=$1; W=$2; TO=$3; R=~/projects/optimax/lane-perf/run; A=$R/agent-claude
echo "model=claude-sonnet-5-5(Sonnet High) effort=high ladder=claude-medium rung=3 $(date -u +%FT%TZ)" > $R/$L.model
sed -e "s#@WT@#$W#g" -e "s#@A@#$A#g" $R/rw.tmpl.sb > $R/$L.sb
while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-12}   # pigate
exec ~/.local/bin/pirun --out $R/$L --timeout $TO --sandbox $R/$L.sb --cwd $W --pi /opt/homebrew/bin/pi \
  --agent-dir $A --model omniroute/claude/claude-sonnet-5-5 --thinking high --report ~/projects/optimax/live-test-076/c4run/ladder/extract.py \
  --retry-on '"finalError":"(503|502|429)' --tries 3 --backoff 120 --prompt "$(cat $R/$L.md)"
