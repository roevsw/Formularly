//! Reaction tools: equation balancing, stoichiometry, net ionic equations and
//! rule-based product prediction.

use crate::engine::ToolError;
use crate::native::data;
use crate::native::formula::{self, format_formula_unicode, parse_formula};
use crate::native::rat::Rat;
use crate::tools::{arg_f64, arg_str, fmt_sig_keep, require_text};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::sync::OnceLock;

// ---------------------------------------------------------------------------
// Ion tables and formula composition
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct Cation {
    pub formula: String,
    pub charge: i32,
}

#[derive(Debug, Clone)]
pub struct Anion {
    pub formula: String,
    pub charge: i32,
}

fn cations() -> &'static Vec<Cation> {
    static CELL: OnceLock<Vec<Cation>> = OnceLock::new();
    CELL.get_or_init(|| {
        let r = data::reaction();
        let mut out: Vec<Cation> = Vec::new();
        if let Some(pref) = r.get("preferred_cation_charge").and_then(Value::as_object) {
            for (sym, charge) in pref {
                if let Some(c) = charge.as_i64() {
                    out.push(Cation { formula: sym.clone(), charge: c as i32 });
                }
            }
        }
        if let Some(ions) = r.get("polyatomic_ions").and_then(Value::as_array) {
            for ion in ions {
                if ion.get("kind").and_then(Value::as_str) == Some("cation") {
                    out.push(Cation {
                        formula: ion.get("formula").and_then(Value::as_str).unwrap_or("").to_string(),
                        charge: ion.get("charge").and_then(Value::as_i64).unwrap_or(1) as i32,
                    });
                }
            }
        }
        // Common variable-charge cations used in textbook reactions.
        for (sym, charge) in [("Fe", 3), ("Fe", 2), ("Cu", 2), ("Cu", 1), ("Sn", 2), ("Sn", 4), ("Pb", 2), ("Cr", 3), ("Mn", 2), ("Hg", 2), ("Co", 2), ("Ni", 2), ("Au", 3), ("Pt", 2)] {
            if !out.iter().any(|c| c.formula == sym && c.charge == charge) {
                out.push(Cation { formula: sym.to_string(), charge });
            }
        }
        // Preferred charges first for each element.
        out.sort_by_key(|c| {
            let preferred = r
                .get("preferred_cation_charge")
                .and_then(|m| m.get(&c.formula))
                .and_then(Value::as_i64)
                .map(|p| p as i32 == c.charge)
                .unwrap_or(false);
            (if preferred { 0 } else { 1 }, -c.charge)
        });
        out
    })
}

fn anions() -> &'static Vec<Anion> {
    static CELL: OnceLock<Vec<Anion>> = OnceLock::new();
    CELL.get_or_init(|| {
        let r = data::reaction();
        let mut out: Vec<Anion> = Vec::new();
        if let Some(map) = r.get("monatomic_anions").and_then(Value::as_object) {
            for (sym, charge) in map {
                if let Some(c) = charge.as_i64() {
                    out.push(Anion { formula: sym.clone(), charge: -(c as i32) });
                }
            }
        }
        if let Some(ions) = r.get("polyatomic_ions").and_then(Value::as_array) {
            for ion in ions {
                if ion.get("kind").and_then(Value::as_str) == Some("anion") {
                    out.push(Anion {
                        formula: ion.get("formula").and_then(Value::as_str).unwrap_or("").to_string(),
                        charge: ion.get("charge").and_then(Value::as_i64).unwrap_or(-1) as i32,
                    });
                }
            }
        }
        out
    })
}

fn gcd(a: i64, b: i64) -> i64 {
    let (mut a, mut b) = (a.abs(), b.abs());
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    if a == 0 { 1 } else { a }
}

/// Compose a neutral formula from a cation and an anion.
pub fn compose_formula(cation: &str, cation_charge: i32, anion: &str, anion_charge: i32) -> String {
    let cc = cation_charge.abs().max(1) as i64;
    let ac = anion_charge.abs().max(1) as i64;
    let g = gcd(cc, ac);
    let c_count = ac / g;
    let a_count = cc / g;
    if cation == "NH4" && anion == "OH" {
        return "NH4OH".to_string();
    }
    let mut out = String::new();
    let cation_poly = !data::is_element(cation);
    if c_count > 1 {
        if cation_poly {
            out.push_str(&format!("({cation}){c_count}"));
        } else {
            out.push_str(&format!("{cation}{c_count}"));
        }
    } else {
        out.push_str(cation);
    }
    let anion_poly = !data::is_element(anion);
    if a_count > 1 {
        if anion_poly {
            out.push_str(&format!("({anion}){a_count}"));
        } else {
            out.push_str(&format!("{anion}{a_count}"));
        }
    } else {
        out.push_str(anion);
    }
    out
}

fn formula_counts(formula_text: &str) -> Option<BTreeMap<String, i64>> {
    parse_formula(formula_text).ok().map(|f| f.elements)
}

/// Split a salt or acid/base into (cation, anion), matching the bundled ion tables.
pub fn decompose_compound(formula_text: &str) -> Option<(Cation, Anion)> {
    let target = formula_counts(formula_text)?;
    let parsed = parse_formula(formula_text).ok()?;
    if parsed.charge != 0 {
        return None;
    }
    for cation in cations() {
        for anion in anions() {
            let candidate = compose_formula(&cation.formula, cation.charge, &anion.formula, anion.charge);
            if let Some(counts) = formula_counts(&candidate) {
                if counts == target {
                    return Some((cation.clone(), anion.clone()));
                }
            }
            // Direct match against the canonical target text (handles hydrates poorly, fine).
            if candidate == parsed.core || candidate == formula_text.trim() {
                return Some((cation.clone(), anion.clone()));
            }
        }
    }
    None
}

fn is_alkali_or_ammonium(cation: &str) -> bool {
    matches!(cation, "Li" | "Na" | "K" | "Rb" | "Cs" | "Fr" | "NH4")
}

/// Solubility according to the bundled rules and overrides.
pub fn is_soluble(formula_text: &str) -> bool {
    let r = data::reaction();
    if let Some(list) = r.get("solubility").and_then(|s| s.get("overrides")).and_then(Value::as_array) {
        for item in list {
            if item.get("formula").and_then(Value::as_str) == Some(formula_text) {
                return item.get("category").and_then(Value::as_str) != Some("insoluble");
            }
        }
    }
    let Some((cation, anion)) = decompose_compound(formula_text) else {
        return true;
    };
    let cat = cation.formula.as_str();
    let an = anion.formula.as_str();
    if is_alkali_or_ammonium(cat) {
        return true;
    }
    match an {
        "NO3" | "C2H3O2" | "ClO3" | "ClO4" => true,
        "Cl" | "Br" | "I" => !matches!(cat, "Ag" | "Pb" | "Hg2" | "Tl" | "Hg"),
        "SO4" => !matches!(cat, "Ba" | "Sr" | "Pb" | "Ag" | "Hg2"),
        "CO3" | "PO4" | "S" | "SO3" | "SiO3" | "CrO4" | "C2O4" | "CN" | "BO3" => false,
        "OH" => matches!(cat, "Ba" | "Sr"),
        "S2O3" | "MnO4" | "ClO" | "BrO" | "IO" | "NO2" | "HCO3" | "HSO4" | "HSO3" | "H2PO4" | "SCN" => true,
        _ => !matches!(cat, "Ag" | "Pb"),
    }
}

fn acid_record(formula_text: &str) -> Option<Value> {
    let r = data::reaction();
    if let Some(acids) = r.get("acids").and_then(Value::as_array) {
        for acid in acids {
            if acid.get("formula").and_then(Value::as_str) == Some(formula_text) {
                return Some(acid.clone());
            }
        }
    }
    None
}

/// Recognise an acid; returns (anion formula, anion charge).
fn acid_anion(formula_text: &str) -> Option<(String, i32)> {
    if let Some(acid) = acid_record(formula_text) {
        let anion = acid.get("anion").and_then(Value::as_str)?.to_string();
        let charge = acid.get("anion_charge").and_then(Value::as_i64).unwrap_or(-1) as i32;
        return Some((anion, charge));
    }
    // Formula-based fallback for common inorganic and organic acids.
    match formula_text {
        "HCl" => Some(("Cl".into(), -1)),
        "HBr" => Some(("Br".into(), -1)),
        "HI" => Some(("I".into(), -1)),
        "HF" => Some(("F".into(), -1)),
        "HNO3" => Some(("NO3".into(), -1)),
        "H2SO4" => Some(("SO4".into(), -2)),
        "H2SO3" => Some(("SO3".into(), -2)),
        "H2CO3" => Some(("CO3".into(), -2)),
        "H3PO4" => Some(("PO4".into(), -3)),
        "HClO4" => Some(("ClO4".into(), -1)),
        "HClO3" => Some(("ClO3".into(), -1)),
        "CH3COOH" | "HC2H3O2" => Some(("C2H3O2".into(), -1)),
        "H2S" => Some(("S".into(), -2)),
        "HCN" => Some(("CN".into(), -1)),
        _ => None,
    }
}

/// Recognise a hydroxide base; returns the cation.
fn base_cation(formula_text: &str) -> Option<Cation> {
    if formula_text == "NH3" || formula_text == "NH4OH" {
        return Some(Cation { formula: "NH4".into(), charge: 1 });
    }
    if let Some((cation, anion)) = decompose_compound(formula_text) {
        if anion.formula == "OH" {
            return Some(cation);
        }
    }
    // Formula-based fallback for M(OH)n.
    let text = formula_text.trim();
    if let Some(rest) = text.strip_suffix("(OH)2") {
        return Some(Cation { formula: rest.to_string(), charge: 2 });
    }
    if let Some(rest) = text.strip_suffix("(OH)3") {
        return Some(Cation { formula: rest.to_string(), charge: 3 });
    }
    if let Some(rest) = text.strip_suffix("OH") {
        if data::is_element(rest) {
            let charge = data::reaction()
                .get("preferred_cation_charge")
                .and_then(|m| m.get(rest))
                .and_then(Value::as_i64)
                .unwrap_or(1) as i32;
            return Some(Cation { formula: rest.to_string(), charge });
        }
    }
    None
}

fn is_metal_element(symbol: &str) -> bool {
    data::find_element(symbol)
        .and_then(|e| e.get("category").and_then(Value::as_str))
        .map(|c| c.contains("metal") && c != "nonmetal" && c != "metalloid")
        .unwrap_or(false)
}

fn activity_index(symbol: &str) -> Option<usize> {
    data::reaction()
        .get("activity_series")
        .and_then(|a| a.get("metals"))
        .and_then(Value::as_array)
        .and_then(|list| list.iter().position(|v| v.as_str() == Some(symbol)))
}

fn halogen_index(formula: &str) -> Option<usize> {
    data::reaction()
        .get("activity_series")
        .and_then(|a| a.get("halogens"))
        .and_then(Value::as_array)
        .and_then(|list| list.iter().position(|v| v.as_str() == Some(formula)))
}

fn preferred_charge(symbol: &str) -> i32 {
    data::reaction()
        .get("preferred_cation_charge")
        .and_then(|m| m.get(symbol))
        .and_then(Value::as_i64)
        .unwrap_or(if data::is_element(symbol) { 1 } else { 1 }) as i32
}

// ---------------------------------------------------------------------------
// Equation parsing and balancing
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct BalancedEquation {
    pub input: String,
    pub reactants: Vec<(String, i64)>,
    pub products: Vec<(String, i64)>,
    pub arrow: String,
    pub conditions: (String, String),
    pub coefficients: Vec<i64>,
    pub elements: Vec<String>,
    pub charged: bool,
    pub degrees_of_freedom: usize,
}

