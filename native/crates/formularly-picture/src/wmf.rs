//! Placeable Windows Metafile writer and reader.
//!
//! The picture is written as a placeable WMF (22-byte placeable header with a
//! 1/32 pt unit, standard 18-byte header, records and `META_EOF`).  Drawing
//! records use the GDI pen/brush objects and polygon/polyline primitives; the
//! Formularly comment record carries the baseline in 1/16 pt and the JSON
//! payload.  `META_MOVETO`/`META_LINETO` store Y before X, while point arrays
//! use the `PointS` order (X then Y), as required by the metafile format.

use std::collections::BTreeMap;

use crate::comment::{assemble_comment_chunks, encode_comment_chunks, FormularlyComment};
use crate::draw::{LineCap, LineJoin, Op, Picture};
use crate::error::PictureError;
use crate::geom::{clamp_i16, round_half_up, Point};
use crate::path::{Curve, SubPath};

pub const WMF_PLACEABLE_KEY: u32 = 0x9AC6_CDD7;
pub const PLACEABLE_HEADER_LEN: usize = 22;
pub const STANDARD_HEADER_LEN: usize = 18;
/// Exact WMF units per point for the placeable header (32 units per point).
pub const WMF_UNITS_PER_PT: u32 = 32;

// Record functions.
pub const META_EOF: u16 = 0x0000;
pub const META_SETBKMODE: u16 = 0x0102;
pub const META_SETMAPMODE: u16 = 0x0103;
pub const META_SETPOLYFILLMODE: u16 = 0x0106;
pub const META_SELECTOBJECT: u16 = 0x012D;
pub const META_SETTEXTALIGN: u16 = 0x012E;
pub const META_DELETEOBJECT: u16 = 0x01F0;
pub const META_SETBKCOLOR: u16 = 0x0201;
pub const META_SETTEXTCOLOR: u16 = 0x0209;
pub const META_SETWINDOWORG: u16 = 0x020B;
pub const META_SETWINDOWEXT: u16 = 0x020C;
pub const META_LINETO: u16 = 0x0213;
pub const META_MOVETO: u16 = 0x0214;
pub const META_CREATEPENINDIRECT: u16 = 0x02FA;
pub const META_CREATEFONTINDIRECT: u16 = 0x02FB;
pub const META_CREATEBRUSHINDIRECT: u16 = 0x02FC;
pub const META_POLYGON: u16 = 0x0324;
pub const META_POLYLINE: u16 = 0x0325;
pub const META_POLYPOLYGON: u16 = 0x0538;
pub const META_RECTANGLE: u16 = 0x041B;
pub const META_ELLIPSE: u16 = 0x0418;
pub const META_ESCAPE: u16 = 0x0626;
pub const META_EXTTEXTOUT: u16 = 0x0A32;

pub const MFCOMMENT: u16 = 15;
pub const MM_ANISOTROPIC: u16 = 8;
pub const TRANSPARENT: u16 = 1;
pub const TA_BASELINE_LEFT: u16 = 24;
pub const PS_SOLID: u16 = 0;
pub const PS_NULL: u16 = 5;
pub const PS_ENDCAP_SQUARE: u16 = 0x0100;
pub const PS_ENDCAP_FLAT: u16 = 0x0200;
pub const PS_JOIN_BEVEL: u16 = 0x1000;
pub const PS_JOIN_MITER: u16 = 0x2000;
pub const BS_SOLID: u16 = 0;
pub const BS_NULL: u16 = 1;
pub const ALTERNATE_FILL: u16 = 1;
pub const WINDING_FILL: u16 = 2;

/// What to do with a text run that cannot be encoded in Windows-1252.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TextFallback {
    /// Return [`PictureError::UnsupportedText`].
    Error,
    /// Leave the run out of the picture.
    Skip,
    /// Replace each unsupported character with `?`.
    Replace,
}

#[derive(Clone, Debug)]
pub struct WmfOptions {
    pub text_fallback: TextFallback,
}

impl Default for WmfOptions {
    fn default() -> Self {
        Self { text_fallback: TextFallback::Error }
    }
}

/// Parsed placeable header (22 bytes).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PlaceableHeader {
    pub hmf: u16,
    pub left: i16,
    pub top: i16,
    pub right: i16,
    pub bottom: i16,
    pub units_per_inch: u16,
    pub reserved: u32,
    pub checksum: u16,
}

impl PlaceableHeader {
    pub fn units_per_pt(&self) -> u32 {
        if self.units_per_inch == 0 {
            WMF_UNITS_PER_PT
        } else {
            (self.units_per_inch as u32 + 35) / 72
        }
    }

