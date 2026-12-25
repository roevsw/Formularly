//! End-to-end tests of the native server's focus-window endpoint.
//!
//! A stand-in desktop shell listens on a loopback port with a secret and
//! records the focus requests the server forwards to it.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

fn bin() -> String {
    std::env::var("FORMULARLY_TEST_BIN").unwrap_or_else(|_| env!("CARGO_BIN_EXE_formularly").to_string())
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("formularly-desktop-focus-test-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

struct NativeServer {
    child: Child,
    port: u16,
}

impl NativeServer {
    fn start(state_dir: &Path, extra_env: &[(&str, &str)]) -> NativeServer {
        let mut command = Command::new(bin());
        command
            .args([
                "serve",
                "--port",
                "0",
                "--state-dir",
                state_dir.to_str().unwrap(),
                "--no-browser",
                "--quiet",
            ])
            .env("FORMULARLY_RUNTIME_DIR", state_dir)
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        for (key, value) in extra_env {
            command.env(key, value);
        }
        let mut child = command.spawn().expect("start native server");
        let state_file = state_dir.join("instance.json");
        let deadline = Instant::now() + Duration::from_secs(20);
        while Instant::now() < deadline {
            if let Ok(text) = std::fs::read_to_string(&state_file) {
                if let Ok(value) = serde_json::from_str::<Value>(&text) {
                    if let Some(port) = value["port"].as_u64() {
                        let port = port as u16;
                        if wait_health(port) {
                            return NativeServer { child, port };
                        }
                    }
                }
            }
            if let Ok(Some(status)) = child.try_wait() {
                panic!("server exited during startup: {status}");
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        panic!("server did not start");
    }
}

impl Drop for NativeServer {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// A stand-in desktop shell: accepts one JSON request per connection and
/// answers with a JSON line from `reply`.
struct MockDesktop {
    port: u16,
    requests: Arc<Mutex<Vec<Value>>>,
    stop: Arc<AtomicBool>,
    join: Option<thread::JoinHandle<()>>,
}

impl MockDesktop {
    fn start(reply: Value) -> MockDesktop {
        let listener = TcpListener::bind(("127.0.0.1", 0)).expect("bind mock desktop");
        let port = listener.local_addr().unwrap().port();
        listener.set_nonblocking(true).unwrap();
        let requests: Arc<Mutex<Vec<Value>>> = Arc::new(Mutex::new(Vec::new()));
        let seen = requests.clone();
        let stop = Arc::new(AtomicBool::new(false));
        let stop_thread = stop.clone();
        let join = thread::spawn(move || {
            while !stop_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((stream, _)) => {
                        // On macOS an accepted connection inherits the
                        // listener's non-blocking mode; read it blocking.
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                        let mut reader = BufReader::new(stream.try_clone().unwrap());
                        let mut line = String::new();
                        if reader.read_line(&mut line).is_ok() {
                            if let Ok(value) = serde_json::from_str::<Value>(line.trim()) {
                                seen.lock().unwrap().push(value);
                            }
                            let mut body = serde_json::to_string(&reply).unwrap();
                            body.push('\n');
                            let mut writer = stream;
                            let _ = writer.write_all(body.as_bytes());
                            let _ = writer.flush();
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(5));
                    }
                    Err(_) => break,
                }
            }
        });
        MockDesktop { port, requests, stop, join: Some(join) }
    }

    fn requests(&self) -> Vec<Value> {
        self.requests.lock().unwrap().clone()
    }

    fn record(&self, secret: &str) -> Value {
        json!({
            "version": 1,
            "service": "formularly-desktop",
            "protocol": 1,
            "pid": 4242,
            "port": self.port,
            "url": "http://127.0.0.1:8000/",
            "secret": secret,
            "started": 0,
            "appVersion": "0.4.1.0",
        })
    }
}

impl Drop for MockDesktop {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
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
        thread::sleep(Duration::from_millis(50));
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
    let mut has_length = false;
    for (name, value) in headers {
        if name.eq_ignore_ascii_case("content-length") {
            has_length = true;
        }
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    head.push_str(&format!("Host: 127.0.0.1:{port}\r\n"));
    head.push_str("X-Formularly-Client: local\r\n");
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

fn request_json(port: u16, method: &str, target: &str, payload: Option<&Value>) -> (u16, Value) {
    let body = payload.map(|value| serde_json::to_vec(value).unwrap()).unwrap_or_default();
    let headers: Vec<(&str, &str)> = if body.is_empty() {
        Vec::new()
    } else {
        vec![("Content-Type", "application/json")]
    };
    let (status, _, response_body) = http_raw(port, method, target, &headers, &body).unwrap();
    let parsed = serde_json::from_slice::<Value>(&response_body)
        .unwrap_or_else(|_| Value::String(String::from_utf8_lossy(&response_body).to_string()));
    (status, parsed)
}

fn write_record(path: &Path, record: &Value) {
    std::fs::write(path, serde_json::to_vec_pretty(record).unwrap()).unwrap();
}

#[test]
fn focus_requests_reach_the_desktop_shell_and_are_relayed_back() {
    let root = temp_dir("focus");
    let state_dir = root.join("state");
    std::fs::create_dir_all(&state_dir).unwrap();
    let record_path = root.join("desktop-instance.json");
    let reply = json!({
        "ok": true,
        "url": "http://127.0.0.1:8000/?focus=calculator&win=w1",
        "opened": "app"
    });
    let desktop = MockDesktop::start(reply.clone());
    write_record(&record_path, &desktop.record("secret-one"));
    let channel = record_path.to_string_lossy().to_string();
    let server = NativeServer::start(&state_dir, &[("FORMULARLY_DESKTOP_CHANNEL", &channel)]);

    let (status, body) = request_json(server.port, "GET", "/api/desktop/status", None);
    assert_eq!(status, 200, "{body}");
    assert_eq!(body["ok"], true);
    assert_eq!(body["desktop"], true);
    assert_eq!(body["tools"].as_array().unwrap().len(), 9);
    assert!(body["tools"].as_array().unwrap().contains(&json!("calculator")));
    assert_eq!(body["sizes"]["periodic"], json!([1240, 840]));

    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "calculator", "window": "w1"})),
    );
    assert_eq!(status, 200, "{body}");
    assert_eq!(body, reply);
    let requests = desktop.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0]["secret"], json!("secret-one"));
    assert_eq!(requests[0]["action"], json!("focus"));
    assert_eq!(requests[0]["arg"], json!("calculator"));
    assert_eq!(requests[0]["window"], json!("w1"));

    // A request without a window identifier sends no window field.
    let (status, _) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "periodic"})),
    );
    assert_eq!(status, 200);
    let requests = desktop.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[1]["arg"], json!("periodic"));
    assert!(requests[1].get("window").is_none());

    // Invalid input is refused before anything is sent to the shell.
    for (payload, code) in [
        (json!({"tool": "catalog"}), "invalid_tool"),
        (json!({}), "missing_tool"),
        (json!({"tool": "solve", "window": "bad id"}), "invalid_window"),
        (json!({"tool": "solve", "window": 7}), "invalid_window"),
    ] {
        let (status, body) = request_json(server.port, "POST", "/api/desktop/focus", Some(&payload));
        assert_eq!(status, 400, "{payload}: {body}");
        assert_eq!(body["ok"], false);
        assert_eq!(body["code"], json!(code), "{payload}: {body}");
    }
    assert_eq!(desktop.requests().len(), 2, "invalid requests must not reach the shell");

    // Another method is not accepted.
    let (status, body) = request_json(server.port, "GET", "/api/desktop/focus", None);
    assert_eq!(status, 405, "{body}");
    let (status, _) = request_json(server.port, "POST", "/api/desktop/status", Some(&json!({})));
    assert_eq!(status, 405);
    drop(server);
    let _ = std::fs::remove_dir_all(&root);
}

