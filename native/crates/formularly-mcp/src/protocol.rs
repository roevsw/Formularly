//! JSON-RPC 2.0 / Model Context Protocol message handling.
//!
//! [`McpServer::handle_message`] accepts one JSON value (a request, a
//! notification or a batch) and returns the response value, or `None` when no
//! response is due (notifications). It is transport independent: the stdio and
//! HTTP modules only move bytes in and out.

use crate::engine::ToolEngine;
use crate::tools::{self, mcp_call_tool, tool_names};
use serde_json::{json, Map, Value};
use std::sync::Arc;

pub const SERVER_NAME: &str = "formularly-mcp";
/// Protocol revision answered when the client does not request a supported one.
pub const DEFAULT_PROTOCOL: &str = "2025-06-18";
pub const SUPPORTED_PROTOCOLS: &[&str] = &["2025-06-18", "2025-03-26", "2024-11-05", "2024-10-07"];

/// Capabilities and usage hints returned from `initialize`.
pub const INSTRUCTIONS: &str = "Tools for a WYSIWYG math/chemistry equation editor: solve/check/simplify/expand/factor, \
differentiate/integrate with steps, LaTeX↔AST/MathML/OpenMath, natural language, handwriting/OCR, \
chemical equation balancing and product prediction, molar mass, stoichiometry, pH, gas laws, \
oxidation states, electrochemistry, exact calculator arithmetic, graphing, unit conversion, \
matrix operations and rendering.";

/// Result of one JSON-RPC call.
#[derive(Clone)]
pub struct McpServer {
    engine: Arc<dyn ToolEngine>,
    resources: Vec<Value>,
    prompts: Vec<Value>,
}

impl McpServer {
    pub fn new(engine: Arc<dyn ToolEngine>) -> Self {
        McpServer { engine, resources: Vec::new(), prompts: Vec::new() }
    }

    pub fn engine(&self) -> &Arc<dyn ToolEngine> {
        &self.engine
    }

    /// Register a static resource served by `resources/read`.
    pub fn with_resource(mut self, uri: &str, name: &str, mime_type: &str, text: &str) -> Self {
        self.resources.push(json!({
            "uri": uri, "name": name, "mimeType": mime_type,
            "text": text,
        }));
        self
    }

    /// Register a prompt served by `prompts/get`.
    pub fn with_prompt(mut self, prompt: Value) -> Self {
        self.prompts.push(prompt);
        self
    }

    pub fn handle_json(&self, text: &str) -> Option<String> {
        let msg: Value = match serde_json::from_str(text) {
            Ok(v) => v,
            Err(err) => {
                let resp = error_response(Value::Null, -32700, &format!("Parse error: {err}"), None);
                return Some(resp.to_string());
            }
        };
        self.handle_message(&msg).map(|v| v.to_string())
    }

    pub fn handle_message(&self, msg: &Value) -> Option<Value> {
        if let Value::Array(items) = msg {
            if items.is_empty() {
                return Some(error_response(Value::Null, -32600, "Invalid Request: empty batch", None));
            }
            let mut out = Vec::new();
            for item in items {
                if let Some(resp) = self.handle_message(item) {
                    out.push(resp);
                }
            }
            return if out.is_empty() { None } else { Some(Value::Array(out)) };
        }
        let obj = match msg {
            Value::Object(obj) => obj,
            _ => return Some(error_response(Value::Null, -32600, "Invalid Request", None)),
        };
        let is_notification = !obj.contains_key("id");
        let req_id = obj.get("id").cloned().unwrap_or(Value::Null);
        let method = match obj.get("method").and_then(Value::as_str) {
            Some(m) if obj.get("jsonrpc").and_then(Value::as_str) == Some("2.0") => m,
            _ => {
                return if is_notification {
                    None
                } else {
                    Some(error_response(req_id, -32600, "Invalid Request", None))
                };
            }
        };
        let params: &Map<String, Value> = match obj.get("params") {
            None | Some(Value::Null) => empty_map(),
            Some(Value::Object(map)) => map,
            Some(_) => {
                return if is_notification {
                    None
                } else {
                    Some(error_response(req_id, -32602, "Invalid params", None))
                };
            }
        };
        if method.starts_with("notifications/") {
            return None;
        }
        let result = match method {
            "initialize" => Some(self.initialize(params)),
            "ping" => Some(json!({})),
            "tools/list" => Some(json!({"tools": tools::tools_list()})),
            "tools/call" => match self.tools_call(params) {
                Ok(result) => Some(result),
                Err((code, message)) => {
                    return if is_notification {
                        None
                    } else {
                        Some(error_response(req_id, code, &message, None))
                    };
                }
            },
            "resources/list" => Some(json!({"resources": self.resources})),
            "resources/read" => match self.resources_read(params) {
                Ok(result) => Some(result),
                Err((code, message)) => {
                    return if is_notification { None } else { Some(error_response(req_id, code, &message, None)) };
                }
            },
            "prompts/list" => Some(json!({"prompts": self.prompts})),
            "prompts/get" => match self.prompts_get(params) {
                Ok(result) => Some(result),
                Err((code, message)) => {
                    return if is_notification { None } else { Some(error_response(req_id, code, &message, None)) };
                }
            },
            other => {
                return if is_notification {
                    None
                } else {
                    Some(error_response(req_id, -32601, &format!("Method not found: {other}"), None))
                };
            }
        };
        if is_notification {
            return None;
        }
        Some(ok_response(req_id, result.unwrap_or(Value::Null)))
    }