    pub fn checksum_of(bytes: &[u8]) -> u16 {
        let mut x: u16 = 0;
        for i in 0..10 {
            let lo = bytes.get(i * 2).copied().unwrap_or(0) as u16;
            let hi = bytes.get(i * 2 + 1).copied().unwrap_or(0) as u16;
            x ^= lo | (hi << 8);
        }
        x
    }

    pub fn checksum_valid(&self) -> bool {
        // The checksum is the XOR of the first ten 16-bit words of the
        // placeable header with the checksum field itself set to zero.
        let mut words: [u16; 10] = [
            (WMF_PLACEABLE_KEY & 0xFFFF) as u16,
            (WMF_PLACEABLE_KEY >> 16) as u16,
            self.hmf,
            self.left as u16,
            self.top as u16,
            self.right as u16,
            self.bottom as u16,
            self.units_per_inch,
            (self.reserved & 0xFFFF) as u16,
            (self.reserved >> 16) as u16,
        ];
        let mut x: u16 = 0;
        for w in words.iter_mut() {
            x ^= *w;
        }
        x == self.checksum
    }

    pub fn parse(bytes: &[u8]) -> Result<PlaceableHeader, PictureError> {
        if bytes.len() < PLACEABLE_HEADER_LEN {
            return Err(PictureError::BadWmf("placeable header is truncated".into()));
        }
        let key = u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]);
        if key != WMF_PLACEABLE_KEY {
            return Err(PictureError::BadWmf(format!("bad placeable key {key:#010x}")));
        }
        Ok(PlaceableHeader {
            hmf: u16::from_le_bytes([bytes[4], bytes[5]]),
            left: i16::from_le_bytes([bytes[6], bytes[7]]),
            top: i16::from_le_bytes([bytes[8], bytes[9]]),
            right: i16::from_le_bytes([bytes[10], bytes[11]]),
            bottom: i16::from_le_bytes([bytes[12], bytes[13]]),
            units_per_inch: u16::from_le_bytes([bytes[14], bytes[15]]),
            reserved: u32::from_le_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]),
            checksum: u16::from_le_bytes([bytes[20], bytes[21]]),
        })
    }
}

/// Standard WMF header (18 bytes).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WmfHeader {
    pub file_type: u16,
    pub header_size: u16,
    pub version: u16,
    pub size_words: u32,
    pub objects: u16,
    pub max_record_words: u32,
    pub params: u16,
}

/// One WMF record: function code and raw parameter bytes.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WmfRecord {
    pub function: u16,
    pub params: Vec<u8>,
}

impl WmfRecord {
    /// Read a little-endian `u16` parameter at byte offset `at`.
    pub fn u16_at(&self, at: usize) -> Option<u16> {
        let b = self.params.get(at..at + 2)?;
        Some(u16::from_le_bytes([b[0], b[1]]))
    }

    /// Read a little-endian `i16` parameter at byte offset `at`.
    pub fn i16_at(&self, at: usize) -> Option<i16> {
        self.u16_at(at).map(|v| v as i16)
    }

