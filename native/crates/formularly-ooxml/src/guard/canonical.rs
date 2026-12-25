//! Canonical JSON, content digests and equation-payload classification.
//!
//! The payload contract handled here is the JSON document stored next to a
//! Formularly equation (in `customXml` parts or in PNG/SVG text metadata):
//! `format`, `version`, `id`, `rev`, `kind`, `ast`, `meta` and a `sha256`
//! digest of the canonical JSON serialisation of the record with the digest
//! fields removed.  Canonical JSON uses sorted keys, compact separators, UTF-8
//! text without ASCII escaping, and integral floating-point numbers written as
//! integers so the same bytes are produced by every serialiser.

use serde_json::{Map, Number, Value};
use sha2::{Digest, Sha256};

use super::errors::EqGuardError;
use super::limits::PayloadLimits;

pub const FORMAT_NAME: &str = "formularly-equation";
pub const FORMAT_VERSION: i64 = 1;
pub const FORMAT_MARKERS: [&str; 3] = ["formularly-equation", "formularly", "eqe.equation/1"];
pub const DIGEST_FIELDS: [&str; 3] = ["sha256", "integrity", "signature"];
pub const KINDS: [&str; 2] = ["inline", "display"];
pub const OLE_MAGIC: [u8; 8] = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];
const MAX_SAFE_FLOAT_INT: f64 = 9007199254740992.0; // 2^53

fn default_payload_limits() -> PayloadLimits {
    PayloadLimits::default()
}

fn is_hex64(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_hexdigit())
}

fn is_valid_id(text: &str) -> bool {
    let bytes = text.as_bytes();
    if bytes.is_empty() || !bytes[0].is_ascii_alphanumeric() {
        return false;
    }
    bytes
        .iter()
        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b':' | b'-'))
}

fn dedup(items: Vec<String>) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for item in items {
        if !out.contains(&item) {
            out.push(item);
        }
    }
    out
}

// ---------------------------------------------------------------------------
// Canonical values and JSON text
// ---------------------------------------------------------------------------

fn normalize_value(value: &Value, depth: usize, lim: &PayloadLimits) -> Result<Value, EqGuardError> {
    if depth > lim.max_depth {
        return Err(EqGuardError::payload(
            "payload.too_deep",
            format!("nesting deeper than {}", lim.max_depth),
        ));
    }
    match value {
        Value::Null | Value::Bool(_) => Ok(value.clone()),
        Value::String(text) => {
            if text.chars().count() > lim.max_string_length {
                return Err(EqGuardError::payload("payload.string_too_long", "string exceeds limit"));
            }
            Ok(value.clone())
        }
        Value::Number(number) => {
            if let Some(i) = number.as_i64() {
                if i.unsigned_abs() > (1u64 << 62) {
                    // Practical bound well below the 4096-bit limit.
                    return Err(EqGuardError::payload("payload.number_too_large", "integer is too large"));
                }
                return Ok(Value::Number(Number::from(i)));
            }
            if let Some(u) = number.as_u64() {
                if u > (1u64 << 62) {
                    return Err(EqGuardError::payload("payload.number_too_large", "integer is too large"));
                }
                return Ok(Value::Number(Number::from(u)));
            }
            let f = number
                .as_f64()
                .ok_or_else(|| EqGuardError::payload("payload.unsupported_type", "unsupported number"))?;
            if !f.is_finite() {
                return Err(EqGuardError::payload("payload.json.non_finite", "non-finite number"));
            }
            if f == 0.0 {
                return Ok(Value::Number(Number::from(0)));
            }
            if f.fract() == 0.0 && f.abs() <= MAX_SAFE_FLOAT_INT {
                return Ok(Value::Number(Number::from(f as i64)));
            }
            Ok(Value::Number(Number::from_f64(f).unwrap()))
        }
        Value::Array(items) => {
            if items.len() > lim.max_array_items {
                return Err(EqGuardError::payload("payload.too_many_items", "array exceeds limit"));
            }
            let mut out = Vec::with_capacity(items.len());
            for item in items {
                out.push(normalize_value(item, depth + 1, lim)?);
            }
            Ok(Value::Array(out))
        }
        Value::Object(map) => {
            if map.len() > lim.max_keys_per_object {
                return Err(EqGuardError::payload("payload.too_many_keys", "object has too many keys"));
            }
            let mut out = Map::new();
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            for key in keys {
                if key.chars().count() > lim.max_key_length {
                    return Err(EqGuardError::payload("payload.key_too_long", "key exceeds limit"));
                }
                let normalized = normalize_value(&map[key], depth + 1, lim)?;
                out.insert(key.clone(), normalized);
            }
            Ok(Value::Object(out))
        }
    }
}

pub fn canonicalize(value: &Value, limits: Option<&PayloadLimits>) -> Result<Value, EqGuardError> {
    let default = default_payload_limits();
    let lim = limits.unwrap_or(&default);
    normalize_value(value, 0, lim)
}

fn canonical_number(value: &Value) -> Result<String, EqGuardError> {
    match value {
        Value::Bool(true) => Ok("true".to_string()),
        Value::Bool(false) => Ok("false".to_string()),
        Value::Number(number) => {
            if let Some(i) = number.as_i64() {
                return Ok(i.to_string());
            }
            if let Some(u) = number.as_u64() {
                return Ok(u.to_string());
            }
            let f = number.as_f64().unwrap_or(f64::NAN);
            if !f.is_finite() {
                return Err(EqGuardError::payload("payload.json.non_finite", "non-finite number"));
            }
            if f == 0.0 {
                return Ok("0".to_string());
            }
            let mut text = format!("{:.12}", f);
            while text.ends_with('0') {
                text.pop();
            }
            if text.ends_with('.') {
                text.pop();
            }
            if text.is_empty() || text == "-0" {
                return Ok("0".to_string());
            }
            Ok(text)
        }
        _ => Err(EqGuardError::payload("payload.unsupported_type", "cannot serialise number")),
    }
}