    fn initialize(&self, params: &Map<String, Value>) -> Value {
        let requested = params.get("protocolVersion").and_then(Value::as_str).unwrap_or("");
        let protocol = if SUPPORTED_PROTOCOLS.contains(&requested) { requested } else { DEFAULT_PROTOCOL };
        json!({
            "protocolVersion": protocol,
            "capabilities": {
                "tools": {"listChanged": false},
                "resources": {"listChanged": false},
                "prompts": {"listChanged": false},
            },
            "serverInfo": {"name": SERVER_NAME, "version": crate::server_version()},
            "instructions": INSTRUCTIONS,
        })
    }

    fn tools_call(&self, params: &Map<String, Value>) -> Result<Value, (i64, String)> {
        let name = match params.get("name").and_then(Value::as_str) {
            Some(n) if !n.trim().is_empty() => n,
            _ => return Err((-32602, "Invalid params: 'name' is required".into())),
        };
        let arguments = match params.get("arguments") {
            None | Some(Value::Null) => Value::Object(Map::new()),
            Some(Value::Object(map)) => Value::Object(map.clone()),
            Some(_) => return Err((-32602, "Invalid params: 'arguments' must be an object".into())),
        };
        let canonical = tools::normalize_tool_name(name);
        if !tool_names().iter().any(|n| *n == canonical) {
            return Err((-32602, format!("Unknown tool: {name}")));
        }
        Ok(mcp_call_tool(self.engine.as_ref(), &canonical, Some(&arguments)))
    }

    fn resources_read(&self, params: &Map<String, Value>) -> Result<Value, (i64, String)> {
        let uri = params.get("uri").and_then(Value::as_str).unwrap_or("");
        if let Some(res) = self.resources.iter().find(|r| r.get("uri").and_then(Value::as_str) == Some(uri)) {
            let mut contents = Map::new();
            contents.insert("uri".into(), json!(uri));
            if let Some(mime) = res.get("mimeType") {
                contents.insert("mimeType".into(), mime.clone());
            }
            if let Some(text) = res.get("text") {
                contents.insert("text".into(), text.clone());
            }
            return Ok(json!({"contents": [Value::Object(contents)]}));
        }
        Err((-32002, "Resource not found".into()))
    }

    fn prompts_get(&self, params: &Map<String, Value>) -> Result<Value, (i64, String)> {
        let name = params.get("name").and_then(Value::as_str).unwrap_or("");
        match self.prompts.iter().find(|p| p.get("name").and_then(Value::as_str) == Some(name)) {
            Some(prompt) => Ok(json!({
                "description": prompt.get("description").cloned().unwrap_or(Value::Null),
                "messages": prompt.get("messages").cloned().unwrap_or_else(|| json!([])),
            })),
            None => Err((-32602, format!("Unknown prompt: {name}"))),
        }
    }
}

fn empty_map() -> &'static Map<String, Value> {
    static EMPTY: std::sync::OnceLock<Map<String, Value>> = std::sync::OnceLock::new();
    EMPTY.get_or_init(Map::new)
}

pub fn ok_response(id: Value, result: Value) -> Value {
    json!({"jsonrpc": "2.0", "id": id, "result": result})
}

pub fn error_response(id: Value, code: i64, message: &str, data: Option<Value>) -> Value {
    let mut error = Map::new();
    error.insert("code".into(), json!(code));
    error.insert("message".into(), json!(message));
    if let Some(data) = data {
        error.insert("data".into(), data);
    }
    json!({"jsonrpc": "2.0", "id": id, "error": Value::Object(error)})
}
