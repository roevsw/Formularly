//! The equation document carried by an embedded object.
//!
//! The document is a lossless JSON record (`format: "formularly-equation"`,
//! `version: 1`) plus the preview picture the document displays. The payload
//! is authoritative; the picture is kept consistent with the
//! `render.preview_sha256` digest recorded in the payload. Payloads written
//! by the earlier embedded-object writers used `format_version` for the same
//! version; readers accept it and normalise it to `version`.

use crate::protocol::{PreviewKind, FORMAT, FORMAT_VERSION};
use formularly_core::payload::{canonicalise_version_field, reseal_hashes};
use serde_json::{Map, Value};
use std::fmt;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

const ID_ALPHABET: &[u8; 32] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";

static ID_COUNTER: AtomicU64 = AtomicU64::new(0);

/// Problems found while parsing or validating an equation document.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DocumentError {
    NotJson(String),
    NotObject,
    Invalid(Vec<String>),
    PreviewMismatch { expected: String, actual: String },
}

impl fmt::Display for DocumentError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            DocumentError::NotJson(message) => write!(f, "not valid JSON: {message}"),
            DocumentError::NotObject => write!(f, "equation payload must be a JSON object"),
            DocumentError::Invalid(problems) => {
                write!(f, "invalid equation payload: {}", problems.join("; "))
            }
            DocumentError::PreviewMismatch { expected, actual } => write!(
                f,
                "preview picture does not match render.preview_sha256 ({actual} != {expected})"
            ),
        }
    }
}

impl std::error::Error for DocumentError {}

/// Lower-case SHA-256 hex digest of a byte slice.
pub fn sha256_hex(bytes: &[u8]) -> String {
    formularly_core::sha256_hex(bytes)
}

/// Build a 16-character identifier (`eq_` plus 12 Crockford-base32 digits)
/// from a seed.
pub fn equation_id_from_seed(seed: &[u8]) -> String {
    let digest_hex = formularly_core::sha256_hex(seed);
    let mut value = 0u64;
    for index in 0..8 {
        let byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16).unwrap_or(0);
        value = (value << 8) | u64::from(byte);
    }
    let value = value >> 4; // 60 bits
    let mut out = String::with_capacity(16);
    out.push_str("eq_");
    for index in (0..12).rev() {
        let digit = ((value >> (index * 5)) & 0x1F) as usize;
        out.push(ID_ALPHABET[digit] as char);
    }
    out
}

/// A new equation identifier: `eq_` plus 60 random-looking bits.
pub fn new_equation_id() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let counter = ID_COUNTER.fetch_add(1, Ordering::Relaxed);
    let pid = std::process::id();
    let stack = &counter as *const u64 as usize;
    let mut seed = Vec::with_capacity(48);
    seed.extend_from_slice(&nanos.to_le_bytes());
    seed.extend_from_slice(&counter.to_le_bytes());
    seed.extend_from_slice(&pid.to_le_bytes());
    seed.extend_from_slice(&stack.to_le_bytes());
    equation_id_from_seed(&seed)
}

fn is_number(value: &Value) -> Option<f64> {
    value.as_f64().filter(|n| n.is_finite())
}

fn is_non_negative_number(value: &Value) -> Option<f64> {
    is_number(value).filter(|n| *n >= 0.0)
}

fn is_non_negative_integer(value: &Value) -> bool {
    value.as_u64().is_some()
}

/// Validate an equation payload, returning every problem found.
///
/// This is the shared embedded-object validator from `formularly-core`, so
/// every reader of an equation payload applies the same rules.
pub use formularly_core::payload::validate_embedded_payload as validate_payload;

/// An equation document: canonical JSON payload plus the cached preview picture.
///
/// `preview_wmf` is an optional Windows metafile rendering of the same
/// picture. Containers that cache the classic `CF_METAFILEPICT` presentation
/// read it; the main preview stays the authoritative picture recorded in
/// `render.preview_sha256`.
#[derive(Debug, Clone, PartialEq)]
pub struct EquationDocument {
    payload: Value,
    preview: Option<Vec<u8>>,
    preview_wmf: Option<Vec<u8>>,
}

impl EquationDocument {
    /// A new blank display equation with a fresh identifier.
    pub fn blank(kind: &str) -> Self {
        let kind = if kind == "inline" { "inline" } else { "display" };
        let id = new_equation_id();
        let payload = serde_json::json!({
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "id": id,
            "rev": 1,
            "kind": kind,
            "ast": {"version": 1, "type": "math", "style": kind, "children": []},
            "latex": Value::Null,
            "source": "editor",
        });
        Self { payload, preview: None, preview_wmf: None }
    }

