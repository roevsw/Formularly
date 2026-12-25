//! Presentation-independent semantic form and hashing for Formularly ASTs.
//!
//! Two trees can describe the same equation while differing in ways a
//! document writer is free to change: object key order, implicit defaults,
//! character runs split or joined, a `row` wrapper around a sequence, or a
//! node written as `{type: 'accent', ...}` rather than
//! `{type: 'template', template: 'accent'}`.  Colour and paint attributes are
//! stripped here so that a colour-only rewrite compares equal to the original;
//! mathematical style (`bold`, `italic` ...) is kept.

use serde_json::{json, Map, Value};
use unicode_normalization::UnicodeNormalization;

use super::canonical::{canonical_json, is_role, is_unary, js_truthy, normalize_ast, sha256_hex};

pub const PRESENTATION_PROPS: [&str; 15] = [
    "color", "fill", "stroke", "border", "lineColor", "background", "opacity", "highlight",
    "font", "fontSize", "size", "scale", "strokeWidth", "shadow", "borderColor",
];

pub const EDITOR_HINTS: [&str; 2] = ["hasSub", "hasSup"];

const INDEXED_SLOTS: [&str; 12] = [
    "frac", "mixed", "binom", "root", "longdiv", "scripts", "nary", "accent", "overunder",
    "arrow", "box", "strike",
];

fn slot_limit(name: &str) -> Option<usize> {
    match name {
        "frac" => Some(2),
        "mixed" => Some(3),
        "binom" => Some(2),
        "root" => Some(2),
        "longdiv" => Some(2),
        "scripts" => Some(5),
        "nary" => Some(5),
        "accent" => Some(1),
        "overunder" => Some(2),
        "arrow" => Some(2),
        "box" => Some(1),
        "strike" => Some(1),
        "phantom" => Some(1),
        _ => None,
    }
}

fn template_defaults(name: &str) -> Option<Vec<(&'static str, Value)>> {
    let defaults: Vec<(&'static str, Value)> = match name {
        "frac" => vec![("variant", json!("bar"))],
        "accent" => vec![("kind", json!("hat"))],
        "overunder" => vec![("kind", json!("overline"))],
        "arrow" => vec![("kind", json!("rightarrow"))],
        "box" => vec![("shape", json!("rect")), ("fill", json!("transparent"))],
        "strike" => vec![("kind", json!("single"))],
        "nary" => vec![
            ("limits", json!("auto")),
            ("integral", json!(false)),
            ("operatorText", json!(false)),
            ("op", json!("\u{2211}")),
        ],
        "fence" => vec![("left", json!("(")), ("right", json!(")"))],
        _ => return None,
    };
    Some(defaults)
}

fn nfc(text: &str) -> String {
    text.nfc().collect()
}

fn clean_props(props: Option<&Value>) -> Map<String, Value> {
    let mut out = Map::new();
    let Some(Value::Object(map)) = props else {
        return out;
    };
    for (key, value) in map {
        if PRESENTATION_PROPS.contains(&key.as_str()) || EDITOR_HINTS.contains(&key.as_str()) {
            continue;
        }
        if value.is_null() {
            continue;
        }
        if let Value::Array(items) = value {
            if items.is_empty() {
                continue;
            }
        }
        if let Value::Object(inner) = value {
            if inner.is_empty() {
                continue;
            }
        }
        out.insert(key.clone(), value.clone());
    }
    out
}

fn drop_defaults(name: &str, props: &mut Map<String, Value>) {
    let Some(defaults) = template_defaults(name) else { return };
    for (key, default) in defaults {
        if let Some(value) = props.get(key) {
            if canonical_json(value) == canonical_json(&default) {
                props.remove(key);
            }
        }
    }
}

fn space_em(node: &Value) -> f64 {
    let map = match node {
        Value::Object(map) => map,
        _ => return 3.0 / 18.0,
    };
    let width = map
        .get("width")
        .and_then(|v| v.as_str())
        .filter(|w| !w.is_empty())
        .unwrap_or("thin");
    if width == "custom" {
        return match map.get("em") {
            None | Some(Value::Null) => 0.25,
            Some(value) => value.as_f64().unwrap_or(0.25),
        };
    }
    match width {
        "thin" => 3.0 / 18.0,
        "medium" => 4.0 / 18.0,
        "thick" => 5.0 / 18.0,
        "quad" => 1.0,
        "negthin" => 0.0,
        _ => 3.0 / 18.0,
    }
}

