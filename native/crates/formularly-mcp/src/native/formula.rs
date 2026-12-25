//! Chemical formula parsing, display formatting and molar masses.

use crate::engine::ToolError;
use crate::native::data;
use std::collections::BTreeMap;

const SUB_DIGITS: [char; 10] = ['₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉'];
const SUP_DIGITS: [char; 10] = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹'];

/// A parsed chemical formula.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Formula {
    /// Element counts, multiplied through hydrates and coefficients.
    pub elements: BTreeMap<String, i64>,
    /// Net charge of the species (0 for neutral).
    pub charge: i32,
    /// Leading stoichiometric coefficient (1 when absent).
    pub coefficient: i64,
    /// Phase label without parentheses (`s`, `l`, `g`, `aq`).
    pub state: Option<String>,
    /// Formula text after Unicode normalisation, without coefficient/state.
    pub core: String,
}

impl Formula {
    pub fn total_atoms(&self) -> i64 {
        self.elements.values().sum()
    }
}

fn sup_to_ascii(c: char) -> Option<char> {
    match c {
        '⁰' => Some('0'), '¹' => Some('1'), '²' => Some('2'), '³' => Some('3'), '⁴' => Some('4'),
        '⁵' => Some('5'), '⁶' => Some('6'), '⁷' => Some('7'), '⁸' => Some('8'), '⁹' => Some('9'),
        '⁺' => Some('+'), '⁻' => Some('-'),
        _ => None,
    }
}

fn sub_to_ascii(c: char) -> Option<char> {
    SUB_DIGITS.iter().position(|d| *d == c).map(|i| char::from_digit(i as u32, 10).unwrap())
}

/// Convert Unicode subscripts/superscripts, minus signs and `^{...}` charge
/// braces to the plain formula syntax the parser reads.
pub fn normalize_formula_unicode(text: &str) -> String {
    let s = text.trim().replace(['−', '–', '—'], "-");
    let mut out = String::with_capacity(s.len());
    let chars: Vec<char> = s.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if let Some(_ascii) = sup_to_ascii(c) {
            // Collect the whole superscript run and prefix it with ^.
            let mut body = String::new();
            while i < chars.len() {
                if let Some(a) = sup_to_ascii(chars[i]) {
                    body.push(a);
                    i += 1;
                } else {
                    break;
                }
            }
            out.push('^');
            out.push_str(&body);
            continue;
        }
        if let Some(ascii) = sub_to_ascii(c) {
            out.push(ascii);
            i += 1;
            continue;
        }
        out.push(c);
        i += 1;
    }
    // ^{2+} / ^{2-} -> ^2+
    let mut cleaned = String::with_capacity(out.len());
    let oc: Vec<char> = out.chars().collect();
    let mut j = 0;
    while j < oc.len() {
        if oc[j] == '^' && j + 1 < oc.len() && oc[j + 1] == '{' {
            if let Some(close) = oc[j + 2..].iter().position(|c| *c == '}') {
                let body: String = oc[j + 2..j + 2 + close].iter().collect();
                if body.chars().all(|c| c.is_ascii_digit() || c == '+' || c == '-') && !body.is_empty() {
                    cleaned.push('^');
                    cleaned.push_str(&body);
                    j = j + 3 + close;
                    continue;
                }
            }
        }
        cleaned.push(oc[j]);
        j += 1;
    }
    cleaned
}

/// Strip math delimiters and `\ce{...}` wrappers around a formula.
pub fn clean_formula_text(input: &str) -> String {
    let mut s = input.trim().to_string();
    for prefix in ["$$", "$"] {
        if s.starts_with(prefix) && s.ends_with(prefix) && s.len() >= 2 * prefix.len() {
            s = s[prefix.len()..s.len() - prefix.len()].trim().to_string();
        }
    }
    for wrapper in ["\\ce{", "\\mathrm{", "\\text{"] {
        if let Some(rest) = s.strip_prefix(wrapper) {
            if let Some(inner) = rest.strip_suffix('}') {
                s = inner.trim().to_string();
            }
        }
    }
    s.replace("\\cdot", "·").replace("\\,", "").replace(' ', "")
}

