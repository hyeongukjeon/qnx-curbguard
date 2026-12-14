"""Render the SAM 3 clip with CurbGuard's verdicts drawn on it.

Each tracked person gets their SAM 3 mask, foot point and id. The colour comes
from the QNX run, not from Python: a person is red while fusiond on QNX
flagged them as a hazard (lat_sam3.csv from sensord, hazard column), cyan
otherwise. The curb line from the ground calibration is drawn too.

Usage:
  python tools/sam3/overlay.py VIDEO work/l01 tools/sam3/calib_l01.json \
      data/scenario_sam3.csv results/lat_sam3.csv -o video/render/sam3_overlay.mp4
"""
import argparse
import csv
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

RED = (77, 46, 255)       # BGR
CYAN = (255, 227, 63)
AMBER = (75, 194, 255)
INK = (13, 5, 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("work", type=Path)
    ap.add_argument("calib", type=Path)
    ap.add_argument("scenario", type=Path)
    ap.add_argument("latency", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=30)
    a = ap.parse_args()

    meta = json.loads((a.work / "meta.json").read_text())
    ids = json.loads((a.work / "ids.json").read_text())
    cal = json.loads(a.calib.read_text())
    sx = 1920 / meta["width"]

    # hazard verdicts from QNX: sensord seq = row index in the scenario CSV
    scen = list(csv.DictReader(a.scenario.open()))
    lat = {int(r["seq"]): r for r in csv.DictReader(a.latency.open())}
    hazard = {}                                    # (t_ms, track) -> bool
    t_max = 0
    for i, r in enumerate(scen):
        key = (int(r["t_ms"]), int(r["track_id"]))
        hazard[key] = lat.get(i, {}).get("hazard") == "1"
        t_max = max(t_max, int(r["t_ms"]))
    first_flag = {}
    for (t, tid), h in sorted(hazard.items()):
        if h and tid not in first_flag:
            first_flag[tid] = t

    dur = t_max / 1000 + 0.1
    cmd = ["ffmpeg", "-v", "error", "-ss", str(meta["start"]), "-t", f"{dur:.2f}", "-i", a.video,
           "-vf", f"fps={a.fps},scale=1920:1080", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    src = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1920x1080",
                            "-r", str(a.fps), "-i", "-", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
                            "-pix_fmt", "yuv420p", str(a.out)], stdin=subprocess.PIPE)

    curb = np.float32(cal["image"][:2]) * sx
    d = curb[1] - curb[0]
    p0 = curb[0] - d * 0.25
    p1 = curb[0] + d * 1.25
    n = 1920 * 1080 * 3
    fi = 0
    while True:
        buf = src.stdout.read(n)
        if len(buf) < n:
            break
        img = np.frombuffer(buf, np.uint8).reshape(1080, 1920, 3).copy()
        t = fi / a.fps
        k = min(int(round(t * meta["fps"])), int(t_max / 100))
        t_ms = k * 100
        lab_path = a.work / "labels" / f"l_{k:04d}.png"
        lab = cv2.imread(str(lab_path), cv2.IMREAD_GRAYSCALE)
        lab = cv2.resize(lab, (1920, 1080), interpolation=cv2.INTER_NEAREST) if lab is not None else None
        dim = (img * 0.62).astype(np.uint8)
        out = dim.copy()
        # curb line
        cv2.line(out, tuple(map(int, p0)), tuple(map(int, p1)), CYAN, 3, cv2.LINE_AA)
        cv2.putText(out, "CURB  y = 0", (int(curb[1][0]) + 14, int(curb[1][1]) - 10), cv2.FONT_HERSHEY_DUPLEX, 0.7, CYAN, 1, cv2.LINE_AA)
        if lab is not None:
            for li, oid in enumerate(ids, start=1):
                m = lab == li
                if m.sum() < 40:
                    continue
                h = hazard.get((t_ms, oid))
                col = RED if h else CYAN
                tint = np.array(col, np.float32)
                out[m] = (out[m] * 0.35 + tint * 0.65).astype(np.uint8)
                cnts, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                cv2.drawContours(out, cnts, -1, col, 2, cv2.LINE_AA)
                ys, xs = np.nonzero(m)
                x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
                if h:
                    L = 18
                    for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                        cv2.line(out, (cx, cy), (cx + dx * L, cy), RED, 3); cv2.line(out, (cx, cy), (cx, cy + dy * L), RED, 3)
                label = f"#{oid}  HAZARD" if h else f"#{oid}"
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_DUPLEX, 0.75, 1)
                ty = max(y0 - 12, 30)
                cv2.rectangle(out, (x0 - 2, ty - th - 8), (x0 + tw + 10, ty + 6), INK, -1)
                cv2.rectangle(out, (x0 - 2, ty - th - 8), (x0 + tw + 10, ty + 6), col, 1)
                cv2.putText(out, label, (x0 + 4, ty), cv2.FONT_HERSHEY_DUPLEX, 0.75, col, 1, cv2.LINE_AA)
                fx = int(np.median(xs[ys >= y1 - 4])); fy = int(y1)
                cv2.circle(out, (fx, fy), 7, col, -1, cv2.LINE_AA)
        enc.stdin.write(out.tobytes())
        fi += 1
    enc.stdin.close(); enc.wait(); src.wait()
    print(f"wrote {fi} frames -> {a.out}; first hazard frame per track (ms): {first_flag}")


if __name__ == "__main__":
    main()
