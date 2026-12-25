//! Enhanced Metafile (EMF) writer and reader.
//!
//! The picture is written in logical units of 1/32 pt with an anisotropic
//! window/viewport mapping that is one-to-one, so record coordinates are the
//! same integers as the picture units.  Curves stay true cubic Bézier records
//! (`EMR_POLYBEZIERTO`), fills use polygons, and text uses
//! `EMR_EXTTEXTOUTW` with UTF-16 code units and a `LOGFONTW` face.  The
//! Formularly metadata comment (baseline in 1/16 pt + JSON payload) is an
//! `EMR_GDICOMMENT` record using the same chunk layout as WMF.

use std::collections::BTreeMap;

use crate::color::Color;
use crate::comment::{assemble_comment_chunks, encode_comment_record, FormularlyComment};
use crate::draw::{LineCap, LineJoin, Op, Picture};
use crate::error::PictureError;
use crate::geom::{round_half_up, Point};
use crate::path::{Curve, SubPath};

pub const EMF_SIGNATURE: u32 = 0x464D_4520; // " EMF"
pub const EMF_VERSION: u32 = 0x0001_0000;
pub const EMF_HEADER_SIZE: usize = 108;
pub const EMF_UNITS_PER_PT: i64 = 32;

// Record types.
pub const EMR_HEADER: u32 = 1;
pub const EMR_POLYGON: u32 = 3;
pub const EMR_POLYLINE: u32 = 4;
pub const EMR_POLYBEZIERTO: u32 = 5;
pub const EMR_POLYPOLYGON: u32 = 8;
pub const EMR_SETWINDOWEXTEX: u32 = 9;
pub const EMR_SETWINDOWORGEX: u32 = 10;
pub const EMR_SETVIEWPORTEXTEX: u32 = 11;
pub const EMR_SETVIEWPORTORGEX: u32 = 12;
pub const EMR_EOF: u32 = 14;
pub const EMR_SETMAPMODE: u32 = 17;
pub const EMR_SETBKMODE: u32 = 18;
pub const EMR_SETPOLYFILLMODE: u32 = 19;
pub const EMR_SETTEXTALIGN: u32 = 22;
pub const EMR_SETTEXTCOLOR: u32 = 24;
pub const EMR_SETBKCOLOR: u32 = 25;
pub const EMR_MOVETOEX: u32 = 27;
pub const EMR_LINETO: u32 = 54;
pub const EMR_SELECTOBJECT: u32 = 37;
pub const EMR_CREATEPEN: u32 = 38;
pub const EMR_CREATEBRUSHINDIRECT: u32 = 39;
pub const EMR_DELETEOBJECT: u32 = 40;
pub const EMR_GDICOMMENT: u32 = 70;
pub const EMR_CREATEFONTINDIRECTW: u32 = 81;
pub const EMR_EXTCREATEFONTINDIRECTW: u32 = 82;
pub const EMR_EXTTEXTOUTW: u32 = 84;
pub const EMR_EXTCREATEPEN: u32 = 91;
pub const EMR_CREATEMONOBRUSH: u32 = 93;
pub const EMR_CREATEDIBPATTERNBRUSHPT: u32 = 94;

pub const MM_ANISOTROPIC: u32 = 8;
pub const GM_COMPATIBLE: u32 = 1;
pub const TRANSPARENT: u32 = 1;
pub const TA_BASELINE_LEFT: u32 = 24;
pub const PS_SOLID: u32 = 0;
pub const PS_NULL: u32 = 5;
pub const PS_GEOMETRIC: u32 = 0x0001_0000;
pub const PS_ENDCAP_SQUARE: u32 = 0x0000_0100;
pub const PS_ENDCAP_FLAT: u32 = 0x0000_0200;
pub const PS_JOIN_BEVEL: u32 = 0x0000_1000;
pub const PS_JOIN_MITER: u32 = 0x0000_2000;
pub const BS_SOLID: u32 = 0;
pub const BS_NULL: u32 = 1;
pub const ALTERNATE_FILL: u32 = 1;
pub const WINDING_FILL: u32 = 2;

fn put_u16(out: &mut Vec<u8>, v: u16) {
    out.extend_from_slice(&v.to_le_bytes());
}

fn put_u32(out: &mut Vec<u8>, v: u32) {
    out.extend_from_slice(&v.to_le_bytes());
}

fn put_i32(out: &mut Vec<u8>, v: i32) {
    out.extend_from_slice(&v.to_le_bytes());
}

fn put_f32(out: &mut Vec<u8>, v: f32) {
    out.extend_from_slice(&v.to_le_bytes());
}

fn put_rect(out: &mut Vec<u8>, r: [i32; 4]) {
    for v in r {
        put_i32(out, v);
    }
}

/// Build one EMF record from a body whose length is a multiple of four.
fn record(kind: u32, body: &[u8]) -> Vec<u8> {
    debug_assert_eq!(body.len() % 4, 0);
    let mut out = Vec::with_capacity(8 + body.len());
    put_u32(&mut out, kind);
    put_u32(&mut out, (8 + body.len()) as u32);
    out.extend_from_slice(body);
    out
}

fn pad4(out: &mut Vec<u8>) {
    while out.len() % 4 != 0 {
        out.push(0);
    }
}

