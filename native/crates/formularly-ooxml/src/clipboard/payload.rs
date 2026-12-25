//! The canonical Formularly equation payload used on the clipboard.
//!
//! Every clipboard flavour is a view of one of these payloads.  The JSON form
//! is canonical (sorted keys, compact separators, UTF-8) so two programs that
//! hold the same equation produce identical bytes and the same content hash.
//!
//! `size.baseline` is the distance in points from the bottom edge of the
//! rendered picture to the text baseline, i.e. how far an inline picture has
//! to be lowered to sit on the baseline.  Unknown top-level keys are preserved
//! and written back unchanged.

use std::collections::BTreeMap;
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

use crate::guard::canonical::{py_float_repr, sha256_hex};

pub const FORMAT: &str = "formularly-equation";
pub const VERSION: i64 = 1;
pub const MIME: &str = "application/x-formularly-equation+json";
pub const EDITOR_MIME: &str = "application/x-equation-editor+json";
pub const KINDS: [&str; 2] = ["inline", "display"];

const ID_ALPHABET: &[u8; 32] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const KNOWN_KEYS: [&str; 15] = [
    "format", "version", "id", "rev", "kind", "ast", "latex", "sha256", "size", "source",
    "created", "updated", "style", "numbering", "metadata",
];

#[derive(Debug, Clone, PartialEq)]
pub struct PayloadError {
    pub message: String,
    pub issues: Vec<Value>,
}

impl PayloadError {
    pub fn new(message: impl Into<String>) -> Self {
        Self { message: message.into(), issues: Vec::new() }
    }

    pub fn with_issues(message: impl Into<String>, issues: Vec<Value>) -> Self {
        Self { message: message.into(), issues }
    }
}

impl std::fmt::Display for PayloadError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for PayloadError {}

fn fmt_issue(code: &str, path: &str, message: &str) -> Value {
    json!({"code": code, "path": path, "message": message})
}

fn random_bytes(n: usize) -> Vec<u8> {
    let mut out = vec![0u8; n];
    let _ = getrandom::getrandom(&mut out);
    out
}

/// Current UTC time as `YYYY-MM-DDTHH:MM:SSZ`.
pub fn utcnow() -> String {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = seconds.div_euclid(86_400);
    let rem = seconds.rem_euclid(86_400);
    let (hour, minute, second) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    // Civil date from days since 1970-01-01 (Howard Hinnant's algorithm).
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", year, m, d, hour, minute, second)
}

/// A new stable, URL-safe equation id: `eq_` plus 12 Crockford characters.
pub fn new_equation_id() -> String {
    let bytes = random_bytes(12);
    let mut out = String::from("eq_");
    for b in bytes {
        out.push(ID_ALPHABET[(b as usize) % 32] as char);
    }
    out
}

pub fn is_valid_id(value: &Value) -> bool {
    let Some(text) = value.as_str() else { return false };
    let bytes = text.as_bytes();
    if bytes.is_empty() || bytes.len() > 64 {
        return false;
    }
    if !bytes[0].is_ascii_alphanumeric() {
        return false;
    }
    bytes.iter().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b':' | b'-'))
}

fn is_hex64(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_hexdigit())
}

fn normalise_numbers(value: &Value) -> Result<Value, String> {
    match value {
        Value::Null | Value::Bool(_) | Value::String(_) => Ok(value.clone()),
        Value::Number(number) => {
            if let Some(i) = number.as_i64() {
                return Ok(Value::from(i));
            }
            if let Some(u) = number.as_u64() {
                return Ok(Value::from(u));
            }
            let f = number.as_f64().ok_or_else(|| "invalid number".to_string())?;
            if !f.is_finite() {
                return Err("non-finite number in equation payload".to_string());
            }
            if f.fract() == 0.0 && f.abs() < 9.0e15 {
                return Ok(Value::from(f as i64));
            }
            Ok(Value::from(f))
        }
        Value::Array(items) => {
            let mut out = Vec::with_capacity(items.len());
            for item in items {
                out.push(normalise_numbers(item)?);
            }
            Ok(Value::Array(out))
        }
        Value::Object(map) => {
            let mut out = Map::new();
            for (key, item) in map {
                out.insert(key.clone(), normalise_numbers(item)?);
            }
            Ok(Value::Object(out))
        }
    }
}

fn python_number(number: &serde_json::Number) -> String {
    if let Some(i) = number.as_i64() {
        return i.to_string();
    }
    if let Some(u) = number.as_u64() {
        return u.to_string();
    }
    py_float_repr(number.as_f64().unwrap_or(f64::NAN))
}

fn compact_json(value: &Value) -> String {
    match value {
        Value::Null => "null".to_string(),
        Value::Bool(true) => "true".to_string(),
        Value::Bool(false) => "false".to_string(),
        Value::Number(number) => python_number(number),
        Value::String(text) => serde_json::to_string(text).unwrap_or_else(|_| "\"\"".to_string()),
        Value::Array(items) => format!("[{}]", items.iter().map(compact_json).collect::<Vec<_>>().join(",")),
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let parts: Vec<String> = keys
                .iter()
                .map(|key| {
                    format!(
                        "{}:{}",
                        serde_json::to_string(key).unwrap_or_else(|_| "\"\"".to_string()),
                        compact_json(&map[*key])
                    )
                })
                .collect();
            format!("{{{}}}", parts.join(","))
        }
    }
}

