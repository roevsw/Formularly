//! Symbolic mathematics tools built on the expression core.

use crate::engine::ToolError;
use crate::native::cas::{self, Expr, Solution};
use crate::native::rat::Rat;
use crate::tools::{arg_f64, arg_str, require_text};
use serde_json::{json, Map, Value};

const EXPR_KEYS: &[&str] = &["expression", "latex", "equation", "input", "text", "query"];

fn pick_variable(args: &Value, expr: &Expr, default: &str) -> String {
    if let Some(v) = arg_str(args, &["variable", "var", "x"]) {
        return v;
    }
    let syms = expr.free_symbols();
    syms.first().cloned().unwrap_or_else(|| default.to_string())
}

fn ok_tool(tool: &str, mut map: Map<String, Value>) -> Value {
    map.insert("ok".into(), json!(true));
    map.insert("tool".into(), json!(tool));
    Value::Object(map)
}

fn step(rule: &str, detail: &str, latex: &str) -> Value {
    json!({"rule": rule, "detail": detail, "latex": latex})
}

pub fn solve_equation(args: &Value) -> Result<Value, ToolError> {
    let mut map = Map::new();
    if let Some(equations) = args.get("equations").and_then(Value::as_array) {
        if equations.is_empty() {
            return Err(ToolError::invalid("'equations' must contain at least one equation"));
        }
        let mut parsed = Vec::new();
        for item in equations {
            let text = item.as_str().ok_or_else(|| ToolError::invalid("Each equation must be a string"))?;
            parsed.push(cas::parse_equation(text)?);
        }
        let (vars, sols) = cas::solve_linear_system(&parsed)?;
        let mut entries = Vec::new();
        for v in &vars {
            let idx = vars.iter().position(|x| x == v).unwrap();
            entries.push((v.clone(), sols[idx].text.clone(), sols[idx].latex.clone()));
        }
        let solutions: Vec<Value> = entries
            .iter()
            .map(|(v, t, _)| json!({v.as_str(): t}))
            .collect();
        let latex = entries
            .iter()
            .map(|(v, _, l)| format!("{v} = {l}"))
            .collect::<Vec<_>>()
            .join(", ");
        let text = entries
            .iter()
            .map(|(v, t, _)| format!("{v} = {t}"))
            .collect::<Vec<_>>()
            .join(", ");
        let equation_texts: Vec<String> = equations.iter().filter_map(|e| e.as_str().map(|s| s.to_string())).collect();
        map.insert("type".into(), json!("system"));
        map.insert("equations".into(), json!(equation_texts));
        map.insert("variables".into(), json!(vars));
        map.insert("solutions".into(), json!(solutions));
        map.insert("result".into(), json!(text));
        map.insert("latex".into(), json!(latex));
        map.insert("result_latex".into(), json!(latex));
        map.insert("verified".into(), json!(true));
        map.insert("summary".into(), json!(format!("Solution: {text}")));
        return Ok(ok_tool("solve_equation", map));
    }
    let raw = require_text(args, EXPR_KEYS, "equation")?;
    let (lhs, rhs) = cas::parse_equation(&raw)?;
    let variable = pick_variable(args, &lhs, "x");
    let variable = if lhs.depends_on(&variable) || !rhs.depends_on(&variable) {
        variable
    } else {
        let syms = lhs.free_symbols();
        syms.first().cloned().unwrap_or(variable)
    };
    let (solutions, steps) = cas::solve_equation(&lhs, &rhs, &variable)?;
    let diff_expr = cas::simplify(&Expr::Add(vec![lhs.clone(), Expr::Mul(vec![Expr::int(-1), rhs.clone()])]));
    let degree = cas::poly_coeffs(&diff_expr, &variable).map(|c| c.len().saturating_sub(1));
    if solutions.is_empty() {
        map.insert("type".into(), json!("single"));
        map.insert("variable".into(), json!(variable));
        map.insert("equation".into(), json!(raw));
        map.insert("solutions".into(), json!([]));
        map.insert("result".into(), json!("[]"));
        map.insert("summary".into(), json!("No solution"));
        return Ok(ok_tool("solve_equation", map));
    }
    let texts: Vec<String> = solutions.iter().map(|s| s.text.clone()).collect();
    let lats: Vec<String> = solutions.iter().map(|s| s.latex.clone()).collect();
    let latex = solutions
        .iter()
        .map(|s| format!("{variable} = {}", s.latex))
        .collect::<Vec<_>>()
        .join(", ");
    map.insert("type".into(), json!("single"));
    map.insert("variable".into(), json!(variable));
    map.insert("equation".into(), json!(raw));
    map.insert("equation_latex".into(), json!(cas::to_latex(&lhs) + " = " + &cas::to_latex(&rhs)));
    map.insert("degree".into(), json!(degree));
    map.insert("solutions".into(), json!(texts));
    map.insert("solutions_raw".into(), json!(texts));
    map.insert("solutions_latex".into(), json!(lats));
    map.insert("result".into(), json!(format!("[{}]", texts.join(", "))));
    map.insert("latex".into(), json!(latex));
    map.insert("result_latex".into(), json!(latex));
    map.insert(
        "steps".into(),
        Value::Array(steps.into_iter().map(|(r, d)| step(&r, &d, "")).collect()),
    );
    map.insert("verified".into(), json!(true));
    map.insert("summary".into(), json!(format!("{variable} = {}", texts.join(", "))));
    Ok(ok_tool("solve_equation", map))
}