fn split_phase(input: &str) -> (String, Option<String>) {
    let s = input.trim_end();
    for phase in ["aq", "cr", "am", "s", "l", "g"] {
        let suffix = format!("({phase})");
        if let Some(rest) = s.strip_suffix(&suffix) {
            return (rest.trim_end().to_string(), Some(phase.to_string()));
        }
    }
    (s.to_string(), None)
}

/// Split a trailing charge from the formula core. Returns core, magnitude
/// digits and the sign.
pub fn split_formula_charge(s: &str) -> (String, String, Option<char>) {
    let chars: Vec<char> = s.trim_end().chars().collect();
    if chars.is_empty() {
        return (String::new(), String::new(), None);
    }
    let mut end = chars.len();
    let mut had_brace = false;
    if chars[end - 1] == '}' {
        had_brace = true;
        end -= 1;
    }
    if end == 0 || (chars[end - 1] != '+' && chars[end - 1] != '-') {
        return (s.trim_end().to_string(), String::new(), None);
    }
    let sign = chars[end - 1];
    let sign_pos = end - 1;
    let mut digit_start = sign_pos;
    while digit_start > 0 && chars[digit_start - 1].is_ascii_digit() {
        digit_start -= 1;
    }
    let digits: String = chars[digit_start..sign_pos].iter().collect();
    let mut core_end = digit_start;
    let mut caret = false;
    if core_end > 0 && chars[core_end - 1] == '^' {
        caret = true;
        core_end -= 1;
    }
    if had_brace && core_end > 0 && chars[core_end - 1] == '{' {
        core_end -= 1;
    }
    let core: String = chars[..core_end].iter().collect();
    if digits.is_empty() {
        return (core, String::new(), Some(sign));
    }
    if caret {
        return (core, digits, Some(sign));
    }
    // A number before the sign is a charge magnitude only for a monatomic ion.
    let mut tokens = 0usize;
    let mut i = 0;
    let cc: Vec<char> = core.chars().collect();
    while i < cc.len() {
        if cc[i].is_ascii_uppercase() {
            tokens += 1;
            i += 1;
            while i < cc.len() && cc[i].is_ascii_lowercase() {
                i += 1;
            }
        } else {
            i += 1;
        }
    }
    let has_brackets = core.contains('(') || core.contains('[') || core.contains('{');
    let has_digits = core.chars().any(|c| c.is_ascii_digit());
    if tokens == 1 && !has_brackets && !has_digits {
        (core, digits, Some(sign))
    } else {
        (format!("{core}{digits}"), String::new(), Some(sign))
    }
}

fn parse_group(chars: &[char], pos: &mut usize, close: Option<char>) -> Result<BTreeMap<String, i64>, ToolError> {
    let mut counts: BTreeMap<String, i64> = BTreeMap::new();
    while *pos < chars.len() {
        let c = chars[*pos];
        if Some(c) == close {
            *pos += 1;
            return Ok(counts);
        }
        if c == '(' || c == '[' || c == '{' {
            let closer = match c {
                '(' => ')',
                '[' => ']',
                _ => '}',
            };
            *pos += 1;
            let inner = parse_group(chars, pos, Some(closer))?;
            let mut mult = String::new();
            while *pos < chars.len() && chars[*pos].is_ascii_digit() {
                mult.push(chars[*pos]);
                *pos += 1;
            }
            let n: i64 = if mult.is_empty() { 1 } else { mult.parse().unwrap_or(1) };
            for (k, v) in inner {
                *counts.entry(k).or_insert(0) += v * n;
            }
            continue;
        }
        if c.is_ascii_uppercase() {
            let mut symbol = String::new();
            symbol.push(c);
            *pos += 1;
            while *pos < chars.len() && chars[*pos].is_ascii_lowercase() {
                symbol.push(chars[*pos]);
                *pos += 1;
            }
            let mut digits = String::new();
            while *pos < chars.len() && chars[*pos].is_ascii_digit() {
                digits.push(chars[*pos]);
                *pos += 1;
            }
            let n: i64 = if digits.is_empty() { 1 } else { digits.parse().unwrap_or(1) };
            *counts.entry(symbol).or_insert(0) += n;
            continue;
        }
        if c == '·' || c == '⋅' || c == '.' || c == '*' {
            // Hydrate separators are handled by the caller.
            *pos += 1;
            continue;
        }
        return Err(ToolError::new(
            "formula_error",
            format!("Unexpected character '{c}' in chemical formula"),
        ));
    }
    if let Some(expected) = close {
        return Err(ToolError::new(
            "formula_error",
            format!("Unbalanced brackets in chemical formula: missing '{expected}'"),
        ));
    }
    Ok(counts)
}

