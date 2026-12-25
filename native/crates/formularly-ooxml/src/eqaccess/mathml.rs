//! Presentation MathML serialisation for the Formularly AST.
//!
//! `to_mathml` writes MathML Core (the browser-facing subset defined by the
//! W3C MathML Core Candidate Recommendation) by default, encoding text
//! variants with Unicode Mathematical Alphanumeric Symbols instead of the
//! legacy `mathvariant` attribute.  `mode="full"` keeps the MathML 3
//! attributes for tools that still expect them.  Both modes can include a
//! lossless `<annotation encoding="application/x-equation-editor+json">`
//! carrying the canonical AST.

use std::collections::HashMap;
use std::sync::OnceLock;

use serde_json::{json, Map, Value};

use crate::astmerge::canonical::{classify_role, is_role, js_truthy, normalize_ast, normalize_node};
use crate::guard::canonical::py_float_repr;

pub const MATHML_NS: &str = "http://www.w3.org/1998/Math/MathML";
pub const ANNOTATION_ENCODING: &str = "application/x-equation-editor+json";
pub const ALT_ANNOTATION_ENCODING: &str = "application/x-formularly-ast+json";

const GREEK_UPPER: &str = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ";
const BIG_OPS: &str = "∑∏∐∫∬∭∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆";

// ---------------------------------------------------------------------------
// Unicode Mathematical Alphanumeric Symbols
// ---------------------------------------------------------------------------

fn alnum_forward() -> &'static HashMap<(String, char), char> {
    static TABLE: OnceLock<HashMap<(String, char), char>> = OnceLock::new();
    TABLE.get_or_init(|| {
        let bases: [(&str, u32, u32, Option<u32>); 13] = [
            ("bold", 0x1D400, 0x1D41A, Some(0x1D7CE)),
            ("italic", 0x1D434, 0x1D44E, None),
            ("bold-italic", 0x1D468, 0x1D482, Some(0x1D7CE)),
            ("script", 0x1D49C, 0x1D4B6, None),
            ("bold-script", 0x1D4D0, 0x1D4EA, None),
            ("fraktur", 0x1D504, 0x1D51E, None),
            ("double-struck", 0x1D538, 0x1D552, Some(0x1D7D8)),
            ("bold-fraktur", 0x1D56C, 0x1D586, None),
            ("sans-serif", 0x1D5A0, 0x1D5BA, Some(0x1D7E2)),
            ("sans-serif-bold", 0x1D5D4, 0x1D5EE, Some(0x1D7EC)),
            ("sans-serif-italic", 0x1D608, 0x1D622, None),
            ("sans-serif-bold-italic", 0x1D63C, 0x1D656, None),
            ("monospace", 0x1D670, 0x1D68A, Some(0x1D7F6)),
        ];
        let exceptions: [(&str, char, char); 24] = [
            ("italic", 'h', '\u{210e}'),
            ("script", 'B', '\u{212c}'), ("script", 'E', '\u{2130}'), ("script", 'F', '\u{2131}'),
            ("script", 'H', '\u{210b}'), ("script", 'I', '\u{2110}'), ("script", 'L', '\u{2112}'),
            ("script", 'M', '\u{2133}'), ("script", 'R', '\u{211b}'),
            ("script", 'e', '\u{212f}'), ("script", 'g', '\u{210a}'), ("script", 'o', '\u{2134}'),
            ("fraktur", 'C', '\u{212d}'), ("fraktur", 'H', '\u{210c}'), ("fraktur", 'I', '\u{2111}'),
            ("fraktur", 'R', '\u{211c}'), ("fraktur", 'Z', '\u{2128}'),
            ("double-struck", 'C', '\u{2102}'), ("double-struck", 'H', '\u{210d}'),
            ("double-struck", 'N', '\u{2115}'), ("double-struck", 'P', '\u{2119}'),
            ("double-struck", 'Q', '\u{211a}'), ("double-struck", 'R', '\u{211d}'),
            ("double-struck", 'Z', '\u{2124}'),
        ];
        let mut forward: HashMap<(String, char), char> = HashMap::new();
        for (variant, upper, lower, digit) in bases {
            for i in 0..26u32 {
                for (base, code) in [
                    (char::from_u32('A' as u32 + i).unwrap(), upper),
                    (char::from_u32('a' as u32 + i).unwrap(), lower),
                ] {
                    let mapped = exceptions
                        .iter()
                        .find(|(v, b, _)| *v == variant && *b == base)
                        .map(|(_, _, m)| *m)
                        .unwrap_or_else(|| char::from_u32(code + i).unwrap());
                    forward.insert((variant.to_string(), base), mapped);
                }
            }
            if let Some(digit) = digit {
                for i in 0..10u32 {
                    let ch = char::from_u32('0' as u32 + i).unwrap();
                    forward.insert((variant.to_string(), ch), char::from_u32(digit + i).unwrap());
                }
            }
        }
        let greek: [(&str, u32, u32); 5] = [
            ("bold", 0x1D6A8, 0x1D6C2),
            ("italic", 0x1D6E2, 0x1D6FC),
            ("bold-italic", 0x1D71C, 0x1D736),
            ("sans-serif-bold", 0x1D756, 0x1D770),
            ("sans-serif-bold-italic", 0x1D790, 0x1D7AA),
        ];
        for (variant, upper, lower) in greek {
            for i in 0..25u32 {
                for (base, code) in [
                    (char::from_u32(0x0391 + i).unwrap(), upper),
                    (char::from_u32(0x03B1 + i).unwrap(), lower),
                ] {
                    forward.insert((variant.to_string(), base), char::from_u32(code + i).unwrap());
                }
            }
        }
        forward
    })
}

/// Map one character to its mathematical-alphanumeric code point.
pub fn map_math_alnum(ch: char, variant: &str) -> char {
    alnum_forward()
        .get(&(variant.to_string(), ch))
        .copied()
        .unwrap_or(ch)
}

fn map_text_variant(value: &str, variant: Option<&str>) -> String {
    match variant {
        None | Some("normal") | Some("italic") | Some("") => value.to_string(),
        Some(variant) => value.chars().map(|ch| map_math_alnum(ch, variant)).collect(),
    }
}

// ---------------------------------------------------------------------------
// Serialisation helpers
// ---------------------------------------------------------------------------

fn esc_text(value: &str) -> String {
    value.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

fn esc_attr(value: &str) -> String {
    esc_text(value)
        .replace('"', "&quot;")
        .replace('\r', "&#13;")
        .replace('\n', "&#10;")
        .replace('\t', "&#9;")
}

fn fmt_em(value: f64) -> String {
    let mut text = format!("{:.4}", value);
    while text.ends_with('0') {
        text.pop();
    }
    if text.ends_with('.') {
        text.pop();
    }
    if text.is_empty() || text == "-0" {
        text = "0".to_string();
    }
    format!("{}em", text)
}

fn color_attr(node: &Value) -> String {
    match node.get("color").and_then(|v| v.as_str()) {
        Some(color) if !color.is_empty() => format!(" mathcolor=\"{}\"", esc_attr(color)),
        _ => String::new(),
    }
}

fn get_str<'a>(node: &'a Value, key: &str) -> &'a str {
    node.get(key).and_then(|v| v.as_str()).unwrap_or("")
}

fn get_truthy_str<'a>(node: &'a Value, key: &str) -> Option<&'a str> {
    node.get(key).and_then(|v| v.as_str()).filter(|s| !s.is_empty())
}

fn props(node: &Value) -> Option<&Map<String, Value>> {
    node.get("props").and_then(|v| v.as_object())
}