fn space_from_em(em: f64) -> Value {
    if em <= 1e-12 {
        return json!({"type": "space", "width": "negthin"});
    }
    for (value, name) in [
        (3.0 / 18.0, "thin"),
        (4.0 / 18.0, "medium"),
        (5.0 / 18.0, "thick"),
        (1.0, "quad"),
    ] {
        if (em - value).abs() < 1e-9 {
            return json!({"type": "space", "width": name});
        }
    }
    let rounded = (em * 1e9).round() / 1e9;
    json!({"type": "space", "width": "custom", "em": rounded})
}

fn sem_space(node: &Value) -> Value {
    space_from_em(space_em(node))
}

fn sem_char(node: &Map<String, Value>) -> Value {
    let raw = node.get("value").map(|v| match v {
        Value::String(s) => s.clone(),
        _ => String::new(),
    });
    let value = nfc(&raw.unwrap_or_default());
    let role = node
        .get("role")
        .and_then(|v| v.as_str())
        .filter(|r| !r.is_empty() && is_role(r))
        .unwrap_or("symbol")
        .to_string();
    if value == " " {
        return json!({"type": "space", "width": "custom", "em": 0.25});
    }
    let value = if value == "-" && role != "text" { "\u{2212}".to_string() } else { value };
    let mut out = Map::new();
    out.insert("type".into(), Value::from("char"));
    out.insert("value".into(), Value::from(value));
    out.insert("role".into(), Value::from(role));
    if let Some(style) = node.get("style") {
        if js_truthy(style) {
            out.insert("style".into(), style.clone());
        }
    }
    let props = clean_props(node.get("props"));
    if !props.is_empty() {
        out.insert("props".into(), Value::Object(props));
    }
    Value::Object(out)
}

fn sem_text(node: &Map<String, Value>) -> Value {
    let raw = node.get("text").and_then(|v| v.as_str()).unwrap_or("");
    let role = node.get("role").and_then(|v| v.as_str()).filter(|r| !r.is_empty()).unwrap_or("text");
    json!({"type": "text", "text": nfc(raw), "role": role})
}

fn sem_template(name: &str, raw_slots: Option<&Value>, raw_props: Option<&Value>) -> Value {
    let mut props = clean_props(raw_props);
    let raw_slot_list: &[Value] = match raw_slots {
        Some(Value::Array(items)) => items.as_slice(),
        _ => &[],
    };
    let mut slots: Vec<Value> = raw_slot_list
        .iter()
        .map(|slot| match slot {
            Value::Array(items) => Value::Array(sem_seq(items)),
            _ => Value::Array(Vec::new()),
        })
        .collect();
    if name == "scripts" {
        let is_tensor = props.get("tensor").map(js_truthy).unwrap_or(false)
            || (props.get("pre").map(js_truthy).unwrap_or(false) && raw_slot_list.len() >= 5);
        props.remove("pre");
        props.remove("tensor");
        if is_tensor {
            props.insert("tensor".into(), Value::Bool(true));
        } else if let Some(Value::Object(raw)) = raw_props {
            if raw.get("pre").map(js_truthy).unwrap_or(false) {
                props.insert("pre".into(), Value::Bool(true));
            }
        }
    } else if name == "root" {
        props.remove("index");
    } else if name == "fence" {
        if slots.len() <= 1 {
            props.remove("middle");
        }
        if props.get("middle").and_then(|v| v.as_str()) == Some("|") {
            props.remove("middle");
        }
    }
    drop_defaults(name, &mut props);
    if name == "scripts" {
        let limit = if props.get("tensor").map(js_truthy).unwrap_or(false) { 5 } else { 3 };
        slots.truncate(limit);
    } else if let Some(limit) = slot_limit(name) {
        slots.truncate(limit);
    }
    if INDEXED_SLOTS.contains(&name) || name == "phantom" {
        while let Some(last) = slots.last() {
            let empty = matches!(last, Value::Array(items) if items.is_empty());
            if empty {
                slots.pop();
            } else {
                break;
            }
        }
    }
    json!({
        "type": "template",
        "template": name,
        "slots": slots,
        "props": Value::Object(props),
    })
}

