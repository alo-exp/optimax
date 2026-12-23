#!/bin/bash
# mutant-gate.sh: check each mutant patch is killed by its named killer test(s).
# Usage: mutant-gate.sh [--tests CMD] PATCH...
#   --tests CMD  run "CMD <killer-name>" in the mutated copy instead of the default
#                tools/pirun/test-fixes.sh -k <killer-name> (test-mutants.sh plugs
#                in a fake runner this way). CMD is one word: a path.
# PATCH arguments may be relative to the caller cwd: each is resolved to an
# absolute path before the gate changes into its mktemp copy (a missing file
# is still BADPATCH). For each PATCH, in a fresh mktemp -d copy of the
# tools/pirun dir (only that dir):
#   1. killer names from "# killer: t_name" lines before the first "--- " line
#      (none is an error: BADPATCH, "no killer"). patch ignores those lines.
#   2. patch -p3 in the flattened copy (the copy dir is tools/pirun, so
#      a/tools/pirun/pirun.sh strips to pirun.sh) must apply with no fuzz and
#      no reject; an offset is allowed only when patch exits 0 and no .rej file
#      exists. Any failure is BADPATCH.
#   3. bash -n pirun.sh in the copy, else BADSYNTAX.
#   4. the PY block in pirun.sh (line `PY='` to the closing single-quote line)
#      must compile under python3 -I -B -m py_compile, else BADPY.
#   5. KILLED only if a killer exits non-zero AND prints a FAIL line that is not
#      "FAIL -k ... matched nothing"; matched-nothing-only is NOKILLER, all
#      killers passing is SURVIVED.
# Prints one line per patch: <verdict> <patch basename> <killer names>, then a
# final killed=N bad=N survived=N (bad counts every verdict except KILLED and
# SURVIVED). Exit 0 only if every patch is KILLED. Never runs test-pirun.sh and
# never touches ~/.local or real slots. bash 3.2 compatible.
set -u
HERE=$(cd "$(dirname "$0")" && pwd -P)
PIRUNDIR=$(dirname "${HERE:?}")
TESTS_CMD=
patches=
while [ $# -gt 0 ]; do
  case $1 in
    --tests)
      if [ $# -lt 2 ]; then echo "mutant-gate.sh: --tests needs a command" >&2; exit 2; fi
      TESTS_CMD=$2; shift 2;;
    --tests=*) TESTS_CMD=${1#--tests=}; shift;;
    --*) echo "mutant-gate.sh: unknown option $1" >&2; exit 2;;
    *) patches="$patches $1"; shift;;
  esac
done
if [ -z "$patches" ]; then echo "usage: mutant-gate.sh [--tests CMD] PATCH..." >&2; exit 2; fi