/// Parsed EMF header (108 bytes).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EmfHeader {
    pub record_type: u32,
    pub size: u32,
    pub bounds: [i32; 4],
    pub frame: [i32; 4],
    pub signature: u32,
    pub version: u32,
    pub bytes: u32,
    pub records: u32,
    pub handles: u16,
    pub reserved: u16,
    pub description: u32,
    pub description_offset: u32,
    pub pal_entries: u32,
    pub device: [i32; 2],
    pub millimeters: [i32; 2],
    pub pixel_format: u32,
    pub pixel_format_offset: u32,
    pub open_gl: u32,
    pub micrometers: [i32; 2],
}

impl EmfHeader {
    fn read_i32(b: &[u8], at: usize) -> i32 {
        i32::from_le_bytes([b[at], b[at + 1], b[at + 2], b[at + 3]])
    }

    fn read_u32(b: &[u8], at: usize) -> u32 {
        u32::from_le_bytes([b[at], b[at + 1], b[at + 2], b[at + 3]])
    }

    pub fn parse(bytes: &[u8]) -> Result<EmfHeader, PictureError> {
        if bytes.len() < EMF_HEADER_SIZE {
            return Err(PictureError::BadEmf("header is truncated".into()));
        }
        let header = EmfHeader {
            record_type: Self::read_u32(bytes, 0),
            size: Self::read_u32(bytes, 4),
            bounds: [Self::read_i32(bytes, 8), Self::read_i32(bytes, 12), Self::read_i32(bytes, 16), Self::read_i32(bytes, 20)],
            frame: [Self::read_i32(bytes, 24), Self::read_i32(bytes, 28), Self::read_i32(bytes, 32), Self::read_i32(bytes, 36)],
            signature: Self::read_u32(bytes, 40),
            version: Self::read_u32(bytes, 44),
            bytes: Self::read_u32(bytes, 48),
            records: Self::read_u32(bytes, 52),
            handles: u16::from_le_bytes([bytes[56], bytes[57]]),
            reserved: u16::from_le_bytes([bytes[58], bytes[59]]),
            description: Self::read_u32(bytes, 60),
            description_offset: Self::read_u32(bytes, 64),
            pal_entries: Self::read_u32(bytes, 68),
            device: [Self::read_i32(bytes, 72), Self::read_i32(bytes, 76)],
            millimeters: [Self::read_i32(bytes, 80), Self::read_i32(bytes, 84)],
            pixel_format: Self::read_u32(bytes, 88),
            pixel_format_offset: Self::read_u32(bytes, 92),
            open_gl: Self::read_u32(bytes, 96),
            micrometers: [Self::read_i32(bytes, 100), Self::read_i32(bytes, 104)],
        };
        if header.record_type != EMR_HEADER {
            return Err(PictureError::BadEmf(format!("first record type is {}", header.record_type)));
        }
        if header.size as usize != EMF_HEADER_SIZE {
            return Err(PictureError::BadEmf(format!("header size {} is not {EMF_HEADER_SIZE}", header.size)));
        }
        if header.signature != EMF_SIGNATURE {
            return Err(PictureError::BadEmf(format!("bad EMF signature {:#010x}", header.signature)));
        }
        if header.version != EMF_VERSION {
            return Err(PictureError::BadEmf(format!("unexpected EMF version {:#010x}", header.version)));
        }
        Ok(header)
    }
}

/// One EMF record: type, total size and the bytes following the 8-byte header.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EmfRecord {
    pub kind: u32,
    pub size: u32,
    pub data: Vec<u8>,
}

impl EmfRecord {
    pub fn u16_at(&self, at: usize) -> Option<u16> {
        let b = self.data.get(at..at + 2)?;
        Some(u16::from_le_bytes([b[0], b[1]]))
    }

    pub fn u32_at(&self, at: usize) -> Option<u32> {
        let b = self.data.get(at..at + 4)?;
        Some(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }

    pub fn i32_at(&self, at: usize) -> Option<i32> {
        self.u32_at(at).map(|v| v as i32)
    }
}

/// A parsed EMF file.
#[derive(Clone, Debug)]
pub struct EmfFile {
    pub header: EmfHeader,
    pub records: Vec<EmfRecord>,
}

impl EmfFile {
    pub fn parse(bytes: &[u8]) -> Result<EmfFile, PictureError> {
        let header = EmfHeader::parse(bytes)?;
        if header.bytes as usize != bytes.len() {
            return Err(PictureError::BadEmf(format!(
                "header declares {} bytes but file has {}",
                header.bytes,
                bytes.len()
            )));
        }
        let mut records = Vec::new();
        let mut pos = 0usize;
        let mut saw_eof = false;
        while pos + 8 <= bytes.len() {
            let kind = u32::from_le_bytes([bytes[pos], bytes[pos + 1], bytes[pos + 2], bytes[pos + 3]]);
            let size = u32::from_le_bytes([bytes[pos + 4], bytes[pos + 5], bytes[pos + 6], bytes[pos + 7]]);
            if size < 8 || size % 4 != 0 {
                return Err(PictureError::BadEmf(format!(
                    "record at {pos} has invalid size {size} (must be a multiple of 4)"
                )));
            }
            let end = pos + size as usize;
            if end > bytes.len() {
                return Err(PictureError::BadEmf(format!("record at {pos} extends past end of file")));
            }
            let data = bytes[pos + 8..end].to_vec();
            records.push(EmfRecord { kind, size, data });
            pos = end;
            if kind == EMR_EOF {
                saw_eof = true;
                break;
            }
        }
        if !saw_eof {
            return Err(PictureError::BadEmf("missing EMR_EOF record".into()));
        }
        if pos != bytes.len() {
            return Err(PictureError::BadEmf(format!("{} trailing bytes after EMR_EOF", bytes.len() - pos)));
        }
        if records.len() as u32 != header.records {
            return Err(PictureError::BadEmf(format!(
                "header declares {} records but file has {}",
                header.records,
                records.len()
            )));
        }
        if records[0].kind != EMR_HEADER {
            return Err(PictureError::BadEmf("first record is not EMR_HEADER".into()));
        }
        let file = EmfFile { header, records };
        file.validate_handles()?;
        Ok(file)
    }

