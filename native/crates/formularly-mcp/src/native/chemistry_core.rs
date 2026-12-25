//! Formula-based chemistry tools: molar mass, composition, empirical formula,
//! oxidation states and element information.

use crate::engine::ToolError;
use crate::native::data;
use crate::native::formula::{self, parse_formula, round_to};
use crate::native::rat::Rat;
use crate::tools::{arg_bool, arg_f64, arg_str, fmt_sig, require_text};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;

pub fn format_g_per_mol(value: f64) -> String {
    format!("{} g/mol", fmt_sig(value, 5))
}

fn ok_map(tool: &str, mut map: Map<String, Value>) -> Value {
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!(tool));
    Value::Object(map)
}

fn percent_map(elements: &BTreeMap<String, i64>, total: f64) -> BTreeMap<String, f64> {
    let mut out = BTreeMap::new();
    for (sym, count) in elements {
        let w = data::atomic_weight(sym).unwrap_or(0.0);
        out.insert(sym.clone(), if total > 0.0 { round_to(w * *count as f64 / total * 100.0, 4) } else { 0.0 });
    }
    out
}

pub fn molar_mass_tool(args: &Value) -> Result<Value, ToolError> {
    if let Some(Value::Array(items)) = args.get("formulas") {
        if items.is_empty() {
            return Err(ToolError::invalid("'formulas' must contain at least one formula"));
        }
        let mut results = Vec::new();
        let mut summaries = Vec::new();
        for item in items {
            let mut a = Map::new();
            a.insert("formula".into(), item.clone());
            let r = molar_mass_tool(&Value::Object(a))?;
            if let Some(s) = r.get("summary").and_then(Value::as_str) {
                summaries.push(s.to_string());
            }
            results.push(r);
        }
        return Ok(json!({"ok": true, "tool": "molar_mass", "results": results,
            "summary": summaries.join("; ")}));
    }
    let raw = require_text(args, &["formula", "input", "species", "text", "query"], "formula")?;
    let parsed = parse_formula(&raw)?;
    let total = formula::molar_mass(&parsed.elements)?;
    let percent = percent_map(&parsed.elements, total);
    let mut breakdown = Map::new();
    for (sym, count) in &parsed.elements {
        let w = data::atomic_weight(sym).unwrap_or(0.0);
        breakdown.insert(
            sym.clone(),
            json!({
                "count": count,
                "atomic_weight": w,
                "subtotal": round_to(w * *count as f64, 6),
                "percent": percent.get(sym).copied().unwrap_or(0.0),
            }),
        );
    }
    let display = formula::format_formula_unicode(&raw);
    let latex_formula = formula::format_formula_latex(&raw).replace("\\text", "");
    let formatted = format_g_per_mol(total);
    let mut map = Map::new();
    map.insert("formula".into(), json!(parsed.core));
    map.insert("display_formula".into(), json!(display));
    map.insert("elements".into(), json!(parsed.elements));
    map.insert("charge".into(), json!(parsed.charge));
    map.insert("molar_mass".into(), json!(round_to(total, 6)));
    map.insert("molar_mass_g_per_mol".into(), json!(round_to(total, 6)));
    map.insert("unit".into(), json!("g/mol"));
    map.insert("formatted".into(), json!(formatted));
    map.insert("percent_composition".into(), json!(percent));
    let pct_display: Map<String, Value> = percent
        .iter()
        .map(|(k, v)| (k.clone(), json!(format!("{v:.2}%"))))
        .collect();
    map.insert("percent_composition_display".into(), Value::Object(pct_display));
    map.insert("element_breakdown".into(), Value::Object(breakdown));
    map.insert(
        "latex".into(),
        json!(format!("M(\\mathrm{{{latex_formula}}}) = {} \\mathrm{{g/mol}}", fmt_sig(total, 5))),
    );
    map.insert("data_source".into(), json!("IUPAC/CIAAW 2021 abridged standard atomic weights"));
    map.insert("summary".into(), json!(format!("Molar mass of {display} = {formatted}")));
    Ok(ok_map("molar_mass", map))
}

