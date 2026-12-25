//! SVG rasterisation through resvg / tiny-skia.
//!
//! The output is a straight-alpha RGBA buffer and a deterministic PNG written
//! by our own encoder.  Fonts come from explicit font data or directories (or
//! the system font database when requested), so the same input produces the
//! same pixels and the same bytes on every run.

use std::path::{Path, PathBuf};

use crate::pipeline::canonical::round_half_up;
use crate::pipeline::error::{PictureError, Result};
use crate::pipeline::pngcodec::encode_rgba_png;

/// Options controlling the SVG to PNG rasterisation.
#[derive(Clone, Debug)]
pub struct RasterOptions {
    /// Target width in pixels.  When only one of width/height is given, the
    /// other follows the SVG aspect ratio.
    pub width: Option<u32>,
    /// Target height in pixels.
    pub height: Option<u32>,
    /// Uniform scale factor applied to the SVG's natural pixel size.
    pub scale: Option<f64>,
    /// Opaque background fill; `None` keeps the background transparent.
    pub background: Option<[u8; 4]>,
    /// Font files loaded into the renderer's font database, in order.
    pub font_data: Vec<Vec<u8>>,
    /// Directories scanned (sorted by file name) for `.ttf`/`.otf`/`.ttc`
    /// files.
    pub font_dirs: Vec<PathBuf>,
    /// Also load the machine's system fonts.  Off by default so output does
    /// not depend on which fonts are installed.
    pub system_fonts: bool,
    /// DPI used by the SVG parser for physical units (96 is the CSS default).
    pub dpi: f32,
}

impl Default for RasterOptions {
    fn default() -> Self {
        RasterOptions {
            width: None,
            height: None,
            scale: None,
            background: None,
            font_data: Vec::new(),
            font_dirs: Vec::new(),
            system_fonts: false,
            dpi: 96.0,
        }
    }
}

impl RasterOptions {
    /// Rasterise exactly at the given pixel size.
    pub fn with_size(width: u32, height: u32) -> Self {
        RasterOptions {
            width: Some(width),
            height: Some(height),
            ..RasterOptions::default()
        }
    }

    /// Load every font file from `dir` (recursively, sorted) during
    /// rasterisation.
    pub fn with_font_dir(mut self, dir: impl Into<PathBuf>) -> Self {
        self.font_dirs.push(dir.into());
        self
    }

    /// Load one font file's bytes during rasterisation.
    pub fn with_font_data(mut self, data: Vec<u8>) -> Self {
        self.font_data.push(data);
        self
    }
}

/// A rasterised RGBA image.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RasterImage {
    pub width: u32,
    pub height: u32,
    /// Straight-alpha RGBA rows, top to bottom.
    pub rgba: Vec<u8>,
}

fn font_extension_supported(path: &Path) -> bool {
    matches!(
        path.extension()
            .and_then(|ext| ext.to_str())
            .map(|ext| ext.to_ascii_lowercase())
            .as_deref(),
        Some("ttf") | Some("otf") | Some("ttc") | Some("otc")
    )
}

fn collect_font_files(dir: &Path, out: &mut Vec<PathBuf>) -> Result<()> {
    let entries = std::fs::read_dir(dir)
        .map_err(|error| PictureError::Io(format!("cannot read font directory {}: {error}", dir.display())))?;
    let mut paths: Vec<PathBuf> = Vec::new();
    for entry in entries {
        let entry = entry?;
        paths.push(entry.path());
    }
    paths.sort();
    for path in paths {
        if path.is_dir() {
            collect_font_files(&path, out)?;
        } else if font_extension_supported(&path) {
            out.push(path);
        }
    }
    Ok(())
}

fn build_options(opts: &RasterOptions) -> Result<usvg::Options<'static>> {
    let mut options = usvg::Options::default();
    options.dpi = opts.dpi;
    {
        let database = options.fontdb_mut();
        for data in &opts.font_data {
            database.load_font_data(data.clone());
        }
        for dir in &opts.font_dirs {
            let mut files = Vec::new();
            collect_font_files(dir, &mut files)?;
            for file in files {
                let data = std::fs::read(&file).map_err(|error| {
                    PictureError::Io(format!("cannot read font {}: {error}", file.display()))
                })?;
                database.load_font_data(data);
            }
        }
        if opts.system_fonts {
            database.load_system_fonts();
        }
    }
    Ok(options)
}

