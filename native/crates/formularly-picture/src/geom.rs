//! Two-dimensional geometry shared by the vector picture writers.

/// A point in a two-dimensional coordinate system (y grows downwards).
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

impl Point {
    pub const fn new(x: f64, y: f64) -> Self {
        Self { x, y }
    }

    pub fn distance(self, other: Point) -> f64 {
        ((self.x - other.x).powi(2) + (self.y - other.y).powi(2)).sqrt()
    }
}

/// An axis-aligned rectangle.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rect {
    pub left: f64,
    pub top: f64,
    pub right: f64,
    pub bottom: f64,
}

impl Rect {
    pub fn from_xywh(x: f64, y: f64, w: f64, h: f64) -> Self {
        Self { left: x, top: y, right: x + w, bottom: y + h }
    }

    pub fn from_points(points: &[Point]) -> Option<Self> {
        let first = *points.first()?;
        let mut r = Rect { left: first.x, top: first.y, right: first.x, bottom: first.y };
        for p in points.iter().skip(1) {
            r.left = r.left.min(p.x);
            r.top = r.top.min(p.y);
            r.right = r.right.max(p.x);
            r.bottom = r.bottom.max(p.y);
        }
        Some(r)
    }

    pub fn include(&mut self, p: Point) {
        self.left = self.left.min(p.x);
        self.top = self.top.min(p.y);
        self.right = self.right.max(p.x);
        self.bottom = self.bottom.max(p.y);
    }

    pub fn union(&self, other: &Rect) -> Rect {
        Rect {
            left: self.left.min(other.left),
            top: self.top.min(other.top),
            right: self.right.max(other.right),
            bottom: self.bottom.max(other.bottom),
        }
    }

    pub fn width(&self) -> f64 {
        self.right - self.left
    }

    pub fn height(&self) -> f64 {
        self.bottom - self.top
    }

    pub fn is_empty(&self) -> bool {
        self.right <= self.left || self.bottom <= self.top
    }

    /// Clamp the rectangle to `bounds`, keeping it ordered.
    pub fn clamp_to(&self, bounds: &Rect) -> Rect {
        let left = self.left.max(bounds.left).min(bounds.right);
        let right = self.right.min(bounds.right).max(bounds.left);
        let top = self.top.max(bounds.top).min(bounds.bottom);
        let bottom = self.bottom.min(bounds.bottom).max(bounds.top);
        Rect {
            left: left.min(right),
            top: top.min(bottom),
            right: left.max(right),
            bottom: top.max(bottom),
        }
    }
}

/// An affine transformation following the SVG matrix convention:
/// `x' = a*x + c*y + e`, `y' = b*x + d*y + f`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Affine {
    pub a: f64,
    pub b: f64,
    pub c: f64,
    pub d: f64,
    pub e: f64,
    pub f: f64,
}

impl Default for Affine {
    fn default() -> Self {
        Self::IDENTITY
    }
}

impl Affine {
    pub const IDENTITY: Affine = Affine { a: 1.0, b: 0.0, c: 0.0, d: 1.0, e: 0.0, f: 0.0 };

    pub fn translate(tx: f64, ty: f64) -> Self {
        Affine { a: 1.0, b: 0.0, c: 0.0, d: 1.0, e: tx, f: ty }
    }

    pub fn scale(sx: f64, sy: f64) -> Self {
        Affine { a: sx, b: 0.0, c: 0.0, d: sy, e: 0.0, f: 0.0 }
    }

    pub fn matrix(a: f64, b: f64, c: f64, d: f64, e: f64, f: f64) -> Self {
        Affine { a, b, c, d, e, f }
    }

    /// Compose two transforms: the result applies `other` first and then `self`.
    pub fn multiply(&self, other: &Affine) -> Affine {
        Affine {
            a: self.a * other.a + self.c * other.b,
            b: self.b * other.a + self.d * other.b,
            c: self.a * other.c + self.c * other.d,
            d: self.b * other.c + self.d * other.d,
            e: self.a * other.e + self.c * other.f + self.e,
            f: self.b * other.e + self.d * other.f + self.f,
        }
    }