fn prop_str<'a>(node: &'a Value, key: &str) -> Option<&'a str> {
    props(node).and_then(|p| p.get(key)).and_then(|v| v.as_str())
}

fn prop_truthy(node: &Value, key: &str) -> bool {
    props(node).and_then(|p| p.get(key)).map(js_truthy).unwrap_or(false)
}

fn variant_for_char(node: &Value) -> &'static str {
    let style = node.get("style").and_then(|v| v.as_str());
    if style == Some("bold") {
        return "bold";
    }
    if style == Some("italic") {
        return "italic";
    }
    let role = node.get("role").and_then(|v| v.as_str()).unwrap_or("");
    match role {
        "vector" | "matrix" => "bold",
        "tensor" => "bold-italic",
        "blackboard" => "double-struck",
        "fraktur" => "fraktur",
        "script" => "script",
        "mono" => "monospace",
        "sans" => "sans-serif",
        "function" | "number" | "text" | "chem" | "chem-state" => "normal",
        "variable" => {
            let value = get_str(node, "value");
            if let Some(first) = value.chars().next() {
                if GREEK_UPPER.contains(first) {
                    return "normal";
                }
            }
            if value.chars().any(|c| c.is_alphabetic()) {
                return "italic";
            }
            "normal"
        }
        _ => "normal",
    }
}

fn variant_css(variant: &str) -> &'static str {
    match variant {
        "bold" | "sans-serif-bold" | "sans-serif-bold-italic" => "font-weight:bold",
        "italic" | "sans-serif-italic" => "font-style:italic",
        "bold-italic" => "font-weight:bold;font-style:italic",
        "monospace" => "font-family:monospace",
        "sans-serif" => "font-family:sans-serif",
        _ => "",
    }
}

fn serialize_char(node: &Value, mode: &str) -> String {
    let value = get_str(node, "value").to_string();
    let role = match node.get("role").and_then(|v| v.as_str()) {
        Some(role) if !role.is_empty() => role.to_string(),
        _ => classify_role(&value).to_string(),
    };
    let tag = if value.chars().any(|c| c.is_ascii_digit()) {
        "mn"
    } else if matches!(role.as_str(), "operator" | "relation" | "open" | "close" | "punctuation")
        || !value.chars().any(|c| c.is_alphabetic())
    {
        "mo"
    } else {
        "mi"
    };
    let variant = variant_for_char(node);
    let mut attrs = String::new();
    let mut text = value.clone();
    if mode == "core" {
        if tag == "mi" {
            if value.chars().count() == 1 {
                if variant == "italic" {
                    // automatic math italic
                } else if variant == "normal" {
                    if value.chars().all(|c| c.is_alphabetic()) && value.chars().count() == 1 {
                        attrs.push_str(" mathvariant=\"normal\"");
                    } else if value.chars().any(|c| c.is_alphabetic()) {
                        attrs.push_str(" mathvariant=\"normal\"");
                    }
                } else {
                    let mapped: String = value.chars().map(|c| map_math_alnum(c, variant)).collect();
                    if mapped != value {
                        text = mapped;
                    } else {
                        let css = variant_css(variant);
                        if !css.is_empty() {
                            attrs.push_str(&format!(" style=\"{}\"", esc_attr(css)));
                        }
                    }
                }
            } else if variant != "normal" && variant != "italic" {
                text = map_text_variant(&value, Some(variant));
            }
        } else if tag == "mn" {
            if variant != "normal" && variant != "italic" {
                text = map_text_variant(&value, Some(variant));
            }
        } else if tag == "mo" {
            if role == "variable" && variant != "normal" {
                let mapped: String = value.chars().map(|c| map_math_alnum(c, variant)).collect();
                if mapped != value {
                    text = mapped;
                }
            }
            if role == "operator" {
                attrs.push_str(" form=\"infix\"");
            }
            if role == "open" || role == "close" {
                attrs.push_str(" stretchy=\"true\" fence=\"true\"");
            }
        }
    } else {
        if tag == "mi" && variant != "italic" {
            attrs.push_str(&format!(" mathvariant=\"{}\"", variant));
        } else if tag == "mo" && role == "variable" {
            attrs.push_str(&format!(" mathvariant=\"{}\"", variant));
        }
        if role == "operator" {
            attrs.push_str(" form=\"infix\"");
        }
        if (role == "open" || role == "close")
            && value.chars().count() == 1
            && "()[]{}|\u{2016}\u{27e8}\u{27e9}\u{230a}\u{230b}\u{2308}\u{2309}\u{27e6}\u{27e7}".contains(&value)
        {
            attrs.push_str(" stretchy=\"true\"");
        }
        if role == "open" || role == "close" {
            attrs.push_str(" fence=\"true\"");
        }
    }
    format!("<{}{}{}>{}</{}>", tag, attrs, color_attr(node), esc_text(&text), tag)
}

fn serialize_text(node: &Value, mode: &str) -> String {
    let role = node.get("role").and_then(|v| v.as_str()).filter(|r| !r.is_empty()).unwrap_or("text");
    let mut text = get_str(node, "text").to_string();
    let variant = match role {
        "mono" => Some("monospace"),
        "sans" => Some("sans-serif"),
        "vector" | "matrix" => Some("bold"),
        "tensor" => Some("bold-italic"),
        "blackboard" => Some("double-struck"),
        "fraktur" => Some("fraktur"),
        "script" => Some("script"),
        _ => None,
    };
    let mut attrs = String::new();
    if let Some(variant) = variant {
        if mode == "core" {
            text = map_text_variant(&text, Some(variant));
        } else {
            attrs.push_str(&format!(" mathvariant=\"{}\"", variant));
        }
    }
    if matches!(role, "function" | "chem" | "chem-state" | "variable") {
        attrs.push_str(&format!(" data-formularly-role=\"{}\"", role));
    }
    format!("<mtext{}{}>{}</mtext>", attrs, color_attr(node), esc_text(&text))
}

fn serialize_space(node: &Value) -> String {
    let em = match node.get("em").and_then(|v| v.as_f64()) {
        Some(em) => em,
        None => match prop_or_field_width(node) {
            "thin" => 0.1667,
            "medium" => 0.2222,
            "thick" => 0.2778,
            "quad" => 1.0,
            "negthin" => -0.1667,
            _ => 0.1667,
        },
    };
    format!("<mspace width=\"{}\"/>", fmt_em(em))
}

fn prop_or_field_width(node: &Value) -> &str {
    let width = get_truthy_str(node, "width");
    width.unwrap_or("thin")
}

fn seq(nodes: &[Value], mode: &str) -> String {
    let items: Vec<&Value> = nodes.iter().filter(|n| js_truthy(n)).collect();
    if items.is_empty() {
        return "<mrow></mrow>".to_string();
    }
    if items.len() == 1 {
        return serialize_node(items[0], mode);
    }
    let body: String = items.iter().map(|n| serialize_node(n, mode)).collect();
    format!("<mrow>{}</mrow>", body)
}

fn row_or_empty(nodes: &[Value], mode: &str) -> String {
    seq(nodes, mode)
}

fn slot_list<'a>(node: &'a Value, index: usize) -> &'a [Value] {
    node.get("slots")
        .and_then(|v| v.as_array())
        .and_then(|slots| slots.get(index))
        .and_then(|slot| slot.as_array())
        .map(|v| v.as_slice())
        .unwrap_or(&[])
}

fn slot_count(node: &Value) -> usize {
    node.get("slots").and_then(|v| v.as_array()).map(|s| s.len()).unwrap_or(0)
}

