//! Native Rust implementations of the 43 tools.
//!
//! Every registered tool has a handler here, so the server works with no
//! external process. A JavaScript engine can still be attached in front of
//! this engine through [`crate::engine::CompositeEngine`] to own selected
//! tools.

pub mod calc;
pub mod cas;
pub mod chemistry_core;
pub mod chemistry_phys;
pub mod chemistry_reactions;
pub mod data;
pub mod formula;
pub mod graph;
pub mod latex;
pub mod math_tools;
pub mod matrix;
pub mod misc;
pub mod rat;
pub mod render;
pub mod units;

use crate::engine::{ToolEngine, ToolError};
use serde_json::Value;

/// Self-contained Rust engine implementing every registered tool.
#[derive(Debug, Default, Clone)]
pub struct NativeEngine;

impl NativeEngine {
    pub fn new() -> Self {
        NativeEngine
    }
}

impl ToolEngine for NativeEngine {
    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError> {
        match name {
            // Core mathematics
            "solve_equation" => math_tools::solve_equation(arguments),
            "simplify_expression" => math_tools::simplify_expression(arguments),
            "expand_expression" => math_tools::expand_expression(arguments),
            "factor_expression" => math_tools::factor_expression(arguments),
            "differentiate" => math_tools::differentiate(arguments),
            "integrate" => math_tools::integrate(arguments),
            "limit" => math_tools::limit(arguments),
            "series" => math_tools::series(arguments),
            "check_equation" => math_tools::check_equation(arguments),
            "suggest_next_step" => math_tools::suggest_next_step(arguments),
            // Representation and language
            "latex_to_equation" => latex::latex_to_equation(arguments),
            "equation_to_latex" => latex::equation_to_latex(arguments),
            "convert_equation_format" => latex::latex_to_equation(arguments),
            "validate_equation" => latex::validate_equation(arguments),
            "normalize_equation" => latex::normalize_equation(arguments),
            "natural_language_to_equation" => latex::natural_language_to_equation(arguments),
            "equation_to_natural_language" => latex::equation_to_natural_language(arguments),
            // Calculator and constants
            "calculate" => calc::calculate(arguments),
            "base_convert" => calc::base_convert(arguments),
            "physical_constants" => calc::physical_constants(arguments),
            // Units and matrices
            "convert_units" => units::convert_units(arguments),
            "matrix_operations" => matrix::matrix_operations(arguments),
            // Chemistry
            "molar_mass" => chemistry_core::molar_mass_tool(arguments),
            "percent_composition" => chemistry_core::percent_composition_tool(arguments),
            "empirical_formula" => chemistry_core::empirical_formula_tool(arguments),
            "oxidation_states" => chemistry_core::oxidation_states_tool(arguments),
            "element_info" => chemistry_core::element_info_tool(arguments),
            "balance_chemical_equation" => chemistry_reactions::balance_chemical_equation(arguments),
            "stoichiometry" => chemistry_reactions::stoichiometry(arguments),
            "net_ionic_equation" => chemistry_reactions::net_ionic_equation(arguments),
            "predict_products" => chemistry_reactions::predict_products(arguments),
            "ph" => chemistry_phys::ph(arguments),
            "gas_law" => chemistry_phys::gas_law(arguments),
            "solution" => chemistry_phys::solution(arguments),
            "electrochemistry" => chemistry_phys::electrochemistry(arguments),
            "thermochemistry" => chemistry_phys::thermochemistry(arguments),
            "equilibrium" => chemistry_phys::equilibrium(arguments),
            // Graph and rendering
            "graph_equation" => graph::graph_equation(arguments),
            "render_equation" => render::render_equation(arguments),
            // Symbols and recognition surface
            "search_symbols" => misc::search_symbols(arguments),
            "list_handwriting_providers" => misc::list_handwriting_providers(arguments),
            "handwriting_to_equation" => misc::handwriting_to_equation(arguments),
            "ocr_equation" => misc::ocr_equation(arguments),
            other => Err(ToolError::unavailable(format!("No handler for tool {other}"))),
        }
    }
}
