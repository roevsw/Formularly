//! OMML (Office Math Markup Language) to Formularly AST conversion.
//!
//! The parser reads `m:oMath` / `m:oMathPara` trees and produces the same
//! JSON node shapes as the editor's OMML importer, including:
//!
//! * operator bodies split at top-level relations so `= ...` stays outside
//!   an integral or sum body;
//! * upright runs such as `det` collapsed into one function atom;
//! * chemical formulas and reactions wrapped in `chem-equation` /
//!   `chem-formula` templates.

use roxmltree::{Document, Node};
use serde_json::{json, Value};

use crate::ast::*;
use crate::chem::wrap_chemistry;
use crate::error::ConvertError;

pub const M_NS: &str = "http://schemas.openxmlformats.org/officeDocument/2006/math";
pub const W_NS: &str = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";

const NARY_STOP_RELATIONS: &str = "=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺,;";

const FUNCTION_NAMES: &[&str] = &[
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "arccot", "arcsec",
    "arccsc", "sinh", "cosh", "tanh", "coth", "sech", "csch", "arsinh", "arcosh", "artanh",
    "log", "ln", "lg", "exp", "det", "dim", "ker", "deg", "gcd", "hom", "arg", "Pr", "tr",
    "sgn", "mod", "Re", "Im", "diag", "span", "rank", "trace", "lim", "max", "min", "sup", "inf",
    "limsup", "liminf",
];

fn local<'a, 'i>(node: Node<'a, 'i>) -> &'a str {
    node.tag_name().name()
}

fn child_el<'a, 'i>(node: Node<'a, 'i>, name: &str) -> Option<Node<'a, 'i>> {
    node.children()
        .find(|c| c.is_element() && local(*c) == name)
}

fn child_by_ns<'a, 'i>(node: Node<'a, 'i>, ns: &str, name: &str) -> Option<Node<'a, 'i>> {
    node.children().find(|c| {
        c.is_element() && local(*c) == name && c.tag_name().namespace() == Some(ns)
    })
}

fn child_els<'a, 'i>(node: Node<'a, 'i>, name: &str) -> Vec<Node<'a, 'i>> {
    node.children()
        .filter(|c| c.is_element() && local(*c) == name)
        .collect()
}

fn attr_local<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    node.attributes()
        .find(|a| a.name() == name)
        .map(|a| a.value())
}

fn val_opt<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    child_el(node, name).and_then(|c| attr_local(c, "val"))
}


fn text_content(node: Node<'_, '_>) -> String {
    node.descendants()
        .filter(|n| n.is_text())
        .filter_map(|n| n.text())
        .collect::<String>()
}

fn seq_from(node: Node<'_, '_>, name: &str) -> Vec<Value> {
    match child_el(node, name) {
        Some(c) => parse_children(c),
        None => Vec::new(),
    }
}

fn parse_children(node: Node<'_, '_>) -> Vec<Value> {
    let mut out = Vec::new();
    for c in node.children().filter(|c| c.is_element()) {
        out.extend(parse_el(c));
    }
    out
}

fn is_big_op_text(text: &str) -> bool {
    text.chars().count() == 1 && text.chars().next().map(is_big_op).unwrap_or(false)
}

/// Split a sequence at the first top-level relation or punctuation node.
pub fn split_operator_body(nodes: Vec<Value>) -> (Vec<Value>, Vec<Value>) {
    let mut cut = None;
    for (i, n) in nodes.iter().enumerate() {
        if n.get("type").and_then(|v| v.as_str()) == Some("char") {
            let value = n.get("value").and_then(|v| v.as_str()).unwrap_or("");
            let role = n.get("role").and_then(|v| v.as_str()).unwrap_or("");
            let is_stop = role == "relation"
                || value.chars().any(|c| NARY_STOP_RELATIONS.contains(c));
            if is_stop {
                cut = Some(i);
                break;
            }
        }
    }
    match cut {
        None => (nodes, Vec::new()),
        Some(0) => (Vec::new(), nodes),
        Some(i) => {
            let mut rest = nodes;
            let body = rest.drain(..i).collect();
            (body, rest)
        }
    }
}

