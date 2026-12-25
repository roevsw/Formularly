//! Tool behaviour through the registry and both result envelopes.

use formularly_mcp::engine::{CompositeEngine, FnEngine, ToolEngine};
use formularly_mcp::native::NativeEngine;
use formularly_mcp::tools::{invoke_tool, mcp_call_tool, tool_names};
use serde_json::{json, Value};
use std::sync::Arc;

fn native() -> NativeEngine {
    NativeEngine::new()
}

fn ok(name: &str, args: Value) -> Value {
    let result = invoke_tool(&native(), name, Some(&args));
    assert_eq!(result["ok"], true, "{name} failed: {result}");
    assert_eq!(result["tool"], name);
    assert!(result["elapsed_ms"].is_number());
    result
}

fn err(name: &str, args: Value) -> String {
    let result = invoke_tool(&native(), name, Some(&args));
    assert_eq!(result["ok"], false, "{name} unexpectedly succeeded: {result}");
    result["error"]["code"].as_str().unwrap().to_string()
}

#[test]
fn every_registered_tool_has_a_handler() {
    let engine = native();
    for name in tool_names() {
        if name == "ocr_equation" {
            let r = engine.call(name, &json!({"svg": "<svg/>"})).unwrap();
            assert_eq!(r["ok"], false);
            assert_eq!(r["error"]["code"], "recognition_failed");
            continue;
        }
        // Each handler must be reached (its error must not be engine_unavailable).
        let r = engine.call(name, &json!({}));
        if let Err(e) = r {
            assert_ne!(e.code, "engine_unavailable", "{name} has no handler");
        }
    }
}

#[test]
fn calculate_exact_arithmetic() {
    assert_eq!(ok("calculate", json!({"expression": "2+3×4"}))["result"], "14");
    let r = ok("calculate", json!({"expression": "0.1+0.2"}));
    assert_eq!(r["result"], "0.3");
    assert_eq!(r["exact"], "3/10");
    assert_eq!(r["decimal"], "0.3");
    let r = ok("calculate", json!({"expression": "1/3 + 1/6"}));
    assert_eq!(r["result"], "1/2");
    assert_eq!(r["exact"], "1/2");
    assert_eq!(r["decimal"], "0.5");
    assert_eq!(r["result_latex"], "\\frac{1}{2}");
    assert_eq!(ok("calculate", json!({"expression": "sin(30)", "angle_mode": "deg"}))["result"], "1/2");
    assert_eq!(ok("calculate", json!({"expression": "ln(e^2)"}))["result"], "2");
    assert_eq!(ok("calculate", json!({"expression": "10!"}))["result"], "3628800");
    assert_eq!(ok("calculate", json!({"expression": "nCr(10,3)"}))["result"], "120");
    assert_eq!(ok("calculate", json!({"expression": "nPr(10,3)"}))["result"], "720");
    let r = ok("calculate", json!({"expression": "(1+2i)(3−i)"}));
    assert_eq!(r["result"], "5+5i");
    assert_eq!(r["complex"], true);
    let r = ok("calculate", json!({"expression": "√(−4)"}));
    assert_eq!(r["result"], "2i");
    assert_eq!(r["exact"], "2i");
    assert_eq!(ok("calculate", json!({"expression": "0xFF"}))["result"], "255");
    assert_eq!(ok("calculate", json!({"expression": "2^3^2"}))["result"], "512");
    assert_eq!(ok("calculate", json!({"expression": "5!"}))["result"], "120");
    assert_eq!(ok("calculate", json!({"expression": "gcd(18,24)"}))["result"], "6");
    assert_eq!(ok("calculate", json!({"expression": "lcm(4,6)"}))["result"], "12");
    assert_eq!(ok("calculate", json!({"expression": "sin(pi/2)", "angle_mode": "rad"}))["result"], "1");
    assert_eq!(ok("calculate", json!({"expression": "cos(100)", "angle_mode": "grad"}))["result"], "0");
    assert_eq!(ok("calculate", json!({"expression": "tan(45)", "angle_mode": "deg"}))["result"], "1");
    assert_eq!(ok("calculate", json!({"expression": "asin(0.5)", "angle_mode": "deg"}))["result"], "30");
    assert_eq!(ok("calculate", json!({"expression": "atan2(1,1)", "angle_mode": "deg"}))["result"], "45");
    let r = ok("calculate", json!({"expression": "1/3", "precision": 6}));
    assert_eq!(r["decimal"], "0.333333");
    assert_eq!(r["result"], "1/3");
    let r = ok("calculate", json!({"expression": "123456", "number_format": "scientific", "precision": 4}));
    assert_eq!(r["decimal"], "1.235e+05");
    assert!(r["decimal_latex"].as_str().unwrap().contains("10^{5}"));
    let r = ok("calculate", json!({"expression": "123456", "number_format": "engineering", "precision": 4}));
    assert_eq!(r["decimal"], "123.5e+03");
    assert_eq!(ok("calculate", json!({"expression": "mean(2,4,6)"}))["result"], "4");
}