/// Deterministic compact JSON (sorted keys, UTF-8 friendly, no NaN).
pub fn canonical_json(value: &Value) -> Result<String, String> {
    Ok(compact_json(&normalise_numbers(value)?))
}

pub fn canonical_json_bytes(value: &Value) -> Result<Vec<u8>, String> {
    Ok(canonical_json(value)?.into_bytes())
}

/// SHA-256 over the semantic content (AST + inline/display kind).
pub fn content_hash(ast: &Value, kind: &str) -> String {
    let kind = if KINDS.contains(&kind) { kind } else { "display" };
    let body = json!({"ast": ast, "kind": kind});
    match canonical_json_bytes(&body) {
        Ok(bytes) => sha256_hex(&bytes),
        Err(_) => String::new(),
    }
}

/// Normalise a rendered-size record; returns `None` when it is unusable.
pub fn normalise_size(size: Option<&Value>, issues: &mut Vec<Value>) -> Option<Value> {
    let size = size?;
    let map = match size {
        Value::Object(map) => map,
        _ => {
            issues.push(fmt_issue("bad_size", "size", "size must be an object"));
            return None;
        }
    };
    let mut values: BTreeMap<String, &Value> = BTreeMap::new();
    for (key, value) in map {
        let canonical = match key.to_lowercase().as_str() {
            "width" | "w" => "width",
            "height" | "h" => "height",
            "baseline" | "depth" | "drop" => "baseline",
            "unit" | "units" => "unit",
            _ => continue,
        };
        values.insert(canonical.to_string(), value);
    }
    let number = |value: &Value| -> Option<f64> {
        match value {
            Value::Number(n) => n.as_f64().filter(|f| f.is_finite()),
            _ => None,
        }
    };
    let mut out = Map::new();
    for field in ["width", "height"] {
        let Some(raw) = values.get(field) else {
            issues.push(fmt_issue("bad_size", &format!("size.{}", field), &format!("{} must be a non-negative number", field)));
            return None;
        };
        let Some(value) = number(raw) else {
            issues.push(fmt_issue("bad_size", &format!("size.{}", field), &format!("{} must be a non-negative number", field)));
            return None;
        };
        if value < 0.0 {
            issues.push(fmt_issue("bad_size", &format!("size.{}", field), &format!("{} must be a non-negative number", field)));
            return None;
        }
        out.insert(field.to_string(), normalise_numbers(raw).unwrap_or((*raw).clone()));
    }
    let height = out.get("height").and_then(|v| v.as_f64()).unwrap_or(0.0);
    let mut baseline = values.get("baseline").map(|v| (*v).clone()).unwrap_or_else(|| json!(0));
    let baseline_value = number(&baseline);
    match baseline_value {
        Some(value) if value >= 0.0 => {}
        _ => {
            issues.push(fmt_issue("bad_size", "size.baseline", "baseline must be a non-negative number"));
            baseline = json!(0);
        }
    }
    let baseline_number = number(&baseline).unwrap_or(0.0);
    if baseline_number > height + 0.01 {
        issues.push(fmt_issue(
            "baseline_exceeds_height",
            "size.baseline",
            "baseline is larger than the picture height",
        ));
    }
    out.insert("baseline".into(), normalise_numbers(&baseline).unwrap_or(baseline));
    let unit = values.get("unit").and_then(|v| v.as_str()).unwrap_or("pt");
    if unit != "pt" {
        issues.push(fmt_issue("bad_unit", "size.unit", "size unit must be pt"));
    }
    out.insert("unit".into(), Value::from("pt"));
    Some(Value::Object(out))
}

/// One lossless Formularly equation, independent of any clipboard flavour.
#[derive(Debug, Clone, PartialEq)]
pub struct EquationPayload {
    pub id: String,
    pub rev: i64,
    pub kind: String,
    pub ast: Value,
    pub latex: Option<String>,
    pub size: Option<Value>,
    pub sha256: String,
    pub source: String,
    pub created: String,
    pub updated: String,
    pub style: Value,
    pub numbering: Option<Value>,
    pub metadata: Value,
    pub extra: Map<String, Value>,
}

impl EquationPayload {
    pub fn kind_from_ast(ast: &Value) -> String {
        match ast.get("style").and_then(|v| v.as_str()) {
            Some(style) if KINDS.contains(&style) => style.to_string(),
            _ => "display".to_string(),
        }
    }

    pub fn create(ast: &Value) -> Result<Self, PayloadError> {
        if !ast.is_object() {
            return Err(PayloadError::new("an equation payload needs an AST object"));
        }
        let kind = Self::kind_from_ast(ast);
        let now = utcnow();
        Ok(Self {
            id: new_equation_id(),
            rev: 1,
            sha256: content_hash(ast, &kind),
            kind,
            ast: ast.clone(),
            latex: None,
            size: None,
            source: "editor".to_string(),
            created: now.clone(),
            updated: now,
            style: json!({}),
            numbering: None,
            metadata: json!({}),
            extra: Map::new(),
        })
    }

    pub fn from_json(text: &str, strict: bool) -> Result<Self, PayloadError> {
        let raw = text.strip_prefix('\u{feff}').unwrap_or(text);
        if raw.trim().is_empty() {
            return Err(PayloadError::new("empty equation payload"));
        }
        let data: Value = serde_json::from_str(raw.trim())
            .map_err(|err| PayloadError::new(format!("equation payload is not valid JSON: {}", err)))?;
        Self::from_dict(&data, strict, true)
    }

