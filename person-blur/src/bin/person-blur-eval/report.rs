//! Aggregation, ranking and every output file of an evaluation run.

use std::collections::HashMap;
use std::fmt::Write as _;
use std::path::Path;

use anyhow::Result;
use serde::Serialize;

use crate::gt::{Gt, Reference};
use crate::score::{lateral_lag, FrameScore};
use crate::sheet::{annotate, sheet};
use crate::sweep::{run_variant, RawMasks, Scene, Sweep, Timing, Variant};

/// The segment each frame belongs to. Frames within the margin of a boundary, or outside every
/// segment, are labelled "edge" and left out of every statistic.
pub struct Phases {
    labels: Vec<String>,
}

impl Phases {
    pub fn label(spans: &[(String, f64, f64)], margin: f64, n: usize, fps: f64) -> Phases {
        let labels = (0..n)
            .map(|i| {
                let t = i as f64 / fps;
                spans
                    .iter()
                    .find(|(_, s, e)| t >= s + margin && t < e - margin)
                    .map_or("edge".to_owned(), |(name, _, _)| name.clone())
            })
            .collect();
        Phases { labels }
    }

    pub fn of(&self, i: usize) -> &str {
        &self.labels[i]
    }

    pub fn indices(&self, name: &str) -> Vec<usize> {
        (0..self.labels.len()).filter(|&i| self.labels[i] == name).collect()
    }

    fn person(&self, i: usize) -> bool {
        matches!(self.labels[i].as_str(), "still" | "rowing")
    }
}

#[derive(Serialize)]
pub struct Health {
    pub frames: usize,
    pub phase_frames: Vec<(String, usize)>,
    pub noise_median_pct: f32,
    pub reference_drift_pct: f32,
    pub empty_person_area_pct: f32,
    pub still_person_area_pct: f32,
    pub rowing_person_area_pct: f32,
    pub rowing_cx_range_pct: f32,
    pub gain_min: f32,
    pub gain_max: f32,
    pub warnings: Vec<String>,
}

fn mean(v: impl IntoIterator<Item = f32>) -> f32 {
    let (mut s, mut n) = (0.0f64, 0usize);
    for x in v {
        if x.is_finite() {
            s += x as f64;
            n += 1;
        }
    }
    if n == 0 {
        f32::NAN
    } else {
        (s / n as f64) as f32
    }
}

fn percentile(v: &mut [f32], p: f32) -> f32 {
    if v.is_empty() {
        return f32::NAN;
    }
    v.sort_by(|a, b| a.total_cmp(b));
    v[((v.len() - 1) as f32 * p).round() as usize]
}

impl Health {
    pub fn measure(r: &Reference, drift: f32, gts: &[Gt], phases: &Phases, w: usize, h: usize) -> Health {
        let px = (w * h) as f32;
        let area = |name: &str| mean(phases.indices(name).iter().map(|&i| gts[i].area as f32 / px * 100.0));
        let mut sigmas: Vec<f32> = r.sigma.iter().step_by(7).copied().collect();
        let noise = percentile(&mut sigmas, 0.5) * 100.0;
        let cx: Vec<f32> = phases.indices("rowing").iter().map(|&i| gts[i].cx).filter(|c| c.is_finite()).collect();
        let (lo, hi) = cx.iter().fold((f32::MAX, f32::MIN), |(l, h), &v| (l.min(v), h.max(v)));
        let gains = gts.iter().flat_map(|g| g.gain);
        let (gmin, gmax) = gains.fold((f32::MAX, f32::MIN), |(l, h), v| (l.min(v), h.max(v)));
        let mut health = Health {
            frames: gts.len(),
            phase_frames: ["empty", "still", "rowing", "edge"].iter().map(|p| (p.to_string(), phases.indices(p).len())).collect(),
            noise_median_pct: noise,
            reference_drift_pct: drift * 100.0,
            empty_person_area_pct: area("empty"),
            still_person_area_pct: area("still"),
            rowing_person_area_pct: area("rowing"),
            rowing_cx_range_pct: if cx.len() > 2 { (hi - lo) * 100.0 } else { f32::NAN },
            gain_min: gmin,
            gain_max: gmax,
            warnings: Vec::new(),
        };
        let wr = &mut health.warnings;
        if health.empty_person_area_pct > 0.5 {
            wr.push(format!(
                "the empty segment itself shows {:.1}% person area: something moved in the empty room, so the reference is unreliable. Re-record, or trim --empty-secs.",
                health.empty_person_area_pct
            ));
        }
        if health.reference_drift_pct > 1.5 {
            wr.push(format!("the empty room drifted {:.1}% between its two halves (exposure or white balance still settling?); lock the camera's exposure and re-record.", health.reference_drift_pct));
        }
        if !(health.still_person_area_pct > 1.0) {
            wr.push("the still segment finds almost no person: the phase times are probably off, or the rower is wearing room colours.".into());
        }
        if health.still_person_area_pct > 75.0 {
            wr.push("the still segment finds a person filling the frame: the reference probably contains the person, or the camera moved.".into());
        }
        if !(health.rowing_cx_range_pct > 3.0) {
            wr.push("the rowing segment shows (almost) no sideways movement, so the lag figure will be unavailable.".into());
        }
        health
    }
}

