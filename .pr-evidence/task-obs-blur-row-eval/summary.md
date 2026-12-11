# Person Blur evaluation

Clip `/Users/trilliumsmith/fm_home/macbook-ops/data/task-obs-blur-row-eval/demo/clip.mp4`, 600 frames at 30.0 fps, scored on a 384x216 grid, 600 settings variants.

## Verdict

Best combination for this clip: **m256-n1-a1.00-same-e1**. Against what OBS runs today it cuts the combined loss by 94% (leak 0.30% -> 0.01% of the frame, missed person 0.95% -> 0.05%, still-phase flicker 0.06% -> 0.09%).

Set in OBS (Webcam > Filters > Person Blur):

| OBS setting | deployed | best |
|---|---|---|
| Mask size (long side) | 256 | **256** |
| Run the model every Nth frame | 1 | **1** |
| Mask smoothing | 0.60 | **1.00** |
| Mask timing | Previous frame | **Same frame** |
| Soften the person's edge / radius | on / 2 | **on / 1** |

### Other picks

| | variant | mask size | every Nth | smoothing | timing | edge r | loss | leak % | miss % | flicker % | lag | model ms/frame |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| deployed | `m256-n1-a0.60-prev-e2` | 256 | 1 | 0.60 | Previous frame | 2 | 3.41 | 0.30 | 0.95 | 0.06 | 53 ms | 3.9 |
| best | `m256-n1-a1.00-same-e1` | 256 | 1 | 1.00 | Same frame | 1 | 0.19 | 0.01 | 0.05 | 0.09 | 0 ms | 3.9 |
| best at no more CPU than deployed | `m256-n1-a1.00-same-e1` | 256 | 1 | 1.00 | Same frame | 1 | 0.19 | 0.01 | 0.05 | 0.09 | 0 ms | 3.9 |
| cheapest within 10% of best | `m256-n1-a1.00-same-e1` | 256 | 1 | 1.00 | Same frame | 1 | 0.19 | 0.01 | 0.05 | 0.09 | 0 ms | 3.9 |
| best with Previous frame | `m256-n1-a1.00-prev-e2` | 256 | 1 | 1.00 | Previous frame | 2 | 1.55 | 0.16 | 0.32 | 0.09 | 33 ms | 3.9 |
| best with Same frame | `m256-n1-a1.00-same-e1` | 256 | 1 | 1.00 | Same frame | 1 | 0.19 | 0.01 | 0.05 | 0.09 | 0 ms | 3.9 |

`loss` = mean(2 x leak + miss) over the person frames + 0.5 x its 95th percentile + 0.5 x still-phase flicker; all in percent of the frame. `leak %` and `miss %` are means over the still and rowing frames. `lag` is how far the mask's sideways position trails the rower while rowing. `model ms/frame` is one model run divided by how many frames share it, measured here with nothing else running.

## Top 10

| | variant | mask size | every Nth | smoothing | timing | edge r | loss | leak % | miss % | flicker % | lag | model ms/frame |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| #1 | `m256-n1-a1.00-same-e1` | 256 | 1 | 1.00 | Same frame | 1 | 0.19 | 0.01 | 0.05 | 0.09 | 0 ms | 3.9 |
| #2 | `m256-n1-a1.00-same-e2` | 256 | 1 | 1.00 | Same frame | 2 | 0.19 | 0.01 | 0.06 | 0.09 | 0 ms | 3.9 |
| #3 | `m256-n1-a1.00-same-e3` | 256 | 1 | 1.00 | Same frame | 3 | 0.22 | 0.01 | 0.07 | 0.09 | 0 ms | 3.9 |
| #4 | `m256-n1-a1.00-same-e0` | 256 | 1 | 1.00 | Same frame | 0 | 0.26 | 0.03 | 0.03 | 0.09 | 0 ms | 3.9 |
| #5 | `m256-n1-a1.00-same-e4` | 256 | 1 | 1.00 | Same frame | 4 | 0.26 | 0.01 | 0.10 | 0.09 | 0 ms | 3.9 |
| #6 | `m320-n1-a1.00-same-e0` | 320 | 1 | 1.00 | Same frame | 0 | 0.45 | 0.01 | 0.08 | 0.14 | 0 ms | 5.2 |
| #7 | `m192-n1-a1.00-same-e1` | 192 | 1 | 1.00 | Same frame | 1 | 0.48 | 0.08 | 0.02 | 0.09 | 0 ms | 2.1 |
| #8 | `m192-n1-a1.00-same-e2` | 192 | 1 | 1.00 | Same frame | 2 | 0.49 | 0.07 | 0.04 | 0.08 | 0 ms | 2.1 |
| #9 | `m256-n1-a0.80-same-e1` | 256 | 1 | 0.80 | Same frame | 1 | 0.50 | 0.02 | 0.18 | 0.08 | 7 ms | 3.9 |
| #10 | `m256-n1-a0.80-same-e2` | 256 | 1 | 0.80 | Same frame | 2 | 0.50 | 0.02 | 0.19 | 0.08 | 7 ms | 3.9 |

Deployed variant ranks #169 of 600.

## Where the deployed settings fail