/// Split a row on alignment-marker characters (used by cases and piles).
pub fn split_align(row: &[Value]) -> Vec<Vec<Value>> {
    let mut cells: Vec<Vec<Value>> = vec![Vec::new()];
    for node in row {
        let is_mark = node.get("type").and_then(|v| v.as_str()) == Some("char")
            && node
                .get("props")
                .and_then(|p| p.get("alignMark"))
                .map(js_truthy)
                .unwrap_or(false);
        if is_mark {
            cells.push(Vec::new());
        } else {
            cells.last_mut().unwrap().push(node.clone());
        }
    }
    cells
}

fn mtd(cell: &[Value], mode: &str, align: Option<&str>) -> String {
    let inner = row_or_empty(cell, mode);
    if mode == "core" {
        if let Some(align) = align {
            if align != "center" {
                return format!("<mtd style=\"text-align:{}\">{}</mtd>", align, inner);
            }
        }
    }
    format!("<mtd>{}</mtd>", inner)
}

fn align_name(code: &str) -> &'static str {
    match code {
        "l" => "left",
        "r" => "right",
        _ => "center",
    }
}

fn serialize_matrix(node: &Value, mode: &str) -> String {
    let rows = node.get("rows").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut col_count = 1usize;
    for row in &rows {
        let count = row.get("cells").and_then(|v| v.as_array()).map(|c| c.len()).unwrap_or(0);
        col_count = col_count.max(count);
    }
    let mut align_names: Vec<&'static str> = Vec::new();
    if let Some(Value::Array(list)) = props(node).and_then(|p| p.get("colAligns")) {
        for item in list {
            align_names.push(align_name(item.as_str().unwrap_or("c")));
        }
    } else {
        let align = prop_str(node, "align").unwrap_or("c");
        align_names = vec![align_name(align); col_count];
    }
    while align_names.len() < col_count {
        align_names.push("center");
    }
    let mut attrs = color_attr(node);
    if mode == "full" {
        attrs.push_str(&format!(" columnalign=\"{}\"", align_names[..col_count].join(" ")));
        let collect_lines = |key: &str| -> Vec<(i64, String)> {
            let mut lines: Vec<(i64, String)> = Vec::new();
            if let Some(Value::Array(list)) = props(node).and_then(|p| p.get(key)) {
                for item in list {
                    if let Value::Object(entry) = item {
                        let after = entry.get("after").and_then(|v| v.as_i64()).unwrap_or(-1);
                        let style = entry.get("style").and_then(|v| v.as_str()).unwrap_or("solid").to_string();
                        lines.push((after, style));
                    }
                }
            }
            lines
        };
        let col_lines = collect_lines("colLines");
        if !col_lines.is_empty() {
            let tokens: Vec<&str> = (0..col_count.saturating_sub(1))
                .map(|i| {
                    let index = i as i64;
                    match col_lines.iter().find(|(after, _)| *after == index) {
                        Some((_, style)) if style == "dashed" => "dashed",
                        Some(_) => "solid",
                        None => "none",
                    }
                })
                .collect();
            attrs.push_str(&format!(" columnlines=\"{}\"", tokens.join(" ")));
        }
        let row_lines = collect_lines("rowLines");
        if !row_lines.is_empty() {
            let tokens: Vec<&str> = (0..rows.len().saturating_sub(1))
                .map(|i| {
                    let index = i as i64;
                    match row_lines.iter().find(|(after, _)| *after == index) {
                        Some((_, style)) if style == "dashed" => "dashed",
                        Some(_) => "solid",
                        None => "none",
                    }
                })
                .collect();
            attrs.push_str(&format!(" rowlines=\"{}\"", tokens.join(" ")));
        }
        attrs.push_str(" rowspacing=\"0.4em\" columnspacing=\"0.9em\"");
    }
    let mut body = String::new();
    for row in &rows {
        let cells: Vec<Value> = row.get("cells").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        let mut cells_html = String::new();
        for c in 0..col_count {
            let cell = cells.get(c).and_then(|v| v.as_array()).map(|v| v.as_slice()).unwrap_or(&[]);
            let align = align_names.get(c).copied().unwrap_or("center");
            cells_html.push_str(&mtd(cell, mode, Some(align)));
        }
        body.push_str(&format!("<mtr>{}</mtr>", cells_html));
    }
    let table = format!("<mtable{}>{}</mtable>", attrs, body);
    let fence = prop_str(node, "fence").unwrap_or("");
    if fence.is_empty() {
        return table;
    }
    let (left, right) = match fence {
        "paren" => ("(", ")"),
        "bracket" => ("[", "]"),
        "brace" => ("{", "}"),
        "braceLeft" => ("{", ""),
        "braceRight" => ("", "}"),
        "bar" => ("|", "|"),
        "norm" => ("\u{2016}", "\u{2016}"),
        _ => ("(", ")"),
    };
    let open_mo = if left.is_empty() {
        String::new()
    } else {
        format!("<mo stretchy=\"true\" fence=\"true\" form=\"prefix\">{}</mo>", esc_text(left))
    };
    let close_mo = if right.is_empty() {
        String::new()
    } else {
        format!("<mo stretchy=\"true\" fence=\"true\" form=\"postfix\">{}</mo>", esc_text(right))
    };
    format!("<mrow>{}{}{}</mrow>", open_mo, table, close_mo)
}

fn serialize_pile(node: &Value, mode: &str) -> String {
    let align = prop_str(node, "align")
        .or_else(|| get_truthy_str(node, "align"))
        .unwrap_or("c");
    let col_align: Vec<&'static str> = match align {
        "l" => vec!["left"],
        "r" => vec!["right"],
        "al" => vec!["right", "left"],
        _ => vec!["center"],
    };
    let rows = node.get("rows").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut attrs = color_attr(node);
    if mode == "full" {
        attrs.push_str(&format!(
            " columnalign=\"{}\" rowspacing=\"0.35em\" columnspacing=\"0.8em\"",
            col_align.join(" ")
        ));
    }
    let mut out_rows = String::new();
    for row in &rows {
        let row_nodes = row.as_array().cloned().unwrap_or_default();
        let cells = split_align(&row_nodes);
        let mut cells_html = String::new();
        for (c, cell) in cells.iter().enumerate() {
            let align = col_align.get(c).copied().unwrap_or_else(|| col_align.last().copied().unwrap_or("center"));
            cells_html.push_str(&mtd(cell, mode, Some(align)));
        }
        out_rows.push_str(&format!("<mtr>{}</mtr>", cells_html));
    }
    format!("<mtable{}>{}</mtable>", attrs, out_rows)
}

fn split_line_anchor(line: &[Value], align: &str) -> Option<usize> {
    let relation_values = "=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕";
    for (i, node) in line.iter().enumerate() {
        if node.get("type").and_then(|v| v.as_str()) != Some("char") {
            continue;
        }
        if node.get("props").and_then(|p| p.get("alignMark")).and_then(|v| v.as_bool()).unwrap_or(false) {
            continue;
        }
        let value = node.get("value").and_then(|v| v.as_str()).unwrap_or("");
        if align == "at=" {
            let role = node.get("role").and_then(|v| v.as_str()).unwrap_or("");
            if role == "relation" || relation_values.contains(value) {
                return Some(i);
            }
        } else if align == "at." && value == "." && node.get("role").and_then(|v| v.as_str()) != Some("text") {
            return Some(i);
        }
    }
    None
}