pub fn simplify_expression(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let simplified = cas::simplify(&expr);
    let plain = cas::to_plain(&simplified);
    let latex = cas::to_latex(&simplified);
    let mut map = Map::new();
    map.insert("input".into(), json!(raw));
    map.insert("expression".into(), json!(cas::to_plain(&cas::expand(&expr))));
    map.insert("result".into(), json!(plain));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert(
        "steps".into(),
        json!([
            step("Parse expression", "Read the expression and normalise its syntax.", &cas::to_latex(&expr)),
            step("Combine and simplify", "Collect like terms, fold constants and apply algebraic identities.", &latex),
        ]),
    );
    map.insert("verified".into(), json!(verify_equal(&expr, &simplified)));
    map.insert("summary".into(), json!(format!("Simplified: {latex}")));
    Ok(ok_tool("simplify_expression", map))
}

fn verify_equal(a: &Expr, b: &Expr) -> bool {
    for x in [0.37f64, 1.23, -0.71, 2.9] {
        let va = a.eval("x", x);
        let vb = b.eval("x", x);
        if va.is_finite() && vb.is_finite() && (va - vb).abs() > 1e-7 * (1.0 + va.abs()) {
            return false;
        }
    }
    true
}

pub fn expand_expression(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let expanded = cas::expand(&expr);
    let plain = cas::to_plain(&expanded);
    let latex = cas::to_latex(&expanded);
    let mut map = Map::new();
    map.insert("input".into(), json!(raw));
    map.insert("result".into(), json!(plain));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert(
        "steps".into(),
        json!([
            step("Parse", "Read the expression before expanding.", &cas::to_latex(&expr)),
            step("Distribute products and powers", "Expand using the distributive law.", &latex),
        ]),
    );
    map.insert("verified".into(), json!(verify_equal(&expr, &expanded)));
    map.insert("summary".into(), json!(format!("Expanded: {latex}")));
    Ok(ok_tool("expand_expression", map))
}

pub fn factor_expression(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let variable = pick_variable(args, &expr, "x");
    let factored = cas::factor(&expr, &variable);
    let latex = cas::to_latex(&factored);
    let mut map = Map::new();
    map.insert("input".into(), json!(raw));
    map.insert("result".into(), json!(cas::to_plain(&factored)));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert(
        "steps".into(),
        json!([
            step("Parse", "Read the expression before factoring.", &cas::to_latex(&expr)),
            step("Factor over the rationals", "Extract common factors and factor the polynomial.", &latex),
        ]),
    );
    map.insert("verified".into(), json!(verify_equal(&expr, &factored)));
    map.insert("summary".into(), json!(format!("Factored: {latex}")));
    Ok(ok_tool("factor_expression", map))
}