    /// Check the header handle count and the object table against the records.
    ///
    /// MS-EMF 3.1.1.1: the table holds `nHandles` entries, index 0 is reserved
    /// for the metafile itself, created objects are numbered from 1, and
    /// `nHandles` must be greater than the highest object index used.
    pub fn validate_handles(&self) -> Result<(), PictureError> {
        let handles = self.header.handles as u32;
        let mut live: Vec<u32> = Vec::new();
        let mut highest = 0u32;
        for rec in &self.records {
            match rec.kind {
                EMR_CREATEPEN | EMR_CREATEBRUSHINDIRECT | EMR_EXTCREATEPEN | EMR_CREATEFONTINDIRECTW
                | EMR_EXTCREATEFONTINDIRECTW | EMR_CREATEMONOBRUSH | EMR_CREATEDIBPATTERNBRUSHPT => {
                    let Some(index) = rec.u32_at(0) else {
                        return Err(PictureError::BadEmf(format!(
                            "object record {} has no object index",
                            rec.kind
                        )));
                    };
                    if index == 0 || index >= handles {
                        return Err(PictureError::BadEmf(format!(
                            "object {index} is outside the handle table of {handles} entries"
                        )));
                    }
                    highest = highest.max(index);
                    if !live.contains(&index) {
                        live.push(index);
                    }
                }
                EMR_SELECTOBJECT | EMR_DELETEOBJECT => {
                    let Some(index) = rec.u32_at(0) else {
                        return Err(PictureError::BadEmf(format!(
                            "record {} has no object index",
                            rec.kind
                        )));
                    };
                    if index & 0x8000_0000 != 0 {
                        // Stock object (ENHMETA_STOCK_OBJECT): not in the table.
                        continue;
                    }
                    if index == 0 || index >= handles {
                        return Err(PictureError::BadEmf(format!(
                            "record {} selects object {index} outside the handle table of {handles} entries",
                            rec.kind
                        )));
                    }
                    if rec.kind == EMR_SELECTOBJECT && !live.contains(&index) {
                        return Err(PictureError::BadEmf(format!(
                            "record selects object {index} before it is created"
                        )));
                    }
                }
                _ => {}
            }
        }
        if handles != highest + 1 && highest > 0 {
            return Err(PictureError::BadEmf(format!(
                "header declares {handles} handles but {highest} objects are created"
            )));
        }
        if highest == 0 && handles == 0 {
            return Err(PictureError::BadEmf(
                "header declares no handles; index 0 is reserved for the metafile".into(),
            ));
        }
        Ok(())
    }

    pub fn functions(&self) -> Vec<u32> {
        self.records.iter().map(|r| r.kind).collect()
    }

    pub fn records_of(&self, kind: u32) -> Vec<&EmfRecord> {
        self.records.iter().filter(|r| r.kind == kind).collect()
    }

    /// Raw comment record payloads (`cbData` bytes, excluding the identifier).
    pub fn comment_payloads(&self) -> Vec<&[u8]> {
        let mut out = Vec::new();
        for rec in &self.records {
            if rec.kind != EMR_GDICOMMENT {
                continue;
            }
            let Some(cb) = rec.u32_at(0) else { continue };
            let cb = cb as usize;
            if rec.data.len() >= 4 + cb {
                out.push(&rec.data[4..4 + cb]);
            }
        }
        out
    }

    pub fn formularly_comment(&self) -> Result<Option<FormularlyComment>, PictureError> {
        assemble_comment_chunks(self.comment_payloads())
    }
}

/// Decode the points of an `EMR_POLYGON` or `EMR_POLYLINE` record.
pub fn emr_polygon_points(rec: &EmfRecord) -> Option<Vec<(i32, i32)>> {
    if rec.kind != EMR_POLYGON && rec.kind != EMR_POLYLINE && rec.kind != EMR_POLYBEZIERTO {
        return None;
    }
    let count = rec.u32_at(16)? as usize;
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let at = 20 + i * 8;
        let x = rec.i32_at(at)?;
        let y = rec.i32_at(at + 4)?;
        out.push((x, y));
    }
    Some(out)
}