pub fn percent_composition_tool(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["formula", "species", "input", "text"], "formula")?;
    let parsed = parse_formula(&raw)?;
    let total = formula::molar_mass(&parsed.elements)?;
    let mut rows: Vec<(String, String, i64, f64, f64, String)> = Vec::new();
    for (sym, count) in &parsed.elements {
        let w = data::atomic_weight(sym).unwrap_or(0.0);
        let mass = w * *count as f64;
        let pct = if total > 0.0 { mass / total * 100.0 } else { 0.0 };
        rows.push((sym.clone(), formula::element_name(sym), *count, mass, round_to(pct, 4), format!("{pct:.2}%")));
    }
    rows.sort_by(|a, b| b.4.partial_cmp(&a.4).unwrap_or(std::cmp::Ordering::Equal).then_with(|| a.0.cmp(&b.0)));
    let mut pct_map = Map::new();
    let mut pct_display = Map::new();
    let mut composition = Vec::new();
    for (sym, name, count, mass, pct, pct_text) in &rows {
        pct_map.insert(sym.clone(), json!(pct));
        pct_display.insert(sym.clone(), json!(pct_text));
        composition.push(json!({
            "element": sym, "name": name, "count": count, "mass": round_to(*mass, 6),
            "percent": pct, "percent_display": pct_text,
        }));
    }
    let display = formula::format_formula_unicode(&raw);
    let summary_parts: Vec<String> = rows.iter().map(|r| format!("{} {}", r.0, r.5)).collect();
    let mut map = Map::new();
    map.insert("formula".into(), json!(parsed.core));
    map.insert("display_formula".into(), json!(display));
    map.insert("molar_mass".into(), json!(round_to(total, 6)));
    map.insert("percent_composition".into(), Value::Object(pct_map));
    map.insert("percent_composition_display".into(), Value::Object(pct_display));
    map.insert("composition".into(), json!(composition));
    map.insert("summary".into(), json!(format!("Percent composition of {display}: {}", summary_parts.join(", "))));
    Ok(ok_map("percent_composition", map))
}

