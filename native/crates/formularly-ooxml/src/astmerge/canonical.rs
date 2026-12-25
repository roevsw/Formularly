//! Canonical form, validation and hashing for Formularly equation ASTs.
//!
//! Documents that go through different writers can hand back an equivalent
//! tree with different key order, omitted defaults, merged or split character
//! runs, or extra `row` wrappers.  This module defines one canonical tree and
//! the hashes derived from it, so the same equation always produces the same
//! fingerprint.

use serde_json::{json, Map, Number, Value};
use sha2::{Digest, Sha256};

use crate::guard::canonical::py_float_repr;

pub const AST_VERSION: i64 = 1;

pub const ROLES: [&str; 21] = [
    "variable", "function", "number", "text", "vector", "matrix", "tensor", "symbol",
    "operator", "relation", "open", "close", "punctuation", "space", "chem", "chem-state",
    "mono", "sans", "blackboard", "fraktur", "script",
];

pub const BINARY: &str = "+\u{2212}-\u{00b1}\u{2213}\u{00d7}\u{00f7}\u{00b7}\u{22c5}\u{2217}*\u{2218}\u{2219}\u{2295}\u{2296}\u{2297}\u{2298}\u{2299}\u{222a}\u{2229}\u{2228}\u{2227}\u{2216}\u{228e}\u{2282}\u{2283}\u{2286}\u{2287}";
pub const RELATION: &str = "=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺";
pub const OPEN: &str = "([{⟨⌊⌈⟦‖|";
pub const CLOSE: &str = ")]}⟩⌋⌉⟧";
pub const PUNCT: &str = ",;:";
pub const BIGOPS: &str = "∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆";

pub const UNARY_TYPES: [&str; 6] = ["accent", "overunder", "fence", "arrow", "box", "strike"];
pub const OPAQUE_TYPES: [&str; 3] = ["chem-structure", "orbital", "lewis"];
pub const KNOWN_TYPES: [&str; 16] = [
    "char", "text", "space", "template", "matrix", "pile", "lines", "row", "accent", "overunder",
    "fence", "arrow", "box", "strike", "chem-structure", "orbital",
];
// `lewis` is part of KNOWN_TYPES as well; kept separately above for clarity.

pub fn is_known_type(name: &str) -> bool {
    KNOWN_TYPES.contains(&name) || name == "lewis"
}

pub fn is_role(name: &str) -> bool {
    ROLES.contains(&name)
}

pub fn is_unary(name: &str) -> bool {
    UNARY_TYPES.contains(&name)
}

pub fn is_opaque(name: &str) -> bool {
    OPAQUE_TYPES.contains(&name)
}

fn normalize_lines_align(value: Option<&str>) -> &'static str {
    match value {
        Some("center") | Some("c") => "center",
        Some("right") | Some("r") => "right",
        Some("at=") | Some("eq") | Some("=") => "at=",
        Some("at.") | Some("dot") | Some(".") => "at.",
        _ => "left",
    }
}

fn normalize_lines_valign(value: Option<&str>) -> &'static str {
    match value {
        Some("top") | Some("t") | Some("baseline") => "top",
        Some("bottom") | Some("b") => "bottom",
        _ => "center",
    }
}

/// JavaScript truthiness for JSON values (`{}` and `[]` are truthy).
pub fn js_truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0 && !f.is_nan()).unwrap_or(true),
        Value::String(s) => !s.is_empty(),
        _ => true,
    }
}

/// Format a number the way `JSON.stringify` does in JavaScript.
pub fn js_number_text(number: &Number) -> String {
    if let Some(i) = number.as_i64() {
        return i.to_string();
    }
    if let Some(u) = number.as_u64() {
        return u.to_string();
    }
    let f = number.as_f64().unwrap_or(f64::NAN);
    if !f.is_finite() {
        return "null".to_string();
    }
    if f == 0.0 {
        return "0".to_string();
    }
    if f.fract() == 0.0 && f.abs() < 1e21 {
        return format!("{:.0}", f);
    }
    let text = py_float_repr(f);
    if f.abs() < 1e21 {
        if let Some(rest) = text.strip_prefix("e+") {
            let _ = rest;
        }
    }
    if let Some(index) = text.find('e') {
        let (mantissa, exponent) = text.split_at(index);
        let exponent = &exponent[1..];
        if let Some(digits) = exponent.strip_prefix('+') {
            if f.abs() < 1e21 {
                return format!("{}e{}", mantissa, digits.trim_start_matches('0'));
            }
        }
    }
    text
}

pub fn js_string(value: &Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::Bool(b) => b.to_string(),
        Value::String(s) => s.clone(),
        Value::Number(n) => js_number_text(n),
        other => serde_json::to_string(other).unwrap_or_default(),
    }
}

pub fn to_number(value: &Value) -> f64 {
    match value {
        Value::Bool(b) => {
            if *b {
                1.0
            } else {
                0.0
            }
        }
        Value::Number(n) => n.as_f64().unwrap_or(f64::NAN),
        Value::String(s) => s.trim().parse::<f64>().unwrap_or(f64::NAN),
        _ => f64::NAN,
    }
}

pub fn clone_value(value: &Value) -> Value {
    value.clone()
}

