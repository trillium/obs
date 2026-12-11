//! Ground truth from an empty-frame reference: the pixels of a frame that differ from the
//! empty room are the person. Everything here works on the evaluation grid, a downscaled copy
//! of the clip, as 8-bit interleaved RGB.

use rayon::prelude::*;

/// Knobs of the reference-difference ground truth.
#[derive(Clone, Debug)]
pub struct GtParams {
    /// Smallest per-channel difference from the reference that counts as "differs", 0..1.
    pub threshold: f32,
    /// A pixel's threshold is at least this many of its own temporal standard deviations.
    pub sigma_k: f32,
    /// Radius of the morphological closing that joins a person split by matching colours.
    pub close_radius: usize,
    /// Half-width of the uncertain band around the person's outline, which is scored neither
    /// as leakage nor as a miss.
    pub band: usize,
    /// Components smaller than this share of the largest one are dropped as stray motion.
    pub min_component: f32,
}

impl Default for GtParams {
    fn default() -> Self {
        Self { threshold: 0.08, sigma_k: 4.0, close_radius: 5, band: 3, min_component: 0.15 }
    }
}

/// The empty room: per-pixel median colour and noise.
pub struct Reference {
    pub w: usize,
    pub h: usize,
    /// Interleaved RGB in 0..1.
    pub rgb: Vec<f32>,
    /// Largest per-channel temporal standard deviation of each pixel across the empty frames.
    pub sigma: Vec<f32>,
}

pub fn build_reference(frames: &[&[u8]], w: usize, h: usize) -> Reference {
    assert!(!frames.is_empty(), "the empty window has no frames");
    let n = frames.len();
    let mut rgb = vec![0.0f32; w * h * 3];
    let mut sigma = vec![0.0f32; w * h];
    rgb.par_chunks_mut(3).zip(sigma.par_iter_mut()).enumerate().for_each(|(i, (px, sg))| {
        let mut vals = vec![0u8; n];
        let mut worst = 0.0f32;
        for c in 0..3 {
            for (k, f) in frames.iter().enumerate() {
                vals[k] = f[i * 3 + c];
            }
            let mean = vals.iter().map(|&v| v as f32).sum::<f32>() / n as f32;
            let var = vals.iter().map(|&v| (v as f32 - mean).powi(2)).sum::<f32>() / n as f32;
            worst = worst.max(var.sqrt() / 255.0);
            let mid = n / 2;
            vals.select_nth_unstable(mid);
            px[c] = vals[mid] as f32 / 255.0;
        }
        *sg = worst;
    });
    Reference { w, h, rgb, sigma }
}

impl Reference {
    /// Mean absolute difference between this reference and another built from other frames.
    pub fn drift_from(&self, other: &Reference) -> f32 {
        let sum: f32 = self.rgb.iter().zip(&other.rgb).map(|(a, b)| (a - b).abs()).sum();
        sum / self.rgb.len() as f32
    }
}

/// Per-channel gain that maps the reference onto this frame: the median of frame / reference
/// over background pixels, which absorbs the camera's exposure and white-balance drift
/// (a person walking in changes the metering).
fn estimate_gain(frame: &[u8], r: &Reference, exclude: Option<&[u8]>) -> [f32; 3] {
    let mut out = [1.0f32; 3];
    for c in 0..3 {
        let mut ratios = Vec::new();
        for y in (0..r.h).step_by(3) {
            for x in (0..r.w).step_by(3) {
                let i = y * r.w + x;
                if exclude.is_some_and(|e| e[i] != 0) {
                    continue;
                }
                let reference = r.rgb[i * 3 + c];
                if reference > 0.08 {
                    ratios.push(frame[i * 3 + c] as f32 / 255.0 / reference);
                }
            }
        }
        if ratios.len() >= 50 {
            let mid = ratios.len() / 2;
            ratios.select_nth_unstable_by(mid, |a, b| a.total_cmp(b));
            out[c] = ratios[mid].clamp(0.5, 2.0);
        }
    }
    out
}

fn differs(frame: &[u8], r: &Reference, gain: [f32; 3], p: &GtParams) -> Vec<u8> {
    let mut out = vec![0u8; r.w * r.h];
    for (i, o) in out.iter_mut().enumerate() {
        let thr = p.threshold.max(p.sigma_k * r.sigma[i]);
        let d = (0..3)
            .map(|c| (frame[i * 3 + c] as f32 / 255.0 - r.rgb[i * 3 + c] * gain[c]).abs())
            .fold(0.0f32, f32::max);
        *o = (d > thr) as u8;
    }
    out
}