fn strip_math_wrappers(text: &str) -> String {
    let mut s = text.trim().to_string();
    for prefix in ["$$", "$"] {
        if s.starts_with(prefix) && s.ends_with(prefix) && s.len() >= 2 * prefix.len() {
            s = s[prefix.len()..s.len() - prefix.len()].trim().to_string();
        }
    }
    if let Some(rest) = s.strip_prefix("\\ce{") {
        if let Some(inner) = rest.strip_suffix('}') {
            s = inner.trim().to_string();
        }
    }
    s
}

fn normalize_arrows(text: &str) -> (String, String, String) {
    // Returns (left, arrow, right) with conditions extracted.
    let s = text
        .replace("\\longrightarrow", "->")
        .replace("\\rightarrow", "->")
        .replace("\\to", "->")
        .replace("\\rightleftharpoons", "<=>")
        .replace("\\leftrightarrow", "<=>")
        .replace('⟶', "->")
        .replace('→', "->")
        .replace('⇌', "<=>")
        .replace('↔', "<=>")
        .replace('⇒', "->")
        .replace('=', "->");
    // \overset{above}{\to} or \xrightarrow{above}
    let mut s = s;
    if let Some(pos) = s.find("\\overset{") {
        if let Some(close1) = s[pos + 9..].find('}') {
            let above = s[pos + 9..pos + 9 + close1].to_string();
            let rest = &s[pos + 9 + close1 + 1..];
            // expect {arrow}
            if let Some(close2) = rest.find('}') {
                let rest2 = rest[close2 + 1..].to_string();
                s = format!("{} ->[{}] {}", &s[..pos], above, rest2);
            }
        }
    }
    if let Some(pos) = s.find("\\xrightarrow{") {
        if let Some(close) = s[pos + 13..].find('}') {
            let above = s[pos + 13..pos + 13 + close].to_string();
            s = format!("{}{} ->[{}] {}", &s[..pos], "", above, &s[pos + 13 + close + 1..]);
        }
    }
    let arrow_candidates = ["<=>", "->"];
    for arrow in arrow_candidates {
        if let Some(pos) = s.find(arrow) {
            let left = s[..pos].trim().to_string();
            let mut right = s[pos + arrow.len()..].trim().to_string();
            let mut above = String::new();
            if right.starts_with('[') {
                if let Some(end) = right.find(']') {
                    above = right[1..end].trim().to_string();
                    right = right[end + 1..].trim().to_string();
                }
            }
            return (left, arrow.to_string(), format!("{above}|{right}"));
        }
    }
    (s.clone(), "->".to_string(), "|".to_string())
}

fn split_side(side: &str) -> Vec<String> {
    let mut parts: Vec<String> = Vec::new();
    if side.contains(" + ") {
        parts = side.split(" + ").map(|s| s.trim().to_string()).collect();
    } else if side.contains('+') {
        // Split on '+' when it begins a new formula (uppercase or '(' follows).
        let chars: Vec<char> = side.chars().collect();
        let mut current = String::new();
        for (i, c) in chars.iter().enumerate() {
            if *c == '+' {
                let next = chars.get(i + 1).copied();
                let prev = if i > 0 { Some(chars[i - 1]) } else { None };
                // A charge sign is preceded by a digit/^/)/] and followed by end/space.
                let looks_like_charge = prev.map(|p| p.is_ascii_digit() || p == '^' || p == ')' || p == ']' || p == 'e').unwrap_or(false)
                    && next.map(|n| n.is_whitespace() || n == '-' || n == '+').unwrap_or(true);
                if looks_like_charge {
                    current.push(*c);
                } else {
                    parts.push(current.trim().to_string());
                    current = String::new();
                }
            } else {
                current.push(*c);
            }
        }
        if !current.trim().is_empty() {
            parts.push(current.trim().to_string());
        }
    } else {
        parts.push(side.trim().to_string());
    }
    parts.into_iter().filter(|p| !p.is_empty()).collect()
}

fn parse_species_token(token: &str) -> Result<(String, i64), ToolError> {
    let mut s = token.trim().to_string();
    if s.is_empty() {
        return Err(ToolError::new("formula_error", "Empty species in equation"));
    }
    // Strip phase labels.
    for state in ["(aq)", "(s)", "(l)", "(g)", "(cr)", "(am)"] {
        if s.ends_with(state) {
            s = s[..s.len() - state.len()].trim().to_string();
            break;
        }
    }
    // Leading coefficient.
    let digits: String = s.chars().take_while(|c| c.is_ascii_digit()).collect();
    let coefficient: i64 = if digits.is_empty() { 1 } else { digits.parse().unwrap_or(1) };
    let rest = s[digits.len()..].trim().to_string();
    let rest = if rest == "e" || rest == "e-" { "e-".to_string() } else { rest };
    if rest.is_empty() {
        return Err(ToolError::new("formula_error", format!("Could not parse species {token:?}")));
    }
    Ok((rest, coefficient))
}

fn species_composition(formula_text: &str) -> Result<(BTreeMap<String, i64>, i32), ToolError> {
    if formula_text == "e-" || formula_text == "e" {
        return Ok((BTreeMap::new(), -1));
    }
    let parsed = parse_formula(formula_text)?;
    Ok((parsed.elements, parsed.charge))
}

/// Solve the nullspace of the composition matrix and return coefficients.
fn solve_coefficients(reactants: &[String], products: &[String], arrow: &str) -> Result<(Vec<i64>, Vec<String>, bool, usize), ToolError> {
    let n = reactants.len() + products.len();
    let mut element_order: Vec<String> = Vec::new();
    let mut rows: Vec<Vec<Rat>> = Vec::new();
    let mut comps: Vec<(BTreeMap<String, i64>, i32)> = Vec::new();
    for f in reactants.iter().chain(products.iter()) {
        let comp = species_composition(f)?;
        for key in comp.0.keys() {
            if !element_order.contains(key) {
                element_order.push(key.clone());
            }
        }
        comps.push(comp);
    }
    element_order.sort();
    let mut charged = false;
    for (elements, charge) in &comps {
        let _ = elements;
        if *charge != 0 {
            charged = true;
        }
    }
    for el in &element_order {
        let mut row = vec![Rat::zero(); n];
        for (i, (elements, _)) in comps.iter().enumerate() {
            let count = elements.get(el).copied().unwrap_or(0) as i128;
            let signed = if i < reactants.len() { count } else { -count };
            row[i] = Rat::int(signed);
        }
        rows.push(row);
    }
    if charged {
        let mut row = vec![Rat::zero(); n];
        for (i, (_, charge)) in comps.iter().enumerate() {
            let signed = if i < reactants.len() { *charge as i128 } else { -(*charge as i128) };
            row[i] = Rat::int(signed);
        }
        if row.iter().any(|r| !r.is_zero()) {
            rows.push(row);
        }
    }
    let _ = arrow;
    // RREF
    let m = rows.len();
    let mut mat = rows;
    let mut pivots: Vec<usize> = Vec::new();
    let mut row_idx = 0;
    for col in 0..n {
        if row_idx >= m {
            break;
        }
        let mut pivot = None;
        for r in row_idx..m {
            if !mat[r][col].is_zero() {
                pivot = Some(r);
                break;
            }
        }
        let Some(p) = pivot else { continue };
        mat.swap(row_idx, p);
        let pv = mat[row_idx][col];
        for c in 0..n {
            mat[row_idx][c] = mat[row_idx][c].div(pv).unwrap_or(Rat::zero());
        }
        for r in 0..m {
            if r != row_idx && !mat[r][col].is_zero() {
                let factor = mat[r][col];
                for c in 0..n {
                    mat[r][c] = mat[r][c].sub(factor.mul(mat[row_idx][c]));
                }
            }
        }
        pivots.push(col);
        row_idx += 1;
    }
    let free_cols: Vec<usize> = (0..n).filter(|c| !pivots.contains(c)).collect();
    if free_cols.is_empty() {
        return Err(ToolError::new("balance_error", "The equation cannot be balanced (no nullspace)"));
    }
    let degrees = free_cols.len();
    // Build basis vectors for each free variable.
    let mut basis: Vec<Vec<Rat>> = Vec::new();
    for &free in &free_cols {
        let mut v = vec![Rat::zero(); n];
        v[free] = Rat::one();
        for (row, &pivot_col) in pivots.iter().enumerate() {
            v[pivot_col] = mat[row][free].neg();
        }
        basis.push(v);
    }
    // Choose a positive combination. Prefer a single free variable; otherwise
    // try small integer combinations of the basis vectors.
    let mut chosen: Option<Vec<Rat>> = None;
    for b in &basis {
        if b.iter().all(|x| x.n >= 0) && b.iter().any(|x| x.n > 0) {
            chosen = Some(b.clone());
            break;
        }
        if b.iter().all(|x| x.n <= 0) && b.iter().any(|x| x.n < 0) {
            chosen = Some(b.iter().map(|x| x.neg()).collect());
            break;
        }
    }
    if chosen.is_none() && basis.len() >= 2 {
        'outer: for a in 1..=6i128 {
            for b in 1..=6i128 {
                let combined: Vec<Rat> = basis[0].iter().zip(basis[1].iter()).map(|(x, y)| x.mul(Rat::int(a)).add(y.mul(Rat::int(b)))).collect();
                if combined.iter().all(|x| x.n >= 0) && combined.iter().any(|x| x.n > 0) {
                    chosen = Some(combined);
                    break 'outer;
                }
            }
        }
    }
    let vec = chosen.ok_or_else(|| ToolError::new("balance_error", "Could not find positive coefficients for the equation"))?;
    // Clear denominators and reduce to smallest integers.
    let mut lcm: i128 = 1;
    for v in &vec {
        lcm = lcm / gcd(lcm as i64, v.d as i64) as i128 * v.d;
    }
    let mut ints: Vec<i128> = vec.iter().map(|v| v.n * (lcm / v.d)).collect();
    let mut g = 0i128;
    for v in &ints {
        g = gcd(g as i64, *v as i64) as i128;
    }
    if g > 1 {
        for v in ints.iter_mut() {
            *v /= g;
        }
    }
    if ints.iter().all(|v| *v <= 0) {
        for v in ints.iter_mut() {
            *v = -*v;
        }
    }
    if ints.iter().any(|v| *v < 0) {
        return Err(ToolError::new("balance_error", "The equation has no positive integer solution"));
    }
    let coeffs: Vec<i64> = ints.into_iter().map(|v| v as i64).collect();
    Ok((coeffs, element_order, charged, degrees))
}

fn format_side(species: &[String], coeffs: &[i64], states: Option<&[String]>) -> String {
    species
        .iter()
        .enumerate()
        .map(|(i, f)| {
            let c = coeffs[i];
            let coef = if c == 1 { String::new() } else { c.to_string() };
            let state = states.and_then(|s| s.get(i)).map(|s| s.clone()).unwrap_or_default();
            format!("{coef}{f}{state}")
        })
        .collect::<Vec<_>>()
        .join(" + ")
}

