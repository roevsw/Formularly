//! AST to LaTeX serialisation.
//!
//! Mirrors the editor's serializer for the node types the OMML converter and
//! chemistry wrapper produce, so the `latex` field of a converted equation
//! is the same text the editor writes when it saves the equation.

use serde_json::{json, Value};

use crate::chem::chem_nodes_to_latex;
use crate::latex_symbols::char_to_latex;

const FUNCTION_COMMANDS: &[&str] = &[
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "arccot", "arcsec",
    "arccsc", "sinh", "cosh", "tanh", "coth", "sech", "csch", "arsinh", "arcosh", "artanh",
    "log", "ln", "lg", "exp", "det", "dim", "ker", "deg", "gcd", "hom", "arg", "Pr", "mod",
    "Re", "Im", "lim", "max", "min", "sup", "inf", "limsup", "liminf",
];

const BIG_OP_CMDS: &[(&str, &str)] = &[
    ("∑", "sum"), ("∏", "prod"), ("∐", "coprod"), ("⋃", "bigcup"), ("⋂", "bigcap"),
    ("⋁", "bigvee"), ("⋀", "bigwedge"), ("⨁", "bigoplus"), ("⨂", "bigotimes"),
    ("⨀", "bigodot"), ("⨄", "biguplus"), ("⨆", "bigsqcup"), ("∫", "int"), ("∬", "iint"),
    ("∭", "iiint"), ("⨌", "iiiint"), ("∮", "oint"), ("∯", "oiint"), ("∰", "oiiint"),
];

fn big_op_cmd(op: &str) -> Option<&'static str> {
    BIG_OP_CMDS.iter().find(|(c, _)| *c == op).map(|(_, cmd)| *cmd)
}

fn role_style(role: &str) -> Option<&'static str> {
    match role {
        "vector" | "matrix" => Some("mathbf"),
        "tensor" => Some("boldsymbol"),
        "blackboard" => Some("mathbb"),
        "fraktur" => Some("mathfrak"),
        "script" => Some("mathcal"),
        "mono" => Some("mathtt"),
        "sans" => Some("mathsf"),
        _ => None,
    }
}

fn style_for_char(node: &Value) -> Option<&'static str> {
    let obj = node.as_object()?;
    if let Some(style) = obj.get("style").and_then(|v| v.as_str()) {
        if style == "bold" {
            return Some("mathbf");
        }
        if style == "italic" {
            return Some("mathit");
        }
    }
    let role = obj.get("role").and_then(|v| v.as_str()).unwrap_or("");
    if let Some(s) = role_style(role) {
        return Some(s);
    }
    if role == "function" {
        let value = obj.get("value").and_then(|v| v.as_str()).unwrap_or("");
        if value.chars().any(|c| c.is_alphabetic() || c.is_ascii_digit()) {
            return Some("mathrm");
        }
    }
    None
}

fn escape_literal_char(ch: char) -> String {
    if "{}\\^_&%#$".contains(ch) {
        format!("\\{}", ch)
    } else {
        ch.to_string()
    }
}

fn char_to_latex_node(node: &Value) -> String {
    let obj = match node.as_object() {
        Some(o) => o,
        None => return String::new(),
    };
    if obj.get("props").and_then(|p| p.get("alignMark")).and_then(|v| v.as_bool()).unwrap_or(false) {
        return "&".to_string();
    }
    let ch = obj.get("value").and_then(|v| v.as_str()).unwrap_or("");
    let mut chars = ch.chars();
    if let (Some(c), None) = (chars.next(), chars.next()) {
        if let Some(cmd) = char_to_latex(c) {
            if cmd.chars().last().map(|x| x.is_ascii_alphabetic()).unwrap_or(false) {
                return format!("{} ", cmd);
            }
            return cmd.to_string();
        }
        if c == '−' || c == '–' {
            return "-".to_string();
        }
        if c == '\u{00a0}' || c == ' ' {
            return "\\ ".to_string();
        }
        return escape_literal_char(c);
    }
    ch.chars().map(escape_literal_char).collect()
}

fn text_escape(s: &str) -> String {
    let mut out = String::new();
    for ch in s.chars() {
        if "{}%$#&_\\".contains(ch) {
            out.push('\\');
        }
        out.push(ch);
    }
    out
}

fn slots_of(node: &Value) -> Vec<Vec<Value>> {
    node.get("slots")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .map(|s| s.as_array().cloned().unwrap_or_default())
                .collect()
        })
        .unwrap_or_default()
}

