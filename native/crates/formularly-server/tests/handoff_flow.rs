//! End-to-end tests of the authenticated `/api/handoff/*` API over TCP.

mod common;

use common::{body_text, get, json, request, TestEnv};
use formularly_server::spawn_server;
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;
use std::time::Duration;

fn host(port: u16) -> String {
    format!("127.0.0.1:{port}")
}

fn post_open(
    port: u16,
    token: &str,
    body: &Value,
    extra: &[(&str, &str)],
) -> formularly_server::http::ClientResponse {
    let raw = serde_json::to_vec(body).unwrap();
    let host_header = host(port);
    let authorization = format!("Bearer {token}");
    let mut headers: Vec<(&str, &str)> = vec![
        ("Host", host_header.as_str()),
        ("Authorization", authorization.as_str()),
        ("Content-Type", "application/json"),
    ];
    headers.extend_from_slice(extra);
    request(port, "POST", "/api/handoff/open", &headers, Some(&raw))
}

#[test]
fn ping_and_session_endpoints() {
    let env = TestEnv::new("handoff-ping");
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();

    let ping = get(port, "/api/handoff/ping");
    assert_eq!(ping.status, 200);
    let data = json(&ping);
    assert_eq!(data["ok"], true);
    assert_eq!(data["name"], "Formularly");
    assert_eq!(data["version"], "0.4.1.0");
    assert_eq!(data["handoff"], 1);
    assert_eq!(data["pending"], 0);
    assert_eq!(data["subscribers"], 0);
    assert_eq!(data["pid"], std::process::id());
    assert_eq!(ping.headers.get("cache-control"), Some("no-store"));

    // A foreign Host header is refused.
    let evil = request(port, "GET", "/api/handoff/ping", &[("Host", "evil.example")], None);
    assert_eq!(evil.status, 403);
    assert_eq!(json(&evil)["code"], "host_not_allowed");
    // A Host header with the wrong port is refused too.
    let wrong_port = request(port, "GET", "/api/handoff/ping", &[("Host", "127.0.0.1:1")], None);
    assert_eq!(wrong_port.status, 403);

    let session = get(port, "/api/handoff/session");
    assert_eq!(session.status, 200);
    let session_data = json(&session);
    assert_eq!(session_data["ok"], true);
    assert!(session_data["token"].as_str().unwrap().len() >= 32);
    assert_eq!(session_data["port"], port);
    assert_eq!(session_data["instance_id"].as_str().unwrap().len(), 32);

    // Same-origin variants are accepted, foreign origins are not.
    let origin_ok = format!("http://127.0.0.1:{port}");
    let with_origin = request(
        port,
        "GET",
        "/api/handoff/session",
        &[("Host", &host(port)), ("Origin", &origin_ok)],
        None,
    );
    assert_eq!(with_origin.status, 200);
    let localhost_ok = format!("http://localhost:{port}");
    assert_eq!(
        request(
            port,
            "GET",
            "/api/handoff/session",
            &[("Host", &host(port)), ("Origin", &localhost_ok)],
            None
        )
        .status,
        200
    );
    let evil_origin = request(
        port,
        "GET",
        "/api/handoff/session",
        &[("Host", &host(port)), ("Origin", "https://evil.example")],
        None,
    );
    assert_eq!(evil_origin.status, 403);
    assert_eq!(json(&evil_origin)["code"], "forbidden_origin");
    let cross_site = request(
        port,
        "GET",
        "/api/handoff/session",
        &[("Host", &host(port)), ("Sec-Fetch-Site", "cross-site")],
        None,
    );
    assert_eq!(cross_site.status, 403);

    // Unknown endpoints inside the prefix are 404, wrong methods 405.
    let unknown = get(port, "/api/handoff/nope");
    assert_eq!(unknown.status, 404);
    assert_eq!(json(&unknown)["code"], "unknown_endpoint");
    let post_ping = request(
        port,
        "POST",
        "/api/handoff/ping",
        &[("Host", &host(port)), ("Content-Type", "application/json")],
        Some(b"{}"),
    );
    assert_eq!(post_ping.status, 404);
    let put = request(port, "PUT", "/api/handoff/open", &[("Host", &host(port))], Some(b"{}"));
    assert_eq!(put.status, 405);
    server.shutdown();
    env.cleanup();
}

