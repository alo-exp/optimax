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
DECOY="${ROOT:?}/decoy"
alive_of() { # alive_of NAME: print 1 while the decoy NAME's recorded pid still runs its recorded argv (pgrep -f), else 0
  local _p="" _pat=""
  _p=$(cat "${DECOY:?}/$1.pid" 2>/dev/null); _pat=$(cat "${DECOY:?}/$1.pat" 2>/dev/null)
  case $_p in ''|*[!0-9]*) echo 0; return 0;; esac
  [ -n "$_pat" ] || { echo 0; return 0; }
  if /usr/bin/pgrep -f "$_pat" 2>/dev/null | grep -qx "$_p"; then echo 1; else echo 0; fi
}
kill_decoys() { # kill_decoys: KILL each decoy this run recorded that still runs its recorded argv (pid from NAME.pid, never by name)
  local _f="" _n="" _p=""
  for _f in "${DECOY:?}"/*.pat; do
    [ -f "$_f" ] || continue
    _n=$(basename "$_f" .pat)
    [ "$(alive_of "$_n")" = 1 ] || continue
    _p=$(cat "${DECOY:?}/$_n.pid" 2>/dev/null)
    case $_p in ''|*[!0-9]*) continue;; esac
    kill -KILL "$_p" 2>/dev/null
  done
}
cleanup() { kill_decoys; case "${ROOT:-}" in /private/tmp/fx-r5a-mutants.*) rm -rf "${ROOT:?}";; esac; }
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
  t_fake_timeout) echo "timeout-fake-marker-start"; sleep 30; echo "FAIL $1 :: fake slow"; echo "pass=0 fail=1"; exit 1;;
  t_fake_crash) echo "crash-fake-marker"; echo "some crash diagnostic" >&2; exit 3;;
  t_fake_noisy) _n=0; while [ "$_n" -lt 25 ]; do echo "noisy-line-$_n"; _n=$((_n+1)); done; echo "ok   $1"; echo "pass=1 fail=0"; exit 0;;
  t_fake_nothing) echo "FAIL -k $1 matched nothing"; echo "pass=0 fail=1"; exit 1;;
  t_fake_leak) echo "FAIL $1 :: fake leak failure"; /bin/bash -c 'echo $$ > "$1"; exec sleep 60' leak "$PIRUN_LEAK_PIDFILE" </dev/null >/dev/null 2>&1 & echo "pass=0 fail=1"; exit 1;;
  t_fake_leak_decoy) python3 -I -B -c 'import os,sys; os.setsid(); os.execv("/bin/sleep", [sys.argv[1], "60"])' "fake-pirun $(pwd -P)/pirun.sh" </dev/null >/dev/null 2>&1 &
    echo "$!" > "${PIRUN_DECOY_LEAKPID:?}.tmp" && mv "${PIRUN_DECOY_LEAKPID:?}.tmp" "${PIRUN_DECOY_LEAKPID:?}"
    _gi=0; while [ ! -e "${PIRUN_DECOY_GO:?}" ] && [ "$_gi" -lt 300 ]; do sleep 0.1; _gi=$((_gi+1)); done
    echo "FAIL $1 :: fake decoy-leak failure"; echo "pass=0 fail=1"; exit 1;;
  t_fake_park) python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "fx-gate-park-child" </dev/null >/dev/null 2>&1 &
    echo "$!" > "${PIRUN_PARK_DIR:?}/child.pid"; pwd -P > "${PIRUN_PARK_DIR:?}/pwd"
    echo "$$" > "${PIRUN_PARK_DIR:?}/pid.tmp" && mv "${PIRUN_PARK_DIR:?}/pid.tmp" "${PIRUN_PARK_DIR:?}/pid"
    wait; echo "FAIL $1 :: fake parked failure"; echo "pass=0 fail=1"; exit 1;;
  *) echo "ok   $1"; echo "pass=1 fail=0"; exit 0;;
esac
FAKEEOF
chmod +x "${FAKE:?}"
run_gate() { # run_gate OUT PATCH...  (uses --tests "$FAKE"; echoes gate rc)
  local out=$1; shift
  perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" "$@" >"${out:?}" 2>&1; echo $?
}
run_gate_alarm() { # run_gate_alarm OUT SECS PATCH...  (short gate alarm via MUTANT_GATE_ALARM; echoes gate rc)
  local out=$1 alarmsecs=$2; shift 2
  MUTANT_GATE_ALARM="${alarmsecs:?}" perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" "$@" >"${out:?}" 2>&1; echo $?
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
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-leak.patch" t_fake_leak
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-timeout.patch" t_fake_timeout
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-crash.patch" t_fake_crash
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-noisy.patch" t_fake_noisy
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
# r6-10 cycle 1: a killer cut off by the gate alarm is TIMEOUT (bad), not SURVIVED.
grc=$(run_gate_alarm "${ROOT:?}/g-timeout.out" 2 "${gdir:?}/good-timeout.patch")
check "mutant gate: alarm-cut killer gives TIMEOUT" 'grep -q "^TIMEOUT good-timeout.patch" "${ROOT:?}/g-timeout.out"'
check "mutant gate: TIMEOUT exits non-zero" '[ "$grc" != 0 ]'
check "mutant gate: TIMEOUT summary counts as bad" 'grep -qx "killed=0 bad=1 survived=0" "${ROOT:?}/g-timeout.out"'
check "mutant gate: header documents TIMEOUT verdict" 'grep -q "^#.*TIMEOUT" "$GATE"'
# r6-10 cycle 2: a killer exiting non-zero with no FAIL line (and no alarm) is CRASH (bad), not SURVIVED.
grc=$(run_gate "${ROOT:?}/g-crash.out" "${gdir:?}/good-crash.patch")
check "mutant gate: crash killer gives CRASH" 'grep -q "^CRASH good-crash.patch" "${ROOT:?}/g-crash.out"'
check "mutant gate: CRASH exits non-zero" '[ "$grc" != 0 ]'
check "mutant gate: CRASH summary counts as bad" 'grep -qx "killed=0 bad=1 survived=0" "${ROOT:?}/g-crash.out"'
check "mutant gate: header documents CRASH verdict" 'grep -q "^#.*CRASH" "$GATE"'
# r6-10 cycle 3: for every non-KILLED verdict the gate prints the last 20 lines
# of that killer's output, each prefixed "  | ", just before the verdict line.
grc=$(run_gate "${ROOT:?}/g-noisy.out" "${gdir:?}/good-noisy.patch")
check "mutant gate: noisy SURVIVED prints last-20 marker line" 'grep -q "^  | noisy-line-24$" "${ROOT:?}/g-noisy.out"'
check "mutant gate: noisy SURVIVED omits lines beyond last 20" '! grep -q "noisy-line-4$" "${ROOT:?}/g-noisy.out"'
check "mutant gate: noisy SURVIVED prints exactly 20 tail lines" '[ "$(grep -c "^  | " "${ROOT:?}/g-noisy.out")" = 20 ]'
check "mutant gate: tail lines precede the verdict line" '_pre=$(grep -B1 "^SURVIVED good-noisy.patch" "${ROOT:?}/g-noisy.out" | head -1); case $_pre in "  | "*) true;; *) false;; esac'
grc=$(run_gate "${ROOT:?}/g-crash2.out" "${gdir:?}/good-crash.patch")
check "mutant gate: CRASH prints killer tail" 'grep -q "^  | crash-fake-marker$" "${ROOT:?}/g-crash2.out"'
grc=$(run_gate_alarm "${ROOT:?}/g-timeout2.out" 2 "${gdir:?}/good-timeout.patch")
check "mutant gate: TIMEOUT prints killer tail" 'grep -q "^  | timeout-fake-marker-start$" "${ROOT:?}/g-timeout2.out"'
grc=$(run_gate "${ROOT:?}/g-killed2.out" "${gdir:?}/good-killed.patch")
check "mutant gate: KILLED prints no tail lines" '! grep -q "^  | " "${ROOT:?}/g-killed2.out"'
check "mutant gate: header documents offset-tail rule" 'grep -qi "last 20 lines" "$GATE"'   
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
# --- B3: a patch that only applies with fuzz is BADPATCH ---
# No fixture covered the no-fuzz rule (gate contract and patch step):
# corrupt ONE context line at the hunk edge. patch then still exits 0
# ("succeeded ... with fuzz 1"), so only the gate's fuzz branch can
# reject it. First prove the fixture really is that shape here.
cp "${gdir:?}/good-killed.patch" "${gdir:?}/fuzz.patch"
python3 -I -B -c '
import sys
t = open(sys.argv[1]).read()
ls = t.splitlines(True)
for i, l in enumerate(ls):
    if l.rstrip("\n") == "   esac":
        ls[i] = "   escFX\n"
        break
else:
    raise SystemExit("fuzz fixture: edge context line not found")
open(sys.argv[2], "w").write("".join(ls))
' "${gdir:?}/fuzz.patch" "${gdir:?}/fuzz.patch.tmp"
mv "${gdir:?}/fuzz.patch.tmp" "${gdir:?}/fuzz.patch"
fuzzcheck="${ROOT:?}/fuzz-check"; mkdir -p "${fuzzcheck:?}"
cp "${HERE:?}/pirun.sh" "${fuzzcheck:?}/pirun.sh"
( cd "${fuzzcheck:?}" && perl -e 'alarm 20; exec @ARGV' patch --batch -p3 --dry-run --verbose < "${gdir:?}/fuzz.patch" ) >"${ROOT:?}/fuzz-dry.out" 2>&1; frc=$?
check "mutant gate fuzz fixture: applies only with fuzz (dry-run rc 0, log says fuzz)" '[ "$frc" = 0 ] && grep -q "fuzz" "${ROOT:?}/fuzz-dry.out"'
grc=$(run_gate "${ROOT:?}/g-fuzz.out" "${gdir:?}/fuzz.patch")
check "mutant gate: fuzz-only mutant is BADPATCH" 'grep -q "^BADPATCH fuzz.patch" "${ROOT:?}/g-fuzz.out"'
check "mutant gate: fuzz BADPATCH exits non-zero" '[ "$grc" != 0 ]'
# --- A: relative patch paths resolve against the caller cwd, not the gate copy ---
grc=$(cd "${ROOT:?}" && perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" patches/good-killed.patch >"${ROOT:?}/g-rel.out" 2>&1; echo $?)
check "mutant gate: relative patch path gives same verdict as absolute (KILLED)" 'grep -q "^KILLED good-killed.patch" "${ROOT:?}/g-rel.out"'
check "mutant gate: relative patch path exits 0" '[ "$grc" = 0 ]'
grc=$(cd "${ROOT:?}" && perl -e 'alarm 20; exec @ARGV' "$GATE" --tests "$FAKE" patches/no-such.patch >"${ROOT:?}/g-rel-missing.out" 2>&1; echo $?)
check "mutant gate: missing relative patch is BADPATCH" 'grep -q "^BADPATCH no-such.patch" "${ROOT:?}/g-rel-missing.out" && [ "$grc" != 0 ]'

# --- C: a killer that leaves a background process alive is LEAK, killed before copy removal ---
export PIRUN_LEAK_PIDFILE="${ROOT:?}/leak.pid"
rm -f "${PIRUN_LEAK_PIDFILE:?}"
grc=$(run_gate "${ROOT:?}/g-leak.out" "${gdir:?}/good-leak.patch")
sleep 1
leakpid=$(cat "${PIRUN_LEAK_PIDFILE:?}" 2>/dev/null)
case $leakpid in ''|*[!0-9]*) leakpid= ;; esac
check "mutant gate: leaking killer gives LEAK" 'grep -q "^LEAK good-leak.patch" "${ROOT:?}/g-leak.out"'
check "mutant gate: LEAK exits non-zero" '[ "$grc" != 0 ]'
check "mutant gate: LEAK summary counts as bad" 'grep -qx "killed=0 bad=1 survived=0" "${ROOT:?}/g-leak.out"'
check "mutant gate: leaked pid recorded by fake runner" '[ -n "$leakpid" ]'
leakal=0; [ -n "$leakpid" ] && kill -0 "$leakpid" 2>/dev/null && leakal=1
check "mutant gate: gate killed leaked leftover" '[ "$leakal" = 0 ]'
[ -n "$leakpid" ] && kill -KILL "$leakpid" 2>/dev/null
check "mutant gate: header documents LEAK verdict" 'grep -qi "LEAK" "$GATE"'
check "mutant gate: never mentions test-pirun" '! grep -q "test-pirun" "${ROOT:?}/g-killed.out"'
# --- B2: the default (no --tests) command ---
# The check above only greps g-killed.out, which the fake --tests runner
# writes, so it cannot see the gate's default command at all. Pin the
# gate's non-comment source instead: comment lines (first non-blank is #)
# are stripped, so the header's "Never runs test-pirun.sh" does not count.
gcode="${ROOT:?}/gate-code.out"
sed 's/^[[:space:]]*#.*$//' "$GATE" > "${gcode:?}"
check "mutant gate: default command names test-fixes.sh (non-comment source)" 'grep -qF "test-fixes.sh" "${gcode:?}"'
check "mutant gate: non-comment source never names test-pirun" '! grep -qF "test-pirun" "${gcode:?}"'

# --- D: the gate's watcher match is exact ---
# The gate finds a leaked pirun by its argv (the gate copy's pirun.sh) and kills
# the watcher that names its pid. A watcher is only the real shape: "watch PREFIX
# PID STARTED ..." with PREFIX under a /private/tmp/pirun-case.* dir and STARTED a
# UTC timestamp. The decoys are sleepers this test starts; each has "watch" and the
# leaked pid in a slot that is not that shape, and must survive the gate. The
# control watcher has the real shape and must die.
DECOY="${ROOT:?}/decoy"; mkdir -p "${DECOY:?}"
start_sleeper() { # start_sleeper NAME TEXT: sleep 60 whose argv is "TEXT 60" (python execv keeps the pid, so $! is the sleeper); records NAME.pat (dots quoted) and NAME.pid; 0 once alive
  local _n=$1 _t=$2 _i=0 _re=""
  _re=$(printf '%s' "$_t" | sed 's/\./\\./g')
  printf '^%s 60$\n' "$_re" > "${DECOY:?}/$_n.pat"
  python3 -I -B -c 'import os,sys; os.execv("/bin/sleep", [sys.argv[1], "60"])' "$_t" </dev/null >/dev/null 2>&1 &
  while [ "$_i" -lt 100 ]; do
    _q=$(/usr/bin/pgrep -f "$(cat "${DECOY:?}/$_n.pat")" 2>/dev/null | head -1)
    case $_q in ''|*[!0-9]*) :;; *) printf '%s\n' "$_q" > "${DECOY:?}/$_n.pid"; return 0;; esac
    sleep 0.05; _i=$((_i+1))
  done
  return 1
}
# The gate runs in the background: the fake killer starts a leaked stand-in in the
# gate copy and then waits for the GO file, so the decoys exist before the gate
# scans for watchers.
export PIRUN_DECOY_LEAKPID="${ROOT:?}/decoy-leak.pid" PIRUN_DECOY_GO="${ROOT:?}/decoy-go"
rm -f "${PIRUN_DECOY_LEAKPID:?}" "${PIRUN_DECOY_GO:?}"
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-leak-decoy.patch" t_fake_leak_decoy
( perl -e 'alarm 40; exec @ARGV' "$GATE" --tests "$FAKE" "${gdir:?}/good-leak-decoy.patch" >"${ROOT:?}/g-decoy.out" 2>&1; echo $? > "${ROOT:?}/g-decoy.rc" ) &
gpid=$!
lp=; i=0
while [ "$i" -lt 200 ]; do
  lp=$(cat "${PIRUN_DECOY_LEAKPID:?}" 2>/dev/null)
  case $lp in ''|*[!0-9]*) lp=;; *) break;; esac
  sleep 0.1; i=$((i+1))
done
if [ -n "$lp" ]; then
  printf '%s\n' "$lp" > "${DECOY:?}/leak.pid"
  printf '%s\n' '^fake-pirun .*/pirun\.sh 60$' > "${DECOY:?}/leak.pat"
  start_sleeper d1 "watch x 1 2 $lp end" || echo "     decoy d1 did not start"
  start_sleeper d2 "watch /private/tmp/pirun-case.fakeX/o 1 $lp 2026-12-23T00:00:00Z" || echo "     decoy d2 did not start"
  start_sleeper d3 "watch /private/tmp/pirun-case.fakeX/o $lp notatime" || echo "     decoy d3 did not start"
  start_sleeper d5 "watch /private/tmp/fx-other.fakeY/o $lp 2026-12-23T00:00:00Z /private/tmp/fx-other.fakeY/o.report" || echo "     decoy d5 did not start"
  start_sleeper watcher "python3 -I -B -c PYSRC watch /private/tmp/pirun-case.realX/o $lp 2026-12-23T00:00:00Z /private/tmp/pirun-case.realX/o.report" || echo "     watcher did not start"
fi
lpre=$(alive_of leak); d1pre=$(alive_of d1); d2pre=$(alive_of d2); d3pre=$(alive_of d3); d5pre=$(alive_of d5); wpre=$(alive_of watcher)
check "mutant gate: decoy setup: leak stand-in and all decoys alive before the gate" '[ "$lpre" = 1 ] && [ "$d1pre" = 1 ] && [ "$d2pre" = 1 ] && [ "$d3pre" = 1 ] && [ "$d5pre" = 1 ] && [ "$wpre" = 1 ]'
: > "${PIRUN_DECOY_GO:?}"
wait "$gpid"
grc=$(cat "${ROOT:?}/g-decoy.rc" 2>/dev/null)
echo "     decoy-gate rc=$grc lp=$lp d1=$(cat "${DECOY:?}/d1.pid" 2>/dev/null) d5=$(cat "${DECOY:?}/d5.pid" 2>/dev/null) watcher=$(cat "${DECOY:?}/watcher.pid" 2>/dev/null)"; sed -n '1,5p' "${ROOT:?}/g-decoy.out" | sed 's/^/     gate: /'
d1al=$(alive_of d1); d2al=$(alive_of d2); d3al=$(alive_of d3); d5al=$(alive_of d5); wal=$(alive_of watcher); pal=$(alive_of leak)
check "mutant gate: leaking killer gives LEAK (decoy patch)" 'grep -q "^LEAK good-leak-decoy.patch" "${ROOT:?}/g-decoy.out"'
check "mutant gate: LEAK exits non-zero (decoy patch)" '[ -n "$grc" ] && [ "$grc" != 0 ]'
check "mutant gate: decoy d1 (watch x ..., leaked pid in a non-PID slot) survives" '[ "$d1al" = 1 ]'
check "mutant gate: decoy d2 (PREFIX under pirun-case, leaked pid not the PID token) survives" '[ "$d2al" = 1 ]'
check "mutant gate: decoy d3 (PID token right, STARTED not a timestamp) survives" '[ "$d3al" = 1 ]'
check "mutant gate: decoy d5 (PID and STARTED right, PREFIX not under pirun-case) survives" '[ "$d5al" = 1 ]'
check "mutant gate: real-shaped watcher of the leaked pirun is killed (control)" '[ "$wal" = 0 ]'
check "mutant gate: leaked pirun killed" '[ "$pal" = 0 ]'

# --- E: a gate killed mid-run removes its copy and kills the in-flight killer ---
# The fake killer parks (waits), records its own pid, its child's pid and its
# pwd -P (the gate copy dir) under a dir this test controls. The test sends TERM
# to the gate (pid of the perl wrapper that exec'd it), then checks that the copy
# dir is gone, the killer and its child are dead, and the gate exits 143.
export PIRUN_PARK_DIR="${ROOT:?}/park"; mkdir -p "${PIRUN_PARK_DIR:?}"
rm -f "${PIRUN_PARK_DIR:?}"/*
mkpatch "${SRC:?}" "${ROOT:?}/pirun-good.sh" "${gdir:?}/good-park.patch" t_fake_park
perl -e 'alarm 40; exec @ARGV' "$GATE" --tests "$FAKE" "${gdir:?}/good-park.patch" >"${ROOT:?}/g-park.out" 2>&1 &
ppid_gate=$!
i=0; while [ "$i" -lt 200 ] && [ ! -s "${PIRUN_PARK_DIR:?}/pid" ]; do sleep 0.1; i=$((i+1)); done
pk_pid=$(cat "${PIRUN_PARK_DIR:?}/pid" 2>/dev/null); pk_child=$(cat "${PIRUN_PARK_DIR:?}/child.pid" 2>/dev/null); pk_dir=$(cat "${PIRUN_PARK_DIR:?}/pwd" 2>/dev/null)
case $pk_pid in ''|*[!0-9]*) pk_pid=;; esac; case $pk_child in ''|*[!0-9]*) pk_child=;; esac
if [ -n "$pk_child" ]; then printf '%s\n' "$pk_child" > "${DECOY:?}/pkchild.pid"; printf '%s\n' '^fx-gate-park-child 60$' > "${DECOY:?}/pkchild.pat"; fi
pk_up=0; [ -n "$pk_pid" ] && [ -n "$pk_child" ] && kill -0 "$pk_pid" 2>/dev/null && [ "$(alive_of pkchild)" = 1 ] && case $pk_dir in /private/tmp/fx-mutant-gate.*) [ -d "$pk_dir" ] && pk_up=1;; esac
check "mutant gate trap: parked killer, its child and the gate copy dir exist before TERM" '[ "$pk_up" = 1 ]'
kill -TERM "$ppid_gate" 2>/dev/null
wait "$ppid_gate" 2>/dev/null; prc=$?
pk_dir_gone=1; case $pk_dir in /private/tmp/fx-mutant-gate.*) [ -e "$pk_dir" ] && pk_dir_gone=0;; *) pk_dir_gone=0;; esac
pk_pid_dead=1; [ -n "$pk_pid" ] && kill -0 "$pk_pid" 2>/dev/null && pk_pid_dead=0
pk_child_dead=1; [ "$(alive_of pkchild)" = 1 ] && pk_child_dead=0
echo "     gate-trap: gate rc=$prc killer=$pk_pid child=$pk_child dir=$pk_dir"
check "mutant gate trap: TERMed gate removed its copy dir" '[ "$pk_dir_gone" = 1 ]'
check "mutant gate trap: TERMed gate killed the in-flight killer" '[ "$pk_pid_dead" = 1 ]'
check "mutant gate trap: TERMed gate killed the killer child" '[ "$pk_child_dead" = 1 ]'
check "mutant gate trap: TERMed gate exits with the signal status (143)" '[ "$prc" = 143 ]'
# test-owned cleanup of what a failing gate left behind (recorded paths and pids only)
[ "$pk_pid_dead" = 1 ] || kill -KILL "$pk_pid" 2>/dev/null
case $pk_dir in /private/tmp/fx-mutant-gate.*) [ -d "$pk_dir" ] && rm -rf "${pk_dir:?}";; esac
kill_decoys

# --- F: every shipped mutant applies cleanly to this tree (r6-14) ---
# For each tools/pirun/tdd/mutants/*.patch, copy tools/pirun to a fresh dir
# under ROOT (this test's mktemp dir), remove tdd/mutants from the copy (as
# the gate does), and apply the patch exactly as mutant-gate.sh does:
# `patch --batch -p3 --dry-run` must exit 0, then a real
# `patch --batch -p3 --verbose` must exit 0 with no fuzz line in its log
# and no .rej file anywhere in the copy. A patch with no "# killer:" header
# is also a failure (the gate calls that BADPATCH). The case prints the
# name of every patch that does not apply cleanly, and how many it checked.
# It runs no test/killer, never touches the checkout, and only deletes
# paths under ROOT.
applylog="${ROOT:?}/apply-all.log"
: > "${applylog:?}"
applyfail=""
applycount=0
applywork="${ROOT:?}/apply-work"
printf '%s\n' "checked=0" > "${ROOT:?}/applycount.out"
for apatch in "${HERE:?}/tdd/mutants/"*.patch; do
  [ -f "${apatch:?}" ] || continue
  abase=$(basename "${apatch:?}")
  applycount=$((applycount+1))
  aok=1; areason=""
  if ! grep -q '^# killer:' "${apatch:?}" 2>/dev/null; then aok=0; areason="no killer header"; fi
  if [ "$aok" = 1 ]; then
    case "${applywork:?}" in /private/tmp/fx-r5a-mutants.*) rm -rf "${applywork:?}";; *) aok=0; areason="bad work dir";; esac
  fi
  if [ "$aok" = 1 ]; then
    mkdir -p "${applywork:?}" || { aok=0; areason="mkdir failed"; }
  fi
  if [ "$aok" = 1 ]; then
    cp -R "${HERE:?}/." "${applywork:?}/" 2>/dev/null || { aok=0; areason="copy failed"; }
  fi
  if [ "$aok" = 1 ]; then
    case "${applywork:?}" in /private/tmp/fx-r5a-mutants.*) rm -rf "${applywork:?}/tdd/mutants";; *) aok=0; areason="bad work dir (mutants rm)";; esac
  fi
  if [ "$aok" = 1 ]; then
    ( cd "${applywork:?}" && perl -e 'alarm 20; exec @ARGV' patch --batch -p3 --dry-run < "${apatch:?}" ) >"${ROOT:?}/apply-dry.log" 2>&1 || { aok=0; areason="dry-run patch failed"; }
  fi
  if [ "$aok" = 1 ]; then
    ( cd "${applywork:?}" && perl -e 'alarm 20; exec @ARGV' patch --batch -p3 --verbose < "${apatch:?}" ) >"${ROOT:?}/apply-patch.log" 2>&1; arc=$?
    arej=$(find "${applywork:?}" -name '*.rej' -print 2>/dev/null | head -1)
    if [ "$arc" != 0 ] || [ -n "$arej" ]; then aok=0; areason="patch failed or .rej present";
    elif grep -q 'fuzz' "${ROOT:?}/apply-patch.log" 2>/dev/null; then aok=0; areason="patch applied with fuzz"; fi
  fi
  if [ "$aok" = 1 ]; then
    printf 'ok applies %s\n' "$abase" >> "${applylog:?}"
  else
    printf 'BADPATCH %s %s\n' "$abase" "$areason" >> "${applylog:?}"
    applyfail="${applyfail} ${abase:?}"
  fi
  printf 'checked=%s\n' "$applycount" > "${ROOT:?}/applycount.out"
done
case "${applywork:?}" in /private/tmp/fx-r5a-mutants.*) rm -rf "${applywork:?}";; esac
echo "     shipped-mutants: $(cat "${ROOT:?}/applycount.out" 2>/dev/null) bad=${applyfail}"
check "every shipped mutant applies cleanly to this tree" '[ -z "$applyfail" ] && [ "$applycount" -gt 0 ]'
check "shipped-mutants case checked at least one patch (not vacuous)" '[ "$applycount" -gt 0 ]'
# The failure above must name every unappliable patch; keep those names in
# the test output even when the case fails.
if [ -n "$applyfail" ]; then echo "     unappliable shipped mutants:${applyfail}"; fi
if [ -s "${applylog:?}" ]; then grep '^BADPATCH ' "${applylog:?}" | sed 's/^/     /' || true; fi
printf '     shipped-mutants checked=%s ls-count=%s\n' "$applycount" "$(ls "${HERE:?}/tdd/mutants/"*.patch 2>/dev/null | wc -l | tr -d ' ')"
check "shipped-mutants count equals ls of mutants dir" '[ "$applycount" = "$(ls "${HERE:?}/tdd/mutants/"*.patch 2>/dev/null | wc -l | tr -d " ")" ]'

echo "pass=$pass fail=$fail"
[ $fail = 0 ]