fn slot(slots: &[Vec<Value>], idx: usize) -> &[Value] {
    slots.get(idx).map(|v| v.as_slice()).unwrap_or(&[])
}

fn props_of(node: &Value) -> &Value {
    static EMPTY: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
    node.get("props").unwrap_or_else(|| EMPTY.get_or_init(|| json!({})))
}

fn prop_str<'a>(node: &'a Value, key: &str) -> Option<&'a str> {
    props_of(node).get(key).and_then(|v| v.as_str())
}

fn prop_bool(node: &Value, key: &str) -> bool {
    props_of(node).get(key).and_then(|v| v.as_bool()).unwrap_or(false)
}

fn delim_latex(d: &str) -> String {
    match d {
        "(" => "(".to_string(),
        ")" => ")".to_string(),
        "[" => "[".to_string(),
        "]" => "]".to_string(),
        "|" => "|".to_string(),
        "‖" => "\\|".to_string(),
        "⟨" => "\\langle".to_string(),
        "⟩" => "\\rangle".to_string(),
        "⌊" => "\\lfloor".to_string(),
        "⌋" => "\\rfloor".to_string(),
        "⌈" => "\\lceil".to_string(),
        "⌉" => "\\rceil".to_string(),
        "⟦" => "\\llbracket".to_string(),
        "⟧" => "\\rrbracket".to_string(),
        "{" => "\\{".to_string(),
        "}" => "\\}".to_string(),
        "" => ".".to_string(),
        other => other.to_string(),
    }
}

fn serialize_sequence(nodes: &[Value]) -> String {
    let mut out = String::new();
    let mut i = 0usize;
    while i < nodes.len() {
        let n = &nodes[i];
        if n.get("type").and_then(|v| v.as_str()) == Some("char") {
            if let Some(style) = style_for_char(n) {
                let color = n.get("color").and_then(|v| v.as_str());
                let mut j = i;
                let mut inner = String::new();
                while j < nodes.len()
                    && nodes[j].get("type").and_then(|v| v.as_str()) == Some("char")
                    && style_for_char(&nodes[j]) == Some(style)
                    && nodes[j].get("color").and_then(|v| v.as_str()) == color
                {
                    inner.push_str(&char_to_latex_node(&nodes[j]));
                    j += 1;
                }
                if let Some(c) = color {
                    inner = format!("\\textcolor{{{}}}{{{}}}", c, inner);
                }
                out.push_str(&format!("\\{}{{{}}}", style, inner));
                i = j;
                continue;
            }
            if let Some(c) = n.get("color").and_then(|v| v.as_str()) {
                out.push_str(&format!("\\textcolor{{{}}}{{{}}}", c, char_to_latex_node(n)));
                i += 1;
                continue;
            }
            if let Some(unknown) = n.get("props").and_then(|p| p.get("unknownLatex")).and_then(|v| v.as_str()) {
                out.push_str(unknown);
                i += 1;
                continue;
            }
            out.push_str(&char_to_latex_node(n));
            i += 1;
            continue;
        }
        out.push_str(&serialize_node(n));
        if n.get("type").and_then(|v| v.as_str()) == Some("text")
            && n.get("role").and_then(|v| v.as_str()) == Some("function")
        {
            let text = n.get("text").and_then(|v| v.as_str()).unwrap_or("");
            if FUNCTION_COMMANDS.contains(&text) && next_starts_with_letter(nodes, i + 1) {
                out.push(' ');
            }
        }
        i += 1;
    }
    out
}

fn next_starts_with_letter(nodes: &[Value], start: usize) -> bool {
    for m in nodes.iter().skip(start) {
        if m.get("type").and_then(|v| v.as_str()) == Some("char") {
            if m.get("color").is_some() || m.get("props").and_then(|p| p.get("unknownLatex")).is_some() || style_for_char(m).is_some() {
                return false;
            }
            let v = m.get("value").and_then(|v| v.as_str()).unwrap_or("");
            return v.chars().count() == 1 && v.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false);
        }
        let s = serialize_node(m);
        return s.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false);
    }
    false
}

