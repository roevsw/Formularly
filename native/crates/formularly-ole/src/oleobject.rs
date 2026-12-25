//! Formularly's own embedded equation object for Word and PowerPoint.
//!
//! An equation is stored as a standard OLE compound file (`.bin` part in
//! the package) whose root storage carries Formularly's class identifier.
//! The compound file holds the standard OLE plumbing streams and Formularly's
//! own data:
//!
//! `\x01CompObj`
//!     OLE class header: display name, clipboard format, programmatic
//!     identifier `Formularly.Equation` and the class identifier.
//! `\x01Ole`
//!     OLE object stream (embedded object).
//! `\x03ObjInfo`
//!     Word's ODT structure (persist flags and presentation format).
//! `Formularly Equation`
//!     UTF-8 canonical JSON: the lossless equation record (AST, metadata,
//!     revision, hashes, timestamps, render measurements).
//! `Formularly Preview`
//!     Optional cached picture (PNG, SVG or metafile) matching the preview
//!     shown in the document.

use std::collections::BTreeMap;

use formularly_core::canonical::{
    canonical_json as core_canonical_json, canonicalise_numbers, sha256_hex,
};
use serde_json::{json, Map, Value};

use crate::cfb::{self, Entry, Storage};
use formularly_core::payload::{
    canonicalise_version_field, payload_version, reseal_hashes, FORMAT_FIELDS,
    VERSION_ALIAS_FIELD, VERSION_FIELD,
};

/// Payload format marker.
pub const FORMAT: &str = formularly_core::PAYLOAD_FORMAT;
/// Payload format version.
pub const FORMAT_VERSION: i64 = formularly_core::PAYLOAD_VERSION;

/// Programmatic identifier registered for the equation class.
pub const PROGID: &str = "Formularly.Equation";
/// Class identifier of the equation object (root storage CLSID).
pub const CLSID: &str = "{14209B92-0A1B-571E-AF61-84383679BB38}";
/// Human readable type shown in OLE dialogs and stored in CompObj.
pub const USER_TYPE: &str = "Formularly Equation";
/// Clipboard format name stored in CompObj.
pub const CLIPBOARD_FORMAT: &str = "Formularly Equation Data";

pub const COMPOBJ_STREAM: &str = "\x01CompObj";
pub const OLE_STREAM: &str = "\x01Ole";
pub const OBJINFO_STREAM: &str = "\x03ObjInfo";
pub const EQUATION_STREAM: &str = "Formularly Equation";
pub const PREVIEW_STREAM: &str = "Formularly Preview";

pub const CORE_STREAMS: &[&str] = &[
    COMPOBJ_STREAM, OLE_STREAM, OBJINFO_STREAM, EQUATION_STREAM, PREVIEW_STREAM,
];

/// Version stamp written into the `\x01Ole` stream by Office.
pub const OLE_VERSION: u32 = 0x02000001;
/// Flags word of an embedded object as written by Word and PowerPoint.
pub const OLE_FLAGS_EMBEDDED: u32 = 0x00000008;
/// Bit 0 of the OLE flags marks a linked object.
pub const OLE_FLAG_LINKED: u32 = 0x00000001;

/// CompObj OS version for Windows (NT) writers.
pub const COMPOBJ_OS_VERSION: u32 = 0x00000A03;
/// Marker introducing the optional Unicode strings in CompObj.
pub const COMPOBJ_UNICODE_MARKER: u32 = 0x71B239F4;

/// ObjInfo/ODT presentation format: metafile (WMF/EMF).
pub const ODT_CF_METAFILE: u16 = 0x0003;
/// ObjInfo/ODT presentation format: bitmap.
pub const ODT_CF_BITMAP: u16 = 0x0004;
/// ObjInfo/ODT persist2: the application queried EMF support.
pub const ODT_QUERIED_EMF: u16 = 0x0004;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EquationObjectError(pub String);

impl std::fmt::Display for EquationObjectError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for EquationObjectError {}

fn oerr<T>(message: impl Into<String>) -> Result<T, EquationObjectError> {
    Err(EquationObjectError(message.into()))
}

/// Stable, URL-safe 12-character identifier: `eq_` plus 60 random bits.
pub fn new_equation_id() -> String {
    formularly_core::new_equation_id()
}

// ---------------------------------------------------------------------------
// Canonical JSON
// ---------------------------------------------------------------------------

