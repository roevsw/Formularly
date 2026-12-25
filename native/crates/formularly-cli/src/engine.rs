//! Access to the embedded JavaScript maths engine.
//!
//! All mathematical work (LaTeX parsing, layout, SVG rendering, OMML
//! conversion, calculator evaluation and chemistry) runs in the shared
//! `app/js/core` engine through `formularly-js`.

use crate::args::{CliError, CliResult};
use formularly_core::MathEngine;
use formularly_js::JsEngine;
use serde_json::{json, Value};

/// Default equation font size in points for documents and pictures.
pub const DEFAULT_FONT_PT: f64 = 12.0;
/// Default picture resolution in dots per inch.
pub const DEFAULT_DPI: u32 = 300;
/// Default equation colour.
pub const DEFAULT_COLOR: &str = "#111827";
/// Padding around the typeset box, in em (the engine uses 0.2 on each side).
pub const PADDING_EM: f64 = 0.2;

/// Layout measurements of one rendered equation.
#[derive(Debug, Clone, Copy)]
pub struct Metrics {
    pub width_pt: f64,
    pub height_pt: f64,
    pub ascent_pt: f64,
    pub descent_pt: f64,
    pub dpi: u32,
    pub width_px: u32,
    pub height_px: u32,
}

impl Metrics {
    pub fn from_layout(width_em: f64, height_em: f64, depth_em: f64, font_pt: f64, dpi: u32) -> Metrics {
        // Layout values are in em units; the renderer pads every side by
        // PADDING_EM and places the baseline after `height_em` above it.
        let total_w = width_em + 2.0 * PADDING_EM;
        let total_h = height_em + depth_em + 2.0 * PADDING_EM;
        let width_pt = round4(total_w * font_pt);
        let height_pt = round4(total_h * font_pt);
        let descent_pt = round4((PADDING_EM + depth_em) * font_pt);
        let ascent_pt = round4(height_pt - descent_pt);
        let width_px = ((width_pt / 72.0) * dpi as f64).round().max(1.0) as u32;
        let height_px = ((height_pt / 72.0) * dpi as f64).round().max(1.0) as u32;
        Metrics { width_pt, height_pt, ascent_pt, descent_pt, dpi, width_px, height_px }
    }

    pub fn to_json(&self) -> Value {
        json!({
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "ascent_pt": self.ascent_pt,
            "descent_pt": self.descent_pt,
            "dpi": self.dpi,
            "width_px": self.width_px,
            "height_px": self.height_px,
        })
    }

    pub fn compact_json(&self) -> String {
        format!(
            "{{\"dpi\":{},\"width_px\":{},\"height_px\":{},\"width_pt\":{},\"height_pt\":{},\"ascent_pt\":{},\"descent_pt\":{}}}",
            self.dpi, self.width_px, self.height_px, self.width_pt, self.height_pt, self.ascent_pt, self.descent_pt
        )
    }
}

pub fn round4(value: f64) -> f64 {
    (value * 10000.0).round() / 10000.0
}

/// Result of a rendered equation: SVG text and its absolute measurements.
#[derive(Debug, Clone)]
pub struct Rendered {
    pub svg: String,
    pub width_em: f64,
    pub height_em: f64,
    pub depth_em: f64,
    pub metrics: Metrics,
    pub px_per_em: f64,
}

/// Wrapper around the embedded QuickJS engine.
pub struct Engine {
    inner: JsEngine,
}

impl Engine {
    pub fn new() -> CliResult<Engine> {
        JsEngine::new()
            .map(|inner| Engine { inner })
            .map_err(|error| CliError::failure(format!("cannot start the maths engine: {error}")))
    }

    pub fn inner(&self) -> &JsEngine {
        &self.inner
    }

    fn wrap<T>(result: formularly_core::Result<T>) -> CliResult<T> {
        result.map_err(|error| CliError::failure(format!("maths engine: {error}")))
    }

    pub fn parse_latex(&self, latex: &str) -> CliResult<Value> {
        Self::wrap(self.inner.parse_latex(latex))
    }

    pub fn to_latex(&self, ast: &Value) -> CliResult<String> {
        Self::wrap(self.inner.to_latex(ast))
    }