    /// Read a little-endian `u32` parameter at byte offset `at`.
    pub fn u32_at(&self, at: usize) -> Option<u32> {
        let b = self.params.get(at..at + 4)?;
        Some(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }

    /// Points encoded as `PointS` (x, y) pairs after an optional byte offset.
    pub fn points_x_y(&self, at: usize) -> Vec<(i16, i16)> {
        let mut out = Vec::new();
        let mut p = at;
        while p + 4 <= self.params.len() {
            let x = i16::from_le_bytes([self.params[p], self.params[p + 1]]);
            let y = i16::from_le_bytes([self.params[p + 2], self.params[p + 3]]);
            out.push((x, y));
            p += 4;
        }
        out
    }
}

/// A parsed WMF file.
#[derive(Clone, Debug)]
pub struct WmfFile {
    pub placeable: Option<PlaceableHeader>,
    pub header: WmfHeader,
    pub records: Vec<WmfRecord>,
}

impl WmfFile {
    pub fn parse(bytes: &[u8]) -> Result<WmfFile, PictureError> {
        if bytes.len() < 4 {
            return Err(PictureError::BadWmf("file is too short".into()));
        }
        let mut offset = 0usize;
        let placeable = if u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]) == WMF_PLACEABLE_KEY {
            let p = PlaceableHeader::parse(bytes)?;
            offset = PLACEABLE_HEADER_LEN;
            Some(p)
        } else {
            None
        };
        if bytes.len() < offset + STANDARD_HEADER_LEN {
            return Err(PictureError::BadWmf("standard header is truncated".into()));
        }
        let h = &bytes[offset..];
        let header = WmfHeader {
            file_type: u16::from_le_bytes([h[0], h[1]]),
            header_size: u16::from_le_bytes([h[2], h[3]]),
            version: u16::from_le_bytes([h[4], h[5]]),
            size_words: u32::from_le_bytes([h[6], h[7], h[8], h[9]]),
            objects: u16::from_le_bytes([h[10], h[11]]),
            max_record_words: u32::from_le_bytes([h[12], h[13], h[14], h[15]]),
            params: u16::from_le_bytes([h[16], h[17]]),
        };
        if header.header_size < 9 {
            return Err(PictureError::BadWmf(format!("header size {} words is too small", header.header_size)));
        }
        let records_start = offset + header.header_size as usize * 2;
        if records_start > bytes.len() {
            return Err(PictureError::BadWmf("header extends past end of file".into()));
        }
        let declared_end = if header.size_words > 0 {
            offset + header.size_words as usize * 2
        } else {
            bytes.len()
        };
        let end = declared_end.min(bytes.len());
        if declared_end > bytes.len() {
            return Err(PictureError::BadWmf(format!(
                "header declares {} bytes but file has {}",
                declared_end,
                bytes.len()
            )));
        }
        let mut records = Vec::new();
        let mut pos = records_start;
        let mut saw_eof = false;
        while pos + 6 <= end {
            let size_words = u32::from_le_bytes([bytes[pos], bytes[pos + 1], bytes[pos + 2], bytes[pos + 3]]);
            if size_words < 3 {
                return Err(PictureError::BadWmf(format!("record at {pos} has invalid size {size_words} words")));
            }
            let size_bytes = size_words as usize * 2;
            if pos + size_bytes > end {
                return Err(PictureError::BadWmf(format!(
                    "record at {pos} extends past the declared metafile size"
                )));
            }
            let function = u16::from_le_bytes([bytes[pos + 4], bytes[pos + 5]]);
            records.push(WmfRecord {
                function,
                params: bytes[pos + 6..pos + size_bytes].to_vec(),
            });
            pos += size_bytes;
            if function == META_EOF {
                saw_eof = true;
                break;
            }
        }
        if !saw_eof {
            return Err(PictureError::BadWmf("missing META_EOF record".into()));
        }
        if pos != end {
            return Err(PictureError::BadWmf(format!(
                "{} trailing bytes after META_EOF",
                end - pos
            )));
        }
        Ok(WmfFile { placeable, header, records })
    }

    pub fn functions(&self) -> Vec<u16> {
        self.records.iter().map(|r| r.function).collect()
    }

    pub fn records_of(&self, function: u16) -> Vec<&WmfRecord> {
        self.records.iter().filter(|r| r.function == function).collect()
    }

    /// Raw `MFCOMMENT` escape payloads in record order.
    pub fn comment_payloads(&self) -> Vec<&[u8]> {
        let mut out = Vec::new();
        for rec in &self.records {
            if rec.function != META_ESCAPE {
                continue;
            }
            let Some(escape) = rec.u16_at(0) else { continue };
            let Some(len) = rec.u16_at(2) else { continue };
            if escape == MFCOMMENT && rec.params.len() >= 4 + len as usize {
                out.push(&rec.params[4..4 + len as usize]);
            }
        }
        out
    }

    /// Reassembled Formularly metadata comment, when present.
    pub fn formularly_comment(&self) -> Result<Option<FormularlyComment>, PictureError> {
        assemble_comment_chunks(self.comment_payloads())
    }
}

struct Builder {
    u: u32,
    records: Vec<(u16, Vec<u16>)>,
    objects: u16,
    pens: BTreeMap<(u16, i16, u32), u16>,
    brushes: BTreeMap<(u16, u32), u16>,
    fonts: BTreeMap<(i16, u8, i16, String), u16>,
    sel_pen: Option<u16>,
    sel_brush: Option<u16>,
    sel_font: Option<u16>,
    text_color: Option<u32>,
    fill_mode: Option<u16>,
}

fn bytes_to_words(bytes: &[u8]) -> Vec<u16> {
    let mut out = Vec::with_capacity((bytes.len() + 1) / 2);
    for chunk in bytes.chunks(2) {
        out.push(u16::from_le_bytes([chunk[0], *chunk.get(1).unwrap_or(&0)]));
    }
    out
}

fn push_i16(out: &mut Vec<u16>, v: i16) {
    out.push(v as u16);
}