fn target_size(width: f64, height: f64, opts: &RasterOptions) -> Result<(u32, u32)> {
    if !(width > 0.0) || !(height > 0.0) {
        return Err(PictureError::render("SVG has a zero natural size"));
    }
    let (w, h) = match (opts.width, opts.height) {
        (Some(w), Some(h)) => (w as f64, h as f64),
        (Some(w), None) => (w as f64, w as f64 * height / width),
        (None, Some(h)) => (h as f64 * width / height, h as f64),
        (None, None) => {
            let scale = opts.scale.unwrap_or(1.0);
            if !scale.is_finite() || scale <= 0.0 {
                return Err(PictureError::render("scale must be positive"));
            }
            (width * scale, height * scale)
        }
    };
    let w = std::cmp::max(1, round_half_up(w)) as u32;
    let h = std::cmp::max(1, round_half_up(h)) as u32;
    if w > 32_768 || h > 32_768 {
        return Err(PictureError::render(format!(
            "target size {w}x{h} is too large"
        )));
    }
    Ok((w, h))
}

/// Rasterise an SVG document to a straight-alpha RGBA buffer.
pub fn render_svg_to_rgba(svg: &str, opts: &RasterOptions) -> Result<RasterImage> {
    let options = build_options(opts)?;
    let tree = usvg::Tree::from_str(svg, &options)
        .map_err(|error| PictureError::render(format!("SVG parse failed: {error}")))?;
    let size = tree.size();
    let (width, height) = target_size(size.width() as f64, size.height() as f64, opts)?;
    let mut pixmap = tiny_skia::Pixmap::new(width, height)
        .ok_or_else(|| PictureError::render(format!("cannot allocate {width}x{height} pixmap")))?;
    if let Some(background) = opts.background {
        pixmap.fill(tiny_skia::Color::from_rgba8(
            background[0],
            background[1],
            background[2],
            background[3],
        ));
    }
    let scale_x = width as f32 / size.width();
    let scale_y = height as f32 / size.height();
    resvg::render(
        &tree,
        tiny_skia::Transform::from_scale(scale_x, scale_y),
        &mut pixmap.as_mut(),
    );
    let mut rgba = Vec::with_capacity(width as usize * height as usize * 4);
    for pixel in pixmap.pixels() {
        let color = pixel.demultiply();
        rgba.extend_from_slice(&[color.red(), color.green(), color.blue(), color.alpha()]);
    }
    Ok(RasterImage {
        width,
        height,
        rgba,
    })
}

/// Rasterise an SVG document and encode the pixels as a deterministic PNG.
pub fn render_svg_to_png(svg: &str, opts: &RasterOptions) -> Result<Vec<u8>> {
    let image = render_svg_to_rgba(svg, opts)?;
    encode_rgba_png(image.width, image.height, &image.rgba, &[], &[])
}

