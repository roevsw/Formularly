//! Physical chemistry tools: pH, gas law, solutions, electrochemistry,
//! thermochemistry and equilibrium.

use crate::engine::ToolError;
use crate::native::chemistry_reactions as rx;
use crate::native::data;
use crate::native::formula::{self};
use crate::tools::{arg_f64, arg_str, fmt_sig, fmt_sig_keep, require_text};
use serde_json::{json, Map, Value};

const KW: f64 = 1e-14;
const R_GAS: f64 = 0.08205736608096;
const R_J: f64 = 8.314462618;
const F_CONST: f64 = 96485.33212;

fn ok_map(tool: &str, mut map: Map<String, Value>) -> Value {
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!(tool));
    Value::Object(map)
}

// ---------------------------------------------------------------------------
// pH
// ---------------------------------------------------------------------------

struct AcidInfo {
    #[allow(dead_code)]
    name: String,
    #[allow(dead_code)]
    formula: String,
    protons: i32,
    strong: bool,
    pka: Option<f64>,
}

struct BaseInfo {
    #[allow(dead_code)]
    name: String,
    #[allow(dead_code)]
    formula: String,
    sites: i32,
    strong: bool,
    pkb: Option<f64>,
}

fn lookup_acid(name: &str) -> Option<AcidInfo> {
    let query = name.trim();
    let lower = query.to_ascii_lowercase();
    let normalized = formula::normalize_formula_unicode(query);
    let list = data::acids_bases().get("acids")?.as_array()?;
    for item in list {
        let formula = item.get("formula").and_then(Value::as_str).unwrap_or("");
        let item_name = item.get("name").and_then(Value::as_str).unwrap_or("");
        let aliases: Vec<String> = item
            .get("aliases")
            .and_then(Value::as_array)
            .map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_lowercase())).collect())
            .unwrap_or_default();
        let matches = normalized == formula
            || lower == item_name.to_ascii_lowercase()
            || aliases.iter().any(|a| *a == lower);
        if matches {
            let class = item.get("class").and_then(Value::as_str).unwrap_or("");
            let pka = item.get("pKa").and_then(Value::as_array).and_then(|a| a.first()).and_then(Value::as_f64);
            return Some(AcidInfo {
                name: item_name.to_string(),
                formula: formula.to_string(),
                protons: item.get("protons").and_then(Value::as_i64).unwrap_or(1) as i32,
                strong: class.starts_with("strong") || pka.is_none(),
                pka,
            });
        }
    }
    // Fallback rules for common acids.
    let (strong, protons, pka) = match normalized.as_str() {
        "HCl" | "HBr" | "HI" | "HNO3" | "HClO4" | "HClO3" => (true, 1, None),
        "H2SO4" => (true, 2, None),
        "CH3COOH" | "HC2H3O2" => (false, 1, Some(4.744727)),
        "HF" => (false, 1, Some(3.17)),
        "H2CO3" => (false, 2, Some(6.35)),
        "H3PO4" => (false, 3, Some(2.15)),
        _ => return None,
    };
    Some(AcidInfo { name: normalized.clone(), formula: normalized, protons, strong, pka })
}

fn lookup_base(name: &str) -> Option<BaseInfo> {
    let query = name.trim();
    let lower = query.to_ascii_lowercase();
    let normalized = formula::normalize_formula_unicode(query);
    let list = data::acids_bases().get("bases")?.as_array()?;
    for item in list {
        let formula = item.get("formula").and_then(Value::as_str).unwrap_or("");
        let item_name = item.get("name").and_then(Value::as_str).unwrap_or("");
        let aliases: Vec<String> = item
            .get("aliases")
            .and_then(Value::as_array)
            .map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_lowercase())).collect())
            .unwrap_or_default();
        let matches = normalized == formula || lower == item_name.to_ascii_lowercase() || aliases.iter().any(|a| *a == lower);
        if matches {
            let class = item.get("class").and_then(Value::as_str).unwrap_or("");
            let pkb = item.get("pKb").and_then(Value::as_array).and_then(|a| a.first()).and_then(Value::as_f64);
            return Some(BaseInfo {
                name: item_name.to_string(),
                formula: formula.to_string(),
                sites: item.get("basicSites").and_then(Value::as_i64).unwrap_or(1) as i32,
                strong: class.starts_with("strong") || pkb.is_none(),
                pkb,
            });
        }
    }
    // Hydroxide bases.
    if let Some(cation) = normalized.strip_suffix("OH") {
        if data::is_element(cation) {
            let strong = matches!(cation, "Li" | "Na" | "K" | "Rb" | "Cs" | "Ca" | "Ba" | "Sr");
            return Some(BaseInfo { name: normalized.clone(), formula: normalized.clone(), sites: 1, strong, pkb: if strong { None } else { Some(4.75) } });
        }
    }
    if normalized.ends_with("(OH)2") || normalized.ends_with("(OH)3") {
        let strong = normalized.starts_with("Ca") || normalized.starts_with("Ba") || normalized.starts_with("Sr");
        return Some(BaseInfo { name: normalized.clone(), formula: normalized.clone(), sites: if normalized.ends_with("(OH)3") { 3 } else { 2 }, strong, pkb: if strong { None } else { Some(4.0) } });
    }
    if normalized == "NH3" || lower == "ammonia" {
        return Some(BaseInfo { name: "ammonia".into(), formula: "NH3".into(), sites: 1, strong: false, pkb: Some(4.74) });
    }
    None
}

fn solve_weak(k: f64, c: f64) -> f64 {
    // x^2 + k x - k c = 0
    if k <= 0.0 || c <= 0.0 {
        return 0.0;
    }
    (-k + (k * k + 4.0 * k * c).sqrt()) / 2.0
}

