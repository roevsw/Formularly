//! Equation AST node constructors and small helpers.
//!
//! The JSON shape is the editor's document format (`app/js/core/ast.js`):
//! a root `{version, type: "math", style, children}` with char, text, space,
//! template, matrix and pile nodes.

use serde_json::{json, Map, Value};

pub const AST_VERSION: i64 = 1;

pub const ROLES: &[&str] = &[
    "variable", "function", "number", "text", "vector", "matrix", "tensor",
    "symbol", "operator", "relation", "open", "close", "punctuation", "space",
    "chem", "chem-state", "mono", "sans", "blackboard", "fraktur", "script",
];

pub fn is_role(role: &str) -> bool {
    ROLES.contains(&role)
}

pub const BIG_OPS: &[char] = &[
    '∑', '∏', '∐', '∫', '∬', '∭', '∮', '∯', '∰', '⋃', '⋂', '⋁', '⋀', '⨁', '⨂', '⨀', '⨄', '⨆',
];

pub fn is_big_op(ch: char) -> bool {
    BIG_OPS.contains(&ch)
}

const BINARY: &str = "+−-±∓×÷·⋅∗*∘∙⊕⊖⊗⊘⊙∪∩∨∧∖⊎⊂⊃⊆⊇";
const RELATION: &str = "=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺";
const OPEN: &str = "([{⟨⌊⌈⟦‖|";
const CLOSE: &str = ")]}⟩⌋⌉⟧";
const PUNCT: &str = ",;:";

fn is_greek_lower(ch: char) -> bool {
    let c = ch as u32;
    (0x03B1..=0x03C9).contains(&c)
        || matches!(c, 0x03D1 | 0x03D5 | 0x03D6 | 0x03F0 | 0x03F1 | 0x03F5)
}

fn is_greek_upper(ch: char) -> bool {
    let c = ch as u32;
    (0x0391..=0x03A9).contains(&c)
}

/// Character role used by the editor, mirroring `classifyRole` in ast.js.
pub fn classify_role(value: &str) -> &'static str {
    let Some(ch) = value.chars().next() else {
        return "symbol";
    };
    if value.chars().count() > 1 {
        // Multi-character values (rare in char nodes) fall through to the
        // first character's class; callers normally pass single characters.
    }
    if ch == ' ' {
        return "space";
    }
    if ch.is_ascii_digit() {
        return "number";
    }
    if is_big_op(ch) || BINARY.contains(ch) {
        return "operator";
    }
    if RELATION.contains(ch) {
        return "relation";
    }
    if OPEN.contains(ch) {
        return "open";
    }
    if CLOSE.contains(ch) {
        return "close";
    }
    if PUNCT.contains(ch) {
        return "punctuation";
    }
    if is_greek_lower(ch) || is_greek_upper(ch) {
        return "variable";
    }
    if ch.is_alphabetic() {
        return "variable";
    }
    "symbol"
}

pub fn char_node(value: &str, role: Option<&str>) -> Value {
    let r = match role {
        Some(r) if is_role(r) => r,
        _ => classify_role(value),
    };
    json!({"type": "char", "value": value, "role": r})
}

pub fn char_node_with(value: &str, role: Option<&str>, style: Option<&str>, color: Option<&str>) -> Value {
    let mut v = char_node(value, role);
    if let Some(obj) = v.as_object_mut() {
        if let Some(s) = style {
            if !s.is_empty() {
                obj.insert("style".to_string(), Value::String(s.to_string()));
            }
        }
        if let Some(c) = color {
            if !c.is_empty() {
                obj.insert("color".to_string(), Value::String(c.to_string()));
            }
        }
    }
    v
}

pub fn text_node(text: &str, role: &str) -> Value {
    let r = if is_role(role) { role } else { "text" };
    json!({"type": "text", "text": text, "role": r})
}

pub fn space_node(width: &str, em: Option<f64>) -> Value {
    let mut v = Map::new();
    v.insert("type".to_string(), Value::String("space".to_string()));
    v.insert("width".to_string(), Value::String(width.to_string()));
    if let Some(e) = em {
        if let Some(n) = serde_json::Number::from_f64(e) {
            v.insert("em".to_string(), Value::Number(n));
        }
    }
    Value::Object(v)
}

pub fn template_node(name: &str, slots: Vec<Vec<Value>>, props: Value) -> Value {
    json!({
        "type": "template",
        "template": name,
        "slots": slots,
        "props": props,
    })
}

