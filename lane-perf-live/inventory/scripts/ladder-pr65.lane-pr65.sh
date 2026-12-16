#!/bin/bash
# PR 65 copy of ladder6/lane.sh (2026-12-16): same lane, but its sandbox (sb-pr65.tmpl) blocks signals to anything outside the lane.
# lane-pr65.sh <label> <thinking> <timeout> <briefile>: a ladder6 review lane. Writes the lane's .model header, profile and .sb,
# then hands the run to pirun, which retries on OmniRoute overload errors (LRETRY tries, LBACKOFF s doubling).
# Needs MODEL and FROZEN; VMODEL/VEFFORT for V- lanes; PIFLAGS are extra pi flags.
# LANEKIND=default: freehand, omniroute/${ROUTE:-codex}/$MODEL (or MSPEC), prof-gpt-base profile, retries on 503.
# LANEKIND=claude (lanec.sh, owner rule 2026-12-12 11:24Z): omniroute/claude/$MODEL with the pe-Claude profile;
#   Haiku/Sonnet run non-freehand (--no-extensions), Opus/Fable freehand; retries on 503, 429 and 529.
L=$1; E=$2; TO=$3; BR=$4; C4=~/projects/optimax/live-test-076/c4run; D=$C4/ladder6; A=$D/prof-$L
case $L in V-*) MODEL=${VMODEL:-$MODEL}; E=${VEFFORT:-$E};; esac
if [ "${LANEKIND:-default}" = claude ]; then
  case $MODEL in claude-opus-*|claude-fable-*) FH="--freehand";; *) FH="--no-extensions";; esac
  echo "model=claude/$MODEL effort=$E mode=$FH $(date -u +%FT%TZ)" > $D/$L.model
  PROF=${PROFSRC:-$C4/fix8/pe-Claude}; SPEC=omniroute/claude/$MODEL; RETRY='"finalError":"(503|429|529)'
else
  FH="--freehand"
  echo "model=$MODEL effort=$E $(date -u +%FT%TZ)" > $D/$L.model
  PROF=${PROFSRC:-$D/prof-gpt-base}; SPEC=${MSPEC:-omniroute/${ROUTE:-codex}/$MODEL}; RETRY='"finalError":"503'
fi
rm -rf $A; cp -R $PROF $A
sed "s#@A@#$A#" $HOME/projects/optimax/ladder-pr65/sb-pr65.tmpl > $D/$L.sb
export PISLOTS=${PISLOTS:-$C4/pislots}
exec ${PIRUN:-$HOME/.local/bin/pirun} --out $D/$L --timeout $TO --sandbox $D/$L.sb --cwd "$FROZEN" --pi ${PIBIN:-/opt/homebrew/bin/pi} \
  --agent-dir $A --model $SPEC --thinking $E --report $D/extract.py \
  --retry-on "$RETRY" --tries ${LRETRY:-4} --backoff ${LBACKOFF:-120} --prompt "$(cat $BR)" -- $FH $PIFLAGS