/// Canonical JSON text: sorted keys, compact separators, UTF-8 friendly.
pub fn canonical_json(value: &Value) -> Result<String, EquationObjectError> {
    core_canonical_json(value).map_err(|e| EquationObjectError(format!("payload is not valid JSON: {e}")))
}

pub fn canonical_bytes(value: &Value) -> Result<Vec<u8>, EquationObjectError> {
    Ok(canonical_json(value)?.into_bytes())
}

// ---------------------------------------------------------------------------
// CP1252 and UTF-16 string packing
// ---------------------------------------------------------------------------

const CP1252_HIGH: [(u8, char); 27] = [
    (0x80, '\u{20AC}'), (0x82, '\u{201A}'), (0x83, '\u{0192}'), (0x84, '\u{201E}'),
    (0x85, '\u{2026}'), (0x86, '\u{2020}'), (0x87, '\u{2021}'), (0x88, '\u{02C6}'),
    (0x89, '\u{2030}'), (0x8A, '\u{0160}'), (0x8B, '\u{2039}'), (0x8C, '\u{0152}'),
    (0x8E, '\u{017D}'), (0x91, '\u{2018}'), (0x92, '\u{2019}'), (0x93, '\u{201C}'),
    (0x94, '\u{201D}'), (0x95, '\u{2022}'), (0x96, '\u{2013}'), (0x97, '\u{2014}'),
    (0x98, '\u{02DC}'), (0x99, '\u{2122}'), (0x9A, '\u{0161}'), (0x9B, '\u{203A}'),
    (0x9C, '\u{0153}'), (0x9E, '\u{017E}'), (0x9F, '\u{0178}'),
];

fn encode_cp1252(text: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(text.len());
    for ch in text.chars() {
        let code = ch as u32;
        if code < 0x80 || (0xA0..=0xFF).contains(&code) {
            out.push(code as u8);
        } else if let Some((byte, _)) = CP1252_HIGH.iter().find(|(_, c)| *c == ch) {
            out.push(*byte);
        } else {
            out.push(b'?');
        }
    }
    out
}

fn decode_cp1252(raw: &[u8]) -> String {
    let mut out = String::new();
    for &byte in raw {
        if let Some((_, ch)) = CP1252_HIGH.iter().find(|(b, _)| *b == byte) {
            out.push(*ch);
        } else {
            out.push(byte as char);
        }
    }
    out
}

fn pack_ansi(text: &str) -> Vec<u8> {
    let mut raw = encode_cp1252(text);
    raw.push(0);
    let mut out = Vec::with_capacity(4 + raw.len());
    out.extend_from_slice(&(raw.len() as u32).to_le_bytes());
    out.extend_from_slice(&raw);
    out
}

fn read_ansi(data: &[u8], pos: &mut usize) -> Result<String, EquationObjectError> {
    if *pos + 4 > data.len() {
        return oerr("CompObj stream is truncated");
    }
    let length = u32::from_le_bytes([data[*pos], data[*pos + 1], data[*pos + 2], data[*pos + 3]]) as usize;
    *pos += 4;
    if length == 0 {
        return Ok(String::new());
    }
    if length == 0xFFFFFFFE || length == 0xFFFFFFFF {
        *pos = data.len();
        return Ok(String::new());
    }
    if *pos + length > data.len() {
        return oerr("CompObj stream string runs past the end");
    }
    let mut raw = &data[*pos..*pos + length];
    *pos += length;
    if raw.last() == Some(&0) {
        raw = &raw[..raw.len() - 1];
    }
    Ok(decode_cp1252(raw))
}

fn read_utf16(data: &[u8], pos: &mut usize) -> Result<String, EquationObjectError> {
    if *pos + 4 > data.len() {
        return oerr("CompObj stream is truncated");
    }
    let length = u32::from_le_bytes([data[*pos], data[*pos + 1], data[*pos + 2], data[*pos + 3]]) as usize;
    *pos += 4;
    if length == 0 {
        return Ok(String::new());
    }
    if *pos + length > data.len() {
        return oerr("CompObj stream string runs past the end");
    }
    let mut raw = &data[*pos..*pos + length];
    *pos += length;
    if raw.ends_with(&[0, 0]) {
        raw = &raw[..raw.len() - 2];
    }
    let units: Vec<u16> = raw.chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
    if raw.len() % 2 != 0 {
        return oerr("CompObj Unicode string is invalid");
    }
    String::from_utf16(&units).map_err(|_| EquationObjectError("CompObj Unicode string is invalid".into()))
}