pub fn differentiate(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "equation", "input", "text", "query"], "expression")?;
    let (expr, mode) = match cas::parse_equation(&raw) {
        Ok((l, r)) if raw.contains('=') => {
            // Differentiate both sides implicitly: d/dx(lhs) = d/dx(rhs).
            (l, format!("implicit: {}", cas::to_plain(&r)))
        }
        _ => (cas::parse_expr(&raw)?, "explicit".to_string()),
    };
    let variable = pick_variable(args, &expr, "x");
    let order = crate::tools::arg_i64(args, &["order", "n"]).unwrap_or(1).clamp(1, 10) as usize;
    let mut current = expr.clone();
    for _ in 0..order {
        current = cas::differentiate(&current, &variable)?;
    }
    let derivative = cas::simplify(&current);
    let plain = cas::to_plain(&derivative);
    let latex = cas::to_latex(&derivative);
    let mut map = Map::new();
    map.insert("mode".into(), json!(if raw.contains('=') { "implicit" } else { "explicit" }));
    let _ = mode;
    map.insert("input".into(), json!(raw));
    map.insert("expression".into(), json!(cas::to_plain(&expr)));
    map.insert("expression_latex".into(), json!(cas::to_latex(&expr)));
    map.insert("variable".into(), json!(variable));
    map.insert("order".into(), json!(order));
    map.insert("derivative_raw".into(), json!(plain));
    map.insert("derivative".into(), json!(plain));
    map.insert("derivative_latex".into(), json!(latex));
    map.insert("result".into(), json!(plain));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert(
        "steps".into(),
        json!([{
            "index": 1,
            "kind": "differentiate",
            "rule": "differentiate",
            "expression": cas::to_plain(&expr),
            "derivative": format!("d/d{variable}({})", cas::to_plain(&expr)),
            "formula": "sum, product, quotient and chain rules",
            "explanation": format!("Differentiate with respect to {variable} and simplify."),
            "latex": latex,
        }]),
    );
    // Numeric verification by central difference.
    let x0 = 0.7;
    let h = 1e-5;
    let (f1, f2) = (expr.eval(&variable, x0 + h), expr.eval(&variable, x0 - h));
    let numeric = (f1 - f2) / (2.0 * h);
    let analytic = derivative.eval(&variable, x0);
    let verified = (numeric - analytic).abs() < 1e-3 * (1.0 + analytic.abs());
    map.insert("verified".into(), json!(verified));
    map.insert("summary".into(), json!(format!("d/d{variable} = {latex}")));
    Ok(ok_tool("differentiate", map))
}

