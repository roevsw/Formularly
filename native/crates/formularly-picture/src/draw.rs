//! The picture model: a resolved vector display list in points.
//!
//! Coordinates are in points with the origin at the top-left corner of the
//! picture and y growing downwards.  The maths baseline lies at
//! `height_pt - depth_pt`.  Input parsers normalise the editor's layout ops
//! (em units, baseline at y = 0) and SVG output into this representation.

use serde_json::Value as Json;

use crate::color::Color;
use crate::error::PictureError;
use crate::geom::{round_half_up, Affine, Point, Rect};
use crate::path::{Path, Segment};

/// Default text colour used by the editor's renderer.
pub const DEFAULT_COLOR: Color = Color { r: 0x11, g: 0x18, b: 0x27, a: 255 };
/// Default text face written into metafile font records.
pub const DEFAULT_FONT: &str = "Cambria Math";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LineCap {
    Butt,
    Round,
    Square,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LineJoin {
    Miter,
    Round,
    Bevel,
}

/// One drawing primitive in picture coordinates (points, top-left origin).
#[derive(Clone, Debug, PartialEq)]
pub enum Op {
    Path {
        path: Path,
        fill: Option<Color>,
        stroke: Option<Color>,
        /// Stroke width in points.
        width: f64,
        linecap: LineCap,
        linejoin: LineJoin,
        /// Dash pattern in points (`on`, `off`, ...).
        dash: Option<Vec<f64>>,
        even_odd: bool,
    },
    Rect {
        x: f64,
        y: f64,
        w: f64,
        h: f64,
        fill: Option<Color>,
        stroke: Option<Color>,
        width: f64,
        dash: Option<Vec<f64>>,
    },
    Circle {
        cx: f64,
        cy: f64,
        r: f64,
        fill: Option<Color>,
        stroke: Option<Color>,
        width: f64,
    },
    Text {
        /// Left edge of the text run on the baseline, in points.
        x: f64,
        /// Baseline position, in points.
        y: f64,
        text: String,
        /// Em height in points.
        size: f64,
        color: Color,
        italic: bool,
        bold: bool,
        mono: bool,
        sx: f64,
        sy: f64,
        /// Optional per-character advances in points.
        dx: Option<Vec<f64>>,
    },
}

impl Op {
    /// Conservative bounding box of the primitive in picture coordinates.
    pub fn bounds(&self) -> Option<Rect> {
        let mut r = match self {
            Op::Path { path, fill, stroke, width, .. } => {
                let mut b = path.bounds()?;
                if fill.is_none() && stroke.is_none() {
                    return None;
                }
                if stroke.is_some() {
                    let pad = width.abs() * 0.5;
                    b.left -= pad;
                    b.top -= pad;
                    b.right += pad;
                    b.bottom += pad;
                }
                b
            }
            Op::Rect { x, y, w, h, fill, stroke, width, .. } => {
                if fill.is_none() && stroke.is_none() {
                    return None;
                }
                let pad = if stroke.is_some() { width.abs() * 0.5 } else { 0.0 };
                Rect {
                    left: x.min(x + w) - pad,
                    top: y.min(y + h) - pad,
                    right: x.max(x + w) + pad,
                    bottom: y.max(y + h) + pad,
                }
            }
            Op::Circle { cx, cy, r, fill, stroke, width } => {
                if fill.is_none() && stroke.is_none() {
                    return None;
                }
                let pad = if stroke.is_some() { width.abs() * 0.5 } else { 0.0 };
                Rect {
                    left: cx - r.abs() - pad,
                    top: cy - r.abs() - pad,
                    right: cx + r.abs() + pad,
                    bottom: cy + r.abs() + pad,
                }
            }
            Op::Text { x, y, text, size, sx, sy, dx, .. } => {
                if text.is_empty() {
                    return None;
                }
                let width: f64 = match dx {
                    Some(list) if !list.is_empty() => list.iter().sum::<f64>() * sx.abs(),
                    _ => text.chars().count() as f64 * size.abs() * 0.62 * sx.abs(),
                };
                let s = size.abs() * sy.abs();
                Rect {
                    left: *x,
                    top: y - s * 0.82,
                    right: x + width.max(size.abs() * 0.2),
                    bottom: y + s * 0.26,
                }
            }
        };
        // Normalise inverted rectangles.
        if r.right < r.left {
            std::mem::swap(&mut r.left, &mut r.right);
        }
        if r.bottom < r.top {
            std::mem::swap(&mut r.top, &mut r.bottom);
        }
        Some(r)
    }
}

/// A complete equation picture: geometry plus the embedded Formularly payload.
#[derive(Clone, Debug, PartialEq)]
pub struct Picture {
    /// Picture width in points.
    pub width_pt: f64,
    /// Picture height in points.
    pub height_pt: f64,
    /// Distance from the maths baseline to the bottom edge, in points.
    pub depth_pt: f64,
    /// UTF-8 JSON payload carried by the Formularly comment record.
    pub payload: Vec<u8>,
    /// Paint order, back to front.
    pub ops: Vec<Op>,
    /// Default paint colour (`currentColor`).
    pub color: Color,
    /// Text face written into metafile font records.
    pub font: String,
}

impl Default for Picture {
    fn default() -> Self {
        Self {
            width_pt: 1.0,
            height_pt: 1.0,
            depth_pt: 0.0,
            payload: Vec::new(),
            ops: Vec::new(),
            color: DEFAULT_COLOR,
            font: DEFAULT_FONT.to_string(),
        }
    }
}

impl Picture {
    pub fn new(width_pt: f64, height_pt: f64, depth_pt: f64) -> Self {
        Self { width_pt, height_pt, depth_pt, ..Self::default() }
    }

    pub fn baseline_from_top_pt(&self) -> f64 {
        self.height_pt - self.depth_pt
    }

    /// Baseline record value in 1/16 pt (distance from the baseline down to
    /// the bottom edge of the picture).
    pub fn baseline_16ths(&self) -> u16 {
        round_half_up(self.depth_pt * 16.0).clamp(0, u16::MAX as i64) as u16
    }

    /// Word `w:position` value in half-points (negative lowers the run).
    pub fn position_halfpoints(&self) -> i32 {
        -round_half_up(self.depth_pt * 2.0) as i32
    }

    pub fn width_twips(&self) -> i64 {
        round_half_up(self.width_pt * 20.0)
    }

    pub fn height_twips(&self) -> i64 {
        round_half_up(self.height_pt * 20.0)
    }

    pub fn width_emu(&self) -> i64 {
        round_half_up(self.width_pt * 12700.0)
    }

    pub fn height_emu(&self) -> i64 {
        round_half_up(self.height_pt * 12700.0)
    }

    pub fn payload_str(&self) -> Option<&str> {
        std::str::from_utf8(&self.payload).ok()
    }

    pub fn set_payload_json(&mut self, payload: &str) {
        self.payload = payload.as_bytes().to_vec();
    }

    /// Check that all measurements are finite and inside the format limits.
    pub fn validate(&self) -> Result<(), PictureError> {
        if !(self.width_pt.is_finite() && self.width_pt > 0.0) {
            return Err(PictureError::Invalid(format!("width_pt must be positive, got {}", self.width_pt)));
        }
        if !(self.height_pt.is_finite() && self.height_pt > 0.0) {
            return Err(PictureError::Invalid(format!("height_pt must be positive, got {}", self.height_pt)));
        }
        if !self.depth_pt.is_finite() || self.depth_pt < 0.0 || self.depth_pt > self.height_pt + 1e-6 {
            return Err(PictureError::Invalid(format!(
                "depth_pt {} must lie between 0 and height_pt {}",
                self.depth_pt, self.height_pt
            )));
        }
        if !self.font.is_ascii() || self.font.is_empty() {
            return Err(PictureError::Invalid("font face name must be non-empty ASCII".into()));
        }
        if round_half_up(self.depth_pt * 16.0) > u16::MAX as i64 {
            return Err(PictureError::Invalid(format!(
                "depth_pt {} exceeds the 1/16 pt baseline record range",
                self.depth_pt
            )));
        }
        for op in &self.ops {
            check_op(op)?;
        }
        Ok(())
    }

    /// Union of the bounding boxes of all drawing primitives.
    pub fn bounds(&self) -> Option<Rect> {
        let mut out: Option<Rect> = None;
        for op in &self.ops {
            if let Some(b) = op.bounds() {
                out = Some(match out {
                    None => b,
                    Some(r) => r.union(&b),
                });
            }
        }
        out
    }

    /// Build a picture from the editor's layout output wrapper:
    ///
    /// ```json
    /// { "layout": { "w": 8.0, "h": 2.2, "d": 0.6, "ops": [ ... ] },
    ///   "font_size_pt": 12.0, "padding_em": 0.2,
    ///   "payload": { ... } }
    /// ```
    ///
    /// Layout ops are in em units with the maths baseline at y = 0.
    pub fn from_layout_json(json: &str) -> Result<Picture, PictureError> {
        let root: Json = serde_json::from_str(json).map_err(|e| PictureError::Json(e.to_string()))?;
        let layout = root.get("layout").ok_or_else(|| PictureError::Json("missing \"layout\" object".into()))?;
        let w = json_num(layout, "w").ok_or_else(|| PictureError::Json("layout.w must be a number".into()))?;
        let h = json_num(layout, "h").ok_or_else(|| PictureError::Json("layout.h must be a number".into()))?;
        let d = json_num(layout, "d").unwrap_or(0.0);
        let ops = layout
            .get("ops")
            .and_then(|v| v.as_array())
            .ok_or_else(|| PictureError::Json("layout.ops must be an array".into()))?;
        let font_size_pt = json_num(&root, "font_size_pt").unwrap_or(12.0);
        if !(font_size_pt.is_finite() && font_size_pt > 0.0) {
            return Err(PictureError::Json("font_size_pt must be positive".into()));
        }
        let pad = json_num(&root, "padding_em").unwrap_or(0.2);
        if !pad.is_finite() || pad < 0.0 {
            return Err(PictureError::Json("padding_em must be non-negative".into()));
        }
        let width_pt = (w + 2.0 * pad) * font_size_pt;
        let height_pt = (h + d + 2.0 * pad) * font_size_pt;
        let depth_pt = (d + pad) * font_size_pt;
        let base = Affine { a: font_size_pt, b: 0.0, c: 0.0, d: font_size_pt, e: pad * font_size_pt, f: (h + pad) * font_size_pt };
        let mut picture = Picture::new(width_pt, height_pt, depth_pt);
        picture.color = root_color(&root)?;
        if let Some(font) = root.get("font").and_then(|v| v.as_str()) {
            picture.font = font.to_string();
        }
        picture.payload = root_payload(&root)?;
        parse_ops(ops, &base, &picture.color, &mut picture.ops)?;
        picture.validate()?;
        Ok(picture)
    }

    /// Build a picture from the normalised point-based JSON description:
    ///
    /// ```json
    /// { "width_pt": 96.3, "height_pt": 34.6, "depth_pt": 12.0,
    ///   "payload": { ... }, "ops": [ ... ] }
    /// ```
    ///
    /// Ops are in points in picture coordinates (top-left origin, y down).
    pub fn from_json(json: &str) -> Result<Picture, PictureError> {
        let root: Json = serde_json::from_str(json).map_err(|e| PictureError::Json(e.to_string()))?;
        let (width_pt, height_pt, depth_pt) = if let Some(w) = json_num(&root, "width_pt") {
            let h = json_num(&root, "height_pt")
                .ok_or_else(|| PictureError::Json("height_pt must be a number".into()))?;
            let d = json_num(&root, "depth_pt").unwrap_or(0.0);
            (w, h, d)
        } else if let Some(w_em) = json_num(&root, "width_em") {
            let fs = json_num(&root, "font_size_pt").unwrap_or(12.0);
            let h_em = json_num(&root, "height_em")
                .ok_or_else(|| PictureError::Json("height_em must be a number".into()))?;
            let d_em = json_num(&root, "depth_em").unwrap_or(0.0);
            (w_em * fs, h_em * fs, d_em * fs)
        } else {
            return Err(PictureError::Json("missing width_pt".into()));
        };
        let ops = root
            .get("ops")
            .and_then(|v| v.as_array())
            .ok_or_else(|| PictureError::Json("ops must be an array".into()))?;
        let mut picture = Picture::new(width_pt, height_pt, depth_pt);
        picture.color = root_color(&root)?;
        if let Some(font) = root.get("font").and_then(|v| v.as_str()) {
            picture.font = font.to_string();
        }
        picture.payload = root_payload(&root)?;
        parse_ops(ops, &Affine::IDENTITY, &picture.color, &mut picture.ops)?;
        picture.validate()?;
        Ok(picture)
    }
}

fn check_op(op: &Op) -> Result<(), PictureError> {
    let finite = |v: f64, what: &str| -> Result<(), PictureError> {
        if v.is_finite() {
            Ok(())
        } else {
            Err(PictureError::Invalid(format!("{what} is not a finite number")))
        }
    };
    match op {
        Op::Path { path, width, dash, .. } => {
            finite(*width, "stroke width")?;
            for seg in &path.segments {
                let pts: Vec<Point> = match seg {
                    Segment::MoveTo(p) | Segment::LineTo(p) => vec![*p],
                    Segment::QuadTo { ctrl, to } => vec![*ctrl, *to],
                    Segment::CubicTo { c1, c2, to } => vec![*c1, *c2, *to],
                    Segment::Close => Vec::new(),
                };
                for p in pts {
                    finite(p.x, "path x")?;
                    finite(p.y, "path y")?;
                }
            }
            if let Some(d) = dash {
                for v in d {
                    finite(*v, "dash length")?;
                }
            }
        }
        Op::Rect { x, y, w, h, width, .. } => {
            finite(*x, "rect x")?;
            finite(*y, "rect y")?;
            finite(*w, "rect w")?;
            finite(*h, "rect h")?;
            finite(*width, "stroke width")?;
        }
        Op::Circle { cx, cy, r, width, .. } => {
            finite(*cx, "circle cx")?;
            finite(*cy, "circle cy")?;
            finite(*r, "circle r")?;
            finite(*width, "stroke width")?;
        }
        Op::Text { x, y, size, sx, sy, dx, .. } => {
            finite(*x, "text x")?;
            finite(*y, "text y")?;
            finite(*size, "text size")?;
            finite(*sx, "text sx")?;
            finite(*sy, "text sy")?;
            if *size <= 0.0 {
                return Err(PictureError::Invalid("text size must be positive".into()));
            }
            if let Some(d) = dx {
                for v in d {
                    finite(*v, "text advance")?;
                }
            }
        }
    }
    Ok(())
}

pub(crate) fn json_num(v: &Json, key: &str) -> Option<f64> {
    v.get(key).and_then(|x| x.as_f64())
}

fn root_color(root: &Json) -> Result<Color, PictureError> {
    match root.get("color") {
        None | Some(Json::Null) => Ok(DEFAULT_COLOR),
        Some(Json::String(s)) => Color::parse(s, DEFAULT_COLOR).ok_or_else(|| PictureError::Color(s.clone())),
        Some(_) => Err(PictureError::Json("color must be a string".into())),
    }
}

pub(crate) fn root_payload(root: &Json) -> Result<Vec<u8>, PictureError> {
    let text = root.get("payload_text");
    let value = root.get("payload");
    match (text, value) {
        (Some(Json::String(t)), _) => Ok(t.as_bytes().to_vec()),
        (Some(_), _) => Err(PictureError::Json("payload_text must be a string".into())),
        (None, Some(Json::Null)) | (None, None) => Ok(Vec::new()),
        (None, Some(Json::String(s))) => Ok(s.as_bytes().to_vec()),
        (None, Some(v)) => Ok(crate::canonical::canonical_json(v).into_bytes()),
    }
}

fn parse_paint(v: Option<&Json>, default: Color) -> Result<Option<Color>, PictureError> {
    match v {
        None | Some(Json::Null) => Ok(None),
        Some(Json::String(s)) => {
            let t = s.trim();
            if t.eq_ignore_ascii_case("none") || t.eq_ignore_ascii_case("transparent") {
                Ok(None)
            } else {
                Color::parse(t, default)
                    .map(Some)
                    .ok_or_else(|| PictureError::Color(t.to_string()))
            }
        }
        Some(_) => Err(PictureError::Json("paint must be a string".into())),
    }
}

fn parse_dash(v: Option<&Json>, scale: f64) -> Result<Option<Vec<f64>>, PictureError> {
    match v {
        None | Some(Json::Null) => Ok(None),
        Some(Json::String(s)) => {
            let lower = s.trim().to_ascii_lowercase();
            let pattern = match lower.as_str() {
                "dash" | "dashed" => Some(vec![0.18 * scale, 0.12 * scale]),
                "dot" | "dotted" => Some(vec![0.05 * scale, 0.10 * scale]),
                _ => None,
            };
            Ok(pattern)
        }
        Some(Json::Array(items)) => {
            let mut out = Vec::with_capacity(items.len());
            for item in items {
                let n = item
                    .as_f64()
                    .ok_or_else(|| PictureError::Json("dash entries must be numbers".into()))?;
                out.push(n * scale);
            }
            if out.is_empty() {
                Ok(None)
            } else {
                Ok(Some(out))
            }
        }
        Some(_) => Err(PictureError::Json("dash must be a string or an array".into())),
    }
}

fn parse_linecap(v: Option<&Json>) -> LineCap {
    match v.and_then(|x| x.as_str()).unwrap_or("butt") {
        "round" => LineCap::Round,
        "square" => LineCap::Square,
        _ => LineCap::Butt,
    }
}

fn parse_linejoin(v: Option<&Json>) -> LineJoin {
    match v.and_then(|x| x.as_str()).unwrap_or("miter") {
        "round" => LineJoin::Round,
        "bevel" => LineJoin::Bevel,
        _ => LineJoin::Miter,
    }
}

/// Convert layout-style ops (em or point units) into picture-space ops.
pub(crate) fn parse_ops(
    ops: &[Json],
    base: &Affine,
    default_color: &Color,
    out: &mut Vec<Op>,
) -> Result<(), PictureError> {
    let scale = base.scale_factor();
    for op in ops {
        let kind = match op.get("t").and_then(|v| v.as_str()) {
            Some(k) => k,
            None => return Err(PictureError::Json("op is missing the \"t\" field".into())),
        };
        let op_color = match op.get("color") {
            Some(Json::String(s)) if s != "currentColor" => {
                Color::parse(s, *default_color).ok_or_else(|| PictureError::Color(s.clone()))?
            }
            _ => *default_color,
        };
        match kind {
            "path" => {
                let d = op
                    .get("d")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| PictureError::Json("path op is missing \"d\"".into()))?;
                let path = Path::parse(d)?;
                let ox = json_num(op, "x").unwrap_or(0.0);
                let oy = json_num(op, "y").unwrap_or(0.0);
                let local = base.multiply(&Affine::translate(ox, oy));
                let fill = parse_paint(op.get("fill"), op_color)?;
                let stroke = match op.get("stroke") {
                    None => Some(op_color),
                    Some(v) => parse_paint(Some(v), op_color)?,
                };
                let width = json_num(op, "width").unwrap_or(0.05) * scale;
                let dash = parse_dash(op.get("dash"), scale)?;
                let even_odd = op
                    .get("fillRule")
                    .and_then(|v| v.as_str())
                    .map(|s| s == "evenodd")
                    .unwrap_or(false);
                out.push(Op::Path {
                    path: path.transform(&local),
                    fill,
                    stroke,
                    width,
                    linecap: parse_linecap(op.get("linecap")),
                    linejoin: parse_linejoin(op.get("linejoin")),
                    dash,
                    even_odd,
                });
            }
            "rule" => {
                let x = json_num(op, "x").unwrap_or(0.0);
                let y = json_num(op, "y").unwrap_or(0.0);
                let w = json_num(op, "w").unwrap_or(0.0);
                let h = json_num(op, "h").unwrap_or(0.0);
                let p0 = base.apply(Point::new(x, y));
                let p1 = base.apply(Point::new(x + w, y + h));
                out.push(Op::Rect {
                    x: p0.x.min(p1.x),
                    y: p0.y.min(p1.y),
                    w: (p1.x - p0.x).abs(),
                    h: (p1.y - p0.y).abs(),
                    fill: Some(op_color),
                    stroke: None,
                    width: 0.0,
                    dash: None,
                });
            }
            "rect" => {
                let x = json_num(op, "x").unwrap_or(0.0);
                let y = json_num(op, "y").unwrap_or(0.0);
                let w = json_num(op, "w").unwrap_or(0.0);
                let h = json_num(op, "h").unwrap_or(0.0);
                let rx = json_num(op, "rx").unwrap_or(0.0);
                let ry = json_num(op, "ry").unwrap_or(rx);
                let fill = parse_paint(op.get("fill"), op_color)?;
                let stroke = parse_paint(op.get("stroke"), op_color)?;
                let width = json_num(op, "width").unwrap_or(0.04) * scale;
                let dash = parse_dash(op.get("dash"), scale)?;
                if rx > 0.0 || ry > 0.0 {
                    let path = Path::rounded_rect(x, y, w, h, rx, ry).transform(base);
                    out.push(Op::Path {
                        path,
                        fill,
                        stroke,
                        width,
                        linecap: LineCap::Round,
                        linejoin: LineJoin::Round,
                        dash,
                        even_odd: false,
                    });
                } else {
                    let p0 = base.apply(Point::new(x, y));
                    let p1 = base.apply(Point::new(x + w, y + h));
                    out.push(Op::Rect {
                        x: p0.x.min(p1.x),
                        y: p0.y.min(p1.y),
                        w: (p1.x - p0.x).abs(),
                        h: (p1.y - p0.y).abs(),
                        fill,
                        stroke,
                        width,
                        dash,
                    });
                }
            }
            "circle" => {
                let x = json_num(op, "x").unwrap_or(0.0);
                let y = json_num(op, "y").unwrap_or(0.0);
                let r = json_num(op, "r").unwrap_or(0.0);
                let c = base.apply(Point::new(x, y));
                let fill = match op.get("fill") {
                    None => Some(op_color),
                    Some(v) => parse_paint(Some(v), op_color)?,
                };
                let stroke = parse_paint(op.get("stroke"), op_color)?;
                let width = json_num(op, "width").unwrap_or(0.04) * scale;
                out.push(Op::Circle {
                    cx: c.x,
                    cy: c.y,
                    r: r * scale,
                    fill,
                    stroke,
                    width,
                });
            }
            "vline" | "hline" => {
                let (p0, p1) = if kind == "vline" {
                    let x = json_num(op, "x").unwrap_or(0.0);
                    (Point::new(x, json_num(op, "y0").unwrap_or(0.0)), Point::new(x, json_num(op, "y1").unwrap_or(0.0)))
                } else {
                    let y = json_num(op, "y").unwrap_or(0.0);
                    (Point::new(json_num(op, "x0").unwrap_or(0.0), y), Point::new(json_num(op, "x1").unwrap_or(0.0), y))
                };
                let path = Path::from_segments(vec![
                    Segment::MoveTo(base.apply(p0)),
                    Segment::LineTo(base.apply(p1)),
                ]);
                let width = json_num(op, "width").unwrap_or(0.04) * scale;
                let dash = parse_dash(op.get("dash"), scale)?;
                out.push(Op::Path {
                    path,
                    fill: None,
                    stroke: Some(op_color),
                    width,
                    linecap: LineCap::Round,
                    linejoin: LineJoin::Round,
                    dash,
                    even_odd: false,
                });
            }
            "text" => {
                let text = op.get("text").and_then(|v| v.as_str()).unwrap_or("").to_string();
                if text.is_empty() {
                    continue;
                }
                let x = json_num(op, "x").unwrap_or(0.0);
                let y = json_num(op, "y").unwrap_or(0.0);
                let p = base.apply(Point::new(x, y));
                let size = json_num(op, "size").unwrap_or(1.0) * scale;
                let sx = json_num(op, "sx").unwrap_or(1.0);
                let sy = json_num(op, "sy").unwrap_or(1.0);
                let style = op.get("style").and_then(|v| v.as_str()).unwrap_or("");
                let italic = op.get("italic").and_then(|v| v.as_bool()).unwrap_or(false)
                    || style.contains("italic");
                let bold = op.get("bold").and_then(|v| v.as_bool()).unwrap_or(false)
                    || style.contains("bold");
                let mono = op.get("role").and_then(|v| v.as_str()) == Some("mono");
                let dx = match op.get("dx") {
                    Some(Json::Number(n)) => Some(vec![n.as_f64().unwrap_or(0.0) * scale]),
                    Some(Json::Array(items)) => {
                        let mut vals = Vec::with_capacity(items.len());
                        for item in items {
                            vals.push(
                                item.as_f64()
                                    .ok_or_else(|| PictureError::Json("text dx entries must be numbers".into()))?
                                    * scale,
                            );
                        }
                        Some(vals)
                    }
                    _ => None,
                };
                out.push(Op::Text {
                    x: p.x,
                    y: p.y,
                    text,
                    size,
                    color: op_color,
                    italic,
                    bold,
                    mono,
                    sx,
                    sy,
                    dx,
                });
            }
            "placeholder" => {
                let x = json_num(op, "x").unwrap_or(0.0);
                let y = json_num(op, "y").unwrap_or(0.0);
                let w = json_num(op, "w").unwrap_or(0.0);
                let h = json_num(op, "h").unwrap_or(0.0);
                let p0 = base.apply(Point::new(x, y));
                let p1 = base.apply(Point::new(x + w, y + h));
                out.push(Op::Rect {
                    x: p0.x.min(p1.x),
                    y: p0.y.min(p1.y),
                    w: (p1.x - p0.x).abs(),
                    h: (p1.y - p0.y).abs(),
                    fill: None,
                    stroke: Some(op_color),
                    width: 0.025 * scale,
                    dash: Some(vec![0.09 * scale, 0.07 * scale]),
                });
            }
            "group" => {
                let ox = json_num(op, "x").unwrap_or(0.0);
                let oy = json_num(op, "y").unwrap_or(0.0);
                let local = base.multiply(&Affine::translate(ox, oy));
                if let Some(children) = op.get("ops").and_then(|v| v.as_array()) {
                    parse_ops(children, &local, default_color, out)?;
                }
            }
            _ => {
                // Unknown op kinds are ignored, matching the SVG renderer.
            }
        }
    }
    Ok(())
}