fn serialize_space(node: &Value) -> String {
    match node.get("width").and_then(|v| v.as_str()).unwrap_or("thin") {
        "thin" => "\\,".to_string(),
        "medium" => "\\:".to_string(),
        "thick" => "\\;".to_string(),
        "quad" => "\\quad ".to_string(),
        "negthin" => "\\!".to_string(),
        "custom" => {
            if let Some(em) = node.get("em").and_then(|v| v.as_f64()) {
                format!("\\hspace{{{}}}em", em)
            } else {
                "\\,".to_string()
            }
        }
        _ => "\\,".to_string(),
    }
}

fn serialize_accent(node: &Value) -> String {
    let kind = prop_str(node, "kind").unwrap_or("hat");
    let slots = slots_of(node);
    let body = serialize_sequence(slot(&slots, 0));
    if kind == "not" {
        return format!("\\not{{{}}}", body);
    }
    if kind == "prime" {
        return format!("{}'", body);
    }
    let cmd = match kind {
        "dot" | "ddot" | "dddot" | "hat" | "widehat" | "tilde" | "widetilde" | "bar" | "vec"
        | "check" | "breve" | "overrightarrow" | "overleftarrow" | "overleftrightarrow"
        | "underleftarrow" | "underdot" | "undertilde" => kind,
        "ring" => "mathring",
        "underarrow" => "underrightarrow",
        _ => "hat",
    };
    format!("\\{}{{{}}}", cmd, body)
}

fn serialize_overunder(node: &Value) -> String {
    let kind = prop_str(node, "kind").unwrap_or("overline");
    let slots = slots_of(node);
    let body = serialize_sequence(slot(&slots, 0));
    let label = serialize_sequence(slot(&slots, 1));
    match kind {
        "overline" => format!("\\overline{{{}}}", body),
        "underline" => format!("\\underline{{{}}}", body),
        "overbrace" => format!("\\overbrace{{{}}}{}", body, if label.is_empty() { String::new() } else { format!("^{{{}}}", label) }),
        "underbrace" => format!("\\underbrace{{{}}}{}", body, if label.is_empty() { String::new() } else { format!("_{{{}}}", label) }),
        "overarrow" => format!("\\overrightarrow{{{}}}", body),
        "underarrow" => format!("\\underrightarrow{{{}}}", body),
        "overset" => format!("\\overset{{{}}}{{{}}}", label, body),
        "underset" => format!("\\underset{{{}}}{{{}}}", label, body),
        "stackrel" => format!("\\stackrel{{{}}}{{{}}}", label, body),
        _ => format!("\\overline{{{}}}", body),
    }
}

fn serialize_arrow(node: &Value) -> String {
    let kind = prop_str(node, "kind").unwrap_or("rightarrow");
    let cmd = match kind {
        "rightarrow" => "xrightarrow",
        "leftarrow" => "xleftarrow",
        "leftrightarrow" => "xleftrightarrow",
        "Rightarrow" => "xRightarrow",
        "Leftarrow" => "xLeftarrow",
        "Leftrightarrow" => "xLeftrightarrow",
        "mapsto" => "xmapsto",
        "rightharpoonup" => "xrightharpoonup",
        "leftharpoonup" => "xleftharpoonup",
        "equilibrium" => "xrightleftharpoons",
        "longequal" => "xlongequal",
        _ => "xrightarrow",
    };
    let slots = slots_of(node);
    let above = serialize_sequence(slot(&slots, 0));
    let below = serialize_sequence(slot(&slots, 1));
    format!(
        "\\{}{}{{{}}}",
        cmd,
        if below.is_empty() { String::new() } else { format!("[{}]", below) },
        above
    )
}

fn serialize_matrix(node: &Value) -> String {
    let p = props_of(node);
    let rows: Vec<String> = node
        .get("rows")
        .and_then(|v| v.as_array())
        .map(|rows| {
            rows.iter()
                .map(|r| {
                    r.get("cells")
                        .and_then(|c| c.as_array())
                        .map(|cells| cells.iter().map(|c| serialize_sequence(c.as_array().map(|x| x.as_slice()).unwrap_or(&[]))).collect::<Vec<_>>().join(" & "))
                        .unwrap_or_default()
                })
                .collect()
        })
        .unwrap_or_default();
    let joined = rows.join(" \\\\ ");
    if p.get("env").and_then(|v| v.as_str()) == Some("aligned") {
        return format!("\\begin{{aligned}} {} \\end{{aligned}}", joined);
    }
    if p.get("env").and_then(|v| v.as_str()) == Some("cases") {
        return format!("\\begin{{cases}} {} \\end{{cases}}", joined);
    }
    let fence = p.get("fence").and_then(|v| v.as_str());
    if fence == Some("braceLeft") {
        return format!("\\left\\{{ \\begin{{matrix}} {} \\end{{matrix}} \\right.", joined);
    }
    let env = match fence {
        Some("paren") => "pmatrix",
        Some("bracket") => "bmatrix",
        Some("brace") => "Bmatrix",
        Some("bar") => "vmatrix",
        Some("norm") => "Vmatrix",
        _ => "matrix",
    };
    format!("\\begin{{{}}} {} \\end{{{}}}", env, joined, env)
}

