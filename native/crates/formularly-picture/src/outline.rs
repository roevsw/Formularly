//! Text outlining: convert text runs into filled glyph paths with ttf-parser.
//!
//! Metafile text records depend on the fonts installed on the viewing
//! machine.  Outlining turns each glyph into vector contours so the picture
//! prints identically everywhere; it is also the way single-byte WMF text
//! records can carry maths symbols outside Windows-1252.

use std::sync::Arc;

use ttf_parser::{Face, OutlineBuilder};

use crate::draw::{LineCap, LineJoin, Op, Picture};
use crate::error::PictureError;
use crate::geom::Point;
use crate::path::{Path, Segment};

/// One TrueType/OpenType face used for outlining.
#[derive(Clone)]
pub struct FontFace {
    pub data: Arc<Vec<u8>>,
    pub index: u32,
}

impl FontFace {
    pub fn new(data: impl Into<Vec<u8>>) -> Self {
        Self { data: Arc::new(data.into()), index: 0 }
    }

    pub fn with_index(data: impl Into<Vec<u8>>, index: u32) -> Self {
        Self { data: Arc::new(data.into()), index }
    }

    fn face(&self) -> Result<Face<'_>, PictureError> {
        Face::parse(&self.data, self.index)
            .map_err(|e| PictureError::Invalid(format!("cannot parse font: {e}")))
    }
}

/// Regular/italic/bold/bold-italic faces for text outlining.
#[derive(Clone, Default)]
pub struct FontSet {
    pub regular: Option<FontFace>,
    pub italic: Option<FontFace>,
    pub bold: Option<FontFace>,
    pub bold_italic: Option<FontFace>,
}

impl FontSet {
    pub fn new(regular: FontFace) -> Self {
        Self { regular: Some(regular), italic: None, bold: None, bold_italic: None }
    }

    fn pick(&self, italic: bool, bold: bool) -> Option<&FontFace> {
        match (italic, bold) {
            (true, true) => self
                .bold_italic
                .as_ref()
                .or(self.bold.as_ref())
                .or(self.italic.as_ref())
                .or(self.regular.as_ref()),
            (true, false) => self.italic.as_ref().or(self.regular.as_ref()),
            (false, true) => self.bold.as_ref().or(self.regular.as_ref()),
            (false, false) => self.regular.as_ref(),
        }
    }
}

struct PathBuilder {
    scale_x: f64,
    scale_y: f64,
    x: f64,
    y: f64,
    segments: Vec<Segment>,
}

impl PathBuilder {
    fn map(&self, x: f32, y: f32) -> Point {
        // Font coordinates are y-up with the origin on the baseline.
        Point::new(self.x + x as f64 * self.scale_x, self.y - y as f64 * self.scale_y)
    }
}

impl OutlineBuilder for PathBuilder {
    fn move_to(&mut self, x: f32, y: f32) {
        self.segments.push(Segment::MoveTo(self.map(x, y)));
    }

    fn line_to(&mut self, x: f32, y: f32) {
        self.segments.push(Segment::LineTo(self.map(x, y)));
    }

    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        self.segments.push(Segment::QuadTo { ctrl: self.map(x1, y1), to: self.map(x, y) });
    }

    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        self.segments.push(Segment::CubicTo {
            c1: self.map(x1, y1),
            c2: self.map(x2, y2),
            to: self.map(x, y),
        });
    }

    fn close(&mut self) {
        self.segments.push(Segment::Close);
    }
}

struct ParsedFace<'a> {
    face: Face<'a>,
    upem: f64,
}

impl<'a> ParsedFace<'a> {
    fn new(font: &'a FontFace) -> Result<Self, PictureError> {
        let face = font.face()?;
        let upem = face.units_per_em() as f64;
        if upem <= 0.0 {
            return Err(PictureError::Invalid("font has zero units per em".into()));
        }
        Ok(Self { face, upem })
    }
}

/// Convert all text runs of `picture` into filled glyph outlines.  Ops without
/// text are copied unchanged; the picture metadata is preserved.
pub fn outline_text(picture: &Picture, fonts: &FontSet) -> Result<Picture, PictureError> {
    let mut out = picture.clone();
    out.ops.clear();
    let mut faces: [Option<ParsedFace>; 4] = [None, None, None, None];
    for op in &picture.ops {
        match op {
            Op::Text { x, y, text, size, color, italic, bold, sx, sy, dx, .. } => {
                let key = (if *italic { 1 } else { 0 }) | (if *bold { 2 } else { 0 });
                if faces[key].is_none() {
                    let font = fonts
                        .pick(*italic, *bold)
                        .ok_or_else(|| PictureError::Invalid("no font face for outlining".into()))?;
                    faces[key] = Some(ParsedFace::new(font)?);
                }
                let parsed = faces[key].as_ref().unwrap();
                let scale = size.abs() / parsed.upem;
                let char_count = text.chars().count();
                let mut pen_x = 0.0f64;
                for (i, ch) in text.chars().enumerate() {
                    let glyph_id = parsed.face.glyph_index(ch).ok_or_else(|| PictureError::MissingGlyph {
                        ch,
                        face: picture.font.clone(),
                    })?;
                    let advance = match dx {
                        Some(list) if list.len() == char_count => list[i] * sx,
                        _ => parsed.face.glyph_hor_advance(glyph_id).unwrap_or(0) as f64 * scale * sx,
                    };
                    let mut builder = PathBuilder {
                        scale_x: scale * sx,
                        scale_y: scale * sy,
                        x: x + pen_x,
                        y: *y,
                        segments: Vec::new(),
                    };
                    if parsed.face.outline_glyph(glyph_id, &mut builder).is_some() {
                        let path = Path::from_segments(builder.segments);
                        out.ops.push(Op::Path {
                            path,
                            fill: Some(*color),
                            stroke: None,
                            width: 0.0,
                            linecap: LineCap::Butt,
                            linejoin: LineJoin::Miter,
                            dash: None,
                            even_odd: false,
                        });
                    }
                    pen_x += advance;
                }
            }
            other => out.ops.push(other.clone()),
        }
    }
    Ok(out)
}

impl Picture {
    /// Return a copy where every text run is replaced by glyph outlines.
    pub fn outline_text(&self, fonts: &FontSet) -> Result<Picture, PictureError> {
        outline_text(self, fonts)
    }
}
