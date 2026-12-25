//! The tool catalogue (43 tools) and the pluggable tool host.
//!
//! `/api/tools` and `/api/tools/list` return the catalogue embedded in this
//! crate (the same names, descriptions and JSON input schemas the MCP server
//! exposes). `/api/tools/call` hands the request to a [`ToolHost`]: the
//! JavaScript engine or the MCP registry supplies the implementation, while
//! [`CatalogueHost`] is the built-in fallback that reports every call as
//! unavailable with a structured error instead of pretending to succeed.

use serde_json::{json, Value};
use std::sync::OnceLock;

/// The tool catalogue as JSON (name, description, inputSchema).
pub const TOOLS_JSON: &str = include_str!("tools.json");

/// One tool definition in the MCP/JSON-Schema style.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolSpec {
    pub name: String,
    pub description: String,
    pub input_schema: Value,
}

impl ToolSpec {
    pub fn from_value(value: &Value) -> Option<ToolSpec> {
        let name = value.get("name")?.as_str()?.to_string();
        let description = value
            .get("description")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let input_schema = value
            .get("inputSchema")
            .cloned()
            .unwrap_or_else(|| json!({"type": "object", "properties": {}}));
        Some(ToolSpec {
            name,
            description,
            input_schema,
        })
    }

    pub fn to_value(&self) -> Value {
        json!({
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        })
    }
}

/// Parse the embedded catalogue once.
pub fn catalogue() -> &'static [ToolSpec] {
    static CATALOGUE: OnceLock<Vec<ToolSpec>> = OnceLock::new();
    CATALOGUE.get_or_init(|| {
        let raw: Vec<Value> = serde_json::from_str(TOOLS_JSON).unwrap_or_default();
        raw.iter().filter_map(ToolSpec::from_value).collect()
    })
}

pub fn catalogue_json() -> Value {
    Value::Array(catalogue().iter().map(|t| t.to_value()).collect())
}

pub fn find_tool(name: &str) -> Option<&'static ToolSpec> {
    let normalized = normalize_tool_name(name);
    catalogue().iter().find(|t| t.name == normalized)
}

/// Lower-case a tool name and accept dashes as word separators, matching how
/// clients name tools across JSON-RPC and HTTP.
pub fn normalize_tool_name(name: &str) -> String {
    name.trim().to_ascii_lowercase().replace('-', "_")
}

/// The outcome of one tool call, shaped like the HTTP response body.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolCallOutcome {
    pub ok: bool,
    pub tool: String,
    pub result: Value,
    pub error: Option<String>,
    pub error_code: Option<String>,
}

impl ToolCallOutcome {
    pub fn success(tool: &str, result: Value) -> Self {
        Self {
            ok: true,
            tool: tool.to_string(),
            result,
            error: None,
            error_code: None,
        }
    }

    pub fn failure(tool: &str, error_code: &str, message: impl Into<String>) -> Self {
        let message = message.into();
        Self {
            ok: false,
            tool: tool.to_string(),
            result: json!({"ok": false, "tool": tool, "error": message, "error_code": error_code}),
            error: Some(message),
            error_code: Some(error_code.to_string()),
        }
    }

    /// Build an outcome from a tool result object that carries its own `ok`
    /// flag, extracting `error` / `error_code` for the envelope.
    pub fn from_result(tool: &str, result: Value) -> Self {
        let ok = result.get("ok").and_then(|v| v.as_bool()).unwrap_or(false);
        let (error, error_code) = if ok {
            (None, None)
        } else {
            let message = result
                .get("error")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
                .or_else(|| result.get("error").map(|v| v.to_string()))
                .unwrap_or_else(|| "Tool call failed".to_string());
            let code = result
                .get("error_code")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
                .unwrap_or_else(|| "tool_error".to_string());
            (Some(message), Some(code))
        };
        let name = result
            .get("tool")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string())
            .unwrap_or_else(|| tool.to_string());
        Self {
            ok,
            tool: name,
            result,
            error,
            error_code,
        }
    }

    /// Envelope returned by `POST /api/tools/call` (HTTP 200 even for tool
    /// errors; `ok` and `error_code` tell the client what happened).
    pub fn to_http_json(&self) -> Value {
        json!({
            "ok": self.ok,
            "result": self.result,
            "tool": self.tool,
            "error": self.error,
            "error_code": self.error_code,
        })
    }
}

/// Something that executes tools (the JavaScript engine, or the MCP
/// registry). Implementations must be safe to share between request threads.
pub trait ToolHost: Send + Sync {
    fn list_tools(&self) -> Vec<ToolSpec> {
        catalogue().to_vec()
    }

    fn call_tool(&self, name: &str, arguments: &Value) -> ToolCallOutcome;
}