    pub fn normalize_ast(&self, ast: &Value) -> CliResult<Value> {
        Self::wrap(self.inner.normalize_ast(ast))
    }

    pub fn evaluate(&self, expression: &str) -> CliResult<Value> {
        Self::wrap(self.inner.evaluate(expression))
    }

    pub fn chemistry(&self, action: &str, args: &Value) -> CliResult<Value> {
        Self::wrap(self.inner.chemistry(action, args))
    }

    pub fn omml_to_ast(&self, omml: &str) -> CliResult<Value> {
        Self::wrap(self.inner.omml_to_ast(omml))
    }

    pub fn ast_to_omml(&self, ast: &Value, display: bool) -> CliResult<String> {
        let value = Self::wrap(self.inner.ast_to_omml(ast, display))?;
        if let Some(xml) = value.get("xml").and_then(Value::as_str) {
            return Ok(xml.to_string());
        }
        if let Some(xml) = value.get("omml").and_then(Value::as_str) {
            return Ok(xml.to_string());
        }
        if let Some(xml) = value.as_str() {
            return Ok(xml.to_string());
        }
        Err(CliError::failure(format!("OMML conversion returned no XML: {value}")))
    }

    pub fn linear_text(&self, ast: &Value) -> CliResult<String> {
        Self::wrap(self.inner.linear_text(ast))
    }

    pub fn version(&self) -> CliResult<String> {
        self.inner
            .engine_version()
            .map_err(|error| CliError::failure(format!("maths engine: {error}")))
    }

    /// Render an AST to SVG at `px_per_em` pixels per em.
    pub fn render_svg(&self, ast: &Value, px_per_em: f64, color: &str) -> CliResult<Rendered> {
        let opts = json!({ "fontSize": px_per_em, "color": color });
        let value = Self::wrap(self.inner.render_svg(ast, &opts))?;
        let svg = value
            .get("svg")
            .and_then(Value::as_str)
            .ok_or_else(|| CliError::failure("renderer returned no SVG"))?
            .to_string();
        let width_em = value.get("width").and_then(Value::as_f64).unwrap_or(0.0);
        let height_em = value.get("height").and_then(Value::as_f64).unwrap_or(0.0);
        let depth_em = value.get("depth").and_then(Value::as_f64).unwrap_or(0.0);
        if width_em <= 0.0 || height_em <= 0.0 {
            return Err(CliError::failure("renderer returned empty dimensions"));
        }
        let metrics = Metrics::from_layout(width_em, height_em, depth_em, DEFAULT_FONT_PT, DEFAULT_DPI);
        Ok(Rendered { svg, width_em, height_em, depth_em, metrics, px_per_em })
    }

    /// Render an AST to SVG sized for `font_pt` at `dpi` dots per inch and
    /// return the SVG plus the absolute metrics used for document anchors.
    pub fn render_for_document(
        &self,
        ast: &Value,
        font_pt: f64,
        dpi: u32,
        color: &str,
    ) -> CliResult<Rendered> {
        self.render_for_document_with_preferences(ast, font_pt, dpi, color, None, None)
    }

    /// Render an AST at `font_pt`/`dpi` with optional equation sizes and
    /// spacing preferences passed to the shared layout engine.
    pub fn render_for_document_with_preferences(
        &self,
        ast: &Value,
        font_pt: f64,
        dpi: u32,
        color: &str,
        sizes: Option<&Value>,
        spacing: Option<&Value>,
    ) -> CliResult<Rendered> {
        let px_per_em = font_pt / 72.0 * dpi as f64;
        let mut opts = json!({ "fontSize": px_per_em, "color": color });
        if let Some(sizes) = sizes {
            if sizes.is_object() {
                opts["sizes"] = sizes.clone();
            }
        }
        if let Some(spacing) = spacing {
            if spacing.is_object() {
                opts["spacing"] = spacing.clone();
            }
        }
        let value = Self::wrap(self.inner.render_svg(ast, &opts))?;
        let svg = value
            .get("svg")
            .and_then(Value::as_str)
            .ok_or_else(|| CliError::failure("renderer returned no SVG"))?
            .to_string();
        let width_em = value.get("width").and_then(Value::as_f64).unwrap_or(0.0);
        let height_em = value.get("height").and_then(Value::as_f64).unwrap_or(0.0);
        let depth_em = value.get("depth").and_then(Value::as_f64).unwrap_or(0.0);
        if width_em <= 0.0 || height_em <= 0.0 {
            return Err(CliError::failure("renderer returned empty dimensions"));
        }
        let metrics = Metrics::from_layout(width_em, height_em, depth_em, font_pt, dpi);
        Ok(Rendered { svg, width_em, height_em, depth_em, metrics, px_per_em })
    }
}