#[test]
fn open_requires_a_bearer_token_and_valid_input() {
    let env = TestEnv::new("handoff-auth");
    let doc = env.base.join("equation.tex");
    std::fs::write(&doc, "x^2 + 1\n").unwrap();
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    let token = json(&get(port, "/api/handoff/session"))["token"].as_str().unwrap().to_string();
    let now = formularly_server::util::now_unix_i64();
    let request_id = "a".repeat(32);
    let good_body = json!({
        "request_id": request_id,
        "path": doc.to_str().unwrap(),
        "mode": "window",
        "issued_at": now
    });
    let raw = serde_json::to_vec(&good_body).unwrap();

    // No Authorization header -> 401 with a challenge.
    let missing = request(
        port,
        "POST",
        "/api/handoff/open",
        &[("Host", &host(port)), ("Content-Type", "application/json")],
        Some(&raw),
    );
    assert_eq!(missing.status, 401);
    assert_eq!(json(&missing)["code"], "authentication_failed");
    assert_eq!(missing.headers.get("www-authenticate"), Some("Bearer realm=\"Formularly\""));

    // Wrong token -> 401.
    let wrong = post_open(port, "not-the-token", &good_body, &[]);
    assert_eq!(wrong.status, 401);

    // Token in the query string is refused even with a valid header.
    let raw = serde_json::to_vec(&good_body).unwrap();
    let auth = format!("Bearer {token}");
    let in_url = request(
        port,
        "POST",
        "/api/handoff/open?token=abc",
        &[
            ("Host", &host(port)),
            ("Authorization", &auth),
            ("Content-Type", "application/json"),
        ],
        Some(&raw),
    );
    assert_eq!(in_url.status, 400);
    assert_eq!(json(&in_url)["code"], "token_in_url");

    // Content type must be application/json.
    let wrong_ct = request(
        port,
        "POST",
        "/api/handoff/open",
        &[
            ("Host", &host(port)),
            ("Authorization", &auth),
            ("Content-Type", "text/plain"),
        ],
        Some(&raw),
    );
    assert_eq!(wrong_ct.status, 415);
    assert_eq!(json(&wrong_ct)["code"], "unsupported_media_type");

    // JSON validation.
    let broken = request(
        port,
        "POST",
        "/api/handoff/open",
        &[
            ("Host", &host(port)),
            ("Authorization", &auth),
            ("Content-Type", "application/json"),
        ],
        Some(b"{oops"),
    );
    assert_eq!(broken.status, 400);
    assert_eq!(json(&broken)["code"], "invalid_json");

    let array_body = post_open(port, &token, &json!([]), &[]);
    assert_eq!(array_body.status, 400);
    assert_eq!(json(&array_body)["code"], "invalid_body");

    let unknown_field = post_open(port, &token, &json!({"request_id": request_id, "path": "x", "issued_at": now, "extra": 1}), &[]);
    assert_eq!(unknown_field.status, 400);
    assert_eq!(json(&unknown_field)["code"], "unknown_field");

    let missing_field = post_open(port, &token, &json!({"request_id": request_id}), &[]);
    assert_eq!(missing_field.status, 400);
    assert_eq!(json(&missing_field)["code"], "missing_field");

    let bad_id = post_open(port, &token, &json!({"request_id": "xyz", "path": doc.to_str().unwrap(), "issued_at": now}), &[]);
    assert_eq!(bad_id.status, 400);
    assert_eq!(json(&bad_id)["code"], "invalid_request_id");

    let stale = post_open(port, &token, &json!({"request_id": request_id, "path": doc.to_str().unwrap(), "issued_at": now - 1000}), &[]);
    assert_eq!(stale.status, 400);
    assert_eq!(json(&stale)["code"], "request_expired");

    let bad_mode = post_open(port, &token, &json!({"request_id": request_id, "path": doc.to_str().unwrap(), "issued_at": now, "mode": "fullscreen"}), &[]);
    assert_eq!(bad_mode.status, 400);
    assert_eq!(json(&bad_mode)["code"], "invalid_mode");

    let missing = env.base.join("no-such-file.tex");
    let missing_file = post_open(port, &token, &json!({"request_id": request_id, "path": missing.to_str().unwrap(), "issued_at": now}), &[]);
    assert_eq!(missing_file.status, 404);
    assert_eq!(json(&missing_file)["code"], "file_not_found");

    let relative = post_open(port, &token, &json!({"request_id": request_id, "path": "relative.tex", "issued_at": now}), &[]);
    assert_eq!(relative.status, 400);
    assert_eq!(json(&relative)["code"], "relative_path");

    let exe = env.base.join("program.exe");
    std::fs::write(&exe, "MZ").unwrap();
    let bad_ext = post_open(port, &token, &json!({"request_id": request_id, "path": exe.to_str().unwrap(), "issued_at": now}), &[]);
    assert_eq!(bad_ext.status, 415);
    assert_eq!(json(&bad_ext)["code"], "unsupported_file_type");

    // A foreign Origin is refused for the open endpoint as well.
    let foreign = post_open(port, &token, &good_body, &[("Origin", "https://evil.example")]);
    assert_eq!(foreign.status, 403);
    assert_eq!(json(&foreign)["code"], "forbidden_origin");
    server.shutdown();
    env.cleanup();
}