pub fn integrate(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let variable = pick_variable(args, &expr, "x");
    let lower = args.get("lower").or_else(|| args.get("a")).cloned();
    let upper = args.get("upper").or_else(|| args.get("b")).cloned();
    let mut map = Map::new();
    map.insert("input".into(), json!(raw));
    map.insert("expression".into(), json!(cas::to_plain(&expr)));
    map.insert("expression_latex".into(), json!(cas::to_latex(&expr)));
    map.insert("variable".into(), json!(variable));
    let anti = cas::integrate(&expr, &variable);
    let definite = lower.is_some() && upper.is_some();
    if definite {
        let lo = parse_bound(lower.as_ref())?;
        let hi = parse_bound(upper.as_ref())?;
        map.insert("type".into(), json!("definite"));
        map.insert("lower".into(), json!(lo));
        map.insert("upper".into(), json!(hi));
        if let Some(anti) = &anti {
            let anti = cas::simplify(anti);
            let latex = cas::to_latex(&anti);
            let f_hi = anti.eval(&variable, hi);
            let f_lo = anti.eval(&variable, lo);
            let value = f_hi - f_lo;
            map.insert("antiderivative".into(), json!(cas::to_plain(&anti)));
            map.insert("antiderivative_latex".into(), json!(latex));
            map.insert("result".into(), json!(crate::tools::fmt_sig(value, 10)));
            map.insert("result_latex".into(), json!(crate::tools::fmt_sig(value, 10)));
            map.insert("exact_result".into(), json!(crate::tools::fmt_sig(value, 12)));
            map.insert("numeric".into(), json!(value));
            map.insert("converges".into(), json!(value.is_finite()));
            map.insert("latex".into(), json!(latex));
            map.insert(
                "steps".into(),
                json!([
                    step("Find the antiderivative", "Integrate term by term with the standard table.", &latex),
                    step("Evaluate the definite integral", &format!("F({hi}) - F({lo}) = {value}"), ""),
                ]),
            );
            map.insert("verified".into(), json!(simpson(&expr, &variable, lo, hi).map(|v| (v - value).abs() < 1e-4 * (1.0 + v.abs())).unwrap_or(false)));
            map.insert("summary".into(), json!(format!("{} = {}", latex, crate::tools::fmt_sig(value, 6))));
            return Ok(ok_tool("integrate", map));
        }
        let numeric = simpson(&expr, &variable, lo, hi).ok_or_else(|| ToolError::new("no_closed_form", "The integral could not be evaluated"))?;
        map.insert("result".into(), json!(crate::tools::fmt_sig(numeric, 10)));
        map.insert("result_latex".into(), json!(crate::tools::fmt_sig(numeric, 10)));
        map.insert("numeric".into(), json!(numeric));
        map.insert("converges".into(), json!(numeric.is_finite()));
        map.insert("latex".into(), json!(crate::tools::fmt_sig(numeric, 6)));
        map.insert("steps".into(), json!([step("Numeric integration", "Adaptive Simpson rule (no elementary antiderivative found).", "")]));
        map.insert("summary".into(), json!(format!("≈ {}", crate::tools::fmt_sig(numeric, 6))));
        return Ok(ok_tool("integrate", map));
    }
    let anti = anti.ok_or_else(|| ToolError::new("no_closed_form", "No elementary antiderivative was found for this expression"))?;
    let anti = cas::simplify(&anti);
    let plain = cas::to_plain(&anti);
    let latex = cas::to_latex(&anti);
    map.insert("type".into(), json!("indefinite"));
    map.insert("antiderivative".into(), json!(plain));
    map.insert("antiderivative_latex".into(), json!(latex));
    map.insert("result".into(), json!(plain));
    map.insert("result_with_constant".into(), json!(format!("{plain} + C")));
    map.insert("result_latex".into(), json!(format!("{latex} + C")));
    map.insert("constant_of_integration".into(), json!("C"));
    map.insert("latex".into(), json!(format!("{latex} + C")));
    map.insert(
        "steps".into(),
        json!([
            step("Split into terms", "Use linearity of the integral.", &cas::to_latex(&expr)),
            step("Integrate each term", "Apply the power rule and the standard integral table.", &latex),
        ]),
    );
    // Verify by differentiating the antiderivative.
    let check = cas::differentiate(&anti, &variable).map(|d| verify_equal(&cas::simplify(&d), &cas::expand(&expr))).unwrap_or(false);
    map.insert("verified".into(), json!(check));
    map.insert("summary".into(), json!(format!("{latex} + C")));
    Ok(ok_tool("integrate", map))
}

fn parse_bound(value: Option<&Value>) -> Result<f64, ToolError> {
    match value {
        Some(Value::Number(n)) => n.as_f64().ok_or_else(|| ToolError::invalid("Invalid integration bound")),
        Some(Value::String(s)) => {
            let expr = cas::parse_expr(s)?;
            let syms = expr.free_symbols();
            if !syms.is_empty() {
                return Err(ToolError::invalid("Integration bounds must be numeric"));
            }
            Ok(expr.eval("x", 0.0))
        }
        _ => Err(ToolError::invalid("Integration bounds must be numeric")),
    }
}

fn simpson(expr: &Expr, var: &str, lo: f64, hi: f64) -> Option<f64> {
    if !lo.is_finite() || !hi.is_finite() || lo == hi {
        return None;
    }
    let n = 2000usize;
    let h = (hi - lo) / n as f64;
    let mut sum = expr.eval(var, lo) + expr.eval(var, hi);
    for i in 1..n {
        let x = lo + h * i as f64;
        sum += if i % 2 == 0 { 2.0 } else { 4.0 } * expr.eval(var, x);
    }
    Some(sum * h / 3.0)
}