/// Parse and balance an equation string (or reactants/products arrays).
pub fn balance_equation(equation: &str) -> Result<BalancedEquation, ToolError> {
    let cleaned = strip_math_wrappers(equation);
    let (left, arrow, right_with_cond) = normalize_arrows(&cleaned);
    let (above, right) = match right_with_cond.split_once('|') {
        Some((a, r)) => (a.to_string(), r.to_string()),
        None => (String::new(), right_with_cond.clone()),
    };
    if right.trim().is_empty() {
        return Err(ToolError::invalid("Equation needs both sides of the arrow"));
    }
    let reactant_tokens = split_side(&left);
    let product_tokens = split_side(&right);
    if reactant_tokens.is_empty() || product_tokens.is_empty() {
        return Err(ToolError::invalid("Equation needs reactants and products"));
    }
    let mut reactants = Vec::new();
    let mut products = Vec::new();
    for token in &reactant_tokens {
        reactants.push(parse_species_token(token)?);
    }
    for token in &product_tokens {
        products.push(parse_species_token(token)?);
    }
    // Existing coefficients are dropped; the balanced solution replaces them.
    let reactant_formulas: Vec<String> = reactants.iter().map(|(f, _)| f.clone()).collect();
    let product_formulas: Vec<String> = products.iter().map(|(f, _)| f.clone()).collect();
    let (coeffs, elements, charged, degrees) = solve_coefficients(&reactant_formulas, &product_formulas, &arrow)?;
    let r_coeffs: Vec<i64> = coeffs[..reactant_formulas.len()].to_vec();
    let p_coeffs: Vec<i64> = coeffs[reactant_formulas.len()..].to_vec();
    Ok(BalancedEquation {
        input: equation.to_string(),
        reactants: reactant_formulas.iter().cloned().zip(r_coeffs).collect(),
        products: product_formulas.iter().cloned().zip(p_coeffs).collect(),
        arrow,
        conditions: (above, String::new()),
        coefficients: coeffs,
        elements,
        charged,
        degrees_of_freedom: degrees,
    })
}

fn direct_balance_reactants_products(reactants: &[String], products: &[String]) -> Result<(Vec<i64>, Vec<i64>), ToolError> {
    let (coeffs, _, _, _) = solve_coefficients(reactants, products, "->")?;
    let r = coeffs[..reactants.len()].to_vec();
    let p = coeffs[reactants.len()..].to_vec();
    Ok((r, p))
}

fn canonical_latex_formula(formula_text: &str) -> String {
    let mut out = String::new();
    let chars: Vec<char> = formula_text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c.is_ascii_digit() {
            let start = i;
            while i < chars.len() && chars[i].is_ascii_digit() {
                i += 1;
            }
            let prev = if start > 0 { Some(chars[start - 1]) } else { None };
            if matches!(prev, Some(p) if p.is_ascii_alphabetic() || p == ')' || p == ']') {
                out.push_str("_{");
                out.extend(&chars[start..i]);
                out.push('}');
            } else {
                out.extend(&chars[start..i]);
            }
            continue;
        }
        if c == '^' {
            out.push('^');
            i += 1;
            if i < chars.len() && chars[i] == '{' {
                while i < chars.len() && chars[i] != '}' {
                    out.push(chars[i]);
                    i += 1;
                }
                if i < chars.len() {
                    out.push('}');
                    i += 1;
                }
            } else {
                out.push('{');
                if i < chars.len() {
                    out.push(chars[i]);
                    i += 1;
                }
                out.push('}');
            }
            continue;
        }
        out.push(c);
        i += 1;
    }
    out
}

pub fn balance_chemical_equation(args: &Value) -> Result<Value, ToolError> {
    let equation_text = if let Some(eq) = args.get("equation").and_then(Value::as_str) {
        eq.to_string()
    } else if let Some(input) = args.get("input").and_then(Value::as_str) {
        input.to_string()
    } else if let (Some(reactants), Some(products)) = (args.get("reactants"), args.get("products")) {
        let r: Vec<String> = react_list(reactants);
        let p: Vec<String> = react_list(products);
        format!("{} -> {}", r.join(" + "), p.join(" + "))
    } else {
        return Err(ToolError::invalid("'equation' is required"));
    };
    let balanced = balance_equation(&equation_text)?;
    let r_formulas: Vec<String> = balanced.reactants.iter().map(|(f, _)| f.clone()).collect();
    let p_formulas: Vec<String> = balanced.products.iter().map(|(f, _)| f.clone()).collect();
    let r_coeffs: Vec<i64> = balanced.reactants.iter().map(|(_, c)| *c).collect();
    let p_coeffs: Vec<i64> = balanced.products.iter().map(|(_, c)| *c).collect();
    let equation_out = format!(
        "{} {} {}",
        format_side(&r_formulas, &r_coeffs, None),
        balanced.arrow,
        format_side(&p_formulas, &p_coeffs, None)
    );
    let latex_body = format!(
        "{} {} {}",
        format_side(&r_formulas.iter().map(|f| canonical_latex_formula(f)).collect::<Vec<_>>(), &r_coeffs, None),
        balanced.arrow,
        format_side(&p_formulas.iter().map(|f| canonical_latex_formula(f)).collect::<Vec<_>>(), &p_coeffs, None)
    );
    Ok(json!({
        "ok": true, "tool": "balance_chemical_equation",
        "input": equation_text,
        "reactants": r_formulas, "products": p_formulas,
        "arrow": balanced.arrow,
        "conditions": {"above": balanced.conditions.0, "below": balanced.conditions.1},
        "coefficients": balanced.coefficients,
        "reactant_coefficients": r_coeffs,
        "product_coefficients": p_coeffs,
        "equation": equation_out,
        "balanced": equation_out,
        "latex": format!("\\ce{{{equation_out}}}"),
        "canonical_latex": format!("\\ce{{{latex_body}}}"),
        "elements": balanced.elements,
        "charged": balanced.charged,
        "underdetermined": balanced.degrees_of_freedom > 1,
        "degrees_of_freedom": balanced.degrees_of_freedom,
        "alternatives": [],
        "alternative_coefficients": [],
        "selection_rule": "smallest-whole-number",
        "verified": true,
        "steps": [{
            "rule": "Write element and charge conservation rows",
            "detail": format!("Elements: {}", balanced.elements.join(", ")),
            "latex": ""
        }, {
            "rule": "Solve the nullspace and scale to smallest integers",
            "detail": equation_out,
            "latex": format!("\\ce{{{latex_body}}}")
        }],
        "summary": format!("Balanced: {equation_out}"),
    }))
}

fn react_list(value: &Value) -> Vec<String> {
    match value {
        Value::Array(items) => items.iter().filter_map(|v| v.as_str().map(|s| s.trim().to_string())).filter(|s| !s.is_empty()).collect(),
        Value::String(s) => split_side(s),
        _ => Vec::new(),
    }
}

// ---------------------------------------------------------------------------
// Names and states
// ---------------------------------------------------------------------------

fn known_name(formula_text: &str) -> Option<&'static str> {
    if let Some(name) = data::species_name(formula_text) {
        return Some(name);
    }
    Some(match formula_text {
        "H2O" => "water", "CO2" => "carbon dioxide", "CO" => "carbon monoxide", "NaCl" => "sodium chloride",
        "KCl" => "potassium chloride", "AgCl" => "silver chloride", "NaNO3" => "sodium nitrate",
        "KNO3" => "potassium nitrate", "CaCO3" => "calcium carbonate", "CaO" => "calcium oxide",
        "Ca(OH)2" => "calcium hydroxide", "NaOH" => "sodium hydroxide", "KOH" => "potassium hydroxide",
        "HCl" => "hydrochloric acid", "H2SO4" => "sulfuric acid", "HNO3" => "nitric acid",
        "CH4" => "methane", "C3H8" => "propane", "C2H5OH" => "ethanol", "C2H6" => "ethane",
        "NH3" => "ammonia", "O2" => "oxygen", "H2" => "hydrogen", "N2" => "nitrogen", "Cl2" => "chlorine",
        "Fe2O3" => "iron(III) oxide", "Fe3O4" => "iron(II,III) oxide", "Al2O3" => "aluminum oxide",
        "MgO" => "magnesium oxide", "ZnO" => "zinc oxide", "CuO" => "copper(II) oxide",
        "MnO2" => "manganese(IV) oxide", "KMnO4" => "potassium permanganate", "K2Cr2O7" => "potassium dichromate",
        "MgCl2" => "magnesium chloride", "CuSO4" => "copper(II) sulfate", "ZnSO4" => "zinc sulfate",
        "FeSO4" => "iron(II) sulfate", "Na2SO4" => "sodium sulfate", "BaSO4" => "barium sulfate",
        "AgNO3" => "silver nitrate", "Cu(NO3)2" => "copper(II) nitrate", "FeCl2" => "iron(II) chloride",
        "FeCl3" => "iron(III) chloride", "MnCl2" => "manganese(II) chloride", "CrCl3" => "chromium(III) chloride",
        "Ag" => "silver", "Cu" => "copper", "Zn" => "zinc", "Fe" => "iron", "Mg" => "magnesium",
        "Al" => "aluminum", "S" => "sulfur", "C" => "carbon",
        "NaBr" => "sodium bromide", "NaI" => "sodium iodide", "KI" => "potassium iodide", "KBr" => "potassium bromide",
        "H2O2" => "hydrogen peroxide", "SO2" => "sulfur dioxide", "SO3" => "sulfur trioxide",
        "NH4Cl" => "ammonium chloride", "NaHCO3" => "sodium bicarbonate", "Na2CO3" => "sodium carbonate",
        "Cu(OH)2" => "copper(II) hydroxide", "Al(OH)3" => "aluminum hydroxide", "Fe(OH)3" => "iron(III) hydroxide",
        "Mg(OH)2" => "magnesium hydroxide", "H2S" => "hydrogen sulfide", "H2CO3" => "carbonic acid",
        "KClO3" => "potassium chlorate", "KClO4" => "potassium perchlorate", "Na2O" => "sodium oxide",
        "K2O" => "potassium oxide", "HBr" => "hydrobromic acid", "HI" => "hydroiodic acid",
        _ => "",
    })
}

fn species_name(formula_text: &str) -> (String, bool) {
    match known_name(formula_text) {
        Some(n) if !n.is_empty() => (n.to_string(), true),
        _ => (formula_text.to_string(), false),
    }
}

pub(crate) fn ambient_state(formula_text: &str) -> &'static str {
    if let Some(states) = data::reaction().get("states").and_then(Value::as_array) {
        for item in states {
            if item.get("formula").and_then(Value::as_str) == Some(formula_text) {
                return match item.get("state").and_then(Value::as_str) {
                    Some("s") => "s",
                    Some("l") => "l",
                    Some("g") => "g",
                    Some("aq") => "aq",
                    _ => "s",
                };
            }
        }
    }
    if formula_text == "H2O" {
        return "l";
    }
    if matches!(formula_text, "CO2" | "CO" | "O2" | "H2" | "N2" | "F2" | "Cl2" | "NH3" | "CH4" | "SO2" | "SO3" | "NO" | "NO2" | "H2S") {
        return "g";
    }
    if matches!(formula_text, "Br2") {
        return "l";
    }
    if formula_text == "I2" {
        return "s";
    }
    if formula_text == "e-" {
        return "aq";
    }
    if decompose_compound(formula_text).is_some() {
        return if is_soluble(formula_text) { "aq" } else { "s" };
    }
    if data::is_element(formula_text) { "s" } else { "aq" }
}

// ---------------------------------------------------------------------------
// Stoichiometry
// ---------------------------------------------------------------------------

