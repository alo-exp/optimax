#!/bin/bash
# triage.sh <round> <tag>: Ember 1.1 Max triage of one rung's findings (owner rule 2026-12-14 03:10Z: triage and fixes on Ember only,
# ladder rungs keep their models). Writes T-PR65-r<R>-<tag>.*, appends the verdicts to triage-r<R>.tsv and rebuilds known-r<R>.md.
# Exits 1 if any reported finding has no TRIAGE line.
# 2026-12-16 (owner card 07:49Z): Ember via the OmniRoute pool combo ember-1.1-free (profile pe-EmberM), not free-first; pigate before the lane.
R=$1; TAG=$2; W=~/projects/optimax/ladder-pr65; D=~/projects/optimax/live-test-076/c4run/ladder6; L=PR65-r$R-$TAG; T=T-$L
export FROZEN=$W/r$R-frozen MODEL=ember-1.1-free LANEKIND=default MSPEC=omniroute/ember-1.1-free PROFSRC=~/projects/optimax/live-test-076/c4run/fix8/pe-EmberM
GRAPH=$W/r$R-graph/graphify-out/graph.json; SHA=$(cat $W/r$R.sha)
[ -s $W/$L.report.md ] || { echo "stop: reviewer report $W/$L.report.md missing, no triage lane launched"; exit 2; }
{ sed -e "s#@GRAPH@#$GRAPH#g" -e "s#@LABEL@#$T#g" -e "s#@TAG@#$TAG#g" -e "s#@ROUND@#$R#g" -e "s#@SHA@#$SHA#g" -e "s#@REF@#$W/ref#g" $W/triage.tmpl
  if [ -s $W/known-r$R.md ]; then echo; echo "CARRIED FINDINGS (triaged after earlier rungs; use them to spot duplicates, do not triage them again):"; echo "<known-findings>"; cat $W/known-r$R.md; echo "</known-findings>"; fi
  echo; echo "FINDINGS TO TRIAGE (reviewer report of rung $TAG):"; echo "<findings>"; cat $W/$L.report.md; echo "</findings>"
  if [ -s $W/V-$L.report.md ]; then echo; echo "VERIFIER VERDICTS on those findings (may be partial):"; echo "<verdicts>"; cat $W/V-$L.report.md; echo "</verdicts>"; fi
} > $D/$T.brief.md
cp $D/$T.brief.md $W/
. $W/pigate.sh; pigate; PIFLAGS="--no-skills --no-mcp --no-context-files" $W/lane-pr65.sh $T max 6000 $D/$T.brief.md
for x in report.md exit stop model; do [ -f $D/$T.$x ] && cp $D/$T.$x $W/; done
python3 -I -B $W/known.py $R $TAG