fn serialize_pile(node: &Value) -> String {
    let align = props_of(node).get("align").and_then(|v| v.as_str()).unwrap_or("c");
    let rows: Vec<String> = node
        .get("rows")
        .and_then(|v| v.as_array())
        .map(|rows| rows.iter().map(|r| serialize_sequence(r.as_array().map(|x| x.as_slice()).unwrap_or(&[]))).collect())
        .unwrap_or_default();
    let joined = rows.join(" \\\\ ");
    if prop_bool(node, "substack") {
        return format!("\\substack{{{}}}", joined);
    }
    if align == "al" {
        return format!("\\begin{{aligned}} {} \\end{{aligned}}", joined);
    }
    if align == "l" || align == "r" {
        return format!("\\begin{{array}}{{{}}} {} \\end{{array}}", align, joined);
    }
    format!("\\begin{{gathered}} {} \\end{{gathered}}", joined)
}

fn line_anchor_index(line: &[Value], align: &str) -> Option<usize> {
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

fn serialize_lines(node: &Value) -> String {
    let p = props_of(node);
    let align = p
        .get("align")
        .and_then(|v| v.as_str())
        .or_else(|| node.get("align").and_then(|v| v.as_str()))
        .unwrap_or("left");
    let align = match align {
        "l" => "left",
        "c" => "center",
        "r" => "right",
        "eq" | "=" => "at=",
        "dot" | "." => "at.",
        other => other,
    };
    let lines = node
        .get("lines")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    if align == "at=" || align == "at." {
        let rows: Vec<String> = lines
            .iter()
            .map(|line| {
                let items = line.as_array().map(|a| a.as_slice()).unwrap_or(&[]);
                match line_anchor_index(items, align) {
                    Some(at) => format!(
                        "{} & {}",
                        serialize_sequence(&items[..at]),
                        serialize_sequence(&items[at..])
                    ),
                    None => format!("{} & ", serialize_sequence(items)),
                }
            })
            .collect();
        return format!("\\begin{{aligned}} {} \\end{{aligned}}", rows.join(" \\\\ "));
    }
    let rows: Vec<String> = lines
        .iter()
        .map(|line| serialize_sequence(line.as_array().map(|a| a.as_slice()).unwrap_or(&[])))
        .collect();
    let joined = rows.join(" \\\\ ");
    match align {
        "left" => format!("\\begin{{array}}{{l}} {} \\end{{array}}", joined),
        "right" => format!("\\begin{{array}}{{r}} {} \\end{{array}}", joined),
        _ => format!("\\begin{{gathered}} {} \\end{{gathered}}", joined),
    }
}

fn serialize_template(node: &Value) -> String {
    let t = node.get("template").and_then(|v| v.as_str()).unwrap_or("");
    let slots = slots_of(node);
    let p = props_of(node);
    let s = |i: usize| serialize_sequence(slot(&slots, i));
    match t {
        "frac" => {
            let variant = p.get("variant").and_then(|v| v.as_str()).unwrap_or("bar");
            if variant == "slash" {
                return format!("\\slashfrac{{{}}}{{{}}}", s(0), s(1));
            }
            if variant == "beveled" {
                return format!("\\bevelfrac{{{}}}{{{}}}", s(0), s(1));
            }
            if variant == "piece" {
                return format!("\\tfrac{{{}}}{{{}}}", s(0), s(1));
            }
            if p.get("continued").and_then(|v| v.as_bool()).unwrap_or(false) {
                return format!("\\continuedfrac{{{}}}{{{}}}", s(0), s(1));
            }
            format!("\\frac{{{}}}{{{}}}", s(0), s(1))
        }
        "mixed" => format!("{}\\frac{{{}}}{{{}}}", s(0), s(1), s(2)),
        "binom" => format!("\\binom{{{}}}{{{}}}", s(0), s(1)),
        "root" => {
            if p.get("index").and_then(|v| v.as_bool()).unwrap_or(false) || slots.len() > 1 {
                format!("\\sqrt[{}]{{{}}}", s(1), s(0))
            } else {
                format!("\\sqrt{{{}}}", s(0))
            }
        }
        "longdiv" => format!("\\longdiv{{{}}}{{{}}}", s(0), s(1)),
        "scripts" => {
            let base = s(0);
            let pre = p.get("pre").and_then(|v| v.as_bool()).unwrap_or(false);
            let tensor = p.get("tensor").and_then(|v| v.as_bool()).unwrap_or(false);
            if tensor || (pre && slots.len() >= 5) {
                return format!("\\tensor{{{}}}{{{}}}{{{}}}{{{}}}{{{}}}", base, s(1), s(2), s(3), s(4));
            }
            if pre {
                return format!("\\prescript{{{}}}{{{}}}{{{}}}", s(2), s(1), base);
            }
            let mut out = base;
            if !slot(&slots, 1).is_empty() {
                out.push_str(&format!("_{{{}}}", s(1)));
            }
            if !slot(&slots, 2).is_empty() {
                out.push_str(&format!("^{{{}}}", s(2)));
            }
            out
        }
        "nary" => {
            let op = p.get("op").and_then(|v| v.as_str()).unwrap_or("∑");
            let operator_text = p.get("operatorText").and_then(|v| v.as_bool()).unwrap_or(false);
            let mut cmd = if operator_text {
                format!("\\{}", op)
            } else if let Some(c) = big_op_cmd(op) {
                format!("\\{}", c)
            } else {
                let ch = op.chars().next().map(|c| char_to_latex(c).unwrap_or("").to_string()).unwrap_or_default();
                format!("\\mathop{{{}}}", if ch.is_empty() { op.to_string() } else { ch })
            };
            let limits = p.get("limits").and_then(|v| v.as_str()).unwrap_or("auto");
            let integral = p.get("integral").and_then(|v| v.as_bool()).unwrap_or(false);
            if limits == "abovebelow" {
                cmd.push_str("\\limits");
            } else if limits == "scripts" && !integral {
                cmd.push_str("\\nolimits");
            }
            let mut out = cmd;
            if !slot(&slots, 1).is_empty() {
                out.push_str(&format!("_{{{}}}", s(1)));
            }
            if !slot(&slots, 2).is_empty() {
                out.push_str(&format!("^{{{}}}", s(2)));
            }
            if !slot(&slots, 0).is_empty() {
                out.push(' ');
                out.push_str(&s(0));
            }
            out
        }
        "fence" => {
            let left = delim_latex(p.get("left").and_then(|v| v.as_str()).unwrap_or("("));
            let right = delim_latex(p.get("right").and_then(|v| v.as_str()).unwrap_or(")"));
            if slots.len() > 1 {
                let sep = delim_latex(p.get("middle").and_then(|v| v.as_str()).unwrap_or("|"));
                let body = slots
                    .iter()
                    .map(|x| serialize_sequence(x))
                    .collect::<Vec<_>>()
                    .join(&format!(" \\middle{} ", sep));
                return format!("\\left{} {} \\right{}", left, body, right);
            }
            format!("\\left{} {} \\right{}", left, s(0), right)
        }
        "cases" => {
            let rows = slots.iter().map(|row| serialize_sequence(row)).collect::<Vec<_>>().join(" \\\\ ");
            format!("\\begin{{cases}} {} \\end{{cases}}", rows)
        }
        "accent" => serialize_accent(node),
        "overunder" => serialize_overunder(node),
        "arrow" => serialize_arrow(node),
        "box" => serialize_node(&json!({"type": "box", "slots": slots, "props": p})),
        "strike" => serialize_node(&json!({"type": "strike", "slots": slots, "props": p})),
        "space" => serialize_space(&json!({"width": p.get("width").cloned().unwrap_or(json!("thin"))})),
        "chem-formula" | "chem-equation" => format!("\\ce{{{}}}", chem_nodes_to_latex(slot(&slots, 0))),
        "phantom" => format!("\\phantom{{{}}}", s(0)),
        "colorbox" => format!("\\colorbox{{{}}}{{{}}}", p.get("fill").and_then(|v| v.as_str()).unwrap_or("yellow"), s(0)),
        _ => slots.iter().map(|x| serialize_sequence(x)).collect::<Vec<_>>().join(""),
    }
}

/// Serialize one AST node (without the sequence wrapper).
pub fn serialize_node(node: &Value) -> String {
    let Some(obj) = node.as_object() else {
        return String::new();
    };
    let ty = obj.get("type").and_then(|v| v.as_str()).unwrap_or("");
    match ty {
        "text" => {
            let text = obj.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let role = obj.get("role").and_then(|v| v.as_str()).unwrap_or("text");
            if role == "function" {
                if FUNCTION_COMMANDS.contains(&text) {
                    return format!("\\{}", text);
                }
                return format!("\\operatorname{{{}}}", text_escape(text));
            }
            format!("\\text{{{}}}", text_escape(text))
        }
        "space" => serialize_space(node),
        "template" => serialize_template(node),
        "matrix" => serialize_matrix(node),
        "pile" => serialize_pile(node),
        "lines" => serialize_lines(node),
        "accent" => serialize_accent(node),
        "overunder" => serialize_overunder(node),
        "fence" => {
            let slots = slots_of(node);
            let left = delim_latex(prop_str(node, "left").unwrap_or("("));
            let right = delim_latex(prop_str(node, "right").unwrap_or(")"));
            let body = if slots.len() > 1 {
                let sep = delim_latex(prop_str(node, "middle").unwrap_or("|"));
                slots
                    .iter()
                    .map(|s| serialize_sequence(s))
                    .collect::<Vec<_>>()
                    .join(&format!(" \\middle{} ", sep))
            } else {
                serialize_sequence(slot(&slots, 0))
            };
            format!("\\left{} {} \\right{}", left, body, right)
        }
        "arrow" => serialize_arrow(node),
        "box" => {
            let slots = slots_of(node);
            let fill = prop_str(node, "fill");
            let stroke = prop_str(node, "stroke");
            let body = serialize_sequence(slot(&slots, 0));
            if fill.is_some() || stroke.is_some() {
                let mut extras = Vec::new();
                if let Some(shape) = prop_str(node, "shape") {
                    if shape != "rect" {
                        extras.push(format!("shape={}", shape));
                    }
                }
                if let Some(st) = stroke {
                    extras.push(format!("stroke={}", st));
                }
                if !extras.is_empty() {
                    return format!("\\boxed[{}]{{{}}}", extras.join(","), body);
                }
                return format!("\\colorbox{{{}}}{{{}}}", fill.unwrap_or("yellow"), body);
            }
            let shape = prop_str(node, "shape").unwrap_or("rect");
            if shape == "rect" {
                format!("\\boxed{{{}}}", body)
            } else {
                format!("\\boxed[shape={}]{{{}}}", shape, body)
            }
        }
        "strike" => {
            let kind = prop_str(node, "kind").unwrap_or("single");
            let cmd = match kind {
                "cross" => "bcancel",
                "double" => "xcancel",
                _ => "cancel",
            };
            format!("\\{}{{{}}}", cmd, serialize_sequence(slot(&slots_of(node), 0)))
        }
        "chem-structure" => format!("\\chemfig{{{}}}", prop_str(node, "smiles").unwrap_or("")),
        "orbital" => format!("\\orbital{{{}}}", prop_str(node, "config").unwrap_or("")),
        "lewis" => format!("\\ce{{{}}}", prop_str(node, "element").unwrap_or("O")),
        "char" => char_to_latex_node(node),
        "row" | "math" => serialize_sequence(obj.get("children").and_then(|v| v.as_array()).map(|a| a.as_slice()).unwrap_or(&[])),
        _ => String::new(),
    }
}

fn collapse_whitespace(s: &str) -> String {
    let mut out = String::new();
    let mut prev_space = false;
    for ch in s.chars() {
        if ch.is_whitespace() {
            if !prev_space {
                out.push(' ');
            }
            prev_space = true;
        } else {
            out.push(ch);
            prev_space = false;
        }
    }
    out.trim().to_string()
}

/// Serialize an AST document or node to LaTeX.
pub fn to_latex(value: &Value) -> String {
    let raw = match value {
        Value::Array(items) => serialize_sequence(items),
        Value::Object(map) => match map.get("type").and_then(|v| v.as_str()) {
            Some("math") => serialize_sequence(
                map.get("children").and_then(|v| v.as_array()).map(|a| a.as_slice()).unwrap_or(&[]),
            ),
            _ => serialize_node(value),
        },
        _ => String::new(),
    };
    collapse_whitespace(&raw)
}