/// Rasterise an SVG string to PNG bytes with an optional solid background.
pub fn rasterize_svg(svg: &str, scale: f32, background: Option<[u8; 4]>) -> CliResult<(Vec<u8>, u32, u32)> {
    let mut options = usvg::Options::default();
    {
        let database = options.fontdb_mut();
        database.load_font_data(formularly_picture::STIX_FONT.to_vec());
        database.load_font_data(formularly_picture::LATIN_MODERN_FONT.to_vec());
    }
    options.font_family = "STIX Two Math".to_string();
    let tree = usvg::Tree::from_str(svg, &options)
        .map_err(|error| CliError::failure(format!("cannot parse SVG: {error}")))?;
    let base = tree.size().to_int_size();
    let width = ((base.width() as f32) * scale).round().max(1.0) as u32;
    let height = ((base.height() as f32) * scale).round().max(1.0) as u32;
    let mut pixmap = tiny_skia::Pixmap::new(width, height)
        .ok_or_else(|| CliError::failure("cannot allocate picture buffer"))?;
    if let Some(color) = background {
        pixmap.fill(tiny_skia::Color::from_rgba8(color[0], color[1], color[2], color[3]));
    }
    resvg::render(&tree, tiny_skia::Transform::from_scale(scale, scale), &mut pixmap.as_mut());
    let png = pixmap
        .encode_png()
        .map_err(|error| CliError::failure(format!("cannot encode PNG: {error}")))?;
    Ok((png, width, height))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn layout_metrics_convert_em_to_points() {
        let metrics = Metrics::from_layout(9.094444, 1.69, 0.726, 12.0, 300);
        assert!((metrics.width_pt - 113.9333).abs() < 0.01);
        assert!((metrics.height_pt - 33.792).abs() < 0.01);
        assert!((metrics.ascent_pt + metrics.descent_pt - metrics.height_pt).abs() < 0.01);
        assert_eq!(metrics.width_px, 475);
        assert_eq!(metrics.height_px, 141);
        assert!(metrics.compact_json().contains("\"dpi\":300"));
    }

    #[test]
    fn rasterised_equations_draw_text_not_only_paths() {
        let engine = Engine::new().unwrap();
        let ast = engine.parse_latex(r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}").unwrap();
        let rendered = engine.render_for_document(&ast, 12.0, 150, DEFAULT_COLOR).unwrap();
        let (png, width, height) = rasterize_svg(&rendered.svg, 1.0, Some([255, 255, 255, 255])).unwrap();
        assert!(width > 100 && height > 30, "size {width}x{height}");
        let (w, h, rgba) = formularly_picture::pipeline::pngcodec::decode_rgba(&png).unwrap();
        assert_eq!((w, h), (width, height));
        let mut columns = vec![false; w as usize];
        let mut ink = 0usize;
        for y in 0..h {
            for x in 0..w {
                let i = ((y * w + x) * 4) as usize;
                let lum = rgba[i] as u32 + rgba[i + 1] as u32 + rgba[i + 2] as u32;
                if lum < 3 * 240 {
                    ink += 1;
                    columns[x as usize] = true;
                }
            }
        }
        let inked_columns = columns.iter().filter(|v| **v).count();
        assert!(ink > 500, "too few dark pixels: {ink}");
        // Glyphs must span most of the equation width, not just one drawn path.
        assert!(
            inked_columns * 2 > w as usize,
            "ink covers only {inked_columns} of {w} columns"
        );
    }
}