pub fn ph(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    // Inverse mode: pH given.
    if let Some(ph_value) = arg_f64(args, &["ph"]) {
        let h = 10f64.powf(-ph_value);
        let oh = KW / h;
        map.insert("mode".into(), json!("from_ph"));
        map.insert("ph".into(), json!(ph_value));
        map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
        map.insert("poh".into(), json!(14.0 - ph_value));
        map.insert("hydrogen_ion_concentration".into(), json!(h));
        map.insert("hydroxide_ion_concentration".into(), json!(oh));
        map.insert("summary".into(), json!(format!("pH {ph_value:.2}: [H⁺] = {h:.3e} M")));
        return Ok(ok_map("ph", map));
    }
    let substance = require_text(args, &["substance", "formula", "species", "name", "input"], "substance")?;
    let acid = lookup_acid(&substance);
    let base = lookup_base(&substance);
    // Buffer mode.
    if let (Some(acid_c), Some(base_c)) = (arg_f64(args, &["acid_concentration_m", "acid_concentration", "ha"]), arg_f64(args, &["base_concentration_m", "base_concentration", "a_minus"])) {
        let pka = arg_f64(args, &["pka"]).or_else(|| arg_f64(args, &["ka"]).map(|k| -k.log10())).or_else(|| acid.as_ref().and_then(|a| a.pka)).unwrap_or(4.76);
        let ph_value = pka + (base_c / acid_c).log10();
        map.insert("mode".into(), json!("buffer"));
        map.insert("substance".into(), json!(substance));
        map.insert("pka".into(), json!(pka));
        map.insert("acid_concentration_m".into(), json!(acid_c));
        map.insert("base_concentration_m".into(), json!(base_c));
        map.insert("ph".into(), json!((ph_value * 100.0).round() / 100.0));
        map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
        map.insert("method".into(), json!("Henderson–Hasselbalch"));
        map.insert("formula_used".into(), json!("pH = pKa + log10([A⁻]/[HA])"));
        map.insert("steps".into(), json!([{"rule": "Henderson–Hasselbalch", "detail": format!("pH = {pka:.2} + log10({base_c}/{acid_c}) = {ph_value:.2}"), "latex": ""}]));
        map.insert("summary".into(), json!(format!("Buffer pH = {ph_value:.2}")));
        return Ok(ok_map("ph", map));
    }
    if let Some(ratio) = arg_f64(args, &["ratio"]) {
        let pka = arg_f64(args, &["pka"]).or_else(|| arg_f64(args, &["ka"]).map(|k| -k.log10())).or_else(|| acid.as_ref().and_then(|a| a.pka)).unwrap_or(4.76);
        let ph_value = pka + ratio.log10();
        map.insert("mode".into(), json!("buffer"));
        map.insert("ratio".into(), json!(ratio));
        map.insert("ph".into(), json!((ph_value * 100.0).round() / 100.0));
        map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
        map.insert("summary".into(), json!(format!("Buffer pH = {ph_value:.2}")));
        return Ok(ok_map("ph", map));
    }
    let concentration = arg_f64(args, &["concentration_m", "concentration", "c", "molarity"]).unwrap_or(0.1);
    if concentration <= 0.0 {
        return Err(ToolError::invalid("concentration_m must be positive"));
    }
    let forced_type = arg_str(args, &["type", "kind"]).map(|s| s.to_ascii_lowercase());
    let is_base_mode = forced_type.as_deref().map(|t| t.contains("base")).unwrap_or(false) || (acid.is_none() && base.is_some());
    let ka_input = arg_f64(args, &["ka"]).or_else(|| arg_f64(args, &["pka"]).map(|p| 10f64.powf(-p)));
    let kb_input = arg_f64(args, &["kb"]).or_else(|| arg_f64(args, &["pkb"]).map(|p| 10f64.powf(-p)));
    if is_base_mode || (!is_base_mode && acid.is_none() && base.is_some()) {
        let info = base.ok_or_else(|| ToolError::invalid(format!("Unknown base: {substance}")))?;
        let kb = kb_input.or_else(|| info.pkb.map(|p| 10f64.powf(-p))).unwrap_or(1.8e-5);
        let sites = info.sites.max(1) as f64;
        let (oh, method, approximation, approx_ph, approx_valid) = if info.strong || (kb_input.is_none() && info.strong) {
            (sites * concentration, "strong base".to_string(), false, None, None)
        } else {
            let x = solve_weak(kb, concentration);
            let approx = (kb * concentration).sqrt();
            let approx_valid = concentration / kb > 400.0 || x / concentration < 0.05;
            (x, "weak base (exact quadratic)".to_string(), true, Some(14.0 + (approx).log10()), Some(approx_valid))
        };
        let p_oh = -oh.log10();
        let ph_value = 14.0 - p_oh;
        let h = 10f64.powf(-ph_value);
        map.insert("mode".into(), json!(if approximation { "weak_base" } else { "strong_base" }));
        map.insert("substance".into(), json!(substance));
        map.insert("concentration_m".into(), json!(concentration));
        map.insert("hydroxide_ions".into(), json!(info.sites));
        map.insert("poh".into(), json!((p_oh * 100.0).round() / 100.0));
        map.insert("ph".into(), json!((ph_value * 100.0).round() / 100.0));
        map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
        map.insert("hydrogen_ion_concentration".into(), json!(h));
        map.insert("hydroxide_ion_concentration".into(), json!(oh));
        map.insert("method".into(), json!(method));
        map.insert("approximation".into(), json!(approximation));
        if let Some(a) = approx_ph {
            map.insert("approximation_ph".into(), json!((a * 100.0).round() / 100.0));
            map.insert("approximation_valid".into(), json!(approx_valid.unwrap_or(true)));
        }
        map.insert("warnings".into(), json!([]));
        map.insert("formula_used".into(), json!("[OH⁻] = n·C; pOH = −log10[OH⁻]; pH = 14 − pOH"));
        map.insert("steps".into(), json!([
            {"rule": "Dissociate the base", "detail": format!("[OH⁻] = {oh:.4} M"), "latex": ""},
            {"rule": "Compute pOH and pH", "detail": format!("pOH = {p_oh:.2}, pH = {ph_value:.2}"), "latex": ""}
        ]));
        map.insert("summary".into(), json!(format!("pH of {concentration} M {substance} = {ph_value:.2}")));
        return Ok(ok_map("ph", map));
    }
    let info = acid.ok_or_else(|| ToolError::invalid(format!("Unknown acid or base: {substance}")))?;
    let ka = ka_input.or_else(|| info.pka.map(|p| 10f64.powf(-p)));
    let protons = info.protons.max(1) as f64;
    if info.strong && ka_input.is_none() {
        let h = protons * concentration;
        let ph_value = -h.log10();
        let p_oh = 14.0 - ph_value;
        let oh = KW / h;
        map.insert("mode".into(), json!("strong_acid"));
        map.insert("substance".into(), json!(substance));
        map.insert("concentration_m".into(), json!(concentration));
        map.insert("protons".into(), json!(info.protons));
        map.insert("ph".into(), json!((ph_value * 100.0).round() / 100.0));
        map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
        map.insert("poh".into(), json!((p_oh * 100.0).round() / 100.0));
        map.insert("hydrogen_ion_concentration".into(), json!(h));
        map.insert("hydroxide_ion_concentration".into(), json!(oh));
        map.insert("method".into(), json!("strong acid"));
        map.insert("approximation".into(), json!(false));
        map.insert("warnings".into(), json!([]));
        map.insert("formula_used".into(), json!("[H⁺] = n·C; pH = −log10[H⁺]"));
        map.insert("steps".into(), json!([
            {"rule": "Dissociate completely", "detail": format!("[H⁺] = {} × {} M = {h} M", info.protons, concentration), "latex": ""},
            {"rule": "Take the negative logarithm", "detail": format!("pH = −log10({h}) = {ph_value:.2}"), "latex": ""}
        ]));
        map.insert("summary".into(), json!(format!("pH of {concentration} M {substance} = {ph_value:.2}")));
        return Ok(ok_map("ph", map));
    }
    let ka = ka.ok_or_else(|| ToolError::new("missing_data", format!("No Ka or pKa is known for {substance}; supply 'ka' or 'pka'")))?;
    let x = solve_weak(ka, concentration);
    let h = x;
    let ph_value = -h.log10();
    let p_oh = 14.0 - ph_value;
    let approx_h = (ka * concentration).sqrt();
    let approx_ph = -approx_h.log10();
    let approx_valid = concentration / ka > 400.0 || x / concentration < 0.05;
    map.insert("mode".into(), json!("weak_acid"));
    map.insert("substance".into(), json!(substance));
    map.insert("concentration_m".into(), json!(concentration));
    map.insert("protons".into(), json!(info.protons));
    map.insert("ka".into(), json!(ka));
    map.insert("pka".into(), json!(-ka.log10()));
    map.insert("ph".into(), json!((ph_value * 100.0).round() / 100.0));
    map.insert("ph_display".into(), json!(format!("{ph_value:.2}")));
    map.insert("poh".into(), json!((p_oh * 100.0).round() / 100.0));
    map.insert("hydrogen_ion_concentration".into(), json!(h));
    map.insert("hydroxide_ion_concentration".into(), json!(KW / h));
    map.insert("percent_dissociation".into(), json!((x / concentration * 100.0 * 100.0).round() / 100.0));
    map.insert("method".into(), json!("weak acid (exact quadratic)"));
    map.insert("approximation".into(), json!(true));
    map.insert("approximation_ph".into(), json!((approx_ph * 100.0).round() / 100.0));
    map.insert("approximation_valid".into(), json!(approx_valid));
    map.insert("warnings".into(), json!([]));
    map.insert("formula_used".into(), json!("x² + Ka·x − Ka·C = 0; pH = −log10(x)"));
    map.insert("steps".into(), json!([
        {"rule": "Set up the equilibrium", "detail": format!("Ka = x² / (C − x) with C = {concentration} M, Ka = {ka:.3e}"), "latex": ""},
        {"rule": "Solve the quadratic", "detail": format!("x = [H⁺] = {h:.4e} M"), "latex": ""},
        {"rule": "Take the negative logarithm", "detail": format!("pH = {ph_value:.2} (approximation {approx_ph:.2})"), "latex": ""}
    ]));
    map.insert("summary".into(), json!(format!("pH of {concentration} M {substance} = {ph_value:.2}")));
    Ok(ok_map("ph", map))
}