impl Builder {
    fn new(u: u32) -> Self {
        Self {
            u,
            records: Vec::new(),
            objects: 0,
            pens: BTreeMap::new(),
            brushes: BTreeMap::new(),
            fonts: BTreeMap::new(),
            sel_pen: None,
            sel_brush: None,
            sel_font: None,
            text_color: None,
            fill_mode: None,
        }
    }

    fn push(&mut self, function: u16, params: Vec<u16>) {
        self.records.push((function, params));
    }

    fn push_bytes(&mut self, function: u16, bytes: &[u8]) {
        self.push(function, bytes_to_words(bytes));
    }

    fn to_units(&self, pt: f64) -> i16 {
        clamp_i16(round_half_up(pt * self.u as f64))
    }

    /// Index of the next object in the metafile's object table. Windows puts
    /// each created object into the lowest free slot, counting from 0, and
    /// this writer never deletes objects, so the n-th object has index n - 1.
    fn alloc(&mut self) -> u16 {
        let index = self.objects;
        self.objects = self.objects.saturating_add(1);
        index
    }

    fn ensure_pen(&mut self, style: u16, width_units: i16, colorref: u32) -> u16 {
        let key = (style, width_units, colorref);
        if let Some(idx) = self.pens.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let params = vec![
            style,
            width_units as u16,
            0,
            (colorref & 0xFFFF) as u16,
            ((colorref >> 16) & 0xFFFF) as u16,
        ];
        self.push(META_CREATEPENINDIRECT, params);
        self.pens.insert(key, idx);
        idx
    }

    fn ensure_brush(&mut self, style: u16, colorref: u32) -> u16 {
        let key = (style, colorref);
        if let Some(idx) = self.brushes.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let params = vec![
            style,
            (colorref & 0xFFFF) as u16,
            ((colorref >> 16) & 0xFFFF) as u16,
            0,
        ];
        self.push(META_CREATEBRUSHINDIRECT, params);
        self.brushes.insert(key, idx);
        idx
    }

    fn select_pen(&mut self, idx: u16) {
        if self.sel_pen != Some(idx) {
            self.push(META_SELECTOBJECT, vec![idx]);
            self.sel_pen = Some(idx);
        }
    }

    fn select_brush(&mut self, idx: u16) {
        if self.sel_brush != Some(idx) {
            self.push(META_SELECTOBJECT, vec![idx]);
            self.sel_brush = Some(idx);
        }
    }

    fn select_font(&mut self, idx: u16) {
        if self.sel_font != Some(idx) {
            self.push(META_SELECTOBJECT, vec![idx]);
            self.sel_font = Some(idx);
        }
    }

    fn ensure_font(&mut self, height: i16, italic: bool, weight: i16, face: &str) -> u16 {
        let key = (height, if italic { 1 } else { 0 }, weight, face.to_string());
        if let Some(idx) = self.fonts.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let mut params: Vec<u16> = Vec::with_capacity(25);
        push_i16(&mut params, height);
        push_i16(&mut params, 0);
        push_i16(&mut params, 0);
        push_i16(&mut params, 0);
        push_i16(&mut params, weight);
        // 8 single-byte fields packed into 4 words.
        let italic_b = if italic { 1u8 } else { 0 };
        params.push(italic_b as u16); // italic, underline
        params.push(0); // strikeout, charset
        params.push(0); // out precision, clip precision
        params.push(2); // quality=2 (proof), pitch and family=0
        let mut name = [0u8; 32];
        let face_bytes = face.as_bytes();
        let n = face_bytes.len().min(31);
        name[..n].copy_from_slice(&face_bytes[..n]);
        params.extend(bytes_to_words(&name));
        self.push(META_CREATEFONTINDIRECT, params);
        self.fonts.insert(key, idx);
        idx
    }

    fn set_fill_mode(&mut self, mode: u16) {
        if self.fill_mode != Some(mode) {
            self.push(META_SETPOLYFILLMODE, vec![mode]);
            self.fill_mode = Some(mode);
        }
    }

    fn to_points(&self, pts: &[Point]) -> Vec<(i16, i16)> {
        let mut out = Vec::with_capacity(pts.len());
        for p in pts {
            let x = self.to_units(p.x);
            let y = self.to_units(p.y);
            if out.last() != Some(&(x, y)) {
                out.push((x, y));
            }
        }
        out
    }

    fn emit_polyline(&mut self, pts: &[(i16, i16)]) {
        if pts.len() < 2 {
            return;
        }
        // Keep each record comfortably below the 16-bit point count limit.
        let mut start = 0usize;
        while start + 1 < pts.len() {
            let end = (start + 1024).min(pts.len());
            let slice = &pts[start..end];
            let mut params = Vec::with_capacity(1 + slice.len() * 2);
            params.push(slice.len() as u16);
            for (x, y) in slice {
                params.push(*x as u16);
                params.push(*y as u16);
            }
            self.push(META_POLYLINE, params);
            if end >= pts.len() {
                break;
            }
            start = end - 1;
        }
    }