fn split_run_text(text: &str, nor: bool, sty: Option<&str>, scr: Option<&str>, color: Option<&str>) -> Vec<Value> {
    if nor {
        let mut node = text_node(text, "text");
        if let Some(c) = color {
            if let Some(obj) = node.as_object_mut() {
                obj.insert("color".to_string(), Value::String(c.to_string()));
            }
        }
        return vec![node];
    }
    let mut out = Vec::new();
    for ch in text.chars() {
        if ch == ' ' {
            out.push(space_node("custom", Some(0.25)));
            continue;
        }
        let mut role: Option<&str> = None;
        match sty {
            Some("p") => {
                if ch.is_ascii_digit() {
                    role = Some("number");
                } else if ch.is_alphabetic() {
                    role = Some("function");
                }
            }
            Some("b") => role = Some("vector"),
            Some("bi") => role = Some("tensor"),
            _ => {}
        }
        if role.is_none() {
            match scr {
                Some("double-struck") => role = Some("blackboard"),
                Some("fraktur") => role = Some("fraktur"),
                Some("script") => role = Some("script"),
                Some("monospace") => role = Some("mono"),
                Some("sans-serif") => role = Some("sans"),
                _ => {}
            }
        }
        let s = ch.to_string();
        let mut node = char_node_with(&s, role, None, color);
        // classify_role already filled the role when none was selected.
        if let Some(obj) = node.as_object_mut() {
            if obj.get("role").is_none() {
                obj.insert("role".to_string(), Value::String(classify_role(&s).to_string()));
            }
        }
        out.push(node);
    }
    out
}

fn parse_run(el: Node<'_, '_>) -> Vec<Value> {
    let Some(t) = child_el(el, "t") else {
        return Vec::new();
    };
    let text = text_content(t);
    if text.is_empty() {
        return Vec::new();
    }
    let rpr = child_by_ns(el, M_NS, "rPr").or_else(|| child_el(el, "rPr"));
    let nor = rpr.and_then(|r| child_el(r, "nor")).is_some();
    let sty = rpr.and_then(|r| val_opt(r, "sty")).map(|s| s.to_string());
    let scr = rpr.and_then(|r| val_opt(r, "scr")).map(|s| s.to_string());
    let mut color: Option<String> = None;
    if let Some(wrpr) = child_by_ns(el, W_NS, "rPr") {
        for c in wrpr.children().filter(|c| c.is_element()) {
            if local(c) == "color" {
                if let Some(v) = attr_local(c, "val") {
                    color = Some(v.to_string());
                }
            }
        }
    }
    split_run_text(&text, nor, sty.as_deref(), scr.as_deref(), color.as_deref())
}

fn parse_delimited(el: Node<'_, '_>) -> Vec<Value> {
    let dpr = child_el(el, "dPr");
    let beg = match dpr {
        Some(d) => val_opt(d, "begChr").unwrap_or("(").to_string(),
        None => "(".to_string(),
    };
    let end = match dpr {
        Some(d) => val_opt(d, "endChr").unwrap_or(")").to_string(),
        None => ")".to_string(),
    };
    let sep = match dpr {
        Some(d) => val_opt(d, "sepChr").unwrap_or("|").to_string(),
        None => "|".to_string(),
    };
    let mut segs: Vec<Vec<Value>> = child_els(el, "e").into_iter().map(parse_children).collect();
    if segs.is_empty() {
        segs.push(Vec::new());
    }
    if segs.len() == 1 {
        let seg = segs[0].clone();
        if seg.len() == 1 {
            let node = &seg[0];
            let ty = node.get("type").and_then(|v| v.as_str());
            let stacked = ty == Some("lines") || ty == Some("pile")
                || (ty == Some("template") && node.get("template").and_then(|v| v.as_str()) == Some("pile"));
            if stacked {
                let rows: Vec<Vec<Value>> = node
                    .get("lines")
                    .or_else(|| node.get("rows"))
                    .and_then(|v| v.as_array())
                    .map(|arr| {
                        arr.iter()
                            .map(|r| r.as_array().cloned().unwrap_or_default())
                            .collect()
                    })
                    .unwrap_or_default();
                return vec![template_node("cases", rows, json!({"left": beg, "right": end}))];
            }
        }
        return vec![template_node(
            "fence",
            vec![seg],
            json!({"left": beg, "right": end}),
        )];
    }
    vec![template_node(
        "fence",
        segs,
        json!({"left": beg, "right": end, "middle": sep}),
    )]
}