#[derive(Clone, Copy, Serialize, Default)]
pub struct PhaseStats {
    pub frames: usize,
    pub leak_pct: f32,
    pub leak_soft_pct: f32,
    pub miss_pct: f32,
    pub miss_soft_pct: f32,
    pub iou: f32,
    pub flicker: f32,
    pub flip_pct: f32,
    pub badness: f32,
}

fn phase_stats(scores: &[FrameScore], idx: &[usize]) -> PhaseStats {
    let pick = |f: fn(&FrameScore) -> f32| mean(idx.iter().map(|&i| f(&scores[i])));
    PhaseStats {
        frames: idx.len(),
        leak_pct: pick(|s| s.leak_pct),
        leak_soft_pct: pick(|s| s.leak_soft_pct),
        miss_pct: pick(|s| s.miss_pct),
        miss_soft_pct: pick(|s| s.miss_soft_pct),
        iou: pick(|s| s.iou),
        flicker: pick(|s| s.flicker),
        flip_pct: pick(|s| s.flip_pct),
        badness: pick(|s| s.badness()),
    }
}

#[derive(Clone, Serialize)]
pub struct VariantResult {
    pub name: String,
    pub long_side: u32,
    pub every_n: u32,
    pub alpha: f32,
    pub timing: Timing,
    pub edge_radius: u32,
    /// Frames the mask trails the picture by, from the timing.
    pub lag_frames: usize,
    pub model_ms: f64,
    /// Model milliseconds per drawn frame (one run, shared by the frames that reuse it).
    pub cost_ms: f64,
    pub empty: PhaseStats,
    pub still: PhaseStats,
    pub rowing: PhaseStats,
    /// Over the still and rowing frames together.
    pub person_leak_soft_pct: f32,
    pub person_miss_soft_pct: f32,
    pub person_iou: f32,
    pub mean_badness: f32,
    pub p95_badness: f32,
    pub loss: f32,
    /// Frames the mask's sideways position trails the person's while rowing, and the RMS error
    /// in percent of the frame width before and after taking that delay out.
    pub lateral_lag_frames: Option<f32>,
    pub lateral_lag_ms: Option<f32>,
    pub lateral_rms_before_pct: Option<f32>,
    pub lateral_rms_after_pct: Option<f32>,
    /// Leakage while the rower moves sideways fastest (upper half of speeds) and slowest.
    pub rowing_leak_fast_pct: f32,
    pub rowing_leak_slow_pct: f32,
    pub rank: usize,
}