fn sem_matrix(node: &Map<String, Value>) -> Value {
    let mut rows: Vec<Vec<Value>> = Vec::new();
    let mut max_cols = 0usize;
    if let Some(Value::Array(raw_rows)) = node.get("rows") {
        for row in raw_rows {
            let cells: &[Value] = match row {
                Value::Object(inner) => match inner.get("cells") {
                    Some(Value::Array(cells)) => cells.as_slice(),
                    _ => &[],
                },
                _ => &[],
            };
            let sem_cells: Vec<Value> = cells
                .iter()
                .map(|cell| match cell {
                    Value::Array(items) => Value::Array(sem_seq(items)),
                    _ => Value::Array(Vec::new()),
                })
                .collect();
            max_cols = max_cols.max(sem_cells.len());
            rows.push(sem_cells);
        }
    }
    for row in rows.iter_mut() {
        while row.len() < max_cols {
            row.push(Value::Array(Vec::new()));
        }
    }
    let mut props = clean_props(node.get("props"));
    let mut align = props
        .get("align")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string());
    if align.is_none() {
        align = node.get("align").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).map(|s| s.to_string());
    }
    let mut col_aligns = props.get("colAligns").cloned().filter(|v| js_truthy(v));
    if col_aligns.is_none() {
        col_aligns = node.get("colAligns").cloned().filter(|v| js_truthy(v));
    }
    props.remove("align");
    props.remove("colAligns");
    if let Some(Value::Array(list)) = &col_aligns {
        if !list.is_empty() {
            let first = &list[0];
            if list.iter().all(|item| item == first) {
                align = first.as_str().map(|s| s.to_string());
            } else {
                props.insert("colAligns".into(), Value::Array(list.clone()));
                align = None;
            }
        }
    }
    if let Some(a) = &align {
        if !a.is_empty() && a != "c" {
            props.insert("align".into(), Value::from(a.clone()));
        }
    }
    if props.get("colGap").map(|v| canonical_json(v) == canonical_json(&json!(0.42))).unwrap_or(false) {
        props.remove("colGap");
    }
    if props.get("rowGap").map(|v| canonical_json(v) == canonical_json(&json!(0.24))).unwrap_or(false) {
        props.remove("rowGap");
    }
    let drop_fence = match props.get("fence") {
        None => true,
        Some(Value::Null) => true,
        Some(Value::String(s)) => s.is_empty(),
        Some(Value::Bool(b)) => !*b,
        _ => false,
    };
    if drop_fence {
        props.remove("fence");
    }
    let rows_value: Vec<Value> = rows
        .into_iter()
        .map(|row| json!({"cells": row}))
        .collect();
    json!({"type": "matrix", "rows": rows_value, "props": Value::Object(props)})
}

fn sem_pile(node: &Map<String, Value>) -> Value {
    let mut rows: Vec<Value> = Vec::new();
    if let Some(Value::Array(raw_rows)) = node.get("rows") {
        for row in raw_rows {
            rows.push(match row {
                Value::Array(items) => Value::Array(sem_seq(items)),
                _ => Value::Array(Vec::new()),
            });
        }
    }
    let mut props = clean_props(node.get("props"));
    let align = props
        .get("align")
        .and_then(|v| v.as_str())
        .filter(|s| !s.is_empty())
        .map(|s| s.to_string())
        .or_else(|| node.get("align").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).map(|s| s.to_string()));
    props.remove("align");
    if let Some(a) = align {
        if a != "c" {
            props.insert("align".into(), Value::from(a));
        }
    }
    json!({"type": "pile", "rows": rows, "props": Value::Object(props)})
}

fn sem_lines(node: &Map<String, Value>) -> Value {
    let mut lines: Vec<Value> = Vec::new();
    if let Some(Value::Array(raw_lines)) = node.get("lines") {
        for line in raw_lines {
            lines.push(match line {
                Value::Array(items) => Value::Array(sem_seq(items)),
                _ => Value::Array(Vec::new()),
            });
        }
    }
    if lines.is_empty() {
        lines.push(Value::Array(Vec::new()));
    }
    let mut props = clean_props(node.get("props"));
    let align = node
        .get("align")
        .and_then(|v| v.as_str())
        .or_else(|| props.get("align").and_then(|v| v.as_str()))
        .unwrap_or("left")
        .to_string();
    let valign = node
        .get("valign")
        .and_then(|v| v.as_str())
        .or_else(|| props.get("valign").and_then(|v| v.as_str()))
        .unwrap_or("center")
        .to_string();
    props.remove("align");
    props.remove("valign");
    json!({
        "type": "lines",
        "lines": Value::Array(lines),
        "align": align,
        "valign": valign,
        "props": Value::Object(props),
    })
}

fn sem_opaque(node: &Map<String, Value>) -> Value {
    let mut out = Map::new();
    if let Some(Value::String(t)) = node.get("type") {
        out.insert("type".into(), Value::from(t.clone()));
    }
    let props = clean_props(node.get("props"));
    if !props.is_empty() {
        out.insert("props".into(), Value::Object(props));
    }
    Value::Object(out)
}

