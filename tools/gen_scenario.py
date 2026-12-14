"""Generate a synthetic pedestrian-detection scenario for CurbGuard.

The output is a CSV with columns t_ms,track_id,x,y,speed, sampled at 10 Hz.
Geometry: the road runs along x, the curb is y = 0, the lane is y < 0, the
sidewalk is y > 0, and the crosswalk is centred on x = 0.

Pedestrians are drawn from three behaviours, all made up from a fixed random
seed (no recorded or third-party data is used):
  - walkers that stroll along the sidewalk and never approach the curb,
  - crossers that walk to the crosswalk and step into the lane,
  - "late" crossers that hurry toward the curb outside the crosswalk.

Usage:  python tools/gen_scenario.py [--seconds 60] [--peds 60] [--seed 7] [-o data/scenario.csv]
"""
import argparse
import csv
import math
import random
from pathlib import Path


def simulate(seconds: int, peds: int, seed: int):
    rng = random.Random(seed)
    rows = []
    dt = 0.1
    for track_id in range(1, peds + 1):
        kind = rng.choices(["walker", "crosser", "late"], weights=[5, 3, 2])[0]
        start = rng.uniform(0, max(1.0, seconds - 20))
        life = rng.uniform(12, 25)
        if kind == "walker":
            x, y = rng.uniform(-40, 40), rng.uniform(1.5, 6.0)
            vx, vy = rng.choice([-1, 1]) * rng.uniform(0.8, 1.5), 0.0
        elif kind == "crosser":
            x, y = rng.uniform(-3, 3), rng.uniform(5.0, 9.0)
            vx, vy = rng.uniform(-0.1, 0.1), -rng.uniform(0.9, 1.4)
        else:
            x, y = rng.uniform(-25, 25), rng.uniform(6.0, 10.0)
            vx, vy = rng.uniform(-0.3, 0.3), -rng.uniform(1.6, 2.6)
        t = start
        while t < min(start + life, seconds):
            # small lateral wobble so tracks are not perfectly straight
            x += (vx + rng.gauss(0, 0.05)) * dt
            y += (vy + rng.gauss(0, 0.03)) * dt
            if y < -3.5:              # reached the far side of the lane
                break
            speed = math.hypot(vx, vy)
            rows.append((int(round(t * 1000 / 100)) * 100, track_id,
                         round(x, 2), round(y, 2), round(speed, 2)))
            t += dt
    rows.sort(key=lambda r: (r[0], r[1]))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--peds", type=int, default=60)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("-o", "--out", default="data/scenario.csv")
    a = ap.parse_args()

    rows = simulate(a.seconds, a.peds, a.seed)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["t_ms", "track_id", "x", "y", "speed"])
        w.writerows(rows)
    print(f"wrote {len(rows)} detections for {a.peds} pedestrians to {out}")


if __name__ == "__main__":
    main()
