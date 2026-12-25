//! Registry of the 43 tools and the result envelopes returned to callers.
//!
//! The tool definitions (name, description, input schema) are embedded from
//! `data/tools.json`, the same registry the application's tool surface has
//! always exposed, so names and schemas cannot drift between transports.

use crate::engine::{ToolEngine, ToolError};
use serde_json::{json, Map, Value};
use std::sync::OnceLock;
use std::time::Instant;

static TOOLS_JSON: &str = include_str!("../data/tools.json");

/// Maximum accepted text argument length, matching the documented cap.
pub const MAX_INPUT_CHARS: usize = 12_000;

/// All tool definitions in registry order.
pub fn tools_list() -> &'static [Value] {
    static TOOLS: OnceLock<Vec<Value>> = OnceLock::new();
    TOOLS.get_or_init(|| {
        serde_json::from_str::<Vec<Value>>(TOOLS_JSON).expect("embedded tools.json is valid JSON")
    })
}

/// Canonical names of all registered tools.
pub fn tool_names() -> Vec<&'static str> {
    tools_list()
        .iter()
        .filter_map(|t| t.get("name").and_then(Value::as_str))
        .collect()
}

/// Number of registered tools.
pub fn tool_count() -> usize {
    tools_list().len()
}

/// Strip the accepted transport prefixes from a tool name.
pub fn normalize_tool_name(name: &str) -> String {
    let n = name.trim();
    for prefix in ["math:", "tools:", "equation_editor.", "mcp:"] {
        if let Some(rest) = n.strip_prefix(prefix) {
            return rest.to_string();
        }
    }
    n.to_string()
}

/// Whether `name` (with or without prefix) is a registered tool.
pub fn is_known_tool(name: &str) -> bool {
    let canonical = normalize_tool_name(name);
    tool_names().iter().any(|n| *n == canonical)
}

fn object_or_empty(arguments: Option<&Value>) -> Map<String, Value> {
    match arguments {
        Some(Value::Object(map)) => map.clone(),
        _ => Map::new(),
    }
}

/// Run a tool and return the plain result object: `ok`, `tool`, the tool's
/// fields and `elapsed_ms`. Failures return the stable error envelope.
pub fn invoke_tool(engine: &dyn ToolEngine, name: &str, arguments: Option<&Value>) -> Value {
    let started = Instant::now();
    let name = normalize_tool_name(name);
    let args = Value::Object(object_or_empty(arguments));
    if !is_known_tool(&name) {
        return json!({
            "ok": false,
            "tool": name,
            "error": {"code": "unknown_tool", "message": format!("Unknown tool: {name}")},
            "error_message": format!("Unknown tool: {name}"),
            "elapsed_ms": elapsed_ms(started),
        });
    }
    match engine.call(&name, &args) {
        Ok(value) => {
            let mut map = match value {
                Value::Object(map) => map,
                other => {
                    let mut m = Map::new();
                    m.insert("result".into(), other);
                    m
                }
            };
            map.entry("ok".to_string()).or_insert(Value::Bool(true));
            map.insert("tool".to_string(), Value::String(name));
            map.entry("elapsed_ms".to_string()).or_insert_with(|| json!(elapsed_ms(started)));
            Value::Object(map)
        }
        Err(err) => failure_envelope(&name, &err, elapsed_ms(started)),
    }
}

fn elapsed_ms(started: Instant) -> f64 {
    let ms = started.elapsed().as_secs_f64() * 1000.0;
    (ms * 1000.0).round() / 1000.0
}

/// Error envelope shared by tool failures on every transport.
pub fn failure_envelope(tool: &str, err: &ToolError, elapsed_ms: f64) -> Value {
    json!({
        "ok": false,
        "tool": tool,
        "error": {"code": err.code, "message": err.message},
        "error_message": err.message,
        "elapsed_ms": elapsed_ms,
    })
}

/// Run a tool and wrap the result in the MCP `tools/call` CallToolResult
/// envelope: a text block with the JSON summary, `structuredContent`, and
/// `isError`. Graph results add an embedded SVG resource and an optional PNG
/// image block.
pub fn mcp_call_tool(engine: &dyn ToolEngine, name: &str, arguments: Option<&Value>) -> Value {
    let res = invoke_tool(engine, name, arguments);
    let tool = normalize_tool_name(name);
    let is_error = !res.get("ok").and_then(Value::as_bool).unwrap_or(false);
    let mut content: Vec<Value> = Vec::new();
    let mut summary = res.clone();
    if tool == "graph_equation" && !is_error {
        if let Some(svg) = res.get("svg").and_then(Value::as_str) {
            let digest = graph_digest(svg);
            content.push(json!({
                "type": "resource",
                "resource": {
                    "uri": format!("eqgraph://graph/{digest}.svg"),
                    "mimeType": "image/svg+xml",
                    "text": svg,
                }
            }));
        }
        if let Some(png) = res.get("png_base64").and_then(Value::as_str) {
            content.push(json!({"type": "image", "data": png, "mimeType": "image/png"}));
        }
        if let Value::Object(map) = &mut summary {
            map.remove("svg");
            map.remove("png_base64");
        }
    }
    let text = serde_json::to_string(&summary).unwrap_or_else(|_| "{}".to_string());
    content.insert(0, json!({"type": "text", "text": text}));
    json!({"content": content, "structuredContent": res, "isError": is_error})
}

