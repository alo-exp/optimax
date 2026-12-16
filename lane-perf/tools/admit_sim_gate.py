# Rerun admit_sim.py with AIMD-t capped by a count gate (A6/A10). Usage: python3 -I admit_sim_gate.py admit_sim.py
import sys, importlib.util, io, contextlib
spec = importlib.util.spec_from_file_location("a", sys.argv[1]); a = importlib.util.module_from_spec(spec)
with contextlib.redirect_stdout(io.StringIO()): spec.loader.exec_module(a)
for m in (4, 5, 8, 12):
    a.MAXCAP = m
    r = [a.sim("aimd-t")[0]] + [a.sim("aimd-t", cap_true=c) for c in (4, 6)]
    print(f"count gate {m:2d}: AIMD-t no limit {r[0]:.0f} min; true cap 4 {r[1][0]:.0f} min/{r[1][1]} fails; true cap 6 {r[2][0]:.0f} min/{r[2][1]} fails")
print("fixed 12 no limit:", a.sim("fixed", fixed=12)[0])