/// Return the math role the editor assigns to a character value.
pub fn classify_role(value: &str) -> &'static str {
    if value.is_empty() {
        return "symbol";
    }
    if value == " " {
        return "space";
    }
    if value.chars().any(|c| c.is_ascii_digit()) {
        return "number";
    }
    if BIGOPS.contains(value) || BINARY.contains(value) {
        return "operator";
    }
    if RELATION.contains(value) {
        return "relation";
    }
    if OPEN.contains(value) {
        return "open";
    }
    if CLOSE.contains(value) {
        return "close";
    }
    if PUNCT.contains(value) {
        return "punctuation";
    }
    if value.chars().any(|c| {
        ('\u{03b1}'..='\u{03c9}').contains(&c) || "ϑϕϖϰϱϵ".contains(c)
    }) {
        return "variable";
    }
    if value.chars().any(|c| ('\u{0391}'..='\u{03a9}').contains(&c)) {
        return "variable";
    }
    if value.chars().any(|c| c.is_alphabetic()) {
        return "variable";
    }
    "symbol"
}

/// Construct a canonical `char` node.
pub fn char_node(value: &str, role: Option<&str>) -> Value {
    let role = match role {
        Some(r) if is_role(r) => r,
        _ => classify_role(value),
    };
    json!({"type": "char", "value": value, "role": role})
}

/// Construct a canonical `char` node with presentation attributes.
pub fn char_node_with(
    value: &str,
    role: Option<&str>,
    style: Option<&str>,
    color: Option<&str>,
    props: Option<&Value>,
) -> Value {
    let mut out = Map::new();
    out.insert("type".into(), Value::from("char"));
    out.insert("value".into(), Value::from(value));
    let role = match role {
        Some(r) if is_role(r) => r,
        _ => classify_role(value),
    };
    out.insert("role".into(), Value::from(role));
    if let Some(style) = style.filter(|s| !s.is_empty()) {
        out.insert("style".into(), Value::from(style));
    }
    if let Some(color) = color.filter(|s| !s.is_empty()) {
        out.insert("color".into(), Value::from(color));
    }
    if let Some(props) = props {
        if js_truthy(props) {
            out.insert("props".into(), props.clone());
        }
    }
    Value::Object(out)
}

/// Construct a canonical `text` node.
pub fn text_node(value: &str, role: &str) -> Value {
    let role = if is_role(role) { role } else { "text" };
    json!({"type": "text", "text": value, "role": role})
}

/// Construct a canonical `space` node.
pub fn space_node(width: &str, em: Option<f64>) -> Value {
    let mut out = Map::new();
    out.insert("type".into(), Value::from("space"));
    out.insert("width".into(), Value::from(width));
    if let Some(em) = em {
        out.insert("em".into(), Value::from(em));
    }
    Value::Object(out)
}

fn normalize_slots(raw: Option<&Value>) -> Value {
    let mut slots: Vec<Value> = Vec::new();
    if let Some(Value::Array(list)) = raw {
        for slot in list {
            match slot {
                Value::Array(items) => {
                    slots.push(Value::Array(items.iter().map(normalize_node).collect()));
                }
                _ => slots.push(Value::Array(Vec::new())),
            }
        }
    }
    Value::Array(slots)
}

/// Normalise one AST node, mirroring `normalizeNode` in the editor.
pub fn normalize_node(node: &Value) -> Value {
    match node {
        Value::String(text) => char_node(text, None),
        Value::Array(items) => json!({"type": "row", "children": items.iter().map(normalize_node).collect::<Vec<_>>()}),
        Value::Object(map) => normalize_object(map),
        _ => char_node("?", None),
    }
}

