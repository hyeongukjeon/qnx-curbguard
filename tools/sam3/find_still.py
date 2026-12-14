"""Find segments where a hand-held walking video is (almost) still.

A roadside unit has a fixed camera. Walking videos only give us that while the
person filming waits, for example at a crosswalk. This scans a video at 2 fps,
estimates the global frame-to-frame shift with phase correlation, and prints
runs where the camera barely moves.

Usage:  python tools/sam3/find_still.py VIDEO [VIDEO ...] [--min-s 8] [--max-shift 0.6]
Needs:  ffmpeg on PATH, numpy, opencv-python.
"""
import argparse
import subprocess
import sys

import cv2
import numpy as np

W, H, FPS = 320, 180, 2


def frames(path):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps={FPS},scale={W}:{H},format=gray",
           "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        yield np.frombuffer(buf, np.uint8).reshape(H, W).astype(np.float32)
    p.wait()


def scan(path, min_s, max_shift):
    win = cv2.createHanningWindow((W, H), cv2.CV_32F)
    prev, shifts = None, []
    for f in frames(path):
        if prev is not None:
            (dx, dy), _ = cv2.phaseCorrelate(prev, f, win)
            shifts.append(float(np.hypot(dx, dy)))
        prev = f
    s = np.array(shifts)
    still = s < max_shift
    runs, start = [], None
    for i, ok in enumerate(np.append(still, False)):
        if ok and start is None:
            start = i
        elif not ok and start is not None:
            if (i - start) / FPS >= min_s:
                runs.append((start / FPS, i / FPS, float(s[start:i].mean())))
            start = None
    return runs, len(s) / FPS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--min-s", type=float, default=8)
    ap.add_argument("--max-shift", type=float, default=0.6)
    a = ap.parse_args()
    for v in a.videos:
        runs, dur = scan(v, a.min_s, a.max_shift)
        print(f"{v}  ({dur:.0f} s)")
        for t0, t1, m in runs:
            print(f"   still {t0:6.1f} - {t1:6.1f} s  ({t1 - t0:4.1f} s, mean shift {m:.2f} px)")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