    pub fn from_bytes(bytes: &[u8], strict: bool) -> Result<Self, PayloadError> {
        let raw = bytes.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(bytes);
        let text = std::str::from_utf8(raw).map_err(|_| PayloadError::new("equation payload is not UTF-8"))?;
        Self::from_json(text, strict)
    }

    pub fn from_dict(data: &Value, strict: bool, repair_hash: bool) -> Result<Self, PayloadError> {
        let map = data
            .as_object()
            .ok_or_else(|| PayloadError::new("equation payload must be a JSON object"))?;
        let fmt = map.get("format").and_then(|v| v.as_str());
        if fmt == Some("equation-editor") {
            return Self::from_eqe(data);
        }
        if !map.contains_key("ast") && map.get("type").and_then(|v| v.as_str()) == Some("math") {
            return Self::create(data);
        }
        if !map.contains_key("ast") {
            return Err(PayloadError::new("JSON object is not an equation payload (no ast field)"));
        }
        if let Some(fmt) = fmt {
            if fmt != FORMAT {
                return Err(PayloadError::new(format!("unsupported equation payload format {:?}", fmt)));
            }
        }
        let mut issues: Vec<Value> = Vec::new();
        let ast = map.get("ast").cloned().unwrap_or(Value::Null);
        if !ast.is_object() {
            return Err(PayloadError::new("equation payload ast must be an object"));
        }
        let kind = match map.get("kind").and_then(|v| v.as_str()) {
            Some(kind) if KINDS.contains(&kind) => kind.to_string(),
            Some(kind) => {
                issues.push(fmt_issue("bad_kind", "kind", "kind must be inline or display"));
                let _ = kind;
                Self::kind_from_ast(&ast)
            }
            None => Self::kind_from_ast(&ast),
        };
        let equation_id = match map.get("id") {
            None => {
                issues.push(fmt_issue("missing_id", "id", "id was missing and has been generated"));
                new_equation_id()
            }
            Some(value) if is_valid_id(value) => value.as_str().unwrap().to_string(),
            Some(_) => {
                issues.push(fmt_issue("bad_id", "id", "id is not URL-safe and has been replaced"));
                new_equation_id()
            }
        };
        let rev = match map.get("rev") {
            None => 1,
            Some(Value::Number(n)) if n.is_i64() && n.as_i64().unwrap() >= 1 => n.as_i64().unwrap(),
            Some(Value::Number(n)) if n.as_f64().map(|f| f.fract() == 0.0 && f >= 1.0).unwrap_or(false) => n.as_f64().unwrap() as i64,
            Some(_) => {
                issues.push(fmt_issue("bad_rev", "rev", "rev must be a positive integer"));
                1
            }
        };
        let latex = match map.get("latex") {
            None | Some(Value::Null) => None,
            Some(Value::String(text)) => Some(text.clone()),
            Some(other) => {
                issues.push(fmt_issue("bad_latex", "latex", "latex must be a string"));
                Some(other.to_string())
            }
        };
        let mut size_input = map.get("size").cloned();
        if size_input.is_none() || size_input == Some(Value::Null) {
            if let Some(render) = map.get("render").and_then(|v| v.as_object()) {
                if render.contains_key("width_pt") && render.contains_key("height_pt") {
                    size_input = Some(json!({
                        "width": render.get("width_pt").cloned().unwrap_or(Value::Null),
                        "height": render.get("height_pt").cloned().unwrap_or(Value::Null),
                        "baseline": render.get("depth_pt").cloned().unwrap_or_else(|| json!(0)),
                    }));
                }
            }
        }
        let mut size_issues: Vec<Value> = Vec::new();
        let size = normalise_size(size_input.as_ref(), &mut size_issues);
        issues.extend(size_issues);
        let metadata = match map.get("metadata") {
            None | Some(Value::Null) => json!({}),
            Some(value) if value.is_object() => value.clone(),
            Some(_) => {
                issues.push(fmt_issue("bad_metadata", "metadata", "metadata must be an object"));
                json!({})
            }
        };
        let style = match map.get("style") {
            None | Some(Value::Null) => json!({}),
            Some(value) if value.is_object() => value.clone(),
            Some(_) => {
                issues.push(fmt_issue("bad_style", "style", "style must be an object"));
                json!({})
            }
        };
        let numbering = match map.get("numbering") {
            None | Some(Value::Null) => None,
            Some(value) if value.is_object() => Some(value.clone()),
            Some(_) => {
                issues.push(fmt_issue("bad_numbering", "numbering", "numbering must be an object"));
                None
            }
        };
        let mut extra = Map::new();
        for (key, value) in map {
            if !KNOWN_KEYS.contains(&key.as_str()) {
                extra.insert(key.clone(), value.clone());
            }
        }
        let is_picture_payload = map
            .get("schema")
            .and_then(|v| v.as_str())
            .map(|s| s.starts_with("formularly.equation.picture"))
            .unwrap_or(false);
        let computed = content_hash(&ast, &kind);
        if is_picture_payload {
            if let Some(seal) = map.get("sha256").and_then(|v| v.as_str()) {
                let seal = seal.to_lowercase();
                if seal != computed && is_hex64(&seal) {
                    extra.insert("pictureSeal".into(), Value::from(seal));
                }
            }
        }
        let raw_hash = if is_picture_payload { None } else { map.get("sha256") };
        let sha = match raw_hash {
            None | Some(Value::Null) => computed.clone(),
            Some(Value::String(text)) if is_hex64(&text.to_lowercase()) => {
                let hash = text.to_lowercase();
                if hash != computed {
                    issues.push(fmt_issue("hash_mismatch", "sha256", "sha256 does not match the AST content"));
                    if repair_hash {
                        computed.clone()
                    } else {
                        hash
                    }
                } else {
                    hash
                }
            }
            Some(_) => {
                issues.push(fmt_issue("bad_hash", "sha256", "sha256 must be 64 hex characters"));
                computed.clone()
            }
        };
        if strict && !issues.is_empty() {
            let codes: Vec<String> = issues
                .iter()
                .filter_map(|i| i.get("code").and_then(|c| c.as_str()).map(|s| s.to_string()))
                .collect();
            return Err(PayloadError::with_issues(
                format!("invalid equation payload: {}", codes.join(", ")),
                issues,
            ));
        }
        let now = utcnow();
        let created = map
            .get("created")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(|s| s.to_string())
            .unwrap_or_else(|| now.clone());
        let updated = map
            .get("updated")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(|s| s.to_string())
            .unwrap_or_else(|| created.clone());
        Ok(Self {
            id: equation_id,
            rev,
            kind,
            ast,
            latex,
            size,
            sha256: sha,
            source: map
                .get("source")
                .and_then(|v| v.as_str())
                .filter(|s| !s.is_empty())
                .unwrap_or("editor")
                .to_string(),
            created,
            updated,
            style,
            numbering,
            metadata,
            extra,
        })
    }

