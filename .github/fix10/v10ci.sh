#!/bin/bash
# v10ci2.sh (v10ci.sh plus the root on PYTHONPATH) <redgreen.tsv>: CI copy of the v10.sh check, run from the root of a full-history checkout.
# Each TSV line is "<label> <red-sha> <green-sha> <ids>" (tabs; ids comma-separated). At the red commit every id must
# fail on an assertion (a SyntaxError, IndentationError, ImportError or ModuleNotFoundError is RED-INFRA, a pass is
# NOT-RED); at the green commit every id must pass. Python ids run from tests/ under each of $PYS (default python3)
# with a scratch HOME and the checkout root on PYTHONPATH (the full suite puts it on sys.path through earlier modules); "site:tests/<f>.test.js" ids run once with node --test from site/. Prints VERDICT <label>
# PASS|FAIL per line; exits non-zero if any label fails.
TSV=$1; PYS=${PYS:-python3}; ROOT=$(pwd); TMP=$(mktemp -d); ALL=0
cleanup(){ for w in "$TMP"/wt-*; do [ -d "$w" ] && git -C "$ROOT" worktree remove --force "$w"; done; git -C "$ROOT" worktree prune; }
trap cleanup EXIT
mkdir -p "$TMP/home"
runat(){ local sha=$1 tag=$2 ids=$3 wt=$TMP/wt-$2 id py n=0
  git -C "$ROOT" worktree add -q --detach "$wt" "$sha" || { echo "nocheckout $sha rc=9 out=/dev/null"; return; }
  for id in ${ids//,/ }; do
    if [ "${id#site:}" != "$id" ]; then n=$((n+1)); (cd "$wt/site" && node --test "${id#site:}") > "$TMP/$tag.$n" 2>&1
      echo "node $id rc=$? out=$TMP/$tag.$n"; continue; fi
    for py in $PYS; do n=$((n+1))
      (cd "$wt/tests" && env -i HOME="$TMP/home" PATH="$PATH" LANG=C.UTF-8 PYTHONPATH="$wt" $py -B -m unittest "$id") > "$TMP/$tag.$n" 2>&1
      echo "$py $id rc=$? out=$TMP/$tag.$n"; done; done
  git -C "$ROOT" worktree remove --force "$wt"; }
while IFS=$'\t' read -r L RED GRN IDS; do
  [ -n "$L" ] || continue; V=PASS; echo "## $L red $RED"
  runat "$RED" "$L-red" "$IDS" > "$TMP/r.lines"; cat "$TMP/r.lines"
  while read -r py id r o; do o=${o#out=}
    if [ "$r" = rc=0 ]; then echo "NOT-RED $py $id"; V=FAIL; continue; fi
    if grep -Eq '(SyntaxError|IndentationError|ImportError|ModuleNotFoundError)' "$o"; then echo "RED-INFRA $py $id $r"; V=FAIL; fi
    echo "### red reason $py $id"; grep -E '^[A-Za-z]+(Error|Exception)\b|^not ok|AssertionError' "$o" | head -5 | sed 's/^/    /'
  done < "$TMP/r.lines"
  echo "## $L green $GRN"; runat "$GRN" "$L-green" "$IDS" > "$TMP/g.lines"; cat "$TMP/g.lines"
  while read -r py id r o; do [ "$r" = rc=0 ] || { echo "NOT-GREEN $py $id $r"; sed 's/^/    /' "${o#out=}" | tail -20; V=FAIL; }; done < "$TMP/g.lines"
  echo "VERDICT $L $V"; [ $V = PASS ] || ALL=1
done < "$TSV"
exit $ALL
