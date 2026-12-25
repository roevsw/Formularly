//! HTTP transport: in-process routing and a real listening socket.

use formularly_mcp::http::{handle_http_request, McpHttpServer, MAX_BODY};
use formularly_mcp::server;
use serde_json::{json, Value};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::time::Duration;

#[test]
fn routes_in_process() {
    let srv = server();
    let health = handle_http_request(&srv, "GET", "/health", b"");
    assert_eq!(health.status, 200);
    let body: Value = serde_json::from_str(&health.text()).unwrap();
    assert_eq!(body["ok"], true);
    assert_eq!(body["server"], "formularly-mcp");
    assert_eq!(body["tools"], 43);
    assert_eq!(body["version"], formularly_core::PRODUCT_VERSION);
    assert_eq!(body["protocol"], "2025-06-18");

    let tools = handle_http_request(&srv, "GET", "/tools?x=1", b"");
    assert_eq!(tools.status, 200);
    let body: Value = serde_json::from_str(&tools.text()).unwrap();
    assert_eq!(body["tools"].as_array().unwrap().len(), 43);
    let api_tools = handle_http_request(&srv, "GET", "/api/tools", b"");
    assert_eq!(api_tools.status, 200);

    let info = handle_http_request(&srv, "GET", "/mcp", b"");
    assert_eq!(info.status, 200);
    let body: Value = serde_json::from_str(&info.text()).unwrap();
    assert_eq!(body["transport"], "http-json-rpc");

    let missing = handle_http_request(&srv, "GET", "/nope", b"");
    assert_eq!(missing.status, 404);

    let options = handle_http_request(&srv, "OPTIONS", "/mcp", b"");
    assert_eq!(options.status, 204);
    assert!(options.body.is_empty());

    let put = handle_http_request(&srv, "PUT", "/mcp", b"");
    assert_eq!(put.status, 405);

    let post_404 = handle_http_request(&srv, "POST", "/other", b"{}");
    assert_eq!(post_404.status, 404);

    let call = json!({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "balance_chemical_equation", "arguments": {"equation": "H2 + O2 -> H2O"}}});
    let resp = handle_http_request(&srv, "POST", "/mcp", call.to_string().as_bytes());
    assert_eq!(resp.status, 200);
    let body: Value = serde_json::from_str(&resp.text()).unwrap();
    assert_eq!(body["result"]["structuredContent"]["equation"], "2H2 + O2 -> 2H2O");
    assert_eq!(body["result"]["isError"], false);

    // Notifications are acknowledged with 202 and an empty body.
    let note = json!({"jsonrpc": "2.0", "method": "notifications/initialized"});
    let resp = handle_http_request(&srv, "POST", "/mcp", note.to_string().as_bytes());
    assert_eq!(resp.status, 202);
    assert!(resp.body.is_empty());

    // Parse errors come back as JSON-RPC errors with HTTP 200.
    let resp = handle_http_request(&srv, "POST", "/rpc", b"{oops");
    assert_eq!(resp.status, 200);
    let body: Value = serde_json::from_str(&resp.text()).unwrap();
    assert_eq!(body["error"]["code"], -32700);

    // Body cap.
    let big = vec![b' '; MAX_BODY + 1];
    let resp = handle_http_request(&srv, "POST", "/mcp", &big);
    assert_eq!(resp.status, 413);
    let body: Value = serde_json::from_str(&resp.text()).unwrap();
    assert_eq!(body["error"], "request_too_large");
}

fn http_roundtrip(port: u16, request: &str) -> String {
    let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect");
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    stream.write_all(request.as_bytes()).unwrap();
    stream.flush().unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    response
}

#[test]
fn socket_server_serves_health_and_tools() {
    let srv = Arc::new(server());
    let http = Arc::new(McpHttpServer::bind_host("127.0.0.1", 0, Arc::clone(&srv)).expect("bind"));
    let port = http.port();
    assert!(port > 0);
    let runner = Arc::clone(&http);
    let handle = std::thread::spawn(move || {
        let _ = runner.serve();
    });
    // Health over a raw socket.
    let response = http_roundtrip(
        port,
        &format!("GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n\r\n"),
    );
    assert!(response.starts_with("HTTP/1.1 200 OK"), "{response}");
    assert!(!response.contains("Access-Control-Allow-Origin: *"));
    let body = response.split("\r\n\r\n").nth(1).unwrap();
    let parsed: Value = serde_json::from_str(body).unwrap();
    assert_eq!(parsed["ok"], true);
    assert_eq!(parsed["tools"], 43);

    // POST /mcp over a raw socket.
    let payload = json!({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
        "params": {"name": "molar_mass", "arguments": {"formula": "H2O"}}}).to_string();
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        payload.len(),
        payload
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 200 OK"), "{response}");
    let body = response.split("\r\n\r\n").nth(1).unwrap();
    let parsed: Value = serde_json::from_str(body).unwrap();
    assert_eq!(parsed["result"]["structuredContent"]["formatted"], "18.015 g/mol");

    // 413 for an oversized body.
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        MAX_BODY + 10
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 413"), "{response}");

    // Own-page check: foreign Origin, foreign Host and missing Origin are
    // refused; same-origin POST passes.
    let body = "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\"}";
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: https://evil.example\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(), body
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 403"), "{response}");
    assert!(response.contains("forbidden_origin"), "{response}");

    let request = format!(
        "GET /tools HTTP/1.1\r\nHost: evil.example\r\nOrigin: http://127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 403"), "{response}");
    assert!(response.contains("host_not_allowed"), "{response}");

    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(), body
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 403"), "{response}");
    assert!(response.contains("forbidden_origin"), "{response}");

    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(), body
    );
    let response = http_roundtrip(port, &request);
    assert!(response.starts_with("HTTP/1.1 200"), "{response}");

    http.shutdown();
    handle.join().unwrap();
}
