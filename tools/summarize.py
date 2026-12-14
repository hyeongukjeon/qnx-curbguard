"""Summarise the latency CSVs from the QNX target into results/summary.json
(and results/sam3_summary.json when lat_sam3.csv and the SAM 3 scenario exist).

Usage:  python tools/summarize.py results/ [--deadline-us 10000]
"""
import argparse
import csv
import json
import math
from pathlib import Path

ORDER = [("idle_default", "Idle, normal priority (RR 10)"), ("idle_fifo", "Idle, SCHED_FIFO 40"),
         ("load_fifo", "CPU hog, SCHED_FIFO 40"), ("load_default", "CPU hog, normal priority (RR 10)")]


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(round((len(v) - 1) * q)))]


def fmt_us(us):
    if math.isinf(us):
        return "never"
    if us >= 1e6:
        return f"{us / 1e6:.1f} s"
    if us >= 1e3:
        return f"{us / 1e3:.2f} ms"
    return f"{us:.0f} us"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--deadline-us", type=float, default=10000)
    a = ap.parse_args()
    rows = []
    events = 0
    for label, name in ORDER:
        p = a.folder / f"lat_{label}.csv"
        if not p.exists():
            continue
        lat = []
        undelivered = 0
        late = []
        for r in csv.DictReader(p.open()):
            v = float(r["lat_us"])
            if v < 0:
                undelivered += 1
                v = math.inf
            lat.append(v)
            late.append(float(r.get("ingest_late_us") or 0))
        events = len(lat)
        miss = sum(1 for v in lat if v > a.deadline_us)
        p99 = pct(lat, 0.99)
        rows.append({
            "label": label, "name": name, "n": len(lat), "p50_us": pct(lat, 0.5), "p99_us": p99,
            "max_us": max(lat), "misses": miss, "undelivered": undelivered,
            "timer_late_p99_us": pct(late, 0.99),
            "p99_txt": fmt_us(p99) if not math.isinf(p99) else "never",
            "miss_txt": f"{miss:,} missed" if miss else "0 missed",
        })
    for r in rows:   # json has no infinity
        for k in ("p50_us", "p99_us", "max_us"):
            if math.isinf(r[k]):
                r[k] = 1e12
    out = {"deadline_us": a.deadline_us, "events": events, "rows": rows}
    (a.folder / "summary.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))

    sam_lat = a.folder / "lat_sam3.csv"
    scen = a.folder.parent / "data" / "scenario_sam3.csv"
    if sam_lat.exists() and scen.exists():
        s = list(csv.DictReader(scen.open()))
        l = {int(r["seq"]): r for r in csv.DictReader(sam_lat.open())}
        flagged = {s[i]["track_id"] for i in l if l[i]["hazard"] == "1"}
        lats = [float(r["lat_us"]) for r in l.values() if float(r["lat_us"]) >= 0]
        sam = {"tracks": len({r["track_id"] for r in s}), "detections": len(s),
               "hazards": sum(1 for r in l.values() if r["hazard"] == "1"),
               "people_flagged": len(flagged), "max_ms": max(lats) / 1000 if lats else 0}
        (a.folder / "sam3_summary.json").write_text(json.dumps(sam, indent=1))
        print(sam)


if __name__ == "__main__":
    main()