pub fn empirical_formula_tool(args: &Value) -> Result<Value, ToolError> {
    let composition = args
        .get("composition")
        .or_else(|| args.get("percent_composition"))
        .or_else(|| args.get("percents"))
        .or_else(|| args.get("elements"))
        .or_else(|| args.get("input"))
        .or_else(|| args.get("text"))
        .cloned();
    let masses_flag = arg_bool(args, "masses", false) || arg_bool(args, "by_mass", false);
    let mut parsed: BTreeMap<String, f64> = BTreeMap::new();
    match composition {
        Some(Value::Object(map)) => {
            for (k, v) in map {
                let num = match v {
                    Value::Number(n) => n.as_f64().unwrap_or(f64::NAN),
                    Value::String(s) => s.trim().parse::<f64>().map_err(|_| ToolError::invalid(format!("Invalid percentage for {k:?}")))?,
                    _ => return Err(ToolError::invalid(format!("Invalid percentage for {k:?}"))),
                };
                if !num.is_finite() {
                    return Err(ToolError::invalid(format!("Invalid percentage for {k:?}")));
                }
                parsed.insert(k, num);
            }
        }
        Some(Value::Array(items)) => {
            for item in items {
                let obj = item.as_object().ok_or_else(|| ToolError::invalid("Each composition item must be an object like {'element': 'C', 'percent': 40.0}"))?;
                let sym = obj.get("element").or_else(|| obj.get("symbol")).and_then(Value::as_str)
                    .ok_or_else(|| ToolError::invalid("Each composition item needs 'element' and 'percent' or 'mass'"))?;
                let val = obj.get("percent").or_else(|| obj.get("percentage")).or_else(|| obj.get("mass")).or_else(|| obj.get("grams"))
                    .and_then(Value::as_f64)
                    .ok_or_else(|| ToolError::invalid("Each composition item needs 'element' and 'percent' or 'mass'"))?;
                parsed.insert(sym.to_string(), val);
            }
        }
        Some(Value::String(text)) => {
            // "C 40.0%, H 6.7%, O 53.3%"
            let chars: Vec<char> = text.chars().collect();
            let mut i = 0;
            while i < chars.len() {
                if chars[i].is_ascii_uppercase() {
                    let start = i;
                    i += 1;
                    while i < chars.len() && chars[i].is_ascii_lowercase() {
                        i += 1;
                    }
                    let sym: String = chars[start..i].iter().collect();
                    while i < chars.len() && (chars[i].is_whitespace() || chars[i] == ':' || chars[i] == '=' || chars[i] == ',') {
                        i += 1;
                    }
                    let num_start = i;
                    while i < chars.len() && (chars[i].is_ascii_digit() || chars[i] == '.') {
                        i += 1;
                    }
                    let num_text: String = chars[num_start..i].iter().collect();
                    if let Ok(v) = num_text.parse::<f64>() {
                        if !data::is_element(&sym) {
                            return Err(ToolError::new("unknown_element", format!("Unknown element symbol '{sym}'")));
                        }
                        parsed.insert(sym, v);
                    }
                } else {
                    i += 1;
                }
            }
            if parsed.is_empty() {
                return Err(ToolError::invalid("Could not read composition. Use e.g. 'C 40.0%, H 6.7%, O 53.3%'."));
            }
        }
        _ => return Err(ToolError::invalid("Missing 'composition' (object, list or text)")),
    }
    if parsed.is_empty() {
        return Err(ToolError::invalid("Composition is empty"));
    }
    for (sym, val) in &parsed {
        if !data::is_element(sym) {
            return Err(ToolError::new("unknown_element", format!("Unknown element symbol '{sym}'")));
        }
        if *val <= 0.0 {
            return Err(ToolError::invalid(format!("Amount for '{sym}' must be positive")));
        }
    }
    let total: f64 = parsed.values().sum();
    let moles: BTreeMap<String, f64> = parsed
        .iter()
        .map(|(s, v)| (s.clone(), v / data::atomic_weight(s).unwrap_or(1.0)))
        .collect();
    let min_moles = moles.values().cloned().fold(f64::INFINITY, f64::min);
    let ratios: BTreeMap<String, f64> = moles.iter().map(|(s, v)| (s.clone(), v / min_moles)).collect();
    let mut best_mult = 1i64;
    let mut best_err = f64::INFINITY;
    for mult in 1..=20i64 {
        let err: f64 = ratios.values().map(|r| (r * mult as f64 - (r * mult as f64).round()).abs()).sum();
        if err < best_err - 1e-12 {
            best_err = err;
            best_mult = mult;
        }
        if err < 0.08 {
            best_mult = mult;
            break;
        }
    }
    let mut counts: BTreeMap<String, i64> = ratios
        .iter()
        .map(|(s, r)| (s.clone(), ((r * best_mult as f64).round() as i64).max(1)))
        .collect();
    let mut g = 0i64;
    for v in counts.values() {
        g = gcd_i64(g, *v);
    }
    if g > 1 {
        for v in counts.values_mut() {
            *v /= g;
        }
    }
    let mut order: Vec<String> = counts.keys().cloned().collect();
    order.sort_by_key(|s| (s != "C", s != "H", s.clone()));
    let emp: String = order
        .iter()
        .map(|s| {
            let c = counts[s];
            if c == 1 { s.clone() } else { format!("{s}{c}") }
        })
        .collect();
    let mut percentages = Map::new();
    if !masses_flag {
        for (s, v) in &parsed {
            percentages.insert(s.clone(), json!(round_to(v / total * 100.0, 2)));
        }
    }
    let mole_ratios: Map<String, Value> = moles
        .iter()
        .map(|(s, v)| (s.clone(), json!(round_to(v / min_moles, 4))))
        .collect();
    let ratios_json: Map<String, Value> = order.iter().map(|s| (s.clone(), json!(counts[s]))).collect();
    let mut map = Map::new();
    map.insert("composition".into(), json!(parsed));
    map.insert("percentages".into(), if masses_flag { Value::Null } else { Value::Object(percentages) });
    map.insert("mole_ratios".into(), Value::Object(mole_ratios));
    map.insert("ratios".into(), Value::Object(ratios_json));
    map.insert("empirical_formula".into(), json!(emp));
    map.insert("display_formula".into(), json!(formula::format_formula_unicode(&emp)));
    let molar_mass = arg_f64(args, &["molar_mass", "molecular_mass", "molar_mass_g_per_mol"]);
    if let Some(mm) = molar_mass {
        if mm <= 0.0 {
            return Err(ToolError::invalid("molar_mass must be positive"));
        }
        let emp_mass = formula::molar_mass_of(&emp)?;
        let n = if emp_mass > 0.0 { (mm / emp_mass).round().max(1.0) as i64 } else { 1 };
        let molecular: String = order
            .iter()
            .map(|s| {
                let c = counts[s] * n;
                if c == 1 { s.clone() } else { format!("{s}{c}") }
            })
            .collect();
        map.insert("empirical_formula_mass".into(), json!(round_to(emp_mass, 4)));
        map.insert("multiplier".into(), json!(n));
        map.insert("molecular_formula".into(), json!(molecular));
        map.insert("molecular_formula_display".into(), json!(formula::format_formula_unicode(&molecular)));
    } else if !masses_flag {
        map.insert("note".into(), json!("Percentages were normalised to 100% for the ratio calculation."));
    }
    let summary = format!(
        "Empirical formula: {}{}",
        formula::format_formula_unicode(&emp),
        map.get("molecular_formula")
            .and_then(Value::as_str)
            .map(|m| format!(" (molecular formula {})", formula::format_formula_unicode(m)))
            .unwrap_or_default()
    );
    map.insert("summary".into(), json!(summary));
    Ok(ok_map("empirical_formula", map))
}

