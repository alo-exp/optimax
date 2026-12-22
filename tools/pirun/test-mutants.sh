#!/bin/bash
# test-mutants.sh: tests for test-fixes.sh argument handling and for the mutant gate
# (tools/pirun/tdd/mutant-gate.sh). Plain bash 3.2, fake test runner only:
# never runs test-pirun.sh, never touches ~/.local or real slots.
# Prints "pass=N fail=M"; exits non-zero on any failure.
set -u
HERE=$(cd "$(dirname "$0")" && pwd -P)
FIXES="$HERE/test-fixes.sh"
GATE="$HERE/tdd/mutant-gate.sh"
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 :: $2"; fi; }

ROOT=$(mktemp -d /private/tmp/fx-r5a-mutants.XXXXXX)
ROOT=$(cd "${ROOT:?}" && pwd -P)
cleanup() { case "${ROOT:-}" in /private/tmp/fx-r5a-mutants.*) rm -rf "${ROOT:?}";; esac; }
trap cleanup EXIT

# --- A: test-fixes.sh -k with no value must exit 2, not loop ---
kout="${ROOT:?}/k.out"; kerr="${ROOT:?}/k.err"
perl -e 'alarm 10; exec @ARGV' "$FIXES" -k >"${kout:?}" 2>"${kerr:?}"; krc=$?
check "test-fixes -k with no value exits 2" '[ "$krc" = 2 ]'
check "test-fixes -k with no value prints usage line" 'grep -qx "test-fixes.sh: -k needs a glob" "${kerr:?}"'
# An explicit empty -k value keeps today's meaning (no filter), so -l still lists.
lout="${ROOT:?}/l.out"; lerr="${ROOT:?}/l.err"
perl -e 'alarm 10; exec @ARGV' "$FIXES" -k '' -l >"${lout:?}" 2>"${lerr:?}"; lrc=$?
check "test-fixes -k empty value lists cases" '[ "$lrc" = 0 ] && grep -q "^t_" "${lout:?}"'

echo "pass=$pass fail=$fail"
[ $fail = 0 ]