/// Parse a chemical formula into element counts, charge and phase.
pub fn parse_formula(input: &str) -> Result<Formula, ToolError> {
    let cleaned = clean_formula_text(input);
    if cleaned.is_empty() {
        return Err(ToolError::invalid("Missing chemical formula"));
    }
    if cleaned.chars().count() > 500 {
        return Err(ToolError::new("input_too_long", "Chemical formula is too long"));
    }
    let normalized = normalize_formula_unicode(&cleaned);
    let (without_phase, state) = split_phase(&normalized);
    let (core, mag, sign) = split_formula_charge(&without_phase);
    let charge: i32 = match sign {
        Some(s) => {
            let magnitude: i32 = if mag.is_empty() { 1 } else { mag.parse().unwrap_or(1) };
            if s == '+' { magnitude } else { -magnitude }
        }
        None => 0,
    };
    // Leading stoichiometric coefficient.
    let core_chars: Vec<char> = core.chars().collect();
    let mut idx = 0;
    while idx < core_chars.len() && core_chars[idx].is_ascii_digit() {
        idx += 1;
    }
    let coefficient: i64 = if idx > 0 {
        core_chars[..idx].iter().collect::<String>().parse().unwrap_or(1)
    } else {
        1
    };
    let body: String = core_chars[idx..].iter().collect();
    if body.is_empty() {
        return Err(ToolError::new("formula_error", format!("Could not parse chemical formula {input:?}")));
    }
    let body_chars: Vec<char> = body.chars().collect();
    // Split hydrate parts on the separator characters at bracket depth zero.
    let mut parts: Vec<String> = Vec::new();
    let mut current = String::new();
    let mut depth = 0i32;
    for ch in &body_chars {
        match ch {
            '(' | '[' | '{' => {
                depth += 1;
                current.push(*ch);
            }
            ')' | ']' | '}' => {
                depth -= 1;
                current.push(*ch);
            }
            '·' | '⋅' | '.' | '*' if depth == 0 => {
                parts.push(std::mem::take(&mut current));
            }
            _ => current.push(*ch),
        }
    }
    parts.push(current);
    let mut elements: BTreeMap<String, i64> = BTreeMap::new();
    for part in parts {
        if part.is_empty() {
            continue;
        }
        let pc: Vec<char> = part.chars().collect();
        let mut j = 0;
        while j < pc.len() && pc[j].is_ascii_digit() {
            j += 1;
        }
        let mult: i64 = if j > 0 { pc[..j].iter().collect::<String>().parse().unwrap_or(1) } else { 1 };
        let mut pos = j;
        let group = parse_group(&pc, &mut pos, None)?;
        for (sym, count) in group {
            *elements.entry(sym).or_insert(0) += count * mult;
        }
    }
    let elements: BTreeMap<String, i64> = elements.into_iter().filter(|(_, v)| *v != 0).collect();
    if elements.is_empty() {
        return Err(ToolError::new("formula_error", format!("No chemical elements found in {input:?}")));
    }
    let unknown: Vec<&String> = elements.keys().filter(|s| !data::is_element(s)).collect();
    if !unknown.is_empty() {
        let list = unknown.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(", ");
        return Err(ToolError::new("unknown_element", format!("Unknown element symbol(s): {list}")));
    }
    Ok(Formula {
        elements,
        charge,
        coefficient: coefficient.max(1),
        state,
        core: body,
    })
}

