//! Stdio framing: newline-delimited and Content-Length framed JSON-RPC.

use formularly_mcp::server;
use formularly_mcp::stdio::{serve_stdio, Framing};
use serde_json::{json, Value};
use std::io::Cursor;

fn run(input: &str) -> Vec<String> {
    let server = server();
    let mut output = Vec::new();
    serve_stdio(&server, Cursor::new(input.as_bytes().to_vec()), &mut output).unwrap();
    String::from_utf8(output).unwrap().lines().map(|l| l.to_string()).filter(|l| !l.trim().is_empty()).collect()
}

#[test]
fn newline_framed_session() {
    let input = format!(
        "{}\n{}\n{}\n{}\n",
        json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
        json!({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json!({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "convert_units", "arguments": {"query": "1 km to m"}}}),
    );
    let lines = run(&input);
    assert_eq!(lines.len(), 3, "notification must not produce output");
    let first: Value = serde_json::from_str(&lines[0]).unwrap();
    assert_eq!(first["result"]["serverInfo"]["name"], "formularly-mcp");
    let second: Value = serde_json::from_str(&lines[1]).unwrap();
    assert_eq!(second["result"]["tools"].as_array().unwrap().len(), 43);
    let third: Value = serde_json::from_str(&lines[2]).unwrap();
    assert!((third["result"]["structuredContent"]["result"].as_f64().unwrap() - 1000.0).abs() < 1e-9);
}

#[test]
fn content_length_framed_messages() {
    let request = json!({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "calculate", "arguments": {"expression": "2^10"}}});
    let body = request.to_string();
    let input = format!("Content-Length: {}\r\n\r\n{}", body.len(), body);
    let server = server();
    let mut output = Vec::new();
    serve_stdio(&server, Cursor::new(input.into_bytes()), &mut output).unwrap();
    let text = String::from_utf8(output).unwrap();
    let (headers, payload) = text.split_once("\r\n\r\n").expect("framed response");
    assert!(headers.to_ascii_lowercase().starts_with("content-length:"));
    let declared: usize = headers.split(':').nth(1).unwrap().trim().parse().unwrap();
    assert_eq!(declared, payload.len());
    let resp: Value = serde_json::from_str(payload).unwrap();
    assert_eq!(resp["result"]["structuredContent"]["result"], "1024");
}

#[test]
fn parse_errors_are_reported_and_session_continues() {
    let input = format!(
        "not json\n{}\n",
        json!({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    );
    let lines = run(&input);
    assert_eq!(lines.len(), 2);
    let err: Value = serde_json::from_str(&lines[0]).unwrap();
    assert_eq!(err["error"]["code"], -32700);
    assert_eq!(err["id"], Value::Null);
    let ok: Value = serde_json::from_str(&lines[1]).unwrap();
    assert_eq!(ok["result"], json!({}));
}

#[test]
fn blank_lines_are_skipped() {
    let input = format!("\n\n{}\n\n", json!({"jsonrpc": "2.0", "id": 1, "method": "ping"}));
    let lines = run(&input);
    assert_eq!(lines.len(), 1);
}

#[test]
fn write_response_shapes() {
    let mut out = Vec::new();
    let value = json!({"jsonrpc": "2.0", "id": 1, "result": {}});
    formularly_mcp::stdio::write_response(&mut out, &value, Framing::Newline).unwrap();
    assert!(out.ends_with(b"\n"));
    let mut out2 = Vec::new();
    formularly_mcp::stdio::write_response(&mut out2, &Value::Null, Framing::Newline).unwrap();
    assert!(out2.is_empty());
}
