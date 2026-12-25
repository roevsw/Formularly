//! End-to-end HTTP tests for health, tools, export, static files and caching.

mod common;

use common::{body_text, get, json, plain_request, post_json, request, MockExport, MockTools, TestEnv};
use formularly_server::http::Request;
use formularly_server::router::{RouteExtension, ServerState};
use formularly_server::{spawn_server, Response};
use serde_json::json;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::time::Duration;

#[test]
fn health_and_version_report_the_product_version() {
    let env = TestEnv::new("health");
    let server = spawn_server(
        env.builder()
            .tools(Arc::new(MockTools))
            .exporter(Arc::new(MockExport)),
    )
    .unwrap();
    let response = get(server.port(), "/api/health");
    assert_eq!(response.status, 200);
    let data = json(&response);
    assert_eq!(data["ok"], true);
    assert_eq!(data["name"], "Formularly");
    assert_eq!(data["version"], "0.4.1.0");
    assert_eq!(data["productVersion"], "0.4.1.0");
    assert_eq!(data["semver"], "0.4.1");
    assert_eq!(data["tools"], 43);
    assert_eq!(data["serviceWorkerCache"], "formularly-v0.4.1.0");
    assert_eq!(data["capabilities"]["docx"], true);
    assert_eq!(data["capabilities"]["js"], false);
    assert_eq!(response.headers.get("cache-control"), Some("no-store"));
    assert_eq!(response.headers.get("x-content-type-options"), Some("nosniff"));
    assert!(response.headers.get("content-type").unwrap().starts_with("application/json"));

    // `/health` is an alias.
    let alias = get(server.port(), "/health");
    assert_eq!(alias.status, 200);
    assert_eq!(json(&alias)["version"], "0.4.1.0");

    let version = get(server.port(), "/api/version");
    assert_eq!(version.status, 200);
    assert_eq!(json(&version)["serviceWorkerCache"], "formularly-v0.4.1.0");

    // Wrong methods are rejected with an Allow header.
    let post_health = post_json(server.port(), "/api/health", &json!({}));
    assert_eq!(post_health.status, 405);
    assert_eq!(post_health.headers.get("allow"), Some("GET, HEAD"));

    let unknown = get(server.port(), "/api/does-not-exist");
    assert_eq!(unknown.status, 404);
    assert_eq!(json(&unknown)["code"], "not_found");
    server.shutdown();
    env.cleanup();
}