/// Decode the contours of an `EMR_POLYPOLYGON` record.
///
/// MS-EMF 2.3.5.28: the record data is `Bounds` (16 bytes),
/// `NumberOfPolygons` (4), `Count` (4, the total number of points in all
/// polygons), `PolygonPointCount[NumberOfPolygons]` (4 bytes each) and
/// `aPoints[Count]` (8 bytes each).  A record whose size or counts disagree
/// with that layout is rejected.
pub fn emr_polypolygon_points(rec: &EmfRecord) -> Option<Vec<Vec<(i32, i32)>>> {
    if rec.kind != EMR_POLYPOLYGON {
        return None;
    }
    let n = rec.u32_at(16)? as usize;
    let total = rec.u32_at(20)? as usize;
    let counts_at = 24usize;
    let points_at = counts_at.checked_add(n.checked_mul(4)?)?;
    let expected_len = points_at.checked_add(total.checked_mul(8)?)?;
    if rec.data.len() != expected_len {
        return None;
    }
    let mut counts = Vec::with_capacity(n);
    let mut sum = 0usize;
    for i in 0..n {
        let count = rec.u32_at(counts_at + i * 4)? as usize;
        sum = sum.checked_add(count)?;
        counts.push(count);
    }
    if sum != total {
        return None;
    }
    let mut at = points_at;
    let mut out = Vec::with_capacity(n);
    for c in counts {
        let mut poly = Vec::with_capacity(c);
        for _ in 0..c {
            let x = rec.i32_at(at)?;
            let y = rec.i32_at(at + 4)?;
            poly.push((x, y));
            at += 8;
        }
        out.push(poly);
    }
    Some(out)
}

/// Decode an `EMR_EXTTEXTOUTW` record: reference point, text and optional
/// per-character advances.
pub fn emr_exttextoutw(rec: &EmfRecord) -> Option<(i32, i32, String, Vec<i32>)> {
    if rec.kind != EMR_EXTTEXTOUTW {
        return None;
    }
    let x = rec.i32_at(28)?;
    let y = rec.i32_at(32)?;
    let n_chars = rec.u32_at(36)? as usize;
    let off_string = rec.u32_at(40)? as usize;
    let off_dx = rec.u32_at(64)? as usize;
    if off_string < 8 || off_string + n_chars * 2 > rec.size as usize {
        return None;
    }
    let start = off_string - 8;
    let mut units = Vec::with_capacity(n_chars);
    for i in 0..n_chars {
        let at = start + i * 2;
        units.push(u16::from_le_bytes([rec.data[at], rec.data[at + 1]]));
    }
    let text = String::from_utf16_lossy(&units);
    let mut dx = Vec::new();
    if off_dx != 0 {
        if off_dx < 8 || off_dx + n_chars * 4 > rec.size as usize {
            return None;
        }
        let dstart = off_dx - 8;
        for i in 0..n_chars {
            let at = dstart + i * 4;
            dx.push(i32::from_le_bytes([rec.data[at], rec.data[at + 1], rec.data[at + 2], rec.data[at + 3]]));
        }
    }
    Some((x, y, text, dx))
}

struct Builder {
    records: Vec<(u32, Vec<u8>)>,
    objects: u32,
    pens: BTreeMap<(u32, u32, u32), u32>,
    brushes: BTreeMap<(u32, u32), u32>,
    fonts: BTreeMap<(i32, u8, i32, String), u32>,
    sel_pen: Option<u32>,
    sel_brush: Option<u32>,
    sel_font: Option<u32>,
    text_color: Option<u32>,
    fill_mode: Option<u32>,
    bounds: [i32; 4],
}

impl Builder {
    fn new(bounds: [i32; 4]) -> Self {
        Self {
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
            bounds,
        }
    }

    fn push(&mut self, kind: u32, body: Vec<u8>) {
        debug_assert_eq!(body.len() % 4, 0);
        self.records.push((kind, body));
    }

    fn alloc(&mut self) -> u32 {
        self.objects += 1;
        self.objects
    }

    fn units(&self, pt: f64) -> i32 {
        round_half_up(pt * EMF_UNITS_PER_PT as f64).clamp(i32::MIN as i64, i32::MAX as i64) as i32
    }

    fn ensure_pen(&mut self, style: u32, width_units: u32, color: Color) -> u32 {
        let key = (style, width_units, color.colorref());
        if let Some(idx) = self.pens.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let mut body = Vec::with_capacity(20);
        put_u32(&mut body, idx);
        put_u32(&mut body, style);
        put_i32(&mut body, width_units as i32);
        put_i32(&mut body, 0);
        put_u32(&mut body, color.colorref());
        self.push(EMR_CREATEPEN, body);
        self.pens.insert(key, idx);
        idx
    }

    fn ensure_brush(&mut self, style: u32, color: Color) -> u32 {
        let key = (style, color.colorref());
        if let Some(idx) = self.brushes.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let mut body = Vec::with_capacity(16);
        put_u32(&mut body, idx);
        put_u32(&mut body, style);
        put_u32(&mut body, color.colorref());
        put_u32(&mut body, 0);
        self.push(EMR_CREATEBRUSHINDIRECT, body);
        self.brushes.insert(key, idx);
        idx
    }

    fn select_object(&mut self, idx: u32) {
        let mut body = Vec::with_capacity(4);
        put_u32(&mut body, idx);
        self.push(EMR_SELECTOBJECT, body);
    }

    fn select_pen(&mut self, idx: u32) {
        if self.sel_pen != Some(idx) {
            self.select_object(idx);
            self.sel_pen = Some(idx);
        }
    }

    fn select_brush(&mut self, idx: u32) {
        if self.sel_brush != Some(idx) {
            self.select_object(idx);
            self.sel_brush = Some(idx);
        }
    }

    fn select_font(&mut self, idx: u32) {
        if self.sel_font != Some(idx) {
            self.select_object(idx);
            self.sel_font = Some(idx);
        }
    }

