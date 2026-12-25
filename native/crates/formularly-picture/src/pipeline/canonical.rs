//! Canonical JSON encoding, SHA-256 sealing and shared rounding helpers.
//!
//! The byte representation produced here matches the JavaScript editor and the
//! Python picture encoding: object keys sorted, no insignificant whitespace,
//! numbers written with up to twelve decimal places and integers without a
//! decimal point.  Picture payloads are hashed in this form, so every producer
//! has to agree byte for byte.

use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::pipeline::error::{PictureError, Result};

/// Alphabet of equation identifiers (Crockford base 32 without I, L, O, U).
const ID_ALPHABET: &[u8; 32] = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ";

/// Round to the nearest integer, halves away from zero.
pub fn round_half_up(value: f64) -> i64 {
    if value >= 0.0 {
        (value + 0.5).floor() as i64
    } else {
        -((-value + 0.5).floor() as i64)
    }
}

/// Round a measurement half-up and normalise negative zero.
///
/// Half-up rounding (the same as JavaScript's `Math.round` for positive
/// numbers) keeps every producer byte-identical.
pub fn round_metric(value: f64, digits: u32) -> f64 {
    let factor = 10f64.powi(digits as i32);
    let sign = if value < 0.0 { -1.0 } else { 1.0 };
    let rounded = ((value.abs() * factor + 0.5).floor() / factor) * sign;
    if rounded == 0.0 {
        0.0
    } else {
        rounded
    }
}

fn canonical_number(number: &serde_json::Number) -> Result<String> {
    if let Some(value) = number.as_i64() {
        return Ok(value.to_string());
    }
    if let Some(value) = number.as_u64() {
        return Ok(value.to_string());
    }
    let value = number
        .as_f64()
        .ok_or_else(|| PictureError::payload("number is not representable"))?;
    if !value.is_finite() {
        return Err(PictureError::payload(
            "canonical JSON does not allow NaN or Infinity",
        ));
    }
    if value == 0.0 {
        return Ok("0".to_string());
    }
    let mut text = format!("{value:.12}");
    if text.contains('.') {
        while text.ends_with('0') {
            text.pop();
        }
        if text.ends_with('.') {
            text.pop();
        }
    }
    if text.is_empty() || text == "-0" {
        Ok("0".to_string())
    } else {
        Ok(text)
    }
}

fn escape_json_string(text: &str) -> String {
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
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn write_canonical(value: &Value, out: &mut String) -> Result<()> {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(number) => out.push_str(&canonical_number(number)?),
        Value::String(text) => out.push_str(&escape_json_string(text)),
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                write_canonical(item, out)?;
            }
            out.push(']');
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            out.push('{');
            for (index, key) in keys.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                out.push_str(&escape_json_string(key));
                out.push(':');
                if let Some(item) = map.get(key.as_str()) {
                    write_canonical(item, out)?;
                }
            }
            out.push('}');
        }
    }
    Ok(())
}

/// Canonical JSON text: sorted keys, compact separators, shared numbers.
pub fn canonical_json(value: &Value) -> Result<String> {
    let mut out = String::new();
    write_canonical(value, &mut out)?;
    Ok(out)
}

/// Canonical JSON bytes (UTF-8).
pub fn canonical_json_bytes(value: &Value) -> Result<Vec<u8>> {
    Ok(canonical_json(value)?.into_bytes())
}

/// SHA-256 of raw bytes as lowercase hexadecimal.
pub fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    let mut out = String::with_capacity(64);
    for byte in digest {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{byte:02x}");
    }
    out
}

/// SHA-256 over the canonical AST (empty string when there is no AST).
pub fn compute_ast_hash(ast: Option<&Value>) -> Result<String> {
    match ast {
        None | Some(Value::Null) => Ok(String::new()),
        Some(value) => Ok(sha256_hex(canonical_json(value)?.as_bytes())),
    }
}

/// SHA-256 over the canonical payload with the `sha256` field removed.
pub fn compute_payload_hash(payload: &Value) -> Result<String> {
    let map = payload
        .as_object()
        .ok_or_else(|| PictureError::payload("payload must be a JSON object"))?;
    let mut body = serde_json::Map::with_capacity(map.len());
    for (key, value) in map {
        if key != "sha256" {
            body.insert(key.clone(), value.clone());
        }
    }
    Ok(sha256_hex(canonical_json(&Value::Object(body))?.as_bytes()))
}

/// True for `^[A-Za-z0-9_.:-]{1,64}$`.
pub fn is_valid_equation_id(id: &str) -> bool {
    if id.is_empty() || id.len() > 64 {
        return false;
    }
    id.chars()
        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ':' | '-'))
}