#[test]
fn api_routes_require_formularly_own_page() {
    let env = TestEnv::new("own-page");
    let server = spawn_server(env.builder().tools(Arc::new(MockTools)).exporter(Arc::new(MockExport))).unwrap();
    let port = server.port();
    let host = format!("127.0.0.1:{port}");
    let origin = format!("http://127.0.0.1:{port}");
    let referer = format!("http://127.0.0.1:{port}/index.html");

    // Foreign Origin is refused on mutating and data-revealing routes.
    for (method, target, body) in [
        ("POST", "/api/export/svg", Some(b"{\"latex\":\"x^2\"}".as_slice())),
        ("POST", "/api/tools/call", Some(b"{\"name\":\"render_equation\"}".as_slice())),
        ("GET", "/api/presets", None),
        ("GET", "/api/tools", None),
        ("GET", "/api/version", None),
    ] {
        let mut headers: Vec<(&str, &str)> = vec![
            ("Host", host.as_str()),
            ("Origin", "https://evil.example"),
        ];
        if body.is_some() {
            headers.push(("Content-Type", "application/json"));
        }
        let response = plain_request(port, method, target, &headers, body);
        assert_eq!(response.status, 403, "{method} {target}");
        assert_eq!(json(&response)["code"], "forbidden_origin", "{method} {target}");
    }

    // Foreign Host and the wrong port are refused.
    for bad_host in ["evil.example".to_string(), "127.0.0.1:1".to_string()] {
        let response = plain_request(
            port,
            "GET",
            "/api/presets",
            &[("Host", bad_host.as_str()), ("Origin", origin.as_str())],
            None,
        );
        assert_eq!(response.status, 403, "Host {bad_host}");
        assert_eq!(json(&response)["code"], "host_not_allowed");
    }

    // Missing Origin without a same-origin signal or local-client marker.
    for (method, target, body) in [
        ("GET", "/api/presets", None),
        ("GET", "/api/tools", None),
        ("POST", "/api/export/svg", Some(b"{\"latex\":\"x^2\"}".as_slice())),
    ] {
        let mut headers: Vec<(&str, &str)> = vec![("Host", host.as_str())];
        if body.is_some() {
            headers.push(("Content-Type", "application/json"));
        }
        let response = plain_request(port, method, target, &headers, body);
        assert_eq!(response.status, 403, "{method} {target}");
        assert_eq!(json(&response)["code"], "forbidden_origin");
    }

    // Same-origin browser requests pass: POST with Origin; GET without Origin
    // with Referer / Sec-Fetch-Site.
    let response = plain_request(
        port,
        "POST",
        "/api/export/svg",
        &[
            ("Host", host.as_str()),
            ("Origin", origin.as_str()),
            ("Content-Type", "application/json"),
        ],
        Some(b"{\"latex\":\"x^2\"}"),
    );
    assert_eq!(response.status, 200);
    let response = plain_request(
        port,
        "GET",
        "/api/presets",
        &[
            ("Host", host.as_str()),
            ("Referer", referer.as_str()),
            ("Sec-Fetch-Site", "same-origin"),
        ],
        None,
    );
    assert_eq!(response.status, 200);
    let response = plain_request(
        port,
        "GET",
        "/api/tools",
        &[("Host", host.as_str()), ("Sec-Fetch-Site", "same-origin")],
        None,
    );
    assert_eq!(response.status, 200);

    // Explicit local client and instance bearer token still work.
    let response = plain_request(
        port,
        "GET",
        "/api/presets",
        &[("Host", host.as_str()), ("X-Formularly-Client", "local")],
        None,
    );
    assert_eq!(response.status, 200);

    server.shutdown();
    env.cleanup();
}

