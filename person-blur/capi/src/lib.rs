//! C API over the mask half of `person-blur`: the segmentation model, temporal smoothing and
//! the edge-softening blur, all reused unchanged. See `include/person_blur.h`.

use std::ffi::{c_char, CStr};
use std::path::Path;
use std::sync::Mutex;

use anyhow::{bail, ensure, Result};
use person_blur::mask::{blur_mask, Mask, MaskSmoother};
use person_blur::segment::{segmentation_size, SelfieSegmenter};
use person_blur::{Config, Segmenter};

#[repr(C)]
#[derive(Clone, Copy)]
pub struct PbConfig {
    pub long_side: u32,
    pub every_n_frames: u32,
    pub temporal_alpha: f32,
    pub edge_softening: i32,
    pub edge_radius: u32,
}

#[no_mangle]
pub extern "C" fn pb_default_config() -> PbConfig {
    let c = Config::default();
    PbConfig {
        long_side: c.segmentation.long_side,
        every_n_frames: c.segmentation.every_n_frames,
        temporal_alpha: c.segmentation.temporal_alpha,
        edge_softening: c.edge.softening as i32,
        edge_radius: c.edge.radius,
    }
}

/// Safety: the three out pointers must be valid.
#[no_mangle]
pub unsafe extern "C" fn pb_model_size(frame_width: u32, frame_height: u32, long_side: u32, width: *mut u32, height: *mut u32) {
    let (w, h) = segmentation_size(frame_width.max(1), frame_height.max(1), long_side);
    *width = w as u32;
    *height = h as u32;
}

/// Newest mask pair, read by the render thread while the pipeline may be computing the next.
struct Output {
    mask: Option<(Mask, Mask)>,
}

struct Pipeline {
    segmenter: SelfieSegmenter,
    smoother: MaskSmoother,
    latest: Option<Mask>,
    frame_index: u64,
    every_n: u64,
    softening: bool,
    edge_radius: u32,
}

pub struct PbHandle {
    pipeline: Mutex<Pipeline>,
    // Mirrors `frame_index % every_n == 0 || latest.is_none()` so pb_wants_frame never waits
    // on the pipeline lock, which is held for the whole model run.
    wants: std::sync::atomic::AtomicBool,
    output: Mutex<Output>,
}

fn write_err(err: *mut c_char, len: usize, msg: &str) {
    if err.is_null() || len == 0 {
        return;
    }
    let n = msg.len().min(len - 1);
    // Safety: err has len bytes, and n < len leaves room for the terminator.
    unsafe {
        std::ptr::copy_nonoverlapping(msg.as_ptr(), err.cast::<u8>(), n);
        *err.add(n) = 0;
    }
}

fn create(config: &PbConfig, model_path: &Path) -> Result<PbHandle> {
    let mut c = Config::default();
    c.segmentation.long_side = config.long_side;
    c.segmentation.every_n_frames = config.every_n_frames;
    c.segmentation.temporal_alpha = config.temporal_alpha;
    c.edge.softening = config.edge_softening != 0;
    c.edge.radius = config.edge_radius;
    c.validate()?;
    let segmenter = SelfieSegmenter::load(model_path)?;
    Ok(PbHandle {
        pipeline: Mutex::new(Pipeline {
            segmenter,
            smoother: MaskSmoother::new(c.segmentation.temporal_alpha),
            latest: None,
            frame_index: 0,
            every_n: c.segmentation.every_n_frames as u64,
            softening: c.edge.softening,
            edge_radius: c.edge.radius,
        }),
        wants: true.into(),
        output: Mutex::new(Output { mask: None }),
    })
}

/// Safety: `config` and `model_path` are valid; `err` has `err_len` bytes or is null.
#[no_mangle]
pub unsafe extern "C" fn pb_create(config: *const PbConfig, model_path: *const c_char, err: *mut c_char, err_len: usize) -> *mut PbHandle {
    let result = std::panic::catch_unwind(|| -> Result<PbHandle> {
        ensure!(!config.is_null() && !model_path.is_null(), "null argument");
        let path = CStr::from_ptr(model_path).to_str()?;
        create(&*config, Path::new(path))
    });
    match result {
        Ok(Ok(h)) => Box::into_raw(Box::new(h)),
        Ok(Err(e)) => {
            write_err(err, err_len, &format!("{e:#}"));
            std::ptr::null_mut()
        }
        Err(_) => {
            write_err(err, err_len, "person-blur panicked while loading the model");
            std::ptr::null_mut()
        }
    }
}

