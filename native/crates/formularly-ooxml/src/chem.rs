//! Chemistry recognition and canonical `\ce{...}` payloads.
//!
//! Word stores chemical equations as ordinary runs: upright element symbols,
//! subscripts/superscripts, `+` separators and arrows with condition text.
//! When such a sequence is converted to a Formularly equation it becomes a
//! `chem-equation` / `chem-formula` template so the LaTeX writer produces
//! `\ce{...}` again instead of plain mathematics.

use serde_json::{json, Value};

use crate::ast::*;

pub const ELEMENT_SYMBOLS: &[&str] = &[
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S",
    "Cl", "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga",
    "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd",
    "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm",
    "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu", "Hf", "Ta", "W", "Re", "Os",
    "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th", "Pa",
    "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr", "Rf", "Db", "Sg",
    "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
];

pub fn is_element(symbol: &str) -> bool {
    ELEMENT_SYMBOLS.contains(&symbol)
}

const ARROW_TOKENS: &[&str] = &["<=>", "<-->", "<->", "<--", "-->", "<=", "=>", "->", "<-"];
const CHEM_ARROW_MAP: &[(&str, &str)] = &[
    ("rightarrow", "->"),
    ("leftarrow", "<-"),
    ("leftrightarrow", "<->"),
    ("equilibrium", "<=>"),
    ("Rightarrow", "=>"),
    ("Leftarrow", "<="),
    ("Leftrightarrow", "<->"),
    ("longrightarrow", "-->"),
    ("longleftarrow", "<--"),
    ("longleftrightarrow", "<-->"),
];

fn chem_arrow_sym(kind: &str) -> Option<&'static str> {
    CHEM_ARROW_MAP.iter().find(|(k, _)| *k == kind).map(|(_, s)| *s)
}

fn chem_arrow_kind(sym: &str) -> Option<&'static str> {
    CHEM_ARROW_MAP.iter().find(|(_, s)| *s == sym).map(|(k, _)| *k)
}