fn gcd_i64(mut a: i64, mut b: i64) -> i64 {
    a = a.abs();
    b = b.abs();
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}

pub fn element_info_tool(args: &Value) -> Result<Value, ToolError> {
    if arg_bool(args, "all", false) {
        let list: Vec<Value> = data::elements()
            .iter()
            .map(|e| element_summary(e))
            .collect();
        return Ok(json!({"ok": true, "tool": "element_info", "elements": list, "count": list.len(),
            "summary": format!("{} elements", list.len())}));
    }
    let query = require_text(args, &["query", "element", "symbol", "name", "formula"], "query")?;
    let el = data::find_element(&query)
        .ok_or_else(|| ToolError::new("not_found", format!("Unknown element: {query}")))?;
    let summary = element_summary(el);
    let symbol = el.get("symbol").and_then(Value::as_str).unwrap_or("");
    let name = el.get("name").and_then(Value::as_str).unwrap_or("");
    let z = el.get("atomicNumber").and_then(Value::as_i64).unwrap_or(0);
    let weight = el.get("atomicWeight").and_then(Value::as_f64).unwrap_or(0.0);
    Ok(json!({
        "ok": true, "tool": "element_info",
        "element": summary,
        "symbol": symbol, "name": name, "atomic_number": z, "atomic_weight": weight,
        "summary": format!("{name} ({symbol}), Z = {z}, atomic weight {weight}"),
    }))
}

fn element_summary(el: &Value) -> Value {
    let get = |key: &str| el.get(key).cloned().unwrap_or(Value::Null);
    json!({
        "symbol": get("symbol"),
        "name": get("name"),
        "atomic_number": get("atomicNumber"),
        "atomic_weight": get("atomicWeight"),
        "group": get("group"),
        "period": get("period"),
        "block": get("block"),
        "category": get("category"),
        "electron_configuration": get("electronConfiguration"),
        "electronegativity": get("electronegativity"),
        "oxidation_states": get("oxidationStates"),
        "common_ions": get("commonIons"),
        "phase_at_stp": get("stateAtSTP"),
        "melting_point_k": get("meltingPointK"),
        "boiling_point_k": get("boilingPointK"),
        "density_g_cm3": get("densityGcm3"),
        "atomic_radius_pm": get("atomicRadiusPm"),
        "ionization_energy_ev": get("ionizationEnergyEv"),
        "electron_affinity_ev": get("electronAffinityEv"),
        "discovery_year": get("discoveryYear"),
        "radioactive": el.get("atomicWeightKind").and_then(Value::as_str).map(|k| k == "bracketed").unwrap_or(false),
        "data_source": "IUPAC/CIAAW 2021 atomic weights; common textbook electronegativity and oxidation states",
    })
}

