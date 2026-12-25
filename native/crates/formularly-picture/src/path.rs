//! SVG path data parsing and conversion to strokable/fillable sub-paths.
//!
//! Every SVG 1.1 path command is supported, including elliptical arcs, which
//! are converted to cubic Bézier curves with the standard endpoint-to-centre
//! parameterisation.  Curves can be flattened deterministically with a fixed
//! flatness tolerance, which is how WMF and filled EMF shapes are produced.

use crate::error::PictureError;
use crate::geom::{Affine, Point, Rect};

/// One command of an absolute SVG path.
#[derive(Clone, Debug, PartialEq)]
pub enum Segment {
    MoveTo(Point),
    LineTo(Point),
    QuadTo { ctrl: Point, to: Point },
    CubicTo { c1: Point, c2: Point, to: Point },
    Close,
}

/// One curve of a sub-path (the start point is stored on the sub-path).
#[derive(Clone, Debug, PartialEq)]
pub enum Curve {
    Line(Point),
    Quad { ctrl: Point, to: Point },
    Cubic { c1: Point, c2: Point, to: Point },
}

/// A contiguous run of curves starting at `start`.
#[derive(Clone, Debug, PartialEq)]
pub struct SubPath {
    pub start: Point,
    pub curves: Vec<Curve>,
    pub closed: bool,
}

impl Curve {
    pub fn end(&self) -> Point {
        match self {
            Curve::Line(to) => *to,
            Curve::Quad { to, .. } => *to,
            Curve::Cubic { to, .. } => *to,
        }
    }
}

impl SubPath {
    pub fn end_point(&self) -> Point {
        self.curves.last().map(|c| c.end()).unwrap_or(self.start)
    }

    /// Control-point bounding box (always encloses the curve).
    pub fn bounds(&self) -> Rect {
        let mut r = Rect { left: self.start.x, top: self.start.y, right: self.start.x, bottom: self.start.y };
        let mut include = |p: Point| r.include(p);
        for c in &self.curves {
            match c {
                Curve::Line(to) => include(*to),
                Curve::Quad { ctrl, to } => {
                    include(*ctrl);
                    include(*to);
                }
                Curve::Cubic { c1, c2, to } => {
                    include(*c1);
                    include(*c2);
                    include(*to);
                }
            }
        }
        r
    }

    pub fn transform(&self, m: &Affine) -> SubPath {
        let map = |p: Point| m.apply(p);
        SubPath {
            start: map(self.start),
            curves: self
                .curves
                .iter()
                .map(|c| match c {
                    Curve::Line(to) => Curve::Line(map(*to)),
                    Curve::Quad { ctrl, to } => Curve::Quad { ctrl: map(*ctrl), to: map(*to) },
                    Curve::Cubic { c1, c2, to } => Curve::Cubic { c1: map(*c1), c2: map(*c2), to: map(*to) },
                })
                .collect(),
            closed: self.closed,
        }
    }

    /// Flatten the sub-path into a polyline with a maximum flatness error of
    /// `tolerance` in the same units as the points.  Closed sub-paths end with
    /// their start point.
    pub fn flatten(&self, tolerance: f64) -> Vec<Point> {
        let tol = tolerance.max(1e-6);
        let mut pts: Vec<Point> = vec![self.start];
        let mut cur = self.start;
        let push = |pts: &mut Vec<Point>, p: Point| {
            if pts.last().map_or(true, |q| (q.x - p.x).abs() > 1e-9 || (q.y - p.y).abs() > 1e-9) {
                pts.push(p);
            }
        };
        for c in &self.curves {
            match c {
                Curve::Line(to) => {
                    push(&mut pts, *to);
                    cur = *to;
                }
                Curve::Quad { ctrl, to } => {
                    // Degree elevation to a cubic is exact.
                    let c1 = Point::new(cur.x + 2.0 / 3.0 * (ctrl.x - cur.x), cur.y + 2.0 / 3.0 * (ctrl.y - cur.y));
                    let c2 = Point::new(to.x + 2.0 / 3.0 * (ctrl.x - to.x), to.y + 2.0 / 3.0 * (ctrl.y - to.y));
                    flatten_cubic(cur, c1, c2, *to, tol, &mut pts, 0);
                    cur = *to;
                }
                Curve::Cubic { c1, c2, to } => {
                    flatten_cubic(cur, *c1, *c2, *to, tol, &mut pts, 0);
                    cur = *to;
                }
            }
        }
        if self.closed && pts.last().map_or(true, |q| q.distance(self.start) > 1e-9) {
            pts.push(self.start);
        }
        pts
    }
}