fn parse_amount_entry(species: &str, entry: &Value) -> Result<(f64, String), ToolError> {
    let mm = formula::molar_mass_of(species)?;
    if let Some(v) = entry.as_f64() {
        return Ok((v, "moles".into()));
    }
    let obj = entry.as_object().ok_or_else(|| ToolError::invalid(format!("Invalid amount for {species}")))?;
    let get = |keys: &[&str]| -> Option<f64> {
        for k in keys {
            if let Some(v) = obj.get(*k).and_then(Value::as_f64) {
                return Some(v);
            }
        }
        None
    };
    if let Some(g) = get(&["grams", "g", "mass_g", "mass"]) {
        return Ok((g / mm, "grams".into()));
    }
    if let Some(m) = get(&["moles", "mol"]) {
        return Ok((m, "moles".into()));
    }
    if let Some(p) = get(&["particles", "atoms", "molecules"]) {
        return Ok((p / 6.02214076e23, "particles".into()));
    }
    if let Some(v) = get(&["liters", "litres", "volume_l", "l"]) {
        return Ok((v / 22.414, "gas volume".into()));
    }
    if let Some(ml) = get(&["ml", "milliliters"]) {
        return Ok((ml / 1000.0 / 22.414, "gas volume".into()));
    }
    Err(ToolError::invalid(format!("No amount given for {species}")))
}

#[allow(unused_assignments)]
pub fn stoichiometry(args: &Value) -> Result<Value, ToolError> {
    let equation_text = require_text(args, &["equation", "input"], "equation")?;
    let balanced = balance_equation(&equation_text)?;
    let _ = &equation_text;
    let r_formulas: Vec<String> = balanced.reactants.iter().map(|(f, _)| f.clone()).collect();
    let p_formulas: Vec<String> = balanced.products.iter().map(|(f, _)| f.clone()).collect();
    let all_formulas: Vec<String> = r_formulas.iter().chain(p_formulas.iter()).cloned().collect();
    let r_coeffs: Vec<i64> = balanced.reactants.iter().map(|(_, c)| *c).collect();
    let p_coeffs: Vec<i64> = balanced.products.iter().map(|(_, c)| *c).collect();
    let mut molar_masses = Map::new();
    for f in &all_formulas {
        molar_masses.insert(f.clone(), json!(formula::molar_mass_of(f)?));
    }
    // Parse given amounts.
    let mut given: Vec<(String, f64)> = Vec::new();
    match args.get("given") {
        Some(Value::Object(map)) => {
            for (species, entry) in map {
                let sp = canonical_species(species, &all_formulas);
                let (moles, _) = parse_amount_entry(&sp, entry)?;
                given.push((sp, moles));
            }
        }
        Some(Value::Array(items)) => {
            for item in items {
                let obj = item.as_object().ok_or_else(|| ToolError::invalid("Each given item must be an object"))?;
                let species = obj.get("species").or_else(|| obj.get("formula")).and_then(Value::as_str).unwrap_or("");
                if species.is_empty() {
                    return Err(ToolError::invalid("Each given item needs 'species'"));
                }
                let sp = canonical_species(species, &all_formulas);
                let (moles, _) = parse_amount_entry(&sp, item)?;
                given.push((sp, moles));
            }
        }
        _ => {
            if let Some(species) = arg_str(args, &["species", "reactant", "substance"]) {
                let sp = canonical_species(&species, &all_formulas);
                let amount = arg_f64(args, &["amount", "moles", "grams", "mass"]).unwrap_or(1.0);
                let unit = arg_str(args, &["unit"]).unwrap_or_else(|| "mol".to_string());
                let moles = if unit.starts_with('g') { amount / formula::molar_mass_of(&sp)? } else { amount };
                given.push((sp, moles));
            } else {
                return Err(ToolError::invalid("'given' amounts are required"));
            }
        }
    }
    if given.is_empty() {
        return Err(ToolError::invalid("'given' amounts are required"));
    }
    // Limiting reagent ratio.
    let mut limiting: Option<(String, f64)> = None;
    let mut given_records = Vec::new();
    let mut consumed: BTreeMap<String, f64> = BTreeMap::new();
    for (sp, moles) in &given {
        let coeff = if let Some(idx) = r_formulas.iter().position(|f| f == sp) {
            r_coeffs[idx]
        } else if let Some(idx) = p_formulas.iter().position(|f| f == sp) {
            p_coeffs[idx]
        } else {
            return Err(ToolError::new("species_not_in_equation", format!("Species {sp} is not in the equation")));
        };
        let ratio = moles / coeff as f64;
        if limiting.as_ref().map(|(_, r)| ratio < *r).unwrap_or(true) {
            limiting = Some((sp.clone(), ratio));
        }
        consumed.insert(sp.clone(), coeff as f64);
    }
    let (limiting_species, limiting_ratio) = limiting.unwrap();
    let mm_of = |f: &str| formula::molar_mass_of(f).unwrap_or(0.0);
    for (sp, moles) in &given {
        let coeff = consumed.get(sp).copied().unwrap_or(1.0);
        let used = coeff * limiting_ratio;
        let remaining = (moles - used).max(0.0);
        let mm = mm_of(sp);
        given_records.push(json!({
            "species": sp,
            "display": format_formula_unicode(sp),
            "moles": round8(*moles),
            "grams": round8(moles * mm),
            "coefficient": coeff,
            "limiting": *sp == limiting_species,
            "consumed_moles": round8(used),
            "remaining_moles": round8(remaining),
            "remaining_grams": round8(remaining * mm),
        }));
    }
    let mut excess = Map::new();
    for (sp, moles) in &given {
        if *sp == limiting_species {
            continue;
        }
        let coeff = consumed.get(sp).copied().unwrap_or(1.0);
        let remaining = (moles - coeff * limiting_ratio).max(0.0);
        excess.insert(sp.clone(), json!({"moles": round8(remaining), "grams": round8(remaining * mm_of(sp))}));
    }
    let target_species = arg_str(args, &["target", "product", "find"]).map(|t| canonical_species(&t, &all_formulas));
    let mut target_json = Value::Null;
    let mut answer = String::new();
    let mut theoretical_yield = None;
    let mut summary = String::new();
    if let Some(target) = target_species {
        let (coeff, side) = if let Some(idx) = p_formulas.iter().position(|f| f == &target) {
            (p_coeffs[idx], "product")
        } else if let Some(idx) = r_formulas.iter().position(|f| f == &target) {
            (r_coeffs[idx], "reactant")
        } else {
            return Err(ToolError::new("species_not_in_equation", format!("Target {target} is not in the equation")));
        };
        let _ = side;
        let mm = mm_of(&target);
        let moles = coeff as f64 * limiting_ratio;
        let grams = moles * mm;
        theoretical_yield = Some(grams);
        let particles = moles * 6.02214076e23;
        let state = ambient_state(&target);
        let volume_l_stp = if state == "g" { Some(moles * 22.414) } else { None };
        let volume_l = volume_l_stp;
        target_json = json!({
            "species": target,
            "display": format_formula_unicode(&target),
            "coefficient": coeff,
            "moles": round8(moles),
            "grams": round8(grams),
            "mass_g": round_to6(grams),
            "particles": particles,
            "volume_l": volume_l,
            "volume_l_stp": volume_l_stp,
            "state": state,
            "molar_mass": mm,
        });
        let fmt = fmt_sig_keep(grams, 3);
        answer = format!("{fmt} g");
        summary = format!("{} from {}: {fmt} g", format_formula_unicode(&target), format_formula_unicode(&limiting_species));
    } else {
        answer = format!("Limiting reagent: {}", format_formula_unicode(&limiting_species));
        summary = format!("Limiting reagent: {}", format_formula_unicode(&limiting_species));
    }
    let mut percent_yield = Value::Null;
    if let (Some(actual), Some(theoretical)) = (arg_f64(args, &["actual_yield_g", "actual_yield"]), theoretical_yield) {
        if theoretical > 0.0 {
            percent_yield = json!(round_to6(actual / theoretical * 100.0));
        }
    }
    let balanced_equation = format!(
        "{} -> {}",
        format_side(&r_formulas, &r_coeffs, None),
        format_side(&p_formulas, &p_coeffs, None)
    );
    let equation_unicode = format!(
        "{} → {}",
        format_side(&r_formulas, &r_coeffs, None),
        format_side(&p_formulas, &p_coeffs, None)
    );
    let mut map = Map::new();
    map.insert("equation".into(), json!(equation_unicode));
    map.insert("balanced_equation".into(), json!(balanced_equation));
    map.insert("latex".into(), json!(format!("\\ce{{{balanced_equation}}}")));
    map.insert("reactants".into(), json!(r_formulas));
    map.insert("products".into(), json!(p_formulas));
    map.insert("coefficients".into(), json!(balanced.coefficients));
    map.insert("given".into(), json!(given_records));
    let single_given = given.len() == 1;
    map.insert("limiting_reagent".into(), if single_given { Value::Null } else { json!(format_formula_unicode(&limiting_species)) });
    map.insert("limiting_reagent_species".into(), json!(limiting_species));
    map.insert("excess".into(), Value::Object(excess));
    map.insert("target".into(), target_json);
    map.insert("theoretical_yield_g".into(), theoretical_yield.map(|v| json!(round8(v))).unwrap_or(Value::Null));
    map.insert("percent_yield".into(), percent_yield);
    map.insert("answer".into(), json!(answer));
    map.insert("formatted".into(), json!(answer));
    map.insert("molar_masses".into(), Value::Object(molar_masses));
    map.insert(
        "steps".into(),
        json!([
            {"rule": "Balance the equation", "detail": balanced_equation},
            {"rule": "Convert the given amount to moles", "detail": format!("Limiting reagent: {limiting_species}")},
            {"rule": "Use the stoichiometric ratio", "detail": answer},
        ]),
    );
    map.insert("summary".into(), json!(summary));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("stoichiometry"));
    Ok(Value::Object(map))
}

fn round8(v: f64) -> f64 {
    (v * 1e8).round() / 1e8
}

fn round_to6(v: f64) -> f64 {
    (v * 1e6).round() / 1e6
}

fn canonical_species(name: &str, formulas: &[String]) -> String {
    let cleaned = name.trim().trim_matches(|c: char| c == '(' || c == ')');
    let normalized = formula::normalize_formula_unicode(cleaned);
    let without_state = normalized
        .trim_end_matches("(aq)")
        .trim_end_matches("(s)")
        .trim_end_matches("(l)")
        .trim_end_matches("(g)")
        .to_string();
    for f in formulas {
        if f == &without_state || f.eq_ignore_ascii_case(&without_state) {
            return f.clone();
        }
    }
    // Match by element counts.
    if let Ok(target) = parse_formula(&without_state) {
        for f in formulas {
            if let Ok(p) = parse_formula(f) {
                if p.elements == target.elements {
                    return f.clone();
                }
            }
        }
    }
    without_state
}

// ---------------------------------------------------------------------------
// Net ionic equations
// ---------------------------------------------------------------------------

fn ion_display(cation: Option<&Cation>, anion: Option<&Anion>, formula_text: &str) -> String {
    let (core, charge) = if let Some(c) = cation {
        if data::is_element(&c.formula) || c.formula.chars().count() <= 2 && !c.formula.chars().any(|ch| ch.is_ascii_digit()) {
            (c.formula.clone(), c.charge)
        } else {
            (c.formula.clone(), c.charge)
        }
    } else if let Some(a) = anion {
        (a.formula.clone(), a.charge)
    } else {
        (formula_text.to_string(), 0)
    };
    let sub = format_formula_unicode(&core);
    if charge == 0 {
        return sub;
    }
    let mag = charge.abs();
    let sign = if charge > 0 { '⁺' } else { '⁻' };
    if mag == 1 {
        format!("{sub}{sign}")
    } else {
        let digit = char::from_digit(mag as u32, 10).unwrap_or('1');
        let sup = match digit {
            '1' => '¹', '2' => '²', '3' => '³', '4' => '⁴', '5' => '⁵', '6' => '⁶', '7' => '⁷', '8' => '⁸', '9' => '⁹', _ => '⁰',
        };
        format!("{sub}{sup}{sign}")
    }
}

