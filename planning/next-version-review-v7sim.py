"""Monte Carlo model of the policy v7 learning rule in docs/next/architecture-and-design.md (section 4.2).

Evidence for finding H10 of the next-version review. Not repository code and not a test yet.

Model: one cell, eligible runs only, every run independently scored. The score of a run is
drawn from a fixed distribution for the rung it ran on: 5, 4, 3, or H (a hard failure: a score
of 2 or lower with cause `capability`).

Rules modelled (steps 3, 4, 5 and 8 of the v7 rule). The cost tie-break (step 7), the slow
path (step 6) and not-a-tier-problem (step 10) are left out.
  v6     up when the five-run window averages 4.5 or lower; down after five straight 5s.
  v7     as written: up at once on H; up on the window; down after `need` straight 5s;
         probation is the first `need` runs on the lower rung; a hard failure or a FULL
         five-run window at 4.5 or lower inside probation is `down_reverted`, which doubles
         `need` for the rung above (capped at 10).
  v7fix  the same, but probation lasts max(need, 5) runs, so the first full window after a
         down move can be a `down_reverted`.

Usage: python3 -I v7sim.py [cells]
"""
import random
import statistics
import sys

SCORE = {"5": 5.0, "4": 4.0, "3": 3.0, "H": 1.0}


def draw(rng, dist):
    x = rng.random()
    acc = 0.0
    for key, p in dist:
        acc += p
        if x < acc:
            return key
    return dist[-1][0]


def simulate(rule, dists, start, floor, base_need, runs, rng):
    top = len(dists) - 1
    rung = start
    window = []      # scores in the current epoch
    reverts = {}     # rung -> earlier down_reverted events from that rung
    probation = 0    # probation runs left on the current rung
    moves = {"up_hard": 0, "up_window": 0, "down": 0, "down_reverted": 0}
    on_rung = [0] * len(dists)
    below5 = 0
    for _ in range(runs):
        s = draw(rng, dists[rung])
        on_rung[rung] += 1
        if s != "5":
            below5 += 1
        window.append(s)
        in_probation = probation > 0
        if in_probation:
            probation -= 1
        full_low = len(window) >= 5 and statistics.fmean(SCORE[x] for x in window[-5:]) <= 4.5
        hard = rule != "v6" and s == "H"
        if (hard or full_low) and rung < top:
            if rule != "v6" and in_probation:
                moves["down_reverted"] += 1
                reverts[rung + 1] = reverts.get(rung + 1, 0) + 1
            elif hard:
                moves["up_hard"] += 1
            else:
                moves["up_window"] += 1
            rung += 1
            window = []
            probation = 0
            continue
        need = 5 if rule == "v6" else min(10, base_need * (2 ** reverts.get(rung, 0)))
        streak = 0
        for x in reversed(window):
            if x != "5":
                break
            streak += 1
        if streak >= need and rung > floor:
            moves["down"] += 1
            rung -= 1
            window = []
            if rule == "v7":
                probation = need
            elif rule == "v7fix":
                probation = max(need, 5)
    return moves, on_rung, below5 / runs


def run(label, dists, base_need, runs, cells, seed):
    print(f"\n== {label} | base need {base_need} | {runs} runs x {cells} cells")
    for rule in ("v6", "v7", "v7fix"):
        rng = random.Random(seed)
        total = {"up_hard": 0, "up_window": 0, "down": 0, "down_reverted": 0}
        share = [0] * len(dists)
        below5 = 0.0
        for _ in range(cells):
            moves, on_rung, b = simulate(rule, dists, len(dists) - 1, 0, base_need, runs, rng)
            for key in total:
                total[key] += moves[key]
            for i, v in enumerate(on_rung):
                share[i] += v
            below5 += b
        n = cells * runs
        print(f"  {rule:6s} moves/100={100.0 * sum(total.values()) / n:5.1f} "
              f"down/100={100.0 * total['down'] / n:5.1f} "
              f"down_reverted/100={100.0 * total['down_reverted'] / n:5.2f} "
              f"share_by_rung%={[round(100.0 * v / n, 1) for v in share]} "
              f"below5%={round(100.0 * below5 / cells, 1)}")


if __name__ == "__main__":
    cells = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    # Two adjacent rungs. Index 0 is the cheaper rung, index 1 the dearer one.
    A = [[("5", 0.50), ("4", 0.45), ("3", 0.05), ("H", 0.00)],
         [("5", 0.85), ("4", 0.15), ("3", 0.00), ("H", 0.00)]]
    B = [[("5", 0.40), ("4", 0.40), ("3", 0.15), ("H", 0.05)],
         [("5", 0.90), ("4", 0.10), ("3", 0.00), ("H", 0.00)]]
    C = [[("5", 0.85), ("4", 0.15), ("3", 0.00), ("H", 0.00)],
         [("5", 0.85), ("4", 0.15), ("3", 0.00), ("H", 0.00)]]
    for runs in (60, 300):
        for need in (3, 4, 5):
            run("A cheaper rung mediocre (50% fives, no hard failures), dearer rung 85% fives", A, need, runs, cells, 11)
        for need in (3, 5):
            run("B cheaper rung clearly worse (40% fives, 5% hard failures), dearer rung 90% fives", B, need, runs, cells, 12)
        run("C cheaper rung equally good (85% fives on both)", C, 3, runs, cells, 13)
