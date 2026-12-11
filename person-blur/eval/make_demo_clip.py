#!/usr/bin/env -S uv run --with numpy --with onnxruntime python
"""Build a stand-in rowing clip from public footage, to try the evaluator without your own.

The speaker in assets/speaker-720p30.mp4 (see scripts/fetch-assets.sh) is cut out with the
segmentation model and pasted onto a fixed textured room: first an empty room, then the person
standing still, then the person sliding side to side like a rower. It also writes the matching
`.phases.json`. The result is for checking the evaluator; real numbers need a real recording
(eval/README.md).

    eval/make_demo_clip.py OUT_DIR
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

W, H, FPS = 1280, 720, 30
EMPTY_S, STILL_S, ROW_S = 4.0, 4.0, 12.0
HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"


def decode(path):
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            return
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)


def resize(a, w, h):
    ys = (np.arange(h) * a.shape[0] / h).astype(int)
    xs = (np.arange(w) * a.shape[1] / w).astype(int)
    return a[ys][:, xs]


def room(rng):
    """A fixed, busy room: shelves, a window, noise texture, so the model has something to be fooled by."""
    yy, xx = np.mgrid[0:H, 0:W]
    img = np.zeros((H, W, 3), np.float32)
    img[..., 0] = 90 + 40 * np.sin(xx / 97.0) + 30 * np.cos(yy / 53.0)
    img[..., 1] = 100 + 35 * np.sin(xx / 61.0 + 1) + 25 * np.cos(yy / 71.0)
    img[..., 2] = 120 + 30 * np.sin((xx + yy) / 83.0)
    for _ in range(40):
        x, y = rng.integers(0, W - 120), rng.integers(0, H - 90)
        w, h = rng.integers(30, 120), rng.integers(20, 90)
        img[y : y + h, x : x + w] = rng.integers(30, 230, 3)
    img[60:300, 880:1180] = (210, 225, 240)
    img += rng.normal(0, 2.0, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    bg = room(rng)
    sess = ort.InferenceSession(str(ASSETS / "selfie_segmentation_landscape.onnx"))
    frames = list(decode(ASSETS / "speaker-720p30.mp4"))
    n_empty, n_still, n_row = int(EMPTY_S * FPS), int(STILL_S * FPS), int(ROW_S * FPS)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(out / "clip.mp4")]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    total = n_empty + n_still + n_row
    for i in range(total):
        # Camera noise and a slow exposure wobble, like auto-exposure.
        gain = 1.0 + 0.02 * np.sin(i / 40.0)
        if i < n_empty:
            frame = bg.astype(np.float32)
        else:
            src = frames[(i - n_empty) % len(frames)]
            x = resize(src, 256, 144).astype(np.float32).transpose(2, 0, 1)[None] / 255.0
            a = sess.run(None, {"pixel_values": x})[0][0, 0]
            a = (resize((a * 255).astype(np.uint8), W, H) > 127)
            # Shrink the person to 70% so there is room to move, anchored at the bottom.
            s = 0.7
            sw, sh = int(W * s), int(H * s)
            small, sm = resize(src, sw, sh), resize(a, sw, sh)
            t = i - n_empty - n_still
            dx = 0 if t < 0 else int(0.30 * W * np.sin(2 * np.pi * t / (FPS * 3.0)))
            ox = (W - sw) // 2 + dx
            oy = H - sh
            frame = bg.astype(np.float32)
            x0, x1 = max(ox, 0), min(ox + sw, W)
            region = frame[oy:, x0:x1]
            m = sm[:, x0 - ox : x1 - ox, None]
            region[:] = np.where(m, small[:, x0 - ox : x1 - ox], region)
        frame = frame * gain + rng.normal(0, 2.0, frame.shape)
        enc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close()
    enc.wait()
    phases = {
        "phases": [
            {"name": "empty", "start": 0.0, "end": EMPTY_S},
            {"name": "still", "start": EMPTY_S, "end": EMPTY_S + STILL_S},
            {"name": "rowing", "start": EMPTY_S + STILL_S, "end": EMPTY_S + STILL_S + ROW_S},
        ],
        "margin_s": 0.75,
    }
    (out / "clip.phases.json").write_text(json.dumps(phases, indent=2))
    print(out / "clip.mp4")


main()
