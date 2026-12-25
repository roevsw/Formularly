//! Canonical JSON serialisation and content hashes for Formularly equation
//! payloads.
//!
//! The rules match the editor and the Python object writer byte for byte:
//! object keys sorted by code point, no whitespace between tokens, UTF-8
//! without ASCII escapes, integral numbers without a decimal point, and
//! shortest round-tripping decimals for the rest.  Four SHA-256 digests are
//! defined: `ast`, `semantic`, `format` and `payload`.

use serde_json::{Map, Number, Value};
use sha2::{Digest, Sha256};

/// Node keys that only affect presentation, not the mathematics.
pub const PRESENTATION_NODE_KEYS: &[&str] = &["color"];
/// Property keys that only affect presentation.
pub const PRESENTATION_PROP_KEYS: &[&str] = &[
    "fill", "stroke", "border", "color", "size", "font", "opacity",
    "lineWidth", "padding", "background", "alignMark",
];

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    let out = hasher.finalize();
    let mut s = String::with_capacity(64);
    for b in out {
        s.push_str(&format!("{:02x}", b));
    }
    s
}

fn format_float(v: f64) -> String {
    if !v.is_finite() {
        return "null".to_string();
    }
    if v == 0.0 {
        return "0".to_string();
    }
    if v.fract() == 0.0 && v.abs() < 1e21 {
        return format!("{}", v as i128);
    }
    let abs = v.abs();
    if abs >= 1e-4 && abs < 1e16 {
        // Rust's Display prints the shortest decimal that round-trips.
        return format!("{}", v);
    }
    // Scientific notation in the style Python's repr uses: lower-case `e`,
    // explicit sign and at least two exponent digits.
    let raw = format!("{:e}", v);
    let (mantissa, exp) = raw.split_once('e').unwrap_or((&raw, "0"));
    let exp_num: i32 = exp.parse().unwrap_or(0);
    let sign = if exp_num < 0 { '-' } else { '+' };
    format!("{}e{}{:02}", mantissa, sign, exp_num.abs())
}

fn write_string(s: &str, out: &mut String) {
    // serde_json escapes quotes, backslashes and control characters exactly
    // as JSON requires while leaving non-ASCII text untouched.
    match serde_json::to_string(s) {
        Ok(escaped) => out.push_str(&escaped),
        Err(_) => out.push_str("\"\""),
    }
}

fn write_canonical(value: &Value, out: &mut String) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                out.push_str(&i.to_string());
            } else if let Some(u) = n.as_u64() {
                out.push_str(&u.to_string());
            } else if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 1e21 {
                    // Keep integral JSON numbers integral (12, not 12.0).
                    out.push_str(&format!("{}", f as i128));
                } else {
                    out.push_str(&format_float(f));
                }
            } else {
                out.push_str("null");
            }
        }
        Value::String(s) => write_string(s, out),
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_canonical(item, out);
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
                write_string(key, out);
                out.push(':');
                write_canonical(&map[*key], out);
            }
            out.push('}');
        }
    }
}

/// Canonical JSON text for a payload value.
pub fn canonical_json(value: &Value) -> String {
    let mut out = String::new();
    write_canonical(value, &mut out);
    out
}

pub fn canonical_bytes(value: &Value) -> Vec<u8> {
    canonical_json(value).into_bytes()
}

