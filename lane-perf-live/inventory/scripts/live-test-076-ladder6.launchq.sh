#!/bin/bash
# launchq.sh <rung-tag> <round> <thinking> <part...> (2026-12-16 10:05Z, 0.7.6 thread): starts every named part's review lane at once, then
# that part's verifier when the review has findings: the lane steps of passt.sh's subshell, without its LCAP queue (owner 10:01Z: OmniRoute
# limits raised; PICAP 12, pigate 24). Lanes go through $LANEC, default lanec-g.sh (signal-isolated sandbox). Waits for all of them.
# Needs CAND SHA GRAPH MODEL (+ what lanec-g.sh needs). Test: tests-guard/test-launchq.sh.
R=$1; N=$2; E=$3; shift 3; D=${D:-$HOME/projects/optimax/live-test-076/c4run/ladder6}; cd $D
LANEC=${LANEC:-./lanec-g.sh}; BRIEF=${BRIEF:-python3 -I -B briefct.py}
for P in "$@"; do
  L=$CAND-$R-p$N-$P
  $BRIEF $P $L $MODEL $E 90 > $L.brief.md
  ( PIFLAGS="--no-skills --no-mcp --no-context-files" $LANEC $L $E 6600 $D/$L.brief.md
    if grep -q '^### F-' $L.report.md; then
      { sed -e "s#@GRAPH@#$GRAPH#" -e "s#@CAND@#$CAND#" -e "s#@SHA@#$SHA#" vhead.md; $BRIEF --verifier $P; echo "FINDINGS TO VERIFY:"; echo; cat $L.report.md; } > V-$L.brief.md
      PIFLAGS="--no-skills --no-mcp --no-context-files" $LANEC V-$L $E 6000 $D/V-$L.brief.md
    fi ) &
done
wait