fn parse_matrix(el: Node<'_, '_>) -> Vec<Value> {
    let rows_nodes = child_els(el, "mr");
    let mut rows: Vec<Vec<Vec<Value>>> = Vec::new();
    for mr in rows_nodes {
        let cells: Vec<Vec<Value>> = child_els(mr, "e").into_iter().map(parse_children).collect();
        rows.push(cells);
    }
    let max_cols = rows.iter().map(|r| r.len()).max().unwrap_or(0).max(1);
    for row in &mut rows {
        while row.len() < max_cols {
            row.push(Vec::new());
        }
    }
    if rows.is_empty() {
        rows.push(vec![Vec::new()]);
    }
    let mut col_aligns: Vec<String> = Vec::new();
    if let Some(mpr) = child_el(el, "mPr") {
        if let Some(mcs) = child_el(mpr, "mcs") {
            for mc in child_els(mcs, "mc") {
                let mcpr = child_el(mc, "mcPr");
                let count = mcpr
                    .and_then(|p| val_opt(p, "count"))
                    .and_then(|s| s.parse::<usize>().ok())
                    .unwrap_or(1);
                let jc = mcpr.and_then(|p| val_opt(p, "mcJc")).unwrap_or("center");
                let a = match jc {
                    "left" => "l",
                    "right" => "r",
                    _ => "c",
                };
                for _ in 0..count {
                    col_aligns.push(a.to_string());
                }
            }
        }
    }
    let align = col_aligns.first().cloned().unwrap_or_else(|| "c".to_string());
    vec![matrix_node(
        rows,
        json!({"fence": Value::Null, "align": align, "colAligns": col_aligns}),
    )]
}

fn omml_char_value(node: &Value) -> Option<&str> {
    if node.get("type").and_then(|v| v.as_str()) != Some("char") {
        return None;
    }
    node.get("value").and_then(|v| v.as_str())
}

fn omml_is_space(node: &Value) -> bool {
    node.get("type").and_then(|v| v.as_str()) == Some("space")
}

fn omml_is_relation(node: &Value) -> bool {
    let Some(value) = omml_char_value(node) else {
        return false;
    };
    let role = node.get("role").and_then(|v| v.as_str()).unwrap_or("");
    role == "relation"
        || "=<>≤≥≠≈≡∼≃≅∝≪≫∈∉∋⊢⊨∣∥⊥→←↔⇒⇐⇔↦⟶⟵⟷⟹⟸⟺⇌⇄⇋⇆↼⇀↽⇁↕".contains(value)
}