// ---------------------------------------------------------------------------
// Gas laws
// ---------------------------------------------------------------------------

fn pressure_to_atm(value: f64, unit: &str) -> Result<f64, ToolError> {
    Ok(match unit.to_ascii_lowercase().as_str() {
        "atm" | "atmosphere" | "atmospheres" => value,
        "pa" | "pascal" | "pascals" => value / 101325.0,
        "kpa" => value / 101.325,
        "mpa" => value / 0.101325,
        "bar" => value / 1.01325,
        "mbar" => value / 1013.25,
        "mmhg" | "torr" => value / 760.0,
        "psi" => value / 14.6959487755134,
        _ => return Err(ToolError::invalid(format!("Unknown pressure unit: {unit}"))),
    })
}

fn volume_to_l(value: f64, unit: &str) -> Result<f64, ToolError> {
    Ok(match unit.to_ascii_lowercase().as_str() {
        "l" | "liter" | "liters" | "litre" | "litres" | "dm3" => value,
        "ml" | "milliliter" | "milliliters" | "millilitre" | "millilitres" | "cm3" | "cc" => value / 1000.0,
        "m3" => value * 1000.0,
        "dl" => value / 10.0,
        "gal" | "gallon" | "gallons" => value * 3.785411784,
        "qt" | "quart" | "quarts" => value * 0.946352946,
        "pt" | "pint" | "pints" => value * 0.473176473,
        "fl_oz" | "floz" => value * 0.0295735295625,
        "cup" | "cups" => value * 0.2365882365,
        _ => return Err(ToolError::invalid(format!("Unknown volume unit: {unit}"))),
    })
}

fn temperature_to_k(value: f64, unit: &str) -> Result<f64, ToolError> {
    Ok(match unit.to_ascii_lowercase().as_str() {
        "k" | "kelvin" | "kelvins" => value,
        "c" | "celsius" | "°c" | "degc" => value + 273.15,
        "f" | "fahrenheit" | "°f" | "degf" => (value - 32.0) * 5.0 / 9.0 + 273.15,
        _ => return Err(ToolError::invalid(format!("Unknown temperature unit: {unit}"))),
    })
}