fn normalize_object(node: &Map<String, Value>) -> Value {
    let ntype = node.get("type").and_then(|v| v.as_str()).unwrap_or("");
    match ntype {
        "row" => {
            let children = match node.get("children") {
                Some(Value::Array(items)) => items.iter().map(normalize_node).collect::<Vec<_>>(),
                _ => Vec::new(),
            };
            json!({"type": "row", "children": children})
        }
        "char" => {
            let raw = node.get("value").or_else(|| node.get("char"));
            let ch = raw.map(js_string).unwrap_or_default();
            let role = node
                .get("role")
                .and_then(|v| v.as_str())
                .filter(|r| is_role(r))
                .map(|r| r.to_string())
                .unwrap_or_else(|| classify_role(&ch).to_string());
            let mut out = Map::new();
            out.insert("type".into(), Value::from("char"));
            out.insert("value".into(), Value::from(ch));
            out.insert("role".into(), Value::from(role));
            if let Some(style) = node.get("style") {
                if js_truthy(style) {
                    out.insert("style".into(), style.clone());
                }
            }
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            if let Some(props) = node.get("props") {
                if let Value::Object(inner) = props {
                    if !inner.is_empty() {
                        out.insert("props".into(), props.clone());
                    }
                }
            }
            Value::Object(out)
        }
        "text" => {
            let raw = node.get("text");
            let text = raw.map(js_string).unwrap_or_default();
            let role = node
                .get("role")
                .and_then(|v| v.as_str())
                .filter(|r| is_role(r))
                .unwrap_or("text")
                .to_string();
            let mut out = Map::new();
            out.insert("type".into(), Value::from("text"));
            out.insert("text".into(), Value::from(text));
            out.insert("role".into(), Value::from(role));
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            Value::Object(out)
        }
        "space" => {
            let mut out = Map::new();
            out.insert("type".into(), Value::from("space"));
            if let Some(width) = node.get("width") {
                if js_truthy(width) {
                    out.insert("width".into(), width.clone());
                }
            }
            if let Some(em) = node.get("em") {
                if !em.is_null() {
                    let value = to_number(em);
                    out.insert(
                        "em".into(),
                        Number::from_f64(value).map(Value::Number).unwrap_or(Value::Null),
                    );
                }
            }
            if let Some(props) = node.get("props") {
                if js_truthy(props) {
                    out.insert("props".into(), props.clone());
                }
            }
            Value::Object(out)
        }
        "template" => {
            let template = node
                .get("template")
                .filter(|v| js_truthy(v))
                .cloned()
                .unwrap_or_else(|| Value::from("frac"));
            let props = node
                .get("props")
                .filter(|v| js_truthy(v))
                .cloned()
                .unwrap_or_else(|| json!({}));
            let mut out = Map::new();
            out.insert("type".into(), Value::from("template"));
            out.insert("template".into(), template);
            out.insert("slots".into(), normalize_slots(node.get("slots")));
            out.insert("props".into(), props);
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            Value::Object(out)
        }
        "lines" => {
            let raw_lines: &[Value] = match node.get("lines").or_else(|| node.get("rows")) {
                Some(Value::Array(items)) => items.as_slice(),
                _ => &[],
            };
            let mut lines: Vec<Value> = raw_lines
                .iter()
                .map(|line| match line {
                    Value::Array(items) => {
                        Value::Array(items.iter().map(normalize_node).collect())
                    }
                    _ => Value::Array(Vec::new()),
                })
                .collect();
            if lines.is_empty() {
                lines.push(Value::Array(Vec::new()));
            }
            let props_value = node
                .get("props")
                .filter(|v| js_truthy(v))
                .cloned()
                .unwrap_or_else(|| json!({}));
            let mut props = match props_value {
                Value::Object(map) => map,
                _ => Map::new(),
            };
            let align_raw = node
                .get("align")
                .and_then(|v| v.as_str())
                .or_else(|| props.get("align").and_then(|v| v.as_str()));
            let align = normalize_lines_align(align_raw);
            let valign_raw = node
                .get("valign")
                .and_then(|v| v.as_str())
                .or_else(|| props.get("valign").and_then(|v| v.as_str()));
            let valign = normalize_lines_valign(valign_raw);
            props.remove("align");
            props.remove("valign");
            let mut out = Map::new();
            out.insert("type".into(), Value::from("lines"));
            out.insert("lines".into(), Value::Array(lines));
            out.insert("align".into(), Value::from(align));
            out.insert("valign".into(), Value::from(valign));
            out.insert("props".into(), Value::Object(props));
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            Value::Object(out)
        }
        "matrix" | "pile" => {
            let mut rows: Vec<Value> = Vec::new();
            if let Some(Value::Array(raw_rows)) = node.get("rows") {
                if ntype == "matrix" {
                    for row in raw_rows {
                        let cells: Vec<&Value> = match row {
                            Value::Array(cells) => cells.iter().collect(),
                            Value::Object(map) => match map.get("cells") {
                                Some(Value::Array(cells)) => cells.iter().collect(),
                                _ => Vec::new(),
                            },
                            _ => Vec::new(),
                        };
                        let mut norm_cells: Vec<Value> = Vec::new();
                        for cell in cells {
                            match cell {
                                Value::Array(items) => norm_cells
                                    .push(Value::Array(items.iter().map(normalize_node).collect())),
                                _ => norm_cells.push(Value::Array(Vec::new())),
                            }
                        }
                        rows.push(json!({"cells": norm_cells}));
                    }
                } else {
                    for row in raw_rows {
                        match row {
                            Value::Array(items) => rows.push(Value::Array(items.iter().map(normalize_node).collect())),
                            _ => rows.push(Value::Array(Vec::new())),
                        }
                    }
                }
            }
            let props = node
                .get("props")
                .filter(|v| js_truthy(v))
                .cloned()
                .unwrap_or_else(|| json!({}));
            let mut out = Map::new();
            out.insert("type".into(), Value::from(ntype));
            out.insert("rows".into(), Value::Array(rows));
            out.insert("props".into(), props);
            for key in ["align", "colAligns", "color"] {
                if let Some(value) = node.get(key) {
                    if js_truthy(value) {
                        out.insert(key.into(), value.clone());
                    }
                }
            }
            Value::Object(out)
        }
        n if is_unary(n) => {
            let props = node
                .get("props")
                .filter(|v| js_truthy(v))
                .cloned()
                .unwrap_or_else(|| json!({}));
            let mut out = Map::new();
            out.insert("type".into(), Value::from(n));
            out.insert("slots".into(), normalize_slots(node.get("slots")));
            out.insert("props".into(), props);
            if let Some(kind) = node.get("kind") {
                if js_truthy(kind) {
                    out.insert("kind".into(), kind.clone());
                }
            }
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            Value::Object(out)
        }
        n if is_opaque(n) => {
            let mut out = Map::new();
            out.insert("type".into(), Value::from(n));
            if let Some(props) = node.get("props") {
                if js_truthy(props) {
                    out.insert("props".into(), props.clone());
                }
            }
            if let Some(color) = node.get("color") {
                if js_truthy(color) {
                    out.insert("color".into(), color.clone());
                }
            }
            Value::Object(out)
        }
        _ => json!({
            "type": "char",
            "value": "?",
            "role": "symbol",
            "props": {"unknownNode": Value::Object(node.clone())},
        }),
    }
}

