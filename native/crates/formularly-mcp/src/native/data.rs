//! Bundled data tables of the JavaScript engine, embedded as JSON.
//!
//! The tables are the application's own data (periodic table, CODATA
//! constants, thermodynamic and electrochemical data, reaction rules, Unicode
//! symbol table, LaTeX symbol maps) compiled into the binary so every tool
//! runs offline without reading files from disk.

use serde_json::Value;
use std::sync::OnceLock;

macro_rules! embedded {
    ($fn_name:ident, $file:literal) => {
        pub fn $fn_name() -> &'static Value {
            static CELL: OnceLock<Value> = OnceLock::new();
            CELL.get_or_init(|| {
                serde_json::from_str(include_str!(concat!("../../data/", $file)))
                    .expect("embedded data table is valid JSON")
            })
        }
    };
}

embedded!(elements_doc, "elements.json");
embedded!(symbols_doc, "symbols.json");
embedded!(codata_doc, "codata.json");
embedded!(thermo_doc, "thermo.json");
embedded!(reaction_doc, "reaction.json");
embedded!(oxidation_doc, "oxidation.json");
embedded!(acids_bases_doc, "acids_bases.json");
embedded!(latex_symbols_doc, "latex_symbols.json");

/// The 118 element records.
pub fn elements() -> &'static Vec<Value> {
    elements_doc()
        .get("elements")
        .and_then(Value::as_array)
        .expect("elements table")
}

/// Look up an element by exact symbol (`Fe`), case-insensitive name or atomic
/// number.
pub fn find_element(query: &str) -> Option<&'static Value> {
    let q = query.trim();
    if q.is_empty() {
        return None;
    }
    if let Ok(z) = q.parse::<u64>() {
        if let Some(el) = elements().iter().find(|e| e.get("atomicNumber").and_then(Value::as_u64) == Some(z)) {
            return Some(el);
        }
    }
    let lower = q.to_ascii_lowercase();
    for el in elements() {
        let symbol = el.get("symbol").and_then(Value::as_str).unwrap_or("");
        if symbol == q || symbol.eq_ignore_ascii_case(&lower) {
            return Some(el);
        }
    }
    for el in elements() {
        let name = el.get("name").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
        let iupac = el.get("nameIUPAC").and_then(Value::as_str).unwrap_or("").to_ascii_lowercase();
        if name == lower || (!iupac.is_empty() && iupac == lower) {
            return Some(el);
        }
        if let Some(aliases) = el.get("aliases").and_then(Value::as_array) {
            if aliases.iter().any(|a| a.as_str().map(|s| s.eq_ignore_ascii_case(&lower)).unwrap_or(false)) {
                return Some(el);
            }
        }
    }
    None
}

/// Atomic weight (CIAAW abridged value) for an element symbol.
pub fn atomic_weight(symbol: &str) -> Option<f64> {
    elements()
        .iter()
        .find(|e| e.get("symbol").and_then(Value::as_str) == Some(symbol))
        .and_then(|e| e.get("atomicWeight").and_then(Value::as_f64))
}

/// Whether a symbol is one of the 118 elements.
pub fn is_element(symbol: &str) -> bool {
    atomic_weight(symbol).is_some()
}

pub fn codata_rows() -> &'static Vec<Value> {
    codata_doc().get("rows").and_then(Value::as_array).expect("codata rows")
}

pub fn thermo() -> &'static Value {
    thermo_doc()
}

pub fn reaction() -> &'static Value {
    reaction_doc()
}

pub fn oxidation() -> &'static Value {
    oxidation_doc()
}

pub fn acids_bases() -> &'static Value {
    acids_bases_doc()
}

pub fn latex_symbols() -> &'static Value {
    latex_symbols_doc()
}

/// Unicode symbols list from the bundled symbol database.
pub fn symbols() -> &'static Vec<Value> {
    symbols_doc().get("symbols").and_then(Value::as_array).expect("symbols table")
}

/// Standard molar volumes and other shared physical constants.
pub fn thermo_constant(name: &str) -> Option<f64> {
    thermo().get("constants").and_then(|c| c.get(name)).and_then(Value::as_f64)
}

/// Common species names (formula -> name) from the reaction data.
pub fn species_name(formula: &str) -> Option<&'static str> {
    let reaction = reaction();
    if let Some(names) = reaction.get("element_names").and_then(Value::as_object) {
        if let Some(name) = names.get(formula).and_then(Value::as_str) {
            return Some(name);
        }
    }
    if let Some(ions) = reaction.get("polyatomic_ions").and_then(Value::as_array) {
        for ion in ions {
            if ion.get("formula").and_then(Value::as_str) == Some(formula) {
                if let Some(name) = ion.get("name").and_then(Value::as_str) {
                    return Some(name);
                }
            }
        }
    }
    if let Some(acids) = reaction.get("acids").and_then(Value::as_array) {
        for acid in acids {
            if acid.get("formula").and_then(Value::as_str) == Some(formula) {
                if let Some(name) = acid.get("name").and_then(Value::as_str) {
                    return Some(name);
                }
            }
        }
    }
    if let Some(species) = thermo().get("species").and_then(Value::as_array) {
        for sp in species {
            if sp.get("formula").and_then(Value::as_str) == Some(formula) {
                if let Some(name) = sp.get("name").and_then(Value::as_str) {
                    return Some(name);
                }
            }
        }
    }
    None
}