pub fn gas_law(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    // Combined gas law: p1 v1 / t1 = p2 v2 / t2
    if args.get("p1").is_some() && args.get("v1").is_some() && args.get("t1").is_some() {
        let p_unit = arg_str(args, &["pressure_unit", "p_unit"]).unwrap_or_else(|| "atm".into());
        let v_unit = arg_str(args, &["volume_unit", "v_unit"]).unwrap_or_else(|| "L".into());
        let t_unit = arg_str(args, &["temperature_unit", "t_unit"]).unwrap_or_else(|| "K".into());
        let p1 = pressure_to_atm(arg_f64(args, &["p1"]).unwrap_or(1.0), &p_unit)?;
        let v1 = volume_to_l(arg_f64(args, &["v1"]).unwrap_or(1.0), &v_unit)?;
        let t1 = temperature_to_k(arg_f64(args, &["t1"]).unwrap_or(273.15), &t_unit)?;
        let solve_for = arg_str(args, &["solve_for"]).unwrap_or_else(|| "v2".into()).to_ascii_lowercase();
        let p2 = arg_f64(args, &["p2"]).map(|v| pressure_to_atm(v, &p_unit)).transpose()?;
        let v2 = arg_f64(args, &["v2"]).map(|v| volume_to_l(v, &v_unit)).transpose()?;
        let t2 = arg_f64(args, &["t2"]).map(|v| temperature_to_k(v, &t_unit)).transpose()?;
        let (value, unit) = match solve_for.as_str() {
            "p2" => (p1 * v1 * t2.unwrap_or(t1) / (v2.unwrap_or(1.0) * t1), p_unit.clone()),
            "t2" => (p2.unwrap_or(1.0) * v2.unwrap_or(1.0) * t1 / (p1 * v1), t_unit.clone()),
            "v1" => (p2.unwrap_or(1.0) * v2.unwrap_or(1.0) * t1 / (p1 * t2.unwrap_or(t1)), v_unit.clone()),
            "p1" => (p2.unwrap_or(1.0) * v2.unwrap_or(1.0) * t1 / (v1 * t2.unwrap_or(t1)), p_unit.clone()),
            "t1" => (p1 * v1 * t2.unwrap_or(t1) / (p2.unwrap_or(1.0) * v2.unwrap_or(1.0)), t_unit.clone()),
            _ => (p1 * v1 * t2.unwrap_or(t1) / (p2.unwrap_or(1.0) * t1), v_unit.clone()),
        };
        map.insert("mode".into(), json!("combined"));
        map.insert("solved_for".into(), json!(solve_for));
        map.insert("value".into(), json!((value * 1e6).round() / 1e6));
        map.insert("unit".into(), json!(unit));
        map.insert("formatted".into(), json!(format!("{} {unit}", fmt_sig(value, 4))));
        map.insert("answer".into(), json!(format!("{} {unit}", fmt_sig(value, 4))));
        map.insert("formula_used".into(), json!("P₁V₁/T₁ = P₂V₂/T₂"));
        map.insert("summary".into(), json!(format!("{solve_for} = {} {unit}", fmt_sig(value, 4))));
        return Ok(ok_map("gas_law", map));
    }
    // Partial pressures: total_pressure + mole_fractions
    if let Some(total) = arg_f64(args, &["total_pressure", "p_total"]) {
        if let Some(Value::Object(fracs)) = args.get("mole_fractions") {
            let mut partials = Map::new();
            for (species, frac) in fracs {
                if let Some(f) = frac.as_f64() {
                    partials.insert(species.clone(), json!((total * f * 1e6).round() / 1e6));
                }
            }
            map.insert("mode".into(), json!("partial_pressures"));
            map.insert("total_pressure".into(), json!(total));
            map.insert("partial_pressures".into(), Value::Object(partials));
            map.insert("formula_used".into(), json!("P_i = x_i · P_total"));
            map.insert("summary".into(), json!(format!("Partial pressures from P_total = {total}")));
            return Ok(ok_map("gas_law", map));
        }
    }
    // Density mode.
    if let (Some(density), Some(molar_mass)) = (arg_f64(args, &["density"]), arg_f64(args, &["molar_mass"])) {
        let temperature = temperature_to_k(arg_f64(args, &["temperature"]).unwrap_or(273.15), &arg_str(args, &["temperature_unit"]).unwrap_or_else(|| "K".into()))?;
        let pressure_unit = arg_str(args, &["pressure_unit"]).unwrap_or_else(|| "atm".into());
        let pressure = pressure_to_atm(arg_f64(args, &["pressure"]).unwrap_or(1.0), &pressure_unit)?;
        // P M = d R T
        let compute_pressure = if args.get("pressure").is_none() { density * R_GAS * temperature / molar_mass } else { pressure };
        map.insert("mode".into(), json!("density"));
        map.insert("density_g_per_l".into(), json!(density));
        map.insert("molar_mass".into(), json!(molar_mass));
        map.insert("temperature_k".into(), json!(temperature));
        map.insert("pressure_atm".into(), json!((compute_pressure * 1e6).round() / 1e6));
        map.insert("formula_used".into(), json!("P = dRT/M"));
        map.insert("summary".into(), json!(format!("P = {} atm", fmt_sig(compute_pressure, 4))));
        return Ok(ok_map("gas_law", map));
    }
    // Ideal gas law PV = nRT
    let solve_for = arg_str(args, &["solve_for", "unknown"]).unwrap_or_else(|| {
        if args.get("volume").is_none() && args.get("v").is_none() { "V".into() } else if args.get("pressure").is_none() && args.get("p").is_none() { "P".into() } else if args.get("temperature").is_none() && args.get("t").is_none() { "T".into() } else { "n".into() }
    });
    let solve_for = solve_for.to_ascii_uppercase();
    let p_unit = arg_str(args, &["pressure_unit", "p_unit"]).unwrap_or_else(|| "atm".into());
    let v_unit = arg_str(args, &["volume_unit", "v_unit"]).unwrap_or_else(|| "L".into());
    let t_unit = arg_str(args, &["temperature_unit", "t_unit"]).unwrap_or_else(|| "K".into());
    let pressure_atm = match arg_f64(args, &["pressure", "p"]) {
        Some(v) => pressure_to_atm(v, &p_unit)?,
        None => 1.0,
    };
    let volume_l = match arg_f64(args, &["volume", "v"]) {
        Some(v) => volume_to_l(v, &v_unit)?,
        None => 22.414,
    };
    let moles = arg_f64(args, &["moles", "n"]);
    let temperature_k = match arg_f64(args, &["temperature", "t"]) {
        Some(v) => temperature_to_k(v, &t_unit)?,
        None => 273.15,
    };
    let (value, unit) = match solve_for.as_str() {
        "V" => (moles.unwrap_or(1.0) * R_GAS * temperature_k / pressure_atm, v_unit.clone()),
        "P" => (moles.unwrap_or(1.0) * R_GAS * temperature_k / volume_l, p_unit.clone()),
        "T" => (pressure_atm * volume_l / (moles.unwrap_or(1.0) * R_GAS), t_unit.clone()),
        "N" | "N_MOLES" | "MOLES" => (pressure_atm * volume_l / (R_GAS * temperature_k), "mol".into()),
        other => return Err(ToolError::invalid(format!("Unknown solve_for: {other}"))),
    };
    let formatted = format!("{} {unit}", fmt_sig_keep(value, 3));
    map.insert("mode".into(), json!("ideal"));
    map.insert("solved_for".into(), json!(solve_for));
    map.insert("value".into(), json!((value * 1e5).round() / 1e5));
    map.insert("unit".into(), json!(unit));
    map.insert("formatted".into(), json!(formatted));
    map.insert("answer".into(), json!(formatted));
    map.insert("pressure_atm".into(), json!(pressure_atm));
    map.insert("volume_l".into(), json!((volume_l * 1e5).round() / 1e5));
    map.insert("moles".into(), json!(moles.unwrap_or(value)));
    map.insert("temperature_k".into(), json!(temperature_k));
    map.insert("temperature_c".into(), json!(temperature_k - 273.15));
    map.insert("gas_constant".into(), json!({"R": R_GAS, "unit": "L·atm/(mol·K)"}));
    map.insert("formula_used".into(), json!("PV = nRT"));
    map.insert("steps".into(), json!([
        {"rule": "Ideal gas law", "detail": "PV = nRT", "latex": "PV = nRT"},
        {"rule": format!("Solve for {solve_for}"), "detail": formatted, "latex": ""}
    ]));
    map.insert("summary".into(), json!(format!("{solve_for} = {formatted}")));
    Ok(ok_map("gas_law", map))
}

// ---------------------------------------------------------------------------
// Solutions
// ---------------------------------------------------------------------------