/// Square-element dilation (`grow`) or erosion of a 0/1 mask; outside the frame counts as
/// background for dilation and as person for erosion, so a person cut by the frame edge keeps
/// its edge.
pub fn morph(src: &[u8], w: usize, h: usize, r: usize, grow: bool) -> Vec<u8> {
    if r == 0 {
        return src.to_vec();
    }
    let outside = if grow { 0 } else { 1 };
    let pick = |a: u8, b: u8| if grow { a.max(b) } else { a.min(b) };
    let mut tmp = vec![0u8; src.len()];
    for y in 0..h {
        for x in 0..w {
            let mut v = if grow { 0 } else { 1 };
            for k in x as isize - r as isize..=x as isize + r as isize {
                let s = if k < 0 || k >= w as isize { outside } else { src[y * w + k as usize] };
                v = pick(v, s);
            }
            tmp[y * w + x] = v;
        }
    }
    let mut out = vec![0u8; src.len()];
    for y in 0..h {
        for x in 0..w {
            let mut v = if grow { 0 } else { 1 };
            for k in y as isize - r as isize..=y as isize + r as isize {
                let s = if k < 0 || k >= h as isize { outside } else { tmp[k as usize * w + x] };
                v = pick(v, s);
            }
            out[y * w + x] = v;
        }
    }
    out
}

/// Marks background that cannot reach the frame border as person (the person's holes).
fn fill_holes(mask: &mut [u8], w: usize, h: usize) {
    let mut reached = vec![false; w * h];
    let mut stack = Vec::new();
    let seed = |x: usize, y: usize, stack: &mut Vec<usize>, reached: &mut [bool]| {
        let i = y * w + x;
        if mask[i] == 0 && !reached[i] {
            reached[i] = true;
            stack.push(i);
        }
    };
    for x in 0..w {
        seed(x, 0, &mut stack, &mut reached);
        seed(x, h - 1, &mut stack, &mut reached);
    }
    for y in 0..h {
        seed(0, y, &mut stack, &mut reached);
        seed(w - 1, y, &mut stack, &mut reached);
    }
    while let Some(i) = stack.pop() {
        let (x, y) = (i % w, i / w);
        let mut push = |nx: isize, ny: isize| {
            if nx >= 0 && ny >= 0 && (nx as usize) < w && (ny as usize) < h {
                let j = ny as usize * w + nx as usize;
                if mask[j] == 0 && !reached[j] {
                    reached[j] = true;
                    stack.push(j);
                }
            }
        };
        push(x as isize - 1, y as isize);
        push(x as isize + 1, y as isize);
        push(x as isize, y as isize - 1);
        push(x as isize, y as isize + 1);
    }
    for (m, r) in mask.iter_mut().zip(&reached) {
        if !r {
            *m = 1;
        }
    }
}

/// Keeps the largest 4-connected component and any other at least `min_share` of its size.
fn keep_main_components(mask: &mut [u8], w: usize, h: usize, min_share: f32) {
    let mut label = vec![0u32; w * h];
    let mut sizes = vec![0usize];
    let mut stack = Vec::new();
    for start in 0..w * h {
        if mask[start] == 0 || label[start] != 0 {
            continue;
        }
        let id = sizes.len() as u32;
        sizes.push(0);
        label[start] = id;
        stack.push(start);
        while let Some(i) = stack.pop() {
            sizes[id as usize] += 1;
            let (x, y) = (i % w, i / w);
            let mut visit = |nx: isize, ny: isize| {
                if nx >= 0 && ny >= 0 && (nx as usize) < w && (ny as usize) < h {
                    let j = ny as usize * w + nx as usize;
                    if mask[j] != 0 && label[j] == 0 {
                        label[j] = id;
                        stack.push(j);
                    }
                }
            };
            visit(x as isize - 1, y as isize);
            visit(x as isize + 1, y as isize);
            visit(x as isize, y as isize - 1);
            visit(x as isize, y as isize + 1);
        }
    }
    let largest = sizes.iter().copied().max().unwrap_or(0);
    let floor = (largest as f32 * min_share).ceil() as usize;
    for (m, l) in mask.iter_mut().zip(&label) {
        if *l != 0 && sizes[*l as usize] < floor.max(1) {
            *m = 0;
        }
    }
}