fn midpoint(a: Point, b: Point) -> Point {
    Point::new((a.x + b.x) * 0.5, (a.y + b.y) * 0.5)
}

fn cubic_is_flat(p0: Point, c1: Point, c2: Point, p3: Point, tol: f64) -> bool {
    let dx = p3.x - p0.x;
    let dy = p3.y - p0.y;
    let len2 = dx * dx + dy * dy;
    let dist = |p: Point| -> f64 {
        if len2 < 1e-14 {
            ((p.x - p0.x).powi(2) + (p.y - p0.y).powi(2)).sqrt()
        } else {
            ((p.x - p0.x) * dy - (p.y - p0.y) * dx).abs() / len2.sqrt()
        }
    };
    dist(c1).max(dist(c2)) <= tol
}

fn flatten_cubic(p0: Point, c1: Point, c2: Point, p3: Point, tol: f64, out: &mut Vec<Point>, depth: u32) {
    if depth >= 18 || cubic_is_flat(p0, c1, c2, p3, tol) {
        if out.last().map_or(true, |q| (q.x - p3.x).abs() > 1e-9 || (q.y - p3.y).abs() > 1e-9) {
            out.push(p3);
        }
        return;
    }
    let p01 = midpoint(p0, c1);
    let p12 = midpoint(c1, c2);
    let p23 = midpoint(c2, p3);
    let p012 = midpoint(p01, p12);
    let p123 = midpoint(p12, p23);
    let p0123 = midpoint(p012, p123);
    flatten_cubic(p0, p01, p012, p0123, tol, out, depth + 1);
    flatten_cubic(p0123, p123, p23, p3, tol, out, depth + 1);
}

/// An absolute SVG path.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Path {
    pub segments: Vec<Segment>,
}

impl Path {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn from_segments(segments: Vec<Segment>) -> Self {
        Self { segments }
    }

    pub fn is_empty(&self) -> bool {
        self.segments.is_empty()
    }

    pub fn push(&mut self, seg: Segment) {
        self.segments.push(seg);
    }

    pub fn transform(&self, m: &Affine) -> Path {
        let map = |p: &Point| m.apply(*p);
        Path {
            segments: self
                .segments
                .iter()
                .map(|s| match s {
                    Segment::MoveTo(p) => Segment::MoveTo(map(p)),
                    Segment::LineTo(p) => Segment::LineTo(map(p)),
                    Segment::QuadTo { ctrl, to } => Segment::QuadTo { ctrl: map(ctrl), to: map(to) },
                    Segment::CubicTo { c1, c2, to } => Segment::CubicTo { c1: map(c1), c2: map(c2), to: map(to) },
                    Segment::Close => Segment::Close,
                })
                .collect(),
        }
    }

    /// Split the segment list into sub-paths with resolved start points.
    pub fn to_subpaths(&self) -> Vec<SubPath> {
        let mut out: Vec<SubPath> = Vec::new();
        let mut cur: Option<SubPath> = None;
        let mut start = Point::default();
        let mut pos = Point::default();
        for seg in &self.segments {
            match seg {
                Segment::MoveTo(p) => {
                    if let Some(sp) = cur.take() {
                        out.push(sp);
                    }
                    start = *p;
                    pos = *p;
                    cur = Some(SubPath { start, curves: Vec::new(), closed: false });
                }
                Segment::LineTo(p) => {
                    let sp = cur.get_or_insert_with(|| SubPath { start: pos, curves: Vec::new(), closed: false });
                    sp.curves.push(Curve::Line(*p));
                    pos = *p;
                }
                Segment::QuadTo { ctrl, to } => {
                    let sp = cur.get_or_insert_with(|| SubPath { start: pos, curves: Vec::new(), closed: false });
                    sp.curves.push(Curve::Quad { ctrl: *ctrl, to: *to });
                    pos = *to;
                }
                Segment::CubicTo { c1, c2, to } => {
                    let sp = cur.get_or_insert_with(|| SubPath { start: pos, curves: Vec::new(), closed: false });
                    sp.curves.push(Curve::Cubic { c1: *c1, c2: *c2, to: *to });
                    pos = *to;
                }
                Segment::Close => {
                    if let Some(sp) = cur.as_mut() {
                        sp.closed = true;
                    }
                    pos = start;
                    if let Some(sp) = cur.take() {
                        out.push(sp);
                    }
                }
            }
        }
        if let Some(sp) = cur.take() {
            out.push(sp);
        }
        out.retain(|sp| !sp.curves.is_empty());
        out
    }

