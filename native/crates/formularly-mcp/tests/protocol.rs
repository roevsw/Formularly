//! JSON-RPC 2.0 / MCP protocol behaviour.

use formularly_mcp::protocol::{DEFAULT_PROTOCOL, SUPPORTED_PROTOCOLS};
use formularly_mcp::server;
use serde_json::{json, Value};

fn call(msg: Value) -> Option<Value> {
    server().handle_message(&msg)
}

#[test]
fn initialize_reports_protocol_capabilities_and_server_info() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})).unwrap();
    let result = &resp["result"];
    assert_eq!(result["protocolVersion"], "2025-06-18");
    assert_eq!(result["serverInfo"]["name"], "formularly-mcp");
    assert_eq!(result["serverInfo"]["version"], formularly_core::PRODUCT_VERSION);
    assert!(result["capabilities"]["tools"].is_object());
    assert!(result["capabilities"]["resources"].is_object());
    assert!(result["capabilities"]["prompts"].is_object());
    assert_eq!(result["capabilities"]["tools"]["listChanged"], false);
    let instructions = result["instructions"].as_str().unwrap();
    assert!(instructions.contains("calculator"));
    assert!(instructions.contains("chemistry"));
}

#[test]
fn initialize_negotiates_protocol_versions() {
    for version in SUPPORTED_PROTOCOLS {
        let resp = call(json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": version}})).unwrap();
        assert_eq!(resp["result"]["protocolVersion"], *version);
    }
    let resp = call(json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})).unwrap();
    assert_eq!(resp["result"]["protocolVersion"], DEFAULT_PROTOCOL);
    let resp = call(json!({"jsonrpc": "2.0", "id": 1, "method": "initialize"})).unwrap();
    assert_eq!(resp["result"]["protocolVersion"], DEFAULT_PROTOCOL);
}

#[test]
fn notifications_get_no_response() {
    assert!(call(json!({"jsonrpc": "2.0", "method": "notifications/initialized"})).is_none());
    assert!(call(json!({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})).is_none());
    assert!(call(json!({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "calculate", "arguments": {"expression": "1+1"}}})).is_none());
    assert!(call(json!({"jsonrpc": "2.0", "method": "ping"})).is_none());
}

#[test]
fn ping_returns_empty_object() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 7, "method": "ping"})).unwrap();
    assert_eq!(resp["id"], 7);
    assert_eq!(resp["result"], json!({}));
}

#[test]
fn tools_list_has_all_43_definitions() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})).unwrap();
    let tools = resp["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 43);
    let expected = [
        "solve_equation", "simplify_expression", "expand_expression", "factor_expression", "differentiate",
        "integrate", "latex_to_equation", "equation_to_latex", "natural_language_to_equation",
        "equation_to_natural_language", "handwriting_to_equation", "check_equation", "balance_chemical_equation",
        "suggest_next_step", "graph_equation", "convert_units", "matrix_operations", "ocr_equation", "limit",
        "series", "render_equation", "search_symbols", "validate_equation", "normalize_equation",
        "convert_equation_format", "list_handwriting_providers", "calculate", "base_convert",
        "physical_constants", "molar_mass", "percent_composition", "empirical_formula", "predict_products",
        "stoichiometry", "ph", "gas_law", "oxidation_states", "solution", "net_ionic_equation",
        "electrochemistry", "element_info", "thermochemistry", "equilibrium",
    ];
    let names: Vec<&str> = tools.iter().map(|t| t["name"].as_str().unwrap()).collect();
    assert_eq!(names, expected);
    for tool in tools {
        assert!(tool["description"].as_str().map(|d| !d.is_empty()).unwrap_or(false));
        assert_eq!(tool["inputSchema"]["type"], "object");
        assert!(tool["inputSchema"]["properties"].is_object());
    }
}

#[test]
fn tools_call_returns_mcp_envelope() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "solve_equation", "arguments": {"equation": "x^2-1=0"}}})).unwrap();
    assert_eq!(resp["id"], 3);
    let result = &resp["result"];
    assert_eq!(result["isError"], false);
    let structured = &result["structuredContent"];
    assert_eq!(structured["ok"], true);
    assert_eq!(structured["tool"], "solve_equation");
    let solutions: Vec<&str> = structured["solutions"].as_array().unwrap().iter().map(|v| v.as_str().unwrap()).collect();
    assert_eq!(solutions, vec!["-1", "1"]);
    let content = result["content"].as_array().unwrap();
    assert_eq!(content[0]["type"], "text");
    let text: Value = serde_json::from_str(content[0]["text"].as_str().unwrap()).unwrap();
    assert_eq!(text["solutions"], structured["solutions"]);
}

#[test]
fn tools_call_accepts_name_prefix() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "math:calculate", "arguments": {"expression": "6*7"}}})).unwrap();
    assert_eq!(resp["result"]["structuredContent"]["result"], "42");
    assert_eq!(resp["result"]["structuredContent"]["tool"], "calculate");
}