fn escape_json_string(text: &str, ascii_only: bool) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if ascii_only && (c as u32) > 0x7e => {
                let code = c as u32;
                if code > 0xffff {
                    let adjusted = code - 0x10000;
                    let high = 0xd800 + (adjusted >> 10);
                    let low = 0xdc00 + (adjusted & 0x3ff);
                    out.push_str(&format!("\\u{:04x}\\u{:04x}", high, low));
                } else {
                    out.push_str(&format!("\\u{:04x}", code));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn dumps_canonical(value: &Value) -> Result<String, EqGuardError> {
    match value {
        Value::Null => Ok("null".to_string()),
        Value::Bool(true) => Ok("true".to_string()),
        Value::Bool(false) => Ok("false".to_string()),
        Value::Number(_) => canonical_number(value),
        Value::String(text) => Ok(escape_json_string(text, false)),
        Value::Array(items) => {
            let mut parts = Vec::with_capacity(items.len());
            for item in items {
                parts.push(dumps_canonical(item)?);
            }
            Ok(format!("[{}]", parts.join(",")))
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut parts = Vec::with_capacity(keys.len());
            for key in keys {
                parts.push(format!("{}:{}", escape_json_string(key, false), dumps_canonical(&map[key])?));
            }
            Ok(format!("{{{}}}", parts.join(",")))
        }
    }
}

/// Canonical UTF-8 JSON bytes for `value`.
pub fn canonical_json(value: &Value, limits: Option<&PayloadLimits>) -> Result<Vec<u8>, EqGuardError> {
    let normalised = canonicalize(value, limits)?;
    Ok(dumps_canonical(&normalised)?.into_bytes())
}

/// Shortest exact decimal form, matching the editor's canonical JSON.
fn shortest_number(value: &Value) -> Result<String, EqGuardError> {
    match value {
        Value::Bool(true) => Ok("true".to_string()),
        Value::Bool(false) => Ok("false".to_string()),
        Value::Number(number) => {
            if let Some(i) = number.as_i64() {
                return Ok(i.to_string());
            }
            if let Some(u) = number.as_u64() {
                return Ok(u.to_string());
            }
            let f = number.as_f64().unwrap_or(f64::NAN);
            if !f.is_finite() {
                return Err(EqGuardError::payload("payload.json.non_finite", "non-finite number"));
            }
            if f == 0.0 {
                return Ok("0".to_string());
            }
            if f.fract() == 0.0 && f.abs() < 1e21 {
                return Ok(format!("{:.0}", f));
            }
            Ok(py_float_repr(f))
        }
        _ => Err(EqGuardError::payload("payload.unsupported_type", "cannot serialise number")),
    }
}

/// Shortest round-trip float form followed by the exponent normalisation
/// used by the editor (`e+05` -> `e+5`, `e-07` -> `e-7`).
pub fn py_float_repr(f: f64) -> String {
    if f == 0.0 {
        return if f.is_sign_negative() { "-0.0".to_string() } else { "0.0".to_string() };
    }
    let bare = format!("{:e}", f);
    let (mantissa, exponent) = bare.split_once('e').expect("scientific format");
    let negative = mantissa.starts_with('-');
    let digits: String = mantissa.chars().filter(|c| c.is_ascii_digit()).collect();
    let exp: i32 = exponent.parse().unwrap_or(0);
    let digits = digits.trim_end_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };
    let mut out = String::new();
    if negative {
        out.push('-');
    }
    if (-4..16).contains(&exp) {
        if exp >= 0 {
            let int_len = (exp + 1) as usize;
            if digits.len() <= int_len {
                out.push_str(digits);
                for _ in 0..(int_len - digits.len()) {
                    out.push('0');
                }
                out.push_str(".0");
            } else {
                out.push_str(&digits[..int_len]);
                out.push('.');
                out.push_str(&digits[int_len..]);
            }
        } else {
            out.push_str("0.");
            for _ in 0..(-exp - 1) {
                out.push('0');
            }
            out.push_str(digits);
        }
    } else {
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        if exp < 0 {
            out.push('-');
        } else {
            out.push('+');
        }
        out.push_str(&exp.abs().to_string());
    }
    out
}

fn dumps_short(value: &Value) -> Result<String, EqGuardError> {
    match value {
        Value::Null => Ok("null".to_string()),
        Value::Bool(true) => Ok("true".to_string()),
        Value::Bool(false) => Ok("false".to_string()),
        Value::Number(_) => shortest_number(value),
        Value::String(text) => {
            if text.contains('\0') {
                return Err(EqGuardError::payload(
                    "payload.schema.nul",
                    "NUL characters are not allowed in payload strings",
                ));
            }
            Ok(escape_json_string(text, false))
        }
        Value::Array(items) => {
            let mut parts = Vec::with_capacity(items.len());
            for item in items {
                parts.push(dumps_short(item)?);
            }
            Ok(format!("[{}]", parts.join(",")))
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut parts = Vec::with_capacity(keys.len());
            for key in keys {
                if key.contains('\0') {
                    return Err(EqGuardError::payload(
                        "payload.schema.nul",
                        "NUL characters are not allowed in object keys",
                    ));
                }
                parts.push(format!("{}:{}", escape_json_string(key, false), dumps_short(&map[key])?));
            }
            Ok(format!("{{{}}}", parts.join(",")))
        }
    }
}

/// Canonical JSON bytes using the editor's shortest exact numbers.
pub fn canonical_json_short(value: &Value, limits: Option<&PayloadLimits>) -> Result<Vec<u8>, EqGuardError> {
    let normalised = canonicalize(value, limits)?;
    Ok(dumps_short(&normalised)?.into_bytes())
}

/// SHA-256 of the canonical AST with shortest exact numbers.
pub fn ast_digest_short(ast: &Value, limits: Option<&PayloadLimits>) -> Result<String, EqGuardError> {
    Ok(sha256_hex(&canonical_json_short(ast, limits)?))
}

/// SHA-256 of a record with `hashes.payload` removed (editor canonical form).
pub fn payload_hash_short(record: &Value, limits: Option<&PayloadLimits>) -> Result<String, EqGuardError> {
    let mut body = record.clone();
    if let Value::Object(map) = &mut body {
        let mut hashes = match map.get("hashes") {
            Some(Value::Object(inner)) => inner.clone(),
            _ => Map::new(),
        };
        hashes.remove("payload");
        map.insert("hashes".to_string(), Value::Object(hashes));
    }
    Ok(sha256_hex(&canonical_json_short(&body, limits)?))
}

pub fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    let digest = hasher.finalize();
    let mut out = String::with_capacity(64);
    for byte in digest {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

/// SHA-256 of the canonical AST alone.
pub fn ast_digest(ast: &Value, limits: Option<&PayloadLimits>) -> Result<String, EqGuardError> {
    Ok(sha256_hex(&canonical_json(ast, limits)?))
}

/// Copy `record` without the digest fields that are excluded from hashing.
pub fn strip_digest(record: &Value) -> Value {
    match record {
        Value::Object(map) => {
            let mut out = Map::new();
            for (key, value) in map {
                if !DIGEST_FIELDS.contains(&key.as_str()) {
                    out.insert(key.clone(), value.clone());
                }
            }
            Value::Object(out)
        }
        other => other.clone(),
    }
}

/// SHA-256 of a record with its digest fields removed.
pub fn record_digest(record: &Value, limits: Option<&PayloadLimits>) -> Result<String, EqGuardError> {
    Ok(sha256_hex(&canonical_json(&strip_digest(record), limits)?))
}

/// Return `(digest, problem_code)` for the digest stored in `record`.
pub fn extract_digest(record: &Value) -> (Option<String>, Option<&'static str>) {
    let map = match record {
        Value::Object(map) => map,
        _ => return (None, None),
    };
    let mut found: Vec<String> = Vec::new();
    if let Some(value) = map.get("sha256") {
        match value {
            Value::String(text) => found.push(text.trim().to_lowercase()),
            _ => return (None, Some("payload.digest_invalid")),
        }
    }
    if let Some(value) = map.get("integrity") {
        let integ = match value {
            Value::Object(inner) => inner,
            _ => return (None, Some("payload.digest_invalid")),
        };
        let alg = match integ.get("algorithm") {
            None => "sha256".to_string(),
            Some(Value::String(text)) => text.to_lowercase().replace('-', ""),
            Some(_) => return (None, Some("payload.digest_algorithm")),
        };
        if alg != "sha256" {
            return (None, Some("payload.digest_algorithm"));
        }
        let digest = integ
            .get("digest")
            .or_else(|| integ.get("sha256"))
            .or_else(|| integ.get("value"));
        match digest {
            Some(Value::String(text)) => found.push(text.trim().to_lowercase()),
            _ => return (None, Some("payload.digest_invalid")),
        }
    }
    if let Some(value) = map.get("signature") {
        let empty = match value {
            Value::Null => true,
            Value::String(text) => text.is_empty(),
            Value::Object(inner) => inner.is_empty(),
            Value::Array(items) => items.is_empty(),
            _ => false,
        };
        if let Value::String(text) = value {
            let normalised = text.trim().to_lowercase();
            if is_hex64(&normalised) {
                found.push(normalised);
            } else if !empty {
                return (None, Some("payload.signature_unsupported"));
            }
        } else if !empty {
            return (None, Some("payload.signature_unsupported"));
        }
    }
    if found.is_empty() {
        return (None, None);
    }
    let unique: Vec<String> = dedup(found.clone());
    if unique.len() > 1 {
        return (None, Some("payload.digest_conflict"));
    }
    let digest = unique[0].clone();
    if !is_hex64(&digest) {
        return (None, Some("payload.digest_invalid"));
    }
    (Some(digest), None)
}

/// Return a copy of `record` with a canonical `sha256` digest.
pub fn seal_payload(record: &Value, limits: Option<&PayloadLimits>) -> Result<Value, EqGuardError> {
    let map = match record {
        Value::Object(map) => map,
        _ => return Err(EqGuardError::payload("payload.schema.not_object", "payload must be a JSON object")),
    };
    let mut out = map.clone();
    out.remove("integrity");
    out.remove("signature");
    out.remove("sha256");
    out.entry("format".to_string()).or_insert_with(|| Value::from(FORMAT_NAME));
    out.entry("version".to_string()).or_insert_with(|| Value::from(FORMAT_VERSION));
    let digest = record_digest(&Value::Object(out.clone()), limits)?;
    out.insert("sha256".to_string(), Value::from(digest));
    Ok(Value::Object(out))
}

/// Canonical JSON bytes of [`seal_payload`].
pub fn seal_payload_bytes(record: &Value, limits: Option<&PayloadLimits>) -> Result<Vec<u8>, EqGuardError> {
    canonical_json(&seal_payload(record, limits)?, limits)
}

// ---------------------------------------------------------------------------
// JSON parsing with limits
// ---------------------------------------------------------------------------

fn prescan_depth(text: &str, max_depth: usize) -> Result<(), EqGuardError> {
    let bytes = text.as_bytes();
    let mut depth = 0usize;
    let mut in_string = false;
    let mut escaped = false;
    for &b in bytes {
        if in_string {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                in_string = false;
            }
            continue;
        }
        match b {
            b'"' => in_string = true,
            b'{' | b'[' => {
                depth += 1;
                if depth > max_depth {
                    return Err(EqGuardError::payload(
                        "payload.too_deep",
                        format!("nesting deeper than {}", max_depth),
                    ));
                }
            }
            b'}' | b']' => depth = depth.saturating_sub(1),
            _ => {}
        }
    }
    Ok(())
}

struct JsonParser<'a> {
    text: &'a str,
    bytes: &'a [u8],
    pos: usize,
    lim: &'a PayloadLimits,
}