pub fn summarise(
    sweep: &Sweep,
    scored: &[Vec<FrameScore>],
    gts: &[Gt],
    phases: &Phases,
    model_ms: &HashMap<u32, f64>,
    lag_for: &dyn Fn(&Variant) -> usize,
    fps: f64,
) -> Vec<VariantResult> {
    let n = gts.len();
    let (empty, still, rowing) = (phases.indices("empty"), phases.indices("still"), phases.indices("rowing"));
    let person: Vec<usize> = (0..n).filter(|&i| phases.person(i)).collect();
    // Speed of the person's centroid, in percent of the frame width per frame.
    let speed: Vec<f32> = (0..n).map(|i| if i == 0 { f32::NAN } else { (gts[i].cx - gts[i - 1].cx).abs() * 100.0 }).collect();
    let mut sp: Vec<f32> = rowing.iter().map(|&i| speed[i]).filter(|v| v.is_finite()).collect();
    let median_speed = percentile(&mut sp, 0.5);
    let (fast, slow): (Vec<usize>, Vec<usize>) = rowing.iter().copied().filter(|&i| speed[i].is_finite()).partition(|&i| speed[i] > median_speed);
    // The rowing frames form runs the lag search treats as one series.
    let truth: Vec<f32> = rowing.iter().map(|&i| gts[i].cx).collect();
    let contiguous = rowing.windows(2).all(|w| w[1] == w[0] + 1);

    let mut out: Vec<VariantResult> = sweep
        .variants
        .iter()
        .zip(scored)
        .map(|(v, s)| {
            let lag = lag_for(v);
            let ms = model_ms[&v.long_side];
            let mut person_bad: Vec<f32> = person.iter().map(|&i| s[i].badness()).collect();
            let mean_bad = mean(person_bad.iter().copied());
            let p95 = percentile(&mut person_bad, 0.95);
            let still_stats = phase_stats(s, &still);
            let loss = mean_bad + 0.5 * p95 + 0.5 * still_stats.flicker;
            let lateral = if contiguous && rowing.len() > 30 {
                let series: Vec<f32> = rowing.iter().map(|&i| s[i].cx).collect();
                lateral_lag(&truth, &series, 10.0)
            } else {
                None
            };
            VariantResult {
                name: v.name.clone(),
                long_side: v.long_side,
                every_n: v.every_n,
                alpha: v.alpha,
                timing: v.timing,
                edge_radius: v.edge_radius,
                lag_frames: lag,
                model_ms: ms,
                cost_ms: ms / v.every_n as f64,
                empty: phase_stats(s, &empty),
                still: still_stats,
                rowing: phase_stats(s, &rowing),
                person_leak_soft_pct: mean(person.iter().map(|&i| s[i].leak_soft_pct)),
                person_miss_soft_pct: mean(person.iter().map(|&i| s[i].miss_soft_pct)),
                person_iou: mean(person.iter().map(|&i| s[i].iou)),
                mean_badness: mean_bad,
                p95_badness: p95,
                loss,
                lateral_lag_frames: lateral.map(|l| l.0),
                lateral_lag_ms: lateral.map(|l| l.0 * (1000.0 / fps) as f32),
                lateral_rms_before_pct: lateral.map(|l| l.1),
                lateral_rms_after_pct: lateral.map(|l| l.2),
                rowing_leak_fast_pct: mean(fast.iter().map(|&i| s[i].leak_soft_pct)),
                rowing_leak_slow_pct: mean(slow.iter().map(|&i| s[i].leak_soft_pct)),
                rank: 0,
            }
        })
        .collect();
    let mut order: Vec<usize> = (0..out.len()).collect();
    order.sort_by(|&a, &b| out[a].loss.total_cmp(&out[b].loss));
    for (rank, &i) in order.iter().enumerate() {
        out[i].rank = rank + 1;
    }
    out
}

pub struct Opts<'a> {
    pub worst: usize,
    pub csv_top: usize,
    pub fps: f64,
    pub ew: usize,
    pub eh: usize,
    pub model_ms: &'a HashMap<u32, f64>,
    pub scene: &'a Scene<'a>,
    pub raw: &'a HashMap<u32, RawMasks>,
    pub lag_for: &'a dyn Fn(&Variant) -> usize,
    pub frame_ms: f64,
}

fn opt(v: Option<f32>) -> String {
    v.map_or(String::new(), |x| format!("{x:.3}"))
}