    pub fn to_dict(&self) -> Value {
        let mut out = Map::new();
        out.insert("format".into(), Value::from(FORMAT));
        out.insert("version".into(), Value::from(VERSION));
        out.insert("id".into(), Value::from(self.id.clone()));
        out.insert("rev".into(), Value::from(self.rev));
        out.insert("kind".into(), Value::from(self.kind.clone()));
        out.insert("ast".into(), self.ast.clone());
        out.insert("sha256".into(), Value::from(self.sha256.clone()));
        if let Some(latex) = &self.latex {
            out.insert("latex".into(), Value::from(latex.clone()));
        }
        if let Some(size) = &self.size {
            out.insert("size".into(), size.clone());
        }
        if !self.source.is_empty() {
            out.insert("source".into(), Value::from(self.source.clone()));
        }
        if !self.created.is_empty() {
            out.insert("created".into(), Value::from(self.created.clone()));
        }
        if !self.updated.is_empty() {
            out.insert("updated".into(), Value::from(self.updated.clone()));
        }
        if self.style.as_object().map(|m| !m.is_empty()).unwrap_or(false) {
            out.insert("style".into(), self.style.clone());
        }
        if let Some(numbering) = &self.numbering {
            out.insert("numbering".into(), numbering.clone());
        }
        if self.metadata.as_object().map(|m| !m.is_empty()).unwrap_or(false) {
            out.insert("metadata".into(), self.metadata.clone());
        }
        for (key, value) in &self.extra {
            if !out.contains_key(key) {
                out.insert(key.clone(), value.clone());
            }
        }
        Value::Object(out)
    }

    pub fn to_json(&self) -> Result<String, String> {
        canonical_json(&self.to_dict())
    }

    pub fn to_json_bytes(&self) -> Result<Vec<u8>, String> {
        Ok(self.to_json()?.into_bytes())
    }

    pub fn copy(&self) -> Self {
        self.clone()
    }

    pub fn issues(&self) -> Vec<Value> {
        let mut found = Vec::new();
        if !is_valid_id(&Value::from(self.id.clone())) {
            found.push(fmt_issue("bad_id", "id", "id must be 1-64 URL-safe characters"));
        }
        if self.rev < 1 {
            found.push(fmt_issue("bad_rev", "rev", "rev must be a positive integer"));
        }
        if !KINDS.contains(&self.kind.as_str()) {
            found.push(fmt_issue("bad_kind", "kind", "kind must be inline or display"));
        }
        if !self.ast.is_object() {
            found.push(fmt_issue("missing_ast", "ast", "ast must be an object"));
        } else {
            if let Some(t) = self.ast.get("type") {
                if t.as_str() != Some("math") {
                    found.push(fmt_issue("bad_ast_type", "ast.type", "root AST node must be math"));
                }
            }
            if let Some(children) = self.ast.get("children") {
                if !children.is_array() {
                    found.push(fmt_issue("bad_ast_children", "ast.children", "children must be a list"));
                }
            }
        }
        if !is_hex64(&self.sha256.to_lowercase()) || self.sha256 != self.sha256.to_lowercase() {
            found.push(fmt_issue("bad_hash", "sha256", "sha256 must be 64 lowercase hex characters"));
        } else if !self.verify_hash() {
            found.push(fmt_issue("hash_mismatch", "sha256", "sha256 does not match the AST content"));
        }
        if let Some(size) = &self.size {
            let mut check = Vec::new();
            normalise_size(Some(size), &mut check);
            found.extend(check);
        }
        if !self.metadata.is_object() {
            found.push(fmt_issue("bad_metadata", "metadata", "metadata must be an object"));
        }
        found
    }