impl<'a> JsonParser<'a> {
    fn invalid(&self, message: &str) -> EqGuardError {
        EqGuardError::payload("payload.json.invalid", format!("{} at byte {}", message, self.pos))
    }

    fn skip_ws(&mut self) {
        while self.pos < self.bytes.len()
            && matches!(self.bytes[self.pos], b' ' | b'\t' | b'\r' | b'\n')
        {
            self.pos += 1;
        }
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn parse_value(&mut self, depth: usize) -> Result<Value, EqGuardError> {
        if depth > self.lim.max_depth {
            return Err(EqGuardError::payload(
                "payload.too_deep",
                format!("nesting deeper than {}", self.lim.max_depth),
            ));
        }
        self.skip_ws();
        let Some(byte) = self.peek() else {
            return Err(self.invalid("unexpected end of input"));
        };
        if self.text[self.pos..].starts_with("NaN")
            || self.text[self.pos..].starts_with("Infinity")
            || self.text[self.pos..].starts_with("-Infinity")
        {
            return Err(EqGuardError::payload("payload.json.non_finite", "non-finite constant"));
        }
        match byte {
            b'{' => self.parse_object(depth),
            b'[' => self.parse_array(depth),
            b'"' => self.parse_string().map(Value::String),
            b't' => self.parse_literal("true", Value::Bool(true)),
            b'f' => self.parse_literal("false", Value::Bool(false)),
            b'n' => self.parse_literal("null", Value::Null),
            b'-' | b'0'..=b'9' => self.parse_number(),
            _ => Err(self.invalid("unexpected character")),
        }
    }

    fn parse_literal(&mut self, literal: &str, value: Value) -> Result<Value, EqGuardError> {
        if self.text[self.pos..].starts_with(literal) {
            self.pos += literal.len();
            Ok(value)
        } else {
            Err(self.invalid("invalid literal"))
        }
    }

    fn parse_object(&mut self, depth: usize) -> Result<Value, EqGuardError> {
        self.pos += 1; // '{'
        let mut map = Map::new();
        self.skip_ws();
        if self.peek() == Some(b'}') {
            self.pos += 1;
            return Ok(Value::Object(map));
        }
        loop {
            self.skip_ws();
            if self.peek() != Some(b'"') {
                return Err(self.invalid("object key must be a string"));
            }
            let key = self.parse_string()?;
            if key.chars().count() > self.lim.max_key_length {
                return Err(EqGuardError::payload("payload.key_too_long", "key exceeds limit"));
            }
            if map.contains_key(&key) {
                return Err(EqGuardError::payload(
                    "payload.json.duplicate_key",
                    format!("duplicate key {:?}", key),
                ));
            }
            self.skip_ws();
            if self.peek() != Some(b':') {
                return Err(self.invalid("expected ':'"));
            }
            self.pos += 1;
            let value = self.parse_value(depth + 1)?;
            map.insert(key, value);
            if map.len() > self.lim.max_keys_per_object {
                return Err(EqGuardError::payload("payload.too_many_keys", "object has too many keys"));
            }
            self.skip_ws();
            match self.peek() {
                Some(b',') => {
                    self.pos += 1;
                }
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(Value::Object(map));
                }
                _ => return Err(self.invalid("expected ',' or '}'")),
            }
        }
    }

    fn parse_array(&mut self, depth: usize) -> Result<Value, EqGuardError> {
        self.pos += 1; // '['
        let mut items = Vec::new();
        self.skip_ws();
        if self.peek() == Some(b']') {
            self.pos += 1;
            return Ok(Value::Array(items));
        }
        loop {
            let value = self.parse_value(depth + 1)?;
            items.push(value);
            if items.len() > self.lim.max_array_items {
                return Err(EqGuardError::payload("payload.too_many_items", "array exceeds limit"));
            }
            self.skip_ws();
            match self.peek() {
                Some(b',') => {
                    self.pos += 1;
                }
                Some(b']') => {
                    self.pos += 1;
                    return Ok(Value::Array(items));
                }
                _ => return Err(self.invalid("expected ',' or ']'")),
            }
        }
    }

    fn parse_hex4(&mut self) -> Result<u32, EqGuardError> {
        if self.pos + 4 > self.bytes.len() {
            return Err(self.invalid("truncated unicode escape"));
        }
        let slice = &self.text[self.pos..self.pos + 4];
        let value = u32::from_str_radix(slice, 16).map_err(|_| self.invalid("invalid unicode escape"))?;
        self.pos += 4;
        Ok(value)
    }

    fn parse_string(&mut self) -> Result<String, EqGuardError> {
        self.pos += 1; // opening quote
        let mut out = String::new();
        loop {
            let Some(byte) = self.peek() else {
                return Err(self.invalid("unterminated string"));
            };
            match byte {
                b'"' => {
                    self.pos += 1;
                    if out.chars().count() > self.lim.max_string_length {
                        return Err(EqGuardError::payload("payload.string_too_long", "string exceeds limit"));
                    }
                    return Ok(out);
                }
                b'\\' => {
                    self.pos += 1;
                    let Some(esc) = self.peek() else {
                        return Err(self.invalid("unterminated escape"));
                    };
                    self.pos += 1;
                    match esc {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{08}'),
                        b'f' => out.push('\u{0c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let code = self.parse_hex4()?;
                            if (0xd800..0xdc00).contains(&code) {
                                if self.peek() == Some(b'\\') && self.bytes.get(self.pos + 1) == Some(&b'u') {
                                    self.pos += 2;
                                    let low = self.parse_hex4()?;
                                    if !(0xdc00..0xe000).contains(&low) {
                                        return Err(self.invalid("invalid surrogate pair"));
                                    }
                                    let combined = 0x10000 + ((code - 0xd800) << 10) + (low - 0xdc00);
                                    out.push(char::from_u32(combined).ok_or_else(|| self.invalid("invalid code point"))?);
                                } else {
                                    return Err(self.invalid("unpaired surrogate"));
                                }
                            } else if (0xdc00..0xe000).contains(&code) {
                                return Err(self.invalid("unpaired surrogate"));
                            } else {
                                out.push(char::from_u32(code).ok_or_else(|| self.invalid("invalid code point"))?);
                            }
                        }
                        _ => return Err(self.invalid("invalid escape")),
                    }
                }
                b if b < 0x20 => return Err(self.invalid("control character in string")),
                _ => {
                    let ch = self.text[self.pos..].chars().next().unwrap();
                    out.push(ch);
                    self.pos += ch.len_utf8();
                }
            }
        }
    }