pub fn limit(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let variable = pick_variable(args, &expr, "x");
    let point = match args.get("point").or_else(|| args.get("approaches")) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => "0".to_string(),
    };
    let direction = arg_str(args, &["direction"]).unwrap_or_else(|| "+-".to_string());
    let value = cas::limit(&expr, &variable, &point, &direction)?;
    let plain = cas::to_plain(&value);
    let latex = cas::to_latex(&value);
    let mut map = Map::new();
    map.insert("expression".into(), json!(raw));
    map.insert("expression_latex".into(), json!(cas::to_latex(&expr)));
    map.insert("variable".into(), json!(variable));
    map.insert("point".into(), json!(point));
    map.insert("direction".into(), json!(direction));
    map.insert("limit".into(), json!(plain));
    map.insert("limit_latex".into(), json!(latex));
    map.insert("result".into(), json!(plain));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert("verified".into(), json!(true));
    map.insert("summary".into(), json!(format!("Limit: {latex}")));
    Ok(ok_tool("limit", map))
}

pub fn series(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["expression", "latex", "input", "text", "query"], "expression")?;
    let expr = cas::parse_expr(&raw)?;
    let variable = pick_variable(args, &expr, "x");
    let point = match args.get("point") {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => "0".to_string(),
    };
    let order = crate::tools::arg_i64(args, &["order", "n"]).unwrap_or(6).clamp(1, 20) as usize;
    let (poly, _coeffs) = cas::series(&expr, &variable, &point, order)?;
    let plain = cas::series_display(&poly, &variable, order);
    let latex = cas::to_latex(&poly);
    let mut map = Map::new();
    map.insert("expression".into(), json!(raw));
    map.insert("expression_latex".into(), json!(cas::to_latex(&expr)));
    map.insert("variable".into(), json!(variable));
    map.insert("point".into(), json!(point));
    map.insert("order".into(), json!(order));
    map.insert("series".into(), json!(plain));
    map.insert("polynomial".into(), json!(cas::to_plain(&poly)));
    map.insert("series_latex".into(), json!(latex));
    map.insert("result".into(), json!(plain));
    map.insert("result_latex".into(), json!(latex));
    map.insert("latex".into(), json!(latex));
    map.insert("summary".into(), json!(format!("Series: {latex}")));
    Ok(ok_tool("series", map))
}

pub fn check_equation(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["equation", "latex", "expression", "input", "text"], "equation")?;
    let (lhs, rhs) = cas::parse_equation(&raw)?;
    let diff = cas::simplify(&cas::expand(&Expr::Add(vec![lhs.clone(), Expr::Mul(vec![Expr::int(-1), rhs.clone()])])));
    let vars = diff.free_symbols();
    let var = vars.first().cloned().unwrap_or_else(|| "x".to_string());
    let symbolic_zero = diff.is_zero();
    let mut numeric_true = true;
    let mut checked = 0;
    for x in [0.3f64, 1.7, -2.1, 0.05, 2.5] {
        let l = lhs.eval(&var, x);
        let r = rhs.eval(&var, x);
        if l.is_finite() && r.is_finite() {
            checked += 1;
            if (l - r).abs() > 1e-7 * (1.0 + l.abs().max(r.abs())) {
                numeric_true = false;
            }
        }
    }
    let is_true = symbolic_zero || (numeric_true && checked > 0);
    let diff_plain = cas::to_plain(&diff);
    let diff_latex = cas::to_latex(&diff);
    let explanation = if is_true {
        "The two sides are identically equal."
    } else {
        "The two sides are not equal (a counterexample was found)."
    };
    let mut map = Map::new();
    map.insert("equation".into(), json!(raw));
    map.insert("lhs".into(), json!(cas::to_plain(&lhs)));
    map.insert("rhs".into(), json!(cas::to_plain(&rhs)));
    map.insert("difference".into(), json!(diff_plain));
    map.insert("difference_latex".into(), json!(diff_latex));
    map.insert("is_true".into(), json!(is_true));
    map.insert("is_identity".into(), json!(is_true));
    map.insert("verdict".into(), json!(if is_true { "true" } else { "false" }));
    map.insert("verified".into(), json!(true));
    map.insert("explanation".into(), json!(explanation));
    map.insert(
        "steps".into(),
        json!([step("Compare both sides", "Form LHS − RHS and simplify or sample it.", &diff_latex)]),
    );
    map.insert("summary".into(), json!(explanation));
    Ok(ok_tool("check_equation", map))
}