#[test]
fn tools_list_and_call() {
    let env = TestEnv::new("tools");
    let server = spawn_server(env.builder().tools(Arc::new(MockTools))).unwrap();
    let port = server.port();

    let list = get(port, "/api/tools");
    assert_eq!(list.status, 200);
    let data = json(&list);
    assert_eq!(data["ok"], true);
    let tools = data["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 43);
    let names: Vec<&str> = tools.iter().map(|t| t["name"].as_str().unwrap()).collect();
    assert!(names.contains(&"solve_equation"));
    assert!(names.contains(&"render_equation"));
    assert_eq!(tools[0]["inputSchema"]["type"], "object");

    // `/api/tools/list` is the same catalogue.
    let listed = json(&get(port, "/api/tools/list"));
    assert_eq!(listed["tools"].as_array().unwrap().len(), 43);

    // A successful call echoes the actual arguments.
    let render = post_json(
        port,
        "/api/tools/call",
        &json!({"name": "render_equation", "arguments": {"latex": "x^2", "color": "#ff0000"}}),
    );
    assert_eq!(render.status, 200);
    let envelope = json(&render);
    assert_eq!(envelope["ok"], true);
    assert_eq!(envelope["tool"], "render_equation");
    assert_eq!(envelope["result"]["svg"], "<svg data-latex=\"x^2\" data-color=\"#ff0000\"></svg>");
    assert!(envelope["error"].is_null());
    assert!(envelope["error_code"].is_null());

    // A tool-level failure is reported in the envelope with its code.
    let check = post_json(port, "/api/tools/call", &json!({"name": "check_equation", "arguments": {"equation": "x="}}));
    assert_eq!(check.status, 200);
    let envelope = json(&check);
    assert_eq!(envelope["ok"], false);
    assert_eq!(envelope["error"], "Could not parse equation");
    assert_eq!(envelope["error_code"], "parse_error");
    assert_eq!(envelope["result"]["ok"], false);

    // `args` is accepted as an alias of `arguments`.
    let solved = post_json(port, "/api/tools/call", &json!({"name": "solve_equation", "args": {"equation": "x^2-5x+6=0"}}));
    assert_eq!(json(&solved)["result"]["solutions"][0], "x = 2");

    // An unknown tool keeps HTTP 200 with a structured error.
    let unknown = post_json(port, "/api/tools/call", &json!({"name": "no_such_tool"}));
    assert_eq!(unknown.status, 200);
    assert_eq!(json(&unknown)["error_code"], "unknown_tool");

    // Request errors are 400.
    let missing = post_json(port, "/api/tools/call", &json!({}));
    assert_eq!(missing.status, 400);
    assert_eq!(json(&missing)["error"], "Missing 'name'");
    assert_eq!(json(&missing)["ok"], false);
    let bad_args = post_json(port, "/api/tools/call", &json!({"name": "solve_equation", "arguments": [1, 2]}));
    assert_eq!(bad_args.status, 400);
    assert_eq!(json(&bad_args)["code"], "invalid_arguments");
    let broken = request(
        port,
        "POST",
        "/api/tools/call",
        &[("Host", &format!("127.0.0.1:{port}")), ("Content-Type", "application/json")],
        Some(b"{not json"),
    );
    assert_eq!(broken.status, 400);
    assert_eq!(json(&broken)["code"], "invalid_json");

    // POST /api/tools is the legacy call route; GET /api/tools/call is 405.
    let legacy = post_json(port, "/api/tools", &json!({"name": "solve_equation", "arguments": {"equation": "x=1"}}));
    assert_eq!(legacy.status, 200);
    assert_eq!(json(&legacy)["ok"], true);
    assert_eq!(get(port, "/api/tools/call").status, 405);
    server.shutdown();
    env.cleanup();
}

#[test]
fn tool_calls_report_unavailable_without_a_backend() {
    let env = TestEnv::new("tools-none");
    let server = spawn_server(env.builder()).unwrap();
    let response = post_json(
        server.port(),
        "/api/tools/call",
        &json!({"name": "solve_equation", "arguments": {"equation": "x=1"}}),
    );
    assert_eq!(response.status, 200);
    let data = json(&response);
    assert_eq!(data["ok"], false);
    assert_eq!(data["error_code"], "tool_unavailable");
    assert!(data["error"].as_str().unwrap().contains("solve_equation"));
    server.shutdown();
    env.cleanup();
}

#[test]
fn export_documents_and_pictures() {
    let env = TestEnv::new("export");
    let server = spawn_server(env.builder().exporter(Arc::new(MockExport))).unwrap();
    let port = server.port();

    let docx = post_json(
        port,
        "/api/export/docx",
        &json!({"title": "My paper", "equations": [{"latex": "x^2"}, {"latex": "\\frac{1}{2}"}], "numbered": true}),
    );
    assert_eq!(docx.status, 200);
    assert_eq!(docx.headers.get("content-type"), Some("application/vnd.openxmlformats-officedocument.wordprocessingml.document"));
    assert_eq!(docx.headers.get("content-disposition"), Some("attachment; filename=\"My paper.docx\""));
    assert_eq!(body_text(&docx), "docx|My paper|2|x^2");
    let validation: serde_json::Value = serde_json::from_str(docx.headers.get("x-equation-validation").unwrap()).unwrap();
    assert_eq!(validation["valid"], true);
    assert_eq!(validation["count"], 2);
    assert_eq!(validation["numbered"], true);

    let pptx = post_json(port, "/api/export/pptx", &json!({"title": "Slides", "latex": "a+b"}));
    assert_eq!(pptx.status, 200);
    assert_eq!(pptx.headers.get("content-type"), Some("application/vnd.openxmlformats-officedocument.presentationml.presentation"));
    assert_eq!(body_text(&pptx), "pptx|Slides|1|a+b");

    let svg = post_json(port, "/api/export/svg", &json!({"latex": "x^2", "font_size": 30, "color": "#000000"}));
    assert_eq!(svg.status, 200);
    assert_eq!(svg.headers.get("content-type"), Some("image/svg+xml"));
    assert_eq!(body_text(&svg), "svg|x^2|30|#000000");

    let png = post_json(port, "/api/export/png", &json!({"latex": "x^2", "title": "eq 1"}));
    assert_eq!(png.status, 200);
    assert_eq!(png.headers.get("content-type"), Some("image/png"));
    assert_eq!(png.headers.get("content-disposition"), Some("attachment; filename=\"eq 1.png\""));

    // Backend error is passed through with its status and code.
    let failed = post_json(port, "/api/export/svg", &json!({"latex": "\\invalid"}));
    assert_eq!(failed.status, 422);
    assert_eq!(json(&failed)["code"], "render_failed");
    assert_eq!(json(&failed)["ok"], false);

    // Validation errors.
    assert_eq!(post_json(port, "/api/export/svg", &json!({})).status, 400);
    assert_eq!(post_json(port, "/api/export/docx", &json!({})).status, 400);
    assert_eq!(post_json(port, "/api/export/docx", &json!({"equations": []})).status, 400);
    assert_eq!(get(port, "/api/export/docx").status, 405);
    assert_eq!(post_json(port, "/api/export/odt", &json!({"latex": "x"})).status, 404);

    // Without a backend the route reports 503 instead of writing an empty file.
    let plain = spawn_server(env.builder()).unwrap();
    let unavailable = post_json(plain.port(), "/api/export/docx", &json!({"latex": "x"}));
    assert_eq!(unavailable.status, 503);
    assert_eq!(json(&unavailable)["code"], "export_unavailable");
    plain.shutdown();
    server.shutdown();
    env.cleanup();
}

#[test]
fn static_files_cache_headers_and_revalidation() {
    let env = TestEnv::new("static");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    let index = get(port, "/");
    assert_eq!(index.status, 200);
    assert!(index.headers.get("content-type").unwrap().starts_with("text/html"));
    assert_eq!(index.headers.get("cache-control"), Some("no-cache"));
    assert!(body_text(&index).contains("<title>Formularly</title>"));
    let etag = index.headers.get("etag").unwrap().to_string();
    assert!(etag.starts_with('"') && etag.ends_with('"'));
    let last_modified = index.headers.get("last-modified").unwrap().to_string();
    assert!(last_modified.ends_with(" GMT"));

    // ETag revalidation returns 304 without a body.
    let cached = request(
        port,
        "GET",
        "/",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-None-Match", &etag)],
        None,
    );
    assert_eq!(cached.status, 304);
    assert!(cached.body.is_empty());
    assert_eq!(cached.headers.get("etag"), Some(etag.as_str()));

    // Weak ETags and `*` also match.
    let weak = request(
        port,
        "GET",
        "/",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-None-Match", &format!("W/{etag}"))],
        None,
    );
    assert_eq!(weak.status, 304);
    let star = request(
        port,
        "GET",
        "/",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-None-Match", "*")],
        None,
    );
    assert_eq!(star.status, 304);
    // A stale ETag returns the full body again.
    let mismatch = request(
        port,
        "GET",
        "/",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-None-Match", "\"deadbeef-0\"")],
        None,
    );
    assert_eq!(mismatch.status, 200);
    assert!(!mismatch.body.is_empty());

    // If-Modified-Since in the future returns 304.
    let future = request(
        port,
        "GET",
        "/styles/main.css",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-Modified-Since", "Wed, 01 Jan 2031 00:00:00 GMT")],
        None,
    );
    assert_eq!(future.status, 304);
    let past = request(
        port,
        "GET",
        "/styles/main.css",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-Modified-Since", "Thu, 01 Jan 1970 00:00:00 GMT")],
        None,
    );
    assert_eq!(past.status, 200);
    assert_eq!(body_text(&past), "body { margin: 0; }\n");

    // HEAD returns headers without a body and the same content length.
    let head = request(port, "HEAD", "/js/app.js", &[("Host", &format!("127.0.0.1:{port}"))], None);
    assert_eq!(head.status, 200);
    assert!(head.body.is_empty());
    assert_eq!(head.headers.get("content-type"), Some("text/javascript; charset=utf-8"));
    assert!(head.headers.get("content-length").and_then(|v| v.parse::<usize>().ok()).unwrap() > 0);

    // `/app/` and `/office/` prefixes map into their directories.
    assert_eq!(body_text(&get(port, "/app/js/app.js")).contains("0.4.1.0"), true);
    assert_eq!(body_text(&get(port, "/office/shared/word-addin.js")), "window.FormularlyWordAddin = {};\n");
    assert_eq!(get(port, "/office/missing.js").status, 404);
    assert_eq!(get(port, "/missing.html").status, 404);

    // POST to a static path is 405.
    let post_static = request(port, "POST", "/index.html", &[("Host", &format!("127.0.0.1:{port}"))], Some(b"x"));
    assert_eq!(post_static.status, 405);
    assert_eq!(post_static.headers.get("allow"), Some("GET, HEAD"));
    server.shutdown();
    env.cleanup();
}

