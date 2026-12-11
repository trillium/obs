//! Offline evaluator for the Person Blur filter on a recorded clip of the real use case.
//!
//!     person-blur-eval --clip clip.mov --out results/
//!
//! The clip is a raw (unfiltered) recording with an empty-room segment at the start, then the
//! rower holding still, then rowing; `eval/capture.py` records one and writes the
//! `clip.phases.json` next to it that says where each segment is. The empty segment becomes the
//! reference: any pixel that differs from it is the person. Every settings variant then replays
//! the plugin's mask pipeline over the clip (same model, smoothing, edge softening and mask
//! timing as `capi`) and is scored against that ground truth. See `eval/README.md`.

mod gt;
mod report;
mod score;
mod sheet;
mod sweep;

use std::cell::RefCell;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::OnceLock;
use std::time::Instant;

use anyhow::{bail, ensure, Context, Result};
use person_blur::segment::{downscale_planar, segmentation_size, SelfieSegmenter};
use person_blur::video::Decoder;
use person_blur::Segmenter;
use rayon::prelude::*;
use serde::Deserialize;

use gt::{build_reference, ground_truth, Gt, GtParams, Reference};
use report::{Health, Phases};
use sweep::{parse_sweep, previous_lag_frames, run_variant, RawMasks, Scene, Timing};

struct Args {
    clip: PathBuf,
    out: PathBuf,
    phases: Option<PathBuf>,
    sweep: PathBuf,
    model: PathBuf,
    eval_width: usize,
    worst: usize,
    csv_top: usize,
    lag_frames: Option<usize>,
    max_seconds: Option<f64>,
    empty_secs: Option<f64>,
    still_secs: Option<f64>,
    gt: GtParams,
}

fn parse() -> Result<Args> {
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    let mut a = Args {
        clip: PathBuf::new(),
        out: PathBuf::new(),
        phases: None,
        sweep: manifest.join("eval/sweep.toml"),
        model: manifest.join("assets/selfie_segmentation_landscape.onnx"),
        eval_width: 384,
        worst: 12,
        csv_top: 5,
        lag_frames: None,
        max_seconds: None,
        empty_secs: None,
        still_secs: None,
        gt: GtParams::default(),
    };
    let mut it = std::env::args().skip(1);
    while let Some(flag) = it.next() {
        let mut value = || it.next().with_context(|| format!("{flag} needs a value"));
        match flag.as_str() {
            "--clip" => a.clip = PathBuf::from(value()?),
            "--out" => a.out = PathBuf::from(value()?),
            "--phases" => a.phases = Some(PathBuf::from(value()?)),
            "--sweep" => a.sweep = PathBuf::from(value()?),
            "--model" => a.model = PathBuf::from(value()?),
            "--eval-width" => a.eval_width = value()?.parse()?,
            "--worst" => a.worst = value()?.parse()?,
            "--csv-top" => a.csv_top = value()?.parse()?,
            "--lag-frames" => a.lag_frames = Some(value()?.parse()?),
            "--max-seconds" => a.max_seconds = Some(value()?.parse()?),
            "--empty-secs" => a.empty_secs = Some(value()?.parse()?),
            "--still-secs" => a.still_secs = Some(value()?.parse()?),
            "--gt-threshold" => a.gt.threshold = value()?.parse()?,
            "--gt-close" => a.gt.close_radius = value()?.parse()?,
            "--gt-band" => a.gt.band = value()?.parse()?,
            "-h" | "--help" => {
                println!("{}", include_str!("usage.txt"));
                std::process::exit(0);
            }
            other => bail!("unknown argument {other}"),
        }
    }
    ensure!(!a.clip.as_os_str().is_empty(), "--clip is required");
    ensure!(!a.out.as_os_str().is_empty(), "--out is required");
    ensure!(a.eval_width >= 64, "--eval-width is too small");
    Ok(a)
}

#[derive(Deserialize)]
struct PhasesFile {
    phases: Vec<PhaseSpan>,
    #[serde(default = "default_margin")]
    margin_s: f64,
}

#[derive(Deserialize)]
struct PhaseSpan {
    name: String,
    start: f64,
    end: f64,
}

fn default_margin() -> f64 {
    0.75
}

static MODEL: OnceLock<PathBuf> = OnceLock::new();
thread_local! {
    static SEGMENTER: RefCell<Option<SelfieSegmenter>> = const { RefCell::new(None) };
}

fn segment_local(rgb: &[f32], w: usize, h: usize) -> Result<person_blur::Mask> {
    SEGMENTER.with(|s| {
        let mut s = s.borrow_mut();
        if s.is_none() {
            *s = Some(SelfieSegmenter::load(MODEL.get().expect("model path set"))?);
        }
        s.as_mut().expect("loaded above").segment(rgb, w, h)
    })
}