fn empty_math(children: Vec<Value>) -> Value {
    let mut out = Map::new();
    out.insert("version".into(), Value::from(AST_VERSION));
    out.insert("type".into(), Value::from("math"));
    out.insert("style".into(), Value::from("display"));
    out.insert("children".into(), Value::Array(children));
    Value::Object(out)
}

/// Construct a canonical `math` root.
pub fn create_math(children: Option<&[Value]>, style: &str, metadata: Option<&Value>) -> Value {
    let mut doc = Map::new();
    doc.insert("version".into(), Value::from(AST_VERSION));
    doc.insert("type".into(), Value::from("math"));
    doc.insert(
        "style".into(),
        Value::from(if style == "inline" { "inline" } else { "display" }),
    );
    doc.insert(
        "children".into(),
        Value::Array(children.map(|c| c.to_vec()).unwrap_or_default()),
    );
    if let Some(meta) = metadata {
        if js_truthy(meta) {
            doc.insert("metadata".into(), meta.clone());
        }
    }
    normalize_ast(&Value::Object(doc))
}

/// Return the canonical `math` root for any accepted AST input.
pub fn normalize_ast(doc: &Value) -> Value {
    match doc {
        Value::Object(map) => {
            if map.get("type").and_then(|v| v.as_str()) != Some("math") {
                if map.get("type").and_then(|v| v.as_str()) == Some("row") {
                    if let Some(Value::Array(children)) = map.get("children") {
                        return empty_math(children.iter().map(normalize_node).collect());
                    }
                }
                return empty_math(vec![normalize_node(doc)]);
            }
            let mut children: Vec<Value> = Vec::new();
            if let Some(Value::Array(list)) = map.get("children") {
                for child in list {
                    if js_truthy(child) {
                        children.push(normalize_node(child));
                    }
                }
            }
            let mut out = Map::new();
            out.insert("version".into(), Value::from(AST_VERSION));
            out.insert("type".into(), Value::from("math"));
            out.insert(
                "style".into(),
                Value::from(if map.get("style").and_then(|v| v.as_str()) == Some("inline") {
                    "inline"
                } else {
                    "display"
                }),
            );
            out.insert("children".into(), Value::Array(children));
            if let Some(metadata) = map.get("metadata") {
                if metadata.is_object() || metadata.is_array() {
                    out.insert("metadata".into(), metadata.clone());
                }
            }
            Value::Object(out)
        }
        Value::Array(items) => empty_math(items.iter().map(normalize_node).collect()),
        Value::Null => empty_math(Vec::new()),
        other => empty_math(vec![normalize_node(other)]),
    }
}

/// Deterministic JSON with sorted object keys and no whitespace.
pub fn canonical_json(value: &Value) -> String {
    match value {
        Value::Null => "null".to_string(),
        Value::Bool(true) => "true".to_string(),
        Value::Bool(false) => "false".to_string(),
        Value::Number(number) => js_number_text(number),
        Value::String(text) => serde_json::to_string(text).unwrap_or_else(|_| "\"\"".to_string()),
        Value::Array(items) => {
            let parts: Vec<String> = items.iter().map(canonical_json).collect();
            format!("[{}]", parts.join(","))
        }
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let parts: Vec<String> = keys
                .iter()
                .map(|key| {
                    format!(
                        "{}:{}",
                        serde_json::to_string(key).unwrap_or_else(|_| "\"\"".to_string()),
                        canonical_json(&map[*key])
                    )
                })
                .collect();
            format!("{{{}}}", parts.join(","))
        }
    }
}

pub fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    let digest = hasher.finalize();
    digest.iter().map(|b| format!("{:02x}", b)).collect()
}

/// SHA-256 of the canonical JSON of the normalised AST.
pub fn canonical_hash(doc: &Value) -> String {
    sha256_hex(canonical_json(&normalize_ast(doc)).as_bytes())
}

/// Build an RFC 6901 JSON pointer from path tokens.
pub fn json_pointer(parts: &[String]) -> String {
    if parts.is_empty() {
        return String::new();
    }
    let escaped: Vec<String> = parts
        .iter()
        .map(|p| p.replace('~', "~0").replace('/', "~1"))
        .collect();
    format!("/{}", escaped.join("/"))
}

/// Split a JSON pointer back into unescaped tokens.
pub fn pointer_parts(pointer: &str) -> Vec<String> {
    if pointer.is_empty() {
        return Vec::new();
    }
    let body = pointer.strip_prefix('/').unwrap_or(pointer);
    body.split('/')
        .map(|part| part.replace("~1", "/").replace("~0", "~"))
        .collect()
}

fn push_path(path: &[String], part: impl Into<String>) -> Vec<String> {
    let mut out = path.to_vec();
    out.push(part.into());
    out
}