fn variants_csv(results: &[VariantResult]) -> String {
    let mut s = String::from(
        "rank,name,long_side,every_n,alpha,timing,edge_radius,lag_frames,model_ms,cost_ms,loss,mean_badness,p95_badness,\
         person_leak_soft_pct,person_miss_soft_pct,person_iou,empty_leak_soft_pct,still_leak_soft_pct,still_miss_soft_pct,still_flicker,\
         still_flip_pct,rowing_leak_soft_pct,rowing_miss_soft_pct,rowing_flicker,rowing_leak_fast_pct,rowing_leak_slow_pct,\
         lateral_lag_frames,lateral_lag_ms,lateral_rms_before_pct,lateral_rms_after_pct\n",
    );
    let mut sorted: Vec<&VariantResult> = results.iter().collect();
    sorted.sort_by_key(|r| r.rank);
    for r in sorted {
        let _ = writeln!(
            s,
            "{},{},{},{},{:.2},{:?},{},{},{:.2},{:.2},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{},{},{},{}",
            r.rank, r.name, r.long_side, r.every_n, r.alpha, r.timing, r.edge_radius, r.lag_frames, r.model_ms, r.cost_ms, r.loss,
            r.mean_badness, r.p95_badness, r.person_leak_soft_pct, r.person_miss_soft_pct, r.person_iou, r.empty.leak_soft_pct,
            r.still.leak_soft_pct, r.still.miss_soft_pct, r.still.flicker, r.still.flip_pct, r.rowing.leak_soft_pct,
            r.rowing.miss_soft_pct, r.rowing.flicker, r.rowing_leak_fast_pct, r.rowing_leak_slow_pct,
            opt(r.lateral_lag_frames), opt(r.lateral_lag_ms), opt(r.lateral_rms_before_pct), opt(r.lateral_rms_after_pct),
        );
    }
    s
}

fn frames_csv(scores: &[FrameScore], gts: &[Gt], phases: &Phases, w: usize, h: usize, fps: f64) -> String {
    let mut s = String::from(
        "frame,time_s,phase,person_area_pct,person_cx,speed_pct_per_frame,gain_r,gain_g,gain_b,leak_pct,leak_soft_pct,miss_pct,miss_soft_pct,iou,flicker,flip_pct,mask_cx,cx_error_pct,badness\n",
    );
    for (i, sc) in scores.iter().enumerate() {
        let g = &gts[i];
        let speed = if i == 0 { f32::NAN } else { (g.cx - gts[i - 1].cx).abs() * 100.0 };
        let f = |x: f32| if x.is_finite() { format!("{x:.4}") } else { String::new() };
        let _ = writeln!(
            s,
            "{},{:.3},{},{:.3},{},{},{:.3},{:.3},{:.3},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{:.4},{},{},{:.4}",
            i, i as f64 / fps, phases.of(i), g.area as f32 / (w * h) as f32 * 100.0, f(g.cx), f(speed),
            g.gain[0], g.gain[1], g.gain[2], sc.leak_pct, sc.leak_soft_pct, sc.miss_pct, sc.miss_soft_pct, sc.iou,
            sc.flicker, sc.flip_pct, f(sc.cx), f((sc.cx - g.cx) * 100.0), sc.badness(),
        );
    }
    s
}

/// The worst frames by badness, at least half a second apart so one bad moment fills one tile.
fn worst_frames(scores: &[FrameScore], phases: &Phases, k: usize, fps: f64) -> Vec<usize> {
    let mut order: Vec<usize> = (0..scores.len()).filter(|&i| phases.of(i) != "edge").collect();
    order.sort_by(|&a, &b| scores[b].badness().total_cmp(&scores[a].badness()));
    let gap = (fps / 2.0).ceil() as usize;
    let mut picked: Vec<usize> = Vec::new();
    for i in order {
        if picked.iter().all(|&p| p.abs_diff(i) >= gap) {
            picked.push(i);
            if picked.len() == k {
                break;
            }
        }
    }
    picked.sort_unstable();
    picked
}

const LEGEND: &str = "RED = ROOM LEFT SHARP   BLUE = PERSON BLURRED   GREEN = PERSON KEPT SHARP";

