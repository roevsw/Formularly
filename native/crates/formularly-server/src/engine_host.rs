//! [`ToolHost`] adapters: a closure adapter and an adapter over the embedded
//! maths engine (`formularly_core::MathEngine`).
//!
//! [`EngineToolHost`] serves the tools whose behaviour is a direct engine
//! call (LaTeX parsing and serialisation, SVG rendering, validation and the
//! calculator). The remaining tool names stay in the catalogue and are
//! reported as `tool_unavailable` until a full tool registry is wired in
//! front of them, for example with [`CompositeToolHost`].

use crate::tools::{normalize_tool_name, ToolCallOutcome, ToolHost, ToolSpec};
use formularly_core::MathEngine;
use serde_json::{json, Value};
use std::sync::Arc;

/// Adapter for a plain function `Fn(&str, &Value) -> ToolCallOutcome`.
pub struct FnToolHost<F>
where
    F: Fn(&str, &Value) -> ToolCallOutcome + Send + Sync,
{
    call: F,
}

impl<F> FnToolHost<F>
where
    F: Fn(&str, &Value) -> ToolCallOutcome + Send + Sync,
{
    pub fn new(call: F) -> Self {
        Self { call }
    }
}

impl<F> ToolHost for FnToolHost<F>
where
    F: Fn(&str, &Value) -> ToolCallOutcome + Send + Sync,
{
    fn call_tool(&self, name: &str, arguments: &Value) -> ToolCallOutcome {
        (self.call)(name, arguments)
    }
}

/// Tries several hosts in order and returns the first outcome that is not
/// marked as `tool_unavailable` / `unknown_tool`.
pub struct CompositeToolHost {
    hosts: Vec<Arc<dyn ToolHost>>,
}

impl CompositeToolHost {
    pub fn new(hosts: Vec<Arc<dyn ToolHost>>) -> Self {
        Self { hosts }
    }
}

impl ToolHost for CompositeToolHost {
    fn list_tools(&self) -> Vec<ToolSpec> {
        for host in &self.hosts {
            let tools = host.list_tools();
            if !tools.is_empty() {
                return tools;
            }
        }
        crate::tools::catalogue().to_vec()
    }

    fn call_tool(&self, name: &str, arguments: &Value) -> ToolCallOutcome {
        let mut last: Option<ToolCallOutcome> = None;
        for host in &self.hosts {
            let outcome = host.call_tool(name, arguments);
            let retry = matches!(
                outcome.error_code.as_deref(),
                Some("tool_unavailable") | Some("unknown_tool")
            );
            if !retry {
                return outcome;
            }
            last = Some(outcome);
        }
        last.unwrap_or_else(|| {
            ToolCallOutcome::failure(
                &normalize_tool_name(name),
                "tool_unavailable",
                format!("Tool '{name}' is not available in this build"),
            )
        })
    }
}

/// A [`ToolHost`] over the embedded maths engine.
pub struct EngineToolHost {
    engine: Arc<dyn MathEngine>,
}

impl EngineToolHost {
    pub fn new(engine: Arc<dyn MathEngine>) -> Self {
        Self { engine }
    }

    fn parse(&self, args: &Value) -> Result<Value, ToolCallOutcome> {
        if let Some(ast) = args.get("ast").filter(|v| v.is_object()) {
            return Ok(ast.clone());
        }
        let latex = args
            .get("latex")
            .or_else(|| args.get("equation"))
            .or_else(|| args.get("expression"))
            .or_else(|| args.get("input"))
            .and_then(|v| v.as_str())
            .map(|s| s.to_string())
            .ok_or_else(|| ToolCallOutcome::failure("parse_latex", "missing_input", "Provide 'latex' or 'ast'"))?;
        self.engine
            .parse_latex(&latex)
            .map_err(|err| ToolCallOutcome::failure("parse_latex", "parse_error", err.to_string()))
    }

    fn render(&self, name: &str, args: &Value) -> ToolCallOutcome {
        let ast = match self.parse(args) {
            Ok(ast) => ast,
            Err(mut outcome) => {
                outcome.tool = name.to_string();
                return outcome;
            }
        };
        let mut opts = serde_json::Map::new();
        if let Some(color) = args.get("color").and_then(|v| v.as_str()) {
            opts.insert("color".into(), Value::String(color.to_string()));
        }
        let size = args
            .get("font_size")
            .or_else(|| args.get("fontSize"))
            .and_then(|v| v.as_f64());
        if let Some(size) = size {
            opts.insert("fontSize".into(), json!(size));
        }
        match self.engine.render_svg(&ast, &Value::Object(opts)) {
            Ok(mut rendered) => {
                if let Some(map) = rendered.as_object_mut() {
                    map.insert("ok".into(), Value::Bool(true));
                    map.insert("tool".into(), Value::String(name.to_string()));
                }
                ToolCallOutcome::from_result(name, rendered)
            }
            Err(err) => ToolCallOutcome::failure(name, "render_error", err.to_string()),
        }
    }
}