    pub fn bounds(&self) -> Option<Rect> {
        let mut result: Option<Rect> = None;
        for sp in self.to_subpaths() {
            let b = sp.bounds();
            result = Some(match result {
                None => b,
                Some(r) => r.union(&b),
            });
        }
        result
    }

    /// Append a rounded rectangle (quarter circles approximated by cubics).
    pub fn rounded_rect(x: f64, y: f64, w: f64, h: f64, rx: f64, ry: f64) -> Path {
        let rx = rx.abs().min(w.abs() / 2.0);
        let ry = ry.abs().min(h.abs() / 2.0);
        let mut segs = Vec::new();
        if w <= 0.0 || h <= 0.0 {
            return Path { segments: segs };
        }
        if rx <= 0.0 || ry <= 0.0 {
            segs.push(Segment::MoveTo(Point::new(x, y)));
            segs.push(Segment::LineTo(Point::new(x + w, y)));
            segs.push(Segment::LineTo(Point::new(x + w, y + h)));
            segs.push(Segment::LineTo(Point::new(x, y + h)));
            segs.push(Segment::Close);
            return Path { segments: segs };
        }
        let k = 0.552_284_749_830_793_4;
        let kx = rx * k;
        let ky = ry * k;
        // Top edge, starting after the top-left corner.
        segs.push(Segment::MoveTo(Point::new(x + rx, y)));
        segs.push(Segment::LineTo(Point::new(x + w - rx, y)));
        // Top-right corner.
        segs.push(Segment::CubicTo {
            c1: Point::new(x + w - rx + kx, y),
            c2: Point::new(x + w, y + ry - ky),
            to: Point::new(x + w, y + ry),
        });
        segs.push(Segment::LineTo(Point::new(x + w, y + h - ry)));
        // Bottom-right corner.
        segs.push(Segment::CubicTo {
            c1: Point::new(x + w, y + h - ry + ky),
            c2: Point::new(x + w - rx + kx, y + h),
            to: Point::new(x + w - rx, y + h),
        });
        segs.push(Segment::LineTo(Point::new(x + rx, y + h)));
        // Bottom-left corner.
        segs.push(Segment::CubicTo {
            c1: Point::new(x + rx - kx, y + h),
            c2: Point::new(x, y + h - ry + ky),
            to: Point::new(x, y + h - ry),
        });
        segs.push(Segment::LineTo(Point::new(x, y + ry)));
        // Top-left corner.
        segs.push(Segment::CubicTo {
            c1: Point::new(x, y + ry - ky),
            c2: Point::new(x + rx - kx, y),
            to: Point::new(x + rx, y),
        });
        segs.push(Segment::Close);
        Path { segments: segs }
    }