fn serialize_lines(node: &Value, mode: &str) -> String {
    let align = prop_str(node, "align")
        .or_else(|| get_truthy_str(node, "align"))
        .unwrap_or("left");
    let lines = node
        .get("lines")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    let split = align == "at=" || align == "at.";
    let mut out_rows = String::new();
    for line in &lines {
        let line_nodes: Vec<Value> = line.as_array().cloned().unwrap_or_default();
        let groups: Vec<(&[Value], &'static str)> = if split {
            match split_line_anchor(&line_nodes, align) {
                Some(at) => vec![(&line_nodes[..at], "right"), (&line_nodes[at..], "left")],
                None => vec![(&line_nodes[..], if align == "left" { "left" } else if align == "right" { "right" } else { "center" })],
            }
        } else {
            let side = if align == "left" { "left" } else if align == "right" { "right" } else { "center" };
            vec![(&line_nodes[..], side)]
        };
        let mut cells = String::new();
        for (group, side) in groups {
            cells.push_str(&mtd(group, mode, Some(side)));
        }
        out_rows.push_str(&format!("<mtr>{}</mtr>", cells));
    }
    let mut attrs = color_attr(node);
    if mode == "full" {
        let col_align = if split { "right left" } else if align == "left" { "left" } else if align == "right" { "right" } else { "center" };
        attrs.push_str(&format!(
            " columnalign=\"{}\" rowspacing=\"0.35em\" columnspacing=\"0.8em\"",
            col_align
        ));
    }
    format!("<mtable{}>{}</mtable>", attrs, out_rows)
}