impl ToolHost for EngineToolHost {
    fn call_tool(&self, name: &str, arguments: &Value) -> ToolCallOutcome {
        let name = normalize_tool_name(name);
        match name.as_str() {
            "render_equation" => self.render(&name, arguments),
            "latex_to_equation" | "convert_equation_format" => {
                let latex = arguments
                    .get("latex")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .to_string();
                match self.engine.parse_latex(&latex) {
                    Ok(ast) => {
                        let canonical = self.engine.to_latex(&ast).unwrap_or_else(|_| latex.clone());
                        ToolCallOutcome::from_result(
                            &name,
                            json!({"ok": true, "tool": name, "latex": canonical, "ast": ast}),
                        )
                    }
                    Err(err) => ToolCallOutcome::failure(&name, "parse_error", err.to_string()),
                }
            }
            "equation_to_latex" => {
                let ast = match self.parse(arguments) {
                    Ok(ast) => ast,
                    Err(mut outcome) => {
                        outcome.tool = name.clone();
                        return outcome;
                    }
                };
                match self.engine.to_latex(&ast) {
                    Ok(latex) => ToolCallOutcome::from_result(
                        &name,
                        json!({"ok": true, "tool": name, "latex": latex}),
                    ),
                    Err(err) => ToolCallOutcome::failure(&name, "serialise_error", err.to_string()),
                }
            }
            "validate_equation" => {
                let latex = arguments.get("latex").and_then(|v| v.as_str()).unwrap_or("");
                match self.engine.parse_latex(latex) {
                    Ok(ast) => ToolCallOutcome::from_result(
                        &name,
                        json!({"ok": true, "tool": name, "valid": true, "issues": [], "ast": ast}),
                    ),
                    Err(err) => ToolCallOutcome::from_result(
                        &name,
                        json!({
                            "ok": false,
                            "tool": name,
                            "valid": false,
                            "error": err.to_string(),
                            "error_code": "parse_error"
                        }),
                    ),
                }
            }
            "normalize_equation" => {
                let latex = arguments.get("latex").and_then(|v| v.as_str()).unwrap_or("");
                match self.engine.parse_latex(latex) {
                    Ok(ast) => {
                        let normalized = self.engine.to_latex(&ast).unwrap_or_else(|_| latex.to_string());
                        ToolCallOutcome::from_result(
                            &name,
                            json!({"ok": true, "tool": name, "latex": normalized, "changed": normalized != latex}),
                        )
                    }
                    Err(err) => ToolCallOutcome::failure(&name, "parse_error", err.to_string()),
                }
            }
            "calculate" => {
                let expr = arguments
                    .get("expression")
                    .or_else(|| arguments.get("input"))
                    .or_else(|| arguments.get("query"))
                    .or_else(|| arguments.get("text"))
                    .or_else(|| arguments.get("latex"))
                    .and_then(|v| v.as_str())
                    .unwrap_or("");
                match self.engine.evaluate(expr) {
                    Ok(mut result) => {
                        if let Some(map) = result.as_object_mut() {
                            map.insert("tool".into(), Value::String(name.clone()));
                        }
                        ToolCallOutcome::from_result(&name, result)
                    }
                    Err(err) => ToolCallOutcome::failure(&name, "evaluation_error", err.to_string()),
                }
            }
            other => {
                if crate::tools::find_tool(other).is_none() {
                    ToolCallOutcome::failure(other, "unknown_tool", format!("Unknown tool '{other}'"))
                } else {
                    ToolCallOutcome::failure(
                        other,
                        "tool_unavailable",
                        format!("Tool '{other}' is not served by the maths engine adapter"),
                    )
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use formularly_core::engine::{CoreError, Result as CoreResult};

    struct MockEngine;

    impl MathEngine for MockEngine {
        fn parse_latex(&self, latex: &str) -> CoreResult<Value> {
            if latex.contains('\\') && !latex.contains('{') {
                return Err(CoreError::new("unbalanced command"));
            }
            Ok(json!({"type": "math", "latex": latex}))
        }
        fn to_latex(&self, ast: &Value) -> CoreResult<String> {
            Ok(ast.get("latex").and_then(|v| v.as_str()).unwrap_or("x").to_string())
        }
        fn normalize_ast(&self, ast: &Value) -> CoreResult<Value> {
            Ok(ast.clone())
        }
        fn render_svg(&self, ast: &Value, opts: &Value) -> CoreResult<Value> {
            Ok(json!({
                "svg": format!(
                    "<svg data-latex=\"{}\" data-size=\"{}\"/>",
                    ast["latex"].as_str().unwrap_or(""),
                    opts["fontSize"]
                ),
                "width": 100,
                "height": 30,
                "baseline": 22
            }))
        }
        fn layout(&self, ast: &Value, _opts: &Value) -> CoreResult<Value> {
            Ok(json!({"width": 100, "height": 30, "ast": ast}))
        }
        fn omml_to_ast(&self, _omml: &str) -> CoreResult<Value> {
            Ok(json!({"type": "math"}))
        }
        fn ast_to_omml(&self, _ast: &Value, _display: bool) -> CoreResult<Value> {
            Ok(json!({"ok": true, "xml": "<m:oMath/>"}))
        }
        fn evaluate(&self, expr: &str) -> CoreResult<Value> {
            if expr == "bad" {
                return Ok(json!({"ok": false, "error": {"code": "SYNTAX", "message": "Empty expression"}}));
            }
            Ok(json!({"ok": true, "exact": "1/2", "expr": expr}))
        }
        fn chemistry(&self, action: &str, _args: &Value) -> CoreResult<Value> {
            Ok(json!({"ok": true, "action": action}))
        }
        fn linear_text(&self, _ast: &Value) -> CoreResult<String> {
            Ok("x".into())
        }
        fn engine_version(&self) -> CoreResult<String> {
            Ok("0.4.1.0".into())
        }
    }

    fn host() -> EngineToolHost {
        EngineToolHost::new(Arc::new(MockEngine))
    }

    #[test]
    fn renders_and_parses_through_the_engine() {
        let host = host();
        let rendered = host.call_tool("render_equation", &json!({"latex": "x^2", "font_size": 28, "color": "#000"}));
        assert!(rendered.ok, "{rendered:?}");
        assert_eq!(rendered.result["svg"], "<svg data-latex=\"x^2\" data-size=\"28.0\"/>");
        assert_eq!(rendered.result["width"], 100);
        assert_eq!(rendered.result["tool"], "render_equation");

        let parsed = host.call_tool("latex-to-equation", &json!({"latex": "\\frac{1}{2}"}));
        assert!(parsed.ok);
        assert_eq!(parsed.tool, "latex_to_equation");
        assert_eq!(parsed.result["latex"], "\\frac{1}{2}");
        assert_eq!(parsed.result["ast"]["type"], "math");

        let back = host.call_tool("equation_to_latex", &json!({"ast": {"latex": "y+1"}}));
        assert_eq!(back.result["latex"], "y+1");

        let calc = host.call_tool("calculate", &json!({"expression": "1/3+1/6"}));
        assert!(calc.ok);
        assert_eq!(calc.result["exact"], "1/2");
        assert_eq!(calc.result["tool"], "calculate");
    }

    #[test]
    fn reports_parse_and_evaluation_failures_with_codes() {
        let host = host();
        let failed = host.call_tool("render_equation", &json!({"latex": "\\bad"}));
        assert!(!failed.ok);
        assert_eq!(failed.error_code.as_deref(), Some("parse_error"));
        let empty = host.call_tool("render_equation", &json!({}));
        assert_eq!(empty.error_code.as_deref(), Some("missing_input"));
        let bad_calc = host.call_tool("calculate", &json!({"expression": "bad"}));
        assert!(!bad_calc.ok);
        assert_eq!(bad_calc.error_code.as_deref(), Some("tool_error"));
        let validate = host.call_tool("validate_equation", &json!({"latex": "\\bad"}));
        assert_eq!(validate.result["valid"], false);
        assert_eq!(validate.result["error_code"], "parse_error");
        let unknown = host.call_tool("no_such", &json!({}));
        assert_eq!(unknown.error_code.as_deref(), Some("unknown_tool"));
        let unserved = host.call_tool("solve_equation", &json!({"equation": "x=1"}));
        assert_eq!(unserved.error_code.as_deref(), Some("tool_unavailable"));
    }

    #[test]
    fn composite_host_falls_back_to_the_next_host() {
        let engine = Arc::new(EngineToolHost::new(Arc::new(MockEngine))) as Arc<dyn ToolHost>;
        let fallback = Arc::new(FnToolHost::new(|name: &str, args: &Value| {
            if name == "solve_equation" {
                ToolCallOutcome::from_result(name, json!({"ok": true, "solution": args["equation"]}))
            } else {
                ToolCallOutcome::failure(name, "tool_unavailable", "not here")
            }
        })) as Arc<dyn ToolHost>;
        let composite = CompositeToolHost::new(vec![fallback, engine]);
        let solved = composite.call_tool("solve_equation", &json!({"equation": "x=1"}));
        assert_eq!(solved.result["solution"], "x=1");
        let rendered = composite.call_tool("render_equation", &json!({"latex": "x"}));
        assert!(rendered.ok);
        let missing = composite.call_tool("nope", &json!({}));
        assert!(!missing.ok);
        assert_eq!(missing.error_code.as_deref(), Some("unknown_tool"));
        assert_eq!(composite.list_tools().len(), 43);
    }
}
