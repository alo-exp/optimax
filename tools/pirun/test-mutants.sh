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


# --- B: mutant gate fixtures (fake runner, scratch patches) ---
# Fixture patches are built with diff -u from a scratch copy of pirun.sh and
# relabelled to a/tools/pirun/pirun.sh; the real pirun.sh is never edited.
mutate() { # mutate SRC DST OLD NEW  (exact one replacement, loud if absent)
  python3 -I -B -c '
import sys
src, dst, old, new = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
t = open(src).read()
assert t.count(old) == 1, "mutate: %r occurs %d times" % (old, t.count(old))
open(dst, "w").write(t.replace(old, new))
' "${1:?}" "${2:?}" "${3:?}" "${4:?}"
}
mkpatch() { # mkpatch ORIG MUT OUT KILLER...  (killers may be empty; labels a/tools/pirun/...)
  local orig=$1 mut=$2 out=$3; shift 3
  python3 -I -B -c '
import sys, subprocess
orig, mut, out = sys.argv[1], sys.argv[2], sys.argv[3]
killers = sys.argv[4:]
r = subprocess.run(["diff", "-u", orig, mut], stdout=subprocess.PIPE)
lines = r.stdout.decode().splitlines()
assert len(lines) >= 2 and lines[0].startswith("--- ") and lines[1].startswith("+++ "), lines[:2]
lines[0] = "--- a/tools/pirun/pirun.sh"
lines[1] = "+++ b/tools/pirun/pirun.sh"
hdr = "".join("# killer: %s\n" % k for k in killers)
open(out, "w").write(hdr + "\n".join(lines) + "\n")
' "${orig:?}" "${mut:?}" "${out:?}" "$@"
}
SRC="${ROOT:?}/pirun-scratch.sh"
cp "${HERE:?}/pirun.sh" "${SRC:?}"
# Fake runner: t_fake_fail -> FAIL line + exit 1; t_fake_nothing -> matched-nothing;
# anything else -> pass lines + exit 0. Reads no repo state.
FAKE="${ROOT:?}/fake-runner.sh"
cat > "${FAKE:?}" <<'FAKEEOF'
#!/bin/bash
set -u
case "${1:-}" in
  t_fake_fail) echo "FAIL $1 :: fake failure"; echo "pass=0 fail=1"; exit 1;;
  t_fake_nothing) echo "FAIL -k $1 matched nothing"; echo "pass=0 fail=1"; exit 1;;
  *) echo "ok   $1"; echo "pass=1 fail=0"; exit 0;;
esac
FAKEEOF
chmod +x "${FAKE:?}"
run_gate() { # run_gate OUT PATCH...  (uses --tests "$FAKE"; echoes gate rc)
  local out=$1; shift
  perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" "$@" >"${out:?}" 2>&1; echo $?
}
gdir="${ROOT:?}/patches"; mkdir -p "${gdir:?}"
# Harmless comment mutant: applies cleanly at this head.
mutate "${SRC:?}" "${ROOT:?}/pirun-good.sh" "small Python program" "tiny Python program"
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-killed.patch" t_fake_fail
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-survived.patch" t_fake_ok
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-nothing.patch" t_fake_nothing
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-noheader.patch"
# A patch with a killer header but a second killer that fails: still KILLED.
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-second.patch" t_fake_ok t_fake_fail
# Hunk does not apply: corrupt two context lines of the good patch.
python3 -I -B -c '
import sys
t = open(sys.argv[1]).read()
t = t.replace("\n done\n", "\n doneCORRUPT\n").replace("\n PY=" + chr(39) + "\n", "\n PYCORRUPT=" + chr(39) + "\n")
assert "doneCORRUPT" in t and "PYCORRUPT" in t
open(sys.argv[2], "w").write(t)
' "${gdir:?}/good-killed.patch" "${gdir:?}/badpatch.patch"
# Breaks bash syntax only (valid Python, invalid bash).
mutate "${SRC:?}" "${ROOT:?}/pirun-badbash.sh" 'STARTED=${_CARRIED_STARTED:-$(now)};' 'STARTED=${_CARRIED_STARTED:-$(now)}; fi'
mkpatch "${SRC:?}" "${ROOT:?}/pirun-badbash.sh" "${gdir:?}/badsyntax.patch" t_fake_fail
# Breaks the PY block only (bash stays valid).
mutate "${SRC:?}" "${ROOT:?}/pirun-badpy.sh" "import datetime, json, os, shutil, signal, subprocess, sys, time"$'\n' "import datetime, json, os, shutil, signal, subprocess, sys, time ("$'\n'
mkpatch "${SRC:?}" "${ROOT:?}/pirun-badpy.sh" "${gdir:?}/badpy.patch" t_fake_fail