fn serialize_template(node: &Value, mode: &str) -> String {
    let node_type = get_str(node, "type");
    let name_raw = if node_type == "template" { get_str(node, "template") } else { node_type };
    let name = if name_raw.is_empty() { "frac" } else { name_raw };
    let kind = get_truthy_str(node, "kind").or_else(|| prop_str(node, "kind"));
    let color = color_attr(node);
    let slot = |i: usize| -> String { row_or_empty(slot_list(node, i), mode) };
    let n_slots = slot_count(node);
    match name {
        "frac" => {
            let variant = prop_str(node, "variant").filter(|v| !v.is_empty()).unwrap_or("bar");
            let inner = if variant == "slash" {
                format!("<mfrac linethickness=\"0\"{}>{}{}</mfrac>", color, slot(0), slot(1))
            } else if variant == "beveled" || variant == "bevelled" {
                if mode == "full" {
                    format!("<mfrac bevelled=\"true\"{}>{}{}</mfrac>", color, slot(0), slot(1))
                } else {
                    format!(
                        "<mfrac data-formularly-variant=\"beveled\"{}>{}{}</mfrac>",
                        color,
                        slot(0),
                        slot(1)
                    )
                }
            } else {
                format!("<mfrac{}>{}{}</mfrac>", color, slot(0), slot(1))
            };
            if variant == "piece" && variant != "beveled" && variant != "bevelled" && variant != "slash" {
                format!("<mstyle displaystyle=\"false\"{}>{}</mstyle>", color, inner)
            } else if variant == "piece" {
                format!("<mstyle displaystyle=\"false\"{}>{}</mstyle>", color, inner)
            } else {
                inner
            }
        }
        "mixed" => format!("<mrow{}>{}<mfrac>{}{}</mfrac></mrow>", color, slot(0), slot(1), slot(2)),
        "binom" => format!(
            "<mrow{}><mo stretchy=\"true\" fence=\"true\">(</mo><mfrac linethickness=\"0\">{}{}</mfrac><mo stretchy=\"true\" fence=\"true\">)</mo></mrow>",
            color,
            slot(0),
            slot(1)
        ),
        "root" => {
            if prop_truthy(node, "index") || n_slots > 1 {
                format!("<mroot{}>{}{}</mroot>", color, slot(0), slot(1))
            } else {
                format!("<msqrt{}>{}</msqrt>", color, slot(0))
            }
        }
        "longdiv" => {
            if mode == "full" {
                format!(
                    "<menclose notation=\"longdiv\" data-formularly=\"longdiv\"{}>{}<mspace width=\"0.3em\"/>{}</menclose>",
                    color,
                    slot(0),
                    slot(1)
                )
            } else {
                format!(
                    "<mrow data-formularly=\"longdiv\"{}>{}<mo>)</mo><mover accent=\"true\">{}<mo stretchy=\"true\">\u{00af}</mo></mover></mrow>",
                    color,
                    slot(1),
                    slot(0)
                )
            }
        }
        "scripts" => {
            let base = slot(0);
            let pre = prop_truthy(node, "pre");
            let tensor = prop_truthy(node, "tensor") || (pre && n_slots >= 5);
            let empty = "<mrow></mrow>".to_string();
            if tensor {
                let pre_sub = if n_slots > 1 { slot(1) } else { empty.clone() };
                let pre_sup = if n_slots > 2 { slot(2) } else { empty.clone() };
                let post_sub = if n_slots > 3 { slot(3) } else { empty.clone() };
                let post_sup = if n_slots > 4 { slot(4) } else { empty };
                format!(
                    "<mmultiscripts{}>{}{}{}<mprescripts/>{}{}</mmultiscripts>",
                    color, base, post_sub, post_sup, pre_sub, pre_sup
                )
            } else if pre {
                let pre_sub = if n_slots > 1 { slot(1) } else { empty.clone() };
                let pre_sup = if n_slots > 2 { slot(2) } else { empty };
                format!("<mmultiscripts{}>{}<mprescripts/>{}{}</mmultiscripts>", color, base, pre_sub, pre_sup)
            } else {
                let has_sub = n_slots > 1 && !slot_list(node, 1).is_empty();
                let has_sup = n_slots > 2 && !slot_list(node, 2).is_empty();
                if has_sub && has_sup {
                    format!("<msubsup{}>{}{}{}</msubsup>", color, base, slot(1), slot(2))
                } else if has_sub {
                    format!("<msub{}>{}{}</msub>", color, base, slot(1))
                } else if has_sup {
                    format!("<msup{}>{}{}</msup>", color, base, slot(2))
                } else {
                    base
                }
            }
        }
        "nary" => {
            let op = prop_str(node, "op").filter(|s| !s.is_empty()).unwrap_or("\u{2211}");
            let is_big = op.chars().any(|c| BIG_OPS.contains(c)) || op.chars().any(|c| "∑∏∫∮".contains(c));
            let op_html = if is_big {
                format!("<mo largeop=\"true\" movablelimits=\"true\" stretchy=\"false\">{}</mo>", esc_text(op))
            } else if mode == "full" {
                format!("<mi mathvariant=\"normal\">{}</mi>", esc_text(op))
            } else {
                format!("<mo movablelimits=\"true\" form=\"prefix\">{}</mo>", esc_text(op))
            };
            let has_sub = n_slots > 1 && !slot_list(node, 1).is_empty();
            let has_sup = n_slots > 2 && !slot_list(node, 2).is_empty();
            let limits = prop_str(node, "limits");
            let abovebelow = limits == Some("abovebelow")
                || (limits == Some("auto") && !prop_truthy(node, "integral"));
            let head = if abovebelow {
                if has_sub && has_sup {
                    format!("<munderover>{}{}{}</munderover>", op_html, slot(1), slot(2))
                } else if has_sub {
                    format!("<munder>{}{}</munder>", op_html, slot(1))
                } else if has_sup {
                    format!("<mover>{}{}</mover>", op_html, slot(2))
                } else {
                    op_html
                }
            } else if has_sub && has_sup {
                format!("<msubsup>{}{}{}</msubsup>", op_html, slot(1), slot(2))
            } else if has_sub {
                format!("<msub>{}{}</msub>", op_html, slot(1))
            } else if has_sup {
                format!("<msup>{}{}</msup>", op_html, slot(2))
            } else {
                op_html
            };
            let body = slot_list(node, 0);
            let body_html = if body.is_empty() {
                String::new()
            } else {
                format!("<mrow>{}</mrow>", row_or_empty(body, mode))
            };
            format!(
                "<mrow data-formularly=\"nary\" data-op=\"{}\"{}>{}{}</mrow>",
                esc_attr(op),
                color,
                head,
                body_html
            )
        }
        "fence" => {
            let left = prop_str(node, "left").unwrap_or("(");
            let right = prop_str(node, "right").unwrap_or(")");
            let middle = prop_str(node, "middle").unwrap_or("|");
            let segment = if n_slots > 1 {
                let sep = format!("<mo stretchy=\"true\" fence=\"true\">{}</mo>", esc_text(middle));
                (0..n_slots).map(|i| row_or_empty(slot_list(node, i), mode)).collect::<Vec<_>>().join(&sep)
            } else {
                slot(0)
            };
            let open_mo = if left.is_empty() {
                String::new()
            } else {
                format!("<mo stretchy=\"true\" fence=\"true\" form=\"prefix\">{}</mo>", esc_text(left))
            };
            let close_mo = if right.is_empty() {
                String::new()
            } else {
                format!("<mo stretchy=\"true\" fence=\"true\" form=\"postfix\">{}</mo>", esc_text(right))
            };
            format!("<mrow{}>{}{}{}</mrow>", color, open_mo, segment, close_mo)
        }
        "cases" => {
            let mut rows_html = String::new();
            if let Some(Value::Array(slots)) = node.get("slots") {
                for row in slots {
                    let row_nodes = row.as_array().cloned().unwrap_or_default();
                    let cells = split_align(&row_nodes);
                    let cells_html: String = cells.iter().map(|cell| mtd(cell, mode, Some("left"))).collect();
                    rows_html.push_str(&format!("<mtr>{}</mtr>", cells_html));
                }
            }
            let mut attrs = color.clone();
            if mode == "full" {
                attrs.push_str(" columnalign=\"left left\" columnspacing=\"1em\" rowspacing=\"0.3em\"");
            }
            format!(
                "<mrow data-formularly=\"cases\"{}><mo stretchy=\"true\" fence=\"true\">{{</mo><mtable{}>{}</mtable></mrow>",
                attrs, attrs, rows_html
            )
        }
        "accent" => {
            let base = slot(0);
            match kind {
                Some("not") => {
                    if mode == "core" {
                        format!(
                            "<mstyle data-formularly=\"accent\" data-kind=\"not\" style=\"text-decoration:line-through\"{}>{}</mstyle>",
                            color, base
                        )
                    } else {
                        format!(
                            "<menclose notation=\"updiagonalstrike\" data-formularly=\"accent\" data-kind=\"not\"{}>{}</menclose>",
                            color, base
                        )
                    }
                }
                Some(k @ ("underdot" | "undertilde" | "underarrow" | "underleftarrow")) => {
                    let glyph = match k {
                        "underarrow" => "\u{2192}",
                        "underleftarrow" => "\u{2190}",
                        "undertilde" => "\u{02dc}",
                        _ => "\u{02d9}",
                    };
                    let stretchy = if k == "underarrow" || k == "underleftarrow" {
                        " stretchy=\"true\""
                    } else {
                        ""
                    };
                    format!(
                        "<munder accentunder=\"true\"{}>{}<mo{}>{}</mo></munder>",
                        color, base, stretchy, glyph
                    )
                }
                Some("prime") => format!("<msup{}>{}<mo>\u{2032}</mo></msup>", color, base),
                _ => {
                    let glyph = match kind.unwrap_or("hat") {
                        "dot" => "\u{02d9}",
                        "ddot" => "\u{00a8}",
                        "dddot" => "\u{20db}",
                        "hat" | "widehat" => "\u{02c6}",
                        "tilde" | "widetilde" => "\u{02dc}",
                        "bar" => "\u{00af}",
                        "vec" | "overrightarrow" => "\u{2192}",
                        "check" => "\u{02c7}",
                        "breve" => "\u{02d8}",
                        "ring" => "\u{02da}",
                        "overleftarrow" => "\u{2190}",
                        "overleftrightarrow" => "\u{2194}",
                        _ => "\u{02c6}",
                    };
                    let wide = matches!(
                        kind.unwrap_or("hat"),
                        "widehat" | "widetilde" | "overrightarrow" | "overleftarrow" | "overleftrightarrow" | "vec"
                    );
                    let stretchy = if wide { " stretchy=\"true\"" } else { " stretchy=\"false\"" };
                    format!(
                        "<mover accent=\"true\"{}>{}<mo{}>{}</mo></mover>",
                        color, base, stretchy, glyph
                    )
                }
            }
        }
        "overunder" => {
            let kind = kind.unwrap_or("overline");
            let base = slot(0);
            let label = slot(1);
            match kind {
                "overline" => format!(
                    "<mover accent=\"true\"{}>{}<mo stretchy=\"true\">\u{00af}</mo></mover>",
                    color, base
                ),
                "underline" => format!(
                    "<munder accentunder=\"true\"{}>{}<mo stretchy=\"true\">_</mo></munder>",
                    color, base
                ),
                "overbrace" => format!(
                    "<mover{}>{}<mover accent=\"true\"><mo stretchy=\"true\">\u{23de}</mo>{}</mover></mover>",
                    color, base, label
                ),
                "underbrace" => format!(
                    "<munder{}>{}<munder accentunder=\"true\"><mo stretchy=\"true\">\u{23df}</mo>{}</munder></munder>",
                    color, base, label
                ),
                "overarrow" | "overleftarrow" | "overleftrightarrow" => {
                    let glyph = match kind {
                        "overarrow" => "\u{2192}",
                        "overleftarrow" => "\u{2190}",
                        _ => "\u{2194}",
                    };
                    format!(
                        "<mover accent=\"true\"{}>{}<mo stretchy=\"true\">{}</mo></mover>",
                        color, base, glyph
                    )
                }
                "underarrow" | "underleftarrow" => {
                    let glyph = if kind == "underleftarrow" { "\u{2190}" } else { "\u{2192}" };
                    format!(
                        "<munder accentunder=\"true\"{}>{}<mo stretchy=\"true\">{}</mo></munder>",
                        color, base, glyph
                    )
                }
                "overset" | "stackrel" => format!("<mover{}>{}{}</mover>", color, base, label),
                "underset" => format!("<munder{}>{}{}</munder>", color, base, label),
                _ => format!(
                    "<mover accent=\"true\"{}>{}<mo stretchy=\"true\">\u{00af}</mo></mover>",
                    color, base
                ),
            }
        }
        "arrow" => {
            let glyph = match kind.unwrap_or("rightarrow") {
                "rightarrow" => "\u{2192}",
                "leftarrow" => "\u{2190}",
                "leftrightarrow" => "\u{2194}",
                "Rightarrow" => "\u{21d2}",
                "Leftarrow" => "\u{21d0}",
                "Leftrightarrow" => "\u{21d4}",
                "mapsto" => "\u{21a6}",
                "rightharpoonup" => "\u{21c0}",
                "leftharpoonup" => "\u{21bc}",
                "equilibrium" => "\u{21cc}",
                "longrightarrow" => "\u{27f6}",
                "longleftarrow" => "\u{27f5}",
                "longleftrightarrow" => "\u{27f7}",
                "longequal" => "=",
                _ => "\u{2192}",
            };
            let above = if n_slots > 0 { slot_list(node, 0) } else { &[] };
            let below = if n_slots > 1 { slot_list(node, 1) } else { &[] };
            let op = format!("<mo stretchy=\"true\">{}</mo>", esc_text(glyph));
            let core = if !above.is_empty() && !below.is_empty() {
                format!("<munderover>{}{}{}</munderover>", op, row_or_empty(below, mode), row_or_empty(above, mode))
            } else if !above.is_empty() {
                format!("<mover>{}{}</mover>", op, row_or_empty(above, mode))
            } else if !below.is_empty() {
                format!("<munder>{}{}</munder>", op, row_or_empty(below, mode))
            } else {
                op
            };
            format!("<mrow{}>{}</mrow>", color, core)
        }
        "box" => {
            let body = slot(0);
            let shape = prop_str(node, "shape").filter(|s| !s.is_empty()).unwrap_or("rect");
            let mut style = String::new();
            if let Some(fill) = prop_str(node, "fill").filter(|s| !s.is_empty()) {
                style.push_str(&format!("background:{};", esc_attr(fill)));
            }
            if let Some(stroke) = prop_str(node, "stroke").filter(|s| !s.is_empty()) {
                style.push_str(&format!("border-color:{};", esc_attr(stroke)));
            }
            if mode == "core" {
                let mut border = "border:0.08em solid currentColor;padding:0.1em".to_string();
                match shape {
                    "rounded" => border.push_str(";border-radius:0.2em"),
                    "circle" => border.push_str(";border-radius:50%"),
                    _ => {}
                }
                if !style.is_empty() {
                    border.push(';');
                    border.push_str(style.trim_end_matches(';'));
                }
                format!(
                    "<mstyle data-formularly=\"box\" data-shape=\"{}\" style=\"{}\"{}>{}</mstyle>",
                    esc_attr(shape),
                    esc_attr(&border),
                    color,
                    body
                )
            } else {
                let notation = match shape {
                    "circle" => "circle",
                    "rounded" => "roundedbox",
                    _ => "box",
                };
                let inner = if style.is_empty() {
                    body
                } else {
                    format!("<mstyle style=\"{}\">{}</mstyle>", esc_attr(style.trim_end_matches(';')), body)
                };
                format!(
                    "<menclose notation=\"{}\" data-formularly=\"box\" data-shape=\"{}\"{}>{}</menclose>",
                    notation,
                    esc_attr(shape),
                    color,
                    inner
                )
            }
        }
        "strike" => {
            let body = slot(0);
            let skind = kind.unwrap_or("single");
            if mode == "core" {
                format!(
                    "<mstyle data-formularly=\"strike\" data-kind=\"{}\" style=\"text-decoration:line-through\"{}>{}</mstyle>",
                    esc_attr(skind),
                    color,
                    body
                )
            } else {
                let notation = if skind == "cross" {
                    "updiagonalstrike downdiagonalstrike"
                } else {
                    "horizontalstrike"
                };
                format!(
                    "<menclose notation=\"{}\" data-formularly=\"strike\" data-kind=\"{}\"{}>{}</menclose>",
                    notation,
                    esc_attr(skind),
                    color,
                    body
                )
            }
        }
        "phantom" => format!("<mphantom{}>{}</mphantom>", color, slot(0)),
        "chem-formula" | "chem-equation" => {
            format!("<mrow data-formularly=\"{}\"{}>{}</mrow>", name, color, row_or_empty(slot_list(node, 0), mode))
        }
        "space" => serialize_space(node),
        _ => {
            let body: String = (0..n_slots).map(slot).collect();
            format!("<mrow{}>{}</mrow>", color, body)
        }
    }
}