#[allow(clippy::too_many_arguments)]
fn contact_sheet(
    out: &Path,
    title: &str,
    v: &Variant,
    result: &VariantResult,
    scores: &[FrameScore],
    gts: &[Gt],
    phases: &Phases,
    thumbs: &[Vec<u8>],
    o: &Opts,
) -> Result<()> {
    let picked = worst_frames(scores, phases, o.worst, o.fps);
    let (_, kept) = run_variant(v, &o.raw[&v.long_side], (o.lag_for)(v), o.scene, &picked);
    let tiles: Vec<(Vec<u8>, String)> = picked
        .iter()
        .map(|&i| {
            let alpha = &kept.iter().find(|(t, _)| *t == i).expect("kept frame").1;
            let g = &gts[i];
            let label = format!(
                "F{i} {:.1}S {} L{:.1} M{:.1}",
                i as f64 / o.fps,
                phases.of(i).to_uppercase(),
                scores[i].leak_soft_pct,
                scores[i].miss_soft_pct
            );
            (annotate(&thumbs[i], Some(alpha), &g.person, &g.outer, &g.inner), label)
        })
        .collect();
    let cols = 4.min(tiles.len().max(1));
    let head = format!("{title}: {}  LOSS {:.2}", result.name, result.loss);
    sheet(&head, LEGEND, &tiles, o.ew, o.eh, cols).write_png(out)
}

fn fmt(x: f32, d: usize) -> String {
    if x.is_finite() {
        format!("{x:.d$}")
    } else {
        "-".into()
    }
}

fn timing_label(t: Timing) -> &'static str {
    match t {
        Timing::Same => "Same frame",
        Timing::Previous => "Previous frame",
    }
}

fn row(r: &VariantResult, tag: &str) -> String {
    let lag = r.lateral_lag_ms.map_or("-".into(), |l| format!("{l:.0} ms"));
    format!(
        "| {tag} | `{}` | {} | {} | {:.2} | {} | {} | {:.2} | {:.2} | {:.2} | {:.2} | {} | {:.1} |\n",
        r.name, r.long_side, r.every_n, r.alpha, timing_label(r.timing), r.edge_radius, r.loss, r.person_leak_soft_pct,
        r.person_miss_soft_pct, r.still.flicker, lag, r.cost_ms,
    )
}

const TABLE_HEAD: &str = "| | variant | mask size | every Nth | smoothing | timing | edge r | loss | leak % | miss % | flicker % | lag | model ms/frame |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|\n";

fn lever_table(results: &[VariantResult]) -> String {
    let mut s = String::new();
    type Key = fn(&VariantResult) -> String;
    let levers: [(&str, Key); 5] = [
        ("Mask size (long side)", |r| format!("{:03}", r.long_side)),
        ("Run the model every Nth frame", |r| r.every_n.to_string()),
        ("Mask smoothing (weight of newest)", |r| format!("{:.2}", r.alpha)),
        ("Mask timing", |r| timing_label(r.timing).to_owned()),
        ("Edge softening radius (0 = off)", |r| r.edge_radius.to_string()),
    ];
    for (name, key) in levers {
        let mut groups: std::collections::BTreeMap<String, Vec<&VariantResult>> = Default::default();
        for r in results {
            groups.entry(key(r)).or_default().push(r);
        }
        let _ = writeln!(s, "**{name}**\n\n| value | variants | mean loss | best loss | mean leak % | mean miss % | mean flicker % |\n|---|---|---|---|---|---|---|");
        for (value, g) in groups {
            let m = |f: fn(&VariantResult) -> f32| mean(g.iter().map(|r| f(r)));
            let best = g.iter().map(|r| r.loss).fold(f32::MAX, f32::min);
            let _ = writeln!(
                s,
                "| {} | {} | {:.2} | {:.2} | {:.2} | {:.2} | {:.2} |",
                value.trim_start_matches('0'),
                g.len(),
                m(|r| r.loss),
                best,
                m(|r| r.person_leak_soft_pct),
                m(|r| r.person_miss_soft_pct),
                m(|r| r.still.flicker)
            );
        }
        s.push('\n');
    }
    s
}