/// The model's input as the plugin feeds it: area-averaged to the mask size, then held in
/// 8 bits like the RGBA texture OBS reads back.
fn model_input(frame: &person_blur::Frame, w: usize, h: usize) -> Vec<f32> {
    downscale_planar(frame, w, h).into_iter().map(|v| (v * 255.0).round() / 255.0).collect()
}

fn thumb(frame: &person_blur::Frame, w: usize, h: usize) -> Vec<u8> {
    let planar = downscale_planar(frame, w, h);
    let plane = w * h;
    let mut out = vec![0u8; plane * 3];
    for i in 0..plane {
        for c in 0..3 {
            out[i * 3 + c] = (planar[c * plane + i] * 255.0).round() as u8;
        }
    }
    out
}

struct Decoded {
    fps: f64,
    ew: usize,
    eh: usize,
    thumbs: Vec<Vec<u8>>,
    raw: HashMap<u32, RawMasks>,
    /// Model inputs of a few frames per mask size, for timing one run.
    samples: HashMap<u32, Vec<(usize, usize, Vec<f32>)>>,
}

fn decode_and_segment(args: &Args, long_sides: &[u32]) -> Result<Decoded> {
    let mut dec = Decoder::open(&args.clip)?;
    let info = dec.info;
    let ew = args.eval_width;
    let eh = ((ew as f64 * info.height as f64 / info.width as f64).round() as usize).max(2);
    let limit = args.max_seconds.map(|s| (s * info.fps).round() as usize);
    eprintln!(
        "decoding {} ({}x{} at {:.2} fps), eval grid {ew}x{eh}, mask sizes {long_sides:?}",
        args.clip.display(),
        info.width,
        info.height,
        info.fps
    );
    let mut thumbs: Vec<Vec<u8>> = Vec::new();
    let mut raw: HashMap<u32, RawMasks> = long_sides.iter().map(|&l| (l, RawMasks { masks: Vec::new() })).collect();
    let mut samples: HashMap<u32, Vec<(usize, usize, Vec<f32>)>> = HashMap::new();
    let started = Instant::now();
    loop {
        let mut batch = Vec::new();
        while batch.len() < 40 && limit.is_none_or(|l| thumbs.len() + batch.len() < l) {
            match dec.next_frame()? {
                Some(f) => batch.push(f),
                None => break,
            }
        }
        if batch.is_empty() {
            break;
        }
        let base = thumbs.len();
        type Row = (Vec<u8>, Vec<(u32, person_blur::Mask, Option<Vec<f32>>)>);
        let rows: Vec<Result<Row>> = batch
            .par_iter()
            .enumerate()
            .map(|(k, f)| -> Result<Row> {
                let th = thumb(f, ew, eh);
                let mut masks = Vec::new();
                for &ls in long_sides {
                    let (mw, mh) = segmentation_size(f.width, f.height, ls);
                    let input = model_input(f, mw, mh);
                    let mask = segment_local(&input, mw, mh)?;
                    masks.push((ls, mask, (base + k).is_multiple_of(50).then_some(input)));
                }
                Ok((th, masks))
            })
            .collect();
        for row in rows {
            let (th, masks) = row?;
            thumbs.push(th);
            for (ls, mask, input) in masks {
                if let Some(input) = input {
                    samples.entry(ls).or_default().push((mask.width, mask.height, input));
                }
                raw.get_mut(&ls).expect("mask size listed").masks.push(mask);
            }
        }
        eprint!("\r  {} frames, {:.0}s", thumbs.len(), started.elapsed().as_secs_f64());
    }
    eprintln!();
    ensure!(thumbs.len() >= 30, "the clip has only {} frames", thumbs.len());
    Ok(Decoded { fps: info.fps, ew, eh, thumbs, raw, samples })
}

/// Milliseconds of one model run per mask size, timed alone on one thread.
fn time_models(samples: &HashMap<u32, Vec<(usize, usize, Vec<f32>)>>) -> Result<HashMap<u32, f64>> {
    let mut out = HashMap::new();
    for (&ls, inputs) in samples {
        let (w, h, first) = &inputs[0];
        // Untimed warm-up: the first runs of a fresh model are slow.
        for _ in 0..5 {
            segment_local(first, *w, *h)?;
        }
        let t = Instant::now();
        let mut runs = 0;
        for (w, h, input) in inputs.iter().take(20) {
            segment_local(input, *w, *h)?;
            runs += 1;
        }
        out.insert(ls, t.elapsed().as_secs_f64() * 1000.0 / runs as f64);
    }
    Ok(out)
}