fn plain_of(nodes: &[Value]) -> String {
    let text = nodes.iter().map(to_plain_text).collect::<String>();
    text.split_whitespace().collect::<Vec<_>>().join(" ")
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

struct ChemState {
    invalid: bool,
}

fn chem_serialize(nodes: &[Value], state: &mut ChemState) -> Option<String> {
    let mut out = String::new();
    for n in nodes {
        let Some(obj) = n.as_object() else { continue };
        let ty = obj.get("type").and_then(|v| v.as_str()).unwrap_or("");
        match ty {
            "char" => {
                let v = obj.get("value").and_then(|v| v.as_str()).unwrap_or("");
                if v == " " || v == "\u{00a0}" || v == "\u{2009}" || v == "\u{2003}" {
                    out.push(' ');
                } else if v == "−" || v == "–" {
                    out.push('-');
                } else if v == "·" || v == "⋅" || v == "•" {
                    out.push('·');
                } else if v.contains('=') || v.contains('<') || v.contains('>') {
                    state.invalid = true;
                    return None;
                } else {
                    out.push_str(v);
                }
            }
            "text" => out.push_str(obj.get("text").and_then(|v| v.as_str()).unwrap_or("")),
            "space" => out.push(' '),
            "row" => {
                let children = obj.get("children").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                let s = chem_serialize(&children, state)?;
                out.push_str(&s);
            }
            "template" => {
                let t = obj.get("template").and_then(|v| v.as_str()).unwrap_or("");
                let slots = slots_of(n);
                let props = obj.get("props").cloned().unwrap_or(json!({}));
                match t {
                    "scripts" => {
                        let base = chem_serialize(slot(&slots, 0), state)?;
                        let sub = chem_serialize(slot(&slots, 1), state)?;
                        let sup = chem_serialize(slot(&slots, 2), state)?;
                        let pre = props.get("pre").and_then(|v| v.as_bool()).unwrap_or(false);
                        if pre {
                            if !sup.is_empty() {
                                out.push_str(&format!("^{{{}}}", sup));
                            }
                            if !sub.is_empty() {
                                out.push_str(&format!("_{{{}}}", sub));
                            }
                            out.push_str(&base);
                        } else {
                            out.push_str(&base);
                            if !sub.is_empty() {
                                out.push_str(&format!("_{{{}}}", sub));
                            }
                            if !sup.is_empty() {
                                out.push_str(&format!("^{{{}}}", sup));
                            }
                        }
                    }
                    "arrow" => {
                        let kind = props.get("kind").and_then(|v| v.as_str()).unwrap_or("rightarrow");
                        let Some(sym) = chem_arrow_sym(kind) else {
                            state.invalid = true;
                            return None;
                        };
                        let above = plain_of(slot(&slots, 0));
                        let below = plain_of(slot(&slots, 1));
                        out.push(' ');
                        out.push_str(sym);
                        if !above.is_empty() {
                            out.push_str(&format!("[{}]", above));
                        }
                        if !below.is_empty() {
                            out.push_str(&format!("[{}]", below));
                        }
                        out.push(' ');
                    }
                    "overunder" => {
                        let base_text = plain_of(slot(&slots, 0));
                        let kind = props.get("kind").and_then(|v| v.as_str()).unwrap_or("");
                        let sym = match base_text.as_str() {
                            "→" => Some("->"),
                            "←" => Some("<-"),
                            "↔" => Some("<->"),
                            "⇌" => Some("<=>"),
                            "⟶" => Some("-->"),
                            "⇒" => Some("=>"),
                            _ => None,
                        };
                        if let Some(sym) = sym {
                            if ["overset", "underset", "overarrow", "underarrow"].contains(&kind) {
                                let label = plain_of(slot(&slots, 1));
                                if kind == "underset" || kind == "underarrow" {
                                    out.push_str(&format!(" {}[][{}] ", sym, label));
                                } else {
                                    out.push_str(&format!(" {}[{}] ", sym, label));
                                }
                                continue;
                            }
                        }
                        state.invalid = true;
                        return None;
                    }
                    "fence" => {
                        let left = props.get("left").and_then(|v| v.as_str()).unwrap_or("(");
                        let right = props.get("right").and_then(|v| v.as_str()).unwrap_or(")");
                        if !"()[]{}".contains(left) || !"()[]{}".contains(right) || slots.len() > 1 {
                            state.invalid = true;
                            return None;
                        }
                        let inner = chem_serialize(slot(&slots, 0), state)?;
                        out.push_str(left);
                        out.push_str(&inner);
                        out.push_str(right);
                    }
                    _ => {
                        state.invalid = true;
                        return None;
                    }
                }
            }
            "arrow" => {
                let props = obj.get("props").cloned().unwrap_or(json!({}));
                let kind = props.get("kind").and_then(|v| v.as_str()).unwrap_or("rightarrow");
                let Some(sym) = chem_arrow_sym(kind) else {
                    state.invalid = true;
                    return None;
                };
                let slots = slots_of(n);
                let above = plain_of(slot(&slots, 0));
                let below = plain_of(slot(&slots, 1));
                out.push(' ');
                out.push_str(sym);
                if !above.is_empty() {
                    out.push_str(&format!("[{}]", above));
                }
                if !below.is_empty() {
                    out.push_str(&format!("[{}]", below));
                }
                out.push(' ');
            }
            "fence" => {
                let props = obj.get("props").cloned().unwrap_or(json!({}));
                let left = props.get("left").and_then(|v| v.as_str()).unwrap_or("(");
                let right = props.get("right").and_then(|v| v.as_str()).unwrap_or(")");
                let slots = slots_of(n);
                if !"()[]{}".contains(left) || !"()[]{}".contains(right) || slots.len() > 1 {
                    state.invalid = true;
                    return None;
                }
                let inner = chem_serialize(slot(&slots, 0), state)?;
                out.push_str(left);
                out.push_str(&inner);
                out.push_str(right);
            }
            _ => {
                state.invalid = true;
                return None;
            }
        }
    }
    Some(out)
}

fn split_top_level(text: &str, sep: char) -> Vec<String> {
    let chars: Vec<char> = text.chars().collect();
    let mut depth: i32 = 0;
    let mut start = 0usize;
    let mut parts = Vec::new();
    for (i, ch) in chars.iter().enumerate() {
        match ch {
            '{' | '[' | '(' => depth += 1,
            '}' | ']' | ')' => depth = (depth - 1).max(0),
            c if *c == sep && depth == 0 => {
                parts.push(chars[start..i].iter().collect());
                start = i + 1;
            }
            _ => {}
        }
    }
    parts.push(chars[start..].iter().collect());
    parts
}

fn validate_chem_species(raw: &str) -> bool {
    let s: String = raw.trim().to_string();
    if s.is_empty() {
        return false;
    }
    // Leading stoichiometric coefficient.
    let mut chars: Vec<char> = s.chars().collect();
    let mut lead = 0usize;
    while lead < chars.len() && chars[lead].is_ascii_digit() {
        lead += 1;
    }
    if lead > 0 && lead < chars.len() && chars[lead] == '.' {
        lead += 1;
        while lead < chars.len() && chars[lead].is_ascii_digit() {
            lead += 1;
        }
    }
    if lead > 0 {
        chars = chars[lead..].to_vec();
    }
    if chars.is_empty() {
        return false;
    }
    let mut i = 0usize;
    let mut elements = 0usize;
    let n = chars.len();
    while i < n {
        let ch = chars[i];
        if ch == '(' || ch == '[' {
            let close = if ch == '(' { ')' } else { ']' };
            let mut depth = 1i32;
            let mut j = i + 1;
            while j < n {
                if chars[j] == ch {
                    depth += 1;
                } else if chars[j] == close {
                    depth -= 1;
                    if depth == 0 {
                        break;
                    }
                }
                j += 1;
            }
            if depth != 0 {
                return false;
            }
            let inner: String = chars[i + 1..j].iter().collect();
            if !matches!(inner.as_str(), "s" | "l" | "g" | "aq") && !validate_chem_species(&inner) {
                return false;
            }
            i = j + 1;
            if i < n && chars[i] == '_' {
                i += 1;
                if i < n && chars[i] == '{' {
                    let mut end = i + 1;
                    while end < n && chars[end] != '}' {
                        end += 1;
                    }
                    if end >= n || !chars[i + 1..end].iter().all(|c| c.is_ascii_digit()) || end == i + 1 {
                        return false;
                    }
                    i = end + 1;
                } else {
                    while i < n && chars[i].is_ascii_digit() {
                        i += 1;
                    }
                }
            }
            continue;
        }
        if ch.is_ascii_uppercase() {
            let mut sym = ch.to_string();
            if i + 1 < n && chars[i + 1].is_ascii_lowercase() {
                let two: String = chars[i..i + 2].iter().collect();
                if is_element(&two) {
                    sym = two;
                    i += 1;
                }
            }
            if !is_element(&sym) {
                return false;
            }
            i += 1;
            elements += 1;
            if i < n && (chars[i] == '_' || chars[i] == '^') {
                let marker = chars[i];
                i += 1;
                if i < n && chars[i] == '{' {
                    let mut end = i + 1;
                    while end < n && chars[end] != '}' {
                        end += 1;
                    }
                    if end >= n || end == i + 1 {
                        return false;
                    }
                    let body: String = chars[i + 1..end].iter().collect();
                    let ok = if marker == '_' {
                        body.chars().all(|c| c.is_ascii_digit())
                    } else {
                        body.chars().all(|c| c.is_ascii_digit() || c == '+' || c == '-')
                    };
                    if !ok {
                        return false;
                    }
                    i = end + 1;
                } else if marker == '_' {
                    if i >= n || !chars[i].is_ascii_digit() {
                        return false;
                    }
                    while i < n && chars[i].is_ascii_digit() {
                        i += 1;
                    }
                } else {
                    if i >= n || !(chars[i].is_ascii_digit() || chars[i] == '+' || chars[i] == '-') {
                        return false;
                    }
                    while i < n && (chars[i].is_ascii_digit() || chars[i] == '+' || chars[i] == '-') {
                        i += 1;
                    }
                }
            }
            continue;
        }
        if ch.is_ascii_digit() {
            i += 1;
            continue;
        }
        if ch == '·' || ch == '.' {
            i += 1;
            if i < n && (chars[i] == '·' || chars[i] == '.') {
                i += 1;
            }
            continue;
        }
        if ch == '^' || ch == '_' {
            let marker = ch;
            i += 1;
            if i < n && chars[i] == '{' {
                let mut end = i + 1;
                while end < n && chars[end] != '}' {
                    end += 1;
                }
                if end >= n || end == i + 1 {
                    return false;
                }
                let body: String = chars[i + 1..end].iter().collect();
                let ok = if marker == '_' {
                    body.chars().all(|c| c.is_ascii_digit())
                } else {
                    body.chars().all(|c| c.is_ascii_digit() || c == '+' || c == '-')
                };
                if !ok {
                    return false;
                }
                i = end + 1;
            } else if marker == '^' {
                while i < n && (chars[i].is_ascii_digit() || chars[i] == '+' || chars[i] == '-') {
                    i += 1;
                }
            } else {
                while i < n && chars[i].is_ascii_digit() {
                    i += 1;
                }
            }
            continue;
        }
        if (ch == '+' || ch == '-') && i == n - 1 {
            i += 1;
            continue;
        }
        if ch == ' ' {
            i += 1;
            continue;
        }
        return false;
    }
    elements > 0
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ChemCheck {
    pub ok: bool,
    pub has_arrow: bool,
    pub has_plus: bool,
}

fn find_arrow(text: &str, from: usize) -> Option<(usize, usize, &'static str)> {
    let bytes = text.as_bytes();
    let mut best: Option<(usize, usize, &'static str)> = None;
    for tok in ARROW_TOKENS {
        if let Some(rel) = text[from..].find(tok) {
            let start = from + rel;
            if start < bytes.len() {
                let end = start + tok.len();
                match best {
                    None => best = Some((start, end, tok)),
                    Some((bs, be, _)) => {
                        if start < bs || (start == bs && end > be) {
                            best = Some((start, end, tok));
                        }
                    }
                }
            }
        }
    }
    best
}

fn validate_chem_text(text: &str) -> ChemCheck {
    let mut parts: Vec<(bool, String)> = Vec::new(); // (is_arrow, slice)
    let mut last = 0usize;
    let mut has_arrow = false;
    while let Some((start, mut end, tok)) = find_arrow(text, last) {
        parts.push((false, text[last..start].to_string()));
        // Skip up to two balanced bracket conditions after the arrow.
        let bytes = text.as_bytes();
        for _ in 0..2 {
            if end < bytes.len() && bytes[end] == b'[' {
                let mut depth = 0i32;
                let mut j = end;
                while j < bytes.len() {
                    if bytes[j] == b'[' {
                        depth += 1;
                    } else if bytes[j] == b']' {
                        depth -= 1;
                        if depth == 0 {
                            break;
                        }
                    }
                    j += 1;
                }
                if j >= bytes.len() {
                    return ChemCheck { ok: false, has_arrow, has_plus: false };
                }
                end = j + 1;
            } else {
                break;
            }
        }
        parts.push((true, tok.to_string()));
        last = end;
        has_arrow = true;
    }
    parts.push((false, text[last..].to_string()));

    let mut species = 0usize;
    let mut has_plus = false;
    for (is_arrow, slice) in &parts {
        if *is_arrow {
            continue;
        }
        let seg = slice.trim();
        if seg.is_empty() {
            if has_arrow {
                continue;
            }
            return ChemCheck { ok: false, has_arrow, has_plus };
        }
        if seg.contains('=') || seg.contains('<') || seg.contains('>') {
            return ChemCheck { ok: false, has_arrow, has_plus };
        }
        let items = split_top_level(seg, '+');
        if items.len() > 1 {
            has_plus = true;
        }
        for it in items {
            let t = it.trim();
            if t.is_empty() || !validate_chem_species(t) {
                return ChemCheck { ok: false, has_arrow, has_plus };
            }
            species += 1;
        }
    }
    if species == 0 || (has_arrow && species < 2) {
        return ChemCheck { ok: false, has_arrow, has_plus };
    }
    ChemCheck { ok: true, has_arrow, has_plus }
}

fn formula_content_nodes(text: &str, superscript: bool) -> Vec<Value> {
    let mut out = Vec::new();
    for ch in text.chars() {
        if ch.is_ascii_digit() {
            out.push(char_node(&ch.to_string(), Some("number")));
        } else if ch == '+' || ch == '-' {
            out.push(char_node(&if ch == '-' { "−" } else { "+" }, Some("chem")));
        } else if ch.is_alphabetic() {
            out.push(char_node(&ch.to_string(), Some(if superscript { "chem" } else { "chem" })));
        }
    }
    out
}

fn read_script_marker(chars: &[char], i: &mut usize, superscript: bool) -> Option<Vec<Value>> {
    // chars[*i] is the character just after '_' or '^'.
    let n = chars.len();
    if *i >= n {
        return Some(Vec::new());
    }
    if chars[*i] == '{' {
        let mut end = *i + 1;
        while end < n && chars[end] != '}' {
            end += 1;
        }
        if end >= n {
            return None;
        }
        let body: String = chars[*i + 1..end].iter().collect();
        *i = end + 1;
        return Some(formula_content_nodes(&body, superscript));
    }
    if superscript {
        let start = *i;
        while *i < n && (chars[*i].is_ascii_digit() || chars[*i] == '+' || chars[*i] == '-' || chars[*i] == '−') {
            *i += 1;
        }
        let body: String = chars[start..*i].iter().collect();
        Some(formula_content_nodes(&body, true))
    } else {
        let start = *i;
        while *i < n && chars[*i].is_ascii_digit() {
            *i += 1;
        }
        let body: String = chars[start..*i].iter().collect();
        Some(formula_content_nodes(&body, false))
    }
}

fn wrap_scripts(base: Vec<Value>, sub: Vec<Value>, sup: Vec<Value>) -> Value {
    let has_sub = !sub.is_empty();
    let has_sup = !sup.is_empty();
    if !has_sub && !has_sup {
        return base.into_iter().next().unwrap_or_else(|| text_node("", "text"));
    }
    template_node(
        "scripts",
        vec![base, sub, sup],
        json!({"hasSub": has_sub, "hasSup": has_sup}),
    )
}

/// Parse one chemical species into AST nodes (char/scripts/state groups).
pub fn parse_chem_formula_nodes(input: &str) -> Vec<Value> {
    let text = input.trim();
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut out: Vec<Value> = Vec::new();
    let mut i = 0usize;
    // Leading stoichiometric coefficient.
    while i < n && (chars[i].is_ascii_digit() || (chars[i] == '.' && i + 1 < n && chars[i + 1].is_ascii_digit())) {
        out.push(char_node(&chars[i].to_string(), Some("number")));
        i += 1;
    }
    while i < n {
        let ch = chars[i];
        if ch == ' ' {
            i += 1;
            continue;
        }
        if ch == '(' || ch == '[' {
            let close = if ch == '(' { ')' } else { ']' };
            let mut depth = 1i32;
            let mut j = i + 1;
            while j < n {
                if chars[j] == ch {
                    depth += 1;
                } else if chars[j] == close {
                    depth -= 1;
                    if depth == 0 {
                        break;
                    }
                }
                j += 1;
            }
            if depth != 0 {
                out.push(char_node(&ch.to_string(), None));
                i += 1;
                continue;
            }
            let inner: String = chars[i + 1..j].iter().collect();
            let mut base: Vec<Value> = Vec::new();
            base.push(char_node(&ch.to_string(), Some("open")));
            if matches!(inner.as_str(), "s" | "l" | "g" | "aq") {
                for c in inner.chars() {
                    base.push(char_node(&c.to_string(), Some("chem-state")));
                }
            } else {
                base.extend(parse_chem_formula_nodes(&inner));
            }
            base.push(char_node(&close.to_string(), Some("close")));
            i = j + 1;
            let mut sub: Vec<Value> = Vec::new();
            let mut sup: Vec<Value> = Vec::new();
            while i < n && (chars[i] == '_' || chars[i] == '^') {
                let marker = chars[i];
                i += 1;
                let Some(content) = read_script_marker(&chars, &mut i, marker == '^') else {
                    break;
                };
                if marker == '_' {
                    sub = content;
                } else {
                    sup = content;
                }
            }
            out.push(wrap_scripts(base, sub, sup));
            continue;
        }
        if ch.is_ascii_uppercase() {
            let mut sym = ch.to_string();
            if i + 1 < n && chars[i + 1].is_ascii_lowercase() {
                let two: String = chars[i..i + 2].iter().collect();
                if is_element(&two) {
                    sym = two;
                    i += 1;
                }
            }
            i += 1;
            let base = vec![char_node(&sym, Some("chem"))];
            let mut sub: Vec<Value> = Vec::new();
            let mut sup: Vec<Value> = Vec::new();
            while i < n && (chars[i] == '_' || chars[i] == '^') {
                let marker = chars[i];
                i += 1;
                let Some(content) = read_script_marker(&chars, &mut i, marker == '^') else {
                    break;
                };
                if marker == '_' {
                    sub = content;
                } else {
                    sup = content;
                }
            }
            out.push(wrap_scripts(base, sub, sup));
            continue;
        }
        if ch.is_ascii_digit() {
            out.push(char_node(&ch.to_string(), Some("number")));
            i += 1;
            continue;
        }
        if ch == '·' || ch == '.' {
            out.push(char_node("·", Some("symbol")));
            i += 1;
            continue;
        }
        out.push(char_node(&ch.to_string(), None));
        i += 1;
    }
    out
}

fn parse_condition(raw: &str) -> Vec<Value> {
    let text = raw.trim();
    if text.is_empty() {
        return Vec::new();
    }
    let mut out = Vec::new();
    for (idx, part) in text.split_whitespace().enumerate() {
        if idx > 0 {
            out.push(space_node("custom", Some(0.25)));
        }
        for ch in part.chars() {
            let role: Option<&str> = if ch.is_ascii_digit() { Some("number") } else if ch.is_alphabetic() { Some("symbol") } else { None };
            out.push(char_node(&ch.to_string(), role));
        }
    }
    out
}

/// Parse a chemical equation or sum of species into AST nodes.
pub fn parse_chem_equation_nodes(input: &str) -> Vec<Value> {
    let text = input.trim();
    let mut nodes: Vec<Value> = Vec::new();
    let mut last = 0usize;
    let mut found_arrow = false;
    while let Some((start, mut end, tok)) = find_arrow(text, last) {
        found_arrow = true;
        let before = text[last..start].trim();
        push_species_side(&mut nodes, before);
        let bytes = text.as_bytes();
        let mut above = String::new();
        let mut below = String::new();
        for slot_idx in 0..2 {
            if end < bytes.len() && bytes[end] == b'[' {
                let mut depth = 0i32;
                let mut j = end;
                while j < bytes.len() {
                    if bytes[j] == b'[' {
                        depth += 1;
                    } else if bytes[j] == b']' {
                        depth -= 1;
                        if depth == 0 {
                            break;
                        }
                    }
                    j += 1;
                }
                if j < bytes.len() {
                    if slot_idx == 0 {
                        above = text[end + 1..j].to_string();
                    } else {
                        below = text[end + 1..j].to_string();
                    }
                    end = j + 1;
                } else {
                    break;
                }
            } else {
                break;
            }
        }
        let kind = chem_arrow_kind(tok).unwrap_or("rightarrow");
        nodes.push(arrow_node(kind, parse_condition(&above), parse_condition(&below)));
        last = end;
    }
    let tail = text[last..].trim();
    if !tail.is_empty() || !found_arrow {
        push_species_side(&mut nodes, tail);
    }
    nodes
}

fn push_species_side(nodes: &mut Vec<Value>, text: &str) {
    let t = text.trim();
    if t.is_empty() {
        return;
    }
    let parts = split_top_level(t, '+');
    for (idx, part) in parts.iter().enumerate() {
        let p = part.trim();
        if p.is_empty() {
            continue;
        }
        if idx > 0 {
            nodes.push(char_node("+", Some("operator")));
        }
        nodes.extend(parse_chem_formula_nodes(p));
    }
}

/// Canonical mhchem serialisation of chemistry AST nodes.
pub fn chem_nodes_to_latex(nodes: &[Value]) -> String {
    fn ser(nodes: &[Value], in_script: bool) -> String {
        let mut out = String::new();
        for n in nodes {
            let Some(obj) = n.as_object() else { continue };
            let ty = obj.get("type").and_then(|v| v.as_str()).unwrap_or("");
            match ty {
                "char" => {
                    let v = obj.get("value").and_then(|v| v.as_str()).unwrap_or("");
                    let role = obj.get("role").and_then(|v| v.as_str()).unwrap_or("");
                    if v == "−" {
                        out.push('-');
                    } else if v == "+" && role == "operator" && !in_script {
                        out.push_str(" + ");
                    } else {
                        out.push_str(v);
                    }
                }
                "text" => out.push_str(obj.get("text").and_then(|v| v.as_str()).unwrap_or("")),
                "space" => out.push(' '),
                "row" => {
                    let children = obj.get("children").and_then(|v| v.as_array()).cloned().unwrap_or_default();
                    out.push_str(&ser(&children, in_script));
                }
                "template" => {
                    let t = obj.get("template").and_then(|v| v.as_str()).unwrap_or("");
                    let slots = slots_of(n);
                    let props = obj.get("props").cloned().unwrap_or(json!({}));
                    match t {
                        "scripts" => {
                            let base = ser(slot(&slots, 0), in_script);
                            let sub = ser(slot(&slots, 1), true);
                            let sup = ser(slot(&slots, 2), true);
                            if props.get("pre").and_then(|v| v.as_bool()).unwrap_or(false) {
                                if !sup.is_empty() {
                                    out.push_str(&format!("^{{{}}}", sup));
                                }
                                if !sub.is_empty() {
                                    out.push_str(&format!("_{{{}}}", sub));
                                }
                                out.push_str(&base);
                            } else {
                                out.push_str(&base);
                                if !sub.is_empty() {
                                    out.push_str(&format!("_{{{}}}", sub));
                                }
                                if !sup.is_empty() {
                                    out.push_str(&format!("^{{{}}}", sup));
                                }
                            }
                        }
                        "arrow" => {
                            let kind = props.get("kind").and_then(|v| v.as_str()).unwrap_or("rightarrow");
                            let sym = chem_arrow_sym(kind).unwrap_or("->");
                            let above = ser(slot(&slots, 0), true);
                            let below = ser(slot(&slots, 1), true);
                            out.push(' ');
                            out.push_str(sym);
                            if !above.is_empty() || !below.is_empty() {
                                out.push_str(&format!("[{}]", above));
                            }
                            if !below.is_empty() {
                                out.push_str(&format!("[{}]", below));
                            }
                            out.push(' ');
                        }
                        "chem-formula" | "chem-equation" => {
                            out.push_str(&ser(slot(&slots, 0), in_script));
                        }
                        _ => {
                            for s in &slots {
                                out.push_str(&ser(s, in_script));
                            }
                        }
                    }
                }
                "arrow" => {
                    let props = obj.get("props").cloned().unwrap_or(json!({}));
                    let kind = props.get("kind").and_then(|v| v.as_str()).unwrap_or("rightarrow");
                    let sym = chem_arrow_sym(kind).unwrap_or("->");
                    let slots = slots_of(n);
                    let above = ser(slot(&slots, 0), true);
                    let below = ser(slot(&slots, 1), true);
                    out.push(' ');
                    out.push_str(sym);
                    if !above.is_empty() || !below.is_empty() {
                        out.push_str(&format!("[{}]", above));
                    }
                    if !below.is_empty() {
                        out.push_str(&format!("[{}]", below));
                    }
                    out.push(' ');
                }
                _ => {}
            }
        }
        out
    }
    let raw = ser(nodes, false);
    raw.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Wrap a converted OMML sequence in a chemistry template when it reads as
/// a chemical formula or reaction.  Returns the sequence unchanged otherwise.
pub fn wrap_chemistry(nodes: Vec<Value>) -> Vec<Value> {
    if nodes.is_empty() {
        return nodes;
    }
    if nodes.iter().any(|n| {
        n.get("type").and_then(|v| v.as_str()) == Some("template")
            && matches!(n.get("template").and_then(|v| v.as_str()), Some("chem-equation") | Some("chem-formula"))
    }) {
        return nodes;
    }
    let mut state = ChemState { invalid: false };
    let Some(text) = chem_serialize(&nodes, &mut state) else {
        return nodes;
    };
    if state.invalid {
        return nodes;
    }
    let trimmed = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if trimmed.is_empty() {
        return nodes;
    }
    let check = validate_chem_text(&trimmed);
    if !check.ok {
        return nodes;
    }
    let letters: Vec<String> = {
        let mut out = Vec::new();
        let mut cur = String::new();
        for ch in trimmed.chars() {
            if ch.is_alphabetic() {
                cur.push(ch);
            } else if !cur.is_empty() {
                out.push(std::mem::take(&mut cur));
            }
        }
        if !cur.is_empty() {
            out.push(cur);
        }
        out
    };
    let upright = nodes.iter().all(|n| {
        let Some(obj) = n.as_object() else { return true };
        if obj.get("type").and_then(|v| v.as_str()) != Some("char") {
            return true;
        }
        let role = obj.get("role").and_then(|v| v.as_str()).unwrap_or("");
        !matches!(role, "variable" | "operator" | "relation")
    });
    let has_sub = trimmed.contains('_');
    let has_sup = trimmed.contains('^');
    let multi_element = letters.len() >= 2 && letters.iter().all(|w| is_element(w));
    let looks_chemical = check.has_arrow || check.has_plus || has_sub || has_sup || (multi_element && upright);
    if !looks_chemical {
        return nodes;
    }
    if !check.has_arrow && !upright && !check.has_plus {
        return nodes;
    }
    if check.has_arrow {
        let children = parse_chem_equation_nodes(&trimmed);
        return vec![template_node(
            "chem-equation",
            vec![children],
            json!({"source": trimmed}),
        )];
    }
    if check.has_plus {
        let children = parse_chem_equation_nodes(&trimmed);
        return vec![template_node(
            "chem-formula",
            vec![children],
            json!({"source": trimmed, "mode": "formula"}),
        )];
    }
    let children = parse_chem_formula_nodes(&trimmed);
    vec![template_node(
        "chem-formula",
        vec![children],
        json!({"source": trimmed, "mode": "formula"}),
    )]
}