    fn parse_number(&mut self) -> Result<Value, EqGuardError> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        let int_start = self.pos;
        while self.peek().map(|b| b.is_ascii_digit()).unwrap_or(false) {
            self.pos += 1;
        }
        let int_digits = self.pos - int_start;
        if int_digits == 0 {
            return Err(self.invalid("invalid number"));
        }
        if int_digits > 1 && self.bytes[int_start] == b'0' {
            return Err(self.invalid("leading zero in number"));
        }
        let mut frac_digits = 0usize;
        let mut is_float = false;
        if self.peek() == Some(b'.') {
            is_float = true;
            self.pos += 1;
            let frac_start = self.pos;
            while self.peek().map(|b| b.is_ascii_digit()).unwrap_or(false) {
                self.pos += 1;
            }
            frac_digits = self.pos - frac_start;
            if frac_digits == 0 {
                return Err(self.invalid("invalid fraction"));
            }
        }
        if matches!(self.peek(), Some(b'e') | Some(b'E')) {
            is_float = true;
            self.pos += 1;
            if matches!(self.peek(), Some(b'+') | Some(b'-')) {
                self.pos += 1;
            }
            let exp_start = self.pos;
            while self.peek().map(|b| b.is_ascii_digit()).unwrap_or(false) {
                self.pos += 1;
            }
            if self.pos == exp_start {
                return Err(self.invalid("invalid exponent"));
            }
        }
        let raw = &self.text[start..self.pos];
        if int_digits + frac_digits > self.lim.max_number_digits {
            return Err(EqGuardError::payload("payload.number_too_large", "number has too many digits"));
        }
        if is_float {
            let value: f64 = raw.parse().map_err(|_| self.invalid("invalid number"))?;
            if !value.is_finite() {
                return Err(EqGuardError::payload("payload.number_too_large", "number is out of range"));
            }
            Ok(Value::Number(Number::from_f64(value).ok_or_else(|| self.invalid("invalid number"))?))
        } else {
            match raw.parse::<i64>() {
                Ok(i) => Ok(Value::Number(Number::from(i))),
                Err(_) => Err(EqGuardError::payload("payload.number_too_large", "integer has too many digits")),
            }
        }
    }
}

fn measure_value(value: &Value, lim: &PayloadLimits) -> Result<Map<String, Value>, EqGuardError> {
    let mut nodes = 0usize;
    let mut max_depth = 0usize;
    let mut max_string = 0usize;
    let mut stack: Vec<(&Value, usize)> = vec![(value, 0)];
    while let Some((item, depth)) = stack.pop() {
        nodes += 1;
        if nodes > lim.max_nodes {
            return Err(EqGuardError::payload(
                "payload.too_many_nodes",
                format!("more than {} nodes", lim.max_nodes),
            ));
        }
        if depth > lim.max_depth {
            return Err(EqGuardError::payload(
                "payload.too_deep",
                format!("nesting deeper than {}", lim.max_depth),
            ));
        }
        if depth > max_depth {
            max_depth = depth;
        }
        match item {
            Value::Object(map) => {
                if map.len() > lim.max_keys_per_object {
                    return Err(EqGuardError::payload("payload.too_many_keys", "object has too many keys"));
                }
                for (key, value) in map {
                    if key.chars().count() > lim.max_key_length {
                        return Err(EqGuardError::payload("payload.key_too_long", "key exceeds limit"));
                    }
                    max_string = max_string.max(key.chars().count());
                    stack.push((value, depth + 1));
                }
            }
            Value::Array(items) => {
                if items.len() > lim.max_array_items {
                    return Err(EqGuardError::payload("payload.too_many_items", "array exceeds limit"));
                }
                for value in items {
                    stack.push((value, depth + 1));
                }
            }
            Value::String(text) => {
                if text.chars().count() > lim.max_string_length {
                    return Err(EqGuardError::payload("payload.string_too_long", "string exceeds limit"));
                }
                max_string = max_string.max(text.chars().count());
            }
            Value::Number(number) => {
                if number.as_f64().map(|f| !f.is_finite()).unwrap_or(false) {
                    return Err(EqGuardError::payload("payload.json.non_finite", "non-finite number"));
                }
            }
            _ => {}
        }
    }
    let mut out = Map::new();
    out.insert("nodes".to_string(), Value::from(nodes as i64));
    out.insert("max_depth".to_string(), Value::from(max_depth as i64));
    out.insert("max_string".to_string(), Value::from(max_string as i64));
    Ok(out)
}

/// Decode JSON bytes/text under the payload limits.
pub fn parse_json_payload(data: &[u8], limits: Option<&PayloadLimits>) -> Result<Value, EqGuardError> {
    let default = default_payload_limits();
    let lim = limits.unwrap_or(&default);
    if data.len() > lim.max_bytes {
        return Err(EqGuardError::payload(
            "payload.too_large",
            format!("payload exceeds {} bytes", lim.max_bytes),
        ));
    }
    let text = std::str::from_utf8(data)
        .map_err(|err| EqGuardError::payload("payload.encoding", format!("payload is not UTF-8: {}", err)))?;
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    prescan_depth(text, lim.max_depth)?;
    let mut parser = JsonParser { text, bytes: text.as_bytes(), pos: 0, lim };
    let value = parser.parse_value(0)?;
    parser.skip_ws();
    if parser.pos != parser.bytes.len() {
        return Err(parser.invalid("trailing characters"));
    }
    measure_value(&value, lim)?;
    Ok(value)
}

// ---------------------------------------------------------------------------
// Schema checks and verdicts
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub struct PayloadVerdict {
    pub status: String,
    pub reasons: Vec<String>,
    pub integrity: String,
    pub digest: Option<String>,
    pub stored_digest: Option<String>,
    pub id: Option<String>,
    pub rev: Option<i64>,
    pub kind: Option<String>,
    pub bytes_in: usize,
    pub record: Option<Value>,
    pub details: Vec<String>,
}

impl PayloadVerdict {
    pub fn new(status: &str, reasons: Vec<String>) -> Self {
        Self {
            status: status.to_string(),
            reasons,
            integrity: "absent".to_string(),
            digest: None,
            stored_digest: None,
            id: None,
            rev: None,
            kind: None,
            bytes_in: 0,
            record: None,
            details: Vec::new(),
        }
    }

    /// The decoded record, only when the verdict is `own`.
    pub fn safe_record(&self) -> Option<&Value> {
        if self.status == "own" {
            self.record.as_ref()
        } else {
            None
        }
    }

    pub fn trusted(&self) -> bool {
        self.status == "own"
    }

    pub fn to_json(&self, include_record: bool) -> Value {
        let mut map = Map::new();
        map.insert("status".into(), Value::from(self.status.clone()));
        map.insert(
            "reasons".into(),
            Value::Array(self.reasons.iter().map(|r| Value::from(r.clone())).collect()),
        );
        map.insert("integrity".into(), Value::from(self.integrity.clone()));
        map.insert(
            "digest".into(),
            self.digest.clone().map(Value::from).unwrap_or(Value::Null),
        );
        map.insert(
            "stored_digest".into(),
            self.stored_digest.clone().map(Value::from).unwrap_or(Value::Null),
        );
        map.insert("id".into(), self.id.clone().map(Value::from).unwrap_or(Value::Null));
        map.insert("rev".into(), self.rev.map(Value::from).unwrap_or(Value::Null));
        map.insert("kind".into(), self.kind.clone().map(Value::from).unwrap_or(Value::Null));
        map.insert("bytes".into(), Value::from(self.bytes_in as i64));
        if !self.details.is_empty() {
            map.insert(
                "details".into(),
                Value::Array(self.details.iter().map(|d| Value::from(d.clone())).collect()),
            );
        }
        if include_record {
            if let Some(record) = &self.record {
                map.insert("record".into(), record.clone());
            }
        }
        Value::Object(map)
    }
}

fn is_number(value: &Value) -> bool {
    value.is_number()
}