#[test]
fn calculate_error_codes() {
    assert_eq!(err("calculate", json!({"expression": ""})), "invalid_arguments");
    assert_eq!(err("calculate", json!({})), "invalid_arguments");
    assert_eq!(err("calculate", json!({"expression": "2+2", "angle_mode": "turns"})), "invalid_arguments");
    assert_eq!(err("calculate", json!({"expression": "1/0"})), "division_by_zero");
    assert_eq!(err("calculate", json!({"expression": "nope(2)"})), "unknown_function");
    assert_eq!(err("calculate", json!({"expression": "sqrt(-4)", "complex_mode": false})), "complex_result");
    assert_eq!(err("calculate", json!({"expression": "x+1"})), "parse_error");
}

#[test]
fn base_convert_and_constants() {
    let r = ok("base_convert", json!({"value": "0xFF", "to_base": 10}));
    assert_eq!(r["result"], "255");
    assert_eq!(r["from_base"], 16);
    assert_eq!(r["binary"], "11111111");
    assert_eq!(r["octal"], "377");
    assert_eq!(r["hexadecimal"], "FF");
    assert_eq!(ok("base_convert", json!({"value": 255, "to_base": 16}))["result"], "FF");
    assert_eq!(ok("base_convert", json!({"value": "1010", "from_base": 2, "to_base": 10}))["result"], "10");
    assert_eq!(err("base_convert", json!({"value": "12", "from_base": 2})), "parse_error");
    let c = ok("physical_constants", json!({"query": "Planck"}));
    let list = c["constants"].as_array().unwrap();
    assert!(list.len() >= 2);
    let planck = list.iter().find(|c| c["name"] == "Planck constant").expect("Planck constant listed");
    assert_eq!(planck["symbol"], "h");
    assert!((planck["value"].as_f64().unwrap() - 6.62607015e-34).abs() < 1e-44);
    assert_eq!(planck["exact"], true);
    assert!(list.iter().any(|c| c["name"] == "reduced Planck constant"));
    assert!(c["count"].as_u64().unwrap() >= 2);
}

#[test]
fn chemistry_formula_tools() {
    let r = ok("molar_mass", json!({"formula": "H2O"}));
    assert_eq!(r["formatted"], "18.015 g/mol");
    assert_eq!(r["molar_mass"], 18.015);
    assert_eq!(r["display_formula"], "H₂O");
    assert!((r["percent_composition"]["H"].as_f64().unwrap() - 11.1907).abs() < 0.001);
    assert!((r["percent_composition"]["O"].as_f64().unwrap() - 88.8093).abs() < 0.001);
    assert_eq!(err("molar_mass", json!({"formula": "Qq2"})), "unknown_element");
    assert_eq!(err("molar_mass", json!({"formula": "H2(O"})), "formula_error");
    let r = ok("molar_mass", json!({"formula": "CuSO4·5H2O"}));
    assert!((r["molar_mass"].as_f64().unwrap() - 249.681).abs() < 0.01);
    let r = ok("molar_mass", json!({"formula": "CaCO3"}));
    assert_eq!(r["formatted"], "100.09 g/mol");
    let r = ok("percent_composition", json!({"formula": "H2O"}));
    assert_eq!(r["composition"][0]["element"], "O");
    assert_eq!(r["composition"][0]["percent_display"], "88.81%");
    let r = ok("empirical_formula", json!({"composition": {"C": 40.0, "H": 6.7, "O": 53.3}}));
    assert_eq!(r["empirical_formula"], "CH2O");
    assert_eq!(r["ratios"]["H"], 2);
    let r = ok("empirical_formula", json!({"composition": {"C": 40.0, "H": 6.7, "O": 53.3}, "molar_mass": 180.0}));
    assert_eq!(r["molecular_formula"], "C6H12O6");
    let r = ok("element_info", json!({"query": "Fe"}));
    assert_eq!(r["symbol"], "Fe");
    assert_eq!(r["atomic_number"], 26);
    assert!((r["atomic_weight"].as_f64().unwrap() - 55.845).abs() < 1e-9);
    assert_eq!(ok("element_info", json!({"all": true}))["count"], 118);
}