fn graph_digest(svg: &str) -> String {
    use sha2::{Digest, Sha256};
    let mut hasher = Sha256::new();
    hasher.update(svg.as_bytes());
    let out = hasher.finalize();
    let mut hex = String::with_capacity(16);
    for byte in out.iter().take(8) {
        hex.push_str(&format!("{byte:02x}"));
    }
    hex
}

/// Read a string argument from one of `keys`, trimmed. Empty strings count as
/// missing.
pub fn arg_str(args: &Value, keys: &[&str]) -> Option<String> {
    for key in keys {
        if let Some(v) = args.get(*key) {
            if let Some(s) = v.as_str() {
                let t = s.trim();
                if !t.is_empty() {
                    return Some(t.to_string());
                }
            } else if v.is_number() {
                return Some(v.to_string());
            }
        }
    }
    None
}

/// Read a required text argument, applying the documented input length cap.
pub fn require_text(args: &Value, keys: &[&str], field: &str) -> Result<String, ToolError> {
    let text = arg_str(args, keys)
        .ok_or_else(|| ToolError::invalid(format!("'{field}' is required")))?;
    if text.chars().count() > MAX_INPUT_CHARS {
        return Err(ToolError::new(
            "input_too_long",
            format!("Input too long ({} > {MAX_INPUT_CHARS} characters)", text.chars().count()),
        ));
    }
    Ok(text)
}

/// Read a numeric argument as `f64` (accepts numeric strings).
pub fn arg_f64(args: &Value, keys: &[&str]) -> Option<f64> {
    for key in keys {
        match args.get(*key) {
            Some(Value::Number(n)) => {
                if let Some(f) = n.as_f64() {
                    return Some(f);
                }
            }
            Some(Value::String(s)) => {
                if let Ok(f) = s.trim().parse::<f64>() {
                    return Some(f);
                }
            }
            _ => {}
        }
    }
    None
}

/// Read an integer argument (accepts integral floats and numeric strings).
pub fn arg_i64(args: &Value, keys: &[&str]) -> Option<i64> {
    for key in keys {
        match args.get(*key) {
            Some(Value::Number(n)) => {
                if let Some(i) = n.as_i64() {
                    return Some(i);
                }
                if let Some(f) = n.as_f64() {
                    if f.fract() == 0.0 {
                        return Some(f as i64);
                    }
                }
            }
            Some(Value::String(s)) => {
                if let Ok(i) = s.trim().parse::<i64>() {
                    return Some(i);
                }
            }
            _ => {}
        }
    }
    None
}

/// Read a boolean argument with a default.
pub fn arg_bool(args: &Value, key: &str, default: bool) -> bool {
    match args.get(key) {
        Some(Value::Bool(b)) => *b,
        Some(Value::String(s)) => matches!(s.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on"),
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(default),
        _ => default,
    }
}

/// Format a floating value with at most `digits` significant figures,
/// dropping trailing zeros (`22.41397` with 3 digits is `22.4`, `2.0` is `2`).
pub fn fmt_sig(value: f64, digits: usize) -> String {
    if !value.is_finite() {
        return if value.is_nan() { "NaN".into() } else if value > 0.0 { "∞".into() } else { "-∞".into() };
    }
    if value == 0.0 {
        return "0".into();
    }
    let digits = digits.max(1);
    let rounded = round_sig(value, digits);
    let exp = rounded.abs().log10().floor() as i32;
    if (-2..4).contains(&exp) {
        let decimals = (digits as i32 - 1 - exp).max(0) as usize;
        let text = format!("{:.*}", decimals, rounded);
        if text.contains('.') {
            text.trim_end_matches('0').trim_end_matches('.').to_string()
        } else {
            text
        }
    } else {
        let mantissa = rounded / 10f64.powi(exp);
        format!("{:.*}e{:+03}", digits - 1, mantissa, exp)
    }
}

/// Round to `digits` significant figures.
pub fn round_sig(value: f64, digits: usize) -> f64 {
    if value == 0.0 || !value.is_finite() {
        return value;
    }
    let exp = value.abs().log10().floor() as i32;
    let decimals = digits as i32 - 1 - exp;
    let factor = 10f64.powi(decimals);
    (value * factor).round() / factor
}

/// Format a decimal with fixed significant figures, keeping trailing zeros
/// (`_fmt_sig_keep` in the calculator output).
pub fn fmt_sig_keep(value: f64, digits: usize) -> String {
    if value == 0.0 {
        return "0".into();
    }
    let digits = digits.max(1);
    let rounded = round_sig(value, digits);
    let exp = rounded.abs().log10().floor() as i32;
    if (-2..6).contains(&exp) {
        let decimals = (digits as i32 - 1 - exp).max(0) as usize;
        format!("{:.*}", decimals, rounded)
    } else {
        let mantissa = rounded / 10f64.powi(exp);
        format!("{:.*}e{:+03}", digits - 1, mantissa, exp)
    }
}

/// Convert ASCII digits in a formula to Unicode subscript characters.
pub fn subscript(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '0' => '₀', '1' => '₁', '2' => '₂', '3' => '₃', '4' => '₄',
            '5' => '₅', '6' => '₆', '7' => '₇', '8' => '₈', '9' => '₉',
            other => other,
        })
        .collect()
}

/// Convert a plain number to a superscript display string (`2+` -> `²⁺`).
pub fn superscript(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '0' => '⁰', '1' => '¹', '2' => '²', '3' => '³', '4' => '⁴',
            '5' => '⁵', '6' => '⁶', '7' => '⁷', '8' => '⁸', '9' => '⁹',
            '+' => '⁺', '-' => '⁻',
            other => other,
        })
        .collect()
}