/// Default host: lists the catalogue and reports calls as unavailable.
pub struct CatalogueHost;

impl ToolHost for CatalogueHost {
    fn call_tool(&self, name: &str, _arguments: &Value) -> ToolCallOutcome {
        let normalized = normalize_tool_name(name);
        if find_tool(&normalized).is_none() {
            return ToolCallOutcome::failure(
                &normalized,
                "unknown_tool",
                format!("Unknown tool '{name}'"),
            );
        }
        ToolCallOutcome::failure(
            &normalized,
            "tool_unavailable",
            format!(
                "Tool '{normalized}' is not available: this server was started without the maths engine"
            ),
        )
    }
}

/// Validate and normalise a `POST /api/tools/call` body. Returns
/// `(name, arguments)` or an error message for a 400 response.
pub fn parse_call_body(body: &Value) -> Result<(String, Value), (String, &'static str)> {
    let map = match body.as_object() {
        Some(map) => map,
        None => return Err(("Request body must be a JSON object".into(), "invalid_body")),
    };
    let name = match map.get("name").and_then(|v| v.as_str()) {
        Some(name) if !name.trim().is_empty() => name.trim().to_string(),
        _ => return Err(("Missing 'name'".into(), "missing_name")),
    };
    let arguments = map
        .get("arguments")
        .or_else(|| map.get("args"))
        .cloned()
        .unwrap_or_else(|| json!({}));
    let arguments = if arguments.is_null() { json!({}) } else { arguments };
    if !arguments.is_object() {
        return Err(("Tool arguments must be a JSON object".into(), "invalid_arguments"));
    }
    Ok((name, arguments))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalogue_has_43_tools_with_schemas() {
        let tools = catalogue();
        assert_eq!(tools.len(), 43);
        for tool in tools {
            assert!(!tool.name.is_empty());
            assert!(!tool.description.is_empty());
            assert_eq!(tool.input_schema["type"], "object");
        }
        let names: Vec<&str> = tools.iter().map(|t| t.name.as_str()).collect();
        for expected in [
            "solve_equation",
            "render_equation",
            "balance_chemical_equation",
            "predict_products",
            "equilibrium",
            "calculate",
        ] {
            assert!(names.contains(&expected), "missing {expected}");
        }
    }

    #[test]
    fn names_are_normalised() {
        assert_eq!(normalize_tool_name(" Solve-Equation "), "solve_equation");
        assert!(find_tool("solve-equation").is_some());
        assert!(find_tool("nope").is_none());
    }

    #[test]
    fn catalogue_host_reports_structured_errors() {
        let host = CatalogueHost;
        let unknown = host.call_tool("nope", &json!({}));
        assert!(!unknown.ok);
        assert_eq!(unknown.error_code.as_deref(), Some("unknown_tool"));
        let known = host.call_tool("solve_equation", &json!({"equation": "x+1=0"}));
        assert!(!known.ok);
        assert_eq!(known.error_code.as_deref(), Some("tool_unavailable"));
        let envelope = known.to_http_json();
        assert_eq!(envelope["ok"], false);
        assert_eq!(envelope["error_code"], "tool_unavailable");
        assert_eq!(envelope["tool"], "solve_equation");
        assert_eq!(envelope["result"]["ok"], false);
    }

    #[test]
    fn outcome_from_result_extracts_envelope() {
        let ok = ToolCallOutcome::from_result(
            "render_equation",
            json!({"ok": true, "tool": "render_equation", "svg": "<svg/>"}),
        );
        assert!(ok.ok);
        assert!(ok.error.is_none());
        let bad = ToolCallOutcome::from_result(
            "solve_equation",
            json!({"ok": false, "error": "parse error", "error_code": "parse_error"}),
        );
        assert!(!bad.ok);
        assert_eq!(bad.error.as_deref(), Some("parse error"));
        assert_eq!(bad.error_code.as_deref(), Some("parse_error"));
    }

    #[test]
    fn call_body_parsing() {
        let (name, args) = parse_call_body(&json!({"name": "solve_equation", "arguments": {"equation": "x=1"}})).unwrap();
        assert_eq!(name, "solve_equation");
        assert_eq!(args["equation"], "x=1");
        let (_, args) = parse_call_body(&json!({"name": "x", "args": {"a": 1}})).unwrap();
        assert_eq!(args["a"], 1);
        assert_eq!(parse_call_body(&json!({})).unwrap_err().1, "missing_name");
        assert_eq!(parse_call_body(&json!({"name": "x", "arguments": []})).unwrap_err().1, "invalid_arguments");
        assert_eq!(parse_call_body(&json!([])).unwrap_err().1, "invalid_body");
    }
}