#[test]
fn balancing_and_prediction() {
    let r = ok("balance_chemical_equation", json!({"equation": "H2 + O2 -> H2O"}));
    assert_eq!(r["equation"], "2H2 + O2 -> 2H2O");
    assert_eq!(r["coefficients"], json!([2, 1, 2]));
    assert_eq!(r["verified"], true);
    assert_eq!(r["elements"], json!(["H", "O"]));
    let r = ok("balance_chemical_equation", json!({"equation": "Fe2O3 + CO -> Fe + CO2"}));
    assert_eq!(r["equation"], "Fe2O3 + 3CO -> 2Fe + 3CO2");
    let r = ok("balance_chemical_equation", json!({"equation": "MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O"}));
    assert_eq!(r["charged"], true);
    assert_eq!(r["equation"], "MnO4- + 5Fe2+ + 8H+ -> Mn2+ + 5Fe3+ + 4H2O");

    let r = ok("predict_products", json!({"reactants": "CH4 + O2"}));
    assert_eq!(r["reaction_type"], "combustion");
    assert_eq!(r["equation"], "CH4 + 2O2 → CO2 + 2H2O");
    assert_eq!(r["verified"], true);
    let r = ok("predict_products", json!({"reactants": "HCl + NaOH"}));
    assert_eq!(r["reaction_type"], "neutralisation");
    assert_eq!(r["equation"], "HCl + NaOH → NaCl + H2O");
    let r = ok("predict_products", json!({"reactants": "AgNO3 + NaCl"}));
    assert_eq!(r["reaction_type"], "double replacement (precipitation)");
    assert_eq!(r["equation"], "AgNO3 + NaCl → AgCl(s) + NaNO3");
    let r = ok("predict_products", json!({"reactants": "Cu + AgNO3"}));
    assert_eq!(r["reaction_type"], "single replacement");
    assert_eq!(r["equation"], "Cu + 2AgNO3 → Cu(NO3)2 + 2Ag");
    let r = ok("predict_products", json!({"reactants": "Cu + HCl"}));
    assert_eq!(r["reaction_type"], "no reaction");
    assert_eq!(r["no_reaction"], true);
    assert_eq!(r["predicted"], false);
    let r = ok("predict_products", json!({"reactants": "CaCO3", "conditions": "heat"}));
    assert_eq!(r["reaction_type"], "decomposition");
    assert_eq!(r["equation"], "CaCO3 → CaO + CO2");
    let r = ok("predict_products", json!({"reactants": "XeF4 + Kr"}));
    assert_eq!(r["cannot_predict"], true);
    assert_eq!(r["predicted"], false);
    assert_eq!(r["products"], json!([]));
    let r = ok("predict_products", json!({"reactants": "Fe + O2"}));
    assert_eq!(r["reaction_type"], "synthesis");
    assert_eq!(r["equation"], "4Fe + 3O2 → 2Fe2O3");
    let r = ok("predict_products", json!({"reactants": "KMnO4 + HCl"}));
    assert_eq!(r["reaction_type"], "redox");
    assert_eq!(r["equation"], "2KMnO4 + 16HCl → 2KCl + 2MnCl2 + 5Cl2 + 8H2O");
}