/// Deterministic last-resort picture: a framed box with a baseline rule.
///
/// Used only when an SVG document cannot be parsed; the caller still embeds
/// the sealed payload, so the equation stays recoverable even though the
/// picture is a placeholder.
pub fn placeholder_png(width: u32, height: u32, ascent_ratio: f64) -> Vec<u8> {
    let w = std::cmp::max(1, width);
    let h = std::cmp::max(1, height);
    let ratio = if ascent_ratio.is_finite() {
        ascent_ratio.clamp(0.05, 0.95)
    } else {
        0.78
    };
    let baseline = std::cmp::min(
        h.saturating_sub(1) as i64,
        std::cmp::max(1, round_half_up(h as f64 * ratio)) as i64,
    ) as u32;
    let ink = [60u8, 60, 60, 255];
    let faint = [60u8, 60, 60, 90];
    let mut rgba = vec![0u8; w as usize * h as usize * 4];
    for y in 0..h {
        for x in 0..w {
            let pixel = if x == 0 || x == w - 1 || y == 0 || y == h - 1 {
                Some(ink)
            } else if y == baseline && x >= 2 && x + 2 < w {
                Some(faint)
            } else {
                None
            };
            if let Some(color) = pixel {
                let index = (y as usize * w as usize + x as usize) * 4;
                rgba[index..index + 4].copy_from_slice(&color);
            }
        }
    }
    encode_rgba_png(w, h, &rgba, &[], &[]).expect("placeholder dimensions are valid")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::pipeline::pngcodec::decode_rgba;

    const SHAPE_SVG: &str = r##"<svg xmlns="http://www.w3.org/2000/svg" width="20pt" height="10pt" viewBox="0 0 20 10"><rect x="0" y="0" width="20" height="10" fill="#ff0000"/><rect x="5" y="2" width="10" height="6" fill="#0000ff"/></svg>"##;

    #[test]
    fn rasterises_shapes_to_requested_pixel_size() {
        let image = render_svg_to_rgba(SHAPE_SVG, &RasterOptions::with_size(80, 40)).unwrap();
        assert_eq!((image.width, image.height), (80, 40));
        assert_eq!(image.rgba.len(), 80 * 40 * 4);
        // Corner pixel is the red background; centre is blue.
        let corner = &image.rgba[0..4];
        assert_eq!(corner, [255, 0, 0, 255]);
        let centre_index = (20 * 80 + 40) * 4;
        let centre = &image.rgba[centre_index..centre_index + 4];
        assert_eq!(centre, [0, 0, 255, 255]);
    }

    #[test]
    fn transparent_background_and_alpha_are_preserved() {
        let svg = r##"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="10pt" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5" fill="#123456"/></svg>"##;
        let image = render_svg_to_rgba(svg, &RasterOptions::with_size(40, 40)).unwrap();
        // Corner is outside the circle: fully transparent.
        assert_eq!(&image.rgba[0..4], [0, 0, 0, 0]);
        // Centre is opaque with the circle colour.
        let centre_index = (20 * 40 + 20) * 4;
        assert_eq!(&image.rgba[centre_index..centre_index + 4], [0x12, 0x34, 0x56, 255]);
        // Edge pixels are partially transparent; after demultiplication their
        // colour stays close to the fill colour (straight alpha, not
        // premultiplied).
        let mut partial = 0usize;
        for pixel in image.rgba.chunks_exact(4) {
            if pixel[3] >= 128 && pixel[3] < 255 {
                for (channel, expected) in pixel[..3].iter().zip([0x12u8, 0x34, 0x56]) {
                    assert!(
                        (*channel as i16 - expected as i16).abs() <= 4,
                        "pixel {pixel:?} drifted from fill colour"
                    );
                }
                partial += 1;
            }
        }
        assert!(partial > 0, "circle edge should contain partially transparent pixels");
    }

    #[test]
    fn png_roundtrip_matches_pixels() {
        let png = render_svg_to_png(SHAPE_SVG, &RasterOptions::with_size(30, 15)).unwrap();
        let (w, h, rgba) = decode_rgba(&png).unwrap();
        assert_eq!((w, h), (30, 15));
        let image = render_svg_to_rgba(SHAPE_SVG, &RasterOptions::with_size(30, 15)).unwrap();
        assert_eq!(rgba, image.rgba);
    }

    #[test]
    fn output_is_byte_deterministic() {
        let opts = RasterOptions::with_size(120, 60);
        let a = render_svg_to_png(SHAPE_SVG, &opts).unwrap();
        let b = render_svg_to_png(SHAPE_SVG, &opts).unwrap();
        assert_eq!(a, b);
        let c = render_svg_to_png(SHAPE_SVG, &opts).unwrap();
        assert_eq!(a, c);
    }

    #[test]
    fn invalid_svg_is_reported() {
        assert!(render_svg_to_rgba("<not-svg>", &RasterOptions::default()).is_err());
    }
}