killed=0; bad=0; survived=0
for patch_path in $patches; do
  # Resolve a relative PATCH against the caller cwd before any cd into the
  # mktemp copy; a missing file stays relative-but-unreadable and is BADPATCH.
  case $patch_path in
    /*) :;;
    *) if [ -e "$patch_path" ]; then
         patch_path=$(cd "$(dirname "$patch_path")" 2>/dev/null && pwd -P)/$(basename "${patch_path:?}")
       fi;;
  esac
  base=$(basename "${patch_path:?}")
  # 1. killer names from header lines before the first --- line
  killers=$(awk '/^--- /{exit} /^# killer:/{sub(/^# killer:[ \t]*/,""); print}' "${patch_path:?}" 2>/dev/null)
  klist=$(printf '%s\n' "$killers" | tr '\n' ' ' | sed 's/[[:space:]]*$//')
  if [ -z "$killers" ]; then
    echo "BADPATCH $base no killer"
    bad=$((bad+1)); continue
  fi
  work=$(mktemp -d /private/tmp/fx-mutant-gate.XXXXXX) || { echo "BADPATCH $base $klist"; bad=$((bad+1)); continue; }
  work=$(cd "${work:?}" && pwd -P)
  verdict=
  # fresh flattened copy of tools/pirun only (never the repo, never ~): the copy
  # dir IS tools/pirun, so patch -p3 strips a/tools/pirun/ down to pirun.sh
  cp -R "${PIRUNDIR:?}/." "${work:?}/" 2>/dev/null || verdict=BADPATCH
  if [ -z "$verdict" ]; then
    case "$work" in /private/tmp/fx-mutant-gate.*) rm -rf "${work:?}/tdd/mutants";; esac
    # 2. patch -p3 must apply with no fuzz and no reject
    ( cd "${work:?}" && patch --batch -p3 --dry-run < "${patch_path:?}" ) >"${work:?}/dry.log" 2>&1; drc=$?
    if [ $drc != 0 ]; then
      verdict=BADPATCH
    else
      ( cd "${work:?}" && patch --batch -p3 --verbose < "${patch_path:?}" ) >"${work:?}/patch.log" 2>&1; prc=$?
      rej=$(find "${work:?}" -name '*.rej' -print 2>/dev/null | head -1)
      if [ $prc != 0 ] || [ -n "$rej" ]; then
        verdict=BADPATCH
      elif grep -q 'fuzz' "${work:?}/patch.log" 2>/dev/null; then
        verdict=BADPATCH
      fi
    fi
  fi
  # 3. bash syntax of the mutated pirun.sh
  if [ -z "$verdict" ]; then
    if ! bash -n "${work:?}/pirun.sh" 2>"${work:?}/bashn.log"; then verdict=BADSYNTAX; fi
  fi
  # 4. PY block compiles (markers, not line numbers)
  if [ -z "$verdict" ]; then
    python3 -I -B -c '
import sys
lines = open(sys.argv[1]).read().splitlines()
out = []; on = False; seen = False
for l in lines:
    if not on and l == "PY=" + chr(39):
        on = True; seen = True; continue
    if on and l == chr(39):
        break
    if on:
        out.append(l)
if not seen:
    sys.exit(1)
open(sys.argv[2], "w").write("\n".join(out) + "\n")
' "${work:?}/pirun.sh" "${work:?}/pyblock.py" >>"${work:?}/py.log" 2>&1
    erc=$?
    if [ $erc != 0 ]; then
      verdict=BADPY
    elif ! python3 -I -B -m py_compile "${work:?}/pyblock.py" >>"${work:?}/py.log" 2>&1; then
      verdict=BADPY
    fi
  fi
  # 5. killers
  if [ -z "$verdict" ]; then
    killed_v=; nothing_v=
    for k in $killers; do
      kout="${work:?}/killer.out"
      if [ -n "$TESTS_CMD" ]; then
        ( cd "${work:?}" && perl -e 'alarm 60; exec @ARGV' "$TESTS_CMD" "$k" ) >"${kout:?}" 2>&1; krc=$?
      else
        ( cd "${work:?}" && perl -e 'alarm 60; exec @ARGV' bash "./test-fixes.sh" -k "$k" ) >"${kout:?}" 2>&1; krc=$?
      fi
      if [ $krc != 0 ]; then
        if grep '^FAIL ' "${kout:?}" 2>/dev/null | grep -vq 'matched nothing'; then
          killed_v=1
        elif grep -q 'matched nothing' "${kout:?}" 2>/dev/null; then
          nothing_v=1
        else
          # non-zero exit with no FAIL line (e.g. crash): not a kill, not a miss
          :
        fi
      fi
    done
    if [ -n "$killed_v" ]; then verdict=KILLED;
    elif [ -n "$nothing_v" ]; then verdict=NOKILLER;
    else verdict=SURVIVED; fi
  fi
  case "$verdict" in
    KILLED) killed=$((killed+1));;
    SURVIVED) survived=$((survived+1));;
    *) bad=$((bad+1));;
  esac
  echo "$verdict $base $klist"
  case "${work:-}" in /private/tmp/fx-mutant-gate.*) rm -rf "${work:?}";; esac
  work=
done
echo "killed=$killed bad=$bad survived=$survived"
[ $bad = 0 ] && [ $survived = 0 ]