fn serialize_node(node: &Value, mode: &str) -> String {
    let ntype = match node.get("type").and_then(|v| v.as_str()) {
        Some(t) => t,
        None => return "<mrow></mrow>".to_string(),
    };
    match ntype {
        "char" => serialize_char(node, mode),
        "text" => serialize_text(node, mode),
        "space" => serialize_space(node),
        "template" => serialize_template(node, mode),
        "matrix" => serialize_matrix(node, mode),
        "pile" => serialize_pile(node, mode),
        "lines" => serialize_lines(node, mode),
        "accent" | "overunder" | "fence" | "arrow" | "box" | "strike" => serialize_template(node, mode),
        "chem-structure" => format!(
            "<mtext data-formularly=\"chem-structure\"{}>{}</mtext>",
            color_attr(node),
            esc_text(prop_str(node, "smiles").unwrap_or(""))
        ),
        "orbital" => format!(
            "<mtext data-formularly=\"orbital\"{}>{}</mtext>",
            color_attr(node),
            esc_text(prop_str(node, "config").unwrap_or(""))
        ),
        "lewis" => format!(
            "<mtext data-formularly=\"lewis\"{}>{}</mtext>",
            color_attr(node),
            esc_text(prop_str(node, "element").unwrap_or("O"))
        ),
        "row" => seq(
            node.get("children").and_then(|v| v.as_array()).map(|v| v.as_slice()).unwrap_or(&[]),
            mode,
        ),
        _ => "<mrow></mrow>".to_string(),
    }
}

fn python_compact_json(value: &Value) -> String {
    match value {
        Value::Null => "null".to_string(),
        Value::Bool(true) => "true".to_string(),
        Value::Bool(false) => "false".to_string(),
        Value::Number(number) => {
            if let Some(i) = number.as_i64() {
                i.to_string()
            } else if let Some(u) = number.as_u64() {
                u.to_string()
            } else {
                py_float_repr(number.as_f64().unwrap_or(f64::NAN))
            }
        }
        Value::String(text) => serde_json::to_string(text).unwrap_or_else(|_| "\"\"".to_string()),
        Value::Array(items) => {
            format!("[{}]", items.iter().map(python_compact_json).collect::<Vec<_>>().join(","))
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
                        python_compact_json(&map[*key])
                    )
                })
                .collect();
            format!("{{{}}}", parts.join(","))
        }
    }
}

fn empty_math(children: Vec<Value>) -> Value {
    json!({"version": 1, "type": "math", "style": "display", "children": children})
}

/// Serialise a Formularly AST (or single node) to presentation MathML.
pub fn to_mathml(
    doc_or_node: &Value,
    mode: &str,
    semantics: bool,
    alttext: Option<&str>,
    latex: Option<&str>,
) -> Result<String, String> {
    if mode != "core" && mode != "full" {
        return Err("mode must be 'core' or 'full'".to_string());
    }
    let (display, body, annotation_doc) = if doc_or_node.get("type").and_then(|v| v.as_str()) == Some("math") {
        let doc = normalize_ast(doc_or_node);
        let display = doc.get("style").and_then(|v| v.as_str()) != Some("inline");
        let children = doc.get("children").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        let body = seq(&children, mode);
        (display, body, doc)
    } else {
        let node = normalize_node(doc_or_node);
        let body = serialize_node(&node, mode);
        (true, body, empty_math(vec![node]))
    };
    let inner = if semantics {
        let mut parts = vec!["<semantics>".to_string(), body];
        if let Some(latex) = latex {
            parts.push(format!(
                "<annotation encoding=\"application/x-tex\">{}</annotation>",
                esc_text(latex)
            ));
        }
        let payload = python_compact_json(&annotation_doc).replace("]]>", "]]]]><![CDATA[>");
        parts.push(format!(
            "<annotation encoding=\"{}\"><![CDATA[{}]]></annotation>",
            ANNOTATION_ENCODING, payload
        ));
        parts.push("</semantics>".to_string());
        parts.join("")
    } else {
        body
    };
    let mut attrs = format!(" display=\"{}\"", if display { "block" } else { "inline" });
    if let Some(alt) = alttext {
        if !alt.is_empty() {
            attrs.push_str(&format!(" alttext=\"{}\"", esc_attr(alt)));
        }
    }
    Ok(format!("<math xmlns=\"{}\"{}>{}</math>", MATHML_NS, attrs, inner))
}