/// One frame's ground truth and its derived zones.
pub struct Gt {
    /// 1 where the person is.
    pub person: Vec<u8>,
    /// `person` grown by the band: outside it is background for certain.
    pub outer: Vec<u8>,
    /// `person` shrunk by the band: inside it is person for certain.
    pub inner: Vec<u8>,
    pub gain: [f32; 3],
    pub area: usize,
    /// Centroid of the person as a share of the frame width, NaN when there is none.
    pub cx: f32,
}

pub fn ground_truth(frame: &[u8], r: &Reference, p: &GtParams) -> Gt {
    let (w, h) = (r.w, r.h);
    let mut gain = [1.0f32; 3];
    let mut exclude: Option<Vec<u8>> = None;
    let mut person = vec![0u8; w * h];
    for _ in 0..3 {
        gain = estimate_gain(frame, r, exclude.as_deref());
        let mut m = differs(frame, r, gain, p);
        m = morph(&morph(&m, w, h, 1, false), w, h, 1, true);
        m = morph(&morph(&m, w, h, p.close_radius, true), w, h, p.close_radius, false);
        fill_holes(&mut m, w, h);
        keep_main_components(&mut m, w, h, p.min_component);
        exclude = Some(morph(&m, w, h, 4, true));
        person = m;
    }
    let area = person.iter().map(|&v| v as usize).sum();
    let cx = if area == 0 {
        f32::NAN
    } else {
        let mut sum = 0.0f64;
        for (i, &v) in person.iter().enumerate() {
            if v != 0 {
                sum += (i % w) as f64 + 0.5;
            }
        }
        (sum / area as f64 / w as f64) as f32
    };
    Gt {
        outer: morph(&person, w, h, p.band, true),
        inner: morph(&person, w, h, p.band, false),
        person,
        gain,
        area,
        cx,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn flat(w: usize, h: usize, v: u8) -> Vec<u8> {
        vec![v; w * h * 3]
    }

    fn paint(frame: &mut [u8], w: usize, x0: usize, x1: usize, y0: usize, y1: usize, v: u8) {
        for y in y0..y1 {
            for x in x0..x1 {
                for c in 0..3 {
                    frame[(y * w + x) * 3 + c] = v;
                }
            }
        }
    }

    #[test]
    fn a_painted_block_is_found_and_a_global_exposure_change_is_not() {
        let (w, h) = (64, 48);
        let empty = flat(w, h, 100);
        let r = build_reference(&[&empty, &empty, &empty], w, h);
        // The room gets 20% brighter, and a dark block steps in.
        let mut frame = flat(w, h, 120);
        paint(&mut frame, w, 20, 40, 10, 40, 30);
        let gt = ground_truth(&frame, &r, &GtParams::default());
        let block = 20 * 30;
        assert!((gt.area as f32 - block as f32).abs() < block as f32 * 0.15, "area {}", gt.area);
        assert!((gt.cx - 30.0 / 64.0).abs() < 0.02, "cx {}", gt.cx);
        assert!(gt.gain[0] > 1.1 && gt.gain[0] < 1.3, "gain {:?}", gt.gain);
    }

    #[test]
    fn a_block_of_background_colour_inside_the_person_is_filled() {
        let (w, h) = (64, 48);
        let empty = flat(w, h, 100);
        let r = build_reference(&[&empty, &empty, &empty], w, h);
        let mut frame = flat(w, h, 100);
        paint(&mut frame, w, 16, 48, 8, 40, 220);
        paint(&mut frame, w, 28, 34, 20, 26, 100); // same colour as the room
        let gt = ground_truth(&frame, &r, &GtParams::default());
        assert_eq!(gt.person[23 * w + 30], 1, "the hole was not filled");
    }

    #[test]
    fn a_small_stray_blob_is_dropped() {
        let (w, h) = (64, 48);
        let empty = flat(w, h, 100);
        let r = build_reference(&[&empty, &empty, &empty], w, h);
        let mut frame = flat(w, h, 100);
        paint(&mut frame, w, 16, 48, 8, 40, 220);
        paint(&mut frame, w, 2, 6, 2, 6, 220);
        let gt = ground_truth(&frame, &r, &GtParams::default());
        assert_eq!(gt.person[3 * w + 3], 0);
        assert_eq!(gt.person[20 * w + 30], 1);
    }
}
