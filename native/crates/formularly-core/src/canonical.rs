//! Canonical JSON serialisation and the four content hashes.
//!
//! The same bytes must come out of the editor, the browser and any other tool
//! that rewrites an equation, so the serialisation rules are fixed here and
//! nowhere else:
//!
//! * object keys are sorted by Unicode code point;
//! * no whitespace between tokens (`,` and `:` only);
//! * UTF-8 text with no unnecessary `\u` escapes;
//! * integral numbers are written without a decimal point (`12` not `12.0`);
//! * other numbers use the shortest decimal form that round-trips, with a
//!   lower-case `e` exponent and no leading zero in the exponent.
//!
//! The hashes are SHA-256 over those bytes:
//!
//! `ast`       the editor AST exactly as stored;
//! `semantic`  the AST with presentation-only attributes removed;
//! `format`    the presentation attributes (colour, box fill/stroke, font
//!             size, DPI) in document order;
//! `payload`   the complete payload with `hashes.payload` itself left out.

use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

use crate::constants as C;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CanonicalJsonError(pub String);

impl std::fmt::Display for CanonicalJsonError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for CanonicalJsonError {}

fn err<T>(message: impl Into<String>) -> Result<T, CanonicalJsonError> {
    Err(CanonicalJsonError(message.into()))
}

/// Format an `f64` with the rules the payload format requires.
///
/// Rust's `{:e}` gives the shortest round-trip digit sequence; the placement
/// (fixed or scientific) follows the canonical number rules: scientific
/// below 1e-4 and from 1e16 upwards (except that integral values below
/// 1e21 are always written as plain integers).
pub fn format_float(value: f64) -> Result<String, CanonicalJsonError> {
    if !value.is_finite() {
        return err("non-finite numbers are not valid in an equation payload");
    }
    if value == 0.0 {
        return Ok("0".to_string());
    }
    if value.fract() == 0.0 && value.abs() < 1e21 {
        return Ok(format!("{:.0}", value));
    }
    let sci = format!("{:e}", value);
    let (mantissa, exponent) = sci.split_once('e').expect("scientific notation has an exponent");
    let exp10: i32 = exponent.parse().map_err(|_| CanonicalJsonError("bad exponent".into()))?;
    let (sign, mantissa) = if let Some(rest) = mantissa.strip_prefix('-') {
        ("-", rest)
    } else {
        ("", mantissa)
    };
    let digits: String = mantissa.chars().filter(|c| *c != '.').collect();
    if exp10 < -4 || exp10 >= 16 {
        let mut out = String::from(sign);
        out.push_str(&digits[..1]);
        if digits.len() > 1 {
            out.push('.');
            out.push_str(&digits[1..]);
        }
        out.push('e');
        out.push(if exp10 < 0 { '-' } else { '+' });
        out.push_str(&exp10.unsigned_abs().to_string());
        return Ok(out);
    }
    let mut out = String::from(sign);
    if exp10 >= 0 {
        let point = (exp10 as usize) + 1;
        if digits.len() <= point {
            out.push_str(&digits);
            for _ in 0..(point - digits.len()) {
                out.push('0');
            }
        } else {
            out.push_str(&digits[..point]);
            out.push('.');
            out.push_str(&digits[point..]);
        }
    } else {
        out.push_str("0.");
        for _ in 0..((-exp10 - 1) as usize) {
            out.push('0');
        }
        out.push_str(&digits);
    }
    Ok(out)
}