#[test]
fn focus_requests_report_a_shell_that_refuses_or_is_missing() {
    let root = temp_dir("focus-errors");
    let state_dir = root.join("state");
    std::fs::create_dir_all(&state_dir).unwrap();
    let record_path = root.join("desktop-instance.json");

    // No channel variable: a standalone service says the desktop shell is not
    // managing the window and the editor opens a browser pop-up instead.
    let server = NativeServer::start(&state_dir, &[]);
    let (status, body) = request_json(server.port, "GET", "/api/desktop/status", None);
    assert_eq!(status, 200);
    assert_eq!(body["desktop"], false);
    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "calculator"})),
    );
    assert_eq!(status, 503, "{body}");
    assert_eq!(body["ok"], false);
    assert_eq!(body["code"], json!("desktop_unavailable"));
    drop(server);

    // A channel that names a missing record is the same situation.
    let server = NativeServer::start(
        &state_dir,
        &[("FORMULARLY_DESKTOP_CHANNEL", record_path.to_str().unwrap())],
    );
    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "calculator"})),
    );
    assert_eq!(status, 503, "{body}");
    assert_eq!(body["code"], json!("desktop_unavailable"));
    drop(server);

    // A shell that refuses the request (for example a wrong secret) is
    // reported as a failure, not as success.
    let desktop = MockDesktop::start(json!({"ok": false, "error": "Authentication failed"}));
    write_record(&record_path, &desktop.record("secret-two"));
    let server = NativeServer::start(
        &state_dir,
        &[("FORMULARLY_DESKTOP_CHANNEL", record_path.to_str().unwrap())],
    );
    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "graph"})),
    );
    assert_eq!(status, 502, "{body}");
    assert_eq!(body["ok"], false);
    assert_eq!(body["code"], json!("focus_failed"));
    assert_eq!(body["error"], json!("Authentication failed"));
    drop(server);
    let _ = std::fs::remove_dir_all(&root);
}


/// A native window host stand-in: answers control requests with a window id
/// and records what the service asked for.
struct MockWindowHost {
    requests: Arc<Mutex<Vec<Value>>>,
    stop: Arc<AtomicBool>,
    join: Option<thread::JoinHandle<()>>,
    secret: String,
}