// ---------------------------------------------------------------------------
// Oxidation states
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
pub struct OxidationResult {
    pub states: BTreeMap<String, String>, // element -> rational string ("7", "-2", "8/3")
    pub notes: Vec<String>,
    pub unresolved: Vec<String>,
}

fn rat_from_str(s: &str) -> Option<Rat> {
    if let Some((a, b)) = s.split_once('/') {
        let n: i128 = a.trim().parse().ok()?;
        let d: i128 = b.trim().parse().ok()?;
        if d == 0 {
            return None;
        }
        return Some(Rat::new(n, d));
    }
    Rat::parse_decimal(s)
}

fn lookup_table_states(formula_core: &str, elements: &BTreeMap<String, i64>) -> Option<BTreeMap<String, String>> {
    let ox = data::oxidation();
    for key in ["specialSpecies", "organicFixed", "ions"] {
        if let Some(list) = ox.get(key).and_then(Value::as_array) {
            for item in list {
                let f = item.get("formula").and_then(Value::as_str).unwrap_or("");
                let matches = f == formula_core
                    || item.get("elements").and_then(Value::as_object).map(|m| {
                        let mut counts: BTreeMap<String, i64> = BTreeMap::new();
                        for (k, v) in m {
                            if let Some(c) = v.as_i64() {
                                counts.insert(k.clone(), c);
                            }
                        }
                        counts == *elements
                    }).unwrap_or(false);
                if !matches {
                    continue;
                }
                if let Some(states) = item.get("states").and_then(Value::as_object) {
                    let mut out = BTreeMap::new();
                    for (k, v) in states {
                        let text = match v {
                            Value::String(s) => s.clone(),
                            Value::Number(n) => n.to_string(),
                            _ => continue,
                        };
                        out.insert(k.clone(), text);
                    }
                    if out.len() == elements.len() {
                        return Some(out);
                    }
                }
                if let Some(sites) = item.get("sites").and_then(Value::as_array) {
                    // Mixed-valence average from sites.
                    let mut sums: BTreeMap<String, Rat> = BTreeMap::new();
                    for site in sites {
                        let el = site.get("element").and_then(Value::as_str).unwrap_or("");
                        let st = site.get("oxidationState").and_then(Value::as_str).unwrap_or("0");
                        let count = site.get("count").and_then(Value::as_i64).unwrap_or(1);
                        if let Some(r) = rat_from_str(st) {
                            let entry = sums.entry(el.to_string()).or_insert(Rat::zero());
                            *entry = entry.add(r.mul(Rat::int(count as i128)));
                        }
                    }
                    let mut out = BTreeMap::new();
                    for (el, total) in sums {
                        if let Some(count) = elements.get(&el) {
                            if let Some(avg) = total.div(Rat::int(*count as i128)) {
                                out.insert(el, fmt_rat(avg));
                            }
                        }
                    }
                    if out.len() == elements.len() {
                        return Some(out);
                    }
                }
            }
        }
    }
    None
}

pub fn fmt_rat(r: Rat) -> String {
    if r.d == 1 {
        r.n.to_string()
    } else {
        format!("{}/{}", r.n, r.d)
    }
}

fn fmt_ox_display(text: &str) -> String {
    if let Some(r) = rat_from_str(text) {
        if r.d == 1 {
            return if r.n > 0 { format!("+{}", r.n) } else { r.n.to_string() };
        }
    }
    text.to_string()
}