pub fn matrix_node(rows: Vec<Vec<Vec<Value>>>, props: Value) -> Value {
    let rows: Vec<Value> = rows
        .into_iter()
        .map(|cells| {
            let cells: Vec<Value> = cells.into_iter().map(Value::Array).collect();
            json!({"cells": cells})
        })
        .collect();
    json!({"type": "matrix", "rows": rows, "props": props})
}

pub fn pile_node(rows: Vec<Vec<Value>>, props: Value) -> Value {
    let rows: Vec<Value> = rows.into_iter().map(Value::Array).collect();
    json!({"type": "pile", "rows": rows, "props": props})
}

pub fn arrow_node(kind: &str, above: Vec<Value>, below: Vec<Value>) -> Value {
    template_node(
        "arrow",
        vec![above, below],
        json!({"kind": kind}),
    )
}

pub fn box_node(body: Vec<Value>, props: Value) -> Value {
    json!({"type": "box", "slots": [body], "props": props})
}

/// Flat text used for operator names and arrow labels.
pub fn to_plain_text(value: &Value) -> String {
    match value {
        Value::Array(items) => items.iter().map(to_plain_text).collect(),
        Value::Object(map) => {
            let ty = map.get("type").and_then(|v| v.as_str()).unwrap_or("");
            match ty {
                "math" | "row" => map
                    .get("children")
                    .map(to_plain_text)
                    .unwrap_or_default(),
                "char" => map.get("value").and_then(|v| v.as_str()).unwrap_or("").to_string(),
                "text" => map.get("text").and_then(|v| v.as_str()).unwrap_or("").to_string(),
                "space" => " ".to_string(),
                "matrix" => {
                    let rows = map.get("rows").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                    let parts: Vec<String> = rows
                        .iter()
                        .map(|r| {
                            let cells = r.get("cells").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                            cells.iter().map(to_plain_text).collect::<Vec<_>>().join(", ")
                        })
                        .collect();
                    parts.join("; ")
                }
                "pile" => {
                    let rows = map.get("rows").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                    rows.iter().map(to_plain_text).collect::<Vec<_>>().join("\n")
                }
                "lines" => {
                    let lines = map.get("lines").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                    lines.iter().map(to_plain_text).collect::<Vec<_>>().join("\n")
                }
                "template" => {
                    let t = map.get("template").and_then(|v| v.as_str()).unwrap_or("");
                    let slots = map.get("slots").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                    match t {
                        "frac" => format!("({})/({})", to_plain_text(&slots.first().cloned().unwrap_or(json!([]))), to_plain_text(&slots.get(1).cloned().unwrap_or(json!([])))),
                        "root" => format!("√({})", to_plain_text(&slots.first().cloned().unwrap_or(json!([])))),
                        "scripts" => {
                            let base = slots.first().map(to_plain_text).unwrap_or_default();
                            let sub = slots.get(1).map(to_plain_text).unwrap_or_default();
                            let sup = slots.get(2).map(to_plain_text).unwrap_or_default();
                            format!("{}{}{}", base, if sub.is_empty() { String::new() } else { format!("_{}", sub) }, if sup.is_empty() { String::new() } else { format!("^{}", sup) })
                        }
                        "nary" => format!("{}({})", map.get("props").and_then(|p| p.get("op")).and_then(|v| v.as_str()).unwrap_or("∑"), slots.first().map(to_plain_text).unwrap_or_default()),
                        "fence" => format!(
                            "{}{}{}",
                            map.get("props").and_then(|p| p.get("left")).and_then(|v| v.as_str()).unwrap_or(""),
                            slots.first().map(to_plain_text).unwrap_or_default(),
                            map.get("props").and_then(|p| p.get("right")).and_then(|v| v.as_str()).unwrap_or("")
                        ),
                        _ => slots.iter().map(to_plain_text).collect::<Vec<_>>().join(""),
                    }
                }
                "accent" | "overunder" | "fence" | "arrow" | "box" | "strike" => map
                    .get("slots")
                    .map(to_plain_text)
                    .unwrap_or_default(),
                "chem-structure" => map.get("props").and_then(|p| p.get("smiles")).and_then(|v| v.as_str()).unwrap_or("").to_string(),
                "orbital" => map.get("props").and_then(|p| p.get("config")).and_then(|v| v.as_str()).unwrap_or("").to_string(),
                "lewis" => map.get("props").and_then(|p| p.get("element")).and_then(|v| v.as_str()).unwrap_or("O").to_string(),
                _ => String::new(),
            }
        }
        _ => String::new(),
    }
}

/// Root document for an AST children list.
pub fn math_doc(children: Vec<Value>, display: bool) -> Value {
    json!({
        "version": AST_VERSION,
        "type": "math",
        "style": if display { "display" } else { "inline" },
        "children": children,
    })
}