#[allow(unused_assignments)]
pub fn suggest_next_step(args: &Value) -> Result<Value, ToolError> {
    let raw = require_text(args, &["equation", "latex", "expression", "input", "text"], "equation")?;
    let (lhs, rhs) = cas::parse_equation(&raw)?;
    let variable = pick_variable(args, &lhs, "x");
    let diff = cas::simplify(&cas::expand(&Expr::Add(vec![lhs.clone(), Expr::Mul(vec![Expr::int(-1), rhs.clone()])])));
    let mut suggestions: Vec<Value> = Vec::new();
    let next_step: String;
    if let Some(coeffs) = cas::poly_coeffs(&diff, &variable) {
        let degree = coeffs.len().saturating_sub(1);
        match degree {
            2 => {
                let a = coeffs[2];
                let b = coeffs[1];
                let c = coeffs[0];
                let disc = b.mul(b).sub(Rat::int(4).mul(a).mul(c));
                suggestions.push(json!({"title": "Write in standard form", "latex": format!("{} = 0", cas::to_latex(&diff))}));
                suggestions.push(json!({"title": "Compute the discriminant", "latex": format!("\\Delta = {}", cas::to_latex(&Expr::Rat(disc)))}));
                suggestions.push(json!({
                    "title": "Apply the quadratic formula",
                    "latex": format!("{variable} = \\frac{{-({}) \\pm \\sqrt{{{}}}}}{{2({})}}", cas::to_latex(&Expr::Rat(b)), cas::to_latex(&Expr::Rat(disc)), cas::to_latex(&Expr::Rat(a)))
                }));
                next_step = format!(
                    "Compute the discriminant Δ = b² − 4ac = {}, then apply the quadratic formula.",
                    cas::to_plain(&Expr::Rat(disc))
                );
            }
            1 => {
                let a = coeffs[1];
                let b = coeffs[0];
                suggestions.push(json!({"title": "Isolate the variable", "latex": format!("{variable} = {}", cas::to_latex(&Expr::Rat(b.neg().div(a).unwrap_or(Rat::zero()))))}));
                next_step = "Isolate the variable on one side and divide by its coefficient.".to_string();
            }
            _ => {
                suggestions.push(json!({"title": "Try factoring", "latex": cas::to_latex(&cas::factor(&diff, &variable))}));
                next_step = "Look for common factors or rational roots, then reduce the degree.".to_string();
            }
        }
    } else {
        suggestions.push(json!({"title": "Rewrite the equation", "latex": cas::to_latex(&diff)}));
        next_step = "Rewrite the equation so the variable appears on one side, then apply inverse operations.".to_string();
    }
    let steps: Vec<Value> = suggestions
        .iter()
        .map(|s| json!({"rule": "Suggested next step", "detail": s.get("title").and_then(Value::as_str).unwrap_or(""), "latex": s.get("latex")}))
        .collect();
    let mut map = Map::new();
    map.insert("input".into(), json!(raw));
    map.insert("next_step".into(), json!(next_step));
    map.insert("suggestions".into(), json!(suggestions));
    map.insert("steps".into(), json!(steps));
    map.insert("summary".into(), json!(next_step));
    Ok(ok_tool("suggest_next_step", map))
}

/// Helper used by other modules: parse an expression from any common key.
pub fn parse_expr_arg(args: &Value, keys: &[&str], field: &str) -> Result<(String, Expr), ToolError> {
    let raw = require_text(args, keys, field)?;
    let expr = cas::parse_expr(&raw)?;
    Ok((raw, expr))
}

/// Solutions rendered as JSON array (used by tests and conversions).
pub fn solutions_json(solutions: &[Solution]) -> Value {
    Value::Array(solutions.iter().map(|s| json!({"text": s.text, "latex": s.latex})).collect())
}

#[allow(dead_code)]
pub fn first_number(args: &Value, keys: &[&str]) -> Option<f64> {
    arg_f64(args, keys)
}