    pub fn validate(&self, strict: bool) -> Result<Vec<Value>, PayloadError> {
        let found = self.issues();
        if strict && !found.is_empty() {
            let codes: Vec<String> = found
                .iter()
                .filter_map(|i| i.get("code").and_then(|c| c.as_str()).map(|s| s.to_string()))
                .collect();
            return Err(PayloadError::with_issues(
                format!("invalid equation payload: {}", codes.join(", ")),
                found,
            ));
        }
        Ok(found)
    }

    pub fn verify_hash(&self) -> bool {
        self.sha256 == content_hash(&self.ast, &self.kind)
    }

    /// Return a revised copy after an edit; the content hash is recomputed.
    pub fn with_ast(&self, ast: &Value, latex: Option<Option<&str>>, size: Option<Option<&Value>>, bump: bool) -> Result<Self, PayloadError> {
        if !ast.is_object() {
            return Err(PayloadError::new("an equation payload needs an AST object"));
        }
        let mut new = self.copy();
        new.ast = ast.clone();
        if let Some(latex) = latex {
            new.latex = latex.map(|s| s.to_string());
        }
        if let Some(size) = size {
            let mut issues = Vec::new();
            new.size = normalise_size(size, &mut issues);
        }
        if bump {
            new.rev = self.rev + 1;
            new.updated = utcnow();
        }
        new.sha256 = content_hash(&new.ast, &new.kind);
        Ok(new)
    }

    pub fn bump(&self, updated: Option<&str>) -> Self {
        let mut new = self.copy();
        new.rev = self.rev + 1;
        new.updated = updated.map(|s| s.to_string()).unwrap_or_else(utcnow);
        new
    }

    /// A copy with a new identity, ready to be pasted as a separate object.
    pub fn duplicate(&self, new_id: Option<&str>, document_id: Option<&str>) -> Self {
        let mut new = self.copy();
        let source_id = self.id.clone();
        let source_rev = self.rev;
        new.id = new_id.map(|s| s.to_string()).unwrap_or_else(new_equation_id);
        new.rev = 1;
        let now = utcnow();
        new.created = now.clone();
        new.updated = now.clone();
        let mut lineage = Map::new();
        lineage.insert("sourceId".into(), Value::from(source_id));
        lineage.insert("sourceRev".into(), Value::from(source_rev));
        lineage.insert("duplicatedAt".into(), Value::from(now));
        if let Some(doc) = document_id {
            lineage.insert("documentId".into(), Value::from(doc));
        }
        new.extra.insert("lineage".into(), Value::Object(lineage));
        new
    }

    pub fn with_size(&self, width: f64, height: f64, baseline: f64) -> Self {
        let mut new = self.copy();
        let mut issues = Vec::new();
        new.size = normalise_size(Some(&json!({"width": width, "height": height, "baseline": baseline})), &mut issues);
        new
    }

    /// Project onto the sidecar record shape used by documents.
    pub fn to_record(&self) -> Value {
        let mut assets = Map::new();
        if let Some(size) = &self.size {
            assets.insert("size".into(), size.clone());
        }
        if self.metadata.as_object().map(|m| !m.is_empty()).unwrap_or(false) {
            assets.insert("metadata".into(), self.metadata.clone());
        }
        json!({
            "id": self.id,
            "kind": self.kind,
            "ast": self.ast,
            "latex": self.latex,
            "style": self.style,
            "numbering": self.numbering,
            "rev": self.rev,
            "source": self.source,
            "semantic_hash": self.sha256,
            "format_hash": "",
            "created": self.created,
            "updated": self.updated,
            "anchor": {},
            "assets": Value::Object(assets),
            "extra": Value::Object(self.extra.clone()),
        })
    }