    pub fn apply(&self, p: Point) -> Point {
        Point::new(self.a * p.x + self.c * p.y + self.e, self.b * p.x + self.d * p.y + self.f)
    }

    /// Geometric mean scale factor, used for stroke widths and font sizes.
    pub fn scale_factor(&self) -> f64 {
        (self.a * self.d - self.b * self.c).abs().sqrt()
    }

    /// Parse an SVG `transform` attribute (translate, scale, matrix, rotate about a point).
    pub fn parse_svg(input: &str) -> Option<Affine> {
        let mut result = Affine::IDENTITY;
        let bytes = input.as_bytes();
        let mut i = 0usize;
        while i < bytes.len() {
            while i < bytes.len() && (bytes[i].is_ascii_whitespace() || bytes[i] == b',') {
                i += 1;
            }
            let start = i;
            while i < bytes.len() && (bytes[i].is_ascii_alphabetic()) {
                i += 1;
            }
            let name = std::str::from_utf8(&bytes[start..i]).ok()?.trim();
            if name.is_empty() {
                break;
            }
            while i < bytes.len() && bytes[i].is_ascii_whitespace() {
                i += 1;
            }
            if i >= bytes.len() || bytes[i] != b'(' {
                return None;
            }
            i += 1;
            let arg_start = i;
            while i < bytes.len() && bytes[i] != b')' {
                i += 1;
            }
            if i >= bytes.len() {
                return None;
            }
            let args: Vec<f64> = std::str::from_utf8(&bytes[arg_start..i])
                .ok()?
                .split(|c: char| c.is_ascii_whitespace() || c == ',')
                .filter(|s| !s.is_empty())
                .map(|s| s.parse::<f64>().ok())
                .collect::<Option<Vec<f64>>>()?;
            i += 1; // ')'
            let t = match name {
                "translate" => match args.as_slice() {
                    [tx] => Affine::translate(*tx, 0.0),
                    [tx, ty] => Affine::translate(*tx, *ty),
                    _ => return None,
                },
                "scale" => match args.as_slice() {
                    [s] => Affine::scale(*s, *s),
                    [sx, sy] => Affine::scale(*sx, *sy),
                    _ => return None,
                },
                "matrix" => match args.as_slice() {
                    [a, b, c, d, e, f] => Affine::matrix(*a, *b, *c, *d, *e, *f),
                    _ => return None,
                },
                "rotate" => match args.as_slice() {
                    [deg] => {
                        let r = deg.to_radians();
                        Affine::matrix(r.cos(), r.sin(), -r.sin(), r.cos(), 0.0, 0.0)
                    }
                    [deg, cx, cy] => {
                        let r = deg.to_radians();
                        Affine::translate(*cx, *cy)
                            .multiply(&Affine::matrix(r.cos(), r.sin(), -r.sin(), r.cos(), 0.0, 0.0))
                            .multiply(&Affine::translate(-cx, -cy))
                    }
                    _ => return None,
                },
                _ => return None,
            };
            result = result.multiply(&t);
        }
        Some(result)
    }
}

/// Round to the nearest integer with halves away from zero.
pub fn round_half_up(value: f64) -> i64 {
    if value >= 0.0 {
        (value + 0.5).floor() as i64
    } else {
        -((-value + 0.5).floor() as i64)
    }
}

/// Round a measurement to `digits` decimal places, halves away from zero.
pub fn round_metric(value: f64, digits: u32) -> f64 {
    let factor = 10f64.powi(digits as i32);
    let r = round_half_up(value * factor) as f64 / factor;
    if r == 0.0 {
        0.0
    } else {
        r
    }
}

/// Clamp a signed 32-bit value into the signed 16-bit range used by WMF.
pub fn clamp_i16(v: i64) -> i16 {
    v.clamp(i16::MIN as i64, i16::MAX as i64) as i16
}
