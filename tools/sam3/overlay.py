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


def blur_heads(img, pose):
    """Privacy: blur every person's head (nose, eyes and ears keypoints, else the top of the box)."""
    res = pose.predict(img, imgsz=1280, conf=0.25, classes=[0], verbose=False)[0]
    if res.boxes is None or len(res.boxes) == 0:
        return
    boxes = res.boxes.xyxy.cpu().numpy()
    kps = res.keypoints.data.cpu().numpy() if res.keypoints is not None else None
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        w = x1 - x0
        pts = None
        if kps is not None:
            k = kps[i][:5]
            k = k[k[:, 2] > 0.3]
            if len(k):
                pts = k[:, :2]
        if pts is not None:
            cx, cy = pts.mean(0)
            r = max(18.0, 0.34 * w, float(np.ptp(pts[:, 0])) * 1.4)
        else:
            cx, cy = (x0 + x1) / 2, y0 + 0.12 * (y1 - y0)
            r = max(18.0, 0.36 * w)
        xa, ya = int(max(0, cx - r)), int(max(0, cy - r * 1.2))
        xb, yb = int(min(img.shape[1], cx + r)), int(min(img.shape[0], cy + r * 1.1))
        if xb - xa < 4 or yb - ya < 4:
            continue
        roi = img[ya:yb, xa:xb]
        k_ = max(15, (min(roi.shape[:2]) // 2) * 2 + 1)
        img[ya:yb, xa:xb] = cv2.GaussianBlur(roi, (k_, k_), 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("work", type=Path)
    ap.add_argument("calib", type=Path)
    ap.add_argument("scenario", type=Path)
    ap.add_argument("latency", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--blur-faces", metavar="POSE_WEIGHTS", default=None,
                    help="YOLO pose weights (e.g. yolo11s-pose.pt): blur every detected head, tracked or not")
    a = ap.parse_args()
    pose = None
    if a.blur_faces:
        from ultralytics import YOLO
        pose = YOLO(a.blur_faces)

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
    last = {}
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
        if pose is not None:
            blur_heads(img, pose)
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
                if h is None:
                    h = last.get(oid, False)        # no verdict this frame (e.g. feet cut off): hold the last one
                last[oid] = h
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