#[test]
fn stoichiometry_ph_and_gases() {
    let r = ok("stoichiometry", json!({"equation": "H2 + O2 -> H2O", "given": {"H2": {"grams": 4.0}}, "target": "H2O"}));
    assert!((r["theoretical_yield_g"].as_f64().unwrap() - 35.74404762).abs() < 1e-6);
    assert_eq!(r["answer"], "35.7 g");
    assert_eq!(r["limiting_reagent_species"], "H2");
    let r = ok("stoichiometry", json!({"equation": "2H2 + O2 -> 2H2O",
        "given": [{"species": "H2", "grams": 10.0}, {"species": "O2", "grams": 32.0}], "target": "H2O"}));
    assert_eq!(r["limiting_reagent_species"], "O2");
    assert!((r["theoretical_yield_g"].as_f64().unwrap() - 36.0).abs() < 0.05);

    let r = ok("ph", json!({"substance": "HCl", "concentration_m": 0.01}));
    assert_eq!(r["ph"], 2.0);
    assert_eq!(r["ph_display"], "2.00");
    assert_eq!(r["method"], "strong acid");
    let r = ok("ph", json!({"substance": "CH3COOH", "concentration_m": 0.10, "ka": 1.8e-5}));
    assert_eq!(r["ph"], 2.88);
    assert_eq!(r["approximation_ph"], 2.87);
    assert_eq!(r["method"], "weak acid (exact quadratic)");
    let r = ok("ph", json!({"substance": "NaOH", "concentration_m": 0.01}));
    assert!((r["ph"].as_f64().unwrap() - 12.0).abs() < 0.01);

    let r = ok("gas_law", json!({"moles": 1.0, "temperature": 273.15, "pressure": 1.0, "solve_for": "V"}));
    assert_eq!(r["formatted"], "22.4 L");
    assert!((r["value"].as_f64().unwrap() - 22.41397).abs() < 0.001);
    let r = ok("gas_law", json!({"pressure": 2.0, "volume": 10.0, "temperature": 300.0, "solve_for": "n"}));
    assert!((r["value"].as_f64().unwrap() - 0.8126).abs() < 0.01);
}

#[test]
fn solutions_oxidation_and_ionic() {
    let r = ok("solution", json!({"mode": "dilution", "c1": 2.0, "v1": 50, "c2": 0.5}));
    assert_eq!(r["formatted"], "200 mL");
    assert_eq!(r["value"], 200.0);
    let r = ok("solution", json!({"mode": "molarity", "moles": 0.5, "volume_l": 2.0}));
    assert_eq!(r["molarity"], 0.25);

    let r = ok("oxidation_states", json!({"formula": "KMnO4", "element": "Mn"}));
    assert_eq!(r["oxidation_state"], 7);
    assert_eq!(r["oxidation_states_display"]["Mn"], "+7");
    assert_eq!(r["sum_check"], true);
    let r = ok("oxidation_states", json!({"formula": "H2O2"}));
    assert_eq!(r["oxidation_states"]["O"], -1);
    let r = ok("oxidation_states", json!({"formula": "Fe3O4"}));
    assert_eq!(r["oxidation_states"]["Fe"], "8/3");
    let r = ok("oxidation_states", json!({"equation": "2KMnO4 + 16HCl -> 2KCl + 2MnCl2 + 5Cl2 + 8H2O"}));
    assert_eq!(r["mode"], "reaction");
    assert_eq!(r["is_redox"], true);

    let r = ok("net_ionic_equation", json!({"equation": "AgNO3 + NaCl -> AgCl + NaNO3"}));
    assert_eq!(r["net_ionic"], "Ag⁺ + Cl⁻ → AgCl(s)");
    assert_eq!(r["net_ionic_ascii"], "Ag+ + Cl- -> AgCl(s)");
    assert_eq!(r["spectator_ions"], json!(["NO₃⁻", "Na⁺"]));
    assert!(r["complete_ionic"].as_str().unwrap().contains("AgCl(s)"));
}

#[test]
fn electrochemistry_thermochemistry_equilibrium() {
    let r = ok("electrochemistry", json!({"cell": "Zn | Zn2+ || Cu2+ | Cu"}));
    assert_eq!(r["e0_cell"], 1.1);
    assert_eq!(r["electrons"], 2);
    assert!((r["delta_g_kj_per_mol"].as_f64().unwrap() + 212.2677).abs() < 0.01);
    assert_eq!(r["spontaneous"], true);
    assert_eq!(r["formatted"], "1.10 V");
    let r = ok("electrochemistry", json!({"current_a": 2.0, "time_s": 96500.0, "electrons": 2, "molar_mass": 63.546}));
    assert_eq!(r["mode"], "faraday");
    assert!((r["moles_electrons"].as_f64().unwrap() - 2.0).abs() < 0.01);
    assert!((r["mass_g"].as_f64().unwrap() - 63.546).abs() < 0.5);

    let r = ok("thermochemistry", json!({"mass_g": 100, "specific_heat": 4.184, "delta_t": 10}));
    assert_eq!(r["heat_j"], 4184.0);
    assert_eq!(r["heat_kj"], 4.184);
    assert_eq!(r["exothermic"], false);
    let r = ok("thermochemistry", json!({"delta_h": -100.0, "delta_s": 100.0, "temperature_k": 298.15}));
    assert!((r["delta_g_kj_per_mol"].as_f64().unwrap() + 129.815).abs() < 0.01);
    assert_eq!(r["spontaneous"], true);
    let r = ok("thermochemistry", json!({"equation": "N2 + 3H2 -> 2NH3"}));
    assert!(r["delta_h_kj_per_mol"].as_f64().unwrap() < 0.0);

    let r = ok("equilibrium", json!({"equation": "N2 + 3H2 <=> 2NH3"}));
    assert_eq!(r["k_expression"], "[NH3]^2 / ([N2] * [H2]^3)");
    assert_eq!(r["k_expression_latex"], "\\frac{[NH3]^2}{[N2] * [H2]^3}");
    assert_eq!(r["delta_n_gas"], -2);
    let r = ok("equilibrium", json!({"kc": 1.0, "delta_n": 1.0, "temperature_k": 298.15}));
    assert!(r["kp"].as_f64().unwrap() > 24.0);
}