// ---------------------------------------------------------------------------
// OLE plumbing streams
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CompObjInfo {
    pub version: u16,
    pub byte_order: u16,
    pub os_version: u32,
    pub clsid: [u8; 16],
    pub clsid_str: String,
    pub user_type: String,
    pub clipboard_format: String,
    pub progid: String,
}

impl CompObjInfo {
    pub fn is_formularly(&self) -> bool {
        self.progid == PROGID
            || self.progid.starts_with(&format!("{PROGID}."))
            || cfb::clsid_to_str(&self.clsid) == CLSID
    }
}

fn clsid_bytes(value: &str) -> Result<[u8; 16], EquationObjectError> {
    cfb::clsid_from_str(value)
        .map_err(|e| EquationObjectError(format!("invalid CLSID {value:?}: {e}")))
}

/// Build a `\x01CompObj` stream in the layout Word accepts.
///
/// The layout follows MS-OLEDS: 28-byte header, ANSI display name, ANSI
/// clipboard format, the programmatic identifier in the reserved string
/// slot, the Unicode marker and three empty Unicode strings.
pub fn encode_compobj(progid: &str, clsid: &str, user_type: &str, clipboard_format: &str,
                     os_version: u32) -> Result<Vec<u8>, EquationObjectError> {
    let clsid_raw = clsid_bytes(clsid)?;
    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(&1u16.to_le_bytes());
    out.extend_from_slice(&0xFFFEu16.to_le_bytes());
    out.extend_from_slice(&os_version.to_le_bytes());
    out.extend_from_slice(&0xFFFFFFFFu32.to_le_bytes());
    out.extend_from_slice(&clsid_raw);
    out.extend_from_slice(&pack_ansi(user_type));
    out.extend_from_slice(&pack_ansi(clipboard_format));
    out.extend_from_slice(&pack_ansi(progid));
    out.extend_from_slice(&COMPOBJ_UNICODE_MARKER.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    Ok(out)
}

pub fn encode_compobj_default() -> Result<Vec<u8>, EquationObjectError> {
    encode_compobj(PROGID, CLSID, USER_TYPE, CLIPBOARD_FORMAT, COMPOBJ_OS_VERSION)
}

/// Parse a `\x01CompObj` stream.
pub fn decode_compobj(data: &[u8]) -> Result<CompObjInfo, EquationObjectError> {
    if data.len() < 28 {
        return oerr("CompObj stream is shorter than 28 bytes");
    }
    let version = u16::from_le_bytes([data[0], data[1]]);
    let byte_order = u16::from_le_bytes([data[2], data[3]]);
    let os_version = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    if version != 1 {
        return oerr(format!("unsupported CompObj version {version}"));
    }
    if byte_order != 0xFFFE {
        return oerr(format!("unsupported CompObj byte order 0x{byte_order:04X}"));
    }
    let mut clsid = [0u8; 16];
    clsid.copy_from_slice(&data[12..28]);
    let mut pos = 28usize;
    let mut user_type = read_ansi(data, &mut pos)?;
    let mut clipboard_format = read_ansi(data, &mut pos)?;
    let progid = read_ansi(data, &mut pos)?;
    if pos + 4 <= data.len() {
        let marker = u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]]);
        pos += 4;
        if marker == COMPOBJ_UNICODE_MARKER {
            let mut unicode_user = String::new();
            let mut unicode_clip = String::new();
            let mut failed = false;
            match read_utf16(data, &mut pos) {
                Ok(value) => {
                    unicode_user = value;
                    match read_utf16(data, &mut pos) {
                        Ok(value2) => {
                            unicode_clip = value2;
                            if pos + 4 <= data.len() {
                                let _ = read_utf16(data, &mut pos);
                            }
                        }
                        Err(_) => failed = true,
                    }
                }
                Err(_) => failed = true,
            }
            if !failed {
                if !unicode_user.is_empty() {
                    user_type = unicode_user;
                }
                if !unicode_clip.is_empty() {
                    clipboard_format = unicode_clip;
                }
            }
        }
    }
    Ok(CompObjInfo {
        version,
        byte_order,
        os_version,
        clsid,
        clsid_str: cfb::clsid_to_str(&clsid),
        user_type,
        clipboard_format,
        progid,
    })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct OleInfo {
    pub version: u32,
    pub flags: u32,
}