fn is_strong_electrolyte(formula_text: &str) -> bool {
    if formula_text == "H2O" || data::is_element(formula_text) {
        return false;
    }
    if let Some(acid) = acid_record(formula_text) {
        return acid.get("strong").and_then(Value::as_bool).unwrap_or(false);
    }
    if matches!(formula_text, "HCl" | "HBr" | "HI" | "HNO3" | "H2SO4" | "HClO4" | "HClO3") {
        return true;
    }
    if let Some((cation, anion)) = decompose_compound(formula_text) {
        if anion.formula == "OH" {
            return is_alkali_or_ammonium(&cation.formula) || matches!(cation.formula.as_str(), "Ca" | "Ba" | "Sr");
        }
        return is_soluble(formula_text);
    }
    false
}

fn state_suffix(formula_text: &str) -> &'static str {
    if formula_text == "H2O" {
        return "(l)";
    }
    if matches!(formula_text, "CO2" | "SO2" | "H2S" | "NH3" | "H2" | "O2" | "Cl2" | "Br2" | "F2" | "N2") {
        return "(g)";
    }
    if is_soluble(formula_text) && decompose_compound(formula_text).is_some() {
        return "(aq)";
    }
    "(s)"
}

/// Expand a species into (ion display, coefficient) pairs for the ionic equation.
fn dissociate(formula_text: &str, coefficient: i64) -> Vec<(String, i64)> {
    if !is_strong_electrolyte(formula_text) {
        return vec![(format!("{formula_text}{}", state_suffix(formula_text)), coefficient)];
    }
    if let Some((cation, anion)) = decompose_compound(formula_text) {
        let cc = cation.charge.abs().max(1) as i64;
        let ac = anion.charge.abs().max(1) as i64;
        let g = gcd(cc, ac);
        let n_cat = ac / g;
        let n_an = cc / g;
        if n_cat == coefficient && n_an == coefficient {
            return vec![
                (ion_display(Some(&cation), None, &cation.formula), n_cat),
                (ion_display(None, Some(&anion), &anion.formula), n_an),
            ];
        }
        // General case: each formula unit gives n_cat cations and n_an anions.
        return vec![
            (ion_display(Some(&cation), None, &cation.formula), coefficient * n_cat),
            (ion_display(None, Some(&anion), &anion.formula), coefficient * n_an),
        ];
    }
    // Acids: H+ + anion
    if let Some((anion, charge)) = acid_anion(formula_text) {
        let h_count = -charge;
        let anion_obj = Anion { formula: anion.clone(), charge };
        return vec![
            ("H⁺".to_string(), coefficient * h_count as i64),
            (ion_display(None, Some(&anion_obj), &anion), coefficient),
        ];
    }
    vec![(formula_text.to_string(), coefficient)]
}

fn format_ionic_side(items: &[(String, i64)], with_state: bool) -> String {
    items
        .iter()
        .map(|(ion, coeff)| {
            let coef = if *coeff == 1 { String::new() } else { coeff.to_string() };
            let state = if with_state {
                if ion.contains('⁺') || ion.contains('⁻') {
                    "(aq)"
                } else if ion.ends_with("(s)") || ion.ends_with("(l)") || ion.ends_with("(g)") {
                    ""
                } else {
                    "(s)"
                }
            } else {
                ""
            };
            format!("{coef}{ion}{state}")
        })
        .collect::<Vec<_>>()
        .join(" + ")
}

fn combine_ions(items: &[(String, i64)]) -> Vec<(String, i64)> {
    let mut out: Vec<(String, i64)> = Vec::new();
    for (ion, coeff) in items {
        if let Some(entry) = out.iter_mut().find(|(k, _)| k == ion) {
            entry.1 += coeff;
        } else {
            out.push((ion.clone(), *coeff));
        }
    }
    out.into_iter().filter(|(_, c)| *c != 0).collect()
}

pub fn net_ionic_equation(args: &Value) -> Result<Value, ToolError> {
    let equation_text = require_text(args, &["equation", "input"], "equation")?;
    let balanced = balance_equation(&equation_text)?;
    let r_formulas: Vec<String> = balanced.reactants.iter().map(|(f, _)| f.clone()).collect();
    let p_formulas: Vec<String> = balanced.products.iter().map(|(f, _)| f.clone()).collect();
    let r_coeffs: Vec<i64> = balanced.reactants.iter().map(|(_, c)| *c).collect();
    let p_coeffs: Vec<i64> = balanced.products.iter().map(|(_, c)| *c).collect();
    let molecular = format!(
        "{} → {}",
        format_side(&r_formulas, &r_coeffs, None),
        format_side(&p_formulas, &p_coeffs, None)
    );
    let balanced_plain = format!(
        "{} -> {}",
        format_side(&r_formulas, &r_coeffs, None),
        format_side(&p_formulas, &p_coeffs, None)
    );
    // Complete ionic: dissociate strong electrolytes.
    let mut lhs_ions: Vec<(String, i64)> = Vec::new();
    let mut rhs_ions: Vec<(String, i64)> = Vec::new();
    let mut lhs_spectator_candidates: Vec<String> = Vec::new();
    let mut rhs_spectator_candidates: Vec<String> = Vec::new();
    for (f, c) in r_formulas.iter().zip(r_coeffs.iter()) {
        let parts = dissociate(f, *c);
        for (ion, coeff) in parts {
            if ion.ends_with('⁺') || ion.ends_with('⁻') {
                lhs_spectator_candidates.push(ion.clone());
            }
            lhs_ions.push((ion, coeff));
        }
    }
    for (f, c) in p_formulas.iter().zip(p_coeffs.iter()) {
        let parts = dissociate(f, *c);
        for (ion, coeff) in parts {
            if ion.ends_with('⁺') || ion.ends_with('⁻') {
                rhs_spectator_candidates.push(ion.clone());
            }
            rhs_ions.push((ion, coeff));
        }
    }
    let lhs_combined = combine_ions(&lhs_ions);
    let rhs_combined = combine_ions(&rhs_ions);
    // Spectators appear unchanged on both sides.
    let mut spectators: Vec<String> = Vec::new();
    for ion in &lhs_spectator_candidates {
        if rhs_spectator_candidates.contains(ion) && !spectators.contains(ion) {
            spectators.push(ion.clone());
        }
    }
    let lhs_net: Vec<(String, i64)> = lhs_combined
        .iter()
        .filter(|(ion, _)| !spectators.contains(ion))
        .cloned()
        .collect();
    let rhs_net: Vec<(String, i64)> = rhs_combined
        .iter()
        .filter(|(ion, _)| !spectators.contains(ion))
        .cloned()
        .collect();
    let no_net = lhs_net.is_empty() && rhs_net.is_empty();
    let net_ionic = if no_net {
        "No net ionic reaction".to_string()
    } else {
        format!("{} → {}", format_ionic_side(&lhs_net, false), format_ionic_side(&rhs_net, false))
    };
    let net_ascii = if no_net {
        "No net ionic reaction".to_string()
    } else {
        let conv = |items: &[(String, i64)]| -> String {
            items
                .iter()
                .map(|(ion, coeff)| {
                    let coef = if *coeff == 1 { String::new() } else { coeff.to_string() };
                    let plain = ion
                        .replace('⁺', "+")
                        .replace('⁻', "-")
                        .replace('₀', "0").replace('₁', "1").replace('₂', "2").replace('₃', "3").replace('₄', "4")
                        .replace('₅', "5").replace('₆', "6").replace('₇', "7").replace('₈', "8").replace('₉', "9");
                    format!("{coef}{plain}")
                })
                .collect::<Vec<_>>()
                .join(" + ")
        };
        format!("{} -> {}", conv(&lhs_net), conv(&rhs_net))
    };
    let complete_ionic = format!(
        "{} → {}",
        format_ionic_side(&lhs_combined, true),
        format_ionic_side(&rhs_combined, true)
    );
    let net_names: Vec<String> = lhs_net
        .iter()
        .chain(rhs_net.iter())
        .map(|(ion, _)| ion.clone())
        .collect();
    let mut map = Map::new();
    map.insert("molecular".into(), json!(molecular));
    map.insert("balanced_equation".into(), json!(balanced_plain));
    map.insert("latex".into(), json!(format!("\\ce{{{balanced_plain}}}")));
    map.insert("complete_ionic".into(), json!(complete_ionic));
    map.insert("net_ionic".into(), json!(net_ionic));
    map.insert("net_ionic_plain".into(), json!(net_ionic));
    map.insert("net_ionic_ascii".into(), json!(net_ascii));
    map.insert("net_ionic_latex".into(), json!(format!("\\ce{{{net_ascii}}}")));
    map.insert("net_ionic_names".into(), json!(net_names));
    map.insert("spectator_ions".into(), json!(spectators));
    map.insert("no_net_reaction".into(), json!(no_net));
    map.insert("summary".into(), json!(format!("Net ionic: {net_ionic}")));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("net_ionic_equation"));
    Ok(Value::Object(map))
}

// ---------------------------------------------------------------------------
// Product prediction
// ---------------------------------------------------------------------------

struct Prediction {
    reaction_type: String,
    products: Vec<String>,
    certainty: String,
    explanation: String,
    rules: Vec<String>,
    no_reaction: bool,
    cannot_predict: bool,
}

fn pred(reaction_type: &str, products: &[&str], certainty: &str, explanation: String, rules: &[&str]) -> Prediction {
    Prediction {
        reaction_type: reaction_type.to_string(),
        products: products.iter().map(|s| s.to_string()).collect(),
        certainty: certainty.to_string(),
        explanation,
        rules: rules.iter().map(|s| s.to_string()).collect(),
        no_reaction: false,
        cannot_predict: false,
    }
}

fn no_reaction(explanation: String, rules: &[&str]) -> Prediction {
    Prediction {
        reaction_type: "no reaction".to_string(),
        products: Vec::new(),
        certainty: "high".to_string(),
        explanation,
        rules: rules.iter().map(|s| s.to_string()).collect(),
        no_reaction: true,
        cannot_predict: false,
    }
}

fn cannot_predict(explanation: String) -> Prediction {
    Prediction {
        reaction_type: "unknown".to_string(),
        products: Vec::new(),
        certainty: "none".to_string(),
        explanation,
        rules: Vec::new(),
        no_reaction: false,
        cannot_predict: true,
    }
}

fn is_hydrocarbon_or_organic(formula_text: &str) -> Option<&'static str> {
    let parsed = parse_formula(formula_text).ok()?;
    let c = *parsed.elements.get("C")?;
    let h = *parsed.elements.get("H").unwrap_or(&0);
    let o = *parsed.elements.get("O").unwrap_or(&0);
    if h == 0 || parsed.elements.len() > 3 || parsed.elements.keys().any(|k| k != "C" && k != "H" && k != "O") {
        return None;
    }
    let _ = c;
    if o == 0 {
        Some("hydrocarbon")
    } else {
        Some("organic compound")
    }
}

