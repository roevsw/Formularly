//! Render an equation AST through the JavaScript engine into pictures.
//!
//! The JavaScript renderer produces the layout and an SVG with live text.
//! This module parses that SVG into a `vector::draw::Picture` (points), turns
//! every text run into glyph outlines from the bundled maths fonts, and writes
//! the vector EMF/WMF files plus a deterministic high-DPI PNG with the
//! Formularly payload and metrics chunks.

use crate::draw::Picture as VectorPicture;
use crate::emf::write_emf;
use crate::outline::{FontFace, FontSet};
use crate::svg::SvgOptions;
use crate::wmf::write_wmf;
use formularly_core::engine::{CoreError, MathEngine, Result as CoreResult};
use serde_json::Value;

pub const STIX_FONT: &[u8] = include_bytes!("../../../../app/assets/fonts/STIXTwoMath-Regular.ttf");
pub const LATIN_MODERN_FONT: &[u8] = include_bytes!("../../../../app/assets/fonts/LatinModernMath-Regular.otf");

#[derive(Debug, Clone)]
pub struct PictureOptions {
    /// Font size in points used for the equation in the document.
    pub font_size_pt: f64,
    /// Raster resolution for the PNG picture.
    pub dpi: f64,
    /// Text colour as a CSS colour string.
    pub color: String,
    /// JSON payload stored in the comment records and PNG metadata.
    pub payload: Option<String>,
    /// Equation size preferences (`sizes` object from `.eqp` preferences).
    pub sizes: Option<Value>,
    /// Equation spacing preferences (`spacing` object from `.eqp` preferences).
    pub spacing: Option<Value>,
}

impl Default for PictureOptions {
    fn default() -> Self {
        PictureOptions { font_size_pt: 12.0, dpi: 300.0, color: "#111827".into(), payload: None, sizes: None, spacing: None }
    }
}

#[derive(Debug, Clone)]
pub struct Picture {
    /// SVG with live text as produced by the JavaScript renderer.
    pub svg: String,
    /// PNG with the payload and metrics chunks.
    pub png: Vec<u8>,
    /// Enhanced metafile with vector outlines and a Formularly comment.
    pub emf: Vec<u8>,
    /// Placeable Windows metafile with vector outlines and a Formularly comment.
    pub wmf: Vec<u8>,
    pub width_pt: f64,
    pub height_pt: f64,
    /// Distance from the text baseline to the bottom edge, in points.
    pub depth_pt: f64,
    pub dpi: f64,
}

impl Picture {
    pub fn metrics_json(&self) -> String {
        serde_json::json!({
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "depth_pt": self.depth_pt,
            "baseline_pt": (self.height_pt - self.depth_pt),
            "dpi": self.dpi,
        })
        .to_string()
    }
}

fn fonts() -> FontSet {
    let regular = FontFace::new(STIX_FONT.to_vec());
    FontSet { regular: Some(regular.clone()), italic: Some(regular.clone()), bold: Some(regular.clone()), bold_italic: Some(regular) }
}

fn crc_chunk(kind: &[u8; 4], data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(12 + data.len());
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    out.extend_from_slice(kind);
    out.extend_from_slice(data);
    let mut crc = crc32fast::Hasher::new();
    crc.update(kind);
    crc.update(data);
    out.extend_from_slice(&crc.finalize().to_be_bytes());
    out
}

fn itxt(keyword: &str, text: &str) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(keyword.as_bytes());
    data.push(0);
    data.extend_from_slice(&[0, 0, 0, 0]);
    data.extend_from_slice(text.as_bytes());
    crc_chunk(b"iTXt", &data)
}

fn text_chunk(keyword: &str, text: &str) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(keyword.as_bytes());
    data.push(0);
    data.extend_from_slice(text.as_bytes());
    crc_chunk(b"tEXt", &data)
}

/// Insert Formularly metadata chunks after the IHDR chunk of a PNG.
pub fn add_png_metadata(png: &[u8], equation_json: Option<&str>, metrics_json: Option<&str>) -> CoreResult<Vec<u8>> {
    if png.len() < 8 + 25 || &png[..8] != b"\x89PNG\r\n\x1a\n" {
        return Err(CoreError::new("not a PNG"));
    }
    let ihdr_end = 8 + 8 + 13 + 4;
    let mut out = Vec::with_capacity(png.len() + 512);
    out.extend_from_slice(&png[..ihdr_end]);
    if let Some(eq) = equation_json {
        out.extend_from_slice(&itxt("formularly.equation", eq));
    }
    if let Some(m) = metrics_json {
        out.extend_from_slice(&text_chunk("formularly.metrics", m));
    }
    out.extend_from_slice(&text_chunk("Software", &format!("Formularly {}", formularly_core::PRODUCT_VERSION)));
    out.extend_from_slice(&png[ihdr_end..]);
    Ok(out)
}