#[allow(clippy::too_many_arguments)]
pub fn write_all(
    out: &Path,
    clip: &Path,
    sweep: &Sweep,
    results: &[VariantResult],
    scored: &[Vec<FrameScore>],
    gts: &[Gt],
    phases: &Phases,
    health: &Health,
    thumbs: &[Vec<u8>],
    reference: &Reference,
    o: &Opts,
) -> Result<()> {
    let by_rank: Vec<usize> = {
        let mut v: Vec<usize> = (0..results.len()).collect();
        v.sort_by_key(|&i| results[i].rank);
        v
    };
    let deployed_i = 0;
    let best_i = by_rank[0];
    let deployed = &results[deployed_i];
    let best = &results[best_i];

    std::fs::write(out.join("variants.csv"), variants_csv(results))?;
    let mut csv_ids = vec![deployed_i, best_i];
    csv_ids.extend(by_rank.iter().copied().take(o.csv_top));
    csv_ids.dedup();
    let mut seen = std::collections::HashSet::new();
    let mut csv_files = Vec::new();
    for &i in &csv_ids {
        if !seen.insert(i) {
            continue;
        }
        let tag = if i == deployed_i { "deployed".to_owned() } else if i == best_i { "best".to_owned() } else { format!("rank{}", results[i].rank) };
        let file = format!("frames-{tag}-{}.csv", results[i].name);
        std::fs::write(out.join(&file), frames_csv(&scored[i], gts, phases, o.ew, o.eh, o.fps))?;
        csv_files.push(file);
    }

    // Contact sheets of each one's worst frames.
    contact_sheet(&out.join("contact-deployed.png"), "DEPLOYED", &sweep.variants[deployed_i], deployed, &scored[deployed_i], gts, phases, thumbs, o)?;
    contact_sheet(&out.join("contact-best.png"), "BEST", &sweep.variants[best_i], best, &scored[best_i], gts, phases, thumbs, o)?;

    // Ground-truth check: the reference and frames spread across the clip, person in green.
    let mut tiles: Vec<(Vec<u8>, String)> = Vec::new();
    let refrgb: Vec<u8> = reference.rgb.iter().map(|v| (v * 255.0).round() as u8).collect();
    tiles.push((refrgb, "EMPTY-ROOM REFERENCE".into()));
    let usable: Vec<usize> = (0..gts.len()).filter(|&i| phases.of(i) != "edge").collect();
    let picks = 11.min(usable.len());
    for k in 0..picks {
        let i = usable[k * (usable.len() - 1) / picks.max(2).saturating_sub(1).max(1)];
        let g = &gts[i];
        tiles.push((annotate(&thumbs[i], None, &g.person, &g.outer, &g.inner), format!("F{i} {} AREA {:.0}%", phases.of(i).to_uppercase(), g.area as f32 / (o.ew * o.eh) as f32 * 100.0)));
    }
    sheet("GROUND TRUTH CHECK", "GREEN = PERSON FOUND BY DIFFERING FROM THE EMPTY ROOM   YELLOW = UNCERTAIN OUTLINE BAND (NOT SCORED)", &tiles, o.ew, o.eh, 4)
        .write_png(&out.join("ground-truth-check.png"))?;

    // summary.json
    #[derive(Serialize)]
    struct Summary<'a> {
        clip: String,
        fps: f64,
        health: &'a Health,
        deployed: &'a VariantResult,
        best: &'a VariantResult,
        top: Vec<&'a VariantResult>,
        variants: usize,
    }
    let summary = Summary {
        clip: clip.display().to_string(),
        fps: o.fps,
        health,
        deployed,
        best,
        top: by_rank.iter().take(10).map(|&i| &results[i]).collect(),
        variants: results.len(),
    };
    std::fs::write(out.join("summary.json"), serde_json::to_string_pretty(&summary)?)?;

    // Picks beyond the single best.
    let within_cost = by_rank.iter().map(|&i| &results[i]).find(|r| r.cost_ms <= deployed.cost_ms + 1e-9);
    let cheap = {
        let limit = best.loss * 1.10;
        results.iter().filter(|r| r.loss <= limit).min_by(|a, b| a.cost_ms.total_cmp(&b.cost_ms).then(a.loss.total_cmp(&b.loss)))
    };
    let same_best = by_rank.iter().map(|&i| &results[i]).find(|r| r.timing == Timing::Same);
    let prev_best = by_rank.iter().map(|&i| &results[i]).find(|r| r.timing == Timing::Previous);

    let mut md = String::new();
    let _ = writeln!(md, "# Person Blur evaluation\n");
    let _ = writeln!(md, "Clip `{}`, {} frames at {:.1} fps, scored on a {}x{} grid, {} settings variants.\n", clip.display(), health.frames, o.fps, o.ew, o.eh, results.len());
    let _ = writeln!(md, "## Verdict\n");
    let gain = |a: f32, b: f32| if a > 0.0 { (1.0 - b / a) * 100.0 } else { 0.0 };
    let _ = writeln!(
        md,
        "Best combination for this clip: **{}**. Against what OBS runs today it cuts the combined loss by {:.0}% (leak {:.2}% -> {:.2}% of the frame, missed person {:.2}% -> {:.2}%, still-phase flicker {:.2}% -> {:.2}%).\n",
        best.name, gain(deployed.loss, best.loss), deployed.person_leak_soft_pct, best.person_leak_soft_pct,
        deployed.person_miss_soft_pct, best.person_miss_soft_pct, deployed.still.flicker, best.still.flicker,
    );
    let _ = writeln!(md, "Set in OBS (Webcam > Filters > Person Blur):\n");
    let _ = writeln!(md, "| OBS setting | deployed | best |\n|---|---|---|");
    let _ = writeln!(md, "| Mask size (long side) | {} | **{}** |", deployed.long_side, best.long_side);
    let _ = writeln!(md, "| Run the model every Nth frame | {} | **{}** |", deployed.every_n, best.every_n);
    let _ = writeln!(md, "| Mask smoothing | {:.2} | **{:.2}** |", deployed.alpha, best.alpha);
    let _ = writeln!(md, "| Mask timing | {} | **{}** |", timing_label(deployed.timing), timing_label(best.timing));
    let _ = writeln!(md, "| Soften the person's edge / radius | {} | **{}** |\n", if deployed.edge_radius > 0 { format!("on / {}", deployed.edge_radius) } else { "off".into() }, if best.edge_radius > 0 { format!("on / {}", best.edge_radius) } else { "off".into() });
    let _ = writeln!(md, "### Other picks\n\n{TABLE_HEAD}");
    let mut picks = String::new();
    picks.push_str(&row(deployed, "deployed"));
    picks.push_str(&row(best, "best"));
    if let Some(r) = within_cost {
        picks.push_str(&row(r, "best at no more CPU than deployed"));
    }
    if let Some(r) = cheap {
        picks.push_str(&row(r, "cheapest within 10% of best"));
    }
    if let Some(r) = prev_best {
        picks.push_str(&row(r, "best with Previous frame"));
    }
    if let Some(r) = same_best {
        picks.push_str(&row(r, "best with Same frame"));
    }
    // Drop the header's trailing blank line handling: the table head ends with a newline.
    let md_len = md.trim_end().len();
    md.truncate(md_len);
    md.push('\n');
    md.push_str(&picks);
    let _ = writeln!(md, "\n`loss` = mean(2 x leak + miss) over the person frames + 0.5 x its 95th percentile + 0.5 x still-phase flicker; all in percent of the frame. `leak %` and `miss %` are means over the still and rowing frames. `lag` is how far the mask's sideways position trails the rower while rowing. `model ms/frame` is one model run divided by how many frames share it, measured here with nothing else running.\n");
    let _ = writeln!(md, "## Top 10\n\n{TABLE_HEAD}");
    let md_len = md.trim_end().len();
    md.truncate(md_len);
    md.push('\n');
    for &i in by_rank.iter().take(10) {
        md.push_str(&row(&results[i], &format!("#{}", results[i].rank)));
    }
    let _ = writeln!(md, "\nDeployed variant ranks #{} of {}.\n", deployed.rank, results.len());
    let _ = writeln!(md, "## Where the deployed settings fail\n");
    let _ = writeln!(md, "| phase | frames | leak % | miss % | IoU | flicker % | flips % |\n|---|---|---|---|---|---|---|");
    for (name, p) in [("empty room", &deployed.empty), ("rower still", &deployed.still), ("rowing", &deployed.rowing)] {
        let _ = writeln!(md, "| {name} | {} | {} | {} | {} | {} | {} |", p.frames, fmt(p.leak_soft_pct, 2), fmt(p.miss_soft_pct, 2), fmt(p.iou, 3), fmt(p.flicker, 2), fmt(p.flip_pct, 2));
    }
    let _ = writeln!(
        md,
        "\nWhile rowing, leakage is {} % of the frame when the rower moves sideways fastest and {} % when slowest. The mask trails the rower by {} frames ({} ms), which leaves {} % of the frame width of position error ({} % once the delay is taken out).\n",
        fmt(deployed.rowing_leak_fast_pct, 2), fmt(deployed.rowing_leak_slow_pct, 2),
        deployed.lateral_lag_frames.map_or("-".into(), |l| format!("{l:.1}")), deployed.lateral_lag_ms.map_or("-".into(), |l| format!("{l:.0}")),
        fmt(deployed.lateral_rms_before_pct.unwrap_or(f32::NAN), 2), fmt(deployed.lateral_rms_after_pct.unwrap_or(f32::NAN), 2),
    );
    let _ = writeln!(md, "Worst frames: `contact-deployed.png` (deployed) and `contact-best.png` (best).\n");
    let _ = writeln!(md, "## What each lever does\n\nMeans over every variant that shares the value, so a lever's effect is not tangled with the others.\n\n{}", lever_table(results));
    let _ = writeln!(md, "## Is the ground truth sound?\n");
    let _ = writeln!(md, "Check `ground-truth-check.png` first: green should sit on the rower and nothing else.\n");
    let _ = writeln!(md, "| check | value |\n|---|---|");
    let _ = writeln!(md, "| frames per segment | {} |", health.phase_frames.iter().map(|(n, c)| format!("{n} {c}")).collect::<Vec<_>>().join(", "));
    let _ = writeln!(md, "| camera noise in the empty room (median, % of full scale) | {} |", fmt(health.noise_median_pct, 2));
    let _ = writeln!(md, "| empty room drift between its halves (%) | {} |", fmt(health.reference_drift_pct, 2));
    let _ = writeln!(md, "| person area found in the empty segment (should be ~0) | {} % |", fmt(health.empty_person_area_pct, 2));
    let _ = writeln!(md, "| person area while still / rowing | {} % / {} % |", fmt(health.still_person_area_pct, 1), fmt(health.rowing_person_area_pct, 1));
    let _ = writeln!(md, "| sideways travel of the rower (% of width) | {} |", fmt(health.rowing_cx_range_pct, 1));
    let _ = writeln!(md, "| exposure gain range tracked | {:.2} to {:.2} |\n", health.gain_min, health.gain_max);
    for w in &health.warnings {
        let _ = writeln!(md, "> **Warning:** {w}\n");
    }
    let _ = writeln!(md, "## How it is measured\n");
    md.push_str(
        "- **Ground truth.** Pixels that differ from the empty-room reference (after tracking exposure drift) are the person; speckle is removed, gaps closed and holes filled. A 3-pixel band around the outline is not scored either way, because both the ground truth and the mask are soft there.\n\
         - **Mask.** The plugin's own pipeline: the model's output at the mask size, refreshed every Nth frame, temporally smoothed every frame, edge-softened, and multiplied the way the composite does (`m x softened m`). Previous frame timing draws each frame with the mask from `lag` frames earlier, where `lag` is one frame or the model's run time rounded up to whole frames, whichever is more.\n\
         - **Leak** is background (outside the band) the mask leaves sharp; **miss** is person (inside the band) the mask blurs. Soft versions weight by alpha.\n\
         - **Flicker** is the mean frame-to-frame change of the mask; in the still segment the person does not move, so all of it is mask noise.\n\
         - **Lag** is the shift that best aligns the mask's sideways centroid with the person's.\n\n",
    );
    let _ = writeln!(md, "## Files\n\n- `variants.csv`: every variant, ranked, with all its numbers\n- per-frame CSVs: {}\n- `contact-deployed.png`, `contact-best.png`, `ground-truth-check.png`\n- `summary.json`", csv_files.iter().map(|f| format!("`{f}`")).collect::<Vec<_>>().join(", "));
    std::fs::write(out.join("summary.md"), md)?;

    println!("best: {} (loss {:.2} vs deployed {:.2}, rank of deployed #{})", best.name, best.loss, deployed.loss, deployed.rank);
    println!("wrote {}", out.join("summary.md").display());
    let _ = o.model_ms;
    let _ = o.frame_ms;
    Ok(())
}