pub fn solution(args: &Value) -> Result<Value, ToolError> {
    let mode = arg_str(args, &["mode", "type"]).unwrap_or_else(|| "dilution".into()).to_ascii_lowercase();
    let mut map = Map::new();
    match mode.as_str() {
        "dilution" => {
            let c1 = arg_f64(args, &["c1", "c1_m", "initial_concentration"]);
            let v1 = arg_f64(args, &["v1", "v1_ml", "initial_volume"]);
            let c2 = arg_f64(args, &["c2", "c2_m", "final_concentration"]);
            let v2 = arg_f64(args, &["v2", "v2_ml", "final_volume"]);
            let (solved_for, value) = match (c1, v1, c2, v2) {
                (Some(c1), Some(v1), Some(c2), None) => ("v2", c1 * v1 / c2),
                (Some(c1), Some(v1), None, Some(v2)) => ("c2", c1 * v1 / v2),
                (Some(c1), None, Some(c2), Some(v2)) => ("v1", c2 * v2 / c1),
                (None, Some(v1), Some(c2), Some(v2)) => ("c1", c2 * v2 / v1),
                _ => return Err(ToolError::invalid("Dilution needs three of c1, v1, c2, v2")),
            };
            let unit = if solved_for.starts_with('v') { "mL" } else { "M" };
            map.insert("mode".into(), json!("dilution"));
            map.insert("solved_for".into(), json!(solved_for));
            if let Some(c) = c1 { map.insert("c1_m".into(), json!(c)); }
            if let Some(v) = v1 { map.insert("v1_ml".into(), json!(v)); }
            if let Some(c) = c2 { map.insert("c2_m".into(), json!(c)); }
            if let Some(v) = v2 { map.insert("v2_ml".into(), json!(v)); }
            if solved_for == "v2" {
                map.insert("v2_ml".into(), json!((value * 1e4).round() / 1e4));
                map.insert("v2_l".into(), json!((value / 1000.0 * 1e6).round() / 1e6));
            }
            let formatted = format!("{} {unit}", fmt_sig(value, 4));
            map.insert("value".into(), json!((value * 1e6).round() / 1e6));
            map.insert("unit".into(), json!(unit));
            map.insert("formatted".into(), json!(formatted));
            map.insert("answer".into(), json!(formatted));
            map.insert("formula_used".into(), json!("C₁V₁ = C₂V₂"));
            map.insert("steps".into(), json!([
                {"rule": "Dilution equation", "detail": "C₁V₁ = C₂V₂", "latex": "C_1V_1 = C_2V_2"},
                {"rule": format!("Solve for {solved_for}"), "detail": format!("{solved_for} = {formatted}"), "latex": ""}
            ]));
            map.insert("summary".into(), json!(format!("Dilution: {formatted}")));
        }
        "molarity" => {
            let moles = arg_f64(args, &["moles", "n"]);
            let volume_l = arg_f64(args, &["volume_l", "volume"]).map(|v| v);
            let mole_value = match moles {
                Some(m) => m,
                None => {
                    let mass = arg_f64(args, &["mass_g", "mass"]).ok_or_else(|| ToolError::invalid("molarity needs 'moles' or 'mass_g'"))?;
                    let mm = arg_f64(args, &["molar_mass"]).map(Ok).unwrap_or_else(|| formula::molar_mass_of(args.get("solute").and_then(Value::as_str).unwrap_or("")))?;
                    mass / mm
                }
            };
            let v = volume_l.ok_or_else(|| ToolError::invalid("molarity needs 'volume_l'"))?;
            if v <= 0.0 {
                return Err(ToolError::invalid("volume must be positive"));
            }
            let molarity = mole_value / v;
            let formatted = format!("{} M", fmt_sig(molarity, 4));
            map.insert("mode".into(), json!("molarity"));
            map.insert("moles".into(), json!((mole_value * 1e8).round() / 1e8));
            map.insert("volume_l".into(), json!(v));
            map.insert("molarity".into(), json!((molarity * 1e6).round() / 1e6));
            map.insert("value".into(), json!((molarity * 1e6).round() / 1e6));
            map.insert("unit".into(), json!("M"));
            map.insert("formatted".into(), json!(formatted));
            map.insert("answer".into(), json!(formatted));
            map.insert("formula_used".into(), json!("M = n / V"));
            map.insert("summary".into(), json!(format!("Molarity: {formatted}")));
        }
        "molality" => {
            let moles = arg_f64(args, &["moles", "n"]).ok_or_else(|| ToolError::invalid("molality needs 'moles'"))?;
            let kg = arg_f64(args, &["solvent_mass_kg", "solvent_mass"]).ok_or_else(|| ToolError::invalid("molality needs 'solvent_mass_kg'"))?;
            if kg <= 0.0 {
                return Err(ToolError::invalid("solvent mass must be positive"));
            }
            let molality = moles / kg;
            let formatted = format!("{} mol/kg", fmt_sig(molality, 4));
            map.insert("mode".into(), json!("molality"));
            map.insert("molality".into(), json!((molality * 1e6).round() / 1e6));
            map.insert("value".into(), json!((molality * 1e6).round() / 1e6));
            map.insert("unit".into(), json!("mol/kg"));
            map.insert("formatted".into(), json!(formatted));
            map.insert("answer".into(), json!(formatted));
            map.insert("formula_used".into(), json!("m = n / kg solvent"));
            map.insert("summary".into(), json!(format!("Molality: {formatted}")));
        }
        "mass_percent" | "percent" => {
            let solute = arg_f64(args, &["solute_mass_g", "solute_mass", "mass_solute"]).ok_or_else(|| ToolError::invalid("mass_percent needs 'solute_mass_g'"))?;
            let solution = arg_f64(args, &["solution_mass_g", "solution_mass"]).ok_or_else(|| ToolError::invalid("mass_percent needs 'solution_mass_g'"))?;
            if solution <= 0.0 {
                return Err(ToolError::invalid("solution mass must be positive"));
            }
            let percent = solute / solution * 100.0;
            let formatted = format!("{} %", fmt_sig(percent, 4));
            map.insert("mode".into(), json!("mass_percent"));
            map.insert("mass_percent".into(), json!((percent * 1e4).round() / 1e4));
            map.insert("value".into(), json!((percent * 1e4).round() / 1e4));
            map.insert("unit".into(), json!("%"));
            map.insert("formatted".into(), json!(formatted));
            map.insert("answer".into(), json!(formatted));
            map.insert("formula_used".into(), json!("mass % = m_solute / m_solution × 100"));
            map.insert("summary".into(), json!(format!("Mass percent: {formatted}")));
        }
        "ppm" => {
            let solute = arg_f64(args, &["solute_mass_g", "solute_mass", "mass_g"]).ok_or_else(|| ToolError::invalid("ppm needs 'solute_mass_g'"))?;
            let solution = arg_f64(args, &["solution_mass_g", "solution_mass"]).ok_or_else(|| ToolError::invalid("ppm needs 'solution_mass_g'"))?;
            if solution <= 0.0 {
                return Err(ToolError::invalid("solution mass must be positive"));
            }
            let ppm = solute / solution * 1e6;
            let formatted = format!("{} ppm", fmt_sig(ppm, 4));
            map.insert("mode".into(), json!("ppm"));
            map.insert("ppm".into(), json!((ppm * 1e4).round() / 1e4));
            map.insert("value".into(), json!((ppm * 1e4).round() / 1e4));
            map.insert("unit".into(), json!("ppm"));
            map.insert("formatted".into(), json!(formatted));
            map.insert("answer".into(), json!(formatted));
            map.insert("formula_used".into(), json!("ppm = m_solute / m_solution × 10⁶"));
            map.insert("summary".into(), json!(format!("Concentration: {formatted}")));
        }
        other => return Err(ToolError::invalid(format!("Unknown solution mode: {other}"))),
    }
    Ok(ok_map("solution", map))
}

// ---------------------------------------------------------------------------
// Electrochemistry
// ---------------------------------------------------------------------------

fn potentials() -> &'static Vec<Value> {
    static CELL: std::sync::OnceLock<Vec<Value>> = std::sync::OnceLock::new();
    CELL.get_or_init(|| {
        data::thermo()
            .get("reductionPotentials")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default()
    })
}

fn clean_species_token(token: &str) -> String {
    token.trim().trim_end_matches("(s)").trim_end_matches("(l)").trim_end_matches("(g)").trim_end_matches("(aq)").to_string()
}

fn match_potential(species: &[String]) -> Option<Value> {
    for entry in potentials() {
        let ox = entry.get("oxidized").and_then(Value::as_str).unwrap_or("");
        let red = entry.get("reduced").and_then(Value::as_str).unwrap_or("");
        let ox_clean = clean_species_token(ox);
        let red_clean = clean_species_token(red);
        let has_ox = species.iter().any(|s| s == &ox_clean || s == ox);
        let has_red = species.iter().any(|s| s == &red_clean || s == red);
        if has_ox && has_red {
            return Some(entry.clone());
        }
    }
    // Try stripping charges for a looser match (e.g. "Zn2+" vs "Zn^2+").
    for entry in potentials() {
        let ox = entry.get("oxidized").and_then(Value::as_str).unwrap_or("");
        let red = entry.get("reduced").and_then(Value::as_str).unwrap_or("");
        let norm = |s: &str| formula::normalize_formula_unicode(s).replace('^', "");
        let n_ox = norm(ox);
        let n_red = norm(red);
        let has_ox = species.iter().any(|s| norm(s) == n_ox);
        let has_red = species.iter().any(|s| norm(s) == n_red);
        if has_ox && has_red {
            return Some(entry.clone());
        }
    }
    None
}

