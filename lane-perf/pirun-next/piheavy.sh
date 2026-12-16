#!/bin/bash
# piheavy.sh CMD [ARGS...]: run CMD through the heavy-command semaphore, then exec-equivalent.
# Usage inside the sandbox: put this shim's dir first on PATH and call heavy commands by name, e.g.
#   piheavy.sh python3 -m unittest [ARGS...]
# A command is "heavy" when it matches PIHEAVYCMDS (default: "python3 -m unittest", "pytest",
# "npm test", "go test", "cargo test" as argv prefixes/substrings); any other command, and any
# command when PIHEAVY is unset/0, runs at once via the real binary.
# PIHEAVY slots (default clamp(floor(PINCPU/4),1,3); PINCPU defaults to the real core count) are taken
# from PIHEAVYDIR (default ~/.local/state/pirun/heavy, lock dirs h<n> holding the owner's pid) before
# the real command runs; the slot is freed when it exits. The real command is found via PIHEAVYREAL
# for testing (a fake), else the first matching binary on PATH excluding this shim's own dir.
# The shim waits for the child, returns its exact exit code, and forwards SIGTERM/SIGINT/SIGHUP
# to the child (its process group is not used; the child's pid is signalled directly).
case $1 in ''|-*) exec "$@";; esac
DIR=$(cd "$(dirname "$0")" && pwd)
PINCPU=${PINCPU:-$(sysctl -n hw.ncpu 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}
case $PINCPU in ''|*[!0-9]*|0) PINCPU=4;; esac
HEAVY_N=${PIHEAVY:-}
if [ -z "$HEAVY_N" ]; then HEAVY_N=$((PINCPU/4)); [ "$HEAVY_N" -lt 1 ] && HEAVY_N=1; [ "$HEAVY_N" -gt 3 ] && HEAVY_N=3; fi
case $HEAVY_N in ''|*[!0-9-]*) HEAVY_N=1;; esac
[ "$HEAVY_N" -ge 1 ] || HEAVY_N=1
line="$*"
heavy=0
case ${PIHEAVYCMDS:-} in
  '') case $line in
        *python3*-m\ unittest*|*pytest*|*"npm test"*|*"go test"*|*"cargo test"*) heavy=1;;
      esac;;
  *) for _p in $PIHEAVYCMDS; do case $line in *"$_p"*) heavy=1;; esac; done;;
esac
[ "$heavy" = 1 ] || { if [ -n "$PIHEAVYREAL" ] && [ "$1" = python3 ]; then exec "$PIHEAVYREAL" "$@"; fi; exec "$@"; }
[ "${PIHEAVY:-1}" != 0 ] || exec "$@"
HDIR=${PIHEAVYDIR:-$HOME/.local/state/pirun/heavy}
mkdir -p "$HDIR"
SLOT=
while [ -z "$SLOT" ]; do
  _i=1
  while [ $_i -le "$HEAVY_N" ]; do
    _d=$HDIR/h$_i
    if mkdir "$_d" 2>/dev/null; then echo $$ > "$_d/pid"; SLOT=$_d; break; fi
    _p=$(cat "$_d/pid" 2>/dev/null); if [ -n "$_p" ] && ! kill -0 "$_p" 2>/dev/null; then rm -rf "$_d"; fi
    _i=$((_i+1))
  done
  [ -n "$SLOT" ] || sleep "${PIWAIT:-1}"
done
CHILD=
onsig() { [ -n "$CHILD" ] && kill -"$1" "$CHILD" 2>/dev/null; exit $((128+$2)); }
trap 'onsig TERM 15' TERM; trap 'onsig INT 2' INT; trap 'onsig HUP 1' HUP
free_slot() { [ -n "$SLOT" ] && [ "$(cat "$SLOT/pid" 2>/dev/null)" = $$ ] && rm -rf "$SLOT"; }
if [ -n "$PIHEAVYREAL" ]; then "$PIHEAVYREAL" "$@" & else "$@" & fi
CHILD=$!
wait $CHILD; rc=$?
CHILD=
trap '' TERM INT HUP
free_slot
exit $rc
