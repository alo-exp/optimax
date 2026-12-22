#!/bin/bash
# STUB for TDD red (cycle 2): replaced by the real gate in the green step.
set -u
for a in "$@"; do
  case $a in
    --tests) ;;
    --tests=*) ;;
    *.patch) echo "KILLED $(basename "${a:?}") t_stub_killer";;
  esac
done
echo "killed=1 bad=0 survived=0"
exit 0