fn try_combustion(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    let o2_idx = reactants.iter().position(|f| f == "O2")?;
    let fuel = reactants[1 - o2_idx].clone();
    if fuel == "O2" {
        return None;
    }
    if let Some(kind) = is_hydrocarbon_or_organic(&fuel) {
        return Some(pred(
            "combustion",
            &["CO2", "H2O"],
            "high",
            format!("Complete combustion of the {kind} {fuel} in excess oxygen gives carbon dioxide and water."),
            &["combustion"],
        ));
    }
    let products: &[&str] = match fuel.as_str() {
        "C" => &["CO2"],
        "H2" => &["H2O"],
        "S" => &["SO2"],
        "NH3" => &["NO", "H2O"],
        _ => return None,
    };
    Some(pred(
        "combustion",
        products,
        "high",
        format!("{fuel} burns in oxygen to form {}.", products.join(" and ")),
        &["combustion", "element oxidation"],
    ))
}

fn try_acid_base(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        if let (Some((anion, charge)), Some(cation)) = (acid_anion(&reactants[i]), base_cation(&reactants[j])) {
            let salt = compose_formula(&cation.formula, cation.charge, &anion, charge);
            return Some(pred(
                "neutralisation",
                &[&salt, "H2O"],
                "high",
                format!("Acid–base neutralisation: {} + {} → {} + water.", reactants[i], reactants[j], salt),
                &["acid–base neutralisation"],
            ));
        }
    }
    None
}

fn try_acid_carbonate(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        let Some((anion, charge)) = acid_anion(&reactants[i]) else { continue };
        let other = &reactants[j];
        if other.contains("HCO3") {
            let cation_part = other.trim_end_matches("HCO3");
            let cation = Cation { formula: cation_part.to_string(), charge: 1 };
            let salt = compose_formula(&cation.formula, cation.charge, &anion, charge);
            return Some(pred(
                "double replacement (gas formation)",
                &[&salt, "H2O", "CO2"],
                "high",
                format!("{} reacts with the bicarbonate {} to release carbon dioxide and water.", reactants[i], other),
                &["acid–carbonate", "gas formation"],
            ));
        }
        if other.contains("CO3") {
            let cation_part = other.trim_end_matches("CO3").trim_end_matches(')');
            let cation_charge = if other.starts_with("Ca") || other.starts_with("Mg") || other.starts_with("Ba") {
                2
            } else if other.contains('(') {
                other.matches('(').count() as i32 + 1
            } else {
                1
            };
            let cation = Cation { formula: cation_part.to_string(), charge: cation_charge };
            let salt = compose_formula(&cation.formula, cation.charge, &anion, charge);
            return Some(pred(
                "double replacement (gas formation)",
                &[&salt, "H2O", "CO2"],
                "high",
                format!("{} reacts with the carbonate {} to release carbon dioxide and water.", reactants[i], other),
                &["acid–carbonate", "gas formation"],
            ));
        }
        if let Some(cation_str) = other.strip_suffix("SO3") {
            let cation = Cation { formula: cation_str.to_string(), charge: 1 };
            let salt = compose_formula(&cation.formula, cation.charge, &anion, charge);
            return Some(pred("double replacement (gas formation)", &[&salt, "H2O", "SO2"], "medium",
                format!("{} reacts with the sulfite {} to release sulfur dioxide.", reactants[i], other),
                &["acid–sulfite", "gas formation"]));
        }
        if let Some(cation_str) = other.strip_suffix("S") {
            if !cation_str.is_empty() && data::is_element(cation_str) {
                let cation = Cation { formula: cation_str.to_string(), charge: preferred_charge(cation_str) };
                let salt = compose_formula(&cation.formula, cation.charge, &anion, charge);
                return Some(pred("acid–sulfide", &[&salt, "H2S"], "high",
                    format!("{} reacts with the sulfide {} to release hydrogen sulfide.", reactants[i], other),
                    &["acid–sulfide", "gas formation"]));
            }
        }
    }
    None
}

fn try_acid_metal(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        let Some((anion, charge)) = acid_anion(&reactants[i]) else { continue };
        let metal = &reactants[j];
        if !data::is_element(metal) || !is_metal_element(metal) {
            continue;
        }
        let metal_idx = activity_index(metal);
        let hydrogen_idx = activity_index("H");
        if let (Some(m), Some(h)) = (metal_idx, hydrogen_idx) {
            if m < h {
                let pc = preferred_charge(metal);
                let salt = compose_formula(metal, pc, &anion, charge);
                return Some(pred("single replacement", &[&salt, "H2"], "high",
                    format!("{metal} is above hydrogen in the activity series and displaces it from {}.", reactants[i]),
                    &["activity series", "single replacement"]));
            }
            return Some(no_reaction(
                format!("{metal} is below hydrogen in the activity series, so it does not displace hydrogen from {}.", reactants[i]),
                &["activity series"],
            ));
        }
    }
    None
}

fn try_acid_oxide(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        let Some((anion, charge)) = acid_anion(&reactants[i]) else { continue };
        let oxide = &reactants[j];
        // Metal oxide: M2O / MO / M2O3 etc.
        if let Ok(parsed) = parse_formula(oxide) {
            if parsed.elements.len() == 2 && parsed.elements.contains_key("O") {
                let metal = parsed.elements.keys().find(|k| *k != "O")?.clone();
                let o_count = parsed.elements["O"];
                let m_count = parsed.elements[&metal];
                let pc = (2 * o_count / m_count.max(1)) as i32;
                let salt = compose_formula(&metal, pc.max(1), &anion, charge);
                return Some(pred("acid–oxide", &[&salt, "H2O"], "high",
                    format!("{} reacts with the metal oxide {} to form {} and water.", reactants[i], oxide, salt),
                    &["acid–oxide"]));
            }
        }
    }
    None
}

fn try_base_oxide(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        let Some(cation) = base_cation(&reactants[i]) else { continue };
        let oxide = &reactants[j];
        let anion = match oxide.as_str() {
            "CO2" => Anion { formula: "CO3".into(), charge: -2 },
            "SO2" => Anion { formula: "SO3".into(), charge: -2 },
            "SO3" => Anion { formula: "SO4".into(), charge: -2 },
            "N2O5" => Anion { formula: "NO3".into(), charge: -1 },
            "P4O10" | "P2O5" => Anion { formula: "PO4".into(), charge: -3 },
            _ => continue,
        };
        let salt = compose_formula(&cation.formula, cation.charge, &anion.formula, anion.charge);
        return Some(pred("base–oxide", &[&salt, "H2O"], "high",
            format!("{} absorbs {} to form {} and water.", reactants[i], oxide, salt),
            &["base–oxide"]));
    }
    None
}

fn element_of(formula_text: &str) -> Option<String> {
    if data::is_element(formula_text) {
        return Some(formula_text.to_string());
    }
    if let Some(rest) = formula_text.strip_suffix('2') {
        if data::is_element(rest) {
            return Some(rest.to_string());
        }
    }
    None
}

fn try_synthesis(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    let a = &reactants[0];
    let b = &reactants[1];
    // Metal oxide + water -> hydroxide.
    for (oxide, water) in [(a, b), (b, a)] {
        if water == "H2O" {
            if let Ok(parsed) = parse_formula(oxide) {
                if parsed.elements.len() == 2 && parsed.elements.contains_key("O") {
                    let metal = parsed.elements.keys().find(|k| *k != "O")?.clone();
                    if is_metal_element(&metal) || matches!(metal.as_str(), "Li" | "Na" | "K" | "Ca" | "Ba" | "Mg") {
                        let o_count = parsed.elements["O"];
                        let m_count = parsed.elements[&metal];
                        let charge = (2 * o_count / m_count.max(1)) as i32;
                        let formula = if charge == 1 {
                            format!("{metal}OH")
                        } else {
                            format!("{metal}(OH){charge}")
                        };
                        return Some(pred("synthesis", &[&formula], "high",
                            format!("{} reacts with water to form {}.", oxide, formula),
                            &["synthesis", "oxide hydration"]));
                    }
                }
            }
            // Non-metal oxides + water -> oxoacid.
            let acid = match (a.as_str(), b.as_str()) {
                ("CO2", _) | (_, "CO2") => Some("H2CO3"),
                ("SO2", _) | (_, "SO2") => Some("H2SO3"),
                ("SO3", _) | (_, "SO3") => Some("H2SO4"),
                ("N2O5", _) | (_, "N2O5") => Some("HNO3"),
                _ => None,
            };
            if let Some(acid) = acid {
                let other = if a == "H2O" { b } else { a };
                return Some(pred("synthesis", &[acid], "high",
                    format!("{other} reacts with water to form {acid}."),
                    &["synthesis", "non-metal oxide hydration"]));
            }
        }
    }
    // Two elements (including diatomic gases O2, H2, Cl2 ...) -> binary compound.
    let elem_a = data::is_element(a);
    let elem_b = data::is_element(b);
    let atom_a = element_of(a);
    let atom_b = element_of(b);
    if elem_a && elem_b {
        // Special molecules.
        let special: Option<(&str, &str)> = match (a.as_str(), b.as_str()) {
            ("H2", "O2") | ("O2", "H2") => Some(("H2O", "hydrogen and oxygen form water")),
            ("H2", "Cl2") | ("Cl2", "H2") => Some(("HCl", "hydrogen and chlorine form hydrogen chloride")),
            ("H2", "N2") | ("N2", "H2") => Some(("NH3", "nitrogen and hydrogen form ammonia")),
            ("H2", "F2") | ("F2", "H2") => Some(("HF", "hydrogen and fluorine form hydrogen fluoride")),
            ("H2", "Br2") | ("Br2", "H2") => Some(("HBr", "hydrogen and bromine form hydrogen bromide")),
            ("H2", "I2") | ("I2", "H2") => Some(("HI", "hydrogen and iodine form hydrogen iodide")),
            ("H2", "S") | ("S", "H2") => Some(("H2S", "hydrogen and sulfur form hydrogen sulfide")),
            ("C", "O2") | ("O2", "C") => Some(("CO2", "carbon burns in oxygen to form carbon dioxide")),
            _ => None,
        };
        if let Some((formula, why)) = special {
            return Some(pred("synthesis", &[formula], "high", format!("{why}."), &["synthesis"]));
        }
        // Metal + nonmetal: use preferred cation charge and anion charge.
        let (metal, nonmetal) = if is_metal_element(a) { (a, b) } else if is_metal_element(b) { (b, a) } else { (a, b) };
        let anion_charge = data::reaction().get("monatomic_anions").and_then(|m| m.get(nonmetal.as_str())).and_then(Value::as_i64);
        if let Some(ac) = anion_charge {
            let pc = if metal == "Fe" && nonmetal == "O" { 3 } else { preferred_charge(metal) };
            let formula = compose_formula(metal, pc, nonmetal, ac as i32);
            return Some(pred("synthesis", &[&formula], "high",
                format!("{metal} combines with {nonmetal} to form {formula}."),
                &["synthesis", "ionic charges"]));
        }
    }
    let _ = (elem_a, elem_b);
    // Metal or non-metal element combined with a diatomic element gas.
    if let (Some(atom_a), Some(atom_b)) = (&atom_a, &atom_b) {
        if atom_a != atom_b {
            let (metal, nonmetal) = if is_metal_element(atom_a) { (atom_a.clone(), atom_b.clone()) } else if is_metal_element(atom_b) { (atom_b.clone(), atom_a.clone()) } else { (atom_a.clone(), atom_b.clone()) };
            let anion_charge = data::reaction().get("monatomic_anions").and_then(|m| m.get(nonmetal.as_str())).and_then(Value::as_i64);
            if let Some(ac) = anion_charge {
                let pc = if metal == "Fe" && nonmetal == "O" { 3 } else { preferred_charge(&metal) };
                let formula = compose_formula(&metal, pc, &nonmetal, ac as i32);
                return Some(pred("synthesis", &[&formula], "high",
                    format!("{} combines with {} to form {}.", reactants[0], reactants[1], formula),
                    &["synthesis", "ionic charges"]));
            }
        }
    }
    None
}