impl OleInfo {
    pub fn linked(&self) -> bool {
        self.flags & OLE_FLAG_LINKED != 0
    }

    pub fn embedded(&self) -> bool {
        !self.linked()
    }
}

/// Build the 20-byte `\x01Ole` stream.
pub fn encode_ole(embedded: bool, flags: Option<u32>) -> Vec<u8> {
    let flags = flags.unwrap_or(if embedded {
        OLE_FLAGS_EMBEDDED
    } else {
        OLE_FLAGS_EMBEDDED | OLE_FLAG_LINKED
    });
    let mut out = Vec::with_capacity(20);
    out.extend_from_slice(&OLE_VERSION.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&[0u8; 12]);
    out
}

pub fn decode_ole(data: &[u8]) -> Result<OleInfo, EquationObjectError> {
    if data.len() < 8 {
        return oerr("OLE stream is shorter than 8 bytes");
    }
    let version = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
    let flags = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    if version != OLE_VERSION {
        return oerr(format!("unsupported OLE stream version 0x{version:08X}"));
    }
    Ok(OleInfo { version, flags })
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ObjInfo {
    pub persist1: u16,
    pub cf: u16,
    pub persist2: u16,
}

/// Build the 6-byte `\x03ObjInfo` stream (ODTPersist1, cf, ODTPersist2).
pub fn encode_objinfo(cf: u16, persist1: u16, persist2: u16) -> Vec<u8> {
    let mut out = Vec::with_capacity(6);
    out.extend_from_slice(&persist1.to_le_bytes());
    out.extend_from_slice(&cf.to_le_bytes());
    out.extend_from_slice(&persist2.to_le_bytes());
    out
}

pub fn encode_objinfo_default() -> Vec<u8> {
    encode_objinfo(ODT_CF_METAFILE, 0, ODT_QUERIED_EMF)
}

pub fn decode_objinfo(data: &[u8]) -> Result<ObjInfo, EquationObjectError> {
    if data.len() < 4 {
        return oerr("ObjInfo stream is shorter than 4 bytes");
    }
    let persist1 = u16::from_le_bytes([data[0], data[1]]);
    let cf = u16::from_le_bytes([data[2], data[3]]);
    let persist2 = if data.len() >= 6 {
        u16::from_le_bytes([data[4], data[5]])
    } else {
        0
    };
    Ok(ObjInfo { persist1, cf, persist2 })
}

// ---------------------------------------------------------------------------
// Payload helpers
// ---------------------------------------------------------------------------

/// Identify a preview picture from its leading bytes.
pub fn sniff_preview_kind(data: Option<&[u8]>) -> &'static str {
    let Some(data) = data else { return "" };
    if data.is_empty() {
        return "";
    }
    if data.len() >= 8 && data[..8] == [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A] {
        return "png";
    }
    if data.len() >= 3 && data[..3] == [0xFF, 0xD8, 0xFF] {
        return "jpeg";
    }
    if data.len() >= 6 && (&data[..6] == b"GIF87a" || &data[..6] == b"GIF89a") {
        return "gif";
    }
    if data.len() >= 2 && &data[..2] == b"BM" {
        return "bmp";
    }
    if data.len() >= 4 && data[..4] == [0xD7, 0xCD, 0xC6, 0x9A] {
        return "wmf";
    }
    if data.len() >= 44 && data[..4] == [1, 0, 0, 0] && &data[40..44] == b" EMF" {
        return "emf";
    }
    let head_len = data.len().min(512);
    let head = &data[..head_len];
    let trimmed = trim_ascii_start(head);
    if trimmed.starts_with(b"<svg") {
        return "svg";
    }
    if trimmed.starts_with(b"<?xml") && find_bytes(&data[..data.len().min(2048)], b"<svg").is_some() {
        return "svg";
    }
    "bin"
}

fn trim_ascii_start(data: &[u8]) -> &[u8] {
    let mut i = 0;
    while i < data.len() && data[i].is_ascii_whitespace() {
        i += 1;
    }
    &data[i..]
}

fn find_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    haystack.windows(needle.len()).position(|w| w == needle)
}

fn is_number(value: Option<&Value>) -> Option<f64> {
    match value {
        Some(Value::Number(number)) => number.as_f64().filter(|v| v.is_finite()),
        _ => None,
    }
}

