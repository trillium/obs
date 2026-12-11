//! Contact sheets and ground-truth checks as PNGs, with a built-in 5x7 bitmap font so the
//! labels need no font files.

use anyhow::Result;
use person_blur::{video::write_png, Frame};

/// 5x7 glyphs, one byte per row with the leftmost pixel in bit 4.
fn glyph(c: char) -> [u8; 7] {
    match c.to_ascii_uppercase() {
        '0' => [0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E],
        '1' => [0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E],
        '2' => [0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F],
        '3' => [0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E],
        '4' => [0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02],
        '5' => [0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E],
        '6' => [0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E],
        '7' => [0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
        '8' => [0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E],
        '9' => [0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C],
        'A' => [0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
        'B' => [0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E],
        'C' => [0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E],
        'D' => [0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C],
        'E' => [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F],
        'F' => [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10],
        'G' => [0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F],
        'H' => [0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
        'I' => [0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E],
        'J' => [0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C],
        'K' => [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
        'L' => [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F],
        'M' => [0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11],
        'N' => [0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11],
        'O' => [0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
        'P' => [0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10],
        'Q' => [0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D],
        'R' => [0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11],
        'S' => [0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E],
        'T' => [0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
        'U' => [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
        'V' => [0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04],
        'W' => [0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0A],
        'X' => [0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11],
        'Y' => [0x11, 0x11, 0x11, 0x0A, 0x04, 0x04, 0x04],
        'Z' => [0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F],
        '.' => [0, 0, 0, 0, 0, 0x0C, 0x0C],
        '%' => [0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03],
        ':' => [0, 0x0C, 0x0C, 0, 0x0C, 0x0C, 0],
        '+' => [0, 0x04, 0x04, 0x1F, 0x04, 0x04, 0],
        '-' => [0, 0, 0, 0x1F, 0, 0, 0],
        '/' => [0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10],
        '=' => [0, 0, 0x1F, 0, 0x1F, 0, 0],
        '(' => [0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02],
        ')' => [0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08],
        ',' => [0, 0, 0, 0, 0x0C, 0x04, 0x08],
        '_' => [0, 0, 0, 0, 0, 0, 0x1F],
        _ => [0; 7],
    }
}

/// An RGB canvas.
pub struct Canvas {
    pub w: usize,
    pub h: usize,
    pub rgb: Vec<u8>,
}

impl Canvas {
    pub fn new(w: usize, h: usize, fill: [u8; 3]) -> Canvas {
        let mut rgb = Vec::with_capacity(w * h * 3);
        for _ in 0..w * h {
            rgb.extend_from_slice(&fill);
        }
        Canvas { w, h, rgb }
    }

    pub fn put(&mut self, x: usize, y: usize, c: [u8; 3]) {
        if x < self.w && y < self.h {
            self.rgb[(y * self.w + x) * 3..][..3].copy_from_slice(&c);
        }
    }

    /// Copies a same-size RGB image to (x0, y0).
    pub fn blit(&mut self, src: &[u8], sw: usize, sh: usize, x0: usize, y0: usize) {
        for y in 0..sh {
            for x in 0..sw {
                self.put(x0 + x, y0 + y, [src[(y * sw + x) * 3], src[(y * sw + x) * 3 + 1], src[(y * sw + x) * 3 + 2]]);
            }
        }
    }

    pub fn text(&mut self, x0: usize, y0: usize, scale: usize, color: [u8; 3], s: &str) {
        for (k, ch) in s.chars().enumerate() {
            for (row, bits) in glyph(ch).iter().enumerate() {
                for col in 0..5 {
                    if bits >> (4 - col) & 1 == 1 {
                        for dy in 0..scale {
                            for dx in 0..scale {
                                self.put(x0 + (k * 6 + col) * scale + dx, y0 + row * scale + dy, color);
                            }
                        }
                    }
                }
            }
        }
    }

    pub fn write_png(&self, path: &std::path::Path) -> Result<()> {
        let mut rgba = Vec::with_capacity(self.w * self.h * 4);
        for px in self.rgb.chunks_exact(3) {
            rgba.extend_from_slice(&[px[0], px[1], px[2], 255]);
        }
        write_png(path, &Frame::new(self.w as u32, self.h as u32, rgba)?)
    }
}

pub const LEAK: [u8; 3] = [255, 40, 40];
pub const MISS: [u8; 3] = [40, 170, 255];
pub const PERSON: [u8; 3] = [60, 220, 110];

/// The frame with the verdict painted on: red where the mask keeps room sharp, blue where it
/// blurs the person, a light green tint where it is right about the person, and, when `alpha`
/// is `None`, the ground-truth person alone in green with its uncertain band in yellow.
pub fn annotate(frame: &[u8], alpha: Option<&[f32]>, person: &[u8], outer: &[u8], inner: &[u8]) -> Vec<u8> {
    let mut out = frame.to_vec();
    let mix = |px: &mut [u8], c: [u8; 3], t: f32| {
        for k in 0..3 {
            px[k] = (px[k] as f32 * (1.0 - t) + c[k] as f32 * t) as u8;
        }
    };
    for i in 0..person.len() {
        let px = &mut out[i * 3..i * 3 + 3];
        match alpha {
            Some(a) => {
                let sharp = a[i] > 0.5;
                if sharp && outer[i] == 0 {
                    mix(px, LEAK, 0.75);
                } else if !sharp && inner[i] != 0 {
                    mix(px, MISS, 0.75);
                } else if sharp && person[i] != 0 {
                    mix(px, PERSON, 0.22);
                }
            }
            None => {
                if person[i] != 0 && inner[i] != 0 {
                    mix(px, PERSON, 0.4);
                } else if person[i] != 0 || outer[i] != 0 {
                    mix(px, [255, 220, 0], 0.5);
                }
            }
        }
    }
    out
}

/// Lays labelled tiles out in `cols` columns under a title line and a legend.
pub fn sheet(title: &str, legend: &str, tiles: &[(Vec<u8>, String)], tw: usize, th: usize, cols: usize) -> Canvas {
    let label_h = 22;
    let head_h = 44;
    let rows = tiles.len().div_ceil(cols).max(1);
    let mut c = Canvas::new(cols * tw, head_h + rows * (th + label_h), [24, 24, 28]);
    c.text(6, 6, 2, [255, 255, 255], title);
    c.text(6, 26, 1, [200, 200, 200], legend);
    for (i, (rgb, label)) in tiles.iter().enumerate() {
        let (x0, y0) = ((i % cols) * tw, head_h + (i / cols) * (th + label_h));
        c.blit(rgb, tw, th, x0, y0 + label_h);
        c.text(x0 + 4, y0 + 4, 2, [255, 255, 255], label);
    }
    c
}