fn walk_node<'a>(node: &'a Value, path: &[String], out: &mut Vec<(Vec<String>, &'a Value)>) {
    out.push((path.to_vec(), node));
    let map = match node {
        Value::Object(map) => map,
        _ => return,
    };
    let ntype = map.get("type").and_then(|v| v.as_str()).unwrap_or("");
    if ntype == "math" || ntype == "row" {
        if let Some(Value::Array(children)) = map.get("children") {
            for (index, child) in children.iter().enumerate() {
                if child.is_object() {
                    walk_node(child, &push_path(&push_path(path, "children"), index.to_string()), out);
                }
            }
        }
    } else if ntype == "template" || is_unary(ntype) {
        if let Some(Value::Array(slots)) = map.get("slots") {
            for (s_index, slot) in slots.iter().enumerate() {
                if let Value::Array(items) = slot {
                    for (index, child) in items.iter().enumerate() {
                        if child.is_object() {
                            let mut child_path = push_path(path, "slots");
                            child_path.push(s_index.to_string());
                            child_path.push(index.to_string());
                            walk_node(child, &child_path, out);
                        }
                    }
                }
            }
        }
    } else if ntype == "matrix" {
        if let Some(Value::Array(rows)) = map.get("rows") {
            for (r_index, row) in rows.iter().enumerate() {
                let cells: &[Value] = match row {
                    Value::Object(inner) => inner.get("cells").and_then(|v| v.as_array()).map(|v| v.as_slice()).unwrap_or(&[]),
                    Value::Array(items) => items.as_slice(),
                    _ => &[],
                };
                for (c_index, cell) in cells.iter().enumerate() {
                    if let Value::Array(items) = cell {
                        for (index, child) in items.iter().enumerate() {
                            if child.is_object() {
                                let mut child_path = push_path(path, "rows");
                                child_path.push(r_index.to_string());
                                child_path.push("cells".to_string());
                                child_path.push(c_index.to_string());
                                child_path.push(index.to_string());
                                walk_node(child, &child_path, out);
                            }
                        }
                    }
                }
            }
        }
    } else if ntype == "pile" {
        if let Some(Value::Array(rows)) = map.get("rows") {
            for (r_index, row) in rows.iter().enumerate() {
                if let Value::Array(items) = row {
                    for (index, child) in items.iter().enumerate() {
                        if child.is_object() {
                            let mut child_path = push_path(path, "rows");
                            child_path.push(r_index.to_string());
                            child_path.push(index.to_string());
                            walk_node(child, &child_path, out);
                        }
                    }
                }
            }
        }
    } else if ntype == "lines" {
        if let Some(Value::Array(lines)) = map.get("lines") {
            for (l_index, line) in lines.iter().enumerate() {
                if let Value::Array(items) = line {
                    for (index, child) in items.iter().enumerate() {
                        if child.is_object() {
                            let mut child_path = push_path(path, "lines");
                            child_path.push(l_index.to_string());
                            child_path.push(index.to_string());
                            walk_node(child, &child_path, out);
                        }
                    }
                }
            }
        }
    }
}

/// Yield `(path, node)` pairs in document order for a normalised or raw AST.
pub fn iter_nodes(doc: &Value) -> Vec<(Vec<String>, Value)> {
    let root = if doc.get("type").and_then(|v| v.as_str()) == Some("math") {
        doc.clone()
    } else {
        normalize_ast(doc)
    };
    let mut out: Vec<(Vec<String>, &Value)> = Vec::new();
    walk_node(&root, &[], &mut out);
    out.into_iter().map(|(path, node)| (path, node.clone())).collect()
}

fn check_slots(slots: Option<&Value>, path: &[String], errors: &mut Vec<String>) {
    let Some(slots) = slots else {
        errors.push(format!("{}: slots must be an array", json_pointer(path)));
        return;
    };
    let Value::Array(list) = slots else {
        errors.push(format!("{}: slots must be an array", json_pointer(path)));
        return;
    };
    for (s_index, slot) in list.iter().enumerate() {
        let Value::Array(items) = slot else {
            let mut child = push_path(path, "slots");
            child.push(s_index.to_string());
            errors.push(format!("{}: slot must be an array", json_pointer(&child)));
            continue;
        };
        for (index, item) in items.iter().enumerate() {
            if !(item.is_object() || item.is_string() || item.is_array()) {
                let mut child = push_path(path, "slots");
                child.push(s_index.to_string());
                child.push(index.to_string());
                errors.push(format!(
                    "{}: node must be an object, string or array",
                    json_pointer(&child)
                ));
            }
        }
    }
}

