"""Turn SAM 3 tracks into a CurbGuard scenario CSV (t_ms,track_id,x,y,speed).

Steps:
 1. (optional, --stabilize) Register each frame to frame 0 with ORB features
    on the background (people masked out) and a RANSAC homography. Our clip
    was filmed while walking along the sidewalk, parallel to the curb, so we
    use camera-relative coordinates instead: the distance to the curb (y),
    which the hazard rule depends on, stays correct.
 2. Ground plane: four points picked in frame 0 (calib.json) map image pixels
    to road metres, with the road axis as x, the curb as y = 0 and the lane as y < 0.
 3. Smooth each track a little, compute speed, and write 10 Hz rows.

Usage:  python tools/sam3/to_scenario.py work/l01 tools/sam3/calib_l01.json -o data/scenario_sam3.csv
calib.json: {"image": [[u,v] x4], "ground": [[x,y] x4], "note": "..."}
The calibration is approximate (no surveyed points); it is good to roughly half a metre.
"""
import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np


def register(frames_dir, labels_dir, n):
    orb = cv2.ORB_create(3000)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    ref = cv2.imread(str(frames_dir / "f_0000.jpg"), cv2.IMREAD_GRAYSCALE)
    ref_lab = cv2.imread(str(labels_dir / "l_0000.png"), cv2.IMREAD_GRAYSCALE)
    k0, d0 = orb.detectAndCompute(ref, ((ref_lab == 0) * 255).astype(np.uint8))
    Hs = [np.eye(3)]
    for i in range(1, n):
        img = cv2.imread(str(frames_dir / f"f_{i:04d}.jpg"), cv2.IMREAD_GRAYSCALE)
        lab_path = labels_dir / f"l_{i:04d}.png"
        lab = cv2.imread(str(lab_path), cv2.IMREAD_GRAYSCALE) if lab_path.exists() else np.zeros_like(img)
        k1, d1 = orb.detectAndCompute(img, ((lab == 0) * 255).astype(np.uint8))
        H = Hs[-1]
        if d1 is not None and len(k1) > 20:
            m = sorted(bf.match(d1, d0), key=lambda x: x.distance)[:800]
            if len(m) >= 12:
                src = np.float32([k1[x.queryIdx].pt for x in m])
                dst = np.float32([k0[x.trainIdx].pt for x in m])
                Hc, inl = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
                if Hc is not None and inl.sum() >= 12:
                    H = Hc
        Hs.append(H)
    return Hs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work", type=Path)
    ap.add_argument("calib", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--x-offset", type=float, default=0.0, help="shift so the zone centre is x = 0")
    ap.add_argument("--stabilize", action="store_true",
                    help="register frames to frame 0 (only for a camera that pans or shakes in place; "
                         "for a camera walking parallel to the curb, camera-relative coordinates are better)")
    ap.add_argument("--v-min", type=float, default=300, help="ignore feet above this image row (near the horizon)")
    ap.add_argument("--edge", type=float, default=6, help="ignore feet within this many px of the bottom edge")
    ap.add_argument("--max-speed", type=float, default=4.0, help="drop samples faster than this (m/s)")
    ap.add_argument("--t-max-ms", type=int, default=None,
                    help="keep only frames up to this time (e.g. before the camera turns)")
    a = ap.parse_args()

    meta = json.loads((a.work / "meta.json").read_text())
    rows = list(csv.DictReader((a.work / "tracks.csv").open()))
    rows = [r for r in rows
            if a.v_min <= float(r["foot_v"]) <= meta["height"] - 1 - a.edge
            and (a.t_max_ms is None or int(r["t_ms"]) <= a.t_max_ms)]
    n = len(list((a.work / "frames").glob("f_*.jpg")))
    Hs = register(a.work / "frames", a.work / "labels", n) if a.stabilize else [np.eye(3)] * n
    np.save(a.work / "stab_H.npy", np.array(Hs))

    cal = json.loads(a.calib.read_text())
    G, _ = cv2.findHomography(np.float32(cal["image"]), np.float32(cal["ground"]))

    tracks = {}
    for r in rows:
        f = int(r["frame"])
        p = np.array([float(r["foot_u"]), float(r["foot_v"]), 1.0])
        q = Hs[f] @ p
        q /= q[2]
        g = G @ q
        g /= g[2]
        tracks.setdefault(int(r["obj_id"]), []).append((f, g[0] + a.x_offset, g[1]))

    out_rows = []
    dt = 1.0 / meta["fps"]
    for tid, pts in tracks.items():
        pts.sort()
        if len(pts) < 5:
            continue                       # drop flickers
        f = np.array([p[0] for p in pts])
        xy = np.array([[p[1], p[2]] for p in pts])
        k = 5                              # 0.5 s moving average
        pad = np.pad(xy, ((k // 2, k // 2), (0, 0)), mode="edge")
        sm = np.stack([np.convolve(pad[:, j], np.ones(k) / k, mode="valid") for j in range(2)], 1)
        v = np.vstack([[0, 0], np.diff(sm, axis=0) / dt])
        for fi, (x, y), (vx, vy) in zip(f, sm, v):
            if np.hypot(vx, vy) > a.max_speed:
                continue                   # not a walking speed: a tracking glitch (e.g. feet cut off at a track start)
            out_rows.append((int(fi) * int(round(dt * 1000)), tid, round(float(x), 2), round(float(y), 2),
                             round(float(np.hypot(vx, vy)), 2)))
    out_rows.sort()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["t_ms", "track_id", "x", "y", "speed"])
        w.writerows(out_rows)
    in_lane = sum(1 for r in out_rows if r[3] < 0)
    print(f"{len(out_rows)} detections from {len({r[1] for r in out_rows})} tracks "
          f"({in_lane} in the lane) -> {a.out}")


if __name__ == "__main__":
    main()