#[test]
fn symbolic_mathematics() {
    let r = ok("solve_equation", json!({"equation": "x^2-1=0"}));
    assert_eq!(r["solutions"], json!(["-1", "1"]));
    assert_eq!(r["variable"], "x");
    let r = ok("solve_equation", json!({"equation": "x^2 - 5x + 6 = 0"}));
    assert_eq!(r["solutions"], json!(["2", "3"]));
    let r = ok("solve_equation", json!({"equation": "2x + 3 = 7"}));
    assert_eq!(r["solutions"], json!(["2"]));
    let r = ok("solve_equation", json!({"equations": ["x + y = 3", "x - y = 1"]}));
    assert_eq!(r["type"], "system");
    assert_eq!(r["solutions"], json!([{"x": "2"}, {"y": "1"}]));
    let r = ok("solve_equation", json!({"equation": "x^2 = 2"}));
    assert_eq!(r["solutions"].as_array().unwrap().len(), 2);
    assert_eq!(err("solve_equation", json!({"equation": "sin(x)=0.5"})), "no_solution");

    let r = ok("simplify_expression", json!({"expression": "2*x + 3*x + x^2"}));
    assert_eq!(r["result"], "x**2 + 5*x");
    assert_eq!(r["verified"], true);
    let r = ok("expand_expression", json!({"expression": "(x+1)^3"}));
    assert_eq!(r["result"], "x**3 + 3*x**2 + 3*x + 1");
    let r = ok("factor_expression", json!({"expression": "x^2 - 5x + 6"}));
    assert_eq!(r["result"], "(x - 2)*(x - 3)");
    let r = ok("factor_expression", json!({"expression": "x^3 - 6x^2 + 11x - 6"}));
    assert_eq!(r["result"], "(x - 1)*(x - 2)*(x - 3)");

    let r = ok("differentiate", json!({"expression": "x^3 + sin(x)", "variable": "x"}));
    assert_eq!(r["derivative"], "3*x**2 + cos(x)");
    assert_eq!(r["verified"], true);
    let r = ok("differentiate", json!({"expression": "x^4", "variable": "x", "order": 2}));
    assert_eq!(r["derivative"], "12*x**2");

    let r = ok("integrate", json!({"expression": "3*x^2 + 2*x + 1", "variable": "x"}));
    assert!(r["antiderivative"].as_str().unwrap().contains("x"));
    assert_eq!(r["verified"], true);
    let r = ok("integrate", json!({"expression": "x^2", "variable": "x", "lower": 0, "upper": 3}));
    assert_eq!(r["result"], "9");
    let r = ok("integrate", json!({"expression": "sin(x)", "variable": "x"}));
    assert_eq!(r["antiderivative"], "-cos(x)");
    assert_eq!(err("integrate", json!({"expression": "exp(x^2)", "variable": "x"})), "no_closed_form");

    let r = ok("limit", json!({"expression": "sin(x)/x", "variable": "x", "point": "0"}));
    assert_eq!(r["limit"], "1");
    let r = ok("limit", json!({"expression": "(x^2 - 1)/(x - 1)", "variable": "x", "point": "1"}));
    assert_eq!(r["limit"], "2");
    let r = ok("series", json!({"expression": "exp(x)", "variable": "x", "point": "0", "order": 4}));
    assert_eq!(r["series"], "x**3/6 + x**2/2 + x + 1 + O(x**4)");
    assert_eq!(r["polynomial"], "x**3/6 + x**2/2 + x + 1");

    let r = ok("check_equation", json!({"equation": "sin(x)^2 + cos(x)^2 = 1"}));
    assert_eq!(r["is_true"], true);
    assert_eq!(r["verdict"], "true");
    let r = ok("check_equation", json!({"equation": "x + 1 = x + 2"}));
    assert_eq!(r["is_true"], false);
    let r = ok("suggest_next_step", json!({"equation": "x^2 - 5x + 6 = 0"}));
    assert!(r["next_step"].as_str().unwrap().contains("discriminant"));
    assert_eq!(r["suggestions"].as_array().unwrap().len(), 3);
}

