//! Per-frame scoring of a mask against the ground truth, lateral-motion lag, and aggregates.

use person_blur::mask::{sharp_weight, Mask};

use crate::gt::Gt;

/// The compositing weight the plugin draws with (`sharp_weight`: 1 keeps the sharp frame, 0
/// shows the blur) on the evaluation grid, from the smoothed mask and its edge-softened copy.
pub fn alpha_on_grid(mask: &Mask, soft: &Mask, softening: bool, w: usize, h: usize) -> Vec<f32> {
    let mut out = vec![0.0f32; w * h];
    for y in 0..h {
        let v = (y as f32 + 0.5) / h as f32;
        for x in 0..w {
            let u = (x as f32 + 0.5) / w as f32;
            out[y * w + x] = sharp_weight(mask.sample(u, v), soft.sample(u, v), softening);
        }
    }
    out
}

#[derive(Clone, Copy, Debug, Default, serde::Serialize)]
pub struct FrameScore {
    /// Background pixels drawn sharp (alpha over 0.5), outside the person's uncertain band,
    /// as a percentage of the frame.
    pub leak_pct: f32,
    /// The same with partial credit: summed alpha over those background pixels.
    pub leak_soft_pct: f32,
    /// Person pixels drawn blurred (alpha under 0.5), inside the certain person area.
    pub miss_pct: f32,
    pub miss_soft_pct: f32,
    /// Overlap of the sharp area (alpha over 0.5) with the person.
    pub iou: f32,
    /// Mean absolute change of alpha since the previous frame, in percent.
    pub flicker: f32,
    /// Share of pixels whose alpha crossed 0.5 since the previous frame, in percent.
    pub flip_pct: f32,
    /// Alpha-weighted centroid x as a share of the frame width, NaN when nothing is sharp.
    pub cx: f32,
}

impl FrameScore {
    /// What the ranking minimises on one frame: a leaked pixel costs twice a missed one,
    /// because the point is that the room is never visible.
    pub fn badness(&self) -> f32 {
        2.0 * self.leak_soft_pct + self.miss_soft_pct
    }
}

pub fn score_frame(alpha: &[f32], prev: Option<&[f32]>, gt: &Gt, w: usize, h: usize) -> FrameScore {
    let n = (w * h) as f32;
    let (mut leak, mut leak_soft, mut miss, mut miss_soft) = (0usize, 0.0f64, 0usize, 0.0f64);
    let (mut inter, mut union) = (0usize, 0usize);
    let (mut wsum, mut xsum) = (0.0f64, 0.0f64);
    for (i, &a) in alpha.iter().enumerate() {
        let sharp = a > 0.5;
        let person = gt.person[i] != 0;
        if sharp && person {
            inter += 1;
        }
        if sharp || person {
            union += 1;
        }
        if gt.outer[i] == 0 {
            leak_soft += a as f64;
            leak += sharp as usize;
        }
        if gt.inner[i] != 0 {
            miss_soft += (1.0 - a) as f64;
            miss += !sharp as usize;
        }
        wsum += a as f64;
        xsum += a as f64 * ((i % w) as f64 + 0.5);
    }
    let (flicker, flip_pct) = match prev {
        Some(p) => {
            let mut d = 0.0f64;
            let mut flips = 0usize;
            for (a, b) in alpha.iter().zip(p) {
                d += (a - b).abs() as f64;
                flips += ((*a > 0.5) != (*b > 0.5)) as usize;
            }
            ((d / n as f64 * 100.0) as f32, (flips as f32 / n * 100.0))
        }
        None => (0.0, 0.0),
    };
    FrameScore {
        leak_pct: leak as f32 / n * 100.0,
        leak_soft_pct: leak_soft as f32 / n * 100.0,
        miss_pct: miss as f32 / n * 100.0,
        miss_soft_pct: miss_soft as f32 / n * 100.0,
        iou: if union == 0 { 1.0 } else { inter as f32 / union as f32 },
        flicker,
        flip_pct,
        cx: if wsum > 1.0 { (xsum / wsum / w as f64) as f32 } else { f32::NAN },
    }
}

