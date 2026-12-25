//! Canonical JSON encoding for embedded equation payloads.
//!
//! Objects are written with sorted keys and no insignificant whitespace, and
//! numbers use the same representation as the editor's picture payloads:
//! integral values lose the trailing `.0`, fractions are rounded to twelve
//! decimal places and written without trailing zeros, and negative zero is
//! normalised to `0`.

use std::collections::BTreeMap;

use serde_json::Value as Json;

/// Format a JSON number canonically (12 decimals maximum, no trailing zeros).
pub fn canonical_number(value: f64) -> String {
    if !value.is_finite() {
        return "null".to_string();
    }
    if value == 0.0 {
        return "0".to_string();
    }
    let integral = value.trunc();
    if integral == value && value.abs() < 1e15 {
        return format!("{}", value as i64);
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
    if text == "-0" || text.is_empty() {
        "0".to_string()
    } else {
        text
    }
}

fn escape_string(s: &str) -> String {
    serde_json::to_string(s).unwrap_or_else(|_| "\"\"".to_string())
}

/// Encode a JSON value canonically (sorted keys, compact, shared numbers).
pub fn canonical_json(value: &Json) -> String {
    match value {
        Json::Null => "null".to_string(),
        Json::Bool(true) => "true".to_string(),
        Json::Bool(false) => "false".to_string(),
        Json::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                canonical_number(n.as_f64().unwrap_or(0.0))
            }
        }
        Json::String(s) => escape_string(s),
        Json::Array(items) => {
            let parts: Vec<String> = items.iter().map(canonical_json).collect();
            format!("[{}]", parts.join(","))
        }
        Json::Object(map) => {
            let sorted: BTreeMap<&str, &Json> = map.iter().map(|(k, v)| (k.as_str(), v)).collect();
            let parts: Vec<String> = sorted
                .iter()
                .map(|(k, v)| format!("{}:{}", escape_string(k), canonical_json(v)))
                .collect();
            format!("{{{}}}", parts.join(","))
        }
    }
}
