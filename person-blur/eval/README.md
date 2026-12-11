# Rowing-clip evaluation

How well does Person Blur cut you out when you row, and which settings do it best? Record
yourself once with a short guided calibration, then replay that exact clip through the plugin's
mask pipeline under hundreds of settings and score each one.

The clip and every output are personal footage. They go under `~/data/person-blur-eval/`, never
into the repo.

## 1. Record the clip

Needs OBS running with obs-websocket enabled, the camera source called `Webcam`, and nothing
recording or streaming. Whoever starts it does so on the rower's word, because **this starts an
OBS recording**:

```sh
person-blur/eval/capture.py                 # --dry-run first to check the connection, changes nothing
```

It speaks and prints the cues. About 52 seconds are recorded:

1. 15 s countdown while the rower gets out of frame (not recorded).
2. **empty**, 6 s: nobody in frame. This is the known-empty background the scoring depends on.
3. **still**, 6 s: the rower in place at the oar.
4. **rowing**, 40 s: rowing, moving back and forth in frame.

While it runs, the Webcam's Person Blur and Background Removal filters are off and a temporary
scene holding only the Webcam is on air, so the file is the raw camera. Everything is put back
afterwards. The last lines print where the clip landed:

```
CLIP   ~/data/person-blur-eval/clips/20261210-203000/clip.mov
PHASES ~/data/person-blur-eval/clips/20261210-203000/clip.phases.json
```

Tips that make the scores trustworthy: keep the camera and lights as they will be when rowing;
lock the camera's exposure if it has such a switch; keep the room unchanged, including doors and
screens; leave the frame completely during **empty**.

Without the capture script, record the Webcam with filters off by hand, then write a
`clip.phases.json` beside it:
`{"phases":[{"name":"empty","start":0,"end":6},{"name":"still","start":6,"end":12},{"name":"rowing","start":12,"end":52}],"margin_s":0.75}`
(seconds into the file), or pass `--empty-secs 6 --still-secs 6` to the evaluator.

## 2. Score it

```sh
cargo build --release --bin person-blur-eval        # from person-blur/; needs scripts/fetch-assets.sh --model-only once
CLIP=~/data/person-blur-eval/clips/20261210-203000
target/release/person-blur-eval --clip $CLIP/clip.mov --out $CLIP/out
```

It takes a few minutes for a 50 s clip (decode and model, one pass per mask size; then every
settings combination is scored in parallel). `--help` lists the options; `eval/sweep.toml` holds
the deployed settings and the grid, and you can pass your own with `--sweep`.

No clip yet? `eval/make_demo_clip.py OUT_DIR` builds a stand-in from the public test footage.

## 3. Read the results

Open `out/summary.md` first. It has the verdict (best settings, written with the names the OBS
filter dialog uses), the deployed settings against the best, what each lever does on average, the
trustworthiness checks, and how every number is defined.

| file | what it is |
|---|---|
| `summary.md`, `summary.json` | verdict, tables, checks |
| `variants.csv` | every settings combination, ranked, all metrics |
| `frames-deployed-*.csv`, `frames-best-*.csv`, `frames-rankN-*.csv` | one row per frame for the deployed, best and next best |
| `contact-deployed.png`, `contact-best.png` | the worst frames of each, with the mask drawn on |
| `ground-truth-check.png` | the empty reference and the person as the scorer sees them |

Look at `ground-truth-check.png` before trusting any number: green must sit on the rower and
nothing else. In the contact sheets, **red** is room left sharp (leak), **blue** is person blurred
(miss), a green tint is person correctly kept sharp.

### The numbers

- **Ground truth**: pixels that differ from the per-pixel median of the empty frames, after
  absorbing exposure drift per frame. A 3 px band around the outline is not scored.
- **leak %**: share of the frame that is room but left sharp. **miss %**: share that is person but
  blurred. Both are weighted by how sharp the composite actually shows them.
- **flicker %**: mean frame-to-frame change of the mask. In the *still* phase all of it is noise.
- **lag**: how far the mask's sideways position trails the rower during *rowing*.
- **loss**: `mean(2 x leak + miss)` over still and rowing, plus half its 95th percentile, plus half
  the still flicker. Lowest wins.
- **model ms/frame**: one model run divided by how many frames share it, timed on this machine.
  *Previous frame* timing is modelled as the mask arriving `max(1, ceil(model ms / frame ms))`
  frames late (`--lag-frames N` overrides it).

## Mapping to OBS

| summary names | OBS filter dialog |
|---|---|
| Mask size (long side) | Mask size (long side, pixels) |
| every Nth frame | Run the model every Nth frame |
| Mask smoothing | Mask smoothing: weight of the newest mask |
| Mask timing: Same frame / Previous frame | Mask timing: Same frame (render thread) / Previous frame (worker thread) |
| Edge radius (0 = off) | Soften the person's edge (off for 0), and Edge softening radius (mask pixels) |