fn try_single_replacement(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    for (i, j) in [(0usize, 1usize), (1, 0)] {
        let metal = &reactants[i];
        let compound = &reactants[j];
        if data::is_element(metal) && is_metal_element(metal) {
            if let Some((cation, anion)) = decompose_compound(compound) {
                if matches!(anion.formula.as_str(), "Cl" | "Br" | "I" | "NO3" | "SO4" | "C2H3O2" | "CO3") {
                    let (m_idx, c_idx) = (activity_index(metal), activity_index(&cation.formula));
                    if let (Some(m), Some(c)) = (m_idx, c_idx) {
                        if m < c {
                            let pc = preferred_charge(metal);
                            let new_salt = compose_formula(metal, pc, &anion.formula, anion.charge);
                            return Some(pred("single replacement", &[&new_salt, &cation.formula], "high",
                                format!("{metal} is above {} in the activity series and displaces it from {}.", cation.formula, compound),
                                &["activity series", "single replacement"]));
                        }
                        return Some(no_reaction(
                            format!("{metal} is below {} in the activity series and cannot displace it from {}.", cation.formula, compound),
                            &["activity series"],
                        ));
                    }
                }
            }
        }
        // Halogen replacement: X2 + salt of Y-.
        if let Some(x_idx) = halogen_index(metal) {
            if let Some((cation, anion)) = decompose_compound(compound) {
                let y_formula = format!("{}2", anion.formula);
                if let Some(y_idx) = halogen_index(&y_formula) {
                    if x_idx < y_idx {
                        let new_salt = compose_formula(&cation.formula, cation.charge, &halogen_anion(metal), -1);
                        let displaced = format!("{}2", anion.formula);
                        return Some(pred("single replacement", &[&new_salt, &displaced], "high",
                            format!("{metal} is above {displaced} in the halogen activity series and displaces it from {compound}."),
                            &["activity series", "halogen replacement"]));
                    }
                    return Some(no_reaction(
                        format!("{metal} is below {y_formula} in the halogen activity series and cannot displace it from {compound}."),
                        &["activity series"],
                    ));
                }
            }
        }
    }
    None
}

fn halogen_anion(x2: &str) -> String {
    x2.trim_end_matches('2').to_string()
}

fn try_double_replacement(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    let (c1, a1) = decompose_compound(&reactants[0])?;
    let (c2, a2) = decompose_compound(&reactants[1])?;
    if c1.formula == c2.formula && a1.formula == a2.formula {
        return None;
    }
    // Water formation (H+ + OH-) is a neutralisation.
    let products_candidates = [
        (compose_formula(&c1.formula, c1.charge, &a2.formula, a2.charge), &c1, &a2),
        (compose_formula(&c2.formula, c2.charge, &a1.formula, a1.charge), &c2, &a1),
    ];
    let mut products: Vec<String> = Vec::new();
    let mut precipitates: Vec<String> = Vec::new();
    let mut gases: Vec<String> = Vec::new();
    for (formula, _, _) in &products_candidates {
        if formula == "H2O" {
            products.push("H2O".into());
            continue;
        }
        if formula == "H2CO3" {
            gases.push("CO2".into());
            if !products.contains(&"H2O".to_string()) {
                products.push("H2O".into());
            }
            continue;
        }
        if formula == "H2SO3" {
            gases.push("SO2".into());
            if !products.contains(&"H2O".to_string()) {
                products.push("H2O".into());
            }
            continue;
        }
        if formula == "H2S" {
            gases.push("H2S".into());
            continue;
        }
        if formula == "NH4OH" || formula == "NH3" {
            if !gases.contains(&"NH3".to_string()) {
                gases.push("NH3".into());
            }
            if !products.contains(&"H2O".to_string()) {
                products.push("H2O".into());
            }
            continue;
        }
        if is_soluble(formula) {
            products.push(formula.clone());
        } else {
            precipitates.push(formula.clone());
            products.push(formula.clone());
        }
    }
    products.extend(gases.iter().cloned());
    if precipitates.is_empty() && gases.is_empty() {
        return Some(no_reaction(
            format!("Both possible products ({}) are soluble, so no reaction occurs in aqueous solution.", products.join(" and ")),
            &["solubility rules"],
        ));
    }
    let explanation = if let Some(p) = precipitates.first() {
        format!("Exchange of ions forms the insoluble precipitate {p}.")
    } else {
        format!("Exchange of ions forms the gas {}.", gases.first().cloned().unwrap_or_default())
    };
    let reaction_type = if !precipitates.is_empty() { "double replacement (precipitation)" } else { "double replacement (gas formation)" };
    let refs: Vec<&str> = products.iter().map(|s| s.as_str()).collect();
    let mut p = pred(reaction_type, &refs, "high", explanation, &["double replacement", "solubility rules"]);
    // Remember precipitates for state annotation.
    if !precipitates.is_empty() {
        p.rules.push(format!("precipitate:{}", precipitates.join(",")));
    }
    Some(p)
}

fn try_redox(reactants: &[String]) -> Option<Prediction> {
    if reactants.len() != 2 {
        return None;
    }
    let has = |f: &str| reactants.iter().any(|r| r == f);
    let acid = if has("HCl") { Some("HCl") } else if has("HBr") { Some("HBr") } else if has("H2SO4") { Some("H2SO4") } else { None };
    if let Some(acid) = acid {
        let anion = match acid {
            "HCl" => ("Cl", -1, "Cl2"),
            "HBr" => ("Br", -1, "Br2"),
            _ => ("SO4", -2, "SO2"),
        };
        if has("KMnO4") {
            let products: Vec<&str> = vec!["KCl", "MnCl2", "Cl2", "H2O"];
            let _ = anion;
            return Some(pred("redox", &products, "high",
                "Permanganate oxidises chloride in acidic solution to chlorine while Mn(VII) is reduced to Mn(II).".into(),
                &["redox", "permanganate"]));
        }
        if has("K2Cr2O7") {
            return Some(pred("redox", &["KCl", "CrCl3", "Cl2", "H2O"], "high",
                "Dichromate oxidises chloride in acidic solution to chlorine while Cr(VI) is reduced to Cr(III).".into(),
                &["redox", "dichromate"]));
        }
        if has("MnO2") {
            return Some(pred("redox", &["MnCl2", "Cl2", "H2O"], "high",
                "Manganese dioxide oxidises chloride in concentrated acid to chlorine.".into(),
                &["redox", "manganese dioxide"]));
        }
        let _ = anion;
    }
    if has("HNO3") || has("H2SO4") {
        // Concentrated acid + metal reactions are condition dependent.
        return None;
    }
    None
}

fn try_decomposition(reactants: &[String], conditions: &str) -> Option<Prediction> {
    if reactants.len() != 1 {
        return None;
    }
    let f = &reactants[0];
    // Carbonates -> oxide + CO2
    if let Some(rest) = f.strip_suffix("CO3") {
        if rest.is_empty() {
            return Some(pred("decomposition", &["CO2"], "high", "Carbonic acid decomposes to carbon dioxide and water.".into(), &["decomposition"]));
        }
        let sym = rest.trim_end_matches(')').to_string();
        let cation = Cation { formula: sym.clone(), charge: preferred_charge(&sym) };
        let oxide = compose_formula(&cation.formula, cation.charge, "O", -2);
        return Some(pred("decomposition", &[&oxide, "CO2"], "high",
            format!("{f} decomposes thermally to {oxide} and carbon dioxide."),
            &["decomposition", "carbonate"]));
    }
    // Hydrogen carbonates -> carbonate + CO2 + H2O
    if let Some(rest) = f.strip_suffix("HCO3") {
        let cation = Cation { formula: rest.to_string(), charge: preferred_charge(rest) };
        let carbonate = compose_formula(&cations_first(&cation), cation.charge, "CO3", -2);
        return Some(pred("decomposition", &[&carbonate, "CO2", "H2O"], "high",
            format!("{f} decomposes on heating to {carbonate}, carbon dioxide and water."),
            &["decomposition", "bicarbonate"]));
    }
    // Chlorates -> chloride + O2
    if let Some(rest) = f.strip_suffix("ClO3") {
        let cation = Cation { formula: rest.to_string(), charge: preferred_charge(rest) };
        let chloride = compose_formula(&cations_first(&cation), cation.charge, "Cl", -1);
        return Some(pred("decomposition", &[&chloride, "O2"], "high",
            format!("{f} decomposes on heating to {chloride} and oxygen."),
            &["decomposition", "chlorate"]));
    }
    if f == "H2O2" {
        return Some(pred("decomposition", &["H2O", "O2"], "high",
            "Hydrogen peroxide decomposes to water and oxygen.".into(), &["decomposition", "peroxide"]));
    }
    // Hydroxides -> oxide + water
    if let Some(cation) = base_cation(f) {
        if is_metal_element(&cation.formula) || matches!(cation.formula.as_str(), "Mg" | "Ca" | "Al" | "Fe" | "Cu" | "Zn") {
            let oxide = compose_formula(&cations_first(&cation), cation.charge, "O", -2);
            return Some(pred("decomposition", &[&oxide, "H2O"], "medium",
                format!("{f} decomposes on heating to {oxide} and water."),
                &["decomposition", "hydroxide"]));
        }
    }
    // Unstable oxoacids.
    match f.as_str() {
        "H2CO3" => return Some(pred("decomposition", &["CO2", "H2O"], "high", "Carbonic acid decomposes to carbon dioxide and water.".into(), &["decomposition"])),
        "H2SO3" => return Some(pred("decomposition", &["SO2", "H2O"], "high", "Sulfurous acid decomposes to sulfur dioxide and water.".into(), &["decomposition"])),
        "NH4OH" | "NH3·H2O" => return Some(pred("decomposition", &["NH3", "H2O"], "high", "Ammonium hydroxide releases ammonia and water.".into(), &["decomposition"])),
        _ => {}
    }
    let _ = conditions;
    None
}

fn cations_first(c: &Cation) -> String {
    c.formula.clone()
}

fn state_for_product(formula_text: &str, precipitates: &[String], reaction_type: &str) -> String {
    if precipitates.contains(&formula_text.to_string()) {
        return "s".into();
    }
    if matches!(formula_text, "CO2" | "SO2" | "H2S" | "NH3" | "H2" | "O2" | "Cl2" | "Br2" | "F2" | "N2" | "NO" | "NO2") {
        return "g".into();
    }
    if formula_text == "H2O" {
        return "l".into();
    }
    if reaction_type.starts_with("double replacement") || reaction_type == "neutralisation" || reaction_type == "single replacement" || reaction_type == "acid–carbonate" || reaction_type == "redox" {
        if is_soluble(formula_text) {
            return "aq".into();
        }
        return "s".into();
    }
    if data::is_element(formula_text) {
        return if matches!(formula_text, "Br2") { "l".into() } else { "s".into() };
    }
    ambient_state(formula_text).to_string()
}