fn escape_string(text: &str, out: &mut String) -> Result<(), CanonicalJsonError> {
    if text.contains('\0') {
        return err("NUL characters are not allowed in payload strings");
    }
    out.push('"');
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\u{0c}' => out.push_str("\\f"),
            '\r' => out.push_str("\\r"),
            c if (c as u32) < 0x20 => {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push('"');
    Ok(())
}

fn write_value(value: &Value, out: &mut String, depth: usize) -> Result<(), CanonicalJsonError> {
    if depth > 512 {
        return err("value is nested too deeply");
    }
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(number) => {
            if let Some(int) = number.as_i64() {
                out.push_str(&int.to_string());
            } else if let Some(uint) = number.as_u64() {
                out.push_str(&uint.to_string());
            } else if let Some(float) = number.as_f64() {
                out.push_str(&format_float(float)?);
            } else {
                return err(format!("cannot serialise number {number}"));
            }
        }
        Value::String(text) => escape_string(text, out)?,
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_value(item, out, depth + 1)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            out.push('{');
            for (i, key) in keys.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                escape_string(key, out)?;
                out.push(':');
                write_value(&map[*key], out, depth + 1)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

/// Return the canonical JSON text for `value`.
pub fn canonical_json(value: &Value) -> Result<String, CanonicalJsonError> {
    let mut out = String::new();
    write_value(value, &mut out, 0)?;
    Ok(out)
}

pub fn canonical_bytes(value: &Value) -> Result<Vec<u8>, CanonicalJsonError> {
    Ok(canonical_json(value)?.into_bytes())
}

/// Convert integral finite floats to plain integers recursively.
///
/// Canonical JSON writes an integral number without a decimal point, so a
/// value that has been through a canonical text round trip holds integers
/// where the producer wrote `12.0`.  Applying this projection keeps value
/// equality consistent with that round trip without changing any bytes.
pub fn canonicalise_numbers(value: &Value) -> Value {
    match value {
        Value::Number(number) => {
            if let Some(float) = number.as_f64() {
                if float.is_finite() && float.fract() == 0.0 && float.abs() < 9.0e15 {
                    return Value::Number(serde_json::Number::from(float as i64));
                }
            }
            value.clone()
        }
        Value::Array(items) => Value::Array(items.iter().map(canonicalise_numbers).collect()),
        Value::Object(map) => Value::Object(
            map.iter().map(|(k, v)| (k.clone(), canonicalise_numbers(v))).collect()),
        other => other.clone(),
    }
}

/// SHA-256 of a byte slice as 64 lowercase hexadecimal digits.
pub fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    let digest = hasher.finalize();
    let mut out = String::with_capacity(64);
    for byte in digest.iter() {
        out.push_str(&format!("{:02x}", byte));
    }
    out
}

pub fn sha256_hex_str(text: &str) -> String {
    sha256_hex(text.as_bytes())
}

// ---------------------------------------------------------------------------
// Projections
// ---------------------------------------------------------------------------

fn presentation_attrs(node: &Map<String, Value>) -> Map<String, Value> {
    let mut attrs = Map::new();
    for key in C::PRESENTATION_NODE_KEYS {
        if let Some(value) = node.get(*key) {
            if !value.is_null() {
                attrs.insert((*key).to_string(), value.clone());
            }
        }
    }
    if let Some(Value::Object(props)) = node.get("props") {
        for key in C::PRESENTATION_PROP_KEYS {
            if let Some(value) = props.get(*key) {
                if !value.is_null() {
                    attrs.insert(format!("props.{key}"), value.clone());
                }
            }
        }
    }
    attrs
}

fn without_presentation(value: &Value) -> Value {
    match value {
        Value::Array(items) => Value::Array(items.iter().map(without_presentation).collect()),
        Value::Object(map) => {
            let mut out = Map::new();
            for (key, item) in map.iter() {
                if C::PRESENTATION_NODE_KEYS.contains(&key.as_str()) {
                    continue;
                }
                if key == "metadata" {
                    continue;
                }
                if key == "props" {
                    if let Value::Object(props) = item {
                        let mut kept = Map::new();
                        for (k, v) in props.iter() {
                            if C::PRESENTATION_PROP_KEYS.contains(&k.as_str()) {
                                continue;
                            }
                            kept.insert(k.clone(), without_presentation(v));
                        }
                        if !kept.is_empty() {
                            out.insert(key.clone(), Value::Object(kept));
                        }
                        continue;
                    }
                }
                out.insert(key.clone(), without_presentation(item));
            }
            Value::Object(out)
        }
        other => other.clone(),
    }
}

/// AST with presentation-only attributes removed.
pub fn semantic_projection(ast: &Value) -> Value {
    let mut projected = without_presentation(ast);
    if let Value::Object(map) = &mut projected {
        map.remove("metadata");
    }
    projected
}

fn walk_presentation(node: &Value, path: &str, out: &mut Vec<Value>) {
    match node {
        Value::Array(items) => {
            for (i, child) in items.iter().enumerate() {
                let child_path = if path.is_empty() {
                    i.to_string()
                } else {
                    format!("{path}.{i}")
                };
                walk_presentation(child, &child_path, out);
            }
        }
        Value::Object(map) => {
            let attrs = presentation_attrs(map);
            if !attrs.is_empty() {
                out.push(serde_json::json!({
                    "path": if path.is_empty() { "root" } else { path },
                    "attrs": Value::Object(attrs),
                }));
            }
            for key in ["children", "slots", "rows", "lines"] {
                if let Some(child) = map.get(key) {
                    let child_path = if path.is_empty() {
                        key.to_string()
                    } else {
                        format!("{path}.{key}")
                    };
                    walk_presentation(child, &child_path, out);
                }
            }
        }
        _ => {}
    }
}

/// Presentation attributes in document order plus render-level formatting.
pub fn format_projection(ast: &Value, style: Option<&Value>, render: Option<&Value>) -> Value {
    let mut nodes = Vec::new();
    walk_presentation(ast, "", &mut nodes);
    let mut render_bits = Map::new();
    if let Some(Value::Object(render_map)) = render {
        for key in ["font_size_pt", "color", "dpi"] {
            if let Some(value) = render_map.get(key) {
                if !value.is_null() {
                    render_bits.insert(key.to_string(), value.clone());
                }
            }
        }
    }
    serde_json::json!({
        "nodes": nodes,
        "style": style.cloned().filter(|v| v.is_object()).unwrap_or_else(|| Value::Object(Map::new())),
        "render": Value::Object(render_bits),
    })
}

// ---------------------------------------------------------------------------
// Hashes
// ---------------------------------------------------------------------------

pub fn ast_hash(ast: &Value) -> Result<String, CanonicalJsonError> {
    Ok(sha256_hex_str(&canonical_json(ast)?))
}

pub fn semantic_hash(ast: &Value) -> Result<String, CanonicalJsonError> {
    Ok(sha256_hex_str(&canonical_json(&semantic_projection(ast))?))
}

pub fn format_hash(ast: &Value, style: Option<&Value>,
                   render: Option<&Value>) -> Result<String, CanonicalJsonError> {
    Ok(sha256_hex_str(&canonical_json(&format_projection(ast, style, render))?))
}

/// SHA-256 of the payload with `hashes.payload` removed.
///
/// The `hashes` object is always present in the hashed form (an empty object
/// when no other digest has been stamped), which keeps the rule easy to
/// reproduce in another language.
pub fn payload_hash(payload: &Value) -> Result<String, CanonicalJsonError> {
    let Some(map) = payload.as_object() else {
        return err("payload must be a JSON object");
    };
    let mut body = map.clone();
    let mut hashes = match map.get("hashes") {
        Some(Value::Object(h)) => h.clone(),
        _ => Map::new(),
    };
    hashes.remove("payload");
    body.insert("hashes".to_string(), Value::Object(hashes));
    Ok(sha256_hex_str(&canonical_json(&Value::Object(body))?))
}