#[test]
fn representation_and_language_tools() {
    let r = ok("latex_to_equation", json!({"latex": "\\frac{1}{2} + \\sqrt{x}"}));
    assert_eq!(r["latex"], "\\frac{1}{2} + \\sqrt{x}");
    assert_eq!(r["ast"]["type"], "add");
    assert_eq!(r["ast"]["args"][0]["type"], "frac");
    assert!(r["mathml"].as_str().unwrap().contains("<mfrac>"));
    assert!(r["openmath_xml"].as_str().unwrap().contains("OMOBJ"));
    assert_eq!(r["openmath_json"]["kind"], "OMA");
    let r = ok("latex_to_equation", json!({"latex": "x^2 + 1 = 0"}));
    assert_eq!(r["ast"]["type"], "rel");
    assert_eq!(r["latex"], "x^2 + 1 = 0");
    let r = ok("equation_to_latex", json!({"latex": "x^2 + 1 = 0"}));
    assert_eq!(r["latex"], "x^2 + 1 = 0");
    let r = ok("equation_to_latex", json!({"ast": {"type": "frac", "num": {"type": "num", "value": "1"}, "den": {"type": "num", "value": "2"}}}));
    assert_eq!(r["latex"], "\\frac{1}{2}");
    let r = ok("convert_equation_format", json!({"latex": "x^2+1"}));
    assert_eq!(r["latex"], "x^2 + 1");
    assert!(r["mathml"].as_str().unwrap().contains("<msup>"));
    assert_eq!(ok("validate_equation", json!({"equation": "\\frac{1}{2}"}))["valid"], true);
    let bad = invoke_tool(&native(), "validate_equation", Some(&json!({"equation": "\\frac{1}"})));
    assert_eq!(bad["valid"], false);
    assert!(!bad["problems"].as_array().unwrap().is_empty());
    assert_eq!(ok("normalize_equation", json!({"equation": "x² + 1 − 2"}))["latex"], "x^2 + 1 - 2");

    let r = ok("natural_language_to_equation", json!({"text": "the sum of x and 3"}));
    assert_eq!(r["latex"], "x + 3");
    assert_eq!(r["pattern"], "sum");
    let r = ok("natural_language_to_equation", json!({"text": "x squared plus 1 equals 0"}));
    assert_eq!(r["latex"], "x^2 + 1 = 0");
    let r = ok("natural_language_to_equation", json!({"text": "the derivative of x cubed"}));
    assert!(r["latex"].as_str().unwrap().contains("\\frac{d}{dx}"));
    let r = ok("equation_to_natural_language", json!({"latex": "x^2 + 1 = 0"}));
    assert_eq!(r["natural_language"], "The equation x squared plus 1 equals 0.");
    assert_eq!(r["description"], r["natural_language"]);
}