    /// Parse a payload JSON document without a preview picture.
    pub fn parse_json(bytes: &[u8]) -> Result<Self, DocumentError> {
        let value: Value = serde_json::from_slice(bytes)
            .map_err(|err| DocumentError::NotJson(err.to_string()))?;
        Self::from_parts(value, None, true)
    }

    /// Build a document from a payload value and optional preview bytes.
    ///
    /// When `verify_preview` is true and the payload records a
    /// `render.preview_sha256`, the picture must match that digest.
    pub fn from_parts(
        payload: Value,
        preview: Option<Vec<u8>>,
        verify_preview: bool,
    ) -> Result<Self, DocumentError> {
        if !payload.is_object() {
            return Err(DocumentError::NotObject);
        }
        let problems = validate_payload(&payload);
        if !problems.is_empty() {
            return Err(DocumentError::Invalid(problems));
        }
        let mut payload = payload;
        if canonicalise_version_field(&mut payload) {
            reseal_hashes(&mut payload);
        }
        if verify_preview {
            if let (Some(bytes), Some(expected)) = (
                preview.as_ref(),
                payload
                    .get("render")
                    .and_then(|r| r.get("preview_sha256"))
                    .and_then(Value::as_str),
            ) {
                let actual = sha256_hex(bytes);
                if actual != expected {
                    return Err(DocumentError::PreviewMismatch {
                        expected: expected.to_string(),
                        actual,
                    });
                }
            }
        }
        Ok(Self { payload, preview, preview_wmf: None })
    }

    /// Accept the JSON shapes an external caller may hand over: a full
    /// payload, an `.eqe` editor document, a bare AST or a record with `ast`.
    pub fn from_external_json(value: Value) -> Result<Self, DocumentError> {
        if !value.is_object() {
            return Err(DocumentError::NotObject);
        }
        let object = value.as_object().expect("object was checked");
        if object.get("format").and_then(Value::as_str) == Some(FORMAT) {
            return Self::from_parts(value, None, false);
        }
        let eqe = object.get("format").and_then(Value::as_str) == Some("equation-editor");
        let bare_ast = object.get("type").and_then(Value::as_str) == Some("math")
            && object.get("children").is_some();
        let record = object.get("ast").is_some() || object.get("latex").is_some();
        if !(eqe || bare_ast || record) {
            return Err(DocumentError::Invalid(vec![
                "not a formularly-equation payload, editor document or AST".to_string(),
            ]));
        }
        let ast = if bare_ast {
            value.clone()
        } else {
            object
                .get("ast")
                .cloned()
                .unwrap_or_else(|| serde_json::json!({}))
        };
        let kind = object
            .get("kind")
            .and_then(Value::as_str)
            .or_else(|| ast.get("style").and_then(Value::as_str))
            .map(|k| if k == "inline" { "inline" } else { "display" })
            .unwrap_or("display");
        let latex = object.get("latex").cloned().unwrap_or(Value::Null);
        let mut payload = serde_json::json!({
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "id": object.get("id").and_then(Value::as_str).unwrap_or(""),
            "rev": object.get("rev").and_then(Value::as_u64).unwrap_or(1).max(1),
            "kind": kind,
            "ast": ast,
            "latex": latex,
            "source": object.get("source").and_then(Value::as_str).unwrap_or("import"),
        });
        if payload.get("id").and_then(Value::as_str).unwrap_or("").is_empty() {
            payload["id"] = Value::String(new_equation_id());
        }
        let map = payload.as_object_mut().expect("object");
        for key in ["style", "numbering", "anchor", "assets", "extra", "created", "updated"] {
            if let Some(found) = object.get(key) {
                // A bare AST root carries `style` as the inline/display word,
                // not as a style object; do not copy that into the payload.
                if key == "style" && !found.is_object() {
                    continue;
                }
                map.insert(key.to_string(), found.clone());
            }
        }
        if let Some(saved) = object.get("savedAt").and_then(Value::as_str) {
            map.entry("updated").or_insert_with(|| Value::String(saved.to_string()));
        }
        if let Some(prefs) = object.get("preferences") {
            if prefs.is_object() && !map.contains_key("style") {
                map.insert("style".to_string(), prefs.clone());
            }
        }
        Self::from_parts(payload, None, false)
    }

    /// The canonical JSON text: sorted keys, compact separators, UTF-8,
    /// integral numbers without a decimal point (the same rules every
    /// Formularly carrier uses).
    pub fn canonical_json(&self) -> String {
        formularly_core::canonical_json(&self.payload)
            .unwrap_or_else(|_| serde_json::to_string(&self.payload).unwrap_or_default())
    }