/// How many frames the mask's centroid trails the person's, from the shift of the mask series
/// that best matches the ground-truth series, searched in tenths of a frame. Returns
/// `(lag_frames, rms_before, rms_after)` with the centroid error as a share of frame width in
/// percent, or `None` when the series are too short or too still to say.
pub fn lateral_lag(truth: &[f32], mask: &[f32], max_lag: f32) -> Option<(f32, f32, f32)> {
    let n = truth.len().min(mask.len());
    let valid = |a: &[f32], i: usize| a[i].is_finite();
    let sample = |a: &[f32], t: f32| -> Option<f32> {
        if t < 0.0 || t > (n - 1) as f32 {
            return None;
        }
        let i = t.floor() as usize;
        let f = t - i as f32;
        let j = (i + 1).min(n - 1);
        if !valid(a, i) || !valid(a, j) {
            return None;
        }
        Some(a[i] * (1.0 - f) + a[j] * f)
    };
    let rms = |shift: f32| -> Option<f32> {
        let (mut sum, mut count) = (0.0f64, 0usize);
        for t in 0..n {
            if !valid(truth, t) {
                continue;
            }
            if let Some(m) = sample(mask, t as f32 + shift) {
                sum += ((truth[t] - m) as f64).powi(2);
                count += 1;
            }
        }
        (count >= n / 2 && count >= 10).then(|| (sum / count as f64).sqrt() as f32 * 100.0)
    };
    let span: Vec<f32> = truth.iter().copied().filter(|v| v.is_finite()).collect();
    let (lo, hi) = span.iter().fold((f32::MAX, f32::MIN), |(l, h), &v| (l.min(v), h.max(v)));
    if span.len() < 10 || hi - lo < 0.02 {
        return None;
    }
    let before = rms(0.0)?;
    let (mut best, mut best_err) = (0.0f32, f32::MAX);
    let steps = (max_lag * 10.0 * 2.0) as i32;
    for s in 0..=steps {
        let shift = -max_lag + s as f32 * 0.1;
        if let Some(e) = rms(shift) {
            if e < best_err {
                best_err = e;
                best = shift;
            }
        }
    }
    (best_err < f32::MAX).then_some((best, before, best_err))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_trailing_series_reports_its_delay_in_frames() {
        let truth: Vec<f32> = (0..120).map(|t| 0.5 + 0.2 * (t as f32 * 0.15).sin()).collect();
        let mask: Vec<f32> = (0..120).map(|t| 0.5 + 0.2 * ((t as f32 - 3.0) * 0.15).sin()).collect();
        let (lag, before, after) = lateral_lag(&truth, &mask, 8.0).unwrap();
        assert!((lag - 3.0).abs() < 0.15, "lag {lag}");
        assert!(after < before * 0.2, "{before} -> {after}");
    }

    #[test]
    fn a_still_person_has_no_lag_to_report() {
        let truth = vec![0.5f32; 60];
        assert!(lateral_lag(&truth, &truth, 8.0).is_none());
    }

    fn gt_of(person: Vec<u8>, w: usize, h: usize) -> Gt {
        Gt {
            outer: crate::gt::morph(&person, w, h, 1, true),
            inner: crate::gt::morph(&person, w, h, 1, false),
            area: person.iter().map(|&v| v as usize).sum(),
            cx: 0.5,
            gain: [1.0; 3],
            person,
        }
    }

    #[test]
    fn leak_and_miss_count_only_outside_the_uncertain_band() {
        let (w, h) = (20, 10);
        let mut person = vec![0u8; w * h];
        for y in 2..8 {
            for x in 5..15 {
                person[y * w + x] = 1;
            }
        }
        let gt = gt_of(person, w, h);
        // A perfect mask, then one that also keeps a 2x2 patch of room far away and drops a
        // 2x2 patch from the middle of the person.
        let mut alpha: Vec<f32> = gt.person.iter().map(|&v| v as f32).collect();
        let perfect = score_frame(&alpha, None, &gt, w, h);
        assert_eq!((perfect.leak_pct, perfect.miss_pct, perfect.iou), (0.0, 0.0, 1.0));
        for (x, y) in [(0, 0), (1, 0), (0, 1), (1, 1)] {
            alpha[y * w + x] = 1.0;
        }
        for (x, y) in [(9, 4), (10, 4), (9, 5), (10, 5)] {
            alpha[y * w + x] = 0.0;
        }
        let s = score_frame(&alpha, None, &gt, w, h);
        assert!((s.leak_pct - 4.0 / 200.0 * 100.0).abs() < 1e-4, "{}", s.leak_pct);
        assert!((s.miss_pct - 4.0 / 200.0 * 100.0).abs() < 1e-4, "{}", s.miss_pct);
        // A halo right at the person's edge is inside the band and does not count.
        let mut halo: Vec<f32> = gt.person.iter().map(|&v| v as f32).collect();
        halo[5 * w + 4] = 1.0;
        assert_eq!(score_frame(&halo, None, &gt, w, h).leak_pct, 0.0);
    }

    #[test]
    fn flicker_is_the_mean_change_from_the_previous_frame() {
        let (w, h) = (10, 10);
        let gt = gt_of(vec![0; w * h], w, h);
        let a = vec![0.0f32; w * h];
        let mut b = a.clone();
        for v in b.iter_mut().take(10) {
            *v = 1.0;
        }
        let s = score_frame(&b, Some(&a), &gt, w, h);
        assert!((s.flicker - 10.0).abs() < 1e-4 && (s.flip_pct - 10.0).abs() < 1e-4);
    }
}
