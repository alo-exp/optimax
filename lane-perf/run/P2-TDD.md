# P2 TDD log: CPU-aware admission (V5 count gate, load gate, heavy semaphore)

Repo: /Users/shafqat/projects/optimax/lane-perf/pirun-next (its own git repo)
Start commit: 15fe8d6 "docs: usage for holds" (63 checks, pass=63 fail=0 baseline verified in P1 run)
Command for every run: `PATH=$PWD/testbin:$PATH ./test-pirun.sh` in pirun-next.
Never read real load/core count in tests: all new checks inject PINCPU and PILOADCMD ("load1 idle_cores"
from a temp file via `cat`). The real source (sysctl/getloadavg) is only the production default in pirun.sh.
No pre-existing check was changed, loosened, deleted or reordered: `git diff 15fe8d6 HEAD -- test-pirun.sh`
has 0 removed lines (additions only, verified below). Original 63 checks keep their order; new checks append.

## Cycle 1: default PICAP = clamp(floor(PINCPU/2),2,6); explicit PICAP wins; PICAP>PINCPU warns
Test commit: 23154b1 "test: default PICAP from PINCPU, explicit wins, PICAP>PINCPU warns"
Fix commit:  c3cd6b4 "fix: default PICAP clamp(floor(PINCPU/2),2,6), warn if PICAP>PINCPU"
Checks (16): cpu cap: cpu2wait/cpu2take (PINCPU=2, PICAP unset -> cap 2), cpu10wait/cpu10take
 (PINCPU=10 -> cap 5), cpu20wait/cpu20take (PINCPU=20 -> cap 6), explhi/explhiwait (PINCPU=4 PICAP=3),
 expllow (PINCPU=20 PICAP=2), explicit-no-warning, PICAP>PINCPU warning.
Red (before any pirun.sh change), verbatim excerpt:
    FAIL cpu cap: cpu2wait waits while 2 slots held (PINCPU=2 PICAP=UNSET) :: [ $_took = no ] && [ $_rc = 0 ]
    FAIL cpu cap: cpu10take takes s5 promptly (PINCPU=10 PICAP=UNSET) :: ...
    FAIL cpu cap: PICAP above PINCPU logs warning in .model and still runs :: ...
    pass=72 fail=7
Green: `pass=79 fail=0` (all 16 cpu-cap checks ok).

## Cycle 2: load gate (load1 > PILOADMAX, default PINCPU; "load hold"; no try used)
Test commit: e827c23 "test: load gate waits before slot, logs load hold, uses no try"
Fix commit:  f6ea760 "fix: load gate waits before slot while load1>PILOADMAX, logs load hold"
Checks (6): load gate: loaddflt/loadmax logs load hold before taking any slot; runs after fake load
 drops, one try, no try used by the wait; load hold line names load hold; load equal to PILOADMAX
 does not hold (strict >).
Red, verbatim excerpt:
    FAIL load gate: loaddflt logs load hold before taking any slot :: [ "no" = yes ]
    FAIL load gate: loadmax logs load hold before taking any slot :: [ "no" = yes ]
    FAIL load gate: load hold line names load hold :: grep -q "load hold" $T/loaddflt.model && ...
    pass=82 fail=3
Green: `pass=85 fail=0`.

## Cycle 3: free-core floor (idle_cores < PIFREECORES, default 2)
Test commit: 17fe30b "test: free-core floor holds while idle_cores<PIFREECORES (default 2)"
Fix commit:  92584e6 "fix: free-core floor in load gate (idle<PIFREECORES default 2)"
Checks (3): free cores: freedef holds while idle=1 (< PIFREECORES=UNSET=default 2) then runs, tries=1;
 free3 holds while idle=2 (< PIFREECORES=3); idle equal to PIFREECORES does not hold.
Red, verbatim excerpt:
    FAIL free cores: freedef holds while idle=1 (< PIFREECORES=UNSET) then runs, tries=1 :: [ "no" = yes ] && ...
    FAIL free cores: free3 holds while idle=2 (< PIFREECORES=3) then runs, tries=1 :: [ "no" = yes ] && ...
    pass=86 fail=2
Green: `pass=88 fail=0` (first fix run showed one unrelated flaky pre-existing
"capacity budget: capped hold ... held_secs -le 1" fail under heavy machine load from other lanes;
immediate reruns passed; no bound was changed).
Note: the first C5 test draft used `for v in ...; do ... || exit 1; done` inside the check's eval,
which exited the whole suite shell; that draft was corrected to a grep chain BEFORE its commit
(it was never committed), so no committed check was altered after the fact.

## Cycle 4: heavy shim (PIHEAVY=1 serialises, non-heavy at once, exit code, SIGTERM)
Test commit: 84083db "test: heavy shim serialises heavy commands, forwards exit and SIGTERM"
Fix commit:  5fcae76 "fix: heavy shim piheavy.sh semaphore, exit code and SIGTERM forwarding"
New files: piheavy.sh (the shim, in the repo root); testbin/ unchanged (fakes are generated in the
test temp dir $T: fakepython3/fakeecho, like the existing fakepi.sh, so nothing real is read).
Checks (6): heavy shim: exists and is executable; PIHEAVY=1 serialises two concurrent
 python3 -m unittest calls (only 1 started after 3 s); non-heavy command runs at once while heavy
 is busy; heavy intervals do not overlap in the log; returns the real exit code (7); SIGTERM to
 the shim reaches the child.
Red, verbatim excerpt:
    FAIL heavy shim: PIHEAVY=1 serialises two concurrent python3 -m unittest calls :: [ "0" = 1 ] && ...
    FAIL heavy shim: returns the real exit code :: [ $_rc7 = 7 ]
    pass=89 fail=5
Green: `pass=94 fail=0`.

## Cycle 5: usage comment for PINCPU, PILOADCMD, PILOADMAX, PIFREECORES, PIHEAVY and the shim
Test commit: 9ac8736 "test: usage comment documents CPU admission vars and heavy shim"
Fix commit:  d241e27 "docs: usage comment for PINCPU/PILOADCMD/PILOADMAX/PIFREECORES/PIHEAVY and piheavy.sh"
Checks (2): usage: documents PINCPU PILOADCMD PILOADMAX PIFREECORES PIHEAVY and piheavy.sh;
 usage: usage() text itself mentions the CPU vars.
Red, verbatim excerpt:
    FAIL usage: documents PINCPU PILOADCMD PILOADMAX PIFREECORES PIHEAVY and piheavy.sh :: grep -q PINCPU "$R" && ...
    FAIL usage: usage() text itself mentions the CPU vars :: grep -q PINCPU "$R" && ...
    pass=94 fail=2
Green: `pass=96 fail=0`.

## Final state
- `PATH=$PWD/testbin:$PATH ./test-pirun.sh` -> pass=96 fail=0 (63 original + 33 new: 16 cpu-cap,
  6 load-gate, 3 free-cores, 6 heavy-shim, 2 usage).
- `git diff 15fe8d6 HEAD -- test-pirun.sh | grep -E '^-' | grep -v '^---' | wc -l` -> 0 (additions only).
- Flakiness: one pre-existing capacity-budget bound failed once under unrelated machine overload
  (other lanes on this Mac); reruns passed. No existing bound was changed.
- Left: nothing in cycles 1-5. AIMD (per-pool) is a separate V5 item, not part of this card.
