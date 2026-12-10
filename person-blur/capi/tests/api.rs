//! Source: the plugin brief, "a small C API (create from config and model path, push a small
//! RGBA frame at model size, read the smoothed and edge-softened mask pair, destroy) reusing
//! SelfieSegmenter, MaskSmoother, blur_mask and every_n_frames unchanged".
//! Tests that load the model are ignored by default: run `scripts/fetch-assets.sh` and then
//! `cargo test --release -p person-blur-capi -- --include-ignored`.

use std::ffi::{c_char, CString};
use std::path::{Path, PathBuf};

use person_blur::segment::{downscale_planar, segmentation_size};
use person_blur::video::Decoder;
use person_blur::{Backend, Blur, Config, Frame};
use person_blur_capi::*;

fn asset(name: &str) -> PathBuf {
    let p = Path::new(env!("CARGO_MANIFEST_DIR")).join("../assets").join(name);
    assert!(p.exists(), "{} is missing; run scripts/fetch-assets.sh", p.display());
    p
}

fn create(config: PbConfig, model: &Path) -> (*mut PbHandle, String) {
    let path = CString::new(model.to_str().unwrap()).unwrap();
    let mut err = [0 as c_char; 256];
    let h = unsafe { pb_create(&config, path.as_ptr(), err.as_mut_ptr(), err.len()) };
    let msg = unsafe { std::ffi::CStr::from_ptr(err.as_ptr()) }.to_string_lossy().into_owned();
    (h, msg)
}

#[test]
fn defaults_are_the_crates_defaults() {
    let d = pb_default_config();
    let c = Config::default();
    assert_eq!(d.long_side, c.segmentation.long_side);
    assert_eq!(d.every_n_frames, c.segmentation.every_n_frames);
    assert_eq!(d.temporal_alpha, c.segmentation.temporal_alpha);
    assert_eq!(d.edge_softening != 0, c.edge.softening);
    assert_eq!(d.edge_radius, c.edge.radius);
}

#[test]
fn model_size_follows_the_crates_rule() {
    // A 1280x720 and a 1920x1080 frame both give the model's native 256x144; a portrait
    // 720x1280 frame swaps them.
    let size = |w, h, l| {
        let (mut ow, mut oh) = (0u32, 0u32);
        unsafe { pb_model_size(w, h, l, &mut ow, &mut oh) };
        (ow, oh)
    };
    assert_eq!(size(1280, 720, 256), (256, 144));
    assert_eq!(size(1920, 1080, 256), (256, 144));
    assert_eq!(size(720, 1280, 256), (144, 256));
    assert_eq!(size(1280, 720, 128), (128, 80));
}

#[test]
fn a_missing_model_and_a_bad_lever_come_back_as_messages_not_crashes() {
    let (h, msg) = create(pb_default_config(), Path::new("/nonexistent/model.onnx"));
    assert!(h.is_null());
    assert!(msg.contains("model"), "message: {msg}");

    let mut bad = pb_default_config();
    bad.long_side = 100;
    let (h, msg) = create(bad, Path::new("/nonexistent/model.onnx"));
    assert!(h.is_null());
    assert!(msg.contains("multiple of 16"), "message: {msg}");
}

fn clip_frame_at_model_size() -> (Frame, Vec<u8>) {
    let frame = Decoder::open(&asset("speaker-720p30.mp4")).unwrap().next_frame().unwrap().unwrap();
    let (w, h) = segmentation_size(frame.width, frame.height, 256);
    // The OBS filter stages an 8-bit RGBA copy of the area-averaged frame; build the same.
    let planar = downscale_planar(&frame, w, h);
    let plane = w * h;
    let mut rgba = Vec::with_capacity(plane * 4);
    for i in 0..plane {
        for c in 0..3 {
            rgba.push((planar[c * plane + i] * 255.0 + 0.5) as u8);
        }
        rgba.push(255);
    }
    (frame, rgba)
}

fn read(h: *mut PbHandle, w: usize, hh: usize) -> Vec<f32> {
    let mut out = vec![0f32; w * hh * 2];
    let (mut ow, mut oh) = (0u32, 0u32);
    assert_eq!(unsafe { pb_read_mask(h, out.as_mut_ptr(), out.len(), &mut ow, &mut oh) }, 0);
    assert_eq!((ow as usize, oh as usize), (w, hh));
    out
}