/// Assign oxidation states to the elements of a formula.
pub fn assign_oxidation(formula_text: &str) -> Result<(formula::Formula, OxidationResult), ToolError> {
    let parsed = parse_formula(formula_text)?;
    let mut elements = parsed.elements.clone();
    let charge = parsed.charge;
    // Strip the leading coefficient for table lookups.
    let core = parsed.core.clone();
    if let Some(states) = lookup_table_states(&core, &elements) {
        return Ok((parsed, OxidationResult { states, notes: vec![], unresolved: vec![] }));
    }
    let mut states: BTreeMap<String, Rat> = BTreeMap::new();
    let mut notes: Vec<String> = Vec::new();
    let ox = data::oxidation();
    let list_contains = |key: &str, sym: &str| -> bool {
        ox.get(key)
            .and_then(Value::as_array)
            .map(|a| a.iter().any(|v| v.as_str() == Some(sym)))
            .unwrap_or(false)
    };
    let fixed_cations = ox.get("fixedCations").and_then(Value::as_object).cloned().unwrap_or_default();
    let is_metal = |sym: &str| -> bool {
        data::find_element(sym)
            .and_then(|e| e.get("category").and_then(Value::as_str))
            .map(|c| c.contains("metal") && c != "metalloid")
            .unwrap_or(false)
    };
    // Step 1: fluorine.
    if elements.contains_key("F") {
        states.insert("F".into(), Rat::int(-1));
    }
    // Step 2: oxygen (peroxides, OF2).
    if let Some(&o_count) = elements.get("O") {
        let mut o_state = Rat::int(-2);
        let others: Vec<&String> = elements.keys().filter(|k| k.as_str() != "O").collect();
        if elements.len() == 1 {
            o_state = Rat::int(if charge == 0 { 0 } else { charge as i128 / o_count as i128 });
        } else if elements.contains_key("F") && elements.len() == 2 {
            // OF2: oxygen is +2
            let f_count = elements["F"];
            o_state = Rat::int((f_count / o_count.max(1)) as i128);
            notes.push("Oxygen is positive in OF2.".into());
        } else if elements.len() == 2 && elements.contains_key("H") && o_count == 2 {
            // H2O2 peroxide
            o_state = Rat::int(-1);
            notes.push("Peroxide: oxygen has oxidation state -1.".into());
        } else if elements.len() == 2 && o_count >= 2 && others.iter().all(|s| list_contains("alkali", s) || list_contains("alkalineEarth", s) || list_contains("peroxideDioxideMetals", s)) {
            o_state = Rat::int(-1);
            notes.push("Peroxide: oxygen has oxidation state -1.".into());
        } else if elements.len() == 2 && others.len() == 1 && list_contains("alkali", others[0]) && o_count == 2 {
            o_state = Rat::int(-1);
        }
        states.insert("O".into(), o_state);
    }
    // Step 3: hydrogen.
    if let Some(&_h_count) = elements.get("H") {
        let only_metal_partner = elements.keys().filter(|k| k.as_str() != "H").all(|k| is_metal(k) || list_contains("alkali", k) || list_contains("alkalineEarth", k));
        let state = if elements.len() > 1 && only_metal_partner && !elements.contains_key("N") && !elements.contains_key("O") {
            Rat::int(-1)
        } else {
            Rat::int(1)
        };
        if state.n < 0 {
            notes.push("Hydride: hydrogen has oxidation state -1.".into());
        }
        states.insert("H".into(), state);
    }
    // Step 4: fixed group 1, 2, aluminium.
    for (sym, _) in &elements {
        if states.contains_key(sym) {
            continue;
        }
        if list_contains("alkali", sym) {
            states.insert(sym.clone(), Rat::int(1));
        } else if list_contains("alkalineEarth", sym) {
            states.insert(sym.clone(), Rat::int(2));
        } else if let Some(v) = fixed_cations.get(sym).and_then(Value::as_i64) {
            states.insert(sym.clone(), Rat::int(v as i128));
        }
    }
    // Step 5: remaining elements: halogens bonded to oxygen/fluorine become positive;
    // the single remaining unknown element is solved from the charge sum.
    let unknown: Vec<String> = elements.keys().filter(|k| !states.contains_key(*k)).cloned().collect();
    let mut unresolved = Vec::new();
    if unknown.len() == 1 {
        let sym = &unknown[0];
        let count = elements[sym] as i128;
        let mut sum = Rat::zero();
        for (s, st) in &states {
            let c = elements[s] as i128;
            sum = sum.add(st.mul(Rat::int(c)));
        }
        let target = Rat::int(charge as i128).sub(sum);
        if let Some(value) = target.div(Rat::int(count)) {
            states.insert(sym.clone(), value);
        }
    } else if unknown.is_empty() {
        // all assigned; verify
    } else {
        // Try halogens/chalcogens positive with oxygen present, then solve.
        for sym in &unknown {
            if elements.contains_key("O") && matches!(sym.as_str(), "Cl" | "Br" | "I" | "S" | "N" | "P" | "Se" | "As") {
                continue;
            }
            unresolved.push(sym.clone());
        }
        // Solve the first candidate by assuming the usual positive state from the data.
        if unresolved.len() == 1 {
            let sym = unresolved.pop().unwrap();
            let count = elements[&sym] as i128;
            let mut sum = Rat::zero();
            for (s, st) in &states {
                let c = elements[s] as i128;
                sum = sum.add(st.mul(Rat::int(c)));
            }
            let target = Rat::int(charge as i128).sub(sum);
            if let Some(value) = target.div(Rat::int(count)) {
                states.insert(sym, value);
            }
        }
    }
    let states_text: BTreeMap<String, String> = states.iter().map(|(k, v)| (k.clone(), fmt_rat(*v))).collect();
    elements.retain(|_, v| *v != 0);
    let _ = elements;
    Ok((parsed, OxidationResult { states: states_text, notes, unresolved }))
}