fn without_presentation(value: &Value) -> Value {
    match value {
        Value::Array(items) => Value::Array(items.iter().map(without_presentation).collect()),
        Value::Object(map) => {
            let mut out = Map::new();
            for (key, item) in map {
                if PRESENTATION_NODE_KEYS.contains(&key.as_str()) || key == "metadata" {
                    continue;
                }
                if key == "props" {
                    if let Value::Object(props) = item {
                        let mut kept = Map::new();
                        for (pk, pv) in props {
                            if PRESENTATION_PROP_KEYS.contains(&pk.as_str()) {
                                continue;
                            }
                            kept.insert(pk.clone(), without_presentation(pv));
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

fn presentation_attrs(node: &Map<String, Value>) -> Map<String, Value> {
    let mut attrs = Map::new();
    for key in PRESENTATION_NODE_KEYS {
        if let Some(v) = node.get(*key) {
            if !v.is_null() {
                attrs.insert((*key).to_string(), v.clone());
            }
        }
    }
    if let Some(Value::Object(props)) = node.get("props") {
        for key in PRESENTATION_PROP_KEYS {
            if let Some(v) = props.get(*key) {
                if !v.is_null() {
                    attrs.insert(format!("props.{}", key), v.clone());
                }
            }
        }
    }
    attrs
}

fn join_path(path: &str, segment: &str) -> String {
    if path.is_empty() {
        segment.to_string()
    } else {
        format!("{}.{}", path, segment)
    }
}

fn walk_presentation(value: &Value, path: &str, out: &mut Vec<Value>) {
    match value {
        Value::Array(items) => {
            for (i, child) in items.iter().enumerate() {
                let seg = if path.is_empty() { i.to_string() } else { format!("{}.{}", path, i) };
                walk_presentation(child, &seg, out);
            }
        }
        Value::Object(map) => {
            let attrs = presentation_attrs(map);
            if !attrs.is_empty() {
                let mut entry = Map::new();
                entry.insert(
                    "path".to_string(),
                    Value::String(if path.is_empty() { "root".to_string() } else { path.to_string() }),
                );
                entry.insert("attrs".to_string(), Value::Object(attrs));
                out.push(Value::Object(entry));
            }
            for key in ["children", "slots", "rows", "lines"] {
                if let Some(child) = map.get(key) {
                    let p = join_path(path, key);
                    walk_presentation(child, &p, out);
                }
            }
        }
        _ => {}
    }
}

/// Presentation attributes in document order plus render-level formatting.
pub fn format_projection(
    ast: &Value,
    style: Option<&Value>,
    render: Option<&Value>,
) -> Value {
    let mut nodes = Vec::new();
    walk_presentation(ast, "", &mut nodes);
    let mut render_bits = Map::new();
    if let Some(Value::Object(r)) = render {
        for key in ["font_size_pt", "color", "dpi"] {
            if let Some(v) = r.get(key) {
                if !v.is_null() {
                    render_bits.insert(key.to_string(), v.clone());
                }
            }
        }
    }
    let mut out = Map::new();
    out.insert("nodes".to_string(), Value::Array(nodes));
    out.insert(
        "style".to_string(),
        style.cloned().unwrap_or_else(|| Value::Object(Map::new())),
    );
    out.insert("render".to_string(), Value::Object(render_bits));
    Value::Object(out)
}

pub fn ast_hash(ast: &Value) -> String {
    sha256_hex(canonical_json(ast).as_bytes())
}

pub fn semantic_hash(ast: &Value) -> String {
    sha256_hex(canonical_json(&semantic_projection(ast)).as_bytes())
}

pub fn format_hash(ast: &Value, style: Option<&Value>, render: Option<&Value>) -> String {
    sha256_hex(canonical_json(&format_projection(ast, style, render)).as_bytes())
}

/// SHA-256 of the payload with `hashes.payload` removed; `hashes` stays
/// present (an empty object when no other digest was stamped).
pub fn payload_hash(payload: &Value) -> String {
    let mut body = match payload {
        Value::Object(map) => map.clone(),
        _ => Map::new(),
    };
    let mut hashes = match body.get("hashes") {
        Some(Value::Object(h)) => h.clone(),
        _ => Map::new(),
    };
    hashes.remove("payload");
    body.insert("hashes".to_string(), Value::Object(hashes));
    sha256_hex(canonical_json(&Value::Object(body)).as_bytes())
}

/// Compute the four content hashes for a payload AST.
pub fn compute_hashes(ast: &Value, style: Option<&Value>, render: Option<&Value>) -> Map<String, Value> {
    let mut out = Map::new();
    out.insert("ast".to_string(), Value::String(ast_hash(ast)));
    out.insert("semantic".to_string(), Value::String(semantic_hash(ast)));
    out.insert(
        "format".to_string(),
        Value::String(format_hash(ast, style, render)),
    );
    let mut tmp = Map::new();
    tmp.insert("ast".to_string(), ast.clone());
    if let Some(s) = style {
        tmp.insert("style".to_string(), s.clone());
    }
    if let Some(r) = render {
        tmp.insert("render".to_string(), r.clone());
    }
    tmp.insert("hashes".to_string(), Value::Object(out.clone()));
    out.insert(
        "payload".to_string(),
        Value::String(payload_hash(&Value::Object(tmp))),
    );
    out
}

/// Check stored hashes against the payload content.
pub fn verify_payload_hashes(payload: &Value) -> Vec<String> {
    let mut issues = Vec::new();
    let Some(obj) = payload.as_object() else {
        return vec!["payload is not an object".to_string()];
    };
    let Some(ast) = obj.get("ast") else {
        issues.push("payload has no ast".to_string());
        return issues;
    };
    let style = obj.get("style");
    let render = obj.get("render");
    let Some(Value::Object(hashes)) = obj.get("hashes") else {
        issues.push("payload has no hashes".to_string());
        return issues;
    };
    let mut check = |key: &str, want: String| {
        if let Some(Value::String(have)) = hashes.get(key) {
            if have != &want {
                issues.push(format!("hash.{}_mismatch", key));
            }
        }
    };
    check("ast", ast_hash(ast));
    check("semantic", semantic_hash(ast));
    check("format", format_hash(ast, style, render));
    check("payload", payload_hash(payload));
    issues
}

/// Parse a JSON number without losing the distinction between integral and
/// fractional values (serde_json keeps that distinction in `Number`).
#[allow(dead_code)]
pub fn number_value(f: f64) -> Value {
    Number::from_f64(f).map(Value::Number).unwrap_or(Value::Null)
}