| phase | frames | leak % | miss % | IoU | flicker % | flips % |
|---|---|---|---|---|---|---|
| empty room | 75 | 0.00 | 0.00 | 1.000 | 0.00 | 0.00 |
| rower still | 75 | 0.03 | 0.02 | 0.975 | 0.06 | 0.06 |
| rowing | 315 | 0.37 | 1.17 | 0.856 | 1.60 | 1.60 |

While rowing, leakage is 0.63 % of the frame when the rower moves sideways fastest and 0.11 % when slowest. The mask trails the rower by 1.6 frames (53 ms), which leaves 2.32 % of the frame width of position error (0.17 % once the delay is taken out).

Worst frames: `contact-deployed.png` (deployed) and `contact-best.png` (best).

## What each lever does

Means over every variant that shares the value, so a lever's effect is not tangled with the others.

**Mask size (long side)**

| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |
|---|---|---|---|---|---|---|
| 128 | 150 | 6.10 | 2.50 | 0.75 | 1.31 | 0.12 |
| 192 | 150 | 4.76 | 0.48 | 0.56 | 0.99 | 0.06 |
| 256 | 150 | 4.59 | 0.19 | 0.49 | 1.02 | 0.06 |
| 320 | 150 | 4.71 | 0.45 | 0.47 | 1.09 | 0.10 |

**Run the model every Nth frame**

| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |
|---|---|---|---|---|---|---|
| 1 | 200 | 3.37 | 0.19 | 0.36 | 0.84 | 0.09 |
| 2 | 200 | 4.82 | 1.16 | 0.55 | 1.08 | 0.08 |
| 3 | 200 | 6.93 | 3.52 | 0.79 | 1.38 | 0.07 |

**Mask smoothing (weight of newest)**

| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |
|---|---|---|---|---|---|---|
| .35 | 120 | 7.75 | 4.12 | 0.89 | 1.94 | 0.06 |
| .50 | 120 | 5.55 | 2.04 | 0.63 | 1.29 | 0.08 |
| .60 | 120 | 4.72 | 1.30 | 0.53 | 1.03 | 0.08 |
| .80 | 120 | 3.80 | 0.50 | 0.42 | 0.71 | 0.09 |
| 1.00 | 120 | 3.38 | 0.19 | 0.37 | 0.52 | 0.10 |

**Mask timing**

| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |
|---|---|---|---|---|---|---|
| Previous frame | 300 | 6.38 | 1.55 | 0.76 | 1.33 | 0.08 |
| Same frame | 300 | 3.70 | 0.19 | 0.38 | 0.87 | 0.08 |

**Edge softening radius (0 = off)**

| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |
|---|---|---|---|---|---|---|
|  | 120 | 5.63 | 0.26 | 0.89 | 0.78 | 0.08 |
| 1 | 120 | 4.88 | 0.19 | 0.50 | 1.13 | 0.09 |
| 2 | 120 | 4.88 | 0.19 | 0.49 | 1.16 | 0.08 |
| 3 | 120 | 4.89 | 0.22 | 0.48 | 1.19 | 0.08 |
| 4 | 120 | 4.92 | 0.26 | 0.48 | 1.23 | 0.08 |


## Is the ground truth sound?

Check `ground-truth-check.png` first: green should sit on the rower and nothing else.

| check | value |
|---|---|
| frames per segment | empty 75, still 75, rowing 315, edge 135 |
| camera noise in the empty room (median, % of full scale) | 0.31 |
| empty room drift between its halves (%) | 0.15 |
| person area found in the empty segment (should be ~0) | 0.00 % |
| person area while still / rowing | 15.7 % / 15.5 % |
| sideways travel of the rower (% of width) | 57.8 |
| exposure gain range tracked | 0.96 to 1.00 |

## How it is measured

- **Ground truth.** Pixels that differ from the empty-room reference (after tracking exposure drift) are the person; speckle is removed, gaps closed and holes filled. A 3-pixel band around the outline is not scored either way, because both the ground truth and the mask are soft there.
- **Mask.** The plugin's own pipeline: the model's output at the mask size, refreshed every Nth frame, temporally smoothed every frame, edge-softened, and multiplied the way the composite does (`m x softened m`). Previous frame timing draws each frame with the mask from `lag` frames earlier, where `lag` is one frame or the model's run time rounded up to whole frames, whichever is more.
- **Leak** is background (outside the band) the mask leaves sharp; **miss** is person (inside the band) the mask blurs. Soft versions weight by alpha.
- **Flicker** is the mean frame-to-frame change of the mask; in the still segment the person does not move, so all of it is mask noise.
- **Lag** is the shift that best aligns the mask's sideways centroid with the person's.

## Files

- `variants.csv`: every variant, ranked, with all its numbers
- per-frame CSVs: `frames-deployed-m256-n1-a0.60-prev-e2.csv`, `frames-best-m256-n1-a1.00-same-e1.csv`, `frames-rank2-m256-n1-a1.00-same-e2.csv`, `frames-rank3-m256-n1-a1.00-same-e3.csv`, `frames-rank4-m256-n1-a1.00-same-e0.csv`, `frames-rank5-m256-n1-a1.00-same-e4.csv`
- `contact-deployed.png`, `contact-best.png`, `ground-truth-check.png`
- `summary.json`