#[test]
fn units_matrix_graph_render_and_recognition() {
    let r = ok("convert_units", json!({"query": "1 km to m"}));
    assert_eq!(r["result"], 1000.0);
    assert_eq!(r["formatted"], "1000 m");
    assert_eq!(r["dimension_label"], "length");
    assert_eq!(r["dimensions"]["L"], 1);
    let r = ok("convert_units", json!({"value": 100.0, "from_unit": "C", "to_unit": "F"}));
    assert_eq!(r["result"], 212.0);
    let r = ok("convert_units", json!({"query": "10 m/s to km/h"}));
    assert_eql((r["result"].as_f64().unwrap() - 36.0).abs(), 0.0);
    assert_eq!(err("convert_units", json!({"query": "1 km to kg"})), "invalid_arguments");

    let r = ok("matrix_operations", json!({"operation": "determinant", "matrix": [[1, 2], [3, 4]]}));
    assert_eq!(r["result"], "-2");
    assert_eq!(r["determinant"], "-2");
    let r = ok("matrix_operations", json!({"operation": "inverse", "matrix": [[1, 2], [3, 4]]}));
    assert_eq!(r["result"], json!([["-2", "1"], ["3/2", "-1/2"]]));
    let r = ok("matrix_operations", json!({"operation": "multiply", "matrix": [[1, 2], [3, 4]], "b": [[5, 6], [7, 8]]}));
    assert_eq!(r["result"], json!([["19", "22"], ["43", "50"]]));
    let r = ok("matrix_operations", json!({"operation": "rref", "matrix": [[1, 2, 3], [4, 5, 6]]}));
    assert_eq!(r["result"], json!([["1", "0", "-1"], ["0", "1", "2"]]));
    let r = ok("matrix_operations", json!({"operation": "rank", "matrix": [[1, 2], [2, 4]]}));
    assert_eq!(r["result"], "1");
    let r = ok("matrix_operations", json!({"operation": "trace", "matrix": [[1, 2], [3, 4]]}));
    assert_eq!(r["result"], "5");
    let r = ok("matrix_operations", json!({"operation": "charpoly", "matrix": [[1, 2], [3, 4]]}));
    assert_eq!(r["result"], "lambda**2 - 5*lambda - 2");
    let r = ok("matrix_operations", json!({"operation": "eigenvalues", "matrix": [[2, 0], [0, 3]]}));
    assert_eq!(r["result_latex"], "2, 3");
    let r = ok("matrix_operations", json!({"operation": "solve", "matrix": [[2, 1], [1, 3]], "b": [5, 10]}));
    assert_eq!(r["result"], json!([["1"], ["3"]]));
    let r = ok("matrix_operations", json!({"operation": "nullspace", "matrix": [[1, 2], [2, 4]]}));
    assert_eq!(r["result"], json!([["-2", "1"]]));
    let r = ok("matrix_operations", json!({"operation": "power", "matrix": [[1, 1], [1, 0]], "exponent": 3}));
    assert_eq!(r["result"], json!([["3", "2"], ["2", "1"]]));

    let r = ok("graph_equation", json!({"equation": "x^2"}));
    assert!(r["svg"].as_str().unwrap().contains("<svg"));
    assert_eq!(r["analysis"]["roots"], json!([0.0]));
    assert_eq!(r["analysis"]["extrema"][0]["kind"], "minimum");
    assert_eq!(r["analysis"]["y_intercept"], 0.0);
    assert!(r["analysis"]["integral"].as_f64().unwrap() > 600.0);
    let r = ok("render_equation", json!({"latex": "x^2 + 1"}));
    let svg = r["svg"].as_str().unwrap();
    assert!(svg.contains("<svg") && svg.contains("</svg>"));
    assert!(r["width_pt"].as_f64().unwrap() > 10.0);
    assert!(r["height_pt"].as_f64().unwrap() > 10.0);

    let r = ok("search_symbols", json!({"query": "alpha", "limit": 3}));
    assert_eq!(r["symbols"].as_array().unwrap().len(), 3);
    assert!(r["count"].as_u64().unwrap() >= 3);
    let r = ok("list_handwriting_providers", json!({}));
    assert_eq!(r["providers"]["providers"].as_array().unwrap().len(), 2);
    assert_eq!(r["providers"]["default_chain"], json!(["offline"]));
    let r = ok("handwriting_to_equation", json!({"latex": "x+1"}));
    assert_eq!(r["latex"], "x + 1");
    assert_eq!(r["confidence"], 0.98);
    assert_eq!(r["provider"], "offline");
}

fn assert_eql(a: f64, b: f64) {
    assert!((a - b).abs() < 1e-9, "{a} != {b}");
}

#[test]
fn mcp_envelope_for_failures_and_success() {
    let ok_env = mcp_call_tool(&native(), "molar_mass", Some(&json!({"formula": "H2O"})));
    assert_eq!(ok_env["isError"], false);
    assert_eq!(ok_env["structuredContent"]["formatted"], "18.015 g/mol");
    assert_eq!(ok_env["content"][0]["type"], "text");
    let err_env = mcp_call_tool(&native(), "molar_mass", Some(&json!({"formula": "Qq2"})));
    assert_eq!(err_env["isError"], true);
    assert_eq!(err_env["structuredContent"]["error"]["code"], "unknown_element");
    let unknown = invoke_tool(&native(), "nope", None);
    assert_eq!(unknown["ok"], false);
    assert_eq!(unknown["error"]["code"], "unknown_tool");
    assert_eq!(unknown["tool"], "nope");
}