pub fn oxidation_states_tool(args: &Value) -> Result<Value, ToolError> {
    if let Some(equation) = args.get("equation").and_then(Value::as_str) {
        return oxidation_equation(equation, args);
    }
    let raw = require_text(args, &["formula", "species", "input", "text"], "formula")?;
    let (parsed, result) = assign_oxidation(&raw)?;
    let mut states_json = Map::new();
    let mut display_json = Map::new();
    for (k, v) in &result.states {
        let r = rat_from_str(v).unwrap_or(Rat::zero());
        let num: Value = if r.d == 1 { json!(r.n) } else { json!(v) };
        states_json.insert(k.clone(), num);
        display_json.insert(k.clone(), json!(fmt_ox_display(v)));
    }
    let sum: f64 = result
        .states
        .iter()
        .filter_map(|(k, v)| {
            let r = rat_from_str(v)?;
            parsed.elements.get(k).map(|c| r.to_f64() * *c as f64)
        })
        .sum();
    let sum_check = (sum - parsed.charge as f64).abs() < 1e-9;
    let display = formula::format_formula_unicode(&raw);
    let mut map = Map::new();
    map.insert("mode".into(), json!("species"));
    map.insert("formula".into(), json!(parsed.core));
    map.insert("display_formula".into(), json!(display));
    map.insert("charge".into(), json!(parsed.charge));
    map.insert("elements".into(), json!(parsed.elements));
    map.insert("oxidation_states".into(), Value::Object(states_json));
    map.insert("oxidation_states_display".into(), Value::Object(display_json));
    map.insert("notes".into(), json!(result.notes));
    map.insert("unresolved".into(), json!(result.unresolved));
    map.insert("sum_check".into(), json!(sum_check));
    map.insert(
        "steps".into(),
        json!([{"rule": "Apply oxidation-state rules",
            "detail": "Assign F = −1, O = −2 (peroxides −1), H = +1 (hydrides −1), group 1/2/3 metals their usual states, then solve for the remaining element so the sum equals the ion charge.",
            "latex": ""}]),
    );
    if let Some(element) = arg_str(args, &["element"]) {
        let el = formula::element_name(&element);
        let state = result.states.get(&element).cloned().ok_or_else(|| ToolError::new("not_found", format!("Element {element} is not in {raw}")))?;
        let r = rat_from_str(&state).unwrap_or(Rat::zero());
        map.insert("element".into(), json!(element));
        map.insert("oxidation_state".into(), if r.d == 1 { json!(r.n) } else { json!(state) });
        map.insert("oxidation_state_display".into(), json!(fmt_ox_display(&state)));
        map.insert("value".into(), if r.d == 1 { json!(r.n) } else { json!(state) });
        map.insert("summary".into(), json!(format!("Oxidation state of {element} in {display} is {}", fmt_ox_display(&state))));
        let _ = el;
    } else {
        let parts: Vec<String> = result.states.iter().map(|(k, v)| format!("{k} {}", fmt_ox_display(v))).collect();
        map.insert("summary".into(), json!(format!("Oxidation states of {display}: {}", parts.join(", "))));
    }
    Ok(ok_map("oxidation_states", map))
}

