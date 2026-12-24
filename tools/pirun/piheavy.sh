#!/bin/bash
# piheavy.sh CMD [ARGS...]: run CMD through the heavy-command semaphore, then exec-equivalent.
# Usage inside the sandbox: put this shim's dir first on PATH and call heavy commands by name, e.g.
#   piheavy.sh python3 -m unittest [ARGS...]
# A command is "heavy" when it matches PIHEAVYCMDS (default: "python3 -m unittest", "pytest",
# "npm test", "go test", "cargo test" as argv prefixes/substrings); any other command, and any
# command when PIHEAVY is unset/0, runs at once via the real binary.
# PIHEAVYCMDS is a list of phrases separated by commas or newlines. Spaces stay inside a
# phrase (leading/trailing blanks trimmed, empty phrases ignored); glob characters are
# matched literally. A list of only empty phrases matches nothing (it does not fall back
# to the defaults).
# PIHEAVY slots (default clamp(floor(PINCPU/4),1,3); PINCPU defaults to the real core count) are taken
# from PIHEAVYDIR (default ~/.local/state/pirun/heavy, lock dirs h<n> holding the owner's pid) before
# the real command runs; the slot is freed when it exits. The real command is found via PIHEAVYREAL
# for testing (a fake), else the first matching binary on PATH excluding this shim's own dir.
# The shim waits for the child, returns its exact exit code, and forwards SIGTERM/SIGINT/SIGHUP
# to the child (its process group is not used; the child's pid is signalled directly).
# Any other signal takes its default action: the shim dies and the child is not signalled.
# A slot dir h<n> whose owner died is reclaimed by reap() (pid_gone on the pid file, under
# the .reap.<name> guard; a pidless dir only once older than PISLOTGRACE).
# As a PATH shim (A19): called through a link named python3, pytest, npm, go or cargo in pirun's shim dir, the command
# is "<that name> ARGS...", and the real binary is the first one on PATH outside the shim dir. PIHEAVY_HELD=1 (set for
# the child) lets a nested heavy command run inside its parent's slot. The wait is bounded by PIHEAVYWAIT (default
# 600) s, then exit 75 "heavy queue full: push the branch for CI". A slot dir that cannot be created runs the command
# at once (a sandbox that denies it must never block a lane's focused test).
# With no args, or a dash-first first arg, it prints a usage line
# (usage: piheavy.sh CMD [ARGS...]) on stderr and exits 2 at once, before
# any slot work. A signal during the slot wait is handled at once: the wait
# sleep is interruptible (sleep & wait), so TERM/INT/HUP run the trap
# immediately instead of after the current PIWAIT_STEP elapses.
exec_or_exit() { # exec_or_exit CMD...: exec CMD; on failure exit 126/127 as the shell gives, never fall through
  exec "$@"; _erc=$?; exit $_erc
}
ME=$(basename "$0"); DIR=$(cd "$(dirname "$0")" && pwd)
if [ "$ME" != piheavy.sh ]; then
  REAL=
  IFS=: read -r -a _pp <<< "$PATH"
  for _d in "${_pp[@]}"; do
    [ -n "$_d" ] || continue; _dd=$(cd "$_d" 2>/dev/null && pwd) || continue
    [ "$_dd" = "$DIR" ] && continue
    [ -x "$_d/$ME" ] && [ ! -d "$_d/$ME" ] || continue
    _cand=$_d/$ME; _seen=0; _tgt=
    while [ -L "$_cand" ]; do
      [ "$_seen" -lt 20 ] || break
      _tgt=$(readlink "$_cand" 2>/dev/null) || break
      [ -n "$_tgt" ] || break
      case $_tgt in /*) _cand=$_tgt;; *) _cand=$(dirname "$_cand")/$_tgt;; esac
      _seen=$((_seen+1))
    done
    case $(basename "$_cand") in piheavy.sh) continue;; esac
    REAL=$_d/$ME; break
  done
  [ -n "$REAL" ] || { echo "piheavy: $ME not found on PATH" >&2; exit 127; }
  set -- "$REAL" "$@"; NAME=$ME
else
  if [ $# -eq 0 ]; then echo "usage: piheavy.sh CMD [ARGS...]" >&2; exit 2; fi
  case $1 in -*) echo "usage: piheavy.sh CMD [ARGS...]" >&2; exit 2;; esac
  NAME=$(basename "$1")
fi
PINCPU=${PINCPU:-$(sysctl -n hw.ncpu 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}
case $PINCPU in ''|*[!0-9]*|0) PINCPU=4;; esac
eval "PINCPU=\$((10#\$PINCPU))"
HEAVY_N=${PIHEAVY:-}
if [ -z "$HEAVY_N" ]; then HEAVY_N=$((PINCPU/4)); [ "$HEAVY_N" -lt 1 ] && HEAVY_N=1; [ "$HEAVY_N" -gt 3 ] && HEAVY_N=3; fi
case $HEAVY_N in ''|*[!0-9-]*) HEAVY_N=1;; esac
case $HEAVY_N in *[!0-9-]|'') :;; *) eval "HEAVY_N=\$((10#\$HEAVY_N))";; esac
[ "$HEAVY_N" -ge 1 ] || HEAVY_N=1
line="$NAME ${*:2}"
heavy=0
case ${PIHEAVYCMDS:-} in
  '') case $line in
        *python3*-m\ unittest*|*pytest*|*"npm test"*|*"go test"*|*"cargo test"*) heavy=1;;
      esac;;
  *) _list=$(printf '%s' "$PIHEAVYCMDS" | tr ',' '\n'; printf '\n')
     while IFS= read -r _p || [ -n "$_p" ]; do
       _p=$(printf '%s' "$_p" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
       [ -n "$_p" ] || continue
       case $line in *"$_p"*) heavy=1;; esac
     done <<< "$_list";;
esac
[ "$heavy" = 1 ] || { if [ -n "$PIHEAVYREAL" ] && [ "$1" = python3 ]; then exec_or_exit "$PIHEAVYREAL" "${@:2}"; fi; exec_or_exit "$@"; }
[ "${PIHEAVY:-1}" != 0 ] || exec_or_exit "$@"
[ "${PIHEAVY_HELD:-}" = 1 ] && exec_or_exit "$@"
PISLOTGRACE=${PISLOTGRACE:-5}
case $PISLOTGRACE in ''|*[!0-9]*) PISLOTGRACE=5;; *) eval "PISLOTGRACE=\$((10#\$PISLOTGRACE))";; esac
pid_gone() { # pid_gone PID: true only on ESRCH ("No such process"); EPERM etc means alive
  local _m; case $1 in ''|*[!0-9]*) return 0;; esac
  _m=$(LC_ALL=C kill -0 "$1" 2>&1) && return 1
  case $_m in *"No such process"*) return 0;; *) return 1;; esac
}
dir_old() { # dir_old DIR SECS: true when DIR mtime is older than SECS (Linux stat -c %Y, macOS stat -f %m)
  local _mt _now; _mt=$(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null); _now=$(date +%s)
  case $_mt in ''|*[!0-9-]*) return 1;; esac; [ $((_now-_mt)) -gt "$2" ]
}
reap() { # reap DIR: decide maybe-stale from DIR/pid, then under guard DIR/.reap.<name> re-read and remove only if still stale
  local _d=$1 _g _p
  [ -d "$_d" ] || return 0
  _p=$(cat "$_d/pid" 2>/dev/null)
  case $_p in
    ''|*[!0-9]*) dir_old "$_d" "$PISLOTGRACE" || return 0 ;;
    *) pid_gone "$_p" || return 0 ;;
  esac
  _g="$(dirname "$_d")/.reap.$(basename "$_d")"
  if ! mkdir "$_g" 2>/dev/null; then
    dir_old "$_g" "$PISLOTGRACE" && rmdir "$_g" 2>/dev/null
    return 0
  fi
  _p=$(cat "$_d/pid" 2>/dev/null)
  case $_p in
    ''|*[!0-9]*) dir_old "$_d" "$PISLOTGRACE" && rm -rf "$_d" ;;
    *) pid_gone "$_p" && rm -rf "$_d" ;;
  esac
  rmdir "$_g" 2>/dev/null
  return 0
}
CHILD=
SLOT=
WAITSLEEP=
free_slot() { [ -n "$SLOT" ] && [ "$(cat "$SLOT/pid" 2>/dev/null)" = $$ ] && rm -rf "$SLOT"; }
onsig() {
  local _c=${CHILD:-$!} _cr=0 _i=0
  # a slot-wait sleep (WAITSLEEP) is not CHILD: kill it so it cannot outlive
  # the shim, and never signal or wait on it as the heavy child. In the
  # spawn gap $! is the heavy child (CHILD not yet assigned), not the wait
  # sleep, which only exists during the slot wait when CHILD is empty and
  # WAITSLEEP names it -- exclude that pid from the child fallback.
  if [ -n "${WAITSLEEP:-}" ]; then
    case $_c in "$WAITSLEEP") _c=;; esac
    kill "${WAITSLEEP:?}" 2>/dev/null; WAITSLEEP=
  fi
  if [ -n "$_c" ]; then
    case $_c in *[!0-9]*) _c=;; esac
  fi
  if [ -n "$_c" ]; then
    kill -"$1" "$_c" 2>/dev/null
    while kill -0 "$_c" 2>/dev/null && [ "$_i" -lt 50 ]; do sleep 0.2; _i=$((_i+1)); done
    kill -9 "$_c" 2>/dev/null
    wait "$_c" 2>/dev/null; _cr=$?
  fi
  free_slot
  exit $((128+$2))
}
trap 'onsig TERM 15' TERM; trap 'onsig INT 2' INT; trap 'onsig HUP 1' HUP
HDIR=${PIHEAVYDIR:-$HOME/.local/state/pirun/heavy}
mkdir -p "$HDIR" 2>/dev/null && [ -d "$HDIR" ] && [ -w "$HDIR" ] || exec_or_exit "$@"
SLOT= WAITED=0 MAXW=${PIHEAVYWAIT:-600}
case $MAXW in ''|*[!0-9]*) MAXW=600;; esac
PIWAIT_STEP=${PIWAIT:-1}; case $PIWAIT_STEP in ''|*[!0-9]*) PIWAIT_STEP=1;; *) eval "PIWAIT_STEP=\$((10#\$PIWAIT_STEP))"; [ "$PIWAIT_STEP" -ge 1 ] || PIWAIT_STEP=1;; esac
while [ -z "$SLOT" ]; do
  _i=1
  while [ $_i -le "$HEAVY_N" ]; do
    _d=$HDIR/h$_i
    if mkdir "$_d" 2>/dev/null; then echo $$ > "$_d/pid"; SLOT=$_d; break; fi
    reap "$_d"
    _i=$((_i+1))
  done
  [ -n "$SLOT" ] && break
  if [ "$WAITED" -ge "$MAXW" ]; then echo "heavy queue full after ${WAITED}s: run only the focused tests for your change, and push the branch for CI to run the full suite" >&2; exit 75; fi
  sleep "$PIWAIT_STEP" & WAITSLEEP=$!; wait "$WAITSLEEP" 2>/dev/null; WAITSLEEP=; WAITED=$((WAITED+PIWAIT_STEP))
done
export PIHEAVY_HELD=1
if [ -n "$PIHEAVYREAL" ]; then "$PIHEAVYREAL" "${@:2}" & else "$@" & fi
CHILD=$!
wait $CHILD; rc=$?
CHILD=
trap '' TERM INT HUP
free_slot
exit $rc