    fn emit_polygon(&mut self, pts: &[(i16, i16)]) {
        if pts.len() < 3 {
            return;
        }
        let mut params = Vec::with_capacity(1 + pts.len() * 2);
        params.push(pts.len() as u16);
        for (x, y) in pts {
            params.push(*x as u16);
            params.push(*y as u16);
        }
        self.push(META_POLYGON, params);
    }

    fn emit_polygons(&mut self, polys: &[Vec<(i16, i16)>]) {
        let polys: Vec<&Vec<(i16, i16)>> = polys.iter().filter(|p| p.len() >= 3).collect();
        if polys.is_empty() {
            return;
        }
        if polys.len() == 1 {
            self.emit_polygon(polys[0]);
            return;
        }
        let mut params: Vec<u16> = Vec::new();
        params.push(polys.len() as u16);
        for p in &polys {
            params.push(p.len() as u16);
        }
        for p in &polys {
            for (x, y) in p.iter() {
                params.push(*x as u16);
                params.push(*y as u16);
            }
        }
        self.push(META_POLYPOLYGON, params);
    }

    fn fill_polys(&mut self, color: crate::color::Color, polys: &[Vec<Point>], even_odd: bool) {
        let converted: Vec<Vec<(i16, i16)>> = polys
            .iter()
            .map(|poly| {
                let mut pts = self.to_points(poly);
                if pts.len() > 1 && pts.first() == pts.last() {
                    pts.pop();
                }
                pts
            })
            .filter(|p| p.len() >= 3)
            .collect();
        if converted.is_empty() {
            return;
        }
        self.set_fill_mode(if even_odd { ALTERNATE_FILL } else { WINDING_FILL });
        let null_pen = self.ensure_pen(PS_NULL, 0, 0);
        self.select_pen(null_pen);
        let brush = self.ensure_brush(BS_SOLID, color.colorref());
        self.select_brush(brush);
        self.emit_polygons(&converted);
    }

    fn stroke_subpaths(
        &mut self,
        color: crate::color::Color,
        width_pt: f64,
        subpaths: &[SubPath],
        dash: Option<&[f64]>,
        tolerance_pt: f64,
        cap: LineCap,
        join: LineJoin,
    ) {
        if width_pt <= 0.0 {
            return;
        }
        let width_units = self.to_units(width_pt).max(1);
        let cap_bits = match cap {
            LineCap::Butt => PS_ENDCAP_FLAT,
            LineCap::Round => 0,
            LineCap::Square => PS_ENDCAP_SQUARE,
        };
        let join_bits = match join {
            LineJoin::Miter => PS_JOIN_MITER,
            LineJoin::Round => 0,
            LineJoin::Bevel => PS_JOIN_BEVEL,
        };
        let pen = self.ensure_pen(PS_SOLID | cap_bits | join_bits, width_units, color.colorref());
        self.select_pen(pen);
        let null_brush = self.ensure_brush(BS_NULL, 0);
        self.select_brush(null_brush);
        for sp in subpaths {
            let pts = sp.flatten(tolerance_pt);
            if pts.len() < 2 {
                continue;
            }
            match dash {
                Some(pattern) => {
                    let runs = crate::dash::dash_polyline(&pts, pattern);
                    for run in runs {
                        let converted = self.to_points(&run);
                        self.emit_polyline(&converted);
                    }
                }
                None => {
                    let converted = self.to_points(&pts);
                    self.emit_polyline(&converted);
                }
            }
        }
    }

    fn rect_subpaths(x: f64, y: f64, w: f64, h: f64) -> Vec<SubPath> {
        let p0 = Point::new(x.min(x + w), y.min(y + h));
        let p1 = Point::new(x.max(x + w), y.max(y + h));
        vec![SubPath {
            start: p0,
            curves: vec![
                Curve::Line(Point::new(p1.x, p0.y)),
                Curve::Line(Point::new(p1.x, p1.y)),
                Curve::Line(Point::new(p0.x, p1.y)),
                Curve::Line(p0),
            ],
            closed: true,
        }]
    }

    fn circle_polygon(cx: f64, cy: f64, r: f64, tolerance_pt: f64) -> Vec<Point> {
        crate::dash::circle_points(cx, cy, r, tolerance_pt)
    }

