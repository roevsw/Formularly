//! End-to-end tests of the native server's `/api/handoff/*` channel.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

fn bin() -> String {
    std::env::var("FORMULARLY_TEST_BIN").unwrap_or_else(|_| env!("CARGO_BIN_EXE_formularly").to_string())
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-handoff-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

struct NativeServer {
    child: Child,
    port: u16,
    token: String,
    instance_id: String,
}

impl NativeServer {
    fn start(state_dir: &Path, extra: &[&str]) -> NativeServer {
        let mut args: Vec<String> = vec![
            "serve".into(),
            "--port".into(),
            "0".into(),
            "--state-dir".into(),
            state_dir.to_string_lossy().into_owned(),
            "--no-browser".into(),
            "--quiet".into(),
        ];
        args.extend(extra.iter().map(|value| value.to_string()));
        let mut child = Command::new(bin())
            .args(&args)
            .env("FORMULARLY_HANDOFF_KEEPALIVE", "0.05")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("start native server");
        let state_file = state_dir.join("instance.json");
        let deadline = Instant::now() + Duration::from_secs(20);
        while Instant::now() < deadline {
            if let Ok(text) = std::fs::read_to_string(&state_file) {
                if let Ok(value) = serde_json::from_str::<Value>(&text) {
                    if let (Some(port), Some(token), Some(instance_id)) = (
                        value["port"].as_u64(),
                        value["token"].as_str(),
                        value["instance_id"].as_str(),
                    ) {
                        let port = port as u16;
                        if wait_health(port) {
                            return NativeServer {
                                child,
                                port,
                                token: token.to_string(),
                                instance_id: instance_id.to_string(),
                            };
                        }
                    }
                }
            }
            if let Ok(Some(status)) = child.try_wait() {
                panic!("server exited during startup: {status}");
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        panic!("server did not start");
    }

    fn stop(mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for NativeServer {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn wait_health(port: u16) -> bool {
    let deadline = Instant::now() + Duration::from_secs(5);
    while Instant::now() < deadline {
        if let Ok((status, _, body)) = http_raw(port, "GET", "/api/health", &[], &[]) {
            if status == 200 {
                if let Ok(value) = serde_json::from_slice::<Value>(&body) {
                    if value["ok"] == true {
                        return true;
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    false
}

fn http_raw(
    port: u16,
    method: &str,
    target: &str,
    headers: &[(&str, &str)],
    body: &[u8],
) -> std::io::Result<(u16, Vec<(String, String)>, Vec<u8>)> {
    let mut stream = TcpStream::connect(("127.0.0.1", port))?;
    stream.set_read_timeout(Some(Duration::from_secs(5)))?;
    stream.set_write_timeout(Some(Duration::from_secs(5)))?;
    let mut head = format!("{method} {target} HTTP/1.1\r\nConnection: close\r\n");
    let mut has_host = false;
    let mut has_length = false;
    for (name, value) in headers {
        if name.eq_ignore_ascii_case("host") {
            has_host = true;
        }
        if name.eq_ignore_ascii_case("content-length") {
            has_length = true;
        }
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    if !has_host {
        head.push_str(&format!("Host: 127.0.0.1:{port}\r\n"));
    }
    if !headers.iter().any(|(name, _)| name.eq_ignore_ascii_case("x-formularly-client")) {
        head.push_str("X-Formularly-Client: local\r\n");
    }
    if !body.is_empty() && !has_length {
        head.push_str(&format!("Content-Length: {}\r\n", body.len()));
    }
    head.push_str("\r\n");
    stream.write_all(head.as_bytes())?;
    if !body.is_empty() {
        stream.write_all(body)?;
    }
    stream.flush()?;
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes)?;
    let header_end = bytes
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap_or_else(|| panic!("incomplete response: {:?}", String::from_utf8_lossy(&bytes[..bytes.len().min(200)])));
    let head_text = String::from_utf8_lossy(&bytes[..header_end]).to_string();
    let mut lines = head_text.split("\r\n");
    let status: u16 = lines
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|value| value.parse().ok())
        .expect("status line");
    let headers: Vec<(String, String)> = lines
        .filter_map(|line| line.split_once(':').map(|(k, v)| (k.trim().to_string(), v.trim().to_string())))
        .collect();
    Ok((status, headers, bytes[header_end + 4..].to_vec()))
}

fn json_request(
    port: u16,
    method: &str,
    target: &str,
    payload: Option<&Value>,
    headers: &[(&str, &str)],
) -> (u16, Vec<(String, String)>, Value) {
    let body = payload.map(|value| serde_json::to_vec(value).unwrap()).unwrap_or_default();
    let has_content_type = headers.iter().any(|(name, _)| name.eq_ignore_ascii_case("content-type"));
    let mut all_headers: Vec<(&str, &str)> = Vec::new();
    if !has_content_type {
        all_headers.push(("Content-Type", "application/json"));
    }
    all_headers.extend_from_slice(headers);
    let (status, response_headers, response_body) = http_raw(port, method, target, &all_headers, &body).unwrap();
    let parsed = serde_json::from_slice::<Value>(&response_body)
        .unwrap_or_else(|_| Value::String(String::from_utf8_lossy(&response_body).to_string()));
    (status, response_headers, parsed)
}

fn header_value<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
    headers
        .iter()
        .find(|(key, _)| key.eq_ignore_ascii_case(name))
        .map(|(_, value)| value.as_str())
}

struct SseClient {
    stream: TcpStream,
    reader: BufReader<TcpStream>,
    status: u16,
    content_type: String,
}

impl SseClient {
    fn connect(port: u16, client_id: &str, origin: Option<&str>) -> SseClient {
        let mut stream = TcpStream::connect(("127.0.0.1", port)).expect("connect sse");
        stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
        stream.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
        let mut request = format!(
            "GET /api/handoff/events?client={client_id} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: text/event-stream\r\n"
        );
        if let Some(origin) = origin {
            request.push_str(&format!("Origin: {origin}\r\n"));
        }
        request.push_str("\r\n");
        stream.write_all(request.as_bytes()).unwrap();
        stream.flush().unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let mut status_line = String::new();
        reader.read_line(&mut status_line).unwrap();
        let status: u16 = status_line
            .split_whitespace()
            .nth(1)
            .and_then(|value| value.parse().ok())
            .expect("sse status");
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
        SseClient {
            stream,
            reader,
            status,
            content_type,
        }
    }

    fn next_event(&mut self, timeout: Duration) -> Option<Value> {
        // One overall deadline: keep-alive comments or unrelated lines must
        // not extend the wait for an event.
        let deadline = Instant::now() + timeout;
        let mut pending = String::new();
        loop {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return None;
            }
            let slice = remaining.min(Duration::from_millis(200));
            self.stream.set_read_timeout(Some(slice)).ok();
            match self.reader.read_line(&mut pending) {
                Ok(0) => return None,
                Ok(_) => {
                    let trimmed = pending.trim_end().to_string();
                    pending.clear();
                    if let Some(rest) = trimmed.strip_prefix("data: ") {
                        return serde_json::from_str::<Value>(rest).ok();
                    }
                }
                Err(error) => {
                    let timed_out = matches!(
                        error.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                    );
                    if !timed_out {
                        return None;
                    }
                }
            }
        }
    }

    fn expect_no_event(&mut self, timeout: Duration) {
        if let Some(event) = self.next_event(timeout) {
            panic!("unexpected event: {event}");
        }
    }
}

impl Drop for SseClient {
    fn drop(&mut self) {
        let _ = self.stream.shutdown(std::net::Shutdown::Both);
    }
}

fn write_doc(dir: &Path, name: &str, text: &str) -> PathBuf {
    let path = dir.join(name);
    std::fs::write(&path, text).unwrap();
    path
}

#[test]
fn handoff_http_matrix_auth_validation_and_single_use() {
    let dir = temp_dir("matrix");
    let state_dir = dir.join("state");
    let server = NativeServer::start(&state_dir, &[]);
    let port = server.port;
    let doc = write_doc(
        &dir,
        "quadratic.eqe",
        "{\"format\":\"equation-editor\",\"version\":1,\"title\":\"Quadratic\",\"latex\":\"x^2\",\"ast\":{\"type\":\"math\",\"children\":[]}}",
    );
    let exe = write_doc(&dir, "payload.exe", "MZ");
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;

    let (status, _, ping) = json_request(port, "GET", "/api/handoff/ping", None, &[]);
    assert_eq!(status, 200);
    assert_eq!(ping["ok"], true);
    assert_eq!(ping["version"], "0.4.1.0");
    assert_eq!(ping["instance_id"], server.instance_id.as_str());
    assert_eq!(ping["subscribers"], 0);

    let (status, _, body) = http_raw(port, "GET", "/api/handoff/ping", &[("Host", "evil.example:80")], &[]).unwrap();
    assert_eq!(status, 403);
    let body: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(body["code"], "host_not_allowed");
    let (status, _, _) =
        http_raw(port, "GET", "/api/handoff/ping", &[("Host", &format!("127.0.0.1:{}", port + 1))], &[]).unwrap();
    assert_eq!(status, 403);
    let (status, _, _) = http_raw(port, "GET", "/api/handoff/ping", &[("Host", &format!("localhost:{port}"))], &[]).unwrap();
    assert_eq!(status, 200);

    let (status, _, session) = json_request(port, "GET", "/api/handoff/session", None, &[]);
    assert_eq!(status, 200);
    assert_eq!(session["token"], server.token.as_str());
    assert_eq!(session["port"], port as u64);
    let (status, _, body) = json_request(
        port,
        "GET",
        "/api/handoff/session",
        None,
        &[("Origin", "http://evil.example")],
    );
    assert_eq!(status, 403);
    assert_eq!(body["code"], "forbidden_origin");

    let open_payload = |id: &str| {
        json!({
            "request_id": id,
            "path": doc.to_str().unwrap(),
            "mode": "window",
            "issued_at": now,
            "origin": "word",
            "title": "Roots",
        })
    };
    let id = "a".repeat(32);
    let payload = open_payload(&id);
    let body_bytes = serde_json::to_vec(&payload).unwrap();
    let (status, headers, _) = http_raw(
        port,
        "POST",
        "/api/handoff/open",
        &[("Content-Type", "application/json")],
        &body_bytes,
    )
    .unwrap();
    assert_eq!(status, 401);
    assert!(header_value(&headers, "WWW-Authenticate").unwrap_or("").to_lowercase().contains("bearer"));
    let (status, _, body) = json_request(
        port,
        "POST",
        &format!("/api/handoff/open?token={}", server.token),
        Some(&payload),
        &[("Authorization", &format!("Bearer {}", server.token))],
    );
    assert_eq!(status, 400);
    assert_eq!(body["code"], "token_in_url");
    let (status, _, body) = json_request(
        port,
        "POST",
        "/api/handoff/open",
        Some(&payload),
        &[("Authorization", &format!("Bearer {}", server.token)), ("Origin", "http://evil.example")],
    );
    assert_eq!(status, 403);
    assert_eq!(body["code"], "forbidden_origin");
    let (status, _, body) = json_request(
        port,
        "POST",
        "/api/handoff/open",
        Some(&payload),
        &[("Authorization", &format!("Bearer {}", server.token)), ("Content-Type", "text/plain")],
    );
    assert_eq!(status, 415);
    assert_eq!(body["code"], "unsupported_media_type");

    let auth = format!("Bearer {}", server.token);
    let mut cases: Vec<(Value, u16, &str)> = Vec::new();
    let mut extra = payload.clone();
    extra["extra"] = json!(1);
    cases.push((extra, 400, "unknown_field"));
    let mut missing = payload.clone();
    missing.as_object_mut().unwrap().remove("request_id");
    cases.push((missing, 400, "missing_field"));
    let mut expired = payload.clone();
    expired["issued_at"] = json!(now - 3600);
    cases.push((expired, 400, "request_expired"));
    let mut bad_id = payload.clone();
    bad_id["request_id"] = json!("ABC");
    cases.push((bad_id, 400, "invalid_request_id"));
    let mut bad_mode = payload.clone();
    bad_mode["mode"] = json!("popup");
    cases.push((bad_mode, 400, "invalid_mode"));
    let mut bad_origin = payload.clone();
    bad_origin["origin"] = json!("bad origin!");
    cases.push((bad_origin, 400, "invalid_parameter"));
    let mut missing_file = payload.clone();
    missing_file["path"] = json!(dir.join("missing.eqe").to_string_lossy());
    cases.push((missing_file, 404, "file_not_found"));
    let mut exe_file = payload.clone();
    exe_file["path"] = json!(exe.to_string_lossy());
    cases.push((exe_file, 415, "unsupported_file_type"));
    let mut relative = payload.clone();
    relative["path"] = json!("relative.eqe");
    cases.push((relative, 400, "relative_path"));
    for (payload, expected_status, code) in cases {
        let (status, _, body) = json_request(
            port,
            "POST",
            "/api/handoff/open",
            Some(&payload),
            &[("Authorization", &auth)],
        );
        assert_eq!(status, expected_status, "{body}");
        assert_eq!(body["code"], code, "{body}");
    }

    let state = std::fs::read_to_string(state_dir.join("instance.json")).unwrap();
    let state: Value = serde_json::from_str(&state).unwrap();
    assert_eq!(state["format"], "formularly-instance-v1");
    assert_eq!(state["port"], port as u64);

    let (status, _, opened) = json_request(
        port,
        "POST",
        "/api/handoff/open",
        Some(&payload),
        &[("Authorization", &auth)],
    );
    assert_eq!(status, 200, "{opened}");
    assert_eq!(opened["action"], "open_url");
    assert_eq!(opened["mode"], "window");
    assert_eq!(opened["delivered"], 0);
    assert_eq!(opened["request_id"], id.as_str());
    assert_eq!(opened["window_url"], format!("http://127.0.0.1:{port}/?handoff={id}"));
    assert_eq!(opened["document_url"], format!("/api/handoff/requests/{id}/document"));

    let (status, _, document) = json_request(port, "GET", &format!("/api/handoff/requests/{id}/document"), None, &[]);
    assert_eq!(status, 200);
    let raw = std::fs::read(&doc).unwrap();
    let digest = Sha256::digest(&raw);
    let digest_hex: String = digest.iter().map(|byte| format!("{byte:02x}")).collect();
    assert_eq!(document["ok"], true);
    assert_eq!(document["request_id"], id.as_str());
    assert_eq!(document["name"], "quadratic.eqe");
    assert_eq!(document["title"], "Roots");
    assert_eq!(document["origin"], "word");
    assert_eq!(document["format"], "eqe");
    assert_eq!(document["size"], raw.len() as u64);
    assert_eq!(document["sha256"], digest_hex.as_str());
    assert_eq!(document["path"], doc.canonicalize().unwrap().to_string_lossy().as_ref());
    assert!(document["text"].as_str().unwrap().contains("Quadratic"));

    let (status, _, replay) = json_request(
        port,
        "POST",
        "/api/handoff/open",
        Some(&payload),
        &[("Authorization", &auth)],
    );
    assert_eq!(status, 409);
    assert_eq!(replay["code"], "replayed_request");

    let (status, _, ack) = json_request(port, "POST", &format!("/api/handoff/requests/{id}/ack"), Some(&json!({})), &[]);
    assert_eq!(status, 200);
    assert_eq!(ack["removed"], true);
    let (status, _, missing) = json_request(port, "GET", &format!("/api/handoff/requests/{id}/document"), None, &[]);
    assert_eq!(status, 404);
    assert_eq!(missing["code"], "unknown_request");
    let (status, _, ack) = json_request(port, "POST", &format!("/api/handoff/requests/{id}/ack"), Some(&json!({})), &[]);
    assert_eq!(status, 200);
    assert_eq!(ack["removed"], false);
    let (status, _, malformed) = json_request(port, "GET", "/api/handoff/requests/xyz/document", None, &[]);
    assert_eq!(status, 400);
    assert_eq!(malformed["code"], "invalid_request_id");
    let (status, _, unknown) = json_request(port, "GET", "/api/handoff/unknown", None, &[]);
    assert_eq!(status, 404);
    assert_eq!(unknown["code"], "unknown_endpoint");
    let (status, _, activity_bad) = json_request(
        port,
        "POST",
        "/api/handoff/activity",
        Some(&json!({"client_id": "e5".repeat(16)})),
        &[("Origin", "http://evil.example")],
    );
    assert_eq!(status, 403);
    assert_eq!(activity_bad["code"], "forbidden_origin");
    let (status, _, activity) = json_request(
        port,
        "POST",
        "/api/handoff/activity",
        Some(&json!({"client_id": "e5".repeat(16)})),
        &[],
    );
    assert_eq!(status, 200);
    assert_eq!(activity["known"], false);

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn handoff_sse_delivers_panel_requests_and_activity_selects_window() {
    let dir = temp_dir("sse");
    let state_dir = dir.join("state");
    let server = NativeServer::start(&state_dir, &[]);
    let port = server.port;
    let doc = write_doc(&dir, "note.tex", "x^2 + 1");
    let origin = format!("http://127.0.0.1:{port}");
    let client_a = "c".repeat(32);
    let client_b = "d".repeat(32);

    let mut stream_a = SseClient::connect(port, &client_a, Some(&origin));
    assert_eq!(stream_a.status, 200);
    assert!(stream_a.content_type.starts_with("text/event-stream"), "{}", stream_a.content_type);
    let hello = stream_a.next_event(Duration::from_secs(3)).expect("hello");
    assert_eq!(hello["type"], "hello");
    assert_eq!(hello["client_id"], client_a.as_str());
    assert_eq!(hello["pending"], 0);
    let (_, _, ping) = json_request(port, "GET", "/api/handoff/ping", None, &[]);
    assert_eq!(ping["subscribers"], 1);

    let mut stream_b = SseClient::connect(port, &client_b, Some(&origin));
    let hello_b = stream_b.next_event(Duration::from_secs(3)).expect("hello b");
    assert_eq!(hello_b["client_id"], client_b.as_str());
    let (_, _, ping) = json_request(port, "GET", "/api/handoff/ping", None, &[]);
    assert_eq!(ping["subscribers"], 2);

    let (status, _, activity) = json_request(
        port,
        "POST",
        "/api/handoff/activity",
        Some(&json!({"client_id": client_a})),
        &[("Origin", &origin)],
    );
    assert_eq!(status, 200);
    assert_eq!(activity["known"], true);
    std::thread::sleep(Duration::from_millis(15));
    let (status, _, activity) = json_request(
        port,
        "POST",
        "/api/handoff/activity",
        Some(&json!({"client_id": client_b})),
        &[("Origin", &origin)],
    );
    assert_eq!(status, 200);
    assert_eq!(activity["known"], true);

    let (status, _, snapshot) = json_request(port, "GET", "/api/handoff/activity", None, &[("Origin", &origin)]);
    assert_eq!(status, 200);
    assert_eq!(snapshot["ok"], true);
    assert_eq!(snapshot["pending"], 0);
    assert_eq!(snapshot["subscribers"], 2);
    let clients = snapshot["clients"].as_array().unwrap();
    assert_eq!(clients.len(), 2);
    assert_eq!(clients[0]["client_id"], client_b.as_str());
    assert!(clients[0]["last_active"].as_f64().unwrap() >= clients[0]["connected_at"].as_f64().unwrap());

    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;
    let request_id = "e".repeat(32);
    let payload = json!({
        "request_id": request_id,
        "path": doc.to_str().unwrap(),
        "mode": "panel",
        "issued_at": now,
        "origin": "word",
        "title": "From Word",
    });
    let (status, _, opened) = json_request(
        port,
        "POST",
        "/api/handoff/open",
        Some(&payload),
        &[("Authorization", &format!("Bearer {}", server.token))],
    );
    assert_eq!(status, 200, "{opened}");
    assert_eq!(opened["action"], "delivered");
    assert_eq!(opened["delivered"], 1);
    assert_eq!(opened["client_id"], client_b.as_str());
    let event = stream_b.next_event(Duration::from_secs(3)).expect("open event");
    assert_eq!(event["type"], "open");
    assert_eq!(event["request"]["id"], request_id.as_str());
    assert_eq!(event["request"]["origin"], "word");
    assert_eq!(event["request"]["name"], "note.tex");
    assert_eq!(event["request"]["format"], "latex");
    assert_eq!(event["url"], format!("/?handoff={request_id}"));
    assert!(event["request"].get("text").is_none());
    stream_a.expect_no_event(Duration::from_millis(250));

    let (status, _, document) = json_request(port, "GET", &format!("/api/handoff/requests/{request_id}/document"), None, &[("Origin", &origin)]);
    assert_eq!(status, 200);
    assert_eq!(document["text"], "x^2 + 1");
    assert_eq!(document["mode"], "panel");
    let (status, _, ack) = json_request(
        port,
        "POST",
        &format!("/api/handoff/requests/{request_id}/ack"),
        Some(&json!({})),
        &[("Origin", &origin)],
    );
    assert_eq!(status, 200);
    assert_eq!(ack["removed"], true);

    drop(stream_a);
    drop(stream_b);
    let deadline = Instant::now() + Duration::from_secs(5);
    let mut remaining = None;
    while Instant::now() < deadline {
        let (_, _, ping) = json_request(port, "GET", "/api/handoff/ping", None, &[]);
        remaining = ping["subscribers"].as_u64();
        if remaining == Some(0) {
            break;
        }
        std::thread::sleep(Duration::from_millis(60));
    }
    assert_eq!(remaining, Some(0));

    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn cli_open_delivers_to_the_connected_window() {
    let dir = temp_dir("cli-open");
    let state_dir = dir.join("state");
    let server = NativeServer::start(&state_dir, &[]);
    let port = server.port;
    let doc = write_doc(&dir, "equation.tex", "\\frac{1}{2}");
    let origin = format!("http://127.0.0.1:{port}");
    let client_id = "f".repeat(32);
    let mut stream = SseClient::connect(port, &client_id, Some(&origin));
    let hello = stream.next_event(Duration::from_secs(3)).expect("hello");
    assert_eq!(hello["client_id"], client_id.as_str());

    let output = Command::new(bin())
        .args([
            "open",
            doc.to_str().unwrap(),
            "--mode",
            "panel",
            "--origin",
            "word",
            "--state-dir",
            state_dir.to_str().unwrap(),
            "--no-browser",
            "--json",
        ])
        .output()
        .expect("run formularly open");
    assert!(output.status.success(), "{}", String::from_utf8_lossy(&output.stderr));
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["ok"], true);
    assert_eq!(report["action"], "delivered");
    assert_eq!(report["mode"], "panel");
    let request_id = report["request_id"].as_str().unwrap().to_string();
    assert_eq!(request_id.len(), 32);
    let event = stream.next_event(Duration::from_secs(3)).expect("open event");
    assert_eq!(event["type"], "open");
    assert_eq!(event["request"]["id"], request_id.as_str());
    assert_eq!(event["request"]["origin"], "word");
    let (status, _, document) = json_request(port, "GET", &format!("/api/handoff/requests/{request_id}/document"), None, &[]);
    assert_eq!(status, 200);
    assert_eq!(document["text"], "\\frac{1}{2}");
    assert_eq!(document["name"], "equation.tex");
    let (status, _, ack) = json_request(port, "POST", &format!("/api/handoff/requests/{request_id}/ack"), Some(&json!({})), &[]);
    assert_eq!(status, 200);
    assert_eq!(ack["removed"], true);

    drop(stream);
    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn handoff_rejects_a_non_loopback_listener() {
    let dir = temp_dir("non-loopback");
    let state_dir = dir.join("state");
    let server = NativeServer::start(&state_dir, &["--host", "0.0.0.0"]);
    let port = server.port;
    let (status, _, body) = json_request(port, "GET", "/api/handoff/ping", None, &[]);
    assert_eq!(status, 403);
    assert_eq!(body["code"], "non_loopback_bind");
    server.stop();
    let _ = std::fs::remove_dir_all(&dir);
}