fn phase_spans(args: &Args, n_frames: usize, fps: f64) -> Result<(Vec<PhaseSpan>, f64)> {
    if let Some(p) = args.phases.clone().or_else(|| {
        let side = args.clip.with_extension("phases.json");
        side.exists().then_some(side)
    }) {
        let f: PhasesFile = serde_json::from_str(&std::fs::read_to_string(&p).with_context(|| format!("reading {}", p.display()))?)
            .with_context(|| format!("parsing {}", p.display()))?;
        eprintln!("phases from {}", p.display());
        return Ok((f.phases, f.margin_s));
    }
    let (Some(empty), Some(still)) = (args.empty_secs, args.still_secs) else {
        bail!("no phases file next to the clip: pass --phases, or --empty-secs and --still-secs");
    };
    let total = n_frames as f64 / fps;
    Ok((
        vec![
            PhaseSpan { name: "empty".into(), start: 0.0, end: empty },
            PhaseSpan { name: "still".into(), start: empty, end: empty + still },
            PhaseSpan { name: "rowing".into(), start: empty + still, end: total },
        ],
        default_margin(),
    ))
}

fn main() -> Result<()> {
    let args = parse()?;
    MODEL.set(args.model.clone()).ok();
    ensure!(args.model.exists(), "model {} not found; run scripts/fetch-assets.sh --model-only", args.model.display());
    let sweep = parse_sweep(&std::fs::read_to_string(&args.sweep).with_context(|| format!("reading {}", args.sweep.display()))?)?;
    std::fs::create_dir_all(&args.out)?;

    let mut long_sides: Vec<u32> = sweep.variants.iter().map(|v| v.long_side).collect();
    long_sides.sort_unstable();
    long_sides.dedup();
    let dec = decode_and_segment(&args, &long_sides)?;
    let n = dec.thumbs.len();
    let (ew, eh, fps) = (dec.ew, dec.eh, dec.fps);
    let frame_ms = 1000.0 / fps;
    let model_ms = time_models(&dec.samples)?;
    eprintln!("model ms per run: {:?}", {
        let mut v: Vec<_> = model_ms.iter().map(|(k, v)| (*k, (v * 10.0).round() / 10.0)).collect();
        v.sort_by_key(|p| p.0);
        v
    });

    // Phases, per frame, with the margin around every boundary set aside as "edge".
    let (spans, margin) = phase_spans(&args, n, fps)?;
    let phases = Phases::label(&spans.iter().map(|p| (p.name.clone(), p.start, p.end)).collect::<Vec<_>>(), margin, n, fps);
    let empty_idx = phases.indices("empty");
    ensure!(empty_idx.len() >= 15, "the empty segment has only {} usable frames; record a longer one", empty_idx.len());

    // Reference from the empty segment; a second one from each half measures how much the
    // camera drifts while the room is supposedly unchanged.
    eprintln!("reference from {} empty frames", empty_idx.len());
    let frames_of = |idx: &[usize]| idx.iter().map(|&i| dec.thumbs[i].as_slice()).collect::<Vec<_>>();
    let reference: Reference = build_reference(&frames_of(&empty_idx), ew, eh);
    let half = empty_idx.len() / 2;
    let drift = if half >= 8 {
        build_reference(&frames_of(&empty_idx[..half]), ew, eh).drift_from(&build_reference(&frames_of(&empty_idx[half..]), ew, eh))
    } else {
        f32::NAN
    };

    eprintln!("ground truth for {n} frames");
    let gts: Vec<Gt> = dec.thumbs.par_iter().map(|f| ground_truth(f, &reference, &args.gt)).collect();

    let health = Health::measure(&reference, drift, &gts, &phases, ew, eh);
    for w in &health.warnings {
        eprintln!("WARNING: {w}");
    }

    // Every variant.
    eprintln!("scoring {} variants", sweep.variants.len());
    let lag_for = |v: &sweep::Variant| match v.timing {
        Timing::Same => 0,
        Timing::Previous => args.lag_frames.unwrap_or_else(|| previous_lag_frames(model_ms[&v.long_side], frame_ms)),
    };
    let scene = Scene { gts: &gts, w: ew, h: eh };
    let done = AtomicUsize::new(0);
    let total = sweep.variants.len();
    let scored: Vec<Vec<score::FrameScore>> = sweep
        .variants
        .par_iter()
        .map(|v| {
            let (s, _) = run_variant(v, &dec.raw[&v.long_side], lag_for(v), &scene, &[]);
            let d = done.fetch_add(1, Ordering::Relaxed) + 1;
            if d % 20 == 0 || d == total {
                eprint!("\r  {d}/{total}");
            }
            s
        })
        .collect();
    eprintln!();

    let results = report::summarise(&sweep, &scored, &gts, &phases, &model_ms, &lag_for, fps);
    report::write_all(&args.out, &args.clip, &sweep, &results, &scored, &gts, &phases, &health, &dec.thumbs, &reference, &report::Opts {
        worst: args.worst,
        csv_top: args.csv_top,
        fps,
        ew,
        eh,
        model_ms: &model_ms,
        scene: &scene,
        raw: &dec.raw,
        lag_for: &lag_for,
        frame_ms,
    })?;
    Ok(())
}