/// Baseline distance above the picture bottom from a render block.
///
/// Accepts `baseline_pt` or the equivalent `depth_pt` used by the picture
/// payload, derives it from `height_pt` and `baseline_from_top_pt`, or
/// converts `position_halfpoints`.
pub fn render_baseline_pt(render: &Value) -> Option<f64> {
    let map = render.as_object()?;
    for key in ["baseline_pt", "depth_pt"] {
        if let Some(value) = is_number(map.get(key)) {
            return Some(value);
        }
    }
    if let (Some(height), Some(top)) = (is_number(map.get("height_pt")),
                                        is_number(map.get("baseline_from_top_pt"))) {
        return Some(height - top);
    }
    if let Some(position) = is_number(map.get("position_halfpoints")) {
        return Some(-position / 2.0);
    }
    None
}

pub fn render_width_pt(render: &Value) -> Option<f64> {
    is_number(render.get("width_pt"))
}

pub fn render_height_pt(render: &Value) -> Option<f64> {
    is_number(render.get("height_pt"))
}

fn is_hex64(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Return a list of problems with an equation payload (empty when valid).
///
/// This is the shared embedded-object validator from `formularly-core`, so
/// every reader of the `Formularly Equation` stream applies the same rules.
pub use formularly_core::payload::validate_embedded_payload as validate_payload;

/// Turn an equation record into the canonical stored payload.
///
/// The record's keys are kept as they are; the format stamp and the render
/// block are added or updated.
pub fn normalise_payload(record: &Value, render: Option<&Value>, preview: Option<&[u8]>,
                         preview_kind: Option<&str>) -> Result<Value, EquationObjectError> {
    let Some(record_map) = record.as_object() else {
        return oerr("equation record must be a mapping");
    };
    let mut payload: Map<String, Value> = record_map.clone();
    for key in FORMAT_FIELDS {
        payload.remove(key);
    }
    payload.insert("format".to_string(), json!(FORMAT));
    payload.insert(VERSION_FIELD.to_string(), json!(FORMAT_VERSION));
    if !payload.contains_key("id") {
        return oerr("equation record has no id");
    }
    if !payload.contains_key("kind") {
        payload.insert("kind".to_string(), json!("display"));
    }
    if !payload.contains_key("ast") {
        payload.insert("ast".to_string(), json!({}));
    }
    if !payload.contains_key("rev") {
        payload.insert("rev".to_string(), json!(1));
    }
    let mut render_block: Map<String, Value> = match payload.get("render") {
        Some(Value::Object(map)) => map.clone(),
        _ => Map::new(),
    };
    if let Some(Value::Object(render_map)) = render {
        for (key, value) in render_map {
            render_block.insert(key.clone(), value.clone());
        }
    }
    if let Some(preview) = preview {
        if let Some(kind) = preview_kind {
            render_block.insert("preview".to_string(), json!(kind));
        } else if !render_block.get("preview").map(|v| !v.is_null() && v != "").unwrap_or(false) {
            render_block.insert("preview".to_string(), json!(sniff_preview_kind(Some(preview))));
        }
        render_block.insert("preview_sha256".to_string(), json!(sha256_hex(preview)));
        render_block.insert("preview_bytes".to_string(), json!(preview.len()));
    } else if let Some(kind) = preview_kind {
        if !render_block.contains_key("preview") {
            render_block.insert("preview".to_string(), json!(kind));
        }
    }
    if !render_block.is_empty() {
        payload.insert("render".to_string(), Value::Object(render_block));
    } else {
        payload.remove("render");
    }
    Ok(canonicalise_numbers(&Value::Object(payload)))
}

// ---------------------------------------------------------------------------
// Object build / parse
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub struct FormularlyObject {
    pub payload: Value,
    pub preview: Option<Vec<u8>>,
    pub compobj: Option<CompObjInfo>,
    pub ole: Option<OleInfo>,
    pub objinfo: Option<ObjInfo>,
    pub stream_names: Vec<String>,
    pub extra_streams: BTreeMap<String, Vec<u8>>,
}

impl FormularlyObject {
    pub fn id(&self) -> String {
        self.payload.get("id").and_then(Value::as_str).unwrap_or("").to_string()
    }

    pub fn rev(&self) -> i64 {
        self.payload.get("rev").and_then(Value::as_i64).unwrap_or(0)
    }

    pub fn kind(&self) -> String {
        self.payload.get("kind").and_then(Value::as_str).unwrap_or("display").to_string()
    }

    pub fn ast(&self) -> Option<&Value> {
        self.payload.get("ast")
    }

    pub fn latex(&self) -> Option<&str> {
        self.payload.get("latex").and_then(Value::as_str)
    }

    pub fn progid(&self) -> &str {
        self.compobj.as_ref().map(|c| c.progid.as_str()).unwrap_or("")
    }

    pub fn clsid(&self) -> String {
        match &self.compobj {
            Some(compobj) => compobj.clsid_str.clone(),
            None => cfb::clsid_to_str(&cfb::clsid_from_str(CLSID).unwrap_or([0u8; 16])),
        }
    }

    pub fn render(&self) -> Map<String, Value> {
        self.payload.get("render").and_then(Value::as_object).cloned().unwrap_or_default()
    }

    pub fn width_pt(&self) -> Option<f64> {
        render_width_pt(&Value::Object(self.render()))
    }

    pub fn height_pt(&self) -> Option<f64> {
        render_height_pt(&Value::Object(self.render()))
    }

    pub fn baseline_pt(&self) -> Option<f64> {
        render_baseline_pt(&Value::Object(self.render()))
    }

    pub fn preview_kind(&self) -> String {
        if let Some(kind) = self.payload.get("render").and_then(Value::as_object)
            .and_then(|r| r.get("preview")).and_then(Value::as_str)
        {
            if !kind.is_empty() {
                return kind.to_string();
            }
        }
        sniff_preview_kind(self.preview.as_deref()).to_string()
    }

    /// The record part of the payload (no format stamp and no render block).
    pub fn record_dict(&self) -> Value {
        let mut record = self.payload.clone();
        if let Some(map) = record.as_object_mut() {
            for key in FORMAT_FIELDS {
                map.remove(key);
            }
            map.remove("render");
        }
        record
    }

    pub fn to_bytes(&self, version: u16) -> Result<Vec<u8>, EquationObjectError> {
        build_from_payload(&self.payload, self.preview.as_deref(), version,
                           self.compobj.as_ref(), self.ole.as_ref(), self.objinfo.as_ref(),
                           &self.extra_streams, None, None, None, None)
    }
}

pub struct BuildOptions {
    pub preview: Option<Vec<u8>>,
    pub render: Option<Value>,
    pub preview_kind: Option<String>,
    pub version: u16,
    pub objinfo_cf: u16,
    pub progid: String,
    pub clsid: String,
    pub user_type: String,
    pub clipboard_format: String,
}

impl Default for BuildOptions {
    fn default() -> Self {
        BuildOptions {
            preview: None,
            render: None,
            preview_kind: None,
            version: 3,
            objinfo_cf: ODT_CF_METAFILE,
            progid: PROGID.to_string(),
            clsid: CLSID.to_string(),
            user_type: USER_TYPE.to_string(),
            clipboard_format: CLIPBOARD_FORMAT.to_string(),
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn build_from_payload(payload: &Value, preview: Option<&[u8]>, version: u16,
                      compobj: Option<&CompObjInfo>, ole: Option<&OleInfo>,
                      objinfo: Option<&ObjInfo>, extra_streams: &BTreeMap<String, Vec<u8>>,
                      progid: Option<&str>, clsid: Option<&str>,
                      user_type: Option<&str>, clipboard_format: Option<&str>)
                      -> Result<Vec<u8>, EquationObjectError> {
    let mut payload = canonicalise_numbers(payload);
    canonicalise_version_field(&mut payload);
    reseal_hashes(&mut payload);
    let payload = &payload;
    let errors = validate_payload(payload);
    if !errors.is_empty() {
        return oerr(format!("invalid equation payload: {}", errors.join("; ")));
    }
    let default_progid = progid.unwrap_or(PROGID);
    let default_clsid = clsid.unwrap_or(CLSID);
    let default_user = user_type.unwrap_or(USER_TYPE);
    let default_clip = clipboard_format.unwrap_or(CLIPBOARD_FORMAT);
    let (compobj_bytes, clsid_raw) = if let Some(compobj) = compobj {
        let raw = if compobj.clsid != [0u8; 16] {
            compobj.clsid
        } else {
            clsid_bytes(default_clsid)?
        };
        let bytes = encode_compobj(
            if compobj.progid.is_empty() { default_progid } else { &compobj.progid },
            &cfb::clsid_to_str(&raw),
            if compobj.user_type.is_empty() { default_user } else { &compobj.user_type },
            if compobj.clipboard_format.is_empty() { default_clip } else { &compobj.clipboard_format },
            compobj.os_version)?;
        (bytes, raw)
    } else {
        let raw = clsid_bytes(default_clsid)?;
        (encode_compobj(default_progid, default_clsid, default_user, default_clip,
                        COMPOBJ_OS_VERSION)?, raw)
    };
    let ole_bytes = if let Some(ole) = ole {
        encode_ole(true, Some(ole.flags))
    } else {
        encode_ole(true, None)
    };
    let objinfo_bytes = if let Some(info) = objinfo {
        encode_objinfo(info.cf, info.persist1, info.persist2)
    } else {
        encode_objinfo_default()
    };
    let mut root = Storage::root();
    root.clsid = clsid_raw;
    root.children.insert(COMPOBJ_STREAM.to_string(), Entry::Stream(compobj_bytes));
    root.children.insert(OLE_STREAM.to_string(), Entry::Stream(ole_bytes));
    root.children.insert(OBJINFO_STREAM.to_string(), Entry::Stream(objinfo_bytes));
    root.children.insert(EQUATION_STREAM.to_string(),
                         Entry::Stream(canonical_bytes(payload)?));
    if let Some(preview) = preview {
        root.children.insert(PREVIEW_STREAM.to_string(), Entry::Stream(preview.to_vec()));
    }
    for (name, data) in extra_streams {
        if !root.children.contains_key(name) {
            root.children.insert(name.clone(), Entry::Stream(data.clone()));
        }
    }
    cfb::write_cfb(&root, version, Some(clsid_raw)).map_err(|e| EquationObjectError(e.0))
}

/// Build the compound file for one Formularly equation.
pub fn build_equation_object(record: &Value, options: &BuildOptions)
                             -> Result<Vec<u8>, EquationObjectError> {
    let payload = normalise_payload(record, options.render.as_ref(),
                                    options.preview.as_deref(),
                                    options.preview_kind.as_deref())?;
    let objinfo = ObjInfo { persist1: 0, cf: options.objinfo_cf, persist2: ODT_QUERIED_EMF };
    build_from_payload(&payload, options.preview.as_deref(), options.version, None, None,
                       Some(&objinfo), &BTreeMap::new(), Some(&options.progid),
                       Some(&options.clsid), Some(&options.user_type),
                       Some(&options.clipboard_format))
}

/// Build the compound file from an already-normalised payload (either the
/// embedded-object dialect or the canonical equation payload).
pub fn build_object_from_payload(payload: &Value, preview: Option<&[u8]>, version: u16,
                                 extra_streams: &BTreeMap<String, Vec<u8>>,
                                 objinfo_cf: u16) -> Result<Vec<u8>, EquationObjectError> {
    let objinfo = ObjInfo { persist1: 0, cf: objinfo_cf, persist2: ODT_QUERIED_EMF };
    build_from_payload(payload, preview, version, None, None, Some(&objinfo), extra_streams,
                       None, None, None, None)
}

/// Parse a compound file produced by [`build_equation_object`].
pub fn parse_equation_object(data: &[u8], verify_preview: bool)
                             -> Result<FormularlyObject, EquationObjectError> {
    if !cfb::is_cfb(data) {
        return oerr("not a compound file");
    }
    let container = cfb::read_cfb(data).map_err(|e| EquationObjectError(format!("malformed compound file: {e}")))?;
    let names = container.list_streams();
    if !names.iter().any(|n| n == EQUATION_STREAM) {
        return oerr(format!("compound file has no {EQUATION_STREAM:?} stream"));
    }
    let raw = container.read_stream(EQUATION_STREAM)
        .map_err(|e| EquationObjectError(e.0))?;
    let text = std::str::from_utf8(&raw)
        .map_err(|_| EquationObjectError("equation stream is not UTF-8".to_string()))?;
    let payload: Value = serde_json::from_str(text)
        .map_err(|e| EquationObjectError(format!("equation stream is not valid JSON: {e}")))?;
    let errors = validate_payload(&payload);
    if !errors.is_empty() {
        return oerr(format!("invalid equation payload: {}", errors.join("; ")));
    }
    let compobj = if names.iter().any(|n| n == COMPOBJ_STREAM) {
        let info = decode_compobj(&container.read_stream(COMPOBJ_STREAM)
            .map_err(|e| EquationObjectError(e.0))?)?;
        if !info.progid.is_empty() && info.progid != PROGID
            && !info.progid.starts_with(&format!("{PROGID}."))
        {
            return oerr(format!("unexpected ProgID {:?} in CompObj stream", info.progid));
        }
        Some(info)
    } else {
        None
    };
    let ole = if names.iter().any(|n| n == OLE_STREAM) {
        Some(decode_ole(&container.read_stream(OLE_STREAM).map_err(|e| EquationObjectError(e.0))?)?)
    } else {
        None
    };
    let objinfo = if names.iter().any(|n| n == OBJINFO_STREAM) {
        Some(decode_objinfo(&container.read_stream(OBJINFO_STREAM)
            .map_err(|e| EquationObjectError(e.0))?)?)
    } else {
        None
    };
    let preview = if names.iter().any(|n| n == PREVIEW_STREAM) {
        Some(container.read_stream(PREVIEW_STREAM).map_err(|e| EquationObjectError(e.0))?)
    } else {
        None
    };
    if verify_preview {
        if let Some(preview) = &preview {
            let expected = payload.get("render").and_then(Value::as_object)
                .and_then(|r| r.get("preview_sha256")).and_then(Value::as_str);
            if let Some(expected) = expected {
                let actual = sha256_hex(preview);
                if actual != expected {
                    return oerr("preview picture does not match render.preview_sha256");
                }
            }
        }
    }
    let mut extra_streams: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    for name in &names {
        if !CORE_STREAMS.contains(&name.as_str()) {
            let data = container.read_stream(name).map_err(|e| EquationObjectError(e.0))?;
            extra_streams.insert(name.clone(), data);
        }
    }
    Ok(FormularlyObject {
        payload,
        preview,
        compobj,
        ole,
        objinfo,
        stream_names: names,
        extra_streams,
    })
}

/// Return true when `data` is a Formularly equation compound file.
pub fn is_formularly_object(data: &[u8]) -> bool {
    parse_equation_object(data, false).is_ok()
}

/// Return a compact summary of a Formularly equation object.
pub fn probe_equation_object(data: &[u8]) -> Result<Value, EquationObjectError> {
    let obj = parse_equation_object(data, false)?;
    let render = obj.render();
    let render_value = Value::Object(render.clone());
    let mut out = Map::new();
    out.insert("id".into(), json!(obj.id()));
    out.insert("rev".into(), json!(obj.rev()));
    out.insert("kind".into(), json!(obj.kind()));
    out.insert("format".into(), obj.payload.get("format").cloned().unwrap_or(Value::Null));
    let version = payload_version(&obj.payload).map(Value::from).unwrap_or(Value::Null);
    out.insert(VERSION_FIELD.into(), version.clone());
    out.insert(VERSION_ALIAS_FIELD.into(), version);
    out.insert("progid".into(), json!(obj.progid()));
    out.insert("clsid".into(), json!(obj.clsid()));
    out.insert("source".into(), obj.payload.get("source").cloned().unwrap_or(Value::Null));
    out.insert("semantic_hash".into(),
               obj.payload.get("semantic_hash").cloned().unwrap_or(Value::Null));
    out.insert("format_hash".into(),
               obj.payload.get("format_hash").cloned().unwrap_or(Value::Null));
    out.insert("latex".into(), obj.payload.get("latex").cloned().unwrap_or(Value::Null));
    out.insert("has_ast".into(), json!(obj.payload.get("ast").map(Value::is_object).unwrap_or(false)));
    let kind = obj.preview_kind();
    out.insert("preview_kind".into(), if kind.is_empty() { Value::Null } else { json!(kind) });
    out.insert("preview_bytes".into(), json!(obj.preview.as_ref().map(|p| p.len()).unwrap_or(0)));
    out.insert("width_pt".into(), render_width_pt(&render_value).map(|v| json!(v)).unwrap_or(Value::Null));
    out.insert("height_pt".into(), render_height_pt(&render_value).map(|v| json!(v)).unwrap_or(Value::Null));
    out.insert("baseline_pt".into(), render_baseline_pt(&render_value).map(|v| json!(v)).unwrap_or(Value::Null));
    out.insert("streams".into(), json!(obj.stream_names));
    out.insert("extra_streams".into(), json!(obj.extra_streams.keys().collect::<Vec<_>>()));
    Ok(Value::Object(out))
}