    fn ensure_font(&mut self, height: i32, italic: bool, weight: i32, face: &str) -> u32 {
        let key = (height, if italic { 1 } else { 0 }, weight, face.to_string());
        if let Some(idx) = self.fonts.get(&key) {
            return *idx;
        }
        let idx = self.alloc();
        let mut body = Vec::with_capacity(96);
        put_u32(&mut body, idx);
        put_i32(&mut body, height);
        put_i32(&mut body, 0); // lfWidth
        put_i32(&mut body, 0); // lfEscapement
        put_i32(&mut body, 0); // lfOrientation
        put_i32(&mut body, weight);
        body.push(if italic { 1 } else { 0 });
        body.push(0); // underline
        body.push(0); // strikeout
        body.push(1); // DEFAULT_CHARSET
        body.push(0); // out precision
        body.push(0); // clip precision
        body.push(2); // proof quality
        body.push(0); // pitch and family
        let mut name = [0u16; 32];
        for (i, ch) in face.chars().take(31).enumerate() {
            name[i] = ch as u32 as u16;
        }
        for unit in name {
            put_u16(&mut body, unit);
        }
        debug_assert_eq!(body.len(), 96);
        self.push(EMR_EXTCREATEFONTINDIRECTW, body);
        self.fonts.insert(key, idx);
        idx
    }

    fn set_fill_mode(&mut self, mode: u32) {
        if self.fill_mode != Some(mode) {
            let mut body = Vec::with_capacity(4);
            put_u32(&mut body, mode);
            self.push(EMR_SETPOLYFILLMODE, body);
            self.fill_mode = Some(mode);
        }
    }

    fn bounds_of(&self, pts: &[(i32, i32)]) -> [i32; 4] {
        if pts.is_empty() {
            return [0, 0, 0, 0];
        }
        let mut left = i32::MAX;
        let mut top = i32::MAX;
        let mut right = i32::MIN;
        let mut bottom = i32::MIN;
        for &(x, y) in pts {
            left = left.min(x);
            top = top.min(y);
            right = right.max(x);
            bottom = bottom.max(y);
        }
        let clamp_x = |v: i32| v.clamp(self.bounds[0], self.bounds[2]);
        let clamp_y = |v: i32| v.clamp(self.bounds[1], self.bounds[3]);
        let l = clamp_x(left);
        let r = clamp_x(right);
        let t = clamp_y(top);
        let b = clamp_y(bottom);
        [l.min(r), t.min(b), l.max(r), t.max(b)]
    }

    fn to_points(&self, pts: &[Point]) -> Vec<(i32, i32)> {
        let mut out = Vec::with_capacity(pts.len());
        for p in pts {
            let x = self.units(p.x);
            let y = self.units(p.y);
            if out.last() != Some(&(x, y)) {
                out.push((x, y));
            }
        }
        out
    }

    fn push_points_body(&self, body: &mut Vec<u8>, pts: &[(i32, i32)]) {
        put_u32(body, pts.len() as u32);
        for &(x, y) in pts {
            put_i32(body, x);
            put_i32(body, y);
        }
    }

    fn emit_polygon(&mut self, pts: &[(i32, i32)]) {
        if pts.len() < 3 {
            return;
        }
        let bounds = self.bounds_of(pts);
        let mut body = Vec::with_capacity(20 + pts.len() * 8);
        put_rect(&mut body, bounds);
        self.push_points_body(&mut body, pts);
        self.push(EMR_POLYGON, body);
    }

    fn emit_polyline(&mut self, pts: &[(i32, i32)]) {
        if pts.len() < 2 {
            return;
        }
        let bounds = self.bounds_of(pts);
        let mut body = Vec::with_capacity(20 + pts.len() * 8);
        put_rect(&mut body, bounds);
        self.push_points_body(&mut body, pts);
        self.push(EMR_POLYLINE, body);
    }

    fn emit_polybezier_to(&mut self, pts: &[(i32, i32)]) {
        if pts.is_empty() || pts.len() % 3 != 0 {
            return;
        }
        let bounds = self.bounds_of(pts);
        let mut body = Vec::with_capacity(20 + pts.len() * 8);
        put_rect(&mut body, bounds);
        self.push_points_body(&mut body, pts);
        self.push(EMR_POLYBEZIERTO, body);
    }

    fn emit_polypolygon(&mut self, polys: &[Vec<(i32, i32)>]) {
        let total: usize = polys.iter().map(|p| p.len()).sum();
        let mut bounds_pts: Vec<(i32, i32)> = Vec::with_capacity(total);
        for p in polys {
            bounds_pts.extend_from_slice(p);
        }
        let bounds = self.bounds_of(&bounds_pts);
        // Bounds, NumberOfPolygons, Count (total points), PolygonPointCount[],
        // aPoints[] (MS-EMF 2.3.5.28).
        let mut body = Vec::with_capacity(24 + polys.len() * 4 + total * 8);
        put_rect(&mut body, bounds);
        put_u32(&mut body, polys.len() as u32);
        put_u32(&mut body, total as u32);
        for p in polys {
            put_u32(&mut body, p.len() as u32);
        }
        for p in polys {
            for &(x, y) in p {
                put_i32(&mut body, x);
                put_i32(&mut body, y);
            }
        }
        self.push(EMR_POLYPOLYGON, body);
    }