trait BuilderHelper {
    fn default_state_builder(&self) -> formularly_server::ServerBuilder;
}

impl BuilderHelper for TestEnv {
    fn default_state_builder(&self) -> formularly_server::ServerBuilder {
        self.builder()
            .tools(Arc::new(MockTools))
            .exporter(Arc::new(MockExport))
    }
}

#[test]
fn static_paths_cannot_escape_the_resource_root() {
    let env = TestEnv::new("traversal");
    // A secret outside the served directories must never be returned.
    std::fs::write(env.base.join("secret.txt"), "TOP SECRET").unwrap();
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    for target in [
        "/../secret.txt",
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/app/../../secret.txt",
        "/app/%2e%2e/%2e%2e/secret.txt",
        "/office/..%5c..%5csecret.txt",
    ] {
        let response = get(port, target);
        assert!(
            response.status == 404 || response.status == 400,
            "{target} returned {}",
            response.status
        );
        assert!(!body_text(&response).contains("TOP SECRET"), "{target} leaked the file");
    }
    server.shutdown();
    env.cleanup();
}

#[test]
fn service_worker_cache_is_versioned_and_presets_are_listed() {
    let env = TestEnv::new("sw");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    let sw = get(port, "/sw.js");
    assert_eq!(sw.status, 200);
    assert!(sw.headers.get("content-type").unwrap().starts_with("text/javascript"));
    let text = body_text(&sw);
    assert!(text.contains("const CACHE = 'formularly-v0.4.1.0';"), "{text}");
    assert!(!text.contains("formularly-v0.2.0.0"));
    assert!(text.contains("./index.html"));
    assert_eq!(sw.headers.get("service-worker-allowed"), Some("/"));
    assert_eq!(sw.headers.get("cache-control"), Some("no-cache"));
    let etag = sw.headers.get("etag").unwrap().to_string();
    // The patched content keeps a stable ETag and revalidates.
    let again = get(port, "/sw.js");
    assert_eq!(again.headers.get("etag"), Some(etag.as_str()));
    let cached = request(
        port,
        "GET",
        "/sw.js",
        &[("Host", &format!("127.0.0.1:{port}")), ("If-None-Match", &etag)],
        None,
    );
    assert_eq!(cached.status, 304);

    let presets = json(&get(port, "/api/presets"));
    assert_eq!(presets["ok"], true);
    assert_eq!(presets["presets"], json!(["linear", "quadratic"]));
    let preset = get(port, "/presets/quadratic");
    assert_eq!(preset.status, 200);
    assert_eq!(body_text(&preset), "x^2=0\n");
    assert_eq!(get(port, "/presets/quadratic.eqp").status, 200);
    assert_eq!(get(port, "/presets/../secret").status, 400);
    assert_eq!(get(port, "/presets/nope").status, 404);
    server.shutdown();
    env.cleanup();
}