#[test]
fn composite_engine_delegates_and_falls_back() {
    let custom = Arc::new(FnEngine(|name: &str, _args: &Value| {
        if name == "calculate" {
            Ok(json!({"ok": true, "result": "42", "from": "custom"}))
        } else {
            Err(formularly_mcp::ToolError::unavailable("not owned"))
        }
    }));
    let composite = CompositeEngine::new(vec![custom, Arc::new(NativeEngine::new())]);
    let r = invoke_tool(&composite, "calculate", Some(&json!({"expression": "1+1"})));
    assert_eq!(r["result"], "42");
    assert_eq!(r["from"], "custom");
    let r = invoke_tool(&composite, "molar_mass", Some(&json!({"formula": "H2O"})));
    assert_eq!(r["formatted"], "18.015 g/mol");
    // Through the protocol server as well.
    let server = formularly_mcp::McpServer::new(Arc::new(composite));
    let resp = server.handle_message(&json!({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "calculate", "arguments": {"expression": "1+1"}}})).unwrap();
    assert_eq!(resp["result"]["structuredContent"]["result"], "42");
}

struct StubEngine;

impl formularly_core::MathEngine for StubEngine {
    fn parse_latex(&self, latex: &str) -> formularly_core::Result<Value> {
        if latex.contains('\\') && latex.ends_with('{') {
            return Err(formularly_core::CoreError::new("unbalanced braces"));
        }
        Ok(json!({"type": "sym", "name": latex}))
    }
    fn to_latex(&self, ast: &Value) -> formularly_core::Result<String> {
        Ok(ast["name"].as_str().unwrap_or("x").to_string())
    }
    fn normalize_ast(&self, ast: &Value) -> formularly_core::Result<Value> {
        Ok(ast.clone())
    }
    fn render_svg(&self, ast: &Value, _opts: &Value) -> formularly_core::Result<Value> {
        Ok(json!({"svg": format!("<svg>{}</svg>", ast["name"].as_str().unwrap_or("x"))}))
    }
    fn layout(&self, _ast: &Value, _opts: &Value) -> formularly_core::Result<Value> {
        Ok(json!({}))
    }
    fn omml_to_ast(&self, _omml: &str) -> formularly_core::Result<Value> {
        Ok(json!({}))
    }
    fn ast_to_omml(&self, _ast: &Value, _display: bool) -> formularly_core::Result<Value> {
        Ok(json!({"xml": "<m:oMath/>"}))
    }
    fn evaluate(&self, expr: &str) -> formularly_core::Result<Value> {
        Ok(json!({"ok": true, "result": format!("js:{expr}"), "exact": format!("js:{expr}")}))
    }
    fn chemistry(&self, _action: &str, _args: &Value) -> formularly_core::Result<Value> {
        Ok(json!({}))
    }
    fn linear_text(&self, _ast: &Value) -> formularly_core::Result<String> {
        Ok("x".into())
    }
    fn engine_version(&self) -> formularly_core::Result<String> {
        Ok("0.4.1.0".into())
    }
}

#[test]
fn math_engine_bridge_owns_selected_tools_and_falls_back() {
    let composite = formularly_mcp::composite_with_math_engine(Arc::new(StubEngine));
    // Owned by the engine.
    let r = invoke_tool(&composite, "calculate", Some(&json!({"expression": "1+1"})));
    assert_eq!(r["result"], "js:1+1");
    let r = invoke_tool(&composite, "render_equation", Some(&json!({"latex": "x^2"})));
    assert_eq!(r["svg"], "<svg>x^2</svg>");
    let r = invoke_tool(&composite, "latex_to_equation", Some(&json!({"latex": "x^2"})));
    assert_eq!(r["latex"], "x^2");
    let bad = invoke_tool(&composite, "validate_equation", Some(&json!({"equation": "\\frac{"})));
    assert_eq!(bad["valid"], false);
    // Not owned by the engine: native handler answers.
    let r = invoke_tool(&composite, "molar_mass", Some(&json!({"formula": "H2O"})));
    assert_eq!(r["formatted"], "18.015 g/mol");
    assert_eq!(formularly_mcp::bridge::ENGINE_TOOLS.len(), 7);
}