    fn draw_text(
        &mut self,
        x: f64,
        y: f64,
        text: &str,
        size: f64,
        color: crate::color::Color,
        italic: bool,
        bold: bool,
        mono: bool,
        sx: f64,
        sy: f64,
        dx: Option<&[f64]>,
        face: &str,
        fallback: TextFallback,
    ) -> Result<(), PictureError> {
        if text.is_empty() || size <= 0.0 {
            return Ok(());
        }
        let encoded = match encode_cp1252(text) {
            Some(bytes) => bytes,
            None => match fallback {
                TextFallback::Error => {
                    return Err(PictureError::UnsupportedText(format!(
                        "text {text:?} has characters outside Windows-1252; outline it or use EMF"
                    )))
                }
                TextFallback::Skip => return Ok(()),
                TextFallback::Replace => encode_cp1252_lossy(text),
            },
        };
        if encoded.is_empty() {
            return Ok(());
        }
        let colorref = color.colorref();
        if self.text_color != Some(colorref) {
            self.push(
                META_SETTEXTCOLOR,
                vec![(colorref & 0xFFFF) as u16, ((colorref >> 16) & 0xFFFF) as u16],
            );
            self.text_color = Some(colorref);
        }
        let height_units = round_half_up(size * sy * self.u as f64).abs().clamp(1, 32000) as i16;
        let height = -height_units;
        let weight: i16 = if bold { 700 } else { 400 };
        let face_name = if mono { "DejaVu Sans Mono" } else { face };
        let font = self.ensure_font(height, italic, weight, face_name);
        self.select_font(font);
        let x_units = self.to_units(x);
        let y_units = self.to_units(y);
        let mut bytes: Vec<u8> = Vec::new();
        bytes.extend_from_slice(&y_units.to_le_bytes());
        bytes.extend_from_slice(&x_units.to_le_bytes());
        let cch = encoded.len().min(i16::MAX as usize);
        bytes.extend_from_slice(&(cch as i16).to_le_bytes());
        bytes.extend_from_slice(&0u16.to_le_bytes()); // options: no clipping/opaque box
        bytes.extend_from_slice(&encoded[..cch]);
        if cch % 2 == 1 {
            bytes.push(0);
        }
        if let Some(advances) = dx {
            if advances.len() == text.chars().count() && advances.len() == cch {
                for adv in advances {
                    let v = self.to_units(*adv * sx);
                    bytes.extend_from_slice(&v.to_le_bytes());
                }
            }
        }
        self.push_bytes(META_EXTTEXTOUT, &bytes);
        Ok(())
    }
}

fn cp1252_byte(ch: char) -> Option<u8> {
    let cp = ch as u32;
    if cp < 0x80 {
        return Some(cp as u8);
    }
    if (0xA0..=0xFF).contains(&cp) {
        return Some(cp as u8);
    }
    // Windows-1252 characters in the 0x80..0x9F range.
    const SPECIAL: [(u32, u8); 27] = [
        (0x20AC, 0x80),
        (0x201A, 0x82),
        (0x0192, 0x83),
        (0x201E, 0x84),
        (0x2026, 0x85),
        (0x2020, 0x86),
        (0x2021, 0x87),
        (0x02C6, 0x88),
        (0x2030, 0x89),
        (0x0160, 0x8A),
        (0x2039, 0x8B),
        (0x0152, 0x8C),
        (0x017D, 0x8E),
        (0x2018, 0x91),
        (0x2019, 0x92),
        (0x201C, 0x93),
        (0x201D, 0x94),
        (0x2022, 0x95),
        (0x2013, 0x96),
        (0x2014, 0x97),
        (0x02DC, 0x98),
        (0x2122, 0x99),
        (0x0161, 0x9A),
        (0x203A, 0x9B),
        (0x0153, 0x9C),
        (0x017E, 0x9E),
        (0x0178, 0x9F),
    ];
    SPECIAL.iter().find(|(u, _)| *u == cp).map(|(_, b)| *b)
}

fn encode_cp1252(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len());
    for ch in text.chars() {
        out.push(cp1252_byte(ch)?);
    }
    Some(out)
}

fn encode_cp1252_lossy(text: &str) -> Vec<u8> {
    text.chars().map(|ch| cp1252_byte(ch).unwrap_or(b'?')).collect()
}

/// Choose the largest power-of-two WMF unit count per point that keeps the
/// picture inside the signed 16-bit coordinate range.
fn choose_units(picture: &Picture) -> Result<u32, PictureError> {
    for u in [32u32, 16, 8, 4, 2, 1] {
        let w = round_half_up(picture.width_pt * u as f64);
        let h = round_half_up(picture.height_pt * u as f64);
        if w >= 1 && h >= 1 && w <= 32760 && h <= 32760 {
            return Ok(u);
        }
    }
    Err(PictureError::TooLarge(format!(
        "picture {}×{} pt exceeds the WMF 16-bit coordinate range",
        picture.width_pt, picture.height_pt
    )))
}