#[test]
#[ignore = "needs assets from scripts/fetch-assets.sh"]
fn the_mask_pair_matches_the_crates_own_pipeline_after_the_mask_settles() {
    let (frame, rgba) = clip_frame_at_model_size();
    let (w, h) = (256usize, 144usize);
    let (handle, msg) = create(pb_default_config(), &asset("selfie_segmentation_landscape.onnx"));
    assert!(!handle.is_null(), "{msg}");

    // The same still through the crate's CPU backend, which keeps the smoothed mask.
    let mut config = Config::default();
    config.backend = Backend::Cpu;
    config.model_path = asset("selfie_segmentation_landscape.onnx");
    let mut blur = Blur::new(config).unwrap();

    let mut err = [0 as c_char; 256];
    for _ in 0..8 {
        blur.process(&frame).unwrap();
        assert_eq!(unsafe { pb_push_frame(handle, rgba.as_ptr(), w as u32, h as u32, err.as_mut_ptr(), err.len()) }, 0);
    }
    let pair = read(handle, w, h);
    let reference = blur.current_mask().unwrap();
    // Only the 8-bit rounding of the staged frame separates the two inputs. The model is
    // steep at the person's edge, so a few pixels there move by several percent; the mean
    // over the mask stays far below that.
    let diffs: Vec<f32> = (0..w * h).map(|i| (pair[2 * i] - reference.data[i]).abs()).collect();
    let mean = diffs.iter().sum::<f32>() / diffs.len() as f32;
    let worst = diffs.iter().cloned().fold(0.0, f32::max);
    eprintln!("mask difference: mean {mean:.5}, max {worst:.4}");
    assert!(mean < 0.001, "smoothed mask differs from the crate's by {mean} on average");
    assert!(worst < 0.12, "smoothed mask differs from the crate's by {worst} at worst");
    // The soft copy is the Gaussian blur of the smoothed one: it cannot exceed it by much
    // inside the person and must differ somewhere along the edge.
    let soft_differs = (0..w * h).any(|i| (pair[2 * i + 1] - pair[2 * i]).abs() > 0.05);
    assert!(soft_differs, "edge softening left the mask unchanged");
    unsafe { pb_destroy(handle) };
}

#[test]
#[ignore = "needs assets from scripts/fetch-assets.sh"]
fn the_model_runs_only_on_every_nth_frame() {
    let (_, rgba) = clip_frame_at_model_size();
    let mut cfg = pb_default_config();
    cfg.every_n_frames = 3;
    let (handle, msg) = create(cfg, &asset("selfie_segmentation_landscape.onnx"));
    assert!(!handle.is_null(), "{msg}");
    let mut err = [0 as c_char; 64];
    let mut wanted = Vec::new();
    for _ in 0..7 {
        wanted.push(unsafe { pb_wants_frame(handle) } != 0);
        assert_eq!(unsafe { pb_push_frame(handle, rgba.as_ptr(), 256, 144, err.as_mut_ptr(), err.len()) }, 0);
    }
    assert_eq!(wanted, [true, false, false, true, false, false, true]);
    unsafe { pb_destroy(handle) };
}

#[test]
#[ignore = "needs assets from scripts/fetch-assets.sh"]
fn a_frame_that_is_not_a_model_size_is_refused_with_a_message() {
    let (handle, msg) = create(pb_default_config(), &asset("selfie_segmentation_landscape.onnx"));
    assert!(!handle.is_null(), "{msg}");
    let rgba = vec![0u8; 100 * 50 * 4];
    let mut err = [0 as c_char; 128];
    let rc = unsafe { pb_push_frame(handle, rgba.as_ptr(), 100, 50, err.as_mut_ptr(), err.len()) };
    assert_eq!(rc, -1);
    let msg = unsafe { std::ffi::CStr::from_ptr(err.as_ptr()) }.to_string_lossy().into_owned();
    assert!(msg.contains("not a model size"), "message: {msg}");
    // Nothing was produced, so a read has nothing to return.
    let mut out = vec![0f32; 16];
    let (mut w, mut h) = (0u32, 0u32);
    assert_eq!(unsafe { pb_read_mask(handle, out.as_mut_ptr(), out.len(), &mut w, &mut h) }, -1);
    unsafe { pb_destroy(handle) };
}