grc=$(run_gate "${ROOT:?}/g-badpatch.out" "${gdir:?}/badpatch.patch")
check "mutant gate: unappliable mutant is BADPATCH" 'grep -q "^BADPATCH badpatch.patch" "${ROOT:?}/g-badpatch.out"'
check "mutant gate: BADPATCH exits non-zero" '[ "$grc" != 0 ]'
grc=$(run_gate "${ROOT:?}/g-badsyntax.out" "${gdir:?}/badsyntax.patch")
check "mutant gate: bash-breaking mutant is BADSYNTAX" 'grep -q "^BADSYNTAX badsyntax.patch" "${ROOT:?}/g-badsyntax.out"'
check "mutant gate: BADSYNTAX exits non-zero" '[ "$grc" != 0 ]'
grc=$(run_gate "${ROOT:?}/g-badpy.out" "${gdir:?}/badpy.patch")
check "mutant gate: PY-breaking mutant is BADPY" 'grep -q "^BADPY badpy.patch" "${ROOT:?}/g-badpy.out"'
check "mutant gate: BADPY exits non-zero" '[ "$grc" != 0 ]'
grc=$(run_gate "${ROOT:?}/g-killed.out" "${gdir:?}/good-killed.patch")
check "mutant gate: failing killer gives KILLED" 'grep -q "^KILLED good-killed.patch" "${ROOT:?}/g-killed.out"'
check "mutant gate: KILLED exits 0" '[ "$grc" = 0 ]'
check "mutant gate: KILLED summary counts" 'grep -qx "killed=1 bad=0 survived=0" "${ROOT:?}/g-killed.out"'
grc=$(run_gate "${ROOT:?}/g-survived.out" "${gdir:?}/good-survived.patch")
check "mutant gate: passing killer gives SURVIVED" 'grep -q "^SURVIVED good-survived.patch" "${ROOT:?}/g-survived.out"'
check "mutant gate: SURVIVED exits non-zero" '[ "$grc" != 0 ]'
check "mutant gate: SURVIVED summary counts" 'grep -qx "killed=0 bad=0 survived=1" "${ROOT:?}/g-survived.out"'
grc=$(run_gate "${ROOT:?}/g-noheader.out" "${gdir:?}/good-noheader.patch")
check "mutant gate: no killer header is an error" 'grep -q "^BADPATCH good-noheader.patch" "${ROOT:?}/g-noheader.out" && grep -q "no killer" "${ROOT:?}/g-noheader.out"'
check "mutant gate: no-killer exits non-zero" '[ "$grc" != 0 ]'
grc=$(run_gate "${ROOT:?}/g-nothing.out" "${gdir:?}/good-nothing.patch")
check "mutant gate: matched-nothing killer is NOKILLER" 'grep -q "^NOKILLER good-nothing.patch" "${ROOT:?}/g-nothing.out"'
check "mutant gate: NOKILLER exits non-zero" '[ "$grc" != 0 ]'
grc=$(run_gate "${ROOT:?}/g-second.out" "${gdir:?}/good-second.patch")
check "mutant gate: second killer failing still KILLED" 'grep -q "^KILLED good-second.patch" "${ROOT:?}/g-second.out" && [ "$grc" = 0 ]'
grc=$(run_gate "${ROOT:?}/g-mixed.out" "${gdir:?}/good-killed.patch" "${gdir:?}/good-survived.patch" "${gdir:?}/badpatch.patch")
check "mutant gate: mixed run summary counts" 'grep -qx "killed=1 bad=1 survived=1" "${ROOT:?}/g-mixed.out"'
check "mutant gate: mixed run exits non-zero" '[ "$grc" != 0 ]'
# --- A: relative patch paths resolve against the caller cwd, not the gate copy ---
grc=$(cd "${ROOT:?}" && perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" patches/good-killed.patch >"${ROOT:?}/g-rel.out" 2>&1; echo $?)
check "mutant gate: relative patch path gives same verdict as absolute (KILLED)" 'grep -q "^KILLED good-killed.patch" "${ROOT:?}/g-rel.out"'
check "mutant gate: relative patch path exits 0" '[ "$grc" = 0 ]'
grc=$(cd "${ROOT:?}" && perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" patches/no-such.patch >"${ROOT:?}/g-rel-missing.out" 2>&1; echo $?)
check "mutant gate: missing relative patch is BADPATCH" 'grep -q "^BADPATCH no-such.patch" "${ROOT:?}/g-rel-missing.out" && [ "$grc" != 0 ]'

check "mutant gate: never mentions test-pirun" '! grep -q "test-pirun" "${ROOT:?}/g-killed.out"'

echo "pass=$pass fail=$fail"
[ $fail = 0 ]
