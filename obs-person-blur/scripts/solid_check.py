"""Checks Person Blur's solid background on stills of a clip.

usage: solid_check.py SOURCE.ppm SOLID.ppm MASK.ppm R G B

SOLID is the filter's output with background_mode=1 and background_color (R, G, B), MASK the
same frame with debug_view=2 (the mask, grey), SOURCE the unfiltered frame. Exits 1 on failure.
Prints the person's share of the frame and the centre of the mask, so a run over frames
seconds apart shows the speaker moving.
"""
import sys

import numpy as np


def ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(None, 4)
    w, h = int(parts[1]), int(parts[2])
    return np.frombuffer(parts[4], dtype=np.uint8, count=w * h * 3).reshape(h, w, 3).astype(np.int16)


src, out, mask = (ppm(p) for p in sys.argv[1:4])
color = np.array([int(v) for v in sys.argv[4:7]], dtype=np.int16)
m = mask[:, :, 0] / 255.0

bg = m <= 0.005
person = m >= 0.98
share = person.mean() * 100
ys, xs = np.nonzero(person)
cx = xs.mean() / m.shape[1] if len(xs) else float("nan")

leak = np.abs(out[bg] - color).max() if bg.any() else 0
pdiff = np.abs(out[person] - src[person]).max(axis=1) if person.any() else np.zeros(1)
person_ok = (pdiff <= 3).mean() * 100
away = np.abs(out - src).max(axis=2)[bg].mean() if bg.any() else 0
print(f"background {bg.mean()*100:.1f}% max off colour {leak}; person {share:.1f}% centre x {cx:.2f}, {person_ok:.1f}% untouched")

bad = []
if bg.mean() < 0.2:
    bad.append("less than 20% of the frame is background: not a plausible frame")
if share < 3:
    bad.append("no person found in the mask")
if leak > 2:
    bad.append(f"background pixels are up to {leak} levels off the solid colour: the room leaks")
if person_ok < 95:
    bad.append("the person is altered")
# The control: the colour must differ from the room, or the test proves nothing.
if away < 5:
    bad.append("the room is not far from the solid colour in this frame: control failed")
for b in bad:
    print("FAIL:", b)
sys.exit(1 if bad else 0)
