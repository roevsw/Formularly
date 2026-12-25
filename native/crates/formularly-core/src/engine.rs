//! Interface between the native services and the JavaScript maths engine.

use serde_json::Value;
use std::fmt;

#[derive(Debug, Clone)]
pub struct CoreError(pub String);

impl CoreError {
    pub fn new(message: impl Into<String>) -> Self {
        CoreError(message.into())
    }
}

impl fmt::Display for CoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for CoreError {}

impl From<serde_json::Error> for CoreError {
    fn from(err: serde_json::Error) -> Self {
        CoreError(format!("json: {err}"))
    }
}

pub type Result<T> = std::result::Result<T, CoreError>;

/// Operations the browser-side maths engine provides to the native host.
///
/// Every method takes and returns JSON values so the trait stays independent of
/// the embedding runtime (QuickJS in `formularly-js`).
pub trait MathEngine: Send + Sync {
    /// Parse LaTeX into an equation AST (the `doc` object).
    fn parse_latex(&self, latex: &str) -> Result<Value>;
    /// Serialise an AST back to LaTeX.
    fn to_latex(&self, ast: &Value) -> Result<String>;
    /// Normalise an AST (stable ids, default properties).
    fn normalize_ast(&self, ast: &Value) -> Result<Value>;
    /// Render an AST to SVG: `{svg, width, height, baseline, ...}`.
    fn render_svg(&self, ast: &Value, opts: &Value) -> Result<Value>;
    /// Layout metrics and box tree for an AST.
    fn layout(&self, ast: &Value, opts: &Value) -> Result<Value>;
    /// Convert OMML XML into an AST (chemistry preserved as `\ce{...}`).
    fn omml_to_ast(&self, omml: &str) -> Result<Value>;
    /// Convert an AST to OMML XML (`{xml, ok, ...}` as the engine reports).
    fn ast_to_omml(&self, ast: &Value, display: bool) -> Result<Value>;
    /// Evaluate a calculator expression.
    fn evaluate(&self, expr: &str) -> Result<Value>;
    /// Call a named chemistry function with positional JSON arguments.
    fn chemistry(&self, action: &str, args: &Value) -> Result<Value>;
    /// Linear (plain text) form of an AST.
    fn linear_text(&self, ast: &Value) -> Result<String>;
    /// Engine version exposed by the bundle.
    fn engine_version(&self) -> Result<String>;
}