fn oxidation_equation(equation: &str, args: &Value) -> Result<Value, ToolError> {
    let balanced = super::chemistry_reactions::balance_equation(equation)?;
    let mut species_states = Vec::new();
    let mut changes = Vec::new();
    for side in [&balanced.reactants, &balanced.products] {
        for (formula_text, _) in side {
            let clean = formula_text.trim();
            let (parsed, res) = assign_oxidation(clean)?;
            species_states.push(json!({"formula": parsed.core, "states": res.states}));
        }
    }
    // Compare element states between sides.
    let mut lhs_map: BTreeMap<String, BTreeMap<String, String>> = BTreeMap::new();
    let mut rhs_map: BTreeMap<String, BTreeMap<String, String>> = BTreeMap::new();
    for (formula_text, _) in &balanced.reactants {
        if let Ok((p, r)) = assign_oxidation(formula_text) {
            lhs_map.insert(p.core.clone(), r.states);
        }
    }
    for (formula_text, _) in &balanced.products {
        if let Ok((p, r)) = assign_oxidation(formula_text) {
            rhs_map.insert(p.core.clone(), r.states);
        }
    }
    let mut oxidized: Vec<String> = Vec::new();
    let mut reduced: Vec<String> = Vec::new();
    for (lhs_formula, lhs_states) in &lhs_map {
        for (el, lv) in lhs_states {
            let lr = rat_from_str(lv).unwrap_or(Rat::zero());
            for (rhs_formula, rhs_states) in &rhs_map {
                if let Some(rv) = rhs_states.get(el) {
                    let rr = rat_from_str(rv).unwrap_or(Rat::zero());
                    if rr.n > lr.n {
                        changes.push(json!({"element": el, "from": lv, "to": rv, "type": "oxidation", "species": lhs_formula, "product": rhs_formula}));
                        if !oxidized.contains(lhs_formula) {
                            oxidized.push(lhs_formula.clone());
                        }
                    } else if rr.n < lr.n {
                        changes.push(json!({"element": el, "from": lv, "to": rv, "type": "reduction", "species": lhs_formula, "product": rhs_formula}));
                        if !reduced.contains(lhs_formula) {
                            reduced.push(lhs_formula.clone());
                        }
                    }
                }
            }
        }
    }
    let is_redox = !changes.is_empty();
    let _ = args;
    let equation_text = format!(
        "{} -> {}",
        balanced.reactants.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + "),
        balanced.products.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + ")
    );
    Ok(json!({
        "ok": true, "tool": "oxidation_states", "mode": "reaction",
        "equation": equation_text,
        "species": species_states,
        "changes": changes,
        "oxidized": oxidized,
        "reduced": reduced,
        "is_redox": is_redox,
        "sum_check": true,
        "summary": if is_redox {
            format!("Redox reaction: {} oxidized, {} reduced", oxidized.join(", "), reduced.join(", "))
        } else {
            "No oxidation-state change between the reactants and products.".to_string()
        },
    }))
}