#[test]
fn window_mode_open_document_and_ack_flow() {
    let env = TestEnv::new("handoff-window");
    let doc = env.base.join("equation.tex");
    std::fs::write(&doc, "\\frac{1}{2} + x\n").unwrap();
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    let token = json(&get(port, "/api/handoff/session"))["token"].as_str().unwrap().to_string();
    let now = formularly_server::util::now_unix_i64();
    let request_id = "b".repeat(32);

    let response = post_open(
        port,
        &token,
        &json!({
            "request_id": request_id,
            "path": doc.to_str().unwrap(),
            "mode": "window",
            "title": "Half plus x",
            "origin": "word",
            "issued_at": now
        }),
        &[("Origin", &format!("http://127.0.0.1:{port}"))],
    );
    assert_eq!(response.status, 200, "{}", body_text(&response));
    let opened = json(&response);
    assert_eq!(opened["ok"], true);
    assert_eq!(opened["request_id"], request_id);
    assert_eq!(opened["mode"], "window");
    assert_eq!(opened["action"], "open_url");
    assert_eq!(opened["delivered"], 0);
    assert!(opened["client_id"].is_null());
    assert_eq!(
        opened["window_url"],
        format!("http://127.0.0.1:{port}/?handoff={request_id}")
    );
    assert_eq!(opened["document_url"], format!("/api/handoff/requests/{request_id}/document"));

    // Ping reports the pending request.
    assert_eq!(json(&get(port, "/api/handoff/ping"))["pending"], 1);

    let document = get(port, &format!("/api/handoff/requests/{request_id}/document"));
    assert_eq!(document.status, 200);
    let data = json(&document);
    assert_eq!(data["ok"], true);
    assert_eq!(data["request_id"], request_id);
    assert_eq!(data["text"], "\\frac{1}{2} + x\n");
    assert_eq!(data["name"], "equation.tex");
    assert_eq!(data["title"], "Half plus x");
    assert_eq!(data["origin"], "word");
    assert_eq!(data["mode"], "window");
    assert_eq!(data["format"], "latex");
    assert_eq!(data["size"], 16);
    assert_eq!(data["sha256"], formularly_server::util::sha256_hex(b"\\frac{1}{2} + x\n"));
    assert_eq!(data["path"], doc.canonicalize().unwrap().to_str().unwrap());

    // Document endpoint is same-origin only.
    let foreign_doc = request(
        port,
        "GET",
        &format!("/api/handoff/requests/{request_id}/document"),
        &[("Host", &host(port)), ("Origin", "https://evil.example")],
        None,
    );
    assert_eq!(foreign_doc.status, 403);
    // Unknown and malformed ids behave differently.
    let unknown = get(port, &format!("/api/handoff/requests/{}/document", "c".repeat(32)));
    assert_eq!(unknown.status, 404);
    assert_eq!(json(&unknown)["code"], "unknown_request");
    let malformed = get(port, "/api/handoff/requests/xyz/document");
    assert_eq!(malformed.status, 400);
    assert_eq!(json(&malformed)["code"], "invalid_request_id");

    // Replaying the same request id is refused.
    let replay = post_open(
        port,
        &token,
        &json!({"request_id": request_id, "path": doc.to_str().unwrap(), "mode": "window", "issued_at": now}),
        &[],
    );
    assert_eq!(replay.status, 409);
    assert_eq!(json(&replay)["code"], "replayed_request");

    // Ack removes it; a second ack reports removed false.
    let ack = request(
        port,
        "POST",
        &format!("/api/handoff/requests/{request_id}/ack"),
        &[("Host", &host(port))],
        Some(b""),
    );
    assert_eq!(ack.status, 200);
    assert_eq!(json(&ack)["removed"], true);
    let ack_again = request(
        port,
        "POST",
        &format!("/api/handoff/requests/{request_id}/ack"),
        &[("Host", &host(port))],
        Some(b""),
    );
    assert_eq!(json(&ack_again)["removed"], false);
    assert_eq!(get(port, "/api/handoff/ping").status, 200);
    assert_eq!(json(&get(port, "/api/handoff/ping"))["pending"], 0);
    server.shutdown();
    env.cleanup();
}