#[test]
fn keep_alive_and_chunked_requests() {
    let env = TestEnv::new("http");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    // Two requests on one connection, the second with a chunked body.
    let stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut reader = BufReader::new(stream);
    let first = format!("GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: keep-alive\r\n\r\n");
    reader.get_mut().write_all(first.as_bytes()).unwrap();
    let mut status_line = String::new();
    reader.read_line(&mut status_line).unwrap();
    assert!(status_line.starts_with("HTTP/1.1 200"), "{status_line}");
    let mut content_length = 0usize;
    let mut connection = String::new();
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let trimmed = line.trim_end();
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap();
            }
            if name.eq_ignore_ascii_case("connection") {
                connection = value.trim().to_string();
            }
        }
    }
    assert_eq!(connection, "keep-alive");
    let mut body = vec![0u8; content_length];
    reader.read_exact(&mut body).unwrap();
    let health: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(health["version"], "0.4.1.0");

    let chunk = br#"{"name":"solve_equation","arguments":{"equation":"x=1"}}"#;
    let chunked = format!(
        "POST /api/tools/call HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n{:x}\r\n{}\r\n0\r\n\r\n",
        chunk.len(),
        String::from_utf8_lossy(chunk)
    );
    reader.get_mut().write_all(chunked.as_bytes()).unwrap();
    let mut status_line = String::new();
    reader.read_line(&mut status_line).unwrap();
    assert!(status_line.starts_with("HTTP/1.1 200"), "{status_line}");
    let mut content_length = 0usize;
    let mut connection = String::new();
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let trimmed = line.trim_end();
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap();
            }
            if name.eq_ignore_ascii_case("connection") {
                connection = value.trim().to_string();
            }
        }
    }
    assert_eq!(connection, "close");
    assert!(content_length > 0);
    let mut body = vec![0u8; content_length];
    reader.read_exact(&mut body).unwrap();
    let parsed: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(parsed["ok"], true);
    assert_eq!(parsed["result"]["solutions"][1], "x = 3");
    // The server half-closes gracefully after the response, so the client
    // reads the response followed by a clean end-of-stream on every system.
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the response, got {tail_result:?}"
    );
    // The response is complete: close this side before the test does any
    // other work, as a client does after reading the final response.
    drop(reader);
    server.shutdown();
    env.cleanup();
}