fn parse_eq_arr(el: Node<'_, '_>) -> Vec<Value> {
    let raw_rows: Vec<Vec<Value>> = child_els(el, "e").into_iter().map(parse_children).collect();
    let valign = child_el(el, "eqArrPr")
        .and_then(|pr| val_opt(pr, "baseJc"))
        .map(|v| match v {
            "top" | "t" => "top",
            "bottom" | "b" => "bottom",
            _ => "center",
        })
        .unwrap_or("center");
    let mut rows: Vec<Vec<Value>> = Vec::new();
    let mut saw_relation = false;
    let mut saw_dot = false;
    let mut saw_left = false;
    let mut saw_right = false;
    for raw in raw_rows {
        let mut row = Vec::new();
        for (i, node) in raw.iter().enumerate() {
            let is_mark = omml_char_value(node) == Some("&")
                || node.get("props").and_then(|p| p.get("alignMark")).and_then(|v| v.as_bool()).unwrap_or(false);
            if is_mark {
                let next = raw[i + 1..].iter().find(|n| !omml_is_space(n));
                let prev = raw[..i].iter().rev().find(|n| !omml_is_space(n));
                match next {
                    None => saw_right = true,
                    Some(n) => {
                        if omml_is_relation(n) {
                            saw_relation = true;
                        } else if omml_char_value(n) == Some(".") {
                            saw_dot = true;
                        } else if prev.is_none() {
                            saw_left = true;
                        }
                    }
                }
                continue;
            }
            row.push(node.clone());
        }
        rows.push(row);
    }
    let align = if saw_relation {
        "at="
    } else if saw_dot {
        "at."
    } else if saw_right {
        "right"
    } else if saw_left {
        "left"
    } else {
        "center"
    };
    if rows.is_empty() {
        rows.push(Vec::new());
    }
    let lines: Vec<Value> = rows.into_iter().map(Value::Array).collect();
    vec![json!({
        "type": "lines",
        "lines": lines,
        "align": align,
        "valign": valign,
        "props": {},
    })]
}

fn parse_accent(el: Node<'_, '_>) -> Vec<Value> {
    let ap = child_el(el, "accPr");
    let chr = ap.and_then(|p| val_opt(p, "chr")).unwrap_or("^");
    let kind = match chr {
        "˙" => "dot",
        "¨" => "ddot",
        "⃛" => "dddot",
        "^" | "ˆ" => "hat",
        "~" | "˜" => "tilde",
        "¯" => "bar",
        "→" => "overrightarrow",
        "←" => "overleftarrow",
        "↔" => "overleftrightarrow",
        "ˇ" => "check",
        "˘" => "breve",
        "˚" => "ring",
        "/" => "not",
        _ => "hat",
    };
    vec![template_node(
        "accent",
        vec![seq_from(el, "e")],
        json!({"kind": kind}),
    )]
}

fn parse_bar(el: Node<'_, '_>) -> Vec<Value> {
    let bp = child_el(el, "barPr");
    let pos = bp.and_then(|p| val_opt(p, "pos")).unwrap_or("top");
    let kind = if pos == "bot" { "underline" } else { "overline" };
    vec![template_node(
        "overunder",
        vec![seq_from(el, "e")],
        json!({"kind": kind}),
    )]
}

fn parse_group_chr(el: Node<'_, '_>) -> Vec<Value> {
    let gp = child_el(el, "groupChrPr");
    let chr = gp.and_then(|p| val_opt(p, "chr")).unwrap_or("⏞");
    let pos = gp.and_then(|p| val_opt(p, "pos")).unwrap_or("top");
    let mut kind = if pos == "bot" { "underbrace" } else { "overbrace" };
    if chr == "→" {
        kind = if pos == "bot" { "underarrow" } else { "overarrow" };
    } else if chr == "←" {
        kind = if pos == "bot" { "underleftarrow" } else { "overleftarrow" };
    }
    vec![template_node(
        "overunder",
        vec![seq_from(el, "e")],
        json!({"kind": kind}),
    )]
}

