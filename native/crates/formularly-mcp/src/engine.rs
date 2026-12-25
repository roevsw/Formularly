//! Tool execution boundary.
//!
//! Protocol handling never calls a tool directly: it asks a [`ToolEngine`].
//! The native Rust implementation lives in [`crate::native`]; a JavaScript
//! engine (embedded through `formularly-js`) can be attached by implementing
//! this trait and handling the tools it owns.

use serde_json::Value;
use std::sync::Arc;

/// Structured tool failure. `code` uses the stable error contract documented
/// for the tool surface (`invalid_arguments`, `parse_error`, `unknown_element`,
/// `balance_error`, ...).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ToolError {
    pub code: String,
    pub message: String,
}

impl ToolError {
    pub fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        ToolError { code: code.into(), message: message.into() }
    }

    pub fn invalid(message: impl Into<String>) -> Self {
        ToolError::new("invalid_arguments", message)
    }

    pub fn parse(message: impl Into<String>) -> Self {
        ToolError::new("parse_error", message)
    }

    /// Signals that this engine does not own a tool so a composite can fall
    /// through to the next engine.
    pub fn unavailable(message: impl Into<String>) -> Self {
        ToolError::new("engine_unavailable", message)
    }
}

impl std::fmt::Display for ToolError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for ToolError {}

/// Executes tools by their canonical (unprefixed) name.
pub trait ToolEngine: Send + Sync {
    /// Run `name` with `arguments` (always a JSON object).
    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError>;

    /// Whether this engine can serve `name`. Composite engines skip handlers
    /// for tools they do not own; the native engine owns every registered tool.
    fn handles(&self, name: &str) -> bool {
        let _ = name;
        true
    }
}

impl<T: ToolEngine + ?Sized> ToolEngine for Arc<T> {
    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError> {
        (**self).call(name, arguments)
    }

    fn handles(&self, name: &str) -> bool {
        (**self).handles(name)
    }
}

/// Adapter for a function or closure; useful for attaching an engine written
/// elsewhere or for tests.
pub struct FnEngine<F>(pub F);

impl<F> ToolEngine for FnEngine<F>
where
    F: Fn(&str, &Value) -> Result<Value, ToolError> + Send + Sync,
{
    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError> {
        (self.0)(name, arguments)
    }
}

/// Tries its engines in order. A handler that reports [`ToolError::unavailable`]
/// (or lists the tool in [`ToolEngine::handles`] as unowned) falls through to
/// the next engine, so a JavaScript bridge can own selected tools while the
/// native engine answers the rest.
pub struct CompositeEngine {
    engines: Vec<Arc<dyn ToolEngine>>,
}

impl CompositeEngine {
    pub fn new(engines: Vec<Arc<dyn ToolEngine>>) -> Self {
        CompositeEngine { engines }
    }

    pub fn push(&mut self, engine: Arc<dyn ToolEngine>) {
        self.engines.push(engine);
    }

    pub fn len(&self) -> usize {
        self.engines.len()
    }

    pub fn is_empty(&self) -> bool {
        self.engines.is_empty()
    }
}

impl ToolEngine for CompositeEngine {
    fn call(&self, name: &str, arguments: &Value) -> Result<Value, ToolError> {
        let mut last: Option<ToolError> = None;
        for engine in &self.engines {
            if !engine.handles(name) {
                continue;
            }
            match engine.call(name, arguments) {
                Ok(value) => return Ok(value),
                Err(err) if err.code == "engine_unavailable" => last = Some(err),
                Err(err) => return Err(err),
            }
        }
        Err(last.unwrap_or_else(|| ToolError::unavailable(format!("no engine handles {name}"))))
    }

    fn handles(&self, name: &str) -> bool {
        self.engines.iter().any(|e| e.handles(name))
    }
}