/// Read a response status line and headers from `reader`, returning the
/// status code, the declared content length and the `Connection` header.
fn read_response_head(reader: &mut BufReader<TcpStream>) -> (u16, usize, String) {
    let mut status_line = String::new();
    reader.read_line(&mut status_line).unwrap();
    let status: u16 = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|value| value.parse().ok())
        .unwrap_or_else(|| panic!("bad status line {status_line:?}"));
    let mut content_length = 0usize;
    let mut connection = String::new();
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let trimmed = line.trim_end();
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap();
            }
            if name.eq_ignore_ascii_case("connection") {
                connection = value.trim().to_string();
            }
        }
    }
    (status, content_length, connection)
}

#[test]
fn connection_close_lingers_until_the_peer_closes() {
    let env = TestEnv::new("http-linger");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    let stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut reader = BufReader::new(stream);
    let request = format!("GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nConnection: close\r\n\r\n");
    reader.get_mut().write_all(request.as_bytes()).unwrap();
    let (status, content_length, connection) = read_response_head(&mut reader);
    assert_eq!(status, 200);
    assert_eq!(connection, "close");
    assert!(content_length > 0);
    let mut body = vec![0u8; content_length];
    reader.read_exact(&mut body).unwrap();
    let health: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(health["version"], "0.4.1.0");
    // The server sent its FIN behind the response.
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the response, got {tail_result:?}"
    );

    // The server must keep the connection half-closed until this side closes
    // instead of dropping it on its own timer.  A connection the server has
    // already dropped answers a late byte with a reset, which on some
    // systems also discards the response the reader had not copied out yet.
    std::thread::sleep(Duration::from_millis(400));
    reader.get_mut().write_all(b"late").unwrap();
    std::thread::sleep(Duration::from_millis(100));
    let reset = reader
        .get_mut()
        .take_error()
        .unwrap()
        .map(|error| format!("{error:?}"));
    assert_eq!(reset, None, "the server reset a connection it should still be lingering on");
    // A reset would also discard the end-of-stream the reader still sees.
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the late byte, got {tail_result:?}"
    );

    // The server is still healthy after the lingering connection.
    let health = get(port, "/api/health");
    assert_eq!(health.status, 200);
    drop(reader);
    server.shutdown();
    env.cleanup();
}

