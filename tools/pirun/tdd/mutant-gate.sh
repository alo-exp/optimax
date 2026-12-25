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
#      killers passing is SURVIVED. A killer cut off by the gate alarm is
#      TIMEOUT (counted in bad, not SURVIVED); the alarm length is
#      MUTANT_GATE_ALARM seconds (default 60) so tests can use a short alarm.
#      A killer that exits non-zero with no FAIL line and no alarm is CRASH
#      (counted in bad, not SURVIVED).
#      For every non-KILLED verdict the gate prints the last 20 lines of that
#      killer's output, each prefixed "  | ", just before the verdict line.
#   6. LEAK if any process the gate started for this patch (each killer runs in
#      its own process group; the gate records the killer pid, the group and
#      their descendants) is still alive after the killers finish. The gate
#      kills that leftover (TERM, a short wait, then KILL, group and recorded
#      pids only) before removing its copy dir. LEAK is counted in bad, so the
#      exit is non-zero even when a killer otherwise reported KILLED.
# Prints one line per patch: <verdict> <patch basename> <killer names>, then a
# final killed=N bad=N survived=N (bad counts every verdict except KILLED and
# SURVIVED; LEAK counts in bad). Exit 0 only if every patch is KILLED. Never runs test-pirun.sh and
# never touches ~/.local or real slots. Detection never scans other sessions'
# or other users' processes. bash 3.2 compatible.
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
GATE_ALARM="${MUTANT_GATE_ALARM:-60}"
case $GATE_ALARM in ''|*[!0-9]*) GATE_ALARM=60;; esac
if [ "$GATE_ALARM" -le 0 ] 2>/dev/null; then GATE_ALARM=60; fi


_gate_children() { # _gate_children PID...: print descendant pids (BFS, children first), pgrep only
  local _seen="" _frontier="" _next="" _q="" _c=""
  for _q in "$@"; do case $_q in ''|*[!0-9]*) continue;; esac; case " $_seen " in *" $_q "*) continue;; esac; _seen="$_seen $_q"; _frontier="$_frontier $_q"; done
  while [ -n "$_frontier" ]; do
    _next=""
    for _q in $_frontier; do
      for _c in $(/usr/bin/pgrep -P "$_q" 2>/dev/null); do
        case $_c in ''|*[!0-9]*) continue;; esac
        case " $_seen " in *" $_c "*) continue;; esac
        _seen="$_seen $_c"; _next="$_next $_c"; printf '%s\n' "$_c"
      done
    done
    _frontier=$_next
  done
}
_gate_group_pids() { # _gate_group_pids PGID: print live pids in process group PGID (own group only), pgrep only
  local _g=$1 _p=""
  case $_g in ''|*[!0-9]*) return 0;; esac
  for _p in $(/usr/bin/pgrep -g "$_g" 2>/dev/null); do case $_p in ''|*[!0-9]*) continue;; esac; printf '%s\n' "$_p"; done
}
_gate_kill_all() { # _gate_kill_all PIDS...: TERM, short wait, then KILL, only these pids
  local _all="$*" _p="" _i=0 _alive=""
  for _p in $_all; do kill -TERM "$_p" 2>/dev/null; done
  while [ $_i -lt 25 ]; do _alive=""; for _p in $_all; do kill -0 "$_p" 2>/dev/null && _alive="$_alive $_p"; done; [ -z "$_alive" ] && break; sleep 0.2; _i=$((_i+1)); done
  for _p in $_all; do kill -KILL "$_p" 2>/dev/null; done
  _i=0
  while [ $_i -lt 25 ]; do _alive=""; for _p in $_all; do kill -0 "$_p" 2>/dev/null && _alive="$_alive $_p"; done; [ -z "$_alive" ] && break; sleep 0.2; _i=$((_i+1)); done
}