impl MockWindowHost {
    fn start(runtime_dir: &Path) -> MockWindowHost {
        let listener = TcpListener::bind(("127.0.0.1", 0)).expect("bind mock window host");
        let port = listener.local_addr().unwrap().port();
        listener.set_nonblocking(true).unwrap();
        let secret = "window-host-secret".to_string();
        let record = json!({
            "version": 1,
            "service": "formularly-window-host",
            "protocol": 1,
            "pid": 4242,
            "port": port,
            "secret": secret,
            "baseUrl": "http://127.0.0.1:8000/",
            "started": 0,
            "appVersion": "0.4.1.0",
        });
        std::fs::write(runtime_dir.join("window-host.json"), serde_json::to_vec_pretty(&record).unwrap()).unwrap();
        let requests: Arc<Mutex<Vec<Value>>> = Arc::new(Mutex::new(Vec::new()));
        let seen = requests.clone();
        let stop = Arc::new(AtomicBool::new(false));
        let stop_thread = stop.clone();
        let join = thread::spawn(move || {
            while !stop_thread.load(Ordering::SeqCst) {
                match listener.accept() {
                    Ok((stream, _)) => {
                        // On macOS an accepted connection inherits the
                        // listener's non-blocking mode; read it blocking.
                        let _ = stream.set_nonblocking(false);
                        let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
                        let mut reader = BufReader::new(stream.try_clone().unwrap());
                        let mut line = String::new();
                        if reader.read_line(&mut line).is_ok() {
                            if let Ok(value) = serde_json::from_str::<Value>(line.trim()) {
                                seen.lock().unwrap().push(value);
                            }
                            let mut writer = stream;
                            let _ = writer.write_all(b"{\"ok\":true,\"opened\":\"opened\",\"windowId\":11}\n");
                            let _ = writer.flush();
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        thread::sleep(Duration::from_millis(5));
                    }
                    Err(_) => break,
                }
            }
        });
        MockWindowHost { requests, stop, join: Some(join), secret }
    }

    fn requests(&self) -> Vec<Value> {
        self.requests.lock().unwrap().clone()
    }
}

impl Drop for MockWindowHost {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(join) = self.join.take() {
            let _ = join.join();
        }
    }
}

#[test]
fn focus_requests_ask_the_native_window_host_for_a_new_sized_window() {
    let root = temp_dir("window-host");
    let state_dir = root.join("state");
    std::fs::create_dir_all(&state_dir).unwrap();
    let host = MockWindowHost::start(&state_dir);
    // No desktop shell channel: the service itself talks to the window host
    // that is showing the editor (started from the command line).
    let server = NativeServer::start(&state_dir, &[]);
    let (status, body) = request_json(server.port, "GET", "/api/desktop/status", None);
    assert_eq!(status, 200, "{body}");
    assert_eq!(body["desktop"], true);
    assert_eq!(body["windowHost"], true);
    assert_eq!(body["desktopShell"], false);

    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "calculator", "window": "w1"})),
    );
    assert_eq!(status, 200, "{body}");
    assert_eq!(body["ok"], true);
    assert_eq!(body["opened"], "app");
    assert_eq!(body["windowId"], 11);
    let expected_url = format!("http://127.0.0.1:{}/?focus=calculator&win=w1", server.port);
    assert_eq!(body["url"], json!(expected_url));
    let requests = host.requests();
    assert_eq!(requests.len(), 1, "{requests:?}");
    let request = &requests[0];
    assert_eq!(request["secret"], json!(host.secret));
    assert_eq!(request["action"], json!("open-new"));
    assert_eq!(request["url"], json!(expected_url));
    assert_eq!(request["width"], json!(620));
    assert_eq!(request["height"], json!(820));
    assert_eq!(request["minWidth"], json!(320));
    assert_eq!(request["minHeight"], json!(320));
    assert_eq!(request["title"], json!("Calculator — Formularly"));
    assert!(request.get("shutdownOnExit").is_none());

    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "periodic"})),
    );
    assert_eq!(status, 200, "{body}");
    let expected_url = format!("http://127.0.0.1:{}/?focus=periodic", server.port);
    assert_eq!(body["url"], json!(expected_url));
    let requests = host.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[1]["action"], json!("open-new"));
    assert_eq!(requests[1]["url"], json!(expected_url));
    assert_eq!(requests[1]["width"], json!(1240));
    assert_eq!(requests[1]["height"], json!(840));
    assert_eq!(requests[1]["title"], json!("Periodic table — Formularly"));

    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "catalog"})),
    );
    assert_eq!(status, 400, "{body}");
    assert_eq!(body["code"], json!("invalid_tool"));
    assert_eq!(host.requests().len(), 2);

    // Without a window host record the service reports that no window can be
    // opened and the editor falls back to a browser pop-up.
    std::fs::remove_file(state_dir.join("window-host.json")).unwrap();
    let (status, body) = request_json(
        server.port,
        "POST",
        "/api/desktop/focus",
        Some(&json!({"tool": "solve"})),
    );
    assert_eq!(status, 503, "{body}");
    assert_eq!(body["code"], json!("desktop_unavailable"));
    drop(server);
    drop(host);
    let _ = std::fs::remove_dir_all(&root);
}