/// True for 64 lowercase hexadecimal characters.
pub fn is_hex64(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Stable, URL-safe 12-character id: `eq_` plus 60 bits of entropy.
pub fn new_equation_id() -> String {
    use std::collections::hash_map::RandomState;
    use std::hash::{BuildHasher, Hasher};
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};

    static COUNTER: AtomicU64 = AtomicU64::new(0);

    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64)
        .unwrap_or(0);
    let sequence = COUNTER.fetch_add(1, Ordering::Relaxed);
    let mut hasher = RandomState::new().build_hasher();
    hasher.write_u64(nanos);
    hasher.write_u64(sequence);
    hasher.write_u32(std::process::id());
    let noise = hasher.finish();

    let mut seed = Vec::with_capacity(24);
    seed.extend_from_slice(&noise.to_le_bytes());
    seed.extend_from_slice(&nanos.to_le_bytes());
    seed.extend_from_slice(&sequence.to_le_bytes());
    let digest = Sha256::digest(&seed);

    let mut bits: u64 = 0;
    for byte in digest.iter().take(8) {
        bits = (bits << 8) | (*byte as u64);
    }
    let value = bits >> 4; // 60 bits
    let mut out = String::with_capacity(15);
    out.push_str("eq_");
    for index in 0..12 {
        let shift = 55 - 5 * index;
        let digit = ((value >> shift) & 0x1f) as usize;
        out.push(ID_ALPHABET[digit] as char);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn canonical_json_matches_shared_encoding() {
        let value = json!({"b": 12.0, "a": [1.5, 0.0, -0.0, 1e-07], "c": "±"});
        assert_eq!(
            canonical_json(&value).unwrap(),
            r#"{"a":[1.5,0,0,0.0000001],"b":12,"c":"±"}"#
        );
    }

    #[test]
    fn canonical_json_escapes_control_characters_only() {
        let value = json!({"text": "a\"b\\c\n\t\u{0001}"});
        assert_eq!(
            canonical_json(&value).unwrap(),
            r#"{"text":"a\"b\\c\n\t\u0001"}"#
        );
    }

    #[test]
    fn canonical_json_sorts_non_ascii_keys_after_ascii() {
        let value = json!({"z": 1, "a": 2, "é": 3});
        assert_eq!(canonical_json(&value).unwrap(), r#"{"a":2,"z":1,"é":3}"#);
    }

    #[test]
    fn rounding_matches_half_up_semantics() {
        assert_eq!(round_half_up(0.5), 1);
        assert_eq!(round_half_up(2.5), 3);
        assert_eq!(round_half_up(-2.5), -3);
        assert_eq!(round_metric(96.29999999, 4), 96.3);
        assert_eq!(round_metric(-0.0, 4), 0.0);
        assert_eq!(round_metric(0.12345, 4), 0.1235);
    }

    #[test]
    fn ast_hash_is_empty_for_missing_ast_and_stable_for_values() {
        assert_eq!(compute_ast_hash(None).unwrap(), "");
        assert_eq!(compute_ast_hash(Some(&Value::Null)).unwrap(), "");
        let ast = json!({"type": "math", "children": []});
        let a = compute_ast_hash(Some(&ast)).unwrap();
        let reordered = json!({"children": [], "type": "math"});
        assert_eq!(a, compute_ast_hash(Some(&reordered)).unwrap());
        assert_eq!(a.len(), 64);
    }

    #[test]
    fn payload_hash_ignores_existing_sha256_field() {
        let without = json!({"a": 1});
        let with = json!({"a": 1, "sha256": "deadbeef"});
        assert_eq!(
            compute_payload_hash(&without).unwrap(),
            compute_payload_hash(&with).unwrap()
        );
    }

    #[test]
    fn equation_ids_have_expected_shape_and_are_unique() {
        let a = new_equation_id();
        let b = new_equation_id();
        assert!(is_valid_equation_id(&a));
        assert_eq!(a.len(), 15);
        assert!(a.starts_with("eq_"));
        assert_ne!(a, b);
        assert!(!is_valid_equation_id(""));
        assert!(!is_valid_equation_id("eq/1"));
        assert!(!is_valid_equation_id(&"a".repeat(65)));
    }

    #[test]
    fn hex64_check() {
        assert!(is_hex64(&"0".repeat(64)));
        assert!(!is_hex64(&"0".repeat(63)));
        assert!(!is_hex64(&"A".repeat(64)));
    }
}