#[test]
fn refused_body_is_drained_from_a_client_still_sending() {
    let env = TestEnv::new("http-refused-body");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    let stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut reader = BufReader::new(stream);
    // A body far over the limit is refused before it is read.
    let head = format!(
        "POST /api/export/docx HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Type: application/json\r\nContent-Length: 999999999\r\nConnection: close\r\n\r\n"
    );
    reader.get_mut().write_all(head.as_bytes()).unwrap();
    reader.get_mut().write_all(&[b'x'; 1024]).unwrap();
    reader.get_mut().flush().unwrap();
    // The client keeps sending after the refusal was written; the server
    // must still be draining the connection instead of having dropped it.
    std::thread::sleep(Duration::from_millis(150));
    reader.get_mut().write_all(&[b'y'; 1024]).unwrap();
    std::thread::sleep(Duration::from_millis(50));
    let reset = reader
        .get_mut()
        .take_error()
        .unwrap()
        .map(|error| format!("{error:?}"));
    assert_eq!(reset, None, "the server reset a connection it was still draining");
    let (status, content_length, connection) = read_response_head(&mut reader);
    assert_eq!(status, 413);
    assert_eq!(connection, "close");
    assert!(content_length > 0);
    let mut body = vec![0u8; content_length];
    reader.read_exact(&mut body).unwrap();
    let parsed: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(parsed["code"], "request_too_large");
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the refusal, got {tail_result:?}"
    );
    drop(reader);
    server.shutdown();
    env.cleanup();
}

#[test]
fn chunked_request_is_reassembled_across_writes() {
    let env = TestEnv::new("http-chunked-parts");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();

    let stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut reader = BufReader::new(stream);
    let head = format!(
        "POST /api/tools/call HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    );
    // A chunked body split at awkward boundaries: the request line and headers
    // arrive first, then the chunk size line on its own, then the chunk in two
    // pieces, then the last-chunk and a trailer.
    let payload = br#"{"name":"solve_equation","arguments":{"equation":"x=1"}}"#;
    let (first_part, second_part) = payload.split_at(17);
    reader.get_mut().write_all(head.as_bytes()).unwrap();
    reader.get_mut().flush().unwrap();
    std::thread::sleep(Duration::from_millis(20));
    reader
        .get_mut()
        .write_all(format!("{:x};part=one\r\n", payload.len()).as_bytes())
        .unwrap();
    reader.get_mut().write_all(first_part).unwrap();
    std::thread::sleep(Duration::from_millis(20));
    reader.get_mut().write_all(second_part).unwrap();
    reader.get_mut().write_all(b"\r\n0\r\nX-Trailer: ignored\r\n\r\n").unwrap();
    reader.get_mut().flush().unwrap();

    let (status, content_length, connection) = read_response_head(&mut reader);
    assert_eq!(status, 200);
    assert_eq!(connection, "close");
    assert!(content_length > 0);
    let mut body = vec![0u8; content_length];
    reader.read_exact(&mut body).unwrap();
    let parsed: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(parsed["ok"], true);
    assert_eq!(parsed["result"]["solutions"][1], "x = 3");
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the response, got {tail_result:?}"
    );
    drop(reader);
    server.shutdown();
    env.cleanup();
}

#[test]
fn extensions_can_add_route_families() {
    struct LibraryExtension;

    impl RouteExtension for LibraryExtension {
        fn handle(&self, _state: &ServerState, request: &Request) -> Option<Response> {
            if request.path == "/api/library/status" {
                return Some(Response::json(200, &json!({"ok": true, "equations": 3})));
            }
            None
        }
    }

    let env = TestEnv::new("ext");
    let server = spawn_server(env.builder().extension(Arc::new(LibraryExtension))).unwrap();
    let response = get(server.port(), "/api/library/status");
    assert_eq!(response.status, 200);
    assert_eq!(json(&response)["equations"], 3);
    // Unhandled paths in a known optional family report not_available.
    let other = get(server.port(), "/api/library/other");
    assert_eq!(other.status, 503);
    assert_eq!(json(&other)["code"], "not_available");
    server.shutdown();
    env.cleanup();
}

