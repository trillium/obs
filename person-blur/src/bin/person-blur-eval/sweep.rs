//! Sweep definition, and one variant's replay of the plugin's mask pipeline over the clip.

use std::collections::VecDeque;

use anyhow::{bail, Context, Result};
use person_blur::mask::{blur_mask, Mask, MaskSmoother};
use person_blur::Config;
use serde::Deserialize;

use crate::gt::Gt;
use crate::score::{alpha_on_grid, score_frame, FrameScore};

/// When the model sees a frame, as the plugin's "Mask timing" setting.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Deserialize, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Timing {
    /// The mask belongs to the frame it is drawn on.
    Same,
    /// A worker thread runs the model; each frame is drawn with the newest finished mask.
    Previous,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Variant {
    pub name: String,
    pub long_side: u32,
    pub every_n: u32,
    pub alpha: f32,
    pub timing: Timing,
    /// Edge-softening radius in mask pixels; 0 turns softening off.
    pub edge_radius: u32,
}

impl Variant {
    pub fn new(long_side: u32, every_n: u32, alpha: f32, timing: Timing, edge_radius: u32) -> Variant {
        let t = match timing {
            Timing::Same => "same",
            Timing::Previous => "prev",
        };
        let name = format!("m{long_side}-n{every_n}-a{alpha:.2}-{t}-e{edge_radius}");
        Variant { name, long_side, every_n, alpha, timing, edge_radius }
    }

    /// The crate config this variant stands for, which also validates the lever values.
    pub fn config(&self) -> Result<Config> {
        let mut c = Config::default();
        c.segmentation.long_side = self.long_side;
        c.segmentation.every_n_frames = self.every_n;
        c.segmentation.temporal_alpha = self.alpha;
        c.edge.softening = self.edge_radius > 0;
        c.edge.radius = self.edge_radius;
        c.validate().with_context(|| format!("variant {}", self.name))?;
        Ok(c)
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Levers {
    long_side: Vec<u32>,
    every_n_frames: Vec<u32>,
    temporal_alpha: Vec<f32>,
    timing: Vec<Timing>,
    /// 0 means edge softening off.
    edge_radius: Vec<u32>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct One {
    long_side: u32,
    every_n_frames: u32,
    temporal_alpha: f32,
    timing: Timing,
    edge_radius: u32,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct SweepFile {
    deployed: One,
    grid: Levers,
}

pub struct Sweep {
    /// What OBS runs today; always evaluated, always first.
    #[allow(dead_code)]
    pub deployed: Variant,
    /// The deployed variant followed by every grid combination, without duplicates.
    pub variants: Vec<Variant>,
}

pub fn parse_sweep(text: &str) -> Result<Sweep> {
    let file: SweepFile = toml::from_str(text).context("parsing the sweep file")?;
    let d = &file.deployed;
    let deployed = Variant::new(d.long_side, d.every_n_frames, d.temporal_alpha, d.timing, d.edge_radius);
    let mut variants = vec![deployed.clone()];
    let g = &file.grid;
    for &ls in &g.long_side {
        for &n in &g.every_n_frames {
            for &a in &g.temporal_alpha {
                for &t in &g.timing {
                    for &e in &g.edge_radius {
                        let v = Variant::new(ls, n, a, t, e);
                        if !variants.contains(&v) {
                            variants.push(v);
                        }
                    }
                }
            }
        }
    }
    for v in &variants {
        v.config()?;
    }
    if variants.len() < 2 {
        bail!("the sweep grid is empty");
    }
    Ok(Sweep { deployed, variants })
}

/// Raw model output for every frame at one mask size.
pub struct RawMasks {
    pub masks: Vec<Mask>,
}

/// Frames a "previous frame" mask trails by: the model must finish on the worker before the
/// next frame is drawn, so it trails by one frame, or more when one run takes longer than a
/// frame interval.
pub fn previous_lag_frames(model_ms: f64, frame_ms: f64) -> usize {
    ((model_ms / frame_ms).ceil() as usize).max(1)
}

/// Everything the scoring of one variant needs besides the raw masks.
pub struct Scene<'a> {
    pub gts: &'a [Gt],
    pub w: usize,
    pub h: usize,
}

/// Replays the plugin's pipeline for a variant (the model on every Nth frame, per-frame
/// temporal smoothing, edge softening, then the mask draws `lag` frames late for the previous
/// frame timing) and scores every frame. `keep` asks for the grid-resolution alpha of those
/// frames too.
pub fn run_variant(
    v: &Variant,
    raw: &RawMasks,
    lag: usize,
    scene: &Scene,
    keep: &[usize],
) -> (Vec<FrameScore>, Vec<(usize, Vec<f32>)>) {
    let n = raw.masks.len();
    let every = v.every_n as usize;
    let softening = v.edge_radius > 0;
    let mut smoother = MaskSmoother::new(v.alpha);
    // Mask pairs produced so far, newest last; the frame being drawn uses the one `lag` back.
    let mut produced: VecDeque<(Mask, Mask)> = VecDeque::new();
    let mut scores = Vec::with_capacity(n);
    let mut kept = Vec::new();
    let mut prev: Option<Vec<f32>> = None;
    for t in 0..n {
        let latest = &raw.masks[t - t % every];
        let smoothed = smoother.update(latest).clone();
        let soft = if softening { blur_mask(&smoothed, v.edge_radius) } else { smoothed.clone() };
        produced.push_back((smoothed, soft));
        if produced.len() > lag + 1 {
            produced.pop_front();
        }
        // Until the worker has produced `lag` masks, the oldest one is all there is.
        let (mask, soft) = &produced[0];
        let alpha = alpha_on_grid(mask, soft, softening, scene.w, scene.h);
        scores.push(score_frame(&alpha, prev.as_deref(), &scene.gts[t], scene.w, scene.h));
        if keep.contains(&t) {
            kept.push((t, alpha.clone()));
        }
        prev = Some(alpha);
    }
    (scores, kept)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_shipped_sweep_parses_and_starts_with_what_obs_runs_today() {
        let text = include_str!("../../../eval/sweep.toml");
        let sweep = parse_sweep(text).unwrap();
        assert_eq!(sweep.variants[0], sweep.deployed);
        assert_eq!(sweep.deployed.timing, Timing::Previous);
        assert!(sweep.variants.len() > 100);
        let names: std::collections::HashSet<_> = sweep.variants.iter().map(|v| &v.name).collect();
        assert_eq!(names.len(), sweep.variants.len(), "duplicate variant names");
    }

    #[test]
    fn a_slow_model_trails_by_more_than_one_frame() {
        assert_eq!(previous_lag_frames(12.0, 33.3), 1);
        assert_eq!(previous_lag_frames(40.0, 33.3), 2);
    }

    #[test]
    fn invalid_levers_are_refused() {
        let text = "[deployed]\nlong_side=100\nevery_n_frames=1\ntemporal_alpha=0.6\ntiming=\"same\"\nedge_radius=2\n\
                    [grid]\nlong_side=[128]\nevery_n_frames=[1]\ntemporal_alpha=[0.6]\ntiming=[\"same\"]\nedge_radius=[2]\n";
        assert!(parse_sweep(text).is_err());
    }
}