/// Write a placeable WMF with the default options (strict text encoding).
pub fn write_wmf(picture: &Picture) -> Result<Vec<u8>, PictureError> {
    write_wmf_with(picture, &WmfOptions::default())
}

/// Write a placeable WMF carrying the Formularly comment record.
pub fn write_wmf_with(picture: &Picture, opts: &WmfOptions) -> Result<Vec<u8>, PictureError> {
    picture.validate()?;
    let u = choose_units(picture)?;
    let width_u = round_half_up(picture.width_pt * u as f64) as i32;
    let height_u = round_half_up(picture.height_pt * u as f64) as i32;
    let mut b = Builder::new(u);

    // Device setup mirrors the layout Word and PowerPoint expect from metafiles.
    b.push(META_SETMAPMODE, vec![MM_ANISOTROPIC]);
    b.push(META_SETBKMODE, vec![TRANSPARENT]);
    b.push(META_SETBKCOLOR, vec![0xFFFF, 0x00FF]);
    b.push(META_SETTEXTALIGN, vec![TA_BASELINE_LEFT]);
    b.push(META_SETWINDOWORG, vec![0, 0]);
    b.push(META_SETWINDOWEXT, vec![height_u as i16 as u16, width_u as i16 as u16]);
    b.push(META_SETPOLYFILLMODE, vec![WINDING_FILL]);
    b.fill_mode = Some(WINDING_FILL);

    // Formularly metadata comment (baseline in 1/16 pt + JSON payload).  The
    // payload is chunked by encode_comment_chunks and the baseline is always
    // recorded even when the payload is empty.
    for chunk in encode_comment_chunks(picture.baseline_16ths(), &picture.payload) {
        let len = chunk.len();
        if len > u16::MAX as usize {
            return Err(PictureError::TooLarge("comment chunk exceeds 65535 bytes".into()));
        }
        let mut params = Vec::new();
        params.extend_from_slice(&MFCOMMENT.to_le_bytes());
        params.extend_from_slice(&(len as u16).to_le_bytes());
        params.extend_from_slice(&chunk);
        b.push_bytes(META_ESCAPE, &params);
    }

    let tolerance_pt = 0.5 / u as f64;
    for op in &picture.ops {
        match op {
            Op::Path { path, fill, stroke, width, linecap, linejoin, dash, even_odd, .. } => {
                let subpaths = path.to_subpaths();
                if let Some(color) = fill {
                    let polys: Vec<Vec<Point>> = subpaths
                        .iter()
                        .map(|sp| sp.flatten(tolerance_pt))
                        .filter(|p| p.len() >= 3)
                        .collect();
                    b.fill_polys(*color, &polys, *even_odd);
                }
                if let Some(color) = stroke {
                    b.stroke_subpaths(*color, *width, &subpaths, dash.as_deref(), tolerance_pt, *linecap, *linejoin);
                }
            }
            Op::Rect { x, y, w, h, fill, stroke, width, dash } => {
                let subpaths = Builder::rect_subpaths(*x, *y, *w, *h);
                if let Some(color) = fill {
                    let polys = vec![subpaths[0].flatten(tolerance_pt)];
                    b.fill_polys(*color, &polys, false);
                }
                if let Some(color) = stroke {
                    b.stroke_subpaths(*color, *width, &subpaths, dash.as_deref(), tolerance_pt, LineCap::Butt, LineJoin::Miter);
                }
            }
            Op::Circle { cx, cy, r, fill, stroke, width } => {
                let pts = Builder::circle_polygon(*cx, *cy, *r, tolerance_pt);
                if let Some(color) = fill {
                    b.fill_polys(*color, &[pts.clone()], false);
                }
                if let Some(color) = stroke {
                    let mut closed = pts.clone();
                    if let Some(first) = closed.first().copied() {
                        closed.push(first);
                    }
                    let converted = b.to_points(&closed);
                    let width_units = b.to_units(*width).max(1);
                    let pen = b.ensure_pen(PS_SOLID, width_units, color.colorref());
                    b.select_pen(pen);
                    let null_brush = b.ensure_brush(BS_NULL, 0);
                    b.select_brush(null_brush);
                    b.emit_polyline(&converted);
                }
            }
            Op::Text { x, y, text, size, color, italic, bold, mono, sx, sy, dx } => {
                b.draw_text(
                    *x,
                    *y,
                    text,
                    *size,
                    *color,
                    *italic,
                    *bold,
                    *mono,
                    *sx,
                    *sy,
                    dx.as_deref(),
                    &picture.font,
                    opts.text_fallback,
                )?;
            }
        }
    }
    b.push(META_EOF, Vec::new());

    // Serialise records to words and compute the header counters.
    let mut body_words: Vec<u16> = Vec::new();
    let mut max_record: u32 = 0;
    for (function, params) in &b.records {
        let size_words = 3u32 + params.len() as u32;
        max_record = max_record.max(size_words);
        body_words.push((size_words & 0xFFFF) as u16);
        body_words.push(((size_words >> 16) & 0xFFFF) as u16);
        body_words.push(*function);
        body_words.extend_from_slice(params);
    }
    let total_words = 9u32 + body_words.len() as u32;

    let mut out: Vec<u8> = Vec::with_capacity(PLACEABLE_HEADER_LEN + total_words as usize * 2);
    // Placeable header.
    let mut placeable: Vec<u8> = Vec::with_capacity(PLACEABLE_HEADER_LEN);
    placeable.extend_from_slice(&WMF_PLACEABLE_KEY.to_le_bytes());
    placeable.extend_from_slice(&0u16.to_le_bytes()); // hmf
    placeable.extend_from_slice(&0i16.to_le_bytes()); // left
    placeable.extend_from_slice(&0i16.to_le_bytes()); // top
    placeable.extend_from_slice(&(width_u as i16).to_le_bytes());
    placeable.extend_from_slice(&(height_u as i16).to_le_bytes());
    placeable.extend_from_slice(&((72 * u) as u16).to_le_bytes());
    placeable.extend_from_slice(&0u32.to_le_bytes());
    let checksum = PlaceableHeader::checksum_of(&placeable);
    placeable.extend_from_slice(&checksum.to_le_bytes());
    out.extend_from_slice(&placeable);

    // Standard header (18 bytes).
    out.extend_from_slice(&1u16.to_le_bytes()); // mtType: memory
    out.extend_from_slice(&9u16.to_le_bytes()); // mtHeaderSize
    out.extend_from_slice(&0x0300u16.to_le_bytes()); // mtVersion
    out.extend_from_slice(&total_words.to_le_bytes());
    out.extend_from_slice(&b.objects.to_le_bytes());
    out.extend_from_slice(&max_record.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes()); // mtNoParameters

    for w in &body_words {
        out.extend_from_slice(&w.to_le_bytes());
    }
    Ok(out)
}

