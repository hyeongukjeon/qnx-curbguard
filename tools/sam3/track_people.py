"""Track pedestrians in a fixed-camera clip with SAM 3 (text prompt "person").

Runs on the HOST (needs a CUDA GPU), never on the QNX target. SAM 3 keeps a
persistent object id per person across frames; for every frame we keep the
person's foot point (bottom of the mask), box and score, plus a label image
so the overlay video can be drawn later.

Usage:
  python tools/sam3/track_people.py VIDEO --start 12.5 --end 32.5 -o work/clip1
Outputs in the -o folder:
  tracks.csv         frame,t_ms,obj_id,foot_u,foot_v,x0,y0,x1,y1,score  (pixels of the scaled frame)
  frames/f_0000.jpg  the scaled frames that were tracked
  labels/l_0000.png  uint8 label image: 0 = background, k = k-th object id in ids.json
  ids.json           object ids in label order
Model: facebook/sam3 via Hugging Face transformers (gated; run `huggingface-cli login` once).
"""
import argparse
import csv
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import torch
from transformers import Sam3VideoModel, Sam3VideoProcessor


def read_clip(path, start, end, fps, width):
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", path],
                           capture_output=True, text=True, check=True).stdout.strip().split(",")
    w0, h0 = int(probe[0]), int(probe[1])
    height = int(round(h0 * width / w0 / 2) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-to", str(end), "-i", path,
           "-vf", f"fps={fps},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = width * height * 3
    return [np.frombuffer(raw[i:i + n], np.uint8).reshape(height, width, 3)
            for i in range(0, len(raw) - n + 1, n)]


def foot_point(mask):
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return None
    y_hi = ys.max()
    band = ys >= y_hi - max(2, int(0.04 * (y_hi - ys.min() + 1)))
    return float(np.median(xs[band])), float(y_hi)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--end", type=float, required=True)
    ap.add_argument("--fps", type=int, default=10)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--prompt", default="person")
    ap.add_argument("-o", "--out", type=Path, required=True)
    a = ap.parse_args()

    out = a.out
    (out / "frames").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)

    frames = read_clip(a.video, a.start, a.end, a.fps, a.width)
    print(f"{len(frames)} frames at {frames[0].shape[1]}x{frames[0].shape[0]}")
    for i, f in enumerate(frames):
        cv2.imwrite(str(out / "frames" / f"f_{i:04d}.jpg"), cv2.cvtColor(f, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])

    dev = "cuda"
    processor = Sam3VideoProcessor.from_pretrained("facebook/sam3")
    model = Sam3VideoModel.from_pretrained("facebook/sam3").to(dev, dtype=torch.bfloat16).eval()
    session = processor.init_video_session(video=frames, inference_device=dev,
                                           processing_device="cpu", video_storage_device="cpu",
                                           dtype=torch.bfloat16)
    session = processor.add_text_prompt(session, a.prompt)

    id_order = []
    rows = []
    with torch.inference_mode():
        for o in model.propagate_in_video_iterator(session, show_progress_bar=True):
            post = processor.postprocess_outputs(session, o)
            fi = int(o.frame_idx)
            ids = post["object_ids"].tolist()
            masks = post["masks"].cpu().numpy().astype(bool)
            boxes = post["boxes"].float().cpu().numpy()
            scores = post["scores"].float().cpu().numpy()
            label = np.zeros(masks.shape[1:] if len(ids) else frames[0].shape[:2], np.uint8)
            for k, oid in enumerate(ids):
                if oid not in id_order:
                    id_order.append(oid)
                li = id_order.index(oid) + 1
                if li < 256:
                    label[masks[k] & (label == 0)] = li
                fp = foot_point(masks[k])
                if fp is None:
                    continue
                rows.append([fi, round(fi * 1000 / a.fps), oid, round(fp[0], 1), round(fp[1], 1),
                             *[round(float(v), 1) for v in boxes[k]], round(float(scores[k]), 3)])
            cv2.imwrite(str(out / "labels" / f"l_{fi:04d}.png"), label)

    with (out / "tracks.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["frame", "t_ms", "obj_id", "foot_u", "foot_v", "x0", "y0", "x1", "y1", "score"])
        w.writerows(sorted(rows))
    (out / "ids.json").write_text(json.dumps(id_order))
    meta = {"video": Path(a.video).name, "start": a.start, "end": a.end, "fps": a.fps,
            "width": frames[0].shape[1], "height": frames[0].shape[0], "prompt": a.prompt}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(f"{len(rows)} detections, {len(id_order)} tracked people -> {out}")


if __name__ == "__main__":
    main()