fn half_species(notation: &str) -> Vec<String> {
    notation
        .split('|')
        .map(|s| clean_species_token(s))
        .filter(|s| !s.is_empty())
        .collect()
}

pub fn electrochemistry(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    // Faraday mode
    if let Some(current) = arg_f64(args, &["current_a", "current"]) {
        let time = arg_f64(args, &["time_s", "time", "seconds"]).unwrap_or(0.0);
        let charge = arg_f64(args, &["charge_c", "charge"]).unwrap_or(current * time);
        let electrons = arg_f64(args, &["electrons", "n"]).unwrap_or(1.0);
        let moles_e = charge / F_CONST;
        let moles = moles_e / electrons;
        map.insert("mode".into(), json!("faraday"));
        map.insert("charge_c".into(), json!(charge));
        map.insert("moles_electrons".into(), json!(moles_e));
        map.insert("moles_substance".into(), json!(moles));
        if let Some(mm) = arg_f64(args, &["molar_mass"]) {
            map.insert("mass_g".into(), json!(moles * mm));
        }
        map.insert("formula_used".into(), json!("Q = I·t; n = Q/(F·z)"));
        map.insert("summary".into(), json!(format!("Faraday: {:.4} mol electrons", moles_e)));
        return Ok(ok_map("electrochemistry", map));
    }
    // Half-cell potential lookup
    if let Some(half) = arg_str(args, &["half_reaction", "half"]) {
        let species = half_species(&half.replace("->", "|"));
        let entry = match_potential(&species).ok_or_else(|| ToolError::new("not_found", format!("Unknown half-cell: {half}")))?;
        map.insert("mode".into(), json!("half_reaction"));
        map.insert("half_reaction".into(), entry.get("half_reaction").cloned().unwrap_or(Value::Null));
        map.insert("e0".into(), entry.get("E0_V").cloned().unwrap_or(Value::Null));
        map.insert("electrons".into(), entry.get("n").cloned().unwrap_or(Value::Null));
        map.insert("summary".into(), json!(format!("E° = {} V", entry.get("E0_V").and_then(Value::as_f64).unwrap_or(0.0))));
        return Ok(ok_map("electrochemistry", map));
    }
    let (anode_entry, cathode_entry) = if let Some(cell) = arg_str(args, &["cell"]) {
        let parts: Vec<&str> = cell.split("||").collect();
        if parts.len() != 2 {
            return Err(ToolError::invalid("Cell notation needs 'anode || cathode'"));
        }
        let anode_species = half_species(parts[0]);
        let cathode_species = half_species(parts[1]);
        let anode = match_potential(&anode_species).ok_or_else(|| ToolError::new("not_found", format!("Unknown anode half-cell in {cell}")))?;
        let cathode = match_potential(&cathode_species).ok_or_else(|| ToolError::new("not_found", format!("Unknown cathode half-cell in {cell}")))?;
        (anode, cathode)
    } else if let (Some(anode), Some(cathode)) = (arg_str(args, &["anode"]), arg_str(args, &["cathode"])) {
        let a = match_potential(&half_species(&anode)) .ok_or_else(|| ToolError::new("not_found", format!("Unknown anode half-cell: {anode}")))?;
        let c = match_potential(&half_species(&cathode)).ok_or_else(|| ToolError::new("not_found", format!("Unknown cathode half-cell: {cathode}")))?;
        (a, c)
    } else {
        return Err(ToolError::invalid("Provide 'cell' or 'anode' and 'cathode'"));
    };
    let round2 = |v: f64| (v * 100.0).round() / 100.0;
    let e0_anode = round2(anode_entry.get("E0_V").and_then(Value::as_f64).unwrap_or(0.0));
    let e0_cathode = round2(cathode_entry.get("E0_V").and_then(Value::as_f64).unwrap_or(0.0));
    let e0_cell = e0_cathode - e0_anode;
    let n = anode_entry.get("n").and_then(Value::as_i64).unwrap_or(2) as f64;
    let mut e_cell = e0_cell;
    // Nernst correction.
    if let Some(q) = arg_f64(args, &["q", "reaction_quotient"]) {
        let temp = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
        if q > 0.0 {
            e_cell = e0_cell - (R_J * temp / (n * F_CONST)) * q.ln();
        }
    } else if let Some(Value::Object(conc)) = args.get("concentrations") {
        // Q from species concentrations using the overall cell reaction is complex;
        // approximate by multiplying given product concentrations / reactant ones.
        let mut q = 1.0f64;
        for (species, value) in conc {
            if let Some(c) = value.as_f64() {
                if c > 0.0 {
                    let _ = species;
                    q *= c;
                }
            }
        }
        let temp = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
        e_cell = e0_cell - (R_J * temp / (n * F_CONST)) * q.ln();
    }
    let delta_g = -n * F_CONST * e_cell / 1000.0;
    let ox = |entry: &Value| -> String {
        let o = entry.get("oxidized").and_then(Value::as_str).unwrap_or("");
        let r = entry.get("reduced").and_then(Value::as_str).unwrap_or("");
        format!("{o} → {r}")
    };
    let rd = |entry: &Value| -> String {
        let o = entry.get("oxidized").and_then(Value::as_str).unwrap_or("");
        let r = entry.get("reduced").and_then(Value::as_str).unwrap_or("");
        format!("{o} → {r}")
    };
    map.insert("mode".into(), json!("cell"));
    if let Some(cell) = arg_str(args, &["cell"]) {
        map.insert("cell".into(), json!(cell));
    }
    map.insert("anode".into(), json!({
        "half_reaction": anode_entry.get("id").cloned().unwrap_or(Value::Null),
        "e0": e0_anode,
        "oxidation": ox(&anode_entry),
    }));
    map.insert("cathode".into(), json!({
        "half_reaction": cathode_entry.get("id").cloned().unwrap_or(Value::Null),
        "e0": e0_cathode,
        "reduction": rd(&cathode_entry),
    }));
    map.insert("e0_anode".into(), json!(e0_anode));
    map.insert("e0_cathode".into(), json!(e0_cathode));
    map.insert("e0_cell".into(), json!((e0_cell * 1e4).round() / 1e4));
    map.insert("e_cell".into(), json!((e_cell * 1e4).round() / 1e4));
    map.insert("unit".into(), json!("V"));
    map.insert("electrons".into(), json!(n as i64));
    map.insert("delta_g_kj_per_mol".into(), json!((delta_g * 1e4).round() / 1e4));
    map.insert("spontaneous".into(), json!(e_cell > 0.0));
    map.insert("formatted".into(), json!(format!("{e_cell:.2} V")));
    map.insert("answer".into(), json!(format!("{e_cell:.2} V")));
    map.insert("formula_used".into(), json!("E°cell = E°cathode − E°anode; ΔG° = −nFE°cell"));
    map.insert("steps".into(), json!([
        {"rule": "Identify anode and cathode", "detail": format!("Anode (oxidation): {} ({e0_anode} V); cathode (reduction): {} ({e0_cathode} V)", anode_entry.get("id").and_then(Value::as_str).unwrap_or(""), cathode_entry.get("id").and_then(Value::as_str).unwrap_or("")), "latex": ""},
        {"rule": "Compute the cell potential", "detail": format!("E°cell = {e0_cathode} − ({e0_anode}) = {e0_cell:.2} V"), "latex": ""},
        {"rule": "Gibbs energy", "detail": format!("ΔG° = −nFE°cell = {delta_g:.1} kJ/mol"), "latex": ""}
    ]));
    map.insert("summary".into(), json!(format!("E°cell = {e0_cell:.2} V ({})", if e0_cell > 0.0 { "spontaneous" } else { "non-spontaneous" })));
    Ok(ok_map("electrochemistry", map))
}