/// Convert a `META_EXTTEXTOUT` record's raw parameters to its string, using
/// Windows-1252 decoding.
pub fn exttextout_string(params: &[u8]) -> Option<String> {
    if params.len() < 8 {
        return None;
    }
    let cch = i16::from_le_bytes([params[4], params[5]]);
    if cch < 0 {
        return None;
    }
    let cch = cch as usize;
    if params.len() < 8 + cch {
        return None;
    }
    let mut s = String::new();
    for &byte in &params[8..8 + cch] {
        s.push(cp1252_char(byte));
    }
    Some(s)
}

fn cp1252_char(byte: u8) -> char {
    if byte < 0x80 || byte >= 0xA0 {
        return byte as char;
    }
    const SPECIAL: [(u8, char); 27] = [
        (0x80, '\u{20AC}'),
        (0x82, '\u{201A}'),
        (0x83, '\u{0192}'),
        (0x84, '\u{201E}'),
        (0x85, '\u{2026}'),
        (0x86, '\u{2020}'),
        (0x87, '\u{2021}'),
        (0x88, '\u{02C6}'),
        (0x89, '\u{2030}'),
        (0x8A, '\u{0160}'),
        (0x8B, '\u{2039}'),
        (0x8C, '\u{0152}'),
        (0x8E, '\u{017D}'),
        (0x91, '\u{2018}'),
        (0x92, '\u{2019}'),
        (0x93, '\u{201C}'),
        (0x94, '\u{201D}'),
        (0x95, '\u{2022}'),
        (0x96, '\u{2013}'),
        (0x97, '\u{2014}'),
        (0x98, '\u{02DC}'),
        (0x99, '\u{2122}'),
        (0x9A, '\u{0161}'),
        (0x9B, '\u{203A}'),
        (0x9C, '\u{0153}'),
        (0x9E, '\u{017E}'),
        (0x9F, '\u{0178}'),
    ];
    SPECIAL.iter().find(|(b, _)| *b == byte).map(|(_, c)| *c).unwrap_or('\u{FFFD}')
}