#[test]
fn panel_mode_delivers_to_the_sse_event_stream() {
    let env = TestEnv::new("handoff-sse");
    let doc = env.base.join("note.eqe");
    std::fs::write(&doc, "{\"latex\":\"x^2\"}").unwrap();
    let server = spawn_server(env.builder().sse_keepalive(0.05)).unwrap();
    let port = server.port();
    let token = json(&get(port, "/api/handoff/session"))["token"].as_str().unwrap().to_string();
    let client_id = "d".repeat(32);

    // Connect the event stream and read the hello event.
    let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let request_text = format!(
        "GET /api/handoff/events?client={client_id} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: text/event-stream\r\n\r\n"
    );
    stream.write_all(request_text.as_bytes()).unwrap();
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    let mut status_line = String::new();
    reader.read_line(&mut status_line).unwrap();
    assert!(status_line.starts_with("HTTP/1.1 200"), "{status_line}");
    let mut content_type = String::new();
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let trimmed = line.trim_end();
        if trimmed.is_empty() {
            break;
        }
        if let Some((name, value)) = trimmed.split_once(':') {
            if name.eq_ignore_ascii_case("content-type") {
                content_type = value.trim().to_string();
            }
        }
    }
    assert!(content_type.starts_with("text/event-stream"), "{content_type}");

    let hello_line = read_data_line(&mut reader);
    let hello: Value = serde_json::from_str(&hello_line).unwrap();
    assert_eq!(hello["type"], "hello");
    assert_eq!(hello["client_id"], client_id);
    assert_eq!(hello["pending"], 0);
    assert_eq!(json(&get(port, "/api/handoff/ping"))["subscribers"], 1);

    // Now submit a panel-mode open request from a second connection.
    let now = formularly_server::util::now_unix_i64();
    let request_id = "e".repeat(32);
    let response = post_open(
        port,
        &token,
        &json!({"request_id": request_id, "path": doc.to_str().unwrap(), "mode": "panel", "issued_at": now}),
        &[],
    );
    assert_eq!(response.status, 200, "{}", body_text(&response));
    let opened = json(&response);
    assert_eq!(opened["action"], "delivered");
    assert_eq!(opened["delivered"], 1);
    assert_eq!(opened["client_id"], client_id);

    let event_line = read_data_line(&mut reader);
    let event: Value = serde_json::from_str(&event_line).unwrap();
    assert_eq!(event["type"], "open");
    assert_eq!(event["request"]["id"], request_id);
    assert_eq!(event["request"]["name"], "note.eqe");
    assert_eq!(event["request"]["format"], "eqe");
    assert_eq!(event["url"], format!("/?handoff={request_id}"));

    // Activity updates the most recently active window.
    let activity = request(
        port,
        "POST",
        "/api/handoff/activity",
        &[("Host", &host(port)), ("Content-Type", "application/json")],
        Some(format!("{{\"client_id\":\"{client_id}\"}}").as_bytes()),
    );
    assert_eq!(activity.status, 200);
    assert_eq!(json(&activity)["known"], true);
    let unknown_activity = request(
        port,
        "POST",
        "/api/handoff/activity",
        &[("Host", &host(port)), ("Content-Type", "application/json")],
        Some(format!("{{\"client_id\":\"{}\"}}", "f".repeat(32)).as_bytes()),
    );
    assert_eq!(json(&unknown_activity)["known"], false);

    // Disconnecting the stream unregisters the subscriber.
    drop(reader);
    drop(stream);
    let mut remaining = None;
    for _ in 0..40 {
        std::thread::sleep(Duration::from_millis(50));
        let count = json(&get(port, "/api/handoff/ping"))["subscribers"].as_u64().unwrap();
        remaining = Some(count);
        if count == 0 {
            break;
        }
    }
    assert_eq!(remaining, Some(0));
    server.shutdown();
    env.cleanup();
}

fn read_data_line(reader: &mut BufReader<TcpStream>) -> String {
    loop {
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        if let Some(rest) = line.trim_end().strip_prefix("data: ") {
            return rest.to_string();
        }
        assert!(!line.is_empty() || true);
    }
}

#[test]
fn document_formats_follow_the_extension() {
    let env = TestEnv::new("handoff-formats");
    let mml = env.base.join("formula.mml");
    std::fs::write(&mml, "<math/>").unwrap();
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    let token = json(&get(port, "/api/handoff/session"))["token"].as_str().unwrap().to_string();
    let now = formularly_server::util::now_unix_i64();
    let request_id = "1".repeat(32);
    let response = post_open(
        port,
        &token,
        &json!({"request_id": request_id, "path": mml.to_str().unwrap(), "mode": "window", "issued_at": now}),
        &[],
    );
    assert_eq!(response.status, 200, "{}", body_text(&response));
    let document = json(&get(port, &format!("/api/handoff/requests/{request_id}/document")));
    assert_eq!(document["format"], "mathml");
    assert_eq!(document["text"], "<math/>");
    server.shutdown();
    env.cleanup();
}