# A gate killed mid-run (TERM, INT, HUP) must not leave its copy or the killer it
# is running: kill that killer's group and recorded pids (only pids this gate
# started), remove the copy dir, exit 128+signal.
work=; klead=; kbg=
_gate_on_signal() { # _gate_on_signal SIGNUM
  local _sn=$1 _pids=""
  trap '' TERM INT HUP
  for _g in $klead $kbg; do case $_g in ''|*[!0-9]*) continue;; esac; _pids="$_pids $_g $(_gate_group_pids "$_g") $(_gate_children "$_g")"; done
  [ -z "${_pids// /}" ] || _gate_kill_all $_pids
  case "${work:-}" in /private/tmp/fx-mutant-gate.*) rm -rf "${work:?}";; esac
  exit $((128 + _sn))
}
trap '_gate_on_signal 15' TERM
trap '_gate_on_signal 2' INT
trap '_gate_on_signal 1' HUP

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
  # 5. killers, each in its own process group so a leftover the gate started
  # can be detected and killed without scanning other sessions' processes.
  leak_pids=
  tailfile=
  if [ -z "$verdict" ]; then
    killed_v=; nothing_v=; timeout_v=; crash_v=
    for k in $killers; do
      kout="${work:?}/killer.out"
      kgrp=
      if [ -n "$TESTS_CMD" ]; then
        gcmd=("$TESTS_CMD" "$k")
      else
        gcmd=(bash "./test-fixes.sh" -k "$k")
      fi
      kpidfile="${work:?}/killer.pid"
      krcfile="${work:?}/killer.rc"
      ktmofile="${work:?}/killer.timedout"
      : > "${kpidfile:?}"; : > "${krcfile:?}"; : > "${ktmofile:?}"
      # python launcher (run in the gate copy dir): own session, forks the
      # killer into its own group, records the launcher pid and, when done,
      # the killer exit code. The gate polls the rc file, so no cross-shell
      # wait is needed. Alarm SIGKILLs the killer group at GATE_ALARM s and
      # writes the timeout marker file, so an alarm kill cannot be confused
      # with a killer that exits 137 by itself.
      ( cd "${work:?}" && python3 -I -B -c '
import os, signal, sys
pidfile, rcfile, tmofile = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    alarmsecs = int(sys.argv[4])
except Exception:
    alarmsecs = 60
if alarmsecs <= 0:
    alarmsecs = 60
os.setsid()
cmd = sys.argv[5:]
pid = os.fork()
if pid != 0:
    open(pidfile, "w").write(str(pid) + "\n")
if pid == 0:
    os.setsid()
    try:
        os.execvp(cmd[0], cmd)
    except Exception:
        os._exit(127)
_fired = [False]
def _alrm(signum, frame):
    _fired[0] = True
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        pass
signal.signal(signal.SIGALRM, _alrm)
signal.alarm(alarmsecs)
code = 124
while True:
    try:
        wpid, st = os.waitpid(pid, 0)
    except InterruptedError:
        continue
    except ChildProcessError:
        break
    if wpid == pid:
        if os.WIFEXITED(st):
            code = os.WEXITSTATUS(st)
        elif os.WIFSIGNALED(st):
            code = 128 + os.WTERMSIG(st)
        break
if _fired[0]:
    try:
        open(tmofile, "w").write("1\n")
    except Exception:
        pass
open(rcfile, "w").write(str(code) + "\n")
sys.exit(code)
' "${kpidfile:?}" "${krcfile:?}" "${ktmofile:?}" "$GATE_ALARM" "${gcmd[@]}" ) >"${kout:?}" 2>&1 &
      kbg=$!
      i=0
      while [ $i -lt 50 ]; do
        klead=$(cat "${kpidfile:?}" 2>/dev/null)
        case $klead in ''|*[!0-9]*) :;; *) break;; esac
        sleep 0.1; i=$((i+1))
      done
      case $klead in ''|*[!0-9]*) klead=$kbg;; esac
      # poll for the killer rc (launcher writes it after the killer exits)
      krc=124; i=0
      while [ $i -lt 1200 ]; do
        if [ -s "${krcfile:?}" ]; then krc=$(cat "${krcfile:?}" 2>/dev/null); break; fi
        sleep 0.1; i=$((i+1))
      done
      case $krc in ''|*[!0-9]*) krc=124;; esac
      wait "$kbg" 2>/dev/null
      # descendants of the recorded leader + live members of its group are
      # this patch's leftovers, never other sessions' processes.
      kdesc=$(_gate_children "$klead" "$kbg")
      kgrp_members=$(_gate_group_pids "$klead")
      _gm2=$(_gate_group_pids "$kbg")
      for _gp in $_gm2; do case " $kgrp_members " in *" $_gp "*) continue;; esac; kgrp_members="$kgrp_members $_gp"; done
      if [ $krc != 0 ]; then
        if [ -s "${ktmofile:?}" ]; then
          timeout_v=1
        elif grep '^FAIL ' "${kout:?}" 2>/dev/null | grep -vq 'matched nothing'; then
          killed_v=1
        elif grep -q 'matched nothing' "${kout:?}" 2>/dev/null; then
          nothing_v=1
        else
          # non-zero exit with no FAIL line and no alarm: CRASH, not a kill
          crash_v=1
        fi
      fi
      # record any still-live processes this killer left behind
      for _lp in $kdesc $kgrp_members; do
        case $_lp in ''|*[!0-9]*) continue;; esac
        kill -0 "$_lp" 2>/dev/null || continue
        case " $leak_pids " in *" $_lp "*) continue;; esac
        leak_pids="$leak_pids $_lp"
      done
      if [ -n "$kbg" ] && kill -0 "$kbg" 2>/dev/null; then
        for _lp in $(_gate_children "$kbg"); do kill -0 "$_lp" 2>/dev/null || continue; case " $leak_pids " in *" $_lp "*) continue;; esac; leak_pids="$leak_pids $_lp"; done
        case " $leak_pids " in *" $kbg "*) :;; *) leak_pids="$leak_pids $kbg";; esac
      fi
      # processes this killer's runs left behind: pids named by the case dirs
      # the killer created (siblings of $work), tied to this gate copy by argv.
      # Leftovers tied to this gate copy by argv (the case dir may already be
      # removed by cleanup, and a detached watcher setsids away from the
      # killer group, so descendants/group scans miss it). Only pids whose
      # argv names this copy's pirun.sh, plus the watcher that names the
      # leaked pirun pid, are treated as this patch's leftovers.
      for _lp in $(/usr/bin/pgrep -f "${work:?}/pirun.sh" 2>/dev/null); do
        case $_lp in ''|*[!0-9]*) continue;; esac
        kill -0 "$_lp" 2>/dev/null || continue
        case " $leak_pids " in *" $_lp "*) continue;; esac
        leak_pids="$leak_pids $_lp"
        # watcher for this pirun: argv "watch PREFIX PID ..." (python helper)
        for _wp in $(/usr/bin/pgrep -f "(^| )watch /private/tmp/pirun-case\.[^ ]+ ${_lp} [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z( |\$)" 2>/dev/null); do
          case $_wp in ''|*[!0-9]*) continue;; esac
          kill -0 "$_wp" 2>/dev/null || continue
          case " $leak_pids " in *" $_wp "*) continue;; esac
          leak_pids="$leak_pids $_wp"
        done
        for _dp in $(_gate_children "$_lp"); do
          case " $leak_pids " in *" $_dp "*) continue;; esac
          leak_pids="$leak_pids $_dp"
        done
      done
      # also: the recorded leader itself, if it outlived the wait (alarm path leaves it)
      if [ -n "$klead" ] && kill -0 "$klead" 2>/dev/null; then
        case " $leak_pids " in *" $klead "*) :;; *) leak_pids="$leak_pids $klead";; esac
      fi
    done
    if [ -n "$timeout_v" ]; then verdict=TIMEOUT;
    elif [ -n "$killed_v" ]; then verdict=KILLED;
    elif [ -n "$nothing_v" ]; then verdict=NOKILLER;
    elif [ -n "$crash_v" ]; then verdict=CRASH;
    else verdict=SURVIVED; fi
    # killer output tail for non-KILLED verdicts: the last killer's output
    # file (kout) is still in the copy dir; copy it aside before LEAK killing
    # and copy removal can touch anything.
    if [ -n "${kout:-}" ] && [ -f "${kout:?}" ]; then
      tailfile="${work:?}/killer.tail"
      tail -n 20 "${kout:?}" > "${tailfile:?}" 2>/dev/null || tailfile=
    fi
    if [ -n "$leak_pids" ]; then
      # refresh descendants of recorded leftovers once more, then kill before copy removal
      extra=$(_gate_children $leak_pids)
      for e in $extra; do case " $leak_pids " in *" $e "*) continue;; esac; leak_pids="$leak_pids $e"; done
      _gate_kill_all $leak_pids
      verdict=LEAK
    fi
  fi
  case "$verdict" in
    KILLED) killed=$((killed+1));;
    SURVIVED) survived=$((survived+1));;
    *) bad=$((bad+1));;
  esac
  if [ "$verdict" != KILLED ] && [ -n "${tailfile:-}" ] && [ -f "${tailfile:?}" ]; then
    while IFS= read -r _tl || [ -n "${_tl:-}" ]; do printf '  | %s\n' "${_tl:?}"; done < "${tailfile:?}"
  fi
  echo "$verdict $base $klist"
  case "${work:-}" in /private/tmp/fx-mutant-gate.*) rm -rf "${work:?}";; esac
  work=
  tailfile=
done
echo "killed=$killed bad=$bad survived=$survived"
[ $bad = 0 ] && [ $survived = 0 ]