fn parse_limit(el: Node<'_, '_>, is_over: bool) -> Vec<Value> {
    let base = seq_from(el, "e");
    let lim = seq_from(el, "lim");
    let base_text = to_plain_text(&Value::Array(base.clone())).trim().to_string();
    if is_big_op_text(&base_text) || matches!(base_text.as_str(), "lim" | "max" | "min" | "sup" | "inf") {
        let integral = base_text.chars().any(|c| "∫∬∭∮∯∰".contains(c));
        let operator_text = !is_big_op_text(&base_text);
        let (sub, sup) = if is_over {
            (Vec::new(), lim)
        } else {
            (lim, Vec::new())
        };
        return vec![template_node(
            "nary",
            vec![Vec::new(), sub, sup, Vec::new(), Vec::new()],
            json!({"op": base_text, "limits": "abovebelow", "operatorText": operator_text, "integral": integral}),
        )];
    }
    let arrow_chars: Vec<String> = base
        .iter()
        .filter_map(|n| {
            if n.get("type").and_then(|v| v.as_str()) == Some("char") {
                n.get("value").and_then(|v| v.as_str()).map(|s| s.to_string())
            } else {
                None
            }
        })
        .collect();
    let joined: String = arrow_chars.concat();
    let arrow_found = arrow_chars
        .iter()
        .any(|s| s.chars().any(|c| "→←↔⇒⇐⇔⇌⟶".contains(c)));
    if arrow_found {
        let kind = [
            ("rightarrow", "→"),
            ("leftarrow", "←"),
            ("leftrightarrow", "↔"),
            ("Rightarrow", "⇒"),
            ("Leftarrow", "⇐"),
            ("Leftrightarrow", "⇔"),
            ("mapsto", "↦"),
            ("equilibrium", "⇌"),
            ("longrightarrow", "⟶"),
        ]
        .iter()
        .find(|(_, v)| *v == joined)
        .map(|(k, _)| *k)
        .unwrap_or("rightarrow");
        let (above, below) = if is_over {
            (lim, Vec::new())
        } else {
            (Vec::new(), lim)
        };
        return vec![arrow_node(kind, above, below)];
    }
    if base.len() == 1
        && base[0].get("type").and_then(|v| v.as_str()) == Some("template")
        && base[0].get("template").and_then(|v| v.as_str()) == Some("overunder")
    {
        let mut node = base[0].clone();
        if let Some(obj) = node.as_object_mut() {
            let slots = obj
                .entry("slots".to_string())
                .or_insert_with(|| Value::Array(Vec::new()));
            if let Some(arr) = slots.as_array_mut() {
                while arr.len() < 2 {
                    arr.push(Value::Array(Vec::new()));
                }
                arr[1] = Value::Array(lim);
            } else {
                *slots = json!([[], lim]);
            }
        }
        return vec![node];
    }
    vec![template_node(
        "overunder",
        vec![base, lim],
        json!({"kind": if is_over { "overset" } else { "underset" }}),
    )]
}

fn parse_func(el: Node<'_, '_>) -> Vec<Value> {
    let fname = child_el(el, "fName");
    let body = seq_from(el, "e");
    if let Some(fname) = fname {
        let name_nodes = parse_children(fname);
        if name_nodes.len() == 1
            && name_nodes[0].get("type").and_then(|v| v.as_str()) == Some("template")
            && name_nodes[0].get("template").and_then(|v| v.as_str()) == Some("nary")
        {
            let (inner, rest) = split_operator_body(body);
            let mut node = name_nodes[0].clone();
            if let Some(obj) = node.as_object_mut() {
                if let Some(slots) = obj.get_mut("slots").and_then(|s| s.as_array_mut()) {
                    if slots.is_empty() {
                        slots.push(Value::Array(inner));
                    } else {
                        slots[0] = Value::Array(inner);
                    }
                }
            }
            let mut out = vec![node];
            out.extend(rest);
            return out;
        }
        let mut out = name_nodes;
        out.extend(body);
        return out;
    }
    body
}

