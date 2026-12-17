#!/bin/bash
# stub for red only
newcase() { C=$(pwd -P); pass=0; fail=0; return 0; }
check() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 :: $2"; fi; }