fn validate_node(node: &Value, path: &[String], errors: &mut Vec<String>, warnings: &mut Vec<String>) {
    match node {
        Value::String(_) => return,
        Value::Array(items) => {
            for (index, item) in items.iter().enumerate() {
                let mut child = path.to_vec();
                child.push(index.to_string());
                validate_node(item, &child, errors, warnings);
            }
            return;
        }
        Value::Object(map) => {
            let ntype = map.get("type").and_then(|v| v.as_str());
            let Some(ntype) = ntype.filter(|t| is_known_type(t)) else {
                let name = map.get("type").map(|v| v.to_string()).unwrap_or_else(|| "None".to_string());
                errors.push(format!("{}: unknown node type {}", json_pointer(path), name));
                return;
            };
            if ntype == "row" {
                match map.get("children") {
                    Some(Value::Array(children)) => {
                        for (index, child) in children.iter().enumerate() {
                            let mut child_path = push_path(path, "children");
                            child_path.push(index.to_string());
                            validate_node(child, &child_path, errors, warnings);
                        }
                    }
                    _ => errors.push(format!("{}: row.children must be an array", json_pointer(path))),
                }
                return;
            }
            if ntype == "char" {
                let value = map.get("value");
                if !matches!(value, Some(Value::String(_))) {
                    errors.push(format!("{}: char.value must be a string", json_pointer(path)));
                }
                if let Some(role) = map.get("role") {
                    if !matches!(role, Value::String(r) if is_role(r)) {
                        errors.push(format!("{}: unknown role {}", json_pointer(path), role));
                    }
                }
                if let Some(props) = map.get("props") {
                    if !props.is_object() {
                        errors.push(format!("{}: char.props must be an object", json_pointer(path)));
                    }
                }
                if value.and_then(|v| v.as_str()) == Some("") {
                    warnings.push(format!("{}: empty char node", json_pointer(path)));
                }
                return;
            }
            if ntype == "text" {
                if !matches!(map.get("text"), Some(Value::String(_))) {
                    errors.push(format!("{}: text.text must be a string", json_pointer(path)));
                }
                if let Some(role) = map.get("role") {
                    if !matches!(role, Value::String(r) if is_role(r)) {
                        errors.push(format!("{}: unknown role {}", json_pointer(path), role));
                    }
                }
                return;
            }
            if ntype == "space" {
                if let Some(width) = map.get("width") {
                    let ok = matches!(width, Value::String(w) if ["thin", "medium", "thick", "quad", "negthin", "custom"].contains(&w.as_str()));
                    if !ok {
                        errors.push(format!("{}: unknown space width {}", json_pointer(path), width));
                    }
                }
                return;
            }
            if ntype == "template" {
                let name = map.get("template").and_then(|v| v.as_str());
                if name.map(|n| n.is_empty()).unwrap_or(true) {
                    errors.push(format!("{}: template.name must be a non-empty string", json_pointer(path)));
                }
                check_slots(map.get("slots"), path, errors);
                if let Some(props) = map.get("props") {
                    if !props.is_object() {
                        errors.push(format!("{}: template.props must be an object", json_pointer(path)));
                    }
                }
                if let Some(Value::Array(slots)) = map.get("slots") {
                    for (s_index, slot) in slots.iter().enumerate() {
                        if let Value::Array(items) = slot {
                            for (index, item) in items.iter().enumerate() {
                                let mut child = push_path(path, "slots");
                                child.push(s_index.to_string());
                                child.push(index.to_string());
                                validate_node(item, &child, errors, warnings);
                            }
                        }
                    }
                }
                return;
            }
            if is_unary(ntype) {
                check_slots(map.get("slots"), path, errors);
                if let Some(Value::Array(slots)) = map.get("slots") {
                    for (s_index, slot) in slots.iter().enumerate() {
                        if let Value::Array(items) = slot {
                            for (index, item) in items.iter().enumerate() {
                                let mut child = push_path(path, "slots");
                                child.push(s_index.to_string());
                                child.push(index.to_string());
                                validate_node(item, &child, errors, warnings);
                            }
                        }
                    }
                }
                return;
            }
            if ntype == "matrix" {
                let Some(Value::Array(rows)) = map.get("rows") else {
                    errors.push(format!("{}: matrix.rows must be an array", json_pointer(path)));
                    return;
                };
                for (r_index, row) in rows.iter().enumerate() {
                    let cells = match row {
                        Value::Object(inner) => inner.get("cells").and_then(|v| v.as_array()),
                        Value::Array(items) => Some(items),
                        _ => None,
                    };
                    let Some(cells) = cells else {
                        let mut child = push_path(path, "rows");
                        child.push(r_index.to_string());
                        errors.push(format!("{}: matrix row needs a cells array", json_pointer(&child)));
                        continue;
                    };
                    for (c_index, cell) in cells.iter().enumerate() {
                        let Value::Array(items) = cell else {
                            let mut child = push_path(path, "rows");
                            child.push(r_index.to_string());
                            child.push("cells".to_string());
                            child.push(c_index.to_string());
                            errors.push(format!("{}: cell must be an array", json_pointer(&child)));
                            continue;
                        };
                        for (index, item) in items.iter().enumerate() {
                            let mut child = push_path(path, "rows");
                            child.push(r_index.to_string());
                            child.push("cells".to_string());
                            child.push(c_index.to_string());
                            child.push(index.to_string());
                            validate_node(item, &child, errors, warnings);
                        }
                    }
                }
                return;
            }
            if ntype == "pile" {
                let Some(Value::Array(rows)) = map.get("rows") else {
                    errors.push(format!("{}: pile.rows must be an array", json_pointer(path)));
                    return;
                };
                for (r_index, row) in rows.iter().enumerate() {
                    let Value::Array(items) = row else {
                        let mut child = push_path(path, "rows");
                        child.push(r_index.to_string());
                        errors.push(format!("{}: pile row must be an array", json_pointer(&child)));
                        continue;
                    };
                    for (index, item) in items.iter().enumerate() {
                        let mut child = push_path(path, "rows");
                        child.push(r_index.to_string());
                        child.push(index.to_string());
                        validate_node(item, &child, errors, warnings);
                    }
                }
                return;
            }
            if ntype == "lines" {
                let Some(Value::Array(lines)) = map.get("lines") else {
                    errors.push(format!("{}: lines.lines must be an array", json_pointer(path)));
                    return;
                };
                if lines.is_empty() {
                    errors.push(format!("{}: lines must contain at least one line", json_pointer(path)));
                }
                for (l_index, line) in lines.iter().enumerate() {
                    let Value::Array(items) = line else {
                        let mut child = push_path(path, "lines");
                        child.push(l_index.to_string());
                        errors.push(format!("{}: line must be an array", json_pointer(&child)));
                        continue;
                    };
                    for (index, item) in items.iter().enumerate() {
                        let mut child = push_path(path, "lines");
                        child.push(l_index.to_string());
                        child.push(index.to_string());
                        validate_node(item, &child, errors, warnings);
                    }
                }
                for key in ["align", "valign"] {
                    if let Some(value) = map.get(key) {
                        if !value.is_null() && !value.is_string() {
                            errors.push(format!("{}: {key} must be a string", json_pointer(path)));
                        }
                    }
                }
                return;
            }
            if let Some(props) = map.get("props") {
                if !props.is_object() {
                    errors.push(format!("{}: props must be an object", json_pointer(path)));
                }
            }
        }
        _ => errors.push(format!("{}: node must be an object", json_pointer(path))),
    }
}