pub fn predict_products(args: &Value) -> Result<Value, ToolError> {
    let input_raw = if let Some(r) = args.get("reactants") {
        match r {
            Value::String(s) => s.clone(),
            Value::Array(items) => items.iter().filter_map(|v| v.as_str()).collect::<Vec<_>>().join(" + "),
            _ => return Err(ToolError::invalid("'reactants' must be a string or a list")),
        }
    } else if let Some(eq) = args.get("equation").and_then(Value::as_str) {
        let cleaned = strip_math_wrappers(eq);
        let (left, _, _) = normalize_arrows(&cleaned);
        left
    } else {
        return Err(ToolError::invalid("'reactants' or 'equation' is required"));
    };
    let conditions = arg_str(args, &["conditions", "condition", "temperature"]).unwrap_or_default();
    let raw_tokens = split_side(&input_raw);
    let mut reactants: Vec<String> = Vec::new();
    for token in &raw_tokens {
        let (formula_text, _) = parse_species_token(token)?;
        reactants.push(formula_text);
    }
    if reactants.is_empty() {
        return Err(ToolError::invalid("No reactants found"));
    }
    let prediction: Prediction = if reactants.len() == 1 {
        try_decomposition(&reactants, &conditions)
            .unwrap_or_else(|| cannot_predict("No prediction rule matches these reactants; products cannot be predicted reliably from the built-in rules.".into()))
    } else if reactants.len() == 2 {
        try_combustion(&reactants)
            .or_else(|| try_acid_base(&reactants))
            .or_else(|| try_acid_carbonate(&reactants))
            .or_else(|| try_acid_metal(&reactants))
            .or_else(|| try_base_oxide(&reactants))
            .or_else(|| try_acid_oxide(&reactants))
            .or_else(|| try_synthesis(&reactants))
            .or_else(|| try_single_replacement(&reactants))
            .or_else(|| try_redox(&reactants))
            .or_else(|| try_double_replacement(&reactants))
            .unwrap_or_else(|| cannot_predict("No prediction rule matches these reactants; products cannot be predicted reliably from the built-in rules.".into()))
    } else {
        cannot_predict("No prediction rule matches these reactants; products cannot be predicted reliably from the built-in rules.".into())
    };

    let input_display: String = reactants.iter().map(|f| format_formula_unicode(f)).collect::<Vec<_>>().join(" + ");
    let mut map = Map::new();
    map.insert("input".into(), json!(input_raw));
    map.insert("reactants".into(), json!(reactants));
    if prediction.cannot_predict {
        map.insert("products".into(), json!([]));
        map.insert("reactant_names".into(), json!(reactants.iter().map(|f| species_name(f).0).collect::<Vec<_>>()));
        map.insert("product_names".into(), json!([]));
        map.insert("reactant_records".into(), json!([]));
        map.insert("product_records".into(), json!([]));
        map.insert("reaction_type".into(), json!("unknown"));
        map.insert("certainty".into(), json!("none"));
        map.insert("predicted".into(), json!(false));
        map.insert("no_reaction".into(), json!(false));
        map.insert("cannot_predict".into(), json!(true));
        map.insert("equation".into(), Value::Null);
        map.insert("equation_plain".into(), Value::Null);
        map.insert("equation_unicode".into(), Value::Null);
        map.insert("equation_display".into(), Value::Null);
        map.insert("equation_with_states".into(), Value::Null);
        map.insert("equation_with_states_display".into(), Value::Null);
        map.insert("latex".into(), Value::Null);
        map.insert("coefficients".into(), json!([]));
        map.insert("verified".into(), json!(false));
        map.insert("explanation".into(), json!(prediction.explanation));
        map.insert("rules".into(), json!(prediction.rules));
        map.insert("conditions".into(), json!(conditions));
        map.insert("summary".into(), json!(format!("Cannot predict the products of {input_display}: {}", prediction.explanation)));
        map.insert("ok".into(), json!(true));
        map.insert("tool".into(), json!("predict_products"));
        return Ok(Value::Object(map));
    }
    if prediction.no_reaction {
        map.insert("products".into(), json!([]));
        map.insert("reactant_names".into(), json!(reactants.iter().map(|f| species_name(f).0).collect::<Vec<_>>()));
        map.insert("product_names".into(), json!([]));
        map.insert("reactant_records".into(), json!([]));
        map.insert("product_records".into(), json!([]));
        map.insert("reaction_type".into(), json!("no reaction"));
        map.insert("certainty".into(), json!(prediction.certainty));
        map.insert("predicted".into(), json!(false));
        map.insert("no_reaction".into(), json!(true));
        map.insert("cannot_predict".into(), json!(false));
        map.insert("equation".into(), json!("No reaction"));
        map.insert("equation_plain".into(), json!("No reaction"));
        map.insert("equation_unicode".into(), json!("No reaction"));
        map.insert("equation_display".into(), json!("No reaction"));
        map.insert("equation_with_states".into(), json!("No reaction"));
        map.insert("equation_with_states_display".into(), json!("No reaction"));
        map.insert("latex".into(), Value::Null);
        map.insert("coefficients".into(), json!([]));
        map.insert("verified".into(), json!(true));
        map.insert("explanation".into(), json!(prediction.explanation));
        map.insert("rules".into(), json!(prediction.rules));
        map.insert("conditions".into(), json!(conditions));
        map.insert("summary".into(), json!(format!("No reaction: {input_display} — {}", prediction.explanation)));
        map.insert("ok".into(), json!(true));
        map.insert("tool".into(), json!("predict_products"));
        return Ok(Value::Object(map));
    }
    // Balance the predicted reaction.
    let (r_coeffs, p_coeffs) = direct_balance_reactants_products(&reactants, &prediction.products)
        .map_err(|e| ToolError::new("balance_error", format!("The predicted products could not be balanced: {}", e.message)))?;
    let precipitates: Vec<String> = prediction
        .rules
        .iter()
        .filter_map(|r| r.strip_prefix("precipitate:").map(|s| s.split(',').map(|x| x.to_string()).collect::<Vec<_>>()))
        .flatten()
        .collect();
    let mut product_records = Vec::new();
    let mut product_names = Vec::new();
    let mut states_vec = Vec::new();
    let mut display_parts = Vec::new();
    let mut display_state_parts = Vec::new();
    for (i, f) in prediction.products.iter().enumerate() {
        let coeff = p_coeffs[i];
        let state = state_for_product(f, &precipitates, &prediction.reaction_type);
        let (name, name_known) = species_name(f);
        product_names.push(name.clone());
        states_vec.push(state.clone());
        let coef = if coeff == 1 { String::new() } else { coeff.to_string() };
        let disp = format_formula_unicode(f);
        display_parts.push(format!("{coef}{disp}"));
        display_state_parts.push(format!("{coef}{disp}({state})"));
        product_records.push(json!({
            "formula": f, "display": disp, "coefficient": coeff, "state": state,
            "name": name, "name_known": name_known,
            "precipitate": precipitates.contains(f),
        }));
    }
    let reactant_display: Vec<String> = reactants
        .iter()
        .enumerate()
        .map(|(i, f)| {
            let c = r_coeffs[i];
            let coef = if c == 1 { String::new() } else { c.to_string() };
            format!("{coef}{}", format_formula_unicode(f))
        })
        .collect();
    let equation_display = format!("{} → {}", reactant_display.join(" + "), display_parts.join(" + "));
    let equation_display_states: Vec<String> = prediction
        .products
        .iter()
        .enumerate()
        .map(|(i, f)| {
            let c = p_coeffs[i];
            let coef = if c == 1 { String::new() } else { c.to_string() };
            if precipitates.contains(f) {
                format!("{coef}{}(s)", format_formula_unicode(f))
            } else {
                format!("{coef}{}", format_formula_unicode(f))
            }
        })
        .collect();
    let equation_field = format!("{} → {}", reactant_display.join(" + "), equation_display_states.join(" + "));
    let equation_plain_parts: Vec<String> = reactants
        .iter()
        .enumerate()
        .map(|(i, f)| {
            let c = r_coeffs[i];
            let coef = if c == 1 { String::new() } else { c.to_string() };
            format!("{coef}{f}")
        })
        .collect();
    let equation_plain = format!(
        "{} -> {}",
        equation_plain_parts.join(" + "),
        prediction
            .products
            .iter()
            .enumerate()
            .map(|(i, f)| {
                let c = p_coeffs[i];
                let coef = if c == 1 { String::new() } else { c.to_string() };
                if precipitates.contains(f) { format!("{coef}{f}(s)") } else { format!("{coef}{f}") }
            })
            .collect::<Vec<_>>()
            .join(" + ")
    );
    let equation_with_states = format!(
        "{} -> {}",
        equation_plain_parts.iter().enumerate().map(|(i, s)| format!("{s}({})", if reactants[i] == "H2O" { "l" } else { "aq" })).collect::<Vec<_>>().join(" + "),
        prediction.products.iter().enumerate().map(|(i, f)| {
            let c = p_coeffs[i];
            let coef = if c == 1 { String::new() } else { c.to_string() };
            format!("{coef}{f}({})", states_vec[i])
        }).collect::<Vec<_>>().join(" + ")
    );
    let equation_with_states_display = format!(
        "{} → {}",
        reactant_display.iter().enumerate().map(|(i, s)| format!("{s}({})", if reactants[i] == "H2O" { "l" } else { "aq" })).collect::<Vec<_>>().join(" + "),
        display_state_parts.join(" + ")
    );
    let reactant_names: Vec<String> = reactants.iter().map(|f| species_name(f).0).collect();
    map.insert("products".into(), json!(prediction.products));
    map.insert("reactant_names".into(), json!(reactant_names));
    map.insert("product_names".into(), json!(product_names));
    map.insert("product_records".into(), json!(product_records));
    map.insert("reaction_type".into(), json!(prediction.reaction_type));
    map.insert("certainty".into(), json!(prediction.certainty));
    map.insert("predicted".into(), json!(true));
    map.insert("no_reaction".into(), json!(false));
    map.insert("cannot_predict".into(), json!(false));
    let _ = equation_field;
    map.insert("equation".into(), json!(equation_plain.replace(" -> ", " → ")));
    map.insert("equation_plain".into(), json!(equation_plain));
    map.insert("equation_unicode".into(), json!(equation_display));
    map.insert("equation_display".into(), json!(equation_display));
    map.insert("equation_with_states".into(), json!(equation_with_states));
    map.insert("equation_with_states_display".into(), json!(equation_with_states_display));
    map.insert("latex".into(), json!(format!("\\ce{{{equation_plain}}}")));
    let mut coefficients: Vec<i64> = r_coeffs.clone();
    coefficients.extend(p_coeffs.iter().cloned());
    map.insert("coefficients".into(), json!(coefficients));
    map.insert("verified".into(), json!(true));
    map.insert("explanation".into(), json!(prediction.explanation));
    let rules: Vec<String> = prediction.rules.iter().filter(|r| !r.starts_with("precipitate:")).cloned().collect();
    map.insert("rules".into(), json!(rules));
    map.insert("conditions".into(), json!(conditions));
    let label = match prediction.reaction_type.as_str() {
        "neutralisation" => "Neutralisation",
        "double replacement (precipitation)" => "Double replacement (precipitation)",
        "double replacement (gas formation)" => "Double replacement (gas formation)",
        "single replacement" => "Single replacement",
        "combustion" => "Combustion",
        "synthesis" => "Synthesis",
        "decomposition" => "Decomposition",
        "redox" => "Redox",
        other => other,
    };
    map.insert("summary".into(), json!(format!("{label}: {equation_display}")));
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!("predict_products"));
    Ok(Value::Object(map))
}