fn parse_nary(el: Node<'_, '_>) -> Vec<Value> {
    let npr = child_el(el, "naryPr");
    let op = npr
        .and_then(|p| val_opt(p, "chr"))
        .filter(|s| !s.is_empty())
        .unwrap_or("∫")
        .to_string();
    let loc = npr.and_then(|p| val_opt(p, "limLoc")).unwrap_or("subSup");
    let sub = seq_from(el, "sub");
    let sup = seq_from(el, "sup");
    let (body, rest) = split_operator_body(seq_from(el, "e"));
    let integral = op.chars().any(|c| "∫∬∭∮∯∰".contains(c));
    let limits = if loc == "undOvr" { "abovebelow" } else { "scripts" };
    let mut out = vec![template_node(
        "nary",
        vec![body, sub, sup, Vec::new(), Vec::new()],
        json!({"op": op, "limits": limits, "integral": integral}),
    )];
    out.extend(rest);
    out
}

fn parse_el(el: Node<'_, '_>) -> Vec<Value> {
    let name = local(el);
    match name {
        "oMath" | "oMathPara" => parse_children(el),
        "r" => parse_run(el),
        "f" => {
            let fpr = child_el(el, "fPr");
            let typ = fpr.and_then(|p| val_opt(p, "type")).unwrap_or("bar");
            let num = seq_from(el, "num");
            let den = seq_from(el, "den");
            if typ == "noBar" {
                return vec![template_node("binom", vec![num, den], json!({}))];
            }
            let variant = match typ {
                "skw" => "beveled",
                "lin" => "slash",
                _ => "bar",
            };
            vec![template_node(
                "frac",
                vec![num, den],
                json!({"variant": variant}),
            )]
        }
        "rad" => {
            let radpr = child_el(el, "radPr");
            let hide = radpr.and_then(|p| val_opt(p, "degHide")).unwrap_or("0");
            let deg = seq_from(el, "deg");
            let body = seq_from(el, "e");
            if hide == "1" || hide == "true" || deg.is_empty() {
                vec![template_node("root", vec![body], json!({"index": false}))]
            } else {
                vec![template_node("root", vec![body, deg], json!({"index": true}))]
            }
        }
        "sSup" | "sSub" | "sSubSup" => {
            let base = seq_from(el, "e");
            let sub = if name == "sSup" { Vec::new() } else { seq_from(el, "sub") };
            let sup = if name == "sSub" { Vec::new() } else { seq_from(el, "sup") };
            let has_sub = !sub.is_empty();
            let has_sup = !sup.is_empty();
            vec![template_node(
                "scripts",
                vec![base, sub, sup],
                json!({"hasSub": has_sub, "hasSup": has_sup}),
            )]
        }
        "sPre" => {
            let sub = seq_from(el, "sub");
            let sup = seq_from(el, "sup");
            let base = seq_from(el, "e");
            let has_sub = !sub.is_empty();
            let has_sup = !sup.is_empty();
            vec![template_node(
                "scripts",
                vec![base, sub, sup],
                json!({"pre": true, "hasSub": has_sub, "hasSup": has_sup}),
            )]
        }
        "nary" => parse_nary(el),
        "d" => parse_delimited(el),
        "m" => parse_matrix(el),
        "eqArr" => parse_eq_arr(el),
        "acc" => parse_accent(el),
        "bar" => parse_bar(el),
        "groupChr" => parse_group_chr(el),
        "limLow" => parse_limit(el, false),
        "limUpp" => parse_limit(el, true),
        "func" => parse_func(el),
        "borderBox" | "box" => {
            let body = seq_from(el, "e");
            vec![box_node(body, json!({"shape": "rect"}))]
        }
        "phant" => {
            let ppr = child_el(el, "phantPr");
            let show = ppr.and_then(|p| val_opt(p, "show")).unwrap_or("1");
            let body = seq_from(el, "e");
            if show == "0" {
                vec![template_node("phantom", vec![body], json!({}))]
            } else {
                body
            }
        }
        "rPr" | "ctrlPr" | "oMathParaPr" | "sSupPr" | "sSubPr" | "sSubSupPr" | "sPrePr"
        | "fPr" | "radPr" | "naryPr" | "dPr" | "mPr" | "eqArrPr" | "accPr" | "barPr"
        | "groupChrPr" | "funcPr" | "borderBoxPr" | "phantPr" => Vec::new(),
        _ => parse_children(el),
    }
}