/// True when the PNG carries the Formularly equation chunk.
pub fn has_equation_chunk(png: &[u8]) -> bool {
    png.windows(20).any(|w| w == b"formularly.equation\0")
}

/// Rasterise the renderer SVG at `dpi` with the bundled fonts.
pub fn rasterize_svg(svg: &str, width_pt: f64, height_pt: f64, dpi: f64, equation_json: Option<&str>, metrics_json: Option<&str>) -> CoreResult<Vec<u8>> {
    let mut options = usvg::Options::default();
    {
        let db = options.fontdb_mut();
        db.load_font_data(STIX_FONT.to_vec());
        db.load_font_data(LATIN_MODERN_FONT.to_vec());
    }
    options.font_family = "STIX Two Math".to_string();
    let tree = usvg::Tree::from_str(svg, &options).map_err(|e| CoreError::new(format!("svg: {e}")))?;
    let px_per_pt = dpi / 72.0;
    let w = (width_pt * px_per_pt).ceil().max(1.0) as u32;
    let h = (height_pt * px_per_pt).ceil().max(1.0) as u32;
    let mut pixmap = tiny_skia::Pixmap::new(w, h).ok_or_else(|| CoreError::new("pixmap allocation failed"))?;
    // The SVG viewBox is in CSS pixels (96 dpi); scale pixels by dpi/96.
    let scale = dpi / 96.0;
    resvg::render(&tree, tiny_skia::Transform::from_scale(scale as f32, scale as f32), &mut pixmap.as_mut());
    let png = pixmap.encode_png().map_err(|e| CoreError::new(format!("png: {e}")))?;
    add_png_metadata(&png, equation_json, metrics_json)
}

/// Render an equation AST to SVG, PNG, EMF and WMF pictures.
pub fn render_picture(engine: &dyn MathEngine, ast: &Value, opts: &PictureOptions) -> CoreResult<Picture> {
    let full_pt = opts
        .sizes
        .as_ref()
        .and_then(|sizes| sizes.get("Full"))
        .and_then(|full| full.get("value").or(Some(full)))
        .and_then(Value::as_f64)
        .filter(|value| *value > 0.0);
    let font_size_pt = full_pt.unwrap_or(opts.font_size_pt);
    let px_per_em = font_size_pt * 96.0 / 72.0;
    // `editing: false`: a picture is the finished equation. The engine's
    // default is the editing view, whose dashed empty-box placeholders came
    // out of the EMF/WMF/PNG conversion as solid black squares.
    let mut svg_opts = serde_json::json!({"fontSize": px_per_em, "color": opts.color, "editing": false});
    if let Some(sizes) = &opts.sizes {
        svg_opts["sizes"] = sizes.clone();
    }
    if let Some(spacing) = &opts.spacing {
        svg_opts["spacing"] = spacing.clone();
    }
    let rendered = engine.render_svg(ast, &svg_opts)?;
    let svg = rendered
        .get("svg")
        .and_then(|v| v.as_str())
        .ok_or_else(|| CoreError::new("renderer returned no svg"))?
        .to_string();
    // The SVG is rendered in CSS pixels at `opts.font_size_pt`; pass the same
    // font size so the picture gets the requested physical size (the default
    // of 12 pt would scale every other size by 12/font_size_pt).
    let svg_options = SvgOptions { font_size_pt: Some(font_size_pt), ..SvgOptions::default() };
    let mut pic: VectorPicture = VectorPicture::from_svg_with(&svg, &svg_options).map_err(|e| CoreError::new(format!("picture svg: {e}")))?;
    if let Some(payload) = &opts.payload {
        pic.set_payload_json(payload);
    }
    let outlined = pic.outline_text(&fonts()).map_err(|e| CoreError::new(format!("outline: {e}")))?;
    let emf = write_emf(&outlined).map_err(|e| CoreError::new(format!("emf: {e}")))?;
    let wmf = write_wmf(&outlined).map_err(|e| CoreError::new(format!("wmf: {e}")))?;
    let metrics = serde_json::json!({
        "width_pt": outlined.width_pt,
        "height_pt": outlined.height_pt,
        "depth_pt": outlined.depth_pt,
        "dpi": opts.dpi,
    })
    .to_string();
    let png = rasterize_svg(&svg, outlined.width_pt, outlined.height_pt, opts.dpi, opts.payload.as_deref(), Some(&metrics))?;
    Ok(Picture {
        svg,
        png,
        emf,
        wmf,
        width_pt: outlined.width_pt,
        height_pt: outlined.height_pt,
        depth_pt: outlined.depth_pt,
        dpi: opts.dpi,
    })
}