#[test]
fn tools_call_errors_use_jsonrpc_codes() {
    let unknown = call(json!({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nope", "arguments": {}}})).unwrap();
    assert_eq!(unknown["error"]["code"], -32602);
    assert!(unknown["error"]["message"].as_str().unwrap().contains("Unknown tool"));
    let missing = call(json!({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"arguments": {}}})).unwrap();
    assert_eq!(missing["error"]["code"], -32602);
    let bad_args = call(json!({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "calculate", "arguments": [1, 2]}})).unwrap();
    assert_eq!(bad_args["error"]["code"], -32602);
    assert!(bad_args["error"]["message"].as_str().unwrap().contains("arguments"));
}

#[test]
fn tool_failures_are_is_error_results() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
        "params": {"name": "molar_mass", "arguments": {"formula": "Qq2"}}})).unwrap();
    let result = &resp["result"];
    assert_eq!(result["isError"], true);
    assert_eq!(result["structuredContent"]["ok"], false);
    assert_eq!(result["structuredContent"]["error"]["code"], "unknown_element");
    let text: Value = serde_json::from_str(result["content"][0]["text"].as_str().unwrap()).unwrap();
    assert_eq!(text["error"]["code"], "unknown_element");
}

#[test]
fn graph_equation_returns_resource_block() {
    let resp = call(json!({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
        "params": {"name": "graph_equation", "arguments": {"equation": "x^2"}}})).unwrap();
    let content = resp["result"]["content"].as_array().unwrap();
    let types: Vec<&str> = content.iter().map(|b| b["type"].as_str().unwrap()).collect();
    assert!(types.contains(&"resource"));
    let resource = content.iter().find(|b| b["type"] == "resource").unwrap();
    let uri = resource["resource"]["uri"].as_str().unwrap();
    assert!(uri.starts_with("eqgraph://graph/"));
    assert!(uri.ends_with(".svg"));
    assert_eq!(resource["resource"]["mimeType"], "image/svg+xml");
    assert!(resource["resource"]["text"].as_str().unwrap().contains("<svg"));
    // The summary text block omits the raw SVG.
    let summary: Value = serde_json::from_str(content[0]["text"].as_str().unwrap()).unwrap();
    assert!(summary.get("svg").is_none());
    assert_eq!(resp["result"]["isError"], false);
}

#[test]
fn batches_are_handled() {
    let batch = json!([
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "calculate", "arguments": {"expression": "1+1"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "calculate", "arguments": {"expression": "2+2"}}},
    ]);
    let resp = call(batch).unwrap();
    let items = resp.as_array().unwrap();
    assert_eq!(items.len(), 2);
    assert_eq!(items[0]["result"]["structuredContent"]["result"], "2");
    assert_eq!(items[1]["result"]["structuredContent"]["result"], "4");
    let empty = call(json!([])).unwrap();
    assert_eq!(empty["error"]["code"], -32600);
    let notifications_only = call(json!([{"jsonrpc": "2.0", "method": "notifications/initialized"}]));
    assert!(notifications_only.is_none());
}

#[test]
fn protocol_errors() {
    let unknown_method = call(json!({"jsonrpc": "2.0", "id": 1, "method": "does/not/exist"})).unwrap();
    assert_eq!(unknown_method["error"]["code"], -32601);
    let bad_version = call(json!({"jsonrpc": "1.0", "id": 2, "method": "ping"})).unwrap();
    assert_eq!(bad_version["error"]["code"], -32600);
    let bad_params = call(json!({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": [1]})).unwrap();
    assert_eq!(bad_params["error"]["code"], -32602);
    let non_object = call(json!("hello")).unwrap();
    assert_eq!(non_object["error"]["code"], -32600);
    let parse = server().handle_json("{not json").unwrap();
    let parsed: Value = serde_json::from_str(&parse).unwrap();
    assert_eq!(parsed["error"]["code"], -32700);
}

#[test]
fn resources_and_prompts() {
    let list = call(json!({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})).unwrap();
    assert_eq!(list["result"]["resources"], json!([]));
    let read = call(json!({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "eqgraph://graph/x.svg"}})).unwrap();
    assert_eq!(read["error"]["code"], -32002);
    let prompts = call(json!({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"})).unwrap();
    assert_eq!(prompts["result"]["prompts"], json!([]));
    let get = call(json!({"jsonrpc": "2.0", "id": 4, "method": "prompts/get", "params": {"name": "missing"}})).unwrap();
    assert_eq!(get["error"]["code"], -32602);

    let custom = formularly_mcp::McpServer::new(formularly_mcp::native_engine())
        .with_resource("formularly://about", "About", "text/plain", "Formularly")
        .with_prompt(json!({"name": "explain", "description": "Explain an equation", "messages": []}));
    let list = custom.handle_message(&json!({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})).unwrap();
    assert_eq!(list["result"]["resources"].as_array().unwrap().len(), 1);
    let read = custom.handle_message(&json!({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "formularly://about"}})).unwrap();
    assert_eq!(read["result"]["contents"][0]["text"], "Formularly");
    let prompts = custom.handle_message(&json!({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"})).unwrap();
    assert_eq!(prompts["result"]["prompts"].as_array().unwrap().len(), 1);
    let get = custom.handle_message(&json!({"jsonrpc": "2.0", "id": 4, "method": "prompts/get", "params": {"name": "explain"}})).unwrap();
    assert_eq!(get["result"]["description"], "Explain an equation");
}
