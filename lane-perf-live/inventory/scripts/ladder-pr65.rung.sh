#!/bin/bash
# rung.sh <round> <tag> <kind> <model> <effort>: one ladder rung on PR 65 (reviewer, then verifier if it found anything).
# 2026-12-16: ember kind uses omniroute/ember-1.1-free (profile pe-EmberM); pigate before each lane.
# kind: ember (Pi freehand) or claude (lane.sh's claude kind). Carried findings come from known-r<round>.md.
R=$1; TAG=$2; K=$3; M=$4; E=$5; W=~/projects/optimax/ladder-pr65; D=~/projects/optimax/live-test-076/c4run/ladder6
export FROZEN=$W/r$R-frozen GRAPH=$W/r$R-graph/graphify-out/graph.json SHA=$(cat $W/r$R.sha) MODEL=$M VMODEL=$M VEFFORT=$E
L=PR65-r$R-$TAG; [ $K = ember ] && { export LANEKIND=default MODEL=ember-1.1-free VMODEL=ember-1.1-free MSPEC=omniroute/ember-1.1-free PROFSRC=~/projects/optimax/live-test-076/c4run/fix8/pe-EmberM; } || export LANEKIND=claude PROFSRC=$D/prof-claude-review
RUNG="$M $E"; [ $K = ember ] && RUNG="Ember 1.1 (omniroute/ember-1.1-free) $E"
sed -e "s#@GRAPH@#$GRAPH#g" -e "s#@LABEL@#$L#g" -e "s#@RUNG@#$RUNG#g" -e "s#@ROUND@#$R#g" -e "s#@SHA@#$SHA#g" -e "s#@REF@#$W/ref#g" $W/brief.tmpl > $D/$L.brief.md
if [ -s $W/known-r$R.md ]; then python3 -c "
import sys; t=open(sys.argv[1]).read(); print(t.replace('@KNOWN@', open(sys.argv[2]).read().strip()))" $W/known.tmpl $W/known-r$R.md >> $D/$L.brief.md; fi
cp $D/$L.brief.md $W/
. $W/pigate.sh; pigate; PIFLAGS="--no-skills --no-mcp --no-context-files" $W/lane-pr65.sh $L $E 6600 $D/$L.brief.md
if grep -q '^### F-' $D/$L.report.md 2>/dev/null; then
  { sed -e "s#@GRAPH@#$GRAPH#" -e "s#@CAND@#round-$R#" -e "s#@SHA@#$SHA#" -e "s#@REF@#$W/ref#" $W/vhead.md; echo "FINDINGS TO VERIFY:"; echo; cat $D/$L.report.md; } > $D/V-$L.brief.md
  . $W/pigate.sh; pigate; PIFLAGS="--no-skills --no-mcp --no-context-files" $W/lane-pr65.sh V-$L $E 6000 $D/V-$L.brief.md
fi
for f in $L V-$L; do for x in report.md exit stop model; do [ -f $D/$f.$x ] && cp $D/$f.$x $W/; done; done
touch $W/$L.done