    fn fill_polys(&mut self, color: Color, polys: &[Vec<Point>], even_odd: bool) {
        let converted: Vec<Vec<(i32, i32)>> = polys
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
        let null_pen = self.ensure_pen(PS_NULL, 0, Color::BLACK);
        self.select_pen(null_pen);
        let brush = self.ensure_brush(BS_SOLID, color);
        self.select_brush(brush);
        if converted.len() == 1 {
            self.emit_polygon(&converted[0]);
        } else {
            self.emit_polypolygon(&converted);
        }
    }

    /// Emit one sub-path as stroked geometry.  Straight runs use EMR_LINETO
    /// and consecutive cubic curves are batched into one EMR_POLYBEZIERTO.
    fn stroke_subpath(&mut self, sp: &SubPath, width_units: u32, tolerance_pt: f64) {
        let start = (self.units(sp.start.x), self.units(sp.start.y));
        let mut cur = start;
        let mut body = Vec::with_capacity(8);
        put_i32(&mut body, start.0);
        put_i32(&mut body, start.1);
        self.push(EMR_MOVETOEX, body);
        let mut beziers: Vec<(i32, i32)> = Vec::new();
        let flush_beziers = |b: &mut Builder, buf: &mut Vec<(i32, i32)>| {
            if !buf.is_empty() {
                let pts = std::mem::take(buf);
                b.emit_polybezier_to(&pts);
            }
        };
        for curve in &sp.curves {
            match curve {
                Curve::Line(to) => {
                    flush_beziers(self, &mut beziers);
                    let p = (self.units(to.x), self.units(to.y));
                    if p == cur {
                        continue;
                    }
                    let mut b = Vec::with_capacity(8);
                    put_i32(&mut b, p.0);
                    put_i32(&mut b, p.1);
                    self.push(EMR_LINETO, b);
                    cur = p;
                }
                Curve::Quad { ctrl, to } => {
                    // Convert the quadratic to a cubic in floating point first.
                    let from = (cur.0 as f64 / EMF_UNITS_PER_PT as f64, cur.1 as f64 / EMF_UNITS_PER_PT as f64);
                    let q = (ctrl.x, ctrl.y);
                    let c1f = (from.0 + 2.0 / 3.0 * (q.0 - from.0), from.1 + 2.0 / 3.0 * (q.1 - from.1));
                    let c2f = (to.x + 2.0 / 3.0 * (q.0 - to.x), to.y + 2.0 / 3.0 * (q.1 - to.y));
                    beziers.push((self.units(c1f.0), self.units(c1f.1)));
                    beziers.push((self.units(c2f.0), self.units(c2f.1)));
                    let end = (self.units(to.x), self.units(to.y));
                    beziers.push(end);
                    cur = end;
                }
                Curve::Cubic { c1, c2, to } => {
                    beziers.push((self.units(c1.x), self.units(c1.y)));
                    beziers.push((self.units(c2.x), self.units(c2.y)));
                    let end = (self.units(to.x), self.units(to.y));
                    beziers.push(end);
                    cur = end;
                }
            }
        }
        flush_beziers(self, &mut beziers);
        if sp.closed {
            let end = start;
            if end != cur {
                let mut b = Vec::with_capacity(8);
                put_i32(&mut b, end.0);
                put_i32(&mut b, end.1);
                self.push(EMR_LINETO, b);
            }
        }
        let _ = (width_units, tolerance_pt);
    }

    fn stroke_subpaths(
        &mut self,
        color: Color,
        width_units: u32,
        subpaths: &[SubPath],
        dash: Option<&[f64]>,
        tolerance_pt: f64,
        cap: LineCap,
        join: LineJoin,
    ) {
        if width_units == 0 {
            return;
        }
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
        let pen = self.ensure_pen(PS_GEOMETRIC | PS_SOLID | cap_bits | join_bits, width_units, color);
        self.select_pen(pen);
        let null_brush = self.ensure_brush(BS_NULL, Color::BLACK);
        self.select_brush(null_brush);
        for sp in subpaths {
            match dash {
                Some(pattern) => {
                    let pts = sp.flatten(tolerance_pt);
                    if pts.len() < 2 {
                        continue;
                    }
                    for run in crate::dash::dash_polyline(&pts, pattern) {
                        let converted = self.to_points(&run);
                        self.emit_polyline(&converted);
                    }
                }
                None => self.stroke_subpath(sp, width_units, tolerance_pt),
            }
        }
    }