    /// The canonical JSON bytes written to the `Formularly Equation` stream.
    pub fn canonical_bytes(&self) -> Vec<u8> {
        self.canonical_json().into_bytes()
    }

    pub fn payload(&self) -> &Value {
        &self.payload
    }

    pub fn preview(&self) -> Option<&[u8]> {
        self.preview.as_deref()
    }

    /// The Windows metafile rendering of the preview picture, when one is
    /// stored next to it.
    pub fn wmf_preview(&self) -> Option<&[u8]> {
        self.preview_wmf.as_deref()
    }

    /// Record the Windows metafile rendering that matches the preview picture.
    pub fn set_wmf_preview(&mut self, preview: Option<Vec<u8>>) {
        self.preview_wmf = preview.filter(|bytes| !bytes.is_empty());
    }

    /// Forget a stored Windows metafile rendering; used when the picture or
    /// the equation changes without a matching metafile.
    pub fn clear_wmf_preview(&mut self) {
        self.preview_wmf = None;
    }

    pub fn id(&self) -> &str {
        self.payload.get("id").and_then(Value::as_str).unwrap_or("")
    }

    pub fn rev(&self) -> u64 {
        self.payload.get("rev").and_then(Value::as_u64).unwrap_or(1).max(1)
    }

    pub fn kind(&self) -> &str {
        self.payload
            .get("kind")
            .and_then(Value::as_str)
            .unwrap_or("display")
    }

    pub fn latex(&self) -> Option<&str> {
        self.payload.get("latex").and_then(Value::as_str)
    }

    /// Text used for the clipboard text flavours (`CF_UNICODETEXT`, `CF_TEXT`,
    /// `LaTeX`): the LaTeX source, or the empty string when none is recorded.
    pub fn latex_text(&self) -> String {
        self.latex().unwrap_or("").to_string()
    }

    pub fn ast(&self) -> Option<&Value> {
        self.payload.get("ast")
    }

    pub fn render(&self) -> Option<&Map<String, Value>> {
        self.payload.get("render").and_then(Value::as_object)
    }

    fn render_number(&self, key: &str) -> Option<f64> {
        self.render().and_then(|r| r.get(key)).and_then(is_non_negative_number)
    }

    /// Displayed picture width in points.
    pub fn width_pt(&self) -> Option<f64> {
        self.render_number("width_pt")
    }

    /// Displayed picture height in points.
    pub fn height_pt(&self) -> Option<f64> {
        self.render_number("height_pt")
    }

    /// Distance in points from the bottom of the picture to the text baseline.
    ///
    /// Reads `baseline_pt`, `depth_pt`, `height_pt - baseline_from_top_pt` or
    /// `-position_halfpoints / 2`, in that order.
    pub fn baseline_pt(&self) -> Option<f64> {
        let render = self.render()?;
        for key in ["baseline_pt", "depth_pt"] {
            if let Some(value) = render.get(key).and_then(is_non_negative_number) {
                return Some(value);
            }
        }
        if let (Some(height), Some(top)) = (
            render.get("height_pt").and_then(is_non_negative_number),
            render.get("baseline_from_top_pt").and_then(is_non_negative_number),
        ) {
            return Some((height - top).max(0.0));
        }
        if let Some(position) = render.get("position_halfpoints").and_then(Value::as_f64) {
            if position <= 0.0 {
                return Some(-position / 2.0);
            }
        }
        None
    }

    /// The picture kind, from `render.preview` or the leading bytes.
    pub fn preview_kind(&self) -> Option<PreviewKind> {
        if let Some(kind) = self
            .render()
            .and_then(|r| r.get("preview"))
            .and_then(Value::as_str)
            .and_then(PreviewKind::from_name)
        {
            return Some(kind);
        }
        self.preview.as_ref().map(|bytes| PreviewKind::sniff(bytes))
    }

    /// Replace the preview picture and keep the render digest in sync.
    pub fn set_preview(&mut self, preview: Option<Vec<u8>>) {
        self.preview = preview;
        let map = self
            .payload
            .as_object_mut()
            .expect("equation payload is always an object");
        let render_entry = map
            .entry("render".to_string())
            .or_insert_with(|| Value::Object(Map::new()));
        if !render_entry.is_object() {
            *render_entry = Value::Object(Map::new());
        }
        let render = render_entry.as_object_mut().expect("render object");
        if self.preview.is_none() {
            self.preview_wmf = None;
        }
        match self.preview.as_ref() {
            Some(bytes) => {
                render.insert(
                    "preview".to_string(),
                    Value::String(PreviewKind::sniff(bytes).as_str().to_string()),
                );
                render.insert(
                    "preview_sha256".to_string(),
                    Value::String(sha256_hex(bytes)),
                );
                render.insert(
                    "preview_bytes".to_string(),
                    Value::Number(serde_json::Number::from(bytes.len() as u64)),
                );
            }
            None => {
                render.remove("preview");
                render.remove("preview_sha256");
                render.remove("preview_bytes");
            }
        }
        if render.is_empty() {
            map.remove("render");
        }
        reseal_hashes(&mut self.payload);
    }