    pub fn from_record(record: &Value, strict: bool) -> Result<Self, PayloadError> {
        let map = record
            .as_object()
            .filter(|m| m.get("ast").map(|v| v.is_object()).unwrap_or(false))
            .ok_or_else(|| PayloadError::new("sidecar record needs an ast object"))?;
        let ast = map.get("ast").cloned().unwrap();
        let mut extra = match map.get("extra") {
            Some(Value::Object(inner)) => inner.clone(),
            _ => Map::new(),
        };
        let assets = map.get("assets").and_then(|v| v.as_object());
        let size = map
            .get("size")
            .filter(|v| v.is_object())
            .cloned()
            .or_else(|| assets.and_then(|a| a.get("size")).filter(|v| v.is_object()).cloned());
        let metadata = map
            .get("metadata")
            .filter(|v| v.is_object())
            .cloned()
            .or_else(|| assets.and_then(|a| a.get("metadata")).filter(|v| v.is_object()).cloned())
            .unwrap_or_else(|| json!({}));
        for key in ["anchor", "format_hash"] {
            if let Some(value) = map.get(key) {
                let empty = value.is_null() || value.as_str() == Some("") || value.as_object().map(|m| m.is_empty()).unwrap_or(false);
                if !empty && !extra.contains_key(key) {
                    extra.insert(key.to_string(), value.clone());
                }
            }
        }
        let kind = map
            .get("kind")
            .and_then(|v| v.as_str())
            .filter(|k| KINDS.contains(k))
            .map(|k| k.to_string())
            .unwrap_or_else(|| Self::kind_from_ast(&ast));
        if let Some(semantic) = map.get("semantic_hash").and_then(|v| v.as_str()) {
            if !semantic.is_empty() && semantic != content_hash(&ast, &kind) && !extra.contains_key("recordedHash") {
                extra.insert("recordedHash".into(), Value::from(semantic));
            }
        }
        let rev = map
            .get("rev")
            .and_then(|v| v.as_i64())
            .filter(|r| *r >= 1)
            .unwrap_or(1);
        let id = map.get("id").filter(|v| is_valid_id(v)).and_then(|v| v.as_str()).map(|s| s.to_string());
        let now = utcnow();
        let created = map.get("created").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(|| now.clone());
        let updated = map.get("updated").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).map(|s| s.to_string()).unwrap_or_else(|| created.clone());
        let payload = Self {
            id: id.unwrap_or_else(new_equation_id),
            rev,
            kind: kind.clone(),
            sha256: content_hash(&ast, &kind),
            ast,
            latex: map.get("latex").and_then(|v| v.as_str()).map(|s| s.to_string()),
            size,
            source: map.get("source").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).unwrap_or("editor").to_string(),
            created,
            updated,
            style: map.get("style").filter(|v| v.is_object()).cloned().unwrap_or_else(|| json!({})),
            numbering: map.get("numbering").filter(|v| v.is_object()).cloned(),
            metadata,
            extra,
        };
        if strict {
            payload.validate(true)?;
        }
        Ok(payload)
    }

    pub fn from_eqe(doc: &Value) -> Result<Self, PayloadError> {
        let map = doc.as_object().ok_or_else(|| PayloadError::new("equation document must be an object"))?;
        let ast = map
            .get("ast")
            .filter(|v| v.is_object())
            .cloned()
            .ok_or_else(|| PayloadError::new("equation document has no ast object"))?;
        let mut metadata = Map::new();
        for key in ["title", "description", "savedAt"] {
            if let Some(value) = map.get(key).and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
                metadata.insert(key.to_string(), Value::from(value));
            }
        }
        let mut extra = Map::new();
        if let Some(preferences) = map.get("preferences") {
            extra.insert("preferences".into(), preferences.clone());
        }
        let known = ["format", "version", "title", "latex", "ast", "description", "preferences", "savedAt"];
        for (key, value) in map {
            if !known.contains(&key.as_str()) {
                extra.insert(key.clone(), value.clone());
            }
        }
        let kind = Self::kind_from_ast(&ast);
        let now = utcnow();
        Ok(Self {
            id: new_equation_id(),
            rev: 1,
            sha256: content_hash(&ast, &kind),
            kind,
            ast,
            latex: map.get("latex").and_then(|v| v.as_str()).map(|s| s.to_string()),
            size: None,
            source: "eqe".to_string(),
            created: now.clone(),
            updated: now,
            style: json!({}),
            numbering: None,
            metadata: Value::Object(metadata),
            extra,
        })
    }

    pub fn to_eqe(&self) -> Value {
        let metadata = self.metadata.as_object().cloned().unwrap_or_default();
        json!({
            "format": "equation-editor",
            "version": 1,
            "title": metadata.get("title").cloned().unwrap_or_else(|| json!("")),
            "latex": self.latex.clone().unwrap_or_default(),
            "ast": self.ast,
            "description": metadata.get("description").cloned().unwrap_or_else(|| json!("")),
            "preferences": self.extra.get("preferences").cloned().unwrap_or_else(|| json!({})),
            "savedAt": metadata.get("savedAt").cloned().unwrap_or_else(|| json!(self.updated)),
        })
    }
}

/// Accept a payload object, mapping, JSON text or bytes.
pub fn coerce_payload(value: &Value, strict: bool) -> Result<EquationPayload, PayloadError> {
    match value {
        Value::String(text) => EquationPayload::from_json(text, strict),
        Value::Object(_) => EquationPayload::from_dict(value, strict, true),
        _ => Err(PayloadError::new("cannot read an equation from this value")),
    }
}

pub fn coerce_payload_bytes(bytes: &[u8], strict: bool) -> Result<EquationPayload, PayloadError> {
    EquationPayload::from_bytes(bytes, strict)
}

pub fn same_content(a: &EquationPayload, b: &EquationPayload) -> bool {
    a.sha256 == b.sha256 && a.kind == b.kind
}