fn coalesce_runs(nodes: Vec<Value>) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for node in nodes {
        let ntype = node.get("type").and_then(|v| v.as_str()).unwrap_or("").to_string();
        if !out.is_empty() && (ntype == "char" || ntype == "text") {
            let last_type = out.last().and_then(|v| v.get("type")).and_then(|v| v.as_str()).unwrap_or("");
            if last_type == ntype {
                let key = if ntype == "char" { "value" } else { "text" };
                let strip = |value: &Value| -> Value {
                    match value {
                        Value::Object(map) => {
                            let mut copy = map.clone();
                            copy.remove(key);
                            Value::Object(copy)
                        }
                        other => other.clone(),
                    }
                };
                let left = strip(out.last().unwrap());
                let right = strip(&node);
                if canonical_json(&left) == canonical_json(&right) {
                    let left_text = out.last().and_then(|v| v.get(key)).and_then(|v| v.as_str()).unwrap_or("").to_string();
                    let right_text = node.get(key).and_then(|v| v.as_str()).unwrap_or("");
                    if let Some(Value::Object(map)) = out.last_mut() {
                        map.insert(key.to_string(), Value::from(format!("{}{}", left_text, right_text)));
                    }
                    continue;
                }
            }
        }
        out.push(node);
    }
    out
}

fn coalesce_spaces(nodes: Vec<Value>) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let mut pending: Option<f64> = None;
    for node in nodes {
        if node.get("type").and_then(|v| v.as_str()) == Some("space") {
            let em = space_em(&node);
            pending = Some(match pending {
                None => em,
                Some(value) => value + em,
            });
            continue;
        }
        if let Some(value) = pending.take() {
            out.push(space_from_em(value));
        }
        out.push(node);
    }
    if let Some(value) = pending.take() {
        out.push(space_from_em(value));
    }
    out
}

fn sem_seq(nodes: &[Value]) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for node in nodes {
        let Value::Object(map) = node else { continue };
        let ntype = map.get("type").and_then(|v| v.as_str()).unwrap_or("");
        if ntype == "row" {
            if let Some(Value::Array(children)) = map.get("children") {
                out.extend(sem_seq(children));
            }
            continue;
        }
        let Some(sem) = sem_node(map) else { continue };
        if sem.get("type").and_then(|v| v.as_str()) == Some("char")
            && sem.get("value").and_then(|v| v.as_str()).unwrap_or("").is_empty()
        {
            continue;
        }
        if sem.get("type").and_then(|v| v.as_str()) == Some("text")
            && sem.get("text").and_then(|v| v.as_str()).unwrap_or("").is_empty()
        {
            continue;
        }
        out.push(sem);
    }
    coalesce_spaces(coalesce_runs(out))
}

fn sem_node(node: &Map<String, Value>) -> Option<Value> {
    let ntype = node.get("type").and_then(|v| v.as_str())?;
    match ntype {
        "row" => {
            let children = match node.get("children") {
                Some(Value::Array(items)) => sem_seq(items),
                _ => Vec::new(),
            };
            Some(json!({"type": "row", "children": children}))
        }
        "char" => Some(sem_char(node)),
        "text" => Some(sem_text(node)),
        "space" => Some(sem_space(&Value::Object(node.clone()))),
        "template" => {
            let name = node.get("template").and_then(|v| v.as_str()).filter(|s| !s.is_empty()).unwrap_or("frac");
            Some(sem_template(name, node.get("slots"), node.get("props")))
        }
        other if is_unary(other) => {
            let mut raw_props = match node.get("props") {
                Some(Value::Object(map)) => map.clone(),
                _ => Map::new(),
            };
            if let Some(kind) = node.get("kind") {
                if js_truthy(kind) && !raw_props.contains_key("kind") {
                    raw_props.insert("kind".into(), kind.clone());
                }
            }
            Some(sem_template(other, node.get("slots"), Some(&Value::Object(raw_props))))
        }
        "matrix" => Some(sem_matrix(node)),
        "pile" => Some(sem_pile(node)),
        "lines" => Some(sem_lines(node)),
        "chem-structure" | "orbital" | "lewis" => Some(sem_opaque(node)),
        _ => None,
    }
}