fn validate_record(
    record: &Map<String, Value>,
    lim: &PayloadLimits,
    strict: bool,
) -> Vec<(&'static str, String)> {
    let mut issues: Vec<(&'static str, String)> = Vec::new();
    let mut add = |code: &'static str, msg: &str| issues.push((code, msg.to_string()));
    if let Some(fmt) = record.get("format") {
        let ok = match fmt {
            Value::String(text) => FORMAT_MARKERS.contains(&text.as_str()) || text.starts_with("formularly-"),
            _ => false,
        };
        if !ok {
            add("payload.format_unknown", "unknown format");
        }
    }
    if let Some(ver) = record.get("version") {
        let ok = matches!(ver, Value::Number(n) if n.is_i64() && (1..=99).contains(&n.as_i64().unwrap()));
        if !ok {
            add("payload.schema.version", "version must be an integer between 1 and 99");
        }
    }
    match record.get("id") {
        Some(Value::String(ident)) => {
            if ident.is_empty() || ident.chars().count() > lim.max_id_length || !is_valid_id(ident) {
                add("payload.schema.id", "id must be a short identifier");
            }
        }
        Some(_) => add("payload.schema.id", "id must be a short identifier"),
        None => {
            if strict {
                add("payload.schema.id_missing", "id is required");
            }
        }
    }
    match record.get("rev") {
        Some(Value::Number(n)) if n.is_i64() => {
            let rev = n.as_i64().unwrap();
            if !(0..=lim.max_rev).contains(&rev) {
                add("payload.schema.rev", "rev must be a non-negative integer");
            }
        }
        Some(_) => add("payload.schema.rev", "rev must be a non-negative integer"),
        None => {
            if strict {
                add("payload.schema.rev_missing", "rev is required");
            }
        }
    }
    match record.get("kind") {
        Some(Value::String(kind)) if KINDS.contains(&kind.as_str()) => {}
        Some(_) => add("payload.schema.kind", "kind must be inline or display"),
        None => {
            if strict {
                add("payload.schema.kind_missing", "kind is required");
            }
        }
    }
    match record.get("ast") {
        Some(Value::Object(ast)) => {
            if let Some(ast_type) = ast.get("type") {
                if ast_type.as_str() != Some("math") {
                    add("payload.schema.ast_type", "ast root type must be math");
                }
            }
            if let Some(children) = ast.get("children") {
                if !children.is_array() {
                    add("payload.schema.ast_children", "ast children must be a list");
                }
            }
            if let Some(version) = ast.get("version") {
                if !matches!(version, Value::Number(n) if n.is_i64()) {
                    add("payload.schema.ast_version", "ast version must be an integer");
                }
            }
            if ast.contains_key("width") || ast.contains_key("height") {
                add("payload.schema.ast_layout", "layout numbers belong in meta");
            }
        }
        Some(_) => add("payload.schema.ast", "ast must be a JSON object"),
        None => add("payload.schema.ast", "ast must be a JSON object"),
    }
    for key in ["meta", "metadata", "style", "anchor", "assets", "extra", "render"] {
        if let Some(value) = record.get(key) {
            if !value.is_object() {
                add("payload.schema.meta", &format!("{} must be a JSON object", key));
            }
        }
    }
    if let Some(value) = record.get("numbering") {
        if !value.is_null() && !value.is_object() {
            add("payload.schema.meta", "numbering must be a JSON object or null");
        }
    }
    if let Some(value) = record.get("latex") {
        if !value.is_null() && !value.is_string() {
            add("payload.schema.text", "latex must be a string or null");
        }
    }
    for key in ["created", "updated"] {
        if let Some(value) = record.get(key) {
            if !value.is_string() {
                add("payload.schema.text", &format!("{} must be a string", key));
            }
        }
    }
    if let Some(value) = record.get("schema") {
        if !value.is_string() {
            add("payload.schema.version", "schema must be a string");
        }
    }
    if let Some(stored_ast) = record.get("ast_sha256") {
        match stored_ast {
            Value::String(text) if is_hex64(&text.to_lowercase()) => {
                if let Some(Value::Object(_)) = record.get("ast") {
                    match ast_digest(record.get("ast").unwrap(), Some(lim)) {
                        Ok(actual) => {
                            if actual != text.to_lowercase() {
                                add("payload.ast_hash_mismatch", "ast_sha256 does not match the AST");
                            }
                        }
                        Err(err) => add(err.code, &err.message),
                    }
                }
            }
            _ => add("payload.schema.ast_hash", "ast_sha256 must be a SHA-256 hex digest"),
        }
    }
    for key in ["width", "height", "baseline"] {
        let container = match record.get("meta") {
            Some(Value::Object(meta)) => Some(meta),
            _ => None,
        };
        for source in [Some(record), container] {
            if let Some(map) = source {
                if let Some(val) = map.get(key) {
                    let ok = is_number(val)
                        && val
                            .as_f64()
                            .map(|f| f.is_finite() && (0.0..=1e7).contains(&f))
                            .unwrap_or(false);
                    if !ok {
                        add("payload.schema.size", &format!("{} must be a finite non-negative number", key));
                    }
                }
            }
        }
    }
    if let Some(src) = record.get("source") {
        let ok = matches!(src, Value::String(text) if text.chars().count() <= 128);
        if !ok {
            add("payload.schema.source", "source must be a short string");
        }
    }
    for key in ["semantic_hash", "format_hash", "ommlSha256"] {
        if let Some(value) = record.get(key) {
            if !value.is_null() && value.as_str() != Some("") {
                let ok = matches!(value, Value::String(text) if is_hex64(&text.to_lowercase()));
                if !ok {
                    add("payload.schema.hash", &format!("{} must be a SHA-256 hex digest", key));
                }
            }
        }
    }
    issues
}

fn claims_own(obj: &Value) -> bool {
    let map = match obj {
        Value::Object(map) => map,
        _ => return false,
    };
    if let Some(Value::String(fmt)) = map.get("format") {
        if FORMAT_MARKERS.contains(&fmt.as_str()) || fmt.starts_with("formularly") {
            return true;
        }
    }
    map.contains_key("ast") || map.contains_key("equation")
}

/// Validate a decoded payload record and check its stored digest.
pub fn verify_record(
    record: &Value,
    limits: Option<&PayloadLimits>,
    expected_digest: Option<&str>,
) -> PayloadVerdict {
    let default = default_payload_limits();
    let lim = limits.unwrap_or(&default);
    let map = match record {
        Value::Object(map) => map,
        _ => return PayloadVerdict::new("damaged", vec!["payload.schema.not_object".to_string()]),
    };
    let strict = matches!(map.get("format"), Some(Value::String(fmt)) if FORMAT_MARKERS.contains(&fmt.as_str()));
    let issues = validate_record(map, lim, strict);
    let mut reasons: Vec<String> = issues.iter().map(|(code, _)| code.to_string()).collect();
    let mut details: Vec<String> = issues.iter().filter(|(_, msg)| !msg.is_empty()).map(|(_, msg)| msg.clone()).collect();
    let (stored_opt, problem) = extract_digest(record);
    let mut stored = stored_opt.clone();
    if let Some(code) = problem {
        reasons.push(code.to_string());
    }
    let mut computed: Option<String> = None;
    match record_digest(record, Some(lim)) {
        Ok(digest) => computed = Some(digest),
        Err(err) => {
            reasons.push(err.code.to_string());
            details.push(err.message.clone());
        }
    }
    let mut integrity = "absent".to_string();
    if let Some(hashes) = map.get("hashes") {
        if !hashes.is_object() {
            reasons.push("payload.schema.hash".to_string());
        } else if let Value::Object(hashes) = hashes {
            for key in ["ast", "semantic", "format", "payload"] {
                if let Some(value) = hashes.get(key) {
                    let ok = matches!(value, Value::String(text) if is_hex64(&text.to_lowercase()));
                    if !ok {
                        reasons.push("payload.schema.hash".to_string());
                    }
                }
            }
            let hp = hashes.get("payload").and_then(|v| v.as_str()).map(|s| s.to_lowercase());
            if let Some(hash) = hp.as_deref().filter(|h| is_hex64(h)) {
                match payload_hash_short(record, Some(lim)) {
                    Ok(short_digest) => {
                        if short_digest != hash {
                            reasons.push("payload.digest_mismatch".to_string());
                            integrity = "mismatch".to_string();
                        } else if integrity != "mismatch" {
                            integrity = "verified".to_string();
                        }
                        if stored.is_none() {
                            stored = Some(hash.to_string());
                            computed = Some(short_digest);
                        }
                    }
                    Err(err) => {
                        reasons.push(err.code.to_string());
                        details.push(err.message.clone());
                    }
                }
            }
            if let Some(ha) = hashes.get("ast").and_then(|v| v.as_str()) {
                let ha = ha.to_lowercase();
                if is_hex64(&ha) {
                    if let Some(ast) = map.get("ast") {
                        if ast.is_object() {
                            match ast_digest_short(ast, Some(lim)) {
                                Ok(short_ast) => {
                                    if short_ast != ha {
                                        reasons.push("payload.ast_hash_mismatch".to_string());
                                    }
                                }
                                Err(err) => reasons.push(err.code.to_string()),
                            }
                        }
                    }
                }
            }
        }
    }
    let mut expected: Option<String> = None;
    if let Some(expected_digest) = expected_digest {
        let normalised = expected_digest.trim().to_lowercase();
        if is_hex64(&normalised) {
            expected = Some(normalised);
        } else {
            reasons.push("payload.digest_invalid".to_string());
        }
    }
    let target = stored.clone().or_else(|| expected.clone());
    if let (Some(s), Some(c), Some(e)) = (&stored, &computed, &expected) {
        if s != e {
            reasons.push("payload.digest_conflict".to_string());
        }
        let _ = c;
    }
    if let (Some(target), Some(computed)) = (&target, &computed) {
        if computed == target && problem.is_none() {
            integrity = "verified".to_string();
        } else if computed != target {
            integrity = "mismatch".to_string();
            reasons.push("payload.digest_mismatch".to_string());
        } else {
            integrity = "invalid".to_string();
        }
    } else if problem.is_some() {
        integrity = "invalid".to_string();
    }
    let ident = map.get("id").and_then(|v| v.as_str()).map(|s| s.to_string());
    let rev = map.get("rev").and_then(|v| v.as_i64());
    let kind = map
        .get("kind")
        .and_then(|v| v.as_str())
        .filter(|k| KINDS.contains(k))
        .map(|k| k.to_string());
    if !reasons.is_empty() {
        let structural: Vec<&String> = reasons
            .iter()
            .filter(|r| *r != "payload.digest_mismatch" && *r != "payload.ast_hash_mismatch")
            .collect();
        let status = if integrity == "mismatch" && structural.is_empty() && problem.is_none() {
            "tampered"
        } else {
            "damaged"
        };
        return PayloadVerdict {
            status: status.to_string(),
            reasons: dedup(reasons),
            integrity,
            digest: computed,
            stored_digest: stored.or(expected),
            id: ident,
            rev,
            kind,
            bytes_in: 0,
            record: Some(record.clone()),
            details,
        };
    }
    PayloadVerdict {
        status: "own".to_string(),
        reasons: Vec::new(),
        integrity,
        digest: computed,
        stored_digest: stored.or(expected),
        id: ident,
        rev,
        kind,
        bytes_in: 0,
        record: Some(record.clone()),
        details,
    }
}

fn lstrip_bytes(data: &[u8]) -> &[u8] {
    let mut start = 0;
    while start < data.len() {
        let b = data[start];
        if b == 0xef && data[start..].starts_with(&[0xef, 0xbb, 0xbf]) {
            start += 3;
            continue;
        }
        if matches!(b, b' ' | b'\t' | b'\r' | b'\n') {
            start += 1;
            continue;
        }
        break;
    }
    &data[start..]
}

fn sniff_text(raw: &[u8]) -> String {
    if raw.starts_with(&[0xff, 0xfe]) || raw.starts_with(&[0xfe, 0xff]) {
        let big_endian = raw.starts_with(&[0xfe, 0xff]);
        let body = &raw[2..raw.len().min(16384)];
        let mut units = Vec::new();
        for pair in body.chunks_exact(2) {
            units.push(if big_endian {
                u16::from_be_bytes([pair[0], pair[1]])
            } else {
                u16::from_le_bytes([pair[0], pair[1]])
            });
        }
        return String::from_utf16_lossy(&units);
    }
    let body = raw.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(raw);
    let body = &body[..body.len().min(8192)];
    String::from_utf8_lossy(body).into_owned()
}

fn claims_own_text(text: &str) -> bool {
    let low = text.to_lowercase();
    ["\"ast\"", "\"format\"", "\"schema\"", "\"payload\"", "\"equation\""]
        .iter()
        .any(|marker| low.contains(marker))
}

fn utf16le_contains(raw: &[u8], needle: &str) -> bool {
    let encoded: Vec<u8> = needle.encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
    raw.windows(encoded.len()).any(|window| window == encoded)
}

/// Classify bytes as an own, tampered, damaged or foreign payload.
pub fn classify_bytes(
    data: &[u8],
    limits: Option<&PayloadLimits>,
    expected_digest: Option<&str>,
) -> PayloadVerdict {
    let default = default_payload_limits();
    let lim = limits.unwrap_or(&default);
    let size = data.len();
    if size == 0 {
        let mut verdict = PayloadVerdict::new("unknown", vec!["payload.empty".to_string()]);
        verdict.bytes_in = 0;
        return verdict;
    }
    let stripped = lstrip_bytes(data);
    if stripped.starts_with(&OLE_MAGIC) {
        let mut reasons = vec!["payload.foreign.ole".to_string()];
        if utf16le_contains(data, "Formularly.Equation") || data.windows(19).any(|w| w == b"Formularly.Equation") {
            reasons.push("payload.foreign.ole_formularly".to_string());
        }
        if utf16le_contains(data, "Equation.DSMT4")
            || data.windows(14).any(|w| w == b"Equation.DSMT4")
            || data.windows(15).any(|w| w == b"Equation Native")
            || data.windows(8).any(|w| w == b"\x4d\x61\x74\x68\x54\x79\x70\x65")
        {
            reasons.push("payload.foreign.mtef".to_string());
        }
        let mut verdict = PayloadVerdict::new("foreign", reasons);
        verdict.bytes_in = size;
        return verdict;
    }
    if stripped.starts_with(b"PK\x03\x04") {
        let mut verdict = PayloadVerdict::new("foreign", vec!["payload.foreign.zip".to_string()]);
        verdict.bytes_in = size;
        return verdict;
    }
    if stripped.starts_with(b"{\\rtf") {
        let mut verdict = PayloadVerdict::new("foreign", vec!["payload.foreign.rtf".to_string()]);
        verdict.bytes_in = size;
        return verdict;
    }
    let head = sniff_text(data);
    let head = head.trim_start();
    if head.starts_with('<') {
        let low: String = head.chars().take(8192).collect::<String>().to_lowercase();
        let code = if low.contains("<html") || low.contains("<!doctype html") {
            "payload.foreign.html"
        } else if low.contains("omath") || low.contains("officedocument/2006/math") {
            "payload.foreign.omml"
        } else if low.contains("<svg") {
            "payload.foreign.svg"
        } else {
            "payload.foreign.xml"
        };
        let mut verdict = PayloadVerdict::new("foreign", vec![code.to_string()]);
        verdict.bytes_in = size;
        return verdict;
    }
    if size > lim.max_bytes {
        let mut verdict = PayloadVerdict::new("damaged", vec!["payload.too_large".to_string()]);
        verdict.bytes_in = size;
        return verdict;
    }
    let obj = match parse_json_payload(data, Some(lim)) {
        Ok(obj) => obj,
        Err(err) => {
            let reason = err.code;
            if matches!(
                reason,
                "payload.too_large"
                    | "payload.too_deep"
                    | "payload.too_many_nodes"
                    | "payload.string_too_long"
                    | "payload.key_too_long"
                    | "payload.too_many_keys"
                    | "payload.too_many_items"
                    | "payload.number_too_large"
            ) {
                let mut verdict = PayloadVerdict::new("damaged", vec![reason.to_string()]);
                verdict.bytes_in = size;
                verdict.details = vec![err.message];
                return verdict;
            }
            let text = String::from_utf8_lossy(&stripped[..stripped.len().min(2048)]).into_owned();
            let first = stripped.first().copied();
            let status = if claims_own_text(&text) || first == Some(b'{') || first == Some(b'[') {
                "damaged"
            } else {
                "unknown"
            };
            let mut verdict = PayloadVerdict::new(status, vec![reason.to_string()]);
            verdict.bytes_in = size;
            verdict.details = vec![err.message];
            return verdict;
        }
    };
    let map = match &obj {
        Value::Object(map) => map,
        _ => {
            let mut verdict = PayloadVerdict::new("unknown", vec!["payload.unknown_json".to_string()]);
            verdict.bytes_in = size;
            return verdict;
        }
    };
    // A wrapper envelope may carry the record under "payload".
    if let (Some(Value::Object(_)), Some(Value::String(fmt))) = (map.get("payload"), map.get("format")) {
        if (FORMAT_MARKERS.contains(&fmt.as_str()) || fmt.starts_with("formularly-")) && !map.contains_key("ast") {
            let inner = map.get("payload").unwrap().clone();
            let mut outer_problem: Option<String> = None;
            let (stored_outer, problem) = extract_digest(&obj);
            if let Some(code) = problem {
                outer_problem = Some(code.to_string());
            } else if let Some(stored_outer) = &stored_outer {
                match record_digest(&obj, Some(lim)) {
                    Ok(computed_outer) => {
                        if &computed_outer != stored_outer {
                            let verdict = verify_record(&inner, Some(lim), expected_digest);
                            let mut reasons = vec!["envelope.digest_mismatch".to_string()];
                            reasons.extend(verdict.reasons.clone());
                            return PayloadVerdict {
                                status: "tampered".to_string(),
                                reasons: dedup(reasons),
                                integrity: "mismatch".to_string(),
                                digest: verdict.digest,
                                stored_digest: Some(stored_outer.clone()),
                                id: verdict.id,
                                rev: verdict.rev,
                                kind: verdict.kind,
                                bytes_in: size,
                                record: Some(inner),
                                details: verdict.details,
                            };
                        }
                    }
                    Err(err) => outer_problem = Some(err.code.to_string()),
                }
            }
            if let Some(code) = outer_problem {
                let mut verdict = PayloadVerdict::new("damaged", vec![code]);
                verdict.bytes_in = size;
                verdict.record = Some(inner);
                return verdict;
            }
            let mut verdict = verify_record(&inner, Some(lim), expected_digest);
            verdict.bytes_in = size;
            return verdict;
        }
    }
    if !claims_own(&obj) {
        let reasons = if map.get("format").map(|v| v.is_string()).unwrap_or(false) {
            vec!["payload.foreign.json".to_string()]
        } else {
            vec!["payload.unknown_json".to_string()]
        };
        let status = if map.get("format").map(|v| v.is_string()).unwrap_or(false) {
            "foreign"
        } else {
            "unknown"
        };
        let mut verdict = PayloadVerdict::new(status, reasons);
        verdict.bytes_in = size;
        return verdict;
    }
    let mut verdict = verify_record(&obj, Some(lim), expected_digest);
    verdict.bytes_in = size;
    verdict
}

/// Classify bytes, text or an already-decoded record.
pub fn verify_payload(
    data: &Value,
    limits: Option<&PayloadLimits>,
    expected_digest: Option<&str>,
) -> PayloadVerdict {
    if data.is_object() {
        return verify_record(data, limits, expected_digest);
    }
    let bytes = serde_json::to_vec(data).unwrap_or_default();
    classify_bytes(&bytes, limits, expected_digest)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample_ast(text: &str) -> Value {
        json!({"version": 1, "type": "math", "style": "inline",
               "children": [{"type": "char", "value": text, "role": "variable"}]})
    }

    fn sample_record() -> Value {
        json!({
            "id": "eq_0123456789AB",
            "rev": 2,
            "kind": "inline",
            "source": "editor",
            "ast": sample_ast("x"),
            "meta": {"width": 20.0, "height": 10.0, "baseline": 3.0},
        })
    }

    #[test]
    fn key_order_and_compact_separators() {
        let a = json!({"b": 1, "a": {"z": [1, 2], "y": "é"}});
        let b = json!({"a": {"y": "é", "z": [1, 2]}, "b": 1});
        assert_eq!(canonical_json(&a, None).unwrap(), canonical_json(&b, None).unwrap());
        assert_eq!(
            String::from_utf8(canonical_json(&a, None).unwrap()).unwrap(),
            "{\"a\":{\"y\":\"é\",\"z\":[1,2]},\"b\":1}"
        );
    }

    #[test]
    fn integral_floats_become_integers() {
        assert_eq!(
            canonical_json(&json!({"w": 42.0, "h": 18.5}), None).unwrap(),
            b"{\"h\":18.5,\"w\":42}".to_vec()
        );
        assert_eq!(canonical_json(&json!({"n": -0.0}), None).unwrap(), b"{\"n\":0}".to_vec());
    }

    #[test]
    fn seal_verify_cycle() {
        let record = sample_record();
        let sealed = seal_payload(&record, None).unwrap();
        assert_eq!(sealed["format"], "formularly-equation");
        assert_eq!(sealed["version"], 1);
        let digest = sealed["sha256"].as_str().unwrap();
        assert!(is_hex64(digest));
        assert_eq!(seal_payload(&record, None).unwrap()["sha256"], sealed["sha256"]);
        let verdict = classify_bytes(&seal_payload_bytes(&record, None).unwrap(), None, None);
        assert_eq!(verdict.status, "own");
        assert_eq!(verdict.integrity, "verified");
        assert_eq!(verdict.id.as_deref(), Some("eq_0123456789AB"));
        assert_eq!(verdict.rev, Some(2));
        assert_eq!(verdict.safe_record().unwrap()["ast"], record["ast"]);
    }

    #[test]
    fn tampering_any_field_is_detected() {
        let sealed = seal_payload(&sample_record(), None).unwrap();
        let mutations: Vec<Box<dyn Fn(&mut Value)>> = vec![
            Box::new(|r| r["ast"]["children"][0]["value"] = json!("y")),
            Box::new(|r| r["rev"] = json!(3)),
            Box::new(|r| r["meta"]["width"] = json!(21)),
            Box::new(|r| r["id"] = json!("eq_AAAAAAAAAAAA")),
        ];
        for mutate in mutations {
            let mut bad = sealed.clone();
            mutate(&mut bad);
            let verdict = classify_bytes(&canonical_json(&bad, None).unwrap(), None, None);
            assert_eq!(verdict.status, "tampered");
            assert_eq!(verdict.integrity, "mismatch");
            assert!(verdict.reasons.contains(&"payload.digest_mismatch".to_string()));
            assert!(verdict.safe_record().is_none());
        }
    }

    #[test]
    fn unsigned_bare_record_is_own_with_absent_integrity() {
        let verdict = classify_bytes(&canonical_json(&sample_record(), None).unwrap(), None, None);
        assert_eq!(verdict.status, "own");
        assert_eq!(verdict.integrity, "absent");
        assert_eq!(verdict.safe_record().unwrap()["id"], "eq_0123456789AB");
    }

    #[test]
    fn expected_digest_verifies_unsigned_record() {
        let record = sample_record();
        let digest = record_digest(&record, None).unwrap();
        let verdict = verify_record(&record, None, Some(&digest));
        assert_eq!(verdict.status, "own");
        assert_eq!(verdict.integrity, "verified");
        let wrong = verify_record(&record, None, Some(&"0".repeat(64)));
        assert_eq!(wrong.status, "tampered");
    }

    #[test]
    fn integrity_object_form() {
        let record = sample_record();
        let digest = record_digest(&record, None).unwrap();
        let mut with = record.clone();
        with["integrity"] = json!({"algorithm": "sha256", "digest": digest});
        let verdict = verify_record(&with, None, None);
        assert_eq!(verdict.status, "own");
        assert_eq!(verdict.integrity, "verified");
        with["integrity"] = json!({"algorithm": "md5", "digest": digest});
        let verdict = verify_record(&with, None, None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.digest_algorithm".to_string()));
    }

    #[test]
    fn digest_format_problems() {
        let mut record = sample_record();
        record["sha256"] = json!("not-a-digest");
        let verdict = verify_record(&record, None, None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.digest_invalid".to_string()));
        let mut record = sample_record();
        record["sha256"] = json!("a".repeat(64));
        record["integrity"] = json!({"algorithm": "sha256", "digest": "b".repeat(64)});
        let verdict = verify_record(&record, None, None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.digest_conflict".to_string()));
    }

    #[test]
    fn wrapper_envelope() {
        let inner = sample_record();
        let mut envelope = json!({"format": "formularly-equation", "version": 1, "payload": inner});
        envelope["sha256"] = json!(record_digest(&envelope, None).unwrap());
        let verdict = classify_bytes(&canonical_json(&envelope, None).unwrap(), None, None);
        assert_eq!(verdict.status, "own");
        assert_eq!(verdict.id.as_deref(), Some("eq_0123456789AB"));
        envelope["payload"]["rev"] = json!(9);
        let verdict = classify_bytes(&canonical_json(&envelope, None).unwrap(), None, None);
        assert_eq!(verdict.status, "tampered");
        assert!(verdict.reasons.contains(&"envelope.digest_mismatch".to_string()));
    }

    #[test]
    fn ast_digest_ignores_metadata() {
        let record = sample_record();
        let ast = record["ast"].clone();
        let without_style = json!({"children": ast["children"], "type": "math", "version": 1, "style": "inline"});
        assert_eq!(ast_digest(&ast, None).unwrap(), ast_digest(&without_style, None).unwrap());
    }

    #[test]
    fn strict_envelope_requires_core_fields() {
        let record = seal_payload(&sample_record(), None).unwrap();
        for field in ["id", "rev", "kind", "ast"] {
            let mut bad = record.as_object().unwrap().clone();
            bad.remove(field);
            let bad = if field != "ast" {
                seal_payload(&Value::Object(bad), None).unwrap()
            } else {
                Value::Object(bad)
            };
            let verdict = verify_record(&bad, None, None);
            assert_eq!(verdict.status, "damaged", "{}", field);
            assert!(
                verdict.reasons.iter().any(|r| r.starts_with("payload.schema.")),
                "{}",
                field
            );
        }
    }

    #[test]
    fn invalid_field_values() {
        let cases: Vec<(Value, &str)> = vec![
            (json!({"id": "bad id with spaces"}), "payload.schema.id"),
            (json!({"id": "x".repeat(300)}), "payload.schema.id"),
            (json!({"id": "eq_1\n"}), "payload.schema.id"),
            (json!({"rev": -1}), "payload.schema.rev"),
            (json!({"rev": true}), "payload.schema.rev"),
            (json!({"rev": 1099511627776i64}), "payload.schema.rev"),
            (json!({"kind": "float"}), "payload.schema.kind"),
            (json!({"ast": {"type": "text", "children": []}}), "payload.schema.ast_type"),
            (json!({"ast": {"type": "math", "children": {}}}), "payload.schema.ast_children"),
            (json!({"ast": []}), "payload.schema.ast"),
            (json!({"meta": "no"}), "payload.schema.meta"),
            (json!({"meta": {"width": -1}}), "payload.schema.size"),
            (json!({"source": 5}), "payload.schema.source"),
            (json!({"ommlSha256": "xyz"}), "payload.schema.hash"),
            (json!({"format": "other-format"}), "payload.format_unknown"),
        ];
        for (change, code) in cases {
            let mut record = sample_record();
            if let Value::Object(changes) = change {
                for (k, v) in changes {
                    if k == "meta" && v.is_object() {
                        for (mk, mv) in v.as_object().unwrap() {
                            record["meta"][mk] = mv.clone();
                        }
                    } else {
                        record[k] = v;
                    }
                }
            }
            let verdict = verify_record(&record, None, None);
            assert_eq!(verdict.status, "damaged", "{:?}", record);
            assert!(verdict.reasons.contains(&code.to_string()), "{:?} -> {:?}", record, verdict.reasons);
        }
    }

    #[test]
    fn valid_uuid_style_id() {
        let mut record = sample_record();
        record["id"] = json!("123e4567-e89b-12d3-a456-426614174000");
        assert_eq!(verify_record(&record, None, None).status, "own");
    }

    #[test]
    fn oversized_and_deep_json_are_damaged() {
        let lim = PayloadLimits { max_bytes: 64, max_depth: 8, max_nodes: 50, ..Default::default() };
        let big = sample_record();
        let verdict = classify_bytes(&canonical_json(&big, None).unwrap(), Some(&lim), None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.too_large".to_string()));
        let deep = format!("{}1{}", "[".repeat(20), "]".repeat(20));
        let verdict = classify_bytes(deep.as_bytes(), Some(&PayloadLimits { max_depth: 8, ..Default::default() }), None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.too_deep".to_string()));
    }

    #[test]
    fn json_limit_checks() {
        let lim = PayloadLimits {
            max_bytes: 10_000,
            max_depth: 64,
            max_nodes: 10_000,
            max_string_length: 20,
            max_key_length: 8,
            max_keys_per_object: 4,
            max_array_items: 5,
            max_number_digits: 6,
            ..Default::default()
        };
        let cases = [
            (format!("{{\"{}\": 1}}", "k".repeat(12)), "payload.key_too_long"),
            ("{\"a\": 1, \"b\": 2, \"c\": 3, \"d\": 4, \"e\": 5}".to_string(), "payload.too_many_keys"),
            (format!("{{\"s\": \"{}\"}}", "x".repeat(30)), "payload.string_too_long"),
            ("{\"a\": [1,2,3,4,5,6]}".to_string(), "payload.too_many_items"),
            ("{\"a\": 1234567}".to_string(), "payload.number_too_large"),
            ("{\"a\": 1e400}".to_string(), "payload.number_too_large"),
            ("{\"a\": NaN}".to_string(), "payload.json.non_finite"),
        ];
        for (text, code) in cases {
            let verdict = classify_bytes(text.as_bytes(), Some(&lim), None);
            assert_eq!(verdict.status, "damaged", "{}", text);
            assert!(verdict.reasons.contains(&code.to_string()), "{} -> {:?}", text, verdict.reasons);
        }
    }

    #[test]
    fn duplicate_keys_and_invalid_json() {
        let verdict = classify_bytes(b"{\"ast\": {\"type\": \"math\"}, \"ast\": {\"type\": \"math\"}}", None, None);
        assert_eq!(verdict.status, "damaged");
        assert!(verdict.reasons.contains(&"payload.json.duplicate_key".to_string()));
        let verdict = classify_bytes(b"{\"ast\": ", None, None);
        assert!(verdict.reasons.contains(&"payload.json.invalid".to_string()));
    }

    #[test]
    fn foreign_containers() {
        let ole = [OLE_MAGIC.as_slice(), b"Equation.DSMT4"].concat();
        let verdict = classify_bytes(&ole, None, None);
        assert_eq!(verdict.status, "foreign");
        assert!(verdict.reasons.contains(&"payload.foreign.ole".to_string()));
        assert!(verdict.reasons.contains(&"payload.foreign.mtef".to_string()));
        let verdict = classify_bytes(b"PK\x03\x04rest", None, None);
        assert_eq!(verdict.reasons, vec!["payload.foreign.zip"]);
        let verdict = classify_bytes(b"{\\rtf1 hello}", None, None);
        assert_eq!(verdict.reasons, vec!["payload.foreign.rtf"]);
        let verdict = classify_bytes(b"<html><body/></html>", None, None);
        assert_eq!(verdict.reasons, vec!["payload.foreign.html"]);
        let verdict = classify_bytes(b"<m:oMath xmlns:m=\"x\"/>", None, None);
        assert_eq!(verdict.reasons, vec!["payload.foreign.omml"]);
        let verdict = classify_bytes(b"<svg xmlns=\"http://www.w3.org/2000/svg\"/>", None, None);
        assert_eq!(verdict.reasons, vec!["payload.foreign.svg"]);
    }

    #[test]
    fn canonical_bytes_and_digests_match_the_reference() {
        let record = sample_record();
        assert_eq!(
            String::from_utf8(canonical_json(&record, None).unwrap()).unwrap(),
            "{\"ast\":{\"children\":[{\"role\":\"variable\",\"type\":\"char\",\"value\":\"x\"}],\"style\":\"inline\",\"type\":\"math\",\"version\":1},\"id\":\"eq_0123456789AB\",\"kind\":\"inline\",\"meta\":{\"baseline\":3,\"height\":10,\"width\":20},\"rev\":2,\"source\":\"editor\"}"
        );
        assert_eq!(record_digest(&record, None).unwrap(), "817d6835156557dcc39ad4afd55397e2e7faa0931136fefa5d8463162896c2f3");
        assert_eq!(
            seal_payload(&record, None).unwrap()["sha256"],
            "6daa0fab518852d31d71b0ab998a03bae8c117d61731b8c03eb27ac48919d7f6"
        );
        assert_eq!(ast_digest(&record["ast"], None).unwrap(), "a953d5b27512c625f76876f19fa6f1b2c4740978cd9e914e5c3ef48b8d49881b");
        let _ = payload_hash_short;
    }

    #[test]
    fn shortest_float_repr_matches_python() {
        assert_eq!(py_float_repr(0.1), "0.1");
        assert_eq!(py_float_repr(18.5), "18.5");
        assert_eq!(py_float_repr(1e-5), "1e-5");
        assert_eq!(py_float_repr(1e16), "1e+16");
        assert_eq!(py_float_repr(-2.5e-7), "-2.5e-7");
        assert_eq!(
            String::from_utf8(canonical_json_short(&json!({"z": [1.5, 42.0], "a": "x"}), None).unwrap()).unwrap(),
            "{\"a\":\"x\",\"z\":[1.5,42]}"
        );
    }
}