fn is_fn_char(node: &Value) -> bool {
    if node.get("type").and_then(|v| v.as_str()) != Some("char") {
        return false;
    }
    if node.get("role").and_then(|v| v.as_str()) != Some("function") {
        return false;
    }
    match node.get("value").and_then(|v| v.as_str()) {
        Some(v) => v.chars().count() == 1 && v.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false),
        None => false,
    }
}

fn map_children_collapse(mut node: Value) -> Value {
    let Some(obj) = node.as_object_mut() else {
        return node;
    };
    if let Some(Value::Array(slots)) = obj.get("slots").cloned() {
        let mapped: Vec<Value> = slots
            .into_iter()
            .map(|s| Value::Array(collapse_function_runs(s.as_array().cloned().unwrap_or_default())))
            .collect();
        obj.insert("slots".to_string(), Value::Array(mapped));
    }
    if let Some(Value::Array(children)) = obj.get("children").cloned() {
        obj.insert(
            "children".to_string(),
            Value::Array(collapse_function_runs(children)),
        );
    }
    if let Some(Value::Array(rows)) = obj.get("rows").cloned() {
        let mapped: Vec<Value> = rows
            .into_iter()
            .map(|r| {
                if let Some(arr) = r.as_array() {
                    Value::Array(collapse_function_runs(arr.clone()))
                } else if let Some(rmap) = r.as_object() {
                    let mut rmap = rmap.clone();
                    if let Some(cells) = rmap.get("cells").and_then(|c| c.as_array()).cloned() {
                        let cells: Vec<Value> = cells
                            .into_iter()
                            .map(|c| Value::Array(collapse_function_runs(c.as_array().cloned().unwrap_or_default())))
                            .collect();
                        rmap.insert("cells".to_string(), Value::Array(cells));
                    }
                    Value::Object(rmap)
                } else {
                    r
                }
            })
            .collect();
        obj.insert("rows".to_string(), Value::Array(mapped));
    }
    node
}

/// Collapse runs of upright letters that spell a function name into one atom.
pub fn collapse_function_runs(nodes: Vec<Value>) -> Vec<Value> {
    let mut out = Vec::new();
    let mut i = 0usize;
    while i < nodes.len() {
        if is_fn_char(&nodes[i]) {
            let mut j = i;
            let mut word = String::new();
            while j < nodes.len() && is_fn_char(&nodes[j]) {
                word.push_str(nodes[j].get("value").and_then(|v| v.as_str()).unwrap_or(""));
                j += 1;
            }
            if word.chars().count() > 1 && FUNCTION_NAMES.contains(&word.as_str()) {
                out.push(text_node(&word, "function"));
                i = j;
                continue;
            }
        }
        out.push(map_children_collapse(nodes[i].clone()));
        i += 1;
    }
    out
}

/// Parse one OMML equation into AST children and a display flag.
pub fn omml_xml_to_ast_children(xml: &str) -> Result<(Vec<Value>, bool), ConvertError> {
    let doc = Document::parse(xml).map_err(|e| ConvertError::new(format!("invalid OMML XML: {}", e)))?;
    let root = doc.root_element();
    let root_local = local(root);
    let (math_root, display) = if root_local == "oMathPara" {
        (root, true)
    } else if root_local == "oMath" {
        (root, false)
    } else {
        if let Some(n) = root
            .descendants()
            .find(|n| n.is_element() && local(*n) == "oMathPara")
        {
            (n, true)
        } else if let Some(n) = root
            .descendants()
            .find(|n| n.is_element() && local(*n) == "oMath")
        {
            (n, false)
        } else {
            return Err(ConvertError::new("no m:oMath or m:oMathPara element found"));
        }
    };
    let mut nodes = parse_el(math_root);
    nodes = collapse_function_runs(nodes);
    nodes = wrap_chemistry(nodes);
    Ok((nodes, display))
}