#[test]
fn concurrent_requests_are_served() {
    let env = TestEnv::new("concurrent");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();
    let mut handles = Vec::new();
    for index in 0..8 {
        handles.push(std::thread::spawn(move || {
            for _ in 0..4 {
                let response = get(port, "/api/health");
                assert_eq!(response.status, 200);
                assert_eq!(json(&response)["tools"], 43, "request {index}");
            }
        }));
    }
    for handle in handles {
        handle.join().unwrap();
    }
    server.shutdown();
    env.cleanup();
}

#[test]
fn oversized_bodies_and_optional_endpoints_are_reported() {
    let env = TestEnv::new("limits");
    let mut config = formularly_server::ServerConfig::new(&env.root);
    config.max_body_bytes = 64;
    // Port 0 lets the system pick a free port; the default would collide
    // with a service already listening on 8000.
    config.port = 0;
    let server = spawn_server(env.builder().config(config).tools(Arc::new(MockTools))).unwrap();
    let port = server.port();
    let big = serde_json::to_vec(&json!({"name": "solve_equation", "arguments": {"equation": "x".repeat(200)}})).unwrap();
    let response = request(
        port,
        "POST",
        "/api/tools/call",
        &[("Host", &format!("127.0.0.1:{port}")), ("Content-Type", "application/json")],
        Some(&big),
    );
    assert_eq!(response.status, 413);
    assert_eq!(json(&response)["code"], "request_too_large");
    // Small bodies still work on the same server.
    let ok = post_json(port, "/api/tools/call", &json!({"name": "solve_equation", "arguments": {"equation": "x"}}));
    assert_eq!(ok.status, 200);

    // Optional route families answer 503 not_available without an extension.
    for (method, target) in [("POST", "/api/ocr"), ("POST", "/api/voice/transcribe"), ("POST", "/api/tdl/translate"), ("GET", "/api/collab/room")] {
        let response = request(
            port,
            method,
            target,
            &[("Host", &format!("127.0.0.1:{port}")), ("Content-Type", "application/json")],
            Some(b"{}"),
        );
        assert_eq!(response.status, 503, "{target}");
        let data = json(&response);
        assert_eq!(data["code"], "not_available");
        assert_eq!(data["ok"], false);
        assert!(response.headers.get("x-formularly-feature").is_some());
    }
    server.shutdown();
    env.cleanup();
}

#[test]
fn connection_close_drains_unread_body_before_closing() {
    let env = TestEnv::new("http-unread");
    let server = spawn_server(env.default_state_builder()).unwrap();
    let port = server.port();
    let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    stream.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
    // A Content-Length larger than the limit is refused before the body is
    // read; the body below remains unread in the server's socket buffer.
    let head = format!(
        "POST /api/export/docx HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Formularly-Client: local\r\nContent-Type: application/json\r\nContent-Length: 999999999\r\nConnection: close\r\n\r\n"
    );
    let body = vec![b'x'; 4096];
    stream.write_all(head.as_bytes()).unwrap();
    stream.write_all(&body).unwrap();
    stream.flush().unwrap();
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    let mut status_line = String::new();
    reader.read_line(&mut status_line).unwrap();
    assert!(status_line.starts_with("HTTP/1.1 413"), "{status_line}");
    let mut content_length = 0usize;
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let trimmed = line.trim_end();
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap();
            }
        }
    }
    let mut response = vec![0u8; content_length];
    reader.read_exact(&mut response).unwrap();
    let payload: serde_json::Value = serde_json::from_slice(&response).unwrap();
    assert_eq!(payload["code"], "request_too_large");
    let mut tail = [0u8; 1];
    let tail_result = reader.read(&mut tail);
    assert!(
        matches!(tail_result, Ok(0)),
        "expected a clean end-of-stream after the error response, got {tail_result:?}"
    );
    server.shutdown();
    env.cleanup();
}
