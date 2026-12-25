//! Adapter from the tool surface to [`formularly_core::MathEngine`].
//!
//! The crate's native engine implements every tool in Rust. When the
//! embedded JavaScript engine is available, [`MathEngineTools`] lets it own the
//! tools it is authoritative for (exact calculator evaluation, LaTeX parsing
//! and SVG rendering); a [`crate::CompositeEngine`] placed before the native
//! engine falls back to Rust for everything else.

use crate::engine::{CompositeEngine, ToolEngine, ToolError};
use crate::tools::arg_str;
use formularly_core::{CoreError, MathEngine};
use serde_json::{json, Value};
use std::sync::Arc;

/// Tools whose canonical implementation is the JavaScript maths engine.
pub const ENGINE_TOOLS: &[&str] = &[
    "calculate",
    "render_equation",
    "latex_to_equation",
    "equation_to_latex",
    "convert_equation_format",
    "validate_equation",
    "normalize_equation",
];

pub struct MathEngineTools {
    engine: Arc<dyn MathEngine>,
}

impl MathEngineTools {
    pub fn new(engine: Arc<dyn MathEngine>) -> Self {
        MathEngineTools { engine }
    }

    fn fail(err: CoreError) -> ToolError {
        ToolError::new("engine_error", err.0)
    }

    fn parse(&self, raw: &str) -> Result<Value, ToolError> {
        self.engine.parse_latex(raw).map_err(Self::fail)
    }

    fn render(&self, latex: &str, options: &Value) -> Result<Value, ToolError> {
        let ast = self.parse(latex)?;
        let rendered = self.engine.render_svg(&ast, options).map_err(Self::fail)?;
        let svg = rendered.get("svg").cloned().unwrap_or(Value::Null);
        Ok(json!({
            "ok": true,
            "svg": svg,
            "latex": latex,
            "render": rendered,
            "summary": format!("Rendered {latex}"),
        }))
    }
}

impl ToolEngine for MathEngineTools {
    fn handles(&self, name: &str) -> bool {
        ENGINE_TOOLS.contains(&name)
    }

    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError> {
        match name {
            "calculate" => {
                let expr = arg_str(arguments, &["expression", "input", "text", "query", "latex"])
                    .ok_or_else(|| ToolError::invalid("'expression' is required"))?;
                let value = self.engine.evaluate(&expr).map_err(Self::fail)?;
                match value {
                    Value::Object(mut map) => {
                        map.entry("ok".to_string()).or_insert(Value::Bool(true));
                        if !map.contains_key("result") {
                            if let Some(v) = map.get("value").cloned() {
                                map.insert("result".into(), v);
                            }
                        }
                        Ok(Value::Object(map))
                    }
                    other => Ok(json!({"ok": true, "result": other})),
                }
            }
            "render_equation" => {
                let latex = arg_str(arguments, &["latex", "equation", "expression", "input"])
                    .ok_or_else(|| ToolError::invalid("'latex' is required"))?;
                self.render(&latex, arguments)
            }
            "latex_to_equation" | "convert_equation_format" => {
                let raw = arg_str(arguments, &["latex", "equation", "input", "text"])
                    .ok_or_else(|| ToolError::invalid("'latex' is required"))?;
                let ast = self.parse(&raw)?;
                let canonical = self.engine.to_latex(&ast).map_err(Self::fail)?;
                Ok(json!({
                    "ok": true,
                    "input": raw,
                    "ast": ast,
                    "latex": canonical,
                    "result_latex": canonical,
                    "summary": format!("LaTeX: {canonical}"),
                }))
            }
            "equation_to_latex" => {
                let ast = if let Some(ast) = arguments.get("ast").filter(|v| v.is_object()) {
                    ast.clone()
                } else if let Some(raw) = arg_str(arguments, &["latex", "equation", "input"]) {
                    self.parse(&raw)?
                } else {
                    return Err(ToolError::invalid("'equation' is required"));
                };
                let canonical = self.engine.to_latex(&ast).map_err(Self::fail)?;
                Ok(json!({
                    "ok": true,
                    "latex": canonical,
                    "result_latex": canonical,
                    "summary": format!("LaTeX: {canonical}"),
                }))
            }
            "validate_equation" | "normalize_equation" => {
                let raw = match arg_str(arguments, &["equation", "latex", "input"]) {
                    Some(s) => s,
                    None => {
                        return Ok(json!({"ok": false, "error": "'equation' is required", "valid": false,
                            "problems": [], "warnings": [], "errors": [], "result_latex": null}));
                    }
                };
                match self.parse(&raw) {
                    Ok(ast) => {
                        let canonical = self.engine.to_latex(&ast).map_err(Self::fail)?;
                        Ok(json!({
                            "ok": true, "valid": true, "problems": [], "warnings": [], "errors": [],
                            "latex": canonical, "result_latex": canonical, "ast": ast,
                            "summary": format!("LaTeX: {canonical}"),
                        }))
                    }
                    Err(err) => Ok(json!({
                        "ok": false, "valid": false, "problems": [err.message.clone()], "error": err.message,
                        "warnings": [], "errors": [err.message], "result_latex": null,
                    })),
                }
            }
            other => Err(ToolError::unavailable(format!("{other} is not handled by the maths engine bridge"))),
        }
    }
}

/// Engine chain used when the JavaScript engine is attached: engine-owned
/// tools first, native Rust implementations for everything else.
pub fn composite_with_math_engine(engine: Arc<dyn MathEngine>) -> CompositeEngine {
    CompositeEngine::new(vec![Arc::new(MathEngineTools::new(engine)), Arc::new(crate::native::NativeEngine::new())])
}