    /// Re-apply the current preview picture so the `render` preview fields
    /// (kind, digest and byte count) match the stored bytes.
    pub fn sync_preview_metadata(&mut self) {
        let preview = self.preview.clone();
        self.set_preview(preview);
    }

    /// Apply an edited equation returned by the editor: the object keeps its
    /// identity, the revision advances, metadata missing from the update is
    /// carried over and the preview picture stays consistent.
    pub fn apply_update(
        &mut self,
        payload: Value,
        preview: Option<Vec<u8>>,
    ) -> Result<(), DocumentError> {
        let problems = validate_payload(&payload);
        if !problems.is_empty() {
            return Err(DocumentError::Invalid(problems));
        }
        let mut updated = payload;
        canonicalise_version_field(&mut updated);
        let current_id = self.id().to_string();
        let current_rev = self.rev();
        let map = updated.as_object_mut().expect("validated object");
        if !current_id.is_empty() {
            map.insert("id".to_string(), Value::String(current_id));
        }
        let incoming_rev = map.get("rev").and_then(Value::as_u64).unwrap_or(0);
        let next_rev = std::cmp::max(incoming_rev, current_rev + 1);
        map.insert("rev".to_string(), Value::Number(serde_json::Number::from(next_rev)));
        if let Some(current) = self.payload.as_object() {
            for key in ["created", "source", "anchor", "assets", "extra", "style", "numbering"] {
                if !map.contains_key(key) {
                    if let Some(value) = current.get(key) {
                        map.insert(key.to_string(), value.clone());
                    }
                }
            }
        }
        let preview_replaced = preview.is_some();
        let next_preview = match preview {
            Some(bytes) => Some(bytes),
            None => self.preview.clone(),
        };
        let next_wmf = if preview_replaced { None } else { self.preview_wmf.clone() };
        let mut document = EquationDocument {
            payload: updated,
            preview: next_preview,
            preview_wmf: next_wmf,
        };
        if document.preview.is_some() {
            let bytes = document.preview.clone();
            document.set_preview(bytes);
        } else {
            document.set_preview(None);
        }
        *self = document;
        Ok(())
    }

    /// Record a LaTeX string pushed through a text clipboard format so the
    /// editor can parse it the next time the equation is opened.
    pub fn set_pending_latex(&mut self, latex: &str) {
        let map = self.payload.as_object_mut().expect("equation payload");
        let extra = map
            .entry("extra".to_string())
            .or_insert_with(|| Value::Object(Map::new()));
        if !extra.is_object() {
            *extra = Value::Object(Map::new());
        }
        extra
            .as_object_mut()
            .expect("extra object")
            .insert("pendingLatex".to_string(), Value::String(latex.to_string()));
    }

    pub fn take_pending_latex(&mut self) -> Option<String> {
        let map = self.payload.as_object_mut()?;
        let extra = map.get_mut("extra")?.as_object_mut()?;
        let value = extra.remove("pendingLatex")?;
        if extra.is_empty() {
            map.remove("extra");
        }
        value.as_str().map(|s| s.to_string())
    }
}

