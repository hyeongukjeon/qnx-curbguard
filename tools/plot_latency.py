"""Plot CurbGuard latency results copied back from the QNX target.

Reads every lat_*.csv in a folder (columns label,seq,t_ms,track_id,hazard,lat_us),
writes a histogram PNG and a Markdown summary table.

Usage:  python tools/plot_latency.py results/ [--deadline-us 10000]
"""
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ORDER = ["idle_default", "idle_fifo", "load_fifo", "load_default"]
NAMES = {
    "idle_default": "idle, default priority",
    "idle_fifo": "idle, SCHED_FIFO 40",
    "load_default": "CPU hog on the same core, default priority",
    "load_fifo": "CPU hog on the same core, SCHED_FIFO 40",
}


def load(folder: Path):
    data = {}
    for path in sorted(folder.glob("lat_*.csv")):
        with path.open() as f:
            for row in csv.DictReader(f):
                data.setdefault(row["label"], []).append(
                    (float(row["lat_us"]) if float(row["lat_us"]) >= 0 else np.inf, row["hazard"] == "1",
                     float(row.get("ingest_late_us") or 0.0)))
    return data


def stats(values, deadline):
    v = np.asarray(values)
    return {
        "n": len(v),
        "p50": float(np.percentile(v, 50, method="nearest")),
        "p99": float(np.percentile(v, 99, method="nearest")),
        "max": float(v.max()),
        "miss": int((v > deadline).sum()),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--deadline-us", type=float, default=10000)
    ap.add_argument("-o", "--out", type=Path, default=Path("docs/latency.png"))
    a = ap.parse_args()

    data = load(a.folder)
    labels = [l for l in ORDER if l in data]
    if not labels:
        raise SystemExit(f"no lat_*.csv files in {a.folder}")

    all_us = np.concatenate([[r[0] for r in data[l]] for l in labels])
    all_us = all_us[np.isfinite(all_us)]
    lo, hi = max(1.0, all_us.min()), max(all_us.max(), a.deadline_us * 2)
    bins = np.logspace(np.log10(lo), np.log10(hi), 60)

    fig, ax = plt.subplots(figsize=(9, 5), dpi=150)
    for l in labels:
        ax.hist([r[0] for r in data[l] if np.isfinite(r[0])], bins=bins, histtype="step", linewidth=1.6,
                label=NAMES.get(l, l))
    ax.axvline(a.deadline_us, color="black", linestyle="--", linewidth=1)
    ax.text(a.deadline_us, ax.get_ylim()[1] * 0.5, f"  deadline {a.deadline_us / 1000:g} ms",
            rotation=90, va="center", fontsize=8)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("detection -> alert latency (microseconds, log scale)")
    ax.set_ylabel("events (log scale)")
    ax.set_title("CurbGuard on QNX OS 8.0: latency under CPU load")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out)
    print(f"wrote {a.out}")

    lines = ["| condition | events | p50 (us) | p99 (us) | max (us) | misses > deadline "
             "| hazard p99 (us) | VM timer lateness p99 (us) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for l in labels:
        s = stats([r[0] for r in data[l]], a.deadline_us)
        hz = [r[0] for r in data[l] if r[1]]
        hp99 = f"{np.percentile(hz, 99, method='nearest'):.0f}" if hz else "-"
        late99 = np.percentile([r[2] for r in data[l]], 99)
        und = sum(1 for r in data[l] if not np.isfinite(r[0]))
        f = lambda v: "undelivered" if not np.isfinite(v) else f"{v:.0f}"
        lines.append(f"| {NAMES.get(l, l)} | {s['n']} | {f(s['p50'])} | {f(s['p99'])} | "
                     f"{f(s['max'])} | {s['miss']}{f' ({und} undelivered)' if und else ''} | {hp99} | {late99:.0f} |")
    table = "\n".join(lines)
    (a.out.parent / "latency_table.md").write_text(table + "\n")
    print(table)


if __name__ == "__main__":
    main()