    /// Parse SVG path data (`d` attribute).
    pub fn parse(d: &str) -> Result<Path, PictureError> {
        let mut lex = Lexer::new(d);
        let mut out = Path::default();
        let mut cur = Point::default();
        let mut sub_start = Point::default();
        let mut last_cmd: u8 = 0;
        let mut last_cubic_ctrl: Option<Point> = None;
        let mut last_quad_ctrl: Option<Point> = None;
        loop {
            lex.skip_sep();
            if lex.at_end() {
                break;
            }
            let b = lex.peek().unwrap();
            let cmd: u8;
            if b.is_ascii_alphabetic() {
                lex.advance();
                cmd = b;
            } else if last_cmd != 0 {
                cmd = match last_cmd {
                    b'M' => b'L',
                    b'm' => b'l',
                    other => other,
                };
            } else {
                return Err(PictureError::Path(format!("unexpected character at byte {}", lex.pos())));
            }
            match cmd {
                b'Z' | b'z' => {
                    out.push(Segment::Close);
                    cur = sub_start;
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                    last_cmd = cmd;
                    continue;
                }
                b'M' | b'm' => {
                    let rel = cmd == b'm';
                    let mut first = true;
                    loop {
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let p = if rel { Point::new(cur.x + x, cur.y + y) } else { Point::new(x, y) };
                        if first {
                            out.push(Segment::MoveTo(p));
                            sub_start = p;
                            first = false;
                        } else {
                            out.push(Segment::LineTo(p));
                        }
                        cur = p;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                    last_cmd = if rel { b'l' } else { b'L' };
                    continue;
                }
                b'L' | b'l' => {
                    let rel = cmd == b'l';
                    loop {
                        let x = lex.number()?;
                        let y = lex.number()?;
                        cur = if rel { Point::new(cur.x + x, cur.y + y) } else { Point::new(x, y) };
                        out.push(Segment::LineTo(cur));
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                }
                b'H' | b'h' => {
                    let rel = cmd == b'h';
                    loop {
                        let x = lex.number()?;
                        cur = Point::new(if rel { cur.x + x } else { x }, cur.y);
                        out.push(Segment::LineTo(cur));
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                }
                b'V' | b'v' => {
                    let rel = cmd == b'v';
                    loop {
                        let y = lex.number()?;
                        cur = Point::new(cur.x, if rel { cur.y + y } else { y });
                        out.push(Segment::LineTo(cur));
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                }
                b'C' | b'c' => {
                    let rel = cmd == b'c';
                    loop {
                        let x1 = lex.number()?;
                        let y1 = lex.number()?;
                        let x2 = lex.number()?;
                        let y2 = lex.number()?;
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let base = cur;
                        let c1 = if rel { Point::new(base.x + x1, base.y + y1) } else { Point::new(x1, y1) };
                        let c2 = if rel { Point::new(base.x + x2, base.y + y2) } else { Point::new(x2, y2) };
                        let to = if rel { Point::new(base.x + x, base.y + y) } else { Point::new(x, y) };
                        out.push(Segment::CubicTo { c1, c2, to });
                        cur = to;
                        last_cubic_ctrl = Some(c2);
                        last_quad_ctrl = None;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cmd = cmd;
                    continue;
                }
                b'S' | b's' => {
                    let rel = cmd == b's';
                    loop {
                        let x2 = lex.number()?;
                        let y2 = lex.number()?;
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let base = cur;
                        let c1 = match last_cubic_ctrl {
                            Some(prev) => Point::new(2.0 * base.x - prev.x, 2.0 * base.y - prev.y),
                            None => base,
                        };
                        let c2 = if rel { Point::new(base.x + x2, base.y + y2) } else { Point::new(x2, y2) };
                        let to = if rel { Point::new(base.x + x, base.y + y) } else { Point::new(x, y) };
                        out.push(Segment::CubicTo { c1, c2, to });
                        cur = to;
                        last_cubic_ctrl = Some(c2);
                        last_quad_ctrl = None;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cmd = cmd;
                    continue;
                }
                b'Q' | b'q' => {
                    let rel = cmd == b'q';
                    loop {
                        let x1 = lex.number()?;
                        let y1 = lex.number()?;
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let base = cur;
                        let ctrl = if rel { Point::new(base.x + x1, base.y + y1) } else { Point::new(x1, y1) };
                        let to = if rel { Point::new(base.x + x, base.y + y) } else { Point::new(x, y) };
                        out.push(Segment::QuadTo { ctrl, to });
                        cur = to;
                        last_quad_ctrl = Some(ctrl);
                        last_cubic_ctrl = None;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cmd = cmd;
                    continue;
                }
                b'T' | b't' => {
                    let rel = cmd == b't';
                    loop {
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let base = cur;
                        let ctrl = match last_quad_ctrl {
                            Some(prev) => Point::new(2.0 * base.x - prev.x, 2.0 * base.y - prev.y),
                            None => base,
                        };
                        let to = if rel { Point::new(base.x + x, base.y + y) } else { Point::new(x, y) };
                        out.push(Segment::QuadTo { ctrl, to });
                        cur = to;
                        last_quad_ctrl = Some(ctrl);
                        last_cubic_ctrl = None;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cmd = cmd;
                    continue;
                }
                b'A' | b'a' => {
                    let rel = cmd == b'a';
                    loop {
                        let rx = lex.number()?;
                        let ry = lex.number()?;
                        let rot = lex.number()?;
                        let large = lex.flag()?;
                        let sweep = lex.flag()?;
                        let x = lex.number()?;
                        let y = lex.number()?;
                        let base = cur;
                        let to = if rel { Point::new(base.x + x, base.y + y) } else { Point::new(x, y) };
                        let curves = arc_to_cubics(base, rx, ry, rot, large, sweep, to);
                        if curves.is_empty() {
                            if (base.distance(to) > 1e-12) || rx == 0.0 || ry == 0.0 {
                                out.push(Segment::LineTo(to));
                            }
                        } else {
                            for (i, (c1, c2, end)) in curves.iter().enumerate() {
                                let end = if i + 1 == curves.len() { to } else { *end };
                                out.push(Segment::CubicTo { c1: *c1, c2: *c2, to: end });
                            }
                        }
                        cur = to;
                        lex.skip_sep();
                        if !lex.has_number() {
                            break;
                        }
                    }
                    last_cubic_ctrl = None;
                    last_quad_ctrl = None;
                    last_cmd = cmd;
                    continue;
                }
                other => {
                    return Err(PictureError::Path(format!("unsupported path command {:?}", other as char)));
                }
            }
            last_cmd = cmd;
        }
        Ok(out)
    }
}

struct Lexer<'a> {
    s: &'a [u8],
    i: usize,
}

impl<'a> Lexer<'a> {
    fn new(s: &'a str) -> Self {
        Self { s: s.as_bytes(), i: 0 }
    }

    fn pos(&self) -> usize {
        self.i
    }

    fn advance(&mut self) {
        self.i += 1;
    }

    fn peek(&self) -> Option<u8> {
        self.s.get(self.i).copied()
    }

    fn at_end(&self) -> bool {
        self.i >= self.s.len()
    }

    fn skip_ws(&mut self) {
        while self.i < self.s.len() && matches!(self.s[self.i], b' ' | b'\t' | b'\r' | b'\n' | 0x0c) {
            self.i += 1;
        }
    }

    fn skip_sep(&mut self) {
        loop {
            self.skip_ws();
            if self.i < self.s.len() && self.s[self.i] == b',' {
                self.i += 1;
            } else {
                break;
            }
        }
    }

    fn has_number(&self) -> bool {
        match self.peek() {
            Some(c) => c.is_ascii_digit() || c == b'+' || c == b'-' || c == b'.',
            None => false,
        }
    }

    fn number(&mut self) -> Result<f64, PictureError> {
        self.skip_sep();
        let start = self.i;
        if matches!(self.peek(), Some(b'+') | Some(b'-')) {
            self.i += 1;
        }
        let mut digits = 0usize;
        while matches!(self.peek(), Some(c) if c.is_ascii_digit()) {
            self.i += 1;
            digits += 1;
        }
        if self.peek() == Some(b'.') {
            self.i += 1;
            while matches!(self.peek(), Some(c) if c.is_ascii_digit()) {
                self.i += 1;
                digits += 1;
            }
        }
        if digits == 0 {
            return Err(PictureError::Path(format!("expected number at byte {start}")));
        }
        if matches!(self.peek(), Some(b'e') | Some(b'E')) {
            let save = self.i;
            self.i += 1;
            if matches!(self.peek(), Some(b'+') | Some(b'-')) {
                self.i += 1;
            }
            let mut exp_digits = 0usize;
            while matches!(self.peek(), Some(c) if c.is_ascii_digit()) {
                self.i += 1;
                exp_digits += 1;
            }
            if exp_digits == 0 {
                self.i = save;
            }
        }
        let text = std::str::from_utf8(&self.s[start..self.i])
            .map_err(|_| PictureError::Path("path data is not valid UTF-8".into()))?;
        text.parse::<f64>().map_err(|_| PictureError::Path(format!("invalid number {text:?}")))
    }

    fn flag(&mut self) -> Result<bool, PictureError> {
        self.skip_sep();
        match self.peek() {
            Some(b'0') => {
                self.i += 1;
                Ok(false)
            }
            Some(b'1') => {
                self.i += 1;
                Ok(true)
            }
            _ => Err(PictureError::Path(format!("expected arc flag 0 or 1 at byte {}", self.i))),
        }
    }
}

/// Convert an SVG elliptical arc to a list of cubic Bézier segments.
/// Returns an empty vector when the arc degenerates to a line.
pub fn arc_to_cubics(
    p0: Point,
    rx_in: f64,
    ry_in: f64,
    x_rot_deg: f64,
    large_arc: bool,
    sweep: bool,
    p1: Point,
) -> Vec<(Point, Point, Point)> {
    let mut rx = rx_in.abs();
    let mut ry = ry_in.abs();
    if p0.distance(p1) < 1e-12 || rx < 1e-12 || ry < 1e-12 {
        return Vec::new();
    }
    let phi = x_rot_deg.to_radians();
    let (sin_phi, cos_phi) = phi.sin_cos();
    let dx2 = (p0.x - p1.x) * 0.5;
    let dy2 = (p0.y - p1.y) * 0.5;
    let x1p = cos_phi * dx2 + sin_phi * dy2;
    let y1p = -sin_phi * dx2 + cos_phi * dy2;
    let lambda = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry);
    if lambda > 1.0 {
        let s = lambda.sqrt();
        rx *= s;
        ry *= s;
    }
    let rx2 = rx * rx;
    let ry2 = ry * ry;
    let x1p2 = x1p * x1p;
    let y1p2 = y1p * y1p;
    let num = rx2 * ry2 - rx2 * y1p2 - ry2 * x1p2;
    let den = rx2 * y1p2 + ry2 * x1p2;
    let coef = if den <= 0.0 {
        0.0
    } else {
        let s = (num.max(0.0) / den).sqrt();
        if large_arc == sweep {
            -s
        } else {
            s
        }
    };
    let cxp = coef * (rx * y1p / ry);
    let cyp = coef * (-ry * x1p / rx);
    let cx = cos_phi * cxp - sin_phi * cyp + (p0.x + p1.x) * 0.5;
    let cy = sin_phi * cxp + cos_phi * cyp + (p0.y + p1.y) * 0.5;
    let ux = (x1p - cxp) / rx;
    let uy = (y1p - cyp) / ry;
    let vx = (-x1p - cxp) / rx;
    let vy = (-y1p - cyp) / ry;
    let theta1 = uy.atan2(ux);
    let mut dtheta = (ux * vy - uy * vx).atan2(ux * vx + uy * vy);
    let tau = std::f64::consts::TAU;
    if !sweep && dtheta > 0.0 {
        dtheta -= tau;
    } else if sweep && dtheta < 0.0 {
        dtheta += tau;
    }
    let n = ((dtheta.abs() / std::f64::consts::FRAC_PI_2).ceil() as usize).max(1);
    let delta = dtheta / n as f64;
    let k = 4.0 / 3.0 * (delta / 4.0).tan();
    let map = |ux: f64, uy: f64| -> Point {
        let x = rx * ux;
        let y = ry * uy;
        Point::new(cx + cos_phi * x - sin_phi * y, cy + sin_phi * x + cos_phi * y)
    };
    let rotate = |p: Point| -> Point {
        Point::new(cos_phi * p.x - sin_phi * p.y, sin_phi * p.x + cos_phi * p.y)
    };
    let mut out = Vec::with_capacity(n);
    let mut t = theta1;
    for i in 0..n {
        let t2 = t + delta;
        let (s1, c1) = t.sin_cos();
        let (s2, c2) = t2.sin_cos();
        let p_start = map(c1, s1);
        let p_end = map(c2, s2);
        let d_start = rotate(Point::new(-rx * s1, ry * c1));
        let d_end = rotate(Point::new(-rx * s2, ry * c2));
        let c1p = Point::new(p_start.x + k * d_start.x, p_start.y + k * d_start.y);
        let c2p = Point::new(p_end.x - k * d_end.x, p_end.y - k * d_end.y);
        let end = if i + 1 == n { p1 } else { p_end };
        out.push((c1p, c2p, end));
        t = t2;
    }
    out
}