// ---------------------------------------------------------------------------
// Thermochemistry
// ---------------------------------------------------------------------------

fn species_record(formula_text: &str, state: Option<&str>) -> Option<&'static Value> {
    let species = data::thermo().get("species")?.as_array()?;
    let clean = clean_species_token(formula_text);
    let mut fallback = None;
    for sp in species {
        if sp.get("formula").and_then(Value::as_str) == Some(clean.as_str()) {
            if let Some(st) = state {
                if sp.get("state").and_then(Value::as_str) == Some(st) {
                    return Some(sp);
                }
            }
            if fallback.is_none() {
                fallback = Some(sp);
            }
        }
    }
    fallback
}

pub fn thermochemistry(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    // Calorimetry: q = m c ΔT
    if let Some(mass) = arg_f64(args, &["mass_g", "mass"]) {
        let specific = arg_f64(args, &["specific_heat", "c", "specific_heat_j_per_g_c"]).or_else(|| {
            let substance = arg_str(args, &["substance"])?;
            let heats = data::thermo().get("specificHeats")?.as_array()?;
            let lower = substance.to_ascii_lowercase();
            heats.iter().find_map(|h| {
                let name = h.get("substance").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
                let form = h.get("formula").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
                if name == lower || form == lower {
                    h.get("cp_J_per_g_K").and_then(Value::as_f64)
                } else {
                    None
                }
            })
        }).ok_or_else(|| ToolError::new("missing_data", "specific_heat or a known substance is required"))?;
        let delta_t = arg_f64(args, &["delta_t", "delta_t_c", "delta_temperature"]).ok_or_else(|| ToolError::invalid("delta_t is required"))?;
        let heat_j = mass * specific * delta_t;
        map.insert("mode".into(), json!("calorimetry"));
        map.insert("mass_g".into(), json!(mass));
        map.insert("specific_heat_j_per_g_c".into(), json!(specific));
        map.insert("delta_t_c".into(), json!(delta_t));
        map.insert("heat_j".into(), json!((heat_j * 100.0).round() / 100.0));
        map.insert("heat_kj".into(), json!((heat_j / 1000.0 * 1e4).round() / 1e4));
        map.insert("endothermic".into(), json!(delta_t > 0.0));
        map.insert("exothermic".into(), json!(delta_t < 0.0));
        map.insert("formula_used".into(), json!("q = m c ΔT"));
        map.insert("steps".into(), json!([
            {"rule": "Heat equation", "detail": "q = m c ΔT", "latex": "q = mc\\Delta T"},
            {"rule": "Substitute", "detail": format!("q = {mass} × {specific} × {delta_t} = {:.2} J", heat_j), "latex": ""}
        ]));
        map.insert("summary".into(), json!(format!("q = {:.2} J ({:.4} kJ)", heat_j, heat_j / 1000.0)));
        return Ok(ok_map("thermochemistry", map));
    }
    // Delta G from delta H and delta S
    if let Some(dh) = arg_f64(args, &["delta_h", "delta_h_kj_per_mol"]) {
        let temperature = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
        let ds = arg_f64(args, &["delta_s", "delta_s_j_per_mol_k"]).unwrap_or(0.0);
        let dg = dh - temperature * ds / 1000.0;
        let k = (-dg * 1000.0 / (R_J * temperature)).exp();
        map.insert("mode".into(), json!("gibbs"));
        map.insert("delta_h_kj_per_mol".into(), json!(dh));
        map.insert("delta_s_j_per_mol_k".into(), json!(ds));
        map.insert("temperature_k".into(), json!(temperature));
        map.insert("delta_g_kj_per_mol".into(), json!((dg * 1e4).round() / 1e4));
        map.insert("equilibrium_constant".into(), json!(k));
        map.insert("spontaneous".into(), json!(dg < 0.0));
        map.insert("formula_used".into(), json!("ΔG = ΔH − TΔS; ΔG° = −RT ln K"));
        map.insert("summary".into(), json!(format!("ΔG = {:.2} kJ/mol", dg)));
        return Ok(ok_map("thermochemistry", map));
    }
    // Reaction thermochemistry from an equation
    let equation_text = require_text(args, &["equation", "reaction", "input"], "equation")?;
    let balanced = rx::balance_equation(&equation_text)?;
    let temperature = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
    let mut dh = 0.0;
    let mut ds = 0.0;
    let mut missing: Vec<String> = Vec::new();
    let mut terms = Vec::new();
    for (formula_text, coeff) in &balanced.reactants {
        match species_record(formula_text, None) {
            Some(rec) => {
                let h = rec.get("dHf").and_then(Value::as_f64).unwrap_or(0.0);
                let s = rec.get("S").and_then(Value::as_f64).unwrap_or(0.0);
                dh -= h * *coeff as f64;
                ds -= s * *coeff as f64;
                terms.push(json!({"formula": formula_text, "coefficient": coeff, "dHf": h, "S": s, "side": "reactant"}));
            }
            None => missing.push(formula_text.clone()),
        }
    }
    for (formula_text, coeff) in &balanced.products {
        match species_record(formula_text, None) {
            Some(rec) => {
                let h = rec.get("dHf").and_then(Value::as_f64).unwrap_or(0.0);
                let s = rec.get("S").and_then(Value::as_f64).unwrap_or(0.0);
                dh += h * *coeff as f64;
                ds += s * *coeff as f64;
                terms.push(json!({"formula": formula_text, "coefficient": coeff, "dHf": h, "S": s, "side": "product"}));
            }
            None => missing.push(formula_text.clone()),
        }
    }
    if !missing.is_empty() {
        return Err(ToolError::new("missing_data", format!("No formation enthalpy data for: {}", missing.join(", "))));
    }
    let dg = dh - temperature * ds / 1000.0;
    let k = (-dg * 1000.0 / (R_J * temperature)).exp();
    map.insert("mode".into(), json!("reaction"));
    map.insert("equation".into(), json!(format!("{} {} {}", balanced.reactants.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + "), balanced.arrow, balanced.products.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + "))));
    map.insert("delta_h_kj_per_mol".into(), json!((dh * 1e4).round() / 1e4));
    map.insert("delta_s_j_per_mol_k".into(), json!((ds * 1e4).round() / 1e4));
    map.insert("delta_g_kj_per_mol".into(), json!((dg * 1e4).round() / 1e4));
    map.insert("temperature_k".into(), json!(temperature));
    map.insert("equilibrium_constant".into(), json!(k));
    map.insert("exothermic".into(), json!(dh < 0.0));
    map.insert("spontaneous".into(), json!(dg < 0.0));
    map.insert("species".into(), json!(terms));
    map.insert("formula_used".into(), json!("ΔH° = ΣΔHf°(products) − ΣΔHf°(reactants)"));
    map.insert("summary".into(), json!(format!("ΔH° = {:.2} kJ/mol, ΔG° = {:.2} kJ/mol", dh, dg)));
    Ok(ok_map("thermochemistry", map))
}