/// Return the canonical semantic tree for an equation AST.
pub fn semantic_form(doc: &Value, include_style: bool) -> Value {
    let root = normalize_ast(doc);
    let children = match root.get("children") {
        Some(Value::Array(items)) => sem_seq(items),
        _ => Vec::new(),
    };
    let mut out = Map::new();
    out.insert("type".into(), Value::from("math"));
    out.insert("children".into(), Value::Array(children));
    if include_style {
        let style = root.get("style").and_then(|v| v.as_str()).unwrap_or("display");
        out.insert("style".into(), Value::from(style));
    }
    Value::Object(out)
}

/// SHA-256 of the canonical JSON of the semantic form.
pub fn semantic_hash(doc: &Value, include_style: bool) -> String {
    sha256_hex(canonical_json(&semantic_form(doc, include_style)).as_bytes())
}

/// True when two ASTs carry the same equation content.
pub fn semantically_equal(left: &Value, right: &Value, include_style: bool) -> bool {
    semantic_hash(left, include_style) == semantic_hash(right, include_style)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn math(children: Value) -> Value {
        json!({"type": "math", "children": children})
    }

    fn ch(value: &str, role: &str) -> Value {
        json!({"type": "char", "value": value, "role": role})
    }

    #[test]
    fn reference_hash_and_form() {
        let doc = json!({
            "version": 1, "type": "math", "style": "display",
            "children": [
                {"type": "char", "value": "x", "role": "variable"},
                {"type": "template", "template": "frac",
                 "slots": [[{"type": "char", "value": "1", "role": "number"}],
                           [{"type": "char", "value": "2", "role": "number"}]],
                 "props": {}}
            ]
        });
        assert_eq!(
            canonical_json(&semantic_form(&doc, false)),
            "{\"children\":[{\"role\":\"variable\",\"type\":\"char\",\"value\":\"x\"},{\"props\":{},\"slots\":[[{\"role\":\"number\",\"type\":\"char\",\"value\":\"1\"}],[{\"role\":\"number\",\"type\":\"char\",\"value\":\"2\"}]],\"template\":\"frac\",\"type\":\"template\"}],\"type\":\"math\"}"
        );
        assert_eq!(
            semantic_hash(&doc, false),
            "9938a5cfad8d65a54e4f50af8df86a7f8f27745a5d7e33e9d73aaf158aaf913e"
        );
    }

    #[test]
    fn colour_and_presentation_props_are_stripped() {
        let plain = math(json!([ch("x", "variable")]));
        let presentation_only = math(json!([{"type": "char", "value": "x", "role": "variable", "color": "#f00",
                                            "props": {"color": "red", "fontSize": 12}}]));
        let with_bold = math(json!([{"type": "char", "value": "x", "role": "variable", "props": {"bold": true}}]));
        assert_eq!(semantic_hash(&plain, false), semantic_hash(&presentation_only, false));
        assert_ne!(semantic_hash(&plain, false), semantic_hash(&with_bold, false));
    }

    #[test]
    fn split_runs_and_row_wrappers_coalesce() {
        let joined = math(json!([ch("a", "variable"), ch("b", "variable")]));
        let split = math(json!([ch("a", "variable"), ch("b", "variable")]));
        assert_eq!(semantic_hash(&joined, false), semantic_hash(&split, false));
        let wrapped = math(json!([{"type": "row", "children": [ch("a", "variable")]}, ch("b", "variable")]));
        assert_eq!(semantic_hash(&joined, false), semantic_hash(&wrapped, false));
        let single = math(json!([ch("ab", "variable")]));
        assert_eq!(semantic_hash(&joined, false), semantic_hash(&single, false));
        // Different roles keep separate runs.
        let two_roles = math(json!([ch("a", "variable"), ch("b", "number")]));
        assert_ne!(semantic_hash(&joined, false), semantic_hash(&two_roles, false));
    }

    #[test]
    fn spaces_coalesce_and_minus_normalises() {
        let spaced = math(json!([{"type": "space", "width": "thin"}, {"type": "space", "width": "thin"}, ch("x", "variable")]));
        let form = semantic_form(&spaced, false);
        assert_eq!(form["children"][0]["width"], "custom");
        assert!((form["children"][0]["em"].as_f64().unwrap() - 1.0 / 3.0).abs() < 1e-8);
        let char_space = math(json!([ch(" ", "space"), ch("x", "variable")]));
        let form = semantic_form(&char_space, false);
        assert_eq!(form["children"][0], json!({"type": "space", "width": "custom", "em": 0.25}));
        let minus = math(json!([ch("-", "operator")]));
        assert_eq!(semantic_form(&minus, false)["children"][0]["value"], "\u{2212}");
        let text_minus = math(json!([{"type": "text", "text": "-", "role": "text"}]));
        assert_eq!(semantic_form(&text_minus, false)["children"][0]["text"], "-");
    }

    #[test]
    fn unary_nodes_equal_template_forms_and_defaults_drop() {
        let unary = math(json!([{"type": "accent", "slots": [[ch("x", "variable")]], "kind": "hat"}]));
        let template = math(json!([{"type": "template", "template": "accent",
                                    "slots": [[ch("x", "variable")]], "props": {"kind": "hat"}}]));
        assert_eq!(semantic_hash(&unary, false), semantic_hash(&template, false));
        let frac = math(json!([{"type": "template", "template": "frac", "props": {"variant": "bar"},
                                "slots": [[ch("1", "number")], [ch("2", "number")], []]}]));
        let form = semantic_form(&frac, false);
        assert_eq!(form["children"][0]["props"], json!({}));
        assert_eq!(form["children"][0]["slots"].as_array().unwrap().len(), 2);
        let root = math(json!([{"type": "template", "template": "root", "props": {"index": true},
                                "slots": [[ch("x", "variable")], [ch("2", "number")]]}]));
        assert_eq!(semantic_form(&root, false)["children"][0]["props"], json!({}));
        let fence = math(json!([{"type": "template", "template": "fence", "props": {"left": "(", "right": ")", "middle": "|"},
                                "slots": [[ch("x", "variable")]]}]));
        assert_eq!(semantic_form(&fence, false)["children"][0]["props"], json!({}));
    }

    #[test]
    fn scripts_tensor_and_hints() {
        let scripts = math(json!([{"type": "template", "template": "scripts",
                                   "props": {"hasSub": true, "tensor": true},
                                   "slots": [[ch("x", "variable")], [ch("i", "variable")], [], [ch("j", "variable")], [ch("k", "variable")], [ch("l", "variable")]]}]));
        let form = semantic_form(&scripts, false);
        let node = &form["children"][0];
        assert_eq!(node["props"], json!({"tensor": true}));
        assert_eq!(node["slots"].as_array().unwrap().len(), 5);
        let pre = math(json!([{"type": "template", "template": "scripts", "props": {"pre": true},
                               "slots": [["a"], ["b"], ["c"], ["d"], ["e"]]}]));
        let form = semantic_form(&pre, false);
        assert_eq!(form["children"][0]["props"], json!({"tensor": true}));
    }

    #[test]
    fn matrix_normalisation() {
        let m = math(json!([{"type": "matrix", "align": "l", "colAligns": ["l", "l"], "props": {"colGap": 0.42, "rowGap": 0.24},
                             "rows": [[{"type": "row", "children": [ch("a", "variable")]}]]}]));
        let form = semantic_form(&m, false);
        let node = &form["children"][0];
        assert_eq!(node["props"], json!({"align": "l"}));
        assert_eq!(node["rows"][0]["cells"].as_array().unwrap().len(), 1);
        let m2 = math(json!([{"type": "matrix", "colAligns": ["l", "r"], "rows": [[[ch("a", "variable")]]]}]));
        let form = semantic_form(&m2, false);
        assert_eq!(form["children"][0]["props"]["colAligns"], json!(["l", "r"]));
        let padded = math(json!([{"type": "matrix", "rows": [[[ch("a", "variable")]], [[ch("b", "variable")], [ch("c", "variable")]]]}]));
        let form = semantic_form(&padded, false);
        assert_eq!(form["children"][0]["rows"][0]["cells"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn include_style_flag_and_equality() {
        let display = json!({"type": "math", "style": "display", "children": [ch("x", "variable")]});
        let inline = json!({"type": "math", "style": "inline", "children": [ch("x", "variable")]});
        assert!(semantically_equal(&display, &inline, false));
        assert!(!semantically_equal(&display, &inline, true));
        assert_eq!(semantic_form(&inline, true)["style"], "inline");
    }

    #[test]
    fn unicode_nfc_text() {
        let composed = math(json!([{"type": "text", "text": "é", "role": "text"}]));
        let decomposed = math(json!([{"type": "text", "text": "e\u{301}", "role": "text"}]));
        assert_eq!(semantic_form(&composed, false)["children"][0]["text"], "é");
        assert_eq!(semantic_form(&decomposed, false)["children"][0]["text"], "é");
        assert_eq!(semantic_hash(&composed, false), semantic_hash(&decomposed, false));
    }
}