/// Compare two payloads that claim the same equation id.
pub fn reconcile_identity(local: &EquationPayload, incoming: &EquationPayload) -> Value {
    if local.id != incoming.id {
        return json!({"status": "different_identity", "choose": "incoming"});
    }
    if same_content(local, incoming) {
        if incoming.rev > local.rev {
            return json!({"status": "newer_revision_same_content", "choose": "incoming"});
        }
        if incoming.rev < local.rev {
            return json!({"status": "older_revision_same_content", "choose": "local"});
        }
        return json!({"status": "unchanged", "choose": "local"});
    }
    if incoming.rev > local.rev {
        return json!({"status": "incoming_newer", "choose": "incoming"});
    }
    if incoming.rev < local.rev {
        return json!({"status": "local_newer", "choose": "local"});
    }
    json!({"status": "conflict", "choose": "local"})
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_ast(style: &str) -> Value {
        json!({"version": 1, "type": "math", "style": style,
               "children": [{"type": "char", "value": "x", "role": "variable"}]})
    }

    fn sample_payload() -> EquationPayload {
        let mut payload = EquationPayload::create(&sample_ast("display")).unwrap();
        payload.id = "eq_7K3M9Q2XAB4C".to_string();
        payload.rev = 4;
        payload.latex = Some("x".to_string());
        payload.size = normalise_size(Some(&json!({"width": 96.3, "height": 34.6, "baseline": 12.0})), &mut Vec::new());
        payload.created = "2026-01-02T03:04:05Z".to_string();
        payload.updated = "2026-01-02T03:04:05Z".to_string();
        payload
    }

    #[test]
    fn create_defaults_and_ids() {
        let inline = EquationPayload::create(&sample_ast("inline")).unwrap();
        assert_eq!(inline.kind, "inline");
        assert_eq!(inline.rev, 1);
        assert!(inline.id.starts_with("eq_"));
        assert_eq!(inline.id.len(), 15);
        assert!(inline.id[3..].bytes().all(|b| ID_ALPHABET.contains(&b)));
        assert_eq!(inline.sha256.len(), 64);
        assert_eq!(inline.sha256, content_hash(&inline.ast, &inline.kind));
        assert!(inline.verify_hash());
        assert!(inline.issues().is_empty());
        let ids: std::collections::BTreeSet<String> = (0..50).map(|_| new_equation_id()).collect();
        assert_eq!(ids.len(), 50);
        assert!(ids.iter().all(|id| is_valid_id(&Value::from(id.clone()))));
        assert!(utcnow().ends_with('Z'));
        assert_eq!(utcnow().len(), 20);
    }

    #[test]
    fn canonical_json_and_hashes() {
        let one = json!({"b": 1, "a": [1, 2, 3], "c": {"y": true, "x": null}});
        let two = json!({"c": {"x": null, "y": true}, "a": [1, 2, 3], "b": 1});
        assert_eq!(canonical_json(&one).unwrap(), canonical_json(&two).unwrap());
        assert_eq!(canonical_json(&one).unwrap(), "{\"a\":[1,2,3],\"b\":1,\"c\":{\"x\":null,\"y\":true}}");
        assert_eq!(canonical_json(&json!({"w": 42.0, "h": 18.5})).unwrap(), "{\"h\":18.5,\"w\":42}");
        assert_eq!(canonical_json(&json!({"t": "é"})).unwrap(), "{\"t\":\"é\"}");
        let inline = content_hash(&sample_ast("inline"), "inline");
        let display = content_hash(&sample_ast("display"), "display");
        assert_ne!(inline, display);
        assert_eq!(inline.len(), 64);
        // Expected digests produced by the same canonical JSON rules.
        assert_eq!(
            content_hash(&json!({"version": 1, "type": "math", "style": "display",
                                 "children": [{"type": "char", "value": "x", "role": "variable"}]}), "display"),
            "e1416f5fcb63120ac2fee576ab49f7dde1c2a04e99160ea1d5131a3491ed0aac"
        );
        let display_ast = json!({"version": 1, "type": "math", "style": "display",
                                 "children": [{"type": "char", "value": "x", "role": "variable"}]});
        assert_eq!(
            content_hash(&display_ast, "inline"),
            "cc01bab463e611e94b2d1b120a965498499bbcc2bca5ed7ad97b9eab604fbfa4"
        );
        assert_eq!(
            canonical_json(&json!({"w": 42.0, "h": 18.5, "a": [1.0, "é"]})).unwrap(),
            "{\"a\":[1,\"é\"],\"h\":18.5,\"w\":42}"
        );
    }

    #[test]
    fn size_normalisation_and_validation() {
        let mut issues = Vec::new();
        let size = normalise_size(Some(&json!({"w": 10, "h": 20, "depth": 5})), &mut issues).unwrap();
        assert_eq!(size, json!({"width": 10, "height": 20, "baseline": 5, "unit": "pt"}));
        assert!(issues.is_empty());
        let mut issues = Vec::new();
        assert!(normalise_size(Some(&json!("bad")), &mut issues).is_none());
        assert_eq!(issues[0]["code"], "bad_size");
        let mut issues = Vec::new();
        let size = normalise_size(Some(&json!({"width": 10, "height": 20, "baseline": 30, "unit": "px"})), &mut issues).unwrap();
        assert_eq!(size["unit"], "pt");
        let codes: Vec<&str> = issues.iter().map(|i| i["code"].as_str().unwrap()).collect();
        assert!(codes.contains(&"baseline_exceeds_height"));
        assert!(codes.contains(&"bad_unit"));
        assert!(normalise_size(None, &mut Vec::new()).is_none());
    }

    #[test]
    fn mapping_repairs_and_preserves_unknown_fields() {
        let data = json!({"ast": sample_ast("display"), "custom": {"keep": true}, "id": "bad id with spaces", "rev": 0, "kind": "weird"});
        let payload = EquationPayload::from_dict(&data, false, true).unwrap();
        assert!(is_valid_id(&Value::from(payload.id.clone())));
        assert_eq!(payload.rev, 1);
        assert_eq!(payload.kind, "display");
        assert_eq!(payload.extra["custom"]["keep"], true);
        let dict = payload.to_dict();
        assert_eq!(dict["custom"]["keep"], true);
        assert_eq!(dict["format"], FORMAT);
        assert_eq!(dict["version"], 1);
        // Strict mode flags the repaired issues.
        assert!(EquationPayload::from_dict(&data, true, true).is_err());
        // A hash mismatch is repaired by default and flagged in strict mode.
        let good = sample_payload();
        let mut bad = good.to_dict();
        bad["sha256"] = json!("0".repeat(64));
        let repaired = EquationPayload::from_dict(&bad, false, true).unwrap();
        assert!(repaired.verify_hash());
        assert!(EquationPayload::from_dict(&bad, true, true).is_err());
        let unrepair = EquationPayload::from_dict(&bad, false, false).unwrap();
        assert!(!unrepair.verify_hash());
        assert!(unrepair.issues().iter().any(|i| i["code"] == "hash_mismatch"));
    }

    #[test]
    fn revisions_duplicate_and_reconcile() {
        let payload = sample_payload();
        let edited_ast = sample_ast("inline");
        let edited = payload.with_ast(&edited_ast, None, None, true).unwrap();
        assert_eq!(edited.rev, 5);
        assert!(edited.verify_hash());
        assert_ne!(edited.sha256, payload.sha256);
        let bumped = payload.bump(Some("2026-02-02T00:00:00Z"));
        assert_eq!(bumped.rev, 5);
        assert_eq!(bumped.updated, "2026-02-02T00:00:00Z");
        let sized = payload.with_size(10.0, 20.0, 5.0);
        assert_eq!(sized.size.as_ref().unwrap()["width"], 10);
        let duplicate = payload.duplicate(Some("eq_NEW000000001"), Some("doc_1"));
        assert_eq!(duplicate.id, "eq_NEW000000001");
        assert_eq!(duplicate.rev, 1);
        assert_eq!(duplicate.extra["lineage"]["sourceId"], "eq_7K3M9Q2XAB4C");
        assert_eq!(duplicate.extra["lineage"]["documentId"], "doc_1");
        let newer = payload.bump(None);
        assert_eq!(reconcile_identity(&payload, &newer)["status"], "newer_revision_same_content");
        assert_eq!(reconcile_identity(&newer, &payload)["status"], "older_revision_same_content");
        assert_eq!(reconcile_identity(&payload, &payload)["status"], "unchanged");
        let mut different = payload.bump(None);
        different.sha256 = content_hash(&edit_ast(), "display");
        assert_eq!(reconcile_identity(&payload, &different)["status"], "incoming_newer");
        assert_eq!(reconcile_identity(&different, &payload)["status"], "local_newer");
        let mut conflict = payload.clone();
        conflict.sha256 = content_hash(&edit_ast(), "display");
        assert_eq!(reconcile_identity(&payload, &conflict)["status"], "conflict");
    }

    fn edit_ast() -> Value {
        json!({"version": 1, "type": "math", "style": "display", "children": [{"type": "char", "value": "y", "role": "variable"}]})
    }

    #[test]
    fn eqe_and_record_round_trips_and_coercion() {
        let payload = sample_payload();
        let eqe = payload.to_eqe();
        assert_eq!(eqe["format"], "equation-editor");
        assert_eq!(eqe["title"], "");
        let from_eqe = EquationPayload::from_eqe(&eqe).unwrap();
        assert!(from_eqe.ast == payload.ast);
        assert_eq!(from_eqe.source, "eqe");
        let record = payload.to_record();
        assert_eq!(record["semantic_hash"], payload.sha256);
        assert_eq!(record["assets"]["size"]["width"], 96.3);
        let from_record = EquationPayload::from_record(&record, false).unwrap();
        assert_eq!(from_record.id, payload.id);
        assert_eq!(from_record.rev, payload.rev);
        assert_eq!(from_record.size, payload.size);
        assert!(from_record.verify_hash());
        // Coercion from a payload mapping, a bare AST, JSON text and bytes.
        let dict_json = payload.to_json().unwrap();
        let coerced = coerce_payload(&Value::from(dict_json.clone()), true).unwrap();
        assert_eq!(coerced.id, payload.id);
        let bare = coerce_payload(&sample_ast("display"), false).unwrap();
        assert!(bare.verify_hash());
        let from_bytes = coerce_payload_bytes(format!("\u{feff}{}", dict_json).as_bytes(), true).unwrap();
        assert_eq!(from_bytes.id, payload.id);
        assert!(coerce_payload(&json!(42), false).is_err());
        assert!(EquationPayload::from_json("not json", false).is_err());
        assert!(EquationPayload::from_json("", false).is_err());
    }

    #[test]
    fn strict_rejects_invalid_payloads_with_codes() {
        let mut payload = sample_payload();
        payload.id = "bad id".to_string();
        let error = payload.validate(true).unwrap_err();
        assert!(error.message.contains("bad_id"));
        assert!(!error.issues.is_empty());
        let mut payload = sample_payload();
        payload.kind = "float".to_string();
        assert!(payload.issues().iter().any(|i| i["code"] == "bad_kind"));
        let mut payload = sample_payload();
        payload.ast = sample_ast("display");
        payload.sha256 = "0".repeat(64);
        assert!(payload.issues().iter().any(|i| i["code"] == "hash_mismatch"));
    }
}