    fn draw_text(
        &mut self,
        x: f64,
        y: f64,
        text: &str,
        size: f64,
        color: Color,
        italic: bool,
        bold: bool,
        mono: bool,
        sx: f64,
        sy: f64,
        dx: Option<&[f64]>,
        face: &str,
    ) -> Result<(), PictureError> {
        if text.is_empty() || size <= 0.0 {
            return Ok(());
        }
        let units: Vec<u16> = text.encode_utf16().collect();
        let n_chars = units.len();
        if n_chars == 0 || n_chars > 100_000 {
            return Ok(());
        }
        let colorref = color.colorref();
        if self.text_color != Some(colorref) {
            let mut body = Vec::with_capacity(4);
            put_u32(&mut body, colorref);
            self.push(EMR_SETTEXTCOLOR, body);
            self.text_color = Some(colorref);
        }
        let height = -((size * sy * EMF_UNITS_PER_PT as f64).round().abs().max(1.0) as i32);
        let weight = if bold { 700 } else { 400 };
        let face_name = if mono { "DejaVu Sans Mono" } else { face };
        let font = self.ensure_font(height, italic, weight, face_name);
        self.select_font(font);

        let x_u = self.units(x);
        let y_u = self.units(y);
        // Per-character advances are written only when the caller supplies one
        // per UTF-16 code unit; otherwise GDI uses the font's own advances.
        let advances: Option<Vec<i32>> = match dx {
            Some(list) if list.len() == n_chars => Some(
                list.iter()
                    .map(|v| round_half_up(*v * sx * EMF_UNITS_PER_PT as f64) as i32)
                    .collect(),
            ),
            _ => None,
        };
        let text_width: i32 = match &advances {
            Some(list) => list.iter().sum(),
            None => round_half_up((text.chars().count() as f64) * size * sx * 0.62 * EMF_UNITS_PER_PT as f64) as i32,
        };
        let ascent = (size * sy * 0.82 * EMF_UNITS_PER_PT as f64).round() as i32;
        let descent = (size * sy * 0.26 * EMF_UNITS_PER_PT as f64).round() as i32;
        let left = x_u.clamp(self.bounds[0], self.bounds[2]);
        let right = (x_u + text_width).clamp(self.bounds[0], self.bounds[2]);
        let top = (y_u - ascent).clamp(self.bounds[1], self.bounds[3]);
        let bottom = (y_u + descent).clamp(self.bounds[1], self.bounds[3]);
        let bounds = [left.min(right), top.min(bottom), left.max(right), top.max(bottom)];

        // Fixed part: 68 bytes in the record data (76 bytes including header).
        let mut data: Vec<u8> = Vec::with_capacity(68 + n_chars * 2 + 4 + n_chars * 4);
        put_rect(&mut data, bounds);
        put_u32(&mut data, GM_COMPATIBLE);
        put_f32(&mut data, 1.0);
        put_f32(&mut data, 1.0);
        put_i32(&mut data, x_u);
        put_i32(&mut data, y_u);
        put_u32(&mut data, n_chars as u32);
        put_u32(&mut data, 76); // offString (from record start)
        put_u32(&mut data, 0); // fOptions
        put_rect(&mut data, self.bounds); // clipping rectangle
        let off_dx_pos = data.len();
        put_u32(&mut data, 0); // placeholder for offDx
        debug_assert_eq!(data.len(), 68);
        for unit in &units {
            put_u16(&mut data, *unit);
        }
        pad4(&mut data);
        let off_dx = match &advances {
            Some(list) if n_chars > 0 => {
                let at = 8 + data.len();
                for adv in list {
                    put_i32(&mut data, *adv);
                }
                at as u32
            }
            _ => 0,
        };
        data[off_dx_pos..off_dx_pos + 4].copy_from_slice(&off_dx.to_le_bytes());
        debug_assert_eq!(data.len() % 4, 0);
        self.push(EMR_EXTTEXTOUTW, data);
        Ok(())
    }
}