/// Validate raw AST structure and report errors with JSON pointers.
pub fn validate_ast(doc: &Value) -> Value {
    let mut errors: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let Value::Object(map) = doc else {
        return json!({"ok": false, "errors": ["/: root must be an object"], "warnings": [], "node_count": 0});
    };
    if map.get("type").and_then(|v| v.as_str()) != Some("math") {
        errors.push("/: root must be type \"math\"".to_string());
    }
    match map.get("children") {
        Some(Value::Array(children)) => {
            for (index, child) in children.iter().enumerate() {
                validate_node(child, &["children".to_string(), index.to_string()], &mut errors, &mut warnings);
            }
        }
        _ => errors.push("/children: must be an array".to_string()),
    }
    if let Some(style) = map.get("style") {
        if !matches!(style.as_str(), Some("display") | Some("inline")) {
            errors.push("/style: must be \"display\" or \"inline\"".to_string());
        }
    }
    let node_count = iter_nodes(&normalize_ast(doc)).len();
    json!({
        "ok": errors.is_empty(),
        "errors": errors,
        "warnings": warnings,
        "node_count": node_count,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_doc() -> Value {
        json!({
            "version": 1, "type": "math", "style": "display",
            "children": [
                {"type": "char", "value": "x", "role": "variable"},
                {"type": "template", "template": "frac",
                 "slots": [[{"type": "char", "value": "1", "role": "number"}],
                           [{"type": "char", "value": "2", "role": "number"}]],
                 "props": {}}
            ]
        })
    }

    #[test]
    fn canonical_bytes_and_hashes_match_the_reference() {
        let doc = sample_doc();
        let normalised = normalize_ast(&doc);
        assert_eq!(
            canonical_json(&normalised),
            "{\"children\":[{\"role\":\"variable\",\"type\":\"char\",\"value\":\"x\"},{\"props\":{},\"slots\":[[{\"role\":\"number\",\"type\":\"char\",\"value\":\"1\"}],[{\"role\":\"number\",\"type\":\"char\",\"value\":\"2\"}]],\"template\":\"frac\",\"type\":\"template\"}],\"style\":\"display\",\"type\":\"math\",\"version\":1}"
        );
        assert_eq!(
            canonical_hash(&doc),
            "6ec21f6bdae71822cd6e92712ff1b8d3682809712769fc6f2e92df1522b1fba7"
        );
    }

    #[test]
    fn root_defaults_and_wrappers() {
        assert_eq!(normalize_ast(&json!(["x", "y"]))["type"], "math");
        assert_eq!(normalize_ast(&json!(["x", "y"]))["style"], "display");
        assert_eq!(normalize_ast(&json!({"type": "row", "children": ["x"]}))["children"].as_array().unwrap().len(), 1);
        assert_eq!(normalize_ast(&Value::Null)["children"].as_array().unwrap().len(), 0);
        let inline = normalize_ast(&json!({"type": "math", "style": "inline", "children": []}));
        assert_eq!(inline["style"], "inline");
        let unknown = normalize_ast(&json!({"type": "math", "style": "weird", "children": []}));
        assert_eq!(unknown["style"], "display");
    }

    #[test]
    fn falsy_children_dropped_and_node_shorthands() {
        let doc = normalize_ast(&json!({"type": "math", "children": [null, false, 0, "", "x", ["y"]]}));
        let children = doc["children"].as_array().unwrap();
        assert_eq!(children.len(), 2);
        assert_eq!(children[0], json!({"type": "char", "value": "x", "role": "variable"}));
        assert_eq!(children[1]["type"], "row");
        // A numeric child is truthy in JavaScript and normalises to "?".
        let doc = normalize_ast(&json!({"type": "math", "children": [5]}));
        assert_eq!(doc["children"][0]["value"], "?");
    }

    #[test]
    fn char_variants() {
        let ch = normalize_node(&json!({"type": "char", "char": "a"}));
        assert_eq!(ch["value"], "a");
        assert_eq!(ch["role"], "variable");
        let ch = normalize_node(&json!({"type": "char", "value": "+", "role": "bogus"}));
        assert_eq!(ch["role"], "operator");
        let ch = normalize_node(&json!({"type": "char", "value": "x", "style": "bold", "color": "red", "props": {}}));
        assert_eq!(ch["style"], "bold");
        assert_eq!(ch["color"], "red");
        assert!(ch.get("props").is_none());
        let ch = normalize_node(&json!({"type": "char", "value": "x", "style": ""}));
        assert!(ch.get("style").is_none());
    }

    #[test]
    fn text_space_and_template_nodes() {
        let t = normalize_node(&json!({"type": "text", "text": "hi", "role": "bogus"}));
        assert_eq!(t, json!({"type": "text", "text": "hi", "role": "text"}));
        let s = normalize_node(&json!({"type": "space", "width": "quad", "em": "0.5"}));
        assert_eq!(s["width"], "quad");
        assert_eq!(s["em"], 0.5);
        let s = normalize_node(&json!({"type": "space"}));
        assert_eq!(s, json!({"type": "space"}));
        let tpl = normalize_node(&json!({"type": "template", "slots": [["x"], "bad"]}));
        assert_eq!(tpl["template"], "frac");
        assert_eq!(tpl["props"], json!({}));
        assert_eq!(tpl["slots"].as_array().unwrap().len(), 2);
        assert_eq!(tpl["slots"][1], json!([]));
    }

    #[test]
    fn matrix_pile_unary_and_opaque_nodes() {
        let m = normalize_node(&json!({"type": "matrix", "rows": [[["a"]], {"cells": [["b"]]}], "align": "l"}));
        assert_eq!(m["rows"][0]["cells"][0][0]["value"], "a");
        assert_eq!(m["rows"][1]["cells"][0][0]["value"], "b");
        // A row written as a flat list of nodes has no cells unless wrapped again.
        let flat = normalize_node(&json!({"type": "matrix", "rows": [["a"]]}));
        assert_eq!(flat["rows"][0]["cells"][0], json!([]));
        assert_eq!(m["align"], "l");
        let p = normalize_node(&json!({"type": "pile", "rows": [["a"], "bad"]}));
        assert_eq!(p["rows"].as_array().unwrap().len(), 2);
        let a = normalize_node(&json!({"type": "accent", "slots": [["x"]], "kind": "vec"}));
        assert_eq!(a["type"], "accent");
        assert_eq!(a["kind"], "vec");
        let o = normalize_node(&json!({"type": "lewis", "props": {"x": 1}}));
        assert_eq!(o, json!({"type": "lewis", "props": {"x": 1}}));
        let u = normalize_node(&json!({"type": "mystery", "foo": 1}));
        assert_eq!(u["value"], "?");
        assert_eq!(u["props"]["unknownNode"]["foo"], 1);
    }

    #[test]
    fn idempotent_and_metadata_preserved() {
        let doc = json!({"type": "math", "metadata": {"source": "doc"}, "children": ["x"]});
        let once = normalize_ast(&doc);
        let twice = normalize_ast(&once);
        assert_eq!(canonical_json(&once), canonical_json(&twice));
        assert_eq!(once["metadata"]["source"], "doc");
    }

    #[test]
    fn roles_and_validation() {
        assert_eq!(classify_role("x"), "variable");
        assert_eq!(classify_role("α"), "variable");
        assert_eq!(classify_role("+"), "operator");
        assert_eq!(classify_role("−"), "operator");
        assert_eq!(classify_role("="), "relation");
        assert_eq!(classify_role("("), "open");
        assert_eq!(classify_role(")"), "close");
        assert_eq!(classify_role(","), "punctuation");
        assert_eq!(classify_role(" "), "space");
        assert_eq!(classify_role("∑"), "operator");
        assert_eq!(classify_role("x1"), "number");
        assert_eq!(classify_role("?"), "symbol");
        let report = validate_ast(&sample_doc());
        assert_eq!(report["ok"], true);
        assert_eq!(report["errors"].as_array().unwrap().len(), 0);
        assert!(report["node_count"].as_u64().unwrap() >= 5);
        let bad = validate_ast(&json!({"type": "math", "children": [{"type": "bogus"}]}));
        assert_eq!(bad["ok"], false);
        assert!(bad["errors"][0].as_str().unwrap().contains("unknown node type"));
        let bad = validate_ast(&json!({"type": "row"}));
        assert_eq!(bad["ok"], false);
    }

    #[test]
    fn iter_nodes_and_pointer_helpers() {
        let nodes = iter_nodes(&sample_doc());
        let paths: Vec<String> = nodes.iter().map(|(p, _)| json_pointer(p)).collect();
        assert!(paths.contains(&"/children/0".to_string()));
        assert!(paths.contains(&"/children/1/slots/0/0".to_string()));
        assert_eq!(json_pointer(&[]), "");
        assert_eq!(json_pointer(&["a/b".to_string(), "c~d".to_string()]), "/a~1b/c~0d");
        assert_eq!(pointer_parts("/a~1b/c~0d"), vec!["a/b", "c~d"]);
        assert!(pointer_parts("").is_empty());
    }

    #[test]
    fn create_math_helper() {
        let doc = create_math(Some(&[json!("x")]), "inline", Some(&json!({"a": 1})));
        assert_eq!(doc["style"], "inline");
        assert_eq!(doc["children"][0]["value"], "x");
        assert_eq!(doc["metadata"]["a"], 1);
    }
}