/// Safety: `handle` came from pb_create.
#[no_mangle]
pub unsafe extern "C" fn pb_wants_frame(handle: *const PbHandle) -> i32 {
    (*handle).wants.load(std::sync::atomic::Ordering::Relaxed) as i32
}

fn push(h: &PbHandle, rgba: &[u8], width: usize, height: usize) -> Result<()> {
    ensure!(width % 16 == 0 && height % 16 == 0 && width > 0 && height > 0, "frame {width}x{height} is not a model size");
    ensure!(rgba.len() == width * height * 4, "frame has the wrong size");
    let mut p = h.pipeline.lock().unwrap_or_else(|e| e.into_inner());
    let segment_now = p.latest.is_none()
        || p.frame_index % p.every_n == 0
        || p.latest.as_ref().is_some_and(|m| (m.width, m.height) != (width, height));
    if segment_now {
        let plane = width * height;
        let mut rgb = vec![0.0f32; plane * 3];
        for (i, px) in rgba.chunks_exact(4).enumerate() {
            rgb[i] = px[0] as f32 / 255.0;
            rgb[plane + i] = px[1] as f32 / 255.0;
            rgb[2 * plane + i] = px[2] as f32 / 255.0;
        }
        p.latest = Some(p.segmenter.segment(&rgb, width, height)?);
    }
    let latest = p.latest.clone();
    let smoothed = match latest {
        Some(l) => p.smoother.update(&l).clone(),
        None => bail!("no mask"),
    };
    let soft = if p.softening { blur_mask(&smoothed, p.edge_radius) } else { smoothed.clone() };
    p.frame_index += 1;
    let next_segments = p.frame_index % p.every_n == 0;
    h.wants.store(next_segments, std::sync::atomic::Ordering::Relaxed);
    drop(p);
    h.output.lock().unwrap_or_else(|e| e.into_inner()).mask = Some((smoothed, soft));
    Ok(())
}

/// Safety: `handle` came from pb_create; `rgba` has width * height * 4 bytes.
#[no_mangle]
pub unsafe extern "C" fn pb_push_frame(handle: *mut PbHandle, rgba: *const u8, width: u32, height: u32, err: *mut c_char, err_len: usize) -> i32 {
    let (w, h) = (width as usize, height as usize);
    let frame = std::slice::from_raw_parts(rgba, w * h * 4);
    let handle = &*handle;
    match std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| push(handle, frame, w, h))) {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => {
            write_err(err, err_len, &format!("{e:#}"));
            -1
        }
        Err(_) => {
            write_err(err, err_len, "person-blur panicked while running the model");
            -1
        }
    }
}

/// Safety: `handle` came from pb_create; `out` has `len` floats; the size pointers are valid.
#[no_mangle]
pub unsafe extern "C" fn pb_read_mask(handle: *const PbHandle, out: *mut f32, len: usize, width: *mut u32, height: *mut u32) -> i32 {
    let o = (*handle).output.lock().unwrap_or_else(|e| e.into_inner());
    let Some((mask, soft)) = o.mask.as_ref() else { return -1 };
    if len < mask.data.len() * 2 {
        return -1;
    }
    let out = std::slice::from_raw_parts_mut(out, len);
    for (i, (m, s)) in mask.data.iter().zip(&soft.data).enumerate() {
        out[2 * i] = *m;
        out[2 * i + 1] = *s;
    }
    *width = mask.width as u32;
    *height = mask.height as u32;
    0
}

/// Safety: `handle` came from pb_create, or is null; it is not used afterwards.
#[no_mangle]
pub unsafe extern "C" fn pb_destroy(handle: *mut PbHandle) {
    if !handle.is_null() {
        drop(Box::from_raw(handle));
    }
}