// ---------------------------------------------------------------------------
// Equilibrium
// ---------------------------------------------------------------------------

fn power_term(species: &str, coeff: i64) -> String {
    if coeff == 1 {
        format!("[{species}]")
    } else {
        format!("[{species}]^{coeff}")
    }
}

fn power_term_latex(species: &str, coeff: i64) -> String {
    if coeff == 1 {
        format!("[{species}]")
    } else {
        format!("[{species}]^{coeff}")
    }
}

pub fn equilibrium(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    // Kp <-> Kc conversion
    if let (Some(kc), Some(delta_n)) = (arg_f64(args, &["kc"]), arg_f64(args, &["delta_n", "delta_n_gas"])) {
        let temperature = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
        let kp = kc * (R_GAS * temperature).powf(delta_n);
        map.insert("mode".into(), json!("kp_kc"));
        map.insert("kc".into(), json!(kc));
        map.insert("delta_n_gas".into(), json!(delta_n));
        map.insert("temperature_k".into(), json!(temperature));
        map.insert("kp".into(), json!(kp));
        map.insert("formula_used".into(), json!("Kp = Kc (RT)^Δn"));
        map.insert("summary".into(), json!(format!("Kp = {kp:.4e}")));
        return Ok(ok_map("equilibrium", map));
    }
    if let (Some(kp), Some(delta_n)) = (arg_f64(args, &["kp"]), arg_f64(args, &["delta_n", "delta_n_gas"])) {
        let temperature = arg_f64(args, &["temperature_k", "temperature"]).unwrap_or(298.15);
        let kc = kp / (R_GAS * temperature).powf(delta_n);
        map.insert("mode".into(), json!("kp_kc"));
        map.insert("kp".into(), json!(kp));
        map.insert("delta_n_gas".into(), json!(delta_n));
        map.insert("temperature_k".into(), json!(temperature));
        map.insert("kc".into(), json!(kc));
        map.insert("formula_used".into(), json!("Kc = Kp / (RT)^Δn"));
        map.insert("summary".into(), json!(format!("Kc = {kc:.4e}")));
        return Ok(ok_map("equilibrium", map));
    }
    let equation_text = require_text(args, &["equation", "reaction", "input"], "equation")?;
    let cleaned = equation_text
        .replace("\\ce{", "")
        .replace('}', "")
        .replace("<=>", "->")
        .replace('⇌', "->")
        .replace('↔', "->")
        .replace('→', "->");
    let balanced = rx::balance_equation(&cleaned).map_err(|e| ToolError::new("parse_error", format!("Could not read the equilibrium equation: {}", e.message)))?;
    // Omit pure solids and liquids from the expression.
    let state_of = |formula_text: &str| -> String {
        let stripped = cleaned.to_string();
        let needle = format!("{formula_text}(");
        if let Some(pos) = stripped.find(&needle) {
            let rest = &stripped[pos + needle.len()..];
            if let Some(end) = rest.find(')') {
                return rest[..end].to_string();
            }
        }
        String::new()
    };
    let mut numerator: Vec<(String, i64)> = Vec::new();
    let mut denominator: Vec<(String, i64)> = Vec::new();
    let mut delta_n_gas = 0i64;
    let state_kind = |f: &str| -> String {
        let explicit = state_of(f);
        if explicit.is_empty() { rx::ambient_state(f).to_string() } else { explicit }
    };
    for (f, c) in &balanced.products {
        let kind = state_kind(f);
        if kind == "g" || kind == "aq" {
            numerator.push((f.clone(), *c));
        }
        if kind == "g" {
            delta_n_gas += c;
        }
    }
    for (f, c) in &balanced.reactants {
        let kind = state_kind(f);
        if kind == "g" || kind == "aq" {
            denominator.push((f.clone(), *c));
        }
        if kind == "g" {
            delta_n_gas -= c;
        }
    }
    if numerator.is_empty() && denominator.is_empty() {
        numerator = balanced.products.clone();
        denominator = balanced.reactants.clone();
    }
    let num_text = numerator.iter().map(|(f, c)| power_term(f, *c)).collect::<Vec<_>>().join(" * ");
    let den_text = denominator.iter().map(|(f, c)| power_term(f, *c)).collect::<Vec<_>>().join(" * ");
    let k_expression = if denominator.is_empty() {
        format!("{num_text}")
    } else if denominator.len() > 1 {
        format!("{num_text} / ({den_text})")
    } else {
        format!("{num_text} / {den_text}")
    };
    let num_latex = numerator.iter().map(|(f, c)| power_term_latex(f, *c)).collect::<Vec<_>>().join(" * ");
    let den_latex = denominator.iter().map(|(f, c)| power_term_latex(f, *c)).collect::<Vec<_>>().join(" * ");
    let k_latex = if denominator.is_empty() {
        num_latex.clone()
    } else if denominator.len() > 1 {
        format!("\\frac{{{num_latex}}}{{{den_latex}}}")
    } else {
        format!("\\frac{{{num_latex}}}{{{den_latex}}}")
    };
    let equation_unicode = format!(
        "{} ⇌ {}",
        balanced.reactants.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + "),
        balanced.products.iter().map(|(f, c)| if *c == 1 { f.clone() } else { format!("{c}{f}") }).collect::<Vec<_>>().join(" + ")
    );
    map.insert("mode".into(), json!("k_expression"));
    map.insert("equation".into(), json!(equation_unicode));
    map.insert("k_expression".into(), json!(k_expression));
    map.insert("k_expression_latex".into(), json!(k_latex));
    map.insert("delta_n_gas".into(), json!(delta_n_gas));
    map.insert("formula_used".into(), json!("K = (products)^coeff / (reactants)^coeff (pure solids and liquids omitted)"));
    // Reaction quotient and direction when concentrations are given.
    if let Some(Value::Object(conc)) = args.get("concentrations") {
        let mut q = 1.0f64;
        for (f, c) in &numerator {
            if let Some(v) = conc.get(f).and_then(Value::as_f64) {
                q *= v.powi(*c as i32);
            }
        }
        for (f, c) in &denominator {
            if let Some(v) = conc.get(f).and_then(Value::as_f64) {
                if v != 0.0 {
                    q /= v.powi(*c as i32);
                }
            }
        }
        map.insert("reaction_quotient".into(), json!(q));
        if let Some(kc) = arg_f64(args, &["kc", "k"]) {
            let direction = if (q - kc).abs() <= 0.05 * kc { "at equilibrium" } else if q < kc { "forward" } else { "reverse" };
            map.insert("kc".into(), json!(kc));
            map.insert("direction".into(), json!(direction));
        }
    }
    map.insert("summary".into(), json!(format!("K = {k_expression}")));
    Ok(ok_map("equilibrium", map))
}