/// Displayed size in points implied by a preview picture, used when the
/// payload carries no render measurements.
///
/// Reads the placeable WMF header bounds (1/32 pt units), the EMF frame
/// rectangle (0.01 mm), PNG pixels with an optional `pHYs` resolution, BMP
/// pixels and GIF screen size. Raster pictures default to 96 dpi.
pub fn preview_extent_pt(data: &[u8]) -> Option<(f64, f64)> {
    match PreviewKind::sniff(data) {
        PreviewKind::Wmf => {
            if data.len() >= 22 && data[0..4] == [0xD7, 0xCD, 0xC6, 0x9A] {
                let left = i16::from_le_bytes([data[6], data[7]]) as f64;
                let top = i16::from_le_bytes([data[8], data[9]]) as f64;
                let right = i16::from_le_bytes([data[10], data[11]]) as f64;
                let bottom = i16::from_le_bytes([data[12], data[13]]) as f64;
                let width = (right - left).abs() / 32.0;
                let height = (bottom - top).abs() / 32.0;
                if width > 0.0 && height > 0.0 {
                    return Some((width, height));
                }
            }
            None
        }
        PreviewKind::Emf => {
            if data.len() >= 40 {
                let left = i32::from_le_bytes([data[24], data[25], data[26], data[27]]) as f64;
                let top = i32::from_le_bytes([data[28], data[29], data[30], data[31]]) as f64;
                let right = i32::from_le_bytes([data[32], data[33], data[34], data[35]]) as f64;
                let bottom = i32::from_le_bytes([data[36], data[37], data[38], data[39]]) as f64;
                let width = (right - left).abs() * 72.0 / 2540.0;
                let height = (bottom - top).abs() * 72.0 / 2540.0;
                if width > 0.0 && height > 0.0 {
                    return Some((width, height));
                }
            }
            None
        }
        PreviewKind::Png => {
            if data.len() < 24 {
                return None;
            }
            let width = u32::from_be_bytes([data[16], data[17], data[18], data[19]]) as f64;
            let height = u32::from_be_bytes([data[20], data[21], data[22], data[23]]) as f64;
            if width <= 0.0 || height <= 0.0 {
                return None;
            }
            let mut dpi_x = 96.0;
            let mut offset = 8usize;
            while offset + 12 <= data.len() {
                let length = u32::from_be_bytes([
                    data[offset],
                    data[offset + 1],
                    data[offset + 2],
                    data[offset + 3],
                ]) as usize;
                let kind = &data[offset + 4..offset + 8];
                if kind == b"pHYs" && length == 9 && offset + 8 + 9 <= data.len() {
                    let ppu_x = u32::from_be_bytes([
                        data[offset + 8],
                        data[offset + 9],
                        data[offset + 10],
                        data[offset + 11],
                    ]);
                    let unit = data[offset + 16];
                    if unit == 1 && ppu_x > 0 {
                        dpi_x = ppu_x as f64 * 0.0254;
                    }
                    break;
                }
                if kind == b"IDAT" || kind == b"IEND" {
                    break;
                }
                offset = offset.saturating_add(12 + length);
            }
            if dpi_x <= 0.0 {
                dpi_x = 96.0;
            }
            Some((width * 72.0 / dpi_x, height * 72.0 / dpi_x))
        }
        PreviewKind::Bmp => {
            if data.len() >= 26 {
                let width = i32::from_le_bytes([data[18], data[19], data[20], data[21]]).unsigned_abs() as f64;
                let height = i32::from_le_bytes([data[22], data[23], data[24], data[25]]).unsigned_abs() as f64;
                if width > 0.0 && height > 0.0 {
                    return Some((width * 0.75, height * 0.75));
                }
            }
            None
        }
        PreviewKind::Gif => {
            if data.len() >= 10 {
                let width = u16::from_le_bytes([data[6], data[7]]) as f64;
                let height = u16::from_le_bytes([data[8], data[9]]) as f64;
                if width > 0.0 && height > 0.0 {
                    return Some((width * 0.75, height * 0.75));
                }
            }
            None
        }
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample_payload() -> Value {
        json!({
            "format": "formularly-equation",
            "format_version": 1,
            "id": "eq_0123456789AB",
            "rev": 3,
            "kind": "inline",
            "ast": {"version": 1, "type": "math", "style": "inline", "children": []},
            "latex": "x = \\frac{1}{2}",
            "source": "editor",
            "render": {"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0},
        })
    }

    #[test]
    fn parses_and_canonicalises_a_payload() {
        let doc = EquationDocument::from_parts(sample_payload(), None, true).unwrap();
        let text = doc.canonical_json();
        assert!(!text.contains("\": "), "compact separators: {text}");
        assert!(!text.contains("\", \""), "compact separators: {text}");
        assert!(text.starts_with(r#"{"ast":{"#));
        assert_eq!(doc.id(), "eq_0123456789AB");
        assert_eq!(doc.rev(), 3);
        assert_eq!(doc.kind(), "inline");
        assert_eq!(doc.latex(), Some("x = \\frac{1}{2}"));
        assert_eq!(doc.width_pt(), Some(96.3));
        assert_eq!(doc.height_pt(), Some(34.6));
        assert_eq!(doc.baseline_pt(), Some(12.0));
        assert_eq!(doc.preview_kind(), None);
        // Round-trip through bytes.
        let parsed = EquationDocument::parse_json(&doc.canonical_bytes()).unwrap();
        assert_eq!(parsed.canonical_json(), text);
    }

    #[test]
    fn keys_are_sorted_and_unicode_is_literal() {
        let mut payload = sample_payload();
        payload["latex"] = json!("α + β");
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        let text = doc.canonical_json();
        assert!(text.contains("\"α + β\""));
        let z = text.find("\"rev\"").unwrap();
        let a = text.find("\"ast\"").unwrap();
        assert!(a < z);
    }

    #[test]
    fn validation_reports_each_bad_field() {
        let bad = json!({
            "format": "other",
            "format_version": 2,
            "id": "",
            "rev": 0,
            "kind": "sideways",
            "ast": [],
            "latex": 5,
            "style": "bold",
            "numbering": "one",
            "render": {"width_pt": -1, "height_pt": 10, "baseline_pt": 12, "depth_pt": 9, "preview_bytes": -3},
        });
        let problems = validate_payload(&bad);
        let joined = problems.join("\n");
        for needle in [
            "format must be",
            "version must be 1",
            "id must be a non-empty string",
            "rev must be a positive integer",
            "kind must be 'inline' or 'display'",
            "ast must be an object",
            "latex must be a string or null",
            "style must be an object",
            "numbering must be an object or null",
            "render.width_pt must be a finite non-negative number",
            "render.baseline_pt and render.depth_pt disagree",
            "render.preview_bytes must be a non-negative integer",
        ] {
            assert!(joined.contains(needle), "missing: {needle} in {joined}");
        }
        assert!(problems.len() >= 10);
        assert_eq!(validate_payload(&json!([])), vec!["payload must be a JSON object"]);
    }

    #[test]
    fn preview_digest_is_tracked_and_verified() {
        let mut doc = EquationDocument::from_parts(sample_payload(), None, true).unwrap();
        let png = b"\x89PNG\r\n\x1a\npreview-bytes".to_vec();
        doc.set_preview(Some(png.clone()));
        let render = doc.render().unwrap();
        assert_eq!(render.get("preview").unwrap(), "png");
        assert_eq!(
            render.get("preview_sha256").unwrap(),
            &Value::String(sha256_hex(&png))
        );
        assert_eq!(render.get("preview_bytes").unwrap(), &json!(png.len() as u64));
        // A matching preview verifies.
        assert!(EquationDocument::from_parts(doc.payload().clone(), Some(png.clone()), true).is_ok());
        // A mismatch is reported.
        let err = EquationDocument::from_parts(doc.payload().clone(), Some(b"other".to_vec()), true)
            .unwrap_err();
        assert!(matches!(err, DocumentError::PreviewMismatch { .. }));
        // Removing the preview clears the render fields.
        doc.set_preview(None);
        let render = doc.render().unwrap();
        assert!(render.get("preview").is_none());
        assert!(render.get("preview_sha256").is_none());
        assert!(render.get("preview_bytes").is_none());
    }

    #[test]
    fn baseline_reads_each_documented_form() {
        let mut payload = sample_payload();
        payload["render"] = json!({"height_pt": 30.0, "baseline_from_top_pt": 18.0});
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        assert_eq!(doc.baseline_pt(), Some(12.0));

        let mut payload = sample_payload();
        payload["render"] = json!({"height_pt": 30.0, "depth_pt": 7.5});
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        assert_eq!(doc.baseline_pt(), Some(7.5));

        let mut payload = sample_payload();
        payload["render"] = json!({"position_halfpoints": -24});
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        assert_eq!(doc.baseline_pt(), Some(12.0));

        let mut payload = sample_payload();
        payload.as_object_mut().unwrap().remove("render");
        let doc = EquationDocument::from_parts(payload, None, false).unwrap();
        assert_eq!(doc.baseline_pt(), None);
        assert_eq!(doc.width_pt(), None);
    }

    #[test]
    fn update_keeps_identity_and_advances_revision() {
        let mut doc = EquationDocument::from_parts(sample_payload(), None, false).unwrap();
        let mut update = sample_payload();
        update["id"] = json!("eq_SOMETHINGELSE");
        update["rev"] = json!(3);
        update["latex"] = json!("y = 1");
        update.as_object_mut().unwrap().remove("created");
        doc.apply_update(update, None).unwrap();
        assert_eq!(doc.id(), "eq_0123456789AB");
        assert_eq!(doc.rev(), 4);
        assert_eq!(doc.latex(), Some("y = 1"));
        // Already-used revision values are respected when higher.
        let mut update = sample_payload();
        update["rev"] = json!(9);
        doc.apply_update(update, None).unwrap();
        assert_eq!(doc.rev(), 9);
        // Invalid updates are refused and leave the document untouched.
        let before = doc.clone();
        assert!(doc.apply_update(json!({"format": "wrong"}), None).is_err());
        assert_eq!(doc, before);
    }

    #[test]
    fn update_replaces_the_preview_when_given() {
        let mut doc = EquationDocument::from_parts(sample_payload(), None, false).unwrap();
        let picture = vec![0xD7, 0xCD, 0xC6, 0x9A, 1, 2, 3];
        let mut update = sample_payload();
        update["render"] = json!({"width_pt": 10.0, "height_pt": 5.0, "baseline_pt": 2.0});
        doc.apply_update(update, Some(picture.clone())).unwrap();
        assert_eq!(doc.preview(), Some(picture.as_slice()));
        assert_eq!(doc.preview_kind(), Some(PreviewKind::Wmf));
        assert_eq!(
            doc.render().unwrap().get("preview_sha256").unwrap(),
            &Value::String(sha256_hex(&picture))
        );
    }

    #[test]
    fn external_json_accepts_payload_eqe_ast_and_record() {
        let full = EquationDocument::from_external_json(sample_payload()).unwrap();
        assert_eq!(full.id(), "eq_0123456789AB");

        let eqe = json!({
            "format": "equation-editor",
            "version": 1,
            "title": "Quadratic",
            "latex": "x^2",
            "ast": {"version": 1, "type": "math", "style": "display", "children": []},
            "preferences": {"font_size": 12},
            "savedAt": "2026-01-01T00:00:00Z",
        });
        let doc = EquationDocument::from_external_json(eqe).unwrap();
        assert!(doc.id().starts_with("eq_"));
        assert_eq!(doc.kind(), "display");
        assert_eq!(doc.latex(), Some("x^2"));
        assert_eq!(doc.payload()["style"], json!({"font_size": 12}));

        let ast = json!({"version": 1, "type": "math", "style": "inline", "children": []});
        let doc = EquationDocument::from_external_json(ast).unwrap();
        assert_eq!(doc.kind(), "inline");

        let record = json!({"ast": {"type": "math", "children": []}, "latex": "z"});
        let doc = EquationDocument::from_external_json(record).unwrap();
        assert_eq!(doc.latex(), Some("z"));
        assert_eq!(doc.rev(), 1);

        assert!(EquationDocument::from_external_json(json!({"hello": 1})).is_err());
        assert!(EquationDocument::from_external_json(json!("text")).is_err());
    }

    #[test]
    fn sync_preview_metadata_rewrites_a_stale_digest() {
        let mut payload = sample_payload();
        payload["render"]["preview_sha256"] = json!("0".repeat(64));
        let preview = b"\x89PNG\r\n\x1a\nfresh".to_vec();
        let mut doc = EquationDocument::from_parts(payload, Some(preview.clone()), false).unwrap();
        doc.sync_preview_metadata();
        assert_eq!(
            doc.render().unwrap().get("preview_sha256").unwrap(),
            &Value::String(sha256_hex(&preview))
        );
        assert_eq!(doc.render().unwrap().get("preview").unwrap(), "png");
        assert_eq!(doc.render().unwrap().get("preview_bytes").unwrap(), &json!(preview.len() as u64));
        // Without a picture the render stays without preview fields.
        let mut bare = EquationDocument::from_parts(sample_payload(), None, false).unwrap();
        bare.sync_preview_metadata();
        assert!(bare.render().unwrap().get("preview_sha256").is_none());
    }

    #[test]
    fn pending_latex_is_stored_in_extra() {
        let mut doc = EquationDocument::blank("display");
        assert_eq!(doc.take_pending_latex(), None);
        doc.set_pending_latex("\\frac{a}{b}");
        assert_eq!(doc.payload()["extra"]["pendingLatex"], json!("\\frac{a}{b}"));
        assert_eq!(doc.take_pending_latex().as_deref(), Some("\\frac{a}{b}"));
        assert!(doc.payload().get("extra").is_none());
    }

    #[test]
    fn identifiers_use_the_crockford_alphabet() {
        let first = new_equation_id();
        let second = new_equation_id();
        assert_ne!(first, second);
        assert_eq!(first.len(), 15);
        assert_eq!(first, format!("eq_{}", &first[3..]));
        assert!(first[3..].chars().all(|c| ID_ALPHABET.contains(&(c as u8))));
        assert_eq!(equation_id_from_seed(b"abc"), equation_id_from_seed(b"abc"));
        assert_ne!(equation_id_from_seed(b"abc"), equation_id_from_seed(b"abd"));
    }

    #[test]
    fn preview_extent_reads_metafile_and_raster_headers() {
        // Placeable WMF header: bounds 3072 x 1120 units at 1/32 pt -> 96 x 35 pt.
        let mut wmf = vec![0xD7, 0xCD, 0xC6, 0x9A, 0, 0];
        wmf.extend_from_slice(&0i16.to_le_bytes()); // left
        wmf.extend_from_slice(&0i16.to_le_bytes()); // top
        wmf.extend_from_slice(&3072i16.to_le_bytes()); // right
        wmf.extend_from_slice(&1120i16.to_le_bytes()); // bottom
        wmf.extend_from_slice(&1440u16.to_le_bytes()); // inch
        wmf.extend_from_slice(&[0u8; 4]); // reserved
        wmf.extend_from_slice(&[0u8; 2]); // checksum
        assert_eq!(preview_extent_pt(&wmf), Some((96.0, 35.0)));

        // EMF frame rectangle in 0.01 mm: 3387 x 1235 -> 96 x 35 pt.
        let mut emf = vec![0u8; 88];
        emf[0] = 1;
        emf[40..44].copy_from_slice(b" EMF");
        emf[24..28].copy_from_slice(&0i32.to_le_bytes());
        emf[28..32].copy_from_slice(&0i32.to_le_bytes());
        emf[32..36].copy_from_slice(&3387i32.to_le_bytes());
        emf[36..40].copy_from_slice(&1235i32.to_le_bytes());
        let (w, h) = preview_extent_pt(&emf).unwrap();
        assert!((w - 96.0).abs() < 0.05 && (h - 35.0).abs() < 0.05);

        // PNG: 128 x 64 pixels at 96 dpi -> 96 x 48 pt.
        let mut png = b"\x89PNG\r\n\x1a\n".to_vec();
        png.extend_from_slice(&13u32.to_be_bytes());
        png.extend_from_slice(b"IHDR");
        png.extend_from_slice(&128u32.to_be_bytes());
        png.extend_from_slice(&64u32.to_be_bytes());
        png.extend_from_slice(&[8, 6, 0, 0, 0]);
        png.extend_from_slice(&[0, 0, 0, 0]);
        png.extend_from_slice(&9u32.to_be_bytes());
        png.extend_from_slice(b"pHYs");
        png.extend_from_slice(&3780u32.to_be_bytes());
        png.extend_from_slice(&3780u32.to_be_bytes());
        png.push(1);
        png.extend_from_slice(&[0, 0, 0, 0]);
        let (w, h) = preview_extent_pt(&png).unwrap();
        assert!((w - 96.0).abs() < 0.05 && (h - 48.0).abs() < 0.05);

        // GIF screen size 32 x 16 -> 24 x 12 pt at 96 dpi.
        let mut gif = b"GIF89a".to_vec();
        gif.extend_from_slice(&32u16.to_le_bytes());
        gif.extend_from_slice(&16u16.to_le_bytes());
        assert_eq!(preview_extent_pt(&gif), Some((24.0, 12.0)));
        assert_eq!(preview_extent_pt(b"not a picture"), None);
    }

    #[test]
    fn blank_document_is_valid_and_round_trips() {
        let doc = EquationDocument::blank("inline");
        assert_eq!(doc.kind(), "inline");
        assert_eq!(doc.rev(), 1);
        assert_eq!(validate_payload(doc.payload()), Vec::<String>::new());
        let reparsed = EquationDocument::parse_json(&doc.canonical_bytes()).unwrap();
        assert_eq!(reparsed.id(), doc.id());
    }

    #[test]
    fn wmf_preview_is_kept_by_preview_sync_and_dropped_when_the_picture_changes() {
        let payload = sample_payload();
        let emf = vec![
            1u8, 0, 0, 0, 108, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, b' ', b'E', b'M', b'F',
        ];
        let wmf = b"\xD7\xCD\xC6\x9Awmf-preview".to_vec();
        let mut doc = EquationDocument::from_parts(payload, Some(emf.clone()), false).unwrap();
        assert!(doc.wmf_preview().is_none());
        doc.set_wmf_preview(Some(wmf.clone()));
        assert_eq!(doc.wmf_preview(), Some(wmf.as_slice()));
        // Re-syncing the preview metadata keeps both pictures.
        doc.sync_preview_metadata();
        assert_eq!(doc.preview(), Some(emf.as_slice()));
        assert_eq!(doc.wmf_preview(), Some(wmf.as_slice()));
        // An update that carries a new main picture drops the stale metafile.
        let updated = doc.payload().clone();
        doc.apply_update(updated.clone(), Some(emf.clone())).unwrap();
        assert!(doc.wmf_preview().is_none());
        // An update without a picture keeps both.
        doc.set_wmf_preview(Some(wmf.clone()));
        doc.apply_update(updated, None).unwrap();
        assert_eq!(doc.wmf_preview(), Some(wmf.as_slice()));
        // Clearing the picture also clears the metafile.
        doc.set_preview(None);
        assert!(doc.wmf_preview().is_none());
        // An empty metafile is treated as absent.
        doc.set_wmf_preview(Some(Vec::new()));
        assert!(doc.wmf_preview().is_none());
    }
}