fn width_units(width: f64) -> u32 {
    round_half_up(width.max(0.0) * EMF_UNITS_PER_PT as f64).max(1) as u32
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

/// Write an EMF carrying the Formularly comment record.
pub fn write_emf(picture: &Picture) -> Result<Vec<u8>, PictureError> {
    picture.validate()?;
    let width_u = round_half_up(picture.width_pt * EMF_UNITS_PER_PT as f64);
    let height_u = round_half_up(picture.height_pt * EMF_UNITS_PER_PT as f64);
    if width_u < 1 || height_u < 1 || width_u > i32::MAX as i64 / 2 || height_u > i32::MAX as i64 / 2 {
        return Err(PictureError::TooLarge(format!(
            "picture {}×{} pt does not fit EMF logical units",
            picture.width_pt, picture.height_pt
        )));
    }
    let width_u = width_u as i32;
    let height_u = height_u as i32;
    let mut b = Builder::new([0, 0, width_u, height_u]);

    // Device setup.
    let mut body = Vec::with_capacity(4);
    put_u32(&mut body, MM_ANISOTROPIC);
    b.push(EMR_SETMAPMODE, body);
    let mut body = Vec::with_capacity(8);
    put_i32(&mut body, width_u);
    put_i32(&mut body, height_u);
    b.push(EMR_SETWINDOWEXTEX, body);
    let mut body = Vec::with_capacity(8);
    put_i32(&mut body, width_u);
    put_i32(&mut body, height_u);
    b.push(EMR_SETVIEWPORTEXTEX, body);
    let mut body = Vec::with_capacity(8);
    put_i32(&mut body, 0);
    put_i32(&mut body, 0);
    b.push(EMR_SETWINDOWORGEX, body);
    let mut body = Vec::with_capacity(8);
    put_i32(&mut body, 0);
    put_i32(&mut body, 0);
    b.push(EMR_SETVIEWPORTORGEX, body);
    let mut body = Vec::with_capacity(4);
    put_u32(&mut body, TRANSPARENT);
    b.push(EMR_SETBKMODE, body);
    let mut body = Vec::with_capacity(4);
    put_u32(&mut body, 0x00FF_FFFF);
    b.push(EMR_SETBKCOLOR, body);
    let mut body = Vec::with_capacity(4);
    put_u32(&mut body, TA_BASELINE_LEFT);
    b.push(EMR_SETTEXTALIGN, body);
    let mut body = Vec::with_capacity(4);
    put_u32(&mut body, WINDING_FILL);
    b.push(EMR_SETPOLYFILLMODE, body);
    b.fill_mode = Some(WINDING_FILL);

    // Formularly metadata comment (signature, baseline in 1/16 pt, payload).
    // EMF comment lengths are 32-bit, so one record always suffices.
    {
        let chunk = encode_comment_record(picture.baseline_16ths(), &picture.payload);
        let mut body = Vec::with_capacity(4 + chunk.len() + 4);
        put_u32(&mut body, chunk.len() as u32);
        body.extend_from_slice(&chunk);
        pad4(&mut body);
        b.push(EMR_GDICOMMENT, body);
    }

    let tolerance_pt = 0.5 / EMF_UNITS_PER_PT as f64;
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
                    let wu = width_units(*width);
                    b.stroke_subpaths(*color, wu, &subpaths, dash.as_deref(), tolerance_pt, *linecap, *linejoin);
                }
            }
            Op::Rect { x, y, w, h, fill, stroke, width, dash } => {
                let subpaths = rect_subpaths(*x, *y, *w, *h);
                if let Some(color) = fill {
                    let polys = vec![subpaths[0].flatten(tolerance_pt)];
                    b.fill_polys(*color, &polys, false);
                }
                if let Some(color) = stroke {
                    let wu = width_units(*width);
                    b.stroke_subpaths(*color, wu, &subpaths, dash.as_deref(), tolerance_pt, LineCap::Butt, LineJoin::Miter);
                }
            }
            Op::Circle { cx, cy, r, fill, stroke, width } => {
                let pts = crate::dash::circle_points(*cx, *cy, *r, tolerance_pt);
                if let Some(color) = fill {
                    b.fill_polys(*color, &[pts.clone()], false);
                }
                if let Some(color) = stroke {
                    let mut closed = pts.clone();
                    if let Some(first) = closed.first().copied() {
                        closed.push(first);
                    }
                    let wu = width_units(*width);
                    let pen = b.ensure_pen(PS_GEOMETRIC | PS_SOLID, wu, *color);
                    b.select_pen(pen);
                    let null_brush = b.ensure_brush(BS_NULL, Color::BLACK);
                    b.select_brush(null_brush);
                    let converted = b.to_points(&closed);
                    b.emit_polyline(&converted);
                }
            }
            Op::Text { x, y, text, size, color, italic, bold, mono, sx, sy, dx } => {
                b.draw_text(*x, *y, text, *size, *color, *italic, *bold, *mono, *sx, *sy, dx.as_deref(), &picture.font)?;
            }
        }
    }

    // EMR_EOF.
    let mut eof = Vec::with_capacity(12);
    put_u32(&mut eof, 0); // nPalEntries
    put_u32(&mut eof, 0); // offPalEntries
    put_u32(&mut eof, 20); // nSizeLast
    b.push(EMR_EOF, eof);

    let n_records = 1 + b.records.len() + 0; // header + body records (EOF is included in records)
    let mut records_bytes: Vec<u8> = Vec::new();
    for (kind, body) in &b.records {
        records_bytes.extend_from_slice(&record(*kind, body));
    }
    let total_bytes = EMF_HEADER_SIZE + records_bytes.len();
    let n_records = n_records as u32;

    let mut header_body: Vec<u8> = Vec::with_capacity(100);
    let bounds = [0, 0, width_u, height_u];
    put_rect(&mut header_body, bounds);
    let frame_w = round_half_up(picture.width_pt * 2540.0 / 72.0) as i32;
    let frame_h = round_half_up(picture.height_pt * 2540.0 / 72.0) as i32;
    put_rect(&mut header_body, [0, 0, frame_w.max(1), frame_h.max(1)]);
    put_u32(&mut header_body, EMF_SIGNATURE);
    put_u32(&mut header_body, EMF_VERSION);
    put_u32(&mut header_body, total_bytes as u32);
    put_u32(&mut header_body, n_records);
    // MS-EMF 3.1.1.1: object index 0 is reserved for the metafile itself, so
    // the handle table has one more slot than the number of objects created
    // and the highest usable object index is nHandles - 1.
    let handles = b.objects.saturating_add(1).min(u16::MAX as u32) as u16;
    put_u16(&mut header_body, handles);
    put_u16(&mut header_body, 0);
    put_u32(&mut header_body, 0); // nDescription
    put_u32(&mut header_body, 0); // offDescription
    put_u32(&mut header_body, 0); // nPalEntries
    put_i32(&mut header_body, width_u);
    put_i32(&mut header_body, height_u);
    let mm_w = (picture.width_pt * 25.4 / 72.0).round().max(1.0) as i32;
    let mm_h = (picture.height_pt * 25.4 / 72.0).round().max(1.0) as i32;
    put_i32(&mut header_body, mm_w);
    put_i32(&mut header_body, mm_h);
    put_u32(&mut header_body, 0); // cbPixelFormat
    put_u32(&mut header_body, 0); // offPixelFormat
    put_u32(&mut header_body, 0); // bOpenGL
    put_i32(&mut header_body, (picture.width_pt * 25400.0 / 72.0).round().max(1.0) as i32);
    put_i32(&mut header_body, (picture.height_pt * 25400.0 / 72.0).round().max(1.0) as i32);
    debug_assert_eq!(header_body.len(), 100);

    let mut out = Vec::with_capacity(total_bytes);
    put_u32(&mut out, EMR_HEADER);
    put_u32(&mut out, EMF_HEADER_SIZE as u32);
    out.extend_from_slice(&header_body);
    out.extend_from_slice(&records_bytes);
    Ok(out)
}
