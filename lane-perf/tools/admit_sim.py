#!/usr/bin/env python3
"""admit_sim.py: replay rung 9 of the 0.7.6 ladder (measured reviewer/verifier minutes per part) under
(a) fixed caps and (b) AIMD admission: cap starts at 3, +1 after each lane that finishes cleanly,
halved (floor 1) when a lane hits a capacity error. A capacity error is modelled as: a lane started while
CAP_TRUE or more lanes are working (not counting ones that are failing) fails after FAIL_MIN minutes and is requeued (CAP_TRUE=None: no limit,
which is what the Claude route showed on 2026-12-16: 497 Fable calls OK, no 429/503).
Each part is reviewer then verifier, each phase holding one slot. AIMD-t grows the cap by 1 per STEP_MIN error-free minutes
instead of per finished lane. Prints wall minutes per policy."""
import heapq

PARTS = {"P1": (78, 6), "P2a": (78, 6), "P2b": (77, 13), "P3": (84, 31), "P4a1": (50, 3), "P4a2": (59, 19),
         "P4b": (64, 7), "P5": (61, 2), "PXa": (53, 4), "PXb": (40, 10)}
FAIL_MIN = 3
STEP_MIN, MAXCAP = 5, 12


def sim(policy, cap_true=None, start_cap=3, fixed=None):
    queue = [(p, 0) for p in PARTS]          # (part, phase)
    running = []                              # heap of (end, part, phase, failed)
    t, cap, fails = 0.0, (fixed or start_cap), 0
    last = 0.0                                # aimd-t: +1 per STEP_MIN minutes with no capacity error, up to MAXCAP
    while queue or running:
        if policy == "aimd-t" and t - last >= STEP_MIN:
            cap = min(MAXCAP, cap + int((t - last) // STEP_MIN)); last = t
        while queue and len(running) < cap:
            p, ph = queue.pop(0)
            failed = cap_true is not None and sum(1 for r in running if not r[3]) >= cap_true
            dur = FAIL_MIN if failed else PARTS[p][ph]
            heapq.heappush(running, (t + dur, p, ph, failed))
        if policy == "aimd-t" and queue and running[0][0] > last + STEP_MIN:
            t = last + STEP_MIN; continue     # a waiting lane re-checks the cap; no lane ended yet
        t, p, ph, failed = heapq.heappop(running)
        if failed:
            fails += 1
            queue.insert(0, (p, ph))
            if policy in ("aimd", "aimd-t"): cap = max(1, cap // 2); last = t
            continue
        if ph == 0: queue.insert(0, (p, 1))   # verifier goes next, as soon as its reviewer ends
        if policy == "aimd": cap += 1
    return round(t), fails


if __name__ == "__main__":
    print("measured actual rung 9 wall time: 220 min (cap 3)")
    for c in (3, 4, 6, 10):
        print("fixed cap %-2d  no limit: %4d min" % (c, sim("fixed", fixed=c)[0]))
    print("AIMD from 3   no limit: %4d min" % sim("aimd")[0])
    print("AIMD-t from 3 no limit: %4d min" % sim("aimd-t")[0])
    for ct in (4, 6):
        for c in (3, 6, 10):
            w, f = sim("fixed", cap_true=ct, fixed=c)
            print("fixed cap %-2d  true capacity %d: %4d min, %d capacity failures" % (c, ct, w, f))
        w, f = sim("aimd", cap_true=ct)
        print("AIMD from 3   true capacity %d: %4d min, %d capacity failures" % (ct, w, f))
        w, f = sim("aimd-t", cap_true=ct)
        print("AIMD-t from 3 true capacity %d: %4d min, %d capacity failures" % (ct, w, f))
