//! MCP (Model Context Protocol) server for Formularly.
//!
//! Speaks JSON-RPC 2.0 over standard input/output (newline or Content-Length
//! framed) and over HTTP (`POST /mcp`, `GET /health`, `GET /tools`). Tools
//! call the embedded maths and chemistry engine; each result is returned both
//! as JSON text content and as structured content.

use crate::args::{wants_help, ArgReader, CliError, CliResult};
use crate::engine::Engine;
use crate::http::{read_request, HttpRequest, HttpResponse};
use formularly_core::PRODUCT_VERSION;
use serde_json::{json, Map, Value};
use std::io::{BufRead, BufReader, Read, Write};

pub const SERVER_NAME: &str = "formularly-mcp";
pub const DEFAULT_PROTOCOL: &str = "2025-06-18";
pub const SUPPORTED_PROTOCOLS: [&str; 4] =
    ["2025-06-18", "2025-03-26", "2024-11-05", "2024-10-07"];

pub const MCP_HELP: &str = "\
Run the Formularly MCP server.

Usage:
  formularly mcp [--stdio] [--http] [--host 127.0.0.1] [--port 8765]
  formularly mcp --list-tools
  formularly mcp --call TOOL '{\"argument\": \"value\"}'

Options:
  --stdio            JSON-RPC 2.0 on standard input/output (default)
  --http             JSON-RPC 2.0 over HTTP at POST /mcp
  --host HOST        address to bind for --http (default: 127.0.0.1)
  --port N           port for --http (default: 8765)
  --list-tools       print the tool definitions and exit
  --call TOOL JSON   call one tool with JSON arguments and print the result
  --quiet            suppress request logging
";

/// The tools exposed through MCP: the authoritative catalogue from the
/// `formularly-mcp` crate, shared by every transport and the self-test.
pub fn tool_definitions() -> Vec<Value> {
    formularly_mcp::tools_list().to_vec()
}

fn arg<'a>(args: &'a Value, names: &[&str]) -> Option<&'a str> {
    for name in names {
        if let Some(value) = args.get(*name) {
            if let Some(text) = value.as_str() {
                if !text.is_empty() {
                    return Some(text);
                }
            }
        }
    }
    None
}

fn arg_value<'a>(args: &'a Value, names: &[&str]) -> Option<&'a Value> {
    for name in names {
        if let Some(value) = args.get(*name) {
            if !value.is_null() {
                return Some(value);
            }
        }
    }
    None
}

fn err_result(message: impl Into<String>) -> Value {
    json!({ "ok": false, "error": message.into() })
}

fn engine_error(error: CliError) -> Value {
    json!({ "ok": false, "error": { "code": "engine_error", "message": error.message } })
}

fn matrix_literal(value: &Value) -> Option<String> {
    let rows = value.as_array()?;
    let mut parts = Vec::new();
    for row in rows {
        if let Some(cells) = row.as_array() {
            let cells: Vec<String> = cells
                .iter()
                .map(|cell| match cell {
                    Value::Number(number) => number.to_string(),
                    Value::String(text) => text.clone(),
                    other => other.to_string(),
                })
                .collect();
            parts.push(format!("[{}]", cells.join(",")));
        } else {
            parts.push(value_to_expr(row)?);
        }
    }
    Some(format!("[{}]", parts.join(",")))
}

fn value_to_expr(value: &Value) -> Option<String> {
    match value {
        Value::Number(number) => Some(number.to_string()),
        Value::String(text) => Some(text.clone()),
        Value::Array(_) => matrix_literal(value),
        Value::Object(object) => {
            if let Some(expression) = object.get("expression").and_then(Value::as_str) {
                return Some(expression.to_string());
            }
            if let Some(latex) = object.get("latex").and_then(Value::as_str) {
                return Some(latex.to_string());
            }
            None
        }
        _ => None,
    }
}

fn parse_base_digits(text: &str, base: u32) -> Result<i128, String> {
    if !(2..=36).contains(&base) {
        return Err(format!("base must be between 2 and 36, got {base}"));
    }
    let trimmed = text.trim();
    let (negative, digits) = match trimmed.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, trimmed.strip_prefix('+').unwrap_or(trimmed)),
    };
    let digits = digits
        .strip_prefix("0x")
        .or_else(|| digits.strip_prefix("0X"))
        .or_else(|| digits.strip_prefix("0b"))
        .or_else(|| digits.strip_prefix("0o"))
        .unwrap_or(digits);
    let mut value: i128 = 0;
    for ch in digits.chars() {
        let digit = ch.to_digit(base).ok_or_else(|| format!("invalid digit {ch:?} for base {base}"))?;
        value = value
            .checked_mul(base as i128)
            .and_then(|v| v.checked_add(digit as i128))
            .ok_or_else(|| "number is too large".to_string())?;
    }
    Ok(if negative { -value } else { value })
}

fn format_base(mut value: i128, base: u32) -> String {
    if !(2..=36).contains(&base) {
        return String::new();
    }
    if value == 0 {
        return "0".to_string();
    }
    let negative = value < 0;
    if negative {
        value = -value;
    }
    let digits = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";
    let mut out = Vec::new();
    while value > 0 {
        out.push(digits[(value % base as i128) as usize] as char);
        value /= base as i128;
    }
    if negative {
        out.push('-');
    }
    out.into_iter().rev().collect()
}

fn expression_arg(args: &Value) -> Option<String> {
    arg(args, &["expression", "latex", "equation", "input"]).map(str::to_string)
}

fn eval_expression(engine: &Engine, expression: &str) -> Value {
    match engine.evaluate(expression) {
        Ok(value) => value,
        Err(error) => engine_error(error),
    }
}