/// Return an XML document string with declaration and trailing newline.
pub fn to_mathml_document(
    doc_or_node: &Value,
    mode: &str,
    semantics: bool,
    alttext: Option<&str>,
    latex: Option<&str>,
) -> Result<String, String> {
    Ok(format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n{}\n",
        to_mathml(doc_or_node, mode, semantics, alttext, latex)?
    ))
}

/// Expose the variant helper for callers that build their own markup.
pub fn char_variant(node: &Value) -> &'static str {
    variant_for_char(node)
}

/// Classify helper mirroring the AST role rules for one character.
pub fn role_for_char(value: &str) -> String {
    classify_role(value).to_string()
}

#[allow(dead_code)]
fn role_is_valid(role: &str) -> bool {
    is_role(role)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn math(children: Vec<Value>) -> Value {
        json!({"type": "math", "style": "display", "children": children})
    }

    fn ch(value: &str, role: &str) -> Value {
        json!({"type": "char", "value": value, "role": role})
    }

    #[test]
    fn simple_equation_core_and_full() {
        let doc = math(vec![ch("x", "variable"), ch("+", "operator"), ch("1", "number")]);
        let core = to_mathml(&doc, "core", false, None, None).unwrap();
        assert_eq!(
            core,
            "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"block\"><mrow><mi>x</mi><mo form=\"infix\">+</mo><mn>1</mn></mrow></math>"
        );
        let full = to_mathml(&doc, "full", false, None, None).unwrap();
        assert!(full.contains("<mi>x</mi>"));
        assert!(full.contains("<mn>1</mn>"));
        let inline = json!({"type": "math", "style": "inline", "children": [ch("x", "variable")]});
        let out = to_mathml(&inline, "core", false, None, None).unwrap();
        assert!(out.contains("display=\"inline\""));
        assert!(out.contains("<mi>x</mi>"));
        assert!(to_mathml(&doc, "bogus", false, None, None).is_err());
    }

    #[test]
    fn semantics_annotation_and_latex() {
        let doc = math(vec![ch("x", "variable")]);
        let out = to_mathml(&doc, "core", true, Some("x < 1 & y"), Some("x^2")).unwrap();
        assert!(out.contains("alttext=\"x &lt; 1 &amp; y\""));
        assert!(out.contains("<semantics>"));
        assert!(out.contains("<annotation encoding=\"application/x-tex\">x^2</annotation>"));
        assert!(out.contains("<annotation encoding=\"application/x-equation-editor+json\"><![CDATA[{\"children\":[{\"role\":\"variable\",\"type\":\"char\",\"value\":\"x\"}],\"style\":\"display\",\"type\":\"math\",\"version\":1}]]></annotation>"));
        let single = to_mathml(&ch("y", "variable"), "core", true, None, None).unwrap();
        assert!(single.contains("display=\"block\""));
        assert!(single.contains("<mi>y</mi>"));
        let doc_out = to_mathml_document(&doc, "core", false, None, None).unwrap();
        assert!(doc_out.starts_with("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"));
        assert!(doc_out.ends_with("</math>\n"));
        // A literal ]]> in the annotation is split into two CDATA sections.
        let tricky = json!({"type": "math", "children": [{"type": "text", "text": "a]]>b", "role": "text"}]});
        let out = to_mathml(&tricky, "core", true, None, None).unwrap();
        assert!(out.contains("]]]]><![CDATA[>"));
    }

    #[test]
    fn math_alphanumeric_mapping() {
        assert_eq!(map_math_alnum('A', "bold"), '\u{1d400}');
        assert_eq!(map_math_alnum('a', "bold"), '\u{1d41a}');
        assert_eq!(map_math_alnum('1', "bold"), '\u{1d7cf}');
        assert_eq!(map_math_alnum('0', "bold"), '\u{1d7ce}');
        assert_eq!(map_math_alnum('h', "italic"), '\u{210e}');
        assert_eq!(map_math_alnum('B', "script"), '\u{212c}');
        assert_eq!(map_math_alnum('C', "double-struck"), '\u{2102}');
        assert_eq!(map_math_alnum('α', "bold"), '\u{1d6c2}');
        assert_eq!(map_math_alnum('x', "normal"), 'x');
        let bold = math(vec![json!({"type": "char", "value": "x", "role": "variable", "style": "bold"})]);
        assert!(to_mathml(&bold, "core", false, None, None).unwrap().contains("<mi>\u{1d431}</mi>"));
        let double = math(vec![json!({"type": "char", "value": "R", "role": "blackboard"})]);
        assert!(to_mathml(&double, "core", false, None, None).unwrap().contains("<mi>\u{211d}</mi>"));
        let roman = math(vec![json!({"type": "char", "value": "d", "role": "function"})]);
        assert!(to_mathml(&roman, "core", false, None, None).unwrap().contains("<mi mathvariant=\"normal\">d</mi>"));
    }

    #[test]
    fn fraction_root_scripts_and_nary() {
        let frac = math(vec![json!({"type": "template", "template": "frac", "slots": [[ch("1", "number")], [ch("2", "number")]]})]);
        assert!(to_mathml(&frac, "core", false, None, None).unwrap().contains("<mfrac><mn>1</mn><mn>2</mn></mfrac>"));
        let slash = math(vec![json!({"type": "template", "template": "frac", "props": {"variant": "slash"}, "slots": [[ch("a", "variable")], [ch("b", "variable")]]})]);
        assert!(to_mathml(&slash, "core", false, None, None).unwrap().contains("<mfrac linethickness=\"0\"><mi>a</mi><mi>b</mi></mfrac>"));
        let root = math(vec![json!({"type": "template", "template": "root", "slots": [[ch("x", "variable")]]})]);
        assert!(to_mathml(&root, "core", false, None, None).unwrap().contains("<msqrt><mi>x</mi></msqrt>"));
        let indexed = math(vec![json!({"type": "template", "template": "root", "slots": [[ch("x", "variable")], [ch("3", "number")]]})]);
        assert!(to_mathml(&indexed, "core", false, None, None).unwrap().contains("<mroot><mi>x</mi><mn>3</mn></mroot>"));
        let scripts = math(vec![json!({"type": "template", "template": "scripts", "slots": [[ch("x", "variable")], [ch("i", "variable")], [ch("2", "number")]]})]);
        assert!(to_mathml(&scripts, "core", false, None, None).unwrap().contains("<msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup>"));
        let sub_only = math(vec![json!({"type": "template", "template": "scripts", "slots": [[ch("x", "variable")], [ch("i", "variable")]]})]);
        assert!(to_mathml(&sub_only, "core", false, None, None).unwrap().contains("<msub><mi>x</mi><mi>i</mi></msub>"));
        let tensor = math(vec![json!({"type": "template", "template": "scripts", "props": {"tensor": true},
                                       "slots": [[ch("T", "variable")], [ch("a", "variable")], [ch("b", "variable")], [ch("c", "variable")], [ch("d", "variable")]]})]);
        let out = to_mathml(&tensor, "core", false, None, None).unwrap();
        assert!(out.contains("<mmultiscripts><mi>T</mi><mi>c</mi><mi>d</mi><mprescripts/><mi>a</mi><mi>b</mi></mmultiscripts>"));
        let nary = math(vec![json!({"type": "template", "template": "nary", "props": {"op": "\u{2211}", "limits": "auto"},
                                     "slots": [[ch("x", "variable")], [ch("i", "variable")], [ch("1", "number")]]})]);
        let out = to_mathml(&nary, "core", false, None, None).unwrap();
        assert!(out.contains("data-formularly=\"nary\" data-op=\"∑\""));
        assert!(out.contains("<munderover><mo largeop=\"true\" movablelimits=\"true\" stretchy=\"false\">∑</mo><mi>i</mi><mn>1</mn></munderover>"));
        let integral = math(vec![json!({"type": "template", "template": "nary", "props": {"op": "\u{222b}", "limits": "auto", "integral": true},
                                         "slots": [[ch("x", "variable")], [ch("0", "number")], [ch("1", "number")]]})]);
        assert!(to_mathml(&integral, "core", false, None, None).unwrap().contains("<msubsup><mo largeop=\"true\" movablelimits=\"true\" stretchy=\"false\">∫</mo><mn>0</mn><mn>1</mn></msubsup>"));
    }

    #[test]
    fn accents_fences_arrows_and_boxes() {
        let hat = math(vec![json!({"type": "accent", "kind": "hat", "slots": [[ch("x", "variable")]]})]);
        let out = to_mathml(&hat, "core", false, None, None).unwrap();
        assert!(out.contains("<mover accent=\"true\"><mi>x</mi><mo stretchy=\"false\">\u{02c6}</mo></mover>"));
        let vec_accent = math(vec![json!({"type": "accent", "kind": "vec", "slots": [[ch("v", "variable")]]})]);
        assert!(to_mathml(&vec_accent, "core", false, None, None).unwrap().contains("<mo stretchy=\"true\">→</mo>"));
        let bar = math(vec![json!({"type": "overunder", "kind": "overline", "slots": [[ch("x", "variable")]]})]);
        assert!(to_mathml(&bar, "core", false, None, None).unwrap().contains("<mo stretchy=\"true\">\u{00af}</mo>"));
        let arrow = math(vec![json!({"type": "arrow", "kind": "rightarrow", "slots": [[ch("ignition", "text")], []]})]);
        let out = to_mathml(&arrow, "core", false, None, None).unwrap();
        assert!(out.contains("<mover><mo stretchy=\"true\">→</mo>"));
        let fence = math(vec![json!({"type": "fence", "props": {"left": "(", "right": ")"}, "slots": [[ch("x", "variable")]]})]);
        let out = to_mathml(&fence, "core", false, None, None).unwrap();
        assert!(out.contains("<mo stretchy=\"true\" fence=\"true\" form=\"prefix\">(</mo>"));
        assert!(out.contains("<mo stretchy=\"true\" fence=\"true\" form=\"postfix\">)</mo>"));
        let box_node = math(vec![json!({"type": "box", "props": {"shape": "rounded", "fill": "#fff"}, "slots": [[ch("x", "variable")]]})]);
        let out = to_mathml(&box_node, "core", false, None, None).unwrap();
        assert!(out.contains("data-formularly=\"box\" data-shape=\"rounded\""));
        assert!(out.contains("border-radius:0.2em"));
        assert!(out.contains("background:#fff"));
        let full = to_mathml(&box_node, "full", false, None, None).unwrap();
        assert!(full.contains("<menclose notation=\"roundedbox\""));
        let strike = math(vec![json!({"type": "strike", "kind": "cross", "slots": [[ch("x", "variable")]]})]);
        assert!(to_mathml(&strike, "core", false, None, None).unwrap().contains("text-decoration:line-through"));
        assert!(to_mathml(&strike, "full", false, None, None).unwrap().contains("notation=\"updiagonalstrike downdiagonalstrike\""));
    }

    #[test]
    fn matrix_and_pile_and_text_and_space() {
        let matrix = math(vec![json!({"type": "matrix", "props": {"fence": "bracket", "colAligns": ["l", "r"]},
                                      "rows": [{"cells": [[ch("a", "variable")], [ch("b", "variable")]]}, {"cells": [[ch("c", "variable")], [ch("d", "variable")]]}]})]);
        let out = to_mathml(&matrix, "core", false, None, None).unwrap();
        assert!(out.contains("<mo stretchy=\"true\" fence=\"true\" form=\"prefix\">[</mo>"));
        assert!(out.contains("<mtd style=\"text-align:left\"><mi>a</mi></mtd>"));
        assert!(out.contains("<mtd style=\"text-align:right\"><mi>b</mi></mtd>"));
        assert!(out.contains("<mo stretchy=\"true\" fence=\"true\" form=\"postfix\">]</mo>"));
        let full = to_mathml(&matrix, "full", false, None, None).unwrap();
        assert!(full.contains("columnalign=\"left right\""));
        assert!(full.contains("rowspacing=\"0.4em\""));
        let pile = math(vec![json!({"type": "pile", "align": "l", "rows": [[ch("a", "variable")], [ch("b", "variable")]]})]);
        let out = to_mathml(&pile, "core", false, None, None).unwrap();
        assert!(out.contains("<mtd style=\"text-align:left\"><mi>a</mi></mtd>"));
        let text = math(vec![json!({"type": "text", "text": "if", "role": "function"})]);
        assert_eq!(
            to_mathml(&text, "core", false, None, None).unwrap(),
            "<math xmlns=\"http://www.w3.org/1998/Math/MathML\" display=\"block\"><mtext data-formularly-role=\"function\">if</mtext></math>"
        );
        let space = math(vec![json!({"type": "space", "width": "quad"})]);
        assert!(to_mathml(&space, "core", false, None, None).unwrap().contains("<mspace width=\"1em\"/>"));
        let custom = math(vec![json!({"type": "space", "width": "custom", "em": 0.25})]);
        assert!(to_mathml(&custom, "core", false, None, None).unwrap().contains("<mspace width=\"0.25em\"/>"));
    }

    #[test]
    fn opaque_nodes_and_empty_equations() {
        let chemistry = math(vec![json!({"type": "chem-structure", "props": {"smiles": "CCO"}})]);
        assert!(to_mathml(&chemistry, "core", false, None, None).unwrap().contains("<mtext data-formularly=\"chem-structure\">CCO</mtext>"));
        let orbital = math(vec![json!({"type": "orbital", "props": {"config": "1s2"}})]);
        assert!(to_mathml(&orbital, "core", false, None, None).unwrap().contains("<mtext data-formularly=\"orbital\">1s2</mtext>"));
        let lewis = math(vec![json!({"type": "lewis"})]);
        assert!(to_mathml(&lewis, "core", false, None, None).unwrap().contains("<mtext data-formularly=\"lewis\">O</mtext>"));
        let empty = math(vec![]);
        assert!(to_mathml(&empty, "core", false, None, None).unwrap().contains("<mrow></mrow>"));
        assert!(to_mathml(&json!({"type": "unknown"}), "core", false, None, None).unwrap().contains("<mo>?</mo>"));
        let coloured = math(vec![json!({"type": "char", "value": "x", "role": "variable", "color": "#ff0000"})]);
        assert!(to_mathml(&coloured, "core", false, None, None).unwrap().contains("mathcolor=\"#ff0000\""));
    }
}