/// Format a formula with Unicode subscripts and superscript charges.
pub fn format_formula_unicode(formula: &str) -> String {
    let cleaned = clean_formula_text(formula);
    let normalized = normalize_formula_unicode(&cleaned);
    let (without_phase, state) = split_phase(&normalized);
    let (core, mag, sign) = split_formula_charge(&without_phase);
    let chars: Vec<char> = core.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c.is_ascii_digit() {
            let start = i;
            while i < chars.len() && chars[i].is_ascii_digit() {
                i += 1;
            }
            let prev = if start > 0 { Some(chars[start - 1]) } else { None };
            let subscript = matches!(prev, Some(p) if p.is_ascii_alphabetic() || p == ')' || p == ']');
            if subscript {
                for d in &chars[start..i] {
                    out.push(SUB_DIGITS[d.to_digit(10).unwrap() as usize]);
                }
            } else {
                out.extend(&chars[start..i]);
            }
            continue;
        }
        out.push(c);
        i += 1;
    }
    if let Some(s) = sign {
        if !mag.is_empty() && mag != "1" {
            for d in mag.chars() {
                if let Some(digit) = d.to_digit(10) {
                    out.push(SUP_DIGITS[digit as usize]);
                }
            }
        }
        out.push(if s == '+' { '⁺' } else { '⁻' });
    }
    if let Some(ph) = state {
        out.push('(');
        out.push_str(&ph);
        out.push(')');
    }
    out
}

/// mhchem-style LaTeX for a formula.
pub fn format_formula_latex(formula: &str) -> String {
    let cleaned = clean_formula_text(formula);
    let normalized = normalize_formula_unicode(&cleaned);
    let (without_phase, state) = split_phase(&normalized);
    let (core, mag, sign) = split_formula_charge(&without_phase);
    let chars: Vec<char> = core.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c.is_ascii_digit() {
            let start = i;
            while i < chars.len() && chars[i].is_ascii_digit() {
                i += 1;
            }
            let prev = if start > 0 { Some(chars[start - 1]) } else { None };
            let subscript = matches!(prev, Some(p) if p.is_ascii_alphabetic() || p == ')' || p == ']');
            if subscript {
                out.push_str("_{");
                out.extend(&chars[start..i]);
                out.push('}');
            } else {
                out.extend(&chars[start..i]);
            }
            continue;
        }
        out.push(c);
        i += 1;
    }
    if let Some(s) = sign {
        let m = if mag == "1" { "" } else { &mag };
        out.push_str(&format!("^{{{m}{s}}}"));
    }
    if let Some(ph) = state {
        out.push_str(&format!("\\text{{({ph})}}"));
    }
    out
}

/// Sum of atomic weights for element counts.
pub fn molar_mass(elements: &BTreeMap<String, i64>) -> Result<f64, ToolError> {
    let mut total = 0.0;
    for (sym, count) in elements {
        match data::atomic_weight(sym) {
            Some(w) => total += w * (*count as f64),
            None => return Err(ToolError::new("unknown_element", format!("No atomic weight data for element '{sym}'"))),
        }
    }
    Ok(total)
}

/// Molar mass of a formula string.
pub fn molar_mass_of(formula: &str) -> Result<f64, ToolError> {
    let parsed = parse_formula(formula)?;
    molar_mass(&parsed.elements)
}

/// Element display name from the periodic table, falling back to the symbol.
pub fn element_name(symbol: &str) -> String {
    data::find_element(symbol)
        .and_then(|e| e.get("name").and_then(|v| v.as_str()))
        .map(|s| s.to_string())
        .unwrap_or_else(|| symbol.to_string())
}

/// Round to a number of decimals, keeping JSON numbers tidy.
pub fn round_to(value: f64, decimals: i32) -> f64 {
    let factor = 10f64.powi(decimals);
    (value * factor).round() / factor
}