/// Split the calculator engine's exact solution summary (`x = 2, x = 3`)
/// into the solution strings other tool transports also return.
fn exact_solution_list(exact: &str, variable: &str) -> Option<Vec<String>> {
    let prefix = format!("{variable} = ");
    let mut solutions = Vec::new();
    for part in exact.split(", ") {
        let trimmed = part.trim();
        if trimmed.is_empty() {
            continue;
        }
        let value = trimmed
            .strip_prefix(&prefix)
            .or_else(|| trimmed.split_once(" = ").map(|(_, right)| right.trim()))?;
        solutions.push(value.to_string());
    }
    if solutions.is_empty() {
        None
    } else {
        Some(solutions)
    }
}

/// Run one tool and return its structured result.
pub fn call_tool(engine: &Engine, name: &str, args: &Value) -> Value {
    let args = if args.is_object() { args.clone() } else { json!({}) };
    let lowered = name.trim().to_ascii_lowercase().replace('-', "_");
    let normalized = formularly_mcp::normalize_tool_name(&lowered);
    match normalized.as_str() {
        "solve_equation" => {
            if let Some(list) = args.get("equations").and_then(Value::as_array) {
                let mut results = Vec::new();
                for item in list {
                    if let Some(text) = item.as_str() {
                        results.push(eval_expression(engine, &format!("solve({text})")));
                    }
                }
                return json!({ "ok": true, "results": results });
            }
            let Some(equation) = arg(&args, &["equation", "latex", "expression"]) else {
                return err_result("solve_equation requires an equation");
            };
            let input = if equation.trim_start().starts_with("solve(") {
                equation.to_string()
            } else if equation.contains(';') || equation.contains('\n') {
                // A system written with semicolons or line breaks becomes the
                // comma-separated form the calculator engine solves as a system.
                let parts: Vec<&str> = equation
                    .split(|ch| ch == ';' || ch == '\n')
                    .map(str::trim)
                    .filter(|part| !part.is_empty())
                    .collect();
                if parts.len() > 1 {
                    format!("solve({})", parts.join(", "))
                } else {
                    format!("solve({equation})")
                }
            } else {
                format!("solve({equation})")
            };
            let mut result = eval_expression(engine, &input);
            if result.get("solutions").is_none() {
                if let Some(exact) = result.get("exact").and_then(Value::as_str) {
                    let variable = result
                        .pointer("/value/solutions/0/variable")
                        .and_then(Value::as_str)
                        .unwrap_or("x");
                    if let Some(solutions) = exact_solution_list(exact, variable) {
                        if let Some(object) = result.as_object_mut() {
                            object.insert("solutions".into(), json!(solutions));
                        }
                    }
                }
            }
            result
        }
        "simplify_expression" | "simplify" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            eval_expression(engine, &format!("simplify({expr})"))
        }
        "expand_expression" | "expand" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            eval_expression(engine, &format!("expand({expr})"))
        }
        "factor_expression" | "factor" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            eval_expression(engine, &format!("factor({expr})"))
        }
        "differentiate" | "diff" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            let variable = arg(&args, &["variable", "var"]).unwrap_or("x");
            let order = args.get("order").and_then(Value::as_u64).unwrap_or(1).max(1);
            let mut text = expr.clone();
            for _ in 0..order {
                text = format!("diff(({text}), {variable})");
            }
            eval_expression(engine, &text)
        }
        "integrate" | "integral" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            if expr.trim_start().starts_with("\\int") {
                return eval_expression(engine, &expr);
            }
            let variable = arg(&args, &["variable", "var"]).unwrap_or("x");
            let lower = args.get("lower").map(|value| value_to_expr(value).unwrap_or_else(|| value.to_string()));
            let upper = args.get("upper").map(|value| value_to_expr(value).unwrap_or_else(|| value.to_string()));
            let text = match (lower, upper) {
                (Some(lower), Some(upper)) => format!("integrate(({expr}), {variable}, {lower}, {upper})"),
                _ => format!("integrate(({expr}), {variable})"),
            };
            eval_expression(engine, &text)
        }
        "latex_to_equation" => {
            let Some(latex) = arg(&args, &["latex", "equation", "input"]) else {
                return err_result("latex is required");
            };
            match (engine.parse_latex(latex), engine.parse_latex(latex).and_then(|ast| engine.to_latex(&ast))) {
                (Ok(ast), Ok(canonical)) => {
                    json!({ "ok": true, "latex": canonical, "ast": ast, "input": latex })
                }
                (Err(error), _) | (_, Err(error)) => engine_error(error),
            }
        }
        "equation_to_latex" => {
            if let Some(ast) = args.get("ast").filter(|value| value.is_object()) {
                return match engine.to_latex(ast) {
                    Ok(latex) => json!({ "ok": true, "latex": latex }),
                    Err(error) => engine_error(error),
                };
            }
            let Some(source) = arg(&args, &["latex", "equation", "expression", "input"]) else {
                return err_result("provide latex, equation or ast");
            };
            match engine.parse_latex(source).and_then(|ast| engine.to_latex(&ast)) {
                Ok(latex) => json!({ "ok": true, "latex": latex }),
                Err(error) => engine_error(error),
            }
        }
        "check_equation" => {
            let Some(equation) = arg(&args, &["equation", "latex", "expression"]) else {
                return err_result("equation is required");
            };
            let Some((left, right)) = equation.split_once('=') else {
                let res = eval_expression(engine, &format!("simplify({equation})"));
                return json!({ "ok": true, "is_true": res.get("exact").and_then(Value::as_str) == Some("0"), "result": res });
            };
            match engine.evaluate(&format!("simplify(({left}) - ({right}))")) {
                Ok(value) => {
                    let exact = value.get("exact").and_then(Value::as_str).unwrap_or("");
                    let is_true = exact.trim() == "0";
                    json!({ "ok": true, "is_true": is_true, "difference": exact, "result": value })
                }
                Err(error) => engine_error(error),
            }
        }
        "render_equation" => {
            let ast = if let Some(ast) = args.get("ast").filter(|value| value.is_object()) {
                ast.clone()
            } else {
                let Some(latex) = arg(&args, &["latex", "equation", "input"]) else {
                    return err_result("provide latex or ast");
                };
                match engine.parse_latex(latex) {
                    Ok(ast) => ast,
                    Err(error) => return engine_error(error),
                }
            };
            let color = arg(&args, &["color"]).unwrap_or("#111827");
            let px = args.get("font_size").and_then(Value::as_f64).unwrap_or(24.0);
            match engine.render_svg(&ast, px, color) {
                Ok(rendered) => json!({
                    "ok": true,
                    "svg": rendered.svg,
                    "width": rendered.metrics.width_pt,
                    "height": rendered.metrics.height_pt,
                    "depth": rendered.depth_em * px,
                }),
                Err(error) => engine_error(error),
            }
        }
        "validate_equation" => {
            let Some(latex) = arg(&args, &["latex", "equation", "input"]) else {
                return err_result("latex is required");
            };
            match engine.parse_latex(latex).and_then(|ast| engine.to_latex(&ast).map(|text| (ast, text))) {
                Ok((ast, canonical)) => json!({
                    "ok": true, "valid": true, "latex": canonical,
                    "nodes": ast.get("children").and_then(Value::as_array).map(Vec::len).unwrap_or(0),
                }),
                Err(error) => json!({ "ok": false, "valid": false, "error": error.message }),
            }
        }
        "normalize_equation" => {
            let Some(latex) = arg(&args, &["latex", "equation", "input"]) else {
                return err_result("latex is required");
            };
            match engine.parse_latex(latex).and_then(|ast| engine.to_latex(&ast)) {
                Ok(text) => json!({ "ok": true, "latex": text }),
                Err(error) => engine_error(error),
            }
        }
        "convert_equation_format" => {
            let Some(latex) = arg(&args, &["latex", "equation", "input"]) else {
                return err_result("latex is required");
            };
            let output_format = arg(&args, &["output_format", "format"]).unwrap_or("all");
            match engine.parse_latex(latex).and_then(|ast| engine.to_latex(&ast).map(|text| (ast, text))) {
                Ok((ast, canonical)) => match output_format {
                    "all" | "ast" | "latex" => json!({ "ok": true, "latex": canonical, "ast": ast }),
                    other => err_result(format!(
                        "output_format {other:?} is not available in the embedded engine (use all, ast or latex)"
                    )),
                },
                Err(error) => engine_error(error),
            }
        }
        "calculate" | "evaluate" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            eval_expression(engine, &expr)
        }
        "limit" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            let variable = arg(&args, &["variable", "var"]).unwrap_or("x");
            let point = arg(&args, &["point", "at"]).unwrap_or("0");
            let direction = arg(&args, &["direction", "dir"]);
            let text = match direction {
                Some(dir) => format!("limit(({expr}), {variable}, {point}, {dir})"),
                None => format!("limit(({expr}), {variable}, {point})"),
            };
            eval_expression(engine, &text)
        }
        "series" => {
            let Some(expr) = expression_arg(&args) else { return err_result("expression is required") };
            let variable = arg(&args, &["variable", "var"]).unwrap_or("x");
            let point = arg(&args, &["point", "at"]).unwrap_or("0");
            let order = args.get("order").and_then(Value::as_u64).unwrap_or(5);
            eval_expression(engine, &format!("series(({expr}), {variable}, {point}, {order})"))
        }
        "matrix_operations" => {
            let Some(operation) = arg(&args, &["operation", "op"]) else {
                return err_result("operation is required");
            };
            let Some(matrix_value) = arg_value(&args, &["matrix", "a"]) else {
                return err_result("matrix is required");
            };
            let Some(matrix) = matrix_literal(matrix_value) else {
                return err_result("matrix must be a list of rows");
            };
            let op = operation.to_ascii_lowercase();
            let text = match op.as_str() {
                "determinant" | "det" => format!("det({matrix})"),
                "inverse" | "inv" => format!("inv({matrix})"),
                "transpose" => format!("transpose({matrix})"),
                "rank" => format!("rank({matrix})"),
                "trace" => format!("trace({matrix})"),
                "rref" => format!("rref({matrix})"),
                "eigenvalues" | "eig" => format!("eigenvalues({matrix})"),
                "multiply" | "product" => {
                    let Some(other) = arg_value(&args, &["b", "other"]).and_then(matrix_literal) else {
                        return err_result("multiply requires a second matrix in b");
                    };
                    format!("({matrix}) * ({other})")
                }
                "solve" => {
                    let Some(b) = arg_value(&args, &["b", "rhs"]).and_then(matrix_literal) else {
                        return err_result("solve requires a right-hand side in b");
                    };
                    format!("linsolve({matrix}, {b})")
                }
                other => return err_result(format!("unsupported matrix operation: {other}")),
            };
            eval_expression(engine, &text)
        }
        "base_convert" => {
            let Some(value) = arg_value(&args, &["value", "number"]) else {
                return err_result("value is required");
            };
            let from_base = args.get("from_base").and_then(Value::as_u64).unwrap_or(10) as u32;
            let to_base = args.get("to_base").and_then(Value::as_u64).unwrap_or(16) as u32;
            let text = value_to_expr(value).unwrap_or_else(|| value.to_string());
            match parse_base_digits(&text, from_base) {
                Ok(number) => json!({
                    "ok": true,
                    "value": number.to_string(),
                    "from_base": from_base,
                    "to_base": to_base,
                    "result": format_base(number, to_base),
                }),
                Err(message) => err_result(message),
            }
        }
        "empirical_formula" => {
            let input = arg_value(&args, &["input", "percent", "masses"])
                .cloned()
                .unwrap_or_else(|| args.clone());
            match engine.chemistry("empiricalFormula", &json!([input])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "predict_products" => {
            let Some(input) = arg(&args, &["equation", "input", "reactants"]) else {
                return err_result("equation is required");
            };
            match engine.chemistry("predictProducts", &json!([input])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "stoichiometry" => {
            let Some(input) = arg(&args, &["equation", "input"]) else {
                return err_result("equation is required");
            };
            let given = args.get("given").cloned().unwrap_or_else(|| json!({}));
            match engine.chemistry("stoichiometry", &json!([input, given])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "ph" => {
            let kind = arg(&args, &["kind", "type"]).unwrap_or("strong_acid").to_ascii_lowercase();
            let input = arg(&args, &["input", "formula", "acid", "base"]).unwrap_or("");
            let number = |names: &[&str]| args.get(*names.first().unwrap()).and_then(Value::as_f64);
            let action = match kind.as_str() {
                "strong_acid" | "strong-acid" | "strongacid" => "strongAcidPH",
                "strong_base" | "strong-base" | "strongbase" => "strongBasePH",
                "weak_acid" | "weak-acid" | "weakacid" => "weakAcidPH",
                "weak_base" | "weak-base" | "weakbase" => "weakBasePH",
                "buffer" => "bufferPH",
                "titration" | "titration_strong" => "titrationStrong",
                other => return err_result(format!("unsupported pH calculation: {other}")),
            };
            let result = match kind.as_str() {
                "strong_acid" | "strong-acid" | "strongacid" | "strong_base" | "strong-base" | "strongbase" => {
                    let concentration = number(&["concentration", "c"]).unwrap_or(0.1);
                    engine.chemistry(action, &json!([input, concentration]))
                }
                "weak_acid" | "weak-acid" | "weakacid" => {
                    let ka = number(&["ka"]).unwrap_or(1.8e-5);
                    engine.chemistry(action, &json!([input, ka]))
                }
                "weak_base" | "weak-base" | "weakbase" => {
                    let kb = number(&["kb"]).unwrap_or(1.8e-5);
                    engine.chemistry(action, &json!([input, kb]))
                }
                "buffer" => {
                    let pka = number(&["pka"]).unwrap_or(7.0);
                    engine.chemistry(action, &json!([input, number(&["base"]).unwrap_or(0.1), pka]))
                }
                _ => {
                    let acid_conc = number(&["acid_concentration"]).unwrap_or(0.1);
                    let base_conc = number(&["base_concentration"]).unwrap_or(0.1);
                    let base_volume = number(&["base_volume", "base_volume_ml"]).unwrap_or(0.0);
                    engine.chemistry(action, &json!([input, acid_conc, base_conc, base_volume]))
                }
            };
            match result {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "oxidation_states" => {
            let Some(input) = arg(&args, &["formula", "input", "compound"]) else {
                return err_result("formula is required");
            };
            match engine.chemistry("oxidationStates", &json!([input])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "net_ionic_equation" => {
            let Some(input) = arg(&args, &["equation", "input"]) else {
                return err_result("equation is required");
            };
            match engine.chemistry("netIonic", &json!([input])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "electrochemistry" => {
            let Some(input) = arg(&args, &["equation", "input", "cell"]) else {
                return err_result("equation is required");
            };
            let anode = args.get("anode").cloned().unwrap_or(Value::Null);
            match engine.chemistry("eCell", &json!([input, anode])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "thermochemistry" => {
            let Some(input) = arg(&args, &["equation", "input"]) else {
                return err_result("equation is required");
            };
            let formation = args.get("formation").cloned().unwrap_or_else(|| json!({}));
            match engine.chemistry("hess", &json!([input, formation])) {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        "equilibrium" => {
            let kind = arg(&args, &["kind", "type"]).unwrap_or("from_gibbs").to_ascii_lowercase();
            let input = arg(&args, &["input", "equation"]).unwrap_or("");
            let result = match kind.as_str() {
                "from_gibbs" | "equilibrium_from_gibbs" => {
                    let temperature = args.get("temperature").and_then(Value::as_f64).unwrap_or(298.15);
                    engine.chemistry("equilibriumFromGibbs", &json!([input, temperature]))
                }
                "from_k" | "gibbs_from_k" => {
                    let temperature = args.get("temperature").and_then(Value::as_f64).unwrap_or(298.15);
                    let k = args.get("k").and_then(Value::as_f64).unwrap_or(1.0);
                    engine.chemistry("gibbsFromK", &json!([input, k, temperature]))
                }
                other => return err_result(format!("unsupported equilibrium calculation: {other}")),
            };
            match result {
                Ok(value) => value,
                Err(error) => engine_error(error),
            }
        }
        other => {
            // Tools outside the embedded engine's own set run in the native
            // MCP tool runtime, so every tool in the catalogue is callable.
            let native = formularly_mcp::native_engine();
            formularly_mcp::tools::invoke_tool(native.as_ref(), other, Some(&args))
        }
    }
}

/// Wrap a tool result in the MCP `tools/call` envelope.
pub fn mcp_tool_result(engine: &Engine, name: &str, args: &Value) -> Value {
    let result = call_tool(engine, name, args);
    let is_error = result.get("ok").and_then(Value::as_bool) != Some(true);
    let text = serde_json::to_string(&result).unwrap_or_else(|_| "{}".to_string());
    json!({
        "content": [{ "type": "text", "text": text }],
        "structuredContent": result,
        "isError": is_error,
    })
}

fn ok_response(id: Value, result: Value) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "result": result })
}

fn err_response(id: Value, code: i64, message: &str) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "error": { "code": code, "message": message } })
}

/// Handle one JSON-RPC message (or batch). Returns `None` for notifications.
pub fn handle_message(engine: &mut Option<Engine>, msg: &Value) -> Option<Value> {
    if let Some(batch) = msg.as_array() {
        if batch.is_empty() {
            return Some(err_response(Value::Null, -32600, "Invalid Request: empty batch"));
        }
        let mut out = Vec::new();
        for item in batch {
            if let Some(response) = handle_message(engine, item) {
                out.push(response);
            }
        }
        return if out.is_empty() { None } else { Some(Value::Array(out)) };
    }
    let Some(object) = msg.as_object() else {
        return Some(err_response(Value::Null, -32600, "Invalid Request"));
    };
    let id = object.get("id").cloned();
    let is_notification = !object.contains_key("id");
    if object.get("jsonrpc").and_then(Value::as_str) != Some("2.0")
        || object.get("method").and_then(Value::as_str).is_none()
    {
        return if is_notification {
            None
        } else {
            Some(err_response(id.unwrap_or(Value::Null), -32600, "Invalid Request"))
        };
    }
    let method = object.get("method").and_then(Value::as_str).unwrap_or("");
    let params = object.get("params").cloned().unwrap_or_else(|| json!({}));
    if !params.is_object() && !params.is_null() {
        return if is_notification {
            None
        } else {
            Some(err_response(id.unwrap_or(Value::Null), -32602, "Invalid params"))
        };
    }
    let params = if params.is_null() { json!({}) } else { params };
    let req_id = id.unwrap_or(Value::Null);
    if method.starts_with("notifications/") {
        return None;
    }
    match method {
        "initialize" => {
            let requested = params.get("protocolVersion").and_then(Value::as_str).unwrap_or("");
            let protocol = if SUPPORTED_PROTOCOLS.contains(&requested) {
                requested
            } else {
                DEFAULT_PROTOCOL
            };
            Some(ok_response(
                req_id.clone(),
                json!({
                    "protocolVersion": protocol,
                    "capabilities": {
                        "tools": { "listChanged": false },
                        "resources": { "listChanged": false },
                        "prompts": { "listChanged": false }
                    },
                    "serverInfo": { "name": SERVER_NAME, "version": PRODUCT_VERSION },
                    "instructions": "Tools for a WYSIWYG math and chemistry equation editor: solve, simplify, expand, factor, differentiate, integrate, limits, series, LaTeX and AST conversion, rendering, checking, exact calculation, matrices, base conversion, reaction prediction, stoichiometry, pH, oxidation states, net ionic equations, electrochemistry, thermochemistry and equilibrium."
                }),
            ))
        }
        "ping" => Some(ok_response(req_id, json!({}))),
        "tools/list" => Some(ok_response(req_id, json!({ "tools": tool_definitions() }))),
        "tools/call" => {
            let Some(name) = params.get("name").and_then(Value::as_str) else {
                return Some(err_response(req_id, -32602, "Invalid params: 'name' is required"));
            };
            if is_notification {
                return None;
            }
            let canonical = formularly_mcp::normalize_tool_name(name)
                .to_ascii_lowercase()
                .replace('-', "_");
            let names: Vec<String> = tool_definitions()
                .iter()
                .filter_map(|tool| tool.get("name").and_then(Value::as_str).map(str::to_string))
                .collect();
            if !names.iter().any(|candidate| candidate == &canonical) {
                return Some(err_response(req_id, -32602, &format!("Unknown tool: {name}")));
            }
            let args = params.get("arguments").cloned().unwrap_or_else(|| json!({}));
            if !args.is_object() {
                return Some(err_response(req_id, -32602, "Invalid params: 'arguments' must be an object"));
            }
            let engine_ref = match ensure_engine(engine) {
                Ok(value) => value,
                Err(error) => {
                    return Some(ok_response(
                        req_id,
                        json!({
                            "content": [{ "type": "text", "text": json!({"ok": false, "error": error.message}).to_string() }],
                            "isError": true
                        }),
                    ))
                }
            };
            Some(ok_response(req_id, mcp_tool_result(engine_ref, &canonical, &args)))
        }
        "resources/list" => Some(ok_response(req_id, json!({ "resources": [] }))),
        "prompts/list" => Some(ok_response(req_id, json!({ "prompts": [] }))),
        "resources/read" => Some(err_response(req_id, -32002, "Resource not found")),
        other => Some(err_response(req_id, -32601, &format!("Method not found: {other}"))),
    }
}

fn ensure_engine(slot: &mut Option<Engine>) -> CliResult<&Engine> {
    if slot.is_none() {
        *slot = Some(Engine::new()?);
    }
    Ok(slot.as_ref().unwrap())
}

/// Serve JSON-RPC on standard input/output until the input closes.
pub fn serve_stdio() -> CliResult<i32> {
    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    let mut input = BufReader::new(stdin.lock());
    let mut output = stdout.lock();
    let mut engine: Option<Engine> = None;
    let mut line = String::new();
    loop {
        line.clear();
        let read = input
            .read_line(&mut line)
            .map_err(|error| CliError::failure(format!("cannot read standard input: {error}")))?;
        if read == 0 {
            break;
        }
        let trimmed = line.trim().to_string();
        if trimmed.is_empty() {
            continue;
        }
        if trimmed.to_ascii_lowercase().starts_with("content-length:") {
            let length = trimmed
                .split_once(':')
                .and_then(|(_, value)| value.trim().parse::<usize>().ok())
                .ok_or_else(|| CliError::usage("mcp: invalid Content-Length header"))?;
            let mut header = String::new();
            loop {
                header.clear();
                let consumed = input
                    .read_line(&mut header)
                    .map_err(|error| CliError::failure(format!("cannot read standard input: {error}")))?;
                if consumed == 0 || header == "\r\n" || header == "\n" {
                    break;
                }
            }
            let mut body = vec![0u8; length];
            input
                .read_exact(&mut body)
                .map_err(|error| CliError::failure(format!("cannot read message body: {error}")))?;
            let response = match serde_json::from_slice::<Value>(&body) {
                Ok(msg) => handle_message(&mut engine, &msg),
                Err(error) => Some(err_response(Value::Null, -32700, &format!("Parse error: {error}"))),
            };
            if let Some(response) = response {
                let text = serde_json::to_string(&response).unwrap_or_else(|_| "{}".to_string());
                write!(output, "Content-Length: {}\r\n\r\n{}", text.len(), text)
                    .and_then(|_| output.flush())
                    .map_err(|error| CliError::failure(format!("cannot write standard output: {error}")))?;
            }
            continue;
        }
        let response = match serde_json::from_str::<Value>(&trimmed) {
            Ok(msg) => handle_message(&mut engine, &msg),
            Err(error) => Some(err_response(Value::Null, -32700, &format!("Parse error: {error}"))),
        };
        if let Some(response) = response {
            let text = serde_json::to_string(&response).unwrap_or_else(|_| "{}".to_string());
            writeln!(output, "{text}")
                .and_then(|_| output.flush())
                .map_err(|error| CliError::failure(format!("cannot write standard output: {error}")))?;
        }
    }
    Ok(0)
}

/// Handle one HTTP request for the MCP endpoint after the own-page check.
/// The MCP listener is a separate port on the same loopback address, so it
/// applies the same Host/Origin rule as the main API: only Formularly's own
/// page (or an explicit local client with `X-Formularly-Client: local`) may
/// list or call tools.
pub fn handle_http_protected(
    engine: &mut Option<Engine>,
    req: &HttpRequest,
    scheme: &str,
    port: u16,
) -> HttpResponse {
    if let Err(error) = formularly_core::own_page::check_request(
        req.method.as_str(),
        scheme,
        port,
        req.header("host"),
        |name| req.header(name).map(str::to_string),
        false,
    ) {
        return HttpResponse::json(
            error.status(),
            &json!({ "ok": false, "error": error.message(), "code": error.code() }),
        );
    }
    handle_http(engine, req)
}

/// Route one MCP HTTP request without the transport-level own-page check.
/// Network listeners call [`handle_http_protected`]; this entry point remains
/// for in-process routing tests.
pub fn handle_http(engine: &mut Option<Engine>, req: &HttpRequest) -> HttpResponse {
    let path = req.path.as_str();
    if req.method == "OPTIONS" {
        return HttpResponse::new(204, "text/plain", Vec::new())
            .with_header("Access-Control-Allow-Headers", "Content-Type, Mcp-Session-Id, Accept")
            .with_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
    }
    if req.method == "GET" {
        let payload = match path {
            "/health" | "/healthz" => json!({
                "ok": true, "server": SERVER_NAME, "version": PRODUCT_VERSION,
                "tools": tool_definitions().len(), "protocol": DEFAULT_PROTOCOL
            }),
            "/tools" | "/api/tools" => json!({ "tools": tool_definitions() }),
            "/mcp" | "/" => json!({
                "ok": true, "transport": "http-json-rpc", "post": "/mcp",
                "protocol": DEFAULT_PROTOCOL, "server": SERVER_NAME, "version": PRODUCT_VERSION
            }),
            _ => return HttpResponse::json(404, &json!({ "error": "not_found" })),
        };
        return HttpResponse::json(200, &payload);
    }
    if req.method != "POST" {
        return HttpResponse::json(405, &json!({ "error": "method_not_allowed" }));
    }
    if !matches!(path, "/mcp" | "/" | "/rpc") {
        return HttpResponse::json(404, &json!({ "error": "not_found" }));
    }
    let msg: Value = match serde_json::from_slice(&req.body) {
        Ok(value) => value,
        Err(error) => {
            return HttpResponse::json(200, &err_response(Value::Null, -32700, &format!("Parse error: {error}")))
                
        }
    };
    match handle_message(engine, &msg) {
        None => HttpResponse::new(202, "text/plain", Vec::new()),
        Some(response) => HttpResponse::json(200, &response),
    }
}

/// Serve MCP over HTTP until the process is stopped.
pub fn serve_http(host: &str, port: u16, quiet: bool) -> CliResult<i32> {
    let listener = std::net::TcpListener::bind((host, port))
        .map_err(|error| CliError::failure(format!("cannot listen on {host}:{port}: {error}")))?;
    let bound = listener.local_addr().map(|addr| addr.port()).unwrap_or(port);
    if !quiet {
        eprintln!(
            "{SERVER_NAME} {PRODUCT_VERSION} listening on http://{host}:{bound}/mcp ({} tools)",
            tool_definitions().len()
        );
    }
    for stream in listener.incoming() {
        let Ok(mut stream) = stream else { continue };
        let _ = stream.set_read_timeout(Some(std::time::Duration::from_secs(10)));
        let request = match read_request(&mut stream) {
            Ok(Some(request)) => request,
            _ => continue,
        };
        let mut engine: Option<Engine> = None;
        let response = handle_http_protected(&mut engine, &request, "http", bound);
        let _ = response.write_to(&mut stream, request.method != "HEAD");
    }
    Ok(0)
}

pub fn run(args: &[String]) -> CliResult<i32> {
    // The dedicated MCP crate carries the full 43-tool catalogue and its
    // protocol implementation; the embedded helpers below remain for the
    // HTTP integration of the local server.
    let engine = formularly_mcp::native_engine();
    let code = formularly_mcp::cli::run(args, engine);
    // `formularly::cli::run` prints help and returns 0; map its exit code.
    Ok(code)
}

#[allow(dead_code)]
fn run_embedded(args: &[String]) -> CliResult<i32> {
    if wants_help(args) {
        print!("{MCP_HELP}");
        return Ok(0);
    }
    // `--call TOOL JSON` takes two values; pull it out before option parsing.
    let mut call: Vec<String> = Vec::new();
    let mut filtered: Vec<String> = Vec::new();
    let mut index = 0usize;
    while index < args.len() {
        if args[index] == "--call" {
            if let Some(name) = args.get(index + 1) {
                call.push(name.clone());
                index += 2;
                if let Some(raw) = args.get(index) {
                    if !raw.starts_with('-') {
                        call.push(raw.clone());
                        index += 1;
                    }
                }
                continue;
            }
        }
        filtered.push(args[index].clone());
        index += 1;
    }
    let mut reader = ArgReader::new("mcp", &filtered);
    let stdio = reader.flag(&["--stdio"])?;
    let http = reader.flag(&["--http"])?;
    let host = reader.value(&["--host"])?.unwrap_or_else(|| "127.0.0.1".to_string());
    let port = match reader.value(&["--port"])? {
        Some(value) => value
            .parse::<u16>()
            .map_err(|_| CliError::usage(format!("mcp: --port must be a number, got {value:?}")))?,
        None => 8765,
    };
    let list_tools = reader.flag(&["--list-tools"])?;
    let quiet = reader.flag(&["--quiet"])?;
    let positionals = reader.positionals()?;
    if !positionals.is_empty() {
        return Err(CliError::usage(format!("mcp: unexpected argument: {}", positionals[0])));
    }
    reader.finish()?;
    if list_tools {
        let text = serde_json::to_string_pretty(&tool_definitions()).unwrap_or_else(|_| "[]".to_string());
        println!("{text}");
        return Ok(0);
    }
    if call.len() >= 1 {
        let name = &call[0];
        let raw = call.get(1).cloned().unwrap_or_else(|| "{}".to_string());
        let arguments: Value = serde_json::from_str(&raw)
            .map_err(|error| CliError::usage(format!("mcp: invalid JSON arguments: {error}")))?;
        let engine = Engine::new()?;
        let result = call_tool(&engine, name, &arguments);
        println!(
            "{}",
            serde_json::to_string_pretty(&result).unwrap_or_else(|_| "{}".to_string())
        );
        return Ok(if result.get("ok").and_then(Value::as_bool) == Some(true) { 0 } else { 1 });
    }
    if http || (port != 8765 && !stdio) {
        return serve_http(&host, port, quiet);
    }
    serve_stdio()
}

/// Number of tools in the shared MCP catalogue.
pub fn tool_count() -> usize {
    formularly_mcp::tool_count()
}

/// A `tools/call` response object (`{ok, result, tool, error, error_code}`).
pub fn api_tool_call(engine: &Engine, name: &str, arguments: &Value) -> Value {
    let result = call_tool(engine, name, arguments);
    let ok = result.get("ok").and_then(Value::as_bool).unwrap_or(false);
    let error_code = result
        .get("error")
        .and_then(Value::as_object)
        .and_then(|object| object.get("code"))
        .and_then(Value::as_str)
        .unwrap_or("tool_error")
        .to_string();
    let error = if ok {
        Value::Null
    } else {
        match result.get("error") {
            Some(Value::String(text)) => json!(text),
            Some(Value::Object(object)) => object
                .get("message")
                .cloned()
                .unwrap_or_else(|| json!("tool_error")),
            Some(other) => json!(other.to_string()),
            None => Value::Null,
        }
    };
    json!({
        "ok": ok,
        "result": result,
        "tool": name,
        "error": error,
        "error_code": if ok { Value::Null } else { json!(error_code) },
    })
}

/// Helper for building an empty argument object.
pub fn empty_args() -> Value {
    Value::Object(Map::new())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protocol_negotiation_and_errors() {
        let mut engine: Option<Engine> = None;
        let init = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})).unwrap();
        assert_eq!(init["result"]["protocolVersion"], "2025-03-26");
        assert_eq!(init["result"]["serverInfo"]["name"], "formularly-mcp");
        assert_eq!(init["result"]["serverInfo"]["version"], "0.4.1.0");
        assert_eq!(init["result"]["capabilities"]["tools"]["listChanged"], false);
        let fallback = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "unknown"}})).unwrap();
        assert_eq!(fallback["result"]["protocolVersion"], "2025-06-18");
        assert!(handle_message(&mut engine, &json!({"jsonrpc": "2.0", "method": "notifications/initialized"})).is_none());
        assert!(handle_message(&mut engine, &json!({"jsonrpc": "2.0", "method": "notifications/cancelled"})).is_none());
        let missing = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 3, "method": "nope"})).unwrap();
        assert_eq!(missing["error"]["code"], -32601);
        let bad = handle_message(&mut engine, &json!({"jsonrpc": "1.0", "id": 4, "method": "ping"})).unwrap();
        assert_eq!(bad["error"]["code"], -32600);
        let unknown = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope", "arguments": {}}})).unwrap();
        assert_eq!(unknown["error"]["code"], -32602);
        let missing_name = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {}})).unwrap();
        assert_eq!(missing_name["error"]["code"], -32602);
        let resources = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "x"}})).unwrap();
        assert_eq!(resources["error"]["code"], -32002);
    }

    #[test]
    fn batches_and_tool_definitions() {
        let mut engine: Option<Engine> = None;
        let empty = handle_message(&mut engine, &json!([])).unwrap();
        assert_eq!(empty["error"]["code"], -32600);
        let batch = handle_message(
            &mut engine,
            &json!([
                {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/cancelled"},
                {"jsonrpc": "2.0", "id": 2, "method": "prompts/list"}
            ]),
        )
        .unwrap();
        let items = batch.as_array().unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[1]["result"]["prompts"], json!([]));
        let tools = tool_definitions();
        assert_eq!(tools.len(), formularly_mcp::tools_list().len());
        assert_eq!(tools.len(), 43);
        let names: Vec<&str> = tools.iter().filter_map(|tool| tool["name"].as_str()).collect();
        assert!(names.contains(&"solve_equation"));
        assert!(names.contains(&"integrate"));
        assert!(names.contains(&"predict_products"));
        assert!(names.contains(&"molar_mass"));
        assert!(names.contains(&"convert_units"));
        for tool in &tools {
            assert!(tool["description"].as_str().map(|text| !text.is_empty()).unwrap_or(false));
            assert_eq!(tool["inputSchema"]["type"], "object");
        }
    }

    #[test]
    fn tool_catalogue_is_the_shared_mcp_table() {
        assert_eq!(tool_count(), formularly_mcp::tool_count());
        assert_eq!(tool_count(), 43);
        assert_eq!(tool_definitions(), formularly_mcp::tools_list().to_vec());
        let mut engine: Option<Engine> = None;
        let response = handle_message(&mut engine, &json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})).unwrap();
        let listed = response["result"]["tools"].as_array().unwrap();
        assert_eq!(listed.len(), tool_count());
        let names: Vec<&str> = listed.iter().filter_map(|tool| tool["name"].as_str()).collect();
        assert_eq!(names.len(), formularly_mcp::tool_names().len());
        assert!(names.contains(&"molar_mass"));
        assert!(names.contains(&"balance_chemical_equation"));
    }

    #[test]
    fn http_transport_reports_catalogue_count() {
        let mut engine: Option<Engine> = None;
        let get = |path: &str| HttpRequest {
            method: "GET".into(),
            target: path.into(),
            path: path.into(),
            query: String::new(),
            headers: Vec::new(),
            body: Vec::new(),
        };
        let health = handle_http(&mut engine, &get("/health"));
        assert_eq!(health.status, 200);
        let body: Value = serde_json::from_slice(&health.body).unwrap();
        assert_eq!(body["server"], SERVER_NAME);
        assert_eq!(body["version"], "0.4.1.0");
        assert_eq!(body["tools"], 43);
        assert_eq!(body["tools"], tool_count());

        let tools = handle_http(&mut engine, &get("/tools"));
        assert_eq!(tools.status, 200);
        let body: Value = serde_json::from_slice(&tools.body).unwrap();
        assert_eq!(body["tools"].as_array().unwrap().len(), 43);

        let payload = json!({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).to_string();
        let mcp = handle_http(
            &mut engine,
            &HttpRequest {
                method: "POST".into(),
                target: "/mcp".into(),
                path: "/mcp".into(),
                query: String::new(),
                headers: vec![("Content-Type".into(), "application/json".into())],
                body: payload.into_bytes(),
            },
        );
        assert_eq!(mcp.status, 200);
        let body: Value = serde_json::from_slice(&mcp.body).unwrap();
        assert_eq!(body["result"]["tools"].as_array().unwrap().len(), 43);
    }

    #[test]
    fn api_tool_call_dispatches_embedded_and_native_tools() {
        let engine = Engine::new().expect("embedded engine");
        let native_only = api_tool_call(&engine, "math:molar_mass", &json!({"formula": "H2O"}));
        assert_eq!(native_only["ok"], true);
        assert_eq!(native_only["result"]["ok"], true);
        assert_eq!(native_only["result"]["formatted"], "18.015 g/mol");
        assert_eq!(native_only["error_code"], Value::Null);

        let embedded = api_tool_call(&engine, "solve_equation", &json!({"equation": "x^2 - 5x + 6 = 0"}));
        assert_eq!(embedded["ok"], true);
        assert_eq!(embedded["result"]["ok"], true);
        let mut roots: Vec<String> = embedded["result"]["solutions"]
            .as_array()
            .expect("solution list")
            .iter()
            .map(|value| value.as_str().unwrap().to_string())
            .collect();
        roots.sort();
        assert_eq!(roots, vec!["2".to_string(), "3".to_string()]);
        assert!(embedded["result"]["steps"].as_array().unwrap().len() >= 4);

        let unknown = api_tool_call(&engine, "no_such_tool", &json!({}));
        assert_eq!(unknown["ok"], false);
        assert_eq!(unknown["error_code"], "unknown_tool");
    }

    #[test]
    fn base_conversion_helpers() {
        assert_eq!(parse_base_digits("ff", 16).unwrap(), 255);
        assert_eq!(parse_base_digits("1010", 2).unwrap(), 10);
        assert_eq!(parse_base_digits("-77", 8).unwrap(), -63);
        assert!(parse_base_digits("zz", 16).is_err());
        assert!(parse_base_digits("1", 1).is_err());
        assert_eq!(format_base(255, 16), "FF");
        assert_eq!(format_base(0, 16), "0");
        assert_eq!(format_base(-63, 8), "-77");
    }
}
